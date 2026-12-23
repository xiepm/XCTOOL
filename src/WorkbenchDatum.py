"""Resolve the source MCS separately from generated and side-operation frames."""
import json,math,re,uuid

PIN='XCWB_INPUT_MCS_ID'
MESSAGE='请点「输入准备 → 切换加工基准」，只选一个加工坐标系并确认使用。'


def require(ok,message):
    if not ok:raise ValueError(message)


def frames(setup):
    return [g for g in setup.CAMGroupCollection if type(g).__name__=='OrientGeometry']


def attribute(obj,nx,key=PIN):
    if obj.HasUserAttribute(key,nx.NXObject.AttributeType.String,-1):
        return obj.GetStringUserAttribute(key,-1)
    return ''


def pinned(part,nx,groups):
    key=attribute(part,nx)
    if not key:return None
    found=[g for g in groups if attribute(g,nx)==key]
    require(len(found)==1,'上次确认的坐标系已删除或被复制。'+MESSAGE)
    return found[0]


def remember(part,nx,g):
    # This runs inside the caller's undo mark. Never persist a session Tag.
    groups=frames(part.CAMSetup)
    require(any(t.Tag==g.Tag for t in groups),'所选 MCS 已失效。'+MESSAGE)
    previous=attribute(part,nx)
    if previous and [x.Tag for x in groups if attribute(x,nx)==previous]==[g.Tag]:return
    key=uuid.uuid4().hex
    g.SetUserAttribute(PIN,-1,key,nx.Update.Option.Now)
    part.SetUserAttribute(PIN,-1,key,nx.Update.Option.Now)
    require(pinned(part,nx,groups).Tag==g.Tag,'无法回读已确认的加工坐标系')


def describe(setup,g,nx):
    b=setup.CAMGroupCollection.CreateMillOrientGeomBuilder(g)
    try:
        cs=b.Mcs
        require(cs is not None,'缺少坐标系 '+g.Name)
        p=cs.Origin
        mat=cs.Orientation.Element
        basis=tuple(float(getattr(mat,key)) for key in ('Xx','Xy','Xz','Yx','Yy','Yz','Zx','Zy','Zz'))
        return dict(origin=(p.X,p.Y,p.Z),basis=basis,offset=int(b.FixtureOffsetBuilder.Value),
                    main=b.GetCsysPurposeMode()==nx.CAM.OrientGeomBuilder.CsysPurposeModes.Main)
    finally:b.Destroy()


def standard(frame):
    return all(abs(a-b)<1.e-8 for a,b in zip(frame['basis'],(1,0,0,0,1,0,0,0,1)))


def same_frame(x,y):
    return (x['offset']==y['offset'] and math.dist(x['origin'],y['origin'])<1.e-6 and
            math.dist(x['basis'],y['basis'])<1.e-8)


def under(group,parent):
    seen=set()
    while group and group.Tag not in seen:
        if group.Tag==parent.Tag:return True
        seen.add(group.Tag)
        if not hasattr(group,'GetParent'):break
        group=group.GetParent()
    return False


def output(setup,nx):
    """Recognize the actual program + geometry linkage, not a name prefix."""
    groups=list(setup.CAMGroupCollection)
    matches=[[g for g in groups if g.Name==name] for name in ('SRC_PROGRAM','SRC_MCS','SRC_WORKPIECE')]
    if not all(len(hit)==1 for hit in matches):return None
    program,mcs,wp=(hit[0] for hit in matches)
    if type(mcs).__name__!='OrientGeometry' or type(wp).__name__!='FeatureGeometry':return None
    if not wp.GetParent() or wp.GetParent().Tag!=mcs.Tag:return None
    view=nx.CAM.CAMSetup.View
    ops=[op for op in setup.CAMOperationCollection if under(op.GetParent(view.ProgramOrder),program)]
    if not ops or not any(op.Name.startswith(('SRC_','CV_')) for op in ops):return None
    if not all(under(op.GetParent(view.Geometry),wp) for op in ops):return None
    return program,mcs,wp,ops


