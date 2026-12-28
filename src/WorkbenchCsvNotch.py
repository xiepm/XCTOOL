"""Certified upper-right through notch, D4 corner cleanup and a seven-edge contour.
Only accepts the geometry proved here. Requires the D10 roughing tool as reference.
"""
from collections import Counter
import math
from WorkbenchCsvExterior import require
import WorkbenchCsvChamfer as ch

HASH='b29416830f79639228823ae709b46384e688f3417a5e2c7b799fa15e62f98c35'
def near(x,y):
    if isinstance(x,(list,tuple)) and isinstance(y,(list,tuple)):
        return len(x)==len(y) and all(near(a,b) for a,b in zip(x,y))
    return abs(x-y)<1e-6

def cone_bounds(analysis,cone,expected,cx,cy,r):
    if near(cone['bounds'],expected):return True
    # On imported STEP faces NX may inflate the UF box by 0.0025 mm.
    # Require the four exact trimmed edges. Never infer stock from that box.
    padded=[x+(-.0025 if i<3 else .0025)for i,x in enumerate(expected)]
    if not near(cone['bounds'],padded):return False
    edges=[e for e in analysis.get('edges',[]) if e['tag'] in cone['edge_tags']]
    if len(edges)!=4 or {e['tag'] for e in edges}!=set(cone['edge_tags']):return False
    lower,upper=expected[2],expected[5]
    lo=[[cx-r,cy,lower],[cx,cy-r,lower]]
    hi=[[expected[0],cy,upper],[cx,expected[1],upper]]
    for pair in (lo,hi,[lo[0],hi[0]],[lo[1],hi[1]]):
        found=[e for e in edges if near(e.get('vertices',[]),pair) or near(e.get('vertices',[]),pair[::-1])]
        if len(found)!=1:return False
        e=found[0]
        if pair is lo or pair is hi:
            a=e.get('arc_geometry') or {}
            z=pair[0][2]
            if not (e.get('circular') and near(a.get('center',[]),[cx,cy,z]) and
                near(a.get('radius',0.),r+z-lower) and near(a.get('sweep_radians',0.),math.pi/2) and
                any(near(a.get('axis',[]),[0.,0.,s]) for s in (-1.,1.))):return False
        elif not e.get('linear'):return False
    return True

def model(analysis):
    # Ordered around the perimeter, starting at -Y. Distances are inferred
    # from the inner cylindrical root and verified against both caps.
    faces=analysis['faces'];x0,y0,z0,x1,y1,z1=analysis['bounds']
    w=.2;zt=z1-w
    require(analysis['units']=='mm' and len(faces)==len({f['tag'] for f in faces})==16 and
        Counter(f['uf_type']for f in faces)=={22:14,16:1,17:1},'需六条直边、单处内圆角及七条已建模上棱倒角')
    ix=Counter(e for f in faces for e in f['edge_tags'])
    require(len(ix)==35 and set(ix.values())=={2} and
        all(len(set(f['edge_tags']))==len(f['edge_tags'])for f in faces),'角部拓扑不封闭')
    root,=[f for f in faces if f['uf_type']==16]
    cone,=[f for f in faces if f['uf_type']==17]
    r=root['radius'];cx,cy,_=root['point'];x=cx-r;y=cy-r
    require(all(math.isfinite(v)for v in (x,y,r)) and 3.1<=r<=4.8 and
        x-x0>12 and y-y0>12 and min(x1-cx,y1-cy)>4 and 2.<z1-z0<=45.,'D10 与 D6 的有效清角或厚度范围不符')
    for f in (root,cone):
        require(f['sense']==-1 and near(f['point'][:2],[cx,cy]) and near(f['direction'],[0.,0.,-1.])
            and near(f['uv_bounds'][1]-f['uv_bounds'][0],math.pi/2.),'缺口不是四分之一内圆弧')
    require(near(cone['radius2'],math.pi/4.) and near(cone['radius'],r+cone['point'][2]-zt)
        and near(cone['normal'],[.5,.5,math.sqrt(.5)]) and near(root['normal'],[math.sqrt(.5),math.sqrt(.5),0.])
        and near(root['bounds'],[x,y,z0,cx,cy,zt]) and cone_bounds(analysis,cone,[x-w,y-w,zt,cx,cy,z1],cx,cy,r),'圆角或锥面未连续')
    def plane(n,box):
        choices=[f for f in faces if f['uf_type']==22 and near(f['normal'],n) and near(f['bounds'],box)]
        require(len(choices)==1,'缺口平面、厚度或倒角宽度不符')
        return choices[0]
    floor=plane((0,0,-1),(x0,y0,z0,x1,y1,z0))
    top=plane((0,0,1),(x0+w,y0+w,z1,x1-w,y1-w,z1))
    walls=[];slopes=[]
    outlines=[(0,-1,x0,y0,x1,y0),(1,0,x1,y0,x1,y),(0,1,cx,y,x1,y),None,
              (1,0,x,cy,x,y1),(0,1,x0,y1,x,y1),(-1,0,x0,y0,x0,y1)]
    for node in outlines:
        if not node:
            walls.append(root);slopes.append(cone);continue
        u,v,xs,ys,xe,ye=node
        walls.append(plane((u,v,0.),(xs,ys,z0,xe,ye,zt)))
        slopes.append(plane((u*math.sqrt(.5),v*math.sqrt(.5),math.sqrt(.5)),
            (xs-max(0,u)*w,ys-max(0,v)*w,zt,xe-min(0,u)*w,ye-min(0,v)*w,z1)))
    def adjacent(a,b):return len(set(a['edge_tags'])&set(b['edge_tags']))==1
    for tagset,cap in [(walls,floor),(slopes,top)]:
        require(len(cap['edge_tags'])==7 and all(len(f['edge_tags'])==4 and adjacent(f,cap) and
            adjacent(f,tagset[i-1]) and adjacent(walls[i],slopes[i]) for i,f in enumerate(tagset)),
            '七边轮廓未闭合')
    return dict(top=top['tag'],floor=floor['tag'],walls=[f['tag']for f in walls],slopes=[f['tag']for f in slopes],
        center=[cx,cy],radius=r)

