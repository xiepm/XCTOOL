"""Generate native operations in the work part. No save, close or part swap."""
import json,tempfile
import WorkbenchProcess as process
import WorkbenchStations as stations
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


def verify_drilling_probes(folder,result,plan):
    """Missing PTP probe evidence is reviewable, never a passing check."""
    import WorkbenchRecut as rest
    try:
        final=result['final_verification']
        scan=result[final]['residual']
        fine=rest.fine(folder,final,scan)
        faces={str(f['tag']) for f in plan['analysis']['faces']}
        if (not faces or scan['offset_mm']!=.18 or set(scan['faces'])!=faces or
            any(not item['count'] for item in scan['faces'].values()) or
            scan['mesh_sha256']!=result[final]['mesh']['file_sha256']):
            return ['孔加工双档材料复查的表面、网格或测点不完整']
        for item in (scan,fine):
            if any(item[k]!=0 for k in ('stock','missing','boundary_or_nonmanifold_edges')):
                return ['孔加工 %g mm 材料探测存在偏差，需复核'%item['offset_mm']]
        return []
    except (OSError,ValueError,TypeError,KeyError):
        return ['孔加工双档材料复查缺少有效数据']


def net_blind_chains(plan):
    """A rear-side table can include a complete tip-drilling sequence on net stock."""
    import WorkbenchCsvBores as bores,WorkbenchCsvBlind as blind,WorkbenchRegionPlan as schedule
    try:
        rows=bores.sequence(plan['process_lookup'])
        return bool(rows and 'prebore' not in plan['workbench_binding'] and blind.scope(plan)
                    and schedule.three_step_drilling(rows) and all(blind.active(row) for row in rows)
                    and bores.independent(plan) and bores.confirm(plan))
    except (KeyError,TypeError,IndexError,ValueError,AttributeError,ArithmeticError,OSError):
        return False


def verify_hole_chain(folder,result,plan):
    """Apply matching checks to the saved-copy worker and current route."""
    import WorkbenchRegionPlan as schedule,WorkbenchCsvBoreMill as bm
    rows=[item for item in (plan.get('process_lookup') or {}).get('items',()) if item.get('state')=='csv']
    frame=result.get('csv_frame') or {}
    steps=frame.get('steps') or []
    # Identify the original block independently of mutable review labels.
    if (any(bm.group(r) or any(bm.row(a) for a in r.get('stages',())) for r in rows)
            or any(bm.row(step.get('source') or {}) for step in steps)):
        if (result.get('rows') or not rows or not all(bm.enabled(r) for r in rows)
                or len(steps)!=5*len(rows) or frame.get('planned')!=len(steps)
                or not schedule.bore_milling(plan) or not result.get('prepath_sha256')):
            return ['盲孔铣削链缺少五道工序的预检证据']
        import WorkbenchBoreCheck as bore_check
        return (verify_drilling_probes(folder,result,plan)+
                bore_check.verify(folder,result,plan))
    import WorkbenchBoreFinish as finish
    if finish.scope(plan) or any(e.get('name')=='REST_BORE_01' for e in result.get('auxiliary',())):
        try:finish.verify(folder,result,plan)
        except (ValueError,OSError,KeyError,IndexError,TypeError,ArithmeticError,AttributeError) as exc:
            return ['孔侧精修证据不完整 · '+str(exc)]
        return verify_drilling_probes(folder,result,plan)
    if not frame or result.get('rows'):return []
    if result.get('prepath_sha256') and schedule.three_step_drilling(rows):
        return verify_drilling_probes(folder,result,plan)
    return []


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


def _site_snapshot(api,selected):
    """Read mounts independently of CAM attributes, before and after generation."""
    from copy import deepcopy
    import WorkbenchToolFit as fit
    reader=api.mount_reader
    require(callable(reader),'缺少独立现场实物回读，不能生成实刀工序')
    return deepcopy(fit.measured_mounts(reader(),selected))


def _same_part(api):
    part,nx=api.part,api.nx
    s=nx.Session.GetSession()
    require(part.Tag==s.Parts.Work.Tag==s.Parts.Display.Tag and part.PartUnits==nx.BasePart.Units.Millimeters,
            '实刀回读需要同一公制工作部件')
    return s


