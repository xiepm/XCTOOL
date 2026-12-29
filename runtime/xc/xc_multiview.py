"""Reconcile directional NX observations on the same optimized solid.

This layer supplies geometric evidence only. It owns no machining strategies.
All directions point outwards. An NX search from the exit is not an entrance.
"""
from collections import defaultdict
import math

from xc_feature_coverage import dot, sub
from xc_nx_regions import EPS, near, same, _components
from xc_nx_bore_groups import ring, check

BASIS='nx_multiview'
AXES={s+k:tuple(n if i==j else 0 for i in range(3))
      for j,k in enumerate('XYZ') for s,n in (('+',1),('-',-1))}
KINDS={
    'mv_sink_through':('round_hole','锥口通孔','从大口侧复核沉头、直孔与背面出口'),
    'mv_sink_blind':('round_hole','带锥口的锥底盲孔','核对锥口、有效直段、钻尖及螺纹要求'),
    'mv_boss':('boss','倒角圆凸台','保留圆柱和顶缘倒角，核对根部余量'),
    'mv_rectangle':('closed_pocket','圆角矩形腔','核对侧壁、腔底、转角和邻腔'),
    'mv_closed':('closed_pocket','异形封闭腔','核对轮廓、共享壁和凸台保护'),
    'mv_open':('open_pocket','开放腔','核对开口、腔底和保护壁'),
    'mv_slot':('slot','矩形槽','复核局部槽口、共享壁和端部过渡'),
    'mv_notch':('open_pocket','外缘缺口','复核贯穿范围与相邻开口'),
    'mv_profile':('region','整体外轮廓','整体外缘投影，分层与夹持范围待核'),
    'mv_land':('planar_face','分层台面','核对台面分层、内环和相邻保护壁'),
    'mv_boss_land':('boss','带孔凸台端部','核对凸台根部及与邻壁的交界'),
    'mv_transition':('region','轮廓过渡壁','核对过渡半径、刀具和相邻保护壁'),
    'mv_bevel':('region','外缘倒角带','核对倒角宽度和转角连接'),
}
FRAME={'POCKET_RECTANGULAR_STRAIGHT':'mv_rectangle','POCKET_CLOSED':'mv_closed',
       'POCKET_OPEN':'mv_open','SIDE_NOTCH_RECTANGULAR':'mv_notch','SLOT_RECTANGULAR':'mv_slot'}
REJECT=(KeyError,ValueError,TypeError,IndexError,StopIteration,ArithmeticError)


def _edge(b,t,u):
    e,=[b.edges[k] for k,v in b.adj[t].items() if v==u]
    return e


def _axial(b,t,axis,sense):
    f=b.faces[t]
    check(f['sense']==sense and near(abs(dot(f['direction'],axis)),1.)
          and near(f['uv_bounds'][1]-f['uv_bounds'][0],math.tau))
    return f


def _offset(p,q,axis):
    v=sub(p,q)
    n=dot(v,axis)
    check(same(v,[x*n for x in axis]))
    return n


def _rim(b,t,u,axis):
    e=_edge(b,t,u)
    c=e['arc_geometry']['center'];r=e['arc_geometry']['radius']
    check(r>EPS)
    ring(e,axis,c,r)
    return c,r


def _support(b,t,axis,p):
    f=b.faces[t]
    check(t not in b.invalid and f['uf_type']==22 and same(f['normal'],axis)
          and near(dot(sub(p,f['point']),axis),0.) and len(b.adj[t])>1)


def sink(b,wall):
    """Read a complete analytic countersink from the UF arcs, independently of FBM."""
    f=b.faces[wall]
    check(f['uf_type']==16 and f['sense']==-1 and wall not in b.invalid and len(b.adj[wall])==2)
    return _sink_ends(b,wall,b.adj[wall].values())


def _sink_ends(b,wall,ends):
    f=b.faces[wall]
    ports=[];tips=[]
    for t in ends:
        n=b.faces[t]
        check(t not in b.invalid)
        if n['uf_type']==22:tips.append(t)
        elif n['uf_type']==17 and len(b.adj[t])==2:ports.append(t)
        elif n['uf_type']==17 and len(b.adj[t])==1:tips.append(t)
        else:check(False)
    cone,=ports
    end,=tips
    plane,=[j for j in b.adj[cone].values() if j!=wall]
    axis=b.faces[plane]['normal']
    axis,=[v for v in AXES.values() if same(axis,v)]
    c=_axial(b,cone,axis,-1)
    _axial(b,wall,axis,-1)
    entry,big=_rim(b,cone,plane,axis)
    start,small=_rim(b,wall,cone,axis)
    stop,r=_rim(b,wall,end,axis)
    _support(b,plane,axis,entry)
    h=_offset(entry,start,axis)
    length=_offset(start,stop,axis)
    check(h>EPS and length>EPS and big>small+EPS and near(small,r) and near(r,f['radius']))
    check(0<c['radius2']<math.pi/2 and near(h*math.tan(c['radius2']),big-small))
    check(near(c['radius'],big-_offset(entry,c['point'],axis)*math.tan(c['radius2'])))
    _offset(entry,f['point'],axis)
    depth=h+length
    tags={wall,cone}
    d=dict(access_axis=list(axis),seed_face_tags=[wall],entry_center_mm=entry,entry_face_tag=plane,
           diameter_mm=2*r,second_diameter_mm=2*big,shoulder_depth_mm=h,
           cylinder_length_mm=length,point_angle_deg=math.degrees(2*c['radius2']))
    if b.faces[end]['uf_type']==22:
        _support(b,end,[-v for v in axis],stop)
        d.update(exit_face_tag=end)
        kind='mv_sink_through'
    else:
        tip=_axial(b,end,axis,-1)
        angle=tip['radius2']
        check(0<angle<math.pi/2)
        depth+=r/math.tan(angle)
        check(near(_offset(entry,tip['point'],axis)+tip['radius']/math.tan(angle),depth))
        tags.add(end)
        d.update(bottom_face_tags=[end])
        kind='mv_sink_blind'
    d.update(depth_mm=depth,cone_face_tags=sorted(tags-{wall}))
    return kind,tags,d


