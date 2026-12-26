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
    if ('machine' not in (q.get('context') or {}) or not m or
        (q.get('tool_library') or {}).get('sha256')!=catalog.V9 or r.get('queue_edit_base') or c.get('face_policy')
        or a.get('units')!='mm' or report.get('status')!='ok' or not report.get('restored') or report.get('threads')
        or block.get('kind')!='auto_block' or abs(block['offsets']['NegativeZ'])>.00001
        or not all(0<=v<=1.00001 for v in block['offsets'].values())
        or c.get('automatic_hole_method','mixed')!='mixed' or c.get('automatic_rough_family','mixed')!='mixed'):return
    items=[v for v in q['items'] if v['level']!='REF']
    if m.get('questions') or any(v['kind']=='stepped_through_bore' for v in items):
        if not items or any(v.get('thread_data') for v in items):return
        ids={v['feature_id']for v in items}
        if ids!={x['id'] for x in m['records']}|set(m.get('questions',[])) or len(ids)!=len(items):return
        try:return opposed(r,items,m)
        except (KeyError,TypeError,ValueError,IndexError):return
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


def mouth_port(v,faces,edges,top):
    """Trace closed coaxial rings from the stock face to a rear exit plane."""
    d=v['dimensions']
    segs=d['axial_segments']
    if len(segs)!=(1 if v['kind']=='countersunk_through_bore' else 2):return
    if len(set(d['seed_face_tags']))!=len(segs) or {s['face_tag']for s in segs}!=set(d['seed_face_tags']):return
    xy=faces[segs[0]['face_tag']]['point'][:2]
    def ends(tag,typ):
        f=faces[tag]
        if (f['uf_type']!=typ or f['sense']!=-1 or abs(f['direction'][2])<.999999
                or len(f['edge_tags'])!=2 or math.dist(xy,f['point'][:2])>1.e-5):return
        rings=[]
        for k in f['edge_tags']:
            e=edges[k];arc=e.get('arc_geometry')
            if (not arc or abs(abs(arc['sweep_radians'])-2*math.pi)>1.e-5 or abs(arc['axis'][2])<.999999
                    or math.dist(arc['center'][:2],xy)>1.e-5 or tag not in e['face_tags']
                    or len(set(e['face_tags']))!=2):return
            other,=set(e['face_tags'])-{tag}
            rings.append((arc['center'][2],2*arc['radius'],other))
        return sorted(rings,reverse=True)
    previous=None
    for j,s in enumerate(segs):
        t=s['face_tag']
        pair=ends(t,16)
        if not pair:return
        (z,diam,up),(end,bore,down)=pair
        if (max(abs(z-s['top_z']),abs(end-s['bottom_z']),abs(diam-bore),abs(diam-s['diameter']))>1.e-5
                or z<=end or diam<2.6 or diam>16):return
        if previous is None:
            cone=up
            rim=ends(cone,17)
            if not rim or abs(faces[cone]['radius2']-math.pi/4)>1.e-5:return
            (entry,outer,front),(neck,small,inner)=rim
            if (inner!=t or abs(neck-z)>1.e-5 or abs(small-diam)>1.e-5 or abs(entry-top)>1.e-5
                    or not 0<entry-z<=1.00001 or abs(outer-diam-2*(entry-z))>1.e-5
                    or faces[front]['uf_type']!=22 or math.dist(faces[front]['normal'],Z)>1.e-5):return
        elif (up!=previous or [up]!=d['shoulder_face_tags'] or faces[up]['uf_type']!=22 or
              len(faces[up]['edge_tags'])!=2 or math.dist(faces[up]['normal'],Z)>1.e-5
              or abs(z-prev_end)>1.e-5 or diam>=prev_diam):return
        previous,prev_end,prev_diam=down,end,diam
    if (faces[down]['uf_type']!=22 or math.dist(faces[down]['normal'],BACK)>1.e-5 or
            abs(faces[down]['point'][2]-end)>1.e-5 or abs(d['diameter_mm']-diam)>1.e-5):return
    if set(v['face_tags'])-{cone,*d['seed_face_tags'],*d['shoulder_face_tags']}:return
    return dict(v,kind='stepped_through_bore' if len(segs)==2 else v['kind'],
                label='带倒角台阶通孔' if len(segs)==2 else '带倒角通孔',
                face_tags=sorted(set(v['face_tags'])|{cone}),
                dimensions=dict(d,access_axis=list(Z),entry_center_mm=xy+[entry],exit_face_tag=down,
                                cone_face_tags=[cone],depth_mm=entry-end,native_basis='full_ring_chain'))

