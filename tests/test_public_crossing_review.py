"""Crossing diagnostics on the public test plate and optional in-memory OCCT solid."""
from copy import deepcopy
import math
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from test_lane03_public_rims import ROOT, CENTERS, rt, point, interfaces, cut, digest
from test_lane03_public_rim_guards import through_crossing, rows
from test_lane03_public_solid_guard import build
from test_lane03_public_step_rims import occt


@pytest.fixture(scope="module")
def api(rt):
    import xc_nx_classification as cls
    assert ROOT == Path(__file__).resolve().parents[1]
    assert Path(cls.__file__).resolve().parent == ROOT / "runtime/xc"
    assert rt.mv.ring is rt.bg.ring and cls.nr.Body is rt.regions.Body
    return NS(mv=rt.mv, cls=cls)


def item_graph(a):
    return dict(features=[
        dict(id='H_%03d'%i,hole_index=i,kind=h['kind']+'_bore',hole=deepcopy(h),
             seed_face_tags=list(h['face_tags']),width_mm=h['segments'][0]['diameter'],
             depth_mm=h['depth']) for i,h in enumerate(a['holes'],1)],
        extensions=dict(horizontal_regions=[]))


def blocked(rt,a):
    pairs, issues = rt.tm._hole_inputs(a,item_graph(a))
    _, item = pairs[0]
    assert set(issues) <= {'H_001'}
    item.update(status='unsupported',rows=[],execution_ready=False,
                errors=[issues['H_001']] if issues else ['UNSUPPORTED_FAMILY'])
    return item


def review(rt,api,a,it):
    report = dict(regions=[],face_inventory=dict(unexplained=[],other_direction_only=[]))
    layer = dict(items=[dict(feature_id=it['feature_id'])])
    prior = deepcopy((a,it,report))
    api.cls.refine(a,[it],report,layer,rt.tm)
    assert (a,it,report) == prior
    review = layer['geometry_review']
    assert review['unresolved_ids'] == [it['feature_id']] and review['gaps_detected']
    assert review['classified_records'] == 0 and review['physical_records'] == 1
    row, = layer['items']
    assert not row['entity'] and row['reason'] == 'review' and not row['nx_types']
    return row['note'],review['details']


@pytest.mark.parametrize('pose',['up','mirror_x','mirror_y','swap','flip','mirror_z'])
def test_crossing_is_explained_without_certifying_a_single_hole(rt,api,pose):
    a = through_crossing(rt,pose)
    note,details = review(rt,api,a,blocked(rt,a))
    assert '相交' in note and '独立钻孔' in note
    detail, = details
    assert detail['label'] == '锥口通孔与横孔相交'
    assert detail['feature_id'] == 'H_001' and detail['entity'] == 'region'
    assert detail['face_tags'] == [11,12]
    d = detail['dimensions']
    assert d['crossing_face_tags'] == [101,102]
    assert d['entry_center_mm'] == point(pose,(*CENTERS[0][:2],8.))
    assert d['diameter_mm'] == 6. and d['second_diameter_mm'] == 7.
    assert 'access_axis' not in d and 'depth_mm' not in d and 'native_basis' not in d
    b = rt.regions.Body(a)
    with pytest.raises(api.mv.REJECT):
        api.mv.sink(b,11)
    assert api.mv.sink(b,13)[0] == 'mv_sink_through'


def test_table_and_template_keep_intersection_blocked(rt,api):
    a = through_crossing(rt,'up')
    path = rt.hp.strategy.SOURCE
    assert path.resolve().is_relative_to(ROOT) and digest(path)==rt.hp.strategy.SOURCE_SHA256
    refs = dict(hole=dict(path=str(path),sha256=digest(path)))
    items,_,matches = rt.tm.evaluate(a,item_graph(a),refs,None)
    first,other,_ = items
    assert first['kind']=='unknown_bore' and first['status']=='unsupported' and not first['rows']
    assert not matches['H_001']['rows'] and all(not lines for _,lines in rows(rt,a,1).values())
    assert other['status']=='matched' and matches['H_002']['rows']
    assert all(lines for _,lines in rows(rt,a,2).values())
    assert review(rt,api,a,first)[1]
    assert first['status']=='unsupported' and not first['rows']


def straight(rt,pose):
    from test_lane03_public_rims import plate
    a = plate(rt,pose,conical=False)
    crossed = through_crossing(rt,pose)
    faces = {f['tag']:f for f in a['faces']}
    a['faces'].extend(f for f in crossed['faces'] if f['tag'] in (101,102))
    for e in crossed['edges']:
        if not set(e['face_tags']) & {101,102}:
            continue
        a['edges'].append(e)
        faces[e['face_tags'][0]]['edge_tags'].append(e['tag'])
    a['holes'], a['excluded_cylinders'] = rt.cc._hole_candidates(a['faces'],a['bounds'])
    assert not rt.regions.Body(a).invalid
    return a