def _cross_axis(actual,expected):
    # A near-unit dot product alone can hide a transverse tilt.
    check(len(actual)==3 and all(type(x) in (int,float) and math.isfinite(x) for x in actual)
          and min(math.dist(actual,expected),math.dist(actual,[-v for v in expected]))<=EPS)


def _external(b,tag,p,n):
    """Limit this diagnostic to observable opposed exterior datum planes."""
    axis,=[u for u in AXES.values() if same(n,u)]
    j=next(i for i,v in enumerate(axis) if v)
    z=b.a['bounds'][j+(3 if axis[j]>0 else 0)]
    _support(b,tag,axis,p)
    check(near(p[j],z) and same(b.faces[tag]['bounds'][j::3],[z,z]))


def _intersection_loop(edges,first,radius,axis,port,side_radius,outward):
    """One closed intersection on both measured cylinders, before the side port."""
    # An imported loop may consist of one periodic curve or several trims.
    # Only a single closed connected chain is usable.
    points=[]
    for e in edges:
        check(e['linear'] is False and e['circular'] is False and not e.get('arc_geometry')
              and not e.get('arc_geometry_error') and len(e['vertices'])==2)
        for p in e['vertices']:
            check(len(p)==3 and all(type(x) in (int,float) and math.isfinite(x) for x in p))
            for center,normal,r in ((first,axis,radius),(port,outward,side_radius)):
                dv=sub(p,center)
                distance=dot(dv,normal)
                check(near(math.dist(dv,[distance*u for u in normal]),r))
            check(dot(sub(p,first),outward)>EPS and dot(sub(p,port),outward)<-EPS)
        points.append(e['vertices'])
    start,current=points.pop()
    while points:
        check(not same(current,start))
        (i,j),=[(i,j) for i,pair in enumerate(points) for j,p in enumerate(pair) if same(current,p)]
        current=points.pop(i)[1-j]
    check(same(current,start))


def _transverse_ports(b,wall,peers,d):
    """Require opposed exterior side ports and a reciprocal cut on each side.

    The larger cylinder may have an intact top, neck and exit. Do not clear
    its original rejection or manufacture an observed setup from this proof.
    """
    check(len(peers)==2)
    first=d['entry_center_mm'];axis=d['access_axis'];radius=d['diameter_mm']/2
    ports=[]
    for t in sorted(peers):
        other=b.faces[t]
        plane,=[u for u in b.adj[t].values() if u!=wall]
        normal=b.faces[plane]['normal']
        check(t not in b.invalid and len(normal)==3 and near(math.hypot(*normal),1.)
              and near(dot(normal,axis),0.))
        _cross_axis(other['direction'],normal)
        _axial(b,t,normal,-1)
        center,r=_rim(b,t,plane,normal)
        _cross_axis(_edge(b,t,plane)['arc_geometry']['axis'],normal)
        check(r>EPS and near(r,other['radius']))
        _external(b,plane,center,normal)
        _offset(center,other['point'],normal)
        # The small disk stays strictly inside the axial span of the wall.
        v=sub(center,first)
        height=-dot(v,axis)
        span=dot(v,normal)
        check(d.get('shoulder_depth_mm',0.)+r+EPS<height<d['depth_mm']-r-EPS and span>radius+EPS)
        check(math.dist(v,[span*u-height*w for u,w in zip(normal,axis)])+r<radius-EPS)
        edges=[b.edges[e] for e,u in b.adj[t].items() if u==wall]
        check(edges)
        _intersection_loop(edges,first,radius,axis,center,r,normal)
        ports.append((center,r,normal))
    (a,r,n),(c,s,m)=ports
    check(near(r,s) and same(n,[-x for x in m]) and _offset(a,c,n)>EPS)
    return r


def crossed_port(b,wall):
    """Bounded geometric review, never a normal sink() or a plan candidate."""
    f=b.faces[wall]
    check(f['uf_type']==16 and f['sense']==-1 and wall not in b.invalid)
    neighbours=list(b.adj[wall].values())
    peers={t for t in neighbours if b.faces[t]['uf_type']==16}
    check(len(peers)==2)
    ends=[t for t in neighbours if t not in peers]
    check(len(ends)==2 and len(set(ends))==2)
    if any(b.faces[t]['uf_type']==17 for t in ends):
        kind,tags,d=_sink_ends(b,wall,ends)
        check(kind=='mv_sink_through')
    else:
        # The ordinary axial inventory in this review uses +Z. Require the
        # opposite real exit, never the floor of a pocket.
        axis=AXES['+Z']
        entry,=[t for t in ends if same(b.faces[t]['normal'],axis)]
        exit_tag,=[t for t in ends if t!=entry]
        first,r=_rim(b,wall,entry,axis)
        last,s=_rim(b,wall,exit_tag,axis)
        _support(b,entry,axis,first)
        _support(b,exit_tag,AXES['-Z'],last)
        _axial(b,wall,axis,-1)
        _offset(first,f['point'],axis)
        depth=_offset(first,last,axis)
        check(depth>EPS and r>EPS and near(r,s) and near(r,f['radius']))
        tags={wall}
        d=dict(access_axis=list(axis),entry_center_mm=first,depth_mm=depth,diameter_mm=2*r,
               entry_face_tag=entry,exit_face_tag=exit_tag,cone_face_tags=[],seed_face_tags=[wall])
    axis=d['access_axis']
    _external(b,d['entry_face_tag'],d['entry_center_mm'],axis)
    stop=_edge(b,wall,d['exit_face_tag'])['arc_geometry']['center']
    _external(b,d['exit_face_tag'],stop,[-v for v in axis])
    for t in tags:
        _cross_axis(b.faces[t]['direction'],axis)
        for e,u in b.adj[t].items():
            if u not in peers:_cross_axis(b.edges[e]['arc_geometry']['axis'],axis)
    sides=tags|peers
    used={e for t in sides for e in b.adj[t]}
    check(not any(used.intersection(b.faces[t]['edge_tags']) for t in b.invalid if t in b.faces))
    r=_transverse_ports(b,wall,peers,d)
    d['crossing_face_tags']=sorted(peers)
    return tags,d,2*r


