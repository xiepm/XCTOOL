"""Measure intersecting cone mouths and their curved openings from NX edge evidence.

Regions here are review-only. The throat must be a full circle even where the
outer ring of the cone was split by a fillet. A trimmed arc is never a drill.
"""
import math
from collections import Counter
from xc_nx_regions import Body,near,same

BASIS='uf_clipped_rim'
KINDS={
    'clipped_countersink':('round_hole','相交锥口通孔','直孔与锥口分开核对，锥口被圆角截断，禁用整圈倒角或普通钻削'),
    'curved_opening':('slot','圆弧开口槽','槽端与锥口相交，按开口轮廓核对槽宽、圆角及刀具避让'),
    'rim_land':('boss','边缘凸台','按相邻基面和侧壁核对凸台轮廓及留量'),
    'support_end':('boss','带孔支脚端面','安装孔独立计数，支脚外壁与端面需核对装夹'),
    'profile_skin':('planar_face','异形板基面','保留孔口和凸台边界，按实际支承分面复核'),
    'contour_strip':('profile','外轮廓壁组','按相邻边贯通的外侧壁核对，保留圆角，不能据此直接闭合下刀')
}


def parallel(x,y):
    return same(x,y) or same(x,[-u for u in y])


def shift(c,d,u):
    return [x+d*y for x,y in zip(c,u)]


def ring(b,e,f):
    arc=b.edges[e].get('arc_geometry')
    if (arc and parallel(arc['axis'],f['direction']) and near(arc['radius'],f['radius'])
            and near(abs(arc['sweep_radians']),math.tau)):return arc['center']


def axial_plane(f,u):
    return f['uf_type']==22 and parallel(f['normal'],u)


def throat(b,t):
    f=b.faces[t]
    if (f['uf_type']!=16 or f['sense']!=-1 or len(b.adj[t])!=2 or
        not near(f['uv_bounds'][1]-f['uv_bounds'][0],math.tau)):return
    pairs=sorted((b.faces[j]['uf_type'],j,e) for e,j in b.adj[t].items())
    if [p[0] for p in pairs]!=[17,22]:return
    (_,cone,e),(_,out,k)=pairs
    c=b.faces[cone]
    a=ring(b,e,f);z=ring(b,k,f)
    if not a or not z or c['sense']!=-1 or not parallel(c['direction'],f['direction']):return
    u=[-x for x in b.faces[out]['normal']]
    flute=math.dist(a,z)
    if flute<=1.e-5 or not parallel(u,f['direction']) or not same(shift(z,flute,u),a):return
    end=[(i,j)for i,j in b.adj[cone].items() if j!=t]
    blends={j for _,j in end if b.faces[j]['uf_type']==19}
    ports=[(i,j) for i,j in end if b.faces[j]['uf_type']==22]
    if len(blends)!=1 or len(ports)!=1 or any(j not in blends|{ports[0][1]} for _,j in end):return
    tor,=blends
    arc,entry=ports[0]
    big=b.edges[arc].get('arc_geometry')
    if (not big or not parallel(big['axis'],u) or not same(b.faces[entry]['normal'],u)
        or not math.pi<abs(big['sweep_radians'])<math.tau-1.e-5 or big['radius']<=f['radius']):return
    h=math.dist(big['center'],a)
    if not same(shift(a,h,u),big['center']) or h<=1.e-5:return
    alpha=math.atan2(big['radius']-f['radius'],h)
    if not near(alpha,abs(c['radius2'])) or not b.connected({cone,t,tor}) or {entry,out}&b.invalid:return
    return dict(access_axis=u,diameter_mm=2*f['radius'],second_diameter_mm=2*big['radius'],
                depth_mm=flute+h,cylinder_length_mm=flute,shoulder_depth_mm=h,
                point_angle_deg=math.degrees(2*alpha),entry_center_mm=big['center'],
                entry_face_tag=entry,exit_face_tag=out,cone_face_tags=[cone],seed_face_tags=[t],
                crossing_face_tags=[tor],native_basis=BASIS)


