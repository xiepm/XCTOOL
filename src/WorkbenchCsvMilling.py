"""Selected source CSV bores and colored surfaces. Diagnostic run only."""
from pathlib import Path
import json,math,traceback
import WorkbenchCsvFrame as frame,WorkbenchP4 as p4,WorkbenchP4Recheck as qc,WorkbenchMaterial as mat


def inherit_registers(b):
    """An operation template may embed a different sample tool's change commands."""
    change=b.ToolChangeSetting
    for field in ('Number','AdjustRegister','CutcomRegister'):
        if getattr(change,field+'Toggle'):
            value=getattr(change,field)
            if not value.InheritanceStatus:
                value.InheritanceStatus=True

def check_registers(b,tool,nx):
    change=b.ToolChangeSetting
    params=nx.UF.UFSession.GetUFSession().Param
    for field,index in (('Number',1038),('AdjustRegister',1040),('CutcomRegister',1041)):
        if getattr(change,field+'Toggle'):
            value=getattr(change,field)
            if not value.InheritanceStatus or value.Value!=params.AskIntValue(tool.Tag,index):
                raise ValueError('工序未继承实际刀具的刀号或补偿号 '+field)

PLANAR_FINISH={'2c249308bae165221c5e9b6b7e50a5caf3c0941029f9d5f851c218f9520888a7': {123: '2e0f1be361d66ec4f26b6bbe42902964a582fc5b972027749250ca5ed2cde1bc',
                                                                      168: '2e0f1be361d66ec4f26b6bbe42902964a582fc5b972027749250ca5ed2cde1bc',
                                                                      352: '2e0f1be361d66ec4f26b6bbe42902964a582fc5b972027749250ca5ed2cde1bc',
                                                                      458: 'c055156505e08722dc3920597d219b36c656217155ff23f832d6751b9da32beb',
                                                                      549: '47cafe533cb22cd2fcb89b145f218726ef0d8d7dbc2047191a501169f236ca27',
                                                                      950: '954cf2e263b166edaf79c52bfd74d4bbdf28f60736bef76784933de4e7be2542',
                                                                      1095: '2e0f1be361d66ec4f26b6bbe42902964a582fc5b972027749250ca5ed2cde1bc'},
 '84d1ff0fc91cfc02aa23e634501edfe87ad5b91c6f232a7fe18d45efd3e4ff2a': {123: '2e0f1be361d66ec4f26b6bbe42902964a582fc5b972027749250ca5ed2cde1bc',
                                                                      168: '2e0f1be361d66ec4f26b6bbe42902964a582fc5b972027749250ca5ed2cde1bc',
                                                                      458: 'c055156505e08722dc3920597d219b36c656217155ff23f832d6751b9da32beb',
                                                                      549: '47cafe533cb22cd2fcb89b145f218726ef0d8d7dbc2047191a501169f236ca27',
                                                                      950: '954cf2e263b166edaf79c52bfd74d4bbdf28f60736bef76784933de4e7be2542',
                                                                      1095: '2e0f1be361d66ec4f26b6bbe42902964a582fc5b972027749250ca5ed2cde1bc'}}

def bound_25d(ev):
    """Rebind a previously unlisted 503 stage by file, row, native builder, tool and measured region."""
    import WorkbenchMatch as match,WorkbenchCsv as cv,WorkbenchCsvTools as tools
    import WorkbenchCsvPocket as pk,WorkbenchXctool as xc,xc_part_process_config as cfg
    a=ev['source'];h=a['csv_sha256']
    if h not in frame.FRAME6|frame.V9 or a['process_type']!='503':raise ValueError('未验证的平面补偿工序')
    m,t=match.catalog(cfg,{})[0]['frame',h]
    row=cv.validate_rows(m,t,match.checked(m))[a['line']]
    native=cv.native_map()[cv.native_key(row)]
    if not (row['source']['row_sha256']==a['row_sha256'] and row['fields']==a['parameter_source']
            and row['fields']['tool_name']==a['tool'] and row['fields']['process_type']=='503'
            and native['builder']==ev['builder']==a['nx_builder']=='VolumeBased25DMillingOperationBuilder'
            and native['sha256']==a['native_sha256'] and native['template']==a['template']
            and native['subtype']==a['subtype'] and a['subtype'] in ('精孔槽粗精','底侧精')):
        raise ValueError('原行、工序构造器或参数不一致')
    actual=ev['actual']
    if not (len(actual['part'])==1 and ev['geom_tags'] and bool(actual['area'])!=bool(actual['walls'])
            and set(actual['area'] or actual['walls'])==set(ev['geom_tags'])
            and all(math.isfinite(v) and abs(v-actual[k])<1.e-5 for k,v in ev['writes'].items())
            and min(actual['spindle_rpm'],actual['cut_feed'],actual['depth_per_cut'])>0):
        raise ValueError('原生加工区域或进给不一致')
    ref=next(r for r in xc.choices(cfg,'tool_library') if r['sha256']==pk.TABLES[h])
    cutter=tools.Library(ref).read(a['tool'])
    if cutter['reasons'] or cutter['sourcekind']!='flat':raise ValueError('原表平刀缺失或无效')
    return cutter['selected_id'],cutter['dimensions_mm']['D']

