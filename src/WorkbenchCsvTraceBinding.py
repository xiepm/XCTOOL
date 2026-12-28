"""Read-only parameter binding for the complete-summary branch of CSV motion review.

The caller keeps the invalid-summary diagnostics and all downstream checks.
This adapter never edits a summary, assigns a feed or authorizes a release.
"""
from collections import Counter
import json
from pathlib import Path

import WorkbenchCsvRowCounts as rows


def _missing_conditions(operations):
    """Recount verify_trial_parameters._conditions from the frozen readback."""
    missing = Counter()
    fields = ('material', 'coolant', 'rpm_max', 'feed_max', 'tool_rpm_max', 'stickout', 'reach')
    for op in operations:
        record = op['record']
        missing.update(field for field in fields if
                       str(record.get(field) or '').strip().upper() in ('', 'UNKNOWN', '未知', 'NONE'))
        if record.get('ramp_deg') and not record.get('ramp_max'):
            missing['ramp_max'] += 1
        if record.get('collision_check') is not True:
            missing['collision_check'] += 1
    return dict(missing)


def bind_parameters(folder, meta, params, plan, stages, audit, current, *,
                    expected_sha256=None, summary_sha256=None):
    """Bind the actual _batch inputs. Return R12 Counts without changing them.

    The standard reader compares the saved parameter review to all eleven
    original receipts. Independent archive pins additionally constrain the
    eligible batch and summary when provided by the controller.
    """
    import WorkbenchCsvMotionTrace as trace

    path = Path(meta).absolute()
    if summary_sha256 is None:
        raw = trace._small(path)
    else:
        trace.require(rows._sha(summary_sha256), '参数汇总摘要格式无效')
        raw = trace._small(path, summary_sha256)
    saved = json.loads(raw, object_pairs_hook=rows._unique)
    trace.require(rows._equal(params, saved), '读入的参数汇总与原文件不符')
    # Retain the specific diagnostic for historical cases without planar
    # NCM snapshots. The original per-operation NCM hash check still runs.
    for op in audit['operations']:
        trace.require(isinstance(op.get('ncm'), dict), op['id'] + ' 缺少 NCM 进退刀快照')
    pin = saved.get('evidence_sha256') if expected_sha256 is None else expected_sha256
    bound = rows.check_trace(folder, saved, expected_sha256=pin,
                             loaded=(plan, stages, audit, current))
    unresolved = sum(bool(op['unresolved']) for op in audit['operations'])
    trace.require(type(saved.get('unresolved_operations')) is int
                  and saved['unresolved_operations'] == unresolved, '未决工序计数不符')
    trace.require(rows._equal(saved.get('missing_conditions'), _missing_conditions(audit['operations'])),
                  '原参数缺项诊断不符')
    trace.require(rows._equal(saved.get('preflight'), current['preflight']), '预检诊断不符')
    return bound


def replay_bound(folder, meta, *, expected_sha256, summary_sha256):
    """Run the integration hook and R13 independently on the same pinned bytes."""
    import WorkbenchCsvMotionTrace as trace
    import WorkbenchCsvBatchReplay as replay

    trace.require(rows._sha(expected_sha256) and rows._sha(summary_sha256), '独立重放缺冻结摘要')
    folder, meta = Path(folder).absolute(), Path(meta).absolute()
    params = json.loads(trace._small(meta, summary_sha256), object_pairs_hook=rows._unique)
    root, = (d for d in (folder/'output').glob('*/reports/Current/XC_*') if d.is_dir())
    docs = tuple(json.loads(trace._small(root/(k+'.json')), object_pairs_hook=rows._unique)
                 for k in ('plan', 'stages', 'parameters', 'current'))
    bound = bind_parameters(folder, meta, params, *docs, expected_sha256=expected_sha256,
                            summary_sha256=summary_sha256)
    report = replay.replay(folder, meta, expected_sha256=expected_sha256, summary_sha256=summary_sha256)
    trace.require(report.counts == bound and report.evidence_sha256 == expected_sha256
                  and report.summary_sha256 == summary_sha256
                  and report.entry_review.clsf_sha256 == docs[1]['cleanup']['clsf_sha256']
                  and tuple(o.name for o in report.operations) == bound.operations
                  and report.state == 'needs_review' and report.simulation_only is True
                  and report.production_release is False, '参数绑定与独立刀位重放不一致')
    return report
