"""Selected V6 outer wall operations. Derive every numeric override from the pinned line."""
import math
from WorkbenchCsvExterior import require
import WorkbenchCsvChamfer as ch

FIELDS={'top_offset':'TopOffset','bottom_offset':'ZDepthOffset','depth_per_cut':'DepthPerCut',
        'side_stock':'WallStock','part_stock':'PartStock','floor_stock':'FloorStock'}
def overrides(a):
    f=a['parameter_source']
    require(a['process_type']=='106' and f['area_face_type']=='6','需外侧壁原工序')
    values={k:float(f[k]) for k in ('top_offset','bottom_offset')}
    for k,sentinel in [('side_stock',-200),('floor_stock',-200),('depth_per_cut',-2),
                       ('stepover',-1),('spindle_rpm',-1),('cut_feed',-1)]:
        v=float(f[k])
        if v==sentinel:continue
        require(math.isfinite(v) and (v>=0 if 'stock' in k else v>0),'外形参数超出范围')
        values[k]=v
    require(('side_stock'in values)==('floor_stock'in values),'独立余量未支持')
    if 'side_stock'in values:values['part_stock']=values['side_stock']
    # NX 2412 CAMRampProfileInvalidStepover. This exact CSV calls for layered
    # machining and 75% flat, incompatible with the inherited ramp-by-depth.
    # Keep the source Operation, Feed, Tool, Depth and Stepover; record the
    # depth-mode change separately from the values explicitly in the CSV.
    if (a['csv_sha256']=='cc20f5a1fff4f56cb122f2f7a48832137fd3d3e176c665ecccbe67d99f45153d' and
            a['row_sha256']=='443ba932695e45e643295b5def80006408c5190b92b93392fa2951a0b91de9a3'):
        require(values.get('stepover')==75. and values.get('depth_per_cut')==1.3,'分层原表冲突')
        values['depth_mode']='0'
    return values

def read(b,op,nx):
    import complex_cam as cc,WorkbenchCsvFrame as frame
    uf=nx.UF.UFSession.GetUFSession()
    q=frame.snapshot(b,cc)
    for name in ('part','walls','area'):del q[name]
    q.update(ch.feeds(b,nx),part_stock=b.CutParameters.PartStock.Value,
        mode=uf.Param.AskIntValue(op.Tag,270),raw_percent=uf.Param.AskDoubleValue(op.Tag,273),
        raw_floor=uf.Param.AskDoubleValue(op.Tag,264),raw_part=uf.Param.AskDoubleValue(op.Tag,265),
        step_type=str(b.BndStepover.StepoverType),stepover=b.BndStepover.PercentToolFlatBuilder.Value,
        depth_mode=str(b.CutDepths),wall_blank=b.WallBlankThickness.Value)
    return q

def validate(ev):
    a=ev['source'];q=ev['actual'];prev=ev['prior'];values=overrides(a)
    require(ch.uid(a)==ev['tool'] and values==ev['writes'] and not q['auto_wall'],'原表参数或刀具未绑定')
    ch.confirm_feeds(ev)
    for k in (*FIELDS,'stepover','step_type','mode','pattern','depth_mode','walls_only','offset','wall_blank'):
        target=values.get(k,prev[k])
        require(q[k]==target or isinstance(target,float) and abs(q[k]-target)<1.e-6,'外形参数变化 '+k)
    if 'depth_mode'in values:
        require(prev['depth_mode']=='1' and prev['pattern']=='7','母版已变化，请重新核对分层方式')
    if 'stepover'in values:
        require(q['mode']==4 and q['step_type']=='3' and abs(q['raw_percent']-values['stepover'])<1.e-6,'原表步距百分比不符')
    if 'floor_stock'in values:
        require(not q['same_stock'] and abs(q['raw_floor']-values['floor_stock'])<1.e-6 and
                abs(q['raw_part']-values['part_stock'])<1.e-6,'独立底面或侧壁余量未生效')
    else:require(q['same_stock']==prev['same_stock'],'不得改变余量模式')

def geometry(b,body,fixture,tags):
    import complex_cam as cc
    def ids(g):return sorted(cc._core._tags(g))
    require(len(set(tags))==len(tags) and len(tags) in (4,7) and ids(b.WallGeometry)==sorted(tags) and not ids(b.CutAreaGeometry) and
            ids(b.PartGeometry)==[body.Tag] and ids(b.CheckGeometry)==[fixture.Tag],'四壁、零件、夹具回读不符')

