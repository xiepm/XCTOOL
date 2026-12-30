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
    import WorkbenchProcess as process,WorkbenchStations as stations
    matches=[[g for g in groups if (stations.identity(g) if name=='SRC_PROGRAM' else g.Name)==name]
             for name in ('SRC_PROGRAM','SRC_MCS','SRC_WORKPIECE')]
    if not all(len(hit)==1 for hit in matches):return None
    program,mcs,wp=(hit[0] for hit in matches)
    if type(mcs).__name__!='OrientGeometry' or type(wp).__name__!='FeatureGeometry':return None
    if not wp.GetParent() or wp.GetParent().Tag!=mcs.Tag:return None
    view=nx.CAM.CAMSetup.View
    ops=[op for op in setup.CAMOperationCollection if under(op.GetParent(view.ProgramOrder),program)]
    if not ops or not any(process.identity(op).startswith(('SRC_','CV_')) for op in ops):return None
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


def _same_values(a,b,tol=1.e-8):
    if isinstance(a,bool) or isinstance(b,bool):return a is b
    if isinstance(a,(int,float)) and isinstance(b,(int,float)):
        return math.isfinite(a) and math.isfinite(b) and abs(a-b)<=tol
    if isinstance(a,dict) and isinstance(b,dict):
        return a.keys()==b.keys() and all(_same_values(v,b[k],tol) for k,v in a.items())
    if isinstance(a,(list,tuple)) and isinstance(b,(list,tuple)):
        return len(a)==len(b) and all(_same_values(x,y,tol) for x,y in zip(a,b))
    return a==b


def _normal_padding(before,after):
    """NX 2412 sometimes drops a symmetric .0025 mm face-box pad on reload.

    Only the reported box along the known normal of a Cartesian plane can
    change. Keep its support plane, in-plane extrema and orientation fixed.
    """
    if (before[1]!=22 or after[1]!=22 or not _same_values(before[1:4],after[1:4])
            or not _same_values(before[5:],after[5:])):return None
    for face in (before,after):
        if len(face[2])!=3 or len(face[3])!=3 or len(face[4])!=6:return None
        if not all(type(v) in (int,float) and math.isfinite(v) for group in face[2:5] for v in group):return None
    axis=max(range(3),key=lambda k:abs(before[3][k]))
    for face in (before,after):
        if any(abs(abs(v)-int(k==axis))>1.e-12 for k,v in enumerate(face[3])):return None
    if any(not _same_values(before[4][k],after[4][k]) for k in range(6) if k%3!=axis):return None
    plane=before[2][axis]
    def limits(face):return [face[4][axis],face[4][axis+3]]
    if not _same_values(limits(before),[plane-.0025,plane+.0025]):return None
    if not _same_values(limits(after),[plane,plane]):return None
    return axis


def _check_input(saved,actual,*,exact=None):
    """Tags are session-specific. Check the input frame, target and blank after reopening."""
    def geometry(body):
        # Preserve multiplicity and orientation of the complete UF face inventory.
        require(body['faces'] and all(len(face)==8 for face in body['faces']),'零件几何记录不完整')
        return body['bounds'],sorted((f[1:] for f in body['faces']))
    def shape(v):
        blank=dict(v['blank']) if v['blank'] else None
        if blank and 'body' in blank:blank['body']=geometry(blank['body'])
        return (v['contract'],v['mcs_name'],v['workpiece_name'],v['mcs_origin'],v['fixture_offset'],
                v['clearance'],blank,geometry(v['body']))
    a,b=shape(saved),shape(actual)
    if _same_values(a,b):return
    msg='工件几何、基准或毛坯与生成时不同，未重算'
    require(exact and _same_values(a[:-1],b[:-1]) and _same_values(a[-1][0],b[-1][0]),msg)
    ordered=lambda body:sorted(body['faces'],key=lambda f:f[1:])
    old,new=ordered(saved['body']),ordered(actual['body'])
    require(len(old)==len(new),msg)
    for prior,live in zip(old,new):
        if _same_values(prior[1:],live[1:]):continue
        axis=_normal_padding(prior,live)
        require(axis is not None,msg)
        bounds=exact(actual['body']['tag'],live[0])
        require(len(bounds)==6 and _same_values(bounds,live[4]),'重开后平面精确包络不一致，未重算')


def _independent_csv(state,plan,entries,read):
    """The isolated CSV route uses XC_CSV_* bindings, not indexed-builder attributes."""
    if all(q.get('native_builder') for q in entries.values()):return {}
    import WorkbenchCsvFrame as frame
    group=state.get('csv_frame') or {}
    steps=group.get('steps') or []
    catalog={e['name']:e for e in steps}
    require(not state['rows'] and not state.get('regions') and not state.get('multiside')
            and steps and group.get('production_release') is False and not group.get('failures')
            and group.get('planned')==len(steps)==len(catalog) and list(catalog)==state['original_operations']
            and not any('native_builder' in e for e in entries.values()),'缺少独立模板构建器或工序来源不完整')
    rows=[row for row in plan['process_lookup']['items'] if row.get('state')=='csv']
    if len(rows)>1:
        import WorkbenchRegionPlan as schedule
        if (all(r.get('kind')=='rounded_rectangular_pocket' for r in rows)
                or schedule.bore_milling(plan) or schedule.three_step_drilling(rows)):
            rows=frame.ordered(plan)
    planned=[(row['feature_id'],a) for row in rows for a in row['stages']]
    require([(e['feature'],e['source']) for e in steps]==planned,'独立模板的特征或原始行不符')
    children={e['name']:e for e in state.get('auxiliary',[])}
    if children:
        import WorkbenchBoreFinish as finish
        bore_child=finish.scope(plan)
        expected=[finish.spec(plan,rows)] if bore_child else frame.bound_finishes(plan,rows)
        require(len(expected)==len(children)==len(state['auxiliary'])
                and all(all(e.get(k)==v for k,v in spec.items())
                        for e,spec in zip(state['auxiliary'],expected,strict=True)),
                '底侧精修的原表、区域或顺序与计划不符')
    repair=None
    if state.get('repair'):
        import WorkbenchCsvIsland as island
        repair=island.verify_repair(plan,state,read)
        require(repair['name'] not in catalog and repair['name'] in entries,'补铣工序标识冲突或缺失')
        children[repair['name']]=repair
    for k,e in entries.items():
        require(e['retained'] and not e.get('error') and re.fullmatch('[a-f0-9]{64}',e['clsf_sha256'])
                and (re.fullmatch(r'CV_\d+_\d+',k) if k in catalog else k in children),'独立模板缺少实际刀位 '+k)
        read(k+'.cls',e['clsf_sha256'])
        frame.require_guard(e)
        if k in catalog:
            a=e['source']
            require(e==catalog[k] and not e.get('derived_from') and e['builder']==a['nx_builder']
                    and all(re.fullmatch('[a-f0-9]{64}',a[q]) for q in ('csv_sha256','row_sha256','native_sha256'))
                    and type(a['line']) is int and a['line']>0,'独立模板来源与构建器不符 '+k)
            if e['builder']=='PointToPointBuilder':
                require(e.get('solid_tool',{}).get('loaded') is True,'孔工序缺少实体刀具 '+k)
            if 'inherited' in e:
                import WorkbenchCsvBores as bores
                bores.verify_preceding(e,catalog,state['operations'])
        elif repair and k==repair['name']:
            require(e==repair,'缺口补铣回执被替换')
        else:
            parent=catalog.get(e.get('derived_from'))
            valid=finish.closes if bore_child else frame.closes_bound_pocket
            require(parent and valid(state,parent) and e==children[k],
                    '独立补加工缺少原始工序及双档材料验证 '+k)
    return catalog