def verify_mounted(api,plan,ops,created,*,before_mounts=None,reopened=None):
    """Check committed operations against independent site, source, UF and holder readbacks."""
    import WorkbenchToolFit as fit,WorkbenchToolAudit as audit,WorkbenchXctool as xc
    import MosmNative as native
    import WorkbenchMountedContext as context
    review=api.review
    if reopened is not None:
        from WorkbenchMountedContext import Batch
        require(isinstance(reopened,Batch) and reopened.plan is plan and reopened.tools is created
                and reopened.site is before_mounts,'重开回读与原验证不符')
    require(review is not None and (review.preview is not None or reopened is not None),'实刀回读缺少已核预览')
    api._unchanged()
    _same_part(api)
    screen=review.screen if reopened is None else reopened.screen
    if screen is not None:
        screen.verify_plan(plan)
        extras=context.additional(plan,screen)
        selected=context.selected_tools(screen,extras)
        if extras:
            keys=context.sequence(plan,screen,extras,[process.identity(o) for o in ops])
        else:keys=[(u.key,None) for u in screen.tool_schedule]
        ordered=[screen.operations[k] for k,_ in keys]
        auxiliary=[step for _,step in keys]
    else:
        require(review.fit is not None and vars(review.fit)==review.evidence,'独立实刀证据已变化')
        ordered=[review.fit]
        selected={review.fit.operation['tool_id']:review.fit}
        auxiliary=[None]
    require(ordered and len(ordered)==len(ops) and len({int(op.Tag) for op in ops})==len(ops),
            '实际工序数与实刀排程不符')
    mounts=_site_snapshot(api,selected)
    if before_mounts is not None:require(before_mounts==mounts,'生成前后实物回读已变化')
    tools=fit.built_tools(created,mounts)
    part,nx=api.part,api.nx
    uf=nx.UF.UFSession.GetUFSession()
    _,index=xc.inventory(api.c,api.state)
    require(Path(index.library_path).resolve()==Path(api.bound['tool_library']['path']).resolve(),
            '原生回读刀库与预览不符')
    library=fit.Index(api.bound['tool_library']).lib
    observed=native.inspect(ops,nx.CAM,uf,index)
    require(len(observed)==len(ops),'缺少原生逐道回读')
    cache={}
    records=[]
    used={}
    previous=None
    for op,checked,row,step in zip(ops,ordered,observed,auxiliary,strict=True):
        uid=checked.operation['tool_id']
        mount=mounts[uid]
        saved=tools[uid]
        item=library.read_source(uid)
        review._check_assembly(api,uid,checked)
        assembly=checked.assemblies[uid]['plan']
        require(not checked.reasons(item),'装配或工况复核失败')
        tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        require(used.setdefault(uid,int(tool.Tag))==int(tool.Tag) and len(set(used.values()))==len(used),
                '同一实物关联了不同父刀或同一父刀串用')
        require(row['valid'] is True and row['tag']==int(op.Tag) and op.OwningPart.Tag==part.Tag
                and row['tool_tag']==int(tool.Tag) and (reopened is not None or int(tool.Tag)==saved['tag'])
                and row['tool']==tool.Name==saved['name']
                and tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)==uid
                and type(row.get('library_matches')) is int and row['library_matches']==1
                and not row.get('library_match_error')
                and row.get('library_match',{}).get('basis')=='original_source_fields'
                and row['library_match'].get('source_id')==uid and not fit._test_only(row)
                and not fit._test_only(row['library_match'])
                and row['library_match'].get('physical_tool_verified',True) is True
                and all(fit._number(row['library_match'].get(k)) and row['library_match'][k]==mount['diameter']
                        for k in ('source_diameter_mm','effective_diameter_mm')),
                '工序绑定或原库身份回读失败')
        dims=audit.inspect(part,nx,tool,item,mount['number'],assembly)
        require(dims['selected_id']==uid and dims['holder']==mount['holder']
                and dims['holder_readback']==saved['assembly']['holder']
                and fit._holder_matches(fit._holder_profile(assembly),dims['holder_readback'])
                and dims['flute']==mount['flute'] and dims['diameter']==mount['diameter']==row['diameter'],
                '生成后刀具尺寸、刀柄或装配回读不符')
        regs=dict(T=dims['number'],H=dims['length_register'],D=dims['radius_register'])
        require(row['number_enabled'] is True and all(type(n) is int and n==mount['number'] for n in regs.values())
                and all(row.get(k)==regs and all(type(n) is int for n in row[k].values())
                        for k in ('registers','operation_registers')),'工序与实物 T/H/D 不符')
        # Missing or inactive inherited values are unresolved. Never substitute the source card.
        actual=process.snapshot(part,nx,op,uf,cache,dict(tools=created),plan,{})['record']
        require(row.get('parameters',{}).get('spindle_rpm')==checked.operation['rpm'],
                '工序来源、单位、转速或子型待核')
        context.check_conditions(actual,checked,process.identity(op),step)
        for k in ('stickout','reach','tool_rpm_max','ramp_max'):
            if k in actual:
                require(fit._number(actual[k]) and actual[k]==checked.machine['tools'][uid].get(k),
                        '原生刀具属性与现场装配冲突 '+k)
        if step is not None:
            context.native_source(op,step,screen)
        elif screen is not None:
            def read(key):return op.GetStringUserAttribute('XC_CSV_'+key,-1)
            use=screen.tool_schedule[len(records)]
            if use.process_type=='303':
                require(previous is not None and screen.tool_schedule[len(records)-1].key[:2]==use.key[:2],
                        '清角未找到同区域原表前序')
                context.reference_tool(api,op,previous)
            require(read('TOOL')==uid and read('TEMPLATE')==use.native_sha256
                    and read('LINE')==str(use.key[2]),'原表工序绑定刀具、模板或行号冲突')
            records.append(dict(row,feature_id=read('FEATURE'),csv_sha256=read('TABLE'),line=int(read('LINE')),
                      row_sha256=read('HASH'),subtype=actual['subtype'],selected_id=dims['selected_id'],
                      reference=mount['reference'],asset_id=mount['asset_id'],holder=dims['holder'],
                      holder_readback=dims['holder_readback'],stickout=mount['stickout'],reach=mount['reach']))
            previous=op
    if screen is not None:
        screen.verify_readbacks(plan,records)
        if extras:context.verify_reserved(api,selected,mounts,tools,used,library,reopened is not None)
    api._unchanged()
    _same_part(api)


