"""Verify one named XCTOOL trial in an empty NX batch, optionally regenerating it.

run_journal.exe NxIndexedNameReopen.py -args INSTALL COPY.prt BATCH NEW_OUT [regenerate|reopen-density|density|workbench|workbench-density|paired WITNESS_DIR|paired-density WITNESS_DIR]
For one isolated measurement use reopen-only PROFILE, workbench-only PROFILE
or paired-only WITNESS_DIR PROFILE. A single profile never passes the two-grid check.
Append reverse-order to dual runs or late-checkpoint to single runs for diagnostics.
Offline: python -B NxIndexedNameReopen.py compare-density A/report.json B/report.json PROFILE [PROFILE_B]
Offline: python -B NxIndexedNameReopen.py locate-density A/report.json PROFILE [NAMED.cls [EDGE_WITNESS.json]]
Offline: python -B NxIndexedNameReopen.py compare-locations A/report.json B/report.json PROFILE [PROFILE_B]

BATCH contains current.json. Only a private byte copy in NEW_OUT/input is opened.
Never save, normalize names, post, or promote a machining verification result.
"""
from pathlib import Path
from copy import deepcopy
import hashlib
import json
import math
import re
import shutil
import sys
import traceback


# Same controls as WorkbenchP4.verify. Hold chord constant to separate
# refinement from needle count. These controls cannot replace refine3200.
CONTROLS = {'uniform3200': (3200, False), 'refine3200': (3200, True),
            'refine4000': (4000, True)}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1048576), b''):
            digest.update(chunk)
    return digest.hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def bilingual(text):
    return bool(re.fullmatch(r'[A-Za-z][A-Za-z0-9_ .+/\-]*（[^（）\r\n]*[㐀-鿿][^（）\r\n]*）', text))


def references(batch, report, via_workbench=False):
    import WorkbenchCurrent as current
    import WorkbenchProcess as process
    info = load(batch/'current.json')
    if 'stages_sha256' in info:
        require(sha(batch/'stages.json') == info['stages_sha256'], '工序原始记录已改变')
    state = load(batch/'stages.json')
    audit = load(batch/'parameters.json')
    names, labels = info['operations'], info['labels']
    steps = current.source_entries(state)
    entries = {v['name']: v for v in steps}
    records = {x['id']: x['record'] for x in audit['operations']}
    tools = {t['source_id']: t for t in state['tools']}
    require(all(obj.get('production_release') is False for obj in (state, info, audit)), '需要未放行的试算记录')
    require(names and names == state['operations'] and set(names) == set(entries) == set(labels)
            and len(names) == len(entries) == len(steps) == len(set(labels.values())), '工序标识、名称或范围不一致')
    require(len(tools) == len(state['tools']), '刀具来源重复')
    require([x['id'] for x in audit['operations']] == [x['record']['name'] for x in audit['operations']] == names
            and audit['summary'] == info['parameter_summary']
            and all(x['label'] == labels[x['id']] for x in audit['operations']), '参数回执与原工序顺序或名称不一致')
    require(all(map(bilingual, labels.values())) and info['stations']
            and all(bilingual(g['label']) for g in info['stations'])
            and (not info.get('program') or bilingual(info['program']['label'])), '未读取到完整双语命名')
    final = state['final_verification']
    require(final in ('cleanup', 'original', 'after', 'before'), '不支持的最终工序阶段')
    paths = ['current.json', 'stages.json', 'parameters.json', 'named.cls', 'before_labels.cls', final+'.cls']
    trials = {}
    if 'coverage_sha256' in info:
        paths.append('coverage.json')
        coverage=load(batch/'coverage.json')
        require(sha(batch/'coverage.json')==info['coverage_sha256']
                and coverage['production_release'] is False and coverage['summary']==info['coverage_summary'],
                '面与工序关联回执发生变化')
    csv_refs=None
    if via_workbench and any(not v.get('native_builder') for v in steps):
        import WorkbenchDatum as datum
        csv_refs=datum._read_recalculation(batch)
        require(csv_refs['csv'],'未通过独立模板来源复核')
        paths.extend(['plan.json', 'report.html', *(key+'.cls' for key in names)])
    if state.get('preflight') is not None or info.get('preflight_sha256'):
        paths.extend(['preflight.json', 'preflight_comparison.json'])
        pre = load(batch/'preflight.json')
        require(sha(batch/'preflight.json') == info['preflight_sha256']
                == state.get('preflight_sha256', info['preflight_sha256'])
                and sha(batch/'preflight_comparison.json') == info['comparison_sha256']
                and pre['summary'] == state['preflight'] and pre['production_release'] is False,
                '预检或参数对照记录不一致')
        trials = {i['record']['name']: i['record'] for i in pre['items'] if i.get('micro_trial')}
    if state.get('prepath_sha256') or info.get('prepath_sha256'):
        import WorkbenchRegionPlan as guard
        require(guard.compare_bound(batch,state,audit)==info.get('prepath_sha256'),'算前参数文件或读数不符')
        paths.append('prepath.json')
    hashes = report['inputs'] = {p: sha(batch/p) for p in paths}
    require(hashes['parameters.json'] == info['parameters_sha256']
            and hashes['named.cls'] == info['named_cls_sha256']
            and hashes['before_labels.cls'] == state[final]['clsf_sha256'] == hashes[final+'.cls'],
            '参数或原始刀位摘要不符')
    original = (batch/'before_labels.cls').read_bytes()
    enc = process.verify_headers(original, (batch/'named.cls').read_bytes(), labels)
    require([n.decode('ascii') for n in re.findall(rb'(?m)^TOOL PATH/([^,\r\n]+),TOOL,', original)] == names,
            '原刀位文件工序顺序不一致')
    for k in names:
        uid = entries[k]['tool']
        require(uid and not uid.startswith('virtual:') and uid in tools
                and uid == records[k]['tool_id'] and tools[uid]['name'] == records[k]['tool'],
                '工序刀具来源不符 ' + k)
        require(entries[k]['builder' if csv_refs else 'native_builder'] == records[k]['builder'], '原生构建器记录不符 ' + k)
    report.update(encoding=enc, operations=names, stations=info['stations'], program=info.get('program'),
                  strategy=state.get('multiside', {}).get('strategy', 'regions'),
                  prior_status=info['status'], prior_parameter_summary=audit['summary'],
                  prior_held=info.get('held', []), prior_warnings=info.get('warnings', []),
                  prior_pending=info.get('pending', []), prior_unresolved=info.get('unresolved', []))
    return info, state, entries, tools, trials, csv_refs


