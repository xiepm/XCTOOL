"""Fresh original holder resources -> explicit, independently adapted assembly.

No NX imports/session access. The caller owns a native MillingToolBuilder (also
the base of DrillToolBuilder), transaction, Commit/Destroy and fresh readback.

load_catalog(directory=SOURCE_DIR, *, interpretation_units='mm')
prepare_assembly(*, tool_dimensions_mm, stickout_mm, holder_offset_mm,
                 gripper_id=None, extension_id=None, hilt_id=None,
                 extension_length_mm=None, shank_sections=None,
                 shank_start_mm=None, shank_source=None, directory=SOURCE_DIR)
apply_native(tool_builder, assembly, *, part_units, replace=False, tolerance=1e-6)
readback_native(tool_builder, assembly, *, part_units, tolerance=1e-6)

Evidence: original 224EA0/225770/225F40, assembly BF970; local UGOPEN
CAM_HolderSectionBuilder.hxx, CAM_ShankSectionBuilder.hxx and Python stubs.
Library B is degrees; UF_CUTTER_holder_section_s.taper is radians. The modern
header does NOT specify angle units. AddByUpperDiameter avoids an angle input;
GetAllParameters readback identifies degrees/radians from nonzero tapers. Zero
tapers cannot establish units. No assumption that all NX angle APIs agree.

Profile order is source append order: extension then gripper, bottom to top.
Explicit independent shank sections are separate from the holder, in supplied
bottom-to-top order, and have an explicit ProfileStartPosition. Original hilt
modern mapping is unsupported. UF1049 offset and geometric stickout are supplied
separately: this module does not invent a conversion between their references.

An apply failure after mutation requires caller rollback. Readback is of the
supplied builder, not proof of committed/reopened state or collision clearance.
"""
import copy
import hashlib
import json
import math
from pathlib import Path
import struct

SOURCE_DIR = Path(__file__).resolve().parent / 'reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement'
FILES = {'hilt': 'ToolHilt.ms', 'gripper': 'ToolGripper.ms', 'extension': 'ToolExtensionRod.ms'}
SCHEMA = 'xc.tool_assembly.v1'
MAX_RECORDS = 10000


class AssemblyError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(code + ': ' + message)


class NativeAssemblyError(AssemblyError):
    def __init__(self, code, message, *, mutation_started=False):
        self.mutation_started = mutation_started
        self.rollback_required = mutation_started
        super().__init__(code, message)


def _fail(code, message):
    raise AssemblyError(code, message)


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail('INVALID_NUMBER', name)
    try:
        result = float(value)
    except (OverflowError, ValueError):
        _fail('NONFINITE', name)
    if not math.isfinite(result):
        _fail('NONFINITE', name)
    return result


def _json_copy(value):
    try:
        return json.loads(json.dumps(value, allow_nan=False, ensure_ascii=False))
    except (ValueError, TypeError, OverflowError):
        _fail('INVALID_PROVENANCE', 'strict JSON required')


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def _profile(ld, length, angle, radius):
    ld, length, angle, radius = [_number(v, k) for v, k in
        zip((ld, length, angle, radius), ('lower diameter', 'length', 'angle', 'corner radius'))]
    if ld <= 0 or length <= 0 or abs(angle) >= 90 or radius < 0:
        _fail('INVALID_SECTION', 'positive diameter/length, |B|<90 and R>=0 required')
    upper = ld + 2 * length * math.tan(math.radians(angle))
    if not math.isfinite(upper) or upper <= 0 or radius > min(ld, upper) / 2 or radius > length:
        _fail('INVALID_SECTION', 'invalid upper diameter or oversized corner radius')
    return dict(lower_diameter_mm=ld, length_mm=length, taper_degrees=angle,
                upper_diameter_mm=upper, corner_radius_mm=radius,
                uf=dict(diameter=ld, length=length, taper=math.radians(angle), corner=radius))


