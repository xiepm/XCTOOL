"""Review the optimized solid. References and NX suggestions never authorize a cut."""
from collections import Counter,defaultdict
from html import escape
import math


def axis(v):
    if not isinstance(v,(tuple,list)) or len(v)!=3 or not all(
            type(x) in (float,int) and math.isfinite(x) for x in v) or abs(math.hypot(*v)-1)>1.e-6:
        return ''
    for i,k in enumerate('XYZ'):
        if abs(abs(v[i])-1)<1.e-8 and all(abs(x)<1.e-8 for j,x in enumerate(v) if i!=j):
            return ('+' if v[i]>0 else '-')+k
    return '(%+.5f,%+.5f,%+.5f)'%tuple(0. if abs(x)<.000005 else x for x in v)


def outer(face,bounds):
    """Only outward planar patches coincident with a side of the measured body."""
    if face.get('uf_type')!=22:return ''
    key=axis(face.get('normal'))
    if len(key)!=2:return ''
    i='XYZ'.index(key[1])
    limit=bounds[i+(3 if key[0]=='+' else 0)]
    if all(abs(face['bounds'][k]-limit)<1.e-5 for k in (i,i+3)):return key
    return ''


def detail(it,faces):
    d=it.get('descriptor',{})
    axes=[axis(a) for a in d.get('observed_axes',[])] or [axis(d.get('access_axis'))]
    center=d.get('entry_center_mm')
    if not any(axes) and it['role']=='hole':
        segments=d.get('axial_segments') or []
        if segments and it['kind']!='reverse_stepped_bore':
            s=max(segments,key=lambda z:z['top_z'])
            face=faces.get(s['face_tag'],{})
            if face.get('uf_type')==16 and axis(face.get('direction')) in ('+Z','-Z'):
                axes=['+Z']
                center=face['point'][:2]+[s['top_z']]
    if not any(axes) and it['role']=='frame':
        normals={axis(faces.get(t,{}).get('normal')) for t in d.get('seed_face_tags',[])
                 if faces.get(t,{}).get('uf_type')==22}
        if len(normals)==1:axes=list(normals)
    label='/'.join(dict.fromkeys(k for k in axes if k)) or '待核'
    note=[]
    if center:center=[0. if abs(v)<1.e-8 else v for v in center]
    if it['kind'] in ('mv_sink_blind','mv_sink_through','clipped_countersink'):
        depth_label='至锥尖' if it['kind']=='mv_sink_blind' else '总深'
        return label,(('入口 Ø%g × %g° · 锥深 %g · 直孔 Ø%g × %g · '+depth_label+' %g · 入口 (%g, %g, %g)')%(
            d['second_diameter_mm'],d['point_angle_deg'],d['shoulder_depth_mm'],
            d['diameter_mm'],d['cylinder_length_mm'],d['depth_mm'],*center)),center
    if it['kind']=='mv_boss':
        return label,'根部 Ø%g · 顶部 Ø%g · 高 %g · 倒角高 %g'%(
            d['diameter_mm'],d['second_diameter_mm'],d['depth_mm'],d['shoulder_depth_mm']),center
    if it['kind']=='mv_bevel':
        return label,'45° · 单边 %g'%d['width_mm'],center
    if it['kind']=='mv_transition':
        radii=sorted({round(faces[t]['radius'],5) for t in it['face_tags'] if faces[t]['uf_type']==16})
        return label,' / '.join('R%g'%v for v in radii)+' · 仅作边界复核',center
    if it['kind'] in ('mv_land','mv_boss_land'):
        dia='Ø%g · '%d['diameter_mm'] if d.get('diameter_mm') else ''
        return label,dia+'距外侧参考平面 %g'%d['depth_mm'],center
    if it['kind']=='mv_profile':
        return label,'外侧端面闭合轮廓 %g × %g · 分层待核'%(d['length_mm'],d['width_mm']),center
    if it['kind']=='curved_opening':
        return label,('局部槽宽 %g · 过渡 R%g · 板厚 %g · 槽端投影 (%g, %g, %g)'%(
            d['width_mm'],d['bottom_radius_mm'],d['depth_mm'],*center)),center
    if it['kind'] in ('rim_land','support_end','contour_strip','profile_skin'):
        borders=[faces[t]['bounds'] for t in it['face_tags']]
        low=[min(v[i] for v in borders) for i in range(3)]
        high=[max(v[i+3] for v in borders) for i in range(3)]
        mid=[(x+y)/2 for x,y in zip(low,high)]
        note.append('包围盒中心 (%g, %g, %g)'%tuple(0. if abs(x)<1.e-8 else x for x in mid))
        if d.get('depth_mm'):note.append('凸高 %g'%d['depth_mm'])
        return label,' · '.join(note),center
    if d.get('diameter_mm'):note.append('Ø%g'%d['diameter_mm'])
    if d.get('second_diameter_mm'):
        if d.get('shoulder_depth_mm'):note[-1]+=' 至 %g'%d['shoulder_depth_mm']
        note.append('Ø%g'%d['second_diameter_mm'])
        if d.get('second_start_mm'):note[-1]+=' 自 %g'%d['second_start_mm']
    if d.get('cylinder_length_mm'):note.append('直段 %g'%d['cylinder_length_mm'])
    if d.get('depth_mm'):
        caption={'cone_bottom_bore':'直段','indexed_cone_bore':'至锥尖',
                 'intersecting_cone_bore':'至理论尖端（锥底截断）'}.get(it['kind'],'深')
        note.append(caption+' %g'%d['depth_mm'])
    if d.get('point_angle_deg'):note.append('锥角 %g°'%d['point_angle_deg'])
    if it['kind']=='filleted_slot':
        bounds=[faces[t]['bounds'] for t in it['face_tags']]
        width=[round(max(b[i+3] for b in bounds)-min(b[i] for b in bounds),5) for i in (0,1)]
        note.append('XY 范围 %g × %g'%tuple(width))
        if len(d.get('seed_face_tags',[]))==1:
            b=faces[d['seed_face_tags'][0]]['bounds']
            note.append('槽底中心 (%g, %g, %g)'%tuple((b[i]+b[i+3])*.5 for i in range(3)))
    if d.get('bottom_radius_mm'):note.append('底 R%g'%d['bottom_radius_mm'])
    if d.get('length_mm') and d.get('width_mm'):note.append('%g × %g'%(d['length_mm'],d['width_mm']))
    if center and len(center)==3:note.append('入口 (%g, %g, %g)'%tuple(center))
    return label,' · '.join(note),center


