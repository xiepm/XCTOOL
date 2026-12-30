"""Keep the actual NX motion error at the opposed drill/seat audit boundary."""
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/f) for f in ('src','runtime/xc','runtime/p08')]
import WorkbenchIndexed as ix

DRILL='SRC_DR_006_1'
SEAT='SRC_DR_006_2'


def sample():
    route=dict(drill_op=DRILL,shoulder_op=SEAT,tool='D6 drill',mill='D6 finish',
               pilot=dict(face_tag=1,depth=15.38205,diameter=6.),
               shoulder=dict(face_tag=2,depth=8.,diameter=10.),seat_plan=dict(pattern='Helical'))
    job=dict(items=[dict(feature_id='h',face_tags=[1,2])],port_routes={'h':route},
             references=[],shell=[],shell_groups={})
    ok=dict(clear=True,axis_match=True,within_flute=True)
    paths={DRILL:dict(ok,reach_mm=15.3821,ptp_match=True),
           SEAT:dict(ok,reach_mm=8.,seat_motion=dict(pattern='Helical',layers=3,closed_orbits=3,depth_mm=8.))}
    state=dict(operations=[DRILL,SEAT],rows=[],auxiliary=[
        dict(name=DRILL,tool=route['tool'],retained=True,segment=route['pilot']),
        dict(name=SEAT,tool=route['mill'],retained=True,segment=route['shoulder'],
             native_area='FACES_CYLINDER_1',ramp_degrees=1.)],
        final_verification='cleanup',cleanup=dict(motion=dict(operations=paths)))
    return job,state,[{'faces':{'1':{},'2':{}}} for _ in range(2)],{'h':[DRILL,SEAT]},{'h':True}


def test_valid_drill_and_seat():
    ix.opposed_checks(*sample())


@pytest.mark.parametrize('op',[DRILL,SEAT])
def test_failed_inspector_preserves_original_message_and_operation(op):
    args=sample()
    args[1]['cleanup']['motion']['operations'][op]={'clear':False,'error':'台肩螺旋轨道不符'}
    with pytest.raises(ValueError,match=op+'.*台肩螺旋轨道不符'):ix.opposed_checks(*args)


@pytest.mark.parametrize('op,key',[(SEAT,'clear'),(SEAT,'axis_match'),(SEAT,'within_flute'),
                                    (SEAT,'reach_mm'),(SEAT,'seat_motion'),(DRILL,'ptp_match')])
def test_missing_path_field_fails_closed(op,key):
    args=sample()
    del args[1]['cleanup']['motion']['operations'][op][key]
    with pytest.raises(ValueError,match=op+'.*'+key):ix.opposed_checks(*args)


@pytest.mark.parametrize('fault',['missing','depth','not_clear','bad_reach','unclosed','missing_angle'])
def test_invalid_motion_proof_reports_operation(fault):
    args=sample()
    paths=args[1]['cleanup']['motion']['operations']
    if fault=='missing':del paths[SEAT]
    if fault=='depth':del paths[SEAT]['seat_motion']['depth_mm']
    if fault=='not_clear':paths[SEAT]['clear']=False
    if fault=='bad_reach':paths[SEAT]['reach_mm']=None
    if fault=='unclosed':paths[SEAT]['seat_motion']['closed_orbits']=2
    if fault=='missing_angle':del args[1]['auxiliary'][1]['ramp_degrees']
    with pytest.raises(ValueError,match=SEAT):ix.opposed_checks(*args)
