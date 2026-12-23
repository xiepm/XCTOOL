"""Resolve cylindrical cores only where NX feature recognition and UF agree on both lips.
A countersink at each end does not itself prove a through hole, a thread or a fit.
"""
import math

def _require(ok):
    if not ok:raise ValueError('孔口、方向或 NX 特征数据不一致')

def _near(a,b):
    return abs(a-b)<1.e-6

def _same(a,b):
    return len(a)==len(b) and math.dist(a,b)<1.e-6

def _native(data,tags,typ):
    _require(data['status']=='ok' and data['restored'])
    item,=[f for f in data['features'] if sorted(f['face_tags'])==sorted(tags)]
    ob,=[q for q in item['observations'] if q['mode']=='Parametric']
    _require(ob['type']==typ and not ob['parameters']['errors'])
    return ob['parameters']['values']

def _lathe(f,kind,axis):
    _require(f['uf_type']==kind and f['sense']==-1 and len(f['edge_tags'])==2
             and _near(abs(f['direction'][axis]),1.) and _near(f['uv_bounds'][1]-f['uv_bounds'][0],math.tau)
             and not f['attributes'] and f['attributes_complete'])

def _ring(e,body,axis,point,radius):
    arc=e['arc_geometry']
    u,v=e['vertices']
    _require(e['circular'] and e['body_tag']==body and len(e['face_tags'])==2
             and _same(arc['center'],point) and _near(arc['radius'],radius) and _near(abs(arc['axis'][axis]),1.)
             and _near(arc['sweep_radians'],math.tau) and _same(u,v)
             and _near(u[axis],point[axis]) and _near(math.dist(point,u),radius))

def _other(e,face,faces):
    tag,=set(e['face_tags'])-{face['tag']}
    _require(face['tag'] in e['face_tags'] and all(e['tag'] in f['edge_tags'] for f in (face,faces[tag])))
    return faces[tag]

def _lip(a,fs,es,c,e,axis,sign,bound):
    rim=_other(e,c,fs)
    _lathe(rim,17,axis)
    _require(_near(rim['radius2'],math.pi/4) and _near(rim['normal'][axis],sign*math.sqrt(.5)))
    r=c['radius']
    point=list(c['point'])
    point[axis]=c['bounds'][axis+(3 if sign>0 else 0)]
    _ring(e,a['body_tag'],axis,point,r)
    gap=sign*(bound-point[axis])
    _require(0.<gap<=min(r,2.) and _near(rim['radius'],r+sign*(rim['point'][axis]-point[axis])))
    for k in range(3):
        if k!=axis:_require(_near(c['point'][k],rim['point'][k]))
    point[axis]=bound
    tag,=set(rim['edge_tags'])-{e['tag']}
    _ring(es[tag],a['body_tag'],axis,point,r+gap)
    plane=_other(es[tag],rim,fs)
    _require(plane['uf_type']==22 and _near(plane['normal'][axis],sign) and _near(plane['point'][axis],bound))
    return rim['tag'],gap,point

def _bore_parameters(plan,tags):
    nr=plan['nx_feature_recognition']
    key=sorted(tags)
    same=[g for g in nr['features'] if sorted(g['face_tags'])==key]
    review=plan.get('face_review') or {}
    candidates=[g for g in review.get('groups',[]) if sorted(g['face_tags'])==key and g['type']=='STEP1HOLE']
    if same:
        values=_native(nr,tags,'STEP1HOLE')
        # A valid independent observation may come from the reverse side.
        # Never prefer an inconsistent diameter or depth to the original scan.
        for g in candidates:
            _require(not g.get('inconsistent'))
            p=g.get('parameters',{}).get('values',{})
            for field in ('DIAMETER_1','DEPTH','X_POSITION','Y_POSITION'):
                if field in p:_require(_near(p[field],values[field]))
        return values
    _require(nr['status']=='ok' and nr['restored'] and not review.get('errors')
             and review.get('scanned')==len(plan['analysis']['faces']))
    g,=candidates
    _require(not g.get('inconsistent') and not g['parameters']['errors']
             and sorted(g['seeds'])==key and not any(
                 set(t['face_tags']) & set(tags) and any(o['type'].startswith(('STEP','HOLE','THREAD'))
                 for o in t['observations']) for t in nr['features']))
    return g['parameters']['values']