def check_tool(part, tool, saved):
    import WorkbenchCatalogCutters as catalog
    require(tool.Name == saved['name'], '刀具名称变化 ' + tool.Name)
    fields = saved['parameters']
    if saved.get('catalog'):
        catalog.verify(tool, saved['catalog'])
        factory = saved['catalog']['builder']
    elif 'TlPilotDiaBuilder' in fields:
        factory = 'CreateDrillCounterboreToolBuilder'
    elif saved.get('spot_drill'):
        factory = 'CreateDrillSpotdrillToolBuilder'
    elif 'TlPointAngBuilder' in fields:
        factory = 'CreateDrillStdToolBuilder'
    else:
        factory = 'CreateMillToolBuilder'
    b = getattr(part.CAMSetup.CAMGroupCollection, factory)(tool)
    try:
        for key, value in fields.items():
            actual = float(getattr(b, key).Value)
            require(abs(actual-value) < 1.e-5, '刀具参数变化 ' + tool.Name + ' ' + key)
        number = int(b.TlNumberBuilder.Value)
        require(number > 0 and number == fields['TlNumberBuilder'], '刀号不符 ' + tool.Name)
        return number
    finally:
        b.Destroy()


def check_playback(part, nx, ops, info):
    """Check the real Workbench selection rows against saved group ownership."""
    import WorkbenchLive as live
    import WorkbenchXctool as xc
    import WorkbenchProcess as process
    routes = {}
    for group in info['stations']:
        parent = ([info['program']['label']] if info.get('program') else []) + [group['label']]
        chains = {key: [chain['label']] for chain in group.get('chains', []) for key in chain['operations']}
        for key in group['operations']:
            routes[key] = ' / '.join(parent + chains.get(key, []))
    paths = {}
    _, entries = live.program(nx.Session.GetSession(), part, nx.CAM, group_paths=paths)
    require([op.Tag for op in ops] == [entry[-1].Tag for entry in entries], '回放列表顺序不一致')
    records = xc.m.inspect(ops, nx.CAM, nx.UF.UFSession.GetUFSession(), {})
    rows = xc._playback_rows(live, part, entries, records, paths)[1:]
    require(len(rows) == len(ops), '回放列表缺失工序')
    result = {}
    for row, (group, members, _, op) in zip(rows, entries):
        key = process.attr(op, process.ID)
        token, text = row.split('\t', 1)
        prefix = ' '.join((routes[key] + ' · ' + info['labels'][key] + ' · ').split()) + ' '
        require(token == live.token(part, group, members, op) and text.startswith(prefix),
                '回放列表路径或选择对象不一致 ' + key)
        result[key] = text
    require(list(result) == info['operations'], '回放工序身份不一致')
    return result


