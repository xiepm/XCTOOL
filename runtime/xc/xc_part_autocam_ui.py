"""Native Block Styler front end for complex CAM (offline import safe).

Journal: main(). Session.Execute: launch() -> JSON receipt, never a JSON editor.
DLX layout/IDs derive from the user's installed MSPartAutoCam[Select].dlx.
Official API examples: UGOPEN/SampleNXOpenApplications/Python/BlockStyler.
No original DLL execution. Native PRT templates use NX's own creation API.
"""
import copy
import hashlib
import importlib.util
import json
import math
from datetime import datetime
from pathlib import Path
import threading
import traceback
import xml.etree.ElementTree as ET
import sys
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import xc_process_presets
import xc_tool_presets
import xc_ms_strategy
import xc_hole_tools
import xc_process_selection_ui
import xc_threadmill_route

VERSION = "0.4.7-source-queue-ui-layout2-candidate"
LAYOUT_WIDTH = 760
TREE_MINIMUM_WIDTH = 720
TREE_INITIAL_HEIGHTS = {'treeFeat': 120, 'treeOper': 200}
ROOT = Path(__file__).resolve().parent
DLX = ROOT / "Application" / "dlxs"
LAST_RESULT = None
DIRECTION = "固定 +Z（绝对坐标）"
AUTO_MODE = '自动识别 / 自动选刀 / 工艺匹配'
FRAME_MODE = '原框源流程候选 / 显式 CSV 与刀库'
FRAME_PROFILE = 'ms_frame_source_1c9590_v1'
QUEUE_EDIT_CONTRACT = 'xc.queue_edit.source_frame_clear.v1'
GENERATE_MODES = ('立即计算', '并行计算', '不计算')
TOOL_MODE = "按参数新建平底刀；浅曲面使用同径球刀"
ROUGH_FAMILIES = {
    'mixed': '混合：平底 / 圆鼻自动选刀',
    'flat': '仅平底铣刀',
    'bull_nose': '仅圆鼻铣刀',
}
HOLE_METHODS = {
    'mixed': '自动：钻孔优先 / 铣孔回退',
    'mill': '仅铣孔',
    'drill': '钻孔：标准钻 / 深孔循环',
    'ream': '铰孔：铰刀 / 原生循环',
    'bore': '镗孔：镗刀 / 原生循环',
    'tap': '攻丝：显式右旋螺纹 / 原生循环',
    'countersink': '沉头：真实模型锥面 / 自动选原库刀',
    'thread_mill': '螺纹铣：显式尺寸（就绪状态见参数区）',
}
HOLE_PROFILES = {None: '当前数值', 'ms_hole_demo_v1': '原孔示范工艺（按已选工序接字段）',
                 'ms_hole_full_chain_v1': '原孔完整序列（已接源块 / 整链执行）'}
SELECT_AUTO_BLOCKS = ('enumUserShapeTemplName', 'enumUserHoleTemplName', 'enumAutomaticHoleProcess')
PLAN_AUTO_BLOCKS = ('enumAutomaticRoughFamily', 'enumAutomaticHoleMethod', 'enumAutomaticHoleProcess')
TAP_NUMBERS = {
    'doubleTapNominal': ('nominal_diameter_mm', '模型孔公称直径 (mm，必填)', 0.),
    'doubleTapMinor': ('minor_diameter_mm', '螺纹小径 (mm，必填)', 0.),
    'doubleTapPitch': ('pitch_mm', '螺距 / 攻丝 F (mm/rev，必填)', 0.),
    'doubleTapLead': ('lead_length_mm', '丝锥引导长度 (mm，必填)', 0.),
    'doubleTapAngle': ('included_angle_degrees', '丝锥引导夹角 (度，必填)', 0.),
}
TAP_HANDS = {'right': '右旋 / 主轴顺时针（当前支持）'}
THREAD_MILL_CONTRACT = 'xc.thread_mill.request5.v1'
THREAD_MILL_NUMBERS = {
    'doubleThreadMillMajor': ('major_diameter_mm', '螺纹大径 / 模型公称孔径 (mm，必填)', 0.),
    'doubleThreadMillMinor': ('minor_diameter_mm', '螺纹小径 (mm，必填)', 0.),
    'doubleThreadMillPitch': ('pitch_mm', '螺距 (mm，必填)', 0.),
}
THREAD_MILL_HANDS = {'right': '右旋螺纹（当前支持）'}
THREAD_MILL_BLOCKS = tuple(THREAD_MILL_NUMBERS) + (
    'groupThreadMillIntent', 'enumThreadMillHand', 'stringThreadMillReference', 'labelThreadMillScope')
PROTECTION_MODES = {'off': '关闭', 'faces': '显式选择保护面', 'color': '显式颜色号', 'attribute': '显式属性 / 类型 / 值'}
PROTECTION_ACTIONS = {'protect': '保护：检查面 / 全局余量 / 最终扫掠', 'exclude': '排除：当前粗加工避让未证，将整单拒绝'}
ATTRIBUTE_TYPES = {'string': '字符串（精确匹配）', 'integer': '整数', 'real': '实数', 'boolean': '布尔 true / false'}
PROTECTION_NUMBERS = {
    'doubleProtectionColor': ('color', '显式面颜色号（无默认映射）', 0.),
    'doubleProtectionStock': ('check_stock_mm', '保护面检查余量 (mm)', 0.),
    'doubleProtectionTolerance': ('tolerance_mm', '保护检查公差 (mm)', .001),
}
ADVANCED_BLOCKS = (tuple(TAP_NUMBERS) + ('groupTapIntent','enumTapSource','enumTapHand','stringTapReference','labelTapScope') +
    tuple(PROTECTION_NUMBERS) + ('groupFaceProtection','enumProtectionMode','enumProtectionAction',
    'selectionProtectedFaces','enumProtectionAttributeType','stringProtectionAttributeName',
    'stringProtectionAttributeValue','labelProtectionScope')) + THREAD_MILL_BLOCKS


def tap_defaults():
    return dict({field: initial for field, _, initial in TAP_NUMBERS.values()}, source_id=None, hand='right', reference='')


def threadmill_defaults():
    return dict({field: initial for field, _, initial in THREAD_MILL_NUMBERS.values()}, hand='right', reference='')


def threadmill_request(values):
    if type(values) is not dict or set(values) != set(threadmill_defaults()):
        raise ValueError('螺纹铣需显式大径、小径、螺距、旋向与尺寸依据五项参数')
    out = copy.deepcopy(values)
    for field, label, _ in THREAD_MILL_NUMBERS.values():
        out[field] = _explicit_number(values[field], label)
    if out['minor_diameter_mm'] >= out['major_diameter_mm']:
        raise ValueError('螺纹小径必须小于大径')
    if out['hand'] != 'right':raise ValueError('当前只支持右旋螺纹铣')
    if not isinstance(out['reference'], str) or not out['reference'].strip():
        raise ValueError('请填写明确的螺纹尺寸依据')
    return xc_threadmill_route.request(out)


def threadmill_backend_status(api):
    """Only an explicit core integration contract enables UI dispatch; no NX call."""
    try:
        loader = getattr(api, '_local_module', None)
        if loader is None:
            return dict(ready=False, diagnostic='API has no local core loader')
        core = loader('complex_cam')
        contract = getattr(core, 'THREAD_MILL_UI_CONTRACT', None)
        return dict(ready=contract == THREAD_MILL_CONTRACT, contract=contract,
                    core_sha256=getattr(core, '_xc_source_sha256', None), core_version=getattr(core, 'VERSION', None))
    except Exception as exc:
        return dict(ready=False, diagnostic=str(exc))


def protection_defaults():
    return dict({field: initial for field, _, initial in PROTECTION_NUMBERS.values()}, mode='off', action='protect',
                attribute_type='string', attribute_name='', attribute_value='')


def _explicit_number(value, label, positive=True):
    try:
        valid = type(value) in (int, float) and math.isfinite(value) and (value > 0 if positive else value >= 0)
    except OverflowError:
        valid = False
    if not valid: raise ValueError(label + '必须为显式有限数值')
    return float(value)


def tap_request(values, catalog=None):
    """Exactly eight explicit fields. Catalog identity, never tool-name parsing."""
    if not isinstance(values, dict) or set(values) != set(tap_defaults()):
        raise ValueError('攻丝必须提供全部八项显式螺纹 / 刀具字段')
    rows = [r for r in (catalog or xc_hole_tools.catalog())['tools']
            if r['family'] == 'tap' and r['id'] == values['source_id']]
    if len(rows) != 1: raise ValueError('请选择当前原刀库的真实丝锥 ID；刀库变化需重新打开界面')
    if set(rows[0]['reasons']) - {'MISSING_THREAD_PITCH','TAP_NOMINAL_DIAMETER_NOT_ESTABLISHED'}:
        raise ValueError('该源丝锥仍有不支持的原始几何字段')
    out = copy.deepcopy(values)
    for field, label, _ in TAP_NUMBERS.values(): out[field] = _explicit_number(values[field], label)
    if values['hand'] != 'right': raise ValueError('当前只支持显式右旋攻丝')
    if not isinstance(values['reference'], str) or not values['reference'].strip():
        raise ValueError('必须填写螺纹尺寸 / 刀具几何依据；不从刀名推断')
    d, minor, lead, angle = (out[k] for k in ('nominal_diameter_mm','minor_diameter_mm','lead_length_mm','included_angle_degrees'))
    if not 0 < minor < d: raise ValueError('螺纹小径必须小于公称直径')
    if not 0 < angle < 180 or not 0 < d-2*lead*math.tan(math.radians(angle/2)) < d:
        raise ValueError('引导长度 / 夹角产生无效丝锥尖端直径')
    return out


def protection_request(values, face_tags=()):
    """Only explicit UI selectors; core builds scope from its fresh analysis."""
    if not isinstance(values, dict) or set(values) != set(protection_defaults()):
        raise ValueError('保护选项字段不完整')
    mode, action = values['mode'], values['action']
    if mode not in PROTECTION_MODES or action not in PROTECTION_ACTIONS:
        raise ValueError('保护选择方式 / 动作无效')
    if mode == 'off': return None
    stock = _explicit_number(values['check_stock_mm'], '检查余量', False)
    tolerance = _explicit_number(values['tolerance_mm'], '检查公差')
    if tolerance > .1: raise ValueError('检查公差必须≤0.1 mm')
    if mode == 'faces':
        if len(face_tags) != 1 or type(face_tags[0]) is not int or face_tags[0] <= 0:
            raise ValueError('当前保护路线必须显式选择一个本体面；矩形和 +Z 由 fresh 分析验证')
        selector = {'face_tags':list(face_tags)}
    elif mode == 'color':
        color = _explicit_number(values['color'], '颜色号', False)
        if color != int(color): raise ValueError('颜色号必须为整数，不进行原厂颜色推断')
        selector = {'colors':[int(color)]}
    else:
        name, raw, kind = values['attribute_name'], values['attribute_value'], values['attribute_type']
        if not isinstance(name, str) or not name.strip() or not isinstance(raw, str) or kind not in ATTRIBUTE_TYPES:
            raise ValueError('必须提供属性名、显式类型和值')
        if kind == 'string': value = raw
        elif kind == 'boolean':
            if raw not in ('true','false'): raise ValueError('布尔属性值必须为 true 或 false')
            value = raw == 'true'
        else:
            try: value = int(raw) if kind == 'integer' else float(raw)
            except (ValueError, OverflowError): raise ValueError('属性值与所选数字类型不符') from None
            if kind == 'real' and not math.isfinite(value): raise ValueError('实数属性必须有限')
        selector = {'attributes':{name:value}}
    return dict(selectors={action+'_'+k:v for k,v in selector.items()}, check_stock_mm=stock, tolerance_mm=tolerance)


def automatic_options(rough_family, hole_method, hole_profile=None):
    """Explicit UI codes only; never infer a family from a tool/strategy name."""
    if (not isinstance(rough_family, str) or rough_family not in ROUGH_FAMILIES
            or not isinstance(hole_method, str) or hole_method not in HOLE_METHODS
            or hole_profile is not None and (not isinstance(hole_profile, str) or hole_profile not in HOLE_PROFILES)):
        raise ValueError('自动粗加工刀型或孔加工方法无效，请重新选择')
    return dict(automatic_rough_family=rough_family, automatic_hole_method=hole_method,
                hole_strategy_profile=hole_profile)


def _choice_code(label, choices):
    matches = [key for key, text in choices.items() if label == text]
    if len(matches) != 1:
        raise ValueError('枚举选项已变化，请重新选择：' + str(label))
    return matches[0]


def _set_choices(block, choices, value):
    if value not in choices:
        raise ValueError('未知自动方法：' + str(value))
    block.SetEnumMembers(list(choices.values()))
    block.ValueAsString = choices[value]
NUMBERS = {
    "doubleToolDiameter": ("tool_diameter", "刀具直径 D (mm)", 8.0),
    "doubleSpindleRpm": ("spindle_rpm", "主轴转速 (rpm)", 3000.0),
    "doubleCutFeed": ("cut_feed", "进给 (mm/min)", 600.0),
    "doubleDepthPerCut": ("depth_per_cut", "切削深度 / 层深 (mm)", 1.0),
    "doubleStepover": ("stepover", "步进 / 横向步距 (mm)", 4.0),
    "doubleFinishAllowance": ("finish_allowance", "粗加工侧面及底面余量 (mm)", 0.2),
    "doubleFluteLength": ("flute_length", "刃长 (mm)", 40.0),
    "doubleToolLength": ("tool_length", "刀具总长 (mm)", 80.0),
    "doubleClearance": ("clearance", "毛坯顶以上安全距离 (mm)", 10.0),
    "doubleTolerance": ("tolerance", "内外公差 (mm)", 0.01),
    "doubleFinishStepdown": ("finish_stepdown", "陡壁精加工最大层深 (mm)", 0.5),
    "doubleSurfaceStepover": ("surface_stepover", "浅曲面最大步距 (mm)", 1.0),
    "doubleSurfaceTolerance": ("surface_tolerance", "浅曲面公差 (mm)", 0.001),
}
XY_STOCK = ("doubleBlankStockX2", "doubleBlankStockX1", "doubleBlankStockY2", "doubleBlankStockY1")
OPERATIONS = {
    "toggleMachShape": ("rough", "实体粗加工"),
    "toggleMachFrame": ("steep_finish", "陡壁精加工"),
    "toggleMachThroughFrame": ("floor_finish", "水平底面精加工"),
    "toggleShallowFinish": ("shallow_finish", "曲面精加工（球刀；B 样条联合加工）"),
    "toggleMachHole": ("holes", "圆柱孔加工（通 / 盲 / 合格台阶孔）"),
}


def config_from_values(values, prefix, setup_binding=None):
    """Pure UI-to-043 mapping; unavailable keys are never sent to the core."""
    if values.get("enumDirType") != DIRECTION:
        raise ValueError("当前只支持绝对坐标固定 +Z 加工方向")
    config = {"workflow": "complex", "name_prefix": prefix}
    for block, (key, _, _) in NUMBERS.items():
        value = values[block]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("%s 必须为有限数值" % key)
        if value < 0 or (key != "finish_allowance" and value == 0):
            raise ValueError("%s 数值范围无效" % key)
        config[key] = float(value)
    stocks = []
    for block in XY_STOCK + ("doubleBlankStockZ2", "doubleBlankStockZ1"):
        value = values[block]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError("毛坯余量必须为非负有限数值")
        stocks.append(float(value))
    if not setup_binding and any(abs(x-stocks[0]) > 1.e-9 for x in stocks[:4]):
        raise ValueError("当前四侧余量必须相同；不能将不对称毛坯替换为均值")
    if not setup_binding and stocks[5] != 0:
        raise ValueError("当前底部余量必须为 0；底面需要另一次装夹")
    config.update(stock_side=stocks[0], stock_top=stocks[4], stock_bottom=stocks[5] if setup_binding else 0.0)
    if setup_binding:
        import xc_setup_binding
        config=xc_setup_binding.apply_config(config,setup_binding)
    config["operations"] = []
    for block, (kind, _) in OPERATIONS.items():
        if type(values[block]) is not bool:
            raise ValueError("工序选择必须为布尔值")
        if values[block]:
            config["operations"].append(kind)
    if not config["operations"]:
        raise ValueError("请至少选择一种加工工序")
    if config["flute_length"] > config["tool_length"]:
        raise ValueError("刃长不能超过刀具总长")
    if max(config["stepover"], config["surface_stepover"]) > config["tool_diameter"]:
        raise ValueError("步距不能超过刀具直径")
    if max(config["depth_per_cut"], config["finish_stepdown"]) > config["flute_length"]:
        raise ValueError("层深不能超过刃长")
    if max(config["tolerance"], config["surface_tolerance"]) > 0.1:
        raise ValueError("公差不能超过 0.1 mm")
    return config


def default_values():
    values = {block: row[2] for block, row in NUMBERS.items()}
    values.update({block: True for block in OPERATIONS})
    values.update({block: 1.0 for block in XY_STOCK})
    values.update(doubleBlankStockZ2=1.0, doubleBlankStockZ1=0.0, enumDirType=DIRECTION)
    return values


