"""CONTROL 0.6.5. Never infer a tool from diameter, or a depth from local Z alone."""
from types import SimpleNamespace as NS

import pytest
import WorkbenchCatalogCutters as cat
import WorkbenchGouge as gouge
import WorkbenchNativeDrill as drill
import WorkbenchOriginal as original
import WorkbenchRecut as rest


def bore():
    return dict(kind='stepped_through_bore',
                stages=[dict(subtype=x) for x in ('DRILLING','COUNTERBORING','BORING')],
                segments=[dict(axis=[0,0,1],center=[22,35,35],diameter=18,depth=7),
                          dict(axis=[0,0,1],center=[22,35,28],diameter=10,depth=23)])


def test_counterbore_is_only_for_proven_pilot():
    row=bore()
    assert cat.route(dict(sha256=cat.V9),row,row['segments'])
    assert not cat.route(dict(sha256='unknown'),row,row['segments'])
    for sub,dia in [('COUNTERBORING',17.8),('BORING',18.)]:
        target=dict(row['segments'][0])
        tool=cat.select(row,sub,target,None)
        assert target['depth']==8.6 and target['shoulder_depth']==7
        assert tool['dimensions_mm']['D']==dia
        assert cat.fields(tool)['TlPilotDiaBuilder']==6.5
    for key,bad in [('depth',1.6),('center',[22,35,27]),('axis',[0,0,-1]),('diameter',9.95)]:
        row=bore()
        row['segments'][1][key]=bad
        assert not cat.route(dict(sha256=cat.V9),row,row['segments'])
        with pytest.raises(ValueError):cat.select(row,'BORING',dict(depth=7),None)


def test_slot_neck_and_radial_reach():
    def levels(side):
        faces=[dict(normal=[1.,0,0],bounds=[x,0,z,x,150,z+8])
               for x,z in [(0,10),(21,10),(side,18),(15,18)]]
        return original.slot_levels(dict(undercut_tool=cat.spec('899840')),faces,[0,0,0,220,150,35])
    assert len(levels(6.))==8
    with pytest.raises(ValueError):levels(6.15)
    with pytest.raises(ValueError):levels(6.5)


def test_new_native_stock_policy_and_readback():
    spec=cat.spec('9007230040000')
    attrs=dict(XC_CATALOG_CODE=spec['catalog_code'],XC_CATALOG_STATUS=spec['inventory'],
               XC_TOOL_SOURCE_ID=spec['selected_id'],XC_CATALOG_URL=spec['source'])
    builder=NS(**{k:NS(Value=v) for k,v in cat.fields(spec).items()},Destroy=lambda:None)
    part=NS(PartUnits='mm',CAMSetup=NS(CAMGroupCollection=NS(CreateDrillStdToolBuilder=lambda t:builder)))
    tool=NS(Name=cat.PREFIX+spec['name'],OwningPart=part,GetUserAttributes=lambda:[NS(Title=k) for k in attrs],
            GetStringUserAttribute=lambda k,i:attrs[k])
    op=type('HoleDrilling',(),{})()
    op.Tag=3
    op.OwningPart=part
    op.GetParent=lambda view:tool
    op.GetStringAttribute=lambda key:'hole_making/SPOT_DRILLING'
    nx=NS(CAM=NS(CAMSetup=NS(View=NS(MachineTool=1))),BasePart=NS(Units=NS(Millimeters='mm')),
          UF=NS(UFSession=NS(GetUFSession=lambda:NS(Param=NS(AskDoubleValue=lambda t,k:0.)))))
    assert gouge.stock_policy(op,nx)['mode']=='operation_stock'
    for key in attrs:
        old=attrs[key]
        attrs[key]='other'
        with pytest.raises(ValueError):cat.verify(tool,spec)
        attrs[key]=old
    builder.TlPointAngBuilder.Value=118.
    with pytest.raises(ValueError):gouge.stock_policy(op,nx)


def test_side_hole_linear_motion():
    seg=dict(center=[-10,82,17],depth=19.,axis=[-1,0,0],clearance_abs=21.,approach_mm=3.)
    text="""MSYS/0,0,0,0,0,-1,1,0,0
RAPID
GOTO/82,-17,21,0,0,1
FEDRAT/MMPM,150
GOTO/82,-17,13
FEDRAT/600
GOTO/82,-17,-9
GOTO/82,-17,13
RAPID
GOTO/82,-17,21"""
    # X=-10 projects to +10 on the side axis.
    assert drill.linear_check(text,seg)['return_verified']
    for bad in [text.replace(',-9',',-8'),text.replace('82','81.99'),text.replace('150','nan'),
                text.replace('0,0,-1','0,0,1'),text.replace('RAPID','FEDRAT/100'),text+'\nCYCLE/OFF']:
        with pytest.raises(ValueError):drill.linear_check(bad,seg)


def test_recut_checks_absolute_floor_and_frame():
    pts='MSYS/110,85,35,1,0,0,0,1,0\nGOTO/22,-30,-17'
    box=[124,35,18,159,64,35]
    rest.validate_path(pts,box)
    for alt in [pts.replace('-17','-17.1'),pts.replace('35','nan'),pts.replace('1,0,0,0','1,0,0,1'),
                pts.replace('0,1,0\n','0,-1,0\n'),pts.splitlines()[1],pts+'\n'+pts]:
        with pytest.raises(ValueError):rest.validate_path(alt,box)
