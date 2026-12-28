"""Through/flat-blind and two-stage coaxial CAM; inert outside explicit calls.

Parent owns operation creation, tool/MCS/stock binding, Undo, commit, generation,
post-generation readback and gouge/CLSF checks. See COMPLEX_HOLES_CONTRACT.md.
Two-stage holes require a live StepRun and sequential native generation.
"""
from collections import Counter
import copy
import json
import math
import re
import hashlib
import uuid

import auto_cam as _core

VERSION = "0.2.0"
Unsupported = _core.Unsupported
GEOMETRY_TOLERANCE = 1.e-4


class NativeHoleError(Unsupported):
    def __init__(self, message, diagnostics):
        self.diagnostics = diagnostics
        super().__init__(message + ": " + json.dumps(diagnostics, ensure_ascii=False, allow_nan=False))


def _number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("Invalid finite number: " + label)
    return float(value)


def _config(config):
    if not isinstance(config, dict):
        raise ValueError("config must be a dict (normalized complex_cam config is supported)")
    c = dict(_core.DEFAULT_CONFIG, **copy.deepcopy(config))
    for name in ("tool_diameter", "flute_length", "tool_length", "depth_per_cut",
                 "tolerance", "clearance", "spindle_rpm", "cut_feed", "approach_feed", "retract_feed"):
        c[name] = _number(c[name], name)
        if c[name] <= 0:
            raise ValueError("Parameter must be positive: " + name)
    for name in ("stock_top", "stock_bottom"):
        c[name] = _number(c[name], name)
        if c[name] < 0:
            raise ValueError("Negative stock: " + name)
    if c["stock_bottom"] != 0 and not c.get("setup_binding"):
        raise Unsupported("Bottom stock needs another setup")
    if c["flute_length"] > c["tool_length"] or c["depth_per_cut"] > c["flute_length"]:
        raise ValueError("Invalid flute/tool length or axial step")
    if c["tolerance"] > .1:
        raise ValueError("tolerance exceeds 0.1 mm")
    if not isinstance(c["name_prefix"], str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,23}", c["name_prefix"]):
        raise ValueError("Invalid operation name prefix")
    return c


def _near(a, b, tol=GEOMETRY_TOLERANCE):
    return math.isfinite(float(a)) and math.isfinite(float(b)) and abs(float(a)-float(b)) <= tol


def _positive_tags(tags):
    return isinstance(tags, list) and bool(tags) and all(type(t) is int and t > 0 for t in tags)


