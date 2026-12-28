"""Logical thread identity and IPW candidate titles. No NX or machine access."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace as Obj

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ('src', 'runtime/xc', 'runtime/p08', 'tests')]
import WorkbenchAutoCam as auto
import WorkbenchPreflight as pf
import WorkbenchPreflightComparison as comparison
import WorkbenchProcess as process
import WorkbenchRegionPlan as regional
import WorkbenchThreads as threads
from WorkbenchCurrentStatusTests import generated
from WorkbenchRegionPlanTests import plan, stage


def schema(name):
    return Draft202012Validator(json.loads((ROOT / 'schemas' / (name + '.schema.json')).read_bytes()))


def pair(monkeypatch, mode='native'):
    order = ['XC_PILOT_001', 'XC_TAP_002']
    spec = {k: dict(subtype=s) for k, s in zip(order, ('DRILLING', 'TAPPING'))}
    if mode == 'key':
        spec = {}
    taken = list(process.titles(order, spec, {}).values()) if mode == 'numbered' else []
    aliases = process.titles(order, spec, {}, taken)
    ops = []
    digest = threads.store.request_digest({})
    for key, role in zip(order, ('pilot', 'tap')):
        rec = dict(schema='xc.thread_chain/1.0', order=order, face_id='F1',
                   stage=role, request_sha256=digest)
        attrs = {} if mode == 'original' else {process.ID: key, process.TRIAL: 'REVIEW'}
        ops.append(Obj(Name=aliases[key] if attrs else key, rec=rec, attrs=attrs,
                       GetStringUserAttribute=lambda k, i, a=attrs: a[k]))
    monkeypatch.setattr(threads, 'resolved', lambda *args: [])
    monkeypatch.setattr(threads, 'load', lambda *args: dict(bindings=[dict(face_id='F1', request={})]))
    monkeypatch.setattr(threads.store, 'read', lambda o, k: o.rec)
    return ops


@pytest.mark.parametrize('mode', ['original', 'native', 'key', 'numbered'])
def test_thread_pair_preserves_raw_identity_and_simulation_only(monkeypatch, mode):
    ops = pair(monkeypatch, mode)
    before = deepcopy([vars(o) for o in ops])
    result = threads.verify_program(None, ops, None, None)
    assert result == dict(status='BOUND_CHAIN_MATCHED', holes=1, chains=1,
                          physical_thread_fit_verified=False, production_release=False)
    assert before == [vars(o) for o in ops]


@pytest.mark.parametrize('bad', ['stale', 'id', 'trial', 'lost', 'duplicate', 'wrong_role',
                                 'stage', 'swapped', 'gap', 'mixed', 'raw_renamed', 'bad_suffix'])
def test_thread_pair_does_not_accept_spoofed_labels_or_changed_order(monkeypatch, bad):
    ops = pair(monkeypatch, 'original' if bad == 'raw_renamed' else 'native')
    first, last = ops
    if bad == 'stale':
        last.rec['request_sha256'] = '0' * 64
    if bad == 'id':
        first.attrs[process.ID] += '_OTHER'
    if bad == 'trial':
        first.attrs.pop(process.TRIAL)
    if bad == 'lost':
        first.attrs.pop(process.ID)
    if bad == 'duplicate':
        ops.append(Obj(Name=first.attrs[process.ID], rec=None))
    if bad == 'wrong_role':
        first.Name = 'MILL（铣削）'
    if bad == 'bad_suffix':
        first.Name = 'DRILL_00（钻孔）'
    if bad == 'stage':
        first.rec['stage'] = 'tap'
    if bad == 'swapped':
        ops.reverse()
    if bad == 'gap':
        ops.insert(1, Obj(Name='OTHER', rec=None))
    if bad == 'mixed':
        first.Name = first.attrs[process.ID]
        first.attrs.clear()
    if bad == 'raw_renamed':
        first.Name = 'DRILL（钻孔）'
    with pytest.raises(ValueError):
        threads.verify_program(None, ops, None, None)


def existing(*names):
    setup = Obj(Tag=1, CAMOperationCollection=[Obj(Name=n) for n in names], CAMGroupCollection=[])
    return Obj(CAMSetup=setup, GetStringUserAttribute=lambda k, i: '')


@pytest.mark.parametrize('through,base', [(False, 'RESTBOTH（底侧补铣）'), (True, 'SLOTWALL（通槽修壁）')])
def test_candidate_retains_semantics_and_occupied_suffix(through, base):
    args = plan()
    frame = args[2][3][0]
    frame['stages'].append(stage())
    if through:
        frame.update(kind='through_capsule_slot', dimensions=dict(width_mm=10))
    pre, groups = regional.project(existing(base), *args)
    schema('xc_preflight').validate(pre)
    row = pre['items'][-1]
    title = row['candidate_label']
    assert title == base.replace('（', '_01（')
    assert title == next(iter(pf.candidate_rows(groups, pre, (base,)).values()))[-1][0]
    original = deepcopy(pre)
    result = comparison.compare(pre, dict(operations=[]))
    schema('xc_preflight_comparison').validate(result)
    skipped = result['items'][-1]
    assert skipped['id'] == 'REST_FLOOR_01' and skipped['label'] == title
    assert skipped['status'] == 'conditional_not_executed' and skipped['actual_index'] is None
    assert not result['production_release'] and pre == original
    pre['items'][0]['candidate_label'] = title
    assert not schema('xc_preflight').is_valid(pre)
    with pytest.raises(ValueError):
        comparison.compare(pre, dict(operations=[]))


def test_numbered_candidate_collision_never_steals_executed_identity():
    keys = ['REST_SLOT_%02d' % n for n in (1, 2, 3)]
    pre = dict(items=[dict(record=dict(name=k), conditional=True,
                           assessment=dict(errors=[], review=[])) for k in keys])
    comparison.bind_conditionals(pre, None)
    actual = process.titles(keys[1:], {}, {})
    results = dict(operations=[dict(id=k, label=v, record=dict(name=k),
                                    assessment=dict(errors=[], review=[])) for k, v in actual.items()])
    result = comparison.compare(pre, results)
    first, *retained = result['items']
    assert first['label'] == pre['items'][0]['candidate_label'] + ' · 未执行 [REST_SLOT_01]'
    assert first['actual_index'] is None and result['summary']['conditional_not_executed'] == 1
    assert [(r['id'], r['label']) for r in retained] == list(actual.items())
    assert len({r['label'] for r in result['items']}) == 3
    pre['items'][1]['candidate_label'] = pre['items'][0]['candidate_label']
    with pytest.raises(ValueError):
        comparison.compare(pre, results)


def test_historical_ambiguous_floor_never_invents_region():
    pre = dict(items=[dict(record=dict(name='REST_FLOOR_01', subtype='CAVITY_MILL'),
                           conditional=True, assessment=dict(errors=[], review=[]))])
    row, = comparison.compare(pre, dict(operations=[]))['items']
    assert '（待核工序）' in row['label'] and row['id'] == 'REST_FLOOR_01'


def test_verified_candidate_label_outlives_dialog_preview(tmp_path):
    info = generated(tmp_path)
    assert '（待核工序）' in auto._generated_rows(tmp_path, info, {})[-1][0]
    path = tmp_path / 'preflight_comparison.json'
    data = json.loads(path.read_bytes())
    item, = [v for v in data['items'] if v['conditional']]
    for label, expected in [('C', 'WALL（修壁）'), ('SLOTWALL（通槽修壁）', 'SLOTWALL（通槽修壁）')]:
        item['label'] = label
        raw = json.dumps(data).encode()
        path.write_bytes(raw)
        info['comparison_sha256'] = hashlib.sha256(raw).hexdigest()
        assert auto._generated_rows(tmp_path, info, {'C':'WALL（修壁）'})[-1] == (expected, '本次未执行 · C')
    assert auto._generated_rows(tmp_path, info, {})[-1] == ('SLOTWALL（通槽修壁）', '本次未执行 · C')


def test_rest_candidate_reserves_manual_group_label_across_recalculation(tmp_path):
    import WorkbenchStations as stations
    args = plan()
    args[2][3][0]['stages'].append(stage())
    part = existing('RESTBOTH_01（底侧补铣）')
    part.CAMSetup.CAMGroupCollection.append(Obj(Tag=42, Name=' restboth（底侧补铣） '))
    pre, groups = regional.project(part, *args)
    occupied = stations.PreviewNames(part).occupied
    labels = pf.candidate_rows(groups, pre, occupied)
    last = pre['items'][-1]
    title = 'RESTBOTH_02（底侧补铣）'
    assert last['candidate_label'] == title == next(iter(labels.values()))[-1][0]
    key = last['record']['name']
    data = json.dumps(pre, ensure_ascii=False).encode()
    (tmp_path/'preflight.json').write_bytes(data)
    state = dict(preflight=pre['summary'], preflight_sha256=hashlib.sha256(data).hexdigest())
    reserved = stations.operation_reservations(part.CAMSetup, ['RESTBOTH_01（底侧补铣）'], {42})
    entries = dict(next(iter(groups.values())))
    assert process.scheduled_titles(tmp_path, state, [key], entries, reserved)[key] == title
    pending = comparison.compare(pre, dict(operations=[]))['items'][-1]
    assert pending['label'] == title and pending['status'] == 'conditional_not_executed'