def crossing_review(b,it,items):
    """Bind just the rejected original bore. Peers are references, not owners."""
    from xc_feature_coverage import _matches, _tags, _vector
    if (it.get('role')!='hole' or it.get('kind') not in ('unknown_bore','through_bore')
            or it.get('status')!='unsupported' or it.get('rows')!=[] or it.get('threads')
            or it.get('execution_ready') or b.a.get('units')!='mm'):return
    try:
        wall,=it['face_tags']
        check(_tags([wall]) and _tags([b.a['part_tag'],b.a['body_tag']]))
        if len(b.adj[wall])<4:return
        tags,d,side_diameter=crossed_port(b,wall)
        sides=tags|set(d['crossing_face_tags'])
        (i,h),=[(i,h) for i,h in enumerate(b.a['holes'],1)
                if sides.intersection(h['face_tags']) or any(s['face_tag'] in sides for s in h['segments'])]
        desc=it['descriptor']
        s,=h['segments']
        f=b.faces[wall]
        x,y=f['point'][:2];r=f['radius'];lo,hi=f['bounds'][2::3]
        check(it['feature_id']=='H_%03d'%i and h['face_tags']==desc['seed_face_tags']==[wall]
              and h['classification']=='analytic_candidate' and h['executable'] is False
              and not h.get('conical_entry') and not h.get('conical_bottom')
              and h['bottom_face_tags']==[] and s['face_tag']==wall and type(desc['segments']) is int
              and desc['segments']==1
              and desc['axial_segments']==[s] and _matches(desc['diameter_mm'],2*r)
              and _matches(desc['depth_mm'],hi-lo) and _vector(h['center'],[x,y,hi])
              and _vector(f['bounds'],[x-r,y-r,lo,x+r,y+r,hi])
              and _vector([s['diameter'],s['top_z'],s['bottom_z'],s['depth']],[2*r,hi,lo,hi-lo])
              and _vector([h['entry_z'],h['bottom_z'],h['depth']],[hi,lo,hi-lo]))
        for other in items:
            if other is it or other.get('role')!='hole':continue
            od=other.get('descriptor') or {}
            check(not tags.intersection(other['face_tags']) and not tags.intersection(od.get('seed_face_tags',()))
                  and not any(s['face_tag'] in tags for s in od.get('axial_segments',())))
        if h.get('crossing_face_tags'):
            check(_tags(h['crossing_face_tags']) and sorted(h['crossing_face_tags'])==d['crossing_face_tags'])
        conical=bool(d['cone_face_tags'])
        if conical:
            check(it['kind']=='unknown_bore' and h['kind']==h['termination']=='unknown' and h['through'] is False)
            cone,=d['cone_face_tags']
            if same(d['access_axis'],AXES['+Z']):
                above,below=cone,d['exit_face_tag']
                check(not h['entry_face_tags'] and h['exit_face_tags']==[below])
            else:
                check(same(d['access_axis'],AXES['-Z']))
                above,below=d['exit_face_tag'],cone
                check(h['entry_face_tags']==[above] and not h['exit_face_tags'])
        else:
            above,below=d['entry_face_tag'],d['exit_face_tag']
            check(it['kind']=='through_bore' and h['kind']==h['termination']=='through'
                  and h['through'] is True and h['entry_face_tags']==[above]
                  and h['exit_face_tags']==[below] and it['errors']==['AXIAL_INTERSECTION'])
        check(_vector(_edge(b,wall,above)['arc_geometry']['center'],[x,y,hi])
              and _vector(_edge(b,wall,below)['arc_geometry']['center'],[x,y,lo]))
        # No access axis, drill depth, native identity or side-wall ownership
        # is transferred to classification or to the selected table.
        dims={k:d[k] for k in ('seed_face_tags','cone_face_tags','crossing_face_tags','entry_face_tag',
                               'exit_face_tag','entry_center_mm','diameter_mm','second_diameter_mm') if k in d}
        label='锥口通孔与横孔相交' if conical else '通孔与横孔相交'
        note=('%s。孔壁 %d 的两条交线连接横孔壁 %s，实测主孔 D%g、横孔 D%g mm。'
              '须复核孔组和入口，不可作为独立钻孔。')%(
                  label,wall,'、'.join(map(str,d['crossing_face_tags'])),2*r,side_diameter)
        return note,dict(feature_id=it['feature_id'],entity='region',label=label,
                         basis='同一实体的闭合圆边、双向邻面和两侧相交边界，仅复核孔间关系',
                         dimensions=dims,face_tags=sorted(tags))
    except REJECT+(AttributeError,):return


def sink_groups(body):
    for t,f in body.faces.items():
        if f['uf_type']!=16:continue
        try:yield sink(body,t)
        except REJECT:continue


