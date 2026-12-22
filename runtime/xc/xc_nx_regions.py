"""NX feature to XC instance binding. Current part only, review candidates only.

The CAM type is evidence. It never directly grants a milling or drilling operation.
A grouped observation retains its own direction, contributing types and source.
"""
from collections import defaultdict
import math

EPS=1.e-5
def near(x,y):return math.isfinite(x) and math.isfinite(y) and abs(x-y)<=EPS
def up(f):return f['uf_type']==22 and near(f['normal'][2],1)
def down(f):return f['uf_type']==22 and near(f['normal'][2],-1)
def axial(f):return f['uf_type']==16 and abs(f['direction'][2])>1.-1.e-7
def vertical(f):return f['uf_type']==22 and abs(f['normal'][2])<1.e-7 or axial(f)
def same(a,b):return len(a)==len(b) and all(near(x,y) for x,y in zip(a,b))


class Body:
    def __init__(self,a):
        self.a=a
        self.faces={f['tag']:f for f in a['faces']}
        self.edges={e['tag']:e for e in a['edges']}
        if len(self.faces)!=len(a['faces']) or len(self.edges)!=len(a['edges']):
            raise ValueError('重复的 NX 面或边标记')
        self.adj=defaultdict(dict)
        self.invalid=set()
        for tag,edge in self.edges.items():
            ids=edge['face_tags']
            if (len(set(ids))!=2 or len(ids)!=2 or edge.get('body_tag')!=a['body_tag'] or
                any(x not in self.faces or tag not in self.faces[x]['edge_tags'] for x in ids)):
                self.invalid.update(ids)
                continue
            x,y=ids
            self.adj[x][tag]=y
            self.adj[y][tag]=x
        for t,f in self.faces.items():
            if set(f['edge_tags'])!=set(self.adj[t]) or len(f['edge_tags'])!=len(self.adj[t]):
                self.invalid.add(t)

    def connected(self,tags):
        if not tags or tags&self.invalid:return False
        visited=set();stack=[min(tags)]
        while stack:
            t=stack.pop()
            if t in visited:continue
            visited.add(t);stack.extend((set(self.adj[t].values())&tags)-visited)
        return visited==tags

    def ends(self,walls,lo,hi):
        """Check physical entry/exit edges on every full-height wall."""
        top=set();bottom=set();ports=[]
        for t in walls:
            f=self.faces[t]
            if not vertical(f) or not same(f['bounds'][2::3],[lo,hi]):return
            high=[];low=[]
            for edge,n in self.adj[t].items():
                other=self.faces[n]
                if up(other) and near(other['bounds'][2],hi):high.append(n)
                elif down(other) and near(other['bounds'][2],lo):low.append(n)
                else:
                    e=self.edges[edge];v=e['vertices']
                    if not e['linear'] or len(v)!=2 or not same(v[0][:2],v[1][:2]) or not same(sorted(q[2] for q in v),[lo,hi]):return
                    if n not in walls:ports.append(edge)
            if len(high)!=1 or len(low)!=1:return
            top.update(high);bottom.update(low)
        if len(top)!=1 or len(bottom)!=1 or len(ports) not in (0,2):return
        return dict(entry_face_tag=next(iter(top)),exit_face_tag=next(iter(bottom)),open_edge_tags=sorted(ports))

    def loop(self,walls,plane,tm):
        # Prove the component without relying on other, unrelated openings
        # in the same plane. Reject touching vertices instead of clipping them.
        f=self.faces[plane]
        tags=[e for e,other in self.adj[plane].items() if other in walls]
        if plane in self.invalid or len(tags)!=len(walls):return
        endpoints=[p for e in tags for p in self.edges[e]['vertices']]
        if any(math.dist(q,p)<EPS for e in set(f['edge_tags'])-set(tags)
               for q in self.edges[e]['vertices'] for p in endpoints):return
        local=dict(self.a,faces=[dict(f,edge_tags=tags)]+[self.faces[t] for t in walls],
                   edges=[self.edges[e] for e in tags])
        boundary=tm.geo.analyze_face_boundary(local,plane,allow_bottom=True)
        if boundary['status']=='proven' and len(boundary['loops'])==1:
            loop=boundary['loops'][0]
            if {s['adjacent_face_tag'] for s in loop['segments']}==walls:return loop

    def prismatic(self,tags,end,tm):
        a=self.loop(tags,end['entry_face_tag'],tm)
        b=self.loop(tags,end['exit_face_tag'],tm)
        if not a or not b or not near(a['area_mm2'],b['area_mm2']):return
        # Outer cylinders and exterior stock boundaries must not look like slots.
        for s in a['segments']:
            f=self.faces[s['adjacent_face_tag']]
            if s['kind']=='arc':
                if f['sense']!=-1:return
            elif s['kind']=='line':
                v=tm.geo._tangent(s)
                if tm.geo._dot(f['normal'][:2],[-v[1],v[0]])<.999999:return
            else:return
        d=tm._slot_shape(a);e=tm._slot_shape(b)
        if d and e and d['kind']==e['kind'] and all(near(d[k],e[k]) for k in ('length_mm','width_mm','corner_radius_mm')):
            return d
        return dict(kind='free_contour',area_mm2=a['area_mm2'])

    def floor(self,tags,base,lo,hi):
        # Closed and open floors must have exactly the reported adjacent walls.
        actual=set();rims=[]
        for e,other in self.adj[base].items():
            f=self.faces[other];bounds=f['bounds']
            if other in tags:
                if not vertical(f) or not same(bounds[2::3],[lo,hi]):return
                actual.add(other)
            elif vertical(f) and bounds[2]<lo-EPS and bounds[5]>=lo-EPS:rims.append(e)
            else:return
        if actual!=tags-{base} or not actual:return
        return sorted(rims)


