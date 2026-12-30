"""v4 action routing. Shared task, preferred providers and explicit action overrides."""
import json, os, time, hashlib, shutil, zipfile
from pathlib import Path
import MosmNative as m
import WorkbenchToolLibrary as tool_library
import WorkbenchXctool as xc

PROVIDERS=('MOSHENG','XCTOOL')
# IDs transcribed from installed plugin menu files, never inferred at runtime.
PROVIDER_NAMES={'MOSHENG':'模圣','XCTOOL':'XCTOOL','XINGKONG':'星空'}
# User-selected stock override applies independently of the other action source.
FIXED_BINDINGS={'stock':('XINGKONG','quick_cam_high_box')}

def native_binding(action,provider):
    if action in FIXED_BINDINGS:return FIXED_BINDINGS[action]
    return provider,BINDINGS.get(action,(None,None))[PROVIDERS.index(provider)]

BINDINGS={
 'origin_pick':('MS_ORIENTATION_BODY_BTN',None),
 'tools':('MS_CAM_CUTTER_LIBRARY_BTN','XCTOOL_TOOL_LIST_BTN'),
 'recognize':('MS_CAM_FEATURE_GEOMS_BTN',None),
 'methods':('MS_CAM_OPER_TEMPLATE_BTN','XCTOOL_CAM_OPER_TEMPLATE_BTN'),
 'create':('MS_PART_AUTO_CAM_BTN','XCTOOL_PART_AUTO_CAM_BTN'),
 'edit':('MS_CAM_EDIT_PARAMETERS_BTN',None),
 'numbers':('MS_CAM_TOOL_NUMBER_BTN',None),
 'replay':('MS_CAM_REPLAY_PATH_BTN',None),
 'native_post':('MS_CAM_POST_SHEET_BTN',None),
}
LABELS={'clearance_pick':'设置安全平面','origin_pick':'图形选择加工基准','stock':'NX 工件毛坯','tools':'刀具库','recognize':'加工区域','methods':'加工方法',
        'create':'自动编程','edit':'工序参数','numbers':'刀号管理','replay':'刀轨回放','native_post':'后处理'}

def validate_pre_drill(part,session,nx,live):
    # Run before creating any NC file or discarding previous IPW evidence.
    _,entries=live.program(session,part,nx.CAM)
    if not entries:return
    import WorkbenchGeometry
    import NXOpen.UF
    WorkbenchGeometry.check_guards(part,[e[-1] for e in entries],nx,nx.UF.UFSession.GetUFSession())

def snapshot(part,nx,live):
    if part is None:return {'part':None}
    d=dict(part=str(part.FullPath),tag=int(part.Tag),bodies=[],operations=[],groups=[])
    cs=part.WCS.CoordinateSystem
    o=cs.Origin;a=cs.Orientation.Element
    d['wcs']=[o.X,o.Y,o.Z,a.Xx,a.Xy,a.Xz,a.Yx,a.Yy,a.Yz,a.Zx,a.Zy,a.Zz]
    import NXOpen.UF, NXOpen.CAM
    uf=nx.UF.UFSession.GetUFSession()
    for b in part.Bodies:
        if b.IsSolidBody:d['bodies'].append([int(b.Tag),len(b.GetFaces()),[list(uf.Modeling.AskFaceData(f.Tag)[3]) for f in b.GetFaces()]])
    setup=live.get_setup(nx.Session.GetSession(),part)
    if setup:
        idx={} # Snapshot describes NX state independently of installed supplier resources.
        ops=[e[-1] for e in live.program(nx.Session.GetSession(),part,nx.CAM)[1]]
        d['operations']=m.inspect(ops,nx.CAM,uf,idx)
        import WorkbenchGeometry
        d['auxiliary_geometry']=WorkbenchGeometry.collect(part,ops,nx,uf)
        for g in setup.CAMGroupCollection:
            item=dict(tag=int(g.Tag),name=str(g.Name),kind=type(g).__name__)
            try:
                if type(g).__name__!='OrientGeometry':raise TypeError('not MCS')
                builder=setup.CAMGroupCollection.CreateMillOrientGeomBuilder(g)
                try:
                    cs=builder.Mcs
                    if cs:
                        e=cs.Orientation.Element;o=cs.Origin
                        item['fixture_offset']=builder.FixtureOffsetBuilder.Value
                        item['mcs']=[o.X,o.Y,o.Z,e.Xx,e.Xy,e.Xz,e.Yx,e.Yy,e.Yz,e.Zx,e.Zy,e.Zz]
                    plane=builder.TransferClearanceBuilder.PlaneXform
                    item['clearance_type']=str(builder.TransferClearanceBuilder.ClearanceType)
                    if plane:
                        o=plane.Origin;n=plane.Normal
                        item['clearance_plane']=[o.X,o.Y,o.Z,n.X,n.Y,n.Z]
                finally:builder.Destroy()
            except Exception:pass
            d['groups'].append(item)
    return d

def task_path(live,part):
    # Session tags are not durable identities. A new session receives a new record.
    key=str(Path(part.FullPath).resolve()).casefold() if part and part.FullPath else repr((os.getpid(),int(part.Tag) if part else 0))
    folder=live.DATA/'Tasks';folder.mkdir(parents=True,exist_ok=True)
    return folder/(m.sha(key.encode())+'.json')

def load_task(path):
    if path.exists():return json.loads(path.read_text(encoding='utf8'))
    return dict(schema='xcwb.task/1.0',preferred_provider='XCTOOL',events=[],pending=None,production_release=False)


def save_part(part,nx,state,path,session=None):
    """A readable old PRT does not prove that NX saved the current revision."""
    import WorkbenchPersistence as persistence
    m.require(part is not None and part.FullPath,'请先在 NX 另存为，确定工程位置')
    target=part.FullPath
    if 'saved_part_sha256' in state:
        del state['saved_part_sha256']
        m.write_json(path,state)
    state['saved_part_sha256']=persistence.save(part,nx,target,'当前工程',session=session)
    try:m.write_json(path,state)
    except Exception as exc:
        state.pop('saved_part_sha256',None)
        raise ValueError('NX 文件已保存，任务记录写入失败，请核对文件及任务目录 · '+str(exc)) from exc


def trial_history(state):
    """The task is keyed by part. A later preview cannot clear a published trial."""
    import WorkbenchPersistence as persistence
    return persistence.published(state) is not None


def legacy_review(state,part):
    """An uncertain addition must not be released by renaming or by reloading NX."""
    pending=[e for e in state.get('events',[]) if e.get('implementation_ref')=='WorkbenchProcess.finish_legacy'
             and e.get('lifecycle_state')=='UNVERIFIED']
    if not pending or part is None:return ''
    try:
        import WorkbenchProcess as process
        ops,groups=process.snapshot_ids(part)
        current=dict(session_identity=[os.getpid(),int(part.Tag)],
                     operations=sorted([tag,key] for tag,key in ops.items()),groups=sorted(groups))
    except Exception:return '未能核对上次命名异常的工程范围，禁止输出 NC。'
    error=''
    for event in pending:
        if not ops or current==event.get('before'):
            event['lifecycle_state']='REVERTED'
        else:error=event['result']['xc_display_error']
    return error


def number_plan(records,all_tools,minimum=1,maximum=999):
    m.require(isinstance(minimum,int) and isinstance(maximum,int) and 1<=minimum<=maximum<=999,
              '后处理刀号范围无效')
    # Reserve every positive T/H/D, including tools outside the selected batch.
    reserved={n for x in all_tools for n in x['registers'].values() if isinstance(n,int) and n>0}
    used={};out=[]
    for x in all_tools:
        t=x['registers']['T']
        if t and t>0:used.setdefault(t,[]).append(x['tag'])
    wanted={r['tool_tag'] for r in records}
    for x in all_tools:
        if x['tag'] not in wanted:continue
        old=x['registers'];t=old['T']
        duplicate=t and len(used.get(t,[]))>1
        # Keep a non-batch owner, otherwise keep the first stable tool.
        keeper=(next((tag for tag in used.get(t,[]) if tag not in wanted),None)
                or (used[t][0] if t in used else None))
        h_owners=[z['tag'] for z in all_tools if z['registers']['H']==t and z['tag']!=x['tag']]
        d_owners=[z['tag'] for z in all_tools if z['registers']['D']==t and z['tag']!=x['tag']]
        change_t=not t or not minimum<=t<=maximum or (duplicate and x['tag']!=keeper) or bool(h_owners) or bool(old['D']==t and old['D'] and d_owners)
        new_t=next((i for i in range(minimum,maximum+1) if i not in reserved),None) if change_t else t
        m.require(new_t is not None,f'没有可分配的 {minimum}–{maximum} 刀号；请检查未使用刀具或选择匹配的后处理')
        reserved.add(new_t)
        new=dict(T=new_t,H=new_t,D=(new_t if old['D']==t and old['D'] else old['D']))
        m.require(not new['D'] or not any(z['tag']!=x['tag'] and z['registers']['D']==new['D'] for z in all_tools),
                  '独立 D 补偿重号，请先在刀号管理中明确分配 '+x['name'])
        if new!=old or any(r.get('operation_registers',old)!=new or not r.get('number_enabled',True) for r in records if r['tool_tag']==x['tag']):out.append(dict(tag=x['tag'],name=x['name'],before=old,after=new,before_enabled=x.get('number_enabled',True)))
    return out

