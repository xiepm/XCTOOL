"""Orthogonal indexing on a common virtual support. Planning and NX trial only.
All vectors point from the workpiece towards the spindle. The stock, original
FBM evidence and cutter identities are checked again before generation.
"""
from collections import defaultdict
from itertools import groupby
import math
import WorkbenchCatalogCutters as cat
import WorkbenchMachine as machine

Z=(0,0,1)
BACK=(0,0,-1)
CONE='indexed_cone_bore'
PORT='interrupted_through_bore'
TYPES=(CONE,PORT)
INCLINED=('inclined_through_bore','inclined_blind_bore')
CHAIN=['SPOT_DRILLING','DRILLING']


def require(v,msg):
    if not v:raise ValueError(msg)


def axis_label(a):
    a=machine.direction(a)
    if a in (Z,BACK,*machine.SIDES):
        for k,v in zip('XYZ',a):
            if v:return ('+' if v>0 else '-')+k
    return '斜向 (%+.6f, %+.6f, %+.6f)'%tuple(a)


def finite(value):
    try:return type(value) in (int,float) and math.isfinite(value)
    except OverflowError:return False


def point3(value):
    require(isinstance(value,(tuple,list)) and len(value)==3 and all(finite(x) for x in value),
            '三维坐标缺失或无效')
    return tuple(value)


def line_minimum(start, end, axis, plate, low, high, radius):
    """Closest pair for a translating finite, flat-ended cylinder and a box.

    At a fixed position the squared distance is the sum of the squared
    interval gap and the squared disk/rectangle gap. This is squared
    distance to a convex set along a line. Its derivative is monotone.
    A zero slope includes interior minima and whole contact intervals.
    """
    a, b = point3(start), point3(end)
    lo, hi = map(point3, plate)
    axis = machine.direction(axis)
    require(axis in (Z, BACK, *machine.SIDES), '直线预检仅支持正交定轴')
    j, sign = next((i, d) for i, d in enumerate(axis) if d)
    require(all(x < y for x, y in zip(lo, hi)) and all(finite(x) for x in (low, high, radius))
            and 0. <= low < high and radius > 0., '检查体或刀具区间无效')
    u, v = (low, high) if sign > 0. else (-high, -low)
    delta = point3(tuple(y-x for x, y in zip(a, b)))

    def evaluate(t):
        p = a if t == 0. else b if t == 1. else tuple(x+t*y for x, y in zip(a, delta))
        fixed = [max(x, min(y, z)) for x, y, z in zip(lo, hi, p)]
        # Project the two perpendicular coordinates onto the rounded
        # rectangle, and the axial coordinate onto the expanded interval.
        radial = [x-y for x, y in zip(p, fixed)]
        radial[j] = 0.
        d = math.hypot(*radial)
        scale = (d-radius)/d if d > radius else 0.
        moving = [x+y*scale for x, y in zip(fixed, radial)]
        moving[j] = max(p[j]+u, min(p[j]+v, lo[j]))
        fixed[j] = max(lo[j], min(hi[j], moving[j]))
        gap = point3(tuple(x-y for x, y in zip(moving, fixed)))
        slope = sum(x*y for x, y in zip(gap, delta))
        distance = math.hypot(*gap)
        require(finite(slope) and finite(distance), '直线距离的数量级无效')
        return slope, distance, p, moving, fixed

    left, right = 0., 1.
    first, last = evaluate(left), evaluate(right)
    if first[0] == last[0] == 0.:
        left = right = .5
    elif first[0] >= 0.:
        right = left
    elif last[0] <= 0.:
        left = right
    else:
        for _ in range(60):
            t = (left+right)*.5
            if t == left or t == right:
                break
            slope = evaluate(t)[0]
            if slope == 0.:
                left = right = t
                break
            if slope < 0.:
                left = t
            else:
                right = t
    t = (left+right)*.5
    _, distance, tip, moving, fixed = evaluate(t)
    return dict(distance_mm=distance, fraction=t, tip_abs_mm=tip,
                tool_point_abs_mm=moving, plate_point_abs_mm=fixed,
                end_distances_mm=[first[1], last[1]],
                bracket_span_mm=math.hypot(*delta)*(right-left))


def checked_plate(snapshot, tag):
    """Recover an ABS rectangular solid from WorkbenchGeometry._cap face data.

    No bounding box alone proves continuous support material. Require the six
    planar faces and both occurrences of each of the twelve line edges.
    """
    from collections import Counter
    from itertools import product

    def identifier(value):
        require(type(value) is int and value > 0, '检查几何标识无效')
        return value

    require(isinstance(snapshot, dict) and snapshot.get('solid') is True
            and identifier(snapshot.get('tag')) == identifier(tag), '检查实体与装夹不一致')
    faces = snapshot.get('faces')
    require(isinstance(faces, (list, tuple)) and len(faces) == 6, '仅支持六面矩形检查体')
    sides, edges, vertices = set(), {}, set()
    incidence = Counter()
    for face in faces:
        key = identifier(face['tag'])
        require(key not in sides and face['type'] == 22 and len(face['edges']) == 4, '检查体面或边界异常')
        sides.add(key)
        normal = machine.direction(face['normal'])
        require(normal in (Z, BACK, *machine.SIDES), '检查体非正交平面')
        j = next(i for i, x in enumerate(normal) if x)
        value = point3(face['point'])[j]
        local = set()
        for edge in face['edges']:
            eid = identifier(edge['tag'])
            a, b = sorted(map(point3, edge['vertices']))
            require(eid not in local and edge['kind'] == '1' and a != b
                    and sum(x != y for x, y in zip(a, b)) == 1
                    and a[j] == b[j] and abs(a[j]-value) < machine.EPS
                    and finite(edge['length']) and abs(math.dist(a, b)-edge['length']) < machine.EPS
                    and edges.setdefault(eid, (a, b)) == (a, b), '检查体直边、平面或尺寸不一致')
            vertices.update((a, b))
            incidence[eid] += 1
            local.add(eid)
        require(len({p for eid in local for p in edges[eid]}) == 4, '检查体面未形成四角')
    coords = [sorted(set(col)) for col in zip(*vertices)]
    require(len(vertices) == 8 and all(len(col) == 2 for col in coords)
            and vertices == set(product(*coords)) and len(set(edges.values())) == len(edges) == 12
            and set(incidence.values()) == {2} and not sides.intersection(edges),
            '检查体边界不封闭或存在重复')
    return tuple(zip(*coords))


