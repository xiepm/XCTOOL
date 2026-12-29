"""Bounded indexed milling trials. Check helix approaches and channel drops.

Checks refer to the nominal flat tip in NX's exported frame only. They do not
model runout, holder motion, machine dynamics or rapid positioning.
"""
import hashlib
import json
import math
import WorkbenchMeasure as measure
import WorkbenchRoughStock as stock_policy

HEIGHT = .45
AXIAL_MARGIN = .15
EDGE_MARGIN = .01
R = 3.
FLOORS = ('SRC_FRONT', 'FINISH_FRONT')
WEB = ('SRC_TOP', 'WEB_BACK', 'ROUGH_SIDE', 'FINISH_SIDE', 'SRC_REST_LEFT', 'SRC_REST_RIGHT')
WEB_Y = WEB[:4] + ('ROOT_YMIN', 'ROOT_YMAX')
CHANNEL = ('ROUGH_SIDE', 'FINISH_SIDE')


def require(ok, message):
    if not ok:
        raise ValueError('分刀螺旋进刀复核 · '+message)


def apply(builder, cam, core, name, read=False, *, angle=1.):
    """Only used after the cutter, support and indexed-link checks."""
    require(name in WEB+WEB_Y+FLOORS, '未支持的加工区域 '+name)
    require(angle==1. or (name==CHANNEL[0] and angle==stock_policy.CHANNEL_DEG), '流道粗铣进刀角不符')
    lead = builder.NonCuttingBuilder.EngageClosedAreaBuilder
    enums = cam.NcmPlanarEngRetBuilder
    cp = builder.CutParameters
    order = cam.CutParametersCutOrderTypes.DepthFirst
    follow = cam.CutPatternBuilder.Types.FollowPart
    if not read:
        lead.HeightFrom = enums.MeasureHeightFrom.PreviousLevel
        core._length_value(lead, 'HeightBuilder', HEIGHT, cam, True)
        cp.MinimizeNumberOfEngages = True
        cp.CutOrder = order
        if name in FLOORS:
            builder.CutPattern.CutPattern = follow
        return
    require(lead.EngRetType == enums.EngRetTypes.Helical and
            lead.HeightFrom == enums.MeasureHeightFrom.PreviousLevel and
            measure.same(angle,lead.HelicalRampAngleBuilder.Value,'deg') and
            cp.MinimizeNumberOfEngages and cp.CutOrder == order and
            (name not in FLOORS or builder.CutPattern.CutPattern == follow), '原生模式已变化 '+name)
    core._length_readback(lead, 'HeightBuilder', HEIGHT, cam, True)


