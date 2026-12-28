"""Read-only replay of indexed hole frames, SingleMoves and side milling.

Use the original report directory with plan.json, current.json and the
pre-label CLSF files. Only the standard library is needed. No NX, IPW or PRT
is opened. Reports cover recorded positions and nominal geometry only.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))


# Source geometry, MCS, frame and CLSF limits are those of xc_nx_regions,
# WorkbenchDatum, WorkbenchIndexed and WorkbenchNativeDrill.linear_check.
GEOM, AXIS, ORIGIN, TIP = 1.e-5, 1.e-6, .0002, .00021
Z = (0., 0., 1.)
OBLIQUE = ('inclined_through_bore', 'inclined_blind_bore')
TOP = ('through_bore', 'cone_bottom_bore')
DIRECT = TOP + ('radial_through_bore', 'back_blind_bore') + OBLIQUE


class Missing(ValueError):
    """Evidence that this replay cannot infer from the other records."""


def check(ok, message):
    if not ok:
        raise ValueError(message)


def one(rows, message):
    rows = list(rows)
    if not rows:
        raise Missing(message)
    check(len(rows) == 1, 'ambiguous '+message)
    return rows[0]


def number(x):
    check(type(x) in (float, int) and math.isfinite(x), 'invalid finite number')
    return x


def vec(v):
    check(isinstance(v, (tuple, list)) and len(v) == 3, 'invalid XYZ')
    return tuple(number(x) for x in v)


def unit(v):
    v = vec(v)
    check(abs(math.hypot(*v)-1.) < AXIS, 'non-unit axis')
    return v


def dot(a, b):
    return sum(x*y for x, y in zip(a, b, strict=True))


def cross(a, b):
    return tuple(a[i-2]*b[i-1]-a[i-1]*b[i-2] for i in range(3))


def shift(p, axis, amount):
    return tuple(x+amount*y for x, y in zip(p, axis, strict=True))


def same(a, b, message, tol=GEOM):
    check(math.dist(vec(a), vec(b)) < tol, message)


def near(a, b, message, tol=GEOM):
    check(abs(number(a)-number(b)) < tol, message)


def positive_tag(n):
    check(type(n) is int and n > 0, 'invalid tag')
    return n


def observation(report, item, axis, through):
    """Read a single parametric observation on the exact wall/terminal face set."""
    if item['kind'] in OBLIQUE:
        scans = report['inclined_queries']
    else:
        scans = [report, *report['other_directions'].values()]
    scan = one((s for s in scans if math.dist(unit(s['direction']), axis) < AXIS), 'scan axis')
    check(all(s['status'] == 'ok' and s['restored'] is True for s in (report, scan)), 'scan status')
    tilted = item['kind'] in OBLIQUE
    check(('query' in scan) == tilted and ('modes' in scan) != tilted, 'scan source')
    modes = [scan['query']] if tilted else scan['modes']
    check([m['status'] for m in modes if m['mode'] == 'Parametric'] == ['ok'], 'scan mode')
    tags = sorted(item['face_tags'])
    check(not any(t.get('face_tag') in tags for t in report['threads']), 'thread observation')
    group = one((g for g in scan['features'] if sorted(g['face_tags']) == tags), 'native face group')
    obs = one((o for o in group['observations'] if o['mode'] == 'Parametric' and
               o['type'] in ('STEP1POCKET', 'STEP1HOLE')), 'hole observation')
    check(obs['type'] == ('STEP1HOLE' if through else 'STEP1POCKET') and
          obs['parameters']['errors'] == [], 'native hole type or parameters')
    values = obs['parameters']['values']
    same([values[k+'_ORIENTATION_D'] for k in 'XYZ'], [-x for x in axis], 'inward axis', AXIS)
    return values


def section(analysis, wall, etag, axis):
    """Intersect the physical cylinder axis with an adjacent cap or cone rim."""
    edge = one((e for e in analysis['edges'] if e['tag'] == etag), 'edge')
    tags = edge['face_tags']
    check(edge['body_tag'] == analysis['body_tag'] and len(tags) == 2 and wall['tag'] in tags,
          'edge body or ownership')
    t = one((t for t in tags if t != wall['tag']), 'cap tag')
    cap = one((f for f in analysis['faces'] if f['tag'] == t), 'cap')
    check(etag in cap['edge_tags'] and edge['linear'] is False, 'cap boundary')
    p, r = vec(wall['point']), number(wall['radius'])
    cone = cap['uf_type'] == 17
    if cone:
        center = vec(edge['arc_geometry']['center'])
        cosine = 1.
        check(cap['sense'] == -1 and abs(dot(unit(cap['direction']), axis)) > 1.-AXIS, 'cone axis')
        delta = shift(vec(cap['point']), center, -1.)
        same(delta, shift((0.,)*3, axis, dot(axis, delta)), 'cone centerline')
    else:
        check(cap['uf_type'] == 22, 'nonplanar opening')
        normal = unit(cap['normal'])
        cosine = dot(normal, axis)
        check(abs(cosine) > GEOM, 'tangent end plane')
        center = shift(p, axis, dot(normal, shift(vec(cap['point']), p, -1.))/cosine)
    same(center, shift(p, axis, dot(axis, shift(center, p, -1.))), 'wall line')
    v, other = edge['vertices']
    same(v, other, 'open rim')
    delta = shift(vec(v), center, -1.)
    near(math.hypot(*cross(delta, axis)), r, 'rim radius')
    if not cone:
        near(dot(delta, normal), 0., 'rim plane')
    if edge['circular'] is True:
        arc = edge['arc_geometry']
        same(arc['center'], center, 'arc center')
        near(abs(arc['sweep_radians']), math.tau, 'partial rim')
        near(arc['radius'], r, 'arc radius')
        near(abs(cosine), 1., 'circle on inclined plane', AXIS)
        lift = 0.
    else:
        check(not cone and edge['kind'] == '3' and abs(cosine) < 1., 'unsupported rim')
        lift = r*math.sqrt(1.-cosine*cosine)/abs(cosine)
    return center, t, cosine, lift, cap


def bore(plan, item):
    """Build the entrance independently of generated target segments and cutter locations."""
    analysis, d, kind = plan['analysis'], item['dimensions'], item['kind']
    if kind not in DIRECT:
        raise Missing('unsupported hole kind')
    through = 'through' in kind
    axis = Z if kind in TOP else unit(d['access_axis'])
    tag = positive_tag(one(d['seed_face_tags'], 'wall tag'))
    wall = one((f for f in analysis['faces'] if f['tag'] == tag), 'wall')
    check(wall['uf_type'] == 16 and wall['sense'] == -1 and len(set(wall['edge_tags'])) == 2
          and len(wall['edge_tags']) == 2 and number(wall['radius']) > 0., 'wall topology')
    near(abs(wall['uv_bounds'][1]-wall['uv_bounds'][0]), math.tau, 'partial cylinder')
    check(math.hypot(*cross(axis, unit(wall['direction']))) < AXIS, 'wall direction')
    ends = [section(analysis, wall, e, axis) for e in wall['edge_tags']]
    (entry, front, ni, lift, mouth), (end, back, no, tail, cap) = sorted(
        ends, key=lambda e: dot(e[0], axis), reverse=True)
    depth = dot(shift(entry, end, -1.), axis)
    diameter = 2.*wall['radius']
    check(depth > lift+tail and ni > 0 and mouth['uf_type'] == 22 and len(mouth['edge_tags']) > 1,
          'invalid entrance')
    if through:
        check(no < 0. and cap['uf_type'] == 22 and len(cap['edge_tags']) > 1, 'invalid exit')
    elif kind == 'cone_bottom_bore':
        check(cap['uf_type'] == 17 and d['cone_face_tags'] == [back] and
              0. < number(cap['radius2']) < math.pi/2, 'cone termination')
        tail = wall['radius']/math.tan(cap['radius2'])
    else:
        check(cap['uf_type'] == 22 and len(cap['edge_tags']) == 1 and no > 0. and tail == 0.,
              'blind termination')
    check(sorted(item['face_tags']) == sorted([tag] if through else [tag, back]), 'hole face set')
    near(d['depth_mm'], depth, 'feature depth')
    near(d['diameter_mm'], diameter, 'feature diameter')
    if kind in TOP:
        h = one((h for h in analysis['holes'] if h['face_tags'] == [tag]), 'raw top hole')
        same(h['center'], entry, 'raw top entrance')
        check(h['entry_face_tags'] == [front] and h['exit_face_tags'] == ([back] if through else []),
              'top terminal faces')
        seg = one(d['axial_segments'], 'axial segment')
        check(seg['face_tag'] == tag, 'top face')
        near(seg['top_z'], entry[2], 'top plane')
        near(seg['bottom_z'], end[2], 'bottom plane')
        near(h['depth'], depth, 'raw cylinder length')
    else:
        same(d['entry_center_mm'], entry, 'feature entrance')
        same(d['end_center_mm'], end, 'feature termination')
        check(d['entry_face_tag'] == front and d['exit_face_tag'] == (back if through else None),
              'entrance faces')
        near(d['nx_envelope_mm'], depth+lift+tail, 'feature envelope')
        observed = [unit(v) for v in d['observed_axes']]
        check(axis in observed and len(set(observed)) == len(observed) and
              set(observed) <= {axis, tuple(-v for v in axis)} and (through or len(observed) == 1),
              'selected direction or ambiguous blind entrance')
    raw = observation(plan['nx_feature_recognition'], item, axis, through)
    start = shift(entry, axis, lift)
    same([raw[k+'_POSITION'] for k in 'XYZ'], start, 'native hole origin')
    near(raw['DIAMETER_1'], diameter, 'observed diameter')
    near(raw['DEPTH'], depth+lift+tail, 'observed envelope')
    if kind == 'cone_bottom_bore':
        near(raw['DEPTH_1'], depth, 'cone cylinder length')
    return dict(face_tag=tag, axis=axis, entry=entry, end=end, diameter=diameter,
                depth=depth, lift=lift, start=start, envelope=depth+lift+tail, kind=kind)


def orientation(msys, origin, axis):
    """MSYS gives the first two *rows* of the map from local CL to ABS."""
    check(len(msys) == 9, 'invalid MSYS')
    o, u, v = vec(msys[:3]), unit(msys[3:6]), unit(msys[6:])
    same(o, origin, 'MSYS origin', ORIGIN)
    near(dot(u, v), 0., 'MSYS orthogonality', AXIS)
    rows = u, v, unit(cross(u, v))
    # Check roll against the reference convention in WorkbenchP4.axes.
    ref = (1., 0., 0.) if abs(axis[0]) < .85 else (0., 1., 0.)
    y = cross(axis, ref)
    y = tuple(t/math.hypot(*y) for t in y)
    for col, expected in zip(zip(*rows), (cross(y, axis), y, axis), strict=True):
        same(col, expected, 'MSYS basis', AXIS)
    return o, rows


def numbers(line):
    return [number(float(s)) for s in line.partition('/')[2].split(',')]


def circle(text, start, end, diameter):
    """Resolve one NX 2412 local XY arc, following WorkbenchIndexedEntry.arc_data.

    A negative normal is CCW. TIMES includes the last (possibly partial)
    turn. The helical centre Z belongs to the endpoint, not the start.
    """
    payload, marker, extra = text.partition(',TIMES,')
    values = numbers(payload)
    if len(values) != 11:
        raise Missing('unqualified CIRCLE dialect')
    check(not marker or re.fullmatch('[1-9][0-9]{0,4}', extra), 'invalid TIMES')
    times = int(extra) if marker else 1
    check(times <= 10000, 'ambiguous turn count')
    center = vec(values[:3])
    normal = vec(values[3:6])
    radius = values[6]
    check(normal[:2] == (0., 0.) and abs(normal[2]) == 1. and radius > 0., 'CIRCLE normal or radius')
    near(values[9], diameter, 'CIRCLE tool', ORIGIN)
    near(center[2], end[2], 'CIRCLE axial endpoint', ORIGIN)
    for p in (start, end):
        near(math.dist(center[:2], p[:2]), radius, 'CIRCLE radial endpoint', .0003)
    a, b = (math.atan2(p[1]-center[1], p[0]-center[0]) for p in (start, end))
    sign = -normal[2]
    sweep = (sign*(b-a)) % math.tau if start[:2] != end[:2] else math.tau
    check(sweep > 0., 'indeterminate CIRCLE span')
    turns = sign*((times-1)+sweep/math.tau)
    drop = number(start[2]-end[2])
    return dict(center=center, radius=radius, signed_turns=turns, times=times, drop=drop,
                kind='helix' if drop != 0. else 'arc')


def absolute_point(frame, point):
    return vec([z+dot(row, point) for z, row in zip(*frame, strict=True)])


def trace(block, operation, record, origin, geom, *, milling=False, path=None, cardinal_only=False):
    """Return actual ABS tip points, signed inward travel and radial error."""
    lines = block.decode('gb18030').splitlines()
    check(lines[0] == 'TOOL PATH/'+operation+',TOOL,'+record['tool'] and lines[-1] == 'END-OF-PATH',
          'operation or tool')
    frame = tool = rapid = rate = None
    result, rates = [], []
    arcs = 0
    pending = previous = None
    moves = []
    for line_no, line in enumerate(lines[1:-1], 2):
        check(not pending or line.startswith('GOTO/'), 'CIRCLE must terminate at the next GOTO')
        if line.startswith(('$$', 'PAINT/', 'LOAD/TOOL,')):
            continue
        if line.startswith('TLDATA/'):
            check(tool is None and not result, 'tool change')
            prefix = 'TLDATA/MILL,' if milling else 'TLDATA/DRILL,MILL,'
            check(line.startswith(prefix), 'tool family')
            tool = [number(float(s)) for s in line[len(prefix):].split(',')]
            check(len(tool) == 5, 'TLDATA')
            keys = ['d', 'radius', 'length'] + ([] if milling else ['point_angle', 'fl'])
            for j, k in enumerate(keys):
                near(tool[j], record[k], 'tool '+k, ORIGIN)
        elif line.startswith('MSYS/'):
            check(frame is None and not result, 'MSYS repeated')
            frame = orientation(numbers(line), origin, geom['axis'])
        elif line == 'RAPID':
            rapid = True
        elif line.startswith('FEDRAT/'):
            fields = line[7:].split(',')
            check(fields[:-1] == ['MMPM'] or not fields[:-1] and rate is not None, 'feed units')
            rate = number(float(fields[-1]))
            check(rate > 0., 'feed')
            rapid = False
        elif line.startswith('CIRCLE/') and milling:
            check(previous is not None and rapid is False, 'CIRCLE lacks its own feed or start')
            pending = line
            arcs += 1
        elif line.startswith('GOTO/'):
            check(frame and tool and rapid is not None, 'missing frame, tool or feed')
            v = numbers(line)
            check(len(v) == 6 or len(v) == 3 and result, 'missing local axis')
            if len(v) == 6:
                same(v[3:], Z, 'local tool direction', AXIS)
                if cardinal_only:
                    check(tuple(v[3:]) == Z, 'nonconstant local tool axis')
            absolute = absolute_point(frame, v[:3])
            offset = shift(absolute, geom['entry'], -1.)
            along = -dot(offset, geom['axis'])
            radius = math.hypot(*cross(offset, geom['axis']))
            result.append((absolute, along, radius))
            rates.append(None if rapid else rate)
            if milling:
                arc = circle(pending, previous, v[:3], tool[0]) if pending else None
                moves.append(dict(goto=len(result), line=line_no, xyz=absolute, local=tuple(v[:3]),
                                  rapid=rapid, arc=arc,
                                  depth=along, radial=radius))
                pending, previous = None, v[:3]
        else:
            raise Missing('unsupported CLSF record '+line[:28])
    check(result and not pending, 'empty path or dangling CIRCLE')
    if path is not None:
        path.update(frame=frame, moves=moves)
    if not milling:
        check(len(result) == 5 and rates[0] is rates[-1] is None and
              all(r is not None for r in rates[1:4]), 'expected five explicit moves')
        for got, key in zip(rates[1:4], ('approach_feed', 'feed', 'retract_feed')):
            near(got, record[key], 'feed '+key, ORIGIN)
    return result, arcs


def tip_path(points, geom, seg, record):
    """Compare the measured tip to the intended segment and to the raw opening separately."""
    axis, kind = geom['axis'], geom['kind']
    role = record['subtype']
    same(seg['center'], geom['start'], 'programmed mouth')
    same(seg['axis'], axis, 'segment axis', AXIS)
    check(seg['face_tag'] == geom['face_tag'] and seg['explicit_nx_drill'] is True, 'drilled face')
    near(seg['diameter'], geom['diameter'], 'bore diameter')
    depth = number(seg['depth'])
    if kind in OBLIQUE:
        # The entry for an inclined section is above its centre. Its
        # programmed distance starts there, not in the horizontal plane.
        check(seg.get('projected_rim') is True and role in ('SPOT_FACING', 'DRILLING'),
              'inclined rim or role')
        if role == 'DRILLING':
            near(depth, geom['envelope'], 'oblique axial envelope')
        else:
            near(depth, 2.*geom['lift']+min(1., geom['depth']*.15), 'oblique spot depth')
    elif role == 'SPOT_DRILLING':
        near(depth, min(1., .35*geom['diameter']), 'indexed spot depth')
    else:
        check(role == 'DRILLING' and 0. < number(record['point_angle']) < 180., 'drill role or angle')
        near(record['d'], geom['diameter'], 'drill diameter')
        point = record['d']*.5/math.tan(math.radians(record['point_angle']*.5))
        # Mirror the indexed target contract in WorkbenchIndexed.hole_jobs
        # using the measured tool and observed surfaces, never the saved target.
        if kind == 'cone_bottom_bore':
            near(point, geom['envelope']-geom['depth'], 'point or cone height')
            near(depth, geom['envelope'], 'conical bottom depth')
        else:
            near(depth, geom['depth']+point+.15, 'through tip depth')
    clear = number(seg['clearance_abs'])-dot(geom['start'], axis)
    approach = number(seg['approach_mm'])
    check(clear > approach > 0. and depth > 0., 'invalid approach or return')
    expected = (clear, approach, -depth, approach, clear)
    errors = []
    for (xyz, along, radial), delta in zip(points, expected, strict=True):
        error = math.dist(xyz, shift(geom['start'], axis, delta))
        check(error < TIP and radial < TIP, 'tip position at move '+str(len(errors)+1))
        near(along, -delta-geom['lift'], 'signed travel', TIP)
        errors.append(error)
    return dict(tip_abs_mm=[q[0] for q in points], inward_from_entry_mm=[q[1] for q in points],
                travel_from_rim_mm=points[2][1]+geom['lift'], target_mm=depth,
                max_error_mm=max(errors), max_radial_mm=max(q[2] for q in points))


def object_pairs(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), 'duplicate JSON key')
    return result


def read(root, rel, expected):
    """Read only an explicitly named small receipt. Reject redirected or oversized files."""
    path = root/rel
    check(path.suffix in ('.json', '.cls') and path.resolve() == path and
          path.is_relative_to(root) and '..' not in path.parts, 'outside receipt')
    limit = 2*1024*1024
    if not path.is_file():
        raise Missing('missing '+rel)
    check(path.stat().st_size <= limit, 'oversize '+rel)
    with path.open('rb') as stream:
        data = stream.read(limit+1)
    check(len(data) <= limit and sha256(data).hexdigest() == expected, 'digest '+rel)
    if path.suffix == '.json':
        return json.loads(data, object_pairs_hook=object_pairs, parse_constant=number)
    return data


def program(raw, names):
    blocks = {}
    for area in raw.split(b'TOOL PATH/')[1:]:
        name = area.partition(b',TOOL,')[0].decode('ascii')
        check(re.fullmatch('[A-Za-z0-9_]+', name) and name not in blocks and
              area.splitlines().count(b'END-OF-PATH') == 1, 'operation identity')
        blocks[name] = b'TOOL PATH/'+area
    check(raw.startswith(b'TOOL PATH/') and list(blocks) == names, 'CLSF order')
    return blocks


def source_origin(plan, current, job):
    setup = plan['workbench_binding']['setup']
    cfg, a = plan['config'], plan['analysis']
    binding = cfg['setup_binding']
    check(a['units'] == 'mm' and a['part_tag'] == current['part_tag'] == binding['part_tag']
          and a['body_tag'] == binding['body']['tag'] and setup['setup_binding'] == binding,
          'part or MCS binding')
    positive_tag(binding['mcs_tag'])
    origin = vec(binding['mcs_origin'])
    check(all(type(q['fixture_offset']) is int for q in (binding, cfg, setup)) and
          cfg['fixture_offset'] == setup['fixture_offset'] == binding['fixture_offset'], 'fixture offset')
    for o in (cfg['mcs_origin'], setup['mcs_origin'], job['origin']):
        same(o, origin, 'source MCS mismatch', AXIS)
    return origin


def port_layers(path, geom, record, exit_mm):
    """Only close loops within a single uninterrupted operation and depth.

    Positions are in ABS. Arc radii are those of the CL, not the tool edge.
    Report an outline witness and its connected approach, never a stock sweep.
    """
    moves, frame = path['moves'], path['frame']
    axis, entry = geom['axis'], geom['entry']
    wall_radius = (geom['diameter']-record['d'])*.5-record['wall_stock']
    check(wall_radius > 0., 'invalid side mill allowance')

    def relative(center):
        p = shift(absolute_point(frame, center), entry, -1.)
        return -dot(p, axis), math.hypot(*cross(p, axis))

    def connected_helix(index):
        if index < 1:
            return None
        move = moves[index]
        arc = move['arc']
        if not arc or arc['kind'] != 'helix':
            return None
        # Include the *whole* circle in the axial projection, not just
        # the two observed endpoints of a multi-turn descent.
        depth, offset = relative(arc['center'])
        check(arc['drop'] > 0. and not move['rapid'] and offset+arc['radius'] <= wall_radius+.0003,
              'off-bore helix or reversed descent')
        near(move['depth'], depth, 'helix endpoint depth', ORIGIN)
        return dict(goto=move['goto'], start_abs_mm=moves[index-1]['xyz'], end_abs_mm=move['xyz'],
                    center_abs_mm=absolute_point(frame, arc['center']), signed_turns=arc['signed_turns'],
                    times=arc['times'], drop_mm=arc['drop'], radius_mm=arc['radius'])

    rings = []
    for i, m in enumerate(moves):
        arc = m['arc']
        if not arc or arc['kind'] != 'arc':
            continue
        depth, offset = relative(arc['center'])
        if offset >= TIP or depth < -TIP:
            continue
        radius = arc['radius']
        check(radius <= wall_radius+.0003 and not m['rapid'] and i > 0, 'concentric arc exceeds bore')
        near(m['depth'], depth, 'ring depth', ORIGIN)
        if not rings or i != rings[-1]['last_goto'] or radius != rings[-1]['radius_mm']:
            rings.append(dict(first_goto=i+1, last_goto=i, radius_mm=radius, depth_mm=depth,
                              signed_turns=0., center_abs_mm=absolute_point(frame, arc['center'])))
        ring = rings[-1]
        same(absolute_point(frame, arc['center']), ring['center_abs_mm'], 'ring center changed', TIP)
        check(ring['signed_turns']*arc['signed_turns'] >= 0., 'reversed arc in ring')
        ring['last_goto'] = i+1
        ring['signed_turns'] += arc['signed_turns']
    if not rings:
        raise Missing('no concentric arcs on the selected hole')

    layers = []
    for ring in rings:
        first, last = ring['first_goto'], ring['last_goto']
        near(abs(ring['signed_turns']), 1., 'fragmented or repeated circle', AXIS)
        same(moves[first-2]['xyz'], moves[last-1]['xyz'], 'open contour', TIP)
        h = ring['depth_mm']
        if not layers or abs(h-layers[-1]['depth_mm']) >= ORIGIN:
            check(not layers or h > layers[-1]['depth_mm'], 'repeated or reordered side layer')
            layers.append(dict(depth_mm=h, first_goto=first, last_goto=last, rings=[],
                               entry_helix=connected_helix(first-2)))
        layer = layers[-1]
        if layer['rings']:
            check(layer['rings'][-1]['radius_mm'] < ring['radius_mm'], 'duplicate radial pass')
            for link in moves[layer['last_goto']:first-1]:
                check(not link['rapid'] and not link['arc'] and link['radial'] <= wall_radius+.0003,
                      'disconnected side passes')
                near(link['depth'], h, 'side link left layer', ORIGIN)
        layer['rings'].append(ring)
        layer['last_goto'] = last
    for layer in layers:
        wall = layer['rings'][-1]
        near(wall['radius_mm'], wall_radius, 'missing wall contour', .0003)
        layer['wall_gotos'] = [wall['first_goto'], wall['last_goto']]
        layer['wall_start_abs_mm'] = moves[wall['first_goto']-2]['xyz']
        layer['wall_end_abs_mm'] = moves[wall['last_goto']-1]['xyz']
    return dict(trajectory_link='matched', swept_coverage='unknown', native_segment_owner='unknown',
                declared_exit_mm=exit_mm, deepest_contour_mm=layers[-1]['depth_mm'],
                wall_centerline_radius_mm=wall_radius, layer_count=len(layers), rings=len(rings),
                concentric_arcs=sum(r['last_goto']-r['first_goto']+1 for r in rings),
                helical_entries=sum(t['entry_helix'] is not None for t in layers),
                all_operation_helices=sum(1 for m in moves if m['arc'] and m['arc']['kind'] == 'helix'),
                layers=layers)


def mill_load(block):
    lines = block.splitlines()
    i, load = one(((i, line) for i, line in enumerate(lines) if line.startswith(b'LOAD/TOOL,')),
                  'milling LOAD')
    check(re.fullmatch(rb'LOAD/TOOL,[0-9]+,ADJUST,[0-9]+', load)
          and not any(v.startswith(b'GOTO/') for v in lines[:i]), 'milling LOAD order')
    return load.decode('ascii')


def mill_signature(block, name, tool, expected_load):
    """Exact ordered motion lines. QC may add comments or change paint."""
    lines = block.splitlines()
    check(lines[0] == ('TOOL PATH/'+name+',TOOL,'+tool).encode('ascii') and
          lines[-1] == b'END-OF-PATH', 'wrong milling block identity')
    check(mill_load(block) == expected_load, 'different tool load or offset')
    records = [s for s in lines[1:-1] if not s.startswith((b'$$', b'PAINT/', b'LOAD/TOOL,'))]
    return sha256(b'\n'.join(records)).hexdigest()


def port_claim(job, feature, geom):
    """Check the workbench port-to-operation declaration separately from the CLSF."""
    if not job.get('web') or job['strategy'] != 'prismatic':
        raise Missing('not the indexed web route')
    port = one((v for v in job['ports'] if v['feature_id'] == feature), 'side port owner')
    check(job['confirmed'].get(feature) is True, 'unconfirmed port')
    same(port['center'], geom['entry'], 'port entrance')
    same(port['axis'], geom['axis'], 'port axis', AXIS)
    same(job['web']['side_axis'], geom['axis'], 'web axis', AXIS)
    near(port['diameter'], geom['diameter'], 'port diameter')
    # WorkbenchIndexed._port_records stores a reference, not a measured cut.
    near(port['exit_mm'], geom['depth']+.15, 'declared port exit')
    for other in job['ports']:
        if other is port:
            continue
        v = shift(vec(other['center']), geom['entry'], -1.)
        if math.hypot(*cross(unit(other['axis']), geom['axis'])) < AXIS and \
                math.hypot(*cross(v, geom['axis'])) < TIP:
            raise Missing('ambiguous coaxial port owner')
    return port


def wall_samples(root, state, geom):
    """These are points on the target wall. They are not cut or IPW samples."""
    table = read(root, 'samples.json', state['stock_steps']['samples_sha256'])
    points = table[str(geom['face_tag'])]
    if not points:
        raise Missing('no matching target wall samples')
    depths = []
    for row in points:
        delta = shift(vec(row[:3]), geom['entry'], -1.)
        depth = -dot(delta, geom['axis'])
        check(0. <= depth <= geom['depth'], 'sample outside bore length')
        radial = shift(delta, geom['axis'], depth)
        same(shift(radial, unit(row[3:]), geom['diameter']*.5), (0., 0., 0.), 'target wall or normal')
        depths.append(depth)
    return dict(count=len(depths), min_depth_mm=min(depths), max_depth_mm=max(depths))


def virtual_base_bounds(bounds, support, fixture):
    """Reconstruct WorkbenchP4.virtual_base only. No measured fixture is inferred."""
    check(unit(support) == Z and fixture['model'] == 'virtual_test_plate', 'not the +Z virtual plate')
    near(fixture['gap_mm'], 6., 'unsupported plate lift', AXIS)
    lo, hi = vec(bounds[:3]), vec(bounds[3:])
    check(all(x < y for x, y in zip(lo, hi)), 'invalid workpiece bounds')
    return ((lo[0]-10., lo[1]-10., lo[2]-16.), (hi[0]+10., hi[1]+10., lo[2]-6.))


def side_axis(axis):
    axis = unit(axis)
    if axis not in ((0., 1., 0.), (0., -1., 0.)):
        raise Missing('only +/-Y fixed-axis motion against +Z is supported')
    return axis[1]


def side_extrema(frame, arc, previous, current, plate, sign_y, flute):
    """Cardinal extrema over a directed local XY arc or helix.

    The rotation is a signed permutation for the supported axes. Local Z
    changes monotonically. First and last visits to each extremal angle are
    sufficient even for a helix of many turns. Keep rounded GOTO points too.
    """
    start, end = previous['local'], current['local']
    if not arc:
        return []
    center = arc['center']
    radius = number(arc['radius'])
    turns = number(arc['signed_turns'])
    check(radius > 0. and 0. < abs(turns) <= 10000., 'unresolved side sweep')
    near(arc['drop'], start[2]-end[2], 'helix drop', AXIS)
    near(center[2], end[2], 'helix terminal level', ORIGIN)
    theta = math.atan2(start[1]-center[1], start[0]-center[0])
    sign = 1. if turns > 0. else -1.
    samples = []
    for k in range(4):
        angle = k*math.pi*.5
        fraction = ((angle-theta)*sign/math.tau) % 1.
        count = math.floor(abs(turns)-fraction)
        if count < 0:
            continue
        visits = {0, count}
        # A middle turn can intersect the finite Y extent even if both
        # end turns miss. Solve for the first such visit, without sampling.
        y = previous['xyz'][1]
        dy = current['xyz'][1]-y
        if count > 1 and dy:
            a, b = sorted(((plate[0][1]-max(0., sign_y*flute)-y)/dy,
                           (plate[1][1]-min(0., sign_y*flute)-y)/dy))
            first = max(0, math.ceil(a*abs(turns)-fraction))
            if first <= count and first+fraction <= b*abs(turns):
                visits.add(first)
        for n in sorted(visits):
            t = (fraction+n)/abs(turns)
            loc = (center[0]+radius*math.cos(angle), center[1]+radius*math.sin(angle),
                   start[2]-arc['drop']*t)
            samples.append((t, absolute_point(frame, loc)))
    # Nominal endpoints at the stated radius may differ slightly from the
    # exported points rounded to four decimals.
    for t, q in ((0., start), (1., end)):
        angle = theta + math.tau*turns*t
        loc = (center[0]+radius*math.cos(angle), center[1]+radius*math.sin(angle), q[2])
        same(loc, q, 'arc end inconsistent with signed turns', .0003)
        samples.append((t, absolute_point(frame, loc)))
    return samples


def side_gap(box, plate, sign, start, end, radius):
    """Lower bound on separation of a coaxial cylinder and a finite plate.

    XZ is the disk plane. Positive requires a separating axis or an outside
    disk. A nonpositive lower bound alone is never an overlap witness.
    """
    a, b = box
    lo, hi = plate
    u, v = (start, end) if sign > 0. else (-end, -start)
    axial = max(lo[1]-b[1]-v, a[1]+u-hi[1])
    dx = max(0., lo[0]-b[0], a[0]-hi[0])
    dz = max(0., lo[2]-b[2], a[2]-hi[2])
    return max(axial, math.hypot(dx, dz)-radius)


def clipped_line(start, end, plate, sign, flute):
    """An interior witness where a line's disk centre is over the plate."""
    lo, hi = plate
    a, b = 0., 1.
    limits = ((lo[0], hi[0]), (lo[1]-max(0., sign*flute), hi[1]-min(0., sign*flute)))
    for p, q, (low, high) in zip(start, end, limits):
        if p == q:
            if not low <= p <= high:
                return None
            continue
        t, u = sorted(((low-p)/(q-p), (high-p)/(q-p)))
        a, b = max(a, t), min(b, u)
        if a > b:
            return None
    t = (a+b)*.5
    return t, tuple(p+(q-p)*t for p, q in zip(start, end))


