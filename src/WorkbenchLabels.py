"""Display labels for NX operations and the offline catalogue.

Stable IDs, paths, subtype strings and receipt keys never change. Operation
names are at most 27 UTF-8 bytes before the caller adds a unique suffix.
No NX or third-party imports are needed to render a catalogue.
"""
import hashlib
import math
import re


# Same-title copies (e.g. 铝材反面) retain distinct source hashes in the catalogue.
_TABLES = {
    '外形加工-示范配置-吸盘': 'VacuumProfileDemo',
    'XCWB-V9复杂吸盘外形': 'XCWBV9ComplexVacuumProfile',
    '外形加工-示范配置-虎钳': 'ViseProfileDemo',
    '钢件外形-磁台AB胶-分层': 'SteelMagneticEpoxyLayers',
    '钢件外形-磁台AB胶-精板中光': 'SteelMagneticEpoxySemiFinish',
    '钢件虎钳-分层': 'SteelViseLayers',
    '铝件-IPW': 'AluminumIPW',
    '铝件反面-外形倒角': 'AluminumBackProfileChamfer',
    '铝件外形-吸盘AB胶': 'AluminumVacuumEpoxyProfile',
    '铝件外形-吸盘AB胶水-D4清角': 'AluminumVacuumEpoxyD4Corners',
    '铝件外形-吸盘AB胶水-斜面': 'AluminumVacuumEpoxySlope',
    '铝件外形加工': 'AluminumProfile',
    '铝件外形加工-斜面': 'AluminumSlopedProfile',
    '铝件虎钳-分层': 'AluminumViseLayers',
    '铝件虎钳-动态分层': 'AluminumViseDynamicLayers',
    '铝件虎钳-粗皮刀': 'AluminumViseRougher',
    'XC增补-V9复杂吸盘框': 'XCV9ComplexVacuumFramePlus',
    'XCWB-V9吸盘框': 'XCWBV9VacuumFrame',
    'XCWB-V9复杂吸盘框': 'XCWBV9ComplexVacuumFrame',
    'XC增补-V9吸盘框': 'XCV9VacuumFramePlus',
    '模圣零件编程示范配置': 'MosmPartDemo',
    '钢件编程配置-磁台2-9': 'SteelMagneticFrame2To9',
    '钢件编程配置2-9': 'SteelFrame2To9',
    '铝件编程配置-吸盘2-9': 'AluminumVacuumFrame2To9',
    '铝件编程配置2-9': 'AluminumFrame2To9',
    '铝件编程配置9-1': 'AluminumFrame9To1',
    'XC增补-V9复杂吸盘孔': 'XCV9ComplexVacuumHolesPlus',
    'XCWB-V9吸盘孔': 'XCWBV9VacuumHoles',
    'XCWB-V9复杂吸盘孔': 'XCWBV9ComplexVacuumHoles',
    'XC增补-V9吸盘孔': 'XCV9VacuumHolesPlus',
    '模圣零件-孔加工示范配置': 'MosmHoleDemo',
    '钢件': 'SteelHoles',
    '钢件反面': 'SteelBackHoles',
    '钢件磁台': 'SteelMagneticHoles',
    '铝-钻孔配置-NX12': 'AluminumDrillingNX12',
    '铝材': 'AluminumHoles',
    '铝材AB胶水': 'AluminumEpoxyHoles',
    '铝材反面': 'AluminumBackHoles',
    '铝材吸盘': 'AluminumVacuumHoles',
    'FBSJ自动钻孔刀库': 'FBSJAutoDrillLibrary',
    'FBSJ自动钻孔刀库_1': 'FBSJAutoDrillLibrary1',
    '产品加工刀库': 'ProductionToolLibrary',
    '孔加工示范刀库': 'HoleToolDemo',
    '模圣零件自动编程示范刀库': 'MosmAutoCamToolDemo',
    '电极通用刀库': 'ElectrodeToolLibrary',
    '电极高速机刀库': 'HighSpeedElectrodeTools',
    '石墨电极刀库': 'GraphiteElectrodeTools',
    '钢料高速机刀库': 'HighSpeedSteelMachining',
    '铝-自动钻孔刀库': 'AluminumAutoDrillTools',
    '铝-自动钻孔刀库-2': 'AluminumAutoDrillTools2',
    '零件加工示范刀库': 'PartToolDemo',
}

_NATIVE = {
    'FBSJ-45': 'Frame45（45钢框槽）',
    'FBSJ-6061': 'Frame6061（6061铝框槽）',
    'DK-45': 'Holes45（45钢孔加工）',
    'DK-6061': 'Holes6061（6061铝孔加工）',
    'ms_cam_frame': 'MosmFrame（模圣框槽）',
    'ms_cam_hole': 'MosmHole（模圣孔加工）',
    'ms_cam_hole2': 'MosmHole2（模圣孔加工2）',
    'ms_cam_hole4': 'MosmHole4（模圣孔加工4）',
    'ms_cam_hole9': 'MosmHole9（模圣孔加工9）',
    'xc_ms_base_v1': 'XCBaseV1（基础加工）',
    'xc_ms_frame_v1': 'XCFrameV1（框槽加工）',
    'xc_ms_hole_v1': 'XCHoleV1（孔加工）',
    'xcwb_v9_complex': 'XCWBV9Complex（V9复杂件刀库）',
    'mill_planar': 'PlanarMill（平面铣）',
    'mill_contour': 'ContourMill（轮廓铣）',
    'mill_multi_axis': 'MultiAxisMill（多轴铣）',
    'hole_making': 'HoleMaking（孔加工）',
    'drill': 'Drill（钻削）',
    'turning': 'Turning（车削）',
    'wire_edm': 'WireEDM（线切割）',
}


def _stem(name):
    leaf = re.split(r'[/\\]', str(name or '').strip())[-1]
    return re.sub(r'\.(?:prt|csv|ms|json|xlsx?)$', '', leaf, flags=re.I)