@pytest.mark.parametrize('pose',['up','mirror_z','swap'])
def test_plain_crossing_retains_original_intersection_failure(rt,api,pose):
    a = straight(rt,pose)
    item = blocked(rt,a)
    assert item['errors'] == ['AXIAL_INTERSECTION']
    note, details = review(rt,api,a,item)
    assert '相交' in note and item['errors']==['AXIAL_INTERSECTION']
    entry, = details
    assert entry['label']=='通孔与横孔相交' and entry['face_tags']==[11]
    assert entry['dimensions']['crossing_face_tags']==[101,102]
    assert 'second_diameter_mm' not in entry['dimensions']


@pytest.mark.parametrize('crossing',[False,True])
def test_independent_boolean_solid(rt,api,occt,crossing):
    from test_lane03_rotation import snapshot
    a = snapshot(build(occt,crossing))
    target, = [i for i,h in enumerate(a['holes'],1) if math.dist(h['center'][:2],CENTERS[0][:2])<1.e-6]
    pairs,_ = rt.tm._hole_inputs(a,item_graph(a))
    _,it = pairs[target-1]
    it.update(status='unsupported',rows=[],errors=['UNSUPPORTED_FAMILY'])
    note, details = review(rt,api,a,it)
    if crossing:
        assert '相交' in note
        detail, = details
        assert set(detail['dimensions']['crossing_face_tags']) == {e['face_tag'] for e in a['excluded_cylinders']}
        assert detail['dimensions']['diameter_mm']==pytest.approx(6.)
    else:
        assert not details and '相交' not in note


@pytest.mark.parametrize('fault',[
    'lost_peer','missing_side_rim','unsupported_other','peer_axis','other_radius','reverse_support',
    'same_side','arc_axis','cone_shift','cropped_entry','changed_intersection','nonreciprocal',
    'crossing_is_circle','open_loop','line','wall_sense','peer_sense','mixed_owners',
    'same_axis','reported_peer','foreign_body','metric','unrelated_key','stale_depth','second_candidate',
    'unverified_exit','duplicate_node','raw_projection','foreign_source','compound_owner','ring_drift',
    'side_trim','cone_trim','peer_trim','interior_axis','beam_center','stepped','coincident',
])
def test_crossing_requires_local_intersection_and_two_exterior_ports(rt,api,fault):
    a = through_crossing(rt,'up')
    it = blocked(rt,a)
    faces = {f['tag']:f for f in a['faces']}
    h = a['holes'][0]
    edge, = [e for e in a['edges'] if set(e['face_tags']) == {11,101}]
    side, = [e for e in a['edges'] if set(e['face_tags']) == {3,101}]
    if fault=='lost_peer':
        for e in list(a['edges']):
            if 102 in e['face_tags']:
                faces[e['face_tags'][0]]['edge_tags'].remove(e['tag'])
                a['edges'].remove(e)
        a['faces'].remove(faces[102])
    elif fault=='missing_side_rim': cut(side)
    elif fault=='unsupported_other': faces[102]['uf_type']=18
    elif fault=='peer_axis': faces[101]['direction'][2]=.0004
    elif fault=='other_radius': faces[102]['radius']+=.2
    elif fault=='reverse_support': faces[3]['normal'][1]=1.
    elif fault=='same_side': faces[5]['normal'][1]=-1.
    elif fault=='arc_axis': side['arc_geometry']['axis'][2]=.01
    elif fault=='cone_shift': faces[12]['point'][0]+=.01
    elif fault=='cropped_entry': cut(interfaces(a,1)['mouth'])
    elif fault=='changed_intersection':
        for p in edge['vertices']: p[1]+=.03
    elif fault=='nonreciprocal': faces[101]['edge_tags'].remove(edge['tag'])
    elif fault=='crossing_is_circle': edge['circular']=True
    elif fault=='open_loop': edge['vertices'][1][2]+=.01
    elif fault=='line': edge['linear']=True
    elif fault=='wall_sense': faces[11]['sense']=1
    elif fault=='peer_sense': faces[101]['sense']=1
    elif fault=='mixed_owners': faces[4]['edge_tags'].append(edge['tag'])
    elif fault=='same_axis': faces[102]['direction']=[0.,0.,1.]
    elif fault=='reported_peer': h['crossing_face_tags']=[101]
    elif fault=='foreign_body': edge['body_tag']+=1
    elif fault=='metric': a['units']='inch'
    elif fault=='unrelated_key': it['feature_id']='H_002'
    elif fault=='stale_depth': it['descriptor']['depth_mm']+=.2
    elif fault=='second_candidate': a['holes'].append(deepcopy(h))
    elif fault=='unverified_exit': h['exit_face_tags']=[]
    elif fault=='duplicate_node': h['face_tags']+=[11]
    elif fault=='raw_projection': h['conical_entry']={'face_tag':12}
    elif fault=='foreign_source': it['descriptor']['seed_face_tags']=[13]
    elif fault=='compound_owner': it['descriptor']['segments']=2
    elif fault=='ring_drift': interfaces(a,1)['neck']['arc_geometry']['radius']+=.06
    elif fault=='side_trim': side['arc_geometry']['sweep_radians']=math.pi
    elif fault=='cone_trim': faces[12]['uv_bounds'][1]-=.06
    elif fault=='peer_trim': faces[102]['uv_bounds'][1]-=.06
    elif fault=='interior_axis': faces[101]['point'][0]+=.2
    elif fault=='beam_center':
        for p in edge['vertices']:p[2]+=.03
    elif fault=='stepped': h['segments'].append(deepcopy(h['segments'][0]))
    elif fault=='coincident': faces[101]['point'][2]=faces[11]['bounds'][5]
    else: raise AssertionError(fault)
    note,details = review(rt,api,a,it)
    assert '相交' not in note and not details


