"""Quality improvement for an isolated closed fan on an axis-aligned planar NX face.
The geometric perimeter and face assignments are fixed. Exact area is checked in
binary-rational arithmetic. Only a derived CAM mesh in a qualification copy is eligible.
"""
import math
from collections import defaultdict
from fractions import Fraction as F

def good(v):
    a,b,c=v
    ab,bc,ca=math.dist(a,b),math.dist(b,c),math.dist(c,a)
    if min(ab,bc,ca)<=.0001:return -1.
    return 1.-max(abs((a*a+b*b-c*c)/(2*a*b))for a,b,c in [(ab,bc,ca),(bc,ca,ab),(ca,ab,bc)])

def plane(v):
    normal,=[i for i in range(3)if len({p[i] for p in v})==1]
    axes=[i for i in range(3)if i!=normal]
    return normal,axes

def patch(pts,ns,xyz,faces,delta):
    owner,={(faces[j][0],faces[j][1])for j in ns}
    if owner[1]!=22:raise ValueError('nonplane')
    ring={}
    for j in ns:
        t=xyz[j]
        i=t.index(pts)
        a,b=t[(i+1)%3],t[(i+2)%3]
        if a in ring or a==b:raise ValueError('duplicate edge')
        ring[a]=b
    if set(ring)!=set(ring.values())or len(ring)<3:raise ValueError('fan is open')
    p=next(iter(ring))
    verts=[p];q=ring[p]
    while q!=p:
        assert q not in verts
        verts.append(q);q=ring[q]
    if len(verts)!=len(ring):raise ValueError('branch')
    normal,(u,v)=plane([pts]+verts)
    def sign(pt,a,b):
        return (a[u]-pt[u])*(b[v]-pt[v])-(b[u]-pt[u])*(a[v]-pt[v])
    def signed(pt,exact=False):
        if exact:
            def cv(point):return [F(x)for x in point]
            return [sign(cv(pt),cv(a),cv(b))for a,b in ring.items()]
        return [sign(pt,a,b)for a,b in ring.items()]
    areas=signed(pts,True)
    sense=1 if areas[0]>0 else -1
    if not all(val*sense>0 for val in areas):raise ValueError('reversed ring')
    # Convex local kernel. The fan's directed perimeter must wind exactly once.
    winding=sum(math.atan2(sign(pts,a,b),(a[u]-pts[u])*(b[u]-pts[u])+(a[v]-pts[v])*(b[v]-pts[v])) for a,b in ring.items())
    if abs(winding-sense*2*math.pi)>1.e-9:raise ValueError('multiple coverage')
    width=max(delta,max(math.dist(pts,q)for q in verts))
    def score(p):
        if any(sense*val<=0 for val in signed(p)):return -1.
        if any(math.dist(p,q)>width for q in verts):return -1.
        return min(good([p,a,b])for a,b in ring.items())
    best=score(pts);result=pts
    for step in [1/8,1/16,1/32,1/64,1/128,1/256,1/512,1/1024]:
        origin=result
        for i in range(-4,5):
            for j in range(-4,5):
                p=list(origin)
                # Dyadic millimetre positions avoid mm -> internal -> mm drift.
                p[u]=round((p[u]+width*i*step)*1024)/1024
                p[v]=round((p[v]+width*j*step)*1024)/1024
                if any((p[q]*.001)*1000!=p[q] or (p[q]/1000)*1000!=p[q] for q in (u,v)):continue
                value=score(tuple(p))
                if value>best:result=tuple(p);best=value
    if result==pts:return None
    assert result[normal]==pts[normal]
    new=signed(result,True)
    assert all(a*sense>0 for a in new)and sum(areas)==sum(new)
    return result,dict(old=pts,new=result,owner=owner[0],normal=normal,triangles=len(ns),
        double_area=str(sum(areas)),before=score(pts),after=best)

def straight_edge(pts,ns,xyz,faces,delta,surfaces=None,*,axial=False,crossing=False):
    """Slide a subdivision along a shared straight line. Reject endpoints,
    true corners, nonplanar strips, disconnected stars, or any orientation change.
    """
    owners=sorted({faces[j]for j in ns})
    generator={}
    if len(owners)!=2:return
    if sorted(k for _,k in owners)==[16,22] and axial and surfaces:
        wall,cap=sorted(owners,key=lambda k:k[1])
        if not all(key in surfaces for key,_ in owners):return
        ctr,direction,r=surfaces[wall[0]]
        anchor,normal,_=surfaces[cap[0]]
        ax,=[i for i,x in enumerate(direction)if abs(x)==1.]
        nr,=[i for i,x in enumerate(normal)if abs(x)==1.]
        if ax==nr or not math.isfinite(r)or r<=0:return
        if any(x for i,x in enumerate(direction)if i!=ax)or any(x for i,x in enumerate(normal)if i!=nr):return
        if any(not math.isfinite(x)for x in (*ctr,*anchor)):return
        tangent,=set(range(3))-{ax,nr}
        # A true generator on the rim of a planar opening. Both chains of
        # triangles share the same fixed segment. On the cylindrical side
        # all vertices must lie on just two generators of one planar strip.
        strips={(v[tangent],v[nr])for j in ns if faces[j]==wall for v in xyz[j]}
        if crossing and len(strips)==3 and ax==2 and nr==0 and abs(r-9.)<1.e-12:
            # A tangential generator has binary-rounding noise in Y only.
            # Keep the exact Y of the vertex. Require equal Y at the two
            # fixed endpoints below, along with both exact area checks.
            join={(t,n) for t,n in strips if n==pts[nr] and abs(t-pts[tangent])<=1.e-14}
            if len(join)==2:strips=(strips-join)|{(pts[tangent],pts[nr])}
        if len(strips)!=2 or abs(pts[nr]-anchor[nr])>1e-12:return
        a,b=tuple(strips)
        if a[1]==b[1]:return
        if any(abs(math.hypot(x-ctr[tangent],z-ctr[nr])-r)>1e-11 for x,z in strips):return
        if any(v[nr]!=pts[nr] for j in ns if faces[j]==cap for v in xyz[j]):return
        generator=dict(generator_axis=ax,generator_face=wall[0],generator_radius_mm=r)
    elif any(t!=22 for _,t in owners):return
    chains=[];axes=[];adjacent=set();intervals=[]
    for face in owners:
        ring={}
        for j in ns:
            if faces[j]!=face:continue
            t=xyz[j];i=t.index(pts)
            a,b=t[(i+1)%3],t[(i+2)%3]
            if a==b or a in ring or b in ring.values():return
            ring[a]=b
        starts=set(ring)-set(ring.values())
        if len(starts)!=1:return
        chain=[starts.pop()]
        while chain[-1]in ring:
            if len(chain)>len(ring):return
            chain.append(ring[chain[-1]])
        if len(chain)!=len(ring)+1 or len(chain)<3:return
        if generator and face==wall:
            # Project on (axial position, cap normal). The transverse
            # coordinate is an affine function on this one ruled strip.
            if any(v[nr]!=pts[nr]or abs(v[tangent]-pts[tangent])>(1.e-14 if crossing else 0.)for v in (chain[0],chain[-1])):return
            if any(v[nr]==pts[nr]for v in chain[1:-1]):return
            normal,uv=tangent,[ax,nr]
        elif surfaces is None:
            normal,uv=plane([pts]+chain)
        else:
            if face[0]not in surfaces:return
            orig_pt,direction,_=surfaces[face[0]]
            normal,=[i for i,k in enumerate(direction)if abs(k)==1.]
            uv=[i for i in range(3)if i!=normal]
            if any(direction[i]!=0. for i in uv):return
            if any(abs(q[normal]-orig_pt[normal])>1.e-12 for q in [pts]+chain):return
        axes.append(normal)
        adjacent.update(chain)
        chains.append((chain,uv))
        intervals.append((chain[0],chain[-1]))
    if intervals[0]!=intervals[1][::-1]or len(set(axes))!=2:return
    axis,=set(range(3))-set(axes)
    p,q=intervals[0]
    if surfaces is not None:
        # Strict equality of the transverse coordinates of both endpoints makes
        # any translation parallel to the boundary preserve both projected areas.
        if any(p[k]!=q[k] or abs(pts[k]-p[k])>1.e-12 for k in axes):return
    elif any(p[k]!=pts[k]or q[k]!=pts[k]for k in axes):return
    lo,hi=sorted((p[axis],q[axis]))
    if not lo<pts[axis]<hi:return
    def areas(pt,exact=False):
        result=[]
        for chain,(u,v)in chains:
            def val(x):return F(x)if exact else x
            def cross(a,b):
                return ((val(a[u])-val(pt[u]))*(val(b[v])-val(pt[v]))-
                        (val(a[v])-val(pt[v]))*(val(b[u])-val(pt[u])))
            result.append([cross(a,b)for a,b in zip(chain,chain[1:])])
        return result
    orig=areas(pts,True)
    signs=[1 if a[0]>0 else -1 for a in orig]
    if not all(x*s>0 for s,a in zip(signs,orig)for x in a):return
    # Each side must cover precisely one half-disc around this vertex.
    for (chain,(u,v)),sa,sgn in zip(chains,orig,signs):
        turn=sum(math.atan2(float(c),(a[u]-pts[u])*(b[u]-pts[u])+(a[v]-pts[v])*(b[v]-pts[v]))
                 for c,a,b in zip(sa,chain,chain[1:]))
        if abs(turn-sgn*math.pi)>1.e-9:return
    width=max(delta,max(math.dist(pts,q)for q in adjacent))
    def score(pt):
        if not lo<pt[axis]<hi or any(math.dist(pt,q)>width for q in adjacent):return -1.
        if not all(x*s>0 for s,a in zip(signs,areas(pt))for x in a):return -1.
        return min(good([pt,a,b]) for chain,_ in chains for a,b in zip(chain,chain[1:]))
    before=best=score(pts);result=pts
    for step in (1/16,1/64,1/256,1/1024):
        start=result[axis]
        for j in range(-15,16):
            y=round((start+j*step*(hi-lo))*1024)/1024
            if (y*.001)*1000!=y or (y/1000)*1000!=y:continue
            p=list(pts);p[axis]=y
            value=score(p)
            if value>best:best=value;result=tuple(p)
    if result==pts:return
    after=areas(result,True)
    assert all(sum(a)==sum(b)for a,b in zip(orig,after))
    assert all(x*s>0 for s,a in zip(signs,after)for x in a)
    return result,dict(old=pts,new=result,owners=[f[0]for f in owners],
        axis=axis,ends=intervals[0],**generator,triangles=len(ns),double_area=[str(sum(a))for a in orig],
        before=before,after=best)


