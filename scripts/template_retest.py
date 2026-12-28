"""Build a read-only handoff from a migration pair. Never run or reserve an NX job."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

import template_migration as migration
from template_serial import fingerprint, require, rows, sha, small, started, write

# The installed controller remaps src/*.py to dist/v0523. Review scripts and the
# external journal are separate inputs and do not live in the installed kit.
_GUARD = ('WorkbenchCsvFrame.py', 'WorkbenchRegionPlan.py', 'WorkbenchPreflight.py',
          'WorkbenchProcessLimits.py')
_TYPES = ('301', '303', '503')


def release_files(release, snapshot, pinned, paths):
    root = Path(release['target_source'])
    require(release['target_manifest'] != release['prior_manifest']
            and release['target_kit'] != release['prior_kit']
            and snapshot.name == release['target_kit'] + '-snapshot.json'
            and snapshot.parent == root.parent, '源版本或目标冻结包不符')
    migration.pin(paths, snapshot)
    frozen = small(snapshot)
    require(frozen['payload'] == release['target_manifest'] == pinned[root / 'payload.sha256']
            and frozen['changes']['payload.sha256'] == frozen['payload'], '目标载荷与快照不一致')
    inventory = migration.inventory(root)
    resources = {}
    for name in ('tests/NxCouponCam.py', 'scripts/verify_trial_parameters.py',
                 *('src/' + n for n in _GUARD)):
        digest = migration.pin(paths, root / name)
        expected = release['target_script'] if name.startswith('tests/') else inventory[name]
        require(digest == expected == frozen['changes'].get(name, expected), '冻结模块变化 ' + name)
        if name.startswith('src/'):
            resources['dist/v0523/' + Path(name).name] = digest
    for path, digest in pinned.items():
        if root / 'runtime/installed' in path.parents:
            rel = path.relative_to(root).as_posix()
            require(inventory[rel] == digest, '选表或刀库与载荷不符 ' + rel)
            resources[rel] = digest
    require(any(k.startswith('runtime/installed/') for k in resources), '缺目标工艺资源')
    return resources


def unique(records, column):
    result = {}
    for row in records:
        key = row[column]
        require(key and key not in result, '标识缺失或重复 ' + column)
        result[key] = row
    return result


def review_history(prior, detail, checker, slot_table, paths):
    """Post-run diagnostics only. Never represent a saved readback as a pre-path snapshot."""
    folder = Path(prior['report'])
    check = checker.verify(folder)
    plan, state, pre, before, after = (small(folder / (stem + '.json')) for stem in
                                         ('plan', 'stages', 'preflight', 'prepath', 'parameters'))
    events = unique(state['csv_frame']['steps'], 'name')
    planned = unique((e['record'] for e in pre['items']), 'name')
    bound = unique((e['record'] for e in before['items']), 'name')
    observed = unique(after['operations'], 'id')
    mismatches = unique(check.get('stored_speed_differences', []), 'name')
    resources = plan['config']['automatic_sources']
    require(resources == plan['workbench_binding']['resources']
            and resources[prior['role']]['sha256'] == prior['csv_sha256'], '原任务资源不一致')
    findings = []
    for row in detail:
        name = row['operation_id']
        event = events[name]
        cls = (folder / (name + '.cls')).resolve()
        require(event['retained'] is True and migration.key(event['source']) == migration.key(row)
                and cls.parent == folder and migration.pin(paths, cls) == row['prior_cls']
                and name in planned and name in bound and name in observed, '原表事件、算前或刀位摘要缺失')
        source = event['source']
        post = observed[name]
        fields = sorted(k for k in bound[name].keys() | post['record'].keys()
                        if k not in bound[name] or k not in post['record'] or bound[name][k] != post['record'][k])
        status, reason = 'outside_frame_guard', ''
        if (prior['role'] == 'frame' and source['process_type'] in _TYPES
                and source['csv_sha256'] != slot_table):
            # The original native pre-path snapshot was not archived. Test only
            # the unmodified final readback, with its own original source event.
            review = checker.preflight.check([post['record']], before_path=dict(name=name,
                        planned=planned[name], snapshot=post, plan=plan, state=state, event=event))
            status = 'post_only_consistent' if review['allowed'] else 'post_only_conflict'
            reason = '|'.join(review['errors'])
        mismatch = mismatches.get(name, {})
        findings.append(dict(case=row['case'], line=row['line'], csv_sha256=row['csv_sha256'],
                     row_sha256=row['row_sha256'], operation=name, process_type=row['process_type'],
                     checked_role=prior['role'], frame_resource=resources['frame']['sha256'],
                     recorded_source=source['csv_sha256'], prior_cls=row['prior_cls'],
                     post_check=status, post_errors=reason, pre_post_fields='|'.join(fields),
                     speed_stored=mismatch.get('stored', ''), speed_calculated=mismatch.get('calculated', ''),
                     case_result=check['state'], case_reason=check.get('reason', ''),
                     target_before_path='not_observed', quality='pending'))
    require(len(events) == len(findings), '原表事件数量不符')
    return check, findings


def ordered(tasks, first):
    candidates = unique((t for t in tasks if t['action'] in ('retest', 'new_branch')), 'case')
    require(first and len(first) == len(set(first)) and set(first) <= candidates.keys(), '首轮任务无效或重复')
    return [candidates[k] for k in first + sorted(candidates.keys() - set(first))]


def build(bundle, snapshot, output, first):
    bundle, snapshot, output = (p.resolve() for p in (bundle, snapshot, output))
    pinned = migration.verify_seal(bundle)
    require(all(bundle / name in pinned for name in ('cases.csv', 'rows.csv', 'releases.csv',
            'historical_checks.csv', 'priority.csv')), '缺冻结来源')
    release, = rows(bundle / 'releases.csv')
    prior = bundle.parent / release['prior_kit']
    migration.verify_seal(prior)
    require(prior / 'cases.csv' in pinned and prior / 'bindings.csv' in pinned, '旧回执与迁移包不匹配')
    paths = {}
    for p in (Path(__file__), Path(__file__).resolve().parents[1] / 'tests/CouponSummary.py',
              bundle / 'bindings.csv', bundle / 'bindings.sha256', prior / 'bindings.sha256'):
        migration.pin(paths, p)
    resources = release_files(release, snapshot, pinned, paths)
    target = Path(release['target_source'])
    sys.path[:0] = [str(target / p) for p in ('scripts', 'src', 'runtime/xc', 'runtime/p08')]
    import verify_trial_parameters as checker
    import WorkbenchCsvSlot as slot
    for module in (checker, checker.preflight, slot):
        path = Path(module.__file__).resolve()
        require(target in path.parents, '参数检查混用其他源码')
        migration.pin(paths, path)
    old = unique(rows(prior / 'cases.csv'), 'case')
    previous_checks = unique(rows(bundle / 'historical_checks.csv'), 'case')
    info = defaultdict(list)
    for item in rows(bundle / 'rows.csv'):
        info[item['case']].append(item)
    tasks, history, diagnostics = [], [], []
    for i, task in enumerate(ordered(rows(bundle / 'cases.csv'), first), 1):
        case = task['case']
        detail = info[case]
        require(task['suite'] and task['kit'] == release['target_kit']
                and task['script'] == release['target_script'] and task['manifest'] == release['target_manifest']
                and detail and task['lines'] == ','.join(r['line'] for r in detail)
                and all(r['action'] == task['action'] and r['csv_sha256'] == task['csv_sha256'] for r in detail),
                '目标任务或来源发生变化')
        state, reason = 'unobserved', ''
        if task['action'] == 'retest':
            source = old[case]
            require(source['manifest'] == release['prior_manifest'] and source['state'] == 'saved_review'
                    and source['attempt'] == task['prior_attempt'] and source['saved_verified'] == 'True'
                    and source['part_sha256'] == task['part_sha256'] and source['job_sha256'] == task['job_sha256'],
                    '原件未保存或任务混用')
            report, findings = review_history(source, detail, checker, slot.TABLE, paths)
            diagnostics.extend(findings)
            state, reason = report['state'], report.get('reason', '')
            require(state == previous_checks[case]['parameter_check'], '参数检查变化，需重新比对')
            history.append(dict(case=case, prior_manifest=source['manifest'], prior_attempt=source['attempt'],
                    prior_saved=source['saved_sha256'], stages=source['stages_sha256'],
                    prior_receipt=source['receipt_sha256'], prior_review=source['review_sha256'],
                    prior_plan=source['plan_sha256'], part_sha256=source['part_sha256'],
                    source_rows=len(detail), replay=sum(int(r['prior_replay']) for r in detail),
                    parameter_state=state, parameter_issue=reason,
                    nominal_differences=len(report.get('stored_speed_differences', [])),
                    target_manifest=task['manifest'], target_execution='not_observed', quality='pending'))
        tasks.append(dict(rank=i, selection='first' if case in first else 'explicit', case=case,
                          kit=task['kit'], manifest=task['manifest'], action=task['action'],
                          role=task['role'], lines=task['lines'], process_types=task['types'],
                          prior_check=state, prior_reason=reason, bundle=str(bundle)))
    require(history and {r['case'] for r in history} == set(previous_checks), '旧版回执未全量归属')
    output.mkdir(parents=True, exist_ok=False)
    write(output / 'order.csv', tasks)
    write(output / 'receipts.csv', history)
    write(output / 'diagnostics.csv', diagnostics)
    write(output / 'installed.csv', (dict(relative=name, sha256=digest) for name, digest in sorted(resources.items())))
    for path in output.glob('*.csv'):
        migration.pin(paths, path)
    migration.seal(output, paths)
    return dict(first=first, tasks=len(tasks), saved=len(history), rows=len(diagnostics),
                post_only=dict(Counter(row['post_check'] for row in diagnostics)))

def observed(tasks):
    """Also catch a different package that wrote only suite.json under an unrelated folder name."""
    result = started(tasks)
    keys = {t['case'] for t in tasks}
    for root in {Path(t['controller']).parent / 'runs' for t in tasks}:
        for path in root.glob('*/suite.json'):
            suite = small(path)
            require(isinstance(suite, list), '主控套件未写完或格式异常')
            for job in suite:
                require(isinstance(job, dict) and isinstance(job.get('key'), str), '主控套件缺少任务键')
                case = job['key']
                if case in keys and path.parent not in result[case]:
                    result[case].append(path.parent)
    return result


def choose(order, tasks, seen, case):
    for entry in order:
        if (case and entry['case'] != case) or (not case and entry['selection'] != 'first'):
            continue
        task = tasks[entry['case']]
        require(all(entry[k] == task[k] for k in ('kit', 'manifest', 'case', 'action', 'role', 'lines')),
                '排队表与迁移版本不符')
        if migration.available(task, seen.get(task['case'], [])):
            return entry, task
    raise ValueError('指定任务不可用或首轮已用尽，请检查版本、旧回执与同键开工目录')


def installed(queue, task):
    root = Path(task['controller']).parent / 'kits' / task['kit']
    for r in rows(queue / 'installed.csv'):
        path = (root / r['relative']).resolve()
        require(root in path.parents and sha(path) == r['sha256'], '目标安装模块或资源变更 ' + r['relative'])


def next_task(queue, case=None):
    queue = queue.resolve()
    pinned = migration.verify_seal(queue)
    require(all(queue / name in pinned for name in ('order.csv', 'installed.csv', 'receipts.csv',
                                                     'diagnostics.csv')), '复测队列未冻结')
    order = list(rows(queue / 'order.csv'))
    bundle, = {Path(t['bundle']) for t in order}
    require(bundle / 'bindings.csv' in pinned and bundle / 'bindings.sha256' in pinned, '跨迁移包取号')
    tasks = unique(rows(bundle / 'cases.csv'), 'case')
    candidates = [tasks[t['case']] for t in order]
    entry, task = choose(order, tasks, observed(candidates), case)
    # Recheck the full bundle, exact isolated install, external journal and job
    # using the existing migration entry. The caller owns any later submission.
    require(migration.next_task(bundle, task['case']) == task['case'], '取号复查未通过')
    installed(queue, task)
    job, = [v for v in small(Path(task['suite'])) if v['key'] == task['case']]
    folder = Path(task['folder'])
    part = (folder / job['part']).resolve()
    require(part.parent == folder and part.suffix.lower() == '.prt' and not job.get('isolated')
            and fingerprint(job) == task['job_sha256']
            and small(part.with_suffix('.json'))['part_sha256'] == task['part_sha256'] == sha(part),
            '输入或几何回读不符')
    require(migration.available(task, observed([task])[task['case']]), '取号期间出现同键任务')
    return dict(case=task['case'], kit=task['kit'], manifest=task['manifest'], action=task['action'],
                controller=task['controller'], arguments=[task['kit'], task['folder'], task['suite'], task['case']],
                part=str(part), part_sha256=task['part_sha256'], job_sha256=task['job_sha256'],
                source_lines=task['lines'], process_types=task['types'], prior_check=entry['prior_check'],
                prior_reason=entry['prior_reason'], production_release=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    make = sub.add_parser('build')
    make.add_argument('bundle', type=Path)
    make.add_argument('--snapshot', required=True, type=Path)
    make.add_argument('--output', required=True, type=Path)
    make.add_argument('--first', nargs='+', required=True)
    pick = sub.add_parser('next')
    pick.add_argument('queue', type=Path)
    pick.add_argument('--case')
    options = vars(parser.parse_args(argv))
    try:
        result = {'build': build, 'next': next_task}[options.pop('action')](**options)
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))


if __name__ == '__main__':
    main()
