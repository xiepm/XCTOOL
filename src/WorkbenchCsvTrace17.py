"""XC17 consumer. Offline bytes and a returned controller ticket are disjoint.

The original R17 baseline and the reader-owned raw records remain intact.
No code here issues a ticket or calls a launcher, a journal, or NX.
"""
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from importlib import import_module
from importlib.util import find_spec
import json
import math
from pathlib import Path
import re
from typing import NamedTuple

import WorkbenchCsvCallbackAudit as audit
import WorkbenchCsvRowCounts as rows


OBSERVER = 'a634429c21341a468cb59ffd8151945d84b2fe37d9aa7d0147fb38fec55abeb2'
LAUNCHER = '0e80f8b4de61b12a97d797c718f77b3be3e4547a8514de8a9fc955d17c785681'
FIELDS = ('path', 'tool', 'x', 'y', 'z', 'role', 'unit', 'value',
          'engage_unit', 'engage_value', 'first_cut_unit', 'first_cut_value')
SLOTS = {'ENGAGE': 11, 'RETRACT': 12, 'APPROACH': 13, 'TRAVERSAL': 16,
         'CUT': 17, 'FIRSTCUT': 18, 'STEPOVER': 19}
HELD = ('production_release', 'intervention', 'regenerate_requested', 'save_requested', 'post_requested')
READBACK = {'11': 'Engage', '13': 'Approach', '17': 'Cut', '18': 'FirstCut'}
Q = Decimal('0.00005')


def _need(ok, why):
    if not ok:
        raise ValueError(why)


def _small(path, pin=None):
    _need(path.is_file() and path.resolve() == path and path.stat().st_nlink == 1
          and path.stat().st_size <= 2_000_000, '小回执缺失、链接或超限 ' + path.name)
    with path.open('rb') as f:
        buf = f.read(2_000_001)
    _need(len(buf) <= 2_000_000 and (pin is None or sha256(buf).hexdigest() == pin),
          '文件或独立摘要不符 ' + path.name)
    return buf


def _reader():
    spec = find_spec('verify_corner_callbacks')
    _need(spec is not None and spec.origin, '需在导入路径提供 10 组 R17 scripts')
    _small(Path(spec.origin), OBSERVER)
    return import_module('verify_corner_callbacks')


def _owner(reader, launcher):
    # The R17 launcher checks ENTRY against this exact path in both ticket()
    # and preflight(). Matching bytes in integration/tests are not enough.
    lane = Path(__file__).resolve().parents[2]/'10'
    _need(Path(reader.__file__).absolute() == lane/'scripts/verify_corner_callbacks.py'
          and launcher == lane/'tests/Lane10FeedTrace.py',
          '正式交回须优先导入 10/scripts 与 10/tests，Lane10FeedTrace.py ENTRY 不符')
    return lane


class Position(NamedTuple):
    line: int
    batch_line: int
    tsv_line: int
    point: int
    role: str
    uf: object
    programmed: object
    comparison: str
    definition: str


@dataclass(frozen=True)
class Review:
    baseline: object
    counts: tuple
    calls: dict
    positions: tuple
    audited: bool
    callback_sha256: str
    receipt_sha256: object
    state: str = 'needs_review'
    production_release: bool = False
    intervention: bool = False

    @property
    def unknown_feed_lines(self):
        return self.baseline.unknown_feed_lines

    @property
    def entry_review(self):
        return self.baseline.entry_review

    @property
    def reasons(self):
        return dict(Counter(s.comparison for s in self.positions))


def _numeric(text):
    _need(isinstance(text, str) and len(text) <= 64 and
          re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,2})?', text),
          '数值无效')
    return Decimal(text)


