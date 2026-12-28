"""Bounded EXTERIOR checks. No live NX calls or production authorization."""
from copy import deepcopy
from types import SimpleNamespace as NS
import sys
from pathlib import Path
from unittest.mock import patch
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/f) for f in ('src','scripts','runtime/xc','runtime/p08')]
import WorkbenchNativeEvidence as evidence
import WorkbenchCsvNotch as notch
import WorkbenchCsvChamfer as ch
import WorkbenchRegionPlan as schedule
import WorkbenchCsvIsland as island
import WorkbenchAutoCam as ui
import template_evidence as te


def edge(mode=3,raw=4,pct=50.,observed=50.,passes=None,values=(0,0.,0)):
    steps=NS(GetNumberOfStepovers=lambda:1,GetData=lambda index:values)
    api=NS(CAM=NS(StepoverBuilder=NS(StepoverTypes=NS(PercentToolFlat=3,Multiple=4,Constant=1))))
    builder=type('EdgeChamferBuilder',(),{})()
    builder.CutParameters=NS(Stepover=NS(StepoverType=mode,PercentToolFlatBuilder=NS(Value=observed),
                                        MultipleBuilder=steps))
    native=[dict(id=1690,pending='opaque',type=22),dict(id=270,value=raw),dict(id=273,value=pct),
            dict(id=275,value=passes if passes is not None else [6,[0]*6])]
    evidence.collect(native,None,None,builder,api)
    a={'errors':[]}
    evidence.check(native,a)
    return native[0]['effective'],a['errors']


def test_edge_percentage_and_two_independent_empty_tables():
    result,errors=edge()
    assert not errors and result['status']=='inactive' and result['fields']['PercentToolFlat']==50.
    assert result['via']=='CutParameters.Stepover' and result['driver']==4


@pytest.mark.parametrize('delta',[
    dict(raw=3),dict(raw=True),dict(mode=4),dict(mode=1,raw=1),dict(mode=None),dict(pct=None),
    dict(pct=45.),dict(observed=float('nan')),dict(pct=110.,observed=110.),dict(pct=0.,observed=0.),
    dict(passes=[0,[]]),dict(passes=[6,[0]*5]),dict(passes=[6,[0,1,0,0,0,0]]),dict(values=(2,.2,1)),
])
def test_unsupported_edge_mode_remains_blocked(delta):
    assert edge(**delta)[1]


def pair():
    tags=list(range(11,18))
    model=dict(walls=tags,center=[37.,26.],radius=4.,target=tags+list(range(31,38)))
    outer=dict(feature_id='EXTERIOR',kind='exterior',face_tags=model['target'],limits=['missing material'])
    other=dict(feature_id='GEO_13_14_15',kind='mv_notch',state='suggestion',level='P5',stages=[],source=None,
               thread_data=[],execution_ready=False,alternatives=[],face_tags=[13,14,15],dimensions=dict(
               native_basis='nx_multiview',native_types=['SIDE_NOTCH_RECTANGULAR'],seed_face_tags=[],
               side_face_tags=[13,14,15],observed_axes=[[0,0,1],[0,0,-1]],access_axis=[0,0,1],
               depth_mm=17.8,length_mm=39.,width_mm=28.))
    plan=dict(analysis=dict(bounds=[-72.,-50.,0.,72.,50.,18.]),template_matches=[outer,other])
    return plan,dict(shape=dict(sha256=notch.HASH)),model,[outer,other]


def test_exact_double_sided_observation_keeps_original_and_limit():
    plan,bound,model,rows=pair()
    saved=deepcopy(plan)
    with patch.object(ch,'checked',return_value=model):
        result,=notch.combine(plan,bound,rows[::-1])
    assert result['limits'][0]=='missing material' and 'GEO_13_14_15' in result['limits'][1]
    assert result['face_tags']==model['target'] and saved==plan


@pytest.mark.parametrize('key,value',[
    ('side_face_tags',[13,14,16]),('native_types',[]),('observed_axes',[[0,0,1]]),
    ('access_axis',[1,0,0]),('seed_face_tags',[18]),('native_basis','manual'),
    ('depth_mm',18.),('width_mm',29.),('length_mm',float('nan')),('face_tags',[11,12,13]),
    ('stages',[{}]),('thread_data',[{}]),('source',{'a':1}),('alternatives',[{}])
])
def test_unproved_overlap_keeps_both_rows(key,value):
    plan,bound,model,rows=pair()
    rec=rows[-1]
    (rec if key in rec else rec['dimensions'])[key]=value
    with patch.object(ch,'checked',return_value=model):
        assert notch.combine(plan,bound,rows) is rows


def test_ambiguous_notch_extra_or_wrong_template_stays_pending():
    plan,bound,model,rows=pair()
    with patch.object(ch,'checked',side_effect=ValueError('geometry')):
        assert notch.combine(plan,bound,rows) is rows
    assert notch.combine(plan,{},rows) is rows
    extra=rows+[rows[-1]]
    assert notch.combine(plan,bound,extra) is extra


