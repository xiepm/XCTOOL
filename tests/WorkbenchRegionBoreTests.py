"""Offline source/geometry and native readback guards for the regional blind milling route."""
from copy import deepcopy
import math
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/k) for k in ('src','runtime/xc','runtime/p08')]
import WorkbenchCsv as csv
import WorkbenchCsvMilling as milling
import WorkbenchCsvTools as tools
import WorkbenchMatch as match
import WorkbenchPreflightComparison as comparison
import WorkbenchProcess as process
import WorkbenchRegions as regions
import WorkbenchXctool as xc
import xc_part_process_config as cfg


def ref(role,key):
    item=xc.item(cfg,role,key)
    return dict(path=item['path'],sha256=item['sha256'])


def example(block=18):
    source=ref('hole','supplement::XC增补-V9复杂吸盘孔')
    library=ref('tool_library','installed::XCWB_V9_Complex')
    raw=match.checked(source)
    rows=csv.validate_rows(source,match.source_table('hole',source),raw)
    native=csv.native_map()
    kind,d,lines=milling.HOLE_TABLES[source['sha256']][block]
    stages=[]
    for line in lines:
        row=rows[line]
        f=row['fields']
        key=csv.native_key(row)
        stages.append(dict(process_type=f['process_type'],template=key[0],subtype=key[1],tool=f['tool_name'],
                           csv_sha256=source['sha256'],line=line,row_sha256=row['source']['row_sha256'],
                           native_sha256=native[key]['sha256'],nx_builder=native[key]['builder'],
                           nx_subtype=True,unique_tool=True,parameter_source=f))
    x,y,z=21.,23.,19.
    bottom=6.
    radius=d/2
    segment=dict(face_tag=2,top_z=z,bottom_z=bottom,depth=z-bottom,diameter=d)
    dims=dict(segments=1,axial_segments=[segment],seed_face_tags=[2],diameter_mm=d,depth_mm=z-bottom)
    item=dict(kind=kind,feature_id='hole',dimensions=dims,level='P1',state='csv',face_tags=[1,2],
              thread_data=[],source=dict(source,line=block),stages=stages)
    hole=dict(kind='blind',termination='blind',through=False,face_tags=[2],segments=[deepcopy(segment)],
              depth=z-bottom,center=[x,y,z],entry_z=z,bottom_z=bottom,
              entry_face_tags=[3],bottom_face_tags=[1],exit_face_tags=[])
    def ring(e,h,t):
        return dict(tag=e,face_tags=[t,2],circular=True,body_tag=13,
                    arc_geometry=dict(center=[x,y,h],axis=[0,0,-1],sweep_radians=math.tau,radius=radius))
    faces=[
        dict(uf_type=22,tag=1,normal=[0,0,1],edge_tags=[10],
             bounds=[x-radius,y-radius,bottom,x+radius,y+radius,bottom]),
        dict(uf_type=16,tag=2,direction=[0,0,1],point=[x,y,z],sense=-1,radius=radius,edge_tags=[10,11],
             bounds=[x-radius,y-radius,bottom,x+radius,y+radius,z]),
        dict(uf_type=22,tag=3,normal=[0,0,1],edge_tags=[11,12],bounds=[0,0,z,80,50,z])]
    analysis=dict(faces=faces,edges=[ring(10,bottom,1),ring(11,z,3)],holes=[hole],body_tag=13,
                  bounds=[0,0,0,80,50,z],units='mm',size=[80,50,z])
    return dict(analysis=analysis,process_lookup=dict(items=[item],tool_library=library),
                workbench_binding=dict(resources=dict(hole=source,tool_library=library.copy())),config=dict(stock_top=1.))


def eligible(plan):
    row=plan['process_lookup']['items'][0]
    return regions.regional_blind_mill(plan,row,{f['tag']:f for f in plan['analysis']['faces']})


@pytest.mark.parametrize('block',[18,27])
def test_table_sequence_and_geometry_are_not_rewritten(block):
    plan=example(block)
    snapshot=deepcopy(plan)
    assert eligible(plan)
    assert plan==snapshot


