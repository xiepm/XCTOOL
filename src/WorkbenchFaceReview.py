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
                    tags=tuple(sorted(set(int(f.Tag) for f in suggestion.GetFaces())))
                    if seed not in tags or not faces.issuperset(tags):
                        result['errors'].append('面 %d 返回了其他区域，已排除'%seed)
                        continue
                    kind=str(suggestion.Type)
                    key=kind,tags
                    group=seen.setdefault(key,dict(type=kind,face_tags=list(tags),seeds=[]))
                    if seed not in group['seeds']:group['seeds'].append(seed)
                    if kind in ('STEP1HOLE','STEP1POCKET'):
                        params=native.native_parameters(suggestion,nx)
                        if group.setdefault('parameters',params)!=params:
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
    fs={t['tag']:t for t in a['faces']}
    es={t['tag']:t for t in a['edges']}
    recognized={tuple(sorted(it['face_tags'])):it['feature_id'] for it in plan.get('template_matches',[])
                if it.get('kind')=='through_bore' and it.get('descriptor',{}).get('rim_face_tags')}
    clipped={tuple(sorted(it['face_tags'])):it['feature_id'] for it in plan.get('template_matches',[])
             if it.get('kind')=='clipped_countersink' and it.get('descriptor',{}).get('native_basis')=='uf_clipped_rim'}
    for item in nr.get('regions',[]):
        key=tuple(sorted(item['face_tags']))
        if key in recognized and 'STEP1HOLE' in item['types'] and item['axis'] in ('+Z','-Z'):
            item.update(link='exact',feature_ids=[recognized[key]])
    for group in nr.get('features',[]):
        tags=group['face_tags']
        key=tuple(sorted(tags))
        if (key in clipped and {v['type'] for v in group.get('observations',[])}=={'STEP1HOLE'}
                and set(group.get('overlaps',[]))<={clipped[key]}):
            group.update(link='exact',feature_id=clipped[key])
        if key in recognized:
            group.update(link='exact',feature_id=recognized[key])
            for it in plan['feature_coverage'].get('items',[]):
                if it.get('feature_id')==recognized[key] and 'STEP1HOLE' not in it.get('nx_types',[]):
                    it.setdefault('nx_types',[]).append('STEP1HOLE')
            continue
        if len(tags) not in (1,2,3) or not any(o['type']=='STEP1HOLE' for o in group['observations']):continue
        try:profile=_open_profile(a,nr,tags,fs,es)
        except (ValueError,KeyError,TypeError,IndexError):continue
        review['open_profiles'].append(profile)
    occupied={t for it in plan.get('template_matches',[]) for t in it.get('face_tags',[]) if it.get('role')=='hole'}
    for direction,data in nr.get('other_directions',{}).items():
        if direction not in ('-X','+X','-Y','+Y'):continue
        for g in data.get('features',[]):
            tags=g.get('face_tags',[])
            if len(tags)!=3 or occupied.intersection(tags):continue
            try:title=_side(a,data,g,fs,es)
            except (ValueError,KeyError,TypeError,IndexError):continue
            review['side_holes'].append(dict(label=title,face_tags=tags))
            occupied.update(tags)


def _ray(point,sign,limit,contains):
    # A clear point sample is not a swept cutter or a holder-clearance proof.
    span=(limit-point[2])*sign
    if not math.isfinite(span) or span<0:return None
    steps=min(64,max(1,math.ceil(span)))
    for i in range(steps+1):
        offset=.02 if i==0 else max(.02,span*i/steps)
        result=contains([point[0],point[1],point[2]+sign*offset])
        if result in (1,3):return True
        if result!=2:return None
    return False


def direction(face,bounds,contains):
    points=[v['point'] for v in face.get('normal_samples',[])
            if v.get('trimmed_membership_verified') and v.get('containment')==1]
    if not points:return '待核实'
    votes=set()
    for point in (points[0],points[len(points)//2],points[-1]):
        up=_ray(point,1,bounds[5],contains)
        down=_ray(point,-1,bounds[2],contains)
        if None in (up,down):return '待核实'
        votes.add({(True,False):'-Z',(False,True):'+Z',
                   (False,False):'两侧未见遮挡',(True,True):'两侧有遮挡'}[up,down])
    return votes.pop() if len(votes)==1 else '待核实'


def surface_groups(analysis,review,contains):
    """Group residual surfaces for review. Keep unresolved faces and directions visible."""
    active=set(review.get('remaining_faces',[]))
    groups={}
    for f in analysis['faces']:
        if f['tag'] not in active:continue
        try:axis=direction(f,analysis['bounds'],contains)
        except (RuntimeError,TypeError,ValueError,AttributeError):axis='待核实'
        label='曲面' if f['uf_type']!=22 else '平面'
        if label=='平面' and abs(abs(f['normal'][2])-math.sqrt(.5))<1.e-6:
            label='45° 斜面'
        groups.setdefault((axis,label),[]).append(f['tag'])
    return [dict(axis=d,label=l,face_tags=tags) for (d,l),tags in sorted(groups.items())]


def evaluate_surfaces(plan,body,nx):
    import NXOpen.UF
    geometry=plan.get('feature_coverage',{}).get('geometry_review',{})
    model=nx.UF.UFSession.GetUFSession().Modeling
    def contains(pt):
        try:return model.AskPointContainment(pt,body.Tag)
        except nx.NXException:return None
    plan['face_review']['surfaces']=surface_groups(plan['analysis'],geometry,contains)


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
