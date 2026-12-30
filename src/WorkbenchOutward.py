"""Advisory proof of outward milling in operation-bound, extruded polygonal pockets.

Distance here means distance to the *outer* loop. An island is an exclusion,
not an alternative outer wall. Only the whole, ordered final wall offset can
close a layer. No tessellation, fitted boxes, or sampling-density assumptions.
"""
import math

_G = 1.e-7                 # coincidence on the analysed NX edge geometry, mm
_XY = .00016               # difference of two rounded metric CLSF points, mm


def _require(condition):
    if not condition:
        raise ValueError('非圆底面拓扑、壁面或等距环不完整')


def _valid(x):
    return type(x) in (int, float) and math.isfinite(x)


def _sub(a, b):
    return a[0]-b[0], a[1]-b[1]


def _at(a, u, t):
    return a[0]+t*u[0], a[1]+t*u[1]


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b, strict=True))


def _cross(a, b):
    return a[0]*b[1]-a[1]*b[0]


def _unit(a, b):
    d = math.dist(a, b)
    _require(d > _G)
    return tuple(x/d for x in _sub(b, a))


def _gap(x, a, b):
    u = _sub(b, a)
    t = max(0., min(1., _dot(_sub(x, a), u)/_dot(u, u)))
    return math.dist(x, _at(a, u, t))


def _inside(x, ring):
    return sum((a[1] > x[1]) != (b[1] > x[1]) and
               x[0] < a[0]+(x[1]-a[1])*(b[0]-a[0])/(b[1]-a[1])
               for a,b,_ in ring) % 2 == 1


def _loops(lines):
    # Normals of NX walls face the pocket. Consequently the perimeter is
    # counterclockwise and all inner loops clockwise in the cutter frame.
    for i, (a,b,_) in enumerate(lines):
        for c,d,_ in lines[:i]:
            if min(math.dist(a,d), math.dist(b,c)) <= _G:
                continue
            u,v = _sub(b,a), _sub(d,c)
            _require(min(_gap(x,y,z) for x,y,z in ((a,c,d),(b,c,d),(c,a,b),(d,a,b))) > _G)
            _require(_cross(u,_sub(c,a))*_cross(u,_sub(d,a)) >= 0 or
                     _cross(v,_sub(a,c))*_cross(v,_sub(b,c)) >= 0)
    rings = []
    while lines:
        ring = [lines.pop()]
        while math.dist(ring[-1][1], ring[0][0]) > _G:
            k, = [i for i,(a,_,_) in enumerate(lines) if math.dist(ring[-1][1], a) <= _G]
            ring.append(lines.pop(k))
        _require(len(ring) >= 3)
        for i,(a,b,_) in enumerate(ring):
            _require(abs(_cross(_unit(ring[i-1][0], a), _unit(a,b))) > _G)
        rings.append(ring)
    outer, = [r for r in rings if math.fsum(_cross(a,b) for a,b,_ in r) > _G]
    holes = [r for r in rings if r is not outer]
    for r in holes:
        _require(_inside(r[0][0], outer) and not any(
            _inside(r[0][0], other) for other in holes if other is not r))
    return outer, holes


def _turn(p):
    return -p[1],p[0]


def _sector_gap(point, fillet):
    """Distance to the support envelope of one convex circular corner."""
    center,r,u,v,_ = fillet
    x = _sub(point,center)
    if _cross(u,x)>=0 and _cross(x,v)>=0:
        return r-math.hypot(*x)
    return r-max(_dot(u,x),_dot(v,x))


def _extend_tangents(sides, arcs):
    # Construct the polygon of virtual sharp intersections, retaining the
    # exact support envelope of each fillet. The polygon alone is NOT the
    # target. The analytic radius trims its cutter offset when R > d/2+stock.
    curves = {}
    for p,q,c,r,tag in arcs:
        i, = [k for k,(_,b,_) in enumerate(sides) if math.dist(p,b)<_G]
        j, = [k for k,(a,_,_) in enumerate(sides) if math.dist(q,a)<_G]
        a,_,left = sides[i]
        _,b,right = sides[j]
        u,v = _unit(c,p), _unit(c,q)
        _require(math.dist(_turn(u),_unit(a,p))<_G and
                 math.dist(_turn(v),_unit(q,b))<_G and right not in curves)
        tangent = _at(p,_turn(u),r*_cross(u,v)/(1+_dot(u,v)))
        _require(_gap(q,tangent,b)<_G and _gap(p,a,tangent)<_G)
        sides[i],sides[j]=(a,tangent,left),(tangent,b,right)
        curves[right]=(c,r,u,v,tag)
    return curves


