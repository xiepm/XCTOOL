"""Draft private controller for an existing ordinary WorkbenchProcess.inspect pass.

The caller supplies primitive observations from already-issued calls. No UF
dispatch, NX imports, journal hooks, save operations or file writes. The NX
side cannot know R10's final review hash. Bind it independently after exit.
"""
import argparse
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import observe_bore_parameters as observer
from WorkbenchNativeEvidence import fixed_rpm_evidence

proof = observer.proof
receipts = observer.receipts
_need, _same = receipts._require, receipts._same
_LIMIT = 4 * 1024 * 1024
_FORMAT = 'inventory-observation-v1'
_NO_TAG = object()
_SLOTS = {11: 'engage', 12: 'retract', 13: 'approach', 14: 'departure', 16: 'traverse', 19: 'step'}


def _encode(data):
    return json.dumps(data, allow_nan=False, sort_keys=True, ensure_ascii=False,
                      separators=(',', ':')).encode('utf-8')


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _pinned(raw, expected):
    _need(type(raw) is bytes and 0 < len(raw) <= _LIMIT and _sha(raw) == expected, '附件长度或字节摘要不符')
    data = json.loads(raw, object_pairs_hook=receipts._unique, parse_float=receipts._finite,
                      parse_constant=receipts._finite)
    _need(type(data) is dict and _encode(data) == raw, '非规范封存字节或存在断尾')
    return data


def _read(path):
    _need(path.is_absolute() and path.resolve() == path and path.is_file() and path.suffix == '.json'
          and 0 < path.stat().st_size <= _LIMIT, '小型 JSON 附件缺失、超限或路径重定向')
    with path.open('rb') as f:
        return f.read(_LIMIT + 1)


def _program(folder, request, suite, plan, preflight, prepath):
    test, = suite
    _need('bore_feed' not in test and not test.get('isolated') and request['argv'][7:] ==
          ['0', '1', 'save-review-copy'] and folder.parents[2].name == test['key'],
          '仅支持同批普通单件，禁止试验与同步入口')
    batch = proof.batch_id(request, folder)
    selection = (test['target'], int(test['key'].rsplit('_', 1)[1]))
    source, records, route = proof._scope(plan, preflight, selection)
    sources = proof.sources(plan, request, selection, test, 'observe', None)
    _need(prepath['allowed'] is True and prepath['simulation_only'] is True
          and prepath['production_release'] is False and prepath['errors'] == []
          and len(prepath['items']) == len(records) == 4, '缺原四道算前实值')
    scopes, planned = [], []
    for i, (item, q) in enumerate(zip(prepath['items'], records)):
        r = item['record']
        _same([r[k] for k in ('name', 'tool_id', 'source_name', 'subtype', 'd', 'flutes', 'rpm', 'feed')],
              [q[k] for k in ('name', 'tool_id', 'tool', 'subtype', 'd', 'flutes', 'rpm', 'feed')],
              '原表与算前身份或驱动')
        s = dict(batch=batch, phase=observer._PHASE, ordinal=i, name=r['name'], tool_id=r['tool_id'],
                 part_tag=plan['analysis']['part_tag'], feature=source['feature_id'], builder=r['builder'])
        observer._scope(s)
        scopes.append(s)
        planned.append(r)
    header = dict(batch=batch, report=folder.name, route=route, sources=sources, preflight=proof.digest(preflight),
                  plan=proof.digest(plan), prepath=proof.digest(prepath))
    return header, scopes, planned


