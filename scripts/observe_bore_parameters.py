"""Passive UF parameter observation for one isolated ordinary bore batch.

Consumes only primitive evidence already supplied by the inventory caller.
Never calls a UF getter, opens NX, repairs a receipt or qualifies a trial.
"""
import argparse
from copy import deepcopy
import json
import math
from pathlib import Path
import re

import verify_trial_parameters as receipts
import WorkbenchBoreFeedProof as proof
import WorkbenchProcess as process

_NEED = receipts._require
_SAME = receipts._same
_REQUIRED, _INHERITED = 'AskRequiredParams', 'AskInheritedParams'
_PHASE = 'WorkbenchProcess.snapshot'
# Indirect/opaque entries seen on the ordinary cylinder mill. No substitution
# of direct UF values for pending or builder-only evidence is admissible.
_PENDING = {5: 4, 6: 4, 7: 4, 146: 8, 1690: 22, 2034: 20, 7247: 22, 8100: 20}
_KINDS = {**proof._TYPES, **_PENDING, 105: 10, 106: 10, 5600: 21}
# Exact existing WorkbenchProcess.inventory dispatch. These strings are
# evidence labels, never used to invoke methods. No opaque pointer getters.
_READERS = {0: 'AskLogicalValue', 3: 'AskIntValue', 6: 'AskDoubleValue', 9: 'AskTagValue',
            10: 'AskStrValue', 11: 'Ask2dValue', 12: 'Ask3dValue', 13: 'AskDoubleVla',
            14: 'AskIntVla', 15: 'AskTagVla', 16: 'AskDoubleValue', 17: 'Ask2dValue',
            18: 'Ask3dValue'}
_ERRORS = (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError,
           RecursionError, OSError, StopIteration)


def _uint(x):
    return type(x) is int and x >= 0


def _tag(x):
    return _uint(x) and x > 0


def _number(x):
    return type(x) is float and math.isfinite(x)


def _scope(scope):
    _NEED(type(scope) is dict and scope['phase'] == _PHASE and scope['builder'] == proof._BUILDER
          and re.fullmatch('[0-9a-f]{64}', scope['batch']) and _tag(scope['part_tag'])
          and _uint(scope['ordinal']) and scope['ordinal'] < 4
          and all(type(scope[k]) is str and scope[k].strip() for k in ('name', 'feature', 'tool_id')),
          '批次、工序或阶段身份不完整')


def _shape(source, n, size):
    _NEED(_uint(n) and _uint(size) and n <= size and
          ((0 < n == size) if source == _REQUIRED else (source == _INHERITED and size <= 1200)),
          source + ' 的 count、容量或长度不符')


def active_prefix(source, pair):
    """Copy only the active prefix. Never iterate, serialize or infer the tail."""
    _NEED(type(pair) in (tuple, list) and len(pair) == 2, source + ' 返回对不符')
    n, buffer = pair
    _NEED(type(buffer) in (tuple, list), source + ' 索引容器类型未核实')
    _shape(source, n, len(buffer))
    return dict(source=source, count=n, length=len(buffer), count_type=type(n).__name__,
                buffer_type=type(buffer).__name__, active=[buffer[i] for i in range(n)])


def _positions(values):
    positions, invalid = {}, []
    for i, key in enumerate(values):
        if not _uint(key) or key > 2147483647:
            invalid.append([i, type(key).__name__])
        else:
            positions.setdefault(key, []).append(i)
    return positions, invalid


def _enum(view, source):
    _NEED(type(view) is dict and view['source'] == source and view['count_type'] == 'int'
          and view['buffer_type'] in ('list', 'tuple') and type(view['active']) is list
          and len(view['active']) == view['count'], source + ' 原始类型或激活长度不符')
    _shape(source, view['count'], view['length'])
    return _positions(view['active'])


def _declared(req, inh):
    _NEED(not inh.keys() - req.keys(), '继承前缀存在不在必需清单中的索引，保持待核')
    _NEED(req.keys() >= proof._REQUIRED | proof._TYPES.keys()
          and req.keys() & process._FEEDS.keys() == set(proof._FEEDS), '缺少受控索引或多出进给槽')
    _NEED(not inh.keys() & {17, 4003, 4004, 4005, 4008}, '受控固定转速、名义量或切削进给继承冲突')


