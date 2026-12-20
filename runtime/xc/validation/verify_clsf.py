"""Offline, bounded NX CLSF reader and analytic bore-envelope checks (no NX imports).

CLI examples (CLSF_STANDARD often omits UNITS, so assert export units explicitly):
  python -B validation/verify_clsf.py example.clsf --units mm
  python -B validation/verify_clsf.py new.clsf --units mm --contract tests/fixture_contract.json \
      --fixture stepped_pocket --bind HOLE_A=2 --bind HOLE_B=3
  Add --encoding gb18030 for legacy Chinese exports, --output report.json to save.
  Add --presence --stock 0.2 with a fixture contract for analytic path-presence witnesses.
API: parse_clsf(text, units=None); verify_text(text, fixture=..., operation_map={name: index});
     verify_file(path, encoding="utf-8-sig", units="mm", ...).
Feature indexes refer to fixture['expectedfeatures']; no name/nearest-hole inference.
Floor API: analytic_floor_faces(fixture); verify_floor_faces(report, fixture,
    {operation: {"face_id": "feature_1_floor", "native_face_tag": 123}}).
verify_file(..., fixture=fixture, floor_map=...) attaches this check. CLI --floor-map
reads an explicit JSON operation/face mapping. The known target face is outer minus
holes and islands; no bbox-only contact/containment or full area-coverage claim.

Dialect evidence: NX2412 MACH/resource/tool_path/clsf.def, templates msys/circle,
and clsf.tcl MOM_circular_move/FEDRAT_output; local block_d12_verified.clsf.
MSYS lists origin and X/Y basis columns. NX CIRCLE +Z denotes clockwise in the
observed standard export. Fixed +/-Z constant-radius circles and uniform-pitch
helices are supported. The CIRCLE center Z is the endpoint Z (UF_PATH_helical_motion_s).
Integer TIMES n means n-1 full turns plus the directed final partial turn, or n
full turns for coincident XY endpoints. This NX export convention is validated
against native lengths for the supplied rough, floor and hole exports. Fractional
TIMES, tilted/variable-radius arcs and unknown motion dialects remain unresolved.
Four extra CIRCLE fields are retained as fit/tool metadata, not ignored text.

Feed means programmed feed motion, NOT proven material engagement. PAINT colours
do not determine cutting. Feed, axis, tool and MSYS reset at operation boundaries;
unknown statements break motion context. The first GOTO has no incoming segment.
Lengths exclude that unobservable incoming motion and inter-operation travel.
All bbox fields are tool-CENTRE statistics, never a collision certificate.
Bore checks cover continuous supported line/arc disk envelopes and tip depth only;
they do not certify material removal, fixtures, shank/holder or machine collision.
feature_path_presence() additionally proves nonzero supported horizontal feed-path
intervals INSIDE analytic pocket/slot/step/bore/channel removal sections. It is
positive presence evidence, not full coverage, gouge detection or absence proof.
Other analytic features (e.g. bosses) have no containment/safety rule here.
Only flat cylindrical tools with fixed absolute +Z axes qualify for bore checks.
Bound channel features accept a TLDATA/MILL ball tool and linear fixed +Z feed
paths. Their conservative sphere bounds cover the exported segments, not surface
finish accuracy: CL is interpreted as ball tip, sphere center = tip + radius Z.
Exit: 0 complete parsed scope / all requested rules passed; 1 incomplete or failed;
2 invalid input/contract. No output file is written unless --output is supplied.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

VERSION = "0.4.1"
TAU = 2 * math.pi
MODES = ("feed", "rapid", "unknown")
METADATA = {"PAINT", "LOAD", "SPINDL", "COOLNT", "PPRINT", "PARTNO", "TOOL NAME"}


def _numbers(tokens):
    values = []
    for token in tokens:
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EeDd][+-]?\d+)?", token):
            raise ValueError("invalid numeric token: " + token)
        value = float(token.replace("D", "E").replace("d", "e"))
        if not math.isfinite(value):
            raise ValueError("nonfinite number")
        values.append(value)
    return values


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def _plus_z(axis):
    return axis is not None and math.dist(axis, [0, 0, 1]) <= 1e-6


def _bbox(points):
    points = [p for p in points if p is not None]
    return ([min(p[i] for p in points) for i in range(3)] +
            [max(p[i] for p in points) for i in range(3)]) if points else None


def _on_arc(angle, start, sweep):
    if abs(sweep) >= TAU - 1e-10:
        return True
    delta = ((angle-start) if sweep > 0 else (start-angle)) % TAU
    return delta <= abs(sweep) + 1e-10 or abs(delta-TAU) <= 1e-10


def _arc_at(arc, t):
    c, r, a, sweep = (arc[k] for k in ("center", "radius", "start_angle", "sweep"))
    z0, z1 = arc.get("z_start", c[2]), arc.get("z_end", c[2])
    return [c[0]+r*math.cos(a+sweep*t), c[1]+r*math.sin(a+sweep*t), z0+(z1-z0)*t]


def _arc_points(arc):
    a, sweep = arc["start_angle"], arc["sweep"]
    parameters = [0., 1.]
    for angle in (0, math.pi/2, math.pi, 3*math.pi/2):
        if _on_arc(angle, a, sweep):
            delta = ((angle-a) if sweep > 0 else (a-angle)) % TAU
            parameters.append(min(1., delta/abs(sweep)))
    # One occurrence of each XY extremum suffices; axial Z is monotonic.
    return [_arc_at(arc, t) for t in parameters]


def _logical_lines(text):
    pending, first = "", 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("$$"):
            continue
        line = line.split("$$", 1)[0].rstrip()
        if not pending:
            first = number
        if line.endswith("$"):
            pending += line[:-1].strip()
        else:
            yield first, pending + line, False
            pending = ""
    if pending:
        yield first, pending, True


def _stats(motions):
    result = {}
    for mode in MODES:
        rows = [m for m in motions if m["mode"] == mode]
        segments = [m for m in rows if m["kind"] != "position"]
        lengths = [m["length_mm"] for m in segments]
        points = [p for m in rows for p in m["extent_points_mm"]]
        layers = defaultdict(lambda: {"segments": 0, "known_length_mm": 0., "unknown_length_segments": 0})
        for m in segments:
            box = m["bbox_mm"]
            key = (box[2], box[5]) if box else (None, None)
            layer = layers[key]
            layer["segments"] += 1
            if m["length_mm"] is None:
                layer["unknown_length_segments"] += 1
            else:
                layer["known_length_mm"] += m["length_mm"]
        result[mode] = {
            "goto_records": sum(m["record_type"] == "GOTO" for m in rows),
            "from_records": sum(m["record_type"] == "FROM" for m in rows), "segments": len(segments),
            "initial_positions": sum(m["kind"] == "position" for m in rows),
            "known_length_mm": sum(x for x in lengths if x is not None),
            "length_mm": sum(lengths) if all(x is not None for x in lengths) else None,
            "length_complete_between_known_positions": all(x is not None for x in lengths),
            "unknown_length_segments": sum(x is None for x in lengths),
            "bbox_mm": _bbox(points),
            "bbox_complete": all(m["geometry_complete"] for m in rows),
            "feeds": [dict(unit=u, value=v) for u, v in sorted({
                (m["feed"]["unit"], m["feed"]["value"]) for m in rows if m["feed"]})],
            "layers": [dict(z_min_mm=k[0], z_max_mm=k[1], **v) for k, v in layers.items()],
        }
    return result


class _Parser:
    def __init__(self, units, tolerance):
        if units not in (None, "mm", "inch"):
            raise ValueError("units must be mm, inch or None")
        if not math.isfinite(tolerance) or tolerance <= 0:
            raise ValueError("tolerance must be finite and positive")
        self.units, self.asserted_units, self.tol = units, units, tolerance
        self.sections, self.diagnostics, self.records = [], [], []
        self.op = None
        self.reset()

    def reset(self):
        self.previous = self.axis = self.previous_axis = self.frame = self.tool = None
        self.feed = self.feed_unit = self.circle = None
        self.mode = "unknown"

    def issue(self, line, code, detail, category="unsupported"):
        item = dict(line=line, code=code, detail=detail, category=category,
                    operation=self.op["name"] if self.op else None)
        self.diagnostics.append(item)
        if self.op:
            self.op["diagnostics"].append(item)

    @property
    def scale(self):
        return {"mm": 1., "inch": 25.4}.get(self.units)

    def transform(self, p, vector=False):
        if self.frame is None or (not vector and self.scale is None):
            return None
        basis = self.frame["basis"]
        result = [sum(basis[j][i]*p[j] for j in range(3)) * (1 if vector else self.scale)
                  + (0 if vector else self.frame["origin"][i]*self.scale) for i in range(3)]
        if not all(math.isfinite(x) for x in result):
            raise ValueError("coordinate transformation overflow")
        return result

    def close(self, line, explicit):
        if self.circle:
            self.issue(self.circle["line"], "orphan_circle", "CIRCLE has no following GOTO", "malformed")
        if self.op:
            self.op["ended"] = explicit
            if not explicit:
                self.issue(line, "missing_end_of_path", "Operation lacks END-OF-PATH", "malformed")
        self.op = None
        self.reset()

    def motion(self, line, values, from_record=False):
        if len(values) not in (3, 6):
            raise ValueError("GOTO/FROM requires 3 or 6 numbers")
        if len(values) == 6:
            if abs(math.sqrt(_dot(values[3:], values[3:])) - 1) > 1e-6:
                raise ValueError("tool axis must be a unit vector")
            self.axis = values[3:]
        end = self.transform(values[:3])
        axis = self.transform(self.axis, vector=True) if self.axis is not None else None
        start = None if from_record else self.previous
        m = dict(line=line, mode=self.mode if not from_record else "unknown",
                 record_type="FROM" if from_record else "GOTO",
                 feed=dict(self.feed) if self.feed and self.mode == "feed" else None,
                 start_mm=start, end_mm=end, source_xyz=values[:3],
                 tool=dict(self.tool) if self.tool else None, axis_abs=axis,
                 fixed_plus_z=_plus_z(axis) and (start is None or _plus_z(self.previous_axis)),
                 kind="position" if start is None else "line", length_mm=None,
                 arc=None, geometry_complete=end is not None, extent_points_mm=[])
        if end is None:
            self.issue(line, "missing_coordinate_context", "UNITS assertion/record and valid MSYS are required")
        if axis is None:
            self.issue(line, "missing_tool_axis", "No explicit or inherited tool axis in this operation")
        elif not m["fixed_plus_z"]:
            self.issue(line, "non_fixed_plus_z", "Tool axis not fixed absolute +Z")
        if m["mode"] == "unknown" and not from_record:
            self.issue(line, "missing_feed_context", "No supported FEDRAT or RAPID context")
        if start is not None and end is not None:
            m["length_mm"] = math.dist(start, end)
            if not math.isfinite(m["length_mm"]):
                raise ValueError("motion length overflow")
        m["extent_points_mm"] = [p for p in (start, end) if p is not None]
        if self.circle:
            m["kind"] = "unsupported_arc"
            m["length_mm"] = None
            m["geometry_complete"] = False
            m["circle_record"] = self.circle
            try:
                self.arc_motion(m)
            except ValueError as exc:
                self.issue(line, "unsupported_circle_motion", str(exc))
            self.circle = None
        m["bbox_mm"] = _bbox(m["extent_points_mm"])
        self.op["motions"].append(m)
        self.previous, self.previous_axis = end, axis

    def arc_motion(self, m):
        record = self.circle
        v = record["values"]
        times = record["times"]
        if times is not None and (times != int(times) or not 1 <= times <= 10000):
            raise ValueError("Only integer TIMES in [1,10000] has a resolved NX export convention")
        a, b = m["start_mm"], m["end_mm"]
        c, normal = self.transform(v[:3]), self.transform(v[3:6], vector=True)
        if a is None or b is None or c is None:
            raise ValueError("CIRCLE requires known start, endpoint, units and MSYS")
        if abs(abs(normal[2])-1) > 1e-6 or math.hypot(*normal[:2]) > 1e-6:
            raise ValueError("Only fixed +/-Z circle/helix axes supported")
        r = v[6]*self.scale
        if abs(b[2]-c[2]) > self.tol:
            raise ValueError("CIRCLE center must be at endpoint Z for the supported NX helix dialect")
        if max(abs(math.dist(a[:2], c[:2])-r), abs(math.dist(b[:2], c[:2])-r)) > self.tol:
            raise ValueError("CIRCLE start/end radius mismatch")
        if len(v) == 11 and m["tool"] and abs(v[9]*self.scale-m["tool"]["diameter_mm"]) > self.tol:
            raise ValueError("CIRCLE tool diameter disagrees with CUTTER/TLDATA")
        first, last = math.atan2(a[1]-c[1], a[0]-c[0]), math.atan2(b[1]-c[1], b[0]-c[0])
        sign = -1 if normal[2] > 0 else 1  # NX standard export, not generic APT convention.
        sweep = ((last-first)*sign) % TAU
        if sweep < 1e-10 or math.dist(a[:2], b[:2]) < 1e-9:
            sweep = TAU
        sweep += ((times or 1)-1)*TAU
        arc = dict(center=c, radius=r, start_angle=first, sweep=sign*sweep,
                   z_start=a[2], z_end=b[2], turns=sweep/TAU, times_declared=times,
                   interpolation="constant radius and uniform axial change per angle")
        length = math.hypot(r*sweep, b[2]-a[2])
        if not math.isfinite(length):
            raise ValueError("arc length overflow")
        m.update(kind="helix" if abs(b[2]-a[2]) > 1e-8 else "arc", arc=arc,
                 length_mm=length, geometry_complete=True)
        # Include rounded exported endpoints as well as ideal circular extrema.
        m["extent_points_mm"] += _arc_points(arc)

    def parse(self, text):
        for line, raw, dangling in _logical_lines(text):
            key, sep, body = raw.partition("/")
            key = key.strip().upper()
            tokens = [t.strip() for t in body.split(",")] if sep else []
            record = dict(line=line, statement=key, text=raw, status="parsed")
            self.records.append(record)
            try:
                if dangling:
                    raise ValueError("unterminated continuation")
                if key == "TOOL PATH":
                    if self.op:
                        self.close(line, False)
                    if not tokens or not tokens[0]:
                        raise ValueError("missing operation name")
                    self.reset()
                    self.op = dict(name=tokens[0], index=len(self.sections), line=line,
                                   motions=[], diagnostics=[], tools=[], msys=[], circle_records=0, ended=False)
                    self.sections.append(self.op)
                elif key == "END-OF-PATH" and not sep:
                    if self.op is None:
                        raise ValueError("END-OF-PATH outside operation")
                    self.close(line, True)
                elif key == "UNITS":
                    u = {"MM": "mm", "MILLIMETER": "mm", "MILLIMETERS": "mm", "INCH": "inch", "INCHES": "inch"}.get(body.strip().upper())
                    if u is None or (self.asserted_units and self.asserted_units != u):
                        raise ValueError("unsupported UNITS or conflicts with asserted units")
                    if self.op and self.op["motions"] and self.units != u:
                        raise ValueError("mid-operation units change unsupported")
                    self.units = u
                elif key in METADATA:
                    record["status"] = "metadata_only"
                    if key == "LOAD" and self.op and self.op["motions"]:
                        self.issue(line, "mid_operation_load", "LOAD after motion invalidates tool and connecting-path context")
                        self.tool = self.previous = self.previous_axis = self.axis = None
                elif self.op is None:
                    raise ValueError("statement outside TOOL PATH scope")
                elif key == "MSYS":
                    v = _numbers(tokens)
                    if len(v) != 9:
                        raise ValueError("MSYS requires 9 numbers")
                    x, y = v[3:6], v[6:9]
                    if max(abs(_dot(x,x)-1), abs(_dot(y,y)-1), abs(_dot(x,y))) > 1e-6:
                        raise ValueError("MSYS basis is not orthonormal")
                    frame = dict(origin=v[:3], basis=[x, y, _cross(x,y)])
                    if self.frame and self.frame != frame and self.op["motions"]:
                        self.issue(line, "msys_change", "No implicit connecting motion across MSYS change")
                        self.previous = self.previous_axis = None
                    self.frame = frame
                    self.op["msys"].append(dict(line=line, units=self.units, **frame))
                elif key in ("CUTTER", "TLDATA"):
                    if self.op["motions"]:
                        self.issue(line, "mid_operation_tool", "Tool description after motion: incoming tool-change path is unknown")
                        self.previous = self.previous_axis = self.axis = None
                    if key == "TLDATA":
                        if not tokens or tokens[0].upper() != "MILL":
                            raise ValueError("Only TLDATA/MILL supported")
                        v = _numbers(tokens[1:])
                        if len(v) != 5:
                            raise ValueError("TLDATA/MILL requires five tool values")
                        flat = v[1] == 0 and v[3:] == [0, 0]
                        height = v[2]
                    else:
                        v = _numbers(tokens)
                        if len(v) not in (1, 7):
                            raise ValueError("CUTTER supports diameter-only or seven-value APT form")
                        flat = len(v) == 7 and all(x == 0 for x in v[1:6])
                        height = v[6] if len(v) == 7 else None
                    if v[0] <= 0 or any(x < 0 for x in v) or (height is not None and height <= 0):
                        raise ValueError("Invalid cutter dimensions")
                    if self.scale is None:
                        raise ValueError("Tool dimensions require explicit coordinate units")
                    if not all(math.isfinite(x*self.scale) for x in v):
                        raise ValueError("tool dimension overflow")
                    self.tool = dict(diameter_mm=v[0]*self.scale, flat_cylinder=flat,
                                     ball_sphere=key == "TLDATA" and v[1] == v[0]/2 and v[3:] == [0,0],
                                     corner_radius_mm=v[1]*self.scale if key == "TLDATA" else None,
                                     length_mm=height*self.scale if height is not None else None,
                                     source=key, line=line, values=v)
                    self.op["tools"].append(self.tool)
                elif key == "RAPID" and not sep:
                    self.mode = "rapid"
                elif key == "FEDRAT":
                    if len(tokens) == 2:
                        unit = tokens[0].upper()
                        value = _numbers(tokens[1:])[0]
                    elif len(tokens) == 1:
                        unit = self.feed_unit
                        value = _numbers(tokens)[0]
                    else:
                        raise ValueError("Unsupported FEDRAT form")
                    if unit not in ("MMPM", "IPM", "MMPR", "IPR") or value <= 0:
                        raise ValueError("FEDRAT needs positive value and explicit/inherited feed units")
                    self.feed_unit = unit
                    self.feed = dict(unit=unit, value=value,
                                     mm_per_minute=value*(25.4 if unit == "IPM" else 1) if unit in ("IPM","MMPM") else None)
                    self.mode = "feed"
                elif key == "CIRCLE":
                    if self.circle:
                        raise ValueError("CIRCLE replaced before GOTO")
                    upper = [t.upper() for t in tokens]
                    times = None
                    if "TIMES" in upper:
                        pos = upper.index("TIMES")
                        if pos != len(tokens)-2:
                            raise ValueError("TIMES must be final value pair")
                        times = _numbers(tokens[pos+1:])[0]
                        if times <= 0:
                            raise ValueError("TIMES must be positive")
                        tokens = tokens[:pos]
                    v = _numbers(tokens)
                    if len(v) not in (7, 11) or v[6] <= 0 or abs(_dot(v[3:6],v[3:6])-1) > 1e-6:
                        raise ValueError("CIRCLE requires 7 or 11 values, positive radius and unit axis")
                    self.circle = dict(line=line, values=v, times=times)
                    self.op["circle_records"] += 1
                elif key in ("GOTO", "FROM"):
                    self.motion(line, _numbers(tokens), from_record=key == "FROM")
                else:
                    record["status"] = "unknown"
                    self.issue(line, "unknown_statement", raw, "unknown")
                    self.reset()
            except ValueError as exc:
                record["status"] = "malformed"
                self.issue(line, "malformed_statement", str(exc), "malformed")
                self.reset()
        if self.op:
            self.close(len(text.splitlines()), False)
        if not self.sections:
            self.issue(0, "no_operations", "No TOOL PATH operations", "malformed")
        for op in self.sections:
            if not op["motions"]:
                self.issue(op["line"], "empty_operation", op["name"], "malformed")
            op["stats"] = _stats(op["motions"])
            op["parse_complete"] = not op["diagnostics"] and bool(op["motions"])
        groups = defaultdict(list)
        for op in self.sections:
            groups[op["name"]].append(op)
        by_name = {name: dict(section_indexes=[o["index"] for o in ops],
                              stats=_stats([m for o in ops for m in o["motions"]]))
                   for name, ops in groups.items()}
        counts = Counter(r["status"] for r in self.records)
        moves = [m for op in self.sections for m in op["motions"]]
        return dict(schema_version="1.0", parser_version=VERSION, parse_complete=not self.diagnostics,
                    coordinate_units_asserted=self.asserted_units,
                    numeric_tolerance_mm=self.tol,
                    coordinate_frame="absolute XYZ mm from MSYS origin/basis; source positions retained",
                    circle_convention="NX standard: +Z normal is CW; +/-Z constant-radius uniform-pitch helices; integer TIMES n = n-1 full turns plus final directed partial/full turn",
                    motion_classification="feed is programmed feed, not verified material engagement",
                    length_scope="between known positions within sections; initial/inter-section travel unknown",
                    sections=self.sections, operations=by_name, diagnostics=self.diagnostics,
                    coverage=dict(physical_lines=len(text.splitlines()), logical_records=len(self.records),
                                  record_status_counts=dict(counts), statement_counts=dict(Counter(r["statement"] for r in self.records)),
                                  parsed_record_fraction=counts["parsed"]/len(self.records) if self.records else 0,
                                  metadata_record_count=counts["metadata_only"],
                                  unsupported_motion_records=sum(not m["geometry_complete"] for m in moves),
                                  interpreted_motion_fraction=sum(m["geometry_complete"] for m in moves)/len(moves) if moves else 0,
                                  unknown_motion_records=sum(m["mode"] == "unknown" for m in moves),
                                  initial_positions_without_incoming_path=sum(m["kind"] == "position" for m in moves),
                                  unknown_or_malformed_records=[r for r in self.records if r["status"] in ("unknown","malformed")]),
                    continuous_collision_checked=False, material_removal_checked=False, production_certified=False)


def parse_clsf(text, *, units=None, tolerance=0.001):
    """Parse text without I/O; all returned objects are JSON-compatible."""
    return _Parser(units, tolerance).parse(text)


def _at(motion, t):
    if motion["kind"] in ("arc", "helix"):
        return _arc_at(motion["arc"], t)
    return [a+(b-a)*t for a,b in zip(motion["start_mm"],motion["end_mm"])]


def _section_region(feature, z):
    """Analytic open removal cross-section; no fixture-wide bbox inference."""
    kind=feature["kind"]
    if kind in ("step", "rectangular_pocket", "open_rectangular_slot"):
        low=feature["top_z"] if kind == "step" else feature["floor_z"]
        high=feature["high_top_z"] if kind == "step" else feature["entry_z"]
        return dict(kind="rectangle", bounds=feature["xy_bounds"]) if low <= z < high else None
    if kind in ("through_cylindrical_bore", "blind_flat_bottom_bore"):
        low,high=feature["z_range"] if kind.startswith("through") else (feature["floor_z"],feature["entry_z"])
        return dict(kind="disk", center=feature["center_xy"],radius=feature["diameter"]/2) if low <= z < high else None
    if kind == "semicylindrical_open_channel":
        if feature["axis"] != [0,1,0]:
            raise ValueError("Presence rule supports channel axis +Y only")
        cx,_,top=feature["axis_point"]
        r=feature["radius"]
        if not top-r <= z < top:
            return None
        half=math.sqrt(max(0.,r*r-(z-top)**2))
        return dict(kind="rectangle",bounds=[cx-half,feature["y_range"][0],cx+half,feature["y_range"][1]])
    return None


def _inside_region(point, region):
    if region["kind"] == "disk":
        return math.dist(point[:2],region["center"]) < region["radius"]-1e-10
    x0,y0,x1,y1=region["bounds"]
    return x0+1e-10 < point[0] < x1-1e-10 and y0+1e-10 < point[1] < y1-1e-10


def _inside_intervals(motion, region):
    """Split at exact line/circle intersections, then classify interval midpoints."""
    boundaries=[0.,1.]
    a,b=motion["start_mm"],motion["end_mm"]
    def add(value):
        if 0 < value < 1:
            boundaries.append(value)
    if motion["kind"] == "line":
        delta=[b[i]-a[i] for i in range(2)]
        if region["kind"] == "rectangle":
            box=region["bounds"]
            for axis in (0,1):
                if abs(delta[axis]) > 1e-15:
                    for value in (box[axis],box[axis+2]):add((value-a[axis])/delta[axis])
        else:
            diff=[a[i]-region["center"][i] for i in range(2)]
            aa=_dot(delta,delta);bb=2*_dot(diff,delta);cc=_dot(diff,diff)-region["radius"]**2
            discriminant=bb*bb-4*aa*cc
            if aa > 1e-20 and discriminant >= 0:
                for sign in (-1,1):add((-bb+sign*math.sqrt(discriminant))/(2*aa))
    else:
        arc=motion["arc"];c=arc["center"];r=arc["radius"]
        def add_angle(theta):
            if _on_arc(theta,arc["start_angle"],arc["sweep"]):
                delta=((theta-arc["start_angle"]) if arc["sweep"] > 0 else (arc["start_angle"]-theta)) % TAU
                while delta < abs(arc["sweep"]):
                    add(delta/abs(arc["sweep"]))
                    delta += TAU
        if region["kind"] == "rectangle":
            box=region["bounds"]
            for axis in (0,1):
                for value in (box[axis],box[axis+2]):
                    ratio=(value-c[axis])/r
                    if -1 <= ratio <= 1:
                        theta=math.acos(ratio) if axis == 0 else math.asin(ratio)
                        add_angle(theta);add_angle(-theta if axis == 0 else math.pi-theta)
        else:
            dx,dy=c[0]-region["center"][0],c[1]-region["center"][1]
            divisor=2*r*math.hypot(dx,dy)
            if divisor > 1e-15:
                ratio=(region["radius"]**2-r*r-dx*dx-dy*dy)/divisor
                if -1 <= ratio <= 1:
                    phase=math.atan2(dy,dx);angle=math.acos(ratio)
                    add_angle(phase+angle);add_angle(phase-angle)
    ordered=sorted(set(boundaries))
    return [(lo,hi) for lo,hi in zip(ordered,ordered[1:])
            if hi-lo > 1e-10 and _inside_region(_at(motion,(lo+hi)/2),region)]


def feature_path_presence(report, fixture, *, stock=0.2, tolerance=0.001):
    """Positive path witnesses in analytic removal volumes, despite other parse gaps.

    Only fixed +Z, known-tool, horizontal feed segments are eligible. Exact line /
    planar-circle clipping produces source-line/parameter intervals and lengths.
    No sampled bbox occupancy, interpolation of unresolved helices or absence claim.
    """
    if not math.isfinite(stock) or stock < 0:
        raise ValueError("stock must be finite and nonnegative")
    supported={"step","rectangular_pocket","open_rectangular_slot","through_cylindrical_bore",
               "blind_flat_bottom_bore","semicylindrical_open_channel"}
    results=[]
    for index,feature in enumerate(fixture["expectedfeatures"]):
        kind=feature["kind"]
        if kind not in supported:
            results.append(dict(feature_index=index,kind=kind,status="no_presence_rule"));continue
        layers={};excluded=Counter()
        for op in report["sections"]:
            for motion in op["motions"]:
                if motion["mode"] != "feed" or motion["kind"] == "position":continue
                if not motion["geometry_complete"] or not motion["fixed_plus_z"] or not motion["tool"]:
                    excluded["unsupported_geometry_axis_or_tool"]+=1;continue
                a,b=motion["start_mm"],motion["end_mm"]
                if a is None or b is None or abs(a[2]-b[2]) > 1e-8:
                    excluded["nonhorizontal_or_unknown_start"]+=1;continue
                if not motion["length_mm"] or motion["length_mm"] <= 1e-9:continue
                region=_section_region(feature,b[2])
                if region is None:continue
                intervals=_inside_intervals(motion,region)
                if not intervals:continue
                # Rounded labels only aggregate the four-decimal CLSF output levels.
                z=round(b[2],6)
                layer=layers.setdefault(z,dict(z_abs_mm=z,length_inside_mm=0.,interval_count=0,witnesses=[]))
                for lo,hi in intervals:
                    length=motion["length_mm"]*(hi-lo)
                    if length <= 1e-8:continue
                    layer["length_inside_mm"]+=length;layer["interval_count"]+=1
                    layer["witnesses"].append(dict(operation=op["name"],line=motion["line"],kind=motion["kind"],
                        parameter_interval=[lo,hi],start_mm=_at(motion,lo),end_mm=_at(motion,hi),
                        midpoint_mm=_at(motion,(lo+hi)/2),length_inside_mm=length))
        ordered=[layers[z] for z in sorted(layers)]
        target=(feature.get("floor_z",feature.get("top_z")))
        # A through exit is not a flat floor: never add floor stock to its Z.
        if kind == "through_cylindrical_bore":target=None
        if kind == "semicylindrical_open_channel":target=None  # Flat tool cannot finish the analytic deepest point.
        target=target+stock if target is not None else None
        results.append(dict(feature_index=index,kind=kind,analytic_feature=feature,
            status="observed_in_supported_segments" if ordered else "not_observed_in_supported_segments",
            layers=ordered,min_observed_z_abs_mm=min(layers) if layers else None,
            max_observed_z_abs_mm=max(layers) if layers else None,
            nominal_flat_floor_plus_stock_mm=target,
            path_observed_at_nominal_floor=any(abs(z-target)<=tolerance for z in layers) if target is not None else None,
            through_exit_z_mm=feature["z_range"][0] if kind == "through_cylindrical_bore" else None,
            horizontal_path_at_through_exit=any(abs(z-feature["z_range"][0])<=tolerance for z in layers) if kind == "through_cylindrical_bore" else None,
            known_horizontal_length_inside_mm=sum(l["length_inside_mm"] for l in ordered),
            excluded_feed_segments=dict(excluded),full_coverage_checked=False,absence_proven=False))
    return dict(scope="positive horizontal feed-centreline intervals inside analytic removal volumes only",
                features=results,stock_mm=stock,parser_complete=report["parse_complete"],
                whole_part_complete=False,continuous_collision_checked=False,material_removal_verified=False)


def _feature_bore(feature):
    kind = feature.get("kind")
    if kind not in ("through_cylindrical_bore", "blind_flat_bottom_bore"):
        return None
    center = feature["center_xy"]
    radius = float(feature["diameter"])/2
    if kind == "through_cylindrical_bore":
        bottom, top = feature["z_range"]
    else:
        bottom, top = feature["floor_z"], feature["entry_z"]
    values = [*center, radius, bottom, top, feature.get("breakthrough_mm", 0.)]
    if len(center) != 2 or not all(isinstance(x, (int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in values):
        raise ValueError("Invalid bore numbers")
    if radius <= 0 or bottom >= top or values[-1] < 0 or not _plus_z(feature.get("axis")):
        raise ValueError("Bore requires positive radius/depth, nonnegative breakthrough and +Z axis")
    if "depth" in feature and abs(feature["depth"]-(top-bottom)) > 1e-6:
        raise ValueError("Bore depth contradicts entry/floor")
    if kind == "blind_flat_bottom_bore" and values[-1] != 0:
        raise ValueError("Blind floor cannot specify breakthrough")
    return dict(kind=kind, center=list(center), radius=radius, bottom=float(bottom), top=float(top),
                breakthrough=float(values[-1]))


def _radial_max(motion, center, top):
    """Exact supported XY trajectory maximum while the tip is below entry plane."""
    a, b = motion["start_mm"], motion["end_mm"]
    if a is None:
        return math.dist(b[:2],center) if b[2] <= top else None
    if min(a[2],b[2]) > top:
        return None
    if motion["kind"] in ("arc", "helix"):
        arc = motion["arc"]
        c, r = arc["center"], arc["radius"]
        lo, hi = 0., 1.
        if max(a[2],b[2]) > top:
            crossing = (top-a[2])/(b[2]-a[2])
            if a[2] > top: lo = crossing
            else: hi = crossing
        first = arc["start_angle"]+lo*arc["sweep"]
        sweep = (hi-lo)*arc["sweep"]
        angles = [first, first+sweep]
        far = math.atan2(c[1]-center[1], c[0]-center[0])
        if _on_arc(far, first, sweep):
            angles.append(far)
        points = [[c[0]+r*math.cos(t),c[1]+r*math.sin(t)] for t in angles]
        points += [p[:2] for p in (a,b) if p[2] <= top]
        return max(math.dist(p,center) for p in points)
    if max(a[2],b[2]) > top:
        t = (top-a[2])/(b[2]-a[2])
        crossing = [a[i]+t*(b[i]-a[i]) for i in range(3)]
        if a[2] > top:
            a = crossing
        else:
            b = crossing
    return max(math.dist(a[:2],center),math.dist(b[:2],center))


def _check_bore(name, ops, feature, tolerance):
    bore = _feature_bore(feature)
    if bore is None:
        return dict(operation=name, status="inconclusive", reason="Feature kind has no implemented analytic rule", feature_kind=feature.get("kind"))
    violations, gaps, witnesses, radii, bottom_feed = [], [], [], [], []
    for op in ops:
        if not op["parse_complete"]:
            gaps.append("Section %s has parsing/semantic gaps" % op["index"])
        for m in op["motions"]:
            tool = m["tool"]
            if not m["geometry_complete"] or not m["fixed_plus_z"] or not tool or not tool["flat_cylinder"]:
                gaps.append("line %s: requires supported path, fixed +Z and flat cylindrical tool" % m["line"])
                continue
            b, a = m["end_mm"], m["start_mm"]
            if b is None:
                gaps.append("line %s: missing coordinates" % m["line"])
                continue
            lowest = min(a[2],b[2]) if a else b[2]
            limit = bore["bottom"] - bore["breakthrough"]
            if lowest < limit-tolerance:
                violations.append(dict(line=m["line"], rule="blind_floor_gouge" if bore["kind"].startswith("blind") else "through_exit_limit",
                                       actual_z_mm=lowest, limit_z_mm=limit))
            radial = _radial_max(m,bore["center"],bore["top"])
            if radial is not None:
                envelope = radial+tool["diameter_mm"]/2
                radii.append(envelope)
                if envelope > bore["radius"]+tolerance:
                    violations.append(dict(line=m["line"], rule="bore_wall_envelope", swept_radius_mm=envelope,
                                           allowed_radius_mm=bore["radius"]))
            if m["mode"] == "unknown":
                gaps.append("line %s: unknown feed context" % m["line"])
            if m["mode"] == "feed" and a is not None and m["length_mm"] is not None and m["length_mm"] > 1e-9:
                bottom_feed.append(lowest)
                if m["kind"] == "arc":
                    arc = m["arc"]
                    offset = math.dist(arc["center"][:2],bore["center"])
                    swept = arc["radius"]+tool["diameter_mm"]/2
                    if offset <= tolerance and abs(swept-bore["radius"]) <= tolerance and abs(b[2]-limit) <= tolerance:
                        witnesses.append(dict(line=m["line"], center_error_mm=offset, swept_radius_mm=swept,
                                              tip_z_mm=b[2], sweep_radians=arc["sweep"]))
    if not bottom_feed or min(bottom_feed) > bore["bottom"]-bore["breakthrough"]+tolerance:
        if gaps:
            gaps.append("Target feed depth cannot be established across unresolved motions")
        else:
            violations.append(dict(rule="blind_floor_not_reached" if bore["kind"].startswith("blind") else "through_exit_not_reached",
                                   expected_tip_z_mm=bore["bottom"]-bore["breakthrough"], observed_feed_min_z_mm=min(bottom_feed) if bottom_feed else None))
    if not witnesses:
        gaps.append("No resolved feed arc at target depth witnesses the specified bore center and swept radius")
    # A known violation is retained even if other segments are unresolved.
    return dict(operation=name, feature_kind=bore["kind"], status="failed" if violations else "inconclusive" if gaps else "passed",
                checks_scope="supported continuous tool-disk radial containment, tip depth, center/radius arc witnesses; not complete bore machining",
                bore=bore, max_checked_swept_radius_mm=max(radii) if radii else None,
                min_checked_feed_z_mm=min(bottom_feed) if bottom_feed else None,
                center_radius_depth_witnesses=witnesses, violations=violations, coverage_gaps=list(dict.fromkeys(gaps)),
                full_surface_coverage_checked=False, incoming_path_checked=False,
                shank_holder_checked=False, collision_free=None)


def _line_window(motion, limits):
    """Exact parametric clipping of a line to coordinate slabs (closed bounds)."""
    lo, hi = 0., 1.
    a, b = motion["start_mm"], motion["end_mm"]
    for axis, low, high in limits:
        delta = b[axis]-a[axis]
        if abs(delta) < 1e-15:
            if not low <= a[axis] <= high:
                return None
        else:
            left, right = sorted(((low-a[axis])/delta, (high-a[axis])/delta))
            lo, hi = max(lo,left), min(hi,right)
    return (lo,hi) if hi-lo > 1e-10 else None


def _check_ball_channel(name, ops, feature, tolerance):
    """Continuous line-swept sphere bound against an analytic +Y cylinder.

    A full sphere is a conservative superset of the lower ball cutting surface.
    A violated sufficient bound is not automatically an actual gouge. The shank
    above the sphere and all excluded approach/retract segments remain unchecked.
    """
    if feature.get("axis") != [0,1,0]:
        return dict(operation=name,status="inconclusive",reason="Channel rule requires axis +Y")
    cx, _, top = feature["axis_point"]
    radius = float(feature["radius"])
    y0, y1 = feature["y_range"]
    if not all(math.isfinite(x) for x in (cx,top,radius,y0,y1)) or radius <= 0 or y1 <= y0:
        raise ValueError("Invalid channel analytic geometry")
    windows = {k: [] for k in ("center_in_channel_span", "sphere_inside_longitudinal_span")}
    excluded, gaps = [], []
    for op in ops:
        if not op["parse_complete"]:
            gaps.append("Section %s has parsing/semantic gaps" % op["index"])
        for m in op["motions"]:
            if m["kind"] == "position" or m["mode"] != "feed":
                excluded.append(dict(line=m["line"],reason="not an observed programmed-feed segment"))
                continue
            if m["length_mm"] is not None and m["length_mm"]<=1e-9:
                excluded.append(dict(line=m["line"],reason="stationary reference point, not a feed-path interval"));continue
            tool = m["tool"]
            if not m["geometry_complete"] or m["kind"] != "line" or not m["fixed_plus_z"] or not tool or not tool.get("ball_sphere"):
                gaps.append("line %s: rule requires linear fixed +Z feed and an explicit TLDATA ball tool" % m["line"])
                continue
            ball = tool["diameter_mm"]/2
            for key in windows:
                margin = ball if key == "sphere_inside_longitudinal_span" else 0.
                interval = (_line_window(m,[(1,y0+margin,y1-margin),(2,-math.inf,top-ball)])
                            if y0+margin < y1-margin else None)
                if interval is None:
                    if margin == 0:
                        excluded.append(dict(line=m["line"],reason="outside longitudinal span or sphere center above opening plane"))
                    continue
                lo,hi = interval
                a,b = _at(m,lo),_at(m,hi)
                p,q = [a[0]-cx,a[2]+ball-top],[b[0]-cx,b[2]+ball-top]
                delta = [q[i]-p[i] for i in range(2)]
                den = _dot(delta,delta)
                closest = max(0.,min(1.,-_dot(p,delta)/den)) if den > 1e-20 else 0.
                near = math.hypot(*(p[i]+delta[i]*closest for i in range(2)))
                norms = [math.hypot(*p),math.hypot(*q)]
                worst = 0 if norms[0] >= norms[1] else 1
                windows[key].append(dict(line=m["line"],t_range=[lo,hi],feed=m["feed"],
                    length_mm=(hi-lo)*m["length_mm"],tip_endpoints_mm=[a,b],ball_radius_mm=ball,
                    min_radial_envelope_mm=near+ball,max_radial_envelope_mm=max(norms)+ball,
                    max_envelope_tip_mm=[a,b][worst]))
    bounds = {}
    for key, rows in windows.items():
        worst = max(rows,key=lambda r:r["max_radial_envelope_mm"]) if rows else None
        maximum = worst["max_radial_envelope_mm"] if worst else None
        minimum = min(r["min_radial_envelope_mm"] for r in rows) if rows else None
        bounds[key] = dict(status="no_supported_intervals" if not rows else
            "within_sufficient_bound_at_tolerance" if maximum <= radius+tolerance else "sufficient_bound_exceeded",
            intervals=rows,interval_count=len(rows),programmed_feed_length_mm=sum(r["length_mm"] for r in rows),
            tip_bbox_mm=_bbox([p for r in rows for p in r["tip_endpoints_mm"]]),
            max_radial_envelope_mm=maximum,min_radial_envelope_mm=minimum,
            radial_clearance_range_mm=[radius-maximum,radius-minimum] if rows else None,worst_witness=worst)
    primary = bounds["center_in_channel_span"]
    return dict(operation=name,feature_kind=feature["kind"],status="passed" if not gaps and
        primary["status"] == "within_sufficient_bound_at_tolerance" else "inconclusive",
        checks_scope="continuous exported linear feed sphere envelope in explicit analytic channel windows",
        model="CL tip + ball radius in +Z locates sphere center; max distance to +Y cylinder axis + ball radius <= channel radius is sufficient containment",
        radius_mm=radius,tolerance_mm=tolerance,windows=bounds,excluded_segments=excluded,coverage_gaps=gaps,
        sufficient_bound_exceedance_is_not_native_gouge=True,
        clsf_tip_reference_assumption="standard NX tip-reference CLSF; no independent per-export reference flag",
        surface_accuracy_certified=False,full_surface_coverage_checked=False,material_removal_checked=False,
        incoming_path_checked=False,shank_holder_checked=False,collision_free=None)


def _sphere_feature(feature):
    center = feature.get("center", feature.get("center_xyz"))
    radius = feature.get("radius")
    if (not isinstance(center,(list,tuple)) or len(center)!=3 or
            not all(isinstance(x,(int,float)) and math.isfinite(x) for x in center) or
            not isinstance(radius,(int,float)) or not math.isfinite(radius) or radius<=0):
        raise ValueError("Hemisphere requires finite center[3] and positive radius")
    if (feature.get("hemisphere","lower") != "lower" or abs(feature.get("opening_z",center[2])-center[2])>1e-8
            or abs(feature.get("minimum_z",center[2]-radius)-(center[2]-radius))>1e-8):
        raise ValueError("Only lower hemisphere opening through the sphere center is supported")
    return list(center),float(radius)


def _check_ball_sphere(name, ops, feature, tolerance):
    """Continuous 3D ball envelope for lines/planar circles, not an XY bbox test."""
    center,radius = _sphere_feature(feature)
    intervals,excluded,gaps = [],[],[]
    for op in ops:
        if not op["parse_complete"]:gaps.append("Section has parsing/semantic gaps")
        for m in op["motions"]:
            if m["kind"]=="position" or m["mode"]!="feed":
                excluded.append(dict(line=m["line"],reason="not an observed programmed-feed segment"));continue
            if m["length_mm"] is not None and m["length_mm"]<=1e-9:
                excluded.append(dict(line=m["line"],reason="stationary reference point, not a feed-path interval"));continue
            tool=m["tool"]
            if not m["geometry_complete"] or not m["fixed_plus_z"] or not tool or not tool.get("ball_sphere") or m["kind"] not in ("line","arc"):
                gaps.append("line %s: sphere rule requires supported line/planar-circle feed and fixed +Z ball tool"%m["line"]);continue
            ball=tool["diameter_mm"]/2
            window=(_line_window(m,[(2,-math.inf,center[2]-ball)]) if m["kind"]=="line" else
                    (0.,1.) if max(m["start_mm"][2],m["end_mm"][2])+ball<=center[2] else None)
            if window is None:
                excluded.append(dict(line=m["line"],reason="sphere center above hemisphere opening plane"));continue
            lo,hi=window
            params=[lo,hi]
            if m["kind"]=="line":
                a,b=_at(m,lo),_at(m,hi)
                diff=[a[i]+(ball if i==2 else 0)-center[i] for i in range(3)]
                delta=[b[i]-a[i] for i in range(3)];den=_dot(delta,delta)
                closest=max(0.,min(1.,-_dot(diff,delta)/den)) if den>1e-20 else 0.
                params.append(lo+(hi-lo)*closest)
            else:
                arc=m["arc"];cx,cy=arc["center"][:2]
                far=math.atan2(cy-center[1],cx-center[0])
                for theta in (far,far+math.pi):
                    if _on_arc(theta,arc["start_angle"],arc["sweep"]):
                        delta=((theta-arc["start_angle"]) if arc["sweep"]>0 else (arc["start_angle"]-theta))%TAU
                        params.append(min(1.,delta/abs(arc["sweep"])))
            points=[_at(m,t) for t in params]
            # Include rounded exported endpoints in addition to the ideal circular path.
            if lo==0:points.append(m["start_mm"])
            if hi==1:points.append(m["end_mm"])
            norms=[math.dist([p[0],p[1],p[2]+ball],center) for p in points]
            axial_error=abs(m["end_mm"][2]-m["start_mm"][2]) if m["kind"]=="arc" else 0.
            intervals.append(dict(line=m["line"],kind=m["kind"],t_range=[lo,hi],feed=m["feed"],
                length_mm=(hi-lo)*m["length_mm"],ball_radius_mm=ball,
                min_radial_envelope_mm=max(0.,min(norms)-axial_error)+ball,
                max_radial_envelope_mm=max(norms)+axial_error+ball,
                max_envelope_tip_mm=points[norms.index(max(norms))],
                extrema_tip_points_mm=points,numeric_axial_bound_mm=axial_error))
    worst=max(intervals,key=lambda x:x["max_radial_envelope_mm"]) if intervals else None
    maximum=worst["max_radial_envelope_mm"] if worst else None
    minimum=min(x["min_radial_envelope_mm"] for x in intervals) if intervals else None
    within=maximum is not None and maximum<=radius+tolerance
    return dict(operation=name,feature_kind=feature["kind"],status="passed" if within and not gaps else "inconclusive",
        checks_scope="continuous line/planar-circle sphere envelope below the sphere-center opening plane",
        center_mm=center,radius_mm=radius,tolerance_mm=tolerance,
        model="norm(CL_tip + [0,0,tool_radius] - cavity_center) + tool_radius <= cavity_radius",
        window_status="no_supported_intervals" if not intervals else "within_sufficient_bound_at_tolerance" if within else "sufficient_bound_exceeded",
        intervals=intervals,interval_count=len(intervals),programmed_feed_length_mm=sum(x["length_mm"] for x in intervals),
        tip_bbox_mm=_bbox([p for x in intervals for p in x["extrema_tip_points_mm"]]),
        min_radial_envelope_mm=minimum,max_radial_envelope_mm=maximum,
        radial_clearance_range_mm=[radius-maximum,radius-minimum] if intervals else None,
        worst_witness=worst,coverage_gaps=gaps,excluded_segments=excluded,
        clsf_tip_reference_assumption="standard NX tip-reference CLSF; no independent per-export reference flag",
        sufficient_bound_exceedance_is_not_native_gouge=True,
        surface_accuracy_certified=False,full_surface_coverage_checked=False,material_removal_checked=False,
        shank_holder_checked=False,incoming_path_checked=False,collision_free=None)


def _merge_intervals(rows):
    result=[]
    for a,b in sorted(rows):
        if b-a<=1e-12:continue
        if result and a<=result[-1][1]+1e-12:result[-1]=(result[-1][0],max(b,result[-1][1]))
        else:result.append((a,b))
    return result


def _subtract_intervals(rows, cuts):
    for c,d in _merge_intervals(cuts):
        result=[]
        for a,b in rows:
            if d<=a or c>=b:result.append((a,b));continue
            if a<c:result.append((a,c))
            if d<b:result.append((d,b))
        rows=result
    return rows


def _validate_region(region):
    if region.get("kind")=="rectangle":
        b=region.get("bounds",[])
        if len(b)!=4 or not all(math.isfinite(x) for x in b) or b[2]<=b[0] or b[3]<=b[1]:
            raise ValueError("Invalid analytic rectangle")
    elif region.get("kind")=="disk":
        c=region.get("center",[]);r=region.get("radius",0)
        if len(c)!=2 or not all(math.isfinite(x) for x in c) or not math.isfinite(r) or r<=0:
            raise ValueError("Invalid analytic disk")
    else:raise ValueError("Floor region supports rectangle/disk primitives, not bbox substitution")


def _region_bbox(region):
    if region["kind"]=="rectangle":return list(region["bounds"])
    x,y=region["center"];r=region["radius"]
    return [x-r,y-r,x+r,y+r]


def _offset_intervals(m, region, distance):
    """Exact disk dilation / erosion of rectangle or disk along an XY line/circle."""
    if region["kind"]=="disk":
        radius=region["radius"]+distance
        return _inside_intervals(m,dict(region,radius=radius)) if radius>0 else []
    x0,y0,x1,y1=region["bounds"]
    if distance<=0:
        b=[x0-distance,y0-distance,x1+distance,y1+distance]
        return _inside_intervals(m,dict(kind="rectangle",bounds=b)) if b[0]<b[2] and b[1]<b[3] else []
    regions=[dict(kind="rectangle",bounds=[x0-distance,y0,x1+distance,y1]),
             dict(kind="rectangle",bounds=[x0,y0-distance,x1,y1+distance])]
    regions += [dict(kind="disk",center=[x,y],radius=distance) for x in (x0,x1) for y in (y0,y1)]
    return _merge_intervals([i for region in regions for i in _inside_intervals(m,region)])


def analytic_floor_faces(fixture):
    """Build named analytic face domains, or validate explicit fixture['floor_faces'].

    Keys: base_top, feature_N_floor, feature_N_top, feature_N_shoulder.
    A selected face is outer MINUS cutouts MINUS raised islands. Native tags are
    supplied separately by the caller; these analytic domains do not identify NX faces.
    """
    faces=fixture.get("floor_faces")
    if faces is None:
        features=fixture["expectedfeatures"];bounds=fixture["bounds_mm"]
        faces={"base_top":dict(z_mm=bounds[5],outer=dict(kind="rectangle",bounds=[bounds[0],bounds[1],bounds[3],bounds[4]]),cutouts=[],islands=[])}
        for i,f in enumerate(features):
            k=f["kind"];outer=None;role=None;cuts=[]
            if k in ("through_cylindrical_bore","blind_flat_bottom_bore","cylindrical_boss","stepped_through_bore","stepped_blind_bore") and f.get("axis",[0,0,1])!=[0,0,1]:
                raise ValueError("Floor derivation requires +Z feature axes")
            if k=="semicylindrical_open_channel" and f.get("axis")!=[0,1,0]:
                raise ValueError("Floor derivation requires channel axis +Y")
            if k in ("rectangular_pocket","open_rectangular_slot","step"):
                if f.get("corner_radius",0)!=0:raise ValueError("Rounded floor corners require an explicit analytic floor_faces domain")
                role="top" if k=="step" else "floor";z=f["top_z"] if k=="step" else f["floor_z"]
                outer=dict(kind="rectangle",bounds=f["xy_bounds"])
            elif k in ("blind_flat_bottom_bore","cylindrical_boss"):
                if f.get("axis",[0,0,1])!=[0,0,1]:raise ValueError("Floor derivation requires +Z analytic feature axes")
                role="top" if k=="cylindrical_boss" else "floor";z=f["top_z"] if role=="top" else f["floor_z"]
                outer=dict(kind="disk",center=f["center_xy"],radius=f["diameter"]/2)
            elif k in ("stepped_through_bore","stepped_blind_bore"):
                shoulder=f["annular_shoulder"];z=shoulder["z"];role="shoulder"
                outer=dict(kind="disk",center=f["center_xy"],radius=shoulder["outer_radius"])
                cuts=[dict(kind="disk",center=f["center_xy"],radius=shoulder["inner_radius"])]
                if k=="stepped_blind_bore":
                    faces[f"feature_{i}_floor"]=dict(z_mm=f["floor_z"],outer=dict(kind="disk",center=f["center_xy"],radius=f["flat_bottom"]["radius"]),cutouts=[],islands=[],feature_index=i)
            elif k=="top_lands":
                for j,(x0,x1) in enumerate(f["x_ranges"]):
                    faces[f"feature_{i}_region_{j}_top"]=dict(z_mm=f["z"],outer=dict(kind="rectangle",bounds=[x0,bounds[1],x1,bounds[4]]),cutouts=[],islands=[],feature_index=i)
            elif k not in ("through_cylindrical_bore","semicylindrical_open_channel","hemispherical_cavity","concave_spherical_pocket","horizontal_levels","top_lands","planar_regions"):
                raise ValueError("Unknown fixture feature could change floor trim: "+k)
            if outer:faces[f"feature_{i}_{role}"]=dict(z_mm=z,outer=outer,cutouts=cuts,islands=[],feature_index=i)
        for face in faces.values():
            z=face["z_mm"]
            selected=features[face["feature_index"]] if "feature_index" in face else None
            if selected and selected["kind"] in ("blind_flat_bottom_bore","stepped_through_bore","stepped_blind_bore"):
                face["outer_material_wall"]=True
            if selected and selected["kind"] in ("rectangular_pocket","open_rectangular_slot","step"):
                b=face["outer"]["bounds"]
                sides=["left","bottom","right","top"]
                outer_part=[bounds[0],bounds[1],bounds[3],bounds[4]]
                walls=[side for side,a,p in zip(sides,b,outer_part) if abs(a-p)>1e-8]
                open_side={"X_min":"left","X_max":"right","Y_min":"bottom","Y_max":"top"}.get(selected.get("open_side"))
                face["material_wall_sides"]=[side for side in walls if side!=open_side]
            for i,f in enumerate(features):
                if i==face.get("feature_index"):continue
                k=f["kind"];region=None
                if k in ("step","rectangular_pocket","open_rectangular_slot"):
                    low=f["top_z"] if k=="step" else f["floor_z"];high=f["high_top_z"] if k=="step" else f["entry_z"]
                    # A declared raised boss has its own material top. The step's
                    # removed stock above the surrounding platform does not erase
                    # that top; actual pockets/bores still trim it independently.
                    boss_top=selected and selected["kind"]=="cylindrical_boss"
                    if low<z<=high and not (k=="step" and boss_top):
                        region=dict(kind="rectangle",bounds=f["xy_bounds"])
                elif k in ("through_cylindrical_bore","blind_flat_bottom_bore"):
                    low,high=f["z_range"] if k.startswith("through") else (f["floor_z"],f["entry_z"])
                    if low<z<=high:region=dict(kind="disk",center=f["center_xy"],radius=f["diameter"]/2)
                elif k in ("stepped_through_bore","stepped_blind_bore"):
                    for segment in f["segments_top_to_bottom"]:
                        if segment["z_range"][0]<z<=segment["z_range"][1]:region=dict(kind="disk",center=f["center_xy"],radius=segment["diameter"]/2)
                elif k=="cylindrical_boss" and f["base_z"]<=z<f["top_z"]:
                    face["islands"].append(dict(kind="disk",center=f["center_xy"],radius=f["diameter"]/2))
                elif k=="semicylindrical_open_channel" and f["axis"]==[0,1,0]:
                    cx,_,top=f["axis_point"];r=f["radius"]
                    if top-r<z<=top:
                        half=math.sqrt(r*r-(z-top)**2);region=dict(kind="rectangle",bounds=[cx-half,f["y_range"][0],cx+half,f["y_range"][1]])
                elif k in ("hemispherical_cavity","concave_spherical_pocket"):
                    c,r=_sphere_feature(f)
                    if c[2]-r<z<=c[2]:region=dict(kind="disk",center=c[:2],radius=math.sqrt(r*r-(z-c[2])**2))
                if region:face["cutouts"].append(region)
    if not isinstance(faces,dict) or not faces:raise ValueError("No analytic floor faces")
    for face in faces.values():
        if not math.isfinite(face["z_mm"]):raise ValueError("Invalid floor Z")
        if face.get("normal",[0,0,1])!=[0,0,1]:raise ValueError("Floor face must have +Z normal")
        for region in [face["outer"]]+face.get("cutouts",[])+face.get("islands",[]):_validate_region(region)
    return faces


def verify_floor_faces(report, fixture, operation_faces, *, tolerance=0.001):
    """Offline floor acceptance with EXPLICIT operation -> analytic face bindings.

    Binding: 'feature_1_floor', or {face_id: 'feature_1_floor', native_face_tag: 123,
    require_centerline_contained: True}. Tags are recorded, never guessed.
    Single-layer intent is tested on horizontal programmed feed at/below fixture
    top; above-stock feed and all nonhorizontal approach motion are reported separately.
    Touching a trimmed face is weaker than covering it; no area-coverage claim.
    """
    if not math.isfinite(tolerance) or tolerance<=0:raise ValueError("Invalid tolerance")
    faces=analytic_floor_faces(fixture);checks=[]
    for name,binding in operation_faces.items():
        spec=dict(face_id=binding) if isinstance(binding,str) else dict(binding)
        if spec["face_id"] not in faces:raise ValueError("Unknown explicit floor face: "+spec["face_id"])
        face=faces[spec["face_id"]];z=face["z_mm"];outer=face["outer"]
        exclusions=face.get("cutouts",[])+face.get("islands",[])
        ops=[o for o in report["sections"] if o["name"]==name]
        gaps=[];violations=[];horizontal=[];above=[];target=[];nonhorizontal=[];layers={}
        center_length=possible_length=outside_length=hole_length=tool_outside_length=tool_hole_length=wall_crossing_length=0.
        points=[];envelopes=[];witnesses=[];island_hits=[]
        if not ops:violations.append(dict(rule="bound_operation_absent"))
        for op in ops:
            if not op["parse_complete"]:gaps.append("Section %s has parse/semantic gaps"%op["index"])
            for m in op["motions"]:
                if m["mode"]!="feed" or m["kind"]=="position":continue
                if not m["geometry_complete"] or not m["fixed_plus_z"] or not m["tool"] or not m["tool"]["flat_cylinder"]:
                    gaps.append("line %s requires known fixed +Z flat cylindrical tool motion"%m["line"]);continue
                if m["kind"] not in ("line","arc") or abs(m["start_mm"][2]-m["end_mm"][2])>1e-8:
                    nonhorizontal.append(dict(line=m["line"],z_range_mm=[m["bbox_mm"][2],m["bbox_mm"][5]]));continue
                if m["length_mm"]<=1e-9:continue
                height=m["start_mm"][2]
                if height>fixture["bounds_mm"][5]+tolerance:
                    above.append(dict(line=m["line"],z_mm=height,length_mm=m["length_mm"]));continue
                horizontal.append(m);key=round(height,6)
                layer=layers.setdefault(key,dict(z_mm=key,segments=0,length_mm=0.))
                layer["segments"]+=1;layer["length_mm"]+=m["length_mm"]
                if abs(height-z)>tolerance:continue
                target.append(m);rad=m["tool"]["diameter_mm"]/2
                inside=_inside_intervals(m,outer)
                for cut in exclusions:inside=_subtract_intervals(inside,_inside_intervals(m,cut))
                possible=_offset_intervals(m,outer,rad+tolerance)
                for cut in exclusions:possible=_subtract_intervals(possible,_offset_intervals(m,cut,-rad-tolerance))
                fraction=sum(b-a for a,b in inside)
                center_length+=fraction*m["length_mm"];outside_length+=(1-fraction)*m["length_mm"]
                possible_length+=sum(b-a for a,b in possible)*m["length_mm"]
                holes=_merge_intervals([i for cut in face.get("cutouts",[]) for i in _inside_intervals(m,cut)])
                hole_length+=sum(b-a for a,b in holes)*m["length_mm"]
                contained=_offset_intervals(m,outer,-max(0.,rad-tolerance))
                tool_outside_length+=(1-sum(b-a for a,b in contained))*m["length_mm"]
                if face.get("outer_material_wall"):
                    wall_crossing_length+=(1-sum(b-a for a,b in contained))*m["length_mm"]
                elif face.get("material_wall_sides"):
                    walls=face["material_wall_sides"];ob=outer["bounds"];mb=m["bbox_mm"];margin=max(0.,rad-tolerance)
                    allowed=[ob[0]+margin if "left" in walls else mb[0]-1,
                             ob[1]+margin if "bottom" in walls else mb[1]-1,
                             ob[2]-margin if "right" in walls else mb[3]+1,
                             ob[3]-margin if "top" in walls else mb[4]+1]
                    safe=_inside_intervals(m,dict(kind="rectangle",bounds=allowed)) if allowed[0]<allowed[2] and allowed[1]<allowed[3] else []
                    wall_crossing_length+=(1-sum(b-a for a,b in safe))*m["length_mm"]
                hole_hits=_merge_intervals([i for cut in face.get("cutouts",[]) for i in _offset_intervals(m,cut,max(0.,rad-tolerance))])
                tool_hole_length+=sum(b-a for a,b in hole_hits)*m["length_mm"]
                points+=m["extent_points_mm"]
                box=m["bbox_mm"];envelopes.extend([[box[0]-rad,box[1]-rad,height],[box[3]+rad,box[4]+rad,height]])
                for a,b in inside[:1]:witnesses.append(dict(line=m["line"],t_range=[a,b],point_mm=_at(m,(a+b)/2)))
                for index,island in enumerate(face.get("islands",[])):
                    hits=_offset_intervals(m,island,max(0.,rad-tolerance))
                    if hits:island_hits.append(dict(line=m["line"],island_index=index,t_ranges=hits))
        off_target=[row for height,row in sorted(layers.items()) if abs(height-z)>tolerance]
        if off_target:violations.append(dict(rule="not_single_target_horizontal_layer",off_target_layers=off_target))
        if not target and not gaps:violations.append(dict(rule="no_horizontal_feed_at_target"))
        if target and possible_length<=1e-9 and not gaps:violations.append(dict(rule="tool_disk_never_reaches_selected_face"))
        elif target and center_length<=1e-9:gaps.append("Possible tool overlap without an interior centerline witness; contact not certified")
        if island_hits:violations.append(dict(rule="tool_disk_overlaps_raised_island_at_target",witnesses=island_hits))
        if wall_crossing_length>1e-8:violations.append(dict(rule="tool_disk_crosses_known_material_wall",length_mm=wall_crossing_length))
        if spec.get("require_centerline_contained") and outside_length>tolerance:
            violations.append(dict(rule="centerline_outside_trimmed_face",length_mm=outside_length))
        box=_bbox(envelopes);target_box=_region_bbox(outer)
        checks.append(dict(operation=name,face_binding=spec,analytic_face=face,status="failed" if violations else "inconclusive" if gaps else "passed",
            checks_scope="single target horizontal level, positive face-contact witness, raised-island disk avoidance; not whole-face coverage",
            target_z_mm=z,horizontal_layers=list(sorted(layers.values(),key=lambda x:x["z_mm"])),
            horizontal_layer_count=len(layers),single_target_level_observed=bool(target) and not off_target,
            target_horizontal_feed_length_mm=sum(m["length_mm"] for m in target),
            centerline_inside_trimmed_face_length_mm=center_length,centerline_outside_trimmed_face_length_mm=outside_length,
            centerline_inside_void_cutouts_length_mm=hole_length,possible_disk_contact_length_upper_bound_mm=possible_length,
            tool_disk_outside_outer_length_mm=tool_outside_length,tool_disk_overlaps_void_cutouts_length_mm=tool_hole_length,
            material_wall_crossing_length_mm=wall_crossing_length,
            contact_status="observed_from_centerline_witness" if center_length>1e-9 else "proven_no_overlap" if target and possible_length<=1e-9 and not gaps else "inconclusive",
            target_centerline_bbox_mm=_bbox(points),target_tool_disk_envelope_bbox_mm=box,target_outer_bbox_xy_mm=target_box,
            bbox_outward_distances_mm=None if not box else dict(left=max(0.,target_box[0]-box[0]),right=max(0.,box[3]-target_box[2]),bottom=max(0.,target_box[1]-box[1]),top=max(0.,box[4]-target_box[3])),
            above_fixture_horizontal_feed=above,nonhorizontal_feed=nonhorizontal,contact_witnesses=witnesses,
            violations=violations,coverage_gaps=gaps,native_face_identity_verified=False,
            bbox_is_collision_proof=False,void_cutout_overlap_is_not_gouge=True,full_face_coverage_checked=False,
            material_removal_checked=False,shank_holder_checked=False,collision_free=None))
    return dict(status="failed" if any(c["status"]=="failed" for c in checks) else
        "passed_requested_scope" if checks and all(c["status"]=="passed" for c in checks) else "inconclusive",
        checks=checks,tolerance_mm=tolerance,operation_faces=operation_faces,
        unbound_operations=[n for n in report["operations"] if n not in operation_faces],whole_part_complete=False)


def _bottom_circle_column(op, center, diameter, bottom, entry, flute, tolerance):
    """A full angular UNION is required; repeated quarter arcs do not make a circle."""
    radii={m["tool"]["diameter_mm"]/2 for m in op["motions"] if m["tool"]}
    if len(radii)!=1:return dict(status="inconclusive",reason="one explicit tool radius required")
    tool_r=next(iter(radii));orbit=diameter/2-tool_r;intervals=[];lines=[];deviation=0.;z_error=0.
    for m in op["motions"]:
        if m["mode"]!="feed" or m["kind"]!="arc" or not m["fixed_plus_z"] or not m["tool"]["flat_cylinder"]:continue
        a=m["arc"]
        if abs(m["end_mm"][2]-bottom)>tolerance or math.dist(a["center"][:2],center)>tolerance or abs(a["radius"]-orbit)>tolerance:continue
        deviation=max(deviation,math.dist(a["center"][:2],center)+abs(a["radius"]-orbit),
            *(abs(math.dist(p[:2],center)-orbit) for p in (m["start_mm"],m["end_mm"])))
        z_error=max(z_error,abs(m["start_mm"][2]-bottom),abs(m["end_mm"][2]-bottom))
        start=(a["start_angle"] if a["sweep"]>0 else a["start_angle"]+a["sweep"])%TAU;length=abs(a["sweep"])
        lines.append(m["line"])
        if length>=TAU-1e-10:intervals.append((0,TAU))
        elif start+length<=TAU:intervals.append((start,start+length))
        else:intervals.extend([(start,TAU),(0,start+length-TAU)])
    merged=_merge_intervals(intervals);angular=sum(b-a for a,b in merged)
    valid_flute=isinstance(flute,(int,float)) and not isinstance(flute,bool) and math.isfinite(flute) and flute>0
    valid_flute=valid_flute and all(m["tool"] and m["tool"].get("length_mm") is not None and flute<=m["tool"]["length_mm"]+tolerance for m in op["motions"])
    full=angular>=TAU-1e-9;reach=valid_flute and flute>=entry-bottom-tolerance
    effective_radius=max(0.,tool_r-deviation)
    return dict(status="supported_ideal_cutter_column" if full and reach and deviation<=tolerance else "inconclusive",
        circle_tip_z_mm=bottom,orbit_radius_mm=orbit,tool_radius_mm=tool_r,
        full_circle_observed=full,angular_union_radians=merged,covered_radians=angular,source_lines=lines,
        ideal_swept_radial_interval_mm=[max(0.,orbit-tool_r),orbit+tool_r],
        guaranteed_radial_interval_mm=[max(0.,orbit-effective_radius),orbit+effective_radius],
        path_deviation_bound_mm=deviation,plane_z_error_mm=z_error,
        declared_native_flute_length_mm=flute,flute_reference_valid=bool(valid_flute),entire_target_axial_span_reached=bool(reach),
        axial_span_mm=[bottom,entry],material_removal_checked=False)


def verify_bore_stages(report, fixture, operation_stages, *, tolerance=0.001):
    """Explicit {op: {feature_index, role:pilot/counterbore, flute_length_mm}}.

    Flute length must come from a caller-linked native tool readback. Checks use
    actual exported motion and order, not operation-name parsing or feature-depth
    fields alone. Ideal cylindrical sweep support is not IPW or machine execution.
    """
    checks=[];groups=defaultdict(dict)
    for name,spec in operation_stages.items():
        index=spec["feature_index"];role=spec["role"]
        if type(index) is not int or not 0<=index<len(fixture["expectedfeatures"]) or role not in ("pilot","counterbore"):
            raise ValueError("Invalid explicit stepped-bore binding")
        f=fixture["expectedfeatures"][index]
        if f["kind"] not in ("stepped_blind_bore","stepped_through_bore") or len(f["segments_top_to_bottom"])!=2:
            raise ValueError("Stage rule requires an explicit two-segment stepped bore")
        if role in groups[index]:raise ValueError("Duplicate stage role for one fixture feature")
        top,lower=f["segments_top_to_bottom"];segment=lower if role=="pilot" else top
        shoulder=f["annular_shoulder"]
        if (abs(top["z_range"][0]-lower["z_range"][1])>tolerance or abs(shoulder["z"]-top["z_range"][0])>tolerance
                or abs(shoulder["outer_radius"]-top["diameter"]/2)>tolerance or abs(shoulder["inner_radius"]-lower["diameter"]/2)>tolerance):
            raise ValueError("Inconsistent stepped-bore shoulder geometry")
        bottom=segment["z_range"][0];entry=f["entry_z"];center=f["center_xy"]
        derived=dict(center_xy=center,diameter=segment["diameter"],axis=f["axis"])
        if role=="pilot" and f["through"]:derived.update(kind="through_cylindrical_bore",z_range=[bottom,entry])
        else:derived.update(kind="blind_flat_bottom_bore",floor_z=bottom,entry_z=entry,depth=entry-bottom)
        ops=[o for o in report["sections"] if o["name"]==name]
        if len(ops)!=1:
            check=dict(operation=name,status="failed" if not ops else "inconclusive",reason="exactly one exported section is required")
        else:
            check=_check_bore(name,ops,derived,tolerance)
            if role=="counterbore":
                check["feature_kind"]=check["bore"]["kind"]="counterbore_to_annular_shoulder"
                check["checks_scope"]="upper cylinder envelope and endpoint at annular shoulder; inner pilot remains open"
                for violation in check["violations"]:violation["rule"]=violation["rule"].replace("blind_floor","annular_shoulder")
            column=_bottom_circle_column(ops[0],center,segment["diameter"],bottom,entry,spec.get("flute_length_mm"),tolerance)
            check["swept_column_witness"]=column;check["section_index"]=ops[0]["index"]
            if column["status"]!="supported_ideal_cutter_column" and check["status"]!="failed":check["status"]="inconclusive"
        check.update(feature_index=index,stage_role=role,stage_binding=spec)
        checks.append(check);groups[index][role]=check
    pairs=[]
    for index,roles in groups.items():
        p,u=roles.get("pilot"),roles.get("counterbore");order=False;overlap=None;full=False
        if p and u and "section_index" in p and "section_index" in u:
            order=p["section_index"]<u["section_index"]
            a,b=p["swept_column_witness"],u["swept_column_witness"]
            if "ideal_swept_radial_interval_mm" in a and "ideal_swept_radial_interval_mm" in b:
                overlap=a["ideal_swept_radial_interval_mm"][1]-b["ideal_swept_radial_interval_mm"][0]
                full=a["ideal_swept_radial_interval_mm"][0]<=tolerance and overlap>=-tolerance and all(x["status"]=="supported_ideal_cutter_column" for x in (a,b))
            if not order:
                u["status"]="failed";u.setdefault("violations",[]).append(dict(rule="counterbore_precedes_required_pilot_in_export"))
            elif not full and u["status"]!="failed":u["status"]="inconclusive"
        elif u and u["status"]!="failed":u["status"]="inconclusive"
        f=fixture["expectedfeatures"][index];shoulder=f["annular_shoulder"]
        target=[shoulder["inner_radius"],shoulder["outer_radius"]]
        column=u.get("swept_column_witness",{}) if u else {}
        guaranteed=column.get("guaranteed_radial_interval_mm")
        footprint=(bool(u) and u["status"]=="passed" and order and full and bool(column.get("full_circle_observed"))
            and guaranteed is not None and guaranteed[0]<=target[0]+tolerance and guaranteed[1]>=target[1]-tolerance
            and column.get("plane_z_error_mm",math.inf)<=tolerance)
        annulus=dict(status="passed_at_tolerance" if footprint else "inconclusive",
            covered_by=u["operation"] if u else None,center_xy_mm=f["center_xy"],z_mm=shoulder["z"],
            target_radial_interval_mm=target,target_area_mm2=math.pi*(target[1]**2-target[0]**2),
            nominal_cleanup_sweep_mm=column.get("ideal_swept_radial_interval_mm"),
            guaranteed_sweep_mm=guaranteed,path_deviation_bound_mm=column.get("path_deviation_bound_mm"),
            source_lines=column.get("source_lines",[]),tolerance_mm=tolerance,
            clsf_analytic_annulus_coverage_at_tolerance=footprint,
            scope="continuous full-circle flat-tool footprint on this analytic annulus at the specified Z, with export deviation bound",
            native_target_coverage_verified=False,material_removal_checked=False,whole_part_complete=False)
        pairs.append(dict(feature_index=index,pilot_operation=p["operation"] if p else None,
            counterbore_operation=u["operation"] if u else None,pilot_precedes_upper_in_export=order,
            radial_overlap_mm=overlap,ideal_column_union_supported=bool(full and order),
            annular_target_footprint=annulus,
            machine_execution_order_verified=False,material_removal_checked=False))
    complete=checks and all(c["status"]=="passed" for c in checks) and all(
        p["ideal_column_union_supported"] and p["annular_target_footprint"]["clsf_analytic_annulus_coverage_at_tolerance"] for p in pairs)
    return dict(status="failed" if any(c["status"]=="failed" for c in checks) else "passed_requested_scope" if complete else "inconclusive",
        checks=checks,pairs=pairs,operation_stages=operation_stages,tolerance_mm=tolerance,whole_part_complete=False)


def verify_text(text, *, units=None, fixture=None, operation_map=None, floor_map=None, bore_stage_map=None, tolerance=0.001):
    """Verify explicitly bound bore/channel features in fixture absolute coordinates."""
    report = parse_clsf(text, units=units, tolerance=tolerance)
    checks, bindings = [], operation_map or {}
    if fixture is None and (bindings or floor_map or bore_stage_map):
        raise ValueError("operation_map/floor_map requires a fixture")
    if fixture is not None:
        features = fixture["expectedfeatures"]
        for name, index in bindings.items():
            if not isinstance(index,int) or isinstance(index,bool) or not 0 <= index < len(features):
                raise ValueError("Feature index out of range for " + name)
            ops = [op for op in report["sections"] if op["name"] == name]
            kind=features[index].get("kind")
            rule = (_check_ball_channel if kind=="semicylindrical_open_channel" else
                    _check_ball_sphere if kind in ("hemispherical_cavity","concave_spherical_pocket") else _check_bore)
            checks.append(rule(name,ops,features[index],tolerance) if ops else
                          dict(operation=name, status="failed", reason="Bound operation absent from CLSF"))
            checks[-1]["feature_index"] = index
        unbound = [name for name in report["operations"] if name not in bindings]
        geometry_status = ("failed" if any(c["status"] == "failed" for c in checks) else
                           "passed_requested_scope" if checks and all(c["status"] == "passed" for c in checks) else "inconclusive")
        report["geometry"] = dict(status=geometry_status, checks=checks, unbound_operations=unbound,
                                  operation_map=dict(bindings),
                                  unchecked_feature_indexes=[i for i in range(len(features)) if i not in bindings.values()],
                                  whole_fixture_checked=False, tolerance_mm=tolerance)
    else:
        report["geometry"] = dict(status="not_requested", checks=[])
    report["ok"] = report["parse_complete"] and (fixture is None or report["geometry"]["status"] == "passed_requested_scope")
    if floor_map is not None:
        if fixture is None:raise ValueError("floor_map requires a fixture")
        report["floor_geometry"]=verify_floor_faces(report,fixture,floor_map,tolerance=tolerance)
        if not bindings:report["geometry"]["status"]="not_requested"
        report["ok"]=(report["parse_complete"] and report["floor_geometry"]["status"]=="passed_requested_scope"
            and (not bindings or report["geometry"]["status"]=="passed_requested_scope"))
    if bore_stage_map is not None:
        if fixture is None:raise ValueError("bore_stage_map requires a fixture")
        report["bore_stage_geometry"]=verify_bore_stages(report,fixture,bore_stage_map,tolerance=tolerance)
        if not bindings:report["geometry"]["status"]="not_requested"
        report["ok"]=(report["parse_complete"] and report["bore_stage_geometry"]["status"]=="passed_requested_scope"
            and (not bindings or report["geometry"]["status"]=="passed_requested_scope")
            and (floor_map is None or report["floor_geometry"]["status"]=="passed_requested_scope"))
    report["status"] = "parsed_only" if report["ok"] and fixture is None else "verified_requested_scope" if report["ok"] else "incomplete_or_failed"
    return report


def verify_file(path, *, encoding="utf-8-sig", **kwargs):
    data = Path(path).read_bytes()
    report = verify_text(data.decode(encoding), **kwargs)
    report.update(path=str(Path(path).resolve()), sha256=hashlib.sha256(data).hexdigest(), encoding=encoding)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path")
    parser.add_argument("--units", choices=("mm","inch"))
    parser.add_argument("--encoding", default="utf-8-sig")
    parser.add_argument("--contract")
    parser.add_argument("--fixture")
    parser.add_argument("--bind", action="append", default=[], metavar="OPERATION=FEATURE_INDEX")
    parser.add_argument("--floor-map",help="JSON explicit operation -> analytic face id / binding object")
    parser.add_argument("--tolerance", type=float, default=0.001)
    parser.add_argument("--presence", action="store_true")
    parser.add_argument("--stock", type=float, default=0.2)
    parser.add_argument("--output")
    args = parser.parse_args(argv)
    try:
        fixture, bindings, contract_input = None, {}, None
        if args.contract:
            contract_bytes = Path(args.contract).read_bytes()
            contract = json.loads(contract_bytes.decode("utf-8-sig"))
            contract_input = dict(path=str(Path(args.contract).resolve()),
                                  sha256=hashlib.sha256(contract_bytes).hexdigest(), fixture=args.fixture)
            if contract.get("units") != "mm":
                raise ValueError("Fixture contract must be in mm")
            fixture = contract["fixtures"][args.fixture] if args.fixture else contract
        elif args.fixture:
            raise ValueError("--fixture requires --contract")
        for binding in args.bind:
            name, index = binding.rsplit("=",1)
            if not name or name in bindings:
                raise ValueError("Empty or duplicate operation binding")
            bindings[name] = int(index)
        floor_map=None;floor_input=None
        if args.floor_map:
            floor_bytes=Path(args.floor_map).read_bytes();floor_map=json.loads(floor_bytes.decode("utf-8-sig"))
            if not isinstance(floor_map,dict):raise ValueError("floor mapping must be an object")
            floor_input=dict(path=str(Path(args.floor_map).resolve()),sha256=hashlib.sha256(floor_bytes).hexdigest())
        report = verify_file(args.path, encoding=args.encoding, units=args.units, fixture=fixture,
                             operation_map=bindings, floor_map=floor_map, tolerance=args.tolerance)
        if floor_input:report["floor_map_input"]=floor_input
        if args.presence:
            if fixture is None:
                raise ValueError("--presence requires a fixture contract")
            report["feature_path_presence"] = feature_path_presence(report, fixture, stock=args.stock, tolerance=args.tolerance)
        if contract_input:
            report["fixture_contract_input"] = contract_input
        result = 0 if report["ok"] else 1
    except (OSError, ValueError, LookupError, TypeError) as exc:
        report = dict(ok=False, status="input_error", error=str(exc), production_certified=False)
        result = 2
    rendered = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.output:
        # Refuse to overwrite the CLSF or the analytic contract itself.
        destination = Path(args.output).resolve()
        if destination in {Path(args.path).resolve(), Path(args.contract).resolve() if args.contract else None,
                           Path(args.floor_map).resolve() if args.floor_map else None}:
            parser.error("--output must not overwrite an input")
        destination.write_text(rendered+"\n", encoding="utf-8")
    print(rendered)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
