"""Read-only NX evidence and candidate STEP-NC concepts. No CAM operations.

NX tags are scoped to the current part/body snapshot. This is a cross-reference,
not an EXPRESS writer, acceptance certificate or new manufacturing IR.
"""
import math
from collections import Counter,defaultdict,namedtuple
from xc_nx_regions import Body, EPS, near, same, axial


def sub(a,b):return [x-y for x,y in zip(a,b)]
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def norm(v):return math.sqrt(dot(v,v))
def unit(v):return [x/norm(v) for x in v] if norm(v)>EPS else [0.,0.,0.]
def along(v,w):return near(abs(dot(unit(v),unit(w))),1.)
def ends(edge):return edge['vertices']
def span(edge):return sub(*ends(edge))


def _round(body,f,links):
    # Require a full circular section, two generators and tangency to BOTH
    # planes. A semicylindrical slot end does not pass the quarter-arc test.
    lines=[(e,n) for e,n in links if e['linear']]
    arcs=[e for e,n in links if e['circular']]
    if len(lines)!=2 or len(arcs) not in (1,2) or f['sense'] not in (-1,1):return
    r=f['radius'];v=unit(f['direction'])
    if not math.isfinite(r) or r<=EPS:return
    centers=[]
    for e in arcs:
        g=e.get('arc_geometry')
        if (not g or not near(g['radius'],r) or not near(abs(g['sweep_radians']),math.pi/2)
                or not along(g['axis'],v)):return
        c=g['center'];delta=sub(c,f['point'])
        if norm(sub(delta,[x*dot(delta,v) for x in v]))>EPS:return
        if not near(norm(sub(*ends(e))),math.sqrt(2.)*r):return
        centers.append(c)
    trimmed=len(arcs)==1
    if trimmed:
        # Intersecting end cylinder. Do not infer a constant sweep length.
        tail,end=next((e,n) for e,n in links if not e['linear'] and not e['circular'])
        if end['uf_type']!=16 or abs(dot(end['direction'],v))>EPS:return
        if not near(abs(f['uv_bounds'][1]-f['uv_bounds'][0]),math.pi/2):return
        for p in ends(tail):
            delta=sub(p,end['point'])
            if not near(norm(sub(delta,[x*dot(delta,end['direction']) for x in end['direction']])),end['radius']):return
    elif not along(sub(*centers),v):return
    lengths=[]
    for edge,n in lines:
        if n['uf_type']!=22 or not along(span(edge),v):return
        lengths.append(norm(span(edge)))
        for p in ends(edge):
            if not near(dot(sub(p,n['point']),n['normal']),0.):return
            delta=sub(p,f['point'])
            if not same(sub(delta,[x*dot(delta,v) for x in v]),[r*f['sense']*x for x in n['normal']]):return
        for cap in (arcs+[tail] if trimmed else arcs):
            if sum(any(same(p,q) for q in ends(cap)) for p in ends(edge))!=1:return
    if not near(dot(lines[0][1]['normal'],lines[1][1]['normal']),0.):return
    if not trimmed and not all(near(x,math.dist(*centers)) for x in lengths):return
    return dict(entity='edge_round',size_mm=r,generator_lengths_mm=sorted(lengths),trimmed=trimmed,
                form='concave' if f['sense']==-1 else 'convex',
                support_face_tags=sorted(n['tag'] for e,n in lines))


def _bevel(body,f,links):
    # Only external straight symmetric 45 degree shoulders. Exclude two
    # sloping faces of a V, inside ramps, triangular or cropped boundaries.
    if any(not e['linear'] or n['uf_type']!=22 for e,n in links):return
    sides=[(e,n) for e,n in links if near(dot(f['normal'],n['normal']),math.sqrt(.5))]
    if len(sides)!=2:return
    (a,u),(b,v)=sides
    if not near(dot(u['normal'],v['normal']),0.) or not along(span(a),span(b)):return
    length=norm(span(a))
    if length<=EPS or not near(length,norm(span(b))):return
    sizes=[]
    for e,n in links:
        if e in (a,b):continue
        if not along(n['normal'],span(a)) or not near(dot(n['normal'],f['normal']),0.):return
        pts=[]
        for edge,base in sides:
            pts_here=[p for p in ends(edge) if any(same(p,q) for q in ends(e))]
            if len(pts_here)!=1 or not near(dot(sub(pts_here[0],base['point']),base['normal']),0.):return
            pts.append(pts_here[0])
        delta=sub(*pts);size=dot(delta,u['normal'])
        if size<=EPS or not near(-dot(delta,v['normal']),size) or not near(norm(delta),size*math.sqrt(2.)):return
        sizes.append(size)
    if len(sizes)!=2 or not near(*sizes):return
    return dict(entity='chamfer',size_mm=sizes[0],generator_lengths_mm=[length,length],trimmed=False,form='convex',
                support_face_tags=sorted([u['tag'],v['tag']]))


def supported_transitions(candidates):
    # A wide planar web between two narrow 45-degree chamfers also
    # satisfies the local four-edge test. Avoid inverting face ownership.
    by_tag={v['face_tag']:v for v in candidates if v['entity']=='chamfer'}
    for row in candidates:
        if row['entity']=='chamfer':
            support=row['support_face_tags']
            if len(support)==2 and all(
                k in by_tag and row['face_tag'] in by_tag[k]['support_face_tags'] and
                by_tag[k]['size_mm']+EPS<row['size_mm'] for k in support):
                continue
        yield row


def transitions(body,items):
    yield from supported_transitions(list(_candidates(body,items)))


def residual_transitions(body,items,layer,inventory,unassigned):
    """Recheck the saved transition witnesses without claiming the surfaces."""
    wanted=set(inventory.get('transition_only',())) & set(unassigned)
    if not wanted or body.a.get('units')!='mm':return
    saved=defaultdict(list)
    for row in layer.get('transitions',[]):
        if row['face_tag'] in wanted:saved[row['face_tag']].append(row)
    for row in transitions(body,items):
        t=row['face_tag']
        if t not in wanted or len(saved[t])!=1 or row['parent_ids']:continue
        prior,=saved[t]
        lengths=prior.get('generator_lengths_mm')
        if (prior.get('execution_ready') is not False or prior.get('parent_ids')!=[]
                or any(prior.get(k)!=row[k] for k in ('entity','form','trimmed','edge_tags','support_face_tags'))
                or type(prior.get('size_mm')) not in (float,int) or not near(prior['size_mm'],row['size_mm'])
                or not isinstance(lengths,list) or any(type(n) not in (float,int) for n in lengths)
                or not same(lengths,row['generator_lengths_mm'])):continue
        yield row


def _candidates(body,items):
    for tag,f in sorted(body.faces.items()):
        if tag in body.invalid or f['uf_type'] not in (16,22) or len(body.adj[tag])!=4:continue
        if set(body.adj[tag].values())&body.invalid:continue
        links=[(body.edges[e],body.faces[n]) for e,n in body.adj[tag].items()]
        if any(len(ends(e))!=2 for e,n in links):continue
        result=(_round if f['uf_type']==16 else _bevel)(body,f,links)
        if not result:continue
        parents=[i['feature_id'] for i in items if tag in i['face_tags']]
        yield dict(result,face_tag=tag,edge_tags=sorted(body.adj[tag]),parent_ids=parents,
                   execution_ready=False)


def _port_dimensions(body,item,values):
    """Single opening in one outside plane, through the whole plate.
    Compare native values against actual end faces, tangencies and rim.
    NX length can include an extension of a few microns. Use the B-rep value.
    """
    d=item['descriptor']
    tags=set(item['face_tags'])
    if not body.connected(tags) or len(d.get('open_edge_tags',[]))!=2:return
    opening=d['open_edge_tags']
    ports=[body.edges[t] for t in opening]
    other=[list(set(e['face_tags'])-tags) for e in ports]
    if any(len(x)!=1 for x in other):return
    outside=body.faces[other[0][0]]
    opposite=body.faces[other[1][0]]
    if opposite['uf_type']!=22 or opposite['tag'] in body.invalid or not same(opposite['normal'],outside['normal']):return
    if outside['uf_type']!=22 or abs(outside['normal'][2])>EPS or outside['tag'] in body.invalid:return
    axis=max((0,1),key=lambda j:abs(outside['normal'][j]))
    sign=outside['normal'][axis]
    if not near(abs(sign),1.):return
    limit=body.a['bounds'][axis+(3 if sign>0 else 0)]
    walls=[body.faces[t] for t in tags]
    lo,hi=body.a['bounds'][2::3]
    if not near(hi-lo,d['depth_mm']) or not all(same(w['bounds'][2::3],[lo,hi]) for w in walls):return
    if any(not near(p[axis],limit) for e in ports for p in ends(e)):return
    length=max(sign*(limit-w['bounds'][axis+(0 if sign>0 else 3)]) for w in walls)
    width=math.dist(*(ends(e)[0][:2] for e in ports))
    if min(width,length)<=EPS or not near(width,d['opening_mm']):return
    if not near(values.get('DEPTH',-1),hi-lo) or abs(values.get('LENGTH',-1)-length)>.01:return
    radius=values.get('RADIUS',0.)
    if not math.isfinite(radius) or radius<=EPS:return
    cs=[w for w in walls if axial(w)]
    ps=[w for w in walls if w['uf_type']==22]
    if any(not near(c['radius'],radius) or c['sense']!=-1 for c in cs):return
    types=d['native_types']
    if 'SLOT_U_SHAPED' in types:
        if len(cs)!=1 or len(ps)!=2 or not near(2*radius,width) or length<=radius:return
    elif 'SLOT_RECTANGULAR' in types:
        if len(cs)!=2 or len(ps)!=3 or not near(width,values.get('WIDTH',-1)) or min(width/2,length)<=radius:return
    else:return
    for c in cs:
        neighbours=[(body.edges[e],body.faces[n]) for e,n in body.adj[c['tag']].items() if n in tags]
        if len(neighbours)!=2:return
        for e,n in neighbours:
            if n['uf_type']!=22 or not e['linear'] or not all(
                same(sub(p[:2],c['point'][:2]),[-x*radius for x in n['normal'][:2]]) for p in ends(e)):return
    return dict(length_mm=length,width_mm=width,inner_radius_mm=radius,depth_mm=hi-lo)


