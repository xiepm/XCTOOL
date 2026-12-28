"""Rendering contracts. No NX process or workstation-private files needed."""
from copy import deepcopy
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
try:
    import WorkbenchLabels as labels
finally:
    sys.path.pop(0)


def read(path):
    return json.loads((ROOT / path).read_bytes())


def compact(text):
    assert re.fullmatch(r'[a-zA-Z][a-zA-Z0-9]*（[^（）]+）', text), text
    assert len(text.encode('utf-8')) <= 27, text
    assert '待核' not in text, text


def test_seat_program_names_and_size():
    stages = [('定心', 'SPOT_DRILLING'), ('钻孔', 'DRILLING'), ('螺旋铣台肩', 'HOLE_MILLING')]
    tree = {}
    for i, cycles in enumerate([(0, 1)] * 5 + [(1, 2), (1,), (1, 2), (1, 2)], start=1):
        for j, cycle in enumerate(cycles, start=1):
            name = f'SRC_DR_{i:03}_{j}'
            title, subtype = stages[cycle]
            tree[name] = labels.operation(name, {'stage': {'title': title, 'subtype': subtype}}, {})
    assert tree['SRC_DR_001_1'] == 'SpotDrill（定心）'
    assert tree['SRC_DR_006_1'] == 'Drill（钻孔）'
    assert tree['SRC_DR_006_2'] == 'MillSeat（螺铣台肩）'
    areas = ('SRC_FRONT FINISH_FRONT REST_LANDS REST_BEVEL REST_CORNER REST_MARK REST_SHARP '
             'SRC_BACK FINISH_BACK REST_FLAT_01 REST_FLAT_02')
    for name in areas.split():
        tree[name] = labels.operation(name, {'native_builder': 'CavityMillingBuilder'}, {})
    assert len(tree) == 28
    assert tree['SRC_FRONT'] != tree['SRC_BACK']
    assert tree['REST_FLAT_01'] == tree['REST_FLAT_02'] == 'FlatBore（平底孔铣）'
    for display in tree.values():
        compact(display)


def test_receipts_are_immutable_and_stage_specific():
    name = 'SRC_MV_02_2'
    row = {'native': [{'stage': {'subtype': 'COUNTERSINKING', 'title': '锪孔'},
                       'attempts': [{'name': name, 'retained': True}]}]}
    csv = {'steps': [{'name': 'CV_01_03', 'source': {'subtype': '外形精E10'}}]}
    state = {'rows': [row], 'csv_frame': csv}
    snapshot = deepcopy(state)
    assert labels.operation(name, {}, state) == 'Countersink（锪锥孔）'
    assert labels.operation('CV_01_03', {}, state) == 'FinishOD（外形精修）'
    assert labels.operation('SRC_BACK', {'region': '背面找平'}, state) == 'FaceBack（背面找平）'
    assert labels.operation('SRC_001_02', {'adapter': 'hole_making/DRILLING'}, state) == 'Drill（钻孔）'
    assert labels.operation('P4_EXTRA_001', {'mode': 'hole', 'native_builder': 'CylinderMillingBuilder'}, state) == 'MillBore（铣孔）'
    assert labels.operation('P4_001_CONE', {'mode': 'shallow_finish'}, state) == 'Cone（锥底修整）'
    assert state == snapshot


def test_other_routes_and_internal_ids():
    for name in ('SRC_BORE_R3 SRC_LEFT SRC_REST_WEB SRC_REST_RIGHT SRC_REST_BORE_01 '
                 'P4_003_H02 P4_002_STE P4_002_UNDT P4_005_SHA P4_TIP_001 P4_TAP_009 '
                 'P4_SEG_003_02 P4_REST_012 REST_03 IPW_FIN_002 SRC_RELIEF_03 '
                 'SRC_RADIAL_01 REST_SURFACE_02 REST_WALLS SRC_TERRACE_01 SRC_STOCK').split():
        compact(labels.operation(name, {}, {}))
    for mapping in (labels._PROCESS, labels._MODES, labels._REGIONS):
        for text in set(mapping.values()):
            compact(text)


