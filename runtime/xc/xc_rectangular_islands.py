"""Strict rectangular-island candidate; no NX imports or connection at import.

Parent integration (not installed here):
  proof = plan(region, fresh_analysis)  # or prove(analysis, floor_face_tag)
  spec['rectangular_islands'] = proof
  # Use channel_diameter_bound_mm for the actual tool/stock/tolerance gate.
  # After core's fresh face-boundary reset, before saving boundary intents:
  verify(builder, spec, face, nx, uf, core, configure=True)
  # Repeat configure=False on the committed builder and final readback.

Proof uses actual reciprocal edges/planes/cap, never bbox-derived shape, graph
family or graph depth. Runtime mutation is limited to exact Part inner loops
Inside->Outside, after Blank inner Outside / both outer Inside are proved.
Parent owns Commit/whole Undo, tool binding, gouge and coverage qualification.
This does not establish why nested01 PLANAR_A007 failed to generate.
"""
import copy
import hashlib
import json
import math
from pathlib import Path

VERSION = '0.1.0-offline-candidate'
SCHEMA = 'xc.rectangular_islands.v1'
TOL = 1.e-6  # mm; fixed proof tolerance, not an editable CAM tolerance.
NORMAL_TOL = 1.e-7
REPLAY_TOL = 1.e-7
_MODULE_SHA = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Unsupported(ValueError):
    pass


def _require(condition, message):
    if not condition:
        raise Unsupported(message)


def _module_current():
    _require(hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == _MODULE_SHA,
             'Rectangular-island source changed; reload and replan')


def _number(value):
    _require(type(value) in (int, float) and math.isfinite(value), 'Finite numeric geometry required')
    return float(value)


def _vector(value, size=3):
    _require(isinstance(value, (list, tuple)) and len(value) == size, 'Invalid geometry vector')
    return [_number(v) for v in value]


def _tag(value):
    _require(type(value) is int and value > 0, 'Positive exact native tag required')
    return value


def _tags(values):
    _require(isinstance(values, (list, tuple)) and len(values) > 0, 'Nonempty native tag list required')
    result = [_tag(t) for t in values]
    _require(len(set(result)) == len(result), 'Duplicate native topology tag')
    return result


def _sub(a, b):
    return [x-y for x, y in zip(a, b)]


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def _unit(value):
    v = _vector(value)
    length = math.sqrt(_dot(v, v))
    _require(length > NORMAL_TOL, 'Degenerate normal')
    return [x/length for x in v]


def _near(a, b, tolerance=TOL):
    return math.dist(a, b) <= tolerance


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


