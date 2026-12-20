"""Offline v4 frame reader and ONE manually selected, evidence-pinned preset.

No NX/core/UI imports. resolve() returns integration data, never executes it.
Exact original subtype, named D8C lookup, caller-owned unresolved parameters.
"""
import copy
import csv
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/模圣零件编程示范配置.csv'
SOURCE_SHA256 = 'ca649a667f84c3ef7edf00c19214025832401247267f63902b3edf8e817a8845'
ORIGINAL_SOURCE = 'D:/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/模圣零件编程示范配置.csv'
TEMPLATE = ROOT / 'reference/MS_NXTOOLS/Template/Cam/PartAutoCam/ms_cam_frame.prt'
TEMPLATE_SHA256 = '7879a0d9049da3efd1a699b0e517d930428320a9cf28f9bfefc9a1e7e18c38ce'
PROFILE_ID = 'demo_open_slot_25_v4'
PROCESS_PROFILE_ID = 'demo_open_slot_25_tool_process_v4'
HEADERS = tuple('策略名称,调用模板,调用操作,加工类型,选面颜色,选面属性,刀具,刀具用途,自动选刀规则,参考刀具,刀具参数,切削参数,非切削参数,加工方法类型,区域面类型,底面类型,保护面类型,边界类型,修剪边界类型,检查体类型,切削层类型,进刀点类型,顶部偏置,底部偏置,侧余量,底余量,转速,进给,切深,步距'.split(','))
FIELDS = tuple('name template subtype process_type face_color face_attribute tool_name tool_use auto_tool_rule reference_tool tool_parameters cutting_parameters non_cutting_parameters method_type area_face_type floor_face_type protection_face_type boundary_type trim_boundary_type check_body_type cut_level_type entry_point_type top_offset bottom_offset side_stock floor_stock spindle_rpm cut_feed depth_per_cut stepover'.split())
KINDS = ('rough', 'steep_finish', 'floor_finish', 'shallow_finish')


class StrategyError(ValueError):
    """Malformed, changed, or explicitly unsupported input."""


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read_pinned(path, expected):
    path = Path(path)
    data = path.read_bytes()
    if _sha(data) != expected:
        raise StrategyError('source_sha256_mismatch: ' + str(path))
    return data


def _ref(path, sha256, **extra):
    return dict(path=str(Path(path).resolve()), sha256=sha256, **extra)


def parse_strategy_file(path=SOURCE, *, expected_sha256=None, encoding='gb18030'):
    """Read exact version=4 / 30-column MSFRAME format, preserving line identity.

    Reject other versions and 29/31/33-column rows instead of zip truncation.
    Recognition conditions are retained, never evaluated as a classifier.
    """
    path = Path(path).resolve()
    data = path.read_bytes()
    digest = _sha(data)
    if expected_sha256 is not None and digest != expected_sha256:
        raise StrategyError('source_sha256_mismatch: ' + str(path))
    try:
        lines = data.decode(encoding).splitlines()
    except UnicodeError as exc:
        raise StrategyError('invalid_source_encoding') from exc
    raw_lines = data.splitlines()
    result = dict(source=_ref(path, digest, encoding=encoding), version=None,
                  bound_tool_library=None, blocks=[], rows=[])
    block = None
    header_seen = False
    for line_number, line in enumerate(lines, 1):
        s = line.strip()
        if not s:
            continue
        if s.startswith('#'):
            if s.startswith('#策略名称,'):
                if tuple(next(csv.reader([s[1:]], strict=True))) != HEADERS:
                    raise StrategyError('unsupported_strategy_header at line %d' % line_number)
                header_seen = True
            continue
        try:
            cells = next(csv.reader([line], strict=True))
        except csv.Error as exc:
            raise StrategyError('invalid_csv at line %d' % line_number) from exc
        if cells[0].startswith('version='):
            if result['version'] is not None or cells != ['version=4']:
                raise StrategyError('unsupported_version at line %d' % line_number)
            result['version'] = 4
            continue
        if result['version'] != 4:
            raise StrategyError('version=4 required before data')
        if cells[0].startswith('绑定刀库='):
            if len(cells) != 1 or block is not None:
                raise StrategyError('invalid_library_binding')
            result['bound_tool_library'] = dict(raw=cells[0].split('=', 1)[1], line=line_number)
            continue
        if cells[0] == '[MSFRAME]':
            if block is not None and (block['recognition'] is None or not block['row_lines']):
                raise StrategyError('incomplete_frame_block')
            if len(cells) != 3 or len(cells[2].split('|')) != 2:
                raise StrategyError('invalid_frame_block at line %d' % line_number)
            system_type, subtype = cells[2].split('|')
            block = dict(line=line_number, name=cells[1], system_type=system_type,
                         subtype=subtype, recognition=None, row_lines=[])
            result['blocks'].append(block)
            header_seen = False
            continue
        if block is None:
            raise StrategyError('row_without_frame_block at line %d' % line_number)
        if block['recognition'] is None:
            if len(cells) != 16:
                raise StrategyError('recognition_requires_16_columns at line %d' % line_number)
            block['recognition'] = dict(line=line_number, cells=cells)
            continue
        if len(cells) != 30 or not header_seen:
            raise StrategyError('strategy_requires_exact_30_columns_and_header at line %d (got %d)' % (line_number, len(cells)))
        row = dict(source=_ref(path, digest, line=line_number, block_line=block['line'],
                              row_sha256=_sha(raw_lines[line_number - 1])),
                   block_name=block['name'], system_type=block['system_type'],
                   frame_subtype=block['subtype'], raw_line=line, cells=cells,
                   fields=dict(zip(FIELDS, cells)))
        row['id'] = '%s:%d:%d' % (digest, block['line'], line_number)
        result['rows'].append(row)
        block['row_lines'].append(line_number)
    if result['version'] != 4 or not result['rows'] or block['recognition'] is None or not block['row_lines']:
        raise StrategyError('empty_or_incomplete_v4_strategy')
    return result