def _plan_two_step(hole, a, c, index, plan_id, seen):
    """Analytic two-cylinder oracle, with lower pilot before upper counterbore."""
    segments = hole["segments"]
    if len(segments) != 2 or hole["kind"] not in ("stepped_through", "stepped_blind"):
        raise Unsupported("ONLY_TWO_COAXIAL_STEPS_ENABLED")
    through = hole["kind"] == "stepped_through"
    if hole.get("through") is not through or hole["termination"] != ("through" if through else "blind"):
        raise Unsupported("INCONSISTENT_STEPPED_TERMINATION")
    if hole.get("top_down_diameters_nonincreasing") is not True or not _positive_tags(hole.get("entry_face_tags")):
        raise Unsupported("STEP_ACCESS_TOPOLOGY_UNPROVEN")
    if through:
        if not _positive_tags(hole.get("exit_face_tags")) or hole.get("bottom_face_tags"):
            raise Unsupported("THROUGH_EXIT_TOPOLOGY_UNPROVEN")
    elif (not _positive_tags(hole.get("bottom_face_tags")) or len(hole["bottom_face_tags"]) != 1 or hole.get("exit_face_tags")):
        raise Unsupported("BLIND_FLAT_BOTTOM_TOPOLOGY_UNPROVEN")
    tags = [s["face_tag"] for s in segments]
    if not _positive_tags(tags) or len(set(tags)) != 2 or hole.get("face_tags") != tags or set(tags) & seen:
        raise Unsupported("INVALID_OR_REUSED_CYLINDER_FACE")
    upper, lower = segments
    for s in segments:
        for key in ("top_z", "bottom_z", "depth", "diameter"):
            _number(s[key], "step " + key)
        if s["diameter"] <= 0 or s["depth"] <= 0 or not _near(s["depth"], s["top_z"]-s["bottom_z"]):
            raise Unsupported("INVALID_STEP_DIMENSIONS")
    center = [_number(v, "center") for v in hole["center"]]
    if (len(center) != 3 or not _near(center[2], upper["top_z"]) or
            not _near(hole["entry_z"], upper["top_z"]) or not _near(upper["bottom_z"], lower["top_z"]) or
            not _near(hole["bottom_z"], lower["bottom_z"]) or
            not _near(hole["depth"], center[2]-lower["bottom_z"]) or
            upper["diameter"] <= lower["diameter"]+2*c["tolerance"]):
        raise Unsupported("STEP_BOUNDS_OR_DIAMETERS_DISAGREE")
    box = a["bounds"]
    if lower["bottom_z"] < box[2]-GEOMETRY_TOLERANCE or center[2] > box[5]+GEOMETRY_TOLERANCE:
        raise Unsupported("STEP_OUTSIDE_BODY_Z")
    if not through and lower["bottom_z"] <= box[2]+GEOMETRY_TOLERANCE:
        raise Unsupported("BLIND_BOTTOM_HAS_NO_MATERIAL_MARGIN")
    tool, pilot_radius = c["tool_diameter"], lower["diameter"]/2
    if not pilot_radius <= tool < lower["diameter"]-2*c["tolerance"]:
        raise Unsupported("PILOT_TOOL_OUTSIDE_FULL_CLEARING_HELIX_RANGE")
    inner = max(0., upper["diameter"]/2-tool)
    if pilot_radius < inner+c["tolerance"]:
        raise Unsupported("PILOT_TOO_SMALL_TO_COVER_UPPER_HELIX_CENTRAL_CORE")
    stock_top = box[5]+c["stock_top"]
    if stock_top-lower["bottom_z"] > c["flute_length"]+GEOMETRY_TOLERANCE:
        raise Unsupported("FLUTE_TOO_SHORT_FROM_GLOBAL_STOCK_TOP")
    ops = []
    for order, s in enumerate((lower, upper), 1):
        is_pilot = order == 1
        termination = hole["termination"] if is_pilot else "blind"
        h = dict(face_tag=s["face_tag"], center=list(center), diameter=s["diameter"],
                 radius=s["diameter"]/2, depth=center[2]-s["bottom_z"], bottom_z=s["bottom_z"],
                 through=termination == "through",
                 bottom_face_tags=copy.deepcopy(hole["bottom_face_tags"]) if is_pilot else [])
        ops.append(dict(kind="holes", template="hole_making", subtype="HOLE_MILLING",
            name="%s_HOLE_%03d_%02d" % (c["name_prefix"], index, order), face_tags=[s["face_tag"]],
            hole=h, native_expected=copy.deepcopy(h), geometric_segment=copy.deepcopy(s),
            bore_geometry=copy.deepcopy(hole), analysis_bounds=list(box), plan_id=plan_id,
            bore_index=index, segment_index=2 if is_pilot else 1, segment_count=2,
            stage_order=order, stage_role="pilot" if is_pilot else "counterbore",
            machining_area_expected="FACES_CYLINDER_2" if is_pilot else "FACES_CYLINDER_1",
            native_depth_semantics="whole_bore_entry_to_selected_segment_bottom",
            termination=termination, local_top_offset=stock_top-center[2],
            global_stock_top_z=stock_top, global_part_top_z=box[5],
            clearance_z=stock_top+c["clearance"], required_flute_length=stock_top-s["bottom_z"],
            part_body_tag=a["body_tag"], native_acceptance_pending=True, hole_module_version=VERSION,
            pilot_requirement=None if is_pilot else dict(name=ops[0]["name"], face_tag=lower["face_tag"],
                diameter=lower["diameter"], bottom_z=lower["bottom_z"], origin=list(center),
                machining_area="FACES_CYLINDER_2", minimum_clear_radius=inner,
                planned_clear_radius=pilot_radius, radial_overlap=pilot_radius-inner)))
    return ops


def _manual_candidate(h):
    return (isinstance(h, dict) and h.get("kind") in ("through", "blind", "stepped_through", "stepped_blind")
            and isinstance(h.get("segments"), list) and len(h["segments"]) in (1, 2))


