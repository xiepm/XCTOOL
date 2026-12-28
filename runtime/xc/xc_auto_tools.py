"""Offline automatic selection from the observed V6/V9 original library.

Geometry/strategy supplies all six already resolved D/R/H bounds in mm. H is
UF1001 tool length; required_flute_mm is a separate UF1002 lower bound. No NX,
geometry inference, named-tool matching, source writes or fallback relaxation.
See research/auto_tools_v046/README.md for evidence and integration boundaries.
"""
import copy
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import math
from pathlib import Path

import cam_tool_selection as selection
import xc_tool_presets as presets

VERSION = '0.1.1'
SCHEMA = 'xc.auto_tools.v046'
KINDS = {'flat': (101, '{自动铣刀}'), 'ball': (102, '{自动球刀}'),
         'bull_nose': (103, '{自动圆鼻刀}')}
DIMENSIONS = {'D': '1B0', 'R': '1D0', 'L': '268', 'FL': '2B0'}
FIELD_KEYS = ('1B0', '1B8', '1D0', '268', '2B0', '2B8', '248', '250')
_operation_fit = ContextVar('xc_auto_tools_operation_fit', default=None)


@contextmanager
def real_operation(real_fit, *, envelope=None):
    """Carry one audited operation through rough-family comparison and any priority re-pick."""
    from WorkbenchToolFit import RealToolFit
    if not isinstance(real_fit, RealToolFit) or real_fit.tool_audit is None:
        raise ValueError('An audited operation and a complete tool register snapshot are required')
    if _operation_fit.get() is not None:
        raise ValueError('A physical selection may not replace an active operation')
    token = _operation_fit.set((real_fit, copy.deepcopy(vars(real_fit)), copy.deepcopy(envelope)))
    try:
        yield
    finally:
        _operation_fit.reset(token)


def _result():
    return dict(schema=SCHEMA, version=VERSION, ok=False, status='unsupported_input',
                selected=None, selected_id=None, errors=[], source=None,
                candidates=[], ordered_ids=[], eligible_ids=[], largest_tie_ids=[],
                tie_policy='library_order', native_verified=False,
                rule_scope='supplied resolved geometry bounds; no machining/holder clearance approval')


def _envelope(tools, source=None):
    return dict(schema=selection.CANDIDATE_SCHEMA, units='mm', tools=tools, source=source)


def _field(field, raw, width=8):
    """Preserve offending IEEE754 bytes while keeping diagnostics strict JSON."""
    value = field['value']
    if field.get('origin')=='absent_in_legacy' and field['offset'] is None:
        return dict(offset=None,raw_hex=None,value=value,origin='absent_in_legacy')
    result = dict(offset=field['offset'], value=value if math.isfinite(value) else None,
                  raw_hex=raw[field['offset']:field['offset'] + width].hex())
    if not math.isfinite(value):
        result['nonfinite_value'] = str(value)
    return result



def side_mill_issue(name, diameter, category=''):
    """Screen *flat* candidates for ordinary side cutting, without changing catalog geometry.

    The NX tool code alone is also used for face/plunge cutters and for
    unresolved drill, reamer or thread labels. Exact use of original tools
    stays separate. An absent issue is not approval for a physical tool.
    """
    import re
    label=name.strip().upper()
    if category=='5插刀' or re.fullmatch(r'CD[0-9.]+',label):
        return 'PLUNGE_CUTTER_ONLY'
    if category=='1面刀' or re.fullmatch(r'PD[0-9.]+|D[0-9.]+HJD',label):
        return 'FACE_CUTTER_ONLY'
    if re.fullmatch(r'Z(?:T|XZ)?[0-9.]+',label):
        return 'FLAT_WITH_DRILL_LABEL'
    if '铰刀' in label:return 'FLAT_WITH_REAM_LABEL'
    if re.fullmatch(r'M[0-9.]+[X×][0-9.]+',label):
        return 'FLAT_WITH_THREAD_LABEL'
    if re.fullmatch(r'D[0-9.]+R[0-9.]+',label):
        return 'FLAT_WITH_CORNER_LABEL'
    if re.fullmatch(r'BD[0-9.]+',label):
        return 'FLAT_BD_ROLE_UNVERIFIED'
    clean=re.fullmatch(r'(?:D|E|CM|EM)([0-9]+(?:\.[0-9]+)?)(?:[CF]|-粗|-精|-JG)?',label)
    if clean and (diameter is None or not math.isfinite(diameter) or abs(float(clean[1])-diameter)>1.e-6):
        return 'MILL_LABEL_DIAMETER_CONFLICT'
    return ''

