"""Validate through-pilot solids for counterbores or second-setup edge breaks."""
import math
from WorkbenchRimRows import REAR
from WorkbenchCsvExterior import require

MARKER='XC_PREBORE_BLANK'
TABLES={'deecdc733da1976d37f36d5d9af4af48bdd2729a6e171ec87d8ba4199558526f': 20, 'bbda19d65ef112fb3694b00629e3ba1b4718135b4b3ff1fb4db39f4f8c91ddaa': 22}
LIB='8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f'
PAIRS={'bbda19d65ef112fb3694b00629e3ba1b4718135b4b3ff1fb4db39f4f8c91ddaa': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {192: (201,
                                                                             ('ffbbf61e00ab71dd74b74ce846354acaed076977abccf8fd8cdb9cf280341e45',
                                                                              '49a35575e66c72ec1572caece6a8da3640578351052d622b8cdf62e5b1b842df',
                                                                              'c3c746e8ba9a08d693b91db435b2d0e2889eea8cc88889040b6b5fc11ff0c385')),
                                                                       208: (217,
                                                                             ('ed0977fe0db09119fbe491c95e0e77b43c2fdd8a749d24e048abf1a3229e3b35',
                                                                              '4ebcf869469c6817aaf7a3da489db4db9b0d68c1bfdcc6d7148425bffee71410',
                                                                              '37d55dfabf95e03c0ff6ec376d6762c08e03c90ac83de58d0ac0cd62a29d0a4b'))}),
 'deecdc733da1976d37f36d5d9af4af48bdd2729a6e171ec87d8ba4199558526f': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {192: (201,
                                                                             ('3201e7b6519e4ca4c056078d95deca1d33fb55f713494ef32bc9ab95e003fd71',
                                                                              '9f92bbb824f6505c3e935e9ec8ed97681ffed9e12d415a10c2f2617b4b7130d7',
                                                                              '4964434f468ab6c15ef940f1f9452fe17829d314f4be5e29685ec0718eec62b7')),
                                                                       208: (217,
                                                                             ('9e0c0c853c09fc3c1b40f89eba751ec70aa425565bb65b457e17024207b3d003',
                                                                              'b806504f3c34601cac9e636102914b18acd6c84e654fb86b8104087508dc27de',
                                                                              'ae0263fd05d321408d36d52d4406c3b26e7e08e8a5c5176c5501f63370dd2ba7'))})}
