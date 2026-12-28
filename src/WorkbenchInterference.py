"""Conservative check of one exported metric, fixed-axis CLSF against bound guard boxes.

This is a diagnostic for one replay, never fixture, machine or stock certification.
Distances are signed L-infinity separations of enclosing boxes. A box overlap
is a reason to inspect the shapes, not a claim of solid-solid penetration.
"""
from fractions import Fraction
import hashlib
import json
import math
import re


def pending(reason, expected=None):
    return dict(status='REVIEW_REQUIRED', reasons=[reason], fixture_verified=False,
                solid_collision_verified=False, production_release=False,
                physical_assembly_verified=False, physical_fixture_status='UNVERIFIED',
                segment_coverage=dict(expected=expected,bounded=0,status='NOT_CHECKED',
                    unverified_ranges=[[1,expected]] if expected else []),
                scope='exported_fixed_axis_clsf_guard_boxes_mm')


def unchecked(evidence, reason):
    """If the source is bound, retain its interval count even on an early readback failure."""
    result=pending(reason)
    try:
        raw=evidence['clsf_bytes']
        replay=evidence['replay']
        digest=hashlib.sha256(raw).hexdigest()
        count=sum(line.startswith(b'GOTO/') for line in raw.splitlines())
        if (count>=2 and type(replay['motions']) is int and replay['motions']==count
                and digest==replay['source_sha256']==replay['original_clsf']==replay['after_sha256']):
            result.update(source_sha256=digest,**pending(reason,count-1))
        model=(evidence.get('fixture') or (evidence.get('stages') or {}).get('fixture') or {}).get('model')
        if model in ('virtual_test_plate','virtual_arc_control'):
            result.update(physical_fixture_status='VIRTUAL_ONLY',guard_scope=model.upper())
    except (KeyError,TypeError,AttributeError):
        pass
    return result


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _mm(value):
    _require(type(value) in (int, float) and math.isfinite(value), 'INVALID_DIMENSION')
    return Fraction(str(value))


def _digest(data):
    # Strict JSON also distinguishes 1 from true and rejects NaN in a receipt.
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),
                                    allow_nan=False).encode('utf8')).hexdigest()


def _gap(start, end, lower, upper, box):
    """Exact minimum over the entire line, including both end points.

    At t the gap is the max of six affine functions a+b*t. For gap <= g
    every decreasing line gives a lower bound on t, every increasing line
    an upper bound. Intersect all these bounds with [0,1]. The least feasible
    g is the max of the endpoint minima and all lower/upper pair constraints.
    """
    rising, falling, minima = [], [], []
    for i in range(3):
        step = end[i] - start[i]
        for a, b in ((start[i] + lower[i] - box[i+3], step),
                     (box[i] - upper[i] - start[i], -step)):
            minima.append(min(a, a+b))
            if b > 0:
                rising.append((a, b))
            elif b < 0:
                falling.append((a, b))
    for a, b in rising:
        for c, d in falling:
            minima.append((b*c - d*a) / (b-d))
    return max(minima)


def _sections(profile, start):
    sections = profile['sections']
    _require(isinstance(sections, list) and sections, 'EMPTY_PROFILE')
    for index, s in enumerate(sections):
        ld, ud, length, corner = (_mm(s[k]) for k in
            ('lower_diameter_mm', 'upper_diameter_mm', 'length_mm', 'corner_radius_mm'))
        _require(type(s['index']) is int and s['index'] == index and min(ld, ud, length) > 0
                 and 0 <= corner <= min(ld/2, ud/2, length), 'INVALID_PROFILE')
        yield start, start + length, max(ld, ud)/2
        start += length


