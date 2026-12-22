"""Generate native operations in the work part. No save, close or part swap."""
import json,tempfile
from pathlib import Path
from contextvars import ContextVar

# Only the current-part command may use the reviewed CSV builders interactively.
# The other batch-only entry points still reject a live work part.
_active=ContextVar('xc_current_cam',default=None)


def allowed(nx,part=None,folder=None):
    session=nx.Session.GetSession()
    if session.IsBatch:return True
    token=_active.get()
    if not token:return False
    tag,directory=token
    return bool(session.Parts.Work and session.Parts.Display and
                session.Parts.Work.Tag==session.Parts.Display.Tag==tag and
                (part is None or part.Tag==tag) and
                (folder is None or Path(folder).resolve() in (directory,directory/'csv_full')))


def summarize(result):
    import WorkbenchRecut as rest
    csv=result.get('csv_frame',{})
    steps=[q for row in result['rows'] for stage in row['native']
           for q in stage['attempts'] if q.get('retained')]
    steps.extend(q for q in csv.get('steps',[]) if q.get('retained'))
    if result.get('stock'):steps.append(result['stock'])
    warnings={}
    for q in steps:
        g=q.get('gouge',{})
        diag=g.get('diagnostics',{})
        if not diag or not rest.valid(q):
            warnings[q['name']]=diag.get('codes') or ['需核查过切、刀柄或检查范围']
    raw=result.get(result.get('final_verification','original'),{})
    recut=result.get('planar_recut',{})
    return dict(warnings=warnings,recut=recut.get('reason','未执行补加工复核'),
                recut_count=result.get('retained_repair_count',0),
                pending=list(csv.get('failures',{})),
                scan={k:raw.get('residual',{}).get(k) for k in ('stock','missing','boundary_or_nonmanifold_edges')},
                unresolved=raw.get('motion',{}).get('unresolved'))


MODE='当前工程生成'
def require(ok,message):
    if not ok:raise ValueError(message)


def scope(plan):
    import WorkbenchWhole as whole,WorkbenchPlanar as planes,WorkbenchP4Batch as jobs
    if whole.eligible(plan):return '整件'
    if planes.preview(plan):return '平面'
    if (plan.get('process_lookup',{}).get('counts',{}).get('P4') or jobs.standalone(plan)):return '匹配工序'
    return ''