def _opposed_checkpoint(state,read):
    if (state.get('multiside') or {}).get('strategy')!='opposed':return None
    return _initial_checkpoint(state,read)


def _side_checkpoint(state,read,audit):
    """Do not change the replay method for older non-IPW prismatic programs."""
    rows=[v for v in audit['operations'] if v['id']=='REST_LANDS']
    if not rows:return None
    require(len(rows)==1,'侧面清根不能重复')
    row=rows[0]
    modes=[v.get('value') for v in row['native'] if v['id']==351]
    require(len(modes)==1 and type(modes[0]) is int and modes[0] in (0,1),'无法确认侧面清根的毛坯模式')
    if not modes[0]:return None
    import WorkbenchMultiside as ms
    order=state['operations']
    rest=[v for v in state['auxiliary'] if v['name']=='REST_LANDS']
    require(len(rest)==1 and rest[0].get('retained') is True and not rest[0].get('face_tags')
            and row['record']['builder']=='CavityMillingBuilder' and row['record']['kind']=='flat'
            and order.count('REST_LANDS')==1
            and ms.side_rest_chain(state,rest[0]['axis'],order[:order.index('REST_LANDS')],rest[0]['guard_tag']),
            '侧面清根与原装夹、切削范围或前序刀路不一致')
    return _initial_checkpoint(state,read)


def _initial_checkpoint(state,read,*,slot=False):
    """Bind the original swept stock, exact CAM prefix and approved numerical profile."""
    import WorkbenchMaterial as material
    initial=json.loads(read('original/material.json',None))
    prefix=state.get('original_operations')
    order=state['operations']
    original=state.get('original',{})
    digest=original.get('mesh',{}).get('file_sha256')
    require(isinstance(prefix,list) and 0<len(prefix)<len(order) and order[:len(prefix)]==prefix
            and state.get('final_verification')=='cleanup'
            and [r['name'] for r in initial['operations']]==prefix
            and all(r['status']=='GENERATED' for r in initial['operations'])
            and original.get('status')==initial.get('status')=='MESH_GENERATED'
            and initial.get('production_release') is False
            and re.fullmatch('[a-f0-9]{64}',digest or '')
            and initial['mesh']['file_sha256']==digest,'正反面中间毛坯或工序顺序不符')
    read('original/final_ipw.json',digest)
    profile=material.exterior_initial_profile() if slot else material.multiside_initial_profile()
    require(initial.get('profile')==profile,'中间毛坯精度与本版不符')
    return len(prefix),profile


def _multiview_trace(state,plan,info,pre):
    """Reconcile three tool directions with the original physical supports and hole faces."""
    from types import SimpleNamespace
    import WorkbenchMultiside as ms,WorkbenchMachine as machine,WorkbenchStations as stations
    from WorkbenchCurrent import source_entries
    from WorkbenchLabels import station
    from WorkbenchFixedReport import setup_label
    job=state.get('multiside')
    require(job and 'strategy' not in job and 'REST_BOSS' in info['operations'],
            '三向加工工序与原装夹策略不一致')
    lookup=plan['process_lookup']
    names=info['operations']
    require([v['record']['name'] for v in pre['items'] if not v['conditional'] or v['record']['name'] in names]==names
            and job['items']==[v for v in lookup['items'] if v['level']=='P5'],
            '三向加工原工序顺序或加工区域不一致')
    # verify_result only uses Name, before renaming. Replay those original keys
    # against the saved NX motion evidence, never volatile live tags after reopen.
    machine.verify_result(lookup['context'],state,[SimpleNamespace(Name=k) for k in names])
    labels=stations._trace(info)
    frames={tuple(f['axis']):f for f in job['fixtures']}
    groups=info['stations']
    require(len(groups)==job['fixtures'][-1]['station'],'三向加工实际装夹次数变化')
    for f in frames.values():
        n=f['station']
        group=groups[n-1]
        require(stations.direction(group['support'])==tuple(f['support'])
                and group['id']==station('',n,f['support']).partition('（')[0],
                '三向加工支承与程序组不一致')
    owner={k:g['ordinal'] for g in groups for k in g['operations']}
    axes={k:axis for axis in frames for k,_ in ms._legacy_mills(axis)}
    chain=[]
    for row in state['rows']:
        axis=stations.direction(row['axis'])
        require(row['status']=='PATH' and axis in frames and len(row['native'])==2,'三向孔工序不完整')
        for step in row['native']:
            key=step['name']
            ev,=step['attempts']
            target,=step['targets']
            seg=ev['segment']
            require(key not in axes and ev['name']==key and step['status']=='CHECKED' and ev['retained'] is True
                    and seg==target['segment'] and ev['native_feature']['face_tag']==seg['face_tag']
                    and stations.direction(ev['setup_axis'])==axis
                    and stations.direction(seg.get('backing',axis))==tuple(frames[axis]['support']),
                    '三向孔工序与实际孔壁、支承或刀轴不符 '+key)
            axes[key]=axis
            chain.append((row,step,None,seg))
    for ev in source_entries(state):
        k=ev['name']
        require(k in axes and stations.direction(ev['axis'])==axes[k]
                and labels.get(k)==setup_label(axes[k]) and owner[k]==frames[axes[k]]['station'],
                '三向加工刀轴或所属程序组不符 '+k)
    # Cross-check the original NX Parametric recognition, including the cone
    # faces. A drill builder's native_feature.feature_tag can legitimately be 0.
    targets=ms.legacy_bore_targets(plan,job,state['rows'],chain)
    if 'bound_bores' in job:
        bound=job['bound_bores']
        seen=set()
        require(isinstance(bound,dict) and set(bound)=={str(t) for g in targets.values() for tags in g for t in tags},
                '三向加工预绑定孔面集合不符')
        for group in targets.values():
            for tags in group:
                ids=[bound[str(t)] for t in tags]
                require(all(type(v) is int and v>0 and v==ids[0] for v in ids) and ids[0] not in seen,
                        '三向预绑定孔特征缺失、拆分或重复')
                seen.add(ids[0])