def bore_entry(kind,d,axis,*,reverse=False):
    """Return a witnessed entrance. The depth direction is the negative tool axis."""
    from xc_nx_regions import same
    primary=machine.direction(d.get('access_axis'))
    selected=machine.direction(axis)
    entry=point3(d.get('entry_center_mm'))
    depth=d.get('depth_mm')
    require(finite(depth) and depth>0,'孔口缺少有效深度')
    other=tuple(-v for v in primary)
    end=point3([x-v*depth for x,v in zip(entry,primary)])
    if 'end_center_mm' in d:
        require(same(end,point3(d['end_center_mm'])),'孔口、孔底与加工方向不一致')
    if 'observed_axes' in d or reverse:
        raw=d.get('observed_axes')
        require(isinstance(raw,(tuple,list)) and raw,'缺少孔口观察方向')
        observed=[machine.direction(v) for v in raw]
        require(len(set(observed))==len(observed) and primary in observed and selected in observed and
                set(observed)<={primary,other},'孔口方向与观察证据不符')
        if kind==PORT:require(len(observed)==2,'交叉通孔缺少双向证据')
        if kind in (CONE,'intersecting_cone_bore','indexed_stepped_bore','back_blind_bore','inclined_blind_bore'):
            require(observed==[primary],'盲孔或台阶孔不可反向借用孔口')
    if selected==primary:return entry
    require(reverse and kind==PORT and selected==other,'不能反向借用孔口')
    return end


def projected_margin(axis,center,depth,diameter,flute,sections,bounds,support,*,shank=None):
    """Lower bound for a straight plunge on an explicit virtual support.

    Project disks onto the support normal and each holder section also
    onto the spindle direction. Both separations are smallest at full
    depth for a forward-facing axis. Use the larger section radius at
    its lower end, starting at FL without relying on extra stickout.
    Does not cover entry arcs, traverses, moving rotaries or real clamps.
    """
    from WorkbenchP4Recheck import backing_box
    axis=machine.direction(axis)
    support=machine.direction(support)
    require(support in (Z,BACK,*machine.SIDES),'未验证的支承方向')
    require(support not in machine.SIDES or axis==support,'侧向另装不能推定额外转位能力')
    require(isinstance(center,(list,tuple)) and len(center)==3 and
            isinstance(bounds,(list,tuple)) and len(bounds)==6 and
            all(finite(x) for x in (*bounds,*center,depth,diameter,flute)) and
            0<depth<=flute and diameter>0 and isinstance(sections,(list,tuple)) and sections,
            '刀具包络数据不足')
    lo,size=backing_box(bounds,support)
    norm=math.hypot(*axis)
    axis=tuple(x/norm for x in axis)
    j=next(i for i,v in enumerate(support) if v)
    cosine=axis[j]*support[j]
    sine=math.hypot(*(x for i,x in enumerate(axis) if i!=j))
    def separation(vector):
        return sum(x*(center[i]-lo[i]-(size[i] if x>0 else 0.)) for i,x in enumerate(vector))
    # Retain R13r's arithmetic order for exact equality of archived min_gap_mm.
    if support in (Z,BACK) and axis in (Z,BACK,*machine.SIDES):
        sign=support[2]
        floor=bounds[2 if sign>0 else 5]-6.*sign
        height=(center[2]-floor)*sign-cosine*depth
        i=0 if axis[0] else 1
        distance=(center[i]-bounds[i+(3 if axis[i]>0 else 0)])*axis[i]-10.-depth if not axis[2] else height
    else:
        height=separation(support)-cosine*depth
        distance=separation(axis)-depth
    low=height-diameter*.5*sine
    if shank is not None:
        require(finite(shank) and shank>0,'刀杆直径无效')
        low=min(low,max(distance+flute,height+cosine*flute-shank*.5*sine))
    for s in sections:
        require(isinstance(s,dict),'刀柄分段无效')
        a,b,h=(s.get(k) for k in ('lower_diameter_mm','upper_diameter_mm','length_mm'))
        require(all(finite(x) and x>0 for x in (a,b,h)),'刀柄分段尺寸无效')
        low=min(low,max(distance+flute,height+cosine*flute-max(a,b)*.5*sine))
        flute+=h
    require(all(finite(v) for v in (low,height,distance,flute,*lo,*size)),'包络投影无效')
    return low if cosine>=0. else -math.inf


def margin(axis,center,depth,diameter,flute,sections,bounds,support):
    """The original P4 motion replay is restricted to orthogonal +/-Z setups."""
    require(machine.direction(support) in (Z,BACK) and machine.direction(axis) in (Z,BACK,*machine.SIDES),
            '未验证的支承或定轴方向')
    return projected_margin(axis,center,depth,diameter,flute,sections,bounds,support)


def assembly(tool):
    import WorkbenchHolders as hh,xc_tool_assembly as th
    holders=[x for x in hh.combinations() if x['label']=='BT40-28-L73']
    require(len(holders)==1,'模拟刀柄来源缺失或不唯一')
    holder=holders[0]
    d=tool['dimensions_mm']
    return th.prepare_assembly(tool_dimensions_mm=d,directory=str(hh.SOURCE),
        stickout_mm=tool.get('stickout',d['FL']+min(5.,d['L']-d['FL'])),holder_offset_mm=0.,**holder['selection'])


def consistent(tool):
    import re
    match=re.match(r'^(?:ZT?|DR|D)([0-9]+(?:\.[0-9]+)?)',tool['name'],re.I)
    return bool(match and abs(float(match[1])-tool['dimensions_mm']['D'])<1.e-6)


def pair(kind,d,catalog,exit_stock):
    dia=d['diameter_mm'];depth=d['depth_mm']
    require(catalog['sha256']==cat.V9 and 2.<=dia<=16. and depth>1.,'刀库或孔尺寸超出已核范围')
    if kind==CONE:
        angle=d['point_angle_deg']
        require(not d['crossing_face_tags'] and min(abs(angle-x) for x in (118.,120.))<1.e-6
                and abs(d['cylinder_length_mm']+dia/2/math.tan(math.radians(angle/2))-depth)<1.e-5,
                '钻尖或孔底不完整')
        choices=[t for t in cat._tip_drills(catalog,dia,depth,angle) if consistent(t)]
        if not choices:choices=[t for t in cat._tip_drills(cat.supplement_drills(),dia,depth,angle) if consistent(t)]
    elif kind==PORT:
        require(len(d['observed_axes'])==2 and d['crossing_face_tags'] and 0<=exit_stock<=2.,'交叉孔出口未证实')
        matching=[t for t in catalog['tools'] if t['family']=='drill' and not t['reasons']
                  and abs(t['dimensions_mm']['D']-dia)<1.e-6 and consistent(t)]
        if matching and max(t['dimensions_mm']['FL'] for t in matching)<=depth:
            raise ValueError('孔长 %g mm，当前库同径钻头最大刃长 %g mm，未计钻尖与退出量'%(
                depth,max(t['dimensions_mm']['FL']for t in matching)))
        choices=[v for angle in (118.,120.) for v in cat._tip_drills(catalog,dia,depth,angle)
                 if v['name']=='Z%g'%dia and v['fields']['2B8']['value']==2]
    else:raise ValueError('未验证的孔型')
    require(len(choices)==1,'没有唯一匹配直径、钻尖和刃长的刀具')
    t=choices[0];angle=t['fields']['230']['value']
    if kind==PORT:depth+=dia/2/math.tan(math.radians(angle/2))+exit_stock+.2
    require(t['dimensions_mm']['FL']>=depth+1.,'贯穿所需刃长不足')
    return {'SPOT_DRILLING':(cat.spec('9007230040000'),min(1.,.2*d.get('cylinder_length_mm',d['depth_mm']),.4*dia)),
            'DRILLING':(dict(t,sourcekind='drill',point_angle=angle),depth)}