def choose(part,nx,setup,groups,selected=()):
    # An explicit confirmed pin is stable across incidental NX selection changes.
    saved=pinned(part,nx,groups)
    if saved is not None:return saved
    hits=[g for g in groups if g.Tag in selected]
    require(len(hits)<=1,'当前选中了多套加工坐标系。'+MESSAGE)
    if hits:return hits[0]
    if len(groups)==1:return groups[0]
    mains=[g for g in groups if describe(setup,g,nx)['main']]
    generated=output(setup,nx)
    if generated:
        out=generated[1]
        sources=[g for g in mains if not under(g,out)]
        # Legacy 0.6.3 files have no PIN. Recover only one distinct source
        # whose axes, fixture register and actual workpiece agree with SRC.
        if len(sources)==1:
            src=sources[0]
            if same_frame(describe(setup,src,nx),describe(setup,out,nx)):
                import xc_setup_binding as sb
                a=sb.capture(part,nx,src.Tag)
                b=sb.capture(part,nx,out.Tag)
                if a['body']['tag']==b['body']['tag']:return src
        raise ValueError('原始基准与生成工序的坐标系无法唯一对应。'+MESSAGE)
    if len(mains)==1:return mains[0]
    roots=[g for g in groups if not any(t.Tag!=g.Tag and under(g,t) for t in groups)]
    if not mains and len(roots)==1:return roots[0]
    raise ValueError('工程有多套独立加工基准。'+MESSAGE)


def resolve(part,nx,setup=None,selected=None):
    setup=setup or part.CAMSetup
    groups=frames(setup)
    require(groups,'请先建立加工坐标系')
    if selected is None:
        selected=[]
        if len(groups)>1 and not attribute(part,nx) and not nx.Session.GetSession().IsBatch:
            import NXOpen.UF
            _,selected=nx.UF.UFSession.GetUFSession().UiOnt.AskSelectedNodes()
    return choose(part,nx,setup,groups,selected or ())


def ticket(part,g,desc):
    return json.dumps([int(part.Tag),int(g.Tag),str(g.Name),desc],ensure_ascii=False,separators=(',',':'),allow_nan=False)


def options(part,nx):
    setup=part.CAMSetup
    groups=frames(setup)
    try:active=choose(part,nx,setup,groups).Tag
    except (ValueError,nx.NXException):active=None
    rows=[]
    for g in groups:
        try:desc=describe(setup,g,nx)
        except (ValueError,nx.NXException):
            rows.append((g.Name+' · 无有效定义',''))
            continue
        label=('当前 · ' if active==g.Tag else '')+g.Name+' · X%.6g Y%.6g Z%.6g'%desc['origin']
        valid=standard(desc)
        label+=(' · 偏置 '+str(desc['offset']) if valid else ' · 非绝对 +Z，请用原生 MCS')
        rows.append((label,ticket(part,g,desc) if valid else ''))
    return rows


def confirm(part,nx,token):
    import xc_setup_binding as sb
    session=nx.Session.GetSession()
    require(part.Tag==session.Parts.Work.Tag==session.Parts.Display.Tag,'工作部件已变化')
    require(token,'请从列表选一套绝对 +Z 的加工基准')
    setup=part.CAMSetup
    try:tag=json.loads(token)[1]
    except (ValueError,IndexError,KeyError,TypeError):raise ValueError('请重新打开基准列表后选择。')
    groups=[g for g in frames(setup) if g.Tag==tag]
    require(len(groups)==1,'坐标系已变化。'+MESSAGE)
    g=groups[0]
    frame=describe(setup,g,nx)
    require(standard(frame) and ticket(part,g,frame)==token,'基准已变化，请重新选择。')
    sb.capture(part,nx,g.Tag)
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCTOOL 确认加工基准')
    try:remember(part,nx,g)
    except Exception:
        session.UndoToMark(mark,None);session.DeleteUndoMark(mark,None)
        raise
    return g.Name