def distance(a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    norm2 = dx*dx+dy*dy

    def measure(u, v):
        u -= a[0]
        v -= a[1]
        t = max(0., min(1., (u*dx+v*dy)/norm2)) if norm2 else 0.
        return math.hypot(u-t*dx, v-t*dy)
    return measure


def covers(x, y, z, lines, radius=R):
    """Every tile touching the enlarged tip must fit a single eroded capsule.

    Convexity proves a whole tile from four corners. A tile that cannot be
    proved within the subdivision limit is an inconclusive check.
    """
    # Test the *new* disk against each *previous* capsule at its own radius.
    # Older D6-only callers supply (level, distance) pairs.
    require(radius in (3., 4., 6.), '进刀直径未验证')
    outer = radius+EDGE_MARGIN
    todo = []
    for row in lines:
        level, measure, previous = (*row, R) if len(row)==2 else row
        require(previous in (3., 4., 6.), '扫掠直径未验证')
        if level < z-AXIAL_MARGIN and measure(x, y) < radius+previous:
            todo.append((measure, previous-EDGE_MARGIN))

    def visit(u, v, h, near):
        if math.hypot(max(abs(u-x)-h, 0), max(abs(v-y)-h, 0)) > outer:
            return True
        half_diag = math.sqrt(2.)*h
        near = [(f,r) for f,r in near if f(u, v) < r+half_diag]
        corners = [(u+i*h, v+j*h) for i in (-1, 1) for j in (-1, 1)]
        if any(f(u, v)+half_diag < r or all(f(*p) < r for p in corners) for f,r in near):
            return True
        if not near or h < .004:
            return False
        return all(visit((u+i)/2, (v+j)/2, h/2, near) for i, j in corners)
    return visit(x, y, outer, todo)


def numbers(text):
    result = [float(v) for v in text.split(',')]
    require(all(math.isfinite(x) for x in result), '刀位数值异常')
    return result


def arc_data(text, start, end):
    payload, _, times = text.partition(',TIMES,')
    c = numbers(payload)
    require(len(c) >= 7 and c[3:5] == [0., 0.] and abs(c[5]) == 1. and c[6] > 0.
            and abs(c[2]-end[2]) < .0002
            and all(abs(math.dist(p[:2], c[:2])-c[6]) < .0003 for p in (start, end)), '圆弧端点或轴向不符')
    a = math.atan2(start[1]-c[1], start[0]-c[0])
    b = math.atan2(end[1]-c[1], end[0]-c[0])
    # NX 2412 XY: negative normal denotes CCW. TIMES counts the last partial turn.
    sweep = (c[5]*(a-b)) % math.tau if start[:2] != end[:2] else math.tau
    require(sweep > 0 and (not times or int(times) >= 1), '无效圆弧圈数')
    return c, a, sweep, times


def _part_tip(frame,point):
    """NX's two MSYS rows and their cross product map XYZ to part space."""
    u,v=frame[3:6],frame[6:9]
    w=tuple(u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3] for i in range(3))
    rows=(u,v,w)
    require(len(frame)==9 and all(sorted(map(abs,row))==[0.,0.,1.] for row in rows)
            and all(sum(abs(row[i])for row in rows)==1 for i in range(3)), '进刀投影坐标系不符')
    tip=[frame[i]+sum(d*k for d,k in zip(row,point,strict=True)) for i,row in enumerate(rows)]
    axial=next(i for i,row in enumerate(rows) if row[2])
    sign=rows[axial][2]
    radial=[i for i in range(3) if i!=axial]
    return tip,axial,sign,radial


def _channel_clear(frame,point,radius,bounds,name):
    """At fixed XY the deepest point bounds the entire straight drop.

    Use the initial block, never an inferred opening or an unverified IPW.
    The radial test is distance to the projected rectangle, including corners.
    """
    tip,axial,sign,radial=_part_tip(frame,point)
    require(axial==1 and sign==1., '流道件开放区刀轴不符')
    gap=math.hypot(*(max(0.,bounds[i]-tip[i],tip[i]-bounds[i+3]) for i in radial))
    require(tip[axial]>bounds[axial+3]+AXIAL_MARGIN or gap>radius+EDGE_MARGIN+1.e-10,
            '开放区直降未证明全刀底在毛坯外 '+name+' '+str(point))


def _mesh_gap(triangles,frame,point,radius,bounds):
    """Conservative bound for the entire vertical approach to a flat tip.

    Project all boxes of the actual incoming triangles. A box touching the
    enlarged disk counts at its highest level, even outside the triangle.
    """
    tip,axial,sign,radial=_part_tip(frame,point)
    # Reserve a further 0.003 mm for the bounded NX facet/export precision.
    # This is a mesh check, never a claim about the manufactured surface.
    margin=.003
    limit=(radius+EDGE_MARGIN+margin)**2
    gap=math.inf
    for tri in triangles:
        require(len(tri)==3 and all(len(p)==3 and all(type(x) in (int,float) and math.isfinite(x)
                for x in p) for p in tri), '无效输入网格顶点')
        spans=[(min(col),max(col)) for col in zip(*tri)]
        require(all(bounds[i]-margin<=lo<=hi<=bounds[i+3]+margin
                    for i,(lo,hi) in enumerate(spans)), '输入网格超出当前毛坯')
        if sum(max(0.,spans[i][0]-tip[i],tip[i]-spans[i][1])**2 for i in radial)<=limit:
            nearest=spans[axial][1 if sign>0 else 0]
            gap=min(gap,sign*(tip[axial]-nearest)-margin)
    require(math.isfinite(gap) and gap>AXIAL_MARGIN, '输入毛坯未证明整个刀底接近空间')
    return gap