def bound_tool_number_limit(state,provider):
    binding=state.get('post_binding') or {}
    if binding.get('provider')!=provider:return None
    output=binding.get('output') or {}
    limit=output.get('tool_number_limit')
    if limit is None and output.get('warning_files'):
        m.require(all(Path(x).is_file() for x in output['warning_files']),'后处理警告记录缺失，请重新输出核查')
        limit=m.observed_tool_number_limit(output['warning_files'])
        if limit:output['tool_number_limit']=limit
    if limit is None:return None
    m.require(output.get('sources') and limit.get('evidence'),'后处理刀号范围缺少来源')
    m.verify_post_sources(output['sources'])
    for item in limit['evidence']:
        path=Path(item['path'])
        m.require(path.is_file() and m.sha(path.read_bytes())==item['sha256'],
                  '后处理刀号诊断记录已变化，请重新输出核查')
    observed=m.observed_tool_number_limit([x['path'] for x in limit['evidence']])
    m.require(observed==limit,'后处理刀号范围与原始诊断不一致，请重新输出核查')
    return limit


def tool_snapshot(setup,nx):
    import NXOpen.UF
    uf=nx.UF.UFSession.GetUFSession()
    return sorted([dict(tag=int(t.Tag),name=t.Name,registers={k:int(uf.Param.AskIntValue(t.Tag,v)) for k,v in [('T',1038),('H',1040),('D',1041)]})
        for t in setup.CAMGroupCollection if isinstance(t,nx.CAM.Tool)],key=lambda x:x['tag'])

def tool_numbers(action,state,nx,session,part,live,c,selected,provider='MOSHENG'):
    import NXOpen.UF
    setup,entries=live.program(session,part,nx.CAM)
    ops=[e[-1] for e in entries]
    profile,idx=xc.inventory(c,state) if provider=='XCTOOL' else m.inventory(c,live.MS)
    uf=nx.UF.UFSession.GetUFSession()
    before=m.inspect(ops,nx.CAM,uf,idx)
    m.require(before,'没有可分配刀号的工序')
    m.require(all(r['library_matches']==1 and r['diameter'] is not None and abs(r['diameter']-r['v9_diameter'])<1e-6 for r in before),'先处理与当前来源刀库不匹配的刀具，不能仅通过改刀号消除缺刀')
    tools=tool_snapshot(setup,nx)
    limit=bound_tool_number_limit(state,provider)
    bounds=dict(minimum=limit['minimum'],maximum=limit['maximum']) if limit else {}
    if action=='plan_numbers':
        plan=number_plan(before,tools,**bounds)
        state['number_plan']=dict(operations=before,tools=tools,changes=plan,post_tool_number_limit=limit)
        return ([f"现成后处理 {state['post_binding']['output']['post']} 刀号范围 {limit['minimum']}–{limit['maximum']}（诊断回读，实机刀位未核验）"] if limit else [])+['预览：保留可用刀号，为重号分配空闲号；H 跟随 T，非零且原跟随 T 的 D 同步']+[
            x['name']+' · '+str(x['before'])+' → '+str(x['after']) for x in plan]+(['没有需要调整的刀号'] if not plan else [])
    plan=state.get('number_plan')
    m.require(plan and plan['operations']==before and plan['tools']==tools and plan.get('post_tool_number_limit')==limit,'工序或刀具已变化，请重新预览分配')
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCtool reviewed tool numbering')
    try:
        objects={int(t.Tag):t for t in setup.CAMGroupCollection if isinstance(t,nx.CAM.Tool)}
        for x in plan['changes']:
            for k,v in [('T',1038),('H',1040),('D',1041)]:
                uf.Param.SetIntValue(objects[x['tag']].Tag,v,x['after'][k])
                m.require(int(uf.Param.AskIntValue(objects[x['tag']].Tag,v))==x['after'][k],'刀号写入回读不一致')
        affected=[o for o in ops if int(o.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag) in {x['tag'] for x in plan['changes']}]
        for op in affected:
            tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
            uf.Param.SetIntValue(op.Tag,1159,1)
            for k,v in [('T',1038),('H',1040),('D',1041)]:
                uf.Param.SetIntValue(op.Tag,v,int(uf.Param.AskIntValue(tool.Tag,v)))
                m.require(uf.Param.AskIntValue(op.Tag,v)==uf.Param.AskIntValue(tool.Tag,v),'工序刀号/补偿回读不一致')
        from WorkbenchCurrent import require_parametric
        require_parametric(affected,nx)
        if affected:setup.GenerateToolPath(affected)
        after=m.inspect(ops,nx.CAM,uf,idx)
        m.require(not m.conflicts(after),'仍有刀号冲突')
        if limit:m.require(all(limit['minimum']<=r['registers']['T']<=limit['maximum'] for r in after),'仍有超出后处理范围的刀号')
        m.require(all(r['valid'] for r in after),'重算未完成')
    except Exception:
        session.UndoToMark(mark,None)
        state.pop('number_plan',None)
        raise
    state['events'].append(dict(action_id='process.assign_tool_numbers',actual_provider='INTERNAL',before=before,after=after,changes=plan['changes'],time=time.time()))
    state.pop('number_plan',None)
    # Refresh an existing batch, without silently adopting unrelated operations.
    try:batch_dispatch('batch','',provider,state,live,c,nx,session,part)
    except Exception:pass
    return ['已回读刀号与补偿，冲突 0；受影响工序已重算','本工程分配；实机刀位未核验']+m.report(after,'XCTOOL' if provider=='XCTOOL' else 'V9')

def clear_geometry_selection(ui,part):
    # DisplayableObject.Highlight is NOT a SelectionManager selection. In QuickCAM
    # high_box it prevents the body click from entering the native selection list.
    # Also discard CAM MCS/operation selection left by prior commands.
    ui.SelectionManager.ClearGlobalSelectionList()
    for body in part.Bodies:
        body.Unhighlight()
        for face in body.GetFaces():face.Unhighlight()


def select_target_part(ui,part,binding=None):
    import NXOpen as nx,NXOpen.Layer
    import xc_setup_binding as sb
    bodies=[sb.selected_target(part,nx,binding)]
    clear_geometry_selection(ui,part)
    ui.SelectionManager.RequestSelections(bodies)
    selected={int(ui.SelectionManager.GetSelectedTaggedObject(i).Tag)
              for i in range(ui.SelectionManager.GetNumSelectedObjects())}
    m.require(selected=={int(bodies[0].Tag)},'NX 未选中目标实体，请在图形区选择零件')
    return bodies[0]


def invoke_native(action,provider,state,nx,part,live):
    actual,binding=native_binding(action,provider)
    source=PROVIDER_NAMES[actual]
    m.require(binding,source+'的此功能尚未接通；没有自动改用其他来源')
    ui=nx.UI.GetUI()
    button=ui.MenuBarManager.GetButtonFromName(binding)
    m.require(button is not None and str(button.ButtonAvailability)=='0',source+'命令当前不可用，请确认插件已加载并进入对应 NX 应用')
    m.require(str(button.ButtonSensitivity)=='0','请先结束当前窗口并选择所需 NX 对象')
    if action=='stock':
        m.require(part is not None,'请先打开 NX 零件')
        m.require(any(b.IsSolidBody and not b.IsBlanked for b in part.Bodies),'没有可见实体；请先显示目标零件')
        clear_geometry_selection(ui,part)
    before=snapshot(part,nx,live)
    event=dict(action_id=action,requested_provider=provider,actual_provider=actual,implementation_ref=binding,
               lifecycle_state='WAITING_FOR_USER',before=before,time=time.time())
    state['pending']=event
    m.write_json(task_path(live,part),state)
    try:
        if action=='create' and actual=='MOSHENG':
            with tool_library.native_scope(live,state):
                launched=ui.DialogTester.InvokeMenuButtonAction(button)
        else:
            launched=ui.DialogTester.InvokeMenuButtonAction(button)
        m.require(launched,'NX 未接受菜单调用')
    except Exception as exc:
        event['lifecycle_state']='FAILED';event['error']=str(exc)
        state['events'].append(event);state['pending']=None
        raise ValueError('原生入口调用失败：'+str(exc)+'。可使用顶部 XC工作台 的原版按钮。')
    return finish_native_call(state,nx,part,live)


def select_clearance_mcs(setup,selected_tags,cam):
    groups=list(setup.CAMGroupCollection)
    frames={int(g.Tag):g for g in groups if type(g).__name__=='OrientGeometry'}
    m.require(frames,'当前没有加工 MCS；请先进入加工并创建加工坐标系')
    objects={int(g.Tag):g for g in groups}
    operations=list(setup.CAMOperationCollection)
    objects.update({int(o.Tag):o for o in operations})
    op_tags={int(o.Tag) for o in operations}
    def nearest(obj):
        seen=set()
        while obj and int(obj.Tag) not in seen:
            tag=int(obj.Tag);seen.add(tag)
            if tag in frames:return frames[tag]
            if not hasattr(obj,'GetParent'):break # Geometry root can parent to CAMSetup.
            obj=obj.GetParent(cam.CAMSetup.View.Geometry) if tag in op_tags else obj.GetParent()
        return None
    chosen={}
    for tag in selected_tags:
        obj=objects.get(int(tag))
        if obj:
            frame=nearest(obj)
            if frame:chosen[int(frame.Tag)]=frame
    m.require(len(chosen)<=1,'所选对象属于不同 MCS，请在工序导航器几何视图只选一个 MCS 后重试')
    if chosen:return next(iter(chosen.values()))
    roots=[g for g in frames.values() if nearest(g.GetParent()) is None]
    m.require(len(roots)==1,'有多套加工基准，请在工序导航器几何视图选择要编辑的 MCS 后重试')
    return roots[0]

