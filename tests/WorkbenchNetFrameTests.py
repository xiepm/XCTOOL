"""Net rectangular frame trials must own a real, uncut upper face."""
from copy import deepcopy
import math

import pytest

from WorkbenchFrameRankingTests import plan, lookup, block
import WorkbenchCsvFrame as frame
import WorkbenchCsvPocket as pocket
import WorkbenchMatch as match
import WorkbenchXctool as xc
import xc_part_process_config as cfg


@pytest.fixture
def net(plan):
    a = plan['analysis']
    bounds = a['bounds']
    a.update(body_tag=30, part_tag=29, edges=[])
    base, top = a['faces'][4:6]
    base['edge_tags'] = list(range(400, 404))
    for j, wall in enumerate(a['faces'][:4]):
        wall['edge_tags'] = [400 + j, 108 + j, 500 + j, 500 + (j + 1) % 4]
        a['edges'].append(dict(tag=400 + j, body_tag=30, linear=True,
                               face_tags=[base['tag'], wall['tag']],
                               vertices=[wall['bounds'][:3], wall['bounds'][3:5] + [bounds[2]]]))
    bound = plan['workbench_binding']['resources']
    bound.pop('shape')
    cfg = plan['config']
    cfg['automatic_sources'] = deepcopy(bound)
    blank = dict(kind='auto_block', bounds=bounds[:],
                 offsets={s+d: 0. for s in ('Positive', 'Negative') for d in 'XYZ'})
    cfg['setup_binding'].update(part_tag=29, body=dict(tag=30, bounds=bounds[:]), blank=blank)
    plan['template_matches'][-1] = dict(feature_id='PLANE_6', role='frame', kind='top_region',
        status='unsupported', face_tags=[top['tag']], source=bound['frame'], block=None, rows=[],
        descriptor=dict(seed_face_tags=[top['tag']], side_face_tags=[], native_basis='planar_faces',
                        level_z_mm=bounds[5]))
    return plan


def test_net_top_is_reference_only_and_does_not_replace_the_selected_frame(net):
    previous = deepcopy(net)
    q = lookup(net)
    assert previous == net
    chosen, = frame.selection(q)
    assert chosen['source']['sha256'] == pocket.MAIN_TABLE
    assert [s['line'] for s in chosen['stages']] == [1156, 1157, 1158]
    ref, = [v for v in q['items'] if v['kind'] == 'exterior']
    assert ref['state'] == 'reference' and ref['face_tags'] == [6] and not ref['stages']
    assert ref['dimensions']['base_wall_tags'] == [1, 2, 3, 4]
    assert ref['dimensions']['base_face_tag'] == 5
    assert 'SRC_STOCK' not in ref['name'] and '净' in ref['name']
    assert pocket.independent(dict(net, process_lookup=q))
    assert not q['native_generated']


def slot_case(net):
    """One 26 x 10 through slot in the synthetic plate. Keep the same outer edges."""
    bound = net['workbench_binding']['resources']
    for role, name in [('frame', '模圣零件编程示范配置'), ('tool_library', pocket.slot.NAME),
                       ('hole', '模圣零件-孔加工示范配置')]:
        selection = xc.item(cfg, role, 'installed::' + name)
        bound[role] = dict(path=selection['path'], sha256=selection['sha256'])
    net['config']['automatic_sources'] = deepcopy(bound)
    faces = net['analysis']['faces']
    del faces[6:]
    faces[4]['edge_tags'].extend(range(200, 204))
    faces[5]['edge_tags'] = list(range(108, 112)) + list(range(100, 104))
    for i, sign in enumerate([-1, 1]):
        x = sign * 8.
        faces.append(dict(tag=7+i, uf_type=16, point=[x, 0., 0.], radius=5., sense=-1,
                          uv_bounds=[0., math.pi], direction=[0., 0., 1.],
                          bounds=[min(x, x+sign*5.), -5., 0., max(x, x+sign*5.), 5., 10.],
                          edge_tags=[100+i, 200+i, 300+i, 302+i]))
    for i, sign in enumerate([-1, 1]):
        y = sign * 5.
        faces.append(dict(tag=9+i, uf_type=22, normal=[0., -sign, 0.],
                          bounds=[-8., y, 0., 8., y, 10.],
                          edge_tags=[102+i, 202+i, 300+2*i, 301+2*i]))
    table = match.catalog(cfg, bound)[0]['frame', pocket.slot.TABLE][1]
    region, top = net['template_matches']
    top['source'] = bound['frame']
    tags = [7, 8, 9, 10]
    region.update(kind='through_capsule_slot', face_tags=tags, source=bound['frame'],
                  descriptor=dict(family=14, subtype=1, seed_face_tags=tags[:], side_face_tags=tags[:],
                      inner_radius_mm=5., width_mm=10., length_mm=26., depth_mm=10.,
                      entry_face_tag=6, exit_face_tag=5),
                  block_line=205, rows=block(table, 205))


