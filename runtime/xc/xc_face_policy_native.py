"""Bounded CheckGeometry adapter and independent exported-tip sweep proof.

No NX import/session lookup, Commit, Generate, file access or policy override.
The caller recaptures analysis/graph/source hashes immediately before each call.
Only ONE proven four-line, axis-aligned +Z rectangular face, one CavityMilling
rough operation, and an explicitly bound flat/bull cutter are supported.

Minimal integration:
  context = dict(policy=p, analysis=a, graph=g, source_hashes=h,
                 operation=spec, cutter=cutter)
  plan = prepare(**context)
  apply_check_geometry(builder, plan, **context, **native)
  # Parent Commit/destroy/reopen; parent owns isolated native probe/generation.
  readback_check_geometry(reopened, plan, **context, **native)
  verify_clsf_sweep(plan, clsf_bytes=export, encoding='gb18030', **context)
  require_qualified_export(reopened, plan, clsf_bytes=export,
                           export_binding=binding, **context, **native)

prepare's route defaults to geometry_set_custom (the original unqualified
per-set route). Explicit route='operation_check_stock' uses operation-level
CutParameters.CheckStock, InheritanceStatus=False, and no per-set overrides.
The same route must be included in context for every subsequent call. Global
tolerance uses CutParameters.Tolerances.Value0/Value1, InheritanceStatus=False,
the SDK and existing committed/post-generation Cavity readback contract in
complex_cam and reports/phase23/feature_edit01_execute.json. Each actual new
operation must persist and read back BOTH values; no baseline receipt bypass.
spec requires kind='rough', name, operation_tag, geometry_parent_tag.
cutter requires kind='flat'/'bull_nose', selected_id, tool_tag, dimensions_mm
with D/R/L/FL. Entire spec/cutter are hashed, not just those required fields.
native requires part/body/faces/operation_object/tool_object, the caller's
MachineTool and Geometry view enums, and ask_tool_double(tag,index), normally
UF.Param.AskDoubleValue. Native operation/tool/group owners are checked.
Binding requires exactly kind='single_operation_clsf_export', operation_tag,
contract_sha256, scope_sha256, clsf_sha256. It is the caller's export association,
NOT an authenticated native capture. Bytes are reparsed, never a trusted pass flag.

Continuous proof: dilate the PROVEN rectangle by cutter D/2 plus XY uncertainty,
using its circumscribed rectangle (a conservative superset of the disk sweep).
Analytically clip lines and partition planar circles at rectangle intersections.
On every contact interval require tip Z >= face Z + CheckStock, without subtracting
stock tolerance. For bull tools the full disk at tip is a conservative lower
envelope; no corner-radius height benefit is used. Near-corner false blocks are
intentional. A failed bound is NOT necessarily a physical gouge.

All exported feed AND rapid segments are checked. Single-turn constant-radius
helices with uniform axial change use analytic XY roots and linear Z bounds.
Other helices, tilted axes, tool
changes, multiple sections, unresolved records and empty paths block. First
position is checked but incoming/inter-operation travel remains unobserved.
Export qualification NEVER grants pre-generation permission. The unchanged
xc_face_policy.require_generation_allowed still blocks protected machining.
Parent must validate a native fixture before routing a limited automatic path;
every new export needs its own fresh check. No arbitrary-surface, holder, IPW,
machine-collision, whole-part or production guarantee is provided.

SDK: NX2412 UGOPEN/NXOpen/CAM_PlanarOperationBuilder.hxx:CheckGeometry and
CAM_GeometrySet.hxx:CustomStock/CheckStock/CustomTolerance/Intol/Outtol.
Actual configure/readback delegates to the frozen xc_face_policy helpers.
"""
import copy
import hashlib
import json
import math

import xc_face_policy as fp
import xc_feature_recognition as recognition
from validation import verify_clsf as cl

VERSION = '0.1.0-bounded-candidate'
XY_GUARD_MM = 1.e-7
MAX_COORD_MM = 1.e6


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                    allow_nan=False, separators=(',', ':')).encode('ascii')).hexdigest()


def _number(value, name):
    if type(value) not in (int, float):
        raise ValueError(name + ': numeric non-bool required')
    try:
        result = float(value)
    except OverflowError:
        raise ValueError(name + ': finite required') from None
    if not math.isfinite(result) or abs(result) > MAX_COORD_MM:
        raise ValueError(name + ': outside finite supported +/-1e6 mm range')
    return result


