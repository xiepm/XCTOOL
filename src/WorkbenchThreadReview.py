"""Detailed NX reference for symbolic thread witnesses in an isolated P4 audit.
The design phase is illustrative. Neither retained nor void reference points release a job.
"""
from pathlib import Path
import math,csv,hashlib,json,shutil,traceback

def need(condition,why):
    if not condition:raise ValueError(why)

def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def load(p):return json.loads(p.read_bytes())

def witnesses(samples,scan,motion):
    """Index each original loss by face AND sample index, never by face proximity."""
    import WorkbenchP4Thread as threads,WorkbenchP4Audit as audit
    audit.probe_delta(scan,scan,samples)
    analysis=threads.classify(samples,scan,motion)
    result=[]
    for source,reason in [('within_symbolic_thread','unique'),('unexplained','unresolved')]:
        for tag,j,candidates in analysis[source]:
            v=samples[tag][j]
            need(len(v)==6 and all(map(math.isfinite,v)) and abs(math.dist(v[3:],[0.,0.,0.])-1)<.0001,'测点或法向异常')
            xyz=[v[i]-scan['offset_mm']*v[i+3] for i in range(3)]
            result.append((tag,j,candidates[0] if reason=='unique' else '',xyz))
    need(len(result)==len({(tag,j)for tag,j,_,_ in result})==scan['missing'],'疑似缺料测点重复或丢失')
    return sorted(result)

def spec(b):
    return dict(style=str(b.ThreadType),internal=b.IsInternalThread,hand=str(b.ThreadHandedness),
        starts=b.NumStarts,major=b.MajorDiameter,minor=b.MinorDiameter,depth=b.ThreadLength.Value,
        pitch=b.Pitch,angle=b.Angle,shaft=b.ShaftDiameter,pilot=b.TapDrillDiameter,
        reverse=b.ReverseThreadDirection,tapered=b.Tapered)

def validated(item,helix,external,hand):
    approx=lambda x,y:math.isfinite(x) and math.isfinite(y) and abs(x-y)<1.e-6
    expected=(item['minor']/2,item['shaft']/2) if external else (item['pilot']/2,item['major']/2)
    need(item['internal']==(not external) and item['starts']==1 and not item['tapered']
         and item['hand']==hand and item['reverse'] and helix['hand']=='right'
         and helix['nominal_helix_verified'] and not helix['thread_form_verified']
         and approx(helix['depth_mm'],item['depth']) and item['depth']>3*item['pitch']>0.
         and approx(expected[0],helix['lower_radius_mm']) and approx(expected[1],helix['upper_radius_mm'])
         and item['angle']==60. and item['major']==8. and approx(item['minor'],6.647) and item['pitch']==1.25
         and all(abs(p['pitch_mm']-item['pitch'])<.0002 for p in helix['passes']) and helix['passes'],
         '符号螺纹、刀轨或受支持的 M8×1.25 几何不一致')

def ring(h):
    """Use two full pitches in the central, fully engaged portion at the mid-radius."""
    x,y,z=h['center'];pitch=1.25
    radius=(h['lower_radius_mm']+h['upper_radius_mm'])/2.
    for i in range(8):
        angle=(i+.137)*math.tau/8
        for j in range(64):
            yield [x+radius*math.cos(angle),y+radius*math.sin(angle),
                   z-h['depth_mm']/2+pitch-(j+.5)*pitch/32]

def solid(part):
    obj,=[b for b in part.Bodies if b.IsSolidBody]
    return obj

def classify(uf,part,rows):
    tag=solid(part).Tag
    codes=[int(uf.Modeling.AskPointContainment(xyz,tag)) for xyz in rows]
    need(set(codes)<={1,2,3},'NX 点包含状态不明')
    return codes

def describe(nx,part,uf,zones):
    found={}
    for feat in part.Features:
        if not isinstance(feat,nx.Features.Thread):continue
        b=part.Features.CreateThreadBuilder(feat)
        try:
            need(b.ThreadType==nx.Features.ThreadBuilder.Type.Symbolic,'参考件已有详细螺纹')
            face=b.CylindricalFace.Value;info=uf.Modeling.AskFaceData(face.Tag)
            x,y=info[1][:2];center=[x,y,info[3][5]]
            name,=[k for k,h in zones.items() if math.dist(h['center'],center)<1.e-6]
            need(name not in found and info[0]==16 and abs(info[2][2])>.999999,'螺纹面或轴向不唯一')
            item=spec(b);h=zones[name]
            validated(item,h,h['external'],str(nx.Features.ThreadBuilder.Handedness.RightHand))
            need(abs(2*info[4]-(item['pilot'] if item['internal'] else item['shaft']))<1.e-6,'原始圆柱直径不匹配')
            found[name]=(feat,center,info[4],item)
        finally:b.Destroy()
    need(found.keys()==zones.keys(),'设计螺纹与工序未一一对应')
    return found