def open_through_candidates(a,items,native,catalog,tm):
    # Test against the existing through-slot table only. Never insert this
    # conditional hypothesis into the executable bindings or modify the CSV.
    if catalog.get('source_version')!=6:return {}
    by_tags={tuple(sorted(g['face_tags'])):g for g in native['regions'] if g['axis']=='+Z' and g['link']=='exact'}
    result={};body=Body(a)
    for item in items:
        if item['kind']!='through_open_slot' or item['status']!='unsupported':continue
        g=by_tags.get(tuple(sorted(item['face_tags'])))
        if not g or g['feature_ids']!=[item['feature_id']]:continue
        dims=_port_dimensions(body,item,g.get('native_values',{}))
        if not dims:continue
        f=dict(item['descriptor'],id=item['feature_id'],kind=item['kind'],family=14,subtype=0,unresolved=[])
        f.update(dims,seed_face_tags=sorted(item['face_tags']))
        f=tm.metrics.attach(f,a)
        scalar=2*dims['inner_radius_mm']
        f.update(source_feature_size_raw=scalar,source_slope_raw=0.)
        f['source_metric_evidence'].update(status='analytic_candidate_only',S=scalar,
            reason='through opening: family 14 and scalar require confirmation')
        m=tm.strategies.match_feature(f,catalog,selection_policy=tm.frames.POLICY)
        b=next((x for x in m['blocks'] if x['id']==m['selected_block_id']),{})
        rows=[tm._row(r) for r in m['candidates'] if r['selected']]
        result[item['feature_id']]=dict(dimensions=dims,status=m['status'],block=b.get('name'),
            block_line=b.get('source',{}).get('line'),rows=rows,execution_ready=False)
    return result


# STEP-NC ARM vocabulary. Explicit mappings only. Ambiguous islands, stock
# boundaries and mixed faces stay unclassified without an asserted sub-type.
_CLASSES={
    'planar_face':'planar_region top_region',
    'closed_pocket':'closed_pocket rounded_rectangular_pocket closed_profile_pocket',
    'open_pocket':'open_notch',
    'step':'step_region',
    'slot':('capsule_slot through_capsule_slot through_slot open_slot_region through_open_slot '
            't_slot v_slot right_angle_v_slot dovetail_slot inverted_dovetail_slot inclined_wall_slot '
            'curved_blind_slot curved_through_slot filleted_slot filleted_open_slot round_bottom_channel partial_round_channel'),
    'boss':'round_boss circular_boss_top',
    'round_hole':'through_bore blind_bore cone_bottom_bore radial_blind_bore tapered_through_bore tapered_blind_bore',
    'countersunk_hole':'countersunk_through_bore',
    'compound_feature':'stepped_blind_bore stepped_through_bore reverse_stepped_bore',
    'region':'surface'
}
BY_KIND={kind:entity for entity,kinds in _CLASSES.items() for kind in kinds.split()}


def _entity(item):
    k=item['kind'];d=item.get('descriptor',{})
    if k=='open_pocket':return 'step' if d.get('subtype')==5 else 'open_pocket'
    if k=='single_island_floor' and d.get('depth_mm',0)>0:return 'closed_pocket'
    if k=='stepped_through_bore' and d.get('segments')==2 and len(d.get('shoulder_face_tags',[]))==1:
        ss=d.get('axial_segments',[])
        if len(ss)==2 and ss[0]['diameter']>ss[1]['diameter'] and near(ss[0]['bottom_z'],ss[1]['top_z']):
            return 'counterbore_hole'
    return BY_KIND.get(k)


def _number(v):
    return type(v) in (int,float) and math.isfinite(v)


def _matches(v,w):
    return _number(v) and _number(w) and near(v,w)


def _vector(v,w):
    return (isinstance(v,(list,tuple)) and len(v)==len(w)
            and all(_matches(a,b) for a,b in zip(v,w)))


def _tags(values):
    return (isinstance(values,(list,tuple)) and all(type(t) is int and t>0 for t in values)
            and len(set(values))==len(values))


def _step3_problem(item,groups,center=None,*,original=False):
    """Parametric dimensions are ordered from the entrance, without sorting or rescaling."""
    tags=item['face_tags']
    matches=[(g,o) for g in groups if set(g['face_tags'])==set(tags)
             for o in g['observations'] if o['mode']=='Parametric']
    if len(matches)>1:return 'AXIAL_DUPLICATE_MAPPING'
    if not matches:return 'AXIAL_OBSERVATION_CONFLICT'
    group,obs=matches[0]
    if not _tags(group['face_tags']):return 'AXIAL_DUPLICATE_MAPPING'
    if (obs['type']!='STEP3HOLE'
            or original and (group.get('link')!='exact' or group.get('feature_id')!=item['feature_id'])
            or obs['parameters']['errors']!=[]):return 'AXIAL_OBSERVATION_CONFLICT'
    v=obs['parameters']['values']
    d=item['descriptor'];ss=d['axial_segments']
    origin=[v[k+'_POSITION'] for k in 'XYZ']
    if (not all(_number(x) for x in origin) or not _matches(origin[2],ss[0]['top_z'])
            or center is not None and not _vector(origin[:2],center)
            or 'entry_center_mm' in d and not _vector(d['entry_center_mm'],origin)):return 'AXIAL_CENTER_CONFLICT'
    if not _vector([v[k+'_ORIENTATION_D'] for k in 'XYZ'],[0,0,-1]):return 'AXIAL_AXIS_CONFLICT'
    if not _matches(v['DEPTH'],d['depth_mm']):return 'AXIAL_SEGMENT_CONFLICT'
    individual=cumulative=True
    for i,s in enumerate(ss,1):
        if not _matches(v['DIAMETER_'+str(i)],s['diameter']):return 'AXIAL_SEGMENT_CONFLICT'
        if 'center' in s and not _vector(s['center'][:2],origin[:2]):return 'AXIAL_CENTER_CONFLICT'
        # The final through depth can be carried by DEPTH alone.
        key='DEPTH_'+str(i)
        if i==3 and key not in v:continue
        individual &= _matches(v[key],s['depth'])
        cumulative &= _matches(v[key],origin[2]-s['bottom_z'])
    if not (individual or cumulative):return 'AXIAL_SEGMENT_CONFLICT'


def _step3_observation(item,groups,center=None,*,original=False):
    return _step3_problem(item,groups,center,original=original) is None


def _step3_scan_issue(item,native,center=None):
    from xc_multiview import REJECT
    try:
        issue=_step3_problem(item,item['nx_features'],center)
        if issue or native is None:return issue
        if native.get('status')!='ok' or native.get('restored') is not True:return 'AXIAL_OBSERVATION_CONFLICT'
        if not _vector(native['direction'],[0,0,1]):return 'AXIAL_AXIS_CONFLICT'
        return _step3_problem(item,native['features'],center,original=True)
    except REJECT+(AttributeError,):return 'AXIAL_OBSERVATION_CONFLICT'


def _axial_descriptor(item):
    """Checks possible from a template item alone, before current UF faces are available."""
    d=item['descriptor'];ss=d['axial_segments']
    walls=[s['face_tag'] for s in ss]
    shoulders=d['shoulder_face_tags']
    tags=item['face_tags']
    if (type(d['segments']) is not int or d['segments']!=len(walls)
            or (len(walls)!=1 if item['kind'] in ('through_bore','blind_bore') else len(walls)<2)
            or not _tags(walls+shoulders) or len(shoulders)!=len(walls)-1
            or not _tags(d['seed_face_tags']) or walls!=d['seed_face_tags']
            or not _tags(tags) or not set(walls+shoulders)<=set(tags)):return False
    if item['kind']=='stepped_through_bore' and len(tags)!=len(walls+shoulders):return False
    if ('access_axis' in d and not _vector(d['access_axis'],[0,0,1])
            or 'observed_axes' in d and (len(d['observed_axes'])!=1 or not _vector(d['observed_axes'][0],[0,0,1]))):
        return False
    for s in ss:
        if (not all(_number(s[k]) for k in ('diameter','depth','top_z','bottom_z'))
                or s['diameter']<=0 or s['depth']<=0 or s['top_z']<=s['bottom_z']
                or not near(s['depth'],s['top_z']-s['bottom_z'])
                or 'diameter_mm' in s and not _matches(s['diameter_mm'],s['diameter'])
                or 'access_axis' in s and not _vector(s['access_axis'],[0,0,1])
                or 'direction' in s and not any(_vector(s['direction'],[0,0,z]) for z in (1,-1))):return False
    reverse=False
    for top,bottom in zip(ss,ss[1:]):
        if not near(top['bottom_z'],bottom['top_z']) or near(top['diameter'],bottom['diameter']):return False
        if top['diameter']<bottom['diameter']:reverse=True
    # The axial recognizer records the minimum diameter. A directional port
    # records the entrance diameter and is verified separately by _same_port.
    return (reverse==(item['kind']=='reverse_stepped_bore')
            and _matches(d['diameter_mm'],min(s['diameter'] for s in ss))
            and _matches(d['depth_mm'],ss[0]['top_z']-ss[-1]['bottom_z']))