def _fallback(text, en, cn):
    if not text:
        return en + '（' + cn + '）'
    if re.fullmatch(r'[A-Za-z][^（）]*（.+）', text):
        return text
    if re.search(r'[\u3400-\u9fff]', text):
        return en + '（' + text + '）'
    return text + '（' + cn + '）'


def template(name):
    """Translate the visible file title without modifying its resource key."""
    key = _stem(name)
    if key in _TABLES:
        return _TABLES[key] + '（' + key + '）'
    return _NATIVE.get(key, _NATIVE.get(key.lower(), _fallback(key, 'Template', '自定义模板')))


def resource(name, digest=None):
    """The suffix is a display hint. Only a full source key + SHA can bind a file."""
    value = template(name)
    if not re.fullmatch(r'[0-9a-fA-F]{64}', str(digest or '')):
        return value
    return value + ' · #' + digest[:8].upper()


def csv_origin(plan, source, feature=None):
    """Resolve the executed CSV by its full digest, independently of the NX template."""
    digest = source.get('csv_sha256')
    if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
        return '工艺表待核'
    # A cross-library match can differ from the initial search selection.
    items = _dict(plan.get('process_lookup')).get('items') or ()
    refs = [_dict(item.get('source')) for item in items
            if feature and item.get('feature_id') == feature and item.get('source')]
    if not refs:
        bound = _dict(_dict(plan.get('workbench_binding')).get('resources'))
        refs = [_dict(bound.get(role)) for role in ('shape', 'frame', 'hole')]
    paths = {r['path'] for r in refs if r.get('sha256') == digest
             and isinstance(r.get('path'), str) and r['path'].lower().endswith('.csv')}
    if len(paths) == 1:
        return '工艺表 · ' + resource(next(iter(paths)), digest)
    return '工艺表 · #' + digest[:8].upper()


def native_origin(source):
    template_name, digest = source.get('template'), source.get('native_sha256')
    if (isinstance(template_name, str) and template_name.strip()
            and isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest)):
        return 'NX 原生模板 · ' + resource(template_name, digest)
    return ''


def hole_origin(stage, adapter=None, *, preview=False):
    """Distinguish the source PRT from the NX family used to create a cycle."""
    origin=native_origin(stage)
    if adapter is None and stage.get('template')=='hole_making' and stage.get('subtype'):
        adapter='hole_making/'+stage['subtype']
    if not isinstance(adapter,str) or not re.fullmatch(r'hole_making/[A-Z_]+',adapter):
        return origin
    family,kind=adapter.split('/')
    target=template(family)+' / '+subtype(kind)
    return (('来源母版 · '+origin+' · ') if origin else '')+('NX 拟用 · ' if preview else 'NX 已用 · ')+target


def drill_preview(stage, *, source=True):
    import WorkbenchNativeDrill as native
    sub=stage['subtype']
    kind='HOLE_MILLING' if sub=='HOLE_MILLING' else native.adapter_subtype(sub)
    return hole_origin(stage if source else {},'hole_making/'+kind,preview=True)


def _template_caption(family,kind):
    return template(family)+' / '+subtype(kind)+' ['+family+'/'+kind+']'


def mill_preview(mode,expected=None):
    """A proposed NX type is neither a registered PRT nor a CSV reference."""
    import WorkbenchP4 as p4
    family,kind=p4.mill_template(mode)
    if expected is not None and kind!=expected:
        return 'NX 拟用铣削模板与预检不符，待核'
    return 'NX 拟用 · '+_template_caption(family,kind)


def template_readback(item):
    """Only show an executed template from the operation's own native UF fields.

    record.subtype alone may have fallen back to a stage or builder name.
    Callers must first bind parameters.json to the batch, ids and display names.
    """
    record=_dict(item.get('record'))
    rows=item.get('native')
    if not isinstance(rows,list):return ''
    values={}
    for row in rows:
        if not isinstance(row,dict):return ''
        pid=row.get('id')
        if pid not in (105,106):continue
        if (type(pid) is not int or pid in values or row.get('type')!=10 or
                row.get('inherited') is not False or 'pending' in row or not isinstance(row.get('value'),str)):
            return ''
        values[pid]=row['value']
    family,kind=values.get(105),values.get(106)
    builders={('mill_contour','CAVITY_MILL'):'CavityMillingBuilder',
              ('ms_cam_frame','CAVITY_ROUGH'):'CavityMillingBuilder',
              ('ms_cam_frame','PLANAR_FLOOR'):'PlanarMillingBuilder',
              ('ms_cam_frame','FIXED_CONTOUR'):'SurfaceContourBuilder',
              ('hole_making','SPOT_DRILLING'):'HoleDrillingBuilder',
              ('hole_making','DRILLING'):'HoleDrillingBuilder',
              ('hole_making','BORING_REAMING'):'HoleDrillingBuilder',
              ('mill_contour','ZLEVEL_PROFILE_STEEP'):'ZLevelMillingBuilder',
              ('mill_contour','AREA_MILL'):'SurfaceContourBuilder',
              ('mill_contour','ZLEVEL_UNDERCUT'):'ZlevelUndercutBuilder',
              ('hole_making','HOLE_MILLING'):'CylinderMillingBuilder'}
    expected=builders.get((family,kind))
    if not expected:
        # Original CSV templates use a hash-pinned NX builder registry.
        # This is a type lookup only. It proves neither CSV selection nor a cut.
        try:
            import WorkbenchCsv
            expected=WorkbenchCsv.native_map()[family,kind]['builder']
        except (ImportError,KeyError,OSError,ValueError,TypeError):
            return ''
    if not expected or record.get('subtype')!=kind or record.get('builder')!=expected:return ''
    return 'NX 已用 · '+_template_caption(family,kind)


