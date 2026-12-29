"""Independent native full-part check of exported NX CLSF. Never replace source operations or diagnostics."""
from pathlib import Path
import WorkbenchMeasure as measure
import ctypes, hashlib, math, re, traceback

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def _native_entry(small,root,proof,step,block,params,body_tag,previous):
    """Join the single-operation replay to the actual contiguous CLSF batch."""
    from WorkbenchEntryAudit import _require as require
    key=step['name']
    require(not proof.get('error') and proof['allowances']==dict.fromkeys(
                ('PartStock','FloorStock','WallStock','CheckStock'),0.)
            and type(proof['cut_length']) in (int,float) and math.isfinite(proof['cut_length'])
            and proof['cut_length']>0 and all(len(x)==4 for x in proof['parent_readback'])
            and re.fullmatch(r'[A-Z0-9_]+',key) and proof['source']==key and proof['verified'] is True
            and proof['passed'] is True and proof['matched'] is True and proof['path_unchanged'] is True
            and proof['production_release'] is False and proof['transient_mesh'] is False
            and proof['original_codes']==[] and proof['part_tags']==[body_tag]
            and proof['guard_tags']==[step['guard_tag']] and proof['import_code']==0
            and len(proof['parent_readback'])==4
            and all(v[:2]==v[2:] for v in proof['parent_readback'][2:]), '原生回放工件、刀具或坐标不符 '+key)
    gouge=proof['gouge']
    require(not gouge.get('error') and gouge['check_scope']['parametric_tool'] is True
            and gouge['completed'] is True and gouge['native_status'] in ('1','Checked')
            and gouge['gouges']==gouge['holder_collisions']==0 and gouge['check_scope']['holder_requested']
            and gouge['diagnostics']['execution_observed'] and gouge['diagnostics']['codes']==[],
            '原生回放过切或刀柄结果待核 '+key)
    def read(role):
        raw=small(root/'current_full'/(key+'_'+role+'.cls'))
        expected=proof['original_clsf' if role=='before' else role+'_sha256']
        require(hashlib.sha256(raw).hexdigest()==expected, '原生回放刀位摘要不符 '+key+' '+role)
        return raw
    source=read('source')
    require(proof['motions']==sum(s.startswith(b'GOTO/') for s in source.splitlines())>=2
            and source==read('before')==read('after') and
            canonical(source.decode('gb18030'))==canonical(read('verification').decode('gb18030'))
            ==canonical(read('returned').decode('gb18030')), '原生回放前后运动变化 '+key)
    # NX emits LOAD on a standalone export even when the combined program
    # inherits it from the immediately preceding operation with the same tool.
    solo=source.splitlines()
    batch=(b'TOOL PATH/'+block).splitlines()
    load=b'LOAD/TOOL,%d,ADJUST,%d'%(params['TlNumberBuilder'],params['TlAdjRegBuilder'])
    identity=(step['tool'],load,solo[1])
    require([s for s in solo if s.startswith(b'LOAD/')]==[load]
            and solo.index(load)<next((i for i,v in enumerate(solo) if v.startswith(b'GOTO/')),0),
            '单道回放换刀不符 '+key)
    if load not in batch and previous==identity:
        solo.remove(load)
    require(solo==batch, '单道与整批刀位不一致 '+key)
    return identity


def saved_entry(folder,report,*,project_shoulders=False):
    """Read-only replay. Only an explicit controller request can stream incoming meshes."""
    try:
        return _saved_entry(folder,report,project_shoulders)
    except (KeyError,IndexError,TypeError,ValueError,AttributeError,ArithmeticError,OSError) as exc:
        raise ValueError('保存与重开进退刀证据待核 '+str(exc)) from exc