def _number(raw, *, zero_allowed=False, unit=None):
    result = dict(raw=raw, status='unsupported', value=None, unit=unit)
    try:
        value = float(raw)
    except (ValueError, TypeError):
        return dict(result, reason='unresolved_literal_or_placeholder')
    if not math.isfinite(value) or value < 0 or (value == 0 and not zero_allowed):
        return dict(result, reason='special_or_nonphysical_value')
    return dict(result, status='literal', value=value)


def describe_row(row):
    """Physical literals and unresolved values separately; no tool-name inference."""
    f = row['fields']
    numbers = {key: _number(f[key], zero_allowed=key in ('side_stock', 'floor_stock'),
                           unit={'spindle_rpm': 'rpm', 'cut_feed': 'source_unspecified'}.get(key, 'source_unspecified'))
               for key in ('spindle_rpm', 'cut_feed', 'depth_per_cut', 'side_stock', 'floor_stock')}
    # Even a positive source step may be percentage/tool-dependent. Do not call it mm.
    numbers['stepover'] = dict(raw=f['stepover'], status='unsupported', value=None,
                              unit=None, reason='source_stepover_mode_not_resolved')
    automatic = not f['tool_name'] or '{' in f['tool_name'] or f['tool_name'].lower() == 'null'
    tool = dict(raw=f['tool_name'], name=None if automatic else f['tool_name'],
                status='unsupported' if automatic else 'literal_name_only',
                geometry_status='unsupported', reason='no_tool_geometry_inference_from_name')
    return dict(source=row['source'], id=row['id'], raw_line=row['raw_line'],
                cells=list(row['cells']), fields=dict(f), values=numbers, tool=tool,
                original_template=f['template'], original_subtype=f['subtype'])


TOOL_SOURCE = ROOT / 'reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/模圣零件自动编程示范刀库.ms'
TOOL_SHA256 = '17a86fd4b0b3d41776cb42d11243fa521827ac19bb1f367bd8d2347e3390eca4'
CUT_SOURCE = ROOT / 'reference/MS_NXTOOLS/Config/ms_cams_oper_params_config.txt'
CUT_SHA256 = '1c19774d5e7938e8c169b52ad3a93eebf5dcbe4ebe0921f40795260ad0cbb511'
CUT_FIELDS = tuple('name tool_name tool_number reference_tool cut_feed spindle_rpm side_stock floor_stock inner_tolerance outer_tolerance z_offset depth_per_cut stepover_type stepover_value cut_pattern cut_direction cut_order path_direction between_levels'.split())
VALUE_KEYS = ('spindle_rpm', 'cut_feed', 'depth_per_cut', 'stepover', 'finish_allowance')
DIMENSION_KEYS = {'tool_diameter': 'doubleToolDiameter', 'tool_length': 'doubleToolLength',
                  'flute_length': 'doubleFluteLength'}


