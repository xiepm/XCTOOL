"""Multi-directional prismatic milling trials on a continuous NX workpiece."""
import json,math
import WorkbenchP4 as p4
import WorkbenchCatalogCutters as catalog
import WorkbenchMachine as machine

Z,BACK=machine.Z,machine.BACK
def require(ok,why):
    if not ok:raise ValueError(why)


def setups(context,side):
    """First/bottom supports, and an optional independent side remount.

    A rotary index is possible only in the machine's working plane. It still
    requires a collision-free backing plate, checked in the NX replay.
    """
    model,flip=machine.settings(context)
    if not flip or tuple(side) not in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0)):return
    side=tuple(side)
    indexed=machine.reachable(context,side,BACK)
    return [dict(axis=Z,support=Z,station=1),dict(axis=BACK,support=BACK,station=2),
            dict(axis=side,support=BACK if indexed else side,station=2 if indexed else 3)]


def plan(r,rows=None):
    from xc_nx_regions import Body
    import xc_multiview
    lookup=r.get('process_lookup') or {}
    ref=lookup.get('tool_library') or {}
    context=lookup.get('context',{})
    if ref.get('sha256')!=catalog.V9 or not context.get('allow_flip') or r.get('queue_edit_base'):return
    review=(r.get('face_review') or {}).get('coverage') or {}
    if not review or review.get('questions') or review.get('unassigned'):return
    items=[v for v in lookup['items'] if v['level']=='P5']
    kinds={v['kind'] for v in items}
    if not {'mv_profile','mv_land','mv_boss','mv_bevel','mv_sink_blind'}<=kinds:return
    if kinds-{'mv_profile','mv_land','mv_boss','mv_bevel','mv_sink_blind','mv_notch','mv_open','mv_closed',
              'mv_slot','mv_rectangle','mv_transition','mv_boss_land','radial_through_bore'}:return
    required=[v for v in lookup['items'] if v['level']!='REF']
    if (any(v.get('thread_data') or v['level'] not in ('P4','P5') for v in required) or
            {v['feature_id'] for v in required}!={v['id'] for v in review['records']} or
            len(required)!=len(review['records'])):return
    direct=[v for v in required if v['level']=='P4']
    if (not any(v['kind']=='countersunk_through_bore' for v in direct) or
            any(v['kind'] not in ('countersunk_through_bore','radial_through_bore')for v in direct)):return
    if rows is not None and [v['feature_id']for v in rows]!=[v['feature_id']for v in direct]:return
    a=r['analysis']
    report=r['nx_feature_recognition']
    if a['units']!='mm' or report.get('status')!='ok' or not report.get('restored') or report.get('threads'):return
    box=r['config']['setup_binding']['blank']
    if box['kind']!='auto_block' or max(box['offsets'].values())>1.00001 or abs(box['offsets']['NegativeZ'])>.00001:return
    ob=Body(a)
    if ob.invalid:return
    shapes={(kind,frozenset(ts)):dict(d,native_basis='nx_multiview') for kind,ts,d in xc_multiview.candidates(ob,report)}
    bosses=[v for v in items if v['kind']=='mv_boss']
    sides={tuple(v['dimensions']['access_axis'])for v in bosses}
    if len(sides)!=1:return
    side,=sides
    fixtures=setups(context,side)
    if not fixtures:return
    for v in required:
        kind=v['kind'];d=v['dimensions'];tags=frozenset(v['face_tags'])
        if kind=='radial_through_bore':
            if (tuple(d['access_axis'])!=side or len(tags)!=1 or d.get('native_basis')!='nx_axis_and_end_planes'
                    or d['diameter_mm']<2 or d['diameter_mm']>4 or d['depth_mm']<=0):return
        elif kind=='countersunk_through_bore':
            if ('mv_sink_through',tags) not in shapes:return
        else:
            if d!=shapes.get((kind,tags)):return
            intended=side if kind=='mv_boss' else Z if kind=='mv_notch' else BACK
            if tuple(d['access_axis'])!=intended:return
            if kind=='mv_bevel' and abs(d['slope_deg']-45.)>.01:return
    def proj(p):
        return sum(x*y for x,y in zip(side,p))
    base=[t for t,f in ob.faces.items() if f['uf_type']==22 and math.dist(f['normal'],side)<1.e-6 and
          all(abs(proj(f['bounds'][:3])-proj(v['dimensions']['entry_center_mm'])+v['dimensions']['depth_mm'])<1.e-5 for v in bosses)]
    if len(base)!=1 or any(v['kind']=='radial_through_bore' and v['dimensions']['entry_face_tag']!=base[0]for v in required):return
    mills=p4.mills(ref)
    cuts={}
    for diam in (6,4,3,2):
        opt=[v for v in mills if v['sourcekind']=='flat' and v['name']=='D%d-精'%diam and
            abs(v['dimensions_mm']['D']-diam)<1.e-6 and v['dimensions_mm']['R']==0 and
            v['dimensions_mm']['L']>=v['dimensions_mm']['FL']>=a['size'][2]+1. and
            v['selected_id'].startswith(catalog.V9+':')]
        if len(opt)!=1:return
        cuts[opt[0]['name']]=opt[0]
    return dict(axes=[s['axis']for s in fixtures],fixtures=fixtures,items=items,base=base,cuts=cuts)


