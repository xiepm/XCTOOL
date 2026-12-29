"""Synthetic checks for operation geometry readback. No NX session or external fixtures."""
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest
from jsonschema import Draft202012Validator, ValidationError

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'runtime/xc')]
import WorkbenchGouge as gouge
import WorkbenchVerification as verification


SCHEMA=json.loads((ROOT/'schemas/native_verification.schema.json').read_bytes())
COVERAGE_SCHEMA=SCHEMA['properties']['gouge']['properties']['operations']['items']['properties']['geometry_coverage']


def example_report():
    return json.loads((ROOT/'schemas/native_verification.example.json').read_bytes())


def test_schema_accepts_example_and_legacy_without_coverage():
    Draft202012Validator.check_schema(SCHEMA)
    validator=Draft202012Validator(SCHEMA)
    report=example_report()
    validator.validate(report)
    del report['gouge']['operations'][0]['geometry_coverage']
    validator.validate(report)


@pytest.mark.parametrize('field,value',[
    ('status','PASS'), ('holder_check_observed',1), ('tool_tag',0),
    ('holder_sections',-1), ('check_body_tags',[1,1]), ('geometry_parent_tag',False),
    ('parent_check_body_tags',[0]), ('review_reasons',[]),
    ('review_reasons',['UNRECOGNIZED']), ('production_release',True)])
def test_schema_rejects_invalid_coverage(field,value):
    report=example_report()
    report['gouge']['operations'][0]['geometry_coverage'][field]=value
    with pytest.raises(ValidationError):
        Draft202012Validator(SCHEMA).validate(report)


def raw_check(name='MILL',tag=1):
    return dict(name=name,tag=tag,status='OBSERVED',native_status='Checked',completed=True,
                gouges=0,holder_collisions=0,points=[],holder_points=[],
                check_scope=dict(holder_requested=True,parametric_tool=True,user_stock=False,stock_mm=0.),
                diagnostics=dict(status='OBSERVED_NO_DIAGNOSTIC',execution_observed=True,codes=[],
                                 log_sha256='c'*64))


def section(index,d,upper,length):
    return dict(index=index,lower_diameter_mm=d,upper_diameter_mm=upper,length_mm=length,
                corner_radius_mm=0.)


def example(box=(0,5,9,1,7,10), *, frame='0,0,0,1,0,0,0,1,0',
            start='-10,0,0', end='10,0,0', command='RAPID', data='MILL,2,0,9,0,0'):
    # No GOTO endpoint touches the guard. Travel between the two must be checked.
    raw = ('TOOL PATH/MILL,TOOL,T\nTLDATA/'+data+'\nMSYS/'+frame+'\n$$ centerline data\n'
           'LOAD/TOOL,1,ADJUST,1\nGOTO/'+start+',0,0,1\n'+command+'\nGOTO/'+end+'\nEND-OF-PATH\n').encode()
    digest = hashlib.sha256(raw).hexdigest()
    replay = dict(source='MILL',parents=['A','B','T','G'],motions=2,
                  parent_readback=[[],[],['T',12,'T',12],['G',13,'G',13]],
                  verified=True,passed=True,matched=True,production_release=False,
                  original_clsf=digest,source_sha256=digest,after_sha256=digest,path_unchanged=True,
                  part_tags=[21],guard_tags=[22],gouge=raw_check('QC_MILL',101))
    holder = dict(offset_mm=1,sections=[section(0,4,8,4),section(1,10,10,4)])
    tool = dict(name='T',tag=12,source_id='s',
                parameters=dict(TlDiameterBuilder=2,TlHeightBuilder=9,TlFluteLnBuilder=3,TlCor1RadBuilder=0,
                                TlNumberBuilder=1,TlAdjRegBuilder=1,TlShankDiaBuilder=4),
                assembly=dict(holder=holder,shank=None,straight_shank_diameter_mm=4,
                              native_verified=True,builder_readback_matches=True,
                              ok=True,plan_sha256='a'*64))
    return dict(units='mm',tool=tool,clsf_bytes=raw,replay=replay,guard_bounds={22:list(box)},
                required_clearance_mm=1,clearance_reference='synthetic requirement')