def _profiles(tool, reasons):
    p = tool['parameters']
    diameter, flute, length = (_mm(p[k]) for k in ('TlDiameterBuilder','TlFluteLnBuilder','TlHeightBuilder'))
    _require(diameter > 0 and 0 < flute <= length, 'INVALID_CUTTER')
    result = {'cutter': [(0, flute, diameter/2)]}
    read = tool['assembly']
    _require(all(read.get(k) is True for k in ('ok','native_verified','builder_readback_matches'))
             and re.fullmatch('[0-9a-f]{64}', read['plan_sha256']), 'UNVERIFIED_ASSEMBLY')
    if 'shank_extent_complete' in read and read['shank_extent_complete'] is not True:
        reasons.append('UNBOUND_HOLDER_TRANSITION')
    # NX2412 native offset is measured from overall length. The separately
    # recorded stickout is not an offset or a substitute for this readback.
    mount = length
    try:
        holder = read['holder']
        offset = _mm(holder['offset_mm'])
        _require(0 <= offset <= length-flute, 'INVALID_HOLDER_OFFSET')
        mount = length - offset
        result['holder'] = list(_sections(holder, mount))
    except (KeyError, TypeError, ValueError, OverflowError):
        reasons.append('MISSING_OR_INVALID_HOLDER')
    try:
        shank = read['shank']
        if shank is not None:
            if read.get('straight_shank_diameter_mm') is not None:
                reasons.append('CONFLICTING_SHANK_MODES')
            start = _mm(shank['start_mm'])
            sections = list(_sections(shank, start))
            _require(flute == start and mount <= sections[-1][1] <= length, 'PARTIAL_SHANK')
            result['shank'] = sections
        else:
            d = _mm(p['TlShankDiaBuilder'])
            _require(d > 0, 'INVALID_SHANK')
            measured = read.get('straight_shank_diameter_mm')
            if measured is None:
                reasons.append('UNVERIFIED_STRAIGHT_SHANK')
            elif _mm(measured) != d:
                reasons.append('SHANK_READBACK_MISMATCH')
                d = max(d,_mm(measured))
            # Retain the full native shank even when the holder overlaps it.
            result['shank'] = [(flute, length, d/2)]
            metadata = tool.get('source_metadata')
            if metadata is not None and (metadata.get('shank_policy') != 'source_positive_diameter'
                    or _mm(metadata['shank_diameter_mm']) != d or metadata['source_id'] != tool['source_id']):
                reasons.append('UNCONFIRMED_SHANK_SOURCE')
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        reasons.append('MISSING_OR_INVALID_SHANK')
    if 'holder' in result and 'shank' in result:
        # Closed intervals share the contact plane. Keep both radii at a step
        # and include the largest overlapping shank section at this plane.
        radii = [r for lo,hi,r in result['shank'] if lo <= mount <= hi]
        if radii:
            result['transition'] = [(mount, mount, max(max(radii),result['holder'][0][2]))]
        else:
            reasons.append('UNBOUND_HOLDER_TRANSITION')
    return result


def _coordinates(fields):
    for field in fields:
        _require(re.fullmatch(r'[+-]?[0-9]+(?:\.[0-9]*)?',field) and math.isfinite(float(field)),
                 'INVALID_CLSF_NUMBER')
    return list(map(Fraction,fields))


def _circle(line, start, end, diameter, world):
    """NX CLSF_STANDARD, same local convention as validation/verify_clsf.py.

    A turn is enclosed by its endpoints and every crossed cardinal extremum.
    For uniform-pitch helices the entire axial interval is included at every
    angle. No chord approximation and no iteration over the number of turns.
    """
    data, sep, repeat = line[7:].partition(',TIMES,')
    if sep:
        _require(re.fullmatch('[1-9][0-9]*',repeat) and int(repeat)<=10000, 'UNSUPPORTED_TURNS')
    c = _coordinates(data.split(','))
    _require(len(c) in (7,11) and c[3:5]==[0,0] and abs(c[5])==1 and c[6]>0,
             'UNSUPPORTED_CIRCLE')
    _require(len(c)==7 or c[9]==diameter, 'ARC_CUTTER_MISMATCH')
    _require(c[2]==end[2], 'ARC_END_PLANE_MISMATCH')
    a,b = ([pt[i]-c[i] for i in (0,1)] for pt in (start,end))
    radius = c[6]
    # Existing NX CLSF parser consistency bound, never a clearance allowance.
    tol = Fraction('0.001')
    errors = []
    for x,y in (a,b):
        d2 = x*x + y*y
        _require(d2>0 and max(0,radius-tol)**2 <= d2 <= (radius+tol)**2, 'ARC_RADIUS_MISMATCH')
        # |d-r| = |d²-r²|/(d+r). Enclose rounded endpoints with rational arithmetic.
        errors.append(abs(d2-radius**2)/radius)
    pad = max(errors)
    def cross(p,q):
        return -c[5]*(p[0]*q[1]-p[1]*q[0])  # +Z is clockwise in this export.
    turn = cross(a,b)
    # Nearly coincident rays may represent a full revolution after export.
    full = (sep and int(repeat)>1) or (a[0]*b[0]+a[1]*b[1]>0 and
            (abs(turn)<=radius*tol or abs(turn)<=radius**2*Fraction('1e-10')))
    radial = [a,b]
    for d in ((radius,0),(-radius,0),(0,radius),(0,-radius)):
        # Half a turn or less is an intersection of half-planes, otherwise a union.
        first, last = cross(a,d)>=0, cross(d,b)>=0
        if full or ((first and last) if turn>=0 else (first or last)):
            radial.append(d)
    lo = [c[i]+min(p[i] for p in radial)-pad for i in (0,1)] + [min(start[2],end[2])]
    hi = [c[i]+max(p[i] for p in radial)+pad for i in (0,1)] + [max(start[2],end[2])]
    corners = list(zip(world(lo),world(hi)))
    quarter = not full and turn==radius**2 and not pad and (a[0]==0 or a[1]==0)
    return dict(kind='ARC' if start[2]==end[2] else 'HELIX', center=world(c[:3]),
                cardinal_quarter=quarter,
                lower=list(map(min,corners)),upper=list(map(max,corners)),
                inner=max(0,radius-pad),outer=radius+pad)


