"""Geometry-scoped, indexed prismatic work in the current NX workpiece."""
import math
import WorkbenchMachine as machine
import WorkbenchCatalogCutters as catalog
import WorkbenchP4 as p4

Z=machine.Z
BACK=machine.BACK
FLOORS={'rounded_rectangular_pocket','closed_pocket','open_pocket','rectangular_pocket'}
DRILLS={'through_bore','radial_through_bore','cone_bottom_bore'}
def require(test,text):
    if not test:raise ValueError(text)

def placements(context,axes,separate=()):
    model,flip=machine.settings(context)
    if not axes or tuple(axes[0])!=Z:return
    frames=[]
    supports=[]
    for a in axes:
        v=tuple(a)
        if len(v)!=3 or not all(math.isfinite(t)for t in v) or abs(math.hypot(*v)-1)>1.e-6:return
        if any(math.dist(v,k['axis'])<1.e-6 for k in frames):return
        plate=None if v in separate else next((k for k in supports if machine.reachable(context,v,k)),None)
        if plate is None:
            if v!=Z and not flip:return
            if max(map(abs,v))<1-1.e-6:
                if not machine.reachable(context,v,BACK):return
                plate=BACK
            else:plate=v
            if plate in supports:return
            supports.append(plate)
        frames.append(dict(axis=v,support=plate,station=supports.index(plate)+1))
    return sorted(frames,key=lambda k:k['station'])

def component(r):
    a=r.get('analysis')or {}
    q=r.get('process_lookup')or {}
    m=(r.get('face_review')or {}).get('coverage')or {}
    c=r.get('config') or {}
    block=(c.get('setup_binding') or {}).get('blank')or {}
    report=r.get('nx_feature_recognition')or {}
    if ('machine' not in (q.get('context') or {}) or not m or m.get('questions') or
        (q.get('tool_library') or {}).get('sha256')!=catalog.V9 or r.get('queue_edit_base') or c.get('face_policy')
        or a.get('units')!='mm' or report.get('status')!='ok' or not report.get('restored') or report.get('threads')
        or block.get('kind')!='auto_block' or abs(block['offsets']['NegativeZ'])>.00001
        or not all(0<=v<=1.00001 for v in block['offsets'].values())
        or c.get('automatic_hole_method','mixed')!='mixed' or c.get('automatic_rough_family','mixed')!='mixed'):return
    items=[v for v in q['items'] if v['level']!='REF']
    if (not items or any(v.get('thread_data') for v in items) or
        {v['feature_id']for v in items}!={x['id'] for x in m['records']} or len(items)!=len(m['records'])):return
    kinds={v['kind'] for v in items}
    if 'indexed_stepped_bore' in kinds and not m['unassigned']:
        return channel(r,items,{f['tag']:f for f in a['faces']})
    if kinds-FLOORS-DRILLS or 'radial_through_bore' not in kinds:return
    wall={f['tag']:f for f in a['faces']}
    holes=[]
    floors=[]
    large=[]
    for v in items:
        kind=v['kind'];dim=v['dimensions']
        if kind in FLOORS:
            if v['state']!='csv' or not v.get('stages') or not dim.get('seed_face_tags'):return
            if any(wall[f]['uf_type']!=22 or math.dist(wall[f]['normal'],Z)>1.e-6 for f in dim['seed_face_tags']):return
            floors.extend(dim['seed_face_tags'])
        elif kind in DRILLS:
            axis=tuple(dim.get('access_axis',Z))
            if kind=='radial_through_bore':
                if (dim.get('native_basis')!='nx_axis_and_end_planes' or axis[2]!=0 or len(v['face_tags'])!=1
                        or abs(dim['depth_mm']-dim['nx_envelope_mm'])>1.e-6):return
                if dim['diameter_mm']>=16:
                    large.append(v)
                    continue
            if dim['diameter_mm']<=0 or dim['diameter_mm']>10 or dim['depth_mm']<=0:return
            holes.append(v)
    if not holes:return
    side={tuple(v['dimensions']['access_axis'])for v in items if v['kind']=='radial_through_bore'}
    if not side or (large and len(side)>1) or (floors and (large or m['unassigned'])):return
    if m['unassigned']:
        # A web with an open shoulder and external corner breaks. Do not convert
        # concave cylinders, oblique holes or a freeform patch to outer stock.
        if not large or len(side)!=1:return
        for t in m['unassigned']:
            f=wall[t]
            if f['uf_type']==16 and f['sense']==1 and abs(f['direction'][2])<1.e-6:continue
            if f['uf_type']==22 and (abs(f['normal'][2])<1.e-6 or abs(f['normal'][2])>1-1.e-6):continue
            return
    elif not floors:return
    shell_groups={}
    for t in m['unassigned']:
        f=wall[t]
        if f['uf_type']==16:label='外凸圆弧'
        elif abs(f['normal'][2])>.999999:label='台肩底面'
        elif max(map(abs,f['normal']))<.999999:label='外缘斜面'
        elif abs(sum(x*y for x,y in zip(f['normal'],next(iter(side)))))>.999999:label='腹板面'
        else:label='外轮廓侧壁'
        shell_groups.setdefault(label,[]).append(t)
    axes=[Z]+sorted(side)
    job=dict(strategy='prismatic',items=items,holes=holes,large=large,floors=floors,
             shell=list(m['unassigned']),shell_groups=shell_groups)
    return plan_stations(r,job,axes)

