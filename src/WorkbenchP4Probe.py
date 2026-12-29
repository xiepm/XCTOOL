"""Off-process VTK parity probes on the ordered NX IPW stream. Diagnostic resolution only."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from vtkmodules.vtkCommonCore import vtkPoints
from vtkmodules.vtkCommonDataModel import vtkPolyData,vtkCellArray
from vtkmodules.vtkFiltersModeling import vtkSelectEnclosedPoints
from vtkmodules.vtkFiltersCore import vtkCleanPolyData,vtkFeatureEdges
from vtkmodules.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray,vtk_to_numpy

def cloud(xyz):
    o=vtkPolyData()
    p=vtkPoints()
    p.SetData(numpy_to_vtk(np.ascontiguousarray(xyz,dtype='float64'),deep=True))
    o.SetPoints(p)
    return o

def native_vertices(mesh):
    """Decode ordered NX triangle triplets in bounded chunks, without simplification."""
    import tempfile
    header=b'{"units":"mm","source":"NX_native_toolpath_IPW","triangles":['
    with mesh.open('rb') as stream, tempfile.TemporaryFile() as spool:
        if stream.read(len(header))!=header:
            raise ValueError('unexpected raw IPW header')
        buf=b''
        size=0
        while True:
            chunk=stream.read(1<<20)
            buf+=chunk
            if chunk:
                # Native exporter uses compact JSON and closes every triangle with ]].
                i=buf.rfind(b']],[[',0,len(buf))
                if i<0:
                    if len(buf)>(1<<20):raise ValueError('invalid IPW triangle separator')
                    continue
                raw=buf[:i+2]
                buf=buf[i+3:]
            else:
                if not buf.endswith(b']}\n'):raise ValueError('invalid IPW tail')
                raw=buf[:-3]
            data=json.loads(b'['+raw+b']')
            block=np.asarray(data,dtype='float64')
            if block.ndim!=3 or block.shape[1:]!=(3,3) or not np.isfinite(block).all():
                raise ValueError('invalid triangle coordinates')
            spool.write(block.tobytes())
            size+=len(block)
            if not chunk:break
        spool.flush()
        spool.seek(0)
        vertices=np.fromfile(spool,dtype='float64',count=9*size)
        if vertices.size!=9*size:raise ValueError('incomplete triangle stream')
        return vertices.reshape(-1,3)

def inspect(mesh,samples,scale):
    points=json.loads(samples.read_bytes())
    if mesh.stat().st_size>32000000:
        a=native_vertices(mesh)
    else:
        a=np.asarray(json.loads(mesh.read_bytes())['triangles'],dtype='float64').reshape(-1,3)
    with mesh.open('rb') as stream:
        meshhash=hashlib.file_digest(stream,'sha256').hexdigest()
    return inspect_vertices(a,points,scale,meshhash,method='NX trimmed face normal probes vs VTK parity on native IPW')


def inspect_vertices(a,points,scale,meshhash,*,method):
    p=cloud(a)
    faces=vtkCellArray()
    faces.SetData(3,numpy_to_vtkIdTypeArray(np.arange(len(a),dtype='int64'),deep=True))
    p.SetPolys(faces)
    clean=vtkCleanPolyData();clean.SetInputData(p);clean.SetTolerance(0.)
    clean.Update()
    solid=clean.GetOutput()
    edge=vtkFeatureEdges()
    edge.SetInputData(solid);edge.FeatureEdgesOff();edge.ManifoldEdgesOff()
    edge.NonManifoldEdgesOn();edge.BoundaryEdgesOn();edge.Update()
    samples=np.asarray([q for v in points.values()for q in v],dtype='float64')
    xyz=samples[:,:3];v=samples[:,3:]
    assert np.isfinite(samples).all() and np.abs(np.linalg.norm(v,axis=1)-1).max()<.0001
    both=np.concatenate((xyz+v*scale,xyz-v*scale))
    check=vtkSelectEnclosedPoints();check.SetInputData(cloud(both));check.SetSurfaceData(solid)
    check.SetTolerance(1.e-8);check.Update()
    inside=vtk_to_numpy(check.GetOutput().GetPointData().GetArray('SelectedPoints')).astype(bool)
    left=inside[:len(xyz)]
    lost=~inside[len(xyz):]
    pos=0
    data={}
    for key,arr in points.items():
        mask=slice(pos,pos+len(arr))
        data[key]=dict(count=len(arr),stock=np.nonzero(left[mask])[0].tolist(),missing=np.nonzero(lost[mask])[0].tolist())
        pos+=len(arr)
    result=dict(mesh_sha256=meshhash,triangles=len(a)//3,face_count=len(data),
                boundary_or_nonmanifold_edges=edge.GetOutput().GetNumberOfCells(),offset_mm=scale,
                sample_count=len(xyz),stock=int(left.sum()),missing=int(lost.sum()),faces=data,
                method=method,quality_pass=False)

    if result['boundary_or_nonmanifold_edges']:
        import WorkbenchIpwEdges as edges
        def same_probes(rebuilt):
            second=vtkSelectEnclosedPoints()
            second.SetInputData(cloud(both));second.SetSurfaceData(rebuilt)
            second.SetTolerance(1.e-8);second.Update()
            raw=second.GetOutput().GetPointData().GetArray('SelectedPoints')
            return np.array_equal(vtk_to_numpy(raw).astype(bool),inside)
        result['exact_subdivision']=edges.analyze(solid,result['boundary_or_nonmanifold_edges'],same_probes)
    return result

if __name__=='__main__':
    mesh=Path(sys.argv[1])
    result=inspect(mesh,Path(sys.argv[2]),float(sys.argv[3]))
    mesh.with_name('comparison.json').write_text(json.dumps(result),'utf8')
    if sys.argv[4:5]==['fine']:
        import WorkbenchRecut as recut
        second=inspect(mesh,Path(sys.argv[2]),recut.FINE)
        mesh.with_name('fine.json').write_text(json.dumps(second),'utf8')
        if sys.argv[5:6]==['reserve']:
            target=float(sys.argv[6])
            if not 1.<=target<=2.:raise ValueError('invalid channel reserve')
            for suffix,offset in (('inner',target-recut.FINE),('outer',target+recut.FINE)):
                measured=inspect(mesh,Path(sys.argv[2]),offset)
                mesh.with_name('reserve_'+suffix+'.json').write_text(json.dumps(measured),'utf8')
    print({k:v for k,v in result.items() if k!='faces'})
