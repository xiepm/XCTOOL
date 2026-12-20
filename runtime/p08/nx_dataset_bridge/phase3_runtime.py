"""Native implementation of the immutable phase-3 projection, inside NX only."""
import hashlib
from contextlib import contextmanager
import json
from pathlib import Path

import NXOpen
import NXOpen.CAM
import NXOpen.UF

from nx_dataset_bridge import runtime as legacy
from nx_dataset_bridge import native_clearance
from nx_dataset_bridge.native_parameters import double, tool_geometry_description


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def tool_builder(work, tid, spec):
    tool = work.CAMSetup.CAMGroupCollection.FindObject(tid)
    collection = work.CAMSetup.CAMGroupCollection
    return collection.CreateMillToolBuilder(tool) if spec["type"] == "endmill" else collection.CreateDrillStdToolBuilder(tool)


def assemblies(work, desc, configure=False):
    rows = {}
    for tid, spec in desc["manufacturing_context"]["tools"].items():
        b = tool_builder(work, tid, spec)
        try:
            if configure:
                # NX2412 uf_param_indices.h: UF_PARAM_TL_ZMOUNT (1082)
                # is explicitly the distance from cutter tip to mounting point.
                b.TlZMountBuilder.Value = double(spec["stickout_mm"])
                b.TlZOffsetBuilder.Value = 0.
                b.TlShankDiaBuilder.Value = double(spec["shank_diameter_mm"])
                b.TlShankDiaBuilder.InheritanceStatus = False
                b.HolderSectionBuilder.TlHolderOffsetBuilder.Value = 0.
                require(b.Validate(), "native_tool_assembly_invalid:" + tid)
                b.Commit()
        finally:
            b.Destroy()
        b = tool_builder(work, tid, spec)
        try:
            require(b.HolderSectionBuilder.NumberOfSections == 1, "single_holder_section_required")
            low, length, angle, upper, corner = b.HolderSectionBuilder.GetAllParameters(b.HolderSectionBuilder.GetSection(0))
            holder = dict(lower_diameter=low, upper_diameter=upper, length=length)
            for key in holder:
                require(abs(holder[key]-desc["manufacturing_context"]["holder"][key]) < 1e-6, "native_holder_differs:"+key)
            row = dict(tool_id=tid, diameter_mm=b.TlDiameterBuilder.Value, flute_length_mm=b.TlFluteLnBuilder.Value,
                       overall_length_mm=b.TlHeightBuilder.Value, stickout_mm=b.TlZMountBuilder.Value,
                       shank_diameter_mm=b.TlShankDiaBuilder.Value, holder=holder,
                       holder_mount_reference="tool_tip_plus_stickout_along_positive_tool_axis",
                       holder_offset_mm=b.HolderSectionBuilder.TlHolderOffsetBuilder.Value,
                       z_offset_mm=b.TlZOffsetBuilder.Value, source="NX_parameter_readback_virtual_assembly",
                       real_inventory_verified=False)
            for key, source in (("diameter_mm", "diameter_mm"), ("flute_length_mm", "flute_length_mm"),
                                ("overall_length_mm", "length_mm"), ("stickout_mm", "stickout_mm"),
                                ("shank_diameter_mm", "shank_diameter_mm")):
                require(abs(row[key]-spec[source]) < 1e-6, "native_tool_differs:"+tid+":"+key)
            require(abs(row["holder_offset_mm"]) < 1e-6 and abs(row["z_offset_mm"]) < 1e-6, "native_mount_offsets_changed")
            rows[tid] = row
        finally:
            b.Destroy()
    return dict(tools=rows, production_released=False)


def operation_tolerances(builder, spec, configure=False):
    values = builder.CutParameters.Tolerances
    if configure:
        values.InheritanceStatus = False
        values.Value0 = double(spec["parameters"]["tolerance_in_mm"])
        values.Value1 = double(spec["parameters"]["tolerance_out_mm"])
    require(not values.InheritanceStatus, "native_tolerance_still_inherited:" + spec["id"])
    actual = dict(tolerance_in_mm=values.Value0, tolerance_out_mm=values.Value1)
    for key, value in actual.items():
        require(abs(value-spec["parameters"][key]) < 1e-9, "native_tolerance_mismatch:" + spec["id"] + ":" + key)
    if spec["strategy"] == "DRILLING":
        # Explicit native lowering of ordinary drilling, not a guessed
        # expansion of a compact CYCLE record in the evidence checker.
        cycle = builder.CycleTable
        if configure:
            cycle.MotionOutput = cycle.MotionOutputTypes.SingleMoves
        require(cycle.MotionOutput == cycle.MotionOutputTypes.SingleMoves,
                "native_drill_motion_output_mismatch:" + spec["id"])
        actual["drilling_motion_output"] = "SingleMoves"
    return actual