def parse_resource(data, kind, *, source_path, interpretation_units='mm'):
    """Parse fresh bytes, retaining identities, raw numbers and record diagnostics.

    Structural corruption/nonfinite storage is rejected. Invalid finite section
    geometry remains visible in catalog diagnostics and cannot be selected.
    """
    if kind not in FILES or not isinstance(data, bytes) or not isinstance(source_path, str) or not source_path:
        _fail('INVALID_SOURCE', 'kind, bytes and source_path required')
    if interpretation_units != 'mm':
        _fail('UNSUPPORTED_UNITS', 'explicit millimetre interpretation required')
    pos = 0

    def take(n):
        nonlocal pos
        if pos + n > len(data):
            _fail('TRUNCATED_SOURCE', '%s at byte %d' % (kind, pos))
        value = data[pos:pos + n]
        pos += n
        return value

    def integer():
        return struct.unpack('<i', take(4))[0]

    def count(width):
        n = integer()
        if n < 0 or n > MAX_RECORDS or n * width > len(data) - pos:
            _fail('INVALID_COUNT', kind)
        return n

    def numbers(names):
        fields = {}
        for name in names:
            offset = pos
            raw = take(8)
            fields[name] = dict(offset=offset, raw_hex=raw.hex(),
                               value=_number(struct.unpack('<d', raw)[0], name))
        return fields

    def section():
        return numbers(('LD', 'L', 'UD', 'B', 'R'))

    version = integer()
    if version not in ((1, 2) if kind == 'hilt' else (1,)):
        _fail('UNSUPPORTED_VERSION', '%s version%d' % (kind, version))
    n = count(1)
    sha = hashlib.sha256(data).hexdigest()
    source = dict(path=source_path, sha256=sha, size=len(data))
    rows = []
    for index in range(n):
        start = pos
        name_start = pos
        raw_name = take(take(1)[0])
        try:
            name = raw_name.decode('gb18030')
        except UnicodeError:
            _fail('INVALID_NAME', '%s record%d' % (kind, index))
        if not name or '\0' in name:
            _fail('INVALID_NAME', 'empty/NUL resource name')
        row = dict(kind=kind, index=index, offset=start, source=copy.deepcopy(source),
                   name=name, name_field=dict(offset=name_start, raw_hex=raw_name.hex(),
                                              byte_length=len(raw_name)), fields={}, sections=[], errors=[])
        if kind == 'hilt':
            row['fields'] = numbers(('SD', 'SL', 'STL'))
            if version == 2:
                row['sections'] = [section() for _ in range(count(40))]
            row['errors'].append('UNRESOLVED_HILT_MODERN_SEMANTICS')
        elif kind == 'extension':
            row['sections'] = [section()]
        else:
            row['fields'] = numbers(('offset',))
            row['sections'] = [section() for _ in range(count(40))]
        if kind != 'hilt':
            if not row['sections']:
                row['errors'].append('EMPTY_PROFILE')
            for s in row['sections']:
                try:
                    p = _profile(*(s[k]['value'] for k in ('LD', 'L', 'B', 'R')))
                    if s['UD']['value'] <= 0 or abs(s['UD']['value'] - p['upper_diameter_mm']) > .01:
                        _fail('INCONSISTENT_UPPER_DIAMETER', 'UD differs from LD+2L*tan(B) by >0.01mm')
                except AssemblyError as exc:
                    row['errors'].append(exc.code)
        row.update(end_offset=pos, record_sha256=hashlib.sha256(data[start:pos]).hexdigest())
        row['id'] = '%s:%s:%d:%s' % (kind, sha, start, row['record_sha256'])
        row['supported'] = not row['errors']
        rows.append(row)
    if pos != len(data):
        _fail('TRAILING_BYTES', '%s has %d extra bytes' % (kind, len(data) - pos))
    return dict(kind=kind, version=version, source=source, records=rows,
                interpretation_units='mm', source_units_proven=False)


def load_catalog(directory=SOURCE_DIR, *, interpretation_units='mm'):
    """No cache; no research JSON. IDs change when original file bytes change."""
    root = Path(directory).resolve()
    libs = {k: parse_resource((root / file).read_bytes(), k, source_path=str(root / file),
                             interpretation_units=interpretation_units) for k, file in FILES.items()}
    return dict(schema=SCHEMA, directory=str(root), libraries=libs,
                records=[r for lib in libs.values() for r in lib['records']], native_verified=False)


