"""Repeated NX mesh comparisons must preserve the identity and sign of each sampled point."""
import sys
from pathlib import Path
from copy import deepcopy
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import WorkbenchP4Audit as audit

def samples():
    probes={'7':[[1,2,3,0,0,1],[2,2,3,0,0,1]],'9':[[5,2,3,0,0,1]]}
    base=dict(offset_mm=.2,face_count=2,sample_count=3,stock=1,missing=1,
              faces={'7':dict(count=2,missing=[0],stock=[1]),'9':dict(count=1,missing=[],stock=[])})
    return probes,base,deepcopy(base)

def test_detect_relocated_probes_and_retain_source():
    probes,initial,other=samples()
    assert audit.probe_delta(initial,other,probes)==dict(stock=(0,0),missing=(0,0))
    other['faces']['7']['missing']=[]
    other['faces']['9']['missing']=[0]
    other['faces']['7']['stock']=[0]
    snapshot=deepcopy(other)
    assert audit.probe_delta(initial,other,probes)==dict(stock=(1,1),missing=(1,1))
    assert other==snapshot and initial==samples()[1]

def test_reduction_and_growth_have_independent_signs():
    probes,initial,other=samples()
    other['faces']['9']['stock']=[0]
    other['stock']+=1
    other['faces']['7']['missing']=[]
    other['missing']=0
    assert audit.probe_delta(initial,other,probes)==dict(stock=(1,0),missing=(0,1))

@pytest.mark.parametrize('field,invalid',[
    ('offset_mm',.2001),('offset_mm',float('nan')),('face_count',3),
    ('sample_count',2),('faces',{}),('missing',0),('stock',0)])
def test_reject_malformed_totals(field,invalid):
    probes,initial,other=samples()
    other[field]=invalid
    with pytest.raises(ValueError):audit.probe_delta(initial,other,probes)

@pytest.mark.parametrize('invalid',[[1,1],[-1],[2],[False],[0.0],['1']])
def test_reject_ambiguous_indices(invalid):
    probes,initial,other=samples()
    other['faces']['7']['missing']=invalid
    other['missing']=len(invalid)
    with pytest.raises(ValueError):audit.probe_delta(initial,other,probes)

def test_refuse_to_ignore_an_unsampled_face():
    probes,initial,other=samples()
    probes['9']=[]
    for value in (initial,other):
        value['sample_count']-=1
        value['faces']['9']['count']=0
    with pytest.raises(ValueError):audit.probe_delta(initial,other,probes)

def _rear(tmp_path,monkeypatch):
    import json
    import WorkbenchRecut as recut
    base=tmp_path/'original'
    base.mkdir()
    mesh=base/'final_ipw.json'
    mesh.write_bytes(b'{}')
    probes,a,b=samples()
    a.update(offset_mm=.18,mesh_sha256=audit.sha(mesh),quality_pass=False,
             boundary_or_nonmanifold_edges=0,triangles=55,method='test')
    b=dict(deepcopy(a),offset_mm=recut.FINE)
    (base/'comparison.json').write_text(json.dumps(a),'utf8')
    (base/'fine.json').write_text(json.dumps(b),'utf8')
    return probes,a,b


def test_rim_tracks_both_offsets_without_dropping_moved_errors(tmp_path,monkeypatch):
    probes,a,b=_rear(tmp_path,monkeypatch)
    assert audit.rim_scan(tmp_path,'original',a,probes)==b
    alt=deepcopy(b)
    alt['faces']['9']['missing']=[0]
    alt['faces']['7']['missing']=[]
    assert '疑似缺料新增 1 点、减少 1 点' in audit.rim_note(b,alt,probes)


@pytest.mark.parametrize('key,bad',[
    ('triangles',42),('method','unbound'),('quality_pass',True),
    ('sample_count',1),('missing',0),('offset_mm',.18),
    ('mesh_sha256','changed'),('boundary_or_nonmanifold_edges',1),('faces',{})])
def test_rim_rejects_unbound_or_incomplete_fine_results(tmp_path,monkeypatch,key,bad):
    import json
    probes,a,b=_rear(tmp_path,monkeypatch)
    b[key]=bad
    (tmp_path/'original/fine.json').write_text(json.dumps(b),'utf8')
    with pytest.raises(ValueError):audit.rim_scan(tmp_path,'original',a,probes)


def test_rim_mesh_must_be_the_current_native_export(tmp_path,monkeypatch):
    probes,a,b=_rear(tmp_path,monkeypatch)
    (tmp_path/'original/final_ipw.json').write_bytes(b'changed')
    with pytest.raises(ValueError):audit.rim_scan(tmp_path,'original',a,probes)


def test_rear_requires_isolated_hole_plan_not_a_prebore_name_alone(monkeypatch):
    import WorkbenchCsvPilot as pilot
    import WorkbenchCsvBores as bores
    h=next(iter(pilot.REAR))
    row=dict(kind='countersunk_through_bore',state='csv',source={'sha256':h})
    setup=dict(prebore=dict(name=pilot.MARKER),resources=dict(hole={'sha256':h}))
    plan=dict(workbench_binding=setup,process_lookup=dict(items=[row,dict(kind='exterior')]))
    monkeypatch.setattr(bores,'independent',lambda p:False)
    assert not pilot.rim_probes(plan)
    monkeypatch.setattr(bores,'independent',lambda p:True)
    assert pilot.rim_probes(plan)
    setup['prebore']['name']='fake'
    assert not pilot.rim_probes(plan)
    setup['prebore']['name']=pilot.MARKER
    row['kind']='stepped_through_bore'
    assert not pilot.rim_probes(plan)


@pytest.mark.parametrize('nx_failure',[False,True])
def test_rear_never_silently_loses_coarse_samples_on_fine_containment_failure(nx_failure):
    import WorkbenchP4 as p4
    from types import SimpleNamespace as NS
    class NxError(Exception):pass
    def check(x,tag):
        if tag==1:return 1
        if abs(x[2])<.1:
            if nx_failure:raise NxError()
            return 3
        return 2 if x[2]>0 else 1
    model=NS(AskFaceUvMinmax=lambda tag:(0,1,0,1),AskPointContainment=check,
             AskFaceProps=lambda tag,uv:([0.,0.,0.],None,None,None,None,[0.,0.,1.]))
    nx=NS(NXException=NxError,UF=NS(UFSession=NS(GetUFSession=lambda:NS(Modeling=model))))
    ctx=dict(faces={1:object()},body=NS(Tag=2),rim_probe=True,planar_probe=True)
    with pytest.raises(ValueError,match='预钻孔口细档测点'):p4.sample(None,nx,ctx)
    ctx['rim_probe']=False
    assert p4.sample(None,nx,ctx)=={'1':[]}


@pytest.mark.parametrize('key',['file_sha256','triangle_sha256'])
def test_identical_native_ipw_does_not_count_twice(key):
    import WorkbenchRecut as recut
    a = dict(mesh=dict(triangle_sha256='A'*64, file_sha256='1'*64))
    b = dict(mesh=dict(triangle_sha256='B'*64, file_sha256='2'*64))
    recut.require_distinct(dict(repeat=a, refined=b))
    for value in (None, '', 'X'*64, a['mesh'][key].lower()):
        b['mesh'][key] = value
        with pytest.raises(ValueError, match='无法区分'):
            recut.require_distinct(dict(repeat=a, refined=b))