def patterns(entries):
    """Parallel, collinear, equally spaced entries. Never extrapolate missing holes."""
    buckets=defaultdict(list)
    for row,center,d in entries:
        direction=row['direction']
        if not center or not d.get('diameter_mm') or not d.get('depth_mm') or direction[:2] not in (
                '+X','-X','+Y','-Y','+Z','-Z'):continue
        for i in range(3):
            if direction[1]=='XYZ'[i]:continue
            key=(row['kind'],direction,i,*(round(n,5) for n in
                 (d['diameter_mm'],d['depth_mm'],*(x for j,x in enumerate(center) if i!=j))))
            buckets[key].append((center[i],row['id']))
    found=[]
    for (_,direction,i,dia,*_),values in sorted(buckets.items()):
        if len(values)<3:continue
        values.sort()
        pitch=values[1][0]-values[0][0]
        if pitch<=dia or any(abs(b[0]-a[0]-pitch)>1.e-5 for a,b in zip(values,values[1:])):continue
        found.append(dict(direction=direction,along='XYZ'[i],diameter_mm=dia,pitch_mm=round(pitch,6),
                          members=[key for _,key in values]))
    return found


def _crossings(a,faces,records,links,cross):
    """Reconcile each pair of holes, including split walls and multiple edges.

    One edge can be only part of the intersection. Conversely the same face
    pair can share multiple edges, which do not represent additional holes.
    """
    if len(cross)<2 and not any(cross.values()):return False
    owner={t:next(iter(ids)) for t,ids in links.items() if len(ids)==1 and ids<=cross.keys()}
    declared=defaultdict(set);touching=defaultdict(set)
    pending=set();invalid=set()
    for key,tags in cross.items():
        if not isinstance(tags,(tuple,list)):
            pending.add(key)
            continue
        for t in tags:
            peer=owner.get(t) if type(t) is int else None
            if not peer or peer==key:
                pending.add(key)
                continue
            if t in declared[key,peer]:invalid.add(tuple(sorted((key,peer))))
            declared[key,peer].add(t)
    if 'edges' in a:
        count=Counter(e.get('tag') for e in a['edges'])
        incidence=defaultdict(set)
        for t,face in faces.items():
            for tag in face.get('edge_tags',()):incidence[tag].add(t)
        proven=set()
        for edge in a['edges']:
            pair=edge.get('face_tags',[])
            if len(pair)!=2:continue
            s,t=pair
            first,second=owner.get(s),owner.get(t)
            if not first or not second or first==second:continue
            tag=edge.get('tag')
            if (edge.get('body_tag')!=a['body_tag'] or type(tag) is not int or tag<=0 or count[tag]!=1
                    or incidence[tag]!={s,t}
                    or any(type(x) is not int or faces[x].get('edge_tags',()).count(tag)!=1 for x in pair)):
                invalid.add(tuple(sorted((first,second))))
                continue
            proven.add(tag)
            touching[first,second].add(t)
            touching[second,first].add(s)
        # Losing one of two joint edges can leave the same face set. Check
        # the reverse inventory as well as the descriptors and forward table.
        for tag in incidence.keys()-proven:
            ids={owner[t] for t in incidence[tag] if t in owner}
            if len(ids)==2:invalid.add(tuple(sorted(ids)))
            elif len(ids)>2:pending.update(ids)
    else:
        # Older descriptor-only reviews can display mutual claims, but do
        # not supply any edge verification or permission to machine.
        touching=declared
    peers=defaultdict(set)
    pairs={tuple(sorted(key)) for key in declared.keys()|touching.keys()} | invalid
    for left,right in pairs:
        if (left,right) in invalid or not all(
                declared[key] and declared[key]==touching[key] for key in ((left,right),(right,left))):
            pending.update((left,right))
            continue
        peers[left].add(right)
        peers[right].add(left)
    for row in records:
        key=row['id']
        row['intersects']=sorted(peers[key])
        if key in pending:
            row['description']+=' · 交边与相交面清单待核'
    return bool(pending)


