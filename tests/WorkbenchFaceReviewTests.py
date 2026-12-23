"""The geometry and the NX observations describe the same current work solid."""
import math
from types import SimpleNamespace as NS
import pytest
import WorkbenchFaceReview as review


def opening():
    z = [0.,0.,1.]
    arc = 1.5*math.pi
    x = math.sqrt(2)
    faces = [dict(tag=1, uf_type=16, uv_bounds=[0,arc,0,10], radius=2, sense=-1,
                  point=[0,0,0], direction=z, edge_tags=[1,2,3,4], bounds=[-2,-2,0,2,x,10])]
    edges = []
    for sign, k, h in [(-1,1,0),(1,2,10)]:
        faces.append(dict(tag=k+1, uf_type=22, normal=[0,0,sign], point=[0,0,h], edge_tags=[k]))
        edges.append(dict(tag=k, body_tag=100, linear=False, circular=True, face_tags=[1,k+1],
                          arc_geometry=dict(center=[0,0,h], radius=2, axis=z, sweep_radians=arc),
                          vertices=[[-x,x,h],[x,x,h]]))
    for sign, k in [(-1,3),(1,4)]:
        faces.append(dict(tag=k+1, uf_type=22, normal=[-sign,0,0], edge_tags=[k]))
        edges.append(dict(tag=k, body_tag=100, linear=True, circular=False, face_tags=[1,k+1],
                          vertices=[[sign*x,x,0],[sign*x,x,10]]))
    geometry = dict(faces=faces, edges=edges, bounds=[-4,-4,0,4,4,10],body_tag=100)
    values = dict(DEPTH=10,DIAMETER_1=4,X_ORIENTATION_D=0,Y_ORIENTATION_D=0,Z_ORIENTATION_D=-1,
                  X_POSITION=0,Y_POSITION=0,Z_POSITION=10)
    obs = dict(type='STEP1HOLE',mode='Parametric',parameters=dict(errors=[],values=values))
    nr = dict(features=[dict(face_tags=[1],observations=[obs])],status='ok',restored=True)
    return dict(analysis=geometry,nx_feature_recognition=nr,face_review=dict(open_profiles=[],side_holes=[]))


def test_open_arc_is_not_a_drilling_request():
    p = opening()
    review.classify(p)
    item, = p['face_review']['open_profiles']
    assert item['arc_deg'] == 270 and item['opening_mm'] == pytest.approx(math.sqrt(8))
    assert 'template_matches' not in p
    assert '不钻孔' in review.profile_text(item)


@pytest.mark.parametrize('fail', [
    lambda a: a['faces'][0].update(uv_bounds=[0,math.tau,0,10]),
    lambda a: a['edges'][0].update(body_tag=101),
    lambda a: a['faces'][3].update(normal=[.1,0,1]),
    lambda a: a['edges'][1]['arc_geometry'].update(sweep_radians=math.pi),
    lambda a: a['faces'][1].update(point=[0,0,1]),
])
def test_reject_broken_arc_or_unproven_through_cut(fail):
    p = opening()
    fail(p['analysis'])
    review.classify(p)
    assert not p['face_review']['open_profiles']


def test_direction_is_diagnostic_and_requires_trimmed_samples():
    bounds = [-1,-1,-5,1,1,5]
    sample = dict(trimmed_membership_verified=True, containment=1, point=[0,0,0])
    f = dict(normal_samples=[sample])
    assert review.direction(f,bounds,lambda p: 1 if p[2]<0 else 2) == '+Z'
    assert review.direction(f,bounds,lambda p: 1 if p[2]>0 else 2) == '-Z'
    assert review.direction(f,bounds,lambda p: 3) == '两侧有遮挡'
    assert review.direction(f,bounds,lambda p: None) == '待核实'
    sample['trimmed_membership_verified'] = False
    assert review.direction(f,bounds,lambda p: 2) == '待核实'


def test_face_suggestions_use_identity_not_names_and_undo_native_changes():
    face = NS(Tag=1)
    part = NS(Tag=11, CAMFeatures=[])
    def lookup(_):
        part.CAMFeatures.append(NS(Tag=30))
        group = NS(Name='same',Type='SURFACE_PLANAR',GetFaces=lambda:[face])
        other = NS(Name='same',Type='SURFACE_PLANAR',GetFaces=lambda:[NS(Tag=9)])
        return group,group,other
    part.CAMSetup=NS(CAMOperationCollection=[],FindFeaturesForMachiningSuggestion=lookup)
    body=NS(Tag=10,OwningPart=part,IsSolidBody=True,IsOccurrence=False,
            GetFaces=lambda:[face],GetEdges=lambda:[NS(Tag=2)])
    a=dict(part_tag=11,body_tag=10,faces=[dict(tag=1)],edges=[dict(tag=2)])
    s=NS(Parts=NS(Work=part),SetUndoMark=lambda *args:1,
         UndoToMark=lambda *args:part.CAMFeatures.clear(),DeleteUndoMark=lambda *args:None)
    nx=NS(Session=NS(GetSession=lambda:s,MarkVisibility=NS(Invisible=1)),NXException=Exception)
    result=review.suggest(part,body,nx,a)
    assert result['groups']==[dict(type='SURFACE_PLANAR',face_tags=[1],seeds=[1])]
    assert result['errors'] and not part.CAMFeatures
    with pytest.raises(ValueError, match='不一致'):
        review.suggest(part,body,nx,a,dict(body_tag=10,face_tags=[2]))
    s.UndoToMark=lambda *args:None
    with pytest.raises(ValueError, match='回退'):
        review.suggest(part,body,nx,a)
