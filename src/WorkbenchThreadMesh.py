"""Independent cylindrical sweep on the closed NX IPW before threading.

Only for the isolated M8 study. Keeps every native mesh. Does not authorize NC.
"""
import WorkbenchThreadPlain as mode
from pathlib import Path
import sys,math,json,csv
import numpy as np
from numba import njit
import manifold3d as solid
import WorkbenchThreadForm as form
import WorkbenchThreadTrial as trial
import WorkbenchP4Probe as probe

@njit
def exclude_882132(obs,limit,precision):
    box=np.zeros((100,6))
    box[0,3:]=[3.0001,3.0001,.69283]
    count=1;n=0;free=0;eliminated=0
    while count>0:
        count-=1
        x,y,h,u,v,w=box[count]
        n+=1
        if n>limit:return 0,n,free,eliminated
        # Enlarge the possible contact zone relative to the vendor DXF.
        r=3.00011-1.730*max(0.,abs(h)-w)
        if max(0.,abs(x)-u)**2+max(0.,abs(y)-v)**2>r*r:
            free+=1
            continue
        # Require a single protected design point to be strictly inside
        # even the smallest cutter cross-section everywhere in this box.
        covered=False
        for i in range(len(obs)):
            xx,yy,zz=obs[i]
            depth=abs(zz-h)+w
            if depth>=.68270:continue
            small=2.98990-1.733*(depth+.010)
            if (abs(x-xx)+u)**2+(abs(y-yy)+v)**2<small*small:
                covered=True
                break
        if covered:
            eliminated+=1
            continue
        longest=max(u,v,1.73*w)
        if longest<precision:return 0,n,free,eliminated
        j=0 if longest==u else 1 if longest==v else 2
        if count+1>=len(box):return 0,n,free,eliminated
        box[count,j+3]*=.5
        box[count+1]=box[count]
        box[count,j]-=box[count,j+3]
        box[count+1,j]+=box[count,j+3]
        count+=2
    return 1,n,free,eliminated

@njit
def envelope(motion, profile, outer, angles, zs):
    # On a radial ray, each affine flank spans u +/- sqrt(r^2-v^2).
    # Maximise sign*u + sqrt(A*t^2+2*B*t+C) over clipped segment t.
    # r >= 0. Its sqrt term is concave on |v| <= r. Include both
    # endpoints and its only possible interior maximum for each flank.
    sign=-1. if outer else 1.
    initial=-4.1 if outer else 3.20
    res=np.full((len(angles),len(zs)),initial)
    for j in range(len(angles)):
        co,si=math.cos(angles[j]),math.sin(angles[j])
        for i in range(len(motion)-1):
            if not motion[i+1,3]:continue
            x,y,z=motion[i,:3]
            X,Y,Z=motion[i+1,:3]
            if min(z,Z)>zs[-1] or max(z,Z)+profile[-1,1]<zs[0]:continue
            u=co*x+si*y;v=co*y-si*x
            du=co*X+si*Y-u;dv=co*Y-si*X-v
            if outer and (max(u,u+du)<=0 or min(u,u+du)>4.1+profile[1,0]):continue
            if min(v,v+dv)>profile[1,0] or max(v,v+dv)<-profile[1,0]:continue
            dz=Z-z
            for side in range(len(profile)-1):
                r0,h0=profile[side]
                r1,h1=profile[side+1]
                slope=(r1-r0)/(h1-h0)
                dr=-dz*slope
                A=dr*dr-dv*dv
                first=np.searchsorted(zs,min(z,Z)+h0)
                end=np.searchsorted(zs,max(z,Z)+h1,side='right')
                for idx in range(first,end):
                    h=zs[idx]-z
                    if dz==0.:
                        lo=0.;hi=1.
                    else:
                        t1=(h-h0)/dz;t2=(h-h1)/dz
                        lo=max(0.,min(t1,t2));hi=min(1.,max(t1,t2))
                        if lo>hi:continue
                    r=r0+slope*(h-h0)
                    B=r*dr-v*dv;C=r*r-v*v
                    if sign*u+max(sign*du*lo,sign*du*hi)+max(r+dr*lo,r+dr*hi)<=res[j,idx]:continue
                    candidate=-1.
                    denom=du*du-A
                    if abs(A)>1.e-15 and denom>1.e-16:
                        q=(r*dv-v*dr)**2/denom
                        candidate=(-sign*du*math.sqrt(q)-B)/A
                    elif abs(B)>1.e-14 and du*du>1.e-16:
                        candidate=((B/du)**2-C)/(2*B)
                    for t in (lo,hi,candidate):
                        if not lo<=t<=hi:continue
                        rad=(r+dr*t)**2-(v+dv*t)**2
                        if rad<0.:continue
                        hit=sign*(u+du*t)+math.sqrt(rad)
                        if hit>res[j,idx]:res[j,idx]=hit
    return res*sign

