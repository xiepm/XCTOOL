"""Independent, pure +Z feature decomposition of a freshly captured B-rep graph.

``decompose(analysis, graph=None)`` returns evidence, not machining permission.
``augment`` deep-copies recognize_extended's graph and adds extensions.decomposition.
``assert_current`` rejects stale snapshots/results, including metadata/tag changes.

Rectilinear floor domains are the inclusion-maximal rectangles of the exact
analytic loop arrangement. They can overlap; this is NOT unique design-history
or removed-volume decomposition. Virtual boundaries require explicit native
region construction: assigning the complete seed face to each child is unsafe.
Depth/level relations require complete, reciprocal planar or axial-cylinder
side strips, not a bounding-box height. Analytic fillets require two tangent
planes and complete line/arc trimming; normal samples never prove tangency.

The caller owns fresh native capture. No NX imports, file writes, strategy
selection, vendor-family promotion or visibility/tool-accessibility claims.
"""
import copy
import hashlib
import json
import math
from pathlib import Path

import xc_feature_recognition as recognition

VERSION = '0.2.1'
TOL = recognition.TOL
MAX_GRID_CELLS = 1024
MAX_GRID_AXIS = 65
_SURFACE_TYPES = {16: 'cylinder', 17: 'cone', 18: 'sphere', 19: 'torus',
                  20: 'swept', 23: 'blend_surface', 43: 'parametric_surface',
                  65: 'offset_surface', 66: 'foreign_surface', 67: 'convergent_surface'}


def _source_hashes():
    return {Path(p).name: hashlib.sha256(Path(p).read_bytes()).hexdigest()
            for p in (__file__, recognition.__file__)}


_LOADED_SOURCE_SHA256 = _source_hashes()


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    allow_nan=False).encode('utf-8')).hexdigest()


def _q(value):
    if isinstance(value, (list, tuple)):
        return [_q(v) for v in value]
    return int(round(value / TOL))


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def _sub(a, b):
    return [x-y for x, y in zip(a, b)]


def _unit(a):
    return [x / math.hypot(*a) for x in a]


def _cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def _model(a):
    return {f['tag']: f for f in a['faces']}, {e['tag']: e for e in a.get('edges', [])}


def _complete_face(a, face, faces, edges):
    tags = face.get('edge_tags', [])
    if not tags or len(tags) != len(set(tags)):
        return False
    incident = {e['tag'] for e in edges.values() if face['tag'] in e.get('face_tags', [])}
    return set(tags) == incident and all(
        recognition._adjacent(a, face, edges.get(t), faces)[1] is None for t in tags)


def _scope(a, graph):
    return dict(part_tag=a['part_tag'], body_tag=a['body_tag'], units='mm', direction=[0., 0., 1.],
                analysis_sha256=_hash(a), graph_sha256=_hash(graph),
                source_sha256=copy.deepcopy(_LOADED_SOURCE_SHA256),
                caller_must_capture_fresh=True, native_freshness_verified=False)


def _fresh(a, graph):
    if _source_hashes() != _LOADED_SOURCE_SHA256:
        raise ValueError('Loaded sources changed; reload recognition and decomposition before capture')
    for name in ('part_tag', 'body_tag'):
        if isinstance(a.get(name), bool) or not isinstance(a.get(name), int) or a[name] <= 0:
            raise ValueError('Explicit current part/body identities required')
    fresh = recognition.recognize_extended(a)
    if graph is not None:
        supplied = copy.deepcopy(graph)
        supplied.get('extensions', {}).pop('decomposition', None)
        if _hash(supplied) != _hash(fresh):
            raise ValueError('Graph differs from current analysis; re-identification required')
    return fresh


def _inside(point, polygon):
    x, y = point
    inside = False
    for p, q in zip(polygon, polygon[1:] + polygon[:1]):
        if (p[1] > y) != (q[1] > y):
            if x < p[0] + (y-p[1]) * (q[0]-p[0]) / (q[1]-p[1]):
                inside = not inside
    return inside


def _inside_analytic(point, loop):
    """Exact line/circle ray crossings; retry a ray through an endpoint/tangent.

    None means boundary/tolerance ambiguity. No chords or curve tessellation.
    The loop must already be simple; callers prove inter-loop disjointness.
    """
    for s in loop['segments']:
        if s['kind'] == 'line':
            if recognition._point_segment_distance(point, s['start'], s['end']) <= TOL:
                return None
        elif (abs(math.dist(point, s['center'])-s['radius']) <= TOL
              and recognition._arc_contains(s, point)):
            return None
    for angle in (0., .317, .739, 1.123, 1.719, 2.137, 2.719):
        u, v = [math.cos(angle), math.sin(angle)], [-math.sin(angle), math.cos(angle)]
        x, y = _dot(point, u), _dot(point, v)
        crossings, ambiguous = 0, False
        for s in loop['segments']:
            p, q = [[_dot(t, u), _dot(t, v)] for t in (s['start'], s['end'])]
            if min(abs(p[1]-y), abs(q[1]-y)) <= TOL:
                ambiguous = True
                break
            if s['kind'] == 'line':
                if (p[1] > y) != (q[1] > y):
                    hit = p[0] + (y-p[1])*(q[0]-p[0])/(q[1]-p[1])
                    crossings += hit > x
                continue
            cx, cy = _dot(s['center'], u), _dot(s['center'], v)
            dy = y-cy
            if abs(abs(dy)-s['radius']) <= TOL:
                ambiguous = True
                break
            if abs(dy) >= s['radius']:
                continue
            dx = math.sqrt(s['radius']**2-dy**2)
            for hx in (cx-dx, cx+dx):
                hit = [u[i]*hx+v[i]*y for i in range(2)]
                if hx > x and recognition._arc_contains(s, hit):
                    crossings += 1
        if not ambiguous:
            return bool(crossings % 2)
    return None


def analyze_boundary(analysis, face_tag):
    """Extend the legacy proven boundary with exact analytic arc-loop nesting.

    Full original adjacency is checked before constructing validation-only
    single-loop views. Those views are never exported as native faces.
    All other legacy failures remain failures; no invalid edge is hidden.
    """
    legacy = recognition.analyze_face_boundary(analysis, face_tag)
    if legacy['status'] == 'proven' or legacy['diagnostics'] != ['arc_loop_nesting_not_proven']:
        return legacy
    faces, edges = _model(analysis)
    seed = faces[face_tag]
    if not _complete_face(analysis, seed, faces, edges):
        return legacy
    remaining = set(seed['edge_tags'])
    groups = []
    while remaining:
        seen, pending = set(), [min(remaining)]
        while pending:
            tag = pending.pop()
            if tag in seen:
                continue
            seen.add(tag)
            pending.extend(t for t in remaining-seen
                           if any(math.dist(p, q) <= TOL for p in edges[tag]['vertices'] for q in edges[t]['vertices']))
        remaining -= seen
        groups.append(seen)
    loops = []
    for group in groups:
        view = dict(analysis)
        local_seed = dict(seed, edge_tags=sorted(group))
        view['faces'] = [local_seed if f['tag'] == face_tag else f for f in analysis['faces']]
        view['edges'] = [e for e in analysis['edges'] if face_tag not in e['face_tags'] or e['tag'] in group]
        result = recognition.analyze_face_boundary(view, face_tag)
        if result['status'] != 'proven' or len(result['loops']) != 1:
            return dict(status='unknown', loops=[], diagnostics=['analytic_component_not_a_single_proven_loop'])
        loops.extend(result['loops'])
    for i, loop in enumerate(loops):
        for other in loops[:i]:
            for s in loop['segments']:
                for t in other['segments']:
                    hits = recognition._intersections(s, t)
                    if hits is None or hits:
                        return dict(status='unknown', loops=[], diagnostics=['analytic_loops_touch_or_intersect'])
    for loop in loops:
        inside = [_inside_analytic(loop['segments'][0]['start'], other) for other in loops if other is not loop]
        if None in inside:
            return dict(status='unknown', loops=[], diagnostics=['analytic_containment_tolerance_ambiguous'])
        loop['nesting_depth'] = sum(inside)
    if sum(l['nesting_depth'] == 0 for l in loops) != 1 or any(l['nesting_depth'] > 1 for l in loops):
        return dict(status='unknown', loops=[], diagnostics=['disjoint_outer_or_nested_material_regions'])
    return dict(status='proven', loops=sorted(loops, key=lambda l: (l['nesting_depth'], l['edge_tags'])),
                diagnostics=[], proof='simple_disjoint_analytic_loops_and_exact_ray_containment',
                legacy_status=legacy['status'])