def side_motion(path, layers, origin, axis, plate, flute, radius):
    """Summarize the whole path and the subset attributed by port_layers."""
    sign = side_axis(axis)
    check(number(flute) > 0. and number(radius) > 0., 'invalid flat end mill')
    o, rows = path['frame']
    expected = orientation([*o, *rows[0], *rows[1]], origin, axis)
    check(expected[1] == rows and all(x in (-1., 0., 1.) for r in rows for x in r),
          'unsupported side frame or reflection')
    moves = path['moves']
    if len(moves) < 2:
        raise Missing('no recorded motion')
    selected = set()
    for layer in layers:
        first, last = layer['first_goto'], layer['last_goto']
        helical = layer.get('entry_helix')
        if helical:
            check(helical['goto'] == first-1, 'disconnected entry range')
            first -= 1
        check(1 < first <= last <= len(moves) and first > max(selected, default=1), 'side range')
        selected.update(range(first, last+1))

    def empty():
        return dict(segments=0, lines=0, arcs=0, helices=0, rapids=0, lo=[math.inf]*3, hi=[-math.inf]*3,
                    candidate_gotos=[], tangent_lines=[], minimum=math.inf, contact=None)
    whole, inside = empty(), empty()
    for i, move in enumerate(moves):
        check(move['goto'] == i+1, 'missing or duplicate GOTO')
        same(move['xyz'], absolute_point(path['frame'], vec(move['local'])), 'incorrect ABS point', AXIS)
        if not i:
            check(not move['arc'], 'unknown first arc start')
            continue
        prev = moves[i-1]
        start, end = prev['xyz'], move['xyz']
        arc = move['arc']
        samples = [(0., start), (1., end)]
        if arc:
            samples.extend(side_extrema(path['frame'], arc, prev, move, plate, sign, flute))
        else:
            clipped = clipped_line(start, end, plate, sign, flute)
            if clipped is not None:
                samples.append(clipped)
        coords = list(zip(*(pt for _, pt in samples)))
        low, high = [min(c) for c in coords], [max(c) for c in coords]
        bound = side_gap((low, high), plate, sign, 0., flute, radius)
        kind = arc['kind'] if arc else 'line'
        targets = (whole, inside) if move['goto'] in selected else (whole,)
        for band in targets:
            band['segments'] += 1
            band[{'line':'lines', 'arc':'arcs', 'helix':'helices'}[kind]] += 1
            band['rapids'] += int(move['rapid'])
            for d in range(3):
                band['lo'][d] = min(band['lo'][d], low[d])
                band['hi'][d] = max(band['hi'][d], high[d])
            if bound < band['minimum']:
                band['minimum'] = bound
                band['limiting_segment'] = dict(goto=move['goto'], kind=kind, start_abs_mm=start, end_abs_mm=end,
                                                in_port=move['goto'] in selected)
            if bound > GEOM:
                continue
            for t, pt in samples:
                gap = side_gap((pt, pt), plate, sign, 0., flute, radius)
                if gap > GEOM:
                    continue
                if t == 1. and pt == end:
                    band['candidate_gotos'].append(move['goto'])
                if t == 0. and pt == start:
                    band['candidate_gotos'].append(prev['goto'])
                if not band['contact'] or gap < band['contact']['gap_mm']:
                    band['contact'] = dict(goto=move['goto'], fraction=t, center_abs_mm=pt,
                                           gap_mm=gap, kind=kind, in_port=move['goto'] in selected)
            if (not arc and abs(start[2]-radius-plate[1][2]) < GEOM and
                    abs(end[2]-radius-plate[1][2]) < GEOM and start != end and
                    all(side_gap((p, p), plate, sign, 0., flute, radius) <= GEOM for p in (start, end))):
                band['tangent_lines'].append(move['goto'])
    for band in (whole, inside):
        if not band['segments']:
            raise Missing('missing assigned side segments')
        check(math.isfinite(band['minimum']), 'nonfinite bound')
        band['candidate_gotos'] = sorted(set(band['candidate_gotos']))
    return whole, inside


