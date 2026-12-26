"""Synthetic two-sided fixtures. No customer geometry, file names or NX tags."""
import copy
import math

import pytest
import WorkbenchIndexed as ix
import WorkbenchCatalogCutters as cutters
import WorkbenchFeatureMap as fmap


def test_repeated_full_ipw_path_rejected_without_dropping_real_levels():
    from WorkbenchP4Motion import repeated_rest_path
    motion=['GOTO/0,0,10']+['GOTO/%d,2,3'%i for i in range(15)]+['CIRCLE/1,2,3,0,0,1,5','GOTO/0,0,10']
    first=[motion[0]+',0,0,1']+motion[1:]
    assert repeated_rest_path(first+['FEDRAT/200']+motion)
    assert not repeated_rest_path(motion)
    assert not repeated_rest_path(first+[s.replace(',2,3',',2,2') for s in motion])


def port():
    faces={}
    edges={}
    for t,typ in enumerate([22,17,16,22,16,22]):
        faces[t]=dict(uf_type=typ,sense=-1,direction=ix.Z,normal=ix.BACK if t==5 else ix.Z,
                      edge_tags=[],point=[9.,11.,2. if t==5 else 0.],radius2=math.pi/4)
    for t,(z,d) in enumerate([(18.,9.),(17.5,8.),(12.,8.),(12.,4.),(2.,4.)]):
        edges[t]=dict(face_tags=[t,t+1],arc_geometry=dict(center=[9.,11.,z],axis=ix.Z,
                      radius=d/2,sweep_radians=2*math.pi))
        for f in [t,t+1]:faces[f]['edge_tags'].append(t)
    d=dict(axial_segments=[dict(face_tag=2,diameter=8.,top_z=17.5,bottom_z=12.),
                            dict(face_tag=4,diameter=4.,top_z=12.,bottom_z=2.)],
           diameter_mm=4.,seed_face_tags=[2,4],shoulder_face_tags=[3])
    return dict(feature_id='port',kind='stepped_unknown_bore',dimensions=d,face_tags=[2,3,4]),faces,edges


def test_two_radius_port_includes_rim_and_exit_without_rewriting_lookup():
    raw,faces,edges=port()
    frozen=copy.deepcopy(raw)
    row=ix.mouth_port(raw,faces,edges,18.)
    assert row['kind']=='stepped_through_bore'
    assert row['face_tags']==[1,2,3,4]
    assert row['dimensions']['depth_mm']==16. and row['dimensions']['exit_face_tag']==5
    assert raw==frozen
    m=dict(records=[],questions=['port'])
    projected=fmap.opposed_records(m,dict(marks=[],large=[row]))
    assert projected[0]['id']=='port' and 'Ø8 → Ø4' in projected[0]['description']
    assert m['records']==[] and m['questions']==['port']


@pytest.mark.parametrize('case',['partial','blind','eccentric','boss','ambiguous','reverse','wrong_rim','extra','unsupported'])
def test_do_not_promote_unproven_bores(case):
    v,f,e=port()
    if case=='partial':e[3]['arc_geometry']['sweep_radians']=math.pi
    if case=='blind':f[5]['normal']=ix.Z
    if case=='eccentric':e[1]['arc_geometry']['center'][1]+=.03
    if case=='boss':f[2]['sense']=1
    if case=='ambiguous':f[3]['edge_tags'].append(0)
    if case=='reverse':f[3]['normal']=ix.BACK
    if case=='wrong_rim':f[1]['radius2']=.4
    if case=='extra':v['face_tags'].append(8)
    if case=='unsupported':e[4]['arc_geometry']=None
    assert ix.mouth_port(v,f,e,18.) is None


def test_opposed_setup_and_region_provenance():
    for model in ('3','4A','4C','5'):
        assert ix.placements(dict(machine=model,allow_flip=False),[ix.Z,ix.BACK]) is None
        pair=ix.placements(dict(machine=model,allow_flip=True),[ix.Z,ix.BACK])
        assert [f['station']for f in pair]==[1,2]
    record=dict(feature_id='m')
    job=dict(strategy='opposed',marks=['m'],holes=[],flat=[])
    assert ix.links(job,record,['SRC_FRONT'])==[]
    assert ix.links(job,record,['REST_MARK'])==['REST_MARK']
    assert ix.supplemental_links('反面台阶',['SRC_FRONT','SRC_BACK'])==['SRC_BACK']