def prepare_assembly(*, tool_dimensions_mm, stickout_mm, holder_offset_mm,
                     gripper_id=None, extension_id=None, hilt_id=None,
                     extension_length_mm=None, shank_sections=None,
                     shank_start_mm=None, shank_source=None, directory=SOURCE_DIR):
    """Resolve explicit IDs against fresh original bytes, with no name fallback.

    Independent conservative policy: FL<=stickout<=L, 0<=native offset<=L;
    these quantities have separate references. Shank, if explicitly supplied,
    lies in [FL,L] and uses four keys lower_diameter_mm/length_mm/taper_degrees/
    corner_radius_mm. hilt never auto-converts to an independent shank profile.
    """
    if not isinstance(tool_dimensions_mm, dict) or not {'D', 'L', 'FL'} <= set(tool_dimensions_mm):
        _fail('INVALID_TOOL_DIMENSIONS', 'D/L/FL required')
    dims = {k: _number(tool_dimensions_mm[k], k) for k in ('D', 'L', 'FL')}
    stickout, offset = _number(stickout_mm, 'stickout'), _number(holder_offset_mm, 'holder offset')
    if min(dims.values()) <= 0 or not dims['FL'] <= stickout <= dims['L']:
        _fail('INVALID_STICKOUT', 'require positive D/FL/L and FL<=stickout<=L')
    if not 0 <= offset <= dims['L']:
        _fail('INVALID_HOLDER_OFFSET', 'independent adapter supports native offset in [0,L]')
    catalog = load_catalog(directory)
    chosen = {}
    for kind, ident in (('gripper', gripper_id), ('extension', extension_id), ('hilt', hilt_id)):
        if ident is None:
            continue
        matches = [r for r in catalog['libraries'][kind]['records'] if r['id'] == ident]
        if not isinstance(ident, str) or len(matches) != 1:
            _fail('SELECTION_ID_NOT_FOUND', kind + ': stale/wrong-kind ID, no name fallback')
        row = matches[0]
        if not row['supported']:
            _fail(row['errors'][0], kind + ': ' + ','.join(row['errors']))
        chosen[kind] = row
    if not chosen:
        _fail('EMPTY_SELECTION', 'explicit gripper or extension ID required')
    ext_length = None
    if extension_length_mm is not None:
        ext_length = _number(extension_length_mm, 'extension length')
        if ext_length <= 0 or 'extension' not in chosen:
            _fail('INVALID_EXTENSION_LENGTH', 'positive length requires selected extension')
    holder = []
    for kind in ('extension', 'gripper'):
        if kind not in chosen:
            continue
        row = chosen[kind]
        for index, s in enumerate(row['sections']):
            length = ext_length if kind == 'extension' and ext_length is not None else s['L']['value']
            p = _profile(s['LD']['value'], length, s['B']['value'], s['R']['value'])
            p['source'] = dict(id=row['id'], kind=kind, section_index=index,
                               raw_fields=copy.deepcopy(s), length_override_mm=ext_length if kind == 'extension' else None)
            holder.append(p)
    shank = None
    start = None
    if shank_sections is None:
        if shank_start_mm is not None or shank_source is not None:
            _fail('INVALID_SHANK_REQUEST', 'metadata without an explicit shank profile')
    else:
        if not isinstance(shank_sections, (list, tuple)) or not 0 < len(shank_sections) <= MAX_RECORDS:
            _fail('INVALID_SHANK_REQUEST', 'nonempty explicit profile required')
        if not isinstance(shank_source, dict) or not shank_source:
            _fail('INVALID_PROVENANCE', 'explicit independent shank source required')
        shank_source = _json_copy(shank_source)
        start = _number(shank_start_mm, 'shank profile start')
        keys = ('lower_diameter_mm', 'length_mm', 'taper_degrees', 'corner_radius_mm')
        shank = []
        for i, s in enumerate(shank_sections):
            if not isinstance(s, dict) or set(s) != set(keys):
                _fail('INVALID_SHANK_REQUEST', 'four explicit section keys required')
            p = _profile(*(s[k] for k in keys))
            p['source'] = dict(kind='independent_explicit_shank', index=i, source=shank_source)
            shank.append(p)
        if start < dims['FL'] or start + sum(s['length_mm'] for s in shank) > dims['L']:
            _fail('INVALID_SHANK_EXTENT', 'explicit shank interval must lie within [FL,L]')
    request = dict(tool_dimensions_mm=dims, stickout_mm=stickout, holder_offset_mm=offset,
        gripper_id=gripper_id, extension_id=extension_id, hilt_id=hilt_id,
        extension_length_mm=ext_length, shank_sections=_json_copy(shank_sections),
        shank_start_mm=start, shank_source=shank_source, directory=catalog['directory'])
    out = dict(schema=SCHEMA, request=request, selected=chosen,
        catalog_sources={k: v['source'] for k, v in catalog['libraries'].items()},
        holder_sections=holder, shank_sections=shank, holder_offset_mm=offset,
        shank_start_mm=start, profile_order='extension_then_gripper_source_order_bottom_to_top',
        units=dict(length='mm', source_angle='degrees', uf_angle='radians',
                   modern_input='upper_diameter_mm; no angle argument', modern_angle='requires_nonzero_readback'),
        native_verified=False, original_semantics_complete=False,
        boundaries=['original hilt modern semantics unsupported',
                    'explicit native offset; no inferred stickout/offset conversion',
                    'caller commit, rollback, new-builder/reopen readback and clearance validation required'])
    out['plan_sha256'] = _digest(out)
    return out


