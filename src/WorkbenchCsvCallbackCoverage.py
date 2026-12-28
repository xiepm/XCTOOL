"""Read-only, consumer-side geometry ledger for the frozen CSV replay.

Positions are computed before looking at any callback. Raw R8 labels have
no native motion UID. Even identical labels cannot be silently paired.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import math
from pathlib import Path
from typing import NamedTuple

import WorkbenchCsvBatchReplay as replay


def _need(ok, why):
    if not ok:
        raise ValueError(why)


class Point(NamedTuple):
    operation: str
    line: int
    batch_line: int
    previous: object
    start: object
    end: tuple
    circle: object
    command_line: int
    command: str
    standard: str

    @property
    def key(self):
        return self.operation, self.line, self.batch_line


@dataclass(frozen=True)
class Geometry:
    named_sha256: str
    rows: tuple
    points: tuple

    @property
    def legs(self):
        return tuple(p for p in self.points if p.previous is not None)


def geometry(standard, named):
    """Rebuild all discrete GOTO intervals, including nonselected operations."""
    _need(sha256(named).hexdigest() == standard.scope.standard.named_sha256, '命名刀位摘要不符')
    rows = tuple(named.splitlines(keepends=True))
    points = []
    index = 0
    for op in standard.baseline.operations:
        head = 'TOOL PATH/' + op.row['label'] + ',TOOL,' + op.row['record']['tool']
        _need(op.start_line == index+1 and rows[index].rstrip(b'\r\n').decode('gb18030') == head,
              '工序开头或刀具错位')
        previous = start = circle = cmd = None
        count = 0
        while index < len(rows):
            text = rows[index].rstrip(b'\r\n').decode('gb18030')
            index += 1
            local = index-op.start_line+1
            if text == 'END-OF-PATH':
                break
            if text == 'RAPID' or text.startswith('FEDRAT/'):
                _need(cmd is None and circle is None, '单步多条进给或跨过圆弧')
                cmd = (index, text)
            elif text.startswith('CIRCLE/'):
                _need(circle is None and previous is not None, '圆弧缺起点或一段多弧')
                circle = text
            elif text.startswith('GOTO/'):
                xyz = tuple(float(v) for v in text[5:].split(','))
                _need(len(xyz) in (3, 6) and all(map(math.isfinite, xyz)), '非有限刀位')
                entry, word = cmd if cmd else (index-int(circle is not None), '')
                _need(entry == index-int(cmd is not None)-int(circle is not None), '命令位置不唯一')
                if previous is None:
                    _need(word == 'RAPID' and xyz[3:] == (0., 0., 1.), '缺独立起点')
                    mode = 'anchor'
                else:
                    m = op.moves[count]
                    count += 1
                    _need((previous, local, start, xyz[:3]) == (m.start_line, m.line, m.start, m.end)
                          and (circle is not None) == (m.kind in ('圆弧', '螺旋'))
                          and (word == 'RAPID') == (m.mode == 'RAPID'), '回调几何与原始运动不符')
                    mode = m.mode
                points.append(Point(op.name, local, index, previous, start, xyz[:3], circle,
                                    entry, word, mode))
                previous, start, circle, cmd = local, xyz[:3], None, None
        _need(text == 'END-OF-PATH' and count == len(op.moves) and circle is cmd is None, '工序结尾不符')
    _need(index == len(rows), '工序范围之外的刀位')
    result = Geometry(standard.scope.standard.named_sha256, rows, tuple(points))
    _need(tuple(p.key for p in result.legs if p.standard == '未知') == standard.baseline.unknown_feed_lines,
          '原始未知段逐点清单变化')
    return result


class Callback(NamedTuple):
    position: int
    fields: tuple


def _match(point, group):
    if not group:
        return 'missing'
    if point.previous is None:
        return 'anchor_callback'
    if len(group) > 1:
        # No phase or native identity exists in R8. Keep every original record.
        return 'duplicate_same' if len({c.fields for c in group}) == 1 else 'duplicate_conflict'
    if group[0].position != point.command_line:
        return 'late'
    raw = group[0].fields
    if len(raw) < 3 or len(raw) != (5 if raw[0] in ('ENGAGE', 'FIRSTCUT') else 3):
        return 'bad_format'
    if raw[1] != 'MMPM':
        return 'unit_unverified'
    try:
        value = float(raw[2])
    except ValueError:
        return 'rate_unverified'
    if not math.isfinite(value) or value <= 0:
        return 'rate_unverified'
    if point.standard == 'RAPID':
        return 'rapid_conflict'
    return 'single_position'


@dataclass(frozen=True)
class Ledger:
    geometry: Geometry
    observed_sha256: str
    marks: tuple
    states: tuple

    @property
    def totals(self):
        return dict(Counter(state for p, state in zip(self.geometry.points, self.states)
                            if p.previous is not None))

    @property
    def arc_totals(self):
        return dict(Counter(state for p, state in zip(self.geometry.points, self.states) if p.circle))

    @property
    def unambiguous_positions(self):
        return tuple(p.key for p, state in zip(self.geometry.points, self.states) if state == 'single_position')

    @property
    def native_uid_count(self):
        # R8 records no native movement UID.
        return 0

    @property
    def production_release(self):
        return False


def diagnose(grid, observed):
    """Structural counts only. No approval or new feed evidence is returned."""
    slot = {i: p.batch_line for p in grid.points for i in range(p.command_line, p.batch_line+1)}
    marks = defaultdict(list)
    index = 0
    for raw in observed.splitlines(keepends=True):
        if raw.startswith(b'$$ XCFEED '):
            position = index+1
            _need(position in slot, '标记跨工序、悬空或脱离运动')
            words = tuple(raw.rstrip(b'\r\n').decode('ascii').split(' ')[2:])
            marks[slot[position]].append(Callback(position, words))
        else:
            _need(index < len(grid.rows) and raw == grid.rows[index], '非标记刀位字节或顺序变化')
            index += 1
    _need(index == len(grid.rows), '刀位缺尾或失标后正文变化')
    groups = tuple(tuple(marks[p.batch_line]) for p in grid.points)
    return Ledger(grid, sha256(observed).hexdigest(), groups,
                  tuple(_match(p, group) for p, group in zip(grid.points, groups)))


def verify_trace(coverage, ledger):
    """Every credited R17 line must have its own original marker and geometry."""
    legs = ledger.geometry.legs
    trajectory = tuple(coverage.trace())
    standard = coverage.scope.standard
    _need(ledger.geometry.named_sha256 == standard.named_sha256 and
          ledger.observed_sha256 == (standard.observed_sha256 or standard.named_sha256),
          '绑定的标记文件或命名刀位摘要变化')
    _need(len(trajectory) == len(legs) and coverage.entry_review is coverage.baseline.entry_review,
          '整批轨迹或装配判定变化')
    _need(len(ledger.marks) == len(ledger.states) == len(ledger.geometry.points), '回调范围截断')
    accepted = []
    by_line = {}
    counts = Counter()
    for p, state, marks in zip(ledger.geometry.points, ledger.states, ledger.marks):
        _need(state not in ('duplicate_same', 'duplicate_conflict', 'anchor_callback', 'late', 'bad_format'),
              '结构拒绝 ' + p.operation + ' L%d ' % p.line + state)
        by_line[p.batch_line] = (state, marks)
        counts[p.operation] += len(marks)
    _need(dict(counts) == dict(coverage.scope.observed_counts), '跨工序事件分布变化')
    for p, move in zip(legs, trajectory):
        _need(p.key == (move.operation, move.line, move.batch_line)
              and (p.previous, p.start, p.end, p.standard) ==
                  (move.previous, move.start, move.end, move.standard_mode), '几何端点或标准模式错位')
        if move.evidence == 'R8':
            state, group = by_line[p.batch_line]
            _need(state == 'single_position' and p.standard == '未知' and move.source_line == p.line
                  and move.programmed_mm_min == float(group[0].fields[2]), '脱离事件的进给补证')
            accepted.append(p.key)
    credited = set(accepted)
    _need(tuple(accepted) == coverage.resolved_feed_lines and len(credited) == len(accepted)
          and tuple(p.key for p in legs if p.standard == '未知' and p.key not in credited)
          == coverage.unknown_feed_lines, '重复补证或待核分母不符')
    return tuple(accepted)


def inspect(folder, meta, **options):
    """Re-run the unchanged R17 gate. Count only after its full overlay check."""
    import WorkbenchCsvMotionTrace as trace

    coverage = replay.replay_with_events(folder, meta, **options)
    root, = (p for p in (Path(folder).absolute()/'output').glob('*/reports/Current/XC_*') if p.is_dir())
    selected = coverage.scope.standard
    raw = trace._small(root/'named.cls', selected.named_sha256)
    observed = raw
    if options.get('native_dir') is not None:
        source = Path(options['native_dir']).absolute()/('observed_' + selected.saved_sha256 + '.cls')
        observed = trace._small(source, selected.observed_sha256)
    ledger = diagnose(geometry(coverage, raw), observed)
    verify_trace(coverage, ledger)
    return coverage, ledger
