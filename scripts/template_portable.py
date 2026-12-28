"""Portable, unbound input sets for small original-template coupons. No NX calls."""
import argparse
import json
from pathlib import Path
import re
import shutil

import template_migration as migration
import template_retest as retest
import template_serial as serial
from template_serial import fingerprint, require, rows, sha, small, write


def seal(root):
    files = sorted(p for p in root.rglob('*') if p.is_file())
    index = root / 'files.csv'
    write(index, (dict(path=p.relative_to(root).as_posix(), size=p.stat().st_size, sha256=sha(p)) for p in files))
    (root / 'files.sha256').write_text(sha(index), 'ascii')


def verify(root, expected):
    index = root / 'files.csv'
    require(sha(index) == expected == (root / 'files.sha256').read_text('ascii').strip(), '移交清单摘要不符')
    seen = set()
    for row in rows(index):
        rel = Path(row['path'])
        path = root / rel
        require(not rel.is_absolute() and not rel.drive and '..' not in rel.parts
                and path.resolve() == path and path not in seen and path.is_file()
                and path.stat().st_size == int(row['size']) and sha(path) == row['sha256'],
                '移交输入路径或内容不符 ' + row['path'])
        seen.add(path)
    require(all(root / name in seen for name in ('jobs.json', 'cases.csv', 'rows.csv', 'resources.csv',
            'history.csv', 'source.csv', 'coupons/cases.json')), '移交输入不完整')
    return seen


def historical(case, part, ledger, old, attempts):
    """Do not infer absence from an old aggregate reporting zero operations."""
    ident, digest = case['id'], case['table_sha256']
    keys = [(digest, r['line'], r['sha256']) for r in case['operations']]
    require(len(keys) == len(set(keys)) and all(
            ledger[k]['case'] == ident and ledger[k]['row_state'] == 'candidate'
            and ledger[k]['started'] == '0' and not ledger[k]['index_hints']
            and old[k]['最佳证据'] == '未见命中' and old[k]['关联批次'] == '0' and old[k]['刀路批次'] == '0'
            for k in keys), '已有历史记录或原行不完整 ' + ident)
    records = []
    for line, entry in enumerate(attempts, 2):
        path = Path(entry['回执'])
        require(ident not in path.parts, '历史回执已有同键 ' + ident)
        if entry['试件'] != part:
            continue
        if path.name == 'run.json':
            trial = small(path)
            job = trial['test']
            require(job['key'] != ident and job['target'] != digest, '同一输入已试算该模板')
            proof = path
            other = job['target']
        else:
            require(path.name == 'report.html', '未知历史记录类型')
            proof = path.parent / 'plan.json'
            plan = small(proof)
            other = plan['workbench_binding']['resources']['frame']['sha256']
            require(other != digest, '同一输入已关联该框槽表')
            for item in plan['process_lookup']['items']:
                require((item.get('source') or {}).get('sha256') != digest, '历史计划包含目标来源')
            stages = path.parent / 'stages.json'
            if stages.is_file():
                previous = small(stages).get('csv_frame', {}).get('steps', [])
                require(not any(migration.key(s['source']) in keys for s in previous), '历史执行包含同一原行')
                records.append(dict(case=ident, index_line=line, kind='stages', other_table=other, sha256=sha(stages)))
        records.append(dict(case=ident, index_line=line, kind=proof.name, other_table=other, sha256=sha(proof)))
    if not records:
        records.append(dict(case=ident, index_line='', kind='no_same_input', other_table='', sha256=''))
    return records


def load(source, ids):
    runtime = serial.load_source(source)
    originals = {c['id']: c for c in runtime[1].build_cases(set()) if c['id'] in ids}
    require(len(originals) == len(ids), '试件键不完整或重复')
    return runtime, runtime[0].inventory(), originals