def test_only_complete_bound_coaxial_chains():
    original=example()
    mutations=[
        lambda q,i,a:i.update(level='P3'),
        lambda q,i,a:i.update(thread_data=[{'pitch':1}]),
        lambda q,i,a:i['source'].update(line=27),
        lambda q,i,a:i['stages'].pop(1),
        lambda q,i,a:i['stages'][1].update(tool='D6-粗'),
        lambda q,i,a:i['stages'][0].update(row_sha256='0'*64),
        lambda q,i,a:i['stages'][2].update(native_sha256='0'*64),
        lambda q,i,a:i['stages'][0].update(equivalent={}),
        lambda q,i,a:i['stages'][2]['parameter_source'].update(floor_stock='0.1'),
        lambda q,i,a:q['process_lookup']['tool_library'].update(sha256='0'*64),
        lambda q,i,a:q['workbench_binding']['resources']['hole'].update(path='unbound'),
        lambda q,i,a:i['dimensions'].update(access_axis=[0,1,0]),
        lambda q,i,a:i['dimensions'].update(cone_face_tags=[4]),
        lambda q,i,a:a['faces'][0].update(normal=[0,0,-1]),
        lambda q,i,a:a['faces'][1].update(sense=1),
        lambda q,i,a:a['faces'][1].update(direction=[.01,0,1]),
        lambda q,i,a:a['faces'][1].update(radius=float('nan')),
        lambda q,i,a:a['edges'][1]['arc_geometry'].update(center=[22,23,19]),
        lambda q,i,a:a['edges'][0]['arc_geometry'].update(sweep_radians=math.pi),
        lambda q,i,a:a['edges'][0].update(body_tag=1),
        lambda q,i,a:a['holes'][0].update(through=True),
        lambda q,i,a:a['holes'][0]['segments'][0].update(depth=12.),
        lambda q,i,a:q['process_lookup']['items'].append(dict(face_tags=[1])),
        lambda q,i,a:q['config'].update(stock_top=-1.),
        lambda q,i,a:q['config'].update(stock_top=60.)]
    for index,change in enumerate(mutations):
        q=deepcopy(original)
        change(q,q['process_lookup']['items'][0],q['analysis'])
        assert not eligible(q),index


def test_cylinder_cutting_parameters_are_authoritative():
    part=NS(PartStock=NS(Value=.1),BottomStock=NS(Value=.01))
    builder=NS(CuttingParameters=part,CutParameters=NS(FloorStock=NS(Value=0)))
    record=dict(tool_id='a',wall_stock=.5,floor_stock=0.)
    process._cylinder_stock(builder,record)
    assert record==dict(tool_id='a',wall_stock=.1,floor_stock=.01)
    assert comparison._changes(dict(record),record)==[]
    part.BottomStock.Value=0.
    observed=dict(record)
    process._cylinder_stock(builder,observed)
    assert [v['field'] for v in comparison._changes(record,observed)]==['floor_stock']
    for field in [part.PartStock,part.BottomStock]:
        for x in [None,float('nan'),True]:
            field.Value=x
            observed=dict(record)
            with pytest.raises(ValueError):process._cylinder_stock(builder,observed)
            assert observed==dict(tool_id='a')
        field.Value=.01


def test_tool_shape_preserved_without_granting_plunge_capability():
    plan=example()
    tool=tools.Library(plan['process_lookup']['tool_library']).read('D10-粗')
    uid=tool['selected_id']
    rec=dict(name='op',builder='HoleDrillingBuilder',subtype='DRILLING',tool='NATIVE',
             tool_id=uid,source_name=tool['name'],d=10.,length=75.,fl=50.,radius=0.,flutes=2)
    params=dict(TlDiameterBuilder=10.,TlHeightBuilder=75.,TlFluteLnBuilder=50.,
                TlCor1RadBuilder=0.,TlNumFlutesBuilder=2)
    saved=dict(name=rec['tool'],source_id=uid,source_name=tool['name'],parameters=params,
               source_metadata=dict(source_id=uid,flute_count=2))
    state=dict(tools=[saved])
    assert process._flat_drill_source(rec,state,plan)
    for change in [dict(tool_id=uid+'0'),dict(d=9.),dict(fl=45.),dict(radius=1.),dict(flutes=3),
                   dict(tool='OTHER'),dict(source_name='D6-粗')]:
        assert not process._flat_drill_source(dict(rec,**change),state,plan)
    assert not process._flat_drill_source(rec,dict(tools=[saved,saved]),plan)
    assert not process._flat_drill_source(rec,dict(tools=[dict(saved,parameters=dict(params,TlDiameterBuilder=12.))]),plan)
    rec['kind']='flat'
    assessment=dict(review=[],errors=[],derived={})
    process.crosscheck(dict(record=rec,native=[]),assessment)
    assert any('中心出刃' in note and '禁止直接上机' in note for note in assessment['review'])
    assert rec['kind']=='flat' and rec['subtype']=='DRILLING'



