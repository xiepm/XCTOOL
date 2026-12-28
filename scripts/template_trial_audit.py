"""Reconcile a target release with its migration snapshot, keeping derived events separate."""
from pathlib import Path
import template_migration as migration
import template_retest as retest
import template_serial as serial
from template_serial import fingerprint, require, rows, sha, small, write


def extra_operations(task, state, records, report):
    """Link a retained repair only to an earlier retained source in the same part."""
    steps = retest.unique(state['csv_frame']['steps'], 'name')
    order = state['operations']
    require(len(order) == len(set(order)) == len(records) and set(records) == set(order), '工序顺序或回读重复')
    extra = {r['name']: r for r in state.get('auxiliary', []) if r.get('retained') is True}
    require(len(extra) == state.get('retained_repair_count', 0), '补加工计数或名称不符')
    if state.get('stock'):
        extra[state['stock']['name']] = state['stock']
    require(set(extra) == set(order) - set(steps), '附加工序与原行发生混淆')
    result = []
    for name in order:
        if name in steps:
            continue
        ev = extra[name]
        parent = ev.get('derived_from', '')
        record = records[name]['record']
        require(ev['tool'] == record['tool_id'] and record['builder'] == ev.get('native_builder', record['builder']),
                '补加工刀具或构造器不符')
        role = 'stock' if ev is state.get('stock') else 'auxiliary'
        if 'derived_from' in ev:
            base = steps.get(parent)
            require(base and base.get('retained') is True and ev.get('retained') is True
                    and ev.get('feature') and ev['feature'] == base['feature'] and ev['tool'] == base['tool']
                    and order.index(parent) < order.index(name), '派生父工序缺失、顺序或身份不符')
            role = 'derived'
        cls = ev.get('clsf_sha256', '')
        if cls:
            file = (report / (name + '.cls')).resolve()
            require(file.parent == report and sha(file) == cls, '派生刀位摘要变化')
        src = steps[parent]['source'] if parent else {}
        result.append(dict(case=task['case'], name=name, role=role, parent=parent,
            parent_line=src.get('line', ''), parent_row_sha256=src.get('row_sha256', ''),
            parent_csv_sha256=src.get('csv_sha256', ''), feature=ev.get('feature', ''), tool=ev['tool'],
            builder=record['builder'], cls_sha256=cls, original_row_credit=0, quality='pending'))
    return result


def plan_rows(task, raw, plan):
    bound = plan['workbench_binding']['resources']
    require(bound == plan['config']['automatic_sources'] and bound[task['role']]['sha256'] == task['csv_sha256']
            and bound['tool_library']['sha256'] == task['library_sha256'], '计划与源表或刀库不符')
    item, = [v for v in plan['process_lookup']['items'] if v.get('state') == 'csv' and
             (v.get('source') or {}).get('sha256') == task['csv_sha256']
             and v['source']['line'] == int(task['block'])]
    require(item['base_status'] == 'matched' and item['base_lines'] == [int(r['line']) for r in raw]
            and [migration.key(r) for r in raw] == [migration.key(s) for s in item['stages']], '实际命中原行不符')
    for row, step in zip(raw, item['stages'], strict=True):
        require(step['unique_tool'] is True and step['nx_subtype'] is True
                and step['nx_builder'] == row['builder'] and step['native_sha256'] == row['native_sha256']
                and step['process_type'] == row['process_type'], '实际原生模板或工序不符')
    return item


