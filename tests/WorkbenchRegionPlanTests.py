"""Regional operation naming, inherited settings and effective NX guard."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS

import pytest
import WorkbenchProcess as process
import WorkbenchRegionPlan as rp
import WorkbenchPreflight as pf
import WorkbenchRegions as regions
import WorkbenchP4 as p4
import WorkbenchProcessLimits as limits


def tool():
    return dict(name='D8',selected_id='test8',sourcekind='flat',teeth=2,
                dimensions_mm=dict(D=8.,R=0.,FL=22.,L=72.))


def stage():
    return dict(subtype='底侧精',tool='D8',process_type='503',parameter_source=dict(
        area_face_type='3',side_stock='-200',floor_stock='-200',spindle_rpm='-1',cut_feed='-1'))


def plan():
    cfg=dict(spindle_rpm=3100.,cut_feed=550.,approach_feed=120.,retract_feed=240.,
             finish_allowance=.1,stepover=5.,depth_per_cut=2.)
    r=dict(config=cfg,process_lookup=dict(context={}))
    job=dict(axes=[regions.Z],rough=tool(),finish=tool(),top=[2],walls=[3],surfaces=[],reliefs=[])
    frames=[dict(feature_id='F1',kind='rounded_rectangular_pocket',stages=[stage()])]
    return r,job,([],[],[],frames,[]),{'D8':tool()}


def test_table_defaults_not_overwritten_by_user_rates(tmp_path):
    args=plan()
    pre,groups=rp.project(None,*args)
    assert pre['allowed'] and pre['summary']['conditional']==3
    assert [x[0] for x in groups[regions.Z]]==['SRC_STOCK','CV_01_01','REST_TOP','REST_WALLS','REST_FLOOR_01']
    table=pre['items'][1]['record']
    assert not {'rpm','feed','wall_stock','floor_stock'}.intersection(table)
    assert pre['items'][-1]['record']['wall_stock']==0.
    rows=pf.candidate_rows(groups,pre)[regions.Z]
    assert '继承' in rows[1][1] and all('（' in key and '）' in key for key,_ in rows)
    args[0]['config']['rpm_max']=2900.
    pre,_=rp.project(None,*args)
    with pytest.raises(ValueError,match='拒绝生成'):rp.seal(pre,tmp_path,{})
    assert not pre['allowed'] and pre['errors']


@pytest.mark.parametrize('mode,title', [
    ('pocket','RESTBOTH（底侧补铣）'),
    ('relief','RESTBOTH（底侧补铣）'),
    ('open_slot','SLOTWALL（通槽修壁）'),
])
def test_region_finish_preview_and_nc_name_agree(mode,title):
    args=plan()
    frame=args[2][3][0]
    frame['stages'].append(stage())
    if mode=='relief':
        args[1]['reliefs']=[dict(tags=[1,2,3])]
    elif mode=='open_slot':
        frame.update(kind='through_capsule_slot',dimensions=dict(width_mm=10))
    pre,groups=rp.project(None,*args)
    name,entry=groups[regions.Z][-1]
    assert entry['derived_from']=='CV_01_02' and entry['feature']=='F1'
    assert pf.candidate_rows(groups,pre)[regions.Z][-1][0]==title
    region='贯通腰槽侧壁精修' if mode=='open_slot' else '型腔底侧零余量补加工'
    actual=dict(derived_from='CV_01_02',feature='F1',region=region)
    assert process.titles([name],{name:actual},{})[name]==title


def guarded(tmp_path,monkeypatch,**override):
    requested=rp._table('CV_01_01',tool(),stage(),{})
    checked=pf.check(requested)
    actual=dict(requested,rpm=8000.,feed=1200.,rpm_max=9500.,feed_max=1800.)
    actual.update(override)
    calls=[]
    ctx=dict(part=None,setup=NS(GenerateToolPath=lambda ops:calls.extend(ops)))
    nx=NS(UF=NS(UFSession=NS(GetUFSession=lambda:None)))
    state={}
    monkeypatch.setattr(process,'snapshot',lambda *args:dict(record=deepcopy(actual),native=[],unresolved=[]))
    rp.bind_guard(ctx,nx,{},state,tmp_path,checked)
    return ctx,nx,state,calls,actual


@pytest.mark.parametrize('bad',[dict(rpm=9700.),dict(feed=1801.),dict(tool_id='other'),
                                 dict(feed=None),dict(d=3.),dict(engage_feed=2900.)])
def test_inherited_or_substituted_tool_blocks_before_nx(tmp_path,monkeypatch,bad):
    ctx,nx,state,calls,_=guarded(tmp_path,monkeypatch,**bad)
    with pytest.raises(ValueError,match='拒绝'):p4.calculate(ctx,NS(Name='CV_01_01'))
    assert not calls
    assert not json.loads((tmp_path/'prepath.json').read_bytes())['allowed']


def test_recheck_inherited_value_and_tamper(tmp_path,monkeypatch):
    ctx,nx,state,calls,actual=guarded(tmp_path,monkeypatch)
    op=NS(Name='CV_01_01')
    p4.calculate(ctx,op)
    assert calls==[op]
    audit=dict(operations=[dict(id=op.Name,record=actual,assessment=limits.assess(actual))])
    assert rp.compare_bound(tmp_path,state,audit)==state['prepath_sha256']
    actual['rpm']+=1.
    with pytest.raises(ValueError,match='算前算后'):rp.compare_bound(tmp_path,state,audit)
    (tmp_path/'prepath.json').write_bytes(b'{}')
    with pytest.raises(ValueError,match='已改变'):rp.compare_bound(tmp_path,state,audit)


def test_ball_identification_requires_native_and_saved_geometry():
    def read(rad,saved):
        obj=NS(Tag=1,Name='End',GetStringUserAttribute=lambda *a:'T')
        uf=NS(Param=NS(AskIntValue=lambda *a:2,
              AskDoubleValue=lambda tag,i:{1000:8.,1005:rad}[i]))
        return process._read_tool(uf,obj,dict(tools=[dict(source_id='T',
                 parameters=dict(TlDiameterBuilder=8.,TlCor1RadBuilder=saved))]))['kind']
    assert read(4.,4.)=='ball'
    assert read(.5,.5)!='ball'
    assert read(4.,.5)!='ball'


def test_custom_gun_proof_is_review_only():
    import WorkbenchCatalogCutters as catalog
    t=catalog.spec('CUSTOM_FLAT_D8')
    r=dict(name='D1',subtype='DRILLING',tool_id=t['selected_id'],d=8.,depth=325.)
    a=limits.assess(r)
    assert any('40.625' in s for s in a['review'])
    assert any('gundrilling-machines' in s for s in a['sources'])
    assert not a['recommendation'] and not a['production_release']


def test_summary_follows_physical_placements_not_early_feature_counts():
    import math
    plan=dict(process_lookup=dict(context=dict(machine='5')))
    job=dict(axes=[regions.Z,(0.,-.5,math.sqrt(.75))])
    pre=dict(allowed=True,summary=dict(count=17,conditional=3))
    assert '装夹 1 次 · 2 个方向 · 候选 17 道' in regions.summary(plan,job,pre)
    job['axes']+=[(0.,1.,0.),(0.,.5,math.sqrt(.75))]
    assert [n for n,_,_,_ in regions.placements(plan['process_lookup'],job)]==[1,1,2,3]
    assert '装夹 3 次' in regions.summary(plan,job,pre)
    pre['allowed']=False
    assert '拦截' in regions.summary(plan,job,pre)


def test_region_axis_revisit_does_not_repeat_the_first_mount():
    r,job,allocation,sources=plan()
    r['process_lookup'].update(context=dict(machine='5'),items=[])
    y,tilt=(0,1,0),(0,.6,.8)
    job['axes']=[regions.Z,tilt,y,regions.Z]
    job['reliefs']=[dict(axis=axis,feature='slot%d'%i,tool=tool(),tags=[i])
                    for i,axis in enumerate(job['axes'][1:],1)]
    original=deepcopy(job)
    pre,groups=rp.project(None,r,job,allocation,sources)
    expanded=pf.candidate_rows(groups,pre)
    assert list(expanded)==list(groups) and len(groups)==4
    assert [n for n,_,_,_ in regions.placements(r['process_lookup'],job)]==[1,1,2,3]
    assert pf.frame_rows(expanded,0,regions.Z)[0][1].startswith('SRC_STOCK')
    assert [row[1].split(' · ')[0] for row in pf.frame_rows(expanded,3,regions.Z)]==['SRC_RELIEF_03']
    lines=list(regions.preview(r,job,expanded))
    assert [key.split('_')[0] for key,_ in lines if key.startswith('OP')]==['OP10','OP20','OP30']
    assert len([key for key,_ in lines if key.startswith('Index')])==1
    for item in pre['items']:
        assert sum(item['record']['name'] in desc for _,desc in lines)==1
    assert job==original


def test_no_guessing_which_repeat_owns_an_indistinguishable_side_cut():
    r,job,allocation,sources=plan()
    y=(0,1,0)
    job['axes']=[regions.Z,y,regions.Z,y]
    job['reliefs']=[dict(axis=y,feature='slot',tool=tool(),tags=[1])]
    with pytest.raises(ValueError,match='重复'):
        rp.project(None,r,job,allocation,sources)


def test_rolled_back_guard(monkeypatch,tmp_path):
    ctx,_,state,calls,actual=guarded(tmp_path,monkeypatch)
    op=NS(Name='CV_01_01')
    p4.calculate(ctx,op)
    first=state['prepath_sha256']
    restore=ctx['checkpoint_before_path']()
    actual['rpm']=9900.
    with pytest.raises(ValueError,match='拒绝'):p4.calculate(ctx,op)
    assert not json.loads((tmp_path/'prepath.json').read_bytes())['allowed']
    restore()
    rejected,=tmp_path.glob('discarded_*.json')
    assert not json.loads(rejected.read_bytes())['allowed']
    assert state['prepath_sha256']==first and json.loads((tmp_path/'prepath.json').read_bytes())['allowed']
    assert calls==[op]


def test_exact_pocket_and_child(monkeypatch):
    import WorkbenchCsvFrame as csv
    import WorkbenchCsvSlot as slot
    r,_,allocation,sources=plan()
    frames=allocation[3]
    candidate=dict(derived_from='CV_01_01',feature='F1',tool='test8',name='REST_FLOOR_01')
    monkeypatch.setattr(csv,'bound_finishes',lambda *_:[candidate])
    out=rp.standalone_pockets(None,r,frames,sources)
    assert out['allowed'] and out['summary']['conditional']==1
    assert 'feed' not in out['items'][0]['record']
    assert out['items'][1]['record']['floor_stock']==0.
    candidate['feature']='F2'
    with pytest.raises(ValueError,match='区域或刀具'):rp.standalone_pockets(None,r,frames,sources)
    monkeypatch.setattr(csv,'bound_finishes',lambda *_:[])
    monkeypatch.setattr(slot,'uid',lambda *_:'test8')
    v=dict(spindle_rpm=3100.,cut_feed=520.,depth_per_cut=1.,side_stock=.1,floor_stock=0.)
    monkeypatch.setattr(slot,'load_fields',lambda *_:dict(values=v))
    r['workbench_binding']=dict(resources={})
    frames[0]['dimensions']=dict(depth_mm=6.)
    a=frames[0]['stages'][0]
    a['csv_sha256']=slot.TABLE
    a['parameter_source'].update(cut_feed='0',side_stock='-100')
    out=rp.standalone_pockets(None,r,frames,sources)
    rec=out['items'][0]['record']
    assert rec['feed']==520. and rec['wall_stock']==.1 and out['allowed']
    sources['D8']['selected_id']='other'
    with pytest.raises(ValueError,match='通腰槽刀具'):rp.standalone_pockets(None,r,frames,sources)


def test_ptp_drilling_exact_chain_and_identity(monkeypatch):
    import WorkbenchCsvBores as bores
    import WorkbenchCsvCycles as cycles
    r=plan()[0]
    tools={k:dict(tool(),selected_id=k,fields={'230':{'value':118.}}) for k in ('11','12','17')}
    steps=[dict(stage(),nx_builder='PointToPointBuilder',process_type=k,subtype='G81',
                parameter_source=dict(cut_feed='125',spindle_rpm='2400')) for k in tools]
    monkeypatch.setattr(bores,'uid',lambda s:s['process_type'])
    monkeypatch.setattr(cycles,'target',lambda seg,s:seg)
    args=(None,r,[dict(feature_id='F2',stages=steps)],tools,dict(F2=dict(depth=10.,diameter=8.)))
    out=rp.standalone_drilling(*args)
    assert [v['record']['kind'] for v in out['items']]==['spot','drill','chamfer']
    assert out['items'][1]['record']['point_angle']==118. and out['allowed']
    tools['12']['selected_id']='unrelated'
    with pytest.raises(ValueError,match='标识不符'):rp.standalone_drilling(*args)
    steps.reverse()
    with pytest.raises(ValueError,match='链不完整'):rp.standalone_drilling(*args)


def test_ptp_dual_matches_all_faces_and_both_levels(tmp_path):
    import WorkbenchCurrent as current
    plan=dict(analysis=dict(faces=[dict(tag=2)]))
    sample=dict(mesh_sha256='m',offset_mm=.18,stock=0,missing=0,boundary_or_nonmanifold_edges=0,
                faces={'2':dict(count=3)})
    v=dict(final_verification='original', original=dict(residual=sample,mesh=dict(file_sha256='m')))
    f=tmp_path/'original'/'fine.json'
    f.parent.mkdir()
    check=lambda:current.verify_drilling_probes(tmp_path,v,plan)
    assert check()
    for fields in [dict(stock=1),dict(missing=1),dict(mesh_sha256='other'),
                   dict(faces={'2':dict(count=2)}),dict(offset_mm=.18),{}]:
        f.write_text(json.dumps(dict(dict(sample,offset_mm=.06),**fields)))
        assert bool(check())==bool(fields)
    plan['analysis']['faces'].append(dict(tag=7))
    assert check()


def test_reopened_net_only_projects_verified_boxes(monkeypatch):
    import WorkbenchCsvCycles as cycles
    import xc_setup_binding as sb
    bounds=[0.,0.,0.,14.,32.,10.]
    def solid(tag,name,feature,box):
        return NS(Tag=tag,Name=name,IsBlanked=tag!=10,IsSolidBody=True,bounds=box,
                  GetFeatures=lambda:[NS(FeatureType=feature)])
    target=solid(10,'target','PART',bounds)
    plate=solid(11,'XC_VIRTUAL_TEST_PLATE','BLOCK',[-10.,-10.,-16.,24.,42.,-6.])
    box=solid(12,'','Tooling Box',bounds)
    objects=[target,plate,box]
    part=NS(Bodies=objects)
    nx=NS(UF=NS(UFSession=NS(GetUFSession=lambda:None)))
    old=[dict(tag=1,solid=True,blanked=False),dict(tag=2,solid=True,blanked=True)]
    blank=dict(kind='auto_block',offsets={s+d:0. for s in ('Negative','Positive') for d in 'XYZ'},bounds=bounds)
    data=dict(analysis=dict(bodies=old,part_tag=9,body_tag=1,bounds=bounds),
              config=dict(setup_binding=dict(part_tag=9,body=dict(tag=1),blank=blank)))
    before=deepcopy(data)
    monkeypatch.setattr(sb,'body_record',lambda b,*_:dict(bounds=b.bounds))
    monkeypatch.setattr(sb,'exact_bounds',lambda b,*_:b.bounds)
    def check(op,tool,nx,plan,*args):
        assert plan is data and data==before
        assert cycles.net_bodies(plan)==[old[0]]
        raise ValueError('end verification')
    monkeypatch.setattr(cycles,'_verify_bound',check)
    run=lambda:cycles.verify(NS(OwningPart=part),None,nx,data,{},target,plate)
    with pytest.raises(ValueError,match='end verification'):run()
    assert cycles._reopened_net.get() is None and before==data
    box.IsBlanked=False
    with pytest.raises(ValueError,match='未知实体'):run()
    box.IsBlanked=True
    box.bounds=[0.,0.,0.,14.,32.,10.5]
    with pytest.raises(ValueError,match='未知实体'):run()
    objects.pop()
    with pytest.raises(ValueError,match='包容体不完整'):run()