def snapshot(part, nx, refs, details):
    import WorkbenchCurrent as current
    import WorkbenchMaterial as material
    import WorkbenchProcess as process
    import WorkbenchStations as stations
    info, state, entries, tools, trials, csv_refs = refs
    setup = part.CAMSetup
    view = nx.CAM.CAMSetup.View

    def walk(group):
        for member in group.GetMembers():
            if isinstance(member, nx.CAM.Operation):
                yield member
            elif isinstance(member, nx.CAM.NCGroup):
                yield from walk(member)

    ops = list(walk(setup.GetRoot(view.ProgramOrder)))
    names = details['order'] = [process.attr(op, process.ID) for op in ops]
    require(names == info['operations'] and len({op.Tag for op in ops}) == len(ops)
            and sorted(int(op.Tag) for op in ops) == sorted(int(op.Tag) for op in setup.CAMOperationCollection),
            '程序树顺序、工序范围或 XC_PROCESS_ID 不一致')
    stations.confirm(part, nx, ops, info)
    details['playback_rows'] = check_playback(part, nx, ops, info)
    current.require_parametric(ops, nx)
    # Persisted tags are not live NX tags. Only count the distinct reference
    # objects here; this is not a geometric validation of the machining areas.
    bound = len(set(state.get('multiside', {}).get('bound_bores', {}).values()))
    if bound:
        details.update(bound_count=bound, cam_features=len(list(part.CAMFeatures)))
        require(details['cam_features'] >= bound, '重开后孔特征数量不足')
    checked = details['checks'] = {}
    seen, numbers = {}, {}
    for key, op in zip(names, ops):
        ev = entries[key]
        trial = process.attr(op, process.TRIAL)
        row = checked[key] = dict(label=op.Name, status=str(op.GetStatus()), trial=trial,
                                  valid=material.valid_path(op))
        require(row['valid'] and op.Name == info['labels'][key] and trial == 'REVIEW',
                '名称、试算属性或刀路状态不符 ' + key)
        lengths = dict(length=op.GetToolpathCuttingLength(), total_length=op.GetToolpathLength(),
                       expected_length=ev['length'])
        require(all(math.isfinite(v) and v > 0 for v in lengths.values()), '路径长度无效 ' + key)
        row.update(lengths)
        try:
            minutes = float(op.GetToolpathTime())
            row['nx_minutes'] = minutes if math.isfinite(minutes) and minutes > 0 else None
        except Exception:
            row['nx_minutes'] = None
        cutter = op.GetParent(view.MachineTool)
        uid = process.attr(cutter, 'XC_TOOL_SOURCE_ID')
        row.update(tool_id=uid, tool=cutter.Name)
        require(uid == ev['tool'], '刀具绑定变化 ' + key)
        if uid not in seen:
            number = check_tool(part, cutter, tools[uid])
            require(number not in numbers, '刀号重复 ' + str(number))
            numbers[number] = uid
            seen[uid] = (cutter.Tag, number)
        require(cutter.Tag == seen[uid][0], '同一来源关联多个刀具对象 ' + key)
        row['number'] = seen[uid][1]
        b = setup.CAMOperationCollection.CreateBuilder(op)
        try:
            row['builder'] = type(b).__name__
            if csv_refs:
                require(row['builder']==ev['builder'], '独立模板构建器变化 '+key)
            else:
                require(row['builder'] == ev['native_builder'] == process.attr(op, 'XC_PARAMETRIC_BUILDER'),
                        '参数化工序构建器变化 ' + key)
            if key in trials:
                import complex_cam as cc
                import WorkbenchMicroTrial as micro
                rec = trials[key]
                require(rec['tool_id'] == uid, '微刀预检身份不一致 ' + key)
                cfg = dict(spindle_rpm=rec['rpm'], cut_feed=rec['feed'], approach_feed=rec['approach_feed'],
                           retract_feed=rec['retract_feed'], depth_per_cut=rec['stepdown'], stepover=rec['stepover'])
                micro.verify(b, nx.CAM, cc, cfg, 'rough' if rec['subtype'] == 'CAVITY_MILL' else 'steep_finish')
                row['micro_verified'] = True
        finally:
            b.Destroy()
    details['tools'] = len(seen)
    details['length_changes'] = [k for k, v in checked.items()
                                 if not abs(v['length'] - v['expected_length']) < 1.e-4]
    return ops


def compare_cls(setup, nx, ops, target, reference, result):
    require(not target.exists(), '刀位输出已存在')
    setup.OutputClsf(ops, 'CLSF_STANDARD', str(target), nx.CAM.CAMSetup.OutputUnits.Metric)
    # NX 2412 CAM_CAMObject.hxx StatusComplete = path output,
    # StatusRepost = freshly regenerated, output pending. Compare like phases.
    # Keep the pre-output state from snapshot and never set a status manually.
    for key, op in zip(result['order'], ops):
        status=str(op.GetStatus())
        result['checks'][key]['after_clsf']=status
        require(status.split('.')[-1] in ('0','Complete') and op.AskPathExists(),
                'CLSF 导出后工序未处于已输出状态 '+key)
    data = target.read_bytes()
    result.update(clsf_sha256=sha(target), clsf_equal=data == reference)
    if data != reference:
        offset = next((i for i, (a, b) in enumerate(zip(data, reference)) if a != b),
                      min(len(data), len(reference)))
        result.update(first_byte_difference=offset, observed_bytes=len(data), expected_bytes=len(reference))


def regenerate(part, nx, batch, ops, state, result, flush):
    import WorkbenchMaterial as material
    setup = part.CAMSetup
    # Recreate the intermediate IPW at the same boundary and precision used
    # for the original schedule. PORT has a multi-operation first pass.
    initial = load(batch/'original'/'material.json')
    first = state['original_operations']
    require(first and first == state['operations'][:len(first)]
            and [r['name'] for r in initial['operations']] == first
            and initial['status'] == 'MESH_GENERATED' and initial['production_release'] is False
            and initial['mesh']['file_sha256'] == state['original']['mesh']['file_sha256'],
            '缺少可复现的原始 IPW 顺序或精度')
    profile = result['ipw_profile'] = initial['profile']
    result['ipw_after'] = first[-1]
    # A saved faceted body's display name is not evidence of cache ownership.
    # Only reset derived operation IPWs in this verified private copy.
    result['discarded_ipw'] = []
    boundaries = {len(first): profile}
    if has_channel_rough(state):
        import WorkbenchDatum as datum
        # Reuse the workbench's validated facing and roughing boundaries.
        checked = datum._read_recalculation(batch)
        require(checked['state'] == state and len(checked['checkpoint']) == 2
                and checked['checkpoint'][0] == (len(first), profile), '流道分刀重算的原始材料分界不符')
        boundaries = dict(checked['checkpoint'])
    setup.Delete3dWorkpieces(ops)
    setup.DeleteToolPath(ops)
    require(all(not op.AskPathExists() for op in ops), '旧刀路未清空')
    result['deleted'] = len(ops)
    _, preferences = material._runtime()
    for i, op in enumerate(ops, 1):
        result['active'] = op.Name
        flush()
        setup.GenerateToolPath([op])
        require(material.valid_path(op), '参数化重算失败 ' + op.Name)
        if i in boundaries and i < len(ops):
            with preferences(dict(execution=dict(numerical_profile=boundaries[i]))) as used:
                material.require_ipw_preferences(used, boundaries[i], restored=False)
                setup.Delete3dWorkpieces(ops[:i])
                for previous in ops[:i]:
                    can, reason = previous.CanGenerateIpw()
                    require(can, '无法重建中间 IPW ' + previous.Name + ' ' + str(reason))
                    previous.GenerateIpw(True, True)
                    require(material.valid_path(previous), '中间 IPW 生成后刀路失效 '+previous.Name)
            material.require_ipw_preferences(used, boundaries[i], restored=True)
            result['ipw_rebuilt'] = i
    del result['active']