def build(plan):
    a=plan['analysis'];fr=plan['face_review'];nr=plan.get('nx_feature_recognition',{})
    faces={f['tag']:f for f in a['faces']};tags=set(faces)
    if (fr['body_tag']!=a['body_tag'] or len(tags)!=len(a['faces'])
            or any(type(t) is not int or t<=0 for t in tags)):raise ValueError('特征复核实体或面标识不一致')
    pending_trace=False
    if 'face_trace' in plan:
        import WorkbenchFaceTrace
        changes,revived=WorkbenchFaceTrace.details(plan['face_trace'],fr['preparation'],a)
        pending_trace=bool(revived or any(row[4] for row in changes))
    geo=(plan.get('feature_coverage') or {}).get('geometry_review',{})
    inv=nr.get('face_inventory',{})
    from xc_multiview import _active, missing_views, conflicting_views, inclined_axis
    conflicts=conflicting_views(nr)
    refs=set(inv.get('reference_faces',[]))
    unproven=set(geo.get('unresolved_ids',[]))
    selectors=set(geo.get('selector_ids',[]))
    extra={x['feature_id']:x for x in geo.get('details',[])}
    codes={'rounded_rectangular_pocket':'圆角矩形型腔','open_pocket':'开放型腔','planar_region':'平面区域',
           'closed_pocket':'封闭型腔','through_capsule_slot':'通腰槽','capsule_slot':'腰型槽',
           'cone_bottom_bore':'锥底盲孔','blind_bore':'盲孔','through_bore':'通孔','filleted_slot':'槽底带圆角的直槽'}
    links=defaultdict(set);records=[];centers=[];cross={};questions=set()
    holes={}
    items=plan.get('template_matches',[])
    if len({it['feature_id'] for it in items})!=len(items):raise ValueError('重复的特征标识')
    from xc_feature_coverage import segment_issues,eccentric_links,offset_regions,offset_candidate
    invalid=segment_issues(a,items,nr)
    unproven.update(invalid)
    reviewed={r['feature_id']:r for r in (plan.get('feature_coverage') or {}).get('items',[])}
    sections={}
    if invalid and any(offset_candidate(it,reviewed.get(it['feature_id'],{})) for it in items):
        from xc_nx_regions import Body
        from xc_multiview import REJECT
        try:sections=offset_regions(items,nr,eccentric_links(Body(a),items,nr,invalid))
        except REJECT+(AttributeError,):pass
    # Distinct identifiers on one hole wall are an ownership conflict, not
    # independent holes or evidence that either tool assignment is valid.
    bore_sets=Counter(frozenset(it.get('face_tags',[])) for it in items if it.get('role')=='hole')
    if a.get('edges') and any(it['kind']=='countersunk_through_bore' for it in plan.get('template_matches',[])):
        from xc_nx_regions import Body
        from xc_multiview import sink_groups
        holes={frozenset(ts):d for kind,ts,d in sink_groups(Body(a)) if kind=='mv_sink_through'}
    codes['countersunk_through_bore']='锥口通孔'
    for it in plan.get('template_matches',[]):
        key=it['feature_id'];kind=it['kind'];d=it.get('descriptor',{})
        ids=set(it.get('face_tags',[]))
        if key in selectors:continue
        if (key in unproven or kind.startswith('unknown') or not ids or not ids<=tags or not geo
                or len(ids)!=len(it['face_tags']) or any(type(t) is not int for t in ids)
                or (it.get('role')=='hole' and bore_sets[frozenset(ids)]>1)):
            questions.add(key);continue
        if kind=='exterior' and d.get('region','').startswith('top reference only'):
            refs.update(ids)
            continue
        # A retained pilot-hole strategy measures the cylindrical span.
        # Use the full verified entrance geometry for display only.
        measured=it
        if kind=='countersunk_through_bore' and frozenset(ids) in holes:
            d=holes[frozenset(ids)]
            measured=dict(it,kind='mv_sink_through',descriptor=d)
        direction,note,point=detail(measured,faces)
        row=dict(id=key,kind=kind,label=extra.get(key,{}).get('label') or codes.get(kind,kind),
                 direction=direction,description=note,face_tags=sorted(ids),intersects=[])
        # Display the verified physical pair once. Never edit template faces,
        # count the conflicted terminal wall or infer additional sampling.
        if offset_candidate(it,reviewed.get(key,{})):
            section=sections.get(key)
            if section is None or section.detail!=extra.get(key):
                questions.add(key)
                continue
            ids=set(section.detail['face_tags'])
            row.update(face_tags=sorted(ids),description=section.note)
        records.append(row)
        if it.get('role')=='hole':
            centers.append((row,point,d))
            cross[key]=d.get('crossing_face_tags',[])
        for t in ids:links[t].add(key)
    remaining=set(geo.get('other_setup_faces',[]))
    if remaining:
        from WorkbenchRegions import side_relief_shape,enclosed_side_shape
        candidates={'open_pocket':(side_relief_shape,'侧向开口倒扣'),
                    'planar_region':(enclosed_side_shape,'侧向封闭轮廓倒扣')}
        source={v['feature_id']:v for v in plan.get('template_matches',[])}
        proposals=[]
        views=defaultdict(list)
        for g in nr.get('regions',[]):
            group=frozenset(g['face_tags'])
            if (g.get('link')!='conflict' and len(group)==len(g['face_tags'])
                    and _active(nr,g['axis']) and (g['axis'],group) not in conflicts):
                views[g['axis']].append(group)
        for row in records:
            if row['kind'] not in candidates:continue
            identify,title=candidates[row['kind']]
            it=source[row['id']]
            if not it.get('descriptor') or not set(it['descriptor'].get('seed_face_tags',[]))<=set(it['face_tags']):continue
            try:slot=identify(dict(it,dimensions=it['descriptor']),faces,a['bounds'])
            except (KeyError,TypeError,IndexError,ValueError,ArithmeticError):continue
            if not slot:continue
            old=set(row['face_tags'])
            new=set(slot['tags'])
            if not new<=tags:continue
            if row['kind']=='planar_region' and any(
                faces[t]['uf_type']==16 and faces[t].get('sense')!=-1 for t in new):continue
            added=new-old
            if (not added or not added<=remaining.intersection(inv.get('other_direction_only',[]))
                    or not any(added<=group<=new for group in views[axis(slot['axis'])])):continue
            if any(links.get(t,set())-{row['id']} for t in new):continue
            if not all(outer(faces[t],a['bounds']) for t in old-new):continue
            proposals.append((row,title,slot,old,new))
        owners=Counter(t for _,_,_,_,new in proposals for t in new)
        for row,title,slot,old,new in proposals:
            if any(owners[t]!=1 for t in new):continue
            added=new-old
            for t in old-new:
                links[t].discard(row['id'])
                if not links[t]:del links[t]
                refs.add(t)
            for t in added:links[t].add(row['id'])
            remaining-=added
            row.update(label=title,direction=axis(slot['axis']),face_tags=sorted(new),
                       description='深 %g · 高 %g'%(slot['depth'],slot['height']))
    pending_cross=_crossings(a,faces,records,links,cross)
    reference=[]
    for t in sorted((refs&tags)-links.keys()):
        face=faces[t];direction=outer(face,a['bounds'])
        if not direction:continue
        spans=[b-x for x,b in zip(face['bounds'][:3],face['bounds'][3:])]
        size=[round(spans[j],6) for j,k in enumerate('XYZ') if k!=direction[1]]
        if min(size)>0:reference.append(dict(tag=t,direction=direction,span_mm=size))
    covered=set(links)|{r['tag'] for r in reference}
    # A suggestion on an adjacent seed is evidence only if that same native
    # face set is contained in exactly one accepted physical region.
    observed=set()
    recovered=set()
    failed=set(fr.get('failed_seeds',[]))
    inconsistent=not failed<=tags or len(failed)!=len(fr.get('failed_seeds',[]))
    for g in fr['groups']:
        region=set(g['face_tags']);seeds=set(g['seeds'])
        if (g.get('inconsistent') or (g.get('parameters') or {}).get('errors') or not region<=tags
                or len(region)!=len(g['face_tags']) or len(seeds)!=len(g['seeds'])
                or not seeds-failed or not seeds<=region):
            inconsistent=True
            continue
        observed.update(region)
        if not failed.intersection(region):continue
        for t in failed.intersection(region):
            if len(links.get(t,()))==1 and any(region<=set(row['face_tags']) and row['id'] in links[t]
                                              for row in records):
                recovered.add(t)
    if 'other_directions' in nr or fr.get('schema')=='xc.face_review/1':
        inconsistent |= bool(missing_views(nr))
    inconsistent |= any(not inclined_axis(scan) or scan.get('status')!='ok' or scan.get('restored') is not True
                        for scan in nr.get('inclined_queries',[]))
    return dict(records=records,references=reference,patterns=patterns(centers),total_faces=len(tags),
                feature_faces=len(links),suggested_faces=len(observed),recovered_seeds=sorted(recovered),
                unassigned=sorted(tags-covered),shared=sorted(k for k,v in links.items() if len(v)>1),
                questions=sorted(questions),native_review=bool(nr.get('status')!='ok' or nr.get('restored') is not True
                    or conflicts or inconsistent or pending_trace or pending_cross or questions or tags-covered
                    or not geo or geo.get('gaps_detected') or geo.get('inclined_failures')
                    or any(v.get('status')!='ok' or not v.get('restored') for v in nr.get('other_directions',{}).values())
                    or remaining or failed-recovered or len(fr['errors'])!=len(failed)
                    or fr.get('scanned',0)+len(failed)!=len(tags)))


