"""Supplement directional CAM recognition on the same optimized NX body.
Only native + checked UF geometry may resolve a bore. Other suggestions are evidence.
"""
from collections import Counter
import math

from WorkbenchRimBores import _require, _same, _near, _other, _native, _side


def inventory(part,body):
    return (sorted(int(t.Tag) for t in part.CAMFeatures),
            sorted(int(t.Tag) for t in part.CAMSetup.CAMOperationCollection),
            sorted(int(t.Tag) for t in body.GetFaces()),
            sorted(int(t.Tag) for t in body.GetEdges()))


def suggest(part,body,nx,analysis,preparation=None):
    """Query each solid face. Keep overlapping suggestions separate until proven."""
    session=nx.Session.GetSession()
    allowed=sorted(f['tag'] for f in analysis['faces'])
    if (part.Tag!=session.Parts.Work.Tag or body.Tag!=analysis['body_tag'] or
            body.OwningPart.Tag!=part.Tag or analysis['part_tag']!=part.Tag or
            not body.IsSolidBody or body.IsOccurrence or not allowed or
            (preparation and (preparation['body_tag']!=body.Tag or preparation['face_tags']!=allowed))):
        raise ValueError('预处理实体与特征识别实体不一致，请重新打开自动编程')
    before=inventory(part,body)
    if before[2]!=allowed or before[3]!=sorted(e['tag'] for e in analysis['edges']):
        raise ValueError('优化后的拓扑已变化，请重新分析')
    result=dict(schema='xc.face_review/1',preparation=preparation,body_tag=int(body.Tag),
                scanned=0,groups=[],errors=[],failed_seeds=[],open_profiles=[],side_holes=[])
    lookup=getattr(part.CAMSetup,'FindFeaturesForMachiningSuggestion',None)
    if not lookup:
        result['errors'].append('NX 未提供逐面识别接口')
        return result
    import xc_nx_features as native
    seen={}
    faces=set(allowed)
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XCTOOL 逐面识别')
    try:
        for face in body.GetFaces():
            seed=int(face.Tag)
            try:
                objects=lookup([face]) or ()
                for suggestion in objects:
                    tags=tuple(sorted(int(f.Tag) for f in suggestion.GetFaces()))
                    if seed not in tags or len(set(tags))!=len(tags) or not faces.issuperset(tags):
                        result['errors'].append('面 %d 返回了其他区域，已排除'%seed)
                        continue
                    kind=str(suggestion.Type)
                    key=kind,tags
                    group=seen.setdefault(key,dict(type=kind,face_tags=list(tags),seeds=[]))
                    if seed not in group['seeds']:group['seeds'].append(seed)
                    if kind in ('STEP1HOLE','STEP1POCKET'):
                        params=native.native_parameters(suggestion,nx)
                        if group.setdefault('parameters',params)!=params or params.get('errors'):
                            group['inconsistent']=True
                result['scanned']+=1
            except (nx.NXException,AttributeError,RuntimeError,ValueError,TypeError) as exc:
                result['failed_seeds'].append(seed)
                result['errors'].append('面 %d · %s'%(seed,str(exc)))
    finally:
        session.UndoToMark(mark,None)
        session.DeleteUndoMark(mark,None)
        if inventory(part,body)!=before:
            raise ValueError('逐面识别回退后实体或 CAM 有变化，已停止匹配')
    result['groups']=list(seen.values())
    return result


