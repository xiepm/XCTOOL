"""Resolve NX CAM observations against the same body. Preview evidence only.
A plane or an unmatched selector must never grant an operation or a setup.
"""
import math
from collections import defaultdict
import xc_nx_regions as nr
import xc_nx_bore_groups as directional
from xc_feature_coverage import dot,sub,norm
from xc_nx_regions import near,same,EPS


def _unique(items):
    return items[0] if len(items)==1 else None


def _plane_cap(body,wall,tag,edge):
    """Exact intersection of an axis and an actual planar end of a full cylinder."""
    p=body.faces[tag];v=wall['direction'];r=wall['radius']
    if p['uf_type']!=22 or tag in body.invalid:return
    cos=dot(v,p['normal'])
    if abs(cos)<EPS:return
    dist=dot(sub(p['point'],wall['point']),p['normal'])/cos
    center=[x+y*dist for x,y in zip(wall['point'],v)]
    pts=edge['vertices']
    if len(pts)!=2 or not same(*pts):return
    if abs(dot(sub(pts[0],p['point']),p['normal']))>EPS:return
    gap=sub(pts[0],center)
    if not near(norm(sub(gap,[q*dot(gap,v) for q in v])),r):return
    if near(abs(cos),1.):
        g=edge.get('arc_geometry')
        if not g or not near(abs(g['sweep_radians']),math.tau) or not same(g['center'],center) or not near(g['radius'],r):return
        extension=0.
    else:
        # Full elliptical section. The FBM envelope includes both end
        # excursions and is not the centre-line distance between planes.
        if edge['kind']!='3' or edge['linear'] or edge['circular']:return
        extension=r*math.sqrt(max(0.,1.-cos*cos))/abs(cos)
    return dict(center=center,offset=dist,extension=extension,tag=tag,normal=p['normal'],
                disk=len(p['edge_tags'])==1)


def _axis_evidence(body,wall,group,axis):
    tags=set(group['face_tags']);t=wall['tag']
    if (t not in tags or not body.connected(tags) or wall['sense']!=-1 or wall['radius']<=EPS or
        len(body.adj[t])!=2 or not near(abs(wall['uv_bounds'][1]-wall['uv_bounds'][0]),math.tau)):return
    if not near(norm(axis),1.) or not near(abs(dot(axis,wall['direction'])),1.):return
    caps=[_plane_cap(body,wall,n,body.edges[e]) for e,n in body.adj[t].items()]
    if any(c is None for c in caps):return
    entry,exit=sorted(caps,key=lambda c:dot(c['center'],axis),reverse=True)
    if entry['disk'] or dot(entry['normal'],axis)<=EPS:return
    blind=exit['disk']
    if blind:
        if not same(axis,exit['normal']) or tags!={t,exit['tag']}:return
    elif dot(exit['normal'],axis)>=-EPS or tags!={t}:return
    center_depth=math.dist(entry['center'],exit['center'])
    envelope=center_depth+entry['extension']+exit['extension']
    if center_depth<=entry['extension']+exit['extension']+EPS:return
    kind='STEP1POCKET' if blind else 'STEP1HOLE'
    param=_unique([o['parameters'] for o in group['observations'] if o['type'] in (kind,kind+'_THREAD')
                   and o['mode']=='Parametric' and o.get('parameters')])
    if not param or param.get('errors'):return
    x=param['values'];diameter=2*wall['radius']
    if not near(x.get('DIAMETER_1',-1),diameter) or not near(x.get('DEPTH',-1),envelope):return
    if any(k not in x for k in ('X_POSITION','Y_POSITION','Z_POSITION')):return
    location=[x[k+'_POSITION'] for k in 'XYZ']
    if not same(location,[p+q*entry['extension'] for p,q in zip(entry['center'],axis)]):return
    return dict(seed_face_tags=[t],bottom_face_tags=[exit['tag']] if blind else [],
                access_axis=list(axis),diameter_mm=diameter,depth_mm=center_depth,
                entry_center_mm=entry['center'],end_center_mm=exit['center'],
                entry_face_tag=entry['tag'],exit_face_tag=None if blind else exit['tag'],
                nx_envelope_mm=envelope,native_types=[kind],native_basis='nx_axis_and_end_planes')


