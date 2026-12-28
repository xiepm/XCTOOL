"""Consumer check for lane 10's XC17 join result, with no native dependencies.

Only counts geometry. No callback is promoted to a native UID or allowed to
supply a feed to another movement. The R17 coverage remains immutable.
"""
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import NamedTuple

import WorkbenchCsvCallbackCoverage as geometry


class Counts(NamedTuple):
    operation: str
    anchors: int
    segments: int
    arcs: int
    callbacks: int
    literal_mm_min: int
    standard_unknown: int


@dataclass(frozen=True)
class Comparison:
    counts: tuple
    mapped_lines: tuple
    unknown_lines: tuple
    entry_pending: int
    native_uid_count: int = 0
    production_release: bool = False
    state: str = 'needs_review'


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _number(text):
    _require(isinstance(text, str) and len(text) <= 64, '回调数值不是原始字符串')
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError('回调原值无效') from exc
    _require(value.is_finite(), '回调非有限数值')
    return value


def _same_arc(first, end):
    _require(set(first) == set(end), '同弧回调字段不完整')
    for key, value in first.items():
        if value != end[key]:
            _require(key in ('x', 'y', 'z', 'value', 'engage_value', 'first_cut_value')
                     and _number(value) == _number(end[key]), '同弧两处原值冲突 ' + key)


def _point(p, item, op, ordinal, point, serial, grid):
    record = op.row['record']
    prefix = op.start_line-1
    fetch = lambda i: grid.rows[i-1].rstrip(b'\r\n').decode('gb18030')
    before = prefix+p.previous if p.previous is not None else None
    kind = ('anchor' if before is None else 'arc' if p.circle else
            'rapid' if p.standard == 'RAPID' else 'linear')
    mode = {'anchor': 'RAPID', '未知': 'unknown'}.get(p.standard, p.standard)
    _require((item['operation'], item['ordinal'], item['label'], item['tool'], item['tool_id']) ==
             (op.name, ordinal, op.row['label'], record['tool'], record['tool_id']), '跨工序或刀具错配')
    _require((item['line'], item['previous'], item['batch_line'], item['batch_previous']) ==
             (p.line, p.previous, p.batch_line, before) and item['native_event_uid'] is None,
             '运动段行号或原生身份不符')
    _require((item['kind'], item['standard_mode'], item['start'], item['end']) ==
             (kind, mode, fetch(before) if before else None, fetch(p.batch_line))
             and item['circle_word'] == p.circle and item['circle'] == (p.line-1 if p.circle else None),
             '首点、圆弧或相邻端点发生变化')
    calls = item['calls']
    sites = ('arc_before', 'arc_endpoint') if p.circle else (kind,)
    _require(len(calls) == len(sites), '单个刀位的回调数不符')
    for site, call in zip(sites, calls):
        serial += 1
        _require(all(type(call[k]) is int for k in ('serial', 'ordinal', 'point'))
                 and (call['serial'], call['ordinal'], call['point'], call['site']) ==
                     (serial, ordinal, point, site), '回调重号、失标或位置歧义')
        allowed = {'MOM_circular_move'} if p.circle else {'MOM_linear_move'}
        if kind in ('anchor', 'rapid'):
            allowed.add('MOM_rapid_move')
        if kind == 'anchor':
            allowed.update(('MOM_initial_move', 'MOM_first_move'))
        _require(call['caller'] == ('MOM_circular_move' if site == 'arc_before' else 'GOTO_output')
                 and call['motion'] in allowed, '回调调用位置与圆弧不符')
        raw = call['raw']
        _require((raw['path'], raw['tool']) == (op.row['label'], record['tool'])
                 and all(abs(_number(raw[k])-Decimal(str(v))) <= Decimal('0.00005')
                         for k, v in zip(('x','y','z'), p.end)), '回调目标坐标、工序或刀具漂移')
    if p.circle:
        _same_arc(calls[0]['raw'], calls[1]['raw'])
    raw = calls[-1]['raw']
    is_rate = item['programmed_mm_min'] is not None
    if mode == 'F':
        _require(abs(_number(item['word'].split('/')[-1].split(',')[-1])-
                     _number(raw['value'])) <= Decimal('0.00005'), '标准指令与编程值不同')
    if mode == 'RAPID':
        _require(raw['role'] in ('RAPID','TRAVERSAL') and _number(raw['value']) == 0
                 and not is_rate and item['status'] == 'rapid', '快移不能产生编程进给')
    elif is_rate:
        _require(raw['unit'] == 'MMPM' and _number(raw['value']) > 0
                 and _number(item['programmed_mm_min']) == _number(raw['value'])
                 and item['status'] == 'programmed_only', '跨单位、跨段或无直接编程依据')
    else:
        _require(item['status'] in ('unverified','reference_unverified','reference_conflict'),
                 '无标记段被计为有值')
    return serial, is_rate


