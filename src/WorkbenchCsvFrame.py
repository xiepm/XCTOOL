"""Original V6/V9 frame rows in isolated batch copies only. Never write NC or approve a parameter mapping."""
import WorkbenchP4 as p4,WorkbenchP4Recheck as qc,WorkbenchGouge as gx,WorkbenchMaterial as mat
import traceback,math
from pathlib import Path
import json
from functools import lru_cache

def snapshot(b,cc):
    rec={}
    for key,obj,field in [
        ('spindle_rpm',b.FeedsBuilder,'SpindleRpmBuilder'),('cut_feed',b.FeedsBuilder,'FeedCutBuilder'),
        ('side_stock',b.CutParameters,'WallStock'),('floor_stock',b.CutParameters,'FloorStock'),
        ('offset',b.CutParameters,'PartStockOffset'),('depth_per_cut',b,'DepthPerCut'),
        ('top_offset',b,'TopOffset'),('bottom_offset',b,'ZDepthOffset'),('stepover',b.BndStepover,'DistanceBuilder')]:
        try:rec[key]=getattr(obj,field).Value
        except AttributeError:rec[key]=None
    if type(b).__name__=='CavityMillingBuilder':
        rec.update(pattern=str(b.CutPattern.CutPattern),part_stock=b.CutParameters.PartStock.Value,
            same_stock=b.CutParameters.FloorSameAsPartStock,part=cc._core._tags(b.PartGeometry),
            area=cc._core._tags(b.CutAreaGeometry),walls=[],level_step=b.CutLevel.GlobalDepthPerCut.DistanceBuilder.Value,
            step_type=str(b.BndStepover.StepoverType),level_type=str(b.CutLevel.GlobalDepthPerCut.StepoverType))
        return rec
    rec.update(pattern=str(b.CutPattern.CutPattern),walls_only=b.CutParameters.CutWallsOnly,
        same_stock=b.CutParameters.FloorSameAsPartStock,auto_wall=b.Geometry.AutoWallSelection,
        part=cc._core._tags(b.PartGeometry),area=cc._core._tags(b.CutAreaGeometry),walls=cc._core._tags(b.WallGeometry))
    return rec

def profile_steps(b,nx,raw,tool=None):
    """Cross-check NX 2412 profile settings. These are not measured ap/ae."""
    if type(b).__name__!='VolumeBased25DMillingOperationBuilder':return {}
    if b.CutPattern.CutPattern!=nx.CAM.CutPatternBuilder.Types.Profile:
        if raw.get(300)==5:raise ValueError('轮廓切削模式不一致')
        return {}
    step=b.BndStepover
    if step.StepoverType!=nx.CAM.StepoverBuilder.StepoverTypes.PercentToolFlat:
        if raw.get(270)==4:raise ValueError('轮廓步距驱动不一致')
        return {}
    modes=nx.CAM.VolumeBased25DMillingOperationBuilder.CutDepthsType
    depth_mode=next((i for i,k in enumerate((modes.Levels,modes.RampByDepth,modes.RampByAngle))
                     if b.CutDepths==k),None)
    if (depth_mode is None or any(type(raw.get(i)) is not int or raw[i]!=v
                                  for i,v in ((300,5),(270,4),(7390,depth_mode)))):
        raise ValueError('轮廓切削模式、步距或深度模式不一致')
    if depth_mode==2:return {}  # RampByAngle does not use DepthPerCut.

    def number(i,value):
        actual=raw.get(i)
        if (not all(type(v) in (int,float) and math.isfinite(v) for v in (actual,value))
                or not math.isclose(value,actual,rel_tol=1.e-12,abs_tol=1.e-10)):
            raise ValueError('轮廓原生参数与 UF 不符 '+str(i))
        return value
    depth=number(336,b.DepthPerCut.Value)
    pct=number(273,step.PercentToolFlatBuilder.Value)
    d=number(1000,tool.get('d') if tool is not None else raw.get(1000))
    radius=number(1005,tool.get('radius') if tool is not None else raw.get(1005))
    if d<=0 or radius<0 or pct<=0 or depth<0:raise ValueError('轮廓刀具或步距数值无效')
    # UF 336 can be zero on a single level. Do not call that a measured depth.
    # Never use the full diameter for rounded, tapered or unidentified tools.
    if (not depth or radius or any(raw.get(i)!=0 for i in (1003,1004,1008))
            or tool is not None and tool.get('kind')!='flat'):return {}
    return dict(stepdown=depth,stepover=d*pct/100.,stepover_percent=pct,profile_depth_mode=depth_mode)


def bound_snapshot(b,cc,op,nx):
    """Read committed profile drivers. Old receipts retain the raw distance snapshot."""
    q=snapshot(b,cc)
    if type(b).__name__!='VolumeBased25DMillingOperationBuilder':return q
    if b.BndStepover.StepoverType==nx.CAM.StepoverBuilder.StepoverTypes.Constant:return q
    q['inactive_distance_mm']=q.pop('stepover')
    q['stepover']=None
    if (b.CutPattern.CutPattern==nx.CAM.CutPatternBuilder.Types.Profile
            and b.BndStepover.StepoverType==nx.CAM.StepoverBuilder.StepoverTypes.PercentToolFlat):
        uf=nx.UF.UFSession.GetUFSession().Param
        raw={i:uf.AskIntValue(op.Tag,i) for i in (300,270,7390)}
        raw.update({i:uf.AskDoubleValue(op.Tag,i) for i in (1000,1003,1004,1005,1008,336,273)})
        steps=profile_steps(b,nx,raw)
        if steps:
            steps.pop('stepdown')  # already reported as depth_per_cut
            q.update(steps)
    return q


def pin_finish_tolerance(cp):
    """Keep native quarter arcs stable on enclosed side-access jobs."""
    t=cp.Tolerances
    values=[min(.001,float(v)) for v in (t.Value0,t.Value1)]
    if min(values)<=0:raise ValueError('底侧精修公差无效')
    t.InheritanceStatus=False
    t.Value0,t.Value1=values
    return values


def slot_wall_start(info,item):
    """Choose the same straight flank under face reordering or a fresh NX session."""
    d=item['dimensions']
    tags=d['side_face_tags']
    floor=d.get('seed_face_tags',[]) if item.get('kind')=='capsule_slot' else []
    if (len(set(tags))!=4 or len(tags)!=4 or len(item['face_tags'])!=4+len(floor)
            or set(tags).intersection(floor) or set(tags).union(floor)!=set(item['face_tags'])):
        raise ValueError('腰槽的两直壁与两圆弧未核实')
    if item.get('kind')=='capsule_slot':
        if (len(floor)!=1 or info[floor[0]]['uf_type']!=22
                or not math.isclose(info[floor[0]]['normal'][2],1.,abs_tol=1.e-6)):
            raise ValueError('盲腰槽底面不唯一或方向不符')
        low,high=info[floor[0]]['bounds'][2::3]
        if not math.isfinite(low) or not math.isclose(low,high,abs_tol=1.e-6):
            raise ValueError('盲腰槽底面范围不符')
    planes=[info[t] for t in tags if info[t]['uf_type']==22]
    arcs=[info[t] for t in tags if info[t]['uf_type']==16]
    width=d['width_mm'];length=d['length_mm'];depth=d['depth_mm']
    if (len(planes)!=2 or len(arcs)!=2 or not 0<width<length or not depth>0
            or not all(math.isfinite(x) for x in (width,length,depth))):
        raise ValueError('贯通腰槽几何不完整')
    anchors=[]
    for face in planes:
        x,y,z,X,Y,Z=face['bounds']
        if (not all(math.isfinite(a) for a in (x,y,z,X,Y,Z,*face['normal']))
                or abs(face['normal'][2])>1.e-6 or X<x or Y<y or abs(Z-z-depth)>1.e-4
                or abs(math.hypot(X-x,Y-y)+width-length)>1.e-4):
            raise ValueError('贯通腰槽直壁跨度或方向不符')
        if floor and abs(low-z)>1.e-4:raise ValueError('盲腰槽底面与直壁不相接')
        anchors.append([(x+X)/2,(y+Y)/2,z])
    a,b=anchors
    if (abs(a[2]-b[2])>1.e-4 or abs(math.dist(a,b)-width)>1.e-4
            or math.dist(planes[0]['normal'],[-v for v in planes[1]['normal']])>1.e-5
            or any(not math.isfinite(f['radius']) or abs(f['radius']*2-width)>1.e-4 for f in arcs)):
        raise ValueError('贯通腰槽圆弧或相对直壁不符')
    return min(anchors,key=lambda p:(round(p[1],6),round(p[0],6)))


def verify_entry(builder,ev):
    if 'start_point' not in ev:return
    if ev.get('exact_slot') and not builder.UseExactPositioning:
        raise ValueError('盲腰槽未保持精确定位 '+ev.get('name',''))
    points=builder.NonCuttingBuilder.GetRegionStartPoints()
    if len(points)==1:
        p=points[0].Coordinates
        if math.dist([p.X,p.Y,p.Z],ev['start_point'])<=1.e-7:return
    raise ValueError('区域进刀点回读不一致 '+ev.get('name',''))


