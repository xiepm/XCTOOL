"""Offline serial handoff. Do not import a journal, spawn NX or write to a run directory."""
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import csv
import hashlib
import json
import re
import sys


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for part in iter(lambda: stream.read(262144), b''):
            h.update(part)
    return h.hexdigest()


def small(path):
    require(path.suffix == '.json' and 'ipw' not in path.name.lower() and path.stat().st_size <= 4 * 1024**2,
            '只读小型回执 ' + str(path))
    return json.loads(path.read_bytes())


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        yield from csv.DictReader(stream)


def write(path, records):
    records = iter(records)
    first = next(records)
    with path.open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, list(first))
        writer.writeheader()
        writer.writerow(first)
        writer.writerows(records)


def load_source(root):
    """Use the frozen checkout, even when invoked from a different queue checkout."""
    root = root.resolve()
    sys.path[:0] = [str(root / p) for p in ('scripts', 'tests', 'src', 'runtime/xc', 'runtime/p08')]
    import template_evidence as te
    import FeatureCoupons as fc
    import CouponMatch as match
    import CouponSuites as suites
    import WorkbenchCsvBores as bores
    import WorkbenchCsvFrame as frame
    import WorkbenchCsvPocket as pocket
    import WorkbenchCsvTools as tools
    import WorkbenchXctool as xc
    import xc_template_match as tm
    for module in (te, fc, match, suites, bores, frame, pocket, tools, xc, tm, fc.cfg, fc.wm, te.wc):
        require(root in Path(module.__file__).resolve().parents, '源版本混用，请从新的 Python 进程读取冻结源码')
    return te, fc, match, suites, bores, frame, pocket, tools, xc, tm


def bore_mill(case, library, stages, tool_ids, bores):
    """Only plain cylinder milling. Never hand PTP, mixed or specialty cycles to the normal runner."""
    h, line = case['table_sha256'], case['line']
    g = case['geometry']
    if not (case['role'] == 'hole' and h in bores.PAIRS and line in bores.PAIRS[h][2]
            and h not in bores.MIXED and h not in bores.pilot.TABLES
            and h not in (bores.OVERRIDE, bores.cycles.TABLE, bores.cycles.DEMO)
            and bores.selected(library, h) and g['family'] == 15 and len(g['segments']) == 1
            and not g.get('notes') and not g.get('entry') and not g.get('included')):
        return False
    start, expected = bores.PAIRS[h][2][line]
    return (bool(stages) and len(stages) == len(expected) == len(tool_ids) and
            all(s['csv_sha256'] == h and s['line'] == start + i and s['row_sha256'] == expected[i]
                and s['process_type'] == '13' and s['nx_builder'] == 'CylinderMillingBuilder'
                and s['unique_tool'] and s['nx_subtype'] and bores.uid(s) == tool_ids[i]
                for i, s in enumerate(stages)))


def classify(case, job, library, stages, ids, bores, frame, pocket, *, rear):
    h, line = case['table_sha256'], case['line']
    if rear:
        # WorkbenchCurrent.generate requires a separate prebore or the verified
        # net_blind_chains exception in an isolated batch, never nx_serial.
        return 'hold', 'rear_prebore_or_isolated_chain'
    if job.get('isolated') or any(s['nx_builder'] == 'PointToPointBuilder' for s in stages):
        return 'hold', 'isolated_ptp'
    if case['role'] == 'hole':
        if 'blank' in job or not bore_mill(case, library, stages, ids, bores):
            return 'hold', 'isolated_or_unverified_hole'
        # WorkbenchCsvBores.check_plate and NxCouponCam.configure_blank require net stock.
        return 'bore-mill', ''
    if case['role'] != 'frame':
        return 'hold', 'unsupported_role'
    if 'blank' in job:
        g = case['geometry']
        if not (job['blank'] == dict(top=0., side=0.) and (g['family'], g['subtype']) == (12, 0)
                and h in pocket.TABLES and library['sha256'] == pocket.TABLES[h]
                and tuple(s['process_type'] for s in stages) == pocket.block_map(h).get(line)
                and pocket.wide_steps(h, line, stages, dict(width_mm=g['width'], depth_mm=g['depth'],
                                                            inner_radius_mm=g['radius']))
                and all(pocket.uid(s) == uid for s, uid in zip(stages, ids))):
            return 'hold', 'pocket_binding'
    elif not (h in frame.V9 | frame.FRAME6 and (h in frame.V9 or library['sha256'] == frame.FBSJ6)
              and all(s['process_type'] in ('301', '503') for s in stages)):
        return 'hold', 'frame_binding'
    return 'frame', ''