def prepare_case(source, runtime, catalog, case, job, data):
    """Check the ordinary frame route, including the actual default resource selection."""
    te, fc, match, suites, bores, frame, pocket, tools, xc, tm = runtime
    import WorkbenchQuick as quick
    import WorkbenchStrategy as strategy
    for module in (quick, strategy):
        require(source in Path(module.__file__).resolve().parents, '离线预检源码混用')
    require(case['role'] == 'frame' and not case['geometry']['notes'] and not job.get('isolated')
            and fingerprint(suites.coupon_job(case)) == fingerprint(job)
            and 'blank' not in job, '仅支持原始普通框槽任务')
    state = {'events': []}
    for role, name in job['selection']:
        xc.confirm(fc.cfg, state, role, name)
    state = quick.proposal(fc.cfg, state, job.get('setup', {}))
    refs = {k: dict(path=v['path'], sha256=v['sha256']) for k, v in state['xc_selection'].items()}
    selected = dict(job['selection'])
    resources = []
    for role, ref in sorted(refs.items()):
        path = Path(ref['path']).resolve()
        require(source in path.parents and sha(path) == ref['sha256'], '资源不在目标源码内或摘要不符')
        resources.append(dict(case=case['id'], role=role, source='explicit' if role in selected else 'quick',
                              relative=path.relative_to(source).as_posix(), sha256=ref['sha256']))
    h = case['table_sha256']
    require(h == refs['frame']['sha256'] == job['target'], '目标框槽表变化')
    index = fc.wm.catalog(fc.cfg, refs)[0]
    table = index['frame', h][1]
    analysis = data['analysis']
    graph = tm.geo.recognize_extended(analysis)
    items, matches, holes = tm.evaluate(analysis, graph, refs, table)
    inventory = tm.qualify(items, refs)
    item, = [r for r in items if r.get('status') == 'matched' and r.get('role') == 'frame'
             and r.get('source', {}).get('sha256') == h and r.get('block_line') == case['line']]
    stages, detail = serial.source_rows(case, job, refs, catalog, item, tools)
    te.wc.validate_chain('frame', table, case['line'], stages, kind=item['kind'])
    library = tools.Library(refs['tool_library'])
    for step, r in zip(stages, detail, strict=True):
        library.check_preview(step)
        require(r['tool_bound'] and not r['tool_review'] and r['native_verified'], '刀具或原生模板未核实')
    lane, hold = serial.classify(case, job, refs['tool_library'], stages, [r['catalog_tool_id'] for r in detail],
                                 bores, frame, pocket, rear=strategy.rear(state))
    require(lane == 'frame' and not hold, '不可交付普通框槽通道 ' + hold)
    preview = dict(analysis=analysis, automatic_features=graph, template_matches=items,
                   automatic_strategy_matches=matches, original_hole_matches=holes, template_inventory=inventory)
    lookup = fc.wm.search(fc.cfg, preview, refs)
    winner, = frame.selection(lookup)
    require(winner['source']['sha256'] == h and winner['source']['line'] == case['line']
            and winner['base_lines'] == [r['line'] for r in detail]
            and [migration.key(v) for v in winner['stages']] == [migration.key(v) for v in detail]
            and not frame.pending(lookup), '未完整选中目标原行')
    refs_found = [t for t in lookup['items'] if t is not winner]
    if 'shape' in refs:
        require(len(refs_found) == 1 and refs_found[0]['kind'] == 'exterior'
                and refs_found[0]['state'] == 'reference' and not refs_found[0]['stages'], '外形基准不完整')
        reference = 'exterior_preview'
    else:
        require(not refs_found and winner['kind'] in ('capsule_slot', 'through_capsule_slot'),
                '缺少可核对的外形基准')
        reference = 'needs_native_stock_reference'
    return detail, resources, reference


def existing(jobs, root, controller):
    tasks = [dict(case=k, folder=str(root / 'nxread'), controller=str(controller)) for k in jobs]
    return retest.observed(tasks)


