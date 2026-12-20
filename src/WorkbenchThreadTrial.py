"""Batch-only comparison on a throwaway copy. Optional review copy only. No posting or release."""
import WorkbenchThreadPlain as mode
from pathlib import Path
import math,sys,os,subprocess,shutil,json,traceback,hashlib
from WorkbenchThreadForm import CATALOG_SHA256 as FORM_SHA256
def obj(p):return json.loads(p.read_bytes())
def sha(p):
    # A high-resolution PROFILES IPW is over 1 GB. Stream even inside NX.
    with p.open('rb') as file:
        return hashlib.file_digest(file,'sha256').hexdigest()

def collect_terminal_design(modeling,solid,h,reference,dest):
    """Direct NX containment of solid material near the abrupt terminal face."""
    import csv
    x,y,top=h['center']
    lo,hi=h['lower_radius_mm'],h['upper_radius_mm']
    bottom=top-h['depth_mm']
    pitch=1.25
    mid=(lo+hi)/2.
    def status(a,r,z):
        point=[x+r*math.cos(a),y+r*math.sin(a),z]
        code=modeling.AskPointContainment(point,solid.Tag)
        if code not in (1,2,3):raise ValueError('unknown material state')
        return code,point
    # Find solid-to-void transition in the first turn without assuming its phase.
    ring=[math.tau*i/96 for i in range(97)]
    codes=[status(a,mid,bottom+.4*pitch)[0] for a in ring]
    transitions=[(a,b) for a,b,i,j in zip(ring,ring[1:],codes,codes[1:]) if i==1 and j!=1]
    if len(transitions)!=1:raise ValueError('ambiguous terminal face')
    a,b=transitions[0]
    for _ in range(16):
        t=(a+b)/2
        if status(t,mid,bottom+.4*pitch)[0]==1:a=t
        else:b=t
    with (dest/'terminal_solid.csv').open('x',encoding='ascii',newline='') as out:
        w=csv.writer(out)
        w.writerow(['r','a','x','y','z','code','ref'])
        for angle in [a+delta for delta in (-.25,-.15,-.08,-.04,-.02,-.01,-.005,-.002,-.001,
                      .001,.01,.03,.06,.1,.15,.2,.3,.4,.5,.6,.7,.8,1.,1.2,1.4,1.6)]+ring[:-1:2]:
            radii=([lo-.01,lo+.003,lo+.025,lo+.075,lo+.12,lo+.19,lo+.26,mid,lo+.35,
                    lo+.43,lo+.52,hi-.008,hi-.002,hi+.02] if abs(angle-a)<1.5
                   else [lo-.01,lo+.01,mid,hi-.01,hi+.01])
            for dz in [-.15,.004]+[(i+.5)*pitch/32 for i in range(40)]:
                for r in radii:
                    code,pt=status(angle,r,bottom+dz)
                    if code==1:w.writerow([r,angle,*pt,code,reference])
    return a

def audited_end_conditions(zone,grid):
    """Bind the two measured end clearances to geometry, independent of NX file timestamps."""
    import csv
    outer=zone['external']
    expected=(300.,45.,32.) if outer else (85.,95.,30.)
    fingerprint=('3cfd2a29095f31edf87cfaff068408a787737c8c3abc23f59d028cb91e064076'
                 if outer else 'bc34c4cf2379b75402d436727ca5faafd718d3f9863ef6bf3b836b88c5de8bd7')
    with grid.open(encoding='ascii') as file:
        rows=[r[:4] for r in list(csv.reader(file))[1:]]
    return (tuple(zone['center'])==expected and len(rows)==7680
            and hashlib.sha256(json.dumps(rows).encode('ascii')).hexdigest()==fingerprint)