@pytest.mark.parametrize('field,value',[
    ('status','matched'), ('rows',[{'line':866}]), ('threads',[{'face_tag':11}]),
    ('execution_ready',True), ('role','frame'), ('face_tags',[11,12]),
])
def test_no_reassignment_of_claimed_record(rt,api,field,value):
    a = through_crossing(rt,'up')
    it = blocked(rt,a)
    it[field] = value
    assert api.mv.crossing_review(rt.regions.Body(a),it,[it]) is None


@pytest.mark.parametrize('offset',[.35,-.64])
@pytest.mark.parametrize('same_axis',[True,False])
def test_skew_or_parallel_noncoincident_sides_are_not_one_bore(rt,api,offset,same_axis):
    a = through_crossing(rt,'up')
    f = {f['tag']:f for f in a['faces']}
    x,y,r = CENTERS[0]
    for t,sign in ((101,-1.),(102,1.)):
        dx = offset if same_axis or t==101 else -offset
        # Move the entire aperture, including the trim vertices on both
        # measured cylinders. Two individually good ports may be unrelated.
        tx,_,_ = point('up',(x+1.+dx,y,4.))
        _,ty,_ = point('up',(x,y+sign*math.sqrt(r*r-(1.+dx)**2),4.))
        f[t]['point'][0] += dx
        for j in (0,3):
            f[t]['bounds'][j] += dx
        f[t]['bounds'][4 if sign<0 else 1] = ty
        for e in a['edges']:
            if t not in e['face_tags']:continue
            if e['circular']:e['arc_geometry']['center'][0]+=dx
            for p in e['vertices']:
                p[0]=tx
                if not e['circular']:p[1]=ty
    note, details = review(rt,api,a,blocked(rt,a))
    assert bool(details) == same_axis and ('相交' in note) == same_axis


@pytest.mark.parametrize('name',['main','side','cone_axis','split_claim','duplicate_owner','side_axis','exit'])
def test_crossing_does_not_reuse_internal_planes_or_disputed_faces(rt,api,name):
    a = through_crossing(rt,'up')
    item = blocked(rt,a)
    items = [item]
    faces = {f['tag']:f for f in a['faces']}
    if name=='main':a['bounds'][5]+=1.
    if name=='exit':a['bounds'][2]-=1.
    if name=='side':a['bounds'][1]-=1.
    if name=='cone_axis':faces[12]['direction'][0]=.0004
    if name=='side_axis':faces[102]['direction'][2]=.0004
    if name=='split_claim':
        a['holes'][1]['segments'][0]['face_tag']=11
    if name=='duplicate_owner':
        items.append(dict(feature_id='H_002',role='hole',face_tags=[13],descriptor=dict(
            seed_face_tags=[13],axial_segments=[{'face_tag':11}])))
    assert api.mv.crossing_review(rt.regions.Body(a),item,items) is None


def test_split_contact_must_form_one_reciprocal_closed_contour(rt,api):
    a = through_crossing(rt,'mirror_x')
    edge, = [e for e in a['edges'] if set(e['face_tags'])=={11,101}]
    second = deepcopy(edge)
    second['tag']=999
    cx,cy,r = CENTERS[0]
    join = point('mirror_x',(cx,cy-r,5.))
    edge['vertices'][1]=join[:]
    second['vertices'][0]=join[:]
    a['edges'].append(second)
    for face in a['faces']:
        if face['tag'] in (11,101):
            face['edge_tags'].append(999)
    assert review(rt,api,a,blocked(rt,a))[1]
    # Another valid point on both surfaces leaves two unmatched endpoints.
    second['vertices'][0]=point('mirror_x',(cx,cy-r,3.))
    assert not review(rt,api,a,blocked(rt,a))[1]
