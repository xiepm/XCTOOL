"""The IPW may discard attempts, never transfer their identities to later cuts."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ('src', 'runtime/xc', 'runtime/p08', 'tests')]
import WorkbenchAutoCam as auto
import WorkbenchIndexed as indexed
import WorkbenchLabels as captions
import WorkbenchNativeDrill as native
import WorkbenchPreflight as pf
import WorkbenchProcess as process
import WorkbenchRegionPlan as rp
import WorkbenchWeb as web
from WorkbenchRecalculateTests import rig
from WorkbenchRegionPlanTests import plan, stage
from WorkbenchWebTests import fixture
from test_conditional_names131 import existing


def schedule(occupied=(), through=True, count=11):
    args = plan()
    frames = args[2][3]
    frame, = frames
    frame['stages'].append(stage())
    if through:
        frame.update(kind='through_capsule_slot', dimensions=dict(width_mm=10))
    frames[:] = [dict(deepcopy(frame), feature_id='F%d' % n) for n in range(1, count + 1)]
    pre, groups = rp.project(existing(*occupied), *args)
    preview = pf.candidate_rows(groups, pre, occupied)
    axis, = groups
    entries = dict(groups[axis])
    aliases = dict(zip(entries, (name for name, text in preview[axis]), strict=True))
    return pre, entries, aliases


@pytest.mark.parametrize('through,keep,occupied', [
    (True, [1, 2, 5, 6, 9], ()),       # T06 retained the fifth, sixth and ninth wall pass
    (False, [2, 3], ()),               # W03 skipped the first bottom + side pass
    (False, [3, 4], ('RESTBOTH_02（底侧补铣）',)),
    (True, [5], ('slotwall_01（通槽修壁）',)),  # the last candidate must not lose its suffix
    (True, [], ()),
])
def test_retained_serial_is_shared_by_preview_clsf_receipt_and_generated_rows(
        tmp_path, through, keep, occupied):
    pre, entries, aliases = schedule(occupied, through)
    retained = {'REST_FLOOR_%02d' % n for n in keep} | {'REST_TOP', 'REST_WALLS'}
    items = [item for item in pre['items'] if not item['conditional'] or item['record']['name'] in retained]
    names = [item['record']['name'] for item in items]
    state = {}
    rp.seal(pre, tmp_path, state)
    mapping = process.scheduled_titles(tmp_path, state, names, {k:entries[k] for k in names}, occupied)
    assert list(mapping) == names
    assert mapping == {k:aliases[k] for k in names}
    assert set(mapping.values()).isdisjoint(occupied)
    if through and 5 in keep and not occupied:
        assert mapping['REST_FLOOR_05'] == 'SLOTWALL_05（通槽修壁）'

    def cls(keys):
        return ''.join('TOOL PATH/' + k + ',TOOL,T1\nGOTO/0,0,0\n' for k in keys).encode()

    assert process.verify_headers(cls(names), cls(mapping.values()), mapping) == 'utf8'
    rows = [dict(id=k, label=mapping[k], record=r['record'], assessment=r['assessment'])
            for k,r in zip(names, items, strict=True)]
    summary = dict(count=len(names))
    audit = dict(operations=rows, production_release=False, summary=summary)
    raw = json.dumps(audit).encode()
    (tmp_path / 'parameters.json').write_bytes(raw)
    group = dict(id='OP10_FRONT', ordinal=1, label='OP10_FRONT（正面装夹）', support=[0,0,1], operations=names)
    info = dict(program=dict(label='XC_PROGRAM（加工程序）'), stations=[group], labels=mapping,
                operations=names, parameter_summary=summary, parameters_sha256=hashlib.sha256(raw).hexdigest(),
                production_release=False)
    process.compare_schedule(tmp_path, state, audit, info)
    check = json.loads((tmp_path / 'preflight_comparison.json').read_bytes())
    assert {v['id']:v['label'] for v in check['items']} == aliases
    assert all((v['actual_index'] is None) == (v['id'] not in mapping) for v in check['items'])
    shown = auto._generated_rows(tmp_path, info, {})
    assert [name for name,_ in shown[2:2+len(mapping)]] == list(mapping.values())
    skipped = [(title, note) for title,note in shown if note.startswith('本次未执行')]
    assert len(skipped) == len(aliases) - len(names)
    assert all(aliases[note.split(' · ')[-1]] == title for title,note in skipped)


@pytest.mark.parametrize('fault', ['occupied', 'duplicate', 'changed_role', 'damaged', 'incomplete'])
def test_reserved_titles_fail_closed(tmp_path, fault):
    pre, entries, aliases = schedule(count=2)
    key = 'REST_FLOOR_02'
    row = next(v for v in pre['items'] if v['record']['name'] == key)
    occupied = ()
    if fault == 'occupied':
        occupied = [aliases[key].lower()]
    elif fault == 'duplicate':
        row['candidate_label'] = aliases['REST_FLOOR_01']
    elif fault == 'changed_role':
        entries[key] = dict(feature='F2', derived_from='CV_02_02', region='底侧零余量精修')
    elif fault == 'incomplete':
        row.pop('candidate_label')
    state = {}
    rp.seal(pre, tmp_path, state)
    if fault == 'damaged':
        (tmp_path / 'preflight.json').write_bytes(b'{}')
    with pytest.raises(ValueError):
        process.scheduled_titles(tmp_path, state, [key], entries, occupied)


def test_old_preflight_without_candidate_titles_keeps_original_assignment(tmp_path):
    pre, entries, _ = schedule(count=3)
    for item in pre['items']:
        item.pop('candidate_label', None)
    state = {}
    rp.seal(pre, tmp_path, state)
    names = ['REST_FLOOR_02', 'REST_FLOOR_03']
    old = process.titles(names, entries, state)
    assert old[names[0]] == 'SLOTWALL_01（通槽修壁）'
    assert process.scheduled_titles(tmp_path, state, names, entries) == old


def test_recalculation_never_names_existing_operations_again(rig, monkeypatch):
    def reject(*args, **kwargs):
        raise AssertionError('Existing CAM names must be replayed from the sealed receipt')
    monkeypatch.setattr(process, 'scheduled_titles', reject)
    monkeypatch.setattr(process, 'titles', reject)
    assert rig.run() == ('MCS_MAIN', 3)
    assert rig.calls == ['generate']


@pytest.mark.parametrize('axis', list(web.END))
@pytest.mark.parametrize('machine', ['3', '4A', '4B', '4C', '5'])
def test_web_axes_and_drill_templates_without_nx_registration(monkeypatch, axis, machine):
    import WorkbenchOriginal as original
    monkeypatch.setattr(original, 'register', lambda *a: pytest.fail('NX registration during preview'))
    p, job, side = fixture(bool(axis[0]))
    layout = web.plan(p, job, side)
    # Reversing the opening swaps the front/rear tool vectors. The two
    # perpendicular root directions remain tied to the same physical supports.
    layout.update(side_axis=list(axis), rear_axis=[-v for v in axis])
    frames = indexed.placements(dict(machine=machine, allow_flip=True), web.axes(layout), ordered=True)
    assert [v["axis"] for v in frames] == web.axes(layout)
    p['config'].update(spindle_rpm=3000, cut_feed=600, approach_feed=120, retract_feed=300,
                       depth_per_cut=1., stepover=2.)
    def tool(name, kind):
        return dict(name=name, sourcekind=kind, teeth=2, selected_id='test:' + name,
                    dimensions_mm=dict(D=6., R=0., FL=50., L=75.))
    job.update(web=layout, holes=[], axes=[f['axis'] for f in frames], fixtures=frames,
               cuts={t:tool(t, 'flat') for t in ('D6-精','D6-粗')})
    source = dict(feature_id='H_002', kind='radial_through_bore')
    target = dict(axis=list(axis), center=[0.,0.,0.], diameter=6., depth=8.)
    steps = [(target,'SPOT_DRILLING',tool('D6-spot','drill'),1.),
             (target,'DRILLING',tool('D6-drill','drill'),8.)]
    monkeypatch.setattr(indexed, 'hole_jobs', lambda *a: [(source,target,steps)])
    groups = {}
    pre = pf.candidate_check(None, p, job, preview=groups)
    schema = json.loads((ROOT / 'schemas' / 'xc_preflight.schema.json').read_bytes())
    from jsonschema import Draft202012Validator
    Draft202012Validator(schema).validate(pre)
    rows = pf.candidate_rows(groups, pre)
    # Returning after a different support is a new setup, even on the same face.
    from itertools import groupby
    visits = [support for support, _ in groupby(f['support'] for f in frames)]
    assert len(visits) == len({captions.station('',f['station'],f['support']) for f in frames})
    assert [f['station'] for f in frames] == [
        1 + sum(a['support'] != b['support'] for a,b in zip(frames[:i],frames[1:i+1]))
        for i in range(len(frames))]
    expected = {}
    for frame in frames:
        vector = frame['axis']
        for name,cutter,tags in web.passes(layout, vector):
            ev = {}
            web.apply(job, name, job['cuts'][cutter], dict(axis=vector, face_tags=tags), ev)
            expected[name] = ev
    titles = process.titles(list(expected), expected, {})
    digest = indexed.hole_template()['sha256']
    drills = []
    for vector, operations in groups.items():
        for (key, entry), (title, detail) in zip(operations, rows[vector], strict=True):
            if key in expected:
                assert titles[key] == title
                assert 'MosmHole' not in detail
                continue
            assert vector == axis and entry['stage']['native_sha256'] == digest
            kind = entry['stage']['subtype']
            assert 'MosmHole（模圣孔加工） · #' + digest[:8].upper() in detail
            assert 'NX 拟用 · HoleMaking（孔加工） / ' + captions.subtype(native.adapter_subtype(kind)) in detail
            assert 'NX 已用' not in detail
            drills.append(title)
    assert drills == ['SPOTDRILL（定心）','DRILL（钻孔）']


def test_different_source_and_executed_hole_subtypes_are_distinguished():
    stage = indexed.hole_stage(indexed.hole_template(), 'COUNTERBORING')
    planned = captions.drill_preview(stage)
    actual = captions.hole_origin(stage, 'hole_making/DRILLING')
    assert 'NX 拟用 · HoleMaking（孔加工） / Drill（钻孔）' in planned
    assert actual == planned.replace('NX 拟用', 'NX 已用')
    assert 'MosmHole（模圣孔加工）' in actual and stage['subtype'] == 'COUNTERBORING'
    assert 'MosmHole' not in captions.drill_preview(stage, source=False)


def test_do_not_show_a_registered_digest_for_changed_source(monkeypatch, tmp_path):
    import xc_part_source_native as source
    monkeypatch.setattr(source, '__file__', str(tmp_path / 'xc_part_source_native.py'))
    (tmp_path / 'reports').mkdir()
    (tmp_path / 'ms_cam_hole.prt').write_bytes(b'changed')
    ref = dict(source='ms_cam_hole.prt', sha256='a'*64, subtypes=['DRILLING'])
    (tmp_path / 'reports' / 'xc534_native_templates.json').write_text(
        json.dumps(dict(ms_cam_hole=ref)), encoding='utf8')
    with pytest.raises(ValueError, match='摘要'):
        indexed.hole_template()
    with pytest.raises(ValueError, match='子类型'):
        indexed.hole_stage(ref, 'COUNTERBORING')