def _arc_gap(curve, lower, upper, box, axis):
    """Separate by a coordinate plane, or by the inner/outer radial bounds.

    After expanding the guard by the component box, a further L-infinity
    expansion g can reduce squared distance to the rectangle by at most
    2*g*sum(near). The inner bound follows from the positive root for
    (far_x+g)^2+(far_y+g)^2 = inner^2 with the radical bounded by 2*inner.
    """
    gap = max(max(box[i]-upper[i]-curve['upper'][i],curve['lower'][i]+lower[i]-box[i+3])
              for i in range(3))
    near, far = [], []
    for i in range(3):
        if axis[i]:
            continue
        low = box[i]-upper[i]-curve['center'][i]
        high = box[i+3]-lower[i]-curve['center'][i]
        near.append(max(0,low,-high))
        far.append(max(abs(low),abs(high)))
    outer = sum(x*x for x in near)-curve['outer']**2
    inner = curve['inner']**2-sum(x*x for x in far)
    if outer>0:
        gap = max(gap,outer/(2*sum(near)))
    if inner>0:
        gap = max(gap,inner/(sum(far)+2*curve['inner']))
    return gap


def _points(raw, name, tool):
    """Indexed centreline motions. Reset all modal state at each operation."""
    lines = raw.decode('gb18030').splitlines()
    _require(lines[0] == 'TOOL PATH/'+name+',TOOL,'+tool['name']
             and lines[-1] == 'END-OF-PATH' and lines[3] == '$$ centerline data', 'CLSF_HEADER')
    p = tool['parameters']
    data = lines[1].split(',')
    drill = data[:2] == ['TLDATA/DRILL','MILL']
    _require(drill or data[0] == 'TLDATA/MILL', 'UNSUPPORTED_TOOL')
    values = _coordinates(data[2:] if drill else data[1:])
    _require(len(values) == 5 and values[0] == _mm(p['TlDiameterBuilder'])
             and values[2] == _mm(p['TlHeightBuilder']), 'CUTTER_MISMATCH')
    if drill:
        _require(values[1] == 0 and values[3] == _mm(p['TlPointAngBuilder'])
                 and 0 < values[3] < 180 and values[4] == _mm(p['TlFluteLnBuilder']), 'DRILL_MISMATCH')
    else:
        _require(values[1] == _mm(p['TlCor1RadBuilder']) and 0 <= values[1] <= values[0]/2
                 and values[3:] == [0, 0], 'MILL_MISMATCH')
    _require(lines[2].startswith('MSYS/'), 'MISSING_FRAME')
    m = _coordinates(lines[2][5:].split(','))
    u, v = m[3:6], m[6:]
    _require(len(m) == 9 and sorted(map(abs,u)) == sorted(map(abs,v)) == [0,0,1]
             and not any(x*y for x,y in zip(u,v)), 'UNSUPPORTED_FRAME')
    w = [u[i-2]*v[i-1] - u[i-1]*v[i-2] for i in range(3)]
    basis = (u,v,w)
    axis = [r[2] for r in basis]
    def world(pos):
        return [m[i] + sum(a*b for a,b in zip(row,pos[:3])) for i,row in enumerate(basis)]
    points = []
    curves = {}
    circle = previous = None
    loaded = False
    for line in lines[4:-1]:
        _require(circle is None or line.startswith('GOTO/'), 'MISSING_ARC_END')
        if line.startswith('GOTO/'):
            pos = _coordinates(line[5:].split(','))
            _require((len(pos) == 6 and pos[3:] == [0,0,1]) or (len(pos) == 3 and points),
                     'UNVERIFIED_TOOL_AXIS')
            if circle is not None:
                curves[len(points)] = _circle(circle,previous,pos,values[0],world)
                circle = None
            points.append(world(pos))
            previous = pos
        elif line.startswith('CIRCLE/'):
            _require(previous is not None and not drill,'UNBOUND_CIRCLE')
            circle = line
        elif line.startswith('LOAD/'):
            _require(not points and not loaded and line == 'LOAD/TOOL,%s,ADJUST,%s' %
                     (p['TlNumberBuilder'],p['TlAdjRegBuilder']), 'TOOL_LOAD_MISMATCH')
            loaded = True
        elif line.startswith('CYCLE/'):
            raise ValueError('UNRESOLVED_CYCLE_RETURN')
        elif line != 'RAPID' and not line.startswith(('PAINT/', 'FEDRAT/', 'SPINDL/')):
            raise ValueError('UNSUPPORTED_MOTION')
    _require(circle is None,'MISSING_ARC_END')
    _require(len(points) >= 2 and (curves or any(pt != points[0] for pt in points)), 'NO_MOTION')
    return axis, points, curves, drill


