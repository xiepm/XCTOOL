"""R9. Offline re-selection, archived candidate and independent planner checks.

All STEP fixtures are temporary OCCT solids. CSV rows are synthetic parser
inputs, never machining instructions or evidence from a native CAM session.
"""
from copy import deepcopy
import hashlib
import pytest

import complex_cam as cc
import xc_feature_coverage as fc
import xc_hole_strategy as strategy
import xc_nx_classification as classify
import xc_template_match as tm
from test_lane03_rotation import originals, candidate, moved, placement, snapshot
from test_lane03_segments import REF, table


@pytest.fixture(scope='module')
def plain():
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2,gp_Dir,gp_Pnt
    solid=BRepPrimAPI_MakeBox(gp_Pnt(-10,-10,0),gp_Pnt(10,10,12)).Shape()
    for x in (-5.,5.):
        axis=gp_Ax2(gp_Pnt(x,0,-1),gp_Dir(0,0,1))
        cut=BRepAlgoAPI_Cut(solid,BRepPrimAPI_MakeCylinder(axis,2.5,14.).Shape())
        assert cut.IsDone()
        solid=cut.Shape()
    return moved(solid,placement('spun'))


def analysis(solid):
    a=snapshot(solid)
    a.update(geometry_supported=True,uncovered_features=[],
             size=[hi-lo for hi,lo in zip(a['bounds'][3:],a['bounds'][:3])])
    for face in a['faces']:face.update(color=0,attributes={},attributes_complete=True)
    return a


def graph_for(a):
    rows=[dict(id='H_%03d'%i,hole_index=i,kind=h['kind']+'_bore',hole=deepcopy(h),
               seed_face_tags=list(h['face_tags']),depth_mm=h['depth'],
               width_mm=min(s['diameter'] for s in h['segments'])) for i,h in enumerate(a['holes'],1)]
    return dict(features=rows,extensions=dict(horizontal_regions=[]))


@pytest.fixture
def csv_ref(tmp_path):
    path=tmp_path/'diagnostic.csv'
    lines=['version=4','[MSHOLE],diagnostic,11','5,5,0,20,0,,','#'+','.join(strategy.HEADER22),
           ','.join(['control','template','operation','1','1']+['']*17)]
    raw=('\r\n'.join(lines)+'\r\n').encode('gb18030')
    path.write_bytes(raw)
    return dict(path=str(path),sha256=hashlib.sha256(raw).hexdigest())


def lookup(a,g,ref):
    frozen=deepcopy((a,g))
    items,_,matches=tm.evaluate(a,g,dict(hole=ref),{})
    assert (a,g)==frozen
    return items,matches


def manual(a):
    # Test-only dimensions to exercise the existing D5 synthetic controls.
    # No tool library, stock inference or native call is involved.
    intent=dict(operations=['holes'],execute=False,tool_diameter=3.,stepover=1.)
    frozen=deepcopy(a)
    plan=cc._plan_manual(None,intent,_analysis=a)
    assert a==frozen and plan['ok'] and plan['config']['execute'] is False,plan.get('errors')
    return plan


def test_independent_controls_with_matching_diameters_keep_distinct_identity(plain,csv_ref):
    a=analysis(plain)
    assert len(a['holes'])==2
    g=graph_for(a)
    items,hm=lookup(a,g,csv_ref)
    assert [it['status'] for it in items]==['matched','matched'],hm
    assert [hm[it['feature_id']]['feature']['source']['hole_index'] for it in items]==[1,2]
    assert [it['face_tags'] for it in items]==[h['face_tags'] for h in a['holes']]
    assert len(manual(a)['operations'])==2


@pytest.mark.parametrize('kind',['coaxial','reverse'])
def test_real_multistage_control_stays_out_of_the_independent_single_plan(originals,kind):
    a=analysis(moved(originals[kind],placement('translated')))
    plan=manual(a)
    assert not plan['operations']
    assert any(row.get('reason')=='ONLY_SINGLE_OR_TWO_STEP_BORES_ENABLED' for row in plan['unsupported'])


@pytest.mark.parametrize('fault',['wrong_index','duplicate_index','stale_seed','wrong_center','wrong_axis',
                                  'non_integer_index','bool_index',
                                  'reverse_direction','wrong_depth','reversed_ends','missing_index_owner'])
