"""Bind one ordinary R15 generation to a fresh, read-only bore probe. No sync entry or NX calls."""
import argparse
import json
import os
from pathlib import Path
import re

import prepare_bore_baseline as staging
import verify_bore_baseline as baseline
import verify_bore_trial_inputs as trial
import WorkbenchRecut as recut
from verify_trial_parameters import _diagnostic, _read, _require, _same, _sha

_NAMES = baseline._NAMES
_PHASES = (('original', 'before', _NAMES[:3]), ('cleanup', 'after', _NAMES))
_TRIAL = ('bore_feed', 'bore_diagnostic', 'probe_batch', 'probe_sha256', 'trial_report', 'sealed_sha256')


def _clean(value):
    """The ordinary reports must not contain an inactive or nested diagnostic either."""
    if type(value) is dict:
        for k, child in value.items():
            _require(not k.casefold().startswith(_TRIAL)
                     and not (k.casefold() == 'mode' and child in ('probe', 'sync')),
                     '普通回执混入试验字段 '+k)
            _clean(child)
    elif type(value) is list:
        for child in value:
            _clean(child)


def _case(root, kit, manifest):
    _require(re.fullmatch(r'B[0-9]{2,3}', kit) and int(kit[1:]) >= 12, '旧版本不可作为新普通批')
    _sha(manifest, '独立安装清单')
    _require(root.parent.name == 'runs' and root.name != staging.B03.batch and
             re.fullmatch(r'[0-9]+_'+re.escape(staging.B03.key), root.name), '需另一同版本普通单件')
    request, _ = _diagnostic(root/'input.json')
    raw = staging._pinned(root/'suite.json', staging.B03.suite_sha256)
    case, _ = staging._case(raw, staging.B03)
    _clean(request)
    _require(Path(request['argv'][3]) == root.parents[1]/'kits'/kit and request['manifest'] == manifest,
             '普通批安装路径或清单不符')
    return case


def _bound(result, case, kit, snapshot, manifest, inputs, generated, history):
    _require(result['state'] == 'ordinary_history_only' and result['usable_as_r10_history'] is True
             and result['usable_as_probe'] is result['production_release'] is result['sync_authorized'] is False,
             'R15 独立测后复核未完成 · '+str(result.get('reason', result['state'])))
    frozen, actual, gen = result['frozen'], result['r10'], result['generated']
    _same(frozen['kit'], kit, 'R15 安装版本')
    _same(frozen['snapshot_sha256'], snapshot, 'R15 冻结快照')
    _same(frozen['manifest'], manifest, 'R15 安装清单')
    _same(result['inputs_sha256'], inputs, '普通测前摘要')
    _same(gen['generated_sha256'], generated, '普通生成摘要')
    _same(actual['evidence_sha256'], history, '新历史摘要')
    _require(history != staging.B03.history_sha256 and actual['usable_as_probe'] is False
             and actual['key'] == case['key'] and actual['sources']['case_sha256'] == trial.bore.digest(case),
             '不能借用旧历史、已有对照或其他试件')
    _same(actual['route'], result['expected_route'], '普通孔铣排程')
    _same([r['name'] for r in actual['rows']], _NAMES, '普通四道')
    _same(gen['links']['operations'], _NAMES, '实际关联四道')
    _same(gen['links']['parent'], _NAMES[2], '实际精修父项')
    _same(gen['links']['original_lines'], actual['stage_lines'], '关联原表行')
    _require(gen['standard_files'] == 6 and gen['replay_files'] == 28, '普通刀位或回放不完整')
    for k in ('implementation_sha256', 'manifest', 'script'):
        _same(actual['sources'][k], frozen[k], '实际生成来源 '+k)


def _positive(n):
    return type(n) is int and n > 0


def _grade(parameters, plan):
    rows = parameters['operations']
    _same([r['id'] for r in rows], _NAMES, '材料记录与四道工序')
    grades = [r['record']['material'] for r in rows]
    _require(all(type(v) is str and v == v.strip() for v in grades) and len(set(grades)) == 1,
             '工件材料记录不全或不一致')
    context = plan['process_lookup']['context']
    if 'material' in context:
        _same(context['material'], grades[0], '工件材料与工艺上下文')
    # Empty matches only an explicitly empty observation, never a confirmed grade.
    return dict(recorded_grade=grades[0] or None, grade_pending=not grades[0], grade_verified=False)


