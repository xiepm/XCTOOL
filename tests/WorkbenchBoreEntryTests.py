"""Offline entry checks with NX's measured helix and a shortened spiral."""
from copy import deepcopy
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/d) for d in ('src', 'runtime/xc', 'runtime/p08')]
import WorkbenchBoreEntry as entry
import WorkbenchCsvBores as bores


def sample(prefix='5bfae99e', turns=7.74, start=0., drift=0.):
    table, = [k for k in bores.PAIRS if k.startswith(prefix)]
    groups = bores.PAIRS[table][2]
    first, rows = groups[max(groups)]
    template, subtype, builder, cutter, _, kind = bores.RECORDS[rows[0]]
    params = dict(start_type='13', depth_type='11', top_offset='.5', bottom_offset='0',
                  side_stock='-200', floor_stock='-200', depth_per_cut='-2', spindle_rpm='-1', cut_feed='-1')
    src = dict(csv_sha256=table, row_sha256=rows[0], line=first, tool=cutter,
               template=template, subtype=subtype, nx_builder=builder, process_type=kind,
               parameter_source=params, nx_subtype=True, unique_tool=True, native_sha256=bores.PARTS[template])
    uid = bores.uid(src)
    rpm, feed = (3000., 1800.) if template == 'DK-45' else (6000., 3000.)
    prior = dict(cut_pattern='2', axial_mode='0', step_type='1', pitch=.5,
                 spindle=rpm, feed=feed, side_stock=.08, floor_stock=.08)
    inherited = dict(spindle_rpm=rpm, cut_feed=feed, depth_per_cut=.5, side_stock=.08, floor_stock=.08)
    seg = dict(diameter=19.36, depth=.5*turns-.5+.08, center=[7., -3., 35.433333333], axis=[0., 0., 1.], face_tag=132)
    depth, dia = seg['depth']-.08, seg['diameter']-.16
    ev = dict(name='CV_01_01', tool=uid, source=src, segment=seg, prior=prior, inherited=inherited, builder=builder,
              depth_control='HelicalAndSpiral', actual=dict(inherited, top_offset=.5, bottom_offset=0.),
              geom_tags=[132], hole=dict(tags=[130, 132], diameter=dia, depth=depth),
              effective=dict(target_depth=depth, target_diameter=dia), mcs_origin=[7., -3., 12.])
    tool = dict(name='SRC_AT004', source_name=cutter, source_id=uid,
                parameters=dict(TlNumberBuilder=2, TlAdjRegBuilder=2, TlFluteLnBuilder=50., TlHeightBuilder=75.,
                                TlCor1RadBuilder=0., TlDiameterBuilder=10.))
    lines = ['TOOL PATH/CV_01_01,TOOL,SRC_AT004', 'TLDATA/MILL,10,0,75,0,0',
             'MSYS/7,-3,12,1,0,0,0,1,0', '$$ centerline data', 'LOAD/TOOL,2,ADJUST,2',
             'RAPID', 'GOTO/0,0,34.4333,0,0,1', 'RAPID', 'GOTO/0,0,23.9333', 'FEDRAT/MMPM,%g'%(.9*feed)]
    floor = 23.433333333-depth
    def arc(c, r, point, z=floor, suffix=''):
        lines.extend(['CIRCLE/%.4f,%.4f,%.4f,0,0,-1,%g,.02,.5,10,0%s'%(c.real, c.imag, z, r, suffix),
                      'GOTO/%.4f,%.4f,%.4f'%(point.real, point.imag, z)])
    u = complex(math.cos(start), math.sin(start))
    arc(2*u, 2, (2-2j)*u, 23.933333333)
    arc(2*u, 2, 4*u, 23.933333333)
    lines.append('FEDRAT/%g'%feed)
    end = start+math.tau*turns+drift
    v = complex(math.cos(end), math.sin(end))
    arc(0, 4, 4*v, suffix=',TIMES,%d'%math.ceil(turns))
    # Construct the remaining path from that same last point. Tests that
    # change only the helix angle do not inadvertently break later arcs.
    arc(-.3*v, 4.3, (-.3+4.3j)*v)
    arc(-.3*v, 4.3, -4.6*v)
    for k in range(1, 5):
        arc(0, 4.6, -4.6*v*1j**k)
    arc(-2.3*v, 2.3, (-2.3-2.3j)*v)
    arc(-2.3*v, 2.3, 0)
    lines.extend(['RAPID', 'GOTO/0,0,34.4333', 'END-OF-PATH'])
    return lines, ev, tool