def _load_api():
    spec = importlib.util.spec_from_file_location("_xc_native_ui_api", ROOT / "api_entry.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    return api


def plan_diagnostics(r):
    """Plain-language, path-free companion to the full planning receipt."""
    a=r.get('analysis') or {}
    graph=(r.get('automatic_features') or {}).get('extensions',{})
    native=r.get('nx_feature_recognition') or {}
    inv=native.get('face_inventory') or {}
    review=(r.get('feature_coverage') or {}).get('geometry_review') or {}
    lookup=r.get('process_lookup') or {}
    rows=lookup.get('items',[])
    regions=graph.get('horizontal_regions',[])
    failed=[i for i in regions if i['boundary']['status']!='proven']
    converted=[e['tag'] for e in a.get('edges',[]) if e['linear'] and e['kind']!='1']
    def ids(tags):return '、'.join(str(t) for t in tags)
    lines=[]
    if lookup:
        counts=lookup['counts']
        lines.append('五级检索 · '+' / '.join('%s %d'%(k,counts[k]) for k in ('P1','P2','P3','P4','P5')))
        steps=sum(len(it.get('stages',[])) for it in rows if it['level'] in ('P1','P2','P3','P4'))
        lines.append('候选工艺 %d 步，主计划 %d 道。预览尚未生成刀路。'%(steps,len(r.get('operations',[]))))
        if not steps:lines.append('暂无可试算步骤，请检查加工方向、模板筛选、刀具和下列面组。')
    else:lines.append('本次没有五级检索结果。请查看完整回执中的错误信息。')
    if native and native.get('status')!='ok':
        lines.append('NX 原生特征查询未完成，请检查加工环境和许可。')
    if review:
        lines.append('已分类 %d/%d，未归属或冲突 %d 组，独立过渡面 %d 个。'%(
            review['classified_records'],review['physical_records'],review['unresolved_groups'],len(inv.get('transition_only',[]))))
    if regions:
        lines.append('水平面闭合边界 %d/%d，样条直线核验通过 %d 条。'%(len(regions)-len(failed),len(regions),len(converted)))
    if failed:lines.append('请核对下列面的修剪边、内环及邻面。保留真实曲线，不要靠调大毛坯余量修复边界。')
    for region in failed:
        for item in region['boundary']['diagnostics']:
            detail='边 %s · %s'%(item.get('edge_tag','?'),item.get('reason','')) if isinstance(item,dict) else str(item)
            lines.append('边界未证实 · 面 '+ids(region['seed_face_tags'])+' · '+detail)
    for g in native.get('regions',[]):
        if g['axis']=='+Z' and g['link'] in ('unassigned','conflict'):
            lines.append('面组待核对 · '+ids(g['face_tags'])+' · '+', '.join(g['types']))
    for k,label in (('unexplained','未归属面'),('transition_only','独立过渡面'),('other_direction_only','其他方向面')):
        if inv.get(k):lines.append(label+' · '+ids(inv[k]))
    if converted:lines.append('核验为直线的样条边 · '+ids(converted))
    binding=((r.get('config') or {}).get('setup_binding') or {})
    if binding.get('blank'):
        import xc_setup_binding as sb
        values=sb.offsets(binding)
        lines.append('已绑定毛坯 · X− X+ Y− Y+ Z− Z+ 余量 (mm) · '+' / '.join('%.7g'%values[k] for k in sb.AXES))
    for it in rows:
        if it['level'] in ('P5','REF'):continue
        lines.append('%s · %s · %s · %d 步候选'%(it['feature_id'],it['level'],it['kind'],len(it.get('stages',[]))))
    for it in rows:
        if it['level']=='P5':lines.append('建议待核对 · '+it['feature_id']+' · '+'，'.join(it.get('limits',[])))
    if r.get('status')=='template_review':
        lines.extend(e['message'] for e in r.get('errors',[]) if e.get('type')=='TemplateReview')
    return lines


def _summary(receipt):
    errors = receipt.get("errors", [])
    details = [str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errors]
    if receipt.get("error"):
        details.append(str(receipt["error"]))
    return "；".join(details) or str(receipt.get("status", "接口未返回状态"))


def _display_number(value):
    return '%g' % value if type(value) in (int, float) and math.isfinite(value) else '未知'


def _field_value(value, unit):
    units = {'rpm': 'rpm', 'mm/min': 'mm/min', 'mm': 'mm',
             'percent': '% ToolFlat', 'mm_scallop_height': 'mm（残高）'}
    return _display_number(value) + ' ' + units.get(unit, '（单位未证）')


def _chain_sections(receipt, display):
    """Attach child headings to the first row, never allocate a setup per hole."""
    ops = receipt.get('operations') or []
    keys = [op.get('name') for op in ops]
    chain_keys = [op.get('name') for op in ops if op.get('kind') == 'hole_entry_sequence']
    headings = {}
    if display:
        children = [(g, c) for g in display.get('stations', []) for c in g.get('chains', [])]
        if not children:
            return headings  # Earlier receipts did not record child groups.
        import WorkbenchStations as stations
        stations.captions(display)  # Same identity/order checks as the report.
        if display['operations'] != keys or [k for _, c in children for k in c['operations']] != chain_keys:
            raise ValueError('工艺链回执与当前工序顺序不符')
        by_name = {op['name']: op for op in ops}
        for group, chain in children:
            for i, key in enumerate(chain['operations']):
                op = by_name[key]
                if op['entry_index'] != i or 'XC_CHAIN_' + op['hole_sequence_id'][:16].upper() != chain['id']:
                    raise ValueError('孔工艺链来源与子组不符')
            headings[chain['operations'][0]] = (chain['label'],
                '所属装夹 ' + group['label'] + ' · ' + chain['id'] + ' · %d 道' % len(chain['operations']))
    elif chain_keys and receipt.get('status') in ('planned', 'planned_with_unsupported'):
        # Validate mixed-case source IDs before projecting group titles.
        # A projected title never certifies creation of a child group.
        for prepared in receipt.get('hole_sequences') or []:
            if not prepared.get('ready'):
                continue
            digest = prepared['binding_sha256']
            rows = [o for o in ops if o.get('kind') == 'hole_entry_sequence'
                    and o.get('hole_sequence_id') == digest]
            members = [s['name'].upper() for s in prepared['specs']]
            if (not digest or len(members) != 3 or len(set(members)) != 3 or len(set(keys)) != len(keys) or
                    [o['name'] for o in rows] != members or [o['entry_index'] for o in rows] != [0, 1, 2] or
                    members[0] in headings):
                raise ValueError('计划孔工艺链与源行不符')
            start = keys.index(members[0])
            if keys[start:start+3] != members:
                raise ValueError('计划孔工艺链与源行不符')
            headings[members[0]] = ('HoleChain（孔工艺链）', '预览 · %s · %d 道 · 尚未创建子组' %
                                     (prepared.get('feature_id') or digest[:16], len(members)))
    return headings


def operation_detail_rows(op, display_names=None):
    """Presentation of actual per-op evidence; never upgrade a plan to native proof."""
    if op.get('kind') == 'hole_entry_sequence':
        return xc_process_selection_ui.entry_rows(op, display_names)
    rows = []
    if op.get('shape_template'):
        shape=op['shape_template'];mapping=shape['mapping'];tool=op['auto_tool']
        fields=shape['row']['fields']
        rows.append(('外形模板工序', display_names.stage_title(fields) if display_names else fields['name']))
        rows.append(('模板刀具 → 本次刀具',mapping['requested_name']+' → '+mapping['selected_name']))
        rows.append(('本次刀具尺寸',' / '.join(k+' '+_display_number(tool['dimensions_mm'][k]) for k in ('D','R','FL','L'))+' mm'))
        rows.append(('模板来源',shape['row']['source']['path']))
        labels=dict(spindle_rpm='转速 rpm',cut_feed='进给 mm/min',depth_per_cut='切深 mm',
                    stepover='步距 % 刀径',side_stock='侧余量 mm',floor_stock='底余量 mm')
        sources=dict(template_literal='模板数值',selected_tool_process_percent='所选刀具工艺参数',
                     visible_request_stepover_mm_no_library_process='刀库无工艺参数，采用窗口步距')
        for key,v in shape['parameters'].items():
            rows.append((labels[key],_display_number(v['applied'])+'；'+sources[v['source']]))
        rows.append(('刀库来源',tool['source']))
        rows.append(('刀具源行 / SHA','index %s；offset %s；SHA %s'%(tool['index'],tool['offset'],tool['sha256'])))
        rows.append(('安全平面','毛坯顶面 + '+_display_number(op['auto_config']['clearance'])+' mm'))
        return rows
    region=op.get('finish_region') or {}
    if region:
        labels=dict(curved_surfaces='曲面陡峭区 / 球刀',walls='侧壁 / 平底刀',
                    bspline_complete_faces='B 样条整面 / 球刀（NX 陡峭＋非陡峭联合加工）',
                    remaining_shallow_faces='其余浅面 / 球刀')
        rows.append(('精加工区域 / 刀型',labels.get(region['kind'],str(region['kind']))))
        if region.get('area_containment')=='all':
            rows.append(('陡峭/浅面交界重叠',_display_number(region.get('overlap_angle_degrees',0.))+'°；独立选刀策略，仍需检查残料'))
        passages=region.get('passage_constraints') or []
        if passages:
            rows.append(('侧壁通道限径', '最窄已证通道 %s mm；仍需检查内角残料' %
                         _display_number(min(v['width_mm'] for v in passages))))
    step=op.get('finishing_step_policy') or {}
    if step:
        rows.append(('球刀精加工实际步距', '侧向 %s / 层深 %s mm（输入为上限，另受刀径 5%% 限制）' %
                     (_display_number(step['actual_surface_stepover_mm']),_display_number(step['actual_finish_stepdown_mm']))))
        rows.append(('曲面质量', '步距限制不等于公差合格；生成后检查材料去除和残料'))
    tool, config = op.get('auto_tool') or {}, op.get('auto_config') or {}
    family = tool.get('family', tool.get('sourcekind', 'unknown'))
    names = dict(flat='平底铣刀', bull_nose='圆鼻铣刀', ball='球刀', drill='标准钻', ream='铰刀', bore='镗刀',
                 tap='丝锥（显式螺纹覆盖）', countersink='沉头刀（原库锥形刀）', thread_mill='螺纹铣刀（原库螺距匹配）')
    if tool:
        d = tool.get('dimensions_mm', {})
        rows.append(('自动刀具 / ' + str(tool.get('name', '未知')), names.get(family, '未知刀型') + '；' +
                     ' / '.join(k + ' ' + _display_number(d.get(k)) for k in ('D', 'R', 'FL', 'L')) + ' mm'))
        rows.append(('刀具来源', str(tool.get('source', '未提供源路径'))))
        rows.append(('刀具源行 / SHA', 'index %s；offset %s；SHA %s' %
                     (tool.get('index', '?'), tool.get('offset', '?'), tool.get('sha256', '未知'))))
        thread = tool.get('thread_intent') or {}
        if family == 'tap':
            rows.append(('当前工序 S / F', 'S %s rpm；F %s mm/rev（显式螺距）；等效 %s mm/min' %
                (_display_number(config.get('spindle_rpm')), _display_number(thread.get('pitch_mm')), _display_number(config.get('cut_feed')))))
            original = tool.get('source_dimensions_mm') or {}
            raw_pitch = (tool.get('fields', {}).get('2A8') or {}).get('value')
            rows.append(('原丝锥数值保留', '原 D %s mm；原螺距 %s mm；不按刀名推断，不改原刀库' %
                (_display_number(original.get('D')), _display_number(raw_pitch))))
            rows.append(('显式螺纹覆盖', '公称 %s；小径 %s；螺距 %s mm；右旋；引导长 %s mm；夹角 %s 度' %
                tuple(_display_number(thread.get(k)) for k in ('nominal_diameter_mm','minor_diameter_mm','pitch_mm','lead_length_mm','included_angle_degrees'))))
            rows.append(('螺纹依据 / 源ID', str(thread.get('reference','未提供')) + '；' + str(thread.get('source_id','未知'))))
            rows.append(('攻丝范围', '显式公称圆柱模型 / 右旋通孔；未自动生成预钻孔，不代表完整螺纹工艺'))
        else:
            rows.append(('当前工序 S / F', 'S %s rpm；F %s mm/min' %
                         (_display_number(config.get('spindle_rpm')), _display_number(config.get('cut_feed')))))
        if family == 'thread_mill':
            rows.append(('显式螺纹铣尺寸', '大径 %s；小径 %s；螺距 %s mm；旋向 %s' % (
                _display_number(thread.get('major_diameter_mm')), _display_number(thread.get('minor_diameter_mm')),
                _display_number(thread.get('pitch_mm')), '右旋' if thread.get('hand') == 'right' else '未知')))
            rows.append(('螺纹铣尺寸依据', str(thread.get('reference', '未提供'))))
            raw_pitch=(tool.get('fields', {}).get('2A8') or {}).get('value')
            raw_form=(tool.get('fields', {}).get('2F0') or {}).get('value')
            rows.append(('原刀螺距 / 牙型', '%s mm；原 +2F0 %s（%s）' % (
                _display_number(raw_pitch), _display_number(raw_form), 'Metric' if raw_form == 5 else '未证牙型')))
            verified=op.get('thread_clsf_verification') or {}
            rows.append(('螺纹铣 CLSF 门', '本工序实际螺旋检查通过' if verified.get('ok') is True else '尚待实际螺旋 / 螺距 / 进给验证'))
            rows.append(('螺纹铣范围', '公称圆柱上的独立单圈螺旋路线；未自动预钻，不代表实际螺纹牙型或生产验收通过'))
        if family == 'countersink':
            feature=op.get('countersink_feature') or {}
            rows.append(('实际模型沉头', '孔径 %s；口径 %s mm；夹角 %s 度；锥面 %s / 圆柱面 %s' % (
                _display_number(feature.get('bore_diameter_mm')),_display_number(feature.get('target_diameter_mm')),
                _display_number(feature.get('included_angle_deg')),feature.get('cone_face_tag','?'),feature.get('cylinder_face_tag','?'))))
            rows.append(('原沉头刀角度', '原 +250 %s；180−2a → 夹角 %s 度' % (
                _display_number((tool.get('fields',{}).get('250') or {}).get('value')),
                _display_number(tool.get('countersink_included_angle_deg')))))
            rows.append(('沉头范围','仅真实锥面 / 圆柱邻接；不为普通孔虚构倒角；无匹配角度明确未支持；不代表原process17完整流程'))
        if op.get('kind') not in ('hole_drilling', 'hole_thread_milling'):
            depth = op.get('stepdown', config.get('depth_per_cut') if op.get('kind') in ('rough', 'holes') else None)
            step = op.get('source_native_stepover')
            step_text = (_field_value(step.get('value'), step.get('unit')) if step else
                         _field_value(config.get('surface_stepover') if op.get('kind') == 'shallow_finish' else config.get('stepover'), 'mm'))
            rows.append(('当前工序层深 / 步距', '%s；步距 %s（本工序参数，不代表全部源字段已应用）' %
                         ('层深 %s mm' % _display_number(depth) if depth is not None else '该路线未声明层深', step_text)))
    strategy = op.get('automatic_strategy') or {}
    resolved = op.get('resolved_strategy_fields') or {}
    pending = op.get('source_fields_pending') or {}
    labels = dict(spindle_rpm='S', cut_feed='F', depth_per_cut='切深', stepover='步距', side_stock='侧余量', floor_stock='底余量')
    if strategy:
        source = strategy.get('source') or {}
        rows.append(('原策略路由', str(strategy.get('original_subtype', '未知')) +
                     ('；已采用路由，字段逐项见下' if strategy.get('applied') is True else '；匹配候选，尚未采用')))
        rows.append(('原策略来源', '%s；行 %s；块起始行 %s' %
                     (source.get('path', '未知'), source.get('line', '?'), source.get('block_line', '?'))))
        rows.append(('原策略行 ID', str(strategy.get('candidate_id', '未知'))))
        rows.append(('原刀名 / 实际选刀', '%s → %s（不按原刀名固定选刀）' %
                     (strategy.get('original_tool', '未知'), tool.get('name', strategy.get('selected_tool', '未知')))))
        feed = strategy.get('feed_process') or {}
        for key, value in (feed.get('values') or {}).items():
            if key in ('spindle_rpm', 'cut_feed'):
                rows.append(('原工艺 / ' + labels[key], _field_value(value, 'rpm' if key == 'spindle_rpm' else 'mm/min') +
                             ('；已用于计划参数' if strategy.get('applied') is True else '；候选值，尚未采用')))
        if strategy.get('feed_diagnostic'):
            rows.append(('原 S/F 未采用', str(strategy['feed_diagnostic'])))
        raw_fields = pending.get('raw_fields') or strategy.get('unapplied_fields') or {}
        for key in ('depth_per_cut', 'stepover'):
            if key in raw_fields and not resolved:
                rows.append(('原工艺 / ' + labels[key] + ' 待解析', '原值 %s；需实际操作模式消费，未换算单位' % raw_fields[key]))
        handled = set()
        for key, field in (resolved.get('fields') or {}).items():
            action = field.get('action')
            if resolved.get('ok') is True and action == 'write':
                handled.add(key)
                rows.append(('原工艺 / ' + labels.get(key, key), _field_value(field.get('value'), field.get('unit')) +
                             ('；原生字段已验证' if resolved.get('native_verified') is True else '；已解析写入值，字段原生资格见回执')))
            else:
                rows.append(('原工艺 / ' + labels.get(key, key), '保留/待处理：%s；%s' % (action, field.get('rule', '未提供消费规则'))))
        remaining = sorted(set(strategy.get('unapplied_fields', {})) - handled)
        if remaining:
            rows.append(('未应用原字段', ' / '.join(remaining)))
        if resolved.get('unresolved'):
            rows.append(('原工艺未闭合语义', '；'.join(map(str, resolved['unresolved']))))
    elif tool:
        rows.append(('工艺来源', '独立原生路线；未采用完整原工艺'))
    hole_source = op.get('original_hole_strategy') or {}
    if hole_source:
        source = hole_source.get('source') or {}
        rows.append(('原孔工艺', '按已选工序采用数值字段；其余源行不自动执行' if hole_source.get('applied') is True
                     else '匹配记录 / 待应用，不代表完整原孔流程'))
        rows.append(('原孔源行', '%s；行 %s；ID %s' %
                     (source.get('path', '未知'), source.get('line', '?'), hole_source.get('row_id', '未选定'))))
        for key, field in (hole_source.get('resolved', {}).get('fields') or {}).items():
            if field.get('action') == 'write':
                value = _field_value(field.get('value'), field.get('unit'))
                detail = value + ('；已用于本工序参数' if hole_source.get('applied') is True else '；已解析，尚未采用')
            elif field.get('action') == 'preserve':
                current = op.get('cycle_max_step_mm') if key == 'depth_per_cut' and family == 'drill' else config.get(key)
                unit = 'rpm' if key == 'spindle_rpm' else 'mm/min' if key == 'cut_feed' else 'mm'
                detail = '原值 %s；保留当前%s %s' % (field.get('raw', '未知'),
                         '最大啄钻量' if key == 'depth_per_cut' and family == 'drill' else '参数', _field_value(current, unit))
            else:
                detail = '待处理 / %s；%s' % (field.get('action', 'unknown'), field.get('rule', '未提供'))
            rows.append(('原孔字段 / ' + labels.get(key, key), detail))
        for row_id in hole_source.get('not_executed_source_rows', []):
            rows.append(('原孔匹配行未执行', str(row_id)))
        if hole_source.get('unapplied_fields'):
            rows.append(('原孔字段未接入', ' / '.join(hole_source['unapplied_fields'])))
        rows.append(('原孔工艺范围', '仅指定字段映射；不代表源流程、全部孔型或材料覆盖'))
    if op.get('cycle_type'):
        cycle = op['cycle_type']
        meanings = {'Drill,Deep': '深孔分步钻循环（不是刀具类型）',
                    'Drill': '普通钻循环', 'Drill,Bore': '镗/铰循环；具体刀型见实际源刀',
                    'Drill,Tap': '右旋攻丝循环；每转进给等于显式螺距',
                    'Drill,Csink': '沉头循环；直径 / 角度来自实际模型与匹配源刀'}
        rows.append(('孔循环', '%s；%s' % (cycle, meanings.get(cycle, '回执循环名，语义未映射'))))
        rows.append(('孔路径范围', '当前单段通孔；实际深度来自模型；' +
                     ('原孔数值字段部分采用' if hole_source.get('applied') is True else '原孔策略未应用')
                     if op.get('source_hole_strategy_applied') is False or hole_source else '按本工序回执范围；不外推其他孔型'))
        if op.get('cycle_max_step_mm') is not None:
            rows.append(('最大啄钻量', _field_value(op['cycle_max_step_mm'], 'mm') + '；实际分步由 NX 输出'))
        checked = op.get('cycle_clsf_verification') or {}
        rows.append(('循环 CLSF 检查', '已通过本工序循环门；非生产 NC' if checked.get('ok') is True else '待生成后实际 CLSF 循环门；计划不算通过'))
        if checked.get('command'):
            rows.append(('实际 CLSF 循环', str(checked['command'])))
    elif op.get('kind') in ('hole_mill', 'hole_rough', 'hole_finish', 'hole_bottom', 'hole_floor', 'holes') or op.get('hole'):
        rows.append(('孔路径', '铣孔 / 分阶段清根；不使用钻削循环，不代表全部孔型已覆盖'))
    return rows


def _source_detail_rows(title, value):
    """Lossless leaf display for source evidence, including unknown/empty fields."""
    if isinstance(value, dict) and value:
        for key, child in value.items():
            yield from _source_detail_rows(title + ' / ' + str(key), child)
    elif isinstance(value, (list, tuple)) and value:
        for index, child in enumerate(value):
            yield from _source_detail_rows(title + ' [%s]' % index, child)
    else:
        yield title, ('未提供' if value is None else '空值' if value == '' else
                      json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value)


def frame_source_rows(receipt, display_names=None):
    """Review all original source rows even when the executable operation list is empty.

    Raw selector values have no invented units; resolved values retain the
    consumer's own action/unit/provenance. Candidate data is not native success.
    """
    program = receipt.get('frame_source_program')
    if not isinstance(program, dict):
        return []
    rows = [('原框源流程', '源行候选 %s；是否可生成见执行门；不代表完整原算法或原生验收' % len(program.get('steps', [])))]
    for key, label in (('request', '已选源文件'), ('source_selection', '选库 / 声明 / 生效证据'),
                       ('frontiers', '源语义边界'), ('errors', '源流程阻断')):
        if key in program: rows.extend(_source_detail_rows(label, program[key]))
    for step in program.get('steps', []):
        scope, source = step.get('geometry_scope', {}), step.get('source', {})
        title = '源行 %s / %s' % (source.get('line', step.get('row_id', '?')), scope.get('feature_id', '?'))
        fields = step.get('raw_fields') or {}
        caption = display_names.stage_title(fields) if display_names and fields.get('name') else fields.get('name', '')
        rows.append((title, '顺序 %s；%s；候选状态 %s' %
                     (step.get('order', '?'), caption, step.get('ready', '未确认'))))
        for key, label in (('source', '行身份'), ('raw_fields', '原始字段（未知单位不推断）'),
                           ('tool', '实际选刀'), ('reference_tool', '参考刀'),
                           ('child_selection', '子项选择'), ('child', '原始子项'),
                           ('child_sha256', '子项 SHA'), ('field_preview', '字段消费预览'),
                           ('unbound_selector_fields', '未接选择字段'), ('errors', '阻断')):
            if key in step: rows.extend(_source_detail_rows(title + ' / ' + label, step[key]))
        template = copy.deepcopy(step.get('template') or {})
        # Show this row's actual template identity, not every unrelated PRT member.
        if isinstance(template.get('source'), dict): template['source'].pop('operations', None)
        rows.extend(_source_detail_rows(title + ' / 模板', template))
        resolution = step.get('child_resolution') or {}
        for key in ('status', 'effective_label', 'selected_index', 'runtime_output', 'trace', 'errors'):
            if key in resolution: rows.extend(_source_detail_rows(title + ' / 子项解析 / ' + key, resolution[key]))
    for item in receipt.get('frame_source_adaptations', []):
        rows.extend(_source_detail_rows('源适配候选 / ' + str(item.get('row_id', '?')), item))
    for key, label in (('frame_source_execution', '原框执行门'), ('queue_edit_applied', '已清空待生成队列')):
        if key in receipt: rows.extend(_source_detail_rows(label, receipt[key]))
    original = receipt.get('frame_source_original_program')
    if original:
        rows.append(('清空前原始队列', 'SHA %s；源行 %s；仅历史，不重新加入待生成队列' %
                     (original.get('program_sha256', '?'), len(original.get('steps', [])))))
    return rows


class Context:
    def __init__(self, nx, api):
        self.nx, self.api = nx, api
        self.session = nx.Session.GetSession()
        self.ui = nx.UI.GetUI()
        self.thread = threading.get_ident()
        self.part = self.session.Parts.Work
        if self.part is None:
            raise ValueError("请先打开毫米制零件并设为工作部件")
        self.part_tag = int(self.part.Tag)
        self.body = None
        self.values = default_values()
        self.prefix = "XCUI_" + datetime.now().strftime("%H%M%S_%f")
        self.config, self.plan, self.result = None, None, None
        self.executed = False
        self.automatic_sources = None
        self.setup_binding = None
        self.preset_evidence = None
        self.tool_evidence = None
        self.ball_evidence = None
        self.rough_tool_evidence = None
        self.template_profile = 'ms_frame_v1'
        self.strategy_profile = None
        self.automatic = False
        self.frame_strategy_profile = None
        self.frame_source = None
        self.frame_catalog = None
        self.frame_choices = dict(strategy=None, tool_library=None)
        self.queue_edit = None
        self.automatic_rough_family = 'mixed'
        self.automatic_hole_method = 'mixed'
        self.hole_strategy_profile = None
        self.process_selection = None
        self.process_contract = None
        self.plan_process_contract = None
        self.tap_values = tap_defaults()
        self.thread_mill_values = threadmill_defaults()
        self.thread_mill_backend = dict(ready=False, diagnostic='Not checked for this window')
        self.protection_values = protection_defaults()
        self.protection_faces = []

    def library_path(self):
        return self.automatic_sources['tool_library']['path'] if self.automatic_sources else None

    def check_protected_face(self, face, body=None):
        body = self.body if body is None else body
        self.check_body(body)
        if (not isinstance(face, self.nx.Face) or face.IsOccurrence or
                int(face.OwningPart.Tag) != self.part_tag or int(face.GetBody().Tag) != int(body.Tag) or
                int(face.Tag) not in {int(f.Tag) for f in body.GetFaces()}):
            raise ValueError('保护面必须是当前所选工件上的真实原生面；不接受旧tag、组件或其他实体')
        return int(face.Tag)

    def advanced_config(self, config):
        if not self.automatic:
            if self.protection_values['mode'] != 'off':
                raise ValueError('面保护只支持自动 fresh 规划；请切回自动模式或明确关闭保护')
            return {}
        tap = None
        if self.automatic_hole_method == 'tap':
            if 'holes' not in config['operations']: raise ValueError('攻丝方法要求显式勾选孔加工')
            tap = tap_request(self.tap_values, xc_hole_tools.catalog(self.library_path()))
        thread_mill = None
        if self.automatic_hole_method == 'thread_mill':
            if 'holes' not in config['operations']:raise ValueError('螺纹铣要求显式勾选孔加工')
            if self.hole_strategy_profile is not None or self.process_selection is not None:
                raise ValueError('螺纹铣目前使用独立原库选刀与当前数值；请明确选择“当前数值”并清除原配置文件选择')
            if config['stock_top'] != 0:raise ValueError('公称圆柱螺纹铣要求顶余量为 0，请核对后明确修改')
            thread_mill = threadmill_request(self.thread_mill_values)
            self.thread_mill_backend = threadmill_backend_status(self.api)
            if not self.thread_mill_backend['ready']:
                self.plan = None
                raise ValueError('线程铣后端尚未就绪，当前仅可填写参数，不能规划或生成')
        tags = ([self.check_protected_face(f) for f in self.protection_faces]
                if self.protection_values['mode'] == 'faces' else [])
        protection = protection_request(self.protection_values, tags)
        if protection is not None and config['operations'] != ['rough']:
            raise ValueError('当前面保护仅支持单 +Z 矩形的平底 / 圆鼻粗加工；本次工序 %s 不全是 rough，整单拒绝，不自动取消工序' % config['operations'])
        out = dict(tap=tap, face_policy=protection)
        if thread_mill is not None:out['thread_mill'] = thread_mill
        return out

    def check_body(self, body):
        layer_api = getattr(self.nx, 'Layer', None)
        if layer_api is None:
            layer_api = importlib.import_module('NXOpen.Layer')
        if threading.get_ident() != self.thread:
            raise ValueError("原生界面只能在 NX 主线程调用")
        part = self.session.Parts.Work
        if part is None or int(part.Tag) != self.part_tag:
            raise ValueError("工作部件已变化，请重新打开自动编程窗口")
        if part.PartUnits != self.nx.BasePart.Units.Millimeters:
            raise ValueError("当前只支持毫米制零件")
        if not isinstance(body, self.nx.Body) or not body.IsSolidBody or int(body.OwningPart.Tag) != self.part_tag:
            raise ValueError("请选择当前工作部件自己的实体 Body")
        import xc_setup_binding
        target=xc_setup_binding.selected_target(part,self.nx,self.setup_binding)
        if int(target.Tag)!=int(body.Tag):
            raise ValueError("请选择 WORKPIECE 绑定的零件实体，不能选择毛坯")
        return int(body.Tag)

    def accept_process_selection(self, value, contract):
        value = xc_process_selection_ui.normalize(value)
        checked = xc_process_selection_ui.validate(value, previous_contract=contract)
        self.process_selection = value
        self.process_contract = copy.deepcopy(checked)
        self.plan = None
        self.plan_process_contract = None

    def process_config(self, action, config):
        value = xc_process_selection_ui.check_usage(self.process_selection,
            automatic=self.automatic, operations=config['operations'],
            profile=self.hole_strategy_profile, method=self.automatic_hole_method)
        if action == 'execute' and self.config is not None and self.config.get('process_selection') != value:
            raise ValueError('来源配置与已查看计划不同，请重新确认来源并刷新计划')
        previous = self.plan_process_contract if action == 'execute' else self.process_contract
        if action == 'execute' and value is not None and previous is None:
            raise ValueError('显式来源没有已查看计划的 SHA 合同，请先刷新计划')
        contract = xc_process_selection_ui.validate(value, previous_contract=previous)
        return value, contract

    def frame_options(self, display_names=None):
        if self.frame_catalog is None:
            catalog = xc_process_selection_ui.inventory()
            self.frame_catalog = dict(strategy=catalog['csv']['frame'], tool_library=catalog['tools'])
        def caption(row):
            return (display_names.resource(row['name'], row['source'].get('sha256'))
                    if display_names else row['filename'])
        return {role: dict([(None, '请选择原框 CSV' if role == 'strategy' else '请选择原主刀库')] +
                          [(row['source']['path'], caption(row)) for row in rows])
                for role, rows in self.frame_catalog.items()}

    def frame_config(self, action, config):
        if self.frame_strategy_profile is None:
            if self.queue_edit is not None:
                raise ValueError('本窗口已有原框待生成队列清空记录；不能切换流程丢弃记录，请取消并重新打开新计划')
            return {}
        problems = []
        if not self.automatic or self.template_profile != 'ms_frame_v1': problems.append('自动 + 原框模板')
        if 'holes' in config['operations']: problems.append('在选件页明确取消孔加工')
        if self.hole_strategy_profile is not None: problems.append('孔工艺来源设为当前数值')
        if self.process_selection is not None: problems.append('明确清除原孔 CSV / 刀库配置')
        if self.automatic_hole_method in ('tap', 'thread_mill'): problems.append('离开攻丝 / 螺纹铣显式意图')
        if self.protection_values['mode'] != 'off': problems.append('明确关闭面保护')
        if config['stock_top'] != 0: problems.append('在选件页将顶余量设为 0')
        if problems:
            raise ValueError('原框源流程当前仅支持 frame-only 范围：%s。原孔选项和工序保持不变，不自动取消；选件页参数需取消后重新打开修改。' % '；'.join(problems))
        self.frame_options()
        refs = {}
        fresh = xc_process_selection_ui.inventory()
        current = dict(strategy=fresh['csv']['frame'], tool_library=fresh['tools'])
        for role in ('strategy', 'tool_library'):
            path = self.frame_choices[role]
            rows = [r for r in self.frame_catalog[role] if r['source']['path'] == path]
            if len(rows) != 1:
                raise ValueError('请显式选择原框 CSV 和原主刀库；未采用默认库或孔表声明替代')
            ref = {k: rows[0]['source'][k] for k in ('path', 'sha256')}
            if not any(all(r['source'].get(k) == v for k, v in ref.items()) for r in current[role]):
                raise ValueError('所选原框来源文件已变化或不可用；原 SHA 不会自动更新，请取消后重新选择来源')
            # Also check bytes directly; source identity is not just a menu label.
            if hashlib.sha256(Path(ref['path']).read_bytes()).hexdigest() != ref['sha256']:
                raise ValueError('所选原框来源内容已变化，请重新打开窗口选择来源')
            refs[role] = ref
        refs['selection_reference'] = '原生界面显式原框选择：%s；%s' % tuple(
            Path(refs[role]['path']).name for role in ('strategy', 'tool_library'))
        result = dict(frame_strategy_profile=self.frame_strategy_profile, frame_source=refs)
        if self.queue_edit is not None: result['queue_edit'] = copy.deepcopy(self.queue_edit)
        if action == 'execute' and (self.config is None or
                any(self.config.get(k) != result.get(k) for k in ('frame_strategy_profile', 'frame_source', 'queue_edit'))):
            self.plan = None
            raise ValueError('原框来源或清空记录与已查看计划不同，请先刷新计划')
        self.frame_source = copy.deepcopy(refs)
        return result

    def invoke(self, action):
        global LAST_RESULT
        if action == 'execute' and self.frame_strategy_profile and (self.plan is None or
                self.plan.get('ok') is not True or not self.plan.get('operations') or
                self.plan.get('frame_source_execution', {}).get('ready') is not True):
            raise ValueError('原框源队列尚不可执行；阻断候选和空队列均不是生成计划')
        if action == 'plan':
            self.plan = None  # A failed new choice must never leave an executable old plan.
            self.result = None
            self.plan_process_contract = None
        tag = self.check_body(self.body)
        config = config_from_values(self.values, self.prefix, self.setup_binding)
        config['template_profile'] = self.template_profile
        config['strategy_profile'] = self.strategy_profile
        if self.automatic:
            config.update(automatic=True,strategy_profile=None)
            config.update(automatic_options(self.automatic_rough_family, self.automatic_hole_method, self.hole_strategy_profile))
        config.update(self.frame_config(action, config))
        config.update(self.advanced_config(config))
        try:
            selection, source_contract = self.process_config(action, config)
        except (ValueError, OSError):
            self.plan = None
            raise
        config['process_selection'] = selection
        if not self.automatic and self.ball_evidence is not None:
            v = self.ball_evidence['values']
            config['ball_tool'] = dict(tool_diameter=v['doubleToolDiameter'],
                tool_length=v['doubleToolLength'], flute_length=v['doubleFluteLength'])
        if not self.automatic and self.rough_tool_evidence is not None:
            t = self.rough_tool_evidence
            v = t['values']
            config['rough_tool'] = dict(tool_diameter=v['doubleToolDiameter'],
                tool_length=v['doubleToolLength'], flute_length=v['doubleFluteLength'],
                corner_radius=t['corner_radius'])
        raw = self.api.invoke(action, json.dumps(config, ensure_ascii=False, allow_nan=False))
        if not isinstance(raw, str):
            raise ValueError("api_entry.invoke 必须返回 JSON 字符串")
        receipt = json.loads(raw)
        if not isinstance(receipt, dict):
            raise ValueError("核心回执不是对象")
        self.result = receipt
        receipt['ui_preset'] = self.preset_evidence
        receipt['ui_tool_library'] = self.tool_evidence
        receipt['ui_ball_library'] = self.ball_evidence
        receipt['ui_rough_tool_library'] = self.rough_tool_evidence
        receipt['ui_version'] = VERSION
        receipt['ui_config'] = config
        receipt['ui_process_config'] = copy.deepcopy(source_contract)
        if self.automatic and self.automatic_hole_method == 'thread_mill':
            receipt['ui_thread_mill_backend'] = copy.deepcopy(self.thread_mill_backend)
        LAST_RESULT = receipt
        # Retain the actual UI parameters and provenance even when a modal bridge call expires.
        receipt_path = ROOT / 'reports' / (self.prefix + '_' + action + '.json')
        try:
            receipt_path.parent.mkdir(parents=True, exist_ok=True)
            receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
            if action=='plan' and self.automatic:
                try:
                    lines=plan_diagnostics(receipt)
                    receipt_path.with_suffix('.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8-sig')
                except (KeyError,TypeError,ValueError,AttributeError) as exc:
                    receipt['ui_receipt_write_error']='诊断摘要生成失败 '+str(exc)
        except OSError as exc:
            receipt['ui_receipt_write_error'] = str(exc)
        if action == "execute":
            # A partial success contains real operations: never repeat execution automatically.
            self.executed = bool(receipt.get("created")) or receipt.get("status") in ("generated", "generated_review_required", "partial_unsupported", "failed_state_unknown")
        reviewable = (action == 'plan' and self.frame_strategy_profile == FRAME_PROFILE and
                      receipt.get('status') in ('unsupported_source_frame', 'empty_queue') and
                      isinstance(receipt.get('frame_source_program'), dict) and
                      isinstance(receipt.get('queue_edit_base'), dict))
        reviewable = reviewable or (action=='plan' and receipt.get('status')=='template_review'
                                    and 'template_matches' in receipt)
        if receipt.get("ok") is not True and not reviewable:
            raise ValueError(_summary(receipt))
        analysis = receipt.get("analysis", {})
        if int(analysis.get("body_tag", -1)) != tag or int(analysis.get("part_tag", -1)) != self.part_tag:
            raise ValueError("核心回执与原生选择的工件不一致")
        self.config = config
        if action == "plan":
            self.plan = receipt
            self.process_contract = copy.deepcopy(source_contract)
            self.plan_process_contract = copy.deepcopy(source_contract)
        return receipt


class Dialog:
    def __init__(self, context, filename):
        self.c, self.filename = context, filename
        self.dialog = context.ui.CreateDialog(str(DLX / filename))
        self.blocks, self.initialized, self.busy = {}, False, False
        self.error = None
        self.phase = "create_dialog"
        self.dialog.AddInitializeHandler(self.initialize)
        self.dialog.AddUpdateHandler(self.update)
        self.dialog.AddOkHandler(self.ok)
        self.dialog.AddApplyHandler(self.apply)
        self.dialog.AddEnableOKButtonHandler(self.enable_ok)

    def bind(self):
        root = ET.parse(DLX / self.filename).getroot()
        for item in root.iter("item"):
            if item.get("type") == "uicomp":
                key = item.get("id")
                self.phase = "bind:" + key
                self.blocks[key] = self.dialog.TopBlock.FindBlock(key)
                # Separator is decorative and has no Enable property in NX2412.
                if not key.startswith("separator"):
                    self.blocks[key].Enable = False
                self.blocks[key].Show = False

    def show(self, key, label=None, enabled=True):
        block = self.blocks[key]
        self.phase = "show:" + key
        block.Show, block.Enable = True, enabled
        if label is not None:
            # SelectObject exposes LabelString, unlike Group/Double/Toggle.
            # NX2412 BlockStyler_SelectObject.hxx:419 and ListBodyProperties.py:132.
            property_name = "LabelString" if key in ('selectionPart','selectionProtectedFaces') else "Label"
            self.phase = key + "." + property_name
            setattr(block, property_name, label)
        return block

    def enum(self, key, label, member):
        block = self.show(key, label, False)
        self.phase = key + ".SetEnumMembers"
        block.SetEnumMembers([member])
        self.phase = key + ".ValueAsString"
        block.ValueAsString = member

    def process_controls(self):
        # These runtime properties are supported; sizing/WordWrap remain in DLX.
        if 'buttonProcessSelection' not in self.blocks:
            return
        active = self.c.automatic or self.c.process_selection is not None
        self.show('groupProcessSelection', '原配置文件来源')
        self.show('buttonProcessSelection', '选择原孔 CSV / 刀库与查看冲突…', active and not self.c.executed)
        value = self.c.process_selection
        caption = getattr(getattr(self, 'display_names', None), 'template', str)
        detail = ('未指定（None）；保持当前流程。本入口仅孔域，原框候选需在工序模板显式选择。' if value is None else
                  '仅孔域：%s / %s；文件校验通过不代表完整序列可执行。' % (
                      caption(value['selections']['tool_library']), caption(value['selections']['hole'])))
        if value is not None and self.c.hole_strategy_profile is None:
            detail += ' 请显式选原孔工艺；当前数值不消费所选来源。'
        if self.c.hole_strategy_profile == 'ms_hole_full_chain_v1':
            detail += ' 整链要求自动 + 孔加工 + mixed；不支持的源块整链拒绝。'
        self.show('labelProcessSelection', detail, False)

    def select_process_source(self):
        accepted, value, contract = xc_process_selection_ui.open_selection(self.c, getattr(self, 'display_names', None))
        if accepted:
            self.c.accept_process_selection(value, contract)
            if 'buttonOperAll' in self.blocks:
                self.blocks['buttonOperAll'].Enable = False
                self.blocks['labelInfo'].Label = '来源选择已确认；请刷新分析与计划，原计划不可生成。'
        self.process_controls()
        return accepted

    def layout(self):
        # Pre-layout sizing is serialized in the DLX using official NX templates.
        anchor = self.blocks.get('drawingLayoutWidth')
        if anchor is not None:
            anchor.Show = True; anchor.Enable = False
            # Width/Height are serialized in DLX; NX forbids setting these after Initialize.
        # Label WordWrap is also initialization-only and already serialized.
        if 'group3A' in self.blocks: self.blocks['group3A'].Expanded = False
        if 'group7' in self.blocks: self.blocks['group7'].Expanded = not self.c.automatic
        if 'treeFeat' in self.blocks:
            for key in ('groupTapIntent','groupThreadMillIntent','groupFaceProtection'):
                if key in self.blocks: self.blocks[key].Expanded = False

    @staticmethod
    def tree_tooltip(tree, node, column_id):
        return node.GetColumnDisplayText(column_id)

    def tree_layout(self, key):
        tree = self.blocks[key]
        tree.CanStretchWidth = True; tree.CanStretchHeight = True
        tree.MinimumWidth = TREE_MINIMUM_WIDTH; tree.Width = LAYOUT_WIDTH
        tree.MinimumHeight = 120; tree.Height = TREE_INITIAL_HEIGHTS[key]
        tree.ShowToolTips = True

    def initialize_advanced(self):
        """Existing DLX block classes only; no native calls outside callbacks."""
        for key in ADVANCED_BLOCKS:
            if key not in self.blocks: raise ValueError('DLX缺少显式配置控件：'+key)
        rows = [r for r in xc_hole_tools.catalog(self.c.library_path())['tools'] if r['family'] == 'tap']
        self.tap_rows = {r['id']:r for r in rows}
        if len(self.tap_rows) != len(rows): raise ValueError('丝锥源ID不唯一')
        self.tap_choices = {None:'请选择原刀库丝锥（真实ID；不按名称填尺寸）'}
        self.tap_choices.update({r['id']:'index %s | %s | ID %s' % (r['index'],r['name'],r['id']) for r in rows})
        for key, (_, label, _) in {**TAP_NUMBERS,**THREAD_MILL_NUMBERS,**PROTECTION_NUMBERS}.items():
            self.blocks[key].Label=label;self.blocks[key].MinimumValue=0.
        for key,label in {
            'groupTapIntent':'攻丝 / 显式螺纹与刀具依据','enumTapSource':'原库丝锥（真实ID）',
            'enumTapHand':'螺纹旋向','stringTapReference':'尺寸与几何依据（必填）',
            'groupThreadMillIntent':'螺纹铣 / 显式尺寸与自动选刀',
            'enumThreadMillHand':'螺纹旋向','stringThreadMillReference':'螺纹尺寸依据（必填）',
            'groupFaceProtection':'面保护 / 显式选择规则','enumProtectionMode':'保护选择方式',
            'enumProtectionAction':'保护 / 排除动作','enumProtectionAttributeType':'属性值类型',
            'stringProtectionAttributeName':'属性名（精确匹配）','stringProtectionAttributeValue':'属性值（显式类型）',
            'labelProtectionScope':'仅单 +Z 矩形 / 全部工序 rough；不静默删除其他工序。颜色 / 属性不采用原厂默认。',
        }.items(): self.blocks[key].Label=label
        selection=self.blocks['selectionProtectedFaces']
        selection.LabelString='保护面（当前实体，单面）'
        selection.AutomaticProgression=False;selection.SelectModeAsString='Single'
        selection.MaximumScopeAsString='Within Work Part Only'
        nx=self.c.nx;uf=nx.UF.UFConstants
        selection.SetSelectionFilter(nx.Selection.SelectionAction.ClearAndEnableSpecific,
            [nx.Selection.MaskTriple(uf.UF_solid_type,0,uf.UF_UI_SEL_FEATURE_ANY_FACE)])
        self.advanced_controls(restore=True)

    def advanced_controls(self, restore=False):
        if not hasattr(self,'tap_choices'): return  # Legacy tests without a bound native dialog.
        previous=getattr(self,'syncing',False);self.syncing=True
        try:
            t,p,m=self.c.tap_values,self.c.protection_values,self.c.thread_mill_values
            if restore:
                _set_choices(self.blocks['enumTapSource'],self.tap_choices,t['source_id'])
                _set_choices(self.blocks['enumTapHand'],TAP_HANDS,t['hand'])
                for key,(field,_,_) in TAP_NUMBERS.items():self.blocks[key].Value=t[field]
                self.blocks['stringTapReference'].Value=t['reference']
                _set_choices(self.blocks['enumThreadMillHand'],THREAD_MILL_HANDS,m['hand'])
                for key,(field,_,_) in THREAD_MILL_NUMBERS.items():self.blocks[key].Value=m[field]
                self.blocks['stringThreadMillReference'].Value=m['reference']
                for key,choices,field in (
                    ('enumProtectionMode',PROTECTION_MODES,'mode'),('enumProtectionAction',PROTECTION_ACTIONS,'action'),
                    ('enumProtectionAttributeType',ATTRIBUTE_TYPES,'attribute_type')):
                    _set_choices(self.blocks[key],choices,p[field])
                for key,(field,_,_) in PROTECTION_NUMBERS.items():self.blocks[key].Value=p[field]
                self.blocks['stringProtectionAttributeName'].Value=p['attribute_name']
                self.blocks['stringProtectionAttributeValue'].Value=p['attribute_value']
                self.blocks['selectionProtectedFaces'].SetSelectedObjects(self.c.protection_faces)
            tap=self.c.automatic and self.c.automatic_hole_method=='tap'
            thread_mill=self.c.automatic and self.c.automatic_hole_method=='thread_mill'
            if thread_mill:self.c.thread_mill_backend=threadmill_backend_status(self.c.api)
            protection=self.c.automatic or p['mode']!='off'
            active=protection and p['mode']!='off'
            for key in ADVANCED_BLOCKS:
                if key in TAP_NUMBERS or key in ('groupTapIntent','enumTapSource','enumTapHand','stringTapReference','labelTapScope'):
                    visible=tap
                elif key in THREAD_MILL_BLOCKS:visible=thread_mill
                elif key in ('groupFaceProtection','enumProtectionMode','labelProtectionScope'):visible=protection
                elif key=='selectionProtectedFaces':visible=active and p['mode']=='faces'
                elif key=='doubleProtectionColor':visible=active and p['mode']=='color'
                elif key in ('enumProtectionAttributeType','stringProtectionAttributeName','stringProtectionAttributeValue'):
                    visible=active and p['mode']=='attribute'
                else:visible=active
                self.blocks[key].Show=visible
                self.blocks[key].Enable=visible and not self.c.executed
            self.blocks['enumTapHand'].Enable=False
            self.blocks['enumThreadMillHand'].Enable=False
            ready=self.c.thread_mill_backend['ready']
            self.blocks['labelThreadMillScope'].Label=(
                '后端已接线；当前方案仍需实际生成与验证。' if ready else '后端尚未就绪：仅可填写参数，不能规划或生成。') + (
                '仅 +Z 单段公称圆柱通孔、右旋；顶余量须为 0。原库匹配螺距/小径间隙/刃长；F 为 mm/min，不按螺距改写；不自动预钻。')
            source=self.tap_rows.get(t['source_id'])
            self.blocks['enumTapSource'].BalloonTooltipText=self.tap_choices.get(t['source_id'],self.tap_choices[None])
            text='显式公称圆柱 / 右旋通孔；不从刀名推断；不自动预钻；攻丝 F=螺距 mm/rev。'
            if source:
                text+=' 原 D %s mm；原螺距 %s mm（保留原记录）。'%(
                    _display_number(source['dimensions_mm']['D']),_display_number(source['fields']['2A8']['value']))
            self.blocks['labelTapScope'].Label=text
            if 'doubleCutFeed' in self.blocks:
                self.blocks['doubleCutFeed'].Label='非攻丝 F (mm/min)' if tap else NUMBERS['doubleCutFeed'][1]
        finally:self.syncing=previous

    def read_advanced(self):
        if not hasattr(self,'tap_choices'): return
        t=dict(self.c.tap_values);p=dict(self.c.protection_values);m=dict(self.c.thread_mill_values)
        t['source_id']=_choice_code(self.blocks['enumTapSource'].ValueAsString,self.tap_choices)
        t['hand']=_choice_code(self.blocks['enumTapHand'].ValueAsString,TAP_HANDS)
        for key,(field,_,_) in TAP_NUMBERS.items():t[field]=self.blocks[key].Value
        t['reference']=self.blocks['stringTapReference'].Value
        m['hand']=_choice_code(self.blocks['enumThreadMillHand'].ValueAsString,THREAD_MILL_HANDS)
        for key,(field,_,_) in THREAD_MILL_NUMBERS.items():m[field]=self.blocks[key].Value
        m['reference']=self.blocks['stringThreadMillReference'].Value
        for key,choices,field in (
            ('enumProtectionMode',PROTECTION_MODES,'mode'),('enumProtectionAction',PROTECTION_ACTIONS,'action'),
            ('enumProtectionAttributeType',ATTRIBUTE_TYPES,'attribute_type')):
            p[field]=_choice_code(self.blocks[key].ValueAsString,choices)
        for key,(field,_,_) in PROTECTION_NUMBERS.items():p[field]=self.blocks[key].Value
        p['attribute_name']=self.blocks['stringProtectionAttributeName'].Value
        p['attribute_value']=self.blocks['stringProtectionAttributeValue'].Value
        self.c.tap_values,self.c.protection_values,self.c.thread_mill_values=t,p,m
        self.c.protection_faces=list(self.blocks['selectionProtectedFaces'].GetSelectedObjects())

    def filter(self, block, obj):
        try:
            if block != self.blocks.get('selectionProtectedFaces'):
                return self.c.nx.UF.UFConstants.UF_UI_SEL_REJECT
            body=self.c.body
            if 'selectionPart' in self.blocks:
                selected=list(self.blocks['selectionPart'].GetSelectedObjects())
                if len(selected)!=1:return self.c.nx.UF.UFConstants.UF_UI_SEL_REJECT
                body=selected[0]
            self.c.check_protected_face(obj,body)
            return self.c.nx.UF.UFConstants.UF_UI_SEL_ACCEPT
        except Exception:return self.c.nx.UF.UFConstants.UF_UI_SEL_REJECT

    def report(self, exc):
        self.error = str(exc)
        path = ROOT / "logs" / "ui_error.log"
        message = str(exc)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
            with path.open("a", encoding="utf-8") as stream:
                stream.write("\n[%s] ui=%s dialog=%s phase=%s\n%s" % (
                    datetime.now().astimezone().isoformat(), VERSION, self.filename,
                    self.phase, detail))
            message += "\n完整诊断已记录：" + str(path)
        except OSError as log_exc:
            # Preserve the original NX exception even if the diagnostic directory is unwritable.
            message += "\n诊断日志写入失败：" + str(log_exc)
        self.c.ui.NXMessageBox.Show("XC 零件自动编程", self.c.nx.NXMessageBox.DialogType.Error, message)

    def enable_ok(self):
        return self.initialized and not self.busy

    def run(self):
        try:
            return self.dialog.Launch()
        finally:
            self.dialog.Dispose()


class SelectDialog(Dialog):
    def __init__(self, context):
        super().__init__(context, "XCPartAutoCamSelect.dlx")
        self.dialog.AddFilterHandler(self.filter)
        self.dialog.AddDialogShownHandler(self.shown)
        self.syncing = False
        self.presets = xc_process_presets.load_presets()
        self.tools = xc_tool_presets.load_tools(source_path=self.c.library_path())
        self.balls = xc_tool_presets.load_tools('ball',source_path=self.c.library_path())
        self.rough_tools = xc_tool_presets.load_tools('bull_nose',source_path=self.c.library_path())

    def initialize(self):
        try:
            self.bind()
            for key, label in {"group2": "选择零件", "group2B": "加工方向", "group3A": "毛坯（四侧余量联动）",
                               "group4A": "粗加工", "group4B": "精加工", "group4C": "孔加工",
                               "group7": "刀库 / 刀具与常用参数"}.items():
                self.show(key, label)
            selection = self.show("selectionPart", "选择当前唯一可见实体")
            uf = self.c.nx.UF.UFConstants
            self.phase = "selectionPart.SetSelectionFilter"
            mask = self.c.nx.Selection.MaskTriple(uf.UF_solid_type, 0, uf.UF_UI_SEL_FEATURE_BODY)
            selection.SetSelectionFilter(self.c.nx.Selection.SelectionAction.ClearAndEnableSpecific, [mask])
            self.phase = "selectionPart.AutomaticProgression"
            selection.AutomaticProgression = False
            self.enum("enumDirType", "加工方向", DIRECTION)
            self.enum("enumBlankType", "毛坯方式", "自动包容块（真实实体为部件）")
            toolmenu = self.show('enumToolmagazineNames', '示范刀库 / 平底铣刀')
            toolmenu.SetEnumMembers([AUTO_MODE,'手动输入']+[t['label'] for t in self.tools])
            toolmenu.ValueAsString=AUTO_MODE if self.c.automatic else '手动输入'
            self.show('buttonOptionConfig','按毫米载入选中刀具')
            ballmenu = self.show('enumBallTool', '浅曲面 / 球刀')
            ballmenu.SetEnumMembers(['同径参数球刀']+[t['label'] for t in self.balls])
            ballmenu.ValueAsString = '同径参数球刀'
            roughmenu = self.show('enumRoughTool', '粗加工 / 独立圆鼻刀')
            roughmenu.SetEnumMembers(['使用平底刀']+[t['label'] for t in self.rough_tools])
            roughmenu.ValueAsString = '使用平底刀'
            self.show('buttonRoughTool', '按毫米载入粗加工圆鼻刀')
            self.show('buttonBallTool', '按毫米载入独立球刀')
            for key, axis in zip(XY_STOCK, ("X+", "X−", "Y+", "Y−")):
                self.show(key, axis + " 余量 (mm)").Value = self.c.values[key]
                self.blocks[key].MinimumValue = 0.0
            for key, label, enabled in (("doubleBlankStockZ2", "Z+ 顶余量 (mm)", True),
                                        ("doubleBlankStockZ1", "Z− 底余量（固定 0）", False)):
                self.show(key, label, enabled).Value = self.c.values[key]
                self.blocks[key].MinimumValue = 0.0
            for key, (_, label) in OPERATIONS.items():
                self.show(key, label).Value = self.c.values[key]
            for key, (_, label, _) in NUMBERS.items():
                block = self.show(key, label)
                block.MinimumValue = 0.0
                block.Value = self.c.values[key]
            presets = self.show('enumProcessPouteNames', '切削参数预置')
            presets.SetEnumMembers(['手动参数'] + [p['name'] for p in self.presets])
            presets.ValueAsString = '手动参数'
            self.show('buttonParamConfig', '载入选定预置')
            self.initialize_advanced()
            self.tool_mode_controls()
            self.layout()
            self.initialized = True
        except Exception as exc:
            self.report(exc)

    def shown(self):
        if self.error:return
        try:
            # Dialog memory is restored after Initialize. The visible selection
            # must agree with the execution mode, never a remembered manual tool.
            self.syncing=True
            self.blocks['enumToolmagazineNames'].ValueAsString=AUTO_MODE if self.c.automatic else '手动输入'
            if 'enumDirType' in self.blocks:
                self.blocks['enumDirType'].ValueAsString=DIRECTION
                self.blocks['enumDirType'].Enable=False
            # Original DLX memory can restore unrelated legacy numeric slots
            # after Initialize (observed F=.1 and stock=40). Restore the entire
            # current Context, including operation toggles and linked stock.
            for key in tuple(NUMBERS)+XY_STOCK+('doubleBlankStockZ2','doubleBlankStockZ1')+tuple(OPERATIONS):
                self.blocks[key].Value=self.c.values[key]
            self.tool_mode_controls()
            self.advanced_controls(restore=True)
            self.layout()
        except Exception as exc:self.report(exc)
        finally:self.syncing=False

    def tool_mode_controls(self):
        for key in ('doubleToolDiameter','doubleToolLength','doubleFluteLength',
                    'enumBallTool','enumRoughTool','buttonBallTool','buttonRoughTool','buttonOptionConfig'):
            self.blocks[key].Enable = not self.c.automatic
        self.blocks['enumToolmagazineNames'].Label = '选刀方式 / 示范刀库'
        for key, label, choices, value in (
                (SELECT_AUTO_BLOCKS[0], '自动粗加工刀型', ROUGH_FAMILIES, self.c.automatic_rough_family),
                (SELECT_AUTO_BLOCKS[1], '自动孔加工方法', HOLE_METHODS, self.c.automatic_hole_method),
                (SELECT_AUTO_BLOCKS[2], '孔工艺来源', HOLE_PROFILES, self.c.hole_strategy_profile)):
            block = self.blocks[key]
            block.Show = block.Enable = self.c.automatic
            block.Label = label
            _set_choices(block, choices, value)
        self.advanced_controls()
        self.process_controls()

    def read_automatic_options(self):
        if self.c.automatic:
            rough = _choice_code(self.blocks[SELECT_AUTO_BLOCKS[0]].ValueAsString, ROUGH_FAMILIES)
            hole = _choice_code(self.blocks[SELECT_AUTO_BLOCKS[1]].ValueAsString, HOLE_METHODS)
            profile = _choice_code(self.blocks[SELECT_AUTO_BLOCKS[2]].ValueAsString, HOLE_PROFILES)
            self.c.automatic_rough_family, self.c.automatic_hole_method = rough, hole
            self.c.hole_strategy_profile = profile

    def filter(self, block, obj):
        try:
            if block == self.blocks.get("selectionPart"):
                self.c.check_body(obj)
                return self.c.nx.UF.UFConstants.UF_UI_SEL_ACCEPT
        except Exception:
            pass
        return super().filter(block,obj)

    def update(self, block):
        if not self.initialized or self.syncing:
            return 0
        try:
            self.syncing = True
            self.c.plan = None
            if block == self.blocks.get('buttonProcessSelection'):
                self.select_process_source()
                return 0
            if block in [self.blocks[key] for key in SELECT_AUTO_BLOCKS]:
                self.read_automatic_options()
                self.advanced_controls()
                self.process_controls()
            if block in [self.blocks[k] for k in ADVANCED_BLOCKS if k in self.blocks]:
                self.read_advanced()
                self.advanced_controls()
            if block == self.blocks['enumToolmagazineNames']:
                self.c.automatic = block.ValueAsString == AUTO_MODE
                if self.c.automatic:
                    self.c.strategy_profile = None
                self.tool_mode_controls()
            if block == self.blocks['buttonRoughTool'] and not self.c.automatic:
                label = self.blocks['enumRoughTool'].ValueAsString
                if label == '使用平底刀':
                    self.c.rough_tool_evidence = None
                else:
                    tool = next(t for t in self.rough_tools if t['label'] == label)
                    fresh = next(t for t in xc_tool_presets.load_tools('bull_nose') if t['index'] == tool['index'])
                    if fresh != tool:
                        raise ValueError('圆鼻刀库已变化，请重新打开窗口')
                    if self.blocks['doubleStepover'].Value > tool['values']['doubleToolDiameter']:
                        raise ValueError('粗加工步距超过圆鼻刀直径')
                    if self.blocks['doubleDepthPerCut'].Value > tool['values']['doubleFluteLength']:
                        raise ValueError('粗加工切深超过圆鼻刀刃长')
                    self.c.rough_tool_evidence = copy.deepcopy(tool)
                self.blocks['buttonRoughTool'].Label = ('已载入 ' + self.c.rough_tool_evidence['name'] + ' 圆鼻刀') if self.c.rough_tool_evidence else '按毫米载入粗加工圆鼻刀'
            if block == self.blocks['buttonBallTool'] and not self.c.automatic:
                label = self.blocks['enumBallTool'].ValueAsString
                if label == '同径参数球刀':
                    self.c.ball_evidence = None
                else:
                    ball = next(t for t in self.balls if t['label'] == label)
                    fresh = next(t for t in xc_tool_presets.load_tools('ball') if t['index'] == ball['index'])
                    if fresh['sha256'] != ball['sha256']:
                        raise ValueError('球刀库已变化，请重新打开窗口')
                    if self.blocks['doubleSurfaceStepover'].Value > ball['values']['doubleToolDiameter']:
                        raise ValueError('浅曲面步距超过球刀直径')
                    self.c.ball_evidence = copy.deepcopy(ball)
                self.blocks['buttonBallTool'].Label = ('已载入 ' + self.c.ball_evidence['name'] + ' 独立球刀') if self.c.ball_evidence else '按毫米载入独立球刀'
            if block == self.blocks['buttonOptionConfig'] and not self.c.automatic:
                label=self.blocks['enumToolmagazineNames'].ValueAsString
                if label=='手动输入':
                    self.c.tool_evidence=None
                else:
                    tool=next(t for t in self.tools if t['label']==label)
                    fresh=next(t for t in xc_tool_presets.load_tools() if t['index']==tool['index'])
                    if fresh['sha256']!=tool['sha256']:
                        raise ValueError('刀库已变化，请重新打开窗口')
                    mapped=xc_tool_presets.values_for(tool,{k:self.blocks[k].Value for k in NUMBERS})
                    for key,value in mapped.items(): self.blocks[key].Value=value
                    self.c.tool_evidence=copy.deepcopy(tool)
            if block == self.blocks['buttonParamConfig']:
                name = self.blocks['enumProcessPouteNames'].ValueAsString
                if name == '手动参数':
                    self.c.preset_evidence = None
                else:
                    preset = next(p for p in self.presets if p['name'] == name)
                    fresh = next(p for p in xc_process_presets.load_presets() if p['name'] == name)
                    if fresh['sha256'] != preset['sha256']:
                        raise ValueError('参考配置已变化，请重新打开窗口')
                    mapped = xc_process_presets.values_for(preset, self.blocks['doubleToolDiameter'].Value)
                    for key, value in mapped.items():
                        self.blocks[key].Value = value
                    self.c.preset_evidence = {k: preset[k] for k in ('name','path','line','sha256')}
                    self.c.preset_evidence['loaded_values'] = mapped
            if any(block == self.blocks[key] for key in XY_STOCK):
                for key in XY_STOCK:
                    self.blocks[key].Value = float(block.Value)
            return 0
        except Exception as exc:
            self.report(exc)
            return 1
        finally:
            self.syncing = False

    def apply(self):
        if not self.enable_ok():
            return 1
        try:
            self.busy = True
            self.c.plan = None
            selected = list(self.blocks["selectionPart"].GetSelectedObjects())
            if len(selected) != 1:
                raise ValueError("请选择一个实体；不能选择面、组件或多个工件")
            self.c.check_body(selected[0])
            values = {key: self.blocks[key].Value for key in NUMBERS}
            values.update({key: self.blocks[key].Value for key in XY_STOCK + ("doubleBlankStockZ2", "doubleBlankStockZ1")})
            values.update({key: bool(self.blocks[key].Value) for key in OPERATIONS})
            values["enumDirType"] = self.blocks["enumDirType"].ValueAsString
            config_from_values(values, self.c.prefix, self.c.setup_binding)
            self.read_automatic_options()
            self.c.values, self.c.body = values, selected[0]
            self.read_advanced()
            self.c.invoke("plan")
            return 0
        except Exception as exc:
            self.report(exc)
            return 1
        finally:
            self.busy = False

    def ok(self):
        return self.apply()


class PlanDialog(Dialog):
    def __init__(self, context):
        super().__init__(context, "XCPartAutoCam.dlx")
        self.nodes = {"treeFeat": [], "treeOper": []}
        self.feature_nodes = {}
        self.queue_helper = None
        self.dialog.AddDialogShownHandler(self.shown)
        self.dialog.AddFilterHandler(self.filter)
        self.syncing = False

    def initialize(self):
        try:
            self.bind()
            self.show("group1", "零件 / 特征")
            self.show("group2", "加工工序")
            self.show("buttonManualSelectFeat", "刷新分析与计划")
            self.show("labelInfo", "检查计划后，应用 / 确定均生成刀路；取消不生成，零件需另行保存。")
            self.show("label3", "应用 / 确定：立即计算；其他生成方式未接入。")
            templates = self.show('enumOperTemplName', '工序模板')
            templates.SetEnumMembers([AUTO_MODE,FRAME_MODE,'模圣原始模板 / 独立流程', 'NX 标准模板 / 独立流程', '原始型腔开放 + D8C / 参数手动', '原始型腔开放 + D8C / 开粗工艺'])
            templates.ValueAsString = AUTO_MODE if self.c.automatic else ('模圣原始模板 / 独立流程' if self.c.template_profile == 'ms_frame_v1' else 'NX 标准模板 / 独立流程')
            self.initialize_advanced()
            self.automatic_controls()
            generation = self.show('enumGenerateType', '生成方式')
            generation.SetEnumMembers(list(GENERATE_MODES))
            # Official NX2412 BlockStyler_Enumeration.hxx: per-member sensitivity.
            generation.SetEnumSensitivity([1, 0, 0])
            generation.ValueAsString = GENERATE_MODES[0]
            self.show("buttonOperAll", "清空所选特征待生成工序", False)
            self.layout()
            for key in self.nodes:
                self.show(key)
                self.tree_layout(key)
        except Exception as exc:
            self.report(exc)

    def shown(self):
        if self.error:
            return
        try:
            self.syncing=True
            self.phase = 'dialog_shown:tree_columns'
            # NX restores dialog memory after Initialize; keep visible mode and
            # the current plan aligned instead of accepting a remembered label.
            self.blocks['enumOperTemplName'].ValueAsString = (
                FRAME_MODE if self.c.frame_strategy_profile else AUTO_MODE if self.c.automatic else
                '原始型腔开放 + D8C / 开粗工艺' if self.c.strategy_profile == xc_ms_strategy.PROCESS_PROFILE_ID else
                '原始型腔开放 + D8C / 参数手动' if self.c.strategy_profile else
                '模圣原始模板 / 独立流程' if self.c.template_profile == 'ms_frame_v1' else
                'NX 标准模板 / 独立流程')
            self.blocks['enumGenerateType'].ValueAsString = GENERATE_MODES[0]
            self.blocks['enumGenerateType'].SetEnumSensitivity([1, 0, 0])
            self.automatic_controls()
            self.advanced_controls(restore=True)
            self.layout()
            # NX TreeListDemo.py creates columns only after native tree construction.
            for key in self.nodes:
                tree = self.blocks[key]
                tree.InsertColumn(0, "特征" if key == "treeFeat" else "工序", 190)
                tree.InsertColumn(1, "范围 / 结果", 540)
                policies = self.c.nx.BlockStyler.Tree.ColumnResizePolicy
                tree.SetColumnResizePolicy(0, policies.ConstantWidth)
                tree.SetColumnResizePolicy(1, policies.ResizeWithTree)
                tree.SetToolTipTextHandler(self.tree_tooltip)
            self.blocks['treeFeat'].SetOnSelectHandler(self.feature_selected)
            self.populate(self.c.plan)
            self.initialized = True
        except Exception as exc:
            self.report(exc)
        finally:
            self.syncing=False

    def row(self, key, title, detail):
        tree = self.blocks[key]
        node = tree.CreateNode(str(title))
        tree.InsertNode(node, self.c.nx.BlockStyler.Node.Null, self.c.nx.BlockStyler.Node.Null,
                        self.c.nx.BlockStyler.Tree.NodeInsertOption.Last)
        node.SetColumnDisplayText(1, str(detail))
        self.nodes[key].append(node)
        return node

    def feature_selected(self, tree, node, column_id, selected):
        # Never dereference the event's node: deletion may emit a stale callback.
        if not self.busy and not self.syncing:
            try: self.refresh_queue_control()
            except Exception as exc:
                self.blocks['buttonOperAll'].Enable = False
                self.report(exc)

    def selected_queue_feature(self):
        if self.c.plan is None or self.c.frame_strategy_profile != FRAME_PROFILE or self.c.executed:
            return None
        selected = self.blocks['treeFeat'].GetSelectedNodes()
        if len(selected) != 1: return None
        # Node inherits NXOpen.TaggedObject. Bind to this live render, not text/alias.
        feature_id = self.feature_nodes.get(int(selected[0].Tag))
        eligible = [f['feature_id'] for f in self.c.plan.get('queue_edit_base', {}).get('features', [])
                    if f.get('source_row_ids')]
        return feature_id if feature_id in eligible else None

    def refresh_queue_control(self):
        button = self.blocks['buttonOperAll']
        button.Enable = False
        button.BalloonTooltipText = '仅显式原框源流程、单选有待生成源行的特征；不支持组传播，不删除已有 CAM。'
        if self.busy or self.c.executed or self.c.plan is None or self.c.frame_strategy_profile != FRAME_PROFILE:
            return
        if self.queue_helper is None:
            try:
                core = self.c.api._local_module('complex_cam')
                if getattr(core, 'QUEUE_EDIT_UI_CONTRACT', None) != QUEUE_EDIT_CONTRACT:
                    button.BalloonTooltipText = '当前核心尚未接入待生成队列清空；不能只清除界面树。'
                    return
                self.queue_helper = self.c.api._local_module('xc_queue_edit')
            except (ImportError, AttributeError) as exc:
                button.BalloonTooltipText = '待生成队列后端未就绪：' + str(exc)
                return
        button.Enable = self.selected_queue_feature() is not None

    def clear_pending(self):
        try:
            if self.busy or self.c.executed: return 1
            self.refresh_queue_control()
            feature_id = self.selected_queue_feature()
            if not self.blocks['buttonOperAll'].Enable or feature_id is None:
                raise ValueError('请单选原框源流程中有待生成工序的特征；普通自动流程、组和多选尚不支持清空')
            self.c.queue_edit = self.queue_helper.make_request(self.c.plan, feature_id)
            # Rebuild the real pending queue with core validation. Keep history on
            # failure; no UI-only deletion and no silent restore of cleared rows.
            return self.replan(read_options=True)
        except Exception as exc:
            self.report(exc)
            return 1

    def automatic_controls(self):
        controls = [
                (PLAN_AUTO_BLOCKS[0], '自动粗加工刀型', ROUGH_FAMILIES, self.c.automatic_rough_family),
                (PLAN_AUTO_BLOCKS[1], '自动孔加工方法', HOLE_METHODS, self.c.automatic_hole_method),
                (PLAN_AUTO_BLOCKS[2], '孔工艺来源', HOLE_PROFILES, self.c.hole_strategy_profile)]
        if self.c.frame_strategy_profile:
            options = self.c.frame_options(getattr(self, 'display_names', None))
            controls[:2] = [(PLAN_AUTO_BLOCKS[i], label, options[role], self.c.frame_choices[role])
                            for i, (role, label) in enumerate((('strategy', '原框源 CSV（显式）'), ('tool_library', '原主刀库（显式）')))]
        previous = self.syncing
        self.syncing = True
        try:
            self._automatic_controls(controls)
        finally:
            self.syncing = previous

    def _automatic_controls(self, controls):
        for key, label, choices, value in controls:
            block = self.blocks[key]
            block.Show = self.c.automatic
            block.Enable = self.c.automatic and not self.c.executed
            block.Label = label
            _set_choices(block, choices, value)
        self.advanced_controls()
        self.process_controls()
        if 'label3' in self.blocks:
            hint = self.blocks['label3']
            hint.Label = ('原框：按源行排队；范围要求见悬停提示。' if self.c.frame_strategy_profile else
                          '应用 / 确定：立即计算；其他生成方式未接入。')
            hint.BalloonTooltipText = (
                '原框模式按匹配源行组成整队列，粗 / 精开关不筛源行；需无孔加工、无原孔来源、无保护且顶余量 0。' if self.c.frame_strategy_profile else
                '应用 / 确定均立即计算；并行计算 / 不计算尚未接入。清空仅支持原框单特征，不删除已有 CAM。')

    def populate(self, receipt):
        previous = self.syncing
        self.syncing = True
        self.feature_nodes.clear()
        self.blocks['buttonOperAll'].Enable = False
        try:
            self._populate(receipt or {})
        finally:
            self.syncing = previous

    def _populate(self, receipt):
        # An embedding workbench may supply display-only translators. Leave
        # original IDs and source fields intact for matching and queue edits.
        names_ui = getattr(self, 'display_names', None)
        as_template = names_ui.template if names_ui else str
        as_resource = getattr(names_ui, 'resource', lambda name, digest: as_template(name))
        as_subtype = names_ui.subtype if names_ui else str
        as_title = names_ui.stage_title if names_ui else lambda step: step['title']
        for key, nodes in self.nodes.items():
            for node in nodes:
                self.blocks[key].DeleteNode(node)
            nodes.clear()
        if receipt.get('status') == 'awaiting_frame_source':
            text = '请选择原框 CSV 和原主刀库；旧计划已失效，当前不能生成。'
            self.row('treeOper', '原框来源待选择', text)
            self.blocks['labelInfo'].Label = text
            return
        for feature in receipt.get('queue_edit_base', {}).get('features', []):
            node = self.row('treeFeat', '待生成 / ' + feature['feature_id'],
                            '原框源行 %s；单选本行可清空该特征完整待生成队列' % len(feature.get('source_row_ids', [])))
            self.feature_nodes[int(node.Tag)] = feature['feature_id']
        a = receipt.get("analysis", {})
        self.row("treeFeat", a.get("part_name", "当前工件"), "实体 %s · mm · 主方向 +Z" % a.get("body_tag", "?"))
        self.row("treeFeat", "实体尺寸", " × ".join("%.3f" % v for v in a.get("size", [])))
        supports = {}
        display = (receipt.get('xc_display') or {}) if names_ui else {}
        provisional = {}
        preview = None
        # After Apply these objects already occupy their names. Only the
        # committed naming receipt may identify them, even after a partial run.
        planning = (names_ui and not display and not receipt.get('xc_display_error')
                    and not getattr(self.c, 'executed', False))
        if planning and (receipt.get('operations') or receipt.get('process_lookup')):
            import WorkbenchStations as stations
            try:
                proposed = receipt.get('operations') or []
                chains = any(op.get('kind') == 'hole_entry_sequence' for op in proposed)
                preview = stations.PreviewNames(getattr(self.c, 'part', None), chains=chains)
                provisional = preview.legacy_operations(proposed)
            except Exception as exc:
                preview = None
                self.row('treeOper', '装夹名称待核', '无法核对程序树或工序标识。' + str(exc))
        if receipt.get('process_lookup'):
            import xc_nx_bore_groups as directional
            import WorkbenchAccess as access
            if preview:
                for plate,axis,features in access.rows_for(receipt['process_lookup']):
                    ordinal = supports.setdefault(plate, len(supports) + 1)
                    text = access.axis_label(axis) + (' · 转位，沿用支承' if axis != plate else ' · 模拟支承')
                    self.row('treeOper', preview.station(ordinal, plate), text + ' · %d 项' % len(features))
            for title,detail in access.preview(receipt['process_lookup']):
                self.row('treeFeat',title,detail)
            for title,detail in directional.summary(receipt['process_lookup']):
                self.row('treeFeat',title,detail)
        try:
            chain_sections = _chain_sections(receipt, display) if display or preview else {}
            if preview and chain_sections:
                chain_sections = preview.chain_sections(chain_sections, provisional)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            # A display error must not turn an already committed generation
            # into a prompt to retry, or associate new rows with stale names.
            self.row('treeOper', '孔工艺链归属待核', '请核对程序树及原始回执。' + str(exc))
            chain_sections, display = {}, {}
        if display.get('program'):
            self.row('treeOper', display['program']['label'], '已生成 · 仅仿真复核')
        for group in display.get('stations', []):
            self.row('treeOper', group['label'], '已生成 · %d 道 · 仅仿真复核' % len(group['operations']))
        if preview and not supports and (receipt.get('operations') or
                any(item.get('stages') for item in (receipt.get('process_lookup') or {}).get('items', []))):
            # A +Z tool axis does not establish the physical support direction.
            try:
                station = preview.station(1)
            except Exception as exc:
                self.row('treeOper', '装夹名称待核', '无法核对现有名称，请检查程序树。' + str(exc))
            else:
                self.row('treeOper', station, '装夹预览 · 未记录支承方向，请核对加工基准')
        if receipt.get('face_review'):
            import WorkbenchFaceReview
            for title,detail in WorkbenchFaceReview.summary(receipt['face_review']):
                self.row('treeFeat',title,detail)
        kind_labels=dict(closed_pocket='封闭型腔',open_pocket='开放型腔',blind_bore_floor='盲孔底',
            circular_boss_top='圆柱凸台顶',platform_with_islands='含凸台平台',horizontal_region='水平区域',
            boss_or_top_plane='凸台 / 顶面',curved_surface_region='曲面区域')
        names={'rounded_rectangular_pocket':'圆角型腔','capsule_slot':'腰型槽','through_slot':'通槽',
               'through_capsule_slot':'通腰槽','single_island_floor':'单岛型腔','exterior':'外形','surface':'曲面','face_selector':'选面',
               'blind_bore':'盲孔','through_bore':'通孔','multi_island_floor':'多岛型腔',
               'partial_round_channel':'局部圆底槽','side_through_notch':'侧面贯穿缺口',
               'corner_through_notch':'角部贯穿缺口','radial_blind_bore':'侧向盲孔','step_region':'台阶区域',
               'filleted_open_slot':'底部带圆角的开放槽','closed_profile_pocket':'异形盲槽',
               'inclined_wall_slot':'斜壁槽','channel_end_wall':'曲面槽端壁',
               'open_slot_region':'开放槽','open_notch':'开放缺口','through_profile':'异形贯穿轮廓',
               'through_notch':'贯穿缺口','through_open_slot':'开放通槽','tapered_blind_bore':'锥形盲孔',
               'tapered_through_bore':'锥形通孔','filleted_slot':'槽底带圆角的直槽','planar_region':'局部平面',
               'top_region':'顶面','round_boss':'圆柱凸台','internal_radial_groove':'内径沟槽',
               'round_bottom_channel':'圆底槽','t_slot':'T 型槽','right_angle_v_slot':'90° V 形槽','v_slot':'V 形槽',
               'dovetail_slot':'燕尾槽','inverted_dovetail_slot':'倒燕尾槽','profile_slot_conflict':'槽截面冲突',
               'curved_through_slot':'弧形通腰槽','curved_blind_slot':'弧形盲腰槽','annular_groove':'环形槽','cone_bottom_bore':'锥底盲孔','countersunk_through_bore':'锥口通孔',
               'reverse_stepped_bore':'反面台肩孔','stepped_blind_bore':'多段盲孔','stepped_through_bore':'多段通孔'}
        states={'dimension_candidate':'尺寸候选，工艺待核对','unknown':'条件待核实','fallback_required':'无原表命中','no_match':'未命中',
                'unsupported':'已识别，工艺待适配','ambiguous':'匹配冲突','matched':'已匹配','selected':'已选表'}
        coverage=receipt.get('feature_coverage',{})
        by_key={i['feature_id']:i for i in coverage.get('items',[])}
        status=coverage.get('geometry_review',{})
        evidence={r['feature_id']:r for r in status.get('details',[])}
        lookup=receipt.get('process_lookup',{})
        processes={x['feature_id']:x for x in lookup.get('items',[])}
        if lookup:
            inv=lookup['inventory']
            summary=' · '.join('%s %d'%(n,lookup['counts'][n]) for n in ('P1','P2','P3','P4','P5'))
            self.row('treeFeat','五级自动匹配',summary)
            self.row('treeFeat','已检索 %d 份表'%inv['files'],'去重 %d 份 · 读取异常 %d 份 · 参考面 %d'%(inv['unique'],len(inv['skipped']),lookup['counts']['REF']))
            self.row('treeFeat','优先级','P1 选表专用 / P2 选表通用 / P3 跨库 / P4 XC 工艺 / P5 建议')
            self.row('treeOper','工艺候选 · 未生成','刀具仅核名义尺寸，装夹及刀路需另行验证')
            if lookup.get('transitions'):
                self.row('treeFeat','附属过渡面 %d 个'%len(lookup['transitions']),'单独列出，不重复计入主特征')
        if status:
            self.row('treeFeat','几何识别 · 独立于工艺','已分类 %d / %d 条 · 未归属 %d 面 · 其他方向 %d 面'%(
                status['classified_records'],status['physical_records'],len(status['remaining_faces']),len(status['other_setup_faces'])))
            if status['gaps_detected']:
                self.row('treeFeat','识别待复核','未归类 %s · 面组 %d · 斜向查询失败 %d'%(
                    str(status['unresolved_ids']),status['unresolved_groups'],status['inclined_failures']))
            if status['selector_ids']:
                self.row('treeFeat','空选面条件 · 不计特征',' / '.join(status['selector_ids']))
            # Show final per-instance results before raw recognition evidence.
            # Never label the roughing width or a preliminary hole as the final feature.
            for item in receipt.get('template_matches',[]):
                key=item['feature_id']
                if key in status['selector_ids']:continue
                info=evidence.get(key,{})
                kind=item['kind']
                title=info.get('label') or names.get(kind,kind_labels.get(kind,kind))
                d=item.get('descriptor',{})
                dims=info.get('dimensions',d)
                if kind=='circular_boss_top' and d.get('boss_height_mm',0)>0:
                    dims={'diameter_mm':d['width_mm'],'height_mm':d['boss_height_mm']}
                values=[]
                if d.get('axial_segments'):
                    diameters=[seg.get('diameter') for seg in d['axial_segments']]
                    if all(isinstance(q,(int,float)) for q in diameters):
                        values.append('直径 '+' / '.join('%g'%q for q in diameters))
                for k,label in [('diameter_mm','直径'),('length_mm','长'),('width_mm','宽'),('height_mm','高'),
                                ('depth_mm','轴长' if 'nx_envelope_mm' in dims else '深'),
                                ('opening_mm','开口'),('inset_mm','内伸'),('radius_mm','半径')]:
                    if k=='diameter_mm' and values:continue
                    if isinstance(dims.get(k),(int,float)):values.append(label+' %g'%dims[k])
                if d.get('native_basis')=='nx_directional_bore':
                    entry=processes.get(key,{}).get('indexing',{}).get('entry_mm',d['entry_center_mm'])
                    values.append('入口 ('+', '.join('%g'%x for x in entry)+')')
                    if 'second_diameter_mm' in d:values.append('第二段直径 %g'%d['second_diameter_mm'])
                state=states.get(item['status'],item['status'])
                if key in status['unresolved_ids']:
                    title='待核实 · '+title
                    if item['status']=='unsupported':state='工艺待适配'
                faces=info.get('face_tags',item['face_tags'])
                process=processes.get(key)
                if process:
                    state=process['level']+' · '+process['name']
                    if process['level']!='REF':
                        src=process['source'] or {}
                        source=as_resource(Path(src['path']).stem,src.get('sha256')) if src else ('几何已核对' if d.get('native_basis') in
                                ('nx_directional_bore','uf_exterior_incline') else '缺少匹配依据')
                        if src.get('line'):source+=' L'+str(src['line'])
                        self.row('treeOper',process['level']+' '+title+' · '+key,source+' · '+process['name'])
                        if process.get('suggestions'):
                            self.row('treeOper','换向与装夹复核' if d.get('native_basis') in
                                     ('nx_directional_bore','uf_exterior_incline') else '默认建议 · 未选模板',
                                     ' → '.join(process['suggestions']))
                        if process.get('alternatives'):
                            self.row('treeOper','跨库尺寸初筛 · 未套用',' / '.join(as_resource(x['table'],x.get('sha256'))+' L'+str(x['line']) for x in process['alternatives'][:3]))
                        for step in process['stages']:
                            self.row('treeOper',as_title(step),as_resource(step['template'],step.get('native_sha256'))+' / '+as_subtype(step['subtype'])+' · '+(step.get('tool') or ('按下列候选自动选刀' if process.get('tool_candidates') else '刀具未绑定')))
                        if process.get('tool_class'):
                            family=names_ui.tool_type(process['tool_class']) if names_ui else process['tool_class']
                            self.row('treeOper','主要刀具 · '+family,' / '.join(process['tool_candidates']) or '无已核尺寸候选')
                        if process['limits']:self.row('treeOper','适用条件',' · '.join(process['limits']))
                self.row('treeFeat',title+' · '+key,(' · '.join(values)+' mm · ' if values else '')+
                         '%d 面 · %s'%(len(faces),state))
        else:
            self.row("treeFeat", "水平面 / 圆柱孔", "%s / %s" % (len(a.get("horizontal_face_tags", [])), len(a.get("holes", []))))
            for hole in a.get("holes", []):
                self.row("treeFeat", "孔特征", "%s；面 %s" % (hole.get("kind", hole.get("type", "圆柱孔")), hole.get("face_tags", [])))
            for f in receipt.get('automatic_features',{}).get('features',[]):
                self.row('treeFeat',kind_labels.get(f['kind'],f['kind']),
                    '宽 %s；深 %s mm；面 %s'%(_display_number(f.get('width_mm')),_display_number(f.get('depth_mm')),f.get('seed_face_tags',[])))
                if f.get('unresolved'):
                    self.row('treeFeat', '识别限制 / ' + f.get('id',''), '；'.join(map(str,f['unresolved'])))
        if self.c.automatic:
            self.row('treeFeat', '自动选择范围', ROUGH_FAMILIES[self.c.automatic_rough_family] + '；' + HOLE_METHODS[self.c.automatic_hole_method])
            self.row('treeFeat', '孔工艺来源', HOLE_PROFILES[self.c.hole_strategy_profile])
        for title, detail in xc_process_selection_ui.sequence_rows(receipt):
            self.row('treeFeat', title, detail)
        for title, detail in xc_process_selection_ui.contract_rows(receipt.get('ui_process_config'), 'UI 已确认文件'):
            self.row('treeFeat', title, detail)
        protection=receipt.get('face_protection') or {}
        request=(receipt.get('ui_config') or receipt.get('config') or {}).get('face_policy')
        if request:
            self.row('treeFeat','显式面规则',json.dumps(request['selectors'],ensure_ascii=False,allow_nan=False))
            self.row('treeFeat','保护余量 / 公差','%s / %s mm；单 +Z 矩形 / 全部 rough'%(
                _display_number(request.get('check_stock_mm')),_display_number(request.get('tolerance_mm'))))
        if protection:
            self.row('treeFeat','保护面 / fresh scope','面 %s；part %s；body %s；SHA %s'%(
                protection['policy']['protected_face_tags'],protection['scope']['part_tag'],
                protection['scope']['body_tag'],protection['scope']['sha256']))
            final=receipt.get('protection_verification') or {}
            passed=receipt.get('ok') is True and final.get('status')=='all_final_exports_qualified_bounded_scope'
            self.row('treeOper','最终面保护门','本次逐工序回读 / CLSF 扫掠已通过；仅限定范围' if passed else
                '尚未最终通过；CheckStock 回读不等于最终扫掠通过；失败整批撤销')
        if 'nx_feature_recognition' in receipt:
            native=receipt['nx_feature_recognition']
            requested={t for mode in native.get('modes',[]) for t in mode.get('requested',[])}
            self.row('treeFeat','NX 原生识别','注册 %d 种，正面请求 %d 种，合并 %d 组，%s' % (
                len(native['types']),len(requested),len(native['features']),native['status']))
            registry={tuple(g['face_tags']):g for g in native.get('regions',[]) if g['axis']=='+Z'}
            inventory=native.get('face_inventory')
            if inventory:
                self.row('treeFeat','逐面复核','补充 %d 项 · 仅平面 %d 面 · 其他方向 %d 面 · 待查 %d 面'%(
                    len(inventory['supplement_ids']),len(inventory['planar_only']),len(inventory['other_direction_only']),len(inventory['unexplained'])))
                if inventory['unexplained']:self.row('treeFeat','未解释的实体面',str(inventory['unexplained']))
            if registry:
                self.row('treeFeat','当前装夹 +Z · 按面去重','精确 %d · 归入已有实例 %d · 组合 %d · 待核对 %d'%(
                    sum(g['link']=='exact' for g in registry.values()),sum(g['link']=='contained' for g in registry.values()),
                    sum(g['link']=='composite' for g in registry.values()),sum(g['link'] in ('unassigned','conflict') for g in registry.values())))
                openings=[set(i['face_tags']) for i in receipt.get('face_review',{}).get('open_profiles',[])]
                for g in registry.values():
                    if g['face_tags'] and any(set(g['face_tags'])<=tags for tags in openings):
                        self.row('treeFeat','开口圆弧 · 轮廓待匹配','NX 原始建议 '+' / '.join(g['types'])+' · 已排除钻孔 · 面 '+str(g['face_tags']))
                        continue
                    link={'exact':'同面','contained':'从属','composite':'分属多项','conflict':'冲突','unassigned':'未归属'}.get(g['link'],'复核')
                    self.row('treeFeat',link+' · '+(' / '.join(g['feature_ids']) or '待核对'),
                             ' / '.join(g['types'])+' · 面 '+str(g['face_tags']))
                    values=g.get('native_values',{})
                    data=['%s=%g'%(k,v) for k,v in values.items() if k.split('_')[0] in ('DEPTH','LENGTH','WIDTH','RADIUS','DIAMETER','ANGLE') and isinstance(v,(int,float))]
                    if data:self.row('treeFeat','NX 原生参数 · '+g['types'][0],' · '.join(data))
            for group in native['features']:
                if tuple(group['face_tags']) in registry:continue
                desc=' / '.join(dict.fromkeys(o['type'] for o in group['observations']))
                self.row('treeFeat','NX · '+group.get('feature_id','待核对'),desc+' · 面 '+str(group['face_tags']))
            main={tuple(group['face_tags']) for group in native['features']}
            for direction,probe in native.get('other_directions',{}).items():
                extra=[g for g in probe['features'] if tuple(g['face_tags']) not in main]
                self.row('treeFeat','NX '+direction+' · 仅核对','返回 %d 组，另有 %d 组与 +Z 面集不同。%s' %
                         (len(probe['features']),len(extra),'需检查识别状态' if probe['status']!='ok' else '未自动排入当前装夹'))
                for group in extra:
                    desc=' / '.join(dict.fromkeys(o['type'] for o in group['observations']))
                    self.row('treeFeat',direction+' · 其他面集',desc+' · 面 '+str(group['face_tags']))
            for query in native.get('additional_queries',[]):
                if query['status']!='ok':
                    self.row('treeFeat','分组复查待核实',query['axis']+' '+query['group'])
            for region in native.get('regions',[]):
                if region.get('turning_section'):
                    cut=region['turning_section']
                    label={'od_groove':'外径槽','id_groove':'内径槽','face_groove':'端面槽'}[cut['kind']]
                    self.row('treeFeat',region['axis']+' · '+label,'内径 %g · 外径 %g · 槽宽 %g · 深 %g mm · 单独装夹复核'%(
                             cut['inner_diameter_mm'],cut['outer_diameter_mm'],cut['width_mm'],cut['depth_mm']))
                if region['axis']=='+Z' or not any(s!='all' for s in region['sources']):continue
                self.row('treeFeat','同面复查 '+region['axis']+' · 不重复排工序',
                    ' / '.join(region['types'])+' · 面 '+str(region['face_tags']))
            for model in native.get('model_supplement',[]):
                source={'symbolic_thread':'符号螺纹','feature_faces':'建模历史'}.get(model['status'],'未核实')
                self.row('treeFeat','模型补查 · '+model['name'],source+' · 面 '+str(model['face_tags'])+' · 不另排工序')
            for thread in native.get('threads',[]):
                if 'face_tag' in thread:
                    tag=thread['face_tag']
                    external=any(t['reason']=='external_thread' and tag in t['thread_faces']
                                 for t in receipt.get('feature_coverage',{}).get('items',[]))
                    if external:
                        self.row('treeFeat','NX 外螺纹面 '+str(tag),'大径 %g，螺距 %g，牙深 %g mm，%s' %
                            (thread['major_mm'],thread['pitch_mm'],thread['thread_depth_mm'],thread['hand']))
                    else:
                        self.row('treeFeat','NX 螺纹面 '+str(thread['face_tag']),'大径 %g，螺距 %g，牙深 %g，底孔 %g mm，%s' %
                            (thread['major_mm'],thread['pitch_mm'],thread['thread_depth_mm'],thread['pilot_mm'],thread['hand']))
            for run in native['modes']:
                if run['status'] not in ('ok','no_types'):
                    self.row('treeFeat','NX 待核对 '+run['mode'],run.get('error','返回面不属于目标体'))
        if 'template_matches' in receipt:
            inv=receipt['template_inventory']
            if lookup:self.row('treeOper','所选原表明细','以下为原始检索记录，供对照')
            self.row('treeFeat','原模板匹配','候选 %d 行，NX 操作同名 %d 行，刀库唯一同名 %d 行' %
                     (inv['row_count'],inv['verified_subtypes'],inv['named_tools']))
            if 'rows_bound' in inv:
                self.row('treeFeat','逐行核对','外形或框槽已绑定 %d 行，已回读有效刀路 %d 行。参数及换刀需另核。'%
                         (inv['rows_bound'],inv['rows_with_path']))
            for batch in inv.get('frame_regions',[]):
                if len(batch['members'])>1:
                    self.row('treeOper','可合并预览 · '+as_subtype(batch['name']),'原表行 '+', '.join(str(m['line']) for m in batch['members'])+
                             ' · %d 个加工面 · 保留各自精加工'%len(batch['face_tags']))
            if receipt.get('template_evidence_error'):
                self.row('treeFeat','原行关联失败',receipt['template_evidence_error'])
            if coverage:
                self.row('treeFeat','STEP-NC · 分类参考','顶面 %d · 过渡面 %d · 不自动生成工序'%(
                    len(coverage['top_planar_faces']),len(coverage['transitions'])))
                if coverage['top_planar_faces']:
                    self.row('treeFeat','顶面 · planar_face',str(coverage['top_planar_faces']))
                for edge in lookup.get('transitions',[]):
                    self.row('treeOper',edge['level']+' '+edge['label']+' · 面 '+str(edge['face_tag']),
                             ' → '.join(as_title(q) for q in edge['stages'])+(' · 相交截短' if edge['trimmed'] else ''))
                for transition in coverage['transitions']:
                    label='45° 倒角 C' if transition['entity']=='chamfer' else ('内圆角 R' if transition['form']=='concave' else '外圆角 R')
                    self.row('treeFeat',label+'%g · 面 %s'%(transition['size_mm'],transition['face_tag']),
                        (('相交截短 · ' if transition['trimmed'] else '')+transition['entity']+' · '+
                         (' / '.join(transition['parent_ids']) or '独立过渡面')))
            for item in receipt['template_matches']:
                name=names.get(item['kind'],kind_labels.get(item['kind'],item['kind']))
                detail=evidence.get(item['feature_id'])
                if detail:name=detail['label']
                if item['feature_id'] in status.get('selector_ids',()):name='模板选面条件'
                if item.get('descriptor',{}).get('segments',0)>1:
                    name+=' · %d 段'%item['descriptor']['segments']
                self.row('treeFeat',name+' / '+item['feature_id'],'%s · %s · %s · %d 行' % (
                    states.get(item['status'],item['status']),
                    as_resource(Path(item['source']['path']).stem,item['source'].get('sha256')),
                    item['block'] or '—',len(item['rows'])))
                if (item.get('block') or '').startswith('XC补-'):
                    note='仅展示候选工序，未生成刀路'
                    if '仅粗' in item['block']:note='仅有粗加工候选，尖角和贯穿边界需单独处理'
                    elif '斜壁' in item['block']:note='斜壁几何候选，需复核原生选面，未代入缺少同名操作的工序'
                    elif item['role']=='hole':note='核对分段、累计深度和底孔选刀，不自动添加螺纹'
                    self.row('treeFeat','XC 增补预览',note)
                ref=by_key.get(item['feature_id'])
                if ref:
                    entity=ref['entity'] or ('非实体条件' if item['feature_id'] in status.get('selector_ids',()) else '分类待核实')
                    if ref['thread_faces']:entity+=' + thread'
                    self.row('treeFeat','标准候选 · '+entity,ref['note'])
                    checks=ref['segment_checks']
                    if checks:
                        self.row('treeFeat','逐段核表 · 候选块','同段数 %d · 孔径相符 %d · 深度可能相符 %d · 待核条件 %d'%(
                            len(checks['count_lines']),len(checks['diameter_lines']),len(checks['possible_depth_lines']),len(checks['conditional_lines'])))
                    port=ref['port_candidate']
                    if port and port['rows']:
                        self.row('treeFeat','通槽尺寸候选 · 仅预览','%s · 原表 %s 行 · 未绑定工序'%(
                            port['block'],' / '.join(str(x['line']) for x in port['rows'])))
                d=item.get('descriptor',{})
                if detail:
                    labels={'height_mm':'高','width_mm':'宽','length_mm':'长','opening_mm':'开口','inset_mm':'内伸',
                        'x_span_mm':'X 跨距','y_span_mm':'Y 跨距','diameter_mm':'直径','inner_diameter_mm':'内径',
                        'outer_diameter_mm':'外径','radius_mm':'半径','area_mm2':'面积','level_z_mm':'Z',
                        'depth_mm':'轴向长度' if 'nx_envelope_mm' in detail['dimensions'] else '深',
                        'nx_envelope_mm':'NX 包络深度','cylinder_length_mm':'直孔长',
                        'entry_chamfer_mm':'入口倒角','exit_chamfer_mm':'出口倒角'}
                    values=['%s %g %s'%(labels.get(k,k),v,'mm²' if k=='area_mm2' else 'mm') for k,v in detail['dimensions'].items() if type(v) in (int,float)]
                    self.row('treeFeat','几何依据 · 面 '+str(detail['face_tags']),detail['basis'])
                    if values:self.row('treeFeat','实测尺寸',' · '.join(values))
                if d.get('dimension_basis')=='ordered_outer_rectangle':
                    self.row('treeFeat','外轮廓实测','长 %g · 宽 %g · 深 %g mm'%(d['length_mm'],d['width_mm'],d['depth_mm']))
                if d.get('native_basis')=='nx_axis_and_end_planes':
                    self.row('treeFeat','方向 · 不自动换装夹',' / '.join('(%g, %g, %g)'%tuple(v) for v in d['observed_axes']))
                if d.get('native_basis')=='uf_trimmed_derivatives':
                    self.row('treeFeat','修剪域内采样','%d 点 · 坡度 %g° 至 %g° · 非全域极值'%(
                        d['sample_count'],d['sampled_slopes_deg'][0],d['sampled_slopes_deg'][1]))
                if d.get('ring_basis'):
                    self.row('treeFeat','同心环槽 · 保留中心','内径 %g · 外径 %g · 宽 %g · 深 %g mm · 胶圈用途待确认'%(
                        d['inner_diameter_mm'],d['outer_diameter_mm'],d['width_mm'],d['depth_mm']))
                if item['kind']=='circular_boss_top' and d.get('boss_height_mm',0)>0:
                    self.row('treeFeat','凸台实测','直径 %g · 高 %g mm'%(d['width_mm'],d['boss_height_mm']))
                elif d.get('native_basis') and not detail:
                    dims=[label+' %g'%d[key] for key,label in [('opening_mm','开口'),('diameter_mm','直径'),('length_mm','长'),('width_mm','宽'),('depth_mm','深'),
                          ('entry_diameter_mm','入口直径'),('exit_diameter_mm','末端直径'),('bottom_radius_mm','底部半径')] if key in d]
                    self.row('treeFeat','拓扑补查 · 仅预览' if d['native_basis']=='residual_native_topology' else '实体复核 · 仅预览',(' · '.join(dims)+' mm' if dims else (' / '.join(d['native_types']) or '面 '+str(item['face_tags'])))+' · 需核对专用工艺')
                if d.get('profile_types'):
                    self.row('treeFeat','截面复核',' / '.join(d['profile_types'])+' · Z 向跨度 %g mm · 不自动套用普通槽模板'%d['profile_span_z_mm'])
                    for excluded in d['excluded_floor_matches']:
                        self.row('treeFeat','已排除局部槽底',str(excluded['block'] or excluded['feature_id'])+' · 原表行 '+str(excluded['lines']))
                if d.get('bottom_transition')=='sharp':
                    self.row('treeFeat','槽底交线复核','平底面与 4 个竖直圆柱面直接相接，未见过渡圆角')
                if d.get('center_radius_mm'):
                    self.row('treeFeat','弧形腰槽尺寸','槽宽 %g · 中心半径 %g · 深度 %g mm'%(d['width_mm'],d['center_radius_mm'],d['depth_mm']))
                if item.get('thread_coverage'):
                    self.row('treeFeat','螺纹工艺待核对','仅含底孔工艺，未包含攻丝' if item['thread_coverage']=='pilot_only' else '缺少原生螺纹证据')
                for alt in item.get('dimension_options',[]):
                    self.row('treeFeat','分段筛选 '+item['feature_id'],alt['name']+' · '+('分段及累计深度均符合' if alt['depth_and_selectors_resolved'] else '深度或附加条件待确认'))
                for r in item['rows']:
                    if r.get('segment_face_tag'):
                        self.row('treeOper','原表 %d 行 · 第 %s 段'%(r['line'],r['hole_segment']),'孔壁面 '+str(r['segment_face_tag'])+' · 待核对')
                    tool_state={'named':'同名','rule':'规则待选','missing':'缺刀','ambiguous':'刀名重复'}[r['tool_status']]
                    for op in r.get('operations',[]):
                        caption=names_ui.stage_title(r)+' · ' if names_ui else ''
                        self.row('treeOper',('已生成 ' if op['native_path'] else '计划绑定 ')+caption+op['name'],
                                 '源行 %d · 模板刀 %s · 实际刀 %s · %s' % (r['line'],r['tool'],op['actual_tool'],
                                 '过切通过' if op['gouge_passed'] else '原生检查待核对'))
                    self.row('treeOper','候选 '+item['feature_id']+' / '+str(r['line'])+' '+(names_ui.stage_title(r) if names_ui else r['name']),
                             '%s / %s · %s (%s)%s'%(as_resource(r['template'],r.get('native_sha256')),as_subtype(r['subtype']),r['tool'],tool_state,
                             '' if r['nx_subtype_verified'] else ' · 缺 NX 原操作'))
        for feature_id, matched in receipt.get('original_hole_matches', {}).items():
            self.row('treeFeat', '原孔匹配 / ' + str(feature_id), '%s；匹配源行 %s（不表示全部执行）' %
                     (matched.get('status', '未知'), len(matched.get('rows', []))))
        for title, detail in frame_source_rows(receipt, names_ui):
            self.row('treeOper', title, detail)
        display_by_id = {}
        for op in receipt.get("operations", []):
            if op.get('name') in chain_sections:
                self.row('treeOper', *chain_sections[op['name']])
            template = op.get('template') or ''
            family, cycle = ((template.get('type','未知'), template.get('subtype','未知'))
                             if isinstance(template,dict) else (template,op.get('subtype','HOLE_MILLING')))
            native_digest = template.get('native_sha256') if isinstance(template,dict) else op.get('native_sha256')
            native_template = as_resource(family,native_digest)
            route = native_template + ' / ' + as_subtype(cycle)
            title = op.get("name", op.get("kind", "工序"))
            if names_ui:
                if not isinstance(template,dict) and not op.get('subtype'):
                    cycle = op.get('kind') or '未知'
                    route = native_template + ' / ' + as_subtype(cycle)
                confirmed = display.get('labels', {}).get(op.get('name')) or provisional.get(op.get('name'))
                if op.get('kind') == 'hole_entry_sequence':
                    # Source 11 and 17 both use SPOT_DRILLING. The NX builder
                    # identifies the implementation, not the intended process.
                    role = confirmed or names_ui.operation(op.get('name'), op, {})
                    spec = op.get('entry_template') or {}
                    manifest = spec.get('manifest') or {}
                    modern = (manifest.get('modern') or {}).get('sha256') or native_digest
                    route = 'NX 模板 ' + as_resource(family, modern) + ' / ' + str(cycle)
                    if spec.get('source_template') and spec.get('source_subtype'):
                        source = (manifest.get('source_hole') or {}).get('sha256')
                        route += ' · 原工艺 ' + as_resource(spec['source_template'], source) + ' / ' + as_subtype(spec['source_subtype'])
                else:
                    role = confirmed or names_ui.stage_title({'title':op.get('title'),'subtype':cycle})
                route += ' · ' + str(title)
                title = role if confirmed else '名称待核 · ' + role
                if op.get('name'):
                    display_by_id[op['name']] = title + ' · ' + op['name']
            self.row("treeOper", title, route)
            if op.get('kind') == 'hole_entry_sequence':
                self.row('treeOper', '原孔整链步骤', 'sequence=%s；entry_index=%s；源行/实际工具及原生整链门见回执；不等同单钻循环' % (
                    op.get('hole_sequence_id', '未知'), op.get('entry_index', '未知')))
            for title, detail in operation_detail_rows(op, names_ui):
                self.row('treeOper', title, detail)
            if op.get('protection_committed'):
                self.row('treeOper','保护 CheckStock 回读','已取得本工序提交回读；最终扫掠门独立验证')
            if op.get('protection_final'):
                proof=op['protection_final']
                self.row('treeOper','保护最终导出',str(proof.get('status','未知'))+'；native '+str(proof.get('native_name','未知')))
            strategy = op.get('process_strategy', {})
            if strategy.get('tool_process'):
                v = strategy['values']
                self.row('treeOper', 'D8C 开粗工艺', 'S %.0f rpm；F %.0f mm/min' % (v['spindle_rpm'], v['cut_feed']))
                self.row('treeOper', '开粗切削参数', '切深 %g；步距 %g；余量 %g mm' % (v['depth_per_cut'], v['stepover'], v['finish_allowance']))
            if op.get('template_reuse_exception'):
                self.row('treeOper', '台阶孔采用已验证 NX 模板', '原模板的深度解释不匹配；保留逐阶段生成与清根检查')
        for item in receipt.get("unsupported", []):
            self.row("treeOper", "未覆盖 / " + str(item.get("kind", item.get("code", "特征"))), item.get("reason", item.get("code", "")))
        for item in receipt.get("floor_coverage", []):
            self.row("treeOper", "肩面复用本轮孔底清根", item.get("covered_by", ""))
        for item in receipt.get("native_verification", {}).get("operations", []):
            self.row("treeOper", display_by_id.get(item.get("name"),item.get("name", "生成结果")), "cut %s mm；过切 %s；检查%s" %
                     (_display_number(item.get("cutting_length_mm")), item.get("gouge_count", "?"),
                      '通过' if item.get('gouge_check_passed') is True else '未确认通过'))
        status = receipt.get('status', '计划')
        status = {'planned':'计划就绪', 'generated':'刀路已生成',
                  'generated_review_required':'刀路已生成；原生检查有警告，待复核',
                  'unsupported_source_frame':'原框源流程被阻断：可审查候选，不能生成',
                  'empty_queue':'待生成队列已清空；未创建或删除已有 CAM，非加工完成',
                  'planned_with_unsupported':'计划包含未支持特征',
                  'partial_unsupported':'已生成支持工序；仍有未支持特征'}.get(status,status)
        self.blocks["labelInfo"].Label = "%s；工序 %s；未覆盖 %s。仅当前支持范围，非全件 / 生产验收。" % (
            status, len(receipt.get("operations", [])), len(receipt.get("unsupported", [])))
        if receipt.get('status')=='template_review':
            self.blocks["labelInfo"].Label=('五级匹配预览 · '+summary+' · 未生成刀路' if lookup else
                                            '仅匹配预览，未生成。'+receipt['errors'][0]['message']+'。请核对原表行和刀具。')
        if receipt.get('xc_display_error'):
            self.blocks["labelInfo"].Label=receipt['xc_display_error']

    def update(self, block):
        if not self.initialized or self.busy or getattr(self,'syncing',False):
            return 0
        if block == self.blocks.get('buttonProcessSelection') and not self.c.executed:
            try:
                self.syncing = True
                self.select_process_source()
                return 0
            except Exception as exc:
                self.report(exc); return 1
            finally:
                self.syncing = False
        if block in [self.blocks[k] for k in ADVANCED_BLOCKS if k in self.blocks] and not self.c.executed:
            self.c.plan=None;self.blocks['buttonOperAll'].Enable=False
            try:
                self.read_advanced();self.advanced_controls()
                self.blocks['labelInfo'].Label='显式螺纹 / 保护选项已变化，请刷新分析与计划；不能沿用旧计划。'
                return 0
            except Exception as exc:self.report(exc);return 1
        if block == self.blocks["buttonOperAll"]:
            return self.clear_pending()
        if block in [self.blocks[key] for key in PLAN_AUTO_BLOCKS] and self.c.automatic and not self.c.executed:
            return self.replan(read_options=True, explicit=False)
        if block == self.blocks['enumOperTemplName'] and not self.c.executed:
            self.c.frame_strategy_profile = FRAME_PROFILE if block.ValueAsString == FRAME_MODE else None
            self.c.automatic = block.ValueAsString in (AUTO_MODE, FRAME_MODE)
            self.c.template_profile = 'independent' if block.ValueAsString.startswith('NX') else 'ms_frame_v1'
            self.c.strategy_profile = (xc_ms_strategy.PROCESS_PROFILE_ID if block.ValueAsString.endswith('开粗工艺') else
                                       xc_ms_strategy.PROFILE_ID if block.ValueAsString.startswith('原始型腔') else None)
            return self.replan(explicit=False)
        if block == self.blocks["buttonManualSelectFeat"] and not self.c.executed:
            return self.replan(read_options=True)
        return 0

    def read_automatic_options(self):
        if self.c.automatic:
            if self.c.frame_strategy_profile:
                options = self.c.frame_options(getattr(self, 'display_names', None))
                for key, role in zip(PLAN_AUTO_BLOCKS[:2], ('strategy', 'tool_library')):
                    self.c.frame_choices[role] = _choice_code(self.blocks[key].ValueAsString, options[role])
                self.c.hole_strategy_profile = _choice_code(self.blocks[PLAN_AUTO_BLOCKS[2]].ValueAsString, HOLE_PROFILES)
                return
            values = [_choice_code(self.blocks[k].ValueAsString, choices) for k, choices in
                      zip(PLAN_AUTO_BLOCKS, (ROUGH_FAMILIES, HOLE_METHODS, HOLE_PROFILES))]
            self.c.automatic_rough_family, self.c.automatic_hole_method, self.c.hole_strategy_profile = values

    def replan(self, read_options=False, explicit=True):
        try:
            self.busy = True
            self.blocks['buttonOperAll'].Enable = False
            self.c.plan = None
            self.c.result = None
            if read_options: self.read_automatic_options()
            self.automatic_controls()
            if (not explicit and self.c.frame_strategy_profile and
                    any(self.c.frame_choices[role] is None for role in ('strategy', 'tool_library'))):
                # A normal incomplete selection is not a core failure. Replace the
                # stale tree without creating a fake plan/receipt or picking defaults.
                self.populate(dict(status='awaiting_frame_source'))
                self.error = None
                return 0
            self.read_advanced()
            self.populate(self.c.invoke('plan'))
            self.error = None
            return 0
        except Exception as exc:
            if self.c.result is not None:
                try:
                    self.populate(self.c.result)  # Failed core receipt can carry full-chain rejection details.
                except Exception as display_exc:
                    self.report(display_exc)
            self.blocks['labelInfo'].Label = '无法规划：%s；请修正选项并刷新，不能沿用旧计划生成。' % str(exc)
            self.report(exc)
            return 1
        finally:
            self.busy = False
            self.refresh_queue_control()

    def template_choice(self):
        return (FRAME_MODE if self.c.frame_strategy_profile else AUTO_MODE if self.c.automatic else
                '原始型腔开放 + D8C / 开粗工艺' if self.c.strategy_profile == xc_ms_strategy.PROCESS_PROFILE_ID else
                '原始型腔开放 + D8C / 参数手动' if self.c.strategy_profile else
                '模圣原始模板 / 独立流程' if self.c.template_profile == 'ms_frame_v1' else 'NX 标准模板 / 独立流程')

    def enable_ok(self):
        if self.c.executed: return not self.busy
        if not super().enable_ok() or self.c.plan is None or self.c.plan.get('ok') is not True:
            return False
        if self.c.frame_strategy_profile:
            return (self.c.plan.get('frame_source_execution', {}).get('ready') is True and
                    bool(self.c.plan.get('operations')))
        return True

    def apply(self):
        if self.c.executed:
            return 0
        if not self.enable_ok():
            return 1
        try:
            self.busy = True
            if self.c.plan is None:
                raise ValueError('当前选项尚无有效计划，请先刷新分析与计划')
            if self.blocks['enumGenerateType'].ValueAsString != GENERATE_MODES[0]:
                raise ValueError('目前仅接入立即计算；并行计算 / 不计算不可用，不会替换成其他生成方式')
            if self.blocks['enumOperTemplName'].ValueAsString != self.template_choice():
                self.c.plan = None
                raise ValueError('流程选择与已查看计划不同，请先刷新计划')
            self.read_automatic_options()
            self.read_advanced()
            advanced=self.c.advanced_config(config_from_values(self.c.values,self.c.prefix,self.c.setup_binding))
            if any(self.c.config.get(key)!=value for key,value in advanced.items()):
                self.c.plan=None
                raise ValueError('螺纹 / 保护配置与已查看计划不同，请先刷新；不会静默套用新配置生成')
            if self.c.automatic and any(self.c.config.get(key) != value for key, value in
                    automatic_options(self.c.automatic_rough_family, self.c.automatic_hole_method,
                                      self.c.hole_strategy_profile).items()):
                self.c.plan = None
                raise ValueError('自动选项与当前计划不一致，请先刷新分析与计划')
            self.blocks["buttonOperAll"].Enable = False
            self.c.invoke("execute")
            self.populate(self.c.result)
            self.error = None
            return 0
        except Exception as exc:
            if self.c.result is not None:
                try:
                    self.populate(self.c.result)
                except Exception as display_exc:
                    self.report(display_exc)
            self.report(exc)
            return 1
        finally:
            self.blocks["buttonOperAll"].Enable = False
            self.blocks["buttonManualSelectFeat"].Enable = not self.c.executed
            self.blocks['enumOperTemplName'].Enable = not self.c.executed
            self.automatic_controls()
            self.busy = False
            self.refresh_queue_control()

    def ok(self):
        return self.apply()


def launch():
    """C# dispatcher entry: Session.Execute(file, null, 'launch', empty args)."""
    import NXOpen
    import NXOpen.BlockStyler
    import NXOpen.UF
    global xc_tool_presets, xc_process_presets, xc_ms_strategy, xc_hole_tools, xc_process_selection_ui, xc_threadmill_route
    api = _load_api()
    xc_tool_presets = api._local_module('xc_tool_presets')
    xc_process_presets = api._local_module('xc_process_presets')
    xc_ms_strategy = api._local_module('xc_ms_strategy')
    xc_hole_tools = api._local_module('xc_hole_tools')
    xc_process_selection_ui = api._local_module('xc_process_selection_ui')
    xc_threadmill_route = api._local_module('xc_threadmill_route')
    context = Context(NXOpen, api)
    context.automatic = True
    if NXOpen.Session.GetSession().IsBatch:
        return _run_dialog(context, NXOpen)
    import xc_direct_names
    with xc_direct_names.workbench(ROOT) as (labels, _live, _process):
        return _run_dialog(context, NXOpen, labels)


def _run_dialog(context, NXOpen, display_names=None):
    selector = SelectDialog(context)
    if display_names is not None:
        selector.display_names = display_names
    response = selector.run()
    ui_error = selector.error
    if response == NXOpen.BlockStyler.BlockDialog.DialogResponse.Ok and context.plan is not None:
        planner = PlanDialog(context)
        if display_names is not None:
            planner.display_names = display_names
        planner.run()
        ui_error = planner.error
    receipt = context.result or {}
    ui_error = ui_error or receipt.get("xc_display_error")
    return json.dumps({"ui_version": VERSION, "ok": receipt.get("ok", False) and not ui_error,
                       "ui_error": ui_error,
                       "status": receipt.get("status", "cancelled"), "generated": context.executed,
                       "name_prefix": context.prefix, "core_version": receipt.get("core_version"),
                       "errors": receipt.get("errors", []), "rolled_back": receipt.get("rolled_back")}, ensure_ascii=False)


def main():
    return launch()


if __name__ == "__main__":
    main()