def _ranges(points, first):
    """The event unit and the current CLSF word have different lifetimes."""
    word = source = unit = unit_line = rapid = None
    for p in points:
        if p.command:
            source, word = p.command_line-first+1, p.command
            if word == 'RAPID':
                rapid, unit, unit_line = (source, p.line), None, None
            elif ',' in word:
                unit, unit_line = word[7:].split(',')[0], source
        yield source, word, unit, unit_line, rapid
        if word == 'RAPID':
            source = word = None


def compare(coverage, ledger, joined, *, ticket, callback_sha256):
    """Compare an already parsed sidecar with all immutable named CLSF points.

    Accepts a test join or returned capture only for positional diagnostics.
    The parent remains responsible for auditing the actual collection ticket.
    """
    geometry.verify_trace(coverage, ledger)
    grid = ledger.geometry
    _require(joined['ticket'] == ticket and joined['callback_sha256'] == callback_sha256
             and joined['cls_sha256'] == grid.named_sha256
             and joined['saved_sha256'] == coverage.scope.standard.saved_sha256
             and joined['state'] == 'needs_review' and joined['production_release'] is False
             and joined['intervention'] is False, '回调、保存件或试算边界不符')
    operations = joined['operations']
    _require(tuple(operations) == tuple(joined['summary']) == tuple(op.name for op in coverage.baseline.operations),
             '工序集合或顺序变化')
    index = serial = 0
    counts, mapped = [], []
    for ordinal, op in enumerate(coverage.baseline.operations, 1):
        group = operations[op.name]
        _require((group['name'], group['tool_id'], group['label'], group['first_line']) ==
                 (op.name, op.row['record']['tool_id'], op.row['label'], op.start_line)
                 and len(group['segments']) == len(op.moves), '工序身份、首行或运动段数不符')
        serial += 1  # Begin record
        calls_before = serial
        rates = arcs = unknown = 0
        seq = grid.points[index:index+len(op.moves)+1]
        ranges = _ranges(seq, op.start_line)
        for point, item in enumerate((group['anchor'], *group['segments']), 1):
            p = grid.points[index]
            index += 1
            _require((item['source'], item['word'], item['unit'], item['unit_line'], item['recent_rapid'])
                     == next(ranges), '进给作用范围、单位行或快移边界变化')
            serial, literal = _point(p, item, op, ordinal, point, serial, grid)
            _require((p.previous is None) == (point == 1), '起点被挪作入段')
            rates += int(literal)
            arcs += int(p.circle is not None)
            unknown += int(p.standard == '未知')
            if p.previous is not None:
                mapped.append(p.key)
        _require(p.batch_line < group['last_line'] <= len(grid.rows) and
                 grid.rows[group['last_line']-1].rstrip(b'\r\n') == b'END-OF-PATH',
                 '结束行不是该工序结束标识')
        _require(group['last_line'] == (grid.points[index].batch_line-grid.points[index].line
                                       if index < len(grid.points) else len(grid.rows)), '工序范围交叉')
        count = Counts(op.name, 1, len(op.moves), arcs, serial-calls_before, rates, unknown)
        actual = joined['summary'][op.name]
        _require(count.callbacks == 1+count.segments+arcs and
                 actual['rapid'] == sum(p.standard == 'RAPID' for p in seq) and
                 actual['feed'] == sum(p.standard == 'F' for p in seq) and
                 (actual['anchors'], actual['segments'], actual['arcs'], actual['callbacks'], actual['unknown']) ==
                 (1, count.segments, arcs, count.callbacks, unknown)
                 and actual['statuses'] == dict(Counter(s['status'] for s in group['segments'])),
                 '回调覆盖率分母不符')
        counts.append(count)
        serial += 1  # End record
    _require(index == len(grid.points) and len(mapped) == len(set(mapped)) == len(grid.legs),
             '运动几何漏项或重复')
    return Comparison(tuple(counts), tuple(mapped), coverage.baseline.unknown_feed_lines,
                      len(coverage.entry_review.unresolved))
