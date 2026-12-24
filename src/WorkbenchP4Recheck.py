"""Independent native full-part check of exported NX CLSF. Never replace source operations or diagnostics."""
from pathlib import Path
import ctypes, hashlib, math, re, traceback

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def canonical(text):
    """Only display colours, comments, and the transient operation name are non-motion."""
    data=[]
    for line in text.splitlines():
        if line.startswith(('PAINT/','$$')) or not line:continue
        if line.startswith('TOOL PATH/'):
            line='TOOL PATH/*,TOOL,'+line.split(',TOOL,')[1]
        data.append(line)
    if len([s for s in data if s.startswith('TOOL PATH/')])!=1 or data[-1]!='END-OF-PATH':
        raise ValueError('single complete CLSF required')
    return data

def cycle_motion(text,segment):
    """Only one co-axial drill, bore or countersink per block, GOTO and depth in the active MSYS."""
    if segment and segment.get('explicit_nx_drill'):
        from WorkbenchNativeDrill import linear_check
        return text,linear_check(text,segment)
    if 'CYCLE/' not in text:return text,None
    lines=text.splitlines()
    start,end=[i for i,s in enumerate(lines) if s.startswith('CYCLE/')]
    if lines[end]!='CYCLE/OFF':raise ValueError('unsupported cycle sequence')
    first,entry,last=[i for i,s in enumerate(lines) if s.startswith('GOTO/')]
    if not first<start<entry<end<last or not all(s.startswith(('GOTO/','PAINT/')) for s in lines[start+1:end]):
        raise ValueError('not a single drilling cycle')
    p,q,r=[list(map(float,lines[i][5:].split(','))) for i in (first,entry,last)]
    if (len(p)!=6 or p[3:]!=[0.,0.,1.] or len(q)!=3 or p[:2]!=q[:2] or p[:3]!=r
            or not all(math.isfinite(x) for x in p+q+r) or p[2]<=q[2]):
        raise ValueError('off-axis or incomplete cycle')
    values=lines[start][6:].split(',')
    num=r'(-?\d+(?:\.\d+)?)'
    standard=re.fullmatch(r'(DRILL|BORE),(?:DWELL,)?CLEAR,'+num+',FEDTO,'+num+',RTRCTO,AUTO,MMPM,'+num,','.join(values))
    countersink=re.fullmatch(r'DRILL,CSINK,CSKDIA,'+num+',TLANGL,'+num+',DWELL,CLEAR,'+num+',RTRCTO,AUTO,MMPM,'+num,','.join(values))
    deep=re.fullmatch(r'DRILL,DEEP,STEP,'+num+',CLEAR,'+num+',FEDTO,'+num+',RTRCTO,AUTO,MMPM,'+num,','.join(values))
    auto_deep=re.fullmatch(r'DRILL,DEEP,CLEAR,'+num+',FEDTO,'+num+',RTRCTO,AUTO,MMPM,'+num,','.join(values))
    if deep or auto_deep:
        if deep:step,clear,feedto,rate=map(float,deep.groups())
        else:
            step=0.
            clear,feedto,rate=map(float,auto_deep.groups())
        # DEEP has the same swept solid as a co-axial plunge and return. Check
        # the source's actual step, limit and register first. This does not
        # model controller timing or claim verification of a machine cycle.
        expected=segment.get('peck_mm') if segment else None
        mode_ok=(deep and expected and step>0 and abs(step-expected)<.000051 or
                 auto_deep and expected==0. and segment.get('inherited_deep') is True)
        if not (mode_ok and segment.get('axis')==[0.,0.,1.] and
                all(math.isfinite(z) for z in (step,clear,feedto,rate)) and
                abs(rate-segment['feed_mm_min'])<.000051 and
                len(segment['center'])==3 and all(math.isfinite(x)for x in segment['center'])):
            raise ValueError('deep drill peck, feed or access not verified')
    elif segment and 'peck_mm' in segment:raise ValueError('expected a deep drill cycle')
    elif standard:
        clear,feedto,rate=map(float,standard.groups()[1:])
    elif countersink:
        dia,angle,clear,rate=map(float,countersink.groups())
        if not 0<angle<180 or abs(dia-segment['countersink_diameter'])>.0001 or abs(angle-segment['angle'])>.0001:
            raise ValueError('countersink mismatch')
        feedto=-dia/2/math.tan(math.radians(angle/2))
    else:raise ValueError('unsupported cycle')
    if not (0<clear<=p[2]-q[2]+1.e-6 and feedto<0 and rate>0 and abs(feedto+segment['depth'])<.00015):
        raise ValueError('unverified depth or approach')
    ms,=[list(map(float,s[5:].split(','))) for s in lines if s.startswith('MSYS/')]
    if (deep or auto_deep) and (len(ms)!=9 or not all(math.isfinite(x) for x in ms) or
                 abs(math.hypot(*ms[3:6])-1.)>2.e-6 or abs(math.hypot(*ms[6:])-1.)>2.e-6 or
                 abs(sum(a*b for a,b in zip(ms[3:6],ms[6:])))>2.e-6):
        raise ValueError('invalid drill frame')
    origin,u,v=ms[:3],ms[3:6],ms[6:9]
    w=[u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3] for i in range(3)]
    axis=[u[2],v[2],w[2]]
    center=[o+sum(a*b for a,b in zip(row,q)) for o,row in zip(origin,(u,v,w))]
    if len(ms)!=9 or not all(math.isfinite(x)for x in ms) or math.dist(axis,segment['axis'])>.000001 or math.dist(center,segment['center'])>.0002:
        raise ValueError('cycle frame mismatch')
    def point(d):return 'GOTO/%.4f,%.4f,%.4f'%(q[0],q[1],q[2]+d)
    approach=point(clear)
    expanded=['RAPID',approach,'FEDRAT/MMPM,%.4f'%rate,point(feedto),'RAPID',approach]
    details=dict(source=lines[start],entry=q,axis=axis,feedto=feedto,clear=clear,rate=rate)
    if deep or auto_deep:details.update(peck_mm=step if deep else None,scope='coaxial_swept_volume_only',machine_cycle_verified=False)
    return '\n'.join(lines[:start]+expanded+lines[end+1:])+'\n',details

