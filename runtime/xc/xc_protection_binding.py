"""Fresh automatic-plan hooks for bounded +Z rectangular-face protection.

No NX import, session lookup, Commit, Generate, export, Undo or source writes.
Only a SINGLE proven rectangular +Z face and rough flat/bull cutters qualify.
Explicit exclusions block the whole request: deleting a feature does not make
BODY rough safe. Other operations cannot bypass protection by empty face lists.
BODY and regional rough may both select the protected face: protection is a
CheckGeometry/global-stock/final-sweep constraint, not an exclude_* selector.

Parent integration (all execution hooks INSIDE the same Undo transaction):
  1. After fresh analyze + native enrichment + recognize_extended and complete
     automatic operation selection: plan(a, g, operations, config['face_policy']).
     Config is {'selectors': {'protect_colors': [USER_EXPLICIT_COLOR], ...},
                'check_stock_mm': .75, 'tolerance_mm': .001}. No external scope.
     Set each rough auto_config['tolerance'] to the requested policy tolerance
     BEFORE freezing intent, so core's ordinary parameter readback agrees.
  2. Generate must re-analyze/enrich/recognize/re-plan and replay the stored plan.
     Preserve a deep copy of the complete fresh operations BEFORE core appends
     runtime readbacks. This is fresh['operations'], NOT an old plan's op list.
     fresh = dict(analysis=a, graph=g, operations=intents, face_policy=config).
     Recapture analysis/graph at every hook; source bytes are rehashed here.
  3. After actual op/tool/geometry-parent creation, bind_operation; after ordinary
     _configure_contour, apply BEFORE Commit. Reopen after Commit and invoke
     require_committed BEFORE either batch or StepRun generation. Never override
     the old face_policy gate globally; only this bounded transaction may proceed.
  4. After FINAL generation/normalization, native gouge-check, and exporting only
     this final operation: finalize with a reopened builder, original CLSF bytes,
     cam_export receipt and cam_verification receipt. finalize_all before success.
     Any exception must Undo the ENTIRE parent transaction, including earlier ops.
     No later path regeneration/edit is allowed after these final gates.

native = dict(part=part, body=body, operation_object=op, tool_object=tool,
              machine_tool_view=NX.CAM.CAMSetup.View.MachineTool,
              geometry_view=NX.CAM.CAMSetup.View.Geometry,
              ask_tool_double=uf.Param.AskDoubleValue)
The native helper may require additional readback callbacks; pass those unchanged.
Faces are resolved from the supplied current body, never supplied as stale scope.

Source manifests bind current core/planner/graph/policy/parser code, original
frame CSV/template, every selected tool library, and optional source_paths. Caller
must load those same code bytes and attest fresh capture/export association.
Exact snapshots reject geometry/metadata changes. normalize_repeat_volume permits
only UF's repeated scalar mass-volume jitter <=1e-8 mm^3 when EVERY other captured
field is byte-identical canonical JSON. Its raw measurement is retained by the
caller. Coordinates, normals, tags and metadata are never rounded or migrated.
NX may uppercase operation names. Binding compares names using upper(), rejects
case-colliding planned names, and preserves both planned name and native_name.
Actual native tags remain exact; exported section/receipt names match native_name.
The digest is an integrity check, not authentication of caller-supplied evidence.

No complete-part, holder, inter-operation-travel or production claim. The existing
protected_feature_edit01_probe.json is evidence for the bounded native mechanism,
not native acceptance of this new integration module.
"""
import copy
import hashlib
import json
import math
from pathlib import Path

import xc_face_policy as policy
import xc_face_policy_native as native_policy
import xc_feature_recognition as recognition
import xc_ms_strategy as frame_source
import xc_tool_presets as tool_source

VERSION = '0.1.0-candidate'
ROUTE = 'operation_check_stock'
ROOT = Path(__file__).resolve().parent
_MODULES = ('complex_cam', 'auto_cam', 'xc_auto_plan', 'xc_auto_tools',
            'xc_auto_strategy', 'xc_ms_strategy', 'xc_tool_process',
            'xc_tool_presets', 'xc_strategy_native', 'xc_template_routes',
            'xc_feature_recognition', 'xc_native_features', 'xc_face_policy',
            'xc_face_policy_native', 'xc_protection_binding', 'cam_export',
            'cam_verification')


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
        allow_nan=False, separators=(',', ':')).encode('ascii')).hexdigest()