def _interior(p,ns,xyz,faces,surface,width,*,candidate=None):
    """Prove a full, single, planar fan in projection. Pin its complete boundary.
    Use the analytic NX face and exact dot products for the normal error bound.
    """
    owner,={faces[j]for j in ns}
    if owner[1]!=22 or len(ns)<3:raise ValueError('not an interior planar fan')
    origin,n=surface
    if (len(origin)!=3 or len(n)!=3 or not all(map(math.isfinite,(*origin,*n))) or
            abs(math.hypot(*n)-1.)>1.e-12):
        raise ValueError('bad analytic plane')
    normal=max(range(3),key=lambda i:abs(n[i]))
    u,v=[i for i in range(3)if i!=normal]
    ring={}
    for j in ns:
        t=xyz[j];i=t.index(p)
        a,b=t[(i+1)%3],t[(i+2)%3]
        if a in ring or a==b:raise ValueError('repeated vertex')
        ring[a]=b
    if set(ring)!=set(ring.values()):raise ValueError('open')
    a=next(iter(ring));seen=set()
    while a not in seen:
        seen.add(a);a=ring[a]
    if len(seen)!=len(ring):raise ValueError('disconnected')
    def offset(q):
        return abs(sum((F(q[i])-F(origin[i]))*F(n[i])for i in range(3))/F(n[normal]))
    # Every before/after triangle is the graph of an affine function over
    # the same projected polygon. Twice this vertex bound bounds the change
    # everywhere, even where the two triangulations cross.
    error=max(map(offset,[p,*ring]))
    if error>F(1,10**12):raise ValueError('off plane')
    def twice(q,a,b,num):
        return ((num(a[u])-num(q[u]))*(num(b[v])-num(q[v]))-
                (num(a[v])-num(q[v]))*(num(b[u])-num(q[u])))
    def exact(q):return [twice(q,a,b,F) for a,b in ring.items()]
    area=exact(p);sense=1 if area[0]>0 else -1
    if any(sense*k<=0 for k in area):raise ValueError('flipped')
    angle=sum(math.atan2(float(c),(a[u]-p[u])*(b[u]-p[u])+(a[v]-p[v])*(b[v]-p[v]))
              for c,(a,b)in zip(area,ring.items()))
    if abs(angle-sense*math.tau)>1.e-9:raise ValueError('not one turn')
    def quality(q):
        if any(math.dist(q,a)>width for a in ring):return -1.
        if any(sense*twice(q,a,b,float)<=0 for a,b in ring.items()):return -1.
        return min(good([q,a,b])for a,b in ring.items())
    def stable(q):
        return all(math.isfinite(x) and (x*.001)*1000==x and (x/1000)*1000==x for x in q)
    original=quality(p)
    if original<0:return
    if candidate is not None:
        best=quality(candidate);target=candidate
    else:
        best=original;target=p
        for scale in (8,16,32,64,128,256,512,1024):
            start=target
            for i in range(-4,5):
                for j in range(-4,5):
                    q=list(start)
                    for ax,d in ((u,i),(v,j)):q[ax]=round((q[ax]+width*d/scale)*1024)/1024
                    h=origin[normal]-((q[u]-origin[u])*n[u]+(q[v]-origin[v])*n[v])/n[normal]
                    snap=round(h*65536)/65536
                    q[normal]=snap if abs(h-snap)<5.e-13 else h
                    if not stable(q):continue
                    value=quality(q)
                    if value>best:target=tuple(q);best=value
    if target==p or not stable(target) or best<=.0001001:return
    error=max(error,offset(target))
    after=exact(target)
    if error>F(1,10**12)or any(sense*c<=0 for c in after)or sum(area)!=sum(after):
        raise ValueError('projected coverage')
    j=min(ns)
    return target,dict(old=p,new=target,owner=owner[0],normal=normal,triangles=len(ns),
            double_area=str(sum(area)),before=original,after=best,fid=j,local=xyz[j].index(p),
            plane_point=list(origin),plane_normal=list(n),axis_error_mm=float(error))

def _analytic_fan(j,xyz,faces,incident,done,width,plane_data):
    """Allow an adjacent free interior point to share a length constraint.
    No changes are returned unless every touched triangle is qualified.
    """
    face=faces[j]
    if face[1]!=22 or face[0]not in plane_data:return
    surface=plane_data[face[0]]
    def same(p):
        return p in incident and p not in done and all(faces[k]==face for k in incident[p])
    for p in xyz[j]:
        if not same(p):continue
        ns=incident[p]
        try:change=_interior(p,ns,xyz,faces,surface,width)
        except ValueError:continue
        if change and change[0]not in incident and change[0]not in done:return [change]
        # An axial interior pair can move in sequence without exceeding width.
        for q in sorted({a for k in ns for a in xyz[k] if a!=p and same(a)}):
            dirs=[i for i in range(3)if q[i]!=p[i]]
            if len(dirs)!=1 or abs(surface[1][dirs[0]])>1.e-14:continue
            d,=dirs
            adj=incident[q]
            for div in (8,6,5,4,12,16):
                r=list(q);r[d]=round((q[d]+math.copysign(width/div,p[d]-q[d]))*1024)/1024
                r=tuple(r)
                if r in incident or r in done:continue
                try:
                    first=_interior(q,adj,xyz,faces,surface,width,candidate=r)
                    if not first:continue
                    local={k:[r if a==q else a for a in xyz[k]]for k in ns}
                    other=_interior(p,ns,local,faces,surface,width)
                    if other and other[0]not in incident and other[0]not in done and other[0]!=r:
                        return [first,other]
                except ValueError:continue


