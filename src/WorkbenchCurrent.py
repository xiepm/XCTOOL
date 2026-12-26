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
                (folder is None or Path(folder).resolve() in (directory,directory/'csv_full',directory/'current_full')))


def source_entries(result):
    csv=result.get('csv_frame',{})
    steps=[q for row in result['rows'] for stage in row['native']
           for q in stage['attempts'] if q.get('retained')]
    steps.extend(q for q in csv.get('steps',[]) if q.get('retained'))
    steps.extend(result.get('auxiliary',[]))
    if result.get('stock'):steps.append(result['stock'])
    steps.extend(q for q in result.get('repair',[]) if not q.get('error') and q.get('name') in result['operations'])
    return steps


def finish_allowances(result):
    # The IPW sampling offset can exceed a programmed finishing allowance.
    last={step['feature']:step for step in result.get('csv_frame',{}).get('steps',[])
          if step.get('retained') and 'feature' in step}
    for step in last.values():
        kind=step.get('source',{}).get('process_type')
        if kind not in ('13','503','106'):continue
        vals=step['actual']
        side=vals['side_stock']
        floor=0. if kind=='106' else vals['floor_stock']
        if side>1.e-6 or floor>1.e-6:
            from WorkbenchRegions import closes_allowance
            if closes_allowance(result,step):continue
            yield step['name'],'原表末道保留侧壁 %g、底部 %g mm，需精加工复核'%(side,floor)

def summarize(result):
    import WorkbenchRecut as rest
    csv=result.get('csv_frame',{})
    warnings={}
    for q in source_entries(result):
        g=q.get('gouge',{})
        diag=g.get('diagnostics',{})
        if not diag or not q.get('length') or not rest.valid(q):
            warnings[q['name']]=diag.get('codes') or ['需核查过切、刀柄或检查范围']
    for name,message in finish_allowances(result):
        warnings[name]=list(warnings.get(name,[]))+[message]
    raw=result.get(result.get('final_verification','original'),{})
    recut=result.get('planar_recut',{})
    return dict(warnings=warnings,recut=recut.get('reason','未执行补加工复核'),
                recut_count=result.get('retained_repair_count',0),
                pending=list(csv.get('failures',{})),
                scan={k:raw.get('residual',{}).get(k) for k in ('stock','missing','boundary_or_nonmanifold_edges')},
                unresolved=raw.get('motion',{}).get('unresolved'))


def replay_valid(name,record,body_tag):
    from WorkbenchP4Audit import _verified_entry
    try:
        return bool(record.get('original_clsf') and record.get('path_unchanged')
                    and record.get('part_tags')==[body_tag] and len(record.get('guard_tags',[]))==1
                    and set(record.get('allowances',{}))=={'PartStock','FloorStock','WallStock','CheckStock'}
                    and all(v==0. for v in record['allowances'].values())
                    and _verified_entry(name,record))
    except (KeyError,TypeError,ValueError):return False