def _saved_entry(folder,report,project_shoulders):
    import json
    import WorkbenchP4Motion as motion
    import WorkbenchIndexedEntry as indexed
    import WorkbenchNcm as ncm
    from WorkbenchEntryAudit import _require as require
    root=Path(folder)
    def small(path):
        require(path.is_file() and not path.is_symlink() and path.stat().st_size<=2_000_000,
                '进退刀只读复核的文件缺失或超限 '+path.name)
        return path.read_bytes()
    report=json.loads(small(Path(report)))
    inputs=report['inputs']
    def bound(name):
        data=small(root/name)
        require(hashlib.sha256(data).hexdigest()==inputs[name], '重开输入摘要不符 '+name)
        return data
    state,plan,info,pre,pf,audit=[json.loads(bound(f+'.json')) for f in
        ('stages','plan','current','prepath','preflight','parameters')]
    order=state['operations']
    require(state['multiside'].get('web') and state['final_verification']=='cleanup'
            and all(v['production_release'] is False for v in (state,info,pre,pf,audit,report))
            and all(report[v] is True for v in ('input_unchanged','copy_unchanged','receipts_unchanged'))
            and report['regenerate_requested'] is True and report['encoding']==info['label_encoding']=='gb18030'
            and report['stations']==info['stations'] and report['program']==info['program']
            and report['prior_parameter_summary']==info['parameter_summary']
            and info['stages_sha256']==inputs['stages.json'] and info['parameters_sha256']==inputs['parameters.json']
            and all(state[k+'_sha256']==info[k+'_sha256']==inputs[k+'.json'] for k in ('prepath','preflight'))
            and all(v['allowed'] is True and v['simulation_only'] is True and v['errors']==[] for v in (pf,pre)),
            '算前或重开依据不完整')
    raw=bound('cleanup.cls')
    named=bound('named.cls')
    original=small(root/'original.cls')
    prefix=state['original_operations']
    require(raw==bound('before_labels.cls') and raw.startswith(original) and
            hashlib.sha256(original).hexdigest()==state['original']['clsf_sha256'] and
            [b.partition(b',TOOL,')[0].decode('gb18030') for b in original.split(b'TOOL PATH/')[1:]]
                ==prefix==order[:len(prefix)] and inputs['cleanup.cls']==state['cleanup']['clsf_sha256']
            and inputs['named.cls']==info['named_cls_sha256'], '原始前缀或保存刀位不一致')
    rows=audit['operations']
    records=[v['record'] for v in pre['items']]
    planned={v['record']['name']:v['record'] for v in pf['items']}
    labels=info['labels']
    require(order and len(set(order))==len(order)==len(planned)==len(pf['items'])
            and set(planned)==set(labels)==set(order) and len(set(labels.values()))==len(labels)
            and order==info['operations']==report['operations']==[v['id'] for v in rows]
            ==[v['name'] for v in records], '原生工序顺序或预检身份不一致')
    # Replace the operation token once per block. Nothing else may change.
    header,*blocks=raw.split(b'TOOL PATH/')
    require(len(blocks)==len(order),'原始刀位工序数量不符')
    relabelled=bytearray(header)
    for key,block in zip(order,blocks,strict=True):
        name,sep,body=block.partition(b',TOOL,')
        require(sep and name.decode('gb18030')==key,'原始名称或刀具头不符')
        relabelled.extend(b'TOOL PATH/'+labels[key].encode('gb18030')+sep+body)
    require(relabelled==named,'显示名之外的刀位发生变化')
    require(info['unresolved']==report['prior_unresolved'] and info['held']==report['prior_held']
            and info['pending']==report['prior_pending'], '原始待核清单不一致')
    require(indexed.verify(state,plan,audit,raw,folder=None)==info['indexed_entry'],
            '已存螺旋校核与重算不一致')
    for phase in ('reopened','regenerated'):
        observed=report[phase]
        require(observed['passed'] is True and observed['clsf_equal'] is True
                and observed['clsf_sha256']==inputs['named.cls'] and observed['order']==order
                and set(observed['checks'])==set(order) and observed['length_changes']==[],
                '重开或重算工序、刀位或长度不符 '+phase)
    require(all(report['regenerated'][k]==[] for k in
                ('status_changes','length_changes_vs_reopen','before_output_changes')),
            '重算状态或刀路长度变化')
    selected={s['name']:s for s in state['auxiliary'] if s.get('retained') is True}
    require(set(selected)==set(pre['ncm_sha256'])==set(indexed.targets(state)), '缺少唯一进退刀记录')
    replay=info['replay']
    direct=small(root/'current_full'/'checks.json')
    native_checks=json.loads(direct)
    require(hashlib.sha256(direct).hexdigest()==replay['sha256'] and
            replay['transient']==replay['pending']==[] and native_checks['production_release'] is False
            and native_checks['scope']=='current_session_3d_replay' and native_checks['reopened'] is False
            and native_checks['expected']==replay['passed']==order and set(native_checks['checks'])==set(order),
            '原生单道回放清单或摘要不符')
    previous=None
    helix_count=0
    for row,record,block in zip(rows,records,blocks,strict=True):
        key=row['id']
        if key not in selected:
            previous=None
            continue
        step=selected[key]
        native=row['record']
        proposal=planned[key]
        assessment=dict(errors=[],review=[])
        ncm.check(row['ncm'],native,assessment)
        require(not assessment['errors'] and row['ncm']['unread']==[]
                and row['ncm']['fields']['Root.CollisionCheck'] is True, '原生进退刀设置待核 '+key)
        require(row['label']==labels[key] and record['tool_id']==step['tool']
                and record['builder']==step['native_builder']=='CavityMillingBuilder'
                and record['source_name']==proposal['tool']
                and proposal['kind']=='flat' and proposal.get('point_angle') is None
                and record.get('point_angle') is None
                and all(k in record and measure.matches(k,v,record[k]) for k,v in proposal.items()
                        if k not in ('tool','conditional','point_angle'))
                and all(native[k]==v for k,v in record.items())
                and native['depth_basis']['clsf_sha256']==inputs['cleanup.cls']
                and not row['assessment']['errors'] and ncm.digest(row['ncm'])==pre['ncm_sha256'][key],
                '算前、原生参数或 NCM 不一致 '+key)
        helix_count+=ncm.verify_closed_helix(row['ncm'],native,block.decode('gb18030').splitlines())
        tool,=[t for t in state['tools'] if t['source_id']==step['tool']]
        evidence=native_checks['checks'][key]
        m=state['index_measurement']
        pos=order.index(key)
        require(len(m['geometry_tags'])==len(m['tool_tags'])==len(order)
                and evidence['parent_readback'][2][:2]==[tool['name'],tool['tag']]
                and m['tool_tags'][pos]==tool['tag']
                and evidence['parent_readback'][3][1]==m['geometry_tags'][pos],
                '原生工装、刀具或几何父组与同批记录不符 '+key)
        previous=_native_entry(small,root,evidence,step,block,
                               tool['parameters'],plan['analysis']['body_tag'],previous)
        for phase in ('reopened','regenerated'):
            ev=report[phase]['checks'][key]
            require(ev['valid'] is True and ev['label']==labels[key]
                    and all(ev[k]==record[k] for k in ('tool','tool_id','builder'))
                    and ev['number']==tool['parameters']['TlNumberBuilder']
                    and ev['length']==ev['expected_length']==step['length']
                    and ev['status']==ev['after_clsf'], '重开或重算工序身份、刀具或刀路长度不符 '+key)
    require(report['reopened']['checks']==report['regenerated']['checks']
            and len(report['density'])>=2
            and all(v['cls_equal'] is True and v['cls_sha256']==inputs['named.cls']
                    for v in report['density'].values()),
            '重算逐道记录或密度复核刀位不一致')
    if project_shoulders is True:
        import WorkbenchCutWitness as witness
        witness.shoulder_prefixes(state)
        bound('cleanup/material.json')
        require(state['stock_steps']['samples_sha256']==inputs['samples.json'],
                '重开回执与原始采样绑定不符')
    proof=motion.inspect(root/'cleanup.cls',state,plan['analysis']['bounds'],input_ipw=False,
                         project_shoulders=project_shoulders,
                         ncm_readback={row['id']:row['ncm'] for row in rows if row['id'] in selected})
    require((set(state['cleanup']['motion']['unresolved']) | set(state['original']['motion']['unresolved']))
            <=set(proof['unresolved']), '历史待核项须保留')
    _preserve_history(proof,state)
    proof['scope']+=(' 算前与原生 NCM 摘要、改名及重开重算刀位核对完成。'
                     f'{helix_count} 段下降弧的刀心轨道直径与原生驱动吻合。'
                     '重开报告未提供逐字段 NCM 回读。未作整件验收。')
    if project_shoulders is not True:
        proof['scope']+=' 未读取材料网格。'
    if (report['passed'] is not True or report.get('error')
            or any(v['flags'] is not False for v in report['density'].values())):
        proof['scope']+=' 来源整体未通过。'
    return proof