def breakdown(m):
    if not m or not any(r['kind'].startswith('mv_') for r in m['records']):return []
    main=Counter(r['direction'] for r in m['records'] if r['kind']!='mv_transition')
    n=sum(main.values())
    return [('整件分区','%d 项主体几何 · %d 组过渡壁 · 共享面只计一次'%(n,len(m['records'])-n)),
            ('主体方向','　'.join('%s × %d'%v for v in sorted(main.items()))),
            ('装夹范围','同一特征的可选方向用 / 分隔。识别方向不保证刀具可达。')]


def summary(m):
    if not m:return []
    rows=[('全部方向 · 几何识别','%d 项 · 特征面 %d · 外形参考面 %d · 未归属 %d'%(
        len(m['records']),m['feature_faces'],len(m['references']),len(m['unassigned']))),
        ('NX 建议覆盖','%d / %d 面 · 相邻种子补证 %d 面 · 共享面 %d'%(
            m['suggested_faces'],m['total_faces'],len(m['recovered_seeds']),len(m['shared'])))]
    rows[1:1]=breakdown(m)
    cones=Counter(r['direction'] for r in m['records'] if r['kind']=='clipped_countersink')
    if len(cones)==1 and sum(cones.values())>=2:
        direction,n=next(iter(cones.items()))
        if direction in ('-Z','+Z','+Y','-Y','+X','-X'):
            rows.append(('锥口方向','%d 个锥口已朝上'%n if direction=='+Z' else
                '%d 个锥口朝 %s，首装建议将该方向朝上'%(n,direction)))
    if m['questions'] or m['unassigned']:
        rows.append(('几何待核','未定项 %d · 未归属面 %d · 请核对逐面记录'%(len(m['questions']),len(m['unassigned']))))
    if m['shared']:
        rows.append(('共享边界','%d 个面跨组共用，请核对各组的加工范围'%len(m['shared'])))
    if m['native_review']:
        rows.append(('NX 建议待核','原生查询仍有待核项，详见逐面记录。几何归组与加工建议分开统计。'))
    for (name,direction),n in Counter((r['label'],r['direction']) for r in m['records']).items():
        rows.append((name,'%s · %d 项'%(direction,n)))
    for p in m['patterns']:
        rows.append(('直线孔阵列 · '+p['direction'],'沿 %s · %d 孔 · Ø%g · 间距 %g mm'%(
            p['along'],len(p['members']),p['diameter_mm'],p['pitch_mm'])))
    for r in m['records']:
        if r['intersects']:rows.append((r['label'],'%s 与 %s 相交'%(r['id'],'、'.join(r['intersects']))))
    if m['references']:
        rows.append(('外形参考面 · 未单独排刀','　'.join('%s × %d'%(k,v)for k,v in
                    sorted(Counter(r['direction']for r in m['references']).items()))))
    return rows