def _protected_mounts(api,existing,uid):
    """The automatic backend creates new tools only. Preserve the original mounted identities."""
    import WorkbenchHolders as holders
    result={}
    setup=api.part.CAMSetup
    for tool in setup.CAMGroupCollection:
        tag=int(tool.Tag)
        if tag not in existing or not isinstance(tool,api.nx.CAM.Tool):continue
        key=holders.source_id(tool)
        require(key not in (uid if isinstance(uid,set) else {uid}),'已有同源刀具，禁止重复建刀或替换已有装配')
        readback=None
        if key in api.holders:
            binding=api.holders[key]
            plan=holders.validate_binding(binding)
            builder=holders.builder_for(tool,setup,binding)
            try:readback=holders.assembly.readback_native(builder,plan,part_units='mm',tolerance=.0001)
            finally:builder.Destroy()
            require(readback['builder_readback_matches'] and readback['plan_sha256']==plan['plan_sha256'],
                    '已有装配回读不符')
        result[tag]=key,readback
    require(result.keys()==existing,'原工程已有刀具范围不符')
    return result


def _unused_context_tool(api,result,existing,fresh,protected,*,number=None):
    """Identify the backend's dedicated setup tool. It must be new, unbound and unused."""
    import WorkbenchHolders as holders
    cfg=result['config']
    name=cfg['name_prefix']+'_TOOL'
    record,=[v for v in result['created'] if v['name']==name]
    tag=record['tag']
    n=api.review.context_number if number is None else number
    require(type(tag) is int and tag>0 and tag not in protected and record['kind']=='MILL'
            and not record.get('source_id') and type(n) is int and n>0,'上下文刀具创建记录不符')
    live,=[v for v in fresh if v['tag']==tag]
    regs=live['registers']
    require(live['name']==name and regs==dict(T=n,H=n,D=n) and all(type(v) is int for v in regs.values()),
            '上下文刀具占号不符')
    numbers={v for r in existing for v in r['registers'].values()}
    require(n not in numbers and result['automatic_tool_number_allocation']['existing']==sorted(numbers|{n}),
            '上下文或原有刀号与原生分配回读不符')
    fields=result['context_readback']['tool']
    require(fields['TlNumberBuilder']==fields['TlAdjRegBuilder']==n and
            all(fields[field]==cfg[key] for field,key in (
                ('TlDiameterBuilder','tool_diameter'),('TlHeightBuilder','tool_length'),
                ('TlFluteLnBuilder','flute_length'))),'上下文刀具参数不符')
    setup=api.part.CAMSetup
    tool,=[t for t in setup.CAMGroupCollection if int(t.Tag)==tag]
    require(isinstance(tool,api.nx.CAM.Tool) and tool.Name==name and tool.OwningPart.Tag==api.part.Tag
            and holders.source_id(tool) is None and all(int(op.GetParent(
                api.nx.CAM.CAMSetup.View.MachineTool).Tag)!=tag for op in setup.CAMOperationCollection),
            '上下文刀具不能带有实刀身份或参与加工')
    return tag


