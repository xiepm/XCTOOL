"""NX 2412 D6 closed-entry and traceability checks (millimetres)."""
import math
import json
from pathlib import Path
import pytest

import WorkbenchIndexedEntry as entry
import WorkbenchCurrent as current
from WorkbenchCaptionTests import shown


def sweep():
    return [(-.8, entry.distance((-8., y), (8., y))) for y in (-2., 0., 2.)]


def test_cutter_disk_must_fit_without_relying_on_centres_or_endpoints():
    assert entry.covers(0., 0., -.35, sweep())
    assert not entry.covers(0., 0., -.35, sweep()[1:2])
    assert not entry.covers(0., 0., -.7, sweep())
    assert not entry.covers(6., 3., 0., sweep())
    assert not entry.covers(0., 0., 2., [(1., entry.distance((0., 0.), (0., 0.)))])
    assert not entry.covers(0., 0., 2., [])


def lines():
    return ['TLDATA/MILL,6,0,75,0,0', 'MSYS/0,0,19,1,0,0,0,1,0',
            'RAPID', 'GOTO/2.6562,-1.9156,10,0,0,1', 'FEDRAT/MMPM,150',
            'GOTO/2.6562,-1.9156,0.4500',
            'CIRCLE/0,-2.4,-.8,0,0,-1,2.7,0.002,0.5,6,0,TIMES,5',
            'GOTO/0,0.3,-0.8', 'END-OF-PATH']


def run(data, top=19., prior=None):
    return entry.block(data, prior or {}, [-34., -24., 0., 34., 24., top],
                       dict(name='SRC_FRONT', guard_tag=45, axis=[0., 0., 1.]),
                       [0., 0., 19.], dict(engage_feed=150., approach_feed=150., stepdown=1.))


def test_full_turn_formula_and_stock_reference():
    result = run(lines())
    assert result['above_blank'] == 1 and result['earlier_sweep'] == 0
    assert abs(result['max_ramp_deg']-1.) < .001
    assert result['helix_minutes'] == pytest.approx(1.25/math.sin(math.pi/180)/150., abs=.00001)
    with pytest.raises(ValueError, match='扫掠'):
        run(lines(), 20.)


def test_no_credit_between_setups():
    frame = (0, 0, 19, 1, 0, 0, 0, 1, 0)
    clearance = [(0., entry.distance((-3., y), (9., y))) for y in (-4., -2., 0.)]
    assert run(lines(), 20., {(frame, 45):clearance})['earlier_sweep'] == 1
    with pytest.raises(ValueError, match='扫掠'):
        run(lines(), 20., {(frame, 77):clearance})


def test_wide_to_narrow_entry_requires_actual_earlier_tip_not_new_tip():
    mark=entry.distance((0.,0.),(0.,0.))
    assert entry.covers(0.,0.,1.,[(0.,mark,6.)],3.)
    assert not entry.covers(0.,0.,1.,[(0.,mark,3.)],6.)
    assert not entry.covers(0.,0.,1.,[(0.,mark,6.)],6.)
    assert not entry.covers(0.,0.,1.,[(.9,mark,6.)],3.)
    assert not entry.covers(3.1,0.,1.,[(0.,mark,6.)],3.)
    with pytest.raises(ValueError,match='直径'):
        entry.covers(0.,0.,1.,[(0.,mark,float('nan'))],3.)


def test_wide_cutter_only_on_side_roughing_and_matching_clsf():
    data=lines()
    def block():
        return entry.block(data,{},[-34.,-24.,0.,34.,24.,19.],
            dict(name=role,guard_tag=45,axis=[0.,0.,1.]),[0.,0.,19.],
            dict(d=12.,engage_feed=150.,approach_feed=150.,stepdown=1.))
    role='ROUGH_SIDE'
    with pytest.raises(ValueError,match='刀位与实读'):
        block()
    data[0]='TLDATA/MILL,12,0,75,0,0'
    assert block()['above_blank']==1
    role='FINISH_SIDE'
    with pytest.raises(ValueError,match='工序刀径'):
        block()


def test_rotated_web_has_both_y_root_entry_checks():
    job=dict(strategy='prismatic',web=dict(side_axis=[-1,0,0]))
    assert entry.targets(dict(multiside=job))[-2:]==('ROOT_YMIN','ROOT_YMAX')
    job['web']['side_axis']=[0,-1,0]
    assert entry.targets(dict(multiside=job))[-2:]==('SRC_REST_LEFT','SRC_REST_RIGHT')


@pytest.mark.parametrize('index,change', [
    (0, 'TLDATA/MILL,6,.2,75,0,0'), (1, 'MSYS/0,0,19,1,0,0,0,-1,0'),
    (4, 'RAPID'), (4, 'FEDRAT/150'), (4, 'FEDRAT/MMPM,INCH,150'), (4, 'FEDRAT/MMPR,150'), (4, 'FEDRAT/600'), (4, 'FEDRAT/inf'),
    (5, 'GOTO/2.6562,-1.9156,3.0'), (6, lines()[6].replace('TIMES,5', 'TIMES,4')),
    (6, lines()[6].replace('-1,2.7', '1,2.7')), (7, 'GOTO/0,0.3,nan'),
    (7, 'GOTO/0,0.5,-.8'), (8, 'CUTCOM/OFF'), (8, 'CYCLE/OFF')])
def test_missing_path_or_changed_parameter(index, change):
    data = lines()
    data[index] = change
    with pytest.raises(ValueError):
        run(data)


def test_schema_example():
    import jsonschema
    root = Path(__file__).resolve().parents[1]/'schemas'
    sample = json.loads((root/'xc_stations.entry.example.json').read_bytes())
    schema = json.loads((root/'xc_stations.schema.json').read_bytes())
    jsonschema.validate(sample, schema)
    assert '9 次' in entry.html(sample) and entry.html({}) == ''
    sample['indexed_entry'][0]['max_ramp_deg'] = 15.
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(sample, schema)


def test_show_native_source_without_claiming_table_row(tmp_path, shown):
    stage = dict(template='ms_cam_hole', subtype='SPOT_DRILLING', native_sha256='a'*64)
    step = dict(name='SRC_FRONT', retained=True, stage=stage)
    state = dict(auxiliary=[step])
    text = current.operation_index(tmp_path, shown, state)
    assert 'NX 原生模板' in text and '#AAAAAAAA' in text
    assert 'href=' not in text and text.count('未绑定原表行') == 3
    stage['native_sha256'] = 'a'*8
    assert 'NX 原生模板' not in current.operation_index(tmp_path, shown, state)
