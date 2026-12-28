"""Pure geometry fixtures. Templates, cutter records and matching are read from the real assets."""
from copy import deepcopy
import csv
import hashlib
import json
import math
from pathlib import Path
import pytest

from FeatureCoupons import description
from WorkbenchHoleSourceTests import blank, circle, ref, setup, net_through_plan
import WorkbenchCsvBores as bores
import WorkbenchCsvFrame as entry
import WorkbenchMatch as match
import WorkbenchP4Batch as batch
import xc_hole_matching as holes
import xc_nx_regions as regions
import xc_part_process_config as cfg
import xc_template_match as tm


FRONT = 'supplement::XC增补-V9吸盘孔'
REAR = 'installed::钢件反面'
PILOT = 'installed::铝材反面'
LEGACY = 'installed::铝-钻孔配置-NX12'


def plate(name, diameter, *, upper=None, step=5., depth=8., width=.3, finish=None, color=129, shape=True,
          library=None):
    """A net rectangular plate, with either two coaxial cylinders or one conical mouth."""
    bound = dict(hole=ref('hole', name), frame=ref('frame', 'installed::铝件编程配置9-1'))
    digest = bound['hole']['sha256']
    bound['tool_library'] = ref('tool_library', library or 'installed::' + bores.PAIRS[digest][0])
    if shape:
        bound['shape'] = ref('shape', 'installed::外形加工-示范配置-吸盘')
    binding = dict(resources=bound, hole_intents=[])
    z = depth + step if upper else depth
    a = blank(z)
    # FeatureCoupons.solid uses the largest nominal bore diameter for the blank.
    span = upper or diameter
    x, y = (span+36.)/2, (span+28.)/2
    a['size'] = [2*x, 2*y, z]

    def resize(points):
        return [n * (x/20., y/17., 1.)[i % 3] for i, n in enumerate(points)]

    a['bounds'] = resize(a['bounds'])
    for edge in a['edges']:
        edge['vertices'] = [resize(v) for v in edge['vertices']]
    for f in a['faces']:
        f.update(direction=f['normal'], sense=1, color=129, attributes={}, attributes_complete=True,
                 bounds=resize(f['bounds']), point=resize(f['point']))
    config = dict(setup(a), automatic_sources=deepcopy(bound))
    config['setup_binding'].update(part_tag=200, body=dict(tag=201))
    if digest in bores.cycles.drills.rim.REAR:
        config['setup_binding']['blank'] = None
        a['bodies'].append(dict(tag=202, solid=True, blanked=True))
        binding['prebore'] = dict(name='XC_PREBORE_BLANK', bounds=list(a['bounds']), center_xy=[0., 0.],
                                  diameter=diameter)

    def add(kind, r, high, low, angle=0.):
        face = dict(tag=len(a['faces'])+1, uf_type=kind, sense=1 if kind == 22 else -1,
                    direction=[0., 0., 1.], normal=[0., 0., 1.] if kind == 22 else [-math.cos(angle), 0., math.sin(angle)],
                    point=[0., 0., high], edge_tags=[], bounds=[-r, -r, low, r, r, high],
                    uv_bounds=[0., math.tau, 0., 1.], radius=r, radius2=angle, color=color,
                    attributes={}, attributes_complete=True,
                    attribute_readback=dict(unsupported_or_duplicate_titles=[], source='NXObject.GetUserAttributes'))
        a['faces'].append(face)
        return dict(face_tag=face['tag'], top_z=high, bottom_z=low, diameter=2*r, depth=high-low)

    r = diameter/2
    if upper:
        segments = [add(16, upper/2, z, depth), add(16, r, depth, 0.)]
        add(22, upper/2, depth, depth)
        circle(a, z, upper/2, 6, 7)
        circle(a, depth, upper/2, 7, 9)
        circle(a, depth, r, 9, 8)
        circle(a, 0., r, 8, 5)
    else:
        segments = [add(16, r, z-width, 0.)]
        add(17, r+width, z, z-width, math.pi/4)
        circle(a, z, r+width, 6, 8)
        circle(a, z-width, r, 8, 7)
        circle(a, 0., r, 7, 5)
    if finish:
        a['faces'][6]['attributes']['XC_HOLE_FINISH'] = finish
    height = segments[0]['top_z']
    a['holes'] = [dict(kind='stepped_through' if upper else 'unknown', through=bool(upper),
                       termination='through' if upper else 'unknown', center=[0., 0., height],
                       face_tags=[seg['face_tag'] for seg in segments], segments=segments, depth=height,
                       top_down_diameters_nonincreasing=True, entry_z=height, bottom_z=0.,
                       entry_face_tags=[6] if upper else [], exit_face_tags=[5], bottom_face_tags=[])]
    geo = holes.normalized_hole(a, 1)
    g = dict(features=[dict(id='H_001', kind='stepped_through_bore' if upper else 'through_bore',
                            hole=geo, hole_index=1, width_mm=diameter, depth_mm=height, seed_face_tags=geo['face_tags'])],
             extensions=dict(horizontal_regions=[]))
    items, matches, raw = tm.evaluate(a, g, bound, match.source_table('frame', bound['frame']))
    item, = [q for q in items if q['role'] == 'hole']
    values = dict(DEPTH=z, DIAMETER_1=upper or diameter, X_POSITION=0., Y_POSITION=0., Z_POSITION=z,
                  X_ORIENTATION_D=0., Y_ORIENTATION_D=0., Z_ORIENTATION_D=-1.)
    if upper:
        values.update(DIAMETER_2=diameter, DEPTH_1=step)
    obs = dict(mode='Parametric', type='STEP2HOLE' if upper else 'STEP1HOLE',
               parameters=dict(errors=[], values=values))
    item.update(threads=[], nx_features=[dict(face_tags=item['face_tags'], observations=[obs])])
    tm.resolve_native_holes(items, bound['hole'])
    if not shape:
        g['extensions']['horizontal_regions'] = [dict(feature_id='F_001', seed_face_tags=[6], boundary=dict(status='proven'))]
        assert regions.recover_planes(a, g, items, bound, {}) == ['PLANE_6']
    return dict(analysis=a, config=config, automatic_features=g, automatic_strategy_matches=matches,
                template_matches=items, workbench_binding=binding, original_hole_matches=raw,
                template_inventory=tm.qualify(items, bound))


