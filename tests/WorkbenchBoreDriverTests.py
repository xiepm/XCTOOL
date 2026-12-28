"""Offline NX 2412 driver replay. Not an NX or physical cutting result."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/k) for k in ('src','runtime/xc','runtime/p08')]
import WorkbenchCsvBores as bores
import WorkbenchProcess as process
import WorkbenchProcessLimits as limits
import WorkbenchVariableRead as drivers


def table(*rows):
    return NS(GetNumberOfStepovers=lambda:len(rows),GetData=rows.__getitem__)


def step(mode,distance):
    return NS(StepoverType=mode,DistanceBuilder=NS(Value=distance,Intent=0),
              NumberOfStepovers=1,MultipleBuilder=table())


def bore(pattern=0,side_limit=16.):
    nx=NS(CAM=NS(FeedRateUnit=NS(PerMinute=1),ParamValueIntent=NS(PartUnits=0),
           StepoverBuilder=NS(StepoverTypes=NS(Constant=1,Number=5,Multiple=4,UserDefined=20)),
           CylinderMillingBuilder=NS(CutPatternTypes=NS(Spiral=0,Helical=1,HelicalAndSpiral=2,Circular=3),
                                     DepthPerRevolutionTypes=NS(Distance=0,RampAngle=1))))
    dia,depth,side,floor,radial,limit,method,sub={
        0:(59.75,.08,.10,0.,5.,20.,10,'孔底'),
        2:(59.79,3.37,.08,.08,.8,16.,15,'孔粗'),
        3:(59.85,3.45,.05,0.,20.,side_limit,16,'孔侧')}[pattern]
    uf={106:sub,264:floor,265:side,270:1,272:radial,275:[100,[1]+[0]*99],300:method,
        7222:.5,7224:0.,7235:1,7236:2 if pattern==0 else 6,7245:limit,7246:[0,[]],
        7450:0,7451:.5}
    hole=NS(Depth=depth,Diameter=dia,GetMachiningFeature=lambda:NS(GetFaces=lambda:[NS(Tag=1),NS(Tag=2)]))
    geometry=NS(UseModelDepth=False,GetMachiningArea=lambda:'FACES_CYLINDER_1')
    b=type('CylinderMillingBuilder',(),{})()
    b.CutPattern=pattern
    b.AxialDistance=NS(Value=.5,Intent=0)
    b.DepthPerRevolution=0
    b.AxialStepover=step(5 if pattern==0 else 1,limit)
    b.RadialStepover=step(1,radial)
    b.RadialStepover.MultipleBuilder=table((1,0.,0))
    b.Geometry=NS(HoleBossGeom=NS(HoleList=NS(GetContents=lambda:[hole])))
    b.GetFeatureGeometry=lambda:geometry
    b.CuttingParameters=NS(PartStock=NS(Value=side),BottomStock=NS(Value=floor),
                            TopOffset=NS(Distance=.5),BottomOffset=NS(Distance=0.))
    b.FeedsBuilder=NS(SpindleRpmToggle=1,SpindleRpmBuilder=NS(Value=6000.),
                      FeedCutBuilder=NS(Value=3000. if pattern==2 else 800.,Unit=1))
    b.BlankDiameter=0 if pattern==2 else 2
    return NS(b=b,nx=nx,raw=uf,hole=hole,geo=geometry)


def evidence(x,key):
    return drivers.step_evidence(key,x.nx,x.b,x.raw)


@pytest.mark.parametrize('pattern,expected,depth',[(2,'AxialDistance',.5),(0,'LevelCount',.08),
                                                   (3,'AxialStepover',16.)])
def test_active_modes_are_not_interchangeable(pattern,expected,depth):
    x=bore(pattern)
    original=deepcopy(x.raw)
    radial=evidence(x,1690)
    assert radial['status']=='inactive' and radial['fields']['VariablePassRows']==100
    assert radial['fields']['RadialSetting']==x.raw[272]
    axial=evidence(x,7247)
    assert drivers.cylinder_axis(x.b,x.nx,x.raw,axial)==(expected,depth)
    assert x.raw==original
    if pattern==0:
        assert axial['fields']==dict(CutPattern='Spiral',NumberOfStepovers=1)
        x.b.AxialDistance.Value=123.
        x.b.AxialStepover.DistanceBuilder.Value=999.
        assert drivers.cylinder_axis(x.b,x.nx,x.raw,axial)==(expected,.08)


@pytest.mark.parametrize('change',[
    lambda x:x.raw.update({270:True}),lambda x:x.raw.update({270:3}),
    lambda x:x.raw.pop(300),lambda x:x.raw.update({300:15}),
    lambda x:x.raw.update({275:[99,[1]+[0]*98]}),lambda x:x.raw[275][1].__setitem__(1,1),
    lambda x:x.raw[275][1].__setitem__(0,2),lambda x:x.raw.update({272:4.}),
    lambda x:setattr(x.b.RadialStepover.DistanceBuilder,'Intent',1),
    lambda x:setattr(x.b.RadialStepover,'MultipleBuilder',table()),
    lambda x:setattr(x.b.RadialStepover,'MultipleBuilder',table((1,.001,0))),
    lambda x:setattr(x.b.RadialStepover,'MultipleBuilder',table((1,0.,1))),
    lambda x:setattr(x.b.RadialStepover,'MultipleBuilder',table((1,0.,0),(0,0.,0))),
    lambda x:setattr(x.b.RadialStepover,'MultipleBuilder',table((2,5.,0))),
    lambda x:setattr(x.b.RadialStepover,'StepoverType',4)])
def test_single_retained_slot_is_not_a_general_waiver(change):
    x=bore()
    change(x)
    assert evidence(x,1690)['status']!='inactive'


@pytest.mark.parametrize('change',[
    lambda x:x.raw.update({7235:True}),lambda x:x.raw.update({7235:2}),
    lambda x:x.raw.update({7236:6}),lambda x:x.raw.update({7246:[1,[1]]}),
    lambda x:x.raw.pop(300),lambda x:x.raw.update({300:16}),
    lambda x:setattr(x.b.AxialStepover,'NumberOfStepovers',True),
    lambda x:setattr(x.b.AxialStepover,'MultipleBuilder',table((1,.1,0))),
    lambda x:setattr(x.hole,'Depth',float('nan')),lambda x:setattr(x.hole,'Depth',0.),
    lambda x:setattr(x.geo,'UseModelDepth',True)])
def test_spiral_requires_unambiguous_single_local_layer(change):
    x=bore()
    change(x)
    with pytest.raises(ValueError):drivers.cylinder_axis(x.b,x.nx,x.raw,evidence(x,7247))


@pytest.mark.parametrize('key,value',[(7451,.51),(7450,1),(7450,False),(7451,float('inf'))])
def test_combined_motion_requires_live_pitch_agreement(key,value):
    x=bore(2)
    x.raw[key]=value
    with pytest.raises(ValueError):drivers.cylinder_axis(x.b,x.nx,x.raw,evidence(x,7247))


def test_preserve_explicit_indexed_shoulder_limit_without_promoting_a_dormant_pitch():
    x=bore()
    x.b.AxialStepover=step(1,50.)
    x.b.DepthPerRevolution=1
    x.b.AxialDistance.Value=1.
    x.b.RampAngle=NS(Value=1.)
    x.raw.update({7236:6,7245:50.,7450:1,7451:1.})
    route=dict(shoulder_op='PORT',mill='tool',seat_plan=dict(pattern='Spiral',layer_limit_mm=1.))
    state=dict(multiside=dict(port_routes={'feature':route}))
    r=dict(name='PORT',tool_id='tool')
    assert not process._shoulder_spiral(x.b,x.nx,x.raw,{},r)
    assert 'stepdown' not in r
    assert process._shoulder_spiral(x.b,x.nx,x.raw,state,r)
    assert r['stepdown']==1. and r['ramp_deg']==1. and 'axial_mode' not in r
    x.b.AxialDistance.Value=.5
    with pytest.raises(ValueError):process._shoulder_spiral(x.b,x.nx,x.raw,state,r)
    x.b.AxialDistance.Value=1.
    x.b.AxialStepover.StepoverType=5
    with pytest.raises(ValueError):process._shoulder_spiral(x.b,x.nx,x.raw,state,r)


def chain(monkeypatch):
    monkeypatch.setitem(sys.modules,'complex_cam',NS())
    monkeypatch.setattr(bores,'uid',lambda a:'tool')
    state=dict(csv_frame=dict(steps=[]))
    segment=dict(diameter=59.95,depth=3.45,center=[0.,0.,6.],face_tag=2,axis=[0.,0.,1.])
    cylinder=dict(face_tag=2,top_z=6.,bottom_z=2.55,diameter=59.95,depth=3.45)
    row=dict(feature_id='H1',stages=[],face_tags=[1,2],dimensions=dict(
        diameter_mm=59.95,depth_mm=3.45,axial_segments=[cylinder]))
    face=dict(tag=2,uf_type=16,point=[0.,0.,6.],radius=29.975,
              bounds=[-29.975,-29.975,2.55,29.975,29.975,6.])
    plan=dict(process_lookup=dict(items=[row]),analysis=dict(faces=[face]))
    monkeypatch.setitem(bores.PAIRS,'test',('test-library','test-id',{1:(1,['row1','row2','row3'])}))
    for i,pattern in enumerate((2,0,3)):
        x=bore(pattern)
        b=x.b
        data=dict(process_type='13',start_type='13',depth_type='11',top_offset='.5',bottom_offset='0',
                  side_stock='-200',floor_stock='-200',depth_per_cut='-2',spindle_rpm='-1',cut_feed='-1')
        source=dict(process_type='13',line=i+1,subtype=x.raw[106],nx_builder=type(b).__name__,
                    csv_sha256='test',row_sha256='row'+str(i+1),parameter_source=data)
        row['stages'].append(source)
        feed=b.FeedsBuilder.FeedCutBuilder.Value
        prior=dict(feed=feed,spindle=6000.,pitch=.5,side_stock=x.raw[265],floor_stock=x.raw[264],
                   step_type=str(b.AxialStepover.StepoverType),axial_step=x.raw[7245],
                   blank=str(b.BlankDiameter),cut_pattern=str(pattern),axial_mode='0')
        settings=dict(spindle_rpm=6000.,cut_feed=feed,side_stock=x.raw[265],floor_stock=x.raw[264])
        if pattern==0:
            settings.update(level_count=1)
            prior.update(level_count=1)
        else:settings.update(depth_per_cut=.5 if pattern==2 else x.raw[7245])
        ev=dict(name='OP'+str(i),tool='tool',source=source,feature='H1',segment=segment,
                prior=prior,inherited=settings,retained=True,geom_tags=[2],
                depth_control=('HelicalAndSpiral','LevelCount','AxialStepover')[i],
                actual=dict(settings,top_offset=.5,bottom_offset=0.),
                hole=dict(depth=x.hole.Depth,diameter=x.hole.Diameter,area='FACES_CYLINDER_1',tags=[1,2]),
                effective=dict(target_depth=3.45-x.raw[264],target_diameter=x.hole.Diameter))
        if i==0:
            ev.update(clsf_sha256='hash',levels_mm=[2.63],raw_diagnostics=[],
                      full=dict(source_sha256='hash',matched=True,passed=True,guard_tags=[111],part_tags=[222],
                                gouge=dict(holder_collisions=0,gouges=0),
                                allowances=dict(PartStock=0.,FloorStock=0.,WallStock=0.,CheckStock=0.)))
        elif i==1:
            ev.update(floor_origin=[0.,0.,2.63],entry_from_rough=dict(operation='OP0',hash='hash',line=1,
                                                                     starting_depth=3.45-.08))
        if i:
            ev.update(levels_mm=[2.55],raw_diagnostics=[],clsf_sha256='path'+str(i),
                      full=deepcopy(state['csv_frame']['steps'][0]['full']))
            ev['full']['source_sha256']=ev['clsf_sha256']
        state['csv_frame']['steps'].append(ev)
    return state,plan


def read(x,state,plan,index):
    r=dict(name='OP'+str(index),subtype=x.raw[106],tool_id='tool',builder=type(x.b).__name__)
    rows=[dict(id=key,effective=evidence(x,key))for key in (1690,7247)]
    assert process._inherited_bore(x.b,x.nx,x.raw,rows,state,plan,r)
    return r


@pytest.mark.parametrize('committed',[False,True])
def test_floor_matches_only_the_prior_rough_stock(monkeypatch,committed):
    state,plan=chain(monkeypatch)
    steps=state['csv_frame']['steps']
    if not committed:
        steps.pop()
        for ev in steps:ev['retained']=False
    x=bore()
    before=deepcopy(state)
    r=read(x,state,plan,1)
    assert state==before and r['depth']==3.45 and r['stepdown']==.08 and r['axial_mode']=='LevelCount'
    assert 'helix_diameter' not in r
    for change in (lambda s:s[0].update(clsf_sha256='changed'),lambda s:s[0].update(levels_mm=[2.4]),
                   lambda s:s[1].update(floor_origin=[0.,0.,2.5]),lambda s:s[0]['actual'].update(floor_stock=.1),
                   lambda s:s[0]['full'].update(matched=False),lambda s:s[1]['entry_from_rough'].update(hash='other')):
        trial=deepcopy(state)
        change(trial['csv_frame']['steps'])
        with pytest.raises(ValueError):read(x,trial,plan,1)


def test_wall_limit_is_not_clipped_to_depth_and_does_not_override_tool_constraints(monkeypatch):
    state,plan=chain(monkeypatch)
    r=read(bore(3),state,plan,2)
    assert r['stepdown']==16. and r['depth']==3.45 and r['axial_mode']=='AxialStepover'
    assert 'stepover' not in r and 'helix_diameter' not in r
    a=limits.assess(dict(r,kind='flat',fl=10.,length=75.,rpm=6000.,rpm_max=5000.))
    assert a['errors'] and not a['production_release']


@pytest.mark.parametrize('saved',[True,False])
def test_separate_finish_parent_is_recovered_without_changing_stock_history(monkeypatch,saved):
    import WorkbenchBoreFinish as finish
    state,plan=chain(monkeypatch)
    wall=state['csv_frame']['steps'][-1]
    wall.update(name='CV_01_03',clsf_sha256='wallpath',builder='CylinderMillingBuilder')
    monkeypatch.setattr(finish,'_source',lambda state:wall)
    child=deepcopy(wall)
    child.update(name='REST_BORE_01',derived_from=wall['name'],parent_clsf_sha256=wall['clsf_sha256'])
    child['actual']['side_stock']=0.
    child['hole']['diameter']=child['effective']['target_diameter']=59.95
    if saved:child.pop('source')
    state['auxiliary']=[child]
    x=bore(3)
    x.b.CuttingParameters.PartStock.Value=x.raw[265]=0.
    x.hole.Diameter=59.95
    rows=[dict(id=key,effective=evidence(x,key))for key in (1690,7247)]
    r=dict(name='REST_BORE_01',subtype='孔侧',tool_id='tool',builder='CylinderMillingBuilder')
    before=deepcopy(state)
    assert process._inherited_bore(x.b,x.nx,x.raw,rows,state,plan,r)
    assert r['stepdown']==16. and r['axial_mode']=='AxialStepover'
    assert state==before and wall['actual']['side_stock']==.05
    for change in (lambda q:q.update(parent_clsf_sha256='other'),
                   lambda q:q.update(derived_from='CV_01_01'),
                   lambda q:q['actual'].update(side_stock=.05),
                   lambda q:q.update(source={}),lambda q:q.update(tool='other')):
        trial=deepcopy(state)
        change(trial['auxiliary'][0])
        with pytest.raises(ValueError):process._inherited_bore(x.b,x.nx,x.raw,rows,trial,plan,r)


@pytest.mark.parametrize('change', ['radius','axis','top','face','level','row'])
def test_inherited_bore_rejects_wrong_support_geometry_and_chain(monkeypatch,change):
    state,plan=chain(monkeypatch)
    steps=state['csv_frame']['steps']
    if change=='radius':
        plan['analysis']['faces'][0]['radius']+=.04
    elif change=='axis':
        steps[1]['segment']['axis']=[0.,1.,0.]
    elif change=='top':
        plan['process_lookup']['items'][0]['dimensions']['axial_segments'][0]['top_z']+=1.
    elif change=='face':
        steps[1]['geom_tags']=[1]
    elif change=='level':
        steps[1]['levels_mm']=[2.64]
    else:
        steps[2]['source']['row_sha256']='row2'
    with pytest.raises(ValueError):
        read(bore(),state,plan,1)
