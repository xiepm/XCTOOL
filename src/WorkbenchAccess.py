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
CHAIN=['SPOT_DRILLING','DRILLING']


def require(v,msg):
    if not v:raise ValueError(msg)


def axis_label(a):
    for k,v in zip('XYZ',a):
        if abs(v)==1:return ('+' if v>0 else '-')+k
    return '斜向 (%+.6f, %+.6f, %+.6f)'%tuple(a)


def margin(axis,center,depth,diameter,flute,sections,bounds,support):
    """Minimum conservative separation from a +/-Z backing plate.
    In the tool-axis direction a section beyond the plate edge cannot strike it.
    Across the tool axis use its larger end diameter, including the first
    holder cylinder from the *flute* end, without assuming extra stickout.
    """
    require(tuple(support) in (Z,BACK) and sum(x!=0 for x in axis)==1 and math.hypot(*axis)==1.,
            '未验证的支承或定轴方向')
    require(len(center)==3 and len(bounds)==6 and all(math.isfinite(x) for x in
        [*bounds,*center,depth,diameter,flute]) and 0<depth<=flute and diameter>0 and sections,'刀具包络数据不足')
    sign=support[2]
    floor=bounds[2 if sign>0 else 5]-6.*sign
    height=(center[2]-floor)*sign
    if axis[2]:return height-depth if tuple(axis)==tuple(support) else -math.inf
    j=0 if axis[0] else 1
    distance=(center[j]-bounds[j+(3 if axis[j]>0 else 0)])*axis[j]-10.-depth
    low=height-diameter/2
    for s in sections:
        a,b,h=(s[k] for k in ('lower_diameter_mm','upper_diameter_mm','length_mm'))
        require(all(math.isfinite(x) and x>0 for x in (a,b,h)),'刀柄分段尺寸无效')
        low=min(low,max(distance+flute,height-max(a,b)/2))
        flute+=h
    return low


def assembly(tool):
    import WorkbenchHolders as hh,xc_tool_assembly as th
    holder=next(x for x in hh.combinations() if x['label']=='BT40-28-L73')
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
    require(analysis['units']=='mm' and blank['kind']=='auto_block' and len(stock)==6 and
        all(-1.e-6<=s*(stock[i]-bounds[i])<=2.+1.e-6 for i,s in enumerate((-1,-1,-1,1,1,1))),
        '需要已核对的公制自动毛坯')
    options=[]
    for axis in d['observed_axes']:
        if tuple(axis) not in (BACK,(1,0,0),(-1,0,0),(0,1,0),(0,-1,0)):continue
        center=list(d['entry_center_mm'])
        if axis!=d['access_axis']:
            require(kind==PORT and axis==[-x for x in d['access_axis']],'另一端孔口不一致')
            center=[x+k*d['depth_mm'] for x,k in zip(center,axis)]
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
        available=[p for p in choices if p['gap']>.001 and math.isfinite(p['gap'])]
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


def resolve(plan,ref,conditions):
    import xc_nx_bore_groups as bg,xc_nx_regions as nr,xc_hole_tools as ht
    cfg=plan.get('config') or {};analysis=plan.get('analysis',{})
    group=[t for t in plan.get('template_matches',[]) if t.get('kind') in TYPES]
    if not group:return {},{}
    opts={};errors={};holders={}
    if (ref.get('sha256')!=cat.V9 or cfg.get('automatic_hole_method')!='mixed' or
            cfg.get('face_policy') or cfg.get('tool_assemblies') or (conditions or {}).get('fixture')
            or cfg.get('clearance',0)<=5. or not analysis.get('edges')):
        return {},{i['feature_id']:'需另核刀库、装夹、保护面及安全距离' for i in group}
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
            candidates=alternatives(k,d,analysis,cfg['setup_binding']['blank'],catalog,holders)
            opts[key]=[v for v in candidates if machine.reachable(conditions,v['axis'],v['plate'])]
            require(opts[key],'当前支承下刀柄余隙不足，需翻面另装或更换刀柄')
        except (KeyError,TypeError,ValueError,IndexError,OSError) as err:errors[key]=str(err)[:92]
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

def rows_for(lookup):
    if not lookup:return []
    items=[it for it in lookup.get('items',[]) if it['level']!='REF']
    if not any(it.get('dimensions',{}).get('native_basis') for it in items):return []
    groups=defaultdict(list)
    for it in items:
        if it.get('indexing'):
            ev=it['indexing']
            groups[tuple(ev['plate']),tuple(ev['axis'])].append(it)
        elif (it['level']=='P4' and it['kind'] in ('cone_bottom_bore','filleted_slot','through_bore','blind_bore','countersunk_through_bore')
              and tuple(it['dimensions'].get('access_axis',Z))==Z):
            groups[Z,Z].append(it)
    ordered=sorted(groups,key=lambda p:(p[0]!=Z,p[1]!=p[0],p[1]))
    return [(plate,axis,groups[plate,axis]) for plate,axis in ordered]


