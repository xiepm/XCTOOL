"""Synthetic paths exercising location only. No clearance or pass inference."""
import math
import hashlib
import json

import pytest

import WorkbenchProbeEnvelope as envelope


def test_station_inverse_and_finite_flute_on_downfeed():
    p = envelope._local([4,7,4,1,0,0,0,-1,0], [5,6,8])
    assert p==(1.,1.,-4.)
    assert envelope._gap((1,1,1), (1,0,0),(1,2,0),None,.3,.8) is None
    # Last half of the line is below the finite flute, even though the projection overlaps.
    assert envelope._gap((2,0,0),(0,0,0),(2,0,-2),None,.2,1.)==pytest.approx(.8)


def test_directed_arc_cannot_be_replaced_by_its_chord():
    p,q = (1,0,0),(0,1,0)
    ccw = ((0,0,0,0,0,-1,1),0.,math.pi/2,None)
    assert envelope._gap((.5,.5,0),p,q,ccw,.1,1.)==pytest.approx(.9-math.sqrt(.5))
    assert envelope._gap((.5,.5,0),p,q,None,.1,1.)==pytest.approx(-.1)


def test_binds_to_complete_clsf_and_prepath(tmp_path):
    path=tmp_path/'cleanup.cls'
    raw=b"""TOOL PATH/REST_MARK,TOOL,EXAMPLE
TLDATA/MILL,0.2000,0.0000,45.0,0.,0.
MSYS/0,0,0,1,0,0,0,1,0
RAPID
GOTO/0,0,5,0,0,1
FEDRAT/MMPM,2.4
GOTO/0,0,0
GOTO/1,0,0
END-OF-PATH
"""
    path.write_bytes(raw)
    pre=dict(items=[dict(record=dict(name='REST_MARK',kind='micro',fl=.4,d=.2))],
             allowed=True,simulation_only=True,production_release=False,errors=[])
    payload=json.dumps(pre).encode()
    (tmp_path/'prepath.json').write_bytes(payload)
    move=dict(clear=True,points=3,axis=[0,0,1])
    state=dict(final_verification='cleanup',operations=['REST_MARK'],production_release=False,
               prepath_sha256=hashlib.sha256(payload).hexdigest(),multiside={'strategy':'opposed'},
               cleanup=dict(clsf_sha256=hashlib.sha256(raw).hexdigest(),
                            motion=dict(unresolved=[],operations={'REST_MARK':move})))
    points=[(.5,.2,.1)]
    assert envelope.locate(tmp_path,state,points)==[(.1,'REST_MARK',8)]
    move['axis']=[0,0,-1]
    assert envelope.locate(tmp_path,state,points) is None
    path.write_bytes(raw+b' ')
    with pytest.raises(ValueError):
        envelope.locate(tmp_path,state,points)
