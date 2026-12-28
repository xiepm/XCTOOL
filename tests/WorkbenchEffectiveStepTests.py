"""NX 2412 profile driver agreement and backwards-compatible receipt verification."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest.mock import patch

import jsonschema
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/k) for k in ('src','runtime/xc','runtime/p08')]
import WorkbenchCsvFrame as frame
import WorkbenchDatum as datum
import WorkbenchPreflightComparison as comparison
import WorkbenchProcess as process
import WorkbenchProcessLimits as limits


def fixture(d=6.,depth=.3,mode=1,pct=50.):
    raw={270:4,272:70.,273:pct,300:5,336:depth,7390:mode,1000:d,1003:0.,1004:0.,1005:0.,1008:0.}
    fields=dict(AskDoubleValue=lambda tag,i:raw[i],AskIntValue=lambda tag,i:raw[i])
    nx=NS(UF=NS(UFSession=NS(GetUFSession=lambda:NS(Param=NS(**fields)))),
          CAM=NS(StepoverBuilder=NS(StepoverTypes=NS(Constant=1,PercentToolFlat=3)),
                 CutPatternBuilder=NS(Types=NS(Profile=7)),
                 VolumeBased25DMillingOperationBuilder=NS(CutDepthsType=NS(Levels=0,RampByDepth=1,RampByAngle=2))))
    b=type('VolumeBased25DMillingOperationBuilder',(),{})()
    b.CutPattern=NS(CutPattern=7)
    b.CutDepths=mode
    b.DepthPerCut=NS(Value=depth)
    b.BndStepover=NS(StepoverType=3,PercentToolFlatBuilder=NS(Value=pct),DistanceBuilder=NS(Value=70.))
    b.FeedsBuilder=NS()
    b.CutParameters=NS(CutWallsOnly=False,FloorSameAsPartStock=False)
    b.Geometry=NS(AutoWallSelection=False)
    b.WallGeometry=b.CutAreaGeometry=b.PartGeometry=[]
    b.Destroy=lambda:None
    tool=dict(d=d,radius=0.,kind='flat',tool='DEMO',tool_id='virtual:example')
    return b,nx,raw,tool


def inventory(raw):
    return [dict(id=k,value=v,inherited=False,type=3 if type(v) is int else 6)for k,v in raw.items()]


@pytest.mark.parametrize('d,depth,mode,pct,step',[(6.,.3,1,50.,3.),(10.,.5,1,50.,5.),
    (6.,6.,0,50.,3.),(10.,6.,0,50.,5.),(6.,8.,0,70.,4.2)])
def test_profile_drivers_are_cross_checked_and_do_not_use_dormant_distance(d,depth,mode,pct,step):
    b,nx,raw,tool=fixture(d,depth,mode,pct)
    expected=dict(stepdown=depth,stepover=step,stepover_percent=pct,profile_depth_mode=mode)
    assert frame.profile_steps(b,nx,raw,tool)==expected
    cc=NS(_core=NS(_tags=lambda v:v))
    legacy=frame.snapshot(b,cc)
    now=frame.bound_snapshot(b,cc,NS(Tag=11),nx)
    assert legacy['stepover']==now['inactive_distance_mm']==70.
    assert now['stepover']==step and now['stepover_percent']==pct and now['depth_per_cut']==depth
    assert frame.snapshot(b,cc)==legacy


@pytest.mark.parametrize('field,value',[(270,1),(300,4),(336,0.),(336,False),(7390,0),
    (7390,None),(1000,8.),(1005,1.),(273,70.),(273,float('nan'))])
def test_conflicting_tool_or_driver_is_rejected(field,value):
    b,nx,raw,tool=fixture()
    raw[field]=value
    with pytest.raises(ValueError):frame.profile_steps(b,nx,raw,tool)


def test_unproven_geometry_and_other_depth_modes_are_not_converted():
    b,nx,raw,tool=fixture()
    for key in (1003,1004,1008):
        assert frame.profile_steps(b,nx,{**raw,key:1.},tool)=={}
    assert not frame.profile_steps(b,nx,raw,dict(tool,kind='ball'))
    assert not frame.profile_steps(b,nx,{**raw,1005:1.},dict(tool,radius=1.))
    b.CutDepths=2
    raw[7390]=2
    assert not frame.profile_steps(b,nx,raw,tool)
    assert frame.bound_snapshot(b,NS(_core=NS(_tags=lambda v:v)),NS(Tag=1),nx)['stepover'] is None
    b.BndStepover.StepoverType=1
    raw[270]=1
    assert not frame.profile_steps(b,nx,raw,tool)
    b.CutPattern.CutPattern=2
    raw[300]=4
    assert not frame.profile_steps(b,nx,raw,tool)


def test_process_readback_and_guard_detect_builder_only_changes():
    b,nx,raw,tool=fixture()
    part=NS(CAMSetup=NS(CAMOperationCollection=NS(CreateBuilder=lambda op:b)))
    nx.CAM.CAMSetup=NS(View=NS(MachineTool=0))
    op=NS(Tag=9,Name='DEMO',GetParent=lambda view:NS())
    def snapshot():
        with patch.object(process,'inventory',return_value=(inventory(raw),None)), \
             patch.object(process,'_read_tool',return_value=tool),patch.object(process.ncm,'capture',return_value=None):
            return process.snapshot(part,nx,op,NS(Param=None),{},{},{},{})
    row=snapshot()
    rec=row['record']
    assert rec['stepover']==3. and rec['stepdown']==.3 and rec['stepover_mode']=='3'
    assessment=limits.assess(rec)
    process.crosscheck(row,assessment)
    assert any('名义设置' in text for text in assessment['review'])
    assert 'UF273' in assessment['ranges']['stepover_percent']
    b.BndStepover.PercentToolFlatBuilder.Value=65.
    bad=snapshot()
    assert any(m.startswith('构建器回读不完整') for m in bad['unresolved'])
    assert 'stepover' not in bad['record']
    raw[273]=65.
    changed=snapshot()['record']
    assert {m['field'] for m in comparison._changes(rec,changed) if m['kind']=='numeric'}=={'stepover','stepover_percent'}


def test_previous_settings_have_to_come_from_archived_uf_not_current_read():
    b,nx,raw,tool=fixture()
    old=dict(record=dict(tool,builder=type(b).__name__,stepover_mode='3'),native=inventory(raw))
    backup=deepcopy(old)
    current=dict(old['record'],**frame.profile_steps(b,nx,raw,tool))
    assert process.prior_profile_record(old,current)==current
    assert old==backup
    for key in ['stepdown','stepover','stepover_percent','profile_depth_mode','d']:
        changed=dict(current,**{key:12.})
        assert not datum._same_values(process.prior_profile_record(old,changed),changed)
    partial=dict(old,record=dict(old['record'],stepdown=.3))
    assert process.prior_profile_record(partial,current)==partial['record']
    changed=dict(old,native=inventory({**raw,273:80.}))
    assert not datum._same_values(process.prior_profile_record(changed,current),current)
    # Even an inactive UF setting remains subject to the existing strict comparison.
    assert datum._check_native_parameters('DEMO',old['native'],inventory({**raw,272:99.}))


@pytest.mark.parametrize('kind',['preflight','process_audit','stations'])
def test_typed_readback_examples(kind):
    def read(ext):
        return json.loads((ROOT/'schemas'/('xc_'+kind+'.'+ext+'.json')).read_bytes())
    data=read('profile.example')
    schema=read('schema')
    jsonschema.Draft202012Validator.check_schema(schema)
    validate=jsonschema.Draft202012Validator(schema).validate
    validate(data)
    for k,v in [('stepover_percent',0),('profile_depth_mode',2),('stepover',None)]:
        bad=deepcopy(data)
        rec=bad['csv_frame']['steps'][0]['actual']if kind=='stations' else bad['items' if kind=='preflight' else 'operations'][0]['record']
        rec[k]=v
        with pytest.raises(jsonschema.ValidationError):validate(bad)



def cylinder_legacy():
    rec=dict(builder='CylinderMillingBuilder',subtype='HOLE_MILLING',allowance=.12,feed=300.)
    return dict(record=rec,id='LEGACY_BORE',native=[
        dict(id=106,name='Template Subtype',inherited=False,type=10,value='HOLE_MILLING'),
        dict(id=265,name='Stock Part',inherited=False,type=16,value=.12),
        dict(id=264,name='Stock Floor',inherited=False,type=16,value=.07)])


def test_cylinder_restore_both_legacy_allowances_without_reading_the_live_values():
    old=cylinder_legacy()
    frozen=deepcopy(old)
    live=dict(old['record'])
    process._cylinder_stock(NS(CuttingParameters=NS(PartStock=.12,BottomStock=.07)),live)
    assert not datum._same_values(old['record'],live)
    assert datum._same_values(process.prior_cylinder_record(old),live)
    assert old==frozen
    for k in ('floor_stock','wall_stock','allowance','feed'):
        assert not datum._same_values(process.prior_cylinder_record(old),dict(live,**{k:1.}))
    for k in ('floor_stock','wall_stock'):
        assert not datum._same_values(process.prior_cylinder_record(old),{i:v for i,v in live.items()if i!=k})
    old['native'][2]['value']=.08
    assert not datum._same_values(process.prior_cylinder_record(old),live)
    assert datum._check_native_parameters('BORE',old['native'],frozen['native'])
    for row in frozen['native'][1:]:row['value']=0.
    frozen['record']['allowance']=0.
    assert process.prior_cylinder_record(frozen)==dict(frozen['record'],wall_stock=0.,floor_stock=0.)


@pytest.mark.parametrize('change',[
    lambda t:t['record'].update(allowance=.99),
    lambda t:t['record'].update(floor_stock=.07),
    lambda t:t['record'].update(wall_stock=.12),
    lambda t:t['native'].pop(1),
    lambda t:t['native'].pop(2),
    lambda t:t['native'][0].update(value='DRILLING'),
    lambda t:t['native'][1].update(name='Stock Drive'),
    lambda t:t['native'][1].update(value=.05),
    lambda t:t['native'][2].update(type=6),
    lambda t:t['native'][2].update(inherited=True),
    lambda t:t['native'][2].update(pending='未读'),
    lambda t:t['native'][2].update(value=float('nan')),
    lambda t:t['native'][2].update(value=False),
    lambda t:t['native'].append(t['native'][1].copy())])
def test_cylinder_restore_refuses_invalid_archive(change):
    old=cylinder_legacy()
    change(old)
    with pytest.raises(ValueError):process.prior_cylinder_record(old)


def test_modern_or_unrelated_stock_values_are_not_overwritten():
    old=cylinder_legacy()
    modern=dict(old,record=dict(old['record'],wall_stock=.12,floor_stock=.07))
    changed=deepcopy(modern)
    changed['record']['floor_stock']=.25
    assert not datum._same_values(process.prior_cylinder_record(changed),modern['record'])
    for update in (dict(subtype='BORING'),dict(builder='HoleDrillingBuilder')):
        other=dict(old,record=dict(old['record'],**update))
        assert process.prior_cylinder_record(other)==other['record']