def _boss(b,tags,axis,v):
    wall,=[t for t in tags if b.faces[t]['uf_type']==16]
    cone,=[t for t in tags if b.faces[t]['uf_type']==17]
    cap,=tags-{cone,wall}
    check(len(b.adj[wall])==len(b.adj[cone])==2 and len(b.adj[cap])==1)
    base,=[t for t in b.adj[wall].values() if t!=cone]
    c=_axial(b,cone,axis,1);f=_axial(b,wall,axis,1)
    top,r=_rim(b,cone,cap,axis);joint,R=_rim(b,wall,cone,axis);p,r0=_rim(b,wall,base,axis)
    _support(b,base,axis,p)
    check(b.faces[cap]['uf_type']==22 and same(b.faces[cap]['normal'],axis))
    h=_offset(top,p,axis);step=_offset(top,joint,axis)
    check(R>r and h>step>EPS and near(R,r0) and near(f['radius'],R))
    check(0<c['radius2']<math.pi/2 and near(R-r,step*math.tan(c['radius2'])))
    check(near(h,v['DEPTH']) and near(2*R,v['DIAMETER']) and same(top,[v[k+'_POSITION'] for k in 'XYZ']))
    return dict(seed_face_tags=[cap],entry_center_mm=top,diameter_mm=2*R,depth_mm=h,
                second_diameter_mm=2*r,shoulder_depth_mm=step,access_axis=list(axis))


def _prismatic(f,axis):
    if f['uf_type']==22:return near(dot(f['normal'],axis),0.)
    return f['uf_type']==16 and near(abs(dot(f['direction'],axis)),1.)


def _frame(b,tags,axis,v,kind):
    floors=[t for t in tags if b.faces[t]['uf_type']==22 and same(b.faces[t]['normal'],axis)]
    origin=[v[k+'_POSITION'] for k in 'XYZ']
    depth=v['DEPTH']
    check(math.isfinite(depth) and depth>EPS)
    walls=tags-set(floors)
    check(len(walls)>=2 and all(_prismatic(b.faces[t],axis) for t in walls))
    d=dict(seed_face_tags=floors,side_face_tags=sorted(walls),depth_mm=depth,access_axis=list(axis))
    if kind=='mv_notch':
        check(not floors)
        for t in walls:
            pts=[dot(sub(origin,p),axis) for e in b.adj[t] for p in b.edges[e]['vertices']]
            check(near(min(pts),0.) and near(max(pts),depth))
        check(any(b.faces[t]['uf_type']==22 for t in walls))
    else:
        base,=floors
        f=b.faces[base]
        check(near(dot(sub(origin,f['point']),axis),depth))
        check(walls<=set(b.adj[base].values()))
        # Check local wall extension towards the entry. A shared wall may
        # extend past the nominal rim and is not a global depth witness.
        check(all(any(dot(sub(p,f['point']),axis)>EPS for e in b.adj[t]
                      for p in b.edges[e]['vertices']) for t in walls))
        if kind in ('mv_closed','mv_rectangle'):
            for e,t in b.adj[base].items():
                if t not in walls:
                    check(b.edges[e]['circular'] and near(abs(b.edges[e]['arc_geometry']['sweep_radians']),math.tau))
        if kind=='mv_rectangle':
            spans=sorted(f['bounds'][i+3]-f['bounds'][i] for i in range(3) if not axis[i])
            check(same(spans,sorted((v['LENGTH'],v['WIDTH']))) and v['RADIUS']>EPS)
            check(sum(b.faces[t]['uf_type']==16 and b.faces[t]['sense']==-1 and
                      near(b.faces[t]['radius'],v['RADIUS']) for t in walls)==4)
    if 'WIDTH' in v and 'LENGTH' in v:
        check(min(v['WIDTH'],v['LENGTH'])>EPS)
        d.update(length_mm=max(v['LENGTH'],v['WIDTH']),width_mm=min(v['LENGTH'],v['WIDTH']))
    return d

def _active(report,key):
    if report.get('status')!='ok' or report.get('restored') is not True:return False
    scan=report if key=='+Z' else report.get('other_directions',{}).get(key,{})
    direction=scan.get('direction')
    return (key in AXES and scan.get('status')=='ok' and scan.get('restored') is True and
            isinstance(direction,(tuple,list)) and all(type(x) in (int,float) for x in direction)
            and same(direction,AXES[key]))


def missing_views(report):
    """An empty successful query is distinct from a missing or unrestored view."""
    return [key for key in AXES if not _active(report,key) or not isinstance(
        (report if key=='+Z' else report['other_directions'][key]).get('features'),list)]


def inclined_axis(scan):
    axis=scan.get('direction')
    if (isinstance(axis,(list,tuple)) and len(axis)==3
            and all(type(x) in (int,float) and math.isfinite(x) for x in axis)
            and near(math.hypot(*axis),1.)):
        return tuple(axis)


def conflicting_views(report):
    """Keep a flattened region from hiding parameter failures or last-write wins.

    A single NX group can contain repeated Parametric results. Different
    families may have different attributes; repeated records of the same
    family must agree within the same view. Keep the raw observations intact.
    """
    seen={};conflicts=set()
    scans=[('+Z',report),*report.get('other_directions',{}).items()]
    scans.extend((run['axis'],run) for run in report.get('additional_queries',[]))
    scans.extend((inclined_axis(run),run) for run in report.get('inclined_queries',[]))
    for view,scan in scans:
        for g in scan.get('features',[]):
            tags=g.get('face_tags',())
            key=view,frozenset(tags)
            if (view is None or not tags or len(key[1])!=len(tags)
                    or any(type(t) is not int or t<=0 for t in tags)
                    or scan.get('status')!='ok' or scan.get('restored') is not True):
                conflicts.add(key)
                continue
            for obs in g.get('observations',[]):
                if obs.get('mode')!='Parametric':continue
                params=obs.get('parameters') or {}
                values=params.get('values')
                if (params.get('errors')!=[] or not isinstance(values,dict)
                        or seen.setdefault((key,obs.get('type')),values)!=values):
                    conflicts.add(key)
    return conflicts