def execute_mounted(api,before,dispatch):
    """The existing automatic backend alone creates the tool, with the confirmed assembly."""
    import WorkbenchActions as actions,WorkbenchFaces as faces
    review=api.review
    checked=review.fit
    uid=checked.operation['tool_id']
    reader=api.mount_reader
    original=_site_snapshot(api,{uid:checked})
    session=_same_part(api)
    part,nx=api.part,api.nx
    existing=actions.tool_snapshot(part.CAMSetup,nx)
    tags={r['tag'] for r in existing}
    protected=_protected_mounts(api,tags,uid)
    api._unchanged()
    require(api.mount_reader is reader and process.snapshot_ids(part)==before
            and review._occupancy(api,{uid:checked})==existing,'生成前工序、刀号或现场证据已变化')
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XCTOOL 实刀回读')
    try:
        result=dispatch()
        require(result.get('ok') is True and result.get('generation_committed') is True
                and result.get('status')=='generated' and result.get('scope_complete') is True
                and not result.get('rolled_back') and not result.get('review_required')
                and result.get('production_release',False) is False and not result.get('unsupported')
                and result.get('holder_verification',{}).get('ok') is True
                and result['holder_verification'].get('holder_checked') is True,'原生生成或刀柄检查未完成')
        spec,=result['operations']
        binding=checked.assemblies[uid]['plan']
        require(spec['auto_tool']['selected_id']==uid and spec.get('tool_assembly')==binding
                and spec.get('assembly_postread',{}).get('plan_sha256')==binding['plan_sha256']
                and spec['assembly_postread'].get('builder_readback_matches') is True
                and spec['assembly_postread'].get('native_verified') is True,'生成前后刀柄或实刀身份不符')
        tools=result['automatic_tool_readback']
        cutter,=tools
        fresh=actions.tool_snapshot(part.CAMSetup,nx)
        setup_tag=_unused_context_tool(api,result,existing,fresh,before[1])
        new,=[t for t in fresh if t['tag']==cutter['tag']]
        n=original[uid]['number']
        allocated,=result['automatic_tool_number_allocation']['assigned']
        require(api.mount_reader is reader and new['name']==cutter['name']
                and new['registers']==dict(T=n,H=n,D=n) and all(type(v) is int for v in new['registers'].values())
                and type(allocated.get('number')) is int
                and allocated==dict(source_id=uid,name=cutter['name'],number=n),'原生分配、现场实物或占号回读不同')
        require(cutter['tag'] not in before[1] and cutter['tag']!=setup_tag
                and [t for t in fresh if t['tag'] not in (cutter['tag'],setup_tag)]==existing
                and len(fresh)==len(existing)+2 and cutter['assembly']['holder']==spec['assembly_postread']['holder'],
                '已有刀具变化或生成刀具超出实刀范围')
        ops=process.legacy_order(part,nx,before,result,False)
        verify_mounted(api,result,ops,tools,before_mounts=original)
        require(_protected_mounts(api,tags,uid)==protected,'原有刀具来源或刀柄变化')
        import WorkbenchMountedContext as context
        batch=context.capture(api,result,ops,tools,original)
        session.DeleteUndoMark(mark,None)
        api.mounted_batch=batch
        return result
    except Exception as exc:
        review.reset()
        try:
            faces.rollback(session,mark)
            _same_part(api)
            require(process.snapshot_ids(part)==before and actions.tool_snapshot(part.CAMSetup,nx)==existing
                    and _protected_mounts(api,tags,uid)==protected,
                    '工序、刀具或刀号与生成前不符')
        except Exception as error:
            raise ValueError('实刀生成失败 · '+str(exc)+' · 未确认完整回退 · '+str(error)) from exc
        raise ValueError('实刀生成已回退 · '+str(exc)) from exc


def generate(ctx,nx,root,*,batch_directory=None,bore_diagnostic=None):
    return _generate(ctx,nx,root,batch_directory=batch_directory,
                     **({'bore_diagnostic':bore_diagnostic} if bore_diagnostic is not None else {}))


def generate_mounted(ctx,nx,root):
    """Only a verified explicit selection can use the separate mounted tool factory."""
    from WorkbenchMountedContext import MountedContext
    mounted=MountedContext(ctx.api)
    try:return _generate(ctx,nx,root,mounted=mounted)
    except Exception:
        ctx.api.review.reset()
        raise


