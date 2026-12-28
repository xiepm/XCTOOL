"""Report actual clearance evidence in the same rollback as axis and point checks."""
import pytest
from WorkbenchFixedReport import checked_axes


def test_shoulder_failure_keeps_both_reasons_and_no_false_axis_alarm():
    names=['SRC_REST_LEFT','SRC_REST_RIGHT']
    ev={n:{'axis':[sign,0,0]} for n,sign in zip(names,(-1,1))}
    motions={n:dict(axis=ev[n]['axis'],points=15,clear=False,error='直降刀底净空待核 '+line)
             for n,line in zip(names,('L13','L12'))}
    with pytest.raises(ValueError) as error:
        checked_axes(names,ev,motions,True,'5')
    message=str(error.value)
    assert '方向' not in message
    assert all(k in message for k in names+['L13','L12','2 道'])
    for row in motions.values():
        row.update(clear=True,error=None)
    assert checked_axes(names,ev,motions,True,'5')==dict(zip(names,('−X','+X')))


@pytest.mark.parametrize(('overrides','reason'),[
    ({'points':0},'无有效刀位点'),({'clear':None},'净空'),
    ({'axis':[1,0,0]},'方向与刀轴不一致'),({'axis':[float('nan'),0,1]},'无效')])
def test_motion_issues_stop_generation(overrides,reason):
    row=dict(points=12,axis=[0,0,1],clear=True)
    row.update(overrides)
    with pytest.raises(ValueError,match=reason):
        checked_axes(['OP'],{'OP':{}},{'OP':row},True,'5')
