"""CSV rest machining, with genuine registered rows and synthetic NX readbacks."""
from copy import deepcopy
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from WorkbenchFrameRankingTests import plan
from WorkbenchFrameFinishTests import case, state
import WorkbenchCsvFrame as frame
import WorkbenchCsvPocket as pocket
import WorkbenchDatum as datum
import WorkbenchRecut as rest
import WorkbenchRegions as regions


def chain(block):
    original = frame._bound_rows(pocket.MAIN_TABLE)
    for n, (line, key, values) in sorted(original.items()):
        if line != block:
            continue
        _, sub, builder, sha, tool = pocket.STAGES[key]
        yield dict(title=sub, template=values['template'], subtype=sub, tool=tool, line=n,
                   nx_subtype=True, unique_tool=True, csv_sha256=pocket.MAIN_TABLE, row_sha256=key,
                   process_type=values['process_type'], native_sha256=sha, nx_builder=builder,
                   parameter_source=deepcopy(values), parameters_applied=False)


@pytest.fixture
def batch(state):
    seed = state['csv_frame']['steps'][-1]
    steps, children = [], []
    for i, block in enumerate((1115, 1132), 1):
        floor = i * 10
        faces = list(range(floor, floor + 9))
        for j, source in enumerate(chain(block), 1):
            entry = deepcopy(seed)
            entry.update(name='CV_%02d_%02d' % (i, j), feature='Pocket%d' % i, source=source,
                         builder=source['nx_builder'], tool=pocket.uid(source),
                         geom_tags=[floor] if source['process_type'] == '503' else faces)
            entry['actual']['area'] = entry['geom_tags']
            steps.append(entry)
        child = deepcopy(steps[-1])
        del child['source']
        child.update(name='REST_FLOOR_%02d' % i, axis=[0., 0., 1.], face_tags=list(faces),
                     derived_from=steps[-1]['name'], region='型腔底侧零余量精修')
        child['actual'].update(side_stock=0., floor_stock=0.)
        children.append(child)
    for i, e in enumerate(steps + children):
        e['clsf_sha256'] = e['full']['source_sha256'] = '%064x' % (i + 1)
    names = [e['name'] for e in steps]
    state['csv_frame'].update(steps=steps, planned=len(steps), production_release=False)
    state['original']['motion']['operations'] = {n: dict(clear=True, nominal_centerline=True) for n in names}
    cleanup = deepcopy(state['original'])
    cleanup['motion']['operations'].update({e['name']: dict(clear=True) for e in children})
    scans = [dict(offset_mm=d, samples=15, mesh='mesh', stock=0, missing=0, edges=0) for d in (.18, .06)]
    state.update(operations=names + [e['name'] for e in children], original_operations=names,
                 auxiliary=children, retained_repair_count=len(children), cleanup=cleanup, final_verification='cleanup',
                 planar_recut=dict(status='clear', final=[0, 0], before=scans, after=deepcopy(scans)))
    return state


def test_multiple_parents_and_reopen_order(batch, monkeypatch):
    steps = batch['csv_frame']['steps']
    children = batch['auxiliary']
    parents = [steps[4], steps[8]]
    assert frame._bound_parents(batch) == parents
    assert all(regions.closes_allowance(batch, e) for e in parents)
    assert not regions.closes_allowance(batch, steps[3])
    rows = [dict(kind='rounded_rectangular_pocket', state='csv', feature_id=e['feature'],
                 stages=[s['source'] for s in steps if s['feature'] == e['feature']]) for e in parents]
    # Search order may differ from NX's geometric order.
    model = dict(process_lookup=dict(items=rows[::-1]))
    monkeypatch.setattr(frame, 'ordered', lambda p: rows)
    expected = [{k: e[k] for k in ('name', 'derived_from', 'face_tags', 'feature', 'tool', 'axis', 'region')}
                for e in children]
    monkeypatch.setattr(frame, 'bound_finishes', lambda p, q: expected if q == rows else [])
    entries = {e['name']: e for e in steps + children}
    assert list(datum._independent_csv(batch, model, entries, lambda *a: None)) == batch['original_operations']
    expected[1]['derived_from'] = parents[0]['name']
    with pytest.raises(ValueError):
        datum._independent_csv(batch, model, entries, lambda *a: None)


@pytest.mark.parametrize('fault', [
    'reverse', 'interleave', 'foreign', 'alias', 'other_source', 'key', 'fields', 'parent', 'region',
    'reorder', 'extra', 'tool', 'unresolved', 'duplicate', 'replay', 'depth', 'claim', 'overlap',
])
def test_one_fault_keeps_all_allowances(batch, fault):
    steps, children = batch['csv_frame']['steps'], batch['auxiliary']
    parent = steps[4]
    if fault == 'reverse':
        children.reverse()
    if fault == 'interleave':
        steps[2], steps[6] = steps[6], steps[2]
        batch['original_operations'] = [s['name'] for s in steps]
    if fault == 'foreign':
        batch['operations'].append('Outside')
    if fault == 'alias':
        steps[6]['source']['equivalent'] = dict(target='alias')
    if fault == 'other_source':
        steps[6]['source']['csv_sha256'] = '0' * 64
    if fault == 'key':
        steps[6]['source']['row_sha256'] = steps[2]['source']['row_sha256']
    if fault == 'fields':
        steps[6]['source']['parameter_source']['side_stock'] = '0'
    if fault == 'parent':
        children[1]['derived_from'] = parent['name']
    if fault == 'region':
        children[1]['face_tags'][2] = 87
    if fault == 'reorder':
        steps[1]['source'], steps[2]['source'] = steps[2]['source'], steps[1]['source']
    if fault == 'extra':
        batch['rows'].append({'name': 'UserOp'})
    if fault == 'tool':
        children[1]['tool'] = 'other'
    if fault == 'unresolved':
        batch['cleanup']['motion']['unresolved'] = ['other']
    if fault == 'duplicate':
        children[1]['name'] = children[0]['name']
    if fault == 'replay':
        children[1]['full']['source_sha256'] = steps[-1]['clsf_sha256']
    if fault == 'depth':
        children[1]['actual']['bottom_offset'] = .01
    if fault == 'claim':
        children[1]['source'] = steps[-1]['source']
    if fault == 'overlap':
        steps[5]['geom_tags'][2] = 12
        children[1]['face_tags'][2] = 12
    assert not regions.closes_allowance(batch, parent)