def three_stage_evidence(item):
    from xc_multiview import REJECT
    try:
        return (item['kind']=='stepped_through_bore' and item['descriptor']['segments']==3
                and not item.get('threads') and _axial_descriptor(item)
                and _step3_observation(item,item['nx_features']))
    except REJECT+(AttributeError,):
        return False


def _through_ends(body,source,d,center,*,blind=False):
    """Check signed work-frame openings and the actual trims for each selected span."""
    from xc_multiview import _edge, _support
    from xc_nx_bore_groups import ring
    segments=d['axial_segments']
    shoulders=d['shoulder_face_tags']
    # Older compact records only contain the interfaces between successive
    # cylinders. Preserve their existing candidate semantics, never infer ports.
    if (len(segments)==3 and 'entry_face_tags' not in source and 'exit_face_tags' not in source
            and 'entry_face_tag' not in d and 'exit_face_tag' not in d
            and all(u in shoulders for s in segments for u in body.adj[s['face_tag']].values())):
        return
    entry=source.get('entry_face_tags')
    exit_=source.get('bottom_face_tags' if blind else 'exit_face_tags')
    if blind and source.get('exit_face_tags')!=[]:return 'AXIAL_END_CONFLICT'
    if not (_tags(entry) and _tags(exit_) and len(entry)==len(exit_)==1):
        return 'AXIAL_END_CONFLICT'
    planes=[entry[0],*shoulders,exit_[0]]
    if not _tags(planes):return 'AXIAL_END_CONFLICT'
    # The two-stage normalizer also accepts a topology-only snapshot. Check
    # both signed planes and reciprocal adjacency there. If any trim evidence
    # was supplied, require the full set, as in the other measured stacks.
    topology_only=len(segments)==2 and all(
        'circular' not in body.edges[e] and 'arc_geometry' not in body.edges[e]
        for s in segments for e in body.adj[s['face_tag']])
    try:
        for key,t,z,sign in (('entry_face_tag',planes[0],segments[0]['top_z'],1),
                             ('bottom_face_tag' if blind else 'exit_face_tag',planes[-1],
                              segments[-1]['bottom_z'],1 if blind else -1)):
            if key in d and (type(d[key]) is not int or d[key]!=t):return 'AXIAL_END_CONFLICT'
            # A flat cap is a disk, not an annular shoulder with another wall.
            cap=blind and t==planes[-1]
            if cap and len(body.adj[t])!=1:return 'AXIAL_END_CONFLICT'
            if topology_only or cap:
                f=body.faces[t]
                if (t in body.invalid or f['uf_type']!=22 or not _vector(f['normal'],[0,0,sign])
                        or not _matches(f['point'][2],z)):return 'AXIAL_END_CONFLICT'
            else:_support(body,t,[0,0,sign],[*center,z])
    except ValueError:return 'AXIAL_END_CONFLICT'
    for i,s in enumerate(segments):
        wall=s['face_tag']
        if set(body.adj[wall].values())!=set(planes[i:i+2]):return 'AXIAL_END_CONFLICT'
        if topology_only:continue
        for plane,z in zip(planes[i:i+2],(s['top_z'],s['bottom_z'])):
            edge=_edge(body,wall,plane)
            if not any(_vector(edge['arc_geometry']['axis'],[0,0,q]) for q in (-1,1)):
                return 'AXIAL_AXIS_CONFLICT'
            try:
                ring(edge,[0,0,1],[*center,z],s['diameter']/2)
            except ValueError:return 'AXIAL_SEGMENT_CONFLICT'


def _axial_problem(body,item,native,owners=None):
    """First failed check on the ordered cylinder stack. Never infer a setup."""
    from xc_template_match import _shoulders
    d=item['descriptor']
    segments=d['axial_segments']
    walls=[s['face_tag'] for s in segments]
    if (not _tags(walls) or not _tags(item['face_tags']) or not _tags(d['seed_face_tags'])
            or not _tags(d['shoulder_face_tags'])):return 'AXIAL_DUPLICATE_MAPPING'
    if d.get('crossing_face_tags'):return 'AXIAL_INTERSECTION'
    if 'access_axis' in d and not _vector(d['access_axis'],[0,0,1]):return 'AXIAL_AXIS_CONFLICT'
    forward=item['kind']!='reverse_stepped_bore'
    if forward and any(s['diameter']<t['diameter'] for s,t in zip(segments,segments[1:])):
        return 'AXIAL_REVERSE_SHOULDER'
    if not _axial_descriptor(item):return 'AXIAL_SEGMENT_CONFLICT'
    if len(walls)<=2 and item.get('rows'):
        mapped={str(i):t for i,t in enumerate(walls,1)}
        for row in item.get('rows',[]):
            segment=row.get('hole_segment')
            if (segment not in (None,'','0') and segment not in mapped or 'segment_face_tag' in row and
                    (type(row['segment_face_tag']) is not int or row['segment_face_tag']!=mapped.get(segment))):
                return 'AXIAL_MAPPING_CONFLICT'
    if body is None:
        if len(walls)==3 and item['kind']=='stepped_through_bore' and item.get('nx_features'):
            return _step3_scan_issue(item,native)
        return
    if body.a.get('units')!='mm' or body.invalid.intersection(item['face_tags']):return 'AXIAL_BODY_INCOMPLETE'
    if owners is None:
        owners=[(i,h) for i,h in enumerate(body.a['holes'],1) if set(walls).intersection(h['face_tags'])]
    if len(owners)>1:return 'AXIAL_DUPLICATE_MAPPING'
    if not owners:return 'AXIAL_BODY_INCOMPLETE'
    (index,source),=owners
    key=item['feature_id']
    # Only the existing H_NNN convention encodes a one-based analysis index.
    if key.startswith('H_') and key[2:].isdigit() and key!='H_%03d'%index:return 'AXIAL_MAPPING_CONFLICT'
    if source.get('crossing_face_tags'):return 'AXIAL_INTERSECTION'
    if not _tags(source['face_tags']) or source['face_tags']!=walls or len(source['segments'])!=len(walls):
        return 'AXIAL_SEGMENT_CONFLICT'
    center=body.faces[walls[0]]['point'][:2]
    origin=[*center,segments[0]['top_z']]
    if source.get('top_down_diameters_nonincreasing',forward) is not forward:return 'AXIAL_REVERSE_SHOULDER'
    if (len(center)!=2 or not all(_number(x) for x in center)
            or 'center' in source and not _vector(source['center'],origin)
            or 'entry_center_mm' in d and not _vector(d['entry_center_mm'],origin)):return 'AXIAL_CENTER_CONFLICT'
    if ('depth' in source and not _matches(source['depth'],d['depth_mm'])
            or 'entry_z' in source and not _matches(source['entry_z'],origin[2])
            or 'bottom_z' in source and not _matches(source['bottom_z'],segments[-1]['bottom_z'])):return 'AXIAL_SEGMENT_CONFLICT'
    if item['kind']=='through_bore':
        if (source.get('kind')!='through' or source.get('through') is not True
                or source.get('termination')!='through' or source.get('bottom_face_tags')!=[]
                or source.get('top_down_diameters_nonincreasing') is not True):return 'AXIAL_END_CONFLICT'
    elif item['kind']=='stepped_through_bore':
        if (source.get('kind','stepped_through')!='stepped_through'
                or source.get('through',True) is not True or source.get('termination','through')!='through'):
            return 'AXIAL_END_CONFLICT'
    elif item['kind']=='reverse_stepped_bore':
        if (item.get('rows') or item.get('dimension_options') or item.get('execution_ready')
                or item.get('status') in ('matched','selected','dimension_candidate')):return 'AXIAL_REVERSE_SHOULDER'
    for s,original in zip(segments,source['segments']):
        tag=s['face_tag'];face=body.faces[tag]
        if not any(_vector(face['direction'],[0,0,z]) for z in (1,-1)):return 'AXIAL_AXIS_CONFLICT'
        if (not _vector(face['point'][:2],center)
                or 'center' in s and not _vector(s['center'][:2],center)):return 'AXIAL_CENTER_CONFLICT'
        # A full angular span alone does not exclude a cross-drilled opening.
        # Inspect actual neighbour edges, never just overlapping boxes.
        if any(body.faces[other]['uf_type'] in (16,17) and other not in d.get('cone_face_tags',())
               for other in body.adj[tag].values()):return 'AXIAL_INTERSECTION'
        if ('uv_bounds' in face and not near(face['uv_bounds'][1]-face['uv_bounds'][0],math.tau)
                or len(face['edge_tags'])>2):return 'AXIAL_INTERRUPTED_WALL'
        if (type(original['face_tag']) is not int or original['face_tag']!=tag or face['uf_type']!=16
                or face['sense']!=-1 or not _number(face['radius'])
                or not all(_matches(s[k],original[k]) for k in ('top_z','bottom_z','diameter','depth'))
                or not near(s['diameter'],2*face['radius'])
                or not _vector(face['bounds'][2::3],[s['bottom_z'],s['top_z']])):return 'AXIAL_SEGMENT_CONFLICT'
    shoulders=_shoulders(body.a,source) if len(walls)>1 else []
    expected=walls+shoulders+source.get('bottom_face_tags',[])+d.get('cone_face_tags',[])
    if shoulders!=d['shoulder_face_tags'] or not _tags(expected) or sorted(expected)!=sorted(item['face_tags']):
        return 'AXIAL_SHOULDER_CONFLICT'
    for t,top,bottom in zip(shoulders,segments,segments[1:]):
        sign=1 if top['diameter']>bottom['diameter'] else -1
        if not _vector(body.faces[t]['normal'],[0,0,sign]):return 'AXIAL_REVERSE_SHOULDER'
    if item['kind']=='through_bore' or item['kind']=='stepped_through_bore' and len(walls)==2:
        return _through_ends(body,source,d,center)
    if len(walls)==3 and item['kind']=='stepped_through_bore':
        issue=_through_ends(body,source,d,center)
        if issue:return issue
        preview=('dimension_options' in item or item.get('status') in ('dimension_candidate','matched','selected')
                 or item.get('execution_ready') or item.get('rows'))
        observed=any(o['mode']=='Parametric' and o['type']=='STEP3HOLE'
                     for g in item.get('nx_features',[]) for o in g['observations'])
        if observed or preview:
            if not {'center','entry_z','bottom_z','depth','through','termination',
                    'top_down_diameters_nonincreasing'}<=source.keys():return 'AXIAL_BODY_INCOMPLETE'
            issue=_step3_scan_issue(item,native,center)
            if issue:return issue
        if preview and not _preview_consistent(item,segments):return 'AXIAL_PREVIEW_CONFLICT'