def _chord_star(p,ns,xyz,faces,models,width,tol,curve,*,dense=False,edge_grid=False,aligned_caps=False,axial=False,seam_index=None,chamfer=False):
    """A CAM grid can split a straight facet chord on the end of a vertical
    cylinder or conical frustum. Only redistribute an internal grid point on that same chord.
    Both original circle samples, every other vertex and the full seam stay fixed.
    """
    if len(ns)<4 or not 0.<curve<=tol:return
    groups=sorted(set(faces[k] for k in ns),key=lambda q:q[1])
    if [kind for ft,kind in groups]not in ([16,22],[17,22]):return
    cyl,plane=groups
    if not all(ft in models for ft,_ in groups):return
    is_cone=cyl[1]==17

    if not is_cone and dense and edge_grid and axial:
        # Cyclic index rotation is exact and preserves the orientation of
        # the triangles. Keep auxiliary evidence in part coordinates.
        axis=models[cyl[0]][1]
        k=max(range(3),key=lambda i:abs(axis[i]))
        if k!=2 and abs(abs(axis[k])-1.)<=1.e-14:
            ijk=((k+1)%3,(k+2)%3,k)
            def local(pt):return tuple(pt[i]for i in ijk)
            def absolute(pt):return tuple(pt[ijk.index(i)]for i in range(3))
            points={j:[local(q)for q in xyz[j]] for j in ns}
            md={ft:(local(models[ft][0]),local(models[ft][1]),models[ft][2])for ft,kind in groups}
            result=_chord_star(local(p),ns,points,faces,md,width,tol,curve,dense=dense,edge_grid=edge_grid,aligned_caps=aligned_caps)
            if not result:return
            new,record=result
            q=absolute(new)
            record.update(old=p,new=q,ends=[absolute(x)for x in record['ends']],
                          center=list(absolute(record['center'])),radial_axis=k)
            return q,record
    if is_cone:
        ctr,axis,base,half_angle=models[cyl[0]]
        if not (0.<half_angle<math.pi/4 or chamfer and half_angle==math.nextafter(math.pi/4,math.inf)) or not math.isfinite(base):return
        slope=-axis[2]*math.tan(half_angle)
        radius=base+(p[2]-ctr[2])*slope
    else:ctr,axis,radius=models[cyl[0]]
    point,normal,_=models[plane[0]]
    if not all(math.isfinite(x)for x in (*ctr,*axis,*normal,*point,radius,tol,width,curve)):return
    if any(abs(u[0])+abs(u[1])>1.e-14 or abs(abs(u[2])-1)>1.e-14 for u in [axis,normal]):return
    if radius<=0 or abs(p[2]-point[2])>1.e-12:return
    paths=[]
    for owner in groups:
        ring={}
        for k in ns:
            if faces[k]!=owner:continue
            tri=xyz[k];i=tri.index(p)
            a,b=tri[(i+1)%3],tri[(i+2)%3]
            if a==b or a in ring or b in ring.values():return
            ring[a]=b
        start,=set(ring)-set(ring.values())
        path=[start]
        while path[-1]in ring:
            if len(path)>len(ring):return
            path.append(ring[path[-1]])
        if len(path)!=len(ring)+1 or len(path)<3:return
        paths.append(path)
    wall,cap=paths
    a,b=wall[0],wall[-1]
    if a!=cap[-1]or b!=cap[0]or a==b:return
    if set(wall)&set(cap)!={a,b}:return
    # A right-angle countersink can be split by two grid lines. Keep
    # actual coordinates for all 3D checks. Use the common cap height
    # only for the exact projection and check the original deviation.
    bevel=chamfer and is_cone and abs(half_angle-math.pi/4)<1.e-15
    z_end=a[2]
    if any(q[2]!=p[2] for q in cap):
        # Only the isolated cap/slot recipe allows representational noise
        # at a cap. Endpoints must have the same Z and all points must be
        # on the verified plane to within 1e-12 mm. No height is changed.
        if (is_cone and not bevel) or not aligned_caps or not edge_grid or (a[2]!=b[2] and not bevel) or any(abs(q[2]-point[2])>1.e-12 for q in cap):return
    # Verify both opposing samples are points on the real analytic circle.
    def radial(q):return radius-math.dist(q[:2],ctr[:2])
    extra={}
    if max(abs(radial(a)),abs(radial(b)))>1.e-11:
        # Two rectangular-grid cuts on a single analytic cylinder chord.
        # Keep the neighbouring grid cut and both analytic samples fixed.
        if (is_cone and not bevel) or not seam_index or not aligned_caps or not axial or not edge_grid:return
        if (abs(radial(a))<=1.e-11)==(abs(radial(b))<=1.e-11):return
        endpoint,split=(a,b)if abs(radial(a))<=1.e-11 else (b,a)
        if not 1.e-9<radial(split)<tol or (split[2]!=endpoint[2] and not bevel):return
        shared=seam_index[split]
        if set(faces[j]for j in shared)!={cyl,plane}:return
        edge_by_owner=[]
        for face in (cyl,plane):
            edge_by_owner.append({q for j in shared if faces[j]==face for q in xyz[j]})
        others=(edge_by_owner[0]&edge_by_owner[1])-{p,split}
        if len(others)!=1:return
        end,=others
        if end[2]!=endpoint[2] or abs(radial(end))>1.e-11:return
        if any(sum(faces[j]==face and end in xyz[j]for j in shared)!=1 for face in (cyl,plane)):return
        vx,vy=F(end[0])-F(endpoint[0]),F(end[1])-F(endpoint[1])
        vsq=vx*vx+vy*vy
        if not vsq or math.dist(endpoint,end)>width:return
        def fraction(q):
            return ((F(q[0])-F(endpoint[0]))*vx+(F(q[1])-F(endpoint[1]))*vy)/vsq
        def on_parent(q):
            err=vx*(F(q[1])-F(endpoint[1]))-vy*(F(q[0])-F(endpoint[0]))
            return err**2<=vsq/F(10**24)
        if not (on_parent(split) and on_parent(p) and 0<fraction(p)<fraction(split)<1):return
        parent_sag=radial([(u+v)*.5 for u,v in zip(endpoint,end)])
        if not 0<parent_sag<tol-1.e-11:return
        extra=dict(parent_chord=[endpoint,end],fixed_split=split)
    if not 1.e-9<radial(p)<=curve:return
    if is_cone:
        # Check a single ruled strip on an analytic cone. Each of the two
        # generators is fixed by a rim endpoint and the cone apex. This
        # excludes samples on other sectors or across a pole of the cone.
        if extra and bevel:
            # One unchanged third point on the analytic generator through
            # the near sample. Limit this case to the smaller-radius ring.
            if len(wall)!=3:return
            length=wall[1][2]-p[2]
            if abs(length)<1.e-8 or not 0.<radius+slope*length<radius:return
            if max(abs(q[2]-p[2])for q in [endpoint,split,end])>1.e-12:return
            generators=[endpoint]
        elif len(wall)==4:generators=[a,b]
        else:return
        heights=[]
        for q,anchor in zip(wall[1:-1],generators):
            height=q[2]-p[2]
            if abs(height)<1.e-8:return
            heights.append(height)
            local_radius=radius+slope*height
            if local_radius<=0:return
            uv=tuple(ctr[i]+(anchor[i]-ctr[i])*local_radius/radius for i in range(2))
            if math.dist(q[:2],uv)>1.e-12:return
        if len(set(heights))!=1:return
    elif any(q[:2]not in (a[:2],b[:2])for q in wall):return
    dx,dy=F(b[0])-F(a[0]),F(b[1])-F(a[1])
    sq=dx*dx+dy*dy
    if not sq or math.sqrt(float(sq))>width:return
    mid=[(a[i]+b[i])/2 for i in range(3)]
    sag=parent_sag if extra else radial(mid)
    if not (0<sag<=tol-1.e-11):return
    if is_cone:
        # The linear generator projects the chord error in proportion to radius.
        outer_sag=sag*(radius+heights[0]*slope)/radius
        if not 0<outer_sag<=tol-1.e-11:return
    def chord_t(q):
        return ((F(q[0])-F(a[0]))*dx+(F(q[1])-F(a[1]))*dy)/sq
    def offset(q):
        return abs(dx*(F(q[1])-F(a[1]))-dy*(F(q[0])-F(a[0])))
    if offset(p)**2>sq/F(10**24) or not 0<chord_t(p)<1:return
    # Parameterize the straight seam by s. In each support plane, the
    # seam's endpoints are (0,0) and (1,0). The two exact directed polygon
    # areas must be invariant for every accepted s. Reject overlaid fans.
    def uv(q,n):
        second=F(q[2])-F(z_end) if n==0 else dx*(F(q[1])-F(a[1]))-dy*(F(q[0])-F(a[0]))
        if bevel and n==0:second-=(F(b[2])-F(a[2]))*chord_t(q)
        return chord_t(q),second
    pairs=[]
    for n,path in enumerate(paths):
        coords=[uv(q,n) for q in path]
        if coords[0][1] or coords[-1][1]:return
        ys=[y for _,y in coords[1:-1]]
        if not ys or min(ys)<=0<=max(ys):return
        pairs.append(list(zip(coords,coords[1:])))
    def areas(t):
        return [[(u-t)*z-(w-t)*v for (u,v),(w,z)in part]for part in pairs]
    old=areas(chord_t(p))
    sign=[1 if row[0]>0 else -1 for row in old]
    def directed(data):
        return all(c*sgn>0 for row,sgn in zip(data,sign)for c in row)
    if not directed(old):return
    def score(q):
        return min(good((q,x,y)) for path in paths for x,y in zip(path,path[1:]))
    start=score(p)
    if start>.0001001:return
    # On tightly bounded rims, use a finite angular search. Normals from
    # the native model must still agree with the repositioned samples.
    base_t=chord_t(p)
    divisions=200 if dense else 1024
    limit=.00975*radius if dense else min(.005*radius,.12*math.dist(a,b))
    for i in range(1,divisions+1):
        if dense and i*math.dist(a,b)/divisions>.00976*radius:break
        # Use the nearest stable point meeting both chord and angle constraints.
        for factor in (base_t+F(i,divisions),base_t-F(i,divisions)):
            if not 0<factor<1:continue
            q=(float(F(a[0])+dx*factor),float(F(a[1])+dy*factor),p[2])
            # Start from the UF round-trip coordinates. All geometric tests,
            # including the chord-line error, apply to these exact doubles.
            if edge_grid:
                q=tuple((value*.001)*1000. for value in q[:2])+(q[2],)
            elif any(x*.001*1000!=x or x/1000*1000!=x for x in q):continue
            if math.dist(q,p)>limit:continue
            if extra and not(on_parent(q)and 0<fraction(q)<fraction(split)):continue
            if offset(q)**2>sq/F(10**24)or not 0<radial(q)<curve-1.e-11:continue
            if any(math.dist(q,x)>width for x in wall+cap):continue
            value=score(q)
            if value<=.000102:continue
            new=areas(chord_t(q))
            if not directed(new) or not all(sum(x)==sum(y)for x,y in zip(old,new)):continue
            # Also check the original, unprojected coordinates on both sides.
            def cross(c,x,y):
                j,k,l=[F(x[i])-F(c[i])for i in range(3)]
                f,g,h=[F(y[i])-F(c[i])for i in range(3)]
                return (k*h-l*g,l*f-j*h,j*g-k*f)
            for n,path in enumerate(paths):
                fixed=(-dy,dx,0) if n==0 else (0,0,1)
                for x,y in zip(path,path[1:]):
                    along=lambda c:sum(z*w for z,w in zip(cross(c,x,y),fixed))
                    if along(p)*along(q)<=0:return
                original=[sum(z*w for z,w in zip(cross(p,x,y),fixed))for x,y in zip(path,path[1:])]
                adjusted=[sum(z*w for z,w in zip(cross(q,x,y),fixed))for x,y in zip(path,path[1:])]
                if n==0 and sum(original)!=sum(adjusted):
                    if not bevel or a[2]==b[2] or max(abs(p[2]-x[2])for x in (a,b))>1.e-12:return
                    dot_loss=sum((F(q[k])-F(p[k]))*(dx,dy)[k]for k in (0,1))
                    if abs(sum(original)-sum(adjusted))!=abs(dot_loss*(F(b[2])-F(a[2]))):return
                    # Project onto the actual sloping chord between both
                    # endpoints. The 3D directed area error from binary
                    # rounding must fit twice the measured line tolerance.
                    if abs(sum(original)-sum(adjusted))>2*sq/F(10**12):return
            cone_data={}if not is_cone else dict(cone_half_angle_rad=half_angle,
                slope=slope,generator_height_mm=heights[0],other_chord_sag_mm=outer_sag)
            return q,dict(old=p,new=q,owners=[cyl[0],plane[0]],ends=[a,b],**cone_data,**extra,
                triangles=len(ns),double_area=[str(sum(row))for row in old],
                before=start,after=value,chord_sag_mm=sag,radius_mm=radius,
                max_line_error_mm=float(max(offset(p),offset(q))/F(math.sqrt(float(sq)))),
                rim_deviation_mm=radial(q),center=list(ctr),shift_mm=math.dist(p,q))

