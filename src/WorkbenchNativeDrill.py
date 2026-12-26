"""Bind qualified source steps to NX feature drilling with explicit linear motion."""
import math


def require(ok,reason):
    if not ok:raise ValueError(reason)


def make(ctx,nx,row,t,event,seg,*,prepared_axis=None):
    import WorkbenchOriginal as src,WorkbenchP4 as p4,complex_cam as cc,xc_hole_cycles as cycles
    setup=ctx['setup'];oc=setup.CAMOperationCollection;part=ctx['part'];c=ctx['cfg']
    sub=event['stage']['subtype']
    kind={'DRILLING':'DRILLING','COUNTERBORING':'DRILLING','BORING':'BORING_REAMING',
          'SPOT_DRILLING':'SPOT_DRILLING','COUNTERSINKING':'SPOT_DRILLING'}[sub]
    axis=list(map(float,seg['axis']));u,v=p4.axes(axis)
    face=ctx['faces'][seg['face_tag']]
    if prepared_axis is None:
        local=src.orient(ctx,nx,seg,event)
    else:
        require(ctx.get('oriented_guard') and math.dist(prepared_axis,axis)<1.e-6,'孔轴与已建工位不符')
        event['setup_axis']=axis
        local=ctx
    op=oc.Create(ctx['program'],ctx['drill_method'],ctx['tools'][t['selected_id']],local['wp'],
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
    if ctx.get('target_edges'):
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
        require(item.GetFeature().GetMachiningArea(face)==area and b.GetToolDrivePoint()=='SYS_CL_TIP'
                and b.CycleTable.MotionOutput==nx.CAM.Cycle.MotionOutputTypes.SingleMoves
                and abs(b.HoleDepth.Value-programmed_depth)<1.e-6,'NX 孔段、控制点或深度回读失败')
    for k,v in [('FEATURE',row['feature_id']),('RULE',row['rule']),('SOURCE',event['stage']['template']),
                ('SUBTYPE',sub),('HASH',event['stage']['native_sha256']),('STEP',str(event['index'])),
                ('ADAPTER','hole_making/'+kind)]:
        op.SetUserAttribute('XC_P4_'+k,-1,v,nx.Update.Option.Now)
    seg.update(explicit_nx_drill=True,clearance_abs=safe,approach_mm=max(3.,top+2.))
    event.update(nx_type=type(op).__name__,segment=seg,native_feature=spec['native_cycle_feature_creation'],
                 native_area=str(area),adapter='hole_making/'+kind)
    return op


def linear_check(text,seg):
    """Require the measured NX moves and frame, including the return to clearance."""
    lines=text.splitlines()
    require(not any(l.startswith(('CYCLE/','CIRCLE/','MULTAX/')) for l in lines),'意外的孔加工运动')
    ms,=[list(map(float,l[5:].split(','))) for l in lines if l.startswith('MSYS/')]
    points=[list(map(float,l[5:].split(','))) for l in lines if l.startswith('GOTO/')]
    require(len(ms)==9 and len(points)==5 and [len(q) for q in points]==[6,3,3,3,3] and
            points[0][3:]==[0.,0.,1.] and all(math.isfinite(x) for x in ms+sum(points,[])),'钻孔运动不完整')
    speeds=[]
    mode=None
    for line in lines:
        if line=='RAPID':mode=0.
        elif line.startswith('FEDRAT/'):
            mode=float(line.split('/')[-1].split(',')[-1])
            require(math.isfinite(mode) and mode>0,'钻孔进给无效')
        elif line.startswith('GOTO/'):speeds.append(mode)
    require(speeds[0]==speeds[-1]==0. and all(v and v>0 for v in speeds[1:4]),'点位钻削退刀或切入模式异常')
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