def invoke_clearance(provider,state,nx,session,part,live,action='clearance_pick'):
    m.require(part is not None,'请先打开零件并进入加工环境')
    setup=live.get_setup(session,part)
    m.require(setup is not None,'请先进入加工环境并初始化 CAM / MCS')
    import NXOpen.UF
    uf=nx.UF.UFSession.GetUFSession()
    _,tags=uf.UiOnt.AskSelectedNodes()
    if action=='stock':
        groups=[g for g in setup.CAMGroupCollection if type(g).__name__ in ('MillGeometry','FeatureGeometry') or
                (type(g).__name__=='NCGroup' and g.Name.upper().startswith('WORKPIECE'))]
        chosen=[g for g in groups if g.Tag in (tags or [])]
        if provider=='XCTOOL' and not chosen:
            import WorkbenchDatum as datum
            anchor=datum.resolve(part,nx,setup)
            groups=[g for g in groups if datum.under(g,anchor)]
        candidates=chosen or groups
        m.require(len(candidates)==1,'请在几何视图选择一个 WORKPIECE 工件组，再设置毛坯。')
        target=candidates[0]
    elif provider=='XCTOOL':
        import WorkbenchDatum as datum
        explicit=[g for g in datum.frames(setup) if g.Tag in (tags or [])]
        m.require(len(explicit)<=1,'请只选择一套 MCS')
        target=explicit[0] if explicit and action=='origin_pick' else datum.resolve(part,nx,setup)
    else:target=select_clearance_mcs(setup,tags or [],nx.CAM)
    ui=nx.UI.GetUI()
    uf.UiOnt.SwitchView(uf.UiOnt.TreeMode.GEOMETRY_MODE)
    ui.SelectionManager.ClearGlobalSelectionList()
    ui.SelectionManager.RequestSelections([target])
    _,selected=uf.UiOnt.AskSelectedNodes()
    m.require(set(selected or [])=={target.Tag},'无法选中目标，请在工序导航器几何视图选中 '+str(target.Name)+' 后重试')
    button=ui.MenuBarManager.GetButtonFromName('UG_CAM_ONT_EDIT')
    m.require(button is not None and str(button.ButtonAvailability)=='0' and str(button.ButtonSensitivity)=='0','NX 几何编辑当前不可用，请先结束其他原生窗口')
    event=dict(action_id=action,requested_provider=provider,actual_provider='NX',
               implementation_ref='UG_CAM_ONT_EDIT',
               target_mcs=dict(tag=int(target.Tag),name=str(target.Name)),
               lifecycle_state='WAITING_FOR_USER',before=snapshot(part,nx,live),time=time.time())
    state['pending']=event
    m.write_json(task_path(live,part),state)
    try:
        m.require(ui.DialogTester.InvokeMenuButtonAction(button),'NX 未接受几何编辑命令')
    except Exception as exc:
        event['lifecycle_state']='FAILED';event['error']=str(exc)
        state['events'].append(event);state['pending']=None
        raise ValueError('NX 几何编辑窗口调用失败：'+str(exc))
    return finish_native_call(state,nx,part,live)

def clearance_feedback(event,after):
    tag=event['target_mcs']['tag']
    def target(s):
        return next((g for g in s.get('groups',[]) if g.get('tag')==tag),None)
    before,current=target(event['before']),target(after)
    if not current:return ['目标 MCS 已不存在，请核对当前加工几何']
    lines=['安全平面目标 MCS：'+current['name']]
    keys=('mcs','fixture_offset','clearance_type','clearance_plane')
    changed=any((before or {}).get(k)!=current.get(k) for k in keys)
    lines.append('MCS / 安全平面已变化；请重新生成并核验受影响刀路与 NC' if changed else
                 '该 MCS / 安全平面未变化；已保留原设置，可继续操作')
    lines.append('安全设置类型：'+str(current.get('clearance_type','未读取')))
    plane=current.get('clearance_plane')
    if plane:
        fmt=lambda v:' / '.join('%g'%x for x in v)
        lines.append('安全平面绝对原点(mm)：'+fmt(plane[:3]))
        lines.append('安全平面法向：'+fmt(plane[3:]))
        cs=current.get('mcs')
        if cs:
            height=sum((plane[i]-cs[i])*cs[9+i] for i in range(3))
            lines.append('平面原点相对 MCS Z 高度(mm)：%g'%height)
    lines.append('原生设置已回读；此操作不执行碰撞检查')
    return lines

def project_root():
    here=Path(__file__).resolve()
    from WorkbenchPaths import ROOT
    return ROOT

def pending_message(state):
    event=state.get('pending') or {}
    label=LABELS.get(event.get('action_id'),event.get('action_id','原生操作'))
    return '“'+label+'”原生窗口仍在操作中；确定或取消后可直接继续。'

def resolve_pending(event,now,cancel=False,dialog_closed=False):
    changed=now!=event['before']
    # Opening/viewing these dialogs can legitimately leave the part unchanged.
    browse=event['action_id'] in ('tools','methods','recognize','replay','origin_pick','stock','clearance_pick')
    release=changed or cancel or browse or dialog_closed
    status='NEEDS_REVIEW' if changed else 'CLOSED_UNVERIFIED' if cancel or browse or dialog_closed else 'UNVERIFIED'
    updated=dict(event,after=now,lifecycle_state=status)
    label=LABELS.get(event['action_id'],event['action_id'])
    if changed:message=label+'：检测到变化，请核对结果'
    elif release and event['action_id']=='stock':
        message='毛坯未生成或未修改，请核对 WORKPIECE 的毛坯设置'
    elif release:message=label+'：未检测到工程变化，已保留原状态，可继续下一项'
    else:message=label+'：请在原生窗口确定或取消，关闭后继续操作'
    return updated,release,message


def native_ui_idle(nx):
    # NX's own modal/DA2 dialogs also set this lock (UF_UI_ask_lock_status).
    # File/Open is a second read-only readiness guard for deferred native menus.
    try:
        ui=nx.UI.GetUI()
        if ui.AskLockStatus()!=nx.UI.Status.Unlock:return False
        button=ui.MenuBarManager.GetButtonFromName('UG_FILE_OPEN')
        return button is not None and str(button.ButtonAvailability)=='0' and str(button.ButtonSensitivity)=='0'
    except Exception:return False

def reconcile_native(state,nx,part,live,reason):
    event=state.get('pending')
    if not event:return []
    label=LABELS.get(event['action_id'],event['action_id'])
    if not native_ui_idle(nx):
        return [label+'窗口仍在操作中；请在原生窗口确定或取消，关闭后可直接继续']
    try:
        now=snapshot(part,nx,live)
    except Exception as exc:
        event=dict(event,lifecycle_state='CLOSED_UNVERIFIED',completion_reason=reason,readback_error=str(exc))
        state['events'].append(event);state['pending']=None
        state.pop('post_binding',None)
        m.write_json(task_path(live,part),state)
        return [label+'窗口已结束，可继续；结果回读失败，尚未核验：'+str(exc)]
    event,_,message=resolve_pending(event,now,dialog_closed=True)
    event['completion_reason']=reason
    changed=now!=event['before']
    state['events'].append(event);state['pending']=None
    if changed:state.pop('post_binding',None)
    # Commit closure before optional feedback; a failed report cannot re-block the UI.
    m.write_json(task_path(live,part),state)
    lines=[message]
    try:
        if event['action_id']=='stock':lines.append('请在 WORKPIECE 的毛坯几何中复核选择。设置变更后请重新生成并检查刀路。')
        if event['action_id']=='clearance_pick':lines.extend(clearance_feedback(event,now))
        if event['action_id']=='origin_pick':lines.extend(origin_feedback(event['before'],now))
        if event['action_id']=='create' and changed:
            lines.extend(x.split('\t',1)[-1] for x in live.dispatch('batch','',''))
    except Exception as exc:lines.append('结果补充核验未完成：'+str(exc))
    return lines

def finish_native_call(state,nx,part,live):
    return reconcile_native(state,nx,part,live,'native_return')

def before_command(action,live):
    # Called once by the public entry point, including legacy/non-v4 commands.
    # Internal batch/readback calls do not re-enter this hook.
    import NXOpen as nx
    part=nx.Session.GetSession().Parts.Work
    path=task_path(live,part);state=load_task(path)
    identity=[os.getpid(),int(part.Tag) if part else 0]
    if state.get('session_identity') not in (None,identity):
        if state.get('pending'):
            event=dict(state['pending'],lifecycle_state='UNVERIFIED_AFTER_REOPEN')
            state['events'].append(event);state['pending']=None
        for key in ('number_plan','draft','post_binding'):state.pop(key,None)
        state['session_identity']=identity;m.write_json(path,state)
    if not state.get('pending') or action in ('v4.help','v4.library_status'):return []
    # Refresh (including the legacy refresh alias) handles its own response, so users see it just once.
    if action in ('v4.refresh','v4.cancel'):return []
    lines=reconcile_native(state,nx,part,live,'next_command')
    m.require(not state.get('pending'),lines[0] if lines else pending_message(state))
    return [live.row('上一项 · '+line) for line in lines]

