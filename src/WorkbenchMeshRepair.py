"""Limited, offline diagnostic repair. Never modify or replace an NX IPW."""
import numpy as np
from numba import njit


@njit
def intern(a):
    seen={(0.,0.,0.):0}
    seen.clear()
    ids=np.empty(len(a),dtype=np.int64)
    for i in range(len(a)):
        x,y,z=a[i]
        k=(x,y,z)
        if k not in seen:seen[k]=i
        ids[i]=seen[k]
    return ids.reshape(-1,3)
def extract(a):
    v=a.reshape(-1,3)
    ids=intern(v)
    assert ids.max()<2**31
    count=len(ids)
    k=np.empty(3*count,dtype=np.int64)
    for i in range(3):
        x,y=ids[:,i],ids[:,(i+1)%3]
        k[i*count:(i+1)*count]=(np.minimum(x,y)<<32)+np.maximum(x,y)
    values,counts=np.unique(k,return_counts=True)
    bad=values[counts!=2]
    if not len(bad):return ids,{}
    edge={}
    for j in np.where(np.isin(k,bad,kind='sort'))[0]:
        i,f=divmod(int(j),count)
        a,b=ids[f,i],ids[f,(i+1)%3]
        edge.setdefault(tuple(sorted([a,b])),[]).append((f,i))
    return ids,edge

def require(valid,msg):
    if not valid:raise ValueError(msg)

def triangle(t):
    return np.cross(t[1]-t[0],t[2]-t[0])

def shape(t):
    return float(np.linalg.norm(triangle(t)) / np.sum((t-np.roll(t,1,axis=0))**2))

def repair(raw):
    """Work on a derivative only. Repair small unambiguous local defects or stop."""
    require(raw.ndim==3 and raw.shape[1:]==(3,3) and np.isfinite(raw).all(),'triangle stream')
    ids,edge=extract(raw)
    v=raw.reshape(-1,3)
    require(0<len(edge)<1024,'not a small defect set')
    log=[]
    edits={}
    added=[]
    nxt={}
    incidence={}
    for (a,b),occ in edge.items():
        require(a!=b,'repeated vertex')
        if len(occ)==1:
            f,i=occ[0]
            # Reverse orientation of the open contour for the new patch.
            u,w=ids[f,i],ids[f,(i+1)%3]
            require(w not in nxt,'branched boundary')
            nxt[w]=u
            incidence[(w,u)]=f,i
            continue
        require(len(occ)==4,'ambiguous nonmanifold incidence')
        dup=[]
        for f,i in occ:
            for g,j in occ:
                if f<g and ids[f,i]==ids[g,(j+1)%3] and ids[f,(i+2)%3]==ids[g,(j+2)%3]:
                    dup.append((f,g))
        if dup:
            require(len(dup)==1,'overlapping duplicates')
            for f in dup[0]:
                require(f not in edits,'duplicate conflict')
                edits[f]=[]
            log.append(('paired_opposite_facets',a,b,0.))
            continue
        require(np.linalg.norm(v[a]-v[b])<.006,'pinch too long')
        idx=np.flatnonzero(((ids==a)|(ids==b)).any(axis=1))
        mid=(v[a]+v[b])/2
        for f in idx:
            require(f not in edits,'overlapping patches')
            mask=(ids[f]==a)|(ids[f]==b)
            if mask.sum()==2:
                edits[f]=[]
                continue
            t=raw[f].copy()
            t[mask]=mid
            n=triangle(raw[f]);m=triangle(t)
            require(np.dot(n,m)>.99*np.linalg.norm(n)*np.linalg.norm(m),'normal change')
            edits[f]=[t]
        log.append(('contract_pinch',a,b,np.linalg.norm(v[a]-v[b])/2))
    require(set(nxt)==set(nxt.values()),'inconsistent boundary winding')
    while nxt:
        start=next(iter(nxt));loop=[start]
        while True:
            p=nxt.pop(loop[-1])
            if p==start:break
            loop.append(p)
        require(3<=len(loop)<=4,'unsupported opening')
        pts=v[loop]
        length=np.linalg.norm(pts[:,None]-pts[None,:],axis=2)
        require(length.max()<.11,'opening spans too far')
        if len(loop)==3:
            i=int(np.argmax(np.linalg.norm(pts-np.roll(pts,-1,axis=0),axis=1)))
            a,b,c=np.roll(loop,-i)
            offset=np.linalg.norm(np.cross(v[b]-v[a],v[c]-v[a]))/length.max()
            if offset<.001:
                f,j=incidence[(a,b)]
                require(f not in edits,'conflicting split')
                p,q,r=np.roll(raw[f],-j,axis=0)
                parts=[np.array([p,v[c],r]),np.array([v[c],q,r])]
                normal=triangle(raw[f])
                for t in parts:
                    n=triangle(t)
                    require(np.dot(normal,n)>.99*np.linalg.norm(normal)*np.linalg.norm(n),'split would invert')
                edits[f]=parts
                log.append(('split_edge',a,b,offset))
                continue
            patch=[pts]
        else:
            choices=[[pts[[0,1,2]],pts[[2,3,0]]],[pts[[1,2,3]],pts[[3,0,1]]]]
            patch=max(choices,key=lambda pair:min(map(shape,pair)))
        require(min(map(shape,patch))>1.e-8,'degenerate patch')
        added.extend(patch)
        log.append(('local_patch',loop[0],loop[1],length.max()))
    # Keep coordinate precision and all unaffected faces.
    touched=sorted(edits)
    mask=np.ones(len(raw),dtype=bool)
    mask[touched]=False
    replacement=[t for f in touched for t in edits[f]]+added
    result=np.concatenate((raw[mask],np.asarray(replacement).reshape(-1,3,3)))
    del ids
    _,remaining=extract(result)
    require(not remaining,'unresolved edge incidences')
    return result,log
