"""The gun-drill checklist cannot certify a catalogue tool or change the plan."""
from copy import deepcopy
import hashlib
import math

import pytest

import WorkbenchCatalogCutters as catalog
import WorkbenchGunReview as gun


CUSTOM = catalog.spec('CUSTOM_FLAT_D8')


def operation(**changes):
    row = dict(tool_id=CUSTOM['selected_id'], tool=CUSTOM['name'], kind='drill',
               d=8., length=450., fl=400., flutes=1, point_angle=180.,
               depth=325., hole_diameter=8., rpm=3000., feed=600.)
    row.update(changes)
    return row


@pytest.mark.parametrize('key', [
    None, '', 'UNKNOWN', 'CUSTOM_D8_FLAT_GUN', 'CUSTOM_FLAT_D80',
    'catalog:CUSTOM_FLAT_D8', 'catalog:CUSTOM_FLAT_D8:'+'0'*64,
    CUSTOM['selected_id']+'_extra', catalog.spec('8706600')['selected_id'],
])
def test_never_match_by_diameter_display_name_or_stale_digest(key):
    assert gun.review(operation(tool_id=key)) == []
    assert gun.review(operation(tool_id=key, tool=catalog.PREFIX+CUSTOM['name'])) == []


def test_same_scope_for_preflight_and_native_readback():
    row = operation()
    original = deepcopy(row)
    notes = gun.review(row)
    assert row == original
    native = operation(tool=catalog.PREFIX+CUSTOM['name'], point_angle=179.99999999999986,
                       collision_check=True, ipw_check=True)
    assert gun.review(native) == notes
    assert isinstance(notes, list) and all(isinstance(n, str) for n in notes)
    text = '\n'.join(notes)
    for term in ('325 mm', '40.625D', '320 mm', '702002134', '全深', '全平底', '导向',
                 '先导孔', '实物有效钻深', '实物悬伸', '无支撑长度', '机床', '高压内冷',
                 '流量', '过滤', '交叉孔', '禁止据此放行'):
        assert term in text
    assert '几何缺失' not in text
    assert CUSTOM['source'] in gun.SOURCES
    assert all(link.startswith('https://') for link in gun.SOURCES)


def test_no_depth_credit_for_pilot_and_no_invented_feed_or_approval():
    notes = gun.review(operation(depth=360., reach=350., stickout=385., material='S50C',
                                 verified=True, coolant='INTERNAL_WATER_SOLUBLE',
                                 pilot_cylinder_mm=50., shoulder_depth_mm=40.))
    text = '\n'.join(notes)
    assert '360 mm' in text and '45D' in text and '有效钻深 350 mm' in text
    assert '缺实物悬伸' not in text
    assert '导向' in text and '高压内冷' in text and '禁止据此放行' in text
    assert all(term not in text for term in ('3000', '600', 'mm/min', 'r/min', '通过', '批准'))


def test_shorter_hole_still_needs_a_flat_bottom_and_guidance():
    text = '\n'.join(gun.review(operation(depth=320., stickout=405., reach=350.)))
    assert '702002134' not in text and '低于该孔全深' not in text
    assert '全平底' in text and '导向' in text and '禁止据此放行' in text
    assert '缺实物' not in text


@pytest.mark.parametrize('bad', [None, True, 0, -3, '325', float('inf'), float('nan'), 10**800])
def test_invalid_input_has_no_ratio_or_assumed_geometry(bad):
    notes = gun.review(operation(depth=bad, d=bad, point_angle=bad))
    text = '\n'.join(notes)
    assert '缺有效全深' in text and '几何缺失' in text and 'point_angle' in text
    assert '702002134' not in text and '40.625D' not in text


def test_only_a_code_is_never_a_verified_catalogue_item():
    text = '\n'.join(gun.review(dict(tool_id=CUSTOM['catalog_code'])))
    assert '缺完整来源标识' in text and '缺有效全深' in text and '缺失' in text
    assert gun.review(None) == [] and gun.review({}) == []


