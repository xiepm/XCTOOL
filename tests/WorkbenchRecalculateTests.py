"""Receipt-bound recalculation of bilingual operations. No NX session required."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as Obj

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'runtime'/'xc'),str(ROOT/'runtime'/'p08')]
import WorkbenchActions as actions
import WorkbenchDatum as datum
import WorkbenchLive as live
import WorkbenchPreflightComparison as comparison
import WorkbenchProcess as process
import xc_setup_binding as binding


class Entity:
    def __init__(self,tag,name,parent=None,**attr):
        self.Tag,self.Name,self.parent,self.attr=tag,name,parent,attr
        self.members=[]
        if parent:parent.members.append(self)

    def GetParent(self,*args):return self.parent
    def GetMembers(self):return self.members
    def HasUserAttribute(self,key,*args):return key in self.attr
    def GetStringUserAttribute(self,key,index):return self.attr[key]
    def SetUserAttribute(self,key,index,value,option):self.attr[key]=value
    def GetStringAttribute(self,key):return self.attr[key]


class OrientGeometry(Entity):pass
class FeatureGeometry(Entity):pass


class Groups(list):
    def CreateMillToolBuilder(self,cutter):
        return Obj(TlNumberBuilder=Obj(Value=1),TlDiameterBuilder=Obj(Value=cutter.d),Destroy=lambda:None)


def save(folder,name,obj):
    data=obj if isinstance(obj,bytes) else json.dumps(obj).encode()
    (folder/name).write_bytes(data)
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def rig(monkeypatch,tmp_path):
    folder=tmp_path/'reports'/'Current'/'XC_synthetic'
    folder.mkdir(parents=True)
    body=dict(tag=21,bounds=[0,0,0,20,10,3],faces=[
        [23,22,[0,0,3],[0,0,1],[0,0,3,20,10,3],0,0,1],
        [24,22,[0,0,0],[0,0,1],[0,0,0,20,10,0],0,0,-1]])
    source=dict(contract='xc.nx_setup.v1',body=body,mcs_name='MCS_MAIN',workpiece_name='WORKPIECE',
                mcs_origin=[0,0,3],fixture_offset=0,clearance=dict(origin=[0,0,13],normal=[0,0,1]),
                blank=dict(kind='auto_block',bounds=[0,0,0,20,10,4]))
    plan=dict(config={'cut_feed':100.},workbench_binding=dict(setup=dict(setup_binding=source)),
              process_lookup=dict(context={}))
    save(folder,'plan.json',plan)
    names=['SRC_FRONT','SRC_DR_001_1','REST_TOP']
    labels=dict(zip(names,['FACE（端面）','DRILL（钻孔）','REST（清根）']))
    def cls(lines):return ''.join('TOOL PATH/'+k+',TOOL,1\nGOTO/0,0,0\n' for k in lines).encode()
    raw,named=cls(names),cls(labels.values())
    steps=[dict(name=k,tool='source:123',native_builder='MillBuilder',length=11.) for k in names]
    records=[dict(name=k,tool_id='source:123',tool='D4',builder='MillBuilder',rpm=1000.,feed=100.) for k in names]
    assessment=dict(errors=[],review=['试算'])
    native=[dict(id=105,type=10,inherited=True,value='mill_contour'),dict(id=59,type=9,inherited=True,value=82),
            dict(id=1062,type=15,inherited=False,value=[2,[102,0]]),dict(id=7431,type=3,inherited=False,value=100)]
    rows=[dict(id=k,label=labels[k],record=r,assessment=assessment,native=native) for k,r in zip(names,records)]
    audit=dict(part='SAMPLE',operations=rows,summary=dict(count=3,errors=0),production_release=False)
    pre=dict(items=[dict(record=r,assessment=assessment) for r in records],summary=dict(count=3,errors=0),
             allowed=True,errors=[],production_release=False,simulation_only=True)
    comp=comparison.compare(pre,audit)
    state=dict(rows=[],auxiliary=steps,operations=names,status='REVIEW',production_release=False,
               tools=[dict(source_id='source:123',name='D4',parameters=dict(TlDiameterBuilder=4.,TlNumberBuilder=1))],
               final_verification='cleanup',cleanup=dict(clsf_sha256=save(folder,'cleanup.cls',raw)),
               preflight=pre['summary'],preflight_sha256=save(folder,'preflight.json',pre),
               prepath_sha256=save(folder,'prepath.json',pre))
    save(folder,'stages.json',state)
    save(folder,'before_labels.cls',raw)
    info=dict(part_name='SAMPLE',part_tag=11,operations=names,status='review',production_release=False,
              labels=labels,program=dict(id='SRC_PROGRAM',label='PROGRAM（加工）'),
              stations=[dict(ordinal=1,id='SRC_FRONT_GROUP',support=[0,0,1],label='FRONT（正面）',operations=names)],
              preflight=pre['summary'],preflight_sha256=state['preflight_sha256'],prepath_sha256=state['prepath_sha256'],
              parameter_summary=audit['summary'],parameters_sha256=save(folder,'parameters.json',audit),
              preflight_comparison=comp['summary'],comparison_sha256=save(folder,'preflight_comparison.json',comp),
              named_cls_sha256=save(folder,'named.cls',named),report_sha256=save(folder,'report.html',b'review'))
    save(folder,'current.json',info)
    event=dict(mode='current_part',result=info,directory=str(folder),receipt=str(folder/'current.json'))
    monkeypatch.setattr(live,'XC',tmp_path)
    monkeypatch.setattr(actions,'task_path',lambda *a:tmp_path/'task.json')
    monkeypatch.setattr(actions,'load_task',lambda *a:dict(xc_last_execution=event))
    view=Obj(ProgramOrder=1,Geometry=2,MachineTool=3,MachineMethod=4)
    root=Entity(1,'NC_PROGRAM')
    program=Entity(2,info['program']['label'],root,XC_GROUP_ID='SRC_PROGRAM')
    station=Entity(3,info['stations'][0]['label'],program,XC_GROUP_ID='SRC_FRONT_GROUP',XC_STATION_SUPPORT='0,0,1')
    main=OrientGeometry(4,'MCS_MAIN')
    mcs=OrientGeometry(5,'SRC_MCS')
    wp=FeatureGeometry(6,'SRC_WORKPIECE',mcs)
    cutter=Entity(7,'D4',XC_TOOL_SOURCE_ID='source:123')
    cutter.d=4.
    method=Entity(8,'METHOD')
    part=Entity(11,'SAMPLE')
    part.Leaf,part.FullPath='SAMPLE',str(tmp_path/'sample.prt')
    ops=[]
    for i,k in enumerate(names):
        op=Entity(40+i,labels[k],station,XC_PROCESS_ID=k,XC_TRIAL_ONLY='REVIEW',XC_PARAMETRIC_BUILDER='MillBuilder')
        op.AskPathExists=lambda:True
        op.GetStatus=lambda:'Complete'
        op.GetToolpathCuttingLength=lambda:11.
        op.GetParent={1:station,2:wp,3:cutter,4:method}.__getitem__
        ops.append(op)
    calls=[]
    session=Obj(Parts=Obj(Work=part,Display=part),IsBatch=False,SetUndoMark=lambda *a:1,
                UndoToMark=lambda *a:calls.append('undo'),DeleteUndoMark=lambda *a:None)
    nx=Obj(CAM=Obj(CAMSetup=Obj(View=view,OutputUnits=Obj(Metric=1))),
           Session=Obj(GetSession=lambda:session,MarkVisibility=Obj(Visible=1)),
           NXObject=Obj(AttributeType=Obj(String=1)),Update=Obj(Option=Obj(Now=1)))
    setup=part.CAMSetup=Obj(CAMGroupCollection=Groups([main,mcs,wp,program,station]),CAMOperationCollection=ops,
        GetRoot=lambda *a:root,GenerateToolPath=lambda selected:calls.append('generate'),
        OutputClsf=lambda selected,kind,path,unit:Path(path).write_bytes(named))
    frame=dict(main=True,offset=0,basis=(1,0,0,0,1,0,0,0,1),origin=(0,0,3))
    monkeypatch.setattr(datum,'describe',lambda *a:frame)
    monkeypatch.setattr(datum,'resolve',lambda *a:main)
    monkeypatch.setattr(binding,'capture',lambda *a:source)
    monkeypatch.setattr(live,'program',lambda *a:(setup,[(station,None,i,v) for i,v in enumerate(ops)]))
    monkeypatch.setattr(process,'inspect',lambda *a:audit)
    return Obj(part=part,nx=nx,session=session,ops=ops,setup=setup,station=station,cutter=cutter,source=source,
               calls=calls,audit=audit,event=event,folder=folder,state=state,info=info,named=named,
               run=lambda **opts:datum.recalculate(part,nx,**opts))


@pytest.mark.parametrize('fault', ('valid','changed','null'))
def test_stage_binding_before_replay(rig,fault):
    import hashlib
    path=rig.folder/'stages.json'
    rig.info['stages_sha256']=None if fault=='null' else hashlib.sha256(path.read_bytes()).hexdigest()
    save(rig.folder,'current.json',rig.info)
    if fault=='valid':
        assert rig.run()==('MCS_MAIN',3)
        return
    if fault=='changed':
        path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError,match='工序原始记录摘要无效|原始文件已改变 stages'):
        datum._read_recalculation(rig.folder)
    with pytest.raises(ValueError,match='本批工艺文件不存在或已改变 stages'):
        rig.run()
    assert rig.calls==[]


def test_opposed_replays_only_its_original_prefix(monkeypatch):
    from contextlib import nullcontext
    import WorkbenchMaterial as material
    trace=[]
    ops=[Obj(Name=k,CanGenerateIpw=lambda:(True,''),
             GenerateIpw=lambda *args,k=k:trace.append(('ipw',k))) for k in ('rough','bore','floor')]
    setup=Obj(Delete3dWorkpieces=lambda group:trace.append(('discard',len(group))),
              GenerateToolPath=lambda work:trace.append(('generate',work[0].Name)))
    profile=material.multiside_initial_profile()
    monkeypatch.setattr(material,'valid_path',lambda op:True)
    def prefs(req):
        assert req['execution']['numerical_profile']==profile
        return nullcontext()
    monkeypatch.setattr(material,'_runtime',lambda:(None,prefs))
    datum._regenerate_bound(setup,ops,(2,profile))
    assert trace==[('discard',3),('generate','rough'),('generate','bore'),
                  ('discard',2),('ipw','rough'),('ipw','bore'),('generate','floor')]
    ops[0].CanGenerateIpw=lambda:(False,'rejected')
    trace.clear()
    with pytest.raises(ValueError,match='rejected'):datum._regenerate_bound(setup,ops,(1,profile))
    assert ('generate','bore') not in trace


def test_opposed_recompute_rejects_changed_order_and_profile():
    import WorkbenchMaterial as material
    initial=dict(status='MESH_GENERATED',operations=[dict(name='A',status='GENERATED')],
                 profile=material.multiside_initial_profile(),mesh=dict(file_sha256='c'*64),production_release=False)
    state=dict(multiside=dict(strategy='opposed'),operations=['A','B'],original_operations=['A'],
               final_verification='cleanup',original=deepcopy(initial))
    reads=[]
    def read(key,digest):
        reads.append((key,digest))
        return json.dumps(initial)
    assert datum._opposed_checkpoint(state,read)==(1,initial['profile'])
    assert reads[-1]==('original/final_ipw.json','c'*64)
    initial['profile']['ipw']['needle_count']+=1
    with pytest.raises(ValueError,match='精度'):datum._opposed_checkpoint(state,read)
    state['original_operations']=['B']
    with pytest.raises(ValueError,match='工序顺序'):datum._opposed_checkpoint(state,read)
    state['multiside']['strategy']='fixed'
    assert datum._opposed_checkpoint(state,read) is None


def test_receipt_accepts_current_names_and_old_session_tag_changes(rig):
    rig.source['body']['faces'].reverse()
    rig.source['body']['faces'][0][0]=625
    rig.source['body']['tag']=106
    rig.part.Tag=125
    rig.audit['operations'][0]['native'][1]['value']=12345
    rig.audit['operations'][0]['native'][2]['value']=[2,[704,0]]
    rig.audit['operations'][0]['native'][3]['value']=200
    assert rig.run()==('MCS_MAIN',3)
    assert rig.calls==['generate']


def test_batch_path_requires_batch_session(rig):
    with pytest.raises(ValueError,match='批处理'):rig.run(batch_directory=rig.folder)
    assert not rig.calls
    rig.session.IsBatch=True
    rig.part.Leaf='REOPEN_TEST_COPY'
    assert rig.run(batch_directory=rig.folder)==('MCS_MAIN',3)


@pytest.mark.parametrize('file',['parameters.json','prepath.json','preflight.json','preflight_comparison.json',
                                 'named.cls','before_labels.cls','cleanup.cls','report.html','current.json',
                                 'plan.json','stages.json'])
def test_missing_or_changed_evidence_never_regenerates(rig,file):
    path=rig.folder/file
    if file in ('plan.json','stages.json','current.json'):path.unlink()
    else:path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError):rig.run()
    assert not rig.calls


@pytest.mark.parametrize('change',[
    lambda r:r.event.update(mode='p4_batch'),
    lambda r:r.event['result'].update(status='changed'),
    lambda r:setattr(r.part,'Leaf','OTHER'),
    lambda r:r.part.attr.update(XC_MATERIAL='Steel'),
    lambda r:r.part.attr.update(XC_FIXTURE='different'),
    lambda r:r.source['body']['faces'][0][2].__setitem__(0,2.0),
    lambda r:r.source['blank']['bounds'].__setitem__(0,-1.0),
    lambda r:r.source['clearance']['origin'].__setitem__(2,12.0),
    lambda r:r.source.update(fixture_offset=2),
    lambda r:r.ops[0].attr.update(XC_SOURCE='XCTOOL fixed-axis CLSF'),
    lambda r:r.ops[0].attr.update(XC_PROCESS_ID='SRC_MYSTERY'),
    lambda r:r.ops[1].attr.pop('XC_TRIAL_ONLY'),
    lambda r:r.ops[1].attr.pop('XC_PARAMETRIC_BUILDER'),
    lambda r:setattr(r.ops[0],'Name','OTHER'),
    lambda r:setattr(r.ops[0],'GetToolpathCuttingLength',lambda:10.),
    lambda r:r.station.attr.update(XC_STATION_SUPPORT='0,1,0'),
    lambda r:r.station.members.reverse(),
    lambda r:r.ops.reverse(),
    lambda r:r.cutter.attr.update(XC_TOOL_SOURCE_ID='source:999'),
    lambda r:setattr(r.cutter,'d',5.0),
    lambda r:r.audit['operations'][0]['record'].update(feed=101.),
    lambda r:r.audit['operations'][1]['record'].update(rpm=float('nan')),
    lambda r:r.audit['operations'][0]['native'][0].update(inherited=False),
    lambda r:r.audit['operations'][0]['native'][2].update(value=[2,[0,133]]),
    lambda r:r.audit['operations'][0]['native'].pop(),
    lambda r:r.audit['summary'].update(errors=1),
    lambda r:setattr(r.setup,'OutputClsf',lambda ops,kind,path,unit:Path(path).write_bytes(b'unrelated')),
])
def test_stale_or_modified_project_stops_before_generation(rig,change):
    change(rig)
    with pytest.raises(ValueError):rig.run()
    assert 'generate' not in rig.calls


@pytest.mark.parametrize('after',['feed','length','cls','status','association'])
def test_changed_regeneration_rolls_back(rig,after):
    def generate(ops):
        rig.calls.append('generate')
        assert ops==rig.ops
        if after=='feed':rig.audit['operations'][1]['record']['feed']=333.
        elif after=='length':rig.ops[0].GetToolpathCuttingLength=lambda:12.
        elif after=='cls':rig.setup.OutputClsf=lambda ops,kind,path,unit:Path(path).write_bytes(b'changed')
        elif after=='status':rig.ops[0].GetStatus=lambda:'Regenerate'
        else:rig.station.Tag=150
    rig.setup.GenerateToolPath=generate
    with pytest.raises(ValueError,match='已撤销'):rig.run()
    assert rig.calls==['generate','undo']


def test_stored_rest_rule_required_even_with_numeric_id(rig):
    rig.ops[-1].attr.update(XC_PROCESS_ID='REST_01',XC_P4_RULE='unknown')
    with pytest.raises(ValueError,match='补加工规则'):rig.run()
    assert not rig.calls


@pytest.fixture
def csv_case():
    name='CV_01_01'
    a=dict(nx_builder='CavityMillingBuilder',line=12,native_sha256='b'*64,csv_sha256='c'*64,row_sha256='d'*64)
    proof=dict(source_sha256='a'*64,matched=True,passed=True,part_tags=[1],guard_tags=[2],
               gouge=dict(holder_collisions=0,gouges=0),
               allowances=dict(PartStock=0.,FloorStock=0.,WallStock=0.,CheckStock=0.))
    e=dict(name=name,tool='id',source=a,retained=True,feature='floor',builder=a['nx_builder'],
           clsf_sha256='a'*64,full=proof)
    group=dict(production_release=False,planned=1,steps=[e])
    state=dict(rows=[],csv_frame=group,original_operations=[name],operations=[name])
    plan=dict(process_lookup=dict(items=[dict(state='csv',feature_id=e['feature'],stages=[deepcopy(a)])]))
    files=[]
    entries={name:e}
    return Obj(name=name,e=e,group=group,plan=plan,files=files,entries=entries,state=state,
               verify=lambda:datum._independent_csv(state,plan,entries,lambda path,digest:files.append((path,digest))))


def test_standalone_csv_requires_its_own_geometry_replay(csv_case):
    c=csv_case
    assert c.verify()==c.entries and c.files==[(c.name+'.cls','a'*64)]


@pytest.mark.parametrize('change',[
    lambda c:c.group.update(planned=2),
    lambda c:c.group.update(production_release=True),
    lambda c:c.state.update(regions={'strategy':'other'}),
    lambda c:c.e['source'].update(line=13),
    lambda c:c.e['source'].update(native_sha256='a'*64),
    lambda c:c.e.update(builder='OtherBuilder'),
    lambda c:c.e.update(feature='wall'),
    lambda c:c.e['full']['gouge'].update(holder_collisions=1),
    lambda c:c.e['full'].update(matched=False),
    lambda c:c.e['full'].update(guard_tags=[1]),
    lambda c:c.e.update(derived_from='unrelated'),
    lambda c:c.entries.update(REST_FLOOR_01=dict(c.e,derived_from='missing')),
])
def test_csv_rejects_modified_chain_or_guard(csv_case,change):
    change(csv_case)
    with pytest.raises(ValueError):csv_case.verify()


def test_isolated_point_to_point_needs_bound_solid(csv_case):
    c=csv_case
    c.e['builder']=c.e['source']['nx_builder']=c.plan['process_lookup']['items'][0]['stages'][0]['nx_builder']='PointToPointBuilder'
    with pytest.raises(ValueError,match='实体刀具'):c.verify()
    c.e['solid_tool']=dict(loaded=True)
    assert c.verify()==c.entries


def test_csv_reopen_requires_both_source_and_solid_checks(csv_case,monkeypatch):
    import WorkbenchCsvFrame as frame,WorkbenchP4Solid as solid
    c=csv_case
    c.e['solid_tool']=dict(loaded=True)
    refs=dict(csv=c.entries,entries=c.entries,plan=c.plan,folder='work',tools={'id':{'name':'mill'}})
    called=[]
    monkeypatch.setattr(solid,'verify_reopen',lambda *args:called.append('solid'))
    monkeypatch.setattr(frame,'verify_reopen',lambda *args:called.append('source') or False)
    with pytest.raises(ValueError,match='回读不符'):
        datum._check_csv_binding(None,None,None,None,c.name,refs,{})
    assert called==['solid','source']


@pytest.mark.parametrize('index,label,changed',[
    (125,'Toolpath Length',False),(143,'Toolpath Cutting Length',False),
    (143,'Feed',True),(224,'Engage Auto Min Ramp Length',True),
    (258,'Horizontal Clearance',True),(225,'Engage Auto Helical Diameter',True)])
def test_only_identified_measured_lengths_use_reopen_tolerance(index,label,changed):
    raw=dict(id=index,name=label,type=16,inherited=False,value=102.4738044593787)
    near=dict(raw,value=102.47380429585698)
    check=lambda field:datum._check_native_parameters('CV_01_03',[raw],[field])
    assert bool(check(near))==changed
    assert check(dict(near,value=raw['value']+.00002))
    assert check(dict(near,inherited=True))
    assert check(dict(near,type=6))
    assert check(dict(near,name='changed',value=raw['value']+.0000015))


@pytest.mark.parametrize('change',['none','wrong_height','wrong_fine','changed_profile','unrestored','changed_mesh',
                                   'wrong_order','changed_cache','changed_path','missing_step','omitted'])
def test_notch_ipw_uses_original_material_precision_and_validates_nx_readback(change):
    import WorkbenchMaterial as material,WorkbenchCsvIsland as island
    profile=material.exterior_initial_profile()
    names=['CV_01_%02d'%i for i in range(1,6)]
    digest='3'*64
    native=dict(IpwToleranceMode='1',VisualizeIpwModelRefinement='False',VisualizeChordalTolerance='0.025',
                IpwNeedleCountCoarse='800',IpwNeedleCountMedium='800',IpwNeedleCountFine='800')
    initial=dict(status='MESH_GENERATED',operations=[dict(name=n,status='GENERATED') for n in names],
        production_release=False,checkpoint_removed=True,mesh=dict(file_sha256=digest),
        cache_reset=dict(status='CLEARED',paths_unchanged=True),profile=profile,
        preferences=dict(profile=profile['ipw'],restored=True,native_readback=native))
    state=dict(original_operations=names,operations=names+[island.OP],final_verification='after',
        repair=[dict(name=island.OP,retained=True,source=island.RULE,feature_id=island.FEATURE)],
        notch_ipw=dict(retained=True,initial=dict(mesh=digest)),original=dict(status='MESH_GENERATED',
            mesh=dict(file_sha256=digest),residual=dict(mesh_sha256=digest)))
    reads=[]
    def read(path,sha):
        reads.append((path,sha))
        return json.dumps(initial)
    if change=='wrong_height':native['VisualizeChordalTolerance']='0.0008'
    if change=='wrong_fine':native['IpwNeedleCountFine']='3200'
    if change=='changed_profile':profile['ipw']['needle_count']=3200
    if change=='unrestored':initial['preferences']['restored']=False
    if change=='changed_mesh':state['notch_ipw']['initial']['mesh']='9'*64
    if change=='wrong_order':state['operations'][1:3]=state['operations'][1:3][::-1]
    if change=='changed_cache':initial['cache_reset']['status']='NOT_RUN'
    if change=='changed_path':initial['cache_reset']['paths_unchanged']=False
    if change=='missing_step':initial['operations'].pop()
    if change=='omitted':initial['operations'][0]['status']='NOT_RUN'
    if change=='none':
        assert datum._stock_checkpoint(state,read)==(5,profile)
        assert reads==[('original/material.json',None),('original/final_ipw.json',digest)]
        assert datum._stock_checkpoint({},read) is None
    else:
        with pytest.raises(ValueError):datum._stock_checkpoint(state,read)


def test_side_cleanup_replays_the_original_sweep_only_for_bound_ipw():
    import WorkbenchMaterial as material
    z=[0.,0.,1.]
    for a in ([1.,0.,0.],[0.,-1.,0.],[0.,1.,0.],[-1.,0.,0.]):
        initial=dict(status='MESH_GENERATED',operations=[dict(name='SRC_FRONT',status='GENERATED')],
                     profile=material.multiside_initial_profile(),mesh=dict(file_sha256='b'*64),production_release=False)
        def read(key,digest):
            if key=='original/final_ipw.json':assert digest=='b'*64
            return json.dumps(initial)
        state=dict(operations=['SRC_FRONT','DRILL','SRC_SIDE','REST_LANDS','PORT'],
            original_operations=['SRC_FRONT'],final_verification='cleanup',original=initial,
            multiside=dict(strategy='prismatic',initial_faces=[10,11],shell=[10],
                fixtures=[dict(axis=d,support=z,guard_tag=42,station=1)for d in [z,a]]),
            auxiliary=[dict(name=k,retained=True,axis=a,guard_tag=42,face_tags=[])for k in ('SRC_SIDE','REST_LANDS')])
        audit=dict(operations=[dict(id='REST_LANDS',record=dict(builder='CavityMillingBuilder',kind='flat'),
                                    native=[dict(id=351,value=1)])])
        assert datum._stock_checkpoint(state,read,audit)==(1,initial['profile'])
        for change in (lambda s:s['multiside']['fixtures'][1].update(station=2),
                       lambda s:s['multiside']['fixtures'][1].update(support=a),
                       lambda s:s['multiside'].update(shell=[12]),
                       lambda s:s['auxiliary'][0].update(guard_tag=56),
                       lambda s:s['auxiliary'][1].update(face_tags=[42]),
                       lambda s:s['auxiliary'][1].update(retained=False),
                       lambda s:s.update(original_operations=['DRILL']),
                       lambda s:s['operations'].insert(3,'INTERLOPER')):
            s=deepcopy(state);change(s)
            with pytest.raises(ValueError):
                datum._stock_checkpoint(s,read,audit)
        for bad in (None,2,True):
            audit['operations'][0]['native'][0]['value']=bad
            with pytest.raises(ValueError):datum._stock_checkpoint(state,read,audit)
        audit['operations'][0]['native'][0]['value']=0
        assert datum._stock_checkpoint(state,read,audit) is None
