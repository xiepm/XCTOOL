"""Read-only reconciliation of local NX receipts with the shipped CSV inventory.

python -B scripts/template_evidence.py --output D:/Review D:/Batch1 D:/Batch2

Use the folder containing plan.json, or a parent of several such folders. No
NX session, historical coverage totals, or fuzzy name matching are involved.
Optional --matches accepts a CSV from tests/CouponMatch.py. This supplies only
lookup information, never an additional binding, toolpath, or simulation.
Optional --rear-copies takes exact P4Batch example folders. Their reopened
results are listed separately and do not upgrade Current or double-offset counts.
The output is a local review, not a production release or a new CAM contract.
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
from html import escape
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULES = 'src' if (ROOT/'src'/'WorkbenchPaths.py').is_file() else 'dist/v0523'
sys.path[:0] = [str(ROOT / p) for p in ('scripts', MODULES, 'runtime/xc', 'runtime/p08')]
import parameter_catalog
import WorkbenchLabels as labels
import WorkbenchCsv as wc
import WorkbenchCurrent as current


def inventory():
    """Validate source bytes, physical lines, aliases and pinned native mappings."""
    data = parameter_catalog.catalog()
    native = wc.native_map()
    result = {}
    for r in data['rows']:
        table = data['tables'][r['t']]
        block = data['blocks'][r['b']] if r['b'] is not None else {}
        fields = dict(zip(table['keys'], r['a']))
        key = table['digest'], r['l'], r['h']
        if key in result:
            raise ValueError('重复的原表行标识')
        target = wc.native_key(dict(fields=fields, source=dict(sha256=key[0], line=key[1])))
        result[key] = dict(table=table['name'], path=table['path'], block=block.get('line'),
                           family=table['role'], condition=block.get('name', ''), fields=fields,
                           target=target, native=native.get(target, {}))
    return result


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def local_id(name):
    # Reject path components even when reviewing Windows receipts on Linux.
    require(isinstance(name, str) and name not in ('', '.', '..')
            and not set(name).intersection('/\\:\0'), '无效的回执文件标识')
    return name


def identity(source):
    line = source.get('line')
    if type(line) is int and line > 0:
        return source.get('csv_sha256'), line, source.get('row_sha256')


def coupon_lookups(path, catalog):
    if not path:
        return {}
    result = {}
    with path.open(encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            key = r['digest'], int(r['operation_line']), r['row_sha256']
            require(key in catalog and key not in result, '试件匹配清单重复或与原表版本不符')
            item = catalog[key]
            require(r['table'] == item['table'] and r['operation'] == item['fields']['name']
                    and r['tool'] == item['fields']['tool_name']
                    and (item['block'] is None or int(r['block']) == item['block']), '试件匹配清单来源冲突')
            status = 'error' if r['observed'].startswith('ERROR') else r['match']
            require(status in ('matched', 'selected', 'dimension_candidate', 'unmatched', 'error'),
                    '试件匹配状态未知')
            result[key] = status, r['case']
    return result


def lookup_stages(plan, catalog):
    """Preserve the selected feature and tool decision even if execution never starts."""
    for item in plan.get('process_lookup', {}).get('items', []):
        ref = item.get('source') or {}
        if item.get('state') != 'csv' or not item.get('feature_id'):
            continue
        for step in item.get('stages', []):
            key = identity(step)
            if key in catalog and ref.get('sha256') == key[0] and (
                    catalog[key]['block'] is None or
                    type(ref.get('line')) is int and ref['line'] == catalog[key]['block']):
                yield key, item['feature_id'], step


def matches(plan, catalog):
    """Match a *selected* CSV stage. Inventory entries and similar blocks do not count."""
    return {(key, feature) for key, feature, _ in lookup_stages(plan, catalog)}


def level_range(folder, ev, path):
    """ZLevel uses SetRangeDepth. Verify the cut endpoint in the hashed single-operation CLS."""
    import WorkbenchCsvSlot as slot
    import WorkbenchP4Motion as motion
    plan = read(folder / 'plan.json')
    row, = [r for r in plan['process_lookup']['items'] if r['feature_id'] == ev['feature']]
    source = ev['source']
    require(source in row['stages'] and ev['full']['part_tags'] == [plan['analysis']['body_tag']],
            '切削层原表或加工实体不符')
    if source['csv_sha256'] == slot.TABLE:
        require(source['line'] in slot.HASHES and row['face_tags'] == ev['geom_tags']
                and slot.validate_volume(plan, [row]), '通腰槽区域不符')
        key = 'bottom_offset'
    else:
        import WorkbenchCsvNotch as notch
        import WorkbenchCsvChamfer as ch
        spec = notch.model(plan['analysis'])
        require(source['csv_sha256'] == notch.HASH and source['process_type'] == '105'
                and ch.eligible(plan['workbench_binding']['resources'], row)
                and row['kind'] == 'exterior' and ev['feature'] == 'EXTERIOR'
                and row['dimensions']['seed_face_tags'] == [spec['top']]
                and ev['geom_tags'] == spec['walls'], 'D4 清角的原表、七边轮廓或参考面不符')
        key = 'cut_level_bottom_offset'
    tool, = [t for t in read(folder / 'stages.json')['tools'] if t['source_id'] == ev['tool']]
    lines = path.read_text(encoding='gb18030').splitlines()
    headers = [line for line in lines if line.startswith('TOOL PATH/')]
    require(headers == ['TOOL PATH/' + ev['name'] + ',TOOL,' + tool['name']] and lines[0] == headers[0]
            and lines.count('END-OF-PATH') == 1 and lines[-1] == 'END-OF-PATH'
            and float(source['parameter_source'][key]) == ev['writes'][key],
            '切削层刀位、刀具或原表底部偏置不符')
    # Reuse NX execution checks for pinned tool identity, part/fixture guards,
    # zero tool Z shift, fixed MSYS and the minimum absolute Z vs the exit face.
    motion.frame_centerline(lines[1:], tool, ev, plan['analysis']['bounds'])
    return key


def binding(folder, ev, item, names):
    """Check original inputs against pinned CSV fields, then actual NX readback and CLS."""
    r = ev['source']
    fields, native = item['fields'], item['native']
    name = local_id(ev['name'])
    require(names[name] == 1 and ev.get('retained') is True and not ev.get('error')
            and not ev.get('rolled_back'), '工序未唯一保留')
    require(r['parameter_source'] == fields and r['title'] == fields['name']
            and r['tool'] == fields['tool_name'] and r['process_type'] == fields['process_type'],
            '模板参数来源不符')
    require(native and r.get('nx_subtype') is True and r.get('unique_tool') is True and ev.get('tool')
            and (r['template'], r['subtype']) == item['target'] and r['native_sha256'] == native['sha256']
            and ev.get('native_builder', ev.get('builder')) == r['nx_builder'] == native['builder'],
            '刀具、原生模板或构造器不符')
    actual = ev['actual']
    require(all(type(v) in (float, int) and 0 < v < math.inf
                for v in (actual['spindle_rpm'], actual.get('cut_feed', actual.get('feed')), ev['length'])),
            '缺少主轴、进给回读或有效刀路长度')
    path = folder / (name + '.cls')
    require(digest(path) == ev['clsf_sha256'], '单刀 CLS 指纹不符')
    import WorkbenchCsvSlot as slot
    import WorkbenchCsvNotch as notch
    level_key = None
    if r['csv_sha256'] == slot.TABLE or (r['csv_sha256'] == notch.HASH and r['process_type'] == '105'):
        level_key = level_range(folder, ev, path)
    for k, raw in ev.get('writes', {}).items():
        if k == level_key and k not in actual:
            continue  # SetRangeDepth was checked above. Tool Zoffset is a different quantity.
        # Legacy builder dictionaries may require a UF code translation. Do not
        # claim a field-level check for a value absent from the named readback.
        value = raw.get('applied') if isinstance(raw, dict) else raw
        if isinstance(value, (float, int)) and (k in actual or not isinstance(raw, dict)):
            require(abs(actual[k] - value) < 1.e-5, '原生回读与写入不符 ' + k)


def checks(folder, state, info):
    path = folder / 'current_full' / 'checks.json'
    require(digest(path) == info['replay']['sha256'], '回放指纹不符')
    qc = read(path)
    names = info['operations']
    require(names and len(set(names)) == len(names) and names == state['operations'] == qc['expected']
            and set(names) == set(qc['checks']), '工序顺序、名称或范围不符')
    return qc['checks']


def replay(name, q, info, body):
    return (q.get('verified') is True and current.replay_valid(name, q, body)
            and name in info['replay']['passed'] and name not in info['replay']['pending']
            and name not in info['replay']['transient'] and name not in info['held']
            and q.get('after_sha256') == q.get('source_sha256') == q.get('original_clsf'))


def _bore_finish(folder, state, info, plan, qc, *, streaming_only=False):
    """Re-read the 3+1 evidence using this kit's pre-regeneration checks. No NX or regeneration."""
    key = 'REST_BORE_01'
    if key not in state['operations'] and not any(e.get('name') == key for e in state.get('auxiliary', [])):
        return
    # The existing independent section validator materializes the entire IPW.
    require(not streaming_only, '孔壁截面复查需完整 IPW，轻量调度保留待核')
    parents = ['CV_01_01', 'CV_01_02', 'CV_01_03']
    child, = state['auxiliary']
    require(state['operations'] == parents + [key] and state['original_operations'] == parents
            and child['name'] == key and child['derived_from'] == parents[-1] and 'source' not in child
            and state['final_verification'] == 'cleanup', '孔壁精修与三道原表的执行顺序或来源不符')
    # An older WorkbenchCurrent can omit the bore checks entirely. A cached
    # module from another kit must never certify these files.
    try:
        import WorkbenchDatum as datum
        import WorkbenchBoreFinish as finish
        import WorkbenchBoreCircle as circle
        require(all(Path(m.__file__).resolve().parent == (ROOT / MODULES).resolve()
                    for m in (current, datum, finish, circle)), '孔壁精修核验模块不属于本版独立包')
        # This also rebinds the CSV rows, both IPWs, two probe offsets before
        # and after finishing, the full circle and all five radial sections.
        refs = datum._read_recalculation(folder.resolve())
        require(refs['info'] == info and refs['state'] == state and refs['plan'] == plan
                and list(refs['csv']) == parents and refs['entries'][key] == child,
                '孔壁精修与独立回读的批次或原表不符')
        require((folder / 'cleanup' / 'fine.json').is_file(), '孔壁精修缺少细档探测')
        full, checked = child['full'], qc[key]
        _copy_checks(folder / 'csv_full', child, full)
        _copy_checks(folder / 'current_full', child, checked)
        require(full['part_tags'] == checked['part_tags'] and full['guard_tags'] == checked['guard_tags']
                and digest(folder / 'current_full' / (key + '_after.cls')) == child['clsf_sha256'],
                '孔壁精修复查对象或复查后刀位不符')
    except (ImportError, ArithmeticError) as exc:
        raise ValueError('无法复核本版孔壁精修 · ' + str(exc)) from exc


