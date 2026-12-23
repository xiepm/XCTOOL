"""Two independent observations must agree before interpolating a chamfered through hole."""
import math
from copy import deepcopy

import pytest

import WorkbenchP4Motion as motion
import WorkbenchRimBores as bores
import WorkbenchWhole as whole


def part():
    axis = [0, 0, 1]
    segment = dict(face_tag=1, diameter=6.8, depth=39, top_z=19.5, bottom_z=-19.5)
    hole = dict(kind='unknown', termination='unknown', through=False, face_tags=[1],
                center=[0, 0, 19.5], bottom_face_tags=[], segments=[segment])
    descriptor = dict(axial_segments=[segment.copy()], diameter_mm=6.8, depth_mm=39,
                      seed_face_tags=[1], segments=1, cone_face_tags=[], shoulder_face_tags=[])
    row = dict(feature_id='H001', kind='unknown_bore', role='hole', status='unsupported',
               face_tags=[1], rows=[], threads=[], descriptor=descriptor)
    review = dict(details=[], unresolved_ids=['H001'], unresolved_groups=1, classified_records=0)
    base = dict(direction=axis, sense=-1, attributes=[], attributes_complete=True,
                uv_bounds=[0, math.tau, 0, 1])
    faces = [dict(base, tag=1, uf_type=16, edge_tags=[100, 102], radius=3.4,
                  point=[0, 0, 0], bounds=[-3.4, -3.4, -19.5, 3.4, 3.4, 19.5])]
    edges = []
    for sign, rim, plane, first in ((1, 2, 3, 100), (-1, 4, 5, 102)):
        faces.append(dict(base, tag=rim, uf_type=17, radius=3.65, radius2=math.pi/4,
                          normal=[math.sqrt(.5), 0, sign*math.sqrt(.5)], point=[0, 0, sign*19.75],
                          edge_tags=[first, first+1]))
        faces.append(dict(tag=plane, uf_type=22, normal=[0, 0, sign], point=[0, 0, sign*20],
                          edge_tags=[first+1]))
        for tag, side, radius, z in ((first, 1, 3.4, sign*19.5), (first+1, plane, 3.9, sign*20)):
            arc = dict(center=[0, 0, z], radius=radius, axis=axis, sweep_radians=math.tau)
            edges.append(dict(tag=tag, face_tags=[rim, side], body_tag=8, circular=True,
                              arc_geometry=arc, vertices=[[radius, 0, z]]*2))
    values = dict(X_POSITION=0, Y_POSITION=0, Z_POSITION=20, DEPTH=40, DIAMETER_1=6.8,
                  X_ORIENTATION_D=0, Y_ORIENTATION_D=0, Z_ORIENTATION_D=-1)
    ob = dict(type='STEP1HOLE', mode='Parametric', parameters=dict(values=values, errors=[]))
    nr = dict(features=[dict(face_tags=[4, 2, 1], observations=[ob])],
              direction=axis, restored=True, status='ok', threads=[])
    analysis = dict(holes=[hole], faces=faces, edges=edges, body_tag=8, units='mm',
                    bounds=[-10, -10, -20, 10, 10, 20])
    return dict(analysis=analysis, nx_feature_recognition=nr, template_matches=[row],
                feature_coverage=dict(geometry_review=review, items=[dict(feature_id='H001')]))


def test_native_and_raw_geometry_checked_once():
    p = part()
    original = deepcopy(p)
    bores.capture(p)
    bores.capture(p)
    item, = p['template_matches']
    d = item['descriptor']
    assert item['kind'] == 'through_bore' and item['status'] == 'dimension_candidate'
    assert d['depth_mm'] == 40 and d['cylinder_length_mm'] == 39
    assert d['entry_chamfer_mm'] == d['exit_chamfer_mm'] == .5
    assert d['entry_center_mm'] == [0, 0, 20]
    assert p['analysis'] == original['analysis']
    assert p['nx_feature_recognition'] == original['nx_feature_recognition']
    review = p['feature_coverage']['geometry_review']
    assert review['unresolved_ids'] == [] and review['classified_records'] == 1
    detail, = review['details']
    assert all(math.isfinite(x) for x in detail['dimensions'].values())
    p['process_lookup'] = dict(items=[dict(level='P4', dimensions=d, face_tags=item['face_tags'])],
                               counts=dict(P4=1, P5=0))
    assert not whole.eligible(p)
    assert '孔口倒角另加工' in bores.notes(p)[0]


