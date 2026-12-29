"""Run the milling selectors on a real reference library and synthetic pockets."""
import math
import pytest
import WorkbenchChannel as ch
import WorkbenchIndexed as ix
import WorkbenchFloorPair as fp
import WorkbenchPreflight as pre
import WorkbenchRoughStock as stock
from test_channel136 import case
from WorkbenchFloorPairTests import synthetic


@pytest.mark.parametrize('radius,d,amount', [(5.,6,1.2), (5.5,8,1.2), (5.1,8,1.), (3.9,6,.2)])
def test_bound_bulk_and_finish(monkeypatch,radius,d,amount):
    r,items,faces=case(radius)
    r['config']['automatic']=True
    monkeypatch.setattr(ix,'hole_jobs',lambda *args:[])
    job=ix.channel(r,items,faces)
    pair=job['channel_pair']
    assert pair['allowance']==amount and pair['rough']==f'D{d}-粗'
    assert pair['rough_id']!=pair['finish_id']
    assert r['config']['finish_allowance']==.2
    groups={}
    result=pre.candidate_check(None,r,job,chain=[],preview=groups)
    assert result['allowed'] and result['simulation_only'] and not result['production_release']
    assert '留量 %g mm'%amount in pre.candidate_rows(groups,result)[ch.SIDE][0][1]
    rows={x['record']['name']:x['record'] for x in result['items']}
    assert [rows[k]['allowance'] for k in ch.PASSES]==[amount,0.]
    assert any(stock.label(amount) in v for k,v in ix.preview(job,ch.SIDE))


@pytest.mark.parametrize('value',[None,False,True,-1.,.501,.99,2.001,math.nan,math.inf])
def test_reject_invalid_reserve(value):
    with pytest.raises(ValueError):
        stock.choices(dict(automatic=True,finish_allowance=value,depth_per_cut=2.,stepover=2.))


def test_no_hidden_change_or_increase_in_cut():
    c=dict(automatic=True,finish_allowance=2.,depth_per_cut=2.,stepover=2.)
    assert stock.channel(c,6.,[6,8])==(2.,6)
    for item in ('depth_per_cut','stepover'):
        with pytest.raises(ValueError): stock.choices({**c,item:1.})
    with pytest.raises(ValueError): stock.channel(c,5.,[6,8])
    assert stock.choices(dict(c,finish_allowance=.12))==(.12,)
    assert stock.choices(dict(c,automatic=False,finish_allowance=.2))==(.2,)


def test_prismatic_requires_all_radii_and_floor_depth():
    r,job,mills=synthetic()
    r['config']['automatic']=True
    for item in job['items']: item['dimensions']['inner_radius_mm']=5.
    assert fp.plan(r,job,mills)[1]['allowance']==1.
    job['items'][0]['dimensions']['inner_radius_mm']=4.
    assert fp.plan(r,job,mills)[1]['allowance']==.2
    r['config']['finish_allowance']=1.
    with pytest.raises(ValueError): fp.plan(r,job,mills)


def test_measure_same_mesh_and_both_sides_of_wall_and_floor():
    import json
    import WorkbenchChannelProof as proof
    rows={str(k):dict(count=2,stock=[0,1]) for k in range(1,4)}
    slot=dict(kind='filleted_slot',dimensions=dict(seed_face_tags=[1],side_face_tags=[2,3]))
    state=dict(multiside=dict(items=[slot],channel_pair=dict(allowance=1.2)),
               channel_rough=dict(mesh=dict(file_sha256='A'),residual=dict(faces=rows)))
    def feed(fault=None):
        def read(path,_):
            inner='inner' in path
            result=dict(mesh_sha256='A',boundary_or_nonmanifold_edges=0,
                        offset_mm=1.2+(-.06 if inner else .06),
                        faces={k:dict(count=2,stock=[0,1] if inner else []) for k in rows})
            if fault=='gap' and inner:result['faces']['1']['stock']=[0]
            if fault=='ridge' and not inner:result['faces']['3']['stock']=[1]
            if fault=='mesh':result['mesh_sha256']='B'
            if fault=='shift':result['offset_mm']+=.1
            return json.dumps(result)
        return read
    proof.verify_reserve(state,feed())
    for fault in ('gap','ridge','mesh','shift'):
        with pytest.raises(ValueError):proof.verify_reserve(state,feed(fault))


@pytest.mark.parametrize('amount,d,ap,want',[
    (1.2,6.,1.,2.),(1.,8.,1.,2.),(.2,6.,1.,1.),(1.,8.,.5,1.),
    (1.,12.,2.,1.),(1.,6.,None,1.),(1.,6.,math.nan,1.)])
def test_ramp_and_turn_pitch(amount,d,ap,want):
    assert stock.channel_helix(amount,d,ap)==want
    if want>1.:assert math.pi*d*math.tan(math.radians(2.))<=ap and want<=2.