def parameters(report):
    out=defaultdict(dict)
    def capture(axis,groups):
        for g in groups:
            d=out[axis,tuple(sorted(g['face_tags']))]
            for o in g['observations']:
                if o['mode']=='Parametric' and o.get('parameters'):
                    d[o['type']]=o['parameters']
    capture('+Z',report['features'])
    for axis,scan in report.get('other_directions',{}).items():capture(axis,scan['features'])
    for run in report.get('additional_queries',[]):capture(run['axis'],run['features'])
    return out


def _verify_cone(body,tags,floors,lo,hi,values):
    conical=[body.faces[t] for t in tags if body.faces[t]['uf_type']==17]
    if len(conical)!=1 or len(floors)>1 or len(tags)!=1+len(floors):return
    f=conical[0];box=f['bounds']
    if abs(f['direction'][2])<.9999999 or f['sense']!=-1 or not same(box[2::3],[lo,hi]):return
    upper=[body.faces[t] for t in body.adj[f['tag']].values() if up(body.faces[t]) and near(body.faces[t]['bounds'][2],hi)]
    lower=[body.faces[t] for t in body.adj[f['tag']].values() if near(body.faces[t]['bounds'][2],lo) and
           (t in floors if floors else down(body.faces[t]))]
    if len(upper)!=1 or len(lower)!=1 or len(body.adj[f['tag']])!=2:return
    d1=values.get('DIAMETER_1',0);d2=values.get('DIAMETER_2',0)
    if not 0<d2<d1 or not near(box[3]-box[0],d1) or not near(box[4]-box[1],d1):return
    if not near(d1-d2,2*(hi-lo)*abs(math.tan(f['radius2']))) or not near(values.get('DEPTH',0),hi-lo):return
    if not near(f['radius']*2,d2+2*(f['point'][2]-lo)*abs(math.tan(f['radius2']))):return
    return dict(entry_diameter_mm=d1,exit_diameter_mm=d2,depth_mm=hi-lo,
                center_xy_mm=f['point'][:2],half_angle_deg=math.degrees(abs(f['radius2'])),
                entry_face_tag=upper[0]['tag'],exit_face_tag=None if floors else lower[0]['tag'])


def _kind(types):
    priorities=('SLOT_','CORNER_NOTCH_','SIDE_NOTCH_','GROOVE_','BOSS_','HOLE_','POCKET_','SURFACE_','WEDM_')
    for prefix in priorities:
        found=[k for k in types if k.startswith(prefix)]
        if len(found)>1:found=[t for t in found if 'FREE_SHAPED' not in t]
        if found:return found[0] if len(found)==1 else None

def _owned(g,owner,method):
    g.update(link='contained',feature_ids=[owner['feature_id']],basis=method)


def _projection(g,items,tags):
    """Own a sub-region only via a seed, e.g. a bore cylinder or a floor.
    A wall shared by adjacent pockets is not enough.
    """
    owners=[i for i in items if tags<set(i['face_tags']) and
            tags.intersection(i.get('descriptor',{}).get('seed_face_tags',()))]
    if len(owners)==1:
        _owned(g,owners[0],'seed_subset')
        return True
    return False

def _entry(g,refs,kind,proof,descriptor,role='frame'):
    return dict(role=role,feature_id='NX_'+str(g['face_tags'][0])+'_'+'_'.join(map(str,g['face_tags'][1:])),
                kind=kind,face_tags=g['face_tags'][:],source=refs[role],status='unsupported',
                descriptor=dict(descriptor,native_basis=proof,native_types=g['types'][:]),block=None,rows=[],
                execution_ready=False)


