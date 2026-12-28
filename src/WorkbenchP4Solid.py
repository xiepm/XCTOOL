"""Original NX point-to-point checks with the original cutter's native solid assembly.

Only for the isolated P4 batch. All catalogs are job-local and never published
to the user's library. The solid exists before generating the first path.
"""
from pathlib import Path
import hashlib,json,os,math,shutil,re

METRIC='UGII_CAM_LIBRARY_TOOL_METRIC_DIR'
GRAPHICS='UGII_CAM_LIBRARY_TOOL_GRAPHICS_PATH'

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def dump(path,record):
    with path.open('x',encoding='utf8')as f:
        json.dump(record,f,ensure_ascii=False,allow_nan=False,indent=1)

def prepare_env(folder,nx_dir,env):
    """Copy the standard metric DB to a new directory before the NX child starts."""
    folder=Path(folder).resolve()
    target=folder/'solid_tools'
    target.mkdir()
    metric=target/'metric'
    graphics=target/'graphics'
    graphics.mkdir()
    original=Path(nx_dir)/'MACH/resource/library/tool/metric'
    shutil.copytree(original,metric)
    if sha(metric/'tool_database.dat')!=sha(original/'tool_database.dat'):
        raise ValueError('刀具库副本校验失败')
    env[GRAPHICS]=str(graphics)+os.sep
    env[METRIC]=str(metric)+os.sep

def paths(folder,nx):
    session=nx.Session.GetSession()
    folder=Path(folder).resolve()
    root=folder/'solid_tools'
    if not session.IsBatch or root.resolve()!=root:
        raise ValueError('仅允许在独立批次内建立刀具装配')
    for var,key in [(GRAPHICS,'graphics'),(METRIC,'metric')]:
        directory=root/key
        if not (directory.is_dir() and directory.resolve()==directory and
                Path(session.GetEnvironmentVariableValue(var)).resolve()==directory and
                Path(os.environ[var]).resolve()==directory):
            raise ValueError('NX 未使用本批次隔离刀库')
    return root

def require(condition,message):
    if not condition:raise ValueError(message)

def factory(setup,meta):
    if meta.get('reamer'):return setup.CAMGroupCollection.CreateDrillReamerToolBuilder
    if meta.get('spot_drill'):return setup.CAMGroupCollection.CreateDrillSpotdrillToolBuilder
    return getattr(setup.CAMGroupCollection,'CreateDrillStdToolBuilder' if 'TlPointAngBuilder' in meta['parameters'] else 'CreateMillToolBuilder')

def snapshot(setup,tool,meta):
    import complex_cam as cc
    with cc._core._builder(factory(setup,meta)(tool))as b:
        hb=b.HolderSectionBuilder
        ss=[list(hb.GetAllParameters(hb.GetSection(i))) for i in range(hb.NumberOfSections)]
        return dict(name=tool.Name,tag=tool.Tag,fields={k:getattr(b,k).Value for k in meta['parameters']},holder=ss,
            offset=hb.TlHolderOffsetBuilder.Value,ref=b.TlLibref,href=b.HolderLibraryReference,kind=[str(k)for k in tool.GetTypeAndSubtype()],
            ids=[[a.Title,a.StringValue]for a in tool.GetUserAttributes()if a and a.Title=='XC_TOOL_SOURCE_ID'])

def verify_tool(shot,meta):
    a=meta['assembly']
    slots=a['holder']['sections']
    require(a['native_verified'] and a['builder_readback_matches'] and a['shank'] is None and
            a['holder']['offset_mm']==shot['offset']==0 and len(slots)==len(shot['holder'])>0,'刀柄分段或偏置未核实')
    require(shot['name'].upper()==meta['name'].upper() and all(abs(shot['fields'][k]-v)<1.e-7 for k,v in meta['parameters'].items()),'刀具或刀号与原记录不一致')
    if meta.get('reamer'):
        f=shot['fields']
        require(shot['kind']==['1','11'] and f['TlDiameterBuilder']==f['TlShankDiaBuilder']
            and all(f[k]==0. for k in ('TlTipLengthBuilder','TlTaperAngBuilder','TlTaperDiaDistBuilder'))
            and 0.<f['TlFluteLnBuilder']<f['TlHeightBuilder'],'原铰刀型式或尺寸不符 '+str(shot['kind']))
    elif meta.get('spot_drill'):
        f=shot['fields']
        require(shot['kind']==['1','9'] and meta['source_id']=='8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f:20:9232'
            and abs(f['TlPointAngBuilder']-90.)<1.e-7 and f['TlDiameterBuilder']==f['TlShankDiaBuilder']==3.
            and f['TlHeightBuilder']==50. and f['TlFluteLnBuilder']==35.,'原库 ZXZ3 型式或尺寸不符')
    elif meta.get('chamfer_45'):
        f=shot['fields']
        require(shot['kind']==['0','31'] and f['TlShankDiaBuilder']==0. and f['TlTaperAngBuilder']==45. and
            f['TlCor1RadBuilder']==0. and f['TlFluteLnBuilder']==f['TlDiameterBuilder']/2 in (3.,5.),
            '原表 45 度倒角铣刀类型或尺寸不符')
    else:require(shot['kind']==(['1','5'] if 'TlPointAngBuilder'in meta['parameters'] else ['0','1']),'未验证的刀具类型')
    fields=('lower_diameter_mm','length_mm','native_taper','upper_diameter_mm','corner_radius_mm')
    for section,expected in zip(shot['holder'],slots):
        require(len(section)==5 and all(abs(x-expected[k])<1.e-7 for x,k in zip(section,fields)),'刀柄尺寸或锥度变化')

