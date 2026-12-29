"""First-run preparation for a single NX work body. No save, post or part switch."""
import copy,math
import WorkbenchFaces as faces
import WorkbenchDatum as datum
import WorkbenchXctool as xc
import xc_setup_binding as sb
from MosmNative import require

DEFAULTS=(('tool_library','installed::XCWB_V9_Complex'),
          ('frame','supplement::XC增补-V9复杂吸盘框'),
          ('hole','supplement::XC增补-V9复杂吸盘孔'),
          ('shape','installed::外形加工-示范配置-吸盘'))


def proposal(c,state,ctx=None):
    """Stage only missing choices. Validate existing choices and preserve provenance."""
    trial=copy.deepcopy(state)
    chosen=trial.get('xc_selection',{})
    for role in chosen:xc.selected_item(c,trial,role)
    standard=chosen.get('tool_library',{}).get('name','XCWB_V9_Complex')=='XCWB_V9_Complex'
    import WorkbenchStrategy as strategy
    ctx=ctx or {}
    use_preset=not chosen or (set(chosen)=={'tool_library'} and
        chosen['tool_library']['name']=='FBSJ自动钻孔刀库' and ctx.get('material'))
    preset=strategy.defaults(ctx,DEFAULTS) if use_preset else DEFAULTS
    for role,key in preset:
        if role not in chosen and (standard or preset!=DEFAULTS):
            xc.confirm(c,trial,role,key)
    for role,value in trial.get('xc_selection',{}).items():
        why=strategy.conflict(value,ctx) if role!='tool_library' else ''
        if why:raise ValueError(value['name']+' · '+why+'，请重新选择工艺表')
    xc.contract(c,trial,True)
    return trial


def start(part,nx,live):
    import NXOpen.CAM,NXOpen.Layer,NXOpen.UF
    s=nx.Session.GetSession()
    require(part and part.Tag==s.Parts.Work.Tag==s.Parts.Display.Tag,'请在 NX 中打开要加工的零件并设为工作部件')
    require(part.PartUnits==nx.BasePart.Units.Millimeters,'快速编程仅支持毫米制零件')
    if not s.IsCamSessionInitialized():s.CreateCamSession()
    setup=live.get_setup(s,part)
    fresh=not setup or not setup.Tag
    if fresh:
        sb.selected_target(part,nx,None)
        setup=part.CreateCamSetup('mill_planar')
    return setup,fresh


def bind(part,nx,body,prior):
    import complex_cam as cc
    setup=part.CAMSetup
    groups=setup.CAMGroupCollection
    mcs,=[g for g in groups if g.Tag==prior['mcs_tag']]
    if not prior['blank']:
        if prior['workpiece_tag']:
            wp,=[g for g in groups if g.Tag==prior['workpiece_tag']]
        else:
            empty=[g for g in groups if type(g).__name__=='FeatureGeometry' and g.GetParent().Tag==mcs.Tag]
            require(len(empty)<=1,'该坐标系有多个工件组，请先指定目标工件')
            if not empty:
                wp=groups.CreateGeometry(mcs,'mill_planar','WORKPIECE',nx.CAM.NCGroupCollection.UseDefaultName.TrueValue,'')
                setup.SetTemplateStatus([wp],False,False)
            else:wp=empty[0]
        with cc._core._builder(groups.CreateMillGeomBuilder(wp)) as b:
            blank=b.BlankGeometry
            require(blank.BlankDefinitionType==nx.CAM.GeometryGroup.BlankDefinitionTypes.FromGeometry
                    and not sb.tags(blank),'已有毛坯定义，请在 NX 工件组内确认绑定')
            if not prior['workpiece_tag']:cc._core._geometry_binding(b,'PartGeometry',[body])
            blank.BlankDefinitionType=nx.CAM.GeometryGroup.BlankDefinitionTypes.AutoBlock
            for axis in sb.AXES:setattr(blank,'AutoBlockOffset'+axis,0. if axis=='NegativeZ' else 1.)
            cc._core._commit(b)
    read=sb.capture(part,nx,mcs.Tag)
    require(read['blank'] and read['body']['tag']==body.Tag,'工件或毛坯未成功绑定')
    if not prior['blank']:
        require(all(abs(v-(0 if k=='NegativeZ' else 1.))<1.e-6 for k,v in sb.offsets(read).items()),'NX 自动块余量回读不符')
    if not prior['clearance']:
        z=read['blank']['bounds'][5]+10.
        plane=part.Planes.CreatePlane(nx.Point3d(0.,0.,z),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.AfterModeling)
        with cc._core._builder(groups.CreateMillOrientGeomBuilder(mcs)) as b:
            cb=b.TransferClearanceBuilder
            cb.ClearanceType=nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane
            cb.PlaneXform=plane
            cc._core._commit(b)
    bound=sb.capture(part,nx,mcs.Tag)
    require(bound['clearance'] and bound['blank']==read['blank'],'安全平面或毛坯回读失败')
    sb.apply_config({},bound)
    return bound


