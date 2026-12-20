"""Independent NX2412 rectangular PLANAR_MILL configuration prototype.

Live status / functional freeze (2026-11-24):
Caller-run NX2412 receipt: validation/generate_external_v16.json, ok=true,
profile 0.1.2-planar-prototype + core 0.1.16. Native generation/readback for
this test reports cutting lengths: rough 4078.883831 mm, finish 4040.314454 mm.
The same receipt reports face 532.512191 mm after the core's unit-intent fix;
face configuration belongs to core, not this helper. Functional code and
version are frozen; this status update changes documentation only.
This establishes nonzero native cutting paths for this test. Caller CLSF
checks of Z levels, tool diameter/offset and path extents are still pending,
including the effects of boundary-plane interpretation and tool overhang.
This is not production release or a claim of full machining verification.

Caller contract (NX main thread, millimetres, fresh operation, outer undo mark):
    op = setup.CAMOperationCollection.Create(program, method, tool, workpiece,
        'mill_planar', 'PLANAR_MILL', naming_option, name)
    b = setup.CAMOperationCollection.CreatePlanarMillingBuilder(op)
    try:
        receipt = configure(b, part, [xmin, ymin, zmin, xmax, ymax, zmax], cfg)
        b.Commit()
    finally:
        b.Destroy()
    # Reopen builder and call readback(b); generate and check CUTTING length > 0.

configure() NEVER commits/destroys its operation builder, creates operations,
changes shared MCS/tool/workpiece groups, generates paths, saves or posts.
It DOES create 8 persistent Lines, 4 Planes and a +Z Direction in the work part.
Keep these associative references after Commit. On ANY failure the caller must
destroy its builder and undo its outer transaction (including these objects).
Do not retry this function on the same populated builder.

MCS must already have ABS-aligned XYZ axes and origin.Z == zmax (XY origin may
be caller-selected). It is checked read-only. No bounds are converted to MCS:
all curve/plane coordinates are ABS. Geometry is an axis-aligned rectangular
prism exterior only, with no rotated setup, islands, holes or arbitrary shape.

Required config: tool_diameter, stock_side, stock_top, finish_allowance,
spindle_rpm, cut_feed, approach_feed, retract_feed, clearance.
Optional: depth_per_cut=1.0, stepover=1.0, tolerance=0.01,
profile_tool_overhang=tool_diameter. The last value is NX Tool Overhang in mm;
it permits a tool centre outside thin blank stock without enlarging that blank.
All InheritableToolDep lengths written here explicitly use Intent=PartUnits,
never percent-of-diameter. CutLevel depths are ordinary InheritableDouble
part-length values, not tool-dependent percentages; both kinds are read back.
stock_bottom must be zero if supplied. Other core config fields are ignored.
Rough: FollowPeriphery with boundary-local finish_allowance. Finish: Profile
with zero allowance. Both use an explicit stock_side-expanded blank rectangle;
finish does not claim to model roughing IPW. No previous 2D IPW is consumed.
MultiplePasses may be None for this template (native evidence:
validation/planar_standalone_probe.json). In that case no extra side/depth-pass
builder exists and no assignment is needed; CutLevel still controls Z levels.
When present, both extra-pass toggles are disabled and checked. Required stock,
tool axis, clearance, stepover and feed components are not silently skipped.

Boundary helper contract:
    create_rectangle_boundary(boundary, part, xy, z, tool_side, stock=0, ...)
xy=[xmin,ymin,xmax,ymax], tool_side='outside' (part) or 'inside' (blank).
Returns (BoundarySetPlanarMill, [four CCW Lines], Plane). It appends exactly one
closed curve boundary with explicit plane, contact tool position and local
stock. It rejects an already-populated boundary. No Commit/Generate occurs.

Official source evidence under D:/Program Files/Siemens/NX2412/UGOPEN:
 NXOpen/CAM_PlanarMillingBuilder.hxx, CAM_Boundary.hxx, CAM_BoundarySet.hxx,
 CAM_BoundarySetPlanarMill.hxx, CAM_CutLevelPlanar.hxx, CAM_GeometryCiBuilder.hxx,
 CAM_ToolAxisFixed.hxx, CAM_ToolAxisBase.hxx, CAM_MillCutParameters.hxx,
 CAM_NcmPlanarBuilder.hxx, CAM_NcmClearanceBuilder.hxx, CAM_OrientGeomBuilder.hxx;
 SampleNXOpenApplications/DotNet/CAM/PlanarOpsSetNCMCycleAll.vb.
Signatures also checked against the installed official managed NXOpen.dll.
Live evidence and remaining validation limits are recorded above.
No third-party plugin binary/resource is used. Importing this module is inert.
"""
import math

