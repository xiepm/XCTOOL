"""Read ordered native IPWs for sampled stock attribution, never production release."""
import hashlib
import json
from math import floor, isfinite
from pathlib import Path


def check(condition, why):
    if not condition:
        raise ValueError(why)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def boundaries(state):
    order = state['operations']
    selected = [ev['name'] for ev in state['auxiliary'] if ev.get('retained') is True]
    selected_ids = set(selected)
    check(order and len(order) == len(set(order)) and selected
          and selected == [name for name in order if name in selected_ids],
          '工序或材料边界重复、缺失')
    indices = {i for i, name in enumerate(order) if name in selected_ids}
    return indices, sorted({0, len(order)} | indices | {i + 1 for i in indices})


def source(folder, state):
    phase = state['final_verification']
    check(phase in ('original', 'cleanup'), '未知材料阶段')
    run = json.loads((folder / phase / 'material.json').read_bytes())
    stage = state[phase]
    events = run['operations']
    check(run['status'] == stage['status'] == 'MESH_GENERATED' and run['checkpoint_removed'] is True
          and run['cache_reset']['paths_unchanged'] is True and run['cache_reset']['status'] == 'CLEARED'
          and [v['name'] for v in events] == state['operations'] and stage['operations'] == len(events)
          and len({v['tag'] for v in events}) == len(events)
          and all(v['status'] == 'GENERATED' for v in events)
          and run['mesh']['file_sha256'] == stage['mesh']['file_sha256']
          and digest(folder / (phase + '.cls')) == stage['clsf_sha256'],
          '整件工序顺序、刀位或最终材料不一致')
    return run


def checkpoint(root, i, mesh):
    files = {'mesh_sha256': 'final_ipw.json', 'primary_sha256': 'comparison.json',
             'fine_sha256': 'fine.json'}
    stamp = {k: digest(root / name) for k, name in files.items()}
    volume = mesh['volume_mm3']
    check(isfinite(volume) and volume > 0 and mesh['triangles'] > 0, '无有效材料网格')
    return dict(after=i, triangles=mesh['triangles'], volume_mm3=volume, **stamp)


def capture(folder, state, ops):
    """Input of op i is after i ordered cuts. Never regenerate or modify any path."""
    import WorkbenchMaterial as material
    import WorkbenchP4 as p4
    folder = Path(folder)
    run = source(folder, state)
    expected = [(v['name'], v['tag']) for v in run['operations']]
    def paths():
        return [(op.Name, int(op.Tag), str(op.GetStatus()), float(op.GetToolpathLength()),
                 float(op.GetToolpathCuttingLength())) for op in ops]
    before = paths()
    check([v[:2] for v in before] == expected and all(material.valid_path(op) for op in ops),
          '中间毛坯与 NX 工序身份不同')
    _, indices = boundaries(state)
    samples = digest(folder / 'samples.json')
    native, preferences = material._runtime()
    profile = run['profile']
    records = []
    with preferences(dict(execution=dict(numerical_profile=profile))):
        for i in indices[:-1]:
            body = ops[i].GetInputIpw()
            check(body is not None and int(body.Tag) > 0, '缺少工序输入毛坯')
            sub = 'cut_ipw/' + str(i)
            root = folder / sub
            root.mkdir(parents=True, exist_ok=False)
            path = root / 'final_ipw.json'
            mesh = native(body, profile, path, use_c_api=True)
            mesh['file_sha256'] = digest(path)
            p4.inspect_stock(folder, dict(bounds=[], planar_probe=True), sub, dict(mesh=mesh))
            records.append(checkpoint(root, i, mesh))
    records.append(checkpoint(folder / state['final_verification'], len(ops), run['mesh']))
    check(before == paths() and samples == digest(folder / 'samples.json'), '读取途中刀路或采样发生变化')
    return dict(samples_sha256=samples, checkpoints=records)