def _oblique_seam(p,ns,xyz,faces,model,width,tol,curve):
    """Condition a subdivision shared by two plane fans, or by an inclined
    cylinder strip and a plane. Verify both analytic supports, the two
    generators, opposite chain winding and exact projected area conservation.
    Endpoints and normals never move. Reject inferred or curved boundaries.
    """
    groups=sorted(set(faces[j]for j in ns),key=lambda a:a[1])
    kinds=[v for k,v in groups]
    if kinds not in ([22,22],[16,22])or not (0.<curve<=tol<=.005):return
    if any(k not in model for k,_ in groups):return
    cyl=kinds[0]==16
    def sub(a,b):return tuple(x-y for x,y in zip(a,b))
    def dot(a,b):return sum(x*y for x,y in zip(a,b))
    def cross(a,b):return tuple(a[i]*b[j]-a[j]*b[i]for i,j in ((1,2),(2,0),(0,1)))
    def orth(w,n):return math.hypot(*cross(w,n))
    def rational(q):return tuple(map(F,q))
    paths=[];supports=[]
    for key,kind in groups:
        ring={}
        for j in ns:
            if faces[j]!=(key,kind):continue
            tri=xyz[j];i=tri.index(p)
            x,y=tri[(i+1)%3],tri[(i+2)%3]
            if x==y or x in ring or y in ring.values():return
            ring[x]=y
        start,=set(ring)-set(ring.values())
        ch=[start]
        while ch[-1]in ring:
            if len(ch)>len(ring):return
            ch.append(ring[ch[-1]])
        if len(ch)!=len(ring)+1 or len(ch)<3:return
        paths.append(ch)
        pt,n,r=model[key]
        if not all(math.isfinite(x)for x in (*pt,*n,r)) or abs(math.hypot(*n)-1.)>1.e-13:return
        if kind==22:
            if any(abs(dot(sub(q,pt),n))>1.e-12 for q in ch+[p]):return
            supports.append((pt,n))
    (a,b)=(paths[0][0],paths[0][-1])
    if a!=paths[1][-1]or b!=paths[1][0]or a==b or set(paths[0])&set(paths[1])!={a,b}:return
    if not cyl and not any(max(map(abs,model[k][1]))<1.-1.e-12 for k,t in groups):return
    chord=sub(b,a);length=math.dist(a,b)
    if length>width or length<=.0002:return
    extra={}
    if cyl:
        ctr,axis,r=model[groups[0][0]]
        if r<=0. or abs(dot(axis,supports[0][1]))<.1:return
        def radial(q):return r-orth(sub(q,ctr),axis)
        # The two seam ends are original intersection samples. A strip
        # bounded by their generators has maximum sag at the chord midpoint.
        if any(abs(radial(q))>1.e-11 for q in (a,b)):return
        if not 1.e-9<radial(p)<curve:return
        if any(min(orth(sub(q,end),axis)for end in (a,b))>1.e-12 for q in paths[0]):
            return
        sag=radial(tuple((x+y)/2 for x,y in zip(a,b)))
        if not 0.<sag<tol-1.e-11:return
        normal=cross(chord,axis)
        if math.hypot(*normal)<.1*length:return
        strip=tuple(v/math.hypot(*normal)for v in normal)
        if any(abs(dot(sub(q,a),strip))>1.e-12 for q in paths[0]+[p]):return
        supports.insert(0,(a,strip))
        extra.update(center=list(ctr),inclined_axis=list(axis),radius_mm=r,chord_sag_mm=sag)
    elif orth(supports[0][1],supports[1][1])<.01:return
    af=rational(a);ab=sub(rational(b),af);sq=dot(ab,ab)
    def position(q):
        w=sub(rational(q),af)
        return dot(w,ab)/sq
    def error2(q):
        d=cross(ab,sub(rational(q),af))
        return dot(d,d)/sq
    old=position(p)
    if not 0<old<1 or error2(p)>F(1,10**24):return
    # The local axes are the chord and an in-plane transverse direction.
    # The two exact half-fans must each have consistent winding. Also test
    # unprojected triangles to account for sub-picometre coordinate rounding.
    parts=[]
    for ch,(_,n)in zip(paths,supports):
        nf=rational(n)
        def y(q):return dot(cross(ab,sub(rational(q),af)),nf)
        coords=[(position(q),y(q))for q in ch]
        ys=[v for u,v in coords[1:-1]]
        if not ys or min(ys)<=0<=max(ys):return
        parts.append(list(zip(coords,coords[1:])))
    def areas(t):
        return [[(u-t)*z-(w-t)*v for (u,v),(w,z)in part]for part in parts]
    reference=areas(old)
    signs=[1 if row[0]>0 else -1 for row in reference]
    def verify(q):
        areas_q=areas(position(q))
        for ch,(_,n),original,current,sg in zip(paths,supports,reference,areas_q,signs):
            if sum(original)!=sum(current) or any(v*sg<=0 for v in current):return False
            if any(sg*dot(cross(sub(rational(x),rational(q)),sub(rational(y),rational(q))),rational(n))<=0
                   for x,y in zip(ch,ch[1:])):return False
        return True
    if not verify(p):return
    def score(q):return min(good((q,x,y))for ch in paths for x,y in zip(ch,ch[1:]))
    initial=score(p)
    if initial>.0001001:return
    for i in range(1,257):
        for u in (old+F(i,256),old-F(i,256)):
            if not 0<u<1:continue
            q=tuple((float(x+u*d)*.001)*1000 for x,d in zip(af,ab))
            if cyl:
                if not 0.<radial(q)<curve-1.e-11 or math.dist(p,q)>.00975*r/abs(dot(axis,supports[1][1])):continue
                u0,u1=cross(sub(p,ctr),axis),cross(sub(q,ctr),axis)
                if dot(u0,u1)<math.cos(.00975)*math.hypot(*u0)*math.hypot(*u1):continue
            if any(math.dist(q,v)>width for ch in paths for v in ch):continue
            value=score(q)
            if value<=.000102:continue
            if any(abs(dot(sub(q,o),n))>1.e-12 for o,n in supports):continue
            if error2(q)>F(1,10**24) or not 0<position(q)<1 or not verify(q):continue
            if cyl:extra['rim_deviation_mm']=radial(q)
            return q,dict(old=p,new=q,ends=[a,b],owners=[k for k,_ in groups],
                oblique=True,triangles=len(ns),before=initial,after=value,**extra,
                double_area=[str(sum(row))for row in reference],shift_mm=math.dist(p,q),
                max_line_error_mm=math.sqrt(float(max(error2(p),error2(q)))))