VERSION = "0.1.2-planar-prototype"
_MATRIX_FIELDS = ("Xx", "Xy", "Xz", "Yx", "Yy", "Yz", "Zx", "Zy", "Zz")
_IDENTITY = (1., 0., 0., 0., 1., 0., 0., 0., 1.)


class ProfileConfigurationError(RuntimeError):
    """Stage and created persistent tags survive errors for caller diagnostics."""
    def __init__(self, stage, created_tags, cause):
        self.stage = stage
        self.created_tags = list(created_tags)
        super().__init__("PLANAR_MILL %s: %s: %s; created_tags=%s; caller must undo"
                         % (stage, type(cause).__name__, cause, self.created_tags))


def _number(value, name, minimum=0., inclusive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(name + " must be numeric")
    value = float(value)
    if not math.isfinite(value) or (value < minimum if inclusive else value <= minimum):
        raise ValueError(name + " must be finite and " + (">=" if inclusive else ">") + str(minimum))
    return value


def _coordinates(values, count, name):
    if not isinstance(values, (tuple, list)) or len(values) != count:
        raise ValueError(name + " must contain %d coordinates" % count)
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
        raise ValueError(name + " coordinates must be finite numbers")
    return tuple(float(v) for v in values)


def rectangle_points(xy, z):
    """Pure helper: four CCW corners, viewed from ABS +Z; last joins first."""
    x0, y0, x1, y1 = _coordinates(xy, 4, "xy")
    z = _coordinates([z], 1, "z")[0]
    if x1 <= x0 or y1 <= y0:
        raise ValueError("rectangle must have positive width and height")
    return [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]


def _inputs(bounds, config, finish):
    if type(finish) is not bool or not isinstance(config, dict):
        raise ValueError("finish must be bool and config must be dict")
    box = _coordinates(bounds, 6, "bounds")
    if any(box[i + 3] <= box[i] for i in range(3)):
        raise ValueError("bounds must be [minx,miny,minz,maxx,maxy,maxz] with positive spans")
    c = {}
    for key in ("tool_diameter", "spindle_rpm", "cut_feed", "approach_feed", "retract_feed", "clearance"):
        c[key] = _number(config[key], key)
    for key in ("stock_side", "stock_top", "finish_allowance"):
        c[key] = _number(config[key], key, inclusive=True)
    c["depth_per_cut"] = _number(config.get("depth_per_cut", 1.), "depth_per_cut")
    c["stepover"] = _number(config.get("stepover", 1.), "stepover")
    c["tolerance"] = _number(config.get("tolerance", .01), "tolerance")
    c["profile_tool_overhang"] = _number(config.get("profile_tool_overhang", c["tool_diameter"]),
                                         "profile_tool_overhang", inclusive=True)
    if _number(config.get("stock_bottom", 0.), "stock_bottom", inclusive=True) != 0.:
        raise ValueError("stock_bottom must be zero for this one-setup exterior")
    allowance = 0. if finish else c["finish_allowance"]
    if c["stock_side"] <= allowance + c["tolerance"]:
        raise ValueError("stock_side must exceed active boundary stock by more than tolerance")
    if c["stepover"] > c["tool_diameter"] or c["profile_tool_overhang"] > c["tool_diameter"]:
        raise ValueError("stepover and profile_tool_overhang cannot exceed tool_diameter")
    if c["tolerance"] > .1:
        raise ValueError("prototype tolerance must be <= 0.1 mm")
    if "flute_length" in config and _number(config["flute_length"], "flute_length") < box[5] + c["stock_top"] - box[2]:
        raise ValueError("flute_length must span the exterior wall plus top stock")
    return box, c, allowance


def _xyz(point):
    return [float(point.X), float(point.Y), float(point.Z)]


def _value(target, value):
    import NXOpen.CAM as cam
    target.InheritanceStatus = False
    # Public SDK: InheritableToolDepBuilder derives from InheritableDoubleBuilder.
    # Value=4 alone can mean 4% of tool diameter; it is NOT an explicit 4 mm.
    tool_dependent = isinstance(target, cam.InheritableToolDepBuilder)
    if tool_dependent:
        target.Intent = cam.ParamValueIntent.PartUnits
    target.Value = float(value)
    if tool_dependent and target.Intent != cam.ParamValueIntent.PartUnits:
        raise ValueError("NX did not retain PartUnits for tool-dependent length")
    # ValueIntent is marked internal in NX2412. Inspect it without writing the
    # undocumented setter; ordinary length Value must not remain function-driven.
    if not tool_dependent and hasattr(target, "ValueIntent") and target.ValueIntent != cam.ValueIntent.PartUnits:
        raise ValueError("NX left a scalar function-driven rather than an explicit part-unit value")
    if target.InheritanceStatus:
        raise ValueError("NX left explicit parameter inherited")
    if not math.isclose(float(target.Value), value, rel_tol=1.e-9, abs_tol=1.e-8):
        raise ValueError("NX did not retain requested value %s (read %s)" % (value, target.Value))


def _track(obj, created):
    created.append(int(obj.Tag))
    return obj


def _plane(part, z, created):
    import NXOpen as nx
    return _track(part.Planes.CreatePlane(nx.Point3d(0., 0., z), nx.Vector3d(0., 0., 1.),
                                          nx.SmartObject.UpdateOption.WithinModeling), created)


def create_rectangle_boundary(boundary, part, xy, z, tool_side, stock=0.,
                              tolerance=.01, label="PROFILE", created_tags=None):
    """Create one explicit associative curve boundary; see module contract."""
    points = rectangle_points(xy, z)
    stock = _number(stock, "boundary stock", inclusive=True)
    tolerance = _number(tolerance, "boundary tolerance")
    if tool_side not in ("outside", "inside"):
        raise ValueError("tool_side must be outside or inside")
    import NXOpen as nx
    import NXOpen.CAM as cam
    created = created_tags if created_tags is not None else []
    for existing in boundary.BoundaryList.GetContents():
        if existing and existing.BoundaryMemberList.GetContents():
            raise ValueError(label + " boundary already has geometry; use a fresh operation")
    # Delete only empty builder-owned sets. Never delete selected model curves.
    boundary.BoundaryList.Clear(nx.ObjectList.DeleteOption.Delete)
    boundary.InitialToolPosition = cam.BoundaryPlanarMill.ToolPositionTypes.TangentTo
    lines = []
    for i in range(4):
        line = _track(part.Curves.CreateLine(nx.Point3d(*points[i]), nx.Point3d(*points[(i+1) % 4])), created)
        line.SetName("%s_%d" % (label, i+1))
        lines.append(line)
    plane = _plane(part, z, created)
    boundary_set = boundary.CreateBoundarySetPlanarMill()
    boundary_set.BoundaryType = cam.BoundarySet.BoundaryTypes.Closed
    boundary_set.ToolSide = (cam.BoundarySet.ToolSideTypes.OutsideOrRight if tool_side == "outside"
                             else cam.BoundarySet.ToolSideTypes.InsideOrLeft)
    boundary_set.ToolPosition = cam.BoundarySet.ToolPositionTypes.Contact
    boundary_set.PlaneType = cam.BoundarySet.PlaneTypes.UserDefined
    boundary_set.Plane = plane
    boundary_set.CustomOffset = False
    boundary_set.OffsetIntent = cam.ParamValueIntent.PartUnits
    boundary_set.Offset = 0.
    boundary_set.CustomStock = True
    boundary_set.Stock = stock
    boundary_set.CustomBlankDistance = False
    boundary_set.CustomTolerance = True
    boundary_set.InTolerance = tolerance
    boundary_set.OutTolerance = tolerance
    matrix = nx.Matrix3x3()
    for key, value in zip(_MATRIX_FIELDS, _IDENTITY):
        setattr(matrix, key, value)
    boundary_set.AppendCurves(lines, nx.Point3d(*points[0]), matrix)
    boundary.BoundaryList.Append(boundary_set)
    if len(boundary_set.BoundaryMemberList.GetContents()) != 4:
        raise ValueError(label + " did not retain exactly four boundary members")
    return boundary_set, lines, plane


def _require_top_mcs(builder, part, top_z):
    import NXOpen.CAM as cam
    op = builder.GetObject()
    if op is None or int(op.OwningPart.Tag) != int(part.Tag):
        raise ValueError("builder must edit an operation owned by the supplied work part")
    group = op.GetParent(cam.CAMSetup.View.Geometry)
    visited = set()
    while group and int(group.Tag) and int(group.Tag) not in visited:
        visited.add(int(group.Tag))
        if isinstance(group, cam.OrientGeometry):
            mb = part.CAMSetup.CAMGroupCollection.CreateMillOrientGeomBuilder(group)
            try:
                cs = mb.Mcs
                if cs is None or not int(cs.Tag):
                    raise ValueError("MCS has no explicit coordinate system")
                origin = _xyz(cs.Origin)
                matrix = [float(getattr(cs.Orientation.Element, key)) for key in _MATRIX_FIELDS]
                if not math.isclose(origin[2], top_z, rel_tol=0., abs_tol=1.e-6) or any(
                        not math.isclose(a, b, rel_tol=0., abs_tol=1.e-8) for a, b in zip(matrix, _IDENTITY)):
                    raise ValueError("requires top-Z MCS and ABS XYZ axes; actual origin=%s matrix=%s" % (origin, matrix))
                return {"group_tag": int(group.Tag), "origin_abs": origin, "matrix": matrix}
            finally:
                mb.Destroy()  # Read-only; never Commit or change a shared MCS.
        group = group.GetParent()
    raise ValueError("operation geometry ancestry has no MCS; caller must create top-Z MCS first")


def _boundary_record(boundary):
    records = []
    for item in boundary.BoundaryList.GetContents():
        if not item:
            continue
        records.append({"boundary_type": str(item.BoundaryType), "tool_side": str(item.ToolSide),
                        "tool_position": str(item.ToolPosition), "custom_stock": bool(item.CustomStock),
                        "stock": float(item.Stock), "plane_origin_abs": _xyz(item.Plane.Origin),
                        "curve_tags": [int(member.Geometry.Tag) for member in item.BoundaryMemberList.GetContents()]})
    return records


def _multiple_passes_record(component):
    if component is None:
        return {"available": False, "status": "not_applicable",
                "reason": "Template has no MultiplePasses builder; CutLevel controls depth."}
    return {"available": True, "side_passes": bool(component.DoSidePasses),
            "depth_passes": bool(component.DoDepthPasses)}


def _disable_multiple_passes(component):
    # Only the observed None case is optional. Missing properties, native getter
    # errors and rejected assignments still propagate to the staged error report.
    if component is not None:
        component.DoSidePasses = False
        component.DoDepthPasses = False
        if component.DoSidePasses or component.DoDepthPasses:
            raise ValueError("NX did not disable extra side/depth passes")
    return _multiple_passes_record(component)


def readback(builder):
    """JSON-safe current builder values; call again on a reopened builder after Commit."""
    c = builder.CutLevel
    return {"multiple_passes": _multiple_passes_record(builder.MultiplePasses),
            "part_boundary": _boundary_record(builder.PartBoundary),
            "blank_boundary": _boundary_record(builder.BlankBoundary),
            "floor_origin_abs": _xyz(builder.Geometry.FloorPlane.Origin),
            "cut_level_type": str(c.CutLevelType), "step": float(c.CommonDepth.Value),
            "stepover": float(builder.BndStepover.DistanceBuilder.Value),
            "stepover_intent": str(builder.BndStepover.DistanceBuilder.Intent),
            "distance_from_top": float(c.DistanceFromTop.Value),
            "distance_from_floor": float(c.DistanceFromFloor.Value),
            "zdepth_offset": float(builder.ZdepthOffset),
            "tool_axis_type": str(builder.ToolAxisFix.ToolAxisType),
            "tool_axis": _xyz(builder.ToolAxisFix.Vector.Vector),
            "cut_pattern": str(builder.CutPattern.CutPattern),
            "part_stock_offset": float(builder.CutParameters.PartStockOffset.Value),
            "wall_stock": float(builder.CutParameters.WallStock.Value),
            "floor_stock": float(builder.CutParameters.FloorStock.Value),
            "tool_overhang": float(builder.CutParameters.BlankOverhang.Value),
            "tool_overhang_intent": str(builder.CutParameters.BlankOverhang.Intent),
            "clearance_origin_abs": _xyz(builder.NonCuttingBuilder.ClearanceBuilder.PlaneXform.Origin),
            "spindle_rpm": float(builder.FeedsBuilder.SpindleRpmBuilder.Value),
            "cut_feed": float(builder.FeedsBuilder.FeedCutBuilder.Value),
            "cut_feed_unit": str(builder.FeedsBuilder.FeedCutBuilder.Unit),
            "length_parameters": {
                "common_depth": _length_record(c.CommonDepth),
                "minimum_depth": _length_record(c.MinimumDepth),
                "distance_from_top": _length_record(c.DistanceFromTop),
                "distance_from_floor": _length_record(c.DistanceFromFloor),
                "incremental_side_stock": _length_record(c.IncrementalSideStock),
                "stepover": _length_record(builder.BndStepover.DistanceBuilder),
                "tool_overhang": _length_record(builder.CutParameters.BlankOverhang)}}


def _length_record(value):
    """Read native intent as well as the number; no implicit percent conversion."""
    return {"value": float(value.Value), "native_type": type(value).__name__,
            "intent": str(value.Intent) if hasattr(value, "Intent") else None,
            "value_intent_diagnostic": str(value.ValueIntent) if hasattr(value, "ValueIntent") else None,
            "inherited": bool(value.InheritanceStatus), "required_units": "mm"}


def configure(builder, part, bounds, config, finish=False):
    """Configure only; returns JSON-safe diagnostics, NOT proof of a cutting path."""
    box, c, allowance = _inputs(bounds, config, finish)
    import NXOpen as nx
    import NXOpen.CAM as cam
    if not isinstance(builder, cam.PlanarMillingBuilder):
        raise TypeError("requires mill_planar/PLANAR_MILL CreatePlanarMillingBuilder, not VolumeBased25D")
    if part.PartUnits != nx.BasePart.Units.Millimeters:
        raise ValueError("this prototype requires a millimetre part")
    if int(nx.Session.GetSession().Parts.Work.Tag) != int(part.Tag):
        raise ValueError("supplied part must be the active work part")
    mcs = _require_top_mcs(builder, part, box[5])
    # Check all boundaries before any persistent geometry is created.
    for field in ("PartBoundary", "BlankBoundary", "CheckBoundary", "TrimBoundary"):
        if any(s and s.BoundaryMemberList.GetContents() for s in getattr(builder, field).BoundaryList.GetContents()):
            raise ValueError(field + " contains existing geometry; configure a fresh PLANAR_MILL operation")
    created, stage = [], "boundaries"
    top = box[5] + c["stock_top"]
    side = c["stock_side"]
    xy = (box[0], box[1], box[3], box[4])
    blank_xy = (box[0]-side, box[1]-side, box[3]+side, box[4]+side)
    label = "PPLAN_%d_%s" % (int(builder.GetObject().Tag), "FIN" if finish else "ROUGH")
    try:
        create_rectangle_boundary(builder.PartBoundary, part, xy, top, "outside", allowance,
                                  c["tolerance"], label+"_PART", created)
        create_rectangle_boundary(builder.BlankBoundary, part, blank_xy, top, "inside", 0.,
                                  c["tolerance"], label+"_BLANK", created)
        stage = "floor_and_cut_levels"
        builder.Geometry.AutoWallSelection = False
        builder.Geometry.FloorPlane = _plane(part, box[2], created)
        builder.ZdepthOffset = 0.
        levels = builder.CutLevel
        levels.CutLevelType = cam.CutLevelPlanar.Types.Constant
        for attr, val in (("CommonDepth", c["depth_per_cut"]), ("MinimumDepth", 0.),
                          ("DistanceFromTop", 0.), ("DistanceFromFloor", 0.), ("IncrementalSideStock", 0.)):
            _value(getattr(levels, attr), val)
        levels.TopOffCriticalDepths = False
        stage = "pattern_and_stock"
        builder.CutPattern.CutPattern = cam.CutPatternBuilder.Types.Profile if finish else cam.CutPatternBuilder.Types.FollowPeriphery
        builder.BndStepover.StepoverType = cam.StepoverBuilder.StepoverTypes.Constant
        _value(builder.BndStepover.DistanceBuilder, c["stepover"])
        builder.AdditionalPasses = 0
        multiple_passes = _disable_multiple_passes(builder.MultiplePasses)
        builder.Save2dIpw = False
        cp = builder.CutParameters
        cp.UsePrevious2dIpw = False
        cp.CutWallsOnly = False  # This operation uses explicit boundaries, not wall faces.
        cp.FloorSameAsPartStock = False
        for attr in ("PartStockOffset", "WallStock", "FloorStock", "BlankStock", "BlankDistance"):
            _value(getattr(cp, attr), 0.)  # Only boundary-local part Stock carries allowance.
        _value(cp.BlankOverhang, c["profile_tool_overhang"])
        cp.CutDirection.Type = cam.CutDirection.Types.Climb
        stage = "tool_axis_and_clearance"
        direction = _track(part.Directions.CreateDirection(nx.Point3d(0., 0., box[5]), nx.Vector3d(0., 0., 1.),
                                                            nx.SmartObject.UpdateOption.WithinModeling), created)
        builder.ToolAxisFix.ToolAxisType = cam.ToolAxisFixed.Types.Fixed
        builder.ToolAxisFix.Vector = direction
        clearance_plane = _plane(part, top + c["clearance"], created)
        nc = builder.NonCuttingBuilder
        nc.ClearanceBuilder.ClearanceType = cam.NcmClearanceBuilder.ClearanceTypes.Plane
        nc.ClearanceBuilder.PlaneXform = clearance_plane
        nc.InitialType = cam.NcmPlanarBuilder.InitialTypes.Clearance
        nc.FinalType = cam.NcmPlanarBuilder.FinalTypes.Clearance
        nc.TransferBetweenLevelsType = cam.NcmPlanarBuilder.TransferBetweenLevelsTypes.Clearance
        nc.TransferWithinLevelsType = cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance
        stage = "feeds"
        feeds = builder.FeedsBuilder
        feeds.SpindleRpmToggle = 1
        _value(feeds.SpindleRpmBuilder, c["spindle_rpm"])
        for attr, val in (("FeedCutBuilder", c["cut_feed"]), ("FeedFirstCutBuilder", c["cut_feed"]),
                          ("FeedEngageBuilder", c["approach_feed"]), ("FeedApproachBuilder", c["approach_feed"]),
                          ("FeedRetractBuilder", c["retract_feed"]), ("FeedDepartureBuilder", c["retract_feed"]),
                          ("FeedStepoverBuilder", c["cut_feed"])):
            target = getattr(feeds, attr)
            target.Unit = cam.FeedRateUnit.PerMinute
            _value(target, val)
            if target.Unit != cam.FeedRateUnit.PerMinute:
                raise ValueError("NX did not retain PerMinute feed units: " + attr)
        stage = "uncommitted_readback"
        actual = readback(builder)
        return {"status": "configured_uncommitted", "module_version": VERSION,
                "template_type": "mill_planar", "subtype": "PLANAR_MILL", "finish": finish,
                "bounds_abs": list(box), "top_abs_z": top, "floor_abs_z": box[2],
                "expected_mcs_levels": [c["stock_top"], box[2]-box[5]], "mcs": mcs,
                "part_material": "inside_closed_rectangle", "cutter_side": "outside_part",
                "part_xy": list(xy), "blank_xy": list(blank_xy), "boundary_stock": allowance,
                "parameters": c, "created_tags": created, "readback": actual,
                "optional_components": {"multiple_passes": multiple_passes},
                "committed": False, "toolpath_generated": False,
                "warnings": ["Prototype: live Commit/readback and nonzero cutting-length validation pending.",
                             "Explicit blank, no IPW; verify levels, tool overhang and exterior material removal."]}
    except Exception as exc:
        raise ProfileConfigurationError(stage, created, exc) from exc
