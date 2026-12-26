"""Dimension and source changes must affect the decision, not the part name."""
import math
import pytest
import WorkbenchIndexed as ix
import WorkbenchCatalogCutters as cat


def cutter(d,fl=36.,sha=cat.V9,r=0.):
    return dict(name='D%d-粗'%d,selected_id=sha+':x',sourcekind='flat',
                dimensions_mm=dict(D=d,R=r,FL=fl,L=70.))


def choose(width,tools=None,reserve=.1,thickness=18.,step=4.):
    planes={1:dict(bounds=[0.,0.,11.,38.,width,11.]),
            2:dict(bounds=[39.,0.,5.,60.,32.,5.])}
    job=dict(floors=[1],rear_faces=[2])
    cfg=dict(finish_allowance=reserve,stock_top=1.,stepover=step)
    _,plan=ix.removal_plan(planes,job,tools if tools is not None else [cutter(i)for i in (6,8,10)],
                           cfg,[0.,0.,0.,65.,32.,thickness])
    return plan


@pytest.mark.parametrize('width,expected',[(22.,10),(14.,8),(11.,6)])
def test_stock_selection_uses_available_width(width,expected):
    p=choose(width)
    assert p['rough']=='D%d-粗'%expected
    assert p['finish']!=p['rough']
    assert min(p['estimates_mm'],key=p['estimates_mm'].get)==p['rough']
    assert p['allowance']==.1


def test_tool_reach_source_and_radius_are_checked_before_cost():
    p=choose(30.,[cutter(10,fl=18.),cutter(8,sha='foreign'),cutter(10,r=.2),cutter(6)])
    assert list(p['estimates_mm'])==['D6-粗']
    assert choose(30.,[cutter(10),cutter(10),cutter(8)])['rough']=='D8-粗'


@pytest.mark.parametrize('options',[dict(width=6.),dict(width=30.,tools=[]),
                                     dict(width=30.,step=0.),dict(width=30.,reserve=math.nan),
                                     dict(width=30.,thickness=40.)])
def test_inapplicable_plans_are_not_forced(options):
    with pytest.raises(ValueError):choose(**options)


def test_preserve_custom_feeds_and_avoid_transferring_bulk_rates():
    cfg=dict(spindle_rpm=3000.,cut_feed=600.,approach_feed=150.,retract_feed=600.)
    assert ix.simulation_rates('D10-粗',cfg)['cut_feed']==2000.
    for name in ['D10-精','D1-精','D2-粗','NS_MHR230_D01','D8-粗']:
        assert not ix.simulation_rates(name,cfg)
    for attr in cfg:
        assert not ix.simulation_rates('D6-精',{**cfg,attr:cfg[attr]+1})
    assert cfg['cut_feed']==600.


def test_back_and_front_retain_rough_finish_provenance():
    job=dict(strategy='opposed',marks=[],holes=[],large=[],flat=[])
    names=['SRC_FRONT','FINISH_FRONT','REST_LANDS','SRC_BACK','FINISH_BACK']
    for k,axis in enumerate((ix.Z,ix.BACK)):
        item=dict(feature_id='surface',dimensions=dict(access_axis=axis))
        assert ix.links(job,item,names)==(names[:3] if k==0 else names[3:])
    assert ix.supplemental_links('反面台阶',names)==names[3:]


def test_check_actual_bevel_links_and_reject_steep_transfer():
    from WorkbenchP4Motion import bevel_links
    lines=['GOTO/0,0,1','PAINT/COLOR,36','GOTO/1,0,.987','GOTO/2,0,.974',
           'PAINT/COLOR,42','GOTO/2,0,.5']
    checked=bevel_links(lines)
    assert checked['descending_chords']==2 and .74<checked['max_degrees']<.75
    for target in ['GOTO/.02,0,.99','GOTO/0,0,.999','GOTO/0,NaN,1']:
        with pytest.raises(ValueError):bevel_links(lines[:2]+[target])
    assert bevel_links(['GOTO/1,1,1'])['max_degrees'] is None