def slot(b,d):
    tor,=d['crossing_face_tags'];g=b.faces[tor];u=d['access_axis']
    if not parallel(g['direction'],u) or g['radius2']<=0:return
    sides={j for j in b.adj[tor].values() if b.faces[j]['uf_type']==16}
    if len(sides)!=3 or any(not parallel(b.faces[j]['direction'],u) for j in sides):return
    half=[j for j in sides if near(b.faces[j]['uv_bounds'][1]-b.faces[j]['uv_bounds'][0],math.pi)
          and b.faces[j]['sense']==-1 and set(b.adj[j].values())==sides-{j}|{tor,d['exit_face_tag']}]
    if len(half)!=1:return
    tip,=half
    arcs=[b.edges[i].get('arc_geometry') for i,j in b.adj[tip].items() if j==d['exit_face_tag']]
    if len(arcs)!=1 or not arcs[0] or not near(abs(arcs[0]['sweep_radians']),math.pi):return
    tiparc=arcs[0]
    if not parallel(tiparc['axis'],u) or not near(tiparc['radius'],b.faces[tip]['radius']):return
    outer,inner=sorted((b.faces[j] for j in sides-{tip}),key=lambda v:-v['radius'])
    width=outer['radius']-inner['radius']
    if (not near(width,2*tiparc['radius']) or outer['sense']!=-1 or inner['sense']!=1 or
        not near(g['radius']-g['radius2'],tiparc['radius'])):return
    def project(p):
        return shift(p,-sum(x*y for x,y in zip(p,u)),u)
    center=project(outer['point'])
    if not same(center,project(inner['point'])) or not near(math.dist(center,project(tiparc['center'])),
            (outer['radius']+inner['radius'])/2):return
    if not b.connected(sides|{tor}):return
    return sides|{tor},dict(native_basis=BASIS,access_axis=u,entry_center_mm=shift(tiparc['center'],d['depth_mm'],u),
        seed_face_tags=[tip],width_mm=width,depth_mm=d['depth_mm'],bottom_radius_mm=g['radius2'],
        crossing_face_tags=d['cone_face_tags'])


def groups(b):
    if not any(f['uf_type']==19 for f in b.faces.values()):return []
    result=[]
    for t in b.faces:
        d=throat(b,t)
        if not d:continue
        opening=slot(b,d)
        if not opening:continue
        result.append((d,opening))
    ownership=Counter(t for d,(s,_) in result for t in s|set(d['cone_face_tags']+d['seed_face_tags']))
    return [(d,v) for d,v in result if all(ownership[t]==1 for t in v[0]|set(d['cone_face_tags']+d['seed_face_tags']))]


def array_axis(pairs):
    if len(pairs)<2:return
    d=pairs[0][0]
    if all(same(a['access_axis'],d['access_axis']) and a['entry_face_tag']==d['entry_face_tag']
           and a['exit_face_tag']==d['exit_face_tag'] for a,_ in pairs):return d['access_axis']

def axial_sheet(b,pairs):
    u=array_axis(pairs)
    if not u or b.invalid:return
    rims={t for d,(s,_) in pairs for t in s|set(d['seed_face_tags']+d['cone_face_tags'])}
    for tag,f in b.faces.items():
        if tag in rims:continue
        if f['uf_type']==16 and parallel(f['direction'],u):continue
        if f['uf_type']==22 and (axial_plane(f,u) or abs(sum(x*y for x,y in zip(u,f['normal'])))<1.e-6):continue
        return
    return u


