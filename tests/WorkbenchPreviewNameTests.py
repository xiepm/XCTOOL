from types import SimpleNamespace as NS
from copy import deepcopy
import json
import hashlib
import pytest

from WorkbenchPreflightTests import example
from WorkbenchStationsTests import sample, Node
import WorkbenchPreflight as pf
import WorkbenchProcess as process
import WorkbenchCurrent as current
import WorkbenchFixedReport as fixed
import WorkbenchLive as live
import WorkbenchLabels as labels
import WorkbenchIndexed as ix


def test_repeated_program_names_reserve_existing_objects():
    t,root,front,back,ops=sample()
    another=Node(t,'XC_PROGRAM（加工程序）',t.root)
    existing=Node(t,'OP10_FRONT（正面装夹）',another)
    occupied={existing.Tag,another.Tag}
    import WorkbenchStations as stations
    t.setup.CAMGroupCollection=list(t.nodes.values())
    t.setup.CAMOperationCollection=[]
    preview=stations.PreviewNames(t.part)
    d=stations.publish(t.part,t.nx,t.uf,ops,occupied)
    assert d['program']['label']==preview.program()=='XC_PROGRAM_02（加工程序）'
    assert d['stations'][0]['label']==preview.station(1,(0,0,1))=='OP10_FRONT_02（正面装夹）'
    assert d['stations'][1]['label']==preview.station(2,(0,0,-1))=='OP20_BACK（反面装夹）'
    assert preview.station(1,(0,0,1))=='OP10_FRONT_02（正面装夹）'
    assert another.Name=='XC_PROGRAM（加工程序）' and existing.Name=='OP10_FRONT（正面装夹）'


def test_preview_respects_physical_order_and_conditional_labels():
    r,job=example()
    original=deepcopy(job)
    preview={}
    pre=pf.candidate_check(None,r,job,[],preview=preview)
    rows=pf.candidate_rows(preview,pre,['TOPROUGH（正面开粗）'])
    front=rows[ix.Z]
    assert front[0][0]=='TOPROUGH_01（正面开粗）'
    assert '按余量决定' in front[-1][1]
    assert 'BACKROUGH（反面开粗）' in dict(rows[ix.BACK])
    assert original==job
    preview[ix.Z].pop()
    with pytest.raises(ValueError):pf.candidate_rows(preview,pre)


def test_mixed_channel_regions_in_preview_equal_report():
    job=dict(strategy='channel',top=[],rear=ix.BACK,side=(1,0,0),large=[],shell=[],holes=[])
    for key,axis in [('SRC_FRONT',ix.Z),('SRC_SIDE',job['side']),('SRC_BACK',ix.BACK)]:
        label=labels.operation(key,dict(region=ix.CHANNEL_REGIONS[key]),{})
        assert label in dict(ix.preview(job,axis))


def test_revisited_axis_has_independent_names_and_no_lookup_fallback():
    axes=[ix.Z,ix.BACK,ix.Z]
    keys=pf.frame_keys(axes)
    names=['SRC_DR_001_1','SRC_DR_002_1','SRC_DR_003_1']
    records=[dict(name=n,kind='drill',subtype='DRILLING') for n in names]
    preview={key:[(n,dict(stage=dict(subtype='DRILLING')))] for key,n in zip(keys,names)}
    pre=pf.check(records)
    expanded=pf.candidate_rows(preview,pre)
    assert list(preview)==list(expanded)==keys and keys[1]==ix.BACK
    for pos,axis in enumerate(axes):
        (label,text),=pf.frame_rows(expanded,pos,list(axis))
        assert label=='DRILL_%02d（钻孔）'%(pos+1)
        assert text.startswith(names[pos])
    with pytest.raises(ValueError):pf.frame_rows(expanded,1,ix.Z)
    with pytest.raises(ValueError):pf.frame_rows(expanded,-1,ix.Z)
    with pytest.raises(ValueError):pf.frame_rows(dict(reversed(expanded.items())),0,ix.Z)
    preview[keys[-1]]+=preview[keys[0]]
    with pytest.raises(ValueError):pf.candidate_rows(preview,pre)


def test_source_preview_keeps_ids_without_counting_an_omission():
    ops=[dict(name='XC_1_HO00%d'%i,process_type=12,source_geometry_rejected=i==2) for i in [1,2,3]]
    plan=dict(shape_batch=dict(operations=[]),frame_batch=dict(groups=[]),hole_batch=dict(operations=ops))
    rows=[('孔 / 原模板',x['name']+'；刀具 D') for x in ops]
    result=live.source_preview(plan,rows)
    assert result[0][0]=='OP10_SETUP（工件装夹）'
    assert result[1][0]=='DRILL_01（钻孔）' and result[3][0]=='DRILL_02（钻孔）'
    assert '略过' in result[2][0] and 'HO002' in result[2][1]
    with pytest.raises(ValueError):live.source_preview(plan,rows[::-1])


def test_live_uses_one_post_commit_hook(monkeypatch):
    observed=[]
    monkeypatch.setattr(process,'snapshot_ids',lambda part:part)
    monkeypatch.setattr(process,'finish_legacy',lambda *a,**b:observed.append((a,b)))
    original=dict(ok=True)
    d=NS(ready=True,directory='test',control=NS(generator=lambda p:original))
    for _ in range(2):live.bind_source_names(d,'NX')
    assert d.control.generator(23) is original
    assert observed==[((23,'NX',23,original,'test'),{'source':True})]


