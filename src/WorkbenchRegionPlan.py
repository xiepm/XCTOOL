"""Project regional operations using the same cutter allocation as the NX generator.

CSV inheritance sentinels are never shop defaults. Check inherited values on
the committed builder before calculation, including conditional IPW passes.
"""
from copy import deepcopy
import hashlib
import json
import math

import WorkbenchPreflight as pf
import WorkbenchRegions as regions


def key(stage):
    return stage.get('equivalent',{}).get('target',stage['tool'])


def preview(part,receipt,job):
    import WorkbenchCsvFrame as csv
    import WorkbenchCsvTools as ct
    plan=deepcopy(receipt)
    frames=csv.ordered(plan)
    rows=regions.p4.build(plan)
    sources={}
    if frames:
        rows=csv.order_features(rows,plan)
        library=ct.Library(plan['process_lookup']['tool_library'])
        for frame in frames:
            for a in frame['stages']:
                uid=key(a)
                if uid in sources:continue
                tool=library.read(a.get('equivalent',{}).get('target_name',a['tool']))
                if a.get('equivalent') and tool['selected_id']!=uid:
                    raise ValueError('预览等效刀身份不符')
                sources[uid]=tool
    allocation=regions.allocate(plan,rows,job,frames,sources)
    return project(part,plan,job,allocation,sources)


def _table(name,tool,stage,cache,derived=False):
    f=stage['parameter_source']
    row=dict(name=name,subtype=stage['subtype'],**pf._tool_fields(tool,cache))
    for field,source,inherit in [('rpm','spindle_rpm',-1.),('feed','cut_feed',-1.),
                                 ('wall_stock','side_stock',-200.),('floor_stock','floor_stock',-200.)]:
        value=float(f[source])
        if value!=inherit:row[field]=value
    if derived:row.update(wall_stock=0.,floor_stock=0.)
    return row