def opposed_partition(a,m,job):
    """Assign each face once after the full rings are proven. Keep raw evidence intact."""
    from WorkbenchFeatureMap import outer
    faces={f['tag']:f for f in a['faces']}
    primary=[t for item in job['items'] for t in item['face_tags']]
    require(len(faces)==len(a['faces'])==m['total_faces'] and
            all(item['face_tags'] for item in job['items']) and len(set(primary))==len(primary),
            '正反面特征缺少实体面或有重复归属')
    owned=set(primary)
    pending=set(m['unassigned'])
    proven={t for port in job['large'] if port['dimensions'].get('native_basis')=='full_ring_chain'
            for t in port['face_tags']}
    require(len(pending)==len(m['unassigned']) and (owned & pending)<=proven,'非孔口面归属冲突')
    pending-=owned
    refs={}
    for ref in m['references']:
        t=ref['tag']
        direction=outer(faces[t],a['bounds'])
        require(direction and ref['direction']==direction and t not in refs,'基准面方向或归属异常')
        refs[t]=direction
    require(not (refs.keys() & (owned|pending)) and (owned|pending|refs.keys())==set(faces),
            '正反面分区与外侧基准面未完整覆盖实体')
    job['references']=[dict(tag=t,direction=refs[t]) for t in sorted(refs)]
    job['shell']=sorted(pending)
    return pending


def sharp_floors(tags,faces,edges):
    """Bound the fillet left by a flat cutter in a planar corner made of two lines."""
    from collections import defaultdict
    import math
    sharp=[]
    for t in tags:
        legs=defaultdict(list)
        for eid in faces[t]['edge_tags']:
            e=edges[eid]
            if not e.get('linear') or len(e.get('vertices',[]))!=2:continue
            a,b=e['vertices'];l=math.dist(a,b)
            if l<.05:continue
            for p,q in ((a,b),(b,a)):
                legs[tuple(round(x,5) for x in p)].append([(y-x)/l for x,y in zip(p,q)])
        for pair in legs.values():
            if len(pair)!=2:continue
            # Treat convex corners conservatively until cut-area geometry is verified.
            sine=math.dist(*pair)/2
            if sine<.1/(.1+.06-.005):
                sharp.append(t)
                break
    return sorted(sharp)


def removal_plan(faces,job,mills,cfg,bounds):
    """Rank stock cutters by a pass-length proxy, not by the tool's name.

    This is a conservative shortlist for V9 opposed work, not a proof of
    accessibility. Workpiece checking and the actual intermediate IPW decide
    which areas need a further cut. X/Y spans only bound available width.
    """
    reserve=float(cfg['finish_allowance'])
    require(.05<=reserve<=.5,'双面留量超出已验证试算范围，需复核')
    sx,sy,h=[bounds[i+3]-bounds[i] for i in range(3)]
    reach=h+cfg['stock_top']
    zones=[(max(sx,sy),min(sx,sy),cfg['stock_top'])]
    for tag in job['floors']+job['rear_faces']:
        box=faces[tag]['bounds']
        width,length=sorted(box[i+3]-box[i] for i in (0,1))
        depth=bounds[5]-box[2] if tag in job['floors'] else box[2]-bounds[2]
        if min(width,length,depth)>0:zones.append((length,width,depth))
    options=[]
    for d in (6,8,10):
        picks=[t for t in mills if t['sourcekind']=='flat' and t['name']=='D%d-粗'%d
               and t['selected_id'].startswith(catalog.V9+':')
               and abs(t['dimensions_mm']['D']-d)<1.e-6 and t['dimensions_mm']['R']==0
               and reach<=t['dimensions_mm']['FL']<=t['dimensions_mm']['L']]
        if len(picks)!=1:continue
        # Reserve an extra radial lead on closed floors. Avoid forcing a large
        # bulk cutter into a narrow feature simply to save passes on the top.
        if any(width<1.5*d+2*reserve for _,width,_ in zones[1:1+len(job['floors'])]):continue
        step=min(float(cfg['stepover']),d*.5)
        require(step>0,'开粗步距无效')
        ap=d*.5
        length=sum((l+d)*max(1,math.ceil((w-d)/step)+1)*math.ceil(depth/ap)
                   for l,w,depth in zones if depth>0)
        options.append((length,d,picks[0],ap))
    require(options,'没有符合开粗范围和刃长的刀具')
    distance,_,tool,ap=min(options)
    return tool,dict(rough=tool['name'],finish='D6-精',allowance=reserve,stepdown=ap,
                     estimates_mm={t['name']:round(cost,3) for cost,_,t,_ in options})


def simulation_rates(cutter,cfg):
    """Stationary NX timing comparison only. Preserve non-default feed sets."""
    keys=('spindle_rpm','cut_feed','approach_feed','retract_feed')
    if tuple(cfg.get(k) for k in keys)!=(3000.,600.,150.,600.):return {}
    # Reference envelope for this V9 flat-mill family. Do not propagate the
    # high-feed adaptive example to a cavity path or to a micro end mill.
    rpm_feed={'D10-粗':(8000.,2000.),'D6-精':(6000.,1000.),'D2-精':(9000.,1000.)}
    if cutter not in rpm_feed:return {}
    rpm,feed=rpm_feed[cutter]
    return dict(spindle_rpm=rpm,cut_feed=feed,approach_feed=feed/4,retract_feed=feed)


