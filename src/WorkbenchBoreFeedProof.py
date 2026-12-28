"""Opt-in two-run qualification of nominal speeds for inherited cylinder mills.

Call only inside the isolated creator's undo boundary. A failure, including a
post-commit difference, must abort that entire trial. No NX handles are saved.
The first run is read-only. Its sealed control is mandatory for the second.
"""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re

from WorkbenchProcessLimits import finite_number, unit_errors

_BUILDER = 'CylinderMillingBuilder'
_FEEDS = (10, 11, 12, 13, 14, 16, 17, 19)
_INTS = (201, 1042, 4008, 4013, 4014, 4015, 7200, 7207, 19800)
_NOMINAL = (4003, 4004)
_TYPES = {**dict.fromkeys(_FEEDS, 4), **dict.fromkeys(_INTS, 3),
          **dict.fromkeys((4003, 4004, 4005, 4011, 4012), 6), 4009: 10, 4010: 10}
_REQUIRED = {5, 6, 7, 109, 146, 230, 264, 265, 270, 272, 275, 300, 1000, 1001, 1002, 1003, 1004, 1005, 1008,
             1017, 1038, 1040, 1690, 2034, 5600, 5765, 7222, 7224, 7235, 7236, 7245, 7246, 7247, 7450, 7451,
             8100, 8101}


def _need(ok, reason):
    if not ok:
        raise ValueError('孔铣名义值试算 · ' + reason)


