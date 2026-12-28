"""Reproduce historical coupon selections on one frozen kit, offline. Never start a journal."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import re
import shutil

import template_ledger as ledger
import template_portable as portable
import template_serial as serial
from template_migration import key
from template_retest import unique
from template_serial import fingerprint, require, rows, sha, small, write


def read_board(folder, expected):
    index = folder / 'files.csv'
    require(sha(index) == expected == (folder / 'files.sha256').read_text('ascii').strip(),
            '原行看板摘要不符')
    files = unique(rows(index), 'path')
    for name in ('rows.csv', 'events.csv', 'trials.csv', 'additional.csv', 'dashboard.json'):
        require(name in files, '缺看板文件 ' + name)
    for name, info in files.items():
        file = folder / name
        require(file.resolve().parent == folder and file.name == name
                and file.stat().st_size == int(info['size']) and ledger.digest(file) == info['sha256'],
                '看板文件变化 ' + name)
    return small(folder / 'dashboard.json')


def backlog(folder, catalog, target):
    """Recompute the existing ledger decision. A '0' in a CSV is not a truthy event."""
    events = unique(rows(folder / 'events.csv'), 'event_sha256')
    for e in events.values():
        for field in ('failure', 'assisted', 'generated', 'replay', 'section_pending', 'indexed_dual'):
            require(e[field] in ('0', '1'), '历史证据标志不完整')
            e[field] = int(e[field])
    reconciled = ledger.reconcile(catalog, events.values(), target)
    pending = defaultdict(list)
    for row, recorded in zip(reconciled, rows(folder / 'rows.csv'), strict=True):
        require({k: '' if v is None else str(v) for k, v in row.items()} == recorded, '原行汇总与实际事件不一致')
        if not row['retest']:
            continue
        proof = events[row['proof_event']]
        require(proof['release'] != target and proof['state'] == 'saved' and proof['generated']
                and proof['replay'] and not proof['failure'] and key(proof) == key(row)
                and proof['operation'] and ledger.valid(proof['cls_sha256']), '原行缺有效历史回放')
        pending[proof['run_id']].append((row, proof))
    return pending, events


def saved(t, root, target):
    """Only a sealed, saved attempt on a different release may be excluded from duplicate detection."""
    folder = Path(t['folder']).resolve()
    dest = folder.parents[2]
    raw = dest / 'run.json'
    require(t['state'] == 'saved' and t['release'] != target and t['saved_record'] == '1'
            and t['production_release'] == 'False' and ledger.valid(t['manifest'])
            and dest.name == t['case'] and folder.parent == dest / 'reports/Current'
            and ledger.digest(raw) == t['receipt_sha256']
            and ledger.digest(folder / 'plan.json') == t['plan_sha256'] == ledger.digest(dest / 'plan.json')
            and ledger.digest(folder / 'stages.json') == t['stages_sha256'], '历史回执、计划或阶段变化')
    run = small(raw)
    job = run['test']
    require(job['key'] == t['case'] and run['complete'] is True and run['stage'] == 'verify'
            and not run.get('error') and ledger.valid(run['part_sha256'])
            and ledger.valid(run['saved_sha256']) and run['saved_sha256'] == t['saved_sha256']
            and Path(run['saved_path']).resolve() == dest / 'P4_TEST.prt', '未完成或未保存的旧任务')
    if t['release'] == 'R13r':
        require(folder.name == t['run_id'] and not t['review_sha256'] and root / 'runs' not in folder.parents,
                '基线试验目录不符')
    else:
        old = root / 'runs' / t['run_id']
        require(old.resolve().parent == root / 'runs' and dest == old / 'output' / job['key']
                and ledger.digest(old / 'review.json') == t['review_sha256']
                and small(old / 'suite.json') == [job], '历史主控批次不匹配')
        inp, review = small(old / 'input.json'), small(old / 'review.json')
        require(inp['manifest'] == t['manifest'] and inp['part_sha256'] == run['part_sha256']
                and inp['script'] == ledger.digest(root / (t['release'] + 'src') / 'tests/NxCouponCam.py')
                and Path(review['receipt']).resolve() == raw and review['rc'] == 0
                and review['input_unchanged'] is True and review['saved_verified'] is True
                and review['production_release'] is False and review['stage'] == 'verify',
                '旧回执版本、保存或输入不符')
    return run


def bindings(source, runtime, job, old):
    """Reproduce the journal's actual explicit and default resource choices, including setup."""
    _, fc, _, _, _, _, _, _, xc, _ = runtime
    import WorkbenchQuick as quick
    import WorkbenchMachine as machine
    import WorkbenchStrategy as strategy
    state = {'events': []}
    for role, name in job['selection']:
        xc.confirm(fc.cfg, state, role, name)
    conditions = dict(job.get('setup', {}))
    if 'machine' in conditions:
        state['xc_machine'], state['xc_allow_flip'] = machine.settings(conditions)
    state = quick.proposal(fc.cfg, state, conditions)
    refs = {k: dict(path=v['path'], sha256=v['sha256']) for k, v in state['xc_selection'].items()}
    require(not strategy.rear(state) and not job.get('isolated') and refs.keys() == old.keys(),
            '普通串行通道不支持反面、独立刀库或资源变更')
    resources = []
    for role, v in sorted(refs.items()):
        file = Path(v['path']).resolve()
        relative = file.relative_to(source)
        require(Path(old[role]['path']).parts[-len(relative.parts):] == relative.parts
                and sha(file) == v['sha256'] == old[role]['sha256'], '资源路径或内容变化 ' + role)
        resources.append(dict(case=job['key'], role=role, relative=relative.as_posix(), sha256=v['sha256'],
                              selection=dict(job['selection']).get(role, 'quick')))
    return refs, resources