def side_sections(tool, rec, slot):
    """Builder dimensions only. A tool length is not a measured stickout."""
    p = tool['parameters']
    check(tool['name'] == rec['tool'] and tool['source_id'] == rec['tool_id'] and
          tool['tag'] == slot and rec['kind'] == 'flat', 'unbound side tool')
    for key, field in (('d', 'TlDiameterBuilder'), ('radius', 'TlCor1RadBuilder'),
                       ('fl', 'TlFluteLnBuilder'), ('length', 'TlHeightBuilder')):
        near(p[field], rec[key], 'tool dimension '+key)
    d, flute, length = rec['d'], rec['fl'], rec['length']
    check(0. < flute <= length and d > 0. and rec['radius'] == 0., 'unsupported cutter envelope')
    parts = dict(flute=flute, length=length, diameter=d)
    try:
        meta = tool['source_metadata']
        assembly = tool['assembly']
        shank = number(p['TlShankDiaBuilder'])
        check(shank > 0. and meta['source_id'] == tool['source_id'] and assembly['shank'] is None,
              'unresolved shank profile')
        near(shank, meta['shank_diameter_mm'], 'source shank')
        near(shank, assembly['straight_shank_diameter_mm'], 'builder shank')
        parts['shank'] = dict(diameter=shank, policy=meta['shank_policy'])
    except ERRORS as exc:
        parts['shank_missing'] = str(exc)
    try:
        assembly = tool['assembly']
        holder = assembly['holder']
        check(assembly['ok'] is True and assembly['native_verified'] is True and
              assembly['builder_readback_matches'] is True, 'holder builder not confirmed')
        if number(holder['offset_mm']) != 0. or not holder['sections']:
            raise Missing('holder attachment not resolved')
        parts['holder_verified'] = tool.get('holder_verified') is True
        parts['persistence_verified'] = assembly.get('persistence_verified') is True
        prior = 0.
        sections = []
        for i, s in enumerate(holder['sections']):
            lower, upper, h, corner = [number(s[k]) for k in
                                       ('lower_diameter_mm', 'upper_diameter_mm', 'length_mm', 'corner_radius_mm')]
            check(s['index'] == i and min(lower, upper, h) > 0. and 0. <= corner <= min(lower, upper)/2.,
                  'invalid holder section')
            # FL <= stickout <= L in the archived assembly contract. Enclose
            # every placement in that interval. No physical attachment assumed.
            sections.append((number(flute+prior), number(length+prior+h), max(lower, upper)*.5))
            prior += h
        parts['holder'] = sections
    except ERRORS as exc:
        parts['holder_missing'] = str(exc)
    return parts