def _input_stock(folder,state,ev):
    """Use only the exact GetInputIpw() of this operation and its two checks."""
    from pathlib import Path
    import WorkbenchCutWitness as witness
    import WorkbenchRecut as recut
    folder=Path(folder)
    key=ev['name']
    order=state['operations']
    index=order.index(key)
    require(key in WEB[-2:]+WEB_Y[-2:] and state['multiside'].get('web')
            and order.index('ROUGH_SIDE')<order.index('FINISH_SIDE')<index and recut.valid(ev),
            '非已复查的肩根工序')
    chosen,indices=witness.boundaries(state)
    trace=state['stock_steps']
    steps=trace['checkpoints']
    require(index in chosen and [v['after'] for v in steps]==indices and
            trace['samples_sha256']==witness.digest(folder/'samples.json'), '缺本工序输入毛坯边界')
    step=steps[indices.index(index)]
    run=witness.source(folder,state)
    motion=state[state['final_verification']]['motion']['operations'][key]
    require(run['operations'][index]['tag']==ev['gouge']['tag'] and motion['clear'] is True
            and tuple(motion['axis'])==tuple(ev['axis'])
            and 0.<run['profile']['ipw']['chordal_tolerance_mm']<=.0008, '进刀前工序或网格精度不符')
    root=folder/'cut_ipw'/str(index)
    require(root.resolve()==folder.resolve()/'cut_ipw'/str(index),'输入毛坯目录不符')
    def read(name,stamp):
        path=root/name
        raw=path.read_bytes()
        require(path.resolve()==root.resolve()/name and hashlib.sha256(raw).hexdigest()==step[stamp],
                '输入毛坯或检测记录已变')
        return json.loads(raw)
    for name,stamp,offset in (('comparison.json','primary_sha256',.18),('fine.json','fine_sha256',.06)):
        scan=read(name,stamp)
        require(scan['mesh_sha256']==step['mesh_sha256'] and scan['triangles']==step['triangles']
                and scan['offset_mm']==offset and scan['sample_count']>0
                and scan['missing']==scan['boundary_or_nonmanifold_edges']==0, '输入毛坯有缺料或网格异常')
    mesh=read('final_ipw.json','mesh_sha256')
    require(mesh['units']=='mm' and mesh['source']=='NX_native_toolpath_IPW'
            and 0<len(mesh['triangles'])==step['triangles'] and math.isfinite(step['volume_mm3'])
            and step['volume_mm3']>0, '输入毛坯来源、单位或三角片不符')
    return mesh['triangles'],dict(after=index,mesh_sha256=step['mesh_sha256'])