def opposed(r,items,m):
    """Bounded front/rear milling with conical blind drills and milled seats."""
    a=r['analysis']
    kinds={v['kind']for v in items}
    if not kinds.intersection({'stepped_unknown_bore','stepped_through_bore'}):return
    if 'mv_open' not in kinds:return
    if kinds-{'stepped_unknown_bore','stepped_through_bore','countersunk_through_bore','indexed_cone_bore','back_blind_bore',
              'mv_open','mv_slot','planar_region','single_island_floor','closed_profile_pocket'}-FLOORS:return
    if {i['feature_id']for i in items if i['kind']=='stepped_unknown_bore'}!=set(m.get('questions',[])):return
    faces={f['tag']:f for f in a['faces']}
    edges={e['tag']:e for e in a['edges']}
    z0,top=a['bounds'][2::3]
    if not 0<top-z0<=25:return
    ports=[];holes=[];marks=[];floors=[];rear=[];flat=[]
    for v in items:
        k=v['kind'];d=v['dimensions'];axis=tuple(d.get('access_axis',Z))
        if axis not in (Z,BACK):return
        if k in ('stepped_unknown_bore','stepped_through_bore','countersunk_through_bore'):
            port=mouth_port(v,faces,edges,top)
            if not port:return
            ports.append(port)
        elif k=='indexed_cone_bore':
            if not d.get('cone_face_tags') or d.get('crossing_face_tags') or not d.get('entry_center_mm'):return
            holes.append(v)
        elif k=='back_blind_bore':
            if axis!=BACK or not d.get('bottom_face_tags') or d['diameter_mm']<2.6 or d['depth_mm']>8.:return
            flat.append(v)
        else:
            seed,=d['seed_face_tags']
            f=faces[seed]
            if f['uf_type']!=22 or math.dist(f['normal'],axis)>1.e-5:return
            if axis==Z and 0<top-f['point'][2]<=.30001:
                # Restrict the micro cutter to shallow, enclosed features.
                # A top loop on a free edge or a deeper neighbour is not a glyph.
                if max(f['bounds'][j+3]-f['bounds'][j] for j in (0,1))>12:return
                if not f['edge_tags']:return
                for e in f['edge_tags']:
                    other,=set(edges[e]['face_tags'])-{seed}
                    side=faces[other]
                    if (side['uf_type'] not in (16,20,22) or abs(side['normal'][2])>1.e-5
                            or side['bounds'][2]<top-.30001 or side['bounds'][5]<top-1.e-5):return
                marks.append(v['feature_id'])
            elif k in FLOORS|{'mv_open','mv_slot'}:
                (floors if axis==Z else rear).append(seed)
            else:return
    if not floors or not rear or not holes:return
    if len({v['dimensions']['exit_face_tag']for v in ports} & set(rear))==0:return
    # Supplement disconnected back ledges from actual through exits and planar terraces.
    back_faces=sorted(t for t,f in faces.items() if f['uf_type']==22 and math.dist(f['normal'],BACK)<1.e-5
                      and z0+.001<f['point'][2]<top and len(f['edge_tags'])>2)
    replaced={v['feature_id']:v for v in ports}
    job=dict(strategy='opposed',items=[replaced.get(v['feature_id'],v) for v in items],holes=holes,
             large=ports,flat=flat,marks=marks,floors=floors,rear_faces=back_faces,shell=[],shell_groups={})
    engraving={t for v in items if v['feature_id'] in marks for t in v['dimensions']['seed_face_tags']}
    job['marking_floors']=sorted(engraving)
    job['sharp_marks']=sharp_floors(engraving,faces,edges)
    if any(top-faces[t]['bounds'][2]>.25 for t in job['sharp_marks']):return
    job['marking_faces']=sorted(engraving|{t for e in edges.values()if engraving.intersection(e['face_tags'])
                                         for t in e['face_tags'] if faces[t]['bounds'][2]>=top-.30001})
    job['bevels']=sorted(t for t,f in faces.items() if f['uf_type'] in (17,22)
                          and abs(f['normal'][2]-math.sqrt(.5))<1.e-5
                          and .001<f['bounds'][5]-f['bounds'][2]<=1.5)
    # A pocket chamfer ending against a transverse wall leaves an inside corner.
    # The cutter for open bevels cannot reach that intersection at full radius.
    job['inside_bevels']=[]
    for t in job['bevels']:
        f=faces[t]
        if f['uf_type']!=22 or top-f['bounds'][2]>5.9 or f['bounds'][5]>=top-.001:continue
        neighbours=[faces[u]for e in f['edge_tags']for u in edges[e]['face_tags']if u!=t]
        if any(v['tag'] in floors for v in neighbours) and any(
              v['uf_type']==22 and abs(v['normal'][2])<1.e-6 and
              abs(sum(x*y for x,y in zip(f['normal'],v['normal'])))<1.e-6 and
              v['bounds'][5]>f['bounds'][5]+.001 for v in neighbours):
            job['inside_bevels'].append(t)
    # Keep the raw recognition report. Account separately for the surfaces
    # that only become attributable after both directions have been reconciled.
    missing=opposed_partition(a,m,job)
    masks=[('浅凹区与字槽',set(job['marking_faces'])),
           ('入口及内轮廓斜面',set(job['bevels'])),
           ('反面台阶',set(back_faces))]
    for label,tags in masks:
        owned=missing & tags
        if owned:job['shell_groups'][label]=sorted(owned)
        missing-=owned
    for t in sorted(missing):
        f=faces[t]
        if f['uf_type'] not in (16,22) or abs(f['normal'][2])>1.e-6:return
        if f['uf_type']==16 and (abs(f['direction'][2])<.999999 or len(f['edge_tags'])<3):return
        job['shell_groups'].setdefault('直壁与外形',[]).append(t)
    tool,bulk=removal_plan(faces,job,p4.mills(r['process_lookup']['tool_library']),r['config'],a['bounds'])
    job.update(bulk=bulk,trial_rates={k:v for k in (tool['name'],'D6-精','D2-精')
                                     if (v:=simulation_rates(k,r['config']))})
    return plan_stations(r,job,[Z,BACK])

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