def trial(d,dest,model,*,review_copy=False,aligned_ends=False,relief=False):
    import NXOpen as nx,NXOpen.CAM,NXOpen.UF,NXOpen.Features,NXOpen.Layer
    if not __debug__:raise ValueError('Run the trial without -O')
    import WorkbenchThreadForm as tf, complex_cam as cc
    s=nx.Session.GetSession()
    assert s.IsBatch and s.Parts.Work is None
    src=d/'P4_TEST.prt';rec=obj(d/'review/receipt.json')
    assert sha(src)==rec['sha256'] and sha(d/'stages.json')==rec['native_sha256']
    if relief and not (review_copy and aligned_ends):raise ValueError('relief requires a review-only copy')
    local=mode.cam(dest) if relief else dest/('FORM_REVIEW_ONLY.prt' if review_copy else 'TRIAL.prt')
    with src.open('rb')as inp,local.open('xb')as out:shutil.copyfileobj(inp,out)
    assert sha(local)==rec['sha256']
    form=mode.cutter(dest) if mode.plain(dest) else tf.trial_form(model,relief)
    op_name,tool_name=form.identity
    import csv
    uf=nx.UF.UFSession.GetUFSession()
    design=d/'review/thread_study/THREAD_DESIGN.prt'
    with design.with_name('sources.csv').open(encoding='utf-8-sig') as file:
        proofs={Path(path):key for path,key in list(csv.reader(file))[1:]}
    assert sha(design)==proofs[design] and sha(src)==proofs[src] and sha(d/'stages.json')==proofs[d/'stages.json']
    parasolid=dest/'ref.x_t'
    import WorkbenchThreadRelief as relief_cam
    if relief:
        revised=mode.design(dest)
        with design.open('rb')as f,revised.open('xb')as out:shutil.copyfileobj(f,out)
        if sha(revised)!=proofs[design]:raise ValueError('reference copy failed')
    q,ls=s.Parts.OpenBaseDisplay(str(revised if relief else design));ls.Dispose()
    try:
        b,=[p for p in q.Bodies if p.IsSolidBody]
        stages=obj(d/'stages.json')
        zone=stages['cleanup']['motion']['operations'][stages['operations'][-1]]['helix']
        x,y,_=zone['center']
        mid=(zone['lower_radius_mm']+zone['upper_radius_mm'])/2
        angles,heights=tf.control_grid(zone)
        baseline=dest/('unmodified_grid.csv' if relief else 'control_grid.csv')
        with baseline.open('x',encoding='ascii',newline='') as out:
            writer=csv.writer(out)
            writer.writerow(['theta','z','radius','code','reference'])
            for angle in angles:
                for height in heights:
                    code=int(uf.Modeling.AskPointContainment([x+mid*math.cos(angle),y+mid*math.sin(angle),height],b.Tag))
                    if code not in (1,2,3):raise ValueError('invalid design response')
                    writer.writerow([angle,height,mid,code,proofs[design]])
        if relief:
            if not audited_end_conditions(zone,baseline):raise ValueError('unverified trial geometry')
            if not mode.plain(dest):
                relief_cam.create_design(q,nx,uf,zone,dest)
            elif sha(revised)!=proofs[design]:
                raise ValueError('unrelieved reference changed')
            q.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
            q=None
            q,ls=s.Parts.OpenBaseDisplay(str(revised));ls.Dispose()
            b,=[p for p in q.Bodies if p.IsSolidBody]
            relief_cam.measure(q,uf,b,zone,dest,revised)
            relief_cam.measure_witnesses(d,dest,uf,b,zone)
            relief_cam.exact_probes(d,dest,uf,b,zone)
        elif aligned_ends:
            collect_terminal_design(uf.Modeling,b,zone,proofs[design],dest)
        uf.Ps.ExportData([b.Tag],str(parasolid))
    finally:
        if q is not None:q.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    assert parasolid.is_file()
    part,ls=s.Parts.OpenBaseDisplay(str(local));ls.Dispose()
    def log(*args):
        with (dest/'trace.txt').open('a',encoding='utf8')as f:print(*args,file=f)
    try:
        if not s.IsCamSessionInitialized():s.CreateCamSession()
        cam=part.CAMSetup;g=cam.CAMGroupCollection;oc=cam.CAMOperationCollection
        seq={o.Name:o for o in oc}
        ops=[seq[k]for k in obj(d/'stages.json')['operations']]
        thread=ops[-1]
        def prior_paths(path,items):
            cam.OutputClsf(items,'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
            if not path.stat().st_size:raise ValueError('empty upstream CLS')
            return sha(path)
        before=prior_paths(dest/'prior.cls',ops[:-1])
        root=cam.GetRoot(nx.CAM.CAMSetup.View.MachineTool)
        assert part.PartUnits==nx.BasePart.Units.Millimeters
        assert len(seq)==len(ops) and len(seq)==len(list(oc))
        assert 89 not in cc._reserved_tool_numbers(cam,nx,uf)
        assert len([f for f in obj(d/'stages.json')['cleanup']['motion']['operations'].values() if f.get('helix')])==1
        t=g.CreateTool(root,'mill_contour','MILL_USER_DEFINED',nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,tool_name)
        cam.SetTemplateStatus([t],False,False)
        def read(b):
            a=b.Segments
            return [a.Get(i)for i in range(a.NumberOfSections)],[(k,getattr(b,k).Value)for k in ['TlDiameterBuilder','TlFluteLnBuilder','TlHeightBuilder','TlShankDiaBuilder']if hasattr(b,k)]
        with cc._core._builder(g.CreateMillFormToolBuilder(t)) as b:
            a=b.Segments;log('old',read(b))
            for i in reversed(range(a.NumberOfSections)):a.Delete(i)
            for length,angle,r,sw in form.sections():
                a.CreateWithParameter(length,angle,r,sw)
            for k,v in [('TlDiameterBuilder',form.tip[0]*2),('TlFluteLnBuilder',form.edge[-1][1]),('TlNumFlutesBuilder',4),('TlNumberBuilder',89),('TlAdjRegBuilder',89)]:cc._core._value(b,k,v)
            log('new',read(b));cc._core._commit(b)

        import WorkbenchHolders as hh,xc_tool_assembly as assembly,xc_assembly_binding as ab
        holder=next(x for x in hh.combinations() if x['label']=='BT40-28-L73')
        dims=dict(D=2*form.tip[0],L=form.points[-1][1],R=0.,FL=form.edge[-1][1])
        plan=assembly.prepare_assembly(tool_dimensions_mm=dims,directory=str(hh.SOURCE),
                stickout_mm=32.,holder_offset_mm=0.,**holder['selection'])
        holder_read=ab.apply(part,cam,t,{'builder':'CreateMillFormToolBuilder'},plan,cc)
        assert holder_read['native_verified']
        def check_tool():
            with cc._core._builder(g.CreateMillFormToolBuilder(t)) as builder:
                rows,dimensions=read(builder)
                assert len(rows)==len(form.points)-1
                assert all(math.dist(a,b)<1.e-7 for a,b in zip(rows,form.sections()))
                assert int(builder.TlNumberBuilder.Value)==89 and int(builder.TlAdjRegBuilder.Value)==89
                log('returned',rows,dimensions)
        check_tool()
        import WorkbenchGouge as gg,WorkbenchMaterial as mat,ctypes
        h=obj(d/'stages.json')['cleanup']['motion']['operations'][thread.Name]['helix']
        assert h['hand']=='right' and h['nominal_helix_verified']
        outer=h['external'];x,y,top=h['center']
        depth=h['depth_mm'];pitch=h['passes'][-1]['pitch_mm']
        assert abs(depth-(12. if outer else 15.))<.0001 and abs(pitch-1.25)<.0002
        assert len(h['passes'])==5 and all(abs(t['pitch_mm']-1.25)<.0002 for t in h['passes'])
        assert abs(h['lower_radius_mm']-(3.3235 if outer else 3.4))<.00001
        assert abs(h['upper_radius_mm']-(3.95 if outer else 4.))<.00001
        pitch=1.25
        shift=form.setup(depth,0. if outer else 2*h['lower_radius_mm'],outer)
        body,=[b for b in part.Bodies if len(b.GetFaces())>6]
        fixture,=[b for b in part.Bodies if b.Name=='XC_VIRTUAL_TEST_PLATE']
        parents=[thread.GetParent(getattr(nx.CAM.CAMSetup.View,z)) for z in ('ProgramOrder','MachineMethod','MachineTool','Geometry')]
        parents[2]=t
        check=oc.Create(*parents,'mill_planar','PLANAR_PROFILING',nx.CAM.OperationCollection.UseDefaultName.FalseValue,op_name)
        cam.SetTemplateStatus([check],False,False)
        with cc._core._builder(oc.CreateBuilder(check)) as cfg:

            if relief:
                cfg.FeedsBuilder.SpindleRpmToggle=1
                cc._core._value(cfg.FeedsBuilder,'SpindleRpmBuilder',3000.)
            assert not getattr(cfg,'PartGeometry',None)
            if getattr(cfg,'CheckGeometry',None):cc._core._geometry_binding(cfg,'CheckGeometry',[fixture])
            for k in ('PartStock','WallStock','FloorStock','CheckStock'):
                if getattr(getattr(cfg,'CutParameters',None),k,None):cc._core._length_value(cfg.CutParameters,k,0.,nx.CAM)
            cc._core._commit(cfg)
        assert check.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag==t.Tag
        lines=['TOOL PATH/'+check.Name+',TOOL,'+t.Name,'TLDATA/MILL,%.4f,0.0000,50.0000,0.0000,0.0000'%(2*form.tip[0]),'MSYS/0.0000,0.0000,0.0000,1.0000000,0.0000000,0.0000000,0.0000000,1.0000000,0.0000000','PAINT/PATH','LOAD/TOOL,89,ADJUST,89']
        def point(phi,r,z):
            lines.append('GOTO/%.6f,%.6f,%.6f,0.,0.,1.'%(x+r*math.cos(phi),y+r*math.sin(phi),z))
        sense=-1 if outer else 1
        # Experimental flank offsets for this DXF and these two nominal profiles only.
        # Keeping a lead-out avoids crossing the end of the modeled groove.
        # It does not establish full thread length or actual fit.
        gap=(.148 if outer else .124)
        # The optional comparison aligns flank endpoints in angle, not Z.
        # The tool nose can extend below the thread. Restrict this comparison
        # to the two measured reference solids, never arbitrary parts.
        if aligned_ends:
            if not audited_end_conditions(h,baseline):
                raise ValueError('terminal clearance not evaluated for this design')
            radius=(h['upper_radius_mm']+.08 if outer else h['lower_radius_mm']-.08)
            for i in range(72):
                phi=i*math.tau/72
                for z0 in (top-depth-.4,top-depth-.1,top-depth+.3):
                    xyz=[x+radius*math.cos(phi),y+radius*math.sin(phi),z0]
                    if uf.Modeling.AskPointContainment(xyz,body.Tag)!=2:
                        raise ValueError('obstruction below thread')
            gap=.14735 if outer else .1228
        protected=[]
        if aligned_ends and outer and not relief:
            with (dest/'terminal_solid.csv').open(encoding='ascii')as stream:
                for row in csv.DictReader(stream):
                    if row['ref']!=proofs[design] or row['code']!='1':
                        raise ValueError('unverified terminal face')
                    protected.append((float(row['x'])-x,float(row['y'])-y,float(row['z'])))
            if not protected:raise ValueError('missing solid controls')
        if relief:
            margin=.30
            lines.append('SPINDL/RPM,3000,CLW')
            relief_cam.emit(lines,h,dest,shift,point)
        else:
            for q,delta in [(q,0.) for q in h['passes']]+[(h['passes'][-1],dz) for dz in [sign*(.1498 if aligned_ends and outer and sign<0 else gap)*i/3 for i in range(1,4) for sign in (-1,1)]]:
                center=q['limit_mm']-sense*form.tip[0]+(.001 if outer and aligned_ends else 0.)
                # Keep the axial reference at the tip, phase locked at the upper datum.
                margin=.765 if outer else .8125
                if aligned_ends:margin=(.59 if outer else .715)-delta
                # Continue the helical cutting edge across the upper face before radial travel.
                lead=.25 if aligned_ends else 0.
                z=(top+lead if outer else top-depth+margin)-shift
                approach=8.75 if outer else 0.
                angle=math.pi+math.tau*(delta+(lead if outer else margin))/pitch
                lines.append('RAPID');point(angle,approach,top+11)
                lines.append('FEDRAT/MMPM,150.0000');point(angle,approach,z)
                count=(224 if outer else 160) if aligned_ends else (160 if outer else 120)
                n=math.ceil(count*(depth+lead-margin)/pitch)
                shifts=[0.]*(n+1)
                if protected:
                    advance=sense*(depth+lead-margin)/n
                    shifts=tf.external_clearance(protected,center,angle,z+shift,math.tau*advance/pitch,advance,n)
                    log('external radial protection mm',max(shifts),'moves',sum(s>0 for s in shifts))
                point(angle,center+shifts[0],z)
                lines.append('FEDRAT/MMPM,600.0000')
                for i in range(1,n+1):
                    dz=sense*(depth+lead-margin)*i/n
                    phi=angle+math.tau*dz/pitch
                    point(phi,center+shifts[i],z+dz)
                point(phi,approach,z+dz);lines.append('RAPID');point(phi,approach,top+11)
        lines.extend(['PAINT/TOOL,NOMORE','END-OF-PATH'])
        b=dest/'form.cls';b.write_text('\n'.join(lines)+'\n','ascii')
        load=ctypes.CDLL('libufun_cam.dll').UF_CLSF_import
        load.argtypes=(ctypes.c_uint,ctypes.c_char_p)
        load.restype=ctypes.c_int
        rc=load(part.Tag,str(b).encode('mbcs'))
        assert not rc and check.AskPathExists()
        assert check.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag==t.Tag
        assert check.GetParent(nx.CAM.CAMSetup.View.Geometry).Tag==parents[-1].Tag
        mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'replace old envelope on disposable clone')
        s.UpdateManager.AddToDeleteList(thread)
        errors=s.UpdateManager.DoUpdate(mark)
        assert errors==0
        log('status',check.GetStatus(),check.AskPathExists(),check.GetParent(nx.CAM.CAMSetup.View.MachineTool).Name)
        assert not rc and check.AskPathExists() and check.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag==t.Tag
        cam.OutputClsf([check],'CLSF_STANDARD',str(dest/'return.cls'),nx.CAM.CAMSetup.OutputUnits.Metric)
        assert check.GetToolpathCuttingLength()>0
        planned=tf.linear_motion(b.read_text('ascii'),form)
        returned=tf.linear_motion((dest/'return.cls').read_text('ascii'),form)
        # NX drops identical consecutive rapid positions at clearance in the pilot.
        # Keep every feed move and every change of position or mode.
        planned=[q for i,q in enumerate(planned) if i==0 or q[3] or q!=planned[i-1]]
        assert len(returned)==len(planned)
        assert all(math.dist(a[:3],p[:3])<.0001 and a[3]==p[3] for a,p in zip(returned,planned))
        class FormCheck:
            def GougeCheck(self,items,holder,parametric,user_stock,stock):
                with cc._core._builder(oc.CreateBuilder(check)) as b:
                    assert type(b).__name__=='PlanarMillingBuilder' and holder and parametric and stock==0.
                    assert len(items)==1 and items[0].Tag==check.Tag
                    cam.GougeCheck(items,holder,parametric,user_stock,stock)
        def remove_material(ordered,stage='ipw'):
            import copy
            previous=copy.deepcopy(mat.PROFILE)
            try:
                mat.PROFILE['ipw'].update(max_polygons=8000000,needle_count=5200 if outer else 4000,chordal_tolerance_mm=.0004 if outer else .0008,model_refinement=False)
                mat.PROFILE['resource_budget']['maximum_accounted_bytes']=1450000000
                if relief:
                    from WorkbenchThreadRaw import settings
                    mat.PROFILE['ipw'].update(settings(outer,stage=='ipw',mode.plain(dest)))
                m=mat.run(part,cam,ordered,nx,s,dest/stage)
            finally:mat.PROFILE.update(previous)
            assert m['status']=='MESH_GENERATED' and m['preferences']['restored'] and m['checkpoint_removed']
            assert [e['name'] for e in m['operations']]==[op.Name for op in ordered]
            assert all(e['status']=='GENERATED' for e in m['operations'])
        if not relief:remove_material(ops[:-1]+[check])
        # Inspect the tooth against an independent detailed design in a separate verification group.
        imported=uf.Ps.ImportData(str(parasolid))
        log('imported',str(imported)[:100])
        detailed,=[x for x in part.Bodies if x.Tag in imported]
        design_faces=len(detailed.GetFaces())
        assert design_faces>len(body.GetFaces())
        mcs=parents[-1].GetParent()
        wp=g.CreateGeometry(mcs,'mill_planar','WORKPIECE',nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,'CHECK_DESIGN')
        cam.SetTemplateStatus([wp],False,False)
        if relief:
            with cc._core._builder(g.CreateMillGeomBuilder(parents[-1])) as master:
                geom=master.BlankGeometry
                blank_type=geom.BlankDefinitionType
                offsets={k:getattr(geom,k) for k in dir(geom) if k.startswith('AutoBlockOffset')}
                source_blank=cc._core._tags(geom)
                log('blank',blank_type,offsets,source_blank)
        with cc._core._builder(g.CreateMillGeomBuilder(wp)) as b:
            cc._core._geometry_binding(b,'PartGeometry',[detailed])
            if relief:
                b.BlankGeometry.BlankDefinitionType=blank_type
                if blank_type==nx.CAM.GeometryGroup.BlankDefinitionTypes.AutoBlock:
                    assert len(offsets)==6
                    for k,v in offsets.items():setattr(b.BlankGeometry,k,v)
                else:
                    assert blank_type==nx.CAM.GeometryGroup.BlankDefinitionTypes.FromGeometry
                    geom=[x for x in part.Bodies if x.Tag in source_blank]
                    assert len(geom)==1
                    cc._core._geometry_binding(b,'BlankGeometry',geom)
            cc._core._geometry_binding(b,'CheckGeometry',[fixture])
            cc._core._commit(b)
        with cc._core._builder(g.CreateMillGeomBuilder(wp)) as b:
            assert cc._core._tags(b.PartGeometry)==[detailed.Tag] and cc._core._tags(b.CheckGeometry)==[fixture.Tag]
        cam.MoveObjects(nx.CAM.CAMSetup.View.Geometry,[check],wp,nx.CAM.CAMSetup.Paste.Inside)
        assert check.AskPathExists() and check.GetToolpathCuttingLength()>0
        check_tool()
        cam.OutputClsf([check],'CLSF_STANDARD',str(dest/'controlled.cls'),nx.CAM.CAMSetup.OutputUnits.Metric)
        assert sha(dest/'controlled.cls')==sha(dest/'return.cls')
        assert check.GetParent(nx.CAM.CAMSetup.View.Geometry).Tag==wp.Tag
        assert check.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag==t.Tag
        rr=gg.check(FormCheck(),check,nx,holder=True,user_stock=True,stock=0.)
        log('diagnostic',rr.get('gouges'),rr.get('holder_collisions'),str(rr['diagnostics']['codes'])[:190])
        (dest/'native_check.json').write_text(json.dumps(rr,ensure_ascii=False),'utf8')
        cam.OutputClsf([check],'CLSF_STANDARD',str(dest/'checked.cls'),nx.CAM.CAMSetup.OutputUnits.Metric)
        assert sha(dest/'checked.cls')==sha(dest/'controlled.cls')
        log('XC virtual flat .16' if relief else 'catalog' if model is None else 'DXF',form.source_sha256,'tip offset',shift,'aligned lead',aligned_ends,'final pass margin',margin,'mm')
        if review_copy:
            if not clean_check(rr):
                raise ValueError('refusing to save an unchecked replacement')
            if relief:
                relief_cam.join_workpiece(nx,cam,part,ops[:-1],check,parents[-1],detailed,fixture,dest)
                shared_name=parents[-1].Name
            assert Path(part.FullPath).resolve()==local.resolve() and local.resolve()!=src.resolve()
            for owner in (part,check,t):
                owner.SetUserAttribute('XC_REVIEW_ONLY',-1,('VIRTUAL TOOL - NO RELIEF - NOT FOR NC' if mode.plain(dest) else 'VIRTUAL TOOL - RELIEF TRIAL ONLY - NOT FOR NC') if relief else 'EXPERIMENT - NOT FOR NC - UNVERIFIED THREAD ENDS',nx.Update.Option.Now)
            saved=part.Save(nx.BasePart.SaveComponents.FalseValue,nx.BasePart.CloseAfterSave.FalseValue)
            try:
                if saved.NumberUnsavedParts:raise ValueError('trial CAM save failed')
            finally:saved.Dispose()
    finally:
        part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    if review_copy:
        part,ls=s.Parts.OpenBaseDisplay(str(local));ls.Dispose()
        try:
            cam=part.CAMSetup
            g=cam.CAMGroupCollection
            oc=cam.CAMOperationCollection
            names=[op.Name for op in cam.CAMOperationCollection]
            assert len(names)==len(stages['operations']) and set(names)==set(stages['operations'][:-1]+[op_name])
            check,=[op for op in cam.CAMOperationCollection if op.Name==op_name]
            saved_ops={o.Name:o for o in oc}
            upstream=[saved_ops[k] for k in stages['operations'][:-1]]
            after=prior_paths(dest/'prior_reopened.cls',upstream)
            if relief:
                if relief_cam.command_blocks(dest/'prior_reopened.cls')!=relief_cam.command_blocks(dest/'prior.cls'):
                    raise ValueError('prior operations changed in trial')
            elif after!=before:
                raise ValueError('other operations changed on reopen')
            t=check.GetParent(nx.CAM.CAMSetup.View.MachineTool)
            assert t.Name==tool_name and check.GetParent(nx.CAM.CAMSetup.View.Geometry).Name==(shared_name if relief else 'CHECK_DESIGN')
            assert check.AskPathExists() and check.GetToolpathCuttingLength()>0
            check_tool()
            cam.OutputClsf([check],'CLSF_STANDARD',str(dest/'reopened.cls'),nx.CAM.CAMSetup.OutputUnits.Metric)
            assert sha(dest/'reopened.cls')==sha(dest/'checked.cls')
            wp=check.GetParent(nx.CAM.CAMSetup.View.Geometry)
            fixture,=[b for b in part.Bodies if b.Name=='XC_VIRTUAL_TEST_PLATE']
            with cc._core._builder(g.CreateMillGeomBuilder(wp)) as builder:
                assert cc._core._tags(builder.CheckGeometry)==[fixture.Tag]
                if relief:
                    geo=builder.BlankGeometry
                    assert geo.BlankDefinitionType==blank_type
                    if blank_type==nx.CAM.GeometryGroup.BlankDefinitionTypes.AutoBlock:
                        assert all(abs(getattr(geo,k)-v)<1.e-6 for k,v in offsets.items())
                    else:assert cc._core._tags(geo)==source_blank
                ref,=cc._core._tags(builder.PartGeometry)
                detailed,=[b for b in part.Bodies if b.Tag==ref and b.IsSolidBody]
                assert len(detailed.GetFaces())==design_faces
            again=gg.check(FormCheck(),check,nx,holder=True,user_stock=True,stock=0.)
            (dest/'reopened_check.json').write_text(json.dumps(again,ensure_ascii=False),'utf8')
            if not clean_check(again):
                raise ValueError('reopened thread check failed')
            if relief:
                assert all(z.GetParent(nx.CAM.CAMSetup.View.Geometry).Tag==wp.Tag for z in upstream)
                group=check.GetParent(nx.CAM.CAMSetup.View.ProgramOrder)
                assert [z.Tag for z in group.GetMembers()]==[z.Tag for z in upstream+[check]]
                cam.OutputClsf(upstream+[check],'CLSF_ADVANCED',str(dest/'assembly.cls'),nx.CAM.CAMSetup.OutputUnits.Metric)
                remove_material(upstream+[check])
                prior_paths(dest/'prior_after_ipw.cls',upstream)
                # A separate, cache-cleared native uniform replay of the same saved assembly.
                remove_material(upstream+[check],'ipw_uniform')
                prior_paths(dest/'uniform_after.cls',upstream+[check])
                if relief_cam.command_blocks(dest/'uniform_after.cls')!=(
                        relief_cam.command_blocks(dest/'prior_reopened.cls')+relief_cam.command_blocks(dest/'reopened.cls')):
                    raise ValueError('commands changed in uniform material replay')
                if sha(dest/'prior_after_ipw.cls')!=after:raise ValueError('upstream paths changed during IPW')
            cam.OutputClsf([check],'CLSF_STANDARD',str(dest/'rechecked.cls'),nx.CAM.CAMSetup.OutputUnits.Metric)
            assert sha(dest/'rechecked.cls')==sha(dest/'reopened.cls')
        finally:
            part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        (dest/'review_copy.sha256').write_text(sha(local)+'  '+local.name+'\n'+sha(dest/'reopened.cls')+'  reopened.cls\n','ascii')
    assert sha(src)==rec['sha256'] and sha(design)==proofs[design] and sha(d/'stages.json')==rec['native_sha256']