def _fresh(assembly):
    if not isinstance(assembly, dict) or assembly.get('schema') != SCHEMA:
        _fail('INVALID_PLAN', 'prepared assembly required')
    try:
        expected = prepare_assembly(**assembly['request'])
    except (TypeError, KeyError) as exc:
        _fail('INVALID_PLAN', str(exc))
    if _digest(assembly) != _digest(expected):
        _fail('PLAN_OR_SOURCE_CHANGED', 'reprepare and review fresh selections')
    return expected


def _close(actual, expected, tolerance, label):
    actual = _number(actual, label)
    if not math.isclose(actual, expected, rel_tol=0., abs_tol=tolerance):
        _fail('READBACK_MISMATCH', '%s: %.12g != %.12g' % (label, actual, expected))
    return actual


def _native_context(builder, plan, part_units, tolerance):
    if part_units != 'mm':
        _fail('UNSUPPORTED_UNITS', 'native part must be mm')
    tolerance = _number(tolerance, 'tolerance')
    if not 0 < tolerance <= .01:
        _fail('INVALID_TOLERANCE', '(0,0.01] required')
    for key, name in (('D', 'TlDiameterBuilder'), ('L', 'TlHeightBuilder'), ('FL', 'TlFluteLnBuilder')):
        _close(getattr(builder, name).Value, plan['request']['tool_dimensions_mm'][key], tolerance, name)
    return tolerance


def _read_sections(builder, expected, tolerance):
    if builder.NumberOfSections != len(expected):
        _fail('READBACK_MISMATCH', 'section count/order')
    result = []
    established_units = set()
    for i, s in enumerate(expected):
        values = builder.GetAllParameters(builder.GetSection(i))
        if not isinstance(values, (tuple, list)) or len(values) != 5:
            _fail('INVALID_READBACK_SHAPE', 'GetAllParameters must return LD/L/B/UD/R')
        ld, length, angle, upper, radius = [_number(v, 'section value') for v in values]
        for value, key in ((ld, 'lower_diameter_mm'), (length, 'length_mm'),
                           (upper, 'upper_diameter_mm'), (radius, 'corner_radius_mm')):
            _close(value, s[key], tolerance, 'section%d.%s' % (i, key))
        # Do not use the length tolerance to blur a deg/rad distinction.
        candidates = [u for u, target in (('degrees', s['taper_degrees']), ('radians', s['uf']['taper']))
                      if math.isclose(angle, target, rel_tol=1e-7, abs_tol=1e-8)]
        if not candidates:
            _fail('ANGLE_READBACK_MISMATCH', 'neither source degrees nor UF radians')
        if len(candidates) == 1:
            established_units.add(candidates[0])
        result.append(dict(index=i, lower_diameter_mm=ld, length_mm=length,
                           upper_diameter_mm=upper, corner_radius_mm=radius,
                           native_taper=angle, compatible_angle_units=candidates))
    if len(established_units) > 1:
        _fail('ANGLE_READBACK_MISMATCH', 'inconsistent builder angle units')
    return dict(sections=result, angle_unit=next(iter(established_units), 'undetermined_zero_or_tiny_taper'))