def _coordinates(values):
    groups = []
    for value in sorted(values):
        if not groups or value-groups[-1][0] > TOL:
            groups.append([value])
        else:
            groups[-1].append(value)
    result = [sum(g)/len(g) for g in groups]
    if any(b-a <= 4*TOL for a, b in zip(result, result[1:])):
        raise ValueError('grid_coordinates_tolerance_ambiguous')
    return result


def _arrangement(loops):
    if any(l['kind'] != 'polygon' for l in loops):
        raise ValueError('nonlinear_loop_decomposition_unknown')
    segments = [s for l in loops for s in l['segments']]
    angles = []
    for s in segments:
        d = _sub(s['end'], s['start'])
        theta = math.atan2(d[1], d[0]) % (math.pi/2)
        angles.append(0. if min(theta, math.pi/2-theta) < 1.e-7 else theta)
    angle = min(angles)
    u, v = [math.cos(angle), math.sin(angle)], [-math.sin(angle), math.cos(angle)]
    projected = []
    for loop in loops:
        points = [[_dot(s['start'], u), _dot(s['start'], v)] for s in loop['segments']]
        for p, q in zip(points, points[1:]+points[:1]):
            d = _sub(q, p)
            if min(abs(d[0]), abs(d[1])) > TOL or max(abs(d[0]), abs(d[1])) <= 4*TOL:
                raise ValueError('nonorthogonal_or_degenerate_boundary')
        projected.append(points)
    xs = _coordinates([p[0] for poly in projected for p in poly])
    ys = _coordinates([p[1] for poly in projected for p in poly])
    nx, ny = len(xs)-1, len(ys)-1
    if max(nx, ny) > MAX_GRID_AXIS or nx*ny > MAX_GRID_CELLS:
        raise ValueError('arrangement_complexity_limit')
    cells = [[sum(_inside([(xs[x]+xs[x+1])/2, (ys[y]+ys[y+1])/2], p)
                  for p in projected) % 2 == 1 for x in range(nx)] for y in range(ny)]
    area = sum((xs[x+1]-xs[x])*(ys[y+1]-ys[y])
               for y in range(ny) for x in range(nx) if cells[y][x])
    expected = sum(l['area_mm2'] * (-1 if l['nesting_depth'] % 2 else 1) for l in loops)
    if not math.isclose(area, expected, abs_tol=TOL*TOL, rel_tol=1.e-9):
        raise ValueError('analytic_loop_and_arrangement_area_disagree')
    rectangles = []
    for y0 in range(ny):
        row = [True]*nx
        for y1 in range(y0+1, ny+1):
            row = [old and new for old, new in zip(row, cells[y1-1])]
            x = 0
            while x < nx:
                if not row[x]:
                    x += 1
                    continue
                x0 = x
                while x < nx and row[x]:
                    x += 1
                if y0 and all(cells[y0-1][k] for k in range(x0, x)):
                    continue
                if y1 < ny and all(cells[y1][k] for k in range(x0, x)):
                    continue
                rectangles.append((x0, x, y0, y1))
    covered = {(x, y) for x0, x1, y0, y1 in rectangles
               for x in range(x0, x1) for y in range(y0, y1)}
    occupied = {(x, y) for y in range(ny) for x in range(nx) if cells[y][x]}
    if covered != occupied or not occupied:
        raise ValueError('rectangle_union_not_equal_to_trimmed_floor')
    return u, v, xs, ys, rectangles, area


def _wall_rectangle(a, face, faces, edges):
    """Prove a vertical rectangular plane from all four native edges."""
    n = _unit(face['normal'])
    if face['uf_type'] != 22 or abs(n[2]) > 1.e-7 or not _complete_face(a, face, faces, edges):
        return None
    es = [edges[t] for t in face['edge_tags']]
    if len(es) != 4 or any(not e.get('linear') or e.get('circular') for e in es):
        return None
    tangent = [-n[1], n[0], 0.]
    pairs = []
    for e in es:
        if len(e['vertices']) != 2:
            return None
        if any(abs(_dot(_sub(p, face['point']), n)) > TOL for p in e['vertices']):
            return None
        pairs.append([[_dot(p, tangent), p[2]] for p in e['vertices']])
    try:
        us = _coordinates([p[0] for pair in pairs for p in pair])
        zs = _coordinates([p[1] for pair in pairs for p in pair])
    except ValueError:
        return None
    if len(us) != 2 or len(zs) != 2:
        return None
    corners = [[u, z] for u in us for z in zs]
    connections = []
    horizontal = []
    for e, pair in zip(es, pairs):
        ids = [[i for i, c in enumerate(corners) if math.dist(p, c) <= TOL] for p in pair]
        if any(len(found) != 1 for found in ids):
            return None
        i, j = ids[0][0], ids[1][0]
        if i == j or (corners[i][0] != corners[j][0] and corners[i][1] != corners[j][1]):
            return None
        connections.append(tuple(sorted((i, j))))
        if abs(pair[0][1]-pair[1][1]) <= TOL:
            other, _ = recognition._adjacent(a, face, e, faces)
            horizontal.append(dict(edge_tag=e['tag'], z=sum(p[1] for p in pair)/2,
                                   face_tag=other['tag'], horizontal_up=recognition._horizontal(other)
                                   and all(abs(p[2]-other['point'][2]) <= TOL for p in e['vertices'])))
    if len(set(connections)) != 4 or any(sum(i in c for c in connections) != 2 for i in range(4)):
        return None
    return dict(z_min=zs[0], z_max=zs[1], horizontal_edges=horizontal)


def _planar_strip(a, face, faces, edges):
    """Complete planar trapezoid between two true horizontal edges.

    Includes tilted walls and end walls whose upper/lower spans differ.
    Coordinates/plane incidence and the actual four-edge cycle prove the strip.
    """
    n = _unit(face['normal'])
    if face['uf_type'] != 22 or abs(n[2]) > 1.-1.e-7 or not _complete_face(a, face, faces, edges):
        return None
    es = [edges[t] for t in face['edge_tags']]
    if len(es) != 4 or any(not e.get('linear') or e.get('circular') or len(e['vertices']) != 2 for e in es):
        return None
    vertices, pairs, horizontal = [], [], []
    for e in es:
        ids = []
        for p in e['vertices']:
            if abs(_dot(_sub(p, face['point']), n)) > TOL:
                return None
            matches = [i for i, q in enumerate(vertices) if math.dist(p, q) <= TOL]
            if len(matches) > 1:
                return None
            if not matches:
                vertices.append(p)
                matches = [len(vertices)-1]
            ids.append(matches[0])
        if ids[0] == ids[1]:
            return None
        pairs.append(tuple(sorted(ids)))
        if abs(e['vertices'][0][2]-e['vertices'][1][2]) <= TOL:
            other, _ = recognition._adjacent(a, face, e, faces)
            horizontal.append(dict(edge_tag=e['tag'], z=sum(p[2] for p in e['vertices'])/2,
                face_tag=other['tag'], horizontal_up=recognition._horizontal(other)
                and all(abs(p[2]-other['point'][2]) <= TOL for p in e['vertices'])))
    if (len(vertices) != 4 or len(set(pairs)) != 4 or len(horizontal) != 2
            or any(sum(i in pair for pair in pairs) != 2 for i in range(4))):
        return None
    horizontal.sort(key=lambda x: x['z'])
    z0, z1 = [h['z'] for h in horizontal]
    if z1-z0 <= TOL or any(min(abs(p[2]-z0), abs(p[2]-z1)) > TOL for p in vertices):
        return None
    tangent = _unit(_cross([0., 0., 1.], n))
    # Nonadjacent real edges cannot cross, even in an adversarial bow-tie wire.
    for i, e in enumerate(es):
        for j in range(i):
            if set(pairs[i]) & set(pairs[j]):
                continue
            segs = [dict(kind='line', start=[_dot(k['vertices'][0], tangent), k['vertices'][0][2]],
                         end=[_dot(k['vertices'][1], tangent), k['vertices'][1][2]]) for k in (e, es[j])]
            hits = recognition._intersections(*segs)
            if hits is None or hits:
                return None
    return dict(kind='planar_wall_strip', z_min=z0, z_max=z1, horizontal_edges=horizontal,
                tilt_from_vertical_deg=math.degrees(math.asin(abs(n[2]))),
                slope_semantics='independent geometric degrees; no original CSV S unit inferred')


