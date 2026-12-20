"""Pure, bounded source process11/process17 contracts. No NX or file I/O.

Fresh CSV/library bytes bind identities. Parent supplies original-template and
tool readbacks plus a fresh, normalized +Z entry reference. The returned request
is an INDEPENDENT modern probe proposal, never permission to execute or evidence
of native equivalence. See research/phase23_strategy/ENTRY_11_17.md.
"""
import copy
import hashlib
import json
import math
import re

from ms_tool_library_reader import parse_bytes
from xc_hole_strategy import parse_hole_table

SCHEMA = 'xc.hole_entry_contracts.phase23.v1'


class EntryContractError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(code + ': ' + detail)


def _fail(code, detail):
    raise EntryContractError(code, detail)


def _num(v, key, *, positive=False):
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        _fail('INVALID_NUMBER', key)
    try:
        n = float(v)
    except (ValueError, OverflowError):
        _fail('INVALID_NUMBER', key)
    if not math.isfinite(n) or positive and n <= 0:
        _fail('INVALID_NUMBER', key)
    return n


def _integer(v, key):
    n = _num(v, key)
    if n != int(n):
        _fail('INVALID_INTEGER', key)
    return int(n)


def _text(v, key):
    if not isinstance(v, str) or not v.strip() or '\0' in v:
        _fail('MISSING_PROVENANCE', key)
    return v


def _sha(v):
    if not isinstance(v, str) or not re.fullmatch('[0-9a-f]{64}', v):
        _fail('INVALID_HASH', 'sha256')
    return v


def _digest(v):
    try:
        data = json.dumps(v, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=True, allow_nan=False).encode('ascii')
    except (TypeError, ValueError, OverflowError):
        _fail('INVALID_CONTEXT', 'finite JSON data required')
    return hashlib.sha256(data).hexdigest()


def legacy_target(process, *, cycle_type, specified_depth_mm=0,
                  side_stock_mm=0, cylinder_diameter_mm,
                  cone_large_diameter_mm=None):
    """Source writes, not an angle-corrected replacement for the source formula.

    First phase: O488 -> PT2PTP+308, O490/O4C0 -> PT2PTP+90.
    NX libcams 969020: mode1 => -value; 968D50: cycle5 => CSKDIA.
    Source17 consumes side_stock literally, including negative values.
    """
    p = _integer(process, 'process'); mode = _integer(cycle_type, 'cycle_type')
    if not 0 <= mode <= 13:
        _fail('INVALID_LEGACY_CYCLE', 'official PointToPoint CycleTypes range')
    d = _num(cylinder_diameter_mm, 'cylinder_diameter_mm', positive=True)
    s = _num(side_stock_mm, 'side_stock_mm')
    specified = _num(specified_depth_mm, 'specified_depth_mm')
    writes = {}
    if p == 11:
        if mode != 4:
            _fail('POINT_TEMPLATE_CYCLE_UNQUALIFIED', 'original point template must read cycle4')
        if specified <= 0:
            _fail('INVALID_POINT_DEPTH', 'literal specified depth must be positive')
        value = specified
        semantic = 'axial_distance'
        writes = {'O+488': 1, 'O+490': value}
        formula = 'row+5D0; source12D990; NX969020 multiplies by -1'
    elif p == 17:
        if cone_large_diameter_mm is not None:
            value = _num(cone_large_diameter_mm, 'cone_large_diameter_mm', positive=True) / 2
            if value * 2 <= d:
                _fail('INVALID_CONE', 'large diameter must exceed cylinder diameter')
            mode = 4
            semantic = 'axial_distance'
            formula = 'G+C0 / 2; side_stock unused in this cone branch'
        elif mode == 5:
            value = d + 2 * s
            semantic = 'csink_diameter'
            formula = 'G+38 + 2*row+5F8 (literal, no stock sentinel inheritance)'
        else:
            value = d / 2 + abs(s)
            mode = 4
            semantic = 'axial_distance'
            formula = 'G+38 / 2 + abs(row+5F8); no tool-angle correction'
        if not math.isfinite(value) or value <= 0:
            _fail('INVALID_TARGET', formula)
        writes = ({'O+4C0': value} if mode == 5 else
                  {'O+4B8': 4, 'O+488': 1, 'O+490': value})
    else:
        _fail('UNSUPPORTED_PROCESS', str(p))
    return dict(process=p, old_cycle_type=mode, target_semantic=semantic,
                value_mm=value, source_writes=writes, formula=formula,
                directed_tip_distance_mm=-value if semantic == 'axial_distance' else None)