def project(part,plan,job,allocation,sources):
    primary,side,_,frames,_=allocation
    cfg=plan['config']
    cache={}
    ok=[]
    keys=pf.frame_keys(job['axes'],job.get('fixtures'))
    if not keys or tuple(job['axes'][0])!=regions.Z:
        raise ValueError('区域预检需要首装正 Z 方向')
    groups={k:[] for k in keys}
    group=groups[keys[0]]
    def add(row,entry,conditional=False):
        row['conditional']=conditional
        ok.append(row)
        group.append((row['name'],entry))

    def mill(name,tool,mode='rough',conditional=False,feature=None,derived=None):
        sub={'rough':'CAVITY_MILL','steep':'ZLEVEL_PROFILE_STEEP','surface':'AREA_MILL'}[mode]
        row=pf._base(name,sub,tool,cfg,cache)
        if mode!='surface':
            row.update(stepdown=min(cfg['depth_per_cut'],row['d']*.4))
        if mode=='rough':
            row.update(stepover=min(cfg['stepover'],row['d']*.4),ramp_deg=1.,
                       allowance=min(.25,cfg['finish_allowance']) if name=='SRC_STOCK' else 0.)
        native_mode={'rough':'rough','steep':'steep_finish','surface':'shallow_finish'}[mode]
        add(row,dict(stage=dict(subtype=sub),feature_id=feature,mill_mode=native_mode,**(derived or {})),conditional)

    mill('SRC_STOCK',job['rough'])
    for item,chain in regions.primary_chains(primary,True):
        for stage in chain:
            sub=stage['stage']['subtype']
            if stage.get('planning_error'):raise ValueError(stage['planning_error'])
            targets=stage.get('targets') or []
            if not targets:
                choices=stage.get('choices') or []
                if not choices:raise ValueError(stage['name']+' 没有可预检的孔加工刀具')
                seg=stage.get('passage') or min(item['segments'],key=lambda v:v['diameter'],default={})
                targets=[dict(tool=choices[0],segment=seg)]
            for i,target in enumerate(targets,1):
                name=stage['name']+('_%02d'%i if len(targets)>1 else '')
                seg=target.get('segment') or {}
                row=pf._base(name,sub,target['tool'],cfg,cache)
                if sub=='SPOT_DRILLING':row['kind']='spot'
                row.update(depth=seg.get('depth'),hole_diameter=seg.get('diameter'))
                add(row,dict(stage=stage['stage'],feature_id=item['feature_id'],
                             hole_adapter=target.get('feature_drill') is True))
    for i,item in enumerate(frames,1):
        for j,a in enumerate(item['stages'],1):
            row=_table('CV_%02d_%02d'%(i,j),sources[key(a)],a,cache)
            add(row,dict(source=a,feature_id=item['feature_id']))
    for i,item in enumerate(side,1):
        if item['kind']=='step_region':
            mill('SRC_TERRACE_%02d'%i,item['tools'][0],feature=item['feature_id'])
    if job['top']:mill('REST_TOP',job['finish'],conditional=True)
    if job['walls']:mill('REST_WALLS',job['finish'],'steep',conditional=True)
    for i,item in enumerate(frames,1):
        a=item['stages'][-1]
        if a['process_type']!='503':continue
        f=a['parameter_source']
        through=item['kind']=='through_capsule_slot'
        if not through and all(float(f[k])==0. for k in ('side_stock','floor_stock')):continue
        tool=sources[key(a)]
        feature=item['feature_id']
        if through:
            width=item['dimensions']['width_mm']
            if tool['dimensions_mm']['D']<=width/2:
                prior=[v for v in item['stages'][:-1] if v['process_type']=='503' and
                       width/2<sources[key(v)]['dimensions_mm']['D']<width and
                       item['dimensions']['depth_mm']+.2+cfg['stock_top']<sources[key(v)]['dimensions_mm']['FL']]
                if len(prior)==1:
                    prev=prior[0]
                    add(_table('REST_OPEN_%02d'%i,sources[key(prev)],prev,cache,True),
                        dict(source=prev,feature_id=feature),conditional=True)
            add(_table('REST_SLOT_%02d'%i,tool,a,cache,True),
                dict(source=a,feature_id=feature),conditional=True)
        name='REST_FLOOR_%02d'%i
        # Match the retained source that WorkbenchRegions._execute binds. When
        # the passage is already clear only its walls need a finish pass.
        parent=dict(feature=feature,derived_from='CV_%02d_%02d'%(i,len(item['stages'])),
                    region='贯通腰槽侧壁精修' if through else '底侧零余量精修')
        if (any(len(slot['tags']) in (3,9) for slot in job['reliefs']) and
                item['kind']=='rounded_rectangular_pocket' and f['area_face_type']=='3'):
            mill(name,tool,conditional=True,feature=feature,derived=parent)
        else:
            add(_table(name,tool,a,cache,True),dict(source=a,feature_id=feature,**parent),conditional=True)
        import WorkbenchSlotCorner as corner
        trial=corner.select(plan,item,sources)
        if trial:
            local=corner.parameters(cfg,trial)
            name='REST_CORNER_%02d'%i
            row=pf._base(name,'CAVITY_MILL',trial['tool'],local,cache)
            row.update(stepdown=local['depth_per_cut'],stepover=local['stepover'],ramp_deg=1.,allowance=0.)
            add(row,dict(stage=dict(subtype='CAVITY_MILL'),feature_id=feature,mill_mode='rough'),conditional=True)
    if job['surfaces']:
        faces={v['tag']:v for v in plan['analysis']['faces']}
        for i,_ in enumerate(regions.surface_groups(job['surfaces'],faces),1):
            mill('REST_SURFACE' if i==1 else 'REST_SURFACE_%02d'%i,job['ball'],'surface')
    for frame,axis in zip(keys[1:],job['axes'][1:]):
        group=groups[frame]
        for i,slot in enumerate(job['reliefs'],1):
            if tuple(slot['axis'])==tuple(axis):
                mill('SRC_RELIEF_%02d'%i,slot['tool'],feature=slot['feature'])
        for i,item in enumerate(side,1):
            if item['kind']=='step_region' or math.dist(item['axis'],axis)>1.e-8:continue
            seg,=item['segments']
            row=pf._base('SRC_RADIAL_%02d'%i,'HOLE_MILLING',item['tools'][0],cfg,cache)
            row.update(depth=seg['depth'],hole_diameter=seg['diameter'])
            add(row,dict(stage=dict(template='hole_making',subtype='HOLE_MILLING'),feature_id=item['feature_id']))
    entries={name:entry for group in groups.values() for name,entry in group}
    return _assess_candidates(part,plan,ok,entries),groups