def readback_native(tool_builder, assembly, *, part_units, tolerance=1e-6):
    """Compare exact profile order/values, offset/locality, optional explicit shank.

    Call again on a newly opened builder after caller Commit. The returned match
    does not itself claim live NX, commit, persistence or gouge verification.
    """
    plan = _fresh(assembly)
    tolerance = _native_context(tool_builder, plan, part_units, tolerance)
    hb = tool_builder.HolderSectionBuilder
    holder = _read_sections(hb, plan['holder_sections'], tolerance)
    holder['offset_mm'] = _close(hb.TlHolderOffsetBuilder.Value, plan['holder_offset_mm'], tolerance, 'holder offset')
    if hb.TlHolderOffsetBuilder.InheritanceStatus is not False:
        _fail('READBACK_MISMATCH', 'holder offset must be local')
    shank = None
    if plan['shank_sections'] is not None:
        if tool_builder.UseTaperedShank is not True:
            _fail('READBACK_MISMATCH', 'explicit shank not enabled')
        sb = tool_builder.ShankSectionBuilder
        shank = _read_sections(sb, plan['shank_sections'], tolerance)
        shank['start_mm'] = _close(sb.ProfileStartPosition, plan['shank_start_mm'], tolerance, 'shank start')
    return dict(ok=True, builder_readback_matches=True, plan_sha256=plan['plan_sha256'],
                holder=holder, shank=shank, native_verified=False,
                persistence_verified=False, scope='supplied builder only; caller owns native evidence')


def apply_native(tool_builder, assembly, *, part_units, replace=False, tolerance=1e-6):
    """Mutate only the supplied builder; never Commit/Destroy/create a session.

    Preflight all requested profiles before first mutation. replace=True is
    explicit replacement of selected holder/shank profiles; absent shank stays
    untouched. On partial failure NativeAssemblyError.rollback_required=True.
    """
    started = False
    try:
        if type(replace) is not bool:
            _fail('INVALID_REPLACE', 'boolean required')
        plan = _fresh(assembly)
        tolerance = _native_context(tool_builder, plan, part_units, tolerance)
        profiles = [(tool_builder.HolderSectionBuilder, plan['holder_sections'])]
        if plan['shank_sections'] is not None:
            profiles.append((tool_builder.ShankSectionBuilder, plan['shank_sections']))
            _number(tool_builder.ShankSectionBuilder.ProfileStartPosition, 'existing shank start')
            if type(tool_builder.UseTaperedShank) is not bool:
                _fail('INVALID_NATIVE_CONTEXT', 'UseTaperedShank must be boolean')
        hb = tool_builder.HolderSectionBuilder
        _number(hb.TlHolderOffsetBuilder.Value, 'existing holder offset')
        if type(hb.TlHolderOffsetBuilder.InheritanceStatus) is not bool:
            _fail('INVALID_NATIVE_CONTEXT', 'offset inheritance status must be boolean')
        for b, _ in profiles:
            if type(b.NumberOfSections) is not int or not 0 <= b.NumberOfSections <= MAX_RECORDS:
                _fail('INVALID_NATIVE_CONTEXT', 'section count')
            if b.NumberOfSections and not replace:
                _fail('EXISTING_PROFILE', 'replace=True required for a nonempty profile')
            for method in ('AddByUpperDiameter', 'GetAllParameters', 'GetSection', 'Delete'):
                if not callable(getattr(b, method, None)):
                    _fail('MISSING_NATIVE_API', method)
        started = True
        for b, sections in profiles:
            for i in range(b.NumberOfSections - 1, -1, -1):
                b.Delete(b.GetSection(i))
            for i, s in enumerate(sections):
                actual_index = b.AddByUpperDiameter(i, s['lower_diameter_mm'], s['length_mm'],
                                                   s['upper_diameter_mm'], s['corner_radius_mm'])
                if type(actual_index) is not int or actual_index != i:
                    _fail('NATIVE_INSERT_FAILED', 'expected section index%d, received %r' % (i, actual_index))
        hb.TlHolderOffsetBuilder.InheritanceStatus = False
        hb.TlHolderOffsetBuilder.Value = plan['holder_offset_mm']
        if plan['shank_sections'] is not None:
            tool_builder.UseTaperedShank = True
            tool_builder.ShankSectionBuilder.ProfileStartPosition = plan['shank_start_mm']
        receipt = readback_native(tool_builder, plan, part_units=part_units, tolerance=tolerance)
        receipt.update(applied=True, committed=False, replaced=replace)
        return receipt
    except Exception as exc:
        if isinstance(exc, NativeAssemblyError):
            raise
        raise NativeAssemblyError(getattr(exc, 'code', 'NATIVE_API_ERROR'), str(exc),
                                  mutation_started=started) from exc
