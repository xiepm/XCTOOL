"""Pure original-row sequence coordinator; no NX, file access or execution.

plan_sequence(matched, *, source_bytes, source_path, library_bytes, library_path,
              geometry, bindings, material_context, library_binding=None)

All matched rows are replayed against fresh CSV bytes and matcher predicates.
Bindings is a list with exactly one {row_id, tool_id, template, ...} per row.
No caller callback/ready flag can enable an unknown process or cycle mapping.
steps always retains original order and diagnostics; operations is empty if ANY
step blocks. sequence_ready means a finite independent adapter proposal, never
native acceptance or full original equivalence. Parent owns fresh geometry,
template capture, atomic creation/generation, readback, CLSF and persistence.

See research/phase23_strategy/HOLE_SEQUENCE.md for the full binding schema.
"""
import copy
import hashlib
import json
import math
import re

from ms_tool_library_reader import parse_bytes
import xc_hole_matching as matching
import xc_hole_strategy as strategy
import xc_hole_tool_overrides as overrides
import xc_hole_cycles as cycles
from xc_strategy_fields import _child_value

SCHEMA = 'xc.hole_sequence.phase23.v1'
PROCESSES = {
    11: ('point', '0x12D990'), 12: ('drill', '0x12E890'),
    13: ('mill', '0x12FF60'), 14: ('ream', '0x1310D0'),
    15: ('tap', '0x132760'), 16: ('thread_mill', '0x133E40'),
    17: ('chamfer_drill', '0x134DF0'), 18: ('chamfer_mill', '0x136220'),
    19: ('bore', '0x138440'),
}
AUTO_CHILD = {11: '打点', 12: '钻孔', 13: '铣孔', 14: '铰孔', 15: '攻牙',
              16: '铣牙', 17: '钻倒角', 18: '铣倒角', 19: '镗孔'}
CODE_LABEL = {101: '开粗', 102: '中光曲面', 103: '中光平面', 112: '中光侧面',
              104: '光曲面', 105: '光平面', 106: '光侧面', 107: '钻孔'}
TOOL_FAMILIES = {(0, 2, 0): 'drill', (0, 2, 4): 'point', (0, 2, 6): 'ream',
                 (0, 2, 8): 'tap', (0, 2, 5): 'bore', (0, 2, 2): 'countersink',
                 (0, 2, 10): 'thread_mill'}
MODERN = {12: ('drill', 'DRILLING', 'Drill,Deep'),
          14: ('ream', 'BORING_REAMING', 'Drill,Bore'),
          15: ('tap', 'TAPPING', 'Drill,Tap'),
          19: ('bore', 'BORING_REAMING', 'Drill,Bore')}
NUMERIC = strategy.NUMERIC_FIELDS
FLAGS = {11: (False, False, True), 12: (False, True, True),
         13: (True, True, True), 14: (False, True, False),
         15: (False, True, True), 18: (True, True, False), 19: (False, True, False)}


class SequenceError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(code + ': ' + detail)


def _fail(code, detail):
    raise SequenceError(code, detail)


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(',', ':')).encode('ascii')


def _hash(value):
    return hashlib.sha256(_json(value)).hexdigest()