def _guards(proof, bounds):
    part, guards = proof['part_tags'], proof['guard_tags']
    _require(isinstance(part,list) and isinstance(guards,list) and part and guards
             and all(type(t) is int and t > 0 for t in part+guards)
             and len(set(part+guards)) == len(part)+len(guards)
             and isinstance(bounds,dict) and all(type(t) is int for t in bounds)
             and set(bounds) == set(guards), 'UNBOUND_GUARDS')
    boxes = {}
    for tag in guards:
        box = list(map(_mm,bounds[tag]))
        _require(len(box) == 6 and all(a < b for a,b in zip(box,box[3:])), 'INVALID_GUARD_BOX')
        boxes[tag] = box
    return boxes


def _lower_float(value):
    number = float(value)
    return math.nextafter(number,-math.inf) if Fraction(number)>value else number


def recorded_sweep(evidence):
    """Enclose shank and holder in part millimetres without assuming a guard extent.

    The input may belong to a rolled-back attempt. Never produce a clearance
    or a stock/entry verdict from its guard tag or from a nominal plate lift.
    """
    from WorkbenchGouge import stage_evidence
    from WorkbenchVerification import verdict
    from WorkbenchFixtureBinding import axis_match
    from xc_assembly_binding import holder_observed
    entry=evidence['entry']
    name=entry['name']
    try:
        bound=stage_evidence(name,entry['gouge']['tag'],evidence)
        replay=bound['replay']
        raw=bound['clsf_bytes']
        tool=bound['tool']
        _require(bound['units']=='mm' and replay['production_release'] is False
                 and replay['matched'] is True,'UNVERIFIED_SOURCE_SCOPE')
        axis,points,curves,_=_points(raw,name,tool)
        axis_match(bound['parent_binding'],axis)
        _require(type(replay['motions']) is int and len(points)==replay['motions'],'MOTION_COUNT_MISMATCH')
        part,guard=replay['part_tags'],replay['guard_tags']
        _require(part and guard and all(type(v) is int and v>0 for v in part+guard)
                 and len(set(part+guard))==len(part)+len(guard),'UNBOUND_GUARDS')
        out=unchecked(bound,'MISSING_LIVE_GUARD_BOUNDS')
        profiles=_profiles(tool,out['reasons'])
        lo=[min([p[i] for p in points]+[c['lower'][i] for c in curves.values()]) for i in range(3)]
        hi=[max([p[i] for p in points]+[c['upper'][i] for c in curves.values()]) for i in range(3)]
        def box(a,b,radius):
            left=[lo[i]+(min(d*a,d*b) if d else -radius) for i,d in enumerate(axis)]
            right=[hi[i]+(max(d*a,d*b) if d else radius) for i,d in enumerate(axis)]
            return [_lower_float(v) for v in left]+[-_lower_float(-v) for v in right]
        sweep={}
        for k in ('shank','transition','holder'):
            if k not in profiles:
                continue
            sections=[box(*s) for s in profiles[k]]
            sweep[k]=dict(sections_mm=sections,bounds_mm=[
                (min if i<3 else max)(v[i] for v in sections) for i in range(6)])
        native=replay['gouge']
        _require(native['name']=='QC_'+name,'WRONG_REPLAY_OPERATION')
        out.update(scope='recorded_shank_and_holder_sweep_only_mm',operation=name,
                   axis=list(map(int,axis)),parent_binding=bound['parent_binding'],
                   source_tool_name=tool['name'],assembly_readback_sha256=_digest(tool),
                   part_tags=part[:],guard_tags=guard[:],program_group=_station(name,bound,out['reasons']),
                   modeled_sweep=sweep,segments=len(points)-1,arcs=len(curves),
                   original_holder_observed=holder_observed(entry['gouge']),
                   replay_holder_observed=holder_observed(native),
                   original_native_status=verdict([entry['gouge']],require_holder=True),
                   replay_native_status=verdict([native],require_holder=True),
                   live_stage_readback=False,incoming_motion_checked=False)
        if not bound['parent_binding']['source_records']:
            out['reasons'].append('MISSING_ASSEMBLY_RESOURCE_RECORDS')
        return out
    except (KeyError,ValueError,TypeError,IndexError,AttributeError,ArithmeticError) as exc:
        reason=str(exc)
        return unchecked(evidence,reason if re.fullmatch('[A-Z_]+',reason) else 'INCOMPLETE_SWEEP_SOURCE')


