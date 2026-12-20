"""Explicit, snapshot-scoped +Z face policy. Import and resolve never call NX.

No vendor color mapping, attribute coercion or permanent tag identity is inferred.
Exclusion filters features; protection also BLOCKS unproven cutter sweeps, including
whole-body roughing. CheckGeometry configuration/readback alone NEVER lifts that
block. Parent owns fresh capture, builder transaction, native validation and routing.
"""
import copy
import hashlib
import json
import math
from pathlib import Path
import re

import xc_feature_recognition as recognition

VERSION = '0.1.0-candidate'
SELECTORS = tuple(prefix + suffix for prefix in ('protect_', 'exclude_')
                  for suffix in ('face_tags', 'colors', 'attributes'))


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def _tag(value):
    if type(value) is not int or value <= 0:
        raise ValueError('Native tags must be positive integers')
    return value


def _finite(value, name, zero=False):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or (value < 0 if zero else value <= 0)):
        raise ValueError(name + ' must be finite and ' + ('nonnegative' if zero else 'positive'))
    return float(value)


def _scalar(value):
    return value is None or type(value) in (str, bool, int) or type(value) is float and math.isfinite(value)


def _hashes(hashes):
    if (not isinstance(hashes, dict) or not hashes
            or any(not isinstance(k, str) or not k or not isinstance(v, str)
                   or not re.fullmatch('[0-9a-f]{64}', v) for k, v in hashes.items())):
        raise ValueError('Nonempty source_hashes with explicit labels and lowercase SHA256 required')
    return dict(sorted(hashes.items()))


def hash_sources(paths):
    """Read-only disk helper. Pass {label: actual_path}; no inferred source files."""
    if not isinstance(paths, dict) or not paths:
        raise ValueError('Explicit source label/path mapping required')
    return _hashes({name: hashlib.sha256(Path(path).read_bytes()).hexdigest() for name, path in paths.items()})


def _validate_graph(analysis, graph):
    if analysis.get('units') != 'mm' or graph.get('units') != 'mm' or graph.get('direction') != [0., 0., 1.]:
        raise ValueError('Face policy supports the explicit absolute +Z millimetre graph only')
    for key in ('part_tag', 'body_tag'):
        if _tag(analysis[key]) != graph.get(key):
            raise ValueError('Analysis/graph owner differs: ' + key)
    tags = [_tag(f['tag']) for f in analysis['faces']]
    if not tags or len(set(tags)) != len(tags):
        raise ValueError('Unique fresh face inventory required')
    for face in analysis['faces']:
        for key in ('part_tag', 'body_tag'):
            if key in face and face[key] != analysis[key]:
                raise ValueError('Foreign face owner: ' + key)
    for edge in analysis.get('edges', []):
        if edge.get('body_tag') != analysis['body_tag']:
            raise ValueError('Foreign or missing edge body owner')
    # Compare canonical JSON, not Python equality (which equates True and 1).
    if _digest(recognition.recognize_extended(analysis)) != _digest(graph):
        raise ValueError('Graph differs from fresh recognize_extended(analysis)')


def make_scope(analysis, graph, *, source_hashes):
    """Bind one supplied snapshot. Caller MUST capture it fresh before invoking.

    Does not claim a caller-supplied snapshot/hash is live or freshly read on disk.
    Regenerate after edits/reopen; old explicit tag policy is not migrated silently.
    """
    _validate_graph(analysis, graph)
    value = dict(version=VERSION, part_tag=analysis['part_tag'], body_tag=analysis['body_tag'],
                 units='mm', direction=[0., 0., 1.], analysis_sha256=_digest(analysis),
                 graph_sha256=_digest(graph), source_hashes=_hashes(source_hashes))
    return dict(value, sha256=_digest(value))


