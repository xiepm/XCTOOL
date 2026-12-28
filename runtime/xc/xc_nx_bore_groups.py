"""Resolve NX's directional FBM groups against the same optimized body's UF topology.
Access points out of the part. Positive depths are measured from the entrance inwards.
No operation or thread authorization follows from these geometry records.
"""
from collections import defaultdict
import math
from xc_nx_regions import near, same, EPS
from xc_feature_coverage import dot, sub, norm

BASIS = 'nx_directional_bore'
SLOPE = 'uf_exterior_incline'
LABELS={'interrupted_through_bore':'交叉通孔','indexed_cone_bore':'换向锥底盲孔',
        'intersecting_cone_bore':'锥底与流道相交孔','indexed_stepped_bore':'阶梯盲孔',
        'exterior_inclined_plane':'外缘斜平面'}


def check(condition):
    if not condition:raise ValueError('inconsistent NX bore evidence')


def ring(edge,axis,center,radius,full=True,*,tolerance=EPS):
    """Check the measured frame as well as the axis supplied by the faces."""
    def scalar(x):return type(x) in (int,float) and math.isfinite(x)
    def vector(v):return isinstance(v,(list,tuple)) and len(v)==3 and all(scalar(x) for x in v)
    check(edge['circular'] is True and 'arc_geometry_error' not in edge)
    arc=edge['arc_geometry']
    p,q=edge['vertices']
    actual=arc['axis']
    check(all(vector(v) for v in (axis,actual,center,arc['center'],p,q)))
    check(scalar(radius) and radius>0 and scalar(arc['radius']) and arc['radius']>0
          and abs(radius-arc['radius'])<tolerance and math.dist(arc['center'],center)<tolerance)
    check(abs(norm(axis)-1.)<tolerance and abs(norm(actual)-1.)<tolerance
          and min(math.dist(axis,actual),math.dist(axis,[-x for x in actual]))<tolerance)
    if full:
        check(math.dist(p,q)<tolerance and scalar(arc['sweep_radians'])
              and abs(abs(arc['sweep_radians'])-math.tau)<tolerance)
    for v in (p,q):
        for c,u,r in ((center,axis,radius),(arc['center'],actual,arc['radius'])):
            check(abs(math.dist(v,c)-r)<tolerance and abs(dot(sub(v,c),u))<tolerance)


