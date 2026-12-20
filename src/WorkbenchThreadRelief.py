"""Isolated M8 trial geometry and cutter paths. Never modify the source part."""
import WorkbenchThreadPlain as mode
import math,csv,hashlib,json
from WorkbenchThreadForm import FLAT_WIDTH, RELIEF_FORM, RELIEF_OP, RELIEF_TOOL
from pathlib import Path

def groove(q,nx,uf,zone):
    import math
    body,=[b for b in q.Bodies if b.IsSolidBody]
    x,y,top=zone['center'];base=top-zone['depth_mm'];external=zone['external']
    r,slope=(3.19,1.)if external else (4.12,-1.)
    floor,roof=base-.47,base+1.07
    z=1./math.sqrt(3.)
    points=[(r,floor),(r,roof),(r+slope,roof+z),(r+slope,floor-z)]
    def point(p):return nx.Point3d(x+p[0],y,p[1])
    curves=[q.Curves.CreateLine(point(p),point(t))for p,t in zip(points,points[1:]+points[:1])]
    uf.Modl.CreateRevolved1([c.Tag for c in curves],['0','360'],[x,y,base],[0.,0.,1.],nx.UF.Modl.FeatureSigns.NEGATIVE,body.Tag)
    for c in curves:c.Blank()
    feature=list(q.Features)[-1]
    feature.SetName('XC_TEST_THREAD_RELIEF')
    body,=[b for b in q.Bodies if b.IsSolidBody]
    for i in range(24):
        phi=(i+.171)*math.tau/24
        for h in [floor+.01,(floor+roof)/2,roof-.01]:
            for off,code in [(-.01,1),(.01,2)]:
                rad=r+slope*off
                if uf.Modeling.AskPointContainment([x+rad*math.cos(phi),y+rad*math.sin(phi),h],body.Tag)!=code:
                    raise ValueError('groove flank readback failed')
    return body

def measure(q,uf,b,h,folder,origin):
    import csv,math,hashlib
    import WorkbenchThreadForm as tf
    x,y,top=h['center']
    ext=h['external'];bottom=top-h['depth_mm'];mid=(h['lower_radius_mm']+h['upper_radius_mm'])/2
    ref=hashlib.sha256(origin.read_bytes()).hexdigest()
    def code(a,r,z):
        xyz=[x+math.cos(a)*r,y+math.sin(a)*r,z]
        k=int(uf.Modeling.AskPointContainment(xyz,b.Tag))
        if k not in (1,2,3):raise ValueError('invalid NX material state')
        return k
    angles,heights=tf.control_grid(h)
    with (folder/'control_grid.csv').open('x',newline='')as f:
        w=csv.writer(f);w.writerow(['theta','z','radius','code','reference'])
        for a in angles:
            for z in heights:
                w.writerow([a,z,mid,code(a,mid,z),ref])
    with (folder/'flank.csv').open('x',newline='')as f:
        w=csv.writer(f);w.writerow(['z','sign','width','reference'])
        # The relieved reference has no intact flanks in its first 1.37 mm.
        # The plain reference starts at the terminal section (+0.5136 mm).
        # Never extrapolate over an intact flank using the relief cutoff.
        is_plain=mode.plain(folder)
        for j in range(int((h['depth_mm']+.5)*96/1.25)+1):
            zc=top+.375-j*1.25/96
            phi=math.pi+math.tau*(zc-top)/1.25
            for sign in (-1,1):
                lo,hi=.30,.36
                if max(zc+sign*lo,zc+sign*hi)>top:continue
                if is_plain:
                    if zc<bottom+.52:continue
                elif min(zc+sign*lo,zc+sign*hi)<bottom+1.37:continue
                if code(phi,mid,zc+sign*lo)!=2 or code(phi,mid,zc+sign*hi)!=1:
                    raise ValueError('unknown flank at %.4f'%zc)
                for i in range(12):
                    delta=(lo+hi)/2
                    c=code(phi,mid,zc+sign*delta)
                    if c==2:lo=delta
                    elif c==1:hi=delta
                    else:
                        lo=hi=delta
                        break
                w.writerow([zc,sign,(lo+hi)/2,ref])