def _shape(body,g,t,tags,values,refs,tm):
    """Classify physical regions using NX faces and edges. Never treat a partial
    cylindrical notch as a drilling target because Legacy also said SIMPLE_HOLE.
    """
    fs=[body.faces[i] for i in sorted(tags)]
    bb=g['bounds_mm'];lo,hi=bb[2::3];span=hi-lo
    floors=[f['tag'] for f in fs if up(f) and near(f['bounds'][2],lo)]
    d=dict(seed_face_tags=floors,side_face_tags=sorted(tags-set(floors)))
    if t in ('HOLE_ROUND_TAPERED','POCKET_ROUND_TAPERED'):
        cone=_verify_cone(body,tags,floors,lo,hi,values)
        if cone and bool(floors)==t.startswith('POCKET'):
            d.update(cone);d['seed_face_tags']=[f['tag'] for f in fs if f['uf_type']==17]
            d['bottom_face_tags']=floors
            return _entry(g,refs,'tapered_blind_bore' if floors else 'tapered_through_bore','cone_and_end_planes',d,'hole')
        return
    if t.startswith('SURFACE_PLANAR'):
        if len(floors)!=len(fs) or span>EPS:return
        # A modeling plane can contain a boss or a genuine floor. No process
        # dimensions from the stock box and no implicit face milling.
        d.update(level_z_mm=lo)
        return _entry(g,refs,'top_region' if near(lo,body.a['bounds'][5]) else 'planar_region','planar_faces',d)
    if span<=EPS:return
    d.update(depth_mm=span)
    if t=='GROOVE_INS_RAD_RECT':
        cs=[f for f in fs if axial(f) and f['sense']==-1]
        if len(cs)!=1 or len(fs)!=3 or len(floors)!=1 or sum(down(f) for f in fs)!=1:return
        if not same(cs[0]['bounds'][2::3],[lo,hi]):return
        d.update(outer_diameter_mm=2*cs[0]['radius'],axial_width_mm=span)
        return _entry(g,refs,'internal_radial_groove','cylinder_and_two_shoulders',d)
    if t=='BOSS_ROUND_STRAIGHT':
        tops=[f for f in fs if up(f) and near(f['bounds'][2],hi)]
        cs=[f for f in fs if axial(f) and f['sense']==1]
        if len(tops)!=1 or len(cs)!=1 or len(fs)!=2 or not same(cs[0]['bounds'][2::3],[lo,hi]):return
        d.update(seed_face_tags=[tops[0]['tag']],side_face_tags=[cs[0]['tag']],diameter_mm=2*cs[0]['radius'])
        return _entry(g,refs,'round_boss','top_and_external_cylinder',d)
    if not t.startswith(('SLOT_','CORNER_NOTCH_','SIDE_NOTCH_','HOLE_','WEDM_','POCKET_OPEN')):return
    if values.get('DEPTH') is not None and abs(values['DEPTH']-span)>.01:return
    # Through features must have two actual independent planar end faces.
    end=body.ends(tags,lo,hi)
    if end:
        d.update(end)
        if end['open_edge_tags']:
            if not t.startswith(('SLOT_','CORNER_NOTCH_','SIDE_NOTCH_')):return
            d.update(opening_mm=math.dist(*[body.edges[e]['vertices'][0][:2] for e in end['open_edge_tags']]))
            return _entry(g,refs,'through_notch' if 'NOTCH' in t else 'through_open_slot','open_walls_between_planes',d)
        shape=body.prismatic(tags,end,tm)
        if not shape:return
        if shape['kind']=='free_contour':
            d.update(area_mm2=shape['area_mm2'])
            return _entry(g,refs,'through_profile','paired_free_contours',d)
        cap=shape['kind']=='capsule_slot'
        if t=='HOLE_OBROUND_STRAIGHT' and not cap:return
        if 'RADIUS' in values and not near(values['RADIUS'],shape['corner_radius_mm']):return
        d.update(seed_face_tags=sorted(tags),length_mm=shape['length_mm'],width_mm=shape['width_mm'],
                 inner_radius_mm=shape['corner_radius_mm'],family=14,subtype=int(cap))
        return _entry(g,refs,'through_capsule_slot' if cap else 'through_slot','paired_closed_contours',d)
    if len(floors)==1:
        rims=body.floor(tags,floors[0],lo,hi)
        if rims and len(rims)<=2:
            vertices=[body.edges[e]['vertices'] for e in rims]
            if any(len(v)!=2 or not body.edges[e]['linear'] for v,e in zip(vertices,rims)):return
            d.update(open_edge_tags=rims,opening_mm=max(math.dist(*v) for v in vertices))
            radii=[f['radius'] for f in fs if axial(f)]
            if radii and all(near(r,radii[0]) for r in radii):
                d['inner_radius_mm']=radii[0]
                if 'RADIUS' in values and not near(values['RADIUS'],radii[0]):return
            # Only orthogonal, single-level cuts enter the original table.
            # A U end under the floor or a clipped arc is left for review.
            axis_aligned=all(abs(f['normal'][2])>.999999 or max(abs(q) for q in f['normal'][:2])>.999999
                             for f in fs if f['uf_type']==22)
            if axis_aligned and len(rims)==1 and t in ('SLOT_PARTIAL_U_SHAPED','SLOT_PARTIAL_RECTANGULAR') and len(radii) in (1,2):
                v=vertices[0];axis=0 if near(v[0][1],v[1][1]) else 1
                width=bb[axis+3]-bb[axis];length=bb[4-axis]-bb[1-axis]
                if not near(width,d['opening_mm']) or min(width,length)<=EPS:return
                if t=='SLOT_PARTIAL_U_SHAPED' and (len(radii)!=1 or not near(2*radii[0],width)):return
                if t=='SLOT_PARTIAL_RECTANGULAR' and (len(radii)!=2 or not near(*radii)):return
                if all(f['sense']==-1 for f in fs if axial(f)) and 'RADIUS' in values:
                    d.update(length_mm=length,width_mm=width,family=13,subtype=3)
            return _entry(g,refs,'open_notch' if 'NOTCH' in t else 'open_slot_region','floor_rim_and_walls',d)
    # Horizontal round bottoms, including open milled channels and blends.
    cylinders=[f for f in fs if f['uf_type']==16 and abs(f['direction'][2])<EPS and f['sense']==-1]
    if cylinders and t in ('SLOT_ROUND','SLOT_U_SHAPED','SLOT_RECTANGULAR'):
        if not all(near(c['bounds'][2],lo) for c in cylinders):return
        d.update(bottom_radius_mm=min(c['radius'] for c in cylinders))
        return _entry(g,refs,'filleted_slot' if floors else 'round_bottom_channel','horizontal_bottom_cylinder',d)