class _Topology:
    def __init__(self, analysis):
        _require(analysis.get('units') == 'mm' and analysis.get('geometry_supported') is True,
                 'Current supported metric body analysis required')
        self.part, self.body = _tag(analysis['part_tag']), _tag(analysis['body_tag'])
        self.faces, self.edges, self.incidence = {}, {}, {}
        self.used_faces, self.used_edges = set(), set()
        for kind, target in (('faces', self.faces), ('edges', self.edges)):
            for record in analysis[kind]:
                tag = _tag(record['tag'])
                _require(tag not in target, 'Duplicate ' + kind + ' identity')
                for key, expected in (('part_tag', self.part), ('owner_part_tag', self.part), ('body_tag', self.body)):
                    if key in record:
                        _require(record[key] == expected and type(record[key]) is int, 'Analysis owner/body mismatch')
                target[tag] = record
        for tag, face in self.faces.items():
            for eid in _tags(face['edge_tags']):
                self.incidence.setdefault(eid, set()).add(tag)

    def face(self, tag, plane=False):
        _require(tag in self.faces, 'Missing adjacent face')
        self.used_faces.add(tag)
        face = self.faces[tag]
        if plane:
            _require(face['uf_type'] == 22, 'Actual planar face required')
            normal = _unit(face['normal'])
            point = _vector(face['point'])
            bounds = _vector(face['bounds'], 6)
            _require(abs(abs(_dot(_unit(face['direction']), normal))-1.) <= NORMAL_TOL,
                     'Plane direction and actual face normal disagree')
            vertices = []
            for eid in _tags(face['edge_tags']):
                edge = self.edge(eid)
                for v in edge['vertices']:
                    _require(abs(_dot(_sub(v, point), normal)) <= TOL, 'Edge not on actual plane')
                    vertices.append(v)
            exact_bounds = [min(p[i] for p in vertices) for i in range(3)]+[max(p[i] for p in vertices) for i in range(3)]
            _require(all(abs(a-b) <= TOL for a, b in zip(bounds, exact_bounds)),
                     'Actual planar trim and face bounds disagree')
        return face

    def edge(self, tag):
        _require(tag in self.edges, 'Missing actual edge')
        self.used_edges.add(tag)
        edge = self.edges[tag]
        _require(type(edge.get('body_tag')) is int and edge['body_tag'] == self.body, 'Edge body mismatch')
        _require(edge.get('linear') is True and edge.get('circular') is False,
                 'Four actual straight edges required; no chord approximation')
        vertices = edge['vertices']
        _require(isinstance(vertices, (list, tuple)) and len(vertices) == 2, 'Two edge vertices required')
        a, b = (_vector(v) for v in vertices)
        _require(math.dist(a, b) > TOL, 'Degenerate actual edge')
        neighbors = _tags(edge['face_tags'])
        _require(len(neighbors) == 2 and set(neighbors) == self.incidence.get(tag),
                 'Edge/face adjacency must be exactly reciprocal and manifold')
        _require(all(t in self.faces for t in neighbors), 'Missing reciprocal face')
        return edge

    def other(self, eid, face):
        adjacent = self.edge(eid)['face_tags']
        _require(face in adjacent, 'Edge is not adjacent to selected face')
        result = next(t for t in adjacent if t != face)
        self.face(result)
        return result

    def snapshot(self):
        # Capture geometric evidence only; color/attributes/UV parametrization
        # are not used to prove an island. Parent retains its global fresh gate.
        faces = []
        for tag in sorted(self.used_faces):
            f = self.faces[tag]
            faces.append(dict(tag=tag, uf_type=f['uf_type'], point=_vector(f['point']),
                              normal=_unit(f['normal']), direction=_unit(f['direction']),
                              bounds=_vector(f['bounds'], 6), edge_tags=sorted(_tags(f['edge_tags']))))
        edges = []
        for tag in sorted(self.used_edges):
            e = self.edges[tag]
            edges.append(dict(tag=tag, vertices=sorted([_vector(v) for v in e['vertices']]),
                              body_tag=e['body_tag'], face_tags=sorted(e['face_tags']), linear=True))
        return dict(faces=faces, edges=edges)


def _cycles(tags, topology):
    """Find actual disjoint cycles from endpoint incidence, not sorted bbox points."""
    points, pairs, incident = [], {}, {}
    for eid in _tags(tags):
        edge = topology.edge(eid)
        ids = []
        for p in edge['vertices']:
            p = _vector(p)
            found = [i for i, q in enumerate(points) if _near(p, q)]
            _require(len(found) <= 1, 'Ambiguous near-coincident boundary vertex')
            if not found:
                points.append(p)
            ids.append(found[0] if found else len(points)-1)
        a, b = ids
        _require(a != b and tuple(sorted(ids)) not in pairs, 'Duplicate/degenerate boundary segment')
        pairs[tuple(sorted(ids))] = eid
        incident.setdefault(a, []).append(b); incident.setdefault(b, []).append(a)
    _require(all(len(v) == 2 for v in incident.values()), 'Boundary is not disjoint closed degree-two chains')
    unused, loops = set(incident), []
    while unused:
        start = min(unused, key=lambda n: tuple(points[n]))
        order, previous, current = [], None, start
        while current not in order:
            _require(current in unused, 'Boundary cycles share a vertex')
            order.append(current)
            candidates = [n for n in incident[current] if n != previous]
            next_vertex = min(candidates, key=lambda n: tuple(points[n]))
            previous, current = current, next_vertex
        _require(current == start and len(order) == 4, 'Every boundary loop must have exactly four real edges')
        unused -= set(order)
        pts = [points[i] for i in order]
        area = sum(pts[i][0]*pts[(i+1)%4][1]-pts[(i+1)%4][0]*pts[i][1] for i in range(4))/2
        _require(abs(area) > TOL*TOL, 'Degenerate XY boundary')
        if area < 0:
            order = [order[0], *reversed(order[1:])]
        vertices = [points[i] for i in order]
        edges = [pairs[tuple(sorted((order[i], order[(i+1)%4])))] for i in range(4)]
        loops.append(dict(vertices=vertices, edge_tags=edges, area_mm2=abs(area)))
    return loops