def _config(config, scope, faces):
    if not isinstance(config, dict) or set(config) - set(SELECTORS) - {'scope', 'check_stock_mm', 'tolerance_mm'}:
        raise ValueError('Unknown face policy config key')
    if _digest(config.get('scope')) != _digest(scope):
        raise ValueError('Stale policy scope: part/body/geometry/metadata/graph/source hashes changed')
    result = copy.deepcopy(config)
    for key in SELECTORS:
        attrs = key.endswith('attributes')
        value = result.setdefault(key, {} if attrs else [])
        if attrs:
            if not isinstance(value, dict) or any(not isinstance(k, str) or not k or not _scalar(v) for k, v in value.items()):
                raise ValueError(key + ' requires exact title/typed JSON scalar values')
        else:
            if not isinstance(value, (list, tuple)) or any(type(v) is not int or v < (1 if key.endswith('face_tags') else 0) for v in value):
                raise ValueError(key + ' requires explicit integer values (no vendor defaults)')
            if len(set(value)) != len(value):
                raise ValueError('Duplicate selector: ' + key)
            if key.endswith('face_tags') and set(value) - faces:
                raise ValueError('Explicit selected face is absent from fresh body: ' + key)
            result[key] = sorted(value)
    if any(result[k] for k in SELECTORS if k.startswith('protect_')):
        result['check_stock_mm'] = _finite(result.get('check_stock_mm'), 'check_stock_mm', True)
        result['tolerance_mm'] = _finite(result.get('tolerance_mm'), 'tolerance_mm')
    else:
        for key in ('check_stock_mm', 'tolerance_mm'):
            if key in result: result[key] = _finite(result[key], key, key == 'check_stock_mm')
    return result


def _match(face, config, prefix):
    """Selector classes OR; attribute dictionary is AND, exact typed equality.

    Unknown metadata never becomes a negative match. Known false conjunct can
    resolve an AND to false, even if another title is unreadable.
    """
    matched, unknown = [], []
    if face['tag'] in config[prefix + 'face_tags']:
        matched.append(prefix + 'face_tags')
    colors = config[prefix + 'colors']
    if colors:
        color = face.get('color')
        if type(color) is not int or color < 0:
            unknown.append(prefix + 'colors:missing_or_invalid_native_color')
        elif color in colors:
            matched.append(prefix + 'colors')
    expected = config[prefix + 'attributes']
    if expected:
        values = face.get('attributes')
        readback = face.get('attribute_readback')
        if (not isinstance(values, dict) or not isinstance(readback, dict)
                or readback.get('source') != 'NXObject.GetUserAttributes'
                or not isinstance(readback.get('unsupported_or_duplicate_titles'), list)
                or any(not isinstance(t, str) for t in readback['unsupported_or_duplicate_titles'])):
            unknown.append(prefix + 'attributes:missing_complete_native_readback')
        else:
            unresolved, mismatch = [], False
            bad = readback['unsupported_or_duplicate_titles']
            for title, desired in expected.items():
                if title in bad or title in values and not _scalar(values[title]):
                    unresolved.append(title)
                elif title not in values or type(values[title]) is not type(desired) or values[title] != desired:
                    mismatch = True
            if not mismatch:
                if unresolved:
                    unknown.append(prefix + 'attributes:unreadable_titles:' + ','.join(sorted(unresolved)))
                else:
                    matched.append(prefix + 'attributes')
    # A true OR selector makes this action definite even if another selector is unknown.
    return dict(matched=bool(matched), evidence=matched, unknown=[] if matched else unknown)


def _nested_face_tags(value):
    result = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key.endswith('face_tags') and isinstance(item, list):
                result.update(_tag(t) for t in item)
            elif isinstance(item, (dict, list)):
                result.update(_nested_face_tags(item))
    elif isinstance(value, list):
        for item in value: result.update(_nested_face_tags(item))
    return result