def source_rows(case, job, refs, catalog, item, tools):
    """Keep qualified catalog records separate from executed tool IDs."""
    h = case['table_sha256']
    library = tools.Library(refs['tool_library'])
    stages, evidence = [], []
    for op, row in zip(case['operations'], item['rows'], strict=True):
        key = (h, op['line'], op['sha256'])
        original = catalog[key]
        fields, native = original['fields'], original['native']
        require((row['line'], row['row_sha256'], row['tool'], row['name']) ==
                (op['line'], op['sha256'], op['tool'], op['operation']) and
                original['target'] == (row['template'], row['subtype']) ==
                (fields['template'], fields['subtype']) and row['process_type'] == fields['process_type'],
                '原行或原生模板变化 ' + job['key'])
        known = row.get('tool_status') == 'named'
        tool = library.read(row['tool']) if known else {}
        dims = tool.get('dimensions_mm', {})
        bound = known and tool.get('selected_id') == row.get('tool_id') and bool(row.get('tool_id'))
        verified = row.get('nx_subtype_verified') is True and row.get('native_template_sha256') == native.get('sha256')
        stage = dict(row, csv_sha256=h, unique_tool=bound, nx_subtype=verified,
                     nx_builder=native.get('builder', ''), native_sha256=native.get('sha256', ''))
        stages.append(stage)
        evidence.append(dict(case=case['id'], csv_sha256=h, block=case['line'], line=op['line'],
                             row_sha256=op['sha256'], operation=op['operation'], requested_tool=op['tool'],
                             tool_status=row.get('tool_status', 'unknown'), catalog_tool_id=row.get('tool_id', ''),
                             tool_bound=int(bound), diameter_mm=dims.get('D'), flute_mm=dims.get('FL'),
                             corner_mm=dims.get('R'), tool_review='|'.join(map(str, tool.get('reasons', []))),
                             builder=stage['nx_builder'], native_sha256=stage['native_sha256'],
                             native_verified=int(verified), process_type=row['process_type']))
    return stages, evidence


def finish_candidates(wave, pin, models, originals, suites):
    """Separate, opt-in list. Never change the previous decision or mint a new coupon."""
    history = wave / 'history.csv'
    pin(history)
    reports = defaultdict(set)
    for r in rows(history):
        reports[r['csv_sha256'], r['line'], r['row_sha256']].add(r['reported'])
    states = defaultdict(list)
    for r in rows(wave / 'rows.csv'):
        states[r['case']].append(r)
    for b in rows(wave / 'blocks.csv'):
        geometry = b['geometry_sha256']
        if b['decision'] != 'review' or b['role'] != 'hole' or geometry not in models:
            continue
        chain = states[b['case']]
        if not chain or not all(r['row_state'] == 'finish_review' and
                reports[r['csv_sha256'], r['line'], r['row_sha256']] == {'待精加工'} for r in chain):
            continue
        original = originals[b['case']]
        keys = [(original['table_sha256'], str(op['line']), op['sha256']) for op in original['operations']]
        require(keys == [(r['csv_sha256'], r['line'], r['row_sha256']) for r in chain]
                and b['csv_sha256'] == original['table_sha256'], '待精加工组原行不符')
        model, binding = models[geometry]
        case = dict(original, model=model)
        job = suites.coupon_job(case)
        paired = dict(b, **{k: binding[k] for k in ('step_sha256', 'part', 'part_sha256', 'readback_sha256')})
        yield case, paired, job, 'finish_review'


