"""Exact line/arc footprint admission for the existing suction executor.

Reuses the existing analytic closed-chain checks; does not classify features.
A native bottom perimeter, outward vertical walls and contained remaining
geometry are required. Splines/overhangs on the exterior remain unsupported.
"""
import copy,math
import xc_2d_recognition as planar

TOL=1.e-7
def need(ok,msg):
    if not ok:raise ValueError('SOURCE_SHAPE_CURVED_'+msg)
def close(a,b):return len(a)==len(b) and all(abs(x-y)<=TOL for x,y in zip(a,b))
def key(p):return tuple(round(v,7) for v in p)
def flat(edge,z):
    e=copy.deepcopy(edge)
    for v in e['vertices']:v[2]=z
    if e.get('arc_geometry'):e['arc_geometry']['center'][2]=z
    return e
def segment(edge,z):
    s,err=planar._read_segment(flat(edge,z),z)
    need(err is None,'CURVE_EVIDENCE:'+str(err))
    return s
def point(s,t):
    if s['kind']=='line':return [s['start'][i]+t*(s['end'][i]-s['start'][i]) for i in (0,1)]
    a=math.atan2(s['start'][1]-s['center'][1],s['start'][0]-s['center'][0])+t*s['sweep']
    return [s['center'][i]+s['radius']*v for i,v in enumerate((math.cos(a),math.sin(a)))]
def extents(s):
    pts=[s['start'],s['end']]
    if s['kind']!='line':
        for a in (0.,math.pi/2,math.pi,math.pi*1.5):
            p=[s['center'][0]+s['radius']*math.cos(a),s['center'][1]+s['radius']*math.sin(a)]
            if planar._on_arc(s,p):pts.append(p)
    return [min(p[0] for p in pts),min(p[1] for p in pts),max(p[0] for p in pts),max(p[1] for p in pts)]
def same_support(a,b):
    if a['kind']=='line' or b['kind']=='line':return False
    return close(a['center'],b['center']) and abs(a['radius']-b['radius'])<=TOL

