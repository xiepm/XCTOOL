"""Validate source-bound 铝件-IPW only on a four-edge part with three selected bowls and one rounded pocket."""
import math
import WorkbenchCsvChamfer as ch,WorkbenchCsvSlope as slope
from WorkbenchCsvExterior import require
HASH='f7e3bb2e3442cfadacdd2a77df8455902f39dbc922d035fda541b1b648b1ce38'
COLORS={32:6,33:60,34:150}
REFERENCE=ch.LIB+':24:11086'

def join(plan,bound):
    matches=plan['template_matches']
    require(len(matches)==5 and bound['shape']['sha256']==HASH and bound['tool_library']['sha256']==ch.LIB,
            '完整 IPW 需指定刀库、一个型腔和三个选色区域')
    ext,=[m for m in matches if m['kind']=='exterior']
    pocket,=[m for m in matches if m['kind']=='rounded_rectangular_pocket']
    require(ext['status']=='selected' and ext['source']==bound['shape']
        and pocket['role']=='frame' and pocket['status']=='matched' and pocket['source']==bound['frame'],
        '外形及型腔未匹配')
    rows=list(ext['rows']);tags=[]
    for line,color in COLORS.items():
        surface,=[m for m in matches if m['feature_id']=='S_'+str(line)]
        require(surface['kind']=='surface' and surface['role']=='shape' and surface['status']=='matched'
          and surface['selector']==dict(color=str(color),attribute='') and len(surface['rows'])==len(surface['face_tags'])==1
          and surface['source']==bound['shape'] and surface['rows'][0]['line']==line,'选面条件不一致')
        rows+=surface['rows'];tags+=surface['face_tags']
    return dict(ext,rows=sorted(rows,key=lambda r:r['line']),descriptor=dict(ext['descriptor'],
        surface_face_tags=tags,pocket_face_tags=pocket['face_tags']))

def model(plan,bound,r):
    original=join(plan,bound);d=original['descriptor']
    require([(a['line'],a['row_sha256'])for a in original['rows']]==[(a['line'],a['row_sha256'])for a in r['stages']]
        and all(d[k]==r['dimensions'][k]for k in ('surface_face_tags','pocket_face_tags','seed_face_tags')),
        'IPW 工序已变化')
    a=plan['analysis'];faces={t['tag']:t for t in a['faces']}
    require(len(faces)==len(a['faces'])==22,'复合件有额外几何')
    up,=d['seed_face_tags']
    top=faces[up];floor,=[m for m in plan['template_matches'] if m['kind']=='rounded_rectangular_pocket']
    dim=floor['descriptor'];base,=dim['seed_face_tags']
    sides=dim['side_face_tags'];target=d['pocket_face_tags']
    require(len(sides)==8 and len(target)==9 and set(target)=={base,*sides} and len(set(target))==9,'型腔边界不唯一')
    x0,y0,z0,x1,y1,z1=a['bounds'];u,v,w,U,V,W=faces[base]['bounds']
    radius=dim['inner_radius_mm']
    require(abs(radius-3.5)<1.e-6 and min(u-x0,v-y0,x1-U,y1-V)>6. and w>z0 and 0<z1-w<=10.
        and abs(W-w)<1.e-6 and min(U-u,V-v)>=20. and faces[base]['uf_type']==22 and
        math.dist(faces[base]['normal'],[0.,0.,1.])<1.e-6 and len(set(faces[base]['edge_tags']))==8
        and abs(dim['depth_mm']-(z1-w))<1.e-6,'型腔尺寸、底面或可达性不符')
    edges=set(top['edge_tags']);inner=set()
    walls=[];arcs=[]
    for tag in sides:
        f=faces[tag];e=set(f['edge_tags']);lo=f['bounds']
        require(len(e)==4 and len(e.intersection(edges))==len(e.intersection(faces[base]['edge_tags']))==1
            and abs(lo[2]-w)<1.e-6 and abs(lo[5]-z1)<1.e-6,'型腔侧面未贯通')
        inner.update(e & edges)
        if f['uf_type']==22:walls.append(f)
        elif f['uf_type']==16 and f['sense']==-1 and abs(f['radius']-radius)<1.e-6 and abs(f['direction'][2])>.999999:
            arcs.append(f)
    require(len(arcs)==len(walls)==4 and len(inner)==8,'圆角未闭合')
    for x,dx in [(u,1.),(U,-1.)]:
        for y,dy in [(v,1.),(V,-1.)]:
            X=x+dx*radius;Y=y+dy*radius
            arc,=[f for f in arcs if math.dist([min(x,X),min(y,Y),w,max(x,X),max(y,Y),z1],f['bounds'])<1.e-6]
            neighbors=[f for f in walls if set(arc['edge_tags'])&set(f['edge_tags'])]
            require(len(neighbors)==2 and all(any(math.dist(f['normal'],n)<1.e-6 for f in neighbors)
                for n in ([dx,0.,0.],[0.,dy,0.])),'圆角邻接不符')
    curves=[faces[t]for t in d['surface_face_tags']]
    outer=[f for k,f in faces.items()if k not in [up,*target,*d['surface_face_tags']]]
    require(len(outer)==9 and len(edges)==len(top['edge_tags'])==15,'顶面边界数量异常')
    rings={};spec=None
    for i,(color,bowl) in enumerate(zip(COLORS.values(),curves,strict=True)):
        tag,=bowl['edge_tags']
        require(tag in edges and sum(k['color']==color for k in faces.values())==1 and bowl['color']==color,
            '曲面存在其他同色面或顶面未连通')
        rings[bowl['tag']]=tag
        x,y,z=bowl['point'];b=bowl['bounds']
        require(math.hypot(x-max(u,min(x,U)),y-max(v,min(y,V)))>b[3]-x+6.,'球窝与型腔距离不足')
        require(all(math.dist((x,y),other['point'][:2])>b[3]-x+other['bounds'][3]-other['point'][0]+6.
            for other in curves[:i]),'球窝区域间距不足')
    rim=edges-inner-set(rings.values())
    require(len(rim)==4,'外棱被占用')
    for bowl in curves:
        proxy=dict(top,edge_tags=sorted(rim)+[rings[bowl['tag']]])
        spec=slope.bowl_model(dict(a,faces=outer+[proxy,bowl]),bowl['color'])
    return dict(spec,pocket=target,surfaces=d['surface_face_tags'],surface=d['surface_face_tags'][0])

