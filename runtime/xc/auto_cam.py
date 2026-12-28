"""Independent, bounded NX2412 CAM core. Importing this file never touches NX.

Run analyze/plan/generate inside NX Python, passing the actual work Part.
No bridge, DLL loading, proprietary templates, UI switching, saving or posting.
Values in DEFAULT_CONFIG are demonstration parameters, not material recommendations.
"""
import copy
import math
import re
import traceback
from contextlib import contextmanager

DEFAULT_CONFIG = {
    "execute": False, "name_prefix": "INXCAM",
    "tool_diameter": 10.0, "flute_length": 40.0, "tool_length": 80.0,
    "spindle_rpm": 3000.0, "cut_feed": 600.0,
    "approach_feed": 150.0, "retract_feed": 600.0,
    "stock_side": 1.0, "stock_top": 1.0, "stock_bottom": 0.0,
    "depth_per_cut": 1.0, "stepover": 4.0, "finish_allowance": 0.2,
    "profile_tool_overhang": 10.0,
    "clearance": 10.0, "tolerance": 0.01,
    "operations": ["face", "profile_rough", "profile_finish", "holes"],
}
VERSION = "0.1.17"
GEOMETRY_TOL = 1.e-4  # fixed mm recognition threshold; machining tolerance cannot relax it
_WARNING = "Example cutting parameters; no fixture, collision, IPW or production-NC verification."


class Unsupported(RuntimeError):
    """A missing capability or out-of-scope input; never silently approximate."""


def _reply(action, **values):
    r = dict(ok=False, status="rejected", action=action, core_version=VERSION,
             errors=[], warnings=[_WARNING])
    r.update(values)
    return r