def _axial_stack(body,item,native):
    return _axial_problem(body,item,native) is None


def recorded_axial_issue(item):
    first=None
    for error in item.get('errors',[]):
        if error in ('AXIAL_MAPPING_CONFLICT','AXIAL_DUPLICATE_MAPPING'):return error
        if isinstance(error,str) and error.startswith('AXIAL_') and error!='AXIAL_BODY_PENDING':
            first=first or error
    return first


def _continues_across_shoulders(body,wall,*,selected_walls=None):
    """Check for a continuation outside a proposed wall selection.

    An eccentric or tapered middle section can split the analytic candidates.
    Keep the fragment pending, without inferring any combined feature.
    A single continuation outside a selection already proves a partial
    bore. Without a selection this helper checks for two further sections.
    """
    def across(t):
        for tag in body.adj.get(t,{}).values():
            plane=body.faces[tag]
            if plane['uf_type']!=22 or len(body.adj[tag])!=2 or not near(abs(plane['normal'][2]),1.):continue
            # A planar shoulder can be split into coplanar annuli by a trim.
            # Recognition follows only complete circular continuations. For a
            # manual subset, an adjacent inward wall is already a conflict:
            # missing or inconsistent data on that wall cannot create a port.
            seen={t}
            while tag not in seen:
                if tag in body.invalid:
                    if selected_walls is not None:
                        raise ValueError('Incomplete adjacent boundary at the proposed bore opening')
                    break
                f=body.faces[tag]
                if f['uf_type'] in (16,17):
                    if f['sense']==-1 and (selected_walls is not None or near(abs(f['direction'][2]),1.)):
                        yield tag
                    elif selected_walls is not None:
                        # At either end of a plain annular part, the outer
                        # wall stays behind the end plane. A wall extending
                        # through its outward side contradicts that reading.
                        sign=plane['normal'][2];z=plane['point'][2]
                        far=f['bounds'][5 if sign>0 else 2]
                        if not _number(far) or sign*(far-z)>EPS:
                            raise ValueError('Inconsistent adjacent wall at the proposed opening')
                    break
                rims=body.adj[tag]
                if (f['uf_type']!=22 or not _vector(f['normal'],plane['normal'])
                        or not _matches(f['point'][2],plane['point'][2]) or len(rims)!=2
                        or selected_walls is None and not all(body.edges[e].get('circular') for e in rims)):break
                seen.add(tag)
                following=set(rims.values())-seen
                if len(following)!=1:break
                tag,=following
    if selected_walls is not None:
        return any(other not in selected_walls for other in across(wall))
    return any(end!=wall for middle in across(wall) for end in across(middle))


def axial_diagnostics(items,body=None,native=None):
    """Check the complete batch before any selected hole table is opened."""
    from xc_multiview import REJECT
    targets=[it for it in items if compound_hole(it) and it['kind']!='indexed_stepped_bore']
    singles=[it for it in items if it.get('role')=='hole' and it.get('kind')=='through_bore'
             and not compound_hole(it)]
    if not targets and not singles:return {}
    errors=REJECT+(AttributeError,)
    checked=targets+singles
    try:
        if isinstance(body,dict):
            for name in ('faces','edges'):
                if len({v['tag'] for v in body[name]})!=len(body[name]):
                    return {it['feature_id']:'AXIAL_DUPLICATE_MAPPING' for it in checked}
            body=Body(body)
        counts=Counter(it['feature_id'] for it in items)
        owners=Counter(t for it in items if it.get('role')=='hole' for t in set(it['face_tags']))
        shared={t for it in checked for t in it['face_tags'] if owners[t]>1}
        indexed={}
        if singles and body is not None:
            for i,h in enumerate(body.a['holes'],1):
                for tag in h['face_tags']:indexed.setdefault(tag,[]).append((i,h))
    except errors:return {it['feature_id']:'AXIAL_BODY_INCOMPLETE' for it in checked}
    issues={it['feature_id']:'AXIAL_DUPLICATE_MAPPING' for it in items
            if it.get('role')=='hole' and shared.intersection(it['face_tags'])}
    for it in singles:
        try:
            key=it['feature_id']
            d=it.get('descriptor') or {}
            if counts[key]>1 or key in issues:
                issues[key]='AXIAL_DUPLICATE_MAPPING'
                continue
            # WorkbenchRimBores owns its separate unbound core + two lips.
            # Its full thickness is not the axial length of one cylinder.
            rims=d.get('rim_face_tags')
            if (it.get('status')=='dimension_candidate' and not it.get('rows') and not it.get('execution_ready')
                    and _tags(rims) and len(rims)==2 and _tags(it['face_tags'])
                    and len(it['face_tags'])==3 and it['face_tags']==d['seed_face_tags']+rims):
                continue
            # A row-only audit may list segment tags without an axial claim.
            # Recheck all measured instances and every selected/bound intent.
            measured=('segments' in d or 'seed_face_tags' in d or it.get('execution_ready')
                      or it.get('status') in ('selected','matched','dimension_candidate'))
            if not _tags(it.get('face_tags')) or len(it['face_tags'])!=1:
                if measured:issues.setdefault(key,'AXIAL_MAPPING_CONFLICT')
                continue
            tag,=it['face_tags']
            # The next inward wall is enough to disprove an isolated
            # selection. Losing the wall beyond it must not clear the hold.
            if body is not None and _continues_across_shoulders(body,tag,selected_walls={tag}):
                issues[key]='AXIAL_SEGMENT_CONFLICT'
            elif measured:
                issue=_axial_problem(body,it,native,indexed.get(tag,[]))
                if issue:issues[key]=issue
        except errors:issues.setdefault(it['feature_id'],'AXIAL_BODY_INCOMPLETE')
    for it in targets:
        key=it['feature_id']
        try:
            if counts[key]>1 or key in issues:
                issue='AXIAL_DUPLICATE_MAPPING'
            else:
                issue=_axial_problem(body,it,native)
        except errors:issue='AXIAL_BODY_INCOMPLETE'
        if issue:issues[key]=issue
    return issues


def _same_port(observed,current):
    """Compare the existing directional recognizer's evidence, including every interrupted patch."""
    if 'axial_segments' in observed or 'segments' in observed:return False
    for k,v in current.items():
        old=observed[k]
        if k.endswith('_face_tags'):
            if any(type(t) is not int for t in old) or sorted(old)!=sorted(v):return False
        elif k.endswith('_face_tag'):
            if type(old) is not int or old!=v:return False
        elif type(v) in (int,float):
            if not _matches(old,v):return False
        elif k in ('entry_center_mm','access_axis'):
            if not _vector(old,v):return False
        elif k=='observed_axes':
            if len(old)!=len(v) or not all(_vector(a,b) for a,b in zip(old,v)):return False
        elif old!=v:return False
    return True


def compound_hole(it):
    d=it.get('descriptor') or {}
    return it.get('role')=='hole' and (
        it.get('kind') in ('stepped_blind_bore','stepped_through_bore','reverse_stepped_bore','indexed_stepped_bore')
        or d.get('segments') not in (None,0,1)
        or isinstance(d.get('axial_segments'),list) and len(d['axial_segments'])>1)


def segment_issues(a,items,native,body=None):
    """Validate complete local evidence. Never create segment-sized features."""
    from xc_multiview import REJECT,AXES,_active
    targets=[it for it in items if compound_hole(it)]
    recorded={it['feature_id'] for it in items if it.get('role')=='hole' and recorded_axial_issue(it)}
    if not targets:return recorded|set(axial_diagnostics(items,body or a,native))
    failed={it['feature_id'] for it in targets}
    if a.get('units')!='mm':return failed|recorded
    errors=REJECT+(AttributeError,)
    try:body=body or Body(a)
    except errors:return failed|recorded
    invalid=recorded|set(axial_diagnostics(items,body,native))
    indexed=[it for it in targets if it['kind']=='indexed_stepped_bore']
    if not indexed:return invalid
    from xc_nx_bore_groups import recognize
    try:ports={frozenset(ts):d for ts,kind,d in recognize(body,native) if kind=='indexed_stepped_bore'}
    except errors:ports={}
    for it in indexed:
        try:
            port=ports[frozenset(it['face_tags'])]
            axis=next((key for key,v in AXES.items() if _vector(port['access_axis'],v)),None)
            if (_tags(it['face_tags']) and _same_port(it['descriptor'],port)
                    and (axis is None or _active(native,axis))):continue
        except errors:pass
        invalid.add(it['feature_id'])
    return invalid