def clean_batch(folder, state, info, plan, qc, *, streaming_only=False):
    """Keep original IPW sampling and optional denser sampling distinct."""
    names = info['operations']
    raw = state.get('csv_frame', {})
    source_names = [e['name'] for e in raw['steps']]
    require(not raw.get('failures') and raw.get('planned') == len(raw['steps'])
            and len(source_names) == len(set(source_names)) and set(source_names) <= set(names)
            and all(e.get('retained') and not e.get('rolled_back') for e in raw['steps']), '原表工序不完整')
    require(info['production_release'] is False and info['warnings'] == {}
            and all(info[k] == [] for k in ('pending', 'held', 'unresolved'))
            and info['replay']['passed'] == names and not info['replay']['pending']
            and not info['replay']['transient'], '同批仍有警告或待核项')
    if folder.parent.name == 'Current' and folder.parent.parent.name == 'reports':
        run_file = folder.parent.parent.parent / 'run.json'
        if run_file.is_file():
            run = read(run_file)
            if 'test' in run:
                require(run.get('complete') is True and not run.get('error') and
                        all(run[k] == info[k] for k in ('operations', 'scan', 'pending', 'warnings',
                                                        'unresolved', 'held', 'replay')), '外层回执未完成或不符')
    require(digest(folder / 'report.html') == info['report_sha256'], '报告指纹不符')
    _bore_finish(folder, state, info, plan, qc, streaming_only=streaming_only)
    summary = current.summarize(state)
    require(not summary['warnings'] and not summary['pending'] and summary['unresolved'] == [],
            '原生检查、末道留量或运动未通过')
    require(all(replay(n, qc[n], info, plan['analysis']['body_tag']) for n in names), '同批复查未通过')
    require(all(v['passed'] for v in state.get('passages', [])), '通道检查未通过')
    stage = local_id(state['final_verification'])
    end = state[stage]
    require(end['status'] == 'MESH_GENERATED' and end['clsf_sha256'] == digest(folder / (stage + '.cls')),
            '最终刀位不符')
    motion = end['motion']
    require(set(motion['operations']) == set(names) and all(v['clear'] for v in motion['operations'].values()),
            '运动范围不全')
    mesh = digest(folder / stage / 'final_ipw.json')
    require(mesh == end['mesh']['file_sha256'], 'IPW 指纹不符')
    faces = {str(f['tag']) for f in plan['analysis']['faces']}
    fields = ('stock', 'missing', 'boundary_or_nonmanifold_edges')
    require(faces and all(info['scan'][k] == 0 for k in fields), '残料、疑似缺料或非流形边')
    fine = folder / stage / 'fine.json'
    scans = [end['residual']]
    if fine.exists():
        scans.append(read(fine))
    if info.get('fixed_axis'):
        require(info['fixed_axis']['simulation_clear'] is True and fine.exists(), '定轴双档检查不全')
    # WorkbenchP4Probe deliberately keeps quality_pass=False. This checks the
    # archived sampling scope only and never authorizes dimensional acceptance.
    for scan in scans:
        require(scan['mesh_sha256'] == mesh and set(scan['faces']) == faces
                and all(q['count'] > 0 for q in scan['faces'].values())
                and all(scan[k] == 0 for k in fields), 'IPW 采样不完整或结果非零')
    if len(scans) > 1:
        require(0 < scans[1]['offset_mm'] < scans[0]['offset_mm'], '双档采样偏移不符')
    return mesh, len(scans)