def _generate(ctx,nx,root,*,batch_directory=None,mounted=None,bore_diagnostic=None):
    import WorkbenchAutoCam as auto,WorkbenchOriginal as source,WorkbenchP4Batch as jobs
    import WorkbenchWhole as piece,WorkbenchPlanar as planes
    import WorkbenchFaces as faces
    s=nx.Session.GetSession()
    if bore_diagnostic is not None:
        require(s.IsBatch is True and mounted is None and batch_directory is None
                and type(bore_diagnostic) is dict and set(bore_diagnostic)=={'args'},
                '孔铣试算仅允许独立批处理，禁止混用装配任务')
    part=ctx.part
    plan=ctx.plan
    process.check_config(plan)
    require(not ctx.executed and not getattr(ctx,'p4_job',None),'请勿重复生成')
    require(part.Tag==s.Parts.Work.Tag==s.Parts.Display.Tag and plan['analysis']['part_tag']==part.Tag,
            '工作部件发生变化，请重新匹配')
    require(ctx.check_body(ctx.body)==plan['analysis']['body_tag'],'零件几何发生变化，请重新匹配')
    api=ctx.api
    import WorkbenchStrategy as strategy
    if mounted is None:
        require(api.p4_config is not None and not api.holders,'请先核实工艺和刀柄绑定，不能替换已有刀柄')
        require(getattr(api,'review',None) is None and strategy.execution_selection() is None
                and not getattr(api,'planned_holders',None),'实刀装配不能进入试算刀柄生成路径')
        jobs.require_trial_tools(api.state,api.p4_config,plan)
    else:
        require(batch_directory is None and api.p4_config is not None and api.holders
                and mounted.api is api,'当前实刀装配来源不符')
        mounted.check(part,nx,plan)
    require(auto.resources(api.c,api.state)==api.bound and auto.setup_values(part,nx)==api.setup and
            api.threads==api.thread_resolver(),'资源、加工坐标、毛坯或螺纹发生变化，请重新匹配')
    require(plan['workbench_binding']['resources']==api.bound,'模板或刀库不一致')
    require(strategy.context(part,api.state)==plan['process_lookup'].get('context',{}),'机床、材料或装夹已变化，请重新匹配')
    if strategy.rear(api.state):
        require(batch_directory is not None and s.IsBatch and net_blind_chains(plan),
                '钢件反面需预钻毛坯副本。净料只支持已核实的独立锥底盲孔三道链。')
    mode=scope(plan)
    require(mode,'尚未匹配到可生成的工序')
    whole=mode=='整件'
    planar=mode=='平面'
    routed=piece.route(plan) if whole else planes.project(plan) if planar else plan
    sig=jobs.signature(routed)
    csv=mode!='多面参数化' and ('frame_sha256' in sig or ('pending_sha256'in sig and not (planar or whole)))
    if mounted is not None:mounted.begin(part,nx,routed,csv_frames=csv,planar_only=planar,whole=whole)
    setup=part.CAMSetup
    visibility={int(b.Tag):bool(b.IsBlanked) for b in part.Bodies}
    protected_groups={int(g.Tag) for g in setup.CAMGroupCollection}
    original={int(o.Tag):(o.Name,o.AskPathExists()) for o in setup.CAMOperationCollection}
    require(not any(name.startswith(('SRC_','XC_SRC','CV_')) for name,_ in original.values()) and
            not any(process.attr(o,process.ID) for o in setup.CAMOperationCollection),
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
            result,ops=source._generate(part,nx,routed,folder,csv_frames=csv,whole=whole,planar_only=planar,
                                        **({'mounted':mounted} if mounted is not None else {}),
                                 **({'bore_diagnostic':bore_diagnostic} if bore_diagnostic is not None else {}))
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
        detail['pending'].extend(verify_hole_chain(folder,result,routed))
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
        process.attach(part,nx,ops,result,plan,{q['name']:q for q in source_entries(result)},
                       folder,info,[name for name,_ in original.values()],protected_groups)
        if bore_diagnostic is not None:
            import WorkbenchBoreFinish as bf
            bore_diagnostic['sealed_sha256']=bf.seal_feed_trial(bore_diagnostic['trial'],folder,info)
        if mounted is not None:
            import WorkbenchMountedContext as context
            mounted.finish(ops,result,info)
            batch=context.capture(api,routed,ops,result['tools'],mounted.mounts)
        import WorkbenchIndexedEntry as entry
        entry.record(folder,info,result,routed)
        attach_coverage(folder,routed,result,info)
        import hashlib
        info['stages_sha256']=hashlib.sha256((folder/'stages.json').read_bytes()).hexdigest()
        info['report_sha256']=write_report(folder,info)
        (folder/'current.json').write_text(json.dumps(info,ensure_ascii=False,indent=2),'utf8')
        import WorkbenchLedger as ledger
        book=ledger.save(part,nx,folder)
        ctx.ledger_summary=book.summary
    except Exception as exc:
        try:
            faces.rollback(s,mark)
            require({int(o.Tag) for o in setup.CAMOperationCollection}==set(original),'回退后工序变化')
            if mounted is not None:mounted.rolled_back()
        except Exception as rollback_error:
            # NX solid tool export may invalidate the original undo mark.
            # Preserve the generating error and never claim a complete rollback.
            notice='试算副本已失效，请勿保存或加工' if batch_directory is not None else '请检查当前工程，暂停加工'
            raise ValueError('生成失败 · '+str(exc)+' · 未确认完整回退 · '+str(rollback_error)+' · '+notice) from exc
        try:
            import WorkbenchIntersection as inspection
            detail=' · 回退诊断 '+str(inspection.rolled_back(folder,exc))
        except Exception:
            detail=' · 原始记录 '+str(folder)
        raise ValueError('本次生成已回退 · '+str(exc)+detail) from exc
    ctx.executed=True
    if mounted is not None:api.mounted_batch=batch
    ctx.current_job=(folder,info)
    return info


def finish(ctx,nx):
    folder,info=ctx.current_job
    part=ctx.part
    require(nx.Session.GetSession().Parts.Work.Tag==part.Tag,'请切回生成工序的工作部件')
    expected={info.get('labels',{}).get(k,k) for k in info['operations']}
    owned=[o for o in part.CAMSetup.CAMOperationCollection if o.Name in expected and o.AskPathExists()]
    require({o.Name for o in owned}==expected,'窗口关闭后未读到本批全部刀路，请核对 NX 工序导航器')
    stations.confirm(part,nx,owned,info)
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
    if getattr(ctx,'ledger_summary',None):lines.append(ctx.ledger_summary)
    replay=info['replay']
    captions=stations.captions(info)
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
    if replay['pending']:lines.append('三维复查未通过 · '+', '.join(captions.get(k,k) for k in replay['pending']))
    if info['warnings']:
        lines[0]+=' · %d 道待复核'%len(info['warnings'])
        kinds={}
        for name,codes in info['warnings'].items():
            label=('特征框创建失败' if 'FEATURE_BOX_FAILED' in codes else
                   '退化三角面' if 'DEGENERATE_TRIANGLES' in codes else '检查结果待核实')
            kinds.setdefault(label,[]).append(captions.get(name,name))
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
        lines[0]+=' · '+fixed.verdict(c)
        lines[1]='工作台 → 特征与工艺 → 显示本批刀路。请检查后自行保存。'
        metrics=fixed.lines(fixed.display(c,info))
        if opposed:
            headline=[v for v in metrics if v.startswith(('近邻边界','边界复核','NX 预计','局部边界'))]
            lines[2:2]=headline
            metrics=[v for v in metrics if v not in headline]
        lines.extend(metrics)
    if (ctx.plan.get('face_review') or {}).get('coverage'):
        from WorkbenchFeatureMap import completion
        lines[2:2]=opposed or completion(ctx.plan,info['held'],info.get('shell_faces',0))
    # NX's quick command shows only the first 13 lines. Keep raw differences
    # and the physical station count above feature narratives.
    if info.get('fixed_axis'):
        notice=fixed.stock_notice(info['fixed_axis'])
        if notice:lines.insert(1,notice)
    groups=info.get('stations') or []
    if groups:
        titles=['%s %d 道'%(g['label'],len(g['operations'])) for g in groups]
        lines.insert(1,'装夹 %d 次 · '%len(titles)+' → '.join(titles[:3])+(' … 详见工序树' if len(titles)>3 else ''))
    if info.get('micro_trials'):
        lines.insert(1,process.micro_time(info))
        lines.insert(1,'微刀 %d 道按参考工况试算，未核实真实材料、主轴和刀具总成。'%len(info['micro_trials']))
    if info.get('parameter_summary'):lines.insert(1,process.headline(info['parameter_summary']))
    if info.get('coverage_summary'):lines.append(info['coverage_summary'])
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


def attach_coverage(folder,plan,result,info):
    import hashlib
    import WorkbenchCoverage as coverage
    report=coverage.audit(plan,result,info,folder=folder)
    raw=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False).encode('utf8')
    (folder/'coverage.json').write_bytes(raw)
    info.update(coverage_sha256=hashlib.sha256(raw).hexdigest(),coverage_summary=report['summary'])


