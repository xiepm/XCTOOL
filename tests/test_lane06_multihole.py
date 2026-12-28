"""Analytical two-hole plates over the shipped hole tables. No NX access."""
from copy import deepcopy
import json
import pytest

from test_lane06_holes import FRONT, REAR, PILOT, plate
from WorkbenchHoleSourceTests import blank, circle
import WorkbenchCsvBores as bores
import WorkbenchCsvFrame as frame
import WorkbenchMatch as match
import WorkbenchP4Batch as jobs
import xc_hole_matching as holes
import xc_nx_regions as regions
import xc_part_process_config as cfg
import xc_template_match as tm


def pair(name, diameters=(6., 8.), *, positions=(-9., 9.), finishes=None):
    """A common 40 x 34 x 8 nominal geometry with separate setup and finish records."""
    rear = name != FRONT
    shape = name != REAR
    a = blank(8.)
    a.update(size=[40., 34., 8.], holes=[])
    for f in a['faces']:
        f.update(direction=f['normal'], sense=1, color=129, attributes={}, attributes_complete=True)
    if not finishes:
        finishes = ('REAMED_RIM_ONLY' if rear else 'REAM',)*2
    openings = []
    native = []
    for i, (x, diameter, finish) in enumerate(zip(positions, diameters, finishes)):
        base = plate(name, diameter, finish=finish, shape=shape)
        cylinder, cone = base['analysis']['faces'][6:]
        raw = base['analysis']['holes'][0]
        cyl, rim = 7+2*i, 8+2*i
        for f, tag in [(cylinder, cyl), (cone, rim)]:
            f.update(tag=tag, edge_tags=[])
            f['point'][0] += x
            for k in (0, 3):
                f['bounds'][k] += x
            a['faces'].append(f)
        circle(a, 8., diameter/2+.3, 6, rim)
        circle(a, 7.7, diameter/2, rim, cyl)
        circle(a, 0., diameter/2, cyl, 5)
        for edge in a['edges'][-3:]:
            edge['arc_geometry']['center'][0] = x
            for point in edge['vertices']:
                point[0] += x
        raw['segments'][0]['face_tag'] = cyl
        raw['face_tags'] = [cyl]
        raw['center'][0] = x
        a['holes'].append(raw)
        identity = deepcopy(base['template_matches'][0]['nx_features'][0])
        identity['face_tags'] = [cyl, rim]
        identity['observations'][0]['parameters']['values']['X_POSITION'] = x
        native.append(identity)
        openings.append(dict(center_xy=[x, 0.], diameter=diameter))
    config = base['config']
    binding = base['workbench_binding']
    if rear:
        a['bodies'] = base['analysis']['bodies']
        binding['prebore'] = dict(name=bores.pilot.MARKER, bounds=list(a['bounds']), holes=openings)
    else:
        config['setup_binding']['blank']['bounds'] = list(a['bounds'])
    bound = binding['resources']
    g = dict(features=[], extensions=dict(horizontal_regions=[]))
    for idx, diameter in enumerate(diameters, 1):
        geo = holes.normalized_hole(a, idx)
        g['features'].append(dict(id='H_%03d' % idx, kind='through_bore', hole=geo, hole_index=idx,
                                  width_mm=diameter, depth_mm=geo['depth'], seed_face_tags=geo['face_tags']))
    items, fm, hm = tm.evaluate(a, g, bound, match.source_table('frame', bound['frame']))
    for i, item in enumerate(m for m in items if m['role'] == 'hole'):
        item.update(threads=[], nx_features=[native[i]])
    tm.resolve_native_holes(items, bound['hole'])
    if not shape:
        g['extensions']['horizontal_regions'] = [dict(feature_id='F_001', seed_face_tags=[6], boundary=dict(status='proven'))]
        assert regions.recover_planes(a, g, items, bound, {}) == ['PLANE_6']
    return dict(config=config, analysis=a, workbench_binding=binding, automatic_features=g,
                template_matches=items, automatic_strategy_matches=fm, original_hole_matches=hm,
                template_inventory=tm.qualify(items, bound))


def lookup(p):
    p['process_lookup'] = match.search(cfg, p, p['workbench_binding']['resources'])
    return frame.ordered(p)