def shoulder_example():
    import WorkbenchCatalogCutters as cat
    first=cat.spec('VAPDSCBD1780')
    u=dict(center=[12.,10.,25.],axis=[0.,0.,1.],depth=7.,diameter=18.,face_tag=4)
    v=dict(center=[12.,10.,18.],axis=u['axis'],depth=18.,diameter=10.,face_tag=5)
    bottom=dict(v,center=u['center'],depth=25.,explicit_nx_drill=True,rim=4)
    drill=dict(selected_id=cat.V9+':24:11086',sourcekind='flat',sha256=cat.V9,dimensions_mm=dict(D=10.))
    t=dict(segment=bottom,tool=drill,feature_drill=True)
    move=dict(feedto=-25.,return_verified=True,source='NX SingleMoves',axis=u['axis'])
    gauge=dict(completed=True,native_status='1',gouges=0,holder_collisions=0,
               diagnostics=dict(execution_observed=True,codes=[]),check_scope=dict(holder_requested=True))
    pilot=dict(name='A',retained=True,tool=drill['selected_id'],segment=deepcopy(bottom),
               motion_readback=move,length=52.,gouge=gauge)
    stages=[dict(name='A',status='CHECKED',stage=dict(subtype='DRILLING'),targets=[t],attempts=[pilot])]
    for name,code,sub in [('B','VAPDSCBD1780','COUNTERBORING'),('C','VAPDSCBD1800','BORING')]:
        seg=dict(u,shoulder_depth=7.,depth=8.6,explicit_nx_drill=True,approach_mm=3.,clearance_abs=35.)
        stages.append(dict(name=name,stage=dict(subtype=sub),targets=[dict(segment=seg,tool=cat.spec(code),feature_drill=True)]))
    tool_id=first['selected_id']
    saved=dict(name=cat.PREFIX+first['name'],source_id=tool_id,catalog=deepcopy(first),
               assembly=dict(builder_readback_matches=True),parameters=cat.fields(first))
    state=dict(operations=['A'],rows=[dict(kind='stepped_through_bore',segments=[u,v],native=stages)],tools=[saved])
    uf=NS(Cutter=NS(AskTypeAndSubtype=lambda tag:(2,7)))
    attrs=dict(XC_TOOL_SOURCE_ID=tool_id,XC_CATALOG_CODE=first['catalog_code'],
               XC_CATALOG_URL=first['source'],XC_CATALOG_STATUS=first['inventory'])
    tb=NS(Destroy=lambda:None,**{k:NS(Value=v)for k,v in cat.fields(first).items()})
    setup=NS(CAMGroupCollection=NS(CreateDrillCounterboreToolBuilder=lambda tool:tb))
    cutter=NS(Tag=15,Name=saved['name'],OwningPart=NS(CAMSetup=setup),GetStringUserAttribute=lambda k,i:attrs[k])
    rec=dict(name='B',builder='HoleDrillingBuilder',subtype='DRILLING',tool_id=tool_id,tool=saved['name'],
             kind='long',point_angle=0.,d=17.8,radius=0.,length=134.6,fl=63.,flutes=2)
    op=NS(GetToolDrivePoint=lambda:'SYS_CL_TIP',HoleDepth=NS(Value=8.6))
    return uf,cutter,state,rec,op


def test_counterbore_is_not_a_zero_angle_drill():
    import WorkbenchProcessLimits as limits
    uf,tool,state,rec,b=shoulder_example()
    assert any('point_angle' in msg for msg in limits.assess(rec)['errors'])
    confirmed=process._counterbore_tool(uf,tool,state,rec)
    process._counterbore_parameters(rec,confirmed,b)
    assert 'point_angle' not in rec and rec['uf_point_angle_deg']==0.
    assert (rec['catalog_face_deg'],rec['catalog_pilot_deg'])==(180.,118.)
    assert (rec['pilot_diameter_mm'],rec['pilot_projection_mm'])==(6.5,1.6)
    a=limits.assess(rec)
    process.crosscheck(dict(record=rec,native=[]),a)
    assert not a['errors'] and not a['production_release'] and any('UF1016' in msg for msg in a['review'])
    assert 'ideal_tip_mm' not in a['derived']
    assert comparison._changes(rec,dict(rec,pilot_projection_mm=2.))[0]['field']=='pilot_projection_mm'
    for kind in ['drill','spot','long']:
        assert any('point_angle' in m for m in limits.assess(dict(kind=kind,d=6.,point_angle=0.))['errors'])