def _closest(axis, points, curves, profiles, boxes, *, first=1, segments=None):
    for component, sections in profiles.items():
        closest = None
        for index,(start,end,radius) in enumerate(sections):
            lower = [min(a*start,a*end) if a else -radius for a in axis]
            upper = [max(a*start,a*end) if a else radius for a in axis]
            for tag,box in boxes.items():
                for i in range(first,len(points)):
                    curve = curves.get(i)
                    gap = (_arc_gap(curve,lower,upper,box,axis) if curve else
                           _gap(points[i-1],points[i],lower,upper,box))
                    if segments is not None:
                        row = segments[i-1]
                        row['evaluations'] += 1
                        values = row['component_minima']
                        if component not in values or gap < values[component]:
                            values[component] = gap
                        if row['minimum'] is None or gap < row['minimum']:
                            row.update(minimum=gap,component=component,section=index,guard_tag=tag)
                    if closest is None or gap < closest:
                        closest = gap
                        witness = dict(section=index,guard_tag=tag,segment=i,lower_bound_mm=_lower_float(gap),
                                       motion=curve['kind'] if curve else 'LINE')
        yield component, closest, witness


def _segment_bounds(out, axis, points, curves, profiles, boxes):
    """All GOTO pairs, including repeat positions, times every section and every guard."""
    count = len(points)-1
    rows = [dict(segment=i,motion=curves[i]['kind'] if i in curves else 'LINE',
                 evaluations=0,minimum=None,component_minima={}) for i in range(1,count+1)]
    counts = {k:len(v) for k,v in profiles.items()}
    evaluations = len(boxes)*sum(counts.values())
    minima = []
    for component,gap,witness in _closest(axis,points,curves,profiles,boxes,segments=rows):
        out['components'][component] = witness
        minima.append(gap)
    for row in rows:
        values = row.pop('component_minima')
        _require(row['evaluations']==evaluations and values.keys()==counts.keys()
                 and row['minimum']==min(values.values()), 'INCOMPLETE_SEGMENT_BOUNDS')
        row['lower_bound_mm'] = _lower_float(row.pop('minimum'))
        row['component_lower_mm'] = {k:_lower_float(v) for k,v in values.items()}
    complete = set(counts)=={'cutter','shank','transition','holder'}
    out.update(segment_bounds=rows,segment_coverage=dict(expected=count,bounded=count if complete else 0,
        status='ALL_MODELED_COMPONENTS' if complete else 'PARTIAL_ASSEMBLY',
        unverified_ranges=[] if complete else [[1,count]],section_counts=counts,
        guard_tags=list(boxes),evaluations_per_segment=evaluations))
    return min(minima)


def verify_segment_bounds(name, evidence, receipt, *, tool_name, tool_tag, geometry_tag):
    """Recompute from the caller's independent source, parent and assembly records.

    This answers only whether the modeled bounds are complete and reproducible.
    A reproducible interference, virtual plate or unknown clearance stays so.
    """
    try:
        actual = assess(name,evidence,tool_name=tool_name,tool_tag=tool_tag,geometry_tag=geometry_tag)
        return (actual['segment_coverage']['status']=='ALL_MODELED_COMPONENTS'
                and not set(actual['reasons']).intersection(('UNVERIFIED_TOOL_IDENTITY',
                    'CONFLICTING_SHANK_MODES','UNVERIFIED_STRAIGHT_SHANK','SHANK_READBACK_MISMATCH',
                    'UNBOUND_HOLDER_TRANSITION'))
                and _digest(actual)==_digest(receipt))
    except (ValueError,TypeError,KeyError,OverflowError):
        return False