def operation_index(folder,info,state,plan=None):
    """Index committed CAM operations in program order. Derived work is not a CSV row."""
    from html import escape
    import re
    import WorkbenchLabels as labels
    names=stations.captions(info)
    if not names:return ''
    native_used=labels.verified_templates(folder,info,state)
    catalog=next(('../'*level+'docs/PARAMETER_CATALOG.html' for level,base in
                  enumerate(Path(folder).resolve().parents,1)
                  if (base/'docs/PARAMETER_CATALOG.html').is_file()),None)
    rows=[]
    for key,caption in names.items():
        step=labels._receipt(key,state or {})
        src=step.get('source')
        parent=step.get('derived_from')
        title='未绑定原表行'
        if parent:
            origin=names.get(parent) if isinstance(parent,str) and parent!=key else None
            title='派生工序 · '+escape(origin or '来源未核实')
        elif isinstance(src,dict) and step.get('retained') is True:
            table,row,line=src.get('csv_sha256'),src.get('row_sha256'),src.get('line')
            if (all(isinstance(x,str) and re.fullmatch('[0-9a-f]{64}',x) for x in (table,row))
                    and type(line) is int and line>0 and isinstance(src.get('template'),str)
                    and src['template'].strip()):
                table_title=labels.csv_origin(plan or {},src,step.get('feature'))
                title=escape(table_title+'-L'+str(line)+' / '+labels.stage_title(src))
                if catalog:
                    title=f'<a href="{catalog}#row={table}-L{line}-{row}">{title}</a>'
                title+='<br>'+escape(labels.native_origin(src) or '原生模板待核')
        stage=step.get('stage')
        if title=='未绑定原表行' and isinstance(stage,dict) and step.get('retained') is True:
            native=labels.native_origin(stage)
            if native:
                title=escape(labels.stage_title(stage)+' · '+native+' · 未绑定原表行')
        if key in native_used:
            title=escape(native_used[key])+'<br>'+title
        elif step.get('native_builder') or step.get('adapter') or info.get('parameters_sha256'):
            title+=' · NX 工序模板回读待核'
        if key=='REST_BORE_01' and parent=='CV_01_03' and step.get('circle') and step.get('rough_entry'):
            c=step['circle'];h=step['rough_entry']
            title+=('<br>精修目标 Ø%.3f mm · 刀心半径 %.3f mm · 圆周 %.3f°'
                    '<br>粗铣螺旋半径 %.3f mm · 每转下降 %.3f mm · 刀位坡角 %.3f°'
                    '<br>刀具允许坡角、快速进退刀净空和实机刀补仍须复核')%(
                c['diameter_mm'],c['radius_mm'],c['sweep_deg'],h['radius_mm'],h['pitch_mm'],h['ramp_deg'])
        rows.append('<tr><td>'+escape(caption)+'</td><td>'+title+'</td></tr>')
    return ('<section><details><summary>逐道追溯装夹、工序及模板</summary><table>'
            '<tr><th>装夹 / 工序 [原键]</th><th>NX 模板、原表行或派生来源</th></tr>'
            +''.join(rows)+'</table></details></section>')