def replay_current(part,nx,body,ops,result,folder,old_bodies):
    # The transient 3D replay never replaces a source operation or its NX status.
    import WorkbenchP4Recheck as qc
    import WorkbenchMaterial as mat
    setup=part.CAMSetup
    dest=folder/'current_full'
    dest.mkdir()
    expected=[op.Name for op in ops]
    require(len(set(expected))==len(ops),'生成工序名称重复，无法核对原始刀位')
    entries={q['name']:q for q in source_entries(result)}
    plates=[o for o in part.Bodies if int(o.Tag) not in old_bodies and
            o.IsSolidBody and o.Name=='XC_VIRTUAL_TEST_PLATE']
    def inventory():
        return ({int(o.Tag):o.Name for o in setup.CAMOperationCollection},
                {int(b.Tag) for b in part.Bodies})
    baseline=inventory()
    def export(op,path):
        setup.OutputClsf([op],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
        return qc.sha(path)
    records={}
    for op in ops:
        name=op.Name
        row=entries.get(name,{})
        check=dict(source=name,passed=False)
        if not row or len(plates)!=1 or 'QC_'+name in baseline[0].values():
            check['error']='缺少原工序或唯一测试底板，或检查名称已被使用'
        elif not mat.valid_path(op):check['error']='无可回放的刀路'
        else:
            seg=row.get('segment')
            guards=None if seg and seg['axis'][2]<=.999999 else plates
            if row.get('guard_tag'):
                guards=[b for b in part.Bodies if int(b.Tag)==row['guard_tag']]
                require(len(guards)==1,'方向底板缺失')
            original=row.get('clsf_sha256') or export(op,dest/(name+'_before.cls'))
            check=qc.check_import(part,nx,op,body,guards,dest,seg)
            require(inventory()==baseline,'临时检查体或工序未能恢复')
            require(mat.valid_path(op),'复查后刀路状态改变')
            after=export(op,dest/(name+'_after.cls'))
            check['original_clsf']=original
            check['after_sha256']=after
            check['path_unchanged']=after==original==check.get('source_sha256')
            if check.get('source_sha256'):
                require(after==check['source_sha256'],'复查前后刀位不符 · '+name)
        check['original_codes']=row.get('gouge',{}).get('diagnostics',{}).get('codes',[])
        check['transient_mesh']=bool(row.get('planar_trial'))
        check['verified']=replay_valid(name,check,body.Tag)
        records[name]=check
    proof=dict(scope='current_session_3d_replay',expected=expected,checks=records,
               reopened=False,production_release=False)
    report=dest/'checks.json'
    report.write_text(json.dumps(proof,ensure_ascii=False,indent=2,allow_nan=False),'utf8')
    return dict(transient=[k for k in expected if records[k]['transient_mesh']],
                passed=[k for k in expected if records[k]['verified']],
                pending=[k for k in expected if not records[k]['verified']],sha256=qc.sha(report))


MODE='当前工程生成'
def require(ok,message):
    if not ok:raise ValueError(message)


def scope(plan):
    import WorkbenchWhole as whole,WorkbenchPlanar as planes,WorkbenchP4Batch as jobs
    import WorkbenchIndexed as indexed
    if indexed.component(plan):return '多面参数化'
    if whole.eligible(plan):return '整件'
    if planes.preview(plan):return '平面'
    if (plan.get('process_lookup',{}).get('counts',{}).get('P4') or jobs.standalone(plan)):return '匹配工序'
    return ''


def generate(ctx,nx,root,*,batch_directory=None):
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
    import WorkbenchStrategy as strategy
    require(strategy.context(part,api.state)==plan['process_lookup'].get('context',{}),'机床、材料或装夹已变化，请重新匹配')
    require(not strategy.rear(api.state),'钢件反面仅允许在预钻毛坯副本验证')
    mode=scope(plan)
    require(mode,'尚未匹配到可生成的工序')
    whole=mode=='整件'
    planar=mode=='平面'
    routed=piece.route(plan) if whole else planes.project(plan) if planar else plan
    sig=jobs.signature(routed)
    csv=mode!='多面参数化' and ('frame_sha256' in sig or ('pending_sha256'in sig and not (planar or whole)))
    setup=part.CAMSetup
    visibility={int(b.Tag):bool(b.IsBlanked) for b in part.Bodies}
    original={int(o.Tag):(o.Name,o.AskPathExists()) for o in setup.CAMOperationCollection}
    require(not any(name.startswith(('SRC_','XC_SRC','CV_')) for name,_ in original.values()),
            '当前工程已有本组 SRC 工序，请先检查已有刀路，或用 NX 撤销上一批后重新生成')
    parent=Path(root)/'reports'/'Current'
    parent.mkdir(parents=True,exist_ok=True)
    if batch_directory is None:
        folder=Path(tempfile.mkdtemp(prefix='XC_',dir=parent))
    else:
        # Pre-allocated by the isolated PTP worker before NX starts. The
        # current process must be using its private metric and graphics DB.
        import WorkbenchP4Solid as solid
        folder=Path(batch_directory).resolve()
        require(s.IsBatch and folder.parent==parent.resolve() and folder.name=='XC_batch'
                and Path(part.FullPath).resolve()==folder/'P4_TEST.prt'
                and {q.name for q in folder.iterdir()}=={'P4_TEST.prt','solid_tools'},
                '需要全新的 NX 批次和独立零件副本')
        solid.paths(folder,nx)
    (folder/'plan.json').write_text(json.dumps(routed,ensure_ascii=False,allow_nan=False),'utf8')
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCTOOL 当前工程自动编程')
    try:
        require(_active.get() is None,'当前已有生成任务')
        token=_active.set((part.Tag,folder.resolve()))
        try:
            result,ops=source._generate(part,nx,routed,folder,csv_frames=csv,whole=whole,planar_only=planar)
            replay=replay_current(part,nx,ctx.body,ops,result,folder,visibility)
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
        if result.get('stock_error'):held.append('毛坯开粗 · '+str(result['stock_error']))
        held.extend('通孔未贯通 · '+v['feature_id'] for v in result.get('passages',[]) if not v['passed'])
        covered={v['feature_id'] for v in routed['process_lookup']['items'] if v['level']!='P5'}
        # P5 is retained in the source lookup. Resolve only an actually executed,
        # topology-proven side pocket after the independent full-body replay.
        for slot in result.get('regions',{}).get('reliefs',[]):
            if len(slot['tags'])!=9:continue
            matches=[ev for ev in result.get('auxiliary',[]) if ev.get('retained')
                     and ev.get('feature')==slot['feature'] and ev.get('face_tags')==slot['tags']
                     and ev.get('guard_tag') and ev['name'] in replay['passed']
                     and ev['name'] not in detail['warnings']]
            if len(matches)==1 and result.get('planar_recut',{}).get('status')=='clear':
                covered.add(slot['feature'])
        if result.get('regions') and result.get('planar_recut',{}).get('status')=='clear':
            import WorkbenchRegions as regions
            if (not detail['warnings'] and not held and replay['passed']==result['operations']
                    and not replay['pending'] and not replay['transient']
                    and any(e.get('retained') and e['name']=='REST_TOP'
                            and set(e['face_tags'])==set(result['regions']['top']) for e in result['auxiliary'])):
                covered.update(regions.slot_lands(routed))
        if result.get('multiside'):
            import WorkbenchMultiside as multi
            if result['multiside'].get('strategy'):
                covered.difference_update(i['feature_id'] for i in result['multiside']['items'])
            covered.update(multi.resolved(result,detail,replay))
        held.extend(v['feature_id'] for v in plan['process_lookup']['items'] if v['feature_id'] not in covered)
        import WorkbenchRimBores
        held.extend(WorkbenchRimBores.notes(plan))
        held=list(dict.fromkeys(held))
        info=dict(mode=mode,part_tag=int(part.Tag),replay=replay,operations=[o.Name for o in ops],held=held,**detail,
                  production_release=False,status='review',fixture=result['fixture'])
        source_binding=api.setup.get('setup_binding')
        if source_binding:
            import WorkbenchDatum as datum
            anchors=[g for g in datum.frames(setup) if g.Tag==source_binding['mcs_tag']]
            require(len(anchors)==1,'来源加工基准已失效')
            datum.remember(part,nx,anchors[0])
        if result.get('regions') or result.get('multiside') or (result.get('profile') and result.get('passages')):
            import WorkbenchFixedReport as fixed
            info['fixed_axis']=fixed.summarize(folder,routed,result,info)
            if result.get('multiside',{}).get('shell') and info['fixed_axis']['simulation_clear']:
                info['shell_faces']=len(set(result['multiside']['shell']))
        info['part_name']=str(part.Leaf)
        info['report_sha256']=write_report(folder,info)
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
    replay=info['replay']
    import WorkbenchMachine as machine
    conditions=ctx.plan['process_lookup'].get('context',{})
    if 'machine' in conditions:lines.insert(1,'模拟机床 · '+machine.title(conditions))
    if info.get('station_review'):
        groups=info['station_review']
        lines.append('模拟装夹 %d 次 · %d 个方向 · 复查 %d 道'%(len({g['station']for g in groups}),len(groups),sum(g['replayed']for g in groups)))
    if info.get('index_review'):
        groups=info['index_review']
        lines.append('模拟底板复查 · 首装 %d 项，翻面 %d 项 · 组内换刀 %d → %d 次'%(
            sum(g['replayed'] for g in groups if g['plate'][2]>0),sum(g['replayed'] for g in groups if g['plate'][2]<0),
            sum(g['changes_before'] for g in groups),sum(g['changes_after'] for g in groups)))
    lines.append('独立三维复查 %d/%d 道通过 · 保留原工序诊断'%(len(replay['passed']),len(info['operations'])))
    if replay['transient']:lines.append('临时网格检查 %d 道，已恢复网格，重开状态需另查。'%len(replay['transient']))
    if replay['pending']:lines.append('三维复查未通过 · '+', '.join(replay['pending']))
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
    lines.append('原始偏移探测 · 残料 %s，疑似缺料 %s，网格异常边 %s'%tuple(
        '未查' if v is None else v for v in scan.values()))
    opposed=info.get('opposed_summary')
    if info['held']:
        lines[0]+= (' · %d 项待整件复核' if opposed else ' · 另有 %d 项未完整执行')%len(info['held'])
        if len(info['held'])<=4:lines.append('有未完整执行的工艺 · '+', '.join(info['held']))
        lines.append('分区与核验详情见本批检查报告。' if opposed else '未执行项目及装夹方向见本批检查报告。')
    if info.get('fixed_axis'):
        import WorkbenchFixedReport as fixed
        c=info['fixed_axis']
        lines[0]+=' · '+('仿真检查通过' if c['simulation_clear'] else '待复核')
        lines[1]='工作台 → 特征与工艺 → 显示本批刀路。请检查后自行保存。'
        metrics=fixed.lines(c)
        if opposed:
            headline=[v for v in metrics if v.startswith(('近邻边界','边界复核','NX 预计','局部边界'))]
            lines[2:2]=headline
            metrics=[v for v in metrics if v not in headline]
        lines.extend(metrics)
    if (ctx.plan.get('face_review') or {}).get('coverage'):
        from WorkbenchFeatureMap import completion
        lines[2:2]=opposed or completion(ctx.plan,info['held'],info.get('shell_faces',0))
    catalog=active_catalog(folder)
    for t in catalog:
        if t['inventory']=='CUSTOM_UNVERIFIED':lines.insert(2,'定制包络试算 · '+t['name']+' · 未核实实物、导向与冷却，禁止上机')
    if catalog:lines.append('补充刀具 · '+'、'.join(t['name'] for t in catalog)+' · 实物待核')
    return lines+['点“查看本批检查报告”核对逐道结果。含模拟装夹，未放行。','回执 · '+str(folder/'current.json')]


def active_catalog(folder):
    record=folder/'stages.json'
    if not record.is_file():return []
    data=json.loads(record.read_bytes())
    used={q.get('tool') for q in source_entries(data)}
    return [i['catalog'] for i in data['tools'] if i.get('catalog') and i.get('source_id') in used]


def write_report(folder,info):
    import hashlib
    from html import escape
    from datetime import datetime
    replay=info['replay']
    raw=(folder/'current_full'/'checks.json').read_bytes()
    require(hashlib.sha256(raw).hexdigest()==replay['sha256'],'检查记录发生变化')
    data=json.loads(raw)
    import WorkbenchStrategy as strategy
    plan_file=folder/'plan.json'
    import xc_nx_bore_groups as directional
    saved_plan=json.loads(plan_file.read_bytes()) if plan_file.is_file() else {}
    lookup=saved_plan.get('process_lookup')
    review=directional.html(lookup or {})
    import WorkbenchAccess as access
    executed=json.loads((folder/'stages.json').read_bytes()) if (folder/'stages.json').is_file() else {}
    indexed_job=executed.get('multiside',{}).get('strategy')
    if indexed_job:
        import WorkbenchIndexed as indexed
        info['station_review'],review=indexed.station_report(executed,data['checks'])
        if indexed_job=='opposed':
            from WorkbenchFeatureMap import opposed_completion
            info['opposed_summary']=opposed_completion(executed['multiside'])
    elif any(it.get('indexing') for it in (lookup or {}).get('items',[])):
        state=json.loads((folder/'stages.json').read_bytes())
        info['index_review']=access.audit(lookup,state,data['checks'])
        review=access.html(lookup,info['index_review'])+review
    elif lookup and access.preview(lookup):
        review='<p>'+escape(access.preview(lookup)[0][1])+'</p>'+review
    needs=[] if indexed_job else access.reorient(lookup)
    if needs:
        review='<section><b>当前机床和装夹未覆盖的方向</b>'+''.join(
            '<p>'+escape(label+'　'+text)+'</p>' for label,text in needs)+'</section>'+review
    if (saved_plan.get('face_review') or {}).get('coverage'):
        import WorkbenchFeatureMap as fmap
        review=fmap.html(saved_plan,json.loads((folder/'stages.json').read_bytes()),info)+review
    held=escape('、'.join(info['held']) or '本次未记录')
    if len(info['held'])>4:
        held='<details><summary>%d 项未完整执行或待整件复核，展开查看编号</summary>%s</details>'%(len(info['held']),held)
    comparison=review+(strategy.html(lookup or {}) if plan_file.is_file() else '')
    require(data['expected']==info['operations'],'检查记录工序不一致')
    extra=''
    catalog=active_catalog(folder)
    if catalog:
        parts=[]
        for t in catalog:
            dims=t['dimensions_mm']
            desc='刀径 %g　刃长或刃宽 %g　总长 %g　柄径 %g　试算伸出 %g'%(dims['D'],dims['FL'],dims['L'],t['shank'],t['stickout'])
            if t.get('inventory')=='CUSTOM_UNVERIFIED':desc=desc.replace('刃长或刃宽','刀头与管身包络长度')
            parts.append('<tr><td>'+escape(t['name'])+'</td><td>'+desc+'</td></tr>')
        extra='<section><b>补充刀具（mm）</b><p>NX 尺寸已经回读。CUSTOM 为定制几何包络，未核实实物。库存、夹持和切削参数待核。沉孔刀尖按外包圆柱作干涉检查。</p><table>'+''.join(parts)+'</table></section>'
    rows=[]
    axes={s['name']:s['axis'] for s in info.get('fixed_axis',{}).get('steps',[])}
    guards={n:('首装' if tuple(g['plate'])==access.Z else '翻面')+' · '+access.axis_label(g['axis'])
            for g in info.get('index_review',[]) for n in g['operations']}
    guards.update({n:'装夹 %d · %s'%(g['station'],access.axis_label(g['axis']))
                   for g in info.get('station_review',[]) for n in g['operations']})
    for name in info['operations']:
        q=data['checks'][name]
        g=q.get('gouge',{})
        status=info['warnings'].get(name,[])
        transient=name in replay['transient']
        label=('特征框创建失败' if 'FEATURE_BOX_FAILED' in status else
               '退化三角面' if 'DEGENERATE_TRIANGLES' in status else
               '待核查' if status else '临时网格检查' if transient else '未见诊断')
        result='通过' if name in replay['passed'] and q['verified'] else '未通过'
        axis=(q.get('cycle') or {}).get('axis')
        guard='方向底板' if axis and axis[2]<=.999999 else '测试底板'
        if name in axes:guard=axes[name]+' 模拟底板'
        if name in guards:guard=guards[name]
        cells=[name,label,result,'一致' if q.get('path_unchanged') and q.get('matched') else '待查',
               g.get('gouges','未查'),g.get('holder_collisions','未查'),guard]
        css='err' if result!='通过' else 'review' if status else ''
        rows.append('<tr class="'+css+'">'+''.join('<td>'+escape(str(x))+'</td>' for x in cells)+'</tr>')
    scan=info['scan']
    num=lambda x:'未查' if x is None else str(x)
    summary='　'.join(label+' '+num(scan[key]) for label,key in
                    [('残料点','stock'),('疑似缺料点','missing'),('IPW 异常边','boundary_or_nonmanifold_edges')])
    motion='刀位分析未见未决项' if info['unresolved']==[] else '刀位分析仍有未决项'
    import WorkbenchFixedReport as fixed
    detail=fixed.html(info.get('fixed_axis'))
    text=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>XCTOOL · 本批检查报告</title>
<style>
body{{margin:0;background:#f0f4f7;color:#153348;font:16px/1.65 "Microsoft YaHei",sans-serif}}
main{{max-width:1050px;margin:auto;padding:28px}}header{{background:#103d61;color:white;padding:24px}}
h1{{margin:5px 0 10px;font-size:25px}}section{{background:white;padding:18px 22px;margin-top:16px;overflow:auto}}
table{{width:100%;text-align:left;border-collapse:collapse;white-space:nowrap}}
th,td{{border-bottom:1px solid #dae4eb;padding:8px 12px}}th{{background:#e5edf5}}td:first-child{{font-family:Consolas,monospace}}
.review{{background:#fff3d6}}.err{{background:#ffe3df}}a{{color:#0561a1}}p{{overflow-wrap:anywhere}}
</style><main><header>XCTOOL 0.9.3　/　当前工程 · {escape(info['mode'])}　/　{datetime.now():%Y-%m-%d %H:%M}
<h1>{escape(info['part_name'])}　·　独立三维复查 {len(replay['passed'])} / {len(info['operations'])} 道通过</h1>
原工序待复核 {len(info['warnings'])} 道　·　临时网格检查 {len(replay['transient'])} 道　·　未作生产放行</header>
{detail}<section><b>原始偏移探测</b>　{escape(summary)}
<p>{motion}。补加工 {info['recut_count']} 道，{escape(info['recut'])}。未完整执行的特征　{held}</p>
这是生成时的快照。原工序列保留 NX 诊断。独立复查在本次会话导出刀位，展开支持的钻孔循环，使用原刀具、加工坐标系、工件和模拟底板做零余量检查。临时网格会恢复。尚未验证保存重开、实际装夹、控制器循环和机床运动。修改或撤销后本报告仅供追溯。</section>
{comparison}{extra}<section><table><tr><th>工序</th><th>原工序</th><th>独立复查</th><th>刀位回读</th><th>复查过切</th><th>刀柄碰撞</th><th>模拟检查体</th></tr>
{''.join(rows)}</table></section><section><a href="current.json">本批摘要</a>　<a href="current_full/checks.json">逐道复查</a>　<a href="stages.json">原始诊断</a>　<a href="plan.json">匹配计划</a></section></main></html>"""
    path=folder/'report.html'
    path.write_text(text,encoding='utf8')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def report_file(state,root):
    import hashlib
    event=state.get('xc_last_execution') or {}
    require(event.get('mode')=='current_part','请先在当前工程完成一次自动编程。副本任务请打开其进度页。')
    folder=Path(event['directory']).resolve()
    base=(Path(root)/'reports'/'Current').resolve()
    require(folder.parent==base and folder.name.startswith('XC_'),'本批报告不在当前安装目录')
    path=folder/'report.html'
    require(path.is_file() and path.resolve()==path and
            hashlib.sha256(path.read_bytes()).hexdigest()==event['result'].get('report_sha256'),
            '本批报告不存在或已改变，请核对原始回执')
    return path

def inspection_action(action,part,session,state,root):
    """Only use live CAM operations still bound to this batch. Never regenerate."""
    from WorkbenchMaterial import valid_path
    folder=report_file(state,root).parent
    info=state['xc_last_execution']['result']
    require(part and session.Parts.Display and part.Tag==session.Parts.Display.Tag==info['part_tag']
            and str(part.Leaf)==info['part_name'],'请切回生成时的工作部件，重开后请在导航器查看')
    records=json.loads((folder/'stages.json').read_bytes())
    entries={q['name']:q for q in source_entries(records)}
    expected=info['operations']
    ops=[v for v in part.CAMSetup.CAMOperationCollection if v.Name in expected]
    indexed={op.Name:op for op in ops}
    require(len(indexed)==len(ops)==len(expected) and set(indexed)==set(expected) and
            all(valid_path(op) and op.Name in entries and
                abs(op.GetToolpathCuttingLength()-entries[op.Name]['length'])<.0001 for op in ops),
            '当前刀路状态或长度已变，请重新检查')
    if action=='show_current':
        for name in expected:session.CAMSession.PathDisplay.ShowToolPath(indexed[name])
        return ['已显示本批 %d 道刀路 · 可在程序顺序中点选单道回放'%len(ops)]
    raw=records[records.get('final_verification','original')]
    require(raw.get('residual',{}).get('faces'),'本批无有效材料对照，请查看报告')
    faces={int(f.Tag):f for b in part.Bodies if not b.IsBlanked for f in b.GetFaces()}
    scans=[raw['residual']]
    fine=folder/records.get('final_verification','original')/'fine.json'
    if fine.is_file():scans.append(json.loads(fine.read_bytes()))
    require(all(set(map(int,s['faces']))<=set(faces) and s['mesh_sha256']==raw['mesh']['file_sha256']
                for s in scans),'面集合或 IPW 已变化，请重新复核')
    tags={int(k) for s in scans for k,q in s['faces'].items() if q['stock'] or q['missing']}
    for f in faces.values():f.Unhighlight()
    for tag in tags:faces[tag].Highlight()
    return ['生成时的材料采样 · '+('已标出 %d 个残料或疑似缺料面'%len(tags) if tags else
             '未检出残料或疑似缺料点。可点“显示本批刀路”查看轨迹。')]


def require_parametric(ops,nx):
    for op in ops:
        if (op.HasUserAttribute('XC_SOURCE',nx.NXObject.AttributeType.String,-1)
                and op.GetStringUserAttribute('XC_SOURCE',-1)=='XCTOOL fixed-axis CLSF'):
            raise ValueError('本批含固定轴导入刀轨。请保留原刀路，在干净副本中用星标重新编程。')