def wave_inputs(wave, pin, originals, suites, finish):
    dispatch = wave / 'dispatch'
    seal = dispatch / 'files.csv'
    require(sha(seal) == (dispatch / 'files.sha256').read_text('ascii').strip(), '调度文件已变更')
    for name in (seal, dispatch / 'files.sha256', wave / 'rows.csv', wave / 'blocks.sha256'):
        pin(name)
    for entry in rows(seal):
        scope, _, name = entry['file'].partition('/')
        if scope == 'code':
            continue  # The old replay is provenance only. Rebind against the supplied frozen version below.
        parent = {'wave': wave, 'dispatch': dispatch}[scope]
        path = (parent / name).resolve()
        require(parent in path.parents and pin(path) == entry['sha256'], '调度资产变化 ' + name)
    require(sha(wave / 'blocks.csv') == (wave / 'blocks.sha256').read_text('ascii').strip(), '试件块清单变化')
    pending = {r['case'] for r in rows(wave / 'rows.csv') if r['row_state'] != 'candidate' or r['index_hints']}
    chosen = {r['case']: r for r in rows(wave / 'blocks.csv') if r['decision'] == 'selected'}
    cases = {c['id']: c for c in small(wave / 'coupons/cases.json')}
    models = {}
    for binding in rows(dispatch / 'inputs.csv'):
        ident = binding['case']
        block = chosen[ident]
        require(ident not in pending and all(block[k] == binding[k] for k in
                ('csv_sha256', 'block', 'chain_sha256', 'geometry_sha256', 'part_sha256', 'readback_sha256')),
                '含待核历史或试件绑定变化 ' + ident)
        filename = binding['jobs']
        require(filename in ('jobs.json', 'drill_jobs.json'), '任务文件不符')
        job, = small(dispatch / filename)[int(binding['start'])::int(binding['stride'])]
        require(job['key'] == ident and fingerprint(job) == binding['job_sha256'], '任务选择变化')
        models[binding['geometry_sha256']] = (cases[ident]['model'], binding)
        yield cases[ident], binding, job, 'selected'
    if finish:
        yield from finish_candidates(wave, pin, models, originals, suites)


def validate_model(wave, case, binding, pin):
    model = case['model']
    step = wave / 'coupons' / model['step']
    part = wave / 'nxread' / binding['part']
    raw = part.with_suffix('.json')
    require(step.resolve().parent == wave / 'coupons' and part.resolve().parent == wave / 'nxread'
            and part.name == step.with_suffix('.prt').name and not part.with_suffix('.error').exists(),
            '试件路径或导入记录不符')
    data = small(raw)
    analysis = data['analysis']
    volume = model['volume_mm3']
    require(pin(step) == data['step_sha256'] == binding['step_sha256'] == model['sha256']
            and pin(part) == data['part_sha256'] == binding['part_sha256']
            and pin(raw) == binding['readback_sha256'] and analysis['units'] == 'mm'
            and len(analysis['faces']) == model['faces'] > 0 and volume > 0
            and abs(analysis['native_volume_mm3'] - volume) <= max(.005, volume * .00005),
            '试件内容、读回或单位不符')
    return analysis


def historical_selection(job, part_sha, receipt):
    """Reproduce an explicit exterior selection, with no cross-library substitutions."""
    old = receipt['test']
    selection = dict(old['selection'])
    require(len(selection) == len(old['selection']) and receipt['part_sha256'] == part_sha
            and receipt['stage'] == 'verify' and old['key'] == job['key'] and old['part'] == job['part']
            and old['target'] == job['target'], '历史精加工回执绑定不符')
    candidate = dict(job, selection=list(job['selection']))
    if 'shape' in selection and 'shape' not in dict(candidate['selection']):
        candidate['selection'].append(('shape', selection['shape']))
    same = fingerprint(dict(candidate, blank=dict(top=0., side=0.))) == fingerprint(old)
    return candidate, same


