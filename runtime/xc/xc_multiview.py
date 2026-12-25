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
    ports=[];tips=[]
    for t in b.adj[wall].values():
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
    scan=report if key=='+Z' else report.get('other_directions',{}).get(key,{})
    return (scan.get('status')=='ok' and scan.get('restored') is True and
            same(scan.get('direction',[]),AXES[key]))


def observations(b,report):
    """Require both an NX observation and geometric evidence on this solid."""
    sinks={frozenset(ts):(kind,d) for kind,ts,d in sink_groups(b)}
    by_set=defaultdict(list)
    for g in report['regions']:
        key=g['axis'];tags=frozenset(g['face_tags']);types=set(g['types'])
        if (not tags or key not in AXES or not _active(report,key) or
            len(tags)!=len(g['face_tags']) or not tags<=b.faces.keys() or not b.connected(tags)):continue
        v=g.get('native_values') or {}
        axis=AXES[key]
        try:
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
        except REJECT:continue
        by_set[tags].append((kind,dict(d,native_types=sorted(types))))
    for tags,records in by_set.items():
        kind,d=records[0]
        if not all(k==kind and near(e['depth_mm'],d['depth_mm']) for k,e in records):continue
        axes=sorted({tuple(e['access_axis']) for _,e in records},reverse=True)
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
    for g in report['regions']:
        if (AXES.get(g['axis'])!=axis or len(g['face_tags'])!=1 or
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
    def links(f):return [v for v in faces.values() if v!=f and edges(f)&edges(v)]
    matches=[]
    for back in links(floor):
        if back['uf_type']!=22 or len(edges(back))!=8:continue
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
        if len(ring)!=8 or any(len(edges(v))!=4 for v in ring):continue
        straight=[v for v in ring if v['uf_type']==22]
        arcs=[v for v in ring if v['uf_type']==16]
        if len(straight)!=4 or len(arcs)!=4:continue
        radius=arcs[0]['radius']
        if radius<=0 or 2*radius>=min(b[j+3]-b[j],b[5]-b[2]):continue
        if any(abs(v['direction'][i])<.999999 or not same(v['radius'],radius) for v in arcs):continue
        if any(not any(v['normal'][h]*s>.999999 and same(v['bounds'][h],b[h if s>0 else h+3])
                       for v in straight) for h in (j,2) for s in (1,-1)):continue
        if any(not (same(v['bounds'][i],min(b[i],entry)) and same(v['bounds'][i+3],max(b[i],entry)))
               for v in ring):continue
        mouths=[v for v in faces.values() if v['uf_type']==22 and v['normal'][i]*sign>.999999
                and same(v['bounds'][i],entry) and all(len(edges(v)&edges(w))==1 for w in ring)]
        if len(mouths)!=1:continue
        mouth,=mouths
        def closed(v):
            neighbours=arcs if v in straight else straight
            segments=[edges(v)&edges(w) for w in [back,mouth]+neighbours]
            return sum(map(len,segments))==4 and len(set().union(*segments))==4
        if not all(closed(v) for v in ring):continue
        axis=tuple(sign if k==i else 0 for k in range(3))
        matches.append(dict(feature=item['feature_id'],axis=axis,radius=radius,depth=depth,
                            height=b[5]-b[2],back=back['tag'],tags=sorted(v['tag'] for v in ring+[back])))
    if len(matches)==1:return matches[0]


def supplement(b,report,items,refs,insert):
    if (b.invalid or report.get('status')!='ok' or not report.get('restored') or b.a.get('units')!='mm'
        or not report.get('face_inventory') or not report.get('regions')):return
    inv=report['face_inventory']
    claimed=set()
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
                    if set(g.get('feature_ids',[]))-retired-{key}:continue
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