def _depth_modes(ss,ranges,holes):
    """Each interpretation has to span the complete group of segments."""
    individual=cumulative=True
    total=0.
    for seg,(lo,hi) in zip(ss,ranges):
        total+=seg['depth']
        if not math.isfinite(total) or lo>hi:return False,False
        if hi>holes.DEPTH_ENABLE_MM:
            individual &= not holes._outside(seg['depth'],lo,hi)
            cumulative &= not holes._outside(total,lo,hi)
    return individual,cumulative


def _range(values):
    return isinstance(values,(list,tuple)) and len(values)==2 and all(_number(x) for x in values) and values[0]<=values[1]


def segment_block(ss,rules,holes):
    """Evaluate the same literal V4 ranges for coverage and the preview."""
    if not ss or len(ss)!=len(rules):return
    checks=[];total=0.;generic=True
    for seg,rule in zip(ss,rules):
        if any(not _number(seg.get(k)) or seg[k]<=0 for k in ('depth','diameter')):return
        if not _range(rule.get('diameter_range')) or not _range(rule.get('depth_range')):return
        total+=seg['depth']
        lo,hi=rule['diameter_range']
        if not math.isfinite(total) or hi<=.01 or holes._outside(seg['diameter'],lo,hi):return
        if (not _number(rule.get('color')) or 0<rule['color']<217
                or rule.get('attribute_title')!='' or rule.get('attribute_value')!=''):generic=False
        checks.append(dict(line=rule.get('line'),diameter_mm=seg['diameter'],depth_mm=seg['depth'],
                           cumulative_mm=total,range_mm=list(rule['depth_range'])))
    modes=_depth_modes(ss,[c['range_mm'] for c in checks],holes)
    return checks,any(modes),all(modes) and generic


def three_stage_candidates(ss,table,holes):
    if table.get('version')!=4:return
    for block in table['blocks']:
        if block['family']!=13 or len(block['segments'])!=3:continue
        result=segment_block(ss,block['segments'],holes)
        if not result:continue
        checks,possible,robust=result
        if possible and all(type(c['line']) is int and c['line']>0 for c in checks):
            yield block,checks,robust


def _current_preview(item,table,tm):
    """A preview generated from an old block cannot override current table diagnostics."""
    candidates=list(three_stage_candidates(item['descriptor']['axial_segments'],table,tm.holes))
    if len(candidates)!=1:return False
    b,checks,robust=candidates[0]
    if (not robust or item['block_line']!=b['source']['line'] or item['block']!=b['name']
            or item['segment_filters']!=checks):return False
    rows=[tm._row(r) for r in table['rows'] if r['block_id']==b['id']]
    return len(rows)==len(item['rows']) and all(
        all(saved.get(k)==v for k,v in row.items()) for saved,row in zip(item['rows'],rows))


def _preview_consistent(item,ss):
    """Replay the stored dimensional evidence without reopening a user CSV."""
    import xc_hole_matching as holes
    if item.get('threads') or item.get('execution_ready') is not False:return False
    options=item['dimension_options']
    if not options:return False
    for option in options:
        checks=option['filters']
        if len(checks)!=len(ss) or type(option['depth_and_selectors_resolved']) is not bool:return False
        total=0.
        for s,c in zip(ss,checks):
            total+=s['depth']
            if (not _matches(c['diameter_mm'],s['diameter']) or not _matches(c['depth_mm'],s['depth'])
                    or not _matches(c['cumulative_mm'],total) or not _range(c['range_mm'])):return False
        modes=_depth_modes(ss,[c['range_mm'] for c in checks],holes)
        if not any(modes) or option['depth_and_selectors_resolved'] and not all(modes):return False
    if item.get('status')!='dimension_candidate':
        return item.get('status') in ('unknown','unsupported') and not item.get('rows') and not item.get('segment_filters')
    if (len(options)!=1 or not options[0]['depth_and_selectors_resolved']
            or item['segment_filters']!=options[0]['filters'] or not item['rows']
            or item['block']!=options[0]['name'] or item['block_line']!=options[0]['line']
            or item['descriptor']['family']!=13):return False
    for row in item['rows']:
        segment=row['hole_segment']
        if segment=='0':
            if row.get('segment_face_tag') is not None:return False
        elif (segment not in ('1','2','3') or type(row.get('segment_face_tag')) is not int
              or row['segment_face_tag']!=ss[int(segment)-1]['face_tag']):return False
    return True


def clear_three_stage_preview(item):
    """Withdraw only derived three-stage options, never the raw observations."""
    if 'dimension_options' not in item:return
    item.pop('dimension_options')
    item.pop('segment_filters',None)
    item.pop('thread_coverage',None)
    derived=('THREE_STAGE_SOURCE_EXECUTION_PENDING','AXIAL_BODY_PENDING','MULTIPLE_BLOCKS_OR_AMBIGUOUS_DEPTH')
    errors=[e for e in item.get('errors',[]) if e not in derived]
    if item.get('kind')=='stepped_through_bore':errors.append('THREE_STAGE_SOURCE_EXECUTION_PENDING')
    item.update(status='unknown',block=None,block_line=None,rows=[],execution_ready=False,
                errors=errors)
    if isinstance(item.get('descriptor'),dict):item['descriptor']['family']=None


def hold_axial_preview(item,reason):
    """Keep evidence and diagnostics. Never carry a rejected source row into a new preview."""
    clear_three_stage_preview(item)
    errors=[e for e in item.get('errors',[]) if e not in ('AXIAL_BODY_PENDING','THREE_STAGE_SOURCE_EXECUTION_PENDING')]
    if reason not in errors:errors.append(reason)
    item.pop('segment_filters',None)
    item.update(status='unsupported',rows=[],block=None,block_line=None,execution_ready=False,errors=errors)


# Ephemeral, review-only measurements. No new feature, planner input or saved
# geometry claim. Edge order is entry, two shoulder pairs, exit.
_EccentricLink=namedtuple('_EccentricLink',
    'part_tag body_tag walls shoulders edges centers_xy radii levels offsets gaps')


def _eccentric_stack(body,item,owners,exclusions,claimed):
    """Trace up from a blocked terminal cylinder. Never join nearby boxes."""
    from xc_multiview import _edge, _support
    from xc_nx_bore_groups import check, ring
    end,=item['face_tags']
    (index,source),=owners[end]
    check(item['feature_id']=='H_%03d'%index and source.get('executable') is False
          and source.get('classification')=='analytic_candidate'
          and not _axial_problem(body,item,None,owners[end]))
    bottom,=source['exit_face_tags']
    entry,=source['entry_face_tags']
    path=[bottom,end]
    # Each wall or internal horizontal shoulder must have exactly two
    # reciprocal neighbours. A split, a side opening or a branch stays held.
    for _ in range(5):
        prior,current=path[-2:]
        adj=body.adj[current]
        check(len(adj)==2 and prior in adj.values())
        following,=set(adj.values())-{prior}
        path.append(following)
    check(_tags(path) and not body.invalid.intersection(path) and path[2]==entry)
    planes=tuple(path[::-2])
    walls=tuple(path[-2::-2])
    shoulders=planes[1:-1]
    check(all(not owners[t] and not claimed[t] for t in walls[:2])
          and claimed[end]==1 and not exclusions[end] and not any(claimed[t] for t in shoulders))
    for wall,shoulder in zip(walls,shoulders):
        record,=exclusions[wall]
        check(record['code']=='BLIND_FLOOR_INNER_BOUNDARY' and record['bottom_face_tag']==shoulder)
    levels=tuple(body.faces[t]['point'][2] for t in planes)
    check(all(_number(z) for z in levels) and all(z-w>EPS for z,w in zip(levels,levels[1:])))
    for i,t in enumerate(planes):
        _support(body,t,[0,0,-1 if i==3 else 1],[0,0,levels[i]])
    centers=[];radii=[];edges=[]
    for i,t in enumerate(walls):
        f=body.faces[t];r=f['radius'];p=f['point'];uv=f['uv_bounds']
        check(f['uf_type']==16 and f['sense']==-1 and _number(r) and r>EPS
              and len(p)==3 and all(_number(x) for x in p)
              and any(_vector(f['direction'],[0,0,v]) for v in (-1,1))
              and len(uv)==4 and all(_number(v) for v in uv) and near(uv[1]-uv[0],math.tau)
              and _vector(f['bounds'][2::3],[levels[i+1],levels[i]]))
        xy=tuple(p[:2])
        centers.append(xy);radii.append(r)
        for j in (i,i+1):
            edge=_edge(body,t,planes[j])
            arc=edge['arc_geometry']
            check(edge['circular'] is True and edge['linear'] is False and not edge.get('arc_geometry_error')
                  and _tags(edge['face_tags']) and _number(arc['radius']) and _number(arc['sweep_radians'])
                  and any(_vector(arc['axis'],[0,0,v]) for v in (-1,1))
                  and all(len(v)==3 and all(_number(x) for x in v) for v in [arc['center'],*edge['vertices']]))
            ring(edge,[0,0,1],[*xy,levels[j]],r)
            edges.append(edge['tag'])
    # The outer two bores share an axis. At both internal planes the inner
    # circle must be strictly contained, excluding tangency or intersection.
    offsets=tuple(math.dist(p,q) for p,q in zip(centers,centers[1:]))
    gaps=tuple(r-s-d for r,s,d in zip(radii,radii[1:],offsets))
    check(_tags(edges) and _vector(centers[0],centers[-1]) and min(offsets)>EPS and min(gaps)>EPS)
    return _EccentricLink(body.a['part_tag'],body.a['body_tag'],walls,shoulders,tuple(edges),
                           tuple(centers),tuple(radii),levels,offsets,gaps)