def reference_offsets(folder,zone,center,segments,radius_tool=3.):
    """Axial correction for a finite spinning cone on a circular helix."""
    import math,csv,bisect
    with (folder/'flank.csv').open(encoding='ascii') as f:rows=list(csv.DictReader(f))
    radius=(zone['lower_radius_mm']+zone['upper_radius_mm'])/2.
    lead=1.25/math.tau
    # Contact on the flank occurs off the centreline, not at the pitch point.
    low,high=0.,.65
    def distance(phi):return math.sqrt((center-radius)**2+4*center*radius*math.sin(phi*.5)**2)
    for _ in range(48):
        a=(low+high)/2
        if center*radius*math.sin(a)>math.sqrt(3.)*lead*distance(a):high=a
        else:low=a
    phi=(low+high)*.5
    linear_bias=(1 if zone['external'] else -1)*center*(1-math.cos(math.pi/segments))*2/3
    width=lead*phi+(radius_tool-distance(phi)+linear_bias)/math.sqrt(3.)
    profiles={}
    for k in (-1,1):
        seq=sorted((float(r['z']),float(r['width'])) for r in rows if int(r['sign'])==k)
        zs,ws=zip(*seq)
        if max(ws)>.37 or min(ws)<.29 or len(ws)<250:raise ValueError('missing thread flank')
        profiles[k]=zs,ws
    def correction(z,k):
        point=z-k*lead*phi
        zs,ws=profiles[k]
        j=bisect.bisect_left(zs,point)
        if j==0 or j==len(zs):target=ws[0 if j==0 else -1]
        else:
            v=(point-zs[j-1])/(zs[j]-zs[j-1])
            left=ws[j-1];right=ws[j]
            slope1=(right-ws[max(j-2,0)])*.5
            slope2=(ws[min(j+1,len(ws)-1)]-left)*.5
            target=left+(right-left)*v*v*(3-2*v)+v*(1-v)*((1-v)*slope1-v*slope2)
        return k*(target-width)
    return correction

def passes(zone,folder,count=None):
    """Cutter-centre moves relative to the axis. Heights refer to the middle of the flat cutting land."""
    import math
    outer=zone['external'];sense=-1 if outer else 1
    top=zone['center'][2];bottom=top-zone['depth_mm'];pitch=1.25
    count=count or (384 if outer else 256)
    root=(3.19 if outer else 4.12)-sense*3.
    # Slight radial stock protects the part from the chord of an external cut.
    root-=sense*(.0007 if outer else .00015)
    # Contact occurs at the two ends of the land. Keep the designed groove
    # ends and both flanks fixed by moving the centre inward by half its width.
    low=bottom-.47+FLAT_WIDTH*.5
    high=bottom+1.07-FLAT_WIDTH*.5
    phi=math.pi
    # Circular entry and exit contours define the two shoulders.
    # Traverse the intervening land with a fine helical step.
    turns=math.ceil((high-low)/(.75*FLAT_WIDTH))
    n=200 if outer else 100
    total=turns*n
    start=high if outer else low
    stop=low if outer else high
    points=[]
    for j in range(-n,total+n+1):
        angle=phi+math.tau*(j%n)/n
        height=start+(stop-start)*min(1.,max(0.,j/total))
        points.append((angle,root,height))
    yield points
    center=zone['passes'][-1]['limit_mm']-sense*3.-sense*.001
    adjust=reference_offsets(folder,zone,center,count)
    hi=top+.35;lo=bottom+.30
    turns=(hi-lo)/pitch
    n=math.ceil(count*turns)
    # A central cut plus one pass per flank overlaps across the thread root.
    for stage,k in [(q,0) for q in zone['passes']]+[(zone['passes'][-1],k) for k in (-1,1)]:
        d=stage['limit_mm']-sense*3.-sense*.001
        path=[]
        # Continue the upper flank past the top face without changing helix phase.
        for j in range(-160 if outer else 0,n+1):
            z=lo+(hi-lo)*((n-j if outer else j)/n)
            angle=math.pi+math.tau*(z-top)/pitch
            delta=adjust(z,k)-k*FLAT_WIDTH*.5 if k else 0.
            if k and not 0.<k*delta<FLAT_WIDTH:
                raise ValueError('flank pass would leave a gap or overcut the root')
            path.append((angle,d,z+delta))
        yield path