def port_route(v,db,mills,stock):
    """Resolve a complete front drill and any annular shoulder as a pair."""
    import xc_hole_tools as ht
    d=v['dimensions']
    diam=d['diameter_mm']
    require(d.get('native_basis')=='full_ring_chain' and tuple(d['access_axis'])==Z and
            not v.get('thread_data') and 0<diam,'保留铣孔路径')
    layers=d['axial_segments']
    require(len(layers) in (1,2) and abs(layers[-1]['diameter']-diam)<1.e-6 and
            set(v['face_tags'])==set(d['seed_face_tags']+d['cone_face_tags']+d['shoulder_face_tags']),
            '孔口、孔壁或台肩不完整')
    depth=d['depth_mm']
    try:
        tool,tip=drill(db,diam,depth+stock)
        ht.check_drill_label(tool['name'],diam)
    except ValueError:
        tool,tip=catalog.port_drill(diam,depth+stock)
    size=tool['dimensions_mm']
    require(tool['sourcekind']=='drill' and not tool['selected_id'].startswith('virtual:') and
            (tool.get('catalog_code') or tool.get('sha256')==catalog.V9) and
            abs(size['D']-diam)<1.e-6 and 0<tip and depth+stock+tip+.2<size['FL']<=size['L'],
            '底孔钻头规格或刃长不符')
    center=d['entry_center_mm']
    def segment(layer,depth):
        return dict(axis=list(Z),center=list(center),diameter=layer['diameter'],
                    face_tag=layer['face_tag'],depth=depth)
    # NX uses the feature origin at the outer cone rim. The drill's tip,
    # not the cutting corner, is the explicit linear-motion control point.
    pilot=segment(layers[-1],depth+tip+.15)
    route=dict(tool=tool['selected_id'],name=tool['name'],tip_mm=tip,pilot=pilot)
    steps=[(pilot,'DRILLING',tool,pilot['depth'])]
    if len(layers)==2:
        upper=layers[0]
        reach=center[2]-upper['bottom_z']
        require(reach>0 and reach<depth and upper['diameter']>diam,'台肩深度异常')
        # Keep radial space for a circular lead. The IPW check still covers
        # the whole annulus and its transition to the drilled cylinder.
        choice=next((t for t in mills if t['dimensions_mm']['D']<=.65*upper['diameter'] and
                    reach+stock<t['dimensions_mm']['FL']),None)
        require(choice is not None,'台肩无合适铣刀')
        shoulder=segment(upper,reach)
        route.update(shoulder=shoulder,mill=choice['selected_id'],mill_name=choice['name'])
        steps.append((shoulder,'HOLE_MILLING',choice,reach))
    return route,steps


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
    if job['strategy']=='opposed':
        mills=p4.mills(r['process_lookup']['tool_library'])
        tools=[cutter(mills,d) for d in (6,2)]
        stock=max(r['config']['stock_top'],r['config']['stock_side'])
        routes={}
        fallback={}
        for v in job['large']:
            key=v['feature_id']
            try:route,steps=port_route(v,db,tools,stock)
            except ValueError as exc:
                fallback[key]=str(exc)
                continue
            routes[key]=route
            # The single passage proof for this feature remains in job.ports
            # with its local exit plane. Do not add an unbounded duplicate.
            result.append((dict(v,kind='indexed_port'),route['pilot'],steps))
        require(job.get('port_routes',routes)==routes,'通孔刀具或加工深度已变更，请重新分析')
        job.update(port_routes=routes,port_fallback=fallback)
    return result