def configure_operation(work, desc, spec):
    if spec["strategy"] != "CAVITY_MILL":
        result = legacy.create_drill(work, tool_geometry_description(desc), spec)
        op = work.CAMSetup.CAMOperationCollection.FindObject(spec["name"])
        b = work.CAMSetup.CAMOperationCollection.CreateBuilder(op)
        try:
            operation_tolerances(b, spec, configure=True)
            require(b.Validate(), "native_drill_tolerance_builder_invalid")
            b.Commit()
        finally:
            b.Destroy()
        b = work.CAMSetup.CAMOperationCollection.CreateBuilder(op)
        try:
            result["computation_tolerances"] = operation_tolerances(b, spec)
        finally:
            b.Destroy()
        return result
    op = work.CAMSetup.CAMOperationCollection.FindObject(spec["name"])
    b = work.CAMSetup.CAMOperationCollection.CreateCavityMillingBuilder(op)
    try:
        faces = legacy.mapped_faces(work)
        legacy.add_geometry(b, "CutAreaGeometry", [faces[f] for f in spec["geometry"]["floor_face_ids"]])
        p = spec["parameters"]
        b.CutParameters.PartStock.Value = double(p["wall_stock_mm"])
        b.CutParameters.FloorStock.Value = double(p["floor_stock_mm"])
        legacy.explicit_feeds(b, p)
        b.DepthPerCut.Value = double(p["depth_per_cut_mm"])
        b.SafeClearance.Value = double(p["clearance_mm"])
        native_clearance.configure(work, b, desc, spec)
        operation_tolerances(b, spec, configure=True)
        require(b.Validate(), "native_cavity_builder_invalid")
        b.Commit()
    finally:
        b.Destroy()
    # These identifiers and constant-distance value are from local NX2412 SDK.
    uf = NXOpen.UF.UFSession.GetUFSession()
    uf.Param.SetIntValue(op.Tag, 270, 1)
    uf.Param.SetDoubleValue(op.Tag, 272, double(spec["parameters"]["width_per_cut_mm"]))
    b = work.CAMSetup.CAMOperationCollection.CreateBuilder(op)
    try:
        tolerances = operation_tolerances(b, spec)
        clearance = native_clearance.verify(b, desc, spec)
    finally:
        b.Destroy()
    return dict(name=op.Name, feature_links=spec["feature_links"], computation_tolerances=tolerances,
                native_clearance=clearance)


def checkpoint(work, desc):
    setup = work.CAMSetup
    last = setup.CAMOperationCollection.FindObject(desc["process_plan"]["operations"][-1]["name"])
    coll = setup.CAMGroupCollection
    op = setup.CAMOperationCollection.Create(coll.FindObject("AICNC_PROGRAM"),
        last.GetParent(NXOpen.CAM.CAMSetup.View.MachineMethod), last.GetParent(NXOpen.CAM.CAMSetup.View.MachineTool),
        last.GetParent(NXOpen.CAM.CAMSetup.View.Geometry), "hole_making", "MILL_CONTROL",
        NXOpen.CAM.OperationCollection.UseDefaultName.FalseValue, "AICNC_IPW_CHECKPOINT")
    setup.SetTemplateStatus([op], False, False)
    op.SetUserAttribute("aicnc_role", -1, "non_cutting_final_ipw_checkpoint", NXOpen.Update.Option.Now)
    return dict(name=op.Name, role="non_cutting_final_ipw_checkpoint")


@contextmanager
def ipw_preferences(desc):
    session = NXOpen.Session.GetSession()
    profile = desc["execution"]["numerical_profile"]["ipw"]
    updates = dict(IpwToleranceMode=NXOpen.CAM.Preferences.IpwToleranceModeTypes.NeedleCount,
        IpwNeedleCountCoarse=profile["needle_count"], IpwNeedleCountMedium=profile["needle_count"],
        IpwNeedleCountFine=profile["needle_count"], VisualizeChordalTolerance=double(profile["chordal_tolerance_mm"]),
        VisualizeAnimationAccuracy=NXOpen.CAM.Preferences.AnimationAccuracyTypes.Fine,
        VisualizeIpwModelRefinement=profile["model_refinement"])
    def read():
        builder = session.CAMSession.CreateCamPreferences()
        try:
            return {name: getattr(builder, name) for name in updates}
        finally:
            builder.Destroy()
    def write(values):
        builder = session.CAMSession.CreateCamPreferences()
        try:
            for name, value in values.items():
                setattr(builder, name, value)
            builder.Commit()
        finally:
            builder.Destroy()
    prior = read()
    evidence = dict(profile=profile, restored=False)
    try:
        write(updates)
        actual = read()
        require(actual == updates, "IPW_preference_readback_mismatch")
        evidence["native_readback"] = {name: str(value) for name, value in actual.items()}
        yield evidence
    finally:
        write(prior)
        evidence["restored"] = read() == prior
        require(evidence["restored"], "IPW_session_preferences_not_restored")