def _rectangle(loop, z):
    pts = loop['vertices']
    _require(all(abs(p[2]-z) <= TOL for p in pts), 'Loop not at selected floor Z')
    vectors = [_sub(pts[(i+1)%4], pts[i]) for i in range(4)]
    lengths = [math.sqrt(_dot(v, v)) for v in vectors]
    units = [[x/length for x in v] for v, length in zip(vectors, lengths)]
    for i in range(4):
        a, b = units[i], units[(i+1)%4]
        _require(abs(_dot(a, b)) <= NORMAL_TOL and a[0]*b[1]-a[1]*b[0] > 1-NORMAL_TOL,
                 'Actual loop is not a convex right-angle rectangle')
        _require(abs(lengths[i]-lengths[(i+2)%4]) <= TOL, 'Opposite rectangle sides disagree')
    return dict(loop, width_mm=min(lengths), length_mm=max(lengths))


def _inside(point, polygon):
    return all((b[0]-a[0])*(point[1]-a[1])-(b[1]-a[1])*(point[0]-a[0]) >
               TOL*math.dist(a[:2], b[:2]) for a, b in zip(polygon, polygon[1:]+polygon[:1]))


def _separate(a, b):
    # Separating-axis test includes edge crossing, touching and inner nesting.
    for polygon in (a, b):
        for p, q in zip(polygon, polygon[1:]+polygon[:1]):
            length = math.dist(p[:2], q[:2]); n = [(q[1]-p[1])/length, (p[0]-q[0])/length]
            aa, bb = [_dot(v[:2], n) for v in a], [_dot(v[:2], n) for v in b]
            if max(aa) < min(bb)-TOL or max(bb) < min(aa)-TOL:
                return True
    return False


def _point_segment(p, a, b):
    delta = _sub(b[:2], a[:2]); rel = _sub(p[:2], a[:2])
    t = max(0., min(1., _dot(rel, delta)/_dot(delta, delta)))
    return math.dist(p[:2], [a[i]+t*delta[i] for i in range(2)])


def _gap(a, b):
    return min(_point_segment(p, q, r) for left, right in ((a, b), (b, a))
               for p in left for q, r in zip(right, right[1:]+right[:1]))