def normalize_repeat_volume(reference, captured):
    """Normalize only repeated UF volume noise with exact remaining snapshot.

    This does not grant permission after geometry edits, and does not replace
    replay's source/graph/config/native binding checks. Inputs remain unchanged.
    """
    if not isinstance(reference, dict) or not isinstance(captured, dict):
        raise ValueError('Explicit complete capture dictionaries required')
    key = 'native_volume_mm3'
    expected, measured = reference.get(key), captured.get(key)
    if any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0 for v in (expected, measured)):
        raise ValueError('Finite positive repeated native volume required')
    rest = lambda a: {k:v for k,v in a.items() if k != key}
    if _digest(rest(reference)) != _digest(rest(captured)):
        raise ValueError('Protected geometry or metadata changed outside repeated UF volume')
    if not math.isclose(expected, measured, rel_tol=0., abs_tol=1.e-8):
        raise ValueError('Repeated native volume differs by more than 1e-8 mm^3')
    normalized = copy.deepcopy(captured)
    normalized[key] = expected
    evidence = dict(reference_volume_mm3=expected, measured_volume_mm3=measured,
        absolute_delta_mm3=abs(expected-measured), absolute_tolerance_mm3=1.e-8,
        remaining_snapshot_exact=True, captured_sha256=_digest(captured),
        normalized_sha256=_digest(normalized))
    return normalized, evidence


def _sealed(value, key):
    return dict(value, **{key: _digest(value)})


def _check_seal(value, key):
    if not isinstance(value, dict) or value.get(key) != _digest({k: v for k, v in value.items() if k != key}):
        raise ValueError('Changed protection receipt: ' + key)


def _number(value, name, *, positive=False):
    if type(value) not in (int, float):
        raise ValueError(name + ': finite numeric non-bool required')
    try:
        valid = math.isfinite(value) and 0 <= value <= 1.e6 and (not positive or value > 0)
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError(name + ': outside finite supported range')
    return float(value)


def _tag(value):
    if type(value) is not int or value <= 0:
        raise ValueError('Positive integer native tag required')
    return value


def _request(config):
    if not isinstance(config, dict) or set(config) != {'selectors', 'check_stock_mm', 'tolerance_mm'}:
        raise ValueError('face_policy requires only selectors/check_stock_mm/tolerance_mm; external scope forbidden')
    selectors = config['selectors']
    if not isinstance(selectors, dict) or set(selectors) - set(policy.SELECTORS) or not any(selectors.values()):
        raise ValueError('Explicit nonempty face selectors required')
    stock = _number(config['check_stock_mm'], 'check_stock_mm')
    tolerance = _number(config['tolerance_mm'], 'tolerance_mm', positive=True)
    if tolerance > .1:
        raise ValueError('Protection tolerance must be <= 0.1 mm')
    return dict(selectors=copy.deepcopy(selectors), check_stock_mm=stock, tolerance_mm=tolerance)