def standalone_pockets(part,plan,frames,sources):
    """Prepare the exact original operation identities and separate conditional finishes."""
    import WorkbenchCsvFrame as csv
    import WorkbenchCsvSlot as csv_slot
    records=[]
    parents={}
    entries={}
    cache={}
    for i,item in enumerate(frames,1):
        for j,a in enumerate(item['stages'],1):
            tool=sources[key(a)]
            name='CV_%02d_%02d'%(i,j)
            if not tool.get('selected_id'):raise ValueError('原表工序刀具标识缺失 '+name)
            parents[name]=(item['feature_id'],tool,a)
            entries[name]=dict(source=a,feature_id=item['feature_id'])
            if a.get('csv_sha256')==csv_slot.TABLE:
                if csv_slot.uid(a)!=tool['selected_id']:raise ValueError('通腰槽刀具与工序不符')
                # The V4 slot table selects named child rates with 0 and
                # child allowances with -100. Never pass these as commands.
                v=csv_slot.load_fields(plan['workbench_binding']['resources'],a,item['dimensions']['depth_mm'],None)['values']
                records.append(dict(name=name,subtype=a['subtype'],**pf._tool_fields(tool,cache),
                                    rpm=v['spindle_rpm'],feed=v['cut_feed'],stepdown=v['depth_per_cut'],
                                    wall_stock=v['side_stock'],floor_stock=v['floor_stock']))
            else:
                records.append(_table(name,tool,a,cache))
    for v in csv.bound_finishes(plan,frames):
        feature,tool,stage=parents[v['derived_from']]
        if feature!=v['feature'] or tool['selected_id']!=v['tool']:
            raise ValueError('精修候选原表区域或刀具不一致')
        row=_table(v['name'],tool,stage,cache,True)
        records.append(dict(row,conditional=True))
        entries[v['name']]=dict(v,feature_id=feature)
    return _assess_candidates(part,plan,records,entries)


def exterior_chain(plan):
    """A single fully pinned V6 outline. Compound IPW/parallel operations use their own checks."""
    import WorkbenchCsvChamfer as ch
    q=plan['process_lookup']
    items=q['items']
    if len(items)!=1 or items[0].get('kind')!='exterior' or not ch.eligible(q,items[0]):return False
    return all(s['process_type'] in ('105','106','603') or
               (s['process_type']=='605' and s['nx_builder']=='ZLevelMillingBuilder')
               for s in items[0]['stages'])