def canonical(text):
    """Only display colours, comments, and the transient operation name are non-motion."""
    data=[]
    for line in text.splitlines():
        if line.startswith(('PAINT/','$$')) or not line:continue
        if line.startswith('TOOL PATH/'):
            line='TOOL PATH/*,TOOL,'+line.split(',TOOL,')[1]
        data.append(line)
    if len([s for s in data if s.startswith('TOOL PATH/')])!=1 or data[-1]!='END-OF-PATH':
        raise ValueError('single complete CLSF required')
    return data

def cycle_motion(text,segment):
    """Only one co-axial drill, bore or countersink per block, GOTO and depth in the active MSYS."""
    if segment and segment.get('explicit_nx_drill'):
        from WorkbenchNativeDrill import linear_check
        return text,linear_check(text,segment)
    if 'CYCLE/' not in text:return text,None
    lines=text.splitlines()
    start,end=[i for i,s in enumerate(lines) if s.startswith('CYCLE/')]
    if lines[end]!='CYCLE/OFF':raise ValueError('unsupported cycle sequence')
    first,entry,last=[i for i,s in enumerate(lines) if s.startswith('GOTO/')]
    if not first<start<entry<end<last or not all(s.startswith(('GOTO/','PAINT/')) for s in lines[start+1:end]):
        raise ValueError('not a single drilling cycle')
    p,q,r=[list(map(float,lines[i][5:].split(','))) for i in (first,entry,last)]
    if (len(p)!=6 or p[3:]!=[0.,0.,1.] or len(q)!=3 or p[:2]!=q[:2] or p[:3]!=r
            or not all(math.isfinite(x) for x in p+q+r) or p[2]<=q[2]):
        raise ValueError('off-axis or incomplete cycle')
    values=lines[start][6:].split(',')
    num=r'(-?\d+(?:\.\d+)?)'
    standard=re.fullmatch(r'(DRILL|BORE),(?:DWELL,)?CLEAR,'+num+',FEDTO,'+num+',RTRCTO,AUTO,MMPM,'+num,','.join(values))
    countersink=re.fullmatch(r'DRILL,CSINK,CSKDIA,'+num+',TLANGL,'+num+',DWELL,CLEAR,'+num+',RTRCTO,AUTO,MMPM,'+num,','.join(values))
    deep=re.fullmatch(r'DRILL,DEEP,STEP,'+num+',CLEAR,'+num+',FEDTO,'+num+',RTRCTO,AUTO,MMPM,'+num,','.join(values))
    auto_deep=re.fullmatch(r'DRILL,DEEP,CLEAR,'+num+',FEDTO,'+num+',RTRCTO,AUTO,MMPM,'+num,','.join(values))
    if deep or auto_deep:
        if deep:step,clear,feedto,rate=map(float,deep.groups())
        else:
            step=0.
            clear,feedto,rate=map(float,auto_deep.groups())
        # DEEP has the same swept solid as a co-axial plunge and return. Check
        # the source's actual step, limit and register first. This does not
        # model controller timing or claim verification of a machine cycle.
        expected=segment.get('peck_mm') if segment else None
        mode_ok=(deep and expected and step>0 and abs(step-expected)<.000051 or
                 auto_deep and expected==0. and segment.get('inherited_deep') is True)
        if not (mode_ok and segment.get('axis')==[0.,0.,1.] and
                all(math.isfinite(z) for z in (step,clear,feedto,rate)) and
                abs(rate-segment['feed_mm_min'])<.000051 and
                len(segment['center'])==3 and all(math.isfinite(x)for x in segment['center'])):
            raise ValueError('deep drill peck, feed or access not verified')
    elif segment and 'peck_mm' in segment:raise ValueError('expected a deep drill cycle')
    elif standard:
        clear,feedto,rate=map(float,standard.groups()[1:])
    elif countersink:
        dia,angle,clear,rate=map(float,countersink.groups())
        if not 0<angle<180 or abs(dia-segment['countersink_diameter'])>.0001 or abs(angle-segment['angle'])>.0001:
            raise ValueError('countersink mismatch')
        feedto=-dia/2/math.tan(math.radians(angle/2))
    else:raise ValueError('unsupported cycle')
    if not (0<clear<=p[2]-q[2]+1.e-6 and feedto<0 and rate>0 and abs(feedto+segment['depth'])<.00015):
        raise ValueError('unverified depth or approach')
    ms,=[list(map(float,s[5:].split(','))) for s in lines if s.startswith('MSYS/')]
    if (deep or auto_deep) and (len(ms)!=9 or not all(math.isfinite(x) for x in ms) or
                 abs(math.hypot(*ms[3:6])-1.)>2.e-6 or abs(math.hypot(*ms[6:])-1.)>2.e-6 or
                 abs(sum(a*b for a,b in zip(ms[3:6],ms[6:])))>2.e-6):
        raise ValueError('invalid drill frame')
    origin,u,v=ms[:3],ms[3:6],ms[6:9]
    w=[u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3] for i in range(3)]
    axis=[u[2],v[2],w[2]]
    center=[o+sum(a*b for a,b in zip(row,q)) for o,row in zip(origin,(u,v,w))]
    if len(ms)!=9 or not all(math.isfinite(x)for x in ms) or math.dist(axis,segment['axis'])>.000001 or math.dist(center,segment['center'])>.0002:
        raise ValueError('cycle frame mismatch')
    def point(d):return 'GOTO/%.4f,%.4f,%.4f'%(q[0],q[1],q[2]+d)
    approach=point(clear)
    expanded=['RAPID',approach,'FEDRAT/MMPM,%.4f'%rate,point(feedto),'RAPID',approach]
    details=dict(source=lines[start],entry=q,axis=axis,feedto=feedto,clear=clear,rate=rate)
    if deep or auto_deep:details.update(peck_mm=step if deep else None,scope='coaxial_swept_volume_only',machine_cycle_verified=False)
    return '\n'.join(lines[:start]+expanded+lines[end+1:])+'\n',details