def verified_templates(folder,info,state=None):
    """Fail closed for copied, partial or legacy sidecars. Never promote a forecast."""
    import json
    from pathlib import Path
    if info.get('production_release') is not False or not info.get('parameters_sha256'):
        return {}
    path=Path(folder)/'parameters.json'
    try:
        if path.resolve()!=Path(folder).resolve()/'parameters.json':return {}
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=info['parameters_sha256']:return {}
        audit=json.loads(data)
        ops=audit['operations']
        keys=info['operations']
        if (audit.get('production_release') is not False or audit['summary']!=info['parameter_summary']
                or audit['summary']['count']!=len(keys) or len(set(keys))!=len(keys)
                or [op['id'] for op in ops]!=keys):return {}
        result={}
        for op in ops:
            key=op['id']
            record=op['record']
            if op['label']!=info['labels'][key] or record['name']!=key:return {}
            text=template_readback(op)
            if not text:continue
            step=_receipt(key,state or {})
            if 'native_builder' in step and step['native_builder']!=record['builder']:continue
            result[key]=text
        return result
    except (OSError,KeyError,ValueError,TypeError,AttributeError):
        return {}


def _aliases(records):
    return {key: label for label, keys in records for key in keys.split()}


_STATION_TITLES = _aliases([
    ('FRONT（正面装夹）', 'FRONT TOP FACE 正面 正面装夹 首装 顶面 +Z Z+'),
    ('BACK（反面装夹）', 'BACK REAR BOTTOM FLIP 反面 反面装夹 翻面 背面 -Z Z-'),
    ('LEFT（左侧装夹）', 'LEFT 左侧 左侧装夹 -X X-'),
    ('RIGHT（右侧装夹）', 'RIGHT 右侧 右侧装夹 +X X+'),
    ('YPOS（正Y装夹）', 'YPOS POSY 正Y 正Y装夹 +Y Y+'),
    ('YNEG（负Y装夹）', 'YNEG NEGY 负Y 负Y装夹 -Y Y-'),
    ('TILT（斜向装夹）', 'TILT TILTED INCLINED 斜面 斜向 斜向装夹'),
    ('THIN（薄板装夹）', 'THIN THIN_PLATE SHEET 薄板 薄板装夹'),
    ('INDEX（定轴装夹）', 'INDEX INDEXED 3+2 定轴 定轴装夹'),
    ('FIXED（固定装夹）', 'FIXED 固定 固定装夹'),
    ('SIDE（侧向装夹）', 'SIDE 侧面 侧向 侧向装夹'),
])


def station(name, ordinal, axis=None):
    """Name one *physical* setup, using its support axis in the part frame.

    ordinal starts at one. Keep the same ordinal and support on index moves,
    even though their tool axes differ. A known support outranks a legacy
    program name. Never infer a flip just from the number of a setup.
    """
    if not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < 1:
        raise ValueError('装夹序号必须为从 1 开始的整数')
    key = str(name or '').upper().strip().replace('−', '-')
    key = re.sub(r'^OP\d+[_ -]*', '', key).partition('（')[0]
    if axis is not None:
        try:
            if isinstance(axis, (str, bytes)):
                raise TypeError
            x, y, z = axis
            vec = (float(x), float(y), float(z))
            length = math.hypot(*vec)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('装夹方向应为三维向量') from exc
        if not math.isfinite(length) or length <= 0.:
            raise ValueError('装夹方向必须有限且非零')
        unit = tuple(v / length for v in vec)
        key = 'TILT'
        for i, value in enumerate(unit):
            if max(abs(u) for j,u in enumerate(unit) if i != j) <= 1.e-6:
                key = ('+' if value > 0. else '-') + 'XYZ'[i]
                break
    return 'OP%d_' % (10 * ordinal) + _STATION_TITLES.get(key, 'SETUP（工件装夹）')


_TOOLS = _aliases([
    ('EndMill（立铣刀）', 'end_mill endmill mill 立铣刀'),
    ('FlatEndMill（平底刀）', 'flat flat_end_mill 平底刀 平底铣刀'),
    ('MicroEndMill（微型铣刀）', 'micro 微型铣刀'),
    ('BallMill（球头刀）', 'ball ball_mill ball_end_mill 球刀 球头刀'),
    ('BullNoseMill（圆鼻刀）', 'bull_nose bull bullnose bull_nose_mill 圆鼻刀 圆角刀'),
    ('FaceMill（面铣刀）', 'face face_mill 面铣刀 飞刀'),
    ('ChamferMill（倒角刀）', 'chamfer chamfer_mill 倒角刀'),
    ('SlotMill（槽铣刀）', 'slot slot_mill 槽铣刀'),
    ('TSlotMill（T槽刀）', 't_slot t_slot_mill t_cutter T槽刀 T型刀'),
    ('LongEndMill（长刃铣刀）', 'long long_mill 长刃铣刀'),
    ('DovetailMill（燕尾刀）', 'dovetail dovetail_mill 燕尾刀'),
    ('InvertedDovetail（反燕尾刀）', 'inverted_dovetail 反燕尾刀'),
    ('TaperMill（锥度刀）', 'taper taper_mill 锥度刀'),
    ('InternalGrooveTool（内槽刀）', '内槽刀 internal_groove'),
    ('FormTool（成形刀）', 'form 成形刀 成型刀'),
    ('FormTool90（90°成形刀）', '90°成形刀'),
    ('Drill（钻头）', 'drill std_drill twist_drill 钻头 麻花钻'),
    ('SpotDrill（点钻）', 'spot spot_drill spotdrilling_tool 点钻 点钻刀'),
    ('CenterDrill（中心钻）', 'center_drill 中心钻'),
    ('Counterbore（锪平钻）', 'counterbore counter_bore counterbore_tool 锪平钻'),
    ('Countersink（锪钻）', 'countersink countersink_tool 锪钻'),
    ('Reamer（铰刀）', 'ream ream_tool reamer 铰刀'),
    ('BoringBar（镗刀）', 'bore boring_bar 镗刀'),
    ('ThreadMill（螺纹铣刀）', 'thread thread_mill 螺纹铣刀 铣牙刀'),
    ('Tap（丝锥）', 'tap 丝锥 丝攻'),
    ('BoreTool（孔刀）', '孔刀'),
    ('SteppedBoreTool（分段孔刀）', '分段孔刀'),
])