def _multiview_checkpoint(state,read,audit):
    """Replay back-side cleanup from the stock saved right after back roughing."""
    import WorkbenchMultiside as ms
    job=state['multiside']
    names=state['operations']
    by_id={row['id']:row for row in audit['operations']}
    required=['SRC_BACK']+(['REST_LANDS'] if 'REST_LANDS' in names else [])
    require(len(by_id)==len(audit['operations']) and all(n in by_id for n in required),
            '反面在制品工序缺失或重复')
    def native(row,code):
        values=[v.get('value') for v in row['native'] if v['id']==code]
        require(len(values)==1,'反面在制品参数缺失或重复 '+str(code))
        return values[0]
    modes=[native(by_id[n],351) for n in required]
    require(all(type(v) is int and v in (0,1) for v in modes),'反面在制品模式异常')
    legacy=not any(modes) and 'bound_bores' not in job
    require((legacy or job.get('bound_bores') and all(modes)) and len(job['fixtures'])==3 and names[0]=='SRC_FRONT'
            and state['original_operations']==names[:names.index('SRC_BACK')+1]
            and names[len(state['original_operations'])-1:][:len(required)]==required,
            '反面在制品工序顺序或分界已变化')
    from WorkbenchPreflight import frame_keys
    axes=frame_keys(job['axes'],job['fixtures'])
    front,back,side=job['fixtures']
    require(axes[:2]==[ms.Z,ms.BACK] and axes[2] in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0))
            and tuple(front['support'])==ms.Z and tuple(back['support'])==ms.BACK
            and tuple(side['support'])==(ms.BACK if side['station']==2 else axes[2])
            and all(type(f['guard_tag']) is int and f['guard_tag']>0 for f in job['fixtures'])
            and front['guard_tag']!=back['guard_tag'] and front['guard_tag']!=side['guard_tag']
            and (side['guard_tag']==back['guard_tag'])==(side['station']==2),'三向装夹或支承不一致')
    expected={t for v in job['items'] if v['kind'] in ('mv_land','mv_slot') for t in v['dimensions']['seed_face_tags']}
    for name in required:
        step,=[v for v in state['auxiliary'] if v['name']==name]
        row=by_id[name]
        rec=row['record']
        limit=native(row,355)
        require(type(limit) in (int,float) and abs(limit-(0. if legacy else ms.MULTIVIEW_REST_MM))<1.e-8
                and all(type(rec.get(k)) in (int,float) and abs(rec[k])<1.e-8 for k in ('allowance','wall_stock','floor_stock'))
                and rec['builder']=='CavityMillingBuilder' and rec['kind']=='flat' and rec['ipw_check'] is True
                and step.get('retained') is True and tuple(step['axis'])==ms.BACK and step['guard_tag']==back['guard_tag']
                and (not step['face_tags'] if name=='SRC_BACK' else expected and set(step['face_tags'])==expected),
                '反面在制品参数、支承或清根范围不一致 '+name)
    return None if legacy else _initial_checkpoint(state,read)