def block(lines, prior, bounds, ev, origin, rec, *, stock=None, channel=False):
    """Never pool stock between frames or supports. Preserve each tip radius."""
    dia = rec.get('d', 6.)
    if channel:
        require(ev['name'] in CHANNEL and (dia==6. or ev['name']==CHANNEL[0] and dia==8.), '流道件工序刀径不符')
    else:
        require(dia == 6. or ev['name']=='ROUGH_SIDE' and dia == 12., '工序刀径不符')
    radius = dia/2
    frame = pt = feed = arc = descent = None
    metric = False
    allowed = [rec[k] for k in ('approach_feed','engage_feed','feed','step_feed','retract_feed','departure_feed')
               if type(rec.get(k)) in (int,float) and math.isfinite(rec[k]) and rec[k]>0 and k+'_raw' not in rec]
    dry = cuts = 0
    triangles = witness = None
    gaps = []
    minutes = 0.
    angles = []
    require([s.split(',')[0] for s in lines if s.startswith('TLDATA/')] == ['TLDATA/MILL']
            and not any(s.startswith(('CYCLE/', 'CUTCOM/')) for s in lines), '刀具类型、循环或刀补超出范围')
    for raw in lines:
        key, _, v = raw.partition('/')
        if key == 'TLDATA':
            require(numbers(v[5:])[:2] == [dia, 0.], '刀位与实读平底刀直径不符')
        elif key == 'MSYS':
            require(frame is None, '重复坐标系')
            frame = tuple(numbers(v))
            require(len(frame) == 9 and math.dist(frame[:3], origin) < .00011, '加工原点不符')
            u, v = frame[3:6], frame[6:9]
            axis = (u[2], v[2], u[0]*v[1]-u[1]*v[0])
            require(all(sorted(map(abs, a)) == [0., 0., 1.] for a in (u, v, axis))
                    and sum(x*y for x, y in zip(u, v)) == 0
                    and axis == tuple(ev['axis']), '仅验证正交定轴')
            top = sum((bounds[i+(3 if x > 0 else 0)]-frame[i])*x for i, x in enumerate(axis))
            swept = prior.setdefault((frame, ev['guard_tag']), [])
        elif key == 'RAPID':
            feed = None
        elif key == 'FEDRAT':
            fields = v.split(',')
            if fields[:-1] == ['MMPM']:
                metric = True
            require(metric and fields[:-1] in ([], ['MMPM']), '缺少或改变每分钟毫米进给单位')
            feed = float(fields[-1])
            require(math.isfinite(feed) and feed > 0 and any(abs(feed-t)<.000051 for t in allowed),
                    '进给不在本工序实读值中 '+ev['name'])
        elif key == 'CIRCLE':
            require(arc is None and pt is not None, '不连续圆弧')
            arc = v
        elif key == 'GOTO':
            p = numbers(v)
            require(frame and (len(p) == 6 and p[3:] == [0., 0., 1.] or len(p) == 3 and pt), '刀轴或坐标系不符')
            q = p[:3]
            if channel:
                # Only a descending arc *immediately* after the drop can use
                # the helix proof below. Check both legs of a split approach.
                if pt is None:
                    _channel_clear(frame,q,radius,bounds,ev['name'])
                elif descent and not (arc and q[2]<pt[2]):
                    _channel_clear(frame,pt,radius,bounds,ev['name'])
                if pt and not arc and q[2]<pt[2]:
                    require(q[:2]==pt[:2] and feed and feed in (rec['approach_feed'],rec['engage_feed']),
                            '流道件直降坐标或进给不符 '+ev['name'])
            if arc:
                c, start, sweep, times = arc_data(arc, pt, q)
                if pt[2] > q[2]:
                    require(times and descent and feed == rec['engage_feed'] and descent == rec['approach_feed']
                            and c[6] < radius, '螺旋前接近、半径或进给不符')
                    run = c[6]*((int(times)-1)*math.tau+sweep)
                    fall = pt[2]-q[2]
                    angle = math.degrees(math.atan2(fall, run))
                    target=(stock_policy.channel_helix(rec.get('allowance'),dia,rec['stepdown'])
                            if channel and ev['name']==CHANNEL[0] else 1.)
                    require(measure.same(target,angle,'deg') and fall <= rec['stepdown']+HEIGHT+.001
                            and (target==1. or math.tau*c[6]*fall/run <= rec['stepdown']+.0001),
                            '实际螺旋坡角或落差超限')
                    if pt[2] > top+AXIAL_MARGIN:
                        dry += 1
                    elif covers(*pt, swept, radius):
                        cuts += 1
                    else:
                        require(stock is not None, '无法验证前序刀具扫掠范围 '+ev['name']+' '+str(pt))
                        if triangles is None:
                            triangles, witness = stock()
                        gaps.append(_mesh_gap(triangles, frame, pt, radius, bounds))
                    angles.append(angle)
                    minutes += math.hypot(run, fall)/feed
                elif pt[2] == q[2] and feed:
                    # Never replace a curved sweep by a chord through uncut stock.
                    # Only individual cutter disks on the circular path count.
                    count = math.ceil(sweep/(math.pi/12))
                    for j in range(1, count):
                        th = start-c[5]*sweep*j/count
                        tip = (c[0]+c[6]*math.cos(th), c[1]+c[6]*math.sin(th))
                        swept.append((pt[2], distance(tip, tip), radius))
            elif pt and feed and pt[2] == q[2]:
                swept.append((pt[2], distance(pt, q), radius))
            descent = feed if pt and not arc and q[:2] == pt[:2] and q[2] < pt[2] else None
            pt, arc = q, None
        elif key not in ('PAINT', 'LOAD', '$$ centerline data', 'END-OF-PATH', ''):
            raise ValueError('未支持的分刀刀位指令 '+key)
    require(pt and arc is None, '刀位不完整')
    if channel and descent:
        _channel_clear(frame,pt,radius,bounds,ev['name'])
    result = dict(id=ev['name'], above_blank=dry, earlier_sweep=cuts,
                max_ramp_deg=round(max(angles, default=0.), 6), helix_minutes=round(minutes, 6))
    if gaps:
        lower = math.floor(min(gaps)*1.e6)/1.e6
        require(lower>AXIAL_MARGIN,'刀底接近间隙不足')
        result['input_ipw'] = dict(witness, entries=len(gaps), min_gap_mm=lower)
    return result


