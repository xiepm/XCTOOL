"""Round 6. Verify the read boundary and replay only small, pinned plan snapshots."""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import math
import os

import pytest

import WorkbenchFeatureMap as fmap
import xc_feature_coverage as fc
import xc_multiview as mv
import xc_nx_classification as classify
import xc_nx_features as fbm
import xc_template_match as tm
from xc_nx_regions import Body
from test_lane03_segments import REF, axial, table, prepare_bores, read_bore


@pytest.fixture
def reads(monkeypatch):
    calls=[]
    def load(path,*,expected_sha256,interpretation_units):
        assert (path,expected_sha256,interpretation_units)==(REF['path'],REF['sha256'],'mm')
        calls.append(path)
        return table()
    monkeypatch.setattr(tm.holes,'load_hole_table',load)
    return calls


def graph(p):
    h=deepcopy(p['analysis']['holes'][0])
    h['kind']='stepped_through'
    return dict(extensions=dict(horizontal_regions=[]),features=[
        dict(id='whole',kind='stepped_through_bore',hole_index=1,hole=h,
             width_mm=5,depth_mm=12,seed_face_tags=list(h['face_tags']))])


def cross(a):
    wall=a['faces'][1]
    tag=max(f['tag'] for f in a['faces'])+1
    neighbour=dict(deepcopy(wall),direction=[1.,0.,0.],edge_tags=[29],tag=tag)
    wall['edge_tags'].append(29)
    a['faces'].append(neighbour)
    a['edges'].append(dict(tag=29,body_tag=a['body_tag'],face_tags=[2,tag],linear=False,circular=False))


FAULTS=[
    ('tilt','AXIAL_AXIS_CONFLICT'),('eccentric','AXIAL_CENTER_CONFLICT'),
    ('reverse','AXIAL_REVERSE_SHOULDER'),('wrong_normal','AXIAL_REVERSE_SHOULDER'),
    ('cross','AXIAL_INTERSECTION'),('crossing_source','AXIAL_INTERSECTION'),
    ('half_wall','AXIAL_INTERRUPTED_WALL'),('duplicate_source','AXIAL_DUPLICATE_MAPPING'),
    ('overlap_source','AXIAL_DUPLICATE_MAPPING'),('wrong_units','AXIAL_BODY_INCOMPLETE'),
    ('foreign_edge','AXIAL_BODY_INCOMPLETE'),('wrong_span','AXIAL_SEGMENT_CONFLICT')]


def corrupt(a,fault):
    mid=a['faces'][1]
    if fault=='tilt':mid['direction']=[0,1,0]
    if fault=='eccentric':mid['point'][0]=.2
    if fault=='reverse':a['holes'][0]['top_down_diameters_nonincreasing']=False
    if fault=='wrong_normal':a['faces'][3]['normal']=[0,0,-1]
    if fault=='cross':cross(a)
    if fault=='crossing_source':a['holes'][0]['crossing_face_tags']=[99]
    if fault=='half_wall':mid['uv_bounds']=[0.,3.14159,0.,3.]
    if fault=='duplicate_source':a['holes'].append(deepcopy(a['holes'][0]))
    if fault=='overlap_source':a['holes'].append(dict(face_tags=[2]))
    if fault=='wrong_units':a['units']='inch'
    if fault=='foreign_edge':a['edges'][0]['body_tag']=12
    if fault=='wrong_span':mid['bounds'][5]=10.5


@pytest.mark.parametrize('fault,reason',FAULTS)
def test_live_recognition_rejects_before_matcher_and_v4_read(reads,monkeypatch,fault,reason):
    p,_=axial()
    a=p['analysis']
    g=graph(p)
    corrupt(a,fault)
    frozen=deepcopy((a,g))
    monkeypatch.setattr(tm.holes,'feature_from_analysis',lambda *a:pytest.fail('late geometry gate'))
    items,_,matches=tm.evaluate(a,g,dict(hole=REF),{})
    fbm.link(p['nx_feature_recognition'],items)
    tm.resolve_native_holes(items,REF)
    assert not reads and frozen==(a,g)
    assert reason in matches['whole']['errors'] and reason in items[0]['errors']
    assert not items[0].get('dimension_options') and not items[0]['rows']
    assert items[0]['execution_ready'] is False


