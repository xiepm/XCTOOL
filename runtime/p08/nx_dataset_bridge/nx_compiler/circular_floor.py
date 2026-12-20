"""Operation-local cap of a proven circular floor, never a replacement target.

NX imports are lazy so the identical bounded-entry contract runs offline.
"""
import json
import math


def require(value, message):
    if not value:
        raise ValueError(message)


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def validate_contract(geometry, parameters, tool):
    c=geometry['circular_floor'];axis=c['axis_PCS'];center=c['center_PCS_mm']
    require(c['schema_version']=='aicnc.circular-floor/1.0', 'unknown_circular_floor_version')
    if c['source']=='P01_exact_bounded_flat_cylinder_sweep':
        binding=geometry.get('bounded_flat_milling',{}).get('binding',{});e=binding.get('evidence',{})
        trials=[t for t in e.get('trials',[]) if t.get('status')=='passed']
        require(e.get('status')=='passed' and len(trials)==1 and e.get('full_cylinder_claim') is False,'bounded_flat_sweep_required')
        t=trials[0]
        require(t['protected_target_overlap_mm3']<=1e-9 and e['boolean_fuzzy_mm']==0. and e['maximum_target_overlap_mm3']==1e-9,'bounded_flat_target_intersection')
        require(c['floor_face_id']==e['floor_face_id'] and c['wall_face_id']==e['wall_face_id'] and c['center_PCS_mm']==t['floor_center_PCS_mm'] and c['axis_PCS']==t['axis_PCS'] and c['diameter_mm']==e['diameter_mm'],'bounded_flat_cap_binding_changed')
    else:
        require(c['source']=='P01_complete_cylinder_with_axial_planar_floor', 'circular_floor_evidence_required')
    require(len(axis)==3 and len(center)==3 and all(math.isfinite(x) for x in axis+center), 'finite_circular_frame_required')
    require(abs(dot(axis,axis)-1)<1e-7 and all(abs(x-y)<1e-7 for x,y in zip(axis,geometry['approach_axis'])), 'circular_floor_axis_mismatch')
    require(geometry['floor_face_ids']==[c['floor_face_id']] and geometry['wall_face_ids']==[c['wall_face_id']], 'circular_floor_source_selection_mismatch')
    values=[c['diameter_mm'],tool['diameter_mm'],parameters['hole_helix_diameter_mm'],parameters['hole_min_ramp_mm'],parameters['hole_ramp_angle_deg']]
    require(all(not isinstance(v,bool) and isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in values), 'positive_finite_circular_entry_required')
    room=c['diameter_mm']-tool['diameter_mm']-2*parameters['wall_stock_mm']
    require(parameters['hole_helix_diameter_mm']<=room+1e-7, 'helical_entry_exceeds_hole_envelope')
    require(parameters['hole_min_ramp_mm']<=parameters['hole_helix_diameter_mm'], 'ramp_length_exceeds_helix')
    require(parameters['hole_ramp_angle_deg']<=2., 'unvalidated_hole_ramp_angle')
    return c


def entry_settings(builder, parameters, write=False):
    import NXOpen.CAM
    cam=NXOpen.CAM
    for p in (builder.NonCuttingBuilder.EngageClosedAreaBuilder,
              builder.NonCuttingBuilder.EngageInitialClosedBuilder):
        if write:
            p.EngRetType=cam.NcmPlanarEngRetBuilder.EngRetTypes.Helical
            p.IfEngageDoesNotFit=cam.NcmPlanarEngRetBuilder.IfEngageDoesNotFitTypes.Skip
        require(p.EngRetType==cam.NcmPlanarEngRetBuilder.EngRetTypes.Helical, 'explicit_helical_entry_required')
        require(p.IfEngageDoesNotFit==cam.NcmPlanarEngRetBuilder.IfEngageDoesNotFitTypes.Skip, 'unsafe_entry_fallback_not_allowed')
        for name,key in [('MinRampLengthBuilder','hole_min_ramp_mm'),('DiameterBuilder','hole_helix_diameter_mm')]:
            field=getattr(p,name)
            if write:
                field.InheritanceStatus=False;field.Intent=cam.ParamValueIntent.PartUnits;field.Value=float(parameters[key])
            require(not field.InheritanceStatus and field.Intent==cam.ParamValueIntent.PartUnits and abs(field.Value-parameters[key])<1e-6, 'circular_entry_distance_readback_mismatch:'+key)
        field=p.HelicalRampAngleBuilder
        if write:
            field.InheritanceStatus=False;field.Value=float(parameters['hole_ramp_angle_deg'])
        require(not field.InheritanceStatus and abs(field.Value-parameters['hole_ramp_angle_deg'])<1e-6, 'circular_entry_angle_readback_mismatch')