def test_through_slot_keeps_original_chain_and_requires_real_exit(net):
    slot_case(net)
    q = lookup(net)
    row, = frame.selection(q)
    assert row['source']['sha256'] == pocket.slot.TABLE
    assert [s['line'] for s in row['stages']] == [213, 214]
    assert q['items'][1]['state'] == 'reference' and not q['items'][1]['stages']
    assert pocket.independent(dict(net, process_lookup=q))
    net['analysis']['faces'][4]['edge_tags'].pop()
    assert not pocket.independent(dict(net, process_lookup=q))


@pytest.mark.parametrize('change', [
    'shape', 'negative_z', 'side', 'side_config', 'bottom', 'missing_offset', 'missing_blank',
    'stock_size', 'mcs', 'wrong_body', 'trimmed_wall', 'missing_base_edge', 'unproved_top',
    'seed', 'overlap', 'unowned', 'other_feature', 'no_rows', 'other_template',
    'foreign_shape', 'degenerate', 'nonfinite', 'duplicate', 'disconnected', 'bool_offset',
    'shared_rim', 'contradictory_stock'
])
def test_net_top_cannot_conceal_stock_or_unaccounted_faces(net, change):
    a = net['analysis']
    bound = net['workbench_binding']['resources']
    cfg = net['config']
    binding = cfg['setup_binding']
    blank = binding['blank']
    region, top = net['template_matches']
    if change == 'shape':
        bound['shape'] = dict(sha256='a'*64)
    elif change == 'negative_z':
        blank['offsets']['PositiveZ'] = -0.1
    elif change == 'side':
        blank['offsets']['PositiveX'] = 0.1
    elif change == 'side_config':
        cfg['stock_side'] = 0.1
    elif change == 'bottom':
        blank['offsets']['NegativeZ'] = 0.1
    elif change == 'missing_offset':
        del blank['offsets']['PositiveZ']
    elif change == 'missing_blank':
        del binding['blank']
    elif change == 'stock_size':
        blank['bounds'][2] -= .002
    elif change == 'mcs':
        binding['mcs_origin'][2] = 1.
    elif change == 'wrong_body':
        binding['body']['tag'] += 1
    elif change == 'trimmed_wall':
        a['faces'][0]['bounds'][5] -= 1.
    elif change == 'missing_base_edge':
        a['edges'].pop()
    elif change == 'unproved_top':
        a['faces'][5]['normal'][2] = -1.
    elif change == 'seed':
        top['descriptor']['seed_face_tags'] = [7]
    elif change == 'overlap':
        region['face_tags'].append(6)
    elif change == 'unowned':
        region['face_tags'].pop()
    elif change == 'other_feature':
        region['kind'] = 'unsupported'
    elif change == 'no_rows':
        region['rows'].clear()
    elif change == 'other_template':
        region['source'] = dict(sha256='b'*64)
    elif change == 'foreign_shape':
        cfg['automatic_sources']['shape'] = dict(sha256='c'*64)
    elif change == 'degenerate':
        a['bounds'][5] = blank['bounds'][5] = a['bounds'][2]
    elif change == 'nonfinite':
        a['faces'][5]['normal'][2] = float('nan')
    elif change == 'duplicate':
        region['face_tags'].append(7)
    elif change == 'disconnected':
        a['faces'][2]['edge_tags'][1] = 37
    elif change == 'bool_offset':
        blank['offsets']['NegativeX'] = False
    elif change == 'shared_rim':
        a['faces'][2]['edge_tags'][1] = a['faces'][1]['edge_tags'][1]
    elif change == 'contradictory_stock':
        blank['offsets']['PositiveZ'] = 1.
    assert not match.stock_reference(net, bound, top)


def test_applicable_positive_allowance_still_needs_stock_pass(net):
    cfg = net['config']
    blank = cfg['setup_binding']['blank']
    cfg['stock_top'] = blank['offsets']['PositiveZ'] = 1.
    blank['bounds'][5] += 1.
    q = lookup(net)
    ref, = [r for r in q['items'] if r['kind'] == 'exterior']
    assert '毛坯工序' in ref['name'] and '净' not in ref['name']
    assert not pocket.independent(dict(net, process_lookup=q))