def collect(folder, state, ops):
    # Losing the additional diagnostic cannot authorize production or
    # initiate another toolpath calculation.
    try:
        state['stock_steps'] = capture(folder, state, ops)
    except Exception as exc:
        state['stock_steps'] = dict(error=str(exc)[:500] or type(exc).__name__)
        return
    # The first motion check precedes GetInputIpw. Keep its original holds
    # intact and append the additional observation on the exact same export.
    phase = state['final_verification']
    proof = state[phase]['motion']
    if proof.get('unresolved') and (state.get('multiside') or state.get('profile')):
        try:
            import WorkbenchP4Motion as motion
            folder = Path(folder)
            bounds = json.loads((folder/'plan.json').read_bytes())['analysis']['bounds']
            current = motion.inspect(folder/(phase+'.cls'), state, bounds)
            proof['scope'] += ' 输入毛坯补查，保留原待核项。' + current['scope']
        except (OSError, KeyError, TypeError, ValueError, ArithmeticError, IndexError) as exc:
            proof['scope'] += ' 输入毛坯补查待核 '+str(exc)[:200]


def _triangles(path, step):
    """Stream the compact native JSON writer's layout, validating through EOF."""
    prefix = b'{"units":"mm","source":"NX_native_toolpath_IPW","triangles":['
    stamp = hashlib.sha256()
    total = 0
    tail = b''
    with path.open('rb') as stream:
        header = stream.read(len(prefix))
        check(header == prefix, '输入毛坯格式、单位或来源不符')
        stamp.update(header)
        while chunk := stream.read(65536):
            stamp.update(chunk)
            parts = (tail + chunk).split(b']],')
            tail = parts.pop()
            check(len(tail) < 65536, '输入毛坯三角片记录异常')
            for item in parts:
                total += 1
                check(total < step['triangles'], '输入毛坯片数超出记录')
                yield json.loads(item+b']]')
    tail = tail.rstrip(b'\r\n')
    check(tail.endswith(b']]]}') and total+1 == step['triangles']
          and stamp.hexdigest() == step['mesh_sha256'], '输入毛坯摘要或片数不符')
    yield json.loads(tail[:-2])


def _gaps(triangles, frame, points, radius, bounds, *, paths=()):
    """Bound axial drops, then whole directed-move boxes in part coordinates.

    A swept box is enlarged in both transverse axes by the guarded disk.
    Use the deepest cutter location and the outermost vertex of each
    intersecting triangle. No interpolation between endpoint clearances.
    """
    from WorkbenchIndexedEntry import _part_tip, EDGE_MARGIN
    margin = .003  # Existing bounded mesh/export reserve, not a machining tolerance.
    limit = (radius+EDGE_MARGIN+margin)**2
    _, axial, sign, (u,v) = _part_tip(frame,(0.,0.,0.))
    tips = [_part_tip(frame, p)[0]*2 for p in points]+list(paths)
    check(tips and type(radius) in (int,float) and isfinite(radius) and radius>0 and
          all(len(p)==6 and all(type(v) in (int,float) and isfinite(v) for v in p)
              and all(p[k]<=p[k+3] for k in (0,1,2)) for p in tips), '刀底投影包络无效')
    depth = axial if sign>0 else axial+3
    gaps = [float('inf')]*len(tips)
    for tri in triangles:
        check(len(tri)==3 and all(len(p)==3 and all(type(x) in (int,float) and isfinite(x)
              for x in p) for p in tri), '无效输入毛坯顶点')
        spans = [(min(col),max(col)) for col in zip(*tri)]
        check(all(bounds[i]-margin <= lo <= hi <= bounds[i+3]+margin
                  for i,(lo,hi) in enumerate(spans)), '输入毛坯超界')
        x0,x1 = spans[u]
        y0,y1 = spans[v]
        nearest = spans[axial][1 if sign>0 else 0]
        for j,tip in enumerate(tips):
            if max(0.,x0-tip[u+3],tip[u]-x1)**2 + max(0.,y0-tip[v+3],tip[v]-y1)**2 <= limit:
                gaps[j] = min(gaps[j],sign*(tip[depth]-nearest)-margin)
    return gaps


