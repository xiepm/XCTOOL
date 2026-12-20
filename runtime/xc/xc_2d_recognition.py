"""Pure +Z-plane closed-chain recognition from native edge snapshots.

API: recognize(edges, *, z_mm, depth_mm, units). All three keywords are
required. z_mm is BOTH the supplied curve plane and requested machining top;
positive depth_mm explicitly requests bottom=z_mm-depth_mm, along -Z. This
module never infers depth, projects curves, chooses material side, or calls NX.

An edge has tag, linear/circular bools, and two XYZ vertices. Circular edges
also require arc_geometry={center, radius, axis, sweep_radians}; sweep is signed
about axis from vertices[0] to vertices[1]. Same schema as the P2 feature adapter,
but no cylinder/face inference is available here. Optional body_tag must be
consistent across the selection. Native face adjacency is not required for 2D
curves and is not invented. Ellipses/splines, tilted planes and open chains are
explicit unknowns. A circle is only a circular profile, never a proven bore.

No dependency on core/plan/UI or xc_feature_recognition. Geometry recognition
is independent of original MS family/route/depth semantics and not native CAM
acceptance. Ordered current edge tags must be freshly bound by the caller.
"""
import copy
import hashlib
import json
import math

VERSION = '0.1.0'
TOL_MM = 1.e-4
ANGLE_TOL = 1.e-9
TAU = 2 * math.pi


def _finite(x):
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x)


def _vector(v):
    return isinstance(v, (list, tuple)) and len(v) == 3 and all(_finite(x) for x in v)


def _sub(a, b):
    return [a[0] - b[0], a[1] - b[1]]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def _q(v):
    if isinstance(v, (list, tuple)):
        return [_q(x) for x in v]
    return round(v / TOL_MM)


def _read_segment(edge, z):
    tag = edge['tag']
    vs = edge.get('vertices')
    if not isinstance(vs, (list, tuple)) or len(vs) != 2 or not all(_vector(p) for p in vs):
        return None, 'invalid_or_missing_two_finite_vertices'
    if any(abs(p[2] - z) > TOL_MM for p in vs):
        return None, 'edge_not_on_explicit_z_plane'
    linear, circular = edge.get('linear'), edge.get('circular')
    if not isinstance(linear, bool) or not isinstance(circular, bool) or linear == circular:
        return None, 'unsupported_or_conflicting_curve_type'
    p, q = [list(v[:2]) for v in vs]
    length = math.dist(p, q)
    if not math.isfinite(length):
        return None, 'geometry_numeric_overflow'
    base = dict(edge_tag=tag, start=p, end=q, source_reversed=False,
                source_vertices_mm=[list(v) for v in vs])
    if linear:
        if length <= TOL_MM:
            return None, 'zero_or_sub_tolerance_line'
        if edge.get('arc_geometry') is not None:
            return None, 'line_has_conflicting_arc_geometry'
        return dict(base, kind='line'), None
    arc = edge.get('arc_geometry')
    if arc is None:
        return None, 'circular_edge_geometry_and_sweep_required'
    if (not isinstance(arc, dict) or not _vector(arc.get('center'))
            or not _vector(arc.get('axis')) or not _finite(arc.get('radius'))
            or not _finite(arc.get('sweep_radians')) or arc['radius'] <= TOL_MM):
        return None, 'invalid_arc_geometry'
    norm = math.hypot(*arc['axis'])
    if not math.isfinite(norm) or norm <= 1.e-12:
        return None, 'invalid_arc_axis'
    axis = [x / norm for x in arc['axis']]
    tilt = math.hypot(*axis[:2])
    if tilt > ANGLE_TOL or tilt * arc['radius'] > TOL_MM or abs(arc['center'][2] - z) > TOL_MM:
        return None, 'arc_not_on_explicit_z_plane'
    sweep = arc['sweep_radians'] * (1 if axis[2] > 0 else -1)
    if abs(sweep) <= ANGLE_TOL or abs(sweep) > TAU + ANGLE_TOL:
        return None, 'invalid_arc_sweep'
    center, radius = list(arc['center'][:2]), arc['radius']
    if any(abs(math.dist(v, center) - radius) > TOL_MM for v in (p, q)):
        return None, 'arc_radius_endpoint_disagreement'
    angle = math.atan2(p[1] - center[1], p[0] - center[0]) + sweep
    calculated = [center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)]
    if math.dist(q, calculated) > TOL_MM:
        return None, 'arc_sweep_endpoint_disagreement'
    full = abs(abs(sweep) - TAU) <= ANGLE_TOL
    if full != (length <= TOL_MM):
        return None, 'ambiguous_closed_arc'
    return dict(base, kind='circle' if full else 'arc', center=center, radius=radius, sweep=sweep), None