def geometry(archive, models, job, run, fc):
    part = job['part']
    require(re.fullmatch(r'XC_[a-f0-9]{16}\.prt', part), '试件文件名不符')
    path = archive / 'nxread' / part
    step = path.with_suffix('.step').name
    matches = [m for m in models if m['model']['step'] == step]
    require(matches and len({fingerprint([m['model'], m['geometry']]) for m in matches}) == 1,
            '同名几何缺失或冲突')
    ref = matches[0]
    geom = fc.geometry_digest(ref['geometry'])
    require(part == 'XC_' + geom[:16] + '.prt', '试件与几何摘要不符')
    card = dict(part=part, part_sha256=run['part_sha256'], step_sha256=ref['model']['sha256'],
                geometry_sha256=geom, readback_sha256=sha(path.with_suffix('.json')))
    analysis = serial.validate_model(archive, ref, card, sha)
    # Geometry may have been made for a different table. No operation or tool comes from this index.
    return dict(model=ref['model'], geometry=ref['geometry'], id=job['key']), card, analysis


def hole_route(case, job, run, library, stages, detail, bores, plan):
    offsets = run['blank']['offsets']
    require(job.get('blank') == {'top': 0., 'side': 0.} and run['origin'] == [0., 0., 0.]
            and set(offsets) == {sign + axis for sign in ('Positive', 'Negative') for axis in 'XYZ'}
            and all(type(n) in (int, float) and n == 0 for n in offsets.values())
            and serial.bore_mill(case, library, stages, [r['catalog_tool_id'] for r in detail], bores)
            and bores.independent(plan), '仅允许已核对原表、已读回净毛坯的单孔圆柱铣')