ERRORS = (ValueError, TypeError, OSError, KeyError, IndexError, AttributeError, ArithmeticError)
LEVELS = ('未见命中', '仅检索', '执行待核', '原表刀路', '原表回放', '同批仿真', '同批双档仿真')


def audit(folder, catalog, *, attempts=None, streaming_only=False):
    """Return the legacy best-per-row view. Optionally keep every lookup and attempt."""
    plan = read(folder / 'plan.json')
    stages = list(lookup_stages(plan, catalog))
    found = Counter((key, feature) for key, feature, _ in stages)
    decisions = {(key, feature): step for key, feature, step in stages}
    rows = {key: dict(level=1, folder=str(folder)) for key, _ in found}
    lookups = []
    if attempts is not None:
        plan_sha = digest(folder / 'plan.json')
        for key, feature, step in stages:
            lookups.append((key, dict(level=1, folder=str(folder), feature=feature, plan=plan_sha,
                                      unique_tool=step.get('unique_tool'), equivalent=bool(step.get('equivalent')))))
        attempts.extend(lookups)
    stage_file = folder / 'stages.json'
    if not stage_file.exists():
        return rows, [], '仅计划'
    stage_bytes = stage_file.read_bytes()
    stage_sha = hashlib.sha256(stage_bytes).hexdigest()
    state = json.loads(stage_bytes)
    del stage_bytes
    names = Counter(state['operations'])
    raw = state.get('csv_frame', {})
    steps = raw.get('steps', [])
    failures = raw.get('failures') or {}
    for _, hit in lookups:
        feature = hit['feature']
        hit['stages'] = stage_sha
        if feature in failures:
            hit['failure'] = failures[feature] or '该特征执行失败'
    ids = Counter(e['name'] for e in steps)
    children = defaultdict(list)
    for ev in state.get('auxiliary', []):
        if ev.get('derived_from') and ev.get('retained') and ev['name'] in names:
            children[ev['derived_from']].append(ev['name'])
    # Never assign a default recipe, rest pass or unbound operation to a CSV row.
    outside = []
    for ev in current.source_entries(state):
        if ev.get('name') in names and ev['name'] not in ids:
            kind = '派生精修' if ev.get('derived_from') else ('补充工艺' if ev.get('stage') else '非原表或未绑定')
            outside.append([folder, ev['name'], kind, ev.get('derived_from', ''), ev.get('tool', '')])
    if not steps:
        return rows, outside, '无逐行执行回执'
    info, qc, mesh, scans, reason = {}, {}, '', 0, ''
    unchanged = True
    try:
        info = read(folder / 'current.json')
        unchanged = 'stages_sha256' not in info or info['stages_sha256'] == stage_sha
        require(unchanged, '工序回执指纹不符')
        qc = checks(folder, state, info)
        mesh, scans = clean_batch(folder, state, info, plan, qc, streaming_only=streaming_only)
    except ERRORS as e:
        reason = str(e)
    for ev in steps:
        src = ev.get('source') or {}
        key = identity(src)
        name = ev.get('name')
        if key not in catalog or ev.get('derived_from'):
            outside.append([folder, name, '来源不符或派生工艺', ev.get('derived_from', ''), ev.get('tool', '')])
            if attempts is not None and key in catalog:
                attempts.append((key, dict(level=0, scope='派生工艺', folder=str(folder), derived=name,
                                           name=name, stages=stage_sha, plan=plan_sha, reason='不可计作原表执行')))
            continue
        data = dict(level=2, folder=str(folder), name=name, stages=stage_sha,
                    feature=ev.get('feature'), reason=reason, tool=ev.get('tool'),
                    derived=','.join(children.get(name, ())), equivalent=bool(src.get('equivalent')))
        if attempts is not None:
            data.update(plan=plan_sha, assisted=bool(children or state.get('retained_repair_count')))
            if ev.get('error') or ev.get('rolled_back'):
                data['failure'] = ev.get('error') or failures.get(ev.get('feature')) or '工序已回滚'
            check = qc.get(name) or {}
            if check.get('passed') is False or check.get('error'):
                data['failure'] = check.get('error') or '单刀回放失败'
            if isinstance(info, dict) and isinstance(info.get('scan'), dict):
                data['scan'] = info['scan']
                if any(type(v) in (int, float) and v > 0 for k, v in data['scan'].items()
                       if k in ('stock', 'missing', 'boundary_or_nonmanifold_edges')):
                    data['scan_failure'] = True
        try:
            require(unchanged, '工序回执指纹不符')
            require(ids[name] == 1 and found[key, ev['feature']] == 1, '缺少同一特征的唯一原表绑定')
            decision = decisions[key, ev['feature']]
            require(('unique_tool' not in decision or decision['unique_tool'] is True)
                    and all(decision[k] == src.get(k) for k in ('tool', 'equivalent') if k in decision),
                    '计划选刀和执行来源不符')
            item = catalog[key]
            binding(folder, ev, item, names)
            data.update(length=ev['length'], cls=ev['clsf_sha256'])
            if item['target'] != (item['fields']['template'], item['fields']['subtype']):
                data.update(redirect=True)
                raise ValueError('旧模板转接，单列替代刀路')
            data['level'] = 3
            if qc:
                q = qc[name]
                full = ev.get('full')
                if full is not None:
                    require(full.get('passed') is True and full.get('source') == name
                            and full.get('source_sha256') == ev['clsf_sha256'], '首次单刀复核未通过')
                require(replay(name, q, info, plan['analysis']['body_tag'])
                        and q['source_sha256'] == ev['clsf_sha256'], '单刀回放未通过或刀位变化')
                data['level'] = 4
                if scans:
                    data.update(level=4 + scans, mesh=mesh)
        except ERRORS as e:
            data['reason'] = str(e)
        if attempts is not None:
            attempts.append((key, dict(data)))
        previous = rows.get(key, {})
        best = data if data['level'] > previous.get('level', 0) else previous
        best['redirect'] = bool(previous.get('redirect') or data.get('redirect'))
        rows[key] = best
    return rows, outside, reason or '已检查'


