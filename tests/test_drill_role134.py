"""Two equal bores may have exactly the same NX machining-area name."""
from copy import deepcopy
import hashlib

import pytest

import WorkbenchNativeDrill as drill


AREA = 'FACES_CYLINDER_1'


def pair():
    rows, audit, blocks, faces, moves = [], [], [], [], {}
    for n, x in enumerate((0., 32.), 1):
        name = f'SPOT_{n}'
        axis = [0., 0., -1.]
        bounds = [x-1.65, -1.65, -10.4, x+1.65, 1.65, 0.]
        faces.append(dict(tag=n, uf_type=16, sense=-1, radius=1.65, point=[x, 0., -5.2],
                          direction=axis, bounds=bounds))
        wall = dict(area=AREA, uf_type=16, sense=-1, radius_mm=1.65, axis=list(axis), bounds_mm=list(bounds))
        roles = dict(feature_type='NXHOLECENTER', source='Body.GetFaces + FBM.Feature.GetMachiningArea',
                     selected_count=1, faces=[wall])
        native = [dict(id=8100, name='Geometry Roles', type=20, pending='复合或内部参数',
                       effective=dict(status='partial', via='GetFeatureGeometry', roles=roles,
                                      fields=dict(area=AREA, model_depth=False))),
                  dict(id=8101, value='NXHOLECENTER'), dict(id=2034, effective=dict(channel_ids=[]))]
        rec = dict(name=name, builder='HoleDrillingBuilder', subtype='SPOT_DRILLING', d=6.,
                   tool_id='spot:6', tool='D6', feed=600., approach_feed=150., retract_feed=600.)
        audit.append(dict(id=name, record=rec, native=native))
        seg = dict(face_tag=n, diameter=3.3, center=[x, 0., 0.], depth=1., axis=[0., 0., 1.],
                   explicit_nx_drill=True, clearance_abs=11., approach_mm=3.)
        feature = dict(type='NXHOLECENTER', face_tag=n)
        move = dict(axis=seg['axis'], clear=3., feedto=-1., return_verified=True, source='NX SingleMoves')
        ev = dict(retained=True, name=name, native_area=AREA, native_feature=feature, segment=seg,
                  motion_readback=move, adapter='hole_making/SPOT_DRILLING', native_builder=rec['builder'],
                  tool=rec['tool_id'])
        rows.append(dict(face_tags=[n], native=[dict(name=name, status='CHECKED', attempts=[ev])]))
        moves[name] = dict(single_moves=deepcopy(move))
        blocks.append(f'TOOL PATH/{name},TOOL,D6\nMSYS/{x},0,0,1,0,0,0,1,0\nRAPID\n'
                      'GOTO/0,0,11,0,0,1\nFEDRAT/MMPM,150\nGOTO/0,0,3\nFEDRAT/600\n'
                      'GOTO/0,0,-1\nGOTO/0,0,3\nRAPID\nGOTO/0,0,11\nEND-OF-PATH\n')
    raw = ''.join(blocks).encode()
    state = dict(rows=rows, operations=list(moves), final_verification='original',
                 original=dict(clsf_sha256=hashlib.sha256(raw).hexdigest(), motion=dict(operations=moves)))
    return state, dict(operations=audit), raw, dict(analysis=dict(faces=faces))


def view(audit, index=0):
    return audit['operations'][index]['native'][0]['effective']


def test_guard_checks_active_attempt_before_any_path_exists():
    from WorkbenchRegionPlan import _verify_pending_drill
    state, audit, _, plan = pair()
    attempts = state['rows'][0]['native'][0]['attempts']
    current = attempts[0]
    current.pop('retained')
    current.pop('motion_readback')
    attempts.insert(0, dict(name='SPOT_1', error='earlier rejected tool'))
    _verify_pending_drill('SPOT_1', audit['operations'][0], plan, state)
    with pytest.raises(ValueError, match='计算刀路前孔面核对失败 SPOT_1'):
        _verify_pending_drill('SPOT_1', audit['operations'][1], plan, state)
    current['segment'].pop('explicit_nx_drill')
    with pytest.raises(ValueError, match='计算刀路前孔面核对失败 SPOT_1'):
        _verify_pending_drill('SPOT_1', audit['operations'][0], plan, state)
    current.update(adapter='hole_making/HOLE_MILLING')
    _verify_pending_drill('SPOT_1', dict(record=dict(builder='CylinderMillingBuilder')), plan, state)


def test_missing_builder_points_to_the_exact_drilling_step():
    state, audit, raw, plan = pair()
    del state['rows'][1]['native'][0]['attempts'][0]['native_builder']
    with pytest.raises(ValueError, match='构造器不符 SPOT_2'):
        drill.verify_feeds(state, audit, raw, plan=plan)


