"""Verify open through holes against every triangle of the unmodified NX IPW.

For a fixed-axis through bore with no obstructing feature beyond its exit,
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
    vector=np.array(bore['axis'],dtype=float,copy=True)
    if vector.shape!=(3,) or not np.isfinite(vector).all() or abs(np.linalg.norm(vector)-1)>1e-7:
        raise ValueError('孔轴无效')
    vector/=np.linalg.norm(vector)
    u=np.cross(vector,np.eye(3)[np.argmin(abs(vector))])
    u/=np.linalg.norm(u)
    frame=np.column_stack((u,np.cross(vector,u)))
    center=np.asarray(bore['center'],dtype=float)@frame
    radius=float(bore['diameter'])/2
    if not (0<margin<radius and np.isfinite(center).all() and math.isfinite(radius)):
        raise ValueError('贯通判据无效')
    if 'end_center' in bore:
        # The swept circular opening of a through slot is the Minkowski sum
        # of the centre segment and a disk. Endpoint disks cover the two caps.
        end=np.asarray(bore['end_center'],dtype=float)@frame
        axis=end-center
        if not np.isfinite(axis).all() or np.dot(axis,axis)<1.e-12:
            raise ValueError('腰槽中心线无效')
        first=dict(bore)
        del first['end_center']
        caps=[check(vertices,dict(first,center=point),margin)['clear_diameter_mm']/2
              for point in (bore['center'],bore['end_center'])]
        nearest=min(caps)**2
        segment=True
    else:
        segment=False
        nearest=float('inf')
    triangles=np.asarray(vertices).reshape(-1,3,3)
    if not len(triangles):raise ValueError('没有材料网格')
    # A flange can discharge into a cavity. Retain every triangle touching
    # the drilled interval (plus verified breakthrough), even a triangle
    # crossing either end. A remote wall across the void is not a membrane.
    if 'exit_mm' in bore:
        extent=float(bore['exit_mm'])
        if not math.isfinite(extent) or extent<=0 or segment:raise ValueError('通孔区间无效')
        if not np.isfinite(triangles).all():raise ValueError('材料网格坐标无效')
        axial=(np.asarray(bore['center'])-triangles)@vector
        triangles=triangles[axial.min(axis=1)<=extent]
        if not len(triangles):raise ValueError('孔段没有对应网格')
    for start in range(0,len(triangles),65536):
        batch=triangles[start:start+65536]
        if not np.isfinite(batch).all():raise ValueError('材料网格坐标无效')
        xy=batch@frame-center
        # Nearest point on all projected segments, including zero-length edges.
        edges=np.roll(xy,-1,axis=1)-xy
        if segment:
            # Minima at a triangle vertex projected onto the segment, or
            # at an interior crossing of two projected edges. Cap distances
            # include containment of either end within a projected triangle.
            q=np.clip((xy@axis)/np.dot(axis,axis),0.,1.)
            delta=xy-q[:,:,None]*axis
            nearest=min(nearest,float(np.min((delta*delta).sum(axis=2))))
            scale=edges[:,:,0]*axis[1]-edges[:,:,1]*axis[0]
            valid=np.abs(scale)>1.e-14
            denom=np.where(valid,scale,1.)
            along=(edges[:,:,0]*xy[:,:,1]-edges[:,:,1]*xy[:,:,0])/denom
            edge_t=(axis[0]*xy[:,:,1]-axis[1]*xy[:,:,0])/denom
            if np.any(valid & (along>=0) & (along<=1) & (edge_t>=0) & (edge_t<=1)):
                nearest=0.
                break
            continue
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


def hole_spec(row,multiside):
    """One definition of the tested opening for export and evidence readback."""
    seg=min(row['segments'],key=lambda q:q['diameter'])
    port=dict(feature_id=row['feature_id'],**{k:seg[k]for k in ('axis','diameter','center')})
    if multiside and row['kind']=='radial_through_bore':
        d=row['dimensions']
        endpoint=[x-y*seg['depth'] for x,y in zip(seg['center'],seg['axis'],strict=True)]
        if (not math.isfinite(seg['depth']) or seg['depth']<=0 or not math.isfinite(d['nx_envelope_mm'])
                or not all(map(math.isfinite,endpoint)) or not all(map(math.isfinite,d['end_center_mm']))
                or d.get('native_basis')!='nx_axis_and_end_planes' or math.dist(endpoint,d['end_center_mm'])>1.e-6
                or d['entry_face_tag']==d['exit_face_tag'] or abs(seg['depth']-d['nx_envelope_mm'])>1.e-6):
            raise ValueError('横孔出入口面或深度不一致')
        port['exit_mm']=seg['depth']+.15
    return port


def verify(folder,phase,state):
    import WorkbenchRecut as rest
    import WorkbenchPaths as paths
    import os,subprocess
    holes=list(state.get('regions',{}).get('slots',[]))+list(state.get('multiside',{}).get('ports',[]))
    for row in state['rows']:
        if row['kind'] in ('through_bore','interrupted_through_bore','radial_through_bore','inclined_through_bore','stepped_through_bore','countersunk_through_bore'):
            holes.append(hole_spec(row,state.get('multiside')))
    galleries=[]
    if state.get('multiside',{}).get('strategy')=='channel':
        for r in state['rows']:
            if r['kind']!='indexed_stepped_bore':continue
            d=r['dimensions']
            # Axial core up to the last sampled plane. The floor itself is
            # checked by the paired stock and missing-material probes.
            galleries.append(dict(feature_id=r['feature_id'],axis=d['access_axis'],
                center=d['entry_center_mm'],diameter=d['second_diameter_mm'],exit_mm=d['depth_mm']-rest.FINE))
        if not galleries:raise ValueError('缺少纵向深孔复查依据')
    if not holes:raise ValueError('未找到待查通孔')
    sub=Path(folder)/phase
    spec=sub/'passages.json'
    spec.write_text(json.dumps(dict(holes=holes+galleries,margin_mm=rest.FINE)),'utf8')
    output=subprocess.run([str(paths.PYTHON),str(Path(__file__).resolve()),str(spec)],
        cwd=sub,env={**os.environ,'PYTHONHOME':'','PYTHONPATH':''},creationflags=0x08000000,
        capture_output=True,timeout=180)
    if output.returncode:raise ValueError(output.stderr.decode('utf8','replace')[-480:])
    result=json.loads((sub/'passage_results.json').read_bytes())
    if (result['mesh_sha256']!=state[phase]['mesh']['file_sha256'] or
        [v['feature_id'] for v in result['holes']]!=[v['feature_id'] for v in holes+galleries]):
        raise ValueError('贯通检查与本批网格或孔位不一致')
    if galleries:
        verified=result['holes'][len(holes):]
        for p,g in zip(verified,galleries,strict=True):
            p['checked_mm']=g['exit_mm']
        state.setdefault('gallery_check',{})[phase]=verified
        if not all(p['passed']for p in verified):raise ValueError('纵向深孔存在残芯或孔径不足')
    return result['holes'][:len(holes)]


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