def test_invalid_single_selection_cannot_open_a_table(plain,csv_ref,monkeypatch,fault):
    a=analysis(plain)
    g=graph_for(a)
    f,g2=g['features']
    if fault=='wrong_index':f['hole_index'],g2['hole_index']=2,1
    if fault=='duplicate_index':f['hole_index']=2
    if fault=='stale_seed':f['seed_face_tags']=list(g2['seed_face_tags'])
    if fault=='wrong_center':f['hole']['center'][0]+=.3
    if fault=='wrong_depth':f['hole']['segments'][0]['depth']+=.1
    if fault=='reversed_ends':f['hole']['entry_face_tags']=list(f['hole']['exit_face_tags'])
    if fault=='missing_index_owner':f['hole_index']=3
    if fault=='non_integer_index':f['hole_index']='1'
    if fault=='bool_index':f['hole_index']=True
    if fault=='wrong_axis':f['hole']['segments'][0]['direction']=[1,0,0]
    if fault=='reverse_direction':f['hole']['segments'][0]['access_axis']=[0,0,-1]
    seen=[]
    original=tm.holes.feature_from_analysis
    def read(current,index):
        seen.append(index)
        return original(current,index)
    monkeypatch.setattr(tm.holes,'feature_from_analysis',read)
    items,matches=lookup(a,g,csv_ref)
    # A stale seed here makes two features claim the second wall. Hold both.
    invalid={'H_001','H_002'} if fault in ('wrong_index','duplicate_index','stale_seed') else {'H_001'}
    assert seen==([] if len(invalid)==2 else [2])
    for it in items:
        key=it['feature_id']
        if key in invalid:
            assert it['execution_ready'] is False and not it['rows'] and fc.recorded_axial_issue(it)
            assert matches[key]['errors']==it['errors']
        else:assert it['rows']
    assert fc.segment_issues(a,items,{})==invalid
    native=dict(regions=[],face_inventory=dict(unexplained=[],other_direction_only=[]))
    layer=dict(items=[dict(feature_id=it['feature_id'],entity='round_hole') for it in items])
    classify.refine(a,items,native,layer,tm)
    assert set(layer['geometry_review']['unresolved_ids'])==invalid


@pytest.mark.parametrize('fault',['axis','sense','entry','fragment','owner','reverse','index','different_file',
                                  'missing_segments','missing_tags','extra_wall'])
def test_reselected_prior_rows_are_revalidated(plain,csv_ref,fault):
    a=analysis(plain)
    items,_=lookup(a,graph_for(a),csv_ref)
    it,other=items
    assert it['rows'] and other['rows']
    h=a['holes'][0]
    f,=[f for f in a['faces'] if f['tag']==h['face_tags'][0]]
    if fault=='axis':f['direction']=[1,0,0]
    if fault=='sense':f['sense']=1
    if fault=='entry':h['entry_face_tags']=list(h['exit_face_tags'])
    if fault=='fragment':h['segments'].append(deepcopy(h['segments'][0]))
    if fault=='owner':a['holes'].append(deepcopy(h))
    if fault=='reverse':h['top_down_diameters_nonincreasing']=False
    if fault=='index':a['holes'].reverse()
    if fault=='different_file':csv_ref['sha256']='f'*64
    if fault=='missing_segments':del it['descriptor']['axial_segments']
    if fault=='missing_tags':it['face_tags']=[]
    if fault=='extra_wall':it['face_tags'].extend(other['face_tags'])
    frozen=deepcopy(a)
    tm.resolve_native_holes(items,csv_ref,a,{})
    assert a==frozen and not it['rows'] and it['execution_ready'] is False
    if fault in ('index','different_file','extra_wall'):assert not other['rows']
    else:assert other['rows']


@pytest.mark.parametrize('fault',['path','sha256'])
def test_reselected_three_stage_table_requires_fresh_evaluation(originals,monkeypatch,fault):
    a=analysis(moved(originals['coaxial'],placement('translated')))
    p,it=candidate(a)
    calls=[]
    def read(path,**kwargs):
        calls.append(path)
        return table()
    monkeypatch.setattr(tm.holes,'load_hole_table',read)
    tm.resolve_native_holes([it],REF,a,p['nx_feature_recognition'])
    assert len(it['rows'])==3 and calls==[REF['path']]
    changed=dict(REF)
    changed[fault]='new-source.csv' if fault=='path' else 'f'*64
    tm.resolve_native_holes([it],changed,a,p['nx_feature_recognition'])
    assert not it['rows'] and not it.get('dimension_options') and not it['execution_ready']
    assert it['source']==REF and calls==[REF['path']]


