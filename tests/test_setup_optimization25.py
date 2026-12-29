"""Offline setup planning. Analytic scans and the bundled catalog, no NX run."""
from copy import deepcopy
import json
import math
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/folder) for folder in ('src','runtime/xc','runtime/p08')]
import WorkbenchIndexed as ix
import WorkbenchPreflight as preflight
import xc_nx_classification as classification
import xc_nx_regions as nr

Z,BACK=ix.Z,ix.BACK
X,Y=(1.,0.,0.),(0.,1.,0.)
NX,NY=(-1.,0.,0.),(0.,-1.,0.)


def case(entries,model='5',height=40.,flip=True):
    """One synthetic FBM observation per cylinder. Retain the original mouth."""
    faces=[dict(tag=1,uf_type=22,point=[0,0,height],normal=list(Z),edge_tags=[])]
    edges=[]
    scans={}
    for i,(axis,z) in enumerate(entries):
        tag=10*(i+1)
        entry=[15.+15.*axis[0],15.+15.*axis[1],z]
        end=[p-30.*v for p,v in zip(entry,axis)]
        inward=[-v for v in axis]
        faces.append(dict(tag=tag,uf_type=16,point=entry,direction=inward,sense=-1,
                          radius=1.25,uv_bounds=[0.,math.tau],edge_tags=[tag,tag+1]))
        for j,p in enumerate((entry,end)):
            rim=[p[0],p[1],p[2]+1.25]
            faces.append(dict(tag=tag+j+1,uf_type=22,normal=list(axis) if not j else inward,
                              point=p,edge_tags=[tag+j,tag+2+j]))
            edges.append(dict(tag=tag+j,body_tag=5,face_tags=[tag,tag+j+1],vertices=[rim,rim],
                              arc_geometry=dict(center=p,radius=1.25,sweep_radians=math.tau)))
            edges.append(dict(tag=tag+2+j,body_tag=5,face_tags=[tag+j+1,tag+3]))
        faces.append(dict(tag=tag+3,uf_type=22,edge_tags=[tag+2,tag+3]))
        vals=dict(DIAMETER_1=2.5,DEPTH=30.)
        for j,c in enumerate('XYZ'):
            vals[c+'_POSITION']=entry[j]
            vals[c+'_ORIENTATION_D']=inward[j]
        obs=dict(mode='Parametric',type='STEP1HOLE',parameters=dict(values=vals))
        scan=scans.setdefault(str(axis),dict(direction=list(axis),restored=True,status='ok',
               modes=[dict(mode='Parametric',status='ok')],features=[]))
        scan['features'].append(dict(face_tags=[tag],observations=[obs]))
    bounds=[0.,0.,0.,30.,30.,height]
    analysis=dict(faces=faces,edges=edges,units='mm',body_tag=5,part_tag=7,bounds=bounds)
    report=dict(status='ok',restored=True,other_directions=scans,threads=[],features=[],
                face_inventory=dict(supplement_ids=[]))
    found=[]
    classification._uncovered_bores(nr.Body(analysis),report,found,{'hole':{}})
    assert len(found)==len(entries)
    holes=[dict(level='P4',kind=h['kind'],label='侧向通孔',feature_id=h['feature_id'],
                face_tags=h['face_tags'],dimensions=h['descriptor']) for h in found]
    items=holes+[dict(level='P1',kind='open_pocket',feature_id='POCKET',
                      face_tags=[2],dimensions=dict(seed_face_tags=[2]))]
    origin=[0.,0.,height]
    binding=dict(contract='xc.nx_setup.v1',part_tag=7,mcs_tag=9,mcs_name='MCS_MAIN',mcs_origin=list(origin),
                 fixture_offset=1,workpiece_tag=10,workpiece_name='WORKPIECE',body=dict(tag=5,bounds=bounds),
                 blank=dict(kind='auto_block'),clearance=None)
    library=dict(path=str(next((ROOT/'runtime/installed').rglob('XCWB_V9_Complex.ms'))),sha256=ix.catalog.V9)
    ctx=dict(machine=model,allow_flip=flip)
    plan=dict(analysis=analysis,nx_feature_recognition=report,process_lookup=dict(
              context=ctx,tool_library=library,items=deepcopy(items)),
              config=dict(mcs_origin=origin,fixture_offset=1,setup_binding=binding))
    job=dict(strategy='prismatic',holes=holes,items=items,large=[],floors=[2],shell=[])
    return plan,job,[Z]+list(dict.fromkeys(a for a,_ in entries))