def _quad_side(t, floor_tag, eid, a, b, outward):
    tag = t.other(eid, floor_tag)
    face = t.face(tag, plane=True)
    _require(len(face['edge_tags']) == 4, 'Island side must have one complete four-edge trim')
    _require(_near(_unit(face['normal']), outward, NORMAL_TOL), 'Island side normal is not outward')
    z = a[2]
    edges = [t.edge(e) for e in face['edge_tags']]
    vertices = [v for e in edges for v in e['vertices']]
    above = [v[2] for v in vertices if v[2] > z+TOL]
    _require(above, 'Island must rise above the selected floor')
    top = above[0]
    _require(all(abs(v-top) <= TOL for v in above), 'Island side has a nonuniform top')
    expected = [a, b, [b[0], b[1], top], [a[0], a[1], top]]
    expected_pairs = {tuple(sorted((i, (i+1)%4))) for i in range(4)}
    observed, top_edges, vertical_edges = set(), [], []
    for edge in edges:
        ids = []
        for point in edge['vertices']:
            matches = [i for i, p in enumerate(expected) if _near(point, p)]
            _require(len(matches) == 1, 'Side trim is not the full floor-to-top vertical quad')
            ids.append(matches[0])
        pair = tuple(sorted(ids))
        _require(pair in expected_pairs and pair not in observed, 'Side quad missing/duplicate/diagonal edge')
        observed.add(pair)
        if pair == (2, 3):
            top_edges.append(edge['tag'])
        elif pair in ((0, 3), (1, 2)):
            vertical_edges.append(edge['tag'])
    _require(observed == expected_pairs and len(top_edges) == 1, 'Incomplete island side quad')
    return dict(side_face_tag=tag, bottom_edge_tag=eid, top_edge_tag=top_edges[0],
                vertical_edge_tags=sorted(vertical_edges), top_z_mm=top)


def prove(analysis, floor_face_tag):
    """Raise Unsupported on any missing proof; ignore graph family/depth fields."""
    _module_current()
    t = _Topology(analysis)
    floor_tag = _tag(floor_face_tag)
    floor = t.face(floor_tag, plane=True)
    _require(_near(_unit(floor['normal']), [0., 0., 1.], NORMAL_TOL), 'Floor must be actual +Z plane')
    z = _number(floor['point'][2])
    loops = [_rectangle(loop, z) for loop in _cycles(floor['edge_tags'], t)]
    _require(len(loops) >= 2, 'At least one actual inner rectangle required')
    loops.sort(key=lambda loop: (-loop['area_mm2'], tuple(sorted(loop['edge_tags']))))
    outer, inner = loops[0], loops[1:]
    _require(all(_inside(p, outer['vertices']) for loop in inner for p in loop['vertices']),
             'All inner loops must be strictly inside the actual outer rectangle')
    for i, loop in enumerate(inner):
        for other in inner[i+1:]:
            _require(_separate(loop['vertices'], other['vertices']), 'Islands intersect/touch or have nesting depth >1')
    for eid in outer['edge_tags']:
        t.other(eid, floor_tag)  # Complete reciprocal external-rim adjacency.
    islands = []
    for loop in inner:
        points = loop['vertices']; sides = []
        for i, eid in enumerate(loop['edge_tags']):
            a, b = points[i], points[(i+1)%4]
            length = math.dist(a, b)
            outward = [(b[1]-a[1])/length, (a[0]-b[0])/length, 0.]
            sides.append(_quad_side(t, floor_tag, eid, a, b, outward))
        side_tags = [s['side_face_tag'] for s in sides]
        _require(len(set(side_tags)) == 4, 'Four distinct island side faces required')
        top = sides[0]['top_z_mm']
        _require(all(abs(s['top_z_mm']-top) <= TOL for s in sides), 'Four sides do not reach a common top')
        top_tags = [s['top_edge_tag'] for s in sides]
        caps = [t.other(s['top_edge_tag'], s['side_face_tag']) for s in sides]
        _require(len(set(caps)) == 1 and caps[0] not in side_tags+[floor_tag], 'Island lacks a single actual top cap')
        cap = t.face(caps[0], plane=True)
        _require(_near(_unit(cap['normal']), [0., 0., 1.], NORMAL_TOL), 'Island top cap must face +Z')
        _require(set(cap['edge_tags']) == set(top_tags) and len(top_tags) == len(set(top_tags)) == 4,
                 'Top cap must be exactly the four shared top edges, without extra trim')
        cap_loops = _cycles(cap['edge_tags'], t)
        _require(len(cap_loops) == 1, 'Top cap must have one closed loop')
        _rectangle(cap_loops[0], top)
        _require(all(any(_near(p, [q[0], q[1], top]) for q in points) for p in cap_loops[0]['vertices']),
                 'Top cap is not the vertical projection of the inner floor rim')
        vertical = {}
        for side in sides:
            for eid in side['vertical_edge_tags']:
                vertical.setdefault(eid, []).append(side['side_face_tag'])
        _require(len(vertical) == 4 and all(len(v) == 2 for v in vertical.values()), 'Missing shared vertical corner edges')
        for eid, adjacent in vertical.items():
            _require(set(t.edge(eid)['face_tags']) == set(adjacent), 'Vertical corner is not shared by the two side quads')
        islands.append(dict(bottom_edge_tags=sorted(loop['edge_tags']), top_edge_tags=sorted(top_tags),
            side_face_tags=sorted(side_tags), cap_face_tag=caps[0], vertical_edge_tags=sorted(vertical),
            polygon_xyz=points, width_mm=loop['width_mm'], length_mm=loop['length_mm'],
            floor_z_mm=z, top_z_mm=top, height_mm=top-z, sides=sides))
    _require(len({v for island in islands for v in island['side_face_tags']+[island['cap_face_tag']]}) == 5*len(islands),
             'Islands share a side or cap')
    gaps = [dict(kind='island_to_outer', island=i, gap_mm=_gap(p['polygon_xyz'], outer['vertices']))
            for i, p in enumerate(islands)]
    for i, p in enumerate(islands):
        for j, q in enumerate(islands[i+1:], i+1):
            gaps.append(dict(kind='island_to_island', islands=[i, j], gap_mm=_gap(p['polygon_xyz'], q['polygon_xyz'])))
    bound = min(g['gap_mm'] for g in gaps)
    _require(bound > TOL, 'No positive actual island passage gap')
    proof = dict(schema=SCHEMA, version=VERSION, source_sha256=_MODULE_SHA,
        part_tag=t.part, body_tag=t.body, floor_face_tag=floor_tag, floor_z_mm=z,
        all_floor_edge_tags=sorted(floor['edge_tags']), outer_edge_tags=sorted(outer['edge_tags']),
        outer_polygon_xyz=outer['vertices'], islands=islands, gaps=gaps,
        channel_diameter_bound_mm=bound, geometry=t.snapshot(),
        policy='minimum exact rectangle-segment XY gap; cutter projection upper bound only',
        nesting_depth=1, native_verified=False, holder_accessibility_verified=False,
        path_coverage_verified=False, failure_cause_verified=False)
    proof['proof_id'] = _hash(proof)
    return proof


