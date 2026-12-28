"""Offline micro-cutter schedules. All rates below are simulation assertions."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS

from jsonschema import Draft202012Validator
import pytest

from WorkbenchPreflightTests import ROOT, SyntheticPart, catalogue, example, pf
import WorkbenchMicroTrial as micro
import complex_cam as cc


TRIALS = {
    'REST_MARK': (micro.MSE, 'rough', 2.4, .01),
    'REST_SHARP': (micro.MHR_SHORT, 'rough', 11.25, .005),
    'REST_CORNER': (micro.MHR_LONG, 'steep_finish', 9., .002),
}


def _item(report, name='REST_MARK'):
    hit, = [i for i in report['items'] if i['record']['name'] == name]
    return hit


def _config(name):
    # Mirrors the local overrides before WorkbenchMultiside calls bind().
    cfg = example()[0]['config']
    if name == 'REST_CORNER':
        cfg.update(depth_per_cut=.025, steep_angle=30.)
    else:
        cfg.update(depth_per_cut=.08, stepover=.10 if name=='REST_MARK' else .08)
    return cfg


@pytest.fixture(scope='module')
def reports():
    r, job = example()
    return pf.plan(r, job, []), pf.candidate_check(SyntheticPart(), r, job, [])


@pytest.fixture
def raw(reports):
    return deepcopy(_item(reports[0])['record'])


@pytest.fixture
def scheduled(reports):
    return deepcopy(reports[1])


def _bind(pre, name='REST_MARK', *, tool=None, mode=None, cfg=None):
    code, cut, _, _ = TRIALS[name]
    return micro.bind(pre, name, catalogue.spec(code) if tool is None else tool,
                      mode or cut, cfg or _config(name))


@pytest.mark.parametrize('name', TRIALS)
def test_hypothetical_reference_never_changes_material_or_hides_original_errors(reports, name):
    original, scheduled = reports
    code, _, feed, step = TRIALS[name]
    before = _item(original, name)
    item = _item(scheduled, name)
    proof, row = item['micro_trial'], item['record']
    assert original['summary']['errors'] == 3
    assert scheduled['allowed'] is True and scheduled['summary']['errors'] == 0
    assert scheduled['summary']['references'] == 0
    assert scheduled['summary']['review'] == scheduled['summary']['count']
    assert item['conditional'] and row['trial_rates'] and proof['hypothetical']
    assert proof['reference_material'] == 'S50C' and not row.get('material')
    assert proof['reference']['code'] == code
    assert proof['simulation_only'] is scheduled['simulation_only'] is True
    assert proof['production_release'] is scheduled['production_release'] is False
    assert proof['input_errors'] == before['assessment']['errors'] and proof['input_errors']
    assert proof['request']['feed'] == 600. and proof['request']['rpm'] == 3000.
    assert proof['request']['stepdown'] == before['record']['stepdown']
    assert proof['request']['engage_feed'] == 150.
    assert any('ns-tool' in link for link in proof['sources'])
    assert item['assessment']['recommendation'] is None
    assert micro.description(proof) in item['assessment']['review']
    assert '禁止上机' in micro.description(proof)
    assert row['feed'] == pytest.approx(feed) and row['stepdown'] == pytest.approx(step)
    assert row['approach_feed'] == row['engage_feed'] == pytest.approx(feed / 4)
    assert row['step_feed'] == row['retract_feed'] == row['departure_feed'] == pytest.approx(feed)
    assert row['feed'] / row['rpm'] / row['flutes'] == pytest.approx(proof['reference']['fz_mm_tooth'])
    assert row['rpm'] / proof['reference']['rpm'] == proof['reference_ratio']
    recovered = json.loads(json.dumps(scheduled, allow_nan=False))
    cfg = _bind(recovered, name)
    assert recovered == scheduled
    assert cfg['cut_feed'] == row['feed'] and cfg['spindle_rpm'] == row['rpm']
    assert cfg['approach_feed'] == row['engage_feed'] and cfg['retract_feed'] == row['retract_feed']
    assert cfg['depth_per_cut'] == row['stepdown']


@pytest.mark.parametrize('requested', [.10, .2, .08, .035])
def test_marking_spacing_preserves_tighter_request_and_sharp_cap(requested):
    r, job = example()
    r['config']['stepover'] = requested
    pre = pf.candidate_check(SyntheticPart(), r, job, [])
    for name, cap in [('REST_MARK', .1), ('REST_SHARP', .1*.4)]:
        expected = min(requested, cap)
        assert _item(pre,name)['record']['stepover']==expected
        assert _bind(pre,name)['stepover']==expected


def test_marking_spacing_protects_identity_and_proof(scheduled):
    cutter = catalogue.spec(micro.MSE)
    assert micro.marking_step('REST_MARK',cutter,4.) == .1
    assert micro.marking_step('REST_MARK',dict(cutter,selected_id='changed'),4.)==.08
    assert micro.marking_step('REST_SHARP',cutter,4.)==.08
    for bad in [0.,-1.,True,float('inf'),float('nan')]:
        with pytest.raises(ValueError):
            micro.marking_step('REST_MARK',cutter,bad)
    item = _item(scheduled)
    item['record']['stepover'] = item['micro_trial']['request']['stepover'] = .11
    with pytest.raises(ValueError):
        _bind(scheduled,cfg=dict(_config('REST_MARK'),stepover=1.))


def test_schedule_and_preview_agree_without_mutating_input():
    part, (r, job) = SyntheticPart(), example()
    initial = deepcopy((r, job))
    preview = pf.candidate_check(part, r, job)
    final = pf.candidate_check(part, r, job, [])
    assert (r, job) == initial
    assert preview['items'] == final['items']
    assert {x['record']['name'] for x in final['items'] if 'micro_trial' in x} == set(TRIALS)
    schema = json.loads((ROOT/'schemas'/'xc_preflight.schema.json').read_bytes())
    Draft202012Validator(schema).validate(json.loads(json.dumps(final, allow_nan=False)))


@pytest.mark.parametrize('material,feed', [('S50C', 2.4), ('SUS304', 1.5), ('铝合金', 2.1), ('铜', 2.1)])
def test_declared_material_selects_its_own_reference(material, feed):
    r, job = example()
    r['process_lookup']['context']['material'] = material
    pre = pf.candidate_check(SyntheticPart(), r, job, [])
    assert pre['allowed'] and not pre['production_release']
    for name in TRIALS:
        item = _item(pre, name)
        assert item['record']['material'] == material
        proof = item['micro_trial']
        assert proof['hypothetical'] is False and proof['reference_material'] == material
        assert '未知材料' not in micro.description(proof)
        assert proof['simulation_only'] and not proof['production_release']
    assert _bind(pre)['cut_feed'] == pytest.approx(feed)


@pytest.mark.parametrize('material,attrs', [
    ('NOT_A_GRADE', {}), ('SKD61', {}), ('未知', {'XC_HB': '210'}),
    ('UNKNOWN', {'XC_HRC': '41'}), ('S50C', {'XC_HRC': '52', 'XC_HB': '210'}),
])
def test_unknown_hardness_or_inapplicable_material_cannot_borrow_s50c(material, attrs):
    r, job = example()
    r['config']['material'] = material
    pre = pf.candidate_check(SyntheticPart(**attrs), r, job, [])
    assert not pre['allowed'] and pre['errors']
    assert not any('micro_trial' in x for x in pre['items'])


def test_material_conflict_does_not_disappear_after_rate_scaling():
    r, job = example()
    r['config']['material'] = 'S50C'
    r['process_lookup']['context']['material'] = 'SUS304'
    pre = pf.candidate_check(SyntheticPart(), r, job, [])
    assert not pre['allowed'] and '材料不一致' in ' '.join(pre['errors'])


@pytest.mark.parametrize('config_rpm,machine_rpm', [(50000., 45000.), (45000., 50000.)])
def test_rate_scaling_keeps_all_conflict_owners_and_balances_summary(config_rpm, machine_rpm):
    r, job = example()
    r['config'].update(material='S50C', rpm_max=config_rpm, feed_max=1500.)
    part = SyntheticPart(XC_MAX_RPM=str(machine_rpm), XC_MAX_FEED_MM_MIN='1200')
    pre = pf.candidate_check(part, r, job, [])
    assert pre['allowed'] is False and pre['production_release'] is False
    assert pre['summary']['errors'] == len(pre['items'])
    assert pre['summary']['review'] == pre['summary']['references'] == 0
    for item in pre['items']:
        rec = item['record']
        assert rec['rpm_max'] == min(config_rpm, machine_rpm)
        assert rec['feed_max'] == 1200.
        assert item['assessment']['recommendation'] is None
        for cap in ['rpm_max', 'feed_max']:
            issue = '约束来源冲突 ' + cap
            assert item['assessment']['errors'].count(issue) == 1
            assert pre['errors'].count(rec['name'] + ' · ' + issue) == 1
    with pytest.raises(ValueError):
        _bind(pre)


def test_agreeing_declarations_do_not_block_trial_or_remove_references():
    r, job = example()
    r['config'].update(material='S50C', rpm_max=50000., feed_max=1500.)
    part = SyntheticPart(XC_MAX_RPM='50000', XC_MAX_FEED_MM_MIN='1500')
    pre = pf.candidate_check(part, r, job, [])
    assert pre['allowed'] and not pre['errors'] and pre['summary']['references'] > 0
    assert pre['summary']['errors'] == 0
    assert pre['summary']['review'] == len(pre['items'])


@pytest.mark.parametrize('limits,expected', [
    ({'tool_rpm_max': 1250.8}, 1250), ({'rpm_max': 1100}, 1100),
    ({'feed_max': 1.}, 1250), ({'feed': .8}, 1000),
    ({'rpm_max': 2999., 'tool_rpm_max': 900., 'feed_max': .4001}, 500),
    ({'rpm': 90000., 'feed': 8000.}, 50000),
])
def test_narrowest_cap_preserves_reference_feed_per_tooth(raw, limits, expected):
    raw.update(limits)
    original = deepcopy(raw)
    proof = micro.adjust(raw, _config('REST_MARK'))
    assert proof and raw['rpm'] == expected
    assert raw['feed'] == pytest.approx(expected * 40 / 50000)
    assert raw['feed'] <= min(original['feed'], original.get('feed_max', float('inf')))
    assert raw['stepdown'] <= original['stepdown']
    for key in ('approach_feed', 'engage_feed', 'retract_feed', 'departure_feed', 'step_feed'):
        assert 0 < raw[key] <= raw['feed']


@pytest.mark.parametrize('attrs', [{'XC_MAX_RPM': '2500'}, {'XC_MAX_FEED_MM_MIN': '1'}])
def test_machine_caps_do_not_silently_adjust_non_micro_operations(attrs):
    r, job = example()
    pre = pf.candidate_check(SyntheticPart(**attrs), r, job, [])
    assert not pre['allowed'] and pre['errors']
    assert _item(pre, 'SRC_FRONT')['record']['rpm'] == 3000.
    assert _item(pre, 'SRC_FRONT')['record']['feed'] == 600.
    for name in TRIALS:
        row = _item(pre, name)['record']
        assert row['rpm'] <= float(attrs.get('XC_MAX_RPM', 3000.))
        assert row['feed'] <= float(attrs.get('XC_MAX_FEED_MM_MIN', 600.))


@pytest.mark.parametrize('value', ['nan', '0', '-1', 'inf', '9000 RPM'])
def test_invalid_declared_limit_is_not_treated_as_absent(value):
    pre = pf.candidate_check(SyntheticPart(XC_MAX_RPM=value), *example(), [])
    assert not pre['allowed'] and pre['errors']
    assert not any('micro_trial' in x for x in pre['items'])


@pytest.mark.parametrize('field,value', [
    ('rpm', float('nan')), ('feed', False), ('stepdown', -1.), ('retract_feed', 0.),
    ('rpm_max', float('inf')), ('feed_max', 1.e-10), ('tool_rpm_max', '3000'),
    ('approach_feed', -1.), ('stepover', -1.), ('ramp_deg', -1.),
])
def test_invalid_request_never_replaced_by_a_reference(raw, field, value):
    raw[field] = value
    original = deepcopy(raw)
    assert micro.adjust(raw, _config('REST_MARK')) is None
    assert raw == original


@pytest.mark.parametrize('field,value', [
    ('tool_id', 'virtual:TEST'), ('tool_id', 'catalog:' + micro.MSE + ':stale'),
    ('tool', 'WRONG'), ('kind', 'flat'), ('subtype', 'DRILLING'), ('subtype', 'ZLEVEL_PROFILE_STEEP'),
    ('length', 99.), ('fl', 4.), ('radius', .1), ('flutes', 3), ('d', .1), ('depth', 4.),
])
def test_catalog_identity_dimensions_and_mode_are_exact(raw, field, value):
    raw[field] = value
    assert micro.point(raw) is None


@pytest.mark.parametrize('field,value', [
    ('selected_id', 'changed'), ('name', 'ANOTHER_TOOL'), ('catalog_code', micro.MHR_SHORT),
    ('teeth', 3), ('dimensions_mm', {'D': .5, 'L': 45., 'R': 0., 'FL': .4}),
])
def test_binding_rechecks_live_tool_even_if_cached_id_matches(scheduled, field, value):
    tool = deepcopy(catalogue.spec(micro.MSE))
    tool[field] = value
    with pytest.raises(ValueError):
        _bind(scheduled, tool=tool)


@pytest.mark.parametrize('case', ['removed', 'duplicate', 'wrong_mode', 'assessment', 'no_proof',
                                  'reference', 'sources', 'input_errors', 'trial_only', 'release'])
def test_binding_rejects_missing_or_altered_proof(scheduled, case):
    item = _item(scheduled)
    proof = item['micro_trial']
    mode = 'rough'
    if case == 'removed':
        scheduled['items'].remove(item)
    elif case == 'duplicate':
        scheduled['items'].append(deepcopy(item))
    elif case == 'wrong_mode':
        mode = 'steep_finish'
    elif case == 'assessment':
        item['assessment']['errors'].append('changed')
    elif case == 'no_proof':
        del item['micro_trial']
    elif case == 'reference':
        proof['reference']['rpm'] *= 2
    elif case == 'sources':
        proof['sources'].clear()
    elif case == 'input_errors':
        proof['input_errors'].clear()
    elif case == 'trial_only':
        proof['simulation_only'] = False
    elif case == 'release':
        proof['production_release'] = True
    with pytest.raises(ValueError):
        _bind(scheduled, mode=mode)


@pytest.mark.parametrize('field,value', [
    ('allowed', False), ('production_release', True), ('simulation_only', False), ('errors', ['conflict'])
])
def test_binding_rejects_a_blocked_report(scheduled, field, value):
    scheduled[field] = value
    with pytest.raises(ValueError):
        _bind(scheduled)


@pytest.mark.parametrize('field', ['rpm', 'feed', 'engage_feed', 'step_feed', 'approach_feed',
                                   'retract_feed', 'departure_feed', 'stepdown', 'stepover', 'ramp_deg',
                                   'trial_rates', 'conditional'])
def test_binding_rejects_tampered_record(scheduled, field):
    rec = _item(scheduled)['record']
    rec[field] = False if field in ('trial_rates', 'conditional') else rec[field] * 1.5
    with pytest.raises(ValueError):
        _bind(scheduled)


@pytest.mark.parametrize('field', ['spindle_rpm', 'cut_feed', 'approach_feed', 'retract_feed'])
def test_original_request_changed_after_preflight(scheduled, field):
    cfg = _config('REST_MARK')
    cfg[field] = 1.
    with pytest.raises(ValueError):
        _bind(scheduled, cfg=cfg)


@pytest.mark.parametrize('key,value', [
    ('rpm_max', 2999.), ('tool_rpm_max', 2000.), ('feed_max', 2.39),
    ('depth_per_cut', .009), ('stepover', .079), ('ramp_max', .8),
    ('rpm_max', True), ('tool_rpm_max', '5000'), ('feed_max', float('inf')),
    ('depth_per_cut', 0.), ('ramp_max', 100.), ('stepover', float('nan')),
    ('material', 'SUS304'), ('material', 'S50C'), ('hardness_hb', 180.), ('hardness_hrc', 42.),
])
def test_new_or_changed_local_constraint_requires_preflight(scheduled, key, value):
    # Even explicit S50C changes an earlier hypothetical reference into a
    # declared material and must go through a fresh assessment.
    cfg = _config('REST_MARK')
    cfg[key] = value
    with pytest.raises(ValueError):
        _bind(scheduled, cfg=cfg)


def test_local_template_and_optional_caps_are_checked_at_applied_rates(scheduled):
    cfg = _config('REST_MARK')
    cfg.update(depth_per_cut=.01, stepover=.10, rpm_max=3000., feed_max=2.4,
               tool_rpm_max=3000., ramp_max=1., material='未知')
    proof = deepcopy(scheduled)
    result = _bind(scheduled, cfg=cfg)
    assert result['spindle_rpm'] == 3000. and result['cut_feed'] == 2.4
    assert scheduled == proof
    # Missing fields cannot be interpreted as measurements or zero limits.
    cfg = dict(spindle_rpm=3000., cut_feed=600., approach_feed=150., retract_feed=600.)
    assert result == _bind(scheduled, cfg=cfg)
    cfg['depth_per_cut'] = .001
    with pytest.raises(ValueError, match='depth_per_cut'):
        _bind(scheduled, 'REST_CORNER', cfg=cfg)


def test_matching_material_and_hardness_accept_normalized_units_only():
    r, job = example()
    r['config'].update(material='S50C', hardness_hb=160.)
    pre = pf.candidate_check(SyntheticPart(), r, job, [])
    cfg = dict(_config('REST_MARK'), material=' s50c ', hardness_hb=160)
    assert _bind(pre, cfg=cfg)['cut_feed'] == 2.4
    for change in [dict(material='SUS304'), dict(hardness_hb=161), dict(hardness_hrc=20)]:
        with pytest.raises(ValueError):
            _bind(pre, cfg=dict(cfg, **change))


def test_non_opposed_rough_preview_keeps_one_degree_entry():
    r, _ = example()
    job = dict(strategy='channel', axes=[[0,0,1],[0,-1,0],[0,1,0]],
               rear=[0,-1,0], side=[0,1,0], rear_faces=[4], items=[], large=[], shell=[], top=[1])
    pre = pf.candidate_check(SyntheticPart(), r, job, [])
    rough = [x['record'] for x in pre['items'] if x['record']['subtype'] == 'CAVITY_MILL']
    assert rough and all(x['ramp_deg'] == 1. for x in rough)


def _builder(pre, name='REST_MARK'):
    """Use the shipped feed mapping and length reader on simulated NX fields."""
    rec = _item(pre, name)['record']
    cfg = dict(_config(name), **_bind(pre, name))
    cfg['stepover'] = rec['stepover']
    cam = NS(FeedRateUnit=NS(PerMinute='mm/min'), ParamValueIntent=NS(PartUnits='mm'),
             StepoverBuilder=NS(StepoverTypes=NS(Constant='constant')))

    def distance(value):
        return NS(Value=value, InheritanceStatus=False, Intent='mm')

    def step(value):
        return NS(StepoverType='constant', DistanceBuilder=distance(value))

    feeds = NS(SpindleRpmToggle=True, SpindleRpmBuilder=NS(Value=cfg['spindle_rpm']))
    for key, value in cc._feeds(cfg).items():
        setattr(feeds, key, NS(Unit='mm/min', Value=value))
    b = NS(FeedsBuilder=feeds, DepthPerCut=distance(cfg['depth_per_cut']),
           CutLevel=NS(GlobalDepthPerCut=step(cfg['depth_per_cut'])))
    if cfg['stepover'] is not None:
        b.BndStepover = step(cfg['stepover'])
    return b, cam, cfg


@pytest.mark.parametrize('name', TRIALS)
def test_native_readback_uses_all_feeds_and_two_axial_fields(scheduled, name):
    b, cam, cfg = _builder(scheduled, name)
    micro.verify(b, cam, cc, cfg, TRIALS[name][1])
    for key in cc._feeds(cfg):
        for attr, value in [('Unit', 'mm/rev'), ('Value', 999.)]:
            changed = deepcopy(b)
            setattr(getattr(changed.FeedsBuilder, key), attr, value)
            with pytest.raises(ValueError):
                micro.verify(changed, cam, cc, cfg, TRIALS[name][1])


@pytest.mark.parametrize('field,value', [
    ('FeedsBuilder.SpindleRpmToggle', False), ('FeedsBuilder.SpindleRpmBuilder.Value', 3001.),
    ('CutLevel.GlobalDepthPerCut.StepoverType', 'percentage'),
    ('CutLevel.GlobalDepthPerCut.DistanceBuilder.Value', .1),
    ('CutLevel.GlobalDepthPerCut.DistanceBuilder.Intent', 'percent'),
    ('DepthPerCut.Value', .2), ('DepthPerCut.InheritanceStatus', True),
    ('BndStepover.DistanceBuilder.Intent', 'percent'), ('BndStepover.DistanceBuilder.Value', .15),
    ('BndStepover.StepoverType', 'percentage'),
])
def test_native_readback_rejects_units_modes_and_drift(scheduled, field, value):
    b, cam, cfg = _builder(scheduled)
    target = b
    *parents, key = field.split('.')
    for attr in parents:
        target = getattr(target, attr)
    setattr(target, key, value)
    with pytest.raises((ValueError, cc._core.Unsupported)):
        micro.verify(b, cam, cc, cfg, 'rough')


# Standalone NX CL samples are synthetic. There is no tool-contact assertion.
def _section(body, name='REST_MARK'):
    return '\n'.join(['TOOL PATH/'+name+',TOOL,EXAMPLE_D02',
                     'TLDATA/MILL,0.2,0,5,0,0',
                     'MSYS/0,0,0,1,0,0,0,1,0',
                     'RAPID', 'GOTO/1,0,5,0,0,1', body, 'END-OF-PATH', ''])


_MIXED = """PAINT/COLOR,211
FEDRAT/MMPM,10
GOTO/1,0,3
PAINT/COLOR,42
FEDRAT/3
GOTO/1,0,0
PAINT/COLOR,31
FEDRAT/4
CIRCLE/0,0,0,0,0,1,1
GOTO/0,-1,0
PAINT/COLOR,36
GOTO/4,-1,0
PAINT/COLOR,37
FEDRAT/2
GOTO/4,-1,2
RAPID
GOTO/4,-1,5
PAINT/COLOR,211
FEDRAT/20
GOTO/0,2,5"""


def test_mixed_motion_split_resets_rates_and_counts_no_unknown_first_move():
    import math
    q = micro.motion_split(_section(_MIXED), units='mm', nx_minutes=4.)
    parts = q['segments']
    assert parts['rapid'] == dict(count=1, length_mm=3., minutes=None)
    assert parts['engage'] == dict(count=1, length_mm=3., minutes=1.)
    assert parts['depart'] == dict(count=1, length_mm=2., minutes=1.)
    assert parts['transfer'] == dict(count=2, length_mm=7., minutes=.45)
    assert parts['cross'] == dict(count=1, length_mm=4., minutes=1.)
    assert parts['profile']['length_mm'] == pytest.approx(math.pi / 2)
    assert parts['profile']['minutes'] == pytest.approx(math.pi / 8)
    assert q['feed_minutes'] == pytest.approx(3.45 + math.pi / 8)
    assert q['unallocated_minutes'] == pytest.approx(4. - q['feed_minutes'])


def test_true_helix_length_inch_and_multiline_times():
    import math
    body = """PAINT/COLOR,42