def _match(it,body,catalog,matches,tm):
    d=it['descriptor']
    if d.get('family') not in (13,14) or catalog.get('source_version')!=6:return
    f=dict(d,id=it['feature_id'],kind=it['kind'],unresolved=[])
    if d['family']==14:
        m=tm._frame_match(body.a,f,catalog)
    else:
        f=tm.metrics.attach(f,body.a)
        scalar=2*d['inner_radius_mm']
        f.update(source_feature_size_raw=scalar,source_slope_raw=0.)
        f['source_metric_evidence'].update(status='analytic_candidate_only',S=scalar,
                                         reason='verified vertical equal-radius end and planar opening')
        m=tm.strategies.match_feature(f,catalog,selection_policy=tm.frames.POLICY)
    matches[it['feature_id']]=m
    b=next((k for k in m['blocks'] if k['id']==m['selected_block_id']),{})
    candidate=[tm._row(r) for r in m['candidates'] if r['selected']]
    # The original scalar cannot be verified from B-rep alone for an open
    # blended end. Preserve those lines explicitly as dimensions-only.
    state='dimension_candidate' if candidate and (d['family']==13 or d['inner_radius_mm']>0) else m['status']
    it.update(status=state,block=b.get('name'),block_line=b.get('source',{}).get('line'),rows=candidate)

def _composite(g,t,tags,body,initial):
    """Split mixed NX observations only into existing, unambiguous owners.
    The parent is never a machinable feature. Leave all other overlaps unresolved.
    """
    if tags&body.invalid:return False
    if t.startswith('SURFACE_') and all(up(body.faces[x]) for x in tags) and near(g['bounds_mm'][2],g['bounds_mm'][5]):
        groups=[(i,tags.intersection(i.get('descriptor',{}).get('seed_face_tags',()))) for i in initial]
        method='distinct_planar_seeds'
    elif t=='HOLE_ROUND_INTERRUPTED_STRAIGHT':
        fs=[body.faces[x] for x in tags]
        if not all(axial(f) and f['sense']==-1 and same(f['point'][:2],fs[0]['point'][:2]) for f in fs):return False
        groups=[(i,tags.intersection(i['face_tags'])) for i in initial if i['role']=='hole' or i['kind']=='annular_groove']
        method='interrupted_bore_and_groove'
        bores=[p for i,p in groups if i['role']=='hole' and p]
        grooves=[p for i,p in groups if i['kind']=='annular_groove' and p]
        if len(bores)!=1 or len(grooves)!=1 or len(bores[0])<2:return False
        r=body.faces[min(bores[0])]['radius']
        if any(not near(body.faces[x]['radius'],r) for x in bores[0]):return False
        if any(body.faces[x]['radius']<=r+EPS for x in grooves[0]):return False
    else:return False
    pieces=[dict(feature_id=i['feature_id'],face_tags=sorted(part)) for i,part in groups if part]
    if len(pieces)<2 or sorted(x for p in pieces for x in p['face_tags'])!=sorted(tags):return False
    g.update(link='composite',feature_ids=[p['feature_id'] for p in pieces],partitions=pieces,basis=method)
    return True


