"""Independent IPW evidence and bounded recovery outside a certified L-shaped plate."""
import hashlib,json,math,traceback
from pathlib import Path
from WorkbenchCsvExterior import require,intersections
import WorkbenchCsvNotch as notch

OP='IPW_NOTCH_D10'
RULE='XC-IPW-NOTCH'
FEATURE='IPW_OUTER_CORNER'
def sweep(mesh,stamp,bounds,spec):
    raw=mesh if type(mesh) is bytes else Path(mesh).read_bytes()
    require(hashlib.sha256(raw).hexdigest()==stamp['mesh_sha256'] and stamp['boundary_or_nonmanifold_edges']==0
        and stamp['face_count']==16,'材料去除网格不可验证')
    data=json.loads(raw)
    require(data['units']=='mm' and data['source']=='NX_native_toolpath_IPW','毛坯来源不符')
    tri=data['triangles'];cx,cy=spec['center'];x0,y0,z0,x1,y1,z1=bounds
    require(cx<x1 and cy<y1 and z1-z0>2.,'角部区域异常')
    def grid(a,b):
        return [a+t*(b-a) for t in (.061,.234,.501,.772,.926,.987)]+[b+.53]
    xs=grid(cx,x1);ys=grid(cy,y1)
    zs=[z0+.237,z0+.353,z0+.466,z0+.663,z0+.923,z0+.287*(z1-z0),z0+.534*(z1-z0),z1-.321]
    def occupied(line,x):
        require(len(line)>=2 and len(line)%2==0,'IPW 射线未封闭')
        return any(lo+.0005<x<hi-.0005 for lo,hi in zip(line[::2],line[1::2]))
    hits=[];edge=[]
    for k,z in enumerate(zs):
        horizontal=[intersections(tri,0,y,z) for y in ys]
        vertical=[intersections(tri,1,x,z) for x in xs]
        for i,x in enumerate(xs):
            for j,y in enumerate(ys):
                h=horizontal[j];v=vertical[i]
                # The two ray families extend past the original nominal walls.
                if not h or not v:continue
                a,b=occupied(h,x),occupied(v,y)
                if a and b:hits.append([i,j,k])
                elif a!=b:edge.append([i,j,k])
    # Distinguish any measured surplus in the upper notch from the base web.
    base=intersections(tri,0,y0+.281*(y1-y0),z0+.11)
    require(len(base)==2,'下沿截面变化')
    return dict(mesh=stamp['mesh_sha256'],grid=[xs,ys,zs],hits=hits,ambiguous=edge,
        web_mm=[x0-base[0],base[1]-x1])

def tool(ref):
    import WorkbenchCsvTools as ct
    t=ct.Library(ref).read('D10-粗')
    require(t['selected_id']==notch.ch.LIB+':24:11086' and t['sourcekind']=='flat' and not t['reasons'],'补加工刀具不符')
    return t

def accepted(proof):
    q=proof.get('residual',{})
    require(proof.get('status')=='MESH_GENERATED' and not proof.get('motion',{}).get('unresolved',['missing'])
        and q.get('stock')==q.get('missing')==q.get('boundary_or_nonmanifold_edges')==0,'原始网格或刀位待核对')

def area(spec,bounds):
    # Only a single cutter width of stock can be reached from a corner wall.
    # Larger outside blocks need volume clearing instead of local wall cleanup.
    large=max(bounds[3+i]+1.-spec['center'][i]+spec['radius']for i in (0,1))>10.
    return [] if large else spec['walls'][2:5]

