"""Scoped +Z recutting on a verified planar subset. The original path and stock witnesses stay intact."""
import hashlib,json,math
from pathlib import Path
import WorkbenchP4 as p4

FINE=.06
RULE='XC-PLANAR-REST'
MODES={'closed_pocket':2.,'through_slot':1.,'side_through_notch':1.5,'through_profile':1.5}
def catalog(plan):
    kinds={r['kind']for r in plan['process_lookup']['items']if r['state']!='reference'}
    desired={v for k,v in MODES.items()if k in kinds}
    if 'closed_pocket'in kinds:desired.add(1.5)
    if 'open_pocket'in kinds:desired.add(2.)
    if 'boss_or_top_plane'in kinds:desired.add(6.)
    ref=plan['process_lookup']['tool_library']
    pool=p4.mills(ref)
    result={}
    for dia in sorted(desired,reverse=True):
        items=[t for t in pool if t['name']=='D%g-精'%dia]
        if len(items)!=1:continue
        t=items[0];d=t['dimensions_mm']
        if (t['sourcekind']=='flat' and t['sha256']==ref['sha256'] and t['selected_id'].startswith(ref['sha256']+':')
                and all(math.isfinite(d[k]) for k in ('D','FL','R','L')) and abs(d['D']-dia)<1e-6
                and abs(d['R'])<1e-6 and 0<d['FL']<=d['L']):result[dia]=t
    return result

def groups(plan):
    return [r for r in plan['process_lookup']['items'] if r['state']!='reference']

def scope(plan):
    return {str(t) for r in groups(plan)for t in r['face_tags']}

def stock(scan,tags):
    return {(t,i)for t in tags for i in scan['faces'][t]['stock']}

def permitted(scan,tags):
    return bool(scan and scan['missing']==0 and scan['boundary_or_nonmanifold_edges']==0 and tags
        and all(scan['faces'].get(t,{}).get('count')for t in tags))

def assignments(ctx,plan,scans,tools):
    tags=scope(plan)
    need={int(t) for q in scans for t,i in stock(q,tags)}
    b=ctx['bounds'];info=ctx['info']
    def wall(t):
        return info[t]['uf_type']==22 and abs(info[t]['normal'][2])<1e-6
    def exterior(t):
        f=info[t]
        return wall(t) and any(abs(abs(f['normal'][i])-1.)<1.e-6 and
            abs(f['bounds'][i]-b[i+(3 if f['normal'][i]>0 else 0)])<1.e-5 for i in [0,1])
    out={t for t in need if exterior(t)}
    # Group shared stock walls once. Never fall back to an empty (whole part) cut area.
    if out and plan['config']['stock_side']>0:
        owners=[r['feature_id']for r in groups(plan)if out.intersection(r['face_tags'])]
        yield owners,sorted(out),ctx['stock_tool'],'rough'
    for r in groups(plan):
        k=r['kind'];ids=r['face_tags'];owner=[r['feature_id']]
        wanted=(need-out).intersection(ids)
        if not wanted:continue
        if k=='open_pocket':
            area=[t for t in ids if not exterior(t)]
            if all(info[t]['uf_type']==22 for t in area):
                yield owner,area,tools.get(2.),'rough'
        elif k=='boss_or_top_plane':
            # Only the upper vertical face, never the floor, underside or cavity of an undercut.
            area=[t for t in sorted(wanted)if wall(t) and abs(info[t]['bounds'][5]-b[5])<.0001]
            if area:yield owner,area,tools.get(6.),'rough'
        elif k in MODES:
            area=[t for t in ids if wall(t)]
            if wanted.intersection(area):
                dia=MODES[k]
                if k=='closed_pocket' and len(area)>4:dia=1.5
                yield owner,area,tools.get(dia),'steep_finish'

def evidence(q,plan):
    tags=scope(plan)
    return dict(offset_mm=q['offset_mm'],samples=q['sample_count'],stock=q['stock'],
        associated=len(stock(q,tags)),missing=q['missing'],edges=q['boundary_or_nonmanifold_edges'],
        mesh=q['mesh_sha256'])

