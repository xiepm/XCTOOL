"""Verify open through holes against every triangle of the unmodified NX IPW.

For an axis-aligned through bore with no obstructing feature beyond its exit,
the projected distance to the nearest triangle bounds the full clear diameter.
A membrane across a hole is detected even when every cylindrical wall probe passes.
"""
from pathlib import Path
import hashlib
import json
import math
import sys


def check(vertices, bore, margin):
    import numpy as np
    vector=np.asarray(bore['axis'],dtype=float)
    dim=int(np.argmax(abs(vector)))
    if (len(vector)!=3 or abs(abs(vector[dim])-1)>1e-8 or
            np.sum(np.abs(np.delete(vector,dim)))>1e-8 or not np.isfinite(vector).all()):
        raise ValueError('孔轴不是正交方向')
    keep=[i for i in range(3) if i!=dim]
    center=np.asarray(bore['center'],dtype=float)[keep]
    radius=float(bore['diameter'])/2
    if not (0<margin<radius and np.isfinite(center).all() and math.isfinite(radius)):
        raise ValueError('贯通判据无效')
    nearest=float('inf')
    triangles=np.asarray(vertices).reshape(-1,3,3)
    if not len(triangles):raise ValueError('没有材料网格')
    for start in range(0,len(triangles),65536):
        batch=triangles[start:start+65536]
        if not np.isfinite(batch).all():raise ValueError('材料网格坐标无效')
        xy=batch[:,:,keep]-center
        # Nearest point on all projected segments, including zero-length edges.
        edges=np.roll(xy,-1,axis=1)-xy
        square=(edges*edges).sum(axis=2)
        param=(-(xy*edges).sum(axis=2)/np.where(square>0,square,1.)).clip(0.,1.)
        delta=xy+param[:,:,None]*edges
        nearest=min(nearest,float(np.min((delta*delta).sum(axis=2))))
        # Projection can also contain the axis strictly inside the triangle.
        turn=xy[:,:,0]*edges[:,:,1]-xy[:,:,1]*edges[:,:,0]
        if (np.any(np.all(turn>0,axis=1)) or np.any(np.all(turn<0,axis=1))):
            nearest=0.
            break
    distance=math.sqrt(nearest)
    return dict(feature_id=bore['feature_id'],diameter_mm=2*radius,
                clear_diameter_mm=2*distance,radial_margin_mm=margin,passed=distance>=radius-margin)


def verify(folder,phase,state):
    import WorkbenchRecut as rest
    import WorkbenchPaths as paths
    import os,subprocess
    holes=[]
    for row in state['rows']:
        if row['kind'] in ('through_bore','radial_through_bore'):
            seg,=row['segments']
            holes.append(dict(feature_id=row['feature_id'],**{k:seg[k]for k in ('axis','diameter','center')}))
    if not holes:raise ValueError('未找到待查通孔')
    sub=Path(folder)/phase
    spec=sub/'passages.json'
    spec.write_text(json.dumps(dict(holes=holes,margin_mm=rest.FINE)),'utf8')
    output=subprocess.run([str(paths.PYTHON),str(Path(__file__).resolve()),str(spec)],
        cwd=sub,env={**os.environ,'PYTHONHOME':'','PYTHONPATH':''},creationflags=0x08000000,
        capture_output=True,timeout=180)
    if output.returncode:raise ValueError(output.stderr.decode('utf8','replace')[-480:])
    result=json.loads((sub/'passage_results.json').read_bytes())
    if (result['mesh_sha256']!=state[phase]['mesh']['file_sha256'] or
        [v['feature_id'] for v in result['holes']]!=[v['feature_id'] for v in holes]):
        raise ValueError('贯通检查与本批网格或孔位不一致')
    return result['holes']


if __name__=='__main__':
    from WorkbenchP4Probe import native_vertices
    src=Path(sys.argv[1])
    mesh=src.with_name('final_ipw.json')
    cfg=json.loads(src.read_bytes())
    with mesh.open('rb')as file:
        sha=hashlib.file_digest(file,'sha256').hexdigest()
    vertices=native_vertices(mesh)
    proof=[check(vertices,row,cfg['margin_mm']) for row in cfg['holes']]
    src.with_name('passage_results.json').write_text(json.dumps(dict(mesh_sha256=sha,holes=proof),indent=2),'utf8')