def drills(r,rows,job):
    """Bind each physical segment, including the true apex of a blind hole."""
    import xc_multiview,xc_hole_tools
    from xc_nx_regions import Body
    schedule=[]
    holes={frozenset(t):d for k,t,d in xc_multiview.sink_groups(Body(r['analysis'])) if k=='mv_sink_blind'}
    ref=r['process_lookup']['tool_library']
    db=xc_hole_tools.catalog(ref['path'])
    require(db['sha256']==catalog.V9,'钻头库版本不符')
    spot=catalog.spec('9007230060000')
    sink=catalog.spec('9055010083000')
    for row in rows:
        for a in row['native']:
            target,=a['targets']
            seg=target['segment']
            sub=a['stage']['subtype']
            if sub=='COUNTERSINKING':
                require(target['feature_drill'] and sink['minimum_bore_mm']<seg['diameter']<seg['countersink_diameter']<sink['dimensions_mm']['D']
                        and abs(seg['angle']-90)<1.e-6,'锥口范围不符')
                target['tool']=sink
            elif sub=='SPOT_DRILLING':
                target['tool']=spot
                seg['depth']=min(1.,seg['diameter']*.35)
            elif sub=='DRILLING':
                seg['depth']+=.15
            else:raise ValueError('未知孔工序')
            target['feature_drill']=True
    prototype=next(row['stages']for row in rows if row['kind']=='countersunk_through_bore')
    for v in job['items']:
        kind=v['kind']
        if kind not in ('mv_sink_blind','radial_through_bore'):continue
        axis=tuple(v['dimensions']['access_axis'])
        d=v['dimensions']
        bore,=d['seed_face_tags']
        diam=d['diameter_mm']
        h=d['depth_mm']
        if kind=='mv_sink_blind':
            shape=holes[frozenset(v['face_tags'])]
            require(all(d.get(k)==v for k,v in shape.items()),'盲孔尺寸或归属不符')
            tip=h-d['shoulder_depth_mm']-d['cylinder_length_mm']
            require(tip>0,'盲孔锥底深度无效')
            angle=math.degrees(2*math.atan(diam/(2*tip)))
            drill,=catalog._tip_drills(catalog.supplement_drills(),diam,h,angle)
            drill=dict(drill,sourcekind='drill',point_angle=drill['fields']['230']['value'])
            throat=d['second_diameter_mm']
            require(abs(d['point_angle_deg']-90)<1.e-5 and sink['minimum_bore_mm']<diam<throat<sink['dimensions_mm']['D']
                    and axis==BACK,'反面锥口不符')
            steps=[('DRILLING',drill,h),('COUNTERSINKING',sink,throat/2)]
        else:
            # The P5 side is allowed only as a new, independent clamping.
            require(job['fixtures'][-1]['station']==3 and axis==job['axes'][-1],'需另装的横孔方向不符')
            through=dict(kind='through_bore',stages=[dict(subtype=k)for k in ('SPOT_DRILLING','DRILLING')])
            pair=catalog.axial_pair(ref,through,[dict(diameter=diam,depth=h,axis=Z)],db,[])
            require(pair,'未找到横孔等径钻头')
            drill,depth=pair['DRILLING']
            steps=[('SPOT_DRILLING',spot,min(1.,diam*.35)),('DRILLING',drill,depth+.15)]
        row=dict(feature_id=v['feature_id'],kind=kind,axis=axis,face_tags=v['face_tags'],rule='MV_'+kind,
                 native=[],dimensions=d,segments=p4.cylinders({},v),stages=[],tools=[])
        rows.append(row)
        for i,(sub,tool,depth) in enumerate(steps,1):
            seg=dict(face_tag=bore,center=d['entry_center_mm'],axis=axis,depth=depth,diameter=diam)
            if sub=='COUNTERSINKING':seg.update(countersink_diameter=throat,angle=90.)
            stage=dict(prototype[0],subtype=sub,title={'DRILLING':'钻孔','SPOT_DRILLING':'定心','COUNTERSINKING':'锪孔'}[sub])
            row['stages'].append(stage)
            row['native'].append(dict(stage=stage,index=i,name='SRC_MV_%02d_%d'%(len(rows),i),attempts=[],
                         targets=[dict(tool=tool,segment=seg,feature_drill=True)]))
    for row in rows:
        for a in row['native']:
            item,=a['targets']
            t=item['tool']
            seg=item['segment']
            require(not t['selected_id'].startswith('virtual:') and 0<seg['depth']<t['dimensions_mm']['FL'],'孔刀来源或刃长未核实')
            require(tuple(seg['axis']) in job['axes'],'没有对应装夹的钻孔方向')
            schedule.append((row,a,t,seg))
    return sorted(schedule,key=lambda x:(x[1]['index'],x[2]['selected_id'],x[3]['center']))



