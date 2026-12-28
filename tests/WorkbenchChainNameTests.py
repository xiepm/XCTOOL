"""The nested native drill sequences are children of a setup, not new mounts."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

import WorkbenchLabels as labels
import WorkbenchProcess as process
import WorkbenchStations as stations
from WorkbenchLegacyNameTests import batch
from WorkbenchStationsTests import Node


def make_chains(monkeypatch, count=2, mixed=True):
    t, before, old, _ = batch(monkeypatch, existing=True)
    program = old[0].parent
    program.members.clear()
    receipt = dict(ok=True, generation_committed=True, status='generated',
                   operations=[], hole_sequence_verification=[],
                   created=[dict(tag=program.Tag, name=program.Name, kind='PROGRAM')])
    ops = []
    groups = []
    for group in range(count):
        if group == 1 and mixed:
            op = old[0]
            program.members.append(op)
            ops.append(op)
            receipt['created'].append(dict(tag=op.Tag, name=op.Name, kind='face'))
            receipt['operations'].append(dict(name=op.Name, kind='face'))
        digest = ('abcde%03d'%group)*8
        child = Node(t, 'XC_CHAIN_'+digest[:16].upper(), program)
        groups.append(child)
        t.setup.CAMGroupCollection.append(child)
        receipt['created'].append(dict(tag=child.Tag, name=child.Name, kind='hole_sequence_program'))
        proof = dict(ok=True, created=[], program_order=[], source_binding_sha256=digest)
        receipt['hole_sequence_verification'].append(proof)
        for i, code in enumerate((11, 12, 17)):
            op = Node(t, 'XC_ENTRY_ABC_H_%d_%d'%(group, i), child)
            op.AskPathExists = lambda: True
            op.GetToolpathLength = op.GetToolpathCuttingLength = lambda: 3.
            op.GetStatus = lambda: 'Complete'
            ops.append(op)
            receipt['created'].append(dict(tag=op.Tag, name=op.Name, kind='hole_entry_sequence'))
            spec = dict(name=op.Name, kind='hole_entry_sequence', id='SPEC_'+op.Name,
                        hole_sequence_id=digest, entry_index=i, entry_parent_tags=dict(program_tag=child.Tag),
                        source_fields=dict(raw_fields=dict(process_type=code)),
                        subtype='DRILLING' if i == 1 else 'SPOT_DRILLING')
            receipt['operations'].append(spec)
            proof['created'].append(dict(spec_id=spec['id'], operation_name=op.Name,
                                         operation_tag=op.Tag, parents=dict(program_tag=child.Tag)))
            proof['program_order'].append(op.Name)
    # NX operation collection order need not equal the visible program order.
    t.setup.CAMOperationCollection = t.setup.CAMOperationCollection[:1]+list(reversed(ops))
    t.start_state = t.state()
    return t, before, program, groups, ops, receipt


@pytest.mark.parametrize('count, mixed', [(1, False), (2, False), (2, True)])
def test_chain_is_not_a_setup(monkeypatch, tmp_path, count, mixed):
    t, before, program, children, ops, receipt = make_chains(monkeypatch,count,mixed)
    initial = deepcopy(receipt)
    tree = {g.Tag:[m.Tag for m in g.GetMembers()] for g in (program,*children)}
    original = [o.Name for o in ops]
    process.finish_legacy(t.part,t.nx,before,receipt,tmp_path)
    assert not receipt.get('xc_display_error'),receipt.get('xc_display_error')
    info = receipt['xc_display']
    assert info['operations'] == original
    assert {k:receipt[k] for k in initial} == initial
    assert {g.Tag:[m.Tag for m in g.GetMembers()] for g in (program,*children)} == tree
    assert len(info['stations']) == 1 and info['program'] is None
    station, = info['stations']
    assert station['ordinal']==1 and station['label']=='OP10_SETUP_02（工件装夹）'
    assert len(station['chains']) == count
    assert [stations.identity(c) for c in children] == [c['id'] for c in station['chains']]
    assert [process.identity(o) for o in ops] == original
    assert all(process.attr(o,process.TRIAL)=='REVIEW' for o in ops)
    assert [o.Name.split('_')[0].split('（')[0] for o in ops[:3]] == ['SPOTDRILL','DRILL','RIMCHAMFER']
    assert t.exports==[[o.Tag for o in ops]]*2
    assert '1 次装夹' in stations.html(info)
    captions = stations.captions(info)
    assert all(children[0].Name in captions[k] for k in original[:3])
    if mixed:assert 'CHAIN_' not in captions[original[3]]
    restored = json.loads((Path(receipt['xc_display_directory'])/'names.json').read_bytes())
    stations.confirm(t.part,t.nx,list(reversed(ops)),restored)
    children[0].members.reverse()
    with pytest.raises(ValueError,match='工艺链'):stations.confirm(t.part,t.nx,ops,restored)
    children[0].members.reverse()
    children[0].attributes[stations.ID]='OTHER'
    with pytest.raises(ValueError,match='工艺链'):stations.confirm(t.part,t.nx,ops,restored)


@pytest.mark.parametrize('change', ['protect','unknown','receipt','missing','scope','binding','proof','order','reverse','role'])
def test_unverified_tree_remains_untouched(monkeypatch, tmp_path,change):
    t,before,program,children,ops,r = make_chains(monkeypatch)
    if change=='protect':before[1].add(children[0].Tag)
    if change=='unknown':Node(t,'USER_CHAIN',program)
    if change=='receipt':r['created'].pop()
    if change=='missing':r['hole_sequence_verification']=[]
    if change=='scope':r['operations'][0]['entry_parent_tags']['program_tag']=program.Tag
    if change=='binding':r['operations'][1]['hole_sequence_id']='f'*64
    if change=='role':r['operations'][2]['source_fields']['raw_fields']['process_type']='11'
    if change=='proof':r['hole_sequence_verification'][0]['created'][1]['operation_tag']=ops[-1].Tag
    if change=='order':program.members.reverse()
    if change=='reverse':children[0].members.reverse()
    original=t.state()
    process.finish_legacy(t.part,t.nx,before,r,tmp_path)
    assert r['xc_display_error'] and r['xc_display_review_required']
    assert 'xc_display' not in r and t.state()==original
    assert not t.exports


def test_legacy_unknown_role_does_not_guess_from_position():
    assert labels.operation('XC_ENTRY_1',dict(kind='hole_entry_sequence',entry_index=2),{})=='HoleChain（孔工艺链）'


def test_manual_group_names_are_reserved(monkeypatch,tmp_path):
    t,before,program,children,ops,r=make_chains(monkeypatch,1,False)
    manual=t.setup.CAMGroupCollection[1]
    manual.Name=' chain_01（孔工艺链） '
    process.finish_legacy(t.part,t.nx,before,r,tmp_path)
    assert r.get('xc_display') and children[0].Name=='CHAIN_01_02（孔工艺链）'
    assert manual.Name==' chain_01（孔工艺链） '
    assert stations.identity(children[0])==r['created'][1]['name']


def test_derived_ipw_and_rejected_attempts():
    assert labels.operation('IPW_NOTCH_D10',dict(mode='rough'),{})=='NotchRest（缺口补铣）'
    name='P4_EXTRA_005'
    row=dict(native=[dict(stage={'title':'钻孔'},attempts=[dict(name=name,retained=False)])],
             attempts=[dict(name=name,error='undo',mode='rough'),
                       dict(name=name,rolled_back=True,mode='steep_finish'),
                       dict(name=name,mode='shallow_finish')])
    assert labels.operation(name,{},dict(rows=[row]))=='Shallow（缓面精修）'


def test_collision_at_late_mount_and_large_repeat():
    base=labels.station('',10,(0,0,1))
    actual=stations._legacy_title(base,{base})
    assert actual!=base and actual.startswith('OP100_FRONT') and len(actual.encode())<=31
    keys=['REST_SHARP_%04d'%n for n in range(1002)]
    occupied='micromill_01（锐角微铣）'
    out=process.titles(keys,{}, {},[' '+occupied+' '])
    assert list(out)==keys and len(set(out.values()))==len(keys)
    assert occupied.upper() not in out.values() and all(len(n.encode())<=31 for n in out.values())


def test_chain_schema_and_coverage():
    schema = pytest.importorskip('jsonschema')
    root = Path(__file__).resolve().parents[1]/'schemas'
    example = json.loads((root/'xc_stations_chains.example.json').read_bytes())
    validator = schema.Draft202012Validator(json.loads((root/'xc_stations.schema.json').read_bytes()))
    validator.validate(example)
    assert tuple(stations.captions(example))==tuple(example['operations'])
    bad=deepcopy(example)
    bad['stations'][0]['chains'][0]['operations'].pop()
    assert not validator.is_valid(bad)
    for edit in ('order','overlap','duplicate'):
        bad=deepcopy(example)
        chains=bad['stations'][0]['chains']
        if edit=='order':chains[0]['operations'].reverse()
        if edit=='overlap':chains.append(dict(chains[0],id='XC_CHAIN_ABCDEF1234567890',label='CHAIN_02（孔工艺链）'))
        if edit=='duplicate':chains[0]['label']=bad['stations'][0]['label']
        with pytest.raises(ValueError):stations.captions(bad)
