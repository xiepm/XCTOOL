"""Depth evidence for an initially rectangular stock, synthetic paths only."""
import json
from pathlib import Path
import sys

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import WorkbenchP4Motion as motion
import WorkbenchProcess as process
import WorkbenchProcessLimits as limits


def case(vertical=True):
    bounds=[-45.,0.,-36.,45.,16.,36.]
    axis=[0.,0.,1.] if vertical else [0.,1.,0.]
    frame='1,0,0,0,1,0' if vertical else '1,0,0,0,0,1'
    end=-73 if vertical else -8
    tool=dict(name='T01',source_id='test:mill',
              parameters=dict(TlDiameterBuilder=6.,TlFluteLnBuilder=50.),
              assembly=dict(native_verified=True,holder={'sections':[{}]},builder_readback_matches=True))
    lines=['MSYS/0,8,37,'+frame,'GOTO/0,0,10,0,0,1','GOTO/0,0,'+str(end),'END-OF-PATH']
    path=motion.inspect_block(lines,tool,bounds,None,6.)
    proof=dict(clsf_sha256='a'*64,operations=1,status='MESH_GENERATED',
               motion=dict(operations={'M':path},unresolved=[]))
    state=dict(operations=['M'],tools=[tool],fixture=dict(gap_mm=6.),cleanup=proof,
               final_verification='cleanup',production_release=False)
    offsets=dict(NegativeX=1.,NegativeY=1.,NegativeZ=0.,PositiveX=1.,PositiveY=1.,PositiveZ=1.)
    binding=dict(body=dict(bounds=list(bounds),tag=9),contract='xc.nx_setup.v1',
                 blank=dict(kind='auto_block',bounds=[-46.,-1.,-36.,46.,17.,37.],offsets=offsets))
    plan=dict(analysis=dict(bounds=bounds,body_tag=9,units='mm'),config=dict(setup_binding=binding))
    record=dict(name='M',tool='T01',tool_id=tool['source_id'],kind='flat',radius=0.,d=6.,fl=50.,
                length=75.,builder='CavityMillingBuilder',subtype='CAVITY_MILL',stepdown=1.)
    entry=dict(name='M',native_builder=record['builder'],axis=tuple(axis),tool=record['tool_id'],retained=True)
    return record,entry,state,plan


@pytest.mark.parametrize('vertical,depth,tip',[(True,73.,-36.),(False,17.,0.)])
def test_travel_is_axial_distance_from_initial_blank_not_layer_depth(vertical,depth,tip):
    r,e,s,p=case(vertical)
    process._mill_travel(r,e,s,p)
    assert r['depth']==depth and r['depth_basis']['clsf_tip_min_mm']==tip
    a=limits.assess(r)
    assert not a['errors'] and a['production_release'] is False
    assert a['derived']['ap_d']==1/6 and a['derived']['depth_d']==depth/6
    assert any('总轴向行程超过刃长' in m for m in a['review']) is vertical
    assert any('切削接触' in m for m in a['review'])
    assert limits.assess(dict(r,stepdown=51.))['errors']
    assert limits.assess(dict(r,depth=1.))['errors']
    assert limits.assess(dict(r,depth_basis=None))['errors']
    assert limits.assess(dict(r,kind='drill'))['errors']


@pytest.mark.parametrize('fault',[
    'legacy','missing','mismatched_axis','unknown_axis','different_tool','different_stock','clearance',
    'taper','hole','rotary','unresolved','imperial','stale','missing_minimum','unknown_geometry',
])
def test_unbound_travel_is_not_invented(fault):
    r,e,s,p=case()
    v=s['cleanup']['motion']['operations']['M']
    binding=p['config']['setup_binding']
    if fault=='legacy':del v['clsf_tip_min_mm']
    if fault=='missing':del s['final_verification']
    if fault=='mismatched_axis':e['axis']=[0.,1.,0.]
    if fault=='unknown_axis':del e['axis']
    if fault=='different_tool':r['tool_id']='test:other'
    if fault=='different_stock':binding['blank']['bounds'][5]=39.
    if fault=='clearance':v['plate_clearance_mm']=.3
    if fault=='taper':r['radius']=1.
    if fault=='hole':e['segment']={'depth':2.}
    if fault=='rotary':e['axis']=v['axis']=[0.,.6,.8]
    if fault=='unresolved':s['cleanup']['motion']['unresolved']=['M']
    if fault=='imperial':p['analysis']['units']='inch'
    if fault=='stale':s['cleanup']['clsf_sha256']='invalid'
    if fault=='missing_minimum':v['clsf_tip_min_mm']=float('nan')
    if fault=='unknown_geometry':binding['blank']['kind']='ipw'
    process._mill_travel(r,e,s,p)
    assert 'depth' not in r and 'depth_basis' not in r
    assert any('行程待核' in m for m in limits.assess(r)['review'])


def test_direction_changes_and_off_axis_arcs_have_no_depth_proof():
    _,_,s,p=case()
    lines=['MSYS/0,0,0,1,0,0,0,1,0','GOTO/0,0,5,0,0,1']
    for line in ('GOTO/0,0,-2,0,.00001,1','CIRCLE/0,0,5,0,.0001,1,2'):
        ev=motion.inspect_block(lines+[line,'GOTO/0,0,1'],s['tools'][0],p['analysis']['bounds'],None,6.)
        assert 'clsf_tip_min_mm' not in ev


def test_schema_and_report_show_source_and_require_measured_axis():
    from jsonschema import Draft202012Validator
    folder=Path(__file__).parents[1]/'schemas'
    schema=Draft202012Validator(json.loads((folder/'xc_process_audit.schema.json').read_bytes()))
    doc=json.loads((folder/'xc_process_audit.travel.example.json').read_bytes())
    schema.validate(doc)
    text=process.render(doc)
    assert '初始毛坯至最深刀位' in text and '每层或每转下降' in text
    r=doc['operations'][0]['record']
    r['depth_basis']['axis']=[0,1,1]
    assert not schema.is_valid(doc)


def test_template_frame_keeps_the_original_hole_motion_contract(monkeypatch):
    _,_,s,p=case()
    lines=['MSYS/0,8,37,1,0,0,0,1,0','GOTO/0,0,10,0,0,1','GOTO/0,0,-3','END-OF-PATH']
    args=(lines,s['tools'][0],p['analysis']['bounds'],None,6.)
    monkeypatch.setattr(motion,'frame_centerline',lambda *args:{})
    indexed=motion.inspect_block(*args)
    assert indexed.pop('clsf_tip_min_mm')==34.
    assert motion.inspect_block(*args,frame=dict(source={'process_type':'13'}))==indexed