REGIONS={
    'SRC_FRONT':('正面外轮廓、缺口与开粗',{'mv_profile','mv_notch'}),
    'SRC_BACK':('反面分层开粗、型腔与带岛轮廓',{'mv_profile','mv_rectangle','mv_open','mv_closed','mv_land','mv_boss_land','mv_slot','mv_transition'}),
    'REST_LANDS':('台阶、槽根与过渡壁补加工',{'mv_land','mv_slot','mv_transition'}),
    'REST_BEVEL':('等高精修倒角带',{'mv_bevel'}),
    'REST_CORNER':('内斜面交角精修',set()),
    'REST_SHARP':('浅凹锐角',set()),
    'SRC_SIDE':('侧面台阶与凸台清根',{'mv_boss','mv_profile'}),
    'REST_BOSS':('凸台侧壁与锥口精修',{'mv_boss'})
}


def resolved(state,detail,replay):
    """Release a reviewed group only against an independently replayed, sampled result."""
    from WorkbenchCurrent import source_entries
    job=state['multiside']
    if (detail['warnings'] or detail['unresolved']!=[] or detail['pending'] or replay['pending']
            or replay['transient'] or replay['passed']!=state['operations']
            or not state['passages'] or not all(v['passed'] for v in state['passages'])
            or state['planar_recut']['status']!='clear'):return set()
    entries={e['name']:e for e in source_entries(state)}
    if set(entries)!=set(state['operations']):return set()
    motion=state[state['final_verification']]['motion']['operations']
    checked=set()
    for item in job['items']:
        fid=item['feature_id']
        names=job['links'].get(fid,[])
        if not names or not job['confirmed'].get(fid):continue
        if all(n in entries and entries[n].get('retained') and entries[n].get('native_builder')
               and not entries[n]['tool'].startswith('virtual:') and motion[n]['clear']
               and math.dist(entries[n]['axis'],motion[n]['axis'])<1.e-6
               and any(entries[n]['guard_tag']==p['guard_tag'] and tuple(entries[n]['axis'])==tuple(p['axis'])
                       for p in job['fixtures']) for n in names):
            checked.add(fid)
    return checked