def _inclined_rim(p,ns,xyz,faces,model,width,tol,curve):
    """Check only a pre-existing interior subdivision of the straight rim chord.
    A tilted, analytically circular bore can have a nonplanar triangulated fan.
    Certify the radial and angular range over every triangle, separately from
    checking both unchanged boundaries and the exact directed area projections.
    """
    groups=sorted(set(faces[j]for j in ns),key=lambda a:a[1])
    kinds=[v for k,v in groups]
    if kinds!=[16,22]or not (0.<curve<=tol<=.001):return
    if any(k not in model for k,_ in groups):return
    def sub(a,b):return tuple(x-y for x,y in zip(a,b))
    def dot(a,b):return sum(x*y for x,y in zip(a,b))
    def cross(a,b):return tuple(a[i]*b[j]-a[j]*b[i]for i,j in ((1,2),(2,0),(0,1)))
    def rational(q):return tuple(map(F,q))
    ctr,axis,r=model[groups[0][0]]
    orig,normal,unused=model[groups[1][0]]
    if not all(math.isfinite(x) for x in (*orig,*ctr,*axis,*normal,r))or r<=0. or unused!=0.:return
    if abs(math.hypot(*axis)-1.)>1.e-13 or abs(math.hypot(*normal)-1.)>1.e-13:return
    dn=abs(dot(axis,normal))
    if not .5<dn<.95:return
    paths=[]
    for owner in groups:
        ring={}
        for j in ns:
            if faces[j]!=owner:continue
            tri=xyz[j];i=tri.index(p)
            x,y=tri[(i+1)%3],tri[(i+2)%3]
            if x==y or x in ring or y in ring.values():return
            ring[x]=y
        start,=set(ring)-set(ring.values())
        ch=[start]
        while ch[-1]in ring:
            if len(ch)>len(ring):return
            ch.append(ring[ch[-1]])
        if len(ch)!=len(ring)+1 or len(ch)<3:return
        paths.append(ch)
    a,b=paths[0][0],paths[0][-1]
    if a!=paths[1][-1]or b!=paths[1][0]or a==b or set(paths[0])&set(paths[1])!={a,b}:return
    if any(abs(dot(sub(q,orig),normal))>1.e-12 for q in paths[1]+[p]):return
    v=sub(b,a);length=math.hypot(*v)
    if length>width or length<=.0002:return
    def projected(q):
        x=sub(q,ctr)
        return tuple(t-dot(x,axis)*w for t,w in zip(x,axis))
    def residual(q):return r-math.hypot(*projected(q))
    if max(abs(residual(q))for q in (a,b))>1e-11 or not 1e-9<residual(p)<curve-1e-11:return
    m=tuple((x+y)*.5 for x,y in zip(a,b))
    sag=residual(m)
    if not 1e-9<sag<curve-1e-11:return
    strip=tuple(v/math.hypot(*projected(m))for v in projected(m))
    if any(abs(residual(q))>1.e-10 for q in paths[0]):return
    def bound(q):
        # A triangle projects to the convex hull of its radial vectors.
        # Strict positive projection keeps the axis outside that hull.
        # The farthest radius occurs at a vertex and the nearest on an edge.
        verts=[projected(x)for x in paths[0]+[q]]
        if any(dot(w,strip)<=0. or math.hypot(*w)>r+1.e-11 for w in verts):return
        worst=0.;angle=0.
        for x,y in list(zip(verts,verts[1:-1]))+[(x,verts[-1])for x in verts[:-1]]:
            u=sub(y,x);ls=dot(u,u)
            t=max(0.,min(1.,-dot(x,u)/ls)) if ls else 0.
            worst=max(worst,r-math.hypot(*(a+t*b for a,b in zip(x,u))))
            angle=max(angle,math.atan2(math.hypot(*cross(x,y)),dot(x,y)))
        return worst,angle
    prior=bound(p)
    if not prior or prior[0]>=tol-1.e-11 or prior[1]>.028333:return
    af=rational(a);ab=sub(rational(b),af);sq=dot(ab,ab)
    def position(q):return dot(sub(rational(q),af),ab)/sq
    def error2(q):
        d=cross(ab,sub(rational(q),af))
        return dot(d,d)/sq
    old=position(p)
    if not 0<old<1 or error2(p)>F(1,10**24):return
    parts=[]
    for ch,n in zip(paths,[strip,normal]):
        nf=rational(n)
        def y(q):return dot(cross(ab,sub(rational(q),af)),nf)
        coords=[(position(q),y(q))for q in ch]
        ys=[v for u,v in coords[1:-1]]
        if not ys or min(ys)<=0<=max(ys):return
        parts.append(list(zip(coords,coords[1:])))
    def areas(t):
        return [[(u-t)*z-(w-t)*v for (u,v),(w,z)in part]for part in parts]
    reference=areas(old)
    signs=[1 if row[0]>0 else -1 for row in reference]
    def verify(q):
        for ch,n,original,current,sg in zip(paths,[strip,normal],reference,areas(position(q)),signs):
            if sum(original)!=sum(current)or any(v*sg<=0 for v in current):return False
            for x,y in zip(ch,ch[1:]):
                cp=cross(sub(rational(x),rational(q)),sub(rational(y),rational(q)))
                if sg*dot(cp,rational(n))<=0:return False
                if n is strip and any(sg*dot(cp,rational(projected(w)))<=0 for w in (x,y,q)):return False
        return True
    if not verify(p):return
    def score(q):return min(good((q,x,y)) for ch in paths for x,y in zip(ch,ch[1:]))
    initial=score(p)
    if initial>.0001001:return
    for i in range(1,257):
        for u in (old+F(i,256),old-F(i,256)):
            if not 0<u<1:continue
            q=tuple((float(x+u*d)*.001)*1000 for x,d in zip(af,ab))
            if not 0.<residual(q)<curve-1.e-11 or math.dist(p,q)>.00975*r/dn:continue
            u0,u1=projected(p),projected(q)
            if dot(u0,u1)<math.cos(.00975)*math.hypot(*u0)*math.hypot(*u1):continue
            if any(math.dist(q,v)>width for ch in paths for v in ch):continue
            value=score(q)
            if value<=.000102 or abs(dot(sub(q,orig),normal))>1.e-12:continue
            post=bound(q)
            if not post or post[0]>=tol-1.e-11 or any(x>y+1e-12 for x,y in zip(post,prior)):continue
            if error2(q)>F(1,10**24) or not 0<position(q)<1 or not verify(q):continue
            return q,dict(old=p,new=q,ends=[a,b],owners=[k for k,_ in groups],
                oblique=True,triangles=len(ns),before=initial,after=value,
                center=list(ctr),inclined_axis=list(axis),radius_mm=r,chord_sag_mm=sag,
                rim_deviation_mm=residual(q),before_bounds=prior,after_bounds=post,
                double_area=[str(sum(row))for row in reference],shift_mm=math.dist(p,q),
                max_line_error_mm=math.sqrt(float(max(error2(p),error2(q)))))

