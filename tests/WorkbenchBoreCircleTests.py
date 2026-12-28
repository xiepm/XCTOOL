"""Offline +Z bore centreline checks. No NX/IPW claim."""
from copy import deepcopy
import json
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/d) for d in ('src', 'runtime/xc', 'runtime/p08')]
import WorkbenchBoreCircle as circle
import WorkbenchCsvBores as bores


def sample(prefix='b694af54', overlap=.5):
    table, = [k for k in bores.PAIRS if k.startswith(prefix)]
    first, rows = bores.PAIRS[table][2][max(bores.PAIRS[table][2])]
    template, subtype, builder, cutter, _, kind = bores.RECORDS[rows[-1]]
    params = dict(start_type='13', depth_type='11', top_offset='.5', bottom_offset='0',
                  side_stock='-200', floor_stock='-200', depth_per_cut='-2', spindle_rpm='-1', cut_feed='-1')
    src = dict(csv_sha256=table, row_sha256=rows[-1], line=first+len(rows)-1, tool=cutter,
               template=template, subtype=subtype, nx_builder=builder, process_type=kind,
               parameter_source=params, nx_subtype=True, unique_tool=True, native_sha256=bores.PARTS[template])
    name = 'REST_BORE_01'
    uid = bores.uid(src)
    rpm, step, lead = (3300., 12., 240.) if template == 'DK-45' else (6000., 16., 720.)
    prior = dict(side_stock=.05, floor_stock=0., step_type='1', axial_step=step, cut_pattern='3',
                 spindle=rpm, feed=800.)
    inherited = dict(spindle_rpm=rpm, cut_feed=800., depth_per_cut=step, side_stock=.05, floor_stock=0.)
    seg = dict(diameter=59.95, depth=3.45, center=[19., 5., 35.433333333], axis=[0., 0., 1.], face_tag=132)
    ev = dict(name=name, derived_from='CV_01_03', cutcom=0, tool=uid, source=src, segment=seg,
              prior=prior, inherited=inherited, builder=builder,
              depth_control='AxialStepover', actual=dict(inherited, side_stock=0., top_offset=.5, bottom_offset=0.),
              geom_tags=[132], hole=dict(tags=[130, 132], diameter=59.95, depth=3.45),
              effective=dict(target_depth=3.45, target_diameter=59.95), mcs_origin=[17., 6., 12.])
    tool = dict(name='SRC_AT005', source_name=cutter, source_id=uid,
                parameters=dict(TlNumberBuilder=3, TlAdjRegBuilder=3, TlFluteLnBuilder=50., TlHeightBuilder=75.,
                                TlCor1RadBuilder=0., TlDiameterBuilder=10.))
    lines = ['TOOL PATH/'+name+',TOOL,SRC_AT005', 'TLDATA/MILL,10,0,75,0,0',
             'MSYS/17,6,12,1,0,0,0,1,0', '$$ centerline data', 'PAINT/PATH', 'LOAD/TOOL,3,ADJUST,3',
             'RAPID', 'GOTO/23.975,-4,34.4333,0,0,1', 'RAPID', 'GOTO/23.975,-4,19.9833',
             'FEDRAT/MMPM,%.4f'%lead,
             'CIRCLE/23.975,-1,19.9833,0,0,-1,3,.02,.5,10,0', 'GOTO/26.975,-1,19.9833', 'FEDRAT/800']
    radius = 24.975
    angle = math.tau + overlap/radius
    for i in range(1, 5):
        x, y = math.cos(i*angle/4), math.sin(i*angle/4)
        lines.extend(['CIRCLE/2,-1,19.9833,0,0,-1,24.975,.02,.5,10,0',
                      'GOTO/%.4f,%.4f,19.9833'%(2+radius*x, -1+radius*y)])
    u, v = 2+(radius-3)*x, -1+(radius-3)*y
    exit_point = (u-3*y, v+3*x)
    lines.extend(['CIRCLE/%.4f,%.4f,19.9833,0,0,-1,3,.02,.5,10,0'%(u, v),
                  'GOTO/%.4f,%.4f,19.9833'%exit_point, 'RAPID',
                  'GOTO/%.4f,%.4f,34.4333'%exit_point, 'END-OF-PATH'])
    return lines, ev, tool


def test_s079_measured_no_compensation_leads():
    """NX 2412 REST_BORE_01, S079. Omit only display directives and formatting."""
    lines, ev, tool = sample()
    ev['mcs_origin'] = [0., 0., 0.]
    ev['segment']['center'] = [0., 0., 23.433333333]
    lines[2] = 'MSYS/0,0,0,1,0,0,0,1,0'
    lines[6:] = [
        'RAPID', 'GOTO/21.7403,-2.8396,34.4333,0,0,1', 'RAPID', 'GOTO/21.7403,-2.8396,19.9833',
        'FEDRAT/MMPM,720', 'CIRCLE/22.1112,0,19.9833,0,0,-1,2.8638,.02,.5,10,0',
        'GOTO/24.975,0,19.9833', 'FEDRAT/800']
    for point in ('-0.1250,24.9747', '-24.9737,-0.2500', '0.3750,-24.9722', '24.9700,0.5000'):
        lines.extend(['CIRCLE/0,0,19.9833,0,0,-1,24.975,.02,.5,10,0', 'GOTO/'+point+',19.9833'])
    lines.extend(['CIRCLE/22.1068,0.4426,19.9833,0,0,-1,2.8638,.02,.5,10,0',
                  'GOTO/21.6791,3.2743,19.9833', 'RAPID', 'GOTO/21.6791,3.2743,34.4333', 'END-OF-PATH'])
    result = circle.verify(lines, ev, tool)
    assert result['sweep_deg'] == pytest.approx(361.147139, abs=.000001)
    assert result['radius_mm'] == 24.975
    # No implicit compensation extensions from CV_01_03 on this child.
    lines.insert(11, 'GOTO/21.6127,-3.3776,19.9833')
    with pytest.raises(ValueError):
        circle.verify(lines, ev, tool)