def _floor(f, faces, edges, body, local, axis, basis, incident):
    _require(f['uf_type']==22 and math.dist(f['normal'],axis) < _G and
             3 <= len(f['edge_tags']) <= 128 and len(set(f['edge_tags']))==len(f['edge_tags'])
             and incident[f['tag']]==set(f['edge_tags']))
    def vertices(edge):
        _require(edge['linear'] is True and edge['circular'] is False and len(edge['vertices'])==2)
        return [local(x) for x in edge['vertices']]

    def circle(edge, full=True):
        arc = edge['arc_geometry']
        _require(edge['circular'] is True and edge['linear'] is False and
                 _valid(arc['sweep_radians']) and
                 min(math.dist(arc['axis'],axis),math.dist(arc['axis'],[-v for v in axis]))<_G and
                 _valid(arc['radius']) and arc['radius'] > _G)
        c,r,angle = local(arc['center']),arc['radius'],abs(arc['sweep_radians'])
        if full:
            _require(abs(angle-math.tau)<_G)
            return c,r
        p,q = map(local,edge['vertices'])
        _require(_G<angle<math.pi-_G and all(
            abs(point[2]-c[2])<_G and abs(math.dist(point,c)-r)<_G for point in (p,q)))
        turn = math.atan2(_cross(_sub(p,c),_sub(q,c)),_dot(_sub(p,c),_sub(q,c)))
        _require(abs(abs(turn)-angle)<_G)
        return (p,q,c,r) if turn>0 else (q,p,c,r)

    top, base, sides, posts, arcs = [], [], [], [], []
    for k in f['edge_tags']:
        e = edges[k]
        _require(len(e['face_tags'])==2 and f['tag'] in e['face_tags'])
        wt, = [t for t in e['face_tags'] if t!=f['tag']]
        wall = faces[wt]
        rim = [edges[t] for t in wall['edge_tags']]
        _require(k in wall['edge_tags'] and incident[wt]==set(wall['edge_tags']) and
                 len(rim)==len(incident[wt]) and all(x['body_tag']==body and
                 wt in x['face_tags'] and len(set(x['face_tags']))==len(x['face_tags'])==2
                 and x['tag'] in faces[next(t for t in x['face_tags'] if t!=wt)]['edge_tags']
                 for x in rim))
        if e['circular'] and len(rim)==2:
            # A complete boss must rise *above* the floor. A through hole or
            # an interrupted cylinder is not evidence of a cylindrical island.
            _require(wall['uf_type']==16 and wall['sense']==1 and len(rim)==2 and
                     min(math.dist(wall['direction'],axis),
                         math.dist(wall['direction'],[-v for v in axis])) < _G)
            center, r = circle(e)
            end, radius = circle(next(x for x in rim if x['tag']!=k))
            _require(abs(wall['radius']-r)<_G and abs(radius-r)<_G and
                     math.dist(center[:2],end[:2])<_G and end[2]>center[2]+_G)
            posts.append((center[:2],r))
            base.append(center[2])
            top.append(end[2])
            continue
        _require(len(rim)==4)
        if e['circular']:
            _require(wall['uf_type']==16 and wall['sense']==-1 and
                     min(math.dist(wall['direction'],axis),
                         math.dist(wall['direction'],[-v for v in axis])) < _G)
            a,b,c,r=circle(e,False)
            cap, = [x for x in rim if x['tag']!=k and x['circular']]
            d,h,end,r2=circle(cap,False)
            _require(abs(wall['radius']-r)<_G and abs(r2-r)<_G and
                     math.dist(end[:2],c[:2])<_G)
            arcs.append((a[:2],b[:2],c[:2],r,wt))
        else:
            _require(wall['uf_type']==22)
            a,b = vertices(e)
        _require(abs(a[2]-b[2]) < _G)
        base.extend((a[2], b[2]))
        # Prove an entire vertical extrusion, not just a normal sample or
        # coincident Z bounds. Require the two risers and the return edge.
        verts = [vertices(x) for x in rim if x['tag']!=k and not x['circular']]
        upper = []
        for point in (a,b):
            i, = [i for i,pair in enumerate(verts) if any(math.dist(p,point)<_G for p in pair)]
            q, = [p for p in verts.pop(i) if math.dist(p,point)>_G]
            _require(math.dist(q[:2],point[:2])<_G and q[2]>point[2]+_G)
            upper.append(q)
            top.append(q[2])
        if e['circular']:
            _require(not verts and math.dist(d,upper[0])<_G and math.dist(h,upper[1])<_G)
            continue
        _require(abs(upper[0][2]-upper[1][2])<_G and any(
            all(math.dist(p,q)<_G for p,q in zip(pair,upper)) for pair in (verts[0],verts[0][::-1])))
        a,b = a[:2],b[:2]
        x,y = _unit(a,b)
        n = tuple(-y*i+x*j for i,j in zip(*basis,strict=True))
        if math.dist(n, wall['normal']) >= _G:
            _require(math.dist(tuple(-i for i in n), wall['normal'])<_G)
            a,b = b,a
        sides.append((a,b,wt))
    _require(max(base)-min(base)<_G and len(set(wt for _,_,wt in sides))==len(sides))
    curves=_extend_tangents(sides,arcs)
    outer, holes = _loops(sides.copy())
    if curves:
        # Applying a global sector constraint to a reflex perimeter would
        # exclude legitimate branches. Mixed rounded/reflex cases stay open.
        _require(set(curves).issubset(t for _,_,t in outer) and
                 all(_cross(_sub(a,outer[i-1][0]),_sub(b,a))>0
                     for i,(a,b,_) in enumerate(outer)) and
                 all(_sector_gap(p,s)>_G for s in curves.values() for h in holes for p,_,_ in h))
    for i,(c,r) in enumerate(posts):
        _require(_inside(c,outer) and not any(_inside(c,h) for h in holes) and
                 all(_gap(c,a,b)>r+_G for a,b,_ in sides) and
                 all(_sector_gap(c,s)>r+_G for s in curves.values()) and
                 all(math.dist(c,q)>r+s+_G for q,s in posts[:i]))
    return dict(tag=f['tag'], low=max(base), high=min(top), outer=outer, holes=holes,
                posts=posts,curves=curves)


