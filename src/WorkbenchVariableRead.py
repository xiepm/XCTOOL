"""NX 2412 stepover evidence for the three opaque variable-distance arrays.

The status describes the variable table, not the whole machining operation.
Only public NXOpen fields and the independent UF scalars / integer VLAs are
compared. No composite decoding, motion reconstruction or safety approval.
"""
import math
from WorkbenchProcessLimits import finite_number as _finite

# (UF mode, UF variable pass counts). Never compare NX enum ordinals to UF.
_STEPS = {1690: (270, 275), 7247: (7236, 7246), 7465: (7462, 7464)}
_BOUNDARY = ('CavityMillingBuilder', 'ZLevelMillingBuilder', 'VolumeBased25DMillingOperationBuilder',
             'PlanarMillingBuilder', 'EdgeChamferBuilder')
_SUPPORTED = {1690: _BOUNDARY + ('CylinderMillingBuilder',),
              7247: ('CylinderMillingBuilder',), 7465: ('HoleDrillingBuilder',)}
_INACTIVE = {1690: {(1, 'Constant'), (4, 'PercentToolFlat'), (7, 'UseCutDepth')},
             7247: {(6, 'Constant'), (2, 'Number')}, 7465: {(0, 'NotSet')}}
_MODES = ('Multiple', 'UserDefined', 'Constant', 'NotSet', 'PercentToolFlat',
          'UseCutDepth', 'Number')
_PATTERNS = ('Circular', 'Helical', 'Spiral', 'HelicalAndSpiral')
# UF300 10/11 are documented in uf_param_indices.h. 15 and 16 are the
# corresponding *observations* on NX 2412 CylinderMillingBuilder, not ordinals.
_REGION = {'Spiral': 10, 'Helical': 11, 'HelicalAndSpiral': 15, 'Circular': 16}


def _enum(value, enum, names):
    if value is not None and type(value) not in (bool,float):
        for name in names:
            if value == getattr(enum, name, None):
                return name
    return 'Unknown'


def _mode(step, nx):
    return _enum(step.StepoverType, nx.CAM.StepoverBuilder.StepoverTypes, _MODES)


def _read(table):
    """MultipleStepoverBuilder.GetData returns (passes, distance, intent)."""
    size = table.GetNumberOfStepovers()
    if type(size) is not int or not 0 <= size <= 4096:
        raise ValueError('分次行数不明')
    rows = []
    for index in range(size):
        passes, value, intent = table.GetData(index)
        if type(passes) is not int or type(intent) is not int or not _finite(value):
            raise ValueError('分次值无效')
        rows.append(dict(passes=passes, value=value, intent=intent))
    return rows


def _passes(raw):
    if not (isinstance(raw, (tuple, list)) and len(raw) == 2 and type(raw[0]) is int
            and isinstance(raw[1], (tuple, list)) and raw[0] == len(raw[1])
            and all(type(n) is int and n >= 0 for n in raw[1])):
        return None
    return list(raw[1])


def _matches(value, raw):
    return (_finite(value) and _finite(raw) and value > 0 and raw > 0
            and math.isclose(value, raw, rel_tol=1.e-9, abs_tol=1.e-8))


def inactive_view(key, view):
    """An inactive label alone cannot establish even the table mode."""
    via=view.get('via')
    sources={1690:('BndStepover','RadialStepover','CutParameters.Stepover'),
             7247:('AxialStepover',),7465:('CycleTable.AxialStepover',)}
    return (view.get('status')=='inactive' and via in sources[key] and not view.get('entries')
            and type(view.get('driver')) is int and type(view.get('mode')) is str
            and (view['driver'],view['mode']) in _INACTIVE[key])


