"""Check exact circular island loops and assign each shared surface once."""
import math

def _need(test):
    if not test:raise ValueError('多岛边界、通道或凸台顶面未证实')

def _near(x,y):
    return math.isfinite(x) and math.isfinite(y) and abs(x-y)<1.e-6

def prove(plan,item):
    import complex_cam as cc,xc_island_boundaries as islands,xc_nx_regions as nr
    a=plan['analysis']
    _need(a['units']=='mm' and plan['nx_feature_recognition']['status']=='ok')
    key=item['feature_id']
    d=item['dimensions'] if 'dimensions' in item else item['descriptor']
    _need(item['kind']=='multi_island_floor' and type(d['island_count']) is int and d['island_count']>=2)
    g,=[t for t in plan['automatic_features']['extensions']['horizontal_regions'] if t['feature_id']==key]
    _need(g['independent_kind']==item['kind'] and g['island_count']==g['inner_loop_count']==d['island_count'])
    floor,=g['seed_face_tags']
    side=set(g['side_face_tags'])
    _need(d['seed_face_tags']==[floor] and set(d['side_face_tags'])==side and len(side)==4+d['island_count'])
    _need(side|{floor}==set(item['face_tags']) and len(item['face_tags'])==len(side)+1)
    body=nr.Body(a)
    _need(not body.invalid)
    face=body.faces[floor]
    h=d['depth_mm'];z=face['bounds'][2];top=a['bounds'][5]
    _need(h>0 and _near(g['depth_mm'],h) and _near(top,z+h) and _near(face['normal'][2],1.))
    _need(all(_near(v,w)for v,w in zip(sorted((d['length_mm'],d['width_mm'])),sorted(face['bounds'][j+3]-face['bounds'][j]for j in (0,1)))))
    p=islands.plan(g,a,cc)
    _need(p and len(p['islands'])==d['island_count'] and p['floor_face_tag']==floor)
    _need(len(set(p['outer_edge_tags']))==4 and sorted(d['outer_edge_tags'])==sorted(p['outer_edge_tags']))
    _need(sorted(p['outer_edge_tags']+[u['edge_tag']for u in p['islands']])==sorted(face['edge_tags']))
    gap=p['channel_diameter_bound_mm']
    _need(math.isfinite(gap) and gap>1.e-5)
    edges={t['tag']:t for t in a['edges']}
    _need(len(edges)==len(a['edges']) and len(g['side_evidence'])==len(side))
    _need({v['face_tag']for v in g['side_evidence']}==side)
    _need({v['edge_tag']for v in g['side_evidence']}==set(face['edge_tags']))
    for v in g['side_evidence']:
        e=edges[v['edge_tag']]
        wall=body.faces[v['face_tag']]
        _need(set(e['face_tags'])=={floor,v['face_tag']} and e['body_tag']==a['body_tag'])
        _need(v['analytic_support_verified'] and _near(v['height_above_seed_mm'],h) and _near(v['wall_tilt_from_vertical_deg'],0.))
        _need(_near(wall['bounds'][2],z) and _near(wall['bounds'][5],top))
        if v['edge_tag'] in p['outer_edge_tags']:
            _need(e['linear'] and v['role']=='wall' and v['nesting_depth']==0 and wall['uf_type']==22)
        else:_need(e['circular'] and v['role']=='island_wall' and v['nesting_depth']==1)
    caps={}
    for u in p['islands']:
        k=u['cylinder_face_tag']
        wall=body.faces[k]
        _need(k in side and len(wall['edge_tags'])==2 and u['edge_tag'] in wall['edge_tags'])
        edge,=set(wall['edge_tags'])-{u['edge_tag']}
        cap,=set(edges[edge]['face_tags'])-{k}
        f=body.faces[cap]
        _need(cap not in caps and f['edge_tags']==[edge] and f['uf_type']==22 and _near(f['normal'][2],1.))
        _need(_near(f['bounds'][2],top) and _near(f['bounds'][5],top))
        for tag,level in ((edge,top),(u['edge_tag'],z)):
            data=edges[tag]['arc_geometry']
            _need(edges[tag]['body_tag']==a['body_tag'] and edges[tag]['circular'] and _near(abs(data['axis'][2]),1.))
            _need(_near(data['sweep_radians'],2*math.pi) and _near(data['radius'],u['radius']))
            _need(math.dist(data['center'],[*u['center_xy'],level])<1.e-6)
        caps[cap]=k
    _need(len(set(caps.values()))==len(caps)==d['island_count'])
    return gap,caps

def probes(b,gap):
    # Local inward offsets at the four true corners, in addition to the UV grid.
    scale=min(1.,gap/2.,(b[3]-b[0])/2.,(b[4]-b[1])/2.)
    if scale<=0:raise ValueError('无有效内角测量区间')
    for step in (.08,.12,.18,.24,.32,.39,.49,.56,.65):
        t=step*scale
        for x in (0,3):
            for y in (1,4):
                yield [b[x]+(t if x==0 else -t),b[y]+(t if y==1 else -t),b[2]]

