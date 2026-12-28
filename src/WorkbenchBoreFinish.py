"""Verified finishing pass for a single flat-bottom bore on a net plate.

The parent is a genuine inherited CSV chain. This pass has a separate name,
provenance and decision. It never modifies the table or the three parent rows.
"""
import json
import hashlib
import math

from WorkbenchCsvBores import require
import WorkbenchCsvBores as bores


def scope(plan):
    try:
        rows=bores.sequence(plan['process_lookup'])
        if len(rows)!=1:return False
        row,=rows
        stages=row['stages']
        return bool(row['kind']=='blind_bore' and row['source']['sha256'] not in bores.MIXED
                    and [a['subtype'] for a in stages]==['孔粗','孔底','孔侧']
                    and len({a['native_sha256'] for a in stages})==1
                    and stages[0]['template'] in ('DK-6061','DK-45')
                    and all(a['nx_builder']=='CylinderMillingBuilder' and a['process_type']=='13'
                            and 'equivalent' not in a and float(a['parameter_source']['side_stock'])==-200.
                            for a in stages)
                    and bores.uid(stages[0])!=bores.uid(stages[1])==bores.uid(stages[2])
                    and bores.check_plate(plan,rows) and bores.confirm(plan))
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,OSError,ArithmeticError):
        return False


def spec(plan,rows):
    require(scope(plan) and rows==bores.sequence(plan['process_lookup']),'孔侧精修需独立净料单孔、已核原表和刀库')
    row,=rows
    return dict(name='REST_BORE_01',derived_from='CV_01_03',feature=row['feature_id'],
                tool=bores.uid(row['stages'][2]),builder='CylinderMillingBuilder')


def schedule(part,plan,rows,sources):
    """Pin only the active drives of the two measured, hash-bound NX masters."""
    import WorkbenchCsv as cv,WorkbenchMatch as match,WorkbenchRegionPlan as rp
    child=spec(plan,rows)
    row,=rows
    ref=plan['workbench_binding']['resources']['hole']
    bound=cv.validate_rows(ref,match.source_table('hole',ref),match.checked(ref))
    dims=row['dimensions']
    steel=row['stages'][0]['template']=='DK-45'
    depths=[.5,.08,12. if steel else 16.]
    drives=['AxialDistance','LevelCount','AxialStepover']
    records=[];cache={}
    for i,a in enumerate(row['stages']):
        src=bound[a['line']]
        require(src['source']['row_sha256']==a['row_sha256'] and src['fields']==a['parameter_source']
                and cv.native_key(src)==(a['template'],a['subtype']),'盲孔原表、母版或刀具不符')
        uid=bores.uid(a)
        tool=sources[a['tool']]
        require(tool['selected_id']==uid and not tool['reasons'] and tool['sourcekind']=='flat'
                and tool['dimensions_mm']['D']==10. and tool['dimensions_mm']['FL']>=dims['depth_mm'],
                '孔铣原刀具、刀径或刃长不符')
        t=rp.pf._tool_fields(tool,cache)
        t.pop('point_angle',None)
        t.update(name='CV_01_%02d'%(i+1),subtype=a['subtype'],kind='flat',depth=dims['depth_mm'],
                 hole_diameter=dims['diameter_mm'],rpm=([3000.,3300.,3300.][i] if steel else 6000.),
                 feed=(1800. if steel else 3000.) if i==0 else 800.,wall_stock=[.08,.1,.05][i],
                 floor_stock=.08 if i==0 else 0.,stepdown=depths[i],axial_mode=drives[i])
        records.append(t)
    records.append(dict(records[-1],name=child['name'],wall_stock=0.))
    return rp._assess_candidates(part,plan,records)


def override(ev,fields):
    if 'derived_from' not in ev:return fields
    require(ev['name']=='REST_BORE_01' and ev['derived_from']=='CV_01_03' and
            ev['source']['subtype']=='孔侧' and ev['prior']['cut_pattern']=='3'
            and float(fields['side_stock'])==.05 and float(fields['floor_stock'])==0.
            and ev['inherited']['side_stock']==.05 and ev['inherited']['floor_stock']==0.,
            '孔侧母版或精修余量与计划不符')
    return dict(fields,side_stock=0.)