def _offset_observations(link,key,observations,regions):
    """Verify the two pockets and the overlapping interrupted-hole report.

    Its depth spans the stack. It is not a straight cylinder of that depth.
    """
    from xc_nx_bore_groups import check
    walls=link.walls
    required=[((w,s),'STEP1POCKET','unassigned',i,i+1) for i,(w,s) in enumerate(zip(walls,link.shoulders))]
    required.append(((walls[0],walls[-1]),'HOLE_ROUND_INTERRUPTED_STRAIGHT','conflict',0,3))
    tags=set(walls+link.shoulders)
    active={i for t in tags for i in observations[t]}
    check(len(active)==len(required))
    for pair,kind,state,start,stop in required:
        (group,obs),=[value for value in observations[pair[0]].values()
                      if set(value[0]['face_tags'])==set(pair)]
        check(_tags(group['face_tags']) and obs['type']==kind and group['link']==state
              and group['overlaps']==([key] if state=='conflict' else [])
              and obs['parameters']['errors']==[])
        v=obs['parameters']['values']
        check(_vector([v[k+'_ORIENTATION_D'] for k in 'XYZ'],[0,0,-1])
              and _vector([v[k+'_POSITION'] for k in 'XYZ'],[*link.centers_xy[start],link.levels[start]])
              and _matches(v['DEPTH'],link.levels[start]-link.levels[stop]))
        if state=='conflict':
            check(_matches(v['DIAMETER'],2*link.radii[-1]))
        else:
            check(_matches(v['DEPTH_1'],v['DEPTH']) and _matches(v['DIAMETER_1'],2*link.radii[start]))
        region,=regions[frozenset(pair)]
        check(_tags(region['face_tags']) and region['link']==state and region['feature_ids']==[]
              and kind in region['types'] and region['native_values']==v)


def eccentric_links(body,items,native,invalid):
    """Additional explanation of unresolved segments. Never clear a rejection."""
    from xc_multiview import REJECT
    candidates=[it for it in items if it['feature_id'] in invalid and it.get('role')=='hole'
                and it['kind']=='through_bore' and it.get('errors')==['AXIAL_SEGMENT_CONFLICT']
                and it.get('status')=='unsupported' and it.get('rows')==[] and it.get('execution_ready') is False]
    if not candidates:return {}
    errors=REJECT+(AttributeError,)
    owners=defaultdict(list);exclusions=defaultdict(list)
    observations=defaultdict(dict);regions=defaultdict(list)
    try:
        order=body.a['source_body_face_order']
        solid,=[b for b in body.a['bodies'] if b['tag']==body.a['body_tag']]
        if (not _tags([body.a['part_tag'],body.a['body_tag']]) or solid['solid'] is not True
                or solid['blanked'] is not False or solid.get('layer_hidden')
                or order['api']!='UF_MODL_ask_body_faces' or order['body_tag']!=body.a['body_tag']
                or order['part_tag']!=body.a['part_tag'] or not _tags(order['face_tags'])
                or set(order['face_tags'])!=body.faces.keys()):return {}
        mode,=[m for m in native['modes'] if m['mode']=='Parametric']
        if (native['status']!='ok' or not _vector(native['direction'],[0,0,1])
                or native['restored'] is not True or mode['status']!='ok'
                or not {'STEP1POCKET','HOLE_ROUND_INTERRUPTED_STRAIGHT','STEP3HOLE'}<=set(mode['requested'])):
            return {}
        # Body checks the two reported owners. A third face pointing at
        # their rim can be marked invalid without either owner being marked.
        disputed={tag for t in body.invalid if t in body.faces for tag in body.faces[t]['edge_tags']}
        claimed=Counter(t for it in items if it['role']=='hole' for t in it['face_tags'])
        for i,h in enumerate(body.a['holes'],1):
            for tag in h['face_tags']:owners[tag].append((i,h))
        for e in body.a['excluded_cylinders']:exclusions[e['face_tag']].append(e)
        for i,g in enumerate(native['features']):
            for j,o in enumerate(g['observations']):
                if o['mode']=='Parametric':
                    for t in g['face_tags']:observations[t][i,j]=(g,o)
        for region in native['regions']:
            if region['axis']=='+Z':regions[frozenset(region['face_tags'])].append(region)
    except errors:return {}
    links={}
    for item in candidates:
        try:
            link=_eccentric_stack(body,item,owners,exclusions,claimed)
            if disputed.intersection(link.edges):continue
            key=item['feature_id']
            _offset_observations(link,key,observations,regions)
            links[key]=link
        except errors:continue
    return links


_OffsetRegion=namedtuple('_OffsetRegion','detail duplicate note')


def _repeat_view(native,tags,view_groups,raw,conflicts):
    """A second sighting consumes no new faces. It supplies no access axis."""
    from xc_multiview import _active,REJECT
    try:
        if not _active(native,'-Z') or ('-Z',tags) in conflicts:return False
        opposite=native['other_directions']['-Z']
        front,=view_groups['+Z',tags]
        reverse,=view_groups['-Z',tags]
        if (front.get('also_axes')!=['-Z'] or reverse['link']!='other_setup' or reverse['feature_ids']
                or reverse['initial_link']!='other_setup' or reverse['sources']!=front['sources']
                or not _vector(reverse['bounds_mm'],front['bounds_mm'])
                or not _tags(reverse['face_tags']) or reverse['types']!=['SIMPLE_HOLE']
                or reverse.get('native_values')):return False
        # The reverse view has no independent dimensional claim. Require the
        # same reciprocal face pair and both original nonparametric queries.
        for axis,scan in (('+Z',native),('-Z',opposite)):
            group,=raw[axis,tags]
            if not _tags(group['face_tags']):return False
            incidental=[o for o in group['observations'] if axis=='-Z' or o['mode']!='Parametric']
            if any(o.get('parameters') for o in incidental):return False
            modes={m['mode'] for m in scan['modes'] if m['status']=='ok' and 'SIMPLE_HOLE' in m['requested']}
            seen=sorted((o['mode'],o['type']) for o in incidental)
            if not {'Legacy','Generic'}<=modes or seen!=[('Generic','SIMPLE_HOLE'),('Legacy','SIMPLE_HOLE')]:
                return False
        return True
    except REJECT+(AttributeError,):return False


def _face_membership(inv):
    membership=defaultdict(list)
    for name in ('instance_faces','planar_only','other_direction_only','reference_faces',
                 'unexplained','transition_only'):
        # Numeric dictionary keys compare equal for 17 and 17.0. A
        # malformed ID must not supply or silently shadow a real face.
        for t in inv.get(name,[]):membership[t].append(name if type(t) is int and t>0 else None)
    return membership


def offset_regions(items,native,links):
    """Project measured wall/shoulder pairs onto unique existing plane owners.

    These are review regions only. The original NX observations, face inventory
    and template face selections remain untouched. A conflict is never a third
    owner and a shoulder with an inner opening is not a blind-hole bottom.
    """
    if not links:return {}
    from xc_multiview import conflicting_views,REJECT
    errors=REJECT+(AttributeError,)
    owners=defaultdict(list);views=defaultdict(list);raw=defaultdict(list)
    forward=defaultdict(set);other_views=Counter();front_raw=Counter();other_raw=Counter()
    try:
        inv=native['face_inventory']
        membership=_face_membership(inv)
        supplements=Counter(inv['supplement_ids'])
        for item in items:
            for tag in item['face_tags']:owners[tag].append(item)
        for group in native['regions']:
            faces=frozenset(group['face_tags'])
            views[group['axis'],faces].append(group)
            if group['axis']=='+Z':
                for tag in faces:forward[tag].add(faces)
            else:other_views.update(faces)
        for axis,scan in (('+Z',native),*native.get('other_directions',{}).items()):
            for g in scan.get('features',[]):
                raw[axis,frozenset(g['face_tags'])].append(g)
                if any(o['mode']!='Identify' for o in g['observations']):
                    (front_raw if axis=='+Z' else other_raw).update(g['face_tags'])
        # Supplemental queries can carry competing claims even when the
        # region summary retained just one sighting of a particular pair.
        for scan in (*native.get('additional_queries',[]),*native.get('inclined_queries',[])):
            counts=front_raw if scan.get('axis')=='+Z' else other_raw
            for g in scan.get('features',[]):counts.update(g['face_tags'])
        conflicts=conflicting_views(native)
    except errors:return {}
    result={}
    for link in links.values():
        for i,shoulder in enumerate(link.shoulders):
            try:
                wall=link.walls[i];pair=frozenset((wall,shoulder))
                item,=owners[shoulder]
                key=item['feature_id'];d=item['descriptor']
                if (owners[wall] or membership[wall]!=['other_direction_only']
                        or membership[shoulder]!=['planar_only'] or supplements[key]!=1
                        or item['role']!='frame' or item['kind']!='planar_region'
                        or not _tags(item['face_tags']) or not _tags(d['seed_face_tags'])
                        or item['face_tags']!=[shoulder] or d['seed_face_tags']!=[shoulder]
                        or d['native_basis']!='planar_faces' or d['side_face_tags']!=[]
                        or not _matches(d['level_z_mm'],link.levels[i+1])
                        or item['status']!='unsupported' or item['rows']!=[]
                        or item['execution_ready'] is not False or item.get('threads')):continue
                group,=views['+Z',pair]
                expected={pair}
                if i==0:expected.add(frozenset((wall,link.walls[-1])))
                x,y=link.centers_xy[i];r=link.radii[i];top,z=link.levels[i:i+2]
                if (('+Z',pair) in conflicts or group['link']!='unassigned' or group['feature_ids']
                        or forward[wall]!=expected or forward[shoulder]!={pair}
                        or front_raw[wall]!=len(expected) or front_raw[shoulder]!=1
                        or group['initial_link']!='unassigned' or not isinstance(group['sources'],list)
                        or len(group['sources'])!=1 or not isinstance(group['sources'][0],str)
                        or not group['sources'][0].strip() or not _vector(group['bounds_mm'],[x-r,y-r,z,x+r,y+r,top])
                        or len(group['types'])!=len(set(group['types'])) or 'STEP1POCKET' not in group['types']
                        or set(group['types'])-{'STEP1POCKET','SIMPLE_HOLE'}):continue
                duplicate=(all(other_views[t]==other_raw[t]==1 for t in pair)
                           and _repeat_view(native,pair,views,raw,conflicts))
                dims=dict(seed_face_tags=[shoulder],side_face_tags=[wall],level_z_mm=z,
                          entry_center_mm=[*link.centers_xy[i],top],depth_mm=top-z,
                          diameter_mm=2*link.radii[i],inner_diameter_mm=2*link.radii[i+1])
                detail=dict(feature_id=key,entity='region',label='偏心孔壁与环形台肩',
                            basis='同一实体的完整圆边、壁面轴心与台肩截面，正向参数化观察一致',
                            face_tags=sorted(pair),dimensions=dims)
                note=('壁面 %d 与台肩 %d 属于同一段，深 %g mm，偏心量 %g mm，内外圆最小间距 %g mm。'
                      '台肩有内环，不能作为盲孔底。')%(wall,shoulder,top-z,link.offsets[i],link.gaps[i])
                note+=('反向记录为同一面组。' if duplicate else '反向面组归属待核。')
                result[key]=_OffsetRegion(detail,duplicate,note)
            except errors:continue
    return result