def _open_profile(a,nr,tags,fs,es):
    """A native STEP1HOLE may actually describe a trimmed arc in a side opening."""
    cyl,=[fs[t] for t in tags if fs[t]['uf_type']==16]
    z,Z=a['bounds'][2::3]
    u,v=cyl['uv_bounds'][:2]
    r=cyl['radius']
    _require(cyl['sense']==-1 and _near(abs(cyl['direction'][2]),1.)
             and 0<r and math.pi<v-u<math.tau-1e-6 and len(cyl['edge_tags'])==4)
    edges=[es[t] for t in cyl['edge_tags']]
    _require(all(e['body_tag']==a['body_tag'] and len(e['face_tags'])==2 for e in edges))
    lower,upper=sorted([e for e in edges if e['circular']],key=lambda e:e['arc_geometry']['center'][2])
    left,right=[e for e in edges if e['linear']]
    walls=[_other(e,cyl,fs) for e in (left,right)]
    _require(all(w['uf_type']==22 and _near(w['normal'][2],0.) for w in walls)
             and _same(walls[0]['normal'],[-v for v in walls[1]['normal']]))
    ends=[sorted(e['vertices'],key=lambda t:t[2]) for e in (left,right)]
    _require(all(_same(lo[:2],hi[:2]) and lo[2]<hi[2] for lo,hi in ends))
    width=math.dist(ends[0][0][:2],ends[1][0][:2])
    _require(width>1e-6 and _near(width,2*r*math.sin((v-u)*.5)))
    origin=[*cyl['point'][:2],Z]
    n=_native(nr,tags,'STEP1HOLE')
    _require(_same([n[k+'_POSITION'] for k in 'XYZ'],origin)
             and _same([n[k+'_ORIENTATION_D'] for k in 'XYZ'],[0,0,-1])
             and _same([n['DEPTH'],n['DIAMETER_1']],[Z-z,2*r]))
    matched={cyl['tag']}
    for i,(e,bound,sign) in enumerate(((lower,z,-1),(upper,Z,1))):
        arc=e['arc_geometry']
        h=cyl['bounds'][2+3*i]
        _require(_near(arc['sweep_radians'],v-u) and _near(arc['radius'],r)
                 and _same(arc['center'],[*origin[:2],h]) and _near(abs(arc['axis'][2]),1.)
                 and all(any(_same(end[i],pt) for pt in e['vertices']) for end in ends))
        endface=_other(e,cyl,fs)
        if endface['uf_type']==17:
            _require(_near(endface['radius2'],math.pi/4) and endface['sense']==-1
                     and 0<sign*(bound-h)<=min(2.,r))
            matched.add(endface['tag'])
            outer,=[es[t] for t in endface['edge_tags'] if t!=e['tag'] and es[t]['circular']]
            out=outer['arc_geometry']
            _require(outer['body_tag']==a['body_tag'] and _same(out['center'],[*origin[:2],bound])
                     and _near(out['radius'],r+abs(bound-h)))
            endface=_other(outer,endface,fs)
        else:_require(_near(h,bound))
        _require(endface['uf_type']==22 and _near(endface['normal'][2],sign)
                 and _near(endface['point'][2],bound))
    _require(matched==set(tags))
    return dict(face_tags=sorted(matched),walls=[w['tag'] for w in walls],radius_mm=r,
                arc_deg=math.degrees(v-u),opening_mm=width,depth_mm=Z-z)