def create_design(q,nx,uf,zone,dest):
    groove(q,nx,uf,zone)
    q.SetUserAttribute('XC_TEST_ONLY',-1,'M8 RELIEF / NOT FOR NC',nx.Update.Option.Now)
    save=q.Save(nx.BasePart.SaveComponents.FalseValue,nx.BasePart.CloseAfterSave.FalseValue)
    try:
        if save.NumberUnsavedParts:raise ValueError('could not persist trial design')
    finally:save.Dispose()

def emit(lines,h,folder,shift,point):
    top=h['center'][2]
    out=8.75 if h['external'] else 0.
    schedule=mode.plain_passes if mode.plain(folder) else passes
    for path in schedule(h,folder):
        angle,d,tip=path[0]
        lines.append('RAPID');point(angle,out,top+11)
        lines.append('FEDRAT/MMPM,150.0000');point(angle,out,tip-shift)
        point(angle,d,tip-shift)
        lines.append('FEDRAT/MMPM,600.0000')
        for angle,d,tip in path[1:]:point(angle,d,tip-shift)
        # Repeat an explicit entry feed after each rapid. NX suppresses unchanged rates.
        lines.append('FEDRAT/MMPM,120.0000')
        point(angle,out,tip-shift);lines.append('RAPID');point(angle,out,top+11)

def measure_witnesses(job,folder,uf,body,h):
    """Retain each original witness and the matching detailed geometry state."""
    original=job/'review/thread_study/points.csv'
    labels={1:'参考实体内',2:'参考牙槽内',3:'参考边界'}
    with original.open(encoding='utf-8-sig') as f:
        rows=list(csv.DictReader(f))
    with (folder/'relief_points.csv').open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            p=[float(row[k])for k in ('X','Y','Z')]
            row['详细实体对比']=labels[int(uf.Modeling.AskPointContainment(p,body.Tag))]
            writer.writerow(row)
    x,y,top=h['center'];bottom=top-h['depth_mm']
    radial=3.19 if h['external'] else 4.12
    sense=1. if h['external'] else -1.
    with (folder/'land.csv').open('x',encoding='ascii',newline='')as f:
        wr=csv.writer(f)
        wr.writerow(['theta','z','radius','code'])
        for i in range(48):
            phi=math.tau*(i+.177)/48
            for j in range(80):
                z=bottom-1.22+(j+.5)*3.125/80
                r=radial+sense*max(0.,bottom-.47-z,z-bottom-1.07)*math.sqrt(3.)
                for v in [radial-.06,radial+.06,r-.06,r+.06]:
                    if not 3.10<v<4.16:continue
                    code=uf.Modeling.AskPointContainment([x+v*math.cos(phi),y+v*math.sin(phi),z],body.Tag)
                    if code not in (1,2,3):raise ValueError('invalid relief reference')
                    wr.writerow([phi,z,v,code])