def shell(ctr,angles,zs,r):
    n,m=r.shape
    assert np.isfinite(r).all() and r.min()>3. and r.max()<4.2
    pts=np.column_stack(((np.cos(angles)[:,None]*r).ravel(),(np.sin(angles)[:,None]*r).ravel(),np.tile(zs,n)))
    ids=np.arange(n*m).reshape(n,m)
    nxt=np.roll(ids,-1,axis=0)
    a,b,c,d=(x.ravel()for x in (ids[:,:-1],nxt[:,:-1],nxt[:,1:],ids[:,1:]))
    faces=np.vstack((np.c_[a,b,c],np.c_[a,c,d],np.c_[nxt[:,0],ids[:,0],np.full(n,n*m)],np.c_[ids[:,-1],nxt[:,-1],np.full(n,n*m+1)]))
    pts=np.vstack((pts,[0,0,zs[0]],[0,0,zs[-1]]))
    shape=solid.Manifold(solid.Mesh64(np.ascontiguousarray(pts),np.ascontiguousarray(faces,dtype=np.uint64)))
    assert shape.volume()>0 and shape.genus()==0
    return shape.translate(ctr)

def reconstruct(job,dest,model,n,step):
    if not __debug__:raise ValueError('optimized execution unsupported')
    h=trial.obj(job/'stages.json')
    assert h['operations'][:-1]==[v['name'] for v in trial.obj(job/'after/material.json')['operations']]
    zone=h['cleanup']['motion']['operations'][h['operations'][-1]]['helix']
    x,y,top=zone['center'];outer=zone['external']
    dxf=mode.cutter(dest) if mode.plain(dest) else form.trial_form(model,mode.design(dest).is_file())

    assert trial.sha(dest/'controlled.cls')==trial.sha(dest/'return.cls')==trial.sha(dest/'checked.cls')
    path=np.array(form.linear_motion((dest/'controlled.cls').read_text('ascii'),dxf))
    path[:,:2]-=[x,y]
    zmin=top-zone['depth_mm']-1.
    zs=np.linspace(zmin,top+.10,round((top+.10-zmin)/step)+1)
    theta=np.arange(n)*math.tau/n
    r=envelope(path,np.array(dxf.edge),outer,theta,zs)
    print('grid',r.shape,'radii',r.min(),r.max(),flush=True)
    base=job/'after/final_ipw.json'
    assert trial.sha(base)==trial.obj(base.with_name('comparison.json'))['mesh_sha256']
    assert not trial.obj(base.with_name('comparison.json'))['boundary_or_nonmanifold_edges']
    pts,tri=np.unique(probe.native_vertices(base).reshape(-1,3),axis=0,return_inverse=True)
    stock=solid.Manifold(solid.Mesh64(pts,np.ascontiguousarray(tri.reshape(-1,3),dtype=np.uint64)))
    assert stock.volume()>0
    env=shell([x,y,0],theta,zs,r)
    if outer:
        # Annular subtraction is limited to the isolated cylindrical boss.
        # Bound the domain against the pre-thread stock before constructing it.
        radial=np.hypot(pts[:,0]-x,pts[:,1]-y)
        assert not np.any((pts[:,2]>=zmin)&(radial>4.04)&(radial<13.))
        env=solid.Manifold.cylinder(top+.06-zmin,4.5,quality=n).translate([x,y,zmin+.02])-env
    new=stock-env
    print('status',new.status(),'triangles',new.num_tri(),'volume removed',stock.volume()-new.volume(),flush=True)
    assert 0<new.volume()<stock.volume() and new.status()==solid.Error.NoError
    out=dest/('independent_%d_%d'%(n,round(step*10000)))
    out.mkdir()
    mesh=new.to_mesh64()
    raw=mesh.vert_properties[mesh.tri_verts,:3]
    np.save(out/'triangles.npy',raw)
    export_ply(raw,out/'verification.ply')
    return out

