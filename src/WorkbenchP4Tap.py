"""Bounded thread trial for annotated right hand M8x1.25 pilot bores. No inventory claim."""
def cutter(ctx,nx):
    import complex_cam as cc,WorkbenchHolders as hh,xc_tool_assembly as assembly,xc_assembly_binding as ab
    setup=ctx['setup']
    used=cc._reserved_tool_numbers(setup,nx,nx.UF.UFSession.GetUFSession())
    number=cc._next_tool_number(used)
    g=setup.CAMGroupCollection
    dims=dict(D=8.,R=0.,L=80.,FL=24.)
    holder=next(x for x in hh.combinations() if x['label']=='BT40-28-L73')
    plan=assembly.prepare_assembly(tool_dimensions_mm=dims,directory=str(hh.SOURCE),
              stickout_mm=45.,holder_offset_mm=0.,**holder['selection'])
    name='P4_SIM_TAP125'
    t=g.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),'hole_making','TAP',
                      nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([t],False,False)
    values=dict(TlDiameterBuilder=dims['D'],TlHeightBuilder=dims['L'],TlFluteLnBuilder=dims['FL'],
              TlShankDiaBuilder=6.,TlTipLengthBuilder=2.5,TlIncludedAngBuilder=40.,TlNumFlutesBuilder=3,TlPitchBuilder=1.25,TlNumberBuilder=number,TlAdjRegBuilder=number)
    with cc._core._builder(g.CreateDrillTapToolBuilder(t)) as b:
        for k,v in values.items():cc._core._value(b,k,v)
        cc._core._commit(b)
    with cc._core._builder(g.CreateDrillTapToolBuilder(t)) as b:
        for k,v in values.items():
            if abs(getattr(b,k).Value-v)>.00001:raise ValueError('螺纹刀回读异常 '+k)
    readback=ab.apply(ctx['part'],setup,t,{'builder':'CreateDrillTapToolBuilder'},plan,cc)
    cc._finish_new_tool_registers(t,number,nx.UF.UFSession.GetUFSession())
    t.SetUserAttribute('XC_TEST_TOOL',-1,'M8 SIM ONLY',nx.Update.Option.Now)
    ctx['tool_readback'].append(dict(name=name,parameters=values,source_id='virtual:TEST_TAP125',inventory='virtual',assembly=readback))
    return t

