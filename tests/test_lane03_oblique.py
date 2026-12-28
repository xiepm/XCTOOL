"""P2 round 4. Real OCCT slanted ribs, same-session ID reuse and bore segments."""
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import Lane03Coupons as coupons
import WorkbenchFaceReview as review
import WorkbenchFeatureMap as fmap
import WorkbenchCoverage as coverage
import xc_feature_coverage as fc
import xc_hole_matching as holes
from xc_nx_regions import Body


def rib(angle=27, turn=0, vertical=False, vault=False):
    """Tilt the narrow obstruction about its own centre before moving the whole part."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.gp import gp_Pnt, gp_Ax1, gp_Dir, gp_Trsf, gp_Vec
    from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE
    from OCP.TopoDS import TopoDS

    def move(solid,transform):
        return BRepBuilderAPI_Transform(solid,transform,True).Shape()

    case = coupons.reference('vault' if vault else 'single')
    if vault:
        path=coupons.EXAMPLES/'VAULT.step'
        assert coupons.digest(path)==coupons.SOURCES['vault']
        base=coupons.step_solid(path)
        assert len(coupons.verify_geometry(case,coupons.occt_snapshot(base)))==1
    else:base=coupons.synthetic(case)
    x,y,z,X,_,Z,_=case['cavities'][0]
    centre=(x+X)/2
    station=y+18.375
    screen = BRepPrimAPI_MakeBox(gp_Pnt(centre-2,station-.125,z-1),
                                gp_Pnt(centre+2,station+.125,Z+1)).Shape()
    local = gp_Trsf()
    local.SetRotation(gp_Ax1(gp_Pnt(centre,station,(z+Z)/2),gp_Dir(0,0,1)),math.radians(angle))
    result = BRepAlgoAPI_Fuse(base,move(screen,local)).Shape()
    world = gp_Trsf()
    axis = (1,0,0) if vertical else (0,0,1)
    world.SetRotation(gp_Ax1(gp_Pnt(0,0,0),gp_Dir(*axis)),turn*math.pi/2)
    world.SetTranslationPart(gp_Vec(137,-59,23))
    bodies = coupons.shape_map(move(result,world),TopAbs_SOLID)
    assert bodies.Extent()==1
    solid = TopoDS.Solid_s(bodies.FindKey(1))
    assert BRepCheck_Analyzer(solid).IsValid()
    snapshot = coupons.occt_snapshot(solid)
    assert snapshot['volume']==pytest.approx(case['volume']+4*.25*18,abs=1.e-5)
    # Feed the actual plane location (not the centre of a trimming box).
    faces = coupons.shape_map(solid,TopAbs_FACE)
    for f in snapshot['faces']:
        if f['uf_type']==22:
            surf = BRepAdaptor_Surface(TopoDS.Face_s(faces.FindKey(f['tag'])))
            f['point'] = list(surf.Plane().Location().Coord())
    points = [list(gp_Pnt(*pt).Transformed(world).Coord()) for pt,_ in case['paths']]
    expected = ([(1,1),(2,1),(1,-1),(2,-1)] if vertical else
                [(1,1),(0,-1),(1,-1),(0,1)])[turn]
    return snapshot,points,expected,coupons.occt_contains(solid)


def test_sloped_bridge_cannot_be_cleared_by_uniform_samples():
    snap,points,(i,sign),query = rib()
    assert [query(p) for p in points]==[3,3,3]
    limit = snap['bounds'][i+(3 if sign>0 else 0)]
    assert review._ray(points[1],sign,limit,query,i) is False
    middle = list(points[1])
    middle[i] += sign*(44.375-26)
    assert query(middle)==1
    sections = review._plane_sections(snap)[i]
    assert review._sample_axis(points,snap['bounds'],query,i,sign,sections)=='部分遮挡'


@pytest.mark.parametrize('turn',[0,1,2,3])
def test_vault_obstructed_copy_loses_complete_rim_and_finds_only_middle_ray(turn):
    from xc_multiview import enclosed_side_shape
    snap,points,(index,sign),contains=rib(turn=turn,vault=True)
    faces={f['tag']:f for f in snap['faces']}
    for t,face in faces.items():
        if face['uf_type']!=22 or face['normal'][2]<.999999:continue
        seed=dict(feature_id=str(t),face_tags=[t],dimensions=dict(seed_face_tags=[t]))
        assert enclosed_side_shape(seed,faces,snap['bounds']) is None
    sections=review._plane_sections(snap)[index]
    limit=snap['bounds'][index+(3 if sign>0 else 0)]
    assert [review._ray(p,sign,limit,contains,index,sections=sections)
            for p in points]==[False,True,False]
    if turn==0:
        assert review._ray(points[1],sign,limit,contains,index) is False
        calls=[]
        def counted(pt):
            calls.append(tuple(pt))
            return contains(pt)
        assert review._sample_axis(points,snap['bounds'],counted,index,sign,sections)=='部分遮挡'
        assert len(calls)==88


def stack():
    ss = [dict(face_tag=t,diameter=dia,top_z=hi,bottom_z=lo,depth=hi-lo)
          for t,dia,hi,lo in ((1,12,12,10),(2,8,10,7),(3,5,7,0))]
    faces = [dict(tag=s['face_tag'],uf_type=16,sense=-1,radius=s['diameter']/2,
                  direction=[0,0,1],point=[0,0,0],bounds=[-6,-6,s['bottom_z'],6,6,s['top_z']],
                  edge_tags=edges) for s,edges in zip(ss,[[11],[12,13],[14]])]
    for t,z,edges in [(4,10,[11,12]),(5,7,[13,14])]:
        faces.append(dict(tag=t,uf_type=22,edge_tags=edges,point=[0,0,z],normal=[0,0,1],
                          bounds=[-6,-6,z,6,6,z],direction=[0,0,1]))
    edges = [dict(tag=e,body_tag=10,face_tags=[a,b]) for e,a,b in
             ((11,1,4),(12,2,4),(13,2,5),(14,3,5))]
    item = dict(feature_id='whole',kind='stepped_through_bore',role='hole',status='unsupported',
                face_tags=[1,2,3,4,5],descriptor=dict(segments=3,axial_segments=deepcopy(ss),
                          seed_face_tags=[1,2,3],shoulder_face_tags=[4,5],depth_mm=12,diameter_mm=5))
    data = dict(part_tag=9,body_tag=10,units='mm',faces=faces,edges=edges,bounds=[-10,-10,0,10,10,12],
                holes=[dict(face_tags=[1,2,3],segments=ss,bottom_face_tags=[])])
    return dict(analysis=data,template_matches=[item],feature_coverage=dict(geometry_review=dict(unresolved_ids=[])),
                face_review=dict(body_tag=10,groups=[],scanned=5,failed_seeds=[],errors=[]))


def selectors(ranges):
    rules = [dict(diameter_range=[n,n],depth_range=list(limit),color=0,
                  attribute_title='',attribute_value='') for n,limit in zip((12,8,5),ranges)]
    return dict(blocks=[dict(family=13,source=dict(line=1),segments=rules)])


def test_one_depth_convention_must_cover_the_whole_bore():
    item, = stack()['template_matches']
    # First two limits can be satisfied by individual depths, the last
    # only by cumulative depth. No single convention spans all three.
    result = fc._hole_checks(item,selectors([(2,2),(3,3),(12,12)]),SimpleNamespace(holes=holes))
    assert result['diameter_lines']==[1]
    assert not result['possible_depth_lines'] and not result['conditional_lines']


def test_stale_repeated_cylinder_id_does_not_own_three_segments():
    p = stack()
    assert len(fmap.build(p)['records'])==1
    p['template_matches'][0]['descriptor']['axial_segments'][2]['face_tag']=2
    assert fmap.build(p)['questions']==['whole']


@pytest.mark.skipif(not os.environ.get('XC_LANE03_J008'),reason='Optional local J008 reference')
def test_real_interrupted_stepped_port_cannot_drop_one_wall():
    path = Path(os.environ['XC_LANE03_J008'])
    assert path.name=='plan.json' and path.stat().st_size<2*1024*1024
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='5c189891d414d10c77372b3853a41cc4f0c3a2cbf9d01fd915322e630d4d4645'
    p = json.loads(raw)
    ports = [x for x in p['template_matches'] if x['kind']=='indexed_stepped_bore']
    assert len(ports)==2 and not fmap.build(p)['questions']
    port = ports[0]
    port['descriptor']['seed_face_tags'].pop()
    assert fmap.build(p)['questions']==[port['feature_id']]


def test_same_edge_does_not_prove_same_neighbour_after_optimization():
    p = stack()
    a = p['analysis']
    current = [{k:f[k] for k in ('tag','uf_type','edge_tags')} for f in a['faces']]
    old = deepcopy(current)
    old[3]['tag']=44
    p['face_trace']=dict(schema='xc.face_trace/1',scope='NX_session',part_tag=9,body_tag=10,
                         before=old,optimized=current)
    p['face_review']['preparation']=dict(body_tag=10,changed=True,before=5,after=5,face_tags=[1,2,3,4,5])
    issues = []
    coverage._review_evidence(p,set(),issues)
    assert any('同边邻面变化 2 面' in text for text in issues)
    assert '同边邻面变化 1、2' in fmap._trace_html(p,fmap.build(p))


@pytest.mark.parametrize('turn,vertical',[(0,False),(1,False),(2,False),(3,False),(1,True),(3,True)])
@pytest.mark.parametrize('angle',[-27,27])
def test_oblique_screen_is_invariant_under_rigid_axis_changes(turn,vertical,angle):
    snap,points,(i,sign),query = rib(angle,turn,vertical)
    sections = review._plane_sections(snap)[i]
    calls = []
    def counted(pt):
        calls.append(tuple(pt))
        return query(pt)
    limit = snap['bounds'][i+(3 if sign>0 else 0)]
    result = [review._ray(p,sign,limit,counted,i,sections=sections) for p in points]
    assert result==[False,True,False]
    assert len(calls)<=3*review.MAX_RAY_PROBES
    if turn==0:assert len(calls)==76
    measured = len(calls)
    assert review._sample_axis(points[::-1],snap['bounds'],counted,i,sign,sections[::-1])=='部分遮挡'
    assert len(calls)==2*measured
    # Reversing the normal does not alter a geometric plane. An in-plane
    # shift of its origin must not change which side is sampled.
    for f in snap['faces']:
        if f['uf_type']!=22:continue
        x,y,z=f['normal']
        f['normal']=[-x,-y,-z]
        f['point'][0]+=7*y
        f['point'][1]-=7*x
    shifted = review._plane_sections(snap)[i]
    assert [review._ray(p,sign,limit,query,i,sections=shifted) for p in points]==result
    assert not any(review._ray(p,sign,limit,lambda p:2,i,sections=shifted) for p in points)


def test_sloped_plane_missing_its_point_is_not_an_invented_intersection():
    snap,points,(i,sign),query = rib()
    for f in snap['faces']:
        if f['uf_type']==22 and .01<abs(f['normal'][i])<.99:del f['point']
    assert review._sample_axis(points,snap['bounds'],query,i,sign,review._plane_sections(snap)[i])=='待核实'


def test_exact_probe_budget_and_early_exit(monkeypatch):
    sections=[(i/100.,[0,0,0,64,1,1]) for i in range(66)]
    calls=[]
    def query(p):
        calls.append(p)
        return 2
    p=[0.,.5,.5]
    assert review._ray(p,1,64.,query,0,sections=sections[:-1]) is False
    assert len(calls)==review.MAX_RAY_PROBES==129
    calls.clear()
    assert review._ray(p,1,64.,query,0,sections=sections) is None
    assert len(calls)==review.MAX_RAY_PROBES
    calls.clear()
    assert review._ray(p,1,64.,lambda x:1 if query(x)==2 else None,0,sections=sections) is True
    assert len(calls)==1
    calls.clear()
    assert review.MAX_FACE_PROBES==9*6*review.MAX_RAY_PROBES
    monkeypatch.setattr(review,'MAX_FACE_PROBES',9)
    face=dict(normal_samples=[dict(trimmed_membership_verified=True,containment=1,point=p)])
    label=review._directions(face,[0,0,0,64,64,64],query)
    assert len(calls)==9 and '待核实' in label and '未见遮挡' not in label


@pytest.mark.parametrize('limits,conditional',[
    ([(2,2),(3,3),(7,7)],True),
    ([(2,2),(5,5),(12,12)],True),
    ([(2,2),(3,5),(7,12)],False),
])
def test_complete_depth_conventions_remain_distinct_from_acceptance(limits,conditional):
    item,=stack()['template_matches']
    result=fc._hole_checks(item,selectors(limits),SimpleNamespace(holes=holes))
    assert result['possible_depth_lines']==[1]
    assert result['conditional_lines']==([1] if conditional else [])
    assert fc._resolution(item,result,None)[0]==('conditional' if conditional else 'segment_review')


@pytest.mark.parametrize('fault',['missing_seed','declared_count','stale_tag','gap','reversed','changed_radius',
                                  'removed_shoulder','wrong_order','stale_depth','not_finite','foreign_edge',
                                  'wrong_centre','wrong_overall_depth','wrong_seed_order','missing_diameter'])
def test_atomic_bore_never_exposes_independent_fragments(fault):
    p=stack()
    it=p['template_matches'][0]
    a=p['analysis']
    d=it['descriptor']
    if fault=='missing_seed':d['seed_face_tags'].pop()
    if fault=='declared_count':d['segments']=2
    if fault=='stale_tag':d['axial_segments'][2]['face_tag']=44
    if fault=='gap':d['axial_segments'][2]['top_z']-=1.
    if fault=='reversed':d['axial_segments'].reverse()
    if fault=='changed_radius':a['faces'][1]['radius']+=1.
    if fault=='removed_shoulder':a['faces'][3]['edge_tags'].pop()
    if fault=='wrong_order':d['shoulder_face_tags'].reverse()
    if fault=='stale_depth':a['holes'][0]['segments'][0]['depth']+=.1
    if fault=='not_finite':d['axial_segments'][0]['depth']=float('nan')
    if fault=='foreign_edge':a['edges'][-1]['body_tag']=72
    if fault=='wrong_centre':a['faces'][1]['point'][0]=.1
    if fault=='wrong_overall_depth':d['depth_mm']=7
    if fault=='wrong_seed_order':d['seed_face_tags'].reverse()
    if fault=='missing_diameter':del d['diameter_mm']
    result=fmap.build(p)
    assert result['questions']==['whole'] and result['unassigned']==[1,2,3,4,5]
    assert not result['records'] and result['native_review']
    native=dict(regions=[],face_inventory=dict(unexplained=[]))
    layer=fc.build(a,[it],native,{},selectors([(2,2),(3,3),(7,7)]),SimpleNamespace(holes=holes))
    row,=layer['items']
    assert row['reason']=='review' and row['entity'] is None
    assert row['segment_checks'] is None and not layer['execution_ready']


def test_tag_returning_after_an_absent_stage_is_not_the_original_identity():
    p=stack()
    now=[{k:f[k] for k in ('tag','uf_type','edge_tags')} for f in p['analysis']['faces']]
    interim=deepcopy(now)
    interim[3]['tag']=44
    p['face_trace']=dict(schema='xc.face_trace/1',scope='NX_session',part_tag=9,body_tag=10,
                         before=now,optimized=interim)
    p['face_review']['preparation']=dict(body_tag=10,changed=True,before=5,after=5,face_tags=[1,2,3,4,5])
    old=deepcopy(p)
    issues=[]
    coverage._review_evidence(p,set(),issues)
    assert any('消失又出现' in x and '4' in x for x in issues)
    m=fmap.build(p)
    assert m['native_review'] and '消失又出现的面号 4' in fmap._trace_html(p,m)
    assert p==old


def test_saved_ownership_is_rechecked_before_using_retained_paths():
    p=stack()
    p['face_review']['coverage']=fmap.build(p)
    info=dict(part_tag=9,body_tag=10)
    assert 'whole' in coverage._geometry(p,info)[1]
    p['template_matches'][0]['descriptor']['axial_segments'][2]['face_tag']=2
    rejected=coverage.audit(p,{},info)
    assert not rejected['available'] and '复合孔分区' in rejected['summary']


@pytest.mark.parametrize('bad',[(1,None),(1,float('nan')),(True,4),(7,2),None])
def test_missing_or_invalid_depth_ranges_are_not_disabled_filters(bad):
    table=selectors([(2,2),(3,3),(7,7)])
    table['blocks'][0]['segments'][1]['depth_range']=bad
    result=fc._hole_checks(stack()['template_matches'][0],table,SimpleNamespace(holes=holes))
    assert not result['possible_depth_lines']