def offset_candidate(item,row):
    return (item.get('kind')=='planar_region' and row.get('entity')=='region'
            and row.get('nx_types')==['STEP1POCKET'] and row.get('reason')=='review')


_WallSpan=namedtuple('_WallSpan','tag top bottom diameter offset margin reported same_cylinder')
_Interruption=namedtuple('_Interruption','spans depth matching_depth shared terminal_unique corroborated')


def _terminal_measurement(link,region,probes):
    """Compare the single-face supplemental observation only to the last wall."""
    from xc_multiview import REJECT
    try:
        (scan,g),=probes
        q=scan['query']
        obs,=g['observations']
        params=obs['parameters'];v=params['values']
        x,y=link.centers_xy[-1];r=link.radii[-1];top,base=link.levels[-2:]
        return (scan['status']=='ok' and scan['restored'] is True and scan['axis']=='+Z'
                and q['status']=='ok' and q['mode']==obs['mode']=='Parametric'
                and type(q['found']) is int and q['found']>=len(scan['features'])
                and isinstance(q['requested'],list) and q['requested'].count(obs['type'])==1
                and isinstance(region['types'],list) and region['types'].count(obs['type'])==1
                and isinstance(region['sources'],list) and region['sources'].count(scan['group'])==1
                and isinstance(scan['group'],str) and bool(scan['group'].strip()) and g['coincident'] is True
                and _tags(g['face_tags']) and g['face_tags']==[link.walls[-1]]
                and params['errors']==[] and v==region['native_values']
                and _vector(region['bounds_mm'],[x-r,y-r,base,x+r,y+r,top])
                and _vector([v[k+'_POSITION'] for k in 'XYZ'],[x,y,top])
                and _vector([v[k+'_ORIENTATION_D'] for k in 'XYZ'],[0,0,-1])
                and _matches(v['DIAMETER'],2*r) and _matches(v['DEPTH'],top-base))
    except REJECT+(AttributeError,):return False


def interrupted_profiles(body,items,native,links,sections):
    """Account for the axial span of a verified conflict, never clear it.

    A smaller disk may lie fully inside a larger opening. Only a matching
    measured cylinder in the reported face set supports actual wall depth.
    """
    if not links:return {}
    from xc_multiview import REJECT
    errors=REJECT+(AttributeError,)
    regions=defaultdict(list);raw=defaultdict(list);probes=defaultdict(list)
    claimed=Counter();sources=Counter()
    try:
        for h in body.a['holes']:
            sources.update(set(h['face_tags']) | {s['face_tag'] for s in h.get('segments',[])})
        for it in items:
            d=it.get('descriptor') or {}
            claimed.update(set(it['face_tags']) | set(d.get('seed_face_tags',[]))
                           | set(d.get('side_face_tags',[])) | {s['face_tag'] for s in d.get('axial_segments',[])})
        membership=_face_membership(native['face_inventory'])
        for g in native['regions']:
            if g['axis']=='+Z':
                for t in g['face_tags']:regions[t].append(g)
            elif g['feature_ids']:claimed.update(g['face_tags'])
        for g in native['features']:
            if any(o['mode']!='Identify' for o in g['observations']):
                for t in g['face_tags']:raw[t].append(g)
        for scan in native.get('additional_queries',[]):
            if scan.get('axis')=='+Z':
                for g in scan['features']:
                    for t in g['face_tags']:probes[t].append((scan,g))
        paired={frozenset(r.detail['face_tags']) for r in sections.values()}
    except errors:return {}
    result={}
    for key,link in links.items():
        try:
            end=link.walls[-1]
            cross,=[g for g in regions[end] if set(g['face_tags'])=={link.walls[0],end}]
            if (cross['initial_link']!='conflict' or cross['link']!='conflict'
                    or cross['feature_ids'] or not _tags(cross['face_tags'])):continue
            # Strict containment was already established at each shoulder.
            # The full axial envelope therefore spans the first disk, not
            # the diameter of the terminal cylinder.
            x,y=link.centers_xy[0];r=link.radii[0]
            if not _vector(cross['bounds_mm'],[x-r,y-r,link.levels[-1],x+r,y+r,link.levels[0]]):continue
            if any(not _vector(body.faces[t]['bounds'],[x-r,y-r,link.levels[i+1],x+r,y+r,link.levels[i]])
                   for i,(t,(x,y),r) in enumerate(zip(link.walls,link.centers_xy,link.radii))):continue
            v=cross['native_values'];radius=v['DIAMETER']/2
            axis=(v['X_POSITION'],v['Y_POSITION'])
            spans=[]
            for i,t in enumerate(link.walls):
                top,base=link.levels[i:i+2];r=link.radii[i]
                distance=math.dist(link.centers_xy[i],axis)
                spans.append(_WallSpan(t,top,base,2*r,distance,r-radius-distance,
                                       t in cross['face_tags'],distance<=EPS and near(2*r,2*radius)))
            supported=sum(s.top-s.bottom for s in spans if s.reported and s.same_cylinder)
            shared=frozenset((link.walls[0],link.shoulders[0])) in paired
            # A cross-wall observation and a single exact observation are
            # expected. Neither additional owners nor segment-only claims
            # can establish a unique terminal selection.
            exact=[g for g in regions[end] if g['face_tags']==[end]]
            primary=[g for g in raw[end] if g['face_tags']==[end]]
            unique=(claimed[end]==sources[end]==1 and membership[end]==['instance_faces']
                    and len(regions[end])==len(raw[end])==2 and len(exact)==len(primary)==1
                    and _tags(exact[0]['face_tags']) and _tags(primary[0]['face_tags'])
                    and exact[0].get('initial_link')==exact[0].get('link')==primary[0].get('link')=='exact'
                    and exact[0].get('feature_ids')==primary[0].get('overlaps')==[key]
                    and primary[0].get('feature_id')==key)
            measured=len(exact)==1 and _terminal_measurement(link,exact[0],probes[end])
            result[key]=_Interruption(tuple(spans),v['DEPTH'],supported,shared,unique,measured)
        except errors:continue
    return result


def eccentric_shifts(centers):
    """Signed part-XY changes across two verified shoulders, not work offsets."""
    first,middle,end=centers
    if any(len(p)!=2 or not all(_number(x) for x in p) for p in (first,middle,end)):
        raise ValueError('Invalid section centre')
    return tuple(sub(middle,first)),tuple(sub(end,middle))


def _segment_review(link=None,profile=None):
    note='孔段、端面、台肩或当前面号不一致，需复核整组'
    if link is not None:
        note=('孔壁 %s 通过台肩 %s 相连，两处偏心量分别为 %.6g、%.6g mm。'
              '打断孔组跨壁面 %d、%d，报告 D%g 深 %g mm，末段实测深 %g mm。'
              '分段冲突，末段不可单独钻孔，需复核整组。')%(
                  '、'.join(map(str,link.walls)),'、'.join(map(str,link.shoulders)),*link.offsets,
                  link.walls[0],link.walls[-1],2*link.radii[-1],link.levels[0]-link.levels[-1],
                  link.levels[-2]-link.levels[-1])
        shifts=eccentric_shifts(link.centers_xy)
        note+=('工件坐标中，上段至中段孔心偏移 XY (%+.6g, %+.6g) mm，'
               '中段至末段 (%+.6g, %+.6g) mm。外入口 Z=%.6g，末段起点 Z=%.6g mm。')%(
                   *shifts[0],*shifts[1],link.levels[0],link.levels[-2])
        if profile is not None:
            note+='实测分段 '+'、'.join('D%g×%g'%(s.diameter,s.top-s.bottom) for s in profile.spans)+' mm。'
            note+=('上段共享同一台肩面组，' if profile.shared else '上段共享归属待核，')
            if not profile.spans[1].reported:note+='中段未列入打断孔面集，'
            note+='组内同轴同径壁长 %g mm。'%profile.matching_depth
            note+=('候选中末段唯一。' if profile.terminal_unique else '末段归属待核。')
            note+=('补查尺寸仅与末段吻合。' if profile.corroborated else '末段补查缺失或不一致。')
    return dict(entity=None,reason='review',note=note,
                nx_types=[],segment_checks=None,port_candidate=None)