def plan(region, analysis, core=None):
    """Compatibility wrapper; malformed/unproved candidates raise, never repair.

    No independent_kind/depth requirement: a legitimate nested bottom has
    nonuniform outer/island heights and therefore graph depth_mm=None.
    """
    tags = region.get('seed_face_tags')
    _require(isinstance(tags, list) and len(tags) == 1, 'Exactly one real seed floor required')
    return prove(analysis, tags[0])


def _check_proof(proof):
    _module_current()
    _require(type(proof) is dict and proof.get('schema') == SCHEMA, 'Invalid rectangular-island proof')
    saved = copy.deepcopy(proof); identity = saved.pop('proof_id', None)
    _require(identity == _hash(saved) and proof['source_sha256'] == _MODULE_SHA,
             'Rectangular-island proof/source changed; replan')


def _same(a, b):
    if isinstance(a, dict):
        return isinstance(b, dict) and set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if type(a) is float:
        return type(b) in (int, float) and math.isfinite(b) and abs(a-b) <= REPLAY_TOL
    return type(a) is type(b) and a == b


def assert_current(proof, analysis):
    _check_proof(proof)
    fresh = prove(analysis, proof['floor_face_tag'])
    expected, actual = copy.deepcopy(proof), copy.deepcopy(fresh)
    expected.pop('proof_id'); actual.pop('proof_id')
    _require(_same(expected, actual), 'Fresh rectangular-island topology/geometry differs from plan')
    return fresh