def completion(plan,held,shell=0):
    m=plan['face_review']['coverage']
    by_id={v['feature_id']:v for v in (plan.get('process_lookup') or {}).get('items',[])}
    pending=Counter()
    for r in m['records']:
        if r['id'] not in held:continue
        item=by_id.get(r['id'],{})
        why=(item.get('suggestions') or item.get('limits') or ['请查看本批逐道检查'])[0]
        pending[(r['label'],why)]+=1
    title='全方向识别 %d 项 · 外形参考 %d 面 · 未归属 %d 面'%(
        len(m['records']),len(m['references']),len(m['unassigned'])-shell)
    if shell:title+=' · 外形补充分区 %d 面'%shell
    if breakdown(m):title+=' · 含 %d 组过渡壁'%sum(r['kind']=='mv_transition' for r in m['records'])
    return [title]+['暂缓 %s × %d · %s'%(kind,n,why) for (kind,why),n in pending.items()]


def opposed_records(m,job):
    # Project the evidence onto the report without overwriting the raw lookup.
    rows=[dict(r) for r in m['records']]
    by_id={r['id']:r for r in rows}
    for k in job['marks']:
        by_id[k].update(label='浅凹区 / 疑似刻字',description='顶面浅凹区，字形和边缘精度需复核')
    for port in job['large']:
        d=port['dimensions'];k=port['feature_id']
        if k not in by_id:
            by_id[k]=dict(id=k,kind=port['kind'],direction='+Z',intersects=[])
            rows.append(by_id[k])
        seq=' → '.join('Ø%g'%s['diameter'] for s in d['axial_segments'])
        by_id[k].update(face_tags=port['face_tags'],label=port['label'],
                        description='%s · 孔深 %g · 出口面 %d'%(seq,d['depth_mm'],d['exit_face_tag']))
    return rows