def verify(job,dest,out):
    """Run the same parity test on the derivative, with explicit provenance."""
    data=out/'triangles.npy'
    pts=trial.obj(job/'samples.json')
    q=trial.obj(dest/'ipw/comparison.json')
    arr=np.load(data,allow_pickle=False).reshape(-1,3)
    with (dest/'witness.csv').open(encoding='utf-8-sig')as stream:
        witnesses=list(csv.DictReader(stream))
    expected={(t['面号'],int(t['序号']))for t in witnesses if t['详细设计']=='参考牙槽内'}
    wording='Independent radial sweep on pre-thread IPW, NOT an NX IPW'
    r=probe.inspect_vertices(arr,pts,q['offset_mm'],trial.sha(data),method=wording)
    missing={(tag,i)for tag,row in r['faces'].items() for i in row['missing']}
    if mode.design(dest).is_file():
        import WorkbenchThreadRelief as relief
        rel=relief.corrected(job,dest,r,'comparison')
        if rel['boundary'] or r['stock']:raise ValueError('unexpected stock or indeterminate comparison')
        with (dest/'targets.csv').open('r',encoding='ascii')as stream:
            expected={(t['face'],int(t['index']))for t in csv.DictReader(stream) if t['source']=='comparison' and t['in']=='2'}
    report=(f"{wording}\nTriangles {r['triangles']}, edges {r['boundary_or_nonmanifold_edges']}, "
            f"samples {r['sample_count']}, stock {r['stock']}, missing relative to symbolic shape {r['missing']}, "
            f"unexpected loss {len(missing-expected)}, residual at design grooves {len(expected-missing)}")
    (out/'diagnostic.json').write_text(json.dumps(r),'utf8')
    (out/'summary.txt').write_text(report,'utf8')
    print(report,flush=True)
    return report

def export_ply(raw,path,caption='XC independent sweep mm - not native IPW - no release'):
    """Preserve the checked double coordinates and exact connectivity on disk."""
    points,indices=np.unique(raw.reshape(-1,3),axis=0,return_inverse=True)
    if len(points)>=2**31:raise ValueError('index limit')
    dtype=np.dtype([('n','u1'),('v','<i4',(3,))])
    faces=np.empty(len(raw),dtype=dtype)
    faces['n']=3
    faces['v']=indices.reshape(-1,3)
    header=('ply\nformat binary_little_endian 1.0\n'
        f'comment {caption}\n'
        f'element vertex {len(points)}\nproperty double x\nproperty double y\nproperty double z\n'
        f'element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n').encode('ascii')
    with path.open('xb')as stream:
        stream.write(header)
        points.astype('<f8',copy=False).tofile(stream)
        faces.tofile(stream)
    with path.open('rb')as stream:
        if stream.read(len(header))!=header:raise ValueError('PLY header mismatch')
        vertices=np.fromfile(stream,dtype='<f8',count=points.size).reshape(-1,3)
        cells=np.fromfile(stream,dtype=dtype)
        if (len(cells)!=len(raw) or not (cells['n']==3).all() or
                not np.array_equal(vertices[cells['v']],raw)):
            raise ValueError('PLY geometry mismatch')

