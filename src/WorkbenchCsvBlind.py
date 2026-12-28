"""Reconcile two-ended conical holes with NX STEP1POCKET, independently of model names."""
import math
from WorkbenchCsvExterior import require
from WorkbenchCsvPilot import close,same
from WorkbenchBlindRows import GROUPS,FIELDS,LIBRARIES,NATIVE
KIND='cone_bottom_bore'
NOTICE='NX STEP1POCKET、C0.3 孔口、锥底钻尖和原盲孔表已逐孔核对。只验证副本。'

def proof(p,idx):
    a=p['analysis'];nr=p['nx_feature_recognition'];h=a['holes'][idx-1]
    require(a['units']=='mm' and h['kind']==h['termination']=='unknown' and h['through'] is False and
        not h['entry_face_tags'] and not h['bottom_face_tags'] and not h['exit_face_tags'] and
        nr['status']=='ok' and nr['restored'] and nr['direction']==[0,0,1] and not nr['threads'],
        '要求原生识别证据与独立锥底盲孔')
    seed,=h['segments'];tag=seed['face_tag']
    x,y,z,X,Y,Z=a['bounds'];u,v,b=h['center'];j=seed['bottom_z'];d=seed['diameter'];r=d/2
    fs={f['tag']:f for f in a['faces']};es={e['tag']:e for e in a['edges']}
    c=fs[tag]
    require(len(fs)==len(a['faces'])and len(es)==len(a['edges']) and h['face_tags']==[tag]
        and c['uf_type']==16 and close(c['radius'],r) and len(set(c['edge_tags']))==2
        and z<j<b<Z and min(u-x,v-y,X-u,Y-v)>r+.3
        and same([seed['top_z'],h['entry_z'],h['bottom_z'],h['depth'],seed['depth']],[Z-.3,b,j,b-j,b-j]),
        '锥底盲孔柱段不完整')
    upper,lower=sorted((es[e]for e in c['edge_tags']),key=lambda w:-w['arc_geometry']['center'][2])
    def other(e,f):
        k,=set(e['face_tags'])-{f['tag']}
        return fs[k]
    entry=other(upper,c);tip=other(lower,c)
    hi,=set(entry['edge_tags'])-{upper['tag']}
    lip=es[hi];top=other(lip,entry)
    angle=tip['radius2']
    # STEP cone boxes can include the kernel pad. Prove the vertex from
    # the junction radius, signed cone and independent STEP1POCKET depth.
    require(0.<angle<math.pi/2.,'无法计算锥顶')
    apex=j-r/math.tan(angle)
    raw_min=tip['bounds'][2]
    require(close(raw_min,apex) or close(raw_min,apex-.0025),'锥尖包络不符')
    require(z<apex<j and close(entry['radius2'],math.pi/4) and
        (close(angle,math.pi/3) or close(angle,math.radians(59.))) and close((j-apex)*math.tan(angle),r)
        and top['uf_type']==22 and same(top['normal'],[0.,0.,1.]) and close(top['point'][2],Z),
        '锥底角度、底厚或顶面不符')
    for f,typ,rad,lo,hz,edges in ((entry,17,r+.3,b,Z,[lip,upper]),(c,16,r,j,b,[upper,lower]),(tip,17,r,raw_min,j,[lower])):
        require(f['uf_type']==typ and f['sense']==-1 and same(f['point'][:2],[u,v])
            and close(abs(f['direction'][2]),1.) and close(f['uv_bounds'][1]-f['uv_bounds'][0],math.tau)
            and same(f['bounds'],[u-rad,v-rad,lo,u+rad,v+rad,hz]) and sorted(f['edge_tags'])==sorted(e['tag'] for e in edges)
            and f['attributes_complete']and not f['attributes'],'锥底孔面有裁剪、附加属性或方向错误')
        if typ==17:
            require(close(f['normal'][2],math.sin(f['radius2'])) and
                close(f['radius'],rad-(hz-f['point'][2])*math.tan(f['radius2'])),'底锥方向或半径不符')
    for edge,tags,rad,zz in ((lip,[entry,top],r+.3,Z),(upper,[c,entry],r,b),(lower,[tip,c],r,j)):
        ar=edge['arc_geometry'];start,end=edge['vertices']
        require(edge['circular'] and edge['body_tag']==a['body_tag']and sorted(edge['face_tags'])==sorted(f['tag']for f in tags)
            and all(edge['tag']in f['edge_tags']for f in tags) and same(ar['center'],[u,v,zz])and close(ar['radius'],rad)
            and close(ar['sweep_radians'],math.tau) and close(abs(ar['axis'][2]),1.)and same(start,end)
            and close(start[2],zz)and close(math.hypot(start[0]-u,start[1]-v),rad),'孔口或孔底边与面不互认')
    face_tags=sorted([tag,entry['tag'],tip['tag']])
    g,=[w for w in nr['features'] if sorted(w['face_tags'])==face_tags]
    obs,=[o for o in g['observations']if o['mode']=='Parametric']
    nv=obs['parameters']['values']
    require(obs['type']=='STEP1POCKET'and not obs['parameters']['errors']
        and same([nv['DEPTH'],nv['DEPTH_1'],nv['DIAMETER_1']],[Z-apex,Z-j,d])
        and same([nv[t+'_POSITION']for t in 'XYZ'],[u,v,Z])
        and same([nv[t+'_ORIENTATION_D']for t in 'XYZ'],[0.,0.,-1.]),'NX 孔径或盲孔总深与锥底不一致')
    return c,entry,tip,top,lip,upper,lower,g

