"""Exercise independent NX driver, unit and pitch checks with synthetic evidence."""
from types import SimpleNamespace as NS
import pytest
import WorkbenchRadialEntry as entry


def fixture():
    q = entry.trial(dict(depth_per_cut=1.,stepover=4.),12.,38.1,50.)
    cyl = NS(CutPatternTypes=NS(HelicalAndSpiral='mixed'),
             DiameterForHelixTypes=NS(Diameter='diameter'),
             DepthPerRevolutionTypes=NS(Distance='pitch'))
    nx = NS(CAM=NS(CylinderMillingBuilder=cyl,ParamValueIntent=NS(PartUnits='mm'),
                   StepoverBuilder=NS(StepoverTypes=NS(Constant='constant'))))
    def mm(value):return NS(Intent='mm',Value=value)
    def step(value):return NS(StepoverType='constant',DistanceBuilder=mm(value))
    b = NS(HelixDiameter=mm(19.8),AxialDistance=mm(.4),RadialStepover=step(4.),
           AxialStepover=step(1.),CutPattern='mixed',DiameterForHelix='diameter',
           DepthPerRevolution='pitch')
    return q,b,nx,{7453:19.8,7451:.4,272:4.,7245:1.}


def test_distinguish_orbit_from_hole_and_swept_diameters():
    q,b,nx,raw=fixture()
    entry.read(b,nx,q,raw)
    assert q['helix_diameter']==pytest.approx(7.8)
    assert q['layer']==1. and q['pitch']==.4 and q['radial']==4.
    assert q['ramp_deg']==pytest.approx(.9351894)
    b.RadialStepover.DistanceBuilder.Intent='percentage'
    with pytest.raises(ValueError,match='radial'):entry.read(b,nx,q,raw)


@pytest.mark.parametrize('index',[7453,7451,272,7245])
def test_independent_readback_must_agree(index):
    q,b,nx,raw=fixture()
    raw[index]+=.01
    with pytest.raises(ValueError):entry.read(b,nx,q,raw)


@pytest.mark.parametrize('arg',[0.,-1.,float('inf'),float('nan'),True,None])
def test_depth_must_be_measurable(arg):
    with pytest.raises(ValueError):entry.trial(dict(depth_per_cut=arg,stepover=4.),12.,38.1,50.)


def test_small_bore_cannot_inherit_a_large_pitch():
    q=entry.trial(dict(depth_per_cut=.2,stepover=2.),5.,16.,8.)
    assert q['pitch'] < .2 and q['ramp_deg'] <= 1.
    with pytest.raises(ValueError):entry.trial(dict(depth_per_cut=1.,stepover=4.),12.,18.,35.)