def _tool(record, library, raw, tool_id, process):
    codes = tuple(x['value'] for x in record['integers_a'])
    expected = (0, 2, 0) if process == 11 else (0, 1, 1)
    if codes != expected:
        _fail('UNQUALIFIED_TOOL_FAMILY', 'point STD_DRILL / chamfer MILL_5 only')
    f = record['fields_by_memory_offset']
    value = lambda off: _num(f[off]['value'], 'tool+' + off)
    d, length, flute = [value(k) for k in ('1B0', '268', '2B0')]
    if not 0 < flute <= length or d <= 0:
        _fail('INVALID_TOOL_GEOMETRY', 'positive D and 0<FL<=L required')
    uf = {'1000': d, '1001': length, '1002': flute}
    if process == 11:
        angle = value('230')
        uf['1016'] = math.radians(angle)
        profile = 'std_drill_sharp'
        not_written = ['raw+240 does not write UF1053 for subtype0',
                       'source STD_DRILL branch does not overwrite all PRT profile defaults']
    else:
        if value('1D0') != 0 or value('248') != 0:
            _fail('UNQUALIFIED_MILL_PROFILE', 'bounded sharp MILL_5 requires R=0/taper=0')
        a = value('250')
        if not 0 < a < 90:
            _fail('INVALID_TOOL_ANGLE', 'MILL_5 tip angle')
        uf.update({'1003': 0.0, '1004': math.radians(a), '1005': 0.0})
        angle = 180 - 2 * a
        profile = 'mill5_sharp'
        not_written = ['raw+228 is not a tip-diameter write for MILL_5',
                       'MILL_5 is not MILL_CHAMFER or DRILL_COUNTERSINK']
    if not 0 < angle < 180:
        _fail('INVALID_TOOL_ANGLE', 'included angle')
    return dict(source_id=tool_id, source_sha256=library['sha256'],
                record_sha256=hashlib.sha256(raw[record['offset']:record['end_offset']]).hexdigest(),
                original_record=copy.deepcopy(record), codes=list(codes), profile=profile,
                original_tool_template=dict(template='mill_msbase',
                    subtype='DRILLING_TOOL' if process == 11 else 'MILL', creator_rva='0xBA8D0'),
                dimensions=dict(D=d, R=value('1D0'), L=length, FL=flute),
                included_angle_deg=angle, original_uf_writes=uf,
                caveats=not_written)