def _chain(tmp_path, order=('pilot', 'long', 'branch'), replace=None):
    """Synthetic single moves in two setups. Two split faces share one branch."""
    names, records, blocks = list(order), [], []
    row = dict(face_tags=[1, 2], native=[], dimensions=dict(entry_center_mm=[0, 0, 0],
        access_axis=[0, 0, 1], crossing_face_tags=[3, 4], bottom_face_tags=[2],
        depth_mm=325., second_diameter_mm=8.))
    side = dict(face_tags=[3, 4], native=[], dimensions=dict(entry_center_mm=[0, 0, -20],
        access_axis=[-1, 0, 0]))
    for key in names:
        owner = side if key == 'branch' else row
        params = owner['dimensions']
        depth = dict(pilot=12+4/math.tan(math.radians(60)), long=325., branch=15.)[key]
        angle = 180 if key == 'long' else 120
        rec = operation(name=key, tool_id=CUSTOM['selected_id'] if key == 'long' else 'db:'+key,
                        tool='T_'+key, depth=depth, point_angle=angle, builder='HoleDrillingBuilder',
                        subtype='DRILLING', approach_feed=150., retract_feed=600.)
        records.append(dict(id=key, record=rec, assessment=dict(review=gun.review(rec)),
                            native=[dict(id=1183, value=False), dict(id=7469, value=0)]))
        seg = dict(axis=list(params['access_axis']), center=list(params['entry_center_mm']),
                   face_tag=owner['face_tags'][0], diameter=8., depth=depth, clearance_abs=11.,
                   explicit_nx_drill=True, approach_mm=3.)
        if key == 'long':
            seg['pilot_cylinder_mm'] = 12.
        step = dict(name=key, retained=True, segment=seg, tool=rec['tool_id'],
                    native_builder=rec['builder'], stage=dict(subtype='DRILLING'))
        owner['native'].append(dict(name=key, status='CHECKED', attempts=[step]))
        msys = '0,0,-20,0,0,-1,1,0,0' if key == 'branch' else '0,0,0,1,0,0,0,1,0'
        block = (f'TOOL PATH/{key},TOOL,T_{key}\nTLDATA/DRILL,MILL,8,0,450,{angle},400\n'
                 f'MSYS/{msys}\nRAPID\nGOTO/0,0,11,0,0,1\nFEDRAT/MMPM,150\nGOTO/0,0,3\n'
                 f'FEDRAT/600\nGOTO/0,0,{-depth:.4f}\nGOTO/0,0,3\nRAPID\nGOTO/0,0,11\nEND-OF-PATH\n')
        if key == 'long' and replace:
            assert replace[0] in block
            block = block.replace(*replace)
        blocks.append(block)
    raw = ''.join(blocks).encode()
    path = tmp_path / 'before_labels.cls'
    path.write_bytes(raw)
    state = dict(operations=names, rows=[row, side], final_verification='cleanup',
                 cleanup=dict(clsf_sha256=hashlib.sha256(raw).hexdigest()))
    return dict(operations=records, production_release=False), state, path


def _notes(audit, state, path):
    gun.annotate(audit, state, path)
    entry, = [item for item in audit['operations'] if item['id'] == 'long']
    return '\n'.join(entry['assessment']['review'])


def test_postpath_evidence_is_idempotent_and_review_only(tmp_path):
    audit, state, path = _chain(tmp_path)
    orig, stages, raw = deepcopy(audit), deepcopy(state), path.read_bytes()
    text = _notes(audit, state, path)
    assert _notes(audit, state, path) == text
    for phrase in ('先导孔 pilot', '圆柱 12 mm', '120°锥底', '未证实导向间隙',
                   '2 张交叉面对应 1 个支孔', '钻削均排在枪钻后', '返回原净空',
                   '150 / 600 / 600 mm/min', '0.2 mm/rev', '#1183 未开启', '#7469 关闭',
                   '缺少 SPINDL、COOLNT', '禁止据此放行'):
        assert phrase in text
    assert not any(term in text for term in ('证据不完整', '批准', '通过'))
    audit['operations'][1]['assessment']['review'] = orig['operations'][1]['assessment']['review']
    assert audit == orig and state == stages and path.read_bytes() == raw


def test_batch_and_program_identity_matters(tmp_path):
    audit, state, path = _chain(tmp_path)
    audit['operations'][1]['record']['tool_id'] += 'stale'
    original = deepcopy(audit)
    gun.annotate(audit, state, None)
    assert audit == original
    audit, state, path = _chain(tmp_path)
    assert '返回原净空' in _notes(audit, state, path)
    state['operations'].reverse()
    assert '顺序不一致' in _notes(audit, state, path)
    path.write_bytes(path.read_bytes()+b'\n')
    text = _notes(audit, state, path)
    assert '摘要不符' in text and '返回原净空' not in text
    path.unlink()
    assert '缺本批刀位' in _notes(audit, state, path)


def test_deleted_or_unowned_cross_drilling_and_order(tmp_path):
    audit, state, path = _chain(tmp_path, ('branch', 'long', 'pilot'))
    text = _notes(audit, state, path)
    assert '交叉孔先于枪钻 branch' in text and '先导孔未排在枪钻前' in text
    state['rows'][1]['native'][0]['attempts'][0]['retained'] = False
    assert '交叉孔缺保留的钻削工序' in _notes(audit, state, path)
    state['rows'][1]['face_tags'].pop()
    assert '交叉面未唯一归属' in _notes(audit, state, path)


@pytest.mark.parametrize('before,after,reason', [
    ('GOTO/0,0,11\nEND', 'GOTO/0,0,10\nEND', '退刀不符'),
    ('FEDRAT/MMPM', 'FEDRAT/MMPR', '未证实进给单位'),
    ('FEDRAT/600', 'FEDRAT/500', '刀位进给与回读不符'),
    ('-325.0000\nGOTO', '-325.0000\nFEDRAT/450\nGOTO', 'retract_feed'),
    ('450,180,400', '450,120,400', '钻头刀位与参数回读不一致'),
])
def test_diagnostic_does_not_trust_a_matching_digest_alone(tmp_path, before, after, reason):
    audit, state, path = _chain(tmp_path, replace=(before, after))
    text = _notes(audit, state, path)
    assert reason in text and '0.2 mm/rev' not in text


def test_pilot_precision_and_no_coolant_inference(tmp_path):
    audit, state, path = _chain(tmp_path)
    item = audit['operations'][1]
    item['native'] = [dict(id=1183, value=True)]
    state['rows'][0]['native'][1]['attempts'][0]['segment']['pilot_cylinder_mm'] += .01
    text = _notes(audit, state, path)
    assert '先导孔有效圆柱深度不符' in text
    assert '#1183 开启' in text and '未证实实际供液' in text and '#7469 待核' in text
    item['native'].append(dict(id=1183, value=False))
    assert '#1183 未读全' in _notes(audit, state, path)