def alternatives(kind,d,analysis,blank,catalog,holders):
    bounds=analysis['bounds'];stock=blank['bounds']
    require(analysis['units']=='mm' and blank['kind']=='auto_block' and len(stock)==len(bounds)==6 and
        all(finite(v) for v in (*bounds,*stock)) and
        all(bounds[i]<bounds[i+3] and stock[i]<stock[i+3] for i in range(3)) and
        all(-1.e-6<=s*(stock[i]-bounds[i])<=2.+1.e-6 for i,s in enumerate((-1,-1,-1,1,1,1))),
        '需要已核对的公制自动毛坯')
    entry=machine.direction(d['access_axis'])
    axes=[machine.direction(x) for x in d['observed_axes']]
    expected=[entry,tuple(-x for x in entry)] if kind==PORT else [entry]
    require(sorted(axes)==sorted(expected),'孔口方向与观察证据不符')
    options=[]
    for axis in d['observed_axes']:
        if tuple(axis) not in (BACK,*machine.SIDES):continue
        center=list(bore_entry(kind,d,axis,reverse=True))
        j=next(i for i,v in enumerate(axis) if v)
        front=j+(3 if axis[j]>0 else 0);rear=j+(3 if axis[j]<0 else 0)
        if abs(center[j]-bounds[front])>1.e-5:continue
        if kind==PORT and abs(center[j]-axis[j]*d['depth_mm']-bounds[rear])>1.e-5:continue
        tools=pair(kind,d,catalog,max(0.,abs(stock[rear]-bounds[rear])))
        for support in (Z,BACK):
            gaps=[]
            for t,h in tools.values():
                key=t['selected_id'];dims=t['dimensions_mm']
                if key not in holders:holders[key]=assembly(t)['holder_sections']
                gaps.append(margin(axis,center,h,dims['D'],dims['FL'],holders[key],bounds,support))
            if min(gaps)>.001:
                options.append(dict(axis=axis,center=center,plate=support,gap=min(gaps),tools=tools))
    require(options,'入口受遮挡或模拟支承与刀柄空间不足')
    return options


def choose(options):
    """Maximize eligible first-plate features, then minimize indexed directions.

    A single entry per physical feature, including ports observed from both
    ends. Exhaustive over the small orthogonal direction sets. Optimize the
    worst clearance, then total clearance, only after coverage and indexing.
    """
    from itertools import combinations
    by_plate=defaultdict(dict)
    for key,choices in options.items():
        available=[p for p in choices if finite(p.get('gap')) and p['gap']>.001]
        if not available:continue
        support=Z if any(p['plate']==Z for p in available) else BACK
        by_plate[support][key]=[p for p in available if p['plate']==support]
    answer={}
    for support,group in by_plate.items():
        directions=sorted({tuple(x['axis']) for entries in group.values() for x in entries},reverse=True)
        require(len(directions)<=5,'未验证的定轴组合')
        for size in range(1,len(directions)+1):
            feasible=[]
            for subset in combinations(directions,size):
                trial={}
                for key,entries in group.items():
                    candidates=[p for p in entries if tuple(p['axis']) in subset]
                    if not candidates:break
                    trial[key]=max(candidates,key=lambda p:(round(p['gap'],6),tuple(p['axis'])))
                if len(trial)==len(group):
                    gaps=[round(x['gap'],6)for x in trial.values()]
                    feasible.append(((min(gaps),sum(gaps),subset),trial))
            if feasible:
                answer.update(max(feasible,key=lambda pair:pair[0])[1])
                break
    return answer


def _inclined_rim(item):
    """Recreate the actual P4 ellipse projection, including the axial lift."""
    from WorkbenchOriginal import inclined_segment
    from WorkbenchP4 import cylinders
    d=item['dimensions']
    axis=machine.direction(d.get('access_axis'))
    bore_entry(item['kind'],d,axis)
    require(finite(d.get('diameter_mm')) and d['diameter_mm']>0. and finite(d.get('nx_envelope_mm')),
            '斜孔直径或孔口包络缺失')
    source,=cylinders({},item)
    return inclined_segment(item,source,'DRILLING')


def check_inclined_rows(rows,records):
    """Region milling keeps the first plate and an actual NX hole coordinate system."""
    from WorkbenchP4 import axes
    for row in rows:
        if row.get('kind')!='inclined_through_bore':continue
        expected=_inclined_rim(row)
        axis=machine.direction(expected['axis'])
        segments=row.get('segments')
        steps=row.get('native')
        require(machine.direction(row.get('axis'))==axis and isinstance(segments,list) and len(segments)==1
                and isinstance(steps,list) and len(steps)==1,'斜孔的装夹刀轴或孔段范围不一致')
        events=[ev for ev in steps[0].get('attempts',()) if ev.get('retained') is True]
        require(len(events)==1 and events[0].get('name')==steps[0].get('name') and
                steps[0].get('name') in records,'斜孔缺少独立工步回读')
        ev=events[0]
        rec=records[ev['name']]
        actual=ev.get('segment')
        require(machine.direction(ev.get('axis'))==axis and isinstance(actual,dict) and
                machine.direction(actual.get('backing'))==Z and machine.direction(rec.get('backing'))==Z and
                rec.get('refixture') is False and type(ev.get('guard_tag')) is int and ev['guard_tag']>0,
                '斜孔转位缺少共用底板或局部刀轴')
        for seg in (segments[0],actual):
            require(isinstance(seg,dict) and machine.direction(seg.get('axis'))==axis and
                    seg.get('projected_rim') is True and seg.get('face_tag')==expected['face_tag'] and
                    seg.get('diameter')==expected['diameter'] and seg.get('depth')==expected['depth'] and
                    point3(seg.get('center'))==point3(expected['center']),'斜孔投影入口、孔壁或深度变化')
            # NX feature CS stores X, Y, Z vectors, unlike the two MSYS rows.
            cs=seg.get('cs') or {}
            matrix=cs.get('matrix')
            require(math.dist(point3(cs.get('origin')),expected['center'])<machine.EPS and
                    isinstance(matrix,(tuple,list)) and len(matrix)==9 and
                    all(math.dist(machine.direction(matrix[i:i+3]),v)<machine.EPS
                        for i,v in zip((0,3,6),(*axes(axis),axis))),'斜孔局部坐标系与投影孔口不一致')