def _tag(value):
    if type(value) is not int or value <= 0:
        raise ValueError('Positive integer native tag required')
    return value


def prepare(policy, analysis, graph, *, source_hashes, operation, cutter, route='geometry_set_custom'):
    """Pure contract. Unknown/excluded/stale/unsupported inputs raise ValueError.

    A bbox alone never proves a protected domain: reciprocal native topology,
    one simple loop, four linear corner edges and +Z plane are all required.
    """
    current = fp.assert_current(policy, analysis, graph, source_hashes=source_hashes)
    if route not in ('geometry_set_custom', 'operation_check_stock'):
        raise ValueError('Unknown protection stock route')
    if not current['ok'] or current['unknown_face_tags'] or len(current['protected_face_tags']) != 1:
        raise ValueError('Exactly one known protected face required for this route')
    if not isinstance(operation, dict) or operation.get('kind') != 'rough':
        raise ValueError('Only independent CavityMilling rough scope supported')
    if not isinstance(operation.get('name'), str) or not operation['name'].strip():
        raise ValueError('Exact operation name required')
    _tag(operation.get('operation_tag')); _tag(operation.get('geometry_parent_tag'))
    # The frozen policy also marks protected faces/features as excluded. Keep
    # its operation-shape validation, but only explicit exclude_* evidence is
    # a rejection here; direct protection still needs every native/export gate.
    fp.assess_operations(current, [operation])
    if any(any(e.startswith('exclude_') for e in row['evidence'])
           for row in current['face_decisions']):
        raise ValueError('Explicit exclude_* selection cannot enter protected route')
    if not isinstance(cutter, dict) or cutter.get('kind') not in ('flat', 'bull_nose'):
        raise ValueError('Only explicitly identified flat/bull_nose tools supported')
    _tag(cutter.get('tool_tag'))
    if not isinstance(cutter.get('selected_id'), str) or not cutter['selected_id'].strip():
        raise ValueError('Explicit source/effective cutter identity required')
    dims = cutter.get('dimensions_mm', {})
    if not isinstance(dims, dict) or not {'D', 'R', 'L', 'FL'} <= set(dims):
        raise ValueError('Explicit D/R/L/FL required')
    d = {k: _number(dims[k], k) for k in ('D', 'R', 'L', 'FL')}
    if not (d['D'] > 0 and 0 < d['FL'] <= d['L']):
        raise ValueError('Positive D and 0<FL<=L required')
    if (cutter['kind'] == 'flat' and d['R'] != 0 or
            cutter['kind'] == 'bull_nose' and not 0 < d['R'] < d['D']/2):
        raise ValueError('Tool radius disagrees with explicit cutter kind')
    tag = current['protected_face_tags'][0]
    face = next(f for f in analysis['faces'] if f['tag'] == tag)
    edges = {e['tag']: e for e in analysis.get('edges', [])}
    boundary = recognition.analyze_face_boundary(analysis, tag)
    if (not recognition._horizontal(face) or not recognition._rectangle(face, edges)
            or boundary['status'] != 'proven' or len(boundary['loops']) != 1
            or len(boundary['loops'][0]['segments']) != 4
            or any(s['kind'] != 'line' for s in boundary['loops'][0]['segments'])):
        raise ValueError('Protected domain must be one proven four-line +Z rectangle')
    b = [_number(v, 'face bounds') for v in face['bounds']]
    z = _number(face['point'][2], 'face Z')
    # The recognizer has a looser topology tolerance. This proof only permits
    # uncertainty absorbed by the positive XY guard; never erase an interior.
    if b[3] <= b[0] or b[4] <= b[1] or max(abs(b[i]-z) for i in (2, 5)) > XY_GUARD_MM:
        raise ValueError('Nonzero plane extent or degenerate rectangle')
    if face['normal'] != [0., 0., 1.]:
        raise ValueError('Tilted plane unsupported')
    for eid in face['edge_tags']:
        for p in edges[eid]['vertices']:
            if abs(p[2]-z) > XY_GUARD_MM:
                raise ValueError('Noncoplanar rectangle edge')
            if min(abs(p[0]-b[0]), abs(p[0]-b[3])) > XY_GUARD_MM or min(abs(p[1]-b[1]), abs(p[1]-b[4])) > XY_GUARD_MM:
                raise ValueError('Rectangle corner differs from analytic bounds')
    stock = _number(current['config']['check_stock_mm'], 'CheckStock')
    tol = _number(current['config']['tolerance_mm'], 'tolerance')
    if stock < 0 or not 0 < tol <= .1:
        raise ValueError('Nonnegative stock and 0<tolerance<=0.1 mm required')
    value = dict(version=VERSION, route=route, policy_sha256=current['policy_sha256'],
        scope_sha256=current['scope']['sha256'], owner=copy.deepcopy(current['scope']),
        operation=copy.deepcopy(operation), cutter=copy.deepcopy(cutter),
        protected_face_tags=[tag], protected_rectangle=dict(face_tag=tag,
            bounds_xy_mm=[b[0], b[1], b[3], b[4]], z_mm=z),
        check_stock_mm=stock, tolerance_mm=tol, required_tip_z_mm=z+stock,
        xy_guard_mm=XY_GUARD_MM+tol,
        generation_allowed=False, native_verified=False, protection_guaranteed=False)
    return dict(value, contract_sha256=_hash(value))


