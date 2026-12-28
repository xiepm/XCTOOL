"""Exercise mixed queue routing at the NX boundary without touching an NX session."""
from copy import deepcopy

import pytest

from test_mixed_preview129 import mixed
from test_p4_trial_preview127 import part, source_step
from test_preview_route110 import _dialog
import WorkbenchAccess as access
import WorkbenchAutoCam as auto
import WorkbenchCsvCycles as cycles
import WorkbenchCsvExterior as exterior
import WorkbenchCurrent as current
import WorkbenchOriginal as original
import WorkbenchRegions as regions
import WorkbenchWhole as whole


@pytest.mark.parametrize('binding', [{},dict(blank=None),dict(blank=dict(kind='other'))])
def test_unbound_blank_skips_auto_block_region_schedule_without_fabricating_stock(binding):
    p = dict(analysis=dict(units='mm'),
             config=dict(automatic_hole_method='mixed',automatic_rough_family='mixed',setup_binding=binding),
             process_lookup=dict(counts=dict(P4=2,P5=0),items=[
                 dict(kind='boss_or_top_plane',level='P4'),dict(kind='blind_bore',level='P4')]))
    before = deepcopy(p)
    assert regions.plan(p) is None
    assert current.scope(p) == '整件'
    assert p == before


def test_batch_outline_precedes_primary_and_replaces_stock(monkeypatch):
    p, _ = mixed(monkeypatch)
    q = p['process_lookup']
    q['tool_library']['sha256'] = exterior.DEMO
    item = q['items'][-1]
    item.update(kind='exterior', feature_id='EXTERIOR', source=dict(
        path='shape.csv',sha256=exterior.VISE,line=26))
    for i,(a,code) in enumerate(zip(item['stages'],exterior.ROUTES[exterior.VISE],strict=True)):
        a.update(line=26+i,process_type=code,unique_tool=True,nx_subtype=True,
                 template='ms_cam_frame',native_sha256=exterior.NATIVE,csv_sha256=exterior.VISE,
                 nx_builder=exterior.BUILDERS[code],tool='D10F' if i==2 else 'D10C')
    assert exterior.eligible(q,item)
    specs = [dict(shape_template=dict(rectangle=dict(outer_plane_tags=item['face_tags']),
                                      mapping=dict(selected_name=a['tool']))) for a in item['stages']]
    monkeypatch.setattr(exterior,'staged',lambda *a:specs)
    before = deepcopy(p)
    with pytest.raises(ValueError,match='独立副本'):
        auto._p4_preview(None,p,trial=False,mode='整件')
    titles, tree = auto._p4_preview(None,p,trial=False,mode='整件',batch=True)
    assert list(titles) == ['CV_01_01','CV_01_02','CV_01_03','SRC_001_01','SRC_002_01',
                            'CV_02_01','CV_02_02','CV_02_03']
    assert 'D10F' in tree[4][1] and '原表第 28 行' in tree[4][1]
    assert p == before
    specs[0]['shape_template']['rectangle']['outer_plane_tags'] = [0]
    with pytest.raises(ValueError,match='外壁'):
        auto._p4_preview(None,p,trial=False,mode='整件',batch=True)


def test_special_point_cycles_do_not_mix_with_p4(monkeypatch):
    p, _ = mixed(monkeypatch)
    monkeypatch.setattr(cycles.drills,'group',lambda r:True)
    with pytest.raises(ValueError,match='独立孔板'):
        auto._p4_preview(None,p,trial=False,mode='整件',batch=True)
    monkeypatch.setattr(cycles.drills,'group',lambda r:r['feature_id']=='F_14')
    with pytest.raises(ValueError,match='单独验证'):
        auto._p4_preview(None,p,trial=False,mode='整件',batch=True)