def plan_stations(r,job,axes):
    import WorkbenchAccess as access
    ctx=r['process_lookup']['context']
    wall={f['tag']:f for f in r['analysis']['faces']}
    separate=set()
    sections={}
    try:
        for _,seg,stages in hole_jobs(r,job,wall):
            a=tuple(seg['axis'])
            if a[2] or not machine.reachable(ctx,a,Z):continue
            for sg,_,tool,depth in stages:
                key=tool['selected_id']
                if key not in sections:sections[key]=access.assembly(tool)['holder_sections']
                dims=tool['dimensions_mm']
                gap=access.margin(a,sg['center'],depth,dims['D'],dims['FL'],sections[key],r['analysis']['bounds'],Z)
                if gap<=.001:separate.add(a)
    except (ValueError,KeyError):return
    frames=placements(ctx,axes,separate)
    if frames:
        job.update(axes=[f['axis']for f in frames],fixtures=frames,separate=sorted(separate))
        return job

def cutter(mills,d):
    matches=[v for v in mills if v['sourcekind']=='flat' and v['name']=='D%d-精'%d and
             abs(v['dimensions_mm']['D']-d)<1.e-6 and v['dimensions_mm']['R']==0 and
             v['selected_id'].startswith(catalog.V9+':')]
    require(len(matches)==1,'找不到唯一的 V9 平底刀 D%d'%d)
    return matches[0]

def drill(db,d,depth,angle=None):
    picks=[]
    for t in db['tools']:
        if t['family']!='drill' or t['reasons'] or t['sha256']!=db['sha256']:continue
        if abs(t['dimensions_mm']['D']-d)>1.e-6 or t['fields']['2B8']['value']!=2:continue
        a=t['fields']['230']['value']
        # CAD often carries a rounded apex height. Compare linear error at
        # full diameter, not the rounded angle. Never deepen the CAD tip.
        if angle and (abs(a-angle)>.1 or abs(.5*d*(1/math.tan(math.radians(a/2))-1/math.tan(math.radians(angle/2))))>.003):continue
        if a not in (118.,120.,140.):continue
        tip=d*.5/math.tan(math.radians(a*.5))
        if depth+tip+.2<t['dimensions_mm']['FL']:picks.append((t['index'],t,tip,a))
    if picks:
        _,t,tip,a=min(picks,key=lambda v:v[0])
        return dict(t,sourcekind='drill',point_angle=a),tip
    if angle and db['sha256']==catalog.V9:return drill(catalog.supplement_drills(),d,depth,angle)
    if not angle and abs(d-5)<1.e-6 and 32<depth<74:
        return catalog.spec('8712500'),2.5/math.tan(math.radians(70))
    if not angle and abs(d-6)<1.e-6 and 34<depth<115:
        return catalog.spec('8706600'),3/math.tan(math.radians(70))
    raise ValueError('未匹配合适刃长与顶角的钻头 Ø%g 深 %g'%(d,depth))