@pytest.mark.parametrize('historical', [False, True])
def test_same_name_same_diameter_wrong_wall_is_rejected(historical):
    state, audit, raw, plan = pair()
    original = deepcopy((state, audit, plan))
    assert drill.verify_feeds(state, audit, raw, plan=plan, historical=historical) == 2
    assert (state, audit, plan) == original
    left, right = (view(audit, i)['roles'] for i in (0, 1))
    left['faces'], right['faces'] = right['faces'], left['faces']
    assert drill.verify_feeds(state, audit, raw) == 2  # identical feeds and points
    with pytest.raises(ValueError, match='SPOT_1 .*8100'):
        drill.verify_feeds(state, audit, raw, plan=plan, historical=historical)


@pytest.mark.parametrize('change', [
    lambda w, v, e, f: w.update(radius_mm=3.),  # Ø6 cutter is not the wall
    lambda w, v, e, f: w.update(axis=[1., 0., 0.]),
    lambda w, v, e, f: w.update(sense=1),
    lambda w, v, e, f: w.update(bounds_mm=[float('nan')]*6),
    lambda w, v, e, f: w.update(area='FACES_CYLINDER_2'),
    lambda w, v, e, f: v['fields'].update(model_depth=True),
    lambda w, v, e, f: v['roles'].update(selected_count=True),
    lambda w, v, e, f: v['roles'].update(feature_type='NXHOLE'),
    lambda w, v, e, f: v['roles'].update(selected_count=2, faces=[w, deepcopy(w)]),
    lambda w, v, e, f: v.update(status='unresolved'),
    lambda w, v, e, f: v.pop('roles'),
    lambda w, v, e, f: e['native_feature'].update(face_tag=2),
    lambda w, v, e, f: e['segment'].update(face_tag=2),
    lambda w, v, e, f: f[0].update(point=[0.1, 0., 1.]),
    lambda w, v, e, f: f.append(dict(f[0], tag=999)),
    lambda w, v, e, f: f.clear(),
])
def test_missing_or_ambiguous_evidence_cannot_become_a_legacy_pass(change):
    state, audit, raw, plan = pair()
    v = view(audit)
    ev = state['rows'][0]['native'][0]['attempts'][0]
    change(v['roles']['faces'][0], v, ev, plan['analysis']['faces'])
    for historical in (False, True):
        with pytest.raises(ValueError):
            drill.verify_feeds(state, audit, raw, plan=plan, historical=historical)


@pytest.mark.parametrize('area_only', [False, True])
def test_archived_incomplete_views_remain_pending_and_mixed_eras_fail(area_only):
    state, audit, raw, plan = pair()
    for i in (0, 1):
        native = audit['operations'][i]['native']
        native[2].pop('effective')
        if area_only:
            view(audit, i).pop('roles')
        else:
            native[0].pop('effective')
        with pytest.raises(ValueError):
            drill.verify_feeds(state, audit, raw, plan=plan)
        if i == 0:
            with pytest.raises(ValueError, match='格式不一致'):
                drill.verify_feeds(state, audit, raw, plan=plan, historical=True)
    original = deepcopy(audit)
    assert drill.verify_feeds(state, audit, raw, plan=plan, historical=True) == 0
    assert audit == original
    audit['operations'][0]['native'].clear()
    with pytest.raises(ValueError):
        drill.verify_feeds(state, audit, raw, plan=plan, historical=True)


def test_cross_drilled_tip_requires_both_conical_patches_and_a_fixed_entry():
    """J008-like far extent. It is inside both cones; the entry must not change."""
    state, audit, raw, plan = pair()
    row = state['rows'][0]
    row.update(face_tags=[1, 3, 4], dimensions=dict(cone_face_tags=[3, 4], crossing_face_tags=[5]))
    faces = plan['analysis']['faces']
    related = view(audit)['roles']['faces']
    box = related[0]['bounds_mm']
    box[2] = -10.53787814940061
    faces.append(dict(tag=5, uf_type=16, sense=-1, radius=4., direction=[1., 0., 0.],
                      point=[0., 0., -14.], bounds=[-6., -4., -18., 6., 4., -10.]))
    for tag, y in ((3, -1.6), (4, 1.2)):
        bounds = [-1., y, -10.69, 1., y+.4, -10.2]
        faces.append(dict(tag=tag, uf_type=17, sense=-1, point=[0., 0., -10.45],
                          direction=[0., 0., 1.], bounds=bounds))
        related.append(dict(uf_type=17, sense=-1, area='FACES_BOTTOM', bounds_mm=list(bounds)))
    assert drill.verify_feeds(state, audit, raw, plan=plan) == 2
    for index, value in [(2, -11.), (2, -10.39), (5, .01), (1, -1.66)]:
        old, box[index] = box[index], value
        with pytest.raises(ValueError):
            drill.verify_feeds(state, audit, raw, plan=plan)
        box[index] = old
    related.pop()
    with pytest.raises(ValueError):
        drill.verify_feeds(state, audit, raw, plan=plan)
