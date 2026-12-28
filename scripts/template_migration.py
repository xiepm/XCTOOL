"""Compare two offline release snapshots. Only the owner's serial runner may start a trial."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
import sys

import template_serial as serial
from template_serial import fingerprint, require, rows, sha, small, write


def key(row):
    return row['csv_sha256'], int(row['line']), row['row_sha256']


def inventory(root):
    result = {}
    for line in (root / 'payload.sha256').read_text('utf-8-sig').splitlines():
        digest, name = line.split('  ', 1)
        require(re.fullmatch('[a-f0-9]{64}', digest) and name not in result
                and root in (root / name).resolve().parents, '清单路径或摘要不符')
        result[name] = digest
    require(result, '空载荷')
    return result


def changes(before, after):
    return {path: (before.get(path, ''), after.get(path, ''))
            for path in sorted(before.keys() | after.keys()) if before.get(path) != after.get(path)}


def seal(directory, paths):
    index = directory / 'bindings.csv'
    write(index, (dict(path=str(path), sha256=value) for path, value in sorted(paths.items())))
    (directory / 'bindings.sha256').write_text(sha(index), 'ascii')


def verify_seal(directory):
    index = directory / 'bindings.csv'
    require(sha(index) == (directory / 'bindings.sha256').read_text('ascii').strip(), '迁移表已变化')
    pinned = {}
    for row in rows(index):
        path = Path(row['path'])
        require(path not in pinned and sha(path) == row['sha256'], '冻结资产发生变化 ' + str(path))
        pinned[path] = row['sha256']
    return pinned


def pin(paths, path):
    path = path.resolve()
    digest = sha(path)
    require(paths.setdefault(path, digest) == digest, '读取期间变更 ' + str(path))
    return digest


def direct_level(row, observations):
    """A missing batch check cannot create or erase a separately verified original replay."""
    events = [e for k, e in observations if k == key(row) and e.get('level', 0) >= 2]
    if len(events) != 1:
        return 0
    ev, = events
    if (ev.get('failure') or ev.get('redirect') or ev.get('equivalent')
            or not row['cls_sha256'] or row['cls_sha256'] != ev.get('cls')
            or not row['operation_id'] or row['operation_id'] != ev.get('name')
            or not row['catalog_tool_id'] or row['actual_tool_id'] != ev.get('tool')
            or row['actual_tool_id'] != row['catalog_tool_id']):
        return 0
    return ev['level']


def capture_observations(source, output):
    te = serial.load_source(source)[0]
    catalog = te.inventory()
    events = {}
    for t in rows(output / 'cases.csv'):
        if t['state'] == 'saved_review':
            observed = []
            te.audit(Path(t['report']), catalog, attempts=observed, streaming_only=True)
            events[t['case']] = observed
    records = []
    for r in rows(output / 'rows.csv'):
        level = direct_level(r, events.get(r['case'], []))
        records.append(dict(case=r['case'], csv_sha256=r['csv_sha256'], line=r['line'],
                            row_sha256=r['row_sha256'], audit_level=level, single_replay=int(level >= 4),
                            queue_replay=r['replay'], queue_gap=r['gap']))
    write(output / 'observations.csv', records)


def capture(queue, output):
    """Run separately from compare, so Python never mixes two source checkouts."""
    queue, output = queue.resolve(), output.resolve()
    jobs = serial.checked_tasks(queue)
    first = jobs[0]
    source = Path(first['source'])
    require(all(all(t[k] == first[k] for k in ('source', 'manifest', 'kit', 'script', 'controller'))
                for t in jobs) and first['manifest'] == sha(source / 'payload.sha256')
            and first['script'] == sha(source / 'tests/NxCouponCam.py'), '队列混用版本')
    summary = serial.status(queue, output)
    capture_observations(source, output)
    scope = {k: first[k] for k in ('source', 'manifest', 'kit', 'script', 'controller')}
    scope.update(queue=str(queue), queue_sha256=sha(queue / 'files.csv'))
    write(output / 'scope.csv', [scope])
    paths = {}
    for path in [queue / 'files.csv', queue / 'tasks.csv', queue / 'rows.csv', source / 'payload.sha256',
                 source / 'tests/NxCouponCam.py', *output.glob('*.csv')]:
        pin(paths, path)
    seal(output, paths)
    return summary


def snapshot(queue, prior, target):
    pinned = verify_seal(prior)
    for name in ('scope.csv', 'rows.csv', 'cases.csv', 'observations.csv'):
        require(prior / name in pinned, '快照范围不完整')
    scope, = rows(prior / 'scope.csv')
    require(queue == Path(scope['queue']) and scope['queue_sha256'] == sha(queue / 'files.csv'),
            '快照与输入队列不符')
    tasks = serial.checked_tasks(queue)
    previous = list(rows(prior / 'cases.csv'))
    require(len(tasks) == len(previous) and all(all(old[k] == item[k] for k in item)
            and all(item[k] == scope[k] for k in ('manifest', 'source', 'script', 'kit', 'controller'))
            for old, item in zip(previous, tasks)), '试件选择或版本不符')
    r = list(rows(prior / 'rows.csv'))
    frozen = list(rows(queue / 'rows.csv'))
    require(len(r) == len(frozen) == len({key(a) for a in r})
            and all(all(a[k] == b[k] for k in b) for a, b in zip(r, frozen)), '源行归属错误')
    for row, observation in zip(r, rows(prior / 'observations.csv'), strict=True):
        require(key(row) == key(observation) and row['case'] == observation['case']
                and row['replay'] == observation['queue_replay'], '单刀回放的来源不符')
        row['audit_level'] = int(observation['audit_level'])
    source = Path(scope['source'])
    require(sha(source / 'payload.sha256') == scope['manifest'] != sha(target / 'payload.sha256')
            and source != target, '不是两个可区分的冻结版本')
    return scope, previous, r, pinned


def original_chain(raw, state):
    """Require retained original operations. A repair, namesake or same cutter is insufficient."""
    steps = state.get('csv_frame', {}).get('steps', [])
    expected = [key(r) for r in raw]
    actual = []
    reasons = []
    for step in steps:
        s = step.get('source') or {}
        if ('derived_from' in step or 'derived_from' in s or step.get('error')
                or step.get('rolled_back') or step.get('retained') is not True):
            reasons.append('non_original_or_rolled_back')
            continue
        actual.append(key(s))
    if expected and expected[-1] not in actual:
        reasons.append('terminal_original_missing')
    if actual != expected or state.get('csv_frame', {}).get('planned') != len(expected):
        reasons.append('ordered_chain_incomplete')
    names = [s['name'] for s in steps]
    expected_names = set(names)
    original = state.get('original_operations', [])
    if (len(expected_names) != len(names) or
            any([n for n in order if n in expected_names] != names
                for order in (original, state.get('operations', [])))):
        reasons.append('original_order_unproven')
    for row, item in zip(raw, steps):
        if (not row['actual_tool_id'] or row['actual_tool_id'] != item.get('tool')
                or row['catalog_tool_id'] != row['actual_tool_id'] or row['operation_id'] != item['name']
                or row['native_sha256'] != item['source'].get('native_sha256')
                or row['builder'] != item['source'].get('nx_builder') or not row['cls_sha256']
                or item.get('clsf_sha256') != row['cls_sha256'] or row['audit_level'] < 4):
            reasons.append('row_tool_or_replay_unproven')
    aux = [x for x in state.get('auxiliary', []) if x.get('retained') is True]
    if expected_names.intersection(x.get('name') for x in aux):
        reasons.append('auxiliary_reuses_original_name')
    assisted = bool(aux or state.get('retained_repair_count') or state.get('final_verification') == 'cleanup'
                    or any(r.get('derived') or r.get('assisted_scan') == '1' for r in raw))
    return list(dict.fromkeys(reasons)), assisted


def receipt_gate(t, receipt, review, input_record, saved_hash):
    require(input_record['manifest'] == t['manifest'] and input_record['script'] == t['script']
            and input_record['part_sha256'] == receipt['part_sha256'] == t['part_sha256']
            and fingerprint(receipt['test']) == t['job_sha256'], '跨版本、跨任务或试件串用')
    require(t['state'] == 'saved_review' and t.get('saved_verified') == 'True' and receipt['complete'] is True
            and review['saved_verified'] is True and review['input_unchanged'] is True
            and review['rc'] == 0 and review['production_release'] is False
            and review['stage'] == receipt['stage'] == 'verify'
            and saved_hash and saved_hash == receipt.get('saved_sha256') == t.get('saved_sha256'),
            '未保存或保存后内容不符')


def verify_run(t, raw, paths):
    attempt = Path(t['attempt']).resolve()
    dest = attempt / 'output' / t['case']
    report = Path(t['report']).resolve()
    require(attempt.parent == Path(t['controller']).parent / 'runs'
            and report.parent == dest / 'reports/Current', '回执位置与任务不一致')
    receipt, review = dest / 'run.json', attempt / 'review.json'
    require(pin(paths, receipt) == t['receipt_sha256'] and pin(paths, review) == t['review_sha256']
            and pin(paths, report / 'stages.json') == t['stages_sha256']
            and pin(paths, report / 'plan.json') == t['plan_sha256']
            and pin(paths, dest / 'plan.json') == t['requested_sha256'], '回执文件已变更')
    for p in (attempt / 'input.json', attempt / 'suite.json', report / 'current.json'):
        pin(paths, p)
    receipt_gate(t, small(receipt), small(review), small(attempt / 'input.json'), pin(paths, dest / 'P4_TEST.prt'))
    old_job, = small(attempt / 'suite.json')
    require(fingerprint(old_job) == t['job_sha256'], '试算选择不一致')
    st = small(report / 'stages.json')
    plan = small(report / 'plan.json')
    bound = plan['workbench_binding']['resources']
    require(bound[t['role']]['sha256'] == t['csv_sha256']
            and bound['tool_library']['sha256'] == t['library_sha256'], '实际刀库或任务源表不符')
    root = Path(t['controller']).parent / 'kits' / t['kit']
    resources = {}
    for role, ref in bound.items():
        p = Path(ref['path']).resolve()
        require(root in p.parents and pin(paths, p) == ref['sha256'], '原安装资源、路径或摘要变化')
        resources[role] = (p.relative_to(root).as_posix(), ref['sha256'])
    issues, assisted = original_chain(raw, st)
    return st, resources, issues, assisted


def impacts(t, state, delta, resources):
    """Classify observed evidence, without treating the module inventory as an execution trace."""
    live = bool(state)
    frame = t['role'] == 'frame'
    web = bool((state.get('multiside') or {}).get('web'))
    scoped = bool(state.get('multiside') or state.get('profile'))
    cavity = any(s.get('native_builder') == 'CavityMillingBuilder' and s.get('retained') is True
                 for s in state.get('auxiliary', []))
    deps = {
        'src/WorkbenchMatch.py': 'source_catalog',
        'src/WorkbenchCsvTools.py': 'preview_tool_identity',
        'src/WorkbenchCsvFrame.py': 'execution_chain',
        'src/WorkbenchStrategy.py': 'tool_pair_review',
        'src/WorkbenchCsv.py': 'original_binding',
        'src/WorkbenchCurrent.py': 'current_execution',
        'tests/NxCouponCam.py': 'journal',
    }
    if frame:
        deps['runtime/xc/xc_frame_source_matching.py'] = 'frame_dimensions'
    if state.get('original', {}).get('mesh') or state.get('cleanup', {}).get('mesh'):
        deps['src/WorkbenchMaterial.py'] = 'material_receipt'
    if state.get('multiside'):
        deps['src/WorkbenchIndexed.py'] = 'indexed_setup'
    if web:
        for name in ('WorkbenchP4', 'WorkbenchWeb', 'WorkbenchNcm', 'WorkbenchP4Recheck'):
            deps['src/' + name + '.py'] = 'web_entry'
    if scoped and cavity:
        for name in ('WorkbenchP4Motion', 'WorkbenchEntryAudit'):
            deps['src/' + name + '.py'] = 'scoped_cavity'
    for role, (path, _) in resources.items():
        deps[path] = 'resource_' + role
    return {path: deps[path] for path in sorted(delta) if live and path in deps}


def decision(t, changed, issues, target_error):
    if t['hold']:
        return 'held'
    if target_error:
        return 'rebind_review'
    if t['state'] != 'saved_review':
        return 'prior_queue' if t['state'] == 'not_run' else 'interrupted_review'
    if issues:
        return 'source_incomplete_review'
    return 'retest' if changed else 'history_only'


def historical_checks(task, state, frame, target, paths):
    """Read old observations with the target's pure checks, never as a target execution."""
    folder = Path(task['report'])
    plan = small(folder / 'plan.json')
    candidates = [r for r in plan['process_lookup']['items']
                  if r.get('state') == 'csv' and (r.get('source') or {}).get('sha256') == task['csv_sha256']]
    steps = state['csv_frame']['steps']
    qualified = task['role'] == 'frame' and frame._bound_chain([r['source'] for r in steps])
    planned = frame.bound_finishes(plan, candidates) if qualified else []
    parents = frame._bound_parents(state) if qualified else []
    closes = bool(parents) and all(frame.closes_bound_pocket(state, p) for p in parents)
    result = dict(case=task['case'], run_manifest=task['manifest'], prior_plan=task['plan_sha256'],
                  prior_stages=task['stages_sha256'], original_terminal=steps[-1]['name'],
                  source_qualifies=int(qualified), expected_repairs=','.join(p['name'] for p in planned),
                  retained_parents=','.join(p['name'] for p in parents),
                  retained_repairs=','.join(p['name'] for p in state.get('auxiliary', []) if p.get('retained')),
                  closure_check='not_applicable' if not qualified else str(closes),
                  parameter_check='unavailable', missing_conditions='', target_execution='not_observed')
    if (target / 'scripts/verify_trial_parameters.py').is_file():
        import verify_trial_parameters as parameters
        require(target in Path(parameters.__file__).resolve().parents, '不能混用另一版本的参数检查')
        pin(paths, Path(parameters.__file__))
        for filename in ('preflight.json', 'prepath.json', 'parameters.json', 'preflight_comparison.json'):
            path = folder / filename
            if path.is_file():
                pin(paths, path)
        report = parameters.verify(folder)
        result.update(parameter_check=report['state'],
                      missing_conditions='|'.join(f'{k}={v}' for k, v in
                                                  sorted(report.get('missing_conditions', {}).items())))
    return result