def _drill_return(evidence, axis, points, curves):
    """Reuse the bound NX SingleMoves check, including modal feed on the withdrawal."""
    from WorkbenchNativeDrill import linear_check
    seg = evidence.get('segment')
    cycle = evidence['replay'].get('cycle')
    if (not isinstance(seg,dict) or seg.get('explicit_nx_drill') is not True or
            not isinstance(cycle,dict) or cycle.get('return_verified') is not True or
            curves or len(points)!=5 or points[0]!=points[-1] or points[1]!=points[-2]):
        return False
    if any(p[i]!=points[0][i] for p in points for i in range(3) if not axis[i]):
        return False
    z = [sum(a*b for a,b in zip(axis,p)) for p in points]
    if not z[0]>z[1]>z[2]:
        return False
    try:
        for vector in (seg['center'],seg['axis'],cycle['axis']):
            if len(vector)!=3 or any(type(x) not in (int,float) or not math.isfinite(x) for x in vector):
                return False
        for value in (seg['clearance_abs'],seg['approach_mm'],seg['depth'],cycle['clear'],cycle['feedto']):
            _mm(value)
        return linear_check(evidence['clsf_bytes'].decode('gb18030'),seg,record=evidence.get('record')) == cycle
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return False


def _station(name, evidence, reasons):
    replay = evidence['replay']
    parent = replay['parent_readback'][0]
    if (not isinstance(parent,(list,tuple)) or len(parent)!=4 or parent[0]!=replay['parents'][0]
            or not parent[0] or type(parent[1]) is not int or parent[1]<=0):
        if 'station' in evidence:
            reasons.append('UNBOUND_PROGRAM_GROUP')
        return None
    group = dict(name=parent[0],tag=parent[1])
    station = evidence.get('station')
    if station is not None:
        if (not isinstance(station,dict) or station.get('id')!=parent[0] or
                type(station.get('ordinal')) is not int or station['ordinal']<=0 or
                not isinstance(station.get('operations'),list) or station['operations'].count(name)!=1):
            reasons.append('STATION_MISMATCH')
        else:
            group['ordinal'] = station['ordinal']
    return group