def _sources(operations, source_paths):
    paths = {name: ROOT / (name + '.py') for name in _MODULES}
    paths.update(clsf_parser=ROOT / 'validation/verify_clsf.py',
                 tool_library_reader=ROOT / 'ms_tool_library_reader.py',
                 original_frame_csv=frame_source.SOURCE, original_frame_template=frame_source.TEMPLATE)
    if source_paths is not None:
        if not isinstance(source_paths, dict) or any(not isinstance(k, str) or not k or k in paths or k.startswith('tool:') for k in source_paths):
            raise ValueError('Additional source_paths cannot replace mandatory sources')
        paths.update(source_paths)
    expected = {}
    for op in operations:
        tool = op.get('auto_tool')
        if not isinstance(tool, dict) or not isinstance(tool.get('source'), str) or not tool['source']:
            raise ValueError('Automatic source-bound tool required for every protected operation')
        label = 'tool:' + op['name']
        paths[label] = tool['source']
        expected[label] = tool.get('sha256')
    hashes = policy.hash_sources(paths)
    if any(hashes[k] != v for k, v in expected.items()):
        raise ValueError('Selected tool library SHA differs from current source bytes')
    libraries = {}
    for op in operations:
        tool = op['auto_tool']
        source = str(Path(tool['source']).resolve())
        if source not in libraries:
            libraries[source] = tool_source.parse_bytes(Path(source).read_bytes(), source)
        parsed = libraries[source]
        if parsed['sha256'] != tool['sha256']:
            raise ValueError('Tool library changed while reading its selected record')
        rows = [r for r in parsed['records'] if r['index'] == tool.get('index') and r['offset'] == tool.get('offset')]
        if len(rows) != 1:
            raise ValueError('Selected row is absent/ambiguous in the actual tool library')
        row = rows[0]
        ident = '%s:%d:%d' % (parsed['sha256'], row['index'], row['offset'])
        dims = {k: row['fields_by_memory_offset'][offset]['value']
                for k, offset in (('D', '1B0'), ('R', '1D0'), ('L', '268'), ('FL', '2B0'))}
        family = {101: 'flat', 103: 'bull_nose'}.get(row['integers_a'][0]['value'])
        if (tool.get('id') != ident or tool.get('selected_id') != ident or not family or
                tool.get('sourcekind') != family or _digest(tool.get('dimensions_mm')) != _digest(dims)):
            raise ValueError('Selected tool identity/family/dimensions differ from original library row')
    return dict(paths={k: str(Path(v).resolve()) for k, v in sorted(paths.items())}, hashes=hashes)


def _rectangle(analysis, tag):
    face = next(f for f in analysis['faces'] if f['tag'] == tag)
    edges = {e['tag']: e for e in analysis.get('edges', [])}
    boundary = recognition.analyze_face_boundary(analysis, tag)
    if (not recognition._horizontal(face) or not recognition._rectangle(face, edges)
            or boundary['status'] != 'proven' or len(boundary['loops']) != 1
            or len(boundary['loops'][0]['segments']) != 4
            or any(s['kind'] != 'line' for s in boundary['loops'][0]['segments'])
            or face['normal'] != [0., 0., 1.]):
        raise ValueError('Protection requires one proven four-line +Z rectangle, not a bbox')
    b, z = face['bounds'], face['point'][2]
    guard = native_policy.XY_GUARD_MM
    if (any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1.e6 for v in [*b, z]) or
            b[3] <= b[0] or b[4] <= b[1] or max(abs(b[i]-z) for i in (2, 5)) > guard):
        raise ValueError('Degenerate/out-of-range or noncoplanar protected face')
    for eid in face['edge_tags']:
        for p in edges[eid]['vertices']:
            if (abs(p[2]-z) > guard or min(abs(p[0]-b[0]), abs(p[0]-b[3])) > guard or
                    min(abs(p[1]-b[1]), abs(p[1]-b[4])) > guard):
                raise ValueError('Protected rectangle corner differs from native analytic plane')
    return dict(face_tag=tag, bounds=copy.deepcopy(face['bounds']), z_mm=face['point'][2],
                descriptor=recognition.geometry_signature(analysis, [tag]))


def _cutter(spec):
    tool = spec['auto_tool']
    ident, kind = tool.get('selected_id'), tool.get('sourcekind')
    if not isinstance(ident, str) or not ident or tool.get('id') != ident:
        raise ValueError('Explicit consistent selected source row identity required')
    dims = tool.get('dimensions_mm')
    if not isinstance(dims, dict) or set(dims) != {'D', 'R', 'L', 'FL'}:
        raise ValueError('Explicit source D/R/L/FL required')
    d = {k: _number(v, k, positive=k != 'R') for k, v in dims.items()}
    if d['FL'] > d['L'] or not (kind == 'flat' and d['R'] == 0 or kind == 'bull_nose' and 0 < d['R'] < d['D']/2):
        raise ValueError('Only valid flat/bull_nose source cutters qualify')
    return dict(kind=kind, selected_id=ident, dimensions_mm=d)