def pinned_bore_finish(ev):
    """Check the final wall pass against its full plate sequence and mill identity."""
    import WorkbenchCsvBores as bores
    a=ev['source']
    h=a['csv_sha256']
    sequences=bores.PAIRS[h][2].values()
    if not any(a['line']==first+len(keys)-1 and keys[-1]==a['row_sha256'] for first,keys in sequences):
        raise ValueError('未绑定的孔侧精加工行')
    ident=bores.uid(a)
    diameter={'E6':6.,'E10':10.,'D6-精':6.,'D10-精':10.,'D4-粗':4.,'D6-粗':6.}[a['tool']]
    seg=ev['segment']
    actual=ev['actual']
    if not (ev['builder']==a['nx_builder']=='CylinderMillingBuilder' and
            a['subtype'] in ('孔侧','孔侧E6','孔铣-精') and seg['axis']==[0.,0.,1.] and
            ev['effective']['target_diameter']==seg['diameter']-2*actual['side_stock']>diameter and
            ev['effective']['target_depth']==seg['depth']>0 and
            actual['floor_stock']==actual['bottom_offset']==0 and actual['side_stock']>=0):
        raise ValueError('孔侧精加工余量或孔段不符')
    if h in bores.MIXED:
        if not (actual['side_stock']==0 and actual['spindle_rpm']==6000. and actual['cut_feed']==400. and actual['depth_per_cut']==.5
                and a['subtype']=='孔铣-精'):raise ValueError('孔铣参数不符')
        lead=None
    else:
        effective=bores.effective(ev)
        if not all(actual[k]==float(effective[k]) for k in ('spindle_rpm','cut_feed','depth_per_cut','top_offset','side_stock')):
            raise ValueError('继承的孔铣参数不符')
        lead=actual['cut_feed']*(.3 if a['template']=='DK-45' and a['subtype']=='孔侧' else .9)
    return ident,diameter,(ev['effective']['target_diameter']-diameter)/2,lead