def fine(folder,stage,base):
    q=json.loads((folder/stage/'fine.json').read_bytes())
    if (q['mesh_sha256']!=base['mesh_sha256'] or q['offset_mm']!=FINE or
        q['boundary_or_nonmanifold_edges']!=base['boundary_or_nonmanifold_edges'] or
        {k:v['count']for k,v in q['faces'].items()}!={k:v['count']for k,v in base['faces'].items()}):
        raise ValueError('精细复核与原始网格或测点不一致')
    return q

def progress(before,after,plan,gate=permitted):
    tags=scope(plan)
    improved=False
    for old,new in zip(before,after,strict=True):
        if not gate(old,tags) or not gate(new,tags):return False
        if old['offset_mm']!=new['offset_mm'] or old['faces'].keys()!=new['faces'].keys():return False
        for t,face in old['faces'].items():
            nxt=new['faces'][t]
            if face['count']!=nxt['count'] or nxt['missing'] or face['missing']:return False
            if t not in tags and set(nxt['stock'])!=set(face['stock']):return False
            if set(nxt['stock'])-set(face['stock']):return False
        improved |= stock(new,tags)<stock(old,tags)
    return improved

def clean(result,plan):
    a=result.get('original',{})
    rows=result['rows'];csv=result.get('csv_frame',{})
    stage=[step for r in rows for step in r['native']]
    items=[t for st in stage for t in st['attempts']if t.get('retained')]+[t for t in csv.get('steps',[])if t.get('retained')]
    return bool(len(result['operations'])==len(items)==sum(len(r['stages'])for r in groups(plan))
        and all(s['status']=='CHECKED' for s in stage) and not csv.get('failures')
        and a.get('motion',{}).get('unresolved')==[] and all(valid(e) for e in items))

def valid(a):
    g=a['gouge']
    return bool(p4.positive(a) and a['length']>.0001 and g['diagnostics']['execution_observed']
        and not g['diagnostics']['codes'] and g['check_scope']['holder_requested'])

def require_recut_input(phase,entries,scans,caption):
    """Stock is expected before recutting. Name the evidence blocking a repair."""
    reasons=[]
    motion=phase.get('motion') or {}
    unknown=motion.get('unresolved')
    if unknown!=[]:
        if isinstance(unknown,list):
            for key in unknown[:3]:
                note=(motion.get('operations') or {}).get(key,{}).get('error')
                reasons.append(str(key)+' · '+str(note or '刀位净空待核')[:135])
        else:
            reasons.append('刀位复核结果缺失 · '+str(phase.get('clsf_error') or '请核查刀位文件')[:100])
    for ev in entries:
        if not valid(ev):
            reasons.append(str(ev.get('name') or '未命名工序')+' · 原生刀路、过切或刀柄检查未通过')
    if len(scans)!=2:
        reasons.append('缺少双档材料对照')
    for scan in scans:
        if scan['missing'] or scan['boundary_or_nonmanifold_edges']:
            reasons.append('偏距 %s mm · 疑似缺料 %s 点、异常边 %s 条'%(
                scan.get('offset_mm','?'),scan['missing'],scan['boundary_or_nonmanifold_edges']))
    if reasons:
        raise ValueError(caption+' · '+'。'.join(reasons[:4]))


def validate_path(block,box):
    pts=[[float(v)for v in line[5:].split(',')[:3]]for line in block.splitlines()if line.startswith('GOTO/')]
    if not pts or not all(len(p)==3 and all(map(math.isfinite,p))for p in pts):raise ValueError('补加工刀位为空或无效')
    # Region limits are absolute. Rest milling is currently limited to +Z.
    ms,=[list(map(float,line[5:].split(',')))for line in block.splitlines()if line.startswith('MSYS/')]
    if len(ms)!=9 or not all(map(math.isfinite,ms)):raise ValueError('补加工坐标系无效')
    u,v=ms[3:6],ms[6:]
    if (max(abs(u[2]),abs(v[2]),abs(math.hypot(*u)-1.),abs(math.hypot(*v)-1.),
            abs(sum(a*b for a,b in zip(u,v))),abs(u[0]*v[1]-u[1]*v[0]-1.))>1.e-6):
        raise ValueError('补加工需要绝对 +Z 坐标系')
    if min(ms[2]+p[2] for p in pts)<box[2]-.002:raise ValueError('补加工刀尖低于选定区域底界')