def generate(work, desc, spec, folder, contract_hash):
    with ipw_preferences(desc) as evidence:
        work.SetUserAttribute("aicnc_ipw_profile", -1,
            json.dumps(desc["execution"]["numerical_profile"]["ipw"], sort_keys=True), NXOpen.Update.Option.Now)
        result = generate_with_bound_preferences(work, desc, spec, folder, contract_hash)
    result["ipw_preferences"] = evidence
    return result


def generate_with_bound_preferences(work, desc, spec, folder, contract_hash):
    proof = json.loads((folder / (spec["id"] + ".screen.json")).read_text(encoding="utf-8"))
    require(proof["status"] == "passed" and proof["contract_sha256"] == contract_hash
            and proof["operation_id"] == spec["id"], "bound_current_stock_screen_required")
    require(sha(proof["stock"]["path"]) == proof["stock"]["sha256"], "screened_stock_changed")
    require(sha(proof["measurement_path"]) == proof["measurement_sha256"], "screened_measurement_changed")
    setup = work.CAMSetup
    op = setup.CAMOperationCollection.FindObject(spec["name"])
    setup.GenerateToolPath([op])
    require(op.AskPathExists() and op.GetToolpathLength() > .01 and op.GetToolpathCuttingLength() > .01, "fresh_nonempty_path_required")
    can, why = op.CanGenerateIpw()
    require(can, "native_ipw_unavailable:" + str(why))
    op.GenerateIpw(True, True)
    setup.GougeCheck([op], True, True, True, 0.)
    g = op.GougeCheckResults
    try:
        passed = g.GougeCheckStatus == NXOpen.CAM.GougeCheckResults.Status.Checked and g.NumberGouges == 0 and g.NumberHolderCollisions == 0
        gouge = dict(status="passed" if passed else "failed", gouges=int(g.NumberGouges),
                     holder_collisions=int(g.NumberHolderCollisions), holder_check_requested=True, parametric_tool_requested=True,
                     gouge_result_status=str(g.GougeCheckStatus),protected_stock_mm=0.)
    finally:
        g.Dispose()
    require(passed, "native_gouge_or_holder_check_failed")
    operations = desc["process_plan"]["operations"]
    index = next(i for i, o in enumerate(operations) if o["id"] == spec["id"])
    next_name = operations[index+1]["name"] if index+1 < len(operations) else "AICNC_IPW_CHECKPOINT"
    following = setup.CAMOperationCollection.FindObject(next_name)
    body = following.GetInputIpw()
    require(body is not None and int(body.Tag) != 0, "output_IPW_missing")
    triangles, volume = legacy.facet_mesh(body)
    require(len(triangles) <= desc["execution"]["numerical_profile"]["ipw"]["max_polygons"], "IPW_resource_budget_exceeded")
    path = folder / (spec["id"] + ".ipw.json")
    require(not path.exists(), "IPW_evidence_must_not_be_overwritten")
    legacy.dump(path, dict(schema_version="aicnc.native-ipw-polygons/1.0", units="mm", geometry_frame="PCS",
                           polygons=triangles, approximation="NX_native_faceted_IPW_not_exact_STEP"))
    if index == len(operations)-1:
        body.SetName("AICNC_SIMULATED_IPW")
        legacy.dump(folder / "simulated_ipw_mesh.json", dict(units="mm", triangles=triangles))
    else:
        NXOpen.UF.UFSession.GetUFSession().Obj.DeleteObject(body.Tag)
    return dict(operation_id=spec["id"], name=op.Name, native_path_length_mm=op.GetToolpathLength(),
                native_cutting_length_mm=op.GetToolpathCuttingLength(), native_gouge_check=gouge,
                geometry=dict(path=str(path), sha256=sha(path), format="nx_ipw_polygons"),
                ipw_volume_mm3=volume, facet_count=len(triangles), acquired_from=next_name,
                all_preceding_operations_included=True, production_released=False)