def check_inactive(key, view, values):
    """Reject stale driver/pass witnesses at the check boundary."""
    driver,pass_id=_STEPS[key]
    passes=_passes(values.get(pass_id))
    if (not inactive_view(key,view) or type(values.get(driver)) is not int
            or values[driver]!=view['driver'] or passes is None):
        return False
    fields=view.get('fields',{})
    if not isinstance(fields,dict):
        return False
    if any(passes):
        if not (key==1690 and view['via']=='RadialStepover' and view['mode']=='Constant'
                and passes==[1]+[0]*99 and fields.get('MultipleRows')==1
                and fields.get('VariablePassRows')==100):
            return False
    # A table-only diagnostic has no scalar claim. It still needs the UF
    # driver and pass vector above, as do retained legacy records.
    if not fields:
        return set(values)<={key,driver,pass_id}
    if view['via'] in ('BndStepover','CutParameters.Stepover') and len(passes)!=6:
        return False
    if key==7465:
        return (all(type(fields.get(n)) is int and fields[n]>=0
                    for n in ('MultipleRows','UserDefinedRows','VariablePassRows'))
                and fields['VariablePassRows']==len(passes))
    if view['mode']=='PercentToolFlat':
        pct=fields.get('PercentToolFlat')
        return _matches(pct,values.get(273)) and pct<=100 and values[273]<=100
    if view['mode']=='UseCutDepth':
        if 'GlobalDepthPerCut' not in fields or type(values.get(5403)) is not int or values[5403]!=0:
            return False
    if view['mode']=='Constant':
        pattern=fields.get('CutPattern')
        if key==7247 and pattern not in _REGION:
            return False
        required={'BndStepover':'Distance','RadialStepover':'RadialSetting',
                  'AxialStepover':'AxialStepover' if pattern=='Circular' else 'CutPattern'}
        if required.get(view['via']) not in fields:
            return False
    if any(n in fields for n in ('Distance','RadialSetting','GlobalDepthPerCut','AxialStepover')):
        if fields.get('Intent')!='PartUnits':
            return False
    if view['mode']=='Number':
        count=fields.get('NumberOfStepovers')
        if type(count) is not int or count<=0 or type(values.get(7235)) is not int or count!=values[7235]:
            return False
    for name,index in (('Distance',272),('RadialSetting',272),('GlobalDepthPerCut',342),
                       ('AxialStepover',7245),('AxialDistance',7451)):
        if name in fields and not _matches(fields[name],values.get(index)):
            return False
    return True


def _part_distance(builder, nx, raw):
    # UF_PARAM_type_double_length alone does not identify a percentage.
    value = builder.Value
    if not _matches(value, raw):
        raise ValueError('距离无效或与 UF 不符')
    intent = builder.Intent
    if type(intent) in (bool,float) or intent is None or intent != nx.CAM.ParamValueIntent.PartUnits:
        raise ValueError('距离来源未确认为零件单位')
    return value


def _pattern(b, nx, values, required=False):
    name = _enum(b.CutPattern, nx.CAM.CylinderMillingBuilder.CutPatternTypes, _PATTERNS)
    if name not in _REGION or ((required or 300 in values) and
            (type(values.get(300)) is not int or values[300] != _REGION[name])):
        raise ValueError('孔铣样式与 UF300 不符')
    return name


def _pitch(b, nx, values):
    cylinder = nx.CAM.CylinderMillingBuilder
    if (_enum(b.DepthPerRevolution, cylinder.DepthPerRevolutionTypes, ('Distance',)) != 'Distance'
            or type(values.get(7450)) is not int or values[7450] != 0):
        raise ValueError('孔铣每转驱动方式不符')
    pitch = b.AxialDistance
    if hasattr(pitch, 'Intent') or hasattr(nx.CAM, 'ParamValueIntent'):
        return _part_distance(pitch, nx, values.get(7451))
    value = pitch.Value
    if not _matches(value, values.get(7451)):
        raise ValueError('每转下降量与 UF 不符')
    return value


def _number(step, b, nx, values):
    count = step.NumberOfStepovers
    if (type(b).__name__ != 'CylinderMillingBuilder' or type(count) is not int or count <= 0
            or type(values.get(7235)) is not int or count != values[7235]):
        raise ValueError('孔铣分层次数与 UF7235 不符')
    pattern = _pattern(b, nx, values)
    if pattern == 'Helical':
        return dict(NumberOfStepovers=count, AxialDistance=_pitch(b, nx, values))
    if pattern == 'Spiral' and 300 in values and count == 1:
        # The programmed local hole depth is read separately. Neither the
        # retained pitch nor the inactive constant layer limit is a cut depth.
        return dict(CutPattern=pattern, NumberOfStepovers=count)
    raise ValueError('孔铣次数与切削样式不符')