def _insert(items,inv,refs,kind,role,tags,d):
    tags=sorted(tags)
    key='GEO_'+'_'.join(map(str,tags))
    item=dict(feature_id=key,role=role,kind=kind,face_tags=tags,descriptor=d,source=refs[role],
              status='unsupported',rows=[],block=None,execution_ready=False)
    items.append(item);inv['supplement_ids'].append(key)
    return item


def _ledge_access(body,opts):
    """Break a tie between *observed* through-hole ends on a stepped wall.

    Keep the common outer plane as the back. A recessed entry and the
    flat back must both meet the underside of the same overhang. Never
    construct a reversed descriptor or infer access from a bounding box.
    """
    if len(opts)!=2 or body.invalid:return
    (tags,a),(other,b)=opts
    n=tuple(a['access_axis'])
    if (tags!=other or len(tags)!=1 or a['bottom_face_tags'] or b['bottom_face_tags']
            or n not in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0))
            or tuple(b['access_axis'])!=tuple(-x for x in n)
            or not near(a['depth_mm'],b['depth_mm']) or not near(a['diameter_mm'],b['diameter_mm'])
            or not all(near(d['nx_envelope_mm'],d['depth_mm']) for d in (a,b))
            or not all(d['entry_face_tag']==v['exit_face_tag'] and same(d['entry_center_mm'],v['end_center_mm'])
                       for d,v in ((a,b),(b,a)))):return
    box=body.a.get('bounds',())
    if len(box)!=6:return
    for d,v in ((a,b),(b,a)):
        front,back=d['entry_face_tag'],d['exit_face_tag']
        axis,rev=d['access_axis'],v['access_axis']
        f=body.faces[front]
        if (not same(f['normal'],axis) or not same(body.faces[back]['normal'],rev)
                or any(t!=back and g['uf_type']==22 and same(g['normal'],rev) for t,g in body.faces.items())):continue
        limit=max(dot(axis,box[k:k+3]) for k in (0,3))
        rear=max(dot(rev,box[k:k+3]) for k in (0,3))
        if (limit-dot(axis,d['entry_center_mm'])<=EPS or not near(rear,dot(rev,d['end_center_mm']))):continue
        underside={t for e,t in body.adj[back].items() if body.edges[e].get('linear') and nr.down(body.faces[t])}
        for e,t in body.adj[front].items():
            if t not in underside or not body.edges[e].get('linear'):continue
            floor=body.faces[t]['bounds']
            if (near(floor[2],f['bounds'][5]) and floor[2]-f['bounds'][2]>EPS
                    and near(max(dot(axis,floor[k:k+3]) for k in (0,3)),limit)):
                return d


def _uncovered_bores(body,report,items,refs):
    scans=list(report['other_directions'].values())+report.get('inclined_queries',[])
    choices=defaultdict(list)
    threaded={t.get('face_tag') for t in report['threads']}
    for scan in scans:
        if scan['status']!='ok' or not scan['restored']:continue
        for group in scan['features']:
            if not any(o['mode']=='Parametric' and o['type'].startswith('STEP1') for o in group['observations']):continue
            cylinders=[body.faces[t] for t in group['face_tags'] if body.faces[t]['uf_type']==16]
            if len(cylinders)!=1:continue
            d=_axis_evidence(body,cylinders[0],group,scan['direction'])
            if any(o['type'].endswith('_THREAD') for o in group['observations']):
                threaded.add(cylinders[0]['tag'])
            if d:choices[cylinders[0]['tag']].append((set(group['face_tags']),d))
    for tag,opts in sorted(choices.items()):
        # A through hole can be seen from both ends. Publish ONE instance
        # and retain the alternate directions without selecting a setup.
        opts.sort(key=lambda pair:tuple(-x for x in reversed(pair[1]['access_axis'])))
        tags,d=opts[0]
        if any(tags!=tt or not near(d['depth_mm'],v['depth_mm']) or not near(d['diameter_mm'],v['diameter_mm'])
               for tt,v in opts):continue
        axes=sorted(set(tuple(e['access_axis']) for _,e in opts))
        if len(axes)==2 and tag not in threaded:
            d=_ledge_access(body,opts) or d
        d['observed_axes']=[list(v) for v in axes]
        owners=[it for it in items if set(it['face_tags'])&tags]
        if any(it['kind'] not in ('unknown_bore','radial_blind_bore') or it['rows'] or
               not set(it['face_tags'])<=tags for it in owners) or len(owners)>1:continue
        axis=d['access_axis'];blind=bool(d['bottom_face_tags'])
        if same(axis,[0.,0.,1.]):continue
        if same(axis,[0.,0.,-1.]):
            if not blind:continue
            kind='back_blind_bore'
        elif max(map(abs,axis))<1.-1e-8:
            kind='inclined_blind_bore' if blind else 'inclined_through_bore'
        else:kind='radial_blind_bore' if blind else 'radial_through_bore'
        if owners:
            it=owners[0]
            if it['kind']=='radial_blind_bore' and kind!='radial_blind_bore':continue
            it.update(kind=kind,face_tags=sorted(tags),execution_ready=False)
            it['descriptor'].update(d)
        else:it=_insert(items,report['face_inventory'],refs,kind,'hole',tags,d)
        it['threads']=[t for t in report['threads'] if t.get('face_tag')==tag]