def _check_grades(docs):
    grade = _grade(docs['parameters'], docs['plan'])
    for phase in ('preflight', 'prepath'):
        for item in docs[phase]['items']:
            row = item['record']
            if 'material' in row:
                _same(row['material'], grade['recorded_grade'] or '', phase+' 工件材料 '+row['name'])
    return grade


def _pass(folder, phase, names, docs, material, scans):
    state, plan = docs['stages'], docs['plan']
    record, current = state[phase], docs['current']
    place = folder/phase
    mesh = record['mesh']
    _require(material['schema'] == 'xcwb.material_removal/1.0'
             and material['status'] == record['status'] == 'MESH_GENERATED'
             and material['production_release'] is material['part_saved'] is False
             and material['checkpoint_removed'] is material['preferences']['restored'] is True
             and material['cache_reset']['status'] == 'CLEARED' and material['cache_reset']['paths_unchanged'] is True,
             '材料去除回执未闭合 '+phase)
    _same(material['preferences']['profile'], material['profile']['ipw'], '材料偏好与配置 '+phase)
    _require(Path(material['part']) == folder.parents[2]/'P4_TEST.prt'
             and Path(material['receipt_path']) == place/'material.json'
             and Path(mesh['path']) == place/'final_ipw.json' and _positive(current['part_tag'])
             and material['part_tag'] == current['part_tag'] == plan['analysis']['part_tag'],
             '材料、工件或网格跨批次 '+phase)
    _same(material['mesh'], mesh, '材料网格 '+phase)
    _require(mesh['native_name'] == 'XCWB_FINAL_IPW_'+phase.upper() and _positive(mesh['native_tag'])
             and _positive(mesh['triangles']) and _positive(mesh['serialized_bytes'])
             and trial.bore.finite_number(mesh['volume_mm3']) and mesh['volume_mm3'] > 0
             and re.fullmatch('[0-9A-Fa-f]{64}', mesh['triangle_sha256']), '原生网格记录不完整 '+phase)
    ops = material['operations']
    _same([o['name'] for o in ops], names, '材料去除工序次序 '+phase)
    _same(list(record['motion']['operations']), names, '材料运动次序 '+phase)
    tags = [o['tag'] for o in ops]
    _require(all(_positive(t) for t in tags) and len(set(tags)) == len(names)
             and all(o['status'] == 'GENERATED' for o in ops), '材料工序未生成或标识重复 '+phase)
    _same(scans[0], record['residual'], '实际主档采样 '+phase)
    expected = {str(face['tag']) for face in plan['analysis']['faces']}
    counts = []
    for scan in scans:
        _same(scan['mesh_sha256'], mesh['file_sha256'], '采样网格来源 '+phase)
        _same(scan['triangles'], mesh['triangles'], '采样三角形数 '+phase)
        _same(scan['face_count'], len(expected), '采样面数 '+phase)
        _same([scan[k] for k in ('stock', 'missing', 'boundary_or_nonmanifold_edges')], [0, 0, 0], '采样异常 '+phase)
        faces = scan['faces']
        _require(set(faces) == expected and all(_positive(v['count']) and v['stock'] == v['missing'] == []
                                               for v in faces.values()), '采样面不完整 '+phase)
        counts.append({k: v['count'] for k, v in faces.items()})
        _same(scan['sample_count'], sum(counts[-1].values()), '采样点数 '+phase)
        _require(scan['quality_pass'] is False, '采样不能声明质量放行')
    _same(counts[0], counts[1], '双档采样面点数 '+phase)
    return tags