def backing_box(bounds,axis):
    """Same 10 mm backing plate and 6 mm lift as the nominal +Z setup."""
    if (len(bounds)!=6 or len(axis)!=3 or not all(map(math.isfinite,[*bounds,*axis]))
            or any(bounds[i]>=bounds[i+3] for i in range(3))):
        raise ValueError('invalid part bounds or direction')
    dim=max(range(3),key=lambda i:abs(axis[i]))
    if abs(abs(axis[dim])-1)>1.e-7 or any(abs(axis[i])>1.e-7 for i in range(3) if i!=dim):
        raise ValueError('no verified backing plate for an oblique approach')
    lo=[b-10. for b in bounds[:3]]
    size=[bounds[i+3]-bounds[i]+20. for i in range(3)]
    lo[dim]=bounds[dim]-16. if axis[dim]>0 else bounds[dim+3]+6.
    size[dim]=10.
    return lo,size

def oriented_box(bounds,axis):
    """Enclose the AABB in the setup frame, separated by 6 mm at its low end."""
    import WorkbenchP4 as p4
    if (len(bounds)!=6 or len(axis)!=3 or not all(map(math.isfinite,[*axis,*bounds]))
            or abs(math.hypot(*axis)-1.)>1.e-7 or any(a>=b for a,b in zip(bounds,bounds[3:]))):
        raise ValueError('invalid setup frame')
    basis=(*p4.axes(axis),axis)
    lo=[sum(x*bounds[i+(3 if x<0 else 0)] for i,x in enumerate(d)) for d in basis]
    size=[20.+sum(abs(x)*(bounds[i+3]-bounds[i]) for i,x in enumerate(d)) for d in basis[:2]]+[10.]
    origin=[sum((a-margin)*d[i] for a,margin,d in zip(lo,(10.,10.,16.),basis)) for i in range(3)]
    return basis,origin,size