def _vertical(plan,item,fs,es):
    a=plan['analysis']
    tag,=item['face_tags']
    c=fs[tag]
    _lathe(c,16,2)
    hole,=[q for q in a['holes'] if q['face_tags']==[tag]]
    seg,=hole['segments']
    _require(hole['kind']==hole['termination']=='unknown' and not hole['bottom_face_tags']
             and not hole['through'] and not item['threads'] and item['descriptor']['axial_segments']==[seg])
    _require(seg['face_tag']==tag and _same([seg['diameter'],seg['bottom_z'],seg['top_z'],seg['depth']],
             [2*c['radius'],c['bounds'][2],c['bounds'][5],c['bounds'][5]-c['bounds'][2]]))
    d=item['descriptor']
    _require(_near(d['diameter_mm'],seg['diameter']) and _near(d['depth_mm'],seg['depth'])
             and d['segments']==1 and not d['shoulder_face_tags'] and not d['cone_face_tags']
             and d['seed_face_tags']==[tag] and _same(hole['center'],[*c['point'][:2],seg['top_z']]))
    z,Z=a['bounds'][2::3]
    upper,lower=sorted([es[k] for k in c['edge_tags']],key=lambda e:-e['arc_geometry']['center'][2])
    top,entry,origin=_lip(a,fs,es,c,upper,2,1,Z)
    bottom,exit_gap,_=_lip(a,fs,es,c,lower,2,-1,z)
    tags=[tag,top,bottom]
    nr=plan['nx_feature_recognition']
    _require(len(set(tags))==3 and not any(q['face_tag'] in tags for q in nr['threads']))
    n=_bore_parameters(plan,tags)
    _require(_same([n[t+'_POSITION']for t in 'XYZ'],origin)
             and _same([n[t+'_ORIENTATION_D']for t in 'XYZ'],[0,0,-1])
             and _same([n['DEPTH'],n['DIAMETER_1']],[Z-z,2*c['radius']]))
    return dict(item['descriptor'],depth_mm=Z-z,entry_center_mm=origin,access_axis=[0.,0.,1.],
                entry_chamfer_mm=entry,exit_chamfer_mm=exit_gap,rim_face_tags=[top,bottom],
                cylinder_length_mm=seg['depth'])

def capture(plan):
    a=plan.get('analysis',{})
    nr=plan.get('nx_feature_recognition',{})
    if (a.get('units')!='mm' or nr.get('direction')!=[0,0,1]
        or plan.get('workbench_binding',{}).get('hole_intents') or nr.get('threads')
        or any(plan.get(k) for k in ('thread_chains','blind_thread_face_ownership','blind_thread_exclusions'))):return
    rev=plan.get('feature_coverage',{}).get('geometry_review',{})
    fs={f['tag']:f for f in a.get('faces',[])}
    es={e['tag']:e for e in a.get('edges',[])}
    if len(fs)!=len(a.get('faces',[])) or len(es)!=len(a.get('edges',[])):return
    for item in plan.get('template_matches',[]):
        key=item['feature_id']
        if (item.get('kind')!='unknown_bore' or item.get('role')!='hole' or item.get('rows')
            or item['status']!='unsupported' or key not in rev.get('unresolved_ids',[])):continue
        try:d=_vertical(plan,item,fs,es)
        except (KeyError,ValueError,TypeError,IndexError):continue
        # Preserve the raw detector and original table result. Only the verified core
        # can be interpolated in the current setup. The two chamfers need separate checks.
        tags=item['face_tags']+d['rim_face_tags']
        if any(other is not item and set(tags).intersection(other.get('face_tags',[]))
               for other in plan['template_matches']):continue
        rev['details'].append(dict(feature_id=key,entity='round_hole',label='双端倒角通孔',
            basis='NX STEP1HOLE 与 UF 四条同轴整圆核对，按板厚加工直孔段',face_tags=tags,
            dimensions={k:d[k] for k in ('diameter_mm','depth_mm','cylinder_length_mm','entry_chamfer_mm','exit_chamfer_mm')}))
        rev['unresolved_ids'].remove(key)
        rev['classified_records']+=1
        rev['unresolved_groups']=max(len(rev['unresolved_ids']),rev['unresolved_groups']-1)
        item.update(kind='through_bore',descriptor=d,face_tags=tags,status='dimension_candidate',
                    errors=['双端倒角未匹配完整原表，直孔段单独编程'])
        for q in plan['feature_coverage'].get('items',[]):
            if q['feature_id']==key:q.update(entity='round_hole',reason='conditional',note='双端倒角通孔，另核倒角和螺纹要求')