def bind(analysis, tags, frame):
    """Project NX geometry using the inverse of this operation's MSYS."""
    if not tags or analysis.get('units')!='mm':
        return []
    _require(len(frame)==9 and all(map(_valid,frame)))
    u,v = frame[3:6], frame[6:]
    _require(abs(math.hypot(*u)-1)<_G and abs(math.hypot(*v)-1)<_G and abs(_dot(u,v))<_G)
    w = tuple(u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3] for i in range(3))
    x,y,z = zip(u,v,w,strict=True)
    def local(point):
        _require(len(point)==3 and all(map(_valid,point)))
        delta = tuple(i-j for i,j in zip(point,frame[:3]))
        return tuple(_dot(delta,k) for k in (x,y,z))
    faces = {f['tag']:f for f in analysis['faces']}
    edges = {e['tag']:e for e in analysis['edges']}
    _require(type(analysis['body_tag']) is int and analysis['body_tag']>0 and
             len(faces)==len(analysis['faces']) and len(edges)==len(analysis['edges']) and
             all(type(i) is int and i>0 for i in (*faces,*edges)) and
             all(type(i) is int and i in faces for i in tags))
    incident={}
    for k,e in edges.items():
        for t in e['face_tags']:
            incident.setdefault(t,set()).add(k)
    regions = []
    for t in set(tags):
        try:
            regions.append(_floor(faces[t],faces,edges,analysis['body_tag'],local,z,(x,y),incident))
        except (ValueError, TypeError, KeyError, StopIteration, IndexError, ArithmeticError):
            continue
    return regions

