"""Project readback tolerance, with independent hard limits."""
import math
import pytest
import WorkbenchMeasure as u
import WorkbenchPreflightComparison as pc
import WorkbenchProcessLimits as limits
import WorkbenchNcm as ncm


@pytest.mark.parametrize('a,b,ua,ub', [
    (2., 2.000003, 'deg', '°'), (2., math.radians(2.0002), 'deg', 'rad'),
    (2.,1.9998,'deg','deg'), (100.,.10001,'mm','m'), (1.,999.9,'mm','µm'),
    (.06,60.006,'mm','μm'), (.002,2.0002,'mm','um'),
    (300.,.005,'mm/min','m/s'), (6000.,200*math.pi,'r/min','rad/s'),
    (0.,0.,'mm','mm'), (-5.,-5.0005,'mm','mm')])
def test_inclusive(a,b,ua,ub):
    assert u.same(a,b,ua,ub)


@pytest.mark.parametrize('a,b,ua,ub',[
    (2.,2.000200001,'deg','deg'), (2.,1.99979999,'deg','deg'),
    (100.,100.010001,'mm','mm'), (0.,1e-14,'mm','mm'),
    (.002,.00200021,'mm','mm'), (1.,1.,'mm','deg'), (1.,1.,'mm','inch'),
    (math.inf,math.inf,'mm','mm'), (True,1.,'mm','mm'), (None,0.,'mm','mm'),
    (False,0.,'mm','mm'), (1.,1.,'mm/min','rpm')])
def test_outside_or_unknown(a,b,ua,ub):
    assert not u.same(a,b,ua,ub)


def test_planned_readback_only():
    a=dict(tool_id='T1',d=10.,fl=20.,ramp_deg=2.,stepdown=1.,stepover=4.,tolerance=.002,
           allowance=1.2,floor_stock=1.2,flutes=2,feed=380.,rpm=5000,mode=1)
    b=dict(a,d=10.001,fl=19.998,ramp_deg=2.000003,stepdown=1.0001,stepover=4.0004,
           tolerance=.0020002,allowance=1.20012,floor_stock=1.19988,feed=380.038,rpm=5000.5)
    assert not pc._changes(a,b)
    for key,x in [('flutes',2.000001),('tool_id','T2'),('mode',1.000001),
                  ('tolerance',.00200021),('stepover',4.000401),('ramp_deg',2.0002001)]:
        assert [q['field'] for q in pc._changes(a,dict(b,**{key:x}))]==[key]
    assert not u.matches('enabled',True,1)
    assert not u.matches('mode',1,1.00001)


def test_real_ratings_not_relaxed():
    r=dict(kind='flat',ramp_deg=2.000003)
    assert not limits.assess(r)['errors']
    assert limits.assess(dict(r,ramp_max=2.))['errors']
    assert limits.assess(dict(r,ramp_deg=2.000201))['errors']
    assert limits.assess(dict(r,feed=300.001,feed_max=300.))['errors']
    fields={'EngageClosedAreaBuilder.EngRetType':4,'EngageClosedAreaBuilder.RampAngle':2.000003}
    for options in ({},{'ramp_max':2.}):
        a=dict(errors=[],review=[])
        ncm.check(dict(fields=fields,unread=[]),options,a)
        assert bool(a['errors'])==bool(options)