def _copy_ipw(folder, names, counts, offset):
    material = read(folder / 'material.json')
    scan = read(folder / 'comparison.json')
    mesh = digest(folder / 'final_ipw.json')
    require(material['status'] == 'MESH_GENERATED' and material['production_release'] is False
            and [x['name'] for x in material['operations']] == names
            and all(x['status'] == 'GENERATED' for x in material['operations'])
            and mesh == material['mesh']['file_sha256'] == scan['mesh_sha256']
            and scan['offset_mm'] == offset > 0 and scan['sample_count'] == sum(counts.values()) > 0
            and {t: q['count'] for t, q in scan['faces'].items()} == counts
            and all(q['count'] > 0 and q['stock'] == q['missing'] == [] for q in scan['faces'].values())
            and scan['stock'] == scan['missing'] == scan['boundary_or_nonmanifold_edges'] == 0,
            '副本材料去除、测点或网格不一致')
    return mesh, material['profile']['ipw']['needle_count']


def _copy_checks(folder, step, proof):
    import WorkbenchP4Audit as audit
    name = local_id(step['name'])
    require(audit._verified_entry(name, proof) and proof['production_release'] is False
            and proof['source_sha256'] == step['clsf_sha256']
            and proof['allowances'] == dict(PartStock=0., FloorStock=0., WallStock=0., CheckStock=0.)
            and all(digest(folder / (name + '_' + k + '.cls')) == proof[k + '_sha256']
                    for k in ('source', 'verification', 'returned')), '副本原始、复核或返回刀位不符')