def _axial_strip(a, face, faces, edges):
    if (face['uf_type'] != 16 or abs(_unit(face['direction'])[2]) < 1.-1.e-7
            or face.get('sense') not in (-1, 1) or not _complete_face(a, face, faces, edges)):
        return None
    circles, lines = [], []
    for tag in face['edge_tags']:
        e = edges[tag]
        other, _ = recognition._adjacent(a, face, e, faces)
        if e.get('circular') and not e.get('linear'):
            s, reason = recognition._segment(e, face, e['vertices'][0][2])
            if reason or math.dist(s['center'], face['point'][:2]) > TOL or abs(s['radius']-face['radius']) > TOL:
                return None
            circles.append(dict(edge_tag=tag, z=e['vertices'][0][2], segment=s, face_tag=other['tag'],
                horizontal_up=recognition._horizontal(other) and abs(other['point'][2]-e['vertices'][0][2]) <= TOL))
        elif e.get('linear') and not e.get('circular'):
            if len(e['vertices']) != 2 or math.dist(e['vertices'][0][:2], e['vertices'][1][:2]) > TOL:
                return None
            lines.append(e)
        else:
            return None
    if len(circles) != 2:
        return None
    circles.sort(key=lambda x: x['z'])
    lo, hi = circles
    if hi['z']-lo['z'] <= TOL or not _same_segment(lo['segment'], hi['segment']):
        return None
    full = lo['segment']['kind'] == 'circle'
    if (full and lines) or (not full and len(lines) != 2):
        return None
    for cap in circles:
        for point in edges[cap['edge_tag']]['vertices']:
            if not full and sum(any(math.dist(point, p) <= TOL for p in e['vertices']) for e in lines) != 1:
                return None
    for e in lines:
        for point in e['vertices']:
            if sum(any(math.dist(point, p) <= TOL for p in edges[c['edge_tag']]['vertices']) for c in circles) != 1:
                return None
    return dict(kind='axial_cylindrical_strip', z_min=lo['z'], z_max=hi['z'], horizontal_edges=circles,
                radius_mm=face['radius'], angular_span_degrees=math.degrees(abs(lo['segment']['sweep'])),
                tilt_from_vertical_deg=0.)


def _side_strip(a, face, faces, edges):
    return _planar_strip(a, face, faces, edges) or _axial_strip(a, face, faces, edges)


def _toward_floor_air(segment, nesting_depth, face):
    tangent = recognition._tangent(segment)
    inward = [-tangent[1], tangent[0]]
    sign = -1 if nesting_depth else 1
    if face['uf_type'] == 22:
        n = _unit(face['normal'])[:2]
        if math.hypot(*n) <= 1.e-7:
            return False
        n = _unit(n)
    elif face['uf_type'] == 16 and segment['kind'] in ('arc', 'circle'):
        n = [face['sense']*x for x in _unit(_sub(segment['start'], segment['center']))]
    else:
        return False
    return _dot(n, inward)*sign > 1.-1.e-7


def _depth_evidence(a, region, faces, edges):
    z = faces[region['seed_face_tags'][0]]['point'][2]
    rows = []
    segments = [(loop, s) for loop in region['boundary']['loops'] for s in loop['segments']]
    for loop, s in segments:
        face = faces[s['adjacent_face_tag']]
        proof = _side_strip(a, face, faces, edges)
        if not proof or abs(proof['z_min']-z) > TOL or not _toward_floor_air(s, loop['nesting_depth'], face):
            continue
        lower = [e for e in proof['horizontal_edges'] if e['edge_tag'] == s['edge_tag'] and e['horizontal_up']]
        top = [e for e in proof['horizontal_edges'] if abs(e['z']-proof['z_max']) <= TOL and e['horizontal_up']]
        if len(top) == len(lower) == 1:
            rows.append(dict(side_face_tag=face['tag'], depth_mm=proof['z_max']-z,
                upper_face_tag=top[0]['face_tag'], upper_edge_tag=top[0]['edge_tag'],
                connector_kind=proof['kind'], tilt_from_vertical_deg=proof['tilt_from_vertical_deg']))
    depth = None
    if rows and len(rows) == len(segments) and max(r['depth_mm'] for r in rows)-min(r['depth_mm'] for r in rows) <= TOL:
        depth = sum(r['depth_mm'] for r in rows)/len(rows)
    return depth, rows


def _supports(rect, loops, u, v, faces, z):
    """Native boundary portions and explicit virtual remainder on each side."""
    x0, x1, y0, y1 = rect
    rows = []
    for axis, value, low, high, inward in (
            (0, x0, y0, y1, u), (0, x1, y0, y1, [-t for t in u]),
            (1, y0, x0, x1, v), (1, y1, x0, x1, [-t for t in v])):
        native = []
        for loop in loops:
            for s in loop['segments']:
                pq = [[_dot(p, u), _dot(p, v)] for p in (s['start'], s['end'])]
                if any(abs(p[axis]-value) > TOL for p in pq):
                    continue
                lo, hi = max(low, min(p[1-axis] for p in pq)), min(high, max(p[1-axis] for p in pq))
                if hi-lo <= TOL:
                    continue
                f = faces[s['adjacent_face_tag']]
                n = _unit(f['normal'])
                wall = (f['uf_type'] == 22 and abs(n[2]) < 1.e-7
                        and _dot(n[:2], inward) > 1.-1.e-7
                        and all(abs(_dot(_sub([*p, z], f['point']), n)) <= TOL
                                for p in (s['start'], s['end'])))
                native.append(dict(edge_tag=s['edge_tag'], side_face_tag=f['tag'], interval_mm=[lo, hi],
                                   inward_vertical_plane_verified=wall))
        intervals = sorted(row['interval_mm'] for row in native)
        virtual, cursor = [], low
        for lo, hi in intervals:
            if lo > cursor+TOL:
                virtual.append([cursor, lo])
            cursor = max(cursor, hi)
        if high > cursor+TOL:
            virtual.append([cursor, high])
        rows.append(dict(axis=axis, coordinate_mm=value, interval_mm=[low, high],
                         native_boundary=native, virtual_intervals_mm=virtual))
    return rows