def _wire(raw, ticket, base, ledger):
    """Independent physical-line index, including header, B/F/E/Z and both arc sites."""
    _need(type(raw) is bytes and 0 < len(raw) <= 2_000_000
          and raw.endswith(b'\n') and b'\r' not in raw, 'callbacks.tsv 截断、非 LF 或超限')
    lines = raw[:-1].decode('ascii').split('\n')
    _need(lines[0].split('\t') == ['XC17', ticket, base.scope.standard.saved_sha256],
          'TSV L1 ticket/saved_sha256 不符')
    serial, pos = 0, 0
    calls = {}
    location = ''

    def take(kind, ordinal, size):
        nonlocal serial, location
        serial += 1
        row = lines[serial].split('\t') if serial < len(lines) else ()
        _need(len(row) == size and row[:3] == [kind, str(serial), str(ordinal)],
              f'TSV L{serial+1} {location} {kind} serial/ordinal 或列数不符')
        return row[3:]

    def decode(token):
        if token == '-':
            return None
        _need(len(token) <= 1024 and re.fullmatch(r'(?:[0-9a-f]{2})*', token), '非规范十六进制')
        text = bytes.fromhex(token).decode('utf8')
        _need(not any(c in text for c in '\r\n\t\x00'), '原值有控制符')
        return text

    def number(record, field, at):
        try:
            return _numeric(record[field])
        except ValueError as exc:
            raise ValueError(at+' '+field+' '+str(exc)) from exc

    for order, op in enumerate(base.baseline.operations, 1):
        label, tool = op.row['label'], op.row['record']['tool']
        location = op.name
        _need(list(map(decode, take('B', order, 5))) == [label, tool], f'TSV L{serial+1} B path/tool')
        points = ledger.geometry.points[pos:pos+len(op.moves)+1]
        _need(len(points) == len(op.moves)+1, op.name+' 缺少独立几何')
        ranges = audit._ranges(points, op.start_line)
        for n, p in enumerate(points, 1):
            active_unit = next(ranges)[2]
            pos += 1
            location = f'{op.name} L{p.line} 整批 L{p.batch_line}'
            first = None
            for caller in (('MOM_circular_move', 'GOTO_output') if p.circle else ('GOTO_output',)):
                num, site, motion, *tokens = take('F', order, 18)
                at = f'TSV L{serial+1} {location}'
                motions = {'MOM_circular_move'} if p.circle else {'MOM_linear_move'}
                if p.standard in ('anchor', 'RAPID'):
                    motions.add('MOM_rapid_move')
                if p.standard == 'anchor':
                    motions.update(('MOM_initial_move', 'MOM_first_move'))
                _need(num == str(n) and site == caller and motion in motions, at+' point/caller/motion 不符')
                values = {}
                for key, token in zip(FIELDS, tokens):
                    try:
                        values[key] = decode(token)
                    except ValueError as exc:
                        raise ValueError(at+' '+key+' '+str(exc)) from exc
                _need((values['path'], values['tool']) == (label, tool), at+' path/tool 不符')
                if first is not None:
                    try:
                        audit._same_arc(first, values)
                    except ValueError as exc:
                        raise ValueError(at+' '+str(exc)) from exc
                for axis, target in zip(('x', 'y', 'z'), p.end):
                    _need(abs(number(values, axis, at)-Decimal(str(target))) <= Q, at+' '+axis+' 坐标不符')
                value = number(values, 'value', at)
                role = values['role']
                _need(role and re.fullmatch('[A-Z0-9_]+', role), at+' role 缺失或无效')
                if p.standard in ('anchor', 'RAPID'):
                    _need(role in ('RAPID', 'TRAVERSAL') and value == 0, at+' RAPID role/value 不符')
                else:
                    _need(role != 'RAPID' and value > 0, at+' 非快移 role/value 不符')
                if p.standard == 'F':
                    rate = op.moves[n-2].feed
                    _need(abs(value-Decimal(str(rate))) <= Q, at+' value 与 FEDRAT 不符')
                    if active_unit and values['unit'] not in (None, '', 'NONE', 'NA'):
                        _need(values['unit'] == active_unit, at+' unit 与 FEDRAT 不符')
                if role in ('ENGAGE', 'FIRSTCUT') and values['unit'] == 'MMPM':
                    key = 'engage' if role == 'ENGAGE' else 'first_cut'
                    ref = values[key+'_value']
                    if values[key+'_unit'] == 'MMPM' and ref and ref != 'NA':
                        number(values, key+'_value', at)
                first = values
                calls[serial] = (order, n, caller, motion, values)
        end = take('E', order, 6)
        _need(end[0] == str(n) and list(map(decode, end[1:])) == [label, tool],
              f'TSV L{serial+1} E point/path/tool 不符')
    take('Z', order, 3)
    _need(serial+1 == len(lines) and pos == len(ledger.geometry.points), 'TSV Z 后有尾随内容或缺段')
    return calls


def _refs(base):
    ops = base.baseline.operations
    return dict(operations=[o.name for o in ops], labels={o.name: o.row['label'] for o in ops},
                tools=[{k: o.row['record'][k] for k in ('tool', 'tool_id', 'd')} for o in ops],
                cls_sha256=base.scope.standard.named_sha256, saved_sha256=base.scope.standard.saved_sha256)


