"""Block CAM retains only verified paths; naming never grants production release."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ('src','runtime/xc','runtime/p08','tests')]
import api_entry
import auto_cam
import WorkbenchProcess as process
import WorkbenchStations as stations
from WorkbenchLegacyNameTests import batch


def setup_case(monkeypatch, prefix, partial):
    tree, before, ops, _ = batch(monkeypatch,skip=False,existing=True)
    work = tree.part
    op, *others = ops
    parent = op.parent
    parent.Name = prefix+'_PROGRAM'
    parent.members[:] = [op]
    tree.setup.CAMOperationCollection[:] = [o for o in tree.setup.CAMOperationCollection if o not in others]
    op.Name = prefix+'_FACE'
    tree.uf.Param.AskStrValue = lambda *_:'FLOOR_FACING'
    geometry = dict(bounds=[0.,0.,0.,50.,40.,12.],size=[50.,40.,12.],outer_faces={'z+':3},
                    holes=[dict(through=True,diameter=4.,depth=12.,face_tag=9)] if partial else [])
    monkeypatch.setattr(auto_cam,'analyze',lambda part:dict(ok=True,analysis=geometry))
    cfg=dict(workflow='auto',name_prefix=prefix,operations=['face','holes'])
    engine,cfg,route=api_entry._backend(work,cfg,auto_cam)
    assert route=='block'
    result=engine.plan(work,dict(cfg,execute=True))
    assert result['ok'] and [s['name'] for s in result['operations']]==[op.Name]
    if partial:assert result['unsupported'][0]['code']=='HOLE_OUTSIDE_V1_CUTTER_RANGE'
    result.update(action='generate',ok=False,rolled_back=False,created=[
        dict(tag=parent.Tag,name=parent.Name,kind='PROGRAM'),
        dict(tag=op.Tag,name=op.Name,kind='face')],readback=[engine._path_record(op)])
    tree.start_state=tree.state()
    return tree,before,op,result


@pytest.mark.parametrize('partial',[False,True])
@pytest.mark.parametrize('prefix',['XC','XC_CHAIN','XC_CHAIN_JOB'])
def test_retained_paths_named_without_claiming_complete_scope(monkeypatch,tmp_path,prefix,partial):
    t,before,op,r=setup_case(monkeypatch,prefix,partial)
    auto_cam._record_generation(r,17)
    assert r['generation_committed'] is True and not r['verification']['production_accepted']
    process.finish_legacy(t.part,t.nx,before,r,tmp_path)
    assert r['ok'] is (not partial) and r['scope_complete'] is (not partial)
    assert r['status']==('partial_unsupported' if partial else 'generated')
    info=r['xc_display']
    assert info['scope_incomplete'] is partial and info['review_required'] and not info['production_release']
    assert info['operations']==[prefix+'_FACE'] and process.identity(op)==prefix+'_FACE'
    assert '（' in op.Name and op.Name.endswith('）') and process.attr(op,process.TRIAL)=='REVIEW'
    assert op.parent.Name=='OP10_SETUP_02（工件装夹）'
    assert t.exports==[[op.Tag],[op.Tag]]
    assert all(t.state()[tag]==t.start_state[tag] for tag in set(before[0])|before[1])
    stations.confirm(t.part,t.nx,[op],info)


@pytest.mark.parametrize('fault',['rolled_back','missing','foreign','changed_name'])
def test_never_mark_unknown_or_rolled_back_scope_committed(monkeypatch,fault):
    _,_,_,r=setup_case(monkeypatch,'XC',True)
    if fault=='rolled_back':r['rolled_back']=True
    if fault=='missing':r['readback'].clear()
    if fault=='foreign':r['readback'][0]['tag']+=1
    if fault=='changed_name':r['readback'][0]['name']='USER'
    with pytest.raises(auto_cam.Unsupported):auto_cam._record_generation(r,17)
    assert not r.get('generation_committed')


@pytest.mark.parametrize('fault',['canonical','lowercase','malformed_nested','protected','no_commit'])
def test_chain_without_proof_or_uncertain_scope_never_renamed(monkeypatch,tmp_path,fault):
    t,before,op,r=setup_case(monkeypatch,'XC_CHAIN',True)
    auto_cam._record_generation(r,17)
    if fault=='canonical':op.parent.Name='XC_CHAIN_0123456789ABCDEF'
    if fault=='lowercase':op.parent.Name='xc_chain_0123456789abcdef'
    if fault=='malformed_nested':
        op.parent.Name='XC_CHAIN_bad'
        op.parent.parent=t.setup.CAMGroupCollection[1]
    if fault=='protected':before[1].add(op.parent.Tag)
    if fault=='no_commit':r.pop('generation_committed')
    initial=t.state()
    process.finish_legacy(t.part,t.nx,before,r,tmp_path)
    assert 'xc_display' not in r and r['xc_display_error'] and r['review_required']
    assert not t.exports and t.state()==initial


@pytest.mark.parametrize('prefix',['',None,'9FIRST','XC_CHAIN_0123456789ABCDEF','XC/MILL','XC\n'])
def test_illegal_prefix_rejected_before_mutating_nx(monkeypatch,prefix):
    monkeypatch.setattr(auto_cam,'_nx',lambda:pytest.fail('entered native session'))
    monkeypatch.setattr(auto_cam,'analyze',lambda *_:pytest.fail('started feature scan'))
    result=auto_cam.generate(NS(),dict(name_prefix=prefix,execute=True))
    assert not result['ok'] and not result.get('generation_committed') and not result['created']
    assert 'name_prefix' in result['errors'][0]['message']


def test_no_operations_or_dry_run_cannot_claim_commit(monkeypatch):
    t,_,_,_=setup_case(monkeypatch,'XC',True)
    monkeypatch.setattr(auto_cam,'_nx',lambda:pytest.fail('entered native session'))
    for cfg,status in [(dict(execute=False,operations=['face']),'dry_run'),
                       (dict(execute=True,operations=['holes']),'unsupported')]:
        result=auto_cam.generate(t.part,cfg)
        assert result['status']==status and not result.get('generation_committed')
        assert result['created']==[]
