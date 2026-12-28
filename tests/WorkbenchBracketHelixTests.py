"""Offline J027 axes and descending trajectories with synthetic flat cuts."""
import json
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/d) for d in ('src', 'runtime/xc', 'runtime/p08')]
from WorkbenchBracketHelix import verify


KEY = 'SRC_BORE_R1'
HOLE = dict(center=[0.,8.,-4.], depth=8., diameter=38.1, native_depth=8., native_diameter=38.1, axis=[0,1,0])
MSYS = 'MSYS/0,0,0,1,0,0,0,0,1'


def sample(*, pitch=.4, layers=10, split=1, pieces=4, drift=0.):
    # J027 maps to X, -Z, Y. As on the NX export, the first descending
    # pass begins 1.5 mm above the finished +Y web face.
    lines = ['TOOL PATH/'+KEY+',TOOL,SRC_AT005', 'TLDATA/MILL,12,0,75,0,0', MSYS,
             '$$ centerline data', 'LOAD/TOOL,3,ADJUST,3', 'RAPID', 'GOTO/0,4,27,0,0,1',
             'FEDRAT/MMPM,150', 'GOTO/0,4,9.5']
    z = 9.5
    def arc(c, r, end, suffix=''):
        lines.append('CIRCLE/%.4f,%.4f,%.4f,0,0,-1,%.4f,.02,.5,12,0%s'%(c.real,c.imag+4,z,r,suffix))
        lines.append('GOTO/%.4f,%.4f,%.4f'%(end.real,end.imag+4,z))
    for i in range(layers):
        lines.append('FEDRAT/150')
        arc(1.95, 1.95, 3.9)
        lines.append('FEDRAT/600')
        direction = 1
        for j in range(split):
            dz = 9.5/(layers*split)
            z -= dz
            turns = dz/pitch
            a = math.tau*turns+drift
            direction *= complex(math.cos(a),math.sin(a))
            arc(0, 3.9, 3.9*direction, ',TIMES,%d'%math.ceil(turns-1.e-8))
        arc(-4.575*direction, 8.475, -13.05*direction)
        for j in range(1, pieces+1):
            a = math.tau*j/pieces
            arc(0, 13.05, -13.05*direction*complex(math.cos(a),math.sin(a)))
        arc(-6.525*direction, 6.525, 0)
    lines.extend(['RAPID', 'GOTO/0,4,27', 'END-OF-PATH'])
    return '\n'.join(lines)+'\n'


def check(text, *, key=KEY, seg=HOLE, tool=12., radius=3.9, pitch=.4, limit=1.):
    return verify(text,key,seg,tool,radius,pitch,limit)


@pytest.mark.parametrize('split,pieces', [(1,1), (1,2), (1,3), (1,4), (2,5), (3,8)])
def test_partial_turns_and_arbitrary_final_arc_splits(split, pieces):
    text = sample(split=split, pieces=pieces)
    data = check(text.replace(KEY,KEY+'0')+text)
    assert data['layers'] == data['closed_orbits'] == 10
    assert data['layer_drops_mm'] == pytest.approx([.95]*10)
    assert data['max_layer_mm'] == pytest.approx(.95)
    assert data['pitch_mm'] == pytest.approx([.4]*10, abs=.00001)
    assert data['turns'] == pytest.approx([2.375]*10, abs=.00001)
    assert data['max_ramp_deg'] == pytest.approx(math.degrees(math.atan2(.4, math.tau*3.9)), abs=.00001)
    assert data['requires_ipw'] and not data['radial_stepover_verified']
    json.dumps(data, allow_nan=False)


def test_historical_pitch_and_layer_are_separate_checks():
    text = sample(pitch=1., layers=2)
    old = check(text, pitch=1., limit=5.)
    assert old['turns'] == old['layer_drops_mm'] == [4.75,4.75]
    assert old['pitch_mm'] == [1.,1.]
    with pytest.raises(ValueError, match='每转'):
        check(text, limit=5.)
    with pytest.raises(ValueError, match='单层'):
        check(text, pitch=1.)


def test_correct_pitch_does_not_bound_depth_even_with_short_descending_arcs():
    text = sample(pitch=.4, layers=5, split=2)
    with pytest.raises(ValueError, match='单层'):
        check(text)


def test_msys_translation_is_not_a_change_to_the_hole():
    text = sample().replace(MSYS, 'MSYS/2,-3,6,1,0,0,0,0,1')
    assert check(text, seg=dict(HOLE, center=[2.,5.,2.]))['layers'] == 10
    with pytest.raises(ValueError):
        check(text)


@pytest.mark.parametrize('before,after', [
    (KEY,KEY+'0'), ('MILL,12','MILL,10'), (MSYS,'MSYS/0,0,0,1,0,0,0,1,0'),
    ('27,0,0,1','27,0,1,0'), ('GOTO/0,4,9.5','GOTO/0,4,7.5'),
    ('FEDRAT/600','RAPID'), ('FEDRAT/600','CUTCOM/LEFT'),
    (',TIMES,3',',TIMES,2'), (',TIMES,3',',TIMES,4'), (',TIMES,3',',TIMES,1.5'),
    ('3.9000,.02','4.0000,.02'), ('0,0,-1,3.9000','0,0,1,3.9000'),
    ('CIRCLE/0.0000,4.0000,8.5500', 'CIRCLE/0.0010,4.0000,8.5500'),
    ('GOTO/0,4,27\n','GOTO/0,4,26\n'), ('END-OF-PATH',''), ('GOTO/0,4,9.5','GOTO/nan,4,9.5'),
])
def test_incomplete_or_unsafe_motion(before,after):
    text = sample()
    assert before in text
    with pytest.raises(ValueError):
        check(text.replace(before, after, 1))


@pytest.mark.parametrize('kwargs', [
    dict(seg=dict(HOLE, axis=[0,-1,0])), dict(seg=dict(HOLE, native_depth=8.1)),
    dict(seg=dict(HOLE, center=[0.,8.,-3.9])), dict(radius=4.), dict(tool=10.), dict(limit=float('inf')),
    dict(pitch=float('nan')), dict(radius=None), dict(key='SRC_BORE_R')
])
def test_wrong_target(kwargs):
    with pytest.raises(ValueError):
        check(sample(), **kwargs)


def test_no_duplicate_or_direct_plunge():
    text = sample()
    with pytest.raises(ValueError):
        check(text+text)
    with pytest.raises(ValueError, match='扎刀'):
        check('\n'.join(l for l in text.splitlines() if 'TIMES,' not in l))


def test_consistent_but_wrong_last_angle_and_missing_terminal_arc():
    with pytest.raises(ValueError, match='每转'):
        check(sample(drift=.02))
    lines = sample().splitlines()
    i = next(i for i,s in enumerate(lines) if '13.0500,.02' in s)
    # Removing an intermediate point just combines two valid arcs. End
    # the orbit one quarter turn early and keep the exit arc consistent.
    x, y, z = map(float, lines[i+5][5:].split(','))
    del lines[i+6:i+8]
    lines[i+6] = 'CIRCLE/%.4f,%.4f,%.4f,0,0,-1,6.525,.02,.5,12,0'%(x/2,(y+4)/2,z)
    with pytest.raises(ValueError):
        check('\n'.join(lines))
