"""Synthetic UF topology and real bundled cutter records. No customer files."""
import json
import math
from pathlib import Path
from types import SimpleNamespace as Obj

import pytest

import xc_nx_bore_groups as bores
import xc_nx_classification as classification
from xc_nx_regions import Body
import WorkbenchXctool as xc
import WorkbenchCatalogCutters as cutters
import xc_part_process_config as cfg
import xc_hole_tools as holes


def fixture(kind):
    faces={}
    edges=[]
    def add(t,uf,**kw):
        f=dict(tag=t,uf_type=uf,edge_tags=[],direction=[1,0,0],point=[0,0,0],
               sense=-1,uv_bounds=[0,math.tau,0,1],attributes_complete=True,attributes=[])
        f.update(kw)
        faces[t]=f
    def edge(x,y,z=None,r=2):
        key=len(edges)+1
        for t in x,y:faces[t]['edge_tags'].append(key)
        e=dict(tag=key,body_tag=99,face_tags=[x,y],linear=False,circular=z is not None)
        if z is not None:
            e.update(vertices=[[-z,r,0],[-z,r,0]],arc_geometry=dict(axis=[1,0,0],
                     center=[-z,0,0],radius=r,sweep_radians=math.tau))
        edges.append(e)
    add(1,16,radius=2)
    add(2,22,normal=[1,0,0])
    edge(1,2,0)
    add(10,22)
    edge(2,10)
    val=dict(X_POSITION=0,Y_POSITION=0,Z_POSITION=0,X_ORIENTATION_D=-1,Y_ORIENTATION_D=0,
             Z_ORIENTATION_D=0,DIAMETER_1=4.,DEPTH=10.)
    tags=[1]
    if kind=='STEP1HOLE':
        add(3,22,normal=[-1,0,0],point=[-10,0,0])
        edge(1,3,10)
        edge(3,10)
        add(4,16,direction=[0,0,1],point=[-5,0,0],radius=1)
        edge(1,4)
    else:
        tags.append(3)
        add(3,17,radius=2,radius2=math.pi/4,point=[-4,0,0])
        val.update(DEPTH_1=4.)
        edge(1,3,4)
        if kind=='STEP1POCKET':
            val.update(DEPTH=6.)
        else:
            val.update(DEPTH_2=10.,DIAMETER_2=2.)
            tags.extend([4,5])
            add(4,16,radius=1)
            add(5,22,normal=[1,0,0],point=[-10,0,0])
            edge(3,4,5,1)
            edge(4,5,10,1)

    def scan(v,sign):
        o=dict(mode='Parametric',type=kind,parameters=dict(errors=[],values=v))
        return dict(status='ok',restored=True,direction=[sign,0,0],
                    features=[dict(face_tags=tags,observations=[o])])
    report=scan(val,1)
    report.update(face_inventory=dict(unexplained=[],supplement_ids=[]),other_directions={})
    if kind=='STEP1HOLE':
        report['other_directions']['-X']=scan(dict(val,X_ORIENTATION_D=1,X_POSITION=-10),-1)
    return Body(dict(faces=list(faces.values()),edges=edges,body_tag=99,units='mm')),report


def test_two_views_one_physical_hole():
    b,r=fixture('STEP1HOLE')
    (tags,k,d),=bores.recognize(b,r)
    assert tags=={1} and k=='interrupted_through_bore'
    root=Path(__file__).resolve().parents[1]
    assert d==json.loads((root/'examples/xc_directional_bore.json').read_bytes())
    items=[]
    for _ in range(2):bores.supplement(b,r,items,{'hole':{}},classification._insert)
    assert len(items)==1 and not items[0]['execution_ready']
    report=dict(items=[dict(level='P5',kind=k,label=bores.title(k,d),dimensions=d,face_tags=[1])])
    assert '+X/-X' in bores.html(report) and len(bores.pending(report))==1
    r['other_directions']['-X']['restored']=False
    assert not list(bores.recognize(b,r))


def test_step_and_floor_require_geometry():
    b,r=fixture('STEP2POCKET')
    (tags,k,d),=bores.recognize(b,r)
    assert tags=={1,3,4,5} and k=='indexed_stepped_bore'
    assert d['second_diameter_mm']==2 and d['second_start_mm']==pytest.approx(5)
    b.faces[5]['normal']=[-1,0,0]
    assert not list(bores.recognize(b,r))


def test_refine_only_unknown_owned_hole():
    b,r=fixture('STEP1POCKET')
    it=dict(kind='unknown_bore',role='hole',feature_id='H_3',face_tags=[1],rows=[])
    items=[it]
    bores.supplement(b,r,items,{},classification._insert)
    assert len(items)==1 and it['kind']=='indexed_cone_bore' and it['feature_id']=='H_3'
    assert it['face_tags']==[1,3] and not it['execution_ready']
    it['kind']='known';it['face_tags']=[1]
    bores.supplement(b,r,items,{},classification._insert)
    assert it['kind']=='known' and len(items)==1
    b.faces[3]['radius2']+=.01
    assert not list(bores.recognize(b,r))


