"""Legacy multiview hole binding, without a running NX session."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as Obj

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/p) for p in ('src','runtime/xc','runtime/p08')]
import WorkbenchMultiside as multi

FRONT,BACK,SIDE=multi.Z,multi.BACK,(1,0,0)


def case(model='4B'):
    def scan(axis):
        return dict(status='ok',restored=True,direction=list(axis),features=[],
                    modes=[dict(mode='Parametric',status='ok')])
    scans={axis:scan(axis) for axis in (FRONT,BACK,SIDE)}
    report=scans[FRONT]
    report['other_directions']={'-Z':scans[BACK],'+X':scans[SIDE]}
    items,faces,rows,chain=[],[],[],[]
    # Shuffle faces and put the rotary view before the back view in the recipe.
    # Recognition and commits must still follow the cutting axes, not the supports.
    for k,axis,tags,seed,typ in [
            ('countersunk_through_bore',FRONT,[12,11],11,'STEP1HOLE'),
            ('radial_through_bore',SIDE,[41],41,'STEP1HOLE'),
            ('mv_sink_blind',BACK,[22,23,21],21,'STEP1POCKET'),
            ('countersunk_through_bore',FRONT,[31,32],31,'STEP1HOLE')]:
        for tag in tags:faces.append(dict(tag=tag,uf_type=16 if tag==seed else 17))
        scans[axis]['features'].append(dict(face_tags=tags[::-1],observations=[
            dict(mode='Legacy',type='COUNTER_SUNK_HOLE'),dict(mode='Parametric',type=typ)]))
        item=dict(feature_id='HOLE'+str(seed),kind=k,face_tags=tags,level='P5' if axis==BACK else 'P4',
                  dimensions=dict(seed_face_tags=[seed]))
        items.append(item)
        row=dict(deepcopy(item),axis=list(axis),native=[])
        rows.append(row)
        for i in (1,2):
            step=dict(name='OP_%d_%d'%(seed,i))
            row['native'].append(step)
            chain.append((row,step,None,dict(axis=list(axis),face_tag=seed)))
    plan=dict(nx_feature_recognition=report,analysis=dict(faces=faces,part_tag=1,body_tag=2),
              process_lookup=dict(items=items))
    fixtures=multi.setups(dict(machine=model,allow_flip=True),SIDE)
    job=dict(axes=[v['axis'] for v in fixtures],fixtures=fixtures)
    return plan,job,rows,chain[::2]+chain[1::2]


@pytest.mark.parametrize('model',['3','4B'])
def test_complete_physical_bores_group_by_axis_not_support(model):
    args=case(model)
    before=deepcopy(args)
    targets=multi.legacy_bore_targets(*args)
    assert args==before and list(targets)==[FRONT,BACK,SIDE]
    assert targets=={
        FRONT:{frozenset((11,12)):'STEP1HOLE',frozenset((31,32)):'STEP1HOLE'},
        BACK:{frozenset((21,22,23)):'STEP1POCKET'},SIDE:{frozenset([41]):'STEP1HOLE'}}
    if model=='4B':assert args[1]['fixtures'][-1]['support']==BACK


@pytest.mark.parametrize('fault',[
    'deleted_face','legacy_only','wrong_type','partial','duplicate','wrong_direction','rollback',
    'mode_failed','cone_as_seed','face_type','missing_stage','lost_row','foreign_segment','shifted'])
def test_unproved_assignments_are_rejected_before_commit(fault):
    plan,job,rows,chain=case()
    front=plan['nx_feature_recognition']
    back=front['other_directions']['-Z']
    first=front['features'][0]
    if fault=='deleted_face':rows[0]['face_tags'].pop()
    if fault=='legacy_only':first['observations'][1]['mode']='Legacy'
    if fault=='wrong_type':back['features'][0]['observations'][1]['type']='STEP1HOLE'
    if fault=='partial':first['face_tags'].pop()
    if fault=='duplicate':first['observations'].append(dict(first['observations'][1]))
    if fault=='wrong_direction':back['direction']=list(FRONT)
    if fault=='rollback':back['restored']=False
    if fault=='mode_failed':back['modes'][0]['status']='error'
    if fault=='cone_as_seed':rows[0]['dimensions']['seed_face_tags']=[12]
    if fault=='face_type':plan['analysis']['faces'][0]['uf_type']=16
    if fault=='missing_stage':chain.pop()
    if fault=='lost_row':rows.pop()
    if fault=='foreign_segment':chain[0][-1]['face_tag']=31
    if fault=='shifted':chain[0][-1]['axis']=BACK
    with pytest.raises(ValueError):multi.legacy_bore_targets(plan,job,rows,chain)


def simulate_commit(fault=None):
    """Drive the real _commit_bores contract with a new wrapper after Commit."""
    args=case()
    groups=multi.legacy_bore_targets(*args)
    plan=args[0]
    existing=Obj(Tag=99)
    part=Obj(Tag=1,CAMFeatures=[existing],Directions=Obj(CreateDirection=lambda p,v,opt:v))
    body=Obj(Tag=2,OwningPart=part)
    faces={v['tag']:Obj(Tag=v['tag'],GetBody=lambda:body) for v in plan['analysis']['faces']}
    body.GetFaces=lambda:list(faces.values())
    events=[]
    live={}
    def builder(_):
        b=Obj()
        def recognize():
            assert b.RecognitionType=='Parametric' and b.GeometrySearchType=='Selected'
            assert not b.MapFeatures and b.IgnoreExistingFeatures and not b.IgnoreWarnings
            axis,=b.directions
            targets=groups[axis]
            assert b.kinds==sorted(set(targets.values()))
            assert {f.Tag for f in b.selected}==set().union(*targets)
            events.append(('find',axis))
            b.created=[Obj(Tag=min(tags)+100,Type=typ,GetFaces=lambda tags=tags:[faces[t] for t in tags])
                       for tags,typ in targets.items()]
            return b.created
        def commit():
            events.append(('commit',b.directions[0]))
            for candidate in b.created:
                current=Obj(**vars(candidate))
                live[current.Tag]=current
                part.CAMFeatures.append(current)
            if b.directions==[SIDE]:
                if fault=='deleted':part.CAMFeatures.remove(live[111])
                if fault=='changed':live[111].Type='STEP1POCKET'
                if fault=='swapped':live[111].GetFaces=live[131].GetFaces
                if fault=='other_body':faces[12].GetBody=lambda:Obj(Tag=200)
        b.SetSearchGeometry=lambda seq:setattr(b,'selected',seq)
        b.SetFeatureTypes=lambda types:setattr(b,'kinds',types)
        b.SetMachiningAccessDirection=lambda dirs,tol:setattr(b,'directions',dirs)
        b.FindFeatures=recognize
        b.Commit=commit
        b.Destroy=lambda:events.append(('destroy',b.directions[0]))
        return b
    part.CAMSetup=Obj(CreateFeatureRecognitionBuilder=builder)
    rb=Obj(RecognitionEnum=Obj(Parametric='Parametric'),GeometrySearch=Obj(Selected='Selected'))
    nx=Obj(CAM=Obj(CAMObject=Obj(Null=None),FeatureRecognitionBuilder=rb),
           SmartObject=Obj(UpdateOption=Obj(WithinModeling=1)),
           Point3d=lambda *p:p,Vector3d=lambda *d:d)
    if fault=='foreign_part':body.OwningPart=Obj(Tag=9)
    result=multi.legacy_bore_features(part,body,nx,plan,groups)
    assert events==[(action,axis) for axis in groups for action in ('find','commit','destroy')]
    assert part.CAMFeatures[0] is existing and len(part.CAMFeatures)==5
    return result,live


def test_postcommit_live_handles_are_reused_by_spot_and_drill():
    result,live=simulate_commit()
    assert set(result)=={11,12,21,22,23,31,32,41}
    assert result[11] is result[12] is live[111]
    assert result[21] is result[22] is result[23] is live[121]
    assert result[41] is live[141]


@pytest.mark.parametrize('fault',['deleted','changed','swapped','other_body','foreign_part'])
def test_stale_commit_is_never_replaced_by_raw_face_search(fault):
    with pytest.raises(ValueError):simulate_commit(fault)
