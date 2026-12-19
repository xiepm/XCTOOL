"""V4 selected exterior, all source records in order. Native batch copies only."""
import math

DEMO='17a86fd4b0b3d41776cb42d11243fa521827ac19bb1f367bd8d2347e3390eca4'
NATIVE='7879a0d9049da3efd1a699b0e517d930428320a9cf28f9bfefc9a1e7e18c38ce'
VISE='077c87fa1c748896c9b0e4c0bdd4cad0765a02825d1f19ba78da50ae7eff175c'
SUCTION='c831e09bd14053c777a0ccce9aa88328c92c6a840f139ec443d21af9aa9e0d0d'
ROUTES={VISE:('101','602','103'),SUCTION:('101','103','103')}
BUILDERS={'101':'FaceMillingBuilder','103':'PlanarMillingBuilder','602':'ZLevelMillingBuilder'}

def require(ok,msg):
    if not ok:raise ValueError(msg)

def eligible(lookup,r):
    src=r.get('source') or {}
    seq=ROUTES.get(src.get('sha256'))
    stages=r.get('stages') or []
    return bool(seq and r.get('kind')=='exterior' and r.get('feature_id')=='EXTERIOR' and
        r.get('state')=='csv' and r.get('level')=='P1' and lookup['tool_library']['sha256']==DEMO and
        tuple(a.get('process_type') for a in stages)==seq and src.get('line')==26 and
        all(a.get('csv_sha256')==src['sha256'] and a.get('line')==i+26 and a.get('unique_tool') and
            a.get('nx_subtype') and a.get('template')=='ms_cam_frame' and a.get('native_sha256')==NATIVE and
            a.get('nx_builder')==BUILDERS[a['process_type']] and a.get('tool')==('D10C' if i<2 else 'D10F')
            for i,a in enumerate(stages)))

def checked(plan,bound,r):
    import xc_shape_source_native as shape
    require(eligible(bound,r),'需选择对应示范刀库和完整原表，不能替换刀具')
    ref=bound['shape']
    require(all(r['source'][k]==ref[k] for k in ('path','sha256')),'外形与所选文件不符')
    cfg=plan['config']
    setup=cfg['setup_binding']
    require(cfg['mcs_origin']==setup['mcs_origin']==[0.,0.,0.] and cfg['stock_bottom']==0 and
            setup['body']['bounds']==plan['analysis']['bounds'] and
            all(math.isfinite(cfg[k]) and cfg[k]>0 for k in ('clearance','stock_top','stock_side')),
            '需原点基准、底余量为零及明确的侧面和顶面毛坯')
    specs=shape.automatic_plan(bound,plan['analysis'],cfg)
    require(len(specs)==len(r['stages']),'未覆盖全部外形步骤')
    for spec,a in zip(specs,r['stages']):
        sd=spec['shape_template']
        row=sd['row'];src=row['source'];rect=sd['rectangle']
        require(rect['body_tag']==setup['body']['tag'] and rect['bounds']==setup['body']['bounds'] and
                set(r['dimensions']['seed_face_tags'])==set(spec['face_tags']),'外形主实体或顶面不符')
        require(src['line']==a['line'] and src['row_sha256']==a['row_sha256'] and
                src['sha256']==ref['sha256'] and row['fields']==a['parameter_source'] and
                spec['subtype']==a['subtype'] and str(sd['process_type'])==a['process_type'] and
                spec['template_source']['sha256']==NATIVE,'外形工序行序、参数或原生模板不符')
        tool=sd['mapping']
        require(tool['requested_name']==tool['selected_name']==a['tool'] and
                tool['selected_id'].startswith(DEMO+':'),'刀库原始刀号不符')
        require(all(v['source'] in ('template_literal','selected_tool_process_percent') for v in sd['parameters'].values()),
                '缺少刀库工艺参数，不采用默认参数')
        # Use the original registered name, even if an XC alias carries the same PRT bytes.
        spec['template']=a['template']
    return specs

def staged(plan,item):
    bound=plan['workbench_binding']['resources']
    require(bound['tool_library']==plan['process_lookup']['tool_library'],'刀库变更')
    return checked(plan,bound,item)