def component_bounds(band, plate, axis, parts):
    """Finite-volume lower bounds. A negative broad-phase result alone is inconclusive."""
    sign = side_axis(axis)
    box = band['lo'], band['hi']
    contact = band['contact']
    if contact is not None:
        flag = 'overlap_candidate' if contact['gap_mm'] < -GEOM else 'touch_candidate'
    elif band['minimum'] > GEOM:
        flag = 'positive_bound'
    else:
        flag = 'unresolved'
    cutter = dict(model_result=flag, diameter_mm=parts['diameter'], flute_mm=parts['flute'],
                  separation_bound_mm=band['minimum'], contact=contact,
                  contact_gotos=band['candidate_gotos'], tangent_line_end_gotos=band['tangent_lines'],
                  limiting_segment=band['limiting_segment'])
    shank = dict(physical_status='unknown')
    if 'shank' in parts:
        s = parts['shank']
        value = side_gap(box, plate, sign, parts['flute'], parts['length'], s['diameter']*.5)
        shank.update(model_result='positive_bound' if value > GEOM else 'unresolved',
                     separation_bound_mm=value, diameter_mm=s['diameter'], source=s['policy'],
                     axial_interval_mm=[parts['flute'], parts['length']])
    else:
        shank.update(model_result='unknown', reason=parts['shank_missing'])
    holder = dict(physical_status='unknown', persistence_verified=parts.get('persistence_verified'),
                  holder_verified=parts.get('holder_verified'))
    if 'holder' in parts:
        sections = [dict(index=i, axial_interval_mm=[a, b], radius_bound_mm=r,
                         separation_bound_mm=side_gap(box, plate, sign, a, b, r))
                    for i, (a, b, r) in enumerate(parts['holder'])]
        value = min(s['separation_bound_mm'] for s in sections)
        holder.update(model_result='conditional_bound' if value > GEOM else 'unresolved',
                      condition='zero offset and tip-to-holder distance between flute and tool length',
                      separation_bound_mm=value, sections=sections)
    else:
        holder.update(model_result='unknown', reason=parts['holder_missing'])
    return dict(segments=band['segments'], lines=band['lines'], arcs=band['arcs'], helices=band['helices'],
                rapid_segments=band['rapids'], tip_bounds_mm=box, cutting_edge=cutter,
                noncutting_shank=shank, holder=holder)


