from copy import deepcopy
import pytest
import WorkbenchDatum as datum


def pair():
    old=[1,22,[2.,3.,7.25],[0.,0.,-1.],[1.,1.,7.2475,3.,5.,7.2525],0.,0.,-1]
    original=dict(body=dict(faces=[old],bounds=[0.,0.,0.,10.,10.,10.],tag=1),
                  blank=dict(kind='auto_block'),contract='test',workpiece_name='WORKPIECE',
                  mcs_name='MCS',mcs_origin=[0.,0.,0.],fixture_offset=0,clearance=None)
    live=deepcopy(original)
    live['body']['tag']=42
    face=live['body']['faces'][0]
    face[0]=17
    face[4][2]=face[4][5]=7.25
    return original,live


def test_requires_live_exact_bounds_on_cartesian_plane():
    old,new=pair()
    with pytest.raises(ValueError):datum._check_input(old,new)
    calls=[]
    def exact(body,face):
        calls.append((body,face))
        return [1.,1.,7.25,3.,5.,7.25]
    datum._check_input(old,new,exact=exact)
    assert calls==[(42,17)]
    with pytest.raises(ValueError):datum._check_input(old,new,exact=lambda *_:[1,1,7.25,3.01,5,7.25])


@pytest.mark.parametrize('field',['blank','origin','normal','inplane','position','extent','type','sense','duplicates'])
def test_never_expand_the_model_tolerance(field):
    old,new=pair()
    face=new['body']['faces'][0]
    if field=='blank':new['blank']['kind']='new'
    elif field=='origin':new['mcs_origin'][0]=.0001
    elif field=='normal':face[3][1]=.00001
    elif field=='inplane':face[4][1]+=.00001
    elif field=='position':face[2][2]+=.00001
    elif field=='extent':old['body']['faces'][0][4][2]-=.00001
    elif field=='type':face[1]=16
    elif field=='sense':face[7]=1
    elif field=='duplicates':new['body']['faces'].append(face)
    with pytest.raises(ValueError):datum._check_input(old,new,exact=lambda *_:face[4])
