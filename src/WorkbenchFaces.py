"""User-directed NX face cleanup and datum selection on the active workpiece."""
import math
from pathlib import Path
import xc_setup_binding as sb
from WorkbenchPaths import XC


def require(ok,message):
    if not ok:raise ValueError(message)


def target(part,nx):
    import NXOpen.Layer,NXOpen.UF,NXOpen.CAM
    import WorkbenchAutoCam as auto
    session=nx.Session.GetSession()
    require(part and session.Parts.Work.Tag==part.Tag and session.Parts.Display.Tag==part.Tag,'请将待加工零件设为显示和工作部件')
    require(part.PartUnits==nx.BasePart.Units.Millimeters,'仅支持毫米制工作部件')
    if not session.IsCamSessionInitialized() and any(t.IsSolidBody for t in part.Bodies):
        session.CreateCamSession()
    binding=auto.setup_values(part,nx).get('setup_binding')
    return sb.selected_target(part,nx,binding),binding


def rollback(session,mark):
    session.UndoToMark(mark,None)
    session.DeleteUndoMark(mark,None)


def measure(uf,body,*,snapshot=None):
    fs=list(body.GetFaces())
    mass,_=uf.Modeling.AskMassProps3d([body.Tag],1,1,4,1.,1,[.999]+[0.]*10)
    faults=uf.Modeling.AskBodyConsistency(body.Tag)[0]
    kinds={int(f.Tag):int(uf.Modeling.AskFaceData(f.Tag)[0]) for f in fs}
    if snapshot is not None:
        import WorkbenchFaceTrace as trace
        snapshot.extend(trace.snapshot(fs,kinds))
    edges={int(e.Tag):str(e.SolidEdgeType) for e in body.GetEdges()}
    return dict(faces=kinds,edges=edges,planes=list(kinds.values()).count(22),
                cylinder=list(kinds.values()).count(16),faults=faults,bounds=sb.exact_bounds(body,uf),
                volume=mass[1]*1.e9,area=mass[0]*1.e6)


def validate_delta(a,b,tol):
    require(math.isfinite(tol) and .00001<=tol<=.01,'优化容差须在 0.00001 至 0.01 mm 之间')
    require(b['faults']==0 and math.isfinite(b['volume']) and b['volume']>0,'优化后实体一致性检查异常')
    require(max(abs(x-y) for x,y in zip(a['bounds'],b['bounds']))<=tol+1.e-6,'优化后外形极值变化超过设定容差')
    require(abs(a['volume']-b['volume'])<=a['area']*(tol+1.e-6),'优化后体积变化超过检查范围')


