"""Read-only NX evidence and candidate STEP-NC concepts. No CAM operations.

NX tags are scoped to the current part/body snapshot. This is a cross-reference,
not an EXPRESS writer, acceptance certificate or new manufacturing IR.
"""
import math
from collections import defaultdict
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


def _hole_checks(item,table,tm):
    # Diagnostics only. Do not split a multi-stage bore into independently
    # machinable holes, or assign a through template to a blind shoulder.
    ss=item['descriptor'].get('axial_segments',[])
    blocks=[b for b in table['blocks'] if b['family']==13 and len(b['segments'])==len(ss)]
    eligible=[];depth=[];ambiguous=[]
    for b in blocks:
        line=b['source']['line']
        robust=True;possible=True;total=0.
        for seg,rule in zip(ss,b['segments']):
            total+=seg['depth']
            l,u=rule['diameter_range']
            if l>u or u<=.01 or tm.holes._outside(seg['diameter'],l,u):break
            l,u=rule['depth_range']
            if u>tm.holes.DEPTH_ENABLE_MM and l<=u:
                within=[not tm.holes._outside(x,l,u) for x in (seg['depth'],total)]
                possible=possible and any(within)
                robust=robust and all(within)
            if 0<rule['color']<217 or rule['attribute_title'] or rule['attribute_value']:robust=False
        else:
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


def build(a,items,native,catalog,ht,tm):
    """Use only the UI-bound catalogs and the active NX snapshot."""
    body=Body(a)
    ports=open_through_candidates(a,items,native,catalog,tm)
    extra=list(transitions(body,items))
    mapped=[];relations=defaultdict(set)
    for g in native['regions']:
        if g['axis']=='+Z':
            for key in g['feature_ids']:relations[key].update(g['types'])
    for it in items:
        key=it['feature_id'];k=it['kind'];tags=it['face_tags']
        d=it.get('descriptor',{})
        stages=d.get('axial_segments',[])
        checks=_hole_checks(it,ht,tm) if len(stages)>1 else None
        code,note=_resolution(it,checks,ports.get(key))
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
        mapped.append(dict(feature_id=key,entity=entity,reason=code,note=note,
                         nx_types=sorted(relations[key]),thread_faces=sorted(set(threads)),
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