@pytest.mark.parametrize('fault',['partial','radius','tip','thread','incident','axis','imperial','invalid'])
def test_reject_conflicting_evidence(fault):
    b,r=fixture('STEP1POCKET')
    if fault=='partial':b.faces[1]['uv_bounds'][1]=math.pi
    if fault=='radius':b.edges[1]['arc_geometry']['radius']=1.9
    if fault=='tip':b.faces[3]['point'][0]=0.
    if fault=='thread':b.faces[1]['attributes']=['THREAD']
    if fault=='incident':b.edges[1]['vertices'][1][0]=.05
    if fault=='axis':r['direction']=[0,0,1]
    if fault=='imperial':b.a['units']='in'
    if fault=='invalid':b.invalid.add(3)
    assert not list(bores.recognize(b,r))


def test_secondary_library_and_reopen(monkeypatch):
    ref=xc.item(cfg,'tool_library','installed::XCWB_V9_Complex')
    catalog=holes.catalog(ref['path'])
    row=dict(kind='cone_bottom_bore',stages=[dict(subtype=t)for t in ('SPOT_DRILLING','DRILLING')],
             dimensions=dict(cone_face_tags=[2]))
    seg=dict(face_tag=1,axis=[0,0,1],diameter=3.3,depth=7.,center=[0.,0.,7.])
    f=dict(uv_bounds=[0,math.tau,0,1],direction=[0,0,1],attributes_complete=True,attributes=[],
           point=[0,0,0],radius=1.65,sense=-1)
    fs={1:dict(f,uf_type=16,edge_tags=[1,2]),2:dict(f,uf_type=17,edge_tags=[2],radius2=math.radians(59))}
    def pair():return cutters.cone_pair(ref,row,[seg],catalog,fs)
    t=pair()['DRILLING'][0]
    assert t['name']=='DR3.3' and t['sha256']==cutters.SUPPLEMENT_DRILLS
    row['thread']=True
    assert pair() is None
    row['thread']=False
    fs[1]['attributes_complete']=False
    assert pair() is None
    fs[1]['attributes_complete']=True
    seg.update(depth=30.,center=[0.,0.,30.])
    assert pair() is None
    seg.update(depth=7.,center=[0.,0.,7.])
    source=cutters.supplement_drills()
    source['tools'].append(dict(t,selected_id='duplicate'))
    monkeypatch.setattr(cutters,'supplement_drills',lambda:source)
    assert pair() is None
    source['tools'].pop()
    b=Obj(Destroy=lambda:None,TlDiameterBuilder=Obj(Value=3.3),TlHeightBuilder=Obj(Value=50),
          TlFluteLnBuilder=Obj(Value=20),TlShankDiaBuilder=Obj(Value=3.3),TlNumFlutesBuilder=Obj(Value=2),
          TlPointAngBuilder=Obj(Value=118))
    tool=Obj(Name='P4_DR3.3',Tag=3,GetStringUserAttribute=lambda key,index:t['selected_id'],
             OwningPart=Obj(CAMSetup=Obj(CAMGroupCollection=Obj(CreateDrillStdToolBuilder=lambda t:b))))
    index=xc.ToolIndex(library_path=ref['path'])
    assert len(index.resolve_native_tool(tool,3.3,None))==1
    assert index.native_matches[3]['physical_tool_verified'] is False
    b.TlPointAngBuilder.Value=120
    assert not index.resolve_native_tool(tool,3.3,None) and 3 not in index.native_matches


def test_interrupted_cone_has_own_class_and_stays_out_of_whole_path():
    import WorkbenchWhole
    b,r=fixture('STEP1POCKET')
    b.faces[8]=dict(uf_type=16,sense=-1,direction=[0,0,1],edge_tags=[77])
    b.edges[77]=dict(linear=False,circular=False,face_tags=[3,8])
    b.adj[3][77]=8
    b.adj[8][77]=3
    b.faces[3]['edge_tags'].append(77)
    (_,k,d),=bores.recognize(b,r)
    assert k=='intersecting_cone_bore' and d['crossing_face_tags']==[8]
    assert '理论' in bores.guidance(k,d)
    plan=dict(process_lookup=dict(items=[dict(level='P5',kind=k,dimensions=d)]))
    assert not WorkbenchWhole.eligible(plan)


def test_outside_slope_must_meet_exterior_planes():
    z=2**(-.5)
    support=[[1,0,0],[0,0,1],[0,1,0],[0,-1,0]]
    verts=[[10,0,9],[10,4,9],[9,4,10],[9,0,10]]
    b=Obj(a=dict(bounds=[0,0,0,10,4,10]),invalid=set(),adj={0:{}},edges={},
          faces={0:dict(normal=[z,0,z],uf_type=22)})
    for i,n in enumerate(support,1):
        p,q=[v for v in verts if sum(x*y for x,y in zip(v,n))==[10,10,4,0][i-1]]
        b.faces[i]=dict(normal=n,uf_type=22,point=p[:])
        b.edges[i]=dict(linear=True,vertices=[p,q])
        b.adj[0][i]=i
    assert bores.incline(b,0)['slope_deg']==pytest.approx(45)
    b.faces[4]['point'][1]=1
    assert bores.incline(b,0) is None