def stock_feedback(before,after):
    old={b[0]:b for b in before.get('bodies',[])}
    new={b[0]:b for b in after.get('bodies',[])}
    changed=[tag for tag in new if old.get(tag)!=new[tag]]
    if not changed:
        return ['未检测到新增或修改的毛坯实体（取消操作也会显示此提示）',
                '重新打开：选择过滤设为“实体” → 在图形区点零件 → 看到外包框 → 布尔选“创建” → 确定']
    return ['实体回读：新增 %d，修改 %d，当前共 %d 个实体'%(
                len(set(new)-set(old)),len([tag for tag in changed if tag in old]),len(new)),
            '包容块实体不等于已绑定加工毛坯；请在 WORKPIECE 的毛坯几何中确认该实体',
            '毛坯变化后请重新生成并核验受影响刀路与 NC']

def origin_feedback(before,after):
    def frames(s):
        return {g['name']:(g['mcs'],g.get('fixture_offset')) for g in s.get('groups',[]) if 'mcs' in g}
    prior,current=frames(before),frames(after)
    changed=current!=prior
    lines=[]
    if changed:lines.append('加工 MCS 已发生变化；请核对原点、方向和安全平面，重新生成受影响刀路及 NC')
    elif before.get('wcs')!=after.get('wcs'):
        lines.append('WCS 已变化，但加工 MCS 未变化；请在摆正实体窗口 MCS 区明确选择/设置加工坐标系')
    else:lines.append('加工 MCS 未变化；已保留原设置，可继续操作')
    added=sorted(set(current)-set(prior))
    if added:
        lines.append('新增 MCS：'+', '.join(added)+'；已有工序不会自动迁移，请在几何视图核对所属 MCS')
    if not current:lines.append('当前没有已定义的加工 MCS；请在原生窗口 MCS 区选择或创建')
    for name,(matrix,offset) in sorted(current.items()):
        lines.append(name+' · 原点 '+', '.join('%g'%v for v in matrix[:3])+' · 坐标号 '+str(offset))
    return lines

def open_example(live,nx,session,provider='MOSHENG',c=None):
    import uuid
    if provider=='XCTOOL':
        source=project_root()/'examples/CONTROL.prt'
        m.require(source.is_file(),'缺少教学件，请重新安装完整包')
        folder=live.DATA/'Examples'/('XC_'+uuid.uuid4().hex[:10])
        folder.mkdir(parents=True)
        target=folder/('XC_CONTROL_'+uuid.uuid4().hex[:8]+'.prt')
        shutil.copyfile(source,target)
        import WorkbenchPersistence as persistence
        p,status=session.Parts.OpenBaseDisplay(str(target))
        persistence.check_load(session,p,status,target,'教学副本')
        state=load_task(task_path(live,p));state['preferred_provider']='XCTOOL'
        for role,key in [('tool_library','installed::XCWB_V9_Complex'),
                         ('frame','supplement::XC增补-V9复杂吸盘框'),
                         ('hole','supplement::XC增补-V9复杂吸盘孔'),
                         ('shape','installed::外形加工-示范配置-吸盘')]:
            xc.confirm(c,state,role,key)
        m.write_json(task_path(live,p),state)
        live.enter_cam(session,p)
        return ['已打开教学副本，示例预选 XCWB_V9_Complex 及吸盘组合。',
                '已初始化加工。选“特征与工艺 → XCTOOL 自动编程”，默认生成在当前工程。',
                '示例使用虚拟装夹，仅供软件练习。',str(target)]
    source=project_root()/'examples/complex/02_COMPLEX_CAM_READY.prt'
    manifest=json.loads((source.parent/'manifest.json').read_text(encoding='utf8'))
    m.require(source.is_file() and m.sha(source.read_bytes())==manifest['ready_sha256'],'示例文件缺失或变化，请查看图文说明')
    folder=live.DATA/'Examples'/(time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6])
    folder.mkdir(parents=True,exist_ok=False)
    target=folder/'XCWB_LEARNING_COMPLEX.prt'
    shutil.copyfile(source,target)
    p,status=session.Parts.OpenBaseDisplay(str(target));status.Dispose()
    if not session.IsCamSessionInitialized():session.CreateCamSession()
    rows=live.dispatch('existing','','')
    m.write_json(folder/'example_receipt.json',dict(source=str(source),source_sha256=manifest['ready_sha256'],
                 part=str(target),operations=21,purpose='guided_example',production_release=False))
    return ['已打开独立示例副本并接入 21 道工序；原来的工程保留打开',str(target)]+[x.split('\t',1)[-1] for x in rows]

def batch_dispatch(action,selected,provider,state,live,c,nx,session,part):
    context=dict(provider='XCTOOL',inventory=lambda:xc.inventory(c,state)) if provider=='XCTOOL' else None
    return m.dispatch(action,selected,live,c,nx,session,part,context=context)


