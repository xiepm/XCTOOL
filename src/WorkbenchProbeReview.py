"""Review edge-adjacent dual-offset probes. This is local evidence only.
Preserve comparison.json and fine.json and the source IPW byte for byte.
The sum of distances to the two surfaces is 2-Lipschitz. On each subsegment
either the two classifications agree and neither boundary can enter, or a
strict bound on that sum must stay below the original test offset.
"""
from pathlib import Path
import copy, hashlib, json, math, os, subprocess, sys
from itertools import product

SEGMENTS = 32
GUARD = .0001

def _sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def _check(value,why):
    if not value:
        raise ValueError(why)

def _unit(v):
    m = math.hypot(*v)
    _check(m > 1.e-12 and math.isfinite(m),'invalid orientation')
    return tuple(x/m for x in v)

def _along(p,v,t):
    return tuple(a+b*t for a,b in zip(p,v))

def _support(p,limit):
    # Opposite pairs near each endpoint must independently witness both solids
    # and both voids. No smoothing, moving or deleting the original probes.
    for u in product((-1,0,1),repeat=3):
        if u <= (0,0,0):
            continue
        n = _unit(u)
        for r in (.8,.95,.5):
            yield (_along(p,n,-r*limit), _along(p,n,r*limit))

def _segment(p,v,t):
    return [_along(p,v,t*k/SEGMENTS) for k in range(SEGMENTS+1)]

def linear_audit(edges,nearest,limit=.06):
    """Distance to a closed triangle set is 1-Lipschitz, including at a corner.
    Certify complete straight edges by subdivision. Curves supply endpoints only.
    """
    from functools import lru_cache
    @lru_cache(maxsize=50000)
    def sample(point):
        dist,closest=nearest(point)
        _check(math.isfinite(dist) and dist>=0 and abs(math.dist(point,closest)-dist)<GUARD,
               'invalid edge-to-IPW witness')
        return dist,list(closest)
    records=[]
    for edge in edges:
        ends=[tuple(p) for p in edge['vertices']]
        _check(len(ends)==2 and all(len(p)==3 and all(map(math.isfinite,p)) for p in ends),'missing edge vertices')
        a,b=ends
        worst=max(ends,key=lambda p:sample(p)[0])
        bound=sample(worst)[0]
        todo=[(a,b,0)] if edge['linear'] else []
        while todo:
            left,right,depth=todo.pop()
            diameter=math.dist(left,right)
            high=.5*(sample(left)[0]+sample(right)[0]+diameter)
            if high+GUARD<limit or depth>=18 or sample(worst)[0]+GUARD>=limit:
                bound=max(bound,high)
                continue
            mid=tuple(.5*(x+y)for x,y in zip(left,right))
            if sample(mid)[0]>sample(worst)[0]:worst=mid
            todo.extend(((left,mid,depth+1),(mid,right,depth+1)))
        records.append(dict(tag=edge['tag'],linear=edge['linear'],bound=bound,maximum_observed=sample(worst)[0],
                            witness=worst,closest=sample(worst)[1],passed=bound+GUARD<limit))
    return dict(edges=len(records),straight=sum(r['linear']for r in records),queries=sample.cache_info().misses,
                limit=limit,passed=bool(records) and all(r['passed']for r in records),records=records)

def _worker(mesh,request,target):
    import numpy as np
    from WorkbenchP4Probe import native_vertices, cloud, vtkCellArray, numpy_to_vtkIdTypeArray
    from WorkbenchP4Probe import vtkSelectEnclosedPoints, vtk_to_numpy, vtkCleanPolyData
    from vtkmodules.vtkCommonDataModel import vtkStaticCellLocator
    from vtkmodules.vtkCommonCore import reference
    coords = json.loads(request.read_bytes())
    edges=coords.pop('edges',[]) if isinstance(coords,dict) else []
    if edges:coords=coords['points']
    a = native_vertices(mesh)
    p = cloud(a)
    faces = vtkCellArray()
    faces.SetData(3,numpy_to_vtkIdTypeArray(np.arange(len(a),dtype='int64'),deep=True))
    p.SetPolys(faces)
    clean = vtkCleanPolyData()
    clean.SetInputData(p)
    clean.SetTolerance(0.)
    clean.Update()
    solid = clean.GetOutput()
    loc = vtkStaticCellLocator()
    loc.SetDataSet(solid)
    loc.BuildLocator()
    check = vtkSelectEnclosedPoints()
    check.SetInputData(cloud(np.asarray(coords,dtype=float)))
    check.SetSurfaceData(solid)
    check.SetTolerance(1.e-8)
    check.Update()
    arr = vtk_to_numpy(check.GetOutput().GetPointData().GetArray('SelectedPoints'))
    _check(len(coords)==len(arr),'IPW query count changed')
    out=[]
    for x,inside in zip(coords,arr):
        q=[0.,0.,0.]
        cell,sub,dist=reference(0),reference(0),reference(0.)
        loc.FindClosestPoint(x,q,cell,sub,dist)
        _check(int(cell)>=0 and abs(math.dist(x,q)**2-float(dist))<1.e-8,'no closest triangle')
        out.append([1 if inside else 2,math.dist(x,q),q,int(cell)])
    def near(point):
        q=[0.,0.,0.]
        cell,sub,dist=reference(0),reference(0),reference(0.)
        loc.FindClosestPoint(point,q,cell,sub,dist)
        _check(int(cell)>=0,'missing edge target')
        return math.sqrt(float(dist)),q
    audit=linear_audit(edges,near) if edges else None
    target.write_text(json.dumps([_sha(mesh),_sha(request),out,audit], allow_nan=False),'utf8')

