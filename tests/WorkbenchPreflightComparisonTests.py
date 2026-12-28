"""Synthetic counterparts of the scheduled seat, manifold, bracket and rail cases."""
from copy import deepcopy
import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

from WorkbenchPreflightComparison import compare


def _data(suffix):
    base = Path(__file__).resolve().parents[1] / 'schemas'
    return json.loads((base / ('xc_preflight_comparison.' + suffix + '.json')).read_bytes())


SCHEMA = _data('schema')
VALIDATOR = Draft202012Validator(SCHEMA)


def _row(name, *, label=None, conditional=False, errors=(), review=(), **values):
    row = dict(record=dict(name=name, tool_id='sample-tool-1', **values),
               assessment=dict(errors=list(errors), review=list(review)))
    if label:
        row.update(id=name, label=label)
    else:
        row.update(conditional=conditional)
        if conditional:
            row['record']['conditional'] = True
    return row


def _compare(p, a):
    preflight = dict(production_release=False, items=p, summary={'count': len(p)})
    audit = dict(production_release=False, operations=a, summary={'count': len(a)})
    initial = deepcopy([preflight, audit])
    result = compare(preflight, audit)
    VALIDATOR.validate(result)
    assert result['simulation_only'] is True and result['production_release'] is False
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    assert [preflight, audit] == initial
    s = result['summary']
    assert s['planned'] == len(p) == s['matched'] + s['missing'] + s['conditional_not_executed']
    assert s['actual'] == len(a) == s['matched'] + s['extra']
    return result


def test_example_is_reproducible_from_synthetic_records():
    Draft202012Validator.check_schema(SCHEMA)
    result = _compare([
        _row('DRILL_A', subtype='COUNTERBORING'),
        _row('SHOULDER_A', stepdown=1.),
        _row('REST_A', conditional=True)
    ], [
        _row('FACE_A', label='FACE（平面铣）', errors=['合成示例，刀具参数无效']),
        _row('DRILL_A', label='DRILL（钻孔）', subtype='DRILLING', builder='HoleDrillingBuilder'),
        _row('SHOULDER_A', label='SHOULDER（台肩铣）', ramp_deg=1., review=['复核分层切深'])
    ])
    assert result == _data('example')


def test_tool_sequence_reordered_and_nx_aliases_are_not_identity_changes():
    p = [_row('A', point_angle=118., tool='DR3.3'), _row('B', conditional=True, d=4.)]
    a = [_row('B', label='MILL（铣削）', d=4., ramp_deg=15.),
         _row('A', label='DRILL（钻孔）', point_angle=117.99999999999991, tool='P4_Z3.3')]
    result = _compare(p, a)
    first, second = result['items']
    assert [first['actual_index'], second['actual_index']] == [2, 1]
    assert first['differences'] == second['differences'] == []
    assert second['conditional'] and second['status'] == 'matched'
    assert second['actual_only'] == {'ramp_deg': 15.}
    assert result['summary']['conditional_not_executed'] == 0


def test_required_missing_distinct_from_conditional_and_unplanned():
    result = _compare([_row('REQUIRED'), _row('REST', conditional=True)],
                      [_row('OTHER', label='OTHER（其他工序）', review=['待核'])])
    assert [i['status'] for i in result['items']] == ['missing', 'conditional_not_executed', 'extra']
    s = result['summary']
    assert s['missing'] == s['extra'] == s['conditional_not_executed'] == s['new_review'] == 1
    assert s['matched'] == 0
    assert _compare([], [])['items'] == []


def test_tool_and_numeric_changes_count_once_per_operation():
    p = _row('A', d=3., kind='drill', rpm=3500, flutes=2, allowance=0., material='A')
    a = _row('A', label='DRILL（钻孔）', d=3.1, kind='mill', rpm=3501, flutes=3,
             allowance=.01, material='B')
    a['record']['tool_id'] = 'different-tool'
    result = _compare([p], [a])
    detail = {d['field']: d['kind'] for d in result['items'][0]['differences']}
    assert detail == {'tool_id': 'tool', 'd': 'numeric', 'kind': 'tool', 'rpm': 'numeric',
                      'flutes': 'numeric', 'allowance': 'numeric', 'material': 'context'}
    s = result['summary']
    assert s['tool_changes'] == s['numeric_changes'] == s['context_changes'] == 1
    same_id = _compare([_row('B', radius=0.)], [_row('B', label='MILL（铣削）', radius=.1)])
    assert same_id['summary']['tool_changes'] == 1