def _span(p, q, arc, points, planes, distance):
    """Ordered extrema of point distances, plane projections and their breakpoints."""
    t = []
    if arc is None:
        v = _sub(q,p)
        t.extend(_dot(_sub(x,p),v)/_dot(v,v) for x in points)
        for a,n in planes:
            if _dot(v,n):
                t.append(_dot(_sub(a,p),n)/_dot(v,n))
        mid = [_at(p,v,k) for k in sorted(t) if 0<k<1]
    else:
        c, start, span, times = arc
        _require(int(times or 1)==1)
        r = c[6]
        o = c[:2]
        for point in points:
            angle = math.atan2(*reversed(_sub(point,o)))
            t.extend((angle,angle+math.pi))
        for point,vec in planes:
            angle = math.atan2(vec[1],vec[0])
            k = _dot(_sub(point,o),vec)/r
            t.extend((angle,angle+math.pi))
            if abs(k)<=1:
                angle2 = math.acos(k)
                t.extend((angle-angle2,angle+angle2))
        def at(k):
            theta = start-c[5]*k
            return _at(o,(math.cos(theta),math.sin(theta)),r)
        params = sorted((c[5]*(start-x))%math.tau for x in t)
        mid = [at(0.), *(at(k) for k in params if 0<=k<=span), at(span)]
    distances = [distance(point) for point in (p,*mid,q)]
    lo, up = distances[0], 0.
    for v in distances[1:]:
        up = max(up,v-lo)
        lo = min(lo,v)
    return lo,max(distances),up


def _range(p, q, arc, a, b):
    # Supporting-line crossing, normal rays at both ends, endpoint extrema.
    u = _unit(a,b)
    return _span(p,q,arc,(a,b),((a,u),(b,u),(a,_turn(u))),lambda x:_gap(x,a,b))


def _sector_range(p,q,arc,curve):
    # Inside the sector the nearest tangent is radial. Outside, it is
    # one of the two end tangents, switching at their bisector.
    c,_,u,v,_ = curve
    return _span(p,q,arc,(c,),[(c,k) for k in (u,v,_turn(u),_turn(v),_unit(u,v))],
                 lambda x:_sector_gap(x,curve))


def _boundary(ring, allowance, curves):
    """CCW offset primitives. Reject collapsed or reversed offset edges."""
    incoming, outgoing = [], []
    for i,(a,b,t) in enumerate(ring):
        u,v = _unit(ring[i-1][0],a), _unit(a,b)
        nu,nv = (-u[1],u[0]),(-v[1],v[0])
        if t in curves and curves[t][1]>allowance:
            c,r,first,last,_ = curves[t]
            incoming.append(_at(c,first,r-allowance))
            outgoing.append(_at(c,last,r-allowance))
        elif _cross(u,v)<0:
            incoming.append(_at(a,nu,allowance))
            outgoing.append(_at(a,nv,allowance))
        else:
            t = allowance/(1+_dot(nu,nv))
            x = _at(_at(a,nu,t),nv,t)
            incoming.append(x)
            outgoing.append(x)
    result = []
    for i,(a,b,t) in enumerate(ring):
        if incoming[i]!=outgoing[i]:
            center=curves[t][0] if t in curves else a
            u,v = _sub(incoming[i],center),_sub(outgoing[i],center)
            angle = -math.atan2(_cross(u,v),_dot(u,v))
            _require(abs(angle)*math.hypot(*u)>4*_XY)
            result.append((incoming[i],outgoing[i],center,angle))
        p,q = outgoing[i], incoming[(i+1)%len(ring)]
        _require(_dot(_sub(q,p),_unit(a,b))>4*_XY)
        result.append((p,q,None,None))
    return result


def _terminal(moves, ring, allowance, curves):
    # Match entire ordered primitive runs, including reflex-corner arcs.
    # A split start inside a primitive is handled by cyclic progress.
    expected = _boundary(ring,allowance,curves)
    seen = []
    sense = first = previous = None
    for i_move in range(len(moves)-1,-1,-1):
        p,q,arc=moves[i_move]
        matches=[]
        for i,(a,b,c,turn) in enumerate(expected):
            if arc is None and c is None:
                u = _unit(a,b)
                if max(_gap(x,a,b) for x in (p,q))<=_XY:
                    matches.append((i,_dot(_sub(q,p),u)))
            elif arc and c is not None and math.dist(c,arc[0][:2])<=_XY:
                radius=math.dist(a,c)
                if abs(arc[0][6]-radius)>_XY:
                    continue
                sign=1 if turn>0 else -1
                def pos(point):
                    v,w = _sub(a,c),_sub(point,c)
                    return -math.atan2(_cross(v,w),_dot(v,w))*radius*sign
                d = arc[0][5]*arc[2]*radius*sign
                if (abs(pos(q)-pos(p)-d)<=2*_XY and
                        all(-_XY<=pos(x)<=abs(turn)*radius+_XY and
                            abs(math.dist(c,x)-radius)<=_XY for x in (p,q))):
                    matches.append((i,d))
        if len(matches)!=1:
            return False
        index,d = matches[0]
        if abs(d)<=_XY:
            return False
        if first is None:
            first = q
            sense = 1 if d>0 else -1
        if d*sense<=0:
            return False
        if index!=previous:
            if previous is not None and index!=(previous-sense)%len(expected):
                return False
            seen.append(index)
            previous=index
        if math.dist(first,p)<=_XY:
            # An additional pass along the final wall before that turn is
            # not a single progression. The approach must start inboard.
            if (not i_move or _clearance(moves[i_move-1][0],ring,curves)<=allowance+_XY):
                return False
            return (len(seen)==len(expected) or
                    len(seen)==len(expected)+1 and seen[0]==seen[-1])
    return False