def qualify(a):
    need(a.get('units')=='mm' and a.get('geometry_supported') is True,'GEOMETRY_SCOPE')
    bounds=a['bounds'];need(len(bounds)==6 and all(type(v) in (int,float) and math.isfinite(v) for v in bounds),'BOUNDS')
    need(all(bounds[k+3]>bounds[k]+TOL for k in range(3)),'DEGENERATE')
    z0,z1=bounds[2],bounds[5];body=a['body_tag']
    fm={f['tag']:f for f in a['faces']};em={e['tag']:e for e in a['edges']}
    need(len(fm)==len(a['faces']) and len(em)==len(a['edges']),'DUPLICATE_TOPOLOGY')
    bottoms=[f for f in fm.values() if f['uf_type']==22 and close(f['normal'],[0,0,-1]) and abs(f['bounds'][2]-z0)<TOL and abs(f['bounds'][5]-z0)<TOL]
    tops=[f for f in fm.values() if f['uf_type']==22 and close(f['normal'],[0,0,1]) and abs(f['bounds'][2]-z1)<TOL and abs(f['bounds'][5]-z1)<TOL]
    need(len(bottoms)==len(tops)==1,'BASE_TOP_UNIQUE');bottom,top=bottoms[0],tops[0]
    def adjacency(e):
        need(e['body_tag']==body and len(e['face_tags'])==2 and all(t in fm and e['tag'] in fm[t]['edge_tags'] for t in e['face_tags']),'EDGE_ADJACENCY')
    for f in fm.values():
        need(len(set(f['edge_tags']))==len(f['edge_tags']) and all(t in em for t in f['edge_tags']),'FACE_EDGE_IDENTITY')
        need(all(f['tag'] in em[t]['face_tags'] for t in f['edge_tags']),'FACE_RECIPROCAL_ADJACENCY')
    for e in em.values():adjacency(e)
    r=planar.recognize([em[t] for t in bottom['edge_tags']],z_mm=z0,depth_mm=z1-z0,units='mm')
    need(r['ok'],'BASE_LOOPS:'+str(r['diagnostics']))
    outer=[p for p in r['profiles'] if p['nesting_depth']==0]
    need(len(outer)==1 and all(p['nesting_depth']<=1 for p in r['profiles']),'SINGLE_OUTER')
    profile=outer[0]
    # Source executor uses CW, material on its right.
    ss=[planar._reverse(segment(em[row['edge_tag']],z0)) if not row['source_reversed'] else segment(em[row['edge_tag']],z0) for row in reversed(profile['ordered_edges'])]
    first=min(range(len(ss)),key=lambda i:(ss[i]['start'][0],ss[i]['start'][1]))
    ss=ss[first:]+ss[:first]
    need(planar._area(ss)<0,'CLOCKWISE')
    need(any(s['kind']!='line' for s in ss),'NO_CURVED_OUTER')
    bb=[extents(s) for s in ss]
    need(close([min(v[0] for v in bb),min(v[1] for v in bb),max(v[2] for v in bb),max(v[3] for v in bb)],[bounds[0],bounds[1],bounds[3],bounds[4]]),'BASE_EXTENTS')
    def on(p,s):
        return planar._segment_distance(p,s)<=TOL if s['kind']=='line' else planar._on_arc(s,p)
    def inside(p):return any(on(p,s) for s in ss) or planar._inside(p,ss) is True
    def contained(s):
        # Split at analytic crossings. Endpoint/midpoint-only tests are unsafe
        # for a chord crossing a concave circular cutout.
        if not inside(s['start']) or not inside(s['end']):return False
        cuts=[0.,1.]
        for outer_s in ss:
            hits=planar._intersections(s,outer_s)
            if hits is None:
                if s['kind']=='line' and outer_s['kind']=='line':
                    hits=[p for p in (outer_s['start'],outer_s['end']) if on(p,s)]
                elif same_support(s,outer_s):
                    hits=[p for p in (outer_s['start'],outer_s['end']) if on(p,s)]
                else:return False
            for p in hits:
                if s['kind']=='line':
                    d=[s['end'][i]-s['start'][i] for i in (0,1)];den=sum(v*v for v in d)
                    t=sum((p[i]-s['start'][i])*d[i] for i in (0,1))/den
                else:
                    a0=math.atan2(s['start'][1]-s['center'][1],s['start'][0]-s['center'][0])
                    ap=math.atan2(p[1]-s['center'][1],p[0]-s['center'][0])
                    t=((ap-a0)*(1 if s['sweep']>0 else -1))%(2*math.pi)/abs(s['sweep'])
                if -TOL<=t<=1+TOL:cuts.append(max(0.,min(1.,t)))
        cuts=sorted(set(cuts))
        return all(inside(point(s,(lo+hi)/2)) for lo,hi in zip(cuts,cuts[1:]))
    def line_inside(p,q):
        if math.dist(p,q)<=TOL:return inside(p)
        return contained(dict(kind='line',start=p,end=q))
    def box_inside(b):
        pts=[[b[0],b[1]],[b[0],b[4]],[b[3],b[4]],[b[3],b[1]]]
        return all(line_inside(p,q) for p,q in zip(pts,pts[1:]+pts[:1]))
    walls=[];proofs=[]
    for s in ss:
        e=em[s['edge_tag']];need(bottom['tag'] in e['face_tags'],'BASE_ADJACENCY')
        wall=fm[next(t for t in e['face_tags'] if t!=bottom['tag'])];walls.append(wall['tag'])
        wes=[em[t] for t in wall['edge_tags']];points=[];links={}
        for we in wes:
            for v in we['vertices']:need(z0-TOL<=v[2]<=z1+TOL,'WALL_Z_OVERHANG')
            aa,bb=map(key,we['vertices'])
            if aa!=bb:links.setdefault(aa,set()).add(bb);links.setdefault(bb,set()).add(aa)
            points.extend(we['vertices'])
        if s['kind']=='line':
            need(wall['uf_type']==22,'PLANAR_WALL')
            d=[s['end'][i]-s['start'][i] for i in (0,1)];length=math.hypot(*d)
            normal=[-d[1]/length,d[0]/length,0.]
            need(close(wall['normal'],normal),'WALL_NORMAL')
            need(all(we['linear'] and not we['circular'] for we in wes),'PLANAR_WALL_CURVES')
            need(all(on(v[:2],s) for v in points),'WALL_OVERHANG')
        else:
            arc=em[s['edge_tag']]['arc_geometry'];need(not em[s['edge_tag']].get('arc_geometry_error'),'ARC_EVIDENCE')
            need(wall['uf_type']==16 and close([abs(v) for v in wall['direction']],[0.,0.,1.]),'CYLINDER_AXIS')
            need(close(wall['point'][:2],s['center']) and abs(wall['radius']-s['radius'])<=TOL,'CYLINDER_RADIUS')
            sample=wall['normal_sample_point'];radial=[(sample[i]-s['center'][i])/s['radius'] for i in (0,1)]
            sign=-1 if s['sweep']>0 else 1
            need(close(wall['normal'],[sign*radial[0],sign*radial[1],0.]),'CYLINDER_OUTWARD_NORMAL')
            arcs=[we for we in wes if we['circular']];need(len(arcs)==2,'CYLINDER_TWO_RIMS')
            heights=[]
            for we in arcs:
                need(abs(we['vertices'][0][2]-we['vertices'][1][2])<=TOL,'TILTED_RIM')
                actual=segment(we,z0)
                need(same_support(s,actual) and abs(abs(actual['sweep'])-abs(s['sweep']))<=TOL and on(point(actual,.5),s),'CYLINDER_RIM_MISMATCH')
                heights.append(we['vertices'][0][2])
            need(abs(min(heights)-z0)<=TOL and max(heights)>z0+TOL,'CYLINDER_HEIGHT')
            for we in wes:
                if we in arcs:continue
                need(we['linear'] and not we['circular'] and close(we['vertices'][0][:2],we['vertices'][1][:2]),'CYLINDER_SIDE')
                need(any(close(we['vertices'][0][:2],p) for p in (s['start'],s['end'])),'CYLINDER_SIDE_POSITION')
            ex=extents(s)
            need(close(wall['bounds'],[ex[0],ex[1],min(heights),ex[2],ex[3],max(heights)]),'CYLINDER_BOUNDS')
        if links:
            need(all(len(v)==2 for v in links.values()),'WALL_OPEN_LOOP')
            seen=set();todo=[next(iter(links))]
            while todo:
                v=todo.pop()
                if v in seen:continue
                seen.add(v);todo.extend(links[v]-seen)
            need(len(seen)==len(links),'WALL_MULTIPLE_LOOPS')
        if s['kind']=='line':
            ext=[min(v[k] for v in points) for k in range(3)]+[max(v[k] for v in points) for k in range(3)]
            need(close(ext,wall['bounds']) and abs(ext[2]-z0)<=TOL,'WALL_BOUNDS')
        proofs.append(dict(face_tag=wall['tag'],edge_tags=sorted(wall['edge_tags']),type=wall['uf_type'],bounds=wall['bounds']))
    need(len(set(walls))==len(walls),'DISTINCT_WALLS')
    for f in fm.values():
        if f['tag'] in walls:continue
        if f['uf_type']!=22:
            need(box_inside(f['bounds']),'CURVED_FACE_OVERHANG');continue
        need(abs(f['normal'][2])<=TOL or abs(abs(f['normal'][2])-1)<=TOL,'INCLINED_PLANE')
        for tag in f['edge_tags']:
            e=em[tag]
            if e['linear']:need(line_inside(e['vertices'][0][:2],e['vertices'][1][:2]),'EDGE_OVERHANG')
            elif e['circular']:need(contained(segment(e,z0)),'ARC_OVERHANG')
            else:
                others=[fm[t] for t in e['face_tags'] if t!=f['tag']]
                need(len(others)==1 and box_inside(others[0]['bounds']),'SPLINE_OVERHANG')
    boundary=[]
    for s in ss:
        row=dict(kind=s['kind'],source_edge_tag=s['edge_tag'],start=[*s['start'],z1],end=[*s['end'],z1])
        if s['kind']!='line':row.update(center=[*s['center'],z1],radius=s['radius'],sweep=s['sweep'])
        boundary.append(row)
    return dict(body_tag=body,bounds=bounds,outer_plane_tags=walls+[bottom['tag'],top['tag']],
                bottom_edge_tags=[s['edge_tag'] for s in ss],boundary_segments=boundary,
                boundary_origin='actual analytic line/arc bottom perimeter projected along ABS +Z to body top',
                wall_proof=proofs,signed_area_xy=planar._area(ss),internal_loops=len(r['profiles'])-1,
                qualification='one simple analytic perimeter; actual outward vertical planar/cylindrical walls; contained remaining geometry',
                original_general_recognition_equivalence=False)