def _manual_bore_issues(a):
    """Recheck candidates against one shared body before producing either stage.

    An operation's local segment record has no independent geometry authority.
    In particular, the two single-wall views used by the matcher must not be
    handed to the planner as two unrelated holes.
    """
    candidates = [(i, h) for i, h in enumerate(a["holes"], 1) if _manual_candidate(h)]
    if not candidates:
        return {}
    from xc_nx_regions import Body
    from xc_multiview import REJECT
    from xc_template_match import _shoulders
    from xc_feature_coverage import _axial_problem, _continues_across_shoulders, _through_ends

    errors = REJECT + (AttributeError,)
    try:
        body = Body(a)
    except errors:
        return {i: "AXIAL_BODY_INCOMPLETE" for i, _ in candidates}
    # A damaged record can still claim another hole's wall through its
    # segment list. Keep both claims, without penalizing unrelated holes.
    owners = Counter()
    for h in a["holes"]:
        if not isinstance(h, dict):
            continue
        tags, spans = h.get("face_tags"), h.get("segments")
        claimed = {t for t in tags if type(t) is int} if isinstance(tags, (list, tuple)) else set()
        if isinstance(spans, (list, tuple)):
            claimed.update(s["face_tag"] for s in spans if isinstance(s, dict) and type(s.get("face_tag")) is int)
        owners.update(claimed)
    issues = {}
    for i, h in candidates:
        try:
            segments, walls = h["segments"], h["face_tags"]
            if any(owners[t] != 1 for t in walls):
                issues[i] = "AXIAL_DUPLICATE_MAPPING"
                continue
            if any(_continues_across_shoulders(body, t, selected_walls=walls) for t in walls):
                issues[i] = "AXIAL_SEGMENT_CONFLICT"
                continue
            shoulders = _shoulders(a, h) if len(segments) == 2 else []
            d = dict(segments=len(segments), axial_segments=segments, seed_face_tags=walls,
                     shoulder_face_tags=shoulders, entry_center_mm=h["center"], depth_mm=h["depth"],
                     diameter_mm=min(s["diameter"] for s in segments))
            if "access_axis" in h:
                d["access_axis"] = h["access_axis"]
            item = dict(kind=h["kind"]+"_bore", feature_id="H_%03d" % i, descriptor=d,
                        face_tags=walls+shoulders+h["bottom_face_tags"])
            issue = _axial_problem(body, item, None, [(i, h)])
            # Unlike a legacy dimension preview, manual selection needs real
            # complete circular trims and the measured span of every wall.
            if not issue and any("uv_bounds" not in body.faces[t] or
                                 any("arc_geometry" not in body.edges[e] for e in body.adj[t])
                                 for t in walls):
                issue = "AXIAL_BODY_INCOMPLETE"
            if not issue and h["kind"] in ("blind", "stepped_blind"):
                issue = _through_ends(body, h, d, h["center"][:2], blind=True)
            if issue:
                issues[i] = issue
        except errors:
            issues[i] = "AXIAL_BODY_INCOMPLETE"
    return issues


def plan_holes(analysis, config):
    """Return {'ops': [...], 'unsupported': [...]} without native calls/mutation.

    Accept inner analyze()['analysis'] or the whole successful analyze result.
    Input source is fresh complex_cam.analyze, never fixture labels or filenames.
    Specs follow complex_cam's existing HOLE_###_## / kind='holes' convention.
    """
    c = _config(config)
    if not isinstance(analysis, dict):
        raise ValueError("analysis must be a dict")
    if "analysis" in analysis:
        if analysis.get("ok") is not True:
            raise Unsupported("Input analysis did not succeed")
        analysis = analysis["analysis"]
    a = analysis
    if a.get("units") != "mm" or a.get("geometry_supported") is not True:
        raise Unsupported("Require supported millimetre analysis")
    box = [_number(v, "bounds") for v in a["bounds"]]
    if len(box) != 6 or any(box[i] >= box[i+3] for i in range(3)):
        raise ValueError("Invalid analysis bounds")
    if type(a.get("body_tag")) is not int or a["body_tag"] <= 0:
        raise ValueError("Missing analyzed body tag")
    holes = a.get("holes")
    if not isinstance(holes, list):
        raise ValueError("holes must be a list")
    stock_top = box[5] + c["stock_top"]
    ops, unsupported, seen = [], [], set()
    plan_id = uuid.uuid4().hex
    issues = _manual_bore_issues(a)
    for index, hole in enumerate(holes, 1):
        try:
            if index in issues:
                raise Unsupported(issues[index])
            if c['stock_bottom'] and hole.get('termination')!='blind':
                raise Unsupported('THROUGH_HOLE_WITH_BOTTOM_STOCK_NEEDS_EXPLICIT_BREAKTHROUGH')
            segments = hole["segments"]
            if isinstance(segments, list) and len(segments) == 2:
                pair = _plan_two_step(hole, a, c, index, plan_id, seen)
                ops.extend(pair)
                seen.update(hole["face_tags"])
                continue
            if not isinstance(segments, list) or len(segments) != 1:
                raise Unsupported("ONLY_SINGLE_OR_TWO_STEP_BORES_ENABLED")
            if hole["kind"] not in ("through", "blind") or hole["termination"] != hole["kind"]:
                raise Unsupported("UNKNOWN_OR_STEPPED_TERMINATION")
            through = hole["kind"] == "through"
            if hole.get("through") is not through:
                raise Unsupported("INCONSISTENT_THROUGH_FLAG")
            if not _positive_tags(hole.get("entry_face_tags")):
                raise Unsupported("NO_ADJACENT_ENTRY_FACE")
            if through:
                if not _positive_tags(hole.get("exit_face_tags")) or hole.get("bottom_face_tags"):
                    raise Unsupported("THROUGH_EXIT_TOPOLOGY_UNPROVEN")
            elif (not _positive_tags(hole.get("bottom_face_tags")) or
                  len(hole["bottom_face_tags"]) != 1 or hole.get("exit_face_tags")):
                raise Unsupported("BLIND_FLAT_BOTTOM_TOPOLOGY_UNPROVEN")
            if hole.get("top_down_diameters_nonincreasing") is not True:
                raise Unsupported("REVERSE_STEP_OR_ACCESS_UNPROVEN")
            s = segments[0]
            tag = s["face_tag"]
            if type(tag) is not int or tag <= 0 or hole.get("face_tags") != [tag] or tag in seen:
                raise Unsupported("INVALID_OR_REUSED_CYLINDER_FACE")
            top, bottom = _number(s["top_z"], "segment top"), _number(s["bottom_z"], "segment bottom")
            depth, diameter = _number(s["depth"], "depth"), _number(s["diameter"], "diameter")
            center = [_number(v, "center") for v in hole["center"]]
            if len(center) != 3 or diameter <= 0 or depth <= 0 or not _near(depth, top-bottom):
                raise Unsupported("INVALID_SEGMENT_DIMENSIONS")
            if not all((_near(center[2], top), _near(hole["entry_z"], top),
                        _near(hole["bottom_z"], bottom), _near(hole["depth"], depth))):
                raise Unsupported("SEGMENT_AND_BORE_BOUNDS_DISAGREE")
            if bottom < box[2]-GEOMETRY_TOLERANCE or top > box[5]+GEOMETRY_TOLERANCE:
                raise Unsupported("SEGMENT_OUTSIDE_BODY_Z")
            if not through and bottom <= box[2]+GEOMETRY_TOLERANCE:
                raise Unsupported("BLIND_BOTTOM_HAS_NO_MATERIAL_MARGIN")
            tool = c["tool_diameter"]
            if tool >= diameter-2*c["tolerance"]:
                raise Unsupported("CUTTER_TOO_LARGE_FOR_BORE")
            # Proven single-helix swept disk reaches the centre only if Dtool>=Rhole.
            # Smaller tools need a separately verified radial clearing strategy.
            if tool < diameter/2:
                raise Unsupported("CUTTER_TOO_SMALL_FOR_SINGLE_HELIX_CENTRE_COVERAGE")
            reach = stock_top-bottom
            if reach > c["flute_length"] + GEOMETRY_TOLERANCE:
                raise Unsupported("FLUTE_TOO_SHORT_FROM_GLOBAL_STOCK_TOP")
            h = dict(face_tag=tag, center=center, diameter=diameter, radius=diameter/2,
                     depth=depth, bottom_z=bottom, through=through,
                     bottom_face_tags=copy.deepcopy(hole["bottom_face_tags"]))
            ops.append(dict(kind="holes", template="hole_making", subtype="HOLE_MILLING",
                            name="%s_HOLE_%03d_01" % (c["name_prefix"], index), face_tags=[tag],
                            hole=h, bore_index=index, segment_index=1, segment_count=1,
                            termination=hole["termination"], local_top_offset=stock_top-top,
                            global_stock_top_z=stock_top, global_part_top_z=box[5],
                            clearance_z=stock_top+c["clearance"], required_flute_length=reach,
                            part_body_tag=a["body_tag"], native_acceptance_pending=True,
                            hole_module_version=VERSION))
            seen.add(tag)
        except (KeyError, TypeError, ValueError, Unsupported) as exc:
            unsupported.append(dict(kind="holes", bore_index=index,
                                    code="HOLE_UNSUPPORTED", reason=str(exc)))
    return dict(ops=ops, unsupported=unsupported, module_version=VERSION, plan_id=plan_id,
                scope_complete=not unsupported, native_acceptance_pending=True)