def opposed_completion(job):
    links=job['links']
    ids=[v['feature_id'] for v in job['items']]
    lines=['正反面合并 %d 项 · 清单记录 %d 项关联刀路 · %d 项两档采样未见偏差'%(
        len(ids),sum(bool(links.get(i))for i in ids),sum(job['confirmed'].get(i,False)for i in ids)),
        '入口至出口复核 %d 孔 · 正面型腔与反面台阶共用一份毛坯'%len(job['large'])]
    if job.get('bulk'):
        b=job['bulk']
        lines.append('%s 留 %.3g mm → %s 精修 · 底孔优先钻削 %d 处'%(b['rough'],b['allowance'],b['finish'],len(job['port_routes'])))
        seats=[r['seat_plan'] for r in job['port_routes'].values() if 'seat_plan' in r]
        if seats:
            layered=sum(s['pattern']=='Spiral' for s in seats)
            lines.append('台肩 · 预孔内分层 %d 处 · 螺旋进刀 %d 处'%(layered,len(seats)-layered))
        if job.get('open_back'):lines.append('反面开放台阶 · 按前序在制品沿零件轮廓精修')
        if job['trial_rates']:lines.append('V9 参考工时试算 · 未核实材料、进刀能力和库存，禁止直接上机')
    refs=job.get('reference_checks',[])
    if refs:lines.append('基准面 %d / %d 双档采样未见偏差 · 不另计工序'%(sum(x['clear']for x in refs),len(refs)))
    if job['marks']:lines.append('浅凹区 %d 处 · 其中锐角 %d 处 · 目录刀具与刻字精度待核实'%(len(job['marks']),len(job.get('sharp_marks',[]))))
    if job.get('oblique_review'):
        checked=job.get('edge_review',{}).get('oblique_ok')
        lines.append('极窄面 %d 处 · '%len(job['oblique_review'])+('原法向与斜向已复核' if checked else '采用斜向测点，需单独核对'))
    return lines


def review_sources(plan,m):
    """Join evidence for display only. Never change face ownership or access."""
    from xc_multiview import review_views,REJECT
    from xc_feature_coverage import residual_transitions
    from xc_nx_regions import Body
    report=plan.get('nx_feature_recognition') or {}
    inv=report.get('face_inventory') or {}
    gaps=set(m['unassigned'])
    unresolved=gaps.intersection(inv.get('transition_only',()))
    other=gaps.intersection(inv.get('other_direction_only',()))
    labels={t:'过渡面候选 · 几何待核' for t in unresolved}
    labels.update({t:'其他方向观察 · 面集待核' for t in other})
    try:
        a=plan['analysis']
        if a['body_tag']!=plan['face_review']['body_tag']:return [],labels
        body=Body(a)
        views=list(review_views(body,report,m['records'],gaps))
    except REJECT:return [],labels
    counts=Counter(t for _,role,tags,_ in views if role=='residual' for t in tags)
    for t in other:
        if counts[t]:labels[t]='其他方向观察 · 涉及 %d 组面集'%counts[t]
    if unresolved:
        try:
            rows=list(residual_transitions(body,plan.get('template_matches',[]),
                                           plan.get('feature_coverage') or {},inv,gaps))
        except REJECT:rows=[]
        for row in rows:
            t=row['face_tag']
            if t in other:
                labels[t]='过渡面与方向清单重叠 · 待核'
                continue
            if row['entity']=='chamfer':title='倒角过渡 · 单边 %g mm'%row['size_mm']
            else:
                title=('凸圆角' if row['form']=='convex' else '凹圆角')+'过渡 · R%g mm'%row['size_mm']
            labels[t]=title+' · 支承面 '+'、'.join(map(str,row['support_face_tags']))
            if t in plan['face_review'].get('failed_seeds',[]):labels[t]+=' · 逐面查询失败'
    return views,labels