def test_no_mutation_of_evidence_when_presenting_time():
    c={'steps':[dict(name='REST_MARK',nx_minutes=10.,axis='Z'),dict(name='FINISH_FRONT',nx_minutes=2.,axis='Z')]}
    info=dict(fixed_axis=c,micro_trials=['test'],stations=[dict(label='OP10_FRONT（正面装夹）',operations=['REST_MARK'])],
              labels={'REST_MARK':'ENGRAVE（浅槽刻字）'})
    rows=fixed.display(c,info)['steps']
    assert 'ENGRAVE' in rows[0]['name'] and 'OP10' in rows[0]['axis']
    assert '0.20 小时' in process.micro_time(info)
    assert '83.33%' in process.micro_time(info)
    assert c['steps'][0]['name']=='REST_MARK'
    c['steps'][0]['nx_minutes']=None
    assert '未读全' in process.micro_time(info)


def test_raw_alert_remains_after_local_validation():
    info=dict(simulation_clear=True,checks=[
        dict(offset_mm=.18,stock=2,missing=13,boundary_or_nonmanifold_edges=0),
        dict(offset_mm=.06,stock=3,missing=10,boundary_or_nonmanifold_edges=0)])
    assert '待核' in fixed.verdict(info)
    info.update(edge_validated=True)
    assert '保留原始偏差' in fixed.verdict(info)
    assert '2 / 13 / 0' in fixed.stock_notice(info) and '3 / 10 / 0' in fixed.stock_notice(info)
    info['checks'][0]['boundary_or_nonmanifold_edges']=1
    assert '待核' in fixed.verdict(info)
    info['simulation_clear']=False
    assert '待复核'==fixed.verdict(info)


def test_inspection_refuses_changed_evidence(tmp_path):
    folder=tmp_path/'reports'/'Current'/'XC_t'
    folder.mkdir(parents=True)
    result={}
    for key,f in [('report_sha256','report.html'),('preflight_sha256','preflight.json'),
                  ('comparison_sha256','preflight_comparison.json'),('parameters_sha256','parameters.json')]:
        (folder/f).write_bytes(b'{}')
        result[key]=hashlib.sha256(b'{}').hexdigest()
    event=dict(xc_last_execution=dict(mode='current_part',directory=str(folder),result=result))
    assert current.report_file(event,tmp_path)==folder/'report.html'
    (folder/'preflight.json').write_bytes(b'{ }')
    with pytest.raises(ValueError):current.report_file(event,tmp_path)
    with pytest.raises(ValueError):process.compare_schedule(folder,dict(preflight_sha256=result['preflight_sha256']),{}, {})


@pytest.mark.parametrize('foreign', ['operation', 'group'])
def test_cross_type_collisions_reconciled_against_live_program(foreign):
    import WorkbenchStations as stations
    tree,root,front,back,ops=sample()
    user=tree.root.GetMembers()[0]
    old=Node(tree,' toprough（正面开粗） ',user)
    held=Node(tree,' op10_front（正面装夹） ',user)
    extra=Node(tree,'XC_PROGRAM（加工程序）',user)
    tree.setup.CAMOperationCollection=[held,extra]
    tree.setup.CAMGroupCollection=[tree.root,user,old]
    protected={g.Tag for g in tree.setup.CAMGroupCollection}
    preview=stations.PreviewNames(tree.part)
    keys=[o.Name for o in ops]
    predicted=preview.legacy_operations([dict(name=k) for k in keys])
    before=tree.state()
    tree.setup.CAMOperationCollection.extend(reversed(ops))
    tree.setup.CAMGroupCollection.extend([root,front,back])
    reserved=stations.operation_reservations(tree.setup,[held.Name,extra.Name],protected)
    mapping=process.titles(keys,{}, {},reserved)
    assert predicted==mapping and mapping['SRC_FRONT']=='TOPROUGH_01（正面开粗）'
    info=stations.publish(tree.part,tree.nx,tree.uf,ops,protected,new_labels=mapping.values())
    assert info['program']['label']==preview.program()=='XC_PROGRAM_02（加工程序）'
    assert info['stations'][0]['label']==preview.station(1,(0,0,1))=='OP10_FRONT_02（正面装夹）'
    info.update(operations=keys,labels=mapping)
    for op in ops:
        op.attributes[process.ID]=op.Name
        op.Name=mapping[op.Name]
    stations.confirm(tree.part,tree.nx,list(reversed(ops)),deepcopy(info))
    assert all(tree.state()[n.Tag]==before[n.Tag] for n in [old,held,extra,user])
    # After a save/reopen, foreign objects may have been renamed by the user.
    if foreign=='operation':held.Name=front.Name
    else:old.Name=ops[-1].Name
    snapshot=tree.state()
    with pytest.raises(ValueError,match='名称冲突'):
        stations.confirm(tree.part,tree.nx,ops,info)
    import WorkbenchDatum as datum
    with pytest.raises(ValueError,match='名称冲突'):
        datum._check_recalculation(tree.part,tree.nx,ops,dict(info=info,entries={}))
    assert snapshot==tree.state()