def review_views(body,report,records,unassigned):
    """Project provenance, not access axes. One row per physical face set.

    A slot can be seen both from its floor normal and through either end.
    A split bore can also produce several smaller Legacy/Generic results.
    Neither situation justifies an extra owner or a new tool direction.
    """
    owners=defaultdict(set)
    members={r['id']:frozenset(r['face_tags']) for r in records}
    for key,tags in members.items():
        for t in tags:owners[t].add(key)
    residual=set(unassigned)-owners.keys()
    conflicts=conflicting_views(report)
    scans=[('+Z',report),*report.get('other_directions',{}).items()]
    scans.extend((r['axis'],r) for r in report.get('additional_queries',[]))
    raw=defaultdict(set)
    for view,run in scans:
        if not _active(report,view) or run.get('status')!='ok' or run.get('restored') is not True:continue
        for group in run.get('features',[]):
            tags=frozenset(group['face_tags'])
            if (view,tags) in conflicts:continue
            for obs in group.get('observations',[]):
                if obs.get('mode') in ('Parametric','Generic','Legacy') and obs.get('type'):
                    raw[view,tags].add(obs['type'])
    merged=defaultdict(set)
    for group in report.get('regions',[]):
        tags=frozenset(group['face_tags'])
        view=group['axis']
        if (not tags or len(tags)!=len(group['face_tags']) or not tags<=body.faces.keys()
                or any(type(t) is not int or t<=0 for t in tags) or tags&body.invalid
                or group.get('link')=='conflict'):continue
        names=raw.get((view,tags),set()) & set(group['types'])
        if not names:continue
        ids=group.get('feature_ids',[])
        if tags<=residual and not ids:
            if not body.connected(tags):continue
            key,role='','residual'
        else:
            possible=set().union(*(owners.get(t,()) for t in tags))
            if len(possible)!=1:continue
            key,=possible
            if (ids and ids!=[key]) or not tags<=members[key]:continue
            role='exact' if tags==members[key] else 'fragment'
            if role=='fragment' and not body.connected(tags):continue
        # Preserve the type and axis together. A union of the two lists
        # would wrongly associate a type with every direction in the group.
        merged[key,role,tuple(sorted(tags))].update((view,name) for name in names)
    for (key,role,tags),sources in sorted(merged.items()):
        yield key,role,tags,sorted(sources)


def _compatible(a,b):
    """Dimensions and the projected origin must agree across repeated views."""
    kind,d,v=a
    other,e,w=b
    if kind!=other:return False
    axis=d['access_axis']
    reverse=axis!=e['access_axis']
    if reverse and (kind!='mv_notch' or 'width_mm' not in d or
                    any(x+y for x,y in zip(axis,e['access_axis']))):return False
    for key in ('depth_mm','length_mm','width_mm','diameter_mm','second_diameter_mm'):
        if key in d or key in e:
            if key not in d or key not in e or not near(d[key],e[key]):return False
    for key in ('RADIUS','BOTTOM_RADIUS','ANGLE'):
        if key in v or key in w:
            if key not in v or key not in w or not near(v[key],w[key]):return False
    distance=d['depth_mm'] if reverse else 0.
    return all(near(v[k+'_POSITION']-distance*x,w[k+'_POSITION']) for k,x in zip('XYZ',axis))


def observations(b,report):
    """Require both an NX observation and geometric evidence on this solid."""
    sinks={frozenset(ts):(kind,d) for kind,ts,d in sink_groups(b)}
    by_set=defaultdict(list)
    rejected=set()
    conflicts=conflicting_views(report)
    for g in report['regions']:
        key=g['axis'];tags=frozenset(g['face_tags']);types=set(g['types'])
        if (not tags or key not in AXES or not _active(report,key) or
            any(type(t) is not int or t<=0 for t in tags) or len(tags)!=len(g['face_tags'])
            or not tags<=b.faces.keys() or not b.connected(tags)):continue
        v=g.get('native_values') or {}
        axis=AXES[key]
        # The exit of a countersink is a different observation, not a
        # conflicting second entrance. Unrelated label families stay separate.
        if tags in sinks:
            if not same(axis,sinks[tags][1]['access_axis']):continue
        elif not types.intersection(FRAME) and 'BOSS_ROUND_STRAIGHT' not in types:continue
        if (key,tags) in conflicts:
            rejected.add(tags)
            continue
        try:
            check(all(type(v[k]) in (int,float) and math.isfinite(v[k]) for k in
                      ('DEPTH','X_POSITION','Y_POSITION','Z_POSITION',
                       'X_ORIENTATION_D','Y_ORIENTATION_D','Z_ORIENTATION_D')))
            check(all(type(v[k]) in (int,float) and math.isfinite(v[k]) for k in
                      ('RADIUS','BOTTOM_RADIUS','ANGLE','LENGTH','WIDTH') if k in v))
            check(same([v[k+'_ORIENTATION_D'] for k in 'XYZ'],[-s for s in axis]))
            if tags in sinks:
                kind,d=sinks[tags]
                check('COUNTER_SUNK_HOLE' in types and same(axis,d['access_axis']))
                check(('STEP1HOLE' if kind=='mv_sink_through' else 'STEP1POCKET') in types)
                check(near(v['DEPTH'],d['depth_mm']) and near(v['DIAMETER_1'],d['diameter_mm'])
                      and same([v[k+'_POSITION'] for k in 'XYZ'],d['entry_center_mm']))
            elif types=={'BOSS_ROUND_STRAIGHT'}:
                kind='mv_boss';d=_boss(b,tags,axis,v)
            else:
                typ,=types.intersection(FRAME)
                kind=FRAME[typ]
                d=_frame(b,tags,axis,v,kind)
        except REJECT:
            rejected.add(tags)
            continue
        by_set[tags].append((kind,dict(d,native_types=sorted(types)),v))
    for tags,records in by_set.items():
        if tags in rejected:continue
        records.sort(key=lambda r:tuple(r[1]['access_axis']),reverse=True)
        if not all(_compatible(records[0],option) for option in records[1:]):continue
        kind,d,_=records[0]
        d['native_types']=sorted({name for _,e,_ in records for name in e['native_types']})
        axes=sorted({tuple(e['access_axis']) for _,e,_ in records},reverse=True)
        if len(axes)>1:
            if kind!='mv_notch' or len(axes)!=2 or any(x+y for x,y in zip(*axes)):continue
            d.update(observed_axes=list(map(list,axes)),access_axis=list(axes[0]))
        yield kind,set(tags),d