def read(b,nx,op,i,prior=False):
    uf=nx.UF.UFSession.GetUFSession()
    cp=b.CutParameters
    q=dict(ch.feeds(b,nx),ipw=str(cp.IpwType),check_ipw=cp.CheckIpwCollisions,
        floor_stock=uf.Param.AskDoubleValue(op.Tag,264),side_stock=uf.Param.AskDoubleValue(op.Tag,265),
        depth_per_cut=uf.Param.AskDoubleValue(op.Tag,342),same=cp.FloorSameAsPartStock,
        change=b.ToolChangeSetting.ZoffsetToggle,zoffset=b.ToolChangeSetting.Zoffset.Value)
    if i<=32:
        l=b.CutLevel;step=l.GlobalDepthPerCut
        q.update(range_type=str(l.RangeType),step_type=str(step.StepoverType),distance=step.DistanceBuilder.Value)
    else:
        d=b.DmareaMillingBuilder;c=d.NonSteepCutting;step=c.Stepover
        q.update(drive=str(b.DriveMethod),pattern=str(c.CutPattern.CutPattern),step_type=str(step.StepoverType),
                 distance=step.DistanceBuilder.Value,steep_angle=d.SteepAngle.Value)
    if i==27:
        ref=b.ReferenceTool
        if prior:q['ref']=ref.Name
        else:q['ref']=ref.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)
    return q

def validate(ev):
    a=ev['source'];f=a['parameter_source'];i=a['line']
    require(ch.uid(a)==ev['tool'] and a['csv_sha256']==HASH and i in (26,27,28,29,32,33,34)
        and len(set(ev['geom_tags']))==len(ev['geom_tags'])==(9 if i<30 else 1),'IPW 原表工序或面组变化')
    prior=ev['prior'];now=ev['actual']
    ch.confirm_feeds(ev)
    require(prior['ipw']==('2' if i<30 else '1') and prior['check_ipw'] and not prior['same'] and
            not prior['change'] and prior['zoffset']==0.,'IPW 模式、Z 偏置或碰撞检查变化')
    overrides={}
    if i==26:
        require(float(f['depth_per_cut'])==1. and prior['step_type']=='1','开粗切深不符')
        overrides=dict(depth_per_cut=1.,distance=1.)
    elif i==27:
        require(f['reference_tool']==prior['ref']=='D10','原表参考刀变化')
        overrides=dict(ref=REFERENCE)
    elif i in (33,34):
        require(prior['pattern']==('11' if i==33 else '4') and prior['drive']=='4' and
            prior['step_type']=='1' and prior['distance']==.1 and prior['steep_angle']==90.,'曲面铣驱动、步距或切削模式不符')
    require(ev['writes']==overrides and dict(prior,**overrides)==now,'原表继承及覆盖参数不符')