def density_profiles(baseline, isolated=None):
    requested = (isolated,) if isolated is not None else ('repeat', 'refine3200')
    for name in requested:
        profile = deepcopy(baseline)
        if name != 'repeat':
            count, refine = CONTROLS[name]
            profile['ipw'].update(model_refinement=refine, chordal_tolerance_mm=.0008, needle_count=count)
            require(profile != baseline, '对照配置与基准相同')
        yield name, profile


def check_scans(folder, phase, base, mesh, points):
    """Bind each signed probe to the unmodified export. Never use split or patched counts."""
    import WorkbenchP4Audit as audit
    import WorkbenchRecut as rest
    require(load(folder/phase/'comparison.json') == base and base['offset_mm'] == .18,
            '主档测点原始记录或偏移不同')
    scans = (base, rest.fine(folder, phase, base))
    for scan in scans:
        edges = scan['boundary_or_nonmanifold_edges']
        require(scan['mesh_sha256'] == mesh['file_sha256'] and scan['triangles'] == mesh['triangles']
                and scan['method'] == 'NX trimmed face normal probes vs VTK parity on native IPW'
                and scan['quality_pass'] is False and type(edges) is int and edges >= 0
                and all(type(scan[k]) is int for k in ('triangles', 'face_count', 'sample_count', 'stock', 'missing'))
                and all(type(v['count']) is int for v in scan['faces'].values()),
                '两档复查网格、测量方法或原始计数不符')
        audit.probe_delta(scan, scan, points)
    return scans


def has_channel_rough(state):
    import WorkbenchIndexedEntry as entry
    job = state.get('multiside') or {}
    return ('channel_pair' in job or 'channel_rough_operations' in state or 'channel_rough' in state
            or job.get('strategy') == 'channel' and bool(set(entry.CHANNEL).intersection(state['operations'])))


def density_source(batch, report):
    """Bind original material receipts before entering NX, including both channel boundaries."""
    import WorkbenchMaterial as material
    hashes = report['inputs']
    def bind(rel):
        value = sha(batch/rel)
        require(hashes.setdefault(rel, value) == value, '已记录的原始文件发生变化 '+rel)
        return value

    for rel in ('stages.json', 'named.cls', 'plan.json', 'samples.json'):
        bind(rel)
    state = load(batch/'stages.json')
    phase = state['final_verification']
    names = state['operations']
    require(phase in ('cleanup', 'original') and state.get('multiside') and names == report['operations'],
            '需要有最终原生网格的多面工序')
    stages = ['original']
    if has_channel_rough(state):
        import WorkbenchChannelProof as channel
        channel.check_chain(state, load(batch/'parameters.json'))
        stages.append('channel_rough')
    if phase != 'original':
        stages.append(phase)
    for stage in stages:
        bind(stage+'/material.json')
        record = load(batch/stage/'material.json')
        entry = state[stage]
        prefix = names if stage == phase else state[stage+'_operations']
        # Mirror the original multiside recipe in WorkbenchP4.verify, never
        # take a self-consistent but changed receipt as the requested profile.
        expected = material.multiside_initial_profile()
        if stage == 'cleanup':
            if state['multiside'].get('strategy') == 'opposed':
                expected['ipw'].update(needle_count=3400, chordal_tolerance_mm=.00095)
            else:
                expected['ipw']['needle_count'] = 4000
        material.require_replay(record, expected, prefix)
        mesh = record['mesh']
        require(prefix == names[:len(prefix)] and entry['operations'] == len(prefix)
                and entry['status'] == 'MESH_GENERATED' and entry['mesh'] == mesh
                and mesh['file_sha256'] == bind(stage+'/final_ipw.json')
                and mesh['serialized_bytes'] == (batch/stage/'final_ipw.json').stat().st_size,
                '原始在制品、工序顺序或材料回执不符 '+stage)
    primary = bind(phase+'/comparison.json')
    fine = bind(phase+'/fine.json')
    if 'stock_steps' in state:
        trace = state['stock_steps']
        require(trace.get('samples_sha256') == hashes['samples.json'] and trace.get('checkpoints')
                and trace['checkpoints'][-1] == dict(after=len(names), triangles=mesh['triangles'],
                    volume_mm3=mesh['volume_mm3'], mesh_sha256=mesh['file_sha256'],
                    primary_sha256=primary, fine_sha256=fine), '工序边界的测点或最终两档原始记录不一致')
    points = load(batch/'samples.json')
    analysis = load(batch/'plan.json')['analysis']
    require(len(analysis['faces']) == len(points) and {str(f['tag']) for f in analysis['faces']} == set(points)
            and all(len(p) == 6 and all(type(x) in (float, int) and math.isfinite(x) for x in p)
                    and abs(math.hypot(*p[3:])-1.) < .0001 for face in points.values() for p in face),
            '成品面与测点集合不符')
    saved = check_scans(batch, phase, state[phase]['residual'], record['mesh'], points)
    return state, record, points, saved, dict(bounds=analysis['bounds'], planar_probe=True)