def feature(p,idx):
    from xc_frame_source_program import analysis_digest
    c,k,t,top,lip,upper,lower,g=proof(p,idx)
    a=p['analysis'];s=a['holes'][idx-1]['segments'][0]
    u,v,b=upper['arc_geometry']['center'];j=s['bottom_z']
    z=j-s['diameter']/(2*math.tan(t['radius2']))
    bottom=dict(face_tag=t['tag'],junction_edge_tag=lower['tag'],entry_edge_tag=upper['tag'],apex=[u,v,z],junction_z=j,
        depth=j-z,included_angle_degrees=math.degrees(t['radius2']*2),source='NX STEP1POCKET + UF arc and cone')
    entry=dict(face_tag=k['tag'],large_edge_tag=lip['tag'],small_edge_tag=upper['tag'],large_diameter=2*lip['arc_geometry']['radius'],
        small_diameter=s['diameter'],depth=lip['arc_geometry']['center'][2]-b,large_center=lip['arc_geometry']['center'],
        small_center=[u,v,b],top_face_tag=top['tag'],source='NX STEP1POCKET entrance + UF arc and cone',depth_filter_qualified=False)
    return dict(id='H_%03d'%idx,family=12,units='mm',source=dict(analysis_sha256=analysis_digest(a),part_tag=a['part_tag'],
        body_tag=a['body_tag'],hole_index=idx,geometry_adapter='NX STEP1POCKET with two cones',
        conical_entry=entry,conical_bottom=bottom),segments=[dict(face_tag=c['tag'],diameter_mm=s['diameter'],
        cylinder_depth_mm=s['depth'],end_extension_present=False,end_extension_mm=0.,
        color=c['color'],attributes=c['attributes'],attributes_complete=True)])

def normalized(p,old,ref):
    idx=int(old['feature_id'][2:])
    require(idx>0 and old['kind']=='unknown_bore'and old['status']=='unsupported'and not old['threads']
        and not p['workbench_binding'].get('hole_intents')and old['source']==ref,'盲孔分析状态冲突')
    f=feature(p,idx);tag=f['segments'][0]['face_tag']
    tags=[f['source'][key]['face_tag']for key in ('conical_entry','conical_bottom')]
    require(old['feature_id']==f['id']and old['face_tags']==old['descriptor']['seed_face_tags']==[tag]
        and not old['descriptor']['cone_face_tags'],'盲孔身份不符')
    return _matched(old,ref,f,tags)

def _matched(old,ref,f,tags):
    import xc_hole_matching as hm
    tag=f['segments'][0]['face_tag']
    match=hm.match_hole(f,source_profile=dict(ref,units='mm'),selection_policy='source_order')
    require(match.get('feature')==f and match['status']=='unknown','原表候选条件不可用')
    item=dict(old,kind=KIND,face_tags=sorted([tag,*tags]),status=match['status'],errors=list(match['errors']),
        descriptor=dict(old['descriptor'],family=12,cone_face_tags=tags))
    return item,match