def turning_section(body,tags,typ,values):
    """Cross-check an NX radial/face groove against a coaxial Z-axis section."""
    if len(tags)!=3 or not body.connected(tags):return
    fs=[body.faces[t] for t in tags]
    cylinders=[f for f in fs if axial(f)]
    planes=[f for f in fs if up(f) or down(f)]
    if len(cylinders)+len(planes)!=3:return
    if typ=='TURNING_GROOVE_FACE':
        if len(cylinders)!=2 or len(planes)!=1:return
        small,big=sorted(cylinders,key=lambda f:f['radius'])
        if not same(small['point'][:2],big['point'][:2]) or not same(small['bounds'][2::3],big['bounds'][2::3]):return
        if small['sense']!=1 or big['sense']!=-1 or not big['radius']>small['radius']:return
        depth=big['bounds'][5]-big['bounds'][2]
        if not near(values.get('DEPTH',-1),depth):return
        return dict(kind='face_groove',inner_diameter_mm=2*small['radius'],outer_diameter_mm=2*big['radius'],
                    width_mm=big['radius']-small['radius'],depth_mm=depth)
    if len(cylinders)!=1 or len(planes)!=2 or not any(up(f) for f in planes) or not any(down(f) for f in planes):return
    core=cylinders[0];width=core['bounds'][5]-core['bounds'][2]
    if not near(values.get('LENGTH',-1),width):return
    side=1 if typ=='TURNING_GROOVE_OD' else -1
    if core['sense']!=side:return
    outer=[]
    for f in planes:
        adj=set(body.adj[f['tag']].values())-tags
        if len(adj)!=1:return
        other=body.faces[next(iter(adj))]
        if not axial(other) or other['sense']!=side or not same(other['point'][:2],core['point'][:2]):return
        outer.append(other['radius'])
    if not near(*outer) or (outer[0]-core['radius'])*side<=EPS:return
    return dict(kind='od_groove' if side==1 else 'id_groove',inner_diameter_mm=2*min(outer[0],core['radius']),
                outer_diameter_mm=2*max(outer[0],core['radius']),width_mm=width,depth_mm=abs(outer[0]-core['radius']))


def annular_section(body,tags,values):
    """Match the four circular edges of a planar annular groove to NX dimensions.
    An inner wall is a protected island. No assumption about sealing intent.
    """
    if len(tags)!=3 or not body.connected(tags):return
    floor=[t for t in tags if up(body.faces[t])]
    if len(floor)!=1 or len(body.adj[floor[0]])!=2:return
    walls=tags-set(floor);low=body.faces[floor[0]]['bounds'][2]
    if not all(axial(body.faces[t]) and len(body.adj[t])==2 for t in walls):return
    inner,outer=sorted((body.faces[t] for t in walls),key=lambda f:f['radius'])
    if inner['sense']!=1 or outer['sense']!=-1:return
    center=inner['point'][:2];high=inner['bounds'][5]
    for w in (inner,outer):
        if not same(w['point'][:2],center) or not same(w['bounds'][2::3],[low,high]):return
        if floor[0] not in body.adj[w['tag']].values():return
        for edge,n in body.adj[w['tag']].items():
            g=body.edges[edge].get('arc_geometry')
            level=low if n==floor[0] else high
            if (not g or n in body.invalid or not up(body.faces[n]) or not near(body.faces[n]['bounds'][2],level)
                or not near(abs(g['sweep_radians']),math.tau) or not near(g['radius'],w['radius'])
                or not near(abs(g['axis'][2]),1.) or not same(g['center'],list(center)+[level])):return
    width=outer['radius']-inner['radius'];depth=high-low
    if min(width,depth,inner['radius'])<=EPS:return
    for key,value in [('DIAMETER',2*inner['radius']),('WIDTH',width),('DEPTH',depth),
                      ('X_POSITION',center[0]),('Y_POSITION',center[1]),('Z_POSITION',high)]:
        if key not in values or not near(value,values[key]):return
    return dict(ring_basis='four_full_circles_and_nx_section',inner_diameter_mm=2*inner['radius'],
                outer_diameter_mm=2*outer['radius'],width_mm=width,depth_mm=depth,
                center_xy_mm=center,protected_face_tags=[inner['tag']],bottom_face_tags=floor)