def finish_register(lines,ev,tool,modal_load=None,archived=False):
    """Selected centreline paths only. D is checked on the live NX tool at creation and reopen."""
    from WorkbenchCsvFrame import require_guard
    import WorkbenchCsvPocket as pk
    a=ev['source']
    h=a['csv_sha256']
    hole=(h,a['line']) in ((HOLE,34),(INSTALLED_HOLE,32))
    wall=(h in pk.WIDE_IDS and a['line'] in ((1206,1222) if h==pk.MAIN_TABLE else (1140,1155))
          or h=='84d1ff0fc91cfc02aa23e634501edfe87ad5b91c6f232a7fe18d45efd3e4ff2a' and a['line']==352)
    # Identical pinned operation rows also occur in the base V9 tables.
    from WorkbenchCsvFrame import V9,FRAME6
    if h in FRAME6 and a['line'] in (123,168,352,1095) and a['row_sha256']==pk.WIDE_IDS[h][-1]:
        wall=True
    extra=PLANAR_FINISH.get(h,{}).get(a['line'])
    if h in V9 and not extra and not wall:
        extra=next((v[a['line']]for v in PLANAR_FINISH.values() if a['line'] in v),None)
    narrow=h in V9 and a['line'] in (323,324)
    small=h==HOLE and a['line'] in (25,42)
    import WorkbenchCsvBores as bores
    pinned=(not hole and not small and h in bores.PAIRS and a['process_type']=='13' and
            any(x.startswith('CUTCOM/') for x in lines))
    dynamic=not (hole or wall or extra or narrow or small or pinned)
    if dynamic and (h not in V9|FRAME6 or a.get('process_type')!='503' or
            not any(x.startswith('CUTCOM/') for x in lines)):return 0
    dia=6.
    radius=3.
    bore_lead=None
    if pinned:
        expected,dia,radius,bore_lead=pinned_bore_finish(ev)
        hole=True
    elif dynamic:
        expected,dia=bound_25d(ev)
    elif narrow:
        dia=10.
        row,tool_name,index,feed,depth={
            323:('700594fd4f8f5b7cb86f100b0fa681677b6f12baf4010083aaf4bf0cbb99e458','D10-粗',':24:11086',1300.,6.),
            324:('abd96537e50e01d9bff79632c6c6ffbb1f5c31b90007f1b8724288200c15702e','D10-精',':37:17074',1200.,8.)
        }[a['line']]
        expected=pk.TABLES[h]+index
        if (a['row_sha256']!=row or a['process_type']!='503' or a['native_sha256']!='6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd'
            or a['nx_builder']!='VolumeBased25DMillingOperationBuilder' or a['subtype']!='底侧精'
            or a['tool']!=tool_name or ev['actual']['cut_feed']!=feed or ev['actual']['spindle_rpm']!=8000.
            or ev['actual']['depth_per_cut']!=depth or not ev['actual']['area'] or ev['actual']['walls_only']
            or not ev['actual']['auto_wall']):raise ValueError('窄边断差与已选原表不符')
    elif small:
        hole=True;radius=2.
        row,dia,index={25:('365a522c1811cc1415e7b78a26b40c9a9b7676e9a8cdf2078d2b103b10b7437b',4.,':28:12927'),
                       42:('c562e737e0e171f6bfcdf18399e7ba885a912d7cccf0d8adcae4952e68199a75',6.,':26:12007')}[a['line']]
        expected=LIBRARY+index
        if (a['process_type']!='13' or a['row_sha256']!=row
            or a['native_sha256']!='f5c3323af51c540de97eab5f64a558f99a5ef4fb32d8ef047aedc931c4e40a5a'
            or a['nx_builder']!='CylinderMillingBuilder' or a['subtype']!='孔铣-精' or a['tool']!='D%g-粗'%dia
            or abs(ev['segment']['diameter']-dia-2*radius)>1.e-6 or ev['segment']['axis']!=[0.,0.,1.]
            or ev['actual']['depth_per_cut']!=.5 or ev['actual']['cut_feed']!=400. or ev['actual']['spindle_rpm']!=6000.):
            raise ValueError('V9 小孔精铣参数不符')
    elif hole:
        if (a['process_type']!='13' or a['row_sha256']!='eda2ad4e5d70a03d1048b7d11fe58e13e91ed0ff493b337cb6a88dbec63bd856'
            or a['native_sha256']!='f5c3323af51c540de97eab5f64a558f99a5ef4fb32d8ef047aedc931c4e40a5a'
            or a['nx_builder']!='CylinderMillingBuilder' or a['subtype']!='孔铣-精' or a['tool']!='D6-粗'
            or abs(ev['segment']['diameter']-12.)>1.e-6 or ev['segment']['axis']!=[0.,0.,1.]
            or ev['actual']['depth_per_cut']!=.5 or ev['actual']['cut_feed']!=400. or ev['actual']['spindle_rpm']!=6000.):
            raise ValueError('V9 孔精铣参数不符')
        expected=LIBRARY+':26:12007'
    elif extra:
        import WorkbenchCsvPocket as pk
        slotted=a['line'] in (458,549)
        dia=10. if a['line']==950 else 6.
        expected=pk.TABLES[h]+(':37:17074' if dia==10. else ':39:17995')
        if (a['row_sha256']!=extra or a['process_type']!='503' or a['native_sha256']!='6a1ae33db1f21e99492b9c141f3af18e247fd2588d6eec55c2a823cf3cef05dd'
            or a['nx_builder']!='VolumeBased25DMillingOperationBuilder' or a['subtype']!=('精孔槽粗精'if slotted else '底侧精')
            or a['tool']!='D%g-精'%dia or ev['actual']['cut_feed']!=(300. if slotted else 1200.) or ev['actual']['spindle_rpm']!=8000.
            or not ev['actual']['walls' if slotted else 'area'] or ev['actual']['auto_wall']==slotted):
            raise ValueError('平面侧壁精加工刀具或区域与原表不符')
    else:
        if (a['process_type']!='503' or a['row_sha256']!=pk.WIDE_IDS[h][-1] or a['subtype']!='底侧精'
            or not ev['actual']['area'] or ev['actual']['walls_only'] or not ev['actual']['auto_wall']):
            raise ValueError('底侧精加工原表或区域不符')
        expected=pk.uid(a)
    proof=a.get('equivalent')
    if proof:
        import WorkbenchStrategy as strategy
        if (h not in V9|FRAME6 or not strategy.check_pair(proof,expected,a['tool'])
                or proof['dimensions']['D']!=dia):
            raise ValueError('等效刀来源、偏移或直径不匹配')
        expected=proof['target']
    require_guard(ev)
    p=tool['parameters'];n=p['TlNumberBuilder']
    if not (type(n)is int and n>0 and n==p['TlAdjRegBuilder'] and p['TlDiameterBuilder']==dia and
            tool['assembly']['native_verified'] and tool['assembly']['builder_readback_matches'] and
            ev['tool']==expected==tool['source_id']==tool['source_metadata']['source_id'] and
            (proof['target_name'] if proof else a['tool'])==tool['source_name'] and a['nx_subtype'] and a['unique_tool'] and
            ([x for x in lines if x.startswith('LOAD/')] or modal_load)==['LOAD/TOOL,%d,ADJUST,%d'%(n,n)]):
        raise ValueError('精铣刀具或 T/H 不匹配')
    comp=[x for x in lines if x.startswith('CUTCOM/')]
    count=len(ev['levels_mm']) if hole else len(comp)//2
    # Legacy V9 hole plates saved D0 for zero-wear centreline replay only.
    # Keep the physical T/H checks above and require the complete old sequence.
    if archived and hole and not pinned and comp==['CUTCOM/LEFT,0,XYPLAN','CUTCOM/OFF']*count:n=0
    if count<1 or comp!=['CUTCOM/LEFT,%d,XYPLAN'%n,'CUTCOM/OFF']*count:
        raise ValueError('精铣补偿 D 号或开闭顺序不符')
    # The 45 steel template has a separate, slower engagement. Only its
    # approach line, R1 arc and tangent point may use that initial feed.
    steel=(wall and a['row_sha256']=='31e2ee748312678277711a0b29184bce0b2b0d2f69e8bcd51964665c0e697d34'
           or dynamic and h in FRAME6 and a['template']=='FBSJ-45' and a['subtype']=='底侧精')
    steel_cut=ev['actual']['cut_feed']
    steel_lead=steel_cut*.9
    if steel and (steel_cut not in ((800.,1300.) if dynamic else (800.,)) or ev['actual']['spindle_rpm']!=3200. or
        [l for l in lines if l.startswith('FEDRAT/')]!=['FEDRAT/MMPM,%.4f'%steel_lead,'FEDRAT/%.4f'%steel_cut]+
        ['FEDRAT/%.4f'%steel_lead,'FEDRAT/%.4f'%steel_cut]*(count-1)):
        raise ValueError('钢件进刀或切削进给不符')
    feed=None;active=False;levels=[];lead=[];cut=False
    for x in lines:
        if x.startswith('FEDRAT/'):feed=float(x.split('/')[-1].split(',')[-1])
        if x.startswith('CUTCOM/LEFT'):
            active=True;arcs=set()
            lead=[];cut=False
        if active and x.startswith(('CIRCLE/','GOTO/')):
            if bore_lead is not None and feed==bore_lead and not cut:
                lead.append(x.partition('/')[0])
            elif steel and feed==steel_lead and not cut:
                lead.append(x.partition('/')[0])
                if x.startswith('CIRCLE/') and abs(float(x.split(',')[6])-1.)>.0001:
                    raise ValueError('钢件进刀圆弧不符')
            elif feed!=ev['actual']['cut_feed']:raise ValueError('精加工进给与刀位不一致')
            else:cut=True
            if x.startswith('CIRCLE/') and hole:
                c=list(map(float,x[7:].split(',')))
                if abs(c[6]-radius)<.0003:arcs.add(c[2])
        if x=='CUTCOM/OFF':
            if (steel or bore_lead is not None) and (not cut or lead!=['GOTO','CIRCLE','GOTO']):raise ValueError('钢件分层进刀路径不符')
            if hole:
                z,=arcs
                levels.append(z)
            active=False
    if hole and levels!=ev['levels_mm']:raise ValueError('精铣刀补与分层不符')
    return n