def recheck(source, attempt):
    """Rebuild lookup from a failed original plan, preserving its NX observations and row identities."""
    source, attempt = source.resolve(), attempt.resolve()
    job, = small(attempt / 'suite.json')
    inp, review = (small(attempt / name) for name in ('input.json', 'review.json'))
    dest = attempt / 'output' / job['key']
    run = small(dest / 'run.json')
    require(run['complete'] is False and not review['saved_verified'] and review['input_unchanged'] is True
            and run['stage'] == review['stage'] == 'generate' and job == run['test']
            and sha(Path(inp['part'])) == run['part_sha256'] == inp['part_sha256']
            and sha(source / 'tests/NxCouponCam.py') == inp['script'], '非同一试件的生成失败或输入变化')
    path = dest / 'plan.json'
    plan = small(path)
    runtime = serial.load_source(source)
    _, fc, _, _, _, frame, pocket, _, xc, _ = runtime
    import WorkbenchCurrent as current
    import WorkbenchQuick as quick
    state = dict(events=[])
    for role, name in job['selection']:
        xc.confirm(fc.cfg, state, role, name)
    selected = quick.proposal(fc.cfg, state, job.get('setup', {}))['xc_selection']
    bound = plan['workbench_binding']['resources']
    require(set(selected) == set(bound) and bound == plan['config']['automatic_sources'], '所选资源已经变化')
    mapping = {}
    for role, ref in bound.items():
        target = Path(selected[role]['path']).resolve()
        require(source in target.parents and sha(target) == selected[role]['sha256'] == ref['sha256']
                == sha(Path(ref['path'])), '不能将其他资源用于故障比对')
        mapping[ref['path']] = str(target)

    def relocated(obj):
        if isinstance(obj, dict):
            return {key: relocated(val) for key, val in obj.items()}
        if isinstance(obj, list):
            return [relocated(val) for val in obj]
        return mapping.get(obj, obj) if isinstance(obj, str) else obj

    trial = relocated(plan)
    resources = trial['workbench_binding']['resources']
    prior = plan['process_lookup']
    lookup = trial['process_lookup'] = fc.wm.search(fc.cfg, trial, resources, context=prior['context'])
    top, = [r for r in trial['template_matches'] if r['kind'] == 'top_region']
    old, = [v for v in prior['items'] if v['state'] == 'csv']
    hit, = [v for v in lookup['items'] if v['state'] == 'csv']
    require(hit['feature_id'] == old['feature_id'] and hit['source']['sha256'] == job['target']
            and [migration.key(v) for v in hit['stages']] == [migration.key(v) for v in old['stages']],
            '原表原行或特征变化')
    return dict(case=job['key'], prior_manifest=inp['manifest'], prior_plan=sha(path),
                source_manifest=sha(source / 'payload.sha256'), match_module=sha(Path(fc.wm.__file__)),
                table=resources['frame']['sha256'], library=resources['tool_library']['sha256'],
                explicit_shape=int('shape' in resources), lines=','.join(map(str, hit['base_lines'])),
                stock_reference=int(fc.wm.stock_reference(trial, resources, top)),
                exterior_refs=sum(v['kind'] == 'exterior' and v['state'] == 'reference' for v in lookup['items']),
                selected=len(frame.selection(lookup)), independent=int(pocket.independent(trial)),
                scope=current.scope(trial), target_execution='offline_only', quality='pending')


def target_attempts(task, folders):
    """A proven foreign manifest can be separated for reading, never for resubmission."""
    result = []
    for path in folders:
        if str(path) == task['prior_attempt']:
            continue
        receipt = path / 'input.json'
        if receipt.is_file():
            manifest = small(receipt).get('manifest')
            if (isinstance(manifest, str) and len(manifest) == 64
                    and all(c in '0123456789abcdef' for c in manifest) and manifest != task['manifest']):
                continue
        result.append(path)
    return result