def operation():
    part=NS(FullPath='SYNTHETIC.prt',PartUnits='mm',Bodies=[NS(Tag=t,IsSolidBody=True) for t in (21,22)])
    parents={'t':NS(Name='T',Tag=12),'g':NS(Name='G',Tag=13)}
    op=NS(Name='MILL',Tag=1,GetParent=parents.get,OwningPart=part,GetStatus=lambda:'Complete',
          GetToolpathLength=lambda:20.,GetToolpathCuttingLength=lambda:18.,AskPathExists=lambda:True)
    box=NS(AskBoundingBox=lambda tag:[0,5,9,1,7,10])
    nx=NS(CAM=NS(CAMSetup=NS(View=NS(MachineTool='t',Geometry='g'))),BasePart=NS(Units=NS(Millimeters='mm')),
          UF=NS(UFSession=NS(GetUFSession=lambda:NS(ModlGeneral=box))))
    return op,nx


class Body(NS):
    IsSolidBody=True
    IsOccurrence=False
    IsBlanked=True


class Tool(NS):
    pass


def geometry(objects):
    group=NS(CustomStock=False,CustomPartOffset=False,GetItems=lambda:objects)
    return NS(GeometryList=NS(GetContents=lambda:[group]))


@pytest.fixture
def scene(monkeypatch,tmp_path):
    op,nx=operation()
    part=op.OwningPart
    part.Tag=123
    nx.CAM.Tool,nx.Body=Tool,Body
    tool=Tool(Name='T',Tag=12,OwningPart=part)
    work=Body(Name='work',Tag=21,OwningPart=part)
    guard=Body(Name='jaw',Tag=22,OwningPart=part)
    part.Bodies=[work,guard]
    parent=op.GetParent('g')
    parent.OwningPart=part
    op.GetParent={'t':tool,'g':parent}.get
    def new_op(tag):
        return NS(**dict(vars(op),Tag=tag,
            section=NS(NumberOfSections=1,TlHolderOffsetBuilder=NS(Value=1.,InheritanceStatus=False),
                       GetSection=lambda i:i,GetAllParameters=lambda i:(12.,5.,0.,12.,0.)),
            checks=geometry([guard]),work=geometry([work])))
    state=NS(op=new_op(1),part=part,guard=guard,work=work,tool=tool,parent=parent,open=[],calls=[],history=[],
             during=lambda op,row:None)
    state.ops=[state.op]
    def builder(kind,**attrs):
        assert not state.open
        state.open.append(kind)
        state.history.append(kind)
        def destroy():
            assert state.open.pop()==kind
        return NS(**attrs,Destroy=destroy)
    def group_builder(obj):
        if obj is parent:
            return builder('parent',CheckGeometry=parent.checks,PartGeometry=geometry([work]))
        assert obj is tool
        return builder('holder',HolderSectionBuilder=state.op.section)
    setup=part.CAMSetup=NS(Tag=7,CAMGroupCollection=NS(CreateNcgroupBuilder=group_builder),
        CAMOperationCollection=NS(CreateBuilder=lambda obj:builder('operation',CheckGeometry=obj.checks,
                                                                 PartGeometry=obj.work)))
    def check(native_setup,obj,native_nx,*,holder):
        assert holder is True and not state.open and native_setup is setup and native_nx is nx
        state.calls.append(obj.Tag)
        row=raw_check(obj.Name,obj.Tag)
        state.during(obj,row)
        return row
    def run(evidence=None):
        report=verification.run(part,setup,iter(state.ops),nx,fixture_checks=evidence)
        assert not state.open and report['production_release'] is False
        Draft202012Validator(SCHEMA).validate(json.loads(json.dumps(report,allow_nan=False)))
        state.rows=report['gouge']['operations']
        state.coverage=[row['geometry_coverage'] for row in state.rows]
        state.lines=verification.lines(report)
        return report
    state.run,state.new_op,state.setup,state.nx=run,new_op,setup,nx
    state.adapter=gouge.checked_operation
    monkeypatch.setattr(gouge,'checked_operation',check)
    monkeypatch.setattr(verification,'BRIDGE',tmp_path)
    return state