def build(source, archive, ledger, index, controller, output, cases):
    source, archive, controller, output = (p.resolve() for p in (source, archive, controller, output))
    require(not output.exists() and controller.is_file() and not any(existing(cases, output, controller).values()),
            '输出已存在或试件已经开工')
    runtime, catalog, originals = load(source, cases)
    archive_cases = retest.unique((c for c in small(archive / 'coupons/cases.json') if c['id'] in cases), 'id')
    def records(file):
        return {migration.key(r): r for r in rows(file) if r['csv_sha256'] in
                {v['table_sha256'] for v in originals.values()}}
    ledger_rows, indexed = records(ledger), records(index)
    attempts = list(rows(archive / 'attempts.csv'))
    models, jobs, data, tools, resources, history = [], [], [], [], [], []
    copies = {}
    for rank, key in enumerate(cases, 1):
        original, old = originals[key], archive_cases[key]
        require(original['geometry'] == old['geometry'] and original['table_sha256'] == old['table_sha256'],
                '归档几何或表格不一致')
        c = dict(original, model=old['model'])
        job = runtime[3].coupon_job(c)
        geometry = runtime[1].geometry_digest(c['geometry'])
        require(c['model']['step'] == 'XC_' + geometry[:16] + '.step'
                and not any(v['geometry_sha256'] == geometry for v in data), '几何与文件名不符或重复')
        history.extend(historical(c, job['part'], ledger_rows, indexed, attempts))
        prt = archive / 'nxread' / job['part']
        model = archive / 'coupons' / c['model']['step']
        proof = prt.with_suffix('.json')
        binding = dict(part=job['part'], step_sha256=sha(model), part_sha256=sha(prt), readback_sha256=sha(proof))
        serial.validate_model(archive, c, binding, sha)
        detail, selected, reference = prepare_case(source, runtime, catalog, c, job, small(proof))
        data.append(dict(rank=rank, case=key, table=c['table'], csv_sha256=c['table_sha256'], block=c['line'],
                         lines=','.join(str(v['line']) for v in detail), kind=c['geometry']['kind'],
                         types=','.join(v['process_type'] for v in detail), geometry_sha256=geometry,
                         **binding, job_sha256=fingerprint(job), datum=reference,
                         target='unbound', execution='not_observed', quality='pending'))
        for path in (model, prt, proof):
            copies[path.relative_to(archive)] = (path, sha(path))
        models.append(c)
        jobs.append(job)
        tools.extend(detail)
        resources.extend(selected)
    require(len(set(migration.key(r) for r in tools)) == len(tools), '跨任务重复原行')
    output.mkdir(parents=True)
    for rel, (path, digest) in copies.items():
        target = output / rel
        target.parent.mkdir(exist_ok=True)
        with path.open('rb') as src, target.open('xb') as dst:
            shutil.copyfileobj(src, dst, 262144)
        require(sha(target) == digest, '复制输入时内容发生变化')
    for path, values in ((output / 'jobs.json', jobs), (output / 'coupons/cases.json', models)):
        path.write_text(json.dumps(values, ensure_ascii=False, indent=2, allow_nan=False), 'utf-8')
    write(output / 'cases.csv', data)
    write(output / 'rows.csv', tools)
    write(output / 'resources.csv', resources)
    write(output / 'history.csv', history)
    write(output / 'source.csv', [dict(reference_payload=sha(source / 'payload.sha256'),
          history_index=sha(archive / 'attempts.csv'), ledger=sha(ledger), evidence_index=sha(index),
          archive_models=sha(archive / 'coupons/cases.json'))])
    seal(output)
    return dict(cases=cases, original_rows=len(tools), sha256=sha(output / 'files.csv'))

def target_paths(kit, controller):
    root = controller.parent
    require(re.fullmatch('[a-zA-Z0-9_-]+', kit) and controller.name == 'nx_serial.py'
            and controller.is_file(), '主控或目标版本无效')
    source, installed = root / (kit + 'src'), root / 'kits' / kit
    frozen = small(root / (kit + '-snapshot.json'))
    install = small(installed / 'installation.json')
    manifest = sha(source / 'payload.sha256')
    script = sha(source / 'tests/NxCouponCam.py')
    require(install.get('Isolated') is True and install['Manifest'].lower() == manifest
            == frozen['payload'] == sha(installed / 'payload.sha256')
            and script == sha(root / 'integration/tests/NxCouponCam.py')
            and script == frozen['changes'].get('tests/NxCouponCam.py', script), '隔离安装或 journal 不符')
    return source, installed, manifest, script


def installed_files(source, installed, resources):
    manifest = migration.inventory(source)
    for ref in resources:
        require(manifest[ref['relative']] == ref['sha256'] == sha(installed / ref['relative']),
                '已安装工艺资源不符')
    for name, digest in manifest.items():
        if name.endswith('.py') and name.startswith(('src/', 'runtime/xc/')):
            dest = installed / 'dist/v0523' / Path(name).name if name.startswith('src/') else installed / name
            require(sha(source / name) == digest == sha(dest), '已安装代码不符 ' + name)


def select(index, seen, case):
    for rec in index:
        if (not case or case == rec['case']) and not seen.get(rec['case']):
            return rec
    raise ValueError('指定任务已开工、不在队列或全部已用尽')