def reopened_rear(folder, catalog):
    """Separate evidence for the shipped pre-bored rear example. Never synthesize Current records."""
    import WorkbenchP4Audit as audit
    import WorkbenchP4Recheck as qc
    import WorkbenchP4Batch as batch
    import WorkbenchP4Motion as motion
    import WorkbenchRimRows as rims
    import WorkbenchCsvBores as bores
    import WorkbenchSpindle as spindle
    review = folder / 'review'
    sampling = review / 'sampling'
    require(not (folder / 'current.json').exists() and not (folder / 'failure.txt').exists()
            and not list(review.rglob('*error.txt')), '副本模式冲突或记录有错误')
    host = folder.parent / 'host.json'
    if host.is_file():
        run = read(host)
        require(run['exit_code'] == 0 and run['unchanged'] is True
                and run['steps'] == {'plan': 0, 'worker': 0}
                and run['inputs'] == digest(host.with_name('inputs.json')), '副本批处理未正常退出')
    job = read(folder / 'request.json')
    plan = read(folder / 'plan.json')
    state = read(folder / 'stages.json')
    report = read(review / 'receipt.json')
    reopen = read(review / 'reopen.json')
    signature = job['signature']
    require(job['mode'] == 'original_templates' and not job.get('profile')
            and signature['resources']['hole']['sha256'] == rims.STEEL
            and signature['only_holes'] and signature['prebore']['name'] == 'XC_PREBORE_BLANK'
            and signature == batch.signature(plan) and bores.independent(plan)
            and job['sha256'] == digest(ROOT / 'examples/XC067_REAR.prt'), '原表、例件或预钻几何不符')
    require(audit.verified(report) and reopen['persisted'] and report['code'] == digest(Path(qc.__file__))
            and report['audit_code'] == digest(Path(audit.__file__))
            and report['sha256'] == reopen['sha256'] == digest(folder / 'P4_TEST.prt')
            and report['native_sha256'] == reopen['native_sha256'] == digest(folder / 'stages.json')
            and all(r['production_release'] is False for r in (report, reopen, state)), '副本、重开或代码指纹不符')
    names = state['operations']
    raw = state['csv_frame']
    steps = raw['steps']
    summary = current.summarize(state)
    require(not state['rows'] and state['final_verification'] == 'original' and not raw.get('failures')
            and not summary['warnings'] and not summary['pending'] and summary['unresolved'] == []
            and not summary['recut_count'] and names == state['original_operations'] == report['expected']
            and names == [e['name'] for e in steps] == [x['name'] for x in reopen['checks']]
            and len(set(names)) == len(names) == raw['planned'] == reopen['count'] == reopen['expected'] > 0,
            '副本的原表、刀具或工序范围不完整')
    end = state['original']
    require(end['status'] == 'MESH_GENERATED' and not end.get('error')
            and end['motion'] == motion.inspect(folder/'original.cls', state, plan['analysis']['bounds'])
            and list(end['motion']['operations']) == names
            and end['clsf_sha256'] == report['clsf'] == digest(folder / 'original.cls')
            == digest(review / 'reopened.cls') == digest(sampling / 'uniform_after.cls')
            == digest(sampling / 'uniform_after_end.cls') and __debug__
            and '未核实' not in spindle.summary(review, report, state), '副本刀位、主轴或运动范围不符')
    found = matches(plan, catalog)
    require(len(found) == len(names) and found == {(identity(step['source']), step['feature']) for step in steps},
            '副本工序没有逐项匹配')
    keys = []
    for step, saved in zip(steps, reopen['checks'], strict=True):
        key = identity(step['source'])
        name = step['name']
        check = report['checks'][name]
        require((key, step['feature']) in found and key[0] == rims.STEEL and not step.get('derived_from')
                and saved['valid'] and saved['tool_matches'] and saved['csv_source_verified'] and saved['path']
                and saved['feature'] == step['feature'] and abs(saved['length'] - step['length']) < 1.e-5
                and check['original_codes'] == [] and check['original_clsf'] == step['clsf_sha256']
                and step['full']['part_tags'] == [plan['analysis']['body_tag']], '副本工序重开未确认')
        item = catalog[key]
        require(item['target'] == (item['fields']['template'], item['fields']['subtype']), '副本模板转接')
        binding(folder, step, item, Counter(names))
        _copy_checks(folder / 'csv_full', step, step['full'])
        _copy_checks(review, step, check)
        keys.append(key)
    require(digest(folder/'samples.json') == digest(sampling/'samples.json') and
            end['residual'] == read(folder/'original/comparison.json'), '副本测点或原始残料记录不符')
    counts = {t: len(q) for t, q in read(folder / 'samples.json').items()}
    require(set(counts) == {str(f['tag']) for f in plan['analysis']['faces']}, '测点没有覆盖全部面')
    offset = end['residual']['offset_mm']
    original, low = _copy_ipw(folder / 'original', names, counts, offset)
    repeated, high = _copy_ipw(sampling / 'uniform_after', names, counts, offset)
    require(original == end['mesh']['file_sha256'] and high > low > 0, '副本没有加密复查')
    return dict(keys=keys, names=names, original=original, repeated=repeated, samples=sum(counts.values()),
                offset=offset, receipt=digest(review/'receipt.json'), part=report['sha256'])