def feature_sets(b,pairs):
    from xc_nx_regions import _components
    reserved=set()
    for d,(s,v) in pairs:
        tags=set(d['seed_face_tags']+d['cone_face_tags'])
        reserved.update(tags|s)
        yield 'clipped_countersink',tags,d
        yield 'curved_opening',s,v
    u=axial_sheet(b,pairs)
    if not u:return
    first=pairs[0][0]
    entry,exit=first['entry_face_tag'],first['exit_face_tag']
    # A raised land must have its own planar end and real common walls with
    # the neighbouring root plane. Never assign a shared wall twice.
    caps={t for t,f in b.faces.items() if axial_plane(f,u)}
    walls=set(b.faces)-caps-reserved
    def elevation(t):
        return sum(x*y for x,y in zip(b.faces[t]['point'],u))
    def cap(t):
        return set(b.adj[t].values())&caps
    for t in sorted(caps):
        n=b.faces[t]['normal']
        root=entry if same(n,u) else exit
        height=(elevation(t)-elevation(root))*(1 if root==entry else -1)
        sides=set(b.adj[t].values())&walls
        if t==root:
            kind='profile_skin'
            dims={}
            group={t}
        else:
            if height<=1.e-5 or len(sides)<3 or any(not cap(j)for j in sides):continue
            local={j for j in sides if cap(j)=={root,t} and not (b.faces[j]['uf_type']==16 and
                       near(b.faces[j]['uv_bounds'][1]-b.faces[j]['uv_bounds'][0],math.tau))}
            if len(local)<2:continue
            through=any(len(b.adj[j])==2 and b.faces[j]['uf_type']==16 and
                        all(ring(b,e,b.faces[j])for e in b.adj[j]) for j in sides)
            kind='support_end' if through else 'rim_land'
            dims=dict(depth_mm=height)
            group={t}|local
            reserved.update(local)
        yield kind,group,dict(native_basis=BASIS,access_axis=n,seed_face_tags=[t],**dims)
    strips=set()
    for t in walls-reserved:
        f=b.faces[t]
        if f['uf_type']==16 and (f['sense']==-1 and
                 (near(f['uv_bounds'][1]-f['uv_bounds'][0],math.tau) or
                  f['uv_bounds'][1]-f['uv_bounds'][0]>math.pi+1.e-5)):continue
        ends=cap(t)
        if not any(same(b.faces[z]['normal'],u) for z in ends):continue
        if not any(same(b.faces[z]['normal'],[-x for x in u]) for z in ends):continue
        strips.add(t)
    for group in _components(b,strips):
        if not b.connected(group):continue
        # Each axial strip must open onto an actual perimeter wall or an
        # opening. A disconnected inner loop is not an exterior feature.
        boundary={j for t in group for j in b.adj[t].values() if j in walls-group or j in reserved}
        if not boundary:continue
        yield 'contour_strip',group,dict(native_basis=BASIS,seed_face_tags=sorted(group))


def straight_port(b,t):
    f=b.faces[t]
    if t in b.invalid or f['uf_type']!=16 or f['sense']!=-1 or len(b.adj[t])!=2:return False
    u=f['direction']
    ends=list(b.adj[t].items())
    if not all(j not in b.invalid and axial_plane(b.faces[j],u) and ring(b,e,f) for e,j in ends):return False
    (e,p),(k,q)=ends
    start,end=ring(b,k,f),ring(b,e,f)
    length=math.dist(start,end)
    return (near(f['uv_bounds'][1]-f['uv_bounds'][0],math.tau) and length>1.e-5 and
            same(b.faces[p]['normal'],[-x for x in b.faces[q]['normal']]) and
            same(shift(start,length,b.faces[p]['normal']),end))


def can_scope(b,pairs):
    """Only narrow the expensive NX search if every face has a unique witness."""
    if not axial_sheet(b,pairs):return False
    seen=set()
    for _,group,_ in feature_sets(b,pairs):
        if group&seen or not b.connected(group):return False
        seen.update(group)
    return all(straight_port(b,t) for t in set(b.faces)-seen)