def _materials(folder, docs):
    """Hash IPWs in chunks only. No mesh deserialization or independent collision claim."""
    state = docs['stages']
    wall = trial.finish._source(state)
    _require(trial.finish.closes(state, wall), '三道原表、精修父项或材料关联断开')
    evidence, tags, profiles = {}, {}, []
    for phase, side, names in _PHASES:
        place = folder/phase
        raw = []
        for filename in ('material.json', 'comparison.json', 'fine.json'):
            data, fingerprint = _diagnostic(place/filename)
            _clean(data)
            raw.append(data)
            evidence[phase+'/'+filename] = fingerprint
        material, *scans = raw
        tags[phase] = _pass(folder, phase, names, docs, material, scans)
        profiles.append(material['profile'])
        _same([recut.evidence(q, docs['plan']) for q in scans], state['planar_recut'][side], '双档材料 '+phase)
        ipw = place/'final_ipw.json'
        _same(ipw.stat().st_size, material['mesh']['serialized_bytes'], 'IPW 字节数 '+phase)
        evidence[phase+'/final_ipw.json'] = trial._hash(ipw)
        _same(evidence[phase+'/final_ipw.json'], material['mesh']['file_sha256'], '实际 IPW '+phase)
    _same(tags['original'], tags['cleanup'][:3], '精修前后三道工序标识')
    _same(profiles[0], profiles[1], '精修前后材料配置')
    recut.require_distinct({k: state[k] for k, _, _ in _PHASES})
    child, = state['auxiliary']
    _same(child['parent_clsf_sha256'], wall['clsf_sha256'], '孔侧精修父刀位')
    _same(child['derived_from'], wall['name'], '孔侧精修父工序')
    _same(child['rough_entry'], trial.finish._entry(folder, state), '原始螺旋进刀')
    _same(child['circle'], trial.finish._read(folder, child, wall, state), '孔壁整圆刀位')
    # Check the five reported records against WorkbenchBoreFinish.sections.
    # Do not import the complete mesh or infer a machine tolerance.
    section = child['sections']
    hole = wall['segment']
    radius = hole['diameter']/2
    _require(type(section) is list and len(section) == 5, '缺孔壁五层材料截面')
    for fraction, row in zip((.05, .25, .5, .75, .95), section):
        _same(row['z'], hole['center'][2]-fraction*hole['depth'], '孔壁截面位置')
        _require(_positive(row['intervals']) and row['intervals'] >= 3
                 and trial.bore.finite_number(row['min_radius']) and trial.bore.finite_number(row['max_radius'])
                 and radius-.025 <= row['min_radius'] <= row['max_radius'] <= radius+.025, '孔壁截面记录不符')
    return dict(hashes=evidence, operation_tags=tags, parent=wall['name'], parent_path=wall['clsf_sha256'],
                grade=_grade(docs['parameters'], docs['plan']), sections_reported=len(section),
                sections_recomputed=False, quality_release=False)


def _docs(root, ordinary):
    folder, = (root/'output').glob('*/reports/Current/XC_*')
    baseline._absolute(folder)
    docs = {}
    for name in ('plan', 'stages', 'current', 'preflight', 'prepath', 'preflight_comparison', 'parameters',
                 'coverage', 'current_full/checks'):
        docs[name], _ = _diagnostic(folder/(name+'.json'))
    if ordinary:
        for parent in (root, folder.parents[2], folder):
            for name in ('bore_feed', 'trial_report.json', 'sealed.json', 'advanced.cls', 'after_advanced.cls'):
                _require(not os.path.lexists(parent/name), '普通批次残留试验产物 '+name)
        _clean(docs)
        for path in (root/'review.json', folder.parents[2]/'run.json'):
            _clean(_diagnostic(path)[0])
    links = baseline._links(docs['plan'], docs['stages'], docs['current'], docs['coverage'])
    for phase in ('preflight', 'prepath'):
        rows = docs[phase]['items']
        _same([r['record']['name'] for r in rows], _NAMES, phase+' 四道')
        _require(all(r['conditional'] is False and r['assessment']['errors'] == [] for r in rows),
                 '四道有未执行或错误项')
    material = _materials(folder, docs)
    _same(material['grade'], _check_grades(docs), '四道材料回读')
    return links, material