RECORDS={'3201e7b6519e4ca4c056078d95deca1d33fb55f713494ef32bc9ab95e003fd71': ('DK-6061', '孔粗D6', 'CylinderMillingBuilder', 'D6', '26:11997', '13'),
 '37d55dfabf95e03c0ff6ec376d6762c08e03c90ac83de58d0ac0cd62a29d0a4b': ('DK-6061', '孔侧', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 '4964434f468ab6c15ef940f1f9452fe17829d314f4be5e29685ec0718eec62b7': ('DK-6061', '孔侧E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 '49a35575e66c72ec1572caece6a8da3640578351052d622b8cdf62e5b1b842df': ('DK-6061', '孔底E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 '4ebcf869469c6817aaf7a3da489db4db9b0d68c1bfdcc6d7148425bffee71410': ('DK-6061', '孔底', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 '9e0c0c853c09fc3c1b40f89eba751ec70aa425565bb65b457e17024207b3d003': ('DK-6061', '孔粗', 'CylinderMillingBuilder', 'D10', '24:11082', '13'),
 '9f92bbb824f6505c3e935e9ec8ed97681ffed9e12d415a10c2f2617b4b7130d7': ('DK-6061', '孔底E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 'ae0263fd05d321408d36d52d4406c3b26e7e08e8a5c5176c5501f63370dd2ba7': ('DK-6061', '孔侧', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 'b806504f3c34601cac9e636102914b18acd6c84e654fb86b8104087508dc27de': ('DK-6061', '孔底', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 'c3c746e8ba9a08d693b91db435b2d0e2889eea8cc88889040b6b5fc11ff0c385': ('DK-6061', '孔侧E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 'ed0977fe0db09119fbe491c95e0e77b43c2fdd8a749d24e048abf1a3229e3b35': ('DK-6061', '孔粗', 'CylinderMillingBuilder', 'D10', '24:11082', '13'),
 'ffbbf61e00ab71dd74b74ce846354acaed076977abccf8fd8cdb9cf280341e45': ('DK-6061', '孔粗D6', 'CylinderMillingBuilder', 'D6', '26:11997', '13')}

def close(x,y):return abs(x-y)<1.e-6
def same(v,w):return math.dist(v,w)<1.e-6

def blank(part,nx,bounds):
    import NXOpen.UF
    stock,=[b for b in part.Bodies if b.IsSolidBody and not b.IsOccurrence and b.Name==MARKER]
    require(stock.IsBlanked and stock.OwningPart.Tag==part.Tag,'缺少隐藏的独立底孔毛坯')
    uf=nx.UF.UFSession.GetUFSession()
    require(same(uf.ModlGeneral.AskBoundingBox(stock.Tag),bounds),'毛坯外尺寸不符')
    x,y,z,X,Y,Z=bounds
    fs={f.Tag:f for f in stock.GetFaces()}
    native={k:uf.Modeling.AskFaceData(k)for k in fs}
    axes=[k for k,t in native.items() if t[0]==16]
    require(1<=len(axes)<=12 and len(fs)==6+len(axes),'预钻毛坯要求六个外平面和完整圆柱通孔')
    edges={k:{e.Tag for e in v.GetEdges()}for k,v in fs.items()}
    pilots=[]
    for tag in axes:
        _,pt,w,box,r,_,sense=native[tag]
        u,v=pt[:2]
        a,b,_,_=uf.Modeling.AskFaceUvMinmax(tag)
        require(r>0. and sense==-1 and min(u-x,v-y,X-u,Y-v)>r and close(abs(w[2]),1.)
            and same(box,[u-r,v-r,z,u+r,v+r,Z]) and close(b-a,2*math.pi)
            and len(edges[tag])==2,'毛坯底孔轴线、开口或直径异常')
        require(all(math.dist(q['center_xy'],[u,v])>r+q['diameter']/2 for q in pilots),'预钻孔相交')
        pilots.append(dict(center_xy=[float(u),float(v)],diameter=2.*r))
    pilots.sort(key=lambda q:tuple(round(v,7) for v in q['center_xy']))
    for axis in range(3):
        for sign in (-1,1):
            normal=[0.,0.,0.];normal[axis]=sign
            target=list(bounds);target[axis if sign>0 else axis+3]=target[axis+3 if sign>0 else axis]
            tag,=[k for k,d in native.items() if d[0]==22 and same(d[3],target) and
                  same([v*d[-1]for v in d[2]],normal)]
            require(len(edges[tag])==(4+len(axes) if axis==2 else 4) and
                   all(len(edges[tag]&edges[hole])==(1 if axis==2 else 0)for hole in axes),
                   '底孔未贯通或侧面异常')
    return stock,dict(name=MARKER,bounds=list(bounds),**(pilots[0]if len(pilots)==1 else dict(holes=pilots)))

def openings(data):
    return data['holes'] if 'holes'in data else [dict(center_xy=data['center_xy'],diameter=data['diameter'])]

def same_pilots(a,b):
    left=openings(a);right=openings(b)
    return (a['name']==b['name']==MARKER and same(a['bounds'],b['bounds']) and len(left)==len(right)
        and all(same(x['center_xy'],y['center_xy']) and close(x['diameter'],y['diameter']) for x,y in zip(left,right)))


def capture(part,nx,p):
    ref=p['workbench_binding']['resources']['hole']
    if ref['sha256'] not in REAR:return
    bodies=p['analysis']['bodies']
    if not any(t['solid'] and t['blanked']for t in bodies):return
    try:
        stock,meta=blank(part,nx,p['analysis']['bounds'])
        require(len(bodies)==2 and any(t['tag']==stock.Tag for t in bodies)
            and not p['config']['setup_binding']['blank'],'要求独立二次装夹毛坯且不覆盖已有 NX 毛坯')
        p['workbench_binding']['prebore']=meta
    except (ValueError,KeyError,TypeError,IndexError):return

def bind(ctx,nx,p):
    import complex_cam as cc
    setup=ctx['setup'];stock,data=blank(ctx['part'],nx,ctx['bounds'])
    require(data==p['workbench_binding']['prebore'],'预钻底孔毛坯已变更')
    with cc._core._builder(setup.CAMGroupCollection.CreateMillGeomBuilder(ctx['wp']))as b:
        require(set(cc._core._tags(b.PartGeometry))=={ctx['body'].Tag} and
            b.BlankGeometry.BlankDefinitionType==nx.CAM.GeometryGroup.BlankDefinitionTypes.AutoBlock,
            '源零件几何或自动毛坯状态变化')
        b.BlankGeometry.BlankDefinitionType=nx.CAM.GeometryGroup.BlankDefinitionTypes.FromGeometry
        cc._core._geometry_binding(b,'BlankGeometry',[stock])
        cc._core._commit(b)
    check(ctx['part'],nx,ctx['wp'],ctx['body'],p)

def check(part,nx,wp,target,p):
    import complex_cam as cc
    stock,data=blank(part,nx,p['analysis']['bounds'])
    expect=p['workbench_binding']['prebore']
    require(same_pilots(data,expect) and target.Tag!=stock.Tag,'底孔实体或毛坯位置变化')
    with cc._core._builder(part.CAMSetup.CAMGroupCollection.CreateMillGeomBuilder(wp))as b:
        require(cc._core._tags(b.PartGeometry)==[target.Tag] and cc._core._tags(b.BlankGeometry)==[stock.Tag]
            and b.BlankGeometry.BlankDefinitionType==nx.CAM.GeometryGroup.BlankDefinitionTypes.FromGeometry,
            '必须绑定带预钻底孔的实体毛坯')
    return True


def candidate(p,item,ref):
    # Retain the original matcher result. Resolve only the multi-depth ambiguity
    # when BOTH interpretations agree and the exact original block is unique.
    key=item['feature_id'];h=ref['sha256']
    m=p['original_hole_matches'][key]
    require(item['kind']=='stepped_through_bore' and item['role']=='hole' and item['source']==ref and
        m['source_identity_verified'] and m['source']['sha256']==h and m['source']['path']==ref['path']
        and m['feature']['source']['geometry_adapter']=='two-stage axial through counterbore with annular shoulder'
        and m['status']=='unknown' and item['status'] in ('unknown','dimension_candidate') and
        m['errors']==item['errors']==['UNRESOLVED_CONDITIONAL_CANDIDATES'] and not item['threads']
        and any(set(g['face_tags'])==set(item['face_tags']) and any(o['mode']=='Parametric' and
            o['type']=='STEP2HOLE' for o in g['observations']) for g in item['nx_features']),'未确认 NX 两段通孔')
    c,=[q for q in m['candidates'] if q['status']!='rejected']
    line=c['source']['line'];start,keys=PAIRS[h][2][line]
    require(c['status']=='unknown' and c['diagnostics']==['MULTI_DEPTH_OR_SELECTOR_UNQUALIFIED'] and
        c['block_id']==h+':'+str(line) and c['source']['sha256']==h and
        c['row_lines']==list(range(start,start+len(keys))) and c['tier']=='generic' and
        len(c['segment_checks'])==2 and all(g['status']=='matched' and not g['diagnostics']
        and g['depth_filter_enabled'] and g['segment_line']==line+4+i and not g.get('end_extension_present')
        and g['block_id']==c['block_id'] and g['predicates']==dict(color_enabled=False,attribute_enabled=False,
            color=0,attribute_title='',attribute_value='') for i,g in enumerate(c['segment_checks'])),
        '孔段识别条件或候选不唯一')
    return c

def dimensions(d,line):
    upper,lower=d['axial_segments']
    ranges={192:((11.9,19.),(2.49,7.)),208:((19.01,40.),(4.,11.9))}[line]
    return (d['family']==13 and d['segments']==2 and not d['cone_face_tags'] and
        d.get('access_axis',[0.,0.,1.])==[0.,0.,1.] and d['seed_face_tags']==[upper['face_tag'],lower['face_tag']]
        and len(d['shoulder_face_tags'])==1 and upper['diameter']>lower['diameter'] and
        close(d['diameter_mm'],lower['diameter']) and close(d['depth_mm'],upper['depth']+lower['depth']) and
        1.<=upper['depth']<=30. and 1.<=lower['depth']<=d['depth_mm']<=100. and
        all(lo<=q['diameter']<=hi for q,(lo,hi)in zip((upper,lower),ranges)))

def choose(p,item,ref,table):
    import xc_template_match as tm
    c=candidate(p,item,ref)
    b,=[b for b in table['blocks'] if b['id']==c['block_id']]
    rows=[tm._row(a) for a in table['rows'] if a['block_id']==b['id']]
    line=b['source']['line'];d=item['descriptor']
    require(dimensions(d,line) and b['family']==13 and len(b['segments'])==2 and
        all(not cond['color'] and not cond['attribute_title'] and not cond['attribute_value'] and
            cond['diameter_range'][0]<=seg['diameter']<=cond['diameter_range'][1] and
            cond['depth_range'][0]<=seg['depth']<=cond['depth_range'][1] and
            cond['depth_range'][0]<=d['axial_segments'][0]['top_z']-seg['bottom_z']<=cond['depth_range'][1]
            for seg,cond in zip(d['axial_segments'],b['segments'])) and b['name']==c['name'] and
        [q['line'] for q in rows]==c['row_lines'] and all(q['hole_segment']=='1' for q in rows)
        and tuple(q['row_sha256'] for q in rows)==PAIRS[ref['sha256']][2][line][1],'原表行号、段号或深度不符')
    return b['name'],line,rows

def eligible(r):
    import WorkbenchCsvBores as bores
    h=r['source']['sha256'];line=r['source']['line'];start,keys=PAIRS[h][2][line]
    return (r['kind']=='stepped_through_bore' and r['base_status'] in ('dimension_candidate','unknown')
        and r['level']=='P1' and r['state']=='csv' and not r['thread_data'] and bores.notice() in r['limits']
        and dimensions(r['dimensions'],line) and len(set(r['face_tags']))==len(r['face_tags'])==3
        and len(r['stages'])==len(keys) and all(a['line']==start+j and a['csv_sha256']==h and
        a['row_sha256']==keys[j] and a['parameter_source']['hole_segment']=='1' and bores.uid(a)
        for j,a in enumerate(r['stages'])))

def geometry(p,r):
    bind=p['workbench_binding']
    expect=bind.get('prebore')
    require(expect and expect['name']==MARKER,'需要隐藏的预钻毛坯 '+MARKER)
    a=p['analysis'];d=r['dimensions']
    u,v=expect['center_xy'];x,y,z,X,Y,Z=a['bounds']
    require(a['bounds']==expect['bounds'] and len(a['bodies'])==2 and
        sum(t['solid'] and t['blanked'] for t in a['bodies'])==1 and not p['config']['setup_binding']['blank']
        and close(d['depth_mm'],Z-z) and close(expect['diameter'],d['diameter_mm']),'预钻底孔尺寸与成品下段不一致')
    fs={f['tag']:f for f in a['faces']}
    used=set(r['face_tags'])
    require(len(fs)==len(a['faces'])==9 and len(used)==3 and used==set(d['seed_face_tags']+d['shoulder_face_tags']),
        '仅支持独立单孔板件')
    top,=[m['face_tags'][0]for m in p['template_matches']if m['kind']=='exterior']
    extremities={}
    for axis in range(3):
        for sign in (-1,1):
            normal=[0.,0.,0.];normal[axis]=sign
            box=list(a['bounds']);box[axis if sign>0 else axis+3]=box[axis+3 if sign>0 else axis]
            f,=[f for k,f in fs.items() if k not in used and f['uf_type']==22 and same(f['normal'],normal)]
            require(same(f['bounds'],box) and len(set(f['edge_tags']))==(5 if axis==2 else 4),'外表面异常')
            if axis==2:extremities[sign]=f
    high,low=d['axial_segments'];h=high['bottom_z'];R=high['diameter']/2
    shoulder=fs[d['shoulder_face_tags'][0]]
    annulus=set(shoulder['edge_tags'])
    require(top==extremities[1]['tag'] and z<h<Z and min(u-x,v-y,X-u,Y-v)>R and
        shoulder['uf_type']==22 and same(shoulder['normal'],[0.,0.,1.]) and len(annulus)==2 and
        same(shoulder['bounds'],[u-R,v-R,h,u+R,v+R,h]),'环形肩面不符')
    rings=set()
    for s,t,end,sign in ((high,Z,h,1),(low,h,z,-1)):
        f=fs[s['face_tag']];rad=s['diameter']/2.;edges=set(f['edge_tags'])
        require(f['uf_type']==16 and f['sense']==-1 and same(f['point'][:2],[u,v]) and
            close(abs(f['direction'][2]),1.) and close(f['uv_bounds'][1]-f['uv_bounds'][0],2*math.pi)
            and close(f['radius'],rad) and same(f['bounds'],[u-rad,v-rad,end,u+rad,v+rad,t]) and
            same([s['top_z'],s['bottom_z'],s['depth']],[t,end,t-end]) and len(edges)==2 and
            len(edges&set(extremities[sign]['edge_tags']))==len(edges&annulus)==1,'孔口、轴线或肩面边界不符')
        rings.update(edges&annulus)
    require(rings==annulus,'肩面未连通两段孔')
    return True

def check_plate(p,rows):
    import WorkbenchCsvDrills as drills
    if any(drills.group(r) for r in rows):return drills.check_plate(p,rows)
    r,=rows
    item,=[t for t in p['template_matches']if t['feature_id']==r['feature_id']]
    ref=p['workbench_binding']['resources']['hole']
    c=candidate(p,item,ref)
    require(eligible(r) and item['descriptor']==r['dimensions'] and r['base_status']==item['status'] and
        item['face_tags']==r['face_tags'] and r['source']==dict(ref,line=c['source']['line']) and
        r['name']==c['name'],'两段孔原始识别证据变化')
    return geometry(p,r)