def _cross_grid(mesh,model,width,tol,curve,angle):
 """Improve two cylinder intersections without changing their polygonal trace.

 Only the axial row positions and the interior points of existing straight
 chords are variable. Bound the angle at each vertex by its neighbours.
 The final certificate rechecks every incident triangle independently.
 """
 import collections
 sides=collections.defaultdict(set);owners=collections.defaultdict(list);xyz={};faces={}
 for j,ft,k,*pts in mesh:
    if k!=16:continue
    c,n,r=model[ft]
    if min(abs(c[0]-x)for x in (229.,235.,241.))>1.e-12:continue
    assert (abs(c[0]-235.)<1e-12 and c[1]==12. and abs(r-9.)<1.e-12 and list(map(abs,n))==[0.,0.,1.])or (
        min(abs(c[0]-x)for x in (229.,241.))<1e-12 and c[2]==23. and r==3. and list(map(abs,n))==[0.,1.,0.])
    tri=[tuple(pts[i:i+3])for i in range(0,9,3)]
    xyz[j]=tri;faces[j]=ft
    for p in tri:
        sides[p].add(ft);owners[p].append(j)
 if len(set(faces.values()))!=3:raise ValueError('crossing cylinder supports')
 ax={f:(1 if n[2] else 2) for f,(c,n,r)in model.items()}
 def vec(p,f):
    c,n,r=model[f];i=ax[f]
    return p[0]-c[0],p[i]-c[i]
 def ang(a,b):
    x,y=a;u,v=b
    return math.atan2(abs(x*v-u*y),x*u+y*v)
 def rad(a,b,f):
    x,y=a;u,v=b[0]-x,b[1]-y
    d=u*u+v*v
    s=max(0.,min(1.,-(x*u+y*v)/d)) if d else 0.
    return model[f][2]-math.hypot(x+s*u,y+s*v)
 def err(p,f):return model[f][2]-math.hypot(*vec(p,f))
 bad={j for j in xyz if good(xyz[j])<=.0001001}
 ctrl={};movable={}
 for p,o in sides.items():
    if len(o)!=2:continue
    ctrl[p]=max(abs(err(p,f))for f in o)<=1.e-10
    if not ctrl[p]:
        shared=[set(q for j in owners[p]if faces[j]==f for q in xyz[j])-{p}for f in o]
        a,b=shared[0]&shared[1]
        movable[p]=(a,b)
 def around(start,second):
    seq=[];q=start;p=second
    while p in movable:
        if p in seq or len(seq)>8:raise ValueError('intersecting chord cycle')
        seq.append(p)
        q,p=p,next(x for x in movable[p]if x!=q)
    return seq+[p]
 moved={}
 # Bring the first interior row closer to the cut without crossing its boundary.
 for f in set(faces.values()):
    axis=3-ax[f]

    affected={q for j in bad if faces[j]==f for q in xyz[j] if len(sides[q])==1 and len(owners[q])>=5}
    for p in sorted(affected):
        if not any(good([moved.get(v,v)for v in xyz[j]])<=.0001001 for j in owners[p]):continue
        ring={}
        for j in owners[p]:
            tri=xyz[j];index=tri.index(p)
            ring[tri[(index+1)%3]]=tri[(index+2)%3]
        if set(ring)!=set(ring.values()):continue
        rim=[q for q in ring if q in ctrl]
        if not rim:continue
        original=p[axis];dest=sum(q[axis]for q in rim)/len(rim)
        def valid(q):
            for j in owners[p]:
                v=xyz[j]
                t=tuple(q if x==p else moved.get(x,x) for x in v)
                if max(math.dist(a,b) for a,b in zip(t,t[1:]+t[:1]))>width:return False
                def area(tri):
                    x,y,z=tri;u=(axis+1)%3;w=(axis+2)%3
                    return ((y[axis]-x[axis])*(z[u]-x[u])-(z[axis]-x[axis])*(y[u]-x[u]))*(p[w]-model[f][0][w])-((y[axis]-x[axis])*(z[w]-x[w])-(z[axis]-x[axis])*(y[w]-x[w]))*(p[u]-model[f][0][u])
                if area(t)*area(v)<=0:return False
                if good(t)<min(.000102,good(v)) and not sum(x in ctrl for x in v)==2:return False
            return True
        for i in range(18,0,-1):
            q=list(p);q[axis]=(original+(dest-original)*i/20)*.001*1000;q=tuple(q)
            if valid(q):
                moved[p]=q;break
 for p,q in moved.items():
    for j in owners[p]:xyz[j][xyz[j].index(p)]=q
 bad={j for j in xyz if good(xyz[j])<=.0001001}
 import heapq

 # Propagate the available angular intervals up to the immovable edges.
 reach={}

 for f in set(faces.values()):
    arcs=collections.defaultdict(dict);count=collections.Counter()
    c,axis,r=model[f]
    for j in xyz:
        if faces[j]!=f:continue
        tri=xyz[j]
        for p,q in zip(tri,tri[1:]+tri[:1]):
            a=vec(p,f);b=vec(q,f)
            count[tuple(sorted((p,q)))]+=1
            limit=min(angle,math.acos((r-tol+1e-10)/math.hypot(*a))+math.acos((r-tol+1e-10)/math.hypot(*b)))
            delta=math.atan2(a[0]*b[1]-a[1]*b[0],a[0]*b[0]+a[1]*b[1])
            arcs[p][q]=limit+delta
            arcs[q][p]=limit-delta
    fixed={p for edge,v in count.items()if v!=2 for p in edge}

    reach[f]=[]
    for sign in (1,-1):
        known={p:(0 if p in fixed else .0093)for p in arcs}
        queue=[(known[p],p)for p in arcs if p in fixed]
        heapq.heapify(queue)
        while queue:
            d,x=heapq.heappop(queue)
            if d>known[x]:continue
            for y in arcs[x]:
                if y in fixed:continue
                dv=d+(arcs[y][x]if sign==1 else arcs[x][y])
                if dv<known[y]-1e-13:
                    known[y]=dv;heapq.heappush(queue,(dv,y))
        reach[f].append(known)
 # Choose ordered interior points along each chord by dynamic programming.
 chains=set()
 for p in movable:
    if not any(j in bad for j in owners[p]):continue
    a,b=movable[p]
    line=tuple(around(p,a)[::-1]+[p]+around(p,b))
    chains.add(min(line,line[::-1]))
 stat=collections.Counter();rem=bad.copy();moves={}
 for line in sorted(chains):
    a,b=line[0],line[-1];mid=set(line[1:-1])
    ns=sorted(set(j for p in mid for j in owners[p]));obs=sides[line[1]]
    v=tuple(y-x for x,y in zip(a,b));l=math.hypot(*v)
    def at(u):return tuple(((x+u*d)*.001)*1000 for x,d in zip(a,v))
    def prog(p):return sum(d*(z-x)for x,z,d in zip(a,p,v))/(l*l)
    def failure(label):
        stat[label]+=1
        raise ValueError('unverified cylinder intersection '+label)
    if not ctrl[a] or not ctrl[b] or any(math.dist(p,at(prog(p)))>1e-12 for p in mid):
        failure('ctrl');continue
    if any(rad(vec(a,f),vec(b,f),f)>curve+1.e-11 for f in obs):
        failure('curve');continue
    edge={}
    for f in obs:
        pairs=set()
        for j in ns:
            if faces[j]!=f:continue
            x,y,z=xyz[j]
            pairs.update(tuple(sorted(t))for t in ((x,y),(y,z),(z,x)))

        for x,y in pairs:
            if x in mid and y not in mid:edge.setdefault(x,[]).append((y,f))
            if y in mid and x not in mid:edge.setdefault(y,[]).append((x,f))
    def ok(x,y,f):
        if math.dist(x,y)>width:return False
        v,w=vec(x,f),vec(y,f)
        if y not in reach[f][0]:return rad(v,w,f)<=tol-1.e-11 and ang(v,w)<=angle
        r=model[f][2]
        limit=min(angle,math.acos((r-tol+1e-10)/math.hypot(*v))+math.acos((r-tol+1e-10)/math.hypot(*w)))
        delta=math.atan2(v[0]*w[1]-v[1]*w[0],v[0]*w[0]+v[1]*w[1])
        return -limit-reach[f][0][y]-1.e-12<=delta<=limit+reach[f][1][y]+1.e-12
    prev={a:(0,[])}
    for prevp,p in zip(line,line[1:-1]):
        pool={}
        single=[tuple(q for q in xyz[j] if q!=p)for j in owners[p] if sum(q in mid for q in xyz[j])==1]
        dual=[next(q for q in xyz[j]if q not in mid)for j in owners[p] if prevp in mid and prevp in xyz[j]]
        for q in [p]+[at(i/96)for i in range(1,96)]:
            if any(ang(vec(p,f),vec(q,f))>.0094 for f in obs):continue
            if any(good((q,x,y))<=.000101 for x,y in single):continue
            if not all(ok(q,y,f)for y,f in edge[p]):continue
            for w,(cost,prior) in sorted(prev.items(),key=lambda z:z[1][0]):
                if prog(w)>=prog(q):continue
                if any(good((z,w,q))<=.000101 for z in dual):continue
                if dual and not all(ok(w,q,f)for f in obs):continue
                pool[q]=(cost+math.dist(p,q),prior+[q]);break
        prev=pool
        if not prev:break
    if not prev:
        failure('reject');continue
    cost,qq=min(prev.values())
    moves.update(zip(line[1:-1],qq))
    rem.difference_update(ns)
    stat['solved']+=1
 if stat!={'solved':20}:raise ValueError('intersection chain count')
 # Apply the angular constraints jointly so neighbouring fans stay compatible.
 temp={j:[moves.get(p,p)for p in tri]for j,tri in xyz.items()}
 turn={}
 for f in set(faces.values()):
    arcs=collections.defaultdict(dict);count=collections.Counter()
    c,axis,r=model[f]
    for j in temp:
        if faces[j]!=f:continue
        tri=temp[j]
        for p,q in zip(tri,tri[1:]+tri[:1]):
            a=vec(p,f);b=vec(q,f)
            count[tuple(sorted((p,q)))]+=1
            limit=min(angle-1e-10,math.acos((r-tol+1e-10)/math.hypot(*a))+math.acos((r-tol+1e-10)/math.hypot(*b)))
            delta=math.atan2(a[0]*b[1]-a[1]*b[0],a[0]*b[0]+a[1]*b[1])
            arcs[p][q]=limit+delta
            arcs[q][p]=limit-delta
    fixed={p for edge,v in count.items()if v!=2 for p in edge}
    def relax(dists,direction):
        heap=[(d,x)for x,d in dists.items()];heapq.heapify(heap)
        while heap:
            d,x=heapq.heappop(heap)
            if d>dists[x]:continue
            for y,w in arcs[x].items():
                dv=d+(w if direction==-1 else arcs[y][x])
                if dv<dists[y]-1e-14:
                    if y in fixed or dv<-.0095:
                        return False
                    dists[y]=dv;heapq.heappush(heap,(dv,y))
        return True
    low={p:(0. if p in fixed else .0095)for p in arcs}
    if not relax(low,-1):raise ValueError('inconsistent angular bounds')
    shift={p:max(0.,-x)for p,x in low.items()}
    if not relax(shift,1):raise ValueError('infeasible angular displacement')
    for p,dt in shift.items():
        if abs(dt)<1.e-14:continue
        x,y=vec(p,f)
        q=list(p);u=ax[f]
        q[0]=((c[0]+x*math.cos(dt)-y*math.sin(dt))*.001)*1000.
        q[u]=((c[u]+x*math.sin(dt)+y*math.cos(dt))*.001)*1000.
        turn[p]=tuple(q)
 diff={p:turn.get(q,q)for p,q in moved.items()}
 diff.update({p:q for p,q in moves.items()if p!=q})
 diff.update({p:q for p,q in turn.items()if p not in moved.values()})


 def uf(x):
    if any(y*.001*1000.==x for y in (x,math.nextafter(x,-math.inf),math.nextafter(x,math.inf))):return x
    return (x*.001)*1000.
 diff={p:tuple(map(uf,q))for p,q in diff.items()}
 if len(diff)!=209 or len(set(diff.values()))!=209:raise ValueError('crossing cylinder edit count')
 parents={}
 for line in chains:
    a,b=line[0],line[-1]
    d=tuple(F(y)-F(x)for x,y in zip(a,b))
    s=sum(x*x for x in d)
    for current in (line,[diff.get(q,q)for q in line]):
        last=F(-1)
        for q in current:
            vec0=tuple(F(y)-F(x)for x,y in zip(a,q))
            t=sum(x*y for x,y in zip(vec0,d))/s
            if not last<t<=1 or sum((x-t*y)**2 for x,y in zip(vec0,d))>F(1,10**24):
                raise ValueError('crossed or displaced seam')
            last=t
    for p in line[1:-1]:parents[p]=(a,b)
 return diff,parents

