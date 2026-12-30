"""Synthetic CLSF and native control snapshots only. No NX application."""
import json
import math
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import WorkbenchEntryAudit as entry
import WorkbenchNcm as ncm


def snapshot():
    return dict(via='NcmPlanarBuilder',unread=[],fields={
        'Root.CollisionCheck':True,
        'EngageClosedAreaBuilder.EngRetType':3,
        'EngageOpenAreaBuilder.EngRetType':7,
        'EngageInitialClosedBuilder.EngRetType':0,
        'EngageInitialOpenBuilder.EngRetType':0,
        'EngageClosedAreaBuilder.HelicalRampAngleBuilder':dict(value=1.),
        'EngageClosedAreaBuilder.DiameterBuilder':dict(intent=0,unit='mm',value=4.)})


def record():
    return dict(name='OP',tool_id='T',tool='D6',builder='CavityMillingBuilder',kind='flat',
                closed_helix_setting=1.,ramp_deg=1.,d=6.,fl=20.,radius=0.,wall_stock=1.,
                feed=100.,engage_feed=100.,collision_check=True,ipw_check=True)


EARLY=['TLDATA/MILL,6,0,70,0,0','MSYS/0,0,0,1,0,0,0,1,0','LOAD/TOOL,1,ADJUST,1',
       'RAPID','GOTO/2,0,5,0,0,1','FEDRAT/MMPM,100','GOTO/2,0,.5']
HELIX=['CIRCLE/0,0,-.5,0,0,-1,2,TIMES,5','GOTO/2,0,-.5']
LAST=['GOTO/5,0,-.5','CIRCLE/0,0,-.5,0,0,-1,5','GOTO/5,0,-.5']
EXIT=['GOTO/5,0,5','END-OF-PATH']
WALL=dict(tag=41,radius=9.,low=-8.,high=0.,center=[0.,0.])


def verify(lines,walls=(WALL,)):
    return ncm.verify_closed_outward(snapshot(),record(),lines,walls=walls)


def test_concentric_full_turn_and_schema():
    result=verify(EARLY+HELIX+LAST+EXIT)
    folder=Path(__file__).resolve().parents[1]/'schemas'
    assert result==json.loads((folder/'xc_closed_outward.example.json').read_bytes())
    schema=json.loads((folder/'xc_closed_outward.schema.json').read_bytes())
    Draft202012Validator.check_schema(schema)
    validator=Draft202012Validator(schema)
    validator.validate(result)
    assert not validator.is_valid(dict(result,outward_proven=False))
    row=verify(EARLY+HELIX+LAST+EXIT,())
    validator.validate(row)
    assert not row['outward_proven']
    split=LAST[:-1]+['GOTO/-5,0,-.5',LAST[1],LAST[2]]
    assert verify(EARLY+HELIX+split+EXIT)['outward_proven']


@pytest.mark.parametrize('fault',[
    ['GOTO/-2,0,-.5'],  # Chord passes through the centre.
    ['CIRCLE/0,1,-.5,0,0,1,2.23606798','GOTO/-2,0,-.5'],
    ['GOTO/3,0,-.5','GOTO/2.99,0,-.5'],
    ['GOTO/8,0,-.5'],
    ['GOTO/2,0,1','GOTO/2,0,-.5'],
])
def test_endpoints_do_not_prove_monotonicity(fault):
    result=verify(EARLY+HELIX+fault+LAST+EXIT)
    assert result['outward_proven'] is False


def test_every_layer_requires_a_complete_terminal_turn():
    partial=LAST[:-1]+['GOTO/-5,0,-.5']
    assert not verify(EARLY+HELIX+partial+EXIT)['outward_proven']
    first=EARLY+HELIX+LAST+EXIT[:-1]
    result=verify(first+EARLY[3:]+HELIX+partial+EXIT)
    assert [r['proven'] for r in result['closed_outward']['layers']]==[True,False]


@pytest.mark.parametrize('walls',[[],[WALL,WALL],[dict(WALL,high=-1.)],[dict(WALL,radius=10.)],
                                  [dict(WALL,radius=8.)],[dict(WALL,center=[.3,0.])]])
def test_nominal_diameter_and_entry_are_not_the_target_wall(walls):
    result=verify(EARLY+HELIX+LAST+EXIT,walls)
    assert result['closed_outward']['status']=='unknown' and not result['outward_proven']