def terminal_access(dest,zone,reference):
    """Prove exclusion where possible. Failure to prove never implies a safe path."""
    with (dest/'terminal_solid.csv').open(encoding='ascii') as f:
        protected=list(csv.DictReader(f))
    if not protected or any(r['ref']!=reference or r['code']!='1' for r in protected):
        raise ValueError('unbound terminal controls')
    material=np.asarray([[float(row[key]) for key in ('x','y','z')] for row in protected])
    if not np.isfinite(material).all():raise ValueError('invalid terminal controls')
    x,y,_=zone['center']
    # Independently test the entire linear sweep against *all* NX protected points.
    radial=np.array([float(r['r']) for r in protected])
    ang,ai=np.unique([float(r['a']) for r in protected],return_inverse=True)
    z,zi=np.unique(material[:,2],return_inverse=True)
    expected=np.column_stack((x+radial*np.cos(ang[ai]),y+radial*np.sin(ang[ai])))
    if not np.allclose(expected,material[:,:2],rtol=0.,atol=1.e-8):
        raise ValueError('terminal guard coordinates changed')
    path=np.array(form.linear_motion((dest/'controlled.cls').read_text('ascii')))
    path[:,:2]-=[x,y]
    outer=zone['external']
    mesh=envelope(path,np.array(form.CATALOG_FORM.points[1:4]),outer,ang,z)
    penetration=(mesh[ai,zi]-radial)*(-1 if outer else 1)
    affected=np.flatnonzero(penetration>=0.)
    with (dest/'terminal_contact.csv').open('x',encoding='ascii',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['x_mm','y_mm','z_mm','radial_difference_mm'])
        for i in affected:writer.writerow([*material[i],penetration[i]])
    worst=max(0.,float(np.max(penetration)))
    detail=f'牙尾保护点 {len(material)}，刀刃触及 {len(affected)}，最大径向偏差 {worst:.6f} mm。'
    with (dest/'section_check.csv').open(encoding='ascii') as f:
        rows=[r for r in csv.DictReader(f) if r['region']=='bottom' and r['check']=='residual']
    excluded=0
    with (dest/'terminal_access.csv').open('x',encoding='ascii',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['angle_rad','z_mm','x_mm','y_mm','excluded','boxes','free','interfering'])
        for row in rows:
            a,r,z=map(float,(row['angle_rad'],row['mid_radius_mm'],row['z_mm']))
            point=np.array([x+r*math.cos(a),y+r*math.sin(a),z])
            relative=material-point
            relative=relative[abs(relative[:,2])<=1.386]
            order=np.argsort(np.sum(relative**2,axis=1))
            status,n,free,blocked=exclude_882132(relative[order],120000,.0004)
            if status and n!=2*(free+blocked)-1:raise ValueError('incomplete box cover')
            writer.writerow([a,z,*point[:2],status,n,free,blocked])
            excluded+=status
    return detail+f'下端残料 {len(rows)} 点，其中 {excluded} 点用该单牙刀沿固定 +Z 轴无法在保留参考实体的同时切到，其余点可达性未定。'

def section_check(job,dest,model):
    """Classify all midpoint probes, including those outside the original IPW sample."""
    h=trial.obj(job/'stages.json')
    zone=h['cleanup']['motion']['operations'][h['operations'][-1]]['helix']
    x,y,top=zone['center']
    mid=(zone['lower_radius_mm']+zone['upper_radius_mm'])/2
    angles,heights=form.control_grid(zone)
    heights=np.array(heights)
    order=np.argsort(heights)
    shape=mode.cutter(dest) if mode.plain(dest) else form.trial_form(model,mode.design(dest).is_file())

    if not trial.sha(dest/'controlled.cls')==trial.sha(dest/'checked.cls')==trial.sha(dest/'return.cls'):
        raise ValueError('tool path changed')
    path=np.array(form.linear_motion((dest/'controlled.cls').read_text('ascii'),shape))
    path[:,:2]-=[x,y]
    radii=envelope(path,np.array(shape.edge),zone['external'],np.array(angles),heights[order])
    radii=radii[:,np.argsort(order)]
    with (dest/'control_grid.csv').open(encoding='ascii') as file:
        data=list(csv.DictReader(file))
    expected=trial.sha(mode.design(dest) if mode.design(dest).is_file() else job/'review/thread_study/THREAD_DESIGN.prt')
    if len(data)!=len(heights)*len(angles):raise ValueError('incomplete controls')
    counts={key:dict(missing=0,residual=0,match=0,boundary=0)for key in ('bottom','center','top')}
    with (dest/'section_check.csv').open('w',encoding='ascii',newline='') as f:
        w=csv.writer(f)
        w.writerow(['region','angle_rad','z_mm','mid_radius_mm','NX_containment','swept_radius_mm','check'])
        for j,i in np.ndindex(radii.shape):
            row=data[j*len(heights)+i]
            if (row['reference']!=expected or float(row['theta'])!=angles[j] or
                    float(row['z'])!=heights[i] or float(row['radius'])!=mid):
                raise ValueError('witness identity changed')
            region='bottom' if i<64 else 'center' if i<256 else 'top'
            r=radii[j,i]
            state=form.point_state(int(row['code']),r,mid,zone['external'])
            counts[region][state]+=1
            w.writerow([region,angles[j],heights[i],mid,row['code'],r,state])
    missing,residual,boundary=[sum(r[key]for r in counts.values()) for key in ('missing','residual','boundary')]
    note=f'附加截面 {len(data)} 点，疑似缺料 {missing}、残料 {residual}、边界待核 {boundary}。'
    if (dest/'terminal_solid.csv').is_file():
        note+=terminal_access(dest,zone,expected)
    (dest/'section_summary.txt').write_text(note+'\n'+str(counts),'utf8')
    return note+'未核实螺纹公差，禁止按此放行。'