def _stock_checkpoint(state,read,audit=None):
    """Reproduce stock available before a retained IPW-dependent cleanup.

    The fine confirmation sweep is a measurement. Its precision cannot
    substitute for the first upstream IPW used to generate the repair.
    """
    job=state.get('multiside')
    if ('channel_pair' in (job or {}) or 'channel_rough' in state or 'channel_rough_operations' in state or
            (job or {}).get('strategy')=='channel' and {'ROUGH_SIDE','FINISH_SIDE'}.intersection(state.get('operations',()))):
        import WorkbenchChannelProof as channel,WorkbenchIndexedEntry as entry
        require(job and job.get('strategy')=='channel' and audit is not None
                and state.get('final_verification')=='cleanup' and not (state.get('notch_ipw') or {}).get('retained'),
                '流道件分刀、在制品或复核依据不匹配')
        channel.check_chain(state,audit)
        raw=read('before_labels.cls',state['cleanup']['clsf_sha256'])
        checkpoints=entry.channel_checkpoints(state,read,raw)
        channel.stock(state,[json.loads(read('channel_rough/'+filename,None))
                             for filename in ('comparison.json','fine.json')])
        if job['channel_pair']['allowance']>=1.:channel.verify_reserve(state,read)
        return checkpoints
    # REST_BOSS is mandatory and unique to the unrouted three-view program.
    # Do not let a missing job, a null strategy or a different route skip IPW.
    multiview='REST_BOSS' in state.get('operations',[])
    if multiview or job and 'strategy' not in job:
        require(multiview and job and 'strategy' not in job and audit is not None
                and not (state.get('notch_ipw') or {}).get('retained'),'三向加工工序与在制品重算策略不一致')
        return _multiview_checkpoint(state,read,audit)
    if not (state.get('notch_ipw') or {}).get('retained'):
        if 'REST_BORE_01' in state.get('operations',[]):
            # Preserve the parent hole's IPW before regenerating the last circle.
            return _initial_checkpoint(state,read,slot=True)
        if state.get('regions') and any(re.fullmatch('REST_CORNER_[0-9]+',k) for k in state.get('operations',[])):
            import WorkbenchSlotCorner as corner
            corner.replay(state,audit)
            return _initial_checkpoint(state,read,slot=True)
        if audit is not None and (state.get('multiside') or {}).get('strategy')=='prismatic':
            if 'web' in state['multiside'] or {'ROUGH_SIDE','FINISH_SIDE'}.intersection(state['operations']):
                import WorkbenchWeb as web
                web.replay(state,read,audit)
                return _initial_checkpoint(state,read)
            import WorkbenchFloorPair as pair
            if pair.active(state['multiside']) or 'FINISH_FRONT' in state['operations']:
                pair.replay(state,read,audit)
                return _initial_checkpoint(state,read)
            return _side_checkpoint(state,read,audit)
        return _opposed_checkpoint(state,read)
    import WorkbenchCsvIsland as island,WorkbenchMaterial as material
    prefix=state.get('original_operations',[])
    repair,=state['repair']
    require(len(prefix)==5 and state['operations']==prefix+[island.OP]
            and state['final_verification']=='after' and not state.get('multiside')
            and repair['name']==island.OP and repair['retained'] is True
            and repair['source']==island.RULE and repair['feature_id']==island.FEATURE,
            '缺口补铣的原表与补加工顺序不符')
    original=state['original']
    record=json.loads(read('original/material.json',None))
    digest=original['mesh']['file_sha256']
    require(original['status']==record['status']=='MESH_GENERATED'
            and record['production_release'] is False and record['checkpoint_removed'] is True
            and record['cache_reset']['status']=='CLEARED' and record['cache_reset']['paths_unchanged'] is True
            and [e['name'] for e in record['operations']]==prefix
            and all(e['status']=='GENERATED' for e in record['operations'])
            and re.fullmatch('[0-9a-f]{64}',digest) and digest==record['mesh']['file_sha256']
            ==state['notch_ipw']['initial']['mesh']==original['residual']['mesh_sha256'],
            '缺口补铣前的中间毛坯未核实')
    read('original/final_ipw.json',digest)
    profile=material.exterior_initial_profile()
    ipw=profile['ipw']
    prefs=record['preferences']
    actual=prefs['native_readback']
    require(record['profile']==profile and prefs['profile']==ipw and prefs['restored'] is True
            and actual['IpwToleranceMode']=='1' and actual['VisualizeIpwModelRefinement']=='False'
            and float(actual['VisualizeChordalTolerance'])==ipw['chordal_tolerance_mm']
            and all(str(ipw['needle_count'])==actual['IpwNeedleCount'+level]
                    for level in ('Coarse','Medium','Fine')),'缺口补铣原毛坯精度不符')
    return len(prefix),profile


def _regenerate_bound(setup,selected,checkpoint):
    """Replay the bound stock at the original program boundary."""
    if not checkpoint:
        setup.GenerateToolPath(selected)
        return
    import WorkbenchMaterial as material
    # Existing routes have one boundary. The channel route builds input IPWs
    # once after facing and again after the side rougher, before the finisher.
    checkpoints=checkpoint if isinstance(checkpoint[0],tuple) else (checkpoint,)
    profiles={}
    previous=0
    for count,profile in checkpoints:
        require(type(count) is int and previous<count<len(selected),'中间毛坯分界不在本批工序内')
        profiles[count]=profile
        previous=count
    _,preferences=material._runtime()
    # Only clear derived IPWs of this checked program. Do not delete permanent
    # faceted bodies, unrelated operations or user geometry in the work part.
    setup.Delete3dWorkpieces(selected)
    for i,op in enumerate(selected,1):
        setup.GenerateToolPath([op])
        require(material.valid_path(op),'原位重算未生成有效刀路 '+op.Name)
        if i in profiles:
            with preferences(dict(execution=dict(numerical_profile=profiles[i]))):
                setup.Delete3dWorkpieces(selected[:i])
                for prior in selected[:i]:
                    possible,reason=prior.CanGenerateIpw()
                    require(possible,'中间毛坯无法生成 '+prior.Name+' '+str(reason))
                    prior.GenerateIpw(True,True)
                    require(material.valid_path(prior),'中间毛坯生成后刀路无效 '+prior.Name)


