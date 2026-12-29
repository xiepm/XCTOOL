"""External planar facing must not leak into fillet finishing or override user data."""
from copy import deepcopy
from pathlib import Path
import sys
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/f) for f in ('src','runtime/xc','runtime/p08')]
import WorkbenchChannel as ch


def cutter(d):
    return dict(name='D%d-精'%d,sha256=ch.catalog.V9,sourcekind='flat',
                selected_id=ch.catalog.V9+':1:'+str(d),dimensions_mm=dict(D=d,FL=40.,L=70.,R=0.))


def sample():
    model=dict(units='mm',bounds=[0,0,0,250,18,40],
               faces=[dict(tag=9,uf_type=22,normal=[0,-1,0],bounds=[0,0,0,250,0,40])])
    blank=dict(kind='auto_block',bounds=[-1,-1,-1,251,19,41])
    return dict(model=model,blank=blank,axis=(0,-1,0),tags=[9],cfg=dict(automatic=True,stepover=4.,depth_per_cut=1.),
                mills=[cutter(i) for i in (6,8,10,12,20)],travel=20.)


def test_choose_smallest_flat_with_best_pass_count():
    x=sample()
    old=deepcopy(x)
    assert ch.face_cutter(**x)['name']=='D10-精' and x==old
    x['cfg']['stepover']=3.
    assert ch.face_cutter(**x)['name']=='D8-精'
    x['cfg']['stepover']=2.
    assert ch.face_cutter(**x) is None
    assert ch.rear_tool({})=='D6-精'


@pytest.mark.parametrize('case',('split','unknown','depth','raised','island','curved','unsupported',
                               'manual','holder','assembly','reach','wide_step_only','narrow','axis','invalid'))
def test_conservative_fallback(case):
    x=sample()
    f=x['model']['faces'][0]
    if case=='split':x['tags'].append(4)
    if case=='unknown':x['model']['units']='inch'
    if case=='depth':x['blank']['bounds'][1]=-2.
    if case=='raised':f['bounds'][1]=f['bounds'][4]=1.
    if case=='island':f['bounds'][3]-=1.
    if case=='curved':f['uf_type']=16
    if case=='unsupported':x['blank']['kind']='custom'
    if case=='manual':x['cfg']['automatic']=False
    if case=='holder':x['cfg']['finish_tool']='D6-精'
    if case=='assembly':x['cfg']['tool_assemblies']={'D6-精':{}}
    if case=='reach':x['travel']=41.
    if case=='wide_step_only':x['mills']=[cutter(20)]
    if case=='narrow':x['model']['bounds'][5]=f['bounds'][5]=12.
    if case=='axis':x['axis']=(0,1,0)
    if case=='invalid':f['bounds'][2]=float('nan')
    assert ch.face_cutter(**x) is None


def test_reject_duplicate_or_untrusted_tool_and_preserve_corners():
    x=sample()
    x['mills'].append(cutter(10))
    assert ch.face_cutter(**x)['name']=='D8-精'
    x['mills'][1]['sha256']='fake'
    assert ch.face_cutter(**x) is None
    job=dict(channel_pair=dict(finish='D6-精',rear_finish='D10-精'))
    assert ch.rear_tool(job)=='D10-精' and job['channel_pair']['finish']=='D6-精'


def test_generic_orientation_and_feed_limits():
    x=sample()
    x['model']['bounds']=[0,0,0,250,40,18]
    x['model']['faces'][0].update(normal=[0,0,1],bounds=[0,0,18,250,40,18])
    x['blank']['bounds']=[-1,-1,-1,251,41,19]
    x['axis']=[0,0,1]
    assert ch.face_cutter(**x)['name']=='D10-精'
    x['cfg']['depth_per_cut']=.5
    assert not ch.face_cutter(**x)


@pytest.mark.parametrize('machine',['3','4A','4C','5'])
def test_v9_independent_face_selected_in_preview_and_revalidated(monkeypatch,machine):
    import test_channel136 as base
    ix=base.ix
    monkeypatch.setattr(ix,'hole_jobs',lambda *a:[])
    r,items,faces=base.case(model=machine)
    r['config']['automatic']=True
    job=ix.channel(r,items,faces)
    assert job['channel_pair']['rear_finish']=='D10-精'
    assert job['channel_pair']['finish']=='D6-精'
    tools=ch.p4.mills(r['process_lookup']['tool_library'])
    assert len(ch.verified_tools(r,job,tools))==3
    report=base.pf.candidate_check(None,r,job,chain=[],preview={})
    rows={item['record']['name']:item['record'] for item in report['items']}
    assert report['allowed'] and report['simulation_only'] and not report['production_release']
    assert rows['SRC_BACK']['stepover']==pytest.approx(4.)
    assert rows['SRC_BACK']['tool_id']==job['channel_pair']['rear_finish_id']
    assert rows['FINISH_SIDE']['stepover']==pytest.approx(2.4)
    assert rows['SRC_FRONT']['stepover']==pytest.approx(2.4)
    job['channel_pair']['rear_finish_id']='wrong'
    with pytest.raises(ValueError):
        ch.verified_tools(r,job,tools)
