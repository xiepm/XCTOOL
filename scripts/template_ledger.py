"""Cross-release row reconciliation from small receipts, CLS and existing indexes."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

import template_serial as serial
from template_migration import key
from template_retest import unique
from template_serial import fingerprint, require, rows, sha, small, write

ERRORS = (ValueError, TypeError, OSError, AttributeError, IndexError, KeyError, ArithmeticError)
ZERO = ('stock', 'missing', 'boundary_or_nonmanifold_edges')


def digest(path):
    require(path.is_file() and path.stat().st_size <= 8 * 1024**2 and not path.is_symlink()
            and path.suffix.lower() in ('.json', '.csv', '.cls', '.sha256', '.py', '.html')
            and 'ipw' not in path.name.lower(), '仅允许小回执、原行索引及单刀文件 ' + str(path))
    return sha(path)


def valid(value):
    return bool(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value))


def versions(root, baseline, target):
    require(re.fullmatch('B[0-9]{2,3}', target), '目标版本名不符')
    known = {}
    for kit in [baseline, *(root / 'kits').glob('B*')]:
        release = 'R13r' if kit == baseline else kit.name
        if kit != baseline and (not re.fullmatch('B[0-9]{2,3}', release) or int(release[1:]) > int(target[1:])):
            continue
        info = small(kit / 'installation.json')
        manifest = digest(kit / 'payload.sha256')
        require(info.get('Isolated') is True and info['Manifest'].lower() == manifest
                and manifest not in known, '隔离载荷无效或版本重名')
        known[manifest] = release
    for path in root.glob('B*-snapshot.json'):
        release = path.name.split('-')[0]
        if re.fullmatch('B[0-9]{2,3}', release) and int(release[1:]) <= int(target[1:]):
            manifest = small(path)['payload']
            require(valid(manifest) and known.setdefault(manifest, release) == release
                    and list(known.values()).count(release) == 1, '冻结版本冲突')
    source = root / (target + 'src')
    stamp = digest(source / 'payload.sha256')
    require(known.get(stamp) == target and digest(root / 'kits' / target / 'payload.sha256') == stamp
            and small(root / (target + '-snapshot.json'))['payload'] == stamp,
            '目标安装、源码和快照不一致')
    return known, source


def indexes(root, report, catalog, te):
    """Each operations index is a best view of a batch. It cannot create an attempt."""
    linked, sources, seen = {}, [], set()
    paths = [report / 'records', *sorted(root.glob('B*_records')), *sorted(root.glob('records_*'))]
    for folder in paths:
        rec, raw = folder / 'receipts.csv', folder / 'operations.csv'
        if not rec.is_file() or not raw.is_file():
            continue
        signature = (digest(rec), digest(raw))
        if signature in seen:
            continue
        seen.add(signature)
        allowed = {Path(r['回执']).resolve() for r in rows(rec)}
        registered, evidence = set(), {}
        for no, r in enumerate(rows(raw), 2):
            identity = key(r)
            require(identity in catalog and identity not in registered, '索引出现额外或重复的原表行 ' + str(raw))
            registered.add(identity)
            if r['最佳证据'] == te.LEVELS[0]:
                continue
            folder_key = Path(r['回执目录']).resolve()
            require(folder_key in allowed, '原行索引的回执目录不在同批清单')
            record = (folder_key, identity)
            evidence[record] = dict(r, index_file=str(raw), index_sha256=signature[1], index_line=no)
        require(len(registered) == len(catalog), '原表索引分母不符')
        for record, data in evidence.items():
            if record in linked:
                require(all(linked[record][k] == val for k, val in data.items()
                            if not k.startswith('index_')), '重复索引证据冲突')
            else:
                linked[record] = data
        sources.append(dict(index=str(raw), index_sha256=signature[1], receipts_sha256=signature[0],
                            denominators=len(registered), observed=len(evidence)))
    return linked, sources


def parameter_history(filenames):
    history = {}
    for path in filenames:
        checksum = digest(path)
        for row in rows(path):
            receipt = row.get('receipt_sha256') or row.get('prior_receipt')
            if not receipt:
                continue
            identity = (row.get('manifest') or row.get('prior_manifest'), receipt,
                        row.get('stages_sha256') or row.get('stages'))
            value = row['parameter_state']
            require(history.setdefault(identity, (value, checksum))[0] == value, '历史参数核对冲突')
    return history


def scoped_check(event, replay, motion):
    """Modeled checks only. Missing, contradictory and explicit failures stay separate."""
    def checked(g):
        diag = g.get('diagnostics', {})
        if (g.get('gouges') or g.get('holder_collisions') or g.get('points')
                or g.get('holder_points') or diag.get('codes')):
            return 'flagged'
        if (g.get('completed') is True and g.get('status') == 'OBSERVED' and diag.get('codes') == []
                and diag.get('execution_observed') is True and diag.get('status') == 'OBSERVED_NO_DIAGNOSTIC'
                and g.get('check_scope', {}).get('holder_requested') is True
                and all(type(g.get(k)) is int and g[k] == 0 for k in ('gouges', 'holder_collisions'))):
            return 'recorded'
        return 'missing'
    statuses = [checked(q.get('gouge') or {}) for q in (event, replay)]
    if 'flagged' in statuses or motion.get('clear') is False:
        return 'flagged'
    if 'missing' in statuses or motion.get('clear') is not True:
        return 'missing'
    return 'recorded'


def samples(folder, state, info, plan, te, checks):
    """Validate archived summary links only. The IPW file is never opened."""
    raw = state['csv_frame']
    require(not raw.get('failures') and raw['planned'] == len(raw['steps'])
            and all(v.get('retained') is True and not v.get('rolled_back') and not v.get('error')
                    for v in raw['steps']), '同批原行有回滚或未完整执行')
    require(info['warnings'] == {} and all(info[k] == [] for k in ('pending', 'held', 'unresolved'))
            and info['replay']['passed'] == state['operations']
            and all(te.replay(n, checks[n], info, plan['analysis']['body_tag']) for n in state['operations']),
            '整批回放缺项或有警告')
    summary = te.current.summarize(state)
    require(not summary['warnings'] and not summary['pending'] and not summary['unresolved'],
            '批次存在原生警告、留量或运动缺口')
    name = te.local_id(state['final_verification'])
    end = state[name]
    motion = end['motion']['operations']
    require(end['status'] == 'MESH_GENERATED' and end['clsf_sha256'] == digest(folder / (name + '.cls'))
            and set(motion) == set(state['operations'])
            and all(v['clear'] is True for v in motion.values())
            and all(v['passed'] is True for v in state.get('passages', [])), '运动或通道待核')
    mesh = end['mesh']['file_sha256']
    require(valid(mesh) and all(info['scan'][k] == 0 for k in ZERO), '采样摘要非零或缺失')
    coarse, fine = (small(folder / name / f) for f in ('comparison.json', 'fine.json'))
    faces = {str(f['tag']) for f in plan['analysis']['faces']}
    require(coarse == end['residual'] and 0 < fine['offset_mm'] < coarse['offset_mm'], '双档顺序或原采样不符')
    for scan in (coarse, fine):
        require(faces and set(scan['faces']) == faces and scan['mesh_sha256'] == mesh
                and all(t['count'] > 0 for t in scan['faces'].values())
                and all(type(scan[k]) is int and scan[k] == 0 for k in ZERO), '双档回执缺面、异常或网格指纹不符')
    return mesh


def index_match(index, ev, stages, mesh):
    return bool(index and index['特征'] == ev['feature'] and index['工序ID'] == ev['name']
                and index['实际刀具ID'] == ev['tool'] and index['CLS指纹'] == ev['clsf_sha256']
                and index['stages指纹'] == stages and mesh and index['IPW指纹'] == mesh)


def event_key(row):
    return fingerprint([int(row[k]) if k == 'line' else row[k] for k in (
        'release', 'manifest', 'run_id', 'plan_sha256', 'stages_sha256',
        'csv_sha256', 'line', 'row_sha256', 'feature', 'operation', 'tool', 'cls_sha256')])


def bind_event(te, catalog, folder, event, selected, names, records, case, evidence, info, checks, motion, mesh, index):
    identity = key(evidence)
    name = event.get('name')
    source = event.get('source') or {}
    evidence.update(operation=name or '', tool=event.get('tool') or '', generated=0)
    require('derived_from' not in event and 'derived_from' not in source and not source.get('equivalent')
            and event.get('feature') == evidence['feature'] and te.identity(source) == identity
            and source == selected and not event.get('rolled_back') and not event.get('error'),
            '非唯一原表执行、派生、转接或回滚')
    item = catalog[identity]
    require(item['target'] == (item['fields']['template'], item['fields']['subtype']),
            '旧模板转接不计直接原行')
    te.local_id(name)
    digest(folder / (name + '.cls'))
    te.binding(folder, event, item, names)
    parameter = records[name]['record']
    require(parameter['tool_id'] == event['tool'] and parameter['builder'] == source['nx_builder']
            and parameter['name'] == name, '实际工序、刀具或构造器与参数回读不符')
    evidence.update(generated=1, cls_sha256=event['clsf_sha256'], actual_builder=parameter['builder'])
    q = checks.get(name, {})
    evidence['gouge_holder_motion'] = scoped_check(event, q, motion.get(name, {}))
    full = event.get('full')
    require((full is None or (full.get('passed') is True and full.get('source') == name
             and full.get('source_sha256') == event['clsf_sha256']))
            and te.replay(name, q, info, case['body']) and q['source_sha256'] == event['clsf_sha256'],
            '单刀回放未核实')
    evidence['replay'] = 1
    if mesh:
        evidence['small_dual'] = 1
    if index:
        evidence.update(archive_level=index['最佳证据'], index_sha256=index['index_sha256'],
                        index_line=index['index_line'])
        if index['最佳证据'] == te.LEVELS[6]:
            require(index_match(index, event, case['stages_sha256'], mesh), '双档索引与实际工序或采样不一致')
            evidence.update(indexed_dual=1, mesh_sha256=mesh)

def describe(release, manifest, run_id, case):
    return dict(release=release, manifest=manifest, run_id=run_id, case=case, state='pending', reason='',
                body='', folder='', plan_sha256='', stages_sha256='', receipt_sha256='', review_sha256='',
                saved_sha256='', saved_record=0, parameter_state='', parameter_index='', section_pending=0,
                assisted=0, operations=0, events=0, generated=0, replay=0, indexed_dual=0, derived=0,
                sample_gap='', production_release=False)


def trial(te, catalog, master, installed, idx, parameters, setup):
    status, dest, directory, outer = setup
    runfile = dest / 'run.json'
    run = small(runfile) if runfile.is_file() else {}
    if run:
        status['receipt_sha256'] = digest(runfile)
    review = None
    if outer:
        trial_dir, inp, expected = outer
        receipt = trial_dir / 'review.json'
        if receipt.is_file():
            review = small(receipt)
            status['review_sha256'] = digest(receipt)
        if run:
            require(run['test'] == expected and run['part_sha256'] == inp['part_sha256']
                    and valid(run['part_sha256']), '主控与运行任务或输入摘要不符')
    planned = dest / 'plan.json'
    if not planned.is_file():
        status.update(state='no_plan', reason=str(run.get('error') or '缺少计划或尚未完成')[-240:])
        return [], []
    plan = small(planned)
    chosen = list(te.lookup_stages(plan, catalog))
    if not chosen:
        rc = review.get('rc') if review else None
        status.update(state='non_csv' if run.get('complete') is True else 'non_csv_incomplete',
                      plan_sha256=digest(planned), reason=(str(run.get('error') or
                      '无所选原表行，主控返回码 ' + str(rc)).strip().splitlines()[-1])[:300])
        return [], []
    group = defaultdict(list)
    for identity, feature, selected in chosen:
        group[identity, feature].append(selected)
    status.update(plan_sha256=digest(planned), body=plan['analysis']['body_tag'])
    if run:
        require(run['test']['key'] == status['case'], '回执任务标识不符')
    state, checks, info, records, motion, mesh = {}, {}, {}, {}, {}, ''
    if (not run or run.get('complete') is not True or run.get('stage') != 'verify'
            or run.get('error') or (outer and (not review or review.get('rc') != 0
            or review.get('saved_verified') is not True or review.get('input_unchanged') is not True))):
        status.update(state='failed' if run.get('error') or review else 'pending',
                      reason=str(run.get('error') or '失败、中断或未保存').strip().splitlines()[-1][:300])
    else:
        require(valid(run['saved_sha256']) and Path(run['saved_path']).resolve() == dest / 'P4_TEST.prt',
                '保存副本摘要或位置异常')
        if outer:
            require(review['production_release'] is False and review['stage'] == 'verify'
                    and Path(review['receipt']).resolve() == runfile and review['operations'] == run['operations']
                    and review['scan'] == run['scan'] and inp['manifest'] == status['manifest']
                    and valid(inp['script']) and inp['script'] == digest(
                        master / (status['release'] + 'src') / 'tests/NxCouponCam.py'),
                    '控制器版本、执行或报告不一致')
        if not directory:
            current, = (dest / 'reports/Current').glob('*/current.json')
            directory = current.parent
        require(directory.parent == dest / 'reports/Current', '回执路径或层级不符')
        path = directory / 'plan.json'
        if digest(path) != status['plan_sha256']:
            import WorkbenchPlanar as planar
            require(run['scope'] == '平面' and fingerprint(planar.project(plan)) == fingerprint(small(path)),
                    '原计划与平面投影不一致')
        plan = small(path)
        require(list(te.lookup_stages(plan, catalog)) == chosen, '计划投影改变了原行')
        state, info = (small(directory / name) for name in ('stages.json', 'current.json'))
        stamp = digest(directory / 'stages.json')
        require(info['stages_sha256'] == stamp and info['production_release'] is False
                and state['production_release'] is False and all(run[k] == info[k] for k in
                ('operations', 'scan', 'replay', 'held', 'warnings', 'unresolved', 'pending'))
                and state['operations'] == info['operations']
                and digest(directory / 'report.html') == info['report_sha256'], '阶段和保存回执不符')
        resources = plan['workbench_binding']['resources']
        require(resources == plan['config']['automatic_sources'], '计划资源不一致')
        for (identity, _), _choices in group.items():
            ref, = [v for role, v in resources.items() if role != 'tool_library' and v['sha256'] == identity[0]]
            require(identity[0] == ref['sha256'] and installed in Path(ref['path']).resolve().parents
                    and installed in Path(resources['tool_library']['path']).resolve().parents,
                    '安装来源或模板版本串用')
        status.update(state='saved', saved_record=1, saved_sha256=run['saved_sha256'], folder=str(directory),
                      plan_sha256=digest(path), stages_sha256=stamp, operations=len(state['operations']),
                      section_pending=int('REST_BORE_01' in state['operations']),
                      assisted=int(bool(state.get('retained_repair_count'))))
        tag = (status['manifest'], status['receipt_sha256'], stamp)
        status['parameter_state'], status['parameter_index'] = parameters.get(tag, ('not_reviewed', ''))
        params = directory / 'parameters.json'
        require(digest(params) == info['parameters_sha256'], '参数回读摘要不符')
        records = unique(small(params)['operations'], 'id')
        try:
            digest(directory / 'current_full/checks.json')
            checks = te.checks(directory, state, info)
            end = state[te.local_id(state['final_verification'])]
            motion = end['motion']['operations']
            mesh = samples(directory, state, info, plan, te, checks)
        except ERRORS as exc:
            status['sample_gap'] = str(exc)[:200]
    steps = state.get('csv_frame', {}).get('steps', [])
    names = Counter(state.get('operations', []))
    ids = Counter(e['name'] for e in steps)
    actual = defaultdict(list)
    for ev in steps:
        actual[te.identity(ev.get('source', {})), ev.get('feature')].append(ev)
    extras, derived = [], defaultdict(list)
    for ev in te.current.source_entries(state) if state else ():
        name = ev.get('name')
        if name in ids or name not in names:
            continue
        parent = ev.get('derived_from', '')
        matches = [x for x in steps if x.get('name') == parent and x.get('retained') is True]
        linked = bool(parent and len(matches) == 1 and ev.get('retained') is True and names[name] == 1
                      and matches[0].get('feature') == ev.get('feature') and matches[0].get('tool') == ev.get('tool')
                      and state['operations'].index(parent) < state['operations'].index(name))
        origin = matches[0]['source'] if linked else {}
        if linked:
            derived[parent].append(name)
        extras.append(dict(release=status['release'], run_id=status['run_id'], name=name, parent=parent,
                           parent_link=int(linked), parent_table=origin.get('csv_sha256', ''),
                           parent_line=origin.get('line', ''), parent_sha256=origin.get('row_sha256', ''),
                           tool=ev.get('tool', ''), original_credit=0))
    status['derived'] = sum(v['parent_link'] for v in extras)
    events = []
    for (identity, feature), decisions in group.items():
        matching = actual[identity, feature]
        record = dict(release=status['release'], manifest=status['manifest'], run_id=status['run_id'],
                   case=status['case'], plan_sha256=status['plan_sha256'], stages_sha256=status['stages_sha256'],
                   csv_sha256=identity[0], line=identity[1], row_sha256=identity[2], feature=feature,
                   operation='', tool='', actual_builder='', cls_sha256='', generated=0, replay=0,
                   gouge_holder_motion='missing', small_dual=0, indexed_dual=0, mesh_sha256='',
                   archive_level='', index_sha256='', index_line='', assisted=status['assisted'],
                   section_pending=status['section_pending'], derived='', state=status['state'],
                   parameter_state=status['parameter_state'], failure=int(status['state'] == 'failed'),
                   reason=status['reason'], quality='pending', event_sha256='')
        if status['state'] == 'saved':
            try:
                require(len(matching) == len(decisions) == 1 and ids[matching[0]['name']] == 1,
                        '同一原行与特征缺少唯一保留工序')
                ev = matching[0]
                require(ev['tool'].startswith(plan['workbench_binding']['resources']['tool_library']['sha256'] + ':'),
                        '实际刀具与选定刀库不符')
                bind_event(te, catalog, directory, ev, decisions[0], names, records, status, record,
                           info, checks, motion, mesh, idx.get((directory, identity)))
                record['derived'] = '|'.join(derived.get(ev['name'], []))
            except ERRORS as exc:
                record.update(reason=str(exc)[:220], failure=int(any(e.get('error') or e.get('rolled_back')
                                for e in matching) or record['gouge_holder_motion'] == 'flagged'))
        record['event_sha256'] = event_key(record)
        events.append(record)
    status.update(events=len(events), **{k: sum(r[k] for r in events) for k in ('generated', 'replay', 'indexed_dual')})
    return events, extras

def reconcile(catalog, events, target):
    groups = defaultdict(list)
    seen = {}
    for event in events:
        k = key(event)
        require(k in catalog and event['event_sha256'] == event_key(event), '试验身份与原行不符')
        eid = event['event_sha256']
        if eid in seen:
            require(seen[eid] == event, '同一试验存在冲突结果')
            continue
        seen[eid] = event
        groups[k].append(event)
    output = []
    for k, ref in catalog.items():
        observed = groups[k]
        latest = [r for r in observed if r['release'] == target]
        old = [r for r in observed if r['release'] != target]
        def best(all_events, field):
            return int(any(r[field] for r in all_events))
        direct = best(latest, 'replay')
        previous = best(old, 'replay')
        chosen = max(observed, key=lambda r: (r['replay'], r['generated'], r['release'] == target,
                                               r['indexed_dual'], r['run_id']), default={})
        gaps = [r for r in observed if r['generated'] and r['gouge_holder_motion'] != 'recorded']
        latest_checks = [r['gouge_holder_motion'] for r in latest if r['generated']]
        current_scoped = bool(latest_checks) and all(v == 'recorded' for v in latest_checks)
        output.append(dict(table=ref['table'], role=ref['family'], csv_sha256=k[0], block=ref['block'], line=k[1],
            row_sha256=k[2], operation=ref['fields']['name'], tool=ref['fields']['tool_name'],
            hit=int(bool(observed)), generated=best(observed, 'generated'), replay=best(observed, 'replay'),
            indexed_dual=best(observed, 'indexed_dual'), target_hit=int(bool(latest)),
            target_generated=best(latest, 'generated'), target_replay=direct,
            target_indexed_dual=best(latest, 'indexed_dual'), previous_replay=previous,
            retest=int(previous and not direct), new_replay=int(direct and not previous),
            repeated_replay=int(direct and previous), prior_failure=best(old, 'failure'),
            any_failure=best(observed, 'failure'), target_failure=best(latest, 'failure'),
            target_no_evidence=int(not direct), no_evidence=int(not observed),
            linked_repair=int(any(r['derived'] for r in observed)), assisted_replay=int(any(
                r['assisted'] and r['replay'] for r in observed)), gouge_holder_motion_pending=int(bool(gaps)),
            target_scoped_record=int(current_scoped), target_scoped_pending=int(not current_scoped),
            source_pending=int(any(not r['generated'] for r in latest) and not direct),
            section_pending=int(any(r['section_pending'] for r in observed)),
            machine_pending=1, quality_pending=1, events=len(observed), proof_release=chosen.get('release', ''),
            proof_event=chosen.get('event_sha256', '')))
    return output


def totals(records):
    columns = list(records[0])
    return dict(source_rows=len(records), **{k: sum(r[k] for r in records)
                 for k in columns[columns.index('hit'):columns.index('proof_release')]})


def timeline(releases, events, denominator):
    """Union by original identity across releases, without zeroing earlier failures."""
    seen, unresolved, result = set(), set(), []
    for release in releases:
        rows_now = [v for v in events if v['release'] == release]
        passed = {key(v) for v in rows_now if int(v['replay'])}
        failures = {key(v) for v in rows_now if int(v['failure'])}
        added, repeated = passed - seen, passed & seen
        recovered = unresolved & passed
        seen.update(passed)
        unresolved.update(failures)
        unresolved.difference_update(passed)
        require(len(seen) <= denominator, '原行去重后超过分母')
        result.append(dict(release=release, replay_rows=len(passed), new_rows=len(added),
                           repeated_rows=len(repeated), failure_linked=len(failures),
                           later_replayed=len(recovered), unresolved_failure_rows=len(unresolved),
                           cumulative_rows=len(seen), without_replay=denominator - len(seen)))
    return result


def rollup(master, report, baseline, target, output, history=(), checks=()):
    master, report, baseline, output = [p.resolve() for p in (master, report, baseline, output)]
    require(not output.exists(), '输出目录必须独立')
    known, source = versions(master, baseline, target)
    te = serial.load_source(source)[0]
    catalog = te.inventory()
    require(len(catalog) == 5273 and len({k[0] for k in catalog}) == 40, '原表分母变化，先核对版本')
    idx, indexes_used = indexes(master, report, catalog, te)
    params = parameter_history(history)
    cases, events, extras = [], [], []
    def accept(record, dest, directory=None, outer=None):
        cases.append(record)
        try:
            install = baseline if record['release'] == 'R13r' else master / 'kits' / record['release']
            found, extra = trial(te, catalog, master, install, idx, params, (record, dest, directory, outer))
            events.extend(found)
            extras.extend(extra)
        except ERRORS as exc:
            record.update(state='unresolved', reason=str(exc)[:220])
    reference = small(report / 'cases.json')
    require(reference['production_release'] is False, '基线用途不符')
    for r in reference['cases']:
        directory = Path(r['receipt']).resolve()
        accept(describe('R13r', digest(baseline / 'payload.sha256'), directory.name, r['key']),
               directory.parents[2], directory)
    for folder in sorted((master / 'runs').iterdir()):
        if not folder.is_dir():
            continue
        if not (folder / 'input.json').is_file():
            row = describe('unassigned', '', folder.name, folder.name.partition('_')[2])
            row.update(state='no_input', reason='开工目录缺输入回执，版本未确认')
            cases.append(row)
            continue
        inp = small(folder / 'input.json')
        manifest = inp.get('manifest')
        if manifest not in known:
            continue
        label = folder.name.partition('_')[2]
        status = describe(known[manifest], manifest, folder.name, label)
        if not (folder / 'suite.json').is_file():
            if (folder / 'review.json').is_file():
                report_data = small(folder / 'review.json')
                codes = report_data.get('codes', {})
                status.update(state='geometry_failed' if any(codes.values()) else 'geometry_only', reason=str(codes),
                              review_sha256=digest(folder / 'review.json'))
            cases.append(status)
            continue
        suite, = small(folder / 'suite.json')
        require(label == te.local_id(suite['key']), '控制器目录与选择不符')
        accept(status, folder / 'output' / label, outer=(folder, inp, suite))
    for path in checks:
        report_data = small(path)
        row = describe('separate', '', path.parent.name, '')
        row.update(state='outside_check' if report_data.get('passed') is True else 'outside_failed',
                   review_sha256=digest(path), reason=str(report_data.get('error') or '独立复核').strip().splitlines()[-1])
        cases.append(row)
    data = reconcile(catalog, events, target)
    by_table = defaultdict(list)
    for r in data:
        by_table[r['csv_sha256']].append(r)
    tables = [dict(table=v[0]['table'], role=v[0]['role'], csv_sha256=k, **totals(v)) for k, v in by_table.items()]
    releases = []
    for release in sorted(set(known.values()), key=lambda v: (v != 'R13r', v)):
        relevant = [e for e in events if e['release'] == release]
        releases.append(dict(release=release, attempts=sum(c['release'] == release for c in cases),
              original_rows=len(set(key(e) for e in relevant)), **{k: len({key(e) for e in relevant if e[k]})
              for k in ('generated', 'replay', 'indexed_dual', 'failure')},
              linked_derived=sum(e['release'] == release and e['parent_link'] for e in extras)))
    summary = dict(target=target, manifest=digest(source / 'payload.sha256'), tables=len(tables),
        tables_with_replay=sum(r['replay'] > 0 for r in tables),
        target_tables_with_replay=sum(r['target_replay'] > 0 for r in tables),
        **totals(data), derived_operations=sum(v['parent_link'] for v in extras),
        unlinked_operations=sum(not v['parent_link'] for v in extras),
        failed_source_trials=sum(c['state'] == 'failed' for c in cases),
        unresolved_trials=sum(c['state'] == 'unresolved' for c in cases),
        other_failed_checks=sum(c['state'] in ('outside_failed', 'non_csv_incomplete', 'geometry_failed') for c in cases),
        replay_events=sum(c['replay'] for c in cases), linked_saved_trials=sum(c['state'] == 'saved' for c in cases),
        saved_files_not_rehashed=sum(c['saved_record'] for c in cases),
        pending_batch_checks=sum(bool(c['sample_gap']) for c in cases),
        archived_double_only=True, meshes_opened=0, production_release=False)
    output.mkdir(parents=True, exist_ok=False)
    series = timeline([r['release'] for r in releases], events, len(data))
    require(series[-1]['cumulative_rows'] == summary['replay'], '逐版与逐行汇总不符')
    for name, values in [('tables', tables), ('releases', releases), ('timeline', series),
                         ('rows', data), ('events', events),
                         ('observed', [r for r in data if r['hit']]),
                         ('exceptions', [r for r in cases if r['state'] not in ('saved', 'non_csv', 'geometry_only')
                                         or r['sample_gap'] or r['parameter_state'] in ('nominal_mismatch','invalid')]),
                         ('trials', cases), ('additional', extras), ('indexes', indexes_used)]:
        if values:
            write(output / (name + '.csv'), values)
    (output / 'dashboard.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    from template_portable import seal
    seal(output)
    return summary


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('master', 'report', 'baseline', 'output'):
        cli.add_argument('--' + name, type=Path, required=True)
    cli.add_argument('--target', required=True)
    for name in ('history', 'checks'):
        cli.add_argument('--' + name, nargs='*', type=Path, default=[])
    result = rollup(**vars(cli.parse_args(argv)))
    print(json.dumps(result, ensure_ascii=True))
    return int(bool(result['unresolved_trials']))


if __name__ == '__main__':
    sys.exit(main())