def prepare(part,nx,fresh,*,interactive,review=None,placement=None):
    import NXOpen.UF
    require(not list(part.CAMSetup.CAMOperationCollection),'请使用已有工程的重算功能')
    body,prior,proof=faces.prepare_geometry(part,nx)
    note=faces.summary(proof)
    if interactive or placement:
        import WorkbenchPlacement as pose
        option=pose.proposal(part,nx,body,prior)
        if option and (option[0] in ((0,1,0),(0,-1,0),(1,0,0),(-1,0,0),(0,0,-1)) or
                       (option[0]==pose.Z and option[2])):
            if interactive:
                axis=pose.choose(nx,option)
                if axis is None:return None
            else:
                choices={'recommended':option[0]}
                if option[2] or option[0]==(0,0,-1):choices['opposite']=tuple(-x for x in option[0])
                if len(option)>3:
                    choices.update({pose.name(u):u for u in option[3]})
                require(nx.Session.GetSession().IsBatch and placement in choices,'摆正选择不正确')
                axis=choices[placement]
            if axis!=pose.Z:
                body,prior=pose.place(part,nx,body,prior,axis)
                proof.update(changed=True,face_tags=sorted(int(t.Tag) for t in body.GetFaces()))
                note+=' · 原 '+pose.name(axis)+' 已朝上'
    if review is not None:review.update(proof)
    uf=nx.UF.UFSession.GetUFSession()
    existing={b.Tag for b in part.Bodies}
    bound=bind(part,nx,body,prior)
    # NX materializes AutoBlock as a second visible solid on imported STEP.
    # Only hide its newly created display proxy, never a pre-existing model.
    for proxy in part.Bodies:
        if proxy.Tag in existing or proxy.IsBlanked:continue
        require(not prior['blank'] and proxy.IsSolidBody and
                math.dist(sb.body_record(proxy,uf,True)['bounds'],bound['blank']['bounds'])<1.e-5,
                '新增实体与自动块不一致，未继续编程')
        proxy.Blank()
    sb.selected_target(part,nx,bound)
    if fresh or (not prior['workpiece_tag'] and not datum.attribute(part,nx) and math.dist(prior['mcs_origin'],[0,0,0])<1.e-8):
        if interactive:
            ok,details=faces.pick_origin(part,nx,quick=note)
            if not ok:return None
        else:faces.write_origin(part,nx,bound,faces.recommended(bound)[4])
    final=sb.capture(part,nx,prior['mcs_tag'])
    cfg=sb.apply_config({},final)
    require(final['blank']==bound['blank'] and final['clearance']==bound['clearance'],'设置零点后毛坯或安全平面变化')
    return note,final

def launch(part,nx,live,c,state):
    """Use the normal plan and current-part generator. Commit choices only on acceptance."""
    import WorkbenchAutoCam as auto,WorkbenchActions as actions
    s=nx.Session.GetSession()
    require(part and part.Tag==s.Parts.Display.Tag,'请先在 NX 打开毫米制 STEP 或 PRT 零件')
    if not s.IsCamSessionInitialized():s.CreateCamSession()
    setup=live.get_setup(s,part)
    if setup and list(setup.CAMOperationCollection):
        require(datum.output(setup,nx),'工程已有其他工序，未改动。请接入已有工程，或在无工序的副本中自动编程。')
        return None
    require(not s.IsBatch,'快速编程需要在 NX 界面核对零点与工序')
    import WorkbenchStrategy as strategy
    import WorkbenchMachine as machine
    staged=dict(state)
    if not machine.select(nx,staged):return ['已取消选择机床，未优化面或创建加工工序。']
    trial=proposal(c,staged,strategy.context(part,staged))
    trial.pop('xc_last_execution',None)
    trial.pop('saved_part_sha256',None)
    # Keep the specialized blank intact. Net stock can also be recognized for
    # complete drilling chains in this table, restricted to the private worker.
    if strategy.rear(trial) and any(b.Name=='XC_PREBORE_BLANK' and b.IsBlanked for b in part.Bodies):
        lines=auto.run(c,trial,live,nx)
        state.clear();state.update(trial)
        return lines
    # Application switches can clear undo history. Initialize first and protect
    # all subsequent edits with a mark in the manufacturing application.
    setup,fresh=start(part,nx,live)
    live.enter_cam(s,part)
    require(setup.Tag==part.CAMSetup.Tag,'切换加工时设置变化，请重新打开自动编程')
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCTOOL 自动准备及编程')
    confirmed=False
    try:
        review={}
        ready=prepare(part,nx,fresh,interactive=True,review=review)
        if not ready:return ['已取消，已撤销本次优化、自动毛坯和基准设置。']
        note,binding=ready
        lines=auto.run(c,trial,live,nx,quick=note,review=review)
        result=trial.get('xc_last_execution',{})
        if not result.get('attempted'):
            return lines+['本次未生成，已撤销自动准备。可在工作台手动调整后重新编程。']
        confirmed=True
        trial['events'].append(dict(action_id='create',requested_provider='XCTOOL',actual_provider='XCTOOL',
            implementation_ref='xc_part_autocam_ui.Context',result=result,time=__import__('time').time()))
        state.clear();state.update(trial)
        # A queued worker or a failed legacy attempt is not a new current batch.
        import WorkbenchPersistence as persistence
        if not persistence.published_here(result):return lines
        try:
            attached=actions.batch_dispatch('existing','','XCTOOL',state,live,c,nx,s,part)
            lines.append(attached[0].split('\t',1)[-1])
        except Exception as exc:lines.append('工序已生成，自动接入未完成 · '+str(exc))
        return lines
    finally:
        if not confirmed:
            faces.rollback(s,mark)