def _reverse(s):
    s = copy.deepcopy(s)
    s['start'], s['end'] = s['end'], s['start']
    s['source_reversed'] = not s['source_reversed']
    if s['kind'] != 'line':
        s['sweep'] = -s['sweep']
    return s


def _on_arc(s, p, strict=False):
    c = s['center']
    if abs(math.dist(c, p) - s['radius']) > TOL_MM:
        return False
    if s['kind'] == 'circle':
        return True
    if not strict and min(math.dist(p, s['start']), math.dist(p, s['end'])) <= TOL_MM:
        return True
    a0 = math.atan2(s['start'][1] - c[1], s['start'][0] - c[0])
    a = math.atan2(p[1] - c[1], p[0] - c[0])
    t = ((a - a0) * (1 if s['sweep'] > 0 else -1)) % TAU
    return 1.e-12 < t < abs(s['sweep']) - 1.e-12 if strict else t <= abs(s['sweep'])


def _segment_distance(p, s):
    u = _sub(s['end'], s['start'])
    t = max(0., min(1., _dot(_sub(p, s['start']), u) / _dot(u, u)))
    return math.dist(p, [s['start'][i] + t * u[i] for i in (0, 1)])


def _intersections(a, b):
    """Analytic intersections; None means overlapping support/ambiguous overlap."""
    if a['kind'] == b['kind'] == 'line':
        p, q = a['start'], b['start']
        u, v = _sub(a['end'], p), _sub(b['end'], q)
        lu, lv = math.hypot(*u), math.hypot(*v)
        den = _cross(u, v)
        if abs(den) <= 1.e-12 * lu * lv:
            if abs(_cross(_sub(q, p), u)) / lu > TOL_MM:
                return []
            ts = [_dot(_sub(x, p), u) / _dot(u, u) for x in (b['start'], b['end'])]
            lo, hi = max(0., min(ts)), min(1., max(ts))
            if hi < lo - TOL_MM / lu:
                return []
            if (hi - lo) * lu > TOL_MM:
                return None
            return [[p[i] + lo * u[i] for i in (0, 1)]]
        t, w = _cross(_sub(q, p), v) / den, _cross(_sub(q, p), u) / den
        if -TOL_MM / lu <= t <= 1 + TOL_MM / lu and -TOL_MM / lv <= w <= 1 + TOL_MM / lv:
            return [[p[i] + t * u[i] for i in (0, 1)]]
        return []
    if a['kind'] == 'line' or b['kind'] == 'line':
        line, arc = (a, b) if a['kind'] == 'line' else (b, a)
        p, u = line['start'], _sub(line['end'], line['start'])
        w = _sub(p, arc['center'])
        aa, bb = _dot(u, u), 2 * _dot(w, u)
        cc = _dot(w, w) - arc['radius'] ** 2
        disc = bb * bb - 4 * aa * cc
        if disc < -1.e-12 * max(1., bb * bb, abs(4 * aa * cc)):
            return []
        ts = [(-bb + sign * math.sqrt(max(0., disc))) / (2 * aa) for sign in (-1, 1)]
        return [p1 for t in ts if -TOL_MM / math.sqrt(aa) <= t <= 1 + TOL_MM / math.sqrt(aa)
                for p1 in [[p[i] + t * u[i] for i in (0, 1)]] if _on_arc(arc, p1)]
    c, d, r, s = a['center'], b['center'], a['radius'], b['radius']
    distance = math.dist(c, d)
    if distance <= TOL_MM and abs(r - s) <= TOL_MM:
        if a['kind'] == 'circle' or b['kind'] == 'circle':
            return None
        # Split the common circle at all endpoints: overlap exists iff an open
        # angular interval belongs to both arcs. Two complementary semicircles
        # meet at two endpoints and are a valid circle, not overlapping curves.
        points = [a['start'], a['end'], b['start'], b['end']]
        angles = sorted({math.atan2(p[1]-c[1], p[0]-c[0]) % TAU for p in points})
        for i, lo in enumerate(angles):
            hi = angles[(i+1) % len(angles)] + (TAU if i == len(angles)-1 else 0.)
            if hi - lo <= 1.e-12:
                continue
            mid = (lo + hi) / 2
            p = [c[0] + r * math.cos(mid), c[1] + r * math.sin(mid)]
            if _on_arc(a, p, True) and _on_arc(b, p, True):
                return None
        return [p for p in points if _on_arc(a, p) and _on_arc(b, p)]
    if distance <= TOL_MM or distance > r + s + TOL_MM or distance < abs(r - s) - TOL_MM:
        return []
    x = (r*r - s*s + distance*distance) / (2 * distance)
    h = math.sqrt(max(0., r*r - x*x))
    u = [(d[i] - c[i]) / distance for i in (0, 1)]
    points = [[c[0] + x*u[0] - sign*h*u[1], c[1] + x*u[1] + sign*h*u[0]] for sign in (-1, 1)]
    return [p for p in points if _on_arc(a, p) and _on_arc(b, p)]