def backing_box(bounds,axis):
    """Same 10 mm backing plate and 6 mm lift as the nominal +Z setup."""
    if (len(bounds)!=6 or len(axis)!=3 or not all(map(math.isfinite,[*bounds,*axis]))
            or any(bounds[i]>=bounds[i+3] for i in range(3))):
        raise ValueError('invalid part bounds or direction')
    dim=max(range(3),key=lambda i:abs(axis[i]))
    if abs(abs(axis[dim])-1)>1.e-7 or any(abs(axis[i])>1.e-7 for i in range(3) if i!=dim):
        raise ValueError('no verified backing plate for an oblique approach')
    lo=[b-10. for b in bounds[:3]]
    size=[bounds[i+3]-bounds[i]+20. for i in range(3)]
    lo[dim]=bounds[dim]-16. if axis[dim]>0 else bounds[dim+3]+6.
    size[dim]=10.
    return lo,size

def oriented_box(bounds,axis):
    """Enclose the AABB in the setup frame, separated by 6 mm at its low end."""
    import WorkbenchP4 as p4
    if (len(bounds)!=6 or len(axis)!=3 or not all(map(math.isfinite,[*axis,*bounds]))
            or abs(math.hypot(*axis)-1.)>1.e-7 or any(a>=b for a,b in zip(bounds,bounds[3:]))):
        raise ValueError('invalid setup frame')
    basis=(*p4.axes(axis),axis)
    lo=[sum(x*bounds[i+(3 if x<0 else 0)] for i,x in enumerate(d)) for d in basis]
    size=[20.+sum(abs(x)*(bounds[i+3]-bounds[i]) for i,x in enumerate(d)) for d in basis[:2]]+[10.]
    origin=[sum((a-margin)*d[i] for a,margin,d in zip(lo,(10.,10.,16.),basis)) for i in range(3)]
    return basis,origin,size


