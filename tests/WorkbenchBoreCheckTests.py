"""Synthetic D12 motion witnesses. No private parts, NX session or machine approval."""
import hashlib
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/k) for k in ('src', 'runtime/xc', 'runtime/p08')]
import WorkbenchBoreCheck as verify
import WorkbenchCsvBoreMill as bm


CENTER = [11., 17., 24.]
ORIGIN = dict(center=CENTER, axis=[0., 0., 1.], diameter=12., depth=15., face_tag=7, rim=6)


def point(z, theta, radius):
    x, y = CENTER[0]+radius*math.cos(theta), CENTER[1]+radius*math.sin(theta)
    return 'GOTO/%.4f,%.4f,%.4f' % (x, y, z)


def orbit(z, radius, angle=0.):
    circle = 'CIRCLE/11.,17.,%.4f,0.,0.,-1.,%.4f' % (z, radius)
    return [s for i in range(1, 5) for s in (circle, point(z, angle+i*math.pi/2., radius))]


def layer(z, register=5):
    return ([point(z, 0., 3.)] + (['CUTCOM/LEFT,%d,XYPLAN' % register] if register else []) +
            ['FEDRAT/MMPM,500.0000'] + orbit(z, 3.) + (['CUTCOM/OFF'] if register else []))


@pytest.mark.parametrize('reg', [0, 5])
def test_wall_requires_each_complete_fed_level(reg):
    levels = [16.5, 9.]
    a, b = (layer(z, reg) for z in levels)
    sweep = lambda lines: verify._sweep(lines, CENTER, 3., levels, 500., reg)
    sweep(a+b)
    for bad in (a, b+a, a+a, a+b[0:3]+b[5:], a+layer(9., 0 if reg else 5),
                a+[s.replace('500.0000', '600.0000') for s in b],
                a+[s.replace('0.,0.,-1.', '0.,0.,1.') for s in b]):
        with pytest.raises(ValueError):
            sweep(bad)


def test_noncontinuous_repeated_arc_does_not_prove_coverage():
    # Two identical half circles amount to 360 degrees but miss half the wall.
    half = [point(9., 0., 3.), 'FEDRAT/MMPM,500.0000'] + orbit(9., 3.)[:4]
    with pytest.raises(ValueError, match='不连续'):
        verify._sweep(half+half, CENTER, 3., [9.], 500.)


@pytest.mark.parametrize('depth, turns', [(8., 17), (15., 31), (20., 41)])
def test_rough_times_and_fractional_pitch_do_not_count_as_floor(depth, turns):
    z, radius = 24.-depth, 2.9
    def run(n=turns, start=24.3, phase=.6, floor=True):
        angle = phase*math.tau
        lines = ['FEDRAT/MMPM,1000.0000', point(start, 0., radius),
                 'CIRCLE/11.,17.,%s,0.,0.,-1.,2.9,TIMES,%s' % (z, n), point(z, angle, radius)]
        verify._sweep(lines+(orbit(z, radius, angle) if floor else []),
                      CENTER, radius, [z], 1000., helix=(24.3, .5))
    run()
    for tamper in (dict(n=turns-1), dict(phase=.5), dict(start=24.), dict(floor=False)):
        with pytest.raises(ValueError):
            run(**tamper)