def lookup(p):
    q = p['process_lookup'] = match.search(cfg, p, p['workbench_binding']['resources'])
    hit, = [r for r in q['items'] if r['feature_id'] == 'H_001']
    return hit


@pytest.mark.parametrize('name,diameter,args,block', [
    (PILOT, 5., dict(upper=16.), 192),
    (PILOT, 5., dict(upper=19.), 192),
    (PILOT, 5., dict(upper=19.01), 208),
    ('铝材反面', 4.745, dict(upper=15.45, step=12., depth=4.745), 192),
    ('铝材反面', 8., dict(upper=20.), 208),
    (FRONT, 3.5, {}, 775),
    (FRONT, 6., dict(finish='REAM'), 387),
    (FRONT, 5., dict(finish='REAM', color=150), 592),
    (FRONT, 8., dict(finish='REAM'), 435),
    (FRONT, 10., dict(finish='REAM'), 451),
    (FRONT, 5., dict(finish='THREAD_PILOT_ONLY', width=.8), 577),
    (REAR, 6., dict(finish='REAMED_RIM_ONLY'), 349),
    (REAR, 5., dict(finish='THREAD_PILOT_ONLY', width=.8), 505),
    (REAR, 3.5, dict(shape=False), 705),
    (REAR, 9., dict(finish='PLAIN_RIM_ONLY', shape=False), 757),
    (PILOT, 3.5, {}, 687),
    ('铝材反面', 3.5, dict(library='installed::铝-自动钻孔刀库-2'), 682),
    ('铝材反面', 3.5, dict(library='dedicated::铝-自动钻孔刀库-2'), 682),
    ('铝材AB胶水', 3.5, dict(library='installed::铝-自动钻孔刀库-2'), 775),
    (LEGACY, 3.5, {}, 518),
    (LEGACY, 3.5, dict(shape=False), 518),
    (PILOT, 4.745, dict(upper=15.45, depth=4.745, step=12.), 192),
    (PILOT, 7.95, dict(upper=29.505, depth=7.95, step=12.), 208),
])
def test_original_chain(name, diameter, args, block):
    plan = plate(name, diameter, **args)
    hit = lookup(plan)
    assert hit['state'] == 'csv', (hit['limits'], plan['original_hole_matches']['H_001']['errors'])
    assert hit['source']['line'] == block
    assert bores.sequence(plan['process_lookup']) == [hit]
    assert bores.check_plate(plan, [hit]) and bores.confirm(plan)
    assert entry.ordered(plan) == [hit]
    signature = batch.signature(plan)
    assert signature['only_holes'] and signature['frame_sha256'] and 'pending_sha256' not in signature
    rows, source, registrations = entry._resolve_sources(plan)
    assert rows == [hit]
    assert {t['selected_id'] for t in source.values()} == {bores.uid(a) for a in hit['stages']}
    assert [(k, sub, sha) for k, sub, _, sha in registrations] == [
        (a['template'], a['subtype'], a['native_sha256']) for a in hit['stages']]
    assert plan['original_hole_matches']['H_001']['rows'] == []
    stage = hit['stages']
    raw = match.source_table('hole', plan['workbench_binding']['resources']['hole'])
    chain = [row for row in raw['rows'] if row['source']['block_line'] == block]
    assert [(a['line'], a['row_sha256'], a['parameter_source']) for a in stage] == [
        (r['source']['line'], r['source']['row_sha256'], r['fields']) for r in chain]
    if args.get('upper'):
        assert [a['parameter_source']['hole_segment'] for a in stage] == ['1', '1', '1']
        assert [a['process_type'] for a in stage] == ['13', '13', '13']
        assert signature['prebore'] == plan['workbench_binding']['prebore']
    else:
        assert signature['cycle_tools'] == [bores.uid(a) for a in stage]
        assert signature.get('ream_count', 0) == int(args.get('finish') == 'REAM')
    if name == FRONT:
        if args.get('finish') == 'REAM':
            expected = ['11', '12', '14', '18'] if diameter == 10. else ['11', '12', '17', '14']
            cutter = {t['selected_id']: t['dimensions_mm']['D'] for t in source.values()}
            assert [cutter[bores.uid(a)] for a in stage if a['process_type'] in ('12', '14')] == [diameter-.2, diameter]
        else:
            expected = ['11', '12', '17']
        assert [a['process_type'] for a in stage] == expected
    if stage[-1]['process_type'] == '18':
        assert entry._cycle_reach(bores.cycles.segment(plan, hit), stage[-1]) == {451: 1., 518: 1.3, 757: 2.3}[block]
    if args.get('library'):
        lib = plan['workbench_binding']['resources']['tool_library']['sha256']
        assert all(bores.uid(a).split(':')[0] == a['cycle_library_sha256'] == lib for a in stage)


