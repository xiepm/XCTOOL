"""Offline exterior ledger for the private coupon archive. Never start, reserve or credit a new trial."""
import argparse
import hashlib
from collections import Counter, defaultdict
import importlib.util
import json
import math
from pathlib import Path
import shutil
import tempfile

import template_portable as portable
import template_serial as serial
from template_migration import key
from template_retest import unique
from template_serial import fingerprint, require, rows, sha, small, write

LANE = Path(__file__).resolve().parents[1]
MASTER = LANE.parent
import os
ARCHIVE = Path(os.environ.get('XC_TEMPLATE_ARCHIVE', str(MASTER / 'archive068'))).resolve()
BOARD = LANE / 'staging07_R8/board'
FROZEN = LANE / 'staging07_R9/queue'
R9 = 'da9c19ac56e6c07e271bec4f664d89000b6bdc472363cfde3e25924aeab8d2ee'
FIELDS = ('spindle_rpm', 'cut_feed', 'depth_per_cut', 'stepover', 'side_stock', 'floor_stock')
INHERIT = dict(zip(FIELDS, (-1, -1, -2, -1, -200, -200), strict=True))
ENTRY = ('src/WorkbenchMatch.py', 'src/WorkbenchCsvFrame.py', 'src/WorkbenchCsvExterior.py',
         'src/WorkbenchCsvChamfer.py', 'src/WorkbenchCsvSlope.py', 'src/WorkbenchCsvNotch.py',
         'src/WorkbenchCsvIpw.py', 'src/WorkbenchCsvWalls.py', 'src/WorkbenchRegionPlan.py',
         'src/WorkbenchOriginal.py', 'src/WorkbenchPreflight.py', 'src/WorkbenchP4Batch.py',
         'src/WorkbenchQuick.py', 'runtime/xc/xc_template_match.py', 'runtime/xc/xc_feature_coverage.py',
         'runtime/xc/xc_nx_classification.py', 'tests/NxCouponCam.py', 'scripts/verify_trial_parameters.py')


class Scratch:
    """Use the real config reader and constrain Quick's new resource snapshots to the lane."""
    def __init__(self, api, directory):
        self.api, self.ROOT = api, directory
        spec = importlib.util.spec_from_file_location('exterior_config', api.__file__)
        self.local = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.local)
        self.local.ROOT = directory

    def __getattr__(self, name):
        return getattr(self.api, name)

    def resolve(self, **options):
        # Keep the original frozen root for all default reads. Only generated snapshots
        # have an explicit reference root. Both readers enforce their own path checks.
        if 'reference_root' in options:
            return self.local.resolve(**options)
        return self.api.resolve(**options)


def sources():
    portable.verify(FROZEN, R9)
    pin, = rows(FROZEN / 'source.csv')
    require(sha(BOARD / 'files.csv') == pin['r8'] and
            sha(ARCHIVE / 'coverage.csv') == pin['coverage'] and
            sha(ARCHIVE / 'attempts.csv') == pin['attempts'], '历史索引变化')
    board = unique(rows(BOARD / 'files.csv'), 'path')
    for name in ('rows.csv', 'trials.csv'):
        require(sha(BOARD / name) == board[name]['sha256'], '看板变化 ' + name)
    tables = unique((t for t in rows(FROZEN / 'tables.csv') if t['role'] == '外形'), 'csv_sha256')
    index = defaultdict(list)
    for line, r in enumerate(rows(BOARD / 'rows.csv'), 2):
        if r['role'] == '外形':
            index[r['csv_sha256']].append(dict(r, index_line=line))
    old = {}
    for line, r in enumerate(rows(ARCHIVE / 'coverage.csv'), 2):
        if r['模板 SHA256'] not in tables:
            continue
        k = r['模板 SHA256'], int(r['工序行']), r['行 SHA256']
        require(k not in old, '旧索引原行重复')
        old[k] = (line, Path(r['报告路径']).parent)
    require(set(index) == set(tables) and set(old) == {key(r) for batch in index.values() for r in batch}
            and all(len(index[h]) == int(t['source_rows']) for h, t in tables.items()), '外形分母或原行错位')
    return tables, index, old


def bindings(runtime, cfg, job):
    import WorkbenchQuick as quick
    import WorkbenchStrategy as strategy
    fc, xc = runtime[1], runtime[8]
    state = dict(events=[])
    require(len(job['selection']) == 4 and set(dict(job['selection'])) == {'frame', 'hole', 'shape', 'tool_library'}
            and not job.get('isolated') and 'bore_feed' not in job, '历史选表不完整或试算方式不支持')
    for role, value in job['selection']:
        xc.confirm(cfg, state, role, value)
    picked = quick.proposal(cfg, state, job.get('setup', {}))['xc_selection']
    refs = {k: dict(path=v['path'], sha256=v['sha256']) for k, v in picked.items()}
    require(refs['shape']['sha256'] == job['target'], '选择的外形表与试件目标不同')
    # Diagnostic applicability only. Never describe inferred labels as physical observations.
    hints = dict(material=strategy.expected_material(picked['shape']),
                 fixture=''.join(sorted(fc.wm.fixtures(picked['shape']['name']))))
    conflicts = [role for role, v in picked.items() if role != 'tool_library' and strategy.conflict(v, hints)]
    if not conflicts:
        again = quick.proposal(cfg, state, hints)['xc_selection']
        require(again == picked, '模拟条件改变所选原表')
    return refs, hints, conflicts


def rematch(runtime, refs, old):
    """Rebuild with the real recorded FBM inventory, not with a guessed or empty top-face owner."""
    import xc_feature_coverage as coverage
    import xc_nx_classification as classify
    import xc_hole_strategy as hs
    fc, tm = runtime[1], runtime[9]
    analysis, native = old['analysis'], old['nx_feature_recognition']
    require(native['status'] == 'ok' and native['face_inventory'], '无原实体面识别清单')
    graph = tm.geo.recognize_extended(analysis)
    table = fc.wm.source_table('frame', refs['frame'])
    items, matches, holes = tm.evaluate(analysis, graph, refs, table)
    inventory = tm.qualify(items, refs)
    ht = hs.load_hole_table(refs['hole']['path'], expected_sha256=refs['hole']['sha256'],
                            interpretation_units='mm')
    layer = coverage.build(analysis, items, native, table, ht, tm)
    classify.refine(analysis, items, native, layer, tm)
    require(not layer['geometry_review']['unresolved_ids'], '加工面尚有未决归属')
    plan = dict(analysis=analysis, nx_feature_recognition=native, feature_coverage=layer,
                automatic_features=graph, template_matches=items, template_inventory=inventory,
                automatic_strategy_matches=matches, original_hole_matches=holes,
                config=dict(old['config'], automatic_sources=refs),
                workbench_binding=dict(old['workbench_binding'], resources=refs))
    plan['process_lookup'] = fc.wm.search(fc.cfg, plan, refs, context=old['process_lookup']['context'])
    return plan


def check_selection(hit, expected, h):
    require(hit['kind'] == 'exterior' and hit['feature_id'] == 'EXTERIOR' and hit['state'] == 'csv'
            and hit['level'] == 'P1' and hit['source']['sha256'] == h and hit['face_tags']
            and hit['base_lines'] == [int(r['line']) for r in expected], '需完整、独立的外形原表选择')
    require([key(a) for a in hit['stages']] == [key(r) for r in expected]
            and len({key(a) for a in hit['stages']}) == len(expected)
            and all(a['unique_tool'] is True and a['nx_subtype'] is True and 'derived_from' not in a
                    and 'equivalent' not in a and a['csv_sha256'] == h for a in hit['stages']),
            '外形原行缺失、错序、重复、等效或派生')


def check_blank(run, old, measured):
    cfg = old['config']
    setup = cfg['setup_binding']
    raw = measured['analysis']
    a = old['analysis']
    blank = run['test']['blank']
    offsets = {sign + axis: blank['side'] for sign in ('Positive', 'Negative') for axis in ('X', 'Y')}
    offsets.update(PositiveZ=blank['top'], NegativeZ=0.)
    require(a['units'] == raw['units'] == 'mm' and a['bounds'] == raw['bounds'] == setup['body']['bounds']
            and a['size'] == raw['size'] and len(a['faces']) == len(raw['faces'])
            and run['origin'] == setup['mcs_origin'] == cfg['mcs_origin'] == [0., 0., 0.]
            and cfg['stock_top'] == blank['top'] and cfg['stock_bottom'] == 0 and cfg['stock_side'] == blank['side']
            and run['blank'] == setup['blank'] and run['blank']['offsets'] == offsets,
            '原实体、原点、毛坯或尺寸读回不符')


def trace_event(event, stage, tools, cutter, report, guard):
    src = event['source']
    ident = cutter['selected_id']
    require(event['feature'] == 'EXTERIOR' and event['retained'] is True and not event.get('rolled_back')
            and not event.get('error') and not any(field in data for data in (src, event)
                for field in ('derived_from', 'equivalent')) and event['tool'] == ident
            and all(src[f] == stage[f] for f in ('csv_sha256', 'row_sha256', 'line', 'native_sha256',
                'nx_builder', 'subtype', 'process_type', 'tool', 'parameter_source')), '旧工序来源或刀具不同')
    tool, = [t for t in tools if t['source_id'] == ident]
    fields = tool['parameters']
    require(fields['TlDiameterBuilder'] == cutter['dimensions_mm']['D']
            and fields['TlFluteLnBuilder'] == cutter['dimensions_mm']['FL']
            and fields['TlCor1RadBuilder'] == cutter['dimensions_mm']['R']
            and fields['TlHeightBuilder'] == cutter['dimensions_mm']['L']
            and (tool.get('source_name') == stage['tool'] or
                 (not tool.get('source_name') and stage['process_type'] == '603'))
            and ('builder' not in event or event['builder'] == stage['nx_builder']), '旧实际刀具或构建器不符')
    for f in ('spindle_rpm', 'cut_feed'):
        command = float(stage['parameter_source'][f])
        value = event['actual'][f]
        require(type(value) in (int, float) and math.isfinite(value) and value > 0 and
                ((command == -1 and f not in event['writes'] and value == event['prior'][f])
                 or (command > 0 and value == command)), '旧主轴或进给继承依据不符 ' + f)
    path = report / (event['name'] + '.cls')
    require(path.parent == report and path.resolve() == path and sha(path) == event['clsf_sha256'], '旧刀位文件变化')
    guard(event)
    return tool


def parameter_diagnostic(verifier, previous, state):
    """Exercise the shipping audit subroutine unchanged. Keep its refusal separate from replay."""
    try:
        verifier._events(state, previous)
    except verifier.Issue as exc:
        return exc.state + ' ' + str(exc)
    return 'source_only'