def plan(analysis, graph, operations, face_policy, *, source_paths=None):
    """Build scope INSIDE the fresh plan. Nonempty unmatched/unknown rules reject.

    Does not mutate/filter operations or add native tags before creation. All
    requested operations are retained and sealed, including complete auto_config.
    Call only when face_policy is not None; None keeps parent's existing route.
    """
    request = _request(face_policy)
    if not isinstance(operations, (list, tuple)) or not operations or any(not isinstance(o, dict) for o in operations):
        raise ValueError('Complete nonempty proposed operation list required')
    names = [o.get('name') for o in operations]
    if (any(not isinstance(n, str) or not n.strip() for n in names) or
            len({n.upper() for n in names}) != len(names)):
        raise ValueError('Unique explicit operation names required, ignoring case')
    sources = _sources(operations, source_paths)
    scope = policy.make_scope(analysis, graph, source_hashes=sources['hashes'])
    config = dict(request['selectors'], scope=scope, check_stock_mm=request['check_stock_mm'],
                  tolerance_mm=request['tolerance_mm'])
    resolved = policy.resolve(analysis, graph, config, source_hashes=sources['hashes'], operations=operations)
    if not resolved['ok'] or resolved['unknown_face_tags']:
        raise ValueError('Unknown selector metadata; protection cannot be silently omitted')
    # Protect also marks a feature excluded internally. Distinguish actual
    # exclude_* user hits, including a face simultaneously protected/excluded.
    if any(any(e.startswith('exclude_') for e in row['evidence']) for row in resolved['face_decisions']):
        raise ValueError('Explicit exclusion rejects all operations: BODY rough avoidance is unproven')
    if len(resolved['protected_face_tags']) != 1:
        raise ValueError('Exactly one matched protected face required; no-match is not permission')
    rectangle = _rectangle(analysis, resolved['protected_face_tags'][0])
    rows = []
    for op in operations:
        if op.get('kind') != 'rough':
            raise ValueError('Protected request supports only bounded rough operations')
        # The base policy marks protect_* faces/features excluded as a fail-closed
        # default. This bounded native route permits their rough selection only;
        # actual exclude_* hits were rejected above for the entire request.
        local = op.get('auto_config')
        if (not isinstance(local, dict) or
                _number(local.get('tolerance'), 'auto_config.tolerance', positive=True) != request['tolerance_mm']):
            raise ValueError('Set rough auto_config.tolerance to face_policy tolerance before freezing plan intent')
        rows.append(dict(name=op['name'], intent=copy.deepcopy(op), cutter=_cutter(op)))
    return _sealed(dict(version=VERSION, route=ROUTE, request=request, sources=sources,
        scope=scope, policy=resolved, protected_rectangle=rectangle, operations=rows,
        status='planned_pending_native_binding_and_final_export', generation_allowed=False,
        native_verified=False, whole_part_complete=False, production=False), 'binding_sha256')


def replay(planned, analysis, graph, operations, face_policy, *, source_paths=None):
    """Exact fresh re-planning gate, including core/graph/config/library changes."""
    _check_seal(planned, 'binding_sha256')
    current = plan(analysis, graph, operations, face_policy, source_paths=source_paths)
    if _digest(current) != _digest(planned):
        raise ValueError('Stale protection plan: owner/snapshot/graph/source/config/operation intent changed')
    return current


