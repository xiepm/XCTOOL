"""Compile matched prismatic regions into editable NX operations in one workpiece."""
import json
import math

import WorkbenchP4 as p4
from WorkbenchCurrent import require, source_entries

Z=(0.,0.,1.)
POCKETS={'rounded_rectangular_pocket','capsule_slot','through_capsule_slot',
         'closed_pocket','open_pocket'}
BORES={'through_bore','stepped_through_bore','blind_bore','cone_bottom_bore'}
SIDES={'radial_through_bore','step_region'}


def plan(r):
    """Restrict to known executable chains. Keep protected or ambiguous features on review."""
    lookup=r.get('process_lookup') or {}
    items=lookup.get('items',[])
    c=r.get('config',{})
    a=r.get('analysis',{})
    blank=(c.get('setup_binding') or {}).get('blank',{})
    if (a.get('units')!='mm' or not items or c.get('face_policy') or
            c.get('automatic_hole_method')!='mixed' or c.get('automatic_rough_family')!='mixed'
            or blank.get('kind')!='auto_block' or r.get('face_review',{}).get('open_profiles')):
        return
    if not any(v['kind'] in POCKETS for v in items):return
    axes=[Z]
    for v in items:
        k=v['kind']
        if v.get('thread_data') or v['dimensions'].get('rim_face_tags'):return
        if v['level']=='REF' and k=='exterior':continue
        if k in POCKETS and v['state']=='csv' and v['stages'] and all(
                e.get('process_type') in ('503','301') for e in v['stages']):continue
        if v['level']!='P4' or k not in BORES|SIDES:return
        if k=='radial_through_bore':
            axis=tuple(v['dimensions']['access_axis'])
            if axis not in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0)):return
            if axis not in axes:axes.append(axis)
    bounds=a['bounds']
    walls=[]
    directions=set()
    for face in a['faces']:
        if face['uf_type']!=22:continue
        for i in (0,1):
            n=face['normal'][i]
            if abs(n)>.999999 and abs(face['bounds'][i]-bounds[i+(3 if n>0 else 0)])<.0001:
                walls.append(face['tag'])
                directions.add((i,n>0))
    if len(directions)!=4:return
    from WorkbenchBracket import select_mill
    library=lookup['tool_library']
    height=blank['bounds'][5]-bounds[2]
    cap=min(20.,min(a['size'][:2])*.45)
    rough=select_mill(library,height,cap,False)
    finish=select_mill(library,height,rough['dimensions_mm']['D'],True)
    top=[f['tag']for f in a['faces'] if f['uf_type']==22 and f['normal'][2]>.999999
         and abs(f['bounds'][5]-bounds[5])<.0001]
    if not top:return
    base={v['dimensions'].get('base_face_tag') for v in items if v['kind']=='exterior'}
    known=set(walls+top).union(t for v in items for t in v.get('face_tags',[]))
    if not known.union(base)=={f['tag'] for f in a['faces']}:return
    slots=[]
    for item in items:
        if item['kind']!='through_capsule_slot':continue
        ends=[f for f in a['faces'] if f['tag'] in item['face_tags'] and f['uf_type']==16]
        d=item['dimensions']
        width=d['width_mm']
        if len(ends)!=2 or any(abs(f['radius']*2-width)>.0001 or abs(f['direction'][2])<.99999 for f in ends):return
        start,end=[f['point']for f in ends]
        if abs(math.dist(start[:2],end[:2])+width-d['length_mm'])>.0001:return
        slots.append(dict(feature_id=item['feature_id'],axis=Z,center=start,end_center=end,diameter=width))
    return dict(axes=axes,walls=walls,top=top,rough=rough,finish=finish,slots=slots)