def original_run(h, indexed, old):
    report, = {old[key(r)][1] for r in indexed}
    folder = report.parents[2]
    require(folder.parent.parent == ARCHIVE and folder.resolve() == folder and
            report.parent == folder / 'reports/Current', '非归档独立试算目录')
    run = small(folder / 'run.json')
    job = run['test']
    part = ARCHIVE / 'nxread' / job['part']
    require(part.resolve() == part and part.parent == ARCHIVE / 'nxread' and part.suffix == '.prt'
            and job['key'] == folder.name and job['target'] == h and job['kind'] == '外形'
            and not part.with_suffix('.error').exists(), '跨表、错件或导入未决')
    data = small(part.with_suffix('.json'))
    step, = [p for d in ('coupons', 'shape06models')
             if (p := ARCHIVE / d / part.with_suffix('.step').name).is_file()]
    require(sha(part) == data['part_sha256'] == run['part_sha256'] and sha(step) == data['step_sha256']
            and sha(folder / 'plan.json') == sha(report / 'plan.json'), '原始 PRT、STEP、计划或读回变化')
    plan = small(report / 'plan.json')
    state = small(report / 'stages.json')
    require(run['stage'] == 'verify' and run['complete'] is True and not run.get('error')
            and state['production_release'] is False and run['operations'] == run['replay']['passed']
            == state['operations'] and run['operations'] and not any(run[x] for x in ('warnings', 'pending', 'held', 'unresolved')),
            '旧记录缺完整回放')
    check_blank(run, plan, data)
    return report, run, plan, state, part, step


def resolve(runtime, plan, refs, indexed, checked):
    import WorkbenchCsvChamfer as chamfer
    import WorkbenchCsvExterior as exterior
    import WorkbenchRegionPlan as schedule
    import WorkbenchP4Batch as jobs
    frame = runtime[5]
    lookup = plan['process_lookup']
    hit, = frame.selection(lookup)
    check_selection(hit, indexed, refs['shape']['sha256'])
    require(not frame.pending(lookup) and jobs.standalone(plan) and runtime[0].current.scope(plan) == '匹配工序'
            and all(r is hit or r['state'] == 'reference' for r in lookup['items']), '混有其他范围或未决工序')
    chosen, source, registrations = frame._resolve_sources(plan)
    require(chosen == [hit] and len(registrations) == len(indexed), '外形工序与原生来源不符')
    library = runtime[7].Library(refs['tool_library'])
    v4 = exterior.eligible(lookup, hit)
    require(v4 != chamfer.eligible(lookup, hit), '无唯一外形执行入口')
    for a in hit['stages']:
        cutter = source[a['tool']]
        require(a['parameter_source'] == checked[a['line']]['fields'] and not cutter['reasons']
                and cutter['selected_id'] == library.read(a['tool'])['selected_id']
                and (v4 or cutter['selected_id'] == chamfer.uid(a)), '刀库或原始字段错位')
    pre = None
    if schedule.exterior_chain(plan):
        pre, _ = schedule.exterior_schedule(None, plan, source)
        require(pre['simulation_only'] and pre['production_release'] is False, '排程状态异常')
    return hit, source, pre, 'WorkbenchCsvExterior' if v4 else 'WorkbenchCsvChamfer'


def probe(source, runtime, cfg, h, table, indexed, old):
    import verify_trial_parameters as verifier
    require(source in Path(verifier.__file__).resolve().parents, '参数核对脚本跨版本')
    te, fc, _, _, _, frame, *_ = runtime
    report, run, before, state, part, step = original_run(h, indexed, old)
    job = run['test']
    refs, hints, conflicts = bindings(runtime, cfg, job)
    require(all(v['sha256'] == before['workbench_binding']['resources'][role]['sha256']
                and sha(Path(v['path'])) == v['sha256'] for role, v in refs.items()), '历史资源与当前选择不一致')
    raw = Path(refs['shape']['path']).read_bytes()
    shape = fc.wm.source_table('shape', refs['shape'])
    checked = te.wc.validate_rows(refs['shape'], shape, raw)
    require([(h, i, r['source']['row_sha256']) for i, r in checked.items()] == [key(t) for t in indexed],
            '实际外形表工序行与旧索引不符')
    plan = rematch(runtime, refs, before)
    hit, tools, pre, route = resolve(runtime, plan, refs, indexed, checked)
    events = state['csv_frame']['steps']
    parameter_issue = parameter_diagnostic(verifier, before, state)
    names = [e['name'] for e in events]
    require(len(names) == len(set(names)) and [n for n in run['operations'] if n in names] == names
            and all(n in state['original_operations'] for n in names), '旧原行工序丢失或乱序')
    detail = []
    for i, (r, a, event) in enumerate(zip(indexed, hit['stages'], events, strict=True)):
        tool = tools[a['tool']]
        original = trace_event(event, a, state['tools'], tool, report, frame.require_guard)
        fields = a['parameter_source']
        values = {k: fields[k] for k in FIELDS}
        inherit = [k for k in FIELDS if float(values[k]) == INHERIT[k]]
        review = ''
        if pre:
            order = pre['items'][i]
            require(order['record']['tool_id'] == tool['selected_id'], '排程换刀')
            review = '|'.join(order['assessment']['review'] + order['assessment']['errors'])
        detail.append(dict(table=table['table'], case=job['key'], csv_sha256=h, line=a['line'],
            row_sha256=a['row_sha256'], board_line=r['index_line'], archive_line=old[key(r)][0],
            operation=a['title'], process_type=a['process_type'], subtype=a['subtype'],
            builder=a['nx_builder'], native_sha256=a['native_sha256'], source_fields_sha256=fingerprint(fields),
            requested=a['tool'], selected_id=tool['selected_id'], **tool['dimensions_mm'],
            **values, inherited=','.join(inherit), candidate_review=review, legacy_id=event['tool'],
            legacy_nx_tool=original['name'], legacy_builder=event.get('builder', ''),
            legacy_event=event['name'], legacy_cls=event['clsf_sha256'],
            legacy_rpm=event['actual']['spindle_rpm'], legacy_feed=event['actual']['cut_feed'],
            legacy_depth=event['actual'].get('depth_per_cut', ''),
            legacy_writes=fingerprint(event['writes']) if 'writes' in event else '',
            audit_role=verifier.preflight.table_role(a), audit_source=parameter_issue,
            legacy_replay=1, board_hit=r['hit'], board_replay=r['replay'], current_before_path='pending',
            current_tool_readback='pending', current_replay='not_observed', quality='pending'))
    info = dict(table=table['table'], case=job['key'], csv_sha256=h, file_lines=len(raw.splitlines()),
        operation_rows=len(detail), lines=','.join(str(d['line']) for d in detail),
        types=','.join(d['process_type'] for d in detail),
        file_version=shape['source_version'] if 'source_version' in shape else shape['version']['value'],
        role='shape', feature='EXTERIOR', level=hit['level'], route=route, audit_source=parameter_issue,
        library=Path(refs['tool_library']['path']).stem, library_sha256=refs['tool_library']['sha256'],
        part=part.name, part_sha256=sha(part), readback_sha256=sha(part.with_suffix('.json')),
        step_sha256=sha(step), face_count=len(plan['analysis']['faces']), size_mm=str(plan['analysis']['size']),
        top=job['blank']['top'], side=job['blank']['side'], hint_material=hints['material'],
        hint_fixture=hints['fixture'], setup_conflict=','.join(conflicts), physical_setup='unverified',
        schedule=('not_applicable' if not pre else 'preview_allowed' if pre['allowed'] and not pre['errors'] else 'blocked'),
        conditional=','.join(t['record']['name'] for t in pre['items'] if t['conditional']) if pre else '',
        legacy_extra=','.join(n for n in run['operations'] if n not in names),
        missing_legacy_builder=sum(not d['legacy_builder'] for d in detail),
        legacy_report=str(report), run_sha256=sha(report.parents[2] / 'run.json'),
        plan_sha256=sha(report / 'plan.json'), stages_sha256=sha(report / 'stages.json'),
        job_sha256=fingerprint(job), active_hit=sum(int(r['hit']) for r in indexed),
        active_replay=sum(int(r['replay']) for r in indexed), dispatch=0)
    resources = [dict(case=job['key'], role=k, relative=Path(v['path']).relative_to(source).as_posix(),
                      sha256=v['sha256']) for k, v in refs.items()]
    return info, detail, resources, (job, part, step, hints)


def attempts(tables):
    keys = {r['case']: r['csv_sha256'] for r in tables}
    result = []
    for n, row in enumerate(rows(ARCHIVE / 'attempts.csv'), 2):
        path = Path(row['回执'])
        directory = path.parents[3] if path.name == 'report.html' else path.parent
        if directory.name not in keys:
            continue
        require(directory.resolve() == directory and directory.parent.parent == ARCHIVE, '旧尝试跨目录')
        run = small(directory / 'run.json')
        h = keys[directory.name]
        require(run['test']['target'] == h and run['test']['key'] == directory.name, '历史尝试与表不符')
        result.append(dict(index_line=n, case=directory.name, csv_sha256=h, folder=str(directory),
                           part=run['test']['part'], part_sha256=run.get('part_sha256', ''),
                           run_sha256=sha(directory / 'run.json'), stage=run['stage'],
                           complete=int(run['complete'] is True), error=(run.get('error') or '').strip().split('\n')[-1][:240]))
    return result


def geometries(previous):
    """Stream only indexed tiny import records. Face-type counts are a filter, not an admission."""
    import WorkbenchCsvChamfer as ch
    import WorkbenchCsvNotch as notch
    import WorkbenchCsvSlope as slope
    paths = {Path(c['model']['step']).with_suffix('.json').name for family in
             ('coupons', 'drillModels', 'shape06models') for c in small(ARCHIVE / family / 'cases.json')}
    candidates = []
    for name in sorted(paths):
        record = ARCHIVE / 'nxread' / name
        data = small(record)
        a = data['analysis']
        faces = a['faces']
        types = Counter(f['uf_type'] for f in faces)
        if types not in ({22: 6}, {22: 10}, {22: 10, 18: 1}, {22: 14, 16: 1, 17: 1}, {22: 15, 16: 4, 18: 3}):
            continue
        part = record.with_suffix('.prt')
        digest = sha(part)
        require(digest == data['part_sha256'] and not record.with_suffix('.error').exists(), '导入件变化')
        exact = [r for r in previous if r['part_sha256'] == digest]
        finished = [r for r in exact if r['complete']]
        failure = ''
        if not finished:
            try:
                if len(faces) == 10:
                    ch.edges(a)
                elif len(faces) == 16:
                    notch.model(a)
                elif len(faces) == 11:
                    sphere, = [t for t in faces if t['uf_type'] == 18]
                    require(sphere['color'] in slope.COLORS.values(), '未选中唯一球面颜色')
                    slope.bowl_model(a, sphere['color'])
                else:
                    failure = '需要完整外形区域及面归属证明，不能仅按面数入选'
            except (ValueError, KeyError, TypeError) as exc:
                failure = str(exc)
        candidates.append(dict(part=part.name, part_sha256=digest, readback_sha256=sha(record),
            size_mm=str(a['size']), faces=len(faces), face_types=str(dict(sorted(types.items()))),
            radius_mm=str(sorted({f['radius'] for f in faces if f['uf_type'] in (16, 18)})),
            legacy_attempts=len(exact), legacy_complete=len(finished), failed=len(exact)-len(finished),
            status='legacy_recorded' if finished else 'held' if failure else 'unproven',
            reason=failure, current_direct='not_observed', dispatch=0))
    return len(paths), candidates