def exterior_schedule(part,plan,sources=None):
    import WorkbenchCsvChamfer as ch,WorkbenchCsvNotch as notch,WorkbenchCsvIsland as island
    import WorkbenchCsvTools as ct
    if not exterior_chain(plan):raise ValueError('独立外形工艺范围有变')
    item,=plan['process_lookup']['items']
    bound=plan['workbench_binding']['resources']
    spec=ch.checked(plan,bound,item)
    if spec['target']!=item['face_tags']:raise ValueError('原表外形加工面与预览不符')
    library=ct.Library(bound['tool_library'])
    records=[];entries=[];cache={}
    for j,a in enumerate(item['stages'],1):
        name='CV_01_%02d'%j
        tool=library.read(a['tool'])
        uid=ch.uid(a)
        if (tool['selected_id']!=uid or (sources is not None and sources[a['tool']]['selected_id']!=uid)):
            raise ValueError('外形原表刀具绑定变化 '+name)
        row=_table(name,tool,a,cache)
        # The workbench distinguishes the physical corner radius in the dimensional fields.
        if a['process_type']=='603':
            if not tool['chamfer']['ok'] or tool['chamfer']['source_id']!=uid:
                raise ValueError('倒角刀来源不符')
            row['kind']='chamfer'
        if row['kind']=='bull_nose':row['kind']='mill'
        if a['process_type']=='106':
            depth=float(a['parameter_source']['depth_per_cut'])
            if depth!=-2.:row['stepdown']=depth
        records.append(row)
        entries.append((name,dict(source=a,feature_id=item['feature_id'])))
    if item['source']['sha256']==notch.HASH:
        t=island.tool(bound['tool_library'])
        if records[0]['tool_id']!=t['selected_id']:raise ValueError('缺口补铣须复用原开粗刀具')
        cfg=plan['config']
        row=pf._base(island.OP,'CAVITY_MILL',t,cfg,cache)
        row.update(conditional=True,wall_stock=.1,floor_stock=.1,ramp_deg=1.,
                   stepdown=min(cfg['depth_per_cut'],row['d']*.4),stepover=min(cfg['stepover'],row['d']*.4))
        records.append(row)
        entries.append((island.OP,dict(derived_from=entries[0][0],feature_id=island.FEATURE,
                                       stage=dict(subtype='CAVITY_MILL'),mill_mode='rough')))
    return _assess_candidates(part,plan,records,dict(entries)),entries


def three_step_drilling(frames):
    """Scope: independent spot, drill and rim-chamfer PTP chains only."""
    return bool(frames) and all(
        [s['process_type'] for s in row['stages']]==['11','12','17'] and
        all(s['nx_builder']=='PointToPointBuilder' for s in row['stages'])
        for row in frames)


def bore_milling(plan):
    """Independent net plate with fully evidenced five-stage flat-bottom holes."""
    import WorkbenchCsvBores as bores,WorkbenchCsvBoreMill as bm,WorkbenchCsvCycles as cycles
    try:
        rows=bores.sequence(plan['process_lookup'])
        return bool(rows and all(bm.valid(r) and not any('equivalent' in a for a in r['stages'])
                                 for r in rows)
                    and cycles.net_block(plan) and bores.check_plate(plan,rows))
    except (KeyError,IndexError,TypeError,ValueError,ArithmeticError,OSError,AttributeError):
        return False