def rear_report(paths, output, catalog):
    count = set()
    with (output/'reopened.csv').open('w', encoding='utf-8-sig', newline='') as f:
        out = csv.writer(f)
        out.writerow(['副本', '核查', 'csv_sha256', 'line', 'row_sha256', '工序', '原始IPW', '重开IPW',
                      '测点', '同一偏移mm', '重开回执', '副本指纹'])
        for path in dict.fromkeys(p.resolve() for p in paths):
            try:
                proof = reopened_rear(path, catalog)
            except ERRORS as exc:
                out.writerow([path, '待核 ' + str(exc), *['']*10])
                continue
            for k, name in zip(proof['keys'], proof['names'], strict=True):
                count.add(k)
                out.writerow([path, '副本重开复核', *k, name, proof['original'], proof['repeated'],
                              proof['samples'], proof['offset'], proof['receipt'], proof['part']])
    return len(count)


def discover(paths):
    # Include previews lacking stages.json, but never join files across folders.
    seen = set()
    for root in paths:
        if not root.is_dir():
            raise ValueError('找不到回执目录 ' + str(root))
        for plan in sorted(root.rglob('plan.json')):
            folder = plan.parent.resolve()
            if folder not in seen:
                seen.add(folder)
                yield folder


def receipt_names(folder):
    """Show observed names separately. Never infer missing historical labels."""
    import re
    import WorkbenchProcess as process
    import WorkbenchStations as stations
    info = read(folder/'current.json')
    require(digest(folder/'stages.json') == info['stages_sha256'], '工序回执已变化')
    state = read(folder/'stages.json')
    order = info['operations']
    before = (folder/'before_labels.cls').read_bytes()
    named = (folder/'named.cls').read_bytes()
    require([s.decode('ascii') for s in re.findall(rb'(?m)^TOOL PATH/([^,\r\n]+),TOOL,', before)]
            == order == state['operations'] and hashlib.sha256(named).hexdigest() == info['named_cls_sha256'],
            '工序顺序或命名刀位文件不符')
    require(process.verify_headers(before, named, info['labels']) == info['label_encoding'],
            '命名刀位编码不符')
    paths = stations.captions(info)
    require(list(paths) == order, '缺少连续装夹记录')
    prefix = (info.get('program') or {}).get('label')
    return {key: (prefix + ' / ' if prefix else '') + title for key, title in paths.items()}