def preview(source, runtime, catalog, model, analysis, run, plan, selected):
    te, fc, _, _, bores, frame, _, tools, _, tm = runtime
    job = run['test']
    old = plan['workbench_binding']['resources']
    refs, resources = bindings(source, runtime, job, old)
    first = selected[0][0]
    h, block = first['csv_sha256'], int(first['block'])
    role, = [k for k, v in refs.items() if v['sha256'] == h]
    require(role in ('hole', 'frame') and job['target'] == h and not model['geometry']['notes']
            and all((r['csv_sha256'], int(r['block'])) == (h, block) for r, _ in selected),
            '每次只允许一个原表工序块')
    operations = [dict(line=r['line'], sha256=r['row_sha256'], tool=r['tool'], operation=r['operation'])
                  for r, _ in selected]
    case = dict(model, operations=operations, role=role, table_sha256=h, line=block)
    index = fc.wm.catalog(fc.cfg, refs)[0]
    graph = tm.geo.recognize_extended(analysis)
    items, matches, holes = tm.evaluate(analysis, graph, refs, index['frame', refs['frame']['sha256']][1])
    inventory = tm.qualify(items, refs)
    item, = [r for r in items if r.get('status') == 'matched' and r.get('role') == role
             and r.get('block_line') == block and r.get('source', {}).get('sha256') == h]
    stages, detail = serial.source_rows(case, job, refs, catalog, item, tools)
    te.wc.validate_chain(role, index[role, h][1], block, stages, kind=item['kind'])
    library = tools.Library(refs['tool_library'])
    for step, r, (original, ev) in zip(stages, detail, selected, strict=True):
        library.check_preview(step)
        require(r['tool_bound'] and not r['tool_review'] and r['native_verified']
                and r['catalog_tool_id'] == ev['tool'] and r['builder'] == ev['actual_builder']
                and r['builder'] != 'PointToPointBuilder', '实际刀具、原生模板或构造器不符')
        r.update(proof_event=ev['event_sha256'], previous_operation=ev['operation'],
                 previous_cls=ev['cls_sha256'], previous_tool=ev['tool'], previous_repair=ev['derived'],
                 previous_dual=ev['indexed_dual'], assisted=ev['assisted'], prior_failure=original['prior_failure'],
                 target_replay=0, quality='pending', section_pending=original['section_pending'])
    preview = dict(analysis=analysis, automatic_features=graph, template_matches=items,
                   automatic_strategy_matches=matches, original_hole_matches=holes, template_inventory=inventory)
    lookup = fc.wm.search(fc.cfg, preview, refs)
    hit, = frame.selection(lookup)
    prior, = [r for r in plan['process_lookup']['items'] if r['state'] == 'csv']
    require(not frame.pending(lookup) and all(v is hit or (v['kind'] == 'exterior' and
            v['state'] == 'reference' and not v['stages']) for v in lookup['items']), '存在额外工序')
    for winner in (hit, prior):
        require(winner['source']['sha256'] == h and winner['source']['line'] == block
                and winner['kind'] == item['kind'] and winner['base_lines'] == [r['line'] for r in detail]
                and [key(v) for v in winner['stages']] == [key(v) for v in detail], '所选原行变化或不全')
    if role == 'hole':
        hole_route(case, job, run, refs['tool_library'], stages, detail, bores, plan)
        require(bores.eligible(hit) and first['section_pending'], '圆柱铣命中缺少截面待核标记')
    else:
        require('blank' not in job and all(s['process_type'] in ('301', '503') for s in stages),
                '框槽原表工艺或毛坯待核')
    return role, hit['kind'], detail, resources