def optimize(part,nx,body,faces,tol,clean,binding,*,trace=None):
    """Commit an NX Optimize Face operation, leaving one user undo mark."""
    import NXOpen.Features,NXOpen.UF
    session=nx.Session.GetSession()
    uf=nx.UF.UFSession.GetUFSession()
    require(session.Parts.Work.Tag==part.Tag and body.OwningPart.Tag==part.Tag and body.IsSolidBody and not body.IsOccurrence,'工作实体已变化')
    if binding:sb.validate_current(part,nx,binding)
    require(sb.selected_target(part,nx,binding).Tag==body.Tag,'毛坯或目标实体已变化')
    require(math.isfinite(tol) and .00001<=tol<=.01,'优化容差须在 0.00001 至 0.01 mm 之间')
    all_faces={int(f.Tag):f for f in body.GetFaces()}
    ids={int(f.Tag) for f in faces}
    require(ids and ids<=all_faces.keys(),'请选择当前工件上的面，不能选择毛坯、片体或其他工件')
    require(not clean or ids==all_faces.keys(),'局部优化时不能清理整个实体')
    before=measure(uf,body,snapshot=trace['before'] if trace is not None else None)
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCTOOL 优化面')
    try:
        builder=part.Features.CreateOptimizeFaceBuilder()
        try:
            rule=part.ScRuleFactory.CreateRuleFaceDumb([all_faces[k] for k in sorted(ids)])
            builder.FacesToOptimize.AddRules([rule])
            builder.DistanceTolerance=tol
            builder.CleanBody=clean
            builder.Report=False
            # Native direct edits can return None even when the surfaces changed.
            builder.Commit()
        finally:builder.Destroy()
        require(session.UpdateManager.DoUpdate(mark)==0,'NX 更新失败')
        after=measure(uf,body,snapshot=trace['optimized'] if trace is not None else None)
        validate_delta(before,after,tol)
        if binding:
            refreshed=sb.capture(part,nx,binding['mcs_tag'])
            require(refreshed['body']['tag']==body.Tag,'优化后工件绑定丢失')
            if binding['blank']:require(refreshed['blank'] and refreshed['blank']['kind']==binding['blank']['kind'],'优化后毛坯绑定丢失')
            if refreshed['clearance'] and refreshed['blank']:sb.apply_config({},refreshed)
    except Exception:
        rollback(session,mark)
        raise
    changed=(any(before[k]!=after[k] for k in ('faces','edges','faults'))
             or math.dist(before['bounds'],after['bounds'])>1.e-8 or any(
                 not math.isclose(before[k],after[k],rel_tol=1.e-12,abs_tol=1.e-8) for k in ('area','volume')))
    if not changed:rollback(session,mark)
    return changed,[
        ('优化面已完成，当前部件未自动保存。' if changed else '本次未测得几何变化，已撤销空操作。'),
        '范围 %d 面 · 容差 %g mm · %s'%(len(ids),tol,'清理实体' if clean else '保留未选区域'),
        '面 %d → %d，边 %d → %d'%(len(before['faces']),len(after['faces']),len(before['edges']),len(after['edges'])),
        '平面 %d → %d，圆柱面 %d → %d'%(before['planes'],after['planes'],before['cylinder'],after['cylinder']),
        '体积变化 %+.7g mm³，NX 实体检查通过。'%(after['volume']-before['volume']),
        '请核对关键尺寸、孔口和圆角。需要还原时使用 NX 撤销。' if changed else '可以直接继续识别特征。']


def prepare_geometry(part,nx,*,preview=False):
    session=nx.Session.GetSession()
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XCTOOL 识别前检查')
    try:
        result=_prepare_geometry(part,nx,preview=preview)
    except Exception:
        rollback(session,mark)
        raise
    session.DeleteUndoMark(mark,None)
    return result


def _prepare_geometry(part,nx,*,preview=False):
    """Run NX cleanup on the target only. Rebind all topology after the update."""
    import NXOpen.UF
    import WorkbenchThreads
    body,prior=target(part,nx)
    uf=nx.UF.UFSession.GetUFSession()
    raw=uf.Modeling.AskDistanceToleranceOfPart(part.Tag)
    require(math.isfinite(raw) and raw>0,'工作部件的建模容差无效')
    tol=max(.00001,min(.001,raw))
    original=int(body.Tag)
    faces=list(body.GetFaces())
    # Curves and sketches do not participate in solid recognition. Do not delete
    # them: external curves may carry annotations or be referenced downstream.
    has_paths=bool(prior and list(part.CAMSetup.CAMOperationCollection))
    protected=has_paths or bool(WorkbenchThreads.load(part)['bindings'])
    import WorkbenchFaceTrace
    trace=dict(schema=WorkbenchFaceTrace.VERSION,scope='NX_session',part_tag=int(part.Tag),
               body_tag=original,before=[],optimized=[])
    changed,_=optimize(part,nx,body,faces,tol,True,prior,trace=trace)
    if changed and protected and not preview:
        raise ValueError('优化会改变已关联的加工面。请在无工序、无螺纹绑定的副本中重新分析。')
    body,binding=target(part,nx)
    require(original==body.Tag,'优化后目标实体已变化，请重新选择')
    if prior:
        require(binding and all(prior[k]==binding[k] for k in (
            'mcs_tag','workpiece_tag','mcs_origin','fixture_offset','clearance')),'优化后基准、工件或安全平面变化')
        if prior['blank'] and prior['blank']['kind']=='auto_block':
            require(sb.offsets(prior)==sb.offsets(binding),'优化后毛坯余量变化')
    tags=sorted(int(f.Tag) for f in body.GetFaces())
    if not changed:trace['optimized']=trace['before']  # the empty edit was rolled back
    require(tags==[f['tag'] for f in trace['optimized']],'优化后实体面标识已变化，请重新分析')
    proof=dict(body_tag=original,before=len(faces),after=len(tags),tolerance_mm=tol,
               changed=changed,face_tags=tags,face_trace=trace)
    return body,binding,proof