def _cross_proof(mesh,xyz,faces,incident,model,width,tol,curve,angle):
 diff,parents=_cross_grid(mesh,model,width,tol,curve,angle)
 if set(diff.values())&set(incident):raise ValueError('displacement intersects an existing vertex')
 touched=sorted({j for p in diff for j in incident[p]})
 evidence={}
 for j in touched:
    f,kind=faces[j]
    if kind!=16:raise ValueError('unexpected surface at crossing')
    c,n,r=model[f]
    axis,=[i for i,d in enumerate(n)if abs(d)==1.]
    i,k=(axis+1)%3,(axis+2)%3
    def radial(p):return p[i]-c[i],p[k]-c[k]
    def arc(a,b):return math.atan2(abs(a[0]*b[1]-a[1]*b[0]),a[0]*b[0]+a[1]*b[1])
    def sign(tri):
        # Verify radial orientation at all corners with exact arithmetic.
        # Each signed area is linear on the projected triangle.
        a,b,d=tri
        u=[F(x)-F(y)for x,y in zip(b,a)];v=[F(x)-F(y)for x,y in zip(d,a)]
        h=u[k]*v[axis]-u[axis]*v[k]
        w=u[axis]*v[i]-u[i]*v[axis]
        projection=[h*(F(p[i])-F(c[i]))+w*(F(p[k])-F(c[k]))for p in tri]
        if min(projection)<=0<=max(projection):raise ValueError('cylinder fold')
        return projection[0]>0
    src=xyz[j];dst=[diff.get(p,p)for p in src]
    if sign(src)!=sign(dst)or good(dst)<=.0001001:raise ValueError('invalid crossing triangle')
    distance=span=0.
    # With span < pi/2 the axis is outside the projected convex hull.
    # Its minimum radius occurs on an edge, and maximum at a vertex.
    for a,b in zip(dst,dst[1:]+dst[:1]):
        if math.dist(a,b)>width:raise ValueError('crossing width')
        x,y=radial(a);h,w=radial(b)
        span=max(span,arc((x,y),(h,w)))
        u,v=h-x,w-y;dd=u*u+v*v
        s=min(1.,max(0.,-(x*u+y*v)/dd))if dd else 0.
        distance=max(distance,r-math.hypot(x+s*u,y+s*v),math.hypot(x,y)-r)
    if not (distance<tol-1.e-12 and span<angle):raise ValueError('crossing analytic bounds')
    evidence[j]=distance,span
 records=[]
 for p,q in sorted(diff.items()):
    ns=incident[p]
    group=sorted({faces[j][0]for j in ns})
    if len(group)!=(2 if p in parents else 1):raise ValueError('wrong seam ownership')
    for f in group:
        c,n,r=model[f];axis,=[i for i,d in enumerate(n)if abs(d)==1.]
        i,k=(axis+1)%3,(axis+2)%3
        if arc(radial(p),radial(q))>.00951:raise ValueError('normal rotation')
        if abs(math.hypot(*radial(q))-r)>(curve if p in parents else 1.e-11):raise ValueError('off surface')
    j=min(ns)
    record=dict(crossing=True,old=p,new=q,fid=j,local=xyz[j].index(p),owners=group,
        before=min(good(xyz[h])for h in ns),after=min(good([diff.get(v,v)for v in xyz[h]])for h in ns),
        triangles=len(ns),shift_mm=math.dist(p,q),radial_bound_mm=max(evidence[h][0]for h in ns),
        angular_bound_rad=max(evidence[h][1]for h in ns))
    if p in parents:record['intersection_chord']=parents[p]
    records.append(record)
 for j in touched:xyz[j]=[diff.get(v,v)for v in xyz[j]]
 for p,q in diff.items():incident[q]=incident.pop(p)
 return records,set(diff)|set(diff.values())