def _source(state):
    import WorkbenchCsvFrame as frame,WorkbenchRecut as rest
    group=state['csv_frame']
    steps=group['steps']
    require(not state.get('rows') and group['planned']==len(steps)==3 and not group.get('failures')
            and [e['name'] for e in steps]==state['original_operations']==['CV_01_01','CV_01_02','CV_01_03']
            and [e['source']['subtype'] for e in steps]==['孔粗','孔底','孔侧']
            and [e['actual']['side_stock'] for e in steps]==[.08,.1,.05]
            and [e['actual']['floor_stock'] for e in steps]==[.08,0.,0.],
            '孔铣三道原表未完整通过')
    rough,base,wall=steps
    require(rough['tool']!=base['tool']==wall['tool'] and wall['depth_control']=='AxialStepover'
            and base['entry_from_rough']['hash']==rough['clsf_sha256'],'孔铣粗精分工或清底起点不符')
    for e in steps:
        frame.require_guard(e)
        require(e['retained'] and not e.get('error') and rest.valid(e) and e['tool']==bores.uid(e['source'])
                and e['segment']==wall['segment'] and e['geom_tags']==wall['geom_tags']
                and e['feature']==wall['feature'] and e['source']['csv_sha256']==wall['source']['csv_sha256']
                and bores.effective(e),'孔铣母版、区域或检查未通过')
    return wall


def _evidence(folder,stage,state,plan):
    import WorkbenchRecut as rest
    scan=state[stage]['residual']
    return [rest.evidence(q,plan) for q in (scan,rest.fine(folder,stage,scan))]


def _read(folder,ev,wall,state):
    import WorkbenchBoreCircle as circle,WorkbenchCsvMilling as mill
    path=folder/(ev['name']+'.cls')
    raw=path.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==ev['clsf_sha256'],'孔壁精修刀位已改变')
    lib,=[t for t in state['tools'] if t['source_id']==ev['tool']]
    lines=raw.decode('gb18030').splitlines()
    q=dict(ev,source=wall['source'])
    require(mill.validate_path(lines,q,lib)==ev['levels_mm'],'孔壁精修切削层不符')
    return circle.verify(lines,q,lib)


def closes(state,parent):
    import WorkbenchRecut as rest,WorkbenchCsvFrame as frame
    try:
        wall=_source(state)
        if parent!=wall or state.get('final_verification')!='cleanup':return False
        child,=state['auxiliary']
        frame.require_guard(child)
        s=wall['segment']
        info=state['planar_recut']
        names=state['original_operations']+['REST_BORE_01']
        if not (state['operations']==names and state['retained_repair_count']==1 and
                info['status']=='clear' and info['final']==[0,0] and child['name']==names[-1]
                and child['derived_from']==wall['name'] and child['parent_clsf_sha256']==wall['clsf_sha256']
                and 'source' not in child and child['retained'] and not child.get('error')
                and rest.valid(child) and child['cutcom']==0 and child['circle']
                and child['face_tags']==child['geom_tags']==[s['face_tag']]
                and child['actual']==dict(wall['actual'],side_stock=0.)
                and child['effective']==dict(target_depth=s['depth'],target_diameter=s['diameter'])
                and abs(child['hole']['diameter']-s['diameter'])<1.e-6
                and abs(child['hole']['depth']-s['depth'])<1.e-6
                and set(child['hole']['tags'])==set(wall['hole']['tags'])
                and all(child[k]==wall[k] for k in ('builder','segment','geom_tags','feature','tool',
                                                     'prior','inherited','depth_control'))):return False
        for stage,pair,order in [('original','before',names[:-1]),('cleanup','after',names)]:
            record=state[stage]
            motion=record['motion']
            if (not frame._bound_scan(record,info[pair]) or motion['unresolved']!=[]
                    or record['operations']!=len(order) or any(not motion['operations'][k]['clear'] for k in order)):
                return False
        return True
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError):
        return False