def recut(ctx,nx,folder,state,ops,plan,tools,flush,*,whole=False):
    info=state['planar_recut']=dict(version=1,status='review',reason='原工序或材料检查未通过')
    original=state['original']
    raw=original.get('residual')
    import WorkbenchWhole
    gate=WorkbenchWhole.precheck if whole else permitted
    if not (WorkbenchWhole.clean if whole else clean)(state,plan) or not gate(raw,scope(plan)):return
    before=[raw,fine(folder,'original',raw)]
    info['before']=[evidence(a,plan)for a in before]
    if not all(gate(q,scope(plan))for q in before):
        info['reason']='精细复核检出疑似缺料或异常边'
        return
    if not whole and not state['rows'] and state.get('csv_frame'):
        from WorkbenchCsvFrame import finish_bound_pocket
        if finish_bound_pocket(ctx,nx,folder,state,ops,plan,flush,before):return
    if not any(v['associated']for v in info['before']):
        info.update(status='clear',reason='原工序在两档采样下均未检出计划面残料')
        return
    jobs=list(assignments(ctx,plan,before,tools))
    if whole:jobs.extend(WorkbenchWhole.surface_jobs(ctx,plan,before,tools))
    if not jobs:
        info['reason']='残料没有满足方向和刀具约束的补加工方案'
        return
    import WorkbenchMaterial as mat
    s=nx.Session.GetSession()
    initial=len(ops)
    log=state['repair']=[]
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC planar rest batch')
    try:
        for owners,tags,tool,mode in jobs:
            name='REST_%02d'%(len(log)+1)
            axis=[0.,0.,1.]
            precise=mode=='precision'
            if mode=='lateral':
                mode='rough'
                axis=[0.,-1.,0.]
            if precise:
                mode='steep_finish'
                axis=WorkbenchWhole.direction(plan,owners[0])
            if not tags or not owners or not {str(t)for t in tags}<=scope(plan):raise ValueError('超出平面区域')
            if not tool or tool['selected_id']not in ctx['tools']:raise ValueError('选中刀库缺少唯一可用的清角刀')
            box=[(min if i<3 else max)(ctx['info'][t]['bounds'][i]for t in tags)for i in range(6)]
            if tool['dimensions_mm']['FL']<ctx['bounds'][5]+plan['config']['stock_top']-box[2]-.0001:
                raise ValueError('刃长不足')
            a=dict(feature_id=owners[0],owners=owners,name=name,tool=tool['selected_id'],mode=mode,
                face_tags=tags,limits=box,retained=False)
            log.append(a)
            item=dict(face_tags=tags,feature_id=owners[0],axis=axis,rule=RULE,precision_wall=precise,
                      flanks=precise and any(r['kind']=='inverted_dovetail_slot' and r['feature_id']in owners for r in groups(plan)))
            if whole and precise and len(tags)==1 and ctx['info'][tags[0]]['uf_type']==17 and axis==[0.,0.,1.]:
                feature,=[r for r in groups(plan)if r['feature_id'] in owners]
                if feature['kind'] not in ('tapered_through_bore','tapered_blind_bore'):
                    raise ValueError('锥孔几何归属不唯一')
                samples=json.loads((folder/'samples.json').read_bytes())
                affected=set(map(str,feature['face_tags']))
                levels=[samples[tag][i][2] for scan in before for tag,i in stock(scan,affected)]
                radius=tool['dimensions_mm']['R']
                height=max(levels)+radius+.5
                if box[2]<height<box[5]:
                    item['rest_top']=height
            op=p4.bind(ctx,nx,item,tool,name,mode)
            a.update(p4.checked_path(ctx,nx,op))
            if not valid(a) or not mat.valid_path(op):raise ValueError(name+' 刀路或过切、刀柄检查未通过')
            ops.append(op)
        state['operations']=[op.Name for op in ops]
        p4.verify(ctx,ops,nx,folder,'after',state)
        proof=state['after']
        if proof.get('motion',{}).get('unresolved')!=[] or not proof.get('residual'):
            raise ValueError('补加工后材料去除或刀位检查失败')
        paths=(folder/'after.cls').read_text('gb18030').split('TOOL PATH/')[1:]
        for a,block in zip(log,paths[initial:],strict=True):
            if not block.startswith(a['name']+',TOOL,'):raise ValueError('补加工工序顺序不一致')
            validate_path(block,a['limits'])
        after=[proof['residual'],fine(folder,'after',proof['residual'])]
        info['after']=[evidence(a,plan)for a in after]
        if not progress(before,after,plan,gate):raise ValueError('残料未减少、出现缺料、越界变化或网格异常')
        for a in log:a['retained']=True
        state.update(final_verification='after',retained_repair_count=len(log))
        info.update(status='retained',reason='已保留补加工，等待保存重开复查')
    except Exception as exc:
        s.UndoToMark(mark,None)
        del ops[initial:]
        state.update(operations=list(state['original_operations']),retained_repair_count=0,final_verification='original')
        for a in log:a.update(retained=False,error=str(exc))
        info.update(status='rolled_back',reason=str(exc))
    finally:
        s.DeleteUndoMark(mark,None)
        flush()

