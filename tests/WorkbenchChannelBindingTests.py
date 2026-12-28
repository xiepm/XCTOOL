from copy import deepcopy
import pytest
import WorkbenchIndexed as ix


def plan():
    def bore(kind,tags,axis,typ):
        return dict(kind=kind,face_tags=tags,dimensions=dict(access_axis=axis,
            seed_face_tags=tags[:1],native_types=[typ]))
    return dict(axes=[ix.Z,(0,1,0),(-1,0,0)],holes=[
        bore('cone_bottom_bore',[1,2],ix.Z,'STEP1POCKET'),
        bore('indexed_cone_bore',[3,4],(0,1,0),'STEP1POCKET'),
        bore('intersecting_cone_bore',[5,6,7],(0,1,0),'STEP1POCKET'),
        bore('indexed_stepped_bore',[8,9,10,11],(-1,0,0),'STEP2POCKET'),
        bore('interrupted_through_bore',[12],(0,1,0),'STEP1HOLE')])


def test_channel_groups_each_physical_hole_before_creating_the_first_operation(monkeypatch):
    job=plan()
    backup=deepcopy(job)
    batches=[]
    def commit(part,body,nx,targets,axes):
        axis,=axes
        batches.append((axis,len(targets)))
        return {t:(key,typ) for key,typ in targets.items() for t in key}
    monkeypatch.setattr(ix,'_commit_bores',commit)
    out=ix.channel_features(None,None,job,None)
    assert set(out)==set(range(1,13))
    assert out[8]==out[11] and out[8][1]=='STEP2POCKET' and out[12][1]=='STEP1HOLE'
    assert batches==[(ix.Z,1),((0,1,0),3),((-1,0,0),1)]
    assert job==backup


@pytest.mark.parametrize("update",[
    dict(access_axis=(0,0,-1)),dict(access_axis=(0,0,0)),dict(seed_face_tags=[2]),
    dict(native_types=[]),dict(native_types=['STEP1POCKET','STEP1HOLE']),dict(native_types=['STEP1HOLE'])])
def test_unproved_channel(update):
    j=plan()
    j['holes'][1]['dimensions'].update(update)
    with pytest.raises(ValueError):ix.channel_targets(j)


@pytest.mark.parametrize('tags',[[1,3],[3,3],[]])
def test_bad_ownership(tags):
    j=plan()
    j['holes'][1]['face_tags']=tags
    with pytest.raises(ValueError):ix.channel_targets(j)