def later(tables):
    known = {r['run_id'] for r in rows(BOARD / 'trials.csv')}
    seen = defaultdict(set)
    for folder in (MASTER / 'runs').iterdir():
        if not folder.is_dir() or folder.name in known:
            continue
        for t in tables:
            if folder.name.endswith(t['case']) or (folder / 'output' / t['case']).exists():
                seen[t['case']].add(folder.name)
        suite = folder / 'suite.json'
        if suite.is_file():
            for job in small(suite):
                for t in tables:
                    if job.get('key') == t['case'] or job.get('target') == t['csv_sha256']:
                        seen[t['case']].add(folder.name)
        for file in folder.glob('output/*/plan.json'):
            plan = small(file)
            for item in plan.get('process_lookup', {}).get('items', []):
                if item.get('state') != 'csv':
                    continue
                hashes = {s.get('csv_sha256') for s in item.get('stages', [])}
                for t in tables:
                    if t['csv_sha256'] in hashes or (item.get('source') or {}).get('sha256') == t['csv_sha256']:
                        seen[t['case']].add(folder.name)
    return seen


def priority(tables, seen):
    eligible = [t for t in tables if t['hint_material'] and t['hint_fixture'] and not t['setup_conflict']
                and t['schedule'] == 'preview_allowed' and not t['conditional'] and not t['active_hit']
                and not seen.get(t['case'])]
    return sorted(eligible, key=lambda t: (-t['missing_legacy_builder'], -t['operation_rows'], t['case']))


def check_directory(path, expected):
    require(sha(path / 'files.csv') == expected == (path / 'files.sha256').read_text('ascii').strip(),
            '外形台账摘要不同')
    files = unique(rows(path / 'files.csv'), 'path')
    for name, entry in files.items():
        p = path / name
        require(p.resolve() == p and path in p.parents and p.stat().st_size == int(entry['size'])
                and sha(p) == entry['sha256'], '外形台账文件变化 ' + name)
    require('summary.json' in files and 'tables.csv' in files and 'rows.csv' in files, '台账不完整')
    return small(path / 'summary.json')