def _local_limits(cfg,analysis):
    """Re-evaluate selectors against this body. Unknown metadata stays protected.

    This is for screening individual straight drilling candidates. It neither
    replaces the native protection replay nor authorizes links or roughing.
    """
    raw=cfg.get('face_policy')
    if raw is None:return {},0.
    import xc_face_policy as policy,xc_protection_binding as binding
    request=binding._request(raw)
    faces={f['tag']:f for f in analysis['faces']}
    require(faces and len(faces)==len(analysis['faces']),'面保护缺少唯一面编号')
    # This evaluates fresh selectors only. The original scoped policy and
    # native body checks remain mandatory at the corresponding generation gate.
    selectors=policy._config(dict(request['selectors'],check_stock_mm=request['check_stock_mm'],
                                  tolerance_mm=request['tolerance_mm']),None,set(faces))
    guarded={}
    for tag,face in faces.items():
        for mode in ('protect_','exclude_'):
            flags=policy._match(face,selectors,mode)
            if flags['matched'] or flags['unknown']:
                guarded[tag]=face.get('bounds')
                break
    return guarded,request['check_stock_mm']+request['tolerance_mm']


def _clear_faces(option,holders,limits):
    """Conservative full-line envelope for both tools, including the holder."""
    guarded,extra=limits
    if not guarded:return True
    axis=machine.direction(option['axis'])
    require(axis in (BACK,*machine.SIDES),'需另核斜向保护面')
    center=point3(option['center'])
    size=[]
    for tool,_ in option['tools'].values():
        size.append(tool['dimensions_mm']['D'])
        sections=holders[tool['selected_id']]
        require(sections,'缺少刀柄包络')
        for part in sections:size.extend((part['lower_diameter_mm'],part['upper_diameter_mm']))
    require(size and all(finite(v) and v>0 for v in size),'缺少刀具包络')
    for box in guarded.values():
        require(isinstance(box,(tuple,list)) and len(box)==6 and all(finite(v) for v in box)
                and all(box[i]<=box[i+3] for i in range(3)),'保护面缺少可信边界')
        if math.hypot(*(max(box[i]-center[i],center[i]-box[i+3],0.)
                        for i,v in enumerate(axis) if not v))<=max(size)/2.+extra:return False
    return True


def resolve(plan,ref,conditions):
    import xc_nx_bore_groups as bg,xc_nx_regions as nr,xc_hole_tools as ht
    cfg=plan.get('config') or {};analysis=plan.get('analysis',{})
    # P4.build also calls resolve when there are no orthogonal pairs. At
    # that point the selected inclined rows must still match their scans.
    lookup=plan.get('process_lookup') or {}
    tilted=[v for v in lookup.get('items',()) if v.get('level')=='P4' and v.get('kind') in INCLINED]
    if tilted:
        from WorkbenchIndexed import verify_entrances
        verify_entrances(plan,tilted)
        for v in tilted:
            axis=_inclined_rim(v)['axis']
            machine.validate(conditions,[axis])
    import WorkbenchLedger as ledger
    opts={};errors={};holders={}
    group=[]
    for it in plan.get('template_matches',[]):
        if it.get('kind') in TYPES:
            group.append(it)
            continue
        # The other families keep their own tools and entrance validators.
        # Check every stated axis, without treating an observation as a cut.
        d=it.get('descriptor') or {}
        if 'access_axis' in d and 'machine' in (conditions or {}):
            axis=d['access_axis']
            if not machine.permitted(conditions,axis):errors[it['feature_id']]=machine.reason(conditions,axis)
    if not group:return {},errors
    if (ref.get('sha256')!=cat.V9 or cfg.get('automatic_hole_method')!='mixed' or
            not finite(cfg.get('clearance')) or cfg['clearance']<=5. or not analysis.get('edges')):
        errors.update({i['feature_id']:'需另核刀库、几何及安全距离' for i in group})
        return {},errors
    try:
        limits=_local_limits(cfg,analysis)
        mounted=cfg.get('tool_assemblies',{})
        require(isinstance(mounted,dict),'刀柄装配清单无效')
    except (ValueError,KeyError,TypeError,IndexError,OverflowError) as exc:
        errors.update({i['feature_id']:'保护面或刀柄待核 · '+str(exc)[:72] for i in group})
        return {},errors
    catalog=ht.catalog(ref['path'])
    nx=plan.get('nx_feature_recognition',{})
    proofs={tuple(sorted(tags)):(kind,d) for tags,kind,d in bg.recognize(nr.Body(analysis),nx)}
    for it in group:
        key=it['feature_id']
        try:
            d=it['descriptor'];k=it['kind']
            require(not it.get('threads') and not it.get('rows') and
                    proofs.get(tuple(sorted(it['face_tags'])))==(k,d),'定轴原始几何或螺纹条件未核对')
            require(any(machine.permitted(conditions,u) for u in d['observed_axes']),
                    machine.reason(conditions,d['access_axis']))
            if limits[0]:
                import xc_face_policy as policy
                tags=set(it['face_tags'])|policy._nested_face_tags(d)
                tags.update(v for k,v in d.items() if k.endswith('_face_tag') and v is not None)
                require(not tags.intersection(limits[0]),'孔组涉及保护、排除或属性不确定的面')
            candidates=alternatives(k,d,analysis,cfg['setup_binding']['blank'],catalog,holders)
            candidates=[v for v in candidates if machine.reachable(conditions,v['axis'],v['plate'])]
            require(candidates,'当前许可的支承下余隙不足，需另核装夹或刀柄')
            # A fixture name alone cannot prove swept clearance for any
            # indexing move. Keep its per-feature direction in the review.
            require(not (conditions or {}).get('fixture'),'该孔方向可达，实际夹具及转位空间待核')
            candidates=[v for v in candidates if all(t['selected_id'] not in mounted
                                                   for t,_ in v['tools'].values())]
            require(candidates,'该孔实配刀柄未通过定轴余隙复核，不能替换为模拟刀柄')
            candidates=[v for v in candidates if _clear_faces(v,holders,limits)]
            require(candidates,'进刀包络接近保护面或排除面，需复核')
            opts[key]=candidates
        except (KeyError,TypeError,ValueError,IndexError,OverflowError,OSError) as err:errors[key]=str(err)[:92]
    opts,prior=ledger.candidates(ledger.active(),plan,opts,conditions=conditions)
    errors.update(prior)
    return choose(opts),errors