def support_check(group, rec, event, path, layers, station, slot, load):
    """Only the nominal virtual base. No claim about actual fixture or stock."""
    out = dict(physical_clearance='unknown', actual_guard_bounds='unknown',
               production_release=False, support=station['support'], guard_tag=event['guard_tag'])
    try:
        plan = group.plan
        b = plan['analysis']['bounds']
        check(plan['config']['setup_binding']['body']['bounds'] == b, 'different workpiece limits')
        fixture = group.state['fixture']
        check(group.current['fixture'] == fixture, 'fixture model changed')
        plate = virtual_base_bounds(b, station['support'], fixture)
        tool = one((t for t in group.state['tools'] if t['source_id'] == rec['tool_id']), 'side tool')
        p = tool['parameters']
        check(load == 'LOAD/TOOL,{},ADJUST,{}'.format(p['TlNumberBuilder'], p['TlAdjRegBuilder']),
              'tool register mismatch')
        parts = side_sections(tool, rec, slot)
        axis = unit(event['axis'])
        whole, port = side_motion(path, layers, group.origin, axis, plate, parts['flute'], parts['diameter']*.5)
        original = group.motion[rec['name']]
        common = None
        if original.get('backing') is not None:
            common = unit(original['backing']) == unit(station['support'])
        elif original.get('refixture') is True and unit(original['axis']) != unit(station['support']):
            common = False
        out.update(model='virtual_test_plate_from_part_bounds', nominal_plate_bounds_mm=plate,
                   source_motion={k: original.get(k) for k in ('axis','refixture','support_projection_mm',
                                  'plate_clearance_mm','holder_clearance_lower_bound_mm')},
                   source_motion_uses_common_support=common,
                   scope='exported tip paths, straight rapid chords, no unrecorded transfers or rotary sweeps',
                   whole_operation=component_bounds(whole, plate, axis, parts),
                   linked_port=component_bounds(port, plate, axis, parts))
    except ERRORS as exc:
        issue(out, exc)
    return out


def cardinal_axis(axis):
    """Index and sign for a cylinder aligned with an absolute coordinate axis."""
    u = unit(axis)
    if u.count(0.) != 2 or max(map(abs, u)) != 1.:
        raise Missing('line distance requires an explicit cardinal tool axis')
    return next((i, d) for i, d in enumerate(u) if d)


def line_minimum(start, end, axis, plate, low, high, radius):
    """Use the same finite-cylinder solver as the indexed support precheck."""
    from WorkbenchAccess import line_minimum as minimum
    return minimum(start, end, axis, plate, low, high, radius)


def line_distances(path, origin, axis, plate, parts, requested=None):
    """Keep every interpolation type distinct. Never connect across a CIRCLE."""
    cardinal_axis(axis)
    o, rows = path['frame']
    check(orientation([*o, *rows[0], *rows[1]], origin, axis) == (o, rows)
          and all(x in (-1., 0., 1.) for row in rows for x in row),
          'line frame missing, tilted or reflected')
    moves = path['moves']
    if len(moves) < 2:
        raise Missing('no bounded line pair')
    if requested is not None:
        check(type(requested) is int and 1 <= requested <= len(moves), 'invalid GOTO endpoint')
    curves = {k: dict(status='unknown', count=0, reason='continuous curve not evaluated')
              for k in ('arc', 'helix')}
    bands = {k: dict(count=0, stationary=0) for k in ('rapid', 'feed')}
    sections = {'cutting_edge': (0., parts['flute'], parts['diameter']*.5)}
    if 'shank' in parts and parts['length'] > parts['flute']:
        sections['noncutting_shank'] = (parts['flute'], parts['length'], parts['shank']['diameter']*.5)
    out = dict(gotos=len(moves), first_approach='unknown', last_departure='unknown',
               controller_rapid_interpolation='unknown', curves=curves, lines=bands,
               nominal_sections={k: dict(axial_interval_mm=[u, v], radius_mm=r)
                                 for k, (u, v, r) in sections.items()})
    if 'noncutting_shank' in sections:
        out['nominal_sections']['noncutting_shank']['source'] = parts['shank']['policy']
    for i, m in enumerate(moves):
        check(m['goto'] == i+1 and type(m['rapid']) is bool and
              absolute_point(path['frame'], vec(m['local'])) == vec(m['xyz']), 'line position or index')
        if not i:
            check(m['arc'] is None, 'unknown first arc start')
            if requested == 1:
                out['requested'] = dict(goto=1, status='unknown', reason='no recorded start')
            continue
        prev = moves[i-1]
        key = dict(start_goto=i, end_goto=i+1, start_abs_mm=prev['xyz'], end_abs_mm=m['xyz'])
        if m['arc'] is not None:
            kind = m['arc']['kind']
            check(kind in curves and not m['rapid'], 'unresolved interpolation')
            curves[kind]['count'] += 1
            if requested == i+1:
                out['requested'] = dict(**key, kind=kind, status='unknown', reason=curves[kind]['reason'])
            continue
        kind = 'rapid' if m['rapid'] else 'feed'
        band = bands[kind]
        band['count'] += 1
        band['stationary'] += int(m['xyz'] == prev['xyz'])
        if requested == i+1:
            out['requested'] = dict(**key, kind=kind)
        for part, section in sections.items():
            witness = line_minimum(prev['xyz'], m['xyz'], axis, plate, *section)
            if requested == i+1:
                out['requested'][part] = witness
            data = band.setdefault(part, dict(contact_candidate_end_gotos=[]))
            if witness['distance_mm'] <= GEOM:
                data['contact_candidate_end_gotos'].append(i+1)
            if 'nearest' not in data or witness['distance_mm'] < data['nearest']['distance_mm']:
                data['nearest'] = dict(**key, **witness)
    for band in bands.values():
        if not band['count']:
            band.update(status='unknown', reason='no recorded line pair of this type')
    return out