def standalone_bore_milling(part,plan,frames,sources,segments):
    """Project the active PTP, cylinder and rim settings for a disposable copy."""
    import WorkbenchCsv as cv,WorkbenchCsvBoreMill as bm,WorkbenchCsvCycles as cycles
    import WorkbenchCsvFrame as frame,WorkbenchMatch as match
    if not bore_milling(plan) or frames!=frame.ordered(plan):
        raise ValueError('平底盲孔五道工艺、区域或孔顺序不符')
    ref=plan['workbench_binding']['resources']['hole']
    bound=cv.validate_rows(ref,match.source_table('hole',ref),match.checked(ref))
    records=[];cache={}
    for i,item in enumerate(frames,1):
        raw=cycles.segment(plan,item)
        if segments.get(item['feature_id'])!=raw:
            raise ValueError('盲孔孔位、孔口或孔深变化')
        for j,stage in enumerate(item['stages'],1):
            src=bound[stage['line']]
            f=stage['parameter_source']
            if src['source']['row_sha256']!=stage['row_sha256'] or src['fields']!=f:
                raise ValueError('平底盲孔工序参数与原表不符 '+str(stage['line']))
            uid=bm.uid(stage)
            if uid not in sources:raise ValueError('平底盲孔预检缺少指定刀具 '+stage['tool'])
            tool=bm.tool(stage,sources[uid])
            r=pf._tool_fields(tool,cache)
            r.pop('point_angle',None)
            r.update(name='CV_%02d_%02d'%(i,j),subtype=stage['subtype'],
                     kind=('spot','drill','flat','flat','chamfer')[j-1],
                     hole_diameter=raw['diameter'],rpm=float(f['spindle_rpm']),feed=float(f['cut_feed']))
            if j==1:
                r['depth']=cycles.target(raw,stage)['depth']
                if stage['csv_sha256'] in bm.STEEL:
                    angle=tool['angled_fields']['TlPointAngBuilder']
                    if not bm.close(angle,90.):raise ValueError('中心钻尖角不符')
                    r['point_angle']=angle
            elif j==2:
                # FEDTO starts on the offset plane. The drill tip stops above the floor.
                pilot=bm.pilot(raw,stage)
                r.update(depth=pilot['depth'],peck_mm=pilot['peck_mm'],point_angle=tool['fields']['230']['value'])
            else:
                r.update(wall_stock=float(f['side_stock']),floor_stock=float(f['floor_stock']))
                if j in (3,4):
                    r.update(depth=raw['depth'],stepdown=float(f['depth_per_cut']),
                             axial_mode='AxialDistance' if j==3 else 'AxialStepover')
                    if j==3:
                        r.update(pf.limits.internal_helix(raw['diameter']-2*r['wall_stock'],r['d'],r['stepdown']))
                else:
                    # Planar chamfer uses bottom offset. Its -2 step field is inactive.
                    r['depth']=float(f['bottom_offset'])
            records.append(r)
    return _assess_candidates(part,plan,records)


def standalone_drilling(part,plan,frames,sources,segments):
    import WorkbenchCsvBores as bores
    import WorkbenchCsvCycles as cycles
    if not three_step_drilling(frames):raise ValueError('点钻、钻孔与孔口倒角原表链不完整')
    records=[]
    cache={}
    for i,item in enumerate(frames,1):
        for j,stage in enumerate(item['stages'],1):
            uid=bores.uid(stage)
            tool=sources[uid]
            if tool.get('selected_id')!=uid:raise ValueError('孔工序预检刀具标识不符')
            seg=cycles.target(segments[item['feature_id']],stage)
            f=stage['parameter_source']
            r=pf._tool_fields(tool,cache)
            r.update(name='CV_%02d_%02d'%(i,j),subtype=stage['subtype'],
                     kind=('spot','drill','chamfer')[j-1],depth=seg['depth'],
                     hole_diameter=seg['diameter'],rpm=float(f['spindle_rpm']),feed=float(f['cut_feed']))
            if j==2:
                r['point_angle']=tool['fields']['230']['value']
            records.append(r)
    return _assess_candidates(part,plan,records)


def _assess_candidates(part,plan,ok,entries=None):
    import WorkbenchProcess as process
    import WorkbenchPreflightComparison as comparison
    cfg=plan['config']
    caps,notes={},[]
    process._conditions(part,{'rpm_max':'XC_MAX_RPM','feed_max':'XC_MAX_FEED_MM_MIN',
                              'hardness_hb':'XC_HB','hardness_hrc':'XC_HRC'},caps,notes)
    material=plan['process_lookup'].get('context',{}).get('material')
    for row in ok:
        for k in ('rpm_max','feed_max','hardness_hrc','hardness_hb','material'):
            if cfg.get(k) is not None:row[k]=cfg[k]
    if len(ok)!=len({r['name'] for r in ok}):raise ValueError('区域加工候选名称重复')
    pre=pf.check(ok,machine=caps,material=material)
    comparison.bind_conditionals(pre,part,entries)
    pre['errors'].extend(notes)
    if pre['errors']:pre['allowed']=False
    return pre