def _spec(spec, config):
    """Validate numeric intent again before any native mutation/readback."""
    c = _config(config)
    h = spec["hole"]
    if spec.get("segment_count") not in (1, 2) or spec.get("termination") not in ("through", "blind"):
        raise Unsupported("Only single/two-stage native through/blind bores are enabled")
    if spec["segment_count"] == 2:
        a = dict(body_tag=spec["part_body_tag"], bounds=spec["analysis_bounds"])
        expected = _plan_two_step(spec["bore_geometry"], a, c, spec["bore_index"], spec["plan_id"], set())
        if spec.get("stage_order") not in (1, 2):
            raise Unsupported("Invalid step order")
        expected = expected[spec["stage_order"]-1]
        if any(spec.get(k) != v for k, v in expected.items()):
            raise Unsupported("Step spec/config differs from independent geometric plan")
    if type(h["through"]) is not bool or h["through"] != (spec["termination"] == "through"):
        raise Unsupported("Spec termination mismatch")
    for label, value in (("depth", h["depth"]), ("diameter", h["diameter"]),
                         ("bottom", h["bottom_z"]), ("stock top", spec["global_stock_top_z"]),
                         ("part top", spec["global_part_top_z"]),
                         ("local offset", spec["local_top_offset"]), ("clearance", spec["clearance_z"])):
        _number(value, label)
    center = [_number(v, "center") for v in h["center"]]
    if len(center) != 3 or h["depth"] <= 0 or h["diameter"] <= 0:
        raise Unsupported("Invalid hole dimensions")
    if not _near(center[2]-h["depth"], h["bottom_z"]):
        raise Unsupported("Hole depth would miss the intended bottom")
    if not _near(spec["global_part_top_z"]+c["stock_top"], spec["global_stock_top_z"]):
        raise Unsupported("Stock config changed since planning")
    if spec["local_top_offset"] < 0 or not _near(spec["local_top_offset"], spec["global_stock_top_z"]-center[2]):
        raise Unsupported("Top offset must be global stock top minus local hole entry")
    if not _near(spec["clearance_z"], spec["global_stock_top_z"]+c["clearance"]):
        raise Unsupported("Clearance config changed since planning")
    upper = spec.get("stage_role") == "counterbore" and spec["segment_count"] == 2
    if not (0 < c["tool_diameter"] < h["diameter"]-2*c["tolerance"]) or (not upper and c["tool_diameter"] < h["diameter"]/2):
        raise Unsupported("Tool diameter outside proven helix range")
    if spec["global_stock_top_z"]-h["bottom_z"] > c["flute_length"]+GEOMETRY_TOLERANCE:
        raise Unsupported("Flute cannot reach from global stock top")
    if spec["face_tags"] != [h["face_tag"]]:
        raise Unsupported("Spec face identity mismatch")
    return c, h