def _native_ball(record):
    codes=[v['value']for v in record['integers_a']]
    f=record['fields_by_memory_offset']
    return (codes==[0,1,4] and f['1D0']['value']==0. and
        all(f[k]['value']==0. for k in ('230','248','250')) and
        0.<f['1B0']['value']*.5<=f['2B0']['value'] and
        f['1B8']['value'] in (0.,f['1B0']['value']))

def _record(record, parsed, raw, source, purpose, *, native_types=False):
    f = record['fields_by_memory_offset']
    dims = {key: f[offset]['value'] for key, offset in DIMENSIONS.items()}
    fields = {key: _field(f[key], raw, 4 if key == '2B8' else 8) for key in FIELD_KEYS}
    code = record['integers_a'][0]['value']
    kind = next((k for k, (c, _) in KINDS.items() if c == code), None)
    ident = '%s:%d:%d' % (parsed['sha256'], record['index'], record['offset'])
    row = dict(id=ident, index=record['index'], offset=record['offset'],
               end_offset=record['end_offset'], name=record['name']['value'],
               source=source, sha256=parsed['sha256'], type_code=code, sourcekind=kind,
               type_field=copy.deepcopy(record['integers_a'][0]),
               name_field=copy.deepcopy(record['name']), fields=fields,
               dimensions_mm={k: fields[v]['value'] for k, v in DIMENSIONS.items()},
               source_units=None, interpretation_units='mm', purpose=purpose,
               purpose_source='caller_index_mapping' if purpose is not None else 'unknown',
               eligible=False, selected=False, reasons=[])
    if native_types and code==0 and _native_ball(record):
        # UF type 1, subtype 4 defines a ball by D. Raw +1D0 remains zero.
        kind='ball'
        dims['R']=row['dimensions_mm']['R']=dims['D']*.5
        row.update(sourcekind=kind,uf_type=1,uf_subtype=4,radius_basis='UF_MILL_BALL_DIAMETER')
    reasons = row['reasons']
    if kind is None:
        reasons.append('UNSUPPORTED_ORIGINAL_TYPE')
    elif code and [x['value'] for x in record['integers_a'][1:]] not in ([1, 1], [0, 0]):
        reasons.append('CONFLICTING_MILL_TYPE')
    for key, value in dims.items():
        if not math.isfinite(value):
            reasons.append('NONFINITE_' + key)
    if math.isfinite(dims['D']) and dims['D'] <= 0:
        reasons.append('DIAMETER_NOT_POSITIVE')
    if math.isfinite(dims['FL']) and dims['FL'] <= 0:
        reasons.append('FLUTE_NOT_POSITIVE')
    if math.isfinite(dims['L']) and dims['L'] <= 0:
        reasons.append('TOOL_LENGTH_NOT_POSITIVE')
    if all(math.isfinite(dims[k]) for k in ('L', 'FL')) and dims['L'] < dims['FL']:
        reasons.append('TOOL_LENGTH_BELOW_FLUTE')
    if all(math.isfinite(dims[k]) for k in ('D', 'R')) and kind is not None:
        d, r = dims['D'], dims['R']
        shape_ok = r == 0 if kind == 'flat' else r == d / 2 if kind == 'ball' else 0 < r < d / 2
        if not shape_ok:
            reasons.append('RADIUS_SHAPE_MISMATCH')
        elif r > dims['FL']:
            reasons.append('CORNER_ABOVE_FLUTE')
    if type(f['2B8']['value']) is not int or f['2B8']['value'] <= 0:
        reasons.append('INVALID_FLUTE_COUNT')
    if not math.isfinite(f['1B8']['value']):
        reasons.append('NONFINITE_SHANK_DIAMETER')
    elif f['1B8']['value'] < 0:
        reasons.append('INVALID_SHANK_DIAMETER')
    for key in ('248', '250'):
        if not math.isfinite(f[key]['value']):
            reasons.append('NONFINITE_ANGLE_' + key)
    return row


def _normalized(row):
    d = row['dimensions_mm']
    # Use only the exact native classification on recognized UF ball tools.
    return dict(id=row['id'], class_code=row['type_code'], uf_type=row.get('uf_type',0), uf_subtype=row.get('uf_subtype',0),
                purpose=row['purpose'], diameter_mm=d['D'], corner_radius_mm=d['R'],
                tool_length_mm=d['L'], flute_length_mm=d['FL'],
                angle1003_deg=row['fields']['248']['value'],
                angle1004_deg=row['fields']['250']['value'])