def assess(name, evidence, *, tool_name, tool_tag, geometry_tag):
    """One current_full replay plus stages tool and check-body bounds in part mm.

    The caller supplies the exact source bytes and required clearance with its
    reference. No minimum is derived from plate lift, cutting stock or tolerance.
    """
    from xc_assembly_binding import holder_observed
    try:
        if 'stages' in evidence:
            from WorkbenchGouge import stage_evidence
            from WorkbenchFixtureBinding import axis_match
            original=stage_evidence(name,evidence['entry']['gouge']['tag'],evidence)
            _require(_digest(evidence['tool'])==_digest(original['tool']),'STAGE_TOOL_CHANGED')
            _require(evidence.get('segment')==original['segment'],'STAGE_SEGMENT_CHANGED')
            _require(evidence.get('parent_binding')==original['parent_binding'],'PARENT_BINDING_CHANGED')
            if (original['fixture'] or {}).get('model')=='virtual_test_plate':
                _require((evidence.get('fixture') or {}).get('model')=='virtual_test_plate',
                         'STAGE_FIXTURE_CHANGED')
        raw, proof, tool = (evidence[k] for k in ('clsf_bytes','replay','tool'))
        digest = hashlib.sha256(raw).hexdigest()
        _require(evidence['units']=='mm' and proof['source']==name and proof['matched'] is True
                 and proof['path_unchanged'] is True and proof['production_release'] is False
                 and digest==proof['source_sha256']==proof['original_clsf']==proof['after_sha256'],
                 'UNBOUND_CLSF')
        parents, actual = proof['parents'], proof['parent_readback']
        # check_import emits tuples in memory. JSON reloading changes them to lists.
        _require(tool['name']==parents[2]==tool_name and tool.get('tag',tool_tag)==tool_tag
                 and list(actual[2])==[tool_name,tool_tag,tool_name,tool_tag]
                 and list(actual[3])==[parents[3],geometry_tag,parents[3],geometry_tag]
                 and all(type(actual[i][j]) is int for i in (2,3) for j in (1,3))
                 and type(tool_tag) is int and type(geometry_tag) is int and tool_tag>0 and geometry_tag>0,
                 'PARENT_MISMATCH')
        motions = sum(line.startswith(b'GOTO/') for line in raw.splitlines())
        _require(type(proof['motions']) is int and proof['motions']==motions and motions>=2,
                 'MOTION_COUNT_MISMATCH')
        boxes = _guards(proof,evidence['guard_bounds'])
        axis, points, curves, drill = _points(raw,name,tool)
        if 'stages' in evidence:
            axis_match(original['parent_binding'],axis)
        _require(type(proof['motions']) is int and proof['motions']==len(points), 'MOTION_COUNT_MISMATCH')
        out = pending('UNVERIFIED_REPLAY')
        reasons = out['reasons']
        native = proof.get('gouge') or {}
        if (proof.get('verified') is True and proof.get('passed') is True and not proof.get('error')
                and native.get('name')=='QC_'+name and holder_observed(native)
                and native['native_status'] in ('1','Checked') and native['gouges']==native['holder_collisions']==0
                and not native.get('points') and not native.get('holder_points')
                and native['diagnostics']['status']=='OBSERVED_NO_DIAGNOSTIC' and not native['diagnostics']['codes']):
            reasons.clear()
        if type(tool.get('tag')) is not int or not tool.get('source_id'):
            reasons.append('UNVERIFIED_TOOL_IDENTITY')
        if 'entry' in evidence:
            from WorkbenchVerification import verdict
            if verdict([evidence['entry']['gouge']],require_holder=True)!='CHECKED_NO_GOUGES':
                reasons.append('SOURCE_CHECK_NOT_CLEAR')
        profiles = _profiles(tool,reasons)
        model = (evidence.get('fixture') or {}).get('model')
        virtual = model=='virtual_test_plate'
        control = model=='virtual_arc_control'
        if control:
            reasons.append('VIRTUAL_CONTROL_ONLY')
        elif model and not virtual:
            reasons.append('UNVERIFIED_FIXTURE_IDENTITY')
        out.update(source_sha256=digest,plan_sha256=tool['assembly']['plan_sha256'],
                   assembly_readback_sha256=_digest(tool),tool_source_id=tool.get('source_id'),
                   live_stage_readback=evidence.get('live_stage_readback') is True,
                   parent_binding=evidence.get('parent_binding'),plate_reference=evidence.get('plate_reference'),
                   operation=name,operation_tag=(evidence.get('entry') or {}).get('gouge',{}).get('tag'),
                   tool_tag=tool_tag,geometry_tag=geometry_tag,components={},axis=[int(v) for v in axis],
                   program_group=_station(name,evidence,reasons),part_tags=proof['part_tags'][:],
                   guard_scope=('VIRTUAL_TEST_PLATE' if virtual else
                                'VIRTUAL_ARC_CONTROL' if control else 'CHECK_BODIES_ONLY'),
                   physical_fixture_status='VIRTUAL_ONLY' if virtual or control else 'UNVERIFIED',
                   incoming_motion_checked=False,
                   motion_counts=dict(line=len(points)-1-len(curves),
                       arc=sum(c['kind']=='ARC' for c in curves.values()),
                       helix=sum(c['kind']=='HELIX' for c in curves.values())),
                   guards=[dict(tag=t,bounds_mm=list(evidence['guard_bounds'][t])) for t in boxes])
        if 'transition' in profiles:
            out['holder_start_mm'] = float(profiles['transition'][0][0])
        segment = evidence.get('segment') or {}
        hole_intent = any(k in segment for k in ('explicit_nx_drill','feature_drill','ptp','helical_bore','thread_pitch'))
        if drill or proof.get('cycle') is not None or hole_intent:
            if _drill_return(evidence,axis,points,curves):
                out['drill_return'] = dict(status='BOUND_SINGLE_MOVES',first_segment=3,last_segment=4,
                    components={k:v for k,_,v in _closest(axis,points,curves,profiles,boxes,first=3)})
            else:
                reasons.append('UNVERIFIED_DRILL_RETURN')
                out['drill_return'] = dict(status='REVIEW_REQUIRED')
        gap = _segment_bounds(out,axis,points,curves,profiles,boxes)
        out['lower_bound_mm'] = _lower_float(gap)
        required, reference = evidence.get('required_clearance_mm'), evidence.get('clearance_reference')
        if (type(required) not in (int,float) or not math.isfinite(required) or required < 0
                or not isinstance(reference,str) or not reference.strip()):
            reasons.append('MISSING_CLEARANCE_REQUIREMENT')
        else:
            out.update(required_clearance_mm=required,clearance_reference=reference)
        # The published lower bound rounds toward -infinity. A CLEAR must also
        # be reproducible at the precision of the serialized witness.
        if gap <= 0 or out['lower_bound_mm'] <= 0:
            out['status'] = 'ENVELOPE_INTERFERENCE'
        elif 'required_clearance_mm' in out and (gap < _mm(required) or out['lower_bound_mm'] < required):
            out['status'] = 'INSUFFICIENT_CLEARANCE'
        elif not reasons:
            out['status'] = 'CLEAR'
        return out
    except (KeyError, TypeError, AttributeError, IndexError, ArithmeticError, ValueError) as exc:
        reason = str(exc)
        return unchecked(evidence,reason if re.fullmatch('[A-Z_]+', reason) else 'INVALID_OR_MISSING_EVIDENCE')


