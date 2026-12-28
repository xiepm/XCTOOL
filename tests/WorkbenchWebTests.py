"""Web planning does not depend on part IDs, model translation or NX tags."""
from copy import deepcopy
from types import SimpleNamespace
import math
import pytest

import WorkbenchIndexed as ix
import WorkbenchWeb as web
import WorkbenchLabels as labels
import WorkbenchP4 as p4


def fixture(rotate=False,x_scale=1):
    def pt(x,y,z):
        x*=x_scale
        return [y+41.,x-7.,z+90.] if rotate else [x+41.,y-7.,z+90.]
    def direction(x,y,z):
        return [y,x,z] if rotate else [x,y,z]
    def plane(k,n,b):
        box=pt(*b[:3])+pt(*b[3:])
        return dict(tag=k,uf_type=22,bounds=box,point=box[:3],normal=direction(*n))
    faces=[plane(6,(0,0,-1),(-27,1,55,26,16,55)),
           plane(5,(0,0,1),(-27,1,62,26,16,62)),
           plane(4,(0,-1,0),(-27,1,8,26,1,62))]
    edges=[]
    for i,x,sign in [(7,-14,-1),(8,12,1)]:
        faces.append(plane(i,(sign,0,0),(x,1,8,x,9,55)))
        edges.append(dict(linear=True,vertices=[pt(x,1,55),pt(x,9,55)],face_tags=[6,i],tag=i+20))
    a=dict(faces=faces,edges=edges,bounds=pt(-27,1,8)+pt(26,16,62))
    block=dict(bounds=pt(-28,0,8)+pt(27,17,63))
    profile=dict(analysis=a,config=dict(setup_binding=dict(blank=block),finish_allowance=.2))
    job=dict(strategy='prismatic',large=[{}],shell=[6,7,8],shell_groups={},floors=[])
    return profile,job,{tuple(direction(0,1,0))}


@pytest.mark.parametrize('rotate',[True,False])
def test_wide_web_requires_known_aperture_preserves_finish_and_legacy(rotate):
    r,j,side=fixture(rotate,2)
    n=next(iter(side))
    bore=dict(kind='radial_through_bore',face_tags=[81],dimensions=dict(
        native_basis='nx_axis_and_end_planes',access_axis=list(n),diameter_mm=39.,
        depth_mm=8.,nx_envelope_mm=8.))
    j['large']=[bore]
    r['process_lookup']=dict(items=[bore],tool_library=dict(sha256=web.catalog.V9))
    r['config'].update(depth_per_cut=1.,stepover=4.)
    hole=dict(tag=81,uf_type=16,sense=-1,radius=19.5,uv_bounds=[0.,math.tau,0.,.008],
              direction=[-x for x in n])
    r['analysis']['faces'].append(hole)
    chosen=web.plan(r,j,side)
    assert chosen['rough_tool']=='D12-粗'
    assert [t for k,t,f in web.passes(chosen,n)]==['D12-粗','D6-精']
    legacy={k:v for k,v in chosen.items() if k!='rough_tool'}
    assert web.matches(chosen,legacy)
    assert not web.matches(chosen,dict(legacy,allowance=.3))
    assert not web.matches(chosen,dict(legacy,rough_tool='D6-粗'))
    assert [t for k,t,f in web.passes(legacy,n)]==['D6-粗','D6-精']
    mills=[dict(name='D%d-'%d+label,sourcekind='flat',sha256=web.catalog.V9,
           selected_id=web.catalog.V9+':'+str(d),dimensions_mm=dict(D=d,R=0.,L=75.,FL=50.))
           for d,label in ((6,'精'),(12,'粗'),(6,'粗'))]
    assert web.tools(chosen,mills)==mills[:2]
    for fault in (dict(D=10.),dict(FL=12.),dict(R=.1)):
        bad=deepcopy(mills)
        bad[1]['dimensions_mm'].update(fault)
        with pytest.raises(ValueError):web.tools(chosen,bad)
    for obj,key,val in [(hole,'radius',19.),(hole,'sense',1),(hole,'uv_bounds',[0.,math.pi,0.,.008]),
                        (bore['dimensions'],'depth_mm',12.),(bore,'thread_data',['thread']),
                        (r['config'],'rough_tool','D6-粗'),(r['config'],'depth_per_cut',1.01),
                        (r['config'],'stepover',2.4),(r['process_lookup'],'items',[])]:
        saved=obj.copy()
        obj[key]=val
        assert web.plan(r,j,side)['rough_tool']=='D6-粗'
        obj.clear();obj.update(saved)


