"""Bind qualified source steps to NX feature drilling with explicit linear motion."""
import hashlib
import math
import re


def require(ok,reason):
    if not ok:raise ValueError(reason)


def adapter_subtype(sub):
    """Actual NX subtype created by make(), distinct from the source recipe."""
    return {'DRILLING':'DRILLING','COUNTERBORING':'DRILLING','BORING':'BORING_REAMING',
            'SPOT_DRILLING':'SPOT_DRILLING','COUNTERSINKING':'SPOT_DRILLING'}[sub]


def make(ctx,nx,row,t,event,seg,*,prepared_axis=None):
    import WorkbenchOriginal as src,WorkbenchP4 as p4,complex_cam as cc,xc_hole_cycles as cycles
    setup=ctx['setup'];oc=setup.CAMOperationCollection;part=ctx['part'];c=ctx['cfg']
    sub=event['stage']['subtype']
    kind=adapter_subtype(sub)
    axis=list(map(float,seg['axis']));u,v=p4.axes(axis)
    face=ctx['faces'][seg['face_tag']]
    if prepared_axis is None:
        local=src.orient(ctx,nx,seg,event)
    else:
        require(ctx.get('oriented_guard') and math.dist(prepared_axis,axis)<1.e-6,'孔轴与已建工位不符')
        event['setup_axis']=axis
        local=ctx
    op=oc.Create(local['program'],ctx['drill_method'],ctx['tools'][t['selected_id']],local['wp'],
                 'hole_making',kind,nx.CAM.OperationCollection.UseDefaultName.FalseValue,event['name'])
    setup.SetTemplateStatus([op],False,False)
    pilot=seg.get('pilot_cylinder_mm',0.)
    programmed_depth=seg['depth']-pilot
    require(0<=pilot<seg['depth'],'导向段深度不符')
    origin=seg['center']
    safe=sum(ctx['bounds'][j+(3 if x>0 else 0)]*x for j,x in enumerate(axis))
    top=max(c['stock_top'],c['stock_side'])
    safe+=top+c['clearance']
    plane=part.Planes.CreatePlane(nx.Point3d(*(x*safe for x in axis)),nx.Vector3d(*axis),nx.SmartObject.UpdateOption.WithinModeling)
    spec=dict(auto_tool=dict(family='drill'),hole=seg,cycle_type='Drill,Bore' if sub=='BORING' else 'Drill',cycle_max_step_mm=None)
    if ctx.get('target_edges') or face.Tag in ctx.get('bound_bores',{}):
        require(ctx['info'][seg['face_tag']]['uf_type']==16 and int(face.GetBody().Tag)==int(ctx['body'].Tag),
                '钻孔圆柱面绑定已失效')
        spec['bound_bore']=ctx['bound_bores'][face.Tag]
    with cc._core._builder(oc.CreateHoleDrillingBuilder(op)) as b:
        cycles.configure(b,spec,face,part,nx,c,plane,op,{op.Tag},cc)
        fg=b.GetFeatureGeometry()
        feature=fg.GeometryList.GetContents()[0].GetFeature()
        feature.SetCoordinateSystem(nx.Point3d(*origin),nx.Vector3d(*u),nx.Vector3d(*v))
        area=feature.GetMachiningArea(face)
        require(area,'找不到孔段加工面')
        fg.SetMachiningArea(area)
        fg.UseModelDepth=False
        b.ControlPointOffset=nx.CAM.HoleDrillingBuilder.ControlPointOffsetType.NotSet
        b.HoleDepthType=nx.CAM.HoleDrillingBuilder.HoleDepthTypes.Rule
        cc._core._value(b,'HoleDepth',programmed_depth)
        b.PredefinedDepth.Status=True
        b.PredefinedDepth.Type=nx.CAM.DimensionRule.Types.Value
        b.PredefinedDepth.Value=programmed_depth
        b.CuttingParameters.TopOffset.Distance=max(3.,top+2.)+pilot
        b.CycleTable.MotionOutput=nx.CAM.Cycle.MotionOutputTypes.SingleMoves
        cc._core._commit(b)
    with cc._core._builder(oc.CreateHoleDrillingBuilder(op)) as b:
        item,=b.GetFeatureGeometry().GeometryList.GetContents()
        require(b.GetFeatureGeometry().GetMachiningArea()==item.GetFeature().GetMachiningArea(face)==area
                and b.GetToolDrivePoint()=='SYS_CL_TIP'
                and b.CycleTable.MotionOutput==nx.CAM.Cycle.MotionOutputTypes.SingleMoves
                and abs(b.HoleDepth.Value-programmed_depth)<1.e-6,'NX 孔段、控制点或深度回读失败')
        # Mixed-template jobs do not run the indexed route's late builder scan.
        event['native_builder']=type(b).__name__
        require(event['native_builder']=='HoleDrillingBuilder','NX 钻孔构建器不符')
        if not ctx.get('before_path'):
            import WorkbenchProcess as process,WorkbenchNativeEvidence as evidence
            params,_=process.inventory(nx.UF.UFSession.GetUFSession().Param,op.Tag,{})
            evidence.collect(params,setup,op,b,nx)
    for k,v in [('FEATURE',row['feature_id']),('RULE',row['rule']),('SOURCE',event['stage']['template']),
                ('SUBTYPE',sub),('HASH',event['stage']['native_sha256']),('STEP',str(event['index'])),
                ('ADAPTER','hole_making/'+kind)]:
        op.SetUserAttribute('XC_P4_'+k,-1,v,nx.Update.Option.Now)
    seg.update(explicit_nx_drill=True,clearance_abs=safe,approach_mm=max(3.,top+2.))
    event.update(nx_type=type(op).__name__,segment=seg,native_feature=spec['native_cycle_feature_creation'],
                 native_area=str(area),adapter='hole_making/'+kind)
    if not ctx.get('before_path'):
        require(_role(row,event,params,ctx['info'],False)=='bound','计算刀路前未核实钻孔选面')
    return op


