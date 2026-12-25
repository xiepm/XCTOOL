"""Synthetic face and edge records only. No customer models or NX tags required."""
import copy
import math

import pytest
import WorkbenchPlacement as placement
import WorkbenchFeatureMap as fmap
from xc_nx_regions import Body
from xc_nx_classification import _insert
import xc_multiview as mv

Z=[0,0,1]
DOWN=[0,0,-1]


def holes():
    fs=[];es=[]
    def new(k,**kw):
        f=dict(uf_type=k,tag=len(fs)+1,edge_tags=[],**kw)
        fs.append(f)
        return f
    def join(a,b,x,z,r):
        p=[x+r,0,z]
        arc=dict(center=[x,0,z],radius=r,axis=Z,sweep_radians=math.tau)
        e=dict(tag=len(es)+1,body_tag=10,face_tags=[a['tag'],b['tag']],vertices=[p,p],
               circular=True,linear=False,arc_geometry=arc)
        es.append(e)
        for f in [a,b]:f['edge_tags'].append(e['tag'])
    top=new(22,point=[0,0,5],normal=Z)
    back=new(22,point=[0,0,0],normal=DOWN)
    for x in (0,10):
        cylinder=new(16,point=[x,0,2],sense=-1,direction=Z,uv_bounds=[0,math.tau,0,1],radius=1)
        cone=new(17,point=[x,0,4.5],sense=-1,direction=Z,uv_bounds=[0,math.tau,0,1],radius=1.5,radius2=math.pi/4)
        join(back,cylinder,x,0,1)
        join(cylinder,cone,x,4,1)
        join(top,cone,x,5,2)
    return dict(units='mm',bounds=[-5,-5,0,15,5,5],body_tag=10,faces=fs,edges=es)


def report():
    v=dict(X_POSITION=0,Y_POSITION=0,Z_POSITION=5,X_ORIENTATION_D=0,Y_ORIENTATION_D=0,
           Z_ORIENTATION_D=-1,DEPTH=5,DIAMETER_1=2)
    g=dict(axis='+Z',face_tags=[3,4],types=['STEP1HOLE','COUNTER_SUNK_HOLE'],
           native_values=v,link='conflict',feature_ids=[])
    return dict(status='ok',restored=True,direction=Z,regions=[g,dict(g,axis='-Z',link='other_setup')],
                other_directions={'-Z':dict(status='ok',restored=True,direction=DOWN)},
                face_inventory=dict(supplement_ids=[],instance_faces=[],unexplained=[3,4,5,6]))


def test_countersink_has_one_entry_despite_two_searches():
    a=holes();r=report();b=Body(a)
    assert placement.hint(a)[0]==tuple(Z)
    assert len(list(mv.sink_groups(b)))==2
    items=[]
    for _ in (1,2):mv.supplement(b,r,items,dict(hole={}),_insert)
    it,=items
    assert it['kind']=='mv_sink_through' and not it['execution_ready'] and not it['rows']
    assert r['face_inventory']['unexplained']==[5,6]
    assert r['regions'][1]['link']=='other_setup'
    assert r['regions'][0]['feature_ids']==r['regions'][1]['feature_ids']
    assert fmap.detail(it,b.faces)[:2]==('+Z','入口 Ø4 × 90° · 锥深 1 · 直孔 Ø2 × 4 · 总深 5 · 入口 (0, 0, 5)')


@pytest.mark.parametrize('change',[
    lambda a,r:r.update(restored=False),
    lambda a,r:r['regions'][0]['native_values'].update(DEPTH=4),
    lambda a,r:r['regions'][0]['native_values'].update(X_POSITION=10),
    lambda a,r:a['edges'][0].update(body_tag=11),
    lambda a,r:a['edges'][0]['arc_geometry'].update(sweep_radians=math.pi),
    lambda a,r:a['faces'][3].update(sense=1),
    lambda a,r:a['faces'][2].update(point=[1,0,2]),
    lambda a,r:a['faces'][1].update(normal=Z),
    lambda a,r:a['faces'][3].update(radius2=.3),
    lambda a,r:a.update(units='inch')])
def test_uncertain_axis_trim_or_wrong_solid_cannot_resolve_a_feature(change):
    a=holes();r=report();change(a,r)
    items=[]
    mv.supplement(Body(a),r,items,dict(hole={}),_insert)
    assert not items and not r['face_inventory']['instance_faces']


def test_previously_bound_or_threaded_operation_is_preserved():
    for kw in (dict(rows=[dict(line=10)]),dict(threads=[dict(face_tag=3)]),dict(execution_ready=True)):
        old=dict(kind='unknown_bore',feature_id='H',role='hole',face_tags=[3],status='unsupported',**kw)
        items=[copy.deepcopy(old)]
        mv.supplement(Body(holes()),report(),items,dict(hole={}),_insert)
        assert items==[old]