def _definition(builder, slot):
    if builder is None:
        return 'offline'
    if str(slot) not in READBACK:
        return 'not_observed'
    row = builder[str(slot)]
    return 'self_defined' if row['self_defined'] else 'inherited_or_external'


def _positions(base, data, builder):
    name = base.scope.standard.original.name
    op, = (o for o in base.baseline.operations if o.name == name)
    rates = dict(base.scope.standard.rates)
    items = data['operations'][name]['segments']
    for m, item in zip(op.moves, items):
        if m.mode != '未知':
            continue
        call = item['calls'][-1]
        raw = call['raw']
        slot = SLOTS.get(raw['role'])
        rate = rates.get(slot)
        status = item['status']
        numerical = None
        if status == 'programmed_only':
            _need(raw['unit'] == 'MMPM' and _numeric(raw['value']) > 0 and slot is not None,
                  '无直接 MMPM 编程值')
            numerical = _numeric(raw['value'])
            if slot != m.role and not (slot == 18 and m.first_candidate):
                status = 'role_conflict'
            elif type(rate) not in (float, int):
                status = 'parameter_unverified'
            elif abs(numerical-Decimal(str(rate))) > Q:
                status = 'uf_conflict'
            elif slot in (11, 18):
                key = 'engage' if slot == 11 else 'first_cut'
                status = ('numeric_match' if raw[key+'_unit'] == 'MMPM' and
                          abs(_numeric(raw[key+'_value'])-Decimal(str(rate))) <= Q else 'reference_conflict')
            else:
                status = 'numeric_match'
        yield Position(m.line, op.batch_line(m), call['serial']+1, call['point'], raw['role'],
                       slot, numerical, status, _definition(builder, slot))


def _check(base, ledger, joined, raw, ticket, pin, *, builder=None, receipt=None):
    _need(joined['audited'] is (receipt is not None), '回调来源与审核状态不一致')
    check = audit.compare(base, ledger, joined, ticket=ticket, callback_sha256=pin)
    for op in joined['operations'].values():
        for item in (op['anchor'], *op['segments']):
            for call in item['calls']:
                n = call['serial']
                _need(raw[n] == tuple(call[k] for k in ('ordinal', 'point', 'caller', 'motion', 'raw')),
                      f'TSV L{n+1} 回调原字段或原文精度被改写')
    positions = tuple(_positions(base, joined, builder))
    _need(tuple((p.line, p.batch_line) for p in positions) ==
          tuple((s.line, s.batch_line) for s in base.scope.standard.unknown), '所选工序原始未知分母不符')
    return Review(base.baseline, check.counts, joined['operations'], positions, joined['audited'], pin, receipt)


def offline(pair, *, ticket, before, observed, after, callbacks, callback_sha256):
    """Use the pure peer parser. The output can never be an audited capture."""
    base, ledger = pair
    _need(not base.scope.standard.observed_sha256 and rows._sha(callback_sha256)
          and sha256(callbacks).hexdigest() == callback_sha256, '不得混入 R8 或替换 TSV 摘要')
    wire = _wire(callbacks, ticket, base, ledger)
    data = _reader().join(before, observed, after, callbacks, _refs(base), ticket)
    return _check(base, ledger, data, wire, ticket, callback_sha256)


def _session(standard, refs, observed, builders):
    # Pure same-session checks only. No R8 marker reader or private replay.
    from WorkbenchCsvEventScope import _tags

    names = refs['operations']
    _tags(observed['initial'], observed['final'], refs['tools'], names)
    _need(set(builders) == {names[1], names[-1]}, '两道 Builder 键不符')
    for snap in observed['initial']:
        name = snap['name']
        op = standard['operations'][name]
        op.update(operation_tag=snap['tag'], tool_tag=snap['tool_tag'], station_tag=snap['station_tag'])
        if name not in builders:
            continue
        builder = builders[name]
        _need(set(builder) == {'name', 'op', 'optimize', *READBACK}, name+' Builder 槽位集合不符')
        _need(builder['name'] == name and rows._equal(builder['op'], snap['tag'])
              and isinstance(builder['optimize'], str), name+' Builder 工序串用')
        for slot, label in READBACK.items():
            row = builder[slot]
            _need(row['label'] == label and type(row['owner']) is int and row['owner'] > 0
                  and isinstance(row['unit'], str) and row['unit'] and type(row['value']) in (int, float)
                  and math.isfinite(row['value']) and type(row['inherited']) is bool
                  and type(row['builder_inherited']) is bool and row['self_defined'] is
                  (row['owner'] == snap['tag'] and not row['inherited'] and not row['builder_inherited']),
                  name+' UF'+slot+' 的定义者、单位或继承矛盾')