def test_zero_counts_missing_both_are_explicit_with_no_machine_bridge(scene):
    scene.op.section=NS(NumberOfSections=0)
    scene.op.checks=geometry([])
    report=scene.run()
    assert dict(report,time=0)==example_report()
    assert set(verification._COVERAGE_REASONS)==set(COVERAGE_SCHEMA['properties']['review_reasons']['items']['enum'])
    assert report['gouge']['holder_coverage']=='MISSING_GEOMETRY'
    assert report['gouge']['status']=='CHECKED_NO_GOUGES' and scene.rows[0]['holder_collisions']==0
    assert report['fixture_envelope_status']=='REVIEW_REQUIRED'
    assert report['machine_collision']['status']=='BLOCKED'
    assert any('MILL [Tag 1]' in s and '刀柄截面为空' in s and '未直接选择夹具检查体' in s for s in scene.lines)
    assert scene.calls==[1] and scene.history==['holder','operation']*2


def test_same_name_hidden_body_and_virtual_reference_are_per_operation(scene):
    other=scene.new_op(2)
    plate=Body(Name='XC_TEMP_DIRECTION_CHECK',Tag=23,OwningPart=scene.part)
    other.checks=geometry([plate])
    third=scene.new_op(3)
    third.checks=geometry([plate,scene.guard])
    scene.ops.extend([other,third])
    report=scene.run()
    assert scene.calls==[1,2,3]
    assert [x['check_body_tags'] for x in scene.coverage]==[[22],[23],[22,23]]
    assert [x['review_reasons'] for x in scene.coverage]==[
        ['PHYSICAL_FIXTURE_UNVERIFIED'],['REFERENCE_ONLY'],['PHYSICAL_FIXTURE_UNVERIFIED']]
    assert all(x['holder_sections']==1 and x['tool_tag']==12 and x['holder_check_observed'] for x in scene.coverage)
    assert all(r['fixture_envelope']['reasons']==['MISSING_FIXTURE_EVIDENCE'] for r in scene.rows)
    assert all(t['status']=='REVIEW_REQUIRED' for t in report['fixture_transitions'])
    assert any('MILL [Tag 2]' in s and '虚拟参考支承' in s for s in scene.lines)
    assert any('MILL [Tag 1]' in s and '刀柄回读 1 段' in s for s in scene.lines)


@pytest.mark.parametrize('case',['group','plate','empty','retag','replace','unsupported'])
def test_parent_is_not_direct_or_independent_replay_evidence(scene,case):
    scene.op.checks=None if case=='unsupported' else geometry([])
    scene.parent.checks=geometry([] if case=='empty' else [scene.guard])
    if case=='plate':scene.guard.Name='XC_VIRTUAL_TEST_PLATE'
    if case=='retag':scene.during=lambda op,row:setattr(scene.parent,'Tag',14)
    if case=='replace':scene.during=lambda op,row:setattr(scene.guard,'Tag',29)
    result=scene.run()
    row,=scene.coverage
    assert scene.history==['holder','operation','parent']*2
    assert scene.calls==[1] and result['fixture_envelope_status']=='REVIEW_REQUIRED'
    assert row['geometry_parent_tag']==(None if case=='retag' else 13)
    assert row['check_body_tags']==(None if case in ('unsupported','retag') else [])
    assert row['parent_check_body_tags']==(None if case in ('retag','replace') else [] if case=='empty' else [22])
    assert {'group':'PARENT_CHECK_ONLY','plate':'PARENT_REFERENCE_ONLY','empty':'CHECK_GEOMETRY_MISSING',
            'retag':'PARENT_CHECK_CHANGED','replace':'PARENT_CHECK_CHANGED',
            'unsupported':'NO_DIRECT_CHECK_GEOMETRY'}[case] in row['review_reasons']