def ordered(data,kind):
    rect=data['rectangle']
    rows=copy.deepcopy(rect.get('boundary_segments'))
    if rows is None:
        pts=rect['vertices']
        rows=[dict(kind='line',start=a,end=b) for a,b in zip(pts,pts[1:]+pts[:1])]
    return rows[1:]+rows[:1] if kind==103 else rows

def arc_frame(row):
    x=[(row['start'][i]-row['center'][i])/row['radius'] for i in range(3)]
    sign=1 if row['sweep']>0 else -1
    y=[-sign*x[1],sign*x[0],0.]
    return x,y,[0.,0.,float(sign)]

def create(part,rows,nx):
    curves=[]
    for r in rows:
        if r['kind']=='line':obj=part.Curves.CreateLine(nx.Point3d(*r['start']),nx.Point3d(*r['end']))
        else:
            x,y,z=arc_frame(r)
            obj=part.Curves.CreateArc(nx.Point3d(*r['center']),nx.Vector3d(*x),nx.Vector3d(*y),float(r['radius']),0.,abs(r['sweep']))
        curves.append(obj)
    return curves

def read(obj,row,uf):
    kind=type(obj).__name__
    if row['kind']=='line':
        need(kind=='Line','BOUNDARY_TYPE')
        start=[obj.StartPoint.X,obj.StartPoint.Y,obj.StartPoint.Z];end=[obj.EndPoint.X,obj.EndPoint.Y,obj.EndPoint.Z]
        need(close(start,row['start']) and close(end,row['end']),'BOUNDARY_POSITION')
        return dict(start=start,end=end)
    need(kind=='Arc','BOUNDARY_TYPE')
    d=uf.Curve.AskArcData(obj.Tag);matrix=list(uf.Csys.AskMatrixValues(d.MatrixTag))
    x,y,z=arc_frame(row)
    need(close(matrix,x+y+z),'BOUNDARY_ARC_FRAME')
    # ArcCenter from UF is in its arc CSYS; use NXOpen world center explicitly.
    center=[obj.CenterPoint.X,obj.CenterPoint.Y,obj.CenterPoint.Z]
    need(close(center,row['center']) and abs(obj.Radius-row['radius'])<=TOL,'BOUNDARY_ARC_RADIUS_CENTER')
    need(abs(obj.StartAngle)<=TOL and abs(obj.EndAngle-abs(row['sweep']))<=TOL,'BOUNDARY_ARC_SWEEP')
    return dict(kind='arc',center=center,radius=float(obj.Radius),start_angle=float(obj.StartAngle),end_angle=float(obj.EndAngle),matrix=matrix)