def resolve(analysis, graph, config, *, source_hashes, operations=()):
    """Pure plan; invalid/stale binding raises ValueError, unknowns return blocked.

    Does not modify graph/analysis/config or delete operation geometry. Consumers
    must use per-feature decisions AND the operation gate; filtering alone is unsafe.
    """
    scope = make_scope(analysis, graph, source_hashes=source_hashes)
    fmap = {f['tag']: f for f in analysis['faces']}
    c = _config(config, scope, set(fmap))
    rows = []
    for tag in sorted(fmap):
        p, e = _match(fmap[tag], c, 'protect_'), _match(fmap[tag], c, 'exclude_')
        rows.append(dict(face_tag=tag, protected=p['matched'], excluded=e['matched'] or p['matched'],
                         protection_unknown=p['unknown'], exclusion_unknown=e['unknown'],
                         evidence=p['evidence'] + e['evidence']))
    protected = {r['face_tag'] for r in rows if r['protected']}
    excluded = {r['face_tag'] for r in rows if r['excluded']}
    unknown = {r['face_tag'] for r in rows if r['protection_unknown'] or r['exclusion_unknown']}
    regions = {r['feature_id']: r for r in graph['extensions']['horizontal_regions']}
    signatures = {s['feature_id']: s for s in graph['extensions']['signatures']}
    decisions = []
    for f in graph['features']:
        tags = _nested_face_tags(f) | _nested_face_tags(regions.get(f['id'], {}))
        if tags - set(fmap): raise ValueError('Feature references absent native face')
        hit, skip, unsure = sorted(tags & protected), sorted(tags & excluded), sorted(tags & unknown)
        decisions.append(dict(feature_id=f['id'], face_tags=sorted(tags), protected=bool(hit),
                              excluded=bool(skip or unsure), protected_face_tags=hit,
                              excluded_face_tags=skip, unknown_face_tags=unsure,
                              status='unknown' if unsure else 'protected' if hit else 'excluded' if skip else 'eligible',
                              stable_descriptor=copy.deepcopy(signatures[f['id']]),
                              exclusion_is_cut_protection=False))
    bindings = [dict(face_tag=t, part_tag=scope['part_tag'], body_tag=scope['body_tag'],
                     scope_sha256=scope['sha256'], descriptor=recognition.geometry_signature(analysis, [t]))
                for t in sorted(protected)]
    result = dict(version=VERSION, ok=not unknown, status='resolved' if not unknown else 'blocked_unknown_metadata',
                  scope=scope, config=c, face_decisions=rows, features=decisions,
                  eligible_feature_ids=[f['feature_id'] for f in decisions if not f['excluded']],
                  protected_face_tags=sorted(protected), excluded_face_tags=sorted(excluded),
                  unknown_face_tags=sorted(unknown), protection_bindings=bindings,
                  global_rough=dict(whole_body_binding=True, required_check_face_tags=sorted(protected),
                                    generation_allowed=not (protected or unknown),
                                    reason='CheckGeometry plus operation-specific protection proof required' if protected
                                    else 'unknown selector metadata' if unknown else 'no protection rule matched',
                                    excluded_only_faces_still_exposed=sorted(excluded - protected)),
                  native_verified=False, protection_guaranteed=False, production=False,
                  original_color_semantics='unknown; only explicit user mapping',
                  diagnostics=['Source hashes/freshness must be independently captured by caller',
                               'Face exclusion alone does not constrain whole-body cutter sweeps'])
    result['policy_sha256'] = _digest(dict(scope=scope, config=c))
    result['decision_sha256'] = _decision_digest(result)
    result['operation_policy'] = assess_operations(result, operations)
    return result


def _decision_digest(policy):
    return _digest({k: policy[k] for k in ('scope', 'config', 'face_decisions', 'features',
                                         'protected_face_tags', 'excluded_face_tags', 'unknown_face_tags')})


def _check_policy(policy):
    if policy.get('version') != VERSION or policy.get('policy_sha256') != _digest(dict(scope=policy['scope'], config=policy['config'])):
        raise ValueError('Policy identity differs')
    if policy.get('decision_sha256') != _decision_digest(policy):
        raise ValueError('Policy decisions were changed')
    # Result lists must not be editable permission switches. Replay using the
    # exact native snapshot at each integration point (assert_current below).