def clean_check(g):
    return (g.get('completed') is True and g.get('native_status') in ('1','Checked')
            and g.get('gouges')==g.get('holder_collisions')==0
            and g['diagnostics']['execution_observed'] and not g['diagnostics']['codes']
            and g['check_scope']['holder_requested'])

def compare(d,dest,model):
    """Audit every original witness using both native IPW and swept tool geometry."""
    import csv,numpy as np
    import WorkbenchThreadForm as tf,WorkbenchP4Probe as probe
    if not __debug__:raise ValueError('run without -O')
    form=mode.cutter(dest) if mode.plain(dest) else tf.trial_form(model,mode.design(dest).is_file())
    motion=np.asarray(tf.linear_motion((dest/'controlled.cls').read_text('ascii'),form))
    assert sha(dest/'controlled.cls')==sha(dest/'return.cls')==sha(dest/'checked.cls')
    g=obj(dest/'native_check.json')
    clean=clean_check(g)
    old=d/'review/sampling/uniform_after'
    sample=d/'samples.json'
    assert sha(sample)==sha(old.parent/'samples.json')
    prior=obj(old/'comparison.json')
    mesh=dest/'ipw/final_ipw.json'
    info=obj(mesh.with_name('material.json'))
    assert sha(mesh)==info['mesh']['file_sha256']
    scan=probe.inspect(mesh,sample,prior['offset_mm'])
    fine=probe.inspect(mesh,sample,obj(old/'fine.json')['offset_mm'])
    for name,record in [('comparison',scan),('fine',fine)]:
        mesh.with_name(name+'.json').write_text(json.dumps(record),'utf8')
    def lost(q):
        return {(face,i) for face,t in q['faces'].items() for i in t['missing']}
    study=d/'review/thread_study'
    with (study/'sources.csv').open(encoding='utf-8-sig')as file:
        proofs={Path(path):digest for path,digest in list(csv.reader(file))[1:]}
    for path in (study/'points.csv',study/'THREAD_DESIGN.prt',d/'P4_TEST.prt',old/'comparison.json',
                 d/'stages.json',old.parent/'samples.json'):
        assert sha(path)==proofs[path]
    points=dest/'relief_points.csv' if mode.design(dest).exists() else study/'points.csv'
    with points.open(encoding='utf-8-sig')as file:
        rows=list(csv.DictReader(file))
    def key(row):return row['面号'],int(row['测点序号'])
    assert len(rows)==len(lost(prior))==prior['missing'] and set(map(key,rows))==lost(prior)
    actual=lost(scan)
    material=groove=other=conflict=fast=ipw=0
    with (dest/'witness.csv').open('w',encoding='utf-8-sig',newline='')as f:
        w=csv.writer(f)
        w.writerow(['面号','序号','X','Y','Z','详细设计','进给接触','快速接触','IPW无材料','扫掠一致','IPW一致'])
        for row in rows:
            xyz=[float(row[x]) for x in ('X','Y','Z')]
            cut,rapid=tf.swept_at(form,motion,xyz)
            label=row['详细实体对比']
            known=label in ('参考牙槽内','参考实体内')
            expected=label=='参考牙槽内'
            groove+=expected
            material+=label=='参考实体内'
            other+=not known
            conflict+=known and cut!=expected
            fast+=rapid
            ipw+=known and (key(row) in actual)!=expected
            w.writerow([*key(row),*xyz,label,cut,rapid,key(row)in actual,known and cut==expected,known and (key(row)in actual)==expected])
    summary=('M8 单牙刀独立试验，仅作诊断，原刀路及验收不变。NX 检查%s，过切 %s，刀柄碰撞 %s。'
        '原疑点 %d，设计保留 %d，牙槽 %d，待核 %d。扫掠不符 %d，快速接触 %d，IPW 不符 %d，'
        '新增缺料 %d，网格异常边 %d。需另核完整牙深、刀具实物与装夹。'%(
        '已完成且无警告' if clean else '待复核',g.get('gouges','未知'),g.get('holder_collisions','未知'),len(rows),
        material,groove,other,conflict,fast,ipw,len(actual-lost(prior)),scan['boundary_or_nonmanifold_edges']))
    if mode.design(dest).is_file():
        summary=('原有 %d 个疑点按带槽设计复核，扫掠不符 %d，快速接触 %d，NX 回放不符 %d。'
                 '相对原符号圆柱另有 %d 个空位，按新实体双侧重新核对。'%(len(rows),conflict,fast,ipw,len(actual-lost(prior))))
    if mode.plain(dest):summary=summary.replace('按带槽设计','按无槽原件')
    (dest/'summary.txt').write_text(summary,'utf8')
    return summary

