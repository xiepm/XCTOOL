"""Join original colour-selected 605 to its parent exterior only on a proved single pocket."""
import math
import WorkbenchCsvChamfer as ch
from WorkbenchCsvExterior import require
from WorkbenchCsvMilling import SURFACE
COLORS={SURFACE:109,
 'a0e36812c33d285ad500f265d1172559ca79b6f7b2c95249c74939a1eb19d927':6,
 '20cd443dd8b87c0d0362ddf685a60484255d146d68033fb8f71b494205f6b64a':6}

def model(plan,bound):
    return bowl_model(plan['analysis'],COLORS[bound['shape']['sha256']])

def bowl_model(a,color):
    faces=a['faces'];x0,y0,z0,x1,y1,z1=a['bounds']
    require(len(faces)==11 and len(set(t['tag'] for t in faces))==11,'仅限单球窝与四条倒角')
    bowl,=[t for t in faces if t['color']==color]
    require(bowl['uf_type']==18 and bowl['sense']==-1 and len(bowl['edge_tags'])==1,'需唯一凹球面')
    x,y,z=bowl['point'];r=bowl['radius'];depth=z1-z+r
    require(0.<depth<=6.001 and r>=17.-1.e-5 and z>z1 and z-r>z0,'球窝深度或半径超出复核范围')
    size=math.sqrt(depth*(2*r-depth))
    require(min(x-x0,y-y0,x1-x,y1-y)>size+6 and math.dist(bowl['bounds'],
            [x-size,y-size,z-r,x+size,y+size,z1])<1.e-6,'球窝被裁断或碰触外轮廓')
    edge,=bowl['edge_tags']
    top,=[f for f in faces if f is not bowl and edge in f['edge_tags']]
    proxy=dict(top,edge_tags=[e for e in top['edge_tags'] if e!=edge])
    profile=ch.edges(dict(a,faces=[proxy if f is top else f for f in faces if f is not bowl]))
    require(profile['top']==top['tag'] and len(top['edge_tags'])==5,'球窝与顶面边界不一致')
    return dict(profile,surface=bowl['tag'])

def join(plan,bound):
    m=plan['template_matches']
    require(len(m)==2,'区域未唯一分配')
    s,=[t for t in m if t['kind']=='surface']
    e,=[t for t in m if t['kind']=='exterior']
    h=bound['shape']['sha256'];shape=model(plan,bound)
    tag=shape['surface']
    require(s['status']=='matched' and s['role']==e['role']=='shape' and e['status']=='selected'
        and s['source']==e['source']==bound['shape'] and s['face_tags']==[tag]
        and e['face_tags']==[shape['top']] and len(s['rows'])==1 and
        s['selector']==dict(color=str(COLORS[h]),attribute='') and s['rows'][0]['process_type']=='605'
        and s['feature_id']=='S_'+str(s['rows'][0]['line']),'选面或原表不一致')
    return dict(e,rows=sorted(e['rows']+s['rows'],key=lambda x:x['line']),
        descriptor=dict(e['descriptor'],surface_face_tags=[tag]))

def tool(a,t):
    return t.get('sourcekind')==('ball' if a['csv_sha256']==SURFACE else 'bull_nose')

def read(b,op,nx):
    uf=nx.UF.UFSession.GetUFSession()
    c=b.CutLevel.GlobalDepthPerCut
    return dict(ch.feeds(b,nx),floor_stock=uf.Param.AskDoubleValue(op.Tag,264),
        side_stock=uf.Param.AskDoubleValue(op.Tag,265),depth_per_cut=uf.Param.AskDoubleValue(op.Tag,342),
        depth_mode=str(c.StepoverType),depth_dist=c.DistanceBuilder.Value)

def validate(ev):
    a=ev['source'];f=a['parameter_source'];q=ev['actual']
    require(a['process_type']=='605' and ch.uid(a)==ev['tool'] and len(ev['geom_tags'])==1
        and int(f['face_color'])==COLORS[a['csv_sha256']] and not f['face_attribute'],'曲面原表身份不符')
    if a['csv_sha256']==SURFACE:
        require(q=={k:float(f[k]) for k in ('side_stock','spindle_rpm','cut_feed','stepover')},'平行铣参数变化')
    else:
        ch.confirm_feeds(ev)
        require([float(f[k]) for k in ('side_stock','floor_stock','depth_per_cut','stepover','spindle_rpm','cut_feed')]
            ==[-200.,-200.,-2.,-1.,-1.,-1.] and ev['writes']=={} and ev['prior']==q and
            q['depth_dist']==q['depth_per_cut']==.08 and q['side_stock']==q['floor_stock']==0.,
            '等高继承参数与原先不符')