def assess_operations(policy, operations):
    """Never use face lists/bboxes as a proof that the cutter avoids protected faces.

    Deliberately no flag/token to mark native proof successful. Until parent adds
    a qualified geometry gate, every operation with any protection is blocked.
    """
    _check_policy(policy)
    if not isinstance(operations, (list, tuple)) or any(not isinstance(op, dict) for op in operations):
        raise ValueError('Explicit operation spec sequence required')
    excluded = {f['feature_id'] for f in policy['features'] if f['excluded']}
    protected = policy['protected_face_tags']
    result = []
    for i, op in enumerate(operations):
        tags = _nested_face_tags(op)
        directly_excluded = op.get('automatic_feature_id') in excluded or bool(tags & set(policy['excluded_face_tags']))
        blocked = bool(protected or policy['unknown_face_tags'])
        result.append(dict(index=i, name=op.get('name'), kind=op.get('kind'),
                           automatic_feature_id=op.get('automatic_feature_id'),
                           decision='exclude' if directly_excluded else 'blocked' if blocked else 'eligible',
                           generation_allowed=not (directly_excluded or blocked),
                           check_geometry_required=bool(protected), check_face_tags=protected[:],
                           operation_sha256=_digest(op), policy_sha256=policy['policy_sha256'],
                           reason='direct feature exclusion' if directly_excluded else
                           'protected cutter sweep not proven; CheckGeometry alone is insufficient' if protected else
                           'unknown selector metadata' if blocked else 'no face policy restriction',
                           native_protection_verified=False))
    return result


def assert_current(policy, analysis, graph, *, source_hashes):
    """Re-resolve to catch changed snapshots, sources AND tampered result lists."""
    replay = resolve(analysis, graph, policy['config'], source_hashes=source_hashes)
    for key in replay:
        if key != 'operation_policy' and _digest(replay[key]) != _digest(policy.get(key)):
            raise ValueError('Policy result no longer matches fresh input: ' + key)
    return replay


def require_generation_allowed(policy, operations, analysis, graph, *, source_hashes):
    """Mandatory parent pre-generation guard; cannot waive protection via config."""
    replay = assert_current(policy, analysis, graph, source_hashes=source_hashes)
    rows = assess_operations(replay, operations)
    if not replay['ok'] or replay['protected_face_tags'] or any(not row['generation_allowed'] for row in rows):
        raise ValueError('Face policy blocks generation: excluded/unknown faces or unproven protected sweep')
    return rows


def _native_context(policy, analysis, graph, source_hashes, part, body, faces):
    replay = assert_current(policy, analysis, graph, source_hashes=source_hashes)
    if replay['unknown_face_tags'] or not replay['protected_face_tags']:
        raise ValueError('CheckGeometry needs known, nonempty explicit protected faces')
    scope = replay['scope']
    if (int(part.Tag) != scope['part_tag'] or int(body.Tag) != scope['body_tag'] or body.IsOccurrence
            or int(body.OwningPart.Tag) != scope['part_tag'] or not body.IsSolidBody):
        raise ValueError('Native policy part/body differs')
    actual = {int(f.Tag): f for f in body.GetFaces()}
    selected = [int(f.Tag) for f in faces]
    if len(set(selected)) != len(selected) or sorted(selected) != replay['protected_face_tags']:
        raise ValueError('Protected native face selection differs')
    for f in faces:
        if (f.IsOccurrence or int(f.OwningPart.Tag) != scope['part_tag'] or int(f.GetBody().Tag) != scope['body_tag']
                or int(f.Tag) not in actual or type(f) is not type(actual[int(f.Tag)])):
            raise ValueError('Protected native face owner differs')
    return replay


def apply_check_geometry(builder, *, part, body, faces, policy, analysis, graph, source_hashes):
    """Configure NEW builder only, inside parent's Undo transaction; no Commit here.

    Caller recaptures analysis/graph first and supplies current native objects. No
    session lookup/import occurs here. Existing selected sets are never overwritten.
    Parent must Commit, destroy, reopen and readback_check_geometry; still blocked.
    """
    current = _native_context(policy, analysis, graph, source_hashes, part, body, faces)
    geometry = builder.CheckGeometry
    if geometry is None: raise ValueError('This builder has no usable CheckGeometry')
    sets = [s for s in geometry.GeometryList.GetContents() if s is not None]
    if len(sets) > 1 or any(list(s.GetItems()) for s in sets):
        raise ValueError('Refusing preselected or ambiguous CheckGeometry sets')
    item = sets[0] if sets else geometry.CreateGeometrySet()
    item.Selection.Add(list(faces))
    item.CustomStock = True
    item.CheckStock = current['config']['check_stock_mm']
    item.CustomPartOffset = False
    item.CustomTolerance = True
    item.Intol = item.Outtol = current['config']['tolerance_mm']
    if not sets: geometry.GeometryList.Append(item)
    return dict(status='configured_pending_committed_readback', policy_sha256=current['policy_sha256'],
                selected_face_tags=current['protected_face_tags'], generation_allowed=False,
                protection_guaranteed=False, native_verified=False)


