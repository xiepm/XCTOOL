"""Read-only IPW diagnostics. The raw audit runs in NX without NumPy or VTK.

The separate VTK subdivision diagnostic below never replaces raw findings.
"""
from contextlib import ExitStack
from functools import partial
import hashlib
import heapq
from itertools import groupby
import json
import math
import struct
import tempfile
from fractions import Fraction


_HEADER = b'{"units":"mm","source":"NX_native_toolpath_IPW","triangles":['
_POINT = struct.Struct('!3d')
_EDGE_SIZE = 2 * _POINT.size + 1  # both exact endpoints and the direction
_RUN_SIZE = 98304  # edge records per in-memory sort, independent of IPW size
_EXAMPLES = 24  # cap only the receipt, never counts or geometry


def _triangles(stream, digest):
    """Read only the compact format written by P08 ipw_stream.scan."""
    header = stream.read(len(_HEADER))
    if header != _HEADER:
        raise ValueError('unexpected native IPW header')
    digest.update(header)
    buf = b''
    while True:
        block = stream.read(65536)
        digest.update(block)
        buf += block
        if block:
            cut = buf.rfind(b']],[[')
            if cut < 0:
                if len(buf) > 65536:
                    raise ValueError('invalid native IPW triangle separator')
                continue
            raw, buf = buf[:cut+2], buf[cut+3:]
        else:
            if not buf.endswith(b']}\n'):
                raise ValueError('incomplete native IPW')
            raw = buf[:-3]
        for tri in json.loads(b'['+raw+b']'):
            if (not isinstance(tri, list) or len(tri) != 3 or
                    any(not isinstance(p, list) or len(p) != 3 or
                        any(type(x) not in (float, int) or not math.isfinite(x) for x in p)
                        for p in tri)):
                raise ValueError('invalid native IPW coordinates')
            yield tri
        if not block:
            return


def _spill(stack, block, runs):
    fp = stack.enter_context(tempfile.TemporaryFile())
    size = len(block[0])
    block.sort()
    fp.writelines(block)
    block.clear()
    fp.seek(0)
    runs.append(iter(partial(fp.read, size), b''))


def _edge_groups(triangles, stack, multiset):
    """Externally sort every directed edge. Incidences, including loops, stay intact."""
    runs = []
    block = []
    faces, face_runs = [], []
    for tri in triangles:
        # Match +0 and -0 geometrically, while the coordinate digest preserves the sign bit.
        a, b, c = (_POINT.pack(x or 0., y or 0., z or 0.) for x, y, z in tri)
        if multiset is not None:
            # Deduplication signal only. Keep multiplicity and coordinates,
            # ignore face order, cyclic vertex rotation and winding here only.
            faces.append(hashlib.sha256(b''.join(sorted((a,b,c)))).digest())
            if len(faces) >= _RUN_SIZE:
                _spill(stack, faces, face_runs)
        for u, v in ((a, b), (b, c), (c, a)):
            block.append(u+v+b'\x00' if u <= v else v+u+b'\x01')
        if len(block) >= _RUN_SIZE:
            _spill(stack, block, runs)
    if multiset is not None:
        faces.sort()
        for digest in heapq.merge(faces, *face_runs):
            if len(digest) != 32:
                raise ValueError('incomplete IPW face digest')
            multiset.update(digest)
        faces.clear()
    block.sort()
    for key, records in groupby(heapq.merge(block, *runs), key=lambda e: e[:-1]):
        forward = reverse = 0
        for record in records:
            if len(record) != _EDGE_SIZE:
                raise ValueError('incomplete IPW edge record')
            if record[-1]:
                reverse += 1
            else:
                forward += 1
        yield key, forward, reverse