def _floor(a, region, faces, edges):
    seed = faces[region['seed_face_tags'][0]]
    result = dict(feature_id=region['feature_id'], seed_face_tags=[seed['tag']],
                  status='unknown', kind='unknown', constituents=[], intersections=[], diagnostics=[],
                  original_family=None, original_subtype=None, executable=False)
    if region['boundary']['status'] != 'proven':
        result['diagnostics'].append('seed_closed_boundary_not_proven')
        return result
    loops = region['boundary']['loops']
    try:
        u, v, xs, ys, rectangles, area = _arrangement(loops)
    except ValueError as error:
        result['diagnostics'].append(str(error))
        return result
    z = seed['point'][2]
    source_key = recognition.geometry_signature(a, [seed['tag']])['sha256']
    depth, depth_rows = _depth_evidence(a, region, faces, edges)
    if depth is None:
        result['diagnostics'].append('uniform_depth_not_proven_from_complete_side_topology')
    rect_values = []
    for x0, x1, y0, y1 in rectangles:
        box = [xs[x0], xs[x1], ys[y0], ys[y1]]
        rect_values.append(box)
        width_u, width_v = box[1]-box[0], box[3]-box[2]
        points = [[u[0]*x+v[0]*y, u[1]*x+v[1]*y, z]
                  for x, y in ((box[0], box[2]), (box[1], box[2]), (box[1], box[3]), (box[0], box[3]))]
        support = _supports(box, loops, u, v, faces, z)
        long_axis = 0 if width_u > width_v+TOL else (1 if width_v > width_u+TOL else None)
        sides = [r for r in support if r['axis'] == (1-long_axis if long_axis is not None else -1)]
        channel = len(sides) == 2 and all(any(n['inward_vertical_plane_verified'] for n in r['native_boundary']) for r in sides)
        key = _hash(dict(seed=source_key, vertices=sorted(_q(p) for p in points)))
        result['constituents'].append(dict(stable_key=key, kind='straight_channel_region' if channel else 'rectangular_floor_domain',
            polygon_xyz=points, floor_z_mm=z, width_mm=min(width_u, width_v), length_mm=max(width_u, width_v),
            long_axis_uv=long_axis, area_mm2=width_u*width_v, depth_mm=depth,
            boundary_evidence=support, seed_face_tags=[seed['tag']],
            original_family=None, original_subtype=None, executable=False,
            requires_explicit_region_boundary=True, machining_feature_volume_proven=False))
    for i, p in enumerate(rect_values):
        for j in range(i+1, len(rect_values)):
            q = rect_values[j]
            box = [max(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), min(p[3], q[3])]
            if box[1]-box[0] > TOL and box[3]-box[2] > TOL:
                result['intersections'].append(dict(constituent_keys=[result['constituents'][k]['stable_key'] for k in (i, j)],
                    area_mm2=(box[1]-box[0])*(box[3]-box[2]), bounds_uv_mm=box,
                    relation='shared_floor_domain', volumetric_intersection_proven=False))
    kind = 'rectilinear_floor' if len(rectangles) == 1 else 'rectilinear_compound_floor'
    if len(rectangles) == 2 and len(result['intersections']) == 1:
        children = result['constituents']
        if all(c['kind'] == 'straight_channel_region' for c in children) and children[0]['long_axis_uv'] != children[1]['long_axis_uv']:
            overlap = result['intersections'][0]['bounds_uv_mm']
            arms = []
            for c, box in zip(children, rect_values):
                k = c['long_axis_uv']*2
                arms.append(int(overlap[k] > box[k]+TOL) + int(overlap[k+1] < box[k+1]-TOL))
            kind = {(2, 2): 'cross_channels', (1, 2): 'tee_channels', (1, 1): 'elbow_channels'}.get(tuple(sorted(arms)), kind)
    result.update(status='proven_planar_cover', kind=kind, union_area_mm2=area,
                  basis_xy=[u, v], depth_mm=depth, depth_evidence=depth_rows,
                  inner_loop_count=sum(l['nesting_depth'] == 1 for l in loops),
                  rectangle_cover_complete=True, unique_design_history_proven=False,
                  domain='trimmed_horizontal_floor_only', signature_quantum_mm=TOL,
                  stable_key=_hash(dict(seed=source_key, children=sorted(c['stable_key'] for c in result['constituents']))))
    return result


def _same_segment(p, q):
    if p['kind'] != q['kind']:
        return False
    if p['kind'] == 'line':
        return ((math.dist(p['start'], q['start']) <= TOL and math.dist(p['end'], q['end']) <= TOL)
                or (math.dist(p['start'], q['end']) <= TOL and math.dist(p['end'], q['start']) <= TOL))
    if math.dist(p['center'], q['center']) > TOL or abs(p['radius']-q['radius']) > TOL:
        return False
    if p['kind'] == 'circle':
        return True
    def midpoint(s):
        angle = math.atan2(s['start'][1]-s['center'][1], s['start'][0]-s['center'][0])+s['sweep']/2
        return [s['center'][0]+s['radius']*math.cos(angle), s['center'][1]+s['radius']*math.sin(angle)]
    return (abs(abs(p['sweep'])-abs(q['sweep'])) < 1.e-7 and math.dist(midpoint(p), midpoint(q)) <= TOL
            and ((math.dist(p['start'], q['start']) <= TOL and math.dist(p['end'], q['end']) <= TOL)
                 or (math.dist(p['start'], q['end']) <= TOL and math.dist(p['end'], q['start']) <= TOL)))


def _level_relations(a, regions, faces, edges):
    relations = []
    regions = [r for r in regions if r['boundary']['status'] == 'proven']
    for low in regions:
        lf = faces[low['seed_face_tags'][0]]
        for high in regions:
            hf = faces[high['seed_face_tags'][0]]
            z0, z1 = lf['point'][2], hf['point'][2]
            if z1-z0 <= TOL:
                continue
            for ll in low['boundary']['loops']:
                for hl in high['boundary']['loops']:
                    if (ll['nesting_depth'], hl['nesting_depth']) not in ((0, 1), (1, 0)):
                        continue
                    if len(ll['segments']) != len(hl['segments']):
                        continue
                    evidence = []
                    for s in ll['segments']:
                        matches = [t for t in hl['segments'] if s['adjacent_face_tag'] == t['adjacent_face_tag']]
                        if len(matches) != 1:
                            break
                        t = matches[0]
                        wall = faces[s['adjacent_face_tag']]
                        proof = _side_strip(a, wall, faces, edges)
                        valid = proof and abs(proof['z_min']-z0) <= TOL and abs(proof['z_max']-z1) <= TOL
                        valid = valid and {h['edge_tag'] for h in proof['horizontal_edges'] if h['horizontal_up']} == {s['edge_tag'], t['edge_tag']}
                        if not valid:
                            break
                        if not _toward_floor_air(s, ll['nesting_depth'], wall):
                            break
                        evidence.append(dict(lower_edge_tag=s['edge_tag'], upper_edge_tag=t['edge_tag'], side_face_tag=wall['tag'],
                            connector_kind=proof['kind'], tilt_from_vertical_deg=proof['tilt_from_vertical_deg']))
                    if len(evidence) != len(ll['segments']):
                        continue
                    recess = ll['nesting_depth'] == 0
                    parent, child = (high, low) if recess else (low, high)
                    relations.append(dict(relation='nested_recess_level' if recess else 'island_top',
                        parent_feature_id=parent['feature_id'], child_feature_id=child['feature_id'],
                        lower_seed_face_tag=lf['tag'], upper_seed_face_tag=hf['tag'],
                        depth_or_height_mm=z1-z0, boundary_evidence=evidence,
                        geometry_proof='loop_correspondence_through_complete_analytic_side_strips',
                        executable=False, volumetric_decomposition_proven=False))
    return relations


def _hierarchy(relations):
    """Topological containment paths, never nesting inferred from XY boxes."""
    parents, children = {}, {}
    for r in relations:
        parent, child = r['parent_feature_id'], r['child_feature_id']
        parents.setdefault(child, set()).add(parent)
        children.setdefault(parent, set()).add(child)
    nodes = set(parents) | set(children)
    roots = sorted(nodes-set(parents))
    diagnostics = []
    if any(len(p) > 1 for p in parents.values()):
        diagnostics.append('multiple_topological_parents_not_unique_feature_history')
    visited, pending = set(), [(node, [node]) for node in roots]
    paths = []
    while pending:
        node, path = pending.pop()
        visited.add(node)
        if len(paths)+len(pending) > MAX_GRID_CELLS:
            return dict(status='unknown', paths=[], diagnostics=['hierarchy_complexity_limit'])
        if not children.get(node):
            paths.append(path)
        for child in sorted(children.get(node, [])):
            if child in path:
                return dict(status='unknown', paths=[], diagnostics=['cyclic_level_relations'])
            pending.append((child, path+[child]))
    if visited != nodes:
        return dict(status='unknown', paths=[], diagnostics=['cyclic_or_unrooted_level_relations'])
    return dict(status='proven_relation_paths', paths=sorted(paths), roots=roots,
                diagnostics=diagnostics, unique_design_history_proven=False)