def binding(option):
    return dict(plate=list(option['plate']),axis=list(option['axis']),entry_mm=option['center'],
                min_gap_mm=option['gap'],tool_ids=[t['selected_id'] for t,h in option['tools'].values()])


def trial_row(rec,option,rules,native,src):
    template='ms_cam_hole'
    borrowed='cone_bottom_bore' if rec['kind']==CONE else 'through_bore'
    rule,=rules[borrowed]
    require([v['subtype']for v in rule['stages']]==CHAIN and
            all(n in native[template]['subtypes'] for n in CHAIN),'缺少定心或钻孔模板')
    stages=[dict(v,template=template,nx_subtype=True,native_sha256=native[template]['sha256'])for v in rule['stages']]
    names=[t['name'] for t,h in option['tools'].values()]
    side='首装' if option['plate']==Z else '翻面'
    title=side+' · '+axis_label(option['axis'])
    drill=option['tools']['DRILLING'][0]
    limits=['仅模拟定轴 · '+title+' · 模拟底板净距下界 %.3f mm'%option['gap'],
            ('配套孔加工刀库' if drill['sha256']==cat.SUPPLEMENT_DRILLS else 'V9')+' · '+names[-1],
            '未验证实夹、转位和精度，禁止输出 NC']
    indexing=binding(option)
    return dict(rec,indexing=indexing,level='P4',state='recipe',name=title+' · 定心及钻孔',limits=limits,
        stages=stages,source=dict(src,rule=rule['id']),setup=title,tool_class=rule['tool'],tool_candidates=names)


def ordered(points):
    """Choose the shorter of the present order and nearest-neighbour sweeps."""
    if len(points)<2:return points
    def length(route):
        return sum(math.dist(a[1],b[1])for a,b in zip(route,route[1:]))
    best=points
    for start in sorted(points,key=lambda x:x[1])[:8]:
        pending=list(points);pending.remove(start);trial=[start]
        while pending:
            entry=min(pending,key=lambda x:(math.dist(trial[-1][1],x[1]),x[1]))
            trial.append(entry);pending.remove(entry)
        if length(trial)<length(best):best=trial
    return best


def schedule(rows):
    # Leave other operations in order. Batch only consecutive independent
    # source pairs. Each drilling step retains its own spot-drill prerequisite.
    def key(row):
        if row['kind'] not in (*TYPES,'cone_bottom_bore') or row.get('thread'):return
        if [z['stage']['subtype'] for z in row['native']]!=CHAIN:return
        for st in row['native']:
            targets=st.get('targets',[])
            if len(targets)!=1 or not targets[0].get('feature_drill'):return
        return (tuple(row['axis']),tuple(row['native'][0]['targets'][0]['segment'].get('backing',Z)))
    schedule=[]
    for pair,run in groupby(rows,key=key):
        group=list(run)
        if pair is not None and 1<len(group)<=128:
            def entry(row):
                target=row['native'][1]['targets'][0]
                return (row,tuple(target['segment']['center']),target['segment']['diameter'])
            pts=list(map(entry,group))
            if all(math.dist(p,q)>(d+e)*.5+1.e-5 for i,(_,p,d) in enumerate(pts)for _,q,e in pts[:i]):
                first=ordered(pts)
                schedule.extend((row,[row['native'][0]]) for row,_,_ in first)
                last=first[-1][1]
                cuts=defaultdict(list)
                for row,p,diameter in first:
                    cuts[row['native'][1]['targets'][0]['tool']['selected_id']].append((row,p,diameter))
                for group2 in cuts.values():
                    route=ordered(group2)
                    if math.dist(last,route[-1][1])<math.dist(last,route[0][1]):route.reverse()
                    schedule.extend((row,[row['native'][1]])for row,_,_ in route)
                    last=route[-1][1]
                continue
        schedule.extend((row,row['native']) for row in group)
    return schedule

def _binding_axes(ctx,item):
    """Recheck archived directions under the currently selected setup scope."""
    ev=item.get('indexing')
    require(isinstance(ev,dict),'定轴装夹绑定缺失')
    plate=machine.direction(ev.get('plate'))
    axis=machine.direction(ev.get('axis'))
    require(axis in (BACK,*machine.SIDES) and machine.reachable(ctx,axis,plate),
            '定轴方向或支承超出当前装夹范围')
    tools=ev.get('tool_ids')
    center=ev.get('entry_mm')
    require(finite(ev.get('min_gap_mm')) and ev['min_gap_mm']>.001 and
            isinstance(tools,(list,tuple)) and len(tools)==2 and tools[0]!=tools[1] and
            all(isinstance(t,str) and t.strip() for t in tools) and
            isinstance(center,(list,tuple)) and len(center)==3 and all(finite(x) for x in center),
            '孔口、刀具或支承余隙记录待核')
    dims=item.get('dimensions') or {}
    observed=dims.get('observed_axes')
    require(isinstance(observed,(list,tuple)) and
            axis in [machine.direction(a) for a in observed],'定轴入口缺少对应观察方向')
    if any(k in dims for k in ('entry_center_mm','end_center_mm','access_axis')) or len(observed)>1:
        expected=bore_entry(item.get('kind'),dims,axis,reverse=True)
        require(math.dist(expected,center)<=machine.EPS,'定轴入口与选定观察方向不一致')
    return plate,axis


def rows_for(lookup,*,strict=True):
    if not lookup:return []
    items=[it for it in lookup.get('items',[]) if it['level']!='REF']
    if not any('indexing' in it or it.get('dimensions',{}).get('native_basis') for it in items):return []
    groups=defaultdict(list)
    for it in items:
        try:
            if 'indexing' in it:
                require(it['level']=='P4' and it.get('kind') in TYPES,'无可用定轴方案')
                groups[_binding_axes(lookup.get('context'),it)].append(it)
            elif (it['level']=='P4' and it.get('kind') in ('cone_bottom_bore','filleted_slot','through_bore','blind_bore','countersunk_through_bore')
                  and 'access_axis' in it.get('dimensions',{}) and machine.direction(it['dimensions']['access_axis'])==Z and
                  machine.reachable(lookup.get('context'),Z)):
                groups[Z,Z].append(it)
        except ValueError:
            if strict:raise
    ordered=sorted(groups,key=lambda p:(p[0]!=Z,p[1]!=p[0],p[1]))
    return [(plate,axis,groups[plate,axis]) for plate,axis in ordered]