def _plane_record(plane):
    p, n = plane.Origin, plane.Normal
    return dict(origin=[float(p.X), float(p.Y), float(p.Z)],
                normal=[float(n.X), float(n.Y), float(n.Z)])


def _validate_plane(record, z):
    if not all(_near(x, y) for x, y in zip(record["normal"], (0., 0., 1.))) or not _near(record["origin"][2], z):
        raise Unsupported("Clearance plane differs from planned global +Z clearance")


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()


def _path_evidence(op, nx):
    rec = _core._path_record(op)
    if op.GetStatus() not in (nx.CAM.CAMObject.Status.Complete, nx.CAM.CAMObject.Status.Repost,
                             nx.CAM.CAMObject.Status.Approved):
        raise Unsupported("Pilot/stage path has unknown or stale CAM status")
    return rec


def _parents(op, nx):
    return [op.GetParent(v) for v in (nx.CAM.CAMSetup.View.ProgramOrder,
            nx.CAM.CAMSetup.View.MachineMethod, nx.CAM.CAMSetup.View.MachineTool,
            nx.CAM.CAMSetup.View.Geometry)]


def _tool_evidence(op, part, nx, c):
    tool = _parents(op, nx)[2]
    fields = dict(TlDiameterBuilder=c["tool_diameter"], TlFluteLnBuilder=c["flute_length"],
                  TlHeightBuilder=c["tool_length"], TlCor1RadBuilder=0.)
    with _core._builder(part.CAMSetup.CAMGroupCollection.CreateMillToolBuilder(tool)) as b:
        actual = {key: float(getattr(b, key).Value) for key in fields}
    if any(not _near(actual[k], v) for k, v in fields.items()):
        raise Unsupported("Actual tool differs from planned flat-end pilot tool")
    return dict(tag=int(tool.Tag), values=actual)


class _StepRun:
    """In-memory execution evidence; JSON receipts cannot be replayed as pilots."""
    def __init__(self, plan, part, nx, config):
        self.part, self.nx, self.config = part, nx, _config(config)
        if part.PartUnits != nx.BasePart.Units.Millimeters:
            raise Unsupported("Step run requires mm")
        self.specs = copy.deepcopy(plan["ops"])
        if (len(self.specs) != 2 or [s.get("stage_order") for s in self.specs] != [1, 2] or
                any(s.get("segment_count") != 2 or s.get("plan_id") != plan.get("plan_id") for s in self.specs) or
                self.specs[0]["bore_geometry"] != self.specs[1]["bore_geometry"] or
                self.specs[1]["pilot_requirement"]["name"] != self.specs[0]["name"]):
            raise Unsupported("StepRun requires exactly one ordered pilot/counterbore pair from this plan")
        for s in self.specs:
            _spec(s, self.config)
        self.before = {int(o.Tag) for o in part.CAMSetup.CAMOperationCollection}
        self.part_path = str(part.FullPath)
        self.bound, self.records, self.next_stage = {}, {}, 1

    def check(self, spec, op, config, bind=False, fresh_tags=()):
        order = spec.get("stage_order")
        if order not in (1, 2):
            raise Unsupported("Invalid step stage")
        original = self.specs[order-1]
        if (_digest({k: spec.get(k) for k in original}) != _digest(original) or
                _digest(_config(config)) != _digest(self.config) or
                str(self.part.FullPath) != self.part_path or int(op.OwningPart.Tag) != int(self.part.Tag) or
                str(op.Name) != original["name"]):
            raise Unsupported("StepRun plan/config/part/operation identity changed")
        if bind:
            if order != self.next_stage or order in self.bound or int(op.Tag) in self.before or int(op.Tag) not in fresh_tags:
                raise Unsupported("Step must bind once, in order, to this run's fresh operation")
        elif order not in self.bound or int(self.bound[order].Tag) != int(op.Tag):
            raise Unsupported("Operation is not bound to this StepRun")
        if order == 2:
            self._pilot(op)
        if bind:
            self.bound[order] = op

    def _pilot(self, upper_op):
        if 1 not in self.records:
            raise Unsupported("This run has no generated and reread pilot clearance")
        pilot, spec, nx = self.bound[1], self.specs[0], self.nx
        present = [o for o in self.part.CAMSetup.CAMOperationCollection if int(o.Tag) == int(pilot.Tag)]
        if len(present) != 1:
            raise Unsupported("This run's pilot operation no longer exists")
        current = _path_evidence(pilot, nx)
        saved = self.records[1]
        if any(current[k] != saved["path"][k] for k in ("tag", "name", "length_mm", "cutting_length_mm")):
            raise Unsupported("Pilot path metrics changed since generated evidence")
        groups = _parents(pilot, nx)
        group_tags = [int(g.Tag) for g in groups]
        if group_tags != saved["parent_tags"] or group_tags != [int(g.Tag) for g in _parents(upper_op, nx)]:
            raise Unsupported("Pilot and upper must keep the same program/tool/workpiece/method")
        members = [int(o.Tag) for o in groups[0].GetMembers()]
        if members.count(int(pilot.Tag)) != 1 or members.count(int(upper_op.Tag)) != 1 or members.index(int(pilot.Tag)) >= members.index(int(upper_op.Tag)):
            raise Unsupported("Native program order must place this pilot before upper")
        if _tool_evidence(pilot, self.part, nx, self.config) != saved["tool"]:
            raise Unsupported("Pilot tool changed after generation")
        body = next(b for b in self.part.Bodies if int(b.Tag) == spec["part_body_tag"])
        face = next(f for f in body.GetFaces() if int(f.Tag) == spec["hole"]["face_tag"])
        with _core._builder(self.part.CAMSetup.CAMOperationCollection.CreateBuilder(pilot)) as b:
            readback(b, face, spec, self.config, nx, None, run=self)