def analyze(d,dest,model):
    summary=compare(d,dest,model)
    if (dest/'review_copy.sha256').is_file():
        check=obj(dest/'reopened_check.json')
        original=sha(dest/'prior.cls')
        if mode.design(dest).is_file():
            from WorkbenchThreadRelief import command_blocks
            if command_blocks(dest/'prior_reopened.cls')!=command_blocks(dest/'prior.cls'):
                raise ValueError('prior operation words changed')
            original=sha(dest/'prior_joined.cls')
        if not (sha(dest/'rechecked.cls')==sha(dest/'checked.cls')==sha(dest/'reopened.cls')
                and sha(dest/'prior_reopened.cls')==original and clean_check(check)):
            raise ValueError('reopened CAM verification failed')
        summary+=' 重开后铣牙过切与刀柄碰撞均为 0，前序加工指令与铣牙刀位一致。'
    out=None
    try:
        import WorkbenchThreadMesh as mesh
        out=mesh.reconstruct(d,dest,model,256,.010)
        mesh.verify(d,dest,out)
        summary+=' 独立重建对照见 '+str(out/'summary.txt')+'，不替代 NX 原始网格。'
    except Exception:
        (dest/'mesh_error.txt').write_text(traceback.format_exc(),'utf8')
        summary+=' 独立重建未完成，原始检查保留。'
    try:
        import WorkbenchThreadMesh as mesh
        section=mesh.section_check(d,dest,model)
        if not mode.design(dest).exists():summary+=section
    except Exception:
        (dest/'section_error.txt').write_text(traceback.format_exc(),'utf8')
        summary+=' 附加截面未完成，不能判断完整牙长。'
    if mode.design(dest).is_file():
        import WorkbenchThreadRelief as relief
        if out is None:raise ValueError('missing independent mesh')
        summary=relief.summarize(d,dest,out)+' 原始符号牙疑点对照 · '+summary
    (dest/'analysis.txt').write_text(summary,'utf8')
    return summary