def _context(planned, name, fresh, native):
    current = replay(planned, **fresh)
    if not isinstance(name, str):
        raise ValueError('Explicit operation name required')
    rows = [r for r in current['operations'] if r['name'].upper() == name.upper()]
    if len(rows) != 1:
        raise ValueError('Operation is not in the complete protected plan')
    row = rows[0]
    op, tool = native['operation_object'], native['tool_object']
    if not isinstance(op.Name, str) or op.Name.upper() != row['name'].upper():
        raise ValueError('Native operation name differs from planned identity')
    operation = dict(row['intent'], name=op.Name, planned_name=row['name'], operation_tag=_tag(op.Tag),
                     geometry_parent_tag=_tag(op.GetParent(native['geometry_view']).Tag))
    cutter = dict(row['cutter'], tool_tag=_tag(tool.Tag))
    context = dict(policy=current['policy'], analysis=fresh['analysis'], graph=fresh['graph'],
        source_hashes=current['sources']['hashes'], operation=operation, cutter=cutter, route=ROUTE)
    faces = list(native['body'].GetFaces())
    wanted = current['policy']['protected_face_tags']
    selected = [face for face in faces if face.Tag in wanted]
    if sorted(face.Tag for face in selected) != wanted:
        raise ValueError('Protected face absent/ambiguous in supplied current body')
    if set(native) & set(context) or 'faces' in native:
        raise ValueError('Native arguments may not replace fresh context or face selection')
    return current, context, dict(native, faces=selected)


def bind_operation(planned, operation_name, *, fresh, native):
    """Bind actual created op/tool/parent IDs. No simulated/planned native tags."""
    current, context, objects = _context(planned, operation_name, fresh, native)
    contract = native_policy.prepare(**context)
    # Owner checks are repeated by the native helper with the actual builder.
    policy._native_context(context['policy'], context['analysis'], context['graph'],
        context['source_hashes'], objects['part'], objects['body'], objects['faces'])
    return _sealed(dict(binding_sha256=current['binding_sha256'], name=context['operation']['planned_name'],
                        native_name=context['operation']['name'],
                        contract=contract), 'bound_sha256')


def _bound_context(planned, bound, fresh, native):
    _check_seal(bound, 'bound_sha256')
    current, context, objects = _context(planned, bound['name'], fresh, native)
    expected = _sealed(dict(binding_sha256=current['binding_sha256'], name=context['operation']['planned_name'],
        native_name=context['operation']['name'],
        contract=native_policy.prepare(**context)), 'bound_sha256')
    if _digest(expected) != _digest(bound):
        raise ValueError('Native binding/plan changed since operation creation')
    return context, objects


def apply(builder, planned, bound, *, fresh, native):
    """After normal rough configuration, before Commit; exceptions require Undo."""
    context, objects = _bound_context(planned, bound, fresh, native)
    return native_policy.apply_check_geometry(builder, bound['contract'], **context, **objects)


def require_committed(builder, planned, bound, *, fresh, native):
    """Reopened builder gate BEFORE generation; never certifies the future path."""
    context, objects = _bound_context(planned, bound, fresh, native)
    readback = native_policy.readback_check_geometry(builder, bound['contract'], **context, **objects)
    if (readback.get('route') != ROUTE or
            readback.get('tolerance_mapping') != 'CutParameters.Tolerances.Value0/Value1'):
        raise ValueError('Global CheckStock/tolerance committed native readback not qualified')
    return dict(status='ready_for_transactional_generation_only', readback=readback,
        bound_sha256=bound['bound_sha256'], requires_final_export=True, native_verified=False,
        whole_part_complete=False, production=False)


def _receipt_row(receipt, op, part, *, gouge=False, single=False):
    if receipt.get('ok') is not True or receipt.get('part_path') != part.FullPath:
        raise ValueError('Final native receipt failed or belongs to a different part')
    rows = receipt.get('operations')
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise ValueError('Explicit native operation receipt rows required')
    matches = [r for r in rows if r.get('tag') == op.Tag or r.get('name') == op.Name]
    if len(matches) != 1 or single and len(rows) != 1:
        raise ValueError('Final operation evidence missing or ambiguous')
    row = matches[0]
    if row.get('name') != op.Name or type(row.get('tag')) is not int or row['tag'] != op.Tag:
        raise ValueError('Final native operation receipt identity mismatch')
    if row.get('native_path_valid') is not True or row.get('path_exists') is not True or not op.AskPathExists():
        raise ValueError('Final native path missing or invalid')
    for key, actual in (('length_mm', op.GetToolpathLength()), ('cutting_length_mm', op.GetToolpathCuttingLength())):
        if _number(row.get(key), key, positive=True) != _number(actual, key, positive=True):
            raise ValueError('Path metrics changed since native verification/export')
    if gouge and (receipt.get('native_gouge_check') is not True or
                  any(row.get(k) is not True for k in ('gouge_check_passed', 'path_unchanged', 'native_path_valid_after', 'path_exists_after')) or
                  type(row.get('gouge_count')) is not int or row['gouge_count'] != 0):
        raise ValueError('Final native gouge check did not pass')
    return copy.deepcopy(row)


