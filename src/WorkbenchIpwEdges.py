"""Independent IPW connectivity proof for straight, oppositely oriented edge subdivisions.
Never weld vertices, fill a hole, edit an NX part, or alter the original comparison.
"""
import hashlib
from fractions import Fraction
import numpy as np


def _segments(cells, size):
    # Row i*3+j corresponds to local edge j of triangle i.
    if size <= 0 or size*size > np.iinfo('int64').max:
        raise ValueError('invalid vertex count')
    start=cells.reshape(-1)
    end=np.roll(cells,-1,axis=1).reshape(-1)
    if np.any(start==end):
        raise ValueError('collapsed edge')
    key=start*size+end
    order=np.argsort(key)
    unique=key[order]
    if np.any(unique[1:]==unique[:-1]):
        raise ValueError('edge has duplicate orientation or more than two faces')
    opposite=end*size+start
    # Match reverse directed edges exactly. No coordinate tolerance.
    absent=~np.isin(opposite,unique,assume_unique=True,kind='sort')
    return [(int(start[i]),int(end[i]),int(i))for i in np.flatnonzero(absent)]


def _exact_between(u,v,w):
    # The middle vertex must be strictly interior on the original binary line.
    a,b,c=([Fraction(float(z))for z in xyz] for xyz in (u,v,w))
    dim=next((i for i in range(3)if a[i]!=c[i]),None)
    if dim is None:return False
    t=(b[dim]-a[dim])/(c[dim]-a[dim])
    return 0<t<1 and all(y-x==t*(z-x)for x,y,z in zip(a,b,c))


def subdivide(xyz,triangles,expected):
    """Return new connectivity using the SAME coordinates, or reject the entire mesh."""
    points=np.asarray(xyz,dtype=np.float64)
    ids=np.array(triangles,dtype=np.int64,copy=True)
    if (points.ndim!=2 or points.shape[1]!=3 or not np.isfinite(points).all()
        or ids.ndim!=2 or ids.shape[1]!=3 or not len(ids)
        or ids.min()<0 or ids.max()>=len(points) or expected<=0):
        raise ValueError('invalid mesh')
    edges=_segments(ids,len(points))
    if len(edges)!=expected:
        raise ValueError('raw edge count or orientation mismatch')
    outgoing={a:(b,idx)for a,b,idx in edges}
    if len(outgoing)!=expected or set(outgoing)!={b for _,b,_ in edges}:
        raise ValueError('branched or unclosed boundary')
    splits=[]
    seen=set()
    revised=set()
    for p in outgoing:
        if p in seen:continue
        cycle=[]
        q=p
        while q not in seen:
            seen.add(q)
            cycle.append(q)
            q=outgoing[q][0]
        if q!=p or len(cycle)<3:
            raise ValueError('invalid boundary')
        # There must be exactly one long edge; the other edges run in the
        # opposite direction along its entire length without overlap.
        first=max(cycle,key=lambda i:float(np.linalg.norm(points[i]-points[outgoing[i][0]])))
        last,pos=outgoing[first]
        face,edge=divmod(pos,3)
        if face in revised:raise ValueError('multiple disconnected edits on one face')
        revised.add(face)
        chain=[last]
        while chain[-1]!=first:chain.append(outgoing[chain[-1]][0])
        chain.reverse()
        for left,mid in zip(chain,chain[1:-1]):
            if not _exact_between(points[left],points[mid],points[last]):
                raise ValueError('not an exact straight subdivision')
        anchor=int(ids[face,(edge+2)%3])
        if anchor in chain or _exact_collinear(points[first],points[anchor],points[last]):
            raise ValueError('zero-area source face')
        splits.append((face,anchor,chain))
    if not splits:raise ValueError('no complete subdivision')
    more=[]
    records=[]
    for face,other,chain in splits:
        pieces=[(a,b,other)for a,b in zip(chain,chain[1:])]
        ids[face]=pieces[0]
        more.extend(pieces[1:])
        records.append(dict(face=face,anchor=other,chain=chain))
    fixed=np.vstack((ids,np.asarray(more,dtype=np.int64)))
    if _segments(fixed,len(points)):
        raise ValueError('open edge after subdivision')
    return fixed,records


def _exact_collinear(u,v,w):
    a,b,c=([Fraction(float(z))for z in xyz]for xyz in (u,v,w))
    ab=[y-x for x,y in zip(a,b)]
    ac=[z-x for x,z in zip(a,c)]
    return all(ab[i]*ac[j]==ab[j]*ac[i]for i,j in ((0,1),(1,2),(0,2)))


def analyze(solid,edge_count,check):
    """Keep raw VTK findings even when a connectivity-only split checks out."""
    from vtkmodules.vtkCommonDataModel import vtkPolyData,vtkCellArray
    from vtkmodules.vtkFiltersCore import vtkFeatureEdges
    from vtkmodules.util.numpy_support import numpy_to_vtkIdTypeArray,vtk_to_numpy
    report=dict(raw_edges=int(edge_count),verified=False)
    try:
        poly=solid.GetPolys()
        if solid.GetNumberOfCells()!=poly.GetNumberOfCells():
            raise ValueError('IPW includes non-faces')
        offsets=vtk_to_numpy(poly.GetOffsetsArray())
        if not np.all(np.diff(offsets)==3):raise ValueError('nontriangle')
        xyz=vtk_to_numpy(solid.GetPoints().GetData())
        ids=vtk_to_numpy(poly.GetConnectivityArray()).reshape(-1,3)
        fixed,records=subdivide(xyz,ids,edge_count)
        v=vtkPolyData()
        v.SetPoints(solid.GetPoints())
        faces=vtkCellArray()
        faces.SetData(3,numpy_to_vtkIdTypeArray(fixed.reshape(-1),deep=True))
        v.SetPolys(faces)
        edges=vtkFeatureEdges()
        edges.SetInputData(v);edges.FeatureEdgesOff();edges.ManifoldEdgesOff()
        edges.NonManifoldEdgesOn();edges.BoundaryEdgesOn();edges.Update()
        report.update(splits=records,triangles_before=len(ids),triangles_after=len(fixed),
                      vertex_sha256=hashlib.sha256(xyz.tobytes()).hexdigest(),
                      connectivity_sha256=hashlib.sha256(fixed.astype('<i8').tobytes()).hexdigest(),
                      remaining_edges=edges.GetOutput().GetNumberOfCells())
        if report['remaining_edges']!=0:raise ValueError('VTK reports remaining edges')
        if not check(v):raise ValueError('probe classification changed')
        report.update(probes_unchanged=True,verified=True)
    except Exception as exc:
        report.update(error=str(exc)[:300])
    return report