def cylinder_axis(b, nx, values, axial):
    """Read the active NX driver, after a separate variable-table check.

    Return a nominal setting only. For LevelCount the caller must additionally
    prove local entry, predecessor and remaining stock before reporting ap.
    """
    if type(b).__name__ != 'CylinderMillingBuilder' or axial.get('status') != 'inactive':
        raise ValueError('孔铣分次表尚未核实')
    pattern = _pattern(b, nx, values, required=True)
    mode = _mode(b.AxialStepover, nx)
    if (axial.get('mode') != mode or axial.get('via') != 'AxialStepover'
            or axial.get('driver') != values.get(7236)):
        raise ValueError('孔铣分次驱动已变化')
    fields = axial['fields']
    if pattern in ('Helical', 'HelicalAndSpiral'):
        pitch = _pitch(b, nx, values)
        if mode == 'Number' and not _matches(pitch, fields.get('AxialDistance')):
            raise ValueError('螺旋每转下降量已变化')
        return 'AxialDistance', pitch
    if pattern == 'Circular' and mode == 'Constant':
        limit = _part_distance(b.AxialStepover.DistanceBuilder, nx, values.get(7245))
        if not _matches(limit, fields.get('AxialStepover')):
            raise ValueError('圆周分层距离已变化')
        return 'AxialStepover', limit
    if pattern == 'Spiral' and mode == 'Number':
        if _number(b.AxialStepover, b, nx, values) != fields:
            raise ValueError('平面螺旋切削层数已变化')
        hole, = b.Geometry.HoleBossGeom.HoleList.GetContents()
        if not _finite(hole.Depth) or hole.Depth <= 0 or b.GetFeatureGeometry().UseModelDepth is not False:
            raise ValueError('清底单层局部深度未核实')
        return 'LevelCount', hole.Depth
    raise ValueError('未核实孔铣轴向驱动')


def _scalar(key, mode, b, step, nx, values):
    """Record only the selected driver. Never turn a retained field into ae/ap."""
    kind = type(b).__name__
    if mode == 'Number':
        return _number(step, b, nx, values)
    if mode == 'NotSet':
        # No depth increment selected. This cannot establish the cycle's peck.
        return {}
    if mode == 'PercentToolFlat':
        pct = step.PercentToolFlatBuilder.Value
        if not _matches(pct, values.get(273)) or pct > 100 or values[273] > 100:
            raise ValueError('刀具平底百分比不符')
        return dict(PercentToolFlat=pct)
    if mode == 'UseCutDepth':
        if kind != 'ZLevelMillingBuilder':
            raise ValueError('公共切深模式未核实')
        # Only the R13r Z-level UseCutDepth driver owns this getter.
        # A cavity boundary stepover must not probe a second builder tree.
        depth = b.CutLevel.GlobalDepthPerCut
        if (_mode(depth, nx) != 'Constant' or type(values.get(5403)) is not int or values[5403] != 0):
            raise ValueError('公共切深模式未核实')
        return dict(GlobalDepthPerCut=_part_distance(depth.DistanceBuilder, nx, values.get(342)),
                    Intent='PartUnits')
    if kind == 'CylinderMillingBuilder':
        pattern = _pattern(b, nx, values)
        if key == 7247 and pattern != 'Circular':
            # Spiral/helical templates may retain an unused constant distance.
            return dict(CutPattern=pattern)
        field = 'AxialStepover' if key == 7247 else 'RadialSetting'
        v = _part_distance(step.DistanceBuilder, nx, values.get(7245 if key == 7247 else 272))
        return {field: v, 'Intent': 'PartUnits', 'CutPattern': pattern}
    if key != 1690:
        raise ValueError('轴向步距来源未核实')
    return dict(Distance=_part_distance(step.DistanceBuilder, nx, values.get(272)), Intent='PartUnits')


def _variable(result, key, step, passes):
    mode = result['mode']
    rows = _read(step.MultipleBuilder if mode == 'Multiple' else step.UserDefined)
    result.update(status='blocked', entries=rows)
    if not rows or any(r['passes'] <= 0 or r['value'] <= 0 for r in rows):
        result['message'] = '可变分次表为空或含非正值，须核实驱动方式'
    elif passes is None or [n for n in passes if n] != [r['passes'] for r in rows]:
        result['message'] = '可变分次次数与 UF 不符，须核实分次表'
    elif key == 1690 and result.get('driver') != 3:
        result['message'] = '可变步距模式与 UF 不符，须核实驱动方式'
    else:
        result['message'] = '已读取分次表，须核实驱动、单位、刀具关联和范围'
    return result