def make(ctx,nx,item,a,ev):
    import complex_cam as cc,WorkbenchCsvMilling as mill
    i=a['line'];spec=ctx['exterior_specs'][0]
    tags=spec['pocket'] if i<30 else [spec['surfaces'][i-32]]
    setup=ctx['setup'];oc=setup.CAMOperationCollection;tool=ctx['tools'][ev['tool']]
    require(nx.Session.GetSession().IsBatch and a['csv_sha256']==HASH and ev['tool']==ch.uid(a),'IPW 仅供副本验证')
    fixture,=ctx['fixtures'];body=ctx['body'];area=[ctx['faces'][tag] for tag in tags]
    if i in COLORS:require(area[0].Color==COLORS[i],'选面颜色变化')
    op=oc.Create(ctx['program'],ctx['method'],tool,ctx['wp'],a['template'],a['subtype'],
        nx.CAM.OperationCollection.UseDefaultName.FalseValue,ev['name'])
    setup.SetTemplateStatus([op],False,False)
    for k,v in [('TABLE',a['csv_sha256']),('LINE',str(i)),('HASH',a['row_sha256']),
                ('TEMPLATE',a['native_sha256']),('FEATURE',item['feature_id']),('TOOL',ev['tool'])]:
        op.SetUserAttribute('XC_CSV_'+k,-1,v,nx.Update.Option.Now)
    with cc._core._builder(oc.CreateBuilder(op)) as b:
        require(type(b).__name__==a['nx_builder'],'IPW 原生类型不符')
        ev.update(prior=read(b,nx,op,i,True),writes={},geom_tags=tags,builder=type(b).__name__)
        mill.inherit_registers(b)
        cc._core._geometry_binding(b,'PartGeometry',[body])
        cc._core._geometry(b,'CutAreaGeometry',area,0.,.01)
        g=b.CheckGeometry;gs=g.CreateGeometrySet();gs.Selection.Add([fixture]);g.GeometryList.Append(gs)
        if i==26:
            depth=b.CutLevel.GlobalDepthPerCut
            depth.StepoverType=nx.CAM.StepoverBuilder.StepoverTypes.Constant
            step=float(a['parameter_source']['depth_per_cut'])
            cc._core._length_value(depth,'DistanceBuilder',step,nx.CAM,True)
            ev['writes'].update(depth_per_cut=step,distance=step)
        elif i==27:
            require(item['stages'][0]['tool']=='D10-粗' and ch.uid(item['stages'][0])==REFERENCE,'参考刀必须与先前开粗一致')
            b.ReferenceTool=ctx['tools'][REFERENCE]
            ev['writes']['ref']=REFERENCE
        cc._core._commit(b)
    with cc._core._builder(oc.CreateBuilder(op)) as b:
        mill.check_registers(b,tool,nx)
        geometry(b,body,fixture,tags,i)
        ev['actual']=read(b,nx,op,i)
        validate(ev)
    return op

def geometry(b,body,fixture,tags,i):
    import complex_cam as cc
    for g,t in ((b.PartGeometry,[body.Tag]),(b.CutAreaGeometry,tags),(b.CheckGeometry,[fixture.Tag])):
        require(sorted(cc._core._tags(g))==sorted(t),'IPW 切削几何不符')
    if i in COLORS:
        faces=[f.Tag for f in body.GetFaces() if f.Color==COLORS[i]]
        require(faces==tags,'IPW 面颜色不唯一')

def verify(b,op,nx,plan,ev,fixture,body,mapped):
    r,=plan['process_lookup']['items']
    spec=ch.checked(plan,plan['workbench_binding']['resources'],r)
    a=ev['source'];i=a['line']
    require(a in r['stages'] and ev['geom_tags']==(spec['pocket'] if i<30 else [spec['surfaces'][i-32]]),'IPW 区域发生变化')
    geometry(b,body,fixture,[mapped(t)for t in ev['geom_tags']],i)
    validate(ev)
    return read(b,nx,op,i)==ev['actual']