def link_shallow_pockets(body,items,report):
    """NX may return the same floor for several pairs of opposed land walls.
    Trace the partition only, never turn it into a closed pocket or a bore.
    """
    owners={}
    for it in items:
        if it.get('kind')=='exterior' and it.get('descriptor',{}).get('region','').startswith('top reference only'):continue
        for t in it.get('face_tags',[]):owners[t]=it if t not in owners else None
    for g in report.get('regions',[]):
        tags=g['face_tags']
        if (g['axis']!='+Z' or g['link']!='unassigned' or g['types']!=['STEP1POCKET'] or
                len(set(tags))!=3 or not all(owners.get(t) for t in tags) or not body.connected(set(tags))):continue
        tags=sorted(tags,key=lambda t:owners[t]['kind'])
        if [owners[t]['kind'] for t in tags]!=['profile_skin','rim_land','rim_land']:continue
        if len({owners[t]['feature_id'] for t in tags})!=3:continue
        top,a,c=(body.faces[t] for t in tags)
        if not same(top['normal'],[0,0,1]):continue
        if not all(f['uf_type']==16 and f['sense']==-1 and tags[0] in body.adj[f['tag']].values()
                and parallel(f['direction'],top['normal']) and near(f['bounds'][2],top['point'][2])
                for f in (a,c)):continue
        if not (same(a['point'][:2],c['point'][:2]) and near(a['radius'],c['radius'])
                and near(a['bounds'][5],c['bounds'][5])):continue
        values=g.get('native_values') or {}
        expected=dict(DEPTH=a['bounds'][5]-a['bounds'][2],DIAMETER_1=2*a['radius'],
                      X_POSITION=a['point'][0],Y_POSITION=a['point'][1])
        if any(not isinstance(values.get(k),(float,int)) or not near(values[k],v) for k,v in expected.items()):continue
        parts=[dict(feature_id=owners[t]['feature_id'],face_tags=[t]) for t in tags]
        g.update(link='composite',partitions=parts,feature_ids=[p['feature_id'] for p in parts],basis=BASIS)


def supplement(body,pairs,items,report,refs,insert):
    if not pairs:return
    inv=report['face_inventory']
    claimed=set()
    for kind,tags,d in feature_sets(body,pairs):
        if tags&claimed or not body.connected(tags):continue
        old=[i for i in items if set(i['face_tags'])&tags and not (i['kind']=='exterior' and
             i.get('descriptor',{}).get('region','').startswith('top reference only'))]
        allowed={'unknown_bore'} if kind=='clipped_countersink' else {'planar_region'}
        if any(i['kind'] not in allowed or i.get('rows') or i.get('threads') or
               i['status']!='unsupported' or not set(i['face_tags'])<=tags for i in old):continue
        if len(old)>1:continue
        if old:
            it=old[0]
            it.update(kind=kind,face_tags=sorted(tags),descriptor=d,execution_ready=False)
        else:
            it=insert(items,inv,refs,kind,'hole' if kind=='clipped_countersink' else 'frame',tags,d)
        if kind=='clipped_countersink':
            it['threads']=[t for t in report.get('threads',[]) if t.get('face_tag') in tags]
            # Reconcile only the exact two-face seed. Keep NX's initial
            # observation and any partial or conflicting group for inspection.
            for g in report.get('regions',[]):
                if (set(g['face_tags'])==tags and set(g['types'])=={'STEP1HOLE'}
                        and set(g.get('feature_ids',[]))<={it['feature_id']}):
                    g.update(feature_ids=[it['feature_id']])
                    if g['axis']=='+Z':
                        g.setdefault('initial_link',g['link'])
                        g.update(link='exact')
        claimed.update(tags)
    for k in ('reference_faces','unexplained','other_direction_only','planar_only','transition_only'):
        if k in inv:inv[k]=sorted(set(inv[k])-claimed)
    inv['instance_faces']=sorted(set(inv['instance_faces'])|claimed)
    link_shallow_pockets(body,items,report)