def sections(folder,state,ev):
    """Measure radial extrema across every segment of five full IPW sections.

    The 0.025 mm band is a discrimination test for this 0.05 mm residual only.
    It is not a drawing tolerance or a statement of machine accuracy.
    """
    data=state['cleanup']['mesh']
    raw=(folder/'cleanup'/'final_ipw.json').read_bytes()
    require(hashlib.sha256(raw).hexdigest()==data['file_sha256'],'精修 IPW 摘要变化')
    mesh=json.loads(raw)
    triangles=mesh['triangles']
    require(mesh['units']=='mm' and mesh['source']=='NX_native_toolpath_IPW'
            and len(triangles)==data['triangles']>0,'缺少 NX 原始网格')
    hole=ev['segment']
    x,y,z=hole['center'];radius=hole['diameter']/2
    out=[]
    for fraction in (.05,.25,.5,.75,.95):
        level=z-fraction*hole['depth']
        intervals=[];low=math.inf;high=0.
        for a,b,c in triangles:
            pts=[]
            for u,v in ((a,b),(b,c),(c,a)):
                if u[2]>v[2]:u,v=v,u
                if u[2]<=level<v[2]:
                    w=(level-u[2])/(v[2]-u[2])
                    pts.append((u[0]+w*(v[0]-u[0])-x,u[1]+w*(v[1]-u[1])-y))
            if not pts:continue
            (ax,ay),(bx,by)=pts
            dx,dy=bx-ax,by-ay
            d2=dx*dx+dy*dy
            if d2==0:continue
            t=min(1.,max(0.,-(ax*dx+ay*dy)/d2))
            near=math.hypot(ax+t*dx,ay+t*dy)
            if near>radius+.5:continue   # net plate exterior only
            far=max(math.hypot(ax,ay),math.hypot(bx,by))
            require(near>=radius-.025 and far<=radius+.025,'孔壁 IPW 截面超出 0.025 mm 辨别带')
            low=min(low,near);high=max(high,far)
            lo,hi=sorted((math.atan2(ay,ax),math.atan2(by,bx)))
            if hi-lo>math.pi:intervals.extend([(-math.pi,lo),(hi,math.pi)])
            else:intervals.append((lo,hi))
        end=-math.pi
        for start,stop in sorted(intervals):
            require(abs(start-end)<1.e-7,'孔壁 IPW 截面重叠或未闭合')
            end=stop
        require(abs(end-math.pi)<1.e-7 and len(intervals)>=3,'孔壁 IPW 截面不足一周')
        out.append(dict(z=level,min_radius=low,max_radius=high,intervals=len(intervals)))
    return out


def _entry(folder,state):
    """Bind the rough helix to native coordinates and the active cutter."""
    import WorkbenchBoreEntry as entry
    rough=state['csv_frame']['steps'][0]
    raw=(folder/(rough['name']+'.cls')).read_bytes()
    require(hashlib.sha256(raw).hexdigest()==rough['clsf_sha256'],'孔粗铣刀位已改变')
    tool,=[t for t in state['tools'] if t['source_id']==rough['tool']]
    actual=entry.verify(raw.decode('gb18030').splitlines(),rough,tool)
    data=(folder/'prepath.json').read_bytes()
    require(hashlib.sha256(data).hexdigest()==state['prepath_sha256'],'孔粗铣算前记录已改变')
    pre=json.loads(data)
    record=pre['items'][0]['record']
    require(pre['allowed'] and record['name']==rough['name'] and record['tool_id']==rough['tool']
            and record['axial_mode']=='AxialDistance' and abs(record['stepdown']-actual['pitch_mm'])<.0001,
            '螺旋切入实测与算前参数不符')
    limit=record.get('ramp_max')
    if limit is not None:
        require(0.<actual['ramp_deg']<=limit<=90.,'实测进刀坡角超过刀具限制')
    return actual


def verify(folder,state,plan):
    """Recompute from external path and unmodified native mesh, also on reopening."""
    row,=bores.sequence(plan['process_lookup'])
    expected=spec(plan,[row])
    parent=_source(state)
    ev,=state['auxiliary']
    require(all(ev.get(k)==v for k,v in expected.items()) and closes(state,parent)
            and [e['source'] for e in state['csv_frame']['steps']]==row['stages']
            and state.get('preflight_sha256') and state.get('prepath_sha256'),
            '孔壁精修工序、参数、原表或验证范围不符')
    bores.verify_depth(plan,dict(ev,source=parent['source']))
    require(ev['rough_entry']==_entry(folder,state) and ev['circle']==_read(folder,ev,parent,state)
            and ev['sections']==sections(folder,state,ev),
            '孔壁整圆或 IPW 五层截面复验不一致')
    for stage,key in [('original','before'),('cleanup','after')]:
        require(_evidence(folder,stage,state,plan)==state['planar_recut'][key],'孔壁原始双档采样数据变化')


def _trial_file(path):
    require(path.is_file() and path.resolve()==path,'缺少本批小回执或路径越界 '+path.name)
    with path.open('rb') as stream:
        raw=stream.read(8*1024*1024+1)
    require(0<len(raw)<=8*1024*1024,'回执为空或超过上限 '+path.name)
    return raw,hashlib.sha256(raw).hexdigest()