def _view_html(plan,m):
    from xc_multiview import missing_views
    missing=missing_views(plan.get('nx_feature_recognition') or {})
    views,labels=review_sources(plan,m)
    parts=['<details><summary>NX 方向查询与面集来源 · %d / 6 方向已查且恢复</summary>'%(6-len(missing)),
           '<p>同一面集的观察合并显示。局部面集不另计孔或侧腔。查询方向不证明可达，工序与切除需另核。</p>']
    if missing:parts.append('<p>缺查询或未核实方向　%s</p>'%escape('、'.join(missing)))
    for key,role,tags,sources in views:
        label={'residual':'初识未归属','fragment':'局部面集','exact':'同一面集'}[role]
        source='、'.join(view+' '+kind for view,kind in sources)
        parts.append('<p>%s　%s　面 %s　%s</p>'%(label,escape(key),escape('、'.join(map(str,tags))),escape(source)))
    for t,label in sorted(labels.items()):
        parts.append('<p>初识面 %d　%s　归属待核</p>'%(t,escape(label)))
    return ''.join(parts)+'</details>'


def _trace_html(plan,m):
    review=plan['face_review']
    trace=plan.get('face_trace')
    parts=[]
    def tags(values):return escape('、'.join(map(str,values)) or '无')
    if 'face_trace' in plan:
        import WorkbenchFaceTrace
        try:changes,revived=WorkbenchFaceTrace.details(trace,review['preparation'],plan['analysis'])
        except (ValueError,KeyError,TypeError,AttributeError):
            parts.append('<p>优化追溯数据不一致，面号对应关系待核。</p>')
        else:
            parts.append('<details><summary>优化前后面号 · 仅本次 NX 会话</summary>')
            for label,removed,added,changed,neighbours in changes:
                parts.append('<p>%s　不再出现 %s　新增 %s　同号面型或邻边变化 %s</p>'%(
                    label,tags(removed),tags(added),tags(changed)))
                if neighbours:parts.append('<p>同边邻面变化 %s　对应关系待核</p>'%tags(neighbours))
            if revived:parts.append('<p>优化后消失又出现的面号 %s　不能沿用原归属</p>'%tags(revived))
            parts.append('<p>同号仅供追踪。面合并、拆分和几何等价性需另核。当前分区使用分析后的面号。</p></details>')
    elif (review.get('preparation') or {}).get('changed'):
        parts.append('<p>缺优化前面号，优化前后对应关系待核。</p>')
    elif not review.get('preparation') and review.get('schema')=='xc.face_review/1':
        parts.append('<p>缺优化准备记录，优化前后面号待核。</p>')
    parts.append(_view_html(plan,m))
    if m['unassigned']:
        from WorkbenchFaceTrace import complete_sample_axes
        parts.append('<details><summary>初识未归属面 · 方向采样</summary>'
                     '<p>仅检查工件上离散点的遮挡。刀具可达性、刀路关联和实际切除量需分别复核。</p>')
        remaining=set(m['unassigned'])
        for group in review.get('surfaces',[]):
            current=remaining.intersection(group['face_tags'])
            if current:
                axis=group.get('axis','')
                text=axis if complete_sample_axes(axis) else axis+' · 六向采样待核'
                parts.append('<p>%s　面 %s　%s</p>'%(escape(group['label']),tags(sorted(current)),escape(text)))
                remaining-=current
        if remaining:parts.append('<p>缺方向采样记录，待核面 %s</p>'%tags(sorted(remaining)))
        parts.append('</details>')
    return ''.join(parts)