def coverage_html(folder,info):
    if 'coverage_sha256' not in info:return ''
    from html import escape
    import hashlib
    raw=(folder/'coverage.json').read_bytes()
    require(hashlib.sha256(raw).hexdigest()==info['coverage_sha256'],'区域回执与摘要不符')
    audit=json.loads(raw)
    require(audit['summary']==info['coverage_summary'] and audit['production_release'] is False,
            '区域回执的摘要或状态不符')
    names=info.get('labels',{})
    fmt=lambda values:'、'.join(escape(str(x)) for x in values) or '无'
    parts=['<section><b>从面到工序</b>　<a href="coverage.json">查看区域回执</a>',
           '<p>'+escape(audit['summary'])+'</p>']
    if audit.get('issues'):parts.append('<p class="review">'+fmt(audit['issues'])+'</p>')
    if audit['available']:
        if 'overlap_regions' in audit:
            import WorkbenchCoverage as coverage
            parts.append(coverage.overlap_html(audit,info))
        parts.append('<details><summary>查看未覆盖面与原始探测</summary>')
        for key,label in [('unassigned_face_tags','未归属'),('unlinked_face_tags','缺工序关联'),
                          ('unsampled_face_tags','主档未采样'),('raw_flagged_face_tags','原始偏差涉及')]:
            parts.append('<p>'+label+'面　'+fmt(audit[key])+'</p>')
        parts.append('</details><details><summary>逐区域核对工序和双档检查</summary>')
        has_cuts=any(row.get('cut_samples') for row in audit['regions'])
        if has_cuts:
            parts.append('<p>外形工序名后的两组数字分别为主档和精档中本工序消除的余料点数。'
                         '仅统计相邻工序边界间的变化，重复扫过同一点不重复计数。'
                         '开粗有留量时可能尚未越过探测位置，未标点数不能据此判为空刀。点数不能换算为去料体积。</p>')
        parts.append('<table><tr><th>区域</th><th>类型</th><th>NX 面标记</th><th>已关联工序</th><th>区域双档</th></tr>')
        for row in audit['regions']:
            state={True:'已确认',False:'待核',None:'未确认'}[row['region_confirmed']]
            ops=fmt(names.get(name,name) for name in row['operations'])
            if row.get('cut_samples'):
                lines=[]
                for key in row['operations']:
                    detail=['面 %d　主档 %d / 精档 %d'%(v.get('tag',row['face_tags'][0]),v['primary'],v['fine'])
                            for v in row['cut_samples'] if v['operation']==key]
                    lines.append('<br>'.join([escape(names[key]),*detail]))
                ops='<br>'.join(lines)
            cells=[escape(str(row['feature_id'])),escape(row['kind']),fmt(row['face_tags']),ops,state]
            css='' if row['linked'] and row['region_confirmed'] else ' class="review"'
            parts.append('<tr'+css+'><td>'+'</td><td>'.join(cells)+'</td></tr>')
        parts.append('</table></details>')
        if audit.get('cross_checks'):
            parts.append('<details><summary>肩根与基准面复查（已包含在上述面数中）</summary>'
                         '<table><tr><th>复查项目</th><th>NX 面标记</th><th>已关联工序</th><th>双档结果</th></tr>')
            for row in audit['cross_checks']:
                cells=[escape(row['label']),fmt(row['face_tags']),fmt(names[k] for k in row['operations']),
                       '采样通过' if row['confirmed'] else '待核']
                parts.append('<tr><td>'+'</td><td>'.join(cells)+'</td></tr>')
            parts.append('</table></details>')
        parts.append('<p>面标记只对应本次 NX 会话。工序关联、采样与区域确认分别核对，仍需复查实际切除量。</p>')
    return ''.join(parts)+'</section>'


