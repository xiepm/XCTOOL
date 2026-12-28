"""Read-only P0 veto for +Z flat mills in the existing CSV trial audit.

The input is the complete, bound CLSF, never a list of user-selected lines.
The trial format carries neither per-move as-cut stock nor a manufacturer
plunge qualification bound to a measured assembly. No record flag, name,
flute count, nominal sweep or NCM setting can supply either proof here.
See HANDOFF_R11.md for the receipts, sources and scope.
"""
from dataclasses import dataclass
import math
from typing import Optional


@dataclass(frozen=True)
class Entry:
    operation: str
    tool_id: str
    diameter_mm: float
    flutes: int
    start_line: int
    line: int
    start: tuple
    end: tuple
    mode: str
    feed_line: Optional[int]
    feed_mm_min: Optional[float]
    clearance: str
    prior: str
    reason: str


@dataclass(frozen=True)
class Review:
    case: str
    clsf_sha256: str
    operations: tuple
    entries: tuple

    @property
    def production_release(self):
        return False

    @property
    def unresolved(self):
        return tuple(item for item in self.entries if item.reason)

    def require_evidence(self):
        """Additional veto only. Absence of axial exposure grants no approval."""
        pending = self.unresolved
        if pending:
            first = pending[0]
            raise ValueError('%s L%d %s，实装前共 %d 段轴向或近轴下降待核' %
                             (first.operation, first.line, first.reason, len(pending)))


def _positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _entry(rec, move, trace):
    # _trace computes xy from arc length for circles, including full turns.
    # A helical turn with identical endpoint XY is not a linear plunge.
    if move.end[2] >= move.start[2] or move.kind in ('圆弧', '螺旋'):
        return None
    if move.kind not in ('轴向', '近轴', '直线'):
        raise ValueError('不支持的下降段类型')
    if move.xy > trace.XY_EPS:
        return None
    if move.area not in (trace.OUTSIDE, trace.SWEPT, trace.IPW):
        raise ValueError('下降段缺少毛坯位置依据')
    if move.area == trace.SWEPT and not move.proof:
        raise ValueError('下降段缺少前扫掠来源')
    # RAPID cancels a prior FEDRAT for this audit. A retained modal value
    # without a fresh command must not be published as a measured feed.
    feed = move.feed if move.mode == 'F' else None
    if move.mode == 'F' and not _positive(feed):
        raise ValueError('下降段进给无有效 mm/min 读数')
    if move.area == trace.OUTSIDE:
        reason = ''
    elif move.mode == 'RAPID':
        reason = '快降缺实际净空证据，中心刃能力不能豁免'
    elif move.mode != 'F':
        reason = '下降进给模式待核，缺实际净空或实装直插依据'
    elif move.xy:
        reason = '横移接近刀位分辨率，需核对原生切入及实际净空'
    else:
        reason = '缺实际净空或与实装型号及工况绑定的中心刃直插依据'
    if move.area == trace.SWEPT:
        reason = '仅有名义前扫掠，' + reason
    return Entry(rec['name'], rec['tool_id'], rec['d'], int(rec['flutes']),
                 move.start_line, move.line, move.start, move.end, move.mode,
                 move.source if feed is not None else None, feed,
                 move.area, move.proof, reason)


def inspect_moves(row, moves):
    """Use immediately after _trace for the same verified row, before filtering."""
    import WorkbenchCsvMotionTrace as trace

    rec = row['record']
    if (not all(isinstance(rec[k], str) and rec[k].strip() for k in ('name', 'tool_id', 'tool'))
            or row['id'] != rec['name'] or rec['kind'] != 'flat' or rec['radius'] != 0
            or rec['builder'] not in ('CavityMillingBuilder', 'ZLevelMillingBuilder',
                                      'VolumeBased25DMillingOperationBuilder')
            or not all(_positive(rec[k]) for k in ('d', 'fl', 'length', 'flutes'))
            or rec['fl'] > rec['length']
            or int(rec['flutes']) != rec['flutes']):
        raise ValueError('平刀工序、刀具来源、直径或刃数无效')
    if not moves or any(a.line != b.start_line or a.end != b.start
                        for a, b in zip(moves, moves[1:])):
        raise ValueError('工序刀位为空或中途缺段')
    return tuple(item for move in moves if (item := _entry(rec, move, trace)) is not None)


def inspect_operation(row, block, history):
    """For a verified row and its complete CLSF block, in execution order.

    Use the caller's current History exactly once for this operation. The
    trace advances it. Never reuse a history after a failed or partial scan.
    """
    import WorkbenchCsvMotionTrace as trace

    moves, _ = trace._trace(block, row['record'], trace._rates(row), history, row['ncm']['fields'])
    return inspect_moves(row, moves)


def inspect_trial(folder, params):
    """Inspect a private saved batch with WorkbenchCsvMotionTrace. No NX calls.

    A missing reader, invalid batch, incomplete trace or unsupported setup
    is an error, never an empty success. Lines start at each TOOL PATH.
    """
    import WorkbenchCsvMotionTrace as trace

    meta, stamp, box, _, rows = trace._batch(folder, params)
    if (meta.get('state') != 'readback_complete_review' or meta.get('scope') != 'batch'
            or meta.get('simulation_only') is not True or meta.get('production_release') is not False):
        raise ValueError('缺完整且仅供试算的参数回执')
    history = trace.History(box, meta['_origin'])
    entries, names = [], []
    for row, block, _ in rows:
        if row['id'] in names:
            raise ValueError('批次工序重名')
        names.append(row['id'])
        entries.extend(inspect_operation(row, block, history))
    if not names or len(names) != meta['bound_operations']:
        raise ValueError('批次缺少完整刀位')
    return Review(meta['case'], stamp, tuple(names), tuple(entries))