def execute(part,nx,r,folder,state,job,frames,sources):
    import WorkbenchOriginal as original
    import WorkbenchCsvFrame as csv
    import WorkbenchRecut as rest
    import WorkbenchP4Recheck as qc
    from WorkbenchBracket import select_mill
    selected=r['process_lookup']['tool_library']
    primary=tuple(v for v in state['rows'] if v['kind'] not in SIDES)
    side=[v for v in state['rows'] if v['kind'] in SIDES]
    # Keep the first setup independent of later planned features in the shared ledger.
    state['rows']=list(primary)
    extra=original.prepare(r,primary)
    pool=[job['rough'],job['finish']]+list(sources.values())
    for row in side:
        d=row['dimensions']
        row.update(segments=p4.cylinders({},row),native=[])
        if row['kind']=='radial_through_bore':
            cap=d['diameter_mm']*.75
            cutter=select_mill(selected,d['depth_mm']+1.,cap,True)
            require(cutter['dimensions_mm']['D']>.5*d['diameter_mm'],'侧孔没有可全径清料的铣刀')
        else:
            cutter=select_mill(selected,d['depth_mm']+1.,12.,True)
        row['tools']=[cutter]
        pool.append(cutter)
    state['stock_targets']=[]
    ctx=p4.context(part,nx,r,list(primary)+extra+[dict(kind='tool',tools=[t])for t in pool],'SRC')
    ctx.update(region_schedule=True,stock_tool=job['rough'],wall_allowance=min(.25,float(r['config']['finish_allowance'])),
               planar_probe=True,fixtures=[p4.virtual_base(part,nx,ctx['bounds'])])
    state.update(fixture=dict(model='virtual_test_plate',gap_mm=6.),tools=ctx['tool_readback'],
                 unavailable=ctx.get('unavailable',{}),regions=job,auxiliary=[])
    ops=[]
    def flush():
        (folder/'stages.json').write_text(json.dumps(state,ensure_ascii=False),'utf8')
    def keep(op,ev):
        ev.update(p4.checked_path(ctx,nx,op),retained=True)
        ops.append(op)
        state['operations'].append(op.Name)
        state['auxiliary'].append(ev)
        flush()
    original._generate_primary(part,nx,ctx,folder,state,ops,flush,thread_phase=False)
    require('stock' in state and not state.get('stock_error'),'整体开粗失败 '+str(state.get('stock_error')))
    for v in primary:
        v['status']='PATH' if all(t['status']=='CHECKED'for t in v['native']) else 'INCOMPLETE'
    csv.append(ctx,nx,frames,sources,folder,state,ops,flush)
    state['rows'].extend(side)
    for i,row in enumerate(side,1):
        if row['kind']!='step_region':continue
        tool=row['tools'][0]
        name='SRC_TERRACE_%02d'%i
        op=p4.bind(ctx,nx,row,tool,name,'rough')
        keep(op,dict(tool=tool['selected_id'],feature=row['feature_id'],axis=Z,region='台阶底面及侧壁'))
        row['status']='PATH'
    state['original_operations']=list(state['operations'])
    p4.verify(ctx,ops,nx,folder,'original',state)
    state['final_verification']='original'
    flush()
    before=scans(folder,state,'original',ctx)
    require(all(not v['missing'] and not v['boundary_or_nonmanifold_edges'] for v in before)
            and state['original'].get('motion',{}).get('unresolved')==[],
            '原工序材料或刀位异常，停止补加工')
    require(all(rest.valid(e)for e in source_entries(state))
            and not state.get('csv_frame',{}).get('failures')
            and all(v['status']=='PATH' for v in primary),'原工序有未完成项或检查诊断，停止补加工')
    import WorkbenchPassages
    blocked={}
    if job['slots']:
        interim=dict(rows=[],regions=job,original=state['original'])
        job['initial_slots']=WorkbenchPassages.verify(folder,'original',interim)
        blocked={v['feature_id']:v for v in job['initial_slots'] if not v['passed']}
        flush()
    seen={int(k)for s in before for k,f in s['faces'].items() if f['stock']}
    touched=seen.intersection(job['walls'])
    count=len(ops)
    if seen.intersection(job['top']):
        t=job['finish']
        op=p4.bind(ctx,nx,dict(axis=Z,feature_id='FACE',rule='REST_TOP',face_tags=job['top']),
                   t,'REST_TOP','rough')
        keep(op,dict(tool=t['selected_id'],axis=Z,face_tags=job['top'],region='顶面余量精修'))
    if touched:
        t=job['finish']
        op=p4.bind(ctx,nx,dict(axis=Z,feature_id='EXTERIOR',rule='REST_WALL',face_tags=sorted(touched)),
                   t,'REST_WALLS','steep_finish')
        keep(op,dict(tool=t['selected_id'],axis=Z,face_tags=sorted(touched),region='外壁余量精修'))
    frames_by_id={r0['feature_id']:r0 for r0 in frames}
    last={ev['feature']:ev for ev in state['csv_frame']['steps'] if ev.get('retained')}
    for i,source in enumerate(last.values(),1):
        actual=source['actual']
        plugged=blocked.get(source['feature'])
        if source['source']['process_type']!='503' or (not plugged and max(actual['side_stock'],actual['floor_stock'])<=1.e-6):continue
        row=frames_by_id[source['feature']]
        ev=dict(name='REST_FLOOR_%02d'%i,axis=Z,feature=source['feature'],tool=source['tool'],
                derived_from=source['name'],region='底侧零余量精修',face_tags=row['face_tags'])
        if plugged:
            tool,=[item for item in state['tools'] if item['source_id']==ev['tool']]
            width=row['dimensions']['width_mm']
            dims=tool['parameters']
            require(width/2<dims['TlDiameterBuilder']<width and
                    row['dimensions']['depth_mm']+.2+ctx['cfg']['stock_top']<dims['TlFluteLnBuilder']
                    and state['fixture']['gap_mm']>.2,'通槽刀径、刃长或退出空间不足')
            ev.update(name='REST_SLOT_%02d'%i,blocked_slot=plugged,region='通腰槽出口补加工')
        op=csv.configure(ctx,nx,row,source['source'],ev)
        params=nx.UF.UFSession.GetUFSession().Param
        # UF_PARAM_CUTCOM_TYPE, UF_PARAM_cutcom_type_none. Use the nominal CAM centreline.
        params.SetIntValue(op.Tag,230,0)
        require(params.AskIntValue(op.Tag,230)==0,'精修刀补回读失败')
        keep(op,ev)
    state['retained_repair_count']=len(ops)-count
    for axis in job['axes'][1:]:
        local=original.orient(ctx,nx,dict(axis=axis,local_origin=ctx['cfg']['mcs_origin']),dict(name='REGION_'+str(len(ops))))
        guard=qc.direction_guard(part,nx,ctx['body'],axis)
        for i,row in enumerate(side,1):
            if tuple(row['axis'])!=tuple(axis):continue
            seg,=row['segments']
            t=row['tools'][0]
            name='SRC_RADIAL_%02d'%i
            op=p4.bind_hole(local,nx,row,t,name,seg)
            ev=dict(name=name,segment=seg,tool=t['selected_id'],axis=axis,guard_tag=int(guard.Tag),region='定轴铣通孔')
            ev.update(p4.checked_path(ctx,nx,op),retained=True)
            ops.append(op)
            state['operations'].append(op.Name)
            row.update(status='PATH',native=[dict(stage=dict(subtype='HOLE_MILLING'),attempts=[ev],status='CHECKED')])
            flush()
    require(all(v.get('status')=='PATH' for v in state['rows']),'仍有未完成的装夹工序')
    if len(ops)>count:
        p4.verify(ctx,ops,nx,folder,'cleanup',state)
        state['final_verification']='cleanup'
        flush()
    after=scans(folder,state,state['final_verification'],ctx)
    state['passages']=WorkbenchPassages.verify(folder,state['final_verification'],state) if job['slots'] or any(
        'through' in v['kind']for v in state['rows']) else []
    issues=[]
    if any(v['stock'] for v in after):issues.append('仍有余量')
    if any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in after):issues.append('材料或网格需复查')
    if not all(v['passed'] for v in state['passages']):issues.append('出口阻塞')
    if state[state['final_verification']].get('motion',{}).get('unresolved')!=[]:issues.append('刀位需复核')
    state['planar_recut']=dict(status='review' if issues else 'clear',reason='、'.join(issues) or '双档未检出残料',
                              initial=[v['stock'] for v in before],final=[v['stock']for v in after])
    stamp(ctx,nx,state,ops)
    state['status']='REVIEW'
    flush()
    return state,ops