def plan_entry(row_id, *, source_bytes, source_path, library_bytes, library_path,
               tool_id, library_binding, source_template, target_template,
               geometry, native_tool):
    """Return a complete probe request or raise; never a partial executable row.

    geometry: scope_id/feature_id/capture_ref, axis, center_mm, diameter_mm,
      entry_edge_tag, closed_entry_circle, entry_form ('plain_cylinder' only).
    source_template: source_template/source_subtype, prt_path/prt_sha256,
      capture_ref, operation_type=450, cycle_type, phase=1.
    target_template: template='hole_making', subtype='DRILLING' or
      'COUNTERSINKING', prt_path/prt_sha256, capture_ref.
    native_tool: source_id, capture_ref, uf_type/uf_subtype, uf_values,
      profile, tip_diameter_mm=0, drive_point='SYS_CL_TIP', drive_offset_mm=0.
      STD_DRILL also requires profile_fields containing five explicit zeros
      (tip diameter/length, pilot diameter/length, corner radius).

    Plain +Z entry is the currently bounded modern route. Cone source formula
    is available separately in legacy_target; cone-reference alignment remains
    a different parent qualification, not inferred here from a diameter.
    """
    for name, value in (('library_binding', library_binding), ('source_template', source_template),
                        ('target_template', target_template), ('geometry', geometry), ('native_tool', native_tool)):
        if not isinstance(value, dict):
            _fail('MISSING_CONTEXT', name)
    table = parse_hole_table(source_bytes, source_path=source_path, interpretation_units='mm')
    matches = [r for r in table['rows'] if r['id'] == row_id]
    if len(matches) != 1:
        _fail('STALE_SOURCE_ROW', row_id)
    row = matches[0]; f = row['fields']; p = _integer(f['process_type'], 'process')
    if p not in (11, 17):
        _fail('UNSUPPORTED_PROCESS', str(p))
    if _integer(f['tool_use'], 'tool_use') != 101 or f['auto_tool_rule']:
        _fail('UNQUALIFIED_TOOL_SELECTION', 'exact named source tool/use101 without auto rule')
    if _integer(f['hole_segment'], 'hole_segment') not in (0, 1):
        _fail('UNQUALIFIED_SEGMENT', 'single entry segment required')
    library = parse_bytes(library_bytes, library_path)
    if not library.get('complete_structural_consumption'):
        _fail('INVALID_LIBRARY', 'full byte consumption required')
    bound = table['bound_tool_library']
    if bound and (library_binding.get('source_label') != bound['raw'] or
                  library_binding.get('library_sha256') != library['sha256']):
        _fail('LIBRARY_BINDING_REQUIRED', 'explicit original label to actual hash binding')
    _text(library_binding.get('reference'), 'library binding reference')
    records = [r for r in library['records'] if
               '%s:%s:%s' % (library['sha256'], r['index'], r['offset']) == tool_id]
    if len(records) != 1:
        _fail('STALE_TOOL_ID', tool_id)
    rec = records[0]
    if rec['name']['value'] != f['tool_name']:
        _fail('EXACT_TOOL_NAME_REQUIRED', 'name lookup only; dimensions never inferred from label')
    tool = _tool(rec, library, library_bytes, tool_id, p)
    numeric = {k: _num(f[k], k) for k in ('top_offset', 'specified_depth', 'bottom_offset',
               'spindle_rpm', 'cut_feed', 'depth_per_cut', 'side_stock', 'floor_stock')}
    # Common S/F sentinel/child paths need their existing resolver and a fresh
    # child/template context; this entry adapter qualifies the positive D6 rows.
    if numeric['spindle_rpm'] <= 0 or numeric['cut_feed'] <= 0:
        _fail('S_F_CONTEXT_REQUIRED', 'positive source literals only in this adapter')
    if p == 11 and numeric['depth_per_cut'] != 0:
        _fail('POINT_INCREMENT_CONTEXT_REQUIRED', 'source1479F0/old O498 route needs qualification')
    for t in (source_template, target_template):
        for k in ('prt_path', 'capture_ref'): _text(t.get(k), k)
        _sha(t.get('prt_sha256'))
    if (source_template.get('source_template'), source_template.get('source_subtype')) != (f['template'], f['subtype']):
        _fail('SOURCE_TEMPLATE_CONFLICT', 'original CSV template/subtype')
    if _integer(source_template.get('operation_type'), 'operation_type') != 450 or _integer(source_template.get('phase'), 'phase') != 1:
        _fail('LEGACY_CONTEXT_REQUIRED', 'original PointToPoint first phase')
    for k in ('scope_id', 'feature_id', 'capture_ref'): _text(geometry.get(k), k)
    if geometry.get('entry_form') != 'plain_cylinder' or geometry.get('closed_entry_circle') is not True:
        _fail('GEOMETRY_NOT_QUALIFIED', 'fresh closed plain cylinder entry only')
    axis = geometry.get('axis'); center = geometry.get('center_mm')
    if not isinstance(axis, (list, tuple)) or len(axis) != 3 or [_num(v, 'axis') for v in axis] != [0, 0, 1]:
        _fail('AXIS_NOT_QUALIFIED', 'only +Z')
    if not isinstance(center, (list, tuple)) or len(center) != 3:
        _fail('INVALID_CENTER', 'xyz required')
    center = [_num(v, 'center') for v in center]
    if _integer(geometry.get('entry_edge_tag'), 'entry_edge_tag') <= 0:
        _fail('INVALID_ENTRY_EDGE', 'fresh actual tag required')
    bore = _num(geometry.get('diameter_mm'), 'diameter_mm', positive=True)
    target = legacy_target(p, cycle_type=source_template['cycle_type'],
        cylinder_diameter_mm=bore, specified_depth_mm=numeric['specified_depth'],
        side_stock_mm=numeric['side_stock'])
    _text(native_tool.get('capture_ref'), 'tool readback capture_ref')
    if native_tool.get('source_id') != tool_id or native_tool.get('profile') != tool['profile']:
        _fail('TOOL_READBACK_CONFLICT', 'same source identity and qualified actual profile required')
    if [_integer(native_tool.get(k), k) for k in ('uf_type', 'uf_subtype')] != tool['codes'][1:]:
        _fail('TOOL_READBACK_CONFLICT', 'actual UF cutter family differs')
    values = native_tool.get('uf_values', {})
    for key, expected in tool['original_uf_writes'].items():
        if not math.isclose(_num(values.get(key), 'UF'+key), expected, abs_tol=1e-9, rel_tol=1e-9):
            _fail('TOOL_READBACK_CONFLICT', 'UF'+key)
    if (_num(native_tool.get('tip_diameter_mm'), 'tip diameter') != 0 or
        native_tool.get('drive_point') != 'SYS_CL_TIP' or
        _num(native_tool.get('drive_offset_mm'), 'drive offset') != 0):
        _fail('UNQUALIFIED_TOOL_PROFILE', 'sharp tip and zero-offset SYS_CL_TIP required')
    if p == 11:
        profile = native_tool.get('profile_fields', {})
        for key in ('TlTipDiameterBuilder', 'TlTipLengthBuilder', 'TlPilotDiaBuilder',
                    'TlPilotLengthBuilder', 'TlCor1RadBuilder'):
            if _num(profile.get(key), key) != 0:
                _fail('UNQUALIFIED_TOOL_PROFILE', 'bounded standard-drill profile requires zero '+key)
    tangent = math.tan(math.radians(tool['included_angle_deg']/2))
    if target['target_semantic'] == 'axial_distance':
        depth = target['value_mm']; entry_d = 2 * depth * tangent
        cycle = 'Drill'; subtype = 'DRILLING'
    else:
        entry_d = target['value_mm']; depth = entry_d / (2*tangent)
        cycle = 'Drill,Csink'; subtype = 'COUNTERSINKING'
    if not math.isfinite(depth) or not math.isfinite(entry_d):
        _fail('INVALID_TARGET', 'finite computed geometry required')
    if depth > tool['dimensions']['FL'] + 1e-9 or entry_d > tool['dimensions']['D'] + 1e-9:
        _fail('TOOL_REACH_EXCEEDED', 'target outside proven cutting cone / flute length')
    if p == 11 and entry_d > bore + 1e-9:
        _fail('POINT_OVERBORE', 'point cut exceeds final bore diameter')
    if p == 17 and entry_d < bore - 1e-9:
        _fail('CHAMFER_UNDERSIZE', 'source target is smaller than the real bore')
    if (target_template.get('template'), target_template.get('subtype')) != ('hole_making', subtype):
        _fail('MODERN_TEMPLATE_CONFLICT', 'explicit '+subtype+' template required')
    diagnostics = []
    if p == 17 and math.isclose(entry_d, bore, abs_tol=1e-9, rel_tol=0):
        diagnostics.append('ZERO_ADDED_CHAMFER_WIDTH: source row does not request a positive chamfer')
    result = dict(schema=SCHEMA, row=copy.deepcopy(row), tool=tool,
        source_target=target, source_template=copy.deepcopy(source_template),
        target_template=copy.deepcopy(target_template), geometry=copy.deepcopy(geometry),
        native_tool=copy.deepcopy(native_tool), library_binding=copy.deepcopy(library_binding),
        source_numeric_fields=numeric, diagnostics=diagnostics,
        proposal_ready=True, native_verified=False, original_equivalence_verified=False,
        request=dict(adapter='independent_source_entry', process=p, source_row_id=row_id,
            tool_source_id=tool_id, template='hole_making', subtype=subtype,
            cycle_type=cycle, axis=[0, 0, 1], center_mm=center,
            spindle_rpm=numeric['spindle_rpm'], feed_mm_min=numeric['cut_feed'],
            motion_output='MachineCycle', use_model_depth=False,
            drive_point='SYS_CL_TIP', drive_offset_mm=0,
            reference_policy='explicit_fresh_entry_plane', entry_plane_z_mm=center[2],
            axial_tip_depth_mm=depth, expected_tip_z_mm=center[2]-depth,
            cutting_diameter_at_entry_mm=entry_d,
            csink_diameter_mm=entry_d if cycle == 'Drill,Csink' else None,
            included_angle_deg=tool['included_angle_deg'],
            bottom_offset_mm=0, do_not_add_drill_tip_extension=True),
        native_acceptance=['reopen exact tool and operation/profile/reference/cycle fields',
            'one fresh per-op CLSF; Drill FEDTO must reproduce expected tip endpoint',
            'Csink requires CSKDIA/TLANGL and geometric endpoint, not FEDTO',
            'source field binding/order; no replaced or skipped 866/867/868',
            'parent native generation/gouge/persistence/atomic failure rollback'])
    result['contract_sha256'] = _digest(result)
    return result
