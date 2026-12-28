"""Whole-part dialog must show one row per projected bracket operation."""
from copy import deepcopy

from test_preview_route110 import _dialog
import WorkbenchBracket as bracket
import WorkbenchCurrent as current
import WorkbenchRegions as regions
import WorkbenchWhole as whole


def _case(monkeypatch):
    plan = dict(analysis=dict(part_name='Fixture', faces=[], size=[50, 20, 30]),
                config=dict(setup_binding={'blank': True}),
                process_lookup=dict(items=[dict(feature_id='unrouted')]))
    routed = deepcopy(plan)
    routed['process_lookup']['items'] = [
        dict(feature_id='Side', level='P4', label='侧孔',
             dimensions=dict(diameter_mm=3, depth_mm=10))]
    profile = dict(blank=[0, 0, 0, 50, 20, 30])
    monkeypatch.setattr(current, 'scope', lambda p:'整件')
    monkeypatch.setattr(whole, 'route', lambda p:routed)
    monkeypatch.setattr(regions, 'plan', lambda p:None)
    monkeypatch.setattr(bracket, 'profile', lambda p:profile if p is routed else None)
    return _dialog(monkeypatch, plan), plan, routed, profile


def test_use_the_routed_plan_and_keep_drill_rows_separate(monkeypatch):
    dialog, plan, routed, profile = _case(monkeypatch)
    titles = {'a':'SPOTDRILL（定心）','b':'DRILL（钻孔）'}
    def render(p,g,names,*,part,preflight):
        preflight.update(allowed=True,summary=dict(count=2,errors=0,review=2,conditional=0))
        assert p is routed and g is profile
        return titles, [(names.station(1,bracket.Z), '+Z'),
                        (names.station(2,bracket.Y), '+Y'),
                        (titles['a'], 'a'), (titles['b'], 'b')]
    monkeypatch.setattr(bracket,'detailed_preview',render)
    dialog._populate(plan)
    assert dialog.preview_titles == titles and not dialog.preview_error
    assert [title for title, _ in dialog.nodes['treeOper']] == [
        'XC_PROGRAM（加工程序）','生成前预检','OP10_FRONT（正面装夹）','OP20_YPOS（正Y装夹）',
        titles['a'],titles['b']]
    assert any(title.startswith('Side') for title, _ in dialog.nodes['treeFeat'])


def test_invalid_support_invalidates_old_preview(monkeypatch):
    dialog, plan, _, _ = _case(monkeypatch)
    dialog.preview_titles={'old':'OLD（旧刀路）'}
    def reject(*args,**kwargs):raise ValueError('孔轴不一致')
    monkeypatch.setattr(bracket,'detailed_preview',reject)
    dialog._populate(plan)
    assert not dialog.preview_titles and '孔轴不一致' in dialog.preview_error
    assert ('未能核对预览',dialog.preview_error) in dialog.nodes['treeOper']
    assert not dialog.enable_ok()