@pytest.mark.parametrize('table', ['b694af54', '375fd575', '5c4ac90c'])
@pytest.mark.parametrize('overlap', [0., .5])
def test_native_templates_and_translated_msys(table, overlap):
    args = sample(table, overlap)
    old = deepcopy(args)
    result = circle.verify(*args)
    assert result['center_local_mm'] == pytest.approx([2., -1., 23.433333333])
    assert result['radius_mm'] == 24.975 and result['floor_local_mm'] == 19.9833
    assert result['overlap_mm'] == pytest.approx(overlap, abs=.0001)
    assert result['wall_arcs'] == 4 and result['sweep_deg'] >= 360-1.e-7
    assert result['lead_feed_mmpm'] == (240 if table == '375fd575' else 720)
    json.dumps(result, allow_nan=False)
    assert args == old


@pytest.mark.parametrize('overlap', [-1., -.002, -.0001, .51, 2.])
def test_complete_sweep_with_coherent_but_incorrect_endpoints(overlap):
    with pytest.raises(ValueError, match='覆盖整圆'):
        circle.verify(*sample(overlap=overlap))


@pytest.mark.parametrize('index,replacement', [
    (0, 'TOOL PATH/CV_01_03,TOOL,SRC_AT005'), (1, 'TLDATA/MILL,8,0,75,0,0'),
    (2, 'MSYS/17,6,12,0,-1,0,1,0,0'), (2, 'MSYS/0,0,0,1,0,0,0,1,0'),
    (2, 'MSYS/17,6,nan,1,0,0,0,1,0'), (5, 'LOAD/TOOL,3,ADJUST,2'),
    (7, 'GOTO/23.975,-4,34.4333,0,1,0'), (7, 'GOTO/23.975,-4,19.9833,0,0,1'),
    (9, 'GOTO/23.976,-4,19.9833'), (10, 'FEDRAT/MMPM,800'), (9, 'GOTO/23.975,-4,19.97'),
    (11, 'CIRCLE/23.975,-1,19.9833,0,0,-1,3.1,.02,.5,10,0'), (13, 'FEDRAT/799'),
    (14, 'CIRCLE/2,-1,19.9833,0,0,1,24.975,.02,.5,10,0'),
    (14, 'CIRCLE/2,-1,19.9833,0,0,-1,24.925,.02,.5,10,0'),
    (14, 'CIRCLE/2.01,-1,19.9833,0,0,-1,24.975,.02,.5,10,0'),
    (14, 'CIRCLE/2,-1,20,0,0,-1,24.975,.02,.5,10,0'),
    (15, 'GOTO/26.975,-1,19.9833'), (15, 'GOTO/2,-25.975,19.9833'),
    (15, 'GOTO/NaN,0,19.9833'), (15, 'GOTO/2,23.975,19.9833,0,0,-1'),
    (17, 'GOTO/70,-1,19.9833'), (-1, 'CUTCOM/OFF'),
])
def test_reject_wrong_motion(index, replacement):
    lines, ev, tool = sample()
    lines[index] = replacement
    with pytest.raises(ValueError):
        circle.verify(lines, ev, tool)


@pytest.mark.parametrize('extra', ['RAPID', 'CUTCOM/LEFT,3,XYPLAN', 'CUTCOM/OFF', 'CYCLE/DRILL',
                                  'GOTO/2,-1,19.9833', 'FEDRAT/800', 'MSYS/17,6,12,1,0,0,0,1,0'])
def test_no_modal_surprises(extra):
    lines, ev, tool = sample()
    lines.insert(17, extra)
    with pytest.raises(ValueError):
        circle.verify(lines, ev, tool)


@pytest.mark.parametrize('key,field,value', [
    ('segment', 'depth', 3.4), ('segment', 'diameter', 59.85), ('segment', 'axis', [0., 0., -1.]),
    ('segment', 'center', [19., 5., math.nan]), ('segment', 'face_tag', 99),
    ('hole', 'diameter', 59.85), ('effective', 'target_diameter', 59.85),
    ('actual', 'side_stock', .05), ('actual', 'cut_feed', 400.), ('actual', 'floor_stock', .05),
    ('inherited', 'side_stock', 0.), ('source', 'row_sha256', 'bad'),
    ('parameters', 'TlFluteLnBuilder', 3.3), ('parameters', 'TlDiameterBuilder', 9.9),
])
def test_derived_pass_must_match_native_readback(key, field, value):
    lines, ev, tool = sample()
    (tool if key == 'parameters' else ev)[key][field] = value
    with pytest.raises(ValueError):
        circle.verify(lines, ev, tool)