def assess(folder,state,ctx,before,nx=None):
    import WorkbenchPassages as passages,WorkbenchRegions as regions
    phase=state['final_verification']
    job=state['multiside']
    after=regions.scans(folder,state,phase,ctx)
    if job.get('strategy')=='opposed':
        import WorkbenchProbeReview as review
        after,job['edge_review']=review.review(ctx,nx,folder,phase,after,job.get('oblique_review',[]))
    state['passages']=passages.verify(folder,phase,state)
    links={}
    confirmed={}
    for item in job['items']:
        fid=item['feature_id']
        names=[n for n in state['operations'] if n in REGIONS and item['kind'] in REGIONS[n][1]]
        if job.get('strategy'):
            import WorkbenchIndexed as indexed
            names=indexed.links(job,item,state['operations'])
        for row in state['rows']:
            if row['feature_id']==fid and row['status']=='PATH':
                names.extend(e['name'] for a in row['native']for e in a['attempts'] if e.get('retained'))
        links[fid]=names
        confirmed[fid]=all(not v['stock'] and not v['missing'] and not v['unsampled']
                           for v in (p4.counts(item,scan)for scan in after))
    job.update(links=links,confirmed=confirmed)
    if job.get('shell'):
        names=[n for n in state['operations'] if n in ('SRC_FRONT','SRC_SIDE','REST_LANDS')]
        for label,tags in job['shell_groups'].items():
            key='SHELL_'+label
            links[key]=indexed.supplemental_links(label,state['operations']) if job.get('strategy')=='opposed' else names
            confirmed[key]=all(not v['stock'] and not v['missing'] and not v['unsampled']
                               for v in (p4.counts(dict(face_tags=tags),scan) for scan in after))
    if job.get('strategy')=='opposed':indexed.opposed_checks(job,state,after,links,confirmed)
    issues=[]
    if job.get('strategy')=='opposed' and not job['edge_review'].get('edge_probe',{}).get('passed'):
        issues.append('实体边界与网格距离待核')
    if any(v['stock'] for v in after):issues.append('仍有余量')
    if any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in after):issues.append('材料或网格需复核')
    if not all(v['passed'] for v in state['passages']):issues.append('通孔待复核')
    if not all(confirmed.values()) or not all(links.values()):issues.append('分区未完整覆盖')
    if job.get('oblique_review') and not job.get('edge_review',{}).get('oblique_ok'):issues.append('微小字壁改用斜向测点，需复核')
    if state[phase].get('motion',{}).get('unresolved')!=[]:issues.append('刀位待复核')
    state['retained_repair_count']=sum(n.startswith('REST_') for n in state['operations'])
    clear_text='双档复核后无未决点' if job.get('edge_review',{}).get('confirmed') else '双档未检出残料'
    state['planar_recut']=dict(version=1,status='review' if issues else 'clear',reason='、'.join(issues) or clear_text,
                              initial=[v['stock'] for v in before],final=[v['stock'] for v in after])


def verify_origins(text,names,origin):
    blocks=text.split('TOOL PATH/')[1:]
    require([b.split(',',1)[0] for b in blocks]==names,'刀位工序清单不符')
    for b in blocks:
        frames=[list(map(float,l[5:].split(',')))for l in b.splitlines() if l.startswith('MSYS/')]
        require(len(frames)==1 and len(frames[0])==9 and math.dist(frames[0][:3],origin)<.0002,
                '刀路加工原点变化 '+b.split(',',1)[0])