def make(ctx,nx,r,a,ev):
    import complex_cam as cc
    cam=nx.CAM;part=ctx['part'];c=ctx['cfg'];setup=ctx['setup'];oc=setup.CAMOperationCollection
    f=a['parameter_source'];kind=f['process_type']
    import WorkbenchCsvBores as bores
    import WorkbenchCsvBoreMill as bm
    inherit=kind=='13' and not bm.row(a) and a['csv_sha256'] in bores.PAIRS and a['csv_sha256'] not in bores.MIXED
    name=ev['name']
    tool=ctx['tools'][ev['tool']]
    from WorkbenchCurrent import allowed
    if not allowed(nx,ctx['part']) or not eligible(r):
        raise ValueError('unsupported CAM context')
    op=oc.Create(ctx['program'],ctx['method'],tool,ctx['wp'],a['template'],a['subtype'],cam.OperationCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([op],False,False)
    for k,v in [('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
               ('TEMPLATE',a['native_sha256']),('FEATURE',r['feature_id']),('TOOL',ev['tool'])]:
        op.SetUserAttribute('XC_CSV_'+k,-1,v,nx.Update.Option.Now)
    def plane():
        return part.Planes.CreatePlane(nx.Point3d(0.,0.,ctx['bounds'][5]+c['stock_top']+c['clearance']),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
    if kind in ('13','29'):
        if a['csv_sha256'] in bores.pilot.TABLES:
            if not bores.eligible(r):raise ValueError('两段孔上段未通过校验')
            seg,lower=p4.cylinders(ctx,r)
        elif bm.enabled(r):
            if not bm.valid(r) or not bm.row(a):raise ValueError('D12 原表孔段不明')
            seg=ctx['cycle_segments'][r['feature_id']]
        else:seg,=p4.cylinders(ctx,r)
        tag=seg['face_tag']
        if r['thread_data'] or seg['axis']!=[0.,0.,1.]:raise ValueError('hole axis or thread')
        face=ctx['faces'][tag]
    with cc._core._builder(oc.CreateBuilder(op))as b:
        if type(b).__name__!=a['nx_builder']:raise ValueError('builder mismatch')
        ev['builder']=type(b).__name__
        inherit_registers(b)
        if kind=='13':
            ev['segment']=seg
            ev['geom_tags']=[tag]
            cp=b.CuttingParameters
            ev['prior']=dict(cut_pattern=str(b.CutPattern),axial_mode=str(b.DepthPerRevolution),feed=b.FeedsBuilder.FeedCutBuilder.Value)
            if inherit:
                f=bores.inheritance(b,nx,ev)
            if not inherit or float(a['parameter_source']['side_stock'])!=-200.:cp.PartStock.Value=float(f['side_stock'])
            if not inherit:cp.BottomStock.Value=float(f['floor_stock'])
            cp.TopOffset.Distance=float(f['top_offset'])
            cp.BottomOffset.Distance=float(f['bottom_offset'])
            step=float(f['level_count'] if inherit and 'level_count' in f else f['depth_per_cut'])
            if not (0. < step < math.inf):raise ValueError('invalid depth')
            if inherit:
                ev['depth_control']='LevelCount' if 'level_count' in f else {'0':'Spiral','1':'AxialDistance','2':'HelicalAndSpiral','3':'AxialStepover'}[str(b.CutPattern)]
            elif b.CutPattern==cam.CylinderMillingBuilder.CutPatternTypes.Circular:
                ev['prior']['axial_step']=b.AxialStepover.DistanceBuilder.Value
                ev['prior']['step_type']=str(b.AxialStepover.StepoverType)
                b.AxialStepover.StepoverType=cam.StepoverBuilder.StepoverTypes.Constant
                cc._core._length_value(b.AxialStepover,'DistanceBuilder',step,cam,True)
                ev['depth_control']='AxialStepover'
            elif b.CutPattern==cam.CylinderMillingBuilder.CutPatternTypes.Helical:
                b.DepthPerRevolution=cam.CylinderMillingBuilder.DepthPerRevolutionTypes.Distance
                cc._core._length_value(b,'AxialDistance',step,cam,True)
                ev['depth_control']='AxialDistance'
            else:raise ValueError('unsupported milling pattern')
            fg=b.GetFeatureGeometry();fg.InitializeData(False)
            fg.GeometryList.Clear(nx.ObjectList.DeleteOption.Delete)
            fg.UseModelDepth=False
            hit,=fg.CreateFeatures([face],op.GetInProcessFeatureType())
            fs,=fg.GeometryList.GetContents()
            if fs.GetFeature().Tag!=hit.Tag:raise ValueError('feature mismatch')
            area=fs.GetFeature().GetMachiningArea(face)
            if not area:raise ValueError('no area')
            fg.SetMachiningArea(area)
            fs,=fg.GeometryList.GetContents()
            origin=list(seg['center'])
            if inherit and a['subtype'] in ('孔底','孔底E6'):
                rough,=ctx['bore_passes'][r['feature_id']]
                frame.require_guard(rough)
                if rough['segment']!=seg or not rough['levels_mm']:raise ValueError('清底无法绑定开粗层')
                origin[2]-=rough['effective']['target_depth']
                if abs(min(rough['levels_mm'])-origin[2])>.0003:raise ValueError('粗铣未达到清底起点')
                ev['floor_origin']=origin
            fs.GetFeature().SetCoordinateSystem(nx.Point3d(*origin),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
            nc=b.NonCuttingBuilder
            nc.TransferClearance.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
            nc.TransferClearance.PlaneXform=plane()
            nc.InitialType=cam.NcmHoleMachining.InitialTypes.Clearance
            nc.FinalType=cam.NcmHoleMachining.FinalTypes.Clearance
            nc.TransferBetweenRegions.Type=cam.NcmTransfer.TransferTypes.Clearance
            b.CollisionCheck=True;nc.CollisionCheck=True
        elif kind=='29':
            tag,=[t for t in r['face_tags']if t!=tag and ctx['info'][t]['uf_type']==22 and ctx['info'][t]['normal'][2]>.99999]
            if abs(ctx['info'][tag]['bounds'][5]-(seg['center'][2]-seg['depth']))>.0001:raise ValueError('not bottom')
            ev['geom_tags']=[tag]
            ev['prior']=frame.snapshot(b,cc)
            cc._core._geometry_binding(b,'PartGeometry',[ctx['body']])
            cc._core._geometry(b,'CutAreaGeometry',[ctx['faces'][tag]],0.,c['tolerance'])
            b.Geometry.AutoWallSelection=True
            b.CutParameters.FloorSameAsPartStock=False
            for k,target,field in [('side_stock',b.CutParameters,'WallStock'),('floor_stock',b.CutParameters,'FloorStock'),
                                   ('depth_per_cut',b,'DepthPerCut'),('top_offset',b,'TopOffset'),('bottom_offset',b,'ZDepthOffset')]:
                cc._core._length_value(target,field,float(f[k]),cam)
            nc=b.NonCuttingBuilder
            nc.ClearanceBuilder.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
            nc.ClearanceBuilder.PlaneXform=plane()
            nc.InitialType=cam.NcmPlanarBuilder.InitialTypes.Clearance
            nc.FinalType=cam.NcmPlanarBuilder.FinalTypes.Clearance
        elif kind=='605':
            tag,=r['face_tags']
            if ctx['info'][tag]['color']!=int(f['face_color']):raise ValueError('color selection')
            ev['geom_tags']=[tag]
            cc._core._geometry_binding(b,'PartGeometry',[ctx['body']])
            cc._core._geometry(b,'CutAreaGeometry',[ctx['faces'][tag]],0.,c['surface_tolerance'])
            area=b.DmareaMillingBuilder
            step=area.NonSteepCutting.Stepover
            ev['prior']=dict(method=str(b.DriveMethod),pattern=str(area.NonSteepCutting.CutPattern.CutPattern),
                steep=str(area.AmSteepOption),step=str(step.StepoverType),distance=step.DistanceBuilder.Value)
            if b.DriveMethod!=cam.SurfaceContourBuilder.DriveMethodTypes.AreaMilling:raise ValueError('expected area')
            step.StepoverType=cam.StepoverBuilder.StepoverTypes.Constant
            cc._core._length_value(step,'DistanceBuilder',float(f['stepover']),cam,True)
            cc._core._length_value(b.CutParameters,'PartStock',float(f['side_stock']),cam)
            nc=b.NonCuttingBuilder
            nc.CollisionCheck=True
            nc.TransferCommonClearanceBuilder.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
            nc.TransferCommonClearanceBuilder.PlaneXform=plane()
            for key in ('TransferWithinRegionsBuilder','TransferBetweenRegionsBuilder','TransferInitialFinalBuilder'):
                item=getattr(nc,key)
                item.ApproachMethod=cam.NcmTransferBuilder.AppDepMethodTypes.ToolAxisClearance
                item.DepartureMethod=cam.NcmTransferBuilder.AppDepMethodTypes.ToolAxisClearance
        else:raise ValueError('unknown kind')
        if kind!='13':
            cc._core._geometry_binding(b,'CheckGeometry',ctx['fixtures'])
        if not inherit:
            b.FeedsBuilder.SpindleRpmToggle=1
            b.FeedsBuilder.FeedCutBuilder.Unit=cam.FeedRateUnit.PerMinute
            for k,field in [('spindle_rpm','SpindleRpmBuilder'),('cut_feed','FeedCutBuilder')]:
                cc._core._value(b.FeedsBuilder,field,float(f[k]))
        cc._core._commit(b)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        check_registers(b,tool,nx)
        actual=ev['actual']=dict(spindle_rpm=b.FeedsBuilder.SpindleRpmBuilder.Value,cut_feed=b.FeedsBuilder.FeedCutBuilder.Value)
        if kind=='13':
            cp=b.CuttingParameters
            actual.update(side_stock=cp.PartStock.Value,floor_stock=cp.BottomStock.Value,depth_per_cut=b.AxialDistance.Value,
                          top_offset=cp.TopOffset.Distance,bottom_offset=cp.BottomOffset.Distance)
            hs,=b.Geometry.HoleBossGeom.HoleList.GetContents()
            ev['hole']=dict(diameter=hs.Diameter,depth=hs.Depth,area=b.GetFeatureGeometry().GetMachiningArea(),
                       tags=[x.Tag for x in hs.GetMachiningFeature().GetFaces()])
            target_dia=seg['diameter']-2.*actual['side_stock']
            target_depth=seg['depth']-(actual['floor_stock'] if r['kind'] in ('blind_bore','stepped_through_bore') else 0.)
            ev['effective']=dict(target_diameter=target_dia,target_depth=target_depth)
            expected_depth=target_depth
            if inherit:
                prior=ctx.setdefault('bore_passes',{}).setdefault(r['feature_id'],[])
                expected_depth=bores.local_depth(r,ev,prior)
                prior.append(ev)
            if bm.enabled(r) and sorted(ev['hole']['tags'])!=sorted(r['face_tags']):raise ValueError('孔铣面组与入口、柱面、孔底不一致')
            if tag not in ev['hole']['tags'] or abs(hs.Depth-expected_depth)>.0001 or abs(hs.Diameter-target_dia)>.0001:raise ValueError('wrong hole')
            if inherit:
                actual.pop('depth_per_cut')
                actual['level_count' if 'level_count'in f else 'depth_per_cut']=bores.step(b,nx,ev)
            elif b.CutPattern==cam.CylinderMillingBuilder.CutPatternTypes.Circular:
                if b.AxialStepover.StepoverType!=cam.StepoverBuilder.StepoverTypes.Constant or ev['depth_control']!='AxialStepover':
                    raise ValueError('constant step lost')
                actual['depth_per_cut']=b.AxialStepover.DistanceBuilder.Value
            elif b.CutPattern!=cam.CylinderMillingBuilder.CutPatternTypes.Helical:raise ValueError('unknown cylinder strategy')
        elif kind=='605':
            ev['area']=cc._core._tags(b.CutAreaGeometry)
            actual.update(side_stock=b.CutParameters.PartStock.Value,stepover=b.DmareaMillingBuilder.NonSteepCutting.Stepover.DistanceBuilder.Value)
            if set(ev['area'])!={tag}:raise ValueError('wrong area')
        elif kind=='29':
            t=ev['snapshot']=frame.snapshot(b,cc)
            if set(t['area'])!={tag}:raise ValueError('wrong floor')
            actual.update({k:t[k] for k in ('side_stock','floor_stock','depth_per_cut','top_offset','bottom_offset')})
        if any(not abs(float(f[k])-v)<.00001 for k,v in actual.items()):raise ValueError('written values')
    if op.GetParent(cam.CAMSetup.View.MachineTool).Tag!=tool.Tag:raise ValueError('tool')
    return op

def readback(b,nx,q):
    import complex_cam as cc
    f=q['source']['parameter_source']
    kind=f['process_type']
    if 'inherited' in q:
        import WorkbenchCsvBores as bores
        f=bores.effective(q)
    actual=dict(spindle_rpm=b.FeedsBuilder.SpindleRpmBuilder.Value,cut_feed=b.FeedsBuilder.FeedCutBuilder.Value)
    if kind=='13':
        cp=b.CuttingParameters
        actual.update(side_stock=cp.PartStock.Value,floor_stock=cp.BottomStock.Value,depth_per_cut=b.AxialDistance.Value,
                      top_offset=cp.TopOffset.Distance,bottom_offset=cp.BottomOffset.Distance)
        hs,=b.Geometry.HoleBossGeom.HoleList.GetContents()
        if not (abs(hs.Depth-q['hole']['depth'])<.00001 and abs(hs.Diameter-q['hole']['diameter'])<.00001 and
                b.GetFeatureGeometry().GetMachiningArea()==q['hole']['area'] and str(b.CutPattern)==q['prior']['cut_pattern']):
            raise ValueError('hole parameters changed')
        if 'inherited'in q:
            actual.pop('depth_per_cut')
            actual['level_count' if 'level_count'in f else 'depth_per_cut']=bores.step(b,nx,q)
        elif q.get('depth_control')=='AxialStepover':
            if (b.CutPattern!=nx.CAM.CylinderMillingBuilder.CutPatternTypes.Circular or
                    b.AxialStepover.StepoverType!=nx.CAM.StepoverBuilder.StepoverTypes.Constant):
                raise ValueError('circular mode changed')
            actual['depth_per_cut']=b.AxialStepover.DistanceBuilder.Value
        elif q.get('depth_control')=='AxialDistance':
            if (b.CutPattern!=nx.CAM.CylinderMillingBuilder.CutPatternTypes.Helical or
                    b.DepthPerRevolution!=nx.CAM.CylinderMillingBuilder.DepthPerRevolutionTypes.Distance):
                raise ValueError('helical mode changed')
        elif 'inactive_axial_distance'in q:
            if b.CutPattern!=nx.CAM.CylinderMillingBuilder.CutPatternTypes.Circular or actual.pop('depth_per_cut')!=q['inactive_axial_distance']['nx']:
                raise ValueError('circular parameters changed')
        faces=[v.Tag for v in hs.GetMachiningFeature().GetFaces()]
    elif kind=='605':
        actual.update(side_stock=b.CutParameters.PartStock.Value,stepover=b.DmareaMillingBuilder.NonSteepCutting.Stepover.DistanceBuilder.Value)
        if str(b.DriveMethod)!=q['prior']['method'] or str(b.DmareaMillingBuilder.NonSteepCutting.CutPattern.CutPattern)!=q['prior']['pattern']:
            raise ValueError('surface pattern changed')
        faces=cc._core._tags(b.CutAreaGeometry)
    elif kind=='29':
        t=frame.snapshot(b,cc)
        actual.update({k:t[k] for k in ('side_stock','floor_stock','depth_per_cut','top_offset','bottom_offset')})
        faces=cc._core._tags(b.CutAreaGeometry)
    else:raise ValueError('unqualified CSV row')
    if set(actual)!=set(q['actual']) or any(not abs(float(f[k])-v)<.00001 or not abs(q['actual'][k]-v)<.00001 for k,v in actual.items()):
        raise ValueError('parameter mismatch')
    return actual,faces


# Only these complete source sequences have a geometry-based NX trial.
HOLE='45e1f274037b2f594821a684d59916889b8336f81425fdbd8643889425e726d9'
SURFACE='a7abb65ea0c2f6e9288286699bbb83a63edd4564a1962f3ca2e2fa80fd6e9a64'
LIBRARY='f2299bbae504728a040019995299ae9110f95552100da5399b978ff9dec6171f'
PATTERNS={18:('blind_bore',8.,(23,24,25)),27:('blind_bore',12.,(32,33,34)),36:('through_bore',10.,(41,42))}

INSTALLED_HOLE='f36095af4ffdf07574e77e8918fb54f0e6fb98c6786b165ce01f1c55555f5f52'
HOLE_TABLES={HOLE:PATTERNS,INSTALLED_HOLE:{
    18:('blind_bore',8.,(22,23,24)),26:('blind_bore',12.,(30,31,32)),34:('through_bore',10.,(38,39))}}

def eligible(it):
    if it.get('state')!='csv' or not it.get('stages') or it.get('thread_data'):return False
    src=it['source']
    if src['sha256']==SURFACE:
        return it['kind']=='surface' and len(it['face_tags'])==1 and [(a['line'],a.get('process_type'))for a in it['stages']]==[(35,'605')]
    import WorkbenchCsvBores as bores
    if src['sha256'] in bores.PAIRS and src['sha256'] not in bores.MIXED:return bores.eligible(it)
    patterns=HOLE_TABLES.get(src['sha256'],{})
    if src['line'] not in patterns:return False
    kind,d,seq=patterns[src['line']]
    if it['kind']!=kind or tuple(a['line'] for a in it['stages'])!=seq:return False
    dim=it['dimensions']
    expected=1 if kind=='through_bore' else 2
    return (len(it['face_tags'])==expected and not dim.get('cone_face_tags') and len(dim.get('axial_segments',[]))==1
            and dim.get('access_axis',[0.,0.,1.])==[0.,0.,1.] and abs(dim['diameter_mm']-d)<.000001
            and dim['depth_mm']>0. and all(a.get('process_type')in ('13','29') for a in it['stages']))

def valid_geometry(it,info):
    if it['kind']=='surface':
        g=info[it['face_tags'][0]]
        if g['color']!=109 or g['uf_type']!=16 or abs(g['direction'][2])>.00001:raise ValueError('曲面选择与已验证的区域类型不符')
        return g['bounds'][5]-g['bounds'][2]
    if it['kind']=='stepped_through_bore':
        import WorkbenchCsvBores as bores
        if not bores.eligible(it):raise ValueError('未验证的两段通孔')
        high,low=it['dimensions']['axial_segments']
        for s in (high,low):
            q=info[s['face_tag']]
            if (q['uf_type']!=16 or abs(abs(q['direction'][2])-1)>.000001 or abs(2*q['radius']-s['diameter'])>.000001
                 or abs(q['bounds'][5]-q['bounds'][2]-s['depth'])>.000001 or s['face_tag'] not in it['face_tags']):
                raise ValueError('两段孔径或深度不符')
        return high['depth']
    seg,=it['dimensions']['axial_segments']
    q=info[seg['face_tag']]
    if (q['uf_type']!=16 or abs(abs(q['direction'][2])-1)>.000001 or abs(2*q['radius']-seg['diameter'])>.000001 or
            abs(seg['diameter']-it['dimensions']['diameter_mm'])>.000001 or
            abs(seg['depth']-it['dimensions']['depth_mm'])>.000001 or seg['face_tag'] not in it['face_tags']):
        raise ValueError('孔段标识或几何尺寸不一致')
    return seg['depth']

def checked_origin(lines,ev):
    """CLSF points are local. The model, stock and segment centres are absolute."""
    frames=[list(map(float,line[5:].split(','))) for line in lines if line.startswith('MSYS/')]
    origin=ev.get('mcs_origin',[0.,0.,0.])
    if (len(frames)!=1 or len(origin)!=3 or frames[0][3:]!=[1.,0.,0.,0.,1.,0.]
            or not all(math.isfinite(v) for v in frames[0]+list(origin))
            or any(abs(v-w)>.000051 for v,w in zip(frames[0][:3],origin))):
        raise ValueError('刀位坐标系与本次 MCS 不一致')
    return tuple(frames[0][:3])


def validate_path(lines,ev,tool):
    # This is a nominal centreline check. Do not infer any production offset.
    if ev['source']['process_type']!='13':return
    d=tool['parameters']['TlDiameterBuilder']
    seg=ev['segment']
    x,y,z=(v-o for v,o in zip(seg['center'],checked_origin(lines,ev)))
    r=(ev['effective']['target_diameter']-d)/2
    depth=ev['effective']['target_depth']
    if not r>0:raise ValueError('invalid feature diameter')
    points=[]
    levels=set()
    for line in lines:
        if line.startswith('GOTO/'):
            q=list(map(float,line[5:].split(',')))
            if math.hypot(q[0]-x,q[1]-y)>r+.0003:
                raise ValueError('孔铣刀位越过圆柱区域')
            points.append(q)
        elif line.startswith('CIRCLE/'):
            q=list(map(float,line[7:].split(',TIMES,')[0].split(',')))
            if (q[3:6] not in ([0.,0.,1.],[0.,0.,-1.]) or math.hypot(q[0]-x,q[1]-y)+q[6]>r+.0003):
                raise ValueError('孔铣圆弧超出目标')
            if abs(q[6]-r)<.0003:levels.add(q[2])
    if not levels or not points or abs(min(p[2]for p in points)-(z-depth))>.0003:
        raise ValueError('孔铣未达到目标深度')
    if ev.get('depth_control') in ('LevelCount','HelicalAndSpiral'):
        import WorkbenchCsvBores as bores
        bores.effective(ev)
        require_level=ev['depth_control']=='LevelCount'
        if len(levels)!=1 or abs(min(levels)-(z-depth))>.0003:raise ValueError('终层未达到原孔深')
        if require_level and (ev['actual']['level_count']!=1 or any('TIMES,'in line for line in lines)):
            raise ValueError('清底切削层数不符')
        if not require_level:
            turns=[int(line.split(',TIMES,')[1]) for line in lines if line.startswith('CIRCLE/') and ',TIMES,' in line]
            step=ev['actual']['depth_per_cut']
            if turns!=[math.ceil((depth+ev['actual']['top_offset'])/step-1.e-7)]:raise ValueError('螺旋圈数未匹配继承螺距')
    if ev.get('depth_control')=='AxialStepover':
        import WorkbenchCsvBores as bores
        f=bores.effective(ev) if 'inherited' in ev else ev['source']['parameter_source']
        step=float(f['depth_per_cut'])
        if not 0.<step<math.inf or abs(ev['actual']['depth_per_cut']-step)>1.e-6 or any('TIMES,' in line for line in lines):
            raise ValueError('invalid circular increment')
        order=sorted(levels,reverse=True)
        if len(order)!=math.ceil(depth/step-1.e-7) or abs(order[-1]-(z-depth))>.0003:
            raise ValueError('circular level count or final depth')
        if any(not 0.<u-v<=step+.0003 for u,v in zip([z]+order,order)):
            raise ValueError('circular level exceeds source increment')
    if 'inactive_axial_distance' in ev:
        if any('TIMES,' in line for line in lines) or abs(min(levels)-(z-depth))>.0003:raise ValueError('圆形精铣层不符')
    return sorted(levels,reverse=True)