def _num(value, name, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        _fail('INVALID_NUMBER', name)
    try:
        v = float(value)
    except (ValueError, OverflowError):
        _fail('INVALID_NUMBER', name)
    if not math.isfinite(v) or positive and v <= 0:
        _fail('INVALID_NUMBER', name)
    return v


def _integer(value, name):
    v = _num(value, name)
    if v != int(v): _fail('INVALID_INTEGER', name)
    return int(v)


def _text(value, name):
    if not isinstance(value, str) or not value.strip() or '\0' in value:
        _fail('INVALID_PROVENANCE', name)
    return value


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        _fail('INVALID_SHA256', 'lowercase digest required')
    return value


def _matched(matched, raw, path):
    if not isinstance(matched, dict) or matched.get('ok') is not True or matched.get('status') != 'matched':
        _fail('NO_UNIQUE_SOURCE_MATCH', 'successful match_hole result required')
    table = strategy.parse_hole_table(raw, source_path=path, interpretation_units='mm',
                                      expected_sha256=matched['source']['sha256'])
    if table['source'] != matched['source']:
        _fail('SOURCE_IDENTITY_CHANGED', 'CSV path/bytes changed')
    feature = matched['feature']
    d, depth, observed = matching._feature(feature)
    if _hash(feature) != matched['feature_sha256']:
        _fail('FEATURE_CHANGED', 'recognition digest changed')
    candidates = [matching._candidate(b, feature, d, depth, observed) for b in table['blocks']]
    policy=matched.get('policy',{}).get('selection_policy','strict')
    if policy not in ('strict','source_order'):
        _fail('INVALID_SELECTION_POLICY','same explicit matching policy required for replay')
    hits = [c for c in candidates if c['status'] == 'matched']
    conditional=[c for c in hits if c['tier']=='conditional']
    winners = conditional or [c for c in hits if c['tier']=='generic']
    inspected=candidates[:candidates.index(conditional[0])] if policy=='source_order' and conditional else candidates
    if any(c['status']=='unknown' for c in inspected):
        _fail('UNKNOWN_SOURCE_MATCH','unresolved candidate could precede original first winner')
    if not winners or (policy=='strict' and len(winners)!=1):
        _fail('AMBIGUOUS_SOURCE_MATCH', 'same-tier candidates must be unique')
    block = next(b for b in table['blocks'] if b['id'] == winners[0]['block_id'])
    rows = [r for r in table['rows'] if r['block_id'] == block['id']]
    if block != matched['selected_block'] or rows != matched['rows']:
        _fail('SOURCE_ROWS_CHANGED', 'all source rows in exact original order required')
    return table, rows, feature, d, depth


def _geometry(g, feature, d, depth):
    if not isinstance(g, dict): _fail('MISSING_GEOMETRY', 'explicit normalized geometry required')
    for key in ('analysis_sha256', 'part_tag', 'body_tag'):
        if g.get(key) != feature['source'][key]: _fail('GEOMETRY_IDENTITY_CHANGED', key)
    if g.get('feature_id') != feature['id'] or g.get('face_tag') != feature['segments'][0]['face_tag']:
        _fail('GEOMETRY_IDENTITY_CHANGED', 'feature/face')
    if g.get('axis') != [0., 0., 1.]: _fail('UNSUPPORTED_AXIS', 'fixed absolute +Z required')
    for v in g['axis']: _num(v, 'axis')
    if g.get('termination') != ('through' if feature['family'] == 11 else 'blind'):
        _fail('GEOMETRY_IDENTITY_CHANGED', 'termination')
    if abs(_num(g.get('diameter_mm'), 'D') - d) > 1.e-6 or abs(_num(g.get('depth_mm'), 'depth') - depth) > 1.e-6:
        _fail('GEOMETRY_IDENTITY_CHANGED', 'diameter/depth')
    top, bottom = (_num(g.get(k), k) for k in ('entry_z', 'bottom_z'))
    if abs(top-bottom-depth) > 1.e-6: _fail('INVALID_GEOMETRY', 'top-bottom differs from depth')
    center = g.get('center')
    if not isinstance(center, list) or len(center) != 3: _fail('INVALID_GEOMETRY', 'XYZ center required')
    for x in center: _num(x, 'center')
    if abs(center[2]-top) > 1.e-6: _fail('INVALID_GEOMETRY', 'center must lie at entry')
    if _num(g.get('required_flute_mm'), 'required flute', positive=True) < depth:
        _fail('INVALID_REACH', 'required flute below modeled depth')


def _material(context, table):
    if not isinstance(context, dict): _fail('MATERIAL_CONTEXT_REQUIRED', 'explicit choice required')
    mode = context.get('mode')
    if mode not in ('not_requested', 'explicit_profile'):
        _fail('UNKNOWN_MATERIAL_SELECTION', 'automatic material-to-profile consumer not recovered')
    keys = {'mode','reference'} if mode == 'not_requested' else {'mode','reference','material_id','profile_sha256'}
    if set(context) != keys:
        _fail('UNKNOWN_MATERIAL_FIELDS', 'unconsumed material conditions or multipliers cannot be ignored')
    _text(context.get('reference'), 'material context reference')
    if mode == 'explicit_profile':
        _text(context.get('material_id'), 'explicit material')
        if context.get('profile_sha256') != table['source']['sha256']:
            _fail('MATERIAL_PROFILE_CHANGED', 'explicit choice bound to another CSV')
    return dict(context, original_material_selection_recovered=False,
                source_material_column=None, feed_multiplier_applied=False)


def _tool(binding, row, table, raw, path, geometry):
    identity = binding.get('tool_id')
    if not isinstance(identity, str) or not re.fullmatch('[0-9a-f]{64}:[0-9]+:[0-9]+', identity):
        _fail('EXACT_TOOL_ID_REQUIRED', 'librarySHA:index:offset required')
    digest, index, offset = identity.split(':')
    if digest != table['sha256']: _fail('TOOL_SOURCE_CHANGED', 'library hash differs')
    records = [r for r in table['records'] if (r['index'], r['offset']) == (int(index), int(offset))]
    if len(records) != 1: _fail('TOOL_ID_NOT_FOUND', identity)
    original = records[0]; fields = original['fields_by_memory_offset']
    _json(original)
    if identity != '%s:%d:%d' % (digest, original['index'], original['offset']):
        _fail('EXACT_TOOL_ID_REQUIRED', 'canonical record identity required')
    codes = tuple(f['value'] for f in original['integers_a'])
    family = TOOL_FAMILIES.get(codes, {101: 'flat', 102: 'ball', 103: 'bull_nose'}.get(codes[0], 'unknown'))
    dims = {k: _num(fields[m]['value'], 'tool+'+m) for k, m in (('D','1B0'),('R','1D0'),('L','268'),('FL','2B0'))}
    if not (dims['D'] > 0 and 0 < dims['FL'] <= dims['L'] and dims['R'] >= 0):
        _fail('INVALID_TOOL_GEOMETRY', 'D/R/L/FL')
    if _integer(fields['2B8']['value'], 'flutes') <= 0: _fail('INVALID_TOOL_GEOMETRY', 'flutes')
    f = row['fields']; name = original['name']['value']
    if not f['tool_name'] or f['tool_name'].lower() == 'none':
        _fail('SOURCE_TOOL_DISABLED', 'empty/none cannot inherit a bound tool')
    if f['tool_name'] != '{自动}' and f['tool_name'] != name:
        _fail('SOURCE_TOOL_NAME_CONFLICT', 'literal exact name differs; no label geometry inference')
    if f['auto_tool_rule']:
        _fail('AUTO_TOOL_RULE_UNMAPPED', 'nonempty source rule requires its original bounds evaluator')
    use = _integer(f['tool_use'], 'tool_use')
    if use >= 102:
        _fail('TOOL_USE_CONTEXT_REQUIRED', 'active source+a0 use mapping not silently disabled')
    out = dict(source_id=identity, effective_id=identity, source=path, sha256=digest,
        record_sha256=hashlib.sha256(raw[original['offset']:original['end_offset']]).hexdigest(),
        original_record=copy.deepcopy(original), name=name, codes=list(codes), family=family,
        dimensions_mm=dims, fields=copy.deepcopy(fields), interpretation_units='mm', source_units=None)
    if family == 'tap':
        overlay = overrides.verify_tap_override(binding.get('tap_override'), source_bytes=raw, source_path=path)
        if overlay['source_id'] != identity: _fail('TAP_SOURCE_CONFLICT', 'overlay source differs')
        intent = copy.deepcopy(binding.get('thread_intent'))
        if not isinstance(intent, dict): _fail('THREAD_INTENT_REQUIRED', 'no inference from tool label')
        _text(intent.get('reference'), 'thread intent')
        effective = overlay['effective']
        for key, expected in (('nominal_diameter_mm', effective['dimensions_mm']['D']), ('pitch_mm', effective['pitch_mm'])):
            if _num(intent.get(key), key, positive=True) != expected: _fail('THREAD_INTENT_CONFLICT', key)
        if intent.get('hand') != 'right': _fail('UNSUPPORTED_HAND', 'right only')
        minor = _num(intent.get('minor_diameter_mm'), 'minor D', positive=True)
        lead = _num(intent.get('lead_length_mm'), 'tap lead', positive=True)
        angle = _num(intent.get('included_angle_degrees'), 'tap included angle', positive=True)
        d = effective['dimensions_mm']['D']
        if not (minor < d and angle < 180 and 0 < d-2*lead*math.tan(math.radians(angle/2)) < d):
            _fail('INVALID_THREAD_GEOMETRY', 'minor or explicit lead shape')
        if effective['required_flute_mm'] < geometry['required_flute_mm'] + lead:
            _fail('TAP_REACH_CONFLICT', 'overlay must cover required flute plus explicit lead')
        out.update(effective_id=overlay['effective_id'], dimensions_mm=effective['dimensions_mm'],
                   tap_override=overlay, thread_intent=intent)
    return out


def _child(row, tool, binding):
    """Original label normalization, strict ambiguity and explicit fallback consent.

    C5810 takes first equal label. Unlike that original precedence this adapter
    rejects duplicate label matches. A missing automatic label can use the
    strategy-name tier; arbitrary first-child fallback needs explicit child_id.
    """
    records = []
    for child in tool['original_record']['children']:
        label = child['label']['value'] or CODE_LABEL.get(child['code']['value'], '')
        records.append(dict(id=tool['source_id']+':child:'+str(child['offset']),
                            effective_label=label, original=copy.deepcopy(child)))
    f = row['fields']; p = int(f['process_type'])
    labels = [f['tool_parameters']] if f['tool_parameters'] not in ('', '{自动}') else [AUTO_CHILD.get(p, ''), f['name']]
    preferred = []; tier = None
    for label in labels:
        preferred = [r for r in records if label and r['effective_label'] == label]
        if preferred:
            tier = label
            break
    audit = dict(candidates=records, requested_labels=labels, matched_tier=tier,
        original_winner_id=preferred[0]['id'] if preferred else None,
        original_first_child_id=records[0]['id'] if records else None,
        selection_policy='unique named match; fallback only with explicit child identity')
    if len(preferred) > 1: _fail('AMBIGUOUS_CHILD', 'original first-match not used to suppress duplicate conflict')
    explicit = binding.get('child_id')
    selected = preferred[0] if preferred else None
    if explicit is not None:
        hits = [r for r in records if r['id'] == explicit]
        if len(hits) != 1 or selected and selected['id'] != explicit:
            _fail('CHILD_ID_CONFLICT', 'explicit child differs from the unique named tier')
        selected = hits[0]
        audit['explicit_selection'] = True
    audit['selected_id'] = selected['id'] if selected else None
    return selected['original'] if selected else None, audit


def resolve_source_fields(row, child=None):
    """Finite source intents, including newly recovered point/tap/bore flags.

    Shared143D00/1479F0 arithmetic only; does not guess later legacy writers.
    process17 side_stock is a diameter/radius input, NOT shared inheritance.
    No hole step-percent field exists in the19-column source.
    """
    p = _integer(row['fields']['process_type'], 'process_type')
    if p in (12, 13, 14):
        result = strategy.resolve_hole_fields(row, child=child)
        if not result['ok']: _fail('UNRESOLVED_SOURCE_FIELDS', str(result['errors']))
        return dict(fields=result['fields'], consumer_rva=result['consumer_rva'],
                    original_writer_ready=result['execution_ready'], source_resolver='xc_hole_strategy',
                    native_blockers=result['native_blockers'])
    if p not in FLAGS:
        _fail('UNKNOWN_PROCESS_FIELD_CONTRACT', 'process%d later consumption not generalized' % p)
    side, floor, depth = FLAGS[p]
    enabled = dict(spindle_rpm=True, cut_feed=True, side_stock=side, floor_stock=floor, depth_per_cut=depth)
    slots = dict(spindle_rpm=0x28, cut_feed=0x30, depth_per_cut=0x48, side_stock=0x50, floor_stock=0x58)
    fields = {}
    for key in NUMERIC:
        raw = row['fields'][key]; x = _num(raw, key)
        v = dict(raw=raw, raw_number=x, action='preserve', value=None, origin=None)
        fields[key] = v
        if not enabled[key]: v['rule']='disabled_by_original_caller'; continue
        feed = key in ('spindle_rpm', 'cut_feed')
        if feed and x <= -.999 or key == 'depth_per_cut' and abs(x+2) <= .01 or key.endswith('stock') and x <= -188:
            v['rule']='original_sentinel_preserves'; continue
        inherit = (feed and x <= 0 or key == 'depth_per_cut' and x < 0 or key.endswith('stock') and x < -88)
        value, origin = _child_value(child, slots[key]) if inherit else (x, dict(kind='strategy_literal'))
        if key == 'depth_per_cut' and value <= 0:
            if inherit: _fail('INVALID_INHERITED_DEPTH', 'consumed child must be positive')
            v['rule']='nonpositive_literal_depth_preserves'; continue
        if feed and value <= 0: _fail('INVALID_FEED', 'consumed S/F must be positive')
        v.update(action='write', value=value, origin=origin, rule='child' if inherit else 'literal',
                 unit='rpm' if key=='spindle_rpm' else 'mm/min' if key=='cut_feed' else 'mm')
    return dict(fields=fields, consumer_rva=PROCESSES[p][1], source_resolver=SCHEMA,
        original_writer_ready=False, native_blockers=['later legacy operation/cycle context not asserted'])


def _template(row, binding, process):
    t = binding.get('template')
    if not isinstance(t, dict): _fail('TEMPLATE_BINDING_REQUIRED', 'source and target identities required')
    for key in ('original_prt_path', 'reference'): _text(t.get(key), key)
    _sha(t.get('original_prt_sha256'))
    if t.get('source_template') != row['fields']['template'] or t.get('source_subtype') != row['fields']['subtype']:
        _fail('SOURCE_TEMPLATE_CONFLICT', 'original CSV template/subtype differ')
    if t.get('route') != 'independent_modern':
        _fail('LEGACY_TEMPLATE_ADAPTER_UNKNOWN', 'old PointToPoint not silently mapped to modern Cycle')
    if process in MODERN:
        expected = MODERN[process]
        _text(t.get('target_prt_path'), 'target PRT path')
        _sha(t.get('target_prt_sha256'))
        if (t.get('adapter'), t.get('target_template'), t.get('target_subtype'), t.get('cycle_type')) != (
                'xc_hole_cycles', 'hole_making', expected[1], expected[2]):
            _fail('CYCLE_TEMPLATE_CONFLICT', 'explicit exact modern adapter/subtype/standard cycle key required')
    return copy.deepcopy(t)


def _effective(fields, binding, key, *, positive=True):
    f = fields[key]
    if f['action'] == 'write': return f['value'], copy.deepcopy(f['origin'])
    baseline = binding.get('template_defaults', {}).get(key)
    if not isinstance(baseline, dict): _fail('TEMPLATE_BASELINE_REQUIRED', key+' preserves its own operation value')
    _text(baseline.get('reference'), 'fresh template baseline')
    if baseline.get('template_sha256') != binding['template']['target_prt_sha256']:
        _fail('TEMPLATE_BASELINE_CONFLICT', key)
    return _num(baseline.get('value'), key, positive=positive), dict(kind='explicit_template_baseline', **baseline)


def cycle_capability(process, *, tool, geometry, fields, binding):
    """Pure mirror of the current modern-cycle scope, not a native proof flag."""
    errors = []
    if process not in MODERN:
        return dict(ok=False, errors=[{11:'POINT_NATIVE_ADAPTER_REQUIRED', 13:'HOLE_MILL_SEQUENCE_ADAPTER_REQUIRED',
            16:'THREAD_MILL_ADAPTER_REQUIRED',17:'CHAMFER_SOURCE_PROCESS_MAPPING_UNKNOWN',
            18:'CHAMFER_MILL_PROCESS_MAPPING_UNKNOWN'}.get(process, 'UNSUPPORTED_PROCESS')])
    family, subtype, cycle = MODERN[process]
    if tool['family'] != family: errors.append('TOOL_PROCESS_FAMILY_CONFLICT')
    if geometry['termination'] != 'through': errors.append('MODERN_REQUIRES_SINGLE_THROUGH')
    dims = tool['dimensions_mm']; d = dims['D']; reach = geometry['required_flute_mm']
    if dims['R'] != 0: errors.append('UNQUALIFIED_CORNER_RADIUS')
    if abs(d-geometry['diameter_mm']) > 1.e-6:
        errors.append('PRE_DRILL_GEOMETRY_ADAPTER_REQUIRED' if process==12 and d < geometry['diameter_mm'] else 'DIAMETER_MISMATCH')
    if family == 'bore':
        shank = _num(tool['fields']['1B8']['value'], 'boring shank')
        if not 0 < shank < d-1.e-6 or dims['L'] < reach: errors.append('BORING_CLEARANCE_OR_REACH')
    elif dims['FL']+1.e-7 < reach: errors.append('FLUTE_BELOW_REACH')
    if family=='drill' and not 0 < _num(tool['fields']['230']['value'], 'point angle') < 180:
        errors.append('INVALID_DRILL_ANGLE')
    effective = {}; origins = {}
    for key in ('spindle_rpm','cut_feed') + (('depth_per_cut',) if family=='drill' else ()):
        effective[key], origins[key] = _effective(fields, binding, key)
    if family=='drill' and not 0 < effective['depth_per_cut'] <= dims['FL']:
        errors.append('DEPTH_EXCEEDS_FLUTE')
    if family=='tap':
        if abs(effective['cut_feed']-effective['spindle_rpm']*tool['thread_intent']['pitch_mm']) > 1.e-7:
            errors.append('SOURCE_FEED_CONFLICTS_WITH_SYNCHRONIZED_PITCH')
        if fields['depth_per_cut']['action']=='write': errors.append('TAP_DEPTH_CYCLE_MAPPING_UNKNOWN')
        # Original parent+536 also sets private O+4D0=2/O+4D8=row+5F0.
        # Its cycle-member semantics are unknown: do not call it feed or pitch.
        if binding.get('original_tap_extra_mode_enabled') is not False:
            errors.append('ORIGINAL_TAP_EXTRA_MODE_CONTEXT_REQUIRED')
        else:
            _text(binding.get('original_tap_extra_mode_reference'), 'tap+536 capture reference')
    floor, floor_origin = _effective(fields, binding, 'floor_stock', positive=False)
    if floor != 0: errors.append('NONZERO_SOURCE_FLOOR_MAPPING_UNKNOWN')
    effective['floor_stock'] = floor; origins['floor_stock'] = floor_origin
    tip = None
    if tool['family'] == family and 'INVALID_DRILL_ANGLE' not in errors:
        tip = _num(cycles.tip_extension(tool), 'existing cycle tip extension')
        if tip < 0: errors.append('INVALID_TIP_EXTENSION')
    return dict(ok=not errors, errors=errors, adapter='xc_hole_cycles', target_template='hole_making',
        target_subtype=subtype, cycle_type=cycle, effective_fields=effective, field_provenance=origins,
        tip_extension_mm=tip, expected_fedto_absolute_z_mm=geometry['bottom_z']-tip if tip is not None else None,
        native_readback_required=True, original_semantics_complete=False)


def plan_sequence(matched, *, source_bytes, source_path, library_bytes, library_path,
                  geometry, bindings, material_context, library_binding=None):
    """Return atomic all-row proposal or blocked diagnostics, without side effects."""
    out = dict(schema=SCHEMA, ok=False, sequence_ready=False, status='blocked', steps=[], operations=[],
        errors=[], native_verified=False, original_semantics_complete=False,
        order_policy='source row order, point prepass consistency, no cross-hole merge/reorder',
        required_parent_checks=['fresh source/geometry/template replay', 'atomic all-operation Undo',
            'per-op native tool/geometry/field readback', 'unique per-op CLSF/cycle and gouge checks',
            'save/reopen effective values and sequence order'])
    try:
        table, rows, feature, d, depth = _matched(matched, source_bytes, source_path)
        _geometry(geometry, feature, d, depth)
        material = _material(material_context, table)
        _text(library_path, 'tool library path')
        library = parse_bytes(library_bytes, library_path)
        if not isinstance(bindings, list) or any(not isinstance(b, dict) for b in bindings):
            _fail('INVALID_BINDINGS', 'one explicit binding per row')
        ids = [b.get('row_id') for b in bindings]
        if len(ids)!=len(set(ids)) or set(ids)!={r['id'] for r in rows}:
            _fail('BINDING_COVERAGE_CONFLICT', 'no missing, extra or duplicate row bindings')
        by_id = {b['row_id']: b for b in bindings}
        _json(bindings); _json(material_context); _json(geometry)
        out.update(source=table['source'], feature=copy.deepcopy(feature), geometry=copy.deepcopy(geometry),
            material=material, tool_library=dict(path=library_path,sha256=library['sha256']),
            source_row_ids=[r['id'] for r in rows], bound_tool_library=table['bound_tool_library'],
            source_identity_verified=True, original_grouping='12B660 context+35 merges via146420; not reproduced')
        if table['bound_tool_library'] is not None:
            # The shipped CSV label differs from the observed .ms name. Do not
            # invent a filename alias; parent must bind that label to exact bytes.
            if (not isinstance(library_binding, dict) or
                    library_binding.get('source_label') != table['bound_tool_library']['raw'] or
                    library_binding.get('library_sha256') != library['sha256'] or
                    not isinstance(library_binding.get('reference'), str) or
                    not library_binding['reference'].strip()):
                out['errors'].append(dict(code='SOURCE_LIBRARY_BINDING_REQUIRED',
                    detail='explicit CSV library label to actual library SHA256 mapping required'))
            else:
                _json(library_binding)
                out['library_binding'] = copy.deepcopy(library_binding)
        seen = set(); point_seen = False; nonpoint_seen = False
        for index, row in enumerate(rows):
            step = dict(index=index, row_id=row['id'], source_row=copy.deepcopy(row), errors=[],
                        depends_on=[rows[index-1]['id']] if index else [], ready=False)
            out['steps'].append(step)
            try:
                p = _integer(row['fields']['process_type'], 'process_type')
                step.update(process_type=p, process=PROCESSES.get(p, ('unknown', None))[0],
                            consumer_rva=PROCESSES.get(p, ('unknown', None))[1])
                if p not in PROCESSES: _fail('UNSUPPORTED_PROCESS', str(p))
                if p == 11:
                    if point_seen or nonpoint_seen: _fail('POINT_PREPASS_ORDER_CONFLICT', 'point must occur once before ordinary rows')
                    point_seen = True
                else: nonpoint_seen = True
                segment = _integer(row['fields']['hole_segment'], 'hole_segment')
                if segment not in (0, 1): _fail('UNSUPPORTED_SEGMENT', 'single recognized segment only; negative not repaired')
                binding = by_id[row['id']]
                step['binding'] = copy.deepcopy(binding)
                tool = _tool(binding, row, library, library_bytes, library_path, geometry)
                step['tool'] = tool
                key = (p, segment or 1, tool['source_id'])
                if key in seen: _fail('DUPLICATE_PROCESS_CONFLICT', 'same process/segment/tool occurs twice; no silent merge')
                seen.add(key)
                child, audit = _child(row, tool, binding); step['child_selection'] = audit
                resolved = resolve_source_fields(row, child); step['source_fields'] = resolved
                step['template'] = _template(row, binding, p)
                f = row['fields']
                nums = {k: _num(f[k], k) for k in ('top_offset','specified_depth','bottom_offset')}
                step['reference_fields'] = dict(start_type=_integer(f['start_type'], 'start_type'),
                    depth_type=_integer(f['depth_type'], 'depth_type'), hole_segment=segment, **nums)
                if p == 11:
                    step['point_intent'] = dict(specified_depth_mm=nums['specified_depth'],
                        original_operation_mode=1, target='legacy O+488=1/O+490=row+5D0', consumer_rva='0x12D990')
                if p in MODERN:
                    reference_policy = binding.get('reference_policy')
                    if not isinstance(reference_policy, dict) or reference_policy.get('mode') != 'independent_model_through':
                        _fail('REFERENCE_POLICY_REQUIRED', 'original start/depth modes are not modern equivalence')
                    _text(reference_policy.get('reference'), 'independent geometry policy')
                    step['reference_policy'] = copy.deepcopy(reference_policy)
                    if step['reference_fields']['start_type'] not in (11,14) or step['reference_fields']['depth_type'] != 11 or any(nums.values()):
                        _fail('SOURCE_REFERENCE_MODE_UNMAPPED', 'only zero-offset original model-depth through scope proposed')
                capability = cycle_capability(p,tool=tool,geometry=geometry,fields=resolved['fields'],binding=binding)
                step['capability'] = capability
                step['errors'].extend(dict(code=e,detail='explicit independent adapter scope') for e in capability['errors'])
                if p == 15:
                    minor = tool['thread_intent']['minor_diameter_mm']
                    prep = binding.get('pre_drill')
                    if not isinstance(prep, dict): _fail('PRE_DRILL_INTENT_REQUIRED', 'no nominal-minus-pitch inference')
                    if prep.get('kind') == 'source_row':
                        earlier = next((s for s in out['steps'][:-1] if s['row_id']==prep.get('row_id')), None)
                        if not earlier or earlier.get('process_type') != 12 or 'tool' not in earlier:
                            _fail('PRE_DRILL_ORDER_CONFLICT', 'must reference an earlier original drill row')
                        if abs(earlier['tool']['dimensions_mm']['D']-minor)>1.e-6:
                            _fail('PRE_DRILL_DIAMETER_CONFLICT', 'drill D differs from explicit minor D')
                        if earlier['row_id'] not in step['depends_on']: step['depends_on'].append(earlier['row_id'])
                    elif prep.get('kind') == 'existing_bore':
                        _text(prep.get('reference'), 'pre-drill capture')
                        if prep.get('analysis_sha256') != geometry['analysis_sha256']:
                            _fail('PRE_DRILL_STALE', 'current geometry identity required')
                        if abs(_num(prep.get('diameter_mm'),'pre-drill D')-minor)>1.e-6 or _num(prep.get('depth_mm'),'pre-drill depth')<depth:
                            _fail('PRE_DRILL_GEOMETRY_CONFLICT', 'explicit minor bore reach')
                    else: _fail('PRE_DRILL_INTENT_REQUIRED', 'existing_bore or earlier source_row')
                    step['pre_drill'] = copy.deepcopy(prep)
                step['ready'] = not step['errors']
                if step['ready']:
                    step['operation_request'] = dict(kind='hole_drilling',adapter=capability['adapter'],
                        template=capability['target_template'],subtype=capability['target_subtype'],
                        cycle_type=capability['cycle_type'],source_row_id=row['id'],
                        automatic_feature_id=feature['id'],face_tags=[geometry['face_tag']],
                        tool_source_id=tool['source_id'],tool_effective_id=tool['effective_id'],
                        hole=dict(center=copy.deepcopy(geometry['center']),diameter=geometry['diameter_mm'],
                            depth=depth,entry_z=geometry['entry_z'],bottom_z=geometry['bottom_z'],through=True),
                        auto_config_fields=copy.deepcopy(capability['effective_fields']),
                        cycle_max_step_mm=capability['effective_fields'].get('depth_per_cut') if p==12 else None,
                        stock_top_mm=0.,bottom_offset_mm=0.,
                        expected_fedto_absolute_z_mm=capability['expected_fedto_absolute_z_mm'])
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                step['errors'].append(dict(code=getattr(exc,'code','INVALID_STEP'),detail=str(exc)))
            if step['errors']: out['errors'].append(dict(row_id=row['id'],errors=copy.deepcopy(step['errors'])))
        if not out['errors']:
            out.update(ok=True, sequence_ready=True, status='independent_sequence_ready', operations=copy.deepcopy(out['steps']))
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        out['errors'].append(dict(code=getattr(exc,'code','INVALID_SEQUENCE'),detail=str(exc)))
    out['contract_sha256'] = _hash(out)
    return out


def assert_current(prepared, **fresh_request):
    """Reparse bytes, rematch predicates and replay all gates before parent use."""
    current = plan_sequence(**fresh_request)
    if _hash(prepared) != _hash(current): _fail('SEQUENCE_CHANGED', 'fresh sequence differs')
    if not current['sequence_ready']: _fail('SEQUENCE_BLOCKED', 'no executable partial prefix')
    return current