def _native(ctx,nx):
    session=nx.UF.UFSession.GetUFSession()
    uf=session.Modeling
    body=ctx['body']
    bounds=[]
    for face in body.GetFaces():
        box=list(session.ModlGeneral.AskBoundingBox(face.Tag))
        _check(len(box)==6 and all(map(math.isfinite,box)),'invalid NX bounds')
        bounds.append((int(face.Tag),box))
    _check(set(f for f,b in bounds)==set(ctx['faces']),'target face identity changed')
    def sign(p):
        v=int(uf.AskPointContainment(list(p),body.Tag))
        _check(v in (1,2,3),'NX containment unavailable')
        return v
    def query(p):
        # Exact trimmed faces, including adjacent and opposite walls.
        # The solid alone would report zero for interior points.
        x,y,z=p
        candidates=sorted((max(0.,b[0]-x,b[1]-y,b[2]-z,x-b[3],y-b[4],z-b[5]),t) for t,b in bounds)
        low,high=math.inf,math.inf
        witness=None
        for bound,t in candidates:
            if bound>high+.001:
                break
            dist,_,hit,err=uf.AskMinimumDist3(2,0,t,1,list(p),0,[0.,0.,0.])
            _check(0<=err and 0<=dist and math.isfinite(err+dist),'NX face distance unavailable')
            actual=math.dist(p,hit)
            _check(abs(actual-dist)<=err+GUARD,'inconsistent trimmed-face witness')
            low=min(low,min(dist,actual)-err)
            if max(dist,actual)+err<high:
                high=max(dist,actual)+err
                witness=[t,list(hit),err]
        _check(witness is not None,'empty target body')
        return [max(0.,low),high,*witness]
    return sign,query

def _lines(ctx,points,both,oblique):
    result=[]
    for scan in both:
        limit=float(scan['offset_mm'])
        for t,s in scan['faces'].items():
            _check(s['count']==len(points[t]) and s['count']>0,'missing original sample')
            for issue,sgn in (('stock',1),('missing',-1)):
                for i in s[issue]:
                    p=points[t][i]
                    result.append((limit,t,i,issue,p[:3],p[3:],sgn))
        for tag in sorted(oblique):
            t=str(tag)
            for i,p in enumerate(points[t]):
                faces=ctx['info'][int(t)]['normal_samples']
                source=next(u for u in faces if u.get('trimmed_membership_verified') and math.dist(p[:3],u['point'])<1.e-7)
                n=_unit(source['normal'])
                for sgn in (-1,1):
                    result.append((limit,t,i,'oblique',p[:3],p[3:],sgn))
                    result.append((limit,t,i,'normal',p[:3],n,sgn))
    return result

def _requests(lines):
    points={}
    for limit,t,i,kind,p,v,sgn in lines:
        _check(math.isfinite(limit) and 0<limit and abs(math.hypot(*v)-1)<1.e-6,'invalid probe')
        seq=_segment(p,v,sgn*limit)
        points.update(dict.fromkeys(seq))
        for x in [seq[0]]+([seq[-1]] if kind in ('stock','missing') else []):
            for a,b in _support(x,limit):
                points[a]=points[b]=None
    return list(points)