def opposed_features(part,body,job,nx):
    """Commit only the complete blind / through features proved during the model scan.
    NX 2412 can reference a deleted preview candidate when CreateFeatures is
    called repeatedly on the same bore. Point and drill share one CAM feature.
    """
    targets={frozenset(v['face_tags']):'STEP1POCKET' for v in job['holes']+job['flat']}
    routes=job.get('port_routes',{})
    for v in job.get('large',[]):
        if v['feature_id'] in routes:
            targets[frozenset(v['face_tags'])]='STEP%dHOLE'%len(v['dimensions']['axial_segments'])
    if not targets or len(targets)!=len(job['holes'])+len(job['flat'])+len(routes):
        raise ValueError('孔特征重复或缺失')
    faces={f.Tag:f for f in body.GetFaces()}
    before={f.Tag for f in part.CAMFeatures}
    matched={}
    rb=nx.CAM.FeatureRecognitionBuilder
    b=part.CAMSetup.CreateFeatureRecognitionBuilder(nx.CAM.CAMObject.Null)
    try:
        b.RecognitionType=rb.RecognitionEnum.Parametric
        b.GeometrySearchType=rb.GeometrySearch.Selected
        b.SetSearchGeometry([faces[t] for t in sorted(set().union(*targets))])
        b.AssignColor=False
        b.MapFeatures=False
        b.IgnoreExistingFeatures=True
        b.IgnoreWarnings=False
        b.SetMachiningAccessDirection([part.Directions.CreateDirection(
            nx.Point3d(0.,0.,0.),nx.Vector3d(*axis),nx.SmartObject.UpdateOption.WithinModeling)
            for axis in (Z,BACK)],.01)
        b.SetFeatureTypes(sorted(set(targets.values())))
        for feat in b.FindFeatures():
            key=frozenset(f.Tag for f in feat.GetFaces())
            if str(feat.Type)!=targets.get(key) or key in matched:
                raise ValueError('孔壁与底面未唯一匹配')
            matched[key]=feat
        if set(matched)!=set(targets):
            raise ValueError('孔特征不足 %d/%d，未生成刀路'%(len(matched),len(targets)))
        b.Commit()
    finally:b.Destroy()
    created={f.Tag for f in matched.values()}
    if len(created)!=len(targets) or before&created or {f.Tag for f in part.CAMFeatures}!=before|created:
        raise ValueError('孔特征提交回读不一致')
    return {t:f for tags,f in matched.items() for t in tags}


def sequence(r,job,state,nx):
    import WorkbenchOriginal as original
    import xc_part_source_native as source
    from pathlib import Path
    import json
    db=json.loads((Path(source.__file__).parent/'reports/xc534_native_templates.json').read_bytes())
    ref=r['process_lookup']['tool_library']
    mills=p4.mills(ref)
    cuts=[cutter(mills,d) for d in ((6,) if job['strategy']=='channel' else (6,2))]
    if job.get('bevels'):cuts.append(cutter(mills,1))
    if set(job.get('marking_floors',()))-set(job.get('sharp_marks',())):cuts.append(catalog.spec('08-00100-00020'))
    if job.get('sharp_marks'):cuts.append(catalog.spec('08-00200-01003'))
    if job.get('inside_bevels'):cuts.append(catalog.spec('08-00200-03060'))
    if job.get('strategy')=='opposed':
        rough,bulk=removal_plan({f['tag']:f for f in r['analysis']['faces']},job,mills,r['config'],r['analysis']['bounds'])
        require(bulk==job['bulk'] and rough['selected_id']!=cuts[0]['selected_id'],'粗精刀或余量变化，需重新预览')
        cuts.append(rough)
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
            title={'SPOT_DRILLING':'定心','DRILLING':'钻孔','COUNTERBORING':'扩孔至台肩','HOLE_MILLING':'螺旋铣台肩'}[sub]
            stage=dict(template='ms_cam_hole',title=title,subtype=sub,native_sha256=db['ms_cam_hole']['sha256'],nx_subtype=True)
            a=dict(name='SRC_DR_%03d_%d'%(i,j),stage=stage,index=j,attempts=[])
            row['stages'].append(stage)
            row['native'].append(a)
            target=dict(sg,depth=depth,feature_drill=sub!='HOLE_MILLING')
            if sub=='HOLE_MILLING':row['segments'].append(sg)
            a['targets']=[dict(tool=t,segment=dict(target),feature_drill=target['feature_drill'])]
            if row['kind']=='indexed_port':
                job['port_routes'][row['feature_id']]['drill_op' if sub=='DRILLING' else 'shoulder_op']=a['name']
            schedule.append((row,a,t,target))
    state['catalog']=original.register(nx,state['rows'])
    job['ports']=[dict(feature_id=v['feature_id'],axis=v['dimensions']['access_axis'],center=v['dimensions']['entry_center_mm'],
                        diameter=v['dimensions']['diameter_mm'],exit_mm=v['dimensions']['depth_mm']+.15)for v in job['large']]
    return sorted(schedule,key=lambda x:(x[1]['index'],x[2]['selected_id'],x[3]['center']))