class Capture:
    """Optional tap for the existing read-only inventory, no API object or code dispatch.

    Provide the original pairs before any projection. Call attribute for
    each cache result and returned for each existing successful getter.
    Unhandled types have an attribute but no getter. Never retry or fill gaps.
    """
    def __init__(self, scope, tag, required, inherited):
        _scope(scope)
        _NEED(_tag(tag) and tag != scope['part_tag'], '工序 Tag 无效')
        req = active_prefix(_REQUIRED, required)
        inh = active_prefix(_INHERITED, inherited)
        self.ids, bad = _enum(req, _REQUIRED)
        inherited_ids, other = _enum(inh, _INHERITED)
        _NEED(not bad and not other, '无效 UF 索引位置 ' + str([bad, other]))
        _declared(self.ids, inherited_ids)
        self.data = dict(scope=deepcopy(scope), op_tag=tag, required=req, inherited=inh,
                         attributes=[], reads=[])

    def _bound(self, tag, key):
        _NEED(_tag(tag) and tag == self.data['op_tag'] and _uint(key) and key in self.ids,
              '观测工序或索引未声明')

    def attribute(self, tag, key, name, kind, *, cached):
        self._bound(tag, key)
        _NEED(type(cached) is bool, '属性缓存状态未确认')
        self.data['attributes'].append(dict(tag=tag, id=key, name=name, type=kind,
                                            source='cache' if cached else 'AskParamAttributes'))

    def check_request(self, tag, key, reader):
        """Optional assertion immediately before an existing read. No dispatch."""
        self._bound(tag, key)
        attrs = [a for a in self.data['attributes'] if a['id'] == key]
        _NEED(len(attrs) == 1 and not any(v['id'] == key for v in self.data['reads'])
              and _uint(attrs[0]['type']) and attrs[0]['type'] in _READERS
              and _KINDS.get(key, attrs[0]['type']) == attrs[0]['type']
              and reader == _READERS[attrs[0]['type']], '缺唯一受支持的声明属性或读取方式不符')

    def returned(self, tag, key, reader, value):
        self._bound(tag, key)
        self.data['reads'].append(dict(tag=tag, id=key, reader=reader, value=deepcopy(value)))

    def finish(self, scope, tag):
        _SAME(scope, self.data['scope'], '观测结束工序身份')
        _NEED(_tag(tag) and tag == self.data['op_tag'], '观测结束工序 Tag 变化')
        return deepcopy(dict(self.data, end_scope=scope, end_tag=tag))


def _duplicates(rows, positions):
    # Preserve even bitwise-identical rows. A disagreement in any field is
    # recorded separately from a repeated row, including bool/int aliases.
    output = []
    for key, where in positions.items():
        if len(where) < 2:
            continue
        group = [rows[i] for i in where]
        fields = sorted({k for row in group for k in row})
        changed = [k for k in fields if len({proof.digest([k in v, v.get(k)]) for v in group}) > 1]
        output.append(dict(id=key, positions=where, fields=changed,
                           classification='conflicting_readback' if changed else 'duplicate_readback'))
    return output


def _typed(row):
    key, kind = row['id'], row['type']
    _NEED(_uint(kind) and kind < 23 and type(row['name']) is str and row['name'].strip()
          and type(row['inherited']) is bool and ('value' in row) != ('pending' in row),
          '类型、继承或取值状态无效 UF%d' % key)
    _NEED(kind == _KINDS.get(key, kind), '受控 UF 类型不符 UF%d' % key)
    _NEED(key not in _PENDING or 'pending' in row, '复合参数不能替代为直接读取 UF%d' % key)
    if 'pending' in row:
        _NEED(type(row['pending']) is str and row['pending'].strip() and 'via' not in row
              and key not in proof._TYPES, '不可用待核记录补足驱动 UF%d' % key)
        return
    value = row['value']
    if key in proof._FEEDS:
        valid = (kind == 4 and row.get('via') == 'FeedsBuilder'
                 and type(value) is list and len(value) == 2 and _number(value[0]) and value[0] >= 0
                 and value[1] in ('mm/min', '快速定位', '切削进给百分比')
                 and (key != 17 or (value[1] == 'mm/min' and value[0] > 0)))
    elif key == 5600:
        valid = kind == 21 and row.get('via') == 'MachineTool' and type(value) is str and value.strip()
    else:
        _NEED('via' not in row and kind in _READERS, '不支持的直接回读 UF%d' % key)
        if kind in (11, 12, 17, 18):
            valid = type(value) is list and len(value) == (2 if kind in (11, 17) else 3) and all(map(_number, value))
        elif kind in (13, 14, 15):
            valid = (type(value) is list and len(value) == 2 and _uint(value[0])
                     and type(value[1]) is list and value[0] == len(value[1])
                     and all(({13: _number, 14: lambda x: type(x) is int, 15: _uint}[kind])(v) for v in value[1]))
        else:
            valid = {0: type(value) is bool, 3: type(value) is int, 6: _number(value),
                     9: _uint(value), 10: type(value) is str, 16: _number(value)}[kind]
    _NEED(valid, '实际值类型、读取途径或单位不符 UF%d' % key)