def _drivers(op, before):
    # Preserve stored 4003/4004 even when they disagree with RPM-based nominal
    # calculations. Resolve indirect feed views without reading a pointer.
    row = op['record']
    _same({k: row[k] for k in before}, before, '算前与终态原始工序记录')
    _need(row['collision_check'] is True and row['ipw_check'] is True
          and op['assessment']['production_release'] is False and op['assessment']['errors'] == []
          and op['unresolved'] == [], '原工序防护或参数评估未闭合')
    result = fixed_rpm_evidence(op['native'], row)
    # fixed_rpm_evidence checks integer keys and duplicate rows before indexing.
    raw = {r['id']: r for r in op['native']}
    values = {k: raw[k]['value'] for k in proof._TYPES}
    _need(all(values[k] == 0 for k in (201, 4008, 4011, 4012, 4014, 4015, 7200, 19800))
          and values[4013] == 1 and values[4009] == values[4010] == ''
          and raw[265]['value'] == row['wall_stock'] and raw[264]['value'] == row['floor_stock']
          and raw[5765]['value'] == 0, '固定转速、补偿、余量或优化驱动不符')
    for key, name in _SLOTS.items():
        value, unit = before[name + '_feed_raw']
        _same(values[key], [value, observer.process._UNITS[unit]], '进给值与单位 UF%d' % key)
    result.update(controlled={str(k): [raw[k]['type'], raw[k]['inherited'], v]
                              for k, v in values.items()})
    return result


def _vector(scopes, ordered, original, current):
    _need(type(original) is list and all(observer._tag(t) for t in original)
          and len(set(original)) == len(original) and type(ordered) is list and len(ordered) == 4,
          '原工序或本批顺序不完整')
    tags = []
    for s, item in zip(scopes, ordered):
        name, tag = item
        _need(s['name'] == name and observer._tag(tag) and tag != s['part_tag']
              and tag not in original and tag not in tags, '未唯一绑定本批新工序')
        tags.append(tag)
    _need(type(current) is list and all(observer._tag(t) for t in current)
          and sorted(current) == sorted(original + tags), '当前工序集合与原有及四道新增工序不一致')
    return tags


def _witness(scope, tag, before, op, packet):
    _same(packet['op_tag'], tag, '当前工序 Tag')
    report = observer.observe(scope, op, packet)
    _need(report['state'] != 'rejected', report.get('reason', '原始观测被拒绝'))
    return dict(packet=packet, record_sha256=proof.digest(op['record']),
                native_sha256=proof.digest(op['native']), drivers=_drivers(op, before),
                observation=report['state'])