def equivalent(old,new,*,same_session):
    keys=['name','kind','fields','offset','ids']
    if same_session:keys.append('tag')
    require(all(new[k]==old[k] for k in keys),'装配前后刀具身份、刀号或参数变化')
    require(len(old['holder'])==len(new['holder'])>0 and
            all(len(a)==len(b)==5 and all(abs(x-y)<1.e-9 for x,y in zip(a,b))
                for a,b in zip(old['holder'],new['holder'])),'刀柄轮廓变化')

def bounds(body,nx):
    return list(nx.UF.UFSession.GetUFSession().ModlGeneral.AskBoundingBox(body.Tag))

def members(part,nx):
    return sorted([b for b in part.Bodies if b.IsSolidBody],key=lambda b:bounds(b,nx)[0])

def describe(part,nx):
    uf=nx.UF.UFSession.GetUFSession()
    def shape(body):
        def key(face):
            kind,x,y,z,r,a,d=uf.Modeling.AskFaceData(face.Tag)
            return [kind,d]+[round(v,7)for v in [*x,*y,*z,r,a]]
        return sorted(key(f)for f in body.GetFaces())
    return [dict(name=b.Name,box=bounds(b,nx),topology=shape(b),
                 attrs=[a.StringValue for a in b.GetUserAttributes() if a and a.Title=='UGII_CAM_MACHINING_ATTR'])
            for b in members(part,nx)]

def check_shape(pieces,shot):
    require(len(pieces)==3 and [o['attrs']for o in pieces]==[['CUTTING'],[],['HOLDER_BODY']],'导出的刀具缺少切削体、刀杆或刀柄')
    c,s,h=[o['box']for o in pieces]
    fields=shot['fields']
    d=fields['TlDiameterBuilder']/2
    shank=fields['TlShankDiaBuilder']/2
    if shot['kind']==['0','31']:
        require(shank==0. and d in (3.,5.) and any(x[0]==17 and abs(x[-1]-math.pi/4)<1.e-6
                for x in pieces[0]['topology']),'倒角切削体不符合原始 45 度锥形')
        shank=d  # NX exports an integral straight section for these verified chamfer cutters.
    l=fields['TlHeightBuilder']
    fl=fields['TlFluteLnBuilder']
    r=max(max(k[0],k[3])for k in shot['holder'])/2
    end=l+sum(k[1]for k in shot['holder'])
    for box,wanted in [(c,[0.,-d,-d,fl,d,d]),(s,[fl,-shank,-shank,l,shank,shank]),(h,[l,-r,-r,end,r,r])]:
        require(len(box)==6 and all(abs(x-y)<1.e-5 for x,y in zip(box,wanted)),'装配实体尺寸与原刀具不一致')

def close(p,nx):
    p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)

def activate(p,nx):
    s=nx.Session.GetSession()
    if s.Parts.Display!=p or s.Parts.Work!=p:
        code,status=s.Parts.SetDisplay(p,False,False)
        if status:status.Dispose()
    require(s.Parts.Display==p and s.Parts.Work==p,'无法恢复原显示部件')