def _face_observation(plan, coverage, state):
    """Correlate NX session-local face and edge inventories with this one hole, never infer continuity."""
    trace = plan['face_trace']
    analysis, prep = plan['analysis'], plan['face_review']['preparation']
    _require(trace['schema'] == 'xc.face_trace/1' and trace['scope'] == 'NX_session',
             '缺少同一 NX 会话的优化面清单')
    for field in ('part_tag', 'body_tag'):
        _require(_positive(trace[field]) and trace[field] == analysis[field] == coverage[field]
                 == analysis['source_body_face_order'][field], '跨部件或实体的面记录')
    _same(trace['body_tag'], prep['body_tag'], '优化对象')

    def index(rows):
        faces, owners = {}, {}
        for row in rows:
            face, edges = row['tag'], row['edge_tags']
            _require(_positive(face) and face not in faces and type(row['uf_type']) is int
                     and type(edges) is list and all(_positive(e) for e in edges) and len(set(edges)) == len(edges),
                     '面或邻边记录不唯一')
            faces[face] = (row['uf_type'], sorted(edges))
            for e in edges:
                owners.setdefault(e, []).append(face)
        return faces, {e: sorted(ids) for e, ids in owners.items()}

    old, prior = index(trace['before'])
    new, owners = index(trace['optimized'])
    _same(index(analysis['faces']), (new, owners), '优化后与实际分析的拓扑清单')
    _same(sorted(old), sorted(new), '单孔优化前后面号清单')
    _same(sorted(new), sorted(prep['face_tags']), '优化面清单')
    _same(sorted(new), sorted(analysis['source_body_face_order']['face_tags']), '当前实体面清单')
    _same([prep['before'], prep['after']], [len(old), len(new)], '优化前后面数')
    edges = {row['tag']: row for row in analysis['edges']}
    _require(len(edges) == len(analysis['edges']) and all(
        row['body_tag'] == trace['body_tag'] for row in edges.values()), '当前边清单重复或跨实体')
    _same({e: sorted(row['face_tags']) for e, row in edges.items()}, owners, '当前边的邻面')
    changes = [dict(face=t, before_type=old[t][0], after_type=new[t][0],
                    removed_edges=sorted(set(old[t][1])-set(new[t][1])),
                    added_edges=sorted(set(new[t][1])-set(old[t][1]))) for t in sorted(old) if old[t] != new[t]]
    adjacency = [dict(edge=e, before=prior[e], after=owners[e]) for e in sorted(prior.keys() & owners.keys())
                 if prior[e] != owners[e]]
    region, = coverage['regions']
    hole, = analysis['holes']
    wall, = hole['face_tags']
    floor, = hole['bottom_face_tags']
    entry, = hole['entry_face_tags']
    _same(sorted(region['face_tags']), sorted([floor, wall]), '分区孔壁与底面')
    _require(hole['kind'] == 'blind' and hole['through'] is False and old[wall][0] == new[wall][0] == 16
             and old[floor][0] == new[floor][0] == 22 and entry in coverage['reference_face_tags'],
             '原始孔壁或底面类型及入口不符')
    referenced = {}
    for ev in state['csv_frame']['steps']+state['auxiliary']:
        _same(ev['geom_tags'], [wall], '柱面引用 '+ev['name'])
        _same(sorted(ev['hole']['tags']), sorted([floor, wall]), '底面引用 '+ev['name'])
        _same(ev['feature'], region['feature_id'], '区域引用 '+ev['name'])
        referenced[ev['name']] = ev['geom_tags']
    _same(list(referenced), _NAMES, '原始四道实际加工面')
    _same(region['operations'], _NAMES, '区域工序关联')
    _require(region['linked'] is True and region['region_confirmed'] is None,
             '保留原始区域未确认状态，不能由工序关联补证')
    if changes or adjacency:
        _require(prep['changed'] is True and coverage['issues'], '有面变化但覆盖缺少待核记录')
    return dict(scope=trace['scope'], face_counts=[len(old), len(new)], changed=changes,
                shared_edge_owner_changes=adjacency, wall=wall, floor=floor, entry=entry,
                removed_edge_owners=[dict(edge=e, faces=prior[e]) for e in sorted(prior.keys()-owners.keys())],
                current_wall_edges=[dict(edge=e, faces=owners[e], circular=edges[e]['circular']) for e in new[wall][1]],
                referenced_by=referenced, linked=region['linked'], region_confirmed=region['region_confirmed'],
                requires_review=True, geometric_equivalence_verified=False)


def _trace(root):
    folder, = (root/'output').glob('*/reports/Current/XC_*')
    return _face_observation(*(_diagnostic(folder/(name+'.json'))[0] for name in ('plan', 'coverage', 'stages')))


def _probe_case(case, line):
    _clean(case)
    opt = dict(mode='probe', line=line)
    item = dict(case, bore_feed=opt)
    trial._spec([item], case, line, 'probe', None)
    binary = json.dumps([item], ensure_ascii=False, allow_nan=False, indent=2).replace('\n', '\r\n').encode()
    return item, binary, baseline._suite_hash(item)