def step_evidence(key, nx, b, values, *, live=False):
    """Return the effective view only. Leave the caller's original UF row pending."""
    kind = type(b).__name__
    edge = key == 1690 and kind == 'EdgeChamferBuilder'
    source = {1690: 'RadialStepover' if kind == 'CylinderMillingBuilder' else 'BndStepover',
              7247: 'AxialStepover', 7465: 'CycleTable.AxialStepover'}[key]
    if edge:
        source = 'CutParameters.Stepover'
    driver, pass_id = _STEPS[key]
    flag = values.get(driver)
    result = dict(via=source, status='unresolved', message='模式与分次表需要核实')
    if type(flag) is int:
        result['driver'] = flag
    passes = _passes(values.get(pass_id))
    if type(flag) is not int or passes is None:
        result['message'] = '缺少有效 UF 驱动或分次次数，未访问步距构建器'
        return result
    supported = kind in _SUPPORTED[key]
    narrow = set(values) <= {driver, pass_id, key}
    if not supported and (live or not narrow):
        result['message'] = '当前构建器未核实此步距接口，保留待核'
        return result
    try:
        if not supported:
            # A detached table-only diagnostic may contain plain stored
            # attributes. Never dispatch a descriptor on an unknown builder.
            from inspect import getattr_static
            step = b
            for name in source.split('.'):
                step = getattr_static(step, name)
                if getattr_static(type(step), '__get__', None) is not None:
                    return result
        elif key == 7465:
            step = b.CycleTable.AxialStepover
        elif key == 7247:
            step = b.AxialStepover
        elif edge:
            step = b.CutParameters.Stepover
        elif kind == 'CylinderMillingBuilder':
            step = b.RadialStepover
        else:
            step = b.BndStepover
        mode = result['mode'] = _mode(step, nx)
        if mode in ('Multiple', 'UserDefined'):
            return _variable(result, key, step, passes)
        if type(flag) is not int or (flag, mode) not in _INACTIVE[key]:
            return result
        # UF 275 has six slots on standard mills. The cylinder-mill radial
        # table can instead be genuinely empty, as observed in NX 2412.
        fixed = key == 1690 and kind in _BOUNDARY
        # UF275 describes the variable driver only. Cylinder templates on
        # NX 2412 also retain a 100-slot record with a single initial pass.
        # Never generalize this observation to other sizes or other builders.
        retained = (key == 1690 and kind == 'CylinderMillingBuilder' and
                    mode == 'Constant' and passes == [1] + [0] * 99)
        if ((any(passes) and not retained) or (fixed and len(passes) != 6)
                or (edge and mode != 'PercentToolFlat')):
            result['message'] = 'UF 分次次数缺失或与当前模式冲突'
            return result
        multiple = _read(step.MultipleBuilder)
        user = _read(step.UserDefined) if key == 7465 else []
        if retained:
            _pattern(b, nx, values, required=True)
            # The 2412 template carries one disabled row in BOTH views:
            # UF275=(1,0,...,0), NX=(1 pass, 0 length, part units).
            # A missing counterpart, nonzero distance, tool intent or any
            # extra row is not evidence of this retained placeholder.
            if multiple != [dict(passes=1,value=0.,intent=0)]:
                result['message'] = '径向分次保留行与 UF275 不符，须复核生效模式'
                return result
        elif any(r['passes'] or r['value'] or r['intent'] for r in multiple + user):
            result['message'] = 'NX 分次表仍有数据，须复核生效模式'
            return result
        # A narrow table-only view can establish inactivity, not a scalar value.
        # Full UF inventories always include other keys such as template type.
        if (not fixed and kind != 'CylinderMillingBuilder' and mode != 'Number'
                and narrow):
            fields = {}
            note = '仅核实分次表，未核实独立步距或切深'
        else:
            fields = _scalar(key, mode, b, step, nx, values)
            note = '可变分次表未启用，已核对当前设置'
            if key == 1690 and kind == 'CavityMillingBuilder' and (342 in values or 5403 in values):
                if (type(values.get(5403)) is not int or values[5403]!=0
                        or not _finite(values.get(342)) or values[342]<=0):
                    raise ValueError('UF342 或 UF5403 切深记录缺失、无效或模式未核实')
                note += '，公共切深仅核对已有 UF342/5403，驱动单位待核'
            if mode == 'NotSet':
                fields.update(MultipleRows=len(multiple), UserDefinedRows=len(user), VariablePassRows=len(passes))
                note = '钻孔循环未设置分次表，啄钻增量须按循环另核'
            elif kind == 'CylinderMillingBuilder' and key == 1690:
                note = '径向分次表未启用，设置值不代表实际径向吃刀量'
                if retained:
                    fields.update(VariablePassRows=len(passes), MultipleRows=len(multiple))
                    note = 'UF275 首项 1、其余 99 项为零，NX 仅留 1 行零距离。恒定径向步距已核对，未作为实际切宽'
            elif key == 7247 and fields.get('CutPattern') == 'Spiral' and mode == 'Number':
                note = '平面螺旋按层数控制，局部孔深另核，不使用保留的螺距及分层距离'
            elif key == 7247 and mode == 'Constant' and 'AxialStepover' not in fields:
                note = '轴向分次表未启用，螺旋每转下降另核，不采用保留的分层距离'
        if fields:
            result['fields'] = fields
        result.update(status='inactive', message=note)
    except ValueError as exc:
        result['message'] = 'NX 分次表或驱动值缺依据或冲突 · '+str(exc)[:100]
    except Exception:
        result['message'] = '读取失败 · NX 分次表或当前驱动值未读全'
    return result
