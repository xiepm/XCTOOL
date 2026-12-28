"""No NX required. Conditional finish and isolated rollback against a real CSV chain."""
from copy import deepcopy
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from WorkbenchFrameRankingTests import plan, lookup
import WorkbenchCsvFrame as frame
import WorkbenchCsvMilling as milling
import WorkbenchCsvPocket as pk
import WorkbenchCurrent as current
import WorkbenchRecut as rest


@pytest.fixture
def case(plan):
    plan['process_lookup'] = lookup(plan)
    row, = frame.selection(plan['process_lookup'])
    values = dict(LENGTH=28., WIDTH=14., DEPTH=4., RADIUS=6., BOTTOM_RADIUS=0.,
                  X_POSITION=0., Y_POSITION=0., Z_POSITION=10.,
                  X_ORIENTATION_D=0., Y_ORIENTATION_D=0., Z_ORIENTATION_D=-1.)
    observation = dict(mode='Parametric', type='POCKET_RECTANGULAR_STRAIGHT',
                       parameters=dict(values=values, errors=[]))
    plan['nx_feature_recognition'] = dict(status='ok', restored=True, direction=[0, 0, 1],
        features=[dict(face_tags=row['face_tags'], observations=[observation])])
    return plan, row


def test_finish_is_conditional_and_separate(case):
    plan, row = case
    frozen = deepcopy(plan)
    extra, = frame.bound_finishes(plan, [row])
    assert plan == frozen
    assert extra == dict(name='REST_FLOOR_01', derived_from='CV_01_03', tool=pk.uid(row['stages'][-1]),
                         feature='F1', axis=[0., 0., 1.], face_tags=list(range(7, 16)),
                         region='型腔底侧零余量精修')


@pytest.mark.parametrize('fault', ['unproven', 'shift', 'alias', 'different', 'stock', 'pair'])
def test_no_cross_application(case, fault):
    plan, row = case
    if fault == 'unproven':
        plan['nx_feature_recognition']['restored'] = False
    if fault == 'shift':
        plan['nx_feature_recognition']['features'][0]['observations'][0]['parameters']['values']['Z_POSITION'] = 9.
    if fault == 'alias':
        row['stages'][-1]['equivalent'] = dict(target='other')
    if fault == 'different':
        row['stages'][0]['row_sha256'] = 'other'
    if fault == 'stock':
        row['stages'][-1]['parameter_source']['floor_stock'] = '0.2'
    assert frame.bound_finishes(plan, [row, row] if fault == 'pair' else [row]) == []


@pytest.fixture
def state(case):
    _, row = case
    proof = dict(allowances=dict(PartStock=0., FloorStock=0., WallStock=0., CheckStock=0.),
                 matched=True, passed=True, guard_tags=[23], part_tags=[22], source_sha256='path',
                 gouge=dict(holder_collisions=0, gouges=0))
    check = dict(completed=True, native_status='Checked', holder_collisions=0, gouges=0,
                 diagnostics=dict(execution_observed=True, codes=[]), check_scope=dict(holder_requested=True))
    a = dict(area=[7], part=[22], auto_wall=True, walls=[], walls_only=False, same_stock=False,
             top_offset=0., bottom_offset=0., offset=0., side_stock=.05, floor_stock=.01, cut_feed=1200.)
    steps = [dict(name='CV_01_%02d' % i, feature='F1', source=t, retained=True, length=1.,
                  tool=pk.uid(t), builder=t['nx_builder'], geom_tags=[7], full=deepcopy(proof),
                  gouge=deepcopy(check), prior=dict(a), actual=dict(a), clsf_sha256='path')
             for i, t in enumerate(row['stages'], 1)]
    names = [e['name'] for e in steps]
    motion = dict(operations={name: dict(clear=True, nominal_centerline=True) for name in names}, unresolved=[])
    scan = dict(offset_mm=.18, mesh_sha256='mesh', sample_count=15, stock=0, missing=0,
                boundary_or_nonmanifold_edges=0, faces={str(i): dict(count=1, stock=[], missing=[]) for i in range(1, 16)})
    return dict(original=dict(motion=motion, residual=scan, mesh=dict(file_sha256='mesh'), status='MESH_GENERATED'),
                csv_frame=dict(steps=steps, planned=3), rows=[], operations=list(names),
                final_verification='original', original_operations=names)