def micro_html(folder,state,info):
    from html import escape
    if not info.get('micro_trials'):return ''
    import WorkbenchMicroTrial as micro
    audit=micro.motion_audit(folder,state)
    for op in audit['operations']:
        key=op['name']
        label=info.get('labels',{}).get(key)
        source=[s['label'] for s in info.get('stations',[]) if key in s['operations']]
        if not label or len(source)!=1 or not source[0]:
            reason='微刀工序名称或装夹归属不唯一 '+key
            audit=dict(available=False,summary=reason,issues=[reason],operations=[],production_release=False)
            break
        op.update(label=label,station=source[0])
    (folder/'micro_motion.json').write_text(json.dumps(audit,ensure_ascii=False,allow_nan=False,indent=2),'utf8')
    title='<section><b>微刀工时分解</b>　<a href="micro_motion.json">分段记录</a><p>'+escape(audit['summary'])+'</p>'
    if not audit['available']:return title+'</section>'
    columns=[('profile','轮廓'),('engage','切入'),('depart','切出'),('transfer','转移'),
             ('cross','跨区'),('unknown','未分类')]
    rows=[]
    for op in audit['operations']:
        label=op.get('label',op['name'])
        if op.get('station'):label=op['station']+' · '+label
        parts=op['segments']
        cells=[op['nx_minutes']]+[parts[k]['minutes'] for k,_ in columns]
        cells.extend([op['unallocated_minutes'],parts['rapid']['length_mm']])
        rows.append('<tr><td>'+escape(label)+'</td>'+''.join('<td>%.3f</td>'%v if v is not None else
                    '<td>待核</td>' for v in cells)+'</tr>')
    heads=['工序','NX 预计']+[v for _,v in columns]+['差额','快移 mm']
    return (title+'<table><tr>'+''.join('<th>'+v+'</th>' for v in heads)+'</tr>'+''.join(rows)+
            '</table><p>工时单位为分钟。快移仅报告长度。差额含未单独计时的运动，不能当作节省量。</p>'+
            ''.join('<p>'+escape(v)+'</p>' for v in audit['issues'])+'</section>')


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
    import WorkbenchIntersection as inspection
    review=inspection.evidence(saved_plan,executed,folder)+review
    needs=access.setup_lines(saved_plan,executed.get('multiside')) if lookup else []
    if needs:
        review='<section><b>机床方向与装夹覆盖核对</b>'+''.join(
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
        cells=[info.get('labels',{}).get(name,name),label,result,'一致' if q.get('path_unchanged') and q.get('matched') else '待查',
               g.get('gouges','未查'),g.get('holder_collisions','未查'),guard]
        css='err' if result!='通过' else 'review' if status else ''
        rows.append('<tr class="'+css+'">'+''.join('<td>'+escape(str(x))+'</td>' for x in cells)+'</tr>')
    scan=info['scan']
    num=lambda x:'未查' if x is None else str(x)
    summary='　'.join(label+' '+num(scan[key]) for label,key in
                    [('残料点','stock'),('疑似缺料点','missing'),('IPW 异常边','boundary_or_nonmanifold_edges')])
    motion='刀位分析未见未决项' if info['unresolved']==[] else '刀位分析仍有未决项'
    import WorkbenchFixedReport as fixed
    import WorkbenchIndexedEntry as entry
    detail=entry.html(info)+fixed.html(fixed.display(info.get('fixed_axis'),info))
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
</style><main><header>XCTOOL 0.9.8 Preview　/　当前工程 · {escape(info['mode'])}　/　{datetime.now():%Y-%m-%d %H:%M}
<h1>{escape(info['part_name'])}　·　独立三维复查 {len(replay['passed'])} / {len(info['operations'])} 道通过</h1>
原工序待复核 {len(info['warnings'])} 道　·　临时网格检查 {len(replay['transient'])} 道　·　未作生产放行</header>
{process.note(info)}{micro_html(folder,executed,info)}{stations.html(info)}{operation_index(folder,info,executed,saved_plan)}{coverage_html(folder,info)}{detail}<section><b>原始偏移探测</b>　{escape(summary)}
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
    for k,fn in [('preflight_sha256','preflight.json'),('comparison_sha256','preflight_comparison.json'),
                 ('prepath_sha256','prepath.json'),('coverage_sha256','coverage.json'),
                 ('stages_sha256','stages.json'),('parameters_sha256','parameters.json')]:
        if k not in event['result']:continue
        sidecar=folder/fn
        require(sidecar.is_file() and sidecar.resolve()==sidecar and
                hashlib.sha256(sidecar.read_bytes()).hexdigest()==event['result'][k],
                '本批工艺文件不存在或已改变 '+fn)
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
    labels=info.get('labels',{})
    ops=[v for v in part.CAMSetup.CAMOperationCollection if process.identity(v) in expected]
    indexed={process.identity(op):op for op in ops}
    require(len(indexed)==len(ops)==len(expected) and set(indexed)==set(expected) and
            all(valid_path(op) and op.Name==labels.get(k,k) and k in entries and
                abs(op.GetToolpathCuttingLength()-entries[k]['length'])<.0001 for k,op in indexed.items()),
            '当前刀路状态或长度已变，请重新检查')
    if info.get('stations'):
        import NXOpen
        stations.confirm(part,NXOpen,ops,info)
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
