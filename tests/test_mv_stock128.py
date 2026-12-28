"""MV stock replay must use the same back-side chain and native IPW parameters."""
import json
import sys
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/p) for p in ('src','runtime/xc','runtime/p08')]
import WorkbenchDatum as datum
import WorkbenchMaterial as material
import WorkbenchMultiside as mv


def example():
    z, back = mv.Z, mv.BACK
    frames = mv.setups(dict(machine='4B', allow_flip=True), (1., 0., 0.))
    for f in frames:
        f['guard_tag'] = f['station']+50
    items = [dict(kind='mv_slot', dimensions=dict(seed_face_tags=[13]))]
    job = dict(axes=[f['axis'] for f in frames], fixtures=frames, items=items, bound_bores={'99': 5})
    order = ['SRC_FRONT', 'hole1', 'hole2', 'SRC_BACK', 'REST_LANDS', 'REST_BOSS']
    paths = [dict(name=name, axis=axis, guard_tag=tag, face_tags=tags, retained=True)
             for name, axis, tag, tags in [('SRC_FRONT', z, 51, []), ('SRC_BACK', back, 52, []),
                                           ('REST_LANDS', back, 52, [13])]]
    records = [dict(id=name, native=[dict(id=351, value=1), dict(id=355, value=.025)],
                    record=dict(builder='CavityMillingBuilder', kind='flat', ipw_check=True,
                                allowance=0., wall_stock=0., floor_stock=0.))
               for name in ['SRC_BACK', 'REST_LANDS']]
    raw = dict(status='MESH_GENERATED', mesh=dict(file_sha256='d'*64))
    receipt = dict(raw, operations=[dict(name=k,status='GENERATED') for k in order[:4]],
                   production_release=False, profile=material.multiside_initial_profile())
    state = dict(operations=order, original_operations=order[:4], multiside=job,
                 final_verification='cleanup', original=raw, auxiliary=paths)
    return state, dict(operations=records), receipt


def replay(state, audit, receipt):
    def read(name, expected):
        if name == 'original/material.json':
            return json.dumps(receipt)
        assert name == 'original/final_ipw.json' and expected == 'd'*64
    return datum._stock_checkpoint(state, read, audit)


def test_exact_3d_ipw_and_legacy_unbound_replay():
    s, a, r = example()
    assert replay(s, a, r) == (4, material.multiside_initial_profile())
    s['multiside'].pop('bound_bores')
    for q in a['operations']:
        q['native'][0]['value'] = 0
        q['native'][1]['value'] = 0.
    assert replay(s, a, r) is None


@pytest.mark.parametrize('defect', ['switch', 'collision', 'missing_min', 'min', 'support', 'guard',
                                   'faces', 'order', 'bound', 'cut', 'profile', 'prefix',
                                   'front', 'side', 'station', 'mode_type', 'empty_strategy',
                                   'wrong_strategy', 'missing_job', 'wall', 'bottom', 'bulk'])
def test_reject_changed_stock_dependencies(defect):
    s, a, r = example()
    rest = a['operations'][1]
    if defect == 'switch': rest['native'][0]['value'] = 0
    if defect == 'collision': rest['record']['ipw_check'] = False
    if defect == 'missing_min': rest['native'].pop()
    if defect == 'min': rest['native'][1]['value'] = .05
    if defect == 'support': s['multiside']['fixtures'][1]['support'] = mv.Z
    if defect == 'guard': s['auxiliary'][2]['guard_tag'] = 51
    if defect == 'faces': s['auxiliary'][2]['face_tags'] = [15]
    if defect == 'order': s['operations'][-2:] = s['operations'][-2:][::-1]
    if defect == 'bound': s['multiside']['bound_bores'] = {}
    if defect == 'cut': s['auxiliary'][2]['retained'] = False
    if defect == 'profile': r['profile']['ipw']['needle_count'] = 4000
    if defect == 'prefix': r['operations'].pop()
    if defect == 'front': s['multiside']['fixtures'][0]['support'] = mv.BACK
    if defect == 'side': s['multiside']['fixtures'][2]['guard_tag'] = 99
    if defect == 'station': s['multiside']['fixtures'][2]['station'] = 47
    if defect == 'mode_type': rest['native'][0]['value'] = True
    if defect == 'empty_strategy': s['multiside']['strategy'] = None
    if defect == 'wrong_strategy': s['multiside']['strategy'] = 'channel'
    if defect == 'missing_job': s.pop('multiside')
    if defect == 'wall': rest['record']['wall_stock'] = .025
    if defect == 'bottom': rest['record']['floor_stock'] = .025
    if defect == 'bulk': rest['record']['allowance'] = .025
    with pytest.raises(ValueError):
        replay(s, a, r)