def _assemble(segments):
    loops = [[s] for s in segments if s['kind'] == 'circle']
    rest = [s for s in segments if s['kind'] != 'circle']
    # Deterministic complete endpoint clustering, with a diameter check to
    # reject a chain of near neighbors that spans more than the tolerance.
    points = [(i, end, s[end]) for i, s in enumerate(rest) for end in ('start', 'end')]
    parent = list(range(len(points)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, (_, _, p) in enumerate(points):
        for j in range(i):
            if math.dist(p, points[j][2]) <= TOL_MM:
                parent[root(i)] = root(j)
    groups = {}
    for i in range(len(points)):
        groups.setdefault(root(i), []).append(i)
    for group in groups.values():
        if any(math.dist(points[i][2], points[j][2]) > TOL_MM for i in group for j in group):
            return [], [dict(code='ambiguous_endpoint_tolerance_cluster',
                             edge_tags=sorted({rest[points[i][0]]['edge_tag'] for i in group}))]
    nodes = {(i, end): root(k) for k, (i, end, _) in enumerate(points)}
    incident = {j: [] for j in groups}
    for (i, end), node in nodes.items():
        incident[node].append(i)
    bad = [dict(code='open_or_branching_chain', endpoint_degree=len(es),
                edge_tags=sorted({rest[i]['edge_tag'] for i in es}))
           for es in incident.values() if len(es) != 2 or len(set(es)) != 2]
    if bad:
        return [], bad
    remaining = set(range(len(rest)))
    while remaining:
        i = min(remaining)
        start = nodes[i, 'start']
        node, ordered = start, []
        while i in remaining:
            forward = nodes[i, 'start'] == node
            ordered.append(rest[i] if forward else _reverse(rest[i]))
            remaining.remove(i)
            node = nodes[i, 'end'] if forward else nodes[i, 'start']
            if node == start:
                break
            i = next(j for j in incident[node] if j != i)
        if node != start:
            return [], [dict(code='chain_did_not_close')]
        loops.append(ordered)
    return loops, []


def _area(ss):
    # Translate before Green's integral to avoid cancellation far from origin.
    origin = ss[0]['start']
    terms = []
    for s in ss:
        terms.append(_cross(_sub(s['start'], origin), _sub(s['end'], origin)) / 2)
        if s['kind'] != 'line':
            terms.append(s['radius'] ** 2 * (s['sweep'] - math.sin(s['sweep'])) / 2)
    return math.fsum(terms)


def _simple_loops(loops):
    diagnostics = []
    for i, ss in enumerate(loops):
        for j, a in enumerate(ss):
            for k in range(j+1, len(ss)):
                b = ss[k]
                hits = _intersections(a, b)
                adjacent = k == j+1 or (j == 0 and k == len(ss)-1)
                common = [p for p in (a['start'], a['end'])
                          if min(math.dist(p, b['start']), math.dist(p, b['end'])) <= TOL_MM]
                if hits is None or any(not adjacent or not any(math.dist(p, q) <= TOL_MM for q in common) for p in hits):
                    diagnostics.append(dict(code='self_intersection_or_overlap', edge_tags=[a['edge_tag'], b['edge_tag']]))
        for other in loops[:i]:
            for a in ss:
                for b in other:
                    hits = _intersections(a, b)
                    if hits is None or hits:
                        diagnostics.append(dict(code='touching_intersecting_or_duplicate_loops', edge_tags=[a['edge_tag'], b['edge_tag']]))
        area = _area(ss)
        if not math.isfinite(area) or abs(area) <= TOL_MM * TOL_MM:
            diagnostics.append(dict(code='zero_area_or_numeric_overflow', edge_tags=[s['edge_tag'] for s in ss]))
    return diagnostics


def _inside(point, ss):
    """Analytic winding count; rotate the ray to avoid vertices and tangencies.

    This is not a polygonal approximation of arcs. Return None if no numerically
    unambiguous ray was found, instead of forcing a containment decision.
    """
    if any((_segment_distance(point, s) <= TOL_MM if s['kind'] == 'line' else _on_arc(s, point)) for s in ss):
        return None
    for trial in range(32):
        angle = trial * .371
        co, si = math.cos(angle), math.sin(angle)
        def transform(p):
            x, y = _sub(p, point)
            return [co*x + si*y, -si*x + co*y]
        transformed = []
        for s in ss:
            t = dict(s, start=transform(s['start']), end=transform(s['end']))
            if s['kind'] != 'line':
                t['center'] = transform(s['center'])
            transformed.append(t)
        if any(abs(s['start'][1]) <= TOL_MM or abs(s['end'][1]) <= TOL_MM or
               (s['kind'] != 'line' and abs(abs(s['center'][1]) - s['radius']) <= TOL_MM)
               for s in transformed):
            continue
        winding = 0
        for s in transformed:
            a, b = s['start'], s['end']
            if s['kind'] == 'line':
                if (a[1] > 0) != (b[1] > 0):
                    x = a[0] - a[1]*(b[0]-a[0])/(b[1]-a[1])
                    if x > 0:
                        winding += 1 if b[1] > a[1] else -1
            else:
                cx, cy = s['center']
                if abs(cy) >= s['radius']:
                    continue
                dx = math.sqrt(s['radius']**2 - cy**2)
                for x in (cx-dx, cx+dx):
                    if x > 0 and _on_arc(s, [x, 0.]):
                        winding += 1 if (x-cx)*s['sweep'] > 0 else -1
        if winding in (0, 1, -1):
            return winding != 0
        return None
    return None


def _circle(ss):
    if any(s['kind'] == 'line' for s in ss):
        return None
    c, r = ss[0]['center'], ss[0]['radius']
    if (any(math.dist(c, s['center']) > TOL_MM or abs(r-s['radius']) > TOL_MM for s in ss)
            or abs(sum(s['sweep'] for s in ss) - TAU) > ANGLE_TOL):
        return None
    return dict(center_xy=list(c), radius_mm=r, diameter_mm=2*r)


def _descriptor(s):
    d = dict(kind=s['kind'], start=_q(s['start']), end=_q(s['end']))
    if s['kind'] != 'line':
        d.update(center=_q(s['center']), radius=_q(s['radius']), sweep_rad=round(s['sweep'], 9))
    return d


def _profile(ss, z, depth):
    if _area(ss) < 0:
        ss = [_reverse(s) for s in reversed(ss)]
    # Canonical cyclic start independent of input order/native edge identities.
    descriptors = [_descriptor(s) for s in ss]
    keys = [json.dumps(descriptors[i:]+descriptors[:i], sort_keys=True) for i in range(len(ss))]
    first = min(range(len(ss)), key=keys.__getitem__)
    ss = ss[first:] + ss[:first]
    descriptors = descriptors[first:] + descriptors[:first]
    circle = _circle(ss)
    shape = dict(kind='circle', center=_q(circle['center_xy']), radius=_q(circle['radius_mm'])) if circle else descriptors
    signature = _hash(dict(z=_q(z), boundary=shape))
    length = math.fsum(math.dist(s['start'], s['end']) if s['kind'] == 'line' else s['radius']*abs(s['sweep']) for s in ss)
    if not math.isfinite(length):
        raise ArithmeticError('perimeter overflow')
    ordered = []
    for s in ss:
        row = dict(edge_tag=s['edge_tag'], kind=s['kind'], start=[*s['start'], z], end=[*s['end'], z],
                   source_reversed=s['source_reversed'], source_vertices_mm=copy.deepcopy(s['source_vertices_mm']))
        if s['kind'] != 'line':
            row['arc_geometry'] = dict(center=[*s['center'], z], radius=s['radius'],
                                       axis=[0., 0., 1.], sweep_radians=s['sweep'])
        ordered.append(row)
    return dict(id='C_'+signature, signature=signature, kind='circular_profile' if circle else 'closed_profile',
                ordered_edges=ordered, edge_tags=[s['edge_tag'] for s in ss],
                orientation='CCW_viewed_from_plus_Z', area_mm2=abs(_area(ss)), perimeter_mm=length,
                max_join_gap_mm=max(math.dist(s['end'], ss[(i+1) % len(ss)]['start']) for i, s in enumerate(ss)),
                circle=dict(center_mm=[*circle['center_xy'], z], radius_mm=circle['radius_mm'],
                            diameter_mm=circle['diameter_mm']) if circle else None,
                z_mm=z, depth_mm=depth, bottom_z_mm=z-depth,
                signature_quantization_mm=TOL_MM, signature_angle_quantization_rad=1.e-9,
                signature_frame='absolute_snapshot_coordinates', geometry_equivalence_proven=False,
                original_family=None, original_subtype=None, material_side=None, physical_hole_type=None,
                executable=False, native_verified=False, usable_as_native_binding=False), ss


def recognize(edges, *, z_mm, depth_mm, units):
    """Recognize a complete selection of disjoint simple XY line/arc loops.

    Invalid request/identity fields raise ValueError. Unsupported/contradictory
    geometry returns ok=False/status=unknown, profiles=[], and explicit edge
    diagnostics; valid subsets are never silently substituted for the selection.
    status=recognized certifies this independent geometric contract only.

    z_mm/depth_mm/units have no defaults. All curves must already lie on z_mm;
    no implicit translation, MCS, depth inheritance, through/ blind type, original
    family or machining route is inferred. All profiles remain executable=False.
    """
    if units != 'mm':
        raise ValueError('2D recognition requires explicit mm units')
    if not _finite(z_mm) or not _finite(depth_mm) or depth_mm <= 0:
        raise ValueError('Explicit finite z_mm and positive finite depth_mm are required')
    bottom = z_mm-depth_mm
    if not math.isfinite(bottom) or bottom >= z_mm:
        raise ValueError('Explicit bottom Z is not finitely representable below top Z')
    if not isinstance(edges, (list, tuple)):
        raise ValueError('Native edge snapshots must be a list or tuple')
    tags, owners = set(), set()
    for e in edges:
        if not isinstance(e, dict) or not isinstance(e.get('tag'), int) or isinstance(e['tag'], bool) or e['tag'] <= 0:
            raise ValueError('Every native edge requires a positive integer tag')
        if e['tag'] in tags:
            raise ValueError('Duplicate native edge identity')
        tags.add(e['tag'])
        owner = e.get('body_tag')
        if owner is not None and (not isinstance(owner, int) or isinstance(owner, bool) or owner <= 0):
            raise ValueError('Invalid native body identity')
        owners.add(owner)
    result = dict(version=VERSION, ok=False, status='unknown', units=units,
                  z_mm=z_mm, depth_mm=depth_mm, bottom_z_mm=bottom, cut_direction=[0.,0.,-1.],
                  plane_source='explicit_z_mm_argument', depth_source='explicit_depth_mm_argument',
                  coordinate_frame='caller_snapshot_coordinates_no_transform',
                  selected_edge_tags=sorted(tags), body_tag=next(iter(owners)) if len(owners) == 1 else None,
                  tolerance_mm=TOL_MM, profiles=[], circular_profile_candidates=[], diagnostics=[],
                  original_algorithm_equivalent=False, native_verified=False, executable=False,
                  unsupported=['material side and original family/route', 'physical hole termination',
                               'depth inheritance', 'tool/holder accessibility', 'non-XY curves and non-circular splines'])
    if not edges:
        result['diagnostics'].append(dict(code='empty_edge_selection'))
        return result
    if len(owners) > 1:
        result['diagnostics'].append(dict(code='mixed_or_missing_owner_context'))
        return result
    segments = []
    for e in sorted(edges, key=lambda x: x['tag']):
        s, code = _read_segment(e, z_mm)
        if code:
            result['diagnostics'].append(dict(edge_tag=e['tag'], code=code))
        else:
            segments.append(s)
    if result['diagnostics']:
        return result
    result['max_plane_deviation_mm'] = max(
        [abs(v[2]-z_mm) for e in edges for v in e['vertices']] +
        [abs(e['arc_geometry']['center'][2]-z_mm) for e in edges if e.get('arc_geometry')])
    try:
        loops, diagnostics = _assemble(segments)
        result['diagnostics'].extend(diagnostics)
        if not diagnostics:
            result['diagnostics'].extend(_simple_loops(loops))
        if result['diagnostics']:
            return result
        pairs = [_profile(ss, z_mm, depth_mm) for ss in loops]
        pairs.sort(key=lambda pair: pair[0]['signature'])
        profiles = [p for p, ss in pairs]
        for i, (profile, ss) in enumerate(pairs):
            containers = []
            for j, (other, other_ss) in enumerate(pairs):
                if i == j:
                    continue
                inside = _inside(ss[0]['start'], other_ss)
                if inside is None:
                    result['diagnostics'].append(dict(code='containment_numerically_ambiguous',
                                                     edge_tags=profile['edge_tags']+other['edge_tags']))
                elif inside:
                    containers.append(other)
            profile['nesting_depth'] = len(containers)
            profile['nesting_role'] = 'outer_boundary' if len(containers) % 2 == 0 else 'inner_boundary'
            parent = min(containers, key=lambda p: p['area_mm2']) if containers else None
            profile['parent_profile_id'] = parent['id'] if parent else None
            profile['nesting_semantics'] = 'geometric containment only; material side is unspecified'
        if result['diagnostics']:
            return result
        result.update(ok=True, status='recognized', profiles=profiles,
                      request_signature=_hash(dict(z=float(z_mm), depth=float(depth_mm),
                                                   boundaries=[p['signature'] for p in profiles])))
        result['circular_profile_candidates'] = [dict(profile_id=p['id'], **p['circle'],
                                                     requested_depth_mm=depth_mm, physical_hole_type=None,
                                                     original_family=None, executable=False)
                                                for p in profiles if p['circle'] is not None]
    except (ArithmeticError, ValueError) as exc:
        result.update(ok=False, status='unknown', profiles=[], circular_profile_candidates=[])
        result.pop('request_signature', None)
        result['diagnostics'].append(dict(code='geometry_numeric_failure', detail=str(exc)))
    return result