def single_rates(lines,record=None,*,require_metric=True):
    """Read motion-effective rates. Modal MMPM is local to one operation."""
    speeds=[]
    mode=None
    metric=not require_metric
    pending=False
    for line in lines:
        if line=='RAPID' or line.startswith('FEDRAT/'):
            require(not pending,'钻孔进给或快移指令未用于运动')
            pending=True
            if line=='RAPID':
                mode=0.
                continue
            fields=line[7:].split(',')
            if fields[:-1]==['MMPM']:
                metric=True
            else:
                require(metric and len(fields)==1,'未证实进给单位为 mm/min')
            require(re.fullmatch(r'[0-9]+(?:\.[0-9]*)?',fields[-1]),'钻孔进给无效')
            mode=float(fields[-1])
            require(math.isfinite(mode) and mode>0,'钻孔进给无效')
        elif line.startswith('GOTO/'):
            speeds.append(mode)
            pending=False
        elif line.lstrip().upper().startswith(('FEDRAT','RAPID','GOTO','UNITS/')):
            raise ValueError('未识别钻孔进给或运动指令')
    require(not pending and len(speeds)==5 and speeds[0]==speeds[-1]==0.
            and all(v and v>0 for v in speeds[1:4]),'点位钻削退刀或切入模式异常')
    if record is not None:
        for rate,key in zip(speeds[1:4],('approach_feed','feed','retract_feed')):
            value=record.get(key)
            require(type(value) in (int,float) and math.isfinite(value) and value>0
                    and key+'_raw' not in record and abs(rate-value)<1.e-6,
                    '刀位进给与回读不符 '+key)
    return speeds[1:4]