def summary(proof):
    return ('优化面完成' if proof['changed'] else '优化面检查完成')+' · %d → %d 面 · %g mm'%(
        proof['before'],proof['after'],proof['tolerance_mm'])


def candidates(box):
    require(len(box)==6 and all(math.isfinite(x)for x in box) and all(x<y for x,y in zip(box,box[3:])), '无有效包络')
    x,y,z,u,v,w=box
    return [(i,j,w) for j in (y,(y+v)/2,v) for i in (x,(x+u)/2,u)]


def recommended(binding):
    blank=binding.get('blank')
    return candidates((blank or binding['body'])['bounds'])


def markers(part,nx,points):
    """Preview solids are created only inside a caller-owned temporary undo mark."""
    import NXOpen.Features
    size=min(math.dist(points[0],points[2]),math.dist(points[0],points[6]))
    diameter=size*.069
    spheres={}
    for i,coords in enumerate(points):
        b=part.Features.CreateSphereBuilder(nx.Features.Sphere.Null)
        try:
            b.Type=nx.Features.SphereBuilder.Types.CenterPointAndDiameter
            b.CenterPoint=part.Points.CreatePoint(nx.Point3d(*coords))
            b.Diameter.RightHandSide='%.12g'%diameter
            item,=b.CommitFeature().GetBodies()
            style=nx.Session.GetSession().DisplayManager.NewDisplayModification()
            try:
                style.ApplyToAllFaces=True
                style.NewColor=211 if i==4 else 31
                style.NewTranslucency=20
                style.Apply([item])
            finally:style.Dispose()
            spheres[int(item.Tag)]=coords
        finally:b.Destroy()
    return spheres


