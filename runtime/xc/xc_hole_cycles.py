"""Independent native hole cycles, using recognized faces and source tools.

Only single +Z through-hole drilling is automatic here. Flat blind bottoms
retain milling; a pointed drill is never substituted for a flat-bottom pass.
Native probes: reports/phase23/native_*_probe.json. Every production call is
owned by complex_cam's single Undo transaction and its final gouge check.
"""
import copy
import hashlib
import math
from pathlib import Path
import xc_hole_tools
import xc_tap_route
import xc_countersink_route

VERSION='0.1.0-phase23'


def requested_drill(c,decision,h,reach):
    # Only an explicitly opted-in independent cycle may replace the default.
    # Compare actual diameters, never names. A failed selection must not turn
    # into a different drill or a milling pass in mixed mode.
    requests=c.get('tool_assemblies',{})
    ids={k for k,v in requests.items() if v.get('prefer_for_drilling') is True}
    if not ids:return decision
    ref=(c.get('automatic_sources') or {}).get('tool_library')
    if not ref or decision['sha256']!=ref['sha256']:
        raise ValueError('指定钻头需要已确认且未变化的刀具库')
    diameter=decision['diameter_mm']
    records=[r for r in decision['candidates'] if r['id'] in ids
             and abs(r['dimensions_mm']['D']-diameter)<=1.e-6]
    if not records:return decision
    if len(records)!=1:raise ValueError('同直径只能优先指定一把普通钻头')
    row,=records
    if not row['eligible']:raise ValueError('指定钻头不符合当前孔 '+row['name']+' '+str(row['reasons']))
    need=max(reach,h['depth'])+tip_extension(row)
    result=xc_hole_tools.select('drill',diameter,need,source_path=ref['path'],source_id=row['id'])
    if not result['ok'] or result['selected_id']!=row['id'] or result['sha256']!=ref['sha256']:
        raise ValueError('指定钻头的有效刃长不足或来源已变化 '+row['name'])
    result['selection_policy']='explicit source ID for independent through drilling, including drill point'
    return result


def plan(feature,c,index,reach):
    h=feature['hole'];method=c['automatic_hole_method']
    out=dict(handled=False,operations=[],unsupported=[],decision=None)
    if method=='mill':return out
    if h['termination']!='through' or len(h['segments'])!=1:
        if method in ('drill','ream','bore','tap'):
            out.update(handled=True,unsupported=[dict(kind='holes',feature_id=feature['id'],
                code='DRILL_ROUTE_REQUIRES_SINGLE_THROUGH_HOLE',reason='Pointed drill cannot finish a flat blind bottom or implicitly resolve a stepped bore')])
        return out
    seg=h['segments'][0]
    family='drill' if method in ('mixed','drill') else method
    source_kwargs={'source_path':c['automatic_sources']['tool_library']['path']} if c.get('automatic_sources') else {}
    decision=(xc_tap_route.select(c['tap'],h,max(reach,h['depth']),**source_kwargs) if family=='tap'
              else xc_hole_tools.select(family,seg['diameter'],max(reach,h['depth']),**source_kwargs))
    if family=='drill':decision=requested_drill(c,decision,h,reach)
    decision.update(feature_id=feature['id'],operation_kind='hole_drilling')
    out['decision']=decision
    if not decision['ok']:
        if method!='mixed':out.update(handled=True,unsupported=[dict(kind='holes',feature_id=feature['id'],code='NO_ELIGIBLE_'+family.upper(),decision=decision)])
        return out
    selected=copy.deepcopy(decision['selected']);d=selected['dimensions_mm']
    lc=copy.deepcopy(c)
    lc.update(automatic=False,ball_tool=None,rough_tool=None,strategy_profile=None,face_policy=None,tool_assemblies={},
        tool_diameter=d['D'],tool_length=d['L'],flute_length=d['FL'],operations=['holes'],
        stepover=min(c['stepover'],d['D']*.4),depth_per_cut=min(c['depth_per_cut'],d['FL']))
    if family=='tap':lc['cut_feed']=c['spindle_rpm']*selected['thread_intent']['pitch_mm']
    name=c['name_prefix'][:16]+'_'+family.upper()+'_%03d'%index
    hole=dict(center=list(h['center']),diameter=seg['diameter'],depth=h['depth'],
        entry_z=h['entry_z'],bottom_z=h['bottom_z'],through=True)
    out.update(handled=True,operations=[dict(name=name,kind='hole_drilling',template='hole_making',subtype='DRILLING' if family=='drill' else 'TAPPING' if family=='tap' else 'BORING_REAMING',
        face_tags=[seg['face_tag']],hole=hole,auto_tool=selected,auto_config=lc,automatic_feature_id=feature['id'],
        cycle_policy='independent '+family+' on freshly recognized single through cylinder',
        cycle_type='Drill,Deep' if family=='drill' else 'Drill,Tap' if family=='tap' else 'Drill,Bore',cycle_max_step_mm=lc['depth_per_cut'] if family=='drill' else None,
        parameter_policy='explicit current cycle S/F and maximum peck; source tool dimensions or explicit tap overlay; native model depth')])
    return out