def _current(plan, **context):
    fresh = prepare(**context)
    if _hash(plan) != _hash(fresh):
        raise ValueError('Stale/modified native protection contract')
    return fresh


def _native(builder, plan, *, part, body, faces, operation_object, tool_object,
            machine_tool_view, geometry_view, ask_tool_double, **context):
    fresh = _current(plan, **context)
    if type(builder).__name__ != 'CavityMillingBuilder':
        raise ValueError('Unqualified builder; expected CavityMillingBuilder')
    owner = fresh['owner']['part_tag']
    def own(obj, tag):
        if (_tag(obj.Tag) != tag or _tag(obj.OwningPart.Tag) != owner
                or obj.IsOccurrence):
            raise ValueError('Foreign/stale native operation/tool/group owner')
    own(operation_object, fresh['operation']['operation_tag'])
    own(builder.GetObject(), operation_object.Tag)
    if operation_object.Name != fresh['operation']['name']:
        raise ValueError('Native operation name differs from export binding')
    own(tool_object, fresh['cutter']['tool_tag'])
    own(operation_object.GetParent(machine_tool_view), tool_object.Tag)
    own(operation_object.GetParent(geometry_view), fresh['operation']['geometry_parent_tag'])
    fp._native_context(context['policy'], context['analysis'], context['graph'],
                       context['source_hashes'], part, body, faces)
    d = fresh['cutter']['dimensions_mm']
    parameters = {}
    for index, expected in ((1000, d['D']), (1001, d['L']), (1002, d['FL']),
                            (1005, d['R']), (1003, 0.), (1004, 0.)):
        value = _number(ask_tool_double(tool_object.Tag, index), 'native UF' + str(index))
        if abs(value - expected) > 1.e-9:
            raise ValueError('Native cutter profile differs: UF' + str(index))
        parameters[str(index)] = value
    return fresh, parameters


def _geometry_call(function, builder, plan, **kwargs):
    fresh, parameters = _native(builder, plan, **kwargs)
    args = {k: kwargs[k] for k in ('part', 'body', 'faces', 'policy', 'analysis', 'graph', 'source_hashes')}
    result = function(builder, **args)
    return dict(result, contract_sha256=fresh['contract_sha256'],
                scope_sha256=fresh['scope_sha256'], operation_tag=fresh['operation']['operation_tag'],
                tool_tag=fresh['cutter']['tool_tag'], tool_parameters=parameters)