def _surfaces(body,graph,items,inv,refs):
    covered={t for it in items for t in it['face_tags']}
    for component in graph['extensions']['surface_regions']:
        tags=set(component['face_tags'])
        if not component['topology_complete'] or tags&covered or not body.connected(tags):continue
        fs=[body.faces[t] for t in tags]
        if any(f['uf_type'] not in (43,65,66) for f in fs):continue
        points=[];directions=[]
        for f in fs:
            rows=[s for s in f.get('differential_samples',[]) if s.get('trimmed_membership_verified') and
                  s['part_tag']==body.a['part_tag'] and s['body_tag']==body.a['body_tag'] and s['face_tag']==f['tag']]
            if len(rows)<3 or not any(norm(sub(s['normal'],rows[0]['normal']))>1e-4 for s in rows):break
            points.extend(s['point'] for s in rows)
            directions.extend(math.degrees(math.acos(min(1.,abs(s['normal'][2])))) for s in rows)
        else:
            neighbours={n for t in tags for n in body.adj[t].values() if n not in tags}
            if not neighbours or neighbours&body.invalid:continue
            desc=dict(native_types=[],native_basis='uf_trimmed_derivatives',seed_face_tags=sorted(tags),
                adjacent_face_tags=sorted(neighbours),sample_count=len(points),
                sampled_z_mm=[min(p[2] for p in points),max(p[2] for p in points)],
                sampled_slopes_deg=[min(directions),max(directions)])
            _insert(items,inv,refs,'freeform_region','shape' if 'shape' in refs else 'frame',tags,desc)
            covered.update(tags)


def supplement(a,graph,report,items,refs):
    if report.get('status')!='ok' or 'face_inventory' not in report:return
    body=nr.Body(a);inventory=report['face_inventory']
    _uncovered_bores(body,report,items,refs)
    directional.supplement(body,report,items,refs,_insert)
    _surfaces(body,graph,items,inventory,refs)
    added={t for it in items if it.get('descriptor',{}).get('native_basis') in
           ('nx_axis_and_end_planes','uf_trimmed_derivatives',directional.BASIS,directional.SLOPE) for t in it['face_tags']}
    for key in ('reference_faces','unexplained','other_direction_only','planar_only'):
        inventory[key]=sorted(set(inventory[key])-added)
    inventory['instance_faces']=sorted(set(inventory['instance_faces'])|added)


def _rectangular_boss(body,tags,g,tm):
    if 'BOSS_RECTANGULAR_STRAIGHT' not in g['types'] or len(tags)!=5 or not body.connected(tags):return
    top=_unique([t for t in tags if nr.up(body.faces[t])])
    if not top or set(body.adj[top].values())!=tags-{top}:return
    walls=tags-{top}
    loop=body.loop(walls,top,tm)
    if not loop:return
    rect=tm._outer_rectangle(dict(boundary=dict(status='proven',loops=[loop])))
    if not rect:return
    z=body.faces[top]['bounds'][2];bases=set()
    for w in walls:
        f=body.faces[w]
        if not nr.vertical(f) or f['uf_type']!=22 or not near(f['bounds'][5],z):return
        base=_unique(list(set(body.adj[w].values())-tags))
        if not base or base in body.invalid or not nr.up(body.faces[base]) or not near(body.faces[base]['bounds'][2],f['bounds'][2]):return
        bases.add(base)
    if len(bases)!=1:return
    height=z-body.faces[next(iter(bases))]['bounds'][2]
    v=g.get('native_values',{})
    if not near(height,v.get('DEPTH',0)) or height<=EPS:return
    if not same(sorted([v.get('LENGTH',0),v.get('WIDTH',0)]),[rect['width_mm'],rect['length_mm']]):return
    return dict(length_mm=rect['length_mm'],width_mm=rect['width_mm'],height_mm=height)