def _clearance(point,ring,curves):
    return min([_gap(point,a,b) for a,b,_ in ring]+
               [_sector_gap(point,s) for s in curves.values()])


def _contains(f,origin,z):
    return (f['low']-_XY<=z<=f['high']+_XY and _inside(origin,f['outer']) and
            all(_sector_gap(origin,s)>0 for s in f['curves'].values()) and
            not any(_inside(origin,h) for h in f['holes']) and
            not any(math.dist(origin,c)<=r for c,r in f['posts']))


def _post_gap(p,q,arc,c):
    if not arc:
        return _gap(c,p,q)
    from WorkbenchNcm import _radial_extrema
    return min(_radial_extrema(c,p,q,arc))


def inspect(row,regions,moves,record):
    origin = row['center_xy_mm']
    candidates = [f for f in regions if _contains(f,origin,row['level_mm'])]
    if not candidates:
        return row
    if len(candidates)!=1:
        return dict(row,proven=False,reason='同一切削层存在多个非圆底面候选')
    f, = candidates
    outer = f['outer']
    curves = f['curves']
    inner = [e for h in f['holes'] for e in h]
    limit = record['d']/2+record['wall_stock']
    result = dict(row,proven=False,terminal_turn=False,monotone=False,
                  wall_tag=outer[0][2],limit_mm=limit,metric='outer_wall_clearance',
                  floor_tag=f['tag'],outer_wall_tags=[t for _,_,t in outer]+[s[4] for s in curves.values()],
                  islands=len(f['holes'])+len(f['posts']))
    radius = row['first_radius_mm']
    if (not moves or limit<=2*_XY or len(moves)*(len(outer)+len(inner)+len(f['posts'])+len(curves))>100000 or
            _clearance(origin,outer+inner,curves)<limit+radius-_XY or
            any(math.dist(origin,c)<limit+radius+r-_XY for c,r in f['posts'])):
        return dict(result,reason='螺旋包络贴壁、碰岛、缺切削轨迹或超出核查范围')
    path = [(p[:2],q[:2],arc) for p,q,arc in moves]
    start = best = _clearance(path[0][0],outer,curves)
    if start <= limit+_XY:
        return dict(result,reason='非圆区螺旋落点已接近终圈，未见向外扩展')
    for p,q,arc in path:
        spans = [_range(p,q,arc,a,b) for a,b,_ in outer]
        spans.extend(_sector_range(p,q,arc,s) for s in curves.values())
        low = min(v[0] for v in spans)
        high = min(v[1] for v in spans)
        if (low < limit-_XY or any(_range(p,q,arc,a,b)[0]<limit-_XY for a,b,_ in inner)
                or any(_post_gap(p,q,arc,c)<r+limit-_XY for c,r in f['posts'])):
            return dict(result,reason='切削层内壁面或岛屿净空不足')
        # Only those edges whose lower bound <= high can be nearest. At
        # any earlier point choose its nearest edge. The later minimum
        # cannot exceed the distance to that edge at the later point.
        if high>best+_XY or any(lo<=high and min(rise,high-lo)>_XY for lo,_,rise in spans):
            return dict(result,reason='层内发生内返或至外壁的距离未证实单调减小')
        best=min(low,best)
    result['monotone']=True
    if not _terminal(path,outer,limit,curves):
        return dict(result,reason='未核实非圆目标外壁的完整有向等距末圈')
    return dict(result,terminal_turn=True,proven=True,
                reason='逐段向外壁扩展至完整刀心等距环，已核对 %d 个岛屿的平面净空'%result['islands'])