def _multiview_plate(p,ref,slots):
    """Recover the source-table cylinder depth after NX identified both cones.

    The multiview descriptor measures to the apex. Never feed that total to
    the CSV segment filter or treat the two sorted cone tags as ordered ends.
    Reprove the complete, independent +Z plate before changing any item.
    """
    import xc_multiview as mv
    from xc_nx_regions import Body
    a=p['analysis'];nr=p['nx_feature_recognition']
    cover=p['feature_coverage'];review=cover['geometry_review']
    require(len(slots)==len(a['holes']) and len(a['faces'])==6+3*len(slots)
        and not p['workbench_binding'].get('hole_intents')
        and not (review['unresolved_ids'] or review['unresolved_groups'] or review['inclined_failures']
            or review['remaining_faces'] or review['other_setup_faces'] or review['gaps_detected'])
        and review['physical_records']==review['classified_records'],'多视图孔板仍有未归属面或加工方向')
    body=Body(a)
    require(not body.invalid,'多视图孔板拓扑无效')
    features=list(mv.candidates(body,nr))
    owned=set();pairs=[]
    for i,old in slots:
        key=old['feature_id'];d=old['descriptor'];tags=old['face_tags']
        seed,=[v for v in p['automatic_features']['features']if v['id']==key]
        idx=seed['hole_index']
        detail,=[v for v in review['details']if v['feature_id']==key]
        entry,=[v for v in cover['items']if v['feature_id']==key]
        evidence,=[dict(v,native_basis=mv.BASIS)for k,ts,v in features
            if k=='mv_sink_blind' and sorted(ts)==tags]
        require(type(idx)is int and 1<=idx<=len(a['holes']) and seed['kind']=='unknown_bore'
            and seed['hole']==a['holes'][idx-1] and old['source']==ref and old['status']=='unsupported'
            and not (old['rows'] or old['threads'] or old.get('execution_ready') or old.get('block')
                     or old.get('block_line') or entry['thread_faces'] or set(tags)&owned)
            and p['original_hole_matches'][key]==dict(status='unsupported',ok=False,errors=old['errors'],rows=[])
            and old['errors']==['UNSUPPORTED_FAMILY: single through / flat blind only']
            and evidence==d==detail['dimensions'] and tags==detail['face_tags']
            and d['access_axis']==[0,0,1] and seed['seed_face_tags']==d['seed_face_tags']
            and entry['entity']==detail['entity']=='round_hole' and entry['reason']=='setup_review'
            and any(g['axis']=='+Z' and g['link']=='exact' and g['feature_ids']==[key]
                and sorted(g['face_tags'])==tags for g in nr['regions']),'锥底盲孔多视图证据不一致')
        f=feature(p,idx)
        cones=[f['source'][end]['face_tag'] for end in ('conical_entry','conical_bottom')]
        segment,=seed['hole']['segments']
        require(key==f['id'] and sorted([segment['face_tag'],*cones])==tags
            and close(seed['depth_mm'],segment['depth']) and close(seed['width_mm'],segment['diameter']),
            '盲孔柱面或端部不符')
        descriptor=dict(diameter_mm=segment['diameter'],depth_mm=segment['depth'],segments=1,
            axial_segments=[dict(segment)],shoulder_face_tags=[],seed_face_tags=[segment['face_tag']])
        item,match=_matched(dict(old,descriptor=descriptor),ref,f,cones)
        pairs.append((i,item,match,entry,detail));owned.update(tags)
    require(all(not set(q['face_tags'])&owned for q in p['template_matches']if q['role']!='hole'),
        '盲孔与其他加工区域重叠')
    # Keep NX observations, UF analysis, and the raw automatic features intact.
    for i,item,match,entry,detail in pairs:
        p['template_matches'][i]=item
        p['original_hole_matches'][item['feature_id']]=match
        detail.update(entity='countersunk_hole',dimensions=dict(item['descriptor']))
        entry.update(entity='countersunk_hole',reason='conditional',note='按完整柱段匹配，锥口、钻尖和原表仍须复核')

def capture(p):
    ref=p['workbench_binding']['resources'].get('hole')
    if not ref or ref['sha256']not in GROUPS:return
    slots=[(i,m)for i,m in enumerate(p['template_matches'])if m['role']=='hole']
    if not 1<=len(slots)<=12:return
    try:
        if all(m['kind']=='mv_sink_blind' for i,m in slots):
            return _multiview_plate(p,ref,slots)
        if not all(m['kind']=='unknown_bore' for i,m in slots):return
        pairs=[(i,*normalized(p,m,ref))for i,m in slots]
    except (KeyError,IndexError,TypeError,ValueError,ArithmeticError):return
    cover=p['feature_coverage']
    review=cover['geometry_review']
    labels={m['feature_id']:m for i,m,r in pairs}
    cone_tags=[t for m in labels.values() for t in m['descriptor']['cone_face_tags']]
    seeds=[m['descriptor']['seed_face_tags'][0]for m in labels.values()]
    if not (len(labels)==len(slots)==len(set(seeds)) and not set(cone_tags)&set(seeds)
        and len(cone_tags)==len(set(cone_tags))==2*len(labels)
        and set(review['unresolved_ids'])==set(labels)
        and sorted(review['remaining_faces'])==sorted(cone_tags)
        and review['unresolved_groups']==review['physical_records']-review['classified_records']==len(labels)
        and not review['inclined_failures']and not review['other_setup_faces']
        and all(not set(q['face_tags'])&set(cone_tags+seeds)for q in p['template_matches']if q['role']!='hole')
        and len([i for i in cover['items']if i['feature_id']in labels])==len(labels)):return
    # Only the derived Workbench coverage changes. Leave raw NX query groups
    # and pre-adaptation engine analysis untouched for comparison.
    for it in cover['items']:
        if it['feature_id']in labels:
            it.update(entity='countersunk_hole',reason='conditional',note='NX 锥底盲孔与孔口已关联，待核对原表与钻尖',
                nx_types=['STEP1POCKET','COUNTER_SUNK_HOLE'])
    review.update(unresolved_ids=[],unresolved_groups=0,remaining_faces=[],classified_records=review['physical_records'],gaps_detected=False)
    for i,m,r in pairs:
        p['template_matches'][i]=m
        p['original_hole_matches'][m['feature_id']]=r

