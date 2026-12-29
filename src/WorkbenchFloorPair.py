"""V9 D6 rough and finish split on indexed, top-access pocket floors only."""
import WorkbenchMeasure as measure
import math
import WorkbenchRoughStock as stock_policy

import WorkbenchCatalogCutters as catalog
from WorkbenchMachine import Z


def require(test, message):
    if not test:
        raise ValueError(message)


def active(job):
    return job.get('strategy') == 'prismatic' and 'bulk' in job


def eligible(job):
    return bool(job.get('strategy') == 'prismatic' and job.get('floors') and
                not any(job.get(k) for k in ('shell', 'large', 'top', 'side', 'rear', 'bevels')))


def plan(r, job, mills):
    """Use the selected V9 library and existing approach checks. Never increase ap."""
    import WorkbenchIndexed as ix
    require(eligible(job), '缺少正面分刀区域，或包含待定外形')
    cfg = r['config']
    a = r['analysis']
    block = cfg['setup_binding']['blank']
    dims = block['bounds']
    require(block['kind'] == 'auto_block' and len(dims) == 6 and all(math.isfinite(x) for x in dims)
            and all(dims[i] <= a['bounds'][i]+1.e-6 and dims[i+3] >= a['bounds'][i+3]-1.e-6
                    for i in range(3)), '分刀需要包住零件的完整自动毛坯')
    allowance = cfg['finish_allowance']
    limits = (allowance, cfg['depth_per_cut'], cfg['stepover'])
    require(all(type(x) in (float, int) and math.isfinite(x) and x > 0 for x in limits)
            and stock_policy.valid(allowance), '正面粗精分刀留量、步距或层深异常')
    selected = []
    for name in ('D6-粗', 'D6-精'):
        matches = [t for t in mills if t['name'] == name]
        require(len(matches) == 1, '未能绑定唯一的 V9 平底刀 '+name)
        t = matches[0]
        values = t['dimensions_mm']
        require(t['sourcekind'] == 'flat' and t['sha256'] == catalog.V9
                and t['selected_id'].startswith(catalog.V9+':')
                and all(math.isfinite(values[k]) for k in ('D', 'R', 'FL', 'L'))
                and abs(values['D']-6.) < 1.e-6 and values['R'] == 0
                and 0 < dims[5]-dims[2] <= values['FL'] <= values['L'],
                '正面粗精分刀来源、刀型或刃长不符 '+name)
        selected.append(t)
    rough, finish = selected
    require(rough['selected_id'] != finish['selected_id'], '正面粗精分刀需要两条独立的刀具记录')
    faces = {f['tag']: f for f in a['faces']}
    diameter = rough['dimensions_mm']['D']
    roots = []
    possible = list(stock_policy.choices(cfg))
    for item in job['items']:
        if item['kind'] not in ix.FLOORS:
            continue
        d = item['dimensions']
        seeds = d['seed_face_tags']
        span = [d['width_mm'], d['length_mm']]
        radius = d.get('inner_radius_mm')
        require(seeds and set(seeds) <= set(item['face_tags']) and
                all(faces[n]['uf_type'] == 22 and math.dist(faces[n]['normal'], Z) < 1.e-6 for n in seeds)
                and all(math.isfinite(x) for x in span) and (radius is None or math.isfinite(radius)),
                '型腔开口、圆角或底面不支持 D6 粗精分刀')
        possible = [v for v in possible if min(span) >= 1.5*diameter+2*v
                    and (radius is None or radius >= diameter/2+v)
                    and (v < 1. or (radius is not None and radius > diameter/2+v+1.e-5
                         and all(dims[5]-faces[n]['bounds'][5] > v+1.e-5 for n in seeds)))]
        require(possible, '型腔宽度、内圆角或深度不支持请求的开粗留量')
        roots.extend(seeds)
    require(len(set(roots)) == len(roots) and sorted(roots) == sorted(job['floors']),
            '正面型腔底面归属有歧义')
    _, bulk = ix.removal_plan(faces, dict(job, rear_faces=[]), [rough], dict(cfg, finish_allowance=possible[0], automatic=False), a['bounds'])
    # The indexed prismatic branch uses the ordinary .4D clamps. Its current
    # feed set and entry parameters must not inherit the opposed timing trial.
    bulk.update(stepdown=min(cfg['depth_per_cut'], .4*diameter))
    bulk.pop('estimates_mm')  # Opposed schedule estimates do not describe this pass.
    return rough, bulk


def targets(job, stock):
    """Return affected pockets' seed faces, not every roughing-allowance site."""
    import WorkbenchIndexed as ix
    return sorted(n for v in job['items'] if v['kind'] in ix.FLOORS and stock.intersection(v['face_tags'])
                  for n in v['dimensions']['seed_face_tags'])