@pytest.mark.parametrize('rotate',[False, True])
def test_two_roots_have_their_own_access_and_stock_checkpoint(rotate):
    r,j,side=fixture(rotate)
    layout=web.plan(r,j,side)
    assert layout['travel_mm']==[8.,17.,14.,15.]
    j.update(web=layout)
    assert len(set(web.axes(layout)))==5
    executed=[]
    def emit(name,tool,tags):
        executed.append((name,tool,tags))
    for a in web.axes(layout):
        ix.regions(j,a,emit,lambda:{6,7,8})
    assert [x[0] for x in executed[:4]]==['SRC_TOP','WEB_BACK','ROUGH_SIDE','FINISH_SIDE']
    roots=['ROOT_YMIN','ROOT_YMAX'] if rotate else ['SRC_REST_LEFT','SRC_REST_RIGHT']
    assert [x[0] for x in executed[4:]]==roots
    assert [x[2] for x in executed[4:]]==[[7],[8]]
    assert [x[1] for x in executed[2:4]]==['D6-粗','D6-精']
    names=[labels.operation(k,{},None) for k,_,_ in executed]
    assert all('（' in k and k.endswith('）') for k in names) and len(set(names))==6
    with pytest.raises(ValueError,match='余量'):
        ix.regions(j,tuple(layout['side_axis']),emit,lambda:{8})


def test_stock_witness_rejects_non_members_and_one_sided_material():
    r,j,side=fixture()
    roots=web.plan(r,j,side)['roots']
    points=list(web.probes(roots))
    assert len(points)==12 and set(t for t,_ in points)=={6,7,8}
    data={str(i):[] for i,_ in points}
    for v in (1,2,3):
        uf=SimpleNamespace(Modeling=SimpleNamespace(AskPointContainment=lambda *args:v))
        with pytest.raises(ValueError,match='肩根测点'):
            web.sample(roots,data,uf,100,(.18,.06))
    assert not any(data.values())


def test_no_inference_from_convex_or_unshared_corner():
    r,j,side=fixture()
    for field,value in [('face_tags',[5,7]),('linear',False),('vertices',[[0,1,2],[1,2,3]])]:
        model=deepcopy(r)
        model['analysis']['edges'][0][field]=value
        assert web.plan(model,j,side) is None
    assert web.plan(r,dict(j,floors=[5]),side) is None
    r['analysis']['faces'][0]['bounds'][0]=27.
    assert web.plan(r,j,side) is None


@pytest.mark.parametrize('machine,count',[('3',5),('4A',3),('4C',5),('5',1)])
def test_recut_frames_by_machine(machine,count):
    roots=web.plan(*fixture())
    frames=ix.placements(dict(machine=machine,allow_flip=True),web.axes(roots))
    assert len(frames)==5 and frames[-1]['station']==count
    if machine!='5':
        assert ix.placements(dict(machine=machine,allow_flip=False),web.axes(roots)) is None


def test_changed_clearance_or_disabled_collision_check_stops_transfer():
    obj=SimpleNamespace
    n=obj(TransferWithinLevelsSafeDistanceBuilder=obj(Value=3.),CollisionCheck=True,
          TransferBetweenRegionsBuilder=obj(SafeDistanceBuilder=obj(Value=3.)),InitialType=0,FinalType=0)
    b=obj(NonCuttingBuilder=n,CutParameters=obj())
    cam=obj(NcmPlanarBuilder=obj(InitialTypes=obj(Clearance=0),FinalTypes=obj(Clearance=0),
          TransferWithinLevelsTypes=obj(LowestSafeZ=0,Clearance=3)),NcmTransfer=obj(TransferTypes=obj(LowestSafeZ=3,Clearance=0)),
          CutParametersCutOrderTypes=obj(DepthFirst=1))
    limits=p4._indexed_links(b,cam,True)
    assert limits==(3.,3.) and b.CutParameters.CutOrder==1
    p4._indexed_links(b,cam,True,limits)
    assert n.TransferWithinLevelsType==3
    n.TransferWithinLevelsType=8
    with pytest.raises(ValueError):p4._indexed_links(b,cam,True,limits)
    n.TransferWithinLevelsType=3
    for x in (0.,1.,math.nan):
        n.TransferBetweenRegionsBuilder.SafeDistanceBuilder.Value=x
        with pytest.raises(ValueError):
            p4._indexed_links(b,cam,True,limits)
    n.TransferBetweenRegionsBuilder.SafeDistanceBuilder.Value=3.
    n.CollisionCheck=False
    with pytest.raises(ValueError):p4._indexed_links(b,cam,True,limits)