def _analytic_domain(a, region, faces, edges):
    boundary = region['boundary']
    row = dict(feature_id=region['feature_id'], seed_face_tags=region['seed_face_tags'],
               boundary=copy.deepcopy(boundary), status='unknown', executable=False,
               original_family=None, original_subtype=None)
    if boundary['status'] != 'proven':
        return row
    loops = boundary['loops']
    depth, evidence = _depth_evidence(a, region, faces, edges)
    primitive = recognition._rounded_shape(loops[0])
    if len(loops) != 1:
        kind, dimensions = 'analytic_floor_with_inner_loops', {}
    elif primitive:
        kind, dimensions = primitive['kind'], {k: v for k, v in primitive.items() if k != 'kind'}
    elif loops[0]['kind'] == 'circle':
        kind, dimensions = 'circular_floor_domain', dict(diameter_mm=2*loops[0]['segments'][0]['radius'])
    else:
        kind, dimensions = 'analytic_trimmed_floor_domain', {}
    row.update(status='proven_trimmed_domain', kind=kind, dimensions=dimensions,
        area_mm2=sum(l['area_mm2']*(-1 if l['nesting_depth'] % 2 else 1) for l in loops),
        floor_z_mm=faces[region['seed_face_tags'][0]]['point'][2], depth_mm=depth,
        depth_evidence=evidence, depth_axis='analysis +Z; vertical height, not sloped wall length',
        inner_loop_count=len(loops)-1, stable_key=recognition.geometry_signature(a, region['seed_face_tags'])['sha256'],
        constituent_volume_decomposition_proven=False, loop_roles='trim topology; not automatic island/tool-route assignment')
    return row


def _axis_descriptor(face):
    axis = _unit(face['direction'])
    if next(x for x in axis if abs(x) > 1.e-12) < 0:
        axis = [-x for x in axis]
    origin = _sub(face['point'], [v*_dot(face['point'], axis) for v in axis])
    return dict(axis=axis, axis_origin=origin, radius_mm=face['radius'])


def _axis_relationship(p, q):
    cross = _cross(p['axis'], q['axis'])
    delta = _sub(p['axis_origin'], q['axis_origin'])
    length = math.hypot(*cross)
    distance = abs(_dot(delta, _unit(cross))) if length > 1.e-7 else math.hypot(*_sub(delta, [x*_dot(delta, p['axis']) for x in p['axis']]))
    angle = math.degrees(math.acos(min(1., abs(_dot(p['axis'], q['axis'])))))
    return dict(axis_angle_degrees=angle, axis_distance_mm=distance,
                relation='coaxial' if length <= 1.e-7 and distance <= TOL else
                         'parallel_offset' if length <= 1.e-7 else 'nonparallel')


def _on_cylinder(point, descriptor):
    v = _sub(point, descriptor['axis_origin'])
    radial = _sub(v, [x*_dot(v, descriptor['axis']) for x in descriptor['axis']])
    return abs(math.hypot(*radial)-descriptor['radius_mm']) <= TOL


def _cone_rings(a, face, faces, edges):
    if (face['uf_type'] != 17 or abs(_unit(face['direction'])[2]) < 1.-1.e-7
            or not _complete_face(a, face, faces, edges) or len(face['edge_tags']) != 2):
        return None
    rings = []
    for tag in face['edge_tags']:
        e = edges[tag]
        other, _ = recognition._adjacent(a, face, e, faces)
        if not e.get('arc_geometry'):
            return None
        s, error = recognition._segment(e, other, e['vertices'][0][2])
        if error or s['kind'] != 'circle' or math.dist(s['center'], face['point'][:2]) > TOL:
            return None
        rings.append(dict(edge_tag=tag, radius_mm=s['radius'], z=e['vertices'][0][2], adjacent_face_tag=other['tag']))
    rings.sort(key=lambda r: r['z'])
    lo, hi = rings
    if hi['z']-lo['z'] <= TOL or abs(hi['radius_mm']-lo['radius_mm']) <= TOL:
        return None
    slope = (hi['radius_mm']-lo['radius_mm'])/(hi['z']-lo['z'])
    if abs(face['radius']-(lo['radius_mm']+slope*(face['point'][2]-lo['z']))) > TOL:
        return None
    return dict(face_tag=face['tag'], kind='coaxial_conical_transition', rings=rings,
                included_angle_degrees=math.degrees(2*math.atan(abs(slope))),
                opens_toward_plus_z=slope > 0, executable=False,
                proof='native_cone_type_axis_reference_radius_and_two_full_analytic_rings')


def _horizontal_trim(a, face, faces):
    """Loop topology of either-facing horizontal plane; preserve native normal."""
    if face['uf_type'] != 22 or abs(_unit(face['normal'])[2]) < 1.-1.e-7:
        return None
    if recognition._horizontal(face):
        return analyze_boundary(a, face['tag'])
    view = dict(a, faces=[dict(f, normal=[0., 0., 1.], direction=[0., 0., 1.]) if f['tag'] == face['tag'] else f
                         for f in faces.values()])
    return analyze_boundary(view, face['tag'])


def _bore_end(a, node, upper, faces, edges, cones):
    strip = _axial_strip(a, faces[node['face_tag']], faces, edges)
    if not strip:
        return dict(kind='unknown', reason='full_axial_strip_missing')
    cap = strip['horizontal_edges'][1 if upper else 0]
    adjacent = faces[cap['face_tag']]
    cone_tags = []
    if upper and adjacent['uf_type'] == 17:
        cone = next((c for c in cones if c['face_tag'] == adjacent['tag']), None)
        if (not cone or not cone['opens_toward_plus_z'] or cone['rings'][0]['edge_tag'] != cap['edge_tag']
                or cone['bore_face_tags'] != [node['face_tag']]):
            return dict(kind='unknown', reason='entry_cone_not_qualified')
        cone_tags.append(cone['face_tag'])
        cap = dict(edge_tag=cone['rings'][1]['edge_tag'], z=cone['rings'][1]['z'])
        adjacent = faces[cone['rings'][1]['adjacent_face_tag']]
    boundary = _horizontal_trim(a, adjacent, faces)
    if not boundary or boundary['status'] != 'proven':
        return dict(kind='unknown', reason='terminal_horizontal_trim_not_proven')
    loops = [l for l in boundary['loops'] if l['edge_tags'] == [cap['edge_tag']] and l['kind'] == 'circle']
    if len(loops) != 1:
        return dict(kind='unknown', reason='terminal_full_circle_loop_not_proven')
    depth = loops[0]['nesting_depth']
    nz = _unit(adjacent['normal'])[2]
    kind = ('entry_opening' if upper and depth == 1 and nz > 0
            else 'exit_opening' if not upper and depth == 1 and nz < 0
            else 'flat_blind_cap' if not upper and depth == 0 and len(boundary['loops']) == 1 and nz > 0
            else 'unknown')
    return dict(kind=kind, face_tag=adjacent['tag'], edge_tag=cap['edge_tag'], z_mm=cap['z'],
                conical_face_tags=cone_tags, native_plane_normal=adjacent['normal'],
                proof='true_terminal_circle_loop_nesting_and_native_oriented_plane')