def _candidate_axes(item):
    """Direction evidence for review. Do not reverse a blind or stepped bore."""
    d=item.get('dimensions') or {}
    if 'access_axis' in d:
        primary=machine.direction(d['access_axis'])
        if item.get('kind')==PORT:
            reverse=tuple(-x for x in primary)
            if reverse in [machine.direction(a) for a in d.get('observed_axes',())]:
                bore_entry(PORT,d,reverse,reverse=True)
                return [primary,reverse]
        return [primary]
    # Legacy direction-only review rows have no machining assignment.
    if not item.get('kind'):return [machine.direction(a) for a in d.get('observed_axes',())]
    return []


def _suggest(ctx,axis):
    """Try same support, then back support, then a separate cardinal remount."""
    import WorkbenchIndexed as ix
    try:
        axis=machine.direction(axis)
        machine.require_native_frame(axis)
    except ValueError:return 'unknown'
    if machine.approach(ctx,axis).state=='unknown':return 'unknown'
    frames=ix.placements(ctx,[Z] if axis==Z else [Z,axis],ordered=True)
    if frames:
        support=frames[-1]['support']
        if machine.reachable(ctx,axis,support):
            return 'back' if support==BACK else 'direct' if axis==Z else 'index'
        if support==axis and axis in machine.SIDES:return 'remount'
    if machine.approach(ctx,axis,BACK).state=='unknown':return 'unknown'
    return 'blocked'


def reorient(lookup):
    """List excluded directions once per feature. These are not proven setups."""
    ctx=(lookup or {}).get('context',{})
    if 'machine' not in ctx:return []
    sides=defaultdict(int)
    oblique=defaultdict(int)
    flip=machine.settings(ctx)[1]
    unknown=0
    for it in lookup.get('items',[]):
        if it.get('level')!='P5':continue
        try:axes=_candidate_axes(it)
        except (KeyError,TypeError,ValueError,IndexError,OverflowError):axes=[]
        states={_suggest(ctx,u) for u in axes}
        if not axes or 'unknown' in states:
            unknown+=1
            continue
        if states.intersection(('direct','index','back')):continue
        key=' 或 '.join(dict.fromkeys(axis_label(u) for u in axes))
        if flip and not any(machine.direction(u) in machine.SIDES for u in axes):oblique[key]+=1
        else:sides[key]+=1
    action='需另装' if flip else '当前装夹不可达'
    note='另装前需确认支承、基准、刀具与夹持' if flip else '禁止翻面或侧向另装，本次未排程'
    rows=[(action+' · '+key,'%d 项 · '%n+note) for key,n in sorted(sides.items())]
    rows.extend(('斜装待核 · '+key,'%d 项 · 正反面均不可达，缺少斜装基准和夹持证据'%n)
                for key,n in sorted(oblique.items()))
    if unknown:rows.append(('方向待核','%d 项 · 观察方向、刀轴或转位精度待核'%unknown))
    return rows


def feature_direction(plan,item):
    """Describe a witnessed axis, never silently turn an unknown item into +Z."""
    import WorkbenchIndexed as ix
    dims=item.get('dimensions') or {}
    if 'indexing' in item:return _binding_axes(plan['process_lookup']['context'],item)[1]
    if 'access_axis' in dims:return machine.direction(dims['access_axis'])
    kind=item.get('kind')
    if kind=='through_bore' and 'entry_center_mm' in dims:
        return ix._entry_dimensions(item)['access_axis']
    if kind not in ix.FLOORS|{'through_bore','cone_bottom_bore'}:return
    faces={f['tag']:f for f in plan['analysis']['faces']}
    seeds=dims.get('seed_face_tags')
    if not seeds or not set(seeds)<=set(item['face_tags']):return
    if kind in ix.FLOORS:
        if all(faces[t]['uf_type']==22 and machine.direction(faces[t]['normal'])==Z for t in seeds):return Z
        return
    parts=dims.get('axial_segments') or ()
    if len(parts)!=1 or [parts[0]['face_tag']]!=seeds:return
    wall=faces[seeds[0]]
    if (wall['uf_type']!=16 or wall['sense']!=-1 or machine.direction(wall['direction']) not in (Z,BACK)
            or not all(finite(parts[0].get(k)) for k in ('top_z','bottom_z','depth'))
            or parts[0]['depth']<=0 or abs(parts[0]['top_z']-parts[0]['bottom_z']-parts[0]['depth'])>1.e-6
            or abs(parts[0]['top_z']-plan['analysis']['bounds'][5])>1.e-6):return
    if kind=='cone_bottom_bore':
        tips=dims.get('cone_face_tags')
        if not tips or len(tips)!=1 or tips[0] not in item['face_tags']:return
        tip=faces[tips[0]]
        if tip['uf_type']!=17 or tip['sense']!=-1 or abs(tip['bounds'][5]-parts[0]['bottom_z'])>1.e-6:return
    return Z


def _missing_scans(report):
    """Observations only. A successful query does not imply cutter access."""
    import WorkbenchIndexed as ix
    missing=[]
    for axis in (Z,BACK,*machine.SIDES):
        label=axis_label(axis)
        try:
            scan=report if axis==Z else report['other_directions'][label]
            if (scan['status']=='ok' and scan['restored'] is True and
                    machine.direction(scan['direction'])==axis and ix._parametric_scan(scan,inclined=False)):continue
        except (KeyError,ValueError,TypeError,AttributeError):pass
        missing.append(label)
    return missing