def freeze(source, controller, kit, wave, output, history, finish_from=None, finish_receipts=None):
    """Freeze independently validated input references. No previous job is run or edited."""
    source, controller, output = source.resolve(), controller.resolve(), output.resolve()
    require(re.fullmatch(r'[A-Za-z0-9_-]+', kit), '安装标签非法')
    root = controller.parent
    install = root / 'kits' / kit
    te, fc, match, suites, bores, frame, pocket, tools, xc, tm = load_source(source)
    import WorkbenchStrategy as strategy
    if finish_from:
        require(finish_receipts and finish_from.resolve() in {w.resolve() for w in wave},
                '复核来源不在本批次内或未提供上一版小回执')
    pinned = {}

    def pin(path):
        path = path.resolve()
        digest = sha(path)
        require(pinned.setdefault(str(path), digest) == digest, '冻结期间文件发生变更')
        return digest

    runner = root / 'integration/tests/NxCouponCam.py'
    manifest = pin(source / 'payload.sha256')
    config = install / 'installation.json'
    pin(config)
    require(small(config)['Isolated'] is True and small(config)['Manifest'].lower() ==
            pin(install / 'payload.sha256') == manifest, '冻结基准或隔离安装不一致')
    script = pin(runner)
    require(script == pin(source / 'tests/NxCouponCam.py'), '主控 journal 与冻结版本不一致')
    pin(controller)
    pin(Path(__file__))
    for name in ('scripts/template_evidence.py', 'scripts/parameter_catalog.py', 'tests/CouponMatch.py',
                 'tests/FeatureCoupons.py', 'tests/CouponSuites.py', 'src/WorkbenchCsvTools.py',
                 'src/WorkbenchMatch.py', 'src/WorkbenchCsv.py', 'src/WorkbenchXctool.py',
                 'src/WorkbenchCsvBores.py', 'src/WorkbenchCsvFrame.py', 'src/WorkbenchCsvPocket.py',
                 'src/WorkbenchP4Batch.py', 'src/WorkbenchStrategy.py', 'src/WorkbenchCurrent.py',
                 'src/WorkbenchPlanar.py', 'runtime/xc/xc_template_match.py',
                 'runtime/xc/xc_feature_recognition.py', 'runtime/xc/reports/xc534_native_templates.json'):
        pin(source / name)
    prior = set()
    pin(history)
    for rec in rows(history):
        prior.update((p, rec['试件']) for p in Path(rec['回执']).parts if re.fullmatch(r'[0-9a-f]{12}_[0-9]+', p))
    catalog = te.inventory()
    index = fc.wm.catalog(fc.cfg, {})[0]
    originals = {c['id']: c for c in fc.build_cases(set())}
    seen, tasks, evidence, bore_jobs = set(), [], [], []
    for folder in wave:
        folder = folder.resolve()
        finish = finish_from and finish_from.resolve() == folder
        for case, b, job, origin in wave_inputs(folder, pin, originals, suites, finish):
            ident = case['id']
            h = case['table_sha256']
            require(ident not in seen and re.fullmatch(r'[0-9a-f]{12}_[0-9]+', ident)
                    and dict(originals[ident], model=case['model']) == case
                    and fc.geometry_digest(case['geometry']) == b['geometry_sha256'],
                    '配置重复或跨版本原行不符 ' + ident)
            seen.add(ident)
            expected = suites.coupon_job(case)
            if 'blank' in job and 'blank' not in expected:
                expected['blank'] = dict(top=0., side=0.)
            require(fingerprint(job) == fingerprint(expected) and job['part'] == b['part']
                    and job['target'] == h, '原工艺选择不符 ' + ident)
            prior_digest, prior_matches = '', None
            if origin == 'finish_review':
                record = finish_receipts / ident / 'run.json'
                prior_digest = pin(record)
                job, prior_matches = historical_selection(job, b['part_sha256'], small(record))
            refs = {r: xc.item(fc.cfg, r, key) for r, key in job['selection']}
            for role, ref in refs.items():
                key = 'library_sha256' if role == 'tool_library' else role + '_sha256'
                require(pin(Path(ref['path'])) == ref['sha256'] and
                        (origin == 'finish_review' or ref['sha256'] == b[key]), '所选资源变化 ' + ident)
            require(refs[case['role']]['sha256'] == h, '角色或原表不符')
            analysis = validate_model(folder, case, b, pin)
            fr = index['frame', refs['frame']['sha256']][1]
            items = tm.evaluate(analysis, tm.geo.recognize_extended(analysis), refs, fr)[0]
            items = [q for q in items if q['role'] == case['role'] and q['source']['sha256'] == h]
            statuses = match.results_for(case, items, True)
            require(all(statuses.get((o['line'], o['sha256'])) == 'matched' for o in case['operations']),
                    '本版精确命中不完整 ' + ident)
            item, = [q for q in items if q.get('block_line') == case['line'] and q.get('status') == 'matched']
            tm.qualify([item], refs)
            stages, details = source_rows(case, job, refs, catalog, item, tools)
            identities = [r['catalog_tool_id'] for r in details]
            library = refs['tool_library']
            if not all(r['tool_bound'] and not r['tool_review'] and r['builder'] and r['native_verified']
                       and r['flute_mm'] and r['diameter_mm'] for r in details):
                lane, hold = 'hold', 'tool_or_native_review'
            else:
                lane, hold = classify(case, job, library, stages, identities, bores, frame, pocket,
                                      rear=strategy.rear(dict(xc_selection=refs)))
            previous = (ident, job['part']) in prior
            if origin == 'finish_review':
                require(previous, '缺少待精加工组的原始尝试索引')
                require(lane in ('bore-mill', 'hold'), '非孔铣复核任务')
                if not prior_matches:
                    lane, hold = 'hold', '|'.join(filter(None, ('prior_selection_differs', hold)))
                elif lane == 'bore-mill':
                    lane = 'finish-mill'
            elif previous:
                lane, hold = 'hold', '|'.join(filter(None, ('legacy_attempt', hold)))
            suite = folder / 'dispatch' / b['jobs'] if origin == 'selected' else ''
            if lane in ('bore-mill', 'finish-mill'):
                job = dict(job, blank=dict(top=0., side=0.))
                suite = output / 'bore_milling.json'
                bore_jobs.append(job)
            if lane == 'hold':
                suite = ''
            group = fingerprint([b['geometry_sha256'], identities, [r['process_type'] for r in details],
                                 job.get('blank')])
            name = folder.name if origin == 'selected' else folder.name + '_finish'
            task = dict(wave=name, case=ident, role=case['role'], kind=case['geometry']['kind'],
                        origin=origin, prior_attempt=int(previous),
                        prior_receipt_sha256=prior_digest, prior_selection_matches=prior_matches,
                        table=case['table'], csv_sha256=h, block=case['line'], lines=b['lines'], n=len(details),
                        geometry_sha256=b['geometry_sha256'], group_sha256=group, library=library['name'],
                        library_sha256=library['sha256'], lane=lane, hold=hold, folder=str(folder / 'nxread'),
                        part=job['part'], part_sha256=b['part_sha256'], readback_sha256=b['readback_sha256'],
                        suite=str(suite), job_sha256=fingerprint(job), kit=kit, manifest=manifest, script=script,
                        controller=str(controller), source=str(source))
            tasks.append(task)
            evidence.extend(dict(wave=name, origin=origin, group_sha256=group, **r) for r in details)
    require(tasks and len(evidence) == len({(r['csv_sha256'], r['line'], r['row_sha256']) for r in evidence}),
            '无任务或原行重复，不能累加')
    output.mkdir(parents=True, exist_ok=False)
    if bore_jobs:
        path = output / 'bore_milling.json'
        path.write_text(json.dumps(bore_jobs, ensure_ascii=False, allow_nan=False, indent=2), 'utf-8')
        pin(path)
    write(output / 'tasks.csv', tasks)
    write(output / 'rows.csv', evidence)
    pin(output / 'tasks.csv')
    pin(output / 'rows.csv')
    write(output / 'files.csv', (dict(file=k, sha256=v) for k, v in pinned.items()))
    (output / 'files.sha256').write_text(sha(output / 'files.csv'), 'ascii')
    return dict(cases=len(tasks), rows=len(evidence), lanes=dict(Counter(t['lane'] for t in tasks)))