def configure(b,spec,face,part,nx,c,clearance,operation,fresh_tags,core):
    fg=b.GetFeatureGeometry();fg.InitializeData(False)
    spec['hole_defaults_reset']=core._core._clear_owned_hole_defaults(b,nx,part,operation,fresh_tags,fg)
    ftype=str(operation.GetInProcessFeatureType())
    if not ftype:raise core.Unsupported('Missing native cycle feature type')
    if 'bound_bore' in spec:
        # Attach the committed CAM feature. Do not repeat NX feature search
        # on transient preview bodies or recreate a shared pilot/drill pair.
        bore=spec.pop('bound_bore')
        if face.Tag not in {f.Tag for f in bore.GetFaces()}:
            raise ValueError('Selected cylinder is outside the machining feature')
        features=list(fg.CreateFeatures([bore],ftype))
        spec['bound_feature_tag']=int(bore.Tag)
    else:
        features=list(fg.CreateFeatures([face],ftype))
    if len(features)!=1:raise core.Unsupported('Native cycle did not recognize exactly one feature')
    sets=[x for x in fg.GeometryList.GetContents() if x]
    attached=[x for x in sets if int(x.GetFeature().Tag)==int(features[0].Tag)]
    if len(attached)!=1 or len(sets)!=1:
        raise core.Unsupported('Native cycle feature recognition did not attach one exact editor')
    if not str(features[0].GetMachiningArea(face)):raise core.Unsupported('Native cycle feature has no selected machining face')
    # CreateFeatures already attached the native editor. Selection.Add again can
    # replace it and invalidate the previous wrapper in NX2412 DRILLING.
    fg.UseModelDepth=True
    sets=[x for x in fg.GeometryList.GetContents() if x]
    if len(sets)!=1:raise core.Unsupported('Native model-depth feature editor lost')
    sets[0].GetFeature().SetCoordinateSystem(nx.Point3d(*spec['hole']['center']),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
    top=b.CuttingParameters.TopOffset;top.OffsetType=nx.CAM.VerticalPosition.OffsetTypes.Distance;top.Distance=c['stock_top']
    bottom=b.CuttingParameters.BottomOffset;bottom.OffsetType=nx.CAM.VerticalPosition.OffsetTypes.Distance;bottom.Distance=0.
    b.SetToolDrivePoint('SYS_CL_TIP')
    tap=spec['auto_tool']['family']=='tap'
    csink=spec['auto_tool']['family']=='countersink'
    if tap:xc_tap_route.configure(b,spec,nx)
    elif csink:xc_countersink_route.configure(b,spec,part,face.GetBody(),operation.GetParent(nx.CAM.CAMSetup.View.MachineTool),nx,core)
    else:core._core._value(b.CuttingParameters,'BottomStock',0.)
    if spec.get('blind_depth'):
        depth=spec['hole']['depth']+tip_extension(spec['auto_tool'])
        fg.UseModelDepth=False
        b.ControlPointOffset=nx.CAM.HoleDrillingBuilder.ControlPointOffsetType.NotSet
        b.HoleDepthType=nx.CAM.HoleDrillingBuilder.HoleDepthTypes.Rule
        core._core._value(b,'HoleDepth',depth)
        b.PredefinedDepth.Status=True
        b.PredefinedDepth.Type=nx.CAM.DimensionRule.Types.Value
        b.PredefinedDepth.Value=depth
    feeds=b.FeedsBuilder;feeds.SpindleRpmToggle=1
    core._core._value(feeds,'SpindleRpmBuilder',c['spindle_rpm'])
    for key,value in [('FeedCutBuilder',c['cut_feed']),('FeedApproachBuilder',c['approach_feed']),
                      ('FeedEngageBuilder',c['approach_feed']),('FeedRetractBuilder',c['retract_feed'])]:
        getattr(feeds,key).Unit=nx.CAM.FeedRateUnit.PerMinute;core._core._value(feeds,key,value)
    if tap:
        feeds.FeedCutBuilder.Unit=nx.CAM.FeedRateUnit.PerRevolution
        core._core._value(feeds,'FeedCutBuilder',spec['auto_tool']['thread_intent']['pitch_mm'])
        core._core._value(feeds,'ToolDirectionBuilder',1)
    nc=b.NonCuttingBuilder
    nc.TransferClearance.ClearanceType=nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane
    nc.TransferClearance.PlaneXform=clearance
    nc.InitialType=nx.CAM.NcmHoleMachining.InitialTypes.Clearance
    nc.FinalType=nx.CAM.NcmHoleMachining.FinalTypes.Clearance
    nc.TransferBetweenRegions.Type=nx.CAM.NcmTransfer.TransferTypes.Clearance
    b.CollisionCheck=True;nc.CollisionCheck=True
    cycle=b.CycleTable
    cycle.CycleType=spec['cycle_type']
    cycle.MotionOutput=nx.CAM.Cycle.MotionOutputTypes.MachineCycle
    if spec['cycle_max_step_mm'] is not None:
        cycle.AxialStepover.StepoverType=nx.CAM.StepoverBuilder.StepoverTypes.Constant
        core._core._value(cycle.AxialStepover,'DistanceBuilder',spec['cycle_max_step_mm'])
    else:cycle.AxialStepover.StepoverType=nx.CAM.StepoverBuilder.StepoverTypes.NotSet
    spec['native_cycle_feature_creation']=dict(type=ftype,face_tag=int(face.Tag),feature_tag=int(features[0].Tag))


def readback(b,spec,body,nx,c,clearance_origin,core):
    if spec['auto_tool']['family']=='countersink':return xc_countersink_route.readback(b,spec,body,nx,c,clearance_origin,core)
    fs=[x for x in b.GetFeatureGeometry().GeometryList.GetContents() if x]
    tap=spec['auto_tool']['family']=='tap'
    hs=[x for x in (b.Geometry.HoleBossGeom.ThreadedHoleList if tap else b.Geometry.HoleBossGeom.HoleList).GetContents() if x]
    core._assert_equal(len(fs),1,'native cycle editor count');core._assert_equal(len(hs),1,'native cycle hole count')
    h=hs[0];feature=h.GetMachiningFeature();face=next(f for f in body.GetFaces() if int(f.Tag)==spec['face_tags'][0])
    tags=sorted(int(f.Tag) for f in feature.GetFaces())
    if int(face.Tag) not in tags:raise core.Unsupported('Native cycle faces differ from current cylinder')
    area=str(fs[0].GetFeature().GetMachiningArea(face))
    if not area:raise core.Unsupported('Native cycle bound machining area missing')
    core._assert_equal(b.GetToolDrivePoint(),'SYS_CL_TIP','native cycle tool drive point')
    # Through drilling uses the cone tip below the cylindrical model bottom.
    # This exact extension is independently derived from actual source D/angle,
    # not the inconsistent descriptive source point-length slot (+0x240).
    tool=spec['auto_tool'];tip=tip_extension(tool)
    expected_depth=spec['hole']['depth']+(0. if tap else tip)
    blind=spec.get('blind_depth')
    if blind:
        # NX2412 blind drilling reflects predefined full-diameter depth; the
        # threaded list keeps model depth. Tip motion is checked independently.
        expected_depth=blind['model_depth_mm'] if tap else spec['hole']['depth']
        core._assert_equal(h.DepthLimit,nx.CAM.HoleBossSet.DepthLimitTypes.Blind,'blind native geometry limit')
        core._assert_equal(b.GetFeatureGeometry().UseModelDepth,False,'blind explicit depth')
        core._assert_equal(b.ControlPointOffset,nx.CAM.HoleDrillingBuilder.ControlPointOffsetType.NotSet,'blind tip offset')
        core._assert_equal(b.HoleDepthType,nx.CAM.HoleDrillingBuilder.HoleDepthTypes.Rule,'blind depth rule')
        core._assert_equal(b.PredefinedDepth.Status,True,'blind predefined depth enabled')
        core._assert_equal(b.PredefinedDepth.Type,nx.CAM.DimensionRule.Types.Value,'blind predefined depth units')
        core._assert_numbers([b.PredefinedDepth.Value],[spec['hole']['depth']+tip],'blind exact tip depth')
    expected_diameter=spec['hole']['diameter']
    chain=spec.get('thread_chain')
    if chain and chain.get('stage')=='pilot':
        if tool['family']!='drill':raise core.Unsupported('Pilot stage requires a source drill')
        core._assert_numbers([chain['nominal_diameter_mm']],[spec['hole']['diameter']],'pilot nominal model diameter')
        core._assert_numbers([chain['pilot_diameter_mm']],[tool['dimensions_mm']['D']],'pilot source-tool diameter')
        if not 0.<chain['pilot_diameter_mm']<chain['nominal_diameter_mm']:
            raise core.Unsupported('Pilot cannot erase nominal thread diameter')
        expected_diameter=chain['pilot_diameter_mm']
    core._assert_numbers([float(h.Diameter),float(h.Depth)],[expected_diameter,expected_depth],'native cycle dimensions')
    cs=core._core._cs_record(feature.CoordinateSystem)
    core._assert_numbers(cs['origin'],spec['hole']['center'],'native cycle centre')
    core._assert_numbers(cs['matrix'][6:9],[0.,0.,1.],'native cycle axis')
    values={}
    for key,value in [('SpindleRpmBuilder',c['spindle_rpm']),('FeedCutBuilder',c['cut_feed']),
                      ('FeedApproachBuilder',c['approach_feed']),('FeedRetractBuilder',c['retract_feed'])]:
        item=getattr(b.FeedsBuilder,key);actual=float(item.Value)
        if tap and key=='FeedCutBuilder':value=spec['auto_tool']['thread_intent']['pitch_mm']
        core._assert_numbers([actual],[value],'native cycle '+key);values[key]=actual
        if key!='SpindleRpmBuilder':core._assert_equal(item.Unit,nx.CAM.FeedRateUnit.PerRevolution if tap and key=='FeedCutBuilder' else nx.CAM.FeedRateUnit.PerMinute,'cycle feed unit')
    top=b.CuttingParameters.TopOffset
    core._assert_equal(top.OffsetType,nx.CAM.VerticalPosition.OffsetTypes.Distance,'cycle top offset mode')
    bottom_stock=None if tap else float(b.CuttingParameters.BottomStock.Value)
    core._assert_numbers([top.Distance],[c['stock_top']],'cycle top offset')
    if not tap:core._assert_numbers([bottom_stock],[0.],'cycle bottom stock')
    if tap:spec['thread_native_readback']=xc_tap_route.readback(b,spec,nx,core)
    bottom=b.CuttingParameters.BottomOffset
    core._assert_equal(bottom.OffsetType,nx.CAM.VerticalPosition.OffsetTypes.Distance,'cycle bottom offset mode')
    core._assert_numbers([bottom.Distance],[0.],'cycle bottom offset')
    cycle=b.CycleTable
    core._assert_equal(cycle.CycleType,spec['cycle_type'],'native cycle identity')
    core._assert_equal(cycle.MotionOutput,nx.CAM.Cycle.MotionOutputTypes.MachineCycle,'native cycle output')
    if spec['cycle_max_step_mm'] is not None:
        core._assert_equal(cycle.AxialStepover.StepoverType,nx.CAM.StepoverBuilder.StepoverTypes.Constant,'native cycle peck mode')
        core._assert_numbers([cycle.AxialStepover.DistanceBuilder.Value],[spec['cycle_max_step_mm']],'native cycle maximum peck')
    else:core._assert_equal(cycle.AxialStepover.StepoverType,nx.CAM.StepoverBuilder.StepoverTypes.NotSet,'nonpeck cycle')
    nc=b.NonCuttingBuilder;cl=nc.TransferClearance
    core._assert_equal(cl.ClearanceType,nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane,'cycle clearance mode')
    p=cl.PlaneXform.Origin;n=cl.PlaneXform.Normal
    core._assert_numbers([p.X,p.Y,p.Z,n.X,n.Y,n.Z],list(clearance_origin)+[0.,0.,1.],'cycle clearance')
    if not b.CollisionCheck or not nc.CollisionCheck:raise core.Unsupported('Cycle collision control disabled')
    return dict(face_tags=tags,diameter=float(h.Diameter),model_diameter=spec['hole']['diameter'],depth=float(h.Depth),model_depth=spec['hole']['depth'],drill_tip_extension_mm=tip,coordinate_system=cs,
        area=area,use_model_depth=bool(b.GetFeatureGeometry().UseModelDepth),feeds=values,
        blind_depth=copy.deepcopy(blind),predefined_tip_depth_mm=float(b.PredefinedDepth.Value) if blind else None,
        top_offset=top.Distance,bottom_stock=bottom_stock,clearance_z=p.Z,
        bottom_offset=bottom.Distance,cycle_type=cycle.CycleType,cycle_max_step_mm=cycle.AxialStepover.DistanceBuilder.Value,
        template=spec['template'],subtype=spec['subtype'],cycle_parameters_verified=True,clsf_cycle_verified=False)


def tip_extension(tool):
    if tool['family']=='drill':return tool['dimensions_mm']['D']/2/math.tan(math.radians(tool['fields']['230']['value']/2))
    if tool['family']=='ream':return tool['fields']['228']['value']
    if tool['family']=='bore':return 0.
    if tool['family']=='tap':return tool['thread_intent']['lead_length_mm']
    raise ValueError('Unqualified cycle tool tip geometry')


def verify_clsf(part,op,spec,core):
    """Exact standard cycle output gate; native gouge is a separate requirement."""
    import cam_export
    receipt=cam_export.export_clsf(part,[op.Name]);spec['cycle_clsf_export']=receipt
    if not receipt['ok']:raise core.Unsupported('Cycle CLSF export failed')
    raw=Path(receipt['path']).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=receipt['sha256']:raise core.Unsupported('Cycle export changed before verification')
    result=verify_cycle_text(raw.decode('utf-8-sig'),spec,core)
    result.update(clsf_sha256=receipt['sha256'],part_path=part.FullPath,operation_name=op.Name)
    spec['cycle_clsf_verification']=result
    return result


def verify_cycle_text(text,spec,core):
    """Validate one +Z native standard cycle against current geometry and tool."""
    if spec['auto_tool']['family']=='countersink':return xc_countersink_route.verify_cycle_text(text,spec,core)
    all_lines=[s.strip() for s in text.splitlines() if s.strip()]
    lines=[s for s in all_lines if s.startswith('CYCLE/') and s!='CYCLE/OFF']
    if len(lines)!=1:raise core.Unsupported('Expected exactly one native cycle command')
    cells=lines[0].split(',')
    deep=spec['auto_tool']['family']=='drill'
    tap=spec['auto_tool']['family']=='tap'
    if (deep and cells[:2]!=['CYCLE/DRILL','DEEP']) or (not deep and cells[0]!=('CYCLE/TAP' if tap else 'CYCLE/BORE')):
        raise core.Unsupported('Unexpected native drilling cycle in CLSF')
    values={}
    feed_unit='MMPR' if tap else 'MMPM'
    for key in (('STEP',) if deep else ())+('CLEAR','FEDTO',feed_unit):
        if cells.count(key)!=1:raise core.Unsupported('Missing or duplicate cycle '+key)
        values[key]=float(cells[cells.index(key)+1])
        if not math.isfinite(values[key]):raise core.Unsupported('Nonfinite cycle '+key)
    tip=tip_extension(spec['auto_tool'])
    matrices=[s for s in all_lines if s.startswith('MSYS/')]
    if len(matrices)!=1:raise core.Unsupported('Missing unique cycle MCS')
    matrix=[float(x) for x in matrices[0][5:].split(',')]
    if len(matrix)!=9 or not all(math.isfinite(x) for x in matrix):raise core.Unsupported('Malformed cycle MCS')
    core._assert_numbers(matrix[3:],[1.,0.,0.,0.,1.,0.],'CLSF cycle axes')
    # NX standard CYCLE FEDTO is incremental from the following hole-entry GOTO.
    # MSYS translates that GOTO, but must not change the drilling depth.
    target=spec['hole']['bottom_z']-tip-spec['hole']['entry_z']
    if abs(values['FEDTO']-target)>0.00011:raise core.Unsupported('CLSF cycle depth differs from model plus actual drill tip')
    if deep and not 0<values['STEP']<=spec['cycle_max_step_mm']+0.00011:raise core.Unsupported('CLSF peck exceeds intended maximum')
    expected_feed=spec['auto_tool']['thread_intent']['pitch_mm'] if tap else spec['auto_config']['cut_feed']
    if abs(values[feed_unit]-expected_feed)>0.00011:raise core.Unsupported('CLSF cycle feed mismatch')
    if abs(values['CLEAR']-spec['auto_config']['stock_top'])>0.00011:raise core.Unsupported('CLSF cycle top mismatch')
    if all_lines.count('CYCLE/OFF')!=1:raise core.Unsupported('Missing unique cycle end')
    start=all_lines.index(lines[0]);end=all_lines.index('CYCLE/OFF')
    if end<=start:raise core.Unsupported('Invalid cycle ordering')
    active=all_lines[start+1:end]
    positions=[s for s in active if s.startswith('GOTO/')]
    if len(positions)!=1 or any(not s.startswith(('GOTO/','PAINT/','$$')) for s in active):
        raise core.Unsupported('Unqualified motion inside standard cycle')
    point=[float(x) for x in positions[0][5:].split(',')]
    if len(point) not in (3,6) or not all(math.isfinite(x) for x in point):raise core.Unsupported('Invalid cycle position')
    expected=[spec['hole']['center'][0]-matrix[0],spec['hole']['center'][1]-matrix[1],spec['hole']['entry_z']-matrix[2]]
    if any(abs(x-y)>.00011 for x,y in zip(point[:3],expected)):raise core.Unsupported('Cycle position differs from selected hole')
    if len(point)==6 and any(abs(x-y)>1.e-7 for x,y in zip(point[3:],[0.,0.,1.])):raise core.Unsupported('Cycle tool axis changed')
    return dict(ok=True,command=lines[0],effective_values=values,model_bottom_plus_tip=target,
        cycle_position=point[:3],hole_position_verified=True,
        depth_reference='hole_entry',absolute_tip_z=spec['hole']['bottom_z']-tip,
        output_policy='NX equal pecks bounded by maximum' if deep else 'single native '+spec['auto_tool']['family']+' cycle',production_nc=False)