def _boundary():
    return dict(production_release=False, sync_authorized=False, native_verified=False,
                nx_started=False, requires_review=True, usable_as_probe=False)


def _layer(out, name, rows):
    _NEED(type(rows) is list, name + ' 回读容器错误')
    ids, bad = _positions([row.get('id') for row in rows])
    out['positions'][name] = ids
    out['invalid_indices'][name] = bad
    out['repeated_rows'][name] = _duplicates(rows, ids)
    return ids


def _view(out, name, view, source):
    ids, bad = _enum(view, source)
    out['positions'][name] = ids
    out['invalid_indices'][name] = bad
    out['declarations'][name] = dict(source=source, count=view['count'], length=view['length'],
                                    buffer_type=view['buffer_type'], unique_ints=len(ids),
                                    duplicates={k: v for k, v in ids.items() if len(v) > 1})
    return ids


def _validate_native(scope, op, native):
    rec = op['record']
    _NEED(scope['name'] == op['id'] == rec['name'] and rec['tool_id'] == scope['tool_id']
          and rec['builder'] == scope['builder'], '实际工序身份、刀具或构建器不符')
    rows = op['native']
    for row in rows:
        _typed(row)
    # Only index after checking the full row list for duplicates/non-integer aliases.
    values = {key: rows[pos[0]].get('value') for key, pos in native.items()}
    _declared(native, {k: p for k, p in native.items() if rows[p[0]]['inherited']})
    _NEED(values[105] == 'DK-45' and values[106] == rec['subtype'] and values[5600] == rec['tool']
          and values[17] == [rec['feed'], 'mm/min'] and values[4005] == rec['rpm']
          and values[4005] > 0 and values[4013] == 1 and values[4008] == 0,
          '母版、刀具、进给或主轴驱动不符')
    return [v['id'] for v in rows if 'pending' in v]


def _compare_tap(out, tap, scope, rows, native, attrs, reads, req, inh):
    tag = tap['op_tag']
    _SAME(tap['scope'], scope, '观测工序身份')
    _SAME(tap['end_scope'], scope, '结束工序身份')
    _NEED(_tag(tag) and _tag(tap['end_tag']) and tag == tap['end_tag'] != scope['part_tag'],
          '观测起止工序 Tag 不符')
    _declared(req, inh)
    # Inventory iterates in first-declaration order. The original multiplicity
    # has already been preserved separately, including every repeated location.
    _SAME(list(req), list(attrs), '声明与属性行顺序')
    _SAME(list(req), list(native), '声明与回读行顺序')
    _SAME(list(reads), [k for k, p in native.items() if rows[p[0]]['type'] in _READERS],
          '实际 getter 清单、数量或顺序')
    for key, pos in native.items():
        row = rows[pos[0]]
        a = tap['attributes'][attrs[key][0]]
        _NEED(a['source'] in ('cache', 'AskParamAttributes'), '属性来源未核实')
        _SAME(a, dict(id=key, tag=tag, name=row['name'], type=row['type'], source=a['source']),
              '属性与回读 UF%d' % key)
        if key in reads:
            got = tap['reads'][reads[key][0]]
            _NEED('value' in row and 'pending' not in row, '实际读取缺失 UF%d' % key)
            _SAME(got, dict(id=key, tag=tag, reader=_READERS[row['type']], value=row['value']),
                  'getter、工序或结果 UF%d' % key)
    repeated = out['declarations']['required']['duplicates']
    repeated_inh = out['declarations']['inherited']['duplicates']
    out['op_tag'] = tag
    out['attribute_queries'] = [a['id'] for a in tap['attributes'] if a['source'] == 'AskParamAttributes']
    out['attribute_cache_hits'] = [a['id'] for a in tap['attributes'] if a['source'] == 'cache']
    out['inheritance_prefix_checked'] = True
    out['repeated_without_direct_value'] = [k for k in repeated if k not in reads]
    out['single_getter_for_repeated_id'] = [k for k in repeated if k in reads]
    # No conclusion about hidden NX internals or different creation/commit phases.
    if repeated_inh:
        return 'inherited_repeat_pending'
    if out['repeated_without_direct_value']:
        return 'opaque_repeat_pending'
    return 'declaration_repeat_single_observation' if repeated else 'unique_observations'