def checked_tasks(bundle):
    manifest = bundle / 'files.csv'
    require(sha(manifest) == (bundle / 'files.sha256').read_text('ascii').strip(), '冻结清单变化')
    for r in rows(manifest):
        require(sha(Path(r['file'])) == r['sha256'], '冻结资产变化 ' + r['file'])
    tasks = list(rows(bundle / 'tasks.csv'))
    for t in tasks:
        require(not (Path(t['folder']) / t['part']).with_suffix('.error').exists(), '发现导入异常')
    return tasks


def started(tasks):
    """A timestamped case folder alone is sufficient to prevent automatic resubmission."""
    found = defaultdict(list)
    keys = {t['case'] for t in tasks}
    for root in {Path(t['controller']).parent / 'runs' for t in tasks}:
        require(root.is_dir(), '未找到主控 runs 目录')
        for folder in sorted(root.iterdir()):
            if not folder.is_dir():
                continue
            for key in keys:
                if folder.name == key or folder.name.endswith('_' + key) or (folder / 'output' / key).exists():
                    found[key].append(folder)
    for t in tasks:
        root = Path(t['folder']).parent
        for name in ('runs', 'isolated'):
            folder = root / name / t['case']
            if folder.exists() or folder.is_symlink():
                found[t['case']].append(folder)
    return found