def test_all_bundled_native_csv_and_rule_cycles():
    data = read('runtime/xc/reports/xc534_native_templates.json')
    csv = read('src/WorkbenchCsvTypes.json')['entries']
    rules = read('src/WorkbenchMatchTemplates.json')['rules']
    assert len(data) >= 9 and len(rules) >= 55
    for key in data:
        assert '自定义' not in labels.template('path/' + key + '.prt')
    for row in csv:
        compact(labels.operation('CV_01_02', {'source': row}, {}))
        compact(labels.operation('CV_01_02', {'native_builder': row['builder']}, {}))
    for rule in rules:
        assert not labels.tool_type(rule['tool']).startswith('Tool（')
        for stage in rule['stages']:
            compact(labels.operation('SRC_001_01', {'stage': stage}, {}))
    cycles = {key for item in data.values() for key in item['subtypes']}
    cycles.update(row['subtype'] for row in csv)
    cycles.update(stage['subtype'] for rule in rules for stage in rule['stages'])
    for key in cycles:
        assert '自定义' not in labels.subtype(key)
        compact(labels.operation('SRC_002_01', {'stage': {'subtype': key}}, {}))
    assert labels.subtype('攻牙M3-0.5') == 'Tap（攻牙M3-0.5）'
    assert 'M8F1.25' in labels.subtype('M8F1.25')
    assert labels.subtype('铣牙-M3') != labels.subtype('铣牙-M5')


def test_template_titles_and_library_names():
    catalog = (ROOT / 'docs' / 'CATALOG.md').read_text(encoding='utf-8')
    titles = re.findall(r'^\|(?:外形|框槽|孔加工)\|([^|]+)\|', catalog, flags=re.M)
    libraries = re.findall(r'^\|([^|]+)\|V\d+\|', catalog, flags=re.M)
    assert len(titles) >= 40 and len(libraries) >= 17
    for item in titles + libraries:
        key = item.replace('**默认** ', '')
        value = labels.template(key)
        assert re.fullmatch(r'[A-Za-z][A-Za-z0-9]*（.+）', value), key
        assert '自定义' not in value and not value.startswith('Template（'), key
    assert labels.template(r'C:\cnc\铝件-IPW.csv') == 'AluminumIPW（铝件-IPW）'


def test_duplicate_files_and_preview_keep_their_actual_digest():
    name='铝材反面'
    assert labels.resource(name,'')==labels.template(name)
    assert labels.resource(name,'bad-digest')==labels.template(name)
    for d in ['deecdc73','bbda19d6']:
        assert labels.resource(name,d+'f'*56)==('AluminumBackHoles（铝材反面） · #'+d.upper())


def test_unknown_is_traceable_without_machine_claims():
    first = labels.operation('NEW_ROUTE_993', {}, None)
    assert first.endswith('（待核工序）') and len(first.encode()) <= 27
    assert first == labels.operation('NEW_ROUTE_993', {}, {})
    assert first != labels.operation('NEW_ROUTE_994', {}, {})
    assert 'NEW_ROUTE_993' in labels.subtype('NEW_ROUTE_993')
    assert '新工艺' in labels.template('新工艺')


def test_ui_titles_keep_the_instruction_and_variants():
    assert labels.stage_title({'title': '按有效轴长控底', 'subtype': 'DRILLING'}) == 'Drill（按有效轴长控底）'
    assert labels.stage_title({'title': '锪孔', 'subtype': 'COUNTERSINKING'}) == 'Countersink（锪孔）'
    assert labels.stage_title({'name': '台阶光侧-IPW'}) == 'StepWall（台阶光侧-IPW）'
    assert labels.tool_type('T_CUTTER') == 'TSlotMill（T槽刀）'


