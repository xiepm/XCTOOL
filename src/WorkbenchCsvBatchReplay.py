"""Read-only replay of the saved +Z CSV batch checks after R12.

This observer never edits the input summary or calls an altered _batch.
Only a complete replay returns observations. An observation grants no
production, material-removal or motion approval.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

import WorkbenchAxialEntryGuard as axial
import WorkbenchCsvRowCounts as rows


class ReplayError(ValueError):
    def __init__(self, name, stage, error):
        self.operation = name
        self.stage = stage
        super().__init__('%s %s · %s' % (name, stage, error))


@contextmanager
def _check(completed, name, stage):
    try:
        yield
    except (OSError, ValueError, ArithmeticError, AttributeError, TypeError, KeyError,
            IndexError, StopIteration) as exc:
        raise ReplayError(name, stage, exc) from exc
    completed.append((name, stage))


@dataclass(frozen=True)
class Operation:
    row: dict
    source: str
    start_line: int
    single_export: bool
    moves: tuple
    spindle: tuple
    axial_entries: tuple

    @property
    def name(self):
        return self.row['id']

    def batch_line(self, move):
        return self.start_line + move.line - 1


@dataclass(frozen=True)
class Replay:
    evidence_sha256: str
    summary_sha256: str
    counts: rows.Counts
    checks: tuple
    origin: tuple
    pending: dict
    operations: tuple
    entry_review: axial.Review

    @property
    def unresolved(self):
        return tuple((op.name, tuple(op.row['unresolved'])) for op in self.operations if op.row['unresolved'])

    @property
    def unknown_feed_lines(self):
        """Return the operation, local and batch lines. Never expose a stale modal feed as active."""
        return tuple((op.name, move.line, op.batch_line(move))
                     for op in self.operations for move in op.moves if move.mode == '未知')

    @property
    def simulation_only(self):
        return True

    @property
    def state(self):
        return 'needs_review'

    @property
    def production_release(self):
        return False


def _operation(trace, completed, name, root, row, block, step, *, stock, cfg, tools,
               previous, motion, original, labels, before, stamps, stamp, sources):
    """Same checks for every source category, before any motion accumulation."""
    require = trace.require
    with _check(completed, name, 'tool'):
        rec = row['record']
        tool = tools[rec['tool']]
        trace._tool_binding(block, rec, tool, previous)
    with _check(completed, name, 'actual'):
        actual = step.get('actual')
        if actual is not None:
            for key, field in (('spindle_rpm', 'rpm'), ('cut_feed', 'feed'),
                               ('side_stock', 'wall_stock'), ('floor_stock', 'floor_stock')):
                require(actual[key] == rec[field], key + ' 与 ' + field + ' 不符')
    with _check(completed, name, 'motion'):
        require(motion['axis'] == [0., 0., 1.] and motion['refixture'] is False
                and step.get('axis', motion['axis']) == motion['axis']
                and motion['points'] == block.count('GOTO/'), '刀轴、装夹或点数不符')
    with _check(completed, name, 'before'):
        for key, value in before[name].items():
            require(rec[key] == value, '算前字段不符 ' + key)
        require(rec['name'] == row['id'] == name and row['label'] == labels[name]
                and (step in stock or step['retained'] is True)
                and step['tool'] == rec['tool_id']
                and step.get('builder', step.get('native_builder')) == rec['builder']
                and step.get('native_builder', rec['builder']) == rec['builder']
                and rec['kind'] == 'flat' and rec['radius'] == 0.
                and all(trace.entry._finite(rec[k]) and rec[k] > 0 for k in ('d', 'fl', 'length'))
                and rec['fl'] <= rec['length'], '工序、刀具或构建器不符')
    with _check(completed, name, 'ncm'):
        trace.ncm.bound_snapshot(name, stamps, {name: row['ncm']})
    with _check(completed, name, 'export'):
        solo = 'clsf_sha256' in step or 'full' in step
        if solo:
            require(step['full']['passed'] is True, '单道未完成')
            trace._single_export(root, step, rec, tool, block)
        else:
            # R12 binds step to either stock, the CSV prefix, or auxiliary.
            require(stock and (step in stock or name not in original) and step.get('native_builder')
                    and rec['depth_basis']['clsf_sha256'] == stamp
                    and rec['depth_basis']['axis'] == motion['axis'], '缺独立刀位和整批深度绑定')
    with _check(completed, name, 'source'):
        if step in stock:
            label = '毛坯开粗'
        elif name in original:
            require(solo and actual is not None, 'CSV 工序缺单道读回')
            label = trace._feed_origin(step, rec)
        elif 'derived_from' in step:
            parent = step['derived_from']
            require(parent in original and parent in sources and actual is not None
                    and before[parent]['tool_id'] == rec['tool_id'], '精修母工序或刀具不符')
            label = '派生自 ' + parent + ' ' + sources[parent]
        elif 'center_feed' in step:
            require(re.fullmatch('REST_CORNER_[0-9]+', name), '缺清根母工序绑定')
            label = trace._corner_source(cfg, step, row)
        else:
            require(name in ('REST_TOP', 'REST_WALLS') and stock, '未知补加工来源')
            label = step['region']
    return solo, label + ('' if solo else '（仅整批）')


def replay(folder, meta, *, expected_sha256, summary_sha256):
    """Use the original reviewed summary and an independently pinned 11-file batch."""
    import WorkbenchCsvMotionTrace as trace

    completed = []
    require = trace.require
    with _check(completed, 'batch', 'receipts'):
        folder = Path(folder).absolute()
        require(rows._sha(summary_sha256), '缺独立参数汇总摘要')
        params = json.loads(trace._small(Path(meta).absolute(), summary_sha256), object_pairs_hook=rows._unique)
        root, = (p for p in (folder/'output').glob('*/reports/Current/XC_*') if p.is_dir())
        run_file = root.parents[2]/'run.json'
        run_raw = trace._small(run_file)
        run = json.loads(run_raw, object_pairs_hook=rows._unique)
        plan, state, data, info = (json.loads(trace._small(root/(k+'.json')))
                                   for k in ('plan', 'stages', 'parameters', 'current'))
    with _check(completed, 'batch', 'R12'):
        counts = rows.check_trace(folder, params, expected_sha256=expected_sha256,
                                  loaded=(plan, state, data, info))
        trace._small(run_file, hashlib.sha256(run_raw).hexdigest())
    with _check(completed, 'batch', 'setup'):
        box, origin = trace.entry._blank(plan, plan['analysis']['bounds'])
        require(origin == run['origin'] and run['blank'] == plan['config']['setup_binding']['blank'],
                '自动块毛坯或坐标原点不符')
    with _check(completed, 'batch', 'pending'):
        ops, names = data['operations'], list(counts.operations)
        pending = trace._pending(ops, data['summary'], params)
        require(sum(bool(row['unresolved']) for row in ops) == params['unresolved_operations'],
                '未决工序计数不符')
    with _check(completed, 'batch', 'clsf'):
        cleanup = state['cleanup']
        stamp = cleanup['clsf_sha256']
        raw = trace._small(root/'cleanup.cls', stamp)
        named = trace._small(root/'named.cls', info['named_cls_sha256'])
        blocks = trace._blocks(raw.decode('gb18030'), names, info['labels'], named.decode(info['label_encoding']))
        trace._compare_spindles(names, blocks, params['standard_clsf'])
    with _check(completed, 'batch', 'prepath'):
        trace._small(root/'prepath.json', state['prepath_sha256'])
        before, stamps = trace.entry.bound_records(root/'cleanup.cls', state, names, stamp)
    with _check(completed, 'batch', 'index'):
        tools = {t['name']: t for t in state['tools']}
        motion = cleanup['motion']['operations']
        stock = [state['stock']] if 'stock' in state else []
        steps = stock + state['csv_frame']['steps'] + state['auxiliary']
        require(len(tools) == len(state['tools']) and set(motion) == set(names)
                and len(steps) == len(ops) == len(blocks) == cleanup['operations'] == len(names)
                and cleanup['goto'] == raw.count(b'GOTO/'), '刀具表、工序或批次点数不符')
    if any(s.get('after_finish') or 'center_feed' in s or s['name'].startswith('REST_CORNER_')
           for s in state['auxiliary']):
        with _check(completed, 'batch', 'corner'):
            import WorkbenchSlotCorner as corner
            corner.replay(state, data)
    previous, sources, single = None, {}, {}
    for name, row, step, block in zip(names, ops, steps, blocks):
        single[name], sources[name] = _operation(
            trace, completed, name, root, row, block, step, stock=stock, cfg=plan['config'], tools=tools,
            previous=previous, motion=motion[name], original=state['original_operations'],
            labels=info['labels'], before=before, stamps=stamps, stamp=stamp, sources=sources)
        previous = row['record']['tool_id']
    history = trace.History(box, origin)
    observations, first = [], 1
    for name, row, block in zip(names, ops, blocks):
        with _check(completed, name, 'rates'):
            rates = trace._rates(row)
        with _check(completed, name, 'trace'):
            moves, spindle = trace._trace(block, row['record'], rates, history, row['ncm']['fields'])
            require(len(moves) + 1 == motion[name]['points'], '首点或运动段遗漏')
        with _check(completed, name, 'R11'):
            entries = axial.inspect_moves(row, moves)
        observations.append(Operation(row, sources[name], first, single[name], tuple(moves),
                                      tuple(spindle), entries))
        first += len(block.splitlines())
    review = axial.Review(params['case'], stamp, counts.operations,
                          tuple(e for op in observations for e in op.axial_entries))
    return Replay(expected_sha256, summary_sha256, counts, tuple(completed), tuple(origin),
                  pending, tuple(observations), review)


def replay_with_events(folder, meta, *, expected_sha256, summary_sha256, operation, tool_uid,
                       source_line, row_sha256, native_dir=None, audited_receipt=None, receipt_sha256=None):
    """Add an independent feed count. Preserve the standard replay on rejection."""
    import WorkbenchCsvEventScope as scope
    import WorkbenchCsvFeedCoverage as coverage

    standard = replay(folder, meta, expected_sha256=expected_sha256, summary_sha256=summary_sha256)
    try:
        selected = scope.inspect(folder, meta, operation=operation, source_line=source_line, tool_uid=tool_uid,
                                 row_sha256=row_sha256, expected_sha256=expected_sha256,
                                 summary_sha256=summary_sha256, native_dir=native_dir,
                                 audited_receipt=audited_receipt, receipt_sha256=receipt_sha256)
        return coverage.recount(standard, selected)
    except (OSError, ValueError, ArithmeticError, AttributeError, TypeError, KeyError,
            IndexError, StopIteration) as exc:
        raise coverage.EventEvidenceError(standard, exc) from exc