class Batch:
    def __init__(self, root, plan, current_sha256):
        self.root = root
        self.plan = plan
        self.current = c = read(root, 'current.json', current_sha256)
        self.state = a = read(root, 'stages.json', c['stages_sha256'])
        self.job = m = a['multiside']
        self.origin = source_origin(plan, c, m)
        self.body = plan['analysis']['body_tag']
        check(c['prepath_sha256'] == a['prepath_sha256'], 'prepath digest binding')
        pre = read(root, 'prepath.json', c['prepath_sha256'])
        audit = read(root, 'current_full/checks.json', c['replay']['sha256'])
        self.checks = audit['checks']
        self.names = names = a['operations']
        check(names and len(set(names)) == len(names) and names == c['operations'] == audit['expected']
              == [q['record']['name'] for q in pre['items']] and set(self.checks) == set(names),
              'operation order or inventory')
        self.records = {q['record']['name']: q['record'] for q in pre['items']}
        final = a['final_verification']
        check(final in ('cleanup', 'original', 'before', 'after'), 'unknown final path')
        result = a[final]
        self.motion = result['motion']['operations']
        raw = read(root, 'before_labels.cls', result['clsf_sha256'])
        check(raw == read(root, final+'.cls', result['clsf_sha256']), 'final path changed')
        self.blocks = program(raw, names)
        # The same milling path can also own walls. An explicit drill operation
        # has just one native owner and may not be lent to another hole.
        claimed = [name for row in m['holes'] for name in m['links'][row['feature_id']]]
        native = [ev['name'] for r in a['rows'] for ev in r['native']]
        intended = [n for n, rec in self.records.items() if rec['subtype'] in
                    ('SPOT_DRILLING', 'SPOT_FACING', 'DRILLING')]
        check(Counter(claimed) == Counter(native) == Counter(intended), 'missing or reused drill')
        check(Counter(v['feature_id'] for v in a['rows']) == Counter(v['feature_id'] for v in m['holes']),
              'feature rows')
        self.claim_count = Counter(n for names in m['links'].values() for n in names)

    def mill_evidence(self, name, geom, event, port, path):
        rec, chk = self.records[name], self.checks[name]
        web = self.job['web']
        rough = name == 'ROUGH_SIDE'
        allowance = number(web['allowance']) if rough else 0.
        check(rec['kind'] == 'flat' and rec['subtype'] == 'CAVITY_MILL' and
              rec['builder'] == event['native_builder'] == 'CavityMillingBuilder' and
              event['retained'] is True and not event['face_tags'] and
              rec['tool_id'] == event['tool'] == self.job['cuts'][rec['source_name']]['selected_id'],
              'unbound web milling tool or event')
        if rough:
            check(rec['source_name'] == web['rough_tool'] and allowance > 0., 'web rough cutter')
        near(event.get('rough_allowance_mm', 0.), allowance, 'web allowance')
        for key in ('floor_stock', 'wall_stock', 'allowance'):
            near(rec[key], allowance, 'milling stock '+key)
        pos = self.names.index(name)
        measure = self.state['index_measurement']
        for idx, tag in ((2, 'tool_tags'), (3, 'geometry_tags')):
            parent = chk['parents'][idx]
            ident = positive_tag(measure[tag][pos])
            check(chk['parent_readback'][idx] == [parent, ident, parent, ident], 'QC parent '+tag)
        check(chk['verified'] is True and chk['passed'] is True and chk['import_code'] == 0 and
              chk['matched'] is True and chk['path_unchanged'] is True and chk['cycle'] is None and
              chk['source_sha256'] == chk['after_sha256'] == chk['original_clsf'] and
              chk['motions'] == len(path['moves']), 'milling path or independent readback')
        load = mill_load(self.blocks[name])
        digest = mill_signature(self.blocks[name], name, rec['tool'], load)
        if rough:
            raw = read(self.root, 'original.cls', self.state['original']['clsf_sha256'])
            original = program(raw, self.state['original_operations'])
            check(mill_signature(original[name], name, rec['tool'], load) == digest, 'original rough motion')
        for suffix in ('source', 'before', 'verification', 'returned', 'after'):
            stamp = chk['original_clsf'] if suffix == 'before' else chk[suffix+'_sha256']
            data = read(self.root, 'current_full/'+name+'_'+suffix+'.cls', stamp)
            op = 'QC_'+name if suffix in ('verification', 'returned') else name
            check(mill_signature(data, op, rec['tool'], load) == digest, 'different '+suffix+' milling motion')
        layers = port_layers(path, geom, rec, port['exit_mm'])
        station = one((s for s in self.current['stations'] if name in s['operations']), 'fixture owner')
        review = one((s for s in self.current['station_review'] if name in s['operations']), 'station')
        check(chk['parents'][0] == station['id'] and station['ordinal'] == review['station']
              and station['support'] == review['support'], 'wrong station program or support')
        support = support_check(self, rec, event, path, layers['layers'], station, measure['tool_tags'][pos], load)
        return dict(feature_id=port['feature_id'], face_tag=geom['face_tag'], ordinal=pos+1,
                    role='rough' if rough else 'finish', axis=geom['axis'], tool=rec['tool'],
                    tool_diameter_mm=rec['d'], stock_mm=allowance, msys_origin=path['frame'][0],
                    msys_rows=path['frame'][1], geometry_tag=measure['geometry_tags'][pos],
                    tool_tag=measure['tool_tags'][pos], load=load, station=station['id'], support=station['support'],
                    guard_tag=event['guard_tag'], support_clearance='unknown', support_check=support,
                    motion_sha256=digest, source_sha256=chk['source_sha256'],
                    returned_sha256=chk['returned_sha256'], **layers)

    def paths(self, name, geom, event, *, port=None):
        """Compare the program, retained single operation and independent re-import/export."""
        rec, chk, axis = self.records[name], self.checks[name], geom['axis']
        station = one((s for s in self.current['station_review'] if name in s['operations']), 'station')
        mount = one((s for s in self.job['fixtures'] if s['axis'] == station['axis']), 'fixture')
        same(station['axis'], axis, 'station axis', AXIS)
        check(mount['support'] == station['support'] and mount['station'] == station['station'] and
              positive_tag(mount['guard_tag']) == station['guard_tag'] == event['guard_tag'] and
              chk['guard_tags'] == [event['guard_tag']] and chk['part_tags'] == [self.body], 'part or support')
        same(event['axis'], axis, 'operation axis', AXIS)
        check(chk['source'] == name and chk['parents'][2] == rec['tool'], 'check owner')
        mill = port is not None
        check(mill == ('segment' not in event), 'milling and drilling evidence mixed')
        path = {} if mill else None
        pts, arcs = trace(self.blocks[name], name, rec, self.origin, geom, milling=mill, path=path)
        motion = self.motion[name]
        same(motion['axis'], axis, 'readback axis', AXIS)
        check(len(pts) == motion['points'], 'GOTO count')
        if mill:
            # The independent program and QC paths must agree even outside
            # the bore. Only the matched contours are assigned to this port.
            proof = self.mill_evidence(name, geom, event, port, path)
            inside = [d for _, d, r in pts if r <= geom['diameter']*.5 and d >= 0.]
            return dict(name=name, status='unknown', shared=self.claim_count[name] > 1,
                        goto_count=len(pts), circle_count=arcs, endpoints_in_axial_projection=len(inside),
                        max_inward_mm=max(inside, default=None), **proof)
        same(event['setup_axis'], axis, 'setup axis', AXIS)
        seg = event['segment']
        if tuple(mount['support']) != tuple(axis):
            same(seg['backing'], mount['support'], 'backing', AXIS)
        check(self.claim_count[name] == 1 and chk['source_sha256'] == event['clsf_sha256']
              == chk['after_sha256'] == chk['original_clsf'] and
              chk['matched'] is True and chk['path_unchanged'] is True, 'unbound drill path')
        check(chk['import_code'] == 0 and chk['verified'] is True and chk['passed'] is True and
              all(motion[k] is True for k in ('ptp_match', 'axis_match', 'reached')),
              'conflicting motion evidence')
        summary = tip_path(pts, geom, seg, rec)
        for suffix in ('source', 'verification', 'returned', 'after'):
            blob = read(self.root, 'current_full/'+name+'_'+suffix+'.cls', chk[suffix+'_sha256'])
            if suffix == 'source':
                check(blob == read(self.root, name+'_0.cls', event['clsf_sha256']), 'retained path')
            op = 'QC_'+name if suffix in ('verification', 'returned') else name
            reference, _ = trace(blob, op, rec, self.origin, geom)
            check(reference == pts, suffix+' tip trace differs')
        cycle = event['motion_readback']
        check(cycle == chk['cycle'] == motion['single_moves'] and cycle['source'] == 'NX SingleMoves'
              and cycle['return_verified'] is True and chk['motions'] == 5, 'cycle readback')
        same(cycle['axis'], axis, 'cycle axis', AXIS)
        near(cycle['clear'], seg['approach_mm'], 'approach')
        near(cycle['feedto'], -seg['depth'], 'feed depth')
        near(motion['target_mm'], seg['depth'], 'tip target')
        near(motion['reach_mm'], summary['travel_from_rim_mm'], 'measured reach', TIP)
        return dict(name=name, status='matched', role=rec['subtype'], **summary)

    def replay(self, item, geom, milling):
        key, axis = item['feature_id'], geom['axis']
        names = self.job['links'][key]
        copies = self.job['large'] if milling else self.job['holes']
        saved = one((v for v in copies if v['feature_id'] == key), 'saved hole')
        for k in ('kind', 'face_tags', 'dimensions'):
            check(saved[k] == item[k], 'saved hole '+k)
        if milling:
            port = port_claim(self.job, key, geom)
            if not names:
                raise Missing('missing milling owners')
            # The rough/finish boundary is defined by WorkbenchWeb.check_chain.
            check(names == ['ROUGH_SIDE', 'FINISH_SIDE'], 'invalid milling owners or order')
            pos = self.names.index(names[0])
            check(self.names[pos:pos+2] == names and self.state['original_operations'] == self.names[:pos+1],
                  'cross-operation side boundary')
            samples = wall_samples(self.root, self.state, geom)
            result = []
            for n in names:
                try:
                    event = one((q for q in self.state['auxiliary'] if q['name'] == n), 'shared milling operation')
                    result.append(dict(self.paths(n, geom, event, port=port), target_wall=samples))
                except ERRORS as exc:
                    pending = dict(name=n, trajectory_link='unknown', swept_coverage='unknown')
                    issue(pending, exc)
                    result.append(pending)
            if all(op['trajectory_link'] == 'matched' for op in result):
                rough, finish = result
                check(all(rough[k] == finish[k] for k in ('station', 'support', 'guard_tag',
                                                            'geometry_tag', 'msys_origin', 'msys_rows')),
                      'rough and finish coordinate parents differ')
            return result
        row = one((v for v in self.state['rows'] if v['feature_id'] == key), 'native row')
        check(row['status'] == 'PATH' and row['kind'] == item['kind'] and
              row['face_tags'] == item['face_tags'] and row['dimensions'] == item['dimensions'],
              'native hole identity')
        same(row['axis'], axis, 'row axis', AXIS)
        base = one(row['segments'], 'source segment')
        same(base['center'], geom['entry'], 'source center')
        same(base['axis'], axis, 'source axis', AXIS)
        near(base['depth'], geom['depth'], 'source depth')
        near(base['diameter'], geom['diameter'], 'source diameter')
        check(base['face_tag'] == geom['face_tag'], 'source face')
        roles = ['SPOT_FACING' if geom['kind'] in OBLIQUE else 'SPOT_DRILLING', 'DRILLING']
        check(names == [n['name'] for n in row['native']] and
              [v['subtype'] for v in row['stages']] == roles and len(names) == 2 and
              self.names.index(names[0]) < self.names.index(names[1]), 'spot and drill sequence')
        output = []
        for i, native in enumerate(row['native']):
            name = native['name']
            rec = self.records[name]
            ev = one((e for e in native['attempts'] if e['retained'] is True), 'retained attempt')
            target = one(native['targets'], 'target')
            check(native['status'] == 'CHECKED' and ev['name'] == name and
                  native['index'] == ev['index'] == i+1 and
                  ev['stage'] == native['stage'] == row['stages'][i] and
                  rec['subtype'] == roles[i] and ev['native_feature']['face_tag'] == geom['face_tag'] and
                  target['tool']['selected_id'] == ev['tool'] == rec['tool_id'], 'native attempt or tool')
            check(all(ev['segment'][k] == target['segment'][k]
                      for k in ('face_tag', 'center', 'axis', 'depth', 'diameter')), 'planned target')
            try:
                output.append(self.paths(name, geom, ev))
            except (OSError, Missing, KeyError) as exc:
                # Keep the other operation's independent evidence. Neither
                # operation can confer its check on the missing sibling.
                pending = dict(name=name, role=rec['subtype'])
                issue(pending, exc)
                output.append(pending)
        return output