def assert_diameter(proof, diameter_mm, margin_mm=0.):
    """Explicit diameter + two radial margins must fit the proven passage bound."""
    _check_proof(proof)
    d, margin = _number(diameter_mm), _number(margin_mm)
    _require(d > 0 and margin >= 0 and d+2*margin <= proof['channel_diameter_bound_mm']+REPLAY_TOL,
             'Tool diameter/margin exceeds actual rectangular-island passage')
    return dict(diameter_mm=d, radial_margin_mm=margin, bound_mm=proof['channel_diameter_bound_mm'])


def _native_analysis(face, nx, uf):
    """Fresh native body inventory; handles are supplied by the parent's lease."""
    _require(uf is not None, 'Fresh UF geometry is required')
    body, part = face.GetBody(), face.OwningPart
    _require(part.PartUnits == nx.BasePart.Units.Millimeters, 'Actual work part must be metric')
    _require(int(body.OwningPart.Tag) == int(part.Tag) and body.IsSolidBody, 'Actual owned solid body required')
    faces, edges = [], []
    def owned(obj):
        _require(int(obj.OwningPart.Tag) == int(part.Tag), 'Native object belongs to another part')
    for f in body.GetFaces():
        owned(f)
        _require(int(f.GetBody().Tag) == int(body.Tag), 'Native face belongs to another body')
        typ, point, direction, bounds, radius, radius2, sense = uf.Modeling.AskFaceData(f.Tag)
        uv = _vector(list(uf.Modeling.AskFaceUvMinmax(f.Tag)), 4)
        normal = list(uf.Modeling.AskFaceProps(f.Tag, [(uv[0]+uv[1])/2, (uv[2]+uv[3])/2])[5])
        faces.append(dict(tag=int(f.Tag), uf_type=int(typ), point=list(point), direction=list(direction),
            bounds=list(bounds), normal=normal, edge_tags=[int(e.Tag) for e in f.GetEdges()],
            part_tag=int(part.Tag), body_tag=int(body.Tag)))
    for e in body.GetEdges():
        owned(e)
        adjacent = list(e.GetFaces())
        for f in adjacent:
            owned(f)
            _require(int(f.GetBody().Tag) == int(body.Tag), 'Native edge has a foreign adjacent body')
        vertices = [[float(p.X), float(p.Y), float(p.Z)] for p in e.GetVertices()]
        edges.append(dict(tag=int(e.Tag), linear=e.SolidEdgeType == nx.Edge.EdgeType.Linear,
            circular=e.SolidEdgeType == nx.Edge.EdgeType.Circular, vertices=vertices,
            face_tags=[int(f.Tag) for f in adjacent], part_tag=int(part.Tag), body_tag=int(body.Tag)))
    return dict(part_tag=int(part.Tag), body_tag=int(body.Tag), units='mm', geometry_supported=True,
                faces=faces, edges=edges)