def rebuild(nx,session,part,uf,details,points):
    # Editing ThreadType alone can leave the same symbolic solid in NX 2412.
    # Replace only matched symbolic features in the separate unsaved study copy.
    count=len(solid(part).GetFaces())
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'Thread design reference')
    for feat,_,_,_ in details.values():session.UpdateManager.AddToDeleteList(feat)
    need(not session.UpdateManager.DoUpdate(mark),'参考件更新失败')
    need(not any(isinstance(f,nx.Features.Thread) for f in part.Features) and len(solid(part).GetFaces())==count
         and all(i==1 for i in classify(uf,part,points)),'移除符号特征改变了输入几何或测点')
    for i,(op,(_,center,radius,ini)) in enumerate(details.items(),1):
        faces=[(f,uf.Modeling.AskFaceData(f.Tag)) for f in solid(part).GetFaces()]
        face,=[f for f,d in faces if d[0]==16 and abs(d[4]-radius)<1.e-6 and
               math.dist(d[1][:2],center[:2])<1.e-6 and abs(d[3][5]-center[2])<1.e-6]
        edges={e.Tag for e in face.GetEdges()}
        plane,=[f for f,d in faces if d[0]==22 and abs(d[3][2]-center[2])<1.e-6 and
                abs(d[3][5]-center[2])<1.e-6 and edges.intersection(e.Tag for e in f.GetEdges())]
        b=part.Features.CreateThreadBuilder(nx.Features.Thread.Null)
        try:
            b.ThreadType=nx.Features.ThreadBuilder.Type.Detailed
            b.CylindricalFace.Value=face
            b.StartObject.Value=plane
            b.ThreadInput=nx.Features.ThreadBuilder.Input.Manual
            b.MajorDiameterExp.RightHandSide=str(ini['major'])
            b.MinorDiameterExp.RightHandSide=str(ini['minor'])
            b.PitchExp.RightHandSide=str(ini['pitch'])
            b.ThreadLength.RightHandSide=str(ini['depth'])
            b.AngleExp.RightHandSide=str(ini['angle'])
            if ini['internal']:b.TapDrillDiameterExp.RightHandSide=str(ini['pilot'])
            else:b.ShaftDiameterExp.RightHandSide=str(ini['shaft'])
            b.ReverseThreadDirection=ini['reverse']
            changed=b.CommitFeature()
            changed.SetName('REF_'+op)
        finally:b.Destroy()
        check(nx,part,changed,ini)
        updated=len(solid(part).GetFaces())
        need(updated>count,'详细牙型未产生额外实体面')
        count=updated
    return count

def check(nx,part,feat,ini):
    b=part.Features.CreateThreadBuilder(feat)
    try:
        need(b.ThreadType==nx.Features.ThreadBuilder.Type.Detailed and
             spec(b)==dict(ini,style=str(b.ThreadType)),'详细螺纹回读参数不一致')
    finally:b.Destroy()