def setup_review(plan,job=None):
    """Audit the selected route, preserving its station visits and precedence.

    Accessibility here is only fixed-axis kinematics on the simulated supports.
    Missing or incompatible evidence can never promote an ordinary partial job.
    """
    import WorkbenchIndexed as ix
    lookup=plan.get('process_lookup') or {}
    ctx=lookup.get('context') or {}
    cfg=plan.get('config') or {}
    missing=_missing_scans(plan.get('nx_feature_recognition') or {})
    pending=[]
    frames=[]
    if not ctx.get('machine'):pending.append('尚未指定机床轴数和回转轴')
    if ctx.get('fixture'):pending.append('实际夹具与转位空间待核')
    if cfg.get('face_policy') or cfg.get('tool_assemblies'):pending.append('面保护或实配刀柄需逐项复核')
    if job and job.get('strategy'):
        try:frames=ix.verify_plan(plan,job,for_generation=True)
        except (KeyError,ValueError,TypeError,AttributeError,IndexError,OverflowError,OSError) as exc:
            pending.append('已选装夹与原始工件或机床不一致 · '+str(exc)[:80])
    elif job:pending.append('沿用原多面路径，未通过定轴装夹复核')
    axes={}
    for frame in frames:axes[frame['axis']]=frame
    if ctx.get('machine') and (not frames or job.get('strategy')=='prismatic'):
        for u in ix.web_directions(plan):
            axis=machine.direction(u)
            if frames and axis not in axes:pending.append('腹板或肩根漏排 · '+axis_label(axis))
            axes.setdefault(axis,None)
    # A job matching a truncated lookup is still incomplete. Include the
    # original process and face-inventory IDs, without guessing an axis.
    seen={v.get('feature_id') for v in lookup.get('items',())}
    inventory=(plan.get('face_review') or {}).get('coverage') or {}
    omitted={v.get('id') for v in inventory.get('records',())}-seen
    for item in plan.get('template_matches',()):
        key=item.get('feature_id')
        if key in seen:continue
        omitted.add(key)
        try:axis=machine.direction((item.get('descriptor') or {}).get('access_axis'))
        except ValueError:continue
        axes.setdefault(axis,None)
    for key in sorted(str(v or '?') for v in omitted):pending.append(key+' · 原始特征未进入排程表')
    records=job.get('items',()) if frames else lookup.get('items',())
    for item in records:
        if item.get('level')=='REF':continue
        try:axis=feature_direction(plan,item)
        except (KeyError,ValueError,TypeError,IndexError,OverflowError):axis=None
        label=str(item.get('feature_id') or item.get('kind') or '?')
        if axis is None:
            pending.append(label+' · 缺少加工方向证据')
            continue
        if frames and axis not in axes:pending.append(label+' · 未排入对应方向 '+axis_label(axis))
        axes.setdefault(axis,None)
    if not frames:pending.append('未绑定完整多面排程，以下方向仅供核对')
    if not records:pending.append('未取得特征分配证据')
    directions=[]
    for axis,frame in axes.items():
        state=_suggest(ctx,axis)
        station=None
        support=None
        if frame:
            station=frame['station']
            support=frame['support']
            if machine.reachable(ctx,axis,support) and state!='unknown':
                state='back' if support==BACK else 'direct' if axis==Z else 'index'
            else:
                pending.append(axis_label(axis)+' · 独立支承需另核夹持与找正')
                state='remount' if support in machine.SIDES and axis==support else 'unknown'
        directions.append(dict(axis=list(axis),station=station,support=list(support) if support else None,state=state))
    return dict(scope='simulated_fixed_axes',whole_part_complete=False,production_release=False,
                accessibility_proven=bool(frames and not missing and not pending),missing_scans=missing,
                station_count=frames[-1]['station'] if frames else 0,directions=directions,unresolved=pending)


def setup_lines(plan,job=None):
    """Short summary for both the automatic-programming tree and HTML report."""
    lookup=plan.get('process_lookup') or {}
    if not lookup:return []
    if not (lookup.get('context') or {}).get('machine'):
        return [('机床轴数待核','请选择机床及是否允许翻面，再确认各方向装夹')]
    review=setup_review(plan,job)
    missing=review['missing_scans']
    result=[('六向观察',('缺少 '+ '、'.join(missing) if missing else '6/6')+' · 观察结果不证明可达')]
    station=review['station_count']
    axes=review['directions']
    if station:
        count=sum(v['station'] is not None for v in axes)
        result.append(('定轴与模拟装夹','%d 个方向 · %d 次装夹 · '%(count,station)+
                       ('方向复核通过，实夹待核' if review['accessibility_proven'] else '仍有待核条件')))
    desc={'direct':'首装直达候选','index':'同支承转位候选','back':'翻面方向候选',
          'remount':'需另装','blocked':'当前装夹不可达','unknown':'方向待核'}
    for kind,title in desc.items():
        values=[axis_label(v['axis']) for v in axes if v['state']==kind and v['station'] is None]
        if values:result.append((title,'、'.join(values)+' · 未计为已加工'))
    pending=review['unresolved']
    for line in pending[:4]:result.append(('装夹待核',line))
    if len(pending)>4:result.append(('装夹待核','另有 %d 项，逐项复核入口与夹持'%(len(pending)-4)))
    return result


def preview(lookup):
    groups=rows_for(lookup,strict=False)
    ctx=(lookup or {}).get('context',{})
    brief=machine.title(ctx)
    items=(lookup or {}).get('items',[])
    if not groups and not any('indexing' in it for it in items):
        return [('机床与装夹',brief+' · 行程和实夹待核')]+reorient(lookup) if 'machine' in ctx else []
    n=sum(i['level']!='REF' for i in items)
    current=sum(len(v)for plate,axis,v in groups if plate==Z)
    rear=sum(len(v)for plate,axis,v in groups if plate==BACK)
    rest=n-current-rear
    return [('模拟装夹 · 特征覆盖',brief+' · 首装 %d/%d · 翻面 %d · 待核 %d'%(current,n,rear,rest)),
            ('同一支承完成全部特征','首装未证实全部覆盖' if current<n else '方向初筛覆盖，实夹与精度待核')]+[
        (('首装' if plate==Z else '翻面')+' · '+axis_label(axis),
         machine.approach(ctx,axis,plate).reason+' · %d 项 · '%len(v)+
         '、'.join(dict.fromkeys(it['label'] for it in v)))for plate,axis,v in groups]+reorient(lookup)+[
        ('限制','按模拟底板和刀柄包络试算。机床行程、回转角限、转位扫掠、实际夹具、定位精度待核。')]


def measured(ops,state,nx):
    """Read actual NX execution order, times and local frames, never infer a machine cycle."""
    import WorkbenchLive as live
    session=nx.Session.GetSession()
    _,entries=live.program(session,session.Parts.Work,nx.CAM)
    expected={op.Tag for op in ops}
    require([e[-1].Tag for e in entries if e[-1].Tag in expected]==[op.Tag for op in ops],
            'NX 工序导航器顺序与装夹计划不符')
    view=nx.CAM.CAMSetup.View
    minutes=[];tools=[];frames=[]
    require([o.Name for o in ops]==state['operations'],'装夹工序顺序不一致')
    for op in ops:
        tools.append(int(op.GetParent(view.MachineTool).Tag))
        frames.append(int(op.GetParent(view.Geometry).Tag))
        try:
            value=float(op.GetToolpathTime())
            minutes.append(value if value>0 and math.isfinite(value) else None)
        except Exception:minutes.append(None)
    return dict(tool_tags=tools,geometry_tags=frames,minutes=minutes)