def pick(tasks, existing, lane, wave=None, case=None):
    eligible = [t for t in tasks if t['lane'] == lane and lane in ('frame', 'bore-mill', 'finish-mill')
                and not t['hold'] and not existing.get(t['case']) and (not wave or t['wave'] == wave)
                and (not case or t['case'] == case)]
    if case:
        require(len(eligible) == 1, '指定配置已开工、未通过绑定或分流不符')
    # Exercise a new geometry and tool sequence before repeating it on another table.
    occupied = [t for t in tasks if existing.get(t['case'])]
    return min(eligible, key=lambda t: (any(r['geometry_sha256'] == t['geometry_sha256'] for r in occupied),
                                        any(r['group_sha256'] == t['group_sha256'] for r in occupied),
                                        -int(t['n']), t['wave'], t['case']), default=None)


def next_case(bundle, lane, wave=None, case=None):
    tasks = checked_tasks(bundle)
    selected = pick(tasks, started(tasks), lane, wave, case)
    return selected['case'] if selected else ''


def scan_counts(folder, stage, summary):
    counts = {}
    for offset, name in (('coarse', 'comparison.json'), ('fine', 'fine.json')):
        path = folder / stage / name
        if not path.is_file():
            continue
        raw = small(path)
        require(raw.get('mesh_sha256') and raw['mesh_sha256'] == summary['residual']['mesh_sha256'],
                '采样网格摘要不符')
        for k in ('offset_mm', 'stock', 'missing', 'boundary_or_nonmanifold_edges', 'quality_pass'):
            counts[stage + '_' + offset + '_' + k] = raw.get(k, '')
    return counts