def _operation_stock(builder, plan, *, write, **kwargs):
    fresh, parameters = _native(builder, plan, **kwargs)
    geometry = builder.CheckGeometry
    if geometry is None:
        raise ValueError('Missing CheckGeometry')
    sets = [s for s in geometry.GeometryList.GetContents() if s is not None]
    if len(sets) > 1 or not write and len(sets) != 1:
        raise ValueError('Operation stock route requires one unambiguous check set')
    item = sets[0] if sets else geometry.CreateGeometrySet()
    objects = list(item.GetItems())
    if objects or not write:
        fp._native_context(kwargs['policy'], kwargs['analysis'], kwargs['graph'],
                           kwargs['source_hashes'], kwargs['part'], kwargs['body'], objects)
    # Resolve all required properties before changing selection or parameters.
    stock = builder.CutParameters.CheckStock
    tolerance = builder.CutParameters.Tolerances
    _number(stock.Value, 'operation CheckStock')
    _number(tolerance.Value0, 'operation tolerance Value0')
    _number(tolerance.Value1, 'operation tolerance Value1')
    if type(stock.InheritanceStatus) is not bool or type(tolerance.InheritanceStatus) is not bool:
        raise ValueError('Unknown stock/tolerance inheritance state')
    if write:
        if not objects: item.Selection.Add(list(kwargs['faces']))
        item.CustomStock = item.CustomPartOffset = item.CustomTolerance = False
        if not sets: geometry.GeometryList.Append(item)
        stock.InheritanceStatus = False
        stock.Value = fresh['check_stock_mm']
        tolerance.InheritanceStatus = False
        tolerance.Value0 = tolerance.Value1 = fresh['tolerance_mm']
    else:
        if any(getattr(item, name) is not False for name in ('CustomStock', 'CustomPartOffset', 'CustomTolerance')):
            raise ValueError('Operation CheckStock route rejects all per-set overrides')
        if stock.InheritanceStatus is not False or abs(_number(stock.Value, 'CheckStock')-fresh['check_stock_mm']) > 1.e-9:
            raise ValueError('Operation CheckStock value/inheritance differs')
        if (tolerance.InheritanceStatus is not False or
                any(abs(_number(v, 'operation tolerance')-fresh['tolerance_mm']) > 1.e-9
                    for v in (tolerance.Value0,tolerance.Value1))):
            raise ValueError('Operation tolerance value/inheritance differs')
    return dict(status='configured_pending_committed_readback' if write else 'operation_check_stock_readback_only',
        route=fresh['route'], contract_sha256=fresh['contract_sha256'], scope_sha256=fresh['scope_sha256'],
        policy_sha256=fresh['policy_sha256'], operation_tag=fresh['operation']['operation_tag'],
        tool_tag=fresh['cutter']['tool_tag'], tool_parameters=parameters,
        selected_face_tags=fresh['protected_face_tags'],
        operation_check_stock_mm=_number(stock.Value, 'CheckStock'),
        operation_check_stock_inheritance=stock.InheritanceStatus,
        per_set_overrides=dict(CustomStock=bool(item.CustomStock), CustomPartOffset=bool(item.CustomPartOffset),
                               CustomTolerance=bool(item.CustomTolerance)),
        tolerance_mapping='CutParameters.Tolerances.Value0/Value1',
        operation_tolerances_mm=[_number(tolerance.Value0,'Value0'),_number(tolerance.Value1,'Value1')],
        operation_tolerances_inheritance=tolerance.InheritanceStatus,
        generation_allowed=False, protection_guaranteed=False, native_verified=False)


def apply_check_geometry(builder, plan, **context_and_native):
    """Only configure an empty/new builder; parent owns Undo/Commit/destroy."""
    if plan.get('route') == 'operation_check_stock':
        return _operation_stock(builder, plan, write=True, **context_and_native)
    return _geometry_call(fp.apply_check_geometry, builder, plan, **context_and_native)


def readback_check_geometry(builder, plan, **context_and_native):
    """Caller supplies a reopened builder. Exact selection/modes/stock/owners."""
    if plan.get('route') == 'operation_check_stock':
        return _operation_stock(builder, plan, write=False, **context_and_native)
    return _geometry_call(fp.readback_check_geometry, builder, plan, **context_and_native)


def _point(m, t):
    if m['kind'] in ('arc','helix'):
        a = m['arc']; angle = a['start_angle'] + t*a['sweep']
        return [a['center'][0]+a['radius']*math.cos(angle),
                a['center'][1]+a['radius']*math.sin(angle),
                m['start_mm'][2]+t*(m['end_mm'][2]-m['start_mm'][2])]
    return [m['start_mm'][i]+t*(m['end_mm'][i]-m['start_mm'][i]) for i in range(3)]


def _in_box(p, b):
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def _intervals(m, box):
    """Closed analytic contact intervals; no fixed sampling or tiny-span drop."""
    if m['kind'] == 'line':
        lo, hi = 0., 1.
        for axis in (0, 1):
            a = m['start_mm'][axis]; delta = m['end_mm'][axis] - a
            if delta == 0:
                if not box[axis] <= a <= box[axis+2]: return []
            else:
                u, v = sorted(((box[axis]-a)/delta, (box[axis+2]-a)/delta))
                lo, hi = max(lo, u), min(hi, v)
                if lo > hi: return []
        return [(lo, hi)]
    arc = m['arc']; r = arc['radius']; c = arc['center']
    start, sweep = arc['start_angle'], arc['sweep']
    cuts = {0., 1.}
    for axis in (0, 1):
        for boundary in (box[axis], box[axis+2]):
            ratio = (boundary-c[axis])/r
            if -1 <= ratio <= 1:
                angle = math.acos(ratio) if axis == 0 else math.asin(ratio)
                for theta in (angle, -angle if axis == 0 else math.pi-angle):
                    # Include wraparound roots of a single revolution.
                    for turn in range(-2, 3):
                        t = (theta+turn*math.tau-start)/sweep
                        if 0 <= t <= 1: cuts.add(t)
    cuts = sorted(cuts)
    intervals = [(t, t) for t in cuts if _in_box(_point(m, t), box)]
    for lo, hi in zip(cuts, cuts[1:]):
        # The midpoint classifies a root-delimited analytic interval; this is
        # not motion sampling. Include boundaries conservatively in the proof.
        if _in_box(_point(m, (lo+hi)/2), box): intervals.append((lo, hi))
    return sorted(set(intervals))