def _bore_graph(a, faces, edges):
    nodes, links, diagnostics = {}, [], []
    for f in faces.values():
        if f['uf_type'] != 16 or f.get('sense') != -1:
            continue
        if not _complete_face(a, f, faces, edges):
            diagnostics.append(dict(face_tag=f['tag'], reason='bore_wall_reciprocal_topology_incomplete'))
            continue
        descriptor = _axis_descriptor(f)
        strip = _axial_strip(a, f, faces, edges)
        full = strip and abs(strip['angular_span_degrees']-360.) < 1.e-5
        cylindrical_neighbors = [t for eid in f['edge_tags'] for t in edges[eid]['face_tags']
                                 if t != f['tag'] and faces[t]['uf_type'] == 16 and faces[t].get('sense') == -1]
        if not full and not cylindrical_neighbors:
            continue  # A capsule end/corner fillet is not a bore merely because sense=-1.
        nodes[f['tag']] = dict(face_tag=f['tag'], kind='complete_axial_bore_segment' if full else 'trimmed_inward_cylinder',
            **descriptor, top_z_mm=strip['z_max'] if full else None, bottom_z_mm=strip['z_min'] if full else None,
            cylinder_depth_mm=strip['z_max']-strip['z_min'] if full else None,
            diameter_mm=2*f['radius'], full_axial_segment_proven=bool(full),
            stable_key=recognition.geometry_signature(a, [f['tag']])['sha256'], executable=False)
    for e in edges.values():
        tags = e['face_tags']
        if len(tags) != 2 or not all(t in nodes for t in tags):
            continue
        p, q = [nodes[t] for t in tags]
        rel = _axis_relationship(p, q)
        if not e['vertices'] or any(not _on_cylinder(v, d) for v in e['vertices'] for d in (p, q)):
            diagnostics.append(dict(edge_tag=e['tag'], reason='shared_bore_edge_endpoints_disagree_with_cylinders'))
            continue
        if rel['relation'] == 'coaxial':
            kind = 'split_coaxial_cylinder_seam' if abs(p['radius_mm']-q['radius_mm']) <= TOL else 'inconsistent_coaxial_shared_edge'
        elif (abs(rel['axis_distance_mm']-(p['radius_mm']+q['radius_mm'])) <= TOL or
                (rel['relation'] == 'parallel_offset' and abs(rel['axis_distance_mm']-abs(p['radius_mm']-q['radius_mm'])) <= TOL)):
            kind = 'tangent_bore_wall_contact'
        else:
            kind = 'intersecting_bore_wall_boundaries'
        links.append(dict(relation=kind, face_tags=sorted(tags), edge_tags=[e['tag']], axis_relationship=rel,
            proof='same_real_reciprocal_edge_on_two_inward_analytic_cylinders',
            interior_volume_intersection_proven=False, traversable_opening_proven=False, executable=False))
    for f in faces.values():
        if not recognition._horizontal(f):
            continue
        boundary = analyze_boundary(a, f['tag'])
        if boundary['status'] != 'proven' or len(boundary['loops']) != 2 or any(l['kind'] != 'circle' for l in boundary['loops']):
            continue
        outer, inner = [l['segments'][0] for l in boundary['loops']]
        p, q = [nodes.get(s['adjacent_face_tag']) for s in (outer, inner)]
        if not p or not q or not p['full_axial_segment_proven'] or not q['full_axial_segment_proven']:
            continue
        if (_axis_relationship(p, q)['relation'] != 'coaxial' or abs(p['bottom_z_mm']-f['point'][2]) > TOL
                or abs(q['top_z_mm']-f['point'][2]) > TOL):
            continue
        links.append(dict(relation='coaxial_step_shoulder', face_tags=[p['face_tag'], q['face_tag']],
            shoulder_face_tag=f['tag'], edge_tags=[outer['edge_tag'], inner['edge_tag']],
            upper_diameter_mm=p['diameter_mm'], lower_diameter_mm=q['diameter_mm'], step_z_mm=f['point'][2],
            proof='complete_annular_planar_shoulder_between_actual_coaxial_segments', executable=False))
    cones = []
    for f in faces.values():
        if f['uf_type'] != 17:
            continue
        cone = _cone_rings(a, f, faces, edges)
        if cone is None:
            diagnostics.append(dict(face_tag=f['tag'], reason='complete_coaxial_cone_rings_not_proven'))
            continue
        cone['bore_face_tags'] = sorted({r['adjacent_face_tag'] for r in cone['rings'] if r['adjacent_face_tag'] in nodes})
        cones.append(cone)
    adjacency = {t: set() for t in nodes}
    for link in links:
        if link['relation'] == 'inconsistent_coaxial_shared_edge':
            continue
        p, q = link['face_tags']
        adjacency[p].add(q)
        adjacency[q].add(p)
    chains, remaining = [], set(nodes)
    while remaining:
        seen, pending = set(), [min(remaining)]
        while pending:
            tag = pending.pop()
            if tag in seen:
                continue
            seen.add(tag)
            pending.extend(adjacency[tag]-seen)
        remaining -= seen
        chain_links = [r for r in links if set(r['face_tags']) <= seen]
        segmented = all(nodes[t]['full_axial_segment_proven'] for t in seen)
        coaxial = all(_axis_relationship(nodes[min(seen)], nodes[t])['relation'] == 'coaxial' for t in seen)
        chain = dict(face_tags=sorted(seen), kind='coaxial_bore_chain' if coaxial and segmented else 'connected_inward_cylinder_complex',
            segments=sorted((copy.deepcopy(nodes[t]) for t in seen), key=lambda n: (-(n['top_z_mm'] or 0), n['face_tag'])),
            relations=chain_links, original_family=None, executable=False, termination='unknown',
            stable_key=recognition.geometry_signature(a, sorted(seen))['sha256'],
            source_hole_indices=[i+1 for i, h in enumerate(a['holes']) if seen.intersection(h['face_tags'])])
        chain['conical_transition_face_tags'] = [c['face_tag'] for c in cones if seen.intersection(c['bore_face_tags'])]
        chain['top_down_diameters_nonincreasing'] = None
        if coaxial and segmented:
            ordered = chain['segments']
            continuous = (len(chain_links) == len(ordered)-1 and
                all(abs(p['bottom_z_mm']-q['top_z_mm']) <= TOL and any(set(l['face_tags']) == {p['face_tag'], q['face_tag']}
                    and l['relation'] in ('coaxial_step_shoulder', 'split_coaxial_cylinder_seam') for l in chain_links)
                    for p, q in zip(ordered, ordered[1:])))
            entry = _bore_end(a, ordered[0], True, faces, edges, cones)
            terminal = _bore_end(a, ordered[-1], False, faces, edges, cones)
            chain.update(entry=entry, terminal=terminal, axial_chain_continuity_proven=continuous,
                         top_down_diameters_nonincreasing=all(p['diameter_mm'] >= q['diameter_mm']-TOL for p, q in zip(ordered, ordered[1:])))
            if continuous and entry['kind'] == 'entry_opening':
                chain['termination'] = {'exit_opening': 'through', 'flat_blind_cap': 'blind_flat'}.get(terminal['kind'], 'unknown')
        chains.append(chain)
    return dict(nodes=list(nodes.values()), relations=links, conical_transitions=cones, components=chains,
                diagnostics=diagnostics, original_matching_family_inferred=False,
                machining_eligibility='parent must independently qualify termination, accessibility, source process and tool')


def differential_metrics(face, part_tag, body_tag):
    """Signed fundamental-form curvature at explicit native parameter samples.

    Optional face.differential_samples rows: part_tag/body_tag/face_tag, uv,
    point, normal, du/dv/duu/duv/dvv, trimmed_membership_verified=True,
    source='UF_MODL_evaluate_face:DERIV2'. Missing mixed derivative stays unknown.
    Principal-radius sign conventions or original vendor S units are not used.
    """
    rows, diagnostics = [], []
    def vector(value, length=3):
        return (isinstance(value, (list, tuple)) and len(value) == length
                and all(type(x) in (int, float) and math.isfinite(x) for x in value))
    samples = face.get('differential_samples', [])
    if not isinstance(samples, list):
        samples = []
        diagnostics.append(dict(reason='differential_samples_must_be_a_list'))
    for index, s in enumerate(samples):
        if not isinstance(s, dict):
            diagnostics.append(dict(sample=index, reason='invalid_differential_sample'))
            continue
        if (s.get('source') != 'UF_MODL_evaluate_face:DERIV2' or s.get('trimmed_membership_verified') is not True
                or any(type(s.get(k)) is not int for k in ('part_tag', 'body_tag', 'face_tag'))
                or (s.get('part_tag'), s.get('body_tag'), s.get('face_tag')) != (part_tag, body_tag, face['tag'])):
            diagnostics.append(dict(sample=index, reason='differential_provenance_trim_or_owner_unqualified'))
            continue
        if not vector(s.get('uv'), 2) or any(not vector(s.get(k)) for k in ('point', 'normal', 'du', 'dv', 'duu', 'duv', 'dvv')):
            diagnostics.append(dict(sample=index, reason='missing_nonfinite_or_incomplete_derivatives'))
            continue
        uv = face.get('uv_bounds')
        if not vector(uv, 4) or not (uv[0] <= s['uv'][0] <= uv[1] and uv[2] <= s['uv'][1] <= uv[3]):
            diagnostics.append(dict(sample=index, reason='uv_outside_captured_domain'))
            continue
        du, dv, n = s['du'], s['dv'], s['normal']
        E, F, G = _dot(du, du), _dot(du, dv), _dot(dv, dv)
        determinant = E*G-F*F
        if (not all(math.isfinite(x) for x in (E, F, G, determinant)) or E <= 0 or G <= 0
                or determinant <= 1.e-12*E*G or abs(math.hypot(*n)-1.) > 1.e-6):
            diagnostics.append(dict(sample=index, reason='singular_parameterization_or_invalid_normal'))
            continue
        if abs(abs(_dot(_unit(_cross(du, dv)), n))-1.) > 1.e-6:
            diagnostics.append(dict(sample=index, reason='normal_disagrees_with_derivative_plane'))
            continue
        L, M, N = [_dot(n, s[k]) for k in ('duu', 'duv', 'dvv')]
        gaussian, mean = (L*N-M*M)/determinant, (E*N-2*F*M+G*L)/(2*determinant)
        discriminant = mean*mean-gaussian
        if (not all(math.isfinite(x) for x in (gaussian, mean, discriminant)) or
                discriminant < -1.e-10*max(1., mean*mean, abs(gaussian))):
            diagnostics.append(dict(sample=index, reason='inconsistent_fundamental_forms'))
            continue
        principal = [mean-math.sqrt(max(0., discriminant)), mean+math.sqrt(max(0., discriminant))]
        zero = [abs(k) <= 1.e-8 for k in principal]
        kind = ('flat_at_sample' if all(zero) else 'parabolic_at_sample' if any(zero)
                else 'hyperbolic_at_sample' if principal[0]*principal[1] < 0 else 'elliptic_at_sample')
        rows.append(dict(uv=list(s['uv']), point=list(s['point']), normal=list(n), kind=kind,
            principal_curvatures_per_mm=principal, gaussian_curvature_per_mm2=gaussian,
            mean_curvature_per_mm=mean, curvature_sign_convention='second_fundamental_form_dot_explicit_outward_face_normal',
            trimmed_membership_verified=True))
    return dict(face_tag=face['tag'], status='qualified_local_samples' if rows else 'unknown', samples=rows,
                observed_kinds=sorted({r['kind'] for r in rows}), diagnostics=diagnostics,
                whole_face_classification_proven=False, native_capture_verified_by_this_module=False,
                zero_curvature_threshold_per_mm=1.e-8, original_slope_value=None)