def list_profiles():
    """Explicit manual row route; no geometric recognition or default cutting data."""
    manual = dict(profile_id=PROFILE_ID, label='原示范开放槽25 / 第83行 / D8C / 型腔开放',
                 block_line=75, row_line=83, tool_name='D8C', tool_diameter=8.0,
                 overridden_kinds=['rough'], selection='explicit_manual_row',
                 original_template='ms_cam_frame', original_subtype='型腔开放',
                 requires_current_values=list(DIMENSION_KEYS) + list(VALUE_KEYS))
    inherited = dict(manual, profile_id=PROCESS_PROFILE_ID,
                     label='原示范开放槽25 / D8C开粗 / 继承原始切削工艺')
    return [manual, inherited]


def _check_profile(profile_id):
    if profile_id not in (PROFILE_ID, PROCESS_PROFILE_ID):
        raise StrategyError('unsupported_profile: ' + str(profile_id))


def lookup_profile_tool(profile_id=PROFILE_ID):
    """Exact named lookup, reusing the independently evidenced flat-tool adapter.

    No source-unit inference: caller explicitly interprets these dimensions as mm.
    The named child payload remains opaque, even when numbers look plausible.
    """
    _check_profile(profile_id)
    from ms_tool_library_reader import parse_bytes
    from xc_tool_presets import load_tools
    parsed = parse_bytes(_read_pinned(TOOL_SOURCE, TOOL_SHA256), str(TOOL_SOURCE))
    named = [r for r in parsed['records'] if r['name']['value'] == 'D8C']
    if len(named) != 1:
        raise StrategyError('missing_or_ambiguous_named_tool: D8C')
    flat = [t for t in load_tools(kind='flat') if t['name'] == 'D8C']
    if len(flat) != 1:
        raise StrategyError('named_tool_not_unique_resolved_flat: D8C')
    record, tool = named[0], copy.deepcopy(flat[0])
    if (tool['sha256'] != TOOL_SHA256 or tool['offset'] != record['offset']
            or tool['sourcekind'] != 'flat' or tool['type_code'] != 101
            or Path(tool['source']).resolve() != TOOL_SOURCE.resolve()):
        raise StrategyError('tool_adapter_source_identity_mismatch')
    fields = record['fields_by_memory_offset']
    expected = dict(zip(DIMENSION_KEYS, (fields['1B0']['value'], fields['268']['value'], fields['2B0']['value'])))
    for key, value in expected.items():
        if tool['values'][DIMENSION_KEYS[key]] != value:
            raise StrategyError('tool_adapter_dimension_mismatch: ' + key)
    if fields['1D0']['value'] != 0 or not all(math.isfinite(v) and v > 0 for v in expected.values()) or expected['tool_length'] < expected['flute_length']:
        raise StrategyError('invalid_flat_tool_dimensions')
    children = [c for c in record['children'] if c['label']['value'] == '开粗']
    if len(children) != 1:
        raise StrategyError('missing_or_ambiguous_tool_parameters: 开粗')
    child = copy.deepcopy(children[0])
    child.update(status='unsupported', reason='76_byte_child_payload_semantics_unresolved',
                 schema='I,S,8x64-bit,3x32-bit; numeric business fields unproven',
                 resolved_values={}, numeric_sha256=_sha(bytes.fromhex(child['numeric_raw_hex'])))
    tool.update(dimensions=expected, corner_radius=fields['1D0']['value'],
                named_tool_parameters=child,
                library_policy='explicit_manual_demonstration_library; original MSaaa precedence unresolved')
    return tool