def tool_type(name):
    text = str(name or '').strip()
    return _TOOLS.get(text, _TOOLS.get(text.lower(), _fallback(text, 'Tool', '刀具类型')))

# Short forms are used in the operation tree. The catalogue retains the
# original variant (diameter, pitch, cutter compensation, IPW or material).
_PROCESS = _aliases([
    # Template names can describe the NX parent or a reused builder. Resolve
    # the source operation's purpose first without changing any binding keys.
    ('RoughBoth（底壁开粗）', '底壁粗'),
    ('FloorFine（底面精修）', '底精 型腔铣光底'),
    ('WallRgh（侧壁开粗）', '侧粗'),
    ('WallFine（侧壁精修）', '侧精 型腔铣光侧'),
    ('SlotRough（槽开粗）', '腰槽粗 通腰槽粗 盲腰槽粗 开粗槽'),
    ('SlotFine（槽精修）', '腰槽精'),
    ('Corner（清角）', '清角 清角D2 清角D4 外形D4清角'),
    ('FrameRgh（框开粗）', '框开粗'),
    ('FrameSemi（框半精）', '框半精'),
    ('FrameFine（框精修）', '框精'),
    ('MillBoss（凸台铣）', '凸台区域'),
    ('BossWall（凸台侧壁）', '凸台侧面'),
    ('BossTop（凸台顶面）', '凸台顶平面'),
    ('BossSurf（凸台曲面）', '凸台顶曲面'),
    ('PitSide（凹槽侧壁）', '凹槽侧面'),
    ('PitFloor（凹槽底面）', '凹槽底平面'),
    ('Pocket（凹槽铣）', '凹槽区域'),
    ('CavityRgh（型腔开粗）', '型腔粗 型腔铣开粗'),
    ('PitRest（型腔二粗）', '型腔铣二粗'),
    ('BoreRough（孔粗铣）', '大孔开粗 平底盲孔8粗 平底盲孔12粗 通孔10粗'),
    ('BoreSemi（孔半精）', '大孔半精'),
    ('BoreFinish（孔精铣）', '大孔精 等高精光孔'),
    ('BoreFloor（铣孔底）', '平底盲孔8底 平底盲孔12底'),
    ('BoreWall（铣孔壁）', '平底盲孔8侧 平底盲孔12侧 通孔10侧 孔光侧 盲孔光侧面'),
    ('MillBore（铣孔）', '盲孔铣孔'),
    ('Drill（钻孔）', '打孔'),
    ('DrillThru（钻通孔）', '通孔钻孔'),
    ('PilotDrill（预钻）', '精孔底孔 DR14.0预钻孔 ZT10预钻孔'),
    ('TapDrill（螺纹底孔）', '螺纹底孔 钻螺纹底孔'),
    ('ThreadMill（铣螺纹）', '螺纹铣牙'),
    ('SpotDrill（定心）', '通用打点'),
    ('SpotEdge（定心倒角）', '打点带倒角'),
    ('RimCham（孔倒角）', '钻倒角D2 钻倒角D3 钻倒角DJ10 沉头铣倒角'),
    ('SeatDrill（钻沉头）', '钻沉头顶到底'),
    ('SeatRgh（沉头开粗）', '粗铣沉头'),
    ('SeatMill（铣沉头）', '铣沉头 (M1.6)铣沉头'),
    ('SeatWall（沉头光侧）', '光沉头侧面 沉头光侧'),
    ('SeatBase（沉头光底）', '光沉头底面'),
    ('Planar（平面铣）', '2D恒定'),
    ('FloorMill（铣底面）', '2D仅底面'),
    ('SurfFine（曲面精修）', 'XCWB曲面精'),
    ('FinishOD（外形精修）', '外形精光'),
    ('Parallel（曲面平行）', '曲面平行'),
    ('Spiral（曲面螺旋）', '曲面螺旋'),
    ('ZHybrid（混合等高）', '3D混合等高爬面-颜色'),
    ('Adaptive（自适应铣）', '外形动态铣'),
    ('SpotDrill（定心）', 'SPOT_DRILLING SPOT 定心 点孔 点钻 侧向定心 打点'),
    ('Drill（钻孔）', 'DRILLING DRILL HoleDrilling 钻孔'),
    ('PeckDrill（啄钻）', 'PECK_DRILLING G73 啄钻'),
    ('DeepDrill（深孔钻）', 'G83 深钻孔 深孔钻 深孔钻削'),
    ('PilotDrill（预钻）', '深钻孔-预钻孔 预钻 预钻孔 PILOT_DRILLING'),
    ('G81Drill（钻孔）', 'G81'),
    ('G82Drill（钻倒角）', 'G82 G82钻倒角'),
    ('Tap（攻丝）', 'TAPPING G84 攻丝 攻牙 Tapping'),
    ('Bore（镗孔）', 'BORING G86 镗孔 Boring'),
    ('FineBore（精镗）', 'G76 精镗'),
    ('Ream（铰孔）', 'REAMING REAM 铰孔 Reaming'),
    ('BoreReam（镗铰孔）', 'BORING_REAMING G85'),
    ('SpotFace（锪平）', 'SPOT_FACING 锪平'),
    ('Counterbore（锪孔）', 'COUNTERBORING 锪孔'),
    ('Countersink（锪锥孔）', 'COUNTERSINKING 锪锥孔 钻埋头'),
    ('MillSeat（螺铣台肩）', '螺旋铣台肩 螺铣台肩'),
    ('StepSeat（分层铣肩）', '分层铣台肩'),
    ('CutSeat（扩孔台肩）', '扩孔至台肩'),
    ('MillBore（铣孔）', 'HOLE_MILLING HOLE_MILL CylinderMilling 孔铣 铣孔'),
    ('HelixBore（螺旋铣孔）', '等高螺旋铣孔 螺旋铣孔'),
    ('BoreRough（孔粗铣）', '孔粗 孔粗D6 孔粗D6LX 孔粗铁 孔粗D6铁 大孔铣粗'),
    ('BoreWall（铣孔壁）', '孔侧 孔侧E6'),
    ('BoreFloor（铣孔底）', '孔底 孔底E6'),
    ('BoreFinish（孔精铣）', '孔铣-精 孔铣精带刀补'),
    ('Hole（孔加工）', 'HOLE_MAKING MANUAL_HOLE_MAKING 孔加工'),
    ('RimChamfer（孔倒角）', 'DRILL_CHAMFER 钻倒角 孔口倒角 孔倒角 钻孔倒角 铣孔倒角'),
    ('MillRim（铣孔倒角）', '铣倒角'),
    ('BoreFine（孔壁精修）', '孔侧面精加工'),
    ('BevelOD（外形倒角）', '外形倒角'),
    ('FrameRgh（框开粗）', '框粗加工'),
    ('FrameFine（框精修）', '框精加工'),
    ('Chamfer（倒角）', '倒角 PLANAR_CHAMFER EDGE_CHAMFER EdgeChamfer 平面倒角 2D单线倒角'),
    ('ThreadMill（铣螺纹）', 'THREAD_MILLING THREAD_MILL ThreadMilling 铣螺纹 铣牙'),
    ('FaceMill（面铣）', 'FACE_MILLING_MANUAL FACE_MILLING FLOOR_FACING FaceMilling 飞面 面铣'),
    ('FaceFinish（面精铣）', '飞面精'),
    ('FaceTop（铣顶面）', 'FACE_TOP TOP_SWEEP 飞顶面'),
    ('OpenFace（开放面铣）', '面铣开放'),
    ('FaceInside（内面铣）', '面铣封闭'),
    ('FaceFloor（底面铣）', 'FACEMILL_FLOOR'),
    ('FloorMill（铣底面）', 'CAVITY_FLOOR PLANAR_FLOOR 清底'),
    ('FloorRgh（底面开粗）', '底面粗'),
    ('FloorFine（底面精修）', '底面精 底平面精光 精底 FLOOR_FINISH'),
    ('WallFine（侧壁精修）', 'FINISH_WALLS 平面铣-光侧 平面铣光侧 平面铣光侧-带刀补 3D光侧面 整体光侧 底壁光侧-E10-颜色'),
    ('FloorWall（底壁铣）', 'VolumeBased25DMillingOperation 底壁铣'),
    ('FineWalls（底壁精修）', '底侧精 底侧精-刀补 底面精带侧'),
    ('OpenFloor（开放底壁）', '底壁开放'),
    ('InFloor（封闭底壁）', '底壁封闭'),
    ('WallPath（底壁轮廓）', '底壁轮廓'),
    ('Planar（平面铣）', 'PLANAR_MILL PlanarMilling 平面铣'),
    ('LayerCut（分层铣）', '2D层切'),
    ('PlanarRgh（平面开粗）', '2D粗加工'),
    ('PlanarFin（平面精修）', '2D精加工'),
    ('Profile（轮廓铣）', 'PLANAR_PROFILE CONTOUR_PROFILE SHAPE_SIDE_FACE 轮廓铣'),
    ('RoughOD（外形开粗）', 'PROFILE_ROUGH 外形开粗 外形粗 外形粗-1 外形开粗D10 外形开粗-D10 外形开粗D17 外形开粗分层D17'),
    ('SemiOD（外形半精）', '外形半精 外形半精E10 外形半精-中光 3D外形-半精 3D外形半精D10'),
    ('FinishOD（外形精修）', 'PROFILE_FINISH 外形精 外形精E10 外形精加工'),
    ('Cavity（型腔铣）', 'CAVITY_MILL CAVITY_MILLING CAVITY_BODY CavityMilling 型腔铣'),
    ('RoughMill（开粗）', 'ROUGH CAVITY_ROUGH 开粗 粗加工'),
    ('Pocket（封闭型腔）', '型腔封闭'),
    ('OpenPit（开放型腔）', '型腔开放'),
    ('Adaptive（自适应铣）', 'ADAPTIVE_MILLING AdaptiveMilling 3D自适应开粗 3D自适应开框'),
    ('PlungeMill（插铣）', 'PLUNGE_MILLING'),
    ('StepRough（台阶开粗）', '台阶粗 台阶粗-IPW 台阶粗D17'),
    ('StepWall（台阶光侧）', '台阶光侧 台阶侧精 台阶侧精E10 台阶光侧-IPW'),
    ('StepFloor（台阶光底）', '台阶底精 台阶底精E10 台阶光底 台阶光底-IPW'),
    ('StepRest（台阶清角）', '台阶清角-IPW'),
    ('StepEdge（台阶外形）', '台阶外形'),
    ('SlotMill（铣槽）', '平面铣-挖槽 SLOT_MILLING'),
    ('SlotRough（槽开粗）', '沉头槽粗 沉头槽-粗 精孔槽粗 通槽孔粗'),
    ('SlotFine（槽精修）', '沉头槽精 沉头槽精-刀补 通槽孔精 通槽孔精-刀补'),
    ('SlotBoth（槽粗精铣）', '精孔槽粗精'),
    ('RestMill（补加工）', 'REST_MILLING 补加工 D4二粗'),
    ('Corner（清角）', 'CLEANUP_CORNERS 3D光顺清角 3D光顺清角D10 D2光顺清角 D4光顺清角 平面铣-清角D4'),
    ('ZCorner（等高清角）', 'ZLEVEL_CORNER 等高清角'),
    ('ZLevel（等高铣）', 'ZLEVEL_PROFILE ZLevelMilling 等高外形 外形等高-D17-颜色 2D等高-刀补 等高层切顺铣'),
    ('ZRough（等高开粗）', 'ZLEVEL_ROUGH'),
    ('ZFinish（等高精修）', 'ZLEVEL_FINISH 等高光侧 等高光侧-E10 等高光侧-带刀补'),
    ('ZHybrid（混合等高）', '3D混合等高 3D混合等高爬面 3D混合等高-外形 3D混合等高-精'),
    ('ZHelix（等高螺旋）', '等高螺旋'),
    ('ZOpen（开放往复）', '等高开放往复'),
    ('ZClosed（封闭往复）', '等高封闭往复'),
    ('ZFiveAxis（五轴等高）', 'ZLEVEL_5AXIS'),
    ('Surface（曲面铣）', 'AREA_MILL FIXED_CONTOUR SurfaceContour 曲面区域铣'),
    ('Parallel（曲面平行）', '曲面区域铣平行'),
    ('Spiral（曲面螺旋）', '曲面区域铣螺旋'),
    ('Guide（引导曲线）', '引导曲线 引道曲线'),
    ('AxisPath（变轴轮廓）', 'VARIABLE_CONTOUR'),
    ('Flow（变轴流线）', 'VARIABLE_STREAMLINE'),
    ('Engrave（刻字）', 'CONTOUR_TEXT FRAME_TEXT PLANAR_TEXT 平面刻字'),
    ('MillBoss（凸台铣）', 'CONVEX_AREA'),
    ('BossWall（凸台侧壁）', 'CONVEX_SIDE_FACE'),
    ('BossTop（凸台顶面）', 'CONVEX_TOP_PLANE'),
    ('BossBase（凸台底面）', 'CONVEX_FLOOR'),
    ('BossEdge（凸台顶侧）', 'CONVEX_TOP_SIDE'),
    ('BossSurf（凸台曲面）', 'CONVEX_TOP_SUR'),
    ('Pocket（凹腔铣）', 'CONCAVE_AREA'),
    ('PitFloor（凹腔底面）', 'CONCAVE_FLOOR'),
    ('PitSide（凹腔侧壁）', 'CONCAVE_SIDE_FACE'),
    ('PitTop（凹腔顶面）', 'CONCAVE_TOP_PLANE'),
    ('CurveFine（曲侧精修）', 'CURVE_SIDE_F'),
    ('CurveRgh（曲侧开粗）', 'CURVE_SIDE_R'),
    ('CurveTop（曲面顶部）', 'CURVE_TOP'),
    ('Finish3D（三维光底）', '3D光底面'),
    ('Rough3D（三维开粗）', '3D粗'),
    ('Stop（程序停止）', 'M00'),
    ('HolePreset（孔预设）', 'KXGDZ'),
    ('PointCycle（点加工）', 'PointToPoint'),
    ('Undercut（倒扣铣）', 'ZlevelUndercut ZLevelUndercut UNDERCUT ZLEVEL_UNDERCUT'),
    ('Steep（陡面精修）', 'ZLEVEL_PROFILE_STEEP STEEP_FINISH'),
    ('Shallow（缓面精修）', 'SHALLOW_FINISH'),
    ('HoleChain（孔工艺链）', 'HOLE_ENTRY_SEQUENCE'),
    ('FrameEdge（框倒角）', 'FRAME_SOURCE_CHAMFER'),
    ('ThreadMill（铣螺纹）', 'HOLE_THREAD_MILLING'),
    ('Drill（钻孔）', 'HOLE_DRILLING'),
])