def verify(work, desc):
    recorded = work.GetUserAttributeAsString("aicnc_ipw_profile", NXOpen.NXObject.AttributeType.String, -1)
    require(json.loads(recorded) == desc["execution"]["numerical_profile"]["ipw"], "reopened_IPW_profile_recipe_changed")
    rows = []
    for spec in desc["process_plan"]["operations"]:
        op = work.CAMSetup.CAMOperationCollection.FindObject(spec["name"])
        require(op.AskPathExists() and op.GetToolpathLength() > .01 and op.GetToolpathCuttingLength() > .01, "reopened_path_missing")
        selected = legacy.verify_selection(work, spec)
        b = work.CAMSetup.CAMOperationCollection.CreateBuilder(op)
        try:
            p = spec["parameters"]
            actual = dict(spindle_rpm=b.FeedsBuilder.SpindleRpmBuilder.Value,
                          feed_mm_min=b.FeedsBuilder.FeedCutBuilder.Value, clearance_mm=b.SafeClearance.Value,
                          approach_feed_mm_min=b.FeedsBuilder.FeedApproachBuilder.Value,
                          retract_feed_mm_min=b.FeedsBuilder.FeedRetractBuilder.Value)
            require(b.FeedsBuilder.SpindleRpmToggle != 0, "spindle_output_disabled")
            if spec["strategy"] == "CAVITY_MILL":
                clearance = native_clearance.verify(b, desc, spec)
                actual.update(wall_stock_mm=b.CutParameters.PartStock.Value, floor_stock_mm=b.CutParameters.FloorStock.Value,
                              depth_per_cut_mm=b.DepthPerCut.Value)
                uf = NXOpen.UF.UFSession.GetUFSession()
                require(uf.Param.AskIntValue(op.Tag, 270) == 1, "constant_stepover_not_persisted")
                actual["width_per_cut_mm"] = uf.Param.AskDoubleValue(op.Tag, 272)
            else:
                clearance = None
                require(b.HoleDepthType == b.HoleDepthTypes.Rule and b.PredefinedDepth.Status, "explicit_drill_depth_not_persisted")
                actual.update(axial_depth_mm=b.PredefinedDepth.Value, retract_distance_mm=b.RetractDistance.Value)
            computation = operation_tolerances(b, spec)
            motion_output = computation.pop("drilling_motion_output", None)
            actual.update(computation)
            for key, value in actual.items():
                require(abs(value-p[key]) < 1e-6, "native_parameter_mismatch:" + spec["id"] + ":" + key)
        finally:
            b.Destroy()
        rows.append(dict(operation_id=spec["id"], path_length_mm=op.GetToolpathLength(), selected_face_ids=selected,
                         parameters=actual, native_motion_output=motion_output, native_clearance=clearance))
    return dict(status="passed", operations=rows, tools=assemblies(work, desc), setups=legacy.indexed_setups(work, desc))


def preview_mesh(work, desc, index):
    # GetInputIpw tessellates using session preferences, even when the native
    # toolpath is unchanged. Bind the same profile used by generate(), and
    # restore the user's preferences before saving the isolated project.
    operations = desc["process_plan"]["operations"]
    with ipw_preferences(desc) as preferences:
        if index == len(operations)-1:
            bodies = [b for b in work.FacetedBodies if b.Name == "AICNC_SIMULATED_IPW"]
            require(len(bodies) == 1, "preview_final_IPW_missing")
            body = bodies[0]
        else:
            following = work.CAMSetup.CAMOperationCollection.FindObject(operations[index+1]["name"])
            body = following.GetInputIpw()
            require(body is not None and int(body.Tag) != 0, "preview_prefix_IPW_missing")
        triangles, volume = legacy.facet_mesh(body)
    return body, triangles, volume, preferences