def _shoulder(body,tag,tags):
    if not nr.up(body.faces[tag]) or len(tags)!=3 or not body.connected(tags):return
    walls=tags-{tag}
    if set(body.adj[tag].values())!=walls:return
    for e in body.adj[tag]:
        g=body.edges[e].get('arc_geometry')
        if not g or not near(abs(g['sweep_radians']),math.tau):return
    lo,hi=sorted((body.faces[t] for t in walls),key=lambda f:f['radius'])
    if not all(nr.axial(f) and f['sense']==1 for f in (lo,hi)):return
    level=body.faces[tag]['bounds'][2]
    if (not same(lo['point'][:2],hi['point'][:2]) or not near(lo['bounds'][2],level)
        or not near(hi['bounds'][5],level) or lo['radius']>=hi['radius']):return
    return dict(inner_diameter_mm=2*lo['radius'],outer_diameter_mm=2*hi['radius'],level_z_mm=level)


def _opening(body,tags,ends):
    ports=ends['open_edge_tags'];points=[];planes=[]
    if len(ports)!=2:return
    for e in ports:
        p=_unique(list(set(body.edges[e]['face_tags'])-tags))
        if p is None or p in body.invalid or not nr._outer(body.faces[p],body.a['bounds']):return
        n=body.faces[p]['normal']
        if abs(n[2])>EPS:return
        planes.append(n);points.append(body.edges[e]['vertices'][0][:2])
    if any(nr.axial(body.faces[t]) and body.faces[t]['sense']!=-1 for t in tags):return
    depth=body.a['bounds'][5]-body.a['bounds'][2]
    delta=sub(*points)
    if same(*planes):
        if not near(dot(delta,planes[0][:2]),0.):return
        normal=planes[0][:2]
        offsets=[dot(sub(points[0],p[:2]),normal) for t in tags for e in body.adj[t] for p in body.edges[e]['vertices']]
        if not offsets or min(offsets)<-EPS:return
        dims=dict(opening_mm=norm(delta),depth_mm=depth)
        if all(body.faces[t]['uf_type']==22 for t in tags) and max(offsets)>EPS:dims['inset_mm']=max(offsets)
        return '侧边贯穿缺口',dims
    if near(dot(*planes),0.) and min(map(abs,delta))>EPS:
        return '角部贯穿缺口',dict(x_span_mm=abs(delta[0]),y_span_mm=abs(delta[1]),depth_mm=depth)