@pytest.mark.parametrize('invalid', [None, 'nan', float('nan'), float('inf'), False, '1.0'])
def test_unread_is_never_numeric_zero(invalid):
    p = _row('A', stepdown=1., feed=1., stepover=None)
    a = _row('A', label='MILL（铣削）', feed=invalid)
    del a['record']['tool_id']
    result = _compare([p], [a])
    differences = result['items'][0]['differences']
    assert {d['field'] for d in differences} == {'tool_id', 'stepdown', 'feed'}
    assert all(d['kind'] == 'unread' for d in differences)
    assert result['summary']['unread'] == 1
    assert result['summary']['numeric_changes'] == result['summary']['tool_changes'] == 0


def test_known_hole_mapping_requires_the_native_drilling_builder():
    for builder, expected in [('HoleDrillingBuilder', 'mapped_subtype'), ('OtherBuilder', 'subtype')]:
        result = _compare([_row('A', subtype='COUNTERBORING')],
                          [_row('A', label='DRILL（钻孔）', subtype='DRILLING', builder=builder)])
        assert result['items'][0]['differences'][0]['kind'] == expected
        assert result['summary']['mapped_subtypes'] + result['summary']['subtype_changes'] == 1


def test_existing_error_is_retained_but_not_counted_as_new():
    p = [_row('A', errors=['已知'], review=['实际刀具总成最高转速待核']),
         _row('B', review=['已知']), _row('C')]
    a = [_row('A', label='FACE（平面铣）', errors=['已知'], review=['刀具总成最高转速待核']),
         _row('B', label='MILL（铣削）', errors=['已知', '新错误', '新错误'], review=['新待核']),
         _row('C', label='REST（清根）', review=['新待核'])]
    result = _compare(p, a)
    s = result['summary']
    assert (s['actual_errors'], s['actual_review'], s['new_errors'], s['new_review']) == (2, 1, 1, 2)
    assert result['items'][0]['new_errors'] == result['items'][0]['new_review'] == []
    assert result['items'][1]['new_errors'] == ['已知', '新错误']


@pytest.mark.parametrize('case', [
    'duplicate_plan', 'duplicate_actual', 'id_conflict', 'name_missing', 'empty_name', 'flag',
    'messages', 'nested_release', 'release', 'count', 'empty_summary', 'missing_list'
])
def test_invalid_records_are_not_silently_aligned(case):
    p, a = _row('A'), _row('A', label='MILL（铣削）')
    preflight, audit = dict(items=[p]), dict(operations=[a])
    if case == 'duplicate_plan':
        preflight['items'].append(deepcopy(p))
    elif case == 'duplicate_actual':
        audit['operations'].append(deepcopy(a))
    elif case == 'id_conflict':
        a['record']['name'] = 'B'
    elif case == 'name_missing':
        del p['record']['name']
    elif case == 'empty_name':
        a['id'] = ' '
    elif case == 'flag':
        p['record']['conditional'] = True
    elif case == 'messages':
        a['assessment']['review'] = 'not a list'
    elif case == 'nested_release':
        p['assessment']['production_release'] = True
    elif case == 'release':
        audit['production_release'] = True
    elif case == 'count':
        preflight['summary'] = {'count': True}
    elif case == 'empty_summary':
        audit['summary'] = None
    elif case == 'missing_list':
        del audit['operations']
    with pytest.raises(ValueError):
        compare(preflight, audit)


def test_schema_rejects_release_invalid_status_and_negative_counts():
    data = _data('example')
    assert not VALIDATOR.is_valid(dict(data, production_release=True))
    assert not VALIDATOR.is_valid(dict(data, simulation_only=False))
    for k in data['summary']:
        altered = dict(data, summary=dict(data['summary'], **{k: -1}))
        assert not VALIDATOR.is_valid(altered)
    for idx, changes in [(0, {'actual_index': None}), (1, {'planned_index': 0}),
                         (2, {'status': 'missing'}), (3, {'conditional': True})]:
        altered = deepcopy(data)
        altered['items'][idx].update(changes)
        assert not VALIDATOR.is_valid(altered)