def _returned(pair, reader, home, ticket, pin):
    base, ledger = pair
    _need(not base.scope.standard.observed_sha256 and rows._sha(pin), '需要独立交回摘要和无标记基线')
    def doc(path, expected=None):
        return json.loads(_small(path, expected), object_pairs_hook=rows._unique)

    result = doc(home.parents[1]/'result.json')
    tokens = [x for x in result['summary'].split() if x.startswith('receipt_sha256=')]
    _need(result['id'] == ticket and result['lane'] == '10' and result['production_release'] is False
          and tokens == ['receipt_sha256='+pin], '独立交回凭据或摘要不符')
    receipt = doc(home/'receipt.json', pin)
    task = receipt['ticket']
    _need(task['id'] == ticket and task['script'] == LAUNCHER and Path(task['output']) == home
          and receipt['schema'] == 'XC17_FEED_TRACE' and receipt['status'] == 'CAPTURED_REVIEW'
          and receipt['exited'] is True and type(receipt['rc']) is int and receipt['rc'] == 0
          and all(receipt[k] is False for k in HELD), '非本次 XC17 正常交回')
    # The authoritative interface must succeed. A local join alone cannot enter here.
    data = reader.returned(ticket)
    _need(data.get('audited') is True, 'returned 缺正式审核')
    files = receipt['artifacts']
    job = doc(home/'launch.json', files['launch.json'])
    ob = doc(home/'observation.json', files['observation.json'])
    builders = doc(home/'builder.json', files['builder.json'])
    refs = job['refs']
    _need(rows._equal(job['ticket'], task) and rows._equal(ob['ticket'], task)
          and ob['status'] == 'RECORDED' and ob['closed'] is True and ob['copy_unchanged'] is True
          and rows._equal(ob['builder'], builders) and rows._equal(builders, receipt['builder'])
          and all(item[k] is False for item in (ob, refs) for k in HELD), '观察前后身份或放行边界变化')
    expected = dict(_refs(base), evidence_sha256=base.baseline.evidence_sha256,
                    summary_sha256=base.baseline.summary_sha256, original_cls=base.entry_review.clsf_sha256,
                    launcher=LAUNCHER, observer=OBSERVER)
    for key, value in expected.items():
        _need(rows._equal(value, refs.get(key)), 'launch.refs.'+key+' 与原表批次不符')
    paths = ('before.cls', 'trace_'+expected['saved_sha256']+'.cls', 'after.cls', 'callbacks.tsv')
    _need(ob['files'] == {k: files[k] for k in (*paths, 'builder.json')}
          and all(rows._sha(files[k]) for k in (*paths, 'builder.json', 'launch.json', 'observation.json')),
          '独立 TSV、刀位或观察摘要不符')
    before, during, after, tsv = (_small(home/k, files[k]) for k in paths)
    wire = _wire(tsv, ticket, base, ledger)
    check = reader.join(before, during, after, tsv, refs, ticket)
    _need(check['audited'] is False and rows._equal(check['summary'], receipt['counts']), '独立重放计数不符')
    _session(check, refs, ob, builders)
    # Project only documented return metadata onto our independent comparison.
    # The offline object cannot be returned as an audited result.
    extra = dict(audited=True, receipt_sha256=pin, launcher_sha256=LAUNCHER, observer_sha256=OBSERVER,
                 evidence_sha256=base.baseline.evidence_sha256)
    for key, value in dict(check, **extra).items():
        _need(rows._equal(value, data.get(key)), 'returned.'+key+' 与原始文件不符')
    _small(home/'receipt.json', pin)
    return _check(base, ledger, data, wire, ticket, files['callbacks.tsv'],
                  builder=builders[base.scope.block.name], receipt=pin)


def returned(pair, *, ticket, receipt_sha256):
    """Only for the controller after a completed lane 10 XC17 return."""
    _need(re.fullmatch(r'10-batch-[0-9a-f]{12}', ticket), '非 10 组观察身份')
    reader = _reader()
    spec = find_spec('Lane10FeedTrace')
    lane = _owner(reader, Path(spec.origin) if spec is not None and spec.origin else None)
    _small(lane/'tests/Lane10FeedTrace.py', LAUNCHER)
    home = lane.parent/'software'/ticket/'output'/'XC10_Open40_trace17'
    return _returned(pair, reader, home, ticket, receipt_sha256)