def recalculate(part,nx):
    """Refresh only a coherent XC program. Do not transplant parameters or create CAM objects."""
    import WorkbenchLive as live,WorkbenchMaterial as material,xc_setup_binding as sb
    session=nx.Session.GetSession()
    require(part.Tag==session.Parts.Work.Tag==session.Parts.Display.Tag,'请先将目标零件设为显示及工作部件')
    setup=part.CAMSetup
    batch=output(setup,nx)
    require(batch,'未找到完整的 XCTOOL 工序组，请核对程序及几何视图')
    _,out,_,ops=batch
    from WorkbenchCurrent import require_parametric
    require_parametric(ops,nx)
    source=resolve(part,nx,setup)
    require(same_frame(describe(setup,source,nx),describe(setup,out,nx)),
            '当前基准与已有刀路不一致，未重算。请检查 SRC_MCS 和来源基准。')
    a=sb.capture(part,nx,source.Tag)
    b=sb.capture(part,nx,out.Tag)
    require(a['body']['tag']==b['body']['tag'],'现有工序的目标实体已变化，未重算')
    require(not a['blank'] or a['blank']==b['blank'],'已有刀路与来源毛坯不同，未重算')
    require(not a['clearance'] or a['clearance']==b['clearance'],'已有刀路与来源安全平面不同，未重算')
    owned={int(op.Tag) for op in ops}
    import WorkbenchRecut as rest
    def is_rest(op):
        return re.fullmatch(r'REST_\d+',op.Name) and op.GetStringAttribute('XC_P4_RULE')==rest.RULE
    require(all(is_rest(op) or re.fullmatch(r'(?:SRC_(?:STOCK|\d+(?:_\d+)*)|CV_\d+(?:_\d+)*)',op.Name) for op in ops),
            '程序组含其他名称的工序，未自动重算。请核对后使用工艺优化。')
    views=nx.CAM.CAMSetup.View
    def snapshot():
        _,entries=live.program(session,part,nx.CAM)
        ordered=[op for group,members,index,op in entries]
        require({op.Tag for op in ordered}=={op.Tag for op in setup.CAMOperationCollection},'工序清单不完整')
        return ordered,[(op.Tag,op.Name,op.GetParent(views.ProgramOrder).Tag,op.GetParent(views.Geometry).Tag,
                         op.GetParent(views.MachineTool).Tag,op.GetParent(views.MachineMethod).Tag,
                         None if op.Tag in owned else op.AskPathExists()) for op in ordered]
    ordered,before=snapshot()
    selected=[op for op in ordered if op.Tag in owned]
    require(len(selected)==len(ops) and len(owned)==len(ops),'已有工序顺序或数量异常，未重算')
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCTOOL 原位重算已有刀路')
    try:
        setup.GenerateToolPath(selected)
        require(part.Tag==session.Parts.Work.Tag==session.Parts.Display.Tag,'工作部件已变化')
        require(snapshot()[1]==before,'工序或关联发生变化')
        failed=[op.Name for op in selected if not material.valid_path(op)]
        require(not failed,'刀路无效或需重算 · '+', '.join(failed))
        remember(part,nx,source)
    except Exception as exc:
        session.UndoToMark(mark,None);session.DeleteUndoMark(mark,None)
        raise ValueError('本次重算已撤销 · '+str(exc)) from exc
    return source.Name,len(selected)


def verify_program_tools(part,nx):
    # An NX name/diameter match must never authorize a simulation cutter.
    for op in part.CAMSetup.CAMOperationCollection:
        tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        if tool and (tool.Name.startswith('XC_CATALOG_') or attribute(tool,nx,'XC_CATALOG_STATUS') or attribute(tool,nx,'XC_TOOL_SOURCE_ID').startswith('catalog:')):
            raise ValueError('含厂家目录刀具 '+tool.Name+'，未确认实物、装夹及伸出量，禁止输出 NC。')
        if tool and any(attribute(tool,nx,key) for key in ('XC_TEST_TOOL','XC_TEST_VENDOR')):
            raise ValueError('当前工程含模拟刀具 '+tool.Name+'，禁止输出 NC。请换用已核实刀具并重新验证。')


def simulation_scope(part,nx,ops,records):
    """Only attach an intact XC simulation program with explicit NX test-tool attributes."""
    batch=output(part.CAMSetup,nx)
    require(batch and {op.Tag for op in batch[3]}=={op.Tag for op in ops} and len(records)==len(ops),
            '有未匹配的刀具，无法作为独立模拟批次接入')
    tools=set()
    count=0
    for op,r in zip(ops,records):
        if (r['library_matches']==1 and r['diameter'] is not None and
                abs(r['diameter']-r['v9_diameter'])<1.e-6):continue
        tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        require(op.Tag==r['tag'] and tool.Tag==r['tool_tag'] and tool.Name.startswith('P4_TEST_')
                and r['library_matches']==0 and r['diameter'] and math.isfinite(r['diameter']) and r['diameter']>0
                and any(attribute(tool,nx,key) in ('simulation geometry only','reference geometry only')
                        for key in ('XC_TEST_TOOL','XC_TEST_VENDOR')),
                '刀具与当前刀库不符，未接入 · '+str(r.get('tool') or r['name']))
        count+=1
        tools.add(int(tool.Tag))
    require(count,'未找到明确标记的模拟刀具')
    return '仅供仿真 · %d 道工序使用 %d 把模拟刀具 · 禁止输出 NC'%(count,len(tools))