def test_bad_counterbore_cannot_clear_the_angle():
    for change in [
        lambda f,t,s,r,b,p,q:setattr(f.Cutter,'AskTypeAndSubtype',lambda tag:(2,0)),
        lambda f,t,s,r,b,p,q:setattr(t.OwningPart.CAMSetup.CAMGroupCollection.CreateDrillCounterboreToolBuilder(t).TlPilotDiaBuilder,'Value',7.),
        lambda f,t,s,r,b,p,q:s['tools'][0]['catalog'].update(face_deg=125.),
        lambda f,t,s,r,b,p,q:s['tools'][0]['parameters'].update(TlPilotLengthBuilder=1.8),
        lambda f,t,s,r,b,p,q:r.update(point_angle=118.),
        lambda f,t,s,r,b,p,q:r.update(d=18.),
        lambda f,t,s,r,b,p,q:r.update(subtype='BORING_REAMING'),
        lambda f,t,s,r,b,p,q:p['motion_readback'].update(feedto=-23),
        lambda f,t,s,r,b,p,q:p['gouge'].update(gouges=1),
        lambda f,t,s,r,b,p,q:s['operations'].clear(),
        lambda f,t,s,r,b,p,q:s['rows'][0]['segments'][1].update(center=[11.,10.,18.]),
        lambda f,t,s,r,b,p,q:q.update(approach_mm=21.),
        lambda f,t,s,r,b,p,q:q.update(depth=8.2),
        lambda f,t,s,r,b,p,q:setattr(b.HoleDepth,'Value',7.)
    ]:
        args=shoulder_example()
        uf,tool,state,rec,b=args
        pilot,stage,_=state['rows'][0]['native']
        change(*args,pilot['attempts'][0],stage['targets'][0]['segment'])
        with pytest.raises(ValueError):process._counterbore_parameters(rec,process._counterbore_tool(*args[:4]),b)
        assert 'point_angle' in rec and 'uf_point_angle_deg' not in rec


@pytest.mark.parametrize('kind,section',[('preflight','items'),('process_audit','operations')])
def test_counterbore_fields_roundtrip(kind,section):
    import json,jsonschema
    def read(suffix):
        return json.loads((ROOT/'schemas'/('xc_'+kind+'.'+suffix+'.json')).read_bytes())
    validate=jsonschema.Draft202012Validator(read('schema')).validate
    example=read('counterbore.example')
    validate(example)
    for mutation in [dict(point_angle=118.),dict(uf_point_angle_deg=180.),dict(builder='Foo')]:
        data=deepcopy(example)
        data[section][0]['record'].update(mutation)
        with pytest.raises(jsonschema.ValidationError):validate(data)
    del example[section][0]['record']['pilot_projection_mm']
    with pytest.raises(jsonschema.ValidationError):validate(example)



def test_exported_shoulder_and_pilot_depth_are_independently_checked():
    import hashlib
    from unittest.mock import MagicMock
    import WorkbenchCatalogCutters as catalog
    import WorkbenchNativeDrill as native
    _,_,state,_,_=shoulder_example()
    _,rough,finish=state['rows'][0]['native']
    files={}
    folder=MagicMock()
    folder.__truediv__.side_effect=lambda name:NS(read_bytes=lambda:files[name])
    for stage in [rough,finish]:
        name=stage['name']
        target,=stage['targets']
        c=target['tool']
        seg=target['segment']
        body=('TOOL PATH/'+name+',TOOL,'+catalog.PREFIX+c['name']+'\n'
              'TLDATA/DRILL,MILL,%.4f,0.0000,134.6000,180.0000,134.6000\n'%c['dimensions_mm']['D']+
              'MSYS/12,10,25,1,0,0,0,1,0\nRAPID\nGOTO/0,0,10,0,0,1\n'
              'FEDRAT/MMPM,1\nGOTO/0,0,3\nGOTO/0,0,-8.6\nGOTO/0,0,3\nRAPID\nGOTO/0,0,10\n')
        raw=files[name+'_0.cls']=body.encode('ascii')
        ev=deepcopy(state['rows'][0]['native'][0]['attempts'][0])
        ev.update(name=name,segment=seg,tool=c['selected_id'],clsf_sha256=hashlib.sha256(raw).hexdigest(),
                  motion_readback=native.linear_check(body,seg))
        stage.update(attempts=[ev],status='CHECKED')
        state['operations'].append(name)
    regions.check_counterbore_paths(folder,state)
    for before,after in [(b'180.0000',b'118.0000'),(b'-8.6',b'-7.0'),(b'1800\n',b'1780\n')]:
        raw=files['C_0.cls'].replace(before,after)
        files['C_0.cls']=raw
        finish['attempts'][0]['clsf_sha256']=hashlib.sha256(raw).hexdigest()
        with pytest.raises(ValueError):regions.check_counterbore_paths(folder,state)
        files['C_0.cls']=body.encode('ascii')
