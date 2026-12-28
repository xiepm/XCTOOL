"""Reachability, cutter identity, feed conversion and avoidance of empty cleanup."""
import copy
import math

from pathlib import Path
import sys
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','runtime/xc','runtime/p08')]
import WorkbenchLabels as labels
import WorkbenchSlotCorner as corner


def tool(d):
    return dict(name='D%g-精'%d, selected_id=corner.catalog.V9+':test:'+str(d),
                sha256=corner.catalog.V9,sourcekind='flat',dimensions_mm=dict(D=d,R=0.,FL=6.,L=40.))


def slot(monkeypatch, radius=1., width=4.):
    library = [tool(d) for d in (3.,1.5,2.)]
    monkeypatch.setattr(corner.p4,'mills',lambda ref:library)
    floor = dict(tag=1,uf_type=22,normal=[0,0,1],bounds=[0,0,5,30,width,5],edge_tags=[1,2,3,4,5,6])
    sides = [dict(tag=i,uf_type=22) for i in range(4,8)]
    for n,y in ((2,radius),(3,width-radius)):
        sides.append(dict(tag=n,uf_type=16,direction=[0,0,-1],sense=-1,edge_tags=[n],radius=radius,
                          point=[radius,y,6],bounds=[0,0,5,30,width,8],uv_bounds=[0,math.pi/2,0,3]))
    cfg = dict(stock_top=1.,depth_per_cut=1.,stepover=4.,tolerance=.01,spindle_rpm=3000.,
               cut_feed=600.,approach_feed=150.,retract_feed=600.)
    plan = dict(analysis=dict(faces=[floor]+sides,bounds=[0,0,0,30,width,8]),config=cfg,
                process_lookup=dict(tool_library=dict(sha256=corner.catalog.V9)))
    row = dict(kind='open_pocket',face_tags=list(range(1,8)),
               dimensions=dict(inner_radius_mm=radius,width_mm=width,depth_mm=3.,
                               seed_face_tags=[1],side_face_tags=list(range(2,8))),
               stages=[dict(process_type='503',tool='parent',nx_builder='VolumeBased25DMillingOperationBuilder',
                            parameter_source=dict(area_face_type='3',floor_stock='-200',side_stock='-200'))])
    return plan,row,library


@pytest.mark.parametrize('r,width,diam',[(1.,3.995,1.5),(1.178,6.2,2.)])
def test_reach_and_actual_arc_conversion(monkeypatch,r,width,diam):
    plan,row,library=slot(monkeypatch,r,width)
    original=copy.deepcopy((plan,row,library))
    trial=corner.select(plan,row,dict(parent=library[0]))
    assert trial['floor']==1 and trial['corners']==[2,3]
    assert trial['tool']['dimensions_mm']['D']==diam
    actual=corner.parameters(plan['config'],trial)
    expected=600.*(1.-diam/(2*r))
    assert expected-.01<actual['cut_feed']<=expected
    assert actual['approach_feed']<=actual['cut_feed']/2
    assert actual['stepover']<=diam*.12 and actual['depth_per_cut']<=diam*.15
    assert actual['spindle_rpm']==3000.
    assert (plan,row,library)==original
    assert labels.operation('REST_CORNER_01',{},{}).upper()=='CORNER（夹角清根）'


@pytest.mark.parametrize('reason',['floor','boss','tilted','uv','source','enough','equal','flute','missing',
                                    'ambiguous','ball','shared','depth','nan','duplicate'])
def test_do_not_invent_a_small_cutter(monkeypatch,reason):
    plan,row,tools=slot(monkeypatch)
    root=plan['analysis']['faces'][0]
    face=plan['analysis']['faces'][-1]
    if reason=='floor':root['normal']=[0,1,0]
    if reason=='boss':face['sense']=1
    if reason=='tilted':face['direction']=[1,0,0]
    if reason=='uv':face['uv_bounds'][1]=math.pi
    if reason=='source':tools[1]['sha256']='other'
    if reason=='enough':tools[0]['dimensions_mm']['D']=1.8
    if reason=='equal':tools[1]['dimensions_mm']['D']=2.
    if reason=='flute':tools[1]['dimensions_mm']['FL']=3.9
    if reason=='missing':tools[1]['dimensions_mm']['L']=None
    if reason=='ambiguous':tools.append(copy.deepcopy(tools[1]))
    if reason=='ball':tools[1]['sourcekind']='ball'
    if reason=='shared':face['edge_tags']=[8]
    if reason=='depth':plan['analysis']['bounds'][5]=10.
    if reason=='nan':plan['config']['cut_feed']=math.nan
    if reason=='duplicate':row['dimensions']['seed_face_tags'].append(1)
    assert not corner.select(plan,row,dict(parent=tools[0]))


def test_clean_stock_skips_and_bad_parent_blocks(monkeypatch):
    plan,row,tools=slot(monkeypatch)
    trial=corner.select(plan,row,dict(parent=tools[0]))
    points=dict(faces={n:dict(stock=[]) for n in ('2','3')})
    assert corner.bind({},None,row,trial,{},[points],1) is None
    points['faces']['3']['stock']=[0]
    with pytest.raises(ValueError,match='零余量'):
        corner.bind({},None,row,trial,dict(retained=False,actual={}),[points],1)


def test_ineligible_source_keeps_its_own_plan(monkeypatch):
    plan,row,library=slot(monkeypatch)
    row['stages'][-1]['parameter_source'].update(floor_stock='0',side_stock='0')
    assert corner.select(plan,row,dict(parent=library[0])) is None


def replay_record():
    original='CV_01_03'
    before='REST_FLOOR_01'
    key='REST_CORNER_01'
    tool_id=corner.catalog.V9+':trial'
    parent=dict(name=original,retained=True,feature='a',actual=dict(area=[1]),tool='large')
    finish=dict(parent,name=before,derived_from=original,face_tags=[1,2,3,4])
    child=dict(name=key,after_finish=before,feature='a',face_tags=[1],retained=True,tool=tool_id,
               corner_tags=[2,3],radius_mm=1.,center_feed=150.)
    state=dict(operations=[original,before,key],original_operations=[original],auxiliary=[finish,child],
               csv_frame=dict(steps=[parent]),cleanup=dict(motion=dict(operations={key:dict(clear=True)})))
    record=dict(tool_id=tool_id,kind='flat',radius=0.,d=1.5,builder='CavityMillingBuilder',
                ipw_check=True,collision_check=True,feed=150.,floor_stock=0.,wall_stock=0.,allowance=0.)
    return state,dict(operations=[dict(id=key,record=record)])


@pytest.mark.parametrize('field,value',[('ipw_check',False),('d',2.),('feed',151.),('wall_stock',.05),
                                       ('collision_check',False),('tool_id','another')])
def test_replay_requires_bound_values(field,value):
    state,audit=replay_record()
    corner.replay(state,audit)
    audit['operations'][0]['record'][field]=value
    with pytest.raises(ValueError,match='槽端清根'):
        corner.replay(state,audit)


def test_corner_requires_the_original_sequence():
    state,audit=replay_record()
    state['operations'].insert(-1,'UNRELATED')
    with pytest.raises(ValueError,match='槽端清根'):
        corner.replay(state,audit)