def regions(job,axis,mill,intermediate,cut_ports=None):
    if job.get('strategy')=='opposed':
        if axis==Z:
            mill('SRC_FRONT',job['bulk']['rough'])
            seen=intermediate()
            job['initial_faces']=sorted(seen)
            if not seen:raise ValueError('首装未发现预期余量，需核查毛坯和测点')
            if job.get('port_routes'):
                require(cut_ports is not None,'通孔工序缺失')
                cut_ports()
            mill('FINISH_FRONT','D6-精')
            # Unrouted ports still need all of their shoulder and wall faces.
            active=set(job['floors'])
            for port in job['large']:
                if port['feature_id'] in job.get('port_routes',{}):continue
                if seen.intersection(port['face_tags']):active.update(port['face_tags'])
            active.update(job['shell_groups'].get('直壁与外形',[]))
            mill('REST_LANDS','D2-精',tags=sorted(active))
            if seen.intersection(job['bevels']):mill('REST_BEVEL','D1-精','steep_finish',job['bevels'])
            corners=sorted(seen.intersection(job.get('inside_bevels',[])))
            if corners:mill('REST_CORNER','NS_MHR230_D03','steep_finish',corners)
            sharp=set(job.get('sharp_marks',[]))
            standard=set(job['marking_floors'])-sharp
            if seen.intersection(standard):mill('REST_MARK','NS_MSE230_D02',tags=sorted(standard))
            if seen.intersection(sharp):mill('REST_SHARP','NS_MHR230_D01',tags=sorted(sharp))
        else:
            mill('SRC_BACK',job['bulk']['rough'])
            mill('FINISH_BACK','D6-精')
            for i,v in enumerate(job['flat'],1):
                mill('REST_FLAT_%02d'%i,'D2-精','bore',v['face_tags'],v)
        return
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
    if axis==Z and job['strategy']!='opposed':yield '顶面找平' if job.get('top') else '首面开粗','V9 D6 精铣刀'
    if job.get('rear')==axis:yield '背面找平','D6 · 横孔出口面'
    if job.get('side')==axis:yield '横向轮廓','圆底槽与端部斜面 · D6'
    if axis==Z and job.get('floors') and job['strategy']=='prismatic':
        yield '根据 IPW 清根','复核型腔底面 · D2'
    if job['strategy']=='opposed':
        if axis==Z:
            bulk=job['bulk']
            yield 'OP10 · 正面型腔与台肩','%s 留 %.3g mm → 钻孔与台肩 → %s → 按余量清根'%(bulk['rough'],bulk['allowance'],bulk['finish'])
            if job['trial_rates']:
                yield '工时试算 · 禁止直接上机','V9 参考转速与进给，材料、实刀和夹具待核'
                for key,v in job['trial_rates'].items():
                    yield key+' · 试算','S%g · 切削 F%g · 切入 F%g'%(v['spindle_rpm'],v['cut_feed'],v['approach_feed'])
            for port in job['large']:
                d=port['dimensions']
                route=job.get('port_routes',{}).get(port['feature_id'])
                if route:
                    yield port['feature_id']+' · 钻通孔','%s · Ø%g · 钻尖深 %g mm'%(route['name'],d['diameter_mm'],route['pilot']['depth'])
                    if 'shoulder' in route:
                        shoulder=route['shoulder']
                        yield port['feature_id']+' · 螺旋铣台肩','%s · Ø%g · 深 %g mm · 1°'%(route['mill_name'],shoulder['diameter'],shoulder['depth'])
                    continue
                yield port['feature_id']+' · 铣通孔',' → '.join('Ø%g'%s['diameter'] for s in d['axial_segments'])+' · 深 %g'%d['depth_mm']
            if job.get('inside_bevels'):yield '内斜面交角','核对侧壁及可达深度 · Ø0.3 长颈刀'
            if job['bevels']:yield '斜面和锥口 × %d'%len(job['bevels']),'按初次余量等高精修'
            if job['marks']:
                fine=len(job.get('sharp_marks',[]))
                if len(job['marks'])>fine:yield '浅凹区 / 疑似刻字 × %d'%(len(job['marks'])-fine),'Ø0.2 目录刀试铣 · 需复核字形和实刀'
                if fine:yield '锐角浅槽 × %d'%fine,'Ø0.1 长颈刀试铣 · 检查可达深度与主轴条件'
        else:
            yield 'OP20 · 翻面台阶','反向找正 · %s 开粗 → %s 光底壁 · 沿用首面材料状态'%(job['bulk']['rough'],job['bulk']['finish'])
            if job['flat']:yield '反面平底盲孔 × %d'%len(job['flat']),'D2 螺旋铣孔，按原底面控深'
    elif axis!=Z and (job['large'] or job['shell']):
        yield '侧向加工','开粗与铣通大孔 · D6，按余量用 D2 清根'
    from collections import Counter
    kinds=Counter((v['label'],round(v['dimensions']['diameter_mm'],4),v['kind']) for v in job['holes']
                  if tuple(v['dimensions'].get('access_axis',Z))==axis)
    for (label,d,k),n in kinds.items():
        path='定心、导向、平底深钻、扩口' if k=='indexed_stepped_bore' else '定心、钻穿' if 'through' in k else '定心、钻至锥底'
        yield '%s × %d'%(label,n),'Ø%g · %s'%(d,path)