def _failure(result, exc):
    result["ok"] = False
    result["errors"].append({"type": type(exc).__name__, "message": str(exc),
                             "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))})
    if hasattr(exc, "stage"):
        result["errors"][-1]["stage"] = str(exc.stage)
        result["errors"][-1]["created_tags"] = list(exc.created_tags)
    return result


def _nx():
    import NXOpen
    import NXOpen.UF
    import NXOpen.CAM
    import NXOpen.Layer
    return NXOpen, NXOpen.Session.GetSession(), NXOpen.UF.UFSession.GetUFSession()


def _close(a, b, tol=GEOMETRY_TOL):
    return abs(a - b) <= tol


def _axis(v):
    length = math.sqrt(sum(x*x for x in v))
    if length < 1.e-12:
        raise Unsupported("Zero surface direction")
    n = [x / length for x in v]
    k = max(range(3), key=lambda i: abs(n[i]))
    if any(abs(n[i]) > 1.e-7 for i in range(3) if i != k):
        raise Unsupported("Non-axis-aligned surface")
    return k, 1 if n[k] > 0 else -1


def _recognize(faces, box, actual_volume):
    """Pure geometric gate: six outer planes + disjoint full vertical bores.

    Full angular trim, inward cylinder sense, endpoints, bottom faces and native
    body volume must all agree. No bounding-box-only classification.
    """
    planes, cylinders, outer, inner = [], [], {}, []
    for f in faces:
        if f["uf_type"] == 22:
            planes.append(f)
        elif f["uf_type"] == 16:
            cylinders.append(f)
        else:
            raise Unsupported("Unsupported face type %s (tag %s)" % (f["uf_type"], f["tag"]))
    for f in planes:
        axis, sign = _axis([x * f["sense"] for x in f["direction"]])
        coord = f["point"][axis]
        side = 0 if sign < 0 else 1
        if _close(coord, box[axis + 3*side]):
            key = "%s%s" % ("xyz"[axis], "-" if side == 0 else "+")
            if key in outer:
                raise Unsupported("Split outer faces are not supported: " + key)
            for j in range(3):
                lo = coord if j == axis else box[j]
                hi = coord if j == axis else box[j+3]
                if not (_close(f["bounds"][j], lo) and _close(f["bounds"][j+3], hi)):
                    raise Unsupported("Outer plane does not span the rectangular block")
            outer[key] = f["tag"]
        elif axis == 2 and sign == 1 and box[2] < coord < box[5]:
            inner.append(f)
        else:
            raise Unsupported("Internal step/pocket, inverted face or non-block plane")
    if set(outer) != {"x-", "x+", "y-", "y+", "z-", "z+"}:
        raise Unsupported("Exactly six complete outward block planes are required")
    holes, consumed = [], set()
    for f in cylinders:
        axis, _ = _axis(f["direction"])
        r, p, b = f["radius"], f["point"], f["bounds"]
        if axis != 2 or f["sense"] != -1 or r <= GEOMETRY_TOL:
            raise Unsupported("Only inward Z cylinders are supported; bosses/side holes rejected")
        uv = f["uv_bounds"]
        if not _close(abs(uv[1] - uv[0]), 2*math.pi, 1.e-5):
            raise Unsupported("Partial/split cylinder, slot or intersecting hole")
        if not _close(b[5], box[5]) or b[2] < box[2]-GEOMETRY_TOL:
            raise Unsupported("Hole must open on top of block and terminate within it")
        if b[5]-b[2] <= GEOMETRY_TOL:
            raise Unsupported("Degenerate hole depth")
        for j in (0, 1):
            if not (_close(b[j], p[j]-r) and _close(b[j+3], p[j]+r)):
                raise Unsupported("Cylinder bounds do not describe a full circular bore")
            if p[j]-r <= box[j]+GEOMETRY_TOL or p[j]+r >= box[j+3]-GEOMETRY_TOL:
                raise Unsupported("Hole touches/crosses exterior wall")
        bottom = None
        through = _close(b[2], box[2])
        if not through:
            matches = [q for q in inner if _close(q["point"][2], b[2]) and
                       all(_close(q["bounds"][j], b[j]) for j in (0, 1, 3, 4))]
            if len(matches) != 1 or matches[0]["tag"] in consumed:
                raise Unsupported("Blind hole requires a unique flat circular bottom")
            bottom = matches[0]["tag"]
            consumed.add(bottom)
        for h in holes:
            if math.hypot(p[0]-h["center"][0], p[1]-h["center"][1]) <= r+h["radius"]+GEOMETRY_TOL:
                raise Unsupported("Overlapping, touching or stepped holes")
        holes.append(dict(face_tag=f["tag"], bottom_face_tag=bottom,
                          center=[p[0], p[1], box[5]], radius=r, diameter=2*r,
                          depth=b[5]-b[2], bottom_z=b[2], through=through))
    if len(consumed) != len(inner):
        raise Unsupported("Unaccounted interior planar faces")
    size = [box[i+3]-box[i] for i in range(3)]
    expected = math.prod(size)-sum(math.pi*h["radius"]**2*h["depth"] for h in holes)
    if expected <= 0 or not math.isfinite(actual_volume) or abs(expected-actual_volume) > max(1.e-3, expected*1.e-6):
        raise Unsupported("Native volume disagrees with block-minus-bores model")
    return dict(family="axis_aligned_block_with_z_bores", outer_faces=outer,
                holes=holes, size=size, expected_volume_mm3=expected,
                native_volume_mm3=actual_volume, volume_error_mm3=actual_volume-expected)


def analyze(part):
    """Read-only; result.analysis includes visible body/face records and strict gate.

    NX tags are session-local. Always rerun analysis at generation time.
    """
    result = _reply("analyze", analysis={})
    a = result["analysis"]
    try:
        nx, session, uf = _nx()
        if part is None or int(part.Tag) != int(session.Parts.Work.Tag):
            raise Unsupported("Pass the current NX work Part; occurrence parts are unsupported")
        if part.PartUnits != nx.BasePart.Units.Millimeters:
            raise Unsupported("Only millimetre parts are supported")
        root = part.ComponentAssembly.RootComponent
        if root is not None and len(root.GetChildren()):
            raise Unsupported("Assemblies are not supported")
        release = str(uf.Uf.GetRelease())
        a.update(part_name=str(part.Leaf), part_tag=int(part.Tag), units="mm",
                 nx_release=release, supported_version=bool(re.search(r"(?<!\d)2412(?!\d)", release)),
                 bodies=[], faces=[], geometry_supported=False)
        if not a["supported_version"]:
            raise Unsupported("Only NX2412 is enabled; runtime release=" + release)
        visible = []
        for body in part.Bodies:
            hidden = bool(body.IsBlanked)
            # Hidden layers also make a body non-visible; do not silently call it selected.
            layer_hidden = part.Layers.GetState(body.Layer) == nx.Layer.State.Hidden
            solid = bool(body.IsSolidBody)
            a["bodies"].append(dict(tag=int(body.Tag), blanked=hidden,
                                    layer_hidden=layer_hidden, solid=solid))
            if not hidden and not layer_hidden:
                visible.append(body)
        if len(visible) != 1 or not visible[0].IsSolidBody:
            raise Unsupported("Exactly one visible solid and no visible sheet bodies required")
        body = visible[0]
        box = [float(x) for x in uf.ModlGeneral.AskBoundingBox(body.Tag)]
        a.update(body_tag=int(body.Tag), bounds=box)
        for face in body.GetFaces():
            typ, pt, direction, bounds, radius, _, sense = uf.Modeling.AskFaceData(face.Tag)
            rec = dict(tag=int(face.Tag), uf_type=int(typ), point=list(map(float, pt)),
                       direction=list(map(float, direction)), bounds=list(map(float, bounds)),
                       radius=float(radius), sense=int(sense))
            if int(typ) == 16:
                rec["uv_bounds"] = list(map(float, uf.Modeling.AskFaceUvMinmax(face.Tag)))
            a["faces"].append(rec)
        # UF mass units 4 = kg/metres; volume slot [1] is m^3, regardless of part units.
        mass, _ = uf.Modeling.AskMassProps3d([body.Tag], 1, 1, 4, 1.0, 1, [0.999]+[0.0]*10)
        a.update(_recognize(a["faces"], box, float(mass[1])*1.e9))
        a["geometry_supported"] = True
        result.update(ok=True, status="analyzed")
    except Exception as exc:
        _failure(result, exc)
    return result


def _config(config):
    if config is not None and not isinstance(config, dict):
        raise ValueError("config must be a JSON object")
    c = copy.deepcopy(DEFAULT_CONFIG)
    supplied = config or {}
    if set(supplied)-set(c):
        raise ValueError("Unknown config keys: " + ", ".join(sorted(set(supplied)-set(c))))
    c.update(supplied)
    if "profile_tool_overhang" not in supplied:
        c["profile_tool_overhang"] = c["tool_diameter"]
    if type(c["execute"]) is not bool:
        raise ValueError("execute must be a JSON boolean, not a string/number")
    if not isinstance(c["name_prefix"], str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,23}", c["name_prefix"]):
        raise ValueError("name_prefix must be 1..24 ASCII letters/digits/underscores, starting with a letter")
    zero = {"stock_side", "stock_top", "stock_bottom", "profile_tool_overhang"}
    for key, default in DEFAULT_CONFIG.items():
        if type(default) is float:
            if isinstance(c[key], bool) or not isinstance(c[key], (int, float)):
                raise ValueError(key + " must be a finite number")
            c[key] = float(c[key])
            if not math.isfinite(c[key]) or c[key] < 0 or (key not in zero and c[key] == 0):
                raise ValueError(key + " must be finite and " + ("nonnegative" if key in zero else "positive"))
    if c["flute_length"] > c["tool_length"] or c["stepover"] > c["tool_diameter"]:
        raise ValueError("Invalid flute/tool length or stepover greater than cutter diameter")
    if c["depth_per_cut"] > c["flute_length"] or c["tolerance"] > 0.1:
        raise ValueError("Cut depth exceeds flute length or tolerance exceeds 0.1 mm")
    if c["profile_tool_overhang"] > c["tool_diameter"]:
        raise ValueError("profile_tool_overhang cannot exceed tool_diameter")
    ops = c["operations"]
    if not isinstance(ops, list) or not ops or any(not isinstance(x, str) or x not in DEFAULT_CONFIG["operations"] for x in ops):
        raise ValueError("operations must be a nonempty list of face/profile_rough/profile_finish/holes")
    if len(ops) != len(set(ops)):
        raise ValueError("Duplicate operations")
    # Fixed machining order; UI selection order cannot put finishing before roughing.
    c["operations"] = [x for x in DEFAULT_CONFIG["operations"] if x in ops]
    return c


def plan(part, config=None):
    """Read-only candidate plan, with explicit unsupported tasks; never creates builders."""
    result = _reply("plan", operations=[], unsupported=[])
    try:
        c = _config(config)
        result["config"] = c
        ar = analyze(part)
        result["analysis"] = ar["analysis"]
        if not ar["ok"]:
            result["errors"].extend(ar["errors"])
            return result
        a = ar["analysis"]
        if c["stock_bottom"] != 0:
            raise Unsupported("Bottom stock needs another setup; first version requires stock_bottom=0")
        if any(x.startswith("profile") for x in c["operations"]):
            if c["flute_length"] < a["size"][2]+c["stock_top"]:
                raise Unsupported("Cutter flute must cover full wall height plus top stock")
            if c["stock_side"] <= c["finish_allowance"]:
                raise ValueError("profile requires stock_side > finish_allowance > 0")
        outer = a["outer_faces"]
        for kind in c["operations"]:
            if kind == "holes":
                for index, h in enumerate(a["holes"], 1):
                    if not h["through"] or not h["diameter"]/2 <= c["tool_diameter"] < h["diameter"]-2*c["tolerance"]:
                        result["unsupported"].append(dict(kind="holes", face_tag=h["face_tag"],
                            code="HOLE_OUTSIDE_V1_CUTTER_RANGE",
                            reason="v0.1 hole milling requires a through bore and hole_radius <= cutter_diameter < hole_diameter - 2*tolerance"))
                        continue
                    if c["flute_length"] < h["depth"]+c["stock_top"]:
                        raise Unsupported("Hole depth plus top stock exceeds flute length")
                    result["operations"].append(dict(kind="holes", template="hole_making", subtype="HOLE_MILLING",
                        name=c["name_prefix"]+"_HOLE_%03d" % index, face_tags=[h["face_tag"]], hole=h,
                        capability="requires_runtime_feature_geometry_and_nonzero_path"))
                continue
            if kind == "face" and c["stock_top"] <= 0:
                result["warnings"].append("Face task omitted: stock_top=0")
                continue
            floor = kind == "face"
            result["operations"].append(dict(kind=kind, template="mill_planar",
                subtype="FLOOR_FACING" if floor else "PLANAR_MILL",
                name=c["name_prefix"]+"_"+kind.upper(),
                face_tags=[outer["z+"]] if floor else [outer[k] for k in ("x-", "x+", "y-", "y+")],
                floor_z=a["bounds"][5] if floor else a["bounds"][2],
                wall_stock=c["finish_allowance"] if kind == "profile_rough" else 0.0,
                cut_pattern="ZigZag" if floor else ("FollowPeriphery" if kind == "profile_rough" else "Profile"),
                capability="requires_runtime_builder_geometry_validation"))
        result.update(ok=True, status="planned_with_unsupported" if result["unsupported"] else "planned")
        result["scope_complete"] = not result["unsupported"]
        result["mcs"] = dict(origin=[a["bounds"][0], a["bounds"][1], a["bounds"][5]],
                             x_axis=[1, 0, 0], y_axis=[0, 1, 0], tool_axis=[0, 0, 1])
    except Exception as exc:
        _failure(result, exc)
    return result


@contextmanager
def _builder(b):
    try:
        yield b
    finally:
        b.Destroy()


def _commit(b):
    if not b.Validate():
        raise Unsupported(type(b).__name__ + ".Validate() returned false")
    b.Commit()


def _member(obj, path):
    for key in path.split("."):
        try:
            obj = getattr(obj, key)
        except AttributeError:
            raise Unsupported("Required NX property missing: " + path)
    return obj


def _value(obj, path, value):
    target = _member(obj, path)
    if hasattr(target, "InheritanceStatus"):
        target.InheritanceStatus = False
    target.Value = value
    if not _close(float(target.Value), value, 1.e-8):
        raise Unsupported("NX rejected explicit value: " + path)


def _length_readback(obj, path, expected, cam, require_intent=False):
    """Check persisted mm, not merely an equal number interpreted as tool %."""
    target = _member(obj, path)
    has_intent = hasattr(target, "Intent")
    rec = dict(value=float(target.Value), native_type=type(target).__name__,
               intent=str(target.Intent) if has_intent else None,
               value_intent_diagnostic=str(target.ValueIntent) if hasattr(target, "ValueIntent") else None,
               inherited=bool(target.InheritanceStatus) if hasattr(target, "InheritanceStatus") else None,
               required_units="mm")
    invalid = (not _close(rec["value"], expected, 1.e-8) or rec["inherited"] is True
               or (require_intent and not has_intent))
    if has_intent:
        invalid = invalid or target.Intent != cam.ParamValueIntent.PartUnits
    elif hasattr(target, "ValueIntent"):
        # SDK marks the ValueIntent setter internal; read only, never set it.
        invalid = invalid or target.ValueIntent != cam.ValueIntent.PartUnits
    if invalid:
        raise Unsupported("Length parameter %s: actual=%s expected_mm=%s intent=PartUnits" %
                          (path, rec, expected))
    return rec


def _length_value(obj, path, value, cam, require_intent=False):
    target = _member(obj, path)
    if hasattr(target, "Intent"):
        target.Intent = cam.ParamValueIntent.PartUnits
    elif require_intent:
        raise Unsupported("Missing required tool-dependent Intent: " + path)
    _value(obj, path, value)
    return _length_readback(obj, path, value, cam, require_intent)


def _tags(geometry):
    return sorted({int(o.Tag) for s in geometry.GeometryList.GetContents() if s for o in s.GetItems()})


def _cs_record(cs):
    p, m = cs.Origin, cs.Orientation.Element
    return dict(origin=[float(p.X), float(p.Y), float(p.Z)],
                matrix=[float(getattr(m, k)) for k in ("Xx", "Xy", "Xz", "Yx", "Yy", "Yz", "Zx", "Zy", "Zz")])


def _geometry(builder, field, objects, stock, tol):
    g = _member(builder, field)
    if _tags(g):
        raise Unsupported("Official template contains unexpected geometry: " + field)
    sets = [s for s in g.GeometryList.GetContents() if s]
    s = sets[0] if sets else g.CreateGeometrySet()
    s.Selection.Add(objects)
    # The stock comes from the operation CutParameters, not a guessed 'Stock'
    # attribute on GeometrySet. Disable template per-set stock/offset overrides.
    s.CustomStock = False
    s.CustomPartOffset = False
    s.CustomTolerance = True
    s.Intol = tol
    s.Outtol = tol
    if not sets:
        g.GeometryList.Append(s)
    # GetItems() may expose only the committed selection, not this builder's
    # pending Selection.Add. Verify exact tags after Commit/reopening instead.


def _geometry_binding(builder, field, objects):
    """Group part geometry needs no per-face cut attributes."""
    g = _member(builder, field)
    existing = _tags(g)
    if existing == sorted(int(o.Tag) for o in objects):
        return  # explicit workpiece binding inherited by the fresh operation
    if existing:
        raise Unsupported("Unexpected preselected geometry in " + field + ": " + str(existing))
    sets = [s for s in g.GeometryList.GetContents() if s]
    s = sets[0] if sets else g.CreateGeometrySet()
    s.Selection.Add(objects)
    if not sets:
        g.GeometryList.Append(s)
    # Required persisted readback is performed by generate after Commit.


def _configure_operation(b, spec, objects, body, part, nx, c, floor_plane, clearance_plane):
    cam = nx.CAM
    _geometry_binding(b, "PartGeometry", [body])
    _geometry(b, "CutAreaGeometry" if spec["kind"] == "face" else "WallGeometry",
              objects, spec["wall_stock"], c["tolerance"])
    b.Geometry.AutoWallSelection = False
    # A FLOOR_WALL exterior is bounded vertically by its selected walls. An
    # explicit floor plane belongs to face milling, not this exterior region.
    if spec["kind"] == "face":
        b.Geometry.FloorPlane = floor_plane
    _length_value(b, "DepthPerCut", c["depth_per_cut"], cam)
    b.CutPattern.CutPattern = getattr(cam.CutPatternBuilder.Types, spec["cut_pattern"])
    step = b.BndStepover
    step.StepoverType = cam.StepoverBuilder.StepoverTypes.Constant
    _length_value(step, "DistanceBuilder", c["stepover"], cam, require_intent=True)
    cp = b.CutParameters
    # The selected-wall allowance belongs to WallStock. PartStockOffset is a
    # separate general offset, not a duplicate of that allowance. NX2412's
    # FLOOR_WALL commit normalizes it independently (v4 native receipt: 0/.2/0).
    _length_value(cp, "PartStockOffset", 0.0, cam)
    _length_value(cp, "WallStock", spec["wall_stock"], cam)
    cp.FloorSameAsPartStock = False
    _length_value(cp, "FloorStock", 0.0, cam)
    if spec["kind"] != "face":
        b.CutDepths = cam.VolumeBased25DMillingOperationBuilder.CutDepthsType.Levels
        _length_value(b, "TopOffset", c["stock_top"], cam)
        _length_value(b, "ZDepthOffset", 0.0, cam)
        b.ExtendWalls = False
        b.FollowNonVerticalWalls = False
        b.AutomaticPartBoundaryMethod = cam.PlanarOperationBuilder.AutomaticPartBoundaryMethodTypes.FollowWallBottom
        cp.CutWallsOnly = True
        # For selected open exterior walls FLOOR_WALL needs a nonzero wall
        # blank thickness. Empty operation BlankGeometry alone does not define
        # material outside those walls, even with a parent AutoBlock workpiece.
        incoming = c["finish_allowance"] if spec["kind"] == "profile_finish" and "profile_rough" in c["operations"] else c["stock_side"]
        _length_value(b, "WallBlankThickness", incoming, cam)
    feeds = b.FeedsBuilder
    feeds.SpindleRpmToggle = 1
    _value(feeds, "SpindleRpmBuilder", c["spindle_rpm"])
    for name, value in (("FeedCutBuilder", c["cut_feed"]),
                        ("FeedFirstCutBuilder", c["cut_feed"]),
                        ("FeedEngageBuilder", c["approach_feed"]),
                        ("FeedApproachBuilder", c["approach_feed"]),
                        ("FeedRetractBuilder", c["retract_feed"]),
                        ("FeedDepartureBuilder", c["retract_feed"]),
                        ("FeedStepoverBuilder", c["cut_feed"])):
        _member(feeds, name).Unit = cam.FeedRateUnit.PerMinute
        _value(feeds, name, value)
    nc = b.NonCuttingBuilder
    nc.ClearanceBuilder.ClearanceType = cam.NcmClearanceBuilder.ClearanceTypes.Plane
    nc.ClearanceBuilder.PlaneXform = clearance_plane
    nc.InitialType = cam.NcmPlanarBuilder.InitialTypes.Clearance
    nc.FinalType = cam.NcmPlanarBuilder.FinalTypes.Clearance
    nc.TransferBetweenLevelsType = cam.NcmPlanarBuilder.TransferBetweenLevelsTypes.Clearance
    nc.TransferWithinLevelsType = cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance


def _raw_path_record(op):
    exists = bool(op.AskPathExists())
    total, cut = float(op.GetToolpathLength()), float(op.GetToolpathCuttingLength())
    return dict(name=str(op.Name), tag=int(op.Tag), path_exists=exists,
                length_mm=total, cutting_length_mm=cut, status=str(op.GetStatus()))


def _verify_profile_stock(actual, expected_wall, expected_blank):
    # PartStockOffset remains diagnostic; selected wall/floor values are the
    # acceptance targets. Do not require two distinct stock controls to agree.
    expected = dict(wall=expected_wall, floor=0.0, blank=expected_blank)
    if any(not _close(actual[k], value) for k, value in expected.items()):
        raise Unsupported("Committed profile stock: actual=%s expected=%s (part is diagnostic)" %
                          (actual, expected))


def _path_record(op):
    rec = _raw_path_record(op)
    exists, total, cut = rec["path_exists"], rec["length_mm"], rec["cutting_length_mm"]
    if not exists or not math.isfinite(total) or not math.isfinite(cut) or total <= 0 or cut <= 0:
        raise Unsupported("No nonzero native cutting toolpath: " + str(op.Name))
    return rec


def _match_readback(actual, expected, path="profile"):
    """Compare the committed native record with requested/configured values."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict) or not set(expected).issubset(actual):
            raise Unsupported("Readback %s: actual=%s expected_fields=%s" % (path, actual, list(expected)))
        for key, value in expected.items():
            _match_readback(actual[key], value, path+"."+key)
        return
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            raise Unsupported("Readback %s: actual=%s expected=%s" % (path, actual, expected))
        for i, value in enumerate(expected):
            _match_readback(actual[i], value, path+"[%d]" % i)
        return
    equal = (isinstance(actual, (int, float)) and not isinstance(actual, bool)
             and math.isfinite(actual) and _close(actual, expected, 1.e-7)) if type(expected) is float else actual == expected
    if not equal:
        raise Unsupported("Readback %s: actual=%s expected=%s" % (path, actual, expected))


def _profile_readback(b, spec, bounds, c, cam, module):
    actual = module.readback(b)
    spec["profile_readback"] = actual  # Retain actuals if any comparison fails.
    _match_readback(actual, spec["profile_configuration"]["readback"])
    _match_readback(actual, dict(
        floor_origin_abs=[0., 0., bounds[2]],
        cut_level_type=str(cam.CutLevelPlanar.Types.Constant), step=c["depth_per_cut"],
        stepover=c["stepover"], stepover_intent=str(cam.ParamValueIntent.PartUnits),
        distance_from_top=0., distance_from_floor=0., zdepth_offset=0.,
        tool_axis_type=str(cam.ToolAxisFixed.Types.Fixed), tool_axis=[0., 0., 1.],
        cut_pattern=str(getattr(cam.CutPatternBuilder.Types, spec["cut_pattern"])),
        part_stock_offset=0., wall_stock=0., floor_stock=0.,
        tool_overhang=c["profile_tool_overhang"], tool_overhang_intent=str(cam.ParamValueIntent.PartUnits),
        clearance_origin_abs=[0., 0., bounds[5]+c["stock_top"]+c["clearance"]],
        spindle_rpm=c["spindle_rpm"], cut_feed=c["cut_feed"], cut_feed_unit=str(cam.FeedRateUnit.PerMinute)))
    for key, side, stock in (("part_boundary", cam.BoundarySet.ToolSideTypes.OutsideOrRight, spec["wall_stock"]),
                             ("blank_boundary", cam.BoundarySet.ToolSideTypes.InsideOrLeft, 0.)):
        _match_readback(actual[key], [dict(boundary_type=str(cam.BoundarySet.BoundaryTypes.Closed),
            tool_side=str(side), tool_position=str(cam.BoundarySet.ToolPositionTypes.Contact),
            custom_stock=True, stock=stock, plane_origin_abs=[0., 0., bounds[5]+c["stock_top"]])], key)
        if len(actual[key][0]["curve_tags"]) != 4:
            raise Unsupported("Committed rectangular boundary must contain four curves: " + key)
    if b.BndStepover.StepoverType != cam.StepoverBuilder.StepoverTypes.Constant:
        raise Unsupported("Committed PLANAR_MILL stepover must be Constant")
    return actual


def _operation_snapshot(setup, op, cam):
    """Diagnostic data survives rollback; these tags then refer to removed objects."""
    rec = _raw_path_record(op)
    rec["parents"] = {}
    for key, view in (("program", cam.CAMSetup.View.ProgramOrder), ("geometry", cam.CAMSetup.View.Geometry),
                      ("tool", cam.CAMSetup.View.MachineTool), ("method", cam.CAMSetup.View.MachineMethod)):
        p = op.GetParent(view)
        rec["parents"][key] = dict(name=str(p.Name), tag=int(p.Tag))
    with _builder(setup.CAMOperationCollection.CreateBuilder(op)) as b:
        rec["builder"] = type(b).__name__
        rec["valid"] = bool(b.Validate())
        if isinstance(b, cam.PlanarMillingBuilder):
            import profile_planar
            rec["profile"] = profile_planar.readback(b)
            return rec
        rec["geometry"] = {}
        for field in ("PartGeometry", "CutAreaGeometry", "WallGeometry", "BlankGeometry", "CheckGeometry"):
            if hasattr(b, field):
                g = getattr(b, field)
                rec["geometry"][field] = dict(tags=_tags(g), sets=int(g.GeometryList.Length))
        rec["parameters"] = {}
        for key in ("DepthPerCut", "TopOffset", "ZDepthOffset", "WallBlankThickness", "AxialDistance", "HelixDiameter"):
            if hasattr(b, key):
                v = getattr(b, key)
                rec["parameters"][key] = float(v.Value) if hasattr(v, "Value") else str(v)
        if hasattr(b, "CutParameters") and hasattr(b.CutParameters, "PartStockOffset"):
            for key in ("PartStockOffset", "WallStock", "FloorStock"):
                rec["parameters"][key] = float(getattr(b.CutParameters, key).Value)
            rec["parameters"]["FloorSameAsPartStock"] = bool(b.CutParameters.FloorSameAsPartStock)
            rec["parameters"]["CutWallsOnly"] = bool(b.CutParameters.CutWallsOnly)
        if hasattr(b, "Geometry"):
            fp = b.Geometry.FloorPlane
            rec["floor"] = None
            if fp is not None:
                p, n = fp.Origin, fp.Normal
                rec["floor"] = dict(origin=[p.X, p.Y, p.Z], normal=[n.X, n.Y, n.Z])
    return rec


def _blank_owned_generated_geometry(part, nx, uf, result, before_bodies, before_curves):
    """Hide only this transaction's proved stock bodies and associated lines."""
    a, c = result["analysis"], result["config"]
    box = a["bounds"]
    offsets=result.get('context_readback',{}).get('blank_offsets') or dict(
        NegativeX=c['stock_side'],PositiveX=c['stock_side'],NegativeY=c['stock_side'],
        PositiveY=c['stock_side'],NegativeZ=c['stock_bottom'],PositiveZ=c['stock_top'])
    def expand(bounds):
        return [bounds[0]-offsets['NegativeX'],bounds[1]-offsets['NegativeY'],bounds[2]-offsets['NegativeZ'],
                bounds[3]+offsets['PositiveX'],bounds[4]+offsets['PositiveY'],bounds[5]+offsets['PositiveZ']]
    stock_box = expand(box)
    rec = dict(before_body_tags=sorted(before_bodies), expected_stock_bounds=stock_box,
               stock_bodies=[], profile_curves=[], unclaimed_new_bodies=[])
    result["generated_geometry_visibility"] = rec

    # UF_ask_bounding_box includes a loose B-surface allowance. NX AutoBlock
    # uses exact extrema instead. Keep the existing bounds contract, and only
    # add a separate exact native proof when a new visible body fails it.
    exact_stock_box = None
    def exact_stock_bounds():
        nonlocal exact_stock_box
        if exact_stock_box is not None:return exact_stock_box
        model = next(b for b in part.Bodies if int(b.Tag)==a['body_tag'])
        matrix_tag,_ = uf.Csys.AskCsysInfo(part.WCS.CoordinateSystem.Tag)
        axes=list(uf.Csys.AskMatrixValues(matrix_tag))
        if any(abs(x-y)>1.e-12 for x,y in zip(axes,[1.,0.,0.,0.,1.,0.,0.,0.,1.])):
            raise Unsupported('Exact AutoBlock fallback requires absolute-aligned WCS')
        corner,directions,distances=uf.ModlGeneral.AskBoundingBoxExact(model.Tag,part.WCS.CoordinateSystem.Tag)
        values=list(map(float,corner))+list(map(float,distances))
        if not all(math.isfinite(x) for x in values) or any(x<=0 for x in distances):
            raise Unsupported('Invalid exact native model bounds')
        for i,row in enumerate(directions):
            if any(abs(v-float(i==j))>1.e-12 for j,v in enumerate(row)):
                raise Unsupported('Exact model bounds are not absolute aligned')
        exact_box=list(corner)+[corner[i]+distances[i] for i in range(3)]
        exact_stock_box=expand(exact_box)
        rec['exact_stock_proof']=dict(source='UF_MODL_ask_bounding_box_exact',model_body_tag=int(model.Tag),
            model_bounds=exact_box,expected_stock_bounds=exact_stock_box,wcs_axes=axes)
        return exact_stock_box

    def complete_axis_box(body,bounds):
        faces=list(body.GetFaces());edges=list(body.GetEdges())
        if len(faces)!=6 or len(edges)!=12:return False
        seen=set()
        for face in faces:
            typ,point,direction,_,_,_,sense=uf.Modeling.AskFaceData(face.Tag)
            if typ!=22 or len(face.GetEdges())!=4:return False
            normal=[float(v)*sense for v in direction]
            axis=max(range(3),key=lambda i:abs(normal[i]))
            if abs(abs(normal[axis])-1.)>1.e-9 or any(abs(normal[i])>1.e-9 for i in range(3) if i!=axis):return False
            side=1 if normal[axis]>0 else 0
            if not _close(float(point[axis]),bounds[axis+3*side]):return False
            seen.add((axis,side))
        if seen!={(i,j) for i in range(3) for j in range(2)}:return False
        return all(e.SolidEdgeType==nx.Edge.EdgeType.Linear and len(e.GetFaces())==2 for e in edges)

    def mark_and_blank(obj, role):
        if int(obj.OwningPart.Tag) != int(part.Tag):
            raise Unsupported("Generated geometry has a foreign owner: %s" % obj.Tag)
        obj.SetUserAttribute("INDEPENDENT_NXCAM_ROLE", -1, role, nx.Update.Option.Now)
        obj.SetUserAttribute("INDEPENDENT_NXCAM_RUN", -1, c["name_prefix"], nx.Update.Option.Now)
        obj.Blank()
        actual_role = obj.GetStringUserAttribute("INDEPENDENT_NXCAM_ROLE", -1)
        if not obj.IsBlanked or actual_role != role:
            raise Unsupported("Generated geometry role/Blank readback failed: tag=%s role=%s blanked=%s" %
                              (obj.Tag, actual_role, obj.IsBlanked))
        return dict(tag=int(obj.Tag), role=str(actual_role), blanked=bool(obj.IsBlanked))

    for body in list(part.Bodies):
        if int(body.Tag) in before_bodies:
            continue
        bounds = [float(v) for v in uf.ModlGeneral.AskBoundingBox(body.Tag)]
        bound_source='analysis_bounds'
        matches=body.IsSolidBody and len(bounds)==6 and all(
            math.isfinite(x) and _close(x,y) for x,y in zip(bounds,stock_box))
        if not matches and body.IsSolidBody and not body.IsBlanked and complete_axis_box(body,bounds):
            matches=all(_close(x,y) for x,y in zip(bounds,exact_stock_bounds()))
            bound_source='exact_native_bounds_and_complete_axis_box'
        guards=[s for s in result['operations'] if s.get('thread_stock_strategy')=='xc.pre_drill_solid/1.0'
                and s.get('thread_stock_readback',{}).get('target_body_tag')==int(body.Tag)]
        if guards:
            proof=guards[0]['thread_stock_readback']
            if (not body.IsBlanked or not body.IsSolidBody or
                [s['name'] for s in guards]!=proof['operations'] or
                not all(s['thread_stock_readback']==proof and proof['native_geometry_verified'] for s in guards)):
                raise Unsupported('Incomplete or ambiguous pre-drill target')
            item=mark_and_blank(body,'thread_pre_drill_solid')
            item.update(bounds=bounds,operations=proof['operations'])
            rec.setdefault('pre_drill_solids',[]).append(item)
        elif matches:
            item = mark_and_blank(body, "autoblock_stock")
            item["bounds"] = bounds
            item['bound_source']=bound_source
            rec["stock_bodies"].append(item)
        else:
            guard_rows=[r for spec in result['operations'] for r in spec.get('thread_stock_readback',{}).get('blind_caps',[]) if r['tag']==int(body.Tag)]
            if guard_rows:
                if len(guard_rows)!=1 or not guard_rows[0].get('native_geometry_verified') or not body.IsBlanked:
                    raise Unsupported('Ambiguous or unverified generated blind guard')
                item=mark_and_blank(body,'blind_entry_cap')
                item['bounds']=bounds
                rec.setdefault('blind_entry_caps',[]).append(item)
            else:
                rec["unclaimed_new_bodies"].append(dict(tag=int(body.Tag), bounds=bounds, blanked=bool(body.IsBlanked)))
    declared = set()
    for spec in result["operations"]:
        if spec["kind"].startswith("profile"):
            for key in ("part_boundary", "blank_boundary"):
                for boundary in spec["profile_readback"][key]:
                    declared.update(boundary["curve_tags"])
    if declared & before_curves:
        raise Unsupported("Refusing to hide pre-existing profile curves")
    curves = {int(curve.Tag): curve for curve in part.Curves if int(curve.Tag) in declared}
    if set(curves) != declared:
        raise Unsupported("Created profile curve membership changed before visibility cleanup")
    for tag in sorted(curves):
        rec["profile_curves"].append(mark_and_blank(curves[tag], "profile_boundary"))
    if rec["unclaimed_new_bodies"]:
        result["warnings"].append("Unmatched new bodies were not claimed or hidden; see generated_geometry_visibility.")
        if any(not b['blanked'] for b in rec['unclaimed_new_bodies']):
            raise Unsupported('Unclaimed generated visible body would invalidate the next sole-body selection')


def _hole_mode_readback(b, cam):
    """NX2412-only normalization, after native feature geometry validation."""
    flags = []
    expected_modes = (("CutPattern", cam.CylinderMillingBuilder.CutPatternTypes.Helical),
                      ("MotionOutput", cam.CylinderMillingBuilder.MotionOutputTypes.SingleMoves),
                      ("DepthPerRevolution", cam.CylinderMillingBuilder.DepthPerRevolutionTypes.Distance),
                      ("BlankDiameter", cam.CylinderMillingBuilder.BlankDiameterTypes.Diameter))
    for key, expected_mode in expected_modes:
        actual = getattr(b, key)
        if actual == expected_mode:
            continue
        if key == "BlankDiameter" and str(actual) == "2":
            flags.append(dict(member=key, requested=str(expected_mode), actual="2", public_sdk_named=False,
                scope="NX2412/hole_making/HOLE_MILLING/Helical/modern_feature",
                evidence="validation/hole_native_diagnostic.json + independent_hole_diagnostic.clsf",
                requires_verified_feature_dimensions_and_nonzero_cutting_path=True))
            continue
        raise Unsupported("Committed hole mode %s: actual=%s expected=%s" % (key, actual, expected_mode))
    return flags


def _clear_owned_hole_defaults(b, nx, part, operation, fresh_tags, feature_geometry=None):
    """Reset defaults ONLY on an operation just created by this generate call.

    Do not probe default HoleBossSet.GetMachiningFeature: NX can return a type
    error for its uninitialized placeholder. Ownership is the deletion boundary.
    Existing operations/source templates cannot enter this path through config.
    """
    tag = int(operation.Tag)
    edited = b.GetObject()
    if tag not in fresh_tags or edited is None or int(edited.Tag) != tag:
        raise Unsupported("Hole reset requires this run's fresh operation: actual_builder=%s expected_new_tag=%s" %
                          (None if edited is None else int(edited.Tag), tag))
    expected_owner = int(part.Tag)
    owners = [int(operation.OwningPart.Tag), int(edited.OwningPart.Tag)]
    if any(owner != expected_owner for owner in owners):
        raise Unsupported("Hole reset owner mismatch: actual=%s expected=%s" % (owners, expected_owner))
    hole_list = (feature_geometry.GeometryList if feature_geometry is not None
                 else b.Geometry.HoleBossGeom.HoleList)
    removed = [int(x.Tag) for x in hole_list.GetContents() if x]
    hole_list.Clear(nx.ObjectList.DeleteOption.Delete)
    remaining = [int(x.Tag) for x in hole_list.GetContents() if x]
    if remaining:
        raise Unsupported("Owned default hole deletion failed: actual=%s expected=[]" % remaining)
    return dict(operation_tag=tag, target_part_tag=expected_owner, removed_default_tags=removed)


def _configure_hole(b, spec, face, part, nx, c, clearance_plane, operation, fresh_tags):
    """Native per-cylinder feature construction, no imported operation/template data."""
    cam, h = nx.CAM, spec["hole"]
    # Use ONE geometry editor. Loading modern FeatureGeometry after modifying
    # legacy HoleBossGeom can restore its untouched default feature at Commit.
    fg = b.GetFeatureGeometry()
    fg.InitializeData(False)
    spec["hole_defaults_reset"] = _clear_owned_hole_defaults(b, nx, part, operation, fresh_tags, fg)
    feature_type = str(operation.GetInProcessFeatureType())
    if not feature_type:
        raise Unsupported("Official HOLE_MILLING operation has no in-process feature type")
    # NX performs recognition on the actual cylinder. The official operation's
    # feature type is only the fallback type; no guessed feature schema names.
    if 'bound_bore' in spec:
        # Attach the committed CAM feature. Do not repeat NX feature search
        # on transient preview bodies or recreate a shared pilot/drill pair.
        bore=spec.pop('bound_bore')
        if face.Tag not in {f.Tag for f in bore.GetFaces()}:
            raise ValueError('Selected cylinder is outside the machining feature')
        features=list(fg.CreateFeatures([bore],feature_type))
        spec['bound_feature_tag']=int(bore.Tag)
    else:
        features = list(fg.CreateFeatures([face], feature_type))
    if len(features) != 1:
        raise Unsupported("Native hole recognition: feature_count=%s expected=1" % len(features))
    # CreateFeatures returns recognized features; it does not promise to append
    # their editors to this operation. Attach explicitly, then do NOT initialize
    # again: that can discard this builder's uncommitted geometry list.
    sets = [s for s in fg.GeometryList.GetContents() if s]
    attached = [s for s in sets if int(s.GetFeature().Tag) == int(features[0].Tag)]
    if len(attached) > 1 or (sets and not attached):
        raise Unsupported("Unexpected feature editors after native CreateFeatures")
    feature_set = attached[0] if attached else fg.AddFeatureSet(features[0], feature_type)
    if int(feature_set.Tag) not in [int(s.Tag) for s in fg.GeometryList.GetContents() if s]:
        fg.GeometryList.Append(feature_set)
    if 'bound_feature_tag' not in spec:
        feature_set.Selection.Add([face])
    # Adding the feature editor may reset geometry options. Apply them to the
    # attached in-process feature, after all list/selection changes are finished.
    fg.UseModelDepth = True
    feature_set.GetFeature().SetCoordinateSystem(nx.Point3d(*h["center"]), nx.Vector3d(1.,0.,0.), nx.Vector3d(0.,1.,0.))
    spec["feature_creation"] = dict(editor=type(fg).__name__, in_process_type=feature_type,
                                   feature_count=len(features), feature_tag=int(features[0].Tag),
                                   feature_set_tag=int(feature_set.Tag),
                                   feature_set_count=int(fg.GeometryList.Length), selected_tags=_tags(fg))
    b.MotionOutput = cam.CylinderMillingBuilder.MotionOutputTypes.SingleMoves
    b.CutPattern = cam.CylinderMillingBuilder.CutPatternTypes.Helical
    b.DepthPerRevolution = cam.CylinderMillingBuilder.DepthPerRevolutionTypes.Distance
    b.AxialDistance.Intent = cam.ParamValueIntent.PartUnits
    _value(b, "AxialDistance", c["depth_per_cut"])
    # The target bore diameter belongs to the bound CAM feature. HelixDiameter
    # is a separate motion parameter, not a second feature-diameter setter.
    # Pure Helical uses the recognized cylinder; retain optional spiral controls
    # as diagnostics instead of forcing their inactive values to the hole size.
    b.BlankDiameter = cam.CylinderMillingBuilder.BlankDiameterTypes.Diameter
    b.StartDiameter.Intent = cam.ParamValueIntent.PartUnits
    _value(b, "StartDiameter", 0.0)  # solid stock, no assumed pilot bore
    b.CleanupPasses = True
    top = b.CuttingParameters.TopOffset  # VerticalPosition, not InheritableDouble
    top.OffsetType = cam.VerticalPosition.OffsetTypes.Distance
    top.Distance = c["stock_top"]
    _value(b.CuttingParameters, "BottomStock", 0.0)
    feeds = b.FeedsBuilder
    feeds.SpindleRpmToggle = 1
    _value(feeds, "SpindleRpmBuilder", c["spindle_rpm"])
    for key, value in (("FeedCutBuilder", c["cut_feed"]),
                       ("FeedEngageBuilder", c["approach_feed"]),
                       ("FeedApproachBuilder", c["approach_feed"]),
                       ("FeedRetractBuilder", c["retract_feed"])):
        _member(feeds, key).Unit = cam.FeedRateUnit.PerMinute
        _value(feeds, key, value)
    nc = b.NonCuttingBuilder
    nc.TransferClearance.ClearanceType = cam.NcmClearanceBuilder.ClearanceTypes.Plane
    nc.TransferClearance.PlaneXform = clearance_plane
    nc.InitialType = cam.NcmHoleMachining.InitialTypes.Clearance
    nc.FinalType = cam.NcmHoleMachining.FinalTypes.Clearance
    nc.TransferBetweenRegions.Type = cam.NcmTransfer.TransferTypes.Clearance
    b.CollisionCheck = True
    nc.CollisionCheck = True


def _hole_readback(b, face, spec, c, nx, clearance_plane):
    cam = nx.CAM
    fg = b.GetFeatureGeometry()
    # Readback must be read-only. Parent hole_reload_probe proves InitializeData
    # clears a valid reopened feature list and its D12/depth20 legacy view.
    native_tags = _tags(fg)
    sets = [s for s in fg.GeometryList.GetContents() if s]
    spec["committed_feature_geometry"] = dict(tags=native_tags, feature_set_count=len(sets),
                                              feature_set_types=[type(s).__name__ for s in sets])
    if len(sets) != 1:
        raise Unsupported("Committed hole feature editors: actual=%s expected=1" % len(sets))
    feature = sets[0].GetFeature()
    area = str(feature.GetMachiningArea(face))
    spec["committed_feature_geometry"].update(area=area, feature_type=type(feature).__name__,
                                              use_model_depth=bool(fg.UseModelDepth))
    if not area:
        raise Unsupported("Committed modern hole geometry: tags=%s area=%s expected_face=%s use_model_depth=%s" %
                          (native_tags, area, int(face.Tag), fg.UseModelDepth))
    items = [x for x in b.Geometry.HoleBossGeom.HoleList.GetContents() if x]
    if len(items) != 1:
        raise Unsupported("Committed hole count: actual=%s expected=1" % len(items))
    hs, h = items[0], spec["hole"]
    actual = dict(diameter=float(hs.Diameter), depth=float(hs.Depth))
    expected = dict(diameter=h["diameter"], depth=h["depth"])
    if any(not _close(actual[k], expected[k]) for k in expected):
        raise Unsupported("Committed hole dimensions: actual=%s expected=%s" % (actual, expected))
    if hs.DepthLimit != cam.HoleBossSet.DepthLimitTypes.Through:
        raise Unsupported("Committed hole depth limit is not Through")
    # The native recognizer owns the axis object; use its machining-feature
    # coordinate system, rather than assuming a legacy Direction wrapper.
    feature = hs.GetMachiningFeature()
    tags = sorted(int(f.Tag) for f in feature.GetFaces())
    links = [dict(tag=int(obj.Tag), type=type(obj).__name__) for obj in feature.GetGeometry()]
    spec["committed_feature_geometry"].update(native_face_tags=tags, native_geometry=links,
                                              machining_feature_tag=int(feature.Tag))
    if int(face.Tag) not in tags:
        raise Unsupported("Committed hole native faces: actual=%s expected_contains=%s" % (tags, int(face.Tag)))
    # NX may persist an explicit feature depth rather than model-following mode.
    # Acceptance is based on native feature dimensions AND cylinder membership.
    depth_source = "model_verified" if fg.UseModelDepth else "explicit_verified"
    spec["committed_feature_geometry"]["depth_source"] = depth_source
    feature_cs = _cs_record(feature.CoordinateSystem)
    axis_values = feature_cs["matrix"][6:9]
    if any(not _close(x, y, 1.e-7) for x, y in zip(axis_values, [0., 0., 1.])):
        raise Unsupported("Committed hole axis: actual=%s expected=[0,0,1]" % axis_values)
    spec["hole_motion_parameters"] = dict(
        cut_pattern=str(b.CutPattern), motion_output=str(b.MotionOutput),
        depth_per_revolution=str(b.DepthPerRevolution), blank_diameter_mode=str(b.BlankDiameter),
        diameter_for_helix=str(b.DiameterForHelix),
        helix_diameter_diagnostic=dict(value=float(b.HelixDiameter.Value), intent=str(b.HelixDiameter.Intent)),
        target_diameter_source="verified_native_CAM_feature", target_diameter_mm=actual["diameter"],
        motion_envelope_verified=False)
    spec["hole_motion_parameters"]["accepted_normalized_flags"] = _hole_mode_readback(b, cam)
    for key, expected_value in (("AxialDistance", c["depth_per_cut"]), ("StartDiameter", 0.0)):
        value = getattr(b, key)
        if value.Intent != cam.ParamValueIntent.PartUnits or not _close(value.Value, expected_value):
            raise Unsupported("Committed hole %s: value=%s intent=%s expected_part_units=%s" %
                              (key, value.Value, value.Intent, expected_value))
    top = b.CuttingParameters.TopOffset
    if top.OffsetType != cam.VerticalPosition.OffsetTypes.Distance or not _close(top.Distance, c["stock_top"]):
        raise Unsupported("Committed hole top offset: actual=%s expected=%s" % (top.Distance, c["stock_top"]))
    if not _close(b.CuttingParameters.BottomStock.Value, 0.0):
        raise Unsupported("Committed hole bottom stock must be zero")
    nc = b.NonCuttingBuilder
    clearance = nc.TransferClearance
    if clearance.ClearanceType != cam.NcmClearanceBuilder.ClearanceTypes.Plane:
        raise Unsupported("Committed hole clearance must be a plane")
    actual_plane = clearance.PlaneXform
    p, n = actual_plane.Origin, actual_plane.Normal
    reference = clearance_plane.Origin
    if any(not _close(x, y) for x, y in zip([p.X,p.Y,p.Z,n.X,n.Y,n.Z], [reference.X,reference.Y,reference.Z,0.,0.,1.])):
        raise Unsupported("Committed hole clearance plane differs from configured plane")
    return dict(face_tag=int(face.Tag), native_face_tags=tags, dimensions=actual, axis=axis_values,
                feature_coordinate_system=feature_cs,
                depth_source=depth_source, use_model_depth=bool(fg.UseModelDepth),
                top_offset_mm=float(top.Distance), bottom_stock_mm=float(b.CuttingParameters.BottomStock.Value),
                clearance_z=float(p.Z),
                feature_type=type(feature).__name__)


def _record_generation(result, mark):
    """Publish the retained subset only after all native paths were read back."""
    reads = result["readback"]
    retained = [(r["tag"], r["name"]) for r in reads]
    created = [(c["tag"], c["name"]) for c in result["created"] if c["kind"] in DEFAULT_CONFIG["operations"]]
    if (result["rolled_back"] or not reads or len(reads) != len(result["operations"]) or
            len({r["tag"] for r in reads}) != len(reads) or retained != created):
        raise Unsupported("Incomplete native path readback")
    complete = not result["unsupported"]
    result.update(ok=complete, status="generated" if complete else "partial_unsupported",
                  implemented_operations_verified=True, undo_mark_id=int(mark),
                  scope_complete=complete, generation_committed=True,
                  verification=dict(committed_parameters=True, native_nonzero_cutting_paths=True,
                                    clsf_geometry=False, production_accepted=False))


def generate(part, config=None):
    """Default dry run. execute=True: native CAM writes in an undo transaction.

    Missing required properties, bad geometry or zero paths abort and roll back.
    Unsupported hole tasks are reported separately; they never become empty ops.
    Success means nonzero CAM paths for the requested implemented subset, not IPW.
    """
    result = plan(part, config)
    result.update(action="generate", created=[], readback=[], rolled_back=False)
    if not result["ok"]:
        return result
    c = result["config"]
    if c["execute"] is not True:
        result["status"] = "dry_run"
        return result
    result["ok"] = False
    if not result["operations"]:
        result.update(status="unsupported", errors=[dict(type="Unsupported", message="No supported operations requested")])
        return result
    mark = None
    try:
        nx, session, uf = _nx()
        cam, a = nx.CAM, result["analysis"]
        profile_module = None
        if any(s["kind"].startswith("profile") for s in result["operations"]):
            import profile_planar as profile_module
            result["profile_module_version"] = profile_module.VERSION
        # Never reuse prior-plan tags supplied by callers; analysis above is fresh.
        body = next(x for x in part.Bodies if int(x.Tag) == a["body_tag"])
        faces = {int(f.Tag): f for f in body.GetFaces()}
        before_body_tags = {int(obj.Tag) for obj in part.Bodies}
        before_curve_tags = {int(obj.Tag) for obj in part.Curves}
        mark = session.SetUndoMark(nx.Session.MarkVisibility.Visible, "Independent NX CAM")
        if not session.IsCamSessionInitialized():
            session.CreateCamSession()
        try:
            setup = part.CAMSetup
        except nx.NXException:
            setup = None
        if setup is None or int(setup.Tag) == 0:
            setup = part.CreateCamSetup("mill_planar")
        groups = setup.CAMGroupCollection
        use = cam.NCGroupCollection.UseDefaultName.FalseValue
        prefix = c["name_prefix"]
        # Require fresh names. Existing objects and their toolpaths cannot pass as ours.
        group_names = [prefix+"_"+k for k in ("PROGRAM", "METHOD", "MCS", "WORKPIECE", "TOOL")]
        for name in group_names:
            try:
                found = groups.FindObject(name)
            except nx.NXException:
                found = None
            if found is not None:
                raise Unsupported("Name already exists; use a new prefix: " + name)
        for spec in result["operations"]:
            try:
                found = setup.CAMOperationCollection.FindObject(spec["name"])
            except nx.NXException:
                found = None
            if found is not None:
                raise Unsupported("Operation already exists: " + spec["name"])
        def new_group(method, parent, subtype, name):
            obj = getattr(groups, method)(parent, "mill_planar", subtype, use, name)
            setup.SetTemplateStatus([obj], False, False)
            result["created"].append(dict(name=str(obj.Name), tag=int(obj.Tag), kind=subtype))
            return obj
        program = new_group("CreateProgram", setup.GetRoot(cam.CAMSetup.View.ProgramOrder), "PROGRAM", group_names[0])
        method = new_group("CreateMethod", setup.GetRoot(cam.CAMSetup.View.MachineMethod), "MILL_METHOD", group_names[1])
        mcs = new_group("CreateGeometry", setup.GetRoot(cam.CAMSetup.View.Geometry), "MCS", group_names[2])
        wp = new_group("CreateGeometry", mcs, "WORKPIECE", group_names[3])
        tool = new_group("CreateTool", setup.GetRoot(cam.CAMSetup.View.MachineTool), "MILL", group_names[4])
        cs = part.CoordinateSystems.CreateCoordinateSystem(nx.Point3d(*result["mcs"]["origin"]),
                 nx.Vector3d(1., 0., 0.), nx.Vector3d(0., 1., 0.))
        with _builder(groups.CreateMillOrientGeomBuilder(mcs)) as b:
            b.McsLocationMode = cam.OrientGeomBuilder.McsLocationModes.Specify
            b.Mcs = cs
            b.Rcs = cs
            b.LinkRcsToMcs = True
            b.FixtureOffsetBuilder.Value = 1
            b.SetCsysPurposeMode(cam.OrientGeomBuilder.CsysPurposeModes.Main)
            b.SetToolAxisMode(cam.OrientGeomBuilder.ToolAxisModes.PositiveZOfMcs)
            _commit(b)
        offsets = {"NegativeX": c["stock_side"], "PositiveX": c["stock_side"],
                   "NegativeY": c["stock_side"], "PositiveY": c["stock_side"],
                   "NegativeZ": c["stock_bottom"], "PositiveZ": c["stock_top"]}
        with _builder(groups.CreateMillGeomBuilder(wp)) as b:
            _geometry_binding(b, "PartGeometry", [body])
            blank = b.BlankGeometry
            blank.BlankDefinitionType = cam.GeometryGroup.BlankDefinitionTypes.AutoBlock
            for axis, value in offsets.items():
                setattr(blank, "AutoBlockOffset"+axis, value)
            _commit(b)
        tool_fields = {"TlDiameterBuilder": c["tool_diameter"], "TlFluteLnBuilder": c["flute_length"],
                       "TlHeightBuilder": c["tool_length"], "TlCor1RadBuilder": 0.,
                       "TlShankDiaBuilder": c["tool_diameter"], "TlNumFlutesBuilder": 4,
                       "TlNumberBuilder": 1, "TlAdjRegBuilder": 1}
        with _builder(groups.CreateMillToolBuilder(tool)) as b:
            for key, value in tool_fields.items():
                _value(b, key, value)
            _commit(b)
        # Reopen committed builders to verify persisted geometry/stock/tool values.
        with _builder(groups.CreateMillGeomBuilder(wp)) as b:
            if _tags(b.PartGeometry) != [a["body_tag"]]:
                raise Unsupported("Committed workpiece binding mismatch: actual=%s expected=%s" % (_tags(b.PartGeometry), [a["body_tag"]]))
            if b.BlankGeometry.BlankDefinitionType != cam.GeometryGroup.BlankDefinitionTypes.AutoBlock:
                raise Unsupported("Committed blank is not AutoBlock")
            for axis, value in offsets.items():
                if not _close(getattr(b.BlankGeometry, "AutoBlockOffset"+axis), value):
                    raise Unsupported("Committed blank offset %s: actual=%s expected=%s" % (axis, getattr(b.BlankGeometry, "AutoBlockOffset"+axis), value))
        with _builder(groups.CreateMillToolBuilder(tool)) as b:
            for key, value in tool_fields.items():
                if not _close(float(getattr(b, key).Value), value):
                    raise Unsupported("Committed tool parameter %s: actual=%s expected=%s" % (key, getattr(b, key).Value, value))
        with _builder(groups.CreateMillOrientGeomBuilder(mcs)) as b:
            expected_cs = dict(origin=result["mcs"]["origin"], matrix=[1., 0., 0., 0., 1., 0., 0., 0., 1.])
            result["mcs_readback"] = {}
            for field in ("Mcs", "Rcs"):
                actual_cs = _cs_record(getattr(b, field))
                result["mcs_readback"][field] = actual_cs
                if any(not _close(x, y, 1.e-7) for key in ("origin", "matrix") for x, y in zip(actual_cs[key], expected_cs[key])):
                    raise Unsupported("Committed %s mismatch: actual=%s expected=%s" % (field, actual_cs, expected_cs))
            if int(b.FixtureOffsetBuilder.Value) != 1 or not b.LinkRcsToMcs:
                raise Unsupported("Committed MCS fixture/link mismatch")
        result["context_readback"] = dict(workpiece_body_tag=a["body_tag"], blank_offsets=offsets, tool=tool_fields)
        def plane(z):
            return part.Planes.CreatePlane(nx.Point3d(0., 0., z), nx.Vector3d(0., 0., 1.), nx.SmartObject.UpdateOption.WithinModeling)
        clearance = plane(a["bounds"][5]+c["stock_top"]+c["clearance"])
        ops = []
        fresh_operation_tags = set()
        for spec in result["operations"]:
            op = setup.CAMOperationCollection.Create(program, method, tool, wp,
                    spec["template"], spec["subtype"], cam.OperationCollection.UseDefaultName.FalseValue, spec["name"])
            fresh_operation_tags.add(int(op.Tag))
            result["created"].append(dict(name=str(op.Name), tag=int(op.Tag), kind=spec["kind"]))
            setup.SetTemplateStatus([op], False, False)
            selected = [faces[t] for t in spec["face_tags"]]
            is_profile = spec["kind"].startswith("profile")
            create_builder = (setup.CAMOperationCollection.CreatePlanarMillingBuilder if is_profile
                              else setup.CAMOperationCollection.CreateBuilder)
            with _builder(create_builder(op)) as b:
                if spec["kind"] == "holes":
                    _configure_hole(b, spec, selected[0], part, nx, c, clearance, op, fresh_operation_tags)
                elif is_profile:
                    spec["profile_configuration"] = profile_module.configure(
                        b, part, a["bounds"], c, finish=(spec["kind"] == "profile_finish"))
                else:
                    floor = plane(spec["floor_z"])
                    _configure_operation(b, spec, selected, body, part, nx, c, floor, clearance)
                _commit(b)
            # Template builders can reapply their template flags at Commit.
            setup.SetTemplateStatus([op], False, False)
            with _builder(create_builder(op)) as b:
                if spec["kind"] == "holes":
                    spec["geometry_readback"] = _hole_readback(b, selected[0], spec, c, nx, clearance)
                elif is_profile:
                    _profile_readback(b, spec, a["bounds"], c, cam, profile_module)
                else:
                    field = "CutAreaGeometry" if spec["kind"] == "face" else "WallGeometry"
                    if _tags(getattr(b, field)) != sorted(spec["face_tags"]):
                        raise Unsupported("Committed operation face binding mismatch: actual=%s expected=%s" % (_tags(getattr(b, field)), sorted(spec["face_tags"])))
                    spec["length_parameters"] = {}
                    for key, expected in (("DepthPerCut", c["depth_per_cut"]),
                                          ("BndStepover.DistanceBuilder", c["stepover"]),
                                          ("CutParameters.PartStockOffset", 0.0),
                                          ("CutParameters.WallStock", spec["wall_stock"]),
                                          ("CutParameters.FloorStock", 0.0)):
                        spec["length_parameters"][key] = _length_readback(
                            b, key, expected, cam, require_intent=(key == "BndStepover.DistanceBuilder"))
                    if b.BndStepover.StepoverType != cam.StepoverBuilder.StepoverTypes.Constant:
                        raise Unsupported("Committed stepover type must be Constant")
                if not _close(b.FeedsBuilder.SpindleRpmBuilder.Value, c["spindle_rpm"]):
                    raise Unsupported("Committed spindle mismatch")
                if not _close(b.FeedsBuilder.FeedCutBuilder.Value, c["cut_feed"]):
                    raise Unsupported("Committed cutting feed mismatch")
                _commit_validate = b.Validate()
                if not _commit_validate:
                    raise Unsupported("Committed operation validation failed")
            ops.append(op)
        generator = setup.CreateToolpathGenerateBuilder(ops)
        generated = []
        result["generation_results"] = []
        try:
            generator.GenerationType = cam.ToolpathGenerateBuilder.Types.Foreground
            generated = list(generator.Generate())
            generator.WaitGenerationDone()
            for item in generated:
                code = item.GetResult()
                code = int(getattr(code, "value", code))
                owner = item.GetObject()
                result["generation_results"].append(dict(backend="nxopen", name=str(owner.Name), result=code))
                # A failed NXOpen attempt remains in the receipt. A subsequent
                # UF recompute must still supply a real nonzero cutting path.
        finally:
            for item in generated:
                item.Dispose()
            generator.Dispose()
        result["before_uf_readback"] = [_raw_path_record(op) for op in ops]
        # NX2412 can leave operations without generated motions through the
        # builder route. UF is a second real native generation, never a fake path.
        for op, rec in zip(ops, result["before_uf_readback"]):
            if not rec["path_exists"] or rec["cutting_length_mm"] <= 0:
                try:
                    success = bool(uf.Param.Generate(op.Tag))
                    result["generation_results"].append(dict(backend="uf_param", name=str(op.Name), result=success))
                except Exception as native_error:
                    result["generation_results"].append(dict(backend="uf_param", name=str(op.Name), error=str(native_error)))
        result["diagnostics_before_rollback"] = []
        for op in ops:
            try:
                result["diagnostics_before_rollback"].append(_operation_snapshot(setup, op, cam))
            except Exception as diagnostic_error:
                rec = _raw_path_record(op)
                rec["diagnostic_error"] = str(diagnostic_error)
                result["diagnostics_before_rollback"].append(rec)
        result["readback"] = [_path_record(op) for op in ops]
        _blank_owned_generated_geometry(part, nx, uf, result, before_body_tags, before_curve_tags)
        _record_generation(result, mark)
    except Exception as exc:
        result["status"] = "failed"
        _failure(result, exc)
        if mark is not None:
            try:
                session.UndoToMark(mark, None)
                session.DeleteUndoMark(mark, None)
                result.update(rolled_back=True, attempted_created=result["created"], created=[], readback=[])
            except Exception as undo_exc:
                result["errors"].append(dict(type="RollbackFailed", message=str(undo_exc), traceback=traceback.format_exc()))
                result["status"] = "failed_state_unknown"
    return result