@pytest.mark.parametrize('prior',[[],['AXIAL_CENTER_CONFLICT']])
def test_graph_mapping_hold_cannot_disappear_when_an_old_preview_is_cleared(originals,monkeypatch,prior):
    a=analysis(moved(originals['coaxial'],placement('translated')))
    p,it=candidate(a)
    monkeypatch.setattr(tm.holes,'load_hole_table',lambda *args,**kwargs:table())
    tm.resolve_native_holes([it],REF,a,p['nx_feature_recognition'])
    assert len(it['rows'])==3
    it['errors'].extend([*prior,'AXIAL_MAPPING_CONFLICT'])
    monkeypatch.setattr(tm.holes,'load_hole_table',lambda *args,**kwargs:pytest.fail('unresolved mapping read'))
    tm.resolve_native_holes([it],REF,a,p['nx_feature_recognition'])
    assert not it['rows'] and 'AXIAL_MAPPING_CONFLICT' in it['errors']


def test_fixing_the_axis_alone_cannot_recover_a_lost_graph_index(monkeypatch):
    from test_lane03_preflight import graph,fbm
    from test_lane03_segments import axial
    p,_=axial()
    a=p['analysis']
    g=graph(p)
    g['features'][0]['hole_index']=2
    changed=deepcopy(a)
    changed['faces'][0]['direction']=[0.,1.,0.]
    items,_=lookup(changed,g,REF)
    native=fbm.link(p['nx_feature_recognition'],items)
    monkeypatch.setattr(tm.holes,'load_hole_table',lambda *args,**kwargs:pytest.fail('missing index reached table'))
    tm.resolve_native_holes(items,REF,a,native)
    assert not items[0]['rows'] and 'AXIAL_MAPPING_CONFLICT' in items[0]['errors']


def test_unknown_singleton_keeps_evidence_and_cannot_claim_an_active_row(plain,csv_ref):
    a=analysis(plain)
    a['holes'][0].update(through=False,kind='unknown',termination='unknown',entry_face_tags=[])
    items,matches=lookup(a,graph_for(a),csv_ref)
    unknown,valid=items
    assert unknown['kind']=='unknown_bore' and unknown['face_tags']==a['holes'][0]['face_tags']
    assert unknown['errors'] and unknown['errors']==matches['H_001']['errors'] and not unknown['rows']
    assert valid['rows'] and valid['status']=='matched'


@pytest.mark.parametrize('kind',['unknown_bore','stepped_unknown_bore'])
@pytest.mark.parametrize('stale_options',[False,True])
def test_unknown_selection_cannot_inherit_prior_classification_or_rows(plain,csv_ref,kind,stale_options):
    a=analysis(plain)
    items,_=lookup(a,graph_for(a),csv_ref)
    it,valid=items
    it['kind']=kind
    it['errors']=['unverified opening']
    if stale_options:it['dimension_options']=[dict(name='prior')]
    raw=deepcopy((a,it['face_tags']))
    layer=dict(items=[dict(feature_id=i['feature_id'],entity='round_hole') for i in items])
    native=dict(regions=[],face_inventory=dict(unexplained=[],other_direction_only=[]))
    classify.refine(a,items,native,layer,tm)
    assert layer['geometry_review']['unresolved_ids']==[it['feature_id']]
    assert layer['items'][0]['entity'] is None
    tm.resolve_native_holes(items,csv_ref,a,native)
    assert not it['rows'] and it['execution_ready'] is False and 'unverified opening' in it['errors']
    assert valid['rows'] and raw==(a,it['face_tags'])


def test_stale_unknown_graph_label_never_invokes_table_for_the_held_hole(plain,csv_ref):
    a=analysis(plain)
    g=graph_for(a)
    g['features'][0]['kind']='unknown_bore'
    items,matches=lookup(a,g,csv_ref)
    assert not matches['H_001']['rows'] and 'AXIAL_MAPPING_CONFLICT' in items[0]['errors']
    assert items[1]['rows']


@pytest.mark.parametrize('with_body',[False,True])
@pytest.mark.parametrize('fault',['wrong_face','wrong_segment','unbound_segment'])
def test_reselection_rejects_crossed_row_and_wall_pointers(plain,csv_ref,with_body,fault):
    a=analysis(plain)
    items,_=lookup(a,graph_for(a),csv_ref)
    if fault!='unbound_segment':tm.resolve_native_holes(items,csv_ref,a,{})
    it,valid=items
    row,=it['rows']
    if fault=='wrong_face':row['segment_face_tag']=valid['face_tags'][0]
    else:row['hole_segment']='2'
    assert fc.segment_issues(a,items,{})=={it['feature_id']}
    if with_body:tm.resolve_native_holes(items,csv_ref,a,{})
    else:tm.resolve_native_holes(items,csv_ref)
    assert not it['rows'] and it['execution_ready'] is False and valid['rows']