def combine(plan,bound,rows):
    """Keep the multiview observation in template_matches and one proven operation chain."""
    if len(rows)!=2 or bound.get('shape',{}).get('sha256')!=HASH:return rows
    try:
        outer,=[i for i in rows if i['kind']=='exterior']
        obs,=[i for i in rows if i['kind']=='mv_notch']
        if (obs['state']!='suggestion' or obs['level']!='P5' or obs['stages'] or obs['source']
            or obs['thread_data'] or obs.get('execution_ready') or obs['alternatives']):return rows
        d=obs['dimensions']
        if (d['native_basis']!='nx_multiview' or d['native_types']!=['SIDE_NOTCH_RECTANGULAR']
            or d['seed_face_tags'] or sorted(d['observed_axes'])!=[[0,0,-1],[0,0,1]]
            or d['access_axis'] not in d['observed_axes']):return rows
        spec=ch.checked(plan,bound,outer)
        # Ordered -Y, +X, inner +Y, quarter-circle, inner +X, +Y, -X.
        corners=sorted(spec['walls'][2:5])
        if (len(corners)!=3 or outer['face_tags']!=spec['target']
            or sorted(obs['face_tags'])!=corners or sorted(d['side_face_tags'])!=corners):return rows
        _,_,bottom,x1,y1,top=plan['analysis']['bounds']
        cx,cy=spec['center']
        span=[x1-cx+spec['radius'],y1-cy+spec['radius']]
        if (not near(d['depth_mm'],top-bottom-.2)
            or not near(sorted([d['length_mm'],d['width_mm']]),sorted(span))):return rows
        note='外缘缺口 '+obs['feature_id']+' 的两直壁与内圆角已由外形原表覆盖，保留正反面识别记录，不重复清角'
        return [dict(outer,limits=outer['limits']+[note])]
    except (KeyError,ValueError,TypeError,IndexError,OSError):
        return rows

def equivalent(original,current):
    # Repeated UF queries sometimes express the same 45-degree cone at
    # z=19.900000000000002 or z=19.9 with a corresponding radius change.
    if original==current:return True
    if original.keys()!=current.keys() or any(original[k]!=current[k] for k in original if k!='body'):return False
    a,b=original['body'],current['body']
    if a.keys()!=b.keys() or any(a[k]!=b[k]for k in a if k!='faces'):return False
    delta=[]
    for x,y in zip(a['faces'],b['faces'],strict=True):
        if x==y:continue
        if (x[1]!=17 or x[:2]!=y[:2] or x[2][:2]!=y[2][:2] or x[3:5]!=y[3:5] or x[6:]!=y[6:] or
            not near(x[6],math.pi/4.)):return False
        dz=x[2][2]-y[2][2];dr=x[5]-y[5]
        if not (abs(dz)<1.e-10 and abs(dr)<1.e-10 and abs(dz-dr)<1.e-10):return False
        delta.append(x[0])
    return len(delta)==1

def current(part,nx,plan):
    import xc_setup_binding as binding
    original=plan['config']['setup_binding']
    current=binding.capture(part,nx,original['mcs_tag'])
    require(equivalent(original,current),'零件、毛坯、MCS 或安全平面发生变化')
    return dict(plan,config=dict(plan['config'],setup_binding=current))

