"""Use real geometric queue ordering and CAM names. No NX or customer files."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from test_p4_trial_preview127 import part, primary, source_step
from test_preview_route110 import _dialog, _source
import WorkbenchAutoCam as auto
import WorkbenchCsv as csv
import WorkbenchCsvFrame as frame
import WorkbenchCurrent as current
import WorkbenchMultiside as multi
import WorkbenchOriginal as source
import WorkbenchProcess as process


def mixed(monkeypatch):
    ordered = frame.ordered
    original = _source(monkeypatch)
    plan, rows = primary(monkeypatch)
    del rows[2:]
    lookup = plan['process_lookup']
    lookup['items'] = lookup['items'][:2] + lookup['items'][-2:]
    lookup['counts']['P4'] = 2
    for i, row in enumerate(rows, 1):
        row.update(kind='blind_bore', feature_id='H_%d' % i, face_tags=[13-i])
        lookup['items'][i-1]['feature_id'] = row['feature_id']
    for f in plan['analysis']['faces']:
        f.update(uf_type=22, point=[f['tag'], 0., 0.], direction=[0., 0., 1.])
    ref = dict(path='tools.ms', sha256='c'*64)
    lookup['tool_library'] = ref
    plan['workbench_binding'] = original['workbench_binding']
    bound = plan['workbench_binding']['resources']
    bound['tool_library'] = ref
    lookup['inventory'] = dict(sources=[dict(bound['frame'], library='tools', role='frame')])
    template = original['process_lookup']['items'][1]
    for tag in (14, 13):
        lookup['items'].append(dict(deepcopy(template), feature_id='F_%d' % tag, level='P1',
                                    dimensions={}, face_tags=[tag], state='csv'))
    monkeypatch.setattr(frame, 'ordered', ordered)
    monkeypatch.setattr(frame, 'selection', lambda q: [x for x in q['items'] if x.get('state')=='csv'])
    monkeypatch.setattr(frame, 'resolve', lambda *_: pytest.fail('registered CAM templates'))
    monkeypatch.setattr(multi, 'plan', lambda *_: pytest.fail('used multiside for a CSV queue'))
    monkeypatch.setattr(csv, 'native_map', lambda: {
        (s['template'],s['subtype']): dict(sha256=s['native_sha256'],builder=s['nx_builder'])
        for s in template['stages']})

    def prepare(p, items):
        assert [r['feature_id'] for r in items] == ['H_2','H_1']
        for i, item in enumerate(items,1):
            t = dict(tool=dict(name='D3'), segment=dict(axis=item['axis']))
            item['native'] = [source_step('SRC_%03d_01' % i, 'DRILLING', targets=[t])]

    monkeypatch.setattr(source, 'prepare', prepare)
    return plan, rows


def test_dialog_uses_combined_queue_and_one_namespace(monkeypatch):
    p, rows = mixed(monkeypatch)
    before = deepcopy((p,rows))
    dialog = _dialog(monkeypatch,p)
    dialog.c.part = part()
    dialog.c.part.CAMSetup.CAMOperationCollection.append(NS(Name='STEPROUGH_01（台阶开粗）'))
    dialog._planar_ready = True
    dialog.blocks['enumGenerateType'].ValueAsString = current.MODE
    dialog._populate(p)
    assert not dialog.preview_error
    titles = dialog.preview_titles
    inputs = {'SRC_STOCK': dict(mode='rough'),
              'SRC_001_01': dict(stage=dict(subtype='DRILLING')),
              'SRC_002_01': dict(stage=dict(subtype='DRILLING'))}
    for i,it in enumerate(reversed(p['process_lookup']['items'][-2:]),1):
        for j,a in enumerate(it['stages'],1):
            inputs['CV_%02d_%02d' % (i,j)] = dict(source=a)
    expected = process.titles(list(inputs),inputs,{},['STEPROUGH_01（台阶开粗）'])
    assert list(titles.items()) == list(expected.items())
    tree = dialog.nodes['treeOper']
    assert [title for title,_ in tree] == ['XC_PROGRAM_02（加工程序）','OP10_FRONT_02（正面装夹）',*expected.values()]
    assert 'H_2' in dict(tree)[titles['SRC_001_01']]
    assert 'H_1' in dict(tree)[titles['SRC_002_01']]
    assert 'F_13' in dict(tree)[titles['CV_01_01']]
    note = dict(tree)[titles['CV_02_03']]
    assert all(fragment in note for fragment in ('F_14','原表第 4 行','#AAAAAAAA','#BBBBBBBB','E6'))
    assert 'unselected' not in str(tree) and (p,rows) == before
    assert not dialog.csv_batch_only and not dialog.csv_exterior


def test_projected_planar_subset_omits_stock_and_does_not_mutate_queue(monkeypatch):
    p, rows = mixed(monkeypatch)
    before = deepcopy((p,rows))
    titles, tree = auto._p4_preview(None,p,trial=False,mode='平面')
    assert 'SRC_STOCK' not in titles and list(titles)[0] == 'SRC_001_01'
    assert 'CV_02_03' in titles and '平面' in tree[0][1]
    assert (p,rows) == before


@pytest.mark.parametrize('change', ['row_sha256','native_sha256','nx_builder','csv_sha256'])
def test_mixed_rejects_changed_source_without_partial_preview(monkeypatch,change):
    p, _ = mixed(monkeypatch)
    p['process_lookup']['items'][-1]['stages'][1][change] = 'stale'
    dialog = _dialog(monkeypatch,p)
    dialog._populate(p)
    assert dialog.preview_error and not dialog.preview_titles
    assert dialog.nodes['treeOper'] == [('未能核对预览',dialog.preview_error)]


def test_mixed_does_not_guess_setup_or_eligibility(monkeypatch):
    p, rows = mixed(monkeypatch)
    it = p['process_lookup']['items'][-1]
    it['kind'] = 'exterior'
    with pytest.raises(ValueError,match='外形原表'):
        auto._p4_preview(None,p,trial=False)
    it['kind'] = 'rounded_rectangular_pocket'
    rows[0]['axis'] = [1.,0.,0.]
    with pytest.raises(ValueError,match='三轴'):
        auto._p4_preview(None,p,trial=False)
    p['process_lookup']['context'] = dict(machine='4B',allow_flip=True)
    with pytest.raises(ValueError,match='转位支承'):
        auto._p4_preview(None,p,trial=False)


def test_mixed_held_row_gets_no_id_or_extra_station(monkeypatch):
    p, _ = mixed(monkeypatch)
    expected, _ = auto._p4_preview(None,p,trial=False)
    monkeypatch.setattr(frame, 'pending', lambda q: [
        dict(feature_id='H_55',lines=[85,86],reasons=['刀具待核'])])
    titles, tree = auto._p4_preview(None,p,trial=False)
    assert list(titles.items()) == list(expected.items())
    assert tree[-1] == ('待核原表 · H_55','未排入工序 · 原表行 85、86 · 刀具待核')
    assert len([title for title,_ in tree if title.startswith('OP')]) == 1


def test_mixed_checks_current_cross_library_binding(monkeypatch):
    p, _ = mixed(monkeypatch)
    lookup = p['process_lookup']
    lookup['inventory']['sources'][0]['library'] = 'transfer'

    def bind(meta,name,dimensions):
        assert meta['library'] == 'transfer'
        return dict(target_name='new_'+name, target='ID_new_'+name)

    monkeypatch.setattr(auto.strategy,'CutterMap',lambda *args:NS(bind=bind))
    for item in lookup['items'][-2:]:
        for stage in item['stages']:
            stage['equivalent'] = bind(lookup['inventory']['sources'][0],stage['tool'],item['dimensions'])
    titles, tree = auto._p4_preview(None,p,trial=False)
    assert 'new_D10' in dict(tree)[titles['CV_01_01']]
    lookup['items'][-1]['stages'][0]['equivalent']['target'] = 'stale'
    with pytest.raises(ValueError,match='刀具不符'):
        auto._p4_preview(None,p,trial=False)