def exact_probes(job,folder,uf,body,h):
    """Probe both sides of every original face in NX and bracket the changed geometry."""
    model=uf.Modeling
    def locate(p):
        k=int(model.AskPointContainment(p,body.Tag))
        if k not in (1,2,3):raise ValueError('invalid containment')
        return k
    x,y,top=h['center'];base=top-h['depth_mm'];outer=h['external']
    sign=1 if outer else -1
    def at(theta,r,z):
        return locate([x+r*math.cos(theta),y+r*math.sin(theta),z])
    samples=json.loads((job/'samples.json').read_bytes())
    with (folder/'targets.csv').open('x',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['source','offset','face','index','out','in'])
        for name in ('comparison','fine'):
            ref=job/('review/sampling/uniform_after/'+name+'.json')
            scale=json.loads(ref.read_bytes())['offset_mm']
            for face,points in samples.items():
                for i,p in enumerate(points):
                    codes=[locate([p[j]+p[j+3]*scale*k for j in range(3)])for k in (1,-1)]
                    writer.writerow([name,scale,face,i,*codes])
    with (folder/'boundary.csv').open('x',newline='')as f:
        w=csv.writer(f);w.writerow(['source','index','r','low','high'])
        for source in ('control_grid','land'):
            with (folder/(source+'.csv')).open() as stream:
                for i,row in enumerate(csv.DictReader(stream)):
                    if row['code']!='3':continue
                    r=float(row['radius']);a=float(row['theta']);z=float(row['z'])
                    w.writerow([source,i,r,at(a,r-.005,z),at(a,r+.005,z)])
    # Independently determine actual root and shoulder position on each radial line.
    with (folder/'surface.csv').open('x',newline='')as f:
        w=csv.writer(f);w.writerow(['theta','z','r','minus','plus'])
        schedules=[(24,80+int(h['depth_mm']*16)),(48,80)]
        for count,nz in schedules:
            for i in range(count):
                a=math.tau*(i+.177)/count
                for j in range(nz):
                    z=base-1.22+(j+.5)*3.125/80 if j<80 else base+(j-80+.5)/16
                    lo,hi=3.05,4.25
                    c0=at(a,lo,z);c1=at(a,hi,z)
                    if (c0,c1)!=((1,2) if outer else (2,1)):raise ValueError('not an isolated radial surface')
                    for _ in range(10):
                        r=(lo+hi)/2
                        c=at(a,r,z)
                        if c==c0:lo=r
                        elif c==c1:hi=r
                        else:lo=hi=r;break
                    r=(lo+hi)/2
                    w.writerow([a,z,r,at(a,r-.060,z),at(a,r+.060,z)])

def corrected(job,folder,scan,name):
    """Reclassify both directions, retaining the original face/index and the symbolic results."""
    points=json.loads((job/'samples.json').read_bytes())
    n=sum(map(len,points.values()))
    if scan['sample_count']!=n or scan['faces'].keys()!=points.keys():
        raise ValueError('incomplete surface coverage')
    with (folder/'targets.csv').open(encoding='ascii') as f:
        rows=[r for r in csv.DictReader(f) if r['source']==name]
    wanted=[(tag,j)for tag,q in points.items() for j in range(len(q))]
    if [(r['face'],int(r['index'])) for r in rows]!=wanted:raise ValueError('surface index changed')
    missing=[];residual=[];boundary=[]
    expected=0
    for row,(key,i) in zip(rows,wanted):
        m=scan['faces'][key]
        if float(row['offset'])!=scan['offset_mm'] or m['count']!=len(points[key]):raise ValueError('offset or count changed')
        for side,inside in [('out',i in m['stock']),('in',i not in m['missing'])]:
            k=int(row[side])
            expected+=int(k==2 and side=='in')
            if k==1 and not inside:missing.append([key,i,side])
            elif k==2 and inside:residual.append([key,i,side])
            elif k not in (1,2):boundary.append([key,i,side])
    return dict(points=n,offset=scan['offset_mm'],design_void=expected,missing=missing,residual=residual,boundary=boundary,
                irregular=scan['boundary_or_nonmanifold_edges'],mesh_sha256=scan['mesh_sha256'])