def _same_fingerprints(first, second):
    """Signal reuse on any available match, even if the other digests differ."""
    matches = []
    for key in ('file_sha256','triangle_sha256','triangle_multiset_sha256'):
        x, y = (item.get(key) if key == 'triangle_multiset_sha256' else item['mesh'][key]
                for item in (first, second))
        if key == 'triangle_multiset_sha256' and (x is None or y is None):
            continue
        require(all(isinstance(v,str) and re.fullmatch('[a-fA-F0-9]{64}', v) for v in (x,y)), '网格摘要无效')
        if x.lower() == y.lower():
            matches.append(key)
    return matches


def capture_steps(timing):
    require(timing in ('before_chain','after_chain'), '未知的 IPW 检查工序创建时机')
    middle = ['checkpoint_created','chain_generated']
    if timing == 'after_chain':
        middle.reverse()
    return ['precision_active','cache_cleared',*middle,'body_acquired','mesh_exported',
            'preferences_restored','checkpoint_removed','body_released','paths_verified']


def density_check(part, nx, ops, batch, out, report, flush, *, source=None, isolated=None,
                  reverse=False, late_checkpoint=False):
    """Compare raw material from exactly the saved paths, independent of VTK cleanup."""
    import WorkbenchIpwEdges as edges
    import WorkbenchMaterial as material
    import WorkbenchP4 as p4
    import WorkbenchRecut as rest
    import WorkbenchPassages as ports
    state, prior, points, saved, ctx = source or density_source(batch, report)
    shutil.copyfile(batch/'samples.json', out/'samples.json')
    require(sha(out/'samples.json') == report['inputs']['samples.json'], '原始测点文件已改变')
    ref = (batch/'named.cls').read_bytes()
    require(hashlib.sha256(ref).hexdigest() == report['inputs']['named.cls'], '原始刀位已改变')
    schedule = list(density_profiles(prior['profile'], isolated))
    if reverse:
        schedule.reverse()
    report['density_order'] = [name for name,_ in schedule]
    report['checkpoint_timing'] = 'after_chain' if late_checkpoint else 'before_chain'
    sessions = report['density'] = {}
    for name, profile in schedule:
        data = sessions[name] = dict(profile=profile, quality_pass=False, flags=True, lifecycle=[])
        flush()
        run = material.run(part, part.CAMSetup, ops, nx, nx.Session.GetSession(), out/name,
                           profile=profile, replay_only=True, journal_events=data['lifecycle'],
                           late_checkpoint=late_checkpoint)
        receipt = out/name/'material.json'
        data.update(material_sha256=sha(receipt), cache_reset=run['cache_reset'],
                    preferences=run.get('preferences'), checkpoint_removed=run['checkpoint_removed'],
                    mesh=run.get('mesh'))
        flush()
        require(load(receipt) == run and run['status'] == 'MESH_GENERATED',
                'IPW 重建或回执核对失败 ' + str(run.get('error',run.get('cleanup_error',''))))
        material.require_replay(run, profile, [op.Name for op in ops])
        require(data['lifecycle'] == capture_steps(report['checkpoint_timing']),
                '临时对象读取、释放或刀路复核顺序不符')
        require([v['tag'] for v in run['operations']] == [int(op.Tag) for op in ops], 'IPW 工序身份变化')
        cls = out/(name+'.cls')
        part.CAMSetup.OutputClsf(ops, 'CLSF_STANDARD', str(cls), nx.CAM.CAMSetup.OutputUnits.Metric)
        mesh = run['mesh']
        data.update(cls_sha256=sha(cls), cls_equal=cls.read_bytes()==ref,
                    same_mesh=all(mesh[k] == prior['mesh'][k] for k in
                                  ('file_sha256', 'triangle_sha256', 'triangles', 'serialized_bytes', 'volume_mm3')),
                    delta_mm3=mesh['volume_mm3']-prior['mesh']['volume_mm3'])
        flush()
        require(data['cls_equal'], 'IPW 重建改变刀位文件，不能比较')
        multiset = hashlib.sha256()
        raw = data['raw_topology'] = edges.raw_topology(
            out/name/'final_ipw.json', mesh, multiset=multiset, locate=True)
        data['triangle_multiset_sha256'] = multiset.hexdigest()
        data['same_as_saved'] = _same_fingerprints(data, prior)
        # A re-ordered copy has the same triangle count but can escape both
        # ordered hashes. Only this ambiguous case needs a second stream.
        if (name != 'repeat' and not data['same_as_saved']
                and mesh['triangles'] == prior['mesh']['triangles']):
            saved_digest = hashlib.sha256()
            edges.raw_topology(batch/state['final_verification']/'final_ipw.json', prior['mesh'],
                               multiset=saved_digest)
            data['saved_triangle_multiset_sha256'] = saved_digest.hexdigest()
            if saved_digest.digest() == multiset.digest():
                data['same_as_saved'].append('triangle_multiset_sha256')
        for prev, earlier in sessions.items():
            if prev != name and _same_fingerprints(data, earlier):
                data['flags'] = earlier['flags'] = True
                data['duplicate_of'] = prev
        flush()
        state[name] = run
        p4.inspect_stock(out, ctx, name, run)
        scans = check_scans(out, name, run['residual'], mesh, points)
        data['probes'] = [{k:v for k,v in scan.items() if k!='faces'} for scan in scans]
        flush()
        data['passages'] = ports.verify(out, name, state)
        require(sha(out/'samples.json') == report['inputs']['samples.json']
                and sha(receipt) == data['material_sha256']
                and sha(out/name/'final_ipw.json') == mesh['file_sha256'], '检查期间原始网格、回执或测点已改变')
        require(data['passages'] and [v['feature_id'] for v in data['passages']] ==
                [v['feature_id'] for v in state['passages']], '贯通复查范围不一致')
        data['flags'] = (any(v['passed'] is not True for v in data['passages'])
                         or any(q['stock'] or q['missing'] or q['boundary_or_nonmanifold_edges'] for q in scans)
                         or any(raw[k] for k in ('repeated_vertices', 'collinear_triangles', 'loop_occurrences',
                                                 'boundary_edges', 'nonmanifold_edges', 'winding_conflicts'))
                         or 'duplicate_of' in data or (name != 'repeat' and bool(data['same_as_saved']))
                         or (name == 'repeat' and (not data['same_mesh'] or scans != saved)))
        flush()
    if isolated is None:
        rest.require_distinct(sessions)
    require(not any(d['flags'] for d in sessions.values()), '原生 IPW 网格、同档一致性或材料检查发现异常')


