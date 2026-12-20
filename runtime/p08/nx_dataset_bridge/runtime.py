"""Runs inside NX. All selections are bound to the imported sample's Face IDs."""

import json

import math

from pathlib import Path

import NXOpen

import NXOpen.CAM

import NXOpen.UF

from nx_dataset_bridge.nx_compiler import circular_floor





def dump(path, data):

    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")





def dot(a, b):

    return sum(x*y for x,y in zip(a,b))





def sub(a, b):

    return [x-y for x,y in zip(a,b)]





def norm(a):

    return math.sqrt(dot(a,a))





def mapped_faces(work):

    result = {}

    for body in work.Bodies:

        for face in body.GetFaces():

            if face.HasUserAttribute("aicnc_face_id", NXOpen.NXObject.AttributeType.String, -1):

                from nx_dataset_bridge.nx_compiler.face_correspondence import aliases
                for fid in aliases(face):
                    if fid in result:
                        raise ValueError("duplicate_persistent_face_id")
                    result[fid] = face

    return result





def map_faces(work, folder, desc):

    uf = NXOpen.UF.UFSession.GetUFSession().Modeling

    bodies = list(work.Bodies)

    if len(bodies) != 1:

        raise ValueError("expected_one_imported_solid")

    body = bodies[0]

    labels = json.loads((folder / "inputs/manufacturing_objects.json").read_text(encoding="utf-8"))

    mesh = json.loads((folder / "inputs/mesh.json").read_text(encoding="utf-8"))

    triangles = {f["face_id"]: f["positions"] for f in mesh["faces"]}

    exact_areas={}

    if 'face_area_evidence' in desc:

        from nx_dataset_bridge.nx_compiler.surface_area_binding import validate as validate_areas

        exact_areas=validate_areas(desc['face_area_evidence'],folder/'inputs/part.step',desc['part']['face_id_namespace'],labels['registry']['faces'])

    faces = list(body.GetFaces())

    if len(faces) != len(labels["registry"]["faces"]) or any(not row.get('analytic') for row in labels['registry']['faces']):
        from nx_dataset_bridge.nx_compiler.face_correspondence import map_import
        return map_import(work,folder,desc,labels,mesh,exact_areas)

    au = work.UnitCollection.FindObject("SquareMilliMeter")

    lu = work.UnitCollection.FindObject("MilliMeter")

    records = []

    for face in faces:

        # Obliquely trimmed cylinders need accurate integration before applying

        # the unchanged area identity threshold. Coarse integration can reject

        # an otherwise identical analytic face despite zero surface distance.

        m = work.MeasureManager.NewFaceProperties(au, lu, 0.999999, [face])

        area = m.Area

        m.Dispose()

        records.append((face, area, uf.AskFaceData(face.Tag)))

    matched, rows = {}, []

    for src in labels["registry"]["faces"]:

        fid = src["face_id"]

        analytic = src["analytic"]

        points = triangles[fid]

        vertices = list(dict.fromkeys(tuple(points[i:i+3]) for i in range(0,len(points),3)))

        stride = max(1,len(vertices)//32)

        probes = vertices[::stride]

        candidates = []

        for face, area, info in records:

            kind, point, axis, box, radius, half_angle, direction = info

            expected_area=exact_areas.get(fid,src['area'])

            if abs(area-expected_area) > max(0.002,expected_area*1e-5):

                continue

            if analytic["kind"] == "plane":

                n = analytic["normal"]

                if kind != 22 or abs(abs(dot(n,axis))-1)>1e-5 or abs(dot(n,point)-analytic["signed_offset"])>0.001:

                    continue

            elif analytic["kind"] == "cylinder":

                a = analytic["axis"]

                delta = sub(point,a["closest_point_to_origin"])

                perpendicular = sub(delta,[dot(delta,a["direction"])*x for x in a["direction"]])

                if kind != 16 or abs(radius-analytic["radius"])>0.001 or abs(abs(dot(axis,a["direction"]))-1)>1e-5 or norm(perpendicular)>0.001:

                    continue

            elif analytic["kind"] == "cone":

                a = analytic["axis"]

                delta = sub(point,a["closest_point_to_origin"])

                perpendicular = sub(delta,[dot(delta,a["direction"])*x for x in a["direction"]])

                # NX's reference radius is located at its own reference point;

                # compare the actual trimmed surface probes below, not radii

                # attached to different OCCT/NX parametrization origins.

                if (kind != 17 or abs(abs(math.degrees(half_angle))-abs(analytic["semi_angle_deg"]))>1e-5

                        or abs(abs(dot(axis,a["direction"]))-1)>1e-5 or norm(perpendicular)>0.001):

                    continue

            else:

                raise ValueError("unsupported_analytic_face: " + analytic["kind"])

            distances = [uf.AskMinimumDist(0,face.Tag,1,list(p),0,[0.,0.,0.])[0] for p in probes]

            if distances and max(distances)<=0.001:

                candidates.append((face, area, max(distances)))

        if len(candidates) != 1:

            raise ValueError("ambiguous_or_missing_face: %s candidates=%d" % (fid,len(candidates)))

        face,area,distance=candidates[0]

        if face.Tag in matched:

            raise ValueError("face_mapping_not_bijective")

        matched[face.Tag]=fid

        face.SetUserAttribute("aicnc_face_id",-1,fid,NXOpen.Update.Option.Now)

        rows.append(dict(face_id=fid,nx_journal_id=face.JournalIdentifier,nx_tag=int(face.Tag),area_mm2=area,max_surface_distance_mm=distance))

    for src in labels["registry"]["faces"]:

        face = next(f for f,_,_ in records if matched[f.Tag]==src["face_id"])

        adjacent = {matched[f.Tag] for edge in face.GetEdges() for f in edge.GetFaces() if f.Tag!=face.Tag}

        if adjacent != set(src["adjacent_face_ids"]):

            raise ValueError("adjacency_mismatch: "+src["face_id"])

    body.SetName("AICNC_PART")

    mass,_=uf.AskMassProps3d([body.Tag],1,1,4,1.0,1,[0.999]+[0.0]*10)

    boxes=[info[3] for _,_,info in records]

    bbox=[min(b[i] for b in boxes) for i in range(3)]+[max(b[i] for b in boxes) for i in range(3,6)]

    result=dict(status="passed",face_id_namespace=desc["part"]["face_id_namespace"],rows=rows,

                method="analytic_surface_area_surface_points_bijection_adjacency",volume_mm3=mass[1]*1e9,bbox_mm=bbox)

    dump(folder/"face_map.json",result)

    work.SetUserAttribute("aicnc_sample_id",-1,desc["part"]["sample_id"],NXOpen.Update.Option.Now)

    return result





def add_geometry(builder, prop, entities):

    geom=getattr(builder,prop)

    item=geom.GeometryList.FindItem(0) if geom.GeometryList.Length else geom.CreateGeometrySet()

    item.Selection.Add(entities)

    if not geom.GeometryList.Length:

        geom.GeometryList.Append(item)





def explicit_feeds(builder, parameters):

    feeds = builder.FeedsBuilder

    feeds.SpindleRpmToggle = 1

    for name, key in (("SpindleRpmBuilder","spindle_rpm"), ("FeedCutBuilder","feed_mm_min"),

                      ("FeedApproachBuilder","approach_feed_mm_min"), ("FeedRetractBuilder","retract_feed_mm_min")):

        if key not in parameters:

            continue

        value = getattr(feeds,name)

        if hasattr(value,"InheritanceStatus"):

            value.InheritanceStatus = False

        if name != "SpindleRpmBuilder" and hasattr(value,"Unit"):

            value.Unit = NXOpen.CAM.FeedRateUnit.PerMinute

        value.Value = float(parameters[key])





def indexed_setups(work, desc, create=False):

    collection=work.CAMSetup.CAMGroupCollection

    root=collection.FindObject("AICNC_WORKPIECE")

    rows=[]

    for spec in desc["process_plan"]["setups"]:

        if "geometry_name" not in spec:

            continue

        if create:

            group=collection.CreateGeometry(root,"mill_planar","MCS",NXOpen.CAM.NCGroupCollection.UseDefaultName.FalseValue,spec["geometry_name"])

            work.CAMSetup.SetTemplateStatus([group],False,False)

        else:

            group=collection.FindObject(spec["geometry_name"])

        if group.GetParent().Tag != root.Tag:

            raise ValueError("indexed_setup_must_share_original_workpiece")

        b=collection.CreateMillOrientGeomBuilder(group)

        try:

            if create:

                cs=work.CoordinateSystems.CreateCoordinateSystem(NXOpen.Point3d(*spec["origin"]),

                    NXOpen.Vector3d(*spec["x_axis"]),NXOpen.Vector3d(*spec["y_axis"]))

                b.McsLocationMode=NXOpen.CAM.OrientGeomBuilder.McsLocationModes.Specify

                b.Mcs=cs

                b.Rcs=cs

                b.LinkRcsToMcs=True

                b.FixtureOffsetBuilder.Value=len(rows)+1

                b.SetCsysPurposeMode(NXOpen.CAM.OrientGeomBuilder.CsysPurposeModes.Main)

                b.SetToolAxisMode(NXOpen.CAM.OrientGeomBuilder.ToolAxisModes.PositiveZOfMcs)

                b.Commit()

            matrix=b.Mcs.Orientation.Element

            origin=b.Mcs.Origin

            actual=dict(origin=[origin.X,origin.Y,origin.Z],x_axis=[matrix.Xx,matrix.Xy,matrix.Xz],

                        y_axis=[matrix.Yx,matrix.Yy,matrix.Yz],z_axis=[matrix.Zx,matrix.Zy,matrix.Zz])

            for key,values in actual.items():

                if any(abs(a-c)>1e-7 for a,c in zip(values,spec[key])):

                    raise ValueError("native_setup_frame_mismatch: "+spec["id"]+" "+key)

            rows.append(dict(setup_id=spec["id"],name=group.Name,shared_workpiece=root.Name,**actual))

        finally:

            b.Destroy()

    return rows





def configure_pocket(work, desc, spec):

    from nx_dataset_bridge.nx_compiler.geometry_ownership import TemporaryGeometrySets

    setup=work.CAMSetup

    op=setup.CAMOperationCollection.FindObject(spec["name"])

    faces=mapped_faces(work)
    from nx_dataset_bridge.nx_compiler.face_correspondence import require_complete_selection
    for fid in set(spec['geometry'].get('floor_face_ids',[])+spec['geometry'].get('wall_face_ids',[])):
        require_complete_selection(faces[fid],spec['geometry'])

    b=setup.CAMOperationCollection.CreateBuilder(op)

    ownership=TemporaryGeometrySets()

    p=spec["parameters"]

    try:

        if 'wall_grouping' in spec['geometry']:

            from nx_dataset_bridge.nx_compiler import wall_grouping

            wall_grouping.check(work,spec,faces,desc['manufacturing_context']['tools'][spec['tool_id']])

            wall_grouping.persist(op,spec['geometry']['wall_grouping'])

        if "approach_axis" in spec["geometry"]:

            axis=spec["geometry"]["approach_axis"]

            uf=NXOpen.UF.UFSession.GetUFSession().Modeling

            stock=next(body for body in work.Bodies if body.Name=="AICNC_STOCK")

            from nx_dataset_bridge.nx_compiler.directional_bounds import maximum_projection

            top=maximum_projection(uf,stock,axis)

            floor=min(dot(uf.AskFaceData(faces[f].Tag)[1],axis) for f in spec["geometry"]["floor_face_ids"])

            from nx_dataset_bridge.nx_compiler.stock_access_guard import assess

            frame=next(s for s in desc['process_plan']['setups'] if s['id']==spec['setup_id'])

            guard=assess(top,floor,axis,spec['geometry'],

                         desc['manufacturing_context']['tools'][spec['tool_id']],p,frame['origin'])

            op.SetUserAttribute('aicnc_stock_access_guard',-1,json.dumps(guard,sort_keys=True),NXOpen.Update.Option.Now)

        if 'circular_floor' in spec['geometry']:

            circular_floor.configure(work,b,spec,faces,desc['manufacturing_context']['tools'][spec['tool_id']],ownership)

        else:

            add_geometry(b,"CutAreaGeometry",[faces[f] for f in spec["geometry"]["floor_face_ids"]])

        from nx_dataset_bridge.nx_compiler.planar_region_boundary import apply as bind_region_boundary
        bind_region_boundary(b, spec['geometry'], faces, write=True)

        b.CutParameters.PartStock.Value=p["wall_stock_mm"]

        b.CutParameters.FloorStock.Value=p["floor_stock_mm"]

        explicit_feeds(b,p)

        b.DepthPerCut.Value=float(p["depth_per_cut_mm"])

        b.SafeClearance.Value=float(p.get('safe_clearance_distance_mm',p["clearance_mm"]))

        if not b.Validate():

            raise ValueError("pocket_builder_invalid")

        b.Commit()

    finally:

        try:

            ownership.restore()

        finally:

            b.Destroy()

    return dict(name=op.Name,feature_links=spec["feature_links"],stock=spec["parameters"])





def deep_cycle(builder, parameters, verify_only=False):

    """Explicit NX segmented cycle; this does not implement a pecking cycle."""

    c = builder.CycleTable

    if c.CycleType != parameters["native_cycle_name"]:

        raise ValueError("deep_cycle_template_or_locale_mismatch: " + str(c.CycleType))

    step = c.AxialStepover

    feed_fields = {"FeedFirstCutBuilder": "first_cut_feed_mm_min",

                   "FeedLastCutBuilder": "last_cut_feed_mm_min",

                   "FeedCrossoverBuilder": "crossover_feed_mm_min",

                   "FeedStepoverBuilder": "stepover_feed_mm_min"}

    events = [getattr(c,n) for n in (

        "DwellAtDepth", "DwellAtFinalDepth", "DwellAtStartPoint", "DwellBeforeCut",

        "DwellBeforeEngage", "DwellBeforeRetract", "CoolantBeforeCut",

        "CoolantBeforeEngage", "CoolantBeforeRetract", "SpindleBeforeEngage", "SpindleBeforeRetract")]

    if not verify_only:

        c.MotionOutput = c.MotionOutputTypes.SingleMoves

        c.FirstCutMode = c.CutMode.Off

        c.LastCutMode = c.CutMode.Off

        c.StepRetract.IsActive = False

        c.StepClearanceStatus = False

        c.DwellValue = c.DwellFinalValue = c.DwellStartValue = 0.

        step.StepoverType = step.StepoverTypes.Constant

        step.DistanceBuilder.Value = parameters["segment_depth_mm"]

        for event in events:

            event.IsActive = False

        for attr, key in feed_fields.items():

            field = getattr(builder.FeedsBuilder, attr)

            field.InheritanceStatus = False

            # Template defaults include Rapid/CutPercent. Value alone is not

            # mm/min and Rapid is normalized to zero when NX commits the builder.

            field.Unit = NXOpen.CAM.FeedRateUnit.PerMinute

            field.Value = parameters[key]

    if (c.MotionOutput != c.MotionOutputTypes.SingleMoves or

            c.FirstCutMode != c.CutMode.Off or c.LastCutMode != c.CutMode.Off or

            c.StepRetract.IsActive or c.StepClearanceStatus or any(e.IsActive for e in events) or

            step.StepoverType != step.StepoverTypes.Constant or

            abs(step.DistanceBuilder.Value-parameters["segment_depth_mm"]) > 1e-6):

        raise ValueError("native_deep_cycle_settings_mismatch")

    for attr, key in feed_fields.items():

        field = getattr(builder.FeedsBuilder, attr)

        if field.Unit != NXOpen.CAM.FeedRateUnit.PerMinute or field.InheritanceStatus:

            raise ValueError("native_deep_feed_unit_or_inheritance_mismatch: " + key)

        if abs(field.Value-parameters[key]) > 1e-6:

            raise ValueError("native_deep_feed_mismatch: " + key)

    return dict(cycle_name=c.CycleType, segment_depth_mm=step.DistanceBuilder.Value,

                motion="single_moves_segmented_not_peck", auxiliary_events="disabled_geometry_only")





def create_drill(work, desc, spec):

    setup=work.CAMSetup

    coll=setup.CAMGroupCollection

    tool_spec=desc["manufacturing_context"]["tools"][spec["tool_id"]]

    try:

        tool=coll.FindObject(spec["tool_id"])

    except NXOpen.NXException:

        if spec.get('native_template') in ('SPOT_DRILLING','BORING_REAMING','TAPPING'):
            raise ValueError('bound_spot_drill_tool_required')

        tool=coll.CreateTool(setup.GetRoot(NXOpen.CAM.CAMSetup.View.MachineTool),"hole_making","STD_DRILL",NXOpen.CAM.NCGroupCollection.UseDefaultName.FalseValue,spec["tool_id"])

        tb=coll.CreateDrillStdToolBuilder(tool)

        try:

            if not isinstance(tb,NXOpen.CAM.DrillStdToolBuilder):

                raise ValueError("NX_substituted_drill_tool_template")

            tb.TlDiameterBuilder.Value=tool_spec["diameter_mm"]

            tb.TlFluteLnBuilder.Value=tool_spec["flute_length_mm"]

            tb.TlHeightBuilder.Value=tool_spec["length_mm"]

            tb.TlPointAngBuilder.Value=float(tool_spec["tip_angle_deg"])

            tool_number=list(desc["manufacturing_context"]["tools"]).index(spec["tool_id"])+1

            tb.TlNumberBuilder.Value=tool_number

            tb.TlAdjRegBuilder.Value=tool_number

            for section_builder,sections in ((tb.ShankSectionBuilder,[dict(lower_diameter=tool_spec["diameter_mm"],upper_diameter=tool_spec["diameter_mm"],length=tool_spec["length_mm"]-tool_spec["flute_length_mm"])]),(tb.HolderSectionBuilder,[desc["manufacturing_context"]["holder"]])):

                while section_builder.NumberOfSections:

                    section_builder.Delete(section_builder.NumberOfSections-1)

                for i,section in enumerate(sections):

                    section_builder.AddByUpperDiameter(i,section["lower_diameter"],section["length"],section["upper_diameter"],0.0)

            tb.Commit()

        finally:

            tb.Destroy()

        setup.SetTemplateStatus([tool],False,False)

    geo=spec["geometry"]

    parent=coll.FindObject(spec["geometry"].get("parent_geometry","AICNC_WORKPIECE"))

    group=coll.CreateGeometry(parent,"hole_making","HOLE_BOSS_GEOM",NXOpen.CAM.NCGroupCollection.UseDefaultName.FalseValue,spec["name"]+"_GEOM")

    hb=coll.CreateHoleBossGeometryBuilder(group)

    face=mapped_faces(work)[geo["face_ids"][0]]
    from nx_dataset_bridge.nx_compiler.face_correspondence import require_complete_selection
    require_complete_selection(face,geo)

    try:

        native_features=hb.FeatureGeometry.CreateFeatures([face],"HOLE")

        if len(native_features) == 1 and geo.get('approach_axis') is not None and not any(k in geo for k in ('two_sided_drilling','local_void_drilling','external_guided_drilling','capped_bore_prebore','entrance_cone_drilling')):
            from .nx_compiler.hole_axis import orient_new_feature

            orient_new_feature(native_features[0], geo['approach_axis'])

        if len(native_features)!=1:

            raise ValueError("expected_one_native_hole_from_source_face")

        native_features[0].SetUserAttribute("aicnc_source_face_id",-1,geo["face_ids"][0],NXOpen.Update.Option.Now)

        hb.Commit()

    finally:

        hb.Destroy()

    if spec["strategy"] not in {"DRILLING", "DEEP_HOLE_DRILLING"}:

        raise ValueError("unsupported_native_drill_strategy")

    template=spec.get("native_template",spec["strategy"])

    if template not in {"DRILLING","DEEP_HOLE_DRILLING","SPOT_DRILLING","BORING_REAMING","TAPPING"}:raise ValueError("unsupported_native_drill_template")

    op=setup.CAMOperationCollection.Create(coll.FindObject("AICNC_PROGRAM"),coll.FindObject("AICNC_METHOD"),tool,group,"hole_making",template,NXOpen.CAM.OperationCollection.UseDefaultName.FalseValue,spec["name"])

    setup.SetTemplateStatus([op,group],False,False)

    b=setup.CAMOperationCollection.CreateBuilder(op)

    try:

        if any(k in geo for k in ('two_sided_drilling','local_void_drilling','external_guided_drilling','capped_bore_prebore','entrance_cone_drilling')):
            from .nx_compiler.hole_feature_isolation import configure as configure_local_hole

            configure_local_hole(b,geo,NXOpen)

            if any(k in geo for k in ('local_void_drilling','external_guided_drilling','capped_bore_prebore','entrance_cone_drilling')):
                feature=b.GetFeatureGeometry().GetFeatureSet(0).GetFeature()
                depth=(geo['external_guided_drilling']['binding']['evidence']['final_cylinder_depth_mm']
                       if 'external_guided_drilling' in geo else geo['depth_mm'])
                feature.OverrideAttributeValue('DEPTH',float(depth))
                feature.OverrideAttributeValue('DIAMETER_1',float(geo['diameter_mm']))

        explicit_feeds(b,spec["parameters"])

        b.SafeClearance.Value=float(spec["parameters"].get('safe_clearance_distance_mm',spec["parameters"]["clearance_mm"]))

        b.RetractDistance.Value=float(spec["parameters"].get("retract_distance_mm",5.0))

        b.HoleDepthType=b.HoleDepthTypes.Rule

        b.PredefinedDepth.Status=True

        b.PredefinedDepth.Type=b.PredefinedDepth.Types.Value

        b.PredefinedDepth.Value=float(spec["parameters"]["axial_depth_mm"])

        if spec["strategy"] == "DEEP_HOLE_DRILLING":

            deep_cycle(b, spec["parameters"])

        if not b.Validate():

            raise ValueError("drilling_builder_invalid")

        b.Commit()

    finally:

        b.Destroy()

    return dict(name=op.Name,feature_links=spec["feature_links"],tool_diameter_mm=tool_spec["diameter_mm"])





def selection_faces(selection):

    faces=[]

    for obj in selection:

        if isinstance(obj,NXOpen.Face): faces.append(obj)

        elif isinstance(obj,NXOpen.ScCollector): faces.extend(selection_faces(obj.GetObjects()))

        elif hasattr(obj,"GetFaces"): faces.extend(selection_faces(obj.GetFaces()))

        else: raise ValueError("unsupported_native_selection_object: "+type(obj).__name__)

    return faces





def verify_selection(work,spec):

    setup=work.CAMSetup

    op=setup.CAMOperationCollection.FindObject(spec["name"])

    if op.GetParent(NXOpen.CAM.CAMSetup.View.MachineTool).Name!=spec["tool_id"]:

        raise ValueError("native_tool_binding_mismatch: "+op.Name)

    if "parent_geometry" in spec["geometry"]:

        parent=op.GetParent(NXOpen.CAM.CAMSetup.View.Geometry)

        if spec["strategy"] in {"DRILLING", "DEEP_HOLE_DRILLING", "PECK_DRILLING", "EXTERNAL_GUIDED_DRILLING", "SPOT_DRILLING", "REAMING", "BORING", "TAPPING"}:

            parent=parent.GetParent()

        if parent.Name!=spec["geometry"]["parent_geometry"]:

            raise ValueError("native_operation_setup_mismatch: "+op.Name)

    if spec['strategy'] in {'BOUND_FORM_MILLING','BOUND_BORE_MILLING'}:
        from nx_dataset_bridge.nx_compiler.form_motion import readback as form_readback
        return form_readback(work,op,spec['geometry']['form_motion'])['selected_face_ids']
    if spec["strategy"] in {"CAVITY_MILL", "CIRCULAR_FLOOR_CAVITY"}:
        b=setup.CAMOperationCollection.CreateBuilder(op)

        geometry=b.CutAreaGeometry

        expected=spec["geometry"]["floor_face_ids"]

    else:

        b=setup.CAMGroupCollection.CreateHoleBossGeometryBuilder(op.GetParent(NXOpen.CAM.CAMSetup.View.Geometry))

        geometry=b.FeatureGeometry

        expected=spec["geometry"]["face_ids"]

    try:

        if spec['strategy'] in {'CAVITY_MILL', 'CIRCULAR_FLOOR_CAVITY'} and 'circular_floor' in spec['geometry']:

            return circular_floor.verify(work,b,spec,mapped_faces(work))

        from nx_dataset_bridge.nx_compiler.planar_region_boundary import apply as check_region_boundary
        check_region_boundary(b, spec['geometry'], mapped_faces(work))

        if 'wall_grouping' in spec['geometry']:

            from nx_dataset_bridge.nx_compiler import wall_grouping

            wall_grouping.verify(op,spec['geometry']['wall_grouping'])

            wall_grouping.check(work,spec,mapped_faces(work))

        faces=[]

        for i in range(geometry.GeometryList.Length):

            faces.extend(selection_faces(geometry.GeometryList.FindItem(i).Selection.GetArray()))

        if spec['strategy'] in {'DRILLING','DEEP_HOLE_DRILLING','PECK_DRILLING','EXTERNAL_GUIDED_DRILLING','SPOT_DRILLING','REAMING','BORING','TAPPING'}:
            from nx_dataset_bridge.nx_compiler.face_correspondence import verify_hole_selection
            return verify_hole_selection(faces,spec['geometry'],mapped_faces(work))

        actual={f.GetUserAttributeAsString("aicnc_face_id",NXOpen.NXObject.AttributeType.String,-1) for f in faces}

        if actual!=set(expected): raise ValueError("native_face_selection_mismatch: "+op.Name)

        return sorted(actual)

    finally:

        b.Destroy()





def verify(work, folder, desc):

    setup=work.CAMSetup

    setup_records=indexed_setups(work,desc)

    ops=[setup.CAMOperationCollection.FindObject(o["name"]) for o in desc["process_plan"]["operations"]]

    if not ops:

        raise ValueError("empty_operation_set")

    records=[]

    tools=[]

    for tid,spec in desc["manufacturing_context"]["tools"].items():

        tool=setup.CAMGroupCollection.FindObject(tid)

        b=(setup.CAMGroupCollection.CreateDrillStdToolBuilder(tool) if spec["type"]=="drill"

           else setup.CAMGroupCollection.CreateMillToolBuilder(tool))

        try:

            if spec["type"]=="drill" and not isinstance(b,NXOpen.CAM.DrillStdToolBuilder):

                raise ValueError("wrong_native_drill_type: "+tid)

            row=dict(id=tid,builder_type=type(b).__name__,diameter_mm=b.TlDiameterBuilder.Value,

                     flute_length_mm=b.TlFluteLnBuilder.Value,length_mm=b.TlHeightBuilder.Value,

                     tool_number=b.TlNumberBuilder.Value,holder_sections=b.HolderSectionBuilder.NumberOfSections,

                     shank_sections=b.ShankSectionBuilder.NumberOfSections)

            if spec["type"]=="drill":

                row["tip_angle_deg"]=b.TlPointAngBuilder.Value

            for key in ("diameter_mm","flute_length_mm","length_mm","tip_angle_deg"):

                if key in spec and abs(row[key]-spec[key])>1e-6:

                    raise ValueError("native_tool_parameter_mismatch: %s %s" % (tid,key))

            if not row["holder_sections"] or not row["shank_sections"]:

                raise ValueError("native_tool_sections_missing: "+tid)

            tools.append(row)

        finally:

            b.Destroy()

    for op,spec in zip(ops,desc["process_plan"]["operations"]):

        r=dict(name=op.Name,has_path=op.GetToolpathLength()>0.01,total_length_mm=op.GetToolpathLength(),cutting_length_mm=op.GetToolpathCuttingLength(),selected_face_ids=verify_selection(work,spec))

        if not r["has_path"] or r["cutting_length_mm"]<=0.01:

            raise ValueError("empty_toolpath: "+op.Name)

        b=setup.CAMOperationCollection.CreateBuilder(op)

        try:

            r["spindle_rpm"]=b.FeedsBuilder.SpindleRpmBuilder.Value

            r["spindle_output_enabled"]=b.FeedsBuilder.SpindleRpmToggle!=0

            r["feed_mm_min"]=b.FeedsBuilder.FeedCutBuilder.Value

            r["clearance_mm"]=b.SafeClearance.Value

            if abs(r["clearance_mm"]-spec["parameters"]["clearance_mm"])>1e-6:

                raise ValueError("native_clearance_mismatch: "+op.Name)

            if spec["strategy"] in {"CAVITY_MILL", "CIRCULAR_FLOOR_CAVITY"}:

                values=dict(wall_stock_mm=b.CutParameters.PartStock.Value,floor_stock_mm=b.CutParameters.FloorStock.Value,

                            depth_per_cut_mm=b.DepthPerCut.Value,approach_feed_mm_min=b.FeedsBuilder.FeedApproachBuilder.Value,

                            retract_feed_mm_min=b.FeedsBuilder.FeedRetractBuilder.Value)

                for key,value in values.items():

                    if key in spec["parameters"] and abs(value-spec["parameters"][key])>1e-6:

                        raise ValueError("native_milling_parameter_mismatch: "+key)

                r.update(values)

            if spec["strategy"] in {"DRILLING", "DEEP_HOLE_DRILLING"}:

                r["axial_depth_mm"]=b.PredefinedDepth.Value

                if b.HoleDepthType!=b.HoleDepthTypes.Rule or not b.PredefinedDepth.Status or abs(r["axial_depth_mm"]-spec["parameters"]["axial_depth_mm"])>1e-6:

                    raise ValueError("native_drill_depth_mismatch: "+op.Name)

                if spec["strategy"] == "DEEP_HOLE_DRILLING":

                    r["deep_cycle"] = deep_cycle(b, spec["parameters"], verify_only=True)

            if not r["spindle_output_enabled"] or abs(r["spindle_rpm"]-spec["parameters"]["spindle_rpm"])>1e-6 or abs(r["feed_mm_min"]-spec["parameters"]["feed_mm_min"])>1e-6:

                raise ValueError("native_feeds_mismatch: "+op.Name)

        finally:

            b.Destroy()

        records.append(r)

    setup.GougeCheck(ops,True,True,True,0.0)

    for op,r in zip(ops,records):

        gres=op.GougeCheckResults

        if not op.GougeCheckStatus or gres is None:

            raise ValueError("gouge_check_not_completed: "+op.Name)

        from .nx_compiler.gouge_verification import result as clean_gouge_result

        r.update(clean_gouge_result(op,NXOpen),protected_stock_mm=0.)

    result=dict(status="passed" if all(r["gouges"]==0 and r["holder_collisions"]==0 for r in records) else "failed",operations=records,tools=tools,

                setups=setup_records,machine_collision="not_checked",fixture_collision="not_checked",full_holder_coverage="not_verified")

    dump(folder/"toolpath_verification.json",result)

    if result["status"]!="passed":

        raise ValueError("gouge_or_holder_collision: see toolpath_verification.json")

    return result





def facet_mesh(obj, max_triangles=None):

    if max_triangles is not None and (type(max_triangles) is not int or max_triangles <= 0):

        raise ValueError("invalid_IPW_triangle_budget")

    uf=NXOpen.UF.UFSession.GetUFSession().Facet

    triangles=[]

    facet=uf.CycleFacets(obj.Tag,-1)

    while facet != -1:

        count,vertices=uf.AskVerticesOfFacet(obj.Tag,facet)

        if count < 3:

            raise ValueError("invalid_IPW_facet_vertex_count")

        if max_triangles is not None and len(triangles)+count-2 > max_triangles:

            raise ValueError("IPW_resource_budget_exceeded_before_mesh_allocation")

        if vertices and isinstance(vertices[0],(int,float)):

            vertices=[vertices[i:i+3] for i in range(0,count*3,3)]

        if len(vertices)<count:

            raise ValueError("incomplete_IPW_facet_vertices")

        for i in range(1,count-1):

            triangles.append([list(vertices[0]),list(vertices[i]),list(vertices[i+1])])

        facet=uf.CycleFacets(obj.Tag,facet)

    if not triangles:

        raise ValueError("native_IPW_mesh_empty")

    volume=0.0

    for a,b,c in triangles:

        volume+=(a[0]*(b[1]*c[2]-b[2]*c[1])+a[1]*(b[2]*c[0]-b[0]*c[2])+a[2]*(b[0]*c[1]-b[1]*c[0]))/6.0

    return triangles,abs(volume)



def simulate(work,folder,desc,refresh_invalidated_path=None):

    setup=work.CAMSetup

    ops=[setup.CAMOperationCollection.FindObject(o["name"]) for o in desc["process_plan"]["operations"]]

    rows=[]

    for op in ops:

        from .nx_compiler.ipw_generation import generate as generate_current_ipw

        rows.append(generate_current_ipw(op,NXOpen.CAM.Operation.GenerateIpwStatus.NoPath,

                                         refresh_invalidated_path))

    # Show-IPW displays the selected operation's INPUT, not its final output.

    # A non-cutting end marker makes the input stock include every planned cut.

    last=ops[-1]

    coll=setup.CAMGroupCollection

    checkpoint=setup.CAMOperationCollection.Create(

        coll.FindObject("AICNC_PROGRAM"),last.GetParent(NXOpen.CAM.CAMSetup.View.MachineMethod),

        last.GetParent(NXOpen.CAM.CAMSetup.View.MachineTool),last.GetParent(NXOpen.CAM.CAMSetup.View.Geometry),

        "hole_making","MILL_CONTROL",NXOpen.CAM.OperationCollection.UseDefaultName.FalseValue,"AICNC_IPW_CHECKPOINT")

    setup.SetTemplateStatus([checkpoint],False,False)

    checkpoint.SetUserAttribute("aicnc_role",-1,"non_cutting_final_ipw_checkpoint",NXOpen.Update.Option.Now)

    ipw=checkpoint.GetInputIpw()

    if ipw is None:

        raise ValueError("native_ipw_not_returned")

    profile=desc.get("execution",{}).get("numerical_profile",{})

    mesh_evidence=None

    if profile.get('resource_budget',{}).get('id')=='ipw-stream-export/1.0':

        from nx_dataset_bridge.nx_compiler.ipw_stream import native as stream_ipw

        mesh_evidence=stream_ipw(ipw,profile,folder/'simulated_ipw_mesh.json')

        volume=mesh_evidence['volume_mm3'];facet_count=mesh_evidence['triangles']

    else:

        triangles,volume=facet_mesh(ipw,max_triangles=profile.get('ipw',{}).get('max_polygons'))

        facet_count=len(triangles)

        dump(folder/"simulated_ipw_mesh.json",dict(units="mm",source="NX_native_toolpath_IPW",triangles=triangles))

    ipw.SetName("AICNC_SIMULATED_IPW")

    uf=NXOpen.UF.UFSession.GetUFSession().Modeling

    parts={b.Name:b for b in work.Bodies}

    blank=parts["AICNC_STOCK"]

    original=parts["AICNC_PART"]

    def vol(b):

        mp,_=uf.AskMassProps3d([b.Tag],1,1,4,1.0,1,[0.999]+[0.0]*10)

        return mp[1]*1e9

    stock_volume=vol(blank)

    target_volume=vol(original)

    result=dict(status="completed",engine="NX2412 GenerateIpw + final checkpoint GetInputIpw",native_operations=rows,facet_count=facet_count,

                output_checkpoint=dict(name=checkpoint.Name,role="non_cutting_final_ipw_checkpoint",after_operation=last.Name),

                initial_volume_mm3=stock_volume,ipw_volume_mm3=volume,target_volume_mm3=target_volume,

                removed_volume_mm3=stock_volume-volume,net_volume_difference_from_target_mm3=volume-target_volume,

                residual_local_analysis="not_verified",machine_collision="not_run",production_released=False)

    if not 0 < volume < stock_volume-0.01:

        raise ValueError("native_ipw_has_no_material_removal")

    if mesh_evidence is not None:result['mesh_evidence']=mesh_evidence

    dump(folder/"material_removal.json",result)

    blank.Blank()

    original.Blank()

    ipw.Unblank()

    work.ModelingViews.WorkView.Fit()

    return result





def run_stage(description_path,stage,operation_id=None):

    path=Path(description_path)

    folder=path.parent

    desc=json.loads(path.read_text(encoding="utf-8"))

    session=NXOpen.Session.GetSession()

    work=session.Parts.Work

    if stage=="map":

        return map_faces(work,folder,desc)

    if not work or work.GetUserAttributeAsString("aicnc_sample_id",NXOpen.NXObject.AttributeType.String,-1)!=desc["part"]["sample_id"]:

        raise ValueError("active_part_does_not_match_sample")

    if stage=="stock":

        bodies=list(work.Bodies)

        if len(bodies)!=2:

            raise ValueError("expected_part_and_original_stock")

        stock=next(b for b in bodies if b.Name!="AICNC_PART")

        stock.SetName("AICNC_STOCK")

        stock.Blank()

        return dict(part_index=next(i for i,b in enumerate(bodies) if b.Name=="AICNC_PART"),stock_index=bodies.index(stock))

    if stage=="setups":

        return indexed_setups(work,desc,create=True)

    if stage=="operation":

        spec=next(o for o in desc["process_plan"]["operations"] if o["id"]==operation_id)

        return configure_pocket(work,desc,spec) if spec["strategy"]=="CAVITY_MILL" else create_drill(work,desc,spec)

    if stage=="verify":

        return verify(work,folder,desc)

    if stage=="simulate":

        return simulate(work,folder,desc)

    if stage=="reopen":

        name=work.FullPath

        work.Close(NXOpen.BasePart.CloseWholeTree.FalseValue,NXOpen.BasePart.CloseModified.CloseModified,None)

        reopened,load_status=session.Parts.OpenBaseDisplay(name)

        load_status.Dispose()

        session.Parts.SetWork(reopened)

        fmap=mapped_faces(reopened)

        if len(fmap)!=len(json.loads((folder/"face_map.json").read_text(encoding="utf-8"))["rows"]):

            raise ValueError("persistent_face_mapping_lost_on_reopen")

        final_ipw=[f for f in reopened.FacetedBodies if f.Name=="AICNC_SIMULATED_IPW"]

        final_state={}

        if operation_id=="final":

            if len(final_ipw)!=1:

                raise ValueError("final_ipw_not_persisted_on_reopen")

            triangles,volume=facet_mesh(final_ipw[0])

            final_state=dict(ipw_facet_count=len(triangles),ipw_volume_mm3=volume)

        return dict(status="passed",path=name,face_count=len(fmap),toolpaths=verify(reopened,folder,desc),**final_state)

    raise ValueError("unknown_stage")