@pytest.mark.parametrize('change', ['missing_side', 'tool_id', 'lower', 'derived', 'depth', 'thread', 'nx_error'])
def test_pilot_cannot_discard_earlier_preview(change):
    p = plate(PILOT, 5., upper=16.)
    item = p['template_matches'][0]
    assert item['status'] == 'dimension_candidate'
    if change == 'missing_side':
        item['rows'].pop()
    elif change == 'tool_id':
        item['rows'][1]['tool_id'] = item['rows'][0]['tool_id']
    elif change == 'lower':
        item['rows'][2]['segment_face_tag'] = 8
    elif change == 'derived':
        item['rows'][0]['derived_from'] = 201
    elif change == 'depth':
        item['segment_filters'][1]['cumulative_mm'] -= 1.
    elif change == 'thread':
        p['workbench_binding']['hole_intents'] = [dict(face_tag=8, method='tap')]
    else:
        item['nx_features'][0]['observations'][0]['parameters']['errors'] = ['duplicate attribute']
    hit = lookup(p)
    assert hit['state'] == 'suggestion' and not hit['stages'] and not entry.selection(p['process_lookup'])


def test_candidate_loss_is_not_evidence_for_sole_candidate():
    p = plate(PILOT, 7., upper=15.)
    matches = p['original_hole_matches']['H_001']['candidates']
    assert [c['source']['line'] for c in matches if c['status'] != 'rejected'] == [113, 192]
    matches[:] = [c for c in matches if c['source']['line'] != 113]
    assert lookup(p)['state'] == 'suggestion'