def _arc_valid(edge, center, axis, radius):
    arc = edge.get('arc_geometry', {})
    if not edge.get('circular') or edge.get('linear') or len(edge.get('vertices', [])) != 2:
        return None
    try:
        c, ax, r, sweep = arc['center'], _unit(arc['axis']), arc['radius'], arc['sweep_radians']
        if (abs(abs(_dot(ax, axis))-1) > 1.e-7 or abs(r-radius) > TOL
                or not 1.e-7 < abs(sweep) < math.pi-1.e-7):
            return None
        delta = _sub(c, center)
        if math.hypot(*_sub(delta, [v*_dot(delta, axis) for v in axis])) > TOL:
            return None
        p, q = [_sub(v, c) for v in edge['vertices']]
        if any(abs(math.hypot(*v)-r) > TOL or abs(_dot(v, ax)) > TOL for v in (p, q)):
            return None
        expected = [p[i]*math.cos(sweep)+_cross(ax, p)[i]*math.sin(sweep) for i in range(3)]
        if math.dist(expected, q) > TOL:
            return None
        return dict(center=c, sweep_degrees=math.degrees(abs(sweep)), endpoints=edge['vertices'])
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def _cylinder_transition(a, face, faces, edges):
    """Strict four-edge circular patch with two tangent planes, two arc caps."""
    if not _complete_face(a, face, faces, edges) or len(face['edge_tags']) != 4:
        return None
    axis, center, radius = _unit(face['direction']), face['point'], face['radius']
    planes, caps = [], []
    sense = face.get('sense')
    if sense not in (-1, 1):
        return None
    for tag in face['edge_tags']:
        e = edges[tag]
        other, _ = recognition._adjacent(a, face, e, faces)
        if e.get('linear') and not e.get('circular') and other['uf_type'] == 22:
            if len(e['vertices']) != 2 or math.dist(*e['vertices']) <= TOL:
                return None
            n = _unit(other['normal'])
            direction = _unit(_sub(e['vertices'][1], e['vertices'][0]))
            if abs(abs(_dot(direction, axis))-1) > 1.e-7 or abs(_dot(n, axis)) > 1.e-7:
                return None
            for p in e['vertices']:
                d = _sub(p, center)
                radial = _sub(d, [v*_dot(d, axis) for v in axis])
                if (abs(math.hypot(*radial)-radius) > TOL or abs(_dot(_sub(p, other['point']), n)) > TOL
                        or _dot(_unit(radial), n)*sense < 1.-1.e-7):
                    return None
            planes.append(dict(face_tag=other['tag'], edge_tag=tag, normal=n, endpoints=e['vertices']))
        else:
            cap = _arc_valid(e, center, axis, radius)
            if cap is None:
                return None
            cap['edge_tag'] = tag
            caps.append(cap)
    if len(planes) != 2 or len(caps) != 2 or planes[0]['face_tag'] == planes[1]['face_tag']:
        return None
    if abs(caps[0]['sweep_degrees']-caps[1]['sweep_degrees']) > 1.e-5:
        return None
    if abs(_dot(_sub(caps[1]['center'], caps[0]['center']), axis)) <= TOL:
        return None
    for cap in caps:
        for p in cap['endpoints']:
            if sum(any(math.dist(p, q) <= TOL for q in plane['endpoints']) for plane in planes) != 1:
                return None
    for plane in planes:
        for p in plane['endpoints']:
            if sum(any(math.dist(p, q) <= TOL for q in cap['endpoints']) for cap in caps) != 1:
                return None
    separation = math.degrees(math.acos(max(-1., min(1., _dot(planes[0]['normal'], planes[1]['normal'])))))
    if abs(separation-caps[0]['sweep_degrees']) > 1.e-5:
        return None
    horizontal = sum(recognition._horizontal(faces[p['face_tag']]) for p in planes)
    vertical = sum(abs(p['normal'][2]) < 1.e-7 for p in planes)
    role = ('floor_wall_fillet' if horizontal == 1 and vertical == 1 and abs(axis[2]) < 1.e-7
            else 'vertical_corner_fillet' if vertical == 2 and abs(axis[2]) > 1.-1.e-7
            else 'cylindrical_tangent_transition')
    return dict(face_tag=face['tag'], kind=role, status='proven_analytic_transition',
                radius_mm=radius, axis=axis, turn_degrees=separation,
                convexity='concave' if sense == -1 else 'convex',
                support_planes=planes, cap_arcs=caps,
                tangency_scope='entire_analytic_generator_edges',
                design_history_fillet_proven=False, executable=False,
                stable_key=recognition.geometry_signature(a, [face['tag']] + [p['face_tag'] for p in planes])['sha256'])


def _surface_evidence_signature(a, tags, normal_metrics, curvature_metrics):
    """Tag/UV-independent observed geometry key, never whole-surface identity.

    The original representation signature is intentionally retained separately.
    Interior curvature/qualified normal changes must not disappear merely
    because the boundary and bounding box stayed the same.
    """
    normals, curvatures, failures = [], [], []
    for metrics in normal_metrics:
        for s in metrics['samples']:
            p = s.get('point')
            if s.get('trimmed_membership_verified') and recognition._vector(p):
                normals.append(dict(point=_q(p), normal=[int(round(x/1.e-8)) for x in s['normal']]))
    for metrics in curvature_metrics:
        for s in metrics['samples']:
            curvatures.append(dict(point=_q(s['point']), normal=[int(round(x/1.e-8)) for x in s['normal']],
                                   principal=[int(round(x/1.e-8)) for x in s['principal_curvatures_per_mm']]))
        failures.extend(d['reason'] for d in metrics['diagnostics'])
    base = recognition.geometry_signature(a, tags)
    return dict(sha256=_hash(dict(boundary_descriptor=base['sha256'],
        normals=sorted(normals, key=_hash), curvatures=sorted(curvatures, key=_hash), failures=sorted(failures))),
        descriptor_scope='boundary_and_qualified_local_surface_samples',
        point_quantum_mm=TOL, normal_quantum=1.e-8, curvature_quantum_per_mm=1.e-8,
        qualified_normal_sample_count=len(normals), qualified_curvature_sample_count=len(curvatures),
        whole_surface_geometry_equivalence_proven=False, usable_as_native_binding=False)