def source_check(work, c, faces):
    import NXOpen.UF
    uf=NXOpen.UF.UFSession.GetUFSession().Modeling
    floor=faces[c['floor_face_id']];wall=faces[c['wall_face_id']]
    require(floor.GetBody().Tag==wall.GetBody().Tag, 'circular_floor_source_body_mismatch')
    f=uf.AskFaceData(floor.Tag);w=uf.AskFaceData(wall.Tag);axis=c['axis_PCS'];center=c['center_PCS_mm']
    require(f[0]==22 and w[0]==16, 'native_circular_floor_surfaces_mismatch')
    require(abs(abs(dot(f[2],axis))-1)<1e-6 and abs(abs(dot(w[2],axis))-1)<1e-6, 'native_circular_floor_axes_mismatch')
    require(abs(dot([x-y for x,y in zip(center,f[1])],axis))<1e-5, 'native_circular_floor_level_mismatch')
    delta=[x-y for x,y in zip(center,w[1])];projection=dot(delta,axis)
    require(sum((v-projection*a)**2 for v,a in zip(delta,axis))<1e-10 and abs(2*w[4]-c['diameter_mm'])<1e-5, 'native_circular_floor_radius_or_center_mismatch')
    return floor.GetBody()


def objects(geometry):
    return [o for group in geometry.GeometryList.GetContents() for o in group.ScCollector.GetObjects()]


def local_geometry(geometry, entities, cam_api, no_delete, ownership):
    """Copy geometry-set data, not an inherited ScCollector's mutable rules.

    AppendGeometrySet requires a real template on this NX version. Passing
    GeometrySet.Null caused a native access violation in an isolated probe.
    """
    groups=geometry.GeometryList.GetContents()
    require(len(groups)<=1, 'ambiguous_circular_floor_geometry_groups')
    template=groups[0] if groups else geometry.CreateGeometrySet()
    require(template is not None, 'native_geometry_template_required')
    # Retain before Clear/Append so exceptional exits cannot orphan a set.
    ownership.retain(geometry,groups or [template])
    geometry.GeometryList.Clear(no_delete)
    geometry.AppendGeometrySet(template,entities)


def verify_shared_target(work, part):
    group=work.CAMSetup.CAMGroupCollection.FindObject('AICNC_WORKPIECE')
    b=work.CAMSetup.CAMGroupCollection.CreateMillGeomBuilder(group)
    try:
        require({o.Tag for o in objects(b.PartGeometry)}=={part.Tag}, 'operation_cap_leaked_into_shared_workpiece')
    finally:b.Destroy()