def reconcile(report,a,items,refs,catalog,matches,tm):
    """Join CAM evidence with the topology while keeping pre-join counts auditable."""
    if report.get('status')!='ok' or 'regions' not in report or a.get('units')!='mm':return
    body=Body(a);values=parameters(report)
    initial=list(items)
    for g in report['regions']:
        tags=set(g['face_tags']);types=g['types']
        g['initial_link']=g['link']
        t=_kind(types)
        attrs=values.get((g['axis'],tuple(sorted(tags))),{})
        if t and t in attrs:g['native_values']=attrs[t]['values']
        elif len(attrs)==1:g['native_values']=next(iter(attrs.values()))['values']
        if g['axis']!='+Z':
            for typ in ('TURNING_GROOVE_FACE','TURNING_GROOVE_OD','TURNING_GROOVE_ID'):
                if typ in attrs:
                    evidence=turning_section(body,tags,typ,attrs[typ]['values'])
                    if evidence:g['turning_section']=evidence
            continue
        if g['link']=='exact':
            if t=='GROOVE_AX_CIRCULAR_RECT' and len(g['feature_ids'])==1:
                owner=next((it for it in initial if it['feature_id']==g['feature_ids'][0] and it['kind']=='annular_groove'),None)
                section=annular_section(body,tags,g.get('native_values',{}))
                if owner and section:owner['descriptor'].update(section)
            if t=='POCKET_OBROUND_CURVED_STRAIGHT' and len(g['feature_ids'])==1:
                owner=next((it for it in initial if it['feature_id']==g['feature_ids'][0] and it['kind']=='curved_blind_slot'),None)
                if owner:
                    d=owner['descriptor'];floor=d['seed_face_tags'][0];walls=set(d['side_face_tags'])
                    # A plane meeting every axial wall directly has a sharp
                    # transition. Never substitute the end-cap radius.
                    if (not tags&body.invalid and len(walls)==4 and up(body.faces[floor])
                            and len(body.adj[floor])==4 and set(body.adj[floor].values())==walls
                            and all(axial(body.faces[x]) for x in walls)):
                        d.update(bottom_transition='sharp',bottom_transition_source='four_direct_axial_wall_edges')
            continue
        if g['link']=='contained' and len(g['feature_ids'])==1:
            parent=next((i for i in initial if i['feature_id']==g['feature_ids'][0]),None)
            if parent and tags<set(parent['face_tags']) and tags.intersection(parent.get('descriptor',{}).get('seed_face_tags',())):
                g['basis']='seed_subset'
                continue
            g.update(link='conflict',feature_ids=[])
        if not t or t not in attrs:continue
        if _composite(g,t,tags,body,initial):continue
        if not body.connected(tags):continue
        if (t.startswith('SURFACE_') or t=='WEDM_ROUND_STRAIGHT') and _projection(g,initial,tags):continue
        it=_shape(body,g,t,tags,attrs[t]['values'],refs,tm)
        if not it:continue
        if it['descriptor'].get('family') and not attrs[t].get('errors'):
            _match(it,body,catalog,matches,tm)
        it['nx_features']=[dict(face_tags=g['face_tags'],observations=[dict(mode='Parametric',type=t,display=t)])]
        items.append(it)
        g.update(link='exact',feature_ids=[it['feature_id']],basis=it['descriptor']['native_basis'])
    # Face coincidence across different machining directions never creates
    # an extra +Z pass, even when the turning groove is the same face set.
    for g in report['regions']:
        if g['axis']!='+Z':continue
        others=[h for h in report['regions'] if h['axis']!='+Z' and h['face_tags']==g['face_tags']]
        if others:g['also_axes']=sorted({h['axis'] for h in others})

    complete_body(report,body,items,refs)

def _outer(f,b):
    if f['uf_type']!=22:return False
    for axis in (0,1):
        for side,sign in ((0,-1),(3,1)):
            if near(f['normal'][axis],sign) and near(f['bounds'][axis],b[axis+side]):return True
    return down(f) and near(f['bounds'][2],b[2])


def _components(body,tags):
    todo=set(tags)
    while todo:
        part=set();stack=[min(todo)]
        while stack:
            t=stack.pop()
            if t not in todo:continue
            todo.remove(t);part.add(t)
            stack.extend(set(body.adj[t].values())&todo)
        yield part