@pytest.mark.parametrize('name,diameter,args', [
    (PILOT, 5., dict(upper=19.0005)),  # within the reader tolerance, outside the physical block
    (PILOT, 5., dict(upper=19.005)),
    (PILOT, 5., dict(upper=19.0095)),
    (PILOT, 5., dict(upper=16., step=6., depth=95.)),
    (PILOT, 7., dict(upper=15.)),
    (FRONT, 6., {}),
    (FRONT, 5., dict(finish='REAM', color=129)),
    (FRONT, 5., dict(finish='THREAD_PILOT_ONLY', width=.3)),
    (FRONT, 6.005, dict(finish='REAM')),
    (FRONT, 6., dict(finish='REAM', depth=49.)),
    (FRONT, 8., dict(finish='REAMED_RIM_ONLY')),
    (REAR, 6., dict(finish='REAM')),
    (LEGACY, 3.51, {}),
    ('铝材反面', 3.5, {}),  # DJ6_1 is absent from this instance's selected main library
])
def test_no_nominal_rounding_or_cross_intent_substitution(name, diameter, args):
    p = plate(name, diameter, **args)
    hit = lookup(p)
    assert hit['state'] != 'csv' and not entry.selection(p['process_lookup'])


@pytest.mark.parametrize('change', ['omit_ream', 'omit_rim', 'swap', 'new_intent', 'time_of_check', 'tool_library',
                                    'wrong_color', 'wrong_parameter', 'wrong_table', 'diameter', 'virtual_rim'])
def test_preflight_rejects_drift_before_native_registration(change):
    p = plate(FRONT, 10., finish='REAM')
    hit = lookup(p)
    assert [a['line'] for a in hit['stages']] == [459, 460, 461, 462]
    stages = hit['stages']
    if change == 'omit_ream':
        del stages[-2]
    elif change == 'omit_rim':
        stages.pop()
    elif change == 'swap':
        stages.reverse()
    elif change == 'new_intent':
        p['config']['hole_intents'] = [dict(face_tag=7, method='tap')]
    elif change == 'time_of_check':
        p['original_hole_matches']['H_001']['candidates'].pop()
    elif change == 'tool_library':
        p['process_lookup']['tool_library'] = ref('tool_library', 'installed::FBSJ自动钻孔刀库')
    elif change == 'wrong_color':
        p['analysis']['faces'][6]['color'] = 150
    elif change == 'wrong_parameter':
        stages[-1]['parameter_source']['bottom_offset'] = '1.3'
    elif change == 'wrong_table':
        stages[2]['csv_sha256'] = ref('hole', 'installed::XCWB-V9吸盘孔')['sha256']
    elif change == 'diameter':
        p['original_hole_matches']['H_001']['feature']['segments'][0]['diameter_mm'] = 9.8
    else:
        stages[-1]['derived_from'] = 461
    with pytest.raises(ValueError):
        entry._resolve_sources(p)


@pytest.mark.parametrize('change', ['wrong_top', 'side', 'extra_stock', 'body', 'pending', 'no_blank'])
def test_net_top_requires_explicit_complete_plate(change):
    p = plate(LEGACY, 3.5, shape=False)
    top, = [q for q in p['template_matches'] if q['kind'] == 'top_region']
    setup_binding = p['config']['setup_binding']
    if change == 'wrong_top':
        top['face_tags'] = top['descriptor']['seed_face_tags'] = [5]
    elif change == 'side':
        top['descriptor']['side_face_tags'] = [3]
    elif change == 'extra_stock':
        setup_binding['blank']['offsets']['PositiveZ'] = .2
    elif change == 'body':
        setup_binding['body']['tag'] += 1
    elif change == 'pending':
        p['feature_coverage'] = dict(geometry_review=dict(unresolved_ids=['PLANE_6']))
    else:
        setup_binding['blank'] = None
    lookup(p)
    assert not entry.selection(p['process_lookup'])


def test_top_remains_a_reference_and_replays_against_source():
    p = plate(LEGACY, 3.5, shape=False)
    snapshot = deepcopy(p['template_matches'])
    lookup(p)
    assert p['template_matches'] == snapshot
    datum, = [i for i in p['process_lookup']['items'] if i['kind'] == 'exterior']
    assert datum['level'] == 'REF' and not datum['stages'] and not datum['source']
    assert entry._resolve_sources(json.loads(json.dumps(p)))[0]
    datum['face_tags'] = [5]
    with pytest.raises(ValueError):
        entry._resolve_sources(p)