def model():
    box=[-12.,-12.,-8.,12.,12.,0.]
    blank=dict(kind='auto_block',bounds=[-13.,-13.,-8.,13.,13.,.25],
               offsets=dict(NegativeX=1,PositiveX=1,NegativeY=1,PositiveY=1,NegativeZ=0,PositiveZ=.25))
    cfg=dict(contract='xc.nx_setup.v1',mcs_origin=[0,0,0],body=dict(tag=7,bounds=box),blank=blank)
    face=dict(tag=41,uf_type=16,sense=-1,edge_tags=[45,46],radius=9.,direction=[0,0,1])
    edges=[dict(tag=i,face_tags=[41,42],body_tag=7,circular=True,
                arc_geometry=dict(center=[0,0,z],axis=[0,0,1],radius=9.,sweep_radians=math.tau))
           for i,z in ((45,0),(46,-8))]
    return dict(analysis=dict(units='mm',bounds=box,body_tag=7,faces=[face],edges=edges),
                config=dict(setup_binding=cfg))


def inspect(tmp_path,lines,*,tags=(41,),stamp=True):
    plan=model()
    (tmp_path/'plan.json').write_text(json.dumps(plan),encoding='utf8')
    check=dict(clear=True,axis=[0.,0.,1.])
    step=dict(name='OP',retained=True,axis=check['axis'],guard_tag=4,tool='T',length=50.,
              face_tags=tags,gouge=dict(name='OP',tag=1,completed=True,native_status='Checked',gouges=0,
                holder_collisions=0,diagnostics=dict(execution_observed=True,codes=[]),
                check_scope=dict(holder_requested=True)))
    tool=dict(name='D6',source_id='T',parameters=dict(TlDiameterBuilder=6.,TlFluteLnBuilder=20.,
              TlCor1RadBuilder=0.,TlNumberBuilder=1,TlAdjRegBuilder=1))
    controls=snapshot()
    entry.inspect(tmp_path,dict(tools=[tool],auxiliary=[step]),plan['analysis']['bounds'],
                  ['OP,TOOL,D6\n'+'\n'.join(lines)],{'OP':check},{'OP'},'unused',{'OP':record()},
                  ncm_stamps={'OP':ncm.digest(controls)} if stamp else {},ncm_readback={'OP':controls})
    return check


def test_motion_report_unknown_is_advisory_and_stamp_is_required(tmp_path):
    lines=EARLY+HELIX+LAST+EXIT
    result=inspect(tmp_path,lines)
    assert result['clear'] and result['outward_proven']
    for opts in (dict(tags=[]),dict(stamp=False)):
        unknown=inspect(tmp_path,lines,**opts)
        assert unknown['clear'] and unknown['closed_outward']['status']=='unknown'
    assessment=dict(errors=[],review=[])
    ncm.check(snapshot(),record(),assessment)
    assert assessment['outward_proven'] is None and not assessment['errors']
    ncm.check(snapshot(),record(),assessment,lines=lines,walls=[WALL])
    assert assessment['outward_proven']


def test_indexed_axis_uses_inverse_msys_and_rejects_trimmed_wall():
    frame=(10.,20.,30.,1.,0.,0.,0.,0.,1.)
    analysis=model()['analysis']
    analysis['faces'][0]['direction']=[0.,1.,0.]
    for e in analysis['edges']:
        arc=e['arc_geometry']
        arc['axis']=[0.,1.,0.]
        arc['center']=[12.,20.+arc['center'][2],27.]
    assert entry._round_walls(analysis,[41],frame)==[dict(WALL,center=[2.,3.])]
    assert not entry._round_walls(analysis,[71],frame)
    arc['sweep_radians']=math.pi
    assert not entry._round_walls(analysis,[41],frame)


def test_only_open_entry_and_failed_rapid_stay_distinct(tmp_path):
    open_path=EARLY[:4]+['GOTO/-20,0,5,0,0,1','FEDRAT/MMPM,100','GOTO/-20,0,-1',
                         'GOTO/5,0,-1']+EXIT
    result=inspect(tmp_path,open_path,tags=[])
    assert result['clear'] and result['outward_proven'] is None
    assert result['closed_outward']['status']=='not_applicable'
    for bad,error in [(['RAPID','GOTO/45,34,1','GOTO/45,34,-.48'],'刀轴、快移或进给未证实'),
                      (['RAPID','GOTO/45,34,-.48'],'低位横向或斜向快移未验证')]:
        held=inspect(tmp_path,open_path[:-1]+bad+['END-OF-PATH'],tags=[])
        assert not held['clear'] and error in held['error']
        assert held['closed_outward']['status']=='unknown'