def verify_finish_tolerance(builder,ev):
    verify_entry(builder,ev)
    if 'finish_tolerance_mm' in ev:
        if not builder.UseExactPositioning:
            raise ValueError('底侧精修未使用 NX 精确定位')
        if 'start_point' not in ev:raise ValueError('底侧精修进刀点缺失')
        t=builder.CutParameters.Tolerances
        if t.InheritanceStatus or math.dist([t.Value0,t.Value1],ev['finish_tolerance_mm'])>1.e-9:
            raise ValueError('底侧精修公差回读不一致')


def configure(ctx,nx,item,stage,ev):
    import complex_cam as cc
    setup=ctx['setup'];oc=setup.CAMOperationCollection;cam=nx.CAM;part=ctx['part'];c=ctx['cfg']
    name=ev['name'];t=ctx['tools'][ev['tool']]
    f=stage['parameter_source'];d=item['dimensions']
    rough=f['process_type']=='301'and f['area_face_type']=='0'
    if not rough and (f['process_type']!='503' or f['area_face_type'] not in ('2','3')):raise ValueError('requires qualified floor or walls')
    walls=f['area_face_type']=='2'
    tags=d['side_face_tags'] if walls else d['seed_face_tags']
    if not tags or not set(tags)<=set(item['face_tags']):raise ValueError('missing walls')
    if not walls and (len(tags)!=1 or ctx['info'][tags[0]]['normal'][2]<.99999):raise ValueError('ambiguous floor')
    if rough:
        if float(f['top_offset']) or float(f['bottom_offset']):raise ValueError('unsupported level shift')
        # Exclude external stock walls extending below this specific pocket.
        z=ctx['info'][tags[0]]['bounds'][5]
        tags=tags+[k for k in d['side_face_tags'] if ctx['info'][k]['bounds'][2]>=z-.00001]
        if not set(tags)<=set(item['face_tags']):raise ValueError('ambiguous wall')
    op=oc.Create(ctx['program'],ctx['method'],t,ctx['wp'],f['template'],f['subtype'],cam.OperationCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([op],False,False)
    ev.update(geom_tags=tags,builder=stage['nx_builder'])
    for k,v in [('TABLE',stage['csv_sha256']),('LINE',str(stage['line'])),('HASH',stage['row_sha256']),
               ('TEMPLATE',stage['native_sha256']),('FEATURE',item['feature_id']),('TOOL',ev['tool'])]:
        op.SetUserAttribute(('XC_PARENT_' if ev.get('derived_from') else 'XC_CSV_')+k,-1,v,nx.Update.Option.Now)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        if type(b).__name__!=stage['nx_builder']:raise ValueError('wrong builder')
        import WorkbenchCsvMilling as milling
        milling.inherit_registers(b)
        ev['prior']=snapshot(b,cc)
        if not rough and b.BndStepover.StepoverType!=cam.StepoverBuilder.StepoverTypes.Constant:
            # No committed UF witness yet. Preserve the inactive distance only as raw input.
            prior=ev['prior']
            prior['inactive_distance_mm']=prior.pop('stepover')
            prior['stepover']=None
        cc._core._geometry_binding(b,'PartGeometry',[ctx['body']])
        geom='WallGeometry' if walls else 'CutAreaGeometry'
        cc._core._geometry(b,geom,[ctx['faces'][k]for k in tags],0.,c['tolerance'])
        if rough:
            import xc_strategy_fields as xf
            uf=nx.UF.UFSession.GetUFSession()
            mode=dict(operation_type=0x104,stepover_type=int(uf.Param.AskIntValue(op.Tag,270)),
                      source=dict(native_class=type(op).__name__,tag=op.Tag))
            if type(op).__name__!='CavityMilling':raise ValueError('wrong operation')
            params=ev['consumer']=xf.resolve_frame_fields(f,native_mode=mode,
                source=dict(hash=stage['row_sha256'],line=stage['line']))
            if not params['ok'] or set(w['field'] for w in params['writes'])!={'side_stock','floor_stock'}:raise ValueError('source consumer')
            b.ToolAxisFix.ToolAxisType=cam.ToolAxisFixed.Types.Fixed
            b.ToolAxisFix.Vector=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
            top=part.Planes.CreatePlane(nx.Point3d(0.,0.,ctx['bounds'][5]+c['stock_top']),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
            b.CutLevel.RangeType=cam.CutLevel.RangeTypes.Automatic
            b.CutLevel.SetTopGeometry(top)
        elif not walls:b.Geometry.AutoWallSelection=True
        else:b.Geometry.AutoWallSelection=False
        cp=b.CutParameters
        writes={}
        if ev.get('derived_from'):
            if rough or f['process_type']!='503':raise ValueError('仅从已验证的底侧工序派生精修')
            if walls and item['kind']=='capsule_slot':
                if len(tags)!=4 or len(d['seed_face_tags'])!=1 or float(f['bottom_offset'])!=0.:
                    raise ValueError('盲腰槽需核对侧壁和底部深度')
                ev['blind_slot']=dict(walls=list(tags),floor=d['seed_face_tags'][0])
                f=dict(f,side_stock='0',floor_stock='0')
            elif walls and item['kind']=='through_capsule_slot' and ev.get('open_slot'):
                if not ev['open_slot']['passed'] or float(f['bottom_offset'])!=0.:
                    raise ValueError('贯通腰槽精加工出口深度无效')
                f=dict(f,side_stock='0',floor_stock='0')
            elif walls:
                if item['kind']!='through_capsule_slot' or not ev.get('blocked_slot'):
                    raise ValueError('无通槽出口受阻证据')
                f=dict(f,side_stock='0',floor_stock='0',bottom_offset='0.20')
            else:
                f=dict(f,side_stock='0',floor_stock='0')
        for k,obj,attr in [('side_stock',cp,'WallStock'),('floor_stock',cp,'FloorStock'),
                          ('top_offset',b,'TopOffset'),('bottom_offset',b,'ZDepthOffset'),('depth_per_cut',b,'DepthPerCut')]:
            value=float(f[k])
            if value==(-2. if k=='depth_per_cut' else -200.):continue
            if rough and k in ('top_offset','bottom_offset'):continue
            if rough and k=='side_stock':
                cc._core._length_value(cp,'PartStock',value,cam)
                writes['part_stock']=value
            if k=='floor_stock':cp.FloorSameAsPartStock=False
            cc._core._length_value(obj,attr,value,cam)
            writes[k]=value
        for k,attr in [('spindle_rpm','SpindleRpmBuilder'),('cut_feed','FeedCutBuilder')]:
            value=float(f[k])
            if value==-1.:continue
            if not value>0:raise ValueError('unverified tool process')
            if k=='spindle_rpm':b.FeedsBuilder.SpindleRpmToggle=1
            else:b.FeedsBuilder.FeedCutBuilder.Unit=cam.FeedRateUnit.PerMinute
            cc._core._value(b.FeedsBuilder,attr,value);writes[k]=value
        if float(f['stepover'])!=-1.:raise ValueError('unverified step')
        ev['writes']=writes
        if (ctx.get('closed_side') and not rough and not walls and item['kind']=='rounded_rectangular_pocket'
                and cp.WallStock.Value<=.1):
            # Exact positioning prevents NX from subdividing the same corner
            # differently after the UI part is saved and loaded in batch.
            b.UseExactPositioning=True
            ev['finish_tolerance_mm']=pin_finish_tolerance(cp)
        plane=part.Planes.CreatePlane(nx.Point3d(0.,0.,ctx['bounds'][5]+c['stock_top']+c['clearance']),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
        nc=b.NonCuttingBuilder;nc.ClearanceBuilder.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
        nc.ClearanceBuilder.PlaneXform=plane
        if (ctx.get('region_schedule') and (not ctx.get('side_openings') or ctx.get('closed_side'))
                and not rough and not walls and
                item['kind']=='rounded_rectangular_pocket' and b.CutParameters.WallStock.Value<=.1):
            # Equal straight walls can exchange their automatic lead after a reload.
            # Pin the entry to the midpoint of the long straight side in part coordinates.
            x,y,z,X,Y,_=ctx['info'][tags[0]]['bounds']
            start=[(x+X)/2,y,z] if X-x>=Y-y else [x,(y+Y)/2,z]
            pt=part.Points.CreatePoint(nx.Point3d(*start))
            pt.Blank()
            nc.SetRegionStartPoints([pt])
            ev['start_point']=start
        if ctx.get('region_schedule') and walls and item['kind'] in ('through_capsule_slot','capsule_slot'):
            if item['kind']=='capsule_slot':
                b.UseExactPositioning=True
                ev['exact_slot']=True
            # The default auto seed can switch to the opposite wall even when
            # cutting length, tool and phase status all remain unchanged.
            start=slot_wall_start(ctx['info'],item)
            pt=part.Points.CreatePoint(nx.Point3d(*start))
            pt.Blank()
            nc.SetRegionStartPoints([pt])
            ev['start_point']=start
        nc.InitialType=cam.NcmPlanarBuilder.InitialTypes.Clearance
        nc.FinalType=cam.NcmPlanarBuilder.FinalTypes.Clearance
        if rough:
            nc.TransferBetweenRegionsBuilder.Type=cam.NcmTransfer.TransferTypes.Clearance
            nc.CollisionCheck=True
            nc.TransferWithinLevelsType=cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance
        cc._core._geometry_binding(b,'CheckGeometry',ctx['fixtures'])
        import WorkbenchFeedDrive as drive
        proof=drive.nominal(ctx,nx,b,op,ev['tool'])
        cc._core._commit(b)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        drive.verify_nominal(b,nx,t,op,proof)
        milling.check_registers(b,t,nx)
        verify_finish_tolerance(b,ev)
        readback=ev['actual']=bound_snapshot(b,cc,op,nx)
        if not (readback['spindle_rpm']>0 and readback['cut_feed']>0):raise ValueError('no feed/speed')
        if rough:
            for k in ('depth_per_cut','spindle_rpm','cut_feed','stepover','level_step','pattern','step_type','level_type'):
                if ev['prior'][k]!=readback[k]:raise ValueError('preserved parameter changed '+k)
        if set(readback['walls'if walls else 'area'])!=set(tags) or set(readback['part'])!={ctx['body'].Tag}:raise ValueError('region readback')
        if any(not abs(readback[k]-v)<1.e-5 for k,v in writes.items()):raise ValueError('written value mismatch')
    if op.GetParent(cam.CAMSetup.View.MachineTool).Tag!=t.Tag:raise ValueError('tool mismatch')
    return op


# Batch simulation scope only. Expand by an explicit source hash after NX qualification.
V9=frozenset(('b19165493e70655fbc41ce6a45a85a7ffd6d9cae22f0e1e9b8aa3d026ba9c33c',
              '632bfdbd2002cfd39c647e3eabb839ed1ba09b0619340532ff3fa98dfcbb0b45',
              '84d1ff0fc91cfc02aa23e634501edfe87ad5b91c6f232a7fe18d45efd3e4ff2a',
              '2c249308bae165221c5e9b6b7e50a5caf3c0941029f9d5f851c218f9520888a7'))

# Original steel and aluminium frame tables refer to FBSJ v6, without the v9 suffix.
# Never cross-bind a library that happens to have the same cutter names.
FBSJ6=p4.FBSJ6
FRAME6=frozenset((
    '0a05dbef724bb5aae73d10ce02cd1e2031a58143a85966206bfca20f735ed5a1',
    '82dd60aca40378fe877dd932272546262619326e07fdd7a5f86ef56ea92b8a01',
    '1e779804da638df572c518587114bd01c74dd2cfebf2778316473ab5ba4b8fa1',
    '711c27ff923447c03e8d05b550ca4a763386dbc60f824f0620a7cbe09794846b'))

def matched_frame(lookup,r):
    import WorkbenchCsvPocket as pocket
    digest=r['source']['sha256']
    if ('derived_from' in r or any('derived_from' in s for s in r.get('stages',())) or
            (digest in V9|FRAME6 and not r.get('transfer_required')
             and lookup.get('tool_library',{}).get('sha256')!=pocket.TABLES[digest])):return False
    if r.get('transfer_required') and not all('equivalent' in a for a in r['stages']):return False
    if r.get('level') not in ('P1','P2','P3'):return False
    if digest in V9 or r.get('level')=='P3' or r.get('transfer_required'):
        return (digest in V9|FRAME6 and bool(r['stages']) and all(
            s.get('unique_tool') is True and s.get('nx_subtype') is True and s.get('csv_sha256')==digest
            and s.get('row_sha256') and s.get('native_sha256')
            and (digest in V9 or 'equivalent' in s or lookup['tool_library']['sha256']==FBSJ6)
            for s in r['stages']))
    return (digest in FRAME6 and bool(r.get('stages')) and r.get('level')in ('P1','P2')
            and lookup.get('tool_library',{}).get('sha256')==FBSJ6
            and all(a.get('csv_sha256')==digest and a.get('unique_tool') and a.get('nx_subtype')
                    for a in r['stages']))

def narrow_slot(r):
    if r.get('kind')!='through_slot' or r.get('state')!='csv' or len(r.get('stages',[]))!=1:return False
    a=r['stages'][0]
    d=r['dimensions']
    return (r['source']['sha256']=='2c249308bae165221c5e9b6b7e50a5caf3c0941029f9d5f851c218f9520888a7'
            and a['line']==1208 and a['row_sha256']=='2a1317b76bc5ffd18c4a40a2e48df0e10b12a47a944bbedf830fa60d84a572f5'
            and len(set(r['face_tags']))==4 and set(r['face_tags'])==set(d['side_face_tags'])==set(d['seed_face_tags'])
            and d['width_mm']>10. and d['depth_mm']>0. and d.get('entry_face_tag') and bool(d.get('exit_face_tag')))

def _preview_issue(r,*,execution=False):
    """Prevent a truncated sequence from appearing ready in a cached preview."""
    src=r.get('source') or {}
    stages=r.get('stages') or []
    if any('derived_from' in q for q in (r,src,*stages)):return '派生工序不能替代原表工序'
    lines=[q.get('line') for q in stages]
    if not lines:return '原表工序链缺失'
    primary=r.get('level')!='P3'
    if primary and r.get('base_lines') and r['base_lines']!=lines:
        return '原表工序缺失或错序，应为 '+','.join(map(str,r['base_lines']))
    if execution and primary and r.get('kind') in ('stepped_through_bore','countersunk_through_bore'):
        import WorkbenchCsvBores as bores
        h=src.get('sha256');block=src.get('line')
        if (block in bores.cycles.drills.GROUPS.get(h,{}) or
                (h==bores.cycles.TABLE or h in bores.pilot.TABLES) and block in bores.PAIRS[h][2]):
            if not bores.eligible(r):return '原孔工序链、参数或刀具与已核实的原表块不符'
    if 'ranked_plans' in r or execution and not primary:
        winners=[p for p in r.get('ranked_plans',()) if p.get('selected') is True]
        identity=dict(level=r['level'],sha256=src.get('sha256'),line=src.get('line'),
                      lines=lines,tools=[a.get('tool') for a in stages])
        if (len(winners)!=1 or any(winners[0].get(k)!=v for k,v in identity.items())
                or not primary and winners[0].get('eligible') is not True):
            return '原表工序链与所选候选不符'
    return ''


def selection(lookup):
    return [r for r in _selection(lookup) if not _preview_issue(r)]


def _selection(lookup):
    import WorkbenchCsvMilling as milling
    import WorkbenchCsvExterior as exterior
    import WorkbenchCsvChamfer as chamfer
    import WorkbenchCsvPocket as pocket
    import WorkbenchCsvBores as bores
    holes=bores.sequence(lookup)
    if holes:return holes
    if any(r['kind']=='through_slot' for r in lookup['items']):
        mixed=[r for r in lookup['items'] if bores.cycles.drills.ream.mixed_row(r)]
    else:mixed=[]
    closed=[r for r in lookup['items'] if pocket.eligible(lookup,r)]
    if closed and len(closed)+1==len(lookup['items']) and any(t['kind']=='exterior' and t.get('state')=='reference' for t in lookup['items']):return closed
    extra=[r for r in lookup['items'] if exterior.eligible(lookup,r) or chamfer.eligible(lookup,r)]
    extra+=[r for r in lookup['items'] if lookup.get('tool_library',{}).get('sha256')==milling.LIBRARY and milling.eligible(r)]
    return extra+mixed+[r for r in lookup['items'] if r.get('state')=='csv' and r.get('stages') and
            matched_frame(lookup,r) and (r['kind'] in ('open_pocket','rounded_rectangular_pocket','capsule_slot','through_capsule_slot') or narrow_slot(r))
            and all((a.get('process_type'),a.get('nx_builder')) in (
                ('301','CavityMillingBuilder'),('503','VolumeBased25DMillingOperationBuilder')) for a in r['stages'])]

def pending(lookup):
    """Count every unqualified CSV sequence once, preserving source rows and reason."""
    ready={id(r) for r in selection(lookup)}
    records=[]
    for r in lookup['items']:
        if r.get('state')!='csv' or id(r) in ready:continue
        issue=_preview_issue(r)
        reasons=[issue] if issue else []
        stages=r.get('stages') or []
        for a in stages:
            f=a.get('parameter_source',{})
            kind=a.get('process_type')
            prefix='第 %d 行 '%a['line']
            if not a.get('nx_builder'):reasons.append(prefix+'未验证原生类型')
            if kind=='12':
                drill=a.get('drill_candidate',{})
                if drill.get('below_segment_depth'):
                    reasons.append(prefix+'刃长 %g mm 小于孔深 %g mm'%(drill['flute_mm'],drill['segment_depth_mm']))
                if r.get('kind')=='cone_bottom_bore' and float(f.get('floor_stock') or 0.)<0.:
                    reasons.append(prefix+'锥底孔底余量为负，需核对实际钻尖深度')
            if kind in ('17','18') and abs(float(f.get('side_stock') or 0.))>0:
                reasons.append(prefix+'孔口倒角需核对模型、图纸和过切结果')
            if kind in ('15','16'):
                cutter='丝锥' if kind=='15' else '螺纹铣刀'
                reasons.append(prefix+(cutter+'规格、有效牙深和退刀空间未验证' if r.get('thread_data') else '缺少螺纹标注'))
        if not reasons:reasons.append('原表工序组合或加工区域尚未通过 NX 验证')
        records.append(dict(feature_id=r['feature_id'],kind=r['kind'],csv_sha256=r['source']['sha256'],
                            lines=[a['line'] for a in stages],reasons=reasons))
    return records

def optimize_pockets(plan,rows):
    """Reorder disjoint wide pockets as whole chains, keeping entry and exit fixed.
    The distance is a centre-to-centre estimate; it never replaces native motion verification.
    """
    import itertools,WorkbenchCsvPocket as pocket
    if not 4<=len(rows)<=8:return rows
    if any(r.get('kind')!='rounded_rectangular_pocket' or
           not pocket.wide_line(r['source']['sha256'],r['source']['line']) for r in rows):return rows
    q=plan['process_lookup']
    if len(q['items'])!=len(rows)+1 or len({r['level'] for r in rows})!=1:return rows
    if not pocket.independent(plan):return rows
    if not all(any(r is a for a in q['items']) for r in rows) or len({r['feature_id'] for r in rows})!=len(rows):return rows
    faces={f['tag']:f for f in plan['analysis']['faces']}
    boxes=[faces[r['dimensions']['seed_face_tags'][0]]['bounds']for r in rows]
    for a,b in itertools.combinations(boxes,2):
        if not any(a[k+3]<b[k]-1.e-6 or b[k+3]<a[k]-1.e-6 for k in (0,1)):return rows
    xy=[((x+X)/2,(y+Y)/2)for x,y,z,X,Y,Z in boxes]
    cutters=[tuple(pocket.uid(a)for a in r['stages'])for r in rows]
    def score(idx):
        edges=list(zip(idx,idx[1:]))
        return (sum(cutters[i][-1]!=cutters[j][0] for i,j in edges),
                round(sum(math.dist(xy[i],xy[j])for i,j in edges),6),idx)
    n=len(rows)
    best=min(((0,)+middle+(n-1,)for middle in itertools.permutations(range(1,n-1))),key=score)
    return [rows[i]for i in best]

def ordered(plan):
    # NX tags vary across processes. Process the geometric regions in a stable
    # sequence, preserving every original row order within each region.
    rows=selection(plan['process_lookup'])
    info={v['tag']:v for v in plan['analysis']['faces']}
    def key(r):
        def face(tag):
            x=info[tag]
            return (x['uf_type'], *(round(v,6) for k in ('bounds','point','direction')for v in x[k]))
        return (r['kind']!='exterior',r['level'],sorted(face(t) for t in r['dimensions'].get('seed_face_tags',r['face_tags'])),
                sorted(face(t) for t in r['face_tags']),r['source']['sha256'],r['source']['line'])
    rows.sort(key=key)
    if any(key(a)==key(b) for a,b in zip(rows,rows[1:])):raise ValueError('重复框槽工艺与区域')
    import WorkbenchStrategy as strategy
    return strategy.optimize_chains(optimize_pockets(plan,rows),info)

def _execution_resources(plan):
    bound=plan['workbench_binding']['resources']
    if (plan['process_lookup']['tool_library']!=bound['tool_library']
            or plan.get('template_inventory',{}).get('library_sha256',bound['tool_library']['sha256'])!=bound['tool_library']['sha256']
            or plan['config'].get('automatic_sources',bound)!=bound):
        raise ValueError('所选模板或刀库与匹配时的来源不符')
    return bound


def _execution_catalog(plan):
    """Re-index the explicit files, including their origins, before any NX registration."""
    import WorkbenchMatch as match,xc_part_process_config as cfg
    return match.catalog(cfg,_execution_resources(plan))[0]


def _execution_chain(plan,role,r,data):
    """Validate every occurrence, including repeated chains in a cached table."""
    import WorkbenchCsv as cv
    src=r['source'];stages=r['stages']
    key=role,src['sha256']
    bound=plan['workbench_binding']['resources'].get(role)
    if key not in data or not bound or r.get('state')!='csv' or r.get('level') not in ('P1','P2','P3'):
        raise ValueError('缺少所选原表或工序不是原行')
    issue=_preview_issue(r,execution=True)
    if issue:raise ValueError(issue)
    meta,table=data[key]
    primary=r['level']!='P3'
    if (primary!=(bound['sha256']==src['sha256']) or Path(src['path'])!=Path(meta['path'])
            or (primary and Path(bound['path'])!=Path(meta['path']))):
        raise ValueError('原表路径或选择与预览不符')
    cv.validate_chain(role,table,src['line'],stages,kind=r['kind'])
    if role=='frame' and primary:
        matches=[q for q in plan['template_matches'] if q['feature_id']==r['feature_id']]
        if (len(matches)!=1 or matches[0].get('role')!='frame' or matches[0].get('status')!='matched'
                or matches[0].get('block_line')!=src['line'] or matches[0].get('source')!=bound
                or matches[0]['kind']!=r['kind'] or matches[0]['face_tags']!=r['face_tags']
                or [(q['line'],q.get('row_sha256')) for q in matches[0]['rows']]!=
                   [(a['line'],a['row_sha256']) for a in stages]):
            raise ValueError('框槽原始匹配与待执行工序链不符')
    return meta,table


def _cycle_reach(raw,a):
    """Use the axial value consumed by the native adapter for this very row."""
    import WorkbenchCsvCycles as cycles
    if cycles.drills.bm.row(a) and a['process_type'] in ('13','18'):
        reach=raw['depth'] if a['process_type']=='13' else float(a['parameter_source']['bottom_offset'])+.3
    elif a['process_type']=='18':
        # cycles.chamfer sets its bottom plane at center Z minus this offset.
        reach=abs(float(a['parameter_source']['bottom_offset']))
    else:
        reach=cycles.target(raw,a)['depth']
    if not math.isfinite(reach) or reach<=0:raise ValueError('孔工序原行未给出有效深度')
    return reach


def _resolve_sources(plan):
    """Finish the entire original row and cutter proof before registering any NX template."""
    import WorkbenchCsvTools as ct,WorkbenchCsv as cv,WorkbenchMatch as match,xc_part_process_config as cfg
    lookup=plan['process_lookup']
    import WorkbenchCsvMilling as milling
    if any(r.get('state')=='csv' for r in lookup['items']):_execution_resources(plan)
    for r in lookup['items']:
        if r.get('state')=='csv':
            issue=_preview_issue(r,execution=True)
            if issue:raise ValueError(r['feature_id']+' '+issue)
    rows=ordered(plan)
    if not rows:return [],{},[]
    data=_execution_catalog(plan)
    import WorkbenchCsvPocket as pocket
    import WorkbenchCsvBores as bores
    standalone=pocket.independent(plan)
    drilling=bores.independent(plan)
    if bores.sequence(lookup):
        match._plate_binding(plan,rows)
        bores.check_plate(plan,rows)
        bores.confirm(plan)
        bound=plan['workbench_binding']['resources']
        if 'shape' not in bound and bound['hole']['sha256']==bores.cycles.TABLE:
            match._check_net_hole_top(plan,bound,lookup['items'])
    if any(a['process_type']=='303' for r in rows for a in r['stages']):pocket.validate_volume(plan,rows)
    reg=json.loads((Path(cfg.__file__).parent/'reports/xc534_native_templates.json').read_bytes())
    ref=lookup['tool_library']
    library=ct.Library(ref)
    import WorkbenchStrategy as strategy
    mapping=strategy.CutterMap(cfg,ref)
    source={}
    checked={}
    registrations=[]
    db=cv.native_map()
    for r in rows:
        h=r['source']['sha256']
        import WorkbenchCsvExterior as exterior
        import WorkbenchCsvChamfer as chamfer
        edge=chamfer.eligible(lookup,r)
        outer=exterior.eligible(lookup,r)
        if edge:
            if len(rows)!=1 or len(lookup['items'])!=1 or chamfer.checked(plan,plan['workbench_binding']['resources'],r)['target']!=r['face_tags']:
                raise ValueError('原表倒角区域不能与未验证工序混合')
        if outer:
            specs=exterior.staged(plan,r)
            if set(r['face_tags'])!=set(specs[0]['shape_template']['rectangle']['outer_plane_tags']):
                raise ValueError('外形面与所选工件不符')
        mixed=not drilling and bores.cycles.drills.ream.mixed_row(r)
        if mixed:
            item,=[m for m in plan['template_matches'] if m['feature_id']==r['feature_id']]
            dk=bores.cycles.drills
            c=dk.candidate(plan,item,plan['workbench_binding']['resources']['hole'])
            if (not dk.ream.mixed(plan,item) or c['source']['line']!=435 or r['dimensions']!=item['descriptor']
                    or item['face_tags']!=r['face_tags'] or ref['sha256']!=dk.ream.LIBRARIES[h]):
                raise ValueError('混合件铰孔区域或刀库不符')
        role='hole' if mixed else 'shape' if edge or outer or h==milling.SURFACE else 'hole' if h in milling.HOLE_TABLES or (drilling and h in bores.PAIRS) else 'frame'
        cycle=mixed or drilling and (h in bores.cycles.PAIRS or bores.cycles.drills.group(r))
        reach=None if cycle else plan['analysis']['size'][2] if edge else plan['analysis']['size'][2]+plan['config']['stock_top'] if outer else r['dimensions']['depth_mm'] if role=='frame' else milling.valid_geometry(r,{q['tag']:q for q in plan['analysis']['faces']})
        if narrow_slot(r):
            info={q['tag']:q for q in plan['analysis']['faces']}
            walls=[info[x]for x in r['face_tags']]
            d=r['dimensions']
            top=info[d['entry_face_tag']];bottom=info[d['exit_face_tag']]
            if (top['normal'][2]<.99999 or bottom['normal'][2]>-.99999 or
                any(a['uf_type']!=22 or abs(a['normal'][2])>.00001 or abs(a['bounds'][5]-top['bounds'][5])>.00001 or
                     abs(a['bounds'][2]-bottom['bounds'][2])>.00001 for a in walls)):
                raise ValueError('贯通槽入口、出口或侧壁不连续')
        meta,table=_execution_chain(plan,role,r,data)
        if role=='hole' and (r['kind'] in ('countersunk_through_bore','stepped_through_bore')
                            or h==bores.cycles.DEMO and r['kind']=='through_bore'
                            or drilling and not cycle and h not in bores.MIXED and r['kind']=='blind_bore'):
            item,=[m for m in plan['template_matches'] if m['feature_id']==r['feature_id']]
            match._hole_origin(plan,item,plan['workbench_binding']['resources']['hole'],table,r['source']['line'],library)
        transfer=role=='frame' and h in V9|FRAME6 and meta['library']!=Path(ref['path']).stem
        if role=='frame' and h in V9|FRAME6 and not transfer and ref['sha256']!=pocket.TABLES[h]:
            raise ValueError('同名刀库与原表指定的刀库摘要不符')
        if (role=='frame' and r['level']=='P3' and
            match.compatible(meta,plan['workbench_binding']['resources'],lookup.get('context',{})) not in ('','刀库不同')):
            raise ValueError('材料或夹具条件不符')
        if transfer:
            for stage in r['stages']:
                if stage.get('equivalent')!=mapping.bind(meta,stage['tool'],r['dimensions']):
                    raise ValueError('跨库刀具身份或尺寸变化')
        elif any('equivalent'in s for s in r['stages']):raise ValueError('意外跨库映射')
        if (role,h) not in checked:
            main=(role=='frame' and standalone and (h,meta['library']) in (
                (pocket.MAIN_TABLE,'产品加工刀库'),(pocket.slot.TABLE,'MSaaa'))
                and pocket.confirm_main(plan))
            if drilling and role=='hole' and (h==bores.OVERRIDE or h in bores.pilot.TABLES) and meta['library']=='铝-自动钻孔刀库':
                main=bores.confirm(plan)
            if not transfer and not main and meta['library'] and meta['library']!=Path(ref['path']).stem:
                raise ValueError('声明刀库或表路径与选择不符')
            checked[role,h]=cv.validate_rows(meta,table,match.checked(meta))
        raw=bores.cycles.segment(plan,r) if cycle else None
        for a in r['stages']:
            key=a['template']
            file=str(Path(cfg.__file__).resolve().parent/reg[key]['source'])
            row=checked[role,h][a['line']]
            src=row['source']
            if (src['row_sha256']!=a['row_sha256'] or a['csv_sha256']!=h or
                row['fields']!=a['parameter_source'] or row['fields']['tool_name']!=a['tool'] or row['fields']['name']!=a['title'] or
                cv.native_key(row)!=(key,a['subtype']) or
                row['fields']['process_type']!=a['process_type'] or (src.get('block_line') or src['line'])!=(a['line'] if outer or edge else r['source']['line']) or
                db[key,a['subtype']]['builder']!=a['nx_builder'] or db[key,a['subtype']]['sha256']!=a['native_sha256'] or
                qc.sha(file)!=a['native_sha256']):raise ValueError('原表、原工序或来源不符 '+str(a['line']))
            registrations.append((key,a['subtype'],file,a['native_sha256']))
            t=bores.cycles.source(row,a,r,library,ref) if cycle else library.read(a.get('equivalent',{}).get('target_name',a['tool']))
            if transfer and t['selected_id']!=a['equivalent']['target']:raise ValueError('等效刀来源不符')
            family=t.get('sourcekind')==('ball' if role=='shape' and not outer else 'flat')
            if edge:
                bevel=a['process_type']=='603'
                family=(t.get('chamfer',{}).get('ok') if bevel else t.get('sourcekind')=='flat') and t['selected_id']==chamfer.uid(a)
                if a['process_type']=='605':
                    import WorkbenchCsvSlope as slope
                    import WorkbenchCsvIpw as ipw
                    ball=a['csv_sha256']==ipw.HASH and a['line'] in (33,34)
                    family=(t.get('sourcekind')=='ball' if ball else slope.tool(a,t)) and t['selected_id']==chamfer.uid(a)
                reach=1.5 if bevel else plan['analysis']['size'][2]+max(0.,-float(a['parameter_source']['bottom_offset']))
            if standalone:
                if t['selected_id']!=pocket.uid(a):raise ValueError('型腔用刀与所选刀库不符')
                if h==pocket.slot.TABLE:
                    reach+=float(a['parameter_source']['bottom_offset'])
                elif a['process_type']=='303':
                    refid=pocket.reference(r,a)
                    if not any(item['selected_id']==refid for item in source.values()):raise ValueError('清角参考刀缺失')
            if cycle:
                reach=_cycle_reach(raw,a)
                family=bool(t['selected_id']==bores.uid(a) and t['dimensions_mm']['FL']>=reach)
            if drilling and t['selected_id']!=bores.uid(a):raise ValueError('孔模板刀具指纹不符')
            if t['reasons'] or not family or t['dimensions_mm']['FL']<reach:
                raise ValueError('原刀具未通过检查')
            source[t['selected_id'] if cycle or transfer else a['tool']]=t
    return rows,source,registrations


def resolve(plan,nx):
    rows,source,registrations=_resolve_sources(plan)
    if not rows:return [],{}
    from WorkbenchCurrent import allowed
    if not allowed(nx):raise ValueError("原表仅支持试算副本或当前工程生成")
    cs=nx.Session.GetSession().CAMSession
    for key,subtype,file,digest in dict.fromkeys(registrations):
        if qc.sha(file)!=digest:raise ValueError('原生模板在核对后发生变化')
        if key not in cs.GetTemplateTypes():cs.AddTemplateType(file)
        if subtype not in cs.GetTemplateSubtypes(key,nx.CAM.CAMSession.ObjectSubtype.Operation):
            raise ValueError('NX 中未注册的源工序')
    return rows,source

def zone(it,info):
    """Return bounded walls and keep exterior face IDs available in the global IPW comparison."""
    if it['kind']!='open_pocket':return list(it['face_tags']),[]
    d=it['dimensions']
    floor,=d['seed_face_tags']
    plane=info[floor]
    lo=plane['bounds'][5]
    if plane['uf_type']!=22 or plane['normal'][2]<.99999:raise ValueError('not an XY floor')
    ext=[k for k in d['side_face_tags'] if info[k]['bounds'][2]<lo-.00001 and info[k]['bounds'][5]<=lo+.00001]
    for k in d['side_face_tags']:
        if k in ext:continue
        v=info[k]
        if v['uf_type']!=22 or abs(v['normal'][2])>.00001:continue
        b=v['bounds']
        if b[2]>=lo-.00001:continue
        for i in (0,1):
            j=0 if v['normal'][i]>.99999 else 3 if v['normal'][i]<-.99999 else None
            if j is not None and abs(b[i]-plane['bounds'][3-j+i])<.00001 and abs(b[i]-b[3+i])<.00001:
                ext.append(k)
                break
    if not set(ext)<=set(it['face_tags']):raise ValueError('invalid region')
    return [k for k in it['face_tags'] if k not in ext],sorted(ext)

def _frame_path(ctx,nx,op,event,calculate):
    """Only ordinary frame builders use the frame inheritance contract."""
    import WorkbenchCsvSlot as slot
    source=event.get('source',{})
    if ('derived_from' not in event and
        (source.get('process_type') not in ('13','301','303','503') or source.get('csv_sha256')==slot.TABLE)):
        return calculate(ctx,nx,op)
    if 'frame_path_event' in ctx:
        raise ValueError('算前原表事件尚未结束')
    ctx['frame_path_event']=event
    try:
        return calculate(ctx,nx,op)
    finally:
        ctx.pop('frame_path_event',None)


def _failure_trace(exc):
    """Keep the complete terminal diagnostic for the independent cold reader."""
    trace=traceback.format_exc()
    if type(exc).__module__=='WorkbenchBoreFeedProof' and type(exc).__name__=='ParameterIssue':
        # Do not start the stored record halfway through a parameter list.
        return trace
    return trace[-780:]


def append(ctx,nx,rows,source,folder,result,ops,flush,*,offset=0,planned=None):
    if not rows:return
    s=nx.Session.GetSession()
    from WorkbenchCurrent import allowed
    if not allowed(nx,ctx["part"],folder):raise ValueError("生成范围发生变化")
    part=ctx['part']
    import WorkbenchCsvMilling as milling
    import WorkbenchCsvExterior as exterior
    if offset:
        report=result['csv_frame']
    else:
        report=result['csv_frame']=dict(steps=[],scope='Selected CSV native verification',production_release=False,
            verified_template_parameters=False,planned=planned or sum(len(r['stages']) for r in rows))
    for idx,r in enumerate(rows,offset):
        mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'CSV frame source chain')
        kept=[]
        entries=[]
        try:
            for j,a in enumerate(r['stages']):
                name='CV_%02d_%02d'%(idx+1,j+1)
                import WorkbenchCsvCycles as cycles,WorkbenchCsvBores as bores
                cycle=a['csv_sha256'] in cycles.PAIRS or cycles.drills.group(r)
                tool=source[bores.uid(a) if cycle else a.get('equivalent',{}).get('target',a['tool'])]
                # The group shares the cycle tool bindings, but its wall passes
                # must run the native CylinderMillingBuilder and milling checks.
                if cycle and cycles.drills.bm.row(a) and a['process_type']=='13':cycle=False
                ev=dict(name=name,tool=tool['selected_id'],source=a,feature=r['feature_id'],retained=False)
                origin=ctx['cfg'].get('mcs_origin')
                if origin and any(origin):ev['mcs_origin']=list(origin)
                entries.append(ev)
                report['steps'].append(ev)
                import WorkbenchCsvChamfer as chamfer
                edge=r['kind']=='exterior' and a['process_type']=='603'
                import WorkbenchCsvWalls as walls
                wall=r['kind']=='exterior' and a['process_type'] in ('106','108','105')
                import WorkbenchCsvSlope as slope
                surface=r['kind']=='exterior' and a['process_type']=='605'
                import WorkbenchCsvIpw as ipw
                cavity=r['kind']=='exterior' and a['csv_sha256']==ipw.HASH and a['process_type'] in ('601','605')
                import WorkbenchCsvPocket as pocket
                corner=a['process_type']=='303'
                op=(cycles.make if cycle else pocket.slot.make if a['csv_sha256']==pocket.slot.TABLE else pocket.make if corner else ipw.make if cavity else slope.make if surface else chamfer.make if edge else walls.make if wall else exterior.make if r['kind']=='exterior' else milling.make if milling.eligible(r) else configure)(ctx,nx,r,a,ev)
                if r['kind']=='exterior' and a['process_type']=='103' and ctx.get('arc_family'):
                    import WorkbenchPlanarCheck as planar
                    p4.calculate(ctx,op)
                    if not mat.valid_path(op):raise ValueError('外形刀路无效')
                    path=folder/(name+'.cls')
                    ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
                    ev.update(nx_type=type(op).__name__,length=op.GetToolpathCuttingLength(),clsf_sha256=qc.sha(path))
                    trial=dict(ev,stage=a)
                    with planar.prepared(ctx,nx,r,trial,op,folder,transient=True):
                        trial['gouge']=ev['gouge']=gx.checked_operation(ctx['setup'],op,nx,holder=True,legacy_user_stock=False)
                    if trial.get('planar_trial'):ev['planar_trial']=trial['planar_trial']
                elif cycle:cycles.generate(ctx,nx,op,ev,folder)
                elif edge:chamfer.generate(ctx,nx,op,ev)
                elif corner or (cavity and not surface) or (wall and a['process_type']=='105') or (surface and a['nx_builder']=='ZLevelMillingBuilder'):
                    _frame_path(ctx,nx,op,ev,lambda c,_,o:p4.calculate(c,o))
                    if not mat.valid_path(op):raise ValueError('无有效曲面或清角运动')
                    ev.update(length=op.GetToolpathCuttingLength(),gouge=gx.check(ctx['setup'],op,nx,holder=True,user_stock=False,stock=0.))
                elif r['kind']=='exterior' and a['process_type']=='602':
                    exterior.zlevel(ctx,nx,op,ev)
                else:ev.update(_frame_path(ctx,nx,op,ev,p4.checked_path))
                ev['raw_diagnostics']=ev['gouge']['diagnostics']['codes']
                if not p4.positive(ev) or ev['raw_diagnostics'] or ev['gouge']['diagnostics']['status']!='OBSERVED_NO_DIAGNOSTIC':
                    raise ValueError('native inspection')
                path=folder/(name+'.cls')
                if 'clsf_sha256' not in ev:
                    ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
                    ev['clsf_sha256']=qc.sha(path)
                elif qc.sha(path)!=ev['clsf_sha256']:raise ValueError('外形刀位文件变更')
                if a['process_type']=='13':
                    lib,=[q for q in ctx['tool_readback'] if q['source_id']==ev['tool']]
                    ev['levels_mm']=milling.validate_path(path.read_text('gb18030').splitlines(),ev,lib)
                ev['full']=qc.check_import(part,nx,op,ctx['body'],ctx['fixtures'],folder/'csv_full',segment=ev.get('segment') if cycle else None)
                if not ev['full']['passed'] or ev['full']['source_sha256']!=ev['clsf_sha256']:raise ValueError('real part check')
                if cycle:
                    meta,=[t for t in ctx['tool_readback']if t['source_id']==ev['tool']]
                    cycles.path(path.read_text('gb18030').splitlines(),meta,dict(ev,retained=True),ctx['bounds'])
                if r['kind']=='exterior':require_guard(ev)
                kept.append(op)
            for ev,op in zip(entries,kept):
                ev['retained']=True
                ops.append(op)
                result['operations'].append(op.Name)
        except Exception as exc:
            s.UndoToMark(mark,None)
            report.setdefault('failures',{})[r['feature_id']]=_failure_trace(exc)
            for e in entries:e.update(retained=False,rolled_back=True)
        finally:s.DeleteUndoMark(mark,None)
        flush()

@lru_cache(maxsize=9)
def _bound_rows(digest):
    """Only immutable row identities are cached. Verify the selected files before use."""
    import WorkbenchMatch as match,WorkbenchCsv as csv,xc_part_process_config as cfg
    meta,table=match.catalog(cfg,{})[0]['frame',digest]
    checked=csv.validate_rows(meta,table,match.checked(meta))
    return {n:(r['source']['block_line'],r['source']['row_sha256'],r['fields']) for n,r in checked.items()}


def _bound_chain(stages):
    import WorkbenchCsvPocket as pk
    if not stages or any('derived_from' in a for a in stages):return False
    digest=stages[0]['csv_sha256']
    block=stages[0]['line']-8
    if digest not in pk.TABLES:return False
    types=pk.block_map(digest).get(block)
    if not types or tuple(a['process_type']for a in stages)!=types:return False
    # Preserve the original 3-step qualification. New chains must contain the
    # pinned Z-level rest sequence and terminate in separate floor/wall passes.
    if len(types)==3:
        if digest!=pk.MAIN_TABLE or block!=1148:return False
        keys=pk.WIDE_IDS[digest]
        if [a['row_sha256']for a in stages]!=[keys[0],keys[-2],keys[-1]]:return False
    elif types not in (('301','303','503','503'),('301','303','303','503','503')):return False
    checked=_bound_rows(digest)
    for n,a in enumerate(stages,block+8):
        f=a['parameter_source']
        if (a['csv_sha256']!=digest or a['line']!=n or a.get('equivalent') or not pk.uid(a)
                or checked[n]!=(block,a['row_sha256'],f)
                or (a['template'],a['subtype'],a['process_type'],a['tool'])!=
                   (f['template'],f['subtype'],f['process_type'],f['tool_name'])):return False
    return all(stages[-1]['parameter_source'][k]==v for k,v in
               dict(side_stock='-200',floor_stock='-200',area_face_type='3',top_offset='0',bottom_offset='0').items())


def bound_finishes(plan,rows):
    """Conditional operations only. An inherited allowance still requires the live readback."""
    import WorkbenchCsvPocket as pk
    try:
        if (not rows or not all('derived_from' not in r and _bound_chain(r['stages']) for r in rows)
                or len({r['feature_id'] for r in rows})!=len(rows)
                or any(r not in plan['process_lookup']['items'] for r in rows)
                or (len(rows)>1 and rows!=ordered(plan))
                or not pk.validate_volume(plan,rows)):return []
        import WorkbenchMatch as match
        bound=plan['workbench_binding']['resources']
        match.checked(bound['frame']);match.checked(bound['tool_library'])
        if any('derived_from' in r['source'] or r['source']['sha256']!=bound['frame']['sha256']
               or Path(r['source']['path'])!=Path(bound['frame']['path'])
               or r['source']['line']!=r['stages'][0]['line']-8 for r in rows):return []
        if bound['frame']['sha256']==pk.MAIN_TABLE and not pk.confirm_main(plan):return []
        result=[]
        for i,row in enumerate(rows,1):
            tag,=row['dimensions']['seed_face_tags']
            floor,=[f for f in plan['analysis']['faces'] if f['tag']==tag]
            pk.wide_native(plan,row,floor)
            result.append(dict(name='REST_FLOOR_%02d'%i,derived_from='CV_%02d_%02d'%(i,len(row['stages'])),
                               feature=row['feature_id'],tool=pk.uid(row['stages'][-1]),
                               axis=[0.,0.,1.],face_tags=list(row['face_tags']),region='型腔底侧零余量精修'))
        return result
    except (ValueError,TypeError,KeyError,IndexError,OSError):return []


def _bound_parents(state):
    import WorkbenchCsvPocket as pk,WorkbenchRecut as rest
    steps=state['csv_frame']['steps']
    if (state['rows'] or state.get('regions') or state.get('multiside') or not steps
            or state['csv_frame'].get('failures') or state['csv_frame']['planned']!=len(steps)
            or len({e['source']['csv_sha256']for e in steps})!=1):return []
    motion=state['original']['motion']
    if (state['original_operations']!=[e['name']for e in steps] or motion['unresolved']!=[]):return []
    groups={}
    for e in steps:
        groups.setdefault(e['feature'],[]).append(e)
        require_guard(e)
        if (not e['retained'] or not rest.valid(e) or 'derived_from' in e or e.get('error')
                or e['builder']!=e['source']['nx_builder'] or e['tool']!=pk.uid(e['source'])
                or not motion['operations'][e['name']]['clear']
                or any(e['full'][k]!=steps[0]['full'][k] for k in ('part_tags','guard_tags'))):return []
    if len(groups)>8 or [e for g in groups.values()for e in g]!=steps:return []
    parents=[];occupied=set()
    for i,group in enumerate(groups.values(),1):
        source=group[-1]
        if (not _bound_chain([e['source']for e in group])
                or any(e['name']!='CV_%02d_%02d'%(i,j)for j,e in enumerate(group,1))
                or not motion['operations'][source['name']].get('nominal_centerline')):return []
        a=source['actual']
        if not (a['part']==source['full']['part_tags'] and a['area']==source['geom_tags'] and len(a['area'])==1
                and a['auto_wall'] and not a['walls_only'] and not a['walls'] and not a['same_stock']
                and a['bottom_offset']==a['top_offset']==a['offset']==0.
                and a['side_stock']==source['prior']['side_stock']==.05
                and a['floor_stock']==source['prior']['floor_stock']==.01):return []
        faces=set(group[0]['geom_tags'])
        if (occupied & faces or not set(a['area'])<=faces or group[-2]['geom_tags']!=a['area']
                or (len(group)>3 and (len(faces)!=9 or any(len(e['geom_tags'])!=9 or
                    set(e['geom_tags'])!=faces for e in group[:-2])))):return []
        occupied.update(faces);parents.append(source)
    return parents


def _bound_scan(stage,pair):
    import WorkbenchRecut as rest
    scan=stage['residual']
    return (stage['status']=='MESH_GENERATED' and not stage.get('error') and len(pair)==2
            and [a['offset_mm'] for a in pair]==[.18,rest.FINE] and scan['offset_mm']==.18
            and scan['stock']==scan['missing']==scan['boundary_or_nonmanifold_edges']==0
            and scan['sample_count']==sum(face['count'] for face in scan['faces'].values())
            and all(face['count']>0 and not face['stock'] and not face['missing'] for face in scan['faces'].values())
            and all(a['mesh']==scan['mesh_sha256']==stage['mesh']['file_sha256']
                    and a['samples']==scan['sample_count']>0 and a['stock']==a['missing']==a['edges']==0
                    for a in pair))


def closes_bound_pocket(state,source):
    """Require a complete one-to-one finish batch, including every unrelated slot check."""
    import WorkbenchRecut as rest
    try:
        parents=_bound_parents(state)
        children=state['auxiliary']
        info=state['planar_recut']
        motion=state['cleanup']['motion']
        if (source not in parents or len(parents)!=len(children) or state['retained_repair_count']!=len(children)
                or state['operations']!=state['original_operations']+[e['name'] for e in children]
                or state['final_verification']!='cleanup' or info['status']!='clear' or info['final']!=[0,0]
                or motion['unresolved']!=[] or not _bound_scan(state['original'],info['before'])
                or not _bound_scan(state['cleanup'],info['after'])):return False
        for i,(parent,ev) in enumerate(zip(parents,children,strict=True),1):
            require_guard(ev)
            first=next(e for e in state['csv_frame']['steps'] if e['feature']==parent['feature'])
            if (ev['name']!='REST_FLOOR_%02d'%i or 'source' in ev or ev.get('error')
                    or not ev['retained'] or not rest.valid(ev) or not motion['operations'][ev['name']]['clear']
                    or ev['derived_from']!=parent['name'] or ev['builder']!=parent['builder']
                    or ev['tool']!=parent['tool'] or ev['feature']!=parent['feature']
                    or ev['geom_tags']!=parent['geom_tags'] or ev['axis']!=[0.,0.,1.]
                    or (len(first['geom_tags'])>1 and sorted(first['geom_tags'])!=sorted(ev['face_tags']))
                    or ev['full']['part_tags']!=parent['full']['part_tags']
                    or ev['full']['guard_tags']!=parent['full']['guard_tags']
                    or ev['actual']!=dict(parent['actual'],side_stock=0.,floor_stock=0.)):return False
        return True
    except (ValueError,TypeError,KeyError,IndexError,OSError):return False


def finish_bound_pocket(ctx,nx,folder,state,ops,plan,flush,before):
    """Keep every original record intact. All extra passes share one rollback mark."""
    import WorkbenchRecut as rest,WorkbenchRegions as regions
    steps=state['csv_frame']['steps']
    if not steps:return False
    rows=[r for r in plan['process_lookup']['items'] if r.get('state')=='csv']
    if not rows or any(r.get('kind')!='rounded_rectangular_pocket' for r in rows):return False
    if len(rows)>1:rows=ordered(plan)
    candidates=bound_finishes(plan,rows)
    if not candidates:return False
    info=state['planar_recut']
    try:
        parents=_bound_parents(state)
        if (state.get('auxiliary') or state['operations']!=state['original_operations']
                or len(parents)!=len(rows) or any(parent['geom_tags']!=row['dimensions']['seed_face_tags']
                    or ev['feature']!=parent['feature'] or ev['derived_from']!=parent['name']
                    or ev['tool']!=parent['tool'] for row,parent,ev in zip(rows,parents,candidates,strict=True))
                or [e['source']for e in steps]!=[a for row in rows for a in row['stages']]
                or not _bound_scan(state['original'],info['before'])):
            raise ValueError('原表留量、加工范围或双档材料检查与核定条件不符')
    except (ValueError,TypeError,KeyError,IndexError,OSError) as exc:
        info.update(status='review',reason='未执行底侧精修 · '+str(exc))
        return True
    session=nx.Session.GetSession()
    restore=ctx['checkpoint_before_path']() if 'checkpoint_before_path' in ctx else None
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC bound floor finish')
    initial=len(ops)
    try:
        for row,parent,ev in zip(rows,parents,candidates,strict=True):
            op=configure(ctx,nx,row,parent['source'],ev)
            params=nx.UF.UFSession.GetUFSession().Param
            params.SetIntValue(op.Tag,230,0)
            if params.AskIntValue(op.Tag,230)!=0 or op.Name!=ev['name']:raise ValueError('底侧精修刀补或名称不符')
            op.SetUserAttribute('XC_FINISH_PARENT',-1,parent['name'],nx.Update.Option.Now)
            ev.update(_frame_path(ctx,nx,op,ev,p4.checked_path),retained=True)
            if not rest.valid(ev) or not mat.valid_path(op):raise ValueError('底侧精修刀路或刀柄检查异常')
            path=folder/(op.Name+'.cls')
            ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
            ev['clsf_sha256']=qc.sha(path)
            ev['full']=qc.check_import(ctx['part'],nx,op,ctx['body'],ctx['fixtures'],folder/'csv_full')
            require_guard(ev)
            ops.append(op)
        state.update(auxiliary=candidates,operations=[o.Name for o in ops])
        p4.verify(ctx,ops,nx,folder,'cleanup',state)
        result=state['cleanup']
        raw=result['residual']
        after=[raw,rest.fine(folder,'cleanup',raw)]
        info['after']=[rest.evidence(q,plan) for q in after]
        if (not _bound_scan(result,info['after']) or any(
                {t:f['count']for t,f in q['faces'].items()}!={t:f['count']for t,f in old['faces'].items()}
                for old,q in zip(before,after,strict=True))):raise ValueError('底侧精修双档材料检查未通过')
        state.update(final_verification='cleanup',retained_repair_count=len(candidates))
        info.update(status='clear',final=[q['stock'] for q in after],reason='原表末道留量已另用同刀同区域底侧精修，双档采样通过')
        if not all(regions.closes_allowance(state,p) for p in parents):raise ValueError('底侧精修区域、参数或检查证据不一致')
    except Exception as exc:
        session.UndoToMark(mark,None)
        del ops[initial:]
        state.update(operations=list(state['original_operations']),auxiliary=[],final_verification='original',retained_repair_count=0)
        info.pop('final',None)
        info.update(status='rolled_back',reason='底侧精修已撤销 · '+str(exc))
        if restore:restore()
    finally:
        session.DeleteUndoMark(mark,None)
        flush()
    return True


def require_guard(ev):
    # PlanarMillingBuilder has a boundary rather than a CheckGeometry body.
    # Demand a full independent replay with the same cutter and backing plate.
    proof=ev['full']
    if not (proof.get('allowances')==dict(PartStock=0.,FloorStock=0.,WallStock=0.,CheckStock=0.) and
            proof['source_sha256']==ev['clsf_sha256'] and proof['matched'] and proof['passed'] and
            len(proof['guard_tags'])==len(proof['part_tags'])==1 and
            proof['guard_tags']!=proof['part_tags'] and proof['gouge']['holder_collisions']==proof['gouge']['gouges']==0):
        raise ValueError('2D 层切必须独立验证零件、夹具和刀柄')

def work_body(nx,op,part,plan):
    import xc_setup_binding as sb
    # NX may also create an invisible six-face Part Box, with the same
    # bounds as the target plate. Resolve only through the actual CAM group.
    import complex_cam as cc
    group=op.GetParent(nx.CAM.CAMSetup.View.Geometry)
    with cc._core._builder(part.CAMSetup.CAMGroupCollection.CreateMillGeomBuilder(group)) as b:
        tag,=cc._core._tags(b.PartGeometry)
    body,=[v for v in part.Bodies if v.IsSolidBody and v.Tag==tag]
    bounds=plan['config']['setup_binding']['body']['bounds']
    uf=nx.UF.UFSession.GetUFSession()
    if (len(body.GetFaces())!=len(plan['analysis']['faces']) or
            not math.dist(sb.exact_bounds(body,uf),bounds)<.00001 or
            any(f.FeatureType=='Tooling Box' for f in body.GetFeatures())):
        raise ValueError('外形工件实体与原计划不符')
    return body

def verify_reopen(op,tool,nx,plan,ev):
    import xc_setup_binding as sb
    import complex_cam as cc
    a=ev['source']
    if 'equivalent' in a and a['equivalent']['target']!=ev['tool']:return False
    import WorkbenchCsvPocket as pocket
    if a['csv_sha256']==pocket.MAIN_TABLE:
        if not (pocket.confirm_main(plan) and pocket.independent(plan) and pocket.uid(a)==ev['tool']):return False
    prefix='XC_PARENT_' if ev.get('derived_from') else 'XC_CSV_'
    if not all(op.GetStringUserAttribute(prefix+k,-1)==v for k,v in [
        ('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
        ('TEMPLATE',a['native_sha256']),('FEATURE',ev['feature']),('TOOL',ev['tool'])]):return False
    if tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)!=ev['tool']:return False
    uf=nx.UF.UFSession.GetUFSession()
    part=nx.Session.GetSession().Parts.Work
    ref=plan['analysis']['faces']
    bounds=plan['config']['setup_binding']['body']['bounds']
    if ev['feature']=='EXTERIOR':body=work_body(nx,op,part,plan)
    else:body,=[b for b in part.Bodies if b.IsSolidBody and len(b.GetFaces())==len(ref) and math.dist(sb.exact_bounds(b,uf),bounds)<.00001]
    import WorkbenchCsvPilot as pilot,WorkbenchCsvDrills as drills
    if not drills.blind.row(a) and (a['csv_sha256'] in pilot.TABLES or (a['csv_sha256'] in pilot.REAR and drills.row(a))):
        pilot.check(part,nx,op.GetParent(nx.CAM.CAMSetup.View.Geometry),body,plan)
    fixture,=[b for b in part.Bodies if b.IsSolidBody and b.Name=='XC_VIRTUAL_TEST_PLATE']
    import WorkbenchCsvCycles as cycles
    if a['csv_sha256'] in cycles.PAIRS or cycles.drills.row(a):return cycles.verify(op,tool,nx,plan,ev,body,fixture)
    geometry=[]
    for f in body.GetFaces():
        q=list(uf.Modeling.AskFaceData(f.Tag))
        if q[0] in (16,22):q[3]=sb.exact_bounds(f,uf,face=True)
        geometry.append((f.Tag,q))
    def mapped(tag):
        v,=[f for f in ref if f['tag']==tag]
        t,=[k for k,q in geometry if q[0]==v['uf_type'] and math.dist(q[3],v['bounds'])<.000001 and
            math.dist(q[1],v['point'])<.000001 and math.dist(q[2],v['direction'])<.000001]
        return t
    with cc._core._builder(part.CAMSetup.CAMOperationCollection.CreateBuilder(op))as b:
        if type(b).__name__!=a['nx_builder']:return False
        import WorkbenchCsvMilling as milling
        milling.check_registers(b,tool,nx)
        import WorkbenchCsvIpw as ipw
        if a['process_type']=='303':
            import WorkbenchCsvPocket as pocket
            if a['csv_sha256']==pocket.slot.TABLE:return pocket.slot.verify(b,op,nx,plan,ev,body,fixture,mapped)
            return pocket.verify(b,op,nx,plan,ev,body,fixture,mapped)
        if ev['feature']=='EXTERIOR' and a['csv_sha256']==ipw.HASH and a['process_type'] in ('601','605'):
            require_guard(ev)
            return ipw.verify(b,op,nx,plan,ev,fixture,body,mapped)
        if ev['feature']=='EXTERIOR' and a['process_type']=='605':
            import WorkbenchCsvSlope as slope
            require_guard(ev)
            return slope.verify(b,op,nx,plan,ev,fixture,body,mapped)
        if a['process_type'] in ('13','29','605'):
            import WorkbenchCsvBores as bores
            if bores.sequence(plan['process_lookup']):
                require_guard(ev)
                if not (bores.independent(plan) and bores.confirm(plan) and ev['tool']==bores.uid(a)):return False
                if 'inherited' in ev:bores.verify_depth(plan,ev)
            actual,faces=milling.readback(b,nx,ev)
            if a['process_type']=='13':
                return set(faces)=={mapped(t) for t in ev['hole']['tags']}
            return (set(faces)=={mapped(t) for t in ev['geom_tags']} and
                set(cc._core._tags(b.CheckGeometry))=={fixture.Tag} and set(cc._core._tags(b.PartGeometry))=={body.Tag})
        if ev['feature']=='EXTERIOR' and a['process_type']=='603':
            import WorkbenchCsvChamfer as chamfer
            require_guard(ev)
            if len({mapped(t)for t in ev['geom_tags']})!=len(ev['geom_tags']):return False
            return chamfer.verify(b,tool,nx,plan,ev,fixture,body)
        if ev['feature']=='EXTERIOR' and a['process_type'] in ('106','108','105'):
            import WorkbenchCsvWalls as walls
            require_guard(ev)
            return walls.verify(b,op,tool,nx,plan,ev,fixture,body,mapped)
        if ev['feature']=='EXTERIOR' and a['process_type']=='103' and b.CheckGeometry is None:
            require_guard(ev)
        elif set(cc._core._tags(b.CheckGeometry))!={fixture.Tag}:return False
        if ev['feature']=='EXTERIOR':
            import WorkbenchCsvExterior as exterior
            return exterior.verify(plan,ev,op,nx)
        # Historical snapshots used DistanceBuilder even for percentage mode.
        # Reproduce that raw field exactly. Never reinterpret it as a percentage.
        now=bound_snapshot(b,cc,op,nx) if 'inactive_distance_mm' in ev['actual'] else snapshot(b,cc)
        if 'inactive_distance_mm' in ev['actual'] and set(now)!=set(ev['actual']):return False
        if set(now['part'])!={body.Tag}:return False
        for k,v in ev['actual'].items():
            if k=='part':continue
            if k in ('area','walls'):
                if {mapped(t)for t in v}!=set(now[k]):return False
            elif isinstance(v,float):
                if not abs(now[k]-v)<.00001:return False
            elif v!=now[k]:return False
    return True

def isolated(ctx,nx,folder,result,ops):
    # One inconsistent IPW probe is not a sufficient basis for a second cut.
    # The first mesh and all its raw indices remain part of the final review.
    first=result['original']['residual']
    rows=[q for q in result['stock_targets'] if
        ('exterior_tags' in q and p4.counts(q,first)['stock']==1) or
        ('surface'in (ctx.get('exterior_specs') or [{}])[0] and q['feature_id'] in ('S_28','S_32') and p4.counts(q,first)['stock'])]
    if not rows:return
    p4.verify(ctx,ops,nx,folder,'uniform_before',result)
    proof=result['uniform_before']
    secondary=proof.get('residual')
    if not secondary or proof.get('clsf_sha256')!=result['original'].get('clsf_sha256') or proof.get('motion',{}).get('unresolved',['no motion']):
        raise ValueError('无法复核孤立测点或重验刀位不一致')
    if (secondary['missing'] or secondary['face_count']!=first['face_count'] or
        {k:v['count']for k,v in secondary['faces'].items()}!={k:v['count']for k,v in first['faces'].items()}):
        raise ValueError('孤立测点重验有疑似缺料或测点改变')
    for q in rows:
        q['isolated_witness']='reproduced' if p4.counts(q,secondary)['stock'] else 'not_reproduced'

def follow_up(result):
    final=result[result['final_verification']]
    proof=result['uniform_after']
    before=result['uniform_before']['residual']
    after=proof.get('residual')
    if not (after and proof.get('clsf_sha256')==final.get('clsf_sha256') and not proof.get('motion',{}).get('unresolved',['missing'])):
        raise ValueError('补加工重验未完成或刀位有变化')
    for row in result['stock_targets']:
        if 'isolated_witness' in row:
            row['isolated_recheck']=dict(primary=p4.counts(row,final['residual']),uniform=p4.counts(row,after))
    if after['faces'].keys()!=before['faces'].keys() or any(v['count']!=before['faces'][k]['count'] for k,v in after['faces'].items()):
        raise ValueError('补加工前后测点不一致')
    if after['missing'] or after['stock']>before['stock']:
        raise ValueError('补加工加密重验有疑似缺料或残料增加')

def order_features(rows,plan):
    # Keep the planner's sequence of setups and feature families and each
    # ordered list of template operations. Only break ties between independent
    # instances within the same contiguous family using the geometry.
    from itertools import groupby
    info={q['tag']:q for q in plan['analysis']['faces']}
    def group(q):return (q['feature_id'].split('_')[0],q.get('setup'),tuple(q.get('axis',[])))
    def face(k):
        x=info[k]
        return (x['uf_type'],*(round(d,6)for k in ('bounds','point','direction')for d in x[k]))
    def key(r):
        return (r['kind'],sorted(face(k) for k in r['face_tags']),r.get('rule',''))
    ordered=[]
    for _,family in groupby(rows,key=group):
        ordered.extend(sorted(family,key=key))
    return ordered