@pytest.mark.parametrize('fail_second', [False, True])
def test_atomic_recut(batch, monkeypatch, fail_second):
    steps = batch['csv_frame']['steps']
    frozen = deepcopy(steps)
    children = batch.pop('auxiliary')
    after = batch.pop('cleanup')
    initial = batch['original_operations']
    batch.update(operations=list(initial), final_verification='original', retained_repair_count=0)
    batch['planar_recut'] = dict(before=batch['planar_recut']['before'])
    rows = [dict(kind='rounded_rectangular_pocket', state='csv', feature_id=e['feature'],
                 dimensions=dict(seed_face_tags=e['geom_tags']),
                 stages=[s['source'] for s in steps if s['feature'] == e['feature']]) for e in children]
    model = dict(process_lookup=dict(items=rows[::-1]))
    monkeypatch.setattr(frame, 'ordered', lambda p: rows)
    expected = [{k: e[k] for k in ('name', 'derived_from', 'face_tags', 'feature', 'tool', 'axis', 'region')}
                for e in children]
    monkeypatch.setattr(frame, 'bound_finishes', lambda p, q: expected if q == rows else [])
    monkeypatch.setattr(rest, 'scope', lambda p: set())
    monkeypatch.setattr(rest, 'fine', lambda _, phase, raw: dict(raw, offset_mm=.06))
    monkeypatch.setattr(frame.mat, 'valid_path', lambda op: True)
    monkeypatch.setattr(frame.qc, 'sha', lambda path: data[path.stem]['clsf_sha256'])
    data = {e['name']: e for e in children}

    def configure(ctx, nx, row, source, ev):
        assert source == row['stages'][-1] and ev['feature'] == row['feature_id']
        child = data[ev['name']]
        ev.update({k: child[k] for k in ('builder', 'actual', 'geom_tags')})
        return Mock(Name=ev['name'])

    def replay(part, nx, op, *args):
        proof = deepcopy(data[op.Name]['full'])
        if fail_second and op.Name == children[1]['name']:
            proof['passed'] = False
        return proof

    monkeypatch.setattr(frame, 'configure', configure)
    monkeypatch.setattr(frame.qc, 'check_import', replay)
    monkeypatch.setattr(frame.p4, 'checked_path', lambda ctx, nx, op: dict(length=2., gouge=data[op.Name]['gouge']))
    monkeypatch.setattr(frame.p4, 'verify', lambda *args: batch.update(cleanup=after))
    nx = Mock()
    nx.UF.UFSession.GetUFSession().Param.AskIntValue.return_value = 0
    ctx = dict(setup=Mock(), part=Mock(), body=Mock(), fixtures=[])
    ops = [Mock(Name=n) for n in initial]
    before = [batch['original']['residual']] * 2
    assert frame.finish_bound_pocket(ctx, nx, Path('.'), batch, ops, model, lambda: None, before)
    assert steps == frozen
    assert [o.Name for o in ops] == batch['operations']
    if fail_second:
        nx.Session.GetSession().UndoToMark.assert_called_once()
        assert not batch['auxiliary'] and batch['operations'] == initial
        assert batch['final_verification'] == 'original' and batch['planar_recut']['status'] == 'rolled_back'
    else:
        assert batch['operations'] == initial + list(data)
        assert all(regions.closes_allowance(batch, e) for e in (steps[4], steps[-1]))


def test_original_pocket_dynamic_register(batch):
    import WorkbenchCsvMilling as mill
    src = next(e for e in batch['csv_frame']['steps'] if e['source']['line'] == 1127)
    src['actual'].update(depth_per_cut=2., spindle_rpm=8000., cut_feed=1200.)
    src['writes'] = dict(top_offset=0., bottom_offset=0.)
    tool = dict(parameters=dict(TlNumberBuilder=6, TlAdjRegBuilder=6, TlDiameterBuilder=4.),
                assembly=dict(native_verified=True, builder_readback_matches=True), source_id=src['tool'],
                source_metadata=dict(source_id=src['tool']), source_name='E4')
    lines = ['LOAD/TOOL,6,ADJUST,6', 'FEDRAT/1200.', 'CUTCOM/LEFT,6,XYPLAN', 'GOTO/1,1,1', 'CUTCOM/OFF']
    assert mill.finish_register(lines, src, tool) == 6
    for bad in [lines[:-1], lines[:2]+['CUTCOM/LEFT,5,XYPLAN']+lines[3:],
                ['LOAD/TOOL,6,ADJUST,5']+lines[1:]]:
        with pytest.raises(ValueError):
            mill.finish_register(bad, src, tool)
    for change in (lambda x:x.update(geom_tags=[3]),lambda x:x['source'].update(line=1126),
                   lambda x:x['source'].update(row_sha256='1'*64),lambda x:x.update(tool='dummy'),
                   lambda x:x['source']['parameter_source'].update(tool_name='E6'),
                   lambda x:x['actual'].update(walls_only=True)):
        bad = deepcopy(src)
        change(bad)
        assert not mill._pocket_wall(bad)
        with pytest.raises(ValueError):
            mill.bound_25d(bad)