def cut_blank(p,nx,prior,spec,bounds):
    # Rebuild only the proven straight-sided preform. Subtract exclusively
    # from the new hidden reference body; never from the WORKPIECE target.
    x0,y0,z0,x1,y1,z1=bounds
    cx,cy=spec['center'];r=spec['radius'];h=z1-z0+2.
    for x,y in ((cx-r,cy),(cx,cy-r)):
        b=p.Features.CreateBlockFeatureBuilder(nx.Features.Feature.Null)
        try:
            b.Type=nx.Features.BlockFeatureBuilder.Types.OriginAndEdgeLengths
            b.SetOriginAndLengths(nx.Point3d(x,y,z0-1.),str(x1-x+1.),str(y1-y+1.),str(h))
            b.SetOrientation(nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
            b.SetBooleanOperationAndTarget(nx.Features.Feature.BooleanType.Subtract,prior)
            b.CommitFeature()
        finally:b.Destroy()
    b=p.Features.CreateCylinderBuilder(nx.Features.Feature.Null)
    try:
        b.Type=nx.Features.CylinderBuilder.Types.AxisDiameterAndHeight
        b.Origin=nx.Point3d(cx,cy,z0-1.)
        b.Direction=nx.Vector3d(0.,0.,1.)
        b.Diameter.RightHandSide=str(2.*r);b.Height.RightHandSide=str(h)
        b.BooleanOption.Type=nx.GeometricUtilities.BooleanOperation.BooleanType.Subtract
        b.BooleanOption.SetTargetBodies([prior])
        b.CommitFeature()
    finally:b.Destroy()
    prior.Blank()
    check_blank(prior,nx,spec,bounds)

def check_blank(prior,nx,spec,bounds):
    uf=nx.UF.UFSession.GetUFSession()
    data=[uf.Modeling.AskFaceData(f.Tag)for f in prior.GetFaces()]
    cx,cy=spec['center'];r=spec['radius']
    require(Counter(f[0]for f in data)=={22:8,16:1},'倒角前轮廓面数不符')
    arc,=[f for f in data if f[0]==16]
    require(near(arc[4],r) and near(arc[3],[cx-r,cy-r,bounds[2],cx,cy,bounds[5]]) and arc[-1]==-1,
            '倒角前参考体缺口不符')

def validate(ev):
    a=ev['source'];f=a['parameter_source'];v=ev['actual']
    require(ch.uid(a)==ev['tool'] and a['csv_sha256']==HASH and a['line']==27 and
        f['area_face_type']=='0' and f['cut_level_bottom_type']=='21' and f['cut_level_bottom_offset']=='0.2',
        '非 D4 原表清角行')
    ch.confirm_feeds(ev)
    require(not v['zoffset_toggle'] and v['zoffset']==0. and v['ref_diameter']==10. and
        v['range_mode']==1 and v['floor_stock']==.02 and v['part_stock']==0. and
        v['level_step']==.3 and v['ref_id']==ch.LIB+':24:11086','清角参数、参考刀或 Z 偏置不符')
    require(ev['writes']==dict(zoffset_toggle=False,cut_level_bottom_offset=.2,ref_id=v['ref_id']),
        '清角写入值未记录')

def read(b,op,nx):
    uf=nx.UF.UFSession.GetUFSession();q=ch.feeds(b,nx)
    change=b.ToolChangeSetting;ref=b.ReferenceTool
    q.update(zoffset_toggle=change.ZoffsetToggle,zoffset=change.Zoffset.Value,
        ref_diameter=uf.Param.AskDoubleValue(ref.Tag,1000),
        ref_id=ref.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1) if ref.HasUserAttribute('XC_TOOL_SOURCE_ID',nx.NXObject.AttributeType.String,-1) else '',
        range_mode=uf.Param.AskIntValue(op.Tag,5400),floor_stock=uf.Param.AskDoubleValue(op.Tag,264),
        part_stock=uf.Param.AskDoubleValue(op.Tag,265),level_step=uf.Param.AskDoubleValue(op.Tag,342))
    return q

def configure(b,op,nx,ctx,ev,fixture,body):
    import complex_cam as cc,WorkbenchCsvMilling as mill
    ev['prior']=read(b,op,nx)
    change=b.ToolChangeSetting
    require(change.ZoffsetToggle and change.Zoffset.Value==0.,'显式非零偏移禁止改变')
    change.ZoffsetToggle=False
    mill.inherit_registers(b)
    key=ch.LIB+':24:11086'
    b.ReferenceTool=ctx['tools'][key]
    cc._core._geometry_binding(b,'PartGeometry',[body])
    cc._core._geometry(b,'CutAreaGeometry',[body],0.,.01)
    g=b.CheckGeometry;gs=g.CreateGeometrySet();gs.Selection.Add([fixture]);g.GeometryList.Append(gs)
    lev=b.CutLevel
    require(lev.InitializeData(),'未能初始化清角层')
    lev.RangeType=nx.CAM.CutLevel.RangeTypes.UserDefined
    lev.TopZc=ctx['bounds'][5]
    require(lev.InitializeData(),'清角层不可用')
    offset=float(ev['source']['parameter_source']['cut_level_bottom_offset'])
    lev.SetRangeDepth(0,ctx['bounds'][5]-ctx['bounds'][2]-offset,nx.CAM.CutLevel.MeasureTypes.TopLevel)
    ev['writes']=dict(zoffset_toggle=False,cut_level_bottom_offset=offset,ref_id=key)
    cc._core._commit(b)
