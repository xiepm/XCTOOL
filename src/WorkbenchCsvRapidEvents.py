"""Offline comparison of single-row CSV moves and R8 MOM event receipts.

Never infer a modal feed across a rapid. A matching event represents one
programmed endpoint only. It cannot establish which builder setting drove
that endpoint, actual material contact, machine speed or production safety.
"""
import argparse
from collections import Counter
from copy import copy
from dataclasses import dataclass
from hashlib import sha256
from itertools import groupby
import math
from pathlib import Path
from typing import NamedTuple

import WorkbenchCsvTraceBinding as binding


class Window(NamedTuple):
    rapid_command: int
    rapid_endpoint: int
    first: int
    last: int
    count: int
    event_matches: int


@dataclass(frozen=True)
class Segment:
    line: int
    batch_line: int
    color: int
    direction: str
    dz_mm: float
    standard_mode: str
    standard_feed: object
    standard_difference: str
    rapid: tuple
    event: tuple
    uf: object
    uf_rate: object
    status: str

    @property
    def event_mm_min(self):
        return self.event[2] if self.status == 'matched' else None


@dataclass(frozen=True)
class Review:
    original: object
    tool_id: str
    saved_sha256: str
    named_sha256: str
    observed_sha256: object
    ncm_sha256: str
    ncm_settings: tuple
    rates: tuple
    segments: tuple
    entry_pending: int

    @property
    def unknown(self):
        return tuple(s for s in self.segments if s.standard_mode == '未知')

    @property
    def windows(self):
        result = []
        for rapid, group in groupby(self.unknown, key=lambda s: s.rapid):
            items = list(group)
            result.append(Window(*rapid, items[0].line, items[-1].line, len(items),
                                 sum(s.status == 'matched' for s in items)))
        return tuple(result)

    @property
    def state(self):
        return 'needs_review'

    @property
    def simulation_only(self):
        return True

    @property
    def production_release(self):
        return False


def _compare(move, event, key, reference):
    # Same four-decimal comparison as the R8 reader. In particular move.feed
    # can contain the *previous* FEDRAT even though move.mode is unknown.
    if not event:
        return 'missing'
    if key is None:
        return 'role_unverified'
    if event[1] != 'MMPM':
        return 'unit_unverified'
    value = event[2]
    if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
        return 'feed_unverified'
    if move.mode == 'RAPID' or (move.mode == 'F' and abs(move.feed - value) > .00005001):
        return 'standard_conflict'
    if reference is None:
        return 'parameter_unverified'
    if reference == 'RAPID' or abs(reference - value) > .00005001:
        return 'parameter_conflict'
    return 'matched'


def _segments(op, rates, events, roles):
    rapid = ()
    for move in op.moves:
        if move.mode == 'RAPID':
            rapid = (move.source, move.line)
        elif move.mode == 'F':
            rapid = ()
        elif move.mode != '未知' or not rapid:
            raise ValueError('无法绑定前一快移 L%d' % move.line)
        event = events.get(move.line, ())
        key = roles.get(event[0]) if event else None
        ref = rates.get(key)
        yield Segment(move.line, op.batch_line(move), move.color, move.direction,
                      move.end[2] - move.start[2], move.mode, move.feed if move.mode == 'F' else None,
                      move.difference, rapid, event, key, ref, _compare(move, event, key, ref))


def _recorded(trace, mom, folder, context, report, native_dir, observed_sha256):
    names = report.counts.operations
    if native_dir is None and observed_sha256 is None:
        return {name: {} for name in names}
    trace.require(native_dir is not None and binding.rows._sha(observed_sha256), '观测目录与冻结摘要须同时指定')
    directory = Path(native_dir).absolute()
    target = directory/('observed_' + context['_saved'] + '.cls')
    # The R8 staging directory contains exact copies of both documents.
    # If supplied, neither may contradict the pinned batch.
    root, = (p for p in (Path(folder).absolute()/'output').glob('*/reports/Current/XC_*') if p.is_dir())
    for original in (root.parents[2]/'run.json', root/'current.json'):
        staged = directory/original.name
        if staged.exists() or staged.is_symlink():
            trace._small(staged, sha256(trace._small(original)).hexdigest())

    def pinned(path, *expected):
        if path == target:
            raw = trace._small(path, observed_sha256)
            clean = b''.join(line for line in raw.splitlines(keepends=True)
                             if not line.startswith(mom.PREFIX.encode('ascii')))
            trace.require(clean == trace._small(directory/'before.cls', context['_named']),
                          '观测改变非事件刀位字节')
            return raw
        return trace._small(path, *expected)

    events = mom.recorded(directory, pinned, context['_named'], context['_encoding'],
                          names, context['_saved'])
    # Keep the original reader's rejection of markers on the first point
    # and non-movement lines, including those in unselected operations.
    for op in report.operations:
        marks = events[op.name]
        if marks:
            shadows = [copy(m) for m in op.moves]
            trace._events(shadows, trace._rates(op.row), marks)
    return events