@pytest.mark.parametrize('prefix', ['b694af54', '5bfae99e', '375fd575', '7e8aa450', '5c4ac90c', '4140ad4b', 'd4b8cb91'])
def test_times_eight_includes_partial_turn(prefix):
    args = sample(prefix)
    assert args[0][15].endswith(',TIMES,8') and args[0][16] == 'GOTO/-0.2512,-3.9921,20.0633'
    before = deepcopy(args)
    result = entry.verify(*args)
    assert result == pytest.approx(dict(radius_mm=4., turns=7.739998476839, pitch_mm=.500000098395,
                                        ramp_deg=1.139713195304), abs=1.e-9)
    assert args == before


@pytest.mark.parametrize('angle,turns', [(math.pi/5, 7.74), (1.8, 8.), (math.pi, 6.25), (-.9, 7.99)])
def test_rotated_start_and_whole_turn(angle, turns):
    result = entry.verify(*sample(start=angle, turns=turns))
    assert result['turns'] == pytest.approx(turns, abs=.00001)
    assert result['pitch_mm'] == pytest.approx(.5, abs=.000001)


@pytest.mark.parametrize('drift', [.0002, -.002, 1., math.pi, -math.pi])
def test_changed_endpoint_still_on_same_radius_and_same_z(drift):
    with pytest.raises(ValueError, match='螺旋'):
        entry.verify(*sample(drift=drift))


@pytest.mark.parametrize('index,bad', [
    (0, 'TOOL PATH/CV_01_03,TOOL,SRC_AT004'), (1, 'TLDATA/MILL,10,1,75,0,0'),
    (2, 'MSYS/7,-3,12,0,1,0,-1,0,0'), (2, 'MSYS/0,0,0,1,0,0,0,1,0'),
    (4, 'LOAD/TOOL,1,ADJUST,2'), (6, 'GOTO/0,0,34.4333,0,1,0'),
    (8, 'GOTO/0,0,23.4320'), (9, 'FEDRAT/MMPM,1800'), (14, 'FEDRAT/2999'),
    (13, 'GOTO/4,0,23.0000'), (15, 'CIRCLE/0,0,20.0633,0,0,1,4,.02,.5,10,0,TIMES,8'),
    (15, 'CIRCLE/0,0,20.0633,0,0,-1,4,.02,.5,10,0,TIMES,7'),
    (15, 'CIRCLE/0,0,20.0633,0,0,-1,4,.02,.5,10,0,TIMES,9'),
    (15, 'CIRCLE/0,0,20.0633,0,0,-1,4,.02,.5,10,0,TIMES,8.0'),
    (15, 'CIRCLE/0,0,20.0633,0,0,-1,4,.02,.5,10,0'),
    (15, 'CIRCLE/0.01,0,20.0633,0,0,-1,4,.02,.5,10,0,TIMES,8'),
    (15, 'CIRCLE/0,0,20.0633,0,0,-1,4.1,.02,.5,10,0,TIMES,8'),
    (16, 'GOTO/-0.2512,-3.9921,20.0630'), (16, 'GOTO/NaN,-3.9921,20.0633'),
    (17, 'RAPID'), (18, 'GOTO/0,0,0'), (-4, 'GOTO/0.1,0,20.0633'), (-2, 'GOTO/1,0,34.4333')
])
def test_malformed_motion(index, bad):
    lines, ev, tool = sample()
    lines[index] = bad
    with pytest.raises(ValueError):
        entry.verify(lines, ev, tool)


@pytest.mark.parametrize('extra', ['RAPID', 'CUTCOM/LEFT', 'CYCLE/DRILL', 'GOTO/0,0,20.0633',
                                  'FEDRAT/3000', 'CIRCLE/0,0,20.0633,0,0,-1,4,.02,.5,10,0,TIMES,8'])
def test_no_extra_modes_or_rapid_in_floor(extra):
    lines, ev, tool = sample()
    lines.insert(19, extra)
    with pytest.raises(ValueError):
        entry.verify(lines, ev, tool)


@pytest.mark.parametrize('key,field,bad', [
    ('prior', 'pitch', .4), ('prior', 'cut_pattern', '1'), ('actual', 'depth_per_cut', .52),
    ('inherited', 'depth_per_cut', .51), ('actual', 'top_offset', 0.), ('actual', 'side_stock', 0.),
    ('source', 'line', 1043), ('segment', 'axis', [0., 1., 0.]), ('segment', 'depth', 4.),
    ('parameters', 'TlDiameterBuilder', 9.), ('parameters', 'TlFluteLnBuilder', 3.)
])
def test_no_unbound_readback(key, field, bad):
    lines, ev, tool = sample()
    (tool if key == 'parameters' else ev)[key][field] = bad
    with pytest.raises(ValueError):
        entry.verify(lines, ev, tool)