def direction_guard(part,nx,body,axis):
    import NXOpen.Features,NXOpen.UF
    box=nx.UF.UFSession.GetUFSession().ModlGeneral.AskBoundingBox
    bounds=list(box(body.Tag))
    basis,lo,size=oriented_box(bounds,axis)
    aligned=any(abs(d)==1. and sum(abs(x) for x in axis)==1. for d in axis)
    if aligned:lo,size=backing_box(bounds,axis)
    builder=part.Features.CreateBlockFeatureBuilder(nx.Features.Feature.Null)
    try:
        builder.Type=nx.Features.BlockFeatureBuilder.Types.OriginAndEdgeLengths
        if not aligned:builder.SetOrientation(nx.Vector3d(*basis[0]),nx.Vector3d(*basis[1]))
        builder.SetOriginAndLengths(nx.Point3d(*lo),*[str(x) for x in size])
        builder.SetBooleanOperationAndTarget(nx.Features.Feature.BooleanType.Create,nx.Body.Null)
        feature=builder.CommitFeature()
        plate,=feature.GetBodies()
        plate.SetName('XC_TEMP_DIRECTION_CHECK')
        plate.Blank()
        if not aligned:
            import itertools
            vertices=[(v.X,v.Y,v.Z) for edge in plate.GetEdges() for v in edge.GetVertices()]
            for end in itertools.product(*[(0.,v) for v in size]):
                point=[lo[i]+sum(x*d[i] for x,d in zip(end,basis))for i in range(3)]
                if not plate.IsSolidBody or min(math.dist(v,point) for v in vertices)>.001:
                    raise ValueError('oblique plate orientation or size changed')
            return plate
        actual=list(box(plate.Tag))
        expected=lo+[a+b for a,b in zip(lo,size)]
        if not plate.IsSolidBody or math.dist(expected,actual)>.001:
            raise ValueError('directional backing plate readback failed')
        return plate
    finally:builder.Destroy()

def _restore_verification(session,mark,out):
    """Undo is cleanup only. Keep a preceding verification failure visible."""
    if out.get('error'):
        out['passed']=False
    try:
        session.UndoToMark(mark,None)
        session.DeleteUndoMark(mark,None)
    except Exception as exc:
        out['passed']=False
        previous=out.get('error') or ('导入前后刀位未匹配' if out.get('matched') is not True
                                     else '原生验证结果须重新核对')
        out['error']=previous+'\n撤销或清除验证标记失败 '+str(exc)
        # Do not allow a caller to continue with an uncertain work part.
        raise RuntimeError(out['error']) from exc