def test_web_wire_format_and_rejection_of_incomplete_evidence():
    import json
    from pathlib import Path
    from jsonschema import Draft202012Validator
    schema_dir=Path(__file__).resolve().parents[1]/'schemas'
    schema=json.loads((schema_dir/'xc_web.schema.json').read_bytes())
    Draft202012Validator.check_schema(schema)
    validator=Draft202012Validator(schema)
    example=json.loads((schema_dir/'xc_web.example.json').read_bytes())
    assert example==web.plan(*fixture())
    for value in (example,web.plan(*fixture(True))):
        validator.validate(value)
    for change in (dict(allowance=0.),dict(roots=example['roots'][:1]),
                   dict(side_axis=[1,1,0]),dict(travel_mm=[1.,2.,3.,-4.])):
        assert not validator.is_valid(dict(example,**change))


@pytest.mark.parametrize('rotated',[False, True])
def test_root_and_datum_cross_checks_do_not_add_faces(rotated):
    import WorkbenchCoverage as cv
    plan,job,side=fixture(rotated)
    layout=job['web']=web.plan(plan,job,side)
    job['items']=[dict(kind='radial_through_bore',dimensions=dict(access_axis=list(next(iter(side)))))]
    axes=web.axes(layout)
    job['fixtures']=[dict(axis=list(v),guard_tag=100+i) for i,v in enumerate(axes)]
    job['cuts']={k:dict(name=k,sourcekind='flat',sha256=web.catalog.V9,
                        selected_id=web.catalog.V9+':'+str(i),dimensions_mm=dict(D=6.,FL=40.,L=65.,R=0.))
                 for i,k in enumerate(('D6-粗','D6-精'))}
    aux=[dict(axis=axis,name=name,tool=job['cuts'][tool]['selected_id'],guard_tag=100+i,
              face_tags=tags,retained=True,rough_allowance_mm=.2 if name=='ROUGH_SIDE' else 0.)
         for i,axis in enumerate(axes) for name,tool,tags in web.passes(layout,axis)]
    order=[e['name'] for e in aux]
    state=dict(multiside=job,auxiliary=aux,operations=order,original_operations=order[:3])
    scans=[dict(faces={str(t):dict(count=3,stock=[],missing=[]) for t in (4,5,6,7,8)}) for _ in range(2)]
    job.update(links={},confirmed={})
    web.evidence(job,scans,job['links'],job['confirmed'])
    groups={'SHELL_外轮廓侧壁':('shell',{7,8}),'SHELL_台肩底面':('shell',{6})}
    checks=cv._web_checks(plan,state,groups,{4,5},scans)
    assert len(set(r['key'] for r in checks))==4 and len(groups)==2
    assert all(r['confirmed'] and '（' in r['label'] for r in checks)
    for field,val in [('links',['WEB_BACK']),('confirmed',False)]:
        other=deepcopy(state)
        other['multiside'][field]['WEB_TOP']=val
        with pytest.raises(ValueError):cv._web_checks(plan,other,groups,{4,5},scans)
    scans[1]['faces']['6']['stock']=[1]
    with pytest.raises(ValueError):cv._web_checks(plan,state,groups,{4,5},scans)


def test_offsets_trace_against_same_region_and_same_order():
    import json
    from pathlib import Path
    from jsonschema import Draft202012Validator
    folder=Path(__file__).resolve().parents[1]/'schemas'
    example=json.loads((folder/'xc_coverage_web.example.json').read_bytes())
    validator=Draft202012Validator(json.loads((folder/'xc_coverage.schema.json').read_bytes()))
    validator.validate(example)
    assert len(example['cross_checks'])==4
    assert example['counts']['linked_regions']==len(example['regions'])
    for row in example['regions']:
        for observed in row.get('cut_samples',[]):
            assert observed['operation'] in row['operations'] and observed['tag'] in row['face_tags']
    side=next(r for r in example['regions'] if r['feature_id']=='SHELL_外轮廓侧壁')
    assert 'ROUGH_SIDE' in side['operations']
    assert all(v['operation']!='ROUGH_SIDE' for v in side['cut_samples'])
    del side['cut_samples'][0]['tag']
    assert not validator.is_valid(example)
