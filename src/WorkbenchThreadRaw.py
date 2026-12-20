"""Audit the untouched, ordered facets from NX, independent of any repaired mesh."""
import WorkbenchThreadPlain as mode
from pathlib import Path
import json
from WorkbenchThreadForm import RELIEF_OP,RELIEF_TOOL,RELIEF_FORM,FLAT_WIDTH

INPUTS=('targets.csv','surface.csv','control_grid.csv','boundary.csv','witness.csv','relief_points.csv','section_check.csv',
                 'land.csv','unmodified_grid.csv','form.cls','flank.csv','uniform_after.cls',
                 'prior_reopened.cls','reopened.cls','reopened_check.json','native_check.json')

def settings(outer, primary, plain=False):
    """Preselected replay profiles for the two audited M8 assemblies.

    On PROFILES the adaptive model can introduce seams on the non-threaded
    side walls. Vary chordal tolerance on a fixed NX grid and compare to the
    detailed solid. Never weld, repair or substitute a mesh after a failure.
    """
    if outer:
        # The no-relief trial has a collinear face on the non-threaded
        # lateral wall at .00082 and .00072. Keep both raw scans and validate all triangles.
        needles, chord = (1990, .00078) if primary else (1990, .00074 if plain else .00082)
        return dict(needle_count=needles, model_refinement=False, chordal_tolerance_mm=chord)
    if primary:
        return dict(needle_count=5600, model_refinement=True, chordal_tolerance_mm=.0008)
    if plain:
        return dict(needle_count=7600, model_refinement=False, chordal_tolerance_mm=.00065)
    return dict(needle_count=8000, model_refinement=False, chordal_tolerance_mm=.0004)

def raw_topology(path):
    """Use the exact doubles. No tolerance weld, hole filling or discarded triangles."""
    import numpy as np
    import WorkbenchMeshRepair as mesh, WorkbenchP4Probe as probe
    raw=probe.native_vertices(path).reshape(-1,3,3)
    if not len(raw):raise ValueError('empty raw IPW')
    degenerate=0
    for i in range(0,len(raw),200000):
        t=raw[i:i+200000]
        normals=np.cross(t[:,1]-t[:,0], t[:,2]-t[:,0])
        if not np.isfinite(normals).all():raise ValueError('nonfinite facet')
        degenerate+=int(np.count_nonzero(~np.any(normals,axis=1)))
    ids,bad=mesh.extract(raw)
    size=len(raw)
    del raw
    # Each side of every undirected edge must occur once in each direction.
    a=ids.reshape(-1)
    b=np.roll(ids,-1,axis=1).reshape(-1)
    mask=a<b
    oriented=bool(not np.any(a==b) and np.array_equal(
        np.sort((a[mask]<<32)+b[mask]),np.sort((b[~mask]<<32)+a[~mask])))
    return dict(triangles=size,incidence_errors=len(bad),opposite=oriented,
                zero_area_triangles=degenerate)

def definition(folder=None):
    cutter=mode.cutter(folder) if folder else RELIEF_FORM
    return dict(operation=RELIEF_OP, tool=cutter.identity[1], virtual=True, diameter_mm=2*cutter.tip[0],
                land_mm=FLAT_WIDTH, included_angle_deg=60., profile_sha256=cutter.source_sha256,
                section_mm=[list(p) for p in cutter.points])

def scan(job,folder,probe_name):
    import WorkbenchThreadTrial as tr, WorkbenchThreadRelief as rel, WorkbenchP4Probe as probe
    base=folder/probe_name
    raw=base/'final_ipw.json'
    sha=tr.sha(raw)
    if sha!=tr.obj(base/'material.json')['mesh']['file_sha256']:raise ValueError('wrong raw IPW')
    result=raw_topology(raw)
    result.update(raw_sha256=sha,material_sha256=tr.sha(base/'material.json'))
    for key in ('comparison','fine'):
        dest=base/(key+'.json')
        if probe_name=='ipw_uniform':
            scale=tr.obj(folder/('ipw/'+key+'.json'))['offset_mm']
            q=probe.inspect(raw,job/'samples.json',scale)
            with dest.open('x',encoding='utf8') as f:json.dump(q,f,allow_nan=False)
        else:
            q=tr.obj(dest)
        if q['mesh_sha256']!=sha:raise ValueError('raw IPW scan mismatch')
        result[key]=rel.corrected(job,folder,q,key)
        result[key+'_sha256']=tr.sha(dest)
    return result

