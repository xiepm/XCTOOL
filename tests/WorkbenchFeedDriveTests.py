"""Per-minute milling feed consistency and builder mutation safeguards."""
from pathlib import Path
from types import SimpleNamespace as Box
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
import WorkbenchFeedDrive as drive


def scene():
    state = Box(flutes=2, mode=0, stored=0.057142857, calls=[])
    values = Box(SpindleRpmToggle=1, SpindleRpmBuilder=Box(Value=6000.),
                 FeedPerToothBuilder=Box(Value=state.stored))
    for name in drive._FEEDS:
        setattr(values, name+'Builder', Box(Value=100., Unit=4))
    values.FeedCutBuilder=Box(Value=2000., Unit=1)
    for name in (*drive._FEEDS, 'SpindleRpm'):
        getattr(values,name+'Builder').InheritanceStatus=False
    def update(flag):
        state.calls.append(flag)
        values.FeedPerToothBuilder.Value = values.FeedCutBuilder.Value/values.SpindleRpmBuilder.Value/state.flutes
    def integer(tag, key):
        return {(11,1017):state.flutes,(22,201):state.mode}[(tag,key)]
    api = Box(AskIntValue=integer, AskDoubleValue=lambda tag,key:{(22,4004):state.stored}[(tag,key)])
    nx = Box(UF=Box(UFSession=Box(GetUFSession=lambda: Box(Param=api))),
             CAM=Box(FeedRateUnit=Box(PerMinute=1), FeedsBuilder=Box(RecalculateBasedOn=Box(CutFeedRate=7))))
    values.RecalculateData = update
    return state, (values, nx, Box(Tag=11), Box(Tag=22))


@pytest.mark.parametrize('feed,flutes',[(2000,2),(500,2),(750,3),(850,4)])
def test_only_driven_value_changes(feed, flutes):
    state, args = scene()
    fb, nx, tool, op = args
    state.flutes = flutes
    fb.FeedCutBuilder.Value = feed
    before = drive.sync(*args)
    assert state.calls==[7]
    assert fb.FeedPerToothBuilder.Value==pytest.approx(feed/6000./flutes)
    with pytest.raises(ValueError):
        drive.verify(fb,nx,tool,before,op)
    state.stored=fb.FeedPerToothBuilder.Value
    drive.verify(fb,nx,tool,before,op)


@pytest.mark.parametrize('key, value', [('flutes',0), ('flutes',True), ('flutes',2.1),
    ('mode',1), ('mode',None), ('feed',0.), ('feed',float('nan')), ('rpm',-1.),
    ('rpm',float('inf')), ('unit',2), ('toggle',0)])
def test_unknown_conditions_no_recalculation(key,value):
    state, args = scene()
    fb=args[0]
    target,field={'feed':(fb.FeedCutBuilder,'Value'), 'unit':(fb.FeedCutBuilder,'Unit'),
                  'rpm':(fb.SpindleRpmBuilder,'Value'), 'toggle':(fb,'SpindleRpmToggle')}.get(key,(state,key))
    setattr(target,field,value)
    with pytest.raises(ValueError):
        drive.sync(*args)
    assert state.calls==[]


@pytest.mark.parametrize('key',drive._FEEDS)
@pytest.mark.parametrize('field',['Unit','Value','InheritanceStatus'])
def test_reject_any_feed_drift(key,field):
    state, args = scene()
    fb=args[0]
    update=fb.RecalculateData
    def recalculation(flag):
        update(flag)
        setattr(getattr(fb,key+'Builder'),field,250)
    fb.RecalculateData=recalculation
    with pytest.raises(ValueError):
        drive.sync(*args)


@pytest.mark.parametrize('key',['compensation','stale','changed_rpm','missing_fz'])
def test_rollback_on_late_change(key):
    state, args = scene()
    fb, nx, tool, op = args
    before=drive.sync(*args)
    state.stored=fb.FeedPerToothBuilder.Value
    if key=='compensation':state.mode=1
    if key=='stale':fb.FeedPerToothBuilder.Value=.057
    if key=='changed_rpm':fb.SpindleRpmBuilder.Value+=1.
    if key=='missing_fz':state.stored=None
    with pytest.raises(ValueError):
        drive.verify(fb,nx,tool,before,op)


def active(kind='CavityMillingBuilder'):
    import math
    state,(fb,nx,tool,op)=scene()
    fb.SpindleModeBuilder=Box(Value=0)
    fb.SurfaceSpeedBuilder=Box(Value=150.)
    tool.Name='T'
    nx.CAM.FeedsBuilder.RecalculateBasedOn.SpindleSpeed=15
    nx.CAM.CAMSetup=Box(View=Box(MachineTool=2))
    nx.BasePart=Box(Units=Box(Millimeters=4))
    op.OwningPart=Box(PartUnits=4)
    op.AskPathExists=lambda:False
    op.GetParent=lambda v:tool
    api=nx.UF.UFSession.GetUFSession().Param
    state.doubles={(11,1000):6.,(11,1005):0.,(11,1016):math.radians(120.),
                   (22,4003):math.pi*36,(22,4004):1/6,(22,4005):6000.}
    state.ints={(11,1017):2,(22,4008):0,(22,4013):1}
    if kind!='PointToPointBuilder':
        state.ints[22,201]=0
        state.doubles.update({(11,i):0. for i in (1003,1004,1008)})
    api.AskIntValue=lambda tag,i:state.ints[tag,i]
    api.AskDoubleValue=lambda tag,i:state.doubles[tag,i]
    params=dict(TlDiameterBuilder=6.,TlCor1RadBuilder=0.,TlNumFlutesBuilder=2,TlPointAngBuilder=120.)
    ctx=dict(tools={'T':tool},tool_readback=[dict(source_id='T',parameters=params,name='T')])
    b=type(kind,(),{})()
    b.FeedsBuilder=fb
    return state,(ctx,nx,b,op,'T')