def observe(scope, op, tap=None):
    """Compare one operation, one phase, one original inventory pass."""
    out = dict(_boundary(), scope=scope, state='rejected', position_base=0, positions={},
               invalid_indices={}, repeated_rows={}, declarations={}, inheritance_prefix_checked=False)
    try:
        _scope(scope)
        rows = op['native']
        native = _layer(out, 'native', rows)
        out.update(native_count=len(rows), inherited_rows=sum(v.get('inherited') is True for v in rows),
                   indirect_rows=sum('via' in v for v in rows))
        if tap is not None:
            attrs = _layer(out, 'attributes', tap['attributes'])
            reads = _layer(out, 'reads', tap['reads'])
            req = _view(out, 'required', tap['required'], _REQUIRED)
            inh = _view(out, 'inherited', tap['inherited'], _INHERITED)
            out['foreign_positions'] = {k: [i for i, r in enumerate(tap[k]) if not _tag(r['tag'])
                                              or r['tag'] != tap['op_tag']] for k in ('attributes', 'reads')}
            _NEED(not any(out['foreign_positions'].values()), '工序外的属性或实参读取')
        _NEED(not any(out['invalid_indices'].values()), '非整数、负数或越界的 UF 索引')
        _NEED(not any(out['repeated_rows'].values()), '出现重复或矛盾的属性、读取或证据行')
        if tap is not None:
            out['inheritance_mismatches'] = [
                dict(id=k, native_position=p[0], inherited_positions=inh.get(k, []))
                for k, p in native.items() if rows[p[0]].get('inherited') is not (k in inh)]
            _NEED(not out['inheritance_mismatches'], '动态继承前缀与回读冲突')
        out['unread_ids'] = _validate_native(scope, op, native)
        if tap is None:
            out['state'] = 'readback_only'
        else:
            out['state'] = _compare_tap(out, tap, scope, rows, native, attrs, reads, req, inh)
    except _ERRORS as exc:
        out['reason'] = str(exc) or type(exc).__name__
    return out


def _bind(root, expected):
    # R10's eleven small receipt hashes. No journal, PRT, logs or path files.
    folder, = (root / 'output').glob('*/reports/Current/XC_*')
    docs, hashes = {}, {}
    for key in receipts._RECEIPTS:
        docs[key], hashes[key] = receipts._read(folder / (key + '.json'))
    batch = receipts._batch(root, folder, docs, hashes, {})
    _SAME(receipts.ncm.digest(hashes), expected, 'R10 原批次小回执摘要')
    request, test = batch['input'], batch['suite'][0]
    plan, pre, state = docs['plan'], docs['preflight'], docs['stages']
    _NEED('bore_feed' not in test and not test.get('isolated') and 'bore_feed' not in state
          and docs['current']['parameters_sha256'] == hashes['parameters']
          and docs['current']['stages_sha256'] == hashes['stages']
          and docs['current']['preflight_sha256'] == hashes['preflight']
          and docs['parameters']['production_release'] is False, '只支持有原始摘要的普通单件批次')
    batch_key = proof.batch_id(request, folder)
    line = int(test['key'].rsplit('_', 1)[1])
    source, records, _ = proof._scope(plan, pre, (test['target'], line))
    ops = docs['parameters']['operations']
    steps = state['csv_frame']['steps']
    child, = state['auxiliary']
    names = [q['name'] for q in records]
    _NEED(len(steps) == 3 and len(ops) == len(set(names)) == 4
          and names == state['operations'] == docs['current']['operations'] == [q['id'] for q in ops]
          and child['derived_from'] == names[2] and child['parent_clsf_sha256'] == steps[2]['clsf_sha256']
          and docs['current']['part_tag'] == plan['analysis']['part_tag'], '母工序、工序顺序或目标件不符')
    scopes = []
    for i, (event, record, op) in enumerate(zip(steps + [child], records, ops)):
        _NEED(record['name'] == event['name'] and event['retained'] is True
              and event['builder'] == proof._BUILDER and event['feature'] == source['feature_id']
              and event['tool'] == record['tool_id'] and all(record[k] == op['record'][k]
                  for k in ('subtype', 'd', 'flutes', 'rpm', 'feed')),
              '工序、特征或原表刀具身份不符')
        if i < 3:
            for key in ('line', 'csv_sha256', 'row_sha256'):
                _SAME(event['source'][key], source['stages'][i][key], '原表 ' + key)
        scopes.append(dict(batch=batch_key, phase=_PHASE, part_tag=docs['current']['part_tag'],
                           ordinal=i, name=record['name'], builder=event['builder'],
                           feature=event['feature'], tool_id=event['tool']))
    return scopes, ops, hashes['parameters']