def channel(r,items,wall):
    """Parallel blind galleries milled before their transverse openings."""
    types={v['kind']for v in items}
    if not {'indexed_stepped_bore','interrupted_through_bore'}<=types:return
    if types-{'indexed_stepped_bore','interrupted_through_bore','indexed_cone_bore',
              'intersecting_cone_bore','cone_bottom_bore','filleted_slot','exterior_inclined_plane'}:return
    axes=[Z]
    through=set()
    longitudinal=set()
    holes=[]
    floors=[]
    for v in items:
        k=v['kind'];d=v['dimensions']
        a=tuple(d.get('access_axis',Z))
        if k=='exterior_inclined_plane':
            if d.get('native_basis')!='uf_exterior_incline' or abs(a[1])>1.e-7:return
            continue
        if k=='filleted_slot':
            if d.get('native_basis')!='horizontal_bottom_cylinder' or d['bottom_radius_mm']<3:return
            floors.extend(d['seed_face_tags'])
            continue
        if k!='cone_bottom_bore':
            if d.get('native_basis')!='nx_directional_bore' or max(map(abs,a))!=1:return
            if abs(d['depth_mm']-d['nx_envelope_mm'])>1.e-5:return
        if k=='indexed_stepped_bore':
            if (abs(a[0])!=1 or not d.get('crossing_face_tags') or len(d.get('bottom_face_tags',[]))!=1 or
                len(d.get('cone_face_tags',[]))!=1 or abs(d['second_diameter_mm']-8)>.0001 or
                abs(d['diameter_mm']-8.8)>.0001 or not 16<d['shoulder_depth_mm']<30 or
                not d['second_start_mm']+4<d['depth_mm']<380):return
            longitudinal.add(a)
        if k=='interrupted_through_bore':
            if a!=(0,1,0) or d['entry_face_tag']==d['exit_face_tag']:return
            through.add(a)
        holes.append(v)
    if not floors or not through or len(longitudinal)!=1:return
    side=next(iter(through))
    axes.extend(sorted(longitudinal))
    axes.extend(sorted({tuple(v['dimensions'].get('access_axis',Z)) for v in holes}-{*axes,BACK,side}))
    rear=tuple(-x for x in side)
    top=[tag for tag,f in wall.items() if f['uf_type']==22 and math.dist(f['normal'],Z)<.00001
         and abs(f['bounds'][2]-r['analysis']['bounds'][5])<.00001]
    rear_faces=[tag for tag,f in wall.items() if f['uf_type']==22 and math.dist(f['normal'],rear)<.00001
                and abs(f['bounds'][1]-r['analysis']['bounds'][1])<.00001]
    if not top or len(rear_faces)!=1 or rear in axes:return
    axes.extend([rear,side])
    if any(v['dimensions'].get('access_axis')==list(BACK) for v in holes):axes.append(BACK)
    job=dict(strategy='channel',items=items,holes=holes,large=[],floors=floors,shell=[],side=side,top=top,rear=rear,rear_faces=rear_faces,
             custom='Ø8 平底单刃深孔钻为定制包络，导向、冷却、刀杆与转速待实物核对')
    return plan_stations(r,job,axes)

def gallery(d,faces,db,spot):
    a=d['access_axis'];o=d['entry_center_mm']
    length=d['depth_mm']
    def end(tag):
        box=faces[tag]['bounds']
        return sorted((o[0]-box[i])*a[0] for i in (0,3))
    shoulders=[t for t in d['seed_face_tags'] if abs(faces[t]['radius']*2-d['diameter_mm'])<.0001]
    first,=shoulders
    main=min(set(d['seed_face_tags'])-set(shoulders),key=lambda t:end(t)[0])
    edge=d['shoulder_depth_mm']
    start=d['second_start_mm']
    cone,=d['cone_face_tags']
    bottom,=d['bottom_face_tags']
    require(math.dist(end(first),(0,edge))<.0001 and abs(end(main)[0]-start)<.0001
            and math.dist(end(cone),(edge,start))<.0001 and math.dist(end(bottom),(length,length))<.0001
            and math.dist(faces[bottom]['normal'],a)<.0001 and abs(start-edge-.4/math.tan(math.radians(59)))<.0001,
            '台阶或平底孔段不连续')
    def seg(tag,dia,h):
        return dict(face_tag=tag,center=o,axis=a,diameter=dia,depth=h)
    pilot,tip=drill(db,8.,12.)
    return [(seg(first,8.8,edge),'SPOT_DRILLING',spot,1.),
            (seg(first,8.,12.),'DRILLING',pilot,12.+tip),
            # NX measures a same-diameter continuation from the pilot
            # cylinder end. Keep the independent CLSF target at the mouth.
            (dict(seg(first,8.,length),pilot_cylinder_mm=12.),'DRILLING',catalog.spec('CUSTOM_FLAT_D8'),length),
            (seg(first,8.8,edge),'COUNTERBORING',catalog.spec('A0028_8'),edge+4.4/math.tan(math.radians(59)))]

