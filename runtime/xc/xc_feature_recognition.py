"""Independent analytic +Z feature graph, guided by observed MS seed families.

Only geometry with explicit face/edge adjacency is classified. This does not
reproduce unknown Parasolid enumerators, visibility rays or arbitrary freeform
feature segmentation. No naming/fixture identifiers participate in recognition.
"""
import copy
import hashlib
import json
import math

VERSION='0.1.0'
TOL=1.e-4
EVIDENCE='ev_87e1a68fb200e4f7da30147e3254f4c10610390dd5bce096164ad129015f0092'


def native_edges(body):
    result=[]
    for e in body.GetEdges():
        result.append(dict(tag=int(e.Tag),kind=str(e.SolidEdgeType),
            linear=e.SolidEdgeType==__import__('NXOpen').Edge.EdgeType.Linear,
            circular=e.SolidEdgeType==__import__('NXOpen').Edge.EdgeType.Circular,
            vertices=[[float(p.X),float(p.Y),float(p.Z)] for p in e.GetVertices()],
            face_tags=sorted(int(f.Tag) for f in e.GetFaces()),body_tag=int(body.Tag)))
    return result


def _horizontal(f):
    n=f['normal']
    return f['uf_type']==22 and abs(n[0])<1.e-7 and abs(n[1])<1.e-7 and n[2]>.9999999


def _rectangle(face,edges):
    """Prove one four-line XY rectangle, before using its centre as interior."""
    if len(face['edge_tags'])!=4:return False
    b=face['bounds'];z=face['point'][2]
    corners=[(x,y,z) for x in (b[0],b[3]) for y in (b[1],b[4])]
    pairs=[]
    for tag in face['edge_tags']:
        e=edges.get(tag)
        if not e or not e['linear'] or len(e['vertices'])!=2:return False
        ids=[]
        for v in e['vertices']:
            found=[i for i,p in enumerate(corners) if math.dist(v,p)<TOL]
            if len(found)!=1:return False
            ids.append(found[0])
        if ids[0]==ids[1] or (corners[ids[0]][0]!=corners[ids[1]][0] and corners[ids[0]][1]!=corners[ids[1]][1]):return False
        pairs.append(tuple(sorted(ids)))
    return len(set(pairs))==4 and all(sum(i in p for p in pairs)==2 for i in range(4))


def recognize(analysis):
    a=analysis
    if a.get('units')!='mm' or not a.get('geometry_supported'):
        raise ValueError('Feature recognition needs current supported metric analysis')
    def finite(values):
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):
            raise ValueError('Feature geometry contains invalid numeric data')
    for f in a['faces']:
        finite(f['bounds']+f['point']+f['normal']+f['direction']+[f['radius']])
    for e in a.get('edges',[]):
        for p in e['vertices']:
            if len(p)!=3:raise ValueError('Invalid native edge vertex')
            finite(p)
    for h in a['holes']:
        dimensions=[h['depth']]+[s['diameter'] for s in h['segments']]
        finite(dimensions)
        if not h['segments'] or min(dimensions)<=0:raise ValueError('Invalid native hole dimensions')
    faces={f['tag']:f for f in a['faces']}
    edges={e['tag']:e for e in a.get('edges',[])}
    if len(faces)!=len(a['faces']) or len(edges)!=len(a.get('edges',[])):
        raise ValueError('Ambiguous native geometry identities')
    features=[]
    caps={tag for h in a['holes'] for tag in h['bottom_face_tags']}
    for tag in a['horizontal_face_tags']:
        f=faces[tag]; z=f['point'][2]; b=f['bounds']
        rectangle=_rectangle(f,edges)
        if not _horizontal(f):raise ValueError('Horizontal face list differs from native plane normal')
        rows=[]; unknown=[]; wall=[]; rim=[]; islands=[]
        for eid in f['edge_tags']:
            e=edges.get(eid)
            if (e is None or e.get('body_tag')!=a['body_tag'] or len(e['face_tags'])!=2
                    or tag not in e['face_tags']):
                unknown.append(dict(edge_tag=eid,reason='nonmanifold/missing/native owner disagreement'));continue
            other=faces.get(next(t for t in e['face_tags'] if t!=tag))
            if other is None or eid not in other['edge_tags']:
                unknown.append(dict(edge_tag=eid,reason='reciprocal adjacency missing'));continue
            ob=other['bounds']; above=ob[5]>z+TOL and abs(ob[2]-z)<TOL
            below=ob[2]<z-TOL and abs(ob[5]-z)<TOL
            vertical=(other['uf_type']==22 and abs(other['normal'][2])<1.e-7)
            role=None
            if e['linear'] and vertical:
                if above:role='wall_above';wall.append(other)
                elif below:role='rim_below';rim.append(other)
                elif rectangle and ob[2]<z-TOL and ob[5]>=z:
                    # The outside face of an open pocket can span both above
                    # and below its entry edge. For a proven rectangle the
                    # outward adjacent normal points away from its interior.
                    mid=[sum(v[j] for v in e['vertices'])/2 for j in range(3)]
                    toward=sum(((b[j]+b[j+3])/2-mid[j])*other['normal'][j] for j in (0,1))
                    if toward < -TOL:role='rim_below';rim.append(other)
            elif e['circular'] and other['uf_type']==16 and abs(other['direction'][2])>.9999999:
                if above and other['sense']==1:
                    role='island_above';islands.append(other)
                elif below and other['sense']==1:role='disk_support'
                elif above and other['sense']==-1:role='bore_wall'
                elif below and other['sense']==-1:role='bore_opening'
            row=dict(edge_tag=eid,adjacent_face=other['tag'],role=role,
                     edge_kind=e['kind'],adjacent_bounds=ob)
            rows.append(row)
            if role is None:unknown.append(dict(edge_tag=eid,reason='not qualified linear plane or circular cylinder adjacency'))
        spans=[b[i+3]-b[i] for i in (0,1)]
        family=None;subtype=None;kind='horizontal_region'
        if tag in caps:kind='blind_bore_floor'
        elif len(rows)==1 and rows[0]['role']=='disk_support':kind='circular_boss_top';family=11;subtype=0
        elif islands:kind='platform_with_islands'
        elif not unknown and rows and all(x['role'] in ('wall_above','rim_below') for x in rows):
            family=12+int(bool(rim)) if wall else 11
            kind={11:'boss_or_top_plane',12:'closed_pocket',13:'open_pocket'}[family]
            if family==12:subtype=0
            elif family==11:subtype=0
            elif 1<=len(wall)<=3:
                # Independent strict straight-wall counterpart of observed subtype counts.
                lengths=[math.dist(edges[x['edge_tag']]['vertices'][0],edges[x['edge_tag']]['vertices'][1])
                         for x in rows if x['role']=='wall_above']
                if all(length>=2.2 for length in lengths):subtype={1:5,2:4,3:3}[len(wall)]
        widths=[]
        for i,left in enumerate(wall):
            for right in wall[i+1:]:
                if sum(x*y for x,y in zip(left['normal'],right['normal']))<-.9999999:
                    gap=abs(sum((right['point'][j]-left['point'][j])*left['normal'][j] for j in (0,1)))
                    if gap>TOL:widths.append(gap)
        width=min(widths) if widths else min(spans)
        feature=dict(id='F_'+str(tag),kind=kind,family=family,subtype=subtype,
            seed_face_tags=[tag],side_face_tags=sorted({f['tag'] for f in wall+rim+islands}),
            depth_mm=max([x['bounds'][5]-z for x in wall]+[0.]),
            width_mm=width,xy_span_mm=spans,floor_z=z,bounds=copy.deepcopy(b),
            edge_evidence=rows,unresolved=unknown,
            dimension_policy='minimum opposing planar wall distance, else planar XY span; independent bound, not recovered original scalar S',
            classification_source='independent analytic native topology; original family composition reference '+EVIDENCE,
            original_algorithm_equivalent=False,visibility_verified=False)
        feature.update(length_mm=max(spans), color=f.get('color'))
        # Only a four-line planar pocket proves the absence of corner fillets.
        if kind=='closed_pocket' and rectangle and len(wall)==4 and not unknown:
            feature.update(inner_radius_mm=0.,bottom_radius_mm=0.)
        feature['geometry_evidence']=dict(body_tag=a['body_tag'],face_tag=tag,
            edge_tags=list(f['edge_tags']),adapter='independent_analytic_v046')
        features.append(feature)
    for i,h in enumerate(a['holes'],1):
        features.append(dict(id='H_%03d'%i,kind=h['kind']+'_bore',family=None,subtype=None,
            seed_face_tags=list(h['face_tags']),side_face_tags=[],
            depth_mm=h['depth'],width_mm=min(s['diameter'] for s in h['segments']),
            hole_index=i,hole=copy.deepcopy(h),unresolved=[],
            classification_source='fresh complete cylindrical span/sense + shared edges + entry/exit/cap topology',
            original_algorithm_equivalent=False,visibility_verified=False))
    surface_tags=[f['tag'] for f in a['faces'] if f['uf_type'] not in (16,22)]
    for f in a['faces']:
        if f['uf_type']==16 and abs(f['direction'][2])<.9999999:surface_tags.append(f['tag'])
    if surface_tags:
        features.append(dict(id='SURFACES',kind='curved_surface_region',family=None,subtype=None,
            seed_face_tags=sorted(surface_tags),side_face_tags=[],
            depth_mm=a['size'][2],width_mm=min(a['size'][:2]),unresolved=['freeform feature segmentation not reconstructed'],
            classification_source='native analytic type inventory; native Steep/NonSteep splits during CAM',
            original_algorithm_equivalent=False,visibility_verified=False))
    return dict(version=VERSION,features=features,part_tag=a['part_tag'],body_tag=a['body_tag'],
        units='mm',direction=[0.,0.,1.],original_classifier_equivalent=False,
        unsupported_global=['arbitrary undercuts/directions','general freeform feature partition','tool/holder accessibility'])