def test_micro_geometry_is_catalog_only():
    t=cutters.spec('08-00100-00020')
    assert t['inventory']=='CATALOG_NOT_MEASURED' and t['selected_id'].startswith('catalog:')
    dims=cutters.fields(t)
    assert (dims['TlDiameterBuilder'],dims['TlFluteLnBuilder'],dims['TlShankDiaBuilder'])==(.2,.4,4.)
    assert dims['TlCor1RadBuilder']==0. and dims['TlNumFlutesBuilder']==2


def partition():
    raw,faces,edges=port()
    row=ix.mouth_port(raw,faces,edges,18.)
    a=dict(bounds=[0.,0.,2.,30.,40.,18.],faces=[dict(f,tag=k) for k,f in faces.items()]+[dict(tag=6)])
    a['faces'][0].update(bounds=[0.,0.,18.,30.,40.,18.])
    a['faces'][5].update(bounds=[0.,0.,2.,30.,40.,2.])
    m=dict(unassigned=[1,2,3,4,6],total_faces=7,
           references=[dict(tag=0,direction='+Z'),dict(tag=5,direction='-Z')])
    job=dict(items=[row],large=[row],shell_groups={'直壁与外形':[6]})
    return a,m,job


def test_proven_ports_reassigned_once_and_references_preserved():
    a,m,job=partition()
    raw=copy.deepcopy(m)
    assert ix.opposed_partition(a,m,job)=={6}
    assert m==raw and job['shell']==[6] and job['references']==m['references']


@pytest.mark.parametrize('case',['unproven','unowned','repeated','interior','wrong_direction','shared','bad_count'])
def test_partition_rejects_ambiguous_and_partial_evidence(case):
    a,m,job=partition()
    if case=='unproven':job['large'][0]['dimensions'].pop('native_basis')
    if case=='unowned':m['unassigned'].remove(6)
    if case=='repeated':job['items'].append(dict(feature_id='other',face_tags=[1]))
    if case=='interior':a['faces'][5]['bounds'][5]=3.
    if case=='wrong_direction':m['references'][0]['direction']='-Z'
    if case=='shared':m['unassigned'].append(0)
    if case=='bad_count':m['total_faces']=6
    with pytest.raises(ValueError):ix.opposed_partition(a,m,job)


def audit():
    a,m,job=partition()
    ix.opposed_partition(a,m,job)
    state=dict(rows=[],operations=['SRC_FRONT','REST_BEVEL','REST_CORNER'],auxiliary=[
        dict(name='SRC_FRONT',retained=True,face_tags=[]),
        dict(name='REST_BEVEL',retained=True,face_tags=[1]),
        dict(name='REST_CORNER',retained=True,face_tags=[6])])
    scans=[dict(faces={str(i):dict(count=3,stock=[],missing=[]) for i in range(7)}) for _ in range(2)]
    links={'port':['SRC_FRONT','REST_BEVEL'],'SHELL_直壁与外形':['SRC_FRONT']}
    return job,state,scans,links,dict.fromkeys(links,True)


def test_reference_is_sampled_at_both_offsets_without_claiming_a_cut():
    job,state,scans,links,confirmed=audit()
    scans[1]['faces']['5']['missing']=[2]
    ix.opposed_checks(job,state,scans,links,confirmed)
    assert confirmed['REF_0'] and not confirmed['REF_5']
    assert len(job['reference_checks'])==2 and job['reference_checks'][1]['checks'][1]['missing']==1
    assert links=={'port':['SRC_FRONT','REST_BEVEL'],'SHELL_直壁与外形':['SRC_FRONT','REST_CORNER']}


def test_area_scoped_finishes_do_not_claim_other_regions():
    job,state,scans,links,confirmed=audit()
    for name in ['REST_LANDS','REST_FLAT_01']:
        state['operations'].append(name)
        state['auxiliary'].append(dict(name=name,face_tags=[6],retained=True))
        links['port'].append(name)
    ix.opposed_checks(job,state,scans,links,confirmed)
    assert links['port']==['SRC_FRONT','REST_BEVEL']