def optional_study(folder):
    """Verify the catalog tool in an isolated review copy. Never promote a partial result."""
    model=None
    study=folder/'review/thread_study'
    if not (study/'sources.csv').is_file():return ''
    dest=study/'form'
    try:
        dest.mkdir()
        opt=study/('plain.opt-in' if mode.plain(dest) else 'relief.opt-in')
        if mode.plain(dest) and ((study/'relief.opt-in').exists() or not mode.confirmed(folder)):
            raise ValueError('conflicting thread trials')
        relief=opt.is_file()
        if relief:
            req=obj(folder/'request.json')
            if req.get('profile')!='whole_v1' or sha(Path(req['source']))!=opt.read_text('ascii') or req['sha256']!=opt.read_text('ascii'):
                raise ValueError('relief trial source changed')
        trial(folder,dest,model,review_copy=True,aligned_ends=True,relief=relief)
        from WorkbenchPaths import PYTHON as exe
        env=os.environ.copy()
        for key in ('PYTHONHOME','PYTHONPATH'):env.pop(key,None)
        with (dest/'inspect.log').open('xb') as f:
            subprocess.run([str(exe),'-X','utf8',str(Path(__file__).resolve()),str(folder),str(dest),str(model) if model else 'catalog'],
                cwd=dest,env=env,check=True,stdout=f,stderr=subprocess.STDOUT,creationflags=0x08000000)
        note=(dest/'analysis.txt').read_text('utf8')
        if relief:
            import WorkbenchReliefCheck
            note=WorkbenchReliefCheck.finish(folder)+' '+note
        return note
    except Exception:
        (study/'form_error.txt').write_text(traceback.format_exc(),'utf8')
        return '单牙刀试验未完成或超出已核对的两种 M8 端部几何。保留原始报警，详情见 thread_study/form_error.txt。'

if __name__=='__main__':
    d,dest,model=[Path(arg).resolve()for arg in sys.argv[1:]]
    if dest!=(d/'review/thread_study/form').resolve():raise ValueError('unexpected analysis folder')
    from WorkbenchPaths import XC
    sys.path.insert(0,str(XC))
    if sys.argv[3]=='catalog':model=None
    analyze(d,dest,model)