def verify_reopen(nx,op,tool,entry,plan):
    if not entry.get('retained') or not entry.get('owners') or not valid(entry):return False
    if op.GetStringAttribute('XC_P4_FEATURE')!=entry['feature_id'] or op.GetStringAttribute('XC_P4_RULE')!=RULE:return False
    ref=plan['process_lookup']['tool_library']
    if entry['tool'].startswith('virtual:XC_'):
        import WorkbenchWhole as piece
        spec,=[v for v in piece.surface_tools(plan).values()if v['selected_id']==entry['tool']]
        if (tool.Name!='P4_'+spec['name'] or tool.GetStringUserAttribute('XC_TEST_TOOL',-1)!='simulation geometry only'):return False
    elif tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)!=entry['tool'] or not entry['tool'].startswith(ref['sha256']+':'):return False
    ids={r['feature_id']:r['face_tags']for r in groups(plan)}
    if not entry['face_tags'] or not set(entry['face_tags'])<={t for f in entry['owners']for t in ids[f]}:return False
    import complex_cam as cc
    setup=nx.Session.GetSession().Parts.Work.CAMSetup
    create=cc._operation_factory(setup.CAMOperationCollection,entry['mode'])
    uf=nx.UF.UFSession.GetUFSession()
    with cc._core._builder(create(op))as b:
        actual=sorted(tuple(round(x,4)for x in uf.ModlGeneral.AskBoundingBox(t))for t in cc._core._tags(b.CutAreaGeometry))
        expected=sorted(tuple(round(x,4)for x in f['bounds'])for f in plan['analysis']['faces']if f['tag']in entry['face_tags'])
        return bool(actual and actual==expected and len(cc._core._tags(b.CheckGeometry))==1)

def exact_split(q):
    evidence=q.get('exact_subdivision')or {}
    return bool(q['boundary_or_nonmanifold_edges'] and evidence.get('verified')is True and
        evidence.get('probes_unchanged')is True and evidence.get('splits')and evidence.get('remaining_edges')==0
        and evidence.get('raw_edges')==q['boundary_or_nonmanifold_edges'] and evidence.get('triangles_before')==q['triangles'])

DENSE=('refine_after','refine_2800','refine_3200','refine_3600','refine_4000')

def final_mesh(base):
    stages=[stage for stage in DENSE if (base/stage/'comparison.json').is_file()]
    if not stages or stages!=list(DENSE[:len(stages)]):raise ValueError('细化复核记录不完整')
    return stages[-1]

def require_distinct(sessions):
    # Compare the exported file and ordered native coordinates separately.
    # Different digests alone do not prove stock quality or physical accuracy.
    import re
    rows = list(sessions.values())
    checks = [([item['mesh'] for item in rows], key) for key in ('file_sha256','triangle_sha256')]
    if any('triangle_multiset_sha256' in row for row in rows):
        checks.append((rows, 'triangle_multiset_sha256'))
    for records, key in checks:
        digests = {r[key].lower() for r in records if isinstance(r.get(key), str)}
        if (len(rows) < 2 or len(digests) != len(rows) or
                not all(re.fullmatch('[0-9a-f]{64}', value) for value in digests)):
            raise ValueError('无法区分两份原生网格，保留各档回执并停止验收')