def verify_clsf_sweep(plan, *, clsf_bytes, encoding='utf-8-sig', **context):
    """Reparse exact bytes, replay fresh policy; return independent bounded proof.

    Invalid scope raises. Unknown motion/cutter/export content returns blocked,
    never silent omission. The exact byte hash survives all parser diagnostics.
    """
    fresh = _current(plan, **context)
    if not isinstance(clsf_bytes, bytes) or not clsf_bytes:
        raise ValueError('Nonempty original CLSF bytes required')
    sha = hashlib.sha256(clsf_bytes).hexdigest()
    result = dict(status='blocked_unknown', ok=False, contract_sha256=fresh['contract_sha256'],
        scope_sha256=fresh['scope_sha256'], clsf_sha256=sha, encoding=encoding,
        operation_tag=fresh['operation']['operation_tag'], operation_name=fresh['operation']['name'],
        protected_face_tags=fresh['protected_face_tags'], required_tip_z_mm=fresh['required_tip_z_mm'],
        checks=[], diagnostics=[], supported_segments=0, contact_segments=0, positive_feed_segments=0,
        generation_allowed=False, native_verified=False, protection_guaranteed=False,
        scope='known exported positions and continuous line/planar-arc tip-disk lower envelope only',
        unchecked=['incoming motion before first position', 'inter-operation travel',
                   'holder/shank/machine collision', 'material removal and whole part'],
        approximation='rectangle dilated by circumscribed full-D disk square; bull corner lift unused')
    try:
        text = clsf_bytes.decode(encoding, errors='strict')
    except (UnicodeError, LookupError) as exc:
        result['diagnostics'].append(str(exc)); return result
    report = cl.parse_clsf(text, units='mm', tolerance=fresh['tolerance_mm'])
    result['parser_version'] = report['parser_version']
    # The shared parser reports a missing feed context even for the first GOTO.
    # Locally classify ONLY that known initial position; do not alter parser,
    # suppress other diagnostics, or invent an incoming feed/rapid segment.
    first = (report['sections'][0]['motions'][0] if len(report['sections']) == 1
             and report['sections'][0]['motions'] else None)
    position_notes, unresolved = [], []
    for issue in report['diagnostics']:
        if (first and first['kind'] == 'position' and first['start_mm'] is None
                and issue['code'] == 'missing_feed_context' and issue['line'] == first['line']):
            position_notes.append(issue)
        else:
            unresolved.append(issue)
    result['initial_position_parser_notes'] = position_notes
    if unresolved or not report['parse_complete'] and not position_notes:
        result['diagnostics'] = unresolved or ['Incomplete parser result']; return result
    if len(report['sections']) != 1 or report['sections'][0]['name'] != fresh['operation']['name']:
        result['diagnostics'].append('Exactly one explicitly named operation section required'); return result
    section = report['sections'][0]
    if len(section['tools']) != 1:
        result['diagnostics'].append('Exactly one explicit unchanging cutter required'); return result
    tool = section['tools'][0]; d = fresh['cutter']['dimensions_mm']
    if (tool['source'] != 'TLDATA' or tool['values'][3:] != [0, 0]
            or abs(tool['diameter_mm']-d['D']) > 1.e-9
            or abs(tool['corner_radius_mm']-d['R']) > 1.e-9
            or abs(tool['length_mm']-d['L']) > 1.e-9):
        result['diagnostics'].append('TLDATA/MILL D/R/L and zero taper/tip fields must match cutter'); return result
    b = fresh['protected_rectangle']['bounds_xy_mm']
    pad = d['D']/2 + fresh['xy_guard_mm']
    box = [b[0]-pad, b[1]-pad, b[2]+pad, b[3]+pad]
    result['conservative_contact_box_xy_mm'] = box
    result['cutter'] = copy.deepcopy(fresh['cutter'])
    for motion_index, m in enumerate(section['motions']):
        initial_position = motion_index == 0 and m['kind'] == 'position' and m['start_mm'] is None
        if (not m['geometry_complete'] or not m['fixed_plus_z'] or
                m['axis_abs'] != [0., 0., 1.] or
                m['kind'] not in ('position', 'line', 'arc', 'helix') or
                m['kind'] == 'position' and not initial_position or
                not initial_position and m['mode'] not in ('feed', 'rapid')):
            result['diagnostics'].append(dict(line=m['line'], reason='unsupported axis, mode or motion')); continue
        points = [p for p in (m['start_mm'], m['end_mm']) if p is not None]
        if any(abs(v) > MAX_COORD_MM for p in points for v in p):
            result['diagnostics'].append(dict(line=m['line'], reason='coordinate range unsupported')); continue
        if m['kind'] in ('arc','helix'):
            arc = m['arc']
            if (abs(arc['sweep']) > math.tau + 1.e-10 or
                    (m['kind']=='arc' and m['end_mm'][2] != m['start_mm'][2]) or
                    (m['kind']=='helix' and arc.get('interpolation')!='constant radius and uniform axial change per angle') or
                    arc['radius'] > MAX_COORD_MM or any(abs(v) > MAX_COORD_MM for v in arc['center'])):
                result['diagnostics'].append(dict(line=m['line'], reason='requires single-turn circle with proven axial interpolation')); continue
        if m['kind'] == 'position':
            windows = [(0., 0.)] if _in_box(m['end_mm'], box) else []
        else:
            result['supported_segments'] += 1
            if m['mode'] == 'feed' and m['length_mm'] > 0:
                result['positive_feed_segments'] += 1
            windows = _intervals(m, box)
        if not windows: continue
        result['contact_segments'] += 1
        minima = [m['end_mm'][2]] if m['kind'] == 'position' else [
            min(_point(m, lo)[2], _point(m, hi)[2]) for lo, hi in windows]
        minimum = min(minima)
        result['checks'].append(dict(line=m['line'], mode=m['mode'], kind=m['kind'],
            contact_intervals=windows, minimum_tip_z_mm=minimum,
            clearance_mm=minimum-fresh['required_tip_z_mm'],
            passed=minimum >= fresh['required_tip_z_mm']))
    if result['supported_segments'] == 0:
        result['diagnostics'].append('No noninitial supported motion segments')
    if result['positive_feed_segments'] == 0:
        result['diagnostics'].append('No positive-length feed motion in rough export')
    if result['diagnostics']: return result
    if any(not check['passed'] for check in result['checks']):
        result['status'] = 'blocked_sufficient_bound_exceeded'; return result
    result.update(ok=True, status='passed_exported_sweep_scope',
                  interior_tip_bound_proven=True, native_verified=False)
    return result