@pytest.mark.parametrize('change', [
    lambda p: p['analysis']['edges'][1]['arc_geometry'].update(sweep_radians=math.pi),
    lambda p: p['analysis']['edges'][2].update(body_tag=9),
    lambda p: p['analysis']['faces'][3].update(radius2=.4),
    lambda p: p['analysis']['faces'][0].update(attributes=['M8']),
    lambda p: p['analysis']['holes'][0].update(bottom_face_tags=[4]),
    lambda p: p['nx_feature_recognition'].update(restored=False),
    lambda p: p['nx_feature_recognition'].update(threads=[dict(face_tag=4)]),
    lambda p: p['nx_feature_recognition'].update(direction=[0, 1, 0]),
    lambda p: p['nx_feature_recognition']['features'][0]['observations'][0]['parameters']['values'].update(DEPTH=39),
    lambda p: p['template_matches'][0]['descriptor'].update(diameter_mm=8),
    lambda p: p.update(workbench_binding=dict(hole_intents=[dict(thread='M8')])),
    lambda p: p['template_matches'].append(dict(feature_id='H002', face_tags=[4])),
])
def test_ambiguous_geometry_stays_for_review(change):
    p = part()
    change(p)
    original = deepcopy(p)
    bores.capture(p)
    assert p == original


def test_same_tool_modal_load_is_limited_to_good_adjacent_paths(tmp_path):
    params = dict(TlNumberBuilder=2, TlAdjRegBuilder=2, TlDiameterBuilder=4, TlFluteLnBuilder=10)
    assembly = dict(native_verified=True, holder=dict(sections=[1]), builder_readback_matches=True)
    tool = dict(name='MILL', parameters=params, assembly=assembly)
    names = ['A', 'B', 'C']
    seg = dict(center=[0, 0, 0], axis=[0, 0, 1], diameter=6, depth=5)
    attempts = [dict(name=k, retained=True, segment=seg) for k in names]
    stage = dict(stage=dict(subtype='HOLE_MILLING'), attempts=attempts)
    state = dict(tools=[tool], rows=[dict(native=[stage])], fixture=dict(gap_mm=2))
    load = 'LOAD/TOOL,2,ADJUST,2\n'
    path = tmp_path/'motion.cls'

    def block(name, command=''):
        return (f'TOOL PATH/{name},TOOL,MILL\nTLDATA/MILL,4.,0.,75.\nMSYS/0,0,0,1,0,0,0,1,0\n'
                f'{command}$$ centerline data\nGOTO/0,0,3,0,0,1\nGOTO/0,0,0\nCUTCOM/LEFT,2\n'
                'GOTO/1,0,0\nCIRCLE/0,0,-5,0,0,-1,1,TIMES,5\nGOTO/1,0,-5\nCUTCOM/OFF\n'
                'GOTO/0,0,-5\nGOTO/0,0,3\n')

    def check(a, b):
        path.write_bytes((a+b+block('C')).encode('ascii'))
        return motion.inspect(path, state, [-10, -10, -5, 10, 10, 0])['unresolved']

    a, b = block('A', load), block('B')
    assert check(a, b) == []
    assert check(block('A'), b) == names
    assert check(a, block('B', 'LOAD/TOOL,2,ADJUST,3\n')) == ['B', 'C']
    assert check(a, b.replace('MSYS/0', 'MSYS/0.0')) == ['B', 'C']
    assert check(a, b.replace('75.', '70.')) == ['B', 'C']
    assert check(a, b.replace('TIMES,5', 'TIMES,0')) == ['B', 'C']
    assert check(a, block('B', load)) == []


def test_positive_independent_suggestions_can_resolve_missing_group():
    p = part()
    nr = p['nx_feature_recognition']
    group = nr['features'].pop()
    suggestion = dict(type='STEP1HOLE', seeds=[1,2,4], face_tags=[1,2,4],
                      parameters=group['observations'][0]['parameters'])
    p['face_review'] = dict(groups=[suggestion], scanned=5, errors=[])
    for patch in (dict(seeds=[1,2]), dict(inconsistent=True), dict(type='STEP1POCKET')):
        bad = deepcopy(p)
        bad['face_review']['groups'][0].update(patch)
        bores.capture(bad)
        assert bad['template_matches'][0]['kind'] == 'unknown_bore'
    bores.capture(p)
    assert p['template_matches'][0]['kind'] == 'through_bore'


def test_conflicting_suggestion_does_not_override_uf_geometry():
    p = part()
    p['face_review'] = dict(groups=[dict(type='STEP1HOLE', seeds=[1], face_tags=[1,2,4],
                                         parameters=dict(values=dict(DEPTH=34)))])
    bores.capture(p)
    assert p['template_matches'][0]['kind'] == 'unknown_bore'


def test_ownership_reconciled_only_for_the_proven_group():
    import WorkbenchFaceReview as review
    p = part()
    p['face_review'] = dict(open_profiles=[], side_holes=[])
    groups = [dict(axis='+Z', face_tags=tags, types=['STEP1HOLE'], feature_ids=[],
                   initial_link='conflict', link='conflict') for tags in ([4,1,2], [1,2])]
    p['nx_feature_recognition']['regions'] = groups
    bores.capture(p)
    review.classify(p)
    assert groups[0]['link'] == 'exact' and groups[0]['feature_ids'] == ['H001']
    assert groups[0]['initial_link'] == 'conflict'
    assert groups[1]['link'] == 'conflict' and groups[1]['feature_ids'] == []