def _cycle(edges):
    # One connected cycle only. Reject open or branching rims, two separate
    # rims and degenerate point loops. Do not close gaps by rounding vertices.
    pts=[];adj=defaultdict(list)
    for e in edges:
        if not (e['linear'] or e.get('arc_geometry')):return False
        if len(e['vertices'])!=2 or not all(len(p)==3 and all(map(math.isfinite,p)) for p in e['vertices']):return False
        ends=[]
        for p in e['vertices']:
            hits=[i for i,q in enumerate(pts) if same(p,q)]
            if len(hits)>1:return False
            ends.append(hits[0] if hits else len(pts))
            if not hits:pts.append(p)
        if len(ends)!=2 or ends[0]==ends[1]:return False
        i,j=ends;adj[i].append(j);adj[j].append(i)
    if len(pts)<3 or any(len(v)!=2 for v in adj.values()):return False
    todo=[0];seen=set()
    while todo:
        t=todo.pop()
        if t not in seen:
            seen.add(t);todo.extend(adj[t])
    return len(seen)==len(pts)


def _profile(b,axis):
    # Find an outside cap opposite several lateral cavities. Only use a
    # single closed perimeter reaching a full in-plane extent of the part.
    i=next(j for j,x in enumerate(axis) if x)
    bounds=b.a['bounds'];side=bounds[i+(3 if axis[i]<0 else 0)]
    for tag,f in b.faces.items():
        if (tag in b.invalid or f['uf_type']!=22 or not same(f['normal'],[-v for v in axis])
            or not near(f['point'][i],side) or
            not any(all(near(f['bounds'][s],bounds[s]) for s in (j,j+3)) for j in range(3) if j!=i)):continue
        rim=[];walls=set()
        for e,t in b.adj[tag].items():
            edge=b.edges[e]
            if edge.get('arc_geometry') and near(abs(edge['arc_geometry']['sweep_radians']),math.tau):continue
            rim.append(edge);walls.add(t)
        if not b.connected(walls) or not all(_prismatic(b.faces[t],axis) for t in walls):continue
        if not _cycle(rim):continue
        size=sorted(f['bounds'][j+3]-f['bounds'][j] for j in range(3) if i!=j)
        yield 'mv_profile',walls,dict(access_axis=list(axis),seed_face_tags=[],side_face_tags=sorted(walls),
            entry_face_tag=tag,length_mm=size[1],width_mm=size[0])


def _lands(b,axis,report,used):
    i=next(j for j,x in enumerate(axis) if x)
    end=b.a['bounds'][i+(3 if axis[i]>0 else 0)]
    conflicts=conflicting_views(report)
    for g in report['regions']:
        if (AXES.get(g['axis'])!=axis or len(g['face_tags'])!=1 or
            (g['axis'],frozenset(g['face_tags'])) in conflicts or
            not any(k.startswith('SURFACE_PLANAR') for k in g['types'])):continue
        t,=g['face_tags']
        if t not in b.faces or t in b.invalid or t in used:continue
        f=b.faces[t];depth=(end-f['point'][i])*axis[i]
        if f['uf_type']!=22 or depth<EPS or not same(f['normal'],axis):continue
        if set(b.adj[t].values())&b.invalid:continue
        d=dict(access_axis=list(axis),seed_face_tags=[t],depth_mm=depth,native_types=g['types'])
        if len(b.adj[t])==2 and 'SURFACE_PLANAR_ROUND' in g['types']:
            try:
                u,=[u for u in b.adj[t].values() if b.faces[u]['uf_type']==16 and b.faces[u]['sense']==1]
                v,=set(b.adj[t].values())-{u}
                center,r=_rim(b,u,t,axis);inner,rr=_rim(b,v,t,axis)
                check(same(center,inner) and rr<r and b.faces[v]['sense']==-1 and
                      _prismatic(b.faces[u],axis) and near(b.faces[u]['radius'],r))
                d.update(diameter_mm=2*r,side_face_tags=[u])
                yield 'mv_boss_land',{t,u},d
            except REJECT:pass
            continue
        perimeter=[b.edges[e] for e in b.adj[t] if not near(abs(
                   b.edges[e].get('arc_geometry',{}).get('sweep_radians',0)),math.tau)]
        if _cycle(perimeter):
            yield 'mv_land',{t},d


def _bevels(b,axis):
    # Closed 45-degree edge bands on an outer support. Keep open fragments
    # and unverified conical surfaces in the residual inventory.
    i=next(j for j,x in enumerate(axis) if x)
    end=b.a['bounds'][i+(3 if axis[i]>0 else 0)]
    for t,f in b.faces.items():
        if (t in b.invalid or f['uf_type']!=22 or not same(f['normal'],axis)
                or not near(end,f['point'][i])):continue
        ring_tags=set(b.adj[t].values())
        if len(ring_tags)<4 or not b.connected(ring_tags):continue
        if not _cycle([b.edges[e] for e in b.adj[t]]):continue
        spans=[]
        for e,u in b.adj[t].items():
            g=b.faces[u]
            if g['uf_type']==22 and near(dot(g['normal'],axis),math.sqrt(.5)):pass
            elif (g['uf_type']==17 and g['sense']==1 and near(g['radius2'],math.pi/4)
                  and near(abs(dot(g['direction'],axis)),1.)):pass
            else:break
            others=set(b.adj[u].values())-{t}
            if len(others&ring_tags)!=2 or len(others-ring_tags)!=1:break
            far,=others-ring_tags
            if far in b.invalid or not _prismatic(b.faces[far],axis):break
            pts=_edge(b,u,far)['vertices']
            spans.extend((end-p[i])*axis[i] for p in pts)
        else:
            if spans and min(spans)>EPS and near(min(spans),max(spans)):
                yield 'mv_bevel',ring_tags,dict(access_axis=list(axis),seed_face_tags=[],
                        width_mm=min(spans),slope_deg=45.)