def _specific(body,it,groups,index,tm):
    k=it['kind'];d=it.get('descriptor',{});tags=set(it['face_tags'])
    if not tags or not tags<=body.faces.keys() or tags&body.invalid:return
    z=body.a['bounds'][5];seed=d.get('seed_face_tags',[])
    def evidence(entity,label,basis,dims,faces=None):
        return dict(entity=entity,label=label,basis=basis,dimensions=dims,face_tags=sorted(faces or tags))
    if d.get('native_basis')=='nx_multiview':
        import xc_multiview as mv
        if k in mv.KINDS and body.connected(tags):
            entity,label,_=mv.KINDS[k]
            return evidence(entity,label,'NX 定向检索与同一实体的邻面、边界和截面复核',d)
        return
    if d.get('native_basis')=='uf_clipped_rim':
        import xc_trimmed_profile as trim
        if k in trim.KINDS and body.connected(tags):
            entity,label,_=trim.KINDS[k]
            return evidence(entity,label,'NX 实体相邻面、端面与解析曲线复核',d)
        return
    if d.get('native_basis') in (directional.BASIS,directional.SLOPE):
        plane=d['native_basis']==directional.SLOPE
        return evidence('planar_face' if plane else 'round_hole',directional.title(k,d),
                        '实体外侧支承面与四条直边' if plane else 'NX 定向孔组与实体入口、孔段及交线核对',d)
    if k in ('exterior','boss_or_top_plane'):
        if k=='boss_or_top_plane':
            g=_unique([j for j in groups if j['axis']=='+Z' and set(j['face_tags'])==tags])
            if g and 'BOSS_RECTANGULAR_STRAIGHT' in g['types']:
                dims=_rectangular_boss(body,tags,g,tm)
                if dims:return evidence('boss','矩形凸台','NX 矩形凸台、四个侧壁和同一基底面',dims)
                return
        if not seed or not set(seed)<=tags or any(not nr.up(body.faces[t]) or not near(body.faces[t]['bounds'][2],z) for t in seed):return
        if k=='boss_or_top_plane' and not any(nr._outer(body.faces[t],body.a['bounds']) for t in tags-set(seed)):return
        return evidence('planar_face','外形参考顶面' if k=='exterior' else '外缘顶面',
                        '水平最高面，仅关联顶面，不推断外轮廓',dict(level_z_mm=z),seed)
    if k=='single_island_floor' and len(seed)==1 and seed[0] in tags and near(d['depth_mm'],0.):
        dims=_shoulder(body,seed[0],tags)
        if dims:return evidence('planar_face','环形台肩面','同轴外圆柱与环形端面',dims,seed)
    if k in ('through_notch','side_through_notch','corner_through_notch','through_profile'):
        if not body.connected(tags):return
        ends=body.ends(tags,body.a['bounds'][2],z)
        if not ends or not near(d['depth_mm'],z-body.a['bounds'][2]):return
        if k=='through_profile':
            if ends['open_edge_tags']:return
            shape=body.prismatic(tags,ends,tm)
            if shape and shape['kind']=='free_contour' and near(shape['area_mm2'],d['area_mm2']):
                return evidence('closed_pocket','闭合贯穿异形槽','上下端闭合内环、面积一致及贯穿底部条件',
                                dict(area_mm2=d['area_mm2'],depth_mm=d['depth_mm']))
        else:
            measured=_opening(body,tags,ends)
            if measured:return evidence('open_pocket',measured[0],'全厚侧壁、开口边、外侧平面及贯穿底部条件',measured[1])
    if k=='channel_end_wall' and len(tags)==1:
        tag=next(iter(tags));f=body.faces[tag]
        parent=index.get(d.get('parent_feature_id'))
        if not parent or parent['kind']!='surface' or f['uf_type']!=22:return
        joint=_unique([n for n in body.adj[tag].values() if n in parent['face_tags']])
        if joint is None or joint in body.invalid:return
        c=body.faces[joint]
        if c['uf_type']==16 and c['sense']==-1 and near(abs(dot(f['normal'],c['direction'])),1.):
            return evidence('region','曲面通道端壁','与父曲面共享边，法向平行于槽轴，仅作子区域',dict(radius_mm=c['radius']))
    if k=='annular_groove':
        g=_unique([g for g in groups if g['axis']=='+Z' and set(g['face_tags'])==tags and 'GROOVE_AX_CIRCULAR_RECT' in g['types']])
        section=nr.annular_section(body,tags,g.get('native_values',{})) if g else None
        if section:return evidence('groove','端面环形槽','NX 截面与四条完整圆边',
                                   {q:section[q] for q in ('inner_diameter_mm','outer_diameter_mm','width_mm','depth_mm')})
    if k=='internal_radial_groove':
        for g in groups:
            if set(g['face_tags'])!=tags or 'TURNING_GROOVE_ID' not in g['types']:continue
            section=nr.turning_section(body,tags,'TURNING_GROOVE_ID',g.get('native_values',{}))
            if section and section['kind']=='id_groove':
                return evidence('groove','内径环槽','径向复查与两侧轴肩', {q:v for q,v in section.items() if q!='kind'})
    if d.get('native_basis')=='nx_axis_and_end_planes':
        names={'back_blind_bore':'背面盲孔','inclined_through_bore':'斜通孔','inclined_blind_bore':'斜盲孔',
               'radial_through_bore':'侧向通孔','radial_blind_bore':'侧向盲孔'}
        if k in names:return evidence('round_hole',names[k],'NX 定向查孔与实体端面交点',
                         {q:d[q] for q in ('diameter_mm','depth_mm','nx_envelope_mm')})
    if k=='freeform_region' and d.get('native_basis')=='uf_trimmed_derivatives':
        return evidence('region','自由曲面区域','NX 修剪域内采样和一二阶导数，范围仅代表采样点',{})