def active(r):
    ref=r.get('source') or {}
    return r.get('kind')==KIND and ref.get('line')in GROUPS.get(ref.get('sha256'),{})

def row(a):
    return any(k+8<=a['line']<k+11 and a['row_sha256']==info[2][a['line']-k-8]
        for k,info in GROUPS.get(a['csv_sha256'],{}).items())

def scope(p):
    items=[m for m in p['template_matches']if m['role']=='hole']
    return (1<=len(items)<=12 and all(m['kind']==KIND and len(m['descriptor']['cone_face_tags'])==2 for m in items)
        and len(p['analysis']['faces'])==6+3*len(items)
        and len(p['analysis']['holes'])==len(items))

def geometry(p,item):
    from WorkbenchCsvCycles import net_block,net_bodies
    m=p['original_hole_matches'][item['feature_id']]
    idx=int(item['feature_id'][2:]);a=p['analysis']
    d=item['descriptor'];f=feature(p,idx);src=f['source']
    c,k,t,top,lip,upper,lower,g=proof(p,idx)
    x,y,z,X,Y,Z=a['bounds'];j=src['conical_bottom']['junction_z']
    u,v,_=lip['arc_geometry']['center']
    cfg=p['config'];body,=net_bodies(p)
    H=p['workbench_binding']['resources']['hole']['sha256']
    key=LIBRARIES[H]
    import WorkbenchAluminiumRows as al
    lib=p['workbench_binding']['resources']['tool_library']
    variant=key==al.LIB and lib['sha256']==al.SPECIAL and al.selected(lib,H)
    require(m['feature']==f and item['feature_id']==f['id'] and not item['threads']
        and not p['workbench_binding'].get('hole_intents') and 'prebore' not in p['workbench_binding']
        and scope(p) and body['tag']==a['body_tag'] and body['solid'] and not body['blanked']
        and net_block(p) and cfg['mcs_origin']==cfg['setup_binding']['mcs_origin']==[0.,0.,0.]
        and all(cfg[i]==0. for i in ('stock_top','stock_side','stock_bottom'))
        and (lib['sha256']==key or variant)
        and any(close(src['conical_bottom']['included_angle_degrees'],angle)
                for angle in ((118.,120.) if variant else (118. if key==al.LIB else 120.,))),
        '盲孔原库、切入方向、钻尖角度、毛坯或标注不符')
    require(d['family']==12 and d['seed_face_tags']==[c['tag']] and d['cone_face_tags']==[k['tag'],t['tag']]
        and item['face_tags']==sorted(g['face_tags'])and d['axial_segments']==a['holes'][idx-1]['segments']
        and close(d['diameter_mm'],2*c['radius']) and close(d['depth_mm'],Z-j-.3)
        and not d['shoulder_face_tags']and d['segments']==1,'盲孔区域或有效柱深不符')
    for axis in range(3):
        for sign in (-1,1):
            normal=[0.,0.,0.];normal[axis]=sign
            box=list(a['bounds']);box[axis if sign>0 else axis+3]=box[axis+3 if sign>0 else axis]
            face,=[f for f in a['faces']if f['uf_type']==22 and same(f['normal'],normal)]
            count=len(a['holes']) if axis==2 and sign>0 else 0
            require(same(face['bounds'],box) and len(set(face['edge_tags']))==4+count,'外表面或盲孔底面不符')
    return dict(face_tag=c['tag'],rim=k['tag'],center=[u,v,Z],axis=[0.,0.,1.],diameter=d['diameter_mm'],depth=Z-j)

def check_tip(p,record):
    import WorkbenchCsvDrills as drills
    drill,=[a for a in record['stages'] if a['process_type']=='12']
    src=p['original_hole_matches'][record['feature_id']]['feature']['source']
    require(close(src['conical_bottom']['included_angle_degrees'],2*math.degrees(drills.half_angle(drill))),
            '盲孔锥底与所选钻头顶角不同，不能执行原循环')

def dimensions(d):
    s,=d['axial_segments']
    return (d['family']==12 and d['segments']==1 and not d['shoulder_face_tags']
        and d['seed_face_tags']==[s['face_tag']]and len(set(d['cone_face_tags']))==2
        and close(d['diameter_mm'],s['diameter']) and close(d['depth_mm'],s['depth'])
        and close(s['depth'],s['top_z']-s['bottom_z']) and 1.<=s['depth']<49.71)