def _read_recalculation(folder,event=None):
    """Cross-bind the original current-part evidence, not just a program prefix."""
    import hashlib
    import WorkbenchCurrent as current,WorkbenchProcess as process,WorkbenchRegionPlan as guard
    def read(name,digest):
        path=folder/name
        require(path.is_file() and path.resolve()==path,'重算缺少独立原始记录 '+name)
        data=path.read_bytes()
        if digest is not None:
            require(hashlib.sha256(data).hexdigest()==digest,'原始文件已改变 '+name)
        return data
    info=json.loads(read('current.json',None))
    if event is not None:
        from pathlib import Path
        require(Path(event['receipt']).resolve()==folder/'current.json' and event['result']==info,
                '当前任务与工程回执不一致')
    if 'stages_sha256' in info:
        require(isinstance(info['stages_sha256'],str) and re.fullmatch('[a-f0-9]{64}',info['stages_sha256']),
                '工序原始记录摘要无效')
    state=json.loads(read('stages.json',info.get('stages_sha256')))
    plan=json.loads(read('plan.json',None))
    process.check_config(plan)
    for key in ('parameters','preflight','comparison','prepath','named_cls','report'):
        require(re.fullmatch('[a-f0-9]{64}',info.get(key+'_sha256') or ''),'缺少重算依据 '+key)
    read('report.html',info['report_sha256'])
    if 'coverage_sha256' in info:
        require(re.fullmatch('[a-f0-9]{64}',info['coverage_sha256'] or ''),'缺少工艺覆盖摘要')
        coverage_record=json.loads(read('coverage.json',info['coverage_sha256']))
        if coverage_record.get('cross_checks') or any(row.get('cut_samples') for row in coverage_record.get('regions',[])):
            import WorkbenchCoverage
            require(coverage_record==WorkbenchCoverage.audit(plan,state,info,folder=folder),
                    '逐道毛坯或分区证据与原始批次不一致')
    audit=json.loads(read('parameters.json',info['parameters_sha256']))
    if 'channel_pair' in (state.get('multiside') or {}):
        import WorkbenchChannelProof as channel
        channel.check_request(state,plan,audit)
    pre=json.loads(read('preflight.json',info['preflight_sha256']))
    comparison=json.loads(read('preflight_comparison.json',info['comparison_sha256']))
    require(all(x.get('production_release') is False for x in (info,state,pre,audit,comparison))
            and info['status']=='review' and state['status']=='REVIEW' and audit['part']==info['part_name'],
            '仅允许重算未放行的原工程试算记录')
    require(pre['allowed'] is True and pre['simulation_only'] is True and not pre['errors']
            and pre['summary']==state['preflight']==info['preflight'] and pre['summary']['errors']==0
            and state['preflight_sha256']==info['preflight_sha256']
            and comparison['simulation_only'] is True and comparison['summary']==info['preflight_comparison']
            and all(comparison['summary'][k]==0 for k in ('missing','extra','tool_changes','numeric_changes',
                'unread','subtype_changes','context_changes','new_errors','actual_errors')),
            '原工艺预检或算后对照有缺项、错误或参数偏差')
    names,labels=info['operations'],info['labels']
    steps=current.source_entries(state)
    entries={v['name']:v for v in steps}
    tools={v['source_id']:v for v in state['tools']}
    rows=audit['operations']
    require(names and names==state['operations']==[v['id'] for v in rows]
            and len(names)==len(entries)==len(steps)==len(set(labels.values())) and set(names)==set(entries)==set(labels)
            and len(tools)==len(state['tools']) and info['stations'] and info['program']['id']=='SRC_PROGRAM'
            and audit['summary']==info['parameter_summary'] and audit['summary']['errors']==0
            and audit['summary']['count']==len(names),'双语工序、装夹或参数范围不一致')
    csv=_independent_csv(state,plan,entries,read)
    if csv:
        reasons=current.verify_hole_chain(folder,state,plan)
        require(not reasons,'原孔加工回执不完整 · '+' / '.join(reasons))
    for row in rows:
        k,record=row['id'],row['record']
        uid=entries[k]['tool']
        require(k==record['name'] and labels[k]==row['label'] and not row['assessment']['errors']
                and uid and not uid.startswith('virtual:') and uid==record['tool_id'] and uid in tools
                and tools[uid]['name']==record['tool']
                and entries[k]['builder' if csv else 'native_builder']==record['builder'],
                '原始参数、刀具或工序标识不符 '+k)
    read('prepath.json',info['prepath_sha256'])
    require(guard.compare_bound(folder,state,audit)==info['prepath_sha256'],'原算前参数不一致')
    final=state['final_verification']
    require(final in ('original','cleanup','before','after'),'未知刀位验证阶段')
    require(re.fullmatch('[a-f0-9]{64}',state[final].get('clsf_sha256') or ''),'缺少原始刀位摘要')
    original=read('before_labels.cls',state[final]['clsf_sha256'])
    require(original==read(final+'.cls',state[final]['clsf_sha256']) and
            [k.decode('ascii') for k in re.findall(rb'(?m)^TOOL PATH/([^,\r\n]+),TOOL,',original)]==names,
            '原始刀位顺序不符')
    import WorkbenchNativeDrill as native_drill
    native_drill.verify_feeds(state,audit,original,plan=plan,historical=True)
    import WorkbenchIndexedEntry as entry
    require(entry.verify(state,plan,audit,original,historical='indexed_entry' not in info,folder=folder)==info.get('indexed_entry'),
            '螺旋接近复核结果不符')
    if state.get('profile'):
        import WorkbenchRadialEntry as radial
        radial.trace(state,plan,audit,entries,original,replay=True)
    named=read('named.cls',info['named_cls_sha256'])
    process.verify_headers(original,named,labels)
    if 'REST_BOSS' in names or state.get('multiside') and 'strategy' not in state['multiside']:
        _multiview_trace(state,plan,info,pre)
    return dict(folder=folder,info=info,state=state,plan=plan,audit=audit,entries=entries,tools=tools,named=named,csv=csv,
                original=original,
                checkpoint=_stock_checkpoint(state,read,audit))


def _recalculation_receipt(part,session,batch_directory):
    from pathlib import Path
    if batch_directory is None:
        import WorkbenchActions as actions,WorkbenchLive as live,WorkbenchCurrent as current
        import WorkbenchStrategy as strategy
        task=actions.load_task(actions.task_path(live,part))
        folder=current.report_file(task,live.XC).parent
        refs=_read_recalculation(folder,task['xc_last_execution'])
        require(str(part.Leaf)==refs['info']['part_name'],'原始工程名称不符，未重算')
        require(strategy.context(part,task)==refs['plan']['process_lookup']['context'] and not strategy.rear(task),
                '机床、装夹或材料已变化，未重算')
        return refs
    require(session.IsBatch and part.FullPath,'指定回执目录仅用于批处理重开副本')
    return _read_recalculation(Path(batch_directory).resolve())


def _check_cutter(part,cutter,saved):
    fields=saved['parameters']
    require(cutter.Name==saved['name'],'刀具名称已变化 '+cutter.Name)
    if saved.get('catalog'):
        import WorkbenchCatalogCutters as catalog
        catalog.verify(cutter,saved['catalog'])
        factory=saved['catalog']['builder']
    elif saved.get('reamer'):factory='CreateDrillReamerToolBuilder'
    elif 'TlLowCorRadBuilder' in fields:factory='CreateTToolBuilder'
    elif 'TlPitchBuilder' in fields:
        factory='CreateDrillTapToolBuilder' if 'TlIncludedAngBuilder' in fields else 'CreateDrillThreadMillToolBuilder'
    elif 'TlPilotDiaBuilder' in fields:factory='CreateDrillCounterboreToolBuilder'
    elif saved.get('spot_drill'):factory='CreateDrillSpotdrillToolBuilder'
    elif 'TlPointAngBuilder' in fields:factory='CreateDrillStdToolBuilder'
    else:factory='CreateMillToolBuilder'
    b=getattr(part.CAMSetup.CAMGroupCollection,factory)(cutter)
    try:
        for k,value in fields.items():
            require(_same_values(float(getattr(b,k).Value),value,1.e-5),'刀具参数已变化 '+cutter.Name+' '+k)
        number=int(b.TlNumberBuilder.Value)
        require(number>0 and number==fields['TlNumberBuilder'],'刀号不符 '+cutter.Name)
        return number
    finally:b.Destroy()