def build(version, output):
    if version == 'integration':
        source, installed, manifest = MASTER / version, None, ''
        journal = sha(source / 'tests/NxCouponCam.py')
    else:
        source, installed, manifest, journal = portable.target_paths(version, MASTER / 'nx_serial.py')
    modules = {f: sha(source / f) for f in ENTRY}
    tables, index, old = sources()
    rt = serial.load_source(source)
    import WorkbenchRegionPlan as schedule
    require(source in Path(schedule.__file__).resolve().parents, '排程器跨版本')
    answer, detail, resources, kits = [], [], [], {}
    with tempfile.TemporaryDirectory(dir=LANE, prefix='exterior-') as local:
        cfg = Scratch(rt[1].cfg, Path(local))
        for h, table in tables.items():
            t, records, assets, draft = probe(source, rt, cfg, h, table, index[h], old)
            answer.append(t)
            detail.extend(records)
            resources.extend(assets)
            kits[t['case']] = draft
    if installed:
        portable.installed_files(source, installed, resources)
    history = attempts(answer)
    count, inventory = geometries(history)
    seen = later(answer)
    for t in answer:
        t['later_review'] = ','.join(sorted(seen.get(t['case'], [])))
    picks = priority(answer, seen)
    candidate = None
    if picks and installed:
        first = picks[0]
        job, part, step, hints = kits[first['case']]
        candidate = dict(job, setup=hints)
        # A positive label test may expose conflicts hidden in the legacy empty context.
        previous = small(Path(first['legacy_report']) / 'plan.json')
        refs = {a['role']: dict(path=str(source / a['relative']), sha256=a['sha256'])
                for a in resources if a['case'] == first['case']}
        plan = rematch(rt, refs, previous)
        plan['process_lookup'] = rt[1].wm.search(rt[1].cfg, plan, refs, context=hints)
        shape = rt[1].wm.source_table('shape', refs['shape'])
        checked = rt[0].wc.validate_rows(refs['shape'], shape, Path(refs['shape']['path']).read_bytes())
        _, _, pre, _ = resolve(rt, plan, refs, index[first['csv_sha256']], checked)
        require(pre and pre['allowed'] and not pre['errors'] and not any(x['conditional'] for x in pre['items']),
                '试算条件下排程不完整')
    require(all(sha(source / f) == h for f, h in modules.items()) and seen == later(answer), '检查期间入口或任务变化')
    summary = dict(version=version, manifest=manifest, journal_sha256=journal, installed=bool(installed),
        tables=len(answer), original_rows=len(detail), physical_file_lines=sum(t['file_lines'] for t in answer),
        legacy_attempts=len(history), legacy_failed=sum(1-r['complete'] for r in history),
        legacy_replayed=len(detail), legacy_event_builder_missing=sum(t['missing_legacy_builder'] for t in answer),
        audit_role_mismatch=sum(r['audit_role'] != 'shape' for r in detail),
        audit_source=dict(Counter(t['audit_source'] for t in answer)),
        board_hits=sum(t['active_hit'] for t in answer), later_review=len(seen),
        indexed_imports=count, screened_geometry=len(inventory),
        legacy_geometries=sum(g['status'] == 'legacy_recorded' for g in inventory),
        schedule=dict(Counter(t['schedule'] for t in answer)),
        setup_conflicts=sum(bool(t['setup_conflict']) for t in answer),
        inherited={k: sum(k in r['inherited'].split(',') for r in detail) for k in FIELDS},
        priority=[t['case'] for t in picks], private_candidate=candidate and candidate['key'],
        candidate_sha256=candidate and fingerprint(candidate), current_native_increment=0,
        dispatch=False, production_release=False)
    if output:
        require(output.resolve() == output and output.parent == LANE / 'staging07_R11', '只在本轮新子目录写台账')
        output.mkdir(parents=True, exist_ok=False)
        for filename, records in [('tables', answer), ('rows', detail), ('history', history), ('geometry', inventory),
                                  ('resources', resources)]:
            write(output / (filename + '.csv'), records)
        write(output / 'modules.csv', [dict(module=f, sha256=h) for f, h in modules.items()])
        if candidate:
            private = output / 'nxread'
            private.mkdir()
            for src, digest in ((part, first['part_sha256']), (part.with_suffix('.json'), first['readback_sha256']),
                                (step, first['step_sha256'])):
                copy = (output if src == step else private) / src.name
                shutil.copyfile(src, copy)
                require(sha(copy) == digest, '私有输入变化')
            (output / 'candidate.json').write_text(json.dumps([candidate], ensure_ascii=False, indent=2), 'utf8')
        (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf8')
        portable.seal(output)
        expected = sha(output / 'files.csv')
        require(check_directory(output, expected) == summary, '台账读回异常')
        summary['index_sha256'] = expected
    return summary


def check_snapshots(row, event, pre, post):
    """Historical chamfer snapshots may lack a display name. Never infer the UID or dimensions."""
    for data in (pre, post):
        require(data['name'] == event['name'] and data['builder'] == event['builder'] == row['builder']
                and data['subtype'] == row['subtype'] and data['tool_id'] == event['tool'] == row['selected_id']
                and (data['source_name'] == row['requested'] or
                     (row['process_type'] == '603' and data['source_name'] == ''))
                and event['source']['tool'] == row['requested']
                and all(type(data[k]) in (int, float) and data[k] == float(row[f])
                        for k, f in (('d', 'D'), ('radius', 'R'), ('length', 'L'), ('fl', 'FL')))
                and data['feed'] == event['actual']['cut_feed'] and data['rpm'] == event['actual']['spindle_rpm'],
                '历史算前与算后参数或刀具不符')


def history_check(folder, expected, output):
    """Reconcile older line-level judgements on the same immutable 66 row keys. No new run."""
    summary = check_directory(folder, expected)
    source = MASTER / (summary['version'] + 'src')
    require(summary['installed'] and sha(source / 'payload.sha256') == summary['manifest']
            and all(sha(source / r['module']) == r['sha256'] for r in rows(folder / 'modules.csv')),
            '历史复核需对应冻结版本')
    frame = serial.load_source(source)[5]
    import verify_trial_parameters as checker
    require(source in Path(checker.__file__).resolve().parents, '复核脚本版本不一致')
    early = MASTER.parent / 'Template101/final/operations.csv'
    root = MASTER.parent / 'Template111'
    late = root / 'summary_20261227_110403_056583'
    pins = {early: '2ad9e1ec6c61d983de99ebc718123228d44ccdf77d4014492e90582f04f4dab1',
            root / 'suite.json': '345695439db821f82c465fbbadb8954e283b482478caa2b4f678a682d769b100',
            late / 'coverage.csv': 'a0f9ab95e275b41ef9c59a9840332e87837745a91c89928971bc11ae27a1c5a3',
            late / 'trials.csv': '34c3e8da068a43d496512497e2dfd9574e1c9477749d58c91ceef81c27a8b3c1',
            late / 'batches.csv': '400cdae87011bbd55da991f8d31cfc3eae1a03afa86b3ccfbcedc54a7832dd62',
            late / 'added.csv': 'b1416c9fbd310456378aee168a067df946cf607a780ada1bf423deeb360dfe81'}
    require(all(sha(p) == v for p, v in pins.items()), '历史外形索引变化')
    tables = unique(rows(folder / 'tables.csv'), 'csv_sha256')

    def selected(path):
        data = {}
        for n, r in enumerate(rows(path), 2):
            if r['csv_sha256'] in tables:
                require(key(r) not in data, '历史外形索引重复')
                data[key(r)] = (n, r)
        return data

    records, prior, recent = map(selected, (folder / 'rows.csv', early, late / 'coverage.csv'))
    added, tested = map(selected, (late / 'added.csv', late / 'trials.csv'))
    require(records.keys() == prior.keys() == recent.keys() and added.keys() <= tested.keys() <= records.keys(),
            '跨表或缺原行')
    suite = unique(small(root / 'suite.json')['cases'], 'index')
    batches = list(rows(late / 'batches.csv'))
    verified = {}
    result = []
    for k, (_, row) in records.items():
        table = tables[k[0]]
        old_n, old = prior[k]
        new_n, new = recent[k]
        require(old['工序ID'] == row['legacy_event'] and old['实际刀具ID'] == row['selected_id']
                and old['等效选刀'] == old['旧版转接'] == 'False' and old['最佳证据'] == new['原证据']
                and ((k in added and added[k][1] == new) or (k not in added and new['原证据'] == new['现证据'])),
                '历史原行或增量归属不符')
        info = dict(case=row['case'], csv_sha256=k[0], line=k[1], row_sha256=k[2],
                    template101_line=old_n, old=old['最佳证据'], old_reason=old['待核原因'],
                    template111_line=new_n, new=new['现证据'], delta=int(k in added),
                    trial_line='', report='', tool_id=row['selected_id'], builder='', cls='', prior_part=table['part_sha256'],
                    later_part='', same_part='', saved_sha256='', prepath_sha256='', parameters_sha256='',
                    audit='', source_check='', current_credit=0, production_release=False)
        if k in tested:
            n, trial = tested[k]
            report = Path(trial['目录'])
            case = report.parents[2]
            entry = suite[trial['ID']]
            require(case.parent.parent == root and case.resolve() == case and case.name == row['case']
                    and report.parent == case / 'reports/Current' and trial['证据'] == new['现证据']
                    and any(b['ID'] == trial['ID'] and b['状态'] == '同批通过' and b['凭据'] == str(report)
                            for b in batches), '未找到对应独立批次')
            if report not in verified:
                run = small(case / 'run.json')
                part = case.parent / ('import_' + entry['plate']) / run['test']['part']
                state, plan, current = (small(report / (s + '.json')) for s in ('stages', 'plan', 'current'))
                require(run['test'] == entry['job'] and entry['job']['target'] == k[0] and run['complete'] is True
                        and run['operations'] == run['replay']['passed'] == state['operations']
                        and run['part_sha256'] == sha(part) == small(part.with_suffix('.json'))['part_sha256']
                        and Path(run['saved_path']) == case / 'P4_TEST.prt'
                        and run['saved_sha256'] == sha(case / 'P4_TEST.prt'), '旧输入、保存件或回放不符')
                for stem in ('preflight', 'prepath', 'parameters'):
                    require(sha(report / (stem + '.json')) == current[stem + '_sha256'], '历史参数摘要变化')
                pre = unique((i['record'] for i in small(report / 'prepath.json')['items']), 'name')
                post = unique(small(report / 'parameters.json')['operations'], 'id')
                events = unique(state['csv_frame']['steps'], 'name')
                audit = checker.verify(report)
                verified[report] = (run, current, pre, post, events, audit, parameter_diagnostic(checker, plan, state))
            run, current, pre, post, events, audit, diagnostic = verified[report]
            name = trial['工序']
            event = events[name]
            require(sha(report / 'stages.json') == trial['工序回执'] and event['feature'] == 'EXTERIOR'
                    and event['retained'] is True and not event.get('rolled_back') and 'derived_from' not in event
                    and key(event['source']) == k and name == row['legacy_event']
                    and trial['刀具UID'] == event['tool']
                    and trial['CLS'] == event['clsf_sha256'] == sha(report / (name + '.cls')), '历史原表刀具或快照错配')
            check_snapshots(row, event, pre[name], post[name]['record'])
            frame.require_guard(event)
            info.update(trial_line=n, report=str(report), builder=event['builder'], cls=trial['CLS'],
                        later_part=run['part_sha256'], same_part=int(run['part_sha256'] == table['part_sha256']),
                        saved_sha256=run['saved_sha256'], prepath_sha256=current['prepath_sha256'],
                        parameters_sha256=current['parameters_sha256'], audit=audit['state'] + ' ' + audit.get('reason', ''),
                        source_check=diagnostic)
        result.append(info)
    out = dict(index_sha256=expected, tables=len(tables), rows=len(result), former=dict(Counter(r['old'] for r in result)),
               later=dict(Counter(r['new'] for r in result)), changed=len(added), distinct_reports=len(verified),
               linked_replays=len(tested), batches=dict(Counter(b['状态'] for b in batches)), current_credit=0,
               dispatch=False, production_release=False)
    if output:
        require(output.resolve() == output and output.parent == LANE / 'staging07_R11', '仅允许新台账目录')
        output.mkdir(parents=True, exist_ok=False)
        write(output / 'tables.csv', (dict(table=t['table'], csv_sha256=h, linked=sum(k[0] == h for k in tested),
                                          delta=sum(k[0] == h for k in added)) for h, t in tables.items()))
        write(output / 'rows.csv', result)
        write(output / 'batches.csv', batches)
        write(output / 'inputs.csv', (dict(path=str(p), sha256=v) for p, v in pins.items()))
        (output / 'summary.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), 'utf8')
        portable.seal(output)
        digest = sha(output / 'files.csv')
        require(check_directory(output, digest) == out, '补证台账读回不符')
        out['ledger_sha256'] = digest
    return out


# Only the independent, ordered slope chain. Other exterior families have
# different region, builder and stock witnesses and keep their original scope.
_SLOPE_CHAIN = ('106', '603', '605', '106', '106')
_DIMS = (('D', 'd', 'TlDiameterBuilder'), ('R', 'radius', 'TlCor1RadBuilder'),
         ('L', 'length', 'TlHeightBuilder'), ('FL', 'fl', 'TlFluteLnBuilder'))


def _measured(value, target, field):
    require(type(value) in (int, float) and type(target) in (int, float)
            and math.isfinite(value) and math.isfinite(target) and value == target, '数值不符 ' + field)


def _need(test, field):
    if not test:
        raise KeyError(field)


def _phase(result, title, check, *args):
    """A local match only describes the named check. Missing observations never pass."""
    try:
        check(*args)
    except (KeyError, IndexError, FileNotFoundError) as exc:
        result[title] = 'pending'
        result['issues'][title] = '缺少 ' + str(exc)
    except (ValueError, TypeError, AttributeError, OverflowError, OSError) as exc:
        result[title] = 'invalid'
        result['issues'][title] = str(exc)
    else:
        result[title] = 'matched'


def _strict_map(pairs):
    obj = {}
    for name, value in pairs:
        require(name not in obj, '重复 JSON 字段 ' + name)
        obj[name] = value
    return obj


def _exterior_files(report, names, reopen):
    """Use fixed children only. Never follow receipt-supplied paths, search for IPW or open NX."""
    root = report.parents[2]
    docs, hashes, times = {}, {}, {}
    paths = {name: report / name for name in
             ('plan.json', 'preflight.json', 'prepath.json', 'stages.json', 'parameters.json',
              'current.json', 'current_full/checks.json', 'named.cls', *(n + '.cls' for n in names))}
    paths.update({'run.json': root / 'run.json', 'P4_TEST.prt': root / 'P4_TEST.prt'})
    if root.parent.name == 'output':
        paths.update({n: root.parent.parent / n for n in ('input.json', 'review.json')})
    else:
        paths['host.json'] = root.parent / 'host.json'
    if reopen is not None:
        paths.update({'report.json': reopen / 'report.json', 'reopened.cls': reopen / 'reopened.cls'})
    for name, path in paths.items():
        if not path.exists():
            continue
        before = path.stat()
        require(path.resolve() == path and path.is_file(), '证据路径不符 ' + name)
        if path.suffix == '.json':
            require(before.st_size <= 4 * 1024**2, '仅允许小型 JSON')
            raw = path.read_bytes()
            docs[name] = json.loads(raw, object_pairs_hook=_strict_map)
            require(isinstance(docs[name], dict), '回执须为对象 ' + name)
            fingerprint(docs[name])  # Reject NaN/Infinity even outside the selected records.
            hashes[name] = hashlib.sha256(raw).hexdigest()
        else:
            require(0 < before.st_size <= 32 * 1024**2, '仅核对有界试件或刀位摘要 ' + name)
            hashes[name] = sha(path)
        times[name] = before.st_mtime_ns
        require(path.stat().st_mtime_ns == times[name], '核对期间文件变化 ' + name)
    return docs, hashes, times


def _sequence(items, names, get_name):
    actual = [get_name(v) for v in items]
    require(len(set(actual)) == len(actual) and not set(actual) - set(names), '工序重复或越界')
    require(actual == [k for k in names if k in actual], '工序顺序变化')
    _need(actual == names, '原工序')


def _shape_tags(plan, hit, stage, tags, faces):
    """These tags belong to the generating session, never compare numeric tags across reopens."""
    import WorkbenchCsvNotch as notch
    kind, target = stage['process_type'], set(hit['face_tags'])
    require(tags and len(set(tags)) == len(tags) and set(tags) <= target <= set(faces), '外形加工面越界')
    if kind in ('101', '103', '602'):
        expected = target
    elif stage['csv_sha256'] == notch.HASH:
        model = notch.model(plan['analysis'])
        expected = set(model['slopes' if kind == '603' else 'walls'])
    else:
        dims = hit['dimensions']
        walls = set(dims['base_wall_tags'])
        surface = set(dims.get('surface_face_tags', []))
        pocket = set(dims.get('pocket_face_tags', []))
        if kind == '605':
            color = stage['parameter_source']['face_color']
            expected = {k for k in surface if str(faces[k]['color']) == color}
            require(len(expected) == 1, '外形 605 颜色面不唯一')
        elif kind == '603':
            expected = target - walls - surface - pocket
        elif kind == '601':
            expected = pocket
        else:
            expected = walls
    require(set(tags) == expected, '外形事件加工面与选中区域不符')


def _shape_owner(plan, state, source, event, before_path, originals):
    """Return None only for an unrelated scope. An ambiguous exterior must never fall back to frame."""
    import WorkbenchCsvChamfer as edge
    import WorkbenchCsvExterior as exterior

    lookup = plan['process_lookup']
    resources = plan['config']['automatic_sources']
    shape_hash = resources.get('shape', {}).get('sha256')
    items = lookup['items']
    group = state.get('csv_frame', {})
    events = group.get('steps', [])
    candidates = [item for item in items if item.get('state') != 'reference'
                  and (item.get('kind') == 'exterior' or item.get('feature_id') == 'EXTERIOR')]
    seen = list(events) + ([event] if event is not None else [])
    stages = [v.get('source', {}) for v in seen] + ([source] if source is not None else [])
    def belongs(a):
        h = a.get('csv_sha256')
        return (h in edge.PROFILES or h in exterior.ROUTES or (shape_hash and h == shape_hash)
                or a.get('process_type') == '603')
    if not (candidates or any(v.get('feature') == 'EXTERIOR' for v in seen) or any(map(belongs, stages))):
        return None

    _need(items, '外形特征')
    require(len(candidates) == 1 and sum(i.get('feature_id') == 'EXTERIOR' for i in items) == 1,
            '外形特征不唯一')
    hit = candidates[0]
    require(hit['feature_id'] == 'EXTERIOR' and hit['kind'] == 'exterior' and hit['state'] == 'csv'
            and hit.get('role', 'shape') == hit['source'].get('role', 'shape') == 'shape'
            and hit['level'] == 'P1' and hit['base_status'] == 'selected' and lookup['units'] == 'mm'
            and hit['face_tags'] and len(set(hit['face_tags'])) == len(hit['face_tags'])
            and all(i is hit or (i['state'] == 'reference' and not i['stages']) for i in items),
            '原表外形范围不独立')
    shape = resources['shape']
    require(resources == plan['workbench_binding']['resources'] and resources['tool_library'] == lookup['tool_library']
            and all(shape[k] == hit['source'][k] for k in ('sha256', 'path'))
            and all(v['sha256'] != shape_hash and v['path'] != shape['path']
                    for k, v in resources.items() if k != 'shape'), '外形资源与工序来源冲突')
    inventory = [v for v in lookup['inventory']['sources'] if v['sha256'] == shape_hash or v['path'] == shape['path']]
    _need(inventory, '外形清单来源')
    require(len(inventory) == 1 and inventory[0]['role'] == 'shape'
            and all(inventory[0][k] == shape[k] for k in ('sha256', 'path')), '外形清单来源不唯一')
    selected = hit['stages']
    _need(selected, '外形原行')
    lines = [a['line'] for a in selected]
    require(type(inventory[0]['rows']) is int and inventory[0]['rows'] == len(selected)
            and hit['base_lines'] == lines and hit['source']['line'] == lines[0]
            and all(type(n) is int for n in lines + hit['base_lines']) and sorted(set(lines)) == lines
            and all(a['csv_sha256'] == shape_hash and a.get('role', 'shape') == 'shape'
                    and a['unique_tool'] is a['nx_subtype'] is True
                    and not any(k in a for k in ('derived_from', 'equivalent')) for a in selected),
            '外形选择不完整、错序或含替换')
    v6 = edge.eligible(lookup, hit)
    require(v6 != exterior.eligible(lookup, hit) and inventory[0]['version'] == (6 if v6 else 4),
            '外形原生配置或行身份不符')
    # V6 uid() pins the complete row including the native template. V4 eligible()
    # only pins the route. V4 additionally needs independently sealed row evidence.
    if not v6:
        _need(originals is not None, 'V4 独立原行与刀具索引')
    if originals is not None:
        check_selection(hit, originals, shape_hash)
        for a, ref in zip(selected, originals, strict=True):
            require(a['native_sha256'] == ref['native_sha256'] and a['nx_builder'] == ref['builder']
                    and a['process_type'] == ref['process_type'] and a['tool'] == ref['requested']
                    and a['subtype'] == ref['subtype'] and fingerprint(a['parameter_source']) == ref['source_fields_sha256'],
                    '独立外形索引或原生模板不符')
    uids = [edge.uid(a) for a in selected] if v6 else [ref['selected_id'] for ref in originals]
    require(all(uid.startswith(lookup['tool_library']['sha256'] + ':') for uid in uids)
            and (originals is None or [r['selected_id'] for r in originals] == uids), '原库选刀身份不符')
    origin = plan['config']['mcs_origin']
    require(origin == [0., 0., 0.] and origin == plan['config']['setup_binding']['mcs_origin']
            and not state.get('rows') and not state.get('stock') and not state.get('auxiliary')
            and not group.get('failures') and type(group['planned']) is int and group['planned'] == len(selected)
            and group['production_release'] is state['production_release'] is False, '独立外形事件范围、坐标或状态冲突')
    _need(events, '原表执行事件')
    names = ['CV_01_%02d' % n for n in range(1, len(selected)+1)]
    require(len(events) <= len(selected) and [v['name'] for v in events] == names[:len(events)], '外形执行顺序不符')
    if before_path:
        # append() retains the whole group only after every path has been generated.
        require(event == events[-1] and not any(k in event for k in ('full', 'clsf_sha256', 'gouge', 'length'))
                and not state.get('operations') and not state.get('original_operations'), '算前事件必须对应当前未算工序')
    else:
        require(len(events) == len(selected) and state['operations'] == state['original_operations'] == names,
                '独立外形工序缺失、派生或混入其他加工')
    tools = unique(state['tools'], 'source_id')
    require(len(set(t['name'] for t in state['tools'])) == len(tools), '实际刀具名称重复')
    faces = unique(plan['analysis']['faces'], 'tag')
    for i, value in enumerate(events):
        a = selected[i]
        require(value['feature'] == 'EXTERIOR' and value['retained'] is (not before_path)
                and not value.get('rolled_back') and not value.get('error')
                and not any(k in value for k in ('equivalent', 'derived_from'))
                and fingerprint(value['source']) == fingerprint(a) and value['tool'] == uids[i]
                and value.get('mcs_origin', origin) == origin, '外形事件与所选原行、刀具或特征不符')
        require(value['builder'] == a['nx_builder'] == value.get('native_builder', a['nx_builder']),
                '外形构建器不符')
        _shape_tags(plan, hit, a, value['geom_tags'], faces)
        actual = tools[uids[i]]
        require(actual['name'] and (not actual.get('source_name') or actual['source_name'] == a['tool']),
                '原生刀具对象与原库不符')
    if event is not None:
        require(fingerprint(source) == fingerprint(event['source'])
                and sum(fingerprint(e) == fingerprint(event) for e in events) == 1, '当前事件未唯一绑定本批次')
    return 'shape'


def exterior_table_role(source, *, plan, state, event, before_path=False, originals=None):
    """Resolve a single event. None delegates unrelated hole/frame work to the original resolver."""
    _need(source is not None and event is not None, '原表来源与实际事件')
    require(type(before_path) is bool, '核对阶段无效')
    return _shape_owner(plan, state, source, event, before_path, originals)


def exterior_batch_role(plan, state, *, originals=None):
    """Check the whole retained chain, including non-retained or foreign events that filtering could hide."""
    return _shape_owner(plan, state, None, None, False, originals)



def _chamfer_entry(library, source, uid):
    """Use a caller-verified Library, never a path provided by a report."""
    import struct
    _need(library is not None, '已核原刀库')
    digest = uid.split(':')[0]
    require(hashlib.sha256(library.raw).hexdigest() == digest == library.ref['sha256'], '603 刀库摘要不同')
    row = library.read_source(uid)
    require(row == library.read(source['tool']) and row['id'] == row['selected_id'] == uid
            and not row['reasons'] and row['interpretation_units'] == 'mm'
            and uid == f"{digest}:{row['index']}:{row['offset']}", '603 刀名与原库记录不唯一')
    contract = row['chamfer']
    require(contract['ok'] is True and contract['source_id'] == uid and contract['source_name'] == source['tool']
            and contract['source_codes'] == [0, 1, 5] and contract['cutter_subtype'] == 'ChamferTool'
            and contract['nx_builder'] == 'CreateMillToolBuilder' and contract['tip_diameter_inferred'] is False,
            '603 原始倒角刀形或构建器不符')
    fields = dict(contract['source_fields'], **{'2B8': row['fields']['2B8']})
    require(set(fields) == {'1B0', '268', '2B0', '1D0', '200', '248', '2B8'}, '603 来源字段不全')
    for key, data in fields.items():
        size = 4 if key == '2B8' else 8
        offset = data['offset']
        require(type(offset) is int and row['offset'] <= offset <= row['end_offset'] - size,
                '603 原始字节偏移越界 ' + key)
        raw = library.raw[offset:offset + size]
        _measured(data['value'], struct.unpack('<i' if key == '2B8' else '<d', raw)[0], '603 ' + key)
        if key == '2B8':
            require(raw.hex() == data['raw_hex'] and type(data['value']) is int and data['value'] > 0,
                    '603 原刀库刃数无效')
    return row


def _chamfer_uf(entry, event, tool, snapshot, planned):
    """Compare live operation UF witnesses with the original seven chamfer parameters."""
    row, params = snapshot['record'], tool['parameters']
    uid, src = entry['selected_id'], event['source']
    require(event['builder'] == row['builder'] == 'EdgeChamferBuilder'
            and src['subtype'] == row['subtype'] == planned['subtype']
            and planned['name'] == row['name'] == event['name'] == snapshot.get('id', row['name'])
            and row['kind'] == planned['kind'] == 'chamfer' and planned['tool'] == src['tool']
            and uid == row['tool_id'] == planned['tool_id'] == event['tool'] == tool['source_id']
            and row['tool'] == tool['name'], '603 刀具父级、预排或构建器不符')
    for col, field, builder in _DIMS:
        value = entry['dimensions_mm'][col]
        for observed in (params[builder], row[field], planned[field]):
            _measured(observed, value, '603 ' + field)
    count = entry['fields']['2B8']['value']
    require(all(type(n) is int and n == count for n in (planned['flutes'], row['flutes'])), '603 原刀刃数不符')
    num = params['TlNumberBuilder']
    require(type(num) is int and num > 0 and type(params['TlAdjRegBuilder']) is int
            and params['TlAdjRegBuilder'] == num, '603 刀号或补偿号不符')
    native = unique(snapshot['native'], 'id')
    require(all(type(k) is int for k in native), '603 UF 参数号无效')
    def value(k, kind):
        q = native[k]
        _need('value' in q and not q.get('pending'), '603 UF' + str(k))
        require(q['type'] == kind and type(q['inherited']) is bool, '603 UF 参数类型不符 ' + str(k))
        return q['value']
    require(value(105, 10) == src['template'] and value(106, 10) == src['subtype']
            and value(5600, 21) == row['tool'] and native[5600]['via'] == 'MachineTool',
            '603 原生模板或刀具父级冲突')
    for k in (1038, 1040, 1041):
        actual = value(k, 3)
        require(type(actual) is int and actual == num, '603 刀具寄存器不符 UF' + str(k))
    writes = unique(entry['chamfer']['writes'], 'parameter')
    require(set(writes) == {1000, 1001, 1002, 1005, 7357, 1003, 1017}, '603 刀具写入合同不全')
    for k, command in writes.items():
        observed = value(k, 3 if k == 1017 else 6 if k == 1003 else 16)
        if k == 1003:
            # Use the angular tolerance of WorkbenchCsvTools.confirm. UF1003 is in radians.
            require(command['unit'] == 'radians' and type(observed) in (float, int)
                    and abs(observed - command['value']) < 1.e-6, '603 刀尖锥角不符 UF1003')
        else:
            if k == 1017:
                require(type(observed) is int, '603 刀刃数的 UF 类型不符')
            _measured(observed, command['value'], '603 UF' + str(k))
    assembly = tool['assembly']
    require(assembly['ok'] is assembly['native_verified'] is assembly['builder_readback_matches'] is True,
            '603 刀具组件原生回读不符')


def _chamfer_metadata(entry, tool, record):
    """Keep absent historical metadata pending while rejecting any contradictions already observable."""
    import struct
    missing = []
    def field(data, name, wanted, label):
        if name not in data or data[name] in (None, ''):
            missing.append(label)
        else:
            require(fingerprint(data[name]) == fingerprint(wanted), '603 元数据不符 ' + label)

    original = entry['fields']['2B8']
    field(tool, 'source_name', entry['name'], 'tools.source_name')
    field(record, 'source_name', entry['name'], 'record.source_name')
    field(tool['parameters'], 'TlNumFlutesBuilder', original['value'], 'TlNumFlutesBuilder')
    field(tool, 'uf_codes', [1, 5], 'UF.Cutter.AskTypeAndSubtype')
    meta = tool.get('source_metadata')
    if meta is None:
        missing.append('source_metadata')
    else:
        require(type(meta) is dict, '603 刀具元数据格式不符')
        field(meta, 'source_id', entry['selected_id'], 'source_metadata.source_id')
        field(meta, 'flute_count', original['value'], 'source_metadata.flute_count')
        bound = meta.get('source_fields', {})
        require(type(bound) is dict, '603 原刀库字段格式不符')
        field(bound, '2B8', original, 'source_fields.2B8')
        for k, data in bound.items():
            if k == '2B8':
                continue
            wanted = entry['chamfer']['source_fields'].get(k, entry['fields'].get(k))
            require(wanted is not None and isinstance(data, dict), '603 未知原始字段 ' + k)
            for key in ('value', 'offset'):
                field(data, key, wanted[key], 'source_fields.' + k + '.' + key)
            if 'raw_hex' in data:
                require(data['raw_hex'] == struct.pack('<d', wanted['value']).hex(), '603 刀库字段字节冲突 ' + k)
        for k, wanted in (('source_name', entry['name']), ('source_codes', entry['chamfer']['source_codes'])):
            if k in meta:
                field(meta, k, wanted, 'source_metadata.' + k)
    _need(not missing, '603 ' + ', '.join(missing))


def require_exterior_603(plan, state, event, snapshot, *, planned, library, before_path=False, originals=None):
    """Return the proven UID. KeyError means pending, ValueError means a conflict. Never infer missing metadata."""
    src = event['source']
    require(src['process_type'] == '603' and
            exterior_table_role(src, plan=plan, state=state, event=event, before_path=before_path,
                                originals=originals) == 'shape', '需独立外形 603 事件')
    uid = event['tool']
    tool = unique(state['tools'], 'source_id')[uid]
    entry = _chamfer_entry(library, src, uid)
    _chamfer_uf(entry, event, tool, snapshot, planned)
    _chamfer_metadata(entry, tool, snapshot['record'])
    return uid


def _source_chain(refs, docs, names):
    import WorkbenchCsvChamfer as chamfer
    plan = docs['plan.json']
    lookup = plan['process_lookup']
    _need(lookup['items'], '外形选择')
    require(len(lookup['items']) == 1 and lookup['units'] == 'mm', '外形非独立或单位冲突')
    item = lookup['items'][0]
    resources = plan['config']['automatic_sources']
    table = refs[0]['csv_sha256']
    for role in ('shape', 'tool_library'):
        require(resources[role] == plan['workbench_binding']['resources'][role], '绑定来源不一致 ' + role)
    require(lookup['tool_library'] == resources['tool_library']
            and item['source']['path'] == resources['shape']['path'] and resources['shape']['sha256'] == table
            and resources['frame']['sha256'] != table and resources['hole']['sha256'] != table, '外形表归属冲突')
    _need(len(item['stages']) >= len(refs), '原表工步')
    for stage in item['stages']:
        _need(all(k in stage for k in ('process_type', 'csv_sha256', 'row_sha256', 'native_sha256',
                                        'parameter_source', 'nx_builder', 'tool', 'line')), '选择来源字段')
    check_selection(item, refs, table)
    require(chamfer.eligible(lookup, item), '外形原始配置不符')
    state = docs['stages.json']
    require(state['production_release'] is False and not state['rows'] and not state.get('auxiliary')
            and not state.get('stock') and state['csv_frame']['production_release'] is False,
            '混入其他工序或状态不符')
    for seq in (state['operations'], state['original_operations']):
        _sequence(seq, names, lambda x: x)
    _sequence(state['csv_frame']['steps'], names, lambda e: e['name'])
    tools = state['tools']
    for field in ('name', 'source_id'):
        require(len({v[field] for v in tools}) == len(tools), '重复刀具 ' + field)


def _stage_order(docs, hashes, names):
    for stem in ('preflight', 'prepath'):
        phase = docs[stem + '.json']
        require(phase['allowed'] is True and not phase['errors'] and phase['simulation_only'] is True
                and phase['production_release'] is False, '预检状态异常 ' + stem)
        _sequence(phase['items'], names, lambda x: x['record']['name'])
        require(all(v['conditional'] is False for v in phase['items']), '独立链混入条件补刀')
        require(docs['stages.json'][stem + '_sha256'] == hashes[stem + '.json'], '工序回执摘要不符 ' + stem)
    curr, audit = docs['current.json'], docs['parameters.json']
    require(curr['production_release'] is audit['production_release'] is False
            and audit['part'] == curr['part_name'] and curr['parameter_summary'] == audit['summary'],
            '参数快照批次或摘要不符')
    _sequence(audit['operations'], names, lambda x: x['id'])
    _sequence(curr['operations'], names, lambda x: x)
    _sequence([n for station in curr['stations'] for n in station['operations']], names, lambda x: x)
    for stem in ('preflight', 'prepath', 'parameters', 'named.cls', 'stages'):
        path = stem if stem == 'named.cls' else stem + '.json'
        require(curr[stem.replace('.', '_') + '_sha256'] == hashes[path], '原始摘要不符 ' + path)


def _event(ref, event, hit, tool):
    import WorkbenchCsvChamfer as ch
    import WorkbenchCsvWalls as walls
    import WorkbenchCsvSlope as slope
    a, uid = event['source'], ref['selected_id']
    kind, values = ref['process_type'], a['parameter_source']
    _need(all(k in a for k in ('native_sha256', 'template', 'process_type', 'nx_builder', 'subtype',
                                'line', 'csv_sha256', 'row_sha256', 'tool')), '事件原表字段')
    _need(all(k in values for k in FIELDS), '事件参数字段')
    require(type(a['line']) is int and key(a) == key(ref) and event['feature'] == 'EXTERIOR'
            and event['name'] == ref['legacy_event'] and event['retained'] is True
            and not event.get('rolled_back') and not event.get('error')
            and not any(k in v for k in ('derived_from', 'equivalent') for v in (event, a)),
            '事件来源、保留或派生状态不符')
    stage = next((v for v in hit['stages'] if v['line'] == a['line']), None)
    _need(stage is not None, '选中行')
    require(a == stage and a['native_sha256'] == ref['native_sha256']
            and a['process_type'] == kind and a['subtype'] == ref['subtype']
            and a['nx_builder'] == event['builder'] == ref['builder']
            and a['tool'] == ref['requested'] and fingerprint(values) == ref['source_fields_sha256']
            and ch.uid(a) == uid == event['tool'] == tool['source_id'], '原生模板、原行、参数或刀具不符')
    if 'native_builder' in event:
        require(event['native_builder'] == event['builder'], '实际构建器冲突')
    for col, _, field in _DIMS:
        _measured(tool['parameters'][field], float(ref[col]), field)
    if tool.get('source_name'):
        require(tool['source_name'] == a['tool'], '原始刀名冲突')
    for field in ('spindle_rpm', 'cut_feed'):
        before, observed = event['prior'][field], event['actual'][field]
        command = float(values[field])
        if command != -1:
            _measured(event['writes'][field], command, field)
        _measured(observed, before if command == -1 else command, field)
        require(observed > 0, '无有效转速或进给')
    for k in FIELDS:
        if float(values[k]) == INHERIT[k]:
            require(k not in event['writes'], '继承字段出现显式写入 ' + k)
            if k in event['actual'] and k in event['prior']:
                _measured(event['actual'][k], event['prior'][k], k)
    tags, dim = event['geom_tags'], hit['dimensions']
    walls_set, surface = set(dim['base_wall_tags']), set(dim['surface_face_tags'])
    expected = {'106': walls_set, '603': set(hit['face_tags']) - walls_set - surface, '605': surface}[kind]
    require(len(tags) == len(expected) == (1 if kind == '605' else 4) and set(tags) == expected
            and not walls_set & surface, '加工面归属不符')
    if kind == '106':
        walls.validate(event)
    elif kind == '605':
        slope.validate(event)
    else:
        ch.confirm_feeds(event)
        require(set(event['writes']) <= {'spindle_rpm', 'cut_feed'}, '倒角事件存在额外写入')
        # WorkbenchCsvChamfer.read checks these native builder fields on this exact pinned profile.
        for field, value in (('Chamfer Size', .2), ('Chamfer Z-Offset', 1.5), ('Check Tool and Holder', 1),
                             ('Part Stock', 0.), ('Check Stock', 0.)):
            _measured(event['actual'][field], value, field)


def _record(ref, event, tool, record, planned=False):
    a, actual = event['source'], event['actual']
    require(record['name'] == ref['legacy_event'] and record['tool_id'] == ref['selected_id']
            and record['subtype'] == ref['subtype'], '参数行或刀具身份冲突')
    family = {'106': 'flat', '603': 'chamfer', '605': 'mill'}[ref['process_type']]
    require(record['kind'] == family, '原刀类型不符')
    require(type(record['flutes']) is int and record['flutes'] > 0, '刀刃数无效')
    if 'TlNumFlutesBuilder' in tool['parameters']:
        _measured(record['flutes'], tool['parameters']['TlNumFlutesBuilder'], '刀刃数')
    for col, field, _ in _DIMS:
        _measured(record[field], float(ref[col]), field)
    if planned:
        require(record['tool'] == ref['requested'], '预排刀名不符')
        for k, field in (('spindle_rpm', 'rpm'), ('cut_feed', 'feed'), ('side_stock', 'wall_stock'),
                         ('floor_stock', 'floor_stock'), ('depth_per_cut', 'stepdown')):
            cmd = float(a['parameter_source'][k])
            if cmd == INHERIT[k]:
                require(field not in record, '预排覆盖继承参数 ' + field)
            else:
                _measured(record[field], cmd, field)
        return
    require(record['tool'] == tool['name'] and record['builder'] == ref['builder'], '刀具或构建器快照变化')
    for key_name, event_name in (('rpm', 'spindle_rpm'), ('feed', 'cut_feed')):
        _measured(record[key_name], actual[event_name], key_name)
    if record.get('source_name'):
        require(record['source_name'] == ref['requested'], '刀名变化')
    if ref['process_type'] == '603':
        _measured(record['wall_stock'], actual['Part Stock'], '倒角余量')
        _measured(record['floor_stock'], float(a['parameter_source']['floor_stock']), '倒角底余量')
    else:
        for k, field in (('wall_stock', 'side_stock'), ('floor_stock', 'floor_stock'), ('stepdown', 'depth_per_cut')):
            _measured(record[k], actual[field], k)
    if ref['process_type'] == '106':
        _measured(record['profile_depth_mode'], int(actual['depth_mode']), '轮廓深度模式')
        _measured(record['stepover_percent'], actual['stepover'], '平底直径百分比')
        _measured(record['stepover'], record['d'] * actual['stepover'] / 100, '平底步距')
        require(record['stepover_mode'] == actual['step_type'], '侧壁步距模式不符')


def _native(ref, event, tool, op):
    """Cross-check typed UF values, not just copied fields of the effective record."""
    require(op['id'] == ref['legacy_event'] and not op['assessment']['errors'], '算后工序身份或参数状态不符')
    indexed = unique(op['native'], 'id')
    require(all(type(k) is int for k in indexed), 'UF 参数号无效')
    row, a, actual = op['record'], event['source'], event['actual']
    def uf(index, kind, target):
        raw = indexed[index]
        _need('value' in raw and not raw.get('pending'), 'UF' + str(index))
        require(raw['type'] == kind and type(raw['inherited']) is bool, 'UF 参数类型或继承状态不符 ' + str(index))
        if isinstance(target, str):
            require(raw['value'] == target, 'UF 原生身份不符 ' + str(index))
        else:
            _measured(raw['value'], target, 'UF' + str(index))
    uf(105, 10, a['template'])
    uf(106, 10, a['subtype'])
    uf(5600, 21, tool['name'])
    require(indexed[5600]['via'] == 'MachineTool', '刀具父级不符')
    for idx, f in ((1038, 'TlNumberBuilder'), (1040, 'TlAdjRegBuilder')):
        value = tool['parameters'][f]
        require(type(value) is int and value > 0, '刀号或补偿号无效')
        uf(idx, 3, value)
    for idx, col in ((1000, 'D'), (1001, 'L'), (1002, 'FL'), (1005, 'R')):
        uf(idx, 16, float(ref[col]))
    uf(1017, 3, row['flutes'])
    uf(4005, 6, row['rpm'])
    feed = indexed[17]
    _need('value' in feed and not feed.get('pending'), 'UF17 进给')
    require(feed['type'] == 4 and type(feed['inherited']) is bool and len(feed['value']) == 2
            and feed['value'][1] == 'mm/min', '进给类型或单位不符')
    _measured(feed['value'][0], row['feed'], 'UF17')
    uf(264, 16, row['floor_stock'])
    uf(265, 16, row['wall_stock'])
    if ref['process_type'] == '106':
        uf(336, 16, row['stepdown'])
        uf(7390, 3, row['profile_depth_mode'])
        uf(270, 3, actual['mode'])
        uf(273, 6, row['stepover_percent'])
        uf(7222, 6, actual['top_offset'])
        uf(345, 16, actual['bottom_offset'])
    elif ref['process_type'] == '605':
        uf(342, 16, row['stepdown'])
    else:
        uf(7357, 16, row['fl'])


def _path_audit(ref, event, tool, pre, op, docs):
    import WorkbenchNcm as ncm
    _record(ref, event, tool, op['record'])
    _native(ref, event, tool, op)
    name = ref['legacy_event']
    planned = unique((v['record'] for v in docs['preflight.json']['items']), 'name')[name]
    _measured(op['record']['flutes'], planned['flutes'], '原刀库刀刃数')
    require(op['label'] == docs['current.json']['labels'][name], '工序标签错位')
    controls = docs['prepath.json']['ncm_sha256']
    if 'ncm' in op or name in controls:
        require(ncm.digest(op['ncm']) == controls[name], '进退刀或转移参数变化')
    for k, v in pre.items():
        require(op['record'][k] == v and type(op['record'][k]) is type(v), '算前算后记录变化 ' + k)
    _need(not op['unresolved'], '算后字段未决')


def _replay(name, event, docs, hashes, names):
    import WorkbenchCsvFrame as frame
    checks = docs['current_full/checks.json']
    curr = docs['current.json']['replay']
    require(checks['reopened'] is checks['production_release'] is False
            and checks['scope'] == 'current_session_3d_replay'
            and curr['sha256'] == hashes['current_full/checks.json']
            and curr['passed'] == checks['expected'] == names and not curr['pending']
            and set(checks['checks']) == set(names), '原始单刀回放归属不符')
    proof = checks['checks'][name]
    require(proof['source'] == event['full']['source'] == name and proof['passed'] is True
            and proof['original_clsf'] == proof['source_sha256'] == event['clsf_sha256'] == hashes[name + '.cls'],
            '单刀刀位摘要、工序或状态不符')
    frame.require_guard(event)


def _save(report, docs, hashes, refs, names):
    run, curr = docs['run.json'], docs['current.json']
    require(run['test']['target'] == refs[0]['csv_sha256'] and run['test']['kind'] == '外形'
            and run['test']['key'] == refs[0]['case'] and run['operations'] == names
            and run['replay'] == curr['replay'], '保存试件的原表或回放不符')
    _need(run['complete'] is True and run['stage'] == 'verify', '完整试算')
    require(run['saved_sha256'] == hashes['P4_TEST.prt'] and curr['part_name'] == 'P4_TEST'
            and Path(run['saved_path']) == report.parents[2] / 'P4_TEST.prt', '保存件归属或摘要不符')


def _version(docs, summary, table):
    request, run, review = docs['input.json'], docs['run.json'], docs['review.json']
    require(request['manifest'] == summary['manifest'] and request['script'] == summary['journal_sha256']
            and request['part_sha256'] == run['part_sha256'] == table['part_sha256']
            and review['operations'] == run['operations'] and review['production_release'] is False
            and review['input_unchanged'] is True and review['saved_verified'] is True
            and type(review['rc']) is int and review['rc'] == 0, '隔离版本、源件或批次核销不符')


def _file_order(times, names):
    # prepath.json is overwritten before each operation. The final mtime
    # cannot be used to assert per-operation pre-calculation timestamps.
    order = ['plan.json', 'preflight.json', *(name + '.cls' for name in names),
             'stages.json', 'parameters.json', 'current.json', 'P4_TEST.prt', 'run.json']
    if 'report.json' in times:
        order += ['reopened.cls', 'report.json']
    for left, right in zip(order, order[1:]):
        require(times[left] <= times[right], '文件时间倒置 ' + left + ' / ' + right)
        _need(times[left] != times[right], '可区分时间 ' + left + ' / ' + right)
    require(times['preflight.json'] <= times['prepath.json'] <= times[names[-1] + '.cls'], '算前汇总时间异常')


def _reopened(name, event, tool, docs, hashes, names):
    # NxIndexedNameReopen emits a separate regenerated section. It cannot
    # stand in for the initial, pre-regeneration observations.
    report = docs['report.json']
    require(report['source_sha256'] == hashes['P4_TEST.prt'] == docs['run.json']['saved_sha256']
            and report['production_release'] is False, '重开副本归属冲突')
    for item in ('current.json', 'stages.json', 'parameters.json', 'prepath.json',
                 'preflight.json', 'plan.json', 'named.cls', name + '.cls'):
        require(report['inputs'][item] == hashes[item], '重开引用批次冲突 ' + item)
    original = report['reopened']
    require(original['order'] == report['operations'] == names and set(original['checks']) == set(names)
            and original['clsf_sha256'] == hashes['reopened.cls'] == hashes['named.cls']
            and original['clsf_equal'] is True and not original['length_changes'], '重开顺序或刀位不符')
    row = original['checks'][name]
    require(row['valid'] is True and row['trial'] == 'REVIEW' and row['label'] == docs['current.json']['labels'][name]
            and row['tool_id'] == event['tool'] and row['tool'] == tool['name']
            and row['number'] == tool['parameters']['TlNumberBuilder'] and row['builder'] == event['builder'],
            '重开工序、刀具或构建器错配')
    _measured(row['expected_length'], event['length'], '重开原始长度')
    require(type(row['length']) in (int, float) and row['length'] > 0
            and abs(row['length'] - event['length']) < 1.e-4, '重开切削长度变化')
    _need(report['passed'] is True and original['passed'] is True, '重开完成')
    require(all(report[k] is True for k in ('input_unchanged', 'copy_unchanged', 'receipts_unchanged')),
            '重开前后副本或来源变化')


def check_exterior_readback(ref, event, tool, original, observed, attributes):
    """Compare one live, independently observed WorkbenchProcess operation, after save or on reopen.

    Pass the actual XC_CSV_* attributes read from the native operation. This function
    checks content only. A successful comparison supplies no evidence of when it was read.
    """
    import WorkbenchDatum as datum
    name = ref['legacy_event']
    for field, target in (('TABLE', ref['csv_sha256']), ('LINE', str(ref['line'])), ('HASH', ref['row_sha256']),
                          ('FEATURE', 'EXTERIOR'), ('TEMPLATE', ref['native_sha256']), ('TOOL', ref['selected_id'])):
        require(attributes['XC_CSV_' + field] == target, '原生属性不符 ' + field)
    _record(ref, event, tool, observed['record'])
    _native(ref, event, tool, observed)
    require(original['id'] == observed['id'] == name and original['label'] == observed['label']
            and original['record'] == observed['record'] and original.get('ncm') == observed.get('ncm'),
            '保存或重开参数、进退刀或标识变化')
    _need(not observed['unresolved'], '现场参数未决')
    require(not datum._check_native_parameters(name, original['native'], observed['native']), 'UF 参数变化')


def _capture(phase, capture, ref, event, tool, original, hashes, names):
    """Controller-supplied in-memory evidence, bound to the existing job and native readback."""
    _need(capture is not None, phase + ' 独立读回')
    require(capture['phase'] == phase and capture['source_sha256'] == hashes['P4_TEST.prt']
            and capture['production_release'] is False, '读回阶段或保存件不符')
    for k in ('plan.json', 'stages.json', 'prepath.json', 'current.json', 'parameters.json', 'named.cls'):
        require(capture['inputs'][k] == hashes[k], '读回来源变化 ' + k)
    if phase == 'reopened':
        require(capture['inputs']['report.json'] == hashes['report.json'], '重开记录与参数采集不符')
    _sequence(capture['operations'], names, lambda op: op['id'])
    name = ref['legacy_event']
    live = capture['operations'][names.index(name)]
    require(live is not original and capture['verified'][name] is True, '没有独立模板属性和几何核验')
    check_exterior_readback(ref, event, tool, original, live, capture['attributes'][name])


def check_exterior_timeline(observations, prepath, hashes, saved, reopened, *, through='reopened'):
    """Validate a controller's chronological stream of (stage, id, monotonic_ns, digest).

    The producer must observe the reads live in one clock domain. Filesystem mtimes
    are not a substitute. The stream is never inferred or synthesized from receipts.
    """
    _need(observations, '逐刀算前时间及计算、保存、重开时序')
    sequence = []
    for item in prepath['items']:
        name = item['record']['name']
        sequence.extend([('prepath', name, fingerprint(item['record'])), ('cls', name, hashes[name + '.cls'])])
    require(through in ('prepath', 'saved', 'reopened'), '时间阶段不符')
    count = len(sequence)
    if through != 'prepath':
        sequence.extend([('parameters', '', hashes['parameters.json']), ('save', '', hashes['P4_TEST.prt'])])
        count = len(sequence) + (1 if through == 'saved' else 2)
    previous = None
    if through != 'prepath' and saved is not None:
        sequence.append(('saved', '', fingerprint(saved)))
        if through == 'reopened' and reopened is not None:
            sequence.append(('reopened', '', fingerprint(reopened)))
    for i, (stage, name, ns, digest) in enumerate(observations):
        if through != 'reopened' and i == count:
            break
        require(i < len(sequence) and (stage, name, digest) == sequence[i], '读回时间记录越界、乱序或摘要冲突')
        require(type(ns) is int and ns > 0 and (previous is None or ns > previous), '时间戳冲突或倒置')
        previous = ns
    _need(len(observations) >= count and len(sequence) >= count, '完整的独立阶段时间证据')


def _row_sections(ref, names, docs, hashes, captures, batch):
    name = ref['legacy_event']
    def get(which):
        if which == 'event':
            entries = docs['stages.json']['csv_frame']['steps']
            found = [e for e in entries if e['name'] == name]
        elif which == 'tool':
            found = [t for t in docs['stages.json']['tools'] if t['source_id'] == ref['selected_id']]
        elif which == 'parameters':
            found = [e for e in docs['parameters.json']['operations'] if e['id'] == name]
        else:
            found = [e['record'] for e in docs[which + '.json']['items'] if e['record']['name'] == name]
        _need(found, which + ' ' + name)
        require(len(found) == 1, '重复记录 ' + which)
        return found[0]

    def details():
        native = get('parameters')['native']
        row['unread_uf'] = sorted(v['id'] for v in native if 'value' not in v or v.get('pending'))
        row['missing_tool_fields'] = [k for k in ('TlNumFlutesBuilder',) if k not in get('tool')['parameters']]
        row['missing_names'] = [k for k, v in [('tools', get('tool')), ('prepath', get('prepath')),
                                             ('parameters', get('parameters')['record'])] if not v.get('source_name')]
        src = get('event')
        row['unobserved_inheritance'] = [k for k in FIELDS if k in ref['inherited'].split(',')
                                          and (k not in src['prior'] or k not in src['actual'])]
        _need(not any(row[k] for k in ('missing_names', 'missing_tool_fields', 'unread_uf', 'unobserved_inheritance')),
              '原生字段、继承读数或原始刀名，见清单')

    def live(phase, capture):
        _capture(phase, capture, ref, get('event'), get('tool'), get('parameters'), hashes, names)
        timing = 'timeline' if phase == 'reopened' else 'saved_order'
        _need(all(batch[k] == 'matched' for k in ('source', 'order_and_hashes', 'saved_file', 'version', timing))
              and row['event'] == row['prepath'] == row['after_path'] == 'matched', '同批次时序和来源')
        if phase == 'reopened':
            _need(row['reopen_identity'] == row['saved'] == 'matched', '保存后读回和独立重开身份')

    row = dict(case=ref['case'], csv_sha256=ref['csv_sha256'], line=int(ref['line']), row_sha256=ref['row_sha256'],
               id=name, kind=ref['process_type'], tool_id=ref['selected_id'], native_sha256=ref['native_sha256'],
               inherited=ref['inherited'], issues={})
    _phase(row, 'event', lambda: _event(ref, get('event'), docs['plan.json']['process_lookup']['items'][0], get('tool')))
    _phase(row, 'preflight', lambda: _record(ref, get('event'), get('tool'), get('preflight'), planned=True))
    _phase(row, 'prepath', lambda: _record(ref, get('event'), get('tool'), get('prepath')))
    _phase(row, 'after_path', lambda: _path_audit(ref, get('event'), get('tool'), get('prepath'), get('parameters'), docs))
    _phase(row, 'completeness', details)
    _phase(row, 'replay', lambda: _replay(name, get('event'), docs, hashes, names))
    _phase(row, 'reopen_identity', lambda: _reopened(name, get('event'), get('tool'), docs, hashes, names))
    for phase, capture in captures.items():
        _phase(row, phase, live, phase, capture)
    row['state'] = _outcome(row)
    return row


def _outcome(result):
    return ('invalid' if any(result[k] == 'invalid' for k in result['issues'])
            else 'pending' if result['issues'] else 'matched')


def reconcile_exterior(ledger, expected, report, case, *, reopen=None, saved=None, reopened=None, timeline=None,
                       library=None):
    """Read one independent exterior trial against a pinned ledger, without running a journal.

    'report' is reports/Current/<job>, 'reopen' the optional NxIndexedNameReopen check directory.
    saved/reopened are independent live readbacks supplied by a trusted controller, never
    populated from parameters.json. No stage grants execution, quality or release credit.
    """
    ledger, report = Path(ledger).resolve(), Path(report).absolute()
    summary = check_directory(ledger, expected)
    require(summary['installed'] is True and report.resolve() == report
            and report.parent.name == 'Current' and report.parent.parent.name == 'reports'
            and report.parents[2].name == case, '需同键单件原始目录及安装版台账')
    refs = [r for r in rows(ledger / 'rows.csv') if r['case'] == case]
    require(tuple(r['process_type'] for r in refs) == _SLOPE_CHAIN and len({key(r) for r in refs}) == len(refs)
            and len({r['csv_sha256'] for r in refs}) == 1, '仅核独立 106/603/605 斜面全链')
    table, = [r for r in rows(ledger / 'tables.csv') if r['case'] == case]
    require(table['csv_sha256'] == refs[0]['csv_sha256'] and table['role'] == 'shape'
            and len(refs) == int(table['operation_rows']), '原表分母或角色不符')
    names = [r['legacy_event'] for r in refs]
    require(names == ['CV_01_%02d' % i for i in range(1, len(refs)+1)], '台账工序顺序不符')
    docs, hashes, times = _exterior_files(report, names, None if reopen is None else Path(reopen).absolute())
    batch = dict(issues={})
    def role():
        require(exterior_batch_role(docs['plan.json'], docs['stages.json'], originals=refs) == 'shape',
                '未命中独立外形')

    def check_603():
        name, = [r['legacy_event'] for r in refs if r['process_type'] == '603']
        state = docs['stages.json']
        event = unique(state['csv_frame']['steps'], 'name')[name]
        planned = unique((v['record'] for v in docs['preflight.json']['items']), 'name')[name]
        op = unique(docs['parameters.json']['operations'], 'id')[name]
        require_exterior_603(docs['plan.json'], state, event, op, planned=planned, library=library, originals=refs)

    _phase(batch, 'exterior_role', role)
    _phase(batch, 'tool_603', check_603)
    _phase(batch, 'source', _source_chain, refs, docs, names)
    _phase(batch, 'order_and_hashes', _stage_order, docs, hashes, names)
    _phase(batch, 'saved_file', _save, report, docs, hashes, refs, names)
    _phase(batch, 'version', _version, docs, summary, table)
    _phase(batch, 'file_order', _file_order, times, names)
    def order(through):
        check_exterior_timeline(timeline, docs['prepath.json'], hashes, saved, reopened, through=through)
    for title, through in (('prepath_order', 'prepath'), ('saved_order', 'saved'), ('timeline', 'reopened')):
        _phase(batch, title, order, through)
    _phase(batch, 'template_verification',
           lambda: _need(docs['stages.json']['csv_frame']['verified_template_parameters'] is True,
                         '原始模板参数完整核实'))
    captures = dict(saved=saved, reopened=reopened)
    data = [_row_sections(r, names, docs, hashes, captures, batch) for r in refs]
    states = {_outcome(batch), *(r['state'] for r in data)}
    state = 'invalid' if 'invalid' in states else 'pending' if 'pending' in states else 'matched'
    return dict(case=case, report=str(report), reference=expected, state=state, batch=batch, rows=data,
                reference_manifest=summary['manifest'], reference_part_sha256=table['part_sha256'],
                observed_manifest=docs.get('input.json', docs.get('host.json', {})).get('manifest'),
                observed_part_sha256=docs.get('run.json', {}).get('part_sha256'),
                matched={k: sum(r[k] == 'matched' for r in data) for k in
                         ('event', 'preflight', 'prepath', 'after_path', 'completeness', 'replay',
                          'saved', 'reopen_identity', 'reopened')},
                file_sha256=hashes, file_mtime_ns=times, current_credit=0, production_release=False, dispatch=False)


def _phase_cli(args):
    import sys
    ledger = args.check.resolve()
    summary = check_directory(ledger, args.expected)
    require(summary['version'].startswith('B') and summary['version'][1:].isdigit(), '需要冻结安装版')
    frozen = MASTER / (summary['version'] + 'src')
    require(frozen.resolve().parent == MASTER and sha(frozen / 'payload.sha256') == summary['manifest']
            and all(sha(frozen / r['module']) == r['sha256'] for r in rows(ledger / 'modules.csv')),
            '离线检查入口与冻结版本不符')
    sys.path[:0] = [str(frozen / p) for p in ('src', 'runtime/xc', 'runtime/p08')]
    import WorkbenchCsvTools as tools
    ref, = [r for r in rows(ledger / 'resources.csv') if r['case'] == args.case and r['role'] == 'tool_library']
    path = frozen / ref['relative']
    require(path.resolve() == path and frozen in path.parents and path.suffix.lower() == '.ms'
            and path.stat().st_size <= 4 * 1024**2 and sha(path) == ref['sha256'], '603 参考刀库快照不符')
    library = tools.Library(dict(path=str(path), sha256=ref['sha256']))
    return reconcile_exterior(ledger, args.expected, args.phases, args.case, reopen=args.reopen, library=library)


def main(argv):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('version', nargs='?')
    cli.add_argument('--output', type=Path)
    cli.add_argument('--check', type=Path)
    cli.add_argument('--history', type=Path)
    cli.add_argument('--expected')
    cli.add_argument('--phases', type=Path, help='独立外形 reports/Current/<批次> 目录')
    cli.add_argument('--case')
    cli.add_argument('--reopen', type=Path, help='独立重开 check 目录')
    args = cli.parse_args(argv)
    if args.phases or args.case or args.reopen:
        if not (args.phases and args.check and args.expected and args.case) or args.output or args.history or args.version:
            cli.error('独立外形核对需 --phases --case --check --expected，可附加 --reopen')
        result = _phase_cli(args)
    elif args.history and args.expected and not (args.version or args.check):
        result = history_check(args.history.resolve(), args.expected, args.output and args.output.absolute())
    elif args.check and args.expected and not (args.version or args.output or args.history):
        result = check_directory(args.check.resolve(), args.expected)
    elif args.version and not (args.check or args.expected or args.history):
        result = build(args.version, args.output and args.output.absolute())
    else:
        cli.error('请选择版本核验，或指定 --check / --history 和独立 --expected')
    print(json.dumps(result, ensure_ascii=False))

