"""Regression for ledge access, remounts and direct input IPW."""
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import pytest

project=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(project/'src'),str(project/'runtime/xc')]
import xc_nx_classification as classify
import WorkbenchIndexed as ix
import WorkbenchIndexedEntry as entry
import WorkbenchWeb as web


def fixture():
    def plane(normal, bounds):
        return dict(uf_type=22,normal=list(normal),bounds=bounds)
    body=SimpleNamespace(a=dict(bounds=[12,40,57,27,85,100]),invalid=set(),
        faces={1:plane((-1,0,0),[20,49,57,20,78,94]),
               2:plane((1,0,0),[27,42,57,27,83,100]),
               3:plane((0,0,-1),[12,40,94,27,85,94])},
        adj={1:{51:3},2:{52:3}},edges={k:dict(linear=True) for k in (51,52)})
    def end(n,a,b,x,y):
        return ({9},dict(access_axis=[n,0,0],entry_face_tag=a,exit_face_tag=b,bottom_face_tags=[],
              entry_center_mm=[x,63,76],end_center_mm=[y,63,76],depth_mm=7.,nx_envelope_mm=7.,diameter_mm=6.))
    return body,[end(1,2,1,27,20),end(-1,1,2,20,27)]


def test_only_real_observation_and_merged_direction_invariant():
    b,opts=fixture()
    for pairs in (opts,opts[::-1]):
        assert classify._ledge_access(b,pairs) is opts[1][1]
    assert classify._ledge_access(b,opts[:1]) is None
    assert classify._ledge_access(b,opts+opts[:1]) is None


@pytest.mark.parametrize('key,val',[('access_axis',[-.9,.1,0]),('bottom_face_tags',[2]),
    ('entry_face_tag',85),('end_center_mm',[27,63,75]),('diameter_mm',5.9),('depth_mm',7.2),('nx_envelope_mm',8.)])
def test_mismatched_opposite_proof_no_reverse(key,val):
    b,opts=fixture()
    opts[1][1][key]=val
    assert classify._ledge_access(b,opts) is None


def test_ledge_is_shared_and_rear_is_unique():
    b,opts=fixture()
    b.faces[4]=b.faces[2]
    assert classify._ledge_access(b,opts) is None
    b.faces.pop(4)
    b.edges[52]['linear']=False
    assert classify._ledge_access(b,opts) is None
    b.edges[52]['linear']=True
    b.faces[3]['bounds'][0]=12.1
    assert classify._ledge_access(b,opts) is None
    b.faces[3]['bounds'][0]=12
    b.invalid.add(2)
    assert classify._ledge_access(b,opts) is None


@pytest.mark.parametrize('axis',[(0,1,0),(0,-1,0),(1,0,0),(-1,0,0)])
@pytest.mark.parametrize('machine',['3','4A','4B','4C','5'])
def test_shoulder_order_even_when_returning_to_original_support(axis,machine):
    x,y,_=axis
    root=(abs(y),abs(x),0)
    job=dict(side_axis=axis,rear_axis=tuple(-v for v in axis),
             roots=[dict(axis=tuple(-v for v in root)),dict(axis=root)])
    axes=web.axes(job)
    ctx=dict(machine=machine,allow_flip=True)
    frames=ix.placements(ctx,axes,ordered=True)
    assert [f['axis'] for f in frames]==axes
    if machine=='5':stations=[1]*5
    elif machine in ('3','4C'):stations=[1,2,3,4,5]
    elif (machine=='4A')==bool(y):stations=[1,1,1,2,3]
    else:
        stations=[1,2,3,4,4]
        assert frames[0]['support']==frames[-1]['support']==ix.Z
    assert [f['station']for f in frames]==stations
    assert (ix.placements(dict(ctx,allow_flip=False),axes,ordered=True) is not None)==(machine=='5')
    assert ix.placements(ctx,json.loads(json.dumps(axes)),ordered=True)==frames


def test_clearance_uses_part_space_and_checks_disk_not_just_vertices():
    frame=(-11,60,10,1,0,0,0,0,-1)
    bounds=(-20,14,-63,-2,106,10)
    def level(y):
        return [[-20,y,-20],[-2,y,-20],[-17,y,4]]
    def clear(tri):
        return entry._mesh_gap(tri, frame, (-5.6321,-16.9491,31.45), 3., bounds)
    assert clear([level(29.)])==pytest.approx(.447)
    # No vertex lies near the axis. The triangle crosses the expanded tip.
    for y in (28.70,28.1,float('nan'),110):
        with pytest.raises(ValueError):clear([level(29),level(y)])
    with pytest.raises(ValueError):clear([])
    with pytest.raises(ValueError):clear([[[-5,30,1],[-6,30,1],[-6,30,2]]])
    with pytest.raises(ValueError):clear([level(30),[[-13.622,28,0],[-13.621,28,-7],[-13.622,28,-9]]])