def targets(state):
    job = state.get('multiside') or {}
    if ('channel_pair' in job or 'channel_rough' in state or 'channel_rough_operations' in state or
            job.get('strategy')=='channel' and set(CHANNEL).intersection(state.get('operations',()))):
        require(job.get('strategy')=='channel' and job.get('channel_pair') and not job.get('web'),
                '横向分刀与流道工艺不一致')
        return CHANNEL
    if job.get('strategy') != 'prismatic':
        return ()
    if job.get('web'):
        return WEB_Y if job['web'].get('side_axis',[0])[0] else WEB
    return FLOORS if 'bulk' in job else ()


def _reader(folder):
    from pathlib import Path
    root = Path(folder).resolve()
    def read(name, stamp):
        path = root/name
        require(path.is_file() and path.resolve()==path, '流道件缺少原始记录 '+name)
        data = path.read_bytes()
        if stamp is not None:
            require(hashlib.sha256(data).hexdigest()==stamp, '流道件原始记录已变化 '+name)
        return data
    return read


def channel_checkpoints(state, read, raw):
    """Bind both original NX stock boundaries to the pre-label operation vector."""
    import WorkbenchMaterial as material
    order = state['operations']
    require(targets(state)==CHANNEL and state['final_verification']=='cleanup'
            and hashlib.sha256(raw).hexdigest()==state['cleanup']['clsf_sha256']
            and order.count(CHANNEL[0])==order.count(CHANNEL[1])==1
            and order.index(CHANNEL[1])==order.index(CHANNEL[0])+1
            and order[0]=='SRC_FRONT' and order.index(CHANNEL[0])>0,
            '流道件缺少连续的横向粗精加工或整批刀位')
    blocks = raw.split(b'TOOL PATH/')
    require([b.partition(b',TOOL,')[0].decode('ascii') for b in blocks[1:]]==order,
            '流道件刀位工序顺序不同')
    samples = json.loads(read('samples.json',None))
    retained = [ev for row in state.get('rows',[]) for step in row['native']
                for ev in step['attempts'] if ev.get('retained') is True]
    retained.extend(ev for ev in state['auxiliary'] if ev.get('retained') is True)
    tags = {ev['name']:ev['gouge']['tag'] for ev in retained}
    require(len(set(tags.values()))==len(tags)==len(retained)==len(order) and set(tags)==set(order)
            and all(type(tag) is int and tag>0 for tag in tags.values()), '流道件工序与检查身份不一致')
    profile = material.multiside_initial_profile()
    points = []
    for name, count in (('original',1), ('channel_rough',order.index(CHANNEL[1]))):
        stage = state[name]
        prefix = order[:count]
        record = json.loads(read(name+'/material.json',None))
        mesh = stage['mesh']
        stamp = mesh['file_sha256']
        require(state[name+'_operations']==prefix and stage['operations']==count
                and [(op['name'],op['tag']) for op in record['operations']]==[(k,tags[k]) for k in prefix]
                and all(op['status']=='GENERATED' for op in record['operations'])
                and stage['status']==record['status']=='MESH_GENERATED'
                and record['profile']==profile and record['production_release'] is False
                and record['checkpoint_removed'] is True and record['cache_reset']['paths_unchanged'] is True
                and record['cache_reset']['status']=='CLEARED' and stage['motion']['unresolved']==[]
                and list(stage['motion']['operations'])==prefix
                and all(v['clear'] is True for v in stage['motion']['operations'].values())
                and record['mesh']['file_sha256']==stamp and mesh['triangles']>0
                and mesh['triangles']==record['mesh']['triangles'], '流道件中间毛坯前缀或精度异常 '+name)
        path = read(name+'.cls',stage['clsf_sha256'])
        require(path==b'TOOL PATH/'.join(blocks[:count+1])
                and hashlib.sha256(path).hexdigest()==stage['clsf_sha256'],
                '流道件中间刀位与终版前缀不符 '+name)
        content = read(name+'/final_ipw.json',stamp)
        require(hashlib.sha256(content).hexdigest()==stamp and len(content)==mesh['serialized_bytes'],
                '流道件中间毛坯网格摘要异常 '+name)
        for filename,offset in (('comparison.json',.18),('fine.json',.06)):
            scan = json.loads(read(name+'/'+filename,None))
            require(scan['mesh_sha256']==stamp and scan['triangles']==mesh['triangles']
                    and scan['offset_mm']==offset and scan['missing']==scan['boundary_or_nonmanifold_edges']==0
                    and set(scan['faces'])==set(samples) and scan['sample_count']>0
                    and all(v['count']==len(samples[k]) for k,v in scan['faces'].items())
                    and (offset!=.18 or scan==stage['residual']), '流道件中间网格检测不符 '+name)
        points.append((count,profile))
    return tuple(points)