def generate(ctx,nx,root):
    import WorkbenchAutoCam as auto,WorkbenchOriginal as source,WorkbenchP4Batch as jobs
    import WorkbenchWhole as piece,WorkbenchPlanar as planes
    import WorkbenchFaces as faces
    s=nx.Session.GetSession()
    part=ctx.part
    plan=ctx.plan
    require(not ctx.executed and not getattr(ctx,'p4_job',None),'请勿重复生成')
    require(part.Tag==s.Parts.Work.Tag==s.Parts.Display.Tag and plan['analysis']['part_tag']==part.Tag,
            '工作部件发生变化，请重新匹配')
    require(ctx.check_body(ctx.body)==plan['analysis']['body_tag'],'零件几何发生变化，请重新匹配')
    api=ctx.api
    require(api.p4_config is not None and not api.holders,'请先核实工艺和刀柄绑定，不能替换已有刀柄')
    require(auto.resources(api.c,api.state)==api.bound and auto.setup_values(part,nx)==api.setup and
            api.threads==api.thread_resolver(),'资源、加工坐标、毛坯或螺纹发生变化，请重新匹配')
    require(plan['workbench_binding']['resources']==api.bound,'模板或刀库不一致')
    mode=scope(plan)
    require(mode,'尚未匹配到可生成的工序')
    whole=mode=='整件'
    planar=mode=='平面'
    routed=piece.route(plan) if whole else planes.project(plan) if planar else plan
    sig=jobs.signature(routed)
    csv='frame_sha256' in sig or ('pending_sha256'in sig and not (planar or whole))
    setup=part.CAMSetup
    visibility={int(b.Tag):bool(b.IsBlanked) for b in part.Bodies}
    original={int(o.Tag):(o.Name,o.AskPathExists()) for o in setup.CAMOperationCollection}
    require(not any(name.startswith(('SRC_','XC_SRC','CV_')) for name,_ in original.values()),
            '当前工程已有本组 SRC 工序，请先检查已有刀路，或用 NX 撤销上一批后重新生成')
    parent=Path(root)/'reports'/'Current'
    parent.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='XC_',dir=parent))
    (folder/'plan.json').write_text(json.dumps(routed,ensure_ascii=False,allow_nan=False),'utf8')
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCTOOL 当前工程自动编程')
    try:
        require(_active.get() is None,'当前已有生成任务')
        token=_active.set((part.Tag,folder.resolve()))
        try:
            result,ops=source._generate(part,nx,routed,folder,csv_frames=csv,whole=whole,planar_only=planar)
        finally:_active.reset(token)
        require(s.Parts.Work.Tag==part.Tag==s.Parts.Display.Tag,'生成时工作部件发生变化')
        # NX may display an auxiliary blank or a derived verification body.
        # Retain CAM associations, restoring only the original model's visibility.
        for b in part.Bodies:
            blanked=visibility.get(int(b.Tag),True)
            if b.IsBlanked!=blanked:
                b.Blank() if blanked else b.Unblank()
        actual={int(o.Tag):o for o in setup.CAMOperationCollection}
        retained={int(op.Tag) for op in ops}
        require(retained and len(retained)==len(ops) and set(actual)-set(original)==retained,
                '工序回读与生成记录不符，请检查模板及刀具')
        require(all(tag in actual and (actual[tag].Name,actual[tag].AskPathExists())==v for tag,v in original.items()),
                '已有工序发生变化')
        require(all(actual[tag].AskPathExists() for tag in retained),'当前批次有未生成刀路的工序')
        held=[q['feature_id']for q in result['rows'] if q.get('status')!='PATH']
        detail=summarize(result)
        held.extend(detail['pending'])
        covered={v['feature_id'] for v in routed['process_lookup']['items'] if v['level']!='P5'}
        held.extend(v['feature_id'] for v in plan['process_lookup']['items'] if v['feature_id'] not in covered)
        held=list(dict.fromkeys(held))
        info=dict(mode=mode,part_tag=int(part.Tag),operations=[o.Name for o in ops],held=held,**detail,
                  production_release=False,status='review',fixture=result['fixture'])
        (folder/'current.json').write_text(json.dumps(info,ensure_ascii=False,indent=2),'utf8')
    except Exception as exc:
        faces.rollback(s,mark)
        require({int(o.Tag) for o in setup.CAMOperationCollection}==set(original),'回退后工序变化，请立即检查工程')
        raise ValueError('本次生成已回退 · '+str(exc)) from exc
    ctx.executed=True
    ctx.current_job=(folder,info)
    return info


def finish(ctx,nx):
    folder,info=ctx.current_job
    part=ctx.part
    require(nx.Session.GetSession().Parts.Work.Tag==part.Tag,'请切回生成工序的工作部件')
    present={o.Name for o in part.CAMSetup.CAMOperationCollection if o.AskPathExists()}
    require(set(info['operations'])<=present,'窗口关闭后未读到本批全部刀路，请核对 NX 工序导航器')
    if not nx.Session.GetSession().IsBatch:
        try:
            import NXOpen.UF
            uf=nx.UF.UFSession.GetUFSession()
            uf.UiOnt.SwitchView(uf.UiOnt.TreeMode.ORDER)
            uf.UiOnt.Refresh()
            uf.UiOnt.ExpandView()
            nx.Session.GetSession().CAMSession.SetMcsDisplay(True)
        except Exception:pass
    lines=['已在当前工程生成 %d 道有刀路的工序 · %s范围'%(len(info['operations']),info['mode']),
           '在工序导航器 → 程序顺序查看。检查后保存，或用 NX 撤销。']
    if info['warnings']:
        lines[0]+=' · %d 道待复核'%len(info['warnings'])
        kinds={}
        for name,codes in info['warnings'].items():
            label=('特征框创建失败' if 'FEATURE_BOX_FAILED' in codes else
                   '退化三角面' if 'DEGENERATE_TRIANGLES' in codes else '检查结果待核实')
            kinds.setdefault(label,[]).append(name)
        for label,names in kinds.items():lines.append('%s %d 道 · %s'%(label,len(names),', '.join(names)))
    lines.append('补加工 %d 道 · %s'%(info['recut_count'],info['recut']))
    if info['unresolved'] is None or info['unresolved']:lines.append('刀位或干涉复核未完成，请查看明细。')
    scan=info['scan']
    lines.append('初检采样 · 残料 %s，疑似缺料 %s，网格异常边 %s'%tuple(
        '未查' if v is None else v for v in scan.values()))
    if info['held']:lines.append('有未完整执行的工艺 · '+', '.join(info['held']))
    return lines+['含模拟刀具及隐藏测试底板，未作实机放行。请检查过切、残料和干涉。','回执 · '+str(folder/'current.json')]