def _hole_checks(item,table,tm):
    # Diagnostics only. Do not split a multi-stage bore into independently
    # machinable holes, or assign a through template to a blind shoulder.
    ss=item['descriptor'].get('axial_segments',[])
    blocks=[b for b in table['blocks'] if b['family']==13 and len(b['segments'])==len(ss)]
    eligible=[];depth=[];ambiguous=[]
    for b in blocks:
        line=b['source']['line']
        result=segment_block(ss,b['segments'],tm.holes)
        if not result:continue
        _,possible,robust=result
        eligible.append(line)
        if possible:depth.append(line)
        if possible and not robust:ambiguous.append(line)
    return dict(count_lines=[b['source']['line'] for b in blocks],diameter_lines=eligible,
                possible_depth_lines=depth,conditional_lines=ambiguous)


def _resolution(item,checks,port):
    k=item['kind'];status=item['status']
    if item.get('thread_coverage')=='pilot_only':return 'pilot_only','仅匹配底孔，未覆盖螺纹'
    if item.get('thread_coverage')=='no_symbolic_thread':return 'unverified_thread','攻丝行缺少对应的螺纹标注'
    if status=='dimension_candidate':return 'dimension_candidate','已找到原表尺寸候选，需确认工艺和边界'
    if status in ('selected','matched'):return status,'已选原表' if status=='selected' else '已有原表记录，执行另行验证'
    if k=='reverse_stepped_bore':return 'reverse_setup','反面台肩，需分装夹确认孔段顺序'
    if k=='radial_blind_bore':return 'radial_setup','侧孔，需按实际入口方向选装夹'
    if checks is not None:
        if not checks['count_lines']:return 'segment_count','所选孔表没有相同段数的多段配置'
        if k=='stepped_blind_bore':return 'blind_shoulder','多段盲孔需确认底面，不能套用贯穿沉头工艺'
        if not checks['diameter_lines']:return 'segment_diameter','段数相符，原表孔径范围不符'
        if not checks['possible_depth_lines']:return 'segment_depth','分段深度和累计深度均未完整通过'
        if item.get('threads'):return 'thread_chain','有螺纹标注，需核对整组螺纹工序'
        if checks['conditional_lines']:return 'conditional','需核实累计深度、颜色或属性条件'
        return 'segment_review','需核实原表孔段顺序和工序对应关系'
    if port and port['rows']:return 'port_candidate','开口通槽有原表尺寸候选，需确认开口边界与选表条件'
    if status in ('fallback_required','no_match'):return 'no_match','所选表未命中，未自动套用默认工艺'
    if status in ('unknown','ambiguous'):return 'conditional','需确认原表条件或几何参数'
    if k in ('through_notch','side_through_notch','corner_through_notch','through_open_slot','open_notch','open_slot_region'):
        return 'opening','需区分开放边、贯穿及残缺圆弧，未套用封闭工艺'
    if k in ('round_boss','boss_or_top_plane'):return 'boss','需核实凸台外周边界与保护面'
    if k in ('annular_groove','internal_radial_groove'):return 'groove','需专用槽工艺和加工方向，已排除钻孔'
    if k in ('tapered_through_bore','tapered_blind_bore'):return 'taper','需锥孔角度及双直径条件'
    if k in ('through_profile','closed_profile_pocket'):return 'profile','异形轮廓，需核实内角和最小通道'
    if k=='channel_end_wall':return 'end_wall','需随所属曲面通道核对端壁'
    if k in ('curved_through_slot','curved_blind_slot'):return 'curved','需核实弧形轨迹，未套用直槽'
    if k=='step_region':return 'step_protection','需核实台阶保护边界'
    if 'slot' in k or 'channel' in k:return 'section','需专用槽截面、刀具和入口方向'
    return 'review','尚无适用的已验证工艺'


def _view_types(body,items,native,invalid=None):
    """Index supplemental observations without assigning an operation or a setup."""
    from xc_multiview import AXES, _active, conflicting_views, inclined_axis
    if invalid is None:invalid=segment_issues(body.a,items,native,body)
    owners=defaultdict(list)
    result=defaultdict(set)
    for item in items:
        tags=frozenset(item['face_tags'])
        if tags:owners[tags].append(item)

    def record(axis,values,types,keys):
        tags=frozenset(values)
        if (not tags or any(type(t) is not int or t<=0 for t in tags)
                or len(owners.get(tags,()))!=1 or len(tags)!=len(values) or
                not tags<=body.faces.keys() or tags&body.invalid):return
        item,=owners[tags]
        key=item['feature_id']
        if key in invalid:return
        d=item.get('descriptor',{})
        if len(item['face_tags'])!=len(tags):return
        if keys and keys!=[key]:return
        # A shared wall, a view of an exit or a close bounding box does
        # not establish a link. Only use axes already qualified on this item.
        axes=d.get('observed_axes') or [d.get('access_axis')]
        if any(isinstance(v,(list,tuple)) and all(type(x) in (int,float) for x in v)
               and same(axis,v) for v in axes):
            result[key].update(types)

    if native.get('status')!='ok' or native.get('restored') is not True:return result
    conflicts=conflicting_views(native)
    for g in native['regions']:
        view=g['axis']
        if (view=='+Z' or g.get('link')=='conflict' or not _active(native,view)
                or (view,frozenset(g['face_tags'])) in conflicts):continue
        record(AXES[view],g['face_tags'],g['types'],g.get('feature_ids',[]))
    for scan in native.get('inclined_queries',[]):
        axis=inclined_axis(scan)
        if not axis or scan.get('status')!='ok' or scan.get('restored') is not True:continue
        for g in scan.get('features',[]):
            if (axis,frozenset(g['face_tags'])) in conflicts:continue
            types={o['type'] for o in g['observations'] if o['mode']=='Parametric'
                   and (o.get('parameters') or {}).get('errors')==[]}
            record(axis,g['face_tags'],types,[])
    return result


def build(a,items,native,catalog,ht,tm):
    """Use only the UI-bound catalogs and the active NX snapshot."""
    body=Body(a)
    ports=open_through_candidates(a,items,native,catalog,tm)
    extra=list(transitions(body,items))
    mapped=[];relations=defaultdict(set)
    invalid=segment_issues(a,items,native,body)
    other=_view_types(body,items,native,invalid)
    sections=offset_regions(items,native,eccentric_links(body,items,native,invalid))
    for g in native['regions']:
        if g['axis']=='+Z':
            for key in g['feature_ids']:relations[key].update(g['types'])
    for it in items:
        key=it['feature_id'];k=it['kind'];tags=it['face_tags']
        if key in invalid:
            mapped.append(dict(_segment_review(),feature_id=key,
                               thread_faces=[t['face_tag'] for t in it.get('threads',[]) if t['face_tag'] in tags]))
            continue
        d=it.get('descriptor',{})
        stages=d.get('axial_segments',[])
        checks=_hole_checks(it,ht,tm) if len(stages)>1 else None
        code,note=_resolution(it,checks,ports.get(key))
        if (len(stages)==3 and it['status']=='dimension_candidate'
                and not _current_preview(it,ht,tm)):
            code,note='review','三段孔候选与当前孔表的尺寸条件或工序行不一致，需重新核对'
        entity=_entity(it)
        threads=[t['face_tag'] for t in it.get('threads',[]) if t['face_tag'] in tags]
        if entity=='boss' and 'BOSS_ROUND_STRAIGHT_THREAD' in relations[key]:
            # External thread evidence belongs to the pointed-to cylinder,
            # not to the enclosing floor, and must never acquire a pilot hole.
            side=set(d.get('side_face_tags',()))&set(tags)
            candidates=[t['face_tag'] for t in native.get('threads',[]) if t.get('face_tag') in side
                        and axial(body.faces[t['face_tag']]) and body.faces[t['face_tag']]['sense']==1]
            if len(candidates)==1:
                threads=candidates
                code,note='external_thread','外螺纹凸台，需单独核实外螺纹工艺'
        if threads and code not in ('pilot_only','thread_chain','matched','external_thread'):note+='，另需核对螺纹'
        if code=='matched' and threads:code,note='thread_review','有螺纹工序，螺距、深度与旋向需单独核实'
        types=sorted(relations[key] | other[key])
        if key in sections and not types and not threads:
            entity,code,note,types='region','review',sections[key].note,['STEP1POCKET']
        mapped.append(dict(feature_id=key,entity=entity,reason=code,note=note,
                         nx_types=types,thread_faces=sorted(set(threads)),
                         segment_checks=checks,port_candidate=ports.get(key)))
    # Keep parent ownership unchanged. Only previously unexplained faces move
    # to the supplemental partition. Children never create duplicate operations.
    inventory=native['face_inventory']
    prior=set(inventory.get('transition_only',()))|set(inventory['unexplained'])
    explained=prior&{v['face_tag'] for v in extra}
    inventory.update(transition_only=sorted(explained),unexplained=sorted(prior-explained))
    planes=[tag for tag,f in sorted(body.faces.items()) if tag not in body.invalid and f['uf_type']==22
            and near(f['normal'][2],1.) and near(f['bounds'][2],a['bounds'][5])]
    return dict(top_planar_faces=planes,schema='xc.feature_coverage.v1',scope='NX_session',classification='STEP-NC_ARM_candidate',
                conformity_verified=False,execution_ready=False,items=mapped,transitions=extra)