def test_plan_dialog_renders_without_changing_receipt(monkeypatch):
    from types import SimpleNamespace as NS
    for folder in ('src', 'runtime/xc', 'runtime/p08'):
        monkeypatch.syspath_prepend(str(ROOT / folder))
    import xc_part_autocam_ui as ui
    rows = []
    dialog = NS(nodes={}, blocks={'labelInfo': NS()}, c=NS(automatic=False, frame_strategy_profile=None),
                display_names=labels, row=lambda *items: rows.append(items))
    receipt = dict(operations=[dict(name='SRC_01', template='ms_cam_hole', subtype='DRILLING')],
                   native_verification=dict(operations=[dict(name='SRC_01')]))
    before = deepcopy(receipt)
    ui.PlanDialog._populate(dialog, receipt)
    assert any(item[1] == 'OP10_SETUP（工件装夹）' for item in rows)
    assert not any(item[1] == 'OP10_FRONT（正面装夹）' for item in rows)
    assert ('treeOper', 'DRILL（钻孔）', 'MosmHole（模圣孔加工） / Drill（钻孔） · SRC_01') in rows
    assert any(item[1] == 'DRILL（钻孔） · SRC_01' for item in rows)
    assert receipt == before
    rows.clear()
    with_digest = deepcopy(receipt)
    with_digest['operations'][0]['native_sha256']='a6'*32
    ui.PlanDialog._populate(dialog, with_digest)
    assert ('treeOper', 'DRILL（钻孔）', 'MosmHole（模圣孔加工） · #A6A6A6A6 / Drill（钻孔） · SRC_01') in rows
    assert labels.operation('REST_FLOOR_01', {}, {}) == 'RestFloor（底面补铣）'
    del dialog.display_names
    rows.clear()
    ui.PlanDialog._populate(dialog, receipt)
    assert ('treeOper', 'SRC_01', 'ms_cam_hole / DRILLING') in rows
    assert not any(item[1].startswith('OP10_') for item in rows)


def test_opposed_preview_keeps_actual_and_unknown_entry_separate(monkeypatch):
    for folder in ('src', 'runtime/xc', 'runtime/p08'):
        monkeypatch.syspath_prepend(str(ROOT / folder))
    import WorkbenchIndexed as ix
    route = dict(name='DrillD6', pilot={'depth': 8}, shoulder={'diameter': 10, 'depth': 3},
                 mill_name='D4', seat_plan={'pattern': 'Spiral', 'radial_gap_mm': 1.0})
    job = dict(strategy='opposed', bulk={'rough': 'D10', 'finish': 'D6', 'allowance': 0.1},
               trial_rates={}, holes=[], flat=[{}], marks=[], bevels=[],
               large=[dict(feature_id='H1', dimensions={'diameter_mm': 6})], port_routes={'H1': route})
    before = deepcopy(job)
    front = dict(ix.preview(job, ix.Z))
    assert '单侧净空 1 mm' in front['StepSeat（分层铣台肩） · H1']
    assert 'FlatBore（平底孔铣） × 1' in dict(ix.preview(job, ix.BACK))
    assert before == job
    del route['seat_plan']
    assert '进刀方式待核对' in dict(ix.preview(job, ix.Z))['MillSeat（铣台肩） · H1']


def test_numbered_stations_follow_support_and_keep_bilingual_form():
    for n, (axis, expected) in enumerate([
            ((0, 0, 1), 'FRONT（正面装夹）'), ((0, 0, -1), 'BACK（反面装夹）'),
            ((-1, 0, 0), 'LEFT（左侧装夹）'), ((1, 0, 0), 'RIGHT（右侧装夹）'),
            ((0, 1, 0), 'YPOS（正Y装夹）'), ((0, -1, 0), 'YNEG（负Y装夹）'),
            ((.36, .48, .8), 'TILT（斜向装夹）')], start=1):
        name = labels.station('OP10_FRONT', n, axis)
        assert name == f'OP{n * 10}_' + expected
        assert labels.station(name, n) == name and len(name.encode('utf8')) <= 31
    assert labels.station('OP20_BACK', 1) == 'OP10_BACK（反面装夹）'
    assert labels.station('薄板', 3) == 'OP30_THIN（薄板装夹）'
    assert labels.station('3+2', 1) == 'OP10_INDEX（定轴装夹）'
    assert labels.station('unknown', 2) == 'OP20_SETUP（工件装夹）'
    assert labels.station('−Z', 2) == 'OP20_BACK（反面装夹）'
    assert labels.station('unknown', 1, (1.e-8, 0, 2.)) == 'OP10_FRONT（正面装夹）'