def verify(root, prt, batch, out, recalc, via_workbench=False, pair=None, density=False, isolated=None,
           reverse=False, late_checkpoint=False):
    report = dict(passed=False, production_release=False, regenerate_requested=recalc,
                  scope='NX trial order, labels, stations, tool parameters, builder identity, path status, length and exact CLSF')

    def flush():
        temp = out/'report.tmp'
        temp.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2), 'utf8')
        temp.replace(out/'report.json')

    copy = out/'input'/prt.name
    try:
        dist = root/'dist'/'v0523'
        require((dist/'WorkbenchStations.py').is_file() and (root/'runtime'/'xc').is_dir(),
                '需要完整独立安装根目录')
        sys.path[:0] = [str(dist), str(root/'runtime'/'xc')]
        import NXOpen as nx, NXOpen.CAM, NXOpen.UF, NXOpen.Layer
        import WorkbenchPaths as paths
        require(paths.ROOT.resolve() == root, 'NX 加载的运行库并非指定安装目录')
        session = nx.Session.GetSession()
        require(session.IsBatch and session.Parts.Work is None and session.Parts.Display is None,
                '请使用全新空白 NX 批处理会话')
        require(prt.suffix.lower() == '.prt' and prt.is_file(), '需要已保存的试件副本')
        report['source_sha256'] = sha(prt)
        refs = references(batch, report, via_workbench)
        reference = (batch/'named.cls').read_bytes()
        if recalc:
            report['inputs']['original/material.json'] = sha(batch/'original'/'material.json')
        if density:
            density_inputs = density_source(batch, report)
            if isolated is not None:
                report['isolated_profile'] = True
                report['scope'] += ' + one diagnostic IPW only ('+isolated+'), no two-grid acceptance'
            else:
                report['scope'] += ' + two native IPW resolutions, no dimensional release'
        copy.parent.mkdir()
        shutil.copyfile(prt, copy)
        require(sha(copy) == report['source_sha256'], '试件副本与输入文件不同')
        flush()
        report['copy_closed'] = False
        part, load_status = session.Parts.OpenBaseDisplay(str(copy))
        try:
            load_status.Dispose()
            require(Path(part.FullPath).resolve() == copy and part.Tag == session.Parts.Work.Tag
                    and part.PartUnits == nx.BasePart.Units.Millimeters, '试件路径、单位或工作部件不符')
            if not session.IsCamSessionInitialized():
                session.CreateCamSession()
            before = report['reopened'] = {}
            ops = snapshot(part, nx, refs, before)
            compare_cls(part.CAMSetup, nx, ops, out/'reopened.cls', reference, before)
            require(before['clsf_equal'] and not before['length_changes'], '重开刀位或切削长度变化')
            before['passed'] = True
            flush()
            if recalc:
                after = report['regenerated'] = {}
                if via_workbench:
                    import WorkbenchDatum as datum
                    after['entry']='WorkbenchDatum.recalculate'
                    flush()
                    if pair:
                        import WorkbenchNcmPair as witnesses
                        bound=witnesses.load(pair,part,datum._read_recalculation(batch))
                        report['paired_fields']=bound['changes']
                        report['pair_files']={k:sha(pair/k) for k in ('ui.json','batch.json')}
                        flush()
                    source,count=datum.recalculate(part,nx,batch_directory=batch,ncm_pair=pair)
                    if pair:
                        require(all(sha(pair/k)==v for k,v in report['pair_files'].items()),'双模式记录变化')
                    require(count==len(ops),'工作台重算工序数与原始回执不符')
                    after.update(source_group=source, count=count)
                else:
                    regenerate(part, nx, batch, ops, refs[1], after, flush)
                ops = snapshot(part, nx, refs, after)
                compare_cls(part.CAMSetup, nx, ops, out/'regenerated.cls', reference, after)
                old = before['checks']
                rows = after['checks']
                after['before_output_changes'] = [k for k in old if old[k]['status'] != rows[k]['status']]
                after['status_changes'] = [k for k in old if old[k]['after_clsf'] != rows[k]['after_clsf']
                    or (old[k]['status'] != rows[k]['status'] and not (
                        old[k]['status'].split('.')[-1] in ('0','Complete') and
                        rows[k]['status'].split('.')[-1] in ('1','Repost')))]
                after['length_changes_vs_reopen'] = [
                    k for k in old if any(not math.isclose(old[k][field], rows[k][field], rel_tol=0., abs_tol=1.e-4)
                                         for field in ('length', 'total_length'))]
                require(after['clsf_equal'] and not after['status_changes'] and not after['length_changes']
                        and not after['length_changes_vs_reopen'], '重算后刀位、状态或长度变化')
                after['passed'] = True
            if density:
                report['scope'] += ' after regeneration' if recalc else ' on reopen, no path regeneration'
                # The native IPW export and NX probe points share work-part coordinates.
                # This is not the local, per-operation CLSF MSYS.
                report['ipw_frame'] = dict(basis='work_part_absolute', units='mm', part_sha256=report['source_sha256'])
                density_check(part, nx, ops, batch, out, report, flush, source=density_inputs, isolated=isolated,
                              reverse=reverse, late_checkpoint=late_checkpoint)
        finally:
            part.Close(nx.BasePart.CloseWholeTree.FalseValue, nx.BasePart.CloseModified.CloseModified, None)
            report['copy_closed'] = session.Parts.Work is None and session.Parts.Display is None
            require(report['copy_closed'], '试件副本关闭后工作或显示部件未清空')
        report['passed'] = isolated is None and not reverse and not late_checkpoint
    except Exception:
        report['error'] = traceback.format_exc()
    finally:
        try:
            report['input_unchanged'] = prt.is_file() and sha(prt) == report.get('source_sha256')
            report['copy_unchanged'] = copy.is_file() and sha(copy) == report.get('source_sha256')
            report['receipts_unchanged'] = bool(report.get('inputs')) and all(
                sha(batch/p) == digest for p, digest in report['inputs'].items())
            if not all(report[k] for k in ('input_unchanged', 'copy_unchanged', 'receipts_unchanged')):
                report['passed'] = False
        except Exception:
            report.update(passed=False, integrity_error=traceback.format_exc())
        flush()
    # Alternate ordering and isolated acquisition are controls only.
    require(report['passed'] or ((isolated is not None or reverse) and 'error' not in report and 'integrity_error' not in report
            and all(report[k] for k in ('input_unchanged','copy_unchanged','receipts_unchanged'))),
            '重开验证未通过，请查看 report.json')