def parameter_review(source, trials):
    """Run the target reader against small archives. These results do not replace the original decisions."""
    import verify_trial_parameters as checker
    import WorkbenchSlotCorner as corner
    require(all(source in Path(m.__file__).resolve().parents for m in (checker, corner)), '参数检查器版本不符')
    results, diffs, corners = {}, [], []
    for rid, t in trials.items():
        if t['state'] != 'saved':
            continue
        folder = Path(t['folder'])
        result = checker.verify(folder)
        run_id = dict(run_id=rid, case=t['case'], release=t['release'])
        results[rid] = dict(**run_id, manifest=t['manifest'], receipt_sha256=t['receipt_sha256'],
                            stages_sha256=t['stages_sha256'], original_state=t['parameter_state'],
                            parameter_state=result['state'], reason=result.get('reason', ''),
                            evidence_sha256=result.get('evidence_sha256', ''), production_release=False)
        for field, number in (('stored_speed_differences', 4003), ('stored_feed_differences', 4004)):
            for diff in result.get(field, []):
                diffs.append(dict(**run_id, uf=number, **diff))
        state = small(folder / 'stages.json')
        for ev in state.get('auxiliary', []):
            if not re.fullmatch('REST_CORNER_[0-9]+', ev['name']):
                continue
            params = small(folder / 'parameters.json')
            cfg = small(folder / 'plan.json')['config']
            record = unique(params['operations'], 'id')[ev['name']]['record']
            require(ledger.digest(folder / 'stages.json') == t['stages_sha256'] and
                    ledger.digest(folder / 'plan.json') == t['plan_sha256'] and
                    ledger.digest(folder / 'parameters.json') == small(folder / 'current.json')['parameters_sha256'],
                    '清根证据摘要不一致')
            corner.replay(state, params)
            local = corner.parameters(cfg, dict(tool={'dimensions_mm': {'D': record['d']}}, radius=ev['radius_mm']))
            for k, name in (('cut_feed', 'feed'), ('approach_feed', 'approach_feed'),
                            ('depth_per_cut', 'stepdown'), ('stepover', 'stepover')):
                corners.append(dict(**run_id, name=ev['name'], after=ev['after_finish'], diameter=record['d'],
                                    radius=ev['radius_mm'], field=name, global_value=cfg[k],
                                    local_value=local[k], readback=record[name],
                                    local_match=int(math.isclose(local[k], record[name], rel_tol=1e-12, abs_tol=1e-10)),
                                    checker_state=result['state'], original_credit=0))
    return results, diffs, corners


def pack_history(initial, updated, before, after):
    """Reject regressions in the archive, including the disappearance of a recovered failure."""
    require(initial['target'] == updated['target'] and initial['manifest'] == updated['manifest']
            and initial['source_rows'] == updated['source_rows'] and initial['tables'] == updated['tables']
            and initial['production_release'] is False and updated['production_release'] is False
            and not updated['unresolved_trials'], '看板版本、分母或待核状态不符')
    for eid, old in before.items():
        require(after.get(eid) == old, '旧事件丢失或被覆盖 ' + eid)


def order(cards, first):
    priorities = {name: idx for idx, name in enumerate(first)}
    require(len(priorities) == len(first) and priorities.keys() <= cards.keys(), '优先任务重复或缺失')
    def rank(name):
        c = cards[name]
        return (priorities.get(name, len(first)), c['role'] != 'hole', c['part'], c['table'], name)
    ordered = []
    for i, name in enumerate(sorted(cards, key=rank), 1):
        c = cards[name]
        wave = 'first' if name in priorities or c['role'] == 'hole' else 'reserve'
        ordered.append(dict(rank=i, wave=wave, **c))
    return ordered


def summarize(cards):
    ids, groups = set(), set()
    for c in cards:
        group = c['part_sha256'], c['csv_sha256'], c['block']
        require(group not in groups, '同几何、同表、同块重复')
        groups.add(group)
        for line in c['lines'].split(','):
            identity = c['csv_sha256'], int(line)
            require(identity not in ids, '同表物理行重复，核对行摘要和原始试件')
            ids.add(identity)
    return dict(jobs=len(cards), geometries=len({c['part_sha256'] for c in cards}),
                tables=len({c['csv_sha256'] for c in cards}), original_rows=len(ids))


