"""Independent pocket ranking against both selected and cross-library CSV rows."""
from copy import deepcopy
from pathlib import Path
import sys
from unittest.mock import Mock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ('src', 'runtime/xc', 'runtime/p08')]
import WorkbenchCsvFrame as frame
import WorkbenchCsvPocket as pocket
import WorkbenchMatch as match
import WorkbenchXctool as xc
import xc_part_process_config as cfg
import xc_template_match as tm


def plate():
    """One rounded 28 x 14 pocket, R6, with eight connected walls."""
    bounds = [-28., -23., 0., 28., 23., 10.]
    faces = []
    for axis in range(3):
        for sign in (-1, 1):
            box = list(bounds)
            box[axis if sign > 0 else axis + 3] = box[axis + 3 if sign > 0 else axis]
            normal = [0., 0., 0.]
            normal[axis] = sign
            faces.append(dict(tag=len(faces) + 1, uf_type=22, bounds=box, normal=normal))
    faces[-1]['edge_tags'] = list(range(100, 112))
    faces.append(dict(tag=7, uf_type=22, normal=[0., 0., 1.], bounds=[-14., -7., 6., 14., 7., 6.],
                      edge_tags=list(range(200, 208))))
    for i, (a, b) in enumerate(((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))):
        wall = dict(tag=8 + i, edge_tags=[100 + i, 200 + i, 300 + i, 300 + (i + 1) % 8])
        x = sorted((14 * a, 8 * a)) if a else [-8., 8.]
        y = sorted((7 * b, b)) if b else [-1., 1.]
        if a and b:
            wall.update(uf_type=16, radius=6., sense=-1, direction=[0., 0., 1.])
        else:
            if a:
                x = [14 * a] * 2
            else:
                y = [7 * b] * 2
            wall.update(uf_type=22, normal=[-a, -b, 0.])
        wall['bounds'] = [x[0], y[0], 6., x[1], y[1], 10.]
        faces.append(wall)
    return dict(faces=faces, bounds=bounds, units='mm')


def block(table, line):
    group, = [b for b in table['blocks'] if b['source']['line'] == line]
    return [tm._row(r) for r in table['rows'] if r['block_id'] == group['id']]


@pytest.fixture
def plan():
    def ref(role, name):
        item = xc.item(cfg, role, 'installed::' + name)
        return dict(path=item['path'], sha256=item['sha256'])

    bound = dict(tool_library=ref('tool_library', 'FBSJ自动钻孔刀库'),
                 frame=ref('frame', '铝件编程配置9-1'), hole=ref('hole', '铝材'),
                 shape=ref('shape', '外形加工-示范配置-吸盘'))
    table = match.catalog(cfg, bound)[0]['frame', pocket.MAIN_TABLE][1]
    dims = dict(family=12, subtype=0, seed_face_tags=[7], side_face_tags=list(range(8, 16)),
                inner_radius_mm=6., width_mm=14., length_mm=28., depth_mm=4.)
    region = dict(feature_id='F1', role='frame', kind='rounded_rectangular_pocket', status='matched',
                  face_tags=list(range(7, 16)), descriptor=dims, source=bound['frame'],
                  block_line=1148, rows=block(table, 1148))
    exterior = dict(feature_id='TOP', role='shape', kind='exterior', status='selected',
                    source=bound['shape'], face_tags=[6], descriptor={}, rows=[])
    setup = dict(stock_top=0., stock_side=0., stock_bottom=0., mcs_origin=[0., 0., 0.],
                 setup_binding=dict(mcs_origin=[0., 0., 0.]))
    return dict(template_matches=[region, exterior], analysis=plate(), config=setup,
                workbench_binding=dict(resources=bound))


def lookup(plan):
    # Supply one real cross-library alternative, keeping the selection, tool,
    # geometry, provenance and ranking code under test.
    def alternative(item, meta, table, *args):
        if item['feature_id'] == 'F1' and meta['name'] == '铝件编程配置2-9':
            return '封闭槽', 1085, block(table, 1085)

    with patch.object(match, 'other_rows', alternative):
        return match.search(cfg, plan, plan['workbench_binding']['resources'])


def test_complete_bound_chain_ranks_before_alternate(plan):
    frozen = deepcopy(plan)
    q = lookup(plan)
    assert plan == frozen
    chosen, = frame.selection(q)
    assert chosen['level'] == 'P2' and chosen['source']['sha256'] == pocket.MAIN_TABLE
    assert [s['line'] for s in chosen['stages']] == [1156, 1157, 1158]
    assert [(v['level'], v['eligible'], v['selected']) for v in chosen['ranked_plans']] == [
        ('P2', True, True), ('P3', True, False)]
    assert pocket.independent(dict(plan, process_lookup=q))
    assert not q['native_generated']


@pytest.mark.parametrize('fault', ['stock', 'origin', 'wall', 'missing_reference', 'mixed', 'unresolved', 'policy'])
def test_incomplete_context_keeps_runnable_alternate(plan, fault, monkeypatch):
    if fault == 'stock':
        plan['config']['stock_top'] = 1.
    elif fault == 'origin':
        plan['config']['setup_binding']['mcs_origin'][0] = 1.
    elif fault == 'wall':
        plan['analysis']['faces'][-1]['edge_tags'].pop()
    elif fault == 'missing_reference':
        plan['template_matches'].pop()
    elif fault == 'mixed':
        plan['template_matches'].append(dict(plan['template_matches'][-1], feature_id='OTHER', face_tags=[2]))
    elif fault == 'unresolved':
        plan['feature_coverage'] = dict(geometry_review=dict(unresolved_ids=['other']))
    elif fault == 'policy':
        monkeypatch.setattr(pocket, 'confirm_main', Mock(side_effect=OSError('policy')))
    q = lookup(plan)
    chosen = q['items'][0]
    assert chosen['level'] == 'P3' and chosen['source']['line'] == 1085
    assert not any(v['eligible'] and v['level'] == 'P2' for v in chosen['ranked_plans'])