def test_invalid_orientation_does_not_silently_become_front_or_back():
    import pytest
    for ordinal in (True, -1, 0, 1.5, '1'):
        with pytest.raises(ValueError):
            labels.station('FRONT', ordinal)
    for axis in [(0, 0, 0), [], (0, 1), (1, 0, 0, 0), (0, 0, float('nan')), (float('inf'), 1, 0), '001']:
        with pytest.raises(ValueError):
            labels.station('FRONT', 1, axis)


def test_prismatic_and_indexed_reuse_the_physical_mounting(monkeypatch):
    for folder in ('src', 'runtime/xc', 'runtime/p08'):
        monkeypatch.syspath_prepend(str(ROOT / folder))
    import WorkbenchIndexed as indexed
    z, back = indexed.Z, indexed.BACK
    for machine, tilt in [('4A', (0., .6, .8)), ('4B', (.6, 0., .8)), ('5', (.36, .48, .8))]:
        frames = indexed.placements(dict(machine=machine, allow_flip=True), [z, tilt, back])
        names = [labels.station('', f['station'], f['support']) for f in frames]
        assert names == ['OP10_FRONT（正面装夹）'] * 2 + ['OP20_BACK（反面装夹）']
    three = indexed.placements(dict(machine='3', allow_flip=True), [z, (0., 1., 0.), back])
    assert [labels.station('', f['station'], f['support']) for f in three] == [
        'OP10_FRONT（正面装夹）', 'OP20_YPOS（正Y装夹）', 'OP30_BACK（反面装夹）']


def test_regions_preview_reuses_guard_for_positive_tilt(monkeypatch):
    for folder in ('src', 'runtime/xc', 'runtime/p08'):
        monkeypatch.syspath_prepend(str(ROOT / folder))
    import WorkbenchRegions as regions
    receipt = dict(process_lookup={'context': {'machine': '5'}, 'items': []})
    job = dict(axes=[[0, 0, 1], [.36, .48, .8], [0, 1, 0]], reliefs=[], surfaces=[],
               rough={'name': 'D6'}, finish={'name': 'D4'})
    original = deepcopy(job)
    rows = list(regions.preview(receipt, job))
    assert [row[0] for row in rows[:3]] == ['OP10_FRONT（正面装夹）', 'Index（定轴转位）', 'OP20_YPOS（正Y装夹）']
    assert '沿用本装夹' in rows[1][1] and '3+2' in rows[1][1]
    assert job == original


def test_port_steps_thin_plate_legacy_and_native_hole_routes():
    stage = {'title': '预孔内下刀 · 分层铣台肩', 'subtype': 'HOLE_MILLING'}
    assert labels.operation('SRC_DR_006_2', {'stage': stage}, {}) == 'StepSeat（分层铣肩）'
    assert labels.operation('SRC_REST_BORE1', {}, {}) == 'BoreFine（孔壁精修）'
    assert labels.operation('XC_PLATE_PROFILE_ROUGH', {'kind': 'profile_rough', 'subtype': 'PLANAR_MILL'}, {}) == 'RoughOD（外形开粗）'
    assert labels.operation('XC_PLATE_PROFILE_FINISH', {}, {}) == 'FinishOD（外形精修）'
    assert labels.operation('XC_PLATE_FACE', {}, {}) == 'FaceMill（面铣）'
    assert labels.operation('CUT', {'template': {'subtype': 'HOLE_MILLING'}}, {}) == 'MillBore（铣孔）'
    assert labels.operation('CUT', {}, {'operations': [{'name': 'CUT', 'cycle_type': 'Drill,Tap'}]}) == 'Tap（攻丝）'
    assert labels.operation('ZLEVEL_ROUGH', {}, {}) == 'ZRough（等高开粗）'
    assert labels.operation('XC_AUTO_HO013', {'process_type': 14, 'subtype': 'BORING_REAMING'}, {}) == 'Ream（铰孔）'
    assert labels.operation('XC_AUTO_HO009', {'process_type': '16'}, {}) == 'ThreadMill（铣螺纹）'
    assert labels.operation('XC_AUTO_SH001', {'process_type': 101}, {}) == 'FaceTop（铣顶面）'
    assert labels.operation('XC_AUTO_SG011', {'process_type': 301}, {}) == 'FrameRgh（框开粗）'
    assert labels.operation('XC_AUTO_SRC_002', {'process_type': 303}, {}) == 'FrameFine（框精修）'
    assert labels.operation('OP', {'subtype': 'BORING_REAMING', 'auto_tool': {'family': 'ream'}}, {}) == 'Ream（铰孔）'
    assert labels.operation('OP', {'subtype': 'BORING_REAMING', 'auto_tool': {'family': 'bore'}}, {}) == 'Bore（镗孔）'
    for key in ('XC_PLATE_HOLE_007 XC_A102_SHALLOW_FINISH XC_A011_STEEP_FINISH XC_A012_FLOOR_003 '
                'XC_A011_HOLE_002_01 XC_CSINK_003 XC_DRILL_001 XC_TAP_001 XC_THREAD_001 XC_REAM_003').split():
        compact(labels.operation(key, {}, {}))