@pytest.mark.parametrize('fault,reason',FAULTS)
def test_explicit_body_rejects_previously_valid_preview_before_reopening_table(reads,fault,reason):
    p,it=axial()
    a=p['analysis']
    report=p['nx_feature_recognition']
    tm.resolve_native_holes([it],REF,Body(a),report)
    assert reads==[REF['path']] and len(it['rows'])==3
    corrupt(a,fault)
    old=deepcopy((a,report,it['nx_features']))
    tm.resolve_native_holes([it],REF,body=a,report=report)
    assert reads==[REF['path']] and reason in it['errors']
    assert not it['rows'] and not it.get('dimension_options') and not it['execution_ready']
    assert old==(a,report,it['nx_features'])
    assert fc.segment_issues(a,[it],report)=={'whole'}
    assert fmap.build(p)['questions']==['whole']


def test_read_boundary_with_actual_reimported_wall_measurements(tmp_path,reads):
    folder=tmp_path/'round6'
    prepare_bores(folder)
    for name in ('coaxial','eccentric','reverse'):
        p,_=axial()
        a=p['analysis']
        for f,wall in zip(a['faces'],read_bore(folder/(name+'.step'))):
            f.update({k:wall[k] for k in ('point','radius','bounds','sense','direction')})
        items,_,_=tm.evaluate(a,graph(p),dict(hole=REF),{})
        fbm.link(p['nx_feature_recognition'],items)
        reads.clear()
        tm.resolve_native_holes(items,REF)
        assert len(reads)==int(name=='coaxial')
        assert bool(items[0]['rows'])==(name=='coaxial')
        assert items[0]['execution_ready'] is False


def test_checked_entrance_compared_to_linked_position_before_read(reads):
    p,_=axial()
    a=p['analysis']
    items,_,_=tm.evaluate(a,graph(p),dict(hole=REF),{})
    assert items[0]['descriptor']['entry_center_mm']==a['holes'][0]['center']
    nr=p['nx_feature_recognition']
    nr['features'][0]['observations'][0]['parameters']['values']['X_POSITION']=.4
    fbm.link(nr,items)
    tm.resolve_native_holes(items,REF)
    assert not reads and 'AXIAL_CENTER_CONFLICT' in items[0]['errors']


def test_old_signature_keeps_candidate_pending_until_multiview(reads):
    p,it=axial()
    tm.resolve_native_holes([it],REF)
    assert reads==[REF['path']] and 'AXIAL_BODY_PENDING' in it['errors']
    assert it['status']=='dimension_candidate' and it['execution_ready'] is False
    mv.supplement(Body(p['analysis']),p['nx_feature_recognition'],[it],{},None)
    assert 'AXIAL_BODY_PENDING' not in it['errors']
    assert len(it['rows'])==3 and it['execution_ready'] is False
    cross(p['analysis'])
    mv.supplement(Body(p['analysis']),p['nx_feature_recognition'],[it],{},None)
    assert not it['rows'] and 'AXIAL_INTERSECTION' in it['errors']


def test_candidate_marker_does_not_rewrite_original_matches(reads):
    p,_=axial()
    a=p['analysis']
    items,_,original=tm.evaluate(a,graph(p),dict(hole=REF),{})
    saved=deepcopy(original)
    nr=fbm.link(p['nx_feature_recognition'],items)
    tm.resolve_native_holes(items,REF)
    assert original==saved and reads==[REF['path']]
    assert 'AXIAL_BODY_PENDING' in items[0]['errors']
    mv.supplement(Body(a),nr,items,{},None)
    assert original==saved and 'AXIAL_BODY_PENDING' not in items[0]['errors']


@pytest.mark.parametrize('same_key',[False,True])
def test_two_owners_never_race_for_one_bore(reads,same_key):
    p,it=axial()
    copy=deepcopy(it)
    if not same_key:copy['feature_id']='second'
    items=[it,copy]
    tm.resolve_native_holes(items,REF,Body(p['analysis']),p['nx_feature_recognition'])
    assert not reads and all('AXIAL_DUPLICATE_MAPPING' in i['errors'] for i in items)
    assert fc.segment_issues(p['analysis'],items,p['nx_feature_recognition'])=={i['feature_id'] for i in items}