# Catalogues also contain dimensioned variants of these machining cycles.
_VARIANTS = (
    (r'M[\d.]+钻底孔\((?:通|盲)\)', '钻螺纹底孔'),
    (r'M[\d.]+底孔打点带倒角', '打点带倒角'),
    (r'M[\d.]+底孔打点', '通用打点'),
    (r'M[\d.]+螺纹铣倒角', '沉头铣倒角'),
    (r'M[\d.]+攻牙(?:螺距|深)[\d.]+', '攻牙'),
    (r'盲孔光侧面D[\d.]+-[\d.]+', '盲孔光侧面'),
    (r'(?:盲孔铣孔|孔铣|铣孔)D[\d.]+(?:-[\d.]+)?', '铣孔'),
    (r'倒角-D[\d.]+', '倒角'),
    (r'孔铣-(?:D)?[\d.]+|孔铣无退刀线', '孔铣'),
    (r'攻牙M[\d.]+(?:-[\d.]+)?|M[\d.]+F[\d.]+', '攻牙'),
    (r'(?:铣牙-M|铣螺纹-|YD-M)[\d.]+(?:-三牙)?', '铣牙'),
)


def _sub(value):
    key = re.sub(r'Builder$|_\d+$', '', str(value or '').strip().split('/')[-1])
    if key == '预孔内下刀 · 分层铣台肩':
        return _PROCESS['分层铣台肩']
    direct = _PROCESS.get(key) or _PROCESS.get(key.upper())
    if direct:
        return direct
    for pattern, alias in _VARIANTS:
        if re.fullmatch(pattern, key, flags=re.I):
            return _PROCESS[alias]
    return None