def replay_options(args):
    mode = args[0] if args else None
    paired = mode in ('paired', 'paired-density', 'paired-only')
    isolated = mode in ('reopen-only', 'workbench-only', 'paired-only')
    extra = {}
    if args[-1:] == ['reverse-order'] and mode in ('reopen-density','workbench-density','paired-density'):
        args, extra = args[:-1], dict(reverse=True)
    elif args[-1:] == ['late-checkpoint'] and isolated:
        args, extra = args[:-1], dict(late_checkpoint=True)
    require(mode in (None, 'regenerate', 'density', 'reopen-density', 'workbench', 'workbench-density',
                     'paired', 'paired-density', 'reopen-only', 'workbench-only', 'paired-only')
            and len(args) == int(mode is not None)+int(paired)+int(isolated)
            and (not isolated or args[-1] in ('repeat', *CONTROLS)),
            '重开参数不符。单档用 reopen-only PROFILE、workbench-only PROFILE 或 paired-only WITNESS_DIR PROFILE')
    return dict(recalc=mode not in (None, 'reopen-density', 'reopen-only'),
                via_workbench=mode not in (None, 'regenerate', 'density'),
                pair=Path(args[1]).resolve(strict=True) if paired else None,
                density=isolated or mode in ('reopen-density', 'density', 'workbench-density', 'paired-density'),
                isolated=args[-1] if isolated else None, **extra)