def make(ctx,nx,item,a,ev):
    import complex_cam as cc,WorkbenchCsvMilling as mill
    setup=ctx['setup'];oc=setup.CAMOperationCollection
    tool=ctx['tools'][ev['tool']];fixture,=ctx['fixtures'];body=ctx['body']
    require(nx.Session.GetSession().IsBatch and ch.uid(a)==ev['tool'],'仅允许原表批量验证')
    tags=ctx['exterior_specs'][0]['walls']
    ev.update(builder=a['nx_builder'],geom_tags=tags,writes={})
    op=oc.Create(ctx['program'],ctx['method'],tool,ctx['wp'],a['template'],a['subtype'],
        nx.CAM.OperationCollection.UseDefaultName.FalseValue,ev['name'])
    setup.SetTemplateStatus([op],False,False)
    for k,v in [('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
                ('TEMPLATE',a['native_sha256']),('FEATURE',item['feature_id']),('TOOL',ev['tool'])]:
        op.SetUserAttribute('XC_CSV_'+k,-1,v,nx.Update.Option.Now)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        require(type(b).__name__==a['nx_builder'],'非原生外形侧壁工序')
        if a['process_type']=='105':
            import WorkbenchCsvNotch as notch
            notch.configure(b,op,nx,ctx,ev,fixture,body)
        elif a['process_type']=='108':
            import WorkbenchCsvAdaptive as adaptive
            adaptive.configure(b,op,nx,ctx,ev,fixture,body)
        else:configure(b,op,nx,ctx,ev,fixture,body,tags,a)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        mill.check_registers(b,tool,nx)
        if a['process_type']=='105':
            import WorkbenchCsvAdaptive as adaptive
            adaptive.geometry(b,body,fixture)
            ev['actual']=notch.read(b,op,nx)
            notch.validate(ev)
        elif a['process_type']=='108':
            adaptive.geometry(b,body,fixture)
            ev['actual']=adaptive.read(b,op,nx)
            adaptive.validate(ev)
        else:
            geometry(b,body,fixture,tags)
            ev['actual']=read(b,op,nx)
            validate(ev)
    return op

def configure(b,op,nx,ctx,ev,fixture,body,tags,a):
    import complex_cam as cc,WorkbenchCsvMilling as mill
    ev['prior']=read(b,op,nx)
    mill.inherit_registers(b)
    cc._core._geometry_binding(b,'PartGeometry',[body])
    b.Geometry.AutoWallSelection=False
    cc._core._geometry(b,'WallGeometry',[ctx['faces'][k]for k in tags],0.,.01)
    g=b.CheckGeometry;gs=g.CreateGeometrySet();gs.Selection.Add([fixture]);g.GeometryList.Append(gs)
    cp=b.CutParameters
    values=overrides(a);writes=ev['writes']
    if 'floor_stock'in values:cp.FloorSameAsPartStock=False
    for k,name in FIELDS.items():
        if k in values:
            cc._core._length_value(cp if 'stock'in k else b,name,values[k],nx.CAM)
            writes[k]=values[k]
    if 'depth_mode'in values:
        require(ev['prior']['depth_mode']=='1' and ev['prior']['pattern']=='7','原母版分层方式不符')
        b.CutDepths=nx.CAM.VolumeBased25DMillingOperationBuilder.CutDepthsType.Levels
        writes['depth_mode']=str(b.CutDepths)
    if 'stepover'in values:
        require(ev['prior']['mode']==4 and ev['prior']['step_type']=='3','原生模板不接受百分比步距')
        b.BndStepover.PercentToolFlatBuilder.Value=writes['stepover']=values['stepover']
    ch.set_feeds(b,nx,a,writes)
    cc._core._commit(b)

def verify(b,op,tool,nx,plan,ev,fixture,body,mapped):
    import complex_cam as cc,WorkbenchCsvTools as ct
    import WorkbenchHolders as hh,xc_tool_assembly as assembly,xc_assembly_binding as bind
    part=nx.Session.GetSession().Parts.Work
    r,=[r for r in plan['process_lookup']['items'] if r['kind']=='exterior']
    bound=plan['workbench_binding']['resources']
    model=ch.checked(plan,bound,r)
    row=ct.Library(bound['tool_library']).read(ev['source']['tool'])
    require(ev['tool']==row['selected_id'] and ev['source'] in r['stages'] and
            ev['geom_tags']==model['walls'],'侧壁记录不符')
    ct.confirm(part,nx,tool,row,nx.UF.UFSession.GetUFSession().Param.AskIntValue(tool.Tag,1038))
    holder=next(q for q in hh.combinations() if q['label']=='BT40-28-L73')
    d=row['dimensions_mm']
    ap=assembly.prepare_assembly(tool_dimensions_mm=d,directory=str(hh.SOURCE),
            stickout_mm=row.get('stickout',d['FL']+min(5.,d['L']-d['FL'])),holder_offset_mm=0.,**holder['selection'])
    back=bind.readback(part.CAMSetup,tool,dict(auto_tool=row,tool_assembly=ap),cc)
    require(back['native_verified'] and back['builder_readback_matches'],'外形刀柄重开不符')
    if ev['source']['process_type']=='105':
        import WorkbenchCsvAdaptive as adaptive,WorkbenchCsvNotch as notch
        require(len({mapped(t)for t in ev['geom_tags']})==7,'内角外轮廓不符')
        adaptive.geometry(b,body,fixture)
        notch.validate(ev)
        return notch.read(b,op,nx)==ev['actual']
    if ev['source']['process_type']=='108':
        import WorkbenchCsvAdaptive as adaptive
        require(len({mapped(t)for t in ev['geom_tags']})==4,'外形区域变化')
        adaptive.geometry(b,body,fixture)
        adaptive.validate(ev)
        return adaptive.read(b,op,nx)==ev['actual']
    geometry(b,body,fixture,[mapped(t)for t in ev['geom_tags']])
    validate(ev)
    return read(b,op,nx)==ev['actual']