def refine(a,items,report,layer,tm):
    """Separate the geometric result from the status of the selected CSV."""
    from xc_feature_coverage import (segment_issues,_segment_review,eccentric_links,offset_regions,
                                     offset_candidate,interrupted_profiles)
    body=nr.Body(a)
    index={i['feature_id']:i for i in items}
    if (len(index)!=len(items) or len(items)!=len(layer['items'])
            or {r['feature_id'] for r in layer['items']}!=index.keys()):raise ValueError('特征实例不唯一或不一致')
    invalid=segment_issues(a,items,report,body)
    offsets=eccentric_links(body,items,report,invalid)
    sections=offset_regions(items,report,offsets)
    interruptions=interrupted_profiles(body,items,report,offsets,sections)
    owned=set();repeated=set()
    selectors=[];missing=[];details=[]
    for row in layer['items']:
        it=index[row['feature_id']]
        unknown=it.get('role')=='hole' and it['kind'] in ('unknown_bore','stepped_unknown_bore')
        if unknown or it['feature_id'] in invalid:
            from xc_multiview import crossing_review
            if unknown:
                row.update(_segment_review())
                row['note']='孔口或孔段尚未确认，需复核。'
            else:
                row.update(_segment_review(offsets.get(it['feature_id']),interruptions.get(it['feature_id'])))
            # A verified intersection explains the hold without turning a
            # partial wall into a separate bore or resolving a native conflict.
            evidence=crossing_review(body,it,items)
            if evidence:
                row['note'],detail=evidence
                details.append(detail)
            missing.append(it['feature_id'])
            continue
        # Audit only proposed coverage associations, without assigning the
        # additional wall to the plane's original CAM template selection.
        if offset_candidate(it,row):
            section=sections.get(it['feature_id'])
            if section is not None:
                details.append(section.detail)
                owned.add(frozenset(section.detail['face_tags']))
                row['note']=section.note
                if section.duplicate:repeated.update(section.detail['dimensions']['side_face_tags'])
                continue
            row.update(entity=None,nx_types=[],note='台肩与孔壁的当前关联证据不完整，需重新复核')
            missing.append(it['feature_id'])
            continue
        if not it['face_tags'] and it['kind'] in ('surface','face_selector','exterior'):
            row.update(entity=None,note='模板筛选未选中面，不计入实体特征')
            selectors.append(row['feature_id'])
            continue
        tags=set(it['face_tags'])
        if not tags or not tags<=body.faces.keys() or tags&body.invalid:
            row.update(entity=None,note='面集或边界不完整，需人工核对')
        else:
            exact=_specific(body,it,report['regions'],index,tm)
            if exact:
                row['entity']=exact['entity']
                details.append(dict(exact,feature_id=row['feature_id']))
                if it['kind']=='freeform_region':row.update(reason='surface_geometry',note='已识别曲面，模板选面独立核对')
                if it.get('descriptor',{}).get('native_basis') in (directional.BASIS,directional.SLOPE):
                    row.update(reason='setup_review',note=directional.guidance(it['kind'],it['descriptor']))
                if it.get('descriptor',{}).get('native_basis')=='nx_multiview':
                    import xc_multiview as mv
                    row.update(reason='setup_review',note=mv.KINDS[it['kind']][2])
                if it.get('descriptor',{}).get('native_basis')=='nx_axis_and_end_planes':
                    row.update(reason='setup_review',note='须按入口方向另核装夹，不进入当前 +Z 钻孔')
        if not row['entity']:missing.append(it['feature_id'])
    inv=report['face_inventory']
    pending=[g for g in report['regions'] if g['axis']=='+Z' and (g['link']=='conflict'
             or g['link']=='unassigned' and (not owned or frozenset(g['face_tags']) not in owned))]
    problems=sum(scan['status']!='ok' or not scan['restored'] for scan in report.get('inclined_queries',[]))
    totals=len(items)-len(selectors)
    layer['geometry_review']=dict(details=details,selector_ids=selectors,unresolved_ids=missing,physical_records=totals,
        classified_records=totals-len(missing),unresolved_groups=len(pending),inclined_failures=problems,
        remaining_faces=inv['unexplained'][:],other_setup_faces=[t for t in inv['other_direction_only'] if t not in repeated],
        gaps_detected=bool(missing or problems or pending or inv['unexplained'] or body.invalid))