def links(job,item,names):
    if job['strategy']=='opposed':
        if item['feature_id'] in job['marks']:
            name='REST_SHARP' if job.get('sharp_marks') and set(item['face_tags']).intersection(job['sharp_marks']) else 'REST_MARK'
            return [name] if name in names else []
        if item in job['holes']:return []
        if item in job['flat']:
            name='REST_FLAT_%02d'%(job['flat'].index(item)+1)
            return [name] if name in names else []
        if tuple(item['dimensions'].get('access_axis',Z))==BACK:return [n for n in ('SRC_BACK','FINISH_BACK') if n in names]
        passes=['SRC_FRONT','FINISH_FRONT','REST_LANDS']
        if item in job['large']:
            if item['feature_id'] in job.get('port_routes',{}):passes.remove('REST_LANDS')
            passes.append('REST_BEVEL')
            if item['dimensions']['exit_face_tag'] in job['rear_faces']:passes.extend(('SRC_BACK','FINISH_BACK'))
        return [n for n in passes if n in names]
    if item['kind'] in ('filleted_slot','exterior_inclined_plane'):return ['SRC_SIDE']
    if item['kind']in FLOORS:return [k for k in ('SRC_FRONT','REST_LANDS')if k in names]
    if item in job['large']:return ['SRC_SIDE']
    return []

def supplemental_links(label,names):
    group={'浅凹区与字槽':['REST_MARK','REST_SHARP'],'入口及内轮廓斜面':['REST_BEVEL'],
           '通孔及台肩':['SRC_FRONT','REST_LANDS','SRC_BACK'],'反面台阶':['SRC_BACK'],
           '直壁与外形':['SRC_FRONT','REST_LANDS','SRC_BACK']}
    sides=group[label]
    return [n for n in names if n in sides or n.startswith('FINISH_') and n.replace('FINISH_','SRC_') in sides]