@pytest.mark.parametrize('kind',['CavityMillingBuilder','ZLevelMillingBuilder',
       'VolumeBased25DMillingOperationBuilder','PointToPointBuilder'])
def test_fixed_spindle_even_when_nx_retains_vc(kind):
    import math
    state,args=active(kind)
    ctx,nx,b,op,uid=args
    proof=drive.nominal(*args,drill=kind=='PointToPointBuilder')
    assert state.calls==[15]
    assert b.FeedsBuilder.SurfaceSpeedBuilder.Value==pytest.approx(math.pi*36)
    assert b.FeedsBuilder.FeedPerToothBuilder.Value==pytest.approx(1/6)
    drive.verify_nominal(b,nx,ctx['tools'][uid],op,proof)
    state.calls.clear()
    drive.nominal(*args,drill=kind=='PointToPointBuilder')
    assert not state.calls


@pytest.mark.parametrize('index',[4003,4004,4005,4008,4013])
def test_require_persisted_driver_and_nominals(index):
    state,args=active()
    ctx,nx,b,op,uid=args
    proof=drive.nominal(*args)
    (state.ints if index in (4008,4013) else state.doubles)[22,index]+=1
    with pytest.raises(ValueError):
        drive.verify_nominal(b,nx,ctx['tools'][uid],op,proof)


@pytest.mark.parametrize('bad',['tool','teeth','taper','ball','units','replay','css','arc','mm_rev','conflict'])
def test_no_nominal_rewrite_without_bound_flat_tool(bad):
    state,args=active()
    ctx,nx,b,op,uid=args
    if bad=='tool':op.GetParent=lambda v:Box(Tag=10)
    if bad=='teeth':state.ints[11,1017]=3
    if bad=='taper':ctx['tool_readback'][0]['parameters']['TlTaperAngBuilder']=1.
    if bad=='ball':state.doubles[11,1005]=3.
    if bad=='units':op.OwningPart.PartUnits=1
    if bad=='replay':op.AskPathExists=lambda:True
    if bad=='css':b.FeedsBuilder.SpindleModeBuilder.Value=1
    if bad=='arc':state.ints[22,201]=1
    if bad=='mm_rev':b.FeedsBuilder.FeedCutBuilder.Unit=2
    if bad=='conflict':state.doubles[11,1000]=6.4
    with pytest.raises(ValueError):
        drive.nominal(*args)
    assert not state.calls


@pytest.mark.parametrize('index',[1003,1004,1005,1008])
def test_live_geometry_change_before_and_after_commit(index):
    state,args=active()
    ctx,nx,b,op,uid=args
    proof=drive.nominal(*args)
    state.doubles[11,index]=.001
    with pytest.raises(ValueError):
        drive.verify_nominal(b,nx,ctx['tools'][uid],op,proof)
    with pytest.raises(ValueError):
        drive.nominal(*args)


@pytest.mark.parametrize('key',('SpindleRpm',*drive._FEEDS))
def test_reject_inheritance_drift_without_value_change(key):
    state,args=active()
    ctx,nx,b,op,uid=args
    proof=drive.nominal(*args)
    getattr(b.FeedsBuilder,key+'Builder').InheritanceStatus=True
    with pytest.raises(ValueError):
        drive.verify_nominal(b,nx,ctx['tools'][uid],op,proof)


def test_reject_driven_feed_mutation():
    state,args=active()
    fb=args[2].FeedsBuilder
    fb.RecalculateData=lambda k:setattr(fb.FeedApproachBuilder,'Value',1200.)
    with pytest.raises(ValueError,match='进给'):
        drive.nominal(*args)


@pytest.mark.parametrize('key,addition',[(8100,dict(roles=dict(selected_count=1))),
        (1690,dict(fields=dict(Distance=2.))),(7465,dict(fields=dict(UserDefinedRows=0))),
        (7247,dict(fields=dict(AxialStepover=1.)))])
def test_more_evidence_on_old_receipts_but_new_evidence_is_binding(key,addition):
    from WorkbenchDatum import _check_native_parameters
    old=dict(status='inactive',driver=1,mode='Constant',via='BndStepover')
    if key==8100:old=dict(status='partial',via='GetFeatureGeometry',fields=dict(area='X'))
    def native(view):return [dict(id=key,inherited=False,type=20 if key==8100 else 22,
                                  pending='raw',effective=view)]
    after=dict(old,**addition)
    assert not _check_native_parameters('K',native(old),native(after))
    assert _check_native_parameters('K',native(after),native(old))
    assert _check_native_parameters('K',native(old),native(dict(after,status='unresolved')))
    assert _check_native_parameters('K',native(after),native(dict(after,**{next(iter(addition)):dict(altered=1)})))