@pytest.mark.parametrize('failure',['unsupported','alias','duplicate','occurrence','foreign','offset','face'])
def test_unresolved_selection_cannot_supply_fixture_scope(scene,failure):
    if failure=='unsupported':scene.op.checks=NS()
    if failure=='alias':scene.op.checks=geometry([scene.work])
    if failure=='duplicate':scene.op.checks=geometry([scene.guard]*2)
    if failure=='occurrence':scene.guard.IsOccurrence=True
    if failure=='foreign':scene.guard.OwningPart=NS(Tag=999)
    if failure=='offset':scene.op.checks.GeometryList.GetContents()[0].CustomStock=True
    if failure=='face':scene.op.checks=geometry([NS(Tag=101)])
    scene.run()
    row,=scene.coverage
    assert row['holder_sections']==1 and row['check_body_tags'] is None
    assert row['review_reasons']==['CHECK_GEOMETRY_UNREADABLE']
    assert scene.calls==[1] and scene.history==['holder','operation']*2


@pytest.mark.parametrize('failure',['no_builder','inherited','nan','negative','partial','boolean','unsupported'])
def test_unreadable_holder_preserves_check_bodies_and_execution(scene,failure):
    section=scene.op.section
    if failure=='no_builder':scene.setup.CAMGroupCollection=None
    if failure=='inherited':section.TlHolderOffsetBuilder.InheritanceStatus=True
    if failure=='nan':section.GetAllParameters=lambda i:(12.,float('nan'),0.,12.,0.)
    if failure=='negative':section.GetAllParameters=lambda i:(12.,-5.,0.,12.,0.)
    if failure=='partial':section.GetAllParameters=lambda i:(12.,5.)
    if failure=='boolean':section.NumberOfSections=True
    if failure=='unsupported':scene.op.section=None
    assert scene.run()['gouge']['holder_coverage']=='UNKNOWN'
    row,=scene.coverage
    assert row['tool_tag']==12 and row['holder_sections'] is None and row['check_body_tags']==[22]
    assert row['holder_check_observed'] and 'HOLDER_GEOMETRY_UNREADABLE' in row['review_reasons']


@pytest.mark.parametrize('mutation,reason',[
    ('absent','TOOL_PARENT_UNREADABLE'),('retag','TOOL_PARENT_CHANGED'),
    ('shape','HOLDER_GEOMETRY_CHANGED'),('body','CHECK_GEOMETRY_CHANGED'),
    ('rename','CHECK_GEOMETRY_CHANGED')])
def test_partial_or_changed_snapshots_cannot_be_combined(scene,mutation,reason):
    def mutate(op,row):
        if mutation=='absent':op.GetParent=lambda view:None
        if mutation=='retag':scene.tool.Tag=222
        if mutation=='shape':op.section.GetAllParameters=lambda i:(12.,6.,0.,12.,0.)
        if mutation=='body':scene.guard.Tag=222
        if mutation=='rename':scene.guard.Name='XC_VIRTUAL_TEST_PLATE'
    scene.during=mutate
    scene.run()
    row,=scene.coverage
    assert reason in row['review_reasons']
    if mutation in ('body','rename'):assert row['check_body_tags'] is None
    else:assert row['holder_sections'] is None


def test_failed_skipped_unrequested_and_incomplete_log_keep_own_record(scene):
    scene.ops.extend(scene.new_op(i) for i in range(2,6))
    scene.ops[0].AskPathExists=lambda:False
    def mutate(op,row):
        if op.Tag==2:raise RuntimeError('check failed')
        if op.Tag==3:row['check_scope']['holder_requested']=False
        if op.Tag==4:row['diagnostics']['codes']=['INCOMPLETE_LOG_INTERVAL']
    scene.during=mutate
    report=scene.run()
    assert report['gouge']['status']=='ERROR' and report['gouge']['holder_check_requested']
    assert scene.calls==[2,3,4,5] and [r['tag'] for r in scene.rows]==[1,2,3,4,5]
    assert scene.rows[0]['status']=='SKIPPED_INVALID_PATH' and scene.rows[1]['error']=='check failed'
    assert [x['holder_check_observed'] for x in scene.coverage]==[False,False,False,False,True]
    assert 'HOLDER_NOT_REQUESTED' in scene.coverage[2]['review_reasons']
    assert 'HOLDER_CHECK_UNOBSERVED' in scene.coverage[3]['review_reasons']