def hole_jobs(r,job,faces):
    import xc_hole_tools as ht
    db=ht.catalog(r['process_lookup']['tool_library']['path'])
    require(db['sha256']==catalog.V9,'刀库已改动')
    result=[]
    spot=catalog.spec('9007230060000')
    for v in job['holes']:
        d=v['dimensions'];kind=v['kind']
        if kind=='indexed_stepped_bore':
            steps=gallery(d,faces,db,spot)
            result.append((v,steps[0][0],steps))
            continue
        seg,=p4.cylinders(dict(info=faces),v)
        h=seg['depth'];diam=seg['diameter']
        angle=None
        if kind=='cone_bottom_bore':
            tag,=d['cone_face_tags']
            cone=faces[tag]
            height=cone['bounds'][5]-cone['bounds'][2]
            require(height>0 and abs(cone['bounds'][5]-seg['center'][2]+h)<1.e-5,'锥底连续性待核')
            angle=math.degrees(2*cone['radius2'])
            require(abs(height-diam*.5/math.tan(math.radians(angle*.5)))<.003,'锥面高度超差')
        elif kind in ('indexed_cone_bore','intersecting_cone_bore'):
            angle=d['point_angle_deg']
            h=d['cylinder_length_mm']
            height=d['depth_mm']-h
            require(abs(height-diam*.5/math.tan(math.radians(angle*.5)))<.0001,'锥高不符')
        tool,tip=drill(db,diam,h,angle)
        if angle:
            seg['cone_height_error_mm']=tip-height
        end=h+min(tip,height) if angle else h+tip+.15
        # Try a verified longer tool only if the V9 assembly cannot
        # index without a holder/plate overlap at the final drill depth.
        axis=tuple(seg['axis'])
        if kind=='radial_through_bore' and machine.reachable(r['process_lookup']['context'],axis,Z):
            import WorkbenchAccess as access
            def margin(t,z):
                values=t['dimensions_mm']
                return access.margin(axis,seg['center'],z,diam,values['FL'],
                    access.assembly(t)['holder_sections'],r['analysis']['bounds'],Z)
            if margin(tool,end)<=.001:
                for code in ('8712500','8706600'):
                    option=catalog.spec(code)
                    if abs(option['dimensions_mm']['D']-diam)>1.e-6:continue
                    reach=h+diam*.5/math.tan(math.radians(.5*option['point_angle']))+.15
                    if reach+.2<option['dimensions_mm']['FL'] and h<=diam*(15 if code=='8712500' else 20) and margin(option,reach)>.001:
                        tool,end=option,reach
                        break
        result.append((v,seg,[(seg,'SPOT_DRILLING',spot,min(1.,.35*diam)),(seg,'DRILLING',tool,end)]))
    return result

def sequence(r,job,state,nx):
    import WorkbenchOriginal as original
    import xc_part_source_native as source
    from pathlib import Path
    import json
    db=json.loads((Path(source.__file__).parent/'reports/xc534_native_templates.json').read_bytes())
    ref=r['process_lookup']['tool_library']
    mills=p4.mills(ref)
    cuts=[cutter(mills,d) for d in ((6,) if job['strategy']=='channel' else (6,2))]
    job['cuts']={t['name']:t for t in cuts}
    faces={f['tag']:f for f in r['analysis']['faces']}
    schedule=[]
    for i,(v,seg,steps) in enumerate(hole_jobs(r,job,faces),1):
        axis=tuple(seg['axis'])
        row=dict(feature_id=v['feature_id'],kind=v['kind'],axis=axis,face_tags=v['face_tags'],
                 rule='INDEXED_'+v['kind'],native=[],dimensions=v['dimensions'],segments=[seg],stages=[],tools=[])
        state['rows'].append(row)
        for j,(sg,sub,t,depth)in enumerate(steps,1):
            require(not t['selected_id'].startswith('virtual:') and 0<depth<t['dimensions_mm']['FL'],'钻削刀具或刃长不适用')
            title={'SPOT_DRILLING':'定心','DRILLING':'钻孔','COUNTERBORING':'扩孔至台肩'}[sub]
            stage=dict(template='ms_cam_hole',title=title,subtype=sub,native_sha256=db['ms_cam_hole']['sha256'],nx_subtype=True)
            a=dict(name='SRC_DR_%03d_%d'%(i,j),stage=stage,index=j,attempts=[])
            row['stages'].append(stage)
            row['native'].append(a)
            target=dict(sg,depth=depth,feature_drill=True)
            a['targets']=[dict(tool=t,segment=dict(target),feature_drill=True)]
            schedule.append((row,a,t,target))
    state['catalog']=original.register(nx,state['rows'])
    job['ports']=[dict(feature_id=v['feature_id'],axis=v['dimensions']['access_axis'],center=v['dimensions']['entry_center_mm'],
                        diameter=v['dimensions']['diameter_mm'],exit_mm=v['dimensions']['depth_mm']+.15)for v in job['large']]
    return sorted(schedule,key=lambda x:(x[1]['index'],x[2]['selected_id'],x[3]['center']))