def read_receipt(t, folder, catalog, te):
    """Only a single bound, complete record can contribute row evidence."""
    dest = folder / 'output' / t['case']
    receipt = dest / 'run.json'
    paths = (folder / 'input.json', folder / 'suite.json', receipt, folder / 'review.json')
    result = dict(attempt=str(folder), state='started_pending')
    if not all(p.is_file() for p in paths):
        result['reason'] = 'missing ' + ','.join(p.name for p in paths if not p.is_file())
        return result, {}
    data, suite, run, review = map(small, paths)
    job, = suite
    require(fingerprint(job) == t['job_sha256'] and job == run['test'] and data['script'] == t['script']
            and data['manifest'] == t['manifest'] and job['key'] == t['case']
            and data['part_sha256'] == t['part_sha256'] == run['part_sha256']
            and Path(data['part']).resolve() == (Path(t['folder']) / t['part']).resolve()
            and Path(review['receipt']).resolve() == receipt.resolve() and review['production_release'] is False,
            '回执的任务、版本或输入不符')
    result.update(receipt_sha256=sha(receipt), review_sha256=sha(folder / 'review.json'),
                  stage=run.get('stage'), complete=run.get('complete'), scope=run.get('scope'),
                  operations=','.join(run.get('operations') or []), saved_verified=False)
    if (review.get('rc') != 0 or run.get('complete') is not True or not review.get('saved_verified')
            or review.get('input_unchanged') is not True):
        result.update(state='failed_review', reason=(run.get('error') or 'incomplete or no verified save')[-500:])
        return result, {}
    saved = dest / 'P4_TEST.prt'
    require(run['stage'] == review['stage'] == 'verify' and sha(saved) == run['saved_sha256']
            and Path(run['saved_path']).resolve() == saved.resolve() and run['operations'] == review['operations']
            and run['scan'] == review['scan'] and run['operations'] == run['replay']['passed'],
            '保存副本、运行状态或回放不符')
    result.update(state='saved_review', saved_verified=True, saved_sha256=run['saved_sha256'])
    current, = (dest / 'reports/Current').glob('*/current.json')
    report = current.parent
    info = small(current)
    st = small(report / 'stages.json')
    requested, actual = dest / 'plan.json', report / 'plan.json'
    projection = 'identical'
    if sha(requested) != sha(actual):
        import WorkbenchPlanar as planar
        require(run['scope'] == info['mode'] == '平面' and
                fingerprint(planar.project(small(requested))) == fingerprint(small(actual)),
                'Current 与原计划不一致，无法复现平面投影')
        projection = 'WorkbenchPlanar.project'
    require(info['production_release'] is False and st['production_release'] is False
            and info['operations'] == st['operations'] == run['operations']
            and info['scan'] == run['scan'] and info['replay'] == run['replay']
            and sha(report / 'stages.json') == info['stages_sha256'], 'Current 与保存回执不一致')
    result.update(report=str(report), status=st.get('status'), final_verification=st.get('final_verification'),
                  parameter_review=info.get('parameter_summary', {}).get('review', ''),
                  unread=info.get('parameter_summary', {}).get('unread', ''),
                  requested_sha256=sha(requested), projection=projection,
                  plan_sha256=sha(actual), stages_sha256=info['stages_sha256'])
    for stage in ('original', 'cleanup'):
        if st.get(stage):
            result.update(scan_counts(report, stage, st[stage]))
    attempts = []
    _, outside, reason = te.audit(report, catalog, attempts=attempts, streaming_only=True)
    result.update(reason=reason, outside=','.join(str(rec[1]) for rec in outside))
    observed = {}
    for key, attempt in attempts:
        if attempt.get('level', 0) < 2:
            continue
        require(key not in observed, '同一原行存在重复执行，保留待核')
        item = dict(attempt)
        native = [r for r in st.get('tools', []) if r.get('source_id') == item.get('tool')]
        if len(native) == 1:
            values = native[0].get('parameters') or {}
            item.update(nx_diameter=values.get('TlDiameterBuilder'), nx_flute=values.get('TlFluteLnBuilder'))
        observed[key] = item
    return result, observed


def entry(t, raw, attempt, state):
    level = attempt.get('level', 0)
    tool = attempt.get('tool', '')
    reason = attempt.get('reason') or attempt.get('failure') or ''
    if tool and tool != raw['catalog_tool_id']:
        reason = 'actual_tool_differs'
    assisted = bool(attempt.get('assisted'))
    eligible = level >= 3 and tool == raw['catalog_tool_id'] and not reason
    if not eligible:
        gap = reason or t['hold'] or state
    elif assisted:
        gap = 'assisted_scan_review' if level >= 5 else 'assisted_without_scan'
    elif level < 4:
        gap = 'replay_missing'
    elif level < 5:
        gap = 'scan_missing'
    else:
        gap = 'quality_and_reopen_review'
    return dict(raw, state=state, gap=gap, operation_id=attempt.get('name', ''), actual_tool_id=tool,
                nx_diameter=attempt.get('nx_diameter', ''), nx_flute=attempt.get('nx_flute', ''),
                original_path=int(eligible), replay=int(eligible and level >= 4),
                assisted_scan=int(eligible and level >= 5 and assisted),
                unassisted_scan=int(eligible and level >= 5 and not assisted),
                derived=attempt.get('derived', ''), cls_sha256=attempt.get('cls', ''),
                mesh_sha256=attempt.get('mesh', ''), quality='pending')