FEDRAT/IPM,5
CIRCLE/0,0,4,0,0,-1,1,$
   TIMES,2
GOTO/1,0,4
PAINT/COLOR,31
FEDRAT/MMPM,25.4
GOTO/2,0,4"""
    report = micro.motion_split('UNITS/INCH\n' + _section(body))
    ramp = report['segments']['engage']
    # Two complete turns and an axial change of one inch.
    inches = math.hypot(4*math.pi, 1.)
    assert ramp['length_mm'] == pytest.approx(25.4 * inches)
    assert ramp['minutes'] == pytest.approx(inches / 5.)
    assert report['segments']['profile']['minutes'] == pytest.approx(1.)
    assert report['unallocated_minutes'] is None


@pytest.mark.parametrize('body', [
    'GOTO/1,0,0',  # no explicit feed/rapid after single rapid
    'FEDRAT/10\nGOTO/1,0,0',
    'FEDRAT/IPR,.02\nGOTO/1,0,0',
    'FEDRAT/MMPR,.02\nGOTO/1,0,0',
    'FEDRAT/MMPM,0\nGOTO/1,0,0',
    'FEDRAT/MMPM,1\nCIRCLE/0,0,5,0,0,1,2\nGOTO/1,0,5',
    'FEDRAT/MMPM,1\nCIRCLE/0,0,5,0,0,1,1,TIMES,1.3\nGOTO/1,0,5',
    'FEDRAT/MMPM,1\nGOTO/1,0,0,0,1,0',
    'FEDRAT/MMPM,1\nGOTO/1,0,0\nFROM/1,0,4',
    'PAINT/COLOR,31\nCYCLE/DRILL,1\nGOTO/1,0,0',
])
def test_unproved_movements_are_not_summed(body):
    with pytest.raises(ValueError):
        micro.motion_split(_section(body), units='mm')


def test_coordinate_units_and_single_section_are_mandatory():
    text = _section(_MIXED)
    with pytest.raises(ValueError):
        micro.motion_split(text)
    with pytest.raises(ValueError):
        micro.motion_split('UNITS/INCH\n' + text, units='mm')
    with pytest.raises(ValueError):
        micro.motion_split(text+text, units='mm')


def _motion_state(folder, body=_MIXED):
    import hashlib
    names = ['OTHER', 'REST_MARK']
    data = (_section(_MIXED, name=names[0]) + _section(body)).encode('gb18030')
    (folder/'cleanup.cls').write_bytes(data)
    mark = dict(name='REST_MARK', retained=True, tool='catalog:example')
    tag = dict(source_id=mark['tool'], name='EXAMPLE_D02', catalog=dict(sourcekind='micro'))
    counts = dict(REST_MARK=dict(points=body.count('GOTO/')+1))
    cleanup = dict(operations=2, clsf_sha256=hashlib.sha256(data).hexdigest(),
                   motion=dict(operations=counts))
    return dict(final_verification='cleanup', production_release=False, cleanup=cleanup,
                index_measurement=dict(minutes=[1., 4.]), auxiliary=[mark], tools=[tag],
                operations=names)


def test_bound_motion_audit_is_read_only_and_excludes_non_micro(tmp_path):
    state = _motion_state(tmp_path)
    before = deepcopy(state)
    q = micro.motion_audit(tmp_path, state)
    assert state == before
    assert q['available'] and not q['production_release'] and not q['issues']
    assert (q['nx_minutes'], q['micro_minutes'], q['other_minutes']) == (5., 4., 1.)
    row, = q['operations']
    assert row == micro.motion_split(_section(_MIXED), units='mm', nx_minutes=4.)
    assert [p.name for p in tmp_path.iterdir()] == ['cleanup.cls']
    json.dumps(q, allow_nan=False)


def test_unknown_color_and_negative_difference_remain_visible(tmp_path):
    state = _motion_state(tmp_path, _MIXED.replace('COLOR,31', 'COLOR,999'))
    state['index_measurement']['minutes'][1] = 1.
    q = micro.motion_audit(tmp_path, state)
    row, = q['operations']
    assert q['available'] and q['issues'] and '待核' in q['summary']
    assert row['segments']['unknown']['count'] == 1
    assert not row['segments']['profile']['count']
    assert row['unallocated_minutes'] < 0
    assert not q['production_release']


@pytest.mark.parametrize('change', ['hash', 'file', 'order', 'tool', 'counts', 'retained', 'short',
                                     'units', 'missing', 'invalid', 'transient'])
def test_invalid_motion_data_returns_diagnostic_without_partial_totals(tmp_path, change):
    state = _motion_state(tmp_path)
    if change == 'hash':
        state['cleanup']['clsf_sha256'] = '0'*64
    elif change == 'file':
        (tmp_path/'cleanup.cls').write_bytes(b'changed')
    elif change == 'order':
        state['operations'].reverse()
    elif change == 'tool':
        state['tools'][0]['name'] = 'OTHER'
    elif change == 'counts':
        state['cleanup']['motion']['operations']['REST_MARK']['points'] += 1
    elif change == 'retained':
        state['auxiliary'][0]['retained'] = False
    elif change == 'short':
        state['index_measurement']['minutes'].pop()
    elif change == 'units':
        state = _motion_state(tmp_path, _MIXED.replace('MMPM', 'MMPR'))
    elif change == 'missing':
        state.pop('index_measurement')
    elif change == 'invalid':
        state['index_measurement']['minutes'][0] = float('nan')
    else:
        state['final_verification'] = '../cleanup'
    out = micro.motion_audit(tmp_path, state)
    assert not out['available'] and out['issues'] and not out['production_release']
    assert '待核' in out['summary'] and not out['operations']
    assert 'nx_minutes' not in out and 'micro_minutes' not in out
    json.dumps(out, allow_nan=False)