def test_source_purpose_before_reused_nx_subtype():
    for title, subtype, expected in (
        ('底壁粗', '底侧精', 'RoughBoth（底壁开粗）'),
        ('侧粗', '底侧精', 'WallRgh（侧壁开粗）'),
        ('侧精', '底侧精', 'WallFine（侧壁精修）'),
        ('腰槽精', '精孔槽粗精', 'SlotFine（槽精修）'),
        ('M4底孔打点带倒角', 'G84', 'SpotEdge（定心倒角）'),
        ('M3钻底孔(通)', 'M3F0.5', 'TapDrill（螺纹底孔）'),
        ('M8钻底孔(盲)', 'M8F1.25', 'TapDrill（螺纹底孔）'),
        ('m8攻牙螺距1.25', 'M8F1.25', 'Tap（攻丝）'),
    ):
        src = dict(title=title, subtype=subtype)
        assert labels.operation('CV_01_01', {'source':src}, {}) == expected
        assert labels.stage_title(src) == expected.split('（')[0]+'（'+title+'）'
        assert src == dict(title=title, subtype=subtype)


def test_wall_finish_retains_its_own_title_when_copying_bore_wall_fields():
    source = dict(subtype='孔侧', title='孔侧')
    child = dict(source=source, feature='H_001', derived_from='CV_01_03')
    assert labels.operation('CV_01_03', {'source':source}, {}) == 'BoreWall（铣孔壁）'
    assert labels.operation('REST_BORE_01', child, {}) == 'BoreFine（孔壁精修）'
    assert labels.operation('REST_BORE_02', {}, {}) == 'BoreFine（孔壁精修）'


def test_csv_name_never_comes_from_native_template_or_short_digest():
    selected = dict(path='钢件.csv', sha256='a'*64)
    actual = dict(path='XCWB-V9吸盘孔.csv', sha256='a'*8+'b'*56)
    plan = dict(workbench_binding=dict(resources=dict(hole=selected)),
                process_lookup=dict(items=[dict(feature_id='H_001', source=actual)]))
    src = dict(template='DK-6061', csv_sha256=actual['sha256'], native_sha256='c'*64)
    assert labels.csv_origin(plan, src, 'H_001') == '工艺表 · XCWBV9VacuumHoles（XCWB-V9吸盘孔） · #AAAAAAAA'
    assert labels.native_origin(src) == 'NX 原生模板 · Holes6061（6061铝孔加工） · #CCCCCCCC'
    assert labels.csv_origin(plan, src, 'H_002') == '工艺表 · #AAAAAAAA'
    src['csv_sha256'] = selected['sha256']
    assert labels.csv_origin(plan, src, 'H_002') == '工艺表 · SteelHoles（钢件） · #AAAAAAAA'
    assert labels.csv_origin(plan, src, 'H_001') == '工艺表 · #AAAAAAAA'


def test_installed_operations_follow_source_purpose():
    saved = sys.path[:]
    sys.path.insert(0, str(ROOT / 'scripts'))
    try:
        import template_evidence
        records = template_evidence.inventory()
    finally:
        sys.path[:] = saved
    assert len(records) == 5273
    for source in records.values():
        f = source['fields']
        src = dict(title=f['name'], subtype=f['subtype'])
        op = labels.operation('CV_01_01', {'source':src}, {})
        compact(op)
        assert labels.stage_title(src).split('（')[0] == op.split('（')[0]
        assert labels._sub(f['name']) or f['name'] in {'仅选体', '测试', '测试2'}