def review(folder, meta, *, operation, source_line, row_sha256, expected_sha256,
           summary_sha256, native_dir=None, observed_sha256=None):
    """Read only frozen small receipts. Omitting both MOM arguments reports gaps."""
    import WorkbenchCsvMotionTrace as trace
    import WorkbenchMotionFeedEvents as mom

    report = binding.replay_bound(folder, meta, expected_sha256=expected_sha256,
                                  summary_sha256=summary_sha256)
    matches = [o for o in report.counts.originals if o.name == operation]
    trace.require(len(matches) == 1 and type(source_line) is int and matches[0].line == source_line
                  and matches[0].row_sha256 == row_sha256, '工序、原表行或行摘要不符')
    ctx, stamp, _, pending, inputs = trace._batch(folder, meta)
    trace.require(ctx['evidence_sha256'] == expected_sha256 and stamp == report.entry_review.clsf_sha256
                  and pending == report.pending and [(r['id'], src) for r, _, src in inputs]
                  == [(o.name, o.source) for o in report.operations], '原审核与冻结重放不符')
    op = report.operations[report.counts.operations.index(operation)]
    trace.require(op.single_export and binding.rows._sha(ctx['_saved']) and binding.rows._sha(ctx['_named']),
                  '缺单道、保存件或命名刀位摘要')
    events = _recorded(trace, mom, folder, ctx, report, native_dir, observed_sha256)
    rates = trace._rates(op.row)
    segments = tuple(_segments(op, rates, events[operation], mom.ROLES))
    # R13 and _batch both verified the prepath NCM digest. These are settings,
    # never selection evidence for a particular engage or retract movement.
    snapshot = op.row['ncm']
    fields = snapshot['fields']
    settings = []
    for builder in ('EngageClosedAreaBuilder', 'EngageOpenAreaBuilder',
                    'RetractAreaBuilder', 'RetractFinalBuilder'):
        mode = fields.get(builder + '.EngRetType')
        height = fields.get(builder + '.HeightBuilder') or {}
        settings.append((builder, mode, height.get('value'), height.get('unit'),
                         fields.get(builder + '.RampAngle')))
    return Review(matches[0], op.row['record']['tool_id'], ctx['_saved'], ctx['_named'], observed_sha256,
                  trace.ncm.digest(snapshot), tuple(settings), tuple(sorted(rates.items())), segments,
                  len(report.entry_review.unresolved))


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读逐段对照，1 待核，2 输入无效')
    parser.add_argument('folder', type=Path)
    parser.add_argument('meta', type=Path)
    for key in ('operation', 'row-sha256', 'expected-sha256', 'summary-sha256'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--source-line', required=True, type=int)
    parser.add_argument('--native-dir', type=Path)
    parser.add_argument('--observed-sha256')
    parser.add_argument('--detail', action='store_true')
    args = vars(parser.parse_args(argv))
    detail = args.pop('detail')
    try:
        result = review(**args)
    except (OSError, ValueError, ArithmeticError, AttributeError, TypeError, KeyError, IndexError) as exc:
        print('输入无效', exc)
        return 2
    print('只读待核', result.original.name, '原表', result.original.line, '刀具', result.tool_id)
    print('保存件', result.saved_sha256, '命名刀位', result.named_sha256, '观测', result.observed_sha256)
    print('NCM 设置（构建器、类型、高度、单位、斜坡角）', result.ncm_sha256, result.ncm_settings)
    print('UF 回读参考', result.rates)
    print('标准进给未知', len(result.unknown), '事件核对', dict(Counter(s.status for s in result.unknown)))
    for item in result.windows:
        print('RAPID L%d→L%d，L%d–%d 共 %d 段，逐点事件与回读同值 %d' % item)
    if detail:
        for s in result.segments:
            print('L%d 整批 L%d C%d' % (s.line, s.batch_line, s.color), s.direction,
                  s.standard_mode, s.standard_feed, s.standard_difference,
                  'MOM', s.event, 'UF', s.uf, s.uf_rate, s.status)
    print('整批实装下降待核', result.entry_pending, '事件只证明单点编程记录，不放行')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
