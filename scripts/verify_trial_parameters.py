"""Read small XCTOOL parameter receipts. Exit 0 means complete evidence for review only.

Run with a single isolated trial root or a single historical report directory.
Use bore-probe ROOT or bore-pair PROBE SYNC --probe-sha256 HASH for the steel blind bore.
No NX session, report writes, machine approval or assumptions about missing logs.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import sys

_REPO = Path(__file__).resolve().parents[1]
# WorkbenchCsvBores imports MosmCatalog's pure parser. The offline CLI must
# work outside check.py, without inheriting any NX journal search paths.
sys.path[:0] = [str(_REPO / 'src'), str(_REPO / 'runtime' / 'xc')]
import WorkbenchNativeEvidence as evidence
import WorkbenchNcm as ncm
import WorkbenchPreflight as preflight
import WorkbenchPreflightComparison as comparison
import WorkbenchProcess as process
import WorkbenchProcessLimits as limits

_HASHES = {'preflight': 'preflight_sha256', 'prepath': 'prepath_sha256',
           'parameters': 'parameters_sha256', 'preflight_comparison': 'comparison_sha256',
           'stages': 'stages_sha256'}
_RECEIPTS = ('current', 'plan', *_HASHES)
_LIMIT = 8 * 1024 * 1024
_FAILURE = re.compile(rb'c0000005|invalid read from|unknown C\+\+ exception|fatal python error'
                      rb'|windows fatal exception|access violation|JAM internal error'
                      rb'|\*{3} exception:\s*internal error'
                      rb'|(?:error|exception)\s*(?:code\s*)?[:=]?\s*902\b', re.I)
_FEED_IDS = preflight._FEED_IDS


class Issue(ValueError):
    def __init__(self, state, message):
        self.state = state
        super().__init__(message)


def _require(test, message, state='invalid'):
    if not test:
        raise Issue(state, message)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, '重复 JSON 键 ' + key[:80])
        result[key] = value
    return result


def _finite(text):
    value = float(text)
    _require(math.isfinite(value), '非有限数值 ' + text[:40])
    return value


def _read(path, kind=dict):
    with path.open('rb') as stream:
        raw = stream.read(_LIMIT + 1)
    _require(len(raw) <= _LIMIT, path.name + ' 超过离线小回执上限', 'incomplete')
    try:
        doc = json.loads(raw, parse_float=_finite, parse_constant=_finite, object_pairs_hook=_unique)
    except ValueError as exc:
        raise Issue('invalid', path.name + ' · ' + str(exc)) from exc
    _require(isinstance(doc, kind), path.name + ' JSON 顶层类型错误')
    return doc, hashlib.sha256(raw).hexdigest()


def _same(left, right, label):
    # Keep booleans distinct from 0/1 in counters, modes and release flags.
    _require(json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True), label + ' 不一致')


def _logs(root, result):
    logs = [root / 'nx.log', *sorted((root / 'temp').glob('*.syslog'))]
    result['logs'] = [p.name for p in logs if p.is_file() and p.stat().st_size]
    for path in logs:
        if path.name not in result['logs']:
            continue
        with path.open('rb') as stream:
            tail = b''
            for chunk in iter(lambda: stream.read(65536), b''):
                data = tail + chunk.replace(b'\0', b'')
                marker = _FAILURE.search(data)
                if marker:
                    raise Issue('native_failed', path.name + ' · ' + marker.group().decode('ascii'))
                tail = data[-96:]


def _source(plan):
    cfg = plan['config']
    analysis, lookup = plan['analysis'], plan['process_lookup']
    context = lookup.get('context') or {}
    for label, source in (('plan', plan), ('analysis', analysis), ('process_lookup', lookup),
                          ('context', context), ('config', cfg)):
        _require(isinstance(source, dict), label + ' 数据类型错误')
        errors = limits.unit_errors(source)
        _require(not errors, label + ' · ' + ', '.join(errors))
    _require('units' in analysis and 'units' in lookup, '工件或工艺单位未声明', 'incomplete')
    for field in ('spindle_rpm', 'cut_feed', 'approach_feed', 'retract_feed', 'depth_per_cut',
                  'stepover', 'tolerance', 'finish_stepdown', 'surface_stepover', 'surface_tolerance',
                  'rpm_max', 'tool_rpm_max', 'feed_max', 'ramp_max'):
        if field in cfg and cfg[field] is not None:
            _require(limits.finite_number(cfg[field]) and cfg[field] > 0, 'config 无效数值 ' + field)
    # Defaults can be replaced or clamped per operation. Compare actual
    # commands to the resolved preflight, never to one global nominal setting.
    materials = [str(v).strip().upper() for v in (cfg.get('material'), context.get('material'))
                 if str(v or '').strip().upper() not in ('', 'UNKNOWN', '未知')]
    _require(len(set(materials)) <= 1, '配置与工艺上下文材料冲突')
    caps = {key: cfg[key] for key in limits._LIMITS if cfg.get(key) is not None}
    if materials:
        caps['material'] = materials[0]
    return caps


def _review_rows(doc, phase, caps):
    planned = phase != 'parameters'
    indexed = comparison._index(doc, planned)
    _require(indexed, phase + ' 工序清单为空')
    rows = doc['items' if planned else 'operations']
    for name, (_, item) in indexed.items():
        a = item['assessment']
        _require(a.get('production_release') is False and not a['errors'], name + ' 评估拦截')
        if phase != 'preflight':
            _require(comparison._text(item['record'].get('builder')), name + ' 缺少构建器记录')
    if planned:
        _require(doc.get('simulation_only') is True and doc.get('allowed') is True
                 and doc['errors'] == [], phase + ' 未通过试算预检')
        _same(doc['summary'], preflight._summary(rows), phase + ' 摘要')
    records = [item['record'] for item in rows]
    machine = {key: caps[key] for key in ('rpm_max', 'feed_max') if key in caps}
    tool_limits = {key: caps[key] for key in ('tool_rpm_max', 'ramp_max') if key in caps}
    if tool_limits:
        machine['tools'] = {r['tool_id']: tool_limits for r in records if r.get('tool_id')}
    check = preflight.check(records, machine=machine, material=caps.get('material'))
    _require(check['allowed'], phase + ' · ' + ', '.join(check['errors'][:3]))
    return [item['assessment'] for item in check['items']]


def _bound_plan(pre, bound):
    # Mirror WorkbenchRegionPlan.bind_guard, including its geometry exclusions.
    # A running trial can still lack later operations, so check only committed rows.
    planned = {i['record']['name']: i['record'] for i in pre['items']}
    for item in bound['items']:
        row = item['record']
        name = row['name']
        _require(name in planned, name + ' 算前记录无对应排程')
        before = {k: v for k, v in planned[name].items() if k not in ('depth', 'hole_diameter', 'pitch')}
        for diff in comparison._changes(before, row):
            _require(diff['kind'] == 'mapped_subtype', name + ' 排程与算前不一致 ' + diff['field'])


def _drivers(op, assessment):
    row, native, name = op['record'], op['native'], op['id']
    _require(isinstance(native, list) and native, name + ' 缺少原生清单')
    _require(isinstance(op.get('unresolved'), list) and all(map(comparison._text, op['unresolved'])),
             name + ' 缺少未决项记录')
    _require(not any(msg.startswith(('属性需为有限数值', '构建器回读不完整')) for msg in op['unresolved']),
             name + ' 有效参数回读不完整', 'incomplete')
    for p in native:
        _require(type(p['id']) is int and type(p['type']) is int and type(p['inherited']) is bool
                 and comparison._text(p.get('condition')) and comparison._text(p.get('name'))
                 and (('value' in p) != ('pending' in p))
                 and ('pending' not in p or comparison._text(p['pending'])), name + ' 原生字段或条件不完整')
    # crosscheck attaches condition strings to its argument. Preserve the
    # archived rows and their assessment exactly, even in memory.
    process.crosscheck(dict(op, native=[dict(p) for p in native]), assessment)
    _require(not assessment['errors'], name + ' · ' + ', '.join(assessment['errors'][:3]))
    values = {p['id']: p.get('value') for p in native}

    def match(key, number, expected):
        _require(limits.finite_number(number) and limits.finite_number(expected)
                 and math.isclose(number, expected, rel_tol=1.e-12, abs_tol=1.e-10),
                 f'{name} UF{key} 与有效参数冲突或缺失')

    for key, field in ((4005, 'rpm'), (1017, 'flutes'), (1000, 'd'), (1001, 'length'), (1002, 'fl')):
        match(key, values.get(key), row.get(field))
    # WorkbenchProcess records the UF1016 radian value as degrees. A
    # counterbore pilot can retain the raw zero separately from its catalog face.
    if 'point_angle' in row or 'uf_point_angle_deg' in row:
        _require(limits.finite_number(values.get(1016)), name + ' UF1016 刀尖角缺失')
        match(1016, math.degrees(values[1016]), row.get('uf_point_angle_deg', row.get('point_angle')))
    _require(4013 in values and type(values.get(4008)) is int, name + ' 缺少主轴驱动')
    # For an unknown spindle mode the presence of a nominal RPM is insufficient.
    _require(values[4008] == 0, name + ' UF4008 驱动模式待核', 'incomplete')
    preflight.bound_feeds(row, {p['id']: p for p in native})
    _require(109 in values, name + ' 公差缺失')
    for number, field in zip(values[109], ('in_tolerance', 'out_tolerance')):
        match(109, number, row.get(field))
    if row['builder'] == 'CavityMillingBuilder':
        _require(1690 in values and type(values.get(5403)) is int and values[5403] == 0,
                 name + ' 分次表或 UF5403 驱动缺失或冲突')
        match(342, values.get(342), row.get('stepdown'))
        if values.get(270) == 1:
            match(272, values.get(272), row.get('stepover'))
    if row['builder'] == 'HoleDrillingBuilder':
        _require(7465 in values, name + ' 缺少钻孔分次表')
    if row['builder'] == 'ZLevelMillingBuilder':
        _require(1690 in values and values.get(270) == 7, name + ' Z 层切深模式未核实')
        match(342, values.get(342), row.get('stepdown'))
    if row['builder'] == 'VolumeBased25DMillingOperationBuilder' and 'profile_depth_mode' in row:
        _require(1690 in values and values.get(270) == 4 and type(values.get(7390)) is int
                 and values[7390] in (0, 1) and row['stepover_mode'] == '3', name + ' 轮廓切深模式不符')
        _same(row['profile_depth_mode'], values[7390], name + ' UF7390')
        match(336, values.get(336), row.get('stepdown'))
        match(273, values.get(273), row.get('stepover_percent'))
        match(273, values[1000] * values[273] / 100., row.get('stepover'))


def _conditions(rows):
    missing = Counter()
    for r in rows:
        for field in ('material', 'coolant', 'rpm_max', 'feed_max', 'tool_rpm_max', 'stickout', 'reach'):
            if str(r.get(field) or '').strip().upper() in ('', 'UNKNOWN', '未知', 'NONE'):
                missing[field] += 1
        if r.get('ramp_deg') and not r.get('ramp_max'):
            missing['ramp_max'] += 1
        if r.get('collision_check') is not True:
            missing['collision_check'] += 1
    return dict(missing)


def _complete(docs, caps, result):
    curr, stages, audit = docs['current'], docs['stages'], docs['parameters']
    pre, bound = docs['preflight'], docs['prepath']
    _require(type(audit['version']) is int and audit['version'] == 1, '未知参数回执版本')
    evaluated = _review_rows(audit, 'parameters', caps)
    ops = audit['operations']
    names = [op['id'] for op in ops]
    _same(names, curr['operations'], '当前工序顺序')
    _same(names, stages['operations'], '阶段工序顺序')
    _same(names, [i['record']['name'] for i in bound['items']], '算前工序顺序')
    _same(curr['labels'], {op['id']: op['label'] for op in ops}, '工序标签')
    _require(comparison._text(audit['part']) and audit['part'] == curr['part_name'], '零件标识冲突')
    _same(bound.get('ncm_sha256', {}), {op['id']: ncm.digest(op['ncm']) for op in ops if 'ncm' in op},
          '非切削移动摘要')
    for before, op, assessment in zip(bound['items'], ops, evaluated):
        # Include fields outside the scalar comparator, e.g. raw feed units,
        # stepover mode and collision flags. Additional post-path evidence is valid.
        for key, val in before['record'].items():
            if type(val) not in (int, float) and val is not None:
                _same(val, op['record'].get(key), op['id'] + ' 算前算后 ' + key)
        _drivers(op, assessment)
    summary = preflight._summary([dict(conditional=False, assessment=op['assessment']) for op in ops])
    del summary['conditional']
    pending = evidence.pending_counts(ops)
    summary.update(native=sum(len(op['native']) for op in ops),
                   unread=sum('pending' in p for op in ops for p in op['native']))
    _same(summary['unread'], sum(pending.values()), '未读分组总数')
    _same(summary, audit['summary'], '原生统计')
    _same(summary, curr['parameter_summary'], '当前参数摘要')
    delta = comparison.compare(pre, audit)
    _same(delta, docs['preflight_comparison'], '预检与回读对照')
    _same(delta['summary'], curr['preflight_comparison'], '当前对照摘要')
    for item in delta['items']:
        _require(item['status'] in ('matched', 'conditional_not_executed')
                 and all(d['kind'] == 'mapped_subtype' for d in item['differences']),
                 item['id'] + ' 排程与实际回读不符')
    for item in comparison.compare(bound, audit)['items']:
        _require(item['status'] == 'matched' and not item['differences'] and not item['new_errors'],
                 item['id'] + ' 算前算后参数不一致')
    result.update(summary=summary, pending=pending, matched=delta['summary']['matched'],
                  conditional_not_executed=delta['summary']['conditional_not_executed'],
                  unresolved_operations=sum(bool(op['unresolved']) for op in ops),
                  missing_conditions=_conditions([i['record'] for i in ops]))
    _require(not pending['read_failed'] and not pending['blocked'], '存在已记录的回读失败或拦截', 'incomplete')


def _sha(value, label):
    _require(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value), label + ' 缺少有效 SHA-256')


def _measure(value, expected, label):
    _require(limits.finite_number(value) and limits.finite_number(expected)
             and math.isclose(value, expected, rel_tol=1.e-12, abs_tol=1.e-10), label + ' 数值不符或缺失')


def _units(source, label):
    errors = limits.unit_errors(source)
    _require(not errors, label + ' 单位冲突 ' + ', '.join(errors))


def _unique_index(rows, key, label):
    result = {}
    for row in rows:
        name = row[key]
        _require(comparison._text(name) and name not in result, label + ' 标识缺失或重复')
        result[name] = row
    return result


def _configuration(plan, curr):
    """Link UI, resolved config, workpiece, resource identities and lookup."""
    cfg, lookup, analysis = plan['config'], plan['process_lookup'], plan['analysis']
    _require('workbench_binding' in plan and 'ui_config' in plan, '未记录原始配置绑定', 'legacy_unbound')
    binding, ui = plan['workbench_binding'], plan['ui_config']
    _sha(plan['implementation_sha256'], '实现模块')
    _units(cfg, '解析配置')
    _units(ui, '原始配置')
    _same(ui['workflow'], plan['selected_workflow'], '工作流')
    for key in ('spindle_rpm', 'cut_feed', 'depth_per_cut', 'stepover', 'tolerance', 'setup_binding'):
        _require(key in ui and key in cfg, '缺少配置来源 ' + key)
    for key, value in ui.items():
        if key != 'workflow':
            _same(value, cfg[key], '原始与解析配置 ' + key)
    _same(plan.get('ui_process_config'), plan.get('process_config'), '工艺配置')
    _same(binding['tool_assemblies'], cfg['tool_assemblies'], '刀具组件配置')
    for key in ('mcs_origin', 'fixture_offset', 'setup_binding'):
        _same(binding['setup'][key], cfg[key], '装夹配置 ' + key)
    setup = cfg['setup_binding']
    _units(setup, '装夹')
    for key in ('mcs_origin', 'fixture_offset'):
        _same(setup[key], cfg[key], '装夹实际值 ' + key)
    for key in ('part_tag', 'part_name'):
        _same(analysis[key], curr[key], '工件 ' + key)
    _same(setup['part_tag'], curr['part_tag'], '装夹工件')
    _same(setup['body']['tag'], analysis['body_tag'], '目标实体')
    _same(setup['body']['bounds'], analysis['bounds'], '目标包围盒')
    resources = cfg['automatic_sources']
    _same(resources, binding['resources'], '工艺资源')
    _same(resources['tool_library'], lookup['tool_library'], '刀库')
    for role, src in resources.items():
        _sha(src['sha256'], role)
        _units(src, role)
        if role != 'tool_library':
            rows = [q for q in lookup['inventory']['sources']
                    if q['role'] == role and q['path'] == src['path'] and q['sha256'] == src['sha256']]
            _require(len(rows) == 1, role + ' 来源与工艺清单不一致')
    return resources


def _indexed_sources(docs, result):
    """Recompute the independent pre-generation decision from the bundled V9.

    Ignore file paths in the archive. The only tools opened here are the
    shipped V9, supplement and native hole template under this installation.
    An old report cannot acquire a preflight trace retrospectively.
    """
    pre, stages, plan = docs['preflight'], docs['stages'], docs['plan']
    saved = pre.get('indexed_hole_sources')
    if 'indexed_hole_sources' not in pre:
        return {}, {}
    import WorkbenchIndexed as indexed
    import WorkbenchIndexedTrace as trace
    import WorkbenchMicroTrial as micro
    job = stages['multiside']
    lookup = plan['process_lookup']
    _same(lookup['tool_library']['sha256'], indexed.catalog.V9, '多面选刀库')
    library = _REPO / 'runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/XCWB_V9_Complex.ms'
    bounded = dict(plan, process_lookup=dict(lookup, tool_library=dict(
        path=str(library), sha256=indexed.catalog.V9)))
    original = indexed.component(bounded)
    _require(original and original['strategy'] == job['strategy'], '无法从原始特征复算多面路径')
    for key in ('axes', 'separate', 'holes', 'large', 'flat', 'items'):
        _same(job.get(key), original.get(key), '装夹及原始孔范围 ' + key)
    fields = ('station', 'axis', 'support')
    _same([{k: v[k] for k in fields} for v in job['fixtures']],
          [{k: v[k] for k in fields} for v in original['fixtures']], '初始多面支承及转位')
    expected = trace.prepare(bounded, original)
    _same(saved, expected, '多面孔预检来源')
    links = trace.validate(expected, stages, pre)
    indexed.check_hole_frames(stages)
    # Match each candidate against its route-specific nominal parameters:
    # rough/finish split, small-tool caps, seat milling, interrupted holes.
    proposed = preflight.plan(bounded, original)
    candidates = _unique_index([v['record'] for v in proposed['items']], 'name', '多面候选')
    observed = _unique_index([v['record'] for v in pre['items']], 'name', '多面预检')
    trials = {v['record']['name']: v.get('micro_trial') for v in pre['items']}
    _same(sorted(candidates), sorted(observed), '多面候选范围')
    for name, row in candidates.items():
        proof = micro.adjust(row, bounded['config'])
        if 'air_transfer_mm_min' in (trials[name] or {}):
            _require(proof, name + ' 缺少微刀试算来源')
            _require(original.get('strategy') == 'opposed' and original.get('marking_floors')
                     and bounded['config']['setup_binding']['blank']['kind'] == 'auto_block',
                     name + ' 空刀分速超出字槽适用范围')
            micro.split_air(row, bounded['config'], proof)
        _same(trials[name], proof, name + ' 微刀及空刀参数来源')
        for field, value in row.items():
            _same(observed[name][field], value, name + ' 多面候选 ' + field)
    result['indexed_hole_trace'] = dict(
        features=len(expected['rows']), operations=len(links),
        without_lookup=[r['feature_id'] for r in expected['rows'] if not r['lookup_subtypes']],
        operations_without_lookup=sum(len(r['decisions']) for r in expected['rows'] if not r['lookup_subtypes']),
        source=expected['source'])
    return links, candidates


def _events(stages, plan, indexed_links=None):
    """Match retained operations only. A tool may be allocated but never used."""
    events = {}
    features = _unique_index(plan['process_lookup']['items'], 'feature_id', '特征')

    def add(event, target=None):
        name = event['name']
        _require(name not in events, name + ' 重复执行依据')
        events[name] = event, target

    if 'stock' in stages:
        add(stages['stock'])
    frame = stages.get('csv_frame', {})
    for event in frame.get('steps', []):
        if event.get('retained') is not True:
            continue
        source = event['source']
        feature = features[event['feature']]
        _require(source in feature['stages'] and source['line'] in feature['base_lines'],
                 event['name'] + ' 表格来源缺失或错行')
        role = preflight.table_role(source)
        _same(source['csv_sha256'], plan['config']['automatic_sources'][role]['sha256'], '工序表来源')
        _sha(source['row_sha256'], '表格行')
        _sha(source['native_sha256'], '表格原生模板')
        origin = plan['config']['mcs_origin']
        if any(origin) or 'mcs_origin' in event:
            _same(event['mcs_origin'], origin, '工序表坐标原点')
        add(event)
    for event in stages.get('auxiliary', []):
        if event.get('retained') is True:
            add(event)
    for row in stages['rows']:
        for step in row['native']:
            for event in step['attempts']:
                if event.get('retained') is not True:
                    continue
                name, source = event['name'], event['stage']
                _same(source, step['stage'], name + ' 执行工步')
                _same(source['native_sha256'], stages['catalog'][source['template']]['sha256'], name + ' 模板')
                if indexed_links is not None:
                    _same(indexed_links[name], row['feature_id'], name + ' 多面孔预检归属')
                else:
                    _require(any(stage.get('subtype') == source['subtype']
                                 for stage in features[row['feature_id']]['stages']), name + ' 特征与工步不符')
                if 'multiside' in stages:
                    _require(name in stages['multiside']['links'][row['feature_id']], name + ' 特征关联不符')
                targets = [t['tool'] for t in step['targets'] if t['tool']['selected_id'] == event['tool']]
                _require(len(targets) == 1, name + ' 未唯一关联选刀')
                add(event, targets[0])
    return events


def _tool_binding(op, before, event, step, tool, target, library, *, indexed_mill=False):
    row, name = op['record'], op['id']
    values = {p['id']: p for p in op['native']}
    uid = row['tool_id']
    _require(comparison._text(uid) and uid == before['tool_id'] == event['tool'] == tool['source_id'],
             name + ' 刀具来源标识不符')
    if step is not None:
        _same(step['tool'], tool.get('source_name', tool['name']), name + ' 实际刀具名')
    _same(values[5600]['type'], 21, name + ' UF5600 类型')
    _same(values[5600].get('via'), 'MachineTool', name + ' UF5600 来源')
    _same(values[5600]['value'], row['tool'], name + ' UF5600 刀具')
    params = tool['parameters']
    _units(params, name + ' 刀具')
    for key, field in ((1038, 'TlNumberBuilder'), (1040, 'TlAdjRegBuilder')):
        _require(type(params[field]) is int and params[field] > 0, name + ' 刀号或补偿号无效')
        _same(values[key]['value'], params[field], f'{name} UF{key}')
    if step is not None:
        _same(step['number'], params['TlNumberBuilder'], name + ' 刀号')
        _measure(step['diameter_mm'], row['d'], name + ' 刀径')
    for key, field in (('TlDiameterBuilder', 'd'), ('TlHeightBuilder', 'length'), ('TlFluteLnBuilder', 'fl'),
                       ('TlNumFlutesBuilder', 'flutes'), ('TlCor1RadBuilder', 'radius'),
                       ('TlPointAngBuilder', 'point_angle')):
        if field in ('d', 'fl', 'length', 'flutes') or key in params:
            _measure(params[key], row[field], name + ' ' + field)
    if target is None or indexed_mill:
        _same(tool['source_name'], before['tool'], name + ' 预检刀名')
        _same(tool['source_name'], row['source_name'], name + ' 原始刀名')
        _same(tool['source_metadata']['source_id'], uid, name + ' 刀具元数据')
        _same(tool['source_metadata']['flute_count'], row['flutes'], name + ' 刀库刃数')
        _require(re.fullmatch(library['sha256'] + r':\d+:\d+', uid), name + ' 未绑定选中刀库')
        if target is not None:
            _same(row['builder'], 'CylinderMillingBuilder', name + ' 台肩原生构建器')
            _same(target['sourcekind'], 'flat', name + ' 台肩刀型')
            _units(target, name + ' 选刀')
            _same(target['selected_id'], uid, name + ' 台肩铣刀')
            _same(target['source'], library['path'], name + ' 台肩铣刀来源')
            _same(target['sha256'], library['sha256'], name + ' 台肩铣刀刀库')
            _same(target['name'], tool['source_name'], name + ' 台肩铣刀刀名')
            for key, field in (('D', 'd'), ('FL', 'fl'), ('L', 'length'), ('R', 'radius')):
                _measure(target['dimensions_mm'][key], row[field], name + ' ' + key)
    else:
        _units(target, name + ' 选刀')
        _same(target['name'], before['tool'], name + ' 原始选刀')
        if row.get('source_name'):
            _same(target['name'], row['source_name'], name + ' 算后选刀')
        if 'catalog' in tool:
            _same(target, tool['catalog'], name + ' 目录刀具')
            _same(target['library_sha256'], library['sha256'], name + ' 目录引用')
        else:
            # A drill can come from a different library. Use its own target receipt.
            _same(target['interpretation_units'], 'mm', name + ' 刀具解释单位')
            _sha(target['sha256'], name + ' 钻头库')
            _same(uid, f"{target['sha256']}:{target['index']}:{target['offset']}", name + ' 钻头库记录')
        for key, field in (('D', 'd'), ('FL', 'fl'), ('L', 'length'), ('R', 'radius')):
            _measure(target['dimensions_mm'][key], row[field], name + ' ' + key)


def _corner_config(docs, event, row, planned):
    """Rebuild only the retained open-pocket corner contract from archived evidence."""
    import WorkbenchSlotCorner as corner
    name, plan, stages = row['name'], docs['plan'], docs['stages']
    corner.replay(stages, docs['parameters'])
    frame = _unique_index(plan['process_lookup']['items'], 'feature_id', '特征')[event['feature']]
    _same(frame['kind'], 'open_pocket', name + ' 清根适用范围')
    dim = frame['dimensions']
    _same(event['face_tags'], dim['seed_face_tags'], name + ' 清根底面')
    _same(event['axis'], [0., 0., 1.], name + ' 清根方向')
    radius = dim['inner_radius_mm']
    _measure(event['radius_mm'], radius, name + ' 型腔内圆角')
    original = plan['analysis']['faces']
    faces = {face['tag']: face for face in original}
    _require(len(faces) == len(original) and all(type(k) is int for k in faces), name + ' 面标识不唯一')
    tags = sorted(t for t in dim['side_face_tags'] if faces[t]['uf_type'] != 22)
    _same(sorted(event['corner_tags']), tags, name + ' 内圆角面')
    for tag in tags:
        face = faces[tag]
        _require(face['uf_type'] == 16 and face['sense'] == -1 and
                 abs(abs(face['direction'][2])-1.) < 1.e-6, name + ' 清根非竖直内圆柱')
        _measure(face['radius'], radius, name + ' 几何半径')
    _same(planned['tool_id'], event['tool'], name + ' 清根预选刀具')
    _measure(planned['d'], row['d'], name + ' 预选直径')
    cfg = plan['config']
    _require(radius - row['d']/2 > max(.1, 5*cfg['tolerance']), name + ' 刀心半径不足')
    local = corner.parameters(cfg, dict(tool=dict(dimensions_mm=dict(D=row['d'])), radius=radius))
    _measure(event['center_feed'], local['cut_feed'], name + ' 刀心进给')
    _measure(row['tolerance'], local['rough_tolerance'], name + ' 清根公差')
    for key, field in (('cut_feed', 'feed'), ('approach_feed', 'approach_feed'),
                       ('stepover', 'stepover'), ('depth_per_cut', 'stepdown')):
        _measure(planned[field], local[key], name + ' 清根预检 ' + field)
    return local


def _indexed_step(name, row, planned, event, hole):
    """Verify both the source cycle and its exact NX adapter, never a loose alias."""
    expected = planned['subtype']
    if hole and expected != 'HOLE_MILLING':
        from WorkbenchNativeDrill import adapter_subtype
        _same(event['stage']['subtype'], expected, name + ' 多面孔工艺')
        _same(event['native_builder'], 'HoleDrillingBuilder', name + ' 多面钻孔构建器')
        _same(row['builder'], event['native_builder'], name + ' 多面孔回读')
        expected = adapter_subtype(expected)
        _same(event['adapter'], 'hole_making/' + expected, name + ' 多面孔适配器')
    _same(row['subtype'], expected, name + ' 多面工步')


def _bindings(docs, result):
    plan, curr, stages = docs['plan'], docs['current'], docs['stages']
    cfg = plan['config']
    resources = _configuration(plan, curr)
    indexed_links, indexed_rows = _indexed_sources(docs, result)
    events = _events(stages, plan, indexed_links if indexed_rows else None)
    tools = _unique_index(stages['tools'], 'name', '刀具')
    before = {i['record']['name']: i['record'] for i in docs['preflight']['items']}
    fixed = curr.get('fixed_axis')
    if fixed is None:
        # The planar receipt owns the operation sequence through stations.
        # Do not fabricate a fixed-axis summary for this scope.
        _require(curr.get('mode') in ('平面', '匹配工序') and 'csv_frame' in stages and 'fixed_axis' not in curr,
                 '缺少固定轴工序依据')
        _same([key for station in curr['stations'] for key in station['operations']], curr['operations'],
              '平面装夹工序顺序')
        fixed_steps = [None] * len(curr['operations'])
    else:
        _require(fixed['production_release'] is False, '固定轴复核越界')
        fixed_steps = fixed['steps']
        _same([x['name'] for x in fixed_steps], curr['operations'], '固定轴工序顺序')
    _same(sorted(events), sorted(curr['operations']), '保留工序')
    _same(sorted(stages['cleanup']['motion']['operations']), sorted(curr['operations']), '最终刀位工序')
    _same(stages['cleanup']['operations'], len(curr['operations']), '最终刀位工序数')
    used, table, nominal, zeros, unknown_units = set(), 0, 0, 0, 0
    stored_differences, feed_differences, controls = [], [], []
    for op, step in zip(docs['parameters']['operations'], fixed_steps):
        name, row = op['id'], op['record']
        event, target = events[name]
        if indexed_rows and target is None and 'catalog' in tools[row['tool']]:
            import WorkbenchCatalogCutters as catalog
            target = stages['multiside']['cuts'][row['source_name']]
            _same(target, catalog.spec(target['catalog_code']), name + ' 目录铣刀来源')
        _same(event.get('native_builder', event.get('builder')), row['builder'], name + ' 执行构建器')
        _tool_binding(op, before[name], event, step, tools[row['tool']], target, resources['tool_library'],
                      indexed_mill=name in indexed_links and row['subtype'] == 'HOLE_MILLING')
        used.add(row['tool_id'])
        if target and 'interpretation_units' in target and not target.get('source_units'):
            unknown_units += 1
        if target is None and 'multiside' in stages:
            source_tool = stages['multiside']['cuts'][row['source_name']]
            _units(source_tool, name + ' 选刀来源')
            _same(source_tool['selected_id'], row['tool_id'], name + ' 多面选刀身份')
            _same(source_tool['sha256'], resources['tool_library']['sha256'], name + ' 多面刀库摘要')
            _same(source_tool['source'], resources['tool_library']['path'], name + ' 多面刀库路径')
        if 'depth_basis' in row:
            _same(row['depth_basis']['clsf_sha256'], stages['cleanup']['clsf_sha256'], name + ' 深度刀位摘要')
        if indexed_rows:
            _require('source' not in event and 'derived_from' not in event, name + ' 多面工序来源冲突')
        if 'source' in event or 'derived_from' in event:
            # Replay committed rows using archived native values. No claim that
            # post-path witnesses were independently captured before calculation.
            checked = preflight.check(row, before_path=dict(name=name, planned=before[name], plan=plan,
                                                             state=stages, snapshot=op, event=event))
            _require(checked['allowed'], ', '.join(checked['errors'][:3]))
            table += 1
        elif indexed_rows:
            planned = indexed_rows[name]
            _indexed_step(name, row, planned, event, name in indexed_links)
            for field in ('rpm', 'feed', 'approach_feed', 'engage_feed', 'departure_feed',
                          'step_feed', 'retract_feed', 'stepdown',
                          'stepover', 'tolerance', 'allowance', 'depth'):
                if planned.get(field) is not None:
                    _measure(row.get(field), planned[field], name + ' 多面配置 ' + field)
        else:
            local = (_corner_config(docs, event, row, before[name])
                     if re.fullmatch(r'REST_CORNER_[0-9]+', name) else cfg)
            for key, field in (('spindle_rpm', 'rpm'), ('cut_feed', 'feed'), ('approach_feed', 'approach_feed'),
                               ('retract_feed', 'retract_feed')):
                _measure(row.get(field), local[key], name + ' 配置 ' + field)
            if row['builder'] in ('CavityMillingBuilder', 'ZLevelMillingBuilder'):
                # Existing regional contract, including the D-based clamp.
                _measure(row['stepdown'], min(local['depth_per_cut'], row['d'] * .4), name + ' 配置切深')
                if row['builder'] == 'CavityMillingBuilder':
                    _measure(row['stepover'], min(local['stepover'], row['d'] * .4), name + ' 配置步距')
            if target:
                _same(event['stage']['subtype'], row['subtype'], name + ' 执行工步')
        values = {p['id']: p.get('value') for p in op['native']}
        derived = limits.assess(row)['derived']
        for field in ('vc_m_min', 'fn_mm_rev', 'fz_mm_tooth'):
            if field in derived:
                _measure(op['assessment']['derived'].get(field), derived[field], name + ' 复算 ' + field)
        if values.get(4003) == values.get(4004) == 0 and row['builder'] == 'HoleDrillingBuilder':
            zeros += 1  # No independent speed/load witness for this cycle.
        elif row['builder'] == 'HoleDrillingBuilder':
            raise Issue('incomplete', name + ' 钻孔切速或负载储存模式需另核')
        else:
            if indexed_rows and row['kind'] == 'micro':
                proof = evidence.fixed_rpm_evidence(op['native'], row, micro_catalog=target)
            else:
                proof = evidence.fixed_rpm_evidence(op['native'], row)
            controls.append(proof)
            if not proof['speed_matches']:
                stored_differences.append(dict(name=name, stored=proof['stored_vc'], calculated=proof['calculated_vc']))
            if not proof['feed_matches']:
                feed_differences.append(dict(name=name, stored=proof['stored_fz'], calculated=proof['calculated_fz']))
            nominal += int(proof['speed_matches'] and proof['feed_matches'])
    if fixed is not None:
        _same(len(used), fixed['tools'], '实际刀具数')
    result.update(bound_operations=len(events), used_tools=len(used), table_operations=table,
                  stored_speed_differences=stored_differences, stored_feed_differences=feed_differences,
                  fixed_rpm_milling=controls,
                  nominal_pairs_matched=nominal, stored_zero_pairs=zeros, unknown_source_unit_ops=unknown_units)


def _indexed_material(folder, docs, hashes, result, run, review):
    """Keep both raw station scans visible even when local boundary checks pass."""
    scan = docs['current']['scan']
    _same(run['scan'], scan, '多面主档采样与运行记录')
    _same(review['scan'], scan, '多面主档采样与复核记录')
    final = docs['stages']['cleanup']
    keys = ('stock', 'missing', 'boundary_or_nonmanifold_edges')
    scans = []
    for label, offset in (('comparison', .18), ('fine', .06)):
        file = folder / 'cleanup' / (label + '.json')
        _require(file.is_file(), '缺少多面原始双档记录 ' + label, 'incomplete')
        raw, hashes['cleanup_' + label] = _read(file)
        _same(raw['mesh_sha256'], final['mesh']['file_sha256'], '多面采样网格')
        _same(raw['offset_mm'], offset, '多面采样偏移')
        _same(raw['sample_count'], final['residual']['sample_count'], '多面采样范围')
        _require(type(raw['sample_count']) is int and raw['sample_count'] > 0, '多面采样为空')
        _same({k: v['count'] for k, v in raw['faces'].items()},
              {k: v['count'] for k, v in final['residual']['faces'].items()}, '多面逐面采样范围')
        _same(sum(v['count'] for v in raw['faces'].values()), raw['sample_count'], '多面采样数')
        counts = {k: raw[k] for k in keys}
        _require(all(type(n) is int and n >= 0 for n in counts.values()), '多面原始采样计数无效')
        for key in ('stock', 'missing'):
            _same(sum(len(v[key]) for v in raw['faces'].values()), counts[key], '多面原始偏差点 ' + key)
        if label == 'comparison':
            _same(raw, final['residual'], '多面主档采样与阶段回执')
            _same(counts, scan, '多面主档采样与当前记录')
        scans.append(dict(offset_mm=offset, **counts))
    result['indexed_raw_scans'] = scans
    if any(s[k] for s in scans for k in keys):
        _require(not any(scan.values()) or run.get('complete') is False, '多面主档原始采样非零却标为批次完成')
        raise Issue('incomplete', '原始残料 / 疑似缺料 / 异常边 · ' + '，'.join(
            '%(offset_mm)g mm 档 %(stock)d / %(missing)d / %(boundary_or_nonmanifold_edges)d' % s
            for s in scans))


def _batch(root, folder, docs, hashes, result):
    case = folder.parents[2]
    names, plan = docs['current']['operations'], docs['plan']
    cfg = plan['config']
    files = {'input': root / 'input.json', 'suite': root / 'suite.json',
             'run': case / 'run.json', 'review': root / 'review.json'}
    receipt = {}
    for key, path in files.items():
        _require(path.is_file(), '批处理缺少 ' + path.name, 'incomplete')
        receipt[key], hashes[key] = _read(path, list if key == 'suite' else dict)
    run, review, request, suite = (receipt[k] for k in ('run', 'review', 'input', 'suite'))
    if 'indexed_hole_sources' in docs['preflight']:
        _indexed_material(folder, docs, hashes, result, run, review)
    _require(run.get('complete') is True and type(review.get('rc')) is int and review['rc'] == 0,
             '批处理未完成或退出码异常', 'incomplete')
    _require(review.get('production_release') is False and run.get('production_release', False) is False
             and review.get('input_unchanged') is True and review.get('saved_verified') is True,
             '批处理复核标志缺失或冲突')
    _require(len(suite) == 1 and suite[0]['key'] == case.name, '批次工件编号或数量不符')
    test = suite[0]
    _same(test, run['test'], '批次任务')
    for k in ('script', 'manifest', 'part_sha256'):
        _sha(request[k], k)
    _same(request['part_sha256'], run['part_sha256'], '输入零件摘要')
    _sha(run['saved_sha256'], '保存副本')
    # All paths from receipts are compared lexically. Never open referenced
    # executables, external parts, saved copies, libraries or user files.
    argv = request['argv']
    _require(isinstance(argv, list) and len(argv) >= 9 and argv[2] == '-args'
             and argv[7:9] == ['0', '1'], '非单件批处理调用')
    kit = Path(argv[3])
    _require(Path(argv[5]) == files['suite'] and Path(argv[6]) == root / 'output'
             and Path(review['receipt']) == files['run'], '批处理目录归属冲突')
    _require(Path(test['part']).name == test['part'] and Path(request['part']) == Path(argv[4]) / test['part'],
             '批次源工件路径不符')
    _require(Path(run['saved_path']) == case / (docs['current']['part_name'] + '.prt'), '保存副本归属冲突')
    for field in [plan['implementation_path'], *(v['path'] for v in cfg['automatic_sources'].values())]:
        path = Path(field)
        _require(kit.is_absolute() and '..' not in path.parts and path.is_relative_to(kit), '资源不属于本次安装包')
    if 'setup' in test:
        _same(test['setup'], plan['process_lookup']['context'], '工艺上下文')
    for role, reference in test.get('selection', []):
        _same(reference, 'installed::' + Path(cfg['automatic_sources'][role]['path']).stem, '批次资源 ' + role)
    if 'target' in test:
        sources = docs['stages'].get('csv_frame', {}).get('steps', [])
        roles = {preflight.table_role(ev['source']) for ev in sources if ev.get('retained') is True}
        _require(len(roles) <= 1, '不能用单个目标摘要证明混合原表')
        role = next(iter(roles), 'frame')
        _same(test['target'], cfg['automatic_sources'][role]['sha256'], '批次目标工序表')
    _same(run['blank'], cfg['setup_binding']['blank'], '批次毛坯')
    _same(run['origin'], cfg['mcs_origin'], '批次坐标原点')
    _same(run['scope'], docs['current']['mode'], '批次范围')
    _same(run['replay'], docs['current']['replay'], '批次回放')
    _same(run['status'], plan['status'], '批次规划状态')
    for data in (run, review):
        _same(names, data['operations'], '批处理工序顺序')
        _same(data['stage'], 'verify', '批处理阶段')
    result['case'] = case.name
    result['input_part_sha256'] = request['part_sha256']
    return receipt


def _gun_reviews(audit, stages, data):
    """Rebuild from the already digest-checked CLSF even if both receipts lost a warning."""
    from types import SimpleNamespace
    import WorkbenchGunReview as gun
    copies = [dict(row, assessment=dict(row['assessment'], review=list(row['assessment']['review'])))
              for row in audit['operations']]
    gun.annotate(dict(audit, operations=copies), stages, SimpleNamespace(read_bytes=lambda: data))
    for row, expected in zip(audit['operations'], copies):
        _same(row['assessment']['review'], expected['assessment']['review'], row['id'] + ' 枪钻联核')


def _clsf(path, docs, result):
    """Cross-check only the small standard CLSF explicitly bound by stages.

    The absence of SPINDL in an operation is not evidence of modal carry-over.
    A FEDRAT value establishes token presence, not its use on a specific cut.
    """
    from WorkbenchSpindle import blocks
    file = path / 'cleanup.cls'
    digest = docs['stages']['cleanup'].get('clsf_sha256')
    _require(digest and file.is_file(), '缺少最终标准刀位或其摘要', 'incomplete')
    with file.open('rb') as stream:
        data = stream.read(_LIMIT + 1)
    _require(len(data) <= _LIMIT, '最终刀位超过小文件大小限制', 'incomplete')
    _require(hashlib.sha256(data).hexdigest() == digest, '最终刀位文件摘要不符', 'digest_mismatch')
    _gun_reviews(docs['parameters'], docs['stages'], data)
    sections = blocks(data.decode('gb18030').splitlines(), docs['current']['operations'], False)
    statements = {}
    missing = []
    for op in docs['parameters']['operations']:
        name, row = op['id'], op['record']
        section = sections[name]
        _same(section['core'][0], 'TOOL PATH/' + name + ',TOOL,' + row['tool'], name + ' 刀位刀具')
        if section['rpm']:
            _require(len(set(section['spindle'])) == 1, name + ' 主轴指令或方向冲突')
            _measure(section['rpm'][0], row['rpm'], name + ' SPINDL/RPM')
            statements[name] = dict(count=len(section['spindle']), command=section['spindle'][0])
        else:
            missing.append(name)
        metric = False
        observed = False
        for line in section['core']:
            if not line.startswith('FEDRAT/'):
                _require(not re.match(r'\s*(?:SPINDL|FEDRAT)\b', line, re.IGNORECASE),
                         name + ' 未识别的主轴或进给指令')
                continue
            match = re.fullmatch(r'FEDRAT/(MMPM,)?([0-9]+(?:\.[0-9]+)?)', line)
            _require(match is not None and (metric or match[1]), name + ' 刀位进给未声明 MMPM 或模式有变')
            metric = True
            rate = _finite(match[2])
            _require(rate > 0, name + ' 刀位进给无效')
            if math.isclose(rate, row['feed'], rel_tol=1.e-12, abs_tol=1.e-10):
                observed = True
        _require(observed, name + ' 标准刀位未见对应的切削进给设置', 'incomplete')
    result['standard_clsf'] = dict(spindle_statements=statements, missing_spindle=missing,
                                   operations_with_cut_feed=len(sections))


def _receipts(path, result):
    root = None
    if (len(path.parents) >= 5 and path.parent.name == 'Current'
            and path.parents[1].name == 'reports' and path.parents[3].name == 'output'):
        root = path.parents[4]
    elif (path / 'output').is_dir() or (path / 'nx.log').is_file() or (path / 'temp').is_dir():
        root = path
    if root:
        result['scope'] = 'batch'
        _logs(root, result)
        matches = [p for p in (root / 'output').glob('*/reports/Current/XC_*') if p.is_dir()]
        _require(matches, '未见批处理参数目录', 'no_receipts')
        _require(len(matches) == 1 and path in (root, matches[0]), '批处理报告目录不唯一或不匹配')
        path = matches[0]
    docs, hashes = {}, {}
    for name in _RECEIPTS:
        file = path / (name + '.json')
        if file.is_file():
            docs[name], hashes[name] = _read(file)
    missing = [key for key in _RECEIPTS if key not in docs]
    result['missing'] = missing
    _require(set(docs) - {'plan'}, '尚无参数回执', 'no_receipts')
    for phase, doc in docs.items():
        _require(doc.get('production_release', False if phase == 'plan' else None) is False
                 and doc.get('simulation_only', True) is True, phase + ' 试算标志缺失或冲突')
    for phase, keys in (('current', _HASHES), ('stages', ('preflight', 'prepath'))):
        if phase not in docs:
            continue
        for key in keys:
            field = _HASHES[key]
            if key in hashes and field in docs[phase]:
                _require(docs[phase][field] == hashes[key], phase + ' · ' + field, 'digest_mismatch')
        if 'preflight' in docs and 'preflight' in docs[phase]:
            _same(docs['preflight']['summary'], docs[phase]['preflight'], phase + ' 预检摘要')
    caps = _source(docs['plan']) if 'plan' in docs else {}
    for key in ('preflight', 'prepath'):
        if key in docs:
            _review_rows(docs[key], key, caps)
            result[key] = docs[key]['summary']
            result['missing_conditions'] = _conditions([i['record'] for i in docs[key]['items']])
    if 'preflight' in docs and 'prepath' in docs:
        _bound_plan(docs['preflight'], docs['prepath'])
    if 'current' in docs and not any(field in docs['current'] for field in _HASHES.values()):
        raise Issue('legacy_unbound', '未见当前参数文件摘要，无法核对归属')
    if root and (path.parents[2] / 'run.json').is_file():
        run = _read(path.parents[2] / 'run.json')[0]
        if run.get('complete') is False and run.get('error'):
            motion = docs.get('stages', {}).get('cleanup', {}).get('motion', {}).get('operations', {})
            result['motion_unconfirmed'] = [k for k, v in motion.items() if v.get('clear') is False]
            raise Issue('generation_failed', '批处理已回退或未完成 · ' + str(run.get('stage', '')))
    if 'preflight' in docs and not {'current', 'parameters', 'preflight_comparison'}.intersection(docs):
        state = 'prepath_only' if 'prepath' in docs else 'preflight_only'
        raise Issue(state, '尚无算后原生回读')
    _require(not missing, '回执不全', 'incomplete')
    for phase, keys in (('current', _HASHES), ('stages', ('preflight', 'prepath'))):
        _require('preflight' in docs[phase] and all(_HASHES[key] in docs[phase] for key in keys),
                 phase + ' 缺少摘要', 'incomplete')
    _complete(docs, caps, result)
    _bindings(docs, result)
    batch = _batch(root, path, docs, hashes, result) if root else None
    _clsf(path, docs, result)
    result['plan_sha256'] = hashes['plan']
    result['evidence_sha256'] = ncm.digest(hashes)
    return path, docs, batch, hashes


def _inspect(path, result):
    _receipts(path, result)
    differences = [str(k) for k, field in ((4003, 'stored_speed_differences'), (4004, 'stored_feed_differences'))
                   if result[field]]
    _require(not differences, 'UF' + '、UF'.join(differences) + ' 储存值与名义复算不符', 'nominal_mismatch')
    result['state'] = 'readback_complete_review'


def verify(path, *, expected_sha256=None):
    result = dict(scope='report_only', logs=[], simulation_only=True, production_release=False)
    try:
        _inspect(Path(path).resolve(), result)
        if expected_sha256 is not None:
            _require(expected_sha256 == result['evidence_sha256'], '指定证据摘要与本次回执不符', 'digest_mismatch')
    except Issue as exc:
        result.update(state=exc.state, reason=str(exc)[:400])
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError, RecursionError) as exc:
        result.update(state='invalid', reason=type(exc).__name__ + ' · ' + str(exc)[:400])
    return result


def _diagnostic(path):
    _require(path.is_file() and path.resolve() == path, '缺少本批独立回执或路径越界 ' + path.name, 'incomplete')
    return _read(path)


def _bore_shots(operations, state, plan, control):
    """Rebuild the trial evidence from the bound UF rows, not its stored claims."""
    import WorkbenchBoreFeedProof as bore
    import WorkbenchBoreFinish as finish
    import WorkbenchCsvBores as bores
    from WorkbenchCsvFrame import require_guard
    events = state['csv_frame']['steps'] + state['auxiliary']
    _require(len(events) == len(operations) == 4 and len(state['auxiliary']) == 1
             and not state['csv_frame'].get('failures'), '四道孔铣工序未完整留存')
    wall = finish._source(state)
    _require(finish.closes(state, wall), '精修前后孔铣工序、留量或刀位不完整')
    _unique_index(events, 'name', '孔铣实际执行')
    # The derived fourth pass is bound by finish.closes, outside the original CSV block.
    originals = _unique_index(state['csv_frame']['steps'], 'name', '原表孔铣')
    shots = []
    for index, (ev, op) in enumerate(zip(events, operations)):
        require_guard(ev)
        row, actual = op['record'], ev['actual']
        _require(ev['name'] == op['id'] == ev['full']['source'] and not ev.get('rolled_back')
                 and ev['full']['production_release'] is False and ev['full']['matched'] is True
                 and ev['full']['passed'] is True and ev['full']['parents'][2] == row['tool']
                 and ev['raw_diagnostics'] == [], '未绑定逐道独立回放或已回退')
        event = dict(ev, source=wall['source']) if index == 3 else ev
        bores.verify_depth(plan, event)
        if index < len(originals):
            bores.verify_preceding(event, originals, state['original_operations'])
        native = {v['id']: v for v in op['native']}
        keys = native.keys()
        _require(len(keys) == len(op['native']) and keys >= bore._REQUIRED | bore._TYPES.keys()
                 and keys & process._FEEDS.keys() == set(bore._FEEDS), '原生标识重复、缺少或进给槽位不符')
        inherited = sorted(k for k in bore._TYPES if native[k]['inherited'] is True)
        _require(not set(inherited).intersection((17, 4003, 4004, 4005, 4008)), '独立主轴或名义字段变为继承')
        values = {str(k): native[k]['value'] for k in bore._TYPES if k not in bore._NOMINAL}
        _require(all(type(values[str(k)]) is int for k in bore._INTS) and values['4013'] == 1
                 and all(values[str(k)] == 0 for k in (201, 4008, 4011, 4012, 4014, 4015, 7200, 19800))
                 and values['4009'] == values['4010'] == '', '孔铣主轴覆盖、补偿或优化设置不符')
        _require(all(values[str(k)][1] in {process._UNITS[u] for u in ('1', '3', '4')}
                     for k in bore._FEEDS), '孔铣进给单位不符')
        depth = 'level_count' if ev['depth_control'] == 'LevelCount' else 'depth_per_cut'
        drivers = dict(tool=row['tool'], uid=row['tool_id'], d=row['d'], z=row['flutes'],
                       step=actual[depth], stock=[actual[k] for k in
                           ('side_stock', 'floor_stock', 'top_offset', 'bottom_offset')],
                       required=sorted(keys), numbers=[native[k]['value'] for k in (1038, 1040)],
                       pattern=ev['depth_control'], prior=ev['prior'], inherited=inherited, values=values)
        after = [native[k]['value'] for k in bore._NOMINAL]
        before = control['shots'][index]['before'] if control else after
        shots.append(dict(name=op['id'], drivers=drivers, before=before, after=after))
    return shots


def _bore_batch(root, result, *, control=None, pinned=None):
    import WorkbenchBoreFeedProof as bore
    mode = 'sync' if control is not None else 'probe'
    folder, docs, batch, hashes = _receipts(root, result)
    _require(batch and root == folder.parents[4] and folder.resolve() == folder,
             '须指定独立批处理根目录且报告归属唯一')
    test, request = batch['suite'][0], batch['input']
    _require(result['matched'] == result['bound_operations'] == result['table_operations'] == 4
             and result['conditional_not_executed'] == 0 and result['unresolved_operations'] == 0,
             '四道原表孔铣未完整回读')
    for doc in (docs['current'], batch['run']):
        _require(doc['held'] == doc['pending'] == doc['unresolved'] == []
                 and doc['warnings'] == {}
                 and doc['replay']['passed'] == doc['operations']
                 and doc['replay']['pending'] == doc['replay']['transient'] == [], '存在未完成的工序或回放')
    for doc in (docs['current'], batch['run'], batch['review']):
        _same(doc['scan'], dict(stock=0, missing=0, boundary_or_nonmanifold_edges=0), '批次采样回执')
    trial_dir = folder / 'bore_feed'
    raw, raw_hash = _diagnostic(trial_dir / 'trial_report.json')
    saved, file_hash = _diagnostic(trial_dir / 'sealed.json')
    _require(raw['mode'] == saved['mode'] == mode, '诊断模式与所选批次冲突')
    plan, state, audit = docs['plan'], docs['stages'], docs['parameters']
    source, = [f['source'] for f in plan['process_lookup']['items'] if f['kind'] == 'blind_bore']
    selection = (test['target'], source['line'])
    _same(test['key'], selection[0][:12] + '_' + str(selection[1]), '孔表摘要与批次行号')
    _, records, route = bore._scope(plan, docs['preflight'], selection)
    sources = bore.sources(plan, request, selection, test, mode, pinned)
    batch_id = bore.batch_id(request, folder)
    if control:
        _require(pinned == bore.digest(control) == saved['reference'] == raw['reference'],
                 '同步未引用所指定的只读对照', 'digest_mismatch')
        bore.check_batch_control(control, batch_id, sources, root, test)
        _same(route, control['route'], '两批孔铣排程')
    _same([r['name'] for r in records], state['operations'], '孔铣排程顺序')
    _same(state['csv_frame']['steps'][0]['source']['csv_sha256'], selection[0], '开粗工序表')
    shots = _bore_shots(audit['operations'], state, plan, control)
    files = bore.read_exports(folder, state['operations'])
    paths, missing = bore.check_paths(shots, state, files, hashes['preflight'])
    rebuilt = dict(mode=mode, route=route, reference=pinned, paths=paths, standard_spindle_missing=missing,
                   shots=shots, production_release=False, simulation_only=True, sources=sources, batch=batch_id,
                   input_sha256=hashes['input'], suite_sha256=hashes['suite'], plan_sha256=hashes['plan'],
                   preflight_sha256=hashes['preflight'], prepath_sha256=hashes['prepath'])
    _same(raw, rebuilt, mode + ' 原始快照、来源和刀位')
    replay, replay_hash = _diagnostic(folder / 'current_full' / 'checks.json')
    _same(replay_hash, docs['current']['replay']['sha256'], '逐道独立回放摘要')
    bore.check_replay(replay, rebuilt)
    sealed = bore.seal(rebuilt, audit, control=control)
    sealed.update(trial_report_sha256=raw_hash, parameters_sha256=hashes['parameters'],
                  stages_sha256=hashes['stages'], replay_sha256=replay_hash)
    _same(saved, sealed, mode + ' 原生参数、继承或封存摘要')
    fingerprint = bore.digest(sealed)
    result.update(mode=mode, batch=batch_id, route=route, sources=sources, paths=paths,
                  standard_spindle_missing=missing, native=sealed['native'], sealed_sha256=fingerprint,
                  sealed_file_sha256=file_hash, trial_report_sha256=raw_hash)
    return sealed


def verify_bore(probe, sync=None, *, probe_sha256=None):
    """A successful probe can be pinned for a later isolated run. Neither mode authorizes NC."""
    result = dict(production_release=False, simulation_only=True, probe={})
    phase = 'probe'
    try:
        first = Path(probe).resolve()
        _require((first / 'output').is_dir(), '缺少对照批处理目录', 'incomplete')
        control = _bore_batch(first, result['probe'])
        if probe_sha256 is not None or sync is not None:
            _sha(probe_sha256, '指定对照')
            _require(probe_sha256 == result['probe']['sealed_sha256'], '指定对照摘要不符', 'digest_mismatch')
        if sync is None:
            result['state'] = 'bore_probe_review'
        else:
            phase = 'sync'
            second = Path(sync).resolve()
            _require(first != second and (second / 'output').is_dir(), '需另一独立同步批次', 'incomplete')
            candidate = result['sync'] = {}
            _bore_batch(second, candidate, control=control, pinned=probe_sha256)
            _require(candidate['nominal_pairs_matched'] == 4, '四道同步后储存值未全部相符')
            result.update(state='bore_pair_review', compared_operations=4, identical_clsf_files=8)
    except Issue as exc:
        result.update(state=exc.state, failed_phase=phase, reason=str(exc)[:400])
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError, RecursionError) as exc:
        result.update(state='invalid', failed_phase=phase, reason=type(exc).__name__ + ' · ' + str(exc)[:400])
    return result


def _bore_main(command, argv):
    parser = argparse.ArgumentParser(prog='verify_trial_parameters.py ' + command)
    parser.add_argument('probe', type=Path)
    pair = command == 'bore-pair'
    if pair:
        parser.add_argument('sync', type=Path)
    parser.add_argument('--probe-sha256', required=pair, help='Independently pinned sealed_sha256 from bore-probe')
    args = parser.parse_args(argv)
    result = verify_bore(args.probe, args.sync if pair else None, probe_sha256=args.probe_sha256)
    print(json.dumps(result, ensure_ascii=True, allow_nan=False, sort_keys=True))
    return 0 if result['state'] in ('bore_probe_review', 'bore_pair_review') else 2


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ('bore-probe', 'bore-pair'):
        return _bore_main(argv[0], argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--expected-sha256', help='Previously recorded evidence_sha256 for this same trial')
    args = parser.parse_args(argv)
    result = verify(args.directory, expected_sha256=args.expected_sha256)
    print(json.dumps(result, ensure_ascii=True, allow_nan=False, sort_keys=True))
    return 0 if result['state'] == 'readback_complete_review' else 2


if __name__ == '__main__':
    raise SystemExit(main())