def _surfaces(a, faces, edges):
    transitions, unresolved = [], []
    for f in sorted(faces.values(), key=lambda x: x['tag']):
        if f['uf_type'] == 16:
            proof = _cylinder_transition(a, f, faces, edges)
            if proof:
                transitions.append(proof)
            else:
                unresolved.append(dict(face_tag=f['tag'], kind='cylinder_role_unknown',
                    diagnostic='tangent_two_plane_four_edge_transition_not_proven'))
    regions = []
    for component in recognition.surface_components(a):
        row = copy.deepcopy(component)
        types = sorted({faces[t]['uf_type'] for t in component['face_tags']})
        remaining = set(component['face_tags'])
        patches, memberships = [], {}
        while remaining:
            seed = min(remaining)
            kind = faces[seed]['uf_type']
            seen, pending = set(), [seed]
            while pending:
                tag = pending.pop()
                if tag in seen:
                    continue
                seen.add(tag)
                for link in component['adjacency']:
                    if tag in link['face_tags']:
                        pending.extend(t for t in link['face_tags'] if t not in seen and faces[t]['uf_type'] == kind)
            remaining -= seen
            signature = recognition.geometry_signature(a, sorted(seen))
            patch_key = signature['sha256']
            normal_metrics = [recognition.face_normal_metrics(faces[t]) for t in sorted(seen)]
            curvature_metrics = [differential_metrics(faces[t], a['part_tag'], a['body_tag']) for t in sorted(seen)]
            memberships.update({t: patch_key for t in seen})
            patches.append(dict(stable_key=patch_key, signature=signature, face_tags=sorted(seen),
                representation=_SURFACE_TYPES.get(kind, 'unknown'), uf_type=kind,
                normal_metrics=normal_metrics, differential_metrics=curvature_metrics,
                evidence_signature=_surface_evidence_signature(a, sorted(seen), normal_metrics, curvature_metrics),
                continuity_inside_patch_proven=False, freeform_shape_class='unknown',
                scope='connected_same_native_surface_representation', executable=False))
        junctions = [dict(edge_tag=link['edge_tag'], face_tags=link['face_tags'],
                         patch_keys=[memberships[t] for t in link['face_tags']],
                         relation='native_topological_contact', tangent_continuity='unknown')
                     for link in component['adjacency'] if len({memberships[t] for t in link['face_tags']}) > 1]
        row.update(surface_types=[dict(uf_type=t, analytic_type=_SURFACE_TYPES.get(t, 'unknown')) for t in types],
                   kind='parametric_surface_region' if types == [43] else 'mixed_or_analytic_surface_region',
                   representation_patches=patches, patch_junctions=junctions,
                   differential_metrics=[differential_metrics(faces[t], a['part_tag'], a['body_tag']) for t in component['face_tags']],
                   classification_scope='native_surface_representation_and_reciprocal_connectivity',
                   freeform_shape_class='unknown', smooth_across_edges_proven=False,
                   whole_face_extrema_proven=False, original_segmentation_equivalent=False, executable=False)
        regions.append(row)
    return dict(analytic_transitions=transitions, connected_regions=regions, unresolved_cylinders=unresolved,
                type_evidence='NX2412 UGOPEN/uf_modl_types.h UF_MODL_*_FACE; type43=PARAMETRIC, not proof of freeform curvature')


def decompose(analysis, graph=None):
    """Return pure evidence tied to current analysis + current module hashes.

    Optional graph must exactly equal current recognize_extended output (an
    existing decomposition extension is ignored and recomputed). No NX calls.
    """
    graph = _fresh(analysis, graph)
    faces, edges = _model(analysis)
    regions = copy.deepcopy(graph['extensions']['horizontal_regions'])
    for region in regions:
        region['boundary'] = analyze_boundary(analysis, region['seed_face_tags'][0])
    relations = _level_relations(analysis, regions, faces, edges)
    return dict(version=VERSION, scope=_scope(analysis, graph),
                planar_regions=[_floor(analysis, r, faces, edges) for r in regions],
                analytic_floor_domains=[_analytic_domain(analysis, r, faces, edges) for r in regions],
                level_relations=relations, level_hierarchy=_hierarchy(relations),
                surface_regions=_surfaces(analysis, faces, edges),
                bore_graph=_bore_graph(analysis, faces, edges),
                executable=False, native_verified=False, whole_part_complete=False,
                original_algorithm_equivalent=False,
                unknown=['unique feature history / volumetric overlap ownership',
                         'nonorthogonal or curved compound-floor decomposition',
                         'general variable-radius/filleted nested level connectors',
                         'arbitrary freeform smoothness / whole-face slope extrema',
                         'original PK enum semantics / visibility / strategy priorities'])


def augment(analysis, graph=None):
    """Preserve the existing graph; add only extensions.decomposition."""
    result = _fresh(analysis, graph)
    result['extensions']['decomposition'] = decompose(analysis, result)
    return result


def assert_current(result, analysis, graph=None):
    """Reject stale or edited result/scope; return newly recomputed evidence."""
    fresh = decompose(analysis, graph)
    if _hash(result) != _hash(fresh):
        raise ValueError('Feature decomposition differs from fresh snapshot/source/evidence')
    return fresh


def _comparison_inventory(result):
    records, unqualified = [], []
    def add(category, row, key, tags, semantic):
        item = dict(category=category, feature_id=row.get('feature_id'), face_tags=sorted(tags),
                    descriptor=key, semantic=semantic)
        if key is None:
            unqualified.append(item)
        else:
            item['comparison_key'] = _hash(dict(category=category, descriptor=key, semantic=semantic))
            records.append(item)
    for row in result['analytic_floor_domains']:
        add('analytic_floor', row, row.get('stable_key'), row['seed_face_tags'],
            dict(kind=row.get('kind'), depth_mm=_q(row['depth_mm']) if row.get('depth_mm') is not None else None))
    for row in result['planar_regions']:
        for child in row['constituents']:
            add('virtual_floor_child', row, child['stable_key'], child['seed_face_tags'], dict(kind=child['kind']))
    for row in result['bore_graph']['components']:
        add('bore_component', row, row['stable_key'], row['face_tags'],
            dict(kind=row['kind'], termination=row['termination']))
    for row in result['surface_regions']['analytic_transitions']:
        add('analytic_fillet', row, row['stable_key'], [row['face_tag']], dict(kind=row['kind']))
    for region in result['surface_regions']['connected_regions']:
        for row in region['representation_patches']:
            add('surface_patch', row, row['evidence_signature']['sha256'], row['face_tags'],
                dict(representation=row['representation'], whole_surface_geometry_equivalence_proven=False))
    return records, unqualified


def _compare_inventory(before, after):
    maps = []
    for records in (before, after):
        grouped = {}
        for record in records:
            grouped.setdefault(record['comparison_key'], []).append(record)
        maps.append(grouped)
    matched, removed, added, ambiguous = [], [], [], []
    for key in sorted(set(maps[0]) | set(maps[1])):
        old, new = maps[0].get(key, []), maps[1].get(key, [])
        if len(old) > 1 or len(new) > 1:
            ambiguous.append(dict(comparison_key=key, before=old, after=new,
                                  reason='duplicate_descriptor_no_unique_correspondence'))
        elif old and new:
            matched.append(dict(before=old[0], after=new[0], relation='same_quantized_descriptor',
                                native_tags_changed=old[0]['face_tags'] != new[0]['face_tags']))
        else:
            removed.extend(old)
            added.extend(new)
    return dict(matched=matched, before_unmatched=removed, after_unmatched=added, ambiguous=ambiguous)


def compare_captures(before_analysis, after_analysis):
    """Diagnostic re-identification across resize/retag/reopen snapshots.

    Recompute both with current code. Match ONLY unique equal descriptors, never
    names, old tags, nearest centres or bounding-box overlap. Unmatched old/new
    descriptors are not automatically assigned to each other. Even matches do
    not authorize native binding reuse or prove whole-surface equality.
    """
    before, after = decompose(before_analysis), decompose(after_analysis)
    old, old_unknown = _comparison_inventory(before)
    new, new_unknown = _comparison_inventory(after)
    result = _compare_inventory(old, new)
    result.update(version=VERSION, before_scope=before['scope'], after_scope=after['scope'],
        before_unqualified=old_unknown, after_unqualified=new_unknown,
        snapshots_identical=before['scope']['analysis_sha256'] == after['scope']['analysis_sha256'],
        native_binding_reuse_allowed=False, whole_geometry_equivalence_proven=False,
        correspondence_scope='unique_equal_quantized_descriptors_only',
        edit_history_inferred=False, native_freshness_verified=False)
    return result