def scans(folder,state,stage,ctx):
    data=state[stage]
    both=[data['residual'],json.loads((folder/stage/'fine.json').read_bytes())]
    for v in both:
        require(v['mesh_sha256']==data['mesh']['file_sha256'] and v['face_count']==len(ctx['faces']) and
                set(v['faces'])==set(map(str,ctx['faces'])) and all(f['count']for f in v['faces'].values()),
                '整件材料采样不完整')
    return both


def closes_allowance(state,source):
    """A source row retains its own values. Require a later validated, same-area finish."""
    import WorkbenchRecut as rest
    if not state.get('regions') or not source.get('retained'):return False
    phase=state.get('final_verification')
    data=state.get(phase,{})
    names=state.get('operations',[])
    verified=data.get('motion',{})
    if (phase!='cleanup' or state.get('planar_recut',{}).get('status')!='clear'
            or verified.get('unresolved')!=[] or state.get('planar_recut',{}).get('final')!=[0,0]
            or source['name'] not in names or not rest.valid(source)):return False
    candidates=[op for op in state.get('auxiliary',[]) if op.get('derived_from')==source['name']]
    if len(candidates)!=1:return False
    ev=candidates[0]
    if (not ev.get('retained') or not rest.valid(ev) or ev['name'] not in names
            or names.index(ev['name'])<=names.index(source['name'])
            or not verified['operations'].get(ev['name'],{}).get('clear')
            or ev['feature']!=source['feature'] or ev['tool']!=source['tool']):return False
    before=source['actual']
    after=ev['actual']
    return (before['area'] and before['part'] and all(before[k]==after[k] for k in
            ('area','part','walls','auto_wall','walls_only')) and after['auto_wall']
            and not after['walls_only'] and all(abs(after[k])<1.e-7 for k in
            ('side_stock','floor_stock','bottom_offset')))