def _side(a,data,group,fs,es):
    normal=data['direction']
    axis,=[i for i,v in enumerate(normal) if v]
    sign=normal[axis]
    _require(axis in (0,1) and sign in (-1,1))
    tags=group['face_tags']
    c,=[fs[k] for k in tags if fs[k]['uf_type']==16]
    _lathe(c,16,axis)
    wall=a['bounds'][axis+(3 if sign>0 else 0)]
    e1,e2=sorted([es[k]for k in c['edge_tags']],key=lambda e:-sign*e['arc_geometry']['center'][axis])
    rim,gap,origin=_lip(a,fs,es,c,e1,axis,sign,wall)
    tip=_other(e2,c,fs)
    _require(sorted(tags)==sorted([c['tag'],rim,tip['tag']]) and tip['uf_type']==17 and tip['sense']==-1
             and len(tip['edge_tags'])==1 and _near(abs(tip['direction'][axis]),1.)
             and _near(tip['uv_bounds'][1]-tip['uv_bounds'][0],math.tau)
             and not tip['attributes'] and tip['attributes_complete'] and 0.<tip['radius2']<math.pi/2)
    center=origin[:]
    center[axis]=c['bounds'][axis+(3 if sign<0 else 0)]
    _ring(e2,a['body_tag'],axis,center,c['radius'])
    depth=sign*(wall-center[axis])
    apex=depth+c['radius']/math.tan(tip['radius2'])
    point=origin[:]
    point[axis]-=sign*apex
    pole=list(tip['point'])
    pole[axis]-=sign*tip['radius']/math.tan(tip['radius2'])
    _require(_same(pole,point) and depth>gap)
    values=_native(data,tags,'STEP1POCKET')
    _require(_same([values[t+'_POSITION']for t in 'XYZ'],origin)
             and _same([values[t+'_ORIENTATION_D']for t in 'XYZ'],[-v for v in normal])
             and _same([values['DEPTH_1'],values['DIAMETER_1']],[depth,2*c['radius']])
             and abs(values['DEPTH']-apex)<.01)
    return ('%s%s 侧向锥底盲孔 · Ø%g · 直深 %g · 钻尖 %g° · 入口 C%g'%(
        '+' if sign>0 else '-', 'XY'[axis],2*c['radius'],depth,math.degrees(2*tip['radius2']),gap))

def notes(plan):
    """List verified, off-axis groups separately from the +Z operation queue."""
    from collections import Counter
    q=plan.get('process_lookup') or {}
    items=q.get('items',[])
    cores=[t for t in items if t.get('dimensions',{}).get('rim_face_tags') and t.get('level')=='P4']
    review=plan.get('face_review')
    if review:
        import WorkbenchFaceReview
        summary=WorkbenchFaceReview.summary(review)
        notes=['正面通孔 %d 个，孔口倒角另加工。侧孔需另设基准，未推断螺纹。'%len(cores)] if cores else []
        return notes+[' · '.join(row) for row in summary if row[0] in ('开口圆弧通槽','换向加工')]
    if not cores:return []
    a=plan['analysis'];nr=plan['nx_feature_recognition']
    fs={f['tag']:f for f in a['faces']}
    es={e['tag']:e for e in a['edges']}
    occupied={k for t in items for k in t.get('face_tags',[]) if t.get('level')!='REF'}
    groups=Counter()
    for key,data in nr.get('other_directions',{}).items():
        if key not in ('-X','+X','-Y','+Y'):continue
        for g in data.get('features',[]):
            tags=g.get('face_tags',[])
            if len(tags)!=3 or occupied.intersection(tags):continue
            try:title=_side(a,data,g,fs,es)
            except (ValueError,TypeError,IndexError,KeyError):continue
            groups[title]+=1
            occupied.update(tags)
    return ['正面通孔 %d 个，孔口倒角另加工。侧孔需另设基准，未推断螺纹。'%len(cores)]+[
        '%s × %d（待换向）'%(k,v) for k,v in sorted(groups.items())]