def _residual(body,tags,items,refs):
    """Inspect native face components left out by FindFeatures. Only descriptive,
    never emitted as CAMFeature observations, projected operations or drill calls.
    """
    if not body.connected(tags):return
    fs=[body.faces[t] for t in sorted(tags)]
    neighbours=set(y for t in tags for y in body.adj[t].values())-tags
    if not neighbours or neighbours&body.invalid:return
    outside=[body.faces[y] for y in neighbours]
    bb=[min(f['bounds'][j] for f in fs) for j in range(3)]+[max(f['bounds'][j] for f in fs) for j in range(3,6)]
    lo,hi=bb[2::3]
    if hi-lo<=EPS:return
    floors=[f['tag'] for f in fs if up(f) and near(f['bounds'][2],lo)]
    slopes=[f for f in fs if f['uf_type']==22 and EPS<abs(f['normal'][2])<1-EPS]
    rounds=[f for f in fs if f['uf_type']==16 and f['sense']==-1 and abs(f['direction'][2])<EPS]
    walls=[f for f in fs if vertical(f)]
    if len(floors)+len(slopes)+len(rounds)+len(walls)!=len(fs):return
    d=dict(seed_face_tags=floors,side_face_tags=sorted(tags-set(floors)),bounds_mm=bb,
           adjacent_face_tags=sorted(neighbours))
    kind=None
    ends=body.ends(tags,lo,hi)
    if ends and ends['open_edge_tags']:
        edge_ids=ends['open_edge_tags']
        ports=[body.edges[e]['vertices'][0][:2] for e in edge_ids]
        contact=[next(x for x in body.edges[e]['face_tags'] if x not in tags) for e in edge_ids]
        if not all(_outer(body.faces[x],body.a['bounds']) for x in contact):return
        corners=abs(sum(a*b for a,b in zip(*(body.faces[x]['normal'] for x in contact))))<EPS
        kind='corner_through_notch' if corners else 'side_through_notch'
        d.update(ends,depth_mm=hi-lo)
        if not corners:d['opening_mm']=math.dist(*ports)
    elif len(floors)==1 and not slopes and all(up(f) or vertical(f) for f in outside):
        rims=[t for t in neighbours if _outer(body.faces[t],body.a['bounds'])]
        if not any(up(f) and near(f['bounds'][2],hi) for f in outside):return
        if rounds:
            if not rims or not all(near(f['bounds'][2],lo) for f in rounds):return
            kind='filleted_open_slot'
            d.update(bottom_radius_mm=min(f['radius'] for f in rounds))
        elif not rims:
            if body.floor(tags,floors[0],lo,hi)!=[]:return
            kind='closed_profile_pocket'
        elif len(walls)==1 and len(rims)>=2:
            kind='step_region'
            d['protected_face_tags']=sorted(t for t in neighbours if axial(body.faces[t]) and body.faces[t]['sense']==1)
        if kind:d.update(depth_mm=hi-lo)
    elif len(rounds)==1 and not floors and not slopes:
        c=rounds[0];v=c['direction']
        # Separate a side-drilled radial hole from a concave channel intersecting the top.
        caps=[f for f in walls if f['uf_type']==22 and abs(sum(x*y for x,y in zip(v,f['normal'])))>.999999]
        if len(caps)!=1:return
        if len(fs)==2 and len(neighbours)==1 and len(c['edge_tags'])==2 and len(caps[0]['edge_tags'])==1:
            opening=outside[0]
            if opening['uf_type']!=22 or abs(sum(x*y for x,y in zip(v,opening['normal'])))<.999999:return
            if not all(body.edges[e]['circular'] for e in c['edge_tags']):return
            if not near(hi-lo,2*c['radius']):return
            depth=abs(sum((x-y)*z for x,y,z in zip(caps[0]['point'],opening['point'],v)))
            if depth<=EPS:return
            kind='radial_blind_bore'
            d.update(seed_face_tags=[c['tag']],bottom_face_tags=[caps[0]['tag']],diameter_mm=2*c['radius'],
                     depth_mm=depth,access_axis=opening['normal'],entry_face_tag=opening['tag'])
        elif any(up(f) and near(f['bounds'][2],hi) for f in outside) and near(c['bounds'][2],lo):
            if not any(_outer(f,body.a['bounds']) for f in outside):return
            kind='partial_round_channel'
            d.update(depth_mm=hi-lo,bottom_radius_mm=c['radius'])
    elif len(slopes)==1 and len(walls)==1 and len(tags)==2 and any(up(f) for f in outside):
        if not all(same(f['bounds'][2::3],[lo,hi]) for f in fs):return
        kind='inclined_wall_slot'
        d.update(depth_mm=hi-lo,wall_angle_deg=math.degrees(math.acos(abs(slopes[0]['normal'][2]))))
    elif len(walls)==1 and len(tags)==1 and walls[0]['uf_type']==22:
        parents=[i for i in items if i['kind']=='surface' and len(neighbours&set(i['face_tags']))==1]
        if len(parents)!=1:return
        c=body.faces[next(iter(neighbours&set(parents[0]['face_tags'])))]
        if c['uf_type']!=16 or abs(c['direction'][2])>EPS or c['sense']!=-1:return
        if abs(sum(x*y for x,y in zip(walls[0]['normal'],c['direction'])))<.999999:return
        kind='channel_end_wall';d.update(parent_feature_id=parents[0]['feature_id'])
    if not kind:return
    basis='residual_native_topology'
    return _entry(dict(face_tags=sorted(tags),types=[]),refs,kind,basis,d,
                  'hole' if kind=='radial_blind_bore' else 'frame')