def build_model(part,nx,expected):
    import NXOpen.SIM as sim
    kim=part.CreateKinematicConfigurator()
    cc=kim.ComponentCollection
    require(not list(cc) and not kim.GetJunctionNames(),'新导出实体上已有运动学组件')
    solids=members(part,nx)
    b=cc.CreateToolBaseComponentBuilder(None)
    try:
        b.Name='XC_TOOL'
        base=b.Commit()
    finally:b.Destroy()
    # NX assembly convention has +X along the physical shank from tip to spindle.
    # ToolZero and ToolTip both use the part axes, not the machining MCS axes.
    for name,role,xx in [('SIM_TOOL_MOUNT','ToolZero',expected[-1]['box'][3]),('SIM_TOOL_TIP','ToolTip',0.)]:
        b=kim.CreateJunctionBuilder(base,None)
        try:
            b.Name=name
            b.Classification=getattr(sim.KinematicJunctionBuilder.SystemClass,role)
            mat=nx.Matrix3x3()
            mat.Xx=mat.Yy=mat.Zz=1.
            b.Csys=part.CoordinateSystems.CreateCoordinateSystem(nx.Point3d(xx,0.,0.),mat,False)
            j=b.Commit()
            if j.Tag not in [k.Tag for k in base.GetJunctions()]:base.InsertJunction(j)
        finally:b.Destroy()
    for comp in list(cc):
        if comp.Tag==base.Tag:continue
        builder=cc.CreateComponentBuilder(base,comp)
        try:
            if builder.Name=='CUTTING':builder.SetGeometries(solids[:1])
            elif builder.Name=='NON_CUTTING':
                cls=sim.KinematicComponentBuilder.SystemClass.ToolNonCutting
                if not builder.IsOfSystemClass(cls):builder.AddSystemClass(cls)
                builder.SetGeometries(solids[1:])
            else:raise ValueError('多余运动学组件 '+builder.Name)
            builder.Commit()
        finally:builder.Destroy()
    # NX can clear the holder attribute when assigning the non-cutting class.
    # Preserve the original role of every labeled body and compare after reopening.
    for b,row in zip(solids,expected):
        if row['attrs']:b.SetUserAttribute('UGII_CAM_MACHINING_ATTR',-1,row['attrs'][0],nx.Update.Option.Now)
    stat=part.Save(nx.BasePart.SaveComponents.FalseValue,nx.BasePart.CloseAfterSave.FalseValue)
    stat.Dispose()

def inspect_model(part,nx,pieces,*,checking=False):
    import NXOpen.SIM as sim
    require(describe(part,nx)==pieces,'实体几何、属性或分段与原始导出不一致')
    kim=part.KinematicConfigurator
    cc=kim.ComponentCollection
    solids=members(part,nx)
    mapping={'XC_TOOL':('Tool',[]),'CUTTING':('ToolCutting',solids[:1]),'NON_CUTTING':('ToolNonCutting',solids[1:])}
    components={}
    bases=[comp for comp in cc if not comp.GetParent()]
    if checking:
        # During GougeCheck NX attaches two temporary spin components to the tool.
        mapping.update(CUTTING_SPUN=('ToolCutting',[]),NON_CUTTING_SPUN=('ToolNonCutting',[]))
    require(len(bases)==1 and len(list(cc))==len(mapping),'装配组件数量异常')
    for comp in cc:
        builder=cc.CreateComponentBuilder(comp.GetParent(),comp)
        try:
            name=builder.Name
            role,want=mapping[name]
            require(builder.IsOfSystemClass(getattr(sim.KinematicComponentBuilder.SystemClass,role)) and
                    {b.Tag for b in builder.GetGeometries()}=={b.Tag for b in want},'刀具组件的类别或实体集合不一致')
            require((name=='XC_TOOL' and comp.Tag==bases[0].Tag)or
                    (name!='XC_TOOL' and comp.GetParent().Tag==bases[0].Tag),'组件层级异常')
            spinning=name.endswith('_SPUN')
            cls=sim.KinematicComponentBuilder.SystemClass
            require(builder.IsOfSystemClass(cls.Spinning)==spinning and
                    (not spinning or not comp.GetJunctions()),'旋转组件的运动学定义异常')
            components[name]=role
        finally:builder.Destroy()
    require(components.keys()==mapping.keys(),'装配组件不完整')
    refs={}
    for j in bases[0].GetJunctions():
        b=kim.CreateJunctionBuilder(bases[0],j)
        try:
            name=b.Name
            role,x={'SIM_TOOL_MOUNT':('ToolZero',pieces[-1]['box'][3]),'SIM_TOOL_TIP':('ToolTip',0.)}[name]
            m=j.Matrix
            xyz=[j.Origin.X,j.Origin.Y,j.Origin.Z]
            axis=[getattr(m,k) for k in ('Xx','Xy','Xz','Yx','Yy','Yz','Zx','Zy','Zz')]
            require(b.Classification==getattr(sim.KinematicJunctionBuilder.SystemClass,role)and
                    math.dist(xyz,[x,0.,0.])<1.e-7 and axis==[1.,0.,0.,0.,1.,0.,0.,0.,1.],'刀尖或安装点坐标不匹配')
            refs[name]=dict(role=role,origin=xyz,matrix=axis)
        finally:b.Destroy()
    require(len(refs)==len(kim.GetJunctionNames())==2,'刀具安装点不完整')
    return dict(components={k:v for k,v in components.items()if not k.endswith('_SPUN')},junctions=refs)

