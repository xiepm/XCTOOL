"""In-place tail regeneration without creating operations or using NX."""
from pathlib import Path

import pytest

from WorkbenchRecalculateTests import Entity, datum, rig, save


BACK='OP20_BACK（反面装夹）'


def write_receipt(r):
    r.info['parameters_sha256']=save(r.folder,'parameters.json',r.audit)
    r.info['stages_sha256']=save(r.folder,'stages.json',r.state)
    save(r.folder,'current.json',r.info)


@pytest.fixture
def two(rig):
    r=rig
    ids=r.info['operations']
    front=r.info['stations'][0]
    front['operations']=ids[:1]
    r.info['stations'].append(dict(ordinal=2,id='OP20_BACK',support=[0,0,-1],label=BACK,operations=ids[1:]))
    back=Entity(9,BACK,r.station.parent,XC_GROUP_ID='OP20_BACK',XC_STATION_SUPPORT='0,0,-1')
    r.setup.CAMGroupCollection.append(back)
    back.members=r.station.members[1:]
    r.station.members=r.station.members[:1]
    for op in back.members:
        op.parent=back
        op.GetParent=lambda v,f=op.GetParent:back if v==1 else f(v)
    mounts=[dict(station=i,axis=g['support'],support=g['support'],guard_tag=700+i)
            for i,g in enumerate(r.info['stations'],1)]
    r.info['station_review']=[dict(m,operations=g['operations'],replayed=len(g['operations']))
                              for m,g in zip(mounts,r.info['stations'])]
    r.state['multiside']=dict(strategy='prismatic',fixtures=mounts,origin=[0,0,0],axes=[f['axis'] for f in mounts])
    motion={}
    for i,(ev,row) in enumerate(zip(r.state['auxiliary'],r.audit['operations'])):
        mount=mounts[int(i>0)]
        ev.update(guard_tag=mount['guard_tag'],axis=mount['axis'],retained=True)
        motion[ev['name']]=dict(axis=mount['axis'])
        row['native']=row['native']+[dict(id=351,type=3,name='IPW Type',inherited=False,value=0)]
    r.state['cleanup']['motion']=dict(operations=motion)
    def cls(names):
        return ''.join(f'TOOL PATH/{n},TOOL,1\nMSYS/0,0,0,1,0,0,0,{1 if not i else -1},0\n'
                       'GOTO/0,0,1,0,0,1\nEND-OF-PATH\n' for i,n in enumerate(names)).encode()
    raw=cls(ids)
    r.named=cls(r.info['labels'].values())
    r.state['cleanup']['clsf_sha256']=save(r.folder,'cleanup.cls',raw)
    save(r.folder,'before_labels.cls',raw)
    r.info['named_cls_sha256']=save(r.folder,'named.cls',r.named)
    write_receipt(r)
    r.exports=[]
    def export(ops,kind,path,unit):
        r.exports.append(list(ops))
        Path(path).write_bytes(r.named)
    r.setup.OutputClsf=export
    r.setup.GenerateToolPath=lambda selected:r.calls.append(list(selected))
    return r


def test_tail_menu_does_not_generate_or_pin_and_run_verifies_both_full_paths(two):
    r=two
    assert datum.eligible_tail(r.part,r.nx)==BACK
    assert not r.calls and datum.PIN not in r.part.attr
    r.exports.clear()
    assert r.run(station=BACK)==('MCS_MAIN',2)
    assert r.calls==[r.ops[1:]] and r.exports==[r.ops,r.ops]


def test_recalculate_without_tail_keeps_old_scope(two):
    assert two.run()==('MCS_MAIN',3)
    assert two.calls==[two.ops]


def test_single_station_is_not_incremental(rig):
    assert datum.eligible_tail(rig.part,rig.nx) is None
    with pytest.raises(ValueError):rig.run(station=rig.info['stations'][0]['label'])
    assert not rig.calls
    assert rig.run()==('MCS_MAIN',3)