def run(nx,folder,receipt):
    import WorkbenchP4Motion as motion,WorkbenchP4Audit as audit
    session=nx.Session.GetSession()
    need(session.IsBatch and session.Parts.Work is None and (audit.verified(receipt) or audit.diagnostic_thread_replay(folder,receipt)),'只能在独立批处理复查')
    base=folder/'review';study=base/'thread_study'
    study.mkdir(exist_ok=False)
    req=load(folder/'request.json');source=Path(req['source'])
    need(req.get('mode')=='original_templates' and source.suffix.lower()=='.prt' and sha(source)==req['sha256']
         and sha(folder/'P4_TEST.prt')==receipt['sha256'] and sha(folder/'stages.json')==receipt['native_sha256'],'工程摘要已变化')
    state=load(folder/'stages.json');sample=base/'sampling'
    cls=sample/'uniform_after.cls'
    need(sha(cls)==sha(sample/'uniform_after_end.cls')==receipt['clsf']==sha(base/'reopened.cls')
         and sha(sample/'samples.json')==sha(folder/'samples.json'),'复核刀位或原始测点不一致')
    trajectory=motion.inspect(cls,state,load(folder/'plan.json')['analysis']['bounds'])
    need(not trajectory['unresolved'] and list(trajectory['operations'])==state['operations'],'螺纹刀轨未完整复核')
    zones={n:r['helix']for n,r in trajectory['operations'].items()if r.get('helix')}
    opened_checks=load(base/'reopen.json')
    need(zones and opened_checks['sha256']==receipt['sha256'],'缺少螺纹工序或重开记录')
    for key in zones:
        operation,=[ev for r in state['rows'] for a in r['native'] for ev in a['attempts']
                    if ev.get('retained') and ev['name']==key]
        checkrow,=[x for x in opened_checks['checks'] if x['name']==key]
        g=operation['gouge']
        need(checkrow['valid'] and checkrow['source_verified'] and checkrow['tool_matches']
             and g['name']==key and g['status']=='OBSERVED' and g['completed']
             and g['native_status']in ('1','Checked') and g['check_scope']['holder_requested']
             and g['holder_collisions']==g['gouges']==0 and g['diagnostics']['execution_observed']
             and not g['diagnostics']['codes'],'螺纹刀路、刀具或原生诊断待复核')
    mesh=sample/'uniform_after'
    scan=load(mesh/'comparison.json')
    native=load(mesh/'material.json')
    need(sha(mesh/'final_ipw.json')==scan['mesh_sha256']==native['mesh']['file_sha256']
         and native['cache_reset']['paths_unchanged'] and native['preferences']['restored']
         and native['checkpoint_removed'] and native['status']=='MESH_GENERATED'
         and all(op['status']=='GENERATED'for op in native['operations'])
         and [op['name']for op in native['operations']]==state['operations'],'在制品文件或工序不一致')
    records=witnesses(load(sample/'samples.json'),scan,trajectory)
    pts=[t[3] for t in records]
    uf=nx.UF.UFSession.GetUFSession()
    clone=study/'THREAD_DESIGN.prt'
    shutil.copyfile(source,clone)
    need(sha(clone)==req['sha256'],'设计副本不一致')
    def opened():
        p,status=session.Parts.OpenBaseDisplay(str(clone))
        status.Dispose()
        need(Path(p.FullPath).resolve()==clone.resolve() and not list(p.CAMSetup.CAMOperationCollection),'仅对空白设计副本复查')
        return p
    def close(p):
        p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    p=opened()
    try:
        import WorkbenchThreadRelief as relief
        if req.get('profile')=='whole_v1' and relief.allow(source,p):
            (study/'relief.opt-in').write_text(req['sha256'],'ascii')
        elif req.get('profile')=='whole_v1' and not source.stem.upper().endswith('_XC_RELIEF_TEST'):
            import WorkbenchThreadPlain
            if WorkbenchThreadPlain.confirmed(folder):
                (study/'plain.opt-in').write_text(req['sha256'],'ascii')
        details=describe(nx,p,uf,zones)
        need(all(i==1 for i in classify(uf,p,pts)),'原模型的材料侧测点不在实体内')
        facecount=rebuild(nx,session,p,uf,details,pts)
        after=classify(uf,p,pts)
        status=p.Save(nx.BasePart.SaveComponents.FalseValue,nx.BasePart.CloseAfterSave.FalseValue)
        status.Dispose()
        reference=sha(clone)
    finally:close(p)
    p=opened()
    try:
        need(facecount==len(solid(p).GetFaces()) and reference!=req['sha256'],'详细实体重开不一致')
        features=[f for f in p.Features if isinstance(f,nx.Features.Thread)]
        need(len(features)==len(zones),'重开螺纹数量变化')
        for op in zones:
            feat,=[f for f in features if f.Name=='REF_'+op]
            check(nx,p,feat,details[op][3])
            codes=classify(uf,p,ring(zones[op]))
            need(all({1,2}<=set(codes[i:i+32])for i in range(0,512,32)),'中径截面未同时读到实体和空隙')
        need(classify(uf,p,pts)==after,'重开后的测点状态变化')
    finally:close(p)
    need(sha(source)==req['sha256'] and sha(clone)==reference and sha(folder/'P4_TEST.prt')==receipt['sha256']
         and sha(folder/'stages.json')==receipt['native_sha256'],'副本或原工程发生变化')
    labels={1:'参考实体内',2:'参考牙槽内',3:'参考边界'}
    counts=[sum(1 for r,st in zip(records,after,strict=True)if r[2] and st==k) for k in (1,2,3)]
    other=len(records)-sum(counts)
    with (study/'points.csv').open('x',encoding='utf-8-sig',newline='')as f:
        w=csv.writer(f)
        w.writerow(['NX 工序','面号','测点序号','X','Y','Z','详细实体对比','原始疑似缺料','牙型放行'])
        for (tag,j,op,xyz),st in zip(records,after,strict=True):
            w.writerow([op,tag,j,*xyz,labels[st] if op else '归属待核','保留','否'])
    with (study/'sources.csv').open('x',encoding='utf-8-sig',newline='')as f:
        w=csv.writer(f);w.writerow(['文件','SHA256'])
        for path in (source,folder/'stages.json',folder/'P4_TEST.prt',cls,sample/'samples.json',mesh/'comparison.json',
                     mesh/'final_ipw.json',study/'points.csv',Path(__file__),clone):
            w.writerow([str(path),sha(path)])
    return ('螺纹复核 %d 道。加密采样疑似缺料 %d 点，按参考起牙位置，实体内 %d、牙槽内 %d、边界 %d、'
            '归属待核 %d。全部保留。参考件只用于设计对照，实际牙型未验证。'%(
                len(zones),len(records),*counts,other))

def review(nx,folder,receipt,result):
    state=result.get(result.get('final_verification'),{})
    if not any(row.get('helix')for row in state.get('motion',{}).get('operations',{}).values()):
        return ''
    try:
        original=run(nx,folder,receipt)
    except Exception as exc:
        (folder/'review/thread_study_error.txt').write_text(traceback.format_exc(),'utf8')
        return '详细螺纹复核未完成，保留全部疑似缺料。'+str(exc)[:160]

    try:
        import WorkbenchThreadTrial
        return original+WorkbenchThreadTrial.optional_study(folder)
    except Exception:
        (folder/'review/thread_study/form_error.txt').write_text(traceback.format_exc(),'utf8')
        return original+'附加单牙刀试验未完成，原始检查保留。'