def dispatch(action,provider,selected,live,c,nx,session,part):
    m.require(provider in PROVIDERS,'功能来源只允许模圣或 XCTOOL')
    path=task_path(live,part);state=load_task(path);row=live.row
    identity=[os.getpid(),int(part.Tag) if part else 0]
    if state.get('session_identity') not in (None,identity):
        if state.get('pending'):
            event=state['pending'];event['lifecycle_state']='UNVERIFIED_AFTER_REOPEN'
            state['events'].append(event)
        state['pending']=None
        for key in ('number_plan','draft','post_binding'):state.pop(key,None)
    state['session_identity']=identity
    # Ordinary commands execute the source selected in the visible toolbar.
    # A new part's default task must not switch the next command to MOSHENG.
    # Only the explicit status restore/provider actions may return another source.
    if action not in ('provider','library_status') and state.get('preferred_provider')!=provider:
        m.require(not state.get('pending'),'请先结束当前动作，再切换功能来源')
        state['preferred_provider']=provider
        m.write_json(path,state)

    library_status=lambda:(xc.status_row(c,live,state) if provider=='XCTOOL' else tool_library.status_row(c,live,state))

    def done(lines):
        m.write_json(path,state)
        return [row(state['preferred_provider'],'@provider'),library_status()]+[row(s) for s in lines]
    if provider=='XCTOOL' and action in ('create','manual_create','source_create','post','native_post'):
        error=legacy_review(state,part)
        if action in ('post','native_post') and error:
            raise ValueError('上次新增工序仍未核实，禁止输出 NC。请撤销到生成前或使用干净副本。'+error)
    if action in ('show_current','stock_faces') and provider=='XCTOOL':
        from WorkbenchPaths import XC
        import WorkbenchCurrent as current
        lines=current.inspection_action(action,part,session,state,XC)
        if action=='show_current':
            import WorkbenchAutoCam as auto_view
            auto_view.restore_viewport(part,nx,lines)
        return done(lines)
    if action in ('parameter_catalog','audit_parameters') and provider=='XCTOOL':
        from WorkbenchPaths import XC,ROOT
        import WorkbenchProcess as process
        if action=='parameter_catalog':
            file=ROOT/'docs'/'PARAMETER_CATALOG.html'
            message='已打开离线工序与字段目录，表值不代表厂家允许范围'
        else:
            m.require(part is not None and live.get_setup(session,part),'请先打开加工工程')
            file,message=process.live(part,nx,state,XC)
        os.startfile(str(file))
        return done([message,str(file)])
    if action=='current_report' and provider=='XCTOOL':
        from WorkbenchPaths import XC
        import WorkbenchCurrent as current
        m.require(part is not None,'请打开工件')
        file=current.report_file(state,XC)
        os.startfile(str(file))
        return done(['已打开生成时的报告。修改或撤销后请重新检查。',str(file)])
    if action=='library_status':
        preferred=state.get('preferred_provider',provider)
        status=xc.status_row(c,live,state) if preferred=='XCTOOL' else tool_library.status_row(c,live,state)
        return [row(preferred,'@provider'),status]
    if provider=='XCTOOL' and action=='tools':
        import WorkbenchHolders as holders
        tools=holders.catalog_rows(c,state)
        lines=['当前刀库共 %d 条，刀柄选择请进入“工艺优化 → 刀柄装配”。'%len(tools)]
        import WorkbenchCatalogCutters as cutters
        if xc.selected_item(c,state,'tool_library')['sha256']==cutters.V9:
            lines.append('另有 %d 把厂家目录刀具 · 未核实库存与装夹'%len(cutters.CODES))
            for code in cutters.CODES:
                t=cutters.spec(code)
                d=t['dimensions_mm']
                lines.append('%s · D%g 刃长%g 总长%g 柄径%g · %s'%(t['name'],d['D'],d['FL'],d['L'],t['shank'],t['source']))
        for tool,why in tools:
            d=tool['dimensions_mm']
            lines.append(holders.display(tool)+' · D%g R%g L%g FL%g'%(d['D'],d['R'],d['L'],d['FL'])+(' · '+why if why else ''))
        return done(lines)
    if provider=='XCTOOL' and action in ('library_list','library_apply','methods','method_apply'):
        m.require(part is not None,'请先打开零件')
        m.require(not state.get('pending'),pending_message(state))
        import WorkbenchLabels as labels
        if action in ('library_list','methods'):
            roles=['tool_library'] if action=='library_list' else ['shape','frame','hole']
            return [library_status()]+([row(line) for line in xc.summary(c,state)] if action=='methods' else [])+[
                row(xc.ROLES[role]+' · '+labels.resource(item['name'],item['sha256'])+' · V'+str(item['version'])+(' · %d 把'%item['record_count'] if role=='tool_library' and item.get('record_count') else '') +(' · 专用刀具版' if item['origin']=='dedicated' else ' · 补充底孔钻' if item['origin']=='pilotpack' else ' · 实测校订 '+item['selection_key'][10:18] if item['origin']=='measured' else ' · XC 增补预览' if item['origin']=='supplement' else ' · 本机' if item['origin']=='installed' else ' · XC 参考'),
                    item['selection_key'] if role=='tool_library' else json.dumps([role,item['selection_key']],ensure_ascii=False))
                for role in roles for item in xc.choices(c,role)]
        role,name=('tool_library',selected) if action=='library_apply' else json.loads(selected)
        item=xc.confirm(c,state,role,name)
        lines=['已确认 XCTOOL '+xc.ROLES[role]+'：'+labels.resource(item['name'],item['sha256']),
               '自动编程将绑定此选择；其余模板保留当前配置，请核对匹配预览']
        if role=='tool_library' and item.get('record_count'):
            if item['origin']=='dedicated':
                import WorkbenchDedicatedPack as dedicated
                lines.append(dedicated.text()+' 原库未修改，原螺纹、刀柄和工序需重新核对。')
            if item['origin']=='pilotpack':
                import WorkbenchPilotPack as packs
                lines.append(packs.text(item['name'])+'。原库未修改，已有螺纹和刀柄绑定需重新核对。')
            if item['origin']=='measured':lines.append('已绑定实测校订 '+item['selection_key'][10:18]+'。已有工序和刀具不会自动替换。')
            lines.append('共 %d 条。工艺优化 → 刀柄装配可查看刀型和原始序号。丝锥需先设置螺纹孔。'%item['record_count'])
        import WorkbenchToolFit as tool_fit
        lines.extend(tool_fit.selected_summary(c,state))
        return done(lines)
    if action in ('library_list','library_apply'):
        m.require(provider=='MOSHENG','此确认入口用于模圣刀库；XCTOOL 请使用原刀具管理入口')
        m.require(part is not None,'请先打开 NX 零件，再确认本工程使用的刀库')
        m.require(not state.get('pending'),pending_message(state))
        if action=='library_list':
            items=tool_library.choices(c,live.MS)
            m.require(items,'没有可读取的模圣刀库')
            return [library_status()]+[
                row('%s · V%d · %d 把刀'%(x['name'],x['version'],x['record_count']),x['name']) for x in items]
        item=tool_library.confirm(c,live,state,selected)
        return done(['已确认使用刀库：'+item['name'],
                     '已同步模圣自动编程；后续编程使用此库，已有工序的刀具不会自动替换'])
    if action in ('thread_pick','thread_list','thread_edit','thread_remove','thread.read','thread.apply'):
        m.require(provider=='XCTOOL','逐孔螺纹设置用于 XCTOOL 路线')
        m.require(part is not None and not state.get('pending'),'请打开工程并结束当前原生窗口')
        import WorkbenchThreads as threads
        try:
            if action=='thread_list':
                data=threads.load(part);state['xc_threads']=data
                return [row(provider,'@provider'),library_status(),row('已确认 %d 个螺纹孔；修改设置后请重新自动编程'%len(data['bindings']))]+[
                    row('M%g×%g · '%(b['request']['tap']['nominal_diameter_mm'],b['request']['tap']['pitch_mm'])+b['tool_name']+
                        ' · 底孔 Ø%g'%b['request']['pilot']['diameter_mm']+
                        (' · 盲孔牙深 %g / 底孔全径深 %g mm'%(b['request']['blind']['thread_length_mm'],b['request']['blind']['pilot_depth_mm']) if b['request'].get('blind') else ' · 贯穿孔'),b['face_id']) for b in data['bindings']]
            if action in ('thread_pick','thread_edit'):
                choices=threads.pick(c,state,part,nx) if action=='thread_pick' else threads.start(c,state,part,nx,threads.find_face(part,selected))
                if choices is None:return done(['已取消孔面选择；原螺纹设置保持'])
                return [row(provider,'@provider'),library_status(),row('选择一条原库丝锥，再填写并确认螺纹及底孔参数；不从刀名猜尺寸')]+[
                    row(threads.display_tool(t),t['id']) for t in choices]
            if action=='thread.read':return [label+'	'+value for label,value in threads.fields(c,state,part,nx,selected)]
            if action=='thread_remove':
                threads.remove(state,part,nx,session,selected)
                return done(['已移除所选螺纹意图；已有工序保留，请重新编程后再输出 NC'])
            binding=threads.apply(c,state,part,nx,session,selected.split('	'))
            return done(['已确认 M%g×%g 螺纹孔；底孔 Ø%g → 攻丝'%(binding['request']['tap']['nominal_diameter_mm'],binding['request']['tap']['pitch_mm'],binding['request']['pilot']['diameter_mm']),
                '已写入 NX 工程；请保存。后续 XCTOOL 自动编程将带入该孔参数，已有刀路须重新生成。'])
        finally:m.write_json(path,state)
    if action in ('holder_tools','holder_catalog','holder.read','holder.apply'):
        m.require(provider=='XCTOOL','刀柄装配入口用于 XCTOOL 路线')
        m.require(part is not None and not state.get('pending'),'请打开工程并结束当前原生窗口')
        import WorkbenchHolders as holders,WorkbenchThreads as threads
        state['xc_threads']=threads.load(part)
        if action=='holder_tools':
            setup=live.get_setup(session,part)
            entries=live.program(session,part,nx.CAM)[1] if setup else []
            active={holders.source_id(t) for t in holders.native_tools(setup,[e[-1] for e in entries],nx)}
            choices=holders.catalog_rows(c,state)
            choices.sort(key=lambda x:(x[0]['id'] not in active,bool(x[1]),x[0]['index']))
            ready=sum(not why for t,why in choices)
            return [row(provider,'@provider'),library_status(),row('可选装配 %d 项，待核对 %d 项。按原库序号区分同名刀。同径优先允许圆角和长度变化，请核对预览。'%(ready,len(choices)-ready))]+[
                row(('待核对 · ' if why else '本工程使用 · ' if t['id'] in active else '')+holders.display(t)+
                    ' · D%g R%g L%g FL%g'%(t['dimensions_mm']['D'],t['dimensions_mm']['R'],t['dimensions_mm']['L'],t['dimensions_mm']['FL'])+
                    (' · '+why if why else ' · '+holders.priority_label(state['xc_tool_assemblies'][t['id']]) if t['id'] in state.get('xc_tool_assemblies',{}) else ''),'' if why else t['id']) for t,why in choices]
        if action=='holder_catalog':
            choices=holders.start(c,state,part,selected)
            m.write_json(path,state)
            return [row(provider,'@provider'),library_status(),row('选择夹持器或夹持器＋延长杆组合；原库刀柄轴杆语义未适配的 4 条另行保留')]+[
                row(x['label'],json.dumps(x['selection'],ensure_ascii=False)) for x in choices]
        if action=='holder.read':
            fields=holders.fields(c,state,part,selected)
            m.write_json(path,state)
            return [label+'	'+value for label,value in fields]
        try:
            result=holders.apply(c,state,part,nx,session,live,selected.split('	'))
            try:batch_dispatch('batch','',provider,state,live,c,nx,session,part)
            except ValueError:pass
            bound=state['xc_tool_assemblies'][result['source_id']]
            message=holders.priority_label(bound)
            if bound.get('prefer_matching_mill','').endswith('_diameter'):
                message+='，按指定刀具的圆角和长度重算，请核对预览'
            return done([message+'，原表选刀规则不变',
                         '本工程同源刀具已写入 %d 把；相关工序已重算'%len(result['tools']),
                         '原生装配检查：'+result['check']['status']+'；实物装配、夹具及整机未核验']+
                        [r['name']+' · 过切 %d / 刀柄干涉 %d'%(r['gouges'],r['holder_collisions']) for r in result['check']['operations']])
        finally:m.write_json(path,state)
    if action=='help':
        guide=project_root()/('docs/XCTOOL_GUIDE.html' if provider=='XCTOOL' else 'docs/QUICKSTART_ILLUSTRATED.html')
        m.require(guide.is_file(),'图文说明文件缺失')
        os.startfile(str(guide))
        return done(['已打开图文操作说明；包含示例、五步流程和无响应排查'])
    if action=='example':
        m.require(not state['pending'],pending_message(state))
        lines=open_example(live,nx,session,provider,c)
        # Opening a part deliberately avoids passive Python reentry. This explicit
        # action can nevertheless return the new part's library label immediately.
        current=load_task(task_path(live,session.Parts.Work))
        status=xc.status_row(c,live,current) if provider=='XCTOOL' else tool_library.status_row(c,live,current)
        return [row(provider,'@provider'),status]+[row(s) for s in lines]
    if '.' in action and action.split('.')[0] in ('origin','clearance','requirements','resources'):
        import WorkbenchSetup
        kind,mode=action.split('.',1)
        try:
            fields=WorkbenchSetup.dispatch(kind,mode,selected,state,live,nx,session,part,snapshot)
            return [row(state['preferred_provider'],'@provider')]+[row(value,label) for label,value in fields]
        finally:m.write_json(path,state)
    if action=='provider':
        if state['pending']:return done(['请先结束当前动作并刷新结果，再切换来源'])
        state['preferred_provider']=provider
        return done(['功能来源已切换；当前工程和五阶段状态保持不变'])
    if provider=='XCTOOL' and action=='create':
        m.require(not state['pending'],pending_message(state))
        import WorkbenchQuick
        lines=WorkbenchQuick.launch(part,nx,live,c,state)
        if lines is not None:return done(lines)
    if provider=='XCTOOL' and action=='manual_create':action='create'
    if provider=='XCTOOL' and action in ('create','source_create','origin_pick','native_origin','stock','clearance_pick','mcs_list','mcs_apply'):
        m.require(not state['pending'],pending_message(state))
        live.enter_cam(session,part)
    if provider=='XCTOOL' and action in ('mcs_list','mcs_apply'):
        import WorkbenchDatum as datum,WorkbenchThreads as threads
        if action=='mcs_list':
            items=datum.options(part,nx)
            m.require(items,'请先建立加工坐标系')
            return [row(provider,'@provider'),library_status()]+[row(label,token) for label,token in items]
        name=datum.confirm(part,nx,selected)
        threads.invalidate(state)
        for key in ('saved_part_sha256','draft'):state.pop(key,None)
        return done(['已确认加工基准 · '+name,'请保存 PRT 保留选择。已有工序和坐标值未修改。'])
    if provider=='XCTOOL' and action in ('optimize_faces','origin_pick'):
        import WorkbenchFaces as faces,WorkbenchThreads as threads
        m.require(not state['pending'],pending_message(state))
        m.require(part is not None,'请先打开零件')
        changed,lines=(faces.dialog if action=='optimize_faces' else faces.pick_origin)(part,nx)
        if changed:
            threads.invalidate(state)
            for k in ('xc_last_execution','saved_part_sha256','draft'):state.pop(k,None)
            state['events'].append(dict(action_id=action,actual_provider='XCTOOL',time=time.time(),result=lines))
            lines.append('请重新匹配特征和工序，检查已有刀路及螺纹绑定。')
        return done(lines)
    if action=='native_origin' and provider=='XCTOOL':action='origin_pick'
    if action=='clearance_pick' or (action in ('origin_pick','stock') and provider=='XCTOOL'):
        m.require(not state['pending'],pending_message(state))
        try:return done(invoke_clearance(provider,state,nx,session,part,live,action))
        finally:m.write_json(path,state)
    if action in ('refresh','cancel'):
        lines=reconcile_native(state,nx,part,live,'manual_refresh' if action=='refresh' else 'manual_release')
        if state.get('pending'):return done(lines)
        if not lines:lines=['已刷新当前工程，可继续操作']
        if action=='refresh' and provider=='XCTOOL' and part is not None and live.get_setup(session,part):
            import WorkbenchDatum as datum
            try:
                anchor=datum.resolve(part,nx)
                loc=datum.describe(part.CAMSetup,anchor,nx)
                summary='当前加工基准 · '+anchor.Name+' · X%.6g Y%.6g Z%.6g'%loc['origin']
                if lines==['已刷新当前工程，可继续操作']:lines[0]=summary
                else:lines.append(summary)
            except (ValueError,nx.NXException) as exc:lines.append('加工基准待核对 · '+str(exc))
            job=state.get('xc_last_execution') or {}
            if job.get('mode')=='p4_batch' and not list(part.CAMSetup.CAMOperationCollection):
                lines.append('独立副本未写入当前工程，请在副本进度页核对保存及重开结果。')
            else:
                try:lines.extend(s.split('\t',1)[-1] for s in batch_dispatch('batch','',provider,state,live,c,nx,session,part))
                except ValueError as exc:lines.append('后处理批次未同步：'+str(exc)+'；请核对或重新接入已存工程')
        if action=='refresh' and provider=='XCTOOL' and part is not None:
            import WorkbenchPersistence as persistence
            notice=persistence.names_notice(part,nx,state,live)
            if notice:
                if lines==['已刷新当前工程，可继续操作']:lines=[]
                lines.insert(0,notice)
        try:lines.extend(xc.summary(c,state) if provider=='XCTOOL' else [s.split('\t',1)[-1] for s in live.prepare(session,part,c,'')])
        except Exception as exc:lines.append('准备信息读取未完成：'+str(exc))
        return done(lines)
    if action=='highlight':
        m.require(part is not None,'没有当前部件')
        for b in part.Bodies:
            for f in b.GetFaces():f.Unhighlight()
        if selected.startswith('faces:'):
            wanted={int(t) for t in selected[6:].split(',') if t}
            faces=[f for b in part.Bodies for f in b.GetFaces() if int(f.Tag) in wanted]
            m.require(len(faces)==len(wanted),'几何引用已变化')
            for f in faces:f.Highlight()
        else:
            _,entries=live.program(session,part,nx.CAM)
            found=[o for g,ms,_,o in entries if live.token(part,g,ms,o)==selected]
            m.require(len(found)==1,'工序已变化')
            m.require(found[0].AskPathExists() and str(found[0].GetStatus()).split('.')[-1] in ('0','1','4','Complete','Repost','Approved'),'工序没有可显示的有效刀路')
            session.CAMSession.PathDisplay.ShowToolPath(found[0])
        return done(['已高亮当前对象'])
    if action=='select_part':
        m.require(part is not None,'请先在顶部 NX打开 选择零件')
        binding=None
        if provider=='XCTOOL' and live.get_setup(session,part):
            import WorkbenchAutoCam
            binding=WorkbenchAutoCam.setup_values(part,nx).get('setup_binding')
        select_target_part(nx.UI.GetUI(),part,binding)
        return done(['已选中当前目标实体 · '+part.Leaf,
                     '进入加工后，点“设置毛坯（NX）”，在 WORKPIECE 中指定部件和毛坯'])
    if action=='save':
        save_part(part,nx,state,path,session)
        lines=['已保存 NX 工程与任务记录 · '+str(part.FullPath)]
        if provider=='XCTOOL':
            import WorkbenchPersistence as persistence
            notice=persistence.names_notice(part,nx,state,live,just_saved=True)
            if notice:lines.insert(0,'文件已保存 · '+notice)
        return [row(state['preferred_provider'],'@provider'),library_status()]+[row(s) for s in lines]
    if action in ('origin','clearance','resources','requirements'):
        messages={
            'origin':'请在 NX 工序导航器“几何”中编辑 MCS，确认原点和方向；WCS 与 MCS 不自动同步。此来源的直接编辑入口待接通。',
            'clearance':'请在 NX 的 MCS 对话框设置安全平面；当前来源没有已核验的独立安全高度入口。',
            'resources':'机床和控制器待确认。请在 NX 确认机床、夹具与装夹；V9 吸盘模板不等同实际夹具。',
            'requirements':'请在任务文件中核对材料、数量、单位、图纸版本、公差和特殊要求。未提供的要求保持待确认。'}
        state['events'].append(dict(action_id=action,requested_provider=provider,actual_provider=None,lifecycle_state='UNAVAILABLE',time=time.time()))
        return done([messages[action]])
    if action in ('plan_numbers','apply_numbers'):
        m.require(not state['pending'],pending_message(state))
        try:return done(tool_numbers(action,state,nx,session,part,live,c,selected,provider))
        finally:m.write_json(path,state)
    if action in ('issues','check'):
        now=snapshot(part,nx,live);records=now.get('operations',[])
        _,idx=xc.inventory(c,state) if provider=='XCTOOL' else m.inventory(c,live.MS)
        import NXOpen.UF
        _,entries=live.program(session,part,nx.CAM)
        records=m.inspect([e[-1] for e in entries],nx.CAM,nx.UF.UFSession.GetUFSession(),idx)
        lines=m.report(records,'XCTOOL' if provider=='XCTOOL' else 'V9')
        if action=='check':
            m.require(not state['pending'],pending_message(state))
            m.require(records,'没有可检查的工序')
            import WorkbenchVerification as verification
            setup,entries=live.program(session,part,nx.CAM)
            result=verification.run(part,setup,[e[-1] for e in entries],nx)
            state['native_verification']=result
            state['events'].append(dict(action_id='native_check',actual_provider='INTERNAL',result=result,time=time.time()))
            lines=verification.lines(result)+lines
        else:lines+=['已查看刀路、选刀和补偿记录。要重新运行 NX 原生过切检查，请在第 4 步点击“检查加工问题”。']
        return done(lines)
    if action in ('post','native_post') and provider=='XCTOOL':
        import WorkbenchDatum as datum
        m.require(part is not None and live.get_setup(session,part),'请先打开加工工程')
        import WorkbenchProcess as process
        process.check_post_markers(part.CAMSetup.CAMOperationCollection)
        m.require(not trial_history(state),'本工程有试算记录，当前工序缺少对应标记，禁止输出 NC。请核对原始工程与试算回执。')
        datum.verify_program_tools(part,nx)
    if action=='posts':return [row(state['preferred_provider'],'@provider'),library_status()]+batch_dispatch('posts','',provider,state,live,c,nx,session,part)
    if action=='post':
        m.require(not state['pending'],pending_message(state))
        if provider=='XCTOOL':
            validate_pre_drill(part,session,nx,live)
            import WorkbenchThreads as threads
            setup,entries=live.program(session,part,nx.CAM)
            state['thread_post_check']=threads.verify_native(part,[e[-1] for e in entries],nx,xc.selected_item(c,state,'tool_library'))
            state['xc_threads']=threads.load(part)
            m.write_json(path,state)
        if provider=='XCTOOL':
            import WorkbenchHolders as holders
        if provider=='XCTOOL' and holders.requires_review(state,setup,[e[-1] for e in entries],nx):
            checked=holders.verify_bound(state,part,setup,[e[-1] for e in entries],nx)
            state['holder_post_check']=checked
            m.write_json(path,state)
            m.require(not checked['applicable'] or checked['status']=='CHECKED_NO_GOUGES',
                      '已绑定刀柄的原生检查未通过，请调整装配并重算后再输出')
        result=batch_dispatch('post',selected,provider,state,live,c,nx,session,part)
        setup=part.CAMSetup
        identity=[os.getpid(),int(part.Tag),str(part.FullPath),int(setup.Tag)]
        runs=live.DATA/('XctoolRuns' if provider=='XCTOOL' else 'MosmRuns')
        pointer=runs/(m.sha(repr(identity).encode())+'.txt')
        record=json.loads((runs/pointer.read_text(encoding='ascii')/'receipt.json').read_text(encoding='utf8'))
        output=record['outputs'][-1]
        previous=state.get('post_binding') or {}
        prior=previous.get('output') or {}
        if not output.get('tool_number_limit') and previous.get('provider')==provider and prior.get('sources')==output.get('sources'):
            output['tool_number_limit']=bound_tool_number_limit(state,provider)
            m.write_json(runs/pointer.read_text(encoding='ascii')/'receipt.json',record)
        state['post_binding']=dict(provider=provider,snapshot=snapshot(part,nx,live),output=output)
        state['events'].append(dict(action_id='post',requested_provider=provider,actual_provider='INTERNAL',implementation_ref='NXOpen.CAMSetup.PostprocessWithPostprocessor',output=output,time=time.time()))
        m.write_json(path,state)
        return [row(state['preferred_provider'],'@provider')]+result
    if action=='material':
        m.require(not state['pending'],pending_message(state))
        if provider=='XCTOOL':validate_pre_drill(part,session,nx,live)
        state.pop('material_binding',None)
        m.write_json(path,state)
        rows=batch_dispatch(action,selected,provider,state,live,c,nx,session,part)
        identity=[os.getpid(),int(part.Tag),str(part.FullPath),int(part.CAMSetup.Tag)]
        runs=live.DATA/('XctoolRuns' if provider=='XCTOOL' else 'MosmRuns')
        pointer=runs/(m.sha(repr(identity).encode())+'.txt')
        batch=json.loads((runs/pointer.read_text(encoding='ascii')/'receipt.json').read_text(encoding='utf8'))
        result=batch['material_runs'][-1]
        state['material_binding']=dict(provider=provider,snapshot=snapshot(part,nx,live),result=result,
                                       receipt_sha256=m.sha(Path(result['receipt_path']).read_bytes()))
        m.write_json(path,state)
        return [row(provider,'@provider')]+rows
    if action in ('begin','existing','batch','generate','clsf','folder','receipt','material_restore'):
        m.require(not state['pending'],pending_message(state))
        return [row(provider,'@provider')]+batch_dispatch(action,selected,provider,state,live,c,nx,session,part)
    if action in ('operations','up','down'):
        if action!='operations':
            m.require(not state['pending'],pending_message(state))
            live.move(session,part,nx,selected,-1 if action=='up' else 1)
        return ([row(provider,'@provider'),library_status()]+xc.operations(live,c,state,nx,session,part)) if provider=='XCTOOL' else live.operations(session,part,nx.CAM,c,'')
    if provider=='XCTOOL' and action in ('recognize','edit','replay','native_post','numbers'):
        m.require(not state['pending'],pending_message(state))
        if action=='recognize':return live.recognition(part)
        if action=='numbers':return done(tool_numbers('plan_numbers',state,nx,session,part,live,c,selected,provider))
        try:return done(xc.native_operation(action,selected,state,live,nx,session,part))
        finally:m.write_json(path,state)
    if action in ('package','preview'):
        return done(package(action,selected,state,live,c,nx,session,part))
    m.require(not state['pending'],pending_message(state))
    if action=='surfaces':
        import WorkbenchSemantics
        changes=WorkbenchSemantics.selected_surfaces(part,session)
        state['events'].append(dict(action_id=action,actual_provider='INTERNAL',changes=changes,time=time.time()))
        return done(['已标记 %d 个选中曲面；使用 XCWB-V9复杂吸盘，随后生成并核对实际刀路'%len(changes)])
    if action=='threads':
        import WorkbenchSemantics
        result=WorkbenchSemantics.transfer_threads(part,session)
        state['events'].append(dict(action_id=action,actual_provider='INTERNAL',result=result,time=time.time()))
        return done(['已传递 %d 个原生螺纹标注；当前派生模板覆盖 M8×1.25 右牙、深15'%len(result['native_threads'])])
    if action=='create' and provider=='MOSHENG':
        tool_library.ensure_for_create(c,live,state)
        m.write_json(path,state)
        import WorkbenchSemantics
        result=WorkbenchSemantics.transfer_threads(part,session)
        state['events'].append(dict(action_id='threads',actual_provider='INTERNAL',result=result,time=time.time()))
    if action=='create' and provider=='XCTOOL':
        import WorkbenchDatum as datum,WorkbenchThreads as threads
        existing=datum.output(part.CAMSetup,nx)
        if existing:
            source=datum.resolve(part,nx)
            legacy=any(op.GetParent(nx.CAM.CAMSetup.View.MachineTool).Name.startswith('P4_TEST_')
                       for op in existing[3] if op.GetParent(nx.CAM.CAMSetup.View.MachineTool))
            note=('含旧模拟刀。CONTROL 新版刀具请从“输入准备 → 打开教学示例”新建副本再编程。\n'
                  if legacy and 'CONTROL' in part.Leaf.upper() else '')
            import WorkbenchLedger as ledger,WorkbenchHandoff as handoff
            if handoff.detached(part,nx):
                ticket=handoff.preview(part,nx,live.XC,state)
                answer=nx.UI.GetUI().NXMessageBox.Show('XCTOOL · 换向接续',nx.NXMessageBox.DialogType.Question,
                    '已找到同源的独立装夹组 %s。保留前 %d 道工序，追加该组并从前序在制品重算？\\n'
                    '不自动保存。刀位与原回执不一致将撤销，不可直接上机。'%ticket[:2])
                if answer!=1:return done(['已取消换向，保留原工程'])
                target,count=handoff.append(part,nx,live.XC,state,ticket)
                threads.invalidate(state)
                for key in ('saved_part_sha256','draft','material_binding'):state.pop(key,None)
                lines=['已接续 %s · 重算 %d 道，前序刀位未变'%(target,count),
                       '请重新核对整件仿真、装夹和刀具，当前未保存，禁止上机。']
                state['events'].append(dict(action_id='handoff',actual_provider='XCTOOL',
                    time=time.time(),result=lines[:],stages_sha256=ticket[2]))
                return done(lines)
            try:
                tail=datum.review_recalculation(part,nx)
            except (OSError,KeyError,ValueError,TypeError,IndexError,RuntimeError) as exc:
                raise ValueError('保留已有刀路。请核对原任务目录、批次回执、机床和加工基准。'
                                 '改用其他毛坯或装夹时，请在无工序副本重新规划。\n'+str(exc)) from exc
            book=ledger.current_review(part,nx)
            # A historical station is not a substitute for the first stock
            # of a different job. Never combine stations based on names alone.
            note+=book.summary+'\n'
            if book.verified:
                proven=sum(book.hit(r.get('identity')) for r in book.records)
                note+='现场几何和刀位已核对，可比对的完整钻孔链 %d 组。\n'%proven
            reply=nx.UI.GetUI().NXMessageBox.Show('XCTOOL · 当前工程已有刀路',nx.NXMessageBox.DialogType.Question,
                note+'当前基准为 %s，已有 %d 道 XCTOOL 工序。\n是否按现有工序和刀具参数原位重算刀路？\n'
                '按原装夹和刀轴重算。换向追加需要可复用的前序 IPW 和新支承。此处不追加、不重选刀具、不保存。\n选择“否”保留现状。'%(source.Name,len(existing[3])))
            if reply!=1:return done(['已保留原有工序和刀路，未重算。'])
            if tail:
                choice=nx.UI.GetUI().NXMessageBox.Show('XCTOOL · 重算范围',nx.NXMessageBox.DialogType.Question,
                    '只重算已核验的末次装夹 '+tail+'？\n是 · 仅末站，复核前序刀位不变。\n否 · 重算原有全部装夹。\n取消 · 不做更改。')
                if choice not in (1,2):return done(['已取消重算。'])
                if choice==2:tail=None
            name,count=datum.recalculate(part,nx,station=tail) if tail else datum.recalculate(part,nx)
            threads.invalidate(state)
            for key in ('saved_part_sha256','draft'):state.pop(key,None)
            lines=['已原位重算 %d 道刀路 · %s · 未新增工序'%(count,name),
                   '按已有刀具与工序参数重算，未保存。请重新检查过切、残料及干涉。']
            state['events'].append(dict(action_id='recalculate',actual_provider='XCTOOL',time=time.time(),result=lines[:]))
            m.write_json(path,state)
            if tail:
                lines.append('仅重算 '+tail+'，保留前序工序。请重新执行整件仿真。')
            elif len(list(part.CAMSetup.CAMOperationCollection))==count:
                try:
                    receipt=batch_dispatch('existing','',provider,state,live,c,nx,session,part)
                    lines.insert(1,receipt[0].split('\t',1)[-1])
                    lines.append('已接入本批，可继续工艺优化和仿真检查。')
                except Exception as exc:lines.append('重算已完成，批次未接入 · '+str(exc))
            else:lines.append('另有其他工序，未自动接入整件。请核对后再接入。')
            import WorkbenchAutoCam as auto_view
            auto_view.restore_viewport(part,nx,lines)
            return done(lines)
    if action=='create' and provider=='XCTOOL' and part is not None and part.IsModified and part.FullPath and Path(part.FullPath).is_file():
        reply=nx.UI.GetUI().NXMessageBox.Show('XCTOOL · 保存当前零件',nx.NXMessageBox.DialogType.Question,
            '当前零件有修改。是否先保存 '+str(part.Leaf)+'，再开始自动编程？\n选择“否”仍可在当前工程生成，独立副本需先保存。')
        if reply==1:
            save_part(part,nx,state,path,session)
        elif reply!=2:
            return done(['已取消，未保存零件'])
    if action in ('create','source_create'):
        # The user initiates a fresh native batch, captured before any third-party change.
        batch_dispatch('begin','',provider,state,live,c,nx,session,part)
    if action in ('create','source_create') and provider=='XCTOOL':
        try:
            previous=state.get('xc_last_execution')
            rows=(xc.source_dialog if action=='source_create' else xc.auto_dialog)(c,state,live,nx)
            result=state.get('xc_last_execution',{})
            if result is previous:result={}
            state['events'].append(dict(action_id='create',requested_provider=provider,actual_provider=provider,
                implementation_ref=('xc_part_source_ui.Controller' if action=='source_create' else 'xc_part_autocam_ui.Context'),result=result,time=time.time()))
            import WorkbenchPersistence as persistence
            if result.get('attempted') and result.get('mode')!='p4_batch':
                state.pop('saved_part_sha256',None)
            if persistence.published_here(result):
                try:rows+=batch_dispatch('batch','',provider,state,live,c,nx,session,part)
                except ValueError as exc:rows.append(row('当前 NX 回读：'+str(exc)+'；以当前工序为准，原生窗口取消可能撤销本次对象。'))
            m.write_json(path,state)
            return [row(provider,'@provider'),library_status()]+rows
        finally:m.write_json(path,state)
    try:return done(invoke_native(action,provider,state,nx,part,live))
    finally:m.write_json(path,state)