def subtype(name):
    """Name a native operation subtype, retaining its variant for reference."""
    text = str(name or '').strip()
    label = _sub(text)
    if label:
        english, chinese = label[:-1].split('（')
        if re.search(r'[\u3400-\u9fff]', text):
            return english + '（' + text + '）'
        if re.fullmatch(r'M[\d.]+F[\d.]+|YD-M[\d.]+|G\d+|M00|KXGDZ', text) and text not in english:
            return english + '（' + chinese + ' ' + text + '）'
        if re.search(r'_\d+$', text):
            return english + '（' + chinese + ' ' + text.rsplit('_', 1)[1] + '）'
        return label
    if text in _TOOLS or text.lower() in _TOOLS:
        return tool_type(text)
    return _fallback(text, 'Process', '自定义工序')


def stage_title(stage):
    """Keep the original Chinese stage instruction visible in the preview."""
    text = str(stage.get('title') or stage.get('name') or '').strip()
    native = stage.get('subtype') or ''
    if not text or text == native:
        return subtype(native)
    if re.fullmatch(r'[A-Za-z][^（）]*（.+）', text):
        return text
    base = _sub(text) or _sub(native)
    if native == 'COUNTERSINKING':
        base = _PROCESS[native]
    if not base:
        return subtype(text)
    if re.search(r'[\u3400-\u9fff]', text):
        return base.split('（', 1)[0] + '（' + text + '）'
    return base if _sub(text) else base + ' · ' + text