def check_import(part,nx,op,body,fixtures,folder,segment=None,*,form_tool=False):
    """Use a transient 3D verification operation in the same setup, with original tool and parents."""
    import complex_cam as cc,WorkbenchGouge as gg
    setup=part.CAMSetup
    oc=setup.CAMOperationCollection
    s=nx.Session.GetSession()
    from WorkbenchCurrent import allowed
    if not allowed(nx,part,folder) or part.Tag!=s.Parts.Work.Tag:raise ValueError('batch work part required')
    def parents(obj):return [obj.GetParent(getattr(nx.CAM.CAMSetup.View,z)) for z in ('ProgramOrder','MachineMethod','MachineTool','Geometry')]
    original=parents(op)
    out=dict(source=op.Name,parents=[p.Name for p in original],passed=False,production_release=False)
    folder=Path(folder)
    folder.mkdir(exist_ok=True,parents=True)
    a,b,c=[folder/(op.Name+'_'+t+'.cls') for t in ('source','verification','returned')]
    if any(p.exists()for p in (a,b,c)):raise ValueError('refuse to overwrite existing 3D evidence')
    def export(item,path):
        setup.OutputClsf([item],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
        return path.read_text('gb18030')
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'Verify exported NX path in 3D')
    try:
        source=export(op,a)
        out['source_sha256']=sha(a)
        if not source.startswith('TOOL PATH/'+op.Name+',TOOL,'):raise ValueError('CLSF source mismatch')
        text,info=cycle_motion(source,segment)
        out['cycle']=info
        if fixtures is None:
            if not info or tuple(info['axis'])!=tuple(segment['axis']):
                raise ValueError('drilling direction not verified')
            fixtures=[direction_guard(part,nx,body,info['axis'])]
        if form_tool:
            # CAVITY_MILL silently drops a MILL_USER_DEFINED parent on import.
            from WorkbenchThreadPlain import cutter
            expected_op,expected_tool=cutter(Path(folder).parent).identity
            if (op.Name!=expected_op or original[2].Name!=expected_tool or len(fixtures)!=1 or segment):
                raise ValueError('unexpected profile tool')
            template=('mill_planar','PLANAR_PROFILING')
        else:
            template=('mill_contour','CAVITY_MILL')
        check=oc.Create(*original,*template,nx.CAM.OperationCollection.UseDefaultName.FalseValue,'QC_'+op.Name)
        setup.SetTemplateStatus([check],False,False)
        with cc._core._builder(oc.CreateBuilder(check)) as cfg:
            if form_tool:
                if type(cfg).__name__!='PlanarMillingBuilder' or getattr(cfg,'PartGeometry',None):
                    raise ValueError('profile geometry must be inherited')
                cfg.FeedsBuilder.SpindleRpmToggle=1
                cc._core._value(cfg.FeedsBuilder,'SpindleRpmBuilder',3000.)
            else:
                cc._core._geometry_binding(cfg,'PartGeometry',[body])
            if fixtures and (not form_tool or getattr(cfg,'CheckGeometry',None)):
                # A new operation can inherit the parent's entire check set.
                # Reuse only an exact match. Recheck all tags after CLSF import.
                cc._core._geometry_binding(cfg,'CheckGeometry',fixtures)
            if not form_tool and getattr(cfg,'CutParameters',None) is None:
                raise ValueError('missing verification allowances')
            for k in ('PartStock','FloorStock','WallStock','CheckStock'):
                if getattr(getattr(cfg,'CutParameters',None),k,None):cc._core._length_value(cfg.CutParameters,k,0.,nx.CAM)
            cc._core._commit(cfg)
        text=text.replace('TOOL PATH/'+op.Name+',','TOOL PATH/'+check.Name+',',1)
        b.write_bytes(text.replace('\n','\r\n').encode('gb18030'))
        out['verification_sha256']=sha(b)
        load=ctypes.CDLL('libufun_cam.dll').UF_CLSF_import
        load.argtypes=(ctypes.c_uint,ctypes.c_char_p)
        load.restype=ctypes.c_int
        out['import_code']=load(part.Tag,str(b).encode('mbcs'))
        if out['import_code'] or not check.AskPathExists():raise ValueError('CLSF import')
        out["parent_readback"]=[(a.Name,a.Tag,b.Name,b.Tag)for a,b in zip(original,parents(check))]
        # NX assigns the temporary program and milling method when importing CLSF.
        # Tool, geometry, absolute path, and all four allowances must round-trip.
        if [p.Tag for p in parents(check)[2:]]!=[p.Tag for p in original[2:]]:raise ValueError('tool or MCS changed')
        if form_tool:
            with cc._core._builder(setup.CAMGroupCollection.CreateMillGeomBuilder(original[3])) as master:
                tags=cc._core._tags(master.PartGeometry)
                inherited=cc._core._tags(master.CheckGeometry)
                if inherited!=[x.Tag for x in fixtures]:
                    raise ValueError('inherited guard changed')
        with cc._core._builder(oc.CreateBuilder(check)) as cfg:
            if not form_tool:tags=cc._core._tags(cfg.PartGeometry)
            guard=(inherited if form_tool and not getattr(cfg,'CheckGeometry',None)
                   else cc._core._tags(cfg.CheckGeometry))
            out['part_tags']=list(tags);out['guard_tags']=list(guard)
            if set(tags)!={body.Tag} or set(guard)!={x.Tag for x in fixtures}:raise ValueError('geometry changed')
            out['allowances']={k:getattr(cfg.CutParameters,k).Value for k in ('PartStock','FloorStock','WallStock','CheckStock') if getattr(getattr(cfg,'CutParameters',None),k,None)}
            if any(v!=0 for v in out['allowances'].values()):raise ValueError('nonzero check allowance')
        back=export(check,c)
        out['returned_sha256']=sha(c)
        out['motions']=sum(l.startswith('GOTO/') for l in text.splitlines())
        out['matched']=canonical(text)==canonical(back) and out['motions']>=2
        out['cut_length']=check.GetToolpathCuttingLength()
        if form_tool:
            with cc._core._builder(oc.CreateBuilder(check)) as cfg:
                result=gg.check(setup,check,nx,holder=True,user_stock=True,stock=0.)
        else:
            result=gg.checked_operation(setup,check,nx,holder=True,legacy_user_stock=False)
        out['gouge']=result
        out['passed']=bool(out['matched'] and out['cut_length']>0 and result.get('completed') and
            result.get('native_status')in ('1','Checked') and result.get('gouges')==result.get('holder_collisions')==0 and
            not result['diagnostics']['codes'] and result['diagnostics']['execution_observed'] and
            result['check_scope']['holder_requested'] and result['check_scope']['parametric_tool'])
    except Exception:
        out['error']=traceback.format_exc()
    finally:
        _restore_verification(s,mark,out)
    return out