def _cache_chain(taps):
    # WorkbenchProcess.inspect starts one empty attribute cache for all four.
    known = {}
    for tap in taps:
        for row in tap['attributes']:
            key = row['id']
            observed = [row['name'], row['type']]
            if key in known:
                _NEED(row['source'] == 'cache', '出现额外的参数属性查询 UF%d' % key)
                _SAME(observed, known[key], '缓存属性 UF%d' % key)
            else:
                _NEED(row['source'] == 'AskParamAttributes', '缺少首次参数属性来源 UF%d' % key)
                known[key] = observed


def history(root, expected, *, capture=None, capture_sha256=None):
    out = dict(_boundary(), state='rejected', operations=[])
    try:
        scopes, ops, param_sha = _bind(root, expected)
        out.update(evidence_sha256=expected, parameters_sha256=param_sha)
        taps = [None] * len(scopes)
        _NEED((capture is None) == (capture_sha256 is None), '观测附件和独立摘要须同时提供')
        if capture is not None:
            data, actual = receipts._read(capture)
            _SAME(actual, capture_sha256, '只读观测附件摘要')
            _NEED(data.keys() == {'mode', 'evidence_sha256', 'operations', 'production_release', 'sync_authorized'}
                  and data['mode'] == 'observe' and data['evidence_sha256'] == expected
                  and data['production_release'] is False and data['sync_authorized'] is False,
                  '附件批次或模式错误')
            taps = data['operations']
            _NEED(type(taps) is list and len(taps) == 4 and all(type(t) is dict for t in taps),
                  '观测附件必须含四个独立工序')
            out['capture_sha256'] = actual
        results = [observe(s, op, t) for s, op, t in zip(scopes, ops, taps)]
        out['operations'] = results
        _NEED(all(r['state'] != 'rejected' for r in results), '存在拒绝的工序')
        if capture is not None:
            _NEED(len({t['op_tag'] for t in taps}) == 4, '四道工序复用了同一 Tag')
            _cache_chain(taps)
            if any(r['state'] in ('inherited_repeat_pending', 'opaque_repeat_pending') for r in results):
                out['state'] = 'repeat_pending'
                return out
        out['state'] = 'readback_only' if capture is None else 'observed_review_only'
    except _ERRORS as exc:
        out['reason'] = str(exc) or type(exc).__name__
    return out


def failure(path, expected):
    # Do not parse fragments or combine this batch with ordinary history.
    from verify_bore_diagnostics import inspect
    result = inspect(path, expected_sha256=expected)
    result['raw_declarations_proven'] = False
    result['readback_compared'] = False
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    cmds = p.add_subparsers(dest='command', required=True)
    hist = cmds.add_parser('history')
    hist.add_argument('root', type=Path)
    hist.add_argument('--evidence-sha256', required=True)
    hist.add_argument('--capture', type=Path)
    hist.add_argument('--capture-sha256')
    hist.add_argument('--summary', action='store_true', help='omit full occurrence and attribute source lists')
    fail = cmds.add_parser('failure')
    fail.add_argument('stages', type=Path)
    fail.add_argument('--stages-sha256', required=True)
    args = p.parse_args(argv)
    if args.command == 'history':
        result = history(args.root, args.evidence_sha256,
                         capture=args.capture, capture_sha256=args.capture_sha256)
        if args.summary:
            for row in result['operations']:
                for key in ('positions', 'attribute_queries', 'attribute_cache_hits'):
                    row.pop(key, None)
    else:
        result = failure(args.stages, args.stages_sha256)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
    # All paths are review-only. No return code 0 or consumable trial control.
    return 1 if result['state'] in ('observed_review_only', 'readback_only') else 2


if __name__ == '__main__':
    raise SystemExit(main())
