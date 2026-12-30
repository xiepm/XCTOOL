"""Micro cavity entry must keep the original catalog and simulation checks."""
import hashlib
import json

import pytest

from WorkbenchPreflightTests import SyntheticPart, catalogue, example, pf
from test_closed_outward import model
import WorkbenchEntryAudit as entry
import WorkbenchMicroTrial as micro


def micro_case(folder,name):
    conf,job=example()
    plan=model()
    plan['config'].update(conf['config'])
    (folder/'plan.json').write_text(json.dumps(plan),encoding='utf8')
    pre=pf.candidate_check(SyntheticPart(),conf,job,[])
    raw=json.dumps(pre).encode()
    (folder/'preflight.json').write_bytes(raw)
    spec=catalogue.spec(micro.MSE if name=='REST_MARK' else micro.MHR_SHORT)
    rates=micro.bind(pre,name,spec,'rough',plan['config'])
    rec=dict(next(item['record'] for item in pre['items'] if item['record']['name']==name))
    rec.update(source_name=spec['name'],tool=catalogue.PREFIX+spec['name'],builder='CavityMillingBuilder',
               collision_check=True,ipw_check=True,closed_helix_setting=1.,closed_ramp_setting=1.)
    step=dict(name=name,retained=True,axis=[0,0,1],guard_tag=10,tool=spec['selected_id'],length=11.,
              simulation_only=rates,gouge=dict(name=name,tag=1,completed=True,native_status='Checked',
                gouges=0,holder_collisions=0,diagnostics=dict(execution_observed=True,codes=[]),
                check_scope=dict(holder_requested=True)))
    assembly=dict(ok=True,native_verified=True,builder_readback_matches=True,shank_extent_complete=True,
                  straight_shank_diameter_mm=4.,selected_tool_id=spec['selected_id'])
    tool=dict(name=rec['tool'],source_id=rec['tool_id'],inventory=spec['inventory'],catalog=spec,
              parameters=dict(catalogue.fields(spec),TlNumberBuilder=8,TlAdjRegBuilder=8),assembly=assembly)
    state=dict(tools=[tool],auxiliary=[step],preflight_sha256=hashlib.sha256(raw).hexdigest(),
               production_release=False)
    lines=[name+',TOOL,'+tool['name'],f"TLDATA/MILL,{rec['d']},0,45,0,0",
           'MSYS/0,0,0,1,0,0,0,1,0','LOAD/TOOL,8,ADJUST,8','RAPID',
           'GOTO/.045,0,10,0,0,1',f"FEDRAT/MMPM,{rec['approach_feed']}",'GOTO/.045,0,.401',
           'CIRCLE/0,0,.245,0,0,-1,.045,TIMES,33','GOTO/.045,0,.245',
           f"FEDRAT/{rec['feed']}",'GOTO/1,0,.245','GOTO/1,0,10','END-OF-PATH']
    def inspect():
        checks={name:dict(clear=True,axis=step['axis'])}
        entry.inspect(folder,state,plan['analysis']['bounds'],['\n'.join(lines)],checks,{name},
                      'unused',{name:rec})
        return checks[name]
    return inspect,lines,tool,step,rec,state


@pytest.mark.parametrize('name',['REST_MARK','REST_SHARP'])
def test_known_flat_tip_uses_micro_trial_without_making_it_a_regular_flat(name,tmp_path):
    inspect,lines,tool,step,rec,state=micro_case(tmp_path,name)
    assert inspect()['clear']
    assert rec['kind']=='micro' and state['production_release'] is False
    assert tool['inventory']=='CATALOG_NOT_MEASURED'
    assert step['simulation_only']['stepover']==rec['stepover']


@pytest.mark.parametrize('change',['stock','register','flute','relief','shank','length','catalog',
    'tool','kind','swap','diameter','holder','approval','proof','missing','trial','feed','slope','ipw','assembly','limit'])
def test_micro_must_retain_all_bound_dimensions_and_trial_evidence(tmp_path,change):
    inspect,lines,tool,step,rec,state=micro_case(tmp_path,'REST_SHARP')
    if change=='stock':lines[7]='GOTO/.045,0,.21'
    if change=='register':lines[3]='LOAD/TOOL,8,ADJUST,7'
    if change=='flute':tool['parameters']['TlFluteLnBuilder']=.3
    if change=='relief':tool['parameters']['ReliefDiameterBuilder']=.084
    if change=='shank':tool['assembly']['shank_extent_complete']=False
    if change=='length':lines[1]='TLDATA/MILL,.1,0,45.1,0,0'
    if change=='catalog':tool['catalog']['reach_mm']=.31
    if change=='tool':tool['name']='OTHER'
    if change=='kind':rec['kind']='flat'
    if change=='swap':
        rec['kind']='flat'
        tool.pop('catalog')
    if change=='diameter':lines[1]='TLDATA/MILL,.2,0,45,0,0'
    if change=='holder':step['gouge']['check_scope']['holder_requested']=False
    if change=='approval':state['production_release']=True
    if change=='proof':(tmp_path/'preflight.json').write_bytes(b'{}')
    if change=='missing':(tmp_path/'preflight.json').unlink()
    if change=='trial':step['simulation_only']['cut_feed']=12.
    if change=='feed':rec['approach_feed']=11.25
    if change=='slope':lines[8]=lines[8].replace('TIMES,33','TIMES,2')
    if change=='ipw':rec['ipw_check']=False
    if change=='assembly':tool['assembly']['selected_tool_id']='other'
    if change=='limit':rec['ramp_max']=.5
    result=inspect()
    assert result['clear'] is False and result['closed_outward']['status']=='unknown'


@pytest.mark.parametrize('name',['REST_MARK','REST_SHARP'])
def test_low_rapid_is_still_rejected_after_micro_recognition(tmp_path,name):
    inspect,lines,*_=micro_case(tmp_path,name)
    lines[12:13]=['GOTO/-1.5399,17.6206,1.9950','RAPID','GOTO/-1.2234,17.7511,-0.9920',
                  'FEDRAT/MMPM,2.8125','GOTO/-1.2234,17.7511,10']
    result=inspect()
    assert not result['clear'] and '低位横向或斜向快移未验证' in result['error']