def measurements(state):
    """An NX tag identifies one object within this measurement only."""
    names=state['operations']
    m=state['index_measurement']
    require(len(names)==len(set(names)),'工序标识重复')
    rows=dict(zip(names,zip(m['tool_tags'],m['geometry_tags'],m['minutes'],strict=True),strict=True))
    for tool,frame,minutes in rows.values():
        require(all(type(tag) is int and tag>0 for tag in (tool,frame)),'刀具或局部坐标标识无效')
        require(minutes is None or (finite(minutes) and minutes>0),'工时记录无效')
    return rows


def motion_matches(motion,axis,plate,*,indexed=False):
    """Only attest the recorded scope. A nominal side plane is not the shared plate."""
    if not isinstance(motion,dict) or motion.get('clear') is not True:return False
    try:
        if not machine.axis_matches(axis,motion.get('axis')):return False
        if 'backing' in motion and machine.direction(motion['backing'])!=plate:return False
    except ValueError:return False
    for key in ('axis_match','within_flute','reached','ptp_match'):
        if (key in motion or indexed) and motion.get(key) is not True:return False
    for key in ('plate_clearance_mm','holder_clearance_lower_bound_mm'):
        if key in motion or indexed:
            if not finite(motion.get(key)) or motion[key]<=.001:return False
    return not indexed or 'backing' in motion


def audit(lookup,state,checks):
    groups=rows_for(lookup)
    if not groups:return []
    names=state['operations'];raw=state[state['final_verification']]
    moves=raw.get('motion',{}).get('operations',{})
    sample=raw.get('residual',{}).get('faces',{})
    actual=measurements(state)
    stages={t['feature_id']:t for t in state['rows']}
    require(len(stages)==len(state['rows']),'重复特征工步')
    results=[];plates={};frames={}
    visits={}
    for plate,axis,items in groups:
        ops=[];confirmed=0;clean=0
        for it in items:
            row=stages[it['feature_id']]
            valid=row['status']=='PATH' and bool(row['native'])
            indexed='indexing' in it
            if indexed and [s['stage']['subtype'] for s in row['native']]!=CHAIN:valid=False
            found=[]
            for step,stage in enumerate(row['native'],1):
                retained=[e for e in stage['attempts'] if e.get('retained') is True]
                if not retained or (indexed and len(retained)!=1):valid=False
                for e in retained:
                    name=e['name'];ops.append(name);found.append(name)
                    require(name in actual and name not in visits,'装夹工序缺失或重复')
                    visits[name]=(plate,axis)
                    ev=checks[name];motion=moves.get(name,{})
                    if ev.get('verified') is not True or not motion_matches(motion,axis,plate,indexed=indexed):valid=False
                    tags=ev.get('guard_tags')
                    if not isinstance(tags,list) or len(tags)!=1 or type(tags[0]) is not int or tags[0]<=0:valid=False
                    else:
                        tag=tags[0]
                        require(plates.setdefault(plate,tag)==tag,'同一装夹引用了不同支承')
                        if indexed:
                            expected=it['indexing']
                            segment=e.get('segment') or {}
                            center=segment.get('center')
                            require(machine.direction(segment.get('axis'))==axis and
                                    machine.direction(segment.get('backing'))==plate and
                                    isinstance(center,(list,tuple)) and len(center)==3 and all(finite(x) for x in center)
                                    and math.dist(center,expected['entry_mm'])<=1.e-6,'孔段与定轴入口不一致')
                            require(type(e.get('guard_tag')) is int and e['guard_tag']==tag and
                                type(e.get('index')) is int and e['index']==step and step<=len(CHAIN)
                                and e['tool']==expected['tool_ids'][step-1]
                                and actual[name][1]==frames.setdefault((plate,axis),actual[name][1]),
                                '定轴工序的支承、刀具或局部坐标系不一致')
                            if valid and motion['plate_clearance_mm']<expected['min_gap_mm']-.001:valid=False
            if valid and found:
                if indexed:require(names.index(found[0])<names.index(found[1]),'钻孔先于定心工步')
                confirmed+=1
                if (all(s['status']=='CHECKED' for s in row['native']) and it['face_tags']
                        and all(sample.get(str(t),{}).get('count',0)>0 and sample[str(t)].get('stock')==[]
                            and sample[str(t)].get('missing')==[] for t in it['face_tags'])):clean+=1
        in_order=sorted(ops,key=names.index)
        def changes(seq):
            return sum(actual[x][0]!=actual[y][0]for x,y in zip(seq,seq[1:]))
        times=[actual[n][2]for n in in_order]
        results.append(dict(plate=list(plate),axis=list(axis),guard_tag=plates.get(plate),
            features=len(items),replayed=confirmed,clear_samples=clean,operations=in_order,
            changes_before=changes(ops),changes_after=changes(in_order),
            minutes=sum(times)if times and all(times)else None))
    require(len(set(plates.values()))==len(plates),'两次装夹混用了同一底板')
    require(len(set(frames.values()))==len(frames),'不同定轴方向或支承共用局部坐标系')
    # The P4 scheduler batches consecutive holes within one support and
    # orientation. Grouping by support alone can hide Y -> X -> Y returns.
    runs=[key for key,_ in groupby(visits[n] for n in names if n in visits)]
    visit_order=[plate==BACK for plate,_ in runs]
    require(visit_order==sorted(visit_order),'翻面后回到首装支承，装夹记录不连续')
    require(len(runs)==len(set(runs)),'同一支承重复返回已加工刀轴，转位记录不连续')
    return results


def html(lookup,actual):
    from html import escape
    if not actual:return ''
    rows=[]
    for item in actual:
        ops=item['operations']
        title=('首装' if tuple(item['plate'])==Z else '翻面')+' · '+axis_label(item['axis'])
        vals=[title,str(item['guard_tag'] or '未核'),'%d / %d'%(item['replayed'],item['features']),
              str(item['clear_samples']),str(len(ops)),'%d → %d'%(item['changes_before'],item['changes_after']),
              '%.2f'%item['minutes'] if item['minutes'] else '未核']
        rows.append('<tr>'+''.join('<td>'+escape(s)+'</td>'for s in vals)+'</tr>')
    return ('<section><b>同一支承下的特征覆盖 · 模拟方案</b><p>'+escape(preview(lookup)[0][1])+
        '</p><table><tr><th>支承与刀轴</th><th>底板实体号</th><th>独立复查 / 计划</th><th>无警告且采样通过</th>'
        '<th>工序</th><th>组内换刀 · 逐孔 → 分组</th><th>NX 刀路时间 (min)</th></tr>'+''.join(rows)+
        '</table><p>按同一底板实体核对各个定轴方向。换刀仅统计组内相邻工序，用同一批刀具按原特征顺序对比。'
        '时间不含装夹、换刀和转位。已复查不代表公差合格。实际夹具、机床轴限位、转位扫掠和定位误差未验证，禁止上机。</p></section>')