def linear_check(text,seg,*,record=None):
    """Require the measured NX moves and frame, including the return to clearance."""
    lines=text.splitlines()
    require(not any(l.startswith(('CYCLE/','CIRCLE/','MULTAX/')) for l in lines),'意外的孔加工运动')
    ms,=[list(map(float,l[5:].split(','))) for l in lines if l.startswith('MSYS/')]
    points=[list(map(float,l[5:].split(','))) for l in lines if l.startswith('GOTO/')]
    require(len(ms)==9 and len(points)==5 and [len(q) for q in points]==[6,3,3,3,3] and
            points[0][3:]==[0.,0.,1.] and all(math.isfinite(x) for x in ms+sum(points,[])),'钻孔运动不完整')
    # Legacy standalone geometry probes have no unit header. Bound NX moves
    # and every comparison with a measured record require explicit MMPM.
    single_rates(lines,record,require_metric=record is not None or seg.get('explicit_nx_drill'))
    o,u,v=ms[:3],ms[3:6],ms[6:]
    w=[u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3] for i in range(3)]
    require(abs(math.hypot(*u)-1.)<1.e-6 and abs(math.hypot(*v)-1.)<1.e-6
            and abs(sum(a*b for a,b in zip(u,v)))<1.e-6,'CLSF 坐标系异常')
    axis=[u[2],v[2],w[2]]
    require(math.dist(axis,seg['axis'])<1.e-6,'钻孔轴向不一致')
    safe=seg['clearance_abs']-sum(a*b for a,b in zip(seg['center'],axis))
    start=seg['approach_mm']
    require(safe>start>0 and seg['depth']>0,'退刀距离不正确')
    for q,d in zip(points,(safe,start,-seg['depth'],start,safe)):
        xyz=[z+sum(a*b for a,b in zip(row,q)) for z,row in zip(o,(u,v,w))]
        expected=[z+a*d for z,a in zip(seg['center'],axis)]
        require(math.dist(xyz,expected)<.00021,'钻孔位置、深度或退刀不符')
    return dict(axis=axis,source='NX SingleMoves',clear=start,feedto=-seg['depth'],return_verified=True)


def clsf_index(audit,state,raw):
    """Bind each original, pre-label operation to its own measured CLSF block."""
    final=state['final_verification']
    require(final in ('original','cleanup','before','after') and
            hashlib.sha256(raw).hexdigest()==state[final]['clsf_sha256'],'本批刀位摘要不符')
    names=state['operations']
    blocks=raw.decode('gb18030').split('TOOL PATH/')[1:]
    require([block.partition(',TOOL,')[0] for block in blocks]==names==
            [item['id'] for item in audit['operations']] and len(set(names))==len(names),
            '刀位、程序和回读工序顺序不一致')
    return {item['id']:(pos,item['record'],blocks[pos]) for pos,item in enumerate(audit['operations'])}


def _numbers(values,n):
    return (isinstance(values,(tuple,list)) and len(values)==n and
            all(type(x) in (int,float) and math.isfinite(x) for x in values))


def _coaxial(point,direction,center,axis):
    if not all(_numbers(v,3) for v in (point,direction,center,axis)):return False
    axial=sum((x-p)*v for x,p,v in zip(center,point,direction))
    return (abs(math.hypot(*direction)-1.)<1.e-6 and
            min(math.dist(axis,direction),math.dist(axis,[-v for v in direction]))<1.e-6 and
            math.dist(center,[p+axial*v for p,v in zip(point,direction)])<1.e-6)