def trace_case(model='4B'):
    from test_mv_bore_bind128 import case
    from WorkbenchLabels import station
    from WorkbenchFixedReport import setup_label
    plan, job, rows, chain = case(model)
    plan['process_lookup']['context'] = dict(machine=model, allow_flip=True)
    job['items'] = [v for v in plan['process_lookup']['items'] if v['level']=='P5']
    job['bound_bores'] = {str(t): n for n, row in enumerate(rows, 100) for t in row['face_tags']}
    aux, groups, steps, motion = [], [], [], {}
    for frame in job['fixtures']:
        axis, support, n = frame['axis'], frame['support'], frame['station']
        frame['guard_tag'] = n+50
        if n > len(groups):
            title = station('', n, support)
            groups.append(dict(id=title.partition('（')[0], label=title, ordinal=n,
                               support=support, operations=[]))
        def add(name):
            groups[-1]['operations'].append(name)
            steps.append(dict(name=name, axis=setup_label(axis)))
            motion[name] = dict(axis=axis)
            return dict(name=name, axis=axis, guard_tag=n+50, retained=True)
        for key, _ in mv._legacy_mills(axis):
            aux.append(add(key))
        for row, step, _, seg in chain:
            if tuple(seg['axis']) != axis:
                continue
            if support != axis:
                seg['backing'] = support
            row['status'] = 'PATH'
            attempt = add(step['name'])
            # WorkbenchP4Motion records physical backing for indexed drilling.
            if support != axis:
                motion[step['name']]['backing'] = list(support)
            attempt.update(setup_axis=axis, segment=dict(seg),
                           native_feature=dict(feature_tag=0, face_tag=seg['face_tag']))
            step.update(targets=[dict(segment=seg)], attempts=[attempt], status='CHECKED')
    order = [v['name'] for v in steps]
    state = dict(multiside=job, rows=rows, auxiliary=aux, operations=order,
                 final_verification='cleanup', cleanup=dict(motion=dict(operations=motion)))
    info = dict(operations=order, stations=groups, labels={k:k for k in order},
                fixed_axis=dict(steps=steps, setups=[setup_label(a) for a in job['axes']]))
    pre = dict(items=[dict(record=dict(name=name), conditional=False) for name in order])
    return state, plan, info, pre


@pytest.mark.parametrize('model', ['3', '4A', '4B', '4C', '5'])
def test_replay_hole_binding_and_station_ownership(model):
    state, plan, info, pre = trace_case(model)
    assert len(info['stations']) == (2 if model in ('4B', '5') else 3)
    datum._multiview_trace(state, plan, info, pre)
    state['multiside'].pop('bound_bores')
    datum._multiview_trace(state, plan, info, pre)


@pytest.mark.parametrize('defect', [
    'wrong_keys', 'split', 'duplicate', 'bad_tag', 'foreign_wall', 'targets', 'missing_face',
    'machine', 'support', 'wrong_guard', 'backing', 'station_name', 'move_group',
    'step_axis', 'event_axis', 'order', 'missing_job', 'opposed', 'strategy_null'])
def test_reject_changed_hole_or_station_binding(defect):
    state, plan, info, pre = trace_case()
    job = state['multiside']
    bound = job['bound_bores']
    step = state['rows'][1]['native'][0]
    attempt = step['attempts'][0]
    if defect=='wrong_keys': job['bound_bores'] = {'None': 0}
    if defect=='split': bound['12'] = 1000
    if defect=='duplicate': bound['41'] = bound['11']
    if defect=='bad_tag': bound['41'] = True
    if defect=='foreign_wall': attempt['native_feature']['face_tag'] = 11
    if defect=='targets': step['targets'][0]['segment']['face_tag'] = 11
    if defect=='missing_face': plan['nx_feature_recognition']['features'][0]['face_tags'].pop()
    if defect=='machine': plan['process_lookup']['context']['machine'] = '3'
    if defect=='support': job['fixtures'][0]['support'] = mv.BACK
    if defect=='wrong_guard': attempt['guard_tag'] = 51
    if defect=='backing':
        attempt['segment']['backing'] = step['targets'][0]['segment']['backing'] = mv.Z
    if defect=='station_name': info['stations'][1]['id'] = 'OP30_RIGHT'
    if defect=='move_group': info['stations'][0]['operations'].append(info['stations'][1]['operations'].pop(0))
    if defect=='step_axis': info['fixed_axis']['steps'][0]['axis'] = '−Z'
    if defect=='event_axis':
        # Side and back share their physical support, not their cutting axis.
        attempt['axis'] = state['cleanup']['motion']['operations'][step['name']]['axis'] = mv.BACK
    if defect=='order': pre['items'].reverse()
    if defect=='missing_job': state.pop('multiside')
    if defect=='opposed': job['strategy'] = 'opposed'
    if defect=='strategy_null': job['strategy'] = None
    with pytest.raises(ValueError):
        datum._multiview_trace(state, plan, info, pre)


def test_region_sort_preserves_connected_sets_and_does_not_sort_by_tag():
    group = lambda *tags: dict(kind='mv_bevel', face_tags=list(tags))
    face = lambda y: dict(uf_type=22, bounds=[0.,y,0.,10.,y+1.,.5])
    data = {1:face(71.), 2:face(133.), 5:face(13.), 8:face(0.)}
    a = mv.region_faces([group(2,1),group(5,8)], data, ('mv_bevel',))
    b = mv.region_faces([group(8,5),group(1,2)], data, ('mv_bevel',))
    assert a == b == [8,5,1,2]


@pytest.mark.parametrize('model', ['4B', '5'])
@pytest.mark.parametrize('mutation', ['omitted', 'changed'])
def test_indexed_stock_rejects_incomplete_motion_backing(model,mutation):
    state, plan, info, pre = trace_case(model)
    motion = state['cleanup']['motion']['operations']
    rec = next(r for r in motion.values() if 'backing' in r)
    if mutation=='omitted':
        del rec['backing']
    else:
        rec['backing'] = [-v for v in rec['backing']]
    with pytest.raises(ValueError):
        datum._multiview_trace(state, plan, info, pre)