def allow(source,part):
    """Opt in only on an explicitly marked NX trial copy with matching filename."""
    return (source.stem.upper().endswith('_XC_RELIEF_TEST') and
            part.HasUserAttribute('XC_M8_RELIEF_TEST',__import__('NXOpen').NXObject.AttributeType.String,-1) and
            part.GetStringUserAttribute('XC_M8_RELIEF_TEST',-1)=='TRIAL_ONLY_V1')

def measure_path(job,dest,*,write=True):
    import numpy as np
    import WorkbenchThreadMesh as mesh,WorkbenchThreadForm as tf
    data=json.loads((job/'stages.json').read_bytes())
    h=data['cleanup']['motion']['operations'][data['operations'][-1]]['helix']
    ext=h['external'];side=-1 if ext else 1
    form=mode.cutter(dest)
    path=np.array(tf.linear_motion((dest/'controlled.cls').read_text('ascii'),form))
    path[:,:2]-=h['center'][:2]
    def sweep(rows):
        a,i=np.unique(rows[:,0],return_inverse=True)
        z,j=np.unique(rows[:,1],return_inverse=True)
        out=mesh.envelope(path,np.array(form.edge),ext,a,z)[i,j]
        return np.minimum(out,3.95) if ext else np.maximum(out,3.4)
    sur=np.loadtxt(dest/'surface.csv',skiprows=1,delimiter=',')
    if len(sur)!=24*(80+int(h['depth_mm']*16))+48*80 or not np.isfinite(sur).all() or not np.all(
        sur[:,3:]==([1,2] if ext else [2,1])):raise ValueError('incomplete radial reference')
    rs=sweep(sur)
    # Positive means missing material. Add the worst bisection uncertainty.
    delta=(rs-sur[:,2])*side
    err=1.2/2048
    values=np.column_stack([sur[:,:3],rs,delta])
    if write:
        np.savetxt(dest/'deviation.csv',values,delimiter=',',
                   header='angle_rad,z_mm,nx_radius_mm,sweep_mm,loss_mm',comments='')
    else:
        saved=np.loadtxt(dest/'deviation.csv',skiprows=1,delimiter=',')
        if saved.shape!=values.shape or not np.allclose(saved,values,rtol=0.,atol=1e-10):
            raise ValueError('径向偏差明细与牙型重新计算不一致')
    with (dest/'boundary.csv').open()as f:
        brackets={(r['source'],int(r['index'])):r for r in csv.DictReader(f)}
    grid=np.loadtxt(dest/'control_grid.csv',skiprows=1,usecols=(0,1,2,3),delimiter=',')
    if len(grid)!=7680:raise ValueError('incomplete pitch grid')
    land=np.loadtxt(dest/'land.csv',skiprows=1,delimiter=',')
    result=dict(surfaces=len(sur),stock_mm=round(float(-delta.min()),6),loss_mm=round(float(delta.max()),6),
        over_limit=int(np.count_nonzero(abs(delta)+err>=.060)),radial_limit_mm=.060,bisection_mm=err)
    for name,rows in [('control_grid',grid),('land',land)]:
        pred=sweep(rows);mismatch=[];ambiguous=resolved=0
        for i,(a,z,r,k) in enumerate(rows):
            if k==3:
                b=brackets.pop((name,i))
                if (int(b['low']),int(b['high']))==((1,2) if ext else (2,1)) and float(b['r'])==r and abs(pred[i]-r)<.005:resolved+=1
                else:ambiguous+=1
            elif k not in (1,2):raise ValueError('unknown reference')
            elif ((pred[i]-r)*side<0)!=(k==1):
                mismatch.append([i,float(a),float(z),float(r),int(k),float(pred[i])])
        result[name]=dict(count=len(rows),unresolved=ambiguous,bracketed=resolved,differences=mismatch)
    if brackets:raise ValueError('unmatched boundary samples')
    actual={(float(a),float(z)):float(r) for a,z,r,_,_ in sur}
    diff=result['land']['differences']
    offsets=[abs(row[-1]-actual[row[1],row[2]])+err for row in diff if (row[1],row[2]) in actual]
    result['land']['unmeasured']=len(diff)-len(offsets)
    result['land']['measured_max_mm']=max(offsets,default=0.)
    return result