def transitions(rows):
    """Individual replays have no incoming segment or native refixture simulation."""
    pending_moves = []
    for prev, current in zip(rows,rows[1:]):
        a,b = (r.get('fixture_envelope') or {} for r in (prev,current))
        first,last = a.get('program_group'),b.get('program_group')
        if not first or not last:
            reason='UNKNOWN_SETUP'
        elif (first!=last or a.get('part_tags')!=b.get('part_tags') or a.get('guards')!=b.get('guards')
              or a.get('guard_scope')!=b.get('guard_scope') or a.get('plate_reference')!=b.get('plate_reference')
              or any((a.get('parent_binding') or {}).get(k)!=(b.get('parent_binding') or {}).get(k)
                     for k in ('fixture_sha256','ordinal','support','guard_tag'))):
            reason='SETUP_OR_GUARD_CHANGE'
        elif a.get('geometry_tag')!=b.get('geometry_tag') or a.get('axis')!=b.get('axis'):
            reason='INDEX_OR_FRAME_CHANGE'
        elif (a.get('tool_tag')!=b.get('tool_tag') or a.get('plan_sha256')!=b.get('plan_sha256')
              or a.get('assembly_readback_sha256')!=b.get('assembly_readback_sha256')):
            reason='TOOL_CHANGE'
        else:
            reason='NO_LINK_MOTION'
        pending_moves.append(dict(previous=prev['name'],current=current['name'],status='REVIEW_REQUIRED',
                                  reason=reason))
    return pending_moves


def _complete_clear(result):
    """Do not propagate a stale CLEAR label when rows were dropped in transport."""
    try:
        coverage=result['segment_coverage']
        n=coverage['expected']
        rows=result['segment_bounds']
        return (result['status']=='CLEAR' and result['reasons']==[] and type(n) is int and n>0
                and coverage['status']=='ALL_MODELED_COMPONENTS' and not coverage['unverified_ranges']
                and coverage['bounded']==len(rows)==sum(result['motion_counts'].values())==n
                and result['lower_bound_mm']==min(r['lower_bound_mm'] for r in rows)
                and all(type(r['segment']) is int and r['segment']==i
                        and r['evaluations']==coverage['evaluations_per_segment']
                        and r['component_lower_mm'].keys()==coverage['section_counts'].keys()
                        and r['lower_bound_mm']==min(r['component_lower_mm'].values())
                        and r['lower_bound_mm']>0 for i,r in enumerate(rows,1)))
    except (TypeError,KeyError,AttributeError,ValueError):
        return False


def envelope_status(rows):
    if not rows:
        return 'NOT_RUN'
    statuses = {(r.get('fixture_envelope') or {}).get('status') for r in rows}
    for issue in ('ENVELOPE_INTERFERENCE', 'INSUFFICIENT_CLEARANCE'):
        if issue in statuses:
            return issue
    return 'CLEAR' if len(rows)==1 and _complete_clear(rows[0].get('fixture_envelope')) else 'REVIEW_REQUIRED'


def summary(rows):
    labels = {'ENVELOPE_INTERFERENCE':'包络相交或接触，实体干涉待核',
              'INSUFFICIENT_CLEARANCE':'包络间距下界不足，实际间距待核',
              'CLEAR':'所给刀位的包络净空下界满足给定值'}
    missing = 0
    for row in rows:
        value = row.get('fixture_envelope') or {}
        status = value.get('status')
        if status not in labels or (status=='CLEAR' and not _complete_clear(value)):
            missing += 1
        else:
            suffix = '，仅虚拟底板' if value.get('guard_scope')=='VIRTUAL_TEST_PLATE' else '，仅指定检查体'
            if value.get('guard_scope')=='VIRTUAL_ARC_CONTROL':suffix='，仅虚拟弧段对照'
            if value.get('reasons'):suffix += '，仍有待核项'
            yield '%s · %s，间距下界 %g mm%s' % (row['name'],labels[status],value['lower_bound_mm'],suffix)
        if value.get('drill_return',{}).get('status')=='REVIEW_REQUIRED':
            yield row['name']+' · 孔内退刀运动或进给未核实'
    if missing:
        yield '刀杆、刀柄与夹具包络有 %d 道待核，不能据零计数判定无干涉' % missing
    if len(rows)>1:
        yield '工序间有 %d 处衔接未核，逐道回放不包含转位、换刀或重新装夹过程' % (len(rows)-1)