def target_binding(t, raw, runtime, catalog, originals, paths, refs_old, target):
    te, fc, match, suites, bores, frame, pocket, tools, xc, tm = runtime
    suites_path = Path(t['suite'])
    pin(paths, suites_path)
    job, = [q for q in small(suites_path) if q['key'] == t['case']]
    require(fingerprint(job) == t['job_sha256'] and job['target'] == t['csv_sha256']
            and not job.get('isolated'), '作业或隔离分流变化')
    folder = Path(t['folder'])
    models = [c['model'] for c in small(folder.parent / 'coupons/cases.json')
              if fc.geometry_digest(c['geometry']) == t['geometry_sha256']]
    require(models and all(model == models[0] for model in models), '几何相同但模型回执有冲突')
    model = models[0]
    original = originals[t['case']]
    require(fc.geometry_digest(original['geometry']) == t['geometry_sha256']
            and [(original['table_sha256'], op['line'], op['sha256']) for op in original['operations']]
            == [key(r) for r in raw], '原行或几何在新版变化')
    case = dict(original, model=model)
    binding = dict(t, step_sha256=model['sha256'])
    analysis = serial.validate_model(folder.parent, case, binding, lambda p: pin(paths, p))
    refs = {role: xc.item(fc.cfg, role, name) for role, name in job['selection']}
    for role, ref in refs.items():
        p = Path(ref['path']).resolve()
        require(target in p.parents and pin(paths, p) == ref['sha256'], '目标资源不符')
        if role in refs_old:
            require((p.relative_to(target).as_posix(), ref['sha256']) == refs_old[role],
                    '关联源表或刀库路径变化 ' + role)
    for role, (path, digest) in refs_old.items():
        require(pin(paths, target / path) == digest, '关联资源变化 ' + role)
    require(refs[t['role']]['sha256'] == t['csv_sha256'] and
            refs['tool_library']['sha256'] == t['library_sha256'], '原始模板或刀库已经变化')
    index = fc.wm.catalog(fc.cfg, refs)[0]
    frame_table = index['frame', refs['frame']['sha256']][1]
    items = tm.evaluate(analysis, tm.geo.recognize_extended(analysis), refs, frame_table)[0]
    items = [q for q in items if q['role'] == t['role'] and q['source']['sha256'] == t['csv_sha256']]
    statuses = match.results_for(case, items, True)
    require(all(statuses.get((op['line'], op['sha256'])) == 'matched' for op in original['operations']),
            '目标版本未完整命中')
    item, = [q for q in items if q.get('block_line') == original['line'] and q.get('status') == 'matched']
    tm.qualify([item], refs)
    stages, details = serial.source_rows(case, job, refs, catalog, item, tools)
    library = tools.Library(refs['tool_library'])
    te.wc.validate_chain(t['role'], index[t['role'], t['csv_sha256']][1], original['line'], stages,
                         kind=item['kind'])
    for prior, step, evidence in zip(raw, stages, details, strict=True):
        library.check_preview(step)
        if t['state'] == 'new':
            prior['catalog_tool_id'] = evidence['catalog_tool_id']
        require(evidence['tool_bound'] and evidence['native_verified'] and not evidence['tool_review']
                and all(prior[k] == evidence[k] for k in
                        ('catalog_tool_id', 'native_sha256', 'builder', 'process_type', 'requested_tool')),
                '目标刀具、工艺或原生模板变化')
        step['parameter_source'] = catalog[key(prior)]['fields']
    import WorkbenchStrategy as strategy
    if t['role'] == 'hole':
        require(t['lane'] in ('finish-mill', 'bore-mill') and job.get('blank') == dict(top=0., side=0.)
                and not strategy.rear(dict(xc_selection=refs)) and
                serial.bore_mill(case, refs['tool_library'], stages, [e['catalog_tool_id'] for e in details], bores),
                '目标孔链需要独立复核')
    else:
        lane, hold = serial.classify(case, job, refs['tool_library'], stages,
                    [e['catalog_tool_id'] for e in details], bores, frame, pocket,
                    rear=strategy.rear(dict(xc_selection=refs)))
        require(lane == 'frame' and not hold, '目标框槽协议或刀具绑定变化 ' + hold)
    # This is a source-only prerequisite. Actual NX offsets and finish execution remain unknown.
    qualified = t['role'] == 'frame' and frame._bound_chain(stages)
    return 'conditional_finish_' + str(len(stages)) if qualified else 'source_chain_' + str(len(stages))