def candidates(b,report):
    items=list(observations(b,report))
    yield from items
    # A broadside outline is distinct from the pockets which share its
    # boundary. Do not infer an outline from a hole-only solid.
    floors=defaultdict(set)
    for kind,tags,d in items:
        if kind in ('mv_rectangle','mv_open','mv_closed'):
            floors[tuple(d['access_axis'])].update(d['seed_face_tags'])
    used={t for _,ts,_ in items for t in ts}
    for axis,levels in floors.items():
        if len(levels)<2:continue
        extra=list(_profile(b,axis))+list(_lands(b,axis,report,used))+list(_bevels(b,axis))
        yield from extra
        covered=used|{t for _,ts,_ in extra for t in ts}|set(report['face_inventory']['reference_faces'])
        yield from _strips(b,axis,covered)

def _strips(b,axis,used):
    # Verify the two opposite sections of each remaining ruled transition.
    # Identical arcs/lines translated along the extrusion axis, joined by
    # two parallel generators. Never absorb an arbitrary leftover cylinder.
    strips=set()
    for t in b.faces.keys()-used-b.invalid:
        f=b.faces[t]
        if not _prismatic(f,axis) or len(b.adj[t])!=4:continue
        if set(b.adj[t].values())&b.invalid:continue
        rims=[];sides=[]
        for e,u in b.adj[t].items():
            edge=b.edges[e]
            p,q=edge['vertices']
            if near(dot(sub(p,q),axis),0.) and u in used:rims.append(edge)
            elif edge['linear'] and near(abs(dot(sub(p,q),axis)),math.dist(p,q)):sides.append(edge)
        if len(rims)!=2 or len(sides)!=2:continue
        try:
            e,g=rims
            for s in sides:
                check(any(same(p,r) and same(q,z) for p,q in (s['vertices'],s['vertices'][::-1])
                          for r in e['vertices'] for z in g['vertices']))
            if f['uf_type']==16:
                arcs=[edge['arc_geometry'] for edge in rims]
                check(near(abs(arcs[0]['sweep_radians']),abs(arcs[1]['sweep_radians'])))
                check(abs(_offset(arcs[0]['center'],arcs[1]['center'],axis))>EPS)
                for edge,arc in zip(rims,arcs):
                    check(EPS<abs(arc['sweep_radians'])<math.tau-EPS)
                    ring(edge,axis,arc['center'],f['radius'],False)
            else:check(e['linear'] and g['linear'])
        except REJECT:continue
        strips.add(t)
    for ts in _components(b,strips):
        if not any(b.faces[t]['uf_type']==16 for t in ts):continue
        if not all(set(b.adj[t].values())<=used|ts for t in ts):continue
        yield 'mv_transition',ts,dict(access_axis=list(axis),seed_face_tags=[],side_face_tags=sorted(ts))


def enclosed_side_shape(item,faces,bounds):
    """Prove a blind side recess with four walls and four axial corner radii.

    The seed reported from above is the lower wall of the side pocket.
    Require two distinct, closed edge rings joined by the same eight faces.
    An enclosed void or an interrupted opening must not be approached.
    """
    seeds=item['dimensions'].get('seed_face_tags',[])
    if len(seeds)!=1 or item['face_tags']!=seeds:return
    floor=faces[seeds[0]]
    if floor['uf_type']!=22 or floor['normal'][2]<.999999:return
    def same(x,y):return abs(x-y)<1.e-5
    def edges(f):return set(f['edge_tags'])
    owners=defaultdict(set)
    for tag,face in faces.items():
        if face.get('tag')!=tag:return
        for e in face.get('edge_tags',()):owners[e].add(tag)
    def links(f):
        return [faces[t] for t in sorted(set().union(*(owners[e] for e in edges(f)))-{f['tag']})]
    matches=[]
    for back in links(floor):
        if back['uf_type']!=22 or len(back['edge_tags'])!=8 or len(edges(back))!=8:continue
        i=max((0,1),key=lambda j:abs(back['normal'][j]))
        sign=1 if back['normal'][i]>0 else -1
        if abs(back['normal'][i])<.999999:continue
        j=1-i
        b=back['bounds']
        entry=bounds[i+3 if sign>0 else i]
        depth=sign*(entry-b[i])
        if depth<=0 or not same(b[i],b[i+3]):continue
        if not all(bounds[h]+1.e-5<b[h]<b[h+3]<bounds[h+3]-1.e-5 for h in (j,2)):continue
        ring=links(back)
        if len(ring)!=8 or any(len(v['edge_tags'])!=4 or len(edges(v))!=4
                              or any(len(owners[e])!=2 for e in edges(v)) for v in ring):continue
        straight=[v for v in ring if v['uf_type']==22]
        arcs=[v for v in ring if v['uf_type']==16]
        if len(straight)!=4 or len(arcs)!=4:continue
        radius=arcs[0]['radius']
        if not math.isfinite(radius) or radius<=0 or 2*radius>=min(b[j+3]-b[j],b[5]-b[2]):continue
        if any(('sense' in v and v['sense']!=-1) or not same(abs(v['direction'][i]),1.)
               or not same(v['radius'],radius) for v in arcs):continue
        if any(not any(v['normal'][h]*s>.999999 and same(v['bounds'][h],b[h if s>0 else h+3])
                       for v in straight) for h in (j,2) for s in (1,-1)):continue
        if any(not (same(v['bounds'][i],min(b[i],entry)) and same(v['bounds'][i+3],max(b[i],entry)))
               for v in ring):continue
        mouths=[v for v in faces.values() if v['uf_type']==22 and v['normal'][i]*sign>.999999
                and same(v['bounds'][i],entry) and all(len(edges(v)&edges(w))==1 for w in ring)]
        if len(mouths)!=1:continue
        mouth,=mouths
        # Local valence alone also accepts two disconnected four-face loops.
        # Trace one alternating cycle and require both rims on every wall.
        neighbours={}
        for v in ring:
            if len(edges(v)&edges(back))!=1:break
            side=edges(v)-edges(back)-edges(mouth)
            adjacent=set().union(*(owners[e] for e in side))-{v['tag']}
            opposite=arcs if v in straight else straight
            if len(adjacent)!=2 or not adjacent<={w['tag'] for w in opposite}:break
            neighbours[v['tag']]=adjacent
        if len(neighbours)!=8:continue
        todo=[floor['tag']];seen=set()
        while todo:
            t=todo.pop()
            if t in seen:continue
            seen.add(t)
            todo.extend(neighbours[t]-seen)
        if seen!=neighbours.keys():continue
        axis=tuple(sign if k==i else 0 for k in range(3))
        matches.append(dict(feature=item['feature_id'],axis=axis,radius=radius,depth=depth,
                            height=b[5]-b[2],back=back['tag'],tags=sorted(v['tag'] for v in ring+[back])))
    if len(matches)==1:return matches[0]