# IDs with explicit regional meaning take precedence over a generic builder.
# In contrast, ordinal IDs such as SRC_DR_006_2 do NOT indicate a particular
# cycle. A pilot, drill or helical shoulder may occupy a different position.
_REGIONS = _aliases([
    ('Stock（毛坯开粗）', 'SRC_STOCK P4_STOCK'),
    ('TopRough（正面开粗）', 'SRC_FRONT'),
    ('BackRough（反面开粗）', 'SRC_BACK'),
    ('TopFinish（正面精修）', 'FINISH_FRONT'),
    ('BackFine（反面精修）', 'FINISH_BACK'),
    ('RestMill（型腔清根）', 'REST_LANDS REST_CAVITY'),
    ('Bevel（倒角精修）', 'REST_BEVEL'),
    ('Corner（夹角清根）', 'REST_CORNER'),
    ('Engrave（浅槽刻字）', 'REST_MARK'),
    ('MicroMill（锐角微铣）', 'REST_SHARP'),
    ('FlatBore（平底孔铣）', 'REST_FLAT'),
    ('Terrace（台阶铣）', 'SRC_TERRACE'),
    ('RestTop（顶面补铣）', 'REST_TOP'),
    ('RestWall（侧壁补铣）', 'REST_WALL REST_WALLS'),
    ('SlotWall（通槽修壁）', '贯通腰槽侧壁精修'),
    ('RestFloor（底面补铣）', 'REST_FLOOR'),
    ('RestOpen（开口补铣）', 'REST_OPEN'),
    ('RestSlot（槽补铣）', 'REST_SLOT'),
    ('RestSurf（曲面补铣）', 'REST_SURFACE'),
    ('Undercut（倒扣开槽）', 'SRC_RELIEF'),
    ('SideBore（定轴通孔）', 'SRC_RADIAL'),
    ('LeftStep（左侧台肩）', 'SRC_LEFT'),
    ('RightStep（右侧台肩）', 'SRC_RIGHT'),
    ('FaceTop（顶面找平）', 'SRC_TOP 顶面找平'),
    ('FaceBack（背面找平）', 'WEB_BACK 背面找平 反面找平 横孔出口面找平'),
    ('Flange（翼板倒角）', 'SRC_FLANGE'),
    ('WebRough（腹板开粗）', 'SRC_WEB'),
    ('WebFine（腹板精修）', 'SRC_REST_WEB'),
    ('RestLeft（左肩清根）', 'SRC_REST_LEFT'),
    ('RestRight（右肩清根）', 'SRC_REST_RIGHT'),
    ('Fillet（底角圆弧）', 'SRC_REST_RADIUS'),
    ('BoreFine（孔壁精修）', 'SRC_REST_BORE REST_BORE'),
    ('SideProf（横向轮廓）', '横向轮廓、圆底槽及斜面'),
    ('SideRest（侧面清根）', 'SRC_SIDE'),
    ('SideRough（侧面开粗）','ROUGH_SIDE'),
    ('SideFine（侧面精修）','FINISH_SIDE'),
    ('RestYNeg（负Y肩清根）','ROOT_YMIN'),
    ('RestYPos（正Y肩清根）','ROOT_YMAX'),
    ('BossFine（凸台精修）', 'REST_BOSS'),
    ('IPWFinish（余量精修）', 'IPW_FIN'),
    ('NotchRest（缺口补铣）', 'IPW_NOTCH_D10'),
    ('RestMill（补加工）', 'P4_REST REST'),
    ('Tap（攻丝）', 'P4_TAP'),
    ('Cone（锥底修整）', 'P4_TIP'),
])

_MODES = _aliases([
    ('RoughMill（开粗）', 'rough ROU'),
    ('Shallow（缓面精修）', 'shallow_finish SHA'),
    ('Steep（陡面精修）', 'steep_finish STE'),
    ('Hole（孔加工）', 'hole'),
    ('Undercut（倒扣铣）', 'undercut UND'),
    ('Finish（精加工）', 'precision'),
    ('SideMill（侧面铣）', 'lateral'),
])

# Only use source-domain codes with a qualified source operation. In another
# library a code such as 101 can describe an entirely different procedure.
_SOURCE_METHODS = {
    'HO': {11:'打点', 12:'钻孔', 13:'铣孔', 14:'铰孔', 15:'攻牙', 16:'铣牙',
           17:'钻倒角', 18:'铣倒角', 19:'镗孔', 20:'孔底', 21:'孔底',
           22:'孔侧面精加工', 23:'孔粗', 27:'钻埋头'},
    'SH': {101:'飞顶面', 103:'外形精加工', 602:'外形倒角'},
    'SG': {301:'框粗加工', 303:'框精加工', 501:'平面倒角'},
    'SRC': {301:'框粗加工', 303:'框精加工', 501:'平面倒角'},
}


def _dict(record):
    return record if isinstance(record, dict) else {}


def _receipt(name, state):
    """Recover missing metadata from the matching stage, never its position."""
    def available(x):
        return isinstance(x,dict) and not (x.get('error') or x.get('rolled_back') or x.get('retained') is False)
    for row in state.get('rows') or ():
        for native in _dict(row).get('native') or ():
            stage = _dict(native)
            if not available(stage):
                continue
            for attempt in stage.get('attempts') or ():
                if available(attempt) and attempt.get('name') == name:
                    return {**stage, **attempt}
            if stage.get('name') == name:
                return stage
        for attempt in _dict(row).get('attempts') or ():
            if available(attempt) and attempt.get('name') == name:
                return attempt
    for group in (state.get('auxiliary'), state.get('repair'), state.get('operations'),
                  _dict(state.get('csv_frame')).get('steps'), [state.get('stock')]):
        for row in group or ():
            if available(row) and row.get('name') == name:
                return row
    return {}