def test_opposed_notches_fold_only_after_depth_and_normal_checks():
    def region(side):
        d=-1 if side=='+Z' else 1
        values=dict(DEPTH=4,LENGTH=7,WIDTH=9,X_POSITION=0,Y_POSITION=0,Z_POSITION=4 if d<0 else 0,
                    X_ORIENTATION_D=0,Y_ORIENTATION_D=0,Z_ORIENTATION_D=d)
        return dict(axis=side,types=['SIDE_NOTCH_RECTANGULAR'],face_tags=[1,2,3],native_values=values)
    fs=[dict(tag=i+1,uf_type=22,edge_tags=[i+1,(i+1)%3+1],normal=n)
        for i,n in enumerate(([1,0,0],[0,1,0],[-1,0,0]))]
    es=[dict(tag=i+1,body_tag=1,face_tags=[i+1,(i-1)%3+1],vertices=[[i,0,0],[i,0,4]]) for i in range(3)]
    b=Body(dict(faces=fs,edges=es,body_tag=1))
    r=report();r['regions']=[region(k) for k in ('+Z','-Z')]
    item,=list(mv.observations(b,r))
    assert item[0]=='mv_notch' and item[2]['observed_axes']==[Z,DOWN]
    r['other_directions']['-Z']['restored']=False
    item,=list(mv.observations(b,r))
    assert 'observed_axes' not in item[2]
    r['regions'][0]['native_values']['DEPTH']=5
    assert not list(mv.observations(b,r))


def test_profile_requires_one_closed_cycle_without_branches():
    def triangle(x):
        a,b,c=[x,0,0],[x,1,0],[x+1,0,0]
        return [dict(linear=True,vertices=v)for v in ((a,b),(c,b),(a,c))]
    tri=triangle(0)
    assert mv._cycle(tri)
    assert not mv._cycle(tri[:2])
    assert not mv._cycle(tri+triangle(5))
    assert not mv._cycle(tri+tri[:1])
    assert not mv._cycle(tri+[dict(linear=True,vertices=[[0,0,0],[0,0,0]])])


def test_shared_faces_do_not_report_zero_missing_as_a_geometry_error():
    m=dict(records=[],feature_faces=4,references=[],unassigned=[],suggested_faces=2,
           total_faces=4,recovered_seeds=[],shared=[2],questions=[],native_review=True,patterns=[])
    labels=dict(fmap.summary(m))
    assert '共享边界' in labels and 'NX 建议待核' in labels and '几何待核' not in labels


def test_only_verified_upright_sinks_use_feature_drill():
    import WorkbenchOriginal as src
    _,tags,d=mv.sink(Body(holes()),3)
    row=dict(kind='countersunk_through_bore',face_tags=sorted(tags),
             stages=[dict(subtype=t) for t in ('DRILLING','COUNTERSINKING')])
    seg=dict(axis=Z,depth=5.,diameter=2.,center=[0.,0.,5.],face_tag=3)
    proof={frozenset(tags):d}
    assert src.verified_sink(row,[seg],proof)==d
    for field,val in [('depth',4.),('diameter',4.),('center',[10.,0.,5.]),('face_tag',4),('axis',DOWN)]:
        assert not src.verified_sink(row,[dict(seg,**{field:val})],proof)
    assert not src.verified_sink(dict(row,thread=[1]),[seg],proof)
    assert not src.verified_sink(row,[seg],{frozenset(tags):dict(d,point_angle_deg=100.)})


def test_visual_parent_does_not_mask_independent_radius_pass(monkeypatch):
    import WorkbenchP4 as p4
    tool=dict(sourcekind='ball',dimensions_mm=dict(D=2.,FL=8.))
    monkeypatch.setattr(p4,'mills',lambda _: [tool])
    parent=dict(kind='mv_profile',level='P5',feature_id='X',face_tags=[1],
                dimensions=dict(native_basis=mv.BASIS),stages=[],execution_ready=False)
    edge=dict(parent_ids=['X'],level='P4',face_tag=1,rule='XC-convex_round',size_mm=1.,trimmed=False)
    plan=dict(analysis=dict(faces=[dict(tag=1,bounds=[0,0,0,10,2,2])]),
              process_lookup=dict(tool_library={},items=[parent],transitions=[edge]))
    assert len(p4.extra_regions(plan))==1
    edge['parent_ids'].append('competing')
    assert not p4.extra_regions(plan)
    edge.update(parent_ids=['X'],trimmed=True)
    assert not p4.extra_regions(plan)
    edge['trimmed']=False
    parent.update(stages=[dict(subtype='MILL')])
    assert not p4.extra_regions(plan)
