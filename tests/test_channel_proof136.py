"""Independent invariants for side roughing, its real input IPW and end drilling."""
import pytest
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/p) for p in ('src','runtime/xc','runtime/p08','tests')]
import WorkbenchCatalogCutters as catalog
import WorkbenchChannelProof as proof


def sample():
    rough,finish=proof.ROUGH,proof.FINISH
    axis=[0,1,0]
    frames=[dict(axis=a,support=a,station=i,guard_tag=10*i)
            for i,a in enumerate(([0,-1,0],axis,[1,0,0]),2)]
    pair=dict(allowance=.2,travel_mm=22.,min_radius_mm=5.)
    job=dict(strategy='channel',side=axis,rear=frames[0]['axis'],fixtures=frames,channel_pair=pair,cuts={},
             floors=[101],items=[dict(kind=kind,dimensions=dict(seed_face_tags=[n])) for kind,n in
                         [('filleted_slot',101),('exterior_inclined_plane',102)]],
             holes=[dict(kind='indexed_stepped_bore',dimensions=dict(access_axis=[-1,0,0])),
                    dict(kind='indexed_cone_bore',feature_id='e',dimensions=dict(access_axis=[1,0,0],
                         crossing_face_tags=[],entry_face_tag=12))])
    scan=dict(mesh_sha256='abc',missing=0,boundary_or_nonmanifold_edges=0)
    probes=[dict(scan,offset_mm=dist,faces={str(t):dict(count=2,stock=[0,1],missing=[])
                                         for t in (101,102)}) for dist in (.18,.06)]
    order=['SRC_FRONT','SRC_BACK',rough,finish,'spot','drill']
    attempts=[dict(retained=True,name=key,axis=[1,0,0],guard_tag=40) for key in order[-2:]]
    state=dict(operations=order,original_operations=order[:1],channel_rough_operations=order[:3],
               multiside=job,auxiliary=[],rows=[dict(feature_id='e',native=[dict(attempts=attempts)])],
               channel_rough=dict(status='MESH_GENERATED',motion=dict(unresolved=[]),mesh=dict(file_sha256='abc')))
    plan=dict(config=dict(depth_per_cut=1.,stepover=4.,finish_allowance=.2,spindle_rpm=3000.,
                          cut_feed=600.,approach_feed=150.,retract_feed=600.),
              analysis=dict(bounds=[-65.,0.,0.,65.,20.,10.],faces=[dict(tag=12,normal=[1,0,0],uf_type=22,
                            bounds=[65.,0.,0.,65.,20.,10.])]))
    audit=dict(operations=[])
    for mode,(key,name,d,tool,target) in enumerate([('rough',rough,8.,'D8-粗',.2),('finish',finish,6.,'D6-精',0.)]):
        uid=catalog.V9+':'+key
        pair[key],pair[key+'_id']=tool,uid
        job['cuts'][tool]=dict(sourcekind='flat',sha256=catalog.V9,selected_id=uid,name=tool,
                              dimensions_mm=dict(FL=50.,L=75.,D=d,R=0.))
        state['auxiliary'].append(dict(name=name,tool=uid,face_tags=[],axis=axis,guard_tag=30,retained=True,
                                       rough_allowance_mm=target))
        rec=dict(tool_id=uid,kind='flat',builder='CavityMillingBuilder',ipw_check=True,collision_check=True,
                 d=d,stepover=.4*d,stepdown=1.,depth=22.,allowance=target,wall_stock=target,floor_stock=target,
                 rpm=3000.,feed=600.,approach_feed=150.,engage_feed=150.,retract_feed=600.)
        audit['operations'].append(dict(record=rec,id=name,native=[dict(id=351,value=mode)]))
    return state,plan,audit,probes


def test_positive():
    s,r,v,scans=sample()
    proof.stock(s,scans)
    proof.check_chain(s,v)
    proof.check_request(s,r,v)


@pytest.mark.parametrize('fault',['mesh','order','partial','different','missing','edge','tag','duplicate',
                                   'empty','rescanned','unresolved'])
def test_rough_stock(fault):
    s,_,_,scans=sample()
    face=scans[1]['faces']['101']
    if fault=='mesh':scans[0]['mesh_sha256']='other'
    if fault=='order':scans.reverse()
    if fault=='partial':face['stock']=[1]
    if fault=='different':scans[0]['offset_mm']=.16
    if fault=='missing':face['missing']=[0]
    if fault=='edge':scans[1]['boundary_or_nonmanifold_edges']=3
    if fault=='tag':s['multiside']['floors']=[]
    if fault=='duplicate':face['stock']=[0,0]
    if fault=='empty':face['stock']=[]
    if fault=='rescanned':face['stock']=[0,2]
    if fault=='unresolved':s['channel_rough']['motion']['unresolved'].append(1)
    with pytest.raises(ValueError):proof.stock(s,scans)


@pytest.mark.parametrize('fault',['prefix','fl','mode','guard','after','d','duplicate','ipw','wall','order'])
def test_rough_chain(fault):
    s,_,audit,_=sample()
    step=audit['operations'][1]
    if fault=='prefix':s['channel_rough_operations'].pop()
    if fault=='fl':s['multiside']['cuts']['D8-粗']['dimensions_mm']['FL']=21.
    if fault=='mode':step['native'][0]['value']=0
    if fault=='guard':s['auxiliary'][1]['guard_tag']=20
    if fault=='after':s['operations'].reverse()
    if fault=='d':step['record']['d']=8.
    if fault=='duplicate':s['operations'].append('spot')
    if fault=='ipw':step['record']['ipw_check']=False
    if fault=='wall':step['record']['wall_stock']=.2
    if fault=='order':s['multiside']['fixtures'][0]['station']=3
    with pytest.raises(ValueError):proof.check_chain(s,audit)


@pytest.mark.parametrize('fault',['depth','stepdown','stepover','feed','engage_feed','approach_feed','rpm',
                                   'retract_feed','tool_order','early','station','wrong_end','guard','empty'])
def test_request_against_native(fault):
    s,r,v,_=sample()
    row=s['rows'][0]['native'][0]['attempts'][0]
    if fault=='tool_order':v['operations'].reverse()
    elif fault=='early':s['operations'].insert(1,s['operations'].pop())
    elif fault=='station':s['multiside']['fixtures'][2]['station']=2
    elif fault=='wrong_end':row['axis']=[-1,0,0]
    elif fault=='guard':row['guard_tag']=30
    elif fault=='empty':s['rows']=[]
    else:v['operations'][0]['record'][fault]*=2.
    with pytest.raises(ValueError):proof.check_request(s,r,v)
