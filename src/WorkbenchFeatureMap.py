"""Review the optimized solid. References and NX suggestions never authorize a cut."""
from collections import Counter,defaultdict
from html import escape
import math


def axis(v):
    if not isinstance(v,(tuple,list)) or len(v)!=3 or not all(
            isinstance(x,(float,int)) and math.isfinite(x) for x in v) or abs(math.hypot(*v)-1)>1.e-6:
        return ''
    for i,k in enumerate('XYZ'):
        if abs(abs(v[i])-1)<1.e-8:return ('+' if v[i]>0 else '-')+k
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


def build(plan):
    a=plan['analysis'];fr=plan['face_review'];nr=plan.get('nx_feature_recognition',{})
    faces={f['tag']:f for f in a['faces']};tags=set(faces)
    if fr['body_tag']!=a['body_tag'] or len(tags)!=len(a['faces']):raise ValueError('特征复核实体或面标识不一致')
    geo=(plan.get('feature_coverage') or {}).get('geometry_review',{})
    inv=nr.get('face_inventory',{})
    refs=set(inv.get('reference_faces',[]))
    unproven=set(geo.get('unresolved_ids',[]))
    selectors=set(geo.get('selector_ids',[]))
    extra={x['feature_id']:x for x in geo.get('details',[])}
    codes={'rounded_rectangular_pocket':'圆角矩形型腔','open_pocket':'开放型腔','planar_region':'平面区域',
           'closed_pocket':'封闭型腔','through_capsule_slot':'通腰槽','capsule_slot':'腰型槽',
           'cone_bottom_bore':'锥底盲孔','blind_bore':'盲孔','through_bore':'通孔','filleted_slot':'槽底带圆角的直槽'}
    links=defaultdict(set);records=[];centers=[];cross={};questions=set()
    holes={}
    if a.get('edges') and any(it['kind']=='countersunk_through_bore' for it in plan.get('template_matches',[])):
        from xc_nx_regions import Body
        from xc_multiview import sink_groups
        holes={frozenset(ts):d for kind,ts,d in sink_groups(Body(a)) if kind=='mv_sink_through'}
    codes['countersunk_through_bore']='锥口通孔'
    for it in plan.get('template_matches',[]):
        key=it['feature_id'];kind=it['kind'];d=it.get('descriptor',{})
        ids=set(it.get('face_tags',[]))
        if key in selectors:continue
        if (key in unproven or kind.startswith('unknown') or not ids or not ids<=tags or not geo):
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
        records.append(row)
        if it.get('role')=='hole':centers.append((row,point,d))
        for t in ids:links[t].add(key)
        cross[key]=set(d.get('crossing_face_tags',[]))
    remaining=set(geo.get('other_setup_faces',[]))
    if remaining:
        from WorkbenchRegions import side_relief_shape,enclosed_side_shape
        candidates={'open_pocket':(side_relief_shape,'侧向开口倒扣'),
                    'planar_region':(enclosed_side_shape,'侧向封闭轮廓倒扣')}
        source={v['feature_id']:v for v in plan.get('template_matches',[])}
        for row in records:
            if row['kind'] not in candidates:continue
            identify,title=candidates[row['kind']]
            it=source[row['id']]
            if not it.get('descriptor') or not set(it['descriptor'].get('seed_face_tags',[]))<=set(it['face_tags']):continue
            slot=identify(dict(it,dimensions=it['descriptor']),faces,a['bounds'])
            if not slot:continue
            old=set(row['face_tags'])
            new=set(slot['tags'])
            added=new-old
            if not added or not added<=remaining.intersection(inv.get('other_direction_only',[])):continue
            if any(links.get(t,set())-{row['id']} for t in new):continue
            if not all(outer(faces[t],a['bounds']) for t in old-new):continue
            for t in old-new:
                links[t].discard(row['id'])
                if not links[t]:del links[t]
                refs.add(t)
            for t in added:links[t].add(row['id'])
            remaining-=added
            row.update(label=title,direction=axis(slot['axis']),face_tags=sorted(new),
                       description='深 %g · 高 %g'%(slot['depth'],slot['height']))
    for row in records:
        hits={x for tag in cross[row['id']] for x in links.get(tag,())}
        row['intersects']=sorted(x for x in hits if x!=row['id'] and
                                cross.get(x,set()).intersection(row['face_tags']))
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
    for g in fr['groups']:
        region=set(g['face_tags']);seeds=set(g['seeds'])
        if g.get('inconsistent') or not region<=tags or not seeds-failed or not seeds<=region:continue
        observed.update(region)
        if not failed.intersection(region):continue
        for t in failed.intersection(region):
            if len(links.get(t,()))==1 and any(region<=set(row['face_tags']) and row['id'] in links[t]
                                              for row in records):
                recovered.add(t)
    return dict(records=records,references=reference,patterns=patterns(centers),total_faces=len(tags),
                feature_faces=len(links),suggested_faces=len(observed),recovered_seeds=sorted(recovered),
                unassigned=sorted(tags-covered),shared=sorted(k for k,v in links.items() if len(v)>1),
                questions=sorted(questions),native_review=bool(nr.get('status')!='ok' or not nr.get('restored')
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
        if len(r['intersects'])>1:rows.append((r['label'],'与 %d 个其他特征相交'%len(r['intersects'])))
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
    lines=['正反面合并 %d 项 · %d 项关联刀路 · %d 项两档采样未见偏差'%(
        len(ids),sum(bool(links.get(i))for i in ids),sum(job['confirmed'].get(i,False)for i in ids)),
        '入口至出口复核 %d 孔 · 正面型腔与反面台阶共用一份毛坯'%len(job['large'])]
    if job.get('bulk'):
        b=job['bulk']
        lines.append('%s 留 %.3g mm → %s 精修 · 底孔优先钻削 %d 处'%(b['rough'],b['allowance'],b['finish'],len(job['port_routes'])))
        if job['trial_rates']:lines.append('V9 参考工时试算 · 未核实材料、进刀能力和库存，禁止直接上机')
    refs=job.get('reference_checks',[])
    if refs:lines.append('基准面 %d / %d 双档采样未见偏差 · 不另计工序'%(sum(x['clear']for x in refs),len(refs)))
    if job['marks']:lines.append('浅凹区 %d 处 · 其中锐角 %d 处 · 目录刀具与刻字精度待核实'%(len(job['marks']),len(job.get('sharp_marks',[]))))
    if job.get('oblique_review'):
        checked=job.get('edge_review',{}).get('oblique_ok')
        lines.append('极窄面 %d 处 · '%len(job['oblique_review'])+('原法向与斜向已复核' if checked else '采用斜向测点，需单独核对'))
    return lines


def html(plan,state,info):
    """Link a geometrical region only to retained operations with the same source id."""
    m=(plan.get('face_review') or {}).get('coverage')
    if not m:return ''
    selected={x['feature_id']:x for x in (plan.get('process_lookup') or {}).get('items',[])}
    operations=defaultdict(list)
    for r in state.get('rows',[]):
        for stage in r.get('native',[]):
            for e in stage.get('attempts',[]):
                if e.get('retained') and e.get('name') in info['operations']:
                    operations[r['feature_id']].append(e['name'])
    for e in state.get('auxiliary',[]):
        if e.get('feature') and e.get('retained') and e.get('name') in info['operations']:
            operations[e['feature']].append(e['name'])
    for fid,names in state.get('multiside',{}).get('links',{}).items():
        operations[fid].extend(n for n in names if n in info['operations'])
    parts=['<section><b>全部方向的特征与实际工序</b>']
    for name,line in summary(m):
        if name in ('全部方向 · 几何识别','NX 建议覆盖','锥口方向','NX 建议待核','整件分区','主体方向','装夹范围','共享边界'):
            parts.append('<p>'+escape(name+'　'+line)+'</p>')
    if m['questions'] or m['unassigned'] or m['shared']:
        parts.append('<p>几何待核 · 未归属面 %s · 共享面 %s · 未定项 %s</p>'%tuple(
            escape(', '.join(map(str,m[k])) or '无') for k in ('unassigned','shared','questions')))
    if state.get('multiside'):
        from WorkbenchFixedReport import setup_label
        job=state['multiside']
        if job.get('custom'):parts.append('<p>'+escape(job['custom'])+'</p>')
        for label,tags in job.get('shell_groups',{}).items():
            key='SHELL_'+label
            parts.append('<p>初识未归属 → 外形补充分区 · %s · 面 %s · %s · %s</p>'%(
                escape(label),escape(str(tags)),escape('、'.join(operations.get(key,[]))),
                '双档采样通过' if job['confirmed'][key] else '待核'))
        for fixture in job['fixtures']:
            method='同一支承转位' if fixture['axis']!=fixture['support'] else ('首装' if fixture['station']==1 else '另装找正')
            parts.append('<p>装夹 %d　刀轴 %s　支承方向 %s　%s</p>'%(
                fixture['station'],setup_label(fixture['axis']),setup_label(fixture['support']),method))
    if state.get('multiside',{}).get('strategy')=='opposed':
        parts.append('<p>以上保留首次识别结果。以下依据孔壁、台肩、入口锥面和背面出口合并判断。</p>')
        parts.extend('<p>'+escape(line)+'</p>' for line in opposed_completion(job))
        m=dict(m,records=opposed_records(m,job))
    traced=sum(bool(operations.get(r['id'])) for r in m['records'])
    parts.append('<p>已直接关联工序 %d / %d 项。共用的毛坯、区域加工与补加工另计。未关联不等于漏识别。尺寸单位为 mm。</p>'%(
        traced,len(m['records'])))
    parts.append('<table><tr><th>序号</th><th>特征及方向</th><th>尺寸和入口</th><th>当前工程</th><th>NX 面号</th></tr>')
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
        fields=[codes[k],row['label']+' / '+row['direction'],description,note,', '.join(map(str,row['face_tags']))]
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