def check_input(bundle, expected, source, selected):
    sealed = verify(bundle, expected)
    cards = retest.unique(rows(bundle / 'cases.csv'), 'case')
    jobs = retest.unique(small(bundle / 'jobs.json'), 'key')
    models = retest.unique(small(bundle / 'coupons/cases.json'), 'id')
    require(cards.keys() == jobs.keys() == models.keys(), '试件键不一致')
    runtime, catalog, originals = load(source, selected)
    resources = []
    for key in selected:
        card, job, model = cards[key], jobs[key], models[key]
        require(model == dict(originals[key], model=model['model']) and card['job_sha256'] == fingerprint(job)
                and card['geometry_sha256'] == runtime[1].geometry_digest(model['geometry'])
                and job['part'] == card['part'] and card['target'] == 'unbound', '工艺、几何或作业发生变化')
        def pin(path):
            require(path in sealed, '输入不在移交清单')
            return sha(path)
        serial.validate_model(bundle, model, card, pin)
        detail, refs, basis = prepare_case(source, runtime, catalog, model, job,
                                          small((bundle / 'nxread' / card['part']).with_suffix('.json')))
        frozen = [r for r in rows(bundle / 'rows.csv') if r['case'] == key]
        check = [{k: '' if v is None else str(v) for k, v in row.items()} for row in detail]
        require(check == frozen and refs == [r for r in rows(bundle / 'resources.csv') if r['case'] == key]
                and basis == card['datum'], '目标原行、外形、刀具或原生模板与移交包不符')
        resources.extend(refs)
    return resources


def release(bundle, expected, kit, controller, case=None, *, review=False):
    controller, bundle = controller.resolve(), bundle.resolve()
    verify(bundle, expected)
    cards = list(rows(bundle / 'cases.csv'))
    keys = [t['case'] for t in cards]
    source, installed, manifest, script = target_paths(kit, controller)
    seen = existing(keys, bundle, controller)
    if review:
        picked = keys
    else:
        prior, = rows(bundle / 'source.csv')
        require(manifest != prior['reference_payload'], '参考版本仅供离线核对，须使用冻结的新目标版本')
        item = select(cards, seen, case)
        picked = [item['case']]
    refs = check_input(bundle, expected, source, picked)
    installed_files(source, installed, refs)
    require((source, installed, manifest, script) == target_paths(kit, controller), '取号期间版本变化')
    if review:
        return dict(kit=kit, checked=picked, blocked=[k for k in keys if seen.get(k)], manifest=manifest)
    verify(bundle, expected)
    require(not existing(picked, bundle, controller).get(item['case']), '取号期间同键已开工')
    return dict(case=item['case'], kit=kit, manifest=manifest, journal_sha256=script,
                controller=str(controller), controller_sha256=sha(controller),
                arguments=[kit, str(bundle / 'nxread'), str(bundle / 'jobs.json'), item['case']],
                input_sha256=expected, part_sha256=item['part_sha256'], job_sha256=item['job_sha256'],
                lines=item['lines'], datum=item['datum'], production_release=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    make = sub.add_parser('build')
    for name in ('source', 'archive', 'ledger', 'index', 'controller', 'output'):
        make.add_argument('--' + name, type=Path, required=True)
    make.add_argument('--cases', nargs='+', required=True)
    audit = sub.add_parser('audit')
    audit.add_argument('queue', type=Path)
    audit.add_argument('--output', required=True, type=Path)
    audit.add_argument('--kit')
    route = sub.add_parser('recheck')
    route.add_argument('--source', required=True, type=Path)
    route.add_argument('--attempt', required=True, type=Path)
    for action in ('review', 'next'):
        pick = sub.add_parser(action)
        pick.add_argument('bundle', type=Path)
        pick.add_argument('--expected', required=True)
        pick.add_argument('--kit', required=True)
        pick.add_argument('--controller', required=True, type=Path)
        if action == 'next':
            pick.add_argument('--case')
    args = vars(parser.parse_args(argv))
    action = args.pop('action')
    try:
        if action == 'recheck':
            import template_trial_audit
            result = template_trial_audit.recheck(**args)
        elif action == 'audit':
            import template_trial_audit
            result = template_trial_audit.audit(**args)
            seal(args['output'])
        elif action == 'build':
            result = build(**args)
        else:
            result = release(**args, review=action == 'review')
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))


if __name__ == '__main__':
    main()