def copy_inputs(output, archive, models, cards):
    for sub in ('nxread', 'coupons'):
        (output / sub).mkdir()
    files = set()
    for c in cards:
        name = c['part']
        for path in (archive / 'nxread' / name, (archive / 'nxread' / name).with_suffix('.json'),
                     archive / 'coupons' / models[c['case']]['model']['step']):
            if path not in files:
                shutil.copyfile(path, output / path.relative_to(archive))
                files.add(path)
        serial.validate_model(output, models[c['case']], c, sha)


def build(board, expected_board, updated, expected_updated, archive, controller, kit, output, first):
    require(not output.exists(), '请使用新的独立输出目录')
    source, installed, manifest, script = portable.target_paths(kit, controller)
    original = read_board(board, expected_board)
    summary = read_board(updated, expected_updated)
    require((kit, manifest) == (summary['target'], summary['manifest']), '目标版本或载荷不符')
    runtime = serial.load_source(source)
    te, fc = runtime[:2]
    catalog = te.inventory()
    prior, old_events = backlog(board, catalog, kit)
    groups, events = backlog(updated, catalog, kit)
    pack_history(original, summary, old_events, events)
    original_keys = {key(r) for group in prior.values() for r, _ in group}
    require(len(original_keys) == original['retest'] and all(key(r) in original_keys
            for group in groups.values() for r, _ in group), '新增历史原行需要单独评审')
    trials = unique(rows(updated / 'trials.csv'), 'run_id')
    checks, differences, corners = parameter_review(source, trials)
    archive_models = small(archive / 'coupons/cases.json')
    cards, models, jobs, details, resources = {}, {}, {}, {}, {}
    allowed = []
    for rid, selected in groups.items():
        selected.sort(key=lambda pair: pair[0]['line'])
        t = trials[rid]
        run = saved(t, controller.parent, kit)
        job = run['test']
        name = job['key']
        require(name not in cards and re.fullmatch('[A-Za-z0-9_-]{1,60}', name)
                and all(all(e[k] == t[k] for k in ('case', 'manifest', 'release', 'plan_sha256', 'stages_sha256'))
                        for _, e in selected), '重复任务或证据归属冲突')
        model, card, analysis = geometry(archive, archive_models, job, run, fc)
        plan = small(Path(t['folder']) / 'plan.json')
        role, kind, detail, refs = preview(source, runtime, catalog, model, analysis, run, plan, selected)
        head = selected[0][0]
        block = int(head['block'])
        h = job['target']
        alias = h[:12] + '_' + str(block)
        resources[name], models[name], jobs[name], details[name] = refs, model, job, detail
        library, = [r for r in refs if r['role'] == 'tool_library']
        cards[name] = dict(case=name, alias=alias, **card, job_sha256=fingerprint(job), kind=kind, role=role,
                           table=head['table'], csv_sha256=h, block=block, lines=','.join(str(d['line']) for d in detail),
                           processes=','.join(d['process_type'] for d in detail),
                           tools=','.join(d['requested_tool'] for d in detail),
                           tool_library=Path(library['relative']).stem, library_sha256=library['sha256'],
                           release=t['release'], run_id=rid, original_state=t['parameter_state'],
                           rechecked=checks[rid]['parameter_state'], section_pending=head['section_pending'],
                           pending='save,reopen,original,parameters,cls,dual,gouge,holder,motion,machine,fixture,quality'
                           + (',full_bore_section' if role == 'hole' else ''), production_release=False)
        for prior_run in trials.values():
            if prior_run['case'] != name or prior_run['state'] != 'saved':
                continue
            historical = saved(prior_run, controller.parent, kit)
            require(historical['test'] == job and historical['part_sha256'] == card['part_sha256']
                    and prior_run['manifest'] != manifest, '同键历史任务配置、输入或版本异常')
            previous = {key(e) for e in events.values() if e['run_id'] == prior_run['run_id'] and e['replay']}
            require(previous == {key(d) for d in detail}, '旧任务行集合不符')
            allowed.append(prior_run)
    ordered = order(cards, first)
    stats = summarize(ordered)
    require(stats['original_rows'] == summary['retest'], '复测分母变化')
    priority = summarize([c for c in ordered if c['wave'] == 'first'])
    def flatten(records):
        return [v for c in ordered for v in records[c['case']]]
    portable.installed_files(source, installed, flatten(resources))
    require((source, installed, manifest, script) == portable.target_paths(kit, controller), '目标安装变化')
    source_info = dict(kit=kit, manifest=manifest, journal_sha256=script, controller_sha256=sha(controller),
                       board_sha256=expected_board, updated_sha256=expected_updated,
                       models_sha256=sha(archive / 'coupons/cases.json'),
                       checker_sha256=sha(source / 'scripts/verify_trial_parameters.py'),
                       corner_sha256=sha(source / 'src/WorkbenchSlotCorner.py'))
    output.mkdir(parents=True, exist_ok=False)
    copy_inputs(output, archive, models, ordered)
    for file, values in [('jobs.json', jobs), ('coupons/cases.json', models)]:
        (output / file).write_text(json.dumps([values[c['case']] for c in ordered], ensure_ascii=False, indent=1),
                                   encoding='utf8')
    for file, entries in [('cases', ordered), ('resources', flatten(resources)), ('rows', flatten(details)),
                          ('source', [source_info]), ('registered', allowed), ('parameters', checks.values()),
                          ('differences', differences), ('corners', corners)]:
        if entries:
            write(output / (file + '.csv'), entries)
    shutil.copyfile(updated / 'events.csv', output / 'history.csv')
    for name in ('additional.csv', 'exceptions.csv'):
        if (updated / name).is_file():
            shutil.copyfile(updated / name, output / name)
    data = dict(kit=kit, manifest=manifest, priority=priority, total=stats,
                previous_replay=original['replay'], current_replay=summary['replay'],
                previous_direct=original['target_replay'], current_direct=summary['target_replay'],
                prior_failure=summary['prior_failure'], section_pending=summary['section_pending'],
                registered=len(allowed), target_execution='not_run_by_queue', production_release=False)
    (output / 'summary.json').write_text(json.dumps(data, indent=2), 'utf8')
    portable.seal(output)
    return dict(**data, sha256=sha(output / 'files.csv'))