ERRORS = (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError, ArithmeticError)


def shared_mouth(holes, g):
    """Two different feature IDs cannot borrow a common face or entrance.

    A plane can carry many distinct holes. Spot and drill for one hole
    deliberately share one feature. Neither case is ambiguous.
    """
    return sum(q['face_tag'] == g['face_tag'] or math.dist(q['entry'], g['entry']) < GEOM
               for q in holes) > 1


def issue(row, exc):
    row['status'] = 'unknown' if isinstance(exc, (Missing, OSError, KeyError)) else 'review'
    row['reason'] = type(exc).__name__+': '+str(exc)


def audit(directory, plan_sha256, current_sha256, *, side_support=False):
    """Keep each original bore in the denominator, even on incomplete evidence."""
    result = dict(status='unknown', production_release=False, machine_safety='unknown',
                  scope='explicit hole tips and side contours, no material or swept-volume verification',
                  plan_sha256=plan_sha256, current_sha256=current_sha256, holes=[])
    rows = result['holes']
    try:
        root = Path(directory).resolve(strict=True)
        plan = read(root, 'plan.json', plan_sha256)
        items = [v for v in plan['process_lookup']['items'] if v['kind'].endswith('_bore')]
        rows.extend(dict(feature_id=v['feature_id'], kind=v['kind'], status='unknown', operations=[])
                    for v in items)
        result['holes_expected'] = len(items)
        result['holes_matched'] = 0
        check(items and len({v['feature_id'] for v in items}) == len(items), 'empty or duplicate feature IDs')
        group = Batch(root, plan, current_sha256)
        result.update(source_status=group.current['status'], mcs_origin=group.origin,
                      stages_sha256=group.current['stages_sha256'],
                      clsf_sha256=group.state[group.state['final_verification']]['clsf_sha256'],
                      total_program_operations=len(group.names))
        assign = group.job['holes'] + group.job['large']
        counts = Counter(x['feature_id'] for x in assign)
        check(counts == Counter(x['feature_id'] for x in items), 'hole inventory changed')
        large = {x['feature_id'] for x in group.job['large']}
        if side_support:
            result.update(scope='side-milling support geometry only, no drill replay or physical release',
                          drilling_skipped=True)
        for item, row in zip(items, rows, strict=True):
            if side_support and item['feature_id'] not in large:
                row['reason'] = 'not run in side-support mode'
                continue
            try:
                row['geometry'] = bore(plan, item)
            except ERRORS as exc:
                issue(row, exc)
        geometries = [q['geometry'] for q in rows if 'geometry' in q]
        for item, row in zip(items, rows, strict=True):
            mill = item['feature_id'] in large
            row['method'] = 'milling' if mill else 'drilling'
            if mill:
                row.update(trajectory_link='unknown', swept_coverage='unknown')
            if 'geometry' not in row:
                continue
            try:
                geom = row['geometry']
                if shared_mouth(geometries, geom):
                    raise Missing('nonunique entrance ownership')
                row['operations'] = group.replay(item, geom, mill)
                if mill:
                    linked = all(o['trajectory_link'] == 'matched' for o in row['operations'])
                    row['trajectory_link'] = 'matched' if linked else 'unknown'
                    if any(o['status'] == 'review' for o in row['operations']):
                        row['status'] = 'review'
                    row['reason'] = ('shared paths lack native per-segment ownership and stock sweep'
                                     if linked else 'incomplete milling trajectory evidence')
                elif any(s['status'] != 'matched' for s in row['operations']):
                    row['reason'] = 'missing operation evidence'
                else:
                    row['status'] = 'matched'
            except ERRORS as exc:
                issue(row, exc)
        drills = [q for q in rows if q['method'] == 'drilling']
        moves = [o for q in drills for o in q['operations'] if o['status'] == 'matched']
        result.update(holes_matched=sum(q['status'] == 'matched' for q in rows),
                      drilling_holes_expected=len(drills), drilling_operations_expected=2*len(drills),
                      drilling_operations_matched=len(moves),
                      drill_points=sum(len(o['tip_abs_mm']) for o in moves),
                      max_tip_error_mm=max((o['max_error_mm'] for o in moves), default=None))
        if any(q['status'] == 'review' for q in rows):
            result['status'] = 'review'
        elif result['holes_matched'] == len(rows):
            result['status'] = 'matched'
    except ERRORS as exc:
        issue(result, exc)
    return result


def bind_reopened(group, run, report, reopened, plan_sha256, current_sha256):
    """Bind the *reopened* trial, without borrowing a later regeneration result."""
    c, saved, r = group.current, report['inputs'], report['reopened']
    source = run['saved_sha256']
    check(run['complete'] is True and run['stage'] == 'verify' and re.fullmatch('[a-f0-9]{64}', source)
          and report['source_sha256'] == source and run['replay'] == c['replay'], 'saved part or run')
    same(run['origin'], group.origin, 'run MCS origin', AXIS)
    check(all(report[k] is True for k in ('input_unchanged', 'copy_unchanged', 'receipts_unchanged'))
          and r['passed'] is True and r['clsf_equal'] is True and r['length_changes'] == [],
          'unverified reopened trial')
    check(report['production_release'] is False and c['production_release'] is False and
          report['prior_status'] == c['status'] and report['strategy'] == group.job['strategy']
          and report['stations'] == c['stations'] and report['program'] == c['program'],
          'reopen station or source status')
    check(run['operations'] == group.names == report['operations'] == r['order'] and
          set(r['checks']) == set(group.names) == set(c['labels']) and
          len(set(c['labels'].values())) == len(group.names), 'reopened order or identity')
    final = group.state['final_verification']
    native = group.state[final]['clsf_sha256']
    # The four-argument read-only journal does not load the plan. In that
    # mode require both independently pinned copies and keep the missing
    # reopening reference explicit. A density journal always reads the plan.
    plan_reference = 'unknown'
    if 'plan.json' in saved:
        check(saved['plan.json'] == plan_sha256, 'different reopened plan')
        plan_reference = 'matched'
    else:
        if not (report.get('regenerate_requested') is False and report.get('passed') is True
                and 'regenerated' not in report and 'density' not in report and not report.get('error')):
            raise Missing('plan not recorded by extended recheck')
        check(read(group.root.parents[2], 'plan.json', plan_sha256) == group.plan,
              'saved trial and report plans differ')
    check(saved['current.json'] == current_sha256 and
          saved['stages.json'] == c['stages_sha256'] and saved['prepath.json'] == c['prepath_sha256']
          and saved['parameters.json'] == c['parameters_sha256']
          and saved['before_labels.cls'] == saved[final+'.cls'] == native, 'different reopen inputs')
    check(report['encoding'] == c['label_encoding'] == 'gb18030' and
          r['clsf_sha256'] == saved['named.cls'] == c['named_cls_sha256'] == sha256(reopened).hexdigest()
          and reopened == read(group.root, 'named.cls', c['named_cls_sha256']), 'different reopened CLS')
    # Only restore each header's known operation label in memory. No whitespace
    # folding, changing an axis, or ignoring a RAPID, LOAD or intervening record.
    expected = []
    for name in group.names:
        label = c['labels'][name]
        check(label == r['checks'][name]['label'] and label and not any(k in label for k in '\r\n,'),
              'reopened label')
        prefix = ('TOOL PATH/'+name+',TOOL,').encode('ascii')
        check(group.blocks[name].startswith(prefix), 'native header')
        expected.append(('TOOL PATH/'+label+',TOOL,').encode('gb18030')+group.blocks[name][len(prefix):])
    check(b''.join(expected) == reopened, 'unexpected difference from native program')
    return dict(source_sha256=source, native_sha256=native, reopened_sha256=r['clsf_sha256'],
                plan_in_reopening=plan_reference,
                status='matched', operations=len(group.names), prior_status=c['status'])