def _crossed_tip(row,faces,wall,read,axis,related):
    """UF_MODL_ask_face_data returns an enclosing box, not necessarily a tight box.

    At a split conical bottom only its far axial extent may expand. Require
    independent matching cone faces in that same trimmed interval. Never use
    the expanded box as a new cutting depth or enlarge the comparison tolerance.
    """
    dims=row.get('dimensions',{})
    cones=dims.get('cone_face_tags',[])
    if not (dims.get('crossing_face_tags') and len(cones)>1 and len(set(cones))==len(cones)
            and set(cones)<=set(row['face_tags']) and all(k in faces for k in dims['crossing_face_tags'])
            and set(dims['crossing_face_tags']).isdisjoint(row['face_tags'])):
        return False
    j=max(range(3),key=lambda i:abs(axis[i]))
    if abs(axis[j])!=1. or any(v for i,v in enumerate(axis) if i!=j):return False
    end=j if axis[j]>0 else j+3
    expected,actual=wall['bounds'],read['bounds_mm']
    if (any(abs(a-b)>=1.e-6 for i,(a,b) in enumerate(zip(expected,actual)) if i!=end)
            or (actual[end]-expected[end])*axis[j]>=0):return False
    tips=[f for f in related if f['area']=='FACES_BOTTOM' and f['uf_type']==17]
    if len(tips)!=len(cones):return False
    for tag in cones:
        tip=faces[tag]
        box=tip['bounds']
        if not (tip['uf_type']==17 and _numbers(box,6)
                and _coaxial(wall['point'],wall['direction'],tip['point'],tip['direction'])
                and all(box[j]<=v<=box[j+3] for v in (expected[end],actual[end]))):return False
        found=[f for f in tips if f['sense']==tip['sense'] and _numbers(f['bounds_mm'],6)
               and math.dist(f['bounds_mm'],box)<1.e-6]
        if len(found)!=1:return False
        tips.remove(found[0])
    return True


def _role(row,ev,native,faces,historical):
    """Tie the selected UF 8100 area to the original physical wall, not its area name alone."""
    seg=ev['segment']
    tag=seg['face_tag']
    feature=ev['native_feature']
    name=ev['native_area']
    uf,=[q for q in native if q['id']==8100]
    ft,=[q['value'] for q in native if q['id']==8101]
    require(uf['type']==20 and uf['name']=='Geometry Roles' and 'pending' in uf and
            ft==feature['type'] and ft in ('NXHOLECENTER','NXHOLE') and
            re.fullmatch(r'FACES_CYLINDER_[0-9]+',name),'孔加工区域或特征类型不符')
    require(type(tag) is int and tag>0 and type(feature['face_tag']) is int
            and feature['face_tag']==tag and tag in row['face_tags']
            and tag in faces,'计划孔面与原生特征绑定不符')
    wall=faces[tag]
    direction,point=wall['direction'],wall['point']
    center,axis=seg['center'],seg['axis']
    require(wall['uf_type']==16 and wall['sense']==-1 and _numbers(wall['bounds'],6)
            and _numbers([wall['radius']],1) and wall['radius']>0
            and _coaxial(point,direction,center,axis),'计划孔壁、中心或轴向不符')
    # Archived UF-only receipts predate typed views. Do not upgrade them or
    # treat a missing/failed modern field as the old uniform format.
    if historical and not any('effective' in q for q in native):return 'legacy_raw'
    view=uf['effective']
    require(view['via']=='GetFeatureGeometry' and view['status']=='partial' and
            view['fields']['area']==name and view['fields']['model_depth'] is False,
            '回读加工区域或深度来源不符')
    if historical and 'roles' not in view and not any(
            q['id']==2034 and 'channel_ids' in q.get('effective',{}) for q in native):
        return 'legacy_area'
    roles=view['roles']
    related=roles['faces']
    source='Body.GetFaces' if ft=='NXHOLECENTER' else 'CAMFeature.GetFaces'
    selected=[q for q in related if q['area']==name]
    require(roles['feature_type']==ft and roles['source']==source+' + FBM.Feature.GetMachiningArea' and
            type(roles['selected_count']) is int and roles['selected_count']==len(selected)>0,
            '选区面数量、特征或来源不符')
    bound=set()
    for read in selected:
        box=read['bounds_mm']
        require(read['uf_type']==16 and read['sense']==-1 and _numbers(box,6) and
                all(a<=b for a,b in zip(box[:3],box[3:])) and _numbers(read['axis'],3) and
                _numbers([read['radius_mm']],1) and read['radius_mm']>0,'选区圆柱面数据无效')
        # Compare the programmed wall, not cutter diameter. Spot drills and
        # pilots for a stepped bore need not be the diameter of the entry wall.
        matches=[k for k,f in faces.items() if f['uf_type']==16 and f['sense']==-1
                 and abs(f['radius']-read['radius_mm'])<1.e-6 and math.dist(f['direction'],read['axis'])<1.e-6
                 and (math.dist(f['bounds'],box)<1.e-6 or
                      k==tag and _crossed_tip(row,faces,f,read,axis,related))]
        require(len(matches)==1 and matches[0] in row['face_tags'] and matches[0] not in bound,
                '回读孔壁与计划面未唯一对应')
        k=matches[0]
        other=faces[k]
        require(abs(other['radius']-wall['radius'])<1.e-6 and
                _coaxial(point,direction,other['point'],other['direction']),'选区包含不同直径或非同轴孔壁')
        bound.add(k)
    require(tag in bound,'选区未包含计划孔壁')
    return 'bound'