def check_geo(b,body,fixture,tag):
    import complex_cam as cc
    for g,t in ((b.PartGeometry,body.Tag),(b.CutAreaGeometry,tag),(b.CheckGeometry,fixture.Tag)):
        require(list(cc._core._tags(g))==[t],'等高爬面区域、成品或夹具不符')

def make(ctx,nx,item,a,ev):
    import complex_cam as cc,WorkbenchCsvMilling as mill
    setup=ctx['setup'];oc=setup.CAMOperationCollection
    tool=ctx['tools'][ev['tool']];fixture,=ctx['fixtures'];body=ctx['body']
    tag=ctx['exterior_specs'][0]['surface']
    require(nx.Session.GetSession().IsBatch and ch.uid(a)==ev['tool'] and
        ctx['faces'][tag].Color==int(a['parameter_source']['face_color']),'曲面绑定不符')
    if a['csv_sha256']==SURFACE:
        face=dict(item,kind='surface',face_tags=[tag],source=dict(item['source'],line=a['line']),stages=[a])
        op=mill.make(ctx,nx,face,a,ev)
    else:
        op=oc.Create(ctx['program'],ctx['method'],tool,ctx['wp'],a['template'],a['subtype'],
            nx.CAM.OperationCollection.UseDefaultName.FalseValue,ev['name'])
        setup.SetTemplateStatus([op],False,False)
        for k,v in [('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
                ('TEMPLATE',a['native_sha256']),('FEATURE',item['feature_id']),('TOOL',ev['tool'])]:
            op.SetUserAttribute('XC_CSV_'+k,-1,v,nx.Update.Option.Now)
        with cc._core._builder(oc.CreateBuilder(op))as b:
            require(type(b).__name__==a['nx_builder']=='ZLevelMillingBuilder','原生等高工序不符')
            ev.update(builder=type(b).__name__,prior=read(b,op,nx),writes={},geom_tags=[tag])
            mill.inherit_registers(b)
            cc._core._geometry_binding(b,'PartGeometry',[body])
            cc._core._geometry(b,'CutAreaGeometry',[ctx['faces'][tag]],0.,ctx['cfg']['surface_tolerance'])
            g=b.CheckGeometry;gs=g.CreateGeometrySet();gs.Selection.Add([fixture]);g.GeometryList.Append(gs)
            cc._core._commit(b)
        with cc._core._builder(oc.CreateBuilder(op))as b:
            require(type(b).__name__==ev['builder'],'等高爬面提交后构造器变化')
            mill.check_registers(b,tool,nx)
            check_geo(b,body,fixture,tag)
            ev['actual']=read(b,op,nx)
    validate(ev)
    return op

def verify(b,op,nx,plan,ev,fixture,body,mapped):
    import WorkbenchCsvMilling as mill
    r,=plan['process_lookup']['items']
    spec=ch.checked(plan,plan['workbench_binding']['resources'],r)
    tag=mapped(spec['surface'])
    face,=[t for t in body.GetFaces() if t.Tag==tag]
    require(ev['geom_tags']==[spec['surface']] and ev['source'] in r['stages'] and
        face.Color==int(ev['source']['parameter_source']['face_color']),'重开后曲面颜色或归属不符')
    check_geo(b,body,fixture,tag)
    validate(ev)
    now=mill.readback(b,nx,ev)[0] if ev['source']['csv_sha256']==SURFACE else read(b,op,nx)
    return now==ev['actual']

def target(plan,item):
    """A separate IPW cleanup candidate only. Never credited as a template line."""
    import WorkbenchCsvTools as ct
    bound=plan['workbench_binding']['resources']
    spec=ch.checked(plan,bound,item)
    lib=bound['tool_library']
    name,suffix={ch.LIB:('R3',':6:2780'),ch.AL:('D6R3',':96:43206')}[lib['sha256']]
    t=ct.Library(lib).read(name)
    d=t['dimensions_mm']
    require(t['sourcekind']=='ball' and not t['reasons'] and d['D']==6. and d['R']==3. and
        d['FL']>=10. and t['selected_id']==lib['sha256']+suffix,'补加工球刀与所选刀库不符')
    line=32 if 'surfaces'in spec else 28
    return dict(kind='surface',face_tags=[spec['surface']],feature_id='S_'+str(line),rule='REST_P1',
        axis=[0.,0.,1.],tools=[t],source=dict(bound['shape'],line=line),dimensions={})