def begin_feed_trial(ctx,nx,folder,plan,pre,*,mode,selection,request,control=None,expected_sha256=None):
    """Called explicitly by the isolated batch harness after bind_guard, before frame.append."""
    import WorkbenchBoreFeedProof as bore
    require('bore_feed_trial' not in ctx and mode in ('probe','sync') and nx.Session.GetSession().IsBatch is True,
            '孔铣对照只允许显式、独立的批处理上下文')
    trial=bore.Trial(ctx,nx,plan,pre,selection=selection,mode=mode,control=control,expected_sha256=expected_sha256)
    folder=folder.resolve()
    trial.batch=bore.batch_id(request,folder)
    root=folder.parents[4]
    raw,trial.input_sha256=_trial_file(root/'input.json')
    require(bore.digest(json.loads(raw))==bore.digest(request),'上下文未绑定本次批处理输入')
    raw,trial.suite_sha256=_trial_file(root/'suite.json')
    test,=json.loads(raw)
    require(folder.parents[2].name==test['key'],'试算工件与所选原表或来源行不符')
    trial.sources=bore.sources(plan,request,selection,test,mode,expected_sha256)
    raw,trial.plan_sha256=_trial_file(folder/'plan.json')
    saved=json.loads(raw)
    require(_trial_file(folder/'preflight.json')[1]==trial.preflight
            and bore._scope(saved,pre,selection)[2]==trial.route
            and bore.sources(saved,request,selection,test,mode,expected_sha256)==trial.sources,
            '孔铣试算计划与当前排程不符')
    if mode=='sync':
        bore.check_batch_control(trial.control,trial.batch,trial.sources,root,test)
    trial.directory=folder/'bore_feed'
    trial.directory.mkdir(exist_ok=False)
    trial.context_id=id(ctx)
    ctx['bore_feed_trial']=trial
    return trial


def _write_trial(path,data):
    raw=json.dumps(data,ensure_ascii=False,allow_nan=False,sort_keys=True).encode('utf8')
    with path.open('xb') as stream:
        stream.write(raw)
    return hashlib.sha256(raw).hexdigest()