def seal(pre,folder,state):
    raw=json.dumps(pre,ensure_ascii=False,allow_nan=False).encode('utf8')
    (folder/'preflight.json').write_bytes(raw)
    if not pre['allowed'] or pre['errors'] or not pre['simulation_only'] or pre['production_release']:
        raise ValueError('区域工序预检拒绝生成 '+'；'.join(pre['errors'][:3]))
    state.update(preflight=pre['summary'],preflight_sha256=hashlib.sha256(raw).hexdigest())


def _verify_pending_drill(name,read,plan,state):
    """Check the committed NX area before generating a SingleMoves toolpath.

    The active attempt has not yet acquired a retained flag or a CLSF. A
    retried operation can share its key with an earlier rejected tool.
    """
    active=[]
    for row in state.get('rows',[]):
        for stage in row.get('native',[]):
            attempts=stage.get('attempts') or []
            if not attempts:continue
            event=attempts[-1]
            if event.get('name')!=name:continue
            if ((event.get('segment') or {}).get('explicit_nx_drill') or
                    'native_area' in event and event.get('adapter')!='hole_making/HOLE_MILLING'):
                active.append((row,event))
    if not active:return
    import WorkbenchNativeDrill as drill
    try:
        (row,event),=active
        source=plan['analysis']['faces']
        faces={f['tag']:f for f in source}
        if (event['segment']['explicit_nx_drill'] is not True or
                read['record']['builder']!='HoleDrillingBuilder' or
                not faces or len(faces)!=len(source) or
                drill._role(row,event,read['native'],faces,False)!='bound'):
            raise ValueError('工序或选区不符')
    except (AttributeError,IndexError,KeyError,TypeError,ValueError,OverflowError) as exc:
        raise ValueError('计算刀路前孔面核对失败 '+name+' · '+str(exc)) from exc