def bind(ctx,nx,row,name,tool):
    import complex_cam as cc
    intent,=row['thread']
    face=ctx['faces'][intent['face_tag']]
    seg=next(a for a in row['segments'] if a['face_tag']==face.Tag)
    depth=intent['thread_depth_mm']
    if (abs(seg['diameter']-6.8)>.00001 or intent['hand']!='right' or abs(intent['major_mm']-8)>.001 or abs(intent['pitch_mm']-1.25)>.001
            or abs(intent['pilot_mm']-seg['diameter'])>.001 or abs(depth-15.)>.001 or intent['angle_deg']!=60.
            or seg['depth']<=depth+2.5 or seg['axis'][2]<.99999 or ctx['bounds'][5]-seg['center'][2]+depth+2>45):
        raise ValueError('unsupported thread or reach')
    setup=ctx['setup'];part=ctx['part'];oc=setup.CAMOperationCollection;c=ctx['cfg']
    op=oc.Create(ctx['program'],ctx['drill_method'],tool,ctx['wp'],'hole_making','TAPPING',
                 nx.CAM.OperationCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([op],False,False)
    plane=part.Planes.CreatePlane(nx.Point3d(0.,0.,ctx['bounds'][5]+c['stock_top']+c['clearance']),
                                 nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
    attrs=dict(ThreadMajorDiameter=intent['major_mm'],ThreadMinorDiameter=intent['minor_mm'],
               ThreadPitch=intent['pitch_mm'],ThreadLength=depth)
    import xc_hole_cycles as cycles
    info=dict(family='tap',thread_intent=dict(nominal_diameter_mm=intent['major_mm'],minor_diameter_mm=intent['minor_mm'],pitch_mm=intent['pitch_mm']))
    spec=dict(auto_tool=info,hole=dict(center=seg['center'],depth=depth),cycle_type='Drill,Tap',cycle_max_step_mm=None)
    with cc._core._builder(oc.CreateHoleDrillingBuilder(op))as b:
        cycles.configure(b,spec,face,part,nx,dict(c,cut_feed=c['spindle_rpm']*intent['pitch_mm']),plane,op,{op.Tag},cc)
        # NX locates the feature at the highest coaxial rim. Include the free
        # traverse above the thread in the CAM cycle only, never in CAD data.
        diff=max(q['center'][2]for q in row['segments'])-seg['center'][2]
        if any(a['diameter']<=intent['major_mm']+.1 for a in row['segments'] if a['center'][2]>seg['center'][2]+.001):
            raise ValueError('tap entry obstructed')
        h=b.GetFeatureGeometry().GeometryList.GetContents()[0].GetFeature()
        attrs['ThreadLength']=depth+diff
        h.OverrideAttributeValue('ThreadLength',attrs['ThreadLength'])
        cc._core._commit(b)
    with cc._core._builder(oc.CreateHoleDrillingBuilder(op))as b:
        f=b.GetFeatureGeometry().GeometryList.GetContents()[0].GetFeature()
        mach=b.Geometry.HoleBossGeom.ThreadedHoleList.GetContents()[0].GetMachiningFeature()
        if face.Tag not in {x.Tag for x in mach.GetFaces()}:raise ValueError('thread face mismatch')
        if any(abs(f.GetAttributeDoubleValue(k)-v)>.00001 for k,v in attrs.items()):raise ValueError('thread attribute mismatch')
    op.SetUserAttribute('XC_P4_FEATURE',-1,row['feature_id'],nx.Update.Option.Now)
    op.SetUserAttribute('XC_P4_RULE',-1,row['rule'],nx.Update.Option.Now)
    return op

def classify(points,prior,result,trials):
    """Classify every NEW missing sample. Preserve the unmodified NX comparison and all indices."""
    import math
    if prior['offset_mm']!=result['offset_mm'] or prior['faces'].keys()!=result['faces'].keys():
        raise ValueError('thread sampling grid changed')
    s=result['offset_mm']
    zones=[q['segment']for q in trials if q.get('motion',{}).get('tap_matches') and not q.get('error')]
    inside=[];outside=[]
    for key,face in result['faces'].items():
        for j in sorted(set(face['missing'])-set(prior['faces'][key]['missing'])):
            pt=points[key][j]
            x,y,z=[u-v*s for u,v in zip(pt,pt[3:])]
            owners=[]
            for zone in zones:
                cx,cy,cz=zone['center'];axial=cz-z
                # A symbolic thread has no helical B-rep. Check the pilot-to-major annulus
                # and the registered 40 degree lead separately, never the whole face.
                radial=math.hypot(cx-x,cy-y)
                ceiling=4.-max(0.,axial-15.)*math.tan(math.radians(20.))
                if 0.<=axial<=17.5 and 3.4-1.e-6<=radial<=ceiling+1.e-6:owners.append(zone['face_tag'])
            (inside if len(owners)==1 else outside).append([key,j,owners])
    return dict(within_symbolic_thread=inside,unexplained=outside,thread_form_verified=False,
                scope='D6.8 to M8 cylindrical envelope over 15 mm plus 2.5 mm lead, no profile or pitch metrology')

def apply(ctx,nx,folder,state,ops,flush):
    import WorkbenchP4 as p4
    import WorkbenchP4Motion as motion
    candidates=[r for r in state['rows']if r.get('thread')and r['status']=='PATH'and r.get('segments')]
    if not candidates:return
    s=nx.Session.GetSession()
    flag=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC tap trial')
    first=len(ops)
    toolcount=len(state['tools'])
    attempts=state['thread_trials']=[]
    try:
        t=cutter(ctx,nx)
        for i,row in enumerate(candidates):
            tag=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'P4 thread')
            name='P4_TAP_%03d'%(i+1)
            q=dict(name=name,mode='TAPPING',feature_id=row['feature_id'],tool=t.Name,
                   source='SIM_M8_TEST_ONLY',process_override='virtual tap trial instead of thread milling')
            attempts.append(q)
            try:
                op=bind(ctx,nx,row,name,t)
                q.update(p4.checked_path(ctx,nx,op))
                if not p4.positive(q):raise ValueError('攻丝干涉或未核验')
                intent,=row['thread']
                segment=next(x for x in row['segments'] if x['face_tag']==intent['face_tag'])
                q['segment']=dict(segment,depth=intent['thread_depth_mm']+2.5,thread_pitch=intent['pitch_mm'])
                f=folder/(name+'.cls')
                ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(f),nx.CAM.CAMSetup.OutputUnits.Metric)
                ev=motion.inspect(f,state,ctx['bounds'])['operations'][name]
                q['motion']=ev
                if not ev.get('clear') or not ev.get('tap_matches'):raise ValueError('有效螺纹深度、螺距或轴心不符')
            except Exception as ex:
                q['error']=str(ex)
                s.UndoToMark(tag,None)
            else:ops.append(op)
            finally:s.DeleteUndoMark(tag,None)
            flush()
        if len(ops)==first:raise ValueError('未保留攻丝工序')
        p4.verify(ctx,ops,nx,folder,'threaded',state)
        proof=state['threaded']
        before=state[state['final_verification']]['residual']
        if not proof.get('residual') or proof.get('motion',{}).get('unresolved',['missing']):
            raise ValueError('攻丝后未能验证')
        delta=[key for key,v in proof['residual']['faces'].items() if set(v['missing'])-set(before['faces'][key]['missing'])]
        if delta:
            import json
            state['thread_deficit_faces']=delta
            report=classify(json.loads((folder/'samples.json').read_bytes()),before,proof['residual'],attempts)
            state['thread_zones']=report
            if report['unexplained']:raise ValueError('螺纹区外有新增缺料，已回退至底孔')
        state['operations']=[o.Name for o in ops]
        state['final_verification']='threaded'
        for row in state['rows']:
            row['threaded']=p4.counts(row,proof['residual'])
    except Exception as exc:
        state['thread_error']=str(exc)
        s.UndoToMark(flag,None)
        del ops[first:]
        del state['tools'][toolcount:]
    finally:s.DeleteUndoMark(flag,None)