def test_unknown_two_stage_graph_stops_before_the_normalizer(monkeypatch):
    from test_lane03_preflight import two_stage
    a,g=two_stage()
    g['features'][0]['kind']='stepped_unknown_bore'
    monkeypatch.setattr(tm.holes,'feature_from_analysis',lambda *_:pytest.fail('unknown graph reused the two-stage index'))
    items,_=lookup(a,g,REF)
    it,=items
    assert it['kind']=='stepped_unknown_bore' and not it['rows'] and 'AXIAL_MAPPING_CONFLICT' in it['errors']


@pytest.mark.parametrize('fault',['end_labels','reversed_plane','kind','wrong_face','wrong_segment'])
def test_two_stage_reselection_rechecks_both_walls_and_end_planes(tmp_path,fault):
    from test_lane03_preflight import two_stage
    a,g=two_stage()
    path=tmp_path/'two.csv'
    lines=['version=4','[MSHOLE],pair,13','12,12,2,2,0,,','8,8,10,12,0,,','#'+','.join(strategy.HEADER22)]
    lines.extend(','.join(['control','template','operation','1',str(i)]+['']*17) for i in (1,2))
    raw=('\r\n'.join(lines)+'\r\n').encode('gb18030')
    path.write_bytes(raw)
    ref=dict(path=str(path),sha256=hashlib.sha256(raw).hexdigest())
    items,hm=lookup(a,g,ref)
    it,=items
    tm.resolve_native_holes(items,ref,a,{})
    assert [r['segment_face_tag'] for r in it['rows']]==[1,2],(it,hm)
    h,=a['holes']
    if fault=='end_labels':h['entry_face_tags'],h['exit_face_tags']=h['exit_face_tags'],h['entry_face_tags']
    if fault=='reversed_plane':next(f for f in a['faces'] if f['tag']==5)['normal']=[0.,0.,-1.]
    if fault=='kind':h['kind']='stepped_unknown'
    if fault=='wrong_face':it['rows'][0]['segment_face_tag']=2
    if fault=='wrong_segment':it['rows'][1]['hole_segment']='3'
    assert fc.segment_issues(a,items,{})=={'whole'}
    tm.resolve_native_holes(items,ref,a,{})
    assert not it['rows'] and it['execution_ready'] is False and fc.recorded_axial_issue(it)


def test_separate_rim_core_candidate_never_binds_a_straight_through_row(plain,csv_ref):
    # The existing workbench adapter retains two extra lip faces and no CSV
    # rows. Its cylinder length is not the whole stock thickness.
    from WorkbenchRimBoreTests import part,bores
    p=part()
    bores.capture(p)
    items=p['template_matches']
    rim,=items
    assert rim['kind']=='through_bore' and rim['descriptor']['rim_face_tags'] and not rim['rows']
    assert not fc.segment_issues(p['analysis'],items,p['nx_feature_recognition'])
    a=analysis(plain)
    verified,_=lookup(a,graph_for(a),csv_ref)
    rim.update(source=csv_ref,rows=verified[0]['rows'])
    tm.resolve_native_holes(items,csv_ref,p['analysis'],p['nx_feature_recognition'])
    assert not rim['rows'] and rim.get('execution_ready') is False


def test_fresh_evaluation_after_new_source_rebinds_only_verified_rows(plain,csv_ref,tmp_path):
    a=analysis(plain)
    g=graph_for(a)
    items,_=lookup(a,g,csv_ref)
    raw=(tmp_path/'diagnostic.csv').read_bytes().replace(b'control,',b'second,')
    path=tmp_path/'second.csv'
    path.write_bytes(raw)
    changed=dict(path=str(path),sha256=hashlib.sha256(raw).hexdigest())
    tm.resolve_native_holes(items,changed,a,{})
    assert all(not it['rows'] and it['source']==csv_ref and 'HOLE_SOURCE_RESELECT_REQUIRED' in it['errors']
               for it in items)
    refreshed,_=lookup(a,g,changed)
    tm.resolve_native_holes(refreshed,changed,a,{})
    for it in refreshed:
        row,=it['rows']
        assert row['name']=='second' and it['source']==changed
        assert row['segment_face_tag']==it['face_tags'][0]