def _channel_input(folder,state):
    """Only the immediately preceding side-roughing IPW can support the finish."""
    stage = state['channel_rough']
    digest = stage['mesh']['file_sha256']
    data = json.loads(_reader(folder)('channel_rough/final_ipw.json',digest))
    require(data['units']=='mm' and data['source']=='NX_native_toolpath_IPW'
            and len(data['triangles'])==stage['mesh']['triangles']>0
            and state['channel_rough_operations']==state['operations'][:state['operations'].index(CHANNEL[1])]
            and state['channel_rough_operations'][-1]==CHANNEL[0], '横向精加工输入网格不符')
    return data['triangles'],dict(after=len(state['channel_rough_operations']),mesh_sha256=digest)


def verify(state, plan, audit, raw, historical=False, *, folder=None):
    import WorkbenchP4 as p4
    import WorkbenchCatalogCutters as catalog
    ids = targets(state)
    if not ids:
        return None
    job = state['multiside']
    rows = {r['id']: r for r in audit['operations'] if r['id'] in ids}
    steps = {v['name']: v for v in state['auxiliary'] if v['name'] in ids}
    require(set(ids) == set(rows) and list(rows) == list(steps), '缺少分刀工序')
    channel = ids==CHANNEL
    if channel:
        axis = (0.,1.,0.)
        supports = [f for f in job['fixtures'] if tuple(f['axis'])==axis]
        require(not historical and tuple(rows)==CHANNEL and tuple(job['side'])==axis
                and len(supports)==1 and tuple(supports[0]['support'])==axis
                and all(tuple(ev['axis'])==axis and ev['guard_tag']==supports[0]['guard_tag']
                        and ev.get('retained') is True for ev in steps.values())
                and [r['id'] for r in audit['operations']]==state['operations']
                and [ev['name'] for ev in state['auxiliary'] if ev['name'] in ids]==list(CHANNEL)
                and state['operations'].index(CHANNEL[1])==state['operations'].index(CHANNEL[0])+1,
                '流道件缺少同支承、连续且有进刀记录的横向粗精加工')
    fields = {k: r['ncm']['fields'] for k, r in rows.items()}
    lead = 'EngageClosedAreaBuilder.'
    if historical and all(x[lead+'HeightBuilder']['value'] == 3. for x in fields.values()):
        return None
    blank = plan['config']['setup_binding']['blank']
    bounds = blank['bounds']
    require(blank['kind'] == 'auto_block' and len(bounds) == 6 and all(math.isfinite(x) for x in bounds)
            and all(bounds[i] < bounds[i+3] for i in range(3)), '缺少自动毛坯')
    require(hashlib.sha256(raw).hexdigest() == state[state['final_verification']]['clsf_sha256'],
            '前序刀路已变化')
    prior, result = {}, []
    for data in raw.decode('gb18030').split('TOOL PATH/')[1:]:
        head, *lines = data.splitlines()
        name, _, cutter = head.partition(',TOOL,')
        if name not in rows:
            continue
        row, ev, f = rows[name], steps[name], fields[name]
        rec = row['record']
        p4.check_indexed_links(row)
        dia = 6.
        if channel:
            rough = name==CHANNEL[0]
            pair = job['channel_pair']
            chosen = pair['rough' if rough else 'finish']
            dia = {'D8-粗':8.,'D6-粗':6.}.get(chosen) if rough else 6.
            modes = [q.get('value') for q in row['native'] if q['id']==351]
            require(dia and (rough or chosen=='D6-精') and job['cuts'][chosen]['selected_id']==ev['tool']
                    and pair['rough_id' if rough else 'finish_id']==ev['tool']
                    and len(modes)==1 and type(modes[0]) is int and modes[0]==int(not rough),
                    '流道件刀具或在制品模式不一致 '+name)
        elif name == 'ROUGH_SIDE':
            chosen = job['web'].get('rough_tool','D6-粗')
            dia = {'D6-粗':6.,'D12-粗':12.}.get(chosen)
            bound = job['cuts'].get(chosen) or {}
            require(dia and bound.get('selected_id') == ev['tool']
                    and bound['dimensions_mm']['D']==dia and bound['dimensions_mm']['R']==0.,
                    '开粗刀具记录与名义尺寸不符')
        require(ev['guard_tag'] and rec['tool'] == cutter and rec['tool_id'] == ev['tool']
                and ev['tool'].startswith(catalog.V9+':') and rec['kind'] == 'flat'
                and measure.same(dia,rec['d'],'mm') and rec['radius'] == 0. and 0. < rec['tolerance'] <= .002
                and rec['ipw_check'] is True and rec['collision_check'] is True,
                '刀具、检查体、容差或碰撞设置不符 '+name)
        target=(stock_policy.channel_helix(pair['allowance'],dia,rec['stepdown'])
                if channel and name==CHANNEL[0] else 1.)
        require(f[lead+'EngRetType'] == 3 and f[lead+'HeightFrom'] == 1
                # NX 2412 writes both angle fields when the helical driver is committed.
                and measure.same(target,rec['closed_helix_setting'],'deg')
                and measure.same(target,rec['closed_ramp_setting'],'deg'), '进刀模式变化 '+name)
        for key, value in ((lead+'HeightBuilder', HEIGHT), ('Root.TransferWithinLevelsSafeDistanceBuilder', 3.),
                           ('TransferBetweenRegionsBuilder.SafeDistanceBuilder', 3.)):
            item = f[key]
            require(item['unit'] == 'mm' and item['value'] == value, '距离回读不符 '+name+' '+key)
        stock = None
        if folder is not None and name in WEB[-2:]+WEB_Y[-2:]:
            stock = lambda: _input_stock(folder, state, ev)
        if folder is not None and channel and name==CHANNEL[1]:
            stock = lambda: _channel_input(folder,state)
        result.append(block(lines, prior, bounds, ev, job['origin'], rec, stock=stock, channel=channel))
    require([q['id'] for q in result] == list(rows), '导出工序顺序不符')
    return result