def regions(job,axis,mill,intermediate):
    if axis==Z:
        mill('SRC_FRONT','D6-精',tags=job.get('top',()))
        seen=intermediate()
        job['initial_faces']=sorted(seen)
        targets=[t for v in job['items'] if v['kind']in FLOORS and seen.intersection(v['face_tags'])
                 for t in v['dimensions']['seed_face_tags']]
        if targets:mill('REST_LANDS','D2-精',tags=targets)
    elif job.get('rear')==axis:
        mill('SRC_BACK','D6-精',tags=job['rear_faces'])
    elif job.get('side')==axis:
        # Avoid cutting a rounded floor as stair steps along its radius.
        # Traverse parallel to the cylindrical generators on the second pass.
        mill('SRC_SIDE','D6-精')
    elif job['large'] or job['shell']:
        mill('SRC_SIDE','D6-精')
        if set(job['shell']).intersection(job['initial_faces']):
            mill('REST_LANDS','D2-精')

def preview(job,axis):
    if axis==Z:yield '顶面找平' if job.get('top') else '首面开粗','V9 D6 精铣刀'
    if job.get('rear')==axis:yield '背面找平','D6 · 横孔出口面'
    if job.get('side')==axis:yield '横向轮廓','圆底槽与端部斜面 · D6'
    if axis==Z and job.get('floors') and job['strategy']=='prismatic':
        yield '根据 IPW 清根','复核型腔底面 · D2'
    if axis!=Z and (job['large'] or job['shell']):
        yield '侧向加工','开粗与铣通大孔 · D6，按余量用 D2 清根'
    from collections import Counter
    kinds=Counter((v['label'],round(v['dimensions']['diameter_mm'],4),v['kind']) for v in job['holes']
                  if tuple(v['dimensions'].get('access_axis',Z))==axis)
    for (label,d,k),n in kinds.items():
        path='定心、导向、平底深钻、扩口' if k=='indexed_stepped_bore' else '定心、钻穿' if 'through' in k else '定心、钻至锥底'
        yield '%s × %d'%(label,n),'Ø%g · %s'%(d,path)

def links(job,item,names):
    if item['kind'] in ('filleted_slot','exterior_inclined_plane'):return ['SRC_SIDE']
    if item['kind']in FLOORS:return [k for k in ('SRC_FRONT','REST_LANDS')if k in names]
    if item in job['large']:return ['SRC_SIDE']
    return []

def station_report(state,checks):
    from WorkbenchCurrent import source_entries
    from WorkbenchFixedReport import setup_label
    job=state['multiside']
    m=state['index_measurement']
    names=state['operations']
    actual=dict(zip(names,zip(m['tool_tags'],m['geometry_tags'],m['minutes'],strict=True),strict=True))
    entries={e['name']:e for e in source_entries(state)}
    raw=state[state['final_verification']]['motion']['operations']
    groups=[];order=[];guards={}
    lines=['<section><b>原生工序分组与支承复核</b>']
    for f in job['fixtures']:
        ops=[n for n in names if tuple(entries[n]['axis'])==tuple(f['axis'])]
        require(ops and len({actual[n][1] for n in ops})==1,'局部坐标系不一致')
        order.extend(ops)
        tag=f['guard_tag']
        require(guards.setdefault(f['station'],tag)==tag,'同工位底板不一致')
        ok=0
        for n in ops:
            require(entries[n]['guard_tag']==tag and math.dist(raw[n]['axis'],f['axis'])<1.e-6,'工位绑定异常')
            if checks[n].get('verified') and checks[n].get('guard_tags')==[tag] and raw[n]['clear']:ok+=1
            elif checks[n].get('verified'):raise ValueError('独立复查与实际装夹不一致 '+n)
        times=[actual[n][2]for n in ops]
        changes=sum(actual[u][0]!=actual[v][0]for u,v in zip(ops,ops[1:]))
        groups.append(dict(**f,operations=ops,replayed=ok,minutes=sum(times)if all(times)else None,changes=changes))
        lines.append('<p>第 %d 次装夹 · %s · 底板 %d · 复查 %d / %d 道 · 组内换刀 %d 次</p>'%(
            f['station'],setup_label(f['axis']),tag,ok,len(ops),changes))
    require(order==names and len(set(guards.values()))==len(guards),'程序顺序或装夹组不一致')
    lines.append('<p>几何与 NX 原生模板组合试算，未逐行执行原表。仅模拟底板，未验证转位、实际夹具和定位精度。</p></section>')
    return groups,''.join(lines)