@pytest.fixture(scope='module')
def catalog():
    return te.inventory()


def profile(table,catalog):
    rows=sorted((k,v)for k,v in catalog.items()if k[0]==table)
    stages=[]
    for (h,line,digest),item in rows:
        f=item['fields']
        stages.append(dict(csv_sha256=h,line=line,row_sha256=digest,nx_subtype=True,unique_tool=True,
                           native_sha256=item['native']['sha256'],nx_builder=item['native']['builder'],
                           title=f['name'],template=item['target'][0],subtype=item['target'][1],
                           tool=f['tool_name'],process_type=f['process_type'],parameter_source=f))
    lib=ch.PROFILES[table][0]
    tool=next(p for p in (ROOT/'runtime/installed').rglob('*.ms')if te.digest(p)==lib)
    ref=dict(path=str(tool),sha256=lib)
    shape=dict(path=str(ROOT/rows[0][1]['path']),sha256=h)
    row=dict(kind='exterior',feature_id='EXTERIOR',state='csv',level='P1',face_tags=[66],
             stages=stages,source=dict(shape,line=26))
    return dict(process_lookup=dict(tool_library=ref,items=[row]),config=dict(
                cut_feed=600.,spindle_rpm=3000.,approach_feed=150.,retract_feed=600.,
                stepover=5.,depth_per_cut=1.),workbench_binding=dict(resources=dict(tool_library=ref,shape=shape)))


@pytest.mark.parametrize('table',sorted(ch.PROFILES))
def test_pinned_profiles_have_unique_operation_names_and_true_tool_identity(table,catalog):
    p=profile(table,catalog)
    chain=p['process_lookup']['items'][0]['stages']
    if any(v['process_type'] in ('601','108') or v['nx_builder']=='SurfaceContourBuilder' for v in chain):
        assert not schedule.exterior_chain(p)
        return
    with patch.object(ch,'checked',return_value=dict(target=[66])):
        preview=ui._csv_preview(None,p)
    assert preview['exterior'] and not preview['drilling'] and preview['station'].endswith('（正面装夹）')
    pre=preview['preflight']
    assert pre['allowed'] and pre['simulation_only'] and pre['production_release'] is False
    names=[n for n,_ in preview['rows']]
    assert len(set(names))==len(chain)+int(table==notch.HASH) and all('（' in n and n.endswith('）') for n in names)
    for a,item in zip(chain,pre['items']):
        record=item['record']
        assert record['tool_id']==ch.uid(a)
        if a['process_type']=='603':assert record['kind']=='chamfer'
        if a['parameter_source']['spindle_rpm']=='-1':assert 'rpm' not in record
    if table==notch.HASH:
        last=pre['items'][-1]
        assert last['conditional'] and last['record']['name']==island.OP and last['record']['ramp_deg']==1.
        assert '缺口补铣' in names[-1] and last['record']['tool_id']==pre['items'][0]['record']['tool_id']


def test_wrong_exterior_area_uid_or_extra_operation_cannot_share_schedule(catalog):
    p=profile(notch.HASH,catalog)
    with patch.object(ch,'checked',return_value=dict(target=[67])),pytest.raises(ValueError):
        schedule.exterior_schedule(None,p)
    with patch.object(ch,'checked',return_value=dict(target=[66])),pytest.raises(ValueError):
        schedule.exterior_schedule(None,p,{'D10-粗':{'selected_id':'wrong'}})
    p['process_lookup']['items'].append(dict(kind='mv_notch'))
    assert not schedule.exterior_chain(p)


def test_low_machine_cap_rejects_conditional_notch_schedule(catalog):
    p=profile(notch.HASH,catalog)
    p['config']['rpm_max']=2999.
    with patch.object(ch,'checked',return_value=dict(target=[66])):
        pre=ui._csv_preview(None,p)['preflight']
    assert not pre['allowed'] and any(island.OP in s for s in pre['errors'])


def outside(catalog):
    plan=profile(notch.HASH,catalog)
    plan['analysis']=dict(body_tag=88)
    item=plan['process_lookup']['items'][0]
    model=dict(walls=list(range(11,18)),slopes=list(range(31,38)))
    item['face_tags']=model['walls']+model['slopes']
    steps=[]
    for n,stage in enumerate(item['stages'],1):
        digest=str(n)*64
        guard=dict(allowances=dict(PartStock=0.,FloorStock=0.,WallStock=0.,CheckStock=0.),
                   source_sha256=digest,matched=True,passed=True,guard_tags=[99],part_tags=[88],
                   gouge=dict(holder_collisions=0,gouges=0))
        steps.append(dict(feature='EXTERIOR',source=deepcopy(stage),name='CV_01_%02d'%n,
                          tool=ch.uid(stage),builder=stage['nx_builder'],retained=True,
                          geom_tags=list(model['slopes' if stage['process_type']=='603' else 'walls']),
                          full=guard,clsf_sha256=digest))
    first=dict(original=('mv_notch',{13,14,15}))
    faces=set(item['face_tags'])|{20,21}
    state=dict(csv_frame=dict(steps=steps),operations=[e['name'] for e in steps])
    return model,(plan,state,first,faces,faces.copy())