def inspect(b,g,axis):
    obs,=[o for o in g['observations'] if o['mode']=='Parametric']
    typ=obs['type']
    check(typ in ('STEP1POCKET','STEP2POCKET','STEP1HOLE') and not obs['parameters']['errors'])
    v=obs['parameters']['values']
    origin=[v[k+'_POSITION'] for k in 'XYZ']
    check(near(norm(axis),1.) and same([v[k+'_ORIENTATION_D'] for k in 'XYZ'],[-x for x in axis]))
    def at(z):return [x-z*u for x,u in zip(origin,axis)]
    def distance(p):return dot(sub(origin,p),axis)
    depth=v['DEPTH']
    first=v.get('DEPTH_1',depth)
    dia=v['DIAMETER_1']
    check(math.isfinite(depth) and math.isfinite(dia) and dia>EPS and 0<first<=depth+EPS)
    tags=set(g['face_tags'])
    check(tags and not tags&b.invalid and len(tags)==len(g['face_tags']))
    walls,cones,ends=[],[],[]
    for tag in sorted(tags):
        f=b.faces[tag]
        check(f.get('attributes_complete') and not f.get('attributes'))
        if f['uf_type']==22:
            ends.append(tag)
            continue
        check(f['uf_type'] in (16,17) and f['sense']==-1 and near(abs(dot(f['direction'],axis)),1.))
        check(same(at(distance(f['point'])),f['point']))
        if f['uf_type']==16:
            check(near(f['uv_bounds'][1]-f['uv_bounds'][0],math.tau))
            walls.append(tag)
        else:cones.append(tag)
    check(walls)
    ports,peers=[],set()
    for tag in tags:
        for e,other in b.adj[tag].items():
            if other in tags:continue
            check(other not in b.invalid)
            neigh,edge=b.faces[other],b.edges[e]
            if neigh['uf_type']==22:
                check(tag in walls)
                end=dot(neigh['normal'],axis)
                check(near(abs(end),1.) and len(neigh['edge_tags'])>1)
                center=at(0. if end>0 else depth)
                check(near(dot(sub(center,neigh['point']),axis),0.))
                ring(edge,axis,center,dia/2)
                check(near(b.faces[tag]['radius']*2,dia))
                ports.append((1 if end>0 else -1,tag,other))
            else:
                check(neigh['uf_type'] in (16,17) and neigh['sense']==-1 and not edge['linear']
                      and not edge['circular'] and abs(dot(neigh['direction'],axis))<1.-EPS)
                peers.add(other)
    for t in peers:
        if b.faces[t]['uf_type']==17:
            check(any(u in peers and b.faces[u]['uf_type']==16 and
                      near(abs(dot(b.faces[u]['direction'],b.faces[t]['direction'])),1.)
                      for u in b.adj[t].values()))
    inlet,=[p for p in ports if p[0]==1]
    d=dict(native_basis=BASIS,native_types=[typ],seed_face_tags=walls,
           access_axis=list(axis),entry_center_mm=origin,entry_face_tag=inlet[2],
           diameter_mm=dia,depth_mm=depth,nx_envelope_mm=depth,cone_face_tags=cones,
           bottom_face_tags=ends,crossing_face_tags=sorted(peers))
    if typ=='STEP1HOLE':
        check(len(ports)==2 and len(walls)==1 and not cones and not ends and peers)
        d['exit_face_tag']=next(p[2] for p in ports if p[0]<0)
        return 'interrupted_through_bore',d
    check(len(ports)==1 and cones)
    if typ=='STEP1POCKET':
        check(len(walls)==1 and not ends and depth>first+EPS)
        for t in cones:
            f=b.faces[t]
            theta=f['radius2']
            check(0<theta<math.pi/2 and near(first+dia/2/math.tan(theta),depth))
            check(near(distance(f['point'])+f['radius']/math.tan(theta),depth))
            e,=[k for k,u in b.adj[t].items() if u==walls[0]]
            if not peers:check(len(cones)==1 and len(b.adj[t])==1)
            ring(b.edges[e],axis,at(first),dia/2,not peers)
        d.update(cylinder_length_mm=first,point_angle_deg=math.degrees(2*theta))
        return ('intersecting_cone_bore' if peers else 'indexed_cone_bore'),d

    # One conical shoulder. Shared crossing faces must reconnect all interrupted patches.
    shoulder,=cones
    bottom,=ends
    check(len(walls)>=2 and near(v['DEPTH_2'],depth))
    smaller=v['DIAMETER_2']
    check(0<smaller<dia-EPS)
    angle=b.faces[shoulder]['radius2']
    check(0<angle<math.pi/2)
    change=first+(dia-smaller)/2/math.tan(angle)
    check(change<depth and len(b.adj[shoulder])==2)
    for e,t in b.adj[shoulder].items():
        check(t in walls)
        large=t==inlet[1]
        ring(b.edges[e],axis,at(first if large else change),(dia if large else smaller)/2)
    check(shoulder in b.adj[inlet[1]].values())
    check(len(b.adj[bottom])==1 and same(b.faces[bottom]['normal'],axis))
    e,t=next(iter(b.adj[bottom].items()))
    check(t in walls and t!=inlet[1])
    ring(b.edges[e],axis,at(depth),smaller/2)
    for t in walls:
        if t==inlet[1]:continue
        check(near(2*b.faces[t]['radius'],smaller))
        for e in b.adj[t]:
            for p in b.edges[e]['vertices']:check(change-EPS<=distance(p)<=depth+EPS)
    check(b.connected(tags|peers))
    d.update(second_diameter_mm=smaller,shoulder_depth_mm=first,second_start_mm=change)
    return 'indexed_stepped_bore',d


def recognize(body,report):
    if report.get('status')!='ok' or not report.get('restored') or body.a.get('units')!='mm':return
    candidates=defaultdict(list)
    for scan in [report,*report.get('other_directions',{}).values(),*report.get('inclined_queries',[])]:
        if scan.get('status')!='ok' or not scan.get('restored'):continue
        for g in scan.get('features',[]):
            try:kind,d=inspect(body,g,scan['direction'])
            except (KeyError,ValueError,TypeError,IndexError,StopIteration,ArithmeticError):continue
            candidates[tuple(sorted(g['face_tags']))].append((kind,d))
    for tags,options in sorted(candidates.items()):
        if any(set(tags).intersection(t) for t in candidates if tags!=t):continue
        options.sort(key=lambda p:tuple(-v for v in reversed(p[1]['access_axis'])))
        kind,d=options[0]
        axes=[v['access_axis'] for k,v in options]
        if any(k!=kind or not near(v['depth_mm'],d['depth_mm']) or
               not near(v['diameter_mm'],d['diameter_mm']) for k,v in options):continue
        if kind=='interrupted_through_bore':
            if (len(options)!=2 or not same(axes[0],[-x for x in axes[1]]) or
                not same(options[1][1]['entry_center_mm'],
                    [p-u*d['depth_mm'] for p,u in zip(d['entry_center_mm'],axes[0])])):continue
        elif len(options)!=1:continue
        d['observed_axes']=axes
        yield set(tags),kind,d


