"""Preview ordinary P4 verification and current-part source operations independently."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/p) for p in ('src','runtime/xc','runtime/p08')]

import WorkbenchAutoCam as auto
import WorkbenchAccess as access
import WorkbenchCsvFrame as frame
import WorkbenchCurrent as current
import WorkbenchMultiside as multi
import WorkbenchOriginal as source
import WorkbenchP4 as p4
import WorkbenchProcess as process
import WorkbenchP4Batch as batch
from test_preview_route110 import _dialog


def part():
    return NS(CAMSetup=NS(CAMOperationCollection=[], CAMGroupCollection=[
        NS(Name='XC_PROGRAM（加工程序）'), NS(Name='OP10_FRONT（正面装夹）')]))


def candidate(monkeypatch):
    tool = dict(name='E3', sourcekind='flat')
    ball = dict(name='R1', sourcekind='ball')
    rows = [
        dict(feature_id='top', kind='countersunk_through_bore', tools=[tool], cone_tools=[ball],
             dimensions=dict(axial_segments=[dict(face_tag=11, bottom_z=0., depth=2., diameter=4.)],
                             cone_face_tags=[12])),
        dict(feature_id='held', kind='blind_bore', tools=[], dimensions={}),
        dict(feature_id='step', kind='stepped_through_bore', tools=[tool],
             dimensions=dict(axial_segments=[
                 dict(face_tag=13, top_z=9., depth=2., diameter=8.),
                 dict(face_tag=14, top_z=7., depth=7., diameter=5.)])),
        dict(feature_id='flat', kind='open_pocket', tools=[tool], dimensions={}),
        dict(feature_id='ball', kind='surface', tools=[ball], dimensions={}),
        dict(feature_id='slot', kind='t_slot', tools=[tool], undercut_tool=dict(name='T5'), dimensions={})]
    for row in rows:
        row['axis'] = [0., 0., 1.]
    step = dict(subtype='DRILLING', template='ms_cam_hole', title='钻孔')
    items = [dict(level='P4', feature_id=r['feature_id'], stages=[step]) for r in rows]
    items += [dict(level='P5', feature_id='unselected', stages=[step]), dict(level='REF')]
    lookup = dict(items=items, counts=dict(P4=len(rows)), context=dict(machine='3'), tool_library={})
    faces = [dict(tag=t, point=[2., 3., 5.], bounds=[0., 0., 0., 9., 10., 12.]) for t in range(11, 15)]
    plan = dict(analysis=dict(faces=faces, size=[9., 10., 12.]), process_lookup=lookup,
                config=dict(setup_binding=dict(blank=True)), operations=[], status='template_review')
    monkeypatch.setattr(p4, 'build', lambda p: rows)
    monkeypatch.setattr(p4, 'stock_tool', lambda *args: dict(name='D12'))
    monkeypatch.setattr(p4, 'context', lambda *args: pytest.fail('preview created a CAM context'))
    return plan, rows


def test_trial_projects_only_first_attempts_and_preserves_physical_segments(monkeypatch):
    p, rows = candidate(monkeypatch)
    before = deepcopy((p, rows))
    titles, preview = auto._p4_preview(part(), p, trial=True)
    assert before == (p, rows)
    assert [name for name, _ in preview[:2]] == ['XC_PROGRAM_02（加工程序）', 'OP10_FRONT_02（正面装夹）']
    assert list(titles) == ['P4_STOCK', 'P4_001_H01', 'P4_001_CONE', 'P4_003_H01', 'P4_003_H02',
                            'P4_004_ROU', 'P4_005_SHA', 'P4_006_ROU', 'P4_006_UNDT']
    attempts = ['hole', 'shallow_finish', 'hole', 'hole', 'rough', 'shallow_finish', 'rough', 'undercut']
    retained = dict(operations=list(titles), stock=dict(name='P4_STOCK'),
                    rows=[dict(attempts=[dict(name=k, mode=m) for k, m in zip(list(titles)[1:], attempts, strict=True)])])
    entries = batch._display_entries(retained, False)
    assert titles == process.titles(retained['operations'], entries, retained)
    assert [t for t, _ in preview if t in titles.values()] == list(titles.values())
    assert '面 14' in dict(preview)[titles['P4_003_H02']]
    assert 'held' in dict(preview)['待核特征']
    assert 'unselected' not in str(preview)
    assert len(set(titles.values())) == len(titles)
    assert not any(t.startswith(('DRILL', 'SPOTDRILL')) for t in titles.values())


def test_trial_does_not_allocate_groups_for_no_tool_or_unsupported_indexing(monkeypatch):
    p, rows = candidate(monkeypatch)
    monkeypatch.setattr(p4, 'stock_tool', lambda *args: None)
    for row in rows:
        row['tools'] = []
    titles, preview = auto._p4_preview(part(), p, trial=True)
    assert not titles and not any(t.startswith(('XC_PROGRAM', 'OP')) for t, _ in preview)
    p['process_lookup']['items'][0]['indexing'] = dict(axis=[1., 0., 0.])
    monkeypatch.setattr(p4, 'build', lambda *a: pytest.fail('cannot use an indexed recipe'))
    titles, preview = auto._p4_preview(part(), p, trial=True)
    assert not titles and '当前工程' in preview[0][1]


def test_dialog_uses_separate_trial_and_preserves_shift_and_existing_operations(monkeypatch):
    p, rows = candidate(monkeypatch)
    before = deepcopy((p, rows))
    monkeypatch.setattr(auto, '_csv_preview', lambda *a: None)
    dialog = _dialog(monkeypatch, p)
    dialog.c.part = part()
    dialog._planar_ready = True
    dialog.blocks['enumGenerateType'].ValueAsString = '立即计算'
    dialog._populate(p)
    assert not dialog.preview_error and not dialog.csv_batch_only
    assert dialog.nodes['treeOper'][0][0] == 'XC_PROGRAM_02（加工程序）'
    assert any('Shift' in note for _, note in dialog.nodes['treeOper'])
    assert (p, rows) == before
    assert any('unselected' in k for k, _ in dialog.nodes['treeFeat'])
    assert not any('unselected' in note for _, note in dialog.nodes['treeOper'])
    p['operations'] = [dict(name='EXISTING')]
    dialog.nodes['treeOper'].clear()
    dialog._populate(p)
    assert not dialog.preview_titles and dialog.nodes['treeOper'] == [('wrong', 'generic')]


def test_trial_rejects_reordered_feature_set(monkeypatch):
    p, rows = candidate(monkeypatch)
    rows.reverse()
    with pytest.raises(ValueError, match='选中特征'):
        auto._p4_preview(part(), p, trial=True)


def primary(monkeypatch):
    p, rows = candidate(monkeypatch)
    monkeypatch.setattr(current, 'scope', lambda p: '匹配工序')
    monkeypatch.setattr(multi, 'plan', lambda p: None)
    monkeypatch.setattr(auto, '_csv_preview', lambda *a: None)
    monkeypatch.setattr(p4, 'build', lambda p: deepcopy(rows))
    monkeypatch.setattr(frame, 'selection', lambda q: [])
    monkeypatch.setattr(frame, 'pending', lambda q: [])
    monkeypatch.setattr(source, 'register', lambda *a: pytest.fail('preview registered a template'))
    return p, rows


def source_step(name, subtype, **fields):
    stage = dict(template='ms_cam_hole', native_sha256='a'*64, subtype=subtype)
    return dict(name=name, stage=stage, **fields)


def test_current_uses_prepared_source_steps_and_skips_unbound_targets(monkeypatch):
    p, rows = primary(monkeypatch)
    before = deepcopy((p, rows))
    tool = dict(name='D3')
    target = dict(tool=tool, segment=dict(axis=access.Z))

    def prepare(plan, items):
        plan['detached'] = True
        for row in items:
            row['native'] = []
        items[0]['native'] = [source_step('SRC_001_01', 'DRILLING', targets=[target])]
        items[1]['native'] = [source_step('SRC_002_01', 'DRILLING', planning_error='无有效孔段')]
        items[2]['native'] = [source_step('SRC_003_01', 'COUNTERBORING', targets=[target, target]),
                              source_step('SRC_003_02', 'DRILLING', targets=[target])]
        items[3]['native'] = [source_step('SRC_004_01', 'CAVITY_MILL', choices=[])]
        items[4]['native'] = [source_step('SRC_005_01', 'CAVITY_MILL', choices=[tool, dict(name='D6')])]

    monkeypatch.setattr(source, 'prepare', prepare)
    dialog = _dialog(monkeypatch, p)
    dialog.c.part = part()
    dialog.c.part.CAMSetup.CAMOperationCollection.append(NS(Name='DRILL_01（钻孔）'))
    dialog._planar_ready = True
    dialog.blocks['enumGenerateType'].ValueAsString = current.MODE
    dialog._populate(p)
    assert not dialog.preview_error
    titles = dialog.preview_titles
    assert list(titles) == ['SRC_STOCK', 'SRC_001_01', 'SRC_003_01_01', 'SRC_003_01_02',
                           'SRC_003_02', 'SRC_005_01']
    assert titles['SRC_001_01'] == 'DRILL_02（钻孔）'
    assert titles['SRC_003_02'] == 'DRILL_03（钻孔）'
    tree = dialog.nodes['treeOper']
    assert [title for title, detail in tree if title in titles.values()] == list(titles.values())
    assert '当前工程' in tree[0][1] and '#AAAAAAAA' in dict(tree)[titles['SRC_001_01']]
    assert 'D6' not in str(tree) and '无有效孔段' in str(tree)
    assert before == (p, rows)
    dialog.blocks['enumGenerateType'].ValueAsString = '立即计算'
    dialog._populate(p)
    assert all(k.startswith('P4_') for k in dialog.preview_titles)
    assert not any('SRC_' in note for _, note in dialog.nodes['treeOper'])
    dialog.blocks['enumGenerateType'].ValueAsString = current.MODE
    dialog._populate(p)
    assert dialog.preview_titles == titles and before == (p, rows)


def test_current_indexing_numbers_physical_supports_in_actual_chain_order(monkeypatch):
    p, rows = primary(monkeypatch)
    lookup = p['process_lookup']
    lookup['context'] = dict(machine='4B', allow_flip=True)
    lookup['items'] = lookup['items'][:3]
    lookup['counts']['P4'] = 3
    del rows[3:]
    options = {}
    for i, row in enumerate(rows):
        plate = access.BACK if i == 0 else access.Z
        axis = (1, 0, 0)
        row.update(kind=access.CONE, axis=axis)
        options[row['feature_id']] = dict(plate=plate, axis=axis, center=[0., 10.*i, 0.])
    monkeypatch.setattr(access, 'resolve', lambda *a: (options, {}))

    def prepare(plan, items):
        assert [r['feature_id'] for r in items] == ['held', 'step', 'top']
        for i, row in enumerate(items, 1):
            ref = options[row['feature_id']]
            seg = dict(axis=row['axis'], backing=ref['plate'], center=ref['center'], diameter=3.)
            target = dict(tool=dict(selected_id='D3', name='D3'), segment=seg, feature_drill=True)
            row['native'] = [source_step('SRC_%03d_%02d' % (i, j), subtype, targets=[target])
                             for j, subtype in enumerate(access.CHAIN, 1)]

    monkeypatch.setattr(source, 'prepare', prepare)
    titles, tree = auto._p4_preview(part(), p, trial=False)
    assert [k for k, _ in tree if k.startswith('OP')] == ['OP10_FRONT_02（正面装夹）', 'OP20_BACK（反面装夹）']
    assert [v.split('（')[0].split('_')[0] for v in titles.values()] == [
        'STOCK', 'SPOTDRILL', 'SPOTDRILL', 'DRILL', 'DRILL', 'SPOTDRILL', 'DRILL']
    assert list(titles)[-2:] == ['SRC_003_01', 'SRC_003_02']
    assert len(titles) == len(set(titles.values()))


def test_current_does_not_claim_mixed_csv_or_pending_source_rows(monkeypatch):
    p, _ = primary(monkeypatch)
    monkeypatch.setattr(frame, 'pending', lambda q: [dict(feature_id='pending')])
    assert auto._p4_preview(part(), p, trial=False) == ({}, None)
    monkeypatch.setattr(frame, 'selection', lambda q: [dict(feature_id='csv')])
    assert auto._p4_preview(part(), p, trial=False) == ({}, None)