def opposed_checks(job,state,after,links,confirmed):
    """Check the final partition, including datum faces which are not separate cuts."""
    from WorkbenchCurrent import source_entries
    groups={v['feature_id']:v['face_tags'] for v in job['items']}
    shell=[t for tags in job['shell_groups'].values() for t in tags]
    require(sorted(shell)==job['shell'],'补充分区与外形面不符')
    groups.update({'SHELL_'+k:v for k,v in job['shell_groups'].items()})
    require(set(groups)==set(links)==set(confirmed),'正反面工序关联不完整')
    tags=[t for group in groups.values() for t in group]+[r['tag'] for r in job['references']]
    require(len(tags)==len(set(tags)) and len(after)==2 and
            all(set(scan['faces'])==set(map(str,tags)) for scan in after),'正反面双档采样分区不完整')
    entries=[e for e in source_entries(state) if e.get('retained')]
    retained={e['name']:e for e in entries}
    order=state['operations']
    require(set(order)==set(retained) and len(order)==len(retained)==len(entries),'保留工序与分区记录不符')
    for key,route in job.get('port_routes',{}).items():
        motion=state[state['final_verification']]['motion']['operations']
        drilling=route['drill_op']
        required=[(drilling,route['pilot'],route['tool'])]
        if 'shoulder' in route:
            required.append((route['shoulder_op'],route['shoulder'],route['mill']))
        require([n for n in order if n in {e[0] for e in required}]==[e[0] for e in required],
                '底孔或台肩缺少工序，或先后顺序异常')
        for name,seg,tool in required:
            ev=retained[name]
            path=motion[name]
            require(name in links[key] and ev['tool']==tool and
                    ev['segment']['face_tag']==seg['face_tag'] and seg['face_tag'] in groups[key] and
                    path['axis_match'] and path['within_flute'] and
                    abs(path['reach_mm']-seg['depth'])<.001 and
                    (path.get('ptp_match') if name==drilling else
                     ev['native_area']=='FACES_CYLINDER_1' and abs(ev['ramp_degrees']-1.)<1.e-6),
                    '底孔或台肩刀具、面归属及实际下刀深度不符 '+name)
    if 'bulk' in job:
        for side in ('FRONT','BACK'):
            rough='SRC_'+side
            finish='FINISH_'+side
            require(rough in retained and finish in retained and order.index(rough)<order.index(finish)
                    and retained[rough]['tool']!=retained[finish]['tool']
                    and retained[rough]['rough_allowance_mm']==job['bulk']['allowance']>0
                    and retained[finish].get('rough_allowance_mm',0.)==0,
                    '缺少独立粗精刀、留量或先后顺序错误')
        for route in job['port_routes'].values():
            pilot=route['drill_op']
            require(pilot in retained and retained[pilot]['tool']==route['tool'],'底孔缺少对应钻头')
            if 'shoulder' in route:
                finish=route['shoulder_op']
                require(finish in retained and order.index(pilot)<order.index(finish)
                        and retained[finish]['tool']==route['mill']
                        and abs(retained[finish]['ramp_degrees']-1.)<1.e-6,'台肩与前置钻孔不一致')
    # Restrict local finishes to the recorded cut area. Slot walls are
    # controlled by their adjacent engraving floors, not separate operations.
    for key,owned in groups.items():
        names=set(links[key])
        require(names<=retained.keys(),'分区引用未保留工序')
        for name in tuple(names):
            if name.startswith('REST_FLAT_') and set(retained[name]['face_tags'])!=set(owned):
                names.discard(name)
            if name=='REST_LANDS' and retained[name]['face_tags'] and not set(owned).intersection(retained[name]['face_tags']):
                names.discard(name)
        for name in ('REST_CORNER','REST_BEVEL'):
            area=retained.get(name,{}).get('face_tags',[])
            if set(owned).intersection(area):names.add(name)
            else:names.discard(name)
        if key=='SHELL_浅凹区与字槽' or names.intersection(('REST_MARK','REST_SHARP')):
            seeds=set(job['marking_floors'])
            if key!='SHELL_浅凹区与字槽':seeds.intersection_update(owned)
            made=set()
            for name in names.intersection(('REST_MARK','REST_SHARP')):
                made.update(retained[name]['face_tags'])
            if not seeds or not seeds<=made:names.difference_update(('REST_MARK','REST_SHARP'))
        links[key]=[n for n in order if n in names]
    checks=[]
    for ref in job['references']:
        key='REF_'+str(ref['tag'])
        require(key not in confirmed,'基准面与特征标识冲突')
        pair=[p4.counts(dict(face_tags=[ref['tag']]),scan) for scan in after]
        confirmed[key]=all(v['samples']>0 and not (v['stock'] or v['missing'] or v['unsampled']) for v in pair)
        checks.append(dict(ref,checks=pair,clear=confirmed[key]))
    job['reference_checks']=checks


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
    if job.get('bulk'):
        bulk=job['bulk']
        lines.append('<p>毛坯粗铣候选行程估算（毫米，仅用于筛选）　%s</p>'%
                     '　'.join('%s %.1f'%(k,v) for k,v in bulk['estimates_mm'].items()))
        lines.append('<p>%s 粗铣留 %.3g mm，%s 分开精修，按在制品清根。螺旋切入目标 1°，需核对实际刀具允许的坡角及每圈降深。</p>'%
                     (bulk['rough'],bulk['allowance'],bulk['finish']))
        if job.get('trial_rates'):
            lines.append('<p>V9 工时估算专用参数，材料、刀具和机床未确认，禁止直接用于生产。</p>')
        stages={'开粗':('SRC_FRONT','SRC_BACK'),'底壁精修':('FINISH_FRONT','FINISH_BACK'),
                '清根':('REST_LANDS',),'倒角与交角':('REST_BEVEL','REST_CORNER'),
                '浅槽与疑似刻字':('REST_MARK','REST_SHARP')}
        used=set()
        for title,group in stages.items():
            used.update(group)
            values=[actual[n][2] for n in names if n in group]
            if values and all(values):lines.append('<p>%s　%.2f 分钟</p>'%(title,sum(values)))
        values=[actual[n][2] for n in names if n not in used]
        if values and all(values):lines.append('<p>定心、孔和台肩　%.2f 分钟</p>'%sum(values))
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