def _check_csv_binding(part,nx,op,cutter,key,refs,by_id):
    import WorkbenchCsvFrame as frame,WorkbenchProcess as process
    ev=refs['entries'][key]
    if 'solid_tool' in ev:
        import WorkbenchP4Solid as solid
        solid.verify_reopen(op,nx,refs['folder'],ev,refs['tools'][ev['tool']])
    if key in refs['csv']:
        require(frame.verify_reopen(op,cutter,nx,refs['plan'],ev),'独立模板行、刀具或几何回读不符 '+key)
        return
    import WorkbenchCsvIsland as island
    if key==island.OP:
        require(island.verify_reopen(op,nx,refs['plan'],refs['state'],refs['folder']),
                '缺口补铣与回执不符')
        return
    # A zero-stock finish is a derived operation. Never give it credit as an
    # original CSV row or rely on a matching tool/operation name alone.
    import complex_cam as cc
    parent=refs['csv'][ev['derived_from']]
    src=parent['source']
    require(process.attr(op,'XC_FINISH_PARENT')==parent['name'] and
            all(process.attr(op,'XC_PARENT_'+k)==v for k,v in [
                ('TABLE',src['csv_sha256']),('LINE',str(src['line'])),('HASH',src['row_sha256']),
                ('TEMPLATE',src['native_sha256']),('FEATURE',parent['feature']),('TOOL',parent['tool'])]),
            '底侧补加工父工序不符 '+key)
    if key=='REST_BORE_01':
        require(nx.UF.UFSession.GetUFSession().Param.AskIntValue(op.Tag,230)==0
                and not process.attr(op,'XC_CSV_HASH')
                and frame.verify_reopen(op,cutter,nx,refs['plan'],dict(ev,source=src)),
                '孔侧精修区域、补偿或实际参数发生变化')
        return
    def binding(operation):
        b=part.CAMSetup.CAMOperationCollection.CreateBuilder(operation)
        try:
            require(type(b).__name__==ev['builder'],'底侧补加工构建器变化')
            return frame.snapshot(b,cc),cc._core._tags(b.CheckGeometry)
        finally:b.Destroy()
    before,guard=binding(by_id[parent['name']])
    after,actual_guard=binding(op)
    require(guard and guard==actual_guard and _same_values(after,dict(before,floor_stock=0.,side_stock=0.))
            and nx.UF.UFSession.GetUFSession().Param.AskIntValue(op.Tag,230)==0,
            '补加工目标、检查体、余量或刀补不一致 '+key)


def _check_native_parameters(key,old,new):
    # Raw UF object tags cannot be compared across NX sessions. Their presence
    # and array layout still have to match. The binding, geometry, hierarchy and
    # emitted motions are checked independently. 7431 is IPW Affected Time.
    def values(rows):
        result={}
        for field in rows:
            index=field['id']
            require(index not in result,'原生参数重复 '+key)
            kind=field.get('type')
            value=field.get('value')
            if 'value' in field:
                if kind==9:value=bool(value)
                elif kind==15:value=[value[0],list(map(bool,value[1]))]
                elif index==7431:value=None
            result[index]=(kind,field['inherited'],field.get('pending'),'value' in field,value)
        return result
    before,after=values(old),values(new)
    require(before and before.keys()==after.keys(),'原生参数清单不符 '+key+' '+str(sorted(before.keys()^after.keys())))
    def display(item):
        kind,inherited,pending,exists,value=item
        return ('继承' if inherited else '独立' if inherited is False else '未知')+'/'+str(kind)+' '+(
            repr(value)[:100] if exists else str(pending))
    # In NX 2412 UF125 and UF143 are measured results, not cutting inputs.
    # A save/reopen can round both by ~0.0000015 mm on unchanged CLSF.
    # Only two positively identified scalar lengths get this allowance.
    # The complete exported CLSF must still match byte for byte.
    derived={125:'Toolpath Length',143:'Toolpath Cutting Length'}
    def measured(rows):
        return {v['id'] for v in rows if v['id'] in derived and v.get('name')==derived[v['id']]
                and v.get('type')==16 and type(v.get('value')) in (float,int) and v['value']>0}
    lengths=measured(old)&measured(new)
    # Compare new, typed cutting/geometry evidence when the original receipt
    # has it. Older receipts still require the raw UF and full path checks.
    def views(rows):
        return {p['id']:{k:v for k,v in p['effective'].items() if k!='message'}
                for p in rows if p['id'] in (146,1690,2034,7247,7465,8100) and 'effective' in p}
    reread=views(new)
    def projected(index,prior):
        # R11f recorded the same mode/status but had no typed scalar for
        # some inactive tables. Compare every field the input had.
        live=reread.get(index)
        if not isinstance(live,dict):return live
        if (index in (1690,7247,7465) and prior.get('status')=='inactive'
                and 'fields' not in prior and 'mode' in prior and 'driver' in prior):
            return {k:v for k,v in live.items() if k!='fields'}
        if (index==8100 and prior.get('status')=='partial' and 'roles' not in prior
                and 'fields' in prior and prior.get('via')=='GetFeatureGeometry'):
            return {k:v for k,v in live.items() if k!='roles'}
        # Only the historical, blank current channel and the observed empty
        # array are compatible. New lists, order and read failures stay binding.
        if (index==2034 and prior==dict(via='ChannelName',status='partial',fields=dict(channel=''))
                and live.get('channel_ids')==[]):
            return {k:v for k,v in live.items() if k!='channel_ids'}
        return live
    changed=[key+' UF '+str(i)+' 生效状态或绑定变化' for i,v in views(old).items()
             if not _same_values(v,projected(i,v))]
    return changed+[key+' UF '+str(index)+' '+display(item)+' → '+display(after[index])
            for index,item in before.items()
            if not _same_values(item,after[index],1.e-5 if index in lengths else 1.e-8)]