def require_qualified_export(builder, plan, *, clsf_bytes, export_binding,
                             encoding='utf-8-sig', **context_and_native):
    """Recompute both gates for this export; NOT a future-generation permit.

    Caller owns the authentic association of these bytes with the current native
    operation and its path. No cached receipt, qualification boolean or baseline
    fixture pass can substitute for fresh policy/native readback/CLSF inspection.
    """
    readback = readback_check_geometry(builder, plan, **context_and_native)
    context = {k: context_and_native[k] for k in ('policy', 'analysis', 'graph', 'source_hashes', 'operation', 'cutter')}
    if 'route' in context_and_native: context['route'] = context_and_native['route']
    sweep = verify_clsf_sweep(plan, clsf_bytes=clsf_bytes, encoding=encoding, **context)
    expected = dict(kind='single_operation_clsf_export', operation_tag=plan['operation']['operation_tag'],
        contract_sha256=plan['contract_sha256'], scope_sha256=plan['scope_sha256'],
        clsf_sha256=sweep['clsf_sha256'])
    if _hash(export_binding) != _hash(expected) or not sweep['ok']:
        raise ValueError('Unqualified export: binding, native configuration or continuous sweep failed')
    return dict(status='qualified_current_export_scope_only', export_binding=expected,
                readback=readback, sweep=sweep, export_qualified=True,
                generation_allowed=False, native_verified=False, protection_guaranteed=False,
                requires_parent_native_fixture_qualification=True,
                caller_attests_export_association=True)