def apply(job, name, tool, row, ev):
    bulk = job['bulk']
    if name == 'SRC_FRONT':
        require(tool['name'] == bulk['rough'], '正面开粗刀具发生变化')
        row.update(allowance=bulk['allowance'])
        ev.update(rough_allowance_mm=bulk['allowance'], region='正面型腔与外轮廓留量开粗')
    elif name == 'FINISH_FRONT':
        require(tool['name'] == bulk['finish'], '正面光刀发生变化')
        row.update(ipw_rest=True, rest_min=.015)
        ev.update(region='正面底壁精修')


def check_chain(state):
    job = state['multiside']
    names = state['operations']
    front = job['fixtures'][0]
    guard = front['guard_tag']
    bulk = job['bulk']
    require(active(job) and eligible(job) and names[:2] == ['SRC_FRONT', 'FINISH_FRONT']
            and state['original_operations'] == ['SRC_FRONT'] and stock_policy.valid(bulk['allowance'])
            and guard and tuple(front['axis']) == Z == tuple(front['support']) and front['station'] == 1
            and job['initial_faces'] and set(job['initial_faces']).intersection(
                t for v in job['items'] if set(v['face_tags']).intersection(job['floors']) for t in v['face_tags']),
            '粗精分刀缺少同装夹、初次余量或工序顺序证据')
    roles = [('SRC_FRONT', 'D6-粗', bulk['allowance']), ('FINISH_FRONT', 'D6-精', 0.)]
    if 'REST_LANDS' in names:
        roles.append(('REST_LANDS', 'D2-精', 0.))
    steps = state['auxiliary']
    require(len(steps) == len(roles) and [v['name'] for v in steps] == names[:len(roles)]
            and (bulk['rough'], bulk['finish']) == ('D6-粗', 'D6-精')
            and len(set(v['tool'] for v in steps)) == len(steps), '正面粗精刀或补加工顺序错误')
    for v, (name, cutter, allowance) in zip(steps, roles):
        require(v['name'] == name and names.count(name) == 1 and v['retained'] is True
                and v['tool'] == job['cuts'][cutter]['selected_id'] and v['tool'].startswith(catalog.V9+':')
                and tuple(v['axis']) == Z and v['guard_tag'] == guard
                and v.get('rough_allowance_mm', 0.) == allowance
                and bool(v['face_tags']) == (name == 'REST_LANDS'), '刀具、余量或定位不符 '+name)


def replay(state, read, audit):
    """Verify both scans. Only the rough IPW is consumed by an NX builder."""
    import json
    check_chain(state)
    job = state['multiside']
    rows = {v['id']: v for v in audit['operations']}
    for step in state['auxiliary']:
        key = step['name']
        row = rows[key]
        rec = row['record']
        if key in ('SRC_FRONT', 'FINISH_FRONT'):
            import WorkbenchP4 as p4
            p4.check_indexed_links(row)
        modes = [v.get('value') for v in row['native'] if v['id'] == 351]
        expected = step.get('rough_allowance_mm', 0.)
        require(len(modes) == 1 and type(modes[0]) is int and modes[0] == int(key == 'FINISH_FRONT')
                and rec['builder'] == 'CavityMillingBuilder' and rec['kind'] == 'flat'
                and rec['tool_id'] == step['tool'] and rec['ipw_check'] is True
                and all(measure.same(expected,rec[k],'mm') for k in ('allowance', 'floor_stock', 'wall_stock')),
                '正面粗精加工的原生余量、刀具或毛坯模式不符 '+key)
    stage = state['floor_finish']
    mesh = stage['mesh']['file_sha256']
    after = json.loads(read('floor_finish/material.json', None))
    require(stage['status'] == after['status'] == 'MESH_GENERATED' and after['production_release'] is False
            and [q['name'] for q in after['operations']] == state['operations'][:2]
            and all(q['status'] == 'GENERATED' for q in after['operations'])
            and after['mesh']['file_sha256'] == mesh and stage['motion']['unresolved'] == [],
            '缺少正面精修后复测证据')
    read('floor_finish/final_ipw.json', mesh)
    stock = set()
    for filename, offset in (('comparison.json', .18), ('fine.json', .06)):
        scan = json.loads(read('floor_finish/'+filename, None))
        require(scan['offset_mm'] == offset and scan['mesh_sha256'] == mesh
                and not scan['missing'] and not scan['boundary_or_nonmanifold_edges']
                and set(scan['faces']) == set(state['original']['residual']['faces'])
                and all(v['count'] for v in scan['faces'].values())
                and (offset != .18 or stage['residual'] == scan), '精修后的双档材料检查异常')
        stock.update(int(t) for t, row in scan['faces'].items() if row['stock'])
    tags = [t for v in state['auxiliary'] if v['name'] == 'REST_LANDS' for t in v['face_tags']]
    require(tags == targets(job, stock), '精修后余量与条件清根范围不一致')