def recover(ctx,nx,folder,result,ops,plan,flush):
    import WorkbenchP4 as p4,WorkbenchP4Recheck as qc,complex_cam as cc
    session=nx.Session.GetSession()
    require(session.IsBatch and result['original_operations']==result['operations']==[op.Name for op in ops]
            and len(ops)==5 and not result.get('repair') and not result['rows'] and not result['stock_targets']
            and result['final_verification']=='original','清角补加工需要完整独立原表')
    bounds=ctx['bounds'];spec=notch.model(plan['analysis'])
    def inspect(label):
        proof=result[label];accepted(proof)
        return sweep(folder/label/'final_ipw.json',proof['residual'],bounds,spec)
    initial=inspect('original')
    p4.verify(ctx,ops,nx,folder,'uniform_before',result)
    again=inspect('uniform_before')
    require(result['original']['clsf_sha256']==result['uniform_before']['clsf_sha256'],'原表加密复查刀位不同')
    data=result['notch_ipw']=dict(initial=initial,repeat=again,retained=False)
    shared={tuple(x)for x in initial['hits']}&{tuple(x)for x in again['hits']}
    if not shared:
        require(not (initial['hits'] or again['hits'] or initial['ambiguous'] or again['ambiguous']),'外侧残料未能交叉确认')
        return
    require(len(shared)>=2 and len({k for i,j,k in shared})>=2,'补加工条件证据不足')
    t=tool(plan['process_lookup']['tool_library'])
    require(result['csv_frame']['steps'][0]['tool']==t['selected_id'] and t['selected_id'] in ctx['tools'],'缺少原刀具')
    row=dict(rule=RULE,feature_id=FEATURE,face_tags=area(spec,bounds),axis=[0.,0.,1.],closed_helix_deg=1.)
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC isolated IPW cleanup')
    ev=dict(name=OP,feature_id=FEATURE,tool=t['selected_id'],mode='rough',source=RULE,retained=False)
    result['repair']=[ev]
    try:
        op=p4.bind(ctx,nx,row,t,OP,'rough')
        oc=ctx['setup'].CAMOperationCollection
        with cc._core._builder(oc.CreateBuilder(op))as b:
            ev['builder']=type(b).__name__
            require(ev['builder']=='CavityMillingBuilder','缺口补铣需要原生型腔铣')
            cp=b.CutParameters
            if not row['face_tags']:cp.IpwType=nx.CAM.CutParametersIpwTypes.ThreeDimension
            for k in ('PartStock','WallStock','FloorStock'):cc._core._length_value(cp,k,.1,nx.CAM)
            lev=b.CutLevel
            require(lev.InitializeData(),'补加工分层未就绪')
            lev.RangeType=nx.CAM.CutLevel.RangeTypes.UserDefined
            lev.TopZc=bounds[5]
            require(lev.InitializeData(),'补加工层不可用')
            ev['top_z']=lev.TopZc
            lev.SetRangeDepth(0,lev.TopZc-bounds[2]-.2,nx.CAM.CutLevel.MeasureTypes.TopLevel)
            cc._core._commit(b)
        ev.update(p4.checked_path(ctx,nx,op))
        require(p4.positive(ev) and ev['gouge']['diagnostics']['status']=='OBSERVED_NO_DIAGNOSTIC'
              and not ev['gouge']['diagnostics']['codes'],'补加工原生诊断')
        cls=folder/(OP+'.cls')
        ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
        ev['clsf_sha256']=qc.sha(cls)
        ev['min_z']=min(float(l[5:].split(',')[2])for l in cls.read_text('gb18030').splitlines()if l.startswith('GOTO/'))
        require(abs(ev['min_z']-bounds[2]-.2)<.00011,'补加工未保留下沿')
        ev['full']=qc.check_import(ctx['part'],nx,op,ctx['body'],ctx['fixtures'],folder/'ipw_full')
        from WorkbenchCsvFrame import require_guard
        require_guard(ev)
        p4.verify(ctx,ops+[op],nx,folder,'after',result)
        data['after']=inspect('after')
        p4.verify(ctx,ops+[op],nx,folder,'uniform_after',result)
        data['fine']=inspect('uniform_after')
        require(result['after']['clsf_sha256']==result['uniform_after']['clsf_sha256'],'补加工复核刀位不一致')
        for k in ('after','fine'):
            require(not data[k]['hits'] and not data[k]['ambiguous'] and
                    all(abs(d-1.)<.001 for d in data[k]['web_mm']),'残料仍在或下沿发生变化')
        data['retained']=ev['retained']=True
        result.update(final_verification='after',retained_repair_count=1)
        result['operations'].append(OP)
        ops.append(op)
    except Exception as ex:
        ev.update(error=str(ex),trace=traceback.format_exc()[-500:])
        session.UndoToMark(mark,None)
        flush()
        raise
    finally:session.DeleteUndoMark(mark,None)
    flush()

