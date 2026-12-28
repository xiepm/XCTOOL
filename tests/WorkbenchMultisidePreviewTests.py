"""Legacy multiview preview, using a synthetic setup and no NX session."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
from test_preview_route110 import _dialog
import WorkbenchAutoCam as auto
import WorkbenchCurrent as current
import WorkbenchMultiside as multi
import WorkbenchOriginal as original


def legacy_case(monkeypatch,model):
    side=(1,0,0)
    fixtures=multi.setups(dict(machine=model,allow_flip=True),side)
    def item(key,kind,axis,level):
        return dict(feature_id=key,kind=kind,level=level,label='特征 '+key,
                    dimensions=dict(access_axis=axis))
    items=[item('F1','countersunk_through_bore',multi.Z,'P4'),
           item('B1','mv_sink_blind',multi.BACK,'P5'),
           item('S1','radial_through_bore',side,'P4' if model=='4B' else 'P5'),
           item('R1','mv_land',multi.BACK,'P5'),item('REF','exterior',multi.Z,'REF')]
    p=dict(config=dict(setup_binding=dict(blank=True),spindle_rpm=3000.,cut_feed=600.,
                       approach_feed=150.,retract_feed=600.,depth_per_cut=1.,stepover=4.,tolerance=.01),
           analysis=dict(faces=[],part_name='TEST'),
           process_lookup=dict(items=items,context=dict(machine=model,allow_flip=True)))
    def tool(name,d,kind):
        return dict(name=name,selected_id='fixture:'+name,sourcekind=kind,teeth=2,
                    dimensions_mm=dict(D=d,FL=20.,L=40.,R=0.))
    job=dict(items=[v for v in items if v['level']=='P5'],fixtures=fixtures,
             axes=[f['axis'] for f in fixtures],
             cuts={n:tool(n,float(n[1]),'flat') for n in ('D6-精','D2-精','D3-精','D4-精')})

    def build(plan):
        return [dict(feature_id=v['feature_id'],kind=v['kind'],axis=v['dimensions']['access_axis'])
                for v in plan['process_lookup']['items'] if v['level']=='P4']
    def prepare(plan,rows):
        # A preview must never register templates or feed mutated data to generation.
        plan['config']['preview_only']=True
        for row in rows:row['native']=[]
    def drills(plan,rows,selected):
        assert plan['config']['preview_only'] and selected is job
        result=[]
        for v in items[:3]:
            fid=v['feature_id']
            if v['level']=='P5':
                rows.append(dict(feature_id=fid,kind=v['kind'],axis=v['dimensions']['access_axis'],native=[]))
            row=next(r for r in rows if r['feature_id']==fid)
            subs=('SPOT_DRILLING','DRILLING') if fid=='S1' else ('DRILLING','COUNTERSINKING')
            for i,sub in enumerate(subs,1):
                stage=dict(subtype=sub,template='ms_cam_hole',native_sha256='c'*64)
                ev=dict(name=fid+'_'+str(i),stage=stage)
                row['native'].append(ev)
                drill=sub=='DRILLING'
                cutter=dict(tool('BIT_'+sub,3. if drill else 6.,'drill'),point_angle=120. if drill else 90.)
                result.append((row,ev,cutter,dict(axis=row['axis'],diameter=3.,depth=4. if drill else 1.)))
        # In a tool-sorted chain stages from different directions are interleaved.
        return result[::2]+result[1::2]
    monkeypatch.setattr(current,'scope',lambda p:'匹配工序')
    monkeypatch.setattr(auto,'_csv_preview',lambda *args:None)
    monkeypatch.setattr(multi,'plan',lambda p:job)
    monkeypatch.setattr(multi.p4,'build',build)
    monkeypatch.setattr(original,'prepare',prepare)
    monkeypatch.setattr(original,'register',lambda *_:pytest.fail('NX registration in preview'))
    monkeypatch.setattr(multi,'drills',drills)
    return p,job


@pytest.mark.parametrize('model',['3','4B'])
def test_legacy_tree_follows_nc_order_and_keeps_all_features(monkeypatch,model):
    p,job=legacy_case(monkeypatch,model)
    before=deepcopy((p,job))
    dialog=_dialog(monkeypatch,p)
    dialog.c.part=NS(CAMSetup=NS(Tag=1,CAMOperationCollection=[NS(Name='DRILL_01（钻孔）')],
                               CAMGroupCollection=[NS(Name='OP20_BACK（反面装夹）')]))
    dialog._populate(p)
    assert before==(p,job) and not dialog.preview_error
    assert list(dialog.preview_titles)==[
        'SRC_FRONT','F1_1','F1_2','SRC_BACK','REST_LANDS','REST_BEVEL','B1_1','B1_2',
        'SRC_SIDE','REST_BOSS','S1_1','S1_2']
    titles=dialog.preview_titles
    assert [titles[k] for k in ('F1_1','B1_1','S1_2')]==['DRILL_%02d（钻孔）'%i for i in (2,3,4)]
    assert titles['S1_1']=='SPOTDRILL（定心）'
    assert titles['F1_2']=='COUNTERSINK_01（锪锥孔）' and titles['B1_2']=='COUNTERSINK_02（锪锥孔）'
    ops=dialog.nodes['treeOper']
    assert [title for title,_ in ops if title in titles.values()]==list(titles.values())
    stations=[v for v,t in ops if v.startswith('OP')]
    assert stations[:2]==['OP10_FRONT（正面装夹）','OP20_BACK_02（反面装夹）']
    assert stations[2]==('OP30_RIGHT（右侧装夹）' if model=='3' else stations[1])
    details=dict(ops)
    assert sum('按余量决定' in text for _,text in ops)==2
    assert 'BIT_DRILLING · P4 · F1' in details[titles['F1_1']]
    assert '#CCCCCCCC' in details[titles['F1_1']] and '#CCCCCCCC' not in details[titles['B1_1']]
    assert ('P5 · S1' if model=='3' else 'P4 · S1') in details[titles['S1_1']]
    assert [s for s,t in dialog.nodes['treeFeat'] if s.startswith('特征 ')]==[
        '特征 F1','特征 B1','特征 S1','特征 R1']


def test_legacy_binding_failure_never_substitutes_a_generic_cut(monkeypatch):
    p,_=legacy_case(monkeypatch,'3')
    def failed(*args):raise ValueError('未找到横孔等径钻头')
    monkeypatch.setattr(multi,'drills',failed)
    dialog=_dialog(monkeypatch,p)
    dialog._populate(p)
    assert '未找到横孔等径钻头' in dialog.preview_error
    assert not dialog.enable_ok() and not dialog.preview_titles
    assert ('未能核对预览',dialog.preview_error) in dialog.nodes['treeOper']
    assert any(title=='特征 F1' for title,_ in dialog.nodes['treeFeat'])


def test_legacy_preview_rejects_unscheduled_drill_and_repeated_id(monkeypatch):
    p,job=legacy_case(monkeypatch,'3')
    drills=multi.drills
    def broken(*args):
        chain=drills(*args)
        chain[0][-1]['axis']=(0,1,0)
        return chain
    monkeypatch.setattr(multi,'drills',broken)
    with pytest.raises(ValueError,match='工位'):multi.legacy_preview(p,job)
    def repeated(*args):
        chain=drills(*args)
        chain[0][1]['name']=chain[1][1]['name']
        return chain
    monkeypatch.setattr(multi,'drills',repeated)
    with pytest.raises(ValueError,match='工序键重复'):multi.legacy_preview(p,job)