def begin_step_run(plan, part, nx, config):
    """One two-stage pair per context, created BEFORE either new operation.

    Parent owns Undo and must generate+record stage 1 before configuring stage 2.
    No native mutation here. Do not reuse a run after rollback or model edits.
    """
    return _StepRun(plan, part, nx, config)


def _require_run(run, spec, op, config, **kwargs):
    if spec["segment_count"] == 2:
        if not isinstance(run, _StepRun):
            raise Unsupported("Two-stage holes require a fresh in-memory StepRun, not a receipt")
        run.check(spec, op, config, **kwargs)


def record_generated(op, spec, face, part, nx, config, run):
    """Reread real path, tool and geometry; unlock next stage only on success."""
    if not isinstance(run, _StepRun) or run.part is not part or run.nx is not nx:
        raise Unsupported("StepRun part/NX context mismatch")
    run.check(spec, op, config)
    if spec["stage_order"] != run.next_stage:
        raise Unsupported("Generation evidence must be recorded exactly once, in order")
    path = _path_evidence(op, nx)
    tool = _tool_evidence(op, part, nx, _config(config))
    with _core._builder(part.CAMSetup.CAMOperationCollection.CreateBuilder(op)) as b:
        actual = readback(b, face, spec, config, nx, None, run=run)
    evidence = dict(plan_id=spec["plan_id"], part_tag=int(part.Tag), part_path=str(part.FullPath),
                    body_tag=spec["part_body_tag"], face_tag=int(face.Tag), path=path, tool=tool,
                    parent_tags=[int(g.Tag) for g in _parents(op, nx)], parameters=actual,
                    clearance_radius_mm=spec["hole"]["diameter"]/2,
                    clearance_bottom_z=spec["hole"]["bottom_z"],
                    evidence_scope="native path + analytic helix coverage; CLSF/gouge pending")
    run.records[spec["stage_order"]] = copy.deepcopy(evidence)
    run.next_stage += 1
    return evidence


def configure(builder, spec, face, part, nx, config, clearance_plane, op, fresh_tags, run=None):
    """Configure only a fresh parent-owned operation. No Commit/Generate/Save."""
    c, h = _spec(spec, config)
    edited = builder.GetObject()
    if (int(op.Tag) not in fresh_tags or edited is None or int(edited.Tag) != int(op.Tag)
            or int(op.OwningPart.Tag) != int(part.Tag) or int(edited.OwningPart.Tag) != int(part.Tag)):
        raise Unsupported("Fresh operation ownership required BEFORE FeatureGeometry.InitializeData")
    if part.PartUnits != nx.BasePart.Units.Millimeters:
        raise Unsupported("Hole configuration requires mm")
    if int(face.Tag) != h["face_tag"] or int(face.OwningPart.Tag) != int(part.Tag):
        raise Unsupported("Selected hole face/owner mismatch")
    if int(face.GetBody().Tag) != spec["part_body_tag"]:
        raise Unsupported("Selected face is not on analyzed body")
    _require_run(run, spec, op, config, bind=True, fresh_tags=fresh_tags)
    if spec["segment_count"] == 2:
        _tool_evidence(op, part, nx, c)
    plane_record = _plane_record(clearance_plane)
    _validate_plane(plane_record, spec["clearance_z"])
    # Persist numeric intent before a builder can consume a transient plane.
    spec["hole_clearance_intent"] = plane_record
    local = dict(c, stock_top=spec["local_top_offset"])
    # Reuse the native-proven modern recognition chain. This writer does NOT
    # impose Through; only the old core readback imposed that incorrect limit.
    _core._configure_hole(builder, spec, face, part, nx, local, clearance_plane, op, fresh_tags)
    return dict(module_version=VERSION, local_top_offset_mm=spec["local_top_offset"],
                expected_depth_limit=spec["termination"], expected_bottom_z=h["bottom_z"],
                requires_committed_area_selection=spec["segment_count"] == 2,
                committed=False, native_acceptance_pending=True)


