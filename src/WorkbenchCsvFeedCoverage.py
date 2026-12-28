"""Endpoint-only R8 evidence alongside the unchanged CSV replay.

A second scan counts gaps directly from the named CLSF. A proof belongs
to one observed GOTO, never to a modal interval or a swept-volume check.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
import math
from typing import NamedTuple


class EventEvidenceError(ValueError):
    """A rejected overlay can never erase the valid baseline."""

    def __init__(self, baseline, error):
        self.baseline = baseline
        super().__init__('独立运动证据拒绝，保留标准待核项 · ' + str(error))


class Leg(NamedTuple):
    previous: int
    line: int
    start: tuple
    end: tuple
    rapid: tuple
    mode: str
    cause: str


def _scan(lines):
    """Count from raw commands, without using Move.source or Move.feed."""
    active = None
    previous, start, rapid, pending = None, None, (), []
    anchored = False
    gap = 'no_feed_anchor'
    for i, word in enumerate(lines, 1):
        if word.startswith('TOOL PATH/') or word == 'END-OF-PATH':
            active, previous, start, rapid, pending = None, None, None, (), []
            anchored, gap = False, 'no_feed_anchor'
        elif word == 'RAPID' or word.startswith('FEDRAT/'):
            pending.append((i, word))
        elif word.startswith('GOTO/'):
            point = tuple(float(s) for s in word[5:].split(','))
            if len(point) not in (3, 6) or not all(map(math.isfinite, point)):
                raise ValueError('刀位坐标无效')
            end = point[:3]
            if len(pending) > 1:
                # Even identical repeated commands need independent disambiguation.
                active, rapid, gap = None, (), 'multiple_commands'
            elif pending:
                source, cmd = pending[0]
                if cmd == 'RAPID':
                    active, rapid, gap = None, (source, i), 'no_resend'
                else:
                    fields = cmd[7:].split(',')
                    explicit = len(fields) == 2 and fields[0] == 'MMPM'
                    same_unit = len(fields) == 1 and active is not None
                    value = float(fields[-1])
                    active = value if (explicit or same_unit) and math.isfinite(value) and value > 0 else None
                    rapid, gap = (), 'unit_or_feed_unverified'
            mode = 'RAPID' if rapid and rapid[1] == i else 'F' if active is not None else '未知'
            if previous is None:
                anchored = mode == 'RAPID' and point[3:] == (0., 0., 1.)
            else:
                cause = '' if mode != '未知' else gap
                if not anchored:
                    mode, cause = '未知', 'missing_first_point'
                elif start == end:
                    mode, cause = '未知', 'ambiguous_endpoints'
                yield Leg(previous, i, start, end, rapid, mode, cause)
            previous, start, pending = i, end, []


class Decision(NamedTuple):
    operation: str
    previous: int
    line: int
    batch_line: int
    color: int
    rapid: tuple
    reason: str
    programmed_mm_min: object

    @property
    def key(self):
        return self.operation, self.line, self.batch_line


class TracedMove(NamedTuple):
    operation: str
    previous: int
    line: int
    batch_line: int
    start: tuple
    end: tuple
    standard_mode: str
    evidence: str
    source_line: object
    programmed_mm_min: object
    reason: str


@dataclass(frozen=True)
class Coverage:
    baseline: object
    scope: object
    decisions: tuple
    independently_unknown: tuple

    def trace(self):
        """Whole-batch trajectory. Never expose a pre-rapid rate on a pending leg."""
        selected = {d.key: d for d in self.decisions}
        for op in self.baseline.operations:
            for move in op.moves:
                line = op.batch_line(move)
                d = selected.get((op.name, move.line, line))
                if move.mode == 'F':
                    evidence, source, rate = 'FEDRAT', move.source, move.feed
                elif move.mode == 'RAPID':
                    evidence, source, rate = 'RAPID', move.source, None
                elif d is not None and d.programmed_mm_min is not None:
                    evidence, source, rate = 'R8', move.line, d.programmed_mm_min
                else:
                    evidence, source, rate = 'unknown', None, None
                yield TracedMove(op.name, move.start_line, move.line, line, move.start, move.end,
                                 move.mode, evidence, source, rate, d.reason if d else '')

    @property
    def resolved_feed_lines(self):
        return tuple(item.key for item in self.decisions if item.programmed_mm_min is not None)

    @property
    def unknown_feed_lines(self):
        resolved = set(self.resolved_feed_lines)
        return tuple(key for key in self.baseline.unknown_feed_lines if key not in resolved)

    @property
    def reason_counts(self):
        return dict(Counter(item.reason for item in self.decisions))

    @property
    def windows(self):
        matched = Counter(item.rapid for item in self.decisions if item.programmed_mm_min is not None)
        return tuple((w.rapid_endpoint, w.first, w.last, w.count,
                      matched[w.rapid_command, w.rapid_endpoint],
                      w.count - matched[w.rapid_command, w.rapid_endpoint])
                     for w in self.scope.standard.windows)

    @property
    def entry_review(self):
        return self.baseline.entry_review

    @property
    def production_release(self):
        return False

    @property
    def simulation_only(self):
        return True

    @property
    def state(self):
        return 'needs_review'


def _decide(leg, move, segment, scope, options, rates, roles):
    if leg.cause != 'no_resend':
        return leg.cause or 'command_disagreement', None
    if not options:
        return 'no_marker', None
    if len(options) != 1:
        return 'ambiguous_marker', None
    event = options[0]
    cmd = event.command
    if not (scope.operation_tag and scope.tool_tag and scope.standard.observed_sha256):
        return 'unbound_capture', None
    if (event.operation != scope.block.name or event.tool_uid != scope.standard.tool_id
            or cmd.previous != leg.previous or cmd.line != leg.line or event.batch_line != segment.batch_line
            or cmd.source is not None or cmd.unit is not None or cmd.word is not None
            or event.start_goto != scope.block.lines[leg.previous-1]
            or event.end_goto != scope.block.lines[leg.line-1] or event.raw != segment.event):
        return 'marker_position_conflict', None
    if segment.status != 'matched' or event.programmed_status != segment.status:
        return segment.status if segment.status != 'matched' else 'event_conflict', None
    role, unit, value = event.raw[:3]
    uf = roles.get(role)
    # Colour alone cannot select a slot. A mismatch with the independent
    # trace hint is kept for review, including the first-cut ambiguity.
    if uf is None or uf != segment.uf or (uf != move.role and not (uf == 18 and move.first_candidate)):
        return 'role_conflict', None
    if role in ('ENGAGE', 'FIRSTCUT') and event.reference_status != 'matched':
        return 'reference_' + event.reference_status, None
    rate = rates.get(uf)
    if (unit != 'MMPM' or type(value) not in (int, float) or not math.isfinite(value) or value <= 0
            or type(rate) not in (int, float) or not math.isfinite(rate) or abs(rate-value) > .00005001):
        return 'unit_or_feed_unverified', None
    return 'event_programmed', value


def recount(baseline, scope):
    """Join a frozen replay and its R16 operation. The public reader binds both."""
    import WorkbenchCsvMotionTrace as trace
    import WorkbenchMotionFeedEvents as mom

    original = scope.standard.original
    op, = (op for op in baseline.operations if op.name == original.name)
    trace.require(original in baseline.counts.originals and op.single_export
                  and op.row['record']['tool_id'] == scope.standard.tool_id
                  and op.row['label'] == scope.block.label and op.start_line == scope.block.first
                  and op.name == scope.block.name and scope.standard.entry_pending == len(baseline.entry_review.unresolved)
                  and not scope.production_release and not baseline.production_release, '原表、刀具或装配依据冲突')
    rates = trace._rates(op.row)
    legs = tuple(_scan(scope.block.lines))
    trace.require(len(legs) == len(op.moves) == len(scope.standard.segments)
                  and tuple(sorted(rates.items())) == scope.standard.rates, '独立段数或原生角色回读不符')
    indexed = defaultdict(list)
    for event in scope.events:
        indexed[event.command.line].append(event)
    decisions, independent = [], []
    for leg, move, seg in zip(legs, op.moves, scope.standard.segments):
        trace.require(leg.previous == move.start_line and leg.line == move.line == seg.line
                      and leg.start == move.start and leg.end == move.end
                      and seg.batch_line == op.batch_line(move) and seg.color == move.color
                      and seg.standard_mode == move.mode, '独立坐标或运动行不符')
        if leg.mode == '未知':
            independent.append((op.name, leg.line, seg.batch_line))
        if move.mode != '未知':
            continue
        trace.require(leg.rapid == seg.rapid, '最近快移边界不符')
        reason, speed = _decide(leg, move, seg, scope, indexed[leg.line], rates, mom.ROLES)
        decisions.append(Decision(op.name, leg.previous, leg.line, seg.batch_line,
                                  move.color, leg.rapid, reason, speed))
    original_keys = tuple(k for k in baseline.unknown_feed_lines if k[0] == op.name)
    trace.require(tuple(independent) == original_keys == tuple(item.key for item in decisions)
                  and len(set(independent)) == len(independent), '独立计数与标准待核清单不符')
    result = Coverage(baseline, scope, tuple(decisions), tuple(independent))
    trace.require(len(result.resolved_feed_lines)+len(result.unknown_feed_lines)
                  == len(baseline.unknown_feed_lines), '整批未核分母不守恒')
    trace.require(tuple((m.operation, m.line, m.batch_line) for m in result.trace() if m.evidence == 'unknown')
                  == result.unknown_feed_lines, '整批追溯与独立计数不符')
    return result
