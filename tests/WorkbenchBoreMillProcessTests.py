"""D12 source and snapshot tests with installed templates, no NX session required."""
from contextlib import nullcontext
from copy import deepcopy
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/d) for d in ('src','runtime/xc','runtime/p08')]
import WorkbenchCsv as csv
import WorkbenchCsvBoreMill as bm
import WorkbenchCsvCycles as cycles
import WorkbenchMatch as match
import WorkbenchProcess as process
import xc_part_process_config as cfg


@pytest.fixture(scope='module')
def profiles():
    index=match.catalog(cfg,{})[0]
    native=csv.native_map()
    profiles={}
    for h in bm.PROFILES:
        ref,table=index['hole',h]
        rows=csv.validate_rows(ref,table,match.checked(ref))
        stages=[]
        for n in range(508,513):
            row=rows[n]
            f=row['fields']
            key=csv.native_key(row)
            stages.append(dict(process_type=f['process_type'],template=key[0],subtype=key[1],tool=f['tool_name'],
                               csv_sha256=h,line=n,row_sha256=row['source']['row_sha256'],
                               native_sha256=native[key]['sha256'],nx_builder=native[key]['builder'],
                               nx_subtype=True,unique_tool=True,parameter_source=f))
        segment=dict(face_tag=2,diameter=12.,depth=14.7,top_z=23.7,bottom_z=9.)
        dims=dict(family=15,segments=1,axial_segments=[segment],diameter_mm=12.,depth_mm=14.7,
                  seed_face_tags=[2],cone_face_tags=[3],shoulder_face_tags=[])
        item=dict(feature_id='H_001',kind='blind_bore',name='精孔D12盲铣',limits=[bm.NOTICE],
                  base_status='unknown',level='P1',state='csv',thread_data=[],dimensions=dims,
                  source=dict(sha256=h,line=500),face_tags=[1,2,3],stages=stages)
        assert bm.valid(item)
        profiles[h]=item
    return profiles