def extra_task(wave, runtime, originals, paths):
    _, _, _, suites, *_ = runtime
    (case, b, job, _), = serial.wave_inputs(wave, lambda p: pin(paths, p), originals, suites, False)
    require(case['role'] == 'frame' and not job.get('isolated') and
            len(small(wave / 'dispatch/jobs.json')) == 1, '新增波次必须是独立框槽试件')
    t = dict(wave=wave.name, case=case['id'], role=case['role'], kind=case['geometry']['kind'],
             csv_sha256=case['table_sha256'],
             table=case['table'], block=str(case['line']), lines=b['lines'], geometry_sha256=b['geometry_sha256'],
             library_sha256=b['library_sha256'], folder=str(wave / 'nxread'), part=b['part'],
             part_sha256=b['part_sha256'], readback_sha256=b['readback_sha256'], job_sha256=b['job_sha256'],
             suite=str(wave / 'dispatch/jobs.json'), lane='frame', hold='', state='new', attempt='')
    return t, case, job


def check_new(t, case, job, runtime, catalog):
    _, _, _, suites, _, _, _, _, _, _ = runtime
    expected = suites.coupon_job(case)
    require(fingerprint(job) == fingerprint(dict(expected, blank=dict(top=0., side=0.))),
            '新增试件与既有净尺寸型腔配置不符')
    evidence = []
    for op in case['operations']:
        identity = t['csv_sha256'], op['line'], op['sha256']
        record = catalog[identity]
        evidence.append(dict(case=t['case'], csv_sha256=t['csv_sha256'], line=op['line'], row_sha256=op['sha256'],
                             builder=record['native']['builder'], native_sha256=record['native']['sha256'],
                             requested_tool=op['tool'], process_type=record['fields']['process_type'],
                             catalog_tool_id='', operation=op['operation']))
    return evidence


