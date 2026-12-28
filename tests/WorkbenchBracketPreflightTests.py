"""Offline bracket candidates from independent geometry and tool requests."""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/k) for k in ('src','runtime/xc','runtime/p08')]
import WorkbenchBracket as bracket
import WorkbenchBracketPreflight as bp
import WorkbenchOriginal as original
import WorkbenchP4 as p4
import WorkbenchPreflightComparison as comparison
import WorkbenchRegionPlan as schedule
import WorkbenchStations as stations


def cutter(uid,d,kind='flat'):
    return dict(name=uid,selected_id='independent:'+uid,sourcekind=kind,teeth=2,
                dimensions_mm=dict(D=d,FL=22.,L=60.,R=0.))


def feature(index,axis,diameter):
    seg=dict(center=[index*15.,0.,0.],axis=list(axis),diameter=diameter,depth=9.)
    row=dict(feature_id='F%d'%index,kind='radial_through_bore' if axis==bracket.Y else 'through_bore',
             axis=axis,segments=[seg],native=[])
    for j,sub in enumerate(('SPOT_DRILLING','DRILLING'),1):
        tool=cutter('S',3.,'drill') if j==1 else cutter('D'+str(index),diameter,'drill')
        target=dict(segment=dict(seg,depth=.7 if j==1 else 9.),tool=tool,feature_drill=True)
        row['native'].append(dict(name='SRC_%03d_%02d'%(index,j),index=j,stage=dict(subtype=sub),
                                  targets=[target]))
    return row


def case(d=10.,layer=2.5,radial=3.):
    cfg=dict(tolerance=.008,rough_tolerance=.006,cut_feed=480.,spindle_rpm=2800.,
             approach_feed=115.,retract_feed=550.,depth_per_cut=layer,stepover=radial)
    rows=[feature(1,bracket.Y,4.),feature(2,bracket.Z,5.),feature(3,bracket.Y,35.)]
    items=[dict(level='P4',feature_id=r['feature_id'],kind=r['kind']) for r in rows]
    plan=dict(config=cfg,process_lookup=dict(items=items+[dict(level='REF')]))
    rough,finish=cutter('rough',12.),cutter('finish',d)
    return plan,rough,finish,*bracket._targets(rows,rough)


def test_exact_order_and_conditionals_are_sealed_before_cam(tmp_path):
    args=case()
    original_input=deepcopy(args)
    pre=bp.project(None,*args)
    assert args==original_input and bp.project(None,*args)==pre
    assert pre['allowed'] and pre['simulation_only'] and not pre['production_release']
    assert pre['summary']==dict(count=9,conditional=2,errors=0,review=9,references=0)
    rows={item['record']['name']:item['record'] for item in pre['items']}
    assert list(rows)==['SRC_TOP','SRC_002_01','SRC_002_02','SRC_WEB','SRC_BORE_R1',
                        'SRC_001_01','SRC_001_02','SRC_REST_LEFT','SRC_REST_RIGHT']
    assert [v['record']['name'] for v in pre['items'] if v['conditional']]==['SRC_REST_LEFT','SRC_REST_RIGHT']
    assert rows['SRC_TOP']['tolerance']==.006 and 'depth' not in rows['SRC_TOP']
    assert rows['SRC_REST_RIGHT']['tool_id']=='independent:finish'
    assert rows['SRC_001_01']['kind']=='spot' and rows['SRC_001_01']['depth']==1.
    assert rows['SRC_002_02']['depth']==9.15 and rows['SRC_002_01']['depth']==.7
    assert all(r['engage_feed']==115. for r in rows.values())
    state={}
    schedule.seal(pre,tmp_path,state)
    raw=(tmp_path/'preflight.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest()==state['preflight_sha256']
    assert state['preflight']==json.loads(raw)['summary']==pre['summary']


@pytest.mark.parametrize('d,depth,radial,layer,ae,pitch',[
    (10.,2.5,3.,2.5,3.,.35),(8.,.16,1.6,.16,1.6,.15),(12.,8.,9.,6.,6.,.4)])
def test_pitch_layer_and_radial_distances_are_independent(d,depth,radial,layer,ae,pitch):
    pre=bp.project(None,*case(d,depth,radial))
    item=next(i for i in pre['items'] if i['record']['name']=='SRC_BORE_R1')
    r=item['record']
    assert r['depth']==9. and r['hole_diameter']==35.
    assert r['stepdown']==layer and r['stepover']==ae
    assert r['helix_diameter']==pytest.approx(.65*d)
    assert r['ramp_deg']==pytest.approx(math.degrees(math.atan(pitch/(math.pi*.65*d))))
    assert item['assessment']['derived']['helix_pitch_mm']==pytest.approx(pitch)
    assert 'pitch' not in r and 'axial_mode' not in r
    missing={'stepdown','stepover','helix_diameter','ramp_deg'}
    partial={k:v for k,v in r.items() if k not in missing}
    assert {e['field'] for e in comparison._changes(r,partial) if e['kind']=='unread'}==missing


@pytest.mark.parametrize('marker,value,reason',[('XC_MAX_RPM','2000','rpm_max'),
                                                ('XC_MAX_FEED_MM_MIN','500','feed_max'),
                                                ('XC_MAX_RPM','nan','XC_MAX_RPM')])
def test_machine_limits_cannot_be_hidden_by_simulation(marker,value,reason,tmp_path):
    part=SimpleNamespace(GetStringUserAttribute=lambda key,index:value if key==marker else '')
    pre=bp.project(part,*case())
    assert not pre['allowed'] and any(reason in e for e in pre['errors'])
    state={}
    with pytest.raises(ValueError,match='拒绝生成'):schedule.seal(pre,tmp_path,state)
    assert not state


@pytest.mark.parametrize('fault,reason',[('missing','清单不符'),('duplicate','清单不符'),
                                         ('virtual','未绑定'),('thread','独立螺旋'),
                                         ('zero_layer','步距无效'),('wrong_axis','清单不符')])
def test_rejects_dropped_or_unbound_targets(fault,reason):
    args=case()
    plan,rough,finish,drills,large=args
    if fault=='missing':drills.pop()
    if fault=='duplicate':drills.append(drills[0])
    if fault=='virtual':finish['selected_id']='virtual:mill'
    if fault=='thread':large[0]['thread']=dict(pitch=1.5)
    if fault=='zero_layer':plan['config']['depth_per_cut']=0.
    if fault=='wrong_axis':drills[0][-1]['axis']=bracket.NY
    with pytest.raises(ValueError,match=reason):bp.project(None,*args)


def test_preview_and_selected_recipes_have_identical_controls(monkeypatch):
    args=case()
    plan,rough,finish,*_=args
    monkeypatch.setattr(p4,'build',lambda p:[feature(1,bracket.Y,4.),feature(2,bracket.Z,5.),
                                             feature(3,bracket.Y,35.)])
    monkeypatch.setattr(original,'prepare',lambda p,rows:None)
    monkeypatch.setattr(bracket,'cutters',lambda p,g:(rough,finish))
    pre={}
    names=stations.PreviewNames(None)
    titles,display=bracket.detailed_preview(plan,{},names,part=None,preflight=pre)
    assert pre==bp.project(None,*args)
    assert [v['record']['name'] for v in pre['items']]==list(titles)
    assert all(label in dict(display) for label in titles.values())