def example(monkeypatch,profiles,line,h=bm.TABLES[0]):
    item=deepcopy(profiles[h])
    plan=dict(process_lookup=dict(items=[item]))
    a=deepcopy(item['stages'][line-508])
    f=a['parameter_source']
    uid=bm.uid(a)
    ev=dict(source=a,feature='H_001',name='CV_01_01',builder=a['nx_builder'],tool=uid)
    attrs=dict(XC_CSV_TABLE=h,XC_CSV_LINE=str(line),XC_CSV_HASH=a['row_sha256'],
               XC_CSV_TEMPLATE=a['native_sha256'],XC_CSV_FEATURE='H_001',XC_CSV_TOOL=uid)
    tool=NS(Tag=10,Name='CY1',GetStringUserAttribute=lambda key,_:uid if key=='XC_TOOL_SOURCE_ID' else '')
    op=NS(Tag=9,Name=ev['name'],GetStringUserAttribute=lambda key,_:attrs.get(key,''),GetParent=lambda _:tool)
    cone=line==512 or line==508 and h not in bm.STEEL
    codes=(1,5) if cone else {508:(2,4),509:(2,0),510:(1,1),511:(1,1)}[line]
    d,length,fl={(1,5):(6.,75.,3.),(1,1):(6.,75.,50.),(2,4):(3.,50.,35.),(2,0):(10.,50.,35.)}[codes]
    proof=dict(selected_id=uid,codes=codes,diameter=d,flute=fl,length=length,radius=0.,flutes=2)
    state=dict(csv_frame=dict(steps=[ev]),tools=[dict(name=tool.Name,source_id=uid,chamfer_45=cone,
               parameters=dict(TlTaperAngBuilder=45.),tool_check=proof)])
    params={1000:d,1001:length,1002:fl,1005:0.,1016:math.radians(90. if line==508 else 120.),
            1017:2,1003:math.pi/4,7357:3.,265:-.3,264:0.}
    uf=NS(Cutter=NS(AskTypeAndSubtype=lambda tag:codes),Oper=NS(AskOperType=lambda tag:450),
          So=NS(AskPointOfXform=lambda tag:[18.,24.,22.]),
          Param=NS(AskDoubleValue=lambda tag,k:params[k],AskIntValue=lambda tag,k:params[k],AskTagValue=lambda tag,k:3))
    b=type(a['nx_builder'],(),{})()
    b.Destroy=lambda:None
    rate,speed=float(f['cut_feed']),float(f['spindle_rpm'])
    b.FeedsBuilder=NS(FeedCutBuilder=NS(Value=rate,Unit=1),SpindleRpmToggle=1,SpindleRpmBuilder=NS(Value=speed))
    oc=NS(CreateBuilder=lambda _:b,CreatePointToPointBuilder=lambda _:b,CreatePlanarMillingBuilder=lambda _:b)
    part=NS(CAMSetup=NS(CAMOperationCollection=oc))
    cyl=NS(CutPatternTypes=NS(Helical=1,Circular=3,Spiral=0),DepthPerRevolutionTypes=NS(Distance=0,RampAngle=1))
    nx=NS(CAM=NS(CAMSetup=NS(View=NS(MachineTool=1)),FeedRateUnit=NS(PerMinute=1),CylinderMillingBuilder=cyl,
                 StepoverBuilder=NS(StepoverTypes=NS(Constant=1))),UF=NS(UFSession=NS(GetUFSession=lambda:uf)),
          Session=NS(GetSession=lambda:NS(Parts=NS(Work=part))))
    fields=[dict(id=106,value=a['subtype'])]
    monkeypatch.setattr(process,'inventory',lambda *args:(fields,''))
    monkeypatch.setattr(process.evidence,'collect',lambda *args:None)
    monkeypatch.setattr(process.ncm,'capture',lambda b:None)
    monkeypatch.setitem(sys.modules,'complex_cam',NS(_core=NS(_builder=nullcontext)))
    rec={}
    ptp=NS(read=lambda tag:rec)
    monkeypatch.setitem(sys.modules,'xc_hole_source_native',NS(Legacy450=lambda _:ptp))
    origin=dict(face_tag=2,rim=3,center=[18.,24.,24.],axis=[0.,0.,1.],diameter=12.,depth=15.)
    if line in (510,511):
        rough=line==510
        ev['segment']=origin
        ev['hole']=dict(depth=15.,diameter=11.8 if rough else 12.,area='A',tags=[1,2,3])
        ev['effective']=dict(target_depth=15.,target_diameter=ev['hole']['diameter'])
        ev['depth_control']='AxialDistance' if rough else 'AxialStepover'
        ev['actual']={k:float(f[k]) for k in ('spindle_rpm','cut_feed','side_stock','floor_stock',
                                              'depth_per_cut','top_offset','bottom_offset')}
        b.CuttingParameters=NS(PartStock=NS(Value=.1 if rough else 0.),BottomStock=NS(Value=0.),
                               TopOffset=NS(Distance=.3 if rough else 0.),BottomOffset=NS(Distance=0.))
        b.CutPattern=1 if rough else 3
        ev['prior']=dict(cut_pattern=str(b.CutPattern))
        b.DepthPerRevolution=0 if rough else 1
        b.AxialDistance=NS(Value=.5 if rough else 99.)
        b.AxialStepover=NS(StepoverType=1,DistanceBuilder=NS(Value=99. if rough else 8.))
        hs=NS(Depth=15.,Diameter=ev['hole']['diameter'],GetMachiningFeature=lambda:NS(GetFaces=lambda:[NS(Tag=i) for i in (1,2,3)]))
        b.Geometry=NS(HoleBossGeom=NS(HoleList=NS(GetContents=lambda:[hs])))
        b.GetFeatureGeometry=lambda:NS(GetMachiningArea=lambda:'A')
    else:
        ev['cycle_origin']=origin
        ev['actual']=dict(spindle_rpm=speed,feed=rate,units='1',toggle=1)
        if line==512:
            ev['actual'].update(floor=22.,side_stock=-.3,floor_stock=0.)
        else:
            spot=line==508
            ev['segment']=cycles.target(origin,a)
            ev['prior']=dict(cycle=4 if spot else 6)
            peck=0. if spot else (1.5 if h in bm.STEEL else 3.)
            ev['actual'].update(cycle=ev['prior']['cycle'],depth_type=int(spot),depth=1.5 if spot else 0.,
                                cut_feed=rate,peck=peck,peck_mode=int(not spot))
            rec.update(ints={13:ev['prior']['cycle'],14:int(spot),30:int(not spot)},
                       doubles={13:rate,18:1.5 if spot else 0.,33:peck})
    cache={}
    def read(entry=None):
        return process.snapshot(part,nx,op,uf,cache,state,plan,entry or dict(subtype=a['subtype']))['record']
    return NS(read=read,op=op,attrs=attrs,b=b,ev=ev,fields=fields,params=params,rec=rec,proof=proof,uf=uf,tool=tool)