def seen_cases(cards, registered, controller, bundle):
    """Recognise starts before review.json exists. Seeing a start never gives the source row credit."""
    tasks = [dict(case=k, controller=controller, folder=bundle / 'nxread')
             for k in {name for c in cards for name in (c['case'], c['alias'])}]
    seen = portable.retest.observed(tasks)
    root = controller.parent / 'runs'
    found = {c['case']: set(seen[c['case']]) | set(seen[c['alias']]) for c in cards}
    for folder in root.iterdir():
        if not folder.is_dir():
            continue
        inp = small(folder / 'input.json') if (folder / 'input.json').is_file() else {}
        suite = small(folder / 'suite.json') if (folder / 'suite.json').is_file() else []
        for j in suite or [{}]:
            for c in cards:
                same_input = j.get('part') == c['part'] or inp.get('part_sha256') == c['part_sha256']
                if same_input and (not j.get('target') or j['target'] == c['csv_sha256']):
                    found[c['case']].add(folder)
    for t in registered:
        if t['release'] != 'R13r':
            found[t['case']].discard(root / t['run_id'])
    return {k: sorted(str(f) for f in v) for k, v in found.items() if v}


def checks(bundle, expected, controller, kit):
    sealed = portable.verify(bundle, expected)
    require(all(bundle / k in sealed for k in ('registered.csv', 'summary.json', 'parameters.csv')),
            '缺少历史批次或摘要')
    pin, = rows(bundle / 'source.csv')
    source, installed, manifest, script = portable.target_paths(kit, controller)
    require((kit, manifest, script, sha(controller)) ==
            (pin['kit'], pin['manifest'], pin['journal_sha256'], pin['controller_sha256']),
            '版本、安装或调度入口发生变化')
    cards = list(rows(bundle / 'cases.csv'))
    index = unique(cards, 'case')
    jobs = unique(small(bundle / 'jobs.json'), 'key')
    models = unique(small(bundle / 'coupons/cases.json'), 'id')
    require(jobs.keys() == index.keys() == models.keys() and summarize(cards) == small(bundle / 'summary.json')['total'],
            '队列与原行、模型或任务集合不符')
    registered = unique(rows(bundle / 'registered.csv'), 'run_id')
    for t in registered.values():
        run = saved(t, controller.parent, kit)
        require(run['test'] == jobs[t['case']] and run['part_sha256'] == index[t['case']]['part_sha256']
                and t['manifest'] != manifest, '跨版本重用输入异常')
    def digest(p):
        require(p in sealed, '试件未纳入交接清单')
        return sha(p)
    for c in cards:
        job = jobs[c['case']]
        require(c['run_id'] in registered and registered[c['run_id']]['case'] == c['case']
                and fingerprint(job) == c['job_sha256'] and job['target'] == c['csv_sha256']
                and job['part'] == c['part'] and not job.get('isolated'), '任务与回执不符')
        serial.validate_model(bundle, models[c['case']], c, digest)
    portable.installed_files(source, installed, list(rows(bundle / 'resources.csv')))
    require((source, installed, manifest, script) == portable.target_paths(kit, controller), '取号时安装变化')
    blocked = seen_cases(cards, registered.values(), controller, bundle)
    return cards, blocked, pin