def supplement(b,report,items,refs,insert):
    # Recheck linked observations and rows after the graph/body preflight.
    previews=[it for it in items if it.get('role')=='hole' and 'dimension_options' in it]
    if previews:
        from xc_feature_coverage import axial_diagnostics,hold_axial_preview
        invalid=axial_diagnostics(items,b,report)
        for it in previews:
            issue=invalid.get(it['feature_id'])
            if issue:hold_axial_preview(it,issue)
            elif 'AXIAL_BODY_PENDING' in it.get('errors',[]):
                it['errors']=[e for e in it['errors'] if e!='AXIAL_BODY_PENDING']
    if (b.invalid or not _active(report,'+Z') or b.a.get('units')!='mm'
        or not report.get('face_inventory') or not report.get('regions')):return
    inv=report['face_inventory']
    claimed=set()
    conflicts=conflicting_views(report)
    for kind,tags,d in candidates(b,report):
        if not b.connected(tags):continue
        hole=kind.startswith('mv_sink')
        # Never displace named tools, template rows, threads or other qualified
        # regions. Shared walls are meaningful for a profile and its cavities.
        old=[i for i in items if set(i['face_tags'])&tags and not (i['kind']=='exterior'
              and i.get('descriptor',{}).get('region','').startswith('top reference only'))]
        if any(set(i['face_tags'])==tags and i['kind']==kind for i in old):continue
        replace=[]
        for it in old:
            faces=set(it['face_tags'])
            if it.get('descriptor',{}).get('native_basis')==BASIS and not hole and it['role']=='frame':continue
            if (it.get('rows') or it.get('threads') or it.get('execution_ready') or
                it.get('status')!='unsupported'):break
            if hole and it['kind']=='unknown_bore' and it.get('role')=='hole' and faces<=tags:replace.append(it)
            elif not hole and it['kind']=='planar_region' and faces<=tags:
                if kind=='mv_rectangle':
                    prior=enclosed_side_shape(dict(it,dimensions=it['descriptor']),b.faces,b.a['bounds'])
                    if prior and set(prior['tags'])==tags:break  # existing parameterized side-pocket route
                replace.append(it)
            elif (kind=='mv_notch' and it['kind']=='through_notch' or
                  kind=='mv_open' and it['kind']=='open_slot_region') and faces==tags:replace.append(it)
            else:break
        else:
            if len(replace)>1 and any(x['kind']!='planar_region' for x in replace):continue
            if any(set(x['face_tags'])==tags and x not in replace for x in old):continue
            d.update(native_basis=BASIS)
            if len(replace)==1:
                entry=replace[0]
                entry.update(kind=kind,descriptor=d,face_tags=sorted(tags),execution_ready=False)
            else:
                entry=insert(items,inv,refs,kind,'hole' if hole else 'frame',tags,d)
                for x in replace:
                    items.remove(x)
                    if x['feature_id'] in inv['supplement_ids']:inv['supplement_ids'].remove(x['feature_id'])
            if hole:entry['threads']=[x for x in report.get('threads',[]) if x.get('face_tag') in tags]
            key=entry['feature_id']
            retired={x['feature_id'] for x in replace}
            for g in report['regions']:
                group=set(g['face_tags'])
                if group==tags or (group<tags and retired.intersection(g.get('feature_ids',[]))):
                    if (not _active(report,g['axis']) or (g['axis'],frozenset(group)) in conflicts
                            or len(group)!=len(g['face_tags'])
                            or not group):continue
                    if set(g.get('feature_ids',[]))-retired-{key}:continue
                    observed=d.get('observed_axes') or [d['access_axis']]
                    # The only permitted reverse-only link is the exit of
                    # the same verified through countersink, never a blind end.
                    axis=list(AXES[g['axis']])
                    if axis not in observed and not (kind=='mv_sink_through' and group==tags and
                        axis==[-x for x in d['access_axis']]):continue
                    g['feature_ids']=[key]
                    if g['axis']=='+Z':
                        g.setdefault('initial_link',g['link'])
                        # A view of a countersink from its exit is evidence
                        # for the same hole, never a +Z entry confirmation.
                        if hole and not same(AXES['+Z'],d['access_axis']):g['link']='other_setup'
                        else:g['link']='exact' if group==tags else 'contained'
            claimed.update(tags)
    if claimed:
        for name in ('reference_faces','unexplained','other_direction_only','planar_only','transition_only'):
            if name in inv:inv[name]=sorted(set(inv[name])-claimed)
        inv['instance_faces']=sorted(set(inv['instance_faces'])|claimed)