def totals(records):
    return dict(cases=len({r['case'] for r in records}), rows=len(records),
                bound=sum(int(r['tool_bound']) for r in records),
                original_path=sum(r['original_path'] for r in records), replay=sum(r['replay'] for r in records),
                assisted_scan=sum(r['assisted_scan'] for r in records),
                unassisted_scan=sum(r['unassisted_scan'] for r in records),
                derived_parent=sum(bool(r['derived']) for r in records),
                missing_original=sum(not r['original_path'] for r in records),
                quality_pending=sum(r['quality'] == 'pending' for r in records))


def status(bundle, output):
    tasks = checked_tasks(bundle)
    te = load_source(Path(tasks[0]['source']))[0]
    catalog = te.inventory()
    history = started(tasks)
    data = defaultdict(list)
    for raw in rows(bundle / 'rows.csv'):
        data[raw['case']].append(raw)
    results, details, by_group, by_wave = [], [], defaultdict(list), defaultdict(list)
    for t in tasks:
        key = t['case']
        folders = history[key]
        result, execution = dict(state='held' if t['hold'] else 'not_run'), {}
        if len(folders) > 1:
            result = dict(state='multiple_review', attempt='|'.join(map(str, folders)))
        elif folders:
            try:
                result, execution = read_receipt(t, folders[0], catalog, te)
            except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
                result = dict(state='receipt_review', attempt=str(folders[0]), reason=str(exc)[:500])
        records = []
        for raw in data[key]:
            identity = (raw['csv_sha256'], int(raw['line']), raw['row_sha256'])
            records.append(entry(t, raw, execution.get(identity, {}), result['state']))
        summary = dict(t, **result, **totals(records))
        results.append(summary)
        details.extend(records)
        by_group[t['group_sha256']].extend(records)
        by_wave[t['wave']].extend(records)
    output.mkdir(parents=True, exist_ok=False)
    fields = list(dict.fromkeys(k for result in results for k in result))
    write(output / 'cases.csv', ({k: result.get(k, '') for k in fields} for result in results))
    write(output / 'rows.csv', details)
    write(output / 'groups.csv', (dict(group_sha256=k, wave=v[0]['wave'],
            members=','.join(dict.fromkeys(r['case'] for r in v)),
            gaps=','.join(sorted({r['gap'] for r in v})), **totals(v)) for k, v in by_group.items()))
    write(output / 'waves.csv', (dict(wave=k, **totals(v)) for k, v in by_wave.items()))
    write(output / 'gaps.csv', (dict(wave=w, gap=g, rows=n) for (w, g), n in
                                Counter((r['wave'], r['gap']) for r in details).items()))
    return totals(details)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    build = sub.add_parser('freeze')
    for key in ('source', 'controller', 'output'):
        build.add_argument('--' + key, type=Path, required=True)
    build.add_argument('--wave', type=Path, required=True, action='append')
    build.add_argument('--history', type=Path, required=True)
    build.add_argument('--finish-from', type=Path, help='explicit opt-in review of historical finishing gaps only')
    build.add_argument('--finish-receipts', type=Path, help='previous isolated case directories with run.json')
    build.add_argument('--kit', required=True)
    check = sub.add_parser('status')
    check.add_argument('bundle', type=Path)
    check.add_argument('--output', type=Path, required=True)
    choose = sub.add_parser('next')
    choose.add_argument('bundle', type=Path)
    choose.add_argument('--lane', choices=('frame', 'bore-mill', 'finish-mill'), required=True)
    choose.add_argument('--wave')
    choose.add_argument('--case')
    options = vars(p.parse_args(argv))
    command = options.pop('action')
    print({'freeze': freeze, 'status': status, 'next': next_case}[command](**options))


if __name__ == '__main__':
    main()

