"""Pure explicit tap geometry override, retaining the complete original record.

No file reads, NX access, tool creation, label parsing or automatic fallback.
The caller supplies fresh library bytes and an exact existing catalog source ID
(library SHA256:index:record offset). This validates the independent override;
it does not prove thread intent, native compatibility or machining suitability.
"""
import copy
import hashlib
import json
import math
import re

from ms_tool_library_reader import parse_bytes, FormatError

SCHEMA = 'xc.hole_tool_override.phase23.v1'
KEYS = ('nominal_diameter_mm', 'pitch_mm', 'hand', 'required_flute_mm')


class ToolOverrideError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(code + ': ' + detail)


def _fail(code, detail):
    raise ToolOverrideError(code, detail)


def _number(value, label, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail('INVALID_NUMBER', label)
    try:
        value = float(value)
    except (ValueError, OverflowError):
        _fail('NONFINITE', label)
    if not math.isfinite(value):
        _fail('NONFINITE', label)
    if positive and value <= 0:
        _fail('INVALID_GEOMETRY', label + ' must be positive')
    return value


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=True, allow_nan=False).encode('ascii')
    except (ValueError, TypeError, OverflowError):
        _fail('INVALID_PROVENANCE_OR_RECORD', 'finite strict JSON required')


def resolve_tap_override(source_id, *, source_bytes, source_path,
                         nominal_diameter_mm, pitch_mm, hand,
                         required_flute_mm, field_provenance):
    """Return original identity/row plus separately identified effective geometry.

    field_provenance requires one {kind, reference, ...} mapping per KEYS item.
    kind is explicit_thread_intent/manual_tool_geometry/explicit_geometry_requirement.
    Only right-handed intent is currently supported; no spindle direction or
    tap feed is inferred. Independent validation: 0<pitch<D, 0<reach<=FL<=L.
    Failures raise ToolOverrideError and never return a partial effective tool.
    """
    if not isinstance(source_bytes, bytes) or not isinstance(source_path, str) or not source_path:
        _fail('INVALID_SOURCE', 'fresh bytes and source path required')
    if not isinstance(source_id, str) or not re.fullmatch(r'[0-9a-f]{64}:(0|[1-9][0-9]*):(0|[1-9][0-9]*)', source_id):
        _fail('INVALID_SOURCE_ID', 'exact SHA256:index:offset required, not a name')
    expected_sha, index, offset = source_id.split(':')
    actual_sha = hashlib.sha256(source_bytes).hexdigest()
    if actual_sha != expected_sha:
        _fail('SOURCE_CHANGED', 'library hash differs from selected source ID')
    try:
        table = parse_bytes(source_bytes, source_path)
    except FormatError as exc:
        _fail('INVALID_SOURCE_FORMAT', str(exc))
    rows = [r for r in table['records'] if r['index'] == int(index) and r['offset'] == int(offset)]
    if len(rows) != 1:
        _fail('SOURCE_ID_NOT_FOUND', 'no exact original record')
    row = rows[0]
    codes=[f['value'] for f in row['integers_a']]
    if codes not in ([0,2,8],[108,2,8]):
        _fail('UNSUPPORTED_TOOL_FAMILY', 'an original tap record is required')
    _canonical(row)
    d = _number(nominal_diameter_mm, 'nominal diameter', positive=True)
    pitch = _number(pitch_mm, 'pitch', positive=True)
    reach = _number(required_flute_mm, 'required flute', positive=True)
    if codes==[108,2,8] and (row['fields_by_memory_offset']['2A8']['value']!=pitch or
            row['fields_by_memory_offset']['1B0']['value']>=d):
        _fail('INVALID_THREAD_GEOMETRY','explicit intent conflicts with source pitch or tap diameter')
    if pitch >= d:
        _fail('INVALID_THREAD_GEOMETRY', 'independent contract requires pitch < nominal D')
    if hand != 'right':
        _fail('UNSUPPORTED_HAND', 'explicit hand=right required')
    if not isinstance(field_provenance, dict) or set(field_provenance) != set(KEYS):
        _fail('MISSING_FIELD_PROVENANCE', 'all four effective fields require provenance')
    allowed = {'explicit_thread_intent', 'manual_tool_geometry', 'explicit_geometry_requirement'}
    for key in KEYS:
        p = field_provenance[key]
        if (not isinstance(p, dict) or not isinstance(p.get('kind'), str) or p['kind'] not in allowed or
                not isinstance(p.get('reference'), str) or not p['reference'].strip()):
            _fail('INVALID_FIELD_PROVENANCE', key)
    _canonical(field_provenance)
    fields = row['fields_by_memory_offset']
    values = {key: _number(fields[key]['value'], 'source+' + key)
              for key in ('1B0', '1B8', '1D0', '228', '248', '260', '268', '2A8', '2B0')}
    if (values['1B0'] <= 0 or values['1B8'] < 0 or values['1D0'] != 0 or
            values['2A8'] < 0 or not 0 < reach <= values['2B0'] <= values['268']):
        _fail('INVALID_SOURCE_GEOMETRY_OR_REACH', 'finite positive source D, R=0, 0<reach<=FL<=L required')
    flutes = fields['2B8']['value']
    if type(flutes) is not int or flutes <= 0:
        _fail('INVALID_SOURCE_GEOMETRY_OR_REACH', 'positive original flute count required')
    record_sha = hashlib.sha256(source_bytes[row['offset']:row['end_offset']]).hexdigest()
    original = dict(id=source_id, selected_id=source_id, path=source_path,
                    library_sha256=actual_sha, record_sha256=record_sha,
                    index=row['index'], offset=row['offset'], end_offset=row['end_offset'],
                    name=row['name']['value'], codes=codes)
    manual = dict(nominal_diameter_mm=d, pitch_mm=pitch, hand=hand, required_flute_mm=reach)
    intent = dict(schema=SCHEMA, source_id=source_id, record_sha256=record_sha,
                  values=manual, provenance=copy.deepcopy(field_provenance))
    override_sha = hashlib.sha256(_canonical(intent)).hexdigest()
    origins = {key: dict(value=value, origin='explicit_override',
                        provenance=copy.deepcopy(field_provenance[key])) for key, value in manual.items()}
    for key, mem in (('length_mm', '268'), ('flute_length_mm', '2B0'), ('flute_count', '2B8')):
        origins[key] = dict(value=fields[mem]['value'], origin='original_record',
                           source_id=source_id, memory_offset='0x' + mem,
                           file_offset=fields[mem]['offset'], record_sha256=record_sha)
    return dict(schema=SCHEMA, ok=True, status='resolved_explicit_override', original=original,
        original_record=copy.deepcopy(row), source_id=source_id,
        effective_id=source_id + ':override:' + override_sha, override_sha256=override_sha,
        override_intent=intent, effective=dict(family='tap', units='mm',
            dimensions_mm=dict(D=d, R=values['1D0'], L=values['268'], FL=values['2B0']),
            pitch_mm=pitch, hand=hand, required_flute_mm=reach, flute_count=flutes),
        field_provenance=origins, native_verified=False, native_ready=False,
        original_semantics_complete=False, used_label_inference=False,
        limitations=['explicit independent geometry, not raw tap ready-to-use',
                     'caller owns thread intent, tool shank/tip defaults and native readback',
                     'hand is intent; no spindle direction or synchronized feed conversion',
                     'required flute does not prove holder clearance or full thread engagement'])


def verify_tap_override(result, *, source_bytes, source_path):
    """Re-resolve before use; reject stale sources or modified effective payloads."""
    if not isinstance(result, dict) or result.get('schema') != SCHEMA:
        _fail('INVALID_OVERRIDE', 'resolved envelope required')
    try:
        intent = result['override_intent']
        expected = resolve_tap_override(result['source_id'], source_bytes=source_bytes,
            source_path=source_path, field_provenance=intent['provenance'], **intent['values'])
    except (KeyError, TypeError) as exc:
        _fail('INVALID_OVERRIDE', str(exc))
    if _canonical(expected) != _canonical(result):
        _fail('OVERRIDE_CHANGED', 'payload, source, provenance or effective identity changed')
    return expected