def test_pilot_replays_qualified_preview_after_roundtrip():
    p = plate(PILOT, 4.745, upper=15.45, depth=4.745, step=12.)
    lookup(p)
    p = json.loads(json.dumps(p))
    assert entry._resolve_sources(p)[0]
    p['template_matches'][0]['rows'][-1]['row_sha256'] = '0' * 64
    with pytest.raises(ValueError):
        entry._resolve_sources(p)


def test_same_name_and_line_do_not_authorize_a_cross_version_preview():
    p = plate('铝材反面', 4.745, upper=15.45, depth=4.745, step=12.)
    v4 = plate(PILOT, 4.745, upper=15.45, depth=4.745, step=12.)
    raw, foreign = (plan['template_matches'][0] for plan in (p, v4))
    assert raw['status'] == 'unknown' and not raw['rows']
    assert foreign['block_line'] == 192 and foreign['source']['sha256'] != raw['source']['sha256']
    for key in ('block', 'block_line', 'rows', 'status', 'segment_filters'):
        raw[key] = deepcopy(foreign[key])
    assert lookup(p)['state'] == 'suggestion' and not entry.selection(p['process_lookup'])


def test_alternative_library_same_name_cannot_replace_selected_cutter_id():
    p = plate('铝材反面', 3.5, library='installed::铝-自动钻孔刀库-2')
    hit = lookup(p)
    assert hit['source']['line'] == 682
    hit['stages'][0]['cycle_library_sha256'] = ref('tool_library', 'dedicated::铝-自动钻孔刀库-2')['sha256']
    with pytest.raises(ValueError):
        entry._resolve_sources(p)


def test_plain_through_rechecks_the_original_candidate_and_preview(net_through_plan):
    p = net_through_plan
    p['template_inventory'] = tm.qualify(p['template_matches'], p['workbench_binding']['resources'])
    hit = lookup(p)
    assert [a['line'] for a in hit['stages']] == [851, 852, 853]
    assert batch.signature(p)['cycle_tools'] == [bores.uid(a) for a in hit['stages']]
    assert entry._resolve_sources(p)[0] == [hit]
    changed = deepcopy(p)
    changed['original_hole_matches']['H_001']['candidates'].pop()
    with pytest.raises(ValueError):
        entry._resolve_sources(changed)
    p['template_matches'][0]['rows'][0]['tool_id'] = p['template_matches'][0]['rows'][2]['tool_id']
    with pytest.raises(ValueError):
        entry._resolve_sources(p)


@pytest.mark.parametrize('name,line,part,status', [
    (PILOT, 192, 'XC_16777db8b1d1ed1f.prt', '待验证'),
    (PILOT, 208, 'XC_3ac691e246196661.prt', '待验证'),
    (LEGACY, 518, 'XC_c214553dc8238123.prt', '有回执'),
])
def test_coupon_identity_to_original_stages(name, line, part, status):
    selected = ref('hole', name)
    table = match.source_table('hole', selected)
    block, = [b for b in table['blocks'] if b['source']['line'] == line]
    rows = {r['source']['line']: r for r in table['rows'] if r['block_id'] == block['id']}
    geo = description(dict(role='hole'), table, block, rows)
    if name == LEGACY:
        # The verified DrillCoupons entry is a different model from the interval midpoint.
        geo['segments'][0].update(d=3.5, z=8.)
        geo['entry'] = .3
        p = plate(name, 3.5, depth=8., width=.3, shape=False)
    else:
        upper, lower = geo['segments']
        p = plate(name, lower['d'], upper=upper['d'], step=upper['z'], depth=lower['z'])
    digest = hashlib.sha256(json.dumps(geo, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    assert part == 'XC_' + digest[:16] + '.prt'
    lookup(p)
    actual, _, _ = entry._resolve_sources(p)
    hit, = actual
    assert hit['source'] == dict(selected, line=line)
    data = Path(__file__).resolve().parents[1] / 'docs/xc068/operations.csv'
    with data.open(encoding='utf-8-sig') as stream:
        listed = [row for row in csv.DictReader(stream)
                  if row['模板 SHA256'] == selected['sha256'] and row['块行'] == str(line)]
    assert listed and all(row['状态'] == status and part in row['候选试件'].split(' / ') for row in listed)
    assert [(int(row['工序行']), row['行 SHA256']) for row in listed] == [
        (a['line'], a['row_sha256']) for a in hit['stages']]