# Opt-in extensions: the v046 graph above is deliberately unchanged. These
# independent descriptors do not authorize a new original family or CAM route.
EXTENSION_VERSION = '0.2.0'


def _number(value):
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value))


def _vector(value, length=3):
    return isinstance(value, (list, tuple)) and len(value) == length and all(_number(x) for x in value)


def _unit(v):
    if not _vector(v) or math.hypot(*v) < 1.e-12:
        raise ValueError('Invalid geometry direction/normal')
    length = math.hypot(*v)
    return [x / length for x in v]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross2(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def _quantize(value):
    if isinstance(value, (list, tuple)):
        return [_quantize(x) for x in value]
    if isinstance(value, dict):
        return {k: _quantize(v) for k, v in value.items()}
    if _number(value):
        return round(value / TOL)
    return value


def _adjacent(a, f, e, faces):
    if e is None or e.get('body_tag') != a['body_tag']:
        return None, 'missing_edge_or_body_owner'
    tags = e.get('face_tags', [])
    if len(tags) != 2 or len(set(tags)) != 2 or f['tag'] not in tags:
        return None, 'nonmanifold_or_face_owner'
    if e['tag'] not in f['edge_tags']:
        return None, 'missing_reciprocal_adjacency'
    other = faces.get(next(t for t in tags if t != f['tag']))
    if other is None or e['tag'] not in other['edge_tags']:
        return None, 'missing_reciprocal_adjacency'
    return other, None


def _segment(e, other, z):
    """Read an analytic XY edge; never turn endpoint chords into circular arcs.

    Optional arc_geometry uses center/radius/axis/sweep_radians. The signed
    sweep follows the right hand rule about axis, from vertices[0] to [1].
    Without this descriptor only a closed full-circle edge on a complete
    axial cylinder can supply a circle; partial sweeps remain unknown.
    """
    vs = e.get('vertices', [])
    if len(vs) != 2 or any(not _vector(p) or abs(p[2] - z) > TOL for p in vs):
        return None, 'edge_endpoints_not_in_seed_plane'
    p, q = [list(v[:2]) for v in vs]
    if bool(e.get('linear')) == bool(e.get('circular')):
        return None, 'unsupported_or_conflicting_curve_type'
    if e.get('linear'):
        if math.dist(p, q) <= TOL:
            return None, 'zero_length_line'
        return dict(edge_tag=e['tag'], kind='line', start=p, end=q), None
    arc = e.get('arc_geometry')
    source = 'explicit_arc_geometry'
    if arc is None:
        uv = other.get('uv_bounds', [])
        axis = other.get('direction', [])
        if (math.dist(p, q) > TOL or other['uf_type'] != 16 or not _vector(axis)
                or abs(_unit(axis)[2]) < 1. - 1.e-7 or not _vector(uv, 4)
                or abs(abs(uv[1] - uv[0]) - 2 * math.pi) > 1.e-7):
            return None, 'circular_edge_sweep_unknown'
        arc = dict(center=[other['point'][0], other['point'][1], z],
                   radius=other['radius'], axis=[0., 0., 1.], sweep_radians=2 * math.pi)
        source = 'closed_circular_edge_and_complete_axial_cylinder'
    if (not isinstance(arc, dict) or not _vector(arc.get('center'))
            or not _vector(arc.get('axis')) or not _number(arc.get('radius'))
            or not _number(arc.get('sweep_radians')) or arc['radius'] <= TOL):
        return None, 'invalid_arc_geometry'
    try:
        axis = _unit(arc['axis'])
    except ValueError:
        return None, 'invalid_arc_axis'
    if abs(axis[2]) < 1. - 1.e-7 or abs(arc['center'][2] - z) > TOL:
        return None, 'arc_not_in_seed_plane'
    c, r = list(arc['center'][:2]), arc['radius']
    sweep = arc['sweep_radians'] * (1 if axis[2] > 0 else -1)
    if abs(sweep) < 1.e-7 or abs(sweep) > 2 * math.pi + 1.e-7:
        return None, 'invalid_arc_sweep'
    if any(abs(math.dist(v, c) - r) > TOL for v in (p, q)):
        return None, 'arc_radius_endpoint_disagreement'
    angle = math.atan2(p[1] - c[1], p[0] - c[0]) + sweep
    if math.dist(q, [c[0] + r * math.cos(angle), c[1] + r * math.sin(angle)]) > TOL:
        return None, 'arc_sweep_endpoint_disagreement'
    full = abs(abs(sweep) - 2 * math.pi) < 1.e-7
    if full != (math.dist(p, q) <= TOL):
        return None, 'ambiguous_closed_arc'
    return dict(edge_tag=e['tag'], kind='circle' if full else 'arc', start=p, end=q,
                center=c, radius=r, sweep=sweep, source=source), None


def _reverse_segment(s):
    s = copy.deepcopy(s)
    s['start'], s['end'] = s['end'], s['start']
    if 'sweep' in s:
        s['sweep'] = -s['sweep']
    return s


def _arc_contains(s, p):
    if abs(math.dist(p, s['center']) - s['radius']) > TOL:
        return False
    if s['kind'] == 'circle':
        return True
    if min(math.dist(p, s['start']), math.dist(p, s['end'])) <= TOL:
        return True
    c = s['center']
    a0 = math.atan2(s['start'][1] - c[1], s['start'][0] - c[0])
    a1 = math.atan2(p[1] - c[1], p[0] - c[0])
    delta = ((a1 - a0) * (1 if s['sweep'] > 0 else -1)) % (2 * math.pi)
    return delta < abs(s['sweep'])


def _intersections(a, b):
    """Analytic intersection points; None denotes coincident/overlap ambiguity."""
    if a['kind'] == b['kind'] == 'line':
        p, q = a['start'], b['start']
        u, v = _sub(a['end'], p), _sub(b['end'], q)
        den = _cross2(u, v)
        if abs(den) <= 1.e-10 * math.hypot(*u) * math.hypot(*v):
            if abs(_cross2(_sub(q, p), u)) / math.hypot(*u) > TOL:
                return []
            ts = [_dot(_sub(x, p), u) / _dot(u, u) for x in (b['start'], b['end'])]
            lo, hi = max(0., min(ts)), min(1., max(ts))
            if hi < lo - TOL / math.hypot(*u):
                return []
            if (hi - lo) * math.hypot(*u) > TOL:
                return None
            return [[p[i] + lo * u[i] for i in (0, 1)]]
        t = _cross2(_sub(q, p), v) / den
        w = _cross2(_sub(q, p), u) / den
        if -TOL / math.hypot(*u) <= t <= 1 + TOL / math.hypot(*u) and -TOL / math.hypot(*v) <= w <= 1 + TOL / math.hypot(*v):
            return [[p[i] + t * u[i] for i in (0, 1)]]
        return []
    if a['kind'] == 'line' or b['kind'] == 'line':
        line, arc = (a, b) if a['kind'] == 'line' else (b, a)
        p, u = line['start'], _sub(line['end'], line['start'])
        w = _sub(p, arc['center'])
        aa, bb, cc = _dot(u, u), 2 * _dot(w, u), _dot(w, w) - arc['radius'] ** 2
        disc = bb * bb - 4 * aa * cc
        if disc < -1.e-10 * max(1., bb * bb, abs(4 * aa * cc)):
            return []
        ts = [(-bb + sign * math.sqrt(max(0., disc))) / (2 * aa) for sign in (-1, 1)]
        return [v for t in ts if -TOL / math.sqrt(aa) <= t <= 1 + TOL / math.sqrt(aa)
                for v in [[p[i] + t * u[i] for i in (0, 1)]] if _arc_contains(arc, v)]
    c, d, r, s = a['center'], b['center'], a['radius'], b['radius']
    distance = math.dist(c, d)
    if distance <= TOL:
        if abs(r-s)>TOL:return []
        # STEP can split a circle into arcs sharing only their endpoints.
        # Intersect their angular intervals on the same periodic axis.
        if distance+abs(r-s)>1.e-8 or 'circle' in (a['kind'],b['kind']):return None
        def interval(arc):
            v=_sub(arc['start'],c)
            start=math.atan2(v[1],v[0])
            return sorted((start,start+arc['sweep']))
        left,right=interval(a)
        low,high=interval(b)
        hits=[]
        for shift in range(-2,3):
            x=max(left,low+shift*math.tau)
            y=min(right,high+shift*math.tau)
            if (y-x)*r>1.e-8:return None
            if (y-x)*r>=-TOL:hits.append([c[0]+r*math.cos(x),c[1]+r*math.sin(x)])
        return hits
    if distance > r + s + TOL or distance < abs(r - s) - TOL:
        return []
    x = (r * r - s * s + distance * distance) / (2 * distance)
    h = math.sqrt(max(0., r * r - x * x))
    u = [(d[i] - c[i]) / distance for i in (0, 1)]
    points = [[c[0] + x * u[0] - sign * h * u[1],
               c[1] + x * u[1] + sign * h * u[0]] for sign in (-1, 1)]
    return [p for p in points if _arc_contains(a, p) and _arc_contains(b, p)]


def _loop_area(segments):
    area = 0.
    for s in segments:
        p, q = s['start'], s['end']
        area += _cross2(p, q) / 2
        if s['kind'] != 'line':
            area += s['radius'] ** 2 * (s['sweep'] - math.sin(s['sweep'])) / 2
    return area


def _point_segment_distance(p, a, b):
    u = _sub(b, a)
    t = max(0., min(1., _dot(_sub(p, a), u) / _dot(u, u)))
    return math.dist(p, [a[i] + t * u[i] for i in (0, 1)])


def _inside_polygon(p, loop):
    segments = loop['segments']
    if any(_point_segment_distance(p, s['start'], s['end']) <= TOL for s in segments):
        return False
    crossings = 0
    for s in segments:
        a, b = s['start'], s['end']
        if (a[1] > p[1]) != (b[1] > p[1]):
            x = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            crossings += x > p[0]
    return bool(crossings % 2)


def _contains_disjoint(outer, inner):
    # Pairwise segment intersections and touching have already been rejected.
    # For disjoint Jordan curves, one boundary point decides containment.
    if 'arc_loop' not in (outer['kind'],inner['kind']):
        return _contains_loop(outer,inner)
    p=inner['segments'][0]['start']
    if outer['kind']=='polygon':return _inside_polygon(p,outer)
    if outer['kind']=='circle':
        c=outer['segments'][0]
        return math.dist(p,c['center'])<c['radius']-TOL
    shape=_rounded_shape(outer)
    if not shape:return None
    cs=[s['center'] for s in outer['segments'] if s['kind']=='arc']
    if len(cs)==4 and _inside_polygon(p,dict(segments=[dict(start=c,end=cs[(i+1)%4]) for i,c in enumerate(cs)])):
        return True
    return min(_point_segment_distance(p,c,cs[(i+1)%len(cs)]) for i,c in enumerate(cs))<shape['corner_radius_mm']-TOL


def _contains_loop(outer, inner):
    if 'arc_loop' in (outer['kind'], inner['kind']):
        return None  # Exact arc-loop nesting is intentionally not approximated.
    if outer['kind'] == 'circle':
        c, r = outer['segments'][0]['center'], outer['segments'][0]['radius']
        if inner['kind'] == 'circle':
            s = inner['segments'][0]
            return math.dist(c, s['center']) + s['radius'] < r - TOL
        return all(math.dist(c, s['start']) < r - TOL for s in inner['segments'])
    if inner['kind'] == 'circle':
        s = inner['segments'][0]
        return (_inside_polygon(s['center'], outer) and
                all(_point_segment_distance(s['center'], e['start'], e['end']) > s['radius'] + TOL
                    for e in outer['segments']))
    return all(_inside_polygon(s['start'], outer) for s in inner['segments'])


def analyze_face_boundary(analysis, face_tag, *, allow_bottom=False, rounded_nesting=False):
    """Prove simple disjoint XY loops using reciprocal native edge adjacency.

    Returns unknown on open/branching/self-intersecting/coincident boundaries.
    No triangulated/chord approximation is used for arc intersection or nesting.
    """
    a = analysis
    faces = {f['tag']: f for f in a['faces']}
    edges = {e['tag']: e for e in a.get('edges', [])}
    f = faces[face_tag]
    result = dict(status='unknown', loops=[], diagnostics=[])
    if not (_horizontal(f) or (allow_bottom and _horizontal(dict(f,normal=[-v for v in f['normal']])))):
        result['diagnostics'].append('seed_not_plus_z_plane')
        return result
    tags = f['edge_tags']
    if not tags or len(set(tags)) != len(tags):
        result['diagnostics'].append('empty_or_duplicate_boundary_edges')
        return result
    if any(face_tag in e['face_tags'] and e['tag'] not in tags for e in edges.values()):
        result['diagnostics'].append('unlisted_incident_seed_edge')
        return result
    segments = []
    for tag in sorted(tags):
        e = edges.get(tag)
        other, reason = _adjacent(a, f, e, faces)
        s = None
        if not reason:
            s, reason = _segment(e, other, f['point'][2])
        if reason:
            result['diagnostics'].append(dict(edge_tag=tag, reason=reason))
        else:
            s['adjacent_face_tag'] = other['tag']
            segments.append(s)
    if result['diagnostics']:
        return result
    loops = [dict(kind='circle', segments=[s]) for s in segments if s['kind'] == 'circle']
    rest = [s for s in segments if s['kind'] != 'circle']
    nodes = []
    endpoints = {}
    for i, s in enumerate(rest):
        for end in ('start', 'end'):
            p = s[end]
            matches = [j for j, group in enumerate(nodes) if any(math.dist(p, q) <= TOL for q in group)]
            if len(matches) > 1 or (matches and any(math.dist(p, q) > TOL for q in nodes[matches[0]])):
                result['diagnostics'].append('ambiguous_endpoint_tolerance_cluster')
                return result
            if not matches:
                nodes.append([])
                matches = [len(nodes) - 1]
            nodes[matches[0]].append(p)
            endpoints[i, end] = matches[0]
    incident = {j: [] for j in range(len(nodes))}
    for i in range(len(rest)):
        for end in ('start', 'end'):
            incident[endpoints[i, end]].append(i)
    if any(len(es) != 2 or len(set(es)) != 2 for es in incident.values()):
        result['diagnostics'].append('open_or_branching_boundary')
        return result
    remaining = set(range(len(rest)))
    while remaining:
        i = min(remaining)
        start = endpoints[i, 'start']
        node, ordered = start, []
        while i in remaining:
            s = rest[i] if endpoints[i, 'start'] == node else _reverse_segment(rest[i])
            ordered.append(s)
            remaining.remove(i)
            node = endpoints[i, 'end'] if endpoints[i, 'start'] == node else endpoints[i, 'start']
            if node == start:
                break
            i = next(j for j in incident[node] if j != i)
        if node != start or len(ordered) < 2:
            result['diagnostics'].append('boundary_did_not_close')
            return result
        loops.append(dict(kind='polygon' if all(s['kind'] == 'line' for s in ordered) else 'arc_loop',
                          segments=ordered))
    for i, loop in enumerate(loops):
        ss = loop['segments']
        area = _loop_area(ss)
        if abs(area) <= TOL * TOL:
            result['diagnostics'].append('zero_area_loop')
            return result
        if area < 0:
            loop['segments'] = [_reverse_segment(s) for s in reversed(ss)]
        loop['area_mm2'] = abs(area)
        loop['edge_tags'] = sorted(s['edge_tag'] for s in ss)
        for j, s in enumerate(ss):
            for k in range(j + 1, len(ss)):
                hits = _intersections(s, ss[k])
                adjacent = k == j + 1 or (j == 0 and k == len(ss) - 1)
                common = [p for p in (s['start'], s['end']) if
                          min(math.dist(p, ss[k]['start']), math.dist(p, ss[k]['end'])) <= TOL]
                if hits is None or any(not adjacent or not any(math.dist(p, q) <= TOL for q in common) for p in hits):
                    result['diagnostics'].append('self_intersecting_or_coincident_boundary')
                    return result
        for other in loops[:i]:
            if any(_intersections(s, t) is None or _intersections(s, t) for s in ss for t in other['segments']):
                result['diagnostics'].append('touching_or_intersecting_loops')
                return result
    if len(loops) > 1:
        for loop in loops:
            contains = _contains_disjoint if rounded_nesting else _contains_loop
            inside = [contains(other, loop) for other in loops if other is not loop]
            if None in inside:
                result['diagnostics'].append('arc_loop_nesting_not_proven')
                return result
            loop['nesting_depth'] = sum(inside)
        if sum(loop['nesting_depth'] == 0 for loop in loops) != 1 or any(loop['nesting_depth'] > 1 for loop in loops):
            result['diagnostics'].append('disjoint_outer_or_nested_material_regions')
            return result
    else:
        loops[0]['nesting_depth'] = 0
    result.update(status='proven', loops=sorted(loops, key=lambda x: (x['nesting_depth'], x['edge_tags'])))
    return result


def _tangent(s, end=False):
    if s['kind'] == 'line':
        v = _sub(s['end'], s['start'])
    else:
        v = _sub(s['end'] if end else s['start'], s['center'])
        v = [-v[1], v[0]] if s['sweep'] > 0 else [v[1], -v[0]]
    length = math.hypot(*v)
    return [x / length for x in v]


def _rounded_shape(loop):
    ss = loop['segments']
    lines = [s for s in ss if s['kind'] == 'line']
    arcs = [s for s in ss if s['kind'] == 'arc']
    if (len(lines), len(arcs)) not in ((2, 2), (4, 4)):
        return None
    if not all(_dot(_tangent(s, True), _tangent(ss[(i + 1) % len(ss)])) > 1. - 1.e-7
               for i, s in enumerate(ss)):
        return None
    r = arcs[0]['radius']
    angle = math.pi if len(arcs) == 2 else math.pi / 2
    if any(abs(s['radius'] - r) > TOL or abs(s['sweep'] - angle) > 1.e-7 for s in arcs):
        return None
    lengths = [math.dist(s['start'], s['end']) for s in lines]
    if len(lines) == 2:
        if abs(lengths[0] - lengths[1]) > TOL or _dot(_tangent(lines[0]), _tangent(lines[1])) > -1. + 1.e-7:
            return None
        return dict(kind='capsule_slot', width_mm=2 * r, length_mm=lengths[0] + 2 * r,
                    corner_radius_mm=r, proof='two parallel equal lines + two equal semicircles + tangent closed simple loop')
    if (any(abs(_dot(_tangent(lines[i]), _tangent(lines[(i + 1) % 4]))) > 1.e-7 for i in range(4))
            or any(abs(lengths[i] - lengths[i + 2]) > TOL for i in (0, 1))):
        return None
    return dict(kind='rounded_rectangular_pocket', width_mm=min(lengths) + 2 * r,
                length_mm=max(lengths) + 2 * r, corner_radius_mm=r,
                proof='four orthogonal tangent lines + four equal quarter circles + simple loop')


def _boundary_sides(boundary, seed, faces, rectangle=False):
    rows = []
    z = seed['point'][2]
    for loop in boundary['loops']:
        inner = loop['nesting_depth'] == 1
        for s in loop['segments']:
            f = faces[s['adjacent_face_tag']]
            n = _unit(f['normal'])
            b = f['bounds']
            above, below = b[5] > z + TOL and abs(b[2] - z) < TOL, b[2] < z - TOL and abs(b[5] - z) < TOL
            t = _tangent(s)
            inward = [-t[1], t[0]]
            if inner:
                inward = [-v for v in inward]  # Into the floor's air, outside an inner loop.
            supported = False
            if f['uf_type'] == 22 and s['kind'] == 'line':
                supported = all(abs(_dot(n, _sub([*p, z], f['point']))) <= TOL for p in (s['start'], s['end']))
            elif f['uf_type'] == 16 and s['kind'] in ('arc', 'circle'):
                axis = _unit(f['direction'])
                supported = (abs(axis[2]) > 1. - 1.e-7 and abs(f['radius'] - s['radius']) <= TOL
                             and math.dist(f['point'][:2], s['center']) <= TOL and f.get('sense') in (-1, 1))
                radial = _sub(s['start'], s['center'])
                n = [f['sense'] * radial[0] / s['radius'], f['sense'] * radial[1] / s['radius'], 0.]
            toward_air = _dot(n[:2], inward)
            role = 'unknown'
            if supported and toward_air > 1.e-7 and above:
                role = 'island_wall' if inner else 'wall'
            elif supported and below:
                # Normal sign separates an exterior rim from a bore opening.
                if toward_air < -1.e-7 and not inner:
                    role = 'rim'
                elif toward_air > 1.e-7 and inner:
                    role = 'bore_opening'
            elif (supported and rectangle and not inner and f['uf_type'] == 22
                  and abs(n[2]) < 1.e-7 and b[2] < z - TOL and b[5] >= z
                  and toward_air < -1.e-7):
                role = 'rim'  # Same strict open-entry gate as the v046 adapter.
            row = dict(edge_tag=s['edge_tag'], face_tag=f['tag'], role=role,
                       nesting_depth=loop['nesting_depth'], analytic_support_verified=supported)
            if role in ('wall', 'island_wall'):
                row['height_above_seed_mm'] = b[5] - z
                row['wall_tilt_from_vertical_deg'] = math.degrees(math.asin(min(1., abs(n[2]))))
                row['slope_semantics'] = 'independent degree angle; original CSV slope unit unproven'
                if abs(n[2]) > 1.e-7:
                    row['upward_section_change'] = 'widens' if n[2] > 0 else 'narrows'
            rows.append(row)
    return rows


def _rounded_open(loop):
    """Prove one straight mouth and three walls joined by two equal tangent quarters."""
    segments=loop['segments']
    if len(segments)!=6 or loop['nesting_depth']!=0:return None
    for start in range(6):
        s=segments[start:]+segments[:start]
        if [q['kind'] for q in s]!=['line','line','arc','line','arc','line']:continue
        if len({q['adjacent_face_tag'] for q in s})!=6:return None
        if not all(abs(s[i]['sweep']-math.pi/2)<1.e-6 for i in (2,4)):return None
        r=s[2]['radius']
        if r<=TOL or abs(s[4]['radius']-r)>TOL:return None
        for i in range(6):
            u=_tangent(s[i-1],True);v=_tangent(s[i])
            if i in (0,1):
                if abs(_cross2(u,v)-1)>1.e-7:return None
            elif math.dist(u,v)>1.e-6:return None
        w,l,back,bottom=[math.dist(s[i]['start'],s[i]['end']) for i in (0,1,3,5)]
        if min(w,l,back,bottom)<=TOL or abs(w-back-2*r)>TOL or abs(l-bottom)>TOL:return None
        return dict(mouth=s[0]['edge_tag'],length_mm=l+r,width_mm=w,corner_radius_mm=r,
                    proof='one rim plus three planar walls and two tangent quarter cylinders')
    return None

def _extended_region(a, feature, faces):
    seed = faces[feature['seed_face_tags'][0]]
    boundary = analyze_face_boundary(a, seed['tag'])
    if 'arc_loop_nesting_not_proven' in boundary['diagnostics']:
        # Use the same exact analytic containment proof as floor decomposition.
        from xc_feature_decomposition import analyze_boundary
        boundary = analyze_boundary(a, seed['tag'])
    result = dict(feature_id=feature['id'], seed_face_tags=[seed['tag']], boundary=boundary,
                  independent_kind='unknown', original_family=None, original_subtype=None,
                  original_mapping='unproven; retain v046 family separately', executable=False,
                  visibility_verified=False, diagnostics=[], side_evidence=[])
    if boundary['status'] != 'proven':
        result['diagnostics'].append('boundary_not_proven')
        return result
    rounded=_rounded_open(boundary['loops'][0]) if len(boundary['loops'])==1 else None
    rows = _boundary_sides(boundary, seed, faces, bool(rounded) or _rectangle(seed, {e['tag']: e for e in a.get('edges', [])}))
    result['side_evidence'] = rows
    unknown = [r['edge_tag'] for r in rows if r['role'] == 'unknown']
    result['side_face_tags'] = sorted({r['face_tag'] for r in rows})
    if unknown:
        result['diagnostics'].append(dict(reason='side_geometry_not_qualified', edge_tags=unknown))
        return result
    outer = boundary['loops'][0]
    inners = boundary['loops'][1:]
    result['inner_loop_count'] = len(inners)
    result['island_count'] = sum(all(r['role'] == 'island_wall' for r in rows if r['edge_tag'] in loop['edge_tags'])
                                 for loop in inners)
    if feature['kind'] == 'blind_bore_floor':
        result['independent_kind'] = 'blind_bore_floor'
        result['diagnostics'].append('bore_bottom_retains_hole_semantics_not_a_pocket_route')
    elif len(inners) and result['island_count'] == len(inners):
        result['independent_kind'] = 'multi_island_floor' if len(inners) > 1 else 'single_island_floor'
    elif inners:
        result['independent_kind'] = 'floor_with_inner_boundaries'
    elif any(r.get('wall_tilt_from_vertical_deg', 0) > 1.e-5 for r in rows):
        result['independent_kind'] = 'sloped_wall_region'
        result['diagnostics'].append('sloped_wall_accessibility_and_original_subtype_unknown')
    elif (rounded and len(rows)==6 and all(r['role']==('rim' if r['edge_tag']==rounded['mouth'] else 'wall') for r in rows)
          and len({round(r['height_above_seed_mm'],6) for r in rows if r['role']=='wall'})==1):
        result.update(independent_kind='rounded_open_pocket',dimensions=rounded)
    elif all(r['role'] == 'wall' for r in rows):
        shape = _rounded_shape(outer)
        if shape:
            result.update(independent_kind=shape.pop('kind'), dimensions=shape)
        elif outer['kind'] == 'polygon':
            ss = outer['segments']
            reentrant = [s['end'] for i, s in enumerate(ss)
                         if _cross2(_tangent(s), _tangent(ss[(i + 1) % len(ss)])) < -1.e-7]
            concave = bool(reentrant)
            result['independent_kind'] = 'concave_planar_region' if concave else 'closed_planar_region'
            if concave:
                result['reentrant_vertices_xy'] = copy.deepcopy(reentrant)
                result['diagnostics'].append('compound_or_intersecting_feature_decomposition_unknown')
        else:
            result['independent_kind'] = 'closed_curved_boundary_region'
    else:
        result['independent_kind'] = 'open_planar_region' if any(r['role'] == 'wall' for r in rows) else 'top_region'
    result['depth_mm'] = max([r.get('height_above_seed_mm', 0.) for r in rows] + [0.])
    return result


def face_normal_metrics(face):
    """Exact plane normal or explicitly scoped point-sample angles in degrees.

    Curved samples do not establish extrema, edge dihedral, whole-face slope,
    accessibility or an original MS angle. Uncertified trim samples stay marked.
    """
    if face['uf_type'] == 22:
        samples = [dict(normal=face['normal'], source='analytic_plane', trimmed_membership_verified=True)]
        scope = 'constant_analytic_plane'
    elif face.get('normal_samples') is not None:
        samples = face['normal_samples']
        if not isinstance(samples, list):
            raise ValueError('normal_samples must be a list')
        scope = 'supplied_point_samples_only'
    else:
        samples = [dict(normal=face['normal'], point=face.get('normal_sample_point'),
                        source=face.get('normal_scope', 'unqualified_single_sample'),
                        trimmed_membership_verified=False)]
        scope = 'legacy_single_sample_only'
    observations, normals = [], []
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError('Invalid normal sample')
        n = _unit(sample.get('normal'))
        if sample.get('point') is not None and not _vector(sample['point']):
            raise ValueError('Invalid normal sample point')
        if not isinstance(sample.get('trimmed_membership_verified', False), bool):
            raise ValueError('Invalid trimmed membership flag')
        normals.append(n)
        observations.append(dict(normal=n, point=copy.deepcopy(sample.get('point')),
                                 angle_to_plus_z_deg=math.degrees(math.acos(max(-1., min(1., n[2])))),
                                 folded_angle_to_z_deg=math.degrees(math.acos(min(1., abs(n[2])))),
                                 trimmed_membership_verified=sample.get('trimmed_membership_verified') is True))
    angles = [x['angle_to_plus_z_deg'] for x in observations]
    spread = [math.degrees(math.acos(max(-1., min(1., _dot(n, m))))) for i, n in enumerate(normals) for m in normals[i+1:]]
    return dict(face_tag=face['tag'], scope=scope, samples=observations,
                observed_angle_min_deg=min(angles) if angles else None,
                observed_angle_max_deg=max(angles) if angles else None,
                observed_pairwise_spread_deg=max(spread + [0.]) if angles else None,
                whole_face_extrema_proven=face['uf_type'] == 22,
                original_slope_value=None)


def _face_metadata(f):
    color = f.get('color')
    valid_color = isinstance(color, int) and not isinstance(color, bool) and color >= 0
    attrs = f.get('attributes')
    valid_attrs = (isinstance(attrs, dict) and all(isinstance(k, str) and
                    (v is None or isinstance(v, (str, bool)) or _number(v)) for k, v in attrs.items()))
    return dict(face_tag=f['tag'], color=color if valid_color else None,
                color_status='observed_index' if valid_color else 'unknown',
                attributes=copy.deepcopy(attrs) if valid_attrs else None,
                attributes_status='observed_typed_values' if valid_attrs else 'unknown',
                original_predicate_semantics='unknown; no wildcard/coercion/inheritance inferred')


def surface_components(analysis):
    """Connected partition of the v046 SURFACES set, not original segmentation.

    Axis-aligned cylinders remain in holes/island topology, not freeform regions.
    Missing or nonmanifold adjacency makes the partition explicitly provisional.
    """
    a = analysis
    faces = {f['tag']: f for f in a['faces']}
    edges = {e['tag']: e for e in a.get('edges', [])}
    candidates = {f['tag'] for f in a['faces'] if f['uf_type'] not in (16, 22) or
                  (f['uf_type'] == 16 and abs(_unit(f['direction'])[2]) < 1. - 1.e-7)}
    neighbors = {tag: set() for tag in candidates}
    issues = {tag: [] for tag in candidates}
    links = []
    for tag in sorted(candidates):
        f = faces[tag]
        if not f['edge_tags']:
            issues[tag].append(dict(reason='edge_inventory_empty_or_closed_surface_unqualified'))
        if len(f['edge_tags']) != len(set(f['edge_tags'])):
            issues[tag].append(dict(reason='duplicate_face_edge_inventory'))
        for e in edges.values():
            if tag in e['face_tags'] and e['tag'] not in f['edge_tags']:
                issues[tag].append(dict(edge_tag=e['tag'], reason='unlisted_incident_surface_edge'))
        for eid in f['edge_tags']:
            other, reason = _adjacent(a, f, edges.get(eid), faces)
            if reason:
                issues[tag].append(dict(edge_tag=eid, reason=reason))
            elif other['tag'] in candidates:
                neighbors[tag].add(other['tag'])
                if tag < other['tag']:
                    links.append(dict(edge_tag=eid, face_tags=[tag, other['tag']]))
    components, remaining = [], set(candidates)
    while remaining:
        seen, pending = set(), [min(remaining)]
        while pending:
            tag = pending.pop()
            if tag in seen:
                continue
            seen.add(tag)
            pending.extend(neighbors[tag] - seen)
        remaining -= seen
        diagnostics = [dict(face_tag=tag, **issue) for tag in sorted(seen) for issue in issues[tag]]
        components.append(dict(face_tags=sorted(seen), adjacency=[link for link in links if set(link['face_tags']) <= seen],
                               topology_complete=not diagnostics, diagnostics=diagnostics,
                               normal_metrics=[face_normal_metrics(faces[tag]) for tag in sorted(seen)],
                               metadata=[_face_metadata(faces[tag]) for tag in sorted(seen)],
                               signature=geometry_signature(a, sorted(seen)),
                               original_segmentation_equivalent=False, executable=False))
    return components


def _face_descriptor(f):
    result = dict(uf_type=f['uf_type'], bounds=f['bounds'], sense=f.get('sense'))
    if f['uf_type'] == 22:
        n = _unit(f['normal'])
        result.update(normal=n, plane_offset=_dot(n, f['point']))
    elif f['uf_type'] == 16:
        axis = _unit(f['direction'])
        if next(x for x in axis if abs(x) > 1.e-12) < 0:
            axis = [-x for x in axis]
        result.update(axis=axis, axis_origin=[f['point'][i] - _dot(f['point'], axis) * axis[i] for i in range(3)], radius=f['radius'])
    else:
        result.update(point=f['point'], normal=f['normal'], direction=f['direction'], radius=f['radius'], radius2=f.get('radius2'))
    return _quantize(result)


def geometry_signature(analysis, face_tags):
    """Tag/name/order-free descriptor fingerprint; never a persistent NX binding.

    World coordinates and 1e-4 mm quantization are intentional. Curved geometry
    lacking full analytic descriptors is disclosed as partial, never identified
    from a bounding box. Equal hashes are not a geometric-equivalence proof.
    """
    faces = {f['tag']: f for f in analysis['faces']}
    edges = {e['tag']: e for e in analysis.get('edges', [])}
    selected = set(face_tags)
    fd = {tag: _face_descriptor(faces[tag]) for tag in selected}
    partial = any(faces[tag]['uf_type'] not in (16, 22) for tag in selected)
    rows, missing = [], []
    incident_ids = {eid for tag in selected for eid in faces[tag]['edge_tags']}
    incident_ids.update(e['tag'] for e in edges.values() if selected.intersection(e['face_tags']))
    if any(not faces[tag]['edge_tags'] for tag in selected):
        missing.append('edge_inventory_empty')
    for eid in sorted(incident_ids):
        e = edges.get(eid)
        if e is None:
            missing.append('missing_edge')
            continue
        selected_owners = [tag for tag in e['face_tags'] if tag in selected]
        reciprocal = all(_adjacent(analysis, faces[tag], e, faces)[1] is None for tag in selected_owners)
        if not selected_owners or not reciprocal:
            missing.append('invalid_adjacency')
        if any(faces[tag]['uf_type'] not in (16, 22) for tag in e['face_tags'] if tag in faces):
            partial = True
        curve = dict(kind='unknown', endpoints=sorted(e['vertices']))
        if e.get('linear') and not e.get('circular') and len(e['vertices']) == 2:
            curve['kind'] = 'line'
        else:
            # Canonical arc position/sweep: the midpoint disambiguates minor,
            # major and complementary arcs while ignoring endpoint direction.
            s = None
            if len(e['vertices']) == 2:
                other = next((faces[tag] for tag in e['face_tags'] if tag in faces and faces[tag]['uf_type'] == 16), None)
                if other is not None or e.get('arc_geometry') is not None:
                    s, _ = _segment(e, other or dict(uf_type=-1), e['vertices'][0][2])
            if s:
                curve = dict(kind=s['kind'], center=[*s['center'], e['vertices'][0][2]], radius=s['radius'])
                if s['kind'] != 'circle':
                    angle = math.atan2(s['start'][1] - s['center'][1], s['start'][0] - s['center'][0]) + s['sweep'] / 2
                    curve.update(endpoints=sorted(e['vertices']), sweep_abs=abs(s['sweep']),
                                 midpoint=[s['center'][0] + s['radius'] * math.cos(angle), s['center'][1] + s['radius'] * math.sin(angle)])
            else:
                partial = True
        incident = sorted((_face_descriptor(faces[tag]) for tag in e['face_tags'] if tag in faces), key=_digest)
        rows.append(dict(curve=_quantize(curve), incident=incident,
                         selected_incident=sorted((fd[tag] for tag in selected_owners), key=_digest)))
    payload = dict(faces=sorted(fd.values(), key=_digest), edges=sorted(rows, key=_digest), missing=sorted(missing))
    return dict(sha256=_digest(payload), descriptor_scope='partial' if partial or missing else 'analytic_topology',
                quantization_mm=TOL, coordinate_frame='absolute_analysis_coordinates',
                numeric_descriptor_quantum=TOL,
                stable_under='tag renumbering, names, input order, reversed edge orientation; same descriptor values',
                geometry_equivalence_proven=False, usable_as_native_binding=False,
                diagnostics=sorted(set(missing)))


def recognize_extended(analysis):
    """Return the unchanged v046 graph plus opt-in ``extensions``.

    Does not call NX, select strategies/tools or promote original family IDs.
    Parent integration must explicitly consume independently proven descriptors.
    """
    faces = {f['tag']: f for f in analysis['faces']}
    for f in faces.values():
        if not _vector(f['bounds'], 6) or any(f['bounds'][i] > f['bounds'][i+3] for i in range(3)):
            raise ValueError('Invalid face bounds')
        if not _vector(f['point']) or not _vector(f['direction']):
            raise ValueError('Invalid face point/direction')
        _unit(f['normal'])
        if f['uf_type'] == 16:
            _unit(f['direction'])
            if f['radius'] <= 0:
                raise ValueError('Invalid cylinder radius')
        if f.get('radius2') is not None and not _number(f['radius2']):
            raise ValueError('Invalid second radius')
    for e in analysis.get('edges', []):
        if len(set(e['face_tags'])) != len(e['face_tags']):
            raise ValueError('Duplicate native edge face ownership')
    graph = recognize(analysis)
    regions = [_extended_region(analysis, f, faces) for f in graph['features'] if f['id'].startswith('F_')]
    signatures = []
    for f in graph['features']:
        region = next((r for r in regions if r['feature_id'] == f['id']), None)
        tags = f['seed_face_tags'] + (region.get('side_face_tags', []) if region else f['side_face_tags'])
        signatures.append(dict(feature_id=f['id'], **geometry_signature(analysis, tags)))
    for s in signatures:
        s['same_signature_feature_ids'] = [x['feature_id'] for x in signatures if x['sha256'] == s['sha256'] and x is not s]
    relations = []
    for i, r in enumerate(regions):
        for s in regions[i+1:]:
            seeds = [r['seed_face_tags'][0], s['seed_face_tags'][0]]
            shared_edges = sorted(set(faces[seeds[0]]['edge_tags']) & set(faces[seeds[1]]['edge_tags']))
            valid_edges = [e['tag'] for e in analysis.get('edges', []) if e['tag'] in shared_edges
                           and set(e['face_tags']) == set(seeds) and e.get('body_tag') == analysis['body_tag']]
            shared_sides = sorted(set(r.get('side_face_tags', [])) & set(s.get('side_face_tags', [])))
            if valid_edges or shared_sides:
                relations.append(dict(feature_ids=[r['feature_id'], s['feature_id']], shared_edge_tags=valid_edges,
                                      shared_side_face_tags=shared_sides, relation='topological_contact',
                                      volumetric_intersection_proven=False, decomposition='unknown'))
    graph['extensions'] = dict(version=EXTENSION_VERSION, horizontal_regions=regions,
                               surface_regions=surface_components(analysis), signatures=signatures,
                               relations=relations, face_metadata=[_face_metadata(faces[t]) for t in sorted(faces)],
                               native_verified=False, original_algorithm_equivalent=False,
                               unsupported=['original PK edge enums/visibility/priority', 'original S and slope units',
                                            'arbitrary arc-loop nesting', 'compound feature volume decomposition',
                                            'freeform whole-face slope extrema', 'tool/holder accessibility'])
    return graph