def test_mixed_ream_requires_whole_copy_and_rechecked_rows(monkeypatch):
    p, _ = mixed(monkeypatch)
    q = p['process_lookup']
    it = q['items'][-1]
    it['kind'] = 'countersunk_through_bore'
    p['template_matches'] = [dict(feature_id=it['feature_id'],descriptor=it['dimensions'],face_tags=it['face_tags'])]
    h = 'd'*64
    it['source']['sha256'] = h
    for a in it['stages']:a['csv_sha256'] = h
    q['inventory']['sources'].append(dict(role='hole',path='holes.csv',sha256=h,library='tools'))
    it['source']['path'] = 'holes.csv'
    p['workbench_binding']['resources']['hole'] = dict(path='holes.csv',sha256=h)
    dk = cycles.drills
    monkeypatch.setattr(dk,'group',lambda r:r['kind']=='countersunk_through_bore')
    monkeypatch.setattr(dk.ream,'mixed_row',dk.group)
    monkeypatch.setattr(dk.ream,'mixed',lambda *a:True)
    monkeypatch.setattr(dk.ream,'LIBRARIES',{h:q['tool_library']['sha256']})
    probe = dict(source=dict(line=435),row_lines=[2,3,4])
    monkeypatch.setattr(dk,'candidate',lambda *a:probe)
    monkeypatch.setattr(dk,'uid',lambda stage:'ID_'+stage['tool'])
    monkeypatch.setattr(cycles,'segment',lambda *a:dict(depth=8.))
    monkeypatch.setattr(cycles,'target',lambda s,a:s)
    monkeypatch.setattr(current,'scope',lambda p:'整件')
    monkeypatch.setattr(whole,'route',lambda p:p)
    monkeypatch.setattr(regions,'plan',lambda p:None)
    dialog = _dialog(monkeypatch,p)
    dialog._planar_ready = True
    chooser = dialog.blocks['enumGenerateType']
    chooser.ValueAsString = current.MODE
    dialog._populate(p)
    assert '混合铰孔' in dialog.preview_error and not dialog.preview_titles
    chooser.ValueAsString = whole.MODE
    dialog._populate(p)
    assert not dialog.preview_error and len(dialog.preview_titles)==9
    assert '独立副本' in dialog.nodes['treeOper'][0][1]
    probe['row_lines'] = [4,3,2]
    dialog._populate(p)
    assert '混合铰孔' in dialog.preview_error and not dialog.preview_titles
    probe['row_lines'] = [2,3,4]
    monkeypatch.setattr(cycles,'segment',lambda *a:dict(depth=99.))
    dialog._populate(p)
    assert '刃长' in dialog.preview_error and not dialog.preview_titles


def test_indexing_preserves_front_station_without_faking_a_remount(monkeypatch):
    p, rows = mixed(monkeypatch)
    q = p['process_lookup']
    axis = [1.,0.,0.]
    q['context'] = dict(machine='4B',allow_flip=True)
    rows[0].update(kind=access.CONE,axis=axis)
    q['items'][0]['indexing'] = dict(plate=list(access.Z))
    option = dict(plate=access.Z,axis=axis,center=[3.,4.,0.])
    monkeypatch.setattr(access,'resolve',lambda *a:({'H_1':option},{}))

    def prepare(p,items):
        assert [r['feature_id'] for r in items] == ['H_2','H_1']
        items[0]['native'] = [source_step('SRC_001_01','CAVITY_MILL',choices=[dict(name='D10')])]
        t = dict(feature_drill=True,tool=dict(name='D3',selected_id='D3'),
                 segment=dict(axis=axis,backing=access.Z))
        items[1]['native'] = [source_step('SRC_002_0%d'%i,sub,targets=[t])
                              for i,sub in enumerate(access.CHAIN,1)]

    monkeypatch.setattr(original,'prepare',prepare)
    titles, tree = auto._p4_preview(part(),p,trial=False)
    assert [k for k,_ in tree if k.startswith('OP')] == ['OP10_FRONT_02（正面装夹）']
    assert list(titles)[:5] == ['SRC_STOCK','SRC_001_01','SRC_002_01','SRC_002_02','CV_01_01']
    assert '+X' in dict(tree)[titles['SRC_002_02']]
    option['plate'] = access.BACK
    with pytest.raises(ValueError,match='装夹顺序不连续'):
        auto._p4_preview(part(),p,trial=False)


def test_threads_follow_csv_and_conditional_recut_only_in_whole_mode(monkeypatch):
    p, _ = mixed(monkeypatch)
    p['analysis']['bounds'] = [0.,0.,0.,40.,40.,20.]
    intent = dict(face_tag=11,major_mm=8.,minor_mm=6.647,pitch_mm=1.25,hand='right',
                  pilot_mm=6.8,thread_depth_mm=15.,angle_deg=60.)

    def prepare(plan,items):
        items[0].update(thread=[intent],segments=[dict(face_tag=11,depth=20.,axis=access.Z,
                                                       center=[3.,3.,20.],diameter=6.8)],
                        native=[source_step('SRC_001_01','THREAD_MILLING')])
        items[1]['native'] = [source_step('SRC_002_01','CAVITY_MILL',choices=[dict(name='E3')])]

    monkeypatch.setattr(original,'prepare',prepare)
    titles, tree = auto._p4_preview(None,p,trial=False,mode='整件')
    assert list(titles)[-2:] == ['CV_02_03','SRC_001_01']
    assert tree[-2][0] == '按余量决定' and 'TEST_TM125' in tree[-1][1]
    assert not any(key.startswith('REST_') for key in titles)
    titles, tree = auto._p4_preview(None,p,trial=False)
    assert list(titles)[1] == 'SRC_001_01' and '按余量决定' not in dict(tree)
    intent['pitch_mm'] = 1.
    titles, tree = auto._p4_preview(None,p,trial=False,mode='整件')
    assert 'SRC_001_01' not in titles and '铣牙' in dict(tree)['待核特征']