def _preserve_history(result,state):
    """A later replay cannot remove an operation from the original hold set."""
    from WorkbenchEntryAudit import _require as require
    order=state['operations']
    require(list(result['operations'])==order, '重读工序顺序不符')
    blocked=set(result['unresolved'])
    for phase,expected in (('original',state['original_operations']),('cleanup',order)):
        prior=state[phase]['motion']
        require(list(prior['operations'])==expected and set(prior['unresolved'])<=set(expected),
                '历史工序或待核清单不符 '+phase)
        for name,check in prior['operations'].items():
            if (name in prior['unresolved'] or check.get('error') or check.get('clear') is not True
                    or any(check.get(k,True) is not True for k in ('within_flute','reached','axis_match'))):
                current=result['operations'][name]
                reasons=[current.get('error'),phase+' 保留原待核 '+str(check.get('error') or name)]
                current.update(clear=False,error='。'.join(s for s in reasons if s))
                blocked.add(name)
    require(blocked<=set(order),'重读出现未知待核工序')
    result['unresolved']=[k for k in order if k in blocked]


def shoulder_readback(folder,*,review=None,reopen=None,input_ipw=False):
    """Read one exported batch. Return motion diagnostics and source holds.

    No file is rewritten. The optional mesh pass is for the controller
    only. A failed generation without parameters is still diagnosable.
    """
    import json
    import WorkbenchEntryAudit as entry
    import WorkbenchP4Motion as motion
    import WorkbenchCutWitness as witness
    require=entry._require
    root=Path(folder).absolute()
    require(root.resolve()==root and root.is_dir(),'回执目录不符')
    digests={}
    def small(p):
        require(p.is_file() and p.resolve()==p and p.stat().st_size<=2_000_000,
                '缺少小回执、链接或文件超限 '+p.name)
        raw=p.read_bytes()
        digest=hashlib.sha256(raw).hexdigest()
        require(digests.setdefault(p,digest)==digest,'复核中回执变化 '+p.name)
        return raw
    def read(p):
        return json.loads(small(p))
    state=read(root/'stages.json')
    plan=read(root/'plan.json')
    setup=plan['config']['setup_binding']
    names=state['operations']
    targets=witness.shoulder_prefixes(state)
    source=root/'cleanup.cls'
    raw=small(source)
    original=small(root/'original.cls')
    count=len(state['original_operations'])
    require(raw.startswith(original) and count>0 and names[:count]==state['original_operations']
            and [r.partition(b',TOOL,')[0].decode('gb18030')
                 for r in original.split(b'TOOL PATH/')[1:]]==names[:count]
            and digests[root/'original.cls']==state['original']['clsf_sha256']
            and digests[source]==state['cleanup']['clsf_sha256'], '整批与原始前缀刀位未绑定')
    small(root/'prepath.json')
    records,_=entry.bound_records(source,state,names,digests[source])
    holds=[]
    saved_sha=None
    if review is not None:
        gate=read(Path(review).absolute())
        meta=Path(gate['receipt']).absolute()
        require(meta.name=='run.json' and root.parent==meta.parent/'reports'/'Current'
                and gate['production_release'] is False, '生成回执不属于本批目录')
        log=read(meta)
        require(log['test']['key']==meta.parent.name and log['origin']==setup['mcs_origin']
                and log['blank']==setup['blank'] and gate['stage']==log['stage'],
                '生成回执工程、原点、毛坯或阶段不符')
        saved_sha=log.get('saved_sha256')
        if (log.get('error') or log.get('complete') is not True or log['stage']!='verify'
                or not isinstance(saved_sha,str) or not re.fullmatch(r'[0-9a-f]{64}',saved_sha)
                or gate['rc']!=0 or gate['input_unchanged'] is not True or gate['saved_verified'] is not True
                or log.get('operations')!=names or any(log.get(k)!=[] for k in ('held','pending','unresolved'))):
            error=str(log.get('error') or '未证明已完成保存').strip().splitlines()
            holds.append('原生成失败、回退或待核 '+(error[-1] if error else log['stage']))
    else:
        holds.append('未提交生成保存回执')
    snapshots={}
    if (root/'current.json').is_file() and (root/'parameters.json').is_file():
        info=read(root/'current.json')
        audit=read(root/'parameters.json')
        require(info['production_release'] is False and audit['production_release'] is False
                and info['stages_sha256']==digests[root/'stages.json']
                and info['parameters_sha256']==digests[root/'parameters.json']
                and info['prepath_sha256']==digests[root/'prepath.json']
                and [v['id'] for v in audit['operations']]==info['operations']==names,
                '保存参数、工序或阶段摘要不符')
        for i,key in targets:
            row=audit['operations'][i]
            require(all(k in row['record'] and row['record'][k]==v for k,v in records[key].items())
                    and row['record']['depth_basis']['clsf_sha256']==digests[source]
                    and not row['assessment']['errors'], '保存台肩参数或深度依据不符 '+key)
            snapshots[key]=row['ncm']
        if info['held'] or info['pending'] or info['unresolved'] or info['replay']['passed']!=names:
            holds.append('保存时尚有未完成工序')
    else:
        holds.append('缺同批保存参数，保留原始刀位诊断')
    if reopen is not None:
        path=Path(reopen).absolute()
        report=read(path)
        saved_entry(root,path)
        if review is not None and (not saved_sha or saved_sha!=report['source_sha256']):
            holds.append('生成保存件与重开来源摘要不符，不能合并验收')
        if (report['passed'] is not True or report.get('error')
                or any(v['flags'] is not False for v in report['density'].values())):
            holds.append('重开回执整体未通过')
    else:
        holds.append('未提交重开回执')
    result=motion.inspect(source,state,plan['analysis']['bounds'],input_ipw=input_ipw is True,
                          ncm_readback=snapshots)
    _preserve_history(result,state)
    for path in tuple(digests):
        small(path)
    result['scope']+=' 本批刀位诊断，保留原失败和待核，未作生产放行。'
    return result,tuple(holds)


def _main(argv=None):
    import argparse
    parser=argparse.ArgumentParser(description='双肩原始刀位和保存记录的只读诊断')
    parser.add_argument('folder',type=Path)
    parser.add_argument('--review',type=Path)
    parser.add_argument('--reopen',type=Path)
    parser.add_argument('--input-ipw',action='store_true',help='由主控显式读取当前批次的输入毛坯')
    args=parser.parse_args(argv)
    try:
        proof,holds=shoulder_readback(**vars(args))
    except (OSError,ValueError,TypeError,KeyError,IndexError,ArithmeticError,AttributeError) as exc:
        print('证据待核',exc)
        return 2
    print(proof['scope'])
    for key in proof['unresolved']:
        print(key,proof['operations'][key].get('error','待核'))
    for issue in holds:
        print(issue)
    return int(bool(holds or proof['unresolved']))


if __name__=='__main__':
    raise SystemExit(_main())