def digest(data):
    raw = json.dumps(data, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()
    return hashlib.sha256(raw).hexdigest()


def _positive(v):
    _need(finite_number(v) and v > 0, '缺少有限正值')
    return v


def _same(a, b):
    return math.isclose(_positive(a), _positive(b), rel_tol=1.e-12, abs_tol=1.e-10)


def _scope(plan, pre, selection):
    import WorkbenchCsvBores as bores
    lookup = plan['process_lookup']
    rows = bores.sequence(lookup)
    _need(len(rows) == 1 and bores.check_plate(plan, rows), '须为已核对的单孔净料原表')
    row, = rows
    src = row['source']
    stages = row['stages']
    resources = plan['workbench_binding']['resources']
    _need(plan['analysis']['nx_release'] == 'NX V2412' and plan['analysis']['supported_version'] is True
          and selection == (src['sha256'], src['line']) and src['sha256'] not in bores.MIXED
          and row['kind'] == 'blind_bore' and lookup['units'] == plan['analysis']['units'] == 'mm'
          and resources == plan['config']['automatic_sources'] and not unit_errors(plan['config']),
          '选择的孔表、来源行、单位或工件不符')
    _need(pre['allowed'] is True and pre['production_release'] is False and pre['simulation_only'] is True
          and pre['errors'] == [] and len(pre['items']) == 4, '缺少通过的四道试算预检')
    records = [i['record'] for i in pre['items']]
    _need([a['subtype'] for a in stages] == ['孔粗', '孔底', '孔侧']
          and len({a['native_sha256'] for a in stages}) == 1
          and len({q['name'] for q in records}) == 4
          and [q['axial_mode'] for q in records] == ['AxialDistance', 'LevelCount', 'AxialStepover', 'AxialStepover'],
          '未绑定粗铣、清底、孔侧和同源孔侧精修')
    for a, q in zip([*stages, stages[-1]], records):
        f = a['parameter_source']
        _need(a['template'] == f['template'] == 'DK-45' and 'equivalent' not in a
              and a['nx_builder'] == _BUILDER and a['process_type'] == f['process_type'] == '13'
              and a['subtype'] == f['subtype'] == q['subtype']
              and a['tool'] == f['tool_name'] == q['tool'] and bores.uid(a) == q['tool_id']
              and q['kind'] == 'flat' and type(q['flutes']) is int and q['flutes'] > 0
              and finite_number(q['radius']) and q['radius'] == 0 and not unit_errors(q)
              and not unit_errors(f) and all(float(f[k]) == -1 for k in ('cut_feed', 'spindle_rpm')),
              '母版、继承、刀具或原表单位不符')
    route = digest([selection, stages, row['feature_id'], plan['analysis']['bounds'],
                    plan['config']['mcs_origin'], records])
    return deepcopy(row), deepcopy(records), route


def sources(plan, request, selection, test, mode, reference):
    """Same inputs in two different batch directories. Never open paths from a receipt."""
    table, line = selection
    _need(type(line) is int and line > 0, '缺少孔表来源行')
    resources = {k: v['sha256'] for k, v in plan['workbench_binding']['resources'].items()}
    _need(resources['hole'] == table == test['target'] and 'tool_library' in resources
          and test['key'] == table[:12] + '_' + str(line)
          and Path(request['part']).name == test['part'], '来源表、工件或刀库未绑定')
    if 'bore_feed' in test:
        option = test['bore_feed']
        _need(option['mode'] == mode and type(option['line']) is int and option['line'] == line
              and option.get('probe_sha256') == reference,
              '批处理试算模式、行号或对照摘要与显式上下文不符')
    hashes = {k: request[k] for k in ('part_sha256', 'manifest', 'script')}
    hashes['implementation_sha256'] = plan['implementation_sha256']
    _need(all(type(h) is str and re.fullmatch('[0-9a-f]{64}', h)
              for h in (*resources.values(), *hashes.values())), '输入零件、清单、脚本或资源摘要不完整')
    case = {k: v for k, v in test.items() if k != 'bore_feed'}
    return dict(hashes, resources=resources, line=line, case_sha256=digest(case))


def batch_id(request, folder):
    argv = request['argv']
    _need(isinstance(argv, list) and argv[2:3] == ['-args'] and argv[7:9] == ['0', '1']
          and all(type(s) is str and s for s in argv[5:7]), '仅允许可定位的单件隔离批次')
    folder = folder.resolve()
    _need(len(folder.parents) >= 5 and folder.name.startswith('XC_')
          and folder.parents[1].name == 'reports' and folder.parent.name == 'Current'
          and folder.parents[3].name == 'output' and folder.parents[3] == Path(argv[6])
          and folder.parents[4] / 'suite.json' == Path(argv[5])
          and Path(request['part']).parent == Path(argv[4]), '输入批次和当前报告目录不符')
    # Different XC_* reports under one batch root are never independent trials.
    return digest(str(folder.parents[4]).casefold())


def read_exports(folder, names):
    """Only fixed names below the current report, with bounded reads even on short files."""
    _need(len(names) == len(set(names)) == 4 and all(re.fullmatch('[A-Za-z0-9_]+', s) for s in names)
          and not set(names).intersection(('original', 'cleanup', 'advanced', 'repeated')), '刀位工序名异常')
    root = folder.resolve()
    trial_dir = root / 'bore_feed'
    paths = {key: root / (key + '.cls') for key in (*names, 'original', 'cleanup')}
    paths.update(advanced=trial_dir / 'advanced.cls', repeated=trial_dir / 'after_advanced.cls')
    files = {}
    for key, path in paths.items():
        _need(path.resolve() == path and path.is_file(), '缺少本批刀位或路径越界 ' + key)
        with path.open('rb') as stream:
            data = stream.read(8 * 1024 * 1024 + 1)
        _need(0 < len(data) <= 8 * 1024 * 1024, '刀位为空或超限 ' + key)
        files[key] = data
    return files


def _tags(ctx):
    tags = [op.Tag for op in ctx['setup'].CAMOperationCollection]
    _need(len(set(tags)) == len(tags) and all(type(t) is int and t > 0 for t in tags), '工序标识缺失或重复')
    return set(tags)


class ParameterIssue(ValueError):
    """Structured failure for the enclosing rollback recorder, without NX objects."""
    def __init__(self, code, source, **facts):
        self.diagnostic = dict(code=code, source=source, **facts)
        detail = json.dumps(self.diagnostic, allow_nan=False, separators=(',', ':'))
        super().__init__('孔铣名义值试算 · ' + detail)


def _indices(active, source, facts, rows=None):
    # bool, 17.0 and an int subclass must not silently alias an integer UF key.
    positions, types, bad = {}, {}, []
    for i, key in enumerate(active):
        kind = type(key).__name__
        types[kind] = types.get(kind, 0) + 1
        if type(key) is not int:
            bad.append([i, kind])
        else:
            positions.setdefault(key, []).append(i)
    repeats = {str(k): where for k, where in positions.items() if len(where) > 1}
    if bad or repeats:
        facts.update(duplicates=repeats, types=types, non_integer=bad, unique_ints=len(positions))
        code = 'non_integer_index' if bad else 'duplicate_enumeration'
        if rows is None:
            # A repeated integer in an index list has no associated value or
            # returned UF type. Never query an unvalidated index to explain it.
            facts['expected_uf_types'] = {k: _TYPES.get(int(k)) for k in repeats}
        else:
            code = 'non_integer_index' if bad else 'duplicate_readback'
            conflicts = []
            uf_types = {}
            for key, where in repeats.items():
                uf_types[key] = [rows[i].get('type') for i in where]
                if any(digest(rows[i]) != digest(rows[where[0]]) for i in where[1:]):
                    conflicts.append(int(key))
            facts.update(conflicts=conflicts, uf_types=uf_types)
            if conflicts:
                code = 'conflicting_readback'
        raise ParameterIssue(code, source, **facts)
    return set(positions)


def _ids(pair, fixed=False, *, operation=None):
    # NX 2412 uf_param.h 195-232. Required is length=count, inherited
    # has a fixed-capacity output. Never inspect the unused inherited tail.
    source = 'AskInheritedParams' if fixed else 'AskRequiredParams'
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        raise ParameterIssue('invalid_pair', source, operation=operation, pair_type=type(pair).__name__)
    count, ids = pair
    length = len(ids) if hasattr(ids, '__len__') else None
    facts = dict(operation=operation, count=count if type(count) is int else None, length=length,
                 count_type=type(count).__name__, buffer_type=type(ids).__name__)
    if (type(count) is not int or length is None or not 0 <= count <= length
            or (not fixed and count != length) or (fixed and length > 1200)
            or not hasattr(ids, '__getitem__')):
        raise ParameterIssue('invalid_count_or_buffer', source, **facts)
    return _indices((ids[i] for i in range(count)), source, facts)


def _check_readback(native, name):
    # WorkbenchProcess.inventory projects one row per UF key. A second
    # evidence row (even identical) cannot be erased by a dict assignment.
    facts = dict(operation=name, count=len(native), length=len(native))
    _indices((p['id'] for p in native), 'native', facts, rows=native)


def _compare_nominal(actual, expected, source, code, operation):
    _need(len(actual) == len(expected) == len(_NOMINAL), '名义值数量不符')
    for key, seen, want in zip(_NOMINAL, actual, expected):
        if seen != want:
            raise ParameterIssue(code, source, operation=operation, index=key, expected=want, actual=seen,
                                 expected_type=type(want).__name__, actual_type=type(seen).__name__)


def _native(api, tag, operation=None):
    from WorkbenchProcess import _FEEDS as supported
    required = _ids(api.AskRequiredParams(tag), operation=operation)
    inherited = _ids(api.AskInheritedParams(tag), True, operation=operation)
    _need(required.intersection(supported) == set(_FEEDS) and required.issuperset(_TYPES)
          and required.issuperset(_REQUIRED),
          '缺少已确认的进给或驱动字段，禁止试读未声明的构建器')
    for key, kind in _TYPES.items():
        actual = api.AskParamAttributes(key).Type
        if str(actual) != str(kind):
            raise ParameterIssue('uf_type_conflict', 'AskParamAttributes', operation=operation,
                                 index=key, expected=kind, actual=str(actual), actual_type=type(actual).__name__)
    raw = {k: api.AskIntValue(tag, k) for k in _INTS}
    raw.update({k: api.AskDoubleValue(tag, k) for k in (4003, 4004, 4005, 4011, 4012)})
    raw.update({k: api.AskStrValue(tag, k) for k in (4009, 4010)})
    _need(all(type(raw[k]) is int for k in _INTS)
          and all(finite_number(raw[k]) for k in (4003, 4004, 4005, 4011, 4012))
          and raw[4013] == 1 and raw[4009] == raw[4010] == ''
          and all(raw[k] == 0 for k in (201, 4008, 4011, 4012, 4014, 4015, 7200, 19800))
          and not inherited.intersection((17, 4003, 4004, 4005, 4008)),
          '转速、补偿、优化、覆盖值或进给继承未核实')
    return raw, inherited, sorted(required)


def _tool(ctx, nx, api, op, q):
    uid = q['tool_id']
    tool = ctx['tools'][uid]
    matches = [t for t in ctx['tool_readback'] if t['source_id'] == uid]
    _need(len(matches) == 1, '缺少唯一刀具回读')
    spec, = matches
    params, meta = spec['parameters'], spec['source_metadata']
    _need(tool.Tag == spec['tag'] == op.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag
          and tool.Name == spec['name'] and spec['source_name'] == q['tool'] and meta['source_id'] == uid
          and not unit_errors(spec) and not unit_errors(params) and not unit_errors(meta),
          '工序与原表刀具不符')
    teeth = api.AskIntValue(tool.Tag, 1017)
    _need(all(type(n) is int and n == q['flutes'] for n in
              (teeth, meta['flute_count'], params['TlNumFlutesBuilder'])), '刃数与原刀具不符')
    for key, field, param in ((1000, 'd', 'TlDiameterBuilder'), (1001, 'length', 'TlHeightBuilder'),
                              (1002, 'fl', 'TlFluteLnBuilder')):
        _need(_positive(api.AskDoubleValue(tool.Tag, key)) == _positive(q[field]) == _positive(params[param]),
              '原刀具尺寸冲突 UF%d' % key)
    shape = [api.AskDoubleValue(tool.Tag, k) for k in (1003, 1004, 1005, 1008)]
    _need(all(finite_number(n) and n == 0 for n in (*shape, params['TlCor1RadBuilder'])),
          '未核实直刃平底刀')
    numbers = [params['TlNumberBuilder'], params['TlAdjRegBuilder']]
    _need(all(type(n) is int and n > 0 for n in numbers), '缺少刀号或补偿号')
    return tool.Name, tool.Tag, numbers


def _feed_snapshot(fb, nx, raw, inherited):
    from WorkbenchProcess import _FEEDS as supported, _UNITS
    _need(type(fb.SpindleRpmToggle) is int and fb.SpindleRpmToggle == 1
          and fb.OptimizeFeedRateWhenGenerating is False, '主轴未启用或生成时进给优化未排除')
    for k, field in ((4008, fb.SpindleModeBuilder), (4005, fb.SpindleRpmBuilder),
                     (4003, fb.SurfaceSpeedBuilder), (4004, fb.FeedPerToothBuilder)):
        _need(field.InheritanceStatus is False, '名义值或固定转速不可独立核对 UF%d' % k)
        if k == 4008:
            _need(type(field.Value) is int and field.Value == 0, '仅支持固定转速')
        elif k == 4005:
            _need(_positive(field.Value) == raw[k], '主轴转速与 UF4005 不符')
    # Only the eight feeds present on this operation, not every generic slot.
    for key in _FEEDS:
        field = getattr(fb, 'Feed' + supported[key] + 'Builder')
        rate, unit = field.Value, field.Unit
        _need(field.InheritanceStatus is (key in inherited) and finite_number(rate) and rate >= 0
              and str(unit) in ('1', '3', '4'), '进给数值、模式或继承冲突 UF%d' % key)
        if key == 17:
            _need(unit == nx.CAM.FeedRateUnit.PerMinute and str(unit) == '1' and rate > 0,
                  '切削进给须为每分钟正值')
        raw[key] = [rate, _UNITS[str(unit)]]
    return [_positive(fb.SurfaceSpeedBuilder.Value), _positive(fb.FeedPerToothBuilder.Value)]


def _snapshot(ctx, nx, b, op, q, ev, persisted, phase='initial'):
    import WorkbenchCsvBores as bores
    _need(type(b).__name__ == _BUILDER and op.Name == q['name'] and op.AskPathExists() is False
          and op.OwningPart.Tag == ctx['part'].Tag, '构建器未绑定本次无刀路工序')
    edited = b.GetObject()
    _need(edited is not None and edited.Tag == op.Tag, '构建器编辑对象与新工序不符')
    units = op.OwningPart.PartUnits
    _need(type(units) not in (bool, float) and units == nx.BasePart.Units.Millimeters, '仅支持毫米部件')
    api = nx.UF.UFSession.GetUFSession().Param
    raw, inherited, required = _native(api, op.Tag, q['name'])
    name, tool_tag, numbers = _tool(ctx, nx, api, op, q)
    nominal = _feed_snapshot(b.FeedsBuilder, nx, raw, inherited)
    old = [raw.pop(k) for k in _NOMINAL]
    if persisted:
        _compare_nominal(nominal, old, phase, 'builder_uf_conflict', q['name'])
    expected = bores.effective(ev)
    for key, value, source, field in ((4005, raw[4005], 'spindle_rpm', 'rpm'), (17, raw[17][0], 'cut_feed', 'feed')):
        prior, planned = _positive(expected[source]), _positive(q[field])
        if not value == prior == planned:
            raise ParameterIssue('driver_conflict', phase, operation=q['name'], index=key,
                                 actual=value, inherited=prior, planned=planned)
    step = bores.step(b, nx, ev)
    if q['axial_mode'] == 'LevelCount':
        _need(ev['depth_control'] == 'LevelCount' and type(step) is int and step == 1, '孔底单层依据不符')
    else:
        _need(step == q['stepdown'] and ev['depth_control'] == {
            'AxialDistance': 'HelicalAndSpiral', 'AxialStepover': 'AxialStepover'}[q['axial_mode']],
            '轴向驱动或切深不符')
    cp = b.CuttingParameters
    stock = [cp.PartStock.Value, cp.BottomStock.Value, cp.TopOffset.Distance, cp.BottomOffset.Distance]
    _need(all(finite_number(v) for v in stock) and stock == [
        q['wall_stock'], q['floor_stock'], float(expected['top_offset']), float(expected['bottom_offset'])]
        and b.CollisionCheck is True and b.NonCuttingBuilder.CollisionCheck is True, '留量、偏置或检查设置变化')
    drivers = dict(tool=name, uid=q['tool_id'], d=q['d'], z=q['flutes'], step=step, stock=stock, required=required,
                   numbers=numbers, pattern=ev['depth_control'], prior=ev['prior'],
                   inherited=sorted(inherited.intersection(_TYPES)),
                   values={str(k): v for k, v in raw.items()})
    return deepcopy(drivers), nominal, tool_tag


def _target(drivers):
    n = _positive(drivers['values']['4005'])
    feed = _positive(drivers['values']['17'][0])
    return [_positive(math.pi * drivers['d'] * n / 1000.), _positive(feed / n / drivers['z'])]


def _check_control(control, expected):
    _need(isinstance(control, dict) and control.get('mode') == 'probe' and digest(control) == expected
          and control.get('production_release') is False and control.get('simulation_only') is True
          and control.get('reference') is None and len(control.get('shots', [])) == len(control.get('native', [])) == 4
          and len(control.get('paths', {})) == 8 and all(s['before'] == s['after'] for s in control['shots']),
          '缺少摘要绑定的只读对照，拒绝同步')
    _need(set(control['paths']) == {'original', 'cleanup', 'advanced', 'repeated', *(s['name'] for s in control['shots'])}
          and control['paths']['cleanup'] == control['paths']['repeated']
          and all(type(h) is str and re.fullmatch('[0-9a-f]{64}', h) for h in
                  [control['route'], *control['paths'].values(), *control['native']]),
          '只读对照的四道工序、参数或刀位摘要不完整')


def check_batch_control(control, batch, sources, root, test):
    """Require the externally pinned, completed batch format before any new operation."""
    keys = ('batch', 'input_sha256', 'suite_sha256', 'plan_sha256', 'preflight_sha256', 'prepath_sha256',
            'trial_report_sha256', 'parameters_sha256', 'stages_sha256', 'replay_sha256')
    _need(all(type(control.get(k)) is str and re.fullmatch('[0-9a-f]{64}', control[k]) for k in keys)
          and control['batch'] != batch and digest(control['sources']) == digest(sources),
          '同步必须使用同源且已完整封存的另一批只读对照')
    option = test.get('bore_feed', {})
    if 'probe_batch' in option:
        name = option['probe_batch']
        _need(isinstance(name, str) and re.fullmatch('[A-Za-z0-9_-]+', name)
              and digest(str(root.parent / name).casefold()) == control['batch'], '指定对照与封存批次不符')


class Trial:
    """Attach just before creating the four operations. Discard on any failure."""

    def __init__(self, ctx, nx, plan, pre, *, selection, mode='probe', control=None, expected_sha256=None):
        _need(mode in ('probe', 'sync') and nx.Session.GetSession().IsBatch is True
              and ctx.get('planar_probe') is True and callable(ctx.get('before_path'))
              and ctx['part'].Tag == plan['analysis']['part_tag']
              and ctx['slot_resources'] == plan['workbench_binding']['resources'] == ctx['cfg']['automatic_sources'],
              '仅限已绑定原表和算前预检的隔离批处理')
        self.row, self.records, self.route = _scope(plan, pre, selection)
        self.preflight = hashlib.sha256(json.dumps(pre, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        if mode == 'sync':
            _check_control(control, expected_sha256)
            _need(control['route'] == self.route and [s['name'] for s in control['shots']] ==
                  [q['name'] for q in self.records], '批次原表、工件或排程与对照不一致')
        else:
            _need(control is None and expected_sha256 is None, '只读对照不接受同步参数')
        self.mode = mode
        self.control = deepcopy(control)
        self.reference = expected_sha256
        self.part = ctx['part'].Tag
        self.existing = _tags(ctx)
        self.shots = []
        self.pending = None
        self.phase = 'ready'

    def prepare(self, ctx, nx, b, op, ev, *, inherit):
        """After normal configuration and before commit. No commit or rollback here."""
        _need(self.phase == 'ready' and len(self.shots) < 4, '重复同步或提交复核未完成')
        self.phase = 'failed'
        i = len(self.shots)
        q = self.records[i]
        _need(inherit is True and ev['name'] == q['name'] and ev['builder'] == _BUILDER
              and ev['feature'] == self.row['feature_id'] and ev['tool'] == q['tool_id']
              and ev['source'] == self.row['stages'][min(i, 2)] and not ev.get('retained')
              and ev.get('derived_from') == (self.records[2]['name'] if i == 3 else None),
              '工序顺序、母版或继承事件错误')
        _need(nx.Session.GetSession().IsBatch is True and ctx['part'].Tag == self.part
              and op.Tag not in self.existing and _tags(ctx) == self.existing | {op.Tag},
              '未证明是本次唯一新增工序')
        if i == 3 and self.control:
            _need(ev['parent_clsf_sha256'] == self.control['paths'][ev['derived_from']], '孔侧父刀位已变化')
        drivers, before, tool_tag = _snapshot(ctx, nx, b, op, q, ev, True)
        target = _target(drivers)
        shot = dict(name=q['name'], drivers=drivers, before=before, after=before)
        if self.mode == 'sync':
            _need(digest(shot) == digest(self.control['shots'][i]), '同步前原始值或驱动与对照不符')
            if not all(map(_same, before, target)):
                # NX 2412 CAM_FeedsBuilder.hxx. Never drive the spindle from
                # surface speed, nor write FeedCut, RPM, units or inheritance.
                fb = b.FeedsBuilder
                fb.RecalculateData(nx.CAM.FeedsBuilder.RecalculateBasedOn.SpindleSpeed)
                current = self._verify(ctx, nx, b, op, ev, shot, tool_tag, False, 'recalculate')
                for j, key in enumerate(_NOMINAL):
                    if _same(current[j], target[j]):
                        continue
                    field = fb.SurfaceSpeedBuilder if key == 4003 else fb.FeedPerToothBuilder
                    field.Value = target[j]
                    current = self._verify(ctx, nx, b, op, ev, shot, tool_tag, False, 'write_UF%d' % key)
                    if not _same(current[j], target[j]):
                        raise ParameterIssue('write_conflict', 'write_UF%d' % key, operation=q['name'],
                                             index=key, expected=target[j], actual=current[j])
                for key, actual, wanted in zip(_NOMINAL, current, target):
                    if not _same(actual, wanted):
                        raise ParameterIssue('write_conflict', 'before_commit', operation=q['name'],
                                             index=key, expected=wanted, actual=actual)
                shot['after'] = current
        self.pending = (op.Tag, tool_tag, shot)
        self.phase = 'commit'

    def _verify(self, ctx, nx, b, op, ev, shot, tool_tag, persisted, phase):
        q = self.records[len(self.shots)]
        drivers, stored, tag = _snapshot(ctx, nx, b, op, q, ev, persisted, phase)
        old = shot['drivers']
        if tag != tool_tag or digest(drivers) != digest(old):
            changed = [k for k in drivers if digest(drivers[k]) != digest(old[k])]
            keys = [int(k) for k in drivers['values'] if digest(drivers['values'][k]) != digest(old['values'][k])]
            raise ParameterIssue('driver_conflict', phase, operation=q['name'], changed=changed,
                                 indices=keys, tool_changed=tag != tool_tag)
        for key, v, prev, want in zip(_NOMINAL, stored, shot['before'], _target(drivers)):
            if v != prev and not _same(v, want):
                raise ParameterIssue('write_conflict' if phase.startswith('write_') else 'nominal_conflict',
                                     phase, operation=q['name'], index=key, before=prev, expected=want, actual=v)
        return stored

    def verify(self, ctx, nx, b, op, ev):
        """Read a fresh post-commit builder supplied by the creator."""
        _need(self.phase == 'commit', '缺少本次提交前证据')
        self.phase = 'failed'
        op_tag, tool_tag, shot = self.pending
        _need(op.Tag == op_tag and ctx['part'].Tag == self.part, '提交目标变化')
        persisted = self._verify(ctx, nx, b, op, ev, shot, tool_tag, True, 'post_commit')
        _compare_nominal(persisted, shot['after'], 'post_commit', 'persistence_conflict', shot['name'])
        self.existing.add(op_tag)
        self.shots.append(shot)
        self.pending = None
        self.phase = 'ready'

    def finish(self, state, files):
        """Bind individual, grouped, advanced and repeated CLSF before saving."""
        _need(self.phase == 'ready' and len(self.shots) == 4, '四道提交验收不完整')
        self.phase = 'failed'
        paths, missing = check_paths(self.shots, state, files, self.preflight)
        if self.control:
            _need(paths == self.control['paths'], '同步导致刀位字节变化，整批回退')
        self.phase = 'done'
        return dict(mode=self.mode, route=self.route, reference=self.reference, paths=paths,
                    standard_spindle_missing=missing,
                    shots=deepcopy(self.shots), production_release=False, simulation_only=True)


def check_paths(shots, state, files, preflight):
    """Re-read all eight raw exports. Both modes use the same byte and motion checks."""
    from WorkbenchSpindle import blocks
    names = [s['name'] for s in shots]
    events = [*state['csv_frame']['steps'], *state['auxiliary']]
    _need(state['production_release'] is False and state['operations'] == names
          and state['preflight_sha256'] == preflight and state['prepath_sha256']
          and state['original_operations'] == names[:3] and state['final_verification'] == 'cleanup'
          and [e['name'] for e in events] == names and all(e['retained'] is True for e in events)
          and events[-1]['parent_clsf_sha256'] == events[2]['clsf_sha256'], '最终工序清单或父刀位不符')
    paths, missing, individual, original, statements = {}, [], {}, {}, {}
    for key, keys, owner in ([(e['name'], [e['name']], e) for e in events] +
                             [('original', names[:3], state['original']), ('cleanup', names, state['cleanup'])]):
        content = files[key]
        _need(type(content) is bytes and 0 < len(content) <= 8 * 1024 * 1024, '缺少小刀位文件 ' + key)
        paths[key] = hashlib.sha256(content).hexdigest()
        _need(paths[key] == owner['clsf_sha256'], '刀位文件摘要不符 ' + key)
        sections = blocks(content.decode('gb18030').splitlines(), keys, False)
        active = None
        for name, section in sections.items():
            drivers = shots[names.index(name)]['drivers']
            _need(section['core'][0] == 'TOOL PATH/' + name + ',TOOL,' + drivers['tool']
                  and len(set(section['spindle'])) <= 1
                  and all(_same(n, drivers['values']['4005']) for n in section['rpm']),
                  '刀位刀具或主轴冲突 ' + name)
            _feed_words(section['core'], drivers['values']['17'][0])
            statements.setdefault(name, set()).update(section['spindle'])
            # NX can omit LOAD in a grouped export when the same tool stays
            # active. Verify modal identity before comparing the remaining words.
            load = 'LOAD/TOOL,%d,ADJUST,%d' % tuple(drivers['numbers'])
            words = section['core']
            loads = [s for s in words if s.startswith('LOAD/')]
            if loads:
                _need(loads == [load] and not any(s.startswith(('FROM/', 'GOTO/', 'CIRCLE/', 'CYCLE/'))
                      for s in words[:words.index(load)]), '刀号、补偿号或换刀位置不符 ' + name)
                active = (drivers['tool'], load)
            _need(active == (drivers['tool'], load), '缺少当前刀具或换刀依据 ' + name)
            core = [s for s in words if not s.startswith('LOAD/')]
            if key == name:
                individual[name] = core
            else:
                _need(core == individual[name], '逐道与整组刀位运动、进给或刀具不一致 ' + name)
                if key == 'original':
                    original[name] = words
                elif name in original:
                    _need(original[name] == words, '精修前后三道原始刀位变化 ' + name)
            if key == 'cleanup' and not section['rpm']:
                missing.append(name)
    paths.update(_spindles(shots, events, files, statements))
    return paths, missing


def _spindles(shots, events, files, statements):
    """The standard export can omit SPINDL. Require an independent explicit word."""
    from WorkbenchSpindle import blocks, compare, check_tools
    advanced = files.get('advanced')
    _need(type(advanced) is bytes and 0 < len(advanced) <= 8 * 1024 * 1024
          and files.get('repeated') == files['cleanup'], '缺高级刀位或重复导出的标准刀位变化')
    standard = files['cleanup'].decode('gb18030').splitlines()
    lines = advanced.decode('gb18030').splitlines()
    sections = blocks(lines, [s['name'] for s in shots], True)
    records, tools = [], []
    for shot, event in zip(shots, events):
        name, drivers = shot['name'], shot['drivers']
        values = drivers['values']
        rpm = sections[name]['rpm']
        _need(len(rpm) == 1 and statements[name] <= set(sections[name]['spindle'])
              and _same(rpm[0], values['4005'])
              and _same(event['actual']['spindle_rpm'], rpm[0])
              and _same(event['actual']['cut_feed'], values['17'][0]), '主轴或进给与工序、刀位不符 ' + name)
        records.append(dict(name=name, mode=values['4008'], toggle=values['4013'],
                            rpm=values['4005'], csv_rpm=event['actual']['spindle_rpm']))
        tools.append((name, drivers['tool'].upper(), *drivers['numbers']))
    compare(standard, lines, records)
    check_tools(standard, lines, tools)
    return {key: hashlib.sha256(files[key]).hexdigest() for key in ('advanced', 'repeated')}


def check_replay(doc, report):
    """Check the saved session's independent replay against each original export."""
    from WorkbenchCsvFrame import require_guard
    names = [s['name'] for s in report['shots']]
    _need(doc['scope'] == 'current_session_3d_replay' and doc['production_release'] is False
          and doc['reopened'] is False and doc['expected'] == names and set(doc['checks']) == set(names),
          '缺少本次四道独立回放')
    for shot in report['shots']:
        name = shot['name']
        check = doc['checks'][name]
        _need(check['source'] == name and check['parents'][2] == shot['drivers']['tool']
              and check['verified'] is check['passed'] is check['matched'] is check['path_unchanged'] is True
              and check['transient_mesh'] is check['production_release'] is False and check['original_codes'] == []
              and check['original_clsf'] == check['after_sha256'] == check['source_sha256'] == report['paths'][name],
              '独立回放、刀具或逐道刀位不符 ' + name)
        require_guard(dict(full=check, clsf_sha256=report['paths'][name]))


def _feed_words(lines, expected):
    """Evidence of an explicit metric rate, not a claim about every cutting move."""
    metric = found = False
    for line in lines:
        if not line.startswith('FEDRAT/'):
            _need(not re.match(r'\s*(?:SPINDL|FEDRAT)\b', line, re.IGNORECASE), '存在未识别的主轴或进给指令')
            continue
        word = line[7:]
        if word.startswith('MMPM,'):
            metric, word = True, word[5:]
        _need(metric and word.replace('.', '', 1).isdigit(), '刀位每分钟进给模式未核实')
        if _same(float(word), expected):
            found = True
    _need(found, '刀位缺少对应的切削进给')


def _pending_view(p, raw):
    """Keep all opaque UF entries pending. Only accept the existing typed witnesses."""
    from WorkbenchNativeEvidence import _DISPLAY, _DISPLAY_MORE, pending_reason
    key, view = p['id'], p.get('effective') or {}
    if key in (146, 1690, 7247):
        return pending_reason(p, raw) == 'inactive'
    fields = view.get('fields') or {}
    if view.get('status') != 'partial' or not fields:
        return False
    if key in _DISPLAY:
        return (p['type'] == 4 and view.get('via') == 'PathDisplayOptions'
                and all(fields.get(k) is not None for k in _DISPLAY[key] + _DISPLAY_MORE.get(key, ())))
    if key == 2034:
        return (p['type'] == 20 and view.get('via') == 'ChannelName' and type(fields.get('channel')) is str
                and isinstance(view.get('channel_ids'), list) and all(type(v) is str for v in view['channel_ids']))
    if key == 8100:
        roles = view.get('roles') or {}
        selected = [f for f in roles.get('faces', ()) if f['area'] == fields.get('area')]
        return (p['type'] == 20 and view.get('via') == 'GetFeatureGeometry'
                and fields.get('model_depth') is False and roles.get('feature_type') == raw.get(8101) == 'NXHOLE'
                and len(selected) == roles.get('selected_count') == 1 and selected[0]['uf_type'] == 16
                and selected[0]['sense'] == -1)
    return False


def _native_digest(op, shot, sync):
    from WorkbenchNativeEvidence import fixed_rpm_evidence, pending_counts
    row, native = op['record'], op['native']
    _check_readback(native, op['id'])
    drivers = shot['drivers']
    counts = pending_counts([op])
    _need(op['unresolved'] == [] and not (counts['read_failed'] or counts['blocked'])
          and op['assessment']['errors'] == [] and op['assessment']['production_release'] is False
          and row['builder'] == _BUILDER and row['name'] == shot['name']
          and row['tool'] == drivers['tool'] and row['tool_id'] == drivers['uid']
          and row['d'] == drivers['d'] and row['flutes'] == drivers['z'], '最终参数或刀具未绑定')
    proof = fixed_rpm_evidence(native, row)
    _need([proof['stored_vc'], proof['stored_fz']] == shot['after']
          and (not sync or (proof['speed_matches'] and proof['feed_matches'])), '最终储存值未通过名义复算')
    raw = {p['id']: p.get('value') for p in native}
    _need(type(raw.get(5765)) is int and raw[5765] == 0, '刀柄诊断未通过')
    # Keep the entire inventory, including unresolved entries. As in
    # WorkbenchDatum, NX session tags only retain their nullness and array
    # layout. UF7431 is an IPW timestamp. Tool and paths are bound separately.
    fields = {}
    for p in native:
        key, kind = p['id'], p['type']
        _need(type(p['inherited']) is bool and ('value' in p) != ('pending' in p), '缺少继承或回读依据')
        value = p.get('value')
        if key in _FEEDS:
            _need(p.get('via') == 'FeedsBuilder', '进给回读来源不符 UF%d' % key)
        if 'pending' in p or key in (5, 6, 7, 146, 1690, 2034, 7247, 8100):
            _need('pending' in p and _pending_view(p, raw), '待核原始参数缺少有效视图 UF%d' % key)
        else:
            _need(value is not None, '缺少原生参数 UF%d' % key)
        if key in _TYPES:
            _need(kind == _TYPES[key] and p['inherited'] is (key in drivers['inherited'])
                  and (key in _NOMINAL or value == drivers['values'][str(key)]),
                  '生成后驱动或继承变化 UF%d' % key)
        if key == 7431:
            _need(kind == 3 and p['name'] == 'IPW Affected Time' and type(value) is int, 'IPW 时间字段不明')
        if key in _NOMINAL or key == 7431:
            value = None
        elif kind == 9:
            _need(type(value) is int, '引用标识类型不符 UF%d' % key)
            value = bool(value)
        elif kind == 15:
            _need(type(value[0]) is int and value[0] == len(value[1]) and all(type(v) is int for v in value[1]),
                  '引用清单长度或类型不符 UF%d' % key)
            value = [value[0], list(map(bool, value[1]))]
        fields[key] = [kind, p['name'], p['inherited'], p.get('pending'), value, p.get('effective')]
    _need(sorted(fields) == drivers['required'] and fields.keys() >= _TYPES.keys() | _REQUIRED,
          '提交时与生成后的原生清单不符')
    _need([fields[k][4] for k in (1038, 1040)] == drivers['numbers'], '刀号或补偿号与最终回读冲突')
    return digest([row, fields, op.get('ncm')])


def seal(report, audit, *, control=None):
    """Bind final parameter readback. No allowance for unplanned control drift."""
    sync = report['mode'] == 'sync'
    _need(report['mode'] in ('probe', 'sync') and report['production_release'] is False
          and report['simulation_only'] is True and audit['production_release'] is False
          and len(report['shots']) == len(audit['operations']) == 4
          and [s['name'] for s in report['shots']] == [op['id'] for op in audit['operations']],
          '缺少完整试算参数回读')
    result = deepcopy(report)
    result['native'] = [_native_digest(op, shot, sync)
                        for op, shot in zip(audit['operations'], report['shots'])]
    if sync:
        _check_control(control, report['reference'])
        for key in ('route', 'paths', 'native', 'standard_spindle_missing'):
            _need(result[key] == control[key], '对照与试算不一致 ' + key)
        for current, prior in zip(result['shots'], control['shots']):
            _need(digest(dict(current, after=current['before'])) == digest(prior), '创建时驱动或初始值变化')
    else:
        _need(control is None and report['reference'] is None, '只读对照不应含候选引用')
        _check_control(result, digest(result))
    return result