def record(folder, info, state, plan):
    if targets(state):
        audit = json.loads((folder/'parameters.json').read_bytes())
        raw = (folder/'before_labels.cls').read_bytes()
        if targets(state)==CHANNEL:
            import WorkbenchChannelProof as proof
            proof.check_chain(state,audit)
            proof.check_request(state,plan,audit)
            channel_checkpoints(state,_reader(folder),raw)
        info['indexed_entry'] = verify(state, plan, audit, raw, folder=folder)


def html(info):
    checks = info.get('indexed_entry')
    if not checks:
        return ''
    above = sum(r['above_blank'] for r in checks)
    previous = sum(r['earlier_sweep'] for r in checks)
    minutes = sum(r['helix_minutes'] for r in checks)
    ipw = [r['input_ipw'] for r in checks if r.get('input_ipw')]
    extra = sum(r['entries'] for r in ipw)
    note = (f"按本工序输入 IPW 另核 {extra} 次，刀底接近最小网格间隙下界 {min(r['min_gap_mm'] for r in ipw):.6f} mm。" if ipw else '')
    return (f'<section><b>封闭区螺旋进刀 · {above+previous+extra} 次</b><p>在毛坯上方接近 {above} 次，'
            f'在前序已扫区域接近 {previous} 次。{note}按实际刀位和进给估算螺旋段约 {minutes:.2f} 分钟。'
            '范围仅限分刀工序的名义刀底和螺旋前接近段，未覆盖夹具、刀柄及机床动态。</p></section>')
