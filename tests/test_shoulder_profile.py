"""No part name, working directory or NX instance is required."""
from types import SimpleNamespace as NS

import pytest
import math
import WorkbenchShoulderProfile as profile
import WorkbenchWeb as web
from WorkbenchWebTests import fixture


def work(rot=False):
    plan,_,_=fixture(rot)
    block=plan['config']['setup_binding']['blank']
    block['kind']='auto_block'
    ctx=dict(shoulder_roots=list(web.shoulders(plan['analysis'])),cfg=plan['config'])
    tool=dict(name='D6-精',sourcekind='flat',dimensions_mm=dict(D=6.,R=0.,L=75.,FL=50.))
    return ctx,tool


@pytest.mark.parametrize('rotate',[False,True])
def test_geometry_for_each_opposed_end(rotate):
    ctx,tool=work(rotate)
    roots=ctx['shoulder_roots']
    assert len(roots)==2
    for root in roots:
        row=dict(axis=root['axis'],face_tags=[root['tag']],ipw_rest=True)
        name=web.END[tuple(row['axis'])]
        assert profile.extension(ctx,row,tool,name)==14.
        with pytest.raises(ValueError):
            profile.extension(ctx,row,dict(tool,sourcekind='ball'),name)
        for change in (dict(ipw_rest=False),dict(face_tags=[root['floor']]),dict(allowance=.1)):
            with pytest.raises(ValueError):
                profile.extension(ctx,dict(row,**change),tool,name)


def test_no_boundary_key_by_axis_alone():
    ctx,tool=work()
    root=ctx['shoulder_roots'][0]
    row=dict(axis=root['axis'],face_tags=[root['tag']],ipw_rest=True)
    key=web.END[tuple(row['axis'])]
    with pytest.raises(ValueError):
        profile.extension(ctx,row,tool,'ROOT_X')
    ctx['shoulder_roots'].append(dict(root))
    with pytest.raises(ValueError):
        profile.extension(ctx,row,tool,key)


def example(axis):
    # Right-/left-handed projected transverse coordinate comes from MSYS.
    def dim(v):
        return dict(unit='mm',value=v,intent=0)
    f={'Root.InitialType':0,'Root.FinalType':0,'Root.TransferWithinLevelsType':3,
       'TransferBetweenRegionsBuilder.Type':0,'Root.CollisionCheck':True,'Root.LimitEngRetToCutRegion':False,
       'EngageInitialOpenBuilder.EngRetType':0,'RetractAreaBuilder.EngRetType':2,
       'RetractFinalBuilder.EngRetType':0}
    settings=dict(EngRetType=6,HeightFrom=1,MinimumClearance=2,IgnoreBlankOnTrimSide=False,
                  SwingAngle=profile.SWING,RampAngle=0.,LengthBuilder=dim(14.),HeightBuilder=dim(3.))
    f.update({'EngageOpenAreaBuilder.'+k:v for k,v in settings.items()})
    data=dict(fields=f,unread=[])
    record=dict(name=web.END[(axis,0,0)],d=6.,radius=0.,kind='flat',builder='CavityMillingBuilder',
                ipw_check=True,collision_check=True,tolerance=.001,stepdown=1.,feed=500.,approach_feed=100.,
                engage_feed=100.,retract_feed=500.,departure_feed=500.)
    box=[-25.,-2.,-21.,25.,15.,1.]
    frame=(0,0,0,0,0,axis,1,0,0)
    moves=[]
    corner=NS(i=0,j=1,sign=axis,box=[axis*14.,0.,-20.,axis*14.,7.,-2.],
              frame=frame,moves=moves,contact=[],connectors=set(),ledge=[-25.,0.,-2.,25.,13.,-2.])
    p=None
    def add(x,z,feed):
        nonlocal p
        swing=math.radians(profile.SWING)
        if x<0 or x>7:
            x=(0 if x<0 else 7)+(1 if x>7 else -1)*14.*math.cos(swing)
            y=axis*(-5.-14.*math.sin(swing))
        else:y=axis*(-5.)
        q=[x,y,z]
        if p is not None:
            moves.append(('L%d'%len(moves),p,q,None,feed,'F' if feed else None))
        p=q
    for z in [16.,15.,14.]:
        u,v,w,x=(-14.,0.,7.,21.) if axis<0 else (21.,7.,0.,-14.)
        add(u,35.,None)
        add(u,z+3.,100.)
        add(u,z,100.)
        add(v,z,100.)
        add(w,z,500.)
        add(x,z,500.)
        add(x,z+3.,500.)
        add(x,35.,500.)
    return data,record,corner,box


@pytest.mark.parametrize('axis',[-1,1])
def test_tangent_continuation_keeps_blank_clear_and_full_edge(axis):
    spans,extensions,lifts=profile.straight(*example(axis))
    assert spans==[(i,None,i+2) for i in [0,8,16]]
    assert lifts=={5,13,21} and extensions=={2,4,10,12,18,20}


@pytest.mark.parametrize('bad',[
    lambda f,r,c,b:f.update({'Root.CollisionCheck':False}),
    lambda f,r,c,b:f.update({'EngageOpenAreaBuilder.LengthBuilder':dict(value=14.,unit='%D',intent=1)}),
    lambda f,r,c,b:f.update({'EngageOpenAreaBuilder.SwingAngle':.1}),
    lambda f,r,c,b:r.update(d=8.),
    lambda f,r,c,b:r.update(retract_feed=501.),
    lambda f,r,c,b:r.update(feed=499.),
    lambda f,r,c,b:r.update(stepdown=.5),
    lambda f,r,c,b:r.update(tolerance=.004),
    lambda f,r,c,b:c.moves[2][1].__setitem__(1,4.99),
    lambda f,r,c,b:c.connectors.add(c.moves[3][0]),
    lambda f,r,c,b:c.contact.append(c.moves[1]),
    lambda f,r,c,b:c.moves[2][2].__setitem__(0,.05),
    lambda f,r,c,b:c.moves[2][2].__setitem__(1,-4.99),
    lambda f,r,c,b:c.moves[3][2].__setitem__(2,14.99),
    lambda f,r,c,b:c.moves.pop(5),
    lambda f,r,c,b:b.__setitem__(1,-11.1),
    lambda f,r,c,b:c.moves.__delitem__(slice(15,None))])
def test_reject_approach_corner_shortcuts(bad):
    data,r,c,b=example(-1)
    bad(data['fields'],r,c,b)
    with pytest.raises(ValueError):
        profile.straight(data,r,c,b)


def test_profile_uses_the_bound_uf_pattern_and_current_motion():
    data,r,_,_=example(-1)
    stamp={'clear':True}
    state=dict(final_verification='cleanup',
               cleanup=dict(motion=dict(operations={r['name']:stamp})))
    raw={300:5,270:1,303:2,304:1,351:1,352:1,5403:0,395:0.,355:0.}
    item=dict(record=r,ncm=data,native=[dict(id=k,value=v)for k,v in raw.items()])
    profile.check_record(item,state)
    for row in item['native']:
        expected=row['value']
        row['value']=expected+1
        with pytest.raises(ValueError):
            profile.check_record(item,state)
        row['value']=expected
    stamp['clear']=False
    with pytest.raises(ValueError):
        profile.check_record(item,state)