def _check_recalculation(part,nx,selected,refs,*,independent_tail=0):
    import tempfile
    from pathlib import Path
    import WorkbenchStations as stations,WorkbenchMaterial as material,WorkbenchProcess as process
    import WorkbenchRegionPlan as guard
    info,entries=refs['info'],refs['entries']
    names=info['operations']
    require(names==[process.attr(op,process.ID) for op in selected],'工序身份或程序顺序已改变')
    stations.confirm(part,nx,selected,info)
    by_id=dict(zip(names,selected))
    seen,numbers={},set()
    for op,k in zip(selected,names):
        require(process.attr(op,process.TRIAL)=='REVIEW' and op.Name==info['labels'][k]
                and material.valid_path(op),'工序名称、试算标记或刀路状态异常 '+k)
        require(op.GetToolpathCuttingLength()>0 and _same_values(op.GetToolpathCuttingLength(),entries[k]['length'],1.e-4),
                '工序切削长度不一致 %s · 原 %.6f mm，当前 %.6f mm'%(info['labels'][k],entries[k]['length'],op.GetToolpathCuttingLength()))
        cutter=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        uid=process.attr(cutter,'XC_TOOL_SOURCE_ID')
        require(uid==entries[k]['tool'],'刀具来源变化 '+k)
        if refs['csv']:_check_csv_binding(part,nx,op,cutter,k,refs,by_id)
        else:require(process.attr(op,'XC_PARAMETRIC_BUILDER')==entries[k]['native_builder'],'原生构建器标识变化 '+k)
        if uid not in seen:
            number=_check_cutter(part,cutter,refs['tools'][uid])
            require(number not in numbers,'刀号重复 '+str(number))
            numbers.add(number)
            seen[uid]=cutter.Tag
        require(seen[uid]==cutter.Tag,'同一来源关联多个刀具 '+k)
    import WorkbenchCsvFrame as frame
    checked=set()
    records=(refs['state'].get('csv_frame') or {}).get('steps',[])+(refs['state'].get('auxiliary') or [])
    for ev in records:
        if 'start_point' not in ev or not ev.get('retained'):continue
        k=ev['name']
        require(k in by_id and k not in checked,'区域起点所属工序不符 '+k)
        checked.add(k)
        builder=part.CAMSetup.CAMOperationCollection.CreateBuilder(by_id[k])
        try:frame.verify_entry(builder,ev)
        finally:builder.Destroy()
    actual=process.inspect(part,nx,selected,refs['state'],refs['plan'],entries,info['labels'])
    require(not actual['summary']['errors'],'现场参数复核存在错误')
    if independent_tail:
        require([row['id'] for row in actual['operations']]==names,'末站重算缺少完整工序回读')
        _independent_stock(actual['operations'][-independent_tail:])
    # Older saved receipts may lack typed roles. The live builder must still
    # point at the planned wall both before and after NX regeneration.
    import WorkbenchNativeDrill as native_drill
    native_drill.verify_feeds(refs['state'],actual,refs['original'],plan=refs['plan'])
    require(guard.compare_bound(refs['folder'],refs['state'],actual)==info['prepath_sha256'],'现场算前参数不符')
    import WorkbenchNcmPair as witnesses,WorkbenchStations as stations
    pair=refs.get('ncm_pair')
    if pair:witnesses.check(pair,actual,refs['folder'],part)
    captions=stations.captions(info)
    changes=[]
    for old,new in zip(refs['audit']['operations'],actual['operations']):
        key=old['id']
        previous=(process.prior_cylinder_record(old) if old['record'].get('builder')=='CylinderMillingBuilder'
                  else process.prior_profile_record(old,new['record']))
        require(new['id']==key and not new['assessment']['errors'] and _same_values(previous,new['record']),
                '现场工艺参数不符 '+key)
        title=captions.get(key,key)
        if 'ncm' in old:require(_same_values(old['ncm'],new.get('ncm')),'进退刀或区域转移控制变化 '+title)
        changes.extend(_check_native_parameters(title,witnesses.reference(pair,old),new['native']))
    require(not changes,'原生参数变化 '+str(len(changes))+' 处 · '+'；'.join(changes[:30]))
    with tempfile.TemporaryDirectory(prefix='XC_check_') as temp:
        path=Path(temp)/'verify.cls'
        part.CAMSetup.OutputClsf(selected,'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
        require(path.read_bytes()==refs['named'],'本次刀位与原始双语刀位不一致')
    return actual


def _bound_recalculation(part,nx,batch_directory=None,ncm_pair=None,*,tail_hint=False,handoff=None):
    """Read the same receipt, live setup and program order for preview and execution."""
    import WorkbenchLive as live,xc_setup_binding as sb
    session=nx.Session.GetSession()
    require(part.Tag==session.Parts.Work.Tag==session.Parts.Display.Tag,'请先将目标零件设为显示及工作部件')
    setup=part.CAMSetup
    batch=output(setup,nx)
    require(batch,'未找到完整的 XCTOOL 工序组，请核对程序及几何视图')
    if tail_hint:
        # Avoid opening full material and coverage evidence for a single setup.
        require(len(batch[0].GetMembers())>1,'原程序只有一个装夹组')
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
    import WorkbenchProcess as process
    for op in ops:
        if re.fullmatch(r'REST_\d+',process.identity(op)):
            require(op.GetStringAttribute('XC_P4_RULE')==rest.RULE,'原补加工规则不符，未重算')
    try:
        if handoff is not None:
            import WorkbenchHandoff as continuation,WorkbenchLive as application
            require(batch_directory is None and ncm_pair is None and not tail_hint,'换向任务不能覆盖原始重算')
            refs=continuation._catalog(part,nx,application.XC,handoff)
        else:
            refs=_recalculation_receipt(part,session,batch_directory)
        if ncm_pair is not None:
            require(session.IsBatch and batch_directory is not None,'双模式复查仅限独立批处理副本')
            import WorkbenchNcmPair as witnesses
            refs['ncm_pair']=witnesses.load(ncm_pair,part,refs)
        def exact(body_tag,face_tag):
            body,=[v for v in part.Bodies if v.Tag==body_tag]
            face,=[v for v in body.GetFaces() if v.Tag==face_tag]
            return sb.exact_bounds(face,nx.UF.UFSession.GetUFSession(),face=True)
        _check_input(refs['plan']['workbench_binding']['setup']['setup_binding'],a,exact=exact)
    except (KeyError,TypeError,IndexError,OSError,ValueError) as exc:
        raise ValueError('无法核实原始工艺回执，未重算 · '+str(exc)) from exc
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
    return session,setup,source,refs,selected,snapshot,before


def _independent_stock(rows):
    # UF_PARAM_IPW_TYPE (351) = UF_PARAM_ipw_type_none (0). Missing, pending,
    # drilling-specific and unrecognized modes must never imply independence.
    for row in rows:
        modes=[v for v in row['native'] if v['id']==351]
        require(len(modes)==1 and modes[0]['type']==3 and 'pending' not in modes[0]
                and type(modes[0].get('value')) is int and modes[0]['value']==0,
                '末站无法排除在制品依赖，须整批重算 '+row['label'])


def _tail_scope(refs,selected,before):
    """Only an intact, independently generated last physical setup is eligible."""
    import WorkbenchIndexed as indexed,WorkbenchStations as stations
    info,state=refs['info'],refs['state']
    groups=info['stations']
    require(len(groups)>1 and len(selected)==len(before) and info.get('stages_sha256')
            and info.get('station_review') and not refs['csv'] and not refs.get('ncm_pair'),
            '仅支持有完整支承回执的独立多装夹程序')
    require(refs['checkpoint'] is None,'原程序依赖中间毛坯，须整批重算')
    stations._trace(info)
    last=groups[-1]
    count=len(last['operations'])
    require(0<count<len(selected) and last['operations']==info['operations'][-count:]
            and len({g['id'] for g in groups})==len(groups),'末站工序范围或装夹标识不明确')
    _independent_stock(refs['audit']['operations'][-count:])
    # Guard tags here belong to a single frozen receipt, never to a reopened
    # NX session. The current tree and support attributes are checked separately.
    mounts=state['multiside']['fixtures']
    review=info['station_review']
    require(len(mounts)==len(review),'原装夹与支承复核数量不符')
    for mount,visit in zip(mounts,review):
        require(all(mount[k]==visit[k] for k in ('station','axis','support','guard_tag'))
                and type(visit['replayed']) is int and visit['replayed']==len(visit['operations'])
                and all(refs['entries'][k]['guard_tag']==visit['guard_tag']
                        and refs['entries'][k]['axis']==visit['axis'] for k in visit['operations']),
                '原工序未逐道核实支承和刀轴，须整批重算')
    indexed.verify_clsf_frames(state,refs['original'])
    return last['label'],selected[-count:]


def review_recalculation(part,nx,*,tail_hint=False):
    """Validate the project before offering a calculation. Repeat on confirmation."""
    _,_,_,refs,selected,_,before=_bound_recalculation(part,nx,tail_hint=tail_hint)
    try:
        label,targets=_tail_scope(refs,selected,before)
        _check_recalculation(part,nx,selected,refs,independent_tail=len(targets))
        return label
    except Exception:
        # An unavailable optional choice must leave the existing full action intact.
        return None


def eligible_tail(part,nx):
    """A menu hint, never authority to generate. Do not pin, mark or change the part."""
    try:
        return review_recalculation(part,nx,tail_hint=True)
    except Exception:
        return None


def recalculate(part,nx,*,batch_directory=None,ncm_pair=None,station=None):
    """Refresh only a coherent XC program. Do not transplant parameters or create CAM objects."""
    import WorkbenchMaterial as material,WorkbenchProcess as process,WorkbenchRecut as rest
    session,setup,source,refs,selected,snapshot,before=_bound_recalculation(part,nx,batch_directory,ncm_pair)
    targets=selected
    independent=0
    if station is not None:
        label,targets=_tail_scope(refs,selected,before)
        require(station==label,'所选装夹与当前末站不符，请重新核对')
        independent=len(targets)
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,
            'XCTOOL 原位重算已有刀路' if station is None else 'XCTOOL 仅重算 '+label)
    try:
        # Check the entire batch twice, including byte-for-byte named CLSF.
        # Only the invocation of NX generation may be narrowed to a suffix.
        _check_recalculation(part,nx,selected,refs,independent_tail=independent)
        _regenerate_bound(setup,targets,refs.get('checkpoint'))
        require(part.Tag==session.Parts.Work.Tag==session.Parts.Display.Tag,'工作部件已变化')
        require(snapshot()[1]==before,'工序或关联发生变化')
        failed=[op.Name for op in selected if not material.valid_path(op)]
        require(not failed,'刀路无效或需重算 · '+', '.join(failed))
        if refs['csv']:
            # Recalculation invalidates the saved solid gouge result. Run
            # the original scope again with this job's isolated assemblies.
            import WorkbenchP4Solid as solid
            for op in selected:
                ev=refs['entries'][process.identity(op)]
                if 'solid_tool' not in ev:continue
                uid=ev['tool']
                trial=dict(ev)
                ctx=dict(tool_readback=[refs['tools'][uid]],solid_kits={uid:ev['solid_tool']},setup=setup)
                fresh=solid.check(ctx,nx,refs['folder'],trial,op,same_session=False)
                require(rest.valid(trial) and fresh['check_scope']==ev['gouge']['check_scope']
                        and fresh['gouges']==fresh['holder_collisions']==0,'重算后刀具装配或干涉检查异常 '+op.Name)
        _check_recalculation(part,nx,selected,refs,independent_tail=independent)
        remember(part,nx,source)
    except Exception as exc:
        session.UndoToMark(mark,None);session.DeleteUndoMark(mark,None)
        raise ValueError('本次重算已撤销 · '+str(exc)) from exc
    return source.Name,len(targets)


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