def bind_shoulder(local,nx,row,tool,ev,seg):
    """Cut only the annular seat from its cone rim to the measured flat."""
    import complex_cam as cc
    require(row['kind']=='indexed_port' and ev['index']==2 and
            row['native'][0].get('status')=='CHECKED','台肩缺少前置钻孔')
    upper=row['dimensions']['axial_segments'][0]
    require(upper['face_tag']==seg['face_tag'] and
            abs(seg['center'][2]-seg['depth']-upper['bottom_z'])<1.e-5,'台肩底面或孔壁变化')
    op=p4.bind_hole(local,nx,row,tool,ev['name'],seg)
    factory=local['setup'].CAMOperationCollection.CreateBuilder
    mode=nx.CAM.CylinderMillingBuilder.DepthPerRevolutionTypes.RampAngle
    with cc._core._builder(factory(op)) as b:
        b.DepthPerRevolution=mode
        cc._core._value(b,'RampAngle',1.)
        cc._core._commit(b)
    with cc._core._builder(factory(op)) as b:
        hs,=b.Geometry.HoleBossGeom.HoleList.GetContents()
        face=local['faces'][seg['face_tag']]
        feature,=b.GetFeatureGeometry().GeometryList.GetContents()
        # NX 2412 normalizes UseModelDepth to False on a selected STEP2HOLE
        # segment. Check the committed area and explicit depth, then the CLSF.
        require(b.DepthPerRevolution==mode and abs(b.RampAngle.Value-1.)<1.e-6 and
                face.Tag in [f.Tag for f in hs.GetMachiningFeature().GetFaces()] and
                abs(hs.Depth-seg['depth'])<.001 and abs(hs.Diameter-seg['diameter'])<.001
                and str(feature.GetFeature().GetMachiningArea(face))==seg['area']=='FACES_CYLINDER_1',
                '螺旋铣台肩切入角、孔径或深度回读异常')
        ev.update(ramp_degrees=b.RampAngle.Value,use_model_depth=bool(b.GetFeatureGeometry().UseModelDepth),
                  native_area=seg['area'],segment=seg,
                  nx_type=type(op).__name__,adapter='hole_making/HOLE_MILLING')
    for k,v in [('SOURCE',ev['stage']['template']),('SUBTYPE','HOLE_MILLING'),
                ('HASH',ev['stage']['native_sha256']),('STEP',str(ev['index'])),('ADAPTER',ev['adapter'])]:
        op.SetUserAttribute('XC_P4_'+k,-1,v,nx.Update.Option.Now)
    return op