def _stock_ids(face, count):
    ids = face['stock']
    check(type(count) is int and count>0 and type(face['count']) is int and face['count']==count
          and isinstance(ids,list) and len(ids)==len(set(ids))
          and all(type(i) is int and 0<=i<count for i in ids), '测点数变化或余料点重复、越界')
    return len(ids)


def shoulder_prefixes(state):
    """Indices of GetInputIpw consumers, never the preceding or final operation."""
    import WorkbenchWeb as web
    job=state['multiside']
    names=[web.END[tuple(row['axis'])] for row in job['web']['roots']]
    order=state['operations']
    selected,_=boundaries(state)
    check(state['production_release'] is False and state['final_verification']=='cleanup'
          and len(names)==len(set(names))==2 and set(order[-2:])==set(names)
          and len(order)>2 and set(range(len(order)-2,len(order)))<=selected,
          '双肩工序不是唯一有序的末两道保留工序')
    for ev in state['auxiliary']:
        if ev.get('retained') is True and ev['name'] in names:
            wall,=[r for r in job['web']['roots'] if r['tag'] in ev['face_tags']]
            check(tuple(wall['axis'])==tuple(ev['axis']) and ev['name']==web.END[tuple(ev['axis'])],
                  '台肩输入毛坯壁面方向不符')
    return tuple((i,order[i]) for i in range(len(order)-2,len(order)))


def project_shoulder(folder,state,step,frame,moves,radius,box,clsf_sha256):
    """Controller-only diagnostic. Never overwrite or reduce the original holds."""
    from WorkbenchIndexedEntry import AXIAL_MARGIN
    i,=[i for i,key in shoulder_prefixes(state) if key==step['name']]
    axial=[(line,q) for line,p,q,arc,_,_ in moves if arc is None and p[:2]==q[:2] and p[2]>q[2]]
    check(axial,'台肩没有可投影的直降段')
    gaps=approach_gaps(folder,state,step,frame,[q for _,q in axial],radius,box,clsf_sha256)
    items=[]
    for (line,_),gap in zip(axial,gaps,strict=True):
        if not isfinite(gap):
            items.append(line+' 无有限下界，待核')
        else:
            # Show a lower bound, never round upwards across the reserve.
            lower=floor(gap*1.e6)/1.e6
            items.append('%s %.6f mm %s'%(line,lower,'大于预留' if lower>AXIAL_MARGIN else '待核'))
    return '%s 前 %d 道后输入毛坯的全刀底轴向间隙下界，仅作补查，保留原拦截。%s。'%(
        step['name'],i,'、'.join(items))