def _judge(lines,native,ipw):
    from functools import lru_cache
    sign,measure=native
    sign=lru_cache(maxsize=None)(sign)
    measure=lru_cache(maxsize=None)(measure)
    @lru_cache(maxsize=None)
    def bracket(p,limit):
        for a,b in _support(p,limit):
            if min(ipw[a][1],ipw[b][1])<=GUARD or ipw[a][0]==ipw[b][0]:
                continue
            if sign(a)==ipw[a][0] and sign(b)==ipw[b][0] and min(measure(a)[0],measure(b)[0])>GUARD:
                return [list(a),list(b),sign(a),sign(b),measure(a),measure(b),ipw[a],ipw[b]]
        return None
    evidence=[]
    for limit,t,i,kind,p,v,sgn in lines:
        pts=_segment(p,v,sgn*limit)
        mismatch=kind in ('stock','missing')
        rec=dict(offset=limit,tag=t,index=i,issue=kind,sign=sgn,samples=[],intervals=[])
        evidence.append(rec)
        for x in pts:
            a=measure(x)
            b=ipw[x]
            reverse=measure(tuple(b[2]))
            rec['samples'].append(dict(x=x,cad=a,containment=sign(x),ipw=b,reverse_cad=reverse))
        first,last=rec['samples'][0],rec['samples'][-1]
        normal=kind=='normal'
        expected=2 if sgn==1 else 1
        valid=(first['cad'][1]<=GUARD and
               (normal or last['containment']==expected) and
               (not mismatch or (last['ipw'][0]!=expected and last['cad'][1]+GUARD<limit)))
        rec['bracket']=bracket(pts[0],limit)
        if mismatch:
            rec['tip_bracket']=bracket(pts[-1],limit)
        valid=valid and bool(rec['bracket']) and (not mismatch or bool(rec['tip_bracket']))
        for left,right in zip(rec['samples'],rec['samples'][1:]):
            gap=math.dist(left['x'],right['x'])
            endpoints=[left,right]
            same=all(u['containment']==u['ipw'][0]==left['containment'] and
                     min(u['cad'][0],u['ipw'][1])>gap/2+GUARD for u in endpoints)
            # Every location on the interval lies within gap/2 of an endpoint.
            # Both nearest-surface witnesses are therefore within this bound
            # of the opposite surface, including between the sampled locations.
            # Integrating the two endpoint cones gives the tightest
            # upper bound available from this pair of witnesses.
            bound=.5*sum(u['cad'][1]+u['ipw'][1] for u in endpoints)+gap+GUARD
            local=same or bound<limit
            rec['intervals'].append([same,bound,local])
            valid=valid and local
        # Actual reverse witnesses, including the two original endpoints.
        valid=valid and all(u['reverse_cad'][1]+GUARD<limit for u in rec['samples'])
        rec['local_band_confirmed']=bool(valid)
    return evidence

def review(ctx,nx,folder,stage,both,oblique_tags=()):
    """Return derived scans and an evidence summary, untouched raw scans on failure."""
    from WorkbenchPaths import PYTHON
    dest=Path(folder)/stage
    mesh=dest/'final_ipw.json'
    samples=Path(folder)/'samples.json'
    req=dest/'edge_queries.json'
    response=dest/'edge_ipw.json'
    detail=dest/'edge_review.json'
    oblique=set(map(int,oblique_tags or ())) | set(map(int, ctx.get('oblique_tags',())))
    summary=dict(scope='local probe segments only',confirmed=0,oblique_ok=False,production_release=False)
    try:
        mh=_sha(mesh)
        sh=_sha(samples)
        _check(len(both)==2 and [v['offset_mm'] for v in both]==[.18,.06],'unexpected test offsets')
        points=json.loads(samples.read_bytes())
        for v in both:
            _check(v['mesh_sha256']==mh and v['boundary_or_nonmanifold_edges']==0 and
                   set(points)==set(v['faces'])==set(map(str,ctx['faces'])) and
                   v['sample_count']==sum(map(len,points.values())),'incomplete surface data')
            for k in ('stock','missing'):
                _check(v[k]==sum(len(u[k]) for u in v['faces'].values()),'inconsistent counts')
        lines=_lines(ctx,points,both,oblique)
        _check(len(lines)<=384,'too many local checks')
        edges=[{k:e[k] for k in ('tag','linear','vertices')}for e in ctx.get('target_edges',[])]
        if not lines and not edges:
            summary.update(oblique_ok=not oblique)
            return both,summary
        coords=_requests(lines) or [tuple(edges[0]['vertices'][0])]
        req.write_text(json.dumps(dict(points=coords,edges=edges) if edges else coords,allow_nan=False),'utf8')
        command=[str(PYTHON),str(Path(__file__).resolve()),str(mesh),str(req),str(response)]
        env={**os.environ,'PYTHONHOME':'','PYTHONPATH':'','OMP_NUM_THREADS':'2','VTK_SMP_MAX_THREADS':'2'}
        proc=subprocess.run(command,cwd=dest,env=env,creationflags=0x08000000,capture_output=True,timeout=180)
        _check(proc.returncode==0,proc.stderr.decode('utf8','replace')[-600:])
        hash1,hash2,data,audit=json.loads(response.read_bytes())
        if edges:
            _check(len(edges)==audit['edges'] and {r['tag'] for r in audit['records']}=={e['tag'] for e in edges},
                   '边界见证不完整')
            summary['edge_probe']={k:v for k,v in audit.items() if k!='records'}
        _check(hash1==mh==_sha(mesh) and hash2==_sha(req) and sh==_sha(samples)
               and len(coords)==len(data),'review input changed')
        evidence=_judge(lines,_native(ctx,nx),dict(zip(coords,data)))
        derived=copy.deepcopy(both)
        failed=set()
        for r in evidence:
            t=r['tag']
            if r['issue'] in ('oblique','normal') and not r['local_band_confirmed']:
                failed.add(int(t))
        for r in evidence:
            key=r['issue']
            if key not in ('stock','missing') or int(r['tag']) in failed or not r['local_band_confirmed']:
                continue
            out=next(x for x in derived if x['offset_mm']==r['offset'])
            out['faces'][r['tag']][key].remove(r['index'])
            out[key]-=1
            summary['confirmed']+=1
        def counts(scans):
            return [{k:x[k] for k in ('offset_mm','stock','missing')} for x in scans]
        summary.update(oblique_ok=not failed,oblique_checked=sorted(oblique),oblique_open=sorted(failed),
                       raw=counts(both),unresolved=counts(derived),samples_sha256=sh,mesh_sha256=mh,
                       detail=detail.name,guard_mm=GUARD,segments=SEGMENTS)
        detail.write_text(json.dumps(dict(summary=summary,lines=evidence,edge_probe=audit),allow_nan=False),'utf8')
        summary['detail_sha256']=_sha(detail)
        return derived,summary
    except Exception as err:
        summary.update(error=str(err),confirmed=0,oblique_ok=False)
        return both,summary