def compare_density(left, right, name, other_name=None):
    """Read two summaries only. An equal hash is a repeatability observation, never a pass."""
    require(left['source_sha256'] == right['source_sha256'] and re.fullmatch('[a-f0-9]{64}', left['source_sha256'])
            and left['operations'] == right['operations'] and left['operations']
            and left['stations'] == right['stations'] and left['strategy'] == right['strategy'],
            '工程、装夹或工序范围不同，不能比较')
    a, b = left['inputs'], right['inputs']
    common = set(a).intersection(b)
    require({'current.json','stages.json','parameters.json','named.cls','samples.json'} <= common
            and any({phase+'/material.json',phase+'/final_ipw.json'} <= common for phase in ('original','cleanup'))
            and all(a[k] == b[k] and re.fullmatch('[a-f0-9]{64}', a[k]) for k in common),
            '原始工艺、测点、刀位或基准网格不一致')
    rows = []
    for report, key in ((left,name), (right,other_name or name)):
        row = report['density'][key]
        if 'density_order' in report:
            require(report.get('copy_closed') is True, '未确认关闭试件副本')
            require(report['density_order'][:len(report['density'])] == list(report['density'])
                    and row.get('lifecycle') == capture_steps(report['checkpoint_timing']),
                    '未核实的重放顺序或临时对象释放')
        elif 'copy_closed' in report:
            require(report['copy_closed'] is True, '未确认关闭试件副本')
        require(report['production_release'] is False and row['quality_pass'] is False
                and all(report[k] is True for k in ('input_unchanged','copy_unchanged','receipts_unchanged'))
                and report['reopened']['passed'] is True and report['reopened']['clsf_sha256'] == a['named.cls']
                and (report['regenerate_requested'] is False or (report['regenerate_requested'] is True
                    and report['regenerated']['passed'] is True and report['regenerated']['clsf_sha256'] == a['named.cls']))
                and row['cls_equal'] is True and row['cls_sha256'] == a['named.cls'],
                '未确认重开、重算或刀位一致性')
        mesh = row['mesh']
        require(all(re.fullmatch('[a-fA-F0-9]{64}',mesh[k]) for k in ('triangle_sha256','file_sha256'))
                and [q['offset_mm'] for q in row['probes']] == [.18,.06]
                and all(q['mesh_sha256'] == mesh['file_sha256'] and q['triangles'] == mesh['triangles']
                        for q in row['probes']), '网格与两档测点摘要缺失或不一致')
        rows.append(row)
    x, y = rows
    if not other_name or other_name == name:
        require(x['profile'] == y['profile'], '请求精度不同，不能按同档比较')
    messages = ['同档请求' if x['profile'] == y['profile'] else '不同精度请求，仅对照指纹和观测值']
    for label, row, report in zip(('A','B'), rows, (left,right)):
        counts = [q['boundary_or_nonmanifold_edges'] for q in row['probes']]
        messages.append('%s 三角片 %d，原始异常边 %d / %d，检查标记 %s' %
                        (label, row['mesh']['triangles'], *counts, row['flags']))
        raw = row.get('raw_topology')
        if raw:
            messages.append('%s 原生边界 %d，非流形 %d，重复顶点三角片 %d，共线三角片 %d，方向冲突 %d' %
                            (label, raw['boundary_edges'], raw['nonmanifold_edges'], raw['repeated_vertices'],
                             raw['collinear_triangles'], raw['winding_conflicts']))
            if 'nonmanifold_examples_mm' in raw and 'repeated_examples_mm' in raw:
                segments = {frozenset(map(tuple,c['points'])) for c in raw['repeated_examples_mm']}
                shared = sum(frozenset(map(tuple,e['points'])) in segments for e in raw['nonmanifold_examples_mm'])
                messages.append('%s 非流形边样例 %d/%d，重复顶点片样例 %d/%d，两端点完全重合的边 %d' %
                                (label, len(raw['nonmanifold_examples_mm']), raw['nonmanifold_edges'],
                                 len(raw['repeated_examples_mm']), raw['repeated_vertices'], shared))
            elif raw['nonmanifold_edges'] or raw['repeated_vertices']:
                messages.append(label+' 非流形边或重复顶点片位置缺记录，待核')
        messages.append('%s %s，顺序 %s，检查工序时机 %s，关闭副本 %s' %
                        (label, '重算' if report['regenerate_requested'] else '重开',
                         report.get('density_order','待核'),report.get('checkpoint_timing','待核'),
                         report.get('copy_closed','待核')))
    for key, label in [('file_sha256','网格文件'), ('triangle_sha256','有序坐标')]:
        messages.append(label+'摘要'+('相同' if x['mesh'][key].lower() == y['mesh'][key].lower() else '不同'))
    matches = _same_fingerprints(x,y)
    if matches:
        messages.append('指纹复用，不能重复计数 · '+', '.join(matches))
    if any('triangle_multiset_sha256' not in row for row in rows):
        messages.append('三角片无序摘要缺记录，待核')
    elif 'triangle_multiset_sha256' not in matches:
        messages.append('三角片无序摘要不同')
    messages.append('B 减 A 的网格体积差 %.12g mm³' % (y['mesh']['volume_mm3']-x['mesh']['volume_mm3']))
    for key, label in [('preferences','精度回读及恢复'), ('cache_reset','缓存清理'),
                       ('checkpoint_removed','临时工序清理'), ('lifecycle','读取和释放顺序'),
                       ('raw_topology','原始拓扑统计')]:
        if any(row.get(key) is None for row in rows):
            messages.append(label+'缺记录，待核')
        else:
            messages.append(label+'记录'+('相同' if x[key] == y[key] else '不同'))
    return messages + ['仅比较报告，未重读网格或判定验收。']


def main(args):
    if args[:1] in (['locate-density'], ['compare-locations']):
        # Offline only. The sibling helper never imports NX or opens an IPW.
        import IpwLocations
        result = IpwLocations.diagnose(args, compare_density)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return
    if args[:1] == ['compare-density']:
        require(len(args) in (4,5) and all(Path(p).name == 'report.json' for p in args[1:3]),
                'compare-density A/report.json B/report.json PROFILE [PROFILE_B]')
        print('\n'.join(compare_density(load(Path(args[1])), load(Path(args[2])), *args[3:])))
        return
    require(len(args) >= 4, 'INSTALL COPY.prt BATCH NEW_OUT [MODE ...]')
    options = replay_options(args[4:])
    paths = [Path(p).resolve() for p in args[:4]]
    paths[-1].mkdir(parents=True, exist_ok=False)
    verify(*paths, **options)


if __name__ == '__main__':
    main(sys.argv[1:])