def capture(job,folder):
    import WorkbenchThreadTrial as tr
    data=dict(schema='xc_thread_raw/1',production_release=False,cutter=definition(folder),
              part_sha256=tr.sha(mode.cam(folder)),inputs={})
    for name in INPUTS:
        data['inputs'][name]=tr.sha(folder/name)
    for kind in ('ipw','ipw_uniform'):
        data[kind]=scan(job,folder,kind)
    with (folder/'raw_validation.json').open('x',encoding='utf8') as f:json.dump(data,f,indent=2,allow_nan=False)
    return data

def ensure(q, expected, count, offset, faces):
    if not (q['points']==count and q['offset']==offset and q['mesh_sha256']==expected and
            q['irregular']==0 and q['residual']==q['boundary']==q['missing']==[] and faces):
        raise ValueError('原始 IPW 存在异常边、残料、缺料或待核点')

def validate(job,folder,receipt,evidence):
    import WorkbenchThreadTrial as tr, WorkbenchThreadRelief as rel
    d=tr.obj(folder/'raw_validation.json')
    record=tr.obj(job/'stages.json')
    names=record['operations'][:-1]+[RELIEF_OP]
    samples=tr.obj(job/'samples.json')
    count=sum(map(len,samples.values()))
    h=record['cleanup']['motion']['operations'][record['operations'][-1]]['helix']
    if not (d['schema']=='xc_thread_raw/1' and d['production_release'] is False and d['cutter']==definition(folder)
            and set(d['inputs'])==set(INPUTS)
            and evidence['raw_validation_sha256']==tr.sha(folder/'raw_validation.json')
            and d['part_sha256']==receipt['sha256'] and receipt['expected']==names
            and tr.sha(folder/'uniform_after.cls')==receipt['clsf']
            and 'repair_sha256' not in evidence and not (folder/'ipw_repair').exists()):
        raise ValueError('试验刀具、工序或原始记录不一致')
    if not tr.audited_end_conditions(h,folder/'unmodified_grid.csv'):
        raise ValueError('未经核实的试验图样')
    if d['ipw']['raw_sha256']==d['ipw_uniform']['raw_sha256']:
        raise ValueError('两档 IPW 内容完全相同，未获得独立的网格复核')
    for name,digest in d['inputs'].items():
        if Path(name).name!=name or tr.sha(folder/name)!=digest:raise ValueError('试验记录已变化')
    for key in ('native_check.json','reopened_check.json'):
        if not tr.clean_check(tr.obj(folder/key)):raise ValueError('复查刀柄或过切失败')
    for kind in ('ipw','ipw_uniform'):
        rec=d[kind];p=folder/kind
        m=tr.obj(p/'material.json')
        params=settings(h['external'],kind=='ipw',mode.plain(folder))
        cfg=m['profile']['ipw']
        prefs=m['preferences']['native_readback']
        if not (int(prefs['IpwToleranceMode'])==1 and int(prefs['VisualizeAnimationAccuracy'])==0 and
                prefs['VisualizeIpwModelRefinement']==str(params['model_refinement']) and
                float(prefs['VisualizeChordalTolerance'])==params['chordal_tolerance_mm'] and
                all(int(prefs['IpwNeedleCount'+view])==params['needle_count'] for view in ('Fine','Medium','Coarse'))):
            raise ValueError('NX 原生 IPW 精度回读不一致')
        if not (m['status']=='MESH_GENERATED' and m['cache_reset']['paths_unchanged']
                and m['checkpoint_removed'] and m['preferences']['restored']
                and all(cfg[key]==v for key,v in params.items())
                and [op['name'] for op in m['operations']]==names
                and all(op['status']=='GENERATED' for op in m['operations'])
                and rec['material_sha256']==tr.sha(p/'material.json')
                and rec['raw_sha256']==tr.sha(p/'final_ipw.json')==m['mesh']['file_sha256']
                and rec['triangles']==m['mesh']['triangles']>0):
            raise ValueError('两档材料去除或输入工序不一致')
        if rec['zero_area_triangles']:
            raise ValueError('原始网格存在退化三角面')
        if rec['incidence_errors'] or not rec['opposite']:
            raise ValueError('原始网格存在开边、非流形边或方向冲突')
        for key in ('comparison','fine'):
            source=p/(key+'.json')
            q=tr.obj(source)
            if not (tr.sha(source)==rec[key+'_sha256'] and q['triangles']==rec['triangles']
                    and q['mesh_sha256']==rec['raw_sha256'] and q['sample_count']==count and q['faces'].keys()==samples.keys()
                    and rel.corrected(job,folder,q,key)==rec[key]):
                raise ValueError('原有整件测点覆盖或原始回放变化')
            ensure(rec[key],rec['raw_sha256'],count,tr.obj(job/('review/sampling/uniform_after/'+key+'.json'))['offset_mm'],samples)
    return d