def configure(work, builder, spec, faces, tool, ownership):
    import NXOpen
    import NXOpen.CAM
    import NXOpen.Features
    c=validate_contract(spec['geometry'],spec['parameters'],tool)
    part=source_check(work,c,faces)
    verify_shared_target(work,part)
    require(not any(b.Name==spec['name']+'__FLOOR_CAP' for b in work.Bodies), 'circular_floor_operation_already_created')
    z=c['axis_PCS'];seed=[1.,0.,0.] if abs(z[0])<.8 else [0.,1.,0.]
    x=[a-dot(seed,z)*b for a,b in zip(seed,z)];n=math.sqrt(dot(x,x));x=[v/n for v in x]
    y=[z[1]*x[2]-z[2]*x[1],z[2]*x[0]-z[0]*x[2],z[0]*x[1]-z[1]*x[0]]
    center=NXOpen.Point3d(*map(float,c['center_PCS_mm']))
    arc=work.Curves.CreateArc(center,NXOpen.Vector3d(*x),NXOpen.Vector3d(*y),float(c['diameter_mm']/2),0.,2*math.pi)
    pb=work.Features.CreateBoundedPlaneBuilder(None)
    try:
        pb.BoundingCurves.DistanceTolerance=.0001;pb.BoundingCurves.ChainingTolerance=.0001
        rule=work.ScRuleFactory.CreateRuleCurveDumb([arc])
        pb.BoundingCurves.AddToSection([rule],arc,None,None,center,NXOpen.Section.Mode.Create)
        sheet=pb.CommitFeature().GetBodies()[0]
    finally:pb.Destroy()
    sheet.SetName(spec['name']+'__FLOOR_CAP');disk=sheet.GetFaces()[0]
    # Never attach aicnc_face_id to a derived cap: the source namespace remains bijective.
    disk.SetUserAttribute('aicnc_source_floor_id',-1,c['floor_face_id'],NXOpen.Update.Option.Now)
    if 'bounded_flat_milling' in spec['geometry']:disk.SetUserAttribute('aicnc_bounded_flat_binding_hash',-1,spec['geometry']['bounded_flat_milling']['binding']['binding_hash'],NXOpen.Update.Option.Now)
    disk.SetUserAttribute('aicnc_circular_floor_contract',-1,json.dumps(c,sort_keys=True),NXOpen.Update.Option.Now)
    for geometry,entities in [(builder.PartGeometry,[part,sheet]),(builder.CutAreaGeometry,[disk])]:
        local_geometry(geometry,entities,NXOpen.CAM,NXOpen.ObjectList.DeleteOption.NoDelete,ownership)
    builder.CutParameters.FloorSameAsPartStock=False
    entry_settings(builder,spec['parameters'],write=True)
    sheet.Blank();arc.Blank()


def verify(work, builder, spec, faces):
    import NXOpen
    import NXOpen.UF
    c=spec['geometry']['circular_floor'];part=source_check(work,c,faces)
    verify_shared_target(work,part)
    selected=objects(builder.CutAreaGeometry)
    require(len(selected)==1 and isinstance(selected[0],NXOpen.Face), 'circular_cap_face_required')
    disk=selected[0];sheet=disk.GetBody()
    if 'bounded_flat_milling' in spec['geometry']:require(disk.GetUserAttributeAsString('aicnc_bounded_flat_binding_hash',NXOpen.NXObject.AttributeType.String,-1)==spec['geometry']['bounded_flat_milling']['binding']['binding_hash'],'bounded_flat_native_binding_changed')
    require(sheet.Name==spec['name']+'__FLOOR_CAP' and sheet.Tag!=part.Tag, 'circular_cap_identity_mismatch')
    require(not disk.HasUserAttribute('aicnc_face_id',NXOpen.NXObject.AttributeType.String,-1), 'derived_cap_must_not_alias_source_face')
    require(disk.GetUserAttributeAsString('aicnc_source_floor_id',NXOpen.NXObject.AttributeType.String,-1)==c['floor_face_id'], 'circular_cap_source_mismatch')
    require(json.loads(disk.GetUserAttributeAsString('aicnc_circular_floor_contract',NXOpen.NXObject.AttributeType.String,-1))==c, 'circular_cap_contract_changed')
    require({o.Tag for o in objects(builder.PartGeometry)}=={part.Tag,sheet.Tag}, 'full_target_and_operation_cap_required')
    info=NXOpen.UF.UFSession.GetUFSession().Modeling.AskFaceData(disk.Tag)
    require(info[0]==22 and len(sheet.GetFaces())==1, 'circular_cap_plane_required')
    axis=c['axis_PCS'];r=c['diameter_mm']/2
    require(abs(abs(dot(info[2],axis))-1)<1e-6, 'circular_cap_orientation_changed')
    expected=[c['center_PCS_mm'][i]+sign*r*math.sqrt(max(0.,1-axis[i]**2)) for sign in (-1,1) for i in range(3)]
    require(all(abs(a-b)<1e-4 for a,b in zip(info[3],expected)), 'circular_cap_bounds_changed')
    m=work.MeasureManager.NewFaceProperties(work.UnitCollection.FindObject('SquareMilliMeter'),work.UnitCollection.FindObject('MilliMeter'),.999,[disk])
    try:require(abs(m.Area-math.pi*r*r)<max(1e-4,math.pi*r*r*1e-7), 'circular_cap_area_changed')
    finally:m.Dispose()
    entry_settings(builder,spec['parameters'])
    return [c['floor_face_id']]