def verify_feeds(state,audit,raw,*,plan=None,historical=False):
    """Check retained SingleMoves. With a plan, count only fully bound holes.

    Unbound callers can check the five moves alone. Archived partial geometry
    remains pending; never count it as a verified binding.
    """
    moves=state.get(state.get('final_verification'),{}).get('motion',{}).get('operations',{})
    confirmed={k:v['single_moves'] for k,v in moves.items() if 'single_moves' in v}
    selected={}
    for row in state.get('rows',[]):
        for step in row.get('native',[]):
            for ev in step.get('attempts',[]):
                if not ev.get('retained'):continue
                seg=ev.get('segment') or {}
                motion=ev.get('motion_readback') or {}
                if not seg.get('explicit_nx_drill') and motion.get('source')!='NX SingleMoves':continue
                key=ev['name']
                require(ev['retained'] is True and key not in selected and key==step['name']
                        and step['status']=='CHECKED' and seg.get('explicit_nx_drill') is True
                        and motion.get('source')=='NX SingleMoves' and confirmed.get(key)==motion,
                        '点位钻削工序或运动回读不一致 '+key)
                selected[key]=(row,ev)
    require(selected.keys()==confirmed.keys(),'点位钻削工序与整批刀位不一致')
    if not selected:return 0
    index=clsf_index(audit,state,raw)
    faces={}
    if plan is not None:
        source=plan.get('analysis',{}).get('faces',[])
        faces={f['tag']:f for f in source}
        require(faces and len(faces)==len(source),'计划孔面缺失或标签重复')
    elif historical:
        raise ValueError('重算缺少计划孔面')
    modes=set()
    for key,(row,ev) in selected.items():
        require(key in index,'缺少点位钻削工序 '+key)
        pos,rec,block=index[key]
        require(rec['name']==key and ev.get('native_builder')==rec['builder']=='HoleDrillingBuilder'
                and ev['adapter']=='hole_making/'+rec['subtype'] and ev['tool']==rec['tool_id']
                and block.splitlines()[0]==key+',TOOL,'+rec['tool'] and block.rstrip().endswith('END-OF-PATH'),
                '点位钻削工序、刀具或构造器不符 '+key)
        try:
            result=linear_check(block,ev['segment'],record=rec)
        except ValueError as exc:
            raise ValueError(key+' · '+str(exc)) from exc
        require(result==confirmed[key],'整批刀位与单工序点位钻削回读不符 '+key)
        if plan is not None:
            try:
                mode=_role(row,ev,audit['operations'][pos]['native'],faces,historical)
            except (AttributeError,IndexError,KeyError,TypeError,ValueError,OverflowError) as exc:
                raise ValueError(key+' · UF 8100 孔面绑定不完整 · '+str(exc)) from exc
            modes.add(mode)
    require(len(modes)<=1,'同批点位钻削孔面回读格式不一致')
    return 0 if modes and 'bound' not in modes else len(selected)