def choose_distinct(tasks):
    """Retests of an affected source have priority over duplicates of the same table and geometry."""
    candidates = [r for r in tasks if r['action'] in ('retest', 'new_branch')]
    result = []
    covered, pairs = set(), set()
    for r in sorted(candidates, key=lambda t: (not t['target_scope'].startswith('conditional_finish_'),
                                                 t['action'] != 'new_branch', t['case'])):
        pair = r['geometry_sha256'], r['csv_sha256']
        branch = (r['target_scope'], r['types'], r['role'])
        if pair in pairs or branch in covered:
            continue
        pairs.add(pair)
        covered.add(branch)
        result.append(r)
    return result


def compare(queue, prior, target, kit, output, add=None):
    queue, prior, target, output = (p.resolve() for p in (queue, prior, target, output))
    scope, tasks, records, paths = snapshot(queue, prior, target)
    require(re.fullmatch('[A-Za-z0-9_-]+', kit) and kit != scope['kit'], '必须指定不同的目标安装')
    source = Path(scope['source'])
    controller = Path(scope['controller'])
    pin(paths, controller)
    pin(paths, Path(__file__))
    pin(paths, prior / 'bindings.csv')
    pin(paths, queue / 'files.sha256')
    for r in rows(queue / 'files.csv'):
        paths[Path(r['file'])] = r['sha256']
    old, new = inventory(source), inventory(target)
    delta = changes(old, new)
    for root, manifest in ((source, old), (target, new)):
        for name in delta:
            if name in manifest:
                require(pin(paths, root / name) == manifest[name], '变更文件与清单不符 ' + name)
    script = pin(paths, target / 'tests/NxCouponCam.py')
    if script != scope['script']:
        delta['tests/NxCouponCam.py'] = (scope['script'], script)
    new_manifest = pin(paths, target / 'payload.sha256')
    runtime = serial.load_source(target)
    te, fc = runtime[:2]
    catalog = te.inventory()
    originals = {c['id']: c for c in fc.build_cases(set())}
    for module in (*runtime, fc.wm, fc.cfg, te.wc):
        pin(paths, Path(module.__file__))
    if add:
        t, case, job = extra_task(add.resolve(), runtime, originals, paths)
        require(t['case'] not in {q['case'] for q in tasks} and t['geometry_sha256'] not in
                {q['geometry_sha256'] for q in tasks}, '新增试件与旧波次重复')
        tasks.append(t)
        records.extend(check_new(t, case, job, runtime, catalog))
    require(len({key(r) for r in records}) == len(records), '跨波次原行重复')
    groups = defaultdict(list)
    for r in records:
        groups[r['case']].append(r)
    detail, jobs, modules, checks = [], [], defaultdict(set), []
    for t in tasks:
        ident = t['case']
        group = groups[ident]
        require(group and ','.join(str(r['line']) for r in group) == t['lines'], '清单原行顺序不一致')
        st, linked, issues, assisted = {}, {}, [], False
        if t['state'] == 'saved_review':
            st, linked, issues, assisted = verify_run(t, group, paths)
            if not issues:
                checks.append(historical_checks(t, st, runtime[5], target, paths))
        affected = impacts(t, st, delta, linked)
        for name in affected:
            modules[name].add(ident)
        target_scope, problem = '', ''
        # Keep unstarted queue entries on their own baseline. Do not automatically switch their kits.
        if t['state'] in ('saved_review', 'new'):
            try:
                target_scope = target_binding(t, group, runtime, catalog, originals, paths, linked, target)
            except (OSError, ValueError, AttributeError, KeyError, IndexError, TypeError) as exc:
                problem = str(exc)[:300] or type(exc).__name__
        action = decision(t, affected, issues, problem)
        if t['state'] == 'new' and not problem:
            action = 'new_branch' if target_scope.startswith('conditional_finish_') else 'scope_review'
        common = dict(wave=t['wave'], case=ident, role=t['role'], kind=t['kind'], table=t['table'], block=t['block'],
                      csv_sha256=t['csv_sha256'], geometry_sha256=t['geometry_sha256'],
                      part_sha256=t['part_sha256'], prior_state=t['state'], action=action, target_scope=target_scope,
                      modules='|'.join(affected), module_roles='|'.join(affected.values()),
                      source_file=linked.get(t['role'], ('', ''))[0],
                      actual_library=linked.get('tool_library', ('', ''))[0],
                      reasons='|'.join([*issues, problem or t['hold']]).strip('|'),
                      library_sha256=t['library_sha256'], assisted=int(assisted))
        jobs.append(dict(common, lines=t['lines'], types=','.join(r['process_type'] for r in group),
                    lane=t['lane'], prior_attempt=t['attempt'], job_sha256=t['job_sha256'], folder=t['folder'],
                    suite=t['suite'] if action in ('retest', 'new_branch') else '', kit=kit,
                    manifest=new_manifest, script=script, controller=str(controller)))
        for r in group:
            detail.append(dict(common, line=r['line'], row_sha256=r['row_sha256'], operation=r['operation'],
                process_type=r['process_type'], builder=r['builder'], native_sha256=r['native_sha256'],
                catalog_tool_id=r['catalog_tool_id'], actual_tool_id=r.get('actual_tool_id', ''),
                prior_path=int(not issues and r.get('audit_level', 0) >= 3),
                prior_replay=int(not issues and r.get('audit_level', 0) >= 4),
                prior_level=r.get('audit_level', 0), prior_queue_replay=r.get('replay', 0),
                prior_gap=r.get('gap', ''), operation_id=r.get('operation_id', ''),
                derived=r.get('derived', ''), prior_cls=r.get('cls_sha256', ''), prior_mesh=r.get('mesh_sha256', ''),
                prior_stages=t.get('stages_sha256', ''), target_execution='not_observed', quality='pending'))
    output.mkdir(parents=True, exist_ok=False)
    selected = choose_distinct(jobs)
    write(output / 'modules.csv', (dict(module=k, prior_sha256=a, target_sha256=b,
          associated_cases='|'.join(sorted(modules[k])), scope='linked' if modules[k] else 'no_direct_trace')
          for k, (a, b) in delta.items()))
    write(output / 'cases.csv', jobs)
    write(output / 'rows.csv', detail)
    if checks:
        write(output / 'historical_checks.csv', checks)
    if selected:
        write(output / 'priority.csv', selected)
    write(output / 'releases.csv', [dict(prior_source=str(source), prior_manifest=scope['manifest'],
          prior_kit=scope['kit'], queue_sha256=scope['queue_sha256'], target_source=str(target),
          target_manifest=new_manifest, target_kit=kit, target_script=script)])
    for path in output.glob('*.csv'):
        pin(paths, path)
    seal(output, paths)
    return dict(module_changes=len(delta), rows=len(detail), by_action=dict(Counter(r['action'] for r in detail)),
                proposed=[r['case'] for r in selected])