@pytest.mark.parametrize('name,diameters,lines', [
    (FRONT, (6., 8.), [[395, 396, 397, 398], [443, 444, 445, 446]]),
    (FRONT, (6., 10.), [[395, 396, 397, 398], [459, 460, 461, 462]]),
    (FRONT, (6., 6.), [[395, 396, 397, 398]]*2),
    (PILOT, (6., 8.), [[399], [444]]),
    (REAR, (6., 8.), [[357], [402]]),
    (REAR, (6., 6.), [[357], [357]]),
])
def test_independent_plate_preserves_every_original_occurrence(name, diameters, lines):
    p = pair(name, diameters)
    rows = lookup(p)
    assert [[a['line'] for a in r['stages']] for r in rows] == lines, [
        (i['kind'], i['limits']) for i in p['process_lookup']['items']]
    assert bores.independent(p) and bores.confirm(p) and not frame.pending(p['process_lookup'])
    signature = jobs.signature(p)
    assert signature['only_holes'] and signature['cycle_tools'] == [bores.uid(a) for r in rows for a in r['stages']]
    assert [r['feature_id'] for r in rows] == ['H_001', 'H_002']
    if name == FRONT:
        assert signature['ream_count'] == 2 and 'prebore' not in signature
    else:
        assert signature['prebore']['holes'] == p['workbench_binding']['prebore']['holes']
    baked, source, registrations = frame._resolve_sources(json.loads(json.dumps(p)))
    assert baked == rows and len(registrations) == sum(map(len, lines))
    assert set(source) == set(signature['cycle_tools'])
    assert [bores.cycles.segment(p, r)['center'] for r in rows] == [[-9., 0., 8.], [9., 0., 8.]]


@pytest.mark.parametrize('fault', ['auto_block', 'duplicate_body', 'wrong_active_body', 'wrong_setup', 'dual_stock',
                                   'wrong_top', 'wrong_stock', 'lost_prebore', 'stale_finish', 'missing_rim'])
def test_no_partial_or_cross_stock_selection(fault):
    p = pair(REAR)
    stock = p['workbench_binding']['prebore']
    if fault == 'auto_block':
        p['config']['setup_binding']['blank'] = dict(kind='auto_block', bounds=list(p['analysis']['bounds']),
            offsets={s+k: 0. for s in ('Positive', 'Negative') for k in 'XYZ'})
    elif fault == 'duplicate_body':
        p['analysis']['bodies'][1]['tag'] = p['analysis']['body_tag']
    elif fault == 'wrong_active_body':
        for body in p['analysis']['bodies']:
            body['blanked'] = not body['blanked']
    elif fault == 'wrong_setup':
        p['config']['setup_binding']['body']['tag'] = p['analysis']['bodies'][1]['tag']
    elif fault == 'dual_stock':
        stock.update(center_xy=[-9., 0.], diameter=6.)
    elif fault == 'wrong_top':
        p['template_matches'][-1]['face_tags'] = [5]
    elif fault == 'wrong_stock':
        stock['holes'][0]['diameter'] = 8.
    elif fault == 'lost_prebore':
        del p['workbench_binding']['prebore']
    elif fault == 'stale_finish':
        p['analysis']['faces'][8]['attributes']['XC_HOLE_FINISH'] = 'REAM'
    elif fault == 'missing_rim':
        p['analysis']['faces'][9]['edge_tags'].pop()
    assert not lookup(p)
    assert not bores.independent(p)


@pytest.mark.parametrize('change', ['missing_rear_hole', 'extra_stock', 'column', 'override', 'repeated', 'wrong_body'])
def test_last_moment_plate_conflict_blocks_native_sources(change):
    p = pair(PILOT)
    a, b = lookup(p)
    if change == 'missing_rear_hole':
        p['workbench_binding']['prebore']['holes'].pop()
    elif change == 'extra_stock':
        p['workbench_binding']['prebore']['holes'].append(dict(center_xy=[0., 10.], diameter=2.))
    elif change == 'column':
        a['stages'][0]['parameter_source']['side_stock'] = '0'
    elif change == 'override':
        p['workbench_binding']['prebore']['holes'][1]['center_xy'][0] += .01
    elif change == 'repeated':
        b['feature_id'] = a['feature_id']
    else:
        p['config']['setup_binding']['body']['tag'] += 1
    with pytest.raises(ValueError):
        frame._resolve_sources(p)