def write_origin(part,nx,binding,point):
    import WorkbenchSetup as setup
    session=nx.Session.GetSession()
    require(point in recommended(binding),'零点不在本次推荐列表中')
    sb.validate_current(part,nx,binding)
    g,b=setup.group(part.CAMSetup,binding['mcs_name'])
    try:
        require(g.Tag==binding['mcs_tag'],'所选 MCS 已变化')
        ops=setup.affected(part.CAMSetup,g,nx.CAM)
        require(not ops,'该 MCS 已绑定工序，请用“原生 MCS”核对并重算已有刀路')
        mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCTOOL 推荐加工零点')
        try:
            cs=part.CoordinateSystems.CreateCoordinateSystem(nx.Point3d(*point),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
            b.McsLocationMode=nx.CAM.OrientGeomBuilder.McsLocationModes.Specify
            b.Mcs=cs
            b.Commit()
            require(session.UpdateManager.DoUpdate(mark)==0,'MCS 更新失败')
            read=sb.capture(part,nx,g.Tag)
            require(math.dist(point,read['mcs_origin'])<=1.e-6,'加工零点回读失败')
            for key in ('body','blank','clearance','fixture_offset','workpiece_tag'):
                require(read[key]==binding[key],'MCS 更新影响了绑定或安全平面，请用原生 MCS 复核')
            import WorkbenchDatum as datum
            datum.remember(part,nx,g)
            session.CAMSession.SetMcsDisplay(True)
        except Exception:
            rollback(session,mark)
            raise
    finally:b.Destroy()
    return '已设置 '+binding['mcs_name']+' · X %.6g   Y %.6g   Z %.6g mm'%tuple(point)


def choose_marker(nx,ui,spheres,base,default=None,note=None):
    import NXOpen.BlockStyler,NXOpen.UF
    uf=nx.UF.UFConstants
    engine=ui.CreateDialog(str(Path(XC)/'Application/dlxs/XCOriginPick.dlx'))
    blocks={}
    choice=[]
    errors=[]
    def init():
        try:
            controls={k:engine.TopBlock.FindBlock(k) for k in ('range','origin','labelScope','labelStatus')}
            controls['range'].Label=base+'顶面 · 九个推荐零点'
            block=controls['origin']
            block.LabelString='点选模型上的推荐球'
            block.AutomaticProgression=False
            block.SelectModeAsString='Single'
            block.MaximumScopeAsString='Within Work Part Only'
            block.SetSelectionFilter(nx.Selection.SelectionAction.ClearAndEnableSpecific,
                [nx.Selection.MaskTriple(uf.UF_solid_type,0,uf.UF_UI_SEL_FEATURE_BODY)])
            controls['labelScope'].Label='蓝色为中心，青色为四角和四条边的中点。'
            controls['labelStatus'].Label='选中后点确定写入 MCS，取消保留原零点。'
            blocks.update(controls)
        except Exception as exc:errors.append(str(exc))
    def selected():
        objs=list(blocks['origin'].GetSelectedObjects()) if blocks else []
        return spheres.get(int(objs[0].Tag)) if len(objs)==1 else None
    def refresh(_):
        point=selected()
        if blocks:blocks['labelStatus'].Label=('X %.6g    Y %.6g    Z %.6g mm'%tuple(0. if abs(v)<1e-9 else v for v in point) if point else '请在图形区点选推荐球。')
        return 0
    def accept():
        point=selected()
        if point is None:return 1
        choice[:]=[point]
        return 0
    def shown():
        if default is not None and blocks:
            blocks['origin'].SetSelectedObjects([default])
            blocks['labelScope'].Label='已推荐中心，可改选青色球。确定后预览工序。'
            blocks['range'].Label=note+' · '+base+'顶面'
            refresh(None)
    try:
        engine.AddDialogShownHandler(shown)
        engine.AddInitializeHandler(init)
        engine.AddUpdateHandler(refresh)
        engine.AddFilterHandler(lambda block,obj:int(int(obj.Tag) in spheres))
        engine.AddEnableOKButtonHandler(lambda:selected() is not None)
        engine.AddOkHandler(accept)
        response=engine.LaunchInDialogMode(nx.BlockStyler.BlockDialog.DialogMode.Edit)
    finally:engine.Dispose()
    if errors:raise ValueError(errors[0])
    if response==nx.BlockStyler.BlockDialog.DialogResponse.Ok and choice:return choice[0]


def pick_origin(part,nx,*,quick=None):
    session=nx.Session.GetSession()
    ui=nx.UI.GetUI()
    _,binding=target(part,nx)
    require(binding,'缺少加工坐标系，请先初始化加工')
    points=recommended(binding)
    base='毛坯' if binding['blank'] else '零件'
    ui.SelectionManager.ClearGlobalSelectionList()
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XCTOOL 推荐点预览')
    try:
        spheres=markers(part,nx,points)
        part.ModelingViews.WorkView.Fit()
        center=next(b for b in part.Bodies if spheres.get(int(b.Tag))==points[4]) if quick else None
        point=choose_marker(nx,ui,spheres,base,center,quick)
    finally:
        try:ui.SelectionManager.ClearGlobalSelectionList()
        finally:rollback(session,mark)
    if not point:return False,['已取消选择，原加工零点不变。']
    return True,[write_origin(part,nx,binding,point),base+'顶面推荐点已清除，原坐标轴方向和夹具偏置保持。']


def dialog(part,nx):
    import NXOpen.BlockStyler,NXOpen.UF
    body,binding=target(part,nx)
    session=nx.Session.GetSession()
    ui=nx.UI.GetUI()
    objects={int(f.Tag):f for f in body.GetFaces()}
    require(objects,'目标实体没有可优化的面')
    uf=nx.UF.UFConstants
    sel=ui.SelectionManager
    chosen=[sel.GetSelectedTaggedObject(i) for i in range(sel.GetNumSelectedObjects())]
    initial=[f for f in chosen if isinstance(f,nx.Face)]
    require(all(int(f.Tag) in objects for f in initial),'预选面不属于目标零件，请清除选择后重试')
    require(not any(isinstance(f,nx.Body) and f.Tag!=body.Tag for f in chosen),'请勿选择毛坯或无关实体')
    tolerance=nx.UF.UFSession.GetUFSession().Modeling.AskDistanceToleranceOfPart(part.Tag)
    engine=ui.CreateDialog(str(Path(XC)/'Application/dlxs/XCOptimizeFace.dlx'))
    blocks={}
    choice=[]
    errors=[]
    def refresh(_=None):
        if not blocks or errors:return 0
        all_faces=blocks['entire'].Value
        blocks['faces'].Enable=not all_faces
        blocks['clean'].Enable=all_faces
        size=len(objects) if all_faces else len(blocks['faces'].GetSelectedObjects())
        text='整件' if all_faces else '局部'
        blocks['labelScope'].Label='%s · 已选 %d / %d 个面'%(text,size,len(objects))
        return 0
    def init():
        try:
            controls={k:engine.TopBlock.FindBlock(k) for k in ('range','entire','faces','tol','clean','labelScope','labelStatus')}
            controls['range'].Label='优化范围与精度'
            controls['entire'].Label='整个目标实体'
            controls['clean'].Label='优化前清理实体（仅整件）'
            controls['tol'].Label='距离容差 (mm)'
            controls['tol'].MinimumValue=.00001
            controls['tol'].MaximumValue=.01
            block=controls['faces']
            block.LabelString='选择要优化的面'
            block.AutomaticProgression=False
            block.SelectModeAsString='Multiple'
            block.MaximumScopeAsString='Within Work Part Only'
            block.SetSelectionFilter(nx.Selection.SelectionAction.ClearAndEnableSpecific,
                [nx.Selection.MaskTriple(uf.UF_solid_type,0,uf.UF_UI_SEL_FEATURE_ANY_FACE)])
            blocks.update(controls)
        except Exception as exc:errors.append(str(exc))
    def shown():
        if errors:
            ui.NXMessageBox.Show('XCTOOL',nx.NXMessageBox.DialogType.Error,errors[0])
            return
        blocks['entire'].Value=not initial
        blocks['clean'].Value=True
        blocks['tol'].Value=max(.00001,min(.01,tolerance))
        blocks['labelStatus'].Label='确定后修改当前零件，可撤销。请核对孔口、圆角及关键尺寸。'
        if initial:blocks['faces'].SetSelectedObjects(initial)
        refresh()
    def enabled():
        return bool(blocks and not errors and (blocks['entire'].Value or list(blocks['faces'].GetSelectedObjects())))
    def pick(block,obj):
        return int(isinstance(obj,nx.Face) and int(obj.Tag) in objects)
    def accept():
        if not enabled():return 1
        entire=blocks['entire'].Value
        choice[:]=[list(objects.values()) if entire else list(blocks['faces'].GetSelectedObjects()),
                   float(blocks['tol'].Value),bool(entire and blocks['clean'].Value)]
        return 0
    try:
        engine.AddInitializeHandler(init)
        engine.AddDialogShownHandler(shown)
        engine.AddUpdateHandler(refresh)
        engine.AddFilterHandler(pick)
        engine.AddEnableOKButtonHandler(enabled)
        engine.AddOkHandler(accept)
        response=engine.LaunchInDialogMode(nx.BlockStyler.BlockDialog.DialogMode.Edit)
    finally:engine.Dispose()
    if errors:raise ValueError(errors[0])
    if response!=nx.BlockStyler.BlockDialog.DialogResponse.Ok or not choice:return False,['已取消优化面，几何保持不变。']
    if binding and list(part.CAMSetup.CAMOperationCollection):
        answer=ui.NXMessageBox.Show('XCTOOL 优化面',nx.NXMessageBox.DialogType.Question,
            '当前已有加工工序。优化可能改变面标记及关联刀路，需要重新检查和生成。继续优化当前零件吗？')
        if answer!=1:return False,['已保留原工程。']
    sel.ClearGlobalSelectionList()
    return optimize(part,nx,body,*choice,binding)
