"""Exercise the real legacy post-transaction hooks with an isolated NX tree."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

import WorkbenchProcess as process
import WorkbenchStations as stations
import WorkbenchActions as actions
import WorkbenchAutoCam as auto
import WorkbenchLive as live
from WorkbenchStationsTests import Tree, Node


def batch(monkeypatch, pending=(), skip=True, existing=False):
    tree=Tree()
    tree.part.Tag=1000
    manual=Node(tree,'OP10_SETUP（工件装夹）' if existing else 'USER',tree.root)
    old=Node(tree,'FINISHOD（外形精修）',manual)
    tree.setup.CAMGroupCollection=[tree.root,manual]
    tree.setup.CAMOperationCollection=[old]
    before=process.snapshot_ids(tree.part)
    new=Node(tree,'XC_R1_123456_000001_PROGRAM',tree.root)
    tree.setup.CAMGroupCollection.append(new)
    keys=['XC_R1_123456_000001_'+key for key in ('SH001','SG001','HO001')]
    ops=[Node(tree,key,new) for key in keys]
    for i,op in enumerate(ops):
        op.AskPathExists=lambda i=i:i not in pending
        op.GetToolpathLength=lambda i=i:0 if i in pending else 3
        op.GetToolpathCuttingLength=op.GetToolpathLength
        op.GetStatus=lambda:'Complete'
    tree.setup.CAMOperationCollection.extend(reversed(ops))
    shape,frame,hole=[dict(name=key,process_type=p) for key,p in zip(keys,[103,303,16])]
    skipped='XC_R1_123456_000001_HO002'
    holes=[hole]
    if skip:holes.append(dict(name=skipped,process_type=27,source_geometry_rejected=True))
    plan=dict(operation_names=keys,shape_batch=dict(operations=[shape]),
              frame_batch=dict(groups=[frame]),hole_batch=dict(operations=holes))
    result=dict(ok=True,program_tag=new.Tag,prepared_plan=plan,toolpaths_complete=not pending,
                incomplete_operations=[dict(name=keys[i],tag=ops[i].Tag) for i in pending],
                skipped_geometry_operations=[dict(name=skipped,deleted_tag=900)] if skip else [])
    tree.nx.CAM.CAMSetup.OutputUnits=NS(Metric='metric')
    tree.uf.Param=NS(AskStrValue=lambda *args:'CAVITY_MILL')
    tree.exports=[]
    tree.undo=[]
    tree.start_state=tree.state()

    def export(vector,fmt,out,units):
        assert all(o.AskPathExists() for o in vector)
        tree.exports.append([o.Tag for o in vector])
        data=''.join('TOOL PATH/'+o.Name+',TOOL,T1\nGOTO/0,0,1\n' for o in vector)
        Path(out).write_bytes(data.encode())

    def rollback(mark,arg):
        tree.undo.append(mark)
        for tag,(key,attrs,_) in tree.start_state.items():
            tree.nodes[tag].Name=key
            tree.nodes[tag].attributes=attrs.copy()

    tree.setup.OutputClsf=export
    session=NS(SetUndoMark=lambda *args:5,DeleteUndoMark=lambda *args:None,UndoToMark=rollback)
    tree.nx.Session=NS(GetSession=lambda:session,MarkVisibility=NS(Invisible=0))
    tree.nx.UF=NS(UFSession=NS(GetUFSession=lambda:tree.uf))
    monkeypatch.setitem(sys.modules,'NXOpen',tree.nx)
    monkeypatch.setitem(sys.modules,'NXOpen.UF',tree.nx.UF)
    # Legacy entry points have no axial stock measurement, but inspect still
    # returns one audit record per op before the name-only CLSF comparison.
    monkeypatch.setattr(process,'inspect',lambda *args:dict(
        summary=dict(count=len(args[2])),operations=[dict(id=op.Name,record={}) for op in args[2]]))
    monkeypatch.setattr(process,'persist',lambda path,audit:(path/'parameters.json').write_text(json.dumps(audit)))
    return tree,before,ops,result


@pytest.mark.parametrize('skip',[True,False])
def test_source_types_and_legacy_group_collision(monkeypatch,tmp_path,skip):
    t,before,ops,r=batch(monkeypatch,skip=skip,existing=True)
    r['rebound_plan']=deepcopy(r['prepared_plan'])
    r['prepared_plan']['shape_batch']['operations'][0]['process_type']=101
    initial=deepcopy(r)
    process.finish_legacy(t.part,t.nx,before,r,tmp_path,source=True)
    info=r['xc_display']
    assert {k:r[k] for k in initial}==initial
    assert info['scope_incomplete']==skip and info['production_release'] is False
    assert info['skipped_geometry_operations']==[row['name'] for row in r['skipped_geometry_operations']]
    assert info['stations'][0]['label']=='OP10_SETUP_02（工件装夹）'
    assert info['stations'][0]['support'] is None
    assert [op.Name for op in ops]==['FINISHOD_01（外形精修）','FRAMEFINE（框精修）','THREADMILL（铣螺纹）']
    assert [process.identity(op) for op in ops]==r['prepared_plan']['operation_names']
    assert t.exports==[[op.Tag for op in ops]]*2
    assert not t.undo
    for tag in set(before[0])|before[1]:assert t.state()[tag]==t.start_state[tag]
    assert json.loads((Path(r['xc_display_directory'])/'names.json').read_bytes())==info
    stations.confirm(t.part,t.nx,ops,info)


@pytest.mark.parametrize('pending',[(2,),(0,1,2)])
def test_only_export_retained_ready_paths(monkeypatch,tmp_path,pending):
    t,before,ops,r=batch(monkeypatch,pending=pending)
    initial=deepcopy(r)
    process.finish_legacy(t.part,t.nx,before,r,tmp_path,source=True)
    info=r['xc_display']
    assert {k:r[k] for k in initial}==initial
    assert info['review_required'] and info['scope_incomplete'] and not info['production_release']
    assert info['incomplete_operations']==[initial['prepared_plan']['operation_names'][i] for i in pending]
    ready=[o for i,o in enumerate(ops) if i not in pending]
    assert info['cls_comparison_operations']==[process.identity(op) for op in ready]
    assert t.exports==([[o.Tag for o in ready]]*2 if ready else [])
    assert ('named_cls_sha256' in info)==bool(ready)
    assert 'parameter_summary' not in info
    assert all(process.attr(op,process.TRIAL)=='REVIEW' for op in ops)
    assert ops[-1].Name=='THREADMILL（铣螺纹）' and not ops[-1].AskPathExists()
    stations.confirm(t.part,t.nx,ops,info)


@pytest.mark.parametrize('fault',['wrong_tag','wrong_order','new_path','missing_skip','bad_cls','old_parent','old_id','trial_lost'])
def test_refuse_stale_evidence_or_undo_only_name_changes(monkeypatch,tmp_path,fault):
    t,before,ops,r=batch(monkeypatch,pending=(2,))
    if fault=='wrong_tag':r['incomplete_operations'][0]['tag']=0
    if fault=='wrong_order':r['prepared_plan']['frame_batch']['groups'][0]['name']=ops[0].Name
    if fault=='new_path':ops[2].AskPathExists=lambda:True
    if fault=='missing_skip':r['skipped_geometry_operations']=[]
    if fault=='old_parent':before[1].add(r['program_tag'])
    if fault=='old_id':
        t.setup.CAMOperationCollection[0].attributes[process.ID]=ops[1].Name
        t.start_state=t.state()
    if fault=='trial_lost':
        setter=ops[0].SetUserAttribute
        ops[0].SetUserAttribute=lambda k,*args:None if k==process.TRIAL else setter(k,*args)
    if fault=='bad_cls':
        original=t.setup.OutputClsf
        def mutate(vector,fmt,path,units):
            original(vector,fmt,path,units)
            if len(t.exports)>1:Path(path).write_bytes(b'CHANGED')
        t.setup.OutputClsf=mutate
    process.finish_legacy(t.part,t.nx,before,r,tmp_path,source=True)
    assert 'xc_display' not in r and r['xc_display_error'] and r['xc_display_review_required']
    assert t.undo==([5] if fault in ('bad_cls','trial_lost') else [])
    # A failed name transaction must not roll back the independent review flag.
    # No name, old operation, ID or group may be changed during recovery.
    expected=deepcopy(t.start_state)
    if fault!='old_parent':
        for op in ops[1 if fault=='trial_lost' else 0:]:
            expected[op.Tag][1][process.TRIAL]='REVIEW'
    assert t.state()==expected
    assert r['review_required'] is True


@pytest.mark.parametrize('committed',[True,False])
def test_partial_only_after_explicit_commit(monkeypatch,tmp_path,committed):
    t,before,ops,_=batch(monkeypatch,skip=False)
    result=dict(status='partial_unsupported',generation_committed=committed,ok=False,
                scope_complete=False,review_required=False,created=[dict(tag=o.Tag,name=o.Name) for o in ops],
                operations=[dict(name=o.Name,kind='PROFILE_FINISH') for o in ops])
    initial=deepcopy(result)
    process.finish_legacy(t.part,t.nx,before,result,tmp_path)
    if not committed:
        # The receipt claims no commit but the fixture retained the additions.
        assert result['xc_display_review_required']
        initial['review_required']=True
    assert {k:result[k] for k in initial}==initial
    if committed:
        assert result['xc_display']['scope_incomplete'] and result['xc_display']['review_required']
        assert all(process.attr(o,process.TRIAL)=='REVIEW' for o in ops)
    else:
        assert t.state()==t.start_state and not t.exports and 'xc_display' not in result


@pytest.mark.parametrize('fault',['tag','duplicate','group','old_missing','order'])
def test_uncertain_objects_not_written_and_task_blocks_post(monkeypatch,tmp_path,fault):
    t,before,ops,r=batch(monkeypatch)
    if fault=='tag':r['program_tag']+=1
    if fault=='duplicate':
        ops[1].Name=ops[0].Name
        r['prepared_plan']['operation_names'][1]=ops[0].Name
    if fault=='group':before[1].add(r['program_tag'])
    if fault=='old_missing':t.setup.CAMOperationCollection.pop(0)
    if fault=='order':r['prepared_plan']['operation_names'].reverse()
    snap=t.state()
    process.finish_legacy(t.part,t.nx,before,r,tmp_path,source=True)
    assert t.state()==snap and not t.undo and r['xc_display_review_required']
    state={'post_binding':{'old':True}}
    process.remember_legacy_error(state,t.part,before,r)
    assert 'post_binding' not in state
    state=json.loads(json.dumps(state))
    assert actions.legacy_review(state,t.part)==r['xc_display_error']
    ops[0].Name='changed'
    assert actions.legacy_review(state,t.part)
    t.setup.CAMOperationCollection=[]
    assert not actions.legacy_review(state,t.part)
    assert state['events'][0]['lifecycle_state']=='REVERTED'


def test_legacy_generator_created_evidence_must_be_unambiguous(monkeypatch,tmp_path):
    t,before,ops,_=batch(monkeypatch)
    created=[dict(tag=o.Tag,name=o.Name) for o in ops]
    r=dict(ok=True,status='generated',created=[created[0],*created])
    process.finish_legacy(t.part,t.nx,before,r,tmp_path)
    assert r['xc_display_error'] and t.state()==t.start_state
    assert 'xc_display_directory' not in r


def test_unknown_commit_never_assumes_ownership(monkeypatch,tmp_path):
    t,before,ops,_=batch(monkeypatch)
    result=dict(ok=False,status='failed_state_unknown',review_required=False)
    process.finish_legacy(t.part,t.nx,before,result,tmp_path)
    assert result['review_required'] and result['xc_display_error']
    assert t.start_state==t.state()
    assert auto._legacy_lines(result,'library','receipt')[0]==result['xc_display_error']
    assert '工程状态未确认' in auto._legacy_lines(result,'library','receipt')[1]
    kept=process.legacy_result(result,'status','ok')
    assert kept['xc_display_error']==result['xc_display_error'] and kept['xc_display_review_required']


def test_restoration_requires_same_session_and_complete_previous_tree(monkeypatch):
    t,before,ops,_=batch(monkeypatch)
    state={}
    process.legacy_exception(t.part,t.nx,before,state,ValueError('lost receipt'))
    assert t.state()==t.start_state
    assert 'lost receipt' in actions.legacy_review(state,t.part)
    t.setup.CAMOperationCollection=t.setup.CAMOperationCollection[:1]
    assert actions.legacy_review(state,t.part)  # added group still present
    t.setup.CAMGroupCollection=t.setup.CAMGroupCollection[:-1]
    t.part.Tag+=1
    assert actions.legacy_review(state,t.part)
    t.part.Tag-=1
    assert not actions.legacy_review(state,t.part)
    process.legacy_exception(t.part,t.nx,before,state,ValueError('no new objects'))
    assert len(state['events'])==1


@pytest.mark.parametrize('action',['post','native_post'])
def test_guard_is_checked_before_dispatching_nc(monkeypatch,tmp_path,action):
    t,before,ops,r=batch(monkeypatch)
    state=dict(events=[],preferred_provider='XCTOOL')
    process.legacy_exception(t.part,t.nx,before,state,RuntimeError('unexpected result'))
    monkeypatch.setattr(actions,'task_path',lambda *args:tmp_path/'task.json')
    monkeypatch.setattr(actions,'load_task',lambda path:state)
    with pytest.raises(ValueError,match='禁止输出 NC'):
        actions.dispatch(action,'XCTOOL','',live,None,t.nx,None,t.part)


def test_source_hook_persists_unconfirmed_result_and_puts_error_first(monkeypatch,tmp_path):
    t,before,ops,r=batch(monkeypatch)
    monkeypatch.setattr(process,'snapshot_ids',lambda part:before)
    r['program_tag']=0
    state={}
    ctrl=NS(generator=lambda part:r,attempted=True,result=r)
    dialog=NS(ready=True,directory=tmp_path,control=ctrl)
    live.bind_source_names(dialog,t.nx,state)
    ctrl.generator(t.part)
    assert state['events'][0]['result']['xc_display_error']==r['xc_display_error']
    ui=NS(result_status=lambda result:'原生生成返回成功')
    assert r['xc_display_error'] in live.receipt_rows(ui,dialog)[0]
    assert t.state()==t.start_state


def test_partial_status_is_translated():
    for status in ('partial_unsupported','generated_with_unsupported'):
        lines=auto._legacy_lines(dict(status=status),'library','receipt')
        assert '仍有未覆盖项' in lines[0] and status not in lines[0]


def test_unchanged_rollback_is_not_a_naming_failure(monkeypatch,tmp_path):
    t,_,_,_=batch(monkeypatch)
    r=dict(ok=False,status='failed',rolled_back=True)
    before=process.snapshot_ids(t.part)
    process.finish_legacy(t.part,t.nx,before,r,tmp_path)
    assert t.state()==t.start_state and 'xc_display_error' not in r


@pytest.mark.parametrize('malformed',[True,False])
def test_manual_callback_records_post_commit_failure_without_retry(monkeypatch,tmp_path,malformed):
    t,before,ops,_=batch(monkeypatch)
    state={}
    calls=[]
    result=dict(ok=True,status='generated',created=[dict(tag=o.Tag,name=o.Name) for o in ops])
    result['created'][0]['tag']=0
    collection=t.setup.CAMOperationCollection
    t.setup.CAMOperationCollection=collection[:1]
    t.setup.CAMGroupCollection.pop()
    def execute(action,text):
        assert process.snapshot_ids(t.part)==before
        calls.append(action)
        t.setup.CAMOperationCollection=collection
        t.setup.CAMGroupCollection.append(ops[0].parent)
        return 'bad receipt' if malformed else json.dumps(result)
    monkeypatch.setattr(auto,'setup_values',lambda *a:{})
    monkeypatch.setattr(auto,'resources',lambda *a:{})
    api=auto.BoundApi(NS(invoke=execute,ROOT=tmp_path),None,state,t.part,t.nx,{},{})
    if malformed:
        with pytest.raises(ValueError):api.invoke('execute','{}')
    else:
        receipt=json.loads(api.invoke('execute','{}'))
        assert receipt['xc_display_error'] and receipt['xc_display_review_required']
    assert calls==['execute'] and actions.legacy_review(state,t.part)
    assert t.state()==t.start_state


@pytest.mark.parametrize('pending',[(),(1,)])
def test_source_preview_and_publication_share_cross_type_reservations(monkeypatch,tmp_path,pending):
    t,before,ops,r=batch(monkeypatch,pending=pending,skip=False)
    manual=t.setup.CAMGroupCollection[1]
    manual.Name=' framefine（框精修） '
    old=t.setup.CAMOperationCollection[0]
    old.Name='op10_setup（工件装夹）'
    before[0][old.Tag]=old.Name
    baseline=t.state()
    plan=r['prepared_plan']
    proposed=live.source_preview(plan,[('模板',k+'；原表') for k in plan['operation_names']],t.part)
    assert proposed[0][0]=='OP10_SETUP_02（工件装夹）'
    assert proposed[2][0]=='FRAMEFINE_01（框精修）'
    process.finish_legacy(t.part,t.nx,before,r,tmp_path,source=True)
    info=r['xc_display']
    assert [op.Name for op in ops]==[label for label,text in proposed[1:]]
    assert info['stations'][0]['label']==proposed[0][0]
    assert all(t.state()[tag]==baseline[tag] for tag in before[1]|set(before[0]))
    stations.confirm(t.part,t.nx,ops,info)