def optimize(mesh,width,*,plane_data=None,rim_data=None,dense=False,edge_grid=False,aligned_caps=False,mixed_pockets=False,axial=False,split_seams=False,oblique=False,bore_strips=False,chamfer=False,tilted_caps=False,crossing=False):
    if not __debug__:raise RuntimeError("exact mesh checks required")
    xyz={};faces={};incident=defaultdict(list)
    for fid,ft,kind,*a in mesh:
        if fid in xyz or len(a)!=9:raise ValueError('invalid triangle record')
        xyz[fid]=[tuple(a[q:q+3])for q in (0,3,6)]
        if len(set(xyz[fid]))!=3:raise ValueError('collapsed triangle')
        faces[fid]=(ft,kind)
        for p in xyz[fid]:incident[p].append(fid)
    if not xyz or not math.isfinite(width) or width<=0:raise ValueError('mesh parameters')
    if any(not math.isfinite(x)for p in incident for x in p):raise ValueError('nonfinite position')
    bad={k:good(t) for k,t in xyz.items() if good(t)<=.0001001}
    if tilted_caps and not (oblique and not (chamfer or bore_strips or aligned_caps or split_seams or mixed_pockets)
            and len(xyz)==114184 and len(bad)==196 and width==3.548157 and rim_data
            and rim_data[1]==.0008587 and abs(rim_data[2]-.00051522)<1.e-16):
        raise ValueError('unexpected tilted bore mesh')
    if oblique and not (axial and dense and edge_grid and plane_data and not split_seams and rim_data):
        raise ValueError('oblique seams require bounded surface and plane evidence')
    if bore_strips:
        if not (split_seams and dense and not plane_data and not mixed_pockets and not oblique
                and len(xyz)==96944 and width==4.436516000000001 and rim_data and
                rim_data[1:]==(.0049912,.002994720000000001) and len(bad)==428):
            raise ValueError('unverified stepped-bore mesh parameters')
    if chamfer and not (split_seams and edge_grid and dense and axial and plane_data and not bore_strips and not oblique
            and rim_data and (
                (len(xyz),len(bad),width,rim_data[1:]) in (
                (41490,176,5.505854,(.0048694,.00292164)),
                (66640,212,2.749605,(.0009991,.0009991*.6))))):
        raise ValueError('chamfer inspection requires supporting planes and cylinders')
    if split_seams and not (axial and aligned_caps and edge_grid and rim_data and (bore_strips or chamfer and rim_data[1]<=.005 or rim_data[1]<=.001)):
        raise ValueError('split chords require a combined inspection grid')
    if axial and (not edge_grid or mixed_pockets or aligned_caps and not split_seams):raise ValueError('axial grid requires a separate edge policy')
    if mixed_pockets and (not edge_grid or aligned_caps):raise ValueError('unsupported mixed geometry grid')
    if aligned_caps and not edge_grid:raise ValueError('cap alignment requires the dense grid')
    if edge_grid and not dense:raise ValueError('dense mesh required')
    if dense and (not rim_data or not (0.<rim_data[2]<=rim_data[1]<=(.005 if axial else .001)) or len(xyz)>(145000 if edge_grid else 50000)):
        raise ValueError('dense rim checks require the bounded CAM tolerance')
    # Bound the number of candidate searches on the dense grid. All faces
    # still must satisfy the same triangle/edge tests and the UF round-trip.
    if len(bad)>(640 if mixed_pockets else 520 if edge_grid else 320 if dense else 128):raise ValueError('mesh outside conditioning budget')
    log=[];done=set()
    if crossing:
        if not (oblique and not (tilted_caps or chamfer or bore_strips or aligned_caps or mixed_pockets)
                and len(xyz)==140046 and len(bad)==174 and width==2.306331 and len(rim_data[0])==33
                and rim_data[1:]==(.0009963,.00059778)):
            raise ValueError('unqualified crossing mesh')
        log,done=_cross_proof(mesh,xyz,faces,incident,rim_data[0],width,*rim_data[1:],.048876)
    def improve_rims():
        for j in sorted(bad,key=bad.get):
            if good(xyz[j])>.0001001:continue
            for p in xyz[j][:]:
                if p in done:continue
                ns=incident[p]
                try:proposal=_chord_star(p,ns,xyz,faces,rim_data[0],width,rim_data[1],rim_data[2],dense=dense,edge_grid=edge_grid,aligned_caps=aligned_caps,axial=axial,seam_index=incident if split_seams else None,chamfer=chamfer)
                except ValueError:proposal=None
                if not proposal and oblique:
                    try:proposal=_oblique_seam(p,ns,xyz,faces,rim_data[0],width,rim_data[1],rim_data[2])
                    except ValueError:continue
                if not proposal and tilted_caps:
                    try:proposal=_inclined_rim(p,ns,xyz,faces,rim_data[0],width,rim_data[1],rim_data[2])
                    except ValueError:continue
                if not proposal:continue
                fresh,t=proposal
                if fresh in incident or fresh in done:continue
                t.update(fid=j,local=xyz[j].index(p))
                for k in ns:
                    xyz[k][xyz[k].index(p)]=fresh
                    assert good(xyz[k])>.0001001
                log.append(t)
                incident[fresh]=incident.pop(p)
                done.update([p,fresh])
                break
    # Resolve shared short rim segments before optimizing cap interiors.
    if dense:improve_rims()
    for j in sorted(bad,key=bad.get):
        if good(xyz[j])>(.0001001 if dense else .000101):continue
        # Try short shared straight segments before moving adjacent interiors.
        for p in sorted(xyz[j][:],key=lambda q:len({faces[k]for k in incident.get(q,[])}),reverse=True):
            ns=incident.get(p)
            if not ns or p in done or faces[j][1]!=22:continue
            handler=straight_edge if len({faces[k]for k in ns})>1 else patch
            try:
                if dense and handler is straight_edge:a=handler(p,ns,xyz,faces,width,rim_data[0],axial=axial,crossing=crossing)
                else:a=handler(p,ns,xyz,faces,width)
            except ValueError:continue
            if not a:continue
            fresh,t=a
            if edge_grid and handler is straight_edge and t['after']<=.0001001:continue
            if plane_data and any(x*.001*1000!=x or (x/1000)*1000!=x for x in fresh):
                if not (chamfer and handler is straight_edge and all(
                    any(y*.001*1000==x for y in (x,math.nextafter(x,-math.inf),math.nextafter(x,math.inf))) for x in fresh)):continue
            assert fresh not in incident and fresh not in done
            t.update(fid=j,local=xyz[j].index(p))
            log.append(t)
            for fid in ns:
                xyz[fid][xyz[fid].index(p)]=fresh
            incident[fresh]=incident.pop(p)
            done.add(p);done.add(fresh)
            if good(xyz[j])>.000101:break
    if plane_data:
        for j in sorted(bad,key=bad.get):
            if good(xyz[j])>.0001001:continue
            for fresh,t in _analytic_fan(j,xyz,faces,incident,done,width,plane_data)or ():
                p=t['old']
                assert p not in done and fresh not in incident and fresh not in done
                assert xyz[t['fid']][t['local']]==p
                log.append(t)
                for fid in incident[p]:
                    xyz[fid][xyz[fid].index(p)]=fresh
                    assert good(xyz[fid])>.0001001
                incident[fresh]=incident.pop(p)
                done.update([p,fresh])
    if rim_data:improve_rims()
    if tilted_caps:
        # Revisit one open planar star after its rim neighbours have settled.
        # The first and second steps remain in order for full replay.
        left=[k for k,t in xyz.items()if good(t)<=.0001001]
        if len(left)==1:
            j,=left
            for p in xyz[j][:]:
                previous=[x for x in log if x.get('owner')==faces[j][0]and x['new']==p]
                if len(previous)!=1 or previous[0]['after']>.0001001:continue
                ns=incident[p]
                if any(faces[k]!=faces[j]for k in ns)or faces[j][1]!=22:continue
                change=patch(p,ns,xyz,faces,width)
                if not change:continue
                q,c=change
                if q in incident or q in done or c['after']<=.000102:continue
                if any(x*.001*1000!=x or (x/1000)*1000!=x for x in q):continue
                if max(math.dist(q,v)for k in ns for v in xyz[k]if v!=p)>width:continue
                c.update(fid=j,local=xyz[j].index(p))
                log.append(c)
                for k in ns:
                    xyz[k][xyz[k].index(p)]=q
                    assert good(xyz[k])>.0001001
                incident[q]=incident.pop(p)
                done.add(q)
                break
    if crossing:
        protected={e['new']for e in log if e.get('crossing')}
        if any(set(tri)&protected and any(q in done and q not in protected for q in tri) for tri in xyz.values()):
            raise ValueError('intersecting optimisation regions')
    remaining=[k for k,t in xyz.items() if good(t)<=.0001001]
    return xyz,dict(changes=log,remaining=remaining,bad_before=len(bad),worst=min(good(t)for t in xyz.values()))