def available(t, seen):
    if (t['action'] not in ('new_branch', 'retest') or not t['suite']
            or t['lane'] not in ('frame', 'bore-mill', 'finish-mill')):
        return False
    allowed = [Path(t['prior_attempt'])] if t['action'] == 'retest' and t['prior_attempt'] else []
    return sorted(seen) == sorted(allowed)


def next_task(bundle, case=None):
    bundle = bundle.resolve()
    pinned = verify_seal(bundle)
    require(bundle / 'priority.csv' in pinned, '没有可投递的优先组')
    tasks = list(rows(bundle / ('cases.csv' if case else 'priority.csv')))
    seen = serial.started(tasks)
    eligible = [r for r in tasks if (not case or r['case'] == case) and available(r, seen[r['case']])]
    if case:
        require(len(eligible) == 1, '非迁移任务，或已开工、已出现额外目录')
    if not eligible:
        return ''
    item = eligible[0]
    root = Path(item['controller']).parent
    kit = root / 'kits' / item['kit']
    require((kit / 'installation.json').is_file(), '尚未找到目标隔离安装 ' + item['kit'])
    install = small(kit / 'installation.json')
    require(install.get('Isolated') is True and install['Manifest'].lower() == item['manifest']
            == sha(kit / 'payload.sha256') and sha(root / 'integration/tests/NxCouponCam.py') == item['script'],
            '目标安装或 journal 与冻结版本不符')
    job, = [v for v in small(Path(item['suite'])) if v['key'] == item['case']]
    part = Path(item['folder']) / job['part']
    require(not part.with_suffix('.error').exists() and sha(part) == item['part_sha256']
            and not job.get('isolated') and fingerprint(job) == item['job_sha256'], '待投递试件或任务已变化')
    return item['case']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('capture', 'compare'):
        p = sub.add_parser(action)
        p.add_argument('--queue', type=Path, required=True)
        p.add_argument('--output', type=Path, required=True)
        if action == 'compare':
            p.add_argument('--prior', type=Path, required=True)
            p.add_argument('--target', type=Path, required=True)
            p.add_argument('--kit', required=True)
            p.add_argument('--add', type=Path)
    check = sub.add_parser('next')
    check.add_argument('bundle', type=Path)
    check.add_argument('--case')
    options = vars(parser.parse_args(argv))
    action = options.pop('action')
    print({'capture': capture, 'compare': compare, 'next': next_task}[action](**options))


if __name__ == '__main__':
    main()