def select(kind, bounds_mm, required_flute_mm, *, operation_purpose=0,
           purpose_by_index=None, source_path=None, flat_use=None, source_id=None,
           real_fit=None):
    """Return a JSON-safe receipt, with one diagnostic for EVERY source record.

    kind: flat/ball/bull_nose. bounds_mm: exactly d_min_mm,d_max_mm,r_min_mm,
    r_max_mm,h_min_mm,h_max_mm, all finite. Frozen chooser semantics apply:
    D always inclusive; H active only if h_max_mm>0; R only bull_nose and only
    if r_max_mm>0. No rounding or geometric defaults are inferred here.

    required_flute_mm: finite nonnegative minimum, inclusive; every candidate
    still requires finite positive FL and L>=FL. It is never compared to L.
    operation_purpose=0 explicitly disables purpose filtering. To enable it,
    supply an integer >=102 and a partial/complete purpose_by_index mapping;
    unknown purpose excludes only that record. Codes 1..101 are rejected to
    avoid an apparently enabled filter that the frozen chooser would ignore.

    Optional source_id limits results to an exact original record in the
    supplied library, preserving all type, purpose, geometry and use checks.
    Optional flat_use='face' or 'plunge' requires an explicit library and
    its corresponding original category. This is independent of the integer
    purpose filter. An unqualified flat request in a chosen library excludes
    special-purpose tools and unresolved designations.

    Pass WorkbenchToolFit.RealToolFit to require a verified assembly and a
    matching sourced condition in an explicit library. The default geometry
    search never claims availability. Missing evidence cannot enable fallback.

    Default source is presets.SOURCE. One byte snapshot is parsed with the same
    parse_bytes used by presets.load_tools; no shared SOURCE mutation or second
    read. Shape rules match load_tools, while rejected records remain visible.
    Invalid requests/source return errors; an empty eligible set never relaxes
    bounds or substitutes another kind. Equal diameters keep library order.
    """
    result = _result()
    try:
        scope = _operation_fit.get()
        if scope is not None:
            active, snapshot, expected = scope
            if (real_fit is not None and real_fit is not active) or vars(active) != snapshot:
                raise ValueError('The physical operation or tool register snapshot changed')
            real_fit = active
        if real_fit is not None:
            from WorkbenchToolFit import RealToolFit
            if not isinstance(real_fit, RealToolFit) or source_path is None:
                raise ValueError('real_fit requires RealToolFit and an explicit library')
            result['rule_scope'] = 'physical candidate and condition screening only; no clearance or release'
        if source_id is not None and (source_path is None or not isinstance(source_id,str) or not source_id):
            raise ValueError('source_id requires an explicit library and an exact tool identity')
        if flat_use is not None and (kind!='flat' or source_path is None or flat_use not in ('face','plunge')):
            raise ValueError('flat_use requires face or plunge, flat tools and an explicit library')
        if kind not in KINDS:
            raise ValueError('kind must be flat, ball or bull_nose')
        if (isinstance(required_flute_mm, bool) or not isinstance(required_flute_mm, (int, float))
                or not math.isfinite(required_flute_mm) or required_flute_mm < 0):
            raise ValueError('required_flute_mm must be finite and nonnegative')
        if (type(operation_purpose) is not int
                or not (operation_purpose == 0 or operation_purpose >= 102)):
            raise ValueError('operation_purpose must be 0 (disabled) or an integer >=102')
        purposes = {} if purpose_by_index is None else dict(purpose_by_index) if isinstance(purpose_by_index, dict) else None
        if purposes is None or any(type(k) is not int or k < 0 or type(v) is not int or v < 0
                                   for k, v in purposes.items()):
            raise ValueError('purpose_by_index requires nonnegative integer indexes and codes')
        code, macro = KINDS[kind]
        probe = selection.choose_tool(_envelope([]), macro, bounds_mm, operation_purpose)
        if probe['errors']:
            result['errors'] = probe['errors']
            return result
        bounds = probe['bounds']
        if scope is not None and expected is not None and expected != (bounds, required_flute_mm):
            raise ValueError('The selection bounds or required flute length changed after preview')
        result.update(kind=kind, macro=macro, bounds_mm=bounds,
                      required_flute_mm=float(required_flute_mm),
                      operation_purpose=operation_purpose,
                      purpose_filter_enabled=operation_purpose != 0)
    except (ValueError, TypeError, OverflowError, ImportError) as exc:
        result['errors'].append(dict(code='UNSUPPORTED_INPUT', message=str(exc)))
        return result

    try:
        path = Path(presets.SOURCE if source_path is None else source_path).resolve()
        raw = path.read_bytes()
        parsed = presets.parse_bytes(raw, str(path))
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        result['status'] = 'invalid_source'
        result['errors'].append(dict(code='INVALID_SOURCE', message=str(exc)))
        return result
    result['source'] = dict(path=str(path), sha256=parsed['sha256'], size=parsed['size'],
        record_count=parsed['record_count']['value'], source_units=None, interpretation_units='mm',
        complete_structural_consumption=parsed['complete_structural_consumption'],
        purpose_source='caller_index_mapping', purpose_filter_enabled=operation_purpose != 0)
    if set(purposes) - {r['index'] for r in parsed['records']}:
        result['errors'].append(dict(code='UNSUPPORTED_INPUT', message='Purpose mapping references absent record indexes'))
        return result

    # Preserve the historical default catalog contract. Explicit library
    # selection also enables NX-native MILL_BALL records in that library.
    rows = [_record(r,parsed,raw,str(path),purposes.get(r['index']),native_types=source_path is not None)
            for r in parsed['records']]
    by_id = {row['id']: row for row in rows}
    valid = [_normalized(row) for row in rows if not row['reasons']]
    # Evaluate frozen D/R/H/family/angle rules before the extra gates, so even
    # a short-flute candidate retains all independently evaluable bound reasons.
    review = selection.choose_tool(_envelope(valid, result['source']), macro, bounds, 0)
    if review['errors']:
        result['errors'] = review['errors']
        return result
    for diagnostic in review['candidates']:
        by_id[diagnostic['id']]['reasons'].extend(diagnostic['reasons'])
    for row,original in zip(rows,parsed['records']):
        reasons = row['reasons']
        if source_id is not None and row['id']!=source_id:
            reasons.append('NOT_EXPLICIT_TOOL_ID')
        if kind==row['sourcekind']=='flat':
            category=original['category_text']['value']
            role=side_mill_issue(row['name'],row['dimensions_mm']['D'],category)
            if flat_use is None:
                if role:reasons.append(role)
            else:
                expected,mark={'face':('1面刀','FACE_CUTTER_ONLY'),'plunge':('5插刀','PLUNGE_CUTTER_ONLY')}[flat_use]
                hint=side_mill_issue(row['name'],row['dimensions_mm']['D'])
                if category!=expected or role!=mark or hint not in ('',mark):
                    reasons.append('FLAT_USE_NOT_CONFIRMED')
        if row['sourcekind'] != kind and 'FAMILY_MISMATCH' not in reasons:
            reasons.append('FAMILY_MISMATCH')
        fl = row['dimensions_mm']['FL']
        if fl is not None and fl < required_flute_mm:
            reasons.append('FLUTE_LENGTH_BELOW_REQUIRED')
        if operation_purpose:
            if row['purpose'] is None:
                reasons.append('PURPOSE_UNKNOWN')
            elif row['purpose'] != operation_purpose:
                reasons.append('PURPOSE_MISMATCH')
        if not reasons and real_fit is not None:
            reasons.extend(real_fit.reasons(row, required_flute_mm=required_flute_mm, flat_use=flat_use))
        row['eligible'] = not reasons
    # Winner selection, including stable ties, remains the frozen chooser's job.
    final = selection.choose_tool(_envelope([_normalized(r) for r in rows if r['eligible']], result['source']),
                                  macro, bounds, operation_purpose)
    result.update(ok=final['ok'], status=final['status'], errors=final['errors'],
                  selected_id=final['selected_id'], ordered_ids=review['ordered_ids'],
                  eligible_ids=final['eligible_ids'], largest_tie_ids=final['largest_tie_ids'],
                  candidates=rows, candidate_count=len(rows),
                  eligible_count=len(final['eligible_ids']),
                  rejected_count=sum(not r['eligible'] for r in rows))
    winning_diameter = final['selected']['diameter_mm'] if final['ok'] else None
    for row in rows:
        row['selection_reason'] = (
            'REJECTED' if not row['eligible'] else
            'SELECTED_LARGEST_ELIGIBLE_DIAMETER' if row['id'] == final['selected_id'] else
            'LATER_IN_LIBRARY_EQUAL_DIAMETER' if row['dimensions_mm']['D'] == winning_diameter else
            'SMALLER_ELIGIBLE_DIAMETER')
    if final['ok']:
        winner = by_id[final['selected_id']]
        winner['selected'] = True
        selected = copy.deepcopy(winner)
        d = selected['dimensions_mm']
        selected.update(corner_radius=d['R'], values=dict(doubleToolDiameter=d['D'],
            doubleToolLength=d['L'], doubleFluteLength=d['FL']))
        result['selected'] = selected
        if real_fit is not None:
            result['rule_scope'] += ' · ' + real_fit.references(winner['id'])
    return result