def classify(plan):
    """Record alternate setups once and reconcile face ownership after UF checks."""
    a=plan['analysis']
    nr=plan.get('nx_feature_recognition') or {}
    review=plan['face_review']
    from xc_multiview import _active,conflicting_views
    conflicts=conflicting_views(nr)
    preparation=review.get('preparation') or {}
    if 'face_trace' in preparation:
        import WorkbenchFaceTrace
        trace=preparation['face_trace']
        WorkbenchFaceTrace.compare(trace,preparation,a)
        # The preparation object is shared with repeated previews. Only split
        # this receipt's copy, keeping the original review schema unchanged.
        plan['face_trace']=trace
        review['preparation']={k:v for k,v in preparation.items() if k!='face_trace'}
    fs={t['tag']:t for t in a['faces']}
    es={t['tag']:t for t in a['edges']}
    items=plan.get('template_matches',[])
    owners=Counter(tuple(sorted(it['face_tags'])) for it in items)
    recognized={};clipped={}
    for it in items:
        key=tuple(sorted(it['face_tags']))
        if owners[key]!=1 or not key or not set(key)<=fs.keys() or len(set(key))!=len(key):continue
        d=it.get('descriptor',{})
        if it.get('kind')=='through_bore' and d.get('rim_face_tags'):recognized[key]=it['feature_id']
        if it.get('kind')=='clipped_countersink' and d.get('native_basis')=='uf_clipped_rim':
            clipped[key]=it['feature_id']
    for item in nr.get('regions',[]):
        key=tuple(sorted(item['face_tags']))
        if (item['axis'],frozenset(key)) in conflicts:continue
        if (key in recognized and 'STEP1HOLE' in item['types'] and item['axis'] in ('+Z','-Z')
                and _active(nr,item['axis']) and set(item.get('feature_ids',[]))<={recognized[key]}):
            item.setdefault('initial_link',item['link'])
            item.update(link='exact' if item['axis']=='+Z' else 'other_setup',feature_ids=[recognized[key]])
    for group in nr.get('features',[]):
        tags=group['face_tags']
        key=tuple(sorted(tags))
        if ('+Z',frozenset(tags)) in conflicts:continue
        if (_active(nr,'+Z') and key in clipped and {v['type'] for v in group.get('observations',[])}=={'STEP1HOLE'}
                and set(group.get('overlaps',[]))<={clipped[key]}):
            group.update(link='exact',feature_id=clipped[key])
        if (_active(nr,'+Z') and key in recognized and
                set(group.get('overlaps',[]))<={recognized[key]} and
                any(o.get('type')=='STEP1HOLE' for o in group.get('observations',[]))):
            group.update(link='exact',feature_id=recognized[key])
            for it in plan['feature_coverage'].get('items',[]):
                if it.get('feature_id')==recognized[key] and 'STEP1HOLE' not in it.get('nx_types',[]):
                    it.setdefault('nx_types',[]).append('STEP1HOLE')
            continue
        if len(tags) not in (1,2,3) or not any(o['type']=='STEP1HOLE' for o in group['observations']):continue
        try:profile=_open_profile(a,nr,tags,fs,es)
        except (ValueError,KeyError,TypeError,IndexError):continue
        if profile not in review['open_profiles']:review['open_profiles'].append(profile)
    occupied={t for it in plan.get('template_matches',[]) for t in it.get('face_tags',[]) if it.get('role')=='hole'}
    options=set()
    for direction,data in nr.get('other_directions',{}).items():
        if direction not in ('-X','+X','-Y','+Y') or not _active(nr,direction):continue
        for g in data.get('features',[]):
            tags=g.get('face_tags',[])
            if (direction,frozenset(tags)) in conflicts:continue
            if len(tags)!=3 or len(set(tags))!=3 or occupied.intersection(tags):continue
            try:title=_side(a,data,g,fs,es)
            except (ValueError,KeyError,TypeError,IndexError):continue
            options.add((tuple(sorted(tags)),title))
    counts=Counter(t for tags,_ in options for t in tags)
    for tags,title in sorted(options):
        row=dict(label=title,face_tags=list(tags))
        if all(counts[t]==1 for t in tags) and row not in review['side_holes']:
            review['side_holes'].append(row)


_UNIFORM_STEPS=64
_EXTRA_PROBES=64
MAX_RAY_PROBES=1+_UNIFORM_STEPS+_EXTRA_PROBES
# xc_native_features.enrich uses a 3 by 3 UV grid. A larger snapshot must
# not silently turn an exceeded face budget into a clear direction.
MAX_FACE_PROBES=3*3*6*MAX_RAY_PROBES


def _plane_sections(analysis):
    """Index measured planes. Their projections only select additional queries."""
    stations=[[],[],[]]
    for f in analysis['faces']:
        if f.get('uf_type')!=22:continue
        normal=f.get('normal') or ()
        b=f.get('bounds') or ()
        if (not isinstance(normal,(tuple,list)) or not isinstance(b,(tuple,list))
                or len(normal)!=3 or len(b)!=6 or not all(type(x) in (int,float) and math.isfinite(x)
                for x in (*normal,*b)) or any(b[j]>b[j+3] for j in range(3))):continue
        if abs(math.hypot(*normal)-1)>1.e-6:continue
        p=next((v for v in (f.get('point'),f.get('normal_sample_point'))
                if isinstance(v,(list,tuple)) and len(v)==3 and
                all(type(x) in (float,int) and math.isfinite(x) for x in v)),None)
        directions=[i for i,n in enumerate(normal) if abs(n)>1.e-8]
        for i in directions:
            if len(directions)>1:
                # The centre of a trimmed face box need not lie on its plane.
                coordinate=(normal,p) if p is not None else None
            elif p is not None and b[i]<=p[i]<=b[i+3]:
                coordinate=p[i]
            elif abs(b[i+3]-b[i])<=1.e-6:
                coordinate=(b[i]+b[i+3])*.5
            else:continue
            stations[i].append((coordinate,b))
    return stations