def inspect_cutting_presets():
    """Inspect exact 19-column text, without matching other tools onto D8C.

    Source comments define step mode 1=constant, 2=tool percent. This inspection
    does not apply any row; no D8C row exists in the pinned sample.
    """
    data = _read_pinned(CUT_SOURCE, CUT_SHA256)
    result = []
    for number, line in enumerate(data.decode('gb18030').splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        try:
            cells = [v.strip() for v in next(csv.reader([line], strict=True))]
        except csv.Error as exc:
            raise StrategyError('invalid_cut_preset_csv') from exc
        if len(cells) != 19:
            raise StrategyError('cut_preset_requires_exact_19_columns at line %d' % number)
        result.append(dict(source=_ref(CUT_SOURCE, CUT_SHA256, line=number), raw_line=line,
                           cells=cells, fields=dict(zip(CUT_FIELDS, cells)),
                           matches_profile_tool=cells[1] == 'D8C', applied=False,
                           status='candidate_only' if cells[1] == 'D8C' else 'unsupported',
                           reason='manual_selection_required' if cells[1] == 'D8C' else 'tool_name_mismatch'))
    return result


def _current_number(values, key, zero_allowed=False):
    if key not in values or isinstance(values[key], bool) or not isinstance(values[key], (int, float)):
        raise StrategyError('current_numeric_value_required: ' + key)
    value = values[key]
    if not math.isfinite(value) or value < 0 or (value == 0 and not zero_allowed):
        raise StrategyError('invalid_current_value: ' + key)
    return value


def resolve(profile_id, tool_diameter, *, current_values=None, resolved_tool=None):
    """Manual original row83 route, with REQUIRED current inputs in core key names.

    current_values must supply D/L/FL and the five VALUE_KEYS. The manual
    profile retains cutting inputs; PROCESS_PROFILE_ID applies the qualified
    row83 named-child fields. No v043 case or default numbers are read.
    Optional resolved_tool is the caller's xc_tool_presets flat entry; if given,
    its identity, shape, units and dimensions must match the named D8C lookup.
    """
    _check_profile(profile_id)
    if isinstance(tool_diameter, bool) or not isinstance(tool_diameter, (int, float)) or not math.isfinite(tool_diameter):
        raise StrategyError('invalid_tool_diameter')
    if not isinstance(current_values, dict):
        raise StrategyError('current_values_required: unresolved source values cannot supply defaults')
    tool = lookup_profile_tool(profile_id)
    if tool_diameter != tool['dimensions']['tool_diameter']:
        raise StrategyError('named_tool_dimension_mismatch: tool_diameter')
    for key, expected in tool['dimensions'].items():
        if _current_number(current_values, key) != expected:
            raise StrategyError('named_tool_dimension_mismatch: ' + key)
    if resolved_tool is not None:
        if not isinstance(resolved_tool, dict):
            raise StrategyError('resolved_tool_identity_mismatch')
        for key in ('name', 'sha256', 'offset', 'index', 'sourcekind', 'type_code',
                    'interpretation_units', 'source_units', 'values', 'fields'):
            if key not in resolved_tool or resolved_tool[key] != tool[key]:
                raise StrategyError('resolved_tool_identity_mismatch: ' + key)
        if Path(resolved_tool.get('source', '')).resolve() != TOOL_SOURCE.resolve():
            raise StrategyError('resolved_tool_identity_mismatch: source')
    values = {k: _current_number(current_values, k, k == 'finish_allowance') for k in VALUE_KEYS}
    if values['stepover'] > tool_diameter or values['depth_per_cut'] > tool['dimensions']['flute_length']:
        raise StrategyError('current_cutting_value_exceeds_named_tool_dimension')
    doc = parse_strategy_file(SOURCE, expected_sha256=SOURCE_SHA256)
    chosen = next(r for r in doc['rows'] if r['source']['line'] == 83)
    f = chosen['fields']
    if chosen['source']['block_line'] != 75 or (f['template'], f['subtype'], f['tool_name'], f['tool_parameters']) != ('ms_cam_frame', '型腔开放', 'D8C', '开粗'):
        raise StrategyError('fixed_row_identity_mismatch')
    _read_pinned(TEMPLATE, TEMPLATE_SHA256)
    description = describe_row(chosen)
    description['original_template_file'] = _ref(TEMPLATE, TEMPLATE_SHA256)
    raw_fields = dict(spindle_rpm=['spindle_rpm'], cut_feed=['cut_feed'],
                      depth_per_cut=['depth_per_cut'], stepover=['stepover'],
                      finish_allowance=['side_stock', 'floor_stock'])
    provenance = {k: dict(source='current_input', applied_original_value=False,
                         reason='original_sentinel_and_named_child_unresolved',
                         original_raw={field: f[field] for field in raw_fields[k]}) for k in VALUE_KEYS}
    tool_process = None
    if profile_id == PROCESS_PROFILE_ID:
        from xc_tool_process import resolve_rough_fields
        applied, sources, tool_process = resolve_rough_fields(f, tool['named_tool_parameters'], tool_diameter)
        values.update(applied)
        provenance.update(sources)
    unresolved = [dict(kind='rough', field=k, **v, action='retain_current_input', source=chosen['source'])
                  for k, v in description['values'].items() if v['status'] == 'unsupported']
    unresolved += [dict(kind='rough', field='tool_parameters', raw='开粗', status='unsupported',
                        reason=tool['named_tool_parameters']['reason'], source=_ref(TOOL_SOURCE, TOOL_SHA256, offset=tool['named_tool_parameters']['offset'])),
                   dict(kind='rough', field='bound_tool_library', raw=doc['bound_tool_library']['raw'],
                        status='unsupported', reason='original_library_precedence_not_reconstructed; explicit_manual_demo_library'),
                   dict(kind='rough', field='geometry_and_inheritance', status='unsupported',
                        reason='original face selection, offsets and method rules not replayed')]
    if tool_process is not None:
        unresolved = [item for item in unresolved if item['field'] not in ('spindle_rpm', 'cut_feed','depth_per_cut','stepover','side_stock','floor_stock')]
        for item in unresolved:
            if item['field'] == 'tool_parameters':
                item.update(status='partially_resolved', reason='row83 spindle/feed/depth/step/side/floor resolved; other child slots unsupported')
    registered = ROOT / 'Application/templates/xc_ms_frame_v1.prt'
    registered_identity = dict(path=str(registered), sha256=_sha(registered.read_bytes()) if registered.is_file() else None,
                               file_exists=registered.is_file(), registration_verified_by_this_module=False)
    effective = dict(template='xc_ms_frame_v1', subtype=f['subtype'], values=values,
                     original_template=f['template'], original_subtype=f['subtype'],
                     original_template_file=_ref(TEMPLATE, TEMPLATE_SHA256), original_tool_name=f['tool_name'],
                     tool_name=f['tool_name'], tool=tool, tool_binding='exact_named_flat_dimensions_required',
                     template_policy='registered_copy_of_original_template; exact_original_subtype',
                     parameter_provenance=provenance, source=chosen['source'], native_generation_verified=False)
    if tool_process is not None:
        effective['tool_process'] = tool_process
    return dict(schema_version=2, profile_id=profile_id, selection='bounded_manual_original_row',
                per_kind={'rough': effective}, keep_core_defaults=list(KINDS[1:]),
                raw_operations={'rough': description}, unresolved=unresolved, unsupported=copy.deepcopy(unresolved),
                source_refs=[doc['source'], _ref(TOOL_SOURCE, TOOL_SHA256, record_index=tool['index'], offset=tool['offset'])],
                evidence=dict(original_source_path=ORIGINAL_SOURCE, source=doc['source'],
                              original_template=_ref(TEMPLATE, TEMPLATE_SHA256), registered_template=registered_identity,
                              tool_library=_ref(TOOL_SOURCE, TOOL_SHA256),
                              tool_geometry_evidence=str(ROOT / 'research/tool_library_v2/evidence.json'),
                              named_child=tool['named_tool_parameters'],
                              cutting_preset_alternative=inspect_cutting_presets()),
                requires=['caller explicitly interprets tool dimensions as mm',
                          'parent binds the resolved flat D8C geometry and exact 型腔开放 subtype',
                          'parent tests generation/readback; creation alone does not prove compatibility'],
                pure_config_ready=True, native_generation_verified=False, original_parameter_reconstruction=False,
                resolved_original_fields=list(tool_process['resolved_values']) if tool_process else [],
                whole_part_complete=False)


if __name__ == '__main__':
    # CLI is discovery-only: never invent current input values.
    print(json.dumps(list_profiles(), ensure_ascii=False, indent=2, allow_nan=False))