def line_load(group, name, station, slot):
    """Distinguish an explicit program LOAD from an independently exported one."""
    block = group.blocks[name]
    if any(row.startswith(b'LOAD/') for row in block.splitlines()):
        return mill_load(block), 'program'
    pos = group.names.index(name)
    if not pos:
        raise Missing('no initial LOAD')
    prev = group.names[pos-1]
    before, rec = group.records[prev], group.records[name]
    check(prev in station['operations'] and before['tool_id'] == rec['tool_id'] and
          before['tool'] == rec['tool'] and group.state['index_measurement']['tool_tags'][pos-1] == slot,
          'no adjacent matching tool')
    check(group.blocks[prev].splitlines()[0] == ('TOOL PATH/'+prev+',TOOL,'+rec['tool']).encode('ascii'),
          'previous tool header')
    chk = group.checks[name]
    check(chk['source_sha256'] == chk['original_clsf'] == chk['after_sha256'] and
          chk['import_code'] == 0 and chk['cycle'] is None, 'unverified standalone LOAD')
    standalone = read(group.root, 'current_full/'+name+'_source.cls', chk['source_sha256'])
    load = mill_load(standalone)
    check(load == mill_load(group.blocks[prev]) and
          b''.join(row for row in standalone.splitlines(keepends=True)
                   if row.rstrip(b'\r\n') != load.encode('ascii')) == block,
          'adjacent LOAD or standalone motion mismatch')
    return load, 'standalone_and_previous'


def line_operation(group, report, name, requested=None):
    """Use the signed operation axis for the tool and the station for the base."""
    c, a = group.current, group.state
    pos = group.names.index(name)
    rec, chk, motion = group.records[name], group.checks[name], group.motion[name]
    native = report['reopened']['checks'][name]
    event = one((e for e in a['auxiliary'] if e['name'] == name), 'milling event')
    station = one((s for s in c['stations'] if name in s['operations']), 'workholding station')
    reviews = c['station_review']
    review = one((s for s in reviews if name in s['operations']), 'operation orientation')
    axis, support = unit(event['axis']), unit(station['support'])
    j, sign = cardinal_axis(axis)
    check(axis == unit(review['axis']) == unit(motion['axis']), 'tool axis differs from export')
    mount = one((m for m in group.job['fixtures'] if unit(m['axis']) == axis), 'tool setup')
    guard = positive_tag(event['guard_tag'])
    shared = [s for s in reviews if s['station'] == station['ordinal']]
    check(station['ordinal'] == review['station'] == mount['station'] and
          Counter(n for s in shared for n in s['operations']) == Counter(station['operations']) and
          all(unit(s['support']) == support and s['guard_tag'] == guard for s in [*shared, mount]) and
          all(unit(m['support']) == support and m['guard_tag'] == guard for m in group.job['fixtures']
              if m['station'] == station['ordinal']), 'shared station or support differs')
    check(chk['guard_tags'] == [guard] and chk['part_tags'] == [group.body] and
          chk['parents'][0] == station['id'] and chk['parents'][2] == rec['tool'] and
          chk['source'] == name and chk['verified'] is True and chk['passed'] is True and
          chk['matched'] is True and chk['path_unchanged'] is True, 'original tool or guard owner')
    for idx, tags in ((2, 'tool_tags'), (3, 'geometry_tags')):
        tag = positive_tag(a['index_measurement'][tags][pos])
        check(chk['parent_readback'][idx] == [chk['parents'][idx], tag]*2, 'parent '+tags)
    b = group.plan['analysis']['bounds']
    check(group.plan['config']['setup_binding']['body']['bounds'] == b and
          c['fixture'] == a['fixture'], 'plate source or part bounds')
    plate = virtual_base_bounds(b, support, c['fixture'])
    step = c['fixed_axis']['steps'][pos]
    check(step['name'] == name and step['axis'].replace('−', '-') == ('+' if sign > 0 else '-')+'XYZ'[j],
          'fixed axis step')
    check(native['valid'] is True and native['tool'] == rec['tool'] and
          native['tool_id'] == event['tool'] == rec['tool_id'] and event['retained'] is True and
          native['builder'] == event['native_builder'] == rec['builder'] == 'CavityMillingBuilder'
          and rec['subtype'] == 'CAVITY_MILL', 'unbound reopened milling tool')
    near(native['length'], native['expected_length'], 'reopened reference length')
    near(native['length'], event['length'], 'reopened operation length')
    tool = one((t for t in a['tools'] if t['source_id'] == rec['tool_id']), 'operation tool')
    slot = positive_tag(a['index_measurement']['tool_tags'][pos])
    parts = side_sections(tool, rec, slot)
    p = tool['parameters']
    block = group.blocks[name]
    load, load_source = line_load(group, name, station, slot)
    check(native['number'] == step['number'] == p['TlNumberBuilder'] and
          load == 'LOAD/TOOL,{},ADJUST,{}'.format(p['TlNumberBuilder'], p['TlAdjRegBuilder']),
          'tool number or register')
    near(parts['diameter'], step['diameter_mm'], 'step diameter')
    path = {}
    # The projection reference for these whole operations is the MCS origin.
    # Distance uses the transformed ABS points, never a bore or tip projection.
    trace(block, name, rec, group.origin, dict(axis=axis, entry=group.origin),
          milling=True, path=path, cardinal_only=True)
    check(len(path['moves']) == motion['points'] == chk['motions'], 'motion inventory')
    result = line_distances(path, group.origin, axis, plate, parts, requested)
    return dict(station=station['id'], support=support, guard_tag=guard, axis=axis,
                geometry_tag=a['index_measurement']['geometry_tags'][pos], label=native['label'],
                tool=rec['tool'], tool_tag=slot, load=load, load_source=load_source,
                msys_origin=path['frame'][0], msys_rows=path['frame'][1],
                nominal_plate_bounds_mm=plate, axis_transform='matched',
                archived_plate_clearance_mm=motion.get('plate_clearance_mm'),
                archived_support_projection_mm=motion.get('support_projection_mm'),
                archived_refixture=motion.get('refixture'), **result)


def line_audit(directory, plan_sha256, current_sha256, reopen_dir, run_sha256, reopen_sha256,
               line_at=None):
    """Offline only. The reread, nominal line evidence and physical checks are separate."""
    result = dict(status='unknown', machine_safety='unknown', production_release=False,
                  scope='nominal finite cylinders vs virtual +Z plate on exported feed and rapid lines',
                  plan_sha256=plan_sha256, current_sha256=current_sha256,
                  run_sha256=run_sha256, reopen_sha256=reopen_sha256,
                  reopening=dict(status='unknown'), operations=[])
    try:
        root, reopen = Path(directory).resolve(strict=True), Path(reopen_dir).resolve(strict=True)
        check(root.parent.name == 'Current' and root.parent.parent.name == 'reports', 'trial report layout')
        plan = read(root, 'plan.json', plan_sha256)
        group = Batch(root, plan, current_sha256)
        mills = [n for n in group.names if group.records[n]['subtype'] == 'CAVITY_MILL']
        result.update(mcs_origin=group.origin, operations_expected=len(group.names),
                      milling_expected=len(mills), milling_evaluated=0,
                      not_evaluated=[n for n in group.names if n not in mills])
        check(mills and Counter(mills) == Counter(e['name'] for e in group.state['auxiliary']),
              'unsupported milling inventory')
        for name in mills:
            result['operations'].append(dict(name=name, ordinal=group.names.index(name)+1,
                status='unknown', axis_transform='unknown', actual_guard_bounds='unknown',
                physical_clearance='unknown', swept_coverage='unknown',
                physical_components=dict(cutting_edge='unknown', noncutting_shank='unknown',
                                         holder='unknown', stickout='unknown')))
        if line_at is not None:
            check(line_at[0] in mills, 'requested operation not in milling inventory')
        run = read(root.parents[2], 'run.json', run_sha256)
        report = read(reopen, 'report.json', reopen_sha256)
        result['source_recheck'] = dict(overall_passed=report.get('passed'),
            reopened_passed=report.get('reopened', {}).get('passed'),
            density_flags={k: x.get('flags') for k, x in report.get('density', {}).items()},
            error=(report.get('error') or '').strip().splitlines()[-1:])
        raw = read(reopen, 'reopened.cls', report['reopened']['clsf_sha256'])
        result['reopening'] = bind_reopened(group, run, report, raw, plan_sha256, current_sha256)
        for row in result['operations']:
            try:
                name = row['name']
                requested = int(line_at[1]) if line_at and name == line_at[0] else None
                row.update(line_operation(group, report, name, requested))
                result['milling_evaluated'] += 1
            except ERRORS as exc:
                issue(row, exc)
        if any(row['status'] == 'review' for row in result['operations']):
            result['status'] = 'review'
        evaluated = [row for row in result['operations'] if 'lines' in row]
        if evaluated:
            result['nominal_counts'] = {
                kind: sum(row[category][kind]['count'] for row in evaluated)
                for category, kinds in (('lines', ('feed', 'rapid')), ('curves', ('arc', 'helix')))
                for kind in kinds}
    except ERRORS as exc:
        issue(result, exc)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('directory', type=Path)
    ap.add_argument('--plan-sha256', required=True, help='independently recorded source plan SHA-256')
    ap.add_argument('--current-sha256', required=True, help='independently recorded receipt SHA-256')
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--side-support', action='store_true', help='only replay linked side milling and nominal support')
    mode.add_argument('--line-distance', metavar='REOPEN_CHECK', help='check directory with report.json and reopened.cls')
    ap.add_argument('--run-sha256', help='digest of the saved trial run.json')
    ap.add_argument('--reopen-sha256', help='digest of the reopening report.json')
    ap.add_argument('--line-at', nargs=2, metavar=('OPERATION', 'END_GOTO'),
                    help='include a witness for one recorded move in line-distance mode')
    args = ap.parse_args(argv)
    if args.line_distance is not None:
        if not args.run_sha256 or not args.reopen_sha256:
            ap.error('--line-distance requires --run-sha256 and --reopen-sha256')
        result = line_audit(args.directory, args.plan_sha256, args.current_sha256,
                            args.line_distance, args.run_sha256, args.reopen_sha256, args.line_at)
    else:
        if args.run_sha256 or args.reopen_sha256 or args.line_at:
            ap.error('reopened trial options require --line-distance')
        result = audit(args.directory, args.plan_sha256, args.current_sha256, side_support=args.side_support)
    print(json.dumps(result, indent=2, allow_nan=False))
    return {'matched': 0, 'review': 1, 'unknown': 2}[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