def execute(part,nx,r,folder,state,job):
    import WorkbenchOriginal as original,WorkbenchNativeDrill as native,WorkbenchP4Recheck as qc
    rows=state['rows']
    import WorkbenchIndexed as indexed
    routed=bool(job.get('strategy'))
    chain=indexed.sequence(r,job,state,nx) if routed else drills(r,rows,job)
    tools=list(job['cuts'].values())+[v[2] for v in chain]
    ctx=p4.context(part,nx,r,[dict(kind='tool',tools=[v])for v in tools],'SRC')
    require(not ctx.get('unavailable'),'刀具创建失败 '+str(ctx.get('unavailable')))
    ctx.update(fixtures=[p4.virtual_base(part,nx,ctx['bounds'])],planar_probe=True,marking_faces=job.get('marking_faces',[]))
    if job.get('strategy')=='opposed':
        ctx['target_edges']=r['analysis']['edges']
        ctx['bound_bores']=indexed.opposed_features(part,ctx['body'],job,nx)
        job['bound_bores']={k:int(f.Tag) for k,f in ctx['bound_bores'].items()}
    state.update(tools=ctx['tool_readback'],fixture=dict(model='virtual_test_plate',gap_mm=6.),auxiliary=[],
                 stock_targets=[],multiside=job)
    import WorkbenchRegions as regions,WorkbenchRecut as rest
    from WorkbenchCurrent import source_entries
    ops=[]
    def flush():
        (folder/'stages.json').write_text(json.dumps(state,ensure_ascii=False),'utf8')
    def keep(op,ev,t):
        ev.update(tool=t['selected_id'],guard_tag=int(guard.Tag),axis=axis)
        flush()
        ev.update(p4.checked_path(ctx,nx,op),retained=True)
        ops.append(op)
        state['operations'].append(op.Name)
        flush()
    def cut_holes(ports):
        for row,a,t,seg in chain:
            if tuple(seg['axis'])!=axis or (row['kind']=='indexed_port')!=ports:continue
            state['attempting']=a['name']
            flush()
            ev=dict(name=a['name'],stage=a['stage'],index=a['index'])
            if axis!=support:seg.update(backing=list(support))
            shoulder=a['stage']['subtype']=='HOLE_MILLING'
            if shoulder:
                op=bind_shoulder(local,nx,row,t,ev,seg)
            else:
                op=native.make(local,nx,row,t,ev,seg,prepared_axis=axis)
            a['attempts'].append(ev)
            keep(op,ev,t)
            cls=folder/(op.Name+'_0.cls')
            ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
            ev['clsf_sha256']=qc.sha(cls)
            if not shoulder:ev['motion_readback']=native.linear_check(cls.read_text('gb18030'),ev['segment'])
            a['status']='CHECKED'
            if a['index']==len(row['native']):row['status']='PATH'
            flush()
    def mill(name,cutter,mode='rough',tags=(),feature=None):
        state['attempting']=name
        flush()
        tool=job['cuts'][cutter]
        row=dict(feature_id=name,axis=axis,rule='MV_'+mode,face_tags=list(tags))
        if mode=='bore':
            seg,=p4.cylinders(local,feature)
            row.update(feature,segments=[seg])
            ev=dict(name=name,face_tags=list(tags),region='反面平底孔',segment=seg,feature_id=row['feature_id'])
            state['auxiliary'].append(ev)
            keep(p4.bind_hole(local,nx,row,tool,name,seg),ev,tool)
            return
        ev=dict(name=name,face_tags=list(tags),region='浅凹区' if name=='REST_MARK' else '光刀' if name.startswith('FINISH_') else REGIONS[name][0])
        if job.get('strategy')=='channel':
            ev['region']={'SRC_FRONT':'顶面找平','SRC_SIDE':'横向轮廓、圆底槽及斜面','SRC_BACK':'横孔出口面找平'}[name]
        state['auxiliary'].append(ev)
        if job.get('strategy')=='opposed':
            ev['region']={'FINISH_FRONT':'正面底壁精修','FINISH_BACK':'反面底壁精修','SRC_FRONT':'正面开粗、型腔和轮廓','REST_LANDS':'正面局部余量清根',
                          'SRC_BACK':'反面台阶和出口','REST_BEVEL':'入口和异形内轮廓倒角精修','REST_MARK':'浅凹区及字槽试铣','REST_SHARP':'锐角浅槽分区微铣','REST_CORNER':'内斜面与直壁交角局部清根'}[name]
            if name=='REST_LANDS' and job.get('port_routes'):
                ev['region']='正面型腔和外形清根' if not job['port_fallback'] else '正面清根与剩余孔铣削'
        origin=local
        if job.get('strategy')=='opposed':
            row['local_links']=True
            if name.startswith('FINISH_'):
                row.update(ipw_rest=True,rest_min=.015)
                origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=4.0))
            if name in ('SRC_FRONT','SRC_BACK'):
                row.update(allowance=job['bulk']['allowance'])
                ev.update(rough_allowance_mm=row['allowance'])
            if name in ('REST_LANDS','REST_MARK','REST_SHARP','SRC_BACK'):row['ipw_rest']=True
            if name in ('REST_LANDS','SRC_BACK'):row['rest_min']=.025
            if name=='REST_LANDS':origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=1.5))
            if name in ('SRC_FRONT','SRC_BACK'):
                origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=job['bulk']['stepdown']))
        if name in ('REST_MARK','REST_SHARP'):
            origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=.08,stepover=.08))
        if mode=='steep_finish':
            origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=.04 if name=='REST_BEVEL' and job.get('strategy')=='opposed' else .016 if name=='REST_BEVEL' else .025,steep_angle=30.))
        if name=='REST_CORNER':
            origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=.025,steep_angle=30.))
        if job.get('strategy')=='opposed':
            rates=job['trial_rates'].get(cutter)
            if rates:
                require(indexed.simulation_rates(cutter,origin['cfg'])==rates,'预览进给与生成参数不符')
                origin=dict(origin,cfg=dict(origin['cfg'],**rates))
                ev.update(simulation_only=rates)
        keep(p4.bind(origin,nx,row,tool,name,mode),ev,tool)
    guards={Z:ctx['fixtures'][0]}
    for fixture in job['fixtures']:
        axis=fixture['axis']
        support=fixture['support']
        if support not in guards:guards[support]=qc.direction_guard(part,nx,ctx['body'],support)
        guard=guards[support]
        fixture['guard_tag']=int(guard.Tag)
        local=original.orient(ctx,nx,dict(axis=axis,local_origin=ctx['cfg']['mcs_origin']),dict(name='MV_'+str(len(ops))))
        local=dict(local,fixtures=[guard],oriented_guard=True,cfg=dict(ctx['cfg'],rough_tolerance=.001,tolerance=.001,finish_stepdown=.035))
        if job.get('strategy')=='opposed':
            group=ctx['setup'].CAMGroupCollection.CreateProgram(ctx['program'],'mill_planar','PROGRAM',
                nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,'OP10_FRONT' if axis==Z else 'OP20_BACK')
            local['program']=group
        if routed:
            def intermediate():
                nonlocal before
                state['original_operations']=list(state['operations'])
                state['attempting']='original'
                flush()
                p4.verify(ctx,ops,nx,folder,'original',state)
                flush()
                if ctx.get('oblique_tags'):job['oblique_review']=sorted(ctx['oblique_tags'])
                before=regions.scans(folder,state,'original',ctx)
                require(not any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in before)
                        and state['original'].get('motion',{}).get('unresolved')==[]
                        and all(rest.valid(e) for e in source_entries(state)),'首轮材料或刀路检查异常')
                return {int(t)for v in before for t,x in v['faces'].items()if x['stock']}
            indexed.regions(job,axis,mill,intermediate,lambda:cut_holes(True))
        elif axis==Z:
            mill('SRC_FRONT','D6-精')
        elif axis==BACK:
            mill('SRC_BACK','D6-精')
            state['original_operations']=list(state['operations'])
            state['attempting']='original'
            flush()
            p4.verify(ctx,ops,nx,folder,'original',state)
            flush()
            before=regions.scans(folder,state,'original',ctx)
            require(not any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in before)
                    and state['original'].get('motion',{}).get('unresolved')==[]
                    and all(rest.valid(e) for e in source_entries(state)),'初次材料检查或刀路诊断异常，已停止补加工')
            seen={int(t)for v in before for t,x in v['faces'].items()if x['stock']}
            floors=[t for v in job['items']if v['kind'] in ('mv_land','mv_slot') for t in v['dimensions']['seed_face_tags']]
            if any(seen.intersection(v['face_tags'])for v in job['items'] if v['kind'] in REGIONS['REST_LANDS'][1]):
                mill('REST_LANDS','D2-精',tags=floors)
            bevel=[t for v in job['items']if v['kind']=='mv_bevel'for t in v['face_tags']]
            if seen.intersection(bevel):mill('REST_BEVEL','D3-精','steep_finish',bevel)
        else:
            mill('SRC_SIDE','D4-精',tags=job['base'])
            bosses=[t for v in job['items']if v['kind']=='mv_boss' for t in v['face_tags'] if ctx['info'][t]['uf_type'] in (16,17)]
            mill('REST_BOSS','D2-精','steep_finish',bosses)
        cut_holes(False)
    state['attempting']='ipw'
    flush()
    p4.verify(ctx,ops,nx,folder,'cleanup',state)
    state['final_verification']='cleanup'
    flush()
    job['origin']=list(ctx['cfg']['mcs_origin'])
    verify_origins((folder/'cleanup.cls').read_text('gb18030'),state['operations'],job['origin'])
    assess(folder,state,ctx,before,nx)
    regions.stamp(ctx,nx,state,ops)
    if routed:
        import WorkbenchAccess as access
        state['index_measurement']=access.measured(ops,state,nx)
    state.pop('attempting',None)
    state['status']='REVIEW'
    flush()
    return state,ops