class Control:
    """One explicit batch-local instance. Hook errors permanently poison its draft."""

    def __init__(self, *, mode, is_batch, folder, request, suite, plan, preflight, prepath,
                 ordered, original, current):
        _need(mode == 'observe' and is_batch is True, '只读控制须由独立普通批次显式启用')
        self._header, self._scopes, self._before = deepcopy(
            _program(folder, request, suite, plan, preflight, prepath))
        self._tags = _vector(self._scopes, ordered, original, current)
        self._ordered, self._original, self._current = deepcopy((ordered, original, current))
        self._completed = []
        self._stage = 'ready'
        self._partial = {}
        self._failure = None

    def _enter(self, expected, tag=_NO_TAG):
        stage, self._stage = self._stage, 'rejected'
        _need(stage == expected, '观测时序不符 ' + stage + ' / ' + expected)
        if tag is not _NO_TAG:
            _same(tag, self._tag, '同工序观测 Tag')

    @contextmanager
    def operation(self, scope, tag):
        self._enter('ready')
        i = len(self._completed)
        _need(i < 4, '多余观测工序')
        _same(scope, self._scopes[i], '观测开始身份')
        _same(tag, self._tags[i], '观测开始工序 Tag')
        self._tag, self._stage = tag, 'required'
        self._partial = dict(scope=deepcopy(scope), op_tag=tag)
        try:
            yield self
            self._enter('finished')
        except BaseException as exc:
            # No continuation and no replacement exception, even when the
            # observed call failed before returning an inherited buffer.
            self._stage = 'rejected'
            # Retain only data, never an exception traceback or a live NX object.
            self._failure = dict(error_type=type(exc).__name__,
                                 error=exc.args[0] if len(exc.args) == 1 and type(exc.args[0]) is str else None,
                                 diagnostic=deepcopy(exc.diagnostic) if isinstance(exc, proof.ParameterIssue) else None)
            raise
        self._completed.append(self._one)
        self._partial = {}
        self._stage = 'ready'

    def failure(self):
        """Separate, non-sealable rejection. Never derive missing fields from a suffix."""
        _need(self._stage == 'rejected', '没有当前失败观测')
        return dict(observer._boundary(), state='rejected', partial=deepcopy(self._partial),
                    completed=len(self._completed), **deepcopy(self._failure or {}))

    def required(self, tag, pair):
        self._enter('required', tag)
        prefix = observer.active_prefix(observer._REQUIRED, pair)
        _, bad = observer._enum(prefix, observer._REQUIRED)
        _need(not bad, '必需清单存在非整数或无效索引')
        # Required has no unused tail. Freeze at return, before the other call.
        self._required = deepcopy(pair)
        self._partial['required'] = prefix
        self._stage = 'inherited'
        return pair

    def inherited(self, tag, pair):
        self._enter('inherited', tag)
        # Preserve a well-typed active prefix even if a membership check
        # rejects it. Neither this nor the R19 validator touches the suffix.
        prefix = observer.active_prefix(observer._INHERITED, pair)
        _, bad = observer._enum(prefix, observer._INHERITED)
        _need(not bad, '继承清单存在非整数或无效索引')
        self._partial['inherited'] = prefix
        self._tap = observer.Capture(self._partial['scope'], tag, self._required, pair)
        _same(self._tap.data['inherited'], prefix, '继承前缀在采集期间变化')
        self._keys = list(self._tap.ids)
        self._stage = 'attributes'
        return pair

    def attribute(self, tag, key, name, kind, *, cached):
        self._enter('attributes', tag)
        i = len(self._tap.data['attributes'])
        _need(i < len(self._keys) and key == self._keys[i] and observer._uint(kind)
              and kind == observer._KINDS.get(key, kind) and kind < 23, '属性顺序、来源或类型冲突')
        self._tap.attribute(tag, key, name, kind, cached=cached)
        self._key = key
        self._stage = 'request' if kind in observer._READERS else 'attributes'

    def request(self, tag, key, reader):
        self._enter('request', tag)
        _same(key, self._key, '当前读取索引')
        self._tap.check_request(tag, key, reader)
        self._reader, self._stage = reader, 'return'

    def returned(self, tag, key, reader, value):
        self._enter('return', tag)
        _same([key, reader], [self._key, self._reader], '当前返回索引与读法')
        self._tap.returned(tag, key, reader, value)
        self._stage = 'attributes'
        return value

    def finish(self, scope, tag, op):
        self._enter('attributes', tag)
        packet = self._tap.finish(scope, tag)
        i = len(self._completed)
        self._one = _witness(self._scopes[i], tag, self._before[i], op, packet)
        self._stage = 'finished'

    def freeze(self):
        """Freeze once in memory, after all four retained rows, before R10 review."""
        self._enter('ready')
        _need(len(self._completed) == 4, '不得封存缺少工序的观测')
        observer._cache_chain([v['packet'] for v in self._completed])
        raw = _encode(dict(format=_FORMAT, program=self._header, ordered=self._ordered,
                           original=self._original, current=self._current, operations=self._completed))
        _need(len(raw) <= _LIMIT, '观测记录超限')
        self._stage = 'frozen'
        return raw


def _archive(root, expected):
    scopes, ops, param_hash = observer._bind(root, expected)
    folder, = (root / 'output').glob('*/reports/Current/XC_*')
    docs, hashes = {}, {}
    for key in (*receipts._RECEIPTS, 'input', 'suite', 'review', 'run'):
        base = root if key in ('input', 'suite', 'review') else folder.parents[2] if key == 'run' else folder
        docs[key], hashes[key] = receipts._read(base / (key + '.json'), list if key == 'suite' else dict)
    _same(receipts.ncm.digest(hashes), expected, '封存复核期间原始批次变化')
    _need(docs['current']['prepath_sha256'] == hashes['prepath'] == docs['stages']['prepath_sha256']
          and hashes['parameters'] == param_hash, '算前或终态原始字节不符')
    header, planned, before = _program(folder, docs['input'], docs['suite'], docs['plan'],
                                       docs['preflight'], docs['prepath'])
    _same(planned, scopes, '预检与 R19 作用域')
    return header, scopes, before, ops