@pytest.mark.parametrize('h',bm.TABLES,ids=lambda h:h[:8])
@pytest.mark.parametrize('line',range(508,513))
def test_committed_and_reopened(monkeypatch,profiles,h,line):
    x=example(monkeypatch,profiles,line,h)
    r=x.read()
    assert r['kind']=={508:'spot',509:'drill',510:'flat',511:'flat',512:'chamfer'}[line]
    assert r['depth']=={508:1.5,512:2.}.get(line,15.) and r['hole_diameter']==12.
    assert r['tool_id']==bm.uid(x.ev['source'])
    if line in (510,511):
        assert r['stepdown']==(.5 if line==510 else 8.)
        assert r['wall_stock']==(.1 if line==510 else 0.) and r['floor_stock']==0.
        assert 'axial_step' not in r
        if line==510:
            assert r['helix_diameter']==pytest.approx(5.8)
            assert 1.57<r['ramp_deg']<1.58
        else:assert 'ramp_deg' not in r and 'helix_diameter' not in r
    elif line==512 or line==508 and h not in bm.STEEL:
        assert 'point_angle' not in r and r['taper_angle_deg']==45. and r['chamfer_width_mm']==3.
        if line==512:assert r['wall_stock']==-.3 and r['floor_stock']==0. and 'stepdown' not in r
    elif line==509:
        assert r['peck_mm']==(1.5 if h in bm.STEEL else 3.) and r['point_angle']==pytest.approx(120.)
    else:assert r['point_angle']==90.
    x.attrs[process.ID]=x.op.Name
    x.op.Name='Renamed'
    assert x.read(x.ev)==r


@pytest.mark.parametrize('line,change',[
    (508,lambda x:x.fields.clear()),
    (508,lambda x:x.params.update({1003:math.radians(89.)})),
    (508,lambda x:x.attrs.update(XC_CSV_TABLE=bm.TABLES[1])),
    (509,lambda x:x.rec['doubles'].update({33:2.})),
    (509,lambda x:x.params.update({1016:math.radians(118.)})),
    (510,lambda x:setattr(x.b,'DepthPerRevolution',1)),
    (510,lambda x:setattr(x.b.AxialDistance,'Value',.6)),
    (510,lambda x:x.ev['effective'].update(target_diameter=12.)),
    (510,lambda x:x.ev['segment'].update(depth=14.7)),
    (511,lambda x:setattr(x.b,'CutPattern',1)),
    (511,lambda x:setattr(x.b.AxialStepover,'StepoverType',2)),
    (511,lambda x:x.ev.update(depth_control='AxialDistance')),
    (511,lambda x:x.proof.update(selected_id='same name, different tool')),
    (511,lambda x:setattr(x.tool,'GetStringUserAttribute',lambda *args:'wrong source')),
    (512,lambda x:setattr(x.uf.Cutter,'AskTypeAndSubtype',lambda tag:(1,1))),
    (512,lambda x:x.params.update({7357:2.99})),
    (512,lambda x:x.params.update({265:.3})),
    (512,lambda x:x.ev['actual'].update(floor=21.)),
    (512,lambda x:setattr(x.uf.So,'AskPointOfXform',lambda tag:[18.,24.,21.])),
    (512,lambda x:setattr(x.uf.So,'AskPointOfXform',lambda tag:[19.,24.,22.])),
])
def test_readback_refuses_unproven_bindings(monkeypatch,profiles,line,change):
    x=example(monkeypatch,profiles,line)
    change(x)
    with pytest.raises(ValueError):x.read()