def summarize(job,folder,out):
    """Assess the replacement on its own evidence. The original receipt stays unchanged."""
    import WorkbenchThreadTrial as tr,WorkbenchSpindle as sp,WorkbenchP4Audit as audit,WorkbenchP4Probe as probe
    import numpy as np
    obj=tr.obj
    stages=obj(job/'stages.json')
    names=stages['operations']
    review=job/'review'
    receipt=obj(review/'receipt.json')
    if not (audit.diagnostic_thread_replay(job,receipt) or audit.verified(receipt)):
        raise ValueError('missing input checks')
    if not all(audit._verified_entry(n,receipt['checks'][n]) for n in names[:-1]):
        raise ValueError('prior operation not verified')
    if not all(tr.clean_check(obj(folder/q)) for q in ('native_check.json','reopened_check.json')):
        raise ValueError('replacement failed native checks')
    proof=(folder/'review_copy.sha256').read_text('ascii').split()
    if proof!=[tr.sha(mode.cam(folder)),mode.cam(folder).name,tr.sha(folder/'reopened.cls'),'reopened.cls']:
        raise ValueError('reopened part mismatch')
    if (command_blocks(folder/'prior.cls')!=command_blocks(folder/'prior_reopened.cls')
        or tr.sha(folder/'prior_after_ipw.cls')!=tr.sha(folder/'prior_reopened.cls')) or len({
        tr.sha(folder/(f+'.cls')) for f in ('controlled','return','checked','reopened','rechecked')})!=1:
        raise ValueError('CAM paths changed')
    std=[]
    for f in ('prior_reopened.cls','reopened.cls'):std.extend((folder/f).read_text('gb18030').splitlines())
    adv=(folder/'assembly.cls').read_text('gb18030').splitlines()
    ops=obj(review/'spindle.json')['operations']
    if [p['name'] for p in ops]!=names or ops[-1]['rpm']!=3000:raise ValueError('reference speed changed')
    ops[-1]['name']=RELIEF_OP
    tools=sp.tool_plan(stages,obj(review/'reopen.json'))[:-1]+[(RELIEF_OP,mode.cutter(folder).identity[1],89,89)]
    if sp.compare(std,adv,ops)!=len(names) or sp.check_tools(std,adv,tools)!=len(names):
        raise ValueError('tool change or spindle mismatch')
    m=obj(folder/'ipw/material.json')
    if not (m['cache_reset']['paths_unchanged'] and m['checkpoint_removed'] and m['preferences']['restored'] and
            [r['name'] for r in m['operations']]==names[:-1]+[RELIEF_OP] and
            all(r['status']=='GENERATED' for r in m['operations'])):
        raise ValueError('incomplete IPW')
    path=measure_path(job,folder)
    evidence={'verified_operations':len(names),'upstream':names[:-1],'replaced':names[-1],'path':path,
              'part_sha256':proof[0],'clsf_sha256':proof[2],'advanced_sha256':tr.sha(folder/'assembly.cls'),
              'design_sha256':tr.sha(mode.design(folder)),'production_release':False}
    points=obj(job/'samples.json')
    independent=out/'triangles.npy'
    with (folder/'witness.csv').open(encoding='utf-8-sig')as stream:
        witnesses=list(csv.DictReader(stream))
    if not witnesses:raise ValueError('missing original controls')
    evidence['witnesses']=len(witnesses)
    evidence['witness_errors']=sum(r['扫掠一致']!='True' or r['快速接触']!='False' for r in witnesses)
    evidence['ipw_conflicts']=sum(r['IPW一致']!='True' for r in witnesses)
    lines=['独立退刀槽试验副本 · 不用于生产。','共 %d 道，前序未变。铣牙重开过切 0，刀柄碰撞 0。转速与刀号逐道一致。'%len(names)]
    if mode.plain(folder):
        lines[0]=mode.report(folder,stages['cleanup']['motion']['operations'][names[-1]]['helix'])
    lines.append('径向复查 %d 点，最大余量 %.4f mm，最大缺料 %.4f mm，超 0.06 mm %d 点。'%(
        path['surfaces'],path['stock_mm'],path['loss_mm'],path['over_limit']))
    for key in ['comparison','fine']:
        native=obj(folder/('ipw/'+key+'.json'))
        if native['mesh_sha256']!=m['mesh']['file_sha256']:raise ValueError('wrong mesh')
        other=probe.inspect_vertices(np.load(independent,allow_pickle=False).reshape(-1,3),points,
            native['offset_mm'],tr.sha(independent),method='independent geometry')
        for code,source,scan in [('NX','原生',native),('reconstruction','独立',other)]:
            result=corrected(job,folder,scan,key)
            evidence[code+'_'+key]=result
            lines.append('%s %.4g mm，%d 点，残料 %d，疑似缺料 %d，边界未决 %d，异常边 %d。'%(
                source,result['offset'],result['points'],len(result['residual']),len(result['missing']),
                len(result['boundary']),result['irregular']))
    import WorkbenchThreadRaw as raw
    detail=raw.capture(job,folder)
    evidence['raw_validation_sha256']=tr.sha(folder/'raw_validation.json')
    lines.append('刀具 %s 为虚拟 60° 单牙刀，刃顶宽 %.3f mm，独立试验专用。'%(mode.cutter(folder).identity[1],FLAT_WIDTH))
    for stage in ('ipw','ipw_uniform'):
        r=detail[stage]
        pref=tr.obj(folder/stage/'material.json')['preferences']['native_readback']
        label='%s %s 针，弦公差 %s mm'%(
            '自动细化' if pref['VisualizeIpwModelRefinement']=='True' else '固定采样',
            pref['IpwNeedleCountFine'],pref['VisualizeChordalTolerance'])
        lines.append('NX 原始%s回放 · %d 个三角面，逐边关联异常 %d，退化三角面 %d，双向边一致 %s。'%(
            label,r['triangles'],r['incidence_errors'],r['zero_area_triangles'],'是' if r['opposite'] else '否'))
        if stage=='ipw_uniform':
            for key in ['comparison','fine']:
                scan=r[key]
                lines.append('第二档 %.4g mm，%d 点，残料 %d，疑似缺料 %d，边界未决 %d，异常边 %d。'%(
                    scan['offset'],scan['points'],len(scan['residual']),len(scan['missing']),len(scan['boundary']),scan['irregular']))
    import WorkbenchReliefRepair as repair
    try:
        if detail['ipw']['incidence_errors'] or evidence['NX_comparison']['irregular']:
            lines.append(repair.inspect(job,folder))
        repaired=folder/'ipw_repair/audit.json'
        if repaired.exists():evidence['repair_sha256']=tr.sha(repaired)
    except Exception:
        import traceback
        (folder/'repair_error.txt').write_text(traceback.format_exc(),'utf8')
        lines.append('网格副本未通过检查，请查看 repair_error.txt。')
    grid=path['control_grid']
    lines.append('中径 %d 点，双侧夹逼核实 %d 个边界，未决 %d，差异 %d。'%(
        grid['count'],grid['bracketed'],grid['unresolved'],len(grid['differences'])))
    land=path['land']
    lines.append('槽区补充探针 %d 个，原始点位差异 %d，未决 %d。'%(
        land['count'],len(land['differences']),land['unresolved']))
    if land['differences']:
        lines.append('差异点逐条复核，径向偏差含二分误差最大 %.5f mm，缺少对应实测 %d 点。'%(
            land['measured_max_mm'],land['unmeasured']))
    lines.append('整件判定检查原始回放数据。独立扫掠和修复体单独保留。')
    (folder/'relief_evidence.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),'utf8')
    if mode.plain(folder):lines=[line.replace('槽区','牙尾区域') for line in lines]
    (folder/'relief.txt').write_text('\n'.join(lines),'utf8')
    return ' '.join(lines)

def command_blocks(path):
    """Preserve all machining words. Only ignore comments, display paint and line endings."""
    blocks=path.read_bytes().split(b'TOOL PATH/')
    if blocks[0].strip() or len(blocks)<2:raise ValueError('unframed path')
    out={}
    for block in blocks[1:]:
        name=block.split(b',')[0].decode('ascii')
        if name in out:raise ValueError('duplicate operation')
        lines=[q.rstrip() for q in block.splitlines() if q.strip() and not q.startswith((b'PAINT/',b'$$'))]
        if lines[-1]!=b'END-OF-PATH':raise ValueError('incomplete operation')
        out[name]=lines
    return list(out.items())

def join_workpiece(nx,cam,part,ops,check,master,design,fixture,dest):
    """Use one in-process workpiece. Reload only fully checked paths in the isolated test CAM."""
    import complex_cam as cc,ctypes,WorkbenchMaterial as mat
    prog=nx.CAM.CAMSetup.View.ProgramOrder
    view=nx.CAM.CAMSetup.View.Geometry
    group=ops[0].GetParent(prog)
    assert all(o.GetParent(prog).Tag==group.Tag for o in ops)
    assert all(o.GetParent(view).Tag==master.Tag for o in ops)
    original=command_blocks(dest/'prior.cls')
    assert [name for name,_ in original]==[op.Name for op in ops]
    cam.MoveObjects(view,[check],master,nx.CAM.CAMSetup.Paste.Inside)
    with cc._core._builder(cam.CAMGroupCollection.CreateMillGeomBuilder(master))as b:
        b.PartGeometry.GeometryList.Clear(nx.ObjectList.DeleteOption.Delete)
        cc._core._geometry_binding(b,'PartGeometry',[design])
        cc._core._geometry_binding(b,'CheckGeometry',[fixture])
        cc._core._commit(b)
    load=ctypes.CDLL('libufun_cam.dll').UF_CLSF_import
    load.argtypes=(ctypes.c_uint,ctypes.c_char_p)
    load.restype=ctypes.c_int
    # Recompute drill cycles. CLSF import otherwise resets their clearance plane.
    blocks=(dest/'prior.cls').read_bytes().split(b'TOOL PATH/')[1:]
    cycles=[op for op,b in zip(ops,blocks) if b'CYCLE/' in b]
    other=[op for op,b in zip(ops,blocks) if b'CYCLE/' not in b]
    if cycles:cam.GenerateToolPath(cycles)
    cam.DeleteToolPath(other)
    sub=dest/'milling.cls'
    sub.write_bytes(b''.join(b'TOOL PATH/'+b for b in blocks if b'CYCLE/' not in b))
    if load(part.Tag,str(sub).encode('mbcs')):raise ValueError('upstream reimport failed')
    for op in ops+[check]:cam.MoveObjects(prog,[op],group,nx.CAM.CAMSetup.Paste.Inside)
    def export(filename):
        path=dest/filename
        cam.OutputClsf(ops,'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
        return command_blocks(path)
    got=dict(export('imported.cls'))
    changed=[op for op,(name,block) in zip(ops,original)if got[name]!=block]
    for op in changed:
        cam.DeleteToolPath([op])
        cam.GenerateToolPath([op])
    if export('prior_joined.cls')!=original:raise ValueError('joining the workpiece changed motion or parameters')
    if not all(mat.valid_path(o)for o in ops+[check]):raise ValueError('invalid shared workpiece path')
    if [o.Tag for o in group.GetMembers()]!=[o.Tag for o in ops+[check]]:raise ValueError('program order changed')
    (dest/'regenerated.txt').write_text('\n'.join(o.Name for o in cycles+changed),'ascii')