def raw_topology(path, mesh, *, multiset=None, locate=False):
    """Inspect unmodified native triangles, including cells hidden by VTK cleaning.

    The two hashes bind this measurement to the export and to its ordered doubles.
    Counts apply to the whole stream. Only the coordinate examples are bounded.
    """
    if (mesh['hash_scope'] != 'ordered_native_triangle_coordinates_IEEE754_not_quality_acceptance'
            or type(mesh['triangles']) is not int or mesh['triangles'] <= 0
            or path.stat().st_size != mesh['serialized_bytes']):
        raise ValueError('invalid native IPW metadata')
    file_hash, coordinates = hashlib.sha256(), hashlib.sha256()
    stats = dict(triangles=0, repeated_vertices=0, collinear_triangles=0,
                 loop_occurrences=0, boundary_edges=0, nonmanifold_edges=0,
                 winding_conflicts=0, odd_nonzero_edges=0, odd_examples_mm=[])
    if locate:
        stats.update(repeated_examples_mm=[], nonmanifold_examples_mm=[],
                     collinear_examples_mm=[], boundary_examples_mm=[], winding_examples_mm=[])

    def capture(stream):
        for tri in _triangles(stream, file_hash):
            stats['triangles'] += 1
            if stats['triangles'] > mesh['triangles']:
                raise ValueError('unexpected extra IPW triangle')
            a, b, c = tri
            coordinates.update(struct.pack('!9d', *(a+b+c)))
            if a == b or b == c or c == a:
                stats['repeated_vertices'] += 1
                if locate and len(stats['repeated_examples_mm']) < _EXAMPLES:
                    # Preserve ordered coordinates, even for a point cell.
                    stats['repeated_examples_mm'].append(dict(triangle=stats['triangles'], points=tri))
            elif _exact_collinear(a, b, c):
                stats['collinear_triangles'] += 1
                if locate and len(stats['collinear_examples_mm']) < _EXAMPLES:
                    stats['collinear_examples_mm'].append(dict(triangle=stats['triangles'], points=tri))
            yield tri
        if (stats['triangles'] != mesh['triangles'] or file_hash.hexdigest() != mesh['file_sha256']
                or coordinates.hexdigest() != mesh['triangle_sha256'].lower()):
            raise ValueError('native IPW triangle count, file or coordinate hash mismatch')

    incidences = 0
    with path.open('rb') as stream, ExitStack() as stack:
        for key, forward, reverse in _edge_groups(capture(stream), stack, multiset):
            count = forward + reverse
            incidences += count
            if key[:_POINT.size] == key[_POINT.size:]:
                stats['loop_occurrences'] += count
                continue
            if count == 1:
                stats['boundary_edges'] += 1
                if locate and len(stats['boundary_examples_mm']) < _EXAMPLES:
                    stats['boundary_examples_mm'].append([list(p) for p in _POINT.iter_unpack(key)])
            elif count > 2:
                stats['nonmanifold_edges'] += 1
                if locate and len(stats['nonmanifold_examples_mm']) < _EXAMPLES:
                    # An even incidence is absent from odd_examples_mm.
                    stats['nonmanifold_examples_mm'].append(dict(
                        points=[list(p) for p in _POINT.iter_unpack(key)], forward=forward, reverse=reverse))
            elif forward != reverse:
                stats['winding_conflicts'] += 1
                if locate and len(stats['winding_examples_mm']) < _EXAMPLES:
                    stats['winding_examples_mm'].append([list(p) for p in _POINT.iter_unpack(key)])
            if count % 2:
                stats['odd_nonzero_edges'] += 1
                if len(stats['odd_examples_mm']) < _EXAMPLES:
                    stats['odd_examples_mm'].append([list(p) for p in _POINT.iter_unpack(key)])
    if incidences != 3*stats['triangles']:
        raise ValueError('incomplete native IPW edge incidence audit')
    return stats


def _segments(cells, size):
    import numpy as np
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
    import numpy as np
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
    # Binary denominators are powers of two. An exact common integer scale
    # per axis preserves collinearity, even with cancellation or subnormals.
    ab, ac = [], []
    for x, y, z in zip(u, v, w):
        if x == y == z:
            continue
        (a, d), (b, e), (c, f) = (float(t).as_integer_ratio() for t in (x, y, z))
        scale = max(d, e, f)
        origin = a*(scale//d)
        ab.append(b*(scale//e) - origin)
        ac.append(c*(scale//f) - origin)
    return all(ab[i]*ac[j] == ab[j]*ac[i] for i in range(len(ab)) for j in range(i))


def analyze(solid,edge_count,check):
    """Keep raw VTK findings even when a connectivity-only split checks out."""
    import numpy as np
    from vtkmodules.vtkCommonDataModel import vtkPolyData,vtkCellArray
    from vtkmodules.vtkFiltersCore import vtkFeatureEdges
    from vtkmodules.util.numpy_support import numpy_to_vtkIdTypeArray,vtk_to_numpy
    report=dict(raw_edges=int(edge_count),verified=False)
    try:
        poly=solid.GetPolys()
        if solid.GetNumberOfCells()!=poly.GetNumberOfCells():
            raise ValueError('IPW contains collapsed cells: %d lines, %d vertices, %d strips' % (
                solid.GetNumberOfLines(), solid.GetNumberOfVerts(), solid.GetNumberOfStrips()))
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