def direction_guard(part,nx,body,axis):
    import NXOpen.Features,NXOpen.UF
    box=nx.UF.UFSession.GetUFSession().ModlGeneral.AskBoundingBox
    bounds=list(box(body.Tag))
    basis,lo,size=oriented_box(bounds,axis)
    aligned=any(abs(d)==1. and sum(abs(x) for x in axis)==1. for d in axis)
    if aligned:lo,size=backing_box(bounds,axis)
    builder=part.Features.CreateBlockFeatureBuilder(nx.Features.Feature.Null)
    try:
        builder.Type=nx.Features.BlockFeatureBuilder.Types.OriginAndEdgeLengths
        if not aligned:builder.SetOrientation(nx.Vector3d(*basis[0]),nx.Vector3d(*basis[1]))
        builder.SetOriginAndLengths(nx.Point3d(*lo),*[str(x) for x in size])
        builder.SetBooleanOperationAndTarget(nx.Features.Feature.BooleanType.Create,nx.Body.Null)
        feature=builder.CommitFeature()
        plate,=feature.GetBodies()
        plate.SetName('XC_TEMP_DIRECTION_CHECK')
        plate.Blank()
        if not aligned:
            import itertools
            vertices=[(v.X,v.Y,v.Z) for edge in plate.GetEdges() for v in edge.GetVertices()]
            for end in itertools.product(*[(0.,v) for v in size]):
                point=[lo[i]+sum(x*d[i] for x,d in zip(end,basis))for i in range(3)]
                if not plate.IsSolidBody or min(math.dist(v,point) for v in vertices)>.001:
                    raise ValueError('oblique plate orientation or size changed')
            return plate
        actual=list(box(plate.Tag))
        expected=lo+[a+b for a,b in zip(lo,size)]
        if not plate.IsSolidBody or math.dist(expected,actual)>.001:
            raise ValueError('directional backing plate readback failed')
        return plate
    finally:builder.Destroy()