def _describe(key, entry):
    area = entry.get('region')
    if isinstance(area, str) and area in _REGIONS:
        return _REGIONS[area]
    stem = re.sub(r'_\d+$', '', key)
    if stem=='REST_FLOOR' and entry.get('derived_from') and entry.get('feature'):
        return 'RestBoth（底侧补铣）'
    if stem in _REGIONS:
        return _REGIONS[stem]
    if re.fullmatch(r'SRC_BORE_R\d+', key):
        return _PROCESS['螺旋铣孔']
    if re.fullmatch(r'SRC_REST_BORE\d+', key):
        return _REGIONS['SRC_REST_BORE']
    if re.fullmatch(r'P4_\d+_CONE', key):
        return _REGIONS['P4_TIP']

    stage, source = entry.get('stage'), entry.get('source')
    records = (_dict(stage), _dict(source), _dict(entry.get('fields')),
               _dict(_dict(entry.get('step')).get('raw_fields')), entry, _dict(entry.get('template')))
    # Thin plates may use the same planar builder for roughing and finishing.
    kind = str(entry.get('kind', '')).upper()
    if kind == 'HOLE_ENTRY_SEQUENCE':
        # Spot and chamfer use the same NX builder. Use the executed source
        # row rather than inferring a cutter or process from the step number.
        fields = _dict(_dict(entry.get('source_fields')).get('raw_fields'))
        code = fields.get('process_type')
        if code in (11,12,17,'11','12','17'):
            return _PROCESS[_SOURCE_METHODS['HO'][int(code)]]
    if kind in ('PROFILE_ROUGH', 'PROFILE_FINISH', 'FLOOR_FINISH', 'SHALLOW_FINISH',
                'STEEP_FINISH', 'HOLE_ENTRY_SEQUENCE', 'HOLE_THREAD_MILLING', 'FRAME_SOURCE_CHAMFER'):
        return _PROCESS[kind]
    if kind == 'FACE':
        return _PROCESS['FACE_MILLING']
    if entry.get('cycle_type') == 'Drill,Tap':
        return _PROCESS['TAPPING']
    if entry.get('subtype') == 'BORING_REAMING':
        family = _dict(entry.get('auto_tool')).get('family')
        if family in ('bore', 'ream'):
            return _PROCESS['BORING' if family == 'bore' else 'REAMING']
    source_key = re.search(r'_(HO|SH|SG|SRC)_?\d+$', key)
    if source_key and str(entry.get('process_type', '')).isdigit():
        method = _SOURCE_METHODS[source_key[1]].get(int(entry['process_type']))
        if method:
            return _PROCESS[method]
    for record in records:
        if record.get('subtype') == 'COUNTERSINKING':
            return _PROCESS['COUNTERSINKING']
        for field in ('title', 'subtype', 'label'):
            label = _sub(record.get(field))
            if label:
                return label
    for text in (stage, source):
        if isinstance(text, str) and _sub(text):
            return _sub(text)
    cycle = str(entry.get('mode', ''))
    mode = _MODES.get(cycle) or _sub(cycle)
    if cycle == 'hole' and _sub(entry.get('native_builder')):
        return _sub(entry['native_builder'])
    if mode:
        return mode
    for record in records:
        for field in ('adapter', 'native_builder', 'nx_builder', 'builder', 'kind'):
            label = _sub(record.get(field))
            if label:
                return label
    return None


def operation(name, entry, state):
    """Render a compact bilingual operation name. The caller owns uniqueness."""
    raw = str(name or '').strip()
    key = raw.upper()
    data = _dict(entry)
    label = _describe(key, data)
    if not label and raw and state:
        data = {**_receipt(raw, _dict(state)), **data}
        label = _describe(key, data)
    if label:
        return label
    if re.fullmatch(r'P4_\d+_(?:ROU|STE|SHA|UND)T?', key):
        return _MODES[key.rsplit('_', 1)[-1][:3]]
    if re.fullmatch(r'P4_\d+_H\d+|P4_SEG_\d+_\d+|SRC_DR_\d+_\d+', key):
        return _PROCESS['孔加工']
    if _sub(raw):
        return _sub(raw)
    # Standalone auto_cam and complex_cam can prepend a user-selected prefix.
    tail = re.sub(r'(?:_\d+){1,2}$', '', key)
    for suffix in ('PROFILE_ROUGH', 'PROFILE_FINISH', 'FLOOR_FINISH', 'STEEP_FINISH', 'SHALLOW_FINISH'):
        if tail.endswith('_' + suffix):
            return _PROCESS[suffix]
    cycle = {'FACE':'FACE_MILLING', 'FLOOR':'FLOOR_FINISH', 'ROUGH':'ROUGH',
             'HOLE':'HOLE_MAKING', 'DRILL':'DRILLING', 'CSINK':'COUNTERSINKING',
             'TAP':'TAPPING', 'THREAD':'THREAD_MILLING', 'PILOT':'PILOT_DRILLING',
             'REAM':'REAMING', 'BORE':'BORING'}.get(tail.rsplit('_', 1)[-1])
    if cycle:
        return _PROCESS[cycle]
    if re.fullmatch(r'[A-Za-z][A-Za-z0-9]*（[^（）]+）', raw) and len(raw.encode()) <= 27:
        return raw
    # Keep an unknown stable key identifiable without claiming a known process.
    tag = hashlib.blake2s(raw.encode('utf-8'), digest_size=3).hexdigest().upper()
    return 'Op' + tag + '（待核工序）'