def package(action,selected,state,live,c,nx,session,part):
    if action=='preview':
        file=state.get('package_index')
        m.require(file and Path(file).is_file(),'还没有生成资料包')
        os.startfile(file);return ['已打开资料预览']
    wanted={int(x) for x in selected.split(',') if x}
    m.require(wanted,'请先勾选资料')
    snap=snapshot(part,nx,live);records=snap.get('operations',[])
    folder=live.DATA/'Packages'/('DRAFT_'+time.strftime('%Y%m%d_%H%M%S'))
    folder.mkdir(parents=True,exist_ok=False)
    files=[];missing=[]
    if 2 in wanted:
        text='刀具,T,H,D,直径mm\n'
        import csv,io
        stream=io.StringIO();writer=csv.writer(stream);writer.writerow(['刀具','T','H','D','直径mm'])
        unique={r['tool_tag']:r for r in records}
        for r in unique.values():writer.writerow([r['tool'],r['registers'].get('T'),r['registers'].get('H'),r['registers'].get('D'),r['diameter']])
        (folder/'刀具清单.csv').write_text(stream.getvalue(),encoding='utf-8-sig');files.append('刀具清单.csv')
    if 3 in wanted:
        m.write_json(folder/'工序卡.json',records);files.append('工序卡.json')
    if 0 in wanted:
        bound=state.get('post_binding')
        if bound and bound.get('provider',state['preferred_provider'])==state['preferred_provider'] and bound['snapshot']==snap:
            output=bound['output'];file=Path(output['path'])
            if file.is_file() and m.sha(file.read_bytes())==output['sha256'] and not output.get('blocked'):
                shutil.copyfile(file,folder/file.name);files.append(file.name)
                m.write_json(folder/'NC检查.json',output);files.append('NC检查.json')
                if output.get('warning_files'):missing.append('NC存在后处理警告；详见 NC检查.json')
            else:missing.append('NC文件已变化或被隔离，未纳入资料')
        else:missing.append('NC：没有与当前工程状态绑定的输出，请重新生成')
    if 4 in wanted:
        req=state.get('requirements',[]);res=state.get('resources',[])
        m.write_json(folder/'作业指导书草稿.json',dict(requirements=req,resources=res,operations=records,
                     status='DRAFT',missing=['装夹图与独立加工验证'],production_release=False))
        files.append('作业指导书草稿.json')
    if 5 in wanted:
        import WorkbenchVerification as verification
        setup,entries=live.program(session,part,nx.CAM)
        import WorkbenchMaterial as material
        mesh_evidence=material.package_evidence(state.get('material_binding'),state['preferred_provider'],snap,part,folder)
        if mesh_evidence['status']=='RECORDED_MESH_ATTACHED':
            files.append(mesh_evidence['packaged_mesh'])
        else:missing.append('材料去除证据：'+mesh_evidence['status']+' · '+mesh_evidence.get('reason','请运行材料去除'))
        m.write_json(folder/'材料去除.json',mesh_evidence);files.append('材料去除.json')
        checks=verification.run(part,setup,[e[-1] for e in entries],nx) if entries else None
        if state['preferred_provider']=='XCTOOL':
            import WorkbenchHolders as holders
        if state['preferred_provider']=='XCTOOL' and holders.requires_review(state,setup,[e[-1] for e in entries],nx):
            try:assembly_check=holders.verify_bound(state,part,setup,[e[-1] for e in entries],nx)
            except Exception as exc:assembly_check=dict(status='ERROR',error=str(exc),production_release=False)
            m.write_json(folder/'刀柄装配.json',dict(bindings=state.get('xc_tool_assemblies',{}),verification=assembly_check,
                         physical_assembly_verified=False,production_release=False))
            files.append('刀柄装配.json')
            if assembly_check['status']!='CHECKED_NO_GOUGES':missing.append('刀柄装配检查：'+assembly_check['status'])
        if state['preferred_provider']=='XCTOOL':
            import WorkbenchThreads as threads
            bindings=threads.load(part)
            if bindings['bindings']:
                try:thread_check=threads.verify_native(part,[e[-1] for e in entries],nx,xc.selected_item(c,state,'tool_library'))
                except Exception as exc:thread_check=dict(status='ERROR',error=str(exc),production_release=False)
                m.write_json(folder/'螺纹孔设置.json',dict(bindings=bindings,verification=thread_check,physical_thread_fit_verified=False))
                files.append('螺纹孔设置.json')
                if thread_check['status']!='BOUND_CHAIN_MATCHED':missing.append('螺纹工序绑定：'+thread_check.get('error',thread_check['status']))
        m.write_json(folder/'检查报告.json',dict(native_operations=records,tool_register_issues=m.conflicts(records),
                     native_verification=checks,material_evidence=mesh_evidence,production_release=False))
        files.append('检查报告.json')
        missing.append('本次重新执行原生过切检查；材料网格证据单列，残料判定、夹具及整机检查未验收')
        if checks and checks['gouge']['status']!='CHECKED_NO_GOUGES':
            missing.append('原生过切检查：'+checks['gouge']['status']+'；本资料包保留问题，不可作为加工通过证明')
    names={1:'装夹图'}
    for i in wanted & names.keys():missing.append(names[i]+'：尚无与当前工程版本绑定的已验证文件')
    m.write_json(folder/'manifest.json',dict(snapshot=snap,selected=sorted(wanted),files=files,missing=missing,production_release=False))
    import html
    contents='<meta charset="utf-8"><title>XCtool 草稿资料</title><h1>草稿资料包</h1><p>工程：'+html.escape(str(part.FullPath))+'</p><ul>'
    contents+=''.join('<li><a href="'+html.escape(f)+'">'+html.escape(f)+'</a></li>' for f in files)+''.join('<li>'+html.escape(f)+'</li>' for f in missing)
    contents+='</ul><p>检查范围和未完成项保留；未发布生产版本。</p>'
    (folder/'index.html').write_text(contents,encoding='utf8')
    with zipfile.ZipFile(str(folder)+'.zip','w',zipfile.ZIP_DEFLATED) as z:
        for f in folder.iterdir():z.write(f,f.name)
    state['package_index']=str(folder/'index.html')
    return ['已生成草稿资料包 · '+str(folder)+'.zip']+missing