def _inspect(root, ordinary_input, kit, snapshot, manifest, inputs, generated, history, approval, approval_sha,
             *, inspect_archive=False):
    for name, pin in [('快照', snapshot), ('清单', manifest), ('测前', inputs), ('测后', generated), ('新历史', history)]:
        _sha(pin, name)
    case = _case(root, kit, manifest)
    home = root.parents[1]
    approval = baseline._absolute(approval)
    _require(approval.parent == home and approval.suffix == '.json', '需要控制目录独立 R15 测后回执')
    saved = staging._decode(staging._pinned(approval, approval_sha))
    _bound(saved, case, kit, snapshot, manifest, inputs, generated, history)
    _require(ordinary_input.parent == home/'01' and re.fullmatch(
        'ordinary_'+re.escape(kit+'_'+case['key'])+r'_[0-9]+', ordinary_input.name), '须指定本版本独立普通输入目录')
    source, suite = ordinary_input/'source', ordinary_input/'suite.json'
    result = baseline.verify('after', home/'runs'/staging.B03.batch, kit=kit, source=source, suite=suite,
                             expected_snapshot_sha256=snapshot, expected_reference_sha256=staging.B03.history_sha256,
                             root=root, expected_inputs_sha256=inputs, expected_generated_sha256=generated,
                             inspect_archive=inspect_archive)
    _bound(result, case, kit, snapshot, manifest, inputs, generated, history)
    _same(result, saved, 'R15 实际重核与原始测后回执')
    _same(result['source']['part_sha256'], staging.B03.part_sha256, '普通件来源')
    _same(result['source']['metadata_sha256'], staging.B03.metadata_sha256, '普通入库记录')
    _same(result['suite_sha256'], staging.B03.suite_sha256, '普通单件清单')
    links, material = _docs(root, ordinary=True)
    _same(links, result['generated']['links'], '重新核对普通件父子工序')
    info = result['r10']
    item, raw, sha = _probe_case(case, info['line'])
    binding = dict(ordinary=str(root), source=str(source), snapshot=snapshot, manifest=manifest, inputs=inputs,
                   generated=generated, history=history, route=info['route'], sources=info['sources'],
                   standard=info['standard_paths'], links=links, material=material, probe_suite_sha256=sha,
                   approval_sha256=approval_sha, face_trace=_trace(root))
    return binding, result, item, raw


def _private(home, tag, attempt, item, raw, binding, create):
    _require(_positive(attempt), '需新的正整数 probe 序号')
    # Identical source rows can yield byte-identical probe suites in different
    # versions. Bind the source directory itself to the full ordinary evidence.
    dest = baseline._absolute(home/'01')/('probe_%s_%s_%02d_%s' % (
        tag, item['key'], attempt, trial.bore.digest(binding)))
    source, suite = dest/'source', dest/'suite.json'
    pending = dest/'probe.pending' if create else suite
    filename = item['part']
    _require(re.fullmatch(r'XC_[0-9a-f]{16}\.prt', filename), '只接受入库原件名')
    reference = Path(binding['source'])/filename
    part = source/filename
    if create:
        _require(not os.path.lexists(dest), 'probe 目录已使用', 'destination_unavailable')
        model = staging._pinned(reference, staging.B03.part_sha256)
        meta = staging._pinned(reference.with_suffix('.json'), staging.B03.metadata_sha256)
        dest.mkdir()
        baseline._absolute(dest)
        source.mkdir()
        staging._write_once(part, model, staging.B03.part_sha256)
        staging._write_once(part.with_suffix('.json'), meta, staging.B03.metadata_sha256)
        staging._write_once(pending, raw, binding['probe_suite_sha256'])
    _require(set(dest.iterdir()) == {source, pending} and set(source.iterdir()) == {part, part.with_suffix('.json')},
             'probe 输入目录有其他文件或缺件')
    _require(not part.samefile(reference) and not part.with_suffix('.json').samefile(reference.with_suffix('.json')),
             '普通与 probe 必须为独立副本')
    _require(staging._pinned(pending, binding['probe_suite_sha256']) == raw, 'probe 清单字节不符')
    private = baseline._source(source, item, staging.B03.part_sha256)
    _same(private['metadata_sha256'], staging.B03.metadata_sha256, 'probe 元数据')
    check = baseline.diagnostics.precheck(Path(binding['ordinary']), kit=tag, source=source, suite=pending)
    _require(check['state'] == 'probe_inputs_only' and check['diagnostic_inputs_ready'] is True
             and check['issues'] == [] and check['r10']['ready_for_batch'] is True,
             'R13 输入复核拒绝 '+str(check['issues'])[:220])
    _same(check['r10']['history']['evidence_sha256'], binding['history'], 'probe 引用的唯一历史')
    _same(check['r10']['suite_sha256'], binding['probe_suite_sha256'], 'probe 预检清单')
    if create:
        # On Windows rename fails if the destination was created by another writer.
        _require(not os.path.lexists(suite), 'probe 清单目标已存在')
        pending.rename(suite)
        staging._pinned(suite, binding['probe_suite_sha256'])
    return source, suite, private, check['warnings']