def signed(plan,result,folder):
    folder=Path(folder)
    a=plan['analysis'];spec=notch.model(a)
    data=result['notch_ipw']
    stamp=lambda path:json.loads((path/'comparison.json').read_bytes())
    sweeps=[]
    steps=[('initial','original'),('repeat','uniform_before')]
    if data['retained']:steps.extend([('after','after'),('fine','uniform_after')])
    for k,stage in steps:
        accepted(result[stage])
        q=sweep(folder/stage/'final_ipw.json',result[stage]['residual'],a['bounds'],spec)
        require(q==data[k],'角部材料记录已改变')
        sweeps.append(q)
    check=folder/'review/sampling/uniform_after'
    q=sweep(check/'final_ipw.json',stamp(check),a['bounds'],spec)
    require(not q['hits'] and not q['ambiguous'] and
            all(abs(x-1.)<.001 for x in q['web_mm']),'重开补加工复查未通过')
    total=math.prod(len(v)for v in q['grid'])
    trace=['NX IPW 工件外侧缺口。每个测点按横纵两组射线核对。','预期保留距底面 0.2 mm 的下沿。']
    for lbl,record in zip(['原表','原表加密']+(['补后','补后加密']if data['retained']else [])+['重开加密'],sweeps+[q],strict=True):
        trace.append('%s  %d/%d 点有余料，%d 点待核对，截面偏差 %+.4f / %+.4f mm，网格 %s'%(
            lbl,len(record['hits']),total,len(record['ambiguous']),*record['web_mm'],record['mesh']))
    trace.extend('XYZ'[i]+'  '+', '.join('%.5f'%d for d in seq) for i,seq in enumerate(q['grid']))
    note=('缺口外侧横纵交叉检测 %d 点。原表后有 %d 点残料，加密测得 %d 点。%s重开复检剩余 %d 点。'
          '距底 0.11 mm 的横截面两侧仍有 %.4f 和 %.4f mm 留边，未作整件放行。'%(
           total,len(data['initial']['hits']),len(data['repeat']['hits']),
           '另加一道 D10 补加工，保留底部 0.2 mm。' if data['retained']else '',len(q['hits']),*q['web_mm']))
    (folder/'review/exterior_stock.txt').write_text(note+'\n'+'\n'.join(trace)+'\n','utf8')
    return note