def check_import(part,nx,op,body,fixtures,folder,segment=None,*,form_tool=False):
    """Use a transient 3D verification operation in the same setup, with original tool and parents."""
    import complex_cam as cc,WorkbenchGouge as gg
    setup=part.CAMSetup
    oc=setup.CAMOperationCollection
    s=nx.Session.GetSession()
    from WorkbenchCurrent import allowed
    if not allowed(nx,part,folder) or part.Tag!=s.Parts.Work.Tag:raise ValueError('batch work part required')
    def parents(obj):return [obj.GetParent(getattr(nx.CAM.CAMSetup.View,z)) for z in ('ProgramOrder','MachineMethod','MachineTool','Geometry')]
    original=parents(op)
    out=dict(source=op.Name,parents=[p.Name for p in original],passed=False,production_release=False)
    folder=Path(folder)
    folder.mkdir(exist_ok=True,parents=True)
    a,b,c=[folder/(op.Name+'_'+t+'.cls') for t in ('source','verification','returned')]
    if any(p.exists()for p in (a,b,c)):raise ValueError('refuse to overwrite existing 3D evidence')
    def export(item,path):
        setup.OutputClsf([item],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
        return path.read_text('gb18030')
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'Verify exported NX path in 3D')
    try:
        source=export(op,a)
        out['source_sha256']=sha(a)
        if not source.startswith('TOOL PATH/'+op.Name+',TOOL,'):raise ValueError('CLSF source mismatch')
        text,info=cycle_motion(source,segment)
        out['cycle']=info
        if fixtures is None:
            if not info or tuple(info['axis'])!=tuple(segment['axis']):
                raise ValueError('drilling direction not verified')
            fixtures=[direction_guard(part,nx,body,info['axis'])]
        if form_tool:
            # CAVITY_MILL silently drops a MILL_USER_DEFINED parent on import.
            from WorkbenchThreadPlain import cutter
            expected_op,expected_tool=cutter(Path(folder).parent).identity
            if (op.Name!=expected_op or original[2].Name!=expected_tool or len(fixtures)!=1 or segment):
                raise ValueError('unexpected profile tool')
            template=('mill_planar','PLANAR_PROFILING')
        else:
            template=('mill_contour','CAVITY_MILL')
        check=oc.Create(*original,*template,nx.CAM.OperationCollection.UseDefaultName.FalseValue,'QC_'+op.Name)
        setup.SetTemplateStatus([check],False,False)
        with cc._core._builder(oc.CreateBuilder(check)) as cfg:
            if form_tool:
                if type(cfg).__name__!='PlanarMillingBuilder' or getattr(cfg,'PartGeometry',None):
                    raise ValueError('profile geometry must be inherited')
                cfg.FeedsBuilder.SpindleRpmToggle=1
                cc._core._value(cfg.FeedsBuilder,'SpindleRpmBuilder',3000.)
            else:
                cc._core._geometry_binding(cfg,'PartGeometry',[body])
            if fixtures and (not form_tool or getattr(cfg,'CheckGeometry',None)):
                # A new operation can inherit the parent's entire check set.
                # Reuse only an exact match. Recheck all tags after CLSF import.
                cc._core._geometry_binding(cfg,'CheckGeometry',fixtures)
            if not form_tool and getattr(cfg,'CutParameters',None) is None:
                raise ValueError('missing verification allowances')
            for k in ('PartStock','FloorStock','WallStock','CheckStock'):
                if getattr(getattr(cfg,'CutParameters',None),k,None):cc._core._length_value(cfg.CutParameters,k,0.,nx.CAM)
            cc._core._commit(cfg)
        text=text.replace('TOOL PATH/'+op.Name+',','TOOL PATH/'+check.Name+',',1)
        b.write_bytes(text.replace('\n','\r\n').encode('gb18030'))
        out['verification_sha256']=sha(b)
        load=ctypes.CDLL('libufun_cam.dll').UF_CLSF_import
        load.argtypes=(ctypes.c_uint,ctypes.c_char_p)
        load.restype=ctypes.c_int
        out['import_code']=load(part.Tag,str(b).encode('mbcs'))
        if out['import_code'] or not check.AskPathExists():raise ValueError('CLSF import')
        out["parent_readback"]=[(a.Name,a.Tag,b.Name,b.Tag)for a,b in zip(original,parents(check))]
        # NX assigns the temporary program and milling method when importing CLSF.
        # Tool, geometry, absolute path, and all four allowances must round-trip.
        if [p.Tag for p in parents(check)[2:]]!=[p.Tag for p in original[2:]]:raise ValueError('tool or MCS changed')
        if form_tool:
            with cc._core._builder(setup.CAMGroupCollection.CreateMillGeomBuilder(original[3])) as master:
                tags=cc._core._tags(master.PartGeometry)
                inherited=cc._core._tags(master.CheckGeometry)
                if inherited!=[x.Tag for x in fixtures]:
                    raise ValueError('inherited guard changed')
        with cc._core._builder(oc.CreateBuilder(check)) as cfg:
            if not form_tool:tags=cc._core._tags(cfg.PartGeometry)
            guard=(inherited if form_tool and not getattr(cfg,'CheckGeometry',None)
                   else cc._core._tags(cfg.CheckGeometry))
            out['part_tags']=list(tags);out['guard_tags']=list(guard)
            if set(tags)!={body.Tag} or set(guard)!={x.Tag for x in fixtures}:raise ValueError('geometry changed')
            out['allowances']={k:getattr(cfg.CutParameters,k).Value for k in ('PartStock','FloorStock','WallStock','CheckStock') if getattr(getattr(cfg,'CutParameters',None),k,None)}
            if any(v!=0 for v in out['allowances'].values()):raise ValueError('nonzero check allowance')
        back=export(check,c)
        out['returned_sha256']=sha(c)
        out['motions']=sum(l.startswith('GOTO/') for l in text.splitlines())
        out['matched']=canonical(text)==canonical(back) and out['motions']>=2
        out['cut_length']=check.GetToolpathCuttingLength()
        if form_tool:
            with cc._core._builder(oc.CreateBuilder(check)) as cfg:
                result=gg.check(setup,check,nx,holder=True,user_stock=True,stock=0.)
        else:
            result=gg.checked_operation(setup,check,nx,holder=True,legacy_user_stock=False)
        out['gouge']=result
        out['passed']=bool(out['matched'] and out['cut_length']>0 and result.get('completed') and
            result.get('native_status')in ('1','Checked') and result.get('gouges')==result.get('holder_collisions')==0 and
            not result['diagnostics']['codes'] and result['diagnostics']['execution_observed'] and
            result['check_scope']['holder_requested'] and result['check_scope']['parametric_tool'])
    except Exception:
        out['error']=traceback.format_exc()
    finally:
        s.UndoToMark(mark,None)
        s.DeleteUndoMark(mark,None)
    return out