def reorient(lookup):
    """List excluded directions once per feature. These are not proven setups."""
    ctx=(lookup or {}).get('context',{})
    if 'machine' not in ctx:return []
    sides=defaultdict(int)
    for it in lookup.get('items',[]):
        if it.get('level')!='P5':continue
        d=it.get('dimensions',{})
        axes=d.get('observed_axes') or [d.get('access_axis')]
        if not axes[0] or any(machine.permitted(ctx,u) for u in axes):continue
        if not all(isinstance(u,(list,tuple)) and len(u)==3 and
                   all(type(x) in (int,float) for x in u) and abs(math.hypot(*u)-1)<1.e-6 for u in axes):continue
        sides[' 或 '.join(dict.fromkeys(axis_label(u) for u in axes))]+=1
    return [('需另装 · '+key,'%d 项 · 转至主轴方向后重建 MCS，另核夹持与刀具'%n) for key,n in sorted(sides.items())]


def preview(lookup):
    groups=rows_for(lookup)
    ctx=(lookup or {}).get('context',{})
    brief=machine.title(ctx)
    if not groups:
        return [('机床与装夹',brief+' · 行程和实夹待核')]+reorient(lookup) if 'machine' in ctx else []
    n=sum(i['level']!='REF' for i in lookup['items'])
    current=sum(len(v)for plate,axis,v in groups if plate==Z)
    rear=sum(len(v)for plate,axis,v in groups if plate==BACK)
    rest=n-current-rear
    return [('模拟装夹 · 特征覆盖',brief+' · 首装 %d/%d · 翻面 %d · 待核 %d'%(current,n,rear,rest)),
            ('同一支承完成全部特征','首装无法覆盖全部' if current<n else '方向初筛覆盖，实夹与精度待核')]+[
        (('首装' if plate==Z else '翻面')+' · '+axis_label(axis),
         '%d 项 · '%len(v)+'、'.join(dict.fromkeys(it['label'] for it in v)))for plate,axis,v in groups]+reorient(lookup)+[
        ('限制','按模拟底板和刀柄包络试算。机床转位、实际夹具、定位精度待核。')]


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


def audit(lookup,state,checks):
    groups=rows_for(lookup)
    if not groups:return []
    m=state['index_measurement']
    names=state['operations'];raw=state[state['final_verification']]
    moves=raw.get('motion',{}).get('operations',{})
    sample=raw.get('residual',{}).get('faces',{})
    actual=dict(zip(names,zip(m['tool_tags'],m['geometry_tags'],m['minutes'],strict=True),strict=True))
    stages={t['feature_id']:t for t in state['rows']}
    results=[];plates={};frames={}
    for plate,axis,items in groups:
        ops=[];confirmed=0;clean=0
        for it in items:
            row=stages[it['feature_id']]
            valid=row['status']=='PATH' and bool(row['native'])
            found=[]
            for stage in row['native']:
                retained=[e for e in stage['attempts'] if e.get('retained')]
                if not retained:valid=False
                for e in retained:
                    name=e['name'];ops.append(name);found.append(name)
                    ev=checks[name];motion=moves.get(name,{})
                    if (not ev.get('verified') or not motion.get('clear') or not motion.get('within_flute',True)
                        or math.dist(motion.get('axis',[-2]*3),axis)>1.e-6):valid=False
                    if len(ev.get('guard_tags',[]))!=1:valid=False
                    else:
                        tag=ev['guard_tags'][0]
                        require(plates.setdefault(plate,tag)==tag,'同一装夹引用了不同支承')
                        if 'indexing' in it:
                            expected=it['indexing']
                            require(e.get('guard_tag')==tag and e['tool']==expected['tool_ids'][e['index']-1]
                                and actual[name][1]==frames.setdefault((plate,axis),actual[name][1]),
                                '定轴工序的支承、刀具或局部坐标系不一致')
                            if (motion.get('backing')!=list(plate) or motion.get('ptp_match') is not True
                                or motion.get('plate_clearance_mm',0)<expected['min_gap_mm']-.001):valid=False
            if valid and found:
                confirmed+=1
                if (all(s['status']=='CHECKED' for s in row['native']) and it['face_tags']
                        and all(sample.get(str(t),{}).get('count',0)>0 and sample[str(t)].get('stock')==[]
                            and sample[str(t)].get('missing')==[] for t in it['face_tags'])):clean+=1
        in_order=sorted(ops,key=names.index)
        require(len(in_order)==len(set(in_order)),'装夹工序重复')
        def changes(seq):
            return sum(actual[x][0]!=actual[y][0]for x,y in zip(seq,seq[1:]))
        times=[actual[n][2]for n in in_order]
        results.append(dict(plate=list(plate),axis=list(axis),guard_tag=plates.get(plate),
            features=len(items),replayed=confirmed,clear_samples=clean,operations=in_order,
            changes_before=changes(ops),changes_after=changes(in_order),
            minutes=sum(times)if times and all(times)else None))
    require(len(set(plates.values()))==len(plates),'两次装夹混用了同一底板')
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