@pytest.mark.parametrize('broken',[True,False])
def test_bridge_cannot_override_native_zero_sections(scene,monkeypatch,broken):
    scene.op.section.NumberOfSections=0
    (verification.BRIDGE/'nx_remote_ops.py').touch()
    def ready(args):
        if broken:raise RuntimeError('simulation unavailable')
        return dict(ready=True,blockers=[])
    monkeypatch.setitem(sys.modules,'nx_remote_ops',NS(_machine_simulation_readiness=ready))
    monkeypatch.setattr(sys,'path',list(sys.path))
    report=scene.run()
    assert report['gouge']['holder_coverage']=='MISSING_GEOMETRY'
    assert report['machine_collision']['status']==('ERROR' if broken else 'NOT_RUN')


def test_separate_envelope_other_guard_and_native_collision_both_retained(scene):
    scene.op.checks=geometry([Body(Name='jaw',Tag=88,OwningPart=scene.part)])
    scene.during=lambda op,row:row.update(holder_collisions=1,native_status='Gouges')
    report=scene.run({1:example()})
    assert 'ENVELOPE_BINDING_MISMATCH' in scene.coverage[0]['review_reasons']
    assert report['gouge']['status']=='ISSUES' and scene.rows[0]['holder_collisions']==1
    assert scene.rows[0]['fixture_envelope']['guards'][0]['tag']==22
    assert scene.coverage[0]['check_body_tags']==[88]


@pytest.mark.parametrize('count,expected',[(1,'DEFINED_GEOMETRY_ONLY'),(None,'UNKNOWN')])
def test_ready_machine_does_not_supply_an_unreadable_profile(scene,monkeypatch,count,expected):
    scene.op.section.NumberOfSections=count
    (verification.BRIDGE/'nx_remote_ops.py').touch()
    monkeypatch.setitem(sys.modules,'nx_remote_ops',NS(_machine_simulation_readiness=lambda args:
                                                        dict(ready=True,blockers=[])))
    monkeypatch.setattr(sys,'path',list(sys.path))
    report=scene.run()
    assert report['gouge']['holder_coverage']==expected
    assert report['machine_collision']['status']=='NOT_RUN'


@pytest.mark.parametrize('logged',[True,False])
def test_workbench_adapter_real_log_parser_no_extra_check(scene,tmp_path,monkeypatch,logged):
    monkeypatch.setattr(gouge,'checked_operation',scene.adapter)
    path=tmp_path/'mock.log'
    path.write_bytes(b'Operation MILL gouge check timings\n')
    def write(line):
        with path.open('ab') as stream:stream.write((line+'\n').encode())
    session=NS(LogFile=NS(FileName=str(path),WriteLine=write))
    scene.nx.Session=NS(GetSession=lambda:session)
    def native_check(ops,holder,parametric,user_stock,stock):
        assert not scene.open and ops==[scene.op] and (holder,parametric,user_stock,stock)==(True,True,True,0.)
        scene.calls.append('check')
        if logged:write('Operation MILL gouge check timings')
    scene.setup.GougeCheck=native_check
    scene.op.GougeCheckStatus=True
    scene.op.GougeCheckResults=NS(GougeCheckStatus='Checked',NumberGouges=0,NumberHolderCollisions=0,
        GetGougePoints=lambda:[],GetHolderCollisionPoints=lambda:[],Dispose=lambda:scene.calls.append('dispose'))
    report=scene.run()
    assert scene.calls==['check','dispose'] and scene.history==['holder','operation']*2
    assert scene.rows[0]['diagnostics']['execution_observed'] is logged
    assert scene.coverage[0]['holder_check_observed'] is logged
    assert scene.coverage[0]['holder_sections']==1 and scene.coverage[0]['check_body_tags']==[22]
    assert report['gouge']['status']==('CHECKED_NO_GOUGES' if logged else 'INCOMPLETE')
    assert report['fixture_envelope_status']=='REVIEW_REQUIRED'


def test_legacy_receipts_and_empty_selection_of_operations(scene):
    scene.ops=[]
    result=scene.run()
    assert scene.rows==scene.calls==scene.history==[] and result['gouge']['status']=='NOT_RUN'
    scene.ops=[scene.op]
    result=scene.run()
    del scene.rows[0]['geometry_coverage']
    assert any('零计数不作为通过' in s for s in verification.lines(result))