def test_single_stage_claim_on_shared_wall_is_also_held(reads):
    p,it=axial()
    single=dict(role='hole',kind='through_bore',feature_id='fragment',face_tags=[2],
                descriptor=dict(segments=1,seed_face_tags=[2]),status='matched',rows=[dict(hole_segment='1')])
    items=[it,single]
    tm.resolve_native_holes(items,REF,Body(p['analysis']),p['nx_feature_recognition'])
    assert not reads and all('AXIAL_DUPLICATE_MAPPING' in i['errors'] for i in items)
    assert not any(i['rows'] for i in items)
    assert fc.segment_issues(p['analysis'],items,p['nx_feature_recognition'])=={'whole','fragment'}


@pytest.mark.parametrize('fault,expected',[
    ('wrong_axis','AXIAL_AXIS_CONFLICT'),('off_axis','AXIAL_CENTER_CONFLICT'),
    ('duplicates','AXIAL_DUPLICATE_MAPPING'),('conflict','AXIAL_OBSERVATION_CONFLICT')])
def test_raw_native_evidence_also_blocks_table_entry(reads,fault,expected):
    p,it=axial()
    scan=p['nx_feature_recognition']
    raw=scan['features'][0]['observations'][0]['parameters']['values']
    if fault=='wrong_axis':raw['Z_ORIENTATION_D']=1
    if fault=='off_axis':raw['Y_POSITION']=1
    if fault=='duplicates':scan['features'].append(deepcopy(scan['features'][0]))
    if fault=='conflict':scan['features'][0]['link']='conflict'
    tm.resolve_native_holes([it],REF,p['analysis'],scan)
    assert not reads and expected in it['errors'] and not it['rows']


def two_stage():
    p,_=axial()
    a=p['analysis']
    h,=a['holes']
    h.update(kind='stepped_through',face_tags=[1,2],entry_face_tags=[5],exit_face_tags=[6])
    h['segments']=h['segments'][:2]
    h['segments'][1].update(bottom_z=0,depth=10)
    a['faces']=[a['faces'][0],a['faces'][1],a['faces'][3]]
    a['faces'][0]['edge_tags'].append(10)
    a['faces'][1]['bounds']=[-4,-4,0,4,4,10]
    for f in a['faces'][:2]:
        f.update(uv_bounds=[0,math.tau,0,12],attributes={},attributes_complete=True)
    for tag,z,sign,edge in ((5,12,1,10),(6,0,-1,13)):
        a['faces'].append(dict(tag=tag,uf_type=22,normal=[0,0,sign],point=[0,0,z],
                               direction=[0,0,sign],edge_tags=[edge],bounds=[-10,-10,z,10,10,z]))
    a['edges']=[dict(tag=t,body_tag=a['body_tag'],face_tags=[i,j])
                for t,i,j in ((10,1,5),(11,1,4),(12,2,4),(13,2,6))]
    g=graph(p)
    g['features'][0]['width_mm']=8
    return a,g


@pytest.mark.parametrize('fault',[None,'tilt','eccentric','reverse','cross','duplicate_source'])
def test_existing_two_stage_normalizer_only_reaches_matcher_after_preflight(monkeypatch,fault):
    a,g=two_stage()
    if fault:corrupt(a,fault)
    received=[]
    def match(feat,**kwargs):
        received.append([s['diameter_mm'] for s in feat['segments']])
        return dict(status='no_match',rows=[],errors=[],feature=feat)
    monkeypatch.setattr(tm.holes,'match_hole',match)
    items,_,original=tm.evaluate(a,g,dict(hole=REF),{})
    if not fault:
        assert received==[[12,8]],original
        assert items[0]['descriptor']['diameter_mm']==8
        assert items[0]['status']=='no_match'
    else:
        assert not received and dict(FAULTS)[fault] in items[0]['errors']


@pytest.mark.parametrize('name',['faces','edges'])
def test_duplicate_body_inventory_keeps_diagnostic_before_read(reads,name):
    p,it=axial()
    a=p['analysis']
    a[name].append(deepcopy(a[name][0]))
    tm.resolve_native_holes([it],REF,a,p['nx_feature_recognition'])
    assert not reads and 'AXIAL_DUPLICATE_MAPPING' in it['errors']