def select(cards, blocked, case):
    if case:
        return portable.select(cards, blocked, case)
    return portable.select([c for c in cards if c['wave'] == 'first'], blocked, None)


def release(action, bundle, expected, controller, kit, case=None):
    cards, blocked, pin = checks(bundle, expected, controller, kit)
    data = dict(kit=kit, manifest=pin['manifest'], input_sha256=expected, production_release=False)
    if action == 'status':
        return dict(**data, blocked=blocked, **{k: [c['case'] for c in cards
                    if c['wave'] == k and c['case'] not in blocked] for k in ('first', 'reserve')})
    c = select(cards, blocked, case)
    portable.verify(bundle, expected)
    require(not seen_cases(cards, rows(bundle / 'registered.csv'), controller, bundle).get(c['case']),
            '取号期间已开工')
    return dict(**data, case=c['case'], wave=c['wave'], part_sha256=c['part_sha256'], job_sha256=c['job_sha256'],
                csv_sha256=c['csv_sha256'], lines=c['lines'], processes=c['processes'], pending=c['pending'],
                controller=str(controller), controller_sha256=pin['controller_sha256'],
                arguments=[kit, str(bundle / 'nxread'), str(bundle / 'jobs.json'), c['case']])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for act in ('build', 'next', 'status'):
        p = commands.add_parser(act)
        p.add_argument('--controller', type=Path, required=True)
        p.add_argument('--kit', required=True)
        if act == 'build':
            for name in ('board', 'updated', 'archive', 'output'):
                p.add_argument('--' + name, type=Path, required=True)
            for name in ('expected-board', 'expected-updated'):
                p.add_argument('--' + name, required=True)
            p.add_argument('--first', nargs='*', default=[])
        else:
            p.add_argument('bundle', type=Path)
            p.add_argument('--expected', required=True)
            if act == 'next':
                p.add_argument('--case')
    args = {k: v.resolve() if isinstance(v, Path) else v for k, v in vars(parser.parse_args(argv)).items()}
    try:
        if args['action'] == 'build':
            del args['action']
            data = build(**args)
        else:
            data = release(**args)
    except ledger.ERRORS as exc:
        parser.error(str(exc))
    print(json.dumps(data, ensure_ascii=True))
    return 0