@pytest.mark.parametrize('model,axes',[('4A',[Y,NY]),('4B',[X,NX]),('5',[X,Y])])
def test_full_side_batches_move_to_one_rear_visit_and_roundtrip(model,axes):
    plan,job,input_axes=case([(axes[0],2.),(axes[1],6.),(axes[0],12.)],model)
    ctx=plan['process_lookup']['context']
    before=deepcopy(job['items'])
    raw=ix.hole_jobs(plan,job,{})
    assert ix._obstructed(ix.placements(ctx,input_axes),raw,plan['analysis']['bounds'])==set(axes)
    assert ix.placements(ctx,input_axes,axes)[-1]['station']==3
    result=ix.plan_stations(plan,job,input_axes)
    assert result['items']==before and len(result['holes'])==3
    assert result['shared_back_axes']==sorted(axes)
    assert [f['station'] for f in result['fixtures']]==[1,2,2]
    assert [f['support'] for f in result['fixtures']]==[Z,BACK,BACK]
    assert not ix._obstructed(result['fixtures'],raw,plan['analysis']['bounds'])
    restored=json.loads(json.dumps(result))
    assert ix.verify_plan(plan,restored,for_generation=True)==result['fixtures']
    assert preflight.frame_keys(restored['axes'],restored['fixtures'])==input_axes
    assert '2 个方向共用反面支承' in dict(ix.preview(restored,axes[0]))['装夹与转位']
    assert sum(len(s) for _,_,s in ix.hole_jobs(plan,restored,{}))==6


@pytest.mark.parametrize('model',['3','4C','4A','4B','5'])
def test_no_flip_and_fixed_axis_machines(model):
    assert ix.plan_stations(*case([(X,2.),(Y,6.)],model,flip=False)) is None
    job=ix.plan_stations(*case([(X,2.),(Y,6.)],model))
    if model!='5':
        assert 'shared_back_axes' not in job
        assert [f['station'] for f in job['fixtures']]==[1,2,3]


def test_one_obstructed_stage_on_back_excludes_whole_direction():
    plan,job,axes=case([(X,2.),(Y,6.),(X,37.)])
    result=ix.plan_stations(plan,job,axes)
    assert 'shared_back_axes' not in result and result['separate']==sorted([X,Y])
    assert [f['support'] for f in result['fixtures']]==[Z,X,Y]


@pytest.mark.parametrize('fault',['depends','stage','upper_face','crossing','assembly'])
def test_unverified_or_ordered_side_drills_keep_dedicated_mounts(fault):
    plan,job,axes=case([(X,2.),(Y,6.)])
    if fault=='depends':job['holes'][1]['depends_on']=[job['holes'][0]['feature_id']]
    if fault=='stage':job['holes'][1]['stages']=[dict(predecessors=['SRC_FRONT'])]
    if fault=='upper_face':plan['analysis']['faces'][0]['point'][2]-=1.
    if fault=='crossing':job['holes'][1]['dimensions']['crossing_face_tags']=[10]
    if fault=='assembly':plan['dependencies']=['earlier_mount']
    result=ix.plan_stations(plan,job,axes)
    assert 'shared_back_axes' not in result and result['separate']==sorted([X,Y])
    assert [f['support'] for f in result['fixtures']]==[Z,X,Y]


def test_first_datum_stays_first_and_same_plate_indexing_avoids_reversal():
    plan,job,axes=case([(NX,11.),(NY,16.),(Y,21.),(X,26.)],flip=False)
    result=ix.plan_stations(plan,job,axes)
    assert result['axes']==[Z,NX,NY,X,Y]
    assert {f['station'] for f in result['fixtures']}=={1}
    assert ix.verify_plan(plan,result)==result['fixtures']
    plan,job,axes=case([(X,2.),(Y,6.),(NX,12.)])
    result=ix.plan_stations(plan,job,axes)
    assert result['axes']==[Z,NX,X,Y]
    assert [f['support'] for f in result['fixtures']]==[Z,Z,BACK,BACK]


@pytest.mark.parametrize('fault',['mcs','entry','missing','axis','guard','stock','unknown','flip'])
def test_tamper_or_changed_conditions_rejected(fault):
    plan,job,axes=case([(X,2.),(Y,6.)])
    ix.plan_stations(plan,job,axes)
    if fault=='mcs':plan['config']['mcs_origin'][0]=.1
    if fault=='entry':next(iter(plan['nx_feature_recognition']['other_directions'].values()))['restored']=False
    if fault=='missing':job['holes'].pop()
    if fault=='axis':job['shared_back_axes']=[Y,Y]
    if fault=='guard':job['fixtures'][-1]['support']=Z
    if fault=='stock':job['shell']=[3]
    if fault=='unknown':job['holes'][0]['dimensions']['crossing_face_tags']=[52]
    if fault=='flip':plan['process_lookup']['context']['allow_flip']=False
    with pytest.raises(ValueError):ix.verify_plan(plan,job)


def test_ordered_reuses_earlier_rear_without_crossing_stock_dependencies():
    ctx=dict(machine='4A',allow_flip=True)
    axes=[Z,BACK,X,Y,(0.,.6,-.8)]
    frames=ix.placements(ctx,axes,ordered=True)
    assert [f['axis'] for f in frames]==axes
    assert [f['support'] for f in frames]==[Z,BACK,X,BACK,BACK]
    assert [f['station'] for f in frames]==[1,2,3,4,4]
    forced=ix.placements(ctx,axes,separate=[Y],ordered=True)
    assert [f['station'] for f in forced]==[1,2,3,4,5]


