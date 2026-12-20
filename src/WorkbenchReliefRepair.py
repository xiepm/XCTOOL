"""Local triangulation of small defects in isolated M8 runout test meshes."""
import numpy as np,collections,json
def patch(raw,ids,edge):
    # Compute the directed boundary chain. Exact opposite pairs cancel.
    V=raw.reshape(-1,3)
    removed=set()
    for (a,b),inc in edge.items():
        for f,i in inc:
            for g,j in inc:
                if f<g and ids[f,i]==ids[g,(j+1)%3] and ids[f,(i+2)%3]==ids[g,(j+2)%3]:
                    if f not in removed and g not in removed:removed.update((f,g))
    seed=set()
    affected=set()
    # The IPW can include a zero-area triangle closing a T junction. It
    # has two incident facets on each edge but UF rejects it on reimport.
    # Include it in the boundary walk, then subdivide its opposite face.
    for start in range(0,len(raw),250000):
        block=raw[start:start+250000]
        area=np.cross(block[:,1]-block[:,0],block[:,2]-block[:,0])
        for j in np.flatnonzero(~np.any(area,axis=1)):
            f=start+int(j)
            removed.add(f)
            affected.update(map(int,ids[f]))
    for (a,b),inc in edge.items():
        left=[f for f,i in inc if f not in removed]
        if len(left)>2:seed.update((a,b))
        affected.update((a,b))
    # Include a one-ring buffer around all nonmanifold edges, excluding unaffected faces.
    def near(nodes):
        mask=np.zeros(len(V),dtype=bool)
        mask[list(nodes)]=True
        return np.flatnonzero(np.any(mask[ids],axis=1))

    def rim():
        boundary=collections.Counter()
        for (a,b),inc in edge.items():
            for f,i in inc:
                if f not in removed:boundary[int(ids[f,(i+1)%3]),int(ids[f,i])]+=1
        for f in removed:
            for i in range(3):
                a,b=int(ids[f,i]),int(ids[f,(i+1)%3])
                if (min(a,b),max(a,b))not in edge:boundary[a,b]+=1
        directed=[(a,b)for (a,b),c in boundary.items()for _ in range(c-boundary[b,a])]
        deg=collections.Counter(a for a,b in directed)
        if deg!=collections.Counter(b for a,b in directed):raise ValueError('unbalanced boundary')
        return directed,{a for a,n in deg.items()if n>1}
    for j in range(10):
        if seed:removed.update(map(int,near(seed)))
        directed,seed=rim()
        if not seed:break
    if seed:raise ValueError('branched patches')
    nxt=dict(directed)
    polys=[]
    while nxt:
        a,b=nxt.popitem();loop=[a]
        while b!=a:loop.append(b);b=nxt.pop(b)
        polys.append(loop)
    extra=[]
    # Zero-area triangular openings are T junctions. Subdivide the larger
    # existing triangle along the same line, never insert a zero-area cap.
    originals={}
    for f in near(affected):
        for i in range(3):originals[(int(ids[f,i]),int(ids[f,(i+1)%3]))]=int(f),int(ids[f,(i+2)%3])
    for ids0 in polys:
        P=V[ids0]
        direct=P[1]-P[0]
        if not np.any(np.cross(direct,P-P[0])):
            order=np.argsort((P-P[0])@direct)
            seq=[ids0[int(k)] for k in order]
            for i,a in enumerate(ids0):
                b=ids0[i-1]
                l,r=seq.index(a),seq.index(b)
                if abs(l-r)<=1:continue
                f,t=originals[a,b]
                if f in removed:raise ValueError('conflicting split')
                removed.add(f)
                step=1 if l<r else -1
                for j in range(l,r,step):extra.append(V[[seq[j],seq[j+step],t]])
            continue
        if len(P)==3:extra.append(P);continue
        # NX 2412 faceted PRT stores vertices as float32 metres. Check the
        # saved coordinate itself during topology and surface comparisons.
        mid=(P.mean(axis=0)/1000.).astype(np.float32).astype(np.float64)*1000.
        for i,b in enumerate(P):
            extra.append(np.asarray([P[i-1],b,mid]))
    mask=np.ones(len(raw),dtype=bool);mask[list(removed)]=False
    diameter=max((float(np.linalg.norm(np.ptp(V[L],axis=0))) for L in polys),default=0.)
    if diameter>.5 or any(len(loop)>48 for loop in polys):raise ValueError('unsafe hole size')
    new=np.array(extra,dtype=np.float64).reshape(-1,3,3)
    if len(new) and np.any(np.linalg.norm(np.cross(new[:,1]-new[:,0],new[:,2]-new[:,0]),axis=1)<=0):
        bad=new[np.linalg.norm(np.cross(new[:,1]-new[:,0],new[:,2]-new[:,0]),axis=1)<=0]
        raise ValueError('degenerate patch %d: %s'%(len(bad),bad[:1]))
    affected.update(v for p in polys for v in p)
    ring=near(affected)
    compare=raw[ring[mask[ring]]]
    old=raw[~mask]
    details=dict(removed=len(removed),added=len(new),loops=len(polys),max_span_mm=diameter,
                 probe_before_mm=float(distance(old,np.vstack((compare,new)))),
                 probe_after_mm=float(distance(new,np.vstack((old,compare)))))
    return np.concatenate((raw[mask],new)),details

