"""Geometry ownership and execution remain independent of machine reachability."""
from copy import deepcopy
import pytest
import WorkbenchFeatureMap as fm
import WorkbenchGeometryPreview as isolate


def plan():
    a=dict(body_tag=100,bounds=[0,0,0,60,20,12],faces=[
        dict(tag=1,uf_type=16),dict(tag=2,uf_type=17),dict(tag=3,uf_type=16),
        dict(tag=4,uf_type=22,bounds=[0,0,12,60,20,12],normal=[0,0,1])])
    scan=dict(status='ok',restored=True,face_inventory=dict(reference_faces=[4]))
    review=dict(body_tag=100,scanned=3,errors=['face 2 <check>'],failed_seeds=[2],
        groups=[dict(seeds=[1],face_tags=[1,2]),dict(seeds=[3],face_tags=[3]),dict(seeds=[4],face_tags=[4])])
    steps=[dict(feature_id='B1',kind='intersecting_cone_bore',role='hole',face_tags=[1,2],
                descriptor=dict(access_axis=[0,0,-1],crossing_face_tags=[3],diameter_mm=4,depth_mm=9,
                                cylinder_length_mm=8,entry_center_mm=[30,10,0])),
           dict(feature_id='B2',kind='interrupted_through_bore',role='hole',face_tags=[3],
                descriptor=dict(observed_axes=[[0,1,0],[0,-1,0]],crossing_face_tags=[1]))]
    return dict(analysis=a,nx_feature_recognition=scan,face_review=review,template_matches=steps,
                feature_coverage=dict(geometry_review=dict(unresolved_ids=[])))


def test_coverage_does_not_create_operations_or_count_a_through_hole_twice():
    p=plan()
    original=deepcopy(p)
    m=fm.build(p)
    assert p==original
    assert m['total_faces']==m['suggested_faces']==4 and m['feature_faces']==3
    assert [v['tag'] for v in m['references']]==[4] and not m['unassigned']
    assert m['recovered_seeds']==[2] and not m['native_review']
    a,b=m['records']
    assert a['intersects']==['B2'] and b['intersects']==['B1']
    assert '理论尖端' in a['description'] and b['direction']=='+Y/-Y'
    p['template_matches'][0]['descriptor'].pop('crossing_face_tags')
    assert all(not r['intersects'] for r in fm.build(p)['records'])


@pytest.mark.parametrize('change',[dict(face_tags=[1,2,3]),dict(seeds=[2]),dict(inconsistent=True),
                                  dict(seeds=[3]),dict(face_tags=[1,2,101])])
def test_recovery_requires_one_consistent_group_from_another_seed(change):
    p=plan()
    p['face_review']['groups'][0].update(change)
    m=fm.build(p)
    assert m['native_review'] and not m['recovered_seeds']


def test_interior_faces_and_unknown_items_are_never_counted_as_exterior():
    p=plan()
    p['analysis']['faces'][-1]['bounds'][2::3]=[8,8]
    p['template_matches'][0]['kind']='unknown_bore'
    m=fm.build(p)
    assert m['unassigned']==[1,2,4] and m['questions']==['B1'] and not m['references']
    p['face_review']['body_tag']=101
    with pytest.raises(ValueError):fm.build(p)


def test_ambiguous_faces_do_not_recover_a_seed():
    p=plan()
    p['template_matches'][1]['face_tags'].append(2)
    m=fm.build(p)
    assert m['shared']==[2] and not m['recovered_seeds'] and m['native_review']


def test_patterns_do_not_interpolate_gaps_or_mix_diameters_and_axes():
    def array(xs):
        return [(dict(id='f'+str(x),kind='bore',direction='+X'),[0.,10.,x],
                 dict(diameter_mm=4.,depth_mm=10.)) for x in xs]
    assert fm.patterns(array([20,0,10]))==[dict(direction='+X',along='Z',diameter_mm=4.,
            pitch_mm=10.,members=['f0','f10','f20'])]
    assert not fm.patterns(array([0,10,30]))
    for index,k,v in [(0,'direction','-X'),(2,'diameter_mm',5.),(2,'depth_mm',7.)]:
        data=array([0,10,20])
        data[1][index][k]=v
        assert not fm.patterns(data)


def test_report_only_links_retained_operations_from_the_current_job():
    p=plan()
    p['face_review']['coverage']=fm.build(p)
    p['process_lookup']=dict(items=[dict(feature_id='B1',level='P5',suggestions=['<check tool>'])])
    stage=dict(attempts=[dict(retained=True,name='cut'),dict(retained=False,name='discarded'),
                         dict(retained=True,name='absent')])
    state=dict(rows=[dict(feature_id='B2',native=[stage])])
    assert '<check tool>' in fm.completion(p,['B1'])[1]
    rendered=fm.html(p,state,dict(operations=['cut','discarded'],held=['B1'],warnings={'cut':['warning']}))
    assert '1 / 2 项' in rendered and 'cut · 有原生警告' in rendered
    assert 'discarded' not in rendered and 'absent' not in rendered
    assert '&lt;check tool&gt;' in rendered and '&lt;check&gt;' in rendered
    state['auxiliary']=[dict(feature='B1',retained=True,name='side_operation')]
    rendered=fm.html(p,state,dict(operations=['cut','side_operation'],held=[]))
    assert 'side_operation' in rendered and '未排刀路' not in rendered


def test_isolated_preview_cannot_select_stale_or_ambiguous_faces():
    data=dict(keys={'300':'a','400':'b'},lines=['faces:300,400\tgroup','\treview'])
    assert isolate.remap(data,{1:'b',2:'a'})==['faces:2,1\tgroup','\treview']
    assert isolate.remap(data,{1:'b',2:'c'})[0]=='\tgroup'
    data['keys']['300']='b'
    assert isolate.remap(data,{1:'b',2:'b'})[0]=='\tgroup'
    s=dict(faces=[16,22],edges=['Line'],bounds=[1,2,3,4,5,6],area=32.,volume=20.,tol=.001)
    isolate.check(s,s)
    for changed in [dict(volume=20.1),dict(faces=[22,22]),dict(edges=[]),dict(tol=.01)]:
        with pytest.raises(ValueError):isolate.check(s,dict(s,**changed))