def export(roots, output, matches_csv=None, rear_copies=None, *, catalog=None, on_attempt=None, streaming_only=False):
    catalog = inventory() if catalog is None else catalog
    lookup = coupon_lookups(matches_csv, catalog)
    output.mkdir(parents=True, exist_ok=True)
    best, hits, evidence = {}, Counter(), Counter()
    runs = Counter()
    programs = []
    with (output / 'outside.csv').open('w', encoding='utf-8-sig', newline='') as f, \
            (output / 'receipts.csv').open('w', encoding='utf-8-sig', newline='') as r:
        other, log = csv.writer(f), csv.writer(r)
        other.writerow(['回执', '工序', '类别', '派生自', '刀具', '程序与装夹工序路径'])
        log.writerow(['回执', '关联行', '原表刀路', '单刀回放', '同批通过', '其他工序', '同批复核', '名称核对'])
        for folder in discover(roots):
            runs['批次'] += 1
            attempts = [] if on_attempt else None
            try:
                rows, outside, reason = audit(folder, catalog, attempts=attempts, streaming_only=streaming_only)
            except ERRORS as e:
                runs['读取失败'] += 1
                log.writerow([folder, 0, 0, 0, 0, 0, '读取失败 ' + str(e), '未核对'])
                for key, event in attempts or ():
                    on_attempt(key, dict(event, level=min(2, event['level']), reason='读取失败 ' + str(e)))
                continue
            for key, event in attempts or ():
                on_attempt(key, event)
            try:
                names = receipt_names(folder)
                programs.extend([folder, i, key, caption] for i, (key, caption) in enumerate(names.items(), 1))
                checked = str(len(names)) + ' 道原工序键、装夹和命名刀位一致'
            except ERRORS as e:
                names, checked = {}, '未核对 ' + str(e)
            other.writerows([*row, names.get(row[1], '')] for row in outside)
            log.writerow([folder, len(rows), *(sum(d['level'] >= i for d in rows.values())
                                               for i in (3, 4, 5)), len(outside), reason, checked])
            for key, d in rows.items():
                hits[key] += 1
                evidence[key] += int(d['level'] >= 3)
                if d['level'] > best.get(key, {}).get('level', 0):
                    best[key] = dict(d, named_path=names.get(d.get('name'), ''))
    with (output / 'programs.csv').open('w', encoding='utf-8-sig', newline='') as f:
        ordered = csv.writer(f)
        ordered.writerow(['回执', '执行序号', '工序ID', '程序与装夹工序路径'])
        ordered.writerows(programs)
    counts = defaultdict(Counter)
    with (output / 'operations.csv').open('w', encoding='utf-8-sig', newline='') as f:
        out = csv.writer(f)
        out.writerow(['类别', '模板', '原文件', '块行', '条件', 'csv_sha256', 'line', 'row_sha256',
                      '工序', '原指定刀具', '原生模板', '原子类型', '最佳证据', '关联批次', '刀路批次',
                      '特征', '工序ID', '实际刀具ID', '等效选刀', '旧版转接', '另有派生工序',
                      '长度mm', 'CLS指纹', 'IPW指纹', 'stages指纹', '回执目录', '待核原因',
                      '离线试件匹配', '试件编号', '双语工艺表', '原表工序名与行号',
                      '工序简称', '程序与装夹工序路径'])
        for key, item in catalog.items():
            d = best.get(key, {})
            status, case = lookup.get(key, ('', ''))
            fields, level = item['fields'], d.get('level', int(status == 'matched'))
            counts[item['table'], key[0]][level] += 1
            out.writerow([item['family'], item['table'], item['path'], item['block'], item['condition'],
                          *key, fields['name'], fields['tool_name'], fields['template'], fields['subtype'],
                          LEVELS[level], hits[key], evidence[key],
                          *(d.get(k, '') for k in ('feature', 'name', 'tool', 'equivalent', 'redirect',
                                                  'derived', 'length', 'cls', 'mesh', 'stages', 'folder', 'reason')),
                          status, case, labels.resource(item['table'], key[0]),
                          *parameter_catalog.row_titles(fields, key[0], key[1]), d.get('named_path', '')])
    total = sum(counts.values(), Counter())
    matched = Counter(status for status, _ in lookup.values())
    text = ('<p>另查 %d 个试件工序行，命中 %d，尺寸候选 %d，仅选中 %d，未命中 %d，读取失败 %d。'
            '只把 matched 计为检索命中。实际执行取同一批次中的独立证据。</p>' %
            (len(lookup), matched['matched'], matched['dimension_candidate'], matched['selected'],
             matched['unmatched'], matched['error'])) if lookup else ''
    if rear_copies:
        n = rear_report(rear_copies, output, catalog)
        text += ('<p><a href="reopened.csv">预钻反面例件重开复核</a>单列 %d 个原表行。'
                 '同一偏移下重开加密复查，未并入下表的 Current 回放或双档采样。</p>' % n)
    def tr(label, nums):
        return '<tr><th>' + escape(label) + '</th>' + ''.join(
            '<td>%d</td>' % x for x in [sum(nums.values())] + [nums[i] for i in range(len(LEVELS))]) + '</tr>'
    html = ('<!doctype html><html lang="zh"><meta charset="utf-8"><title>原表工序执行复核</title>'
            '<style>body{font:15px system-ui;margin:2em;color:#17354b}table{border-collapse:collapse}'
            'td,th{padding:.45em;border:1px solid #c5d5dc}td{text-align:right}tr:nth-child(odd){background:#edf6fa}</style>'
            '<h1>原表工序执行复核</h1><p>扫描 %d 个目录，%d 个读取失败。每个原表行只列最高证据，右侧结果包含左侧已完成的步骤。'
            '同一行在不同试件上成功不代表同一整件或整表通过。</p>' % (runs['批次'], runs['读取失败'])
            + text + '<p>按原表指纹、物理行号、行指纹及同批特征绑定。原表刀路要求实际刀具、构造器、参数回读和单刀 CLS。'
            '回放另核对 NX 过切和刀柄记录。同批检查还要求最终 IPW 和全表面采样，双档另核对 fine.json。'
            '双语工序名与行号定位原表，装夹和工序路径只在程序记录与命名刀位可对照时列出。未核实全部原表参数、实际夹具、机床或生产放行。</p>'
            '<p><a href="programs.csv">按工程顺序核对程序、装夹与工序</a> · <a href="operations.csv">原表行明细</a> · <a href="receipts.csv">回执目录与缺项</a> · '
            '<a href="outside.csv">补充、派生及无绑定工序</a></p><table><tr><th>工艺表</th><th>总行</th>'
            + ''.join('<th>' + s + '</th>' for s in LEVELS) + '</tr>' + tr('合计', total)
            + ''.join(tr('<span title="SHA-256 '+escape(h)+'">'+escape(labels.resource(t, h))+'</span>', n) for (t, h), n in counts.items()) + '</table></html>')
    (output / 'index.html').write_text(html, 'utf-8')
    return dict(runs), {label: total[i] for i, label in enumerate(LEVELS)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('roots', type=Path, nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--matches', type=Path)
    parser.add_argument('--rear-copies', type=Path, nargs='+')
    args = parser.parse_args()
    print(*export(args.roots, args.output, args.matches, args.rear_copies))