def audit(queue, output, kit=None):
    queue, output = queue.resolve(), output.resolve()
    pins = migration.verify_seal(queue)
    order = list(rows(queue / 'order.csv'))
    bundle, = {Path(t['bundle']) for t in order}
    require(bundle / 'bindings.csv' in pins, '队列未关联冻结迁移表')
    migration.verify_seal(bundle)
    release, = rows(bundle / 'releases.csv')
    tasks = retest.unique(rows(bundle / 'cases.csv'), 'case')
    target = Path(release['target_source'])
    if kit:
        from template_portable import target_paths
        controller, = {Path(t['controller']) for t in tasks.values()}
        target, _, manifest, script = target_paths(kit, controller)
        tasks = {k: dict(v, kit=kit, manifest=manifest, script=script) for k, v in tasks.items()}
    te, _, _, _, _, frame, pocket, *_ = serial.load_source(target)
    import verify_trial_parameters as parameters
    import WorkbenchCurrent as current
    import WorkbenchMatch as match
    for module in (parameters, current, match):
        require(target in Path(module.__file__).resolve().parents, '审计模块版本混用')
    catalog = te.inventory()
    selected = [tasks[e['case']] for e in order]
    seen = retest.observed(selected)
    data = list(rows(bundle / 'rows.csv'))
    summary, original, others, failures = [], [], [], []
    for task in selected:
        case = task['case']
        raw = [v for v in data if v['case'] == case]
        attempts = target_attempts(task, seen[case])
        missing_old = bool(task['prior_attempt'] and Path(task['prior_attempt']) not in seen[case])
        status = dict(case=case, manifest=task['manifest'], attempt='', state='not_observed',
                      stage='', receipt_sha256='', review_sha256='', saved_sha256='', plan_sha256='',
                      stages_sha256='', source_rows=len(raw), hits=0, replays=0, assisted=0, derived=0,
                      original_stock='', cleanup_stock='', parameter_state='', parameter_issue='',
                      quality='pending', reason='')
        summary.append(status)
        if missing_old or len(attempts) > 1:
            status['state'] = 'ambiguous_history'
            continue
        if not attempts:
            continue
        folder, = attempts
        status['attempt'] = str(folder)
        job, = [v for v in small(Path(task['suite'])) if v['key'] == case]
        require(fingerprint(job) == task['job_sha256'], '任务已变化')
        info, evidence = serial.read_receipt(dict(task, part=job['part']), folder, catalog, te)
        status.update({k: v for k, v in info.items() if k in status})
        if info['state'] not in ('saved_review', 'failed_review'):
            continue
        dest = folder / 'output' / case
        if not (dest / 'plan.json').is_file():
            continue
        plan = small(dest / 'plan.json')
        status['plan_sha256'] = sha(dest / 'plan.json')
        item = plan_rows(task, raw, plan)
        status['hits'] = len(raw)
        extra, origin = [], []
        for r, step in zip(raw, item['stages'], strict=True):
            ev = evidence.get(migration.key(r), {})
            observed = dict(r, actual_tool_id=ev.get('tool', ''), operation_id=ev.get('name', ''),
                            cls_sha256=ev.get('cls', ''), assisted_scan='0', derived='')
            observed['audit_level'] = migration.direct_level(observed, [(migration.key(r), ev)])
            origin.append(observed)
            original.append(dict(case=case, feature=item['feature_id'], line=r['line'], csv_sha256=r['csv_sha256'],
                               row_sha256=r['row_sha256'], process_type=r['process_type'], operation=r['operation'],
                               requested_tool=step['tool'], catalog_tool_id=r['catalog_tool_id'],
                               native_sha256=r['native_sha256'], builder=r['builder'], hit=1,
                               execution=info['state'], operation_id=observed['operation_id'],
                               actual_tool_id=observed['actual_tool_id'], level=observed['audit_level'],
                               target_cls=observed['cls_sha256'], quality='pending'))
        if info['state'] == 'failed_review':
            q = plan['process_lookup']
            base = plan['workbench_binding']['resources']
            top = [v for v in plan['template_matches'] if v['kind'] == 'top_region']
            failures.append(dict(case=case, plan_sha256=status['plan_sha256'], frame=base['frame']['sha256'],
                library=base['tool_library']['sha256'], block=item['source']['line'], level=item['level'],
                exterior_selected=int('shape' in base), top_levels=','.join(v['level'] for v in q['items']
                    if v['kind'] == 'top_region'), independent=int(pocket.independent(plan)),
                pocket_eligible=int(pocket.eligible(q, item)), matched_frames=len(frame.selection(q)),
                exterior_refs=sum(v['kind'] == 'exterior' and v['state'] == 'reference' for v in q['items']),
                stock_reference=int(match.stock_reference(plan, base, top[0])) if len(top) == 1 else '',
                scope=current.scope(plan), error=info['reason'].splitlines()[-1]))
            continue
        report = Path(info['report'])
        state = small(report / 'stages.json')
        issues, assisted = migration.original_chain(origin, state)
        require(not issues, '保存回执原行不完整 ' + '|'.join(issues))
        for r in origin:
            path = (report / (r['operation_id'] + '.cls')).resolve()
            require(path.parent == report and sha(path) == r['cls_sha256'], '原行刀位摘要不符')
        records = retest.unique(small(report / 'parameters.json')['operations'], 'id')
        extra = extra_operations(task, state, records, report)
        others.extend(extra)
        review = parameters.verify(folder)
        status.update(replays=sum(r['audit_level'] >= 4 for r in origin),
                      assisted=sum(assisted and r['audit_level'] >= 5 for r in origin),
                      derived=sum(v['role'] == 'derived' for v in extra),
                      original_stock=state['original']['residual']['stock'],
                      cleanup_stock=state.get('cleanup', {}).get('residual', {}).get('stock', ''),
                      parameter_state=review['state'], parameter_issue=review.get('reason', ''))
    output.mkdir(parents=True, exist_ok=False)
    for name, records in (('cases', summary), ('original', original), ('additional', others), ('failures', failures)):
        if records:
            write(output / (name + '.csv'), records)
    return dict(original_rows=len(original), replays=sum(v['replays'] for v in summary),
                derived=sum(v['derived'] for v in summary), failed_plans=len(failures))