def test_each_face_owned_once_and_cleanup_not_assigned_to_entire_wall(catalog):
    import WorkbenchCoverage as cover
    model,args=outside(catalog)
    with patch.object(notch,'model',return_value=model):
        groups,links,repairs=cover._exterior(*args)
    assert args[-1]=={20,21} and not repairs
    assert groups['SHELL_WALL'][1]=={11,12,16,17} and groups['SHELL_CHAMFER'][1]==set(range(31,38))
    assert links['CV_01_02']==['original'] and links['CV_01_03']==['SHELL_CHAMFER']
    assert set(links['CV_01_01'])=={'SHELL_WALL','original'}


@pytest.mark.parametrize('attr,value',[
    ('full.guard_tags',[111]),('full.part_tags',[87]),('full.matched',False),('full.passed',False),
    ('full.gouge.holder_collisions',1),('full.source_sha256','a'*64),('geom_tags',[11,12,13,14,15,16]),
    ('tool','other'),('builder','different'),('source.line',666),('retained',False),('name','unknown'),
])
def test_partial_or_mismatched_exterior_evidence_preserves_reference_faces(catalog,attr,value):
    import WorkbenchCoverage as cover
    model,args=outside(catalog)
    row=args[1]['csv_frame']['steps'][1]
    *objects,attr=attr.split('.')
    for obj in objects:row=row[obj]
    row[attr]=value
    with patch.object(notch,'model',return_value=model),pytest.raises(ValueError):
        cover._exterior(*args)
    assert args[-1]==args[-2]


def bound_repair(catalog):
    model,args=outside(catalog)
    p,state,_,faces,_=args
    model['target']=p['process_lookup']['items'][0]['face_tags']
    p['analysis'].update(faces=[dict(tag=t)for t in faces],bounds=[-72.,-50.,0.,72.,50.,18.])
    uid=state['csv_frame']['steps'][0]['tool']
    repair=dict(name=island.OP,feature_id=island.FEATURE,tool=uid,source=island.RULE,mode='rough',
                top_z=18.,min_z=.2,builder='CavityMillingBuilder',retained=True,
                clsf_sha256='6'*64,full=deepcopy(state['csv_frame']['steps'][0]['full']))
    repair['full']['source_sha256']=repair['clsf_sha256']
    state.update(repair=[repair],retained_repair_count=1,final_verification='after',
                 original_operations=state['operations'].copy(),notch_ipw=dict(retained=True))
    state['operations'].append(island.OP)
    meshes={}
    for i,(key,stage) in enumerate(zip(('initial','repeat','after','fine'),
                                       ('original','uniform_before','after','uniform_after'))):
        digest=str(i)*64
        hit=dict(hits=[[1,1,1],[1,1,2]]if i<2 else [],ambiguous=[],web_mm=[1.,1.],mesh=digest)
        meshes[digest]=deepcopy(hit)
        state['notch_ipw'][key]=hit
        state[stage]=dict(status='MESH_GENERATED',motion=dict(unresolved=[]),mesh=dict(file_sha256=digest),
                          clsf_sha256=str(i//2)*64,residual=dict(mesh_sha256=digest,stock=0,missing=0,
                          boundary_or_nonmanifold_edges=0))
    return p,state,model,meshes


@pytest.mark.parametrize('change',['none','tool','builder','min_z','mesh','different_hit','one_layer','edge','cls','web'])
def test_notch_recalculation_requires_derived_tool_and_four_ipw_witnesses(catalog,change):
    p,state,model,meshes=bound_repair(catalog)
    if change in ('tool','builder'):state['repair'][0][change]='incorrect'
    if change=='min_z':state['repair'][0]['min_z']=0
    if change=='mesh':state['after']['mesh']['file_sha256']='0'*64
    if change=='edge':state['original']['residual']['boundary_or_nonmanifold_edges']=2
    if change=='cls':state['after']['clsf_sha256']='9'*64
    if change=='different_hit':meshes['0'*64]['hits'].append([1,3,1])
    if change=='one_layer':state['notch_ipw']['initial']['hits'].pop()
    if change=='web':meshes['2'*64]['web_mm'][0]=state['notch_ipw']['after']['web_mm'][0]=.5
    reads=[]
    def read(path,digest):
        reads.append(path)
        return meshes[digest]
    with patch.object(ch,'checked',return_value=model),patch.object(notch,'model',return_value=model),patch.object(
            island,'sweep',side_effect=lambda q,*unused:q):
        if change=='none':
            assert island.verify_repair(p,state,read)==state['repair'][0] and len(set(reads))==4
        else:
            with pytest.raises(ValueError):island.verify_repair(p,state,read)