def materialize(ctx,nx,root,source,meta):
    import complex_cam as cc
    setup=ctx['setup']
    work=ctx['part']
    tool=ctx['tools'][source]
    session=nx.Session.GetSession()
    before=snapshot(setup,tool,meta)
    verify_tool(before,meta)
    require(not before['ref'] and not before['href'],'已有库引用的刀具不自动改绑')
    ref='XC'+hashlib.sha256((source+'|'+tool.Name).encode('utf8')).hexdigest()[:16].upper()
    path=root/'graphics'/(ref+'.prt')
    db=root/'metric/tool_database.dat'
    require(not path.exists()and ref.encode()not in db.read_bytes(),'隔离装配编号冲突')
    info=dict(source=source,ref=ref,before=before,production_release=False)
    # Export before operation undo marks. NX ExportPart resets the undo stack.
    tool.ExportPart(str(path))
    require(session.Parts.Work==work and path.is_file(),'未能导出原刀具实体')
    part,=[p for p in session.Parts if Path(p.FullPath).resolve()==path]
    info['export_sha256']=sha(path)
    try:
        activate(part,nx)
        pieces=info['pieces']=describe(part,nx)
        check_shape(pieces,before)
        build_model(part,nx,pieces)
    finally:
        activate(work,nx)
        close(part,nx)
    part,load=session.Parts.OpenBaseDisplay(str(path));load.Dispose()
    try:info['readback']=inspect_model(part,nx,pieces)
    finally:
        activate(work,nx)
        close(part,nx)
    info['assembly_sha256']=sha(path)
    with cc._core._builder(factory(setup,meta)(tool))as b:
        ex=b.CutterExportBuilder
        opt=nx.CAM.CutterExport.SaveFlags.CreateNew
        target='CHUCKING_REAMER' if meta.get('reamer') else 'SPOT_DRILL' if meta.get('spot_drill') else 'CHAMFER_MILL_NON_INDEXABLE' if meta.get('chamfer_45') else 'TWIST_DRILL'if 'TlPointAngBuilder'in meta['parameters']else 'END_MILL_NON_INDEXABLE'
        require(target in ex.GetValidTargetClasses(opt,''),'未提供原刀具对应的 NX 刀具库分类')
        ex.SaveFlag=opt
        ex.Libref=ref
        ex.TargetClass=target
        ex.Export()
    info['db_class']=target
    row,=[a for a in db.read_bytes().splitlines()if ref.encode()in a]
    info['row_sha256']=hashlib.sha256(row).hexdigest()
    with cc._core._builder(factory(setup,meta)(tool))as b:
        b.TlLibref=ref
        cc._core._commit(b)
    tool.UpdateFromLibrary()
    if meta.get('spot_drill'):
        # A SPOT_DRILL library refresh has no FL field. Restore only the measured
        # record's original UF length after checking the exported solid shape.
        uf=nx.UF.UFSession.GetUFSession()
        info['refresh_flute']=uf.Param.AskDoubleValue(tool.Tag,1002)
        info['refresh_radius']=uf.Param.AskDoubleValue(tool.Tag,1005)
        require(info['refresh_flute'] in (0.,35.,50.) and info['refresh_radius']==0.,'点钻库刷新后出现异常尺寸')
        if info['refresh_flute']!=before['fields']['TlFluteLnBuilder']:
            uf.Param.SetDoubleValue(tool.Tag,1002,before['fields']['TlFluteLnBuilder'])
    after=info['after']=snapshot(setup,tool,meta)
    verify_tool(after,meta)
    equivalent(before,after,same_session=True)
    require(after['ref']==ref and after['href'] and sha(path)==info['assembly_sha256'],'装配回读失败')
    proof=root/(ref+'.json')
    dump(proof,info)
    return dict(reference=ref,sha256=sha(proof),assembly=info['assembly_sha256'])

