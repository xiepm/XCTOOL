"""Coverage for remounts, old entry points and the naming boundary."""
from types import SimpleNamespace as NS
import pytest
from WorkbenchStationsTests import Tree,Node,BACK
import WorkbenchStations as groups
import WorkbenchProcess as process
import WorkbenchMultiside as multi
import api_entry as api


def test_retarget_empty_slot():
    t=Tree()
    ctx=t.start()
    g=groups.select(ctx,t.nx,BACK,1)
    op=Node(t,'Back',g)
    data=t.publish([op])
    assert data['stations']==[dict(id='OP10_BACK',ordinal=1,support=BACK,
        label='OP10_BACK（反面装夹）',operations=['Back'])]
    groups.confirm(t.part,t.nx,[op],data)


def test_top_level_order_and_manual_protection():
    t=Tree()
    a,b=[Node(t,k,t.root) for k in ('P','Q')]
    ops=[Node(t,'a',a),Node(t,'b',b)]
    initial=t.state()
    with pytest.raises(ValueError):groups.publish(t.part,t.nx,t.uf,ops,[b.Tag])
    assert t.state()==initial
    info=t.publish(ops)
    groups.confirm(t.part,t.nx,ops,info)
    t.root.members.reverse()
    with pytest.raises(ValueError):groups.confirm(t.part,t.nx,ops,info)


@pytest.mark.parametrize('source',[True,False])
def test_completed_legacy_batch_order(source):
    t=Tree()
    manual=Node(t,'EXISTING',t.root)
    old=Node(t,'OLD_OP',manual)
    t.setup.CAMGroupCollection=[t.root,manual]
    t.setup.CAMOperationCollection=[old]
    before=process.snapshot_ids(t.part)
    group=Node(t,'XC_1_PROGRAM',t.root)
    ops=[Node(t,key,group) for key in ('XC_1_HO001','XC_1_HO002')]
    t.setup.CAMOperationCollection.extend(reversed(ops))
    result=dict(program_tag=group.Tag,created=[dict(name=o.Name,tag=o.Tag)for o in ops],
        prepared_plan=dict(operation_names=[o.Name for o in ops]))
    assert process.legacy_order(t.part,t.nx,before,result,source)==ops
    result['created'].pop()
    result['prepared_plan']['operation_names'].reverse()
    with pytest.raises(ValueError):process.legacy_order(t.part,t.nx,before,result,source)


def test_old_prefix_resolves_and_rejects_duplicate_ids():
    t=Tree()
    op=Node(t,'DRILL（钻孔）',t.root)
    op.attributes[process.ID]='XC_TEST_001'
    assert api._operation_names([op],None,'XC_TEST')==[op.Name]
    assert api._operation_names([op],['XC_TEST_001'],'')==[op.Name]
    assert api._operation_names([op],[op.Name],'')==[op.Name]
    with pytest.raises(ValueError):api._operation_names([op,op],None,'XC_TEST')
    with pytest.raises(ValueError):api._operation_names([op],[op.Name,'XC_TEST_001'],'')


def test_single_bore_matches_spot_and_drill_without_hiding_axis_conflict():
    row=dict(feature_id='H1',kind='through_bore',face_tags=[1])
    seg=dict(face_tag=1,axis=[1,0,0])
    sequence=[(row,{},None,seg),(row,{},None,seg)]
    assert len(multi.through_segments(sequence))==1
    with pytest.raises(ValueError):
        multi.through_segments(sequence+[(row,{},None,dict(seg,axis=[-1,0,0]))])