def _boundary_sets(b, spec, cam, core, proof, require_outside):
    expected = [tuple(proof['outer_edge_tags'])]+[tuple(p['bottom_edge_tags']) for p in proof['islands']]
    inside, outside = cam.BoundarySet.ToolSideTypes.InsideOrLeft, cam.BoundarySet.ToolSideTypes.OutsideOrRight
    groups = {}
    for field in ('PartBoundary', 'BlankBoundary'):
        boundary = getattr(b, field)
        # Existing core checks real owner/member tags, closed loops, contact,
        # exact zero offset/stock and the operation's explicit tolerances.
        core._floor_boundary_readback(boundary, spec, cam, capture=True)
        rows = [v for v in boundary.BoundaryList.GetContents() if v is not None]
        mapping = {}
        for row in rows:
            members = list(row.BoundaryMemberList.GetContents())
            _require(all(m is not None and m.Geometry is not None for m in members), 'Missing actual boundary member')
            ids = [int(m.Geometry.Tag) for m in members]
            key = tuple(sorted(ids))
            _require(len(ids) == 4 and len(set(ids)) == 4 and key not in mapping,
                     'Boundary loop has duplicate or incomplete real members')
            mapping[key] = row
        _require(len(rows) == len(expected) and set(mapping) == set(expected),
                 'Part/Blank must each match every complete proof loop exactly')
        _require(mapping[expected[0]].ToolSide == inside, 'Outer loop must remain Inside in Part and Blank')
        for key in expected[1:]:
            side = mapping[key].ToolSide
            _require(side in (inside, outside), 'Unknown inner boundary side')
            if field == 'BlankBoundary' or require_outside:
                _require(side == outside, field+' inner loop must already be Outside')
        groups[field] = mapping
    return groups


def verify(b, spec, face, nx, uf, core, configure=False):
    """Fresh proof + exact loop preflight; parent commits/rolls back transaction.

    Both boundary sets are validated BEFORE any write. Only Part inner Inside
    changes to Outside; already Outside is idempotent. A failed setter/readback
    raises and requires the parent's whole Undo; no local success is returned.
    """
    proof = spec['rectangular_islands']; _check_proof(proof)
    _require(type(configure) is bool, 'configure must be explicit bool')
    _require(spec.get('kind') == 'floor_finish' and spec.get('subtype') == 'PLANAR_MILL',
             'Rectangular islands are limited to the real PLANAR_MILL floor')
    _require(spec.get('face_tags') == [proof['floor_face_tag']] and int(face.Tag) == proof['floor_face_tag'],
             'Selected floor does not match proof')
    _require(spec.get('floor_owner_part_tag') == proof['part_tag'] == int(face.OwningPart.Tag)
             and spec.get('part_body_tag') == proof['body_tag'] == int(face.GetBody().Tag),
             'Fresh floor/part/body binding changed')
    _require(sorted(spec.get('floor_face_edge_tags', [])) == proof['all_floor_edge_tags'],
             'Spec complete floor edge binding changed')
    operation = b.GetObject(); reset = spec.get('floor_boundary_reset', {})
    _require(operation is not None and int(operation.Tag) == reset.get('operation_tag')
             and int(operation.OwningPart.Tag) == reset.get('owner_part_tag') == proof['part_tag'],
             'Only the transaction-bound reset operation may be normalized')
    fresh = assert_current(proof, _native_analysis(face, nx, uf))
    groups = _boundary_sets(b, spec, nx.CAM, core, fresh, require_outside=not configure)
    outside = nx.CAM.BoundarySet.ToolSideTypes.OutsideOrRight
    changes = []
    for island in fresh['islands']:
        key = tuple(island['bottom_edge_tags']); row = groups['PartBoundary'][key]
        before = row.ToolSide
        if configure and before != outside:
            row.ToolSide = outside
        _require(row.ToolSide == outside, 'Part inner side write/readback did not become Outside')
        changes.append(dict(edge_tags=list(key), part_side_before=str(before), part_side_after=str(row.ToolSide),
            blank_side=str(groups['BlankBoundary'][key].ToolSide), changed=configure and before != outside))
    # Catch native changes during configuration/readback as well as between calls.
    assert_current(proof, _native_analysis(face, nx, uf))
    _boundary_sets(b, spec, nx.CAM, core, fresh, require_outside=True)
    return dict(native_topology_verified=True, proof_id=proof['proof_id'], boundaries=changes,
        operation_tag=int(operation.Tag), floor_face_tag=proof['floor_face_tag'],
        channel_diameter_bound_mm=fresh['channel_diameter_bound_mm'],
        scope='only proven rectangular Part inner-loop sides; Blank and outer sides unchanged',
        path_coverage_verified=False, failure_cause_verified=False)