def _rebind(archive, expected, raw, digest):
    """Recompute every witness from a separately pinned draft and closed history."""
    header, scopes, before, ops = archive
    draft = _pinned(raw, digest)
    _need(draft.keys() == {'format', 'program', 'ordered', 'original', 'current', 'operations'}
          and draft['format'] == _FORMAT and type(draft['operations']) is list
          and len(draft['operations']) == 4, '草稿结构、版本或四道工序不符')
    _same(draft['program'], header, '观测与已完成批次')
    tags = _vector(scopes, draft['ordered'], draft['original'], draft['current'])
    packets = []
    for i, row in enumerate(draft['operations']):
        packet = row['packet']
        _need(packet.keys() == {'scope', 'op_tag', 'required', 'inherited', 'attributes', 'reads',
                                'end_scope', 'end_tag'} and all(
            packet[k].keys() == {'source', 'count', 'length', 'count_type', 'buffer_type', 'active'}
            for k in ('required', 'inherited')), '观测附件缺字段或夹带非活动区数据')
        restored = _witness(scopes[i], tags[i], before[i], ops[i], packet)
        _same(restored, row, '同道快照与独立终态核验')
        packets.append(packet)
    observer._cache_chain(packets)
    # R19's top-level contract is closed. Never splice a failed run into it.
    return _encode(dict(mode='observe', evidence_sha256=expected, operations=packets,
                        production_release=False, sync_authorized=False))


def bind_after(root, evidence_sha256, raw, draft_sha256):
    """Return R19 attachment bytes to the isolated owner only. Never open an output."""
    return _rebind(_archive(root, evidence_sha256), evidence_sha256, raw, draft_sha256)


def verify(root, evidence_sha256, *, draft=None, draft_sha256=None, capture=None, capture_sha256=None):
    result = dict(observer._boundary(), state='rejected', sealed=False)
    try:
        archive = _archive(root, evidence_sha256)
        header, scopes, before, ops = archive
        summaries = []
        for scope, record, op in zip(scopes, before, ops):
            view = observer.observe(scope, op)
            _need(view['state'] == 'readback_only', view.get('reason', '回读行不完整'))
            values = _drivers(op, record)
            values.pop('controlled')
            summaries.append(values)
        result.update(batch=header['batch'], evidence_sha256=evidence_sha256, drivers=summaries)
        if all(v is None for v in (draft, draft_sha256, capture, capture_sha256)):
            result.update(state='history_without_capture', reason='历史没有同次观测草稿或独立附件')
            return result
        _need(all(v is not None for v in (draft, draft_sha256, capture, capture_sha256))
              and draft != capture, '须分别指定观测草稿、独立附件及两份原始摘要')
        expected = _rebind(archive, evidence_sha256, _read(draft), draft_sha256)
        actual = _read(capture)
        _pinned(actual, capture_sha256)
        _need(actual == expected, '封存与复核重建的 R19 附件字节不符')
        independent = observer.history(root, evidence_sha256, capture=capture, capture_sha256=capture_sha256)
        _need(independent['state'] in ('observed_review_only', 'repeat_pending'),
              independent.get('reason', 'R19 独立核验未完成'))
        result.update(state=independent['state'], sealed=True, draft_sha256=draft_sha256,
                      capture_sha256=capture_sha256,
                      operations=[r['state'] for r in independent['operations']])
    except observer._ERRORS as exc:
        result['reason'] = str(exc) or type(exc).__name__
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('--evidence-sha256', required=True)
    p.add_argument('--draft', type=Path)
    p.add_argument('--draft-sha256')
    p.add_argument('--capture', type=Path)
    p.add_argument('--capture-sha256')
    result = verify(**vars(p.parse_args(argv)))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
    return 1 if result['state'] == 'observed_review_only' else 2


if __name__ == '__main__':
    raise SystemExit(main())