def verdict(folder,plan,record,receipt):
    """Report success only for the exact scoped faces, never a global CAM release."""
    import WorkbenchP4Audit as audit,WorkbenchSpindle as spindle
    def read(p):return json.loads(p.read_bytes())
    def check(ok,reason):
        if not ok:raise ValueError(reason)
    def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
    try:
        info=record['planar_recut']
        check(info['status']in ('retained','clear'),info['reason'])
        check(receipt and audit.verified(receipt),'独立复查未通过')
        review=folder/'review'
        check(not list(review.rglob('*error.txt')),'复查存在错误记录')
        check(sha(folder/'P4_TEST.prt')==receipt['sha256'] and sha(folder/'stages.json')==receipt['native_sha256']
              and read(folder/'stages.json')==json.loads(json.dumps(record,allow_nan=False)),'工件或工序记录发生变化')
        loaded=read(review/'reopen.json')
        check(loaded['persisted'] and loaded['count']==len(record['operations'])==len(loaded['checks'])
              and all(t['valid'] and t['tool_matches'] and t['path']for t in loaded['checks']),'重开刀具或刀路不一致')
        check('未核实' not in spindle.summary(review,receipt,record),'主轴或刀号还未核实')
        active=record['final_verification']
        check(sha(folder/(active+'.cls'))==sha(review/'reopened.cls')==receipt['clsf']
              and record[active]['motion']['unresolved']==[],'重开刀位不一致')
        kept=[a for a in record.get('repair',[]) if a.get('retained')]
        check(record['operations']==record['original_operations']+[a['name']for a in kept] and
              len(kept)==record.get('retained_repair_count',0) and (info['status']=='retained')==bool(kept) and
              all(valid(a)and a['name']in receipt['checks']for a in kept),'补加工回读未完成')
        tags=scope(plan)
        check(clean(dict(record,operations=record['original_operations']),plan),'原表或匹配工序未完成')
        base=review/'sampling'
        check(sha(folder/'samples.json')==sha(base/'samples.json'),'测点发生变化')
        before=info['before']
        last=final_mesh(base)
        sessions={}
        for stage in ('uniform_after',)+DENSE[:DENSE.index(last)+1]:
            path=base/stage
            first=read(path/'comparison.json')
            if stage in ('uniform_after',last):
                sessions[stage]=read(path/'material.json')
                check(sessions[stage]['mesh']['file_sha256']==first['mesh_sha256'],'网格与材料回执不一致')
            check(sha(path/'final_ipw.json')==first['mesh_sha256'],'材料网格版本不同')
            check(sha(base/(stage+'.cls'))==sha(base/(stage+'_end.cls'))==receipt['clsf'],'复查前后刀位变化')
            for i,scan in enumerate([first,fine(base,stage,first)]):
                intermediate=stage not in ('uniform_after',last)
                if intermediate:
                    check(exact_split(scan) and scan['missing']==0 and all(scan['faces'][t]['count']for t in tags),'初始网格缺陷未核实')
                check((intermediate or permitted(scan,tags)) and scan['sample_count']==before[i]['samples'] and
                      scan['offset_mm']==before[i]['offset_mm'],'采样、疑似缺料或网格异常')
                check(not stock(scan,tags),'计划面仍有残料')
                initial=record['original']['residual']if not i else fine(folder,'original',record['original']['residual'])
                check(scan['faces'].keys()==initial['faces'].keys() and all(
                    v['count']==initial['faces'][t]['count'] and
                    (t in tags or v['stock']==initial['faces'][t]['stock']) for t,v in scan['faces'].items()),'范围外测点发生变化')
        require_distinct(sessions)
        return True,'平面范围复查通过'
    except Exception as exc:
        return False,'平面范围待复核 · '+str(exc)[:150]

def summary(folder,record,receipt):
    try:
        plan=json.loads((folder/'plan.json').read_bytes())
        ok,msg=verdict(folder,plan,record,receipt)
        info=record['planar_recut']
        before=info.get('before',[])
        if len(before)==2:
            msg+='。原计划 %d 道，自动补加工 %d 道。补加工前计划面残料 %d 点，0.06 mm 复查 %d 点。'%(
                len(record['original_operations']),record.get('retained_repair_count',0),before[0]['associated'],before[1]['associated'])
        if ok:
            stage=final_mesh(folder/'review'/'sampling')
            if stage!='refine_after':msg+='初次细化存在共线分段，已由 NX 以 '+stage.split('_')[1]+' 重新生成原生网格。'
            msg+='重开后两种最终网格、两档偏移的计划面残料均为 0，疑似缺料和异常边均为 0。'
        return msg
    except Exception as exc:return '平面范围待复核 · '+str(exc)[:150]