def html(plan,state,info):
    """Link a geometrical region only to retained operations with the same source id."""
    m=(plan.get('face_review') or {}).get('coverage')
    if not m:return ''
    selected={x['feature_id']:x for x in (plan.get('process_lookup') or {}).get('items',[])}
    parts=['<section><b>全部方向的特征与实际工序</b>']
    if state.get('multiside'):
        from WorkbenchCoverage import multiside_links
        operations=multiside_links(plan,state,info)
        if operations is None:
            operations={}
            parts.append('<p>分区清单或工序回执不一致，工序关联待核。</p>')
    else:
        operations=defaultdict(list)
        for r in state.get('rows',[]):
            for stage in r.get('native',[]):
                for e in stage.get('attempts',[]):
                    if e.get('retained') is True and e.get('name') in info['operations']:
                        operations[r['feature_id']].append(e['name'])
        for e in state.get('auxiliary',[]):
            if e.get('feature') and e.get('retained') is True and e.get('name') in info['operations']:
                operations[e['feature']].append(e['name'])
    for name,line in summary(m):
        if name in ('全部方向 · 几何识别','NX 建议覆盖','锥口方向','NX 建议待核','整件分区','主体方向','装夹范围','共享边界'):
            parts.append('<p>'+escape(name+'　'+line)+'</p>')
    if m['questions'] or m['unassigned'] or m['shared']:
        parts.append('<p>几何待核 · 未归属面 %s · 共享面 %s · 未定项 %s</p>'%tuple(
            escape(', '.join(map(str,m[k])) or '无') for k in ('unassigned','shared','questions')))
    parts.append(_trace_html(plan,m))
    if state.get('multiside'):
        from WorkbenchFixedReport import setup_label
        job=state['multiside']
        if job.get('custom'):parts.append('<p>'+escape(job['custom'])+'</p>')
        for label,tags in job.get('shell_groups',{}).items():
            key='SHELL_'+label
            parts.append('<p>初识未归属 → 外形补充分区 · %s · 面 %s · %s · %s</p>'%(
                escape(label),escape(str(tags)),escape('、'.join(operations.get(key,[]))),
                '区域记录标记双档已确认' if job.get('confirmed',{}).get(key) is True else '待核'))
        for fixture in job['fixtures']:
            method='同一支承转位' if fixture['axis']!=fixture['support'] else ('首装' if fixture['station']==1 else '另装找正')
            parts.append('<p>装夹 %d　刀轴 %s　支承方向 %s　%s</p>'%(
                fixture['station'],setup_label(fixture['axis']),setup_label(fixture['support']),method))
    if state.get('multiside',{}).get('strategy')=='opposed':
        parts.append('<p>以上保留首次识别结果。以下依据孔壁、台肩、入口锥面和背面出口合并判断。</p>')
        parts.extend('<p>'+escape(line)+'</p>' for line in opposed_completion(job))
        m=dict(m,records=opposed_records(m,job))
    traced=sum(bool(operations.get(r['id'])) for r in m['records'])
    parts.append('<p>已关联工序 %d / %d 项。工序关联、逐面采样与实际切除量分别复核。尺寸单位为 mm。</p>'%(
        traced,len(m['records'])))
    parts.append('<table><tr><th>序号</th><th>特征标识</th><th>特征及方向</th><th>尺寸和入口</th><th>当前工程</th><th>NX 面号</th></tr>')
    codes={v['id']:str(i) for i,v in enumerate(m['records'],1)}
    for row in m['records']:
        k=row['id'];item=selected.get(k,{})
        names=list(dict.fromkeys(operations.get(k,[])))
        note='、'.join(names) or '未关联单独工序'
        if names and any(n in info.get('warnings',{}) for n in names):note+=' · 有原生警告'
        if not names and item.get('level')=='P5' and k in info.get('held',()):
            note='未排刀路 · '+(item.get('suggestions') or item.get('limits') or ['待核'])[0]
        if names and k in info.get('held',()):note+=' · 未通过整件复核'
        description=row['description']
        if row['intersects']:description+=' · 相交序号 '+', '.join(codes[t] for t in row['intersects'])
        fields=[codes[k],k,row['label']+' / '+row['direction'],description,note,', '.join(map(str,row['face_tags']))]
        parts.append('<tr>'+''.join('<td>'+escape(s)+'</td>' for s in fields)+'</tr>')
    parts.append('</table>')
    if m['patterns']:
        parts.append('<p><b>等距孔阵列</b>　同一批孔的排列关系，不另计工序。</p>')
        for p in m['patterns']:
            parts.append('<div>'+escape('%s · 沿 %s，Ø%g，间距 %g · 序号 %s'%(
                p['direction'],p['along'],p['diameter_mm'],p['pitch_mm'],', '.join(codes[t] for t in p['members'])))+'</div>')
    parts.append('<details><summary>外形参考面与逐面查询记录</summary>')
    for ref in m['references']:
        parts.append('<div>'+escape('%s · 面 %d · 包围尺寸 %g × %g'%(ref['direction'],ref['tag'],*ref['span_mm']))+'</div>')
    for t in m['recovered_seeds']:
        parts.append('<div>面 %d 的单面查询失败，同组种子已覆盖该面，所属序号 %s。</div>'%(t,
                escape(', '.join(codes[v['id']] for v in m['records'] if t in v['face_tags']))))
    for err in plan['face_review']['errors']:parts.append('<div>'+escape(err)+'</div>')
    return ''.join(parts)+'</details></section>'