def finalize(builder, planned, bound, *, fresh, native, clsf_bytes, export_receipt,
             gouge_receipt, encoding='utf-8-sig'):
    """Reparse UNIQUE final-op CLSF and actual reopened CheckStock/tool binding.

    Receipts must come from the final current path. No cached boolean is accepted
    for sweep proof; original bytes are re-parsed by native_policy. Parent owns
    export association and path freshness (length metrics are not a path hash).
    """
    context, objects = _bound_context(planned, bound, fresh, native)
    op, part = native['operation_object'], native['part']
    if not isinstance(clsf_bytes, bytes) or not clsf_bytes:
        raise ValueError('Original nonempty final CLSF bytes required')
    sha = hashlib.sha256(clsf_bytes).hexdigest()
    if (export_receipt.get('ok') is not True or export_receipt.get('artifact_written') is not True or
            export_receipt.get('units') != 'mm' or export_receipt.get('part_path') != part.FullPath or
            export_receipt.get('operations') != [op.Name] or export_receipt.get('sha256') != sha or
            export_receipt.get('bytes') != len(clsf_bytes)):
        raise ValueError('Exactly this final single-operation export and byte SHA required')
    export_row = _receipt_row(export_receipt.get('native_path_check', {}), op, part, single=True)
    gouge_row = _receipt_row(gouge_receipt, op, part, gouge=True)
    contract = bound['contract']
    association = dict(kind='single_operation_clsf_export', operation_tag=op.Tag,
        contract_sha256=contract['contract_sha256'], scope_sha256=contract['scope_sha256'], clsf_sha256=sha)
    qualified = native_policy.require_qualified_export(builder, contract, clsf_bytes=clsf_bytes,
        export_binding=association, encoding=encoding, **context, **objects)
    if qualified.get('export_qualified') is not True:
        raise ValueError('Native helper did not qualify this export')
    return _sealed(dict(status='qualified_final_export_only', binding_sha256=planned['binding_sha256'],
        bound_sha256=bound['bound_sha256'], name=bound['name'], native_name=op.Name, operation_tag=op.Tag,
        qualified=qualified, export_path_row=export_row, native_gouge_row=gouge_row,
        native_verified=False, whole_part_complete=False, production=False), 'final_sha256')


def finalize_all(planned, receipts, *, fresh):
    """Last gate before parent success: exact complete op order, no omitted ops."""
    current = replay(planned, **fresh)
    if not isinstance(receipts, (list, tuple)) or len(receipts) != len(current['operations']):
        raise ValueError('Every protected operation needs its own final export qualification')
    tags = []
    for row, expected in zip(receipts, current['operations']):
        _check_seal(row, 'final_sha256')
        if (row.get('binding_sha256') != current['binding_sha256'] or row.get('name') != expected['name'] or
                not isinstance(row.get('native_name'), str) or row['native_name'].upper() != expected['name'].upper() or
                row.get('status') != 'qualified_final_export_only' or row['qualified'].get('export_qualified') is not True):
            raise ValueError('Incomplete/foreign/reordered final protection receipts')
        tags.append(_tag(row['operation_tag']))
    if len(set(tags)) != len(tags):
        raise ValueError('One native operation cannot satisfy multiple plan intents')
    return dict(status='all_final_exports_qualified_bounded_scope', binding_sha256=current['binding_sha256'],
        final_sha256s=[r['final_sha256'] for r in receipts], operation_tags=tags,
        whole_part_complete=False, native_verified=False, production=False)