def recover_planes(a,graph,items,refs,report):
    """Recover unowned +Z planes. A sewn analysis view never replaces CAD faces."""
    import xc_feature_decomposition as de
    regions=graph.get('extensions',{}).get('horizontal_regions',[])
    seeds={r['seed_face_tags'][0] for r in regions if len(r['seed_face_tags'])==1
           and r['boundary']['status']=='proven'}
    seeds.difference_update(t for h in a.get('holes',[]) for t in h['bottom_face_tags'])
    seeds.difference_update(t for it in items for t in it['face_tags'])
    if not seeds:return []
    body=Body(a)
    inv=report.get('face_inventory')
    recovered=[]
    for tags in _components(body,seeds):
        if tags&body.invalid:continue
        seed=body.faces[min(tags)]
        z=seed['point'][2]
        if any(not up(f) or abs(f['point'][2]-z)>1.e-7 or
               max(abs(f['bounds'][j]-z) for j in (2,5))>EPS
               for f in (body.faces[t] for t in tags)):continue
        # Do not claim a partial floor where another coplanar patch is
        # unresolved or already belongs to a different operation.
        neighbours={n for t in tags for n in body.adj[t].values()}-tags
        if not neighbours or neighbours&body.invalid or any(
                up(body.faces[t]) and near(body.faces[t]['point'][2],z) for t in neighbours):continue
        if len(tags)>1:
            outer={e for t in tags for e,n in body.adj[t].items() if n not in tags}
            edges=[]
            for edge in a['edges']:
                ids=edge['face_tags']
                if not tags.intersection(ids):edges.append(edge)
                elif edge['tag'] in outer:
                    edges.append(dict(edge,face_tags=[seed['tag'] if t in tags else t for t in ids]))
            faces=[f for f in a['faces'] if f['tag'] not in tags]
            faces.append(dict(seed,edge_tags=sorted(outer)))
            check=de.analyze_boundary(dict(a,faces=faces,edges=edges),seed['tag'])
            if check['status']!='proven':continue
        ordered=sorted(tags)
        kind='top_region' if near(z,a['bounds'][5]) else 'planar_region'
        desc=dict(seed_face_tags=ordered,side_face_tags=[],level_z_mm=z)
        item=_entry(dict(face_tags=ordered,types=[]),refs,kind,'planar_faces',desc)
        item['feature_id']='PLANE_'+'_'.join(map(str,ordered))
        items.append(item)
        recovered.append(item['feature_id'])
        if inv is not None:
            inv['supplement_ids'].append(item['feature_id'])
            for key in ('unexplained','reference_faces','other_direction_only'):
                inv[key]=sorted(set(inv[key])-tags)
            key='planar_only' if kind=='planar_region' else 'instance_faces'
            inv[key]=sorted(set(inv[key])|tags)
    # Only attach +Z surface observations to a unique seed owner. A wall
    # overlap or a competing instance cannot resolve an ownership conflict.
    for g in report.get('regions',[]):
        if g['axis']!='+Z' or g['link']!='unassigned' or not g['types']:continue
        if not all(k.startswith('SURFACE_PLANAR') for k in g['types']):continue
        ids=set(g['face_tags'])
        owners=[it for it in items if ids and ids<=set(it.get('descriptor',{}).get('seed_face_tags',[]))]
        if len(owners)==1 and owners[0]['feature_id'] in recovered:
            _owned(g,owners[0],'seed_subset')
    return recovered


def complete_body(report,body,items,refs):
    def region_owners():
        covered=set()
        for it in items:
            if it['kind']=='planar_region':continue
            if it['kind']=='boss_or_top_plane':
                covered.update(it.get('descriptor',{}).get('seed_face_tags',[]))
            else:covered.update(it['face_tags'])
        return covered
    known=region_owners()
    surfaces=set(body.faces)
    supports={t for t,f in body.faces.items() if _outer(f,body.a['bounds'])}
    other={t for g in report['regions'] if g['axis']!='+Z' for t in g['face_tags']}
    missed=surfaces-known-supports
    recovered=[]
    for subset in _components(body,missed):
        candidate=_residual(body,subset,items,refs)
        if not candidate:continue
        candidate['feature_id']='TOPO_'+candidate['feature_id'][3:]
        items.append(candidate);recovered.append(candidate['feature_id'])
    # A bare NX plane can be the floor of a recovered slot. Join its
    # observation to that feature and remove the stand-alone preview row.
    for plane in list(items):
        if plane['kind']!='planar_region' or plane.get('rows'):continue
        faces=set(plane['face_tags'])
        owners=[i for i in items if i['feature_id'] in recovered and faces==set(i['descriptor']['seed_face_tags'])]
        if len(owners)!=1:continue
        for g in report['regions']:
            if g['axis']=='+Z' and g['feature_ids']==[plane['feature_id']]:
                _owned(g,owners[0],'component_floor')
        items.remove(plane)
    known=region_owners()
    planes={t for it in items if it['kind']=='planar_region' for t in it['face_tags']}-known
    remaining=surfaces-known-supports-planes
    report['face_inventory']=dict(instance_faces=sorted(known),reference_faces=sorted(supports-known),
        planar_only=sorted(planes-supports),other_direction_only=sorted(remaining&other),
        unexplained=sorted(remaining-other),supplement_ids=recovered)