def stamp(ctx,nx,state,ops):
    specs={e['name']:e for e in source_entries(state)}
    for op in ops:
        t=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        spec=specs[op.Name]
        uid=t.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)
        require(uid==spec['tool'] and not uid.startswith('virtual:'),'刀库来源缺失 '+op.Name)
        with_builder=ctx['setup'].CAMOperationCollection.CreateBuilder(op)
        try:
            spec['native_builder']=type(with_builder).__name__
        finally:with_builder.Destroy()
        op.SetUserAttribute('XC_PARAMETRIC_BUILDER',-1,spec['native_builder'],nx.Update.Option.Now)
        if spec.get('derived_from'):
            op.SetUserAttribute('XC_FINISH_PARENT',-1,spec['derived_from'],nx.Update.Option.Now)


def preview(r,job):
    from WorkbenchFixedReport import LABELS
    items=r['process_lookup']['items']
    rows=[v for v in items if v['state']=='csv']
    yield '装夹顺序',' → '.join(LABELS[tuple(t)]for t in job['axes'])+' · 各方向采用模拟支承'
    yield '区域加工',job['rough']['name']+' 开粗，'+job['finish']['name']+' 按材料复查精修外壁和顶面'
    yield '工艺来源','原表 %d 组 %d 道 · 其余按 P4 补充规则规划'%(len(rows),sum(len(i['stages'])for i in rows))
    for item in items:
        if item['level']=='REF':continue
        seq=' → '.join(step.get('title') or step['subtype'] for step in item['stages'])
        if item['kind']=='radial_through_bore':
            seq=LABELS[tuple(item['dimensions']['access_axis'])]+' · 局部基准螺旋铣通，替代定心钻孔'
        elif item['kind']=='step_region':
            seq='按底面及侧壁创建型腔铣，替代分步平面加工'
        yield item['label']+' · '+item['level'],seq
    yield '补加工与复核','保留原表参数，追加底侧精修 · 原生检查 · 双档全表面采样 · 通孔净径'


def primary_chains(rows,enabled):
    """Batch only independent, parallel hole chains with identical ordered stages."""
    if not enabled:
        return [(row,row['native']) for row in rows]
    groups={}
    for row in rows:
        key=(row['kind'],tuple(row['axis']),tuple(stage['stage']['subtype']for stage in row['native']))
        groups.setdefault(key,[]).append(row)
    schedule=[]
    for (_,axis,chain),group in groups.items():
        if axis!=Z or len(group)<2:
            schedule.extend((row,row['native'])for row in group)
            continue
        for i in range(len(chain)):
            def priority(row):
                s=row['native'][i]
                targets=s.get('targets') or []
                return tuple(t['tool']['selected_id'] for t in targets if t.get('tool'))
            schedule.extend((row,[row['native'][i]])for row in sorted(group,key=priority))
    return schedule