def select_machining_area(builder, spec, face, part, nx, config, op, fresh_tags, run):
    """Second builder AFTER initial commit. Parent commits/destroys afterwards.

    Uses the probe-proven FeatureGeometry.SetMachiningArea sequence. Never sets
    Depth, Diameter, DepthLimit or CS, and never initializes reopened geometry.
    """
    _spec(spec, config)
    if spec["segment_count"] != 2 or int(op.Tag) not in fresh_tags or int(builder.GetObject().Tag) != int(op.Tag):
        raise Unsupported("Area selection requires this run's new stepped operation")
    if (int(op.OwningPart.Tag) != int(part.Tag) or int(face.OwningPart.Tag) != int(part.Tag) or
            int(face.Tag) != spec["hole"]["face_tag"] or int(face.GetBody().Tag) != spec["part_body_tag"]):
        raise Unsupported("Area selection part/face/body mismatch")
    _require_run(run, spec, op, config)
    fg = builder.GetFeatureGeometry()
    sets = [s for s in fg.GeometryList.GetContents() if s]
    items = [s for s in builder.Geometry.HoleBossGeom.HoleList.GetContents() if s]
    if len(sets) != 1 or len(items) != 1:
        raise Unsupported("Area selection requires one committed feature")
    modern, feature = sets[0].GetFeature(), items[0].GetMachiningFeature()
    areas = [str(f.GetMachiningArea(face)) for f in (modern, feature)]
    if areas != [spec["machining_area_expected"]]*2 or int(face.Tag) not in [int(f.Tag) for f in feature.GetFaces()]:
        raise Unsupported("Actual selected face does not map to the planned step area: " + str(areas))
    fg.SetMachiningArea(areas[0])
    return dict(requested_area=areas[0], selected_face_tag=int(face.Tag), committed=False)