def readback_check_geometry(builder, *, part, body, faces, policy, analysis, graph, source_hashes):
    """Read a reopened operation builder; exact selected native tags/stock/tolerance.

    This is configuration evidence, NOT authorization to generate/release a path.
    Parent also checks actual operation/geometry parent, active axis, tools, unchanged
    native path and protection-specific material/cutter sweep; none inferred here.
    """
    current = _native_context(policy, analysis, graph, source_hashes, part, body, faces)
    geometry = builder.CheckGeometry
    if geometry is None: raise ValueError('CheckGeometry missing after commit')
    sets = [s for s in geometry.GeometryList.GetContents() if s is not None]
    if len(sets) != 1: raise ValueError('Expected one explicit CheckGeometry set')
    item = sets[0]
    objects = list(item.GetItems())
    _native_context(policy, analysis, graph, source_hashes, part, body, objects)
    if not item.CustomStock or item.CustomPartOffset or not item.CustomTolerance:
        raise ValueError('CheckGeometry custom stock/offset/tolerance mode differs')
    values = dict(check_stock_mm=float(item.CheckStock), intol=float(item.Intol), outtol=float(item.Outtol))
    c = current['config']
    for key, expected in (('check_stock_mm', c['check_stock_mm']), ('intol', c['tolerance_mm']), ('outtol', c['tolerance_mm'])):
        if not math.isfinite(values[key]) or not math.isclose(values[key], expected, abs_tol=1.e-9, rel_tol=0.):
            raise ValueError('CheckGeometry readback differs: ' + key)
    return dict(status='committed_configuration_readback_only', policy_sha256=current['policy_sha256'],
                face_tags=current['protected_face_tags'], values=values, generation_allowed=False,
                protection_guaranteed=False, native_verified=False)


def compare_features(before_analysis, before_graph, after_analysis, after_graph):
    """Pure tag-free descriptor comparison, never tag-based migration/correspondence.

    Edited descriptors are removed/added, not guessed to be the same feature. Even
    unique equal analytic hashes are descriptor equality, not full B-rep identity.
    """
    for a, g in ((before_analysis, before_graph), (after_analysis, after_graph)):
        _validate_graph(a, g)
    indexes = []
    for graph in (before_graph, after_graph):
        groups = {}
        for row in graph['extensions']['signatures']:
            groups.setdefault(row['sha256'], []).append(row)
        indexes.append(groups)
    left, right = indexes
    equal, ambiguous, partial = [], [], []
    for key in sorted(left.keys() & right.keys()):
        b, a = left[key], right[key]
        row = dict(sha256=key, before_feature_ids=[x['feature_id'] for x in b], after_feature_ids=[x['feature_id'] for x in a])
        if len(b) != 1 or len(a) != 1: ambiguous.append(row)
        elif b[0]['descriptor_scope'] != 'analytic_topology' or a[0]['descriptor_scope'] != 'analytic_topology': partial.append(row)
        else: equal.append(row)
    return dict(equal_unique_analytic_descriptors=equal, ambiguous_equal_descriptors=ambiguous,
                partial_equal_descriptors=partial,
                removed_descriptors=[dict(sha256=k, feature_ids=[r['feature_id'] for r in left[k]]) for k in sorted(left.keys() - right.keys())],
                added_descriptors=[dict(sha256=k, feature_ids=[r['feature_id'] for r in right[k]]) for k in sorted(right.keys() - left.keys())],
                matched_by_tags=False, changed_feature_correspondence='unknown; removed/added only',
                geometry_equivalence_proven=False, native_binding_migration_allowed=False,
                quantization_mm=recognition.TOL)