def test_compensation_is_bound_to_register_and_guard(state):
    parent = state['csv_frame']['steps'][-1]
    tool = dict(parameters=dict(TlNumberBuilder=3, TlAdjRegBuilder=3, TlDiameterBuilder=6.),
                assembly=dict(native_verified=True, builder_readback_matches=True),
                source_id=parent['tool'], source_name='E6', source_metadata=dict(source_id=parent['tool']))
    lines = ['LOAD/TOOL,3,ADJUST,3', 'FEDRAT/1200.', 'CUTCOM/LEFT,3,XYPLAN', 'GOTO/1,1,1', 'CUTCOM/OFF']
    assert milling.finish_register(lines, parent, tool) == 3
    with pytest.raises(ValueError):
        milling.finish_register([s.replace('LEFT,3', 'LEFT,2') for s in lines], parent, tool)
    with pytest.raises(ValueError):
        milling.finish_register(lines[:-1], parent, tool)
    parent['full']['guard_tags'] = []
    with pytest.raises(ValueError):
        milling.finish_register(lines, parent, tool)


@pytest.mark.parametrize('fault', [None, 'parent', 'wrong_area', 'register', 'fine', 'mesh', 'missing', 'holder'])
def test_trial_only_clears_on_verified_derived_pass(case, state, monkeypatch, tmp_path, fault):
    plan, row = case
    steps = state['csv_frame']['steps']
    parent = steps[-1]
    if fault == 'parent':
        parent['prior']['floor_stock'] = 0.
    frozen = deepcopy(steps)
    nx = Mock()
    nx.UF.UFSession.GetUFSession().Param.AskIntValue.return_value = int(fault == 'register')
    ops = [Mock(Name=n) for n in state['operations']]
    ctx = dict(setup=Mock(), part=Mock(), body=Mock(), fixtures=[])

    def configure(ctx, nx, item, source, ev):
        assert item == row and source == parent['source']
        ev.update(builder=parent['builder'], geom_tags=[7],
                  actual=dict(parent['actual'], area=[8 if fault == 'wrong_area' else 7], side_stock=0., floor_stock=0.))
        return Mock(Name=ev['name'])

    def verify(ctx, ops, nx, folder, phase, result):
        assert phase == 'cleanup'
        after = result[phase] = deepcopy(result['original'])
        after['motion']['operations'][ops[-1].Name] = dict(clear=True)
        if fault == 'mesh':
            after['residual']['boundary_or_nonmanifold_edges'] = 1
        if fault == 'missing':
            after['residual']['missing'] = 1

    monkeypatch.setattr(frame, 'configure', configure)
    monkeypatch.setattr(frame.mat, 'valid_path', lambda op: True)
    monkeypatch.setattr(frame.qc, 'sha', lambda path: 'path')
    monkeypatch.setattr(frame.qc, 'check_import', lambda *a: deepcopy(parent['full']))
    monkeypatch.setattr(frame.p4, 'checked_path', lambda *a: dict(length=2.,
        gouge=dict(parent['gouge'], holder_collisions=int(fault == 'holder'))))
    monkeypatch.setattr(frame.p4, 'verify', verify)
    monkeypatch.setattr(rest, 'fine', lambda folder, phase, raw:
                        dict(raw, offset_mm=.06, stock=int(phase == 'cleanup' and fault == 'fine')))
    assert list(current.finish_allowances(state))
    rest.recut(ctx, nx, tmp_path, state, ops, plan, {}, lambda: None)
    assert steps == frozen
    if fault:
        assert list(current.finish_allowances(state))
        assert state['operations'] == state['original_operations'] and len(ops) == 3
        assert state['final_verification'] == 'original' and not state.get('auxiliary')
        if fault == 'parent':
            assert state['planar_recut']['status'] == 'review'
        else:
            nx.Session.GetSession().UndoToMark.assert_called_once()
            assert state['planar_recut']['status'] == 'rolled_back'
        return
    assert not list(current.finish_allowances(state))
    assert len(ops) == 4 and state['final_verification'] == 'cleanup'
    assert state['auxiliary'][0]['derived_from'] == parent['name']
    assert 'source' not in state['auxiliary'][0]
    state['planar_recut']['after'][1]['mesh'] = 'unrelated'
    assert list(current.finish_allowances(state))