def test_same_analysis_index_cannot_be_reused_by_a_stale_single_wall(reads,monkeypatch):
    a,g=two_stage()
    other=dict(id='different',kind='through_bore',hole_index=1,width_mm=8,depth_mm=10,
               seed_face_tags=[7],hole=dict(face_tags=[7],segments=[dict(face_tag=7)]))
    g['features'].append(other)
    monkeypatch.setattr(tm.holes,'feature_from_analysis',lambda *a:pytest.fail('duplicate index reached matcher'))
    items,_,hm=tm.evaluate(a,g,dict(hole=REF),{})
    assert set(hm)=={'whole','different'} and not reads
    assert all('AXIAL_DUPLICATE_MAPPING' in it['errors'] for it in items)


@pytest.mark.parametrize('fault',['repeated','wrong_index','wrong_seed','stale_center'])
def test_graph_identity_errors_survive_linking(reads,fault):
    p,_=axial()
    a=p['analysis']
    g=graph(p)
    f=g['features'][0]
    if fault=='repeated':g['features'].append(dict(deepcopy(f),id='other'))
    if fault=='wrong_index':f['hole_index']=2
    if fault=='wrong_seed':f['seed_face_tags'].reverse()
    if fault=='stale_center':f['hole']['center'][1]=.25
    items,_,matches=tm.evaluate(a,g,dict(hole=REF),{})
    fbm.link(p['nx_feature_recognition'],items)
    tm.resolve_native_holes(items,REF)
    assert not reads
    assert fc.segment_issues(a,items,p['nx_feature_recognition'])=={it['feature_id'] for it in items}
    for it in items:
        assert not it['rows'] and not it.get('dimension_options')
        assert any(s.startswith('AXIAL_') for s in matches[it['feature_id']]['errors'])
        assert set(matches[it['feature_id']]['errors'])<=set(it['errors'])
    if fault=='wrong_index':
        tm.resolve_native_holes(items,REF,Body(a),p['nx_feature_recognition'])
        assert not reads and 'AXIAL_MAPPING_CONFLICT' in items[0]['errors']


@pytest.mark.parametrize('part,sha,count,holes,owned',[
    ('J008','5c189891d414d10c77372b3853a41cc4f0c3a2cbf9d01fd915322e630d4d4645',35,29,34),
    ('J027','07dcc1e517595b6f4354ca2ba28fcfa40aa70562a3af23758a4ab6c115098ba0',10,9,9)])
def test_real_receipt_instances_survive_without_table_access(reads,part,sha,count,holes,owned):
    name='XC_LANE03_'+part
    if not os.environ.get(name):pytest.skip('Optional existing local receipt')
    path=Path(os.environ[name])
    assert path.name=='plan.json' and path.stat().st_size<2*1024*1024
    raw=path.read_bytes()
    assert hashlib.sha256(raw).hexdigest()==sha
    p=json.loads(raw)
    a=p['analysis'];nr=p['nx_feature_recognition'];items=p['template_matches']
    before=deepcopy(items)
    assert len(items)==count and sum(it['role']=='hole' for it in items)==holes
    assert all(len(h['segments'])==1 for h in a['holes'])
    assert not tm._hole_inputs(a,p['automatic_features'])[1]
    assert not fc.segment_issues(a,items,nr)
    tm.resolve_native_holes(items,REF,Body(a),nr)
    assert not reads and items==before
    old=p['feature_coverage']
    layer=deepcopy(old)
    classify.refine(a,items,nr,layer,tm)
    assert layer['geometry_review']['classified_records']==old['geometry_review']['classified_records']==count
    assert layer['geometry_review']['unresolved_ids']==old['geometry_review']['unresolved_ids']==[]
    assert [(r['feature_id'],r['entity']) for r in layer['items']]==[
        (r['feature_id'],r['entity']) for r in old['items']]
    current=fmap.build(p)
    saved=p['face_review']['coverage']
    def signature(result):
        return {(r['id'],r['kind'],tuple(sorted(r['face_tags']))) for r in result['records']}
    assert len(current['records'])==owned and signature(current)==signature(saved)
    assert not current['questions'] and current['unassigned']==saved['unassigned']