def run(description_path, project_path, stage, operation_id=None):
    path = Path(description_path)
    desc = json.loads(path.read_text(encoding="utf-8"))
    require(desc["schema_version"] == "aicnc.phase3-execution/0.4", "phase3_separated_acceptance_contract_required")
    session = NXOpen.Session.GetSession()
    work = session.Parts.Work
    require(work is not None and Path(work.FullPath).resolve() == Path(project_path).resolve(), "isolated_phase3_project_required")
    folder = path.parent
    if stage == "map":
        return legacy.map_faces(work, folder, desc)
    require(work.GetUserAttributeAsString("aicnc_sample_id", NXOpen.NXObject.AttributeType.String, -1) == desc["part"]["sample_id"], "sample_identity_changed")
    if stage in {"stock", "setups"}:
        return legacy.run_stage(description_path, stage)
    if stage == "configure":
        return configure_operation(work, desc, next(o for o in desc["process_plan"]["operations"] if o["id"] == operation_id))
    if stage == "assemblies":
        return assemblies(work, desc, configure=True)
    if stage == "checkpoint":
        return checkpoint(work, desc)
    if stage == "generate":
        return generate(work, desc, next(o for o in desc["process_plan"]["operations"] if o["id"] == operation_id), folder, desc["contract_sha256"])
    if stage == "verify":
        return verify(work, desc)
    if stage == "preview_save":
        operations = desc["process_plan"]["operations"]
        index = next(i for i, op in enumerate(operations) if op["id"] == operation_id)
        subset = dict(desc, process_plan=dict(desc["process_plan"], operations=operations[:index+1]))
        readback = verify(work, subset)
        body, triangles, volume, preferences = preview_mesh(work, desc, index)
        body.SetName("AICNC_PREVIEW_IPW")
        saved = work.Save(NXOpen.BasePart.SaveComponents.FalseValue, NXOpen.BasePart.CloseAfterSave.FalseValue)
        if saved:
            saved.Dispose()
        require(not work.IsModified, "preview_save_not_clean")
        return dict(status="saved", operation_count=index+1, native_readback=readback,
            ipw_volume_mm3=volume, ipw_facet_count=len(triangles), native_object_name=body.Name,
            ipw_preferences=preferences, reopen_acceptance="not_run", production_released=False)
    if stage == "save_reopen":
        saved = work.Save(NXOpen.BasePart.SaveComponents.FalseValue, NXOpen.BasePart.CloseAfterSave.FalseValue)
        saved.Dispose()
        require(not work.IsModified, "save_did_not_clear_modified_state")
        work.Close(NXOpen.BasePart.CloseWholeTree.FalseValue, NXOpen.BasePart.CloseModified.CloseModified, None)
        reopened, load = session.Parts.OpenBaseDisplay(project_path)
        load.Dispose()
        session.Parts.SetWork(reopened)
        report = verify(reopened, desc)
        require(len(legacy.mapped_faces(reopened)) == len(json.loads((folder / "face_map.json").read_text(encoding="utf-8"))["rows"]), "reopened_face_mapping_incomplete")
        ipws = [b for b in reopened.FacetedBodies if b.Name == "AICNC_SIMULATED_IPW"]
        require(len(ipws) == 1, "final_IPW_not_persisted")
        triangles, volume = legacy.facet_mesh(ipws[0])
        report.update(ipw_volume_mm3=volume, ipw_facet_count=len(triangles), project_path=project_path)
        # NX CAM builders can mark a part modified even on validated readback.
        # Save only this isolated run's verified part, then reopen without
        # creating any builders so the next job does not inherit dirty state.
        readback_modified = bool(reopened.IsModified)
        saved = reopened.Save(NXOpen.BasePart.SaveComponents.FalseValue, NXOpen.BasePart.CloseAfterSave.FalseValue)
        if saved:
            saved.Dispose()
        require(not reopened.IsModified, "readback_cleanup_save_failed")
        reopened.Close(NXOpen.BasePart.CloseWholeTree.FalseValue, NXOpen.BasePart.CloseModified.CloseModified, None)
        final, load = session.Parts.OpenBaseDisplay(project_path)
        if load:
            load.Dispose()
        session.Parts.SetWork(final)
        for row, spec in zip(report["operations"], desc["process_plan"]["operations"]):
            operation = final.CAMSetup.CAMOperationCollection.FindObject(spec["name"])
            require(operation.AskPathExists() and operation.GetToolpathCuttingLength() > .01,
                    "final_reopened_path_missing:" + spec["id"])
            require(abs(operation.GetToolpathLength()-row["path_length_mm"]) < 1e-6,
                    "final_reopened_path_length_changed:" + spec["id"])
        final_ipws = [body for body in final.FacetedBodies if body.Name == "AICNC_SIMULATED_IPW"]
        require(len(final_ipws) == 1, "final_reopened_IPW_missing")
        final_triangles, final_volume = legacy.facet_mesh(final_ipws[0])
        require(len(final_triangles) == len(triangles) and abs(final_volume-volume) < 1e-6,
                "final_reopened_IPW_changed")
        require(not final.IsModified, "final_reopened_project_not_clean")
        report["session_handoff"] = dict(status="passed", readback_marked_modified=readback_modified,
            verified_owned_project_saved=True, second_reopen="passed", final_project_modified=False,
            method="builder_free_path_and_IPW_readback_after_final_save")
        return report
    raise ValueError("unknown_phase3_native_stage:" + stage)