def incline(body,tag):
    """Rectangular inclined plane meeting orthogonal outside support planes."""
    f=body.faces[tag]
    if tag in body.invalid or f['uf_type']!=22 or len(body.adj[tag])!=4:return
    n=f['normal']
    if not near(norm(n),1.) or not EPS<abs(n[2])<1.-EPS:return
    supports=set()
    lengths=[]
    for e,u in body.adj[tag].items():
        g=body.faces[u]
        if u in body.invalid or g['uf_type']!=22 or not body.edges[e]['linear']:return
        i=max(range(3),key=lambda j:abs(g['normal'][j]))
        sign=g['normal'][i]
        if not near(abs(sign),1.) or not near(g['point'][i],body.a['bounds'][i+(3 if sign>0 else 0)]):return
        if sign*n[i]<-EPS:return
        supports.add((i,sign>0))
        p,q=body.edges[e]['vertices']
        lengths.append(math.dist(p,q))
    if len(supports)!=4 or len({i for i,_ in supports})!=3:return
    a,b,c,d=sorted(lengths)
    if a>EPS and near(a,b) and near(c,d):
        return dict(native_basis=SLOPE,seed_face_tags=[tag],access_axis=n,
                    slope_deg=math.degrees(math.acos(abs(n[2]))),length_mm=d,width_mm=a)


def supplement(body,report,items,refs,insert):
    inv=report['face_inventory']
    for tags,kind,d in recognize(body,report):
        owners=[it for it in items if tags.intersection(it.get('face_tags',[]))]
        if owners:
            if len(owners)!=1:continue
            it=owners[0]
            if (it['kind']!='unknown_bore' or it['role']!='hole' or it['rows'] or it.get('threads')
                    or not set(it['face_tags'])<=tags):continue
            it.update(kind=kind,face_tags=sorted(tags),descriptor=d,execution_ready=False)
        else:it=insert(items,inv,refs,kind,'hole',tags,d)
        it['threads']=[t for t in report.get('threads',[]) if t.get('face_tag') in tags]
        for g in report.get('regions',[]):
            if set(g['face_tags'])==tags:
                g.update(feature_ids=[it['feature_id']])
                if g['axis']=='+Z':g.update(link='exact')
    for tag in inv.get('unexplained',[]):
        if any(tag in it['face_tags'] for it in items):continue
        d=incline(body,tag)
        if d:insert(items,inv,refs,'exterior_inclined_plane','frame',{tag},d)


def axis_name(axis):
    return next((('+' if x>0 else '-')+letter for x,letter in zip(axis,'XYZ')
                 if near(abs(x),1.)), '斜向')


def title(kind,d):
    if kind=='exterior_inclined_plane':return '%s · %.2f°'%(LABELS[kind],d['slope_deg'])
    name=LABELS[kind]
    if kind=='indexed_stepped_bore' and d['crossing_face_tags']:name='交叉阶梯流道'
    return '/'.join(axis_name(v) for v in d['observed_axes'])+' '+name


def guidance(kind,d):
    if kind=='exterior_inclined_plane':return '复核侧向或翻面装夹，斜面单独精修'
    if kind=='indexed_stepped_bore':
        return '入口 Ø%g 至 %g mm → Ø%g 至 %g mm，核对深孔刀具、退屑和孔底'%(
            d['diameter_mm'],d['shoulder_depth_mm'],d['second_diameter_mm'],d['depth_mm'])
    if kind=='interrupted_through_bore':return '两端识别为同一通孔，须核对交叉口、退出方向与装夹'
    if kind=='intersecting_cone_bore':return '锥底被横向流道截断，深度为理论尖端位置，禁止作完整盲孔钻削'
    return '直段 %g mm，钻尖 %.2f°，核对入口方向及装夹'%(d['cylinder_length_mm'],d['point_angle_deg'])


def pending(lookup):
    return [v for v in (lookup or {}).get('items',[]) if v.get('level')=='P5' and
            v.get('dimensions',{}).get('native_basis') in (BASIS,SLOPE)]


def summary(lookup):
    rows=pending(lookup)
    if not rows:return []
    counts=defaultdict(int)
    for r in rows:counts[r['label']]+=1
    return [('已识别 · 未排刀路','另核装夹和工艺 %d 项，双向通孔只计一次'%len(rows))]+[
        (label,'%d 个'%count) for label,count in sorted(counts.items())]


def html(lookup):
    from html import escape
    rows=pending(lookup)
    if not rows:return ''
    lines=[]
    for row in sorted(rows,key=lambda r:(r['label'],r['dimensions'].get('entry_center_mm',[]))):
        d=row['dimensions']
        size=('Ø%g × %g'%(d['diameter_mm'],d['depth_mm']) if d['native_basis']==BASIS
              else '%g × %g'%(d['length_mm'],d['width_mm']))
        entry=', '.join('%g'%x for x in d.get('entry_center_mm',[])) or '—'
        cells=[row['label'],size,entry,(row.get('suggestions') or [guidance(row['kind'],d)])[0],', '.join(map(str,row['face_tags']))]
        lines.append('<tr>'+''.join('<td>'+escape(v)+'</td>' for v in cells)+'</tr>')
    return ('<section><b>已识别，尚未生成刀路 · %d 项</b>'%len(rows)+
            '<p>单位为 mm。入口按模型坐标列出，方向由孔内指向孔外。双向通孔只计一次，锥底深度为理论尖端深度。</p>'
            '<table><tr><th>方向与特征</th><th>尺寸</th><th>入口 X, Y, Z</th><th>复核内容</th>'
            '<th>本次 NX 面号</th></tr>'+''.join(lines)+'</table></section>')