def distance(pts,target):
    if not len(pts):return 0.
    import WorkbenchP4Probe as probe
    from vtkmodules.vtkCommonDataModel import vtkCellArray
    from vtkmodules.vtkFiltersCore import vtkImplicitPolyDataDistance
    from vtkmodules.util.numpy_support import numpy_to_vtkIdTypeArray
    cloud=probe.cloud(target.reshape(-1,3))
    polys=vtkCellArray()
    polys.SetData(3,numpy_to_vtkIdTypeArray(np.arange(len(target)*3,dtype='int64'),deep=True))
    cloud.SetPolys(polys)
    surface=vtkImplicitPolyDataDistance()
    surface.SetInput(cloud)
    points=np.vstack([pts.reshape(-1,3),pts.mean(axis=1),((pts+np.roll(pts,1,axis=1))/2).reshape(-1,3)])
    values=np.array([abs(surface.EvaluateFunction(p)) for p in points])
    if not np.isfinite(values).all():raise ValueError("invalid distances")
    return values.max()

def inspect(job,folder):
    """Repair a derivative only. The unedited NX result and its acceptance gate stay separate."""
    import WorkbenchThreadTrial as tr,WorkbenchThreadRelief as rel
    import WorkbenchP4Probe as probe,WorkbenchThreadMesh as tm,WorkbenchMeshRepair as mm
    rawfile=folder/'ipw/final_ipw.json'
    original=tr.sha(rawfile)
    if original!=tr.obj(folder/'ipw/material.json')['mesh']['file_sha256']:raise ValueError('native mesh changed')
    raw=probe.native_vertices(rawfile).reshape(-1,3,3)
    ids,edges=mm.extract(raw)
    if not edges:
        if tr.obj(folder/'ipw/comparison.json')['boundary_or_nonmanifold_edges']:
            raise ValueError('raw topology measurements disagree')
        return '原始三角网格无异常边。'
    target=folder/'ipw_repair'
    triangles,details=patch(raw,ids,edges)
    target.mkdir(exist_ok=True)
    details.update(raw_sha256=original,raw_edges=len(edges),source='NX IPW with local patches, not a raw NX mesh',
                   production_release=False)
    del ids,edges,raw
    fixed,bad=mm.extract(triangles)
    if bad:raise ValueError('edge incidence check failed')
    for start in range(0,len(triangles),250000):
        part=triangles[start:start+250000]
        normals=np.cross(part[:,1]-part[:,0],part[:,2]-part[:,0])
        if not np.isfinite(normals).all() or not np.all(np.any(normals,axis=1)):
            raise ValueError('invalid or degenerate triangle after repair')
    # Require opposite directed use of every edge, including untouched regions.
    a=fixed.ravel();b=np.roll(fixed,-1,axis=1).ravel()
    forward=a<b
    if np.any(a==b) or not np.array_equal(np.sort((a[forward]<<32)+b[forward]),np.sort((b[~forward]<<32)+a[~forward])):
        raise ValueError('inconsistent mesh winding')
    del a,b,fixed,forward
    delta=max(details['probe_before_mm'],details['probe_after_mm'])
    details['topology_edges']=0
    details['within_sample_limit']=bool(delta<.06)
    output=target/'IPW_REPAIRED.ply'
    tm.export_ply(triangles,output,'XC patched native IPW derivative mm - diagnostic only')
    details['file_sha256']=tr.sha(output)
    samples=tr.obj(job/'samples.json')
    text=[]
    for key in ('comparison','fine'):
        primary=tr.obj(folder/('ipw/'+key+'.json'))
        if primary['mesh_sha256']!=original:raise ValueError('native evidence mismatch')
        result=probe.inspect_vertices(triangles.reshape(-1,3),samples,primary['offset_mm'],details['file_sha256'],
            method=details['source'])
        control=rel.corrected(job,folder,result,key)
        details[key]=control
        text.append('%.4g mm 残料 %d、疑似缺料 %d、边界待核 %d、异常边 %d'%(
            control['offset'],len(control['residual']),len(control['missing']),len(control['boundary']),control['irregular']))
    summary='修复网格副本 · '+ '；'.join(text)+'。原始网格未替换。补片双向抽样最大偏差 %.5f mm。'%delta
    if not details['within_sample_limit']:summary+='局部修补偏差超限，禁止采用。'
    (target/'audit.json').write_text(json.dumps(details,ensure_ascii=False,indent=2),'utf8')
    (target/'summary.txt').write_text(summary,'utf8')
    return summary