def _compare(proof, probe, binding):
    _require(proof['state'] == 'bore_probe_review' and proof['production_release'] is False
             and proof['simulation_only'] is True and 'sync' not in proof,
             'probe 未独立通过，禁止同步 · '+str(proof.get('reason', proof['state']))[:240], 'probe_failed')
    data = proof['probe']
    _require(data['mode'] == 'probe' and data['batch'] == trial.bore.digest(str(probe).casefold()),
             '不是指定的独立 probe')
    _same(data['route'], binding['route'], '普通与 probe 排程')
    _same(data['sources'], binding['sources'], '普通与 probe 的版本和来源')
    _same(sorted(data['paths']), sorted([*_NAMES, 'original', 'cleanup', 'advanced', 'repeated']), 'probe 八份刀位')
    _same({k: data['paths'][k] for k in binding['standard']}, binding['standard'], '普通与 probe 六份标准刀位')
    _sha(data['sealed_sha256'], '独立原生封存')


def _saved(folder, private, run):
    saved = folder/'P4_TEST.prt'
    _require(Path(run['saved_path']) == saved and saved.is_file() and baseline._absolute(saved) == saved
             and not saved.samefile(Path(private['part'])), 'probe 保存副本与本批不符')
    digest = trial._hash(saved)
    _require(digest == run['saved_sha256'] and digest != private['part_sha256'], 'probe 保存副本摘要不符')
    return digest


def _review(probe, root, private, result, item, binding):
    _require(probe != root and probe.parent == root.parent and probe.name != staging.B03.batch
             and re.fullmatch(r'[0-9]+_'+re.escape(item['key']), probe.name), '需独立的新 probe 批次')
    journal = baseline._launcher(root.parents[1], staging.B03.serial_sha256)
    baseline._request(probe, item, private, result['frozen'], binding['probe_suite_sha256'], journal)
    run, _ = _diagnostic(probe/'output'/item['key']/'run.json')
    _require(run['complete'] is True and run['stage'] == 'verify' and not run.get('error'),
             'probe 生成失败或已回退，禁止同步', 'probe_failed')
    saved = _saved(probe/'output'/item['key'], private, run)
    _require(not trial._reviewer(Path(trial.receipts.__file__).resolve().parents[1]),
             '请在主控已修复第四道验收的 integration 目录复核')
    proof = trial.receipts.verify_bore(probe)
    _compare(proof, probe, binding)
    links, material = _docs(probe, ordinary=False)
    for key in ('feature', 'operations', 'original_lines', 'parent'):
        _same(links[key], binding['links'][key], '跨批次工序身份 '+key)
    _same(material['grade'], binding['material']['grade'], '跨批次工件材料')
    _same(material['parent_path'], binding['material']['parent_path'], '跨批次母工序刀位')
    # Probe tags and report paths are session-local. Compare only actual mesh
    # file identities here, never assume numeric operation tags are stable.
    for phase, _, _ in _PHASES:
        key = phase+'/final_ipw.json'
        _same(material['hashes'][key], binding['material']['hashes'][key], '跨批次材料网格 '+phase)
    return dict(sealed_sha256=proof['probe']['sealed_sha256'], material=material, saved_sha256=saved,
                face_trace=_trace(probe))