@pytest.mark.parametrize('station',['','OP20_BACK','FRONT（正面）','OP30_BACK（反面装夹）'])
def test_explicit_bad_choice_never_falls_back_to_all(two,station):
    with pytest.raises(ValueError,match='末站'):two.run(station=station)
    assert not two.calls


@pytest.mark.parametrize('mode',[None,1,2,6,False,0.,'0','missing','duplicate','pending'])
def test_ipw_chain_must_be_known_independent_for_every_tail_member(two,mode):
    native=two.audit['operations'][1]['native']
    if mode=='missing':native.pop()
    elif mode=='duplicate':native.append(dict(native[-1]))
    elif mode=='pending':native[-1]['pending']='unavailable'
    else:native[-1]['value']=mode
    write_receipt(two)
    assert datum.eligible_tail(two.part,two.nx) is None
    with pytest.raises(ValueError,match='在制品'):two.run(station=BACK)
    assert not two.calls


def test_no_incremental_replay_when_bound_stock_requires_a_checkpoint(two,monkeypatch):
    monkeypatch.setattr(datum,'_stock_checkpoint',lambda *a:(1,{}))
    assert datum.eligible_tail(two.part,two.nx) is None
    with pytest.raises(ValueError,match='中间毛坯'):two.run(station=BACK)
    assert not two.calls


@pytest.mark.parametrize('after',[False,True])
def test_typed_live_ipw_mode_is_required_before_and_after_generation(two,after):
    # A scalar comparison with tolerance would incorrectly accept this as UF 0.
    def change():
        two.audit['operations'][-1]['native'][-1]['value']=1.e-10
    if after:
        def generate(ops):
            two.calls.append(list(ops))
            change()
        two.setup.GenerateToolPath=generate
    else:
        change()
        assert datum.eligible_tail(two.part,two.nx) is None
    with pytest.raises(ValueError,match='在制品'):two.run(station=BACK)
    assert two.calls==([two.ops[1:],'undo'] if after else ['undo'])


@pytest.mark.parametrize('change',['support','tool','order','prefix_cl','guard','review','proof','parameters'])
def test_mutation_after_menu_selection_aborts_before_generation(two,change):
    r=two
    assert datum.eligible_tail(r.part,r.nx)==BACK
    if change=='support':r.station.attr['XC_STATION_SUPPORT']='1,0,0'
    if change=='tool':r.cutter.d=7.
    if change=='order':r.ops[-1].parent.members.reverse()
    if change=='prefix_cl':r.named=r.named.replace(b'GOTO/0',b'GOTO/1',1)
    if change=='guard':
        r.state['auxiliary'][-1]['guard_tag']=701
        write_receipt(r)
    if change=='review':
        r.info['station_review'][0]['replayed']=0
        write_receipt(r)
    if change=='proof':(r.folder/'stages.json').write_bytes(b'{}')
    if change=='parameters':r.audit['operations'][0]['record']['feed']=999.
    assert datum.eligible_tail(r.part,r.nx) is None
    with pytest.raises(ValueError):r.run(station=BACK)
    assert all(c=='undo' for c in r.calls)


def test_prefix_cl_drift_after_tail_generation_rolls_back(two):
    def generate(selected):
        two.calls.append(list(selected))
        two.named=two.named.replace(b'GOTO/0',b'GOTO/1',1)
    two.setup.GenerateToolPath=generate
    with pytest.raises(ValueError,match='撤销.*刀位'):two.run(station=BACK)
    assert two.calls==[two.ops[1:],'undo'] and two.exports==[two.ops,two.ops]


def test_review_does_not_offer_unbound_recalculation(two,monkeypatch):
    assert datum.review_recalculation(two.part,two.nx)==BACK
    def moved(*args,**kwargs):
        raise ValueError("original receipt unavailable")
    monkeypatch.setattr(datum,'_recalculation_receipt',moved)
    with pytest.raises(ValueError,match="original receipt unavailable"):
        datum.review_recalculation(two.part,two.nx)
    assert not two.calls and datum.PIN not in two.part.attr