@pytest.mark.parametrize('case',['missing_face','single_scan','unretained','stale_link','repeated'])
def test_ownership_audit_requires_both_scans_and_actual_operations(case):
    job,state,scans,links,confirmed=audit()
    if case=='missing_face':scans[1]['faces'].pop('5')
    if case=='single_scan':scans.pop()
    if case=='unretained':state['auxiliary'][1]['retained']=False
    if case=='stale_link':links['port'].append('REST_FLAT_01')
    if case=='repeated':job['shell_groups']['直壁与外形'].append(1)
    with pytest.raises(ValueError):ix.opposed_checks(job,state,scans,links,confirmed)


def test_flat_and_rear_have_no_phantom_links():
    rear=dict(feature_id='rear',dimensions=dict(access_axis=ix.BACK))
    flat=dict(feature_id='flat',dimensions=dict(access_axis=ix.BACK))
    job=dict(strategy='opposed',marks=[],holes=[],flat=[flat])
    assert ix.links(job,rear,['SRC_FRONT'])==[]
    assert ix.links(job,flat,['SRC_BACK'])==[]
    assert ix.links(job,flat,['REST_FLAT_01'])==['REST_FLAT_01']


@pytest.mark.parametrize('case',['correct','missing','duplicate','wrong_floor','wrong_type','not_committed','reused'])
def test_opposed_recognition_commits_unique_holes_before_drilling(case):
    from types import SimpleNamespace as Obj
    faces={t:Obj(Tag=t) for t in (6,7,8,9,10)}
    def feature(number,*tags):
        return Obj(Type='STEP1POCKET',Tag=number,GetFaces=lambda:[faces[t] for t in tags])
    first=feature(32,7,6)
    second=feature(33,9,8)
    found=[second,first]
    prior=feature(30,10)
    committed=[prior]
    if case=='missing':found.pop()
    if case=='duplicate':found.append(feature(34,6,7))
    if case=='wrong_floor':found[0]=feature(33,8,10)
    if case=='wrong_type':second.Type='STEP2POCKET'
    if case=='reused':committed.append(first)
    calls=[]
    def commit():
        calls.append('commit')
        if case!='not_committed':committed.extend(found)
    builder=Obj(SetSearchGeometry=lambda seq:calls.append([f.Tag for f in seq]),
                SetFeatureTypes=lambda types:calls.append(types),
                SetMachiningAccessDirection=lambda dirs,tol:calls.append((dirs,tol)),
                FindFeatures=lambda:found,Commit=commit,Destroy=lambda:calls.append('destroy'))
    setup=Obj(CreateFeatureRecognitionBuilder=lambda _:builder)
    part=Obj(CAMSetup=setup,CAMFeatures=committed,
             Directions=Obj(CreateDirection=lambda p,v,opt:v))
    body=Obj(GetFaces=lambda:list(faces.values()))
    rb=Obj(RecognitionEnum=Obj(Parametric=1),GeometrySearch=Obj(Selected=2))
    nx=Obj(CAM=Obj(CAMObject=Obj(Null=None),FeatureRecognitionBuilder=rb),
           SmartObject=Obj(UpdateOption=Obj(WithinModeling=1)),
           Point3d=lambda *p:p,Vector3d=lambda *d:d)
    job=dict(holes=[dict(face_tags=[6,7])],flat=[dict(face_tags=[8,9])])
    if case=='correct':
        result=ix.opposed_features(part,body,job,nx)
        assert result[6] is result[7] is first
        assert result[8] is result[9] is second
        assert set(result)=={6,7,8,9}
        assert calls==[[6,7,8,9],([ix.Z,ix.BACK],.01),['STEP1POCKET'],'commit','destroy']
        assert committed==[prior,second,first]
    else:
        with pytest.raises(ValueError):
            ix.opposed_features(part,body,job,nx)
        assert calls[-1]=='destroy'
        if case not in ('not_committed','reused'):assert 'commit' not in calls