def approach_gaps(folder,state,ev,frame,points,radius,bounds,clsf_sha256,*,paths=()):
    """Bind drop and lead envelopes to the incoming checkpoint of this operation."""
    from WorkbenchP4 import probe_offset
    from WorkbenchRecut import FINE,valid
    run = source(folder,state)
    phase = state['final_verification']
    trace = state['stock_steps']
    steps = trace['checkpoints']
    chosen,needed = boundaries(state)
    i = state['operations'].index(ev['name'])
    samples = folder/'samples.json'
    check(i in chosen and valid(ev) and [v['after'] for v in steps]==needed
          and all(type(v['after']) is int for v in steps)
          and run['operations'][i]['tag']==ev['gouge']['tag']
          and state[phase]['clsf_sha256']==clsf_sha256
          and samples.stat().st_size<=8*1024*1024
          and 0 < run['profile']['ipw']['chordal_tolerance_mm'] <= .0008,
          '输入毛坯缺绑定工序、刀位、精度或测点')
    raw = samples.read_bytes()
    check(trace['samples_sha256']==hashlib.sha256(raw).hexdigest(), '输入毛坯测点摘要异常')
    counts = {key:len(points) for key,points in json.loads(raw).items()}
    check(counts and min(counts.values())>0, '输入毛坯缺测点')
    step = steps[needed.index(i)]
    root = folder/'cut_ipw'/str(i)
    check(root.resolve()==folder.resolve()/'cut_ipw'/str(i) and type(step['triangles']) is int
          and step['triangles']>0 and isfinite(step['volume_mm3']) and step['volume_mm3']>0,
          '输入毛坯路径或网格无效')
    primary = probe_offset(dict(planar_probe=True))
    for name,stamp,offset in (('comparison.json','primary_sha256',primary),('fine.json','fine_sha256',FINE)):
        path = root/name
        check(path.resolve()==root.resolve()/name and path.stat().st_size<=8*1024*1024, '输入毛坯探测路径或大小异常')
        raw = path.read_bytes()
        check(hashlib.sha256(raw).hexdigest()==step[stamp], '输入毛坯探测摘要变化')
        scan = json.loads(raw)
        check(scan['mesh_sha256']==step['mesh_sha256'] and scan['triangles']==step['triangles']
              and scan['offset_mm']==offset and scan['sample_count']==sum(counts.values())
              and len(counts)==scan['face_count'] and scan['faces'].keys()==counts.keys()
              and scan['missing']==scan['boundary_or_nonmanifold_edges']==0
              and all(face['missing']==[] for face in scan['faces'].values())
              and sum(_stock_ids(scan['faces'][key],count) for key,count in counts.items())==scan['stock'],
              '输入毛坯双档检测异常')
    mesh = root/'final_ipw.json'
    check(mesh.resolve()==root.resolve()/mesh.name, '输入毛坯文件路径不符')
    # A diagnostic budget exhaustion is an unresolved result, never a pass.
    check((len(points)+len(paths))*step['triangles']<=10000000, '输入毛坯投影超出离线复核预算')
    return _gaps(_triangles(mesh,step), frame, points, radius, bounds, paths=paths)


def read(folder, state, faces, per_face):
    """Bind every transition to the same sample vector, tool order and native batch."""
    from WorkbenchP4 import probe_offset
    from WorkbenchRecut import FINE, fine, valid
    folder = Path(folder)
    run = source(folder, state)
    trace = state['stock_steps']
    indices, needed = boundaries(state)
    steps = trace['checkpoints']
    phase = state['final_verification']
    stage = state[phase]
    sample = folder / 'samples.json'
    check(trace['samples_sha256'] == digest(sample) and [s['after'] for s in steps] == needed,
          '毛坯边界序号或面测点已变')
    counts = {k: len(v) for k, v in json.loads(sample.read_bytes()).items()}
    check(set(counts) == set(map(str, faces)) and min(counts.values()) > 0, '面测点缺失')
    operations = state['operations']
    prefix = state['original_operations']
    check(prefix == operations[:len(prefix)] and (phase == 'original') == (prefix == operations)
          and len(prefix) in needed and stage['motion']['unresolved'] == [], '首轮与补加工顺序不同')
    aux = {v['name']: v for v in state['auxiliary'] if v.get('retained') is True}
    for i in indices:
        key = operations[i]
        ev = aux[key]
        motion = stage['motion']['operations'][key]
        # NX construction axes are tuples. CLSF and the persisted JSON use
        # lists. Compare the components with no sign or precision relaxation.
        check(valid(ev) and ev['gouge']['tag'] == run['operations'][i]['tag']
              and motion['clear'] is True and len(ev['axis']) == 3 and tuple(motion['axis']) == tuple(ev['axis'])
              and ev['native_builder'] == 'CavityMillingBuilder'
              and any(t['source_id'] == ev['tool'] and not ev['tool'].startswith('virtual:') for t in state['tools']),
              '缺刀具、刀路或过切回执 ' + key)
    samples = []
    for step in steps:
        i = step['after']
        final = i == len(operations)
        root = folder / phase if final else folder / 'cut_ipw' / str(i)
        check(step == checkpoint(root, i, run['mesh'] if final else step), '中间毛坯或偏移记录已变')
        primary = json.loads((root / 'comparison.json').read_bytes())
        secondary = fine(root.parent, root.name, primary)
        if i == len(prefix):
            check(primary == state['original']['residual'] and step['mesh_sha256']
                  == state['original']['mesh']['file_sha256'], '首轮与补加工边界不一致')
        if final:
            check(primary == stage['residual'] and step['mesh_sha256'] == stage['mesh']['file_sha256'],
                  '未使用最终材料')
        check(primary['offset_mm'] == probe_offset(dict(planar_probe=True)) > FINE
              and {k: v['count'] for k, v in primary['faces'].items()} == counts,
              '测点数或检测偏移不一致')
        for scan in (primary, secondary):
            flags = []
            seen, _ = per_face(scan, faces, flags)
            check(not flags and seen == faces and scan['triangles'] == step['triangles']
                  and scan['mesh_sha256'] == step['mesh_sha256'], '边界网格与面探测不一致')
        samples.append((i, primary['faces'], secondary['faces']))
    return samples, indices