def verify_repair(plan,state,read):
    """Accept a single derived cut only with the four original mesh witnesses."""
    from WorkbenchCsvChamfer import checked
    from WorkbenchCoverage import _exterior
    analysis=plan['analysis']
    bound=plan['workbench_binding']['resources']
    item,=plan['process_lookup']['items']
    require(bound['shape']['sha256']==notch.HASH and
            checked(plan,bound,item)['target']==item['face_tags'] and not state.get('auxiliary')
            and state['retained_repair_count']==1 and state['operations']==state['original_operations']+[OP],
            '补铣缺少完整缺口原表或原工序顺序不符')
    model=notch.model(analysis)
    ev,=state['repair']
    steps=state['csv_frame']['steps']
    require(len(steps)==5 and ev['name']==OP and ev['retained'] is True and
            ev['tool']==steps[0]['tool']==tool(plan['process_lookup']['tool_library'])['selected_id']
            and ev['builder']=='CavityMillingBuilder' and ev['mode']=='rough' and
            abs(ev['top_z']-analysis['bounds'][5])<1e-5 and abs(ev['min_z']-analysis['bounds'][2]-.2)<.00011,
            '补铣刀具、加工深度或构建器不符')
    linked=_exterior(plan,state,{},set(f['tag'] for f in analysis['faces']),set())
    require(linked and linked[2]==[ev],'补铣加工范围未核对')
    for a,b in (('original','uniform_before'),('after','uniform_after')):
        require(state[a]['clsf_sha256']==state[b]['clsf_sha256'],'补铣双档刀位不一致')
    for key,stage in (('initial','original'),('repeat','uniform_before'),('after','after'),('fine','uniform_after')):
        stamp=state[stage]
        digest=stamp['residual']['mesh_sha256']
        mesh=read(stage+'/final_ipw.json',digest)
        proof=sweep(mesh,stamp['residual'],analysis['bounds'],model)
        require(proof==state['notch_ipw'][key] and (key in ('initial','repeat') or
                len(proof['web_mm'])==2 and all(abs(x-1.)<.001 for x in proof['web_mm'])),
                '补铣网格复算与原始结果不一致 '+stage)
    return ev


def verify_reopen(op,nx,plan,record,folder):
    import complex_cam as cc,WorkbenchCsvFrame as frame,WorkbenchCsvMilling as mill
    v=record['notch_ipw'];repair,=record['repair']
    from WorkbenchProcess import identity
    require(identity(op)==OP==repair['name'] and v['retained'] and repair['retained']
         and record['final_verification']=='after' and repair['feature_id']==FEATURE and repair['source']==RULE
         and op.GetStringAttribute('XC_P4_FEATURE')==FEATURE and op.GetStringAttribute('XC_P4_RULE')==RULE,
         '补加工工序与回执不符')
    frame.require_guard(repair)
    require(hashlib.sha256((folder/(OP+'.cls')).read_bytes()).hexdigest()==repair['clsf_sha256'],
            '补加工刀位文件已变更')
    selected=tool(plan['process_lookup']['tool_library'])
    real=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
    require(real.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)==selected['selected_id'],'补加工刀具已变更')
    p=nx.Session.GetSession().Parts.Work
    body=frame.work_body(nx,op,p,plan)
    fixture,=[b for b in p.Bodies if b.IsSolidBody and b.Name=='XC_VIRTUAL_TEST_PLATE']
    uf=nx.UF.UFSession.GetUFSession()
    expected=area(notch.model(plan['analysis']),plan['analysis']['bounds'])
    mapped=[]
    for tag in expected:
        face,=[f for f in plan['analysis']['faces'] if f['tag']==tag]
        k,=[f.Tag for f in body.GetFaces() if uf.Modeling.AskFaceData(f.Tag)[0]==face['uf_type'] and
           notch.near(uf.Modeling.AskFaceData(f.Tag)[3],face['bounds'])]
        mapped.append(k)
    require(abs(repair['min_z']-plan['analysis']['bounds'][2]-.2)<.00011,'补加工下沿变化')
    with cc._core._builder(p.CAMSetup.CAMOperationCollection.CreateBuilder(op))as b:
        require(type(b).__name__=='CavityMillingBuilder' and set(cc._core._tags(b.PartGeometry))=={body.Tag}
           and set(cc._core._tags(b.CheckGeometry))=={fixture.Tag} and sorted(cc._core._tags(b.CutAreaGeometry))==sorted(mapped),
           '补加工区域与夹具不符')
        cp=b.CutParameters
        if not expected:require(str(cp.IpwType)=='2','补加工 3D IPW 状态变化')
        require(uf.Param.AskIntValue(op.Tag,5400)==1 and all(abs(v.Value-.1)<1e-6 for v in
                (cp.PartStock,cp.WallStock,cp.FloorStock)),'补加工余量已变化')
    return True