@pytest.mark.parametrize('table, step, rate', [(bm.TABLES[0], 3., 150.), (bm.STEEL[0], 1.5, 100.)])
def test_pilot_uses_offset_entry_and_fedto_not_inactive_zero_depth(table, step, rate):
    sha, subtype, builder, tool, kind, _ = bm.PROFILES[table][509]
    steel = table in bm.STEEL
    source = dict(line=509, csv_sha256=table, row_sha256=sha, template='DK-45' if steel else 'DK-6061',
                  nx_subtype=True, unique_tool=True, native_sha256=bm.STEEL_NATIVE if steel else bm.NATIVE,
                  subtype=subtype, nx_builder=builder, tool=tool, process_type=kind,
                  parameter_source=dict(depth_type='11', top_offset='.5', floor_stock='.5',
                                        bottom_offset='1', depth_per_cut=str(step), cut_feed=str(rate)))
    cycle = dict(entry=[11., 17., 24.5], feedto=-15., rate=rate, peck_mm=step, clear=.5)
    event = dict(source=source, segment=bm.pilot(ORIGIN, source), full=dict(cycle=cycle),
                 actual=dict(cycle=6, depth=0., depth_type=0, peck_mode=1, peck=step, cut_feed=rate))
    verify._drill(event, ORIGIN)
    for change in (dict(feedto=-14.7), dict(feedto=-15.5), dict(entry=CENTER), dict(peck_mm=step+.5)):
        with pytest.raises(ValueError):
            verify._drill(dict(event, full=dict(cycle=dict(cycle, **change))), ORIGIN)


def test_spot_one_feed_no_peck():
    event = dict(source=dict(line=508, parameter_source=dict(specified_depth='1.5')),
                 actual=dict(cycle=4, depth_type=1, depth=1.5, peck=0., peck_mode=0, cut_feed=80.),
                 segment=dict(ORIGIN, depth=1.5, ptp='DRILLING'),
                 full=dict(cycle=dict(entry=CENTER, feedto=-1.5, clear=.5, rate=80.)))
    verify._drill(event, ORIGIN)
    event['actual']['peck'] = 1.5
    with pytest.raises(ValueError):
        verify._drill(event, ORIGIN)


def test_rim_requires_conical_cutter_actual_floor_and_nominal_radius():
    tool = dict(parameters=dict(TlDiameterBuilder=6., TlCor1RadBuilder=0., TlTaperAngBuilder=45.),
                chamfer_45=True)
    f = dict(side_stock='-.3', floor_stock='0', depth_per_cut='-2', bottom_offset='2',
             cut_feed='600', spindle_rpm='3000')
    q = dict(side_stock=-.3, floor_stock=0., floor=22., feed=600., spindle_rpm=3000.)
    event = dict(source=dict(line=512, parameter_source=f, nx_builder='PlanarMillingBuilder'),
                 builder='PlanarMillingBuilder', cycle_origin=ORIGIN, actual=q)
    def run(z=22., radius=4.3, cutter=tool):
        lines = ['FEDRAT/MMPM,600.', point(z, 0., radius)]+orbit(z, radius)
        verify._cut(lines, event, ORIGIN, {}, cutter)
    run()
    for args in (dict(z=22.3), dict(radius=4.), dict(cutter=dict(tool, chamfer_45=False))):
        with pytest.raises(ValueError):
            run(**args)


def test_combined_program_only_omits_proven_modal_load(tmp_path):
    tool = dict(name='X', source_id='a', parameters=dict(TlNumberBuilder=3, TlAdjRegBuilder=3),
                tool_check=dict(selected_id='a', number=3, length_register=3, radius_register=3))
    block = 'CV_02_01,TOOL,X\nLOAD/TOOL,3,ADJUST,3\nEND-OF-PATH\n'
    raw = ('TOOL PATH/'+block).encode()
    path = tmp_path/'CV_02_01.cls'
    path.write_bytes(raw)
    event = dict(tool='a', name=path.stem, source=dict(line=508), clsf_sha256=hashlib.sha256(raw).hexdigest())
    _, key = verify._block(tmp_path, block, event, tool, None)
    modal = block.replace('LOAD/TOOL,3,ADJUST,3\n', '')
    verify._block(tmp_path, modal, event, tool, key)
    for previous in (None, ('b', 'X', 3), ('a', 'X', 2)):
        with pytest.raises(ValueError):
            verify._block(tmp_path, modal, event, tool, previous)
    path.write_bytes(raw+b'\n')
    with pytest.raises(ValueError, match='摘要'):
        verify._block(tmp_path, modal, event, tool, key)


def test_absent_receipts_are_pending(tmp_path):
    pending = verify.verify(tmp_path, {}, {})
    assert len(pending) == 1 and '待核' in pending[0]