def _finish_feed_trial(ctx,nx,folder,state,ops):
    """Export only in a fresh trial directory. The enclosing job owns the undo mark."""
    import WorkbenchBoreFeedProof as bore
    trial=ctx['bore_feed_trial']
    require(type(trial) is bore.Trial and trial.context_id==id(ctx) and trial.directory==folder.resolve()/'bore_feed'
            and trial.directory.resolve()==trial.directory and nx.Session.GetSession().IsBatch is True
            and trial.phase=='ready' and len(trial.shots)==4 and ctx['part'].Tag==trial.part
            and [op.Name for op in ops]==state['operations']==[s['name'] for s in trial.shots],
            '缺少本批四道孔铣提交证据')
    paths=(trial.directory/'advanced.cls',trial.directory/'after_advanced.cls')
    require(not any(p.exists() or p.is_symlink() for p in paths),'已存在孔铣试算刀位，拒绝覆盖')
    for fmt,path in zip(('CLSF_ADVANCED','CLSF_STANDARD'),paths):
        ctx['setup'].OutputClsf(ops,fmt,str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
    report=trial.finish(state,bore.read_exports(folder,state['operations']))
    report.update(sources=trial.sources,batch=trial.batch,input_sha256=trial.input_sha256,
                  suite_sha256=trial.suite_sha256,plan_sha256=trial.plan_sha256,preflight_sha256=trial.preflight,
                  prepath_sha256=state['prepath_sha256'])
    trial.report_sha256=_write_trial(trial.directory/'trial_report.json',report)
    trial.report=report


def seal_feed_trial(trial,folder,info):
    """Run after process.attach inside the same outer rollback scope, before saving the copy."""
    import WorkbenchBoreFeedProof as bore
    require(type(trial) is bore.Trial and trial.phase=='done' and trial.directory==folder.resolve()/'bore_feed'
            and trial.directory.resolve()==trial.directory and info['production_release'] is False
            and info['prepath_sha256']==trial.report['prepath_sha256']
            and info['preflight_sha256']==trial.report['preflight_sha256'],'试算阶段或来源摘要不符')
    trial.phase='failed'
    folder=folder.resolve()
    report,fingerprint=_trial_file(trial.directory/'trial_report.json')
    require(fingerprint==trial.report_sha256 and bore.digest(json.loads(report))==bore.digest(trial.report),
            '孔铣试算快照或文件发生变化')
    for key in ('input','suite','plan','preflight','prepath'):
        parent=folder.parents[4] if key in ('input','suite') else folder
        require(_trial_file(parent/(key+'.json'))[1]==trial.report[key+'_sha256'],'孔铣试算回执变化 '+key)
    exports=bore.read_exports(folder,[s['name'] for s in trial.shots])
    require({k:hashlib.sha256(v).hexdigest() for k,v in exports.items()}==trial.report['paths'],
            '封存前孔铣刀位发生变化')
    raw,fingerprint=_trial_file(folder/'parameters.json')
    require(fingerprint==info['parameters_sha256'],'孔铣最终参数文件摘要不符')
    sealed=bore.seal(trial.report,json.loads(raw),control=trial.control)
    replay,checksum=_trial_file(folder/'current_full'/'checks.json')
    require(checksum==info['replay']['sha256'],'独立回放摘要不符')
    bore.check_replay(json.loads(replay),trial.report)
    sealed.update(trial_report_sha256=trial.report_sha256,parameters_sha256=fingerprint,
                  stages_sha256=_trial_file(folder/'stages.json')[1],replay_sha256=checksum)
    _write_trial(trial.directory/'sealed.json',sealed)
    trial.phase='sealed'
    return bore.digest(sealed)


def finish(ctx,nx,folder,state,ops,plan,flush):
    import WorkbenchCsvMilling as mill,WorkbenchCsvFrame as frame,WorkbenchRecut as rest
    import WorkbenchP4 as p4,WorkbenchP4Recheck as qc
    rows=bores.sequence(plan['process_lookup'])
    ev=spec(plan,rows)
    row,=rows
    wall=_source(state)
    info=state['planar_recut']=dict(version=1,status='review',reason='孔壁精修仍待复核',
                                    before=_evidence(folder,'original',state,plan))
    require(not state.get('auxiliary') and state['operations']==state['original_operations']
            and frame._bound_scan(state['original'],info['before'])
            and wall['feature']==ev['feature'] and wall['tool']==ev['tool']
            and state['original']['motion']['unresolved']==[],'孔壁精修前材料、过切或刀柄复核未通过')
    ev.update(parent_clsf_sha256=wall['clsf_sha256'],source=wall['source'],rough_entry=_entry(folder,state),
              face_tags=list(wall['geom_tags']))
    # An error here fails this entire isolated schedule. The caller rolls back
    # to its pre-generation undo mark, never a partial three-operation success.
    op=mill.make(ctx,nx,row,wall['source'],ev)
    params=nx.UF.UFSession.GetUFSession().Param
    params.SetIntValue(op.Tag,230,0)
    ev['cutcom']=params.AskIntValue(op.Tag,230)
    require(ev['cutcom']==0 and op.Name==ev['name'],'孔壁精修补偿模式或名称改变')
    op.SetUserAttribute('XC_FINISH_PARENT',-1,wall['name'],nx.Update.Option.Now)
    state['auxiliary']=[ev]
    if 'bore_feed_trial' in ctx:
        require('frame_path_event' not in ctx,'孔壁精修算前上下文冲突')
        ctx['frame_path_event']=ev
        try:
            ev.update(p4.checked_path(ctx,nx,op),retained=True)
        finally:
            ctx.pop('frame_path_event',None)
    else:
        ev.update(p4.checked_path(ctx,nx,op),retained=True)
    ev['raw_diagnostics']=ev['gouge']['diagnostics']['codes']
    require(rest.valid(ev) and ev['gouge']['diagnostics']['status']=='OBSERVED_NO_DIAGNOSTIC',
            '孔壁精修刀路、过切或刀柄检查异常')
    path=folder/(ev['name']+'.cls')
    ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
    ev['clsf_sha256']=qc.sha(path)
    tool,=[t for t in state['tools'] if t['source_id']==ev['tool']]
    ev['levels_mm']=mill.validate_path(path.read_text('gb18030').splitlines(),ev,tool)
    ev['circle']=_read(folder,ev,wall,state)
    ev['full']=qc.check_import(ctx['part'],nx,op,ctx['body'],ctx['fixtures'],folder/'csv_full')
    frame.require_guard(ev)
    ev.pop('source')
    ops.append(op)
    state.update(auxiliary=[ev],operations=[o.Name for o in ops])
    p4.verify(ctx,ops,nx,folder,'cleanup',state)
    info['after']=_evidence(folder,'cleanup',state,plan)
    ev['sections']=sections(folder,state,ev)
    info.update(status='clear',final=[v['stock'] for v in info['after']],
                reason='原表留量另做孔壁精修，核对整圆刀位、双档材料及五层 IPW 截面')
    state.update(final_verification='cleanup',retained_repair_count=1)
    verify(folder,state,plan)
    if 'bore_feed_trial' in ctx:
        _finish_feed_trial(ctx,nx,folder,state,ops)
    flush()