def capture(plan):
    """Resolve only the identified floor. Keep original selector/CSV and other gaps."""
    for it in plan.get('template_matches',[]):
        if it.get('kind')!='multi_island_floor':continue
        c=plan['feature_coverage'];r=c['geometry_review'];key=it['feature_id']
        if key not in r['unresolved_ids']:continue
        try:
            gap,_=prove(plan,it)
            rec,=[v for v in c['items'] if v['feature_id']==key]
            _need(rec['entity'] is None and not rec['thread_faces'] and rec['reason']=='conditional')
            _need(r['classified_records']+len(r['unresolved_ids'])==r['physical_records'])
            _need(not any(t['feature_id']==key for t in r['details']))
        except (KeyError,ValueError,IndexError,TypeError):continue
        r['details'].append(dict(feature_id=key,entity='closed_pocket',label='多岛型腔',face_tags=it['face_tags'],
            basis='闭合矩形外圈、完整圆柱岛、同高顶面与最小净距',dimensions=dict(opening_mm=gap)))
        rec.update(entity='closed_pocket',note='已复核岛数和最窄通道，原表条件另判')
        r['unresolved_ids'].remove(key)
        r['classified_records']+=1
        r['gaps_detected']=any(r[k] for k in ('unresolved_ids','unresolved_groups','inclined_failures','remaining_faces'))

def validate(plan):
    """Recheck the dependency and the complete partition before compiling P4."""
    items=plan['process_lookup']['items']
    if not any(r.get('kind')=='multi_island_floor' and r.get('level')=='P4' for r in items):return
    rim,pocket,*others=items
    gap,caps=prove(plan,pocket)
    _need(plan['config']['stock_top']>0 and not plan['feature_coverage']['geometry_review']['gaps_detected'])
    _need(_near(gap,pocket['dimensions']['opening_mm']) and len(others)==len(caps))
    _need(rim['level']==pocket['level']=='P4' and not any(r['thread_data'] for r in items))
    _need(rim['source']['rule']=='XC-boss_or_top_plane-rim' and pocket['source']['rule']=='XC-multi_island_floor')
    _need([s['subtype']for r in items for s in r['stages']]==['FACE_TOP','CAVITY_ROUGH','FINISH_WALLS','PLANAR_FLOOR'])
    _need(all(r['level']=='REF' and r['kind']=='circular_boss_top' for r in others))
    _need({frozenset(r['face_tags'])for r in others}=={frozenset(m)for m in caps.items()})
    seed,=[r['descriptor']['seed_face_tags'] for r in plan['template_matches'] if r['feature_id']==rim['feature_id']]
    _need(len(seed)==1 and rim['dimensions']['seed_face_tags']==rim['face_tags']==seed+sorted(caps))
    _need(not set(rim['face_tags'])&set(pocket['face_tags']))

def combine(plan,items):
    """Shared caps follow FACE_TOP. The three original island stages own the inside walls."""
    if not any(r['kind']=='multi_island_floor' and r['level'] in ('P4','P5') for r in items):return
    # This proof is limited to one complete pocket on a plain plate.
    try:
        pocket,=[r for r in items if r['kind']=='multi_island_floor']
        rim,=[r for r in items if r['kind']=='boss_or_top_plane']
        gap,caps=prove(plan,pocket)
        _need(plan['config']['stock_top']>0 and not plan['feature_coverage']['geometry_review']['gaps_detected'])
        _need(not plan['feature_coverage'].get('transitions'))
        _need(len(plan['analysis']['bodies'])==1)
        _need(not any(r.get('base_lines') for r in items))
        _need(len(items)==2+len(caps) and all(r['level']=='P4' and not r['thread_data']for r in items))
        _need([s['subtype']for s in rim['stages']]==['FACE_TOP'] and rim['label']=='外缘顶面')
        _need([s['subtype']for s in pocket['stages']]==['CAVITY_ROUGH','FINISH_WALLS','PLANAR_FLOOR'])
        tag,=rim['dimensions']['seed_face_tags']
        fs={u['tag']:u for u in plan['analysis']['faces']}
        top=plan['analysis']['bounds'][5]
        _need(len(fs)==11+2*len(caps) and _near(fs[tag]['normal'][2],1.) and _near(fs[tag]['bounds'][2],top))
        _need(all(f['uf_type']==22 for k,f in fs.items()if k not in caps.values()))
        _need({k for k,f in fs.items() if _near(f['normal'][2],1.) and _near(f['bounds'][2],top)}==set(caps)|{tag})
        pair=[r for r in items if r['kind']=='circular_boss_top']
        _need(len(pair)==len(caps) and {frozenset(r['face_tags'])for r in pair}=={frozenset(kv)for kv in caps.items()})
        _need(all([s['subtype']for s in r['stages']]==['CONVEX_TOP_PLANE','CONVEX_SIDE_FACE']for r in pair))
    except (KeyError,ValueError,IndexError,TypeError):
        shared={tag for f in items if f['kind']=='multi_island_floor' for tag in f['face_tags']}
        for r in items:
            if (r['level']=='P4' and (r['kind']=='multi_island_floor' or
                (r['kind'] in ('circular_boss_top','boss_or_top_plane') and shared.intersection(r['face_tags'])))):
                r.update(level='P5',state='suggestion',name='需核对多岛保护范围',source=None,stages=[],tool_candidates=[],
                         suggestions=['核对顶面与各岛的余量','分配每段内壁的唯一工序'])
                r['limits'].append('多岛与其他工序共用区域尚未确认，禁止合并')
        return
    for r in pair:
        r.update(level='REF',state='reference',name='顶面与岛壁已分别归属',stages=[],source=None,tool_candidates=[])
        r['limits'].append('岛顶由 '+rim['feature_id']+' 负责，侧壁由 '+pocket['feature_id']+' 负责，不重复修壁')
    rim['face_tags']=[tag]+sorted(caps)
    rim['dimensions']['seed_face_tags']=rim['face_tags'][:]
    rim['dimensions']['side_face_tags']=[]
    rim['limits'].append('同高顶面和各岛顶一起加工，岛壁交给多岛工艺')
    pocket['limits'].append('通道最窄 %g mm，先加工同高顶面，再开粗、修壁、清底，圆刀留内角残料，尖角需另核清角工艺'%gap)
    items[:]=[rim,pocket,*pair]