def flange_regions(plan, state, groups, refs, unassigned):
    """The analytical profile already proves trims, radii and native volume."""
    from WorkbenchBracket import profile, near
    g = profile(plan)
    check(g and g == state['profile'] and len(refs) == 6 and len(unassigned) == 10
          and set(g['faces']) == refs | unassigned, '外形与优化后实体的面集不同')
    check(len(state['rows']) == len(groups)
          and {r['feature_id']: (r['kind'], set(r['face_tags'])) for r in state['rows']} == groups,
          '外形与孔区不一致')
    left, right = g['feet']
    labels = {left: 'LEFT_FILLET（左脚圆角）', right: 'RIGHT_FILLET（右脚圆角）',
              g['shoulder'][0]: 'LEDGE（台肩底面）', g['web_faces'][0]: 'WEB（腹板面）'}
    for f in plan['analysis']['faces']:
        tag = f['tag']
        if tag not in unassigned or tag in labels:
            continue
        x, y, _ = f['normal']
        if near(abs(x), 1.):
            check(near(f['point'][0], g['wl' if x < 0 else 'wr']), '侧壁与台肩不相接')
            labels[tag] = 'LEFT_WALL（左侧壁）' if x < 0 else 'RIGHT_WALL（右侧壁）'
        else:
            check(near(abs(x), .707107) and near(abs(y), .707107), '非对角平面')
            labels[tag] = 'BEVEL_%s%s（%s%s倒角）' % ('L' if x < 0 else 'R', 'F' if y > 0 else 'B',
                                                     '左' if x < 0 else '右', '前' if y > 0 else '后')
    check(set(labels) == unassigned and len(set(labels.values())) == len(unassigned)
          and not set(labels.values()) & groups.keys(), '外形分区重复或不全')
    return {key: ('shell', {tag}) for tag, key in sorted(labels.items(), key=lambda v: v[1])}


def transitions(tag, samples, selected, order):
    """Do not ascribe a change over a group of operations to the nearest cut."""
    key = str(tag)
    check(order and len(set(order))==len(order) and selected
          and all(type(i) is int and 0<=i<len(order) for i in selected), '去料工序身份或顺序不符')
    expected = sorted({0,len(order)} | set(selected) | {i+1 for i in selected})
    check([v[0] for v in samples]==expected and all(type(v[0]) is int and len(v)==3 for v in samples),
          '去料边界缺失、重复或乱序')
    first = samples[0]
    count = first[1][key]['count']
    for _,primary,fine in samples:
        for face in (primary[key],fine[key]):
            _stock_ids(face,count)
    old = [set(scan[key]['stock']) for scan in first[1:]]
    check(not any(scan[key]['missing'] for scan in first[1:]), '初始毛坯缺料')
    result = []
    previous = first[0]
    for pos, primary, fine in samples[1:]:
        current = (primary[key], fine[key])
        new = [set(v['stock']) for v in current]
        check(not any(v['missing'] for v in current) and all(b <= a for a, b in zip(old, new)),
              '出现缺料或余料反增')
        delta = [len(a - b) for a, b in zip(old, new)]
        if any(delta):
            check(pos == previous + 1 and previous in selected and all(delta), '区间非单道切除或双档不一致')
            result.append(dict(operation=order[previous], primary=delta[0], fine=delta[1]))
        old, previous = new, pos
    check(result and not any(old), '缺双档去料记录或仍有余料')
    return result