def test_only_valid_input_ipw_counts_in_report():
    import jsonschema
    root=Path(__file__).resolve().parents[1]/'schemas'
    sample=json.loads((root/'xc_stations.ipw.example.json').read_bytes())
    schema=json.loads((root/'xc_stations.schema.json').read_bytes())
    jsonschema.validate(sample,schema)
    assert '输入 IPW 另核 1 次' in entry.html(sample)
    mesh=next(r['input_ipw'] for r in sample['indexed_entry'] if 'input_ipw' in r)
    mesh['min_gap_mm']=entry.AXIAL_MARGIN
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(sample,schema)

@pytest.mark.parametrize('thread_hint', ['none','native','binding'])
def test_select_real_opposite_record_never_overwrite_thread_direction(monkeypatch,thread_hint):
    body,opts=fixture()
    body.faces[9]=dict(uf_type=16,tag=9)
    scans={i:dict(status='ok',restored=True,direction=d['access_axis'],
                  features=[dict(face_tags=[9],observations=[dict(mode='Parametric',
                    type='STEP1HOLE_THREAD' if thread_hint=='native' else 'STEP1HOLE')])])
           for i,(_,d) in enumerate(opts)}
    obs=dict(other_directions=scans,face_inventory={},threads=[dict(face_tag=9)] if thread_hint=='binding' else [])
    monkeypatch.setattr(classify,'_axis_evidence',
                        lambda b,f,g,ax:next(d for _,d in opts if d['access_axis']==ax))
    items=[dict(face_tags=[9],role='hole',kind='unknown_bore',rows=[],descriptor={})]
    classify._uncovered_bores(body,obs,items,{'hole':[]})
    desc=items[0]['descriptor']
    assert len(items)==1 and items[0]['execution_ready'] is False
    assert desc['observed_axes']==[[-1,0,0],[1,0,0]]
    assert desc==opts[int(thread_hint=='none')][1]


def test_ipw_requires_bound_preceding_step_and_both_scans(tmp_path,monkeypatch):
    import WorkbenchCutWitness as witness
    import WorkbenchRecut as recut
    direct=tmp_path/'cut_ipw'/'2'
    direct.mkdir(parents=True)
    def store(path,data):
        path.write_text(json.dumps(data),'utf8')
        return witness.digest(path)
    mesh=dict(source='NX_native_toolpath_IPW',units='mm',triangles=[[[0,0,0],[1,0,0],[1,1,0]]])
    value=store(direct/'final_ipw.json',mesh)
    step=dict(after=2,mesh_sha256=value,triangles=1,volume_mm3=1.)
    scan=dict(triangles=1,missing=0,boundary_or_nonmanifold_edges=0,mesh_sha256=value,sample_count=20)
    step['primary_sha256']=store(direct/'comparison.json',dict(scan,offset_mm=.18))
    step['fine_sha256']=store(direct/'fine.json',dict(scan,offset_mm=.06))
    ev=dict(name='ROOT_YMAX',gouge=dict(tag=129),axis=(0,1,0),retained=True)
    run=dict(profile=dict(ipw=dict(chordal_tolerance_mm=.0008)),operations=[{},{},dict(tag=129)])
    monkeypatch.setattr(recut,'valid',lambda x:x==ev)
    monkeypatch.setattr(witness,'source',lambda f,s:run)
    stepdata=dict(samples_sha256=store(tmp_path/'samples.json',{}),checkpoints=[dict(after=0),step,dict(after=3)])
    state=dict(operations=['ROUGH_SIDE','FINISH_SIDE',ev['name']],stock_steps=stepdata,
               final_verification='cleanup',auxiliary=[ev],multiside=dict(web=True),
               cleanup=dict(motion=dict(operations={ev['name']:dict(clear=True,axis=[0,1,0])})))
    assert entry._input_stock(tmp_path,state,ev)[1]==dict(after=2,mesh_sha256=value)
    for target,key,bad in [(run['operations'][2],'tag',1),(step,'after',1),
                           (step,'fine_sha256','?'),(step,'mesh_sha256','?'),
                           (stepdata,'samples_sha256','?'),(step,'triangles',2),
                           (run['profile']['ipw'],'chordal_tolerance_mm',.05)]:
        old=target[key]
        target[key]=bad
        with pytest.raises(ValueError):entry._input_stock(tmp_path,state,ev)
        target[key]=old
    step['fine_sha256']=store(direct/'fine.json',dict(scan,offset_mm=.06,boundary_or_nonmanifold_edges=1))
    with pytest.raises(ValueError):entry._input_stock(tmp_path,state,ev)