def readback(builder, face, spec, config, nx, clearance_plane, run=None):
    """Read-only committed/post-generation validation; never InitializeData."""
    c, h = _spec(spec, config)
    _require_run(run, spec, builder.GetObject(), config)
    cam = nx.CAM
    if int(face.Tag) != h["face_tag"]:
        raise Unsupported("Readback face differs from planned face")
    fg = builder.GetFeatureGeometry()
    sets = [s for s in fg.GeometryList.GetContents() if s]
    items = [s for s in builder.Geometry.HoleBossGeom.HoleList.GetContents() if s]
    diag = dict(module_version=VERSION, expected=copy.deepcopy(h),
                modern_count=len(sets), legacy_count=len(items), use_model_depth=bool(fg.UseModelDepth))
    def require(test, message):
        if not test:
            raise NativeHoleError(message, diag)
    require(len(sets) == 1 and len(items) == 1, "Unexpected native feature count")
    modern = sets[0].GetFeature()
    area = modern.GetMachiningArea(face)
    hs = items[0]
    feature = hs.GetMachiningFeature()
    tags = sorted(int(f.Tag) for f in feature.GetFaces())
    cs = _core._cs_record(feature.CoordinateSystem)
    diag.update(machining_area=area, native_face_tags=tags, feature_coordinate_system=cs,
                feature_tag=int(feature.Tag), modern_feature_tag=int(modern.Tag),
                diameter_mm=float(hs.Diameter), depth_mm=float(hs.Depth),
                depth_limit=str(hs.DepthLimit), expected_depth_limit=spec["termination"],
                is_through=hs.DepthLimit == cam.HoleBossSet.DepthLimitTypes.Through,
                is_blind=hs.DepthLimit == cam.HoleBossSet.DepthLimitTypes.Blind)
    require(bool(area) and int(face.Tag) in tags, "Native feature does not contain selected cylinder")
    if spec["segment_count"] == 2:
        active, mapped = str(fg.GetMachiningArea()), str(feature.GetMachiningArea(face))
        diag.update(active_machining_area=active, machining_feature_area=mapped,
                    geometric_segment=copy.deepcopy(spec["geometric_segment"]),
                    native_depth_semantics=spec["native_depth_semantics"],
                    selected_face_tag=int(face.Tag), stage_order=spec["stage_order"],
                    pilot_requirement=copy.deepcopy(spec["pilot_requirement"]))
        require(active == mapped == str(area) == spec["machining_area_expected"], "Actual step area/selected face mismatch")
        attrs = {key: modern.GetAttribute(key) for key in ("DEPTH", "DIAMETER_1", "IS_THROUGH")}
        diag["in_process_attributes"] = dict(depth=float(attrs["DEPTH"].GetDoubleValue()),
            diameter=float(attrs["DIAMETER_1"].GetDoubleValue()), through=bool(attrs["IS_THROUGH"].GetBoolValue()),
            overridden={k: bool(v.IsOverridden) for k, v in attrs.items()})
        ar = diag["in_process_attributes"]
        require(not any(ar["overridden"].values()) and _near(ar["depth"], h["depth"]) and
                _near(ar["diameter"], h["diameter"]) and ar["through"] == h["through"],
                "In-process dimensions/termination differ or are overridden")
        if spec["stage_role"] == "counterbore":
            diag["shoulder_face_tags"] = [int(f.Tag) for f in feature.GetFaces()
                                         if str(feature.GetMachiningArea(f)) == "FACES_BOTTOM_1"]
            require(bool(diag["shoulder_face_tags"]), "Upper blind termination has no shoulder area")
    # Blind recognizer includes the flat cap. Multiple feature faces are valid.
    if not h["through"]:
        require(set(h["bottom_face_tags"]).issubset(tags), "Blind bottom face not associated")
    require(_near(hs.Diameter, h["diameter"]) and _near(hs.Depth, h["depth"]),
            "Native diameter/depth differs from expected entry-to-bottom intent")
    expected_limit = cam.HoleBossSet.DepthLimitTypes.Through if h["through"] else cam.HoleBossSet.DepthLimitTypes.Blind
    require(hs.DepthLimit == expected_limit, "Native depth limit mismatch; parent recognition diagnostic required")
    require(all(_near(x, y) for x, y in zip(cs["origin"], h["center"])), "Feature CS origin differs from expected native entry")
    require(all(_near(x, y, 1.e-7) for x, y in zip(cs["matrix"][6:9], (0., 0., 1.))), "Feature axis is not +Z")
    diag["effective_bottom_z"] = cs["origin"][2]-float(hs.Depth)
    require(_near(diag["effective_bottom_z"], h["bottom_z"]), "Native hole would cut past/miss bottom")
    diag["modes"] = dict(cut_pattern=str(builder.CutPattern), motion_output=str(builder.MotionOutput),
                          depth_per_revolution=str(builder.DepthPerRevolution), blank_diameter=str(builder.BlankDiameter))
    # Retain the existing narrowly documented NX2412 BlankDiameter=2 normalization,
    # never normalize Through/Blind. This does not replace path/CLSF validation.
    diag["accepted_normalized_flags"] = _core._hole_mode_readback(builder, cam)
    for key, expected in (("AxialDistance", c["depth_per_cut"]), ("StartDiameter", 0.0)):
        value = getattr(builder, key)
        require(value.Intent == cam.ParamValueIntent.PartUnits and _near(value.Value, expected), "Hole motion value/unit mismatch: " + key)
    top, bottom = builder.CuttingParameters.TopOffset, builder.CuttingParameters.BottomStock
    diag.update(top_offset_mm=float(top.Distance), bottom_stock_mm=float(bottom.Value),
                start_diameter_mm=float(builder.StartDiameter.Value), axial_step_mm=float(builder.AxialDistance.Value))
    require(top.OffsetType == cam.VerticalPosition.OffsetTypes.Distance and
            _near(top.Distance, spec["local_top_offset"]), "Top offset did not preserve global-stock clearance")
    require(_near(bottom.Value, 0.0) and not bool(bottom.InheritanceStatus), "BottomStock must be explicit zero")
    nc = builder.NonCuttingBuilder
    require(nc.TransferClearance.ClearanceType == cam.NcmClearanceBuilder.ClearanceTypes.Plane, "Clearance must use a plane")
    plane = _plane_record(nc.TransferClearance.PlaneXform)
    _validate_plane(plane, spec["clearance_z"])
    # Use numeric planned intent: original transient clearance_plane may have
    # been consumed by Commit. Reading it again is unnecessary and unsafe.
    require(nc.InitialType == cam.NcmHoleMachining.InitialTypes.Clearance and
            nc.FinalType == cam.NcmHoleMachining.FinalTypes.Clearance and
            nc.TransferBetweenRegions.Type == cam.NcmTransfer.TransferTypes.Clearance,
            "Noncutting moves must use global clearance")
    require(bool(builder.CollisionCheck) and bool(nc.CollisionCheck), "Native collision checks disabled")
    require(bool(builder.CleanupPasses), "Cleanup passes disabled")
    diag.update(clearance=plane, depth_source="model_verified" if fg.UseModelDepth else "explicit_verified",
                native_parameters_verified=True, native_path_verified=False,
                gouge_verified=False, clsf_verified=False, production_accepted=False)
    return diag