def _stops(sections,point,index,sign,limit,span):
    stops=set()
    lo,hi=sorted((point[index],limit))
    for plane,b in sections:
        if b[index]>hi or b[index+3]<lo or any(
                not b[j]<=point[j]<=b[j+3] for j in range(3) if j!=index):continue
        if plane is None:return None
        if isinstance(plane,tuple):
            n,anchor=plane
            # Signed distance along this ray, not distance along the plane normal.
            offset=math.fsum(n[j]*(anchor[j]-point[j]) for j in range(3))/(sign*n[index])
            if not math.isfinite(offset):return None
            if not b[index]<=point[index]+sign*offset<=b[index+3]:continue
        else:
            offset=(plane-point[index])*sign
        if 0<=offset<=span:stops.add(offset)
    return sorted(stops)


def _ray(point,sign,limit,contains,index=2,*,sections=()):
    # A clear point sample is not a swept cutter or a holder-clearance proof.
    span=(limit-point[index])*sign
    if not math.isfinite(span) or span<0:return None
    # On a bounding plane the outward span is zero. Probe the exterior
    # once, never turn around and re-test the starting point as an obstacle.
    steps=min(_UNIFORM_STEPS,math.ceil(span))
    for i in range(steps+1):
        sample=list(point)
        offset=(min(.02,span/2) if span else .02) if i==0 else span*i/steps
        sample[index]+=sign*offset
        if sample[index]==point[index]:return None
        result=contains(sample)
        if type(result) is not int:return None
        if result in (1,3):return True
        if result!=2:return None
    # A narrow bridge can lie entirely between two uniform samples. Use
    # observed plane pairs to request actual point classifications. Do not
    # infer material from bounds, which can straddle openings and holes.
    if steps and sections:
        stops=_stops(sections,point,index,sign,limit,span)
        if stops is None:return None
        extra=0
        for low,high in zip(stops,stops[1:]):
            if high-low>=span/steps:continue
            extra+=1
            if extra>_EXTRA_PROBES:return None
            sample=list(point)
            sample[index]+=sign*(low+high)*.5
            if not low<(sample[index]-point[index])*sign<high:return None
            result=contains(sample)
            if type(result) is not int:return None
            if result in (1,3):return True
            if result!=2:return None
    return False


def _interior(face,bounds):
    """Use every distinct verified interior point from the existing trimmed grid."""
    if len(bounds)!=6 or not all(math.isfinite(x) for x in bounds):return []
    points=[]
    for sample in face.get('normal_samples') or ():
        if (sample.get('trimmed_membership_verified') is not True or
                type(sample.get('containment')) is not int or sample['containment']!=1):continue
        p=sample.get('point')
        if (not isinstance(p,(list,tuple)) or len(p)!=3 or
                not all(type(x) in (int,float) and math.isfinite(x) and bounds[j]<=x<=bounds[j+3]
                        for j,x in enumerate(p))):return []
        if tuple(p) not in points:points.append(tuple(p))
    return points


def _sample_axis(points,bounds,contains,index,sign,sections=()):
    limit=bounds[index+(3 if sign>0 else 0)]
    hits=set()
    for point in points:
        result=_ray(point,sign,limit,contains,index,sections=sections)
        if result is None:return '待核实'
        hits.add(result)
    if len(hits)>1:return '部分遮挡'
    if not hits:return '待核实'
    return '有遮挡' if True in hits else '未见遮挡'


def direction(face,bounds,contains):
    """Legacy two-sided Z summary for callers that request this projection."""
    points=_interior(face,bounds)
    pair=tuple(_sample_axis(points,bounds,contains,2,s) for s in (1,-1))
    return {('有遮挡','未见遮挡'):'-Z',('未见遮挡','有遮挡'):'+Z',
            ('未见遮挡','未见遮挡'):'两侧未见遮挡',('有遮挡','有遮挡'):'两侧有遮挡'}.get(pair,'待核实')