def verify(command, ordinary, *, ordinary_input, kit, approval, expected_approval_sha256,
           expected_snapshot_sha256, expected_manifest_sha256,
           expected_inputs_sha256, expected_generated_sha256, expected_history_sha256, attempt=None,
           expected_binding_sha256=None, probe=None):
    result = dict(baseline.diagnostics._boundary(), state='blocked', command=command, probe_reviewed=False,
                  ready_for_sync=False, production_material_verified=False)
    phase = 'ordinary'
    try:
        _require(command in ('inspect', 'stage', 'review'), '仅有只读对照入口')
        root = baseline._absolute(ordinary)
        home = root.parents[1]
        binding, approved, item, raw = _inspect(root, baseline._absolute(ordinary_input), kit,
                                              expected_snapshot_sha256, expected_manifest_sha256,
                                              expected_inputs_sha256, expected_generated_sha256,
                                              expected_history_sha256, approval, expected_approval_sha256,
                                              inspect_archive=True)
        result.update(region_confirmed=binding['face_trace']['region_confirmed'], face_trace_pending=True)
        phase = 'binding'
        pin = trial.bore.digest(binding)
        if command == 'inspect':
            _require(probe is attempt is expected_binding_sha256 is None, '核验时不得同时写入或复用对照')
            result.update(state='ordinary_bound_only', binding=binding, binding_sha256=pin)
            return result
        _require(pin == expected_binding_sha256, '普通批次、材料或准备来源已变化', 'digest_mismatch')
        _require((command == 'stage') == (probe is None), '准备与结果复核必须分开')
        # An archived receipt is never permission to run a different build.
        # Rebind the live launcher, hooks, sources and inputs before any write.
        phase = 'live_binding'
        current = _inspect(root, baseline._absolute(ordinary_input), kit,
                           expected_snapshot_sha256, expected_manifest_sha256,
                           expected_inputs_sha256, expected_generated_sha256,
                           expected_history_sha256, approval, expected_approval_sha256)
        _same(current[0], binding, '当前入口与历史测后绑定')
        phase = 'private_input'
        source, suite, private, warnings = _private(home, kit, attempt, item, raw, binding, command == 'stage')
        result.update(binding_sha256=pin, source=str(source), suite=str(suite), warnings=warnings,
                      probe_suite_sha256=binding['probe_suite_sha256'], grade=binding['material']['grade'])
        if command == 'stage':
            result.update(state='probe_inputs_only', nx_serial_argv=['python', '-B', str(home/'nx_serial.py'),
                                                                     kit, str(source), str(suite), item['key']])
        else:
            phase = 'probe_result'
            evidence = _review(baseline._absolute(probe), root, private, approved, item, binding)
            result.update(state='probe_evidence_only', probe_reviewed=True, evidence=evidence)
    except trial._ERRORS as exc:
        result.update(state=getattr(exc, 'state', 'invalid'), phase=phase, reason=str(exc)[:400])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest='command', required=True)
    inspect = cmd.add_parser('inspect', help='Recheck R15 and bind both material-removal passes. No writes.')
    stage = cmd.add_parser('stage', help='Create only a new private input copy and probe suite.')
    review = cmd.add_parser('review', help='Check an independent probe result. Never authorize sync.')
    for action in (inspect, stage, review):
        action.add_argument('ordinary', type=Path, help='New ordinary root under runs')
        action.add_argument('--ordinary-input', type=Path, required=True, help='Original R16 staging directory')
        action.add_argument('--kit', required=True)
        action.add_argument('--approval', required=True, type=Path, help='Independent R15 after receipt')
        for label in ('snapshot', 'manifest', 'inputs', 'generated', 'history', 'approval'):
            action.add_argument('--expected-'+label+'-sha256', required=True)
    for action in (stage, review):
        action.add_argument('--attempt', type=int, required=True)
        action.add_argument('--expected-binding-sha256', required=True)
    review.add_argument('--probe', type=Path, required=True)
    result = verify(**vars(parser.parse_args(argv)))
    print(json.dumps(result, ensure_ascii=True, allow_nan=False, indent=2))
    return 0 if result['state'] in ('ordinary_bound_only', 'probe_inputs_only', 'probe_evidence_only') else 2


if __name__ == '__main__':
    raise SystemExit(main())