def bind_guard(ctx,nx,plan,state,folder,pre):
    """Check effective settings on committed NX builders, including inherited rates."""
    import WorkbenchProcess as process
    import WorkbenchPreflightComparison as comparison
    planned={item['record']['name']:item['record'] for item in pre['items']}
    cache={}
    import WorkbenchNcm as ncm
    history={}
    controls={}
    reviews={}
    def guard(op):
        name=process.identity(op)
        if name not in planned:raise ValueError('未排程区域工序 '+name)
        before=planned[name]
        read=process.snapshot(ctx['part'],nx,op,nx.UF.UFSession.GetUFSession(),cache,state,plan,
                              dict(subtype=before['subtype']))
        row=read['record']
        if not row.get('material'):row.pop('material',None)
        history[name]=row
        # Schema identical to preflight.json. Retain the last resolved state of
        # each builder. A subsequent re-generation must pass the guard again.
        event=ctx.get('frame_path_event')
        if event is not None:
            check=pf.check(list(history.values()),before_path=dict(name=name,planned=before,
                 snapshot=read,plan=plan,state=state,event=event))
        else:
            check=pf.check(list(history.values()))
        if read.get('ncm') is not None:controls[name]=ncm.digest(read['ncm'])
        else:controls.pop(name,None)
        if controls:check['ncm_sha256']=dict(controls)
        faults=[s for s in read['unresolved'] if s.startswith(('属性需为有限数值','构建器回读不完整'))]
        try:
            _verify_pending_drill(name,read,plan,state)
        except ValueError as exc:
            faults.append(str(exc))
        for field in ('rpm','feed','d','fl','length'):
            if not pf._number(row.get(field)) or row[field]<=0:faults.append('未读到有效参数 '+field)
        item=next(it for it in check['items'] if it['record']['name']==name)
        before_errors=len(item['assessment']['errors'])
        process.crosscheck(read,item['assessment'])
        # Rebuilding the history omits the previously active snapshot. Save
        # its bound review and the recommendation veto together, including
        # UF4003/4004 details emitted before the separate cross-check.
        current=item['assessment']
        reviews[name]=(tuple(current['review']),current['recommendation'] is None,
                       {k:deepcopy(current[k]) for k in ('outward_proven','closed_outward') if k in current})
        for saved in check['items']:
            uid=saved['record']['name']
            extra,veto,precheck=reviews.get(uid,((),False,{}))
            saved['assessment'].update(deepcopy(precheck))
            if veto:saved['assessment']['recommendation']=None
            for msg in extra:
                if msg not in saved['assessment']['review']:saved['assessment']['review'].append(msg)
                text=uid+' · '+msg
                if text not in check['review']:check['review'].append(text)
        faults.extend(item['assessment']['errors'][before_errors:])
        check['summary']=pf._summary(check['items'])
        # Segments come from planned geometry, not an independent builder read.
        # They are checked by the bore/CLSF contracts and final row comparison.
        bound={k:v for k,v in before.items() if k not in ('depth','hole_diameter','pitch')}
        for diff in comparison._changes(bound,row):
            if diff['kind'] not in ('mapped_subtype',):
                faults.append('与排程不符 '+diff['field']+' '+str(diff['planned'])+' → '+str(diff['actual']))
        check['errors'].extend(name+' · '+f for f in faults)
        if check['errors']:check['allowed']=False
        raw=json.dumps(check,ensure_ascii=False,allow_nan=False).encode('utf8')
        (folder/'prepath.json').write_bytes(raw)
        state['prepath_sha256']=hashlib.sha256(raw).hexdigest()
        if not check['allowed']:raise ValueError('计算刀路前参数拒绝 '+'；'.join(check['errors'][:4]))
    def checkpoint():
        # A rejected conditional pass must not alter the accepted operations.
        saved=deepcopy(history)
        saved_ncm=dict(controls)
        saved_review=deepcopy(reviews)
        raw=(folder/'prepath.json').read_bytes()
        digest=hashlib.sha256(raw).hexdigest()
        if digest!=state['prepath_sha256']:raise ValueError('补加工前参数记录异常')
        def restore():
            newer=(folder/'prepath.json').read_bytes()
            if newer!=raw:
                (folder/('discarded_'+hashlib.sha256(newer).hexdigest()+'.json')).write_bytes(newer)
                (folder/'prepath.json').write_bytes(raw)
            history.clear()
            history.update(saved)
            controls.clear()
            controls.update(saved_ncm)
            reviews.clear()
            reviews.update(saved_review)
            state['prepath_sha256']=digest
        return restore
    ctx['before_path']=guard
    ctx['checkpoint_before_path']=checkpoint


def compare_bound(folder,state,audit):
    """Verify the full effective vector, including rates inherited from NX templates."""
    import WorkbenchPreflightComparison as comparison
    raw=(folder/'prepath.json').read_bytes()
    digest=hashlib.sha256(raw).hexdigest()
    if digest!=state['prepath_sha256']:raise ValueError('刀路计算前参数文件已改变')
    pre=json.loads(raw)
    if not pre['allowed'] or pre['errors'] or not pre['simulation_only'] or pre['production_release']:
        raise ValueError('刀路计算前参数未通过核对')
    order=[v['record']['name'] for v in pre['items']]
    if order!=[v['id'] for v in audit['operations']]:raise ValueError('算前工序与实际顺序不符')
    if 'ncm_sha256' in pre:
        import WorkbenchNcm as ncm
        now={o['id']:ncm.digest(o['ncm']) for o in audit['operations'] if 'ncm' in o}
        if now!=pre['ncm_sha256']:
            changed=[k for k in order if now.get(k)!=pre['ncm_sha256'].get(k)]
            raise ValueError('进退刀或区域转移参数与算前不符 '+', '.join(changed[:6]))
    checked=comparison.compare(pre,audit)
    for result in checked['items']:
        if result['status']!='matched' or result['differences'] or result['new_errors']:
            problem=result['differences'] or result['new_errors'] or [result['status']]
            raise ValueError('NX 算前算后有效参数不一致 '+result['id']+' '+str(problem[0]))
    return digest