def _directions(face,bounds,contains,sections=((),(),())):
    points=_interior(face,bounds)
    if not points:return '待核实'
    results={}
    used=0
    def probe(point):
        nonlocal used
        if used>=MAX_FACE_PROBES:return None
        used+=1
        return contains(point)
    for i,letter in enumerate('XYZ'):
        for sign,prefix in ((1,'+'),(-1,'-')):
            state=_sample_axis(points,bounds,probe,i,sign,sections[i])
            results.setdefault(state,[]).append(prefix+letter)
    return ' · '.join('/'.join(names)+' '+state for state,names in results.items())


def surface_groups(analysis,review,contains,*,labels=None):
    """Group residual surfaces for review. Keep unresolved faces and directions visible."""
    active=set(review['unassigned']) if 'unassigned' in review else set().union(*(
        review.get(k,[]) for k in ('remaining_faces','other_setup_faces','transition_only')))
    groups={}
    sections=_plane_sections(analysis) if active else ((),(),())
    for f in analysis['faces']:
        if f['tag'] not in active:continue
        try:axis=_directions(f,analysis['bounds'],contains,sections)
        except (RuntimeError,TypeError,ValueError,AttributeError,KeyError,ArithmeticError):axis='待核实'
        label='曲面' if f['uf_type']!=22 else '平面'
        if label=='平面' and f.get('normal') and abs(abs(f['normal'][2])-math.sqrt(.5))<1.e-6:
            label='45° 斜面'
        label=(labels or {}).get(f['tag'],label)
        groups.setdefault((axis,label),[]).append(f['tag'])
    return [dict(axis=d,label=l,face_tags=sorted(tags)) for (d,l),tags in sorted(groups.items())]


def evaluate_surfaces(plan,body,nx):
    import NXOpen.UF
    import WorkbenchFeatureMap as fmap
    # Include transition-only and other-view faces, but exclude those already
    # accounted for by a checked side recess or an exterior datum.
    geometry=fmap.build(plan)
    if body.Tag!=plan['analysis']['body_tag']:raise ValueError('方向采样实体与已分析实体不一致')
    model=nx.UF.UFSession.GetUFSession().Modeling
    def contains(pt):
        try:return model.AskPointContainment(pt,body.Tag)
        except nx.NXException:return None
    labels=fmap.review_sources(plan,geometry)[1] if geometry['unassigned'] else {}
    plan['face_review']['surfaces']=surface_groups(plan['analysis'],geometry,contains,labels=labels)


def profile_text(item):
    return 'R%g · %.2f° · 开口 %g mm · 深 %g mm · 轮廓待复核，不钻孔'%(
        item['radius_mm'],item['arc_deg'],item['opening_mm'],item['depth_mm'])


def summary(review):
    lines=[]
    if review['preparation']:
        import WorkbenchFaces
        lines.append(('识别前优化',WorkbenchFaces.summary(review['preparation'])))
    import WorkbenchFeatureMap as fmap
    lines.extend(fmap.summary(review.get('coverage')))
    lines.append(('NX 逐面识别','单面查询成功 %d 面 · 去重 %d 组建议 · 原始提示 %d 项'%(
        review['scanned'],len(review['groups']),len(review['errors']))))
    for item in review['open_profiles']:lines.append(('开口圆弧通槽',profile_text(item)))
    for label,n in Counter(g['label'] for g in review['side_holes']).items():
        lines.append(('换向加工',label+' × %d'%n))
    for group in review.get('surfaces',[]):
        lines.append(('未归属面 · 方向采样',group['axis']+' · '+group['label']+' %d 面 · 仅供复核'%len(group['face_tags'])))
    recovered=(review.get('coverage') or {}).get('recovered_seeds',[])
    for error in review['errors'][:3]:
        label='单面查询失败 · 同组已补证' if any(error.startswith('面 %d · '%t) for t in recovered) else '逐面提示'
        lines.append((label,error))
    return lines