def prepare(ctx,nx,folder,rows,legacy):
    ids={}
    for row in rows:
        for stage in row['native']:
            if stage['stage']['subtype'] not in legacy:continue
            for q in stage.get('targets',[]):
                if not q.get('segment') or q.get('slot') or q.get('ring') or q.get('guided'):continue
                sid=q['tool']['selected_id']
                if sid in ctx['tools']:ids[sid]=None
    if not ids:return
    root=paths(folder,nx)
    require(ctx['part'].PartUnits==nx.BasePart.Units.Millimeters and
            Path(ctx['part'].FullPath).resolve()==root.parent/'P4_TEST.prt','需要批处理公制副本')
    for sid in ids:
        meta,=[t for t in ctx['tool_readback']if t['source_id']==sid]
        ids[sid]=materialize(ctx,nx,root,sid,meta)
    ctx['solid_kits']=ids

def inspect_binding(op,nx,folder,meta,binding,*,same_session):
    root=paths(folder,nx)
    ref=binding['reference']
    require(re.fullmatch('XC[A-F0-9]{16}',ref),'无效刀具引用')
    stamp=root/(ref+'.json')
    path=root/'graphics'/(ref+'.prt')
    require(sha(stamp)==binding['sha256'] and sha(path)==binding['assembly'],'刀具装配记录或模型已改变')
    info=json.loads(stamp.read_bytes())
    require(info['source']==meta['source_id']and info['ref']==ref and info['assembly_sha256']==binding['assembly'],'刀具装配与原刀具不一致')
    row,=[a for a in (root/'metric/tool_database.dat').read_bytes().splitlines()if ref.encode()in a]
    require(info['row_sha256']==hashlib.sha256(row).hexdigest(),'刀具库记录已改变')
    tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
    shot=snapshot(op.OwningPart.CAMSetup,tool,meta)
    verify_tool(shot,meta)
    equivalent(info['before'],shot,same_session=same_session)
    require(shot['ref']==ref and shot['href']==info['after']['href'],'重开后刀具或刀柄库引用不一致')
    return path,info

def check(ctx,nx,folder,ev,op,*,same_session=True):
    import WorkbenchGouge as gx
    sid=ev['tool']
    meta,=[t for t in ctx['tool_readback']if t['source_id']==sid]
    binding=ctx['solid_kits'][sid]
    path,kit=inspect_binding(op,nx,folder,meta,binding,same_session=same_session)
    setup=ctx['setup']
    class Native:
        done=False
        def GougeCheck(self,items,holder,parametric,user_stock,stock):
            require(len(items)==1 and items[0].Tag==op.Tag and holder and parametric and not user_stock and stock==0.,'原工序检查范围不符')
            setup.GougeCheck(items,True,False,False,0.)
            self.done=True
    native=Native()
    check=gx.check(native,op,nx,holder=True,user_stock=False,stock=0.)
    check['check_scope']['parametric_tool']=False
    ev['gouge']=check
    require(native.done and check['completed'] and check['diagnostics']['execution_observed'],'未观察到实体检查')
    asm,=[p for p in nx.Session.GetSession().Parts if p.FullPath and Path(p.FullPath).resolve()==path]
    require(sha(path)==binding['assembly'] and inspect_model(asm,nx,kit['pieces'],checking=True)==kit['readback'],'原生检查加载的装配与导出刀具不同')
    ev['solid_tool']=dict(binding,loaded=True,spin_components_verified=True,operation_type=450,clsf_sha256=ev['clsf_sha256'])
    return check

def verify_reopen(op,nx,folder,entry,meta):
    binding=entry['solid_tool']
    require(binding['loaded'] and binding['spin_components_verified'] and binding['operation_type']==450==int(nx.UF.UFSession.GetUFSession().Oper.AskOperType(op.Tag)) and
            binding['clsf_sha256']==entry['clsf_sha256']and meta['source_id']==entry['tool'],'孔工序或刀具发生变化')
    inspect_binding(op,nx,folder,meta,binding,same_session=False)
    g=entry['gouge']
    c=g['check_scope']
    require(c['holder_requested'] and not c['parametric_tool'] and not c['user_stock'] and c['stock_mm']==0. and
            g['completed'] and g['diagnostics']['execution_observed'],'缺少实体检查证据')
    status=op.GougeCheckResults
    try:
        require((str(status.GougeCheckStatus),status.NumberGouges,status.NumberHolderCollisions)==
                (g['native_status'],g['gouges'],g['holder_collisions']),'实体检查状态未保存')
    finally:status.Dispose()