def _inclined_envelope(body,tags,d):
    """Read a prismatic sloping channel from the common bottom edge and two
    parallel rims on the top planes. This does not establish cutting direction."""
    if len(tags)!=2 or tags&body.invalid or not body.connected(tags):return
    faces=[body.faces[t] for t in tags]
    if any(f['uf_type']!=22 or len(f['edge_tags'])!=4 for f in faces):return
    if sum(nr.vertical(f) for f in faces)!=1:return
    slope=next(f for f in faces if not nr.vertical(f))
    if slope['normal'][2]<=EPS or not near(d['wall_angle_deg'],45.):return
    low=body.a['bounds'][5]-d['depth_mm'];high=body.a['bounds'][5]
    bottom=_unique(list(set(faces[0]['edge_tags'])&set(faces[1]['edge_tags'])))
    if not bottom:return
    e=body.edges[bottom]
    if not e['linear'] or len(e['vertices'])!=2:return
    a,b=e['vertices'];length=math.dist(a,b)
    if length<=EPS or not near(a[2],low) or not near(b[2],low):return
    axis=[(y-x)/length for x,y in zip(a,b)]
    rims=[]
    for f in faces:
        found=[]
        for k in f['edge_tags']:
            edge=body.edges[k]
            if not edge['linear'] or len(edge['vertices'])!=2:return
            if not all(near(p[2],high) for p in edge['vertices']):continue
            adjacent=body.adj[f['tag']].get(k)
            if not adjacent or adjacent in body.invalid or not nr.up(body.faces[adjacent]):return
            p,q=sorted(edge['vertices'],key=lambda x:dot(axis,x))
            if not same(sub(q,p),sub(b,a)) or not near(dot(sub(p,a),axis),0.):return
            if nr.vertical(f) and not same(p[:2],a[:2]):return
            found.append(p)
        if len(found)!=1:return
        rims.append(found[0])
    width=math.dist(*rims)
    if length<width or width<=EPS or not near(width,d['depth_mm']):return
    return dict(length_mm=length,width_mm=width,depth_mm=d['depth_mm'],seed_face_tags=[slope['tag']])


def preview_supplements(a,report,items,catalog,matches,tm):
    """Only add candidates from the user-selected supplemental V6 table.
    Reuse its block selection, source identities and operations; do not grant
    manufacturing readiness or replace an existing row selection.
    """
    body=nr.Body(a)
    threaded={t.get('face_tag') for t in report.get('threads',[])}
    for it in items:
        if it['role']!='frame' or it['rows']:continue
        tags=set(it['face_tags']);d=it.get('descriptor',{});kind=it['kind']
        if not tags or tags&threaded or tags&body.invalid or not tags<=body.faces.keys():continue
        if kind=='boss_or_top_plane':
            group=_unique([r for r in report['regions'] if r['axis']=='+Z' and set(r['face_tags'])==tags])
            dims=_rectangular_boss(body,tags,group,tm) if group else None
            if not dims:continue
            dims.update(depth_mm=dims.pop('height_mm'),seed_face_tags=d['seed_face_tags'])
            target='XC补-直壁凸台';family,subtype=11,0
        elif kind=='circular_boss_top' and d.get('boss_height_mm',0)>EPS:
            if not any(r['axis']=='+Z' and set(r['face_tags'])==tags and
                       'BOSS_ROUND_STRAIGHT' in r['types'] for r in report['regions']):continue
            dims=dict(length_mm=d['length_mm'],width_mm=d['width_mm'],depth_mm=d['boss_height_mm'],
                      seed_face_tags=d['seed_face_tags'])
            target='XC补-直壁凸台';family,subtype=11,0
        elif kind=='inclined_wall_slot' and d.get('native_basis')=='residual_native_topology':
            dims=_inclined_envelope(body,tags,d)
            if not dims:continue
            target='XC补-斜壁槽复核';family,subtype=13,2
        else:continue
        feature=dict(dims,id=it['feature_id'],family=family,subtype=subtype,kind=kind,unresolved=[])
        match=tm.strategies.match_feature(feature,catalog,selection_policy=tm.frames.POLICY)
        block=_unique([b for b in match['blocks'] if b['id']==match['selected_block_id']])
        rows=[tm._row(r) for r in match['candidates'] if r['selected']]
        if not block or block['name']!=target or not rows or match['status']!='matched':continue
        matches[it['feature_id']]=match
        it.update(block=target,block_line=block['source']['line'],rows=rows,
                  status='dimension_candidate',execution_ready=False)
        # Keep the original geometry, especially the boss top reference depth
        # and the lack of a planar floor in a sloping channel.
        d.update(family=family,subtype=subtype,length_mm=dims['length_mm'],width_mm=dims['width_mm'])
        if kind!='inclined_wall_slot':
            d.update(native_basis='verified_boss_base_and_top',boss_height_mm=dims['depth_mm'])