def validated(folder,stage,summary,both):
    """Bind every reclassified sample back to the saved NX mesh and two raw scans."""
    root=Path(folder)
    dest=root/stage
    detail=dest/'edge_review.json'
    _check(summary.get('oblique_ok') and summary.get('detail_sha256')==_sha(detail)
           and summary.get('mesh_sha256')==_sha(dest/'final_ipw.json')
           and summary.get('samples_sha256')==_sha(root/'samples.json'),'局部复核文件不一致')
    doc=json.loads(detail.read_bytes())
    _check(doc['summary']=={k:v for k,v in summary.items() if k!='detail_sha256'},'局部复核摘要已变化')
    audit=doc['edge_probe']
    _check(audit and audit['passed'] and summary['edge_probe']=={k:v for k,v in audit.items()if k!='records'}
           and audit['edges']==len(audit['records'])==len({r['tag']for r in audit['records']})>0
           and audit['limit']==.06 and all(r['passed'] and r['bound']+GUARD<.06 for r in audit['records']),
           '边界端点或直边距离证据不完整')
    samples=json.loads((root/'samples.json').read_bytes())
    expected=set()
    for scan in both:
        offset=scan['offset_mm']
        _check(scan['mesh_sha256']==summary['mesh_sha256'] and not scan['boundary_or_nonmanifold_edges'],
               '网格不完整或偏差档位来源不同')
        for t,s in scan['faces'].items():
            for kind in ('stock','missing'):
                expected.update((offset,t,i,kind,1 if kind=='stock' else -1) for i in s[kind])
        for tag in summary['oblique_checked']:
            t=str(tag)
            expected.update((offset,t,i,k,sign) for i in range(len(samples[t]))
                            for k in ('normal','oblique') for sign in (-1,1))
    checked=set()
    for row in doc['lines']:
        key=tuple(row[k] for k in ('offset','tag','index','issue','sign'))
        _check(key in expected and key not in checked and row['local_band_confirmed'] is True
               and row['bracket'] and (key[3] in ('normal','oblique') or row['tip_bracket'])
               and len(row['intervals'])==SEGMENTS and all(x[2] is True for x in row['intervals'])
               and len(row['samples'])==SEGMENTS+1
               and all(x['reverse_cad'][1]+GUARD<key[0] for x in row['samples']),'局部测点证据不完整')
        checked.add(key)
    _check(checked==expected and len(both)==len(summary['raw'])==len(summary['unresolved'])==2
           and sum(v['stock']+v['missing'] for v in both)==summary['confirmed']
           and all(all(before[k]==v[k] for k in ('offset_mm','stock','missing')) and
                   after['offset_mm']==v['offset_mm'] and after['stock']==after['missing']==0
                   for before,after,v in zip(summary['raw'],summary['unresolved'],both)),
           '仍有未核实的偏差测点')
    return True

if __name__=='__main__':
    _worker(*map(Path,sys.argv[1:]))