def test_schema_example_and_invalid_shared_requests():
    import jsonschema
    schema=json.loads((ROOT/'schemas/xc_stations.schema.json').read_bytes())
    sample=json.loads((ROOT/'schemas/xc_shared_back25.example.json').read_bytes())
    jsonschema.validate(sample,schema)
    for bad in ([X],[X,X],[X,Z]):
        sample['multiside']['shared_back_axes']=[list(v) for v in bad]
        with pytest.raises(jsonschema.ValidationError):jsonschema.validate(sample,schema)


TILT=(.6,0.,.8)


def regional(tilt_y=22.,model='5',flip=True):
    """Two complete, distinct cylinder observations between exterior caps."""
    plan,_,_=case([],model,height=12.,flip=flip)
    a=plan['analysis']
    a.update(size=[30.,30.,12.],faces=[])
    report=plan['nx_feature_recognition']
    plan['config'].update(automatic_hole_method='mixed',automatic_rough_family='mixed')
    plan['config']['setup_binding']['blank']['bounds']=list(a['bounds'])
    for i,normal in enumerate((Z,BACK,X,NX,Y,NY),1):
        box=list(a['bounds'])
        j=next(k for k,v in enumerate(normal) if v)
        box[j]=box[j+3]=box[j+3 if normal[j]>0 else j]
        f=dict(tag=i,normal=normal,uf_type=22,bounds=box,edge_tags=[],point=box[:3])
        for g in a['faces']:
            if g['normal'][j]!=0:continue
            tag=100+len(a['edges'])
            g['edge_tags'].append(tag)
            f['edge_tags'].append(tag)
            a['edges'].append(dict(tag=tag,body_tag=5,face_tags=[g['tag'],i]))
        a['faces'].append(f)
    for tag,axis,p,h,span,caps in [(10,X,[30.,5.,6.],30.,30.,(3,4)),
                                  (20,TILT,[24.,tilt_y,12.],15.,19.5,(1,2))]:
        inward=[-v for v in axis]
        a['faces'].append(dict(uf_type=16,tag=tag,radius=3.,sense=-1,direction=inward,point=p,
                               uv_bounds=[0.,math.tau],edge_tags=[tag,tag+1]))
        for j,t in enumerate(caps):
            a['faces'][t-1]['edge_tags'].append(tag+j)
            center=[x-j*h*v for x,v in zip(p,axis)]
            pt=[center[0],center[1]+3.,center[2]]
            a['edges'].append(dict(tag=tag+j,body_tag=5,face_tags=[tag,t],vertices=[pt,pt],
                  arc_geometry=dict(sweep_radians=math.tau,radius=3.,center=center),
                  kind='3',linear=False,circular=axis==X))
        values=dict(DEPTH=span,DIAMETER_1=6.)
        for j,c in enumerate('XYZ'):
            values[c+'_POSITION']=p[j]+.5*(span-h)*axis[j]
            values[c+'_ORIENTATION_D']=inward[j]
        obs=dict(mode='Parametric',type='STEP1HOLE',parameters=dict(values=values))
        scan=dict(direction=list(axis),status='ok',restored=True,modes=[dict(mode='Parametric',status='ok')],
                  features=[dict(face_tags=[tag],observations=[obs])])
        if axis==X:report['other_directions']['X']=scan
        else:report['inclined_queries']=[scan]
    detected=[]
    classification._uncovered_bores(nr.Body(a),report,detected,{'hole':{}})
    assert [h['kind'] for h in detected]==['radial_through_bore','inclined_through_bore']
    plan['process_lookup']['items']=[dict(level='P4',kind=h['kind'],feature_id=h['feature_id'],
             face_tags=h['face_tags'],dimensions=h['descriptor']) for h in detected]
    return plan


@pytest.mark.parametrize('model',['4B','5'])
def test_regional_finishes_positive_tilt_before_side_remount(model):
    import WorkbenchRegions as regions
    plan=regional(model=model)
    orig=deepcopy(plan)
    job=regions.plan(plan)
    assert job['axes']==[Z,TILT,X] and plan==orig
    old=list(regions.placements(plan['process_lookup'],dict(axes=[Z,X,TILT])))
    actual=list(regions.placements(plan['process_lookup'],job))
    assert [v[0] for v in old]==[1,2,3] and [v[0] for v in actual]==[1,1,2]
    assert list(preflight.frame_keys(job['axes']))==[v[2] for v in actual]
    assert regions.plan(regional(model=model,flip=False)) is None


@pytest.mark.parametrize('defect',['intersection','shell','dependency','missing_scan','envelope'])
def test_regional_never_moves_an_unproven_or_dependent_hole(defect):
    import WorkbenchRegions as regions
    plan=regional(tilt_y=6. if defect=='envelope' else 22.)
    side,tilt=plan['process_lookup']['items']
    if defect=='intersection':tilt['dimensions']['crossing_face_tags']=[10]
    if defect=='dependency':tilt['depends_on']=[side['feature_id']]
    if defect=='missing_scan':plan['nx_feature_recognition']['inclined_queries'][0]['restored']=False
    expected=[Z,X,TILT]
    if defect=='shell':
        faces={f['tag']:f for f in plan['analysis']['faces']}
        assert regions._front_indexes(plan,expected,[dict(axis=X)],faces)==expected
    else:assert regions.plan(plan)['axes']==expected
