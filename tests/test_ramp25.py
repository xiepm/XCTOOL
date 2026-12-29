"""Offline shop-angle controls. Synthetic builders and CLSF, no NX execution."""
import math
from types import SimpleNamespace as NS

import pytest

import complex_cam as cam
import WorkbenchEntryAudit as motion
import WorkbenchNcm as ncm
import WorkbenchProcessLimits as limits


def controls():
    def value():
        return NS(Value=15., Intent=0, InheritanceStatus=True)

    def entry(mode):
        return NS(EngRetType=mode, RampAngle=15., HelicalRampAngleBuilder=value(),
                  HeightBuilder=value(), MinClearanceBuilder=value(), MinRampLengthBuilder=value())

    nc=NS(EngageClosedAreaBuilder=entry(3), EngageOpenAreaBuilder=entry(4),
          EngageInitialClosedBuilder=entry(5), EngageInitialOpenBuilder=entry(13),
          RetractAreaBuilder=entry(4))
    types=NS(Helical=3, RampOnShape=4, ZigzagRamp=5)
    nx=NS(CAM=NS(ParamValueIntent=NS(PartUnits=0, ToolDep=1),
                 NcmPlanarEngRetBuilder=NS(EngRetTypes=types, MeasureHeightFrom=NS(PreviousLevel=1))))
    return NS(NonCuttingBuilder=nc),nx


def test_floor_override_and_committed_inheritance():
    b,nx=controls()
    actual=cam._template_floor_engage(b,nx,True)
    assert cam._template_floor_engage(b,nx)==actual
    assert actual['ramp_angle_degrees']==1. and actual['height_mm']==3. and actual['min_ramp_percent']==10.
    lead=b.NonCuttingBuilder.EngageClosedAreaBuilder.HelicalRampAngleBuilder
    lead.InheritanceStatus=True
    with pytest.raises(cam.Unsupported):
        cam._template_floor_engage(b,nx)
    lead.InheritanceStatus=False
    lead.Value=3.
    with pytest.raises(cam.Unsupported):
        cam._template_floor_engage(b,nx)


def test_native_mill_drivers_and_inactive_settings():
    b,nx=controls()
    nc=b.NonCuttingBuilder
    assert cam._MILL_ENTRY_MAX_DEG==limits.MILL_ENTRY_MAX_DEG==2.
    cam._planar_mill_ramps(nc,nx.CAM,True)
    cam._planar_mill_ramps(nc,nx.CAM)
    assert nc.EngageClosedAreaBuilder.HelicalRampAngleBuilder.Value==1.
    assert nc.EngageOpenAreaBuilder.RampAngle==nc.EngageInitialClosedBuilder.RampAngle==1.
    assert nc.EngageInitialOpenBuilder.RampAngle==nc.RetractAreaBuilder.RampAngle==15.
    assert nc.EngageClosedAreaBuilder.RampAngle==nc.EngageOpenAreaBuilder.HelicalRampAngleBuilder.Value==15.
    nc.EngageClosedAreaBuilder.HelicalRampAngleBuilder.Value=.75
    nc.EngageOpenAreaBuilder.RampAngle=2.
    cam._planar_mill_ramps(nc,nx.CAM,True)
    assert nc.EngageClosedAreaBuilder.HelicalRampAngleBuilder.Value==.75
    assert nc.EngageOpenAreaBuilder.RampAngle==2.
    nc.EngageInitialClosedBuilder.RampAngle=2.01
    with pytest.raises(cam.Unsupported):
        cam._planar_mill_ramps(nc,nx.CAM)


@pytest.mark.parametrize('mode',[3,4,5])
def test_active_readback_even_without_tool_limit(mode):
    fields={'EngageClosedAreaBuilder.EngRetType':mode,
            'EngageClosedAreaBuilder.HelicalRampAngleBuilder':{'value':2.1},
            'EngageClosedAreaBuilder.DiameterBuilder':{'value':4.,'unit':'mm'},
            'EngageClosedAreaBuilder.RampAngle':2.1}
    assessment=dict(errors=[],review=[])
    ncm.check(dict(fields=fields,unread=[]),{},assessment)
    assert any('车间上限' in e for e in assessment['errors'])


def test_preflight_distinguishes_milling_from_hole_cycles():
    for kind in ('drill','spot','ream','tap','thread_mill'):
        assert not limits.assess(dict(kind=kind,ramp_deg=3.))['errors']
    assert limits.assess(dict(kind='flat',ramp_deg=2.01,ramp_max=15.))['errors']
    assert limits.assess(dict(kind='flat',ramp_deg=1.,ramp_max=.75))['errors']
    assert not limits.assess(dict(kind='flat',ramp_deg=2.))['errors']


@pytest.mark.parametrize('circle',[False,True])
def test_actual_descent_cannot_inherit_legacy_steep_angle(circle):
    frame=(0,0,0,1,0,0,0,1,0)
    box=(-10,-10,-5,10,10,1)
    rec=dict(d=6.,fl=25.,feed=100.,ramp_deg=3.)

    def trace(deg,start):
        end=start-math.tan(math.radians(deg))*(math.tau*2 if circle else 10.)
        path=['RAPID','GOTO/2,0,8,0,0,1','FEDRAT/MMPM,100','GOTO/2,0,%s'%start]
        if circle:
            path.append('CIRCLE/0,0,%s,0,0,1,2'%end)
        x=2 if circle else -8
        path.extend(['GOTO/%s,0,%s'%(x,end),'GOTO/%s,0,8'%x,'END-OF-PATH'])
        return motion._trace(path,frame,rec,box,[])

    trace(1.5,1.1)
    trace(2.5,5.)  # Entire feed above stock.
    with pytest.raises(ValueError,match='超出'):
        trace(2.5,1.1)
    rec['ramp_max']=1.
    with pytest.raises(ValueError,match='刀具上限'):
        trace(1.5,1.1)