def applied(data):
    # Only count values actually sent to the NX builder or UF. A face cut
    # has no side allowance here. Z-level uses depth, not a planar XY stepover.
    excluded={101:{'side_stock'},602:{'stepover'},103:set()}[data['process_type']]
    return {k:v for k,v in data['parameters'].items() if k not in excluded}

def measured(data):
    return dict(data,spindle_rpm=data['feeds']['spindle'],cut_feed=data['feeds']['feed'])

def origin(c,bounds):
    return [0.,0.,bounds[5]+c['stock_top']+c['clearance']]

def make(ctx,nx,item,a,ev):
    import xc_shape_source_native as sh, complex_cam as cc, WorkbenchCsvMilling as milling
    require(nx.Session.GetSession().IsBatch,'外形只在批处理副本验证')
    tool=ctx['tools'][ev['tool']]
    spec=ctx['exterior_specs'][a['line']-26]
    data=spec['shape_template']
    require(data['mapping']['selected_id']==ev['tool'],'外形刀具记录不符')
    spec['name']=ev['name']
    setup=ctx['setup'];uf=nx.UF.UFSession.GetUFSession()
    op=sh.create_automatic(ctx['part'],setup,ctx['program'],ctx['method'],tool,ctx['wp'],
                           spec,nx,uf,cc,origin(ctx['cfg'],ctx['bounds']))
    for k,v in [('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
               ('TEMPLATE',a['native_sha256']),('FEATURE',item['feature_id']),('TOOL',ev['tool'])]:
        op.SetUserAttribute('XC_CSV_'+k,-1,v,nx.Update.Option.Now)
    ev.update(builder=a['nx_builder'],geom_tags=data['rectangle']['outer_plane_tags'],
              prior=data['committed_readback'],writes=applied(data))
    oc=setup.CAMOperationCollection
    with cc._core._builder(oc.CreateBuilder(op)) as b:
        require(type(b).__name__==a['nx_builder'],'外形 builder 不符')
        milling.inherit_registers(b)
        cg=b.CheckGeometry
        if cg is None:
            require(a['process_type']=='103','原生工序缺少夹具检查几何')
        else:
            g=cg.CreateGeometrySet();g.Selection.Add(ctx['fixtures']);cg.GeometryList.Append(g)
        cc._core._commit(b)
    with cc._core._builder(oc.CreateBuilder(op)) as b:
        milling.check_registers(b,tool,nx)
        if b.CheckGeometry is None:
            require(a['process_type']=='103' and len(ctx['fixtures'])==1,'仅对 2D 层切使用单独实体检查')
        else:
            require(set(cc._core._tags(b.CheckGeometry))=={f.Tag for f in ctx['fixtures']},'外形检查体不符')
    ev['actual']=measured(sh.read_automatic(op,spec,setup,nx,uf))
    require(ev['actual']==measured(ev['prior']) and op.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag==tool.Tag,'外形参数或刀具变更')
    return op

def verify(plan,ev,op,nx):
    import xc_shape_source_native as sh
    r,=[r for r in plan['process_lookup']['items'] if r['feature_id']=='EXTERIOR']
    a=ev['source']
    spec=staged(plan,r)[a['line']-26]
    sd=spec['shape_template']
    sd['clearance_origin']=origin(plan['config'],sd['rectangle']['bounds'])
    if (r['stages'][a['line']-26]!=a or sd['mapping']['selected_id']!=ev['tool'] or
        ev['writes']!=applied(sd) or ev['geom_tags']!=sd['rectangle']['outer_plane_tags']):return False
    raw=sh.read_automatic(op,spec,nx.Session.GetSession().Parts.Work.CAMSetup,nx,nx.UF.UFSession.GetUFSession())
    return raw==ev['prior'] and measured(raw)==ev['actual']

def zlevel(ctx,nx,op,ev):
    # Differential test: overriding unequal stocks on this exact Z-level
    # causes an NX CreationData warning. Preserve both native allowances.
    # The independent zero-stock replay with the whole body remains mandatory.
    import WorkbenchMaterial as mat,WorkbenchGouge as gx
    a=ev['source']
    require(a['csv_sha256']==VISE and a['line']==27 and a['process_type']=='602' and
            type(op).__name__=='ZLevelMilling' and a['native_sha256']==NATIVE and
            ev['actual']['doubles']=={'264':300.,'265':.1,'342':.5},'等高外形参数未验证')
    setup=ctx['setup']
    setup.GenerateToolPath([op])
    require(mat.valid_path(op),'无有效等高刀路')
    check=gx.check(setup,op,nx,holder=True,user_stock=False,stock=0.)
    require(check['check_scope']['holder_requested'] and not check['check_scope']['user_stock'],'等高余量检查模式异常')
    ev.update(length=op.GetToolpathCuttingLength(),gouge=check)

def plate_matches(matches,details,analysis,bound):
    """Bind a single occupied top face back to its six-plane exterior, never a boss."""
    if len(analysis.get('faces',[]))!=6:return matches,None
    import WorkbenchCsvChamfer as chamfer
    h=bound.get('shape',{}).get('sha256')
    library=bound.get('tool_library',{}).get('sha256')
    if not (h in ROUTES and library==DEMO or h in chamfer.PROFILES and library==chamfer.PROFILES[h][0]):
        return matches,None
    blank=[t for t in matches if t['kind']=='exterior' and not t['face_tags']]
    if len(blank)!=1:return matches,None
    import xc_shape_source_native as shape
    try:rect=shape.qualify_rectangle(analysis)
    except (ValueError,RuntimeError,TypeError,IndexError,KeyError):return matches,None
    walls=rect['outer_plane_tags'][:4]
    bottom,top=rect['outer_plane_tags'][-2:]
    occupied=[t for t in matches if t['kind']=='boss_or_top_plane' and t['descriptor'].get('seed_face_tags')==[top]
              and set(t['face_tags']) in ({top},{top,*walls})]
    if len(occupied)!=1:return matches,None
    owner=occupied[0]
    dims=owner['descriptor'];body=blank[0]['descriptor']
    witness=details.get(owner['feature_id'],{})
    if not (dims.get('depth_mm')==0 and witness.get('entity')=='planar_face' and witness.get('face_tags')==[top]
            and set(dims.get('side_face_tags',()))==set(walls)==set(body.get('base_wall_tags',()))
            and body.get('base_face_tag')==bottom):return matches,None
    new=dict(blank[0],face_tags=[top],top_face_tags=[top],descriptor=dict(body,seed_face_tags=[top]))
    return [new if t is blank[0] else t for t in matches],owner['feature_id']

def stock_note(plan,record):
    """The native residual sampler uses a nonzero stand-off and finite face points."""
    rows=[e for e in record.get('csv_frame',{}).get('steps',[]) if e['feature']=='EXTERIOR' and e['retained']]
    if not rows:return ''
    scan=record.get(record.get('final_verification','original'),{}).get('residual',{})
    distance=scan.get('offset_mm')
    if rows[0]['source']['process_type']=='603':
        return '按四条已建模 0.2 mm × 45° 倒角复核。外形前参考体保留为隐藏实体。'
    if rows[0]['source']['process_type']=='601':
        return '铝件-IPW 已按四道型腔、四道外形和三道选色曲面的原表顺序复查。外形底部留边按原表保留。'
    if rows[0]['source']['process_type'] in ('106','108'):
        note='原表 75% 步距与母版倾斜轮廓不兼容，同工序改为分层下刀，切深 1.3 mm。' if 'depth_mode' in rows[0]['writes'] else ''
        if rows[0]['source']['process_type']=='108':note='动态开粗原表步距为 0，保留 NX 母版的 10% 步距。此项待核对原软件语义。'
        if len(plan['analysis']['faces'])==16:note='D4 清角底界按距底 0.2 mm 试算，已保留原表及实际切削高度。'
        if any(e['source']['process_type']=='605' for e in rows):
            note+='曲面工序已按原表颜色单独绑定。'
            rows=[e for e in rows if e['source']['process_type']=='106']
        return note+'已复核原表侧壁与倒角。末道侧壁底偏置 %+.3f mm，侧余量 %.3f mm。保留隐藏参考体。采样未检出不代表没有留料。'%(rows[-1]['actual']['bottom_offset'],rows[-1]['actual']['side_stock'])
    top=rows[0]['actual']['doubles']['264']
    floor=rows[-1]['actual']['doubles']['264']
    return ('原表飞顶面余量 %.3f mm，末道底余量 %+.3f mm。%s采样未检出不代表没有留料。'%(
        top,floor,'采样偏距 %.4f mm。'%distance if distance is not None else ''))

def intersections(triangles,axis,x,y):
    """Sorted distinct crossings, retaining detached stock."""
    i,j=[v for v in (0,1,2) if v!=axis]
    hits=[]
    for a,b,c in triangles:
        ui,uj=b[i]-a[i],b[j]-a[j]
        vi,vj=c[i]-a[i],c[j]-a[j]
        det=ui*vj-uj*vi
        if abs(det)<1e-11:continue
        u=((x-a[i])*vj-(y-a[j])*vi)/det
        v=((y-a[j])*ui-(x-a[i])*uj)/det
        if min(u,v,1.-u-v)<-1e-9:continue
        hit=a[axis]+u*(b[axis]-a[axis])+v*(c[axis]-a[axis])
        require(math.isfinite(hit),'截面坐标无效')
        hits.append(hit)
    distinct=[]
    for v in sorted(hits):
        if not distinct or v-distinct[-1]>1.e-6:distinct.append(v)
    return distinct

def spans(triangles,axis,x,y):
    distinct=intersections(triangles,axis,x,y)
    require(len(distinct)==2,'IPW 截面不唯一，不能推断留料')
    return distinct

def plate_stock(plan,record,folder):
    """Read only the verified NX mesh for the selected V4 flat plate."""
    from pathlib import Path
    import json,hashlib
    folder=Path(folder)
    q=plan['process_lookup']
    item,=[r for r in q['items'] if eligible(q,r)]
    require(len(plan['analysis']['faces'])==len(set(item['face_tags']))==6 and
            not record['rows'] and record['operations']==['CV_01_01','CV_01_02','CV_01_03'] and
            all(e['retained'] and e['source']==a for e,a in zip(record['csv_frame']['steps'],item['stages'],strict=True)),
            '非独立六面平板')
    root=folder/'review/sampling/uniform_after'
    raw=(root/'final_ipw.json').read_bytes()
    scan=json.loads((root/'comparison.json').read_bytes())
    require(hashlib.sha256(raw).hexdigest()==scan['mesh_sha256'] and scan['face_count']==6 and
            scan['boundary_or_nonmanifold_edges']==0,'平板复查网格变化或不封闭')
    mesh=json.loads(raw)
    require(mesh['units']=='mm' and mesh['source']=='NX_native_toolpath_IPW','网格来源不符')
    x0,y0,z0,x1,y1,z1=plan['analysis']['bounds']
    tri=mesh['triangles']
    ratios=(.237,.491,.762)
    xs=[x0+t*(x1-x0) for t in ratios]
    ys=[y0+t*(y1-y0) for t in ratios]
    top=[spans(tri,2,x,y)[1]-z1 for x in xs for y in ys]
    require(z1-z0>1.4,'平板过薄，侧边截面不适用')
    def sides(z):
        delta=[]
        for axis,values,lower,upper in ((0,ys,x0,x1),(1,xs,y0,y1)):
            for u in values:
                start,end=spans(tri,axis,u,z0+z)
                delta.extend([lower-start,end-upper])
        return delta
    def mm(v):return '%.4f'%(0. if abs(v)<.00005 else v)
    sections=[('顶面',top)]+[('距底 '+mm(z)+' mm 的侧面',sides(z)) for z in (.2,.7,(z1-z0)*.5)]
    text='平板 IPW 截面与成品的距离，正值为留料，负值需核对缺料。'
    for name,values in sections:
        low,high=mm(min(values)),mm(max(values))
        text+='%s %s mm。'%(name,low if low==high else low+' 至 '+high)
    text+='只核对 9 条顶面测线和每层 6 条横向测线，未作整件尺寸放行。'
    (folder/'review/exterior_stock.txt').write_text(text+'\n'+scan['mesh_sha256']+'\n','utf8')
    return text