def native_mill_metadata(selected):
    """Re-read the exact V6/V9 record; never default a source flute count.

    1B8 and 2B8 use the existing source hole-tool mappings. A zero source
    shank retains the prior straight-shank envelope explicitly, not a measured
    assembly. Native holder geometry remains a separate bound input.
    """
    raw = Path(selected['source']).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != selected['sha256']:
        raise ValueError('Automatic source library changed after selection')
    parsed = presets.parse_bytes(raw, selected['source'])
    identity = selected.get('selected_id', selected.get('id'))
    rows = [r for r in parsed['records']
            if '%s:%d:%d' % (digest, r['index'], r['offset']) == identity]
    if len(rows) != 1:
        raise ValueError('Selected source tool identity does not exist')
    record = rows[0]; f = record['fields_by_memory_offset']
    original = _record(record, parsed, raw, selected['source'], None, native_types=True)
    native_ball = _native_ball(record)
    if original['reasons'] or selected.get('reasons'):
        raise ValueError('Selected source is not a qualified milling tool')
    # P4 projects just the ID, name, kind, source and dimensions. Verify the
    # richer chooser receipt too whenever present, including raw count/shank.
    if (selected.get('inventory') or selected.get('catalog_code') or selected.get('family')
            or any(k in selected for k in ('XC_TEST_TOOL', 'XC_TEST_VENDOR'))
            or any(k in selected and selected[k] != identity for k in ('source_id', 'tool_id'))
            or ('original_record' in selected and selected['original_record'] != record)
            or ('record_sha256' in selected and selected['record_sha256'] !=
                hashlib.sha256(raw[record['offset']:record['end_offset']]).hexdigest())
            or any(selected.get(k) != original[k] for k in ('name', 'sourcekind'))
            or any(k in selected and selected[k] != original.get(k) for k in
                   ('id', 'index', 'offset', 'end_offset', 'type_code', 'type_field',
                    'name_field', 'fields', 'uf_type', 'uf_subtype', 'radius_basis', 'interpretation_units'))):
        raise ValueError('Selected source tool identity, kind or fields changed')
    for key in DIMENSIONS:
        actual = original['dimensions_mm'][key]
        value = selected['dimensions_mm'][key]
        if type(value) not in (int,float) or actual != value:
            raise ValueError('Selected source tool dimensions changed')
    d = original['dimensions_mm']
    if ('corner_radius' in selected and selected['corner_radius'] != d['R']
            or 'values' in selected and selected['values'] != dict(
                doubleToolDiameter=d['D'], doubleToolLength=d['L'], doubleFluteLength=d['FL'])):
        raise ValueError('Selected source milling dimensions conflict with the projected values')
    count = f['2B8']['value']; shank = f['1B8']['value']
    if ('teeth' in selected and (type(selected['teeth']) is not int or selected['teeth'] != count)
            or 'shank' in selected and selected['shank'] != (shank or original['dimensions_mm']['D'])):
        raise ValueError('Selected source tool count or shank changed')
    if type(count) is not int or count <= 0:
        raise ValueError('Source tool flute count must be a positive integer')
    if not math.isfinite(shank) or shank < 0:
        raise ValueError('Source tool shank diameter is invalid')
    return dict(flute_count=count,
                shank_diameter_mm=shank if shank > 0 else selected['dimensions_mm']['D'],
                shank_policy=('legacy_no_shank_field_straight_envelope' if 'legacy' in record else 'source_positive_diameter' if shank > 0 else
                              'source_zero_unspecified_straight_shank_equal_cutter'),
                source_id=identity,
                source_fields={k:_field(f[k], raw, 4 if k == '2B8' else 8)
                               for k in ('1B8', '2B8')},
                **({'native_ball':True} if native_ball else {}),holder_verified=False)
