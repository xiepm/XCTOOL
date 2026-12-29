"""Independent fixed +Z NX2412 solid CAM; see COMPLEX_CAM_CONTRACT.md.

Import is offline-safe. Only generate(execute=True) mutates the current work part.
The parent WORKPIECE keeps the real body. Thread stock is represented by
disjoint faces or a verified local pre-drill solid for surface finishing. Bounding boxes
define blank only.
"""
import copy
import math
import re
import sys

import auto_cam as _core
import complex_holes as _holes
import cam_verification as _verification
import xc_template_routes as _templates
import xc_ms_strategy as _strategy
import xc_hole_cycles as _cycles
import xc_hole_tools as _hole_tools
import xc_strategy_native as _native_strategy
import xc_island_boundaries as _islands
import xc_assembly_binding as _assembly
import xc_protection_binding as _protection
import xc_hole_sequence_native as _sequence
import xc_rectangular_islands as _rectangles
import xc_threadmill_route as _threadmill
import xc_frame_source_native as _frame_source
import xc_auto_plan as _automatic
import xc_shape_source_native as _shape
import xc_hole_intents as _hole_intents
import xc_setup_binding as _setup
import xc_auto_tools as _auto_tools

VERSION = "0.4.7-phase23-candidate"
# Five-key explicit intent route is wired through plan, native commit/postread,
# source/tool checks, transaction-local CLSF/gouge and persistence readback.
# This capability is not an original process16 equivalence or native certificate.
THREAD_MILL_UI_CONTRACT = 'xc.thread_mill.request5.v1'
# Pending-queue editing only; this does not qualify source-frame execution.
QUEUE_EDIT_UI_CONTRACT = 'xc.queue_edit.source_frame_clear.v1'
DEFAULT_CONFIG = {
    "automatic": False,
    "automatic_rough_family": "mixed",
    "automatic_hole_method": "mixed",
    "tool_assemblies": {},
    "tap": None,
    "face_policy": None,
    "hole_strategy_profile": None,
    "process_selection": None,
    "thread_mill": None,
    "template_profile": "independent", "strategy_profile": None, "ball_tool": None, "rough_tool": None,
    "execute": False, "name_prefix": "XC",
    "tool_diameter": 10.0, "flute_length": 40.0, "tool_length": 80.0,
    "spindle_rpm": 3000.0, "cut_feed": 600.0,
    "approach_feed": 150.0, "retract_feed": 600.0,
    "stock_side": 1.0, "stock_top": 1.0, "stock_bottom": 0.0,
    "depth_per_cut": 1.0, "stepover": 4.0, "finish_allowance": 0.2,
    "clearance": 10.0, "tolerance": 0.01,
    "steep_angle": 65.0, "finish_stepdown": 0.5, "surface_stepover": 1.0, "surface_tolerance": 0.001,
    "operations": ["rough", "steep_finish", "floor_finish", "shallow_finish", "holes"],
}
SUPPORTED_SCOPE = {
    "geometry": "one visible solid; NX2412; millimetres; ABS +Z tool axis",
    "rough": "real-body mill_contour/CAVITY_MILL; AutoBlock blank; optional independent bull-nose rough tool, no original strategy profile",
    "steep_finish": "real-body mill_contour/ZLEVEL_PROFILE_STEEP; native steep containment",
    "floor_finish": "PLANAR_MILL FloorOnly; exact coaxial shoulders may use this request's validated upper-hole cleanup; standalone shoulder floors unsupported; full coverage not certified",
    "shallow_finish": "mill_contour/AREA_MILL; NonSteep or automatic B-spline SteepAndNonsteep; separate ball end mill; surface coverage not certified",
    "holes": "HOLE_MILLING: single through/flat blind; supported two-stage coaxial bores use sequential StepRun; other multi-segment unsupported",
    "whole_part_complete": False,
    "accessibility_proven": False,
    "native_acceptance": "requires parent live NX validation for each requested operation",
}
Unsupported = _core.Unsupported
TOL = 1.e-4


def _reply(action, **kwargs):
    r = dict(ok=False, status="rejected", action=action, core_version=VERSION,
             backend="complex", errors=[], warnings=[_core._WARNING],
             geometry_supported=False, supported_scope=copy.deepcopy(SUPPORTED_SCOPE),
             part_complete=False)
    r.update(kwargs)
    return r


def _unit(v):
    if len(v) != 3 or not all(math.isfinite(x) for x in v):
        raise Unsupported("Invalid surface vector")
    length = math.sqrt(sum(x*x for x in v))
    if length < 1.e-12:
        raise Unsupported("Zero surface vector")
    return [x/length for x in v]


def _horizontal(f, upward=True):
    n = f.get("normal", [])
    return (f["uf_type"] == 22 and len(n) == 3 and abs(n[0]) < 1.e-7
            and abs(n[1]) < 1.e-7 and n[2] * (1 if upward else -1) > .9999999)


def _adjacent(a, b):
    return bool(set(a.get("edge_tags", [])) & set(b.get("edge_tags", [])))


def _open_partial_cylinder(face, faces):
    """A lone partial cylinder is an open surface, not a full bore.

    Multiple faces on the same underlying cylinder may be a split full bore;
    keep those conservative/unsupported instead of hiding a transverse hole.
    """
    span = abs(face["uv_bounds"][1]-face["uv_bounds"][0])
    if face["sense"] != -1 or face["radius"] <= TOL or not 1.e-5 < span < 2*math.pi-1.e-5:
        return False
    axis = _unit(face["direction"])
    for other in faces:
        if other["tag"] == face["tag"] or other["uf_type"] != 16 or other["sense"] != -1:
            continue
        if abs(other["radius"]-face["radius"]) > TOL:
            continue
        other_axis = _unit(other["direction"])
        if abs(sum(x*y for x, y in zip(axis, other_axis))) < 1.-1.e-7:
            continue
        delta = [other["point"][i]-face["point"][i] for i in range(3)]
        along = sum(x*y for x, y in zip(delta, axis))
        if math.sqrt(sum((delta[i]-along*axis[i])**2 for i in range(3))) <= TOL:
            return False
    return True


def _hole_candidates(faces, box):
    """Conservative analytic candidates, never a manufacturing/access certificate.

    Full angular spans AND full circular XY bounds AND inward sense required.
    Connected coaxial segments require a shared edge or a shared planar shoulder.
    Local entry/exit and flat caps require actual edge adjacency, not bbox alone.
    """
    cylinders, excluded = [], []
    planes = [f for f in faces if f["uf_type"] == 22]
    for f in faces:
        if f["uf_type"] != 16:
            continue
        axis, b, p, r = _unit(f["direction"]), f["bounds"], f["point"], f["radius"]
        uv = f["uv_bounds"]
        reason = None
        if f["sense"] != -1:
            reason = "EXTERNAL_CYLINDER_OR_BOSS"
        elif _open_partial_cylinder(f, faces):
            reason = "OPEN_CYLINDRICAL_SURFACE"
        elif abs(axis[0]) > 1.e-7 or abs(axis[1]) > 1.e-7:
            reason = "NON_VERTICAL_CYLINDER"
        elif (r <= TOL or b[5]-b[2] <= TOL or abs(abs(uv[1]-uv[0])-2*math.pi) > 1.e-5
              or any(abs(b[j]-(p[j]-r)) > TOL or abs(b[j+3]-(p[j]+r)) > TOL for j in (0, 1))):
            reason = "PARTIAL_SPLIT_OR_TRIMMED_CYLINDER"
        if reason:
            excluded.append(dict(face_tag=f["tag"], code=reason))
        else:
            cylinders.append(f)

    def coax(a, b):
        return math.hypot(a["point"][0]-b["point"][0], a["point"][1]-b["point"][1]) < TOL

    def connected(a, b):
        top, bottom = (a, b) if a["bounds"][5] >= b["bounds"][5] else (b, a)
        if not _core._close(top["bounds"][2], bottom["bounds"][5]):
            return False
        # A reverse-side shoulder has a downward-facing normal. Retain
        # it in the same instance and keep +Z access disabled for the stack.
        return _adjacent(a, b) or any((_horizontal(p) or _horizontal(p,False)) and _adjacent(a, p) and _adjacent(b, p)
                                      and _core._close(p["point"][2], top["bounds"][2]) for p in planes)

    groups = []
    remaining = list(cylinders)
    while remaining:
        group = [remaining.pop(0)]
        changed = True
        while changed:
            changed = False
            for f in remaining[:]:
                if coax(group[0], f) and any(connected(f, q) for q in group):
                    group.append(f)
                    remaining.remove(f)
                    changed = True
        groups.append(sorted(group, key=lambda f: -f["bounds"][5]))
    holes = []
    for group in groups:
        top, bottom = group[0], group[-1]
        ztop, zbottom = top["bounds"][5], bottom["bounds"][2]
        entries = [p["tag"] for p in planes if _horizontal(p) and _adjacent(p, top)
                   and _core._close(p["point"][2], ztop)]
        exits = [p["tag"] for p in planes if _horizontal(p, False) and _adjacent(p, bottom)
                 and _core._close(p["point"][2], zbottom)]
        caps = [p["tag"] for p in planes if _horizontal(p) and _adjacent(p, bottom)
                and _core._close(p["point"][2], zbottom)
                and all(_core._close(p["bounds"][j], bottom["bounds"][j]) for j in (0, 1, 3, 4))]
        continuity = all(connected(a, b) for a, b in zip(group, group[1:]))
        through = bool(entries and exits and not caps and continuity)
        blind = bool(entries and len(caps) == 1 and not exits and continuity)
        # A bounding-box match cannot prove a solid blind cap. A floor
        # with inner loops may carry a central boss; drilling the full outer
        # circle would destroy material. Retain faces for native recognition.
        if blind:
            cap=next(p for p in planes if p["tag"]==caps[0])
            if set(cap["edge_tags"])-set(bottom["edge_tags"]):
                excluded.extend(dict(face_tag=f["tag"],code="BLIND_FLOOR_INNER_BOUNDARY",
                                     bottom_face_tag=cap["tag"]) for f in group)
                continue
        stepped = len({round(f["radius"], 5) for f in group}) > 1
        end = "through" if through else "blind" if blind else "unknown"
        kind = ("stepped_" if stepped else "") + end
        access = all(a["radius"] >= b["radius"]-TOL for a, b in zip(group, group[1:]))
        holes.append(dict(kind=kind, termination=end, through=through,
                          face_tags=[f["tag"] for f in group],
                          center=[top["point"][0], top["point"][1], ztop], depth=ztop-zbottom,
                          entry_z=ztop, bottom_z=zbottom, entry_face_tags=entries,
                          exit_face_tags=exits, bottom_face_tags=caps,
                          segments=[dict(face_tag=f["tag"], diameter=2*f["radius"],
                                         top_z=f["bounds"][5], bottom_z=f["bounds"][2],
                                         depth=f["bounds"][5]-f["bounds"][2]) for f in group],
                          top_down_diameters_nonincreasing=access,
                          classification="analytic_candidate", executable=False,
                          needs_review=["entry/tool accessibility and bore topology", "tool/config eligibility is decided by plan_holes"]
                          + ([] if access else ["reverse step/undercut"])))
    return holes, excluded


def _classify(faces, box, volume):
    if len(box) != 6 or not all(math.isfinite(v) for v in box):
        raise Unsupported("Invalid body bounds")
    size = [box[i+3]-box[i] for i in range(3)]
    if min(size) <= TOL or not math.isfinite(volume) or volume <= 0:
        raise Unsupported("Degenerate solid or invalid native volume")
    if volume > math.prod(size)*(1+1.e-5):
        raise Unsupported("Native volume exceeds bounding volume; check units")
    if not faces:
        raise Unsupported("Solid has no faces")
    floors = [f["tag"] for f in faces if _horizontal(f)]
    down = [f["tag"] for f in faces if _horizontal(f, False)]
    holes, excluded = _hole_candidates(faces, box)
    unclassified = [f["tag"] for f in faces if f["uf_type"] not in (16, 22)]
    return dict(family="general_single_solid_fixed_z", size=size,
                native_volume_mm3=volume, bounding_volume_mm3=math.prod(size),
                volume_source="UF.Modeling.AskMassProps3d(units=4)[1] * 1e9",
                planes=[f for f in faces if f["uf_type"] == 22],
                cylinders=[f for f in faces if f["uf_type"] == 16],
                horizontal_face_tags=floors, downward_face_tags=down,
                holes=holes, excluded_cylinders=excluded,
                unclassified_surface_tags=unclassified,
                uncovered_features=[dict(code="BOTTOM_AND_UNDERCUTS", face_tags=down,
                                          reason="one +Z setup; underside/occluded regions not certified"),
                                    dict(code="SHALLOW_CURVES_AND_DETAIL", face_tags=unclassified,
                                          reason="surface coverage, fillet/chamfer/detail completion not certified"),
                                    dict(code="HOLE_SCOPE_REQUIRES_PLAN", face_tags=[t for h in holes for t in h["face_tags"]],
                                          reason="single/two-stage eligibility depends on tool, topology and current-run pilot evidence; not arbitrary multi-step coverage")],
                geometry_supported=True, supported_scope=copy.deepcopy(SUPPORTED_SCOPE),
                accessibility_proven=False)


def analyze(part, *, setup_binding=None):
    """Read actual current-part B-rep, normals and native volume; no builders."""
    result = _reply("analyze", analysis={})
    a = result["analysis"]
    try:
        nx, session, uf = _core._nx()
        if part is None or session.Parts.Work is None or int(part.Tag) != int(session.Parts.Work.Tag):
            raise Unsupported("Pass current NX work Part")
        if part.PartUnits != nx.BasePart.Units.Millimeters:
            raise Unsupported("Only millimetre parts are supported")
        root = part.ComponentAssembly.RootComponent
        if root is not None and len(root.GetChildren()):
            raise Unsupported("Assemblies are not supported")
        if setup_binding:_setup.validate_current(part,nx,setup_binding)
        excluded=_setup.excluded_bodies(setup_binding)
        release = str(uf.Uf.GetRelease())
        a.update(part_name=str(part.Leaf), part_tag=int(part.Tag), units="mm", nx_release=release,
                 supported_version=bool(re.search(r"(?<!\d)2412(?!\d)", release)),
                 bodies=[], faces=[], geometry_supported=False, supported_scope=copy.deepcopy(SUPPORTED_SCOPE))
        if not a["supported_version"]:
            raise Unsupported("Only NX2412 is enabled: " + release)
        visible = []
        for body in part.Bodies:
            hidden = bool(body.IsBlanked)
            layer_hidden = part.Layers.GetState(body.Layer) == nx.Layer.State.Hidden
            a["bodies"].append(dict(tag=int(body.Tag), blanked=hidden, layer_hidden=layer_hidden,
                                    solid=bool(body.IsSolidBody)))
            if not hidden and not layer_hidden and int(body.Tag) not in excluded:
                visible.append(body)
        if len(visible) != 1 or not visible[0].IsSolidBody:
            raise Unsupported("Exactly one visible solid and no visible sheets required")
        body = visible[0]
        if int(body.OwningPart.Tag) != int(part.Tag):
            raise Unsupported("Workpiece must be owned by the current part")
        if setup_binding and int(body.Tag)!=setup_binding['body']['tag']:
            raise Unsupported("可见实体与 WORKPIECE 目标不一致，请检查零件和毛坯的绑定")
        box = list(setup_binding['body']['bounds']) if setup_binding else _setup.exact_bounds(body,uf)
        a.update(body_tag=int(body.Tag), bounds=box)
        # MS 1B29A0 ->119CC0 ->183310 consumes this UF list in list order.
        # Body.GetFaces can return a different order, including in the same NX
        # session. Keep the existing face inventory order and record both identities.
        source_face_order = [int(t) for t in uf.Modeling.AskBodyFaces(body.Tag)]
        a['source_body_face_order'] = dict(api='UF_MODL_ask_body_faces',
            part_tag=int(part.Tag), body_tag=int(body.Tag), face_tags=source_face_order)
        for face in body.GetFaces():
            typ, pt, direction, bounds, radius, radius2, sense = uf.Modeling.AskFaceData(face.Tag)
            # Imported analytic faces can have a padded UF face box. Measure
            # trimmed extents in ABS, retaining UF surface type, point and sense.
            if typ in (16,22):
                bounds = _setup.exact_bounds(face,uf,face=True)
            uv = list(map(float, uf.Modeling.AskFaceUvMinmax(face.Tag)))
            if not all(math.isfinite(v) for v in uv):
                raise Unsupported("Invalid face UV bounds: %s" % face.Tag)
            mid = [(uv[0]+uv[1])/2, (uv[2]+uv[3])/2]
            props = uf.Modeling.AskFaceProps(face.Tag, mid)
            # UF face normal is already outward; do NOT multiply it by sense again.
            normal = _unit(list(map(float, props[5])))
            rec = dict(tag=int(face.Tag), uf_type=int(typ), point=list(map(float, pt)),
                       direction=list(map(float, direction)), bounds=list(map(float, bounds)),
                       radius=float(radius), radius2=float(radius2), sense=int(sense),
                       uv_bounds=uv, normal=normal, normal_sample_uv=mid,
                       normal_sample_point=list(map(float, props[0])),
                       normal_scope="surface UV midpoint; trimmed-face membership not certified",
                       edge_tags=sorted({int(e.Tag) for e in face.GetEdges()}))
            if not all(math.isfinite(v) for key in ("point", "direction", "bounds") for v in rec[key]):
                raise Unsupported("Nonfinite face data: %s" % face.Tag)
            a["faces"].append(rec)
        if (len(set(source_face_order)) != len(source_face_order) or
                set(source_face_order) != {f['tag'] for f in a['faces']}):
            raise Unsupported('UF body face order differs from current body face membership')
        mass, accuracy = uf.Modeling.AskMassProps3d([body.Tag], 1, 1, 4, 1.0, 1, [.999]+[0.0]*10)
        a.update(_classify(a["faces"], box, float(mass[1])*1.e9))
        result.update(ok=True, status="analyzed", geometry_supported=True)
    except Exception as exc:
        _core._failure(result, exc)
    return result


def _config(config, *, _operation=False):
    if config is not None and not isinstance(config, dict):
        raise ValueError("config must be a JSON object")
    c = copy.deepcopy(DEFAULT_CONFIG)
    supplied = config or {}
    # Opt-in source-frame fields leave the legacy default contract unchanged.
    unknown = set(supplied)-set(c)-{'frame_strategy_profile','frame_source','queue_edit','automatic_sources','mcs_origin','fixture_offset','setup_binding','hole_intents'}
    if unknown:
        raise ValueError("Unknown complex config keys: " + ", ".join(map(str, sorted(unknown, key=str))))
    c.update(copy.deepcopy(supplied))
    if c.get("setup_binding"):c=_setup.apply_config(c,c["setup_binding"])
    _automatic.validate_sources(c.get('automatic_sources'))
    origin=c.get('mcs_origin')
    if origin is not None and (not isinstance(origin,list) or len(origin)!=3 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in origin)):
        raise ValueError('mcs_origin requires three finite absolute coordinates')
    if type(c.get('fixture_offset',1)) is not int or not 0<=c.get('fixture_offset',1)<=999:
        raise ValueError('fixture_offset must be an integer from 0 to 999')
    if type(c['automatic']) is not bool:
        raise ValueError('automatic must be a JSON boolean')
    if not isinstance(c['tool_assemblies'],dict) or any(not isinstance(k,str) or not isinstance(v,dict) for k,v in c['tool_assemblies'].items()):
        raise ValueError('tool_assemblies requires source-ID to explicit assembly request mapping')
    if c['face_policy'] is not None:
        _protection._request(c['face_policy'])
        if not c['automatic']:raise ValueError('Protected faces require automatic fresh geometry planning')
    if c['automatic_rough_family'] not in ('mixed', 'flat', 'bull_nose'):
        raise ValueError('automatic_rough_family must be mixed, flat or bull_nose')
    if c['automatic_hole_method'] not in ('mixed','mill','drill','ream','bore','tap','countersink','thread_mill'):
        raise ValueError('Invalid automatic_hole_method')
    threading=c['automatic_hole_method']=='thread_mill'
    if threading != (c['thread_mill'] is not None):raise ValueError('Explicit thread_mill intent belongs only to thread_mill method')
    if threading:
        c['thread_mill']=_threadmill.request(c['thread_mill'])
        if ((not c['automatic'] and not _operation) or 'holes' not in c['operations'] or c['stock_top']!=0 or
                c['hole_strategy_profile'] is not None or c['process_selection'] is not None or c['tap'] is not None):
            raise ValueError('Thread milling requires automatic holes, zero top stock and no tap/source profile/process selection')
    if c['tap'] is not None and not isinstance(c['tap'],dict):raise ValueError('tap requires explicit intent object')
    if c['automatic'] and (c['automatic_hole_method']=='tap')!=(c['tap'] is not None):
        raise ValueError('Explicit tap geometry is required only with automatic_hole_method=tap')
    if c['hole_strategy_profile'] not in (None,'ms_hole_demo_v1',_sequence.PROFILE):raise ValueError('Unknown hole_strategy_profile')
    _sequence.validate_config(c)
    _hole_intents.validate_config(c,_operation)
    _frame_source.validate_config(c)
    if c['automatic'] and (c['strategy_profile'] is not None or c['ball_tool'] is not None or c['rough_tool'] is not None):
        raise ValueError('Automatic planning chooses tools and strategies; explicit manual tool/strategy overrides must be cleared')
    if c['template_profile'] not in ('independent', 'ms_frame_v1'):
        raise ValueError('Unknown template_profile')
    if c['strategy_profile'] is not None:
        if c['strategy_profile'] not in {x['profile_id'] for x in _strategy.list_profiles()}:
            raise ValueError('Unknown strategy_profile')
        if c['template_profile'] != 'ms_frame_v1' or 'rough' not in c['operations']:
            raise ValueError('Original strategy row requires ms_frame_v1 and rough operation')
    if c['ball_tool'] is not None:
        ball = c['ball_tool']
        if not isinstance(ball, dict) or set(ball) != {'tool_diameter', 'tool_length', 'flute_length'}:
            raise ValueError('ball_tool requires exactly diameter, tool_length and flute_length')
        for key, value in ball.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError('Invalid ball_tool ' + key)
        if ball['flute_length'] > ball['tool_length'] or c['surface_stepover'] > ball['tool_diameter']:
            raise ValueError('Invalid ball length or surface stepover exceeds ball diameter')
    if type(c["execute"]) is not bool:
        raise ValueError("execute must be a JSON boolean")
    if not isinstance(c["name_prefix"], str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,23}", c["name_prefix"]):
        raise ValueError("name_prefix must be 1..24 ASCII letters/digits/underscores, starting with letter")
    zero = {"stock_side", "stock_top", "stock_bottom", "finish_allowance"}
    for key, default in DEFAULT_CONFIG.items():
        if type(default) is float:
            v = c[key]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 or (key not in zero and v == 0):
                raise ValueError("Invalid finite numeric parameter: " + key)
            c[key] = float(v)
    if c["flute_length"] > c["tool_length"] or max(c["stepover"], c["surface_stepover"]) > c["tool_diameter"]:
        raise ValueError("Invalid flute/tool length or stepover > tool diameter")
    if max(c["depth_per_cut"], c["finish_stepdown"]) > c["flute_length"] or max(c["tolerance"], c["surface_tolerance"]) > .1:
        raise ValueError("Depth exceeds flute length or tolerance exceeds 0.1 mm")
    if not 0 < c["steep_angle"] < 90:
        raise ValueError("steep_angle must be between 0 and 90 degrees")
    if c["stock_bottom"] != 0 and not c.get("setup_binding"):
        raise Unsupported("Bottom stock requires another setup; stock_bottom must be zero")
    ops = c["operations"]
    if not isinstance(ops, list) or not ops or any(not isinstance(x, str) or x not in DEFAULT_CONFIG["operations"] for x in ops):
        raise ValueError("complex operations: rough/steep_finish/floor_finish/shallow_finish/holes only")
    if len(ops) != len(set(ops)):
        raise ValueError("Duplicate operations")
    c["operations"] = [x for x in DEFAULT_CONFIG["operations"] if x in ops]
    if c['rough_tool'] is not None:
        rough = c['rough_tool']
        keys = {'tool_diameter', 'tool_length', 'flute_length', 'corner_radius'}
        if not isinstance(rough, dict) or set(rough) != keys:
            raise ValueError('rough_tool requires exactly tool_diameter, tool_length, flute_length and corner_radius')
        if 'rough' not in c['operations'] or c['strategy_profile'] is not None:
            raise ValueError('rough_tool requires rough and no strategy_profile; original D8C strategy is flat only')
        for key, value in rough.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError('Invalid rough_tool ' + key)
        if not 0 < rough['corner_radius'] < rough['tool_diameter']/2:
            raise ValueError('rough_tool corner_radius must satisfy 0 < R < D/2')
        if rough['flute_length'] > rough['tool_length']:
            raise ValueError('rough_tool flute_length exceeds tool_length')
        if c['stepover'] > rough['tool_diameter'] or c['depth_per_cut'] > rough['flute_length']:
            raise ValueError('Rough stepover/depth exceeds rough_tool diameter/flute length')
        c['rough_tool'] = {key: float(value) for key, value in rough.items()}
    return c


def plan(part, config=None):
    native=sys.modules.get('NXOpen')
    if (_sequence.bounded_request(config) and native is not None and
            isinstance(getattr(native,'BasePart',None),type) and isinstance(part,native.BasePart)):
        return _sequence.readonly_plan(part,config,sys.modules[__name__])
    return _plan_dispatch(part,config)


def _plan_dispatch(part, config=None):
    if isinstance(config,dict) and config.get('automatic') is True:
        # Keep the hashloader-bound planner across NX callback import contexts.
        return _automatic.plan(part,config,sys.modules[__name__])
    return _plan_manual(part,config)


def _analyze_config(part,c):
    return analyze(part,setup_binding=c["setup_binding"]) if c.get("setup_binding") else analyze(part)


def _plan_manual(part, config=None, _analysis=None):
    """Fresh analysis; canonical ordering; candidates and executable ops separated."""
    result = _reply("plan", operations=[], unsupported=[], hole_plan=[], floor_coverage=[], scope_complete=False)
    try:
        c = _config(config)
        result["config"] = c
        ar = _analyze_config(part,c) if _analysis is None else dict(ok=True,analysis=_analysis,errors=[])
        a = result["analysis"] = ar["analysis"]
        if not ar["ok"]:
            result["errors"].extend(ar["errors"])
            return result
        result["geometry_supported"] = True
        result["uncovered_features"] = copy.deepcopy(a["uncovered_features"])
        if any(x != "holes" and not (x == "rough" and c['rough_tool'] is not None)
               for x in c["operations"]) and c["flute_length"] < a["size"][2]+c["stock_top"]:
            raise Unsupported("Conservative fixed-Z reach gate: flute must cover body height plus top stock")
        if 'shallow_finish' in c['operations'] and c['ball_tool'] is not None and c['ball_tool']['flute_length'] < a['size'][2]+c['stock_top']:
            raise Unsupported('Ball flute must cover body height plus top stock')
        if c['rough_tool'] is not None and c['rough_tool']['flute_length'] < a['size'][2]+c['stock_top']:
            raise Unsupported('Rough flute must cover body height plus top stock')
        # The manual analyzer returns face edge IDs. Use the same current
        # body/arc capture as the automatic path, once per fresh snapshot.
        # An injected snapshot must stand on its own; never mix two captures.
        if (_analysis is None and "holes" in c["operations"] and "edges" not in a
                and any(_holes._manual_candidate(h) for h in a["holes"])):
            import xc_native_features
            body, = [b for b in part.Bodies if int(b.Tag) == a["body_tag"]]
            xc_native_features.enrich(body, a)
        # A hole-only snapshot without faces must retain the per-hole
        # diagnostics from plan_holes instead of failing a floor lookup.
        faces = {} if c["operations"] == ["holes"] else {f["tag"]: f for f in a["faces"]}
        hp = _holes.plan_holes(a, c) if "holes" in c["operations"] else None
        for kind in c["operations"]:
            if kind == "shallow_finish":
                selected = _shallow_candidates(a["faces"], c["steep_angle"])
                if selected:
                    result["operations"].append(dict(kind=kind, template="mill_contour", subtype="AREA_MILL",
                        name=c["name_prefix"]+"_SHALLOW_FINISH", face_tags=selected,
                        part_body_tag=a["body_tag"], stock=0., tool_shape="ball", surface_tolerance_mm=c["surface_tolerance"], accessibility_proven=False))
                else:
                    result["warnings"].append("No shallow candidate surfaces; shallow_finish omitted")
                continue
            if kind == "holes":
                result["hole_plan"] = copy.deepcopy(a["holes"])
                result["operations"].extend(hp["ops"])
                result["unsupported"].extend(hp["unsupported"])
                result["hole_module_version"] = hp["module_version"]
                for excluded in a["excluded_cylinders"]:
                    if excluded["code"] not in ("EXTERNAL_CYLINDER_OR_BOSS", "OPEN_CYLINDRICAL_SURFACE"):
                        result["unsupported"].append(dict(kind=kind, **excluded,
                                                            reason="not a supported full inward Z bore"))
                continue
            if kind == "floor_finish":
                result["warnings"].append("PLANAR_MILL FloorOnly/real-face boundary revision requires native CLSF layer and target coverage acceptance")
                for index, tag in enumerate(a["horizontal_face_tags"], 1):
                    f = faces[tag]
                    shoulder = _floor_annular_shoulder(f, a["holes"], faces)
                    if shoulder is not None:
                        coverage = _shoulder_cleanup_plan(f, shoulder, a, hp, c)
                        if coverage is not None:
                            result["floor_coverage"].append(coverage)
                            continue
                        result["unsupported"].append(dict(kind=kind, code="ANNULAR_SHOULDER_BOUNDARY_UNVALIDATED",
                            face_tags=[tag], geometry=shoulder,
                            reason="PLANAR_MILL shoulder gouges observed; no eligible same-request exact upper-hole cleanup association"))
                        continue
                    if min(f["bounds"][j+3]-f["bounds"][j] for j in (0, 1)) < c["tool_diameter"]+2*c["tolerance"]:
                        result["unsupported"].append(dict(kind=kind, code="FLOOR_SMALLER_THAN_TOOL", face_tags=[tag],
                                                            reason="conservative planar XY span gate"))
                        continue
                    disk = _circular_top_disk(f, a["faces"], c)
                    if disk is not None and not disk["single_circle_covers_center"]:
                        result["unsupported"].append(dict(kind=kind, code="DISK_SINGLE_CIRCLE_COVERAGE_UNPROVEN",
                            face_tags=[tag], reason="cutter too small for enabled full-circle disk sweep", geometry=disk))
                        continue
                    result["operations"].append(dict(kind=kind, template="mill_planar", subtype="PLANAR_MILL",
                        name=c["name_prefix"]+"_FLOOR_%03d" % index, face_tags=[tag], floor_z=f["point"][2],
                        part_body_tag=a["body_tag"],
                        tolerance_mm=c["tolerance"],
                        wall_stock=0., cut_pattern="FollowPart" if disk else "ZigZag", circular_disk=disk,
                        accessibility_proven=False,
                        convex_island=_floor_convex_island(f, a["faces"]),
                        floor_strategy="planar_floor_only_real_face_edges", floor_strategy_native_verified=False,
                        **_floor_stepover_plan(f, a["holes"], c)))
                continue
            selected = []
            if kind == "steep_finish":
                for f in a["faces"]:
                    if f["uf_type"] == 22:
                        if abs(f["normal"][2]) <= math.cos(math.radians(c["steep_angle"])):
                            selected.append(f["tag"])
                    else:
                        # Native SteepOnly, not a single sampled normal, trims curved faces.
                        selected.append(f["tag"])
                if not selected:
                    result["warnings"].append("No steep candidate faces; steep_finish omitted")
                    continue
            result["operations"].append(dict(kind=kind, template="mill_contour",
                subtype="CAVITY_MILL" if kind == "rough" else "ZLEVEL_PROFILE_STEEP",
                name=c["name_prefix"]+"_"+kind.upper(), face_tags=selected,
                part_body_tag=a["body_tag"], stock=c["finish_allowance"] if kind == "rough" else 0.,
                stepdown=c["depth_per_cut"] if kind == "rough" else c["finish_stepdown"],
                accessibility_proven=False))
            if kind == 'rough' and c['rough_tool'] is not None:
                result['operations'][-1].update(
                    tool_shape='bull_nose', tool_dimensions_mm=copy.deepcopy(c['rough_tool']),
                    tool_scope='rough only; fixed ABS +Z; conservative flute reach; no strategy_profile; holder/coverage not certified')
        if c['template_profile'] == 'ms_frame_v1':
            for spec in result['operations']:
                _templates.route(spec)
        if c['strategy_profile'] is not None:
            profile = _strategy.resolve(c['strategy_profile'], c['tool_diameter'], current_values=c)
            result['strategy_profile'] = profile
            for spec in result['operations']:
                row = profile['per_kind'].get(spec['kind'])
                if row is not None:
                    spec.update(template=row['template'], subtype=row['subtype'], process_strategy=copy.deepcopy(row))
                    spec.update(stepdown=row['values']['depth_per_cut'], stock=row['values']['finish_allowance'])
            result['warnings'].append('Original row template/tool applied; resolved parameters and remaining manual inputs are disclosed per operation. Original feature selection is not replayed.')
        result.update(ok=True, status="planned_with_unsupported" if result["unsupported"] else "planned",
                      scope_complete=not result["unsupported"],
                      mcs=dict(origin=[a["bounds"][0], a["bounds"][1], a["bounds"][5]],
                               x_axis=[1., 0., 0.], y_axis=[0., 1., 0.], tool_axis=[0., 0., 1.]))
    except Exception as exc:
        _core._failure(result, exc)
    return result


def _floor_annular_shoulder(face, holes, faces):
    """Identify a real shared coaxial step shoulder, not a circular bbox guess."""
    for hole in holes:
        for upper, lower in zip(hole["segments"], hole["segments"][1:]):
            if (upper["diameter"] > lower["diameter"]+TOL
                    and _core._close(face["point"][2], upper["bottom_z"])
                    and _core._close(face["point"][2], lower["top_z"])
                    and _adjacent(face, faces[upper["face_tag"]])
                    and _adjacent(face, faces[lower["face_tag"]])):
                return dict(kind="coaxial_bore_shoulder", outer_diameter_mm=upper["diameter"],
                            inner_diameter_mm=lower["diameter"],
                            radial_width_mm=(upper["diameter"]-lower["diameter"])/2.,
                            cylinder_face_tags=[upper["face_tag"], lower["face_tag"]])
    return None


def _floor_stepover_plan(face, holes, c):
    requested = c["stepover"]
    result = dict(requested_stepover_mm=requested, effective_stepover_mm=requested,
                  stepover_reason="requested common stepover; no recognized circular blind bottom")
    for hole in holes:
        if (hole.get("termination") == "blind" and hole.get("bottom_face_tags") == [face["tag"]]
                and hole.get("segments") and _core._close(hole["bottom_z"], face["point"][2])):
            diameter = hole["segments"][-1]["diameter"]
            limit = (diameter-c["tool_diameter"])/4.
            if limit <= 0:
                raise Unsupported("Tool does not fit recognized circular floor")
            result.update(effective_stepover_mm=min(requested, limit),
                          stepover_reason="recognized circular blind bottom: min(requested, (bore diameter - tool diameter)/4)",
                          circular_floor_diameter_mm=diameter, circular_floor_limit_mm=limit,
                          recognized_bore_face_tags=list(hole["face_tags"]))
            break
    return result


def _floor_convex_island(floor, faces):
    """Narrow probe-proven topology; never applies to concave bore shoulders."""
    if not _horizontal(floor) or len(set(floor["edge_tags"])) <= 1:
        return None
    edges = set(floor["edge_tags"])
    adjacent = [f for f in faces if f["uf_type"] == 16 and edges.intersection(f["edge_tags"])]
    if len(adjacent) != 1:
        return None
    f = adjacent[0]
    shared = edges.intersection(f["edge_tags"])
    p, b, r, uv, z = f["point"], f["bounds"], f["radius"], f["uv_bounds"], floor["point"][2]
    axis = _unit(f["direction"])
    if (f["sense"] != 1 or len(shared) != 1 or r <= TOL
            or abs(axis[0])+abs(axis[1]) > 1.e-7
            or abs(abs(uv[1]-uv[0])-2*math.pi) > 1.e-5
            or abs(b[2]-z) > TOL or b[5] <= z+TOL
            or any(abs(b[j]-(p[j]-r)) > TOL or abs(b[j+3]-(p[j]+r)) > TOL for j in (0, 1))
            or any(floor["bounds"][j] >= b[j]-TOL or floor["bounds"][j+3] <= b[j+3]+TOL for j in (0, 1))):
        return None
    return dict(kind="convex_island_platform", floor_face_tag=floor["tag"], floor_z=z,
                floor_edge_tags=sorted(edges), cylinder_face_tag=f["tag"], edge_tag=next(iter(shared)),
                center_xy=list(p[:2]), radius=r, cylinder_bounds=list(b),
                expected_edge_bounds=[p[0]-r, p[1]-r, z, p[0]+r, p[1]+r, z],
                part_side="OutsideOrRight", blank_side_required="OutsideOrRight",
                scope="one full vertical convex cylinder above floor; exact shared closed circular island loop")


def _circular_top_disk(floor, faces, c):
    """Only the complete planar cap of a full convex cylinder below it."""
    if not _horizontal(floor) or len(floor["edge_tags"]) != 1:
        return None
    edge = floor["edge_tags"][0]
    adjacent = [f for f in faces if f["tag"] != floor["tag"] and edge in f["edge_tags"]]
    if len(adjacent) != 1 or adjacent[0]["uf_type"] != 16:
        return None
    cyl = adjacent[0]
    p, box, radius, uv = cyl["point"], cyl["bounds"], cyl["radius"], cyl["uv_bounds"]
    z, axis = floor["point"][2], _unit(cyl["direction"])
    if (cyl["sense"] != 1 or radius <= TOL or abs(axis[0])+abs(axis[1]) > 1.e-7
            or abs(abs(uv[1]-uv[0])-2*math.pi) > 1.e-5
            or abs(box[5]-z) > TOL or box[2] >= z-TOL
            or any(abs(box[j]-(p[j]-radius)) > TOL or abs(box[j+3]-(p[j]+radius)) > TOL for j in (0, 1))):
        return None
    expected = [p[0]-radius, p[1]-radius, z, p[0]+radius, p[1]+radius, z]
    if any(abs(x-y) > TOL for x, y in zip(floor["bounds"], expected)):
        return None
    tool_radius = c["tool_diameter"]/2.
    orbit = radius-tool_radius
    return dict(kind="convex_top_disk", floor_face_tag=floor["tag"], cylinder_face_tag=cyl["tag"],
                edge_tag=edge, center_xy=list(p[:2]), floor_z=z, radius=radius, cylinder_bounds=list(box),
                expected_edge_bounds=expected, tool_radius_mm=tool_radius, expected_orbit_radius_mm=orbit,
                ideal_full_circle_sweep_mm=[max(0., orbit-tool_radius), radius],
                single_circle_covers_center=bool(orbit > c["tolerance"] and radius <= c["tool_diameter"]),
                required_cut_pattern="FollowPart", full_circle_path_verified=False,
                target_coverage_verified=False, requires_clsf_full_circle=True,
                scope="complete convex top disk only; blind caps and annular shoulders unchanged")


def _shoulder_cleanup_plan(face, shoulder, analysis, hole_plan, c):
    """Pending delegation only: actual current-run evidence is mandatory later."""
    if hole_plan is None or not _horizontal(face):
        return None
    faces = {f["tag"]: f for f in analysis["faces"]}
    upper_tag, lower_tag = shoulder["cylinder_face_tags"]
    upper, lower = faces[upper_tag], faces[lower_tag]
    edges = set(face["edge_tags"])
    outer_edges, inner_edges = edges & set(upper["edge_tags"]), edges & set(lower["edge_tags"])
    # Exactly two closed circular edges, each from its adjacent full cylinder;
    # an extra island, split/trimmed shoulder, or another edge is not an annulus.
    if (len(edges) != 2 or len(outer_edges) != 1 or len(inner_edges) != 1 or outer_edges & inner_edges
            or edges != outer_edges | inner_edges
            or any(not _core._close(face["bounds"][j], upper["bounds"][j]) for j in (0, 1, 3, 4))
            or any(not _core._close(face["bounds"][j], face["point"][2]) for j in (2, 5))):
        return None
    matches = [s for s in hole_plan["ops"] if s.get("segment_count") == 2 and s.get("stage_order") == 2
               and s.get("face_tags") == [upper_tag] and s.get("part_body_tag") == analysis["body_tag"]
               and s.get("bore_geometry", {}).get("face_tags") == [upper_tag, lower_tag]]
    if len(matches) != 1:
        return None
    spec = matches[0]
    pilots = [s for s in hole_plan["ops"] if s.get("plan_id") == spec["plan_id"]
              and s.get("bore_index") == spec["bore_index"] and s.get("stage_order") == 1
              and s.get("name") == spec["pilot_requirement"]["name"] and s.get("face_tags") == [lower_tag]]
    if len(pilots) != 1 or hole_plan["ops"].index(pilots[0]) >= hole_plan["ops"].index(spec):
        return None
    outer, inner = upper["radius"], lower["radius"]
    swept_inner = max(0., outer-c["tool_diameter"])
    if (swept_inner+c["tolerance"] > inner or not _core._close(spec["hole"]["bottom_z"], face["point"][2])
            or not _core._close(spec["hole"]["diameter"], 2*outer)):
        return None
    return dict(kind="floor_finish", face_tags=[face["tag"]], part_body_tag=analysis["body_tag"],
                strategy="same_run_upper_hole_cleanup", covered_by=spec["name"], pilot=pilots[0]["name"],
                plan_id=spec["plan_id"], bore_index=spec["bore_index"],
                upper_cylinder_tag=upper_tag, lower_cylinder_tag=lower_tag,
                outer_edge_tags=sorted(outer_edges), inner_edge_tags=sorted(inner_edges),
                center_xy=list(spec["hole"]["center"][:2]), floor_z=face["point"][2],
                target_radial_interval_mm=[inner, outer], ideal_cleanup_sweep_mm=[swept_inner, outer],
                status="pending_same_run_generation", satisfied=False, target_coverage_verified=False,
                evidence_scope="exact annulus + analytic flat-tool cleanup sweep; current-run native parameters/path/gouge required; CLSF not checked")


def _assert_equal(actual, expected, label):
    if actual != expected:
        raise Unsupported("Committed %s: actual=%s expected=%s" % (label, actual, expected))


def _xyz(p):
    return [float(p.X), float(p.Y), float(p.Z)]


def _assert_numbers(actual, expected, label):
    if len(actual) != len(expected) or any(not math.isfinite(x) or not _core._close(x, y, 1.e-7) for x, y in zip(actual, expected)):
        raise Unsupported("Committed %s: actual=%s expected=%s" % (label, actual, expected))


def _feeds(c):
    return dict(FeedCutBuilder=c["cut_feed"], FeedFirstCutBuilder=c["cut_feed"],
                FeedEngageBuilder=c["approach_feed"], FeedApproachBuilder=c["approach_feed"],
                FeedRetractBuilder=c["retract_feed"], FeedDepartureBuilder=c["retract_feed"],
                FeedStepoverBuilder=c["cut_feed"])


_MILL_ENTRY_TARGET_DEG = 1.
_MILL_ENTRY_MAX_DEG = 2.


def _planar_mill_ramps(nc, cam, configure=False):
    """Constrain the active NX milling entries, never dormant values or retracts."""
    modes = cam.NcmPlanarEngRetBuilder.EngRetTypes
    for key in ('EngageClosedAreaBuilder', 'EngageOpenAreaBuilder',
                'EngageInitialClosedBuilder', 'EngageInitialOpenBuilder'):
        lead = getattr(nc, key)
        if lead is None:
            continue
        mode = lead.EngRetType
        helix = mode == modes.Helical
        if not helix and mode not in (modes.RampOnShape, modes.ZigzagRamp):
            continue
        angle = lead.HelicalRampAngleBuilder.Value if helix else lead.RampAngle
        if not math.isfinite(angle) or not 0. < angle < 90.:
            raise Unsupported('Invalid NX milling entry angle: ' + key)
        if configure and angle > _MILL_ENTRY_MAX_DEG:
            if helix:
                _core._value(lead, 'HelicalRampAngleBuilder', _MILL_ENTRY_TARGET_DEG)
            else:
                lead.RampAngle = _MILL_ENTRY_TARGET_DEG
            angle = lead.HelicalRampAngleBuilder.Value if helix else lead.RampAngle
            _assert_numbers([angle], [_MILL_ENTRY_TARGET_DEG], key + ' ramp angle')
        if angle > _MILL_ENTRY_MAX_DEG:
            raise Unsupported('NX milling entry exceeds shop limit: ' + key)


def _configure_common(b, body, nx, c, direction, clearance, contour=False):
    cam = nx.CAM
    _core._geometry_binding(b, "PartGeometry", [body])
    b.ToolAxisFix.ToolAxisType = cam.ToolAxisFixed.Types.Fixed
    b.ToolAxisFix.Vector = direction
    b.FeedsBuilder.SpindleRpmToggle = 1
    _core._value(b.FeedsBuilder, "SpindleRpmBuilder", c["spindle_rpm"])
    for key, value in _feeds(c).items():
        getattr(b.FeedsBuilder, key).Unit = cam.FeedRateUnit.PerMinute
        _core._value(b.FeedsBuilder, key, value)
    tol = b.CutParameters.Tolerances
    tol.InheritanceStatus = False
    tol.Value0 = c["tolerance"]
    tol.Value1 = c["tolerance"]
    nc = b.NonCuttingBuilder
    nc.ClearanceBuilder.ClearanceType = cam.NcmClearanceBuilder.ClearanceTypes.Plane
    nc.ClearanceBuilder.PlaneXform = clearance
    nc.InitialType = cam.NcmPlanarBuilder.InitialTypes.Clearance
    nc.FinalType = cam.NcmPlanarBuilder.FinalTypes.Clearance
    if not contour:
        nc.TransferBetweenLevelsType = cam.NcmPlanarBuilder.TransferBetweenLevelsTypes.Clearance
    else:
        nc.TransferBetweenRegionsBuilder.Type = cam.NcmTransfer.TransferTypes.Clearance
        nc.CollisionCheck = True
    nc.TransferWithinLevelsType = cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance
    _planar_mill_ramps(nc, cam, configure=True)


def _configure_contour(b, spec, selected, body, nx, c, direction, clearance, top):
    cam = nx.CAM
    _configure_common(b, body, nx, c, direction, clearance, contour=True)
    if selected:
        _core._geometry(b, "CutAreaGeometry", selected, 0., c["tolerance"])
    elif _core._tags(b.CutAreaGeometry):
        raise Unsupported("CAVITY_MILL template contains a preselected cut area")
    cp = b.CutParameters
    cp.FloorSameAsPartStock = False
    # UF265 is part side stock. UF376 is an initial-minus-final stock offset,
    # and is not valid on the parent's CAVITY_MILL operation.
    for key in ("PartStock", "WallStock", "FloorStock"):
        value=spec.get('source_floor_stock' if key=='FloorStock' else 'source_side_stock',spec['stock'])
        _core._length_value(cp, key, value, cam)
    _core._length_value(b, "DepthPerCut", spec["stepdown"], cam)
    if spec["kind"] == "rough":
        source_step = _source_stepover(spec)
        if _native_strategy.step_configure(b,spec,nx,sys.modules[__name__]):
            pass
        elif source_step is not None:
            b.BndStepover.StepoverType = cam.StepoverBuilder.StepoverTypes.PercentToolFlat
            _core._value(b.BndStepover, 'PercentToolFlatBuilder', source_step['source_value'])
        else:
            b.BndStepover.StepoverType = cam.StepoverBuilder.StepoverTypes.Constant
            _core._length_value(b.BndStepover, "DistanceBuilder", c["stepover"], cam, True)
    levels = b.CutLevel
    levels.RangeType = cam.CutLevel.RangeTypes.Automatic
    levels.CutLevelType = cam.CutLevel.Types.Constant
    levels.SetTopGeometry(top)
    # UF5402 top-off is only available for Single ranges, not Automatic.
    levels.TopOffCriticalDepths = False
    _core._length_value(levels, "DistanceBelow", 0., cam, True)
    levels.GlobalDepthPerCut.StepoverType = cam.StepoverBuilder.StepoverTypes.Constant
    _core._length_value(levels.GlobalDepthPerCut, "DistanceBuilder", spec["stepdown"], cam, True)
    if spec["kind"] == "rough":
        b.CutPattern.CutPattern = cam.CutPatternBuilder.Types.FollowPeriphery
    else:
        b.CutPattern.CutPattern = cam.CutPatternBuilder.Types.Profile
        cp.SteepContainment.Type = cam.SteepContainment.Types.SteepOnly
        _core._value(cp.SteepContainment, "Angle", c["steep_angle"])


def _contour_transfer(op, spec, uf, configure=False):
    """Official uf_param_indices.h, not a normalization of an unsafe enum.

    304=1: retract to clearance plane during transfer moves.
    350=0: ZLEVEL consecutive levels use that transfer method (not direct/ramp).
    Cavity's legacy TransferBetweenLevelsType normalized 2->0 in parent v1;
    its getter alone is not evidence of the active contour transfer method.
    """
    expected = {304: 1}
    if spec["kind"] == "steep_finish":
        expected[350] = 0
    if configure:
        for index, value in expected.items():
            uf.Param.SetIntValue(op.Tag, index, value)
    actual = {str(i): int(uf.Param.AskIntValue(op.Tag, i)) for i in expected}
    for index, value in expected.items():
        _assert_equal(actual[str(index)], value, "UF contour transfer parameter %d" % index)
    return dict(parameters=actual, source="NX2412 UGOPEN/uf_param_indices.h",
                transfer="clearance_plane", clsf_motion_verified=False)


def _operation_readback(b, spec, body, nx, c, clearance_origin):
    cam = nx.CAM
    spec['thread_stock_readback']=_hole_intents.read_stock(b,spec,body,sys.modules[__name__])
    if spec["kind"] != "floor_finish":
        _assert_equal(_core._tags(b.CutAreaGeometry), sorted(spec["face_tags"]), "cut area faces")
    _assert_equal(b.ToolAxisFix.ToolAxisType, cam.ToolAxisFixed.Types.Fixed, "fixed axis type")
    _assert_numbers(_xyz(b.ToolAxisFix.Vector.Vector), [0., 0., 1.], "tool axis")
    feed_values = {}
    _assert_equal(int(b.FeedsBuilder.SpindleRpmToggle), 1, "spindle toggle")
    _assert_numbers([float(b.FeedsBuilder.SpindleRpmBuilder.Value)], [c["spindle_rpm"]], "RPM")
    for key, value in _feeds(c).items():
        item = getattr(b.FeedsBuilder, key)
        _assert_numbers([float(item.Value)], [value], key)
        _assert_equal(item.Unit, cam.FeedRateUnit.PerMinute, key+" unit")
        feed_values[key] = float(item.Value)
    tol = b.CutParameters.Tolerances
    _assert_equal(bool(tol.InheritanceStatus), False, "tolerance inheritance")
    _assert_numbers([float(tol.Value0), float(tol.Value1)], [c["tolerance"]]*2, "tolerances")
    nc = b.NonCuttingBuilder
    _planar_mill_ramps(nc, cam)
    _assert_equal(nc.ClearanceBuilder.ClearanceType, cam.NcmClearanceBuilder.ClearanceTypes.Plane, "clearance type")
    _assert_numbers(_xyz(nc.ClearanceBuilder.PlaneXform.Origin), clearance_origin, "clearance plane")
    _assert_numbers(_xyz(nc.ClearanceBuilder.PlaneXform.Normal), [0., 0., 1.], "clearance normal")
    spec["ncm_diagnostics"] = dict(between_levels=str(nc.TransferBetweenLevelsType),
                                   within_levels=str(nc.TransferWithinLevelsType))
    for key, expected in (("InitialType", cam.NcmPlanarBuilder.InitialTypes.Clearance),
                          ("FinalType", cam.NcmPlanarBuilder.FinalTypes.Clearance),
                          ("TransferWithinLevelsType", cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance)):
        _assert_equal(getattr(nc, key), expected, key)
    # All three volume-based templates use the modern region transfer control.
    # Legacy between-level getter is diagnostic; UF304 is independently checked.
    _assert_equal(nc.TransferBetweenRegionsBuilder.Type, cam.NcmTransfer.TransferTypes.Clearance, "milling region transfer")
    _assert_equal(bool(nc.CollisionCheck), True, "milling noncutting collision check")
    depth = c["depth_per_cut"] if spec["kind"] == "floor_finish" else spec["stepdown"]
    stock = 0. if spec["kind"] == "floor_finish" else spec["stock"]
    lengths = {}
    for key, value, intent in (("DepthPerCut", depth, False),
                               ("CutParameters.PartStockOffset" if spec["kind"] == "floor_finish" else "CutParameters.PartStock", stock, False), ("CutParameters.WallStock", stock, False),
                               ("CutParameters.FloorStock", stock, False)):
        if key != "DepthPerCut" or spec["kind"] != "floor_finish":
            if 'Stock' in key and (spec['kind']=='rough' or spec.get('frame_source_step')):
                value=spec.get('source_floor_stock' if key.endswith('FloorStock') else 'source_side_stock',value)
            lengths[key] = _core._length_readback(b, key, value, cam, intent)
    if spec.get('source_native_stepover') is not None:
        lengths['OriginalStepover']=_native_strategy.step_readback(b,spec,nx,sys.modules[__name__])
    elif _source_stepover(spec) is not None:
        source_step = _source_stepover(spec)
        _assert_equal(b.BndStepover.StepoverType, cam.StepoverBuilder.StepoverTypes.PercentToolFlat, 'original stepover mode')
        value = b.BndStepover.PercentToolFlatBuilder
        _assert_numbers([float(value.Value)], [source_step['source_value']], 'original stepover percent')
        _assert_equal(bool(value.InheritanceStatus), False, 'original percent explicit value')
        _assert_numbers([c['stepover']], [source_step['effective_distance_mm']], 'original percent effective distance')
        lengths['BndStepover.PercentToolFlatBuilder'] = dict(value=float(value.Value),
            required_units='percent_tool_flat', inherited=False,
            effective_distance_mm=source_step['effective_distance_mm'])
    elif spec["kind"] != "steep_finish":
        lengths["BndStepover.DistanceBuilder"] = _core._length_readback(b, "BndStepover.DistanceBuilder", c["stepover"], cam, True)
        _assert_equal(b.BndStepover.StepoverType, cam.StepoverBuilder.StepoverTypes.Constant, "stepover mode")
    _assert_equal(bool(b.CutParameters.FloorSameAsPartStock), False, "floor stock independence")
    pattern = "ZigZag" if spec["kind"] == "floor_finish" else "FollowPeriphery" if spec["kind"] == "rough" else "Profile"
    _assert_equal(b.CutPattern.CutPattern, getattr(cam.CutPatternBuilder.Types, pattern), "cut pattern")
    rec = dict(part_body_tags=[int(body.Tag)],part_geometry_tags=_core._tags(b.PartGeometry),
               part_geometry_representation=spec['thread_stock_readback']['geometry_representation'],
               cut_area_face_tags=_core._tags(b.CutAreaGeometry) if spec["kind"] != "floor_finish" else [],
               tool_axis=[0., 0., 1.], length_parameters=lengths, feeds=feed_values,
               spindle_rpm=float(b.FeedsBuilder.SpindleRpmBuilder.Value), tolerance_mm=c["tolerance"],
               clearance_origin_abs=list(clearance_origin), cut_pattern=pattern)
    if spec["kind"] == "floor_finish":
        _assert_numbers(_xyz(b.Geometry.FloorPlane.Origin), [0., 0., spec["floor_z"]], "floor plane")
        _assert_numbers(_xyz(b.Geometry.FloorPlane.Normal), [0., 0., 1.], "floor normal")
        _assert_equal(bool(b.Geometry.AutoWallSelection), False, "automatic walls")
        rec["floor_abs_z"] = spec["floor_z"]
        spec["floor_boundary_last_diagnostic"] = diagnose_floor_builder(b)
        rec["part_boundary"] = _floor_boundary_readback(b.PartBoundary, spec, cam, intent_key="floor_part_boundary_intent")
        rec["blank_boundary"] = _floor_boundary_readback(b.BlankBoundary, spec, cam, intent_key="floor_blank_boundary_intent")
        rec["floor_levels"] = _floor_levels(b, nx, c, configure=False)
        rec["single_level_path_verified"] = False
    else:
        levels = b.CutLevel
        _assert_equal(levels.RangeType, cam.CutLevel.RangeTypes.Automatic, "cut range mode")
        _assert_equal(levels.CutLevelType, cam.CutLevel.Types.Constant, "cut level mode")
        _assert_equal(bool(levels.TopOffCriticalDepths), False, "top-off disabled for Automatic range (UF5402 Single only)")
        _assert_equal(levels.GlobalDepthPerCut.StepoverType, cam.StepoverBuilder.StepoverTypes.Constant, "global cut step mode")
        lengths["CutLevel.GlobalDepthPerCut.DistanceBuilder"] = _core._length_readback(levels.GlobalDepthPerCut, "DistanceBuilder", depth, cam, True)
        lengths["CutLevel.DistanceBelow"] = _zero_distance_below(levels.DistanceBelow, cam)
        rec["top_zc_diagnostic"] = float(levels.TopZc)
        if spec["kind"] == "steep_finish":
            rec["lateral_stepover_diagnostic"] = dict(value=float(b.BndStepover.DistanceBuilder.Value),
                intent=str(b.BndStepover.DistanceBuilder.Intent), mode=str(b.BndStepover.StepoverType),
                requested=False, reason="ZLEVEL Profile is controlled by vertical CutLevel/UF342, not roughing lateral stepover")
            _assert_equal(b.CutParameters.SteepContainment.Type, cam.SteepContainment.Types.SteepOnly, "steep containment")
            _assert_numbers([float(b.CutParameters.SteepContainment.Angle.Value)], [c["steep_angle"]], "steep angle")
            rec["steep_angle_degrees"] = c["steep_angle"]
    if not b.Validate():
        raise Unsupported("Committed operation Validate returned false")
    return rec


def _owned_new(obj, part, before_tags):
    if obj is None or not int(obj.Tag) or int(obj.Tag) in before_tags or int(obj.OwningPart.Tag) != int(part.Tag):
        raise Unsupported("Created CAM object is not fresh and owned by target part")


def _next_tool_number(reserved):
    candidate=1
    while candidate in reserved:candidate+=1
    reserved.add(candidate)
    return candidate


def _reserved_tool_numbers(setup,nx,uf,exclude=()):
    # A new tool receives T=H=D. Different T/H/D on older tools must stay untouched.
    return {int(uf.Param.AskIntValue(t.Tag,field)) for t in setup.CAMGroupCollection
            if isinstance(t,nx.CAM.Tool) and int(t.Tag) not in exclude for field in (1038,1040,1041)}


def _finish_new_tool_registers(tool,number,uf):
    if number<=0 or any(uf.Param.AskIntValue(tool.Tag,k)!=number for k in (1038,1040)):
        raise Unsupported('New tool T/H readback differs from allocated number')
    if uf.Param.AskIntValue(tool.Tag,1041)!=number:
        uf.Param.SetIntValue(tool.Tag,1041,number)
    if any(uf.Param.AskIntValue(tool.Tag,k)!=number for k in (1038,1040,1041)):
        raise Unsupported('New tool T/H/D verification failed')


def _context_clearance(analysis,config):
    bound=(config.get('setup_binding') or {}).get('clearance')
    return copy.deepcopy(bound) if bound else dict(
        origin=[0.,0.,analysis['bounds'][5]+config['stock_top']+config['clearance']],
        normal=[0.,0.,1.])


def _create_context(part, nx, result):
    """All mutations are called only inside generate's visible Undo mark."""
    cam, c, a = nx.CAM, result["config"], result["analysis"]
    body = next(b for b in part.Bodies if int(b.Tag) == a["body_tag"])
    try:
        setup = part.CAMSetup
    except nx.NXException:
        setup = None
    if setup is None or int(setup.Tag) == 0:
        setup = part.CreateCamSetup("mill_contour")
    if c.get("setup_binding"):_setup.validate_current(part,nx,c["setup_binding"])
    groups = setup.CAMGroupCollection
    old_tags = {int(x.Tag) for x in groups} | {int(x.Tag) for x in setup.CAMOperationCollection}
    names = {str(x.Name) for x in groups} | {str(x.Name) for x in setup.CAMOperationCollection}
    suffixes = ["PROGRAM", "METHOD", "MCS", "WORKPIECE", "TOOL"]
    needed = [c["name_prefix"]+"_"+x for x in suffixes] + [s["name"] for s in result["operations"]]
    if any(s["kind"] == "shallow_finish" for s in result["operations"]):
        needed.append(c["name_prefix"]+"_BALL_TOOL")
    if c.get('rough_tool') is not None:
        needed.append(c["name_prefix"]+"_ROUGH_TOOL")
    if set(needed) & names:
        raise Unsupported("Names already exist; use fresh name_prefix: " + str(sorted(set(needed) & names)))

    def group(method, parent, subtype, suffix):
        obj = getattr(groups, method)(parent, "mill_planar", subtype,
              cam.NCGroupCollection.UseDefaultName.FalseValue, c["name_prefix"]+"_"+suffix)
        _owned_new(obj, part, old_tags)
        setup.SetTemplateStatus([obj], False, False)
        result["created"].append(dict(name=str(obj.Name), tag=int(obj.Tag), kind=subtype))
        return obj

    program = group("CreateProgram", setup.GetRoot(cam.CAMSetup.View.ProgramOrder), "PROGRAM", "PROGRAM")
    method = group("CreateMethod", setup.GetRoot(cam.CAMSetup.View.MachineMethod), "MILL_METHOD", "METHOD")
    mcs = group("CreateGeometry", setup.GetRoot(cam.CAMSetup.View.Geometry), "MCS", "MCS")
    wp = group("CreateGeometry", mcs, "WORKPIECE", "WORKPIECE")
    tool = group("CreateTool", setup.GetRoot(cam.CAMSetup.View.MachineTool), "MILL", "TOOL")
    if c.get("mcs_origin") is not None: result["mcs"]["origin"]=list(c["mcs_origin"])
    cs = part.CoordinateSystems.CreateCoordinateSystem(nx.Point3d(*result["mcs"]["origin"]), nx.Vector3d(1., 0., 0.), nx.Vector3d(0., 1., 0.))
    with _core._builder(groups.CreateMillOrientGeomBuilder(mcs)) as b:
        b.McsLocationMode = cam.OrientGeomBuilder.McsLocationModes.Specify
        b.Mcs, b.Rcs, b.LinkRcsToMcs = cs, cs, True
        b.FixtureOffsetBuilder.Value = c.get('fixture_offset',1)
        b.SetCsysPurposeMode(cam.OrientGeomBuilder.CsysPurposeModes.Main)
        b.SetToolAxisMode(cam.OrientGeomBuilder.ToolAxisModes.PositiveZOfMcs)
        bound_clearance=_context_clearance(a,c)
        if bound_clearance:
            pl=part.Planes.CreatePlane(nx.Point3d(*bound_clearance['origin']),nx.Vector3d(*bound_clearance['normal']),nx.SmartObject.UpdateOption.AfterModeling)
            b.TransferClearanceBuilder.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
            b.TransferClearanceBuilder.PlaneXform=pl
        _core._commit(b)
    offsets = dict(NegativeX=c["stock_side"], PositiveX=c["stock_side"], NegativeY=c["stock_side"],
                   PositiveY=c["stock_side"], NegativeZ=0., PositiveZ=c["stock_top"])
    offsets=_setup.offsets(c.get('setup_binding')) or offsets
    bound_blank=(c.get('setup_binding') or {}).get('blank')
    blank_body=next((x for x in part.Bodies if bound_blank and bound_blank['kind']=='geometry' and int(x.Tag)==bound_blank['body']['tag']),None)
    with _core._builder(groups.CreateMillGeomBuilder(wp)) as b:
        _core._geometry_binding(b, "PartGeometry", [body])
        b.BlankGeometry.BlankDefinitionType = cam.GeometryGroup.BlankDefinitionTypes.AutoBlock
        for axis, val in offsets.items():
            setattr(b.BlankGeometry, "AutoBlockOffset"+axis, val)
        if blank_body:
            b.BlankGeometry.BlankDefinitionType=cam.GeometryGroup.BlankDefinitionTypes.FromGeometry
            _core._geometry_binding(b,"BlankGeometry",[blank_body])
        _core._commit(b)
    number=_next_tool_number(_reserved_tool_numbers(setup,nx,_core._nx()[2],exclude=(int(tool.Tag),))) if c['automatic'] else 1
    tool_fields = dict(TlDiameterBuilder=c["tool_diameter"], TlFluteLnBuilder=c["flute_length"],
                       TlHeightBuilder=c["tool_length"], TlCor1RadBuilder=0., TlShankDiaBuilder=c["tool_diameter"],
                       TlNumFlutesBuilder=4, TlNumberBuilder=number, TlAdjRegBuilder=number)
    with _core._builder(groups.CreateMillToolBuilder(tool)) as b:
        for key, val in tool_fields.items():
            _core._value(b, key, val)
        _core._commit(b)
    if c['automatic']:_finish_new_tool_registers(tool,number,_core._nx()[2])
    with _core._builder(groups.CreateMillGeomBuilder(wp)) as b:
        _assert_equal(_core._tags(b.PartGeometry), [a["body_tag"]], "workpiece actual body")
        _assert_equal(b.BlankGeometry.BlankDefinitionType, cam.GeometryGroup.BlankDefinitionTypes.FromGeometry if blank_body else cam.GeometryGroup.BlankDefinitionTypes.AutoBlock, "blank type")
        if blank_body:_assert_equal(_core._tags(b.BlankGeometry),[int(blank_body.Tag)],"actual NX stock body")
        else:
            for axis, val in offsets.items():
                _assert_numbers([float(getattr(b.BlankGeometry, "AutoBlockOffset"+axis))], [val], axis)
    with _core._builder(groups.CreateMillToolBuilder(tool)) as b:
        for key, val in tool_fields.items():
            _assert_numbers([float(getattr(b, key).Value)], [val], key)
    with _core._builder(groups.CreateMillOrientGeomBuilder(mcs)) as b:
        result["mcs_readback"] = {}
        for field in ("Mcs", "Rcs"):
            rec = _core._cs_record(getattr(b, field))
            _assert_numbers(rec["origin"], result["mcs"]["origin"], field+" origin")
            _assert_numbers(rec["matrix"], [1., 0., 0., 0., 1., 0., 0., 0., 1.], field+" axes")
            result["mcs_readback"][field] = rec
        _assert_equal(int(b.FixtureOffsetBuilder.Value), c.get('fixture_offset',1), "fixture offset")
        _assert_equal(bool(b.LinkRcsToMcs), True, "RCS link")
        if bound_clearance:
            cb=b.TransferClearanceBuilder
            _assert_equal(cb.ClearanceType,cam.NcmClearanceBuilder.ClearanceTypes.Plane,'MCS clearance type')
            _assert_numbers(_xyz(cb.PlaneXform.Origin),bound_clearance['origin'],'MCS clearance origin')
            _assert_numbers(_xyz(cb.PlaneXform.Normal),bound_clearance['normal'],'MCS clearance normal')
            result['mcs_readback']['clearance']=copy.deepcopy(bound_clearance)
    result["context_readback"] = dict(workpiece_body_tag=a["body_tag"], blank_offsets=offsets, tool=tool_fields, blank_body_tag=int(blank_body.Tag) if blank_body else None, source_setup=copy.deepcopy(c.get('setup_binding')), bottom_stock_machined=False)
    return setup, body, program, method, tool, wp, old_tags


def _native_generate(setup, ops, nx, uf, result):
    result["generation_results"] = []
    result["generation_attempts"] = []
    active = dict(backend="nxopen", operation_names=[str(op.Name) for op in ops], tags=[int(op.Tag) for op in ops])
    try:
        result["generation_attempts"].append(dict(active))
        generator = setup.CreateToolpathGenerateBuilder(ops)
        items = []
        try:
            generator.GenerationType = nx.CAM.ToolpathGenerateBuilder.Types.Foreground
            items = list(generator.Generate())
            generator.WaitGenerationDone()
            for item in items:
                code = item.GetResult()
                result["generation_results"].append(dict(backend="nxopen", tag=int(item.GetObject().Tag),
                                                          result=int(getattr(code, "value", code))))
        finally:
            for item in items:
                item.Dispose()
            generator.Dispose()
        result["before_uf_readback"] = [_core._raw_path_record(op) for op in ops]
        for op, rec in zip(ops, result["before_uf_readback"]):
            if (not rec["path_exists"] or not math.isfinite(rec["cutting_length_mm"]) or rec["cutting_length_mm"] <= 0
                    or op.GetStatus() == nx.CAM.CAMObject.Status.Regen):
                active = dict(backend="uf_param", name=str(op.Name), tag=int(op.Tag))
                result["generation_attempts"].append(dict(active))
                success = bool(uf.Param.Generate(op.Tag))
                result["generation_results"].append(dict(active, result=success))
        active = dict(backend="native_path_readback", operation_names=[str(op.Name) for op in ops])
        return _native_path_readback(ops, nx, uf)
    except Exception as exc:
        result["generation_failure"] = dict(active, error_type=type(exc).__name__, message=str(exc))
        raise
    finally:
        # Even UF.Generate raising mid-batch must retain the offending op and
        # actual paths of earlier operations, without masking the original error.
        result["diagnostics_before_rollback"] = []
        for op in ops:
            try:
                record = _core._raw_path_record(op)
            except Exception as exc:
                record = dict(name=str(op.Name), tag=int(op.Tag), readback_error=str(exc))
            result["diagnostics_before_rollback"].append(record)


def _native_path_readback(ops, nx, uf):
    records = []
    for op in ops:
        rec = _core._path_record(op)
        if op.GetStatus() == nx.CAM.CAMObject.Status.Regen or not bool(uf.Param.Check(op.Tag)):
            raise Unsupported("Native operation requires regeneration or UF.Param.Check failed: " + str(op.Name))
        rec["native_parameters_valid"] = True
        records.append(rec)
    return records


def _prepare_step_runs(specs, part, nx, c):
    """Create one nonserializable proof context per pair, before creating ops."""
    pairs, runs = {}, {}
    for spec in specs:
        if spec["kind"] == "holes" and spec.get("segment_count") == 2:
            key = (spec["plan_id"], spec["bore_index"])
            pairs.setdefault(key, []).append(spec)
    for (plan_id, _), pair in pairs.items():
        if [s.get("stage_order") for s in pair] != [1, 2]:
            raise Unsupported("Stepped bore must contain ordered pilot and upper")
        pair_config = _operation_config(c,pair[0])
        if _operation_config(c,pair[1]) != pair_config:
            raise Unsupported('Both stages require one identical tool/config proof context')
        run = _holes.begin_step_run(dict(ops=pair, plan_id=plan_id), part, nx, pair_config)
        for spec in pair:
            if spec["name"] in runs:
                raise Unsupported("Duplicate stepped operation name")
            runs[spec["name"]] = run
    return runs


def _operation_config(c, spec):
    """Keep original-strategy values and independent tool dimensions local."""
    if spec.get('auto_config') is not None:
        if not c.get('automatic') or spec.get('auto_tool') is None:
            raise Unsupported('Automatic operation configuration has no automatic planning context')
        return _config(spec['auto_config'],_operation=True)
    row = spec.get('process_strategy')
    effective = c
    if row is not None:
        if spec['kind'] != 'rough' or set(row['values']) != set(_strategy.VALUE_KEYS):
            raise Unsupported('Invalid operation-local strategy values')
        effective = dict(c, **row['values'])
        _config(effective)
    if spec['kind'] == 'rough' and c.get('rough_tool') is not None:
        if row is not None or c['strategy_profile'] is not None:
            raise Unsupported('Independent rough_tool cannot use an original process strategy')
        effective = dict(effective, **{key: c['rough_tool'][key]
                         for key in ('tool_diameter', 'tool_length', 'flute_length')})
    return effective


def _read_operation_parameters(b, spec, body, nx, c, clearance_origin, run=None, uf=None):
    c = _operation_config(c, spec)
    if spec.get('frame_source_step'):
        return _frame_source.readback(b,spec,body,nx,c,clearance_origin,sys.modules[__name__])
    if spec['kind']=='hole_drilling':
        return _cycles.readback(b,spec,body,nx,c,clearance_origin,sys.modules[__name__])
    if spec['kind']=='hole_thread_milling':
        return _threadmill.readback(b,spec,body,nx,c,clearance_origin,sys.modules[__name__])
    if spec["kind"] == "holes":
        kwargs = {"run": run} if run is not None else {}
        return _hole_operation_readback(b, spec, body, nx, c, clearance_origin, **kwargs)
    if spec["kind"] == "floor_finish":
        return _planar_floor_readback(b, spec, body, nx, c, clearance_origin, uf=uf)
    reader = _shallow_readback if spec["kind"] == "shallow_finish" else _operation_readback
    return reader(b, spec, body, nx, c, clearance_origin)


def _post_generation_parameters(setup, op, spec, body, nx, uf, c, clearance_origin, run=None):
    if spec.get('frame_source_step'):_frame_source.require_backend(spec)
    _assert_equal(tuple(setup.GetTemplateStatus(op)), (False, False), "generated template flags")
    if spec["kind"] in ("rough", "steep_finish"):
        spec["post_generation_transfer_readback"] = _contour_transfer(op, spec, uf)
        spec["post_generation_cut_parameters"] = _contour_cut_readback(op, spec, uf)
    elif spec["kind"] == "shallow_finish":
        spec["post_generation_surface_native_controls"] = _shallow_native_controls(op, uf)
    elif spec["kind"] == "floor_finish":
        spec["post_generation_floor_native_controls"] = _floor_native_controls(op, uf)
    factory = _operation_factory(setup.CAMOperationCollection, spec["kind"])
    with _core._builder(factory(op)) as b:
        return _read_operation_parameters(b, spec, body, nx, c, clearance_origin, run, uf)


def _face_mill_automatic_stock(spec):
    values=spec.get("post_generation_readback",{}).get("doubles",{})
    floor=values.get(264,values.get("264"))
    # A named tool alone does not prove this is the top-facing operation.
    return (spec.get("shape_template",{}).get("process_type")==101
            and 265 not in values and "265" not in values
            and isinstance(floor,(float,int)) and math.isfinite(floor) and floor>=0)


def _finalize_floor_coverage(result, ops, runs, body, part, nx):
    """No old operation or receipt can discharge a current floor request."""
    specs = {s["name"]: s for s in result["operations"]}
    native_ops = {str(op.Name): op for op in ops}
    faces = {int(f.Tag): f for f in body.GetFaces()}
    verified = result["native_verification"]
    checks = {row["name"]: row for row in verified["operations"]}
    completed = []
    for requested in result["floor_coverage"]:
        rec = copy.deepcopy(requested)
        upper, pilot = specs[rec["covered_by"]], specs[rec["pilot"]]
        run = runs.get(upper["name"])
        if (run is None or run is not runs.get(pilot["name"]) or run.part is not part or run.nx is not nx
                or run.next_stage != 3 or set(run.records) != {1, 2}):
            raise Unsupported("Shoulder cleanup requires both recorded stages from this live run")
        for spec, order in ((pilot, 1), (upper, 2)):
            op, evidence = native_ops[spec["name"]], run.records[order]
            if (spec["plan_id"] != rec["plan_id"] or spec["bore_index"] != rec["bore_index"]
                    or int(run.bound[order].Tag) != int(op.Tag) or int(op.OwningPart.Tag) != int(part.Tag)
                    or evidence != spec.get("step_generation_evidence")
                    or evidence["plan_id"] != rec["plan_id"] or evidence["part_tag"] != int(part.Tag)
                    or evidence["body_tag"] != int(body.Tag) or evidence["path"]["tag"] != int(op.Tag)):
                raise Unsupported("Shoulder cleanup evidence is not bound to this transaction's actual operation")
            check = checks.get(spec["name"], {})
            if (check.get("tag") != int(op.Tag) or check.get("gouge_count") != 0
                    or check.get("gouge_check_passed") is not True or check.get("path_unchanged") is not True
                    or check.get("native_path_valid_after") is not True):
                raise Unsupported("Shoulder pilot/upper must both pass this transaction's native gouge check")
        # Final committed reader was opened after all generation. It also rechecks
        # the actual pilot's feature, tool, parents, program order and path.
        rb = upper["post_generation_readback"]
        if (rb.get("cleanup_passes") is not True or rb.get("is_blind") is not True
                or rb.get("active_machining_area") != "FACES_CYLINDER_1"
                or sorted(rb.get("shoulder_face_tags", [])) != rec["face_tags"]):
            raise Unsupported("Upper cleanup must bind the exact requested native shoulder face")
        _assert_numbers([rb["effective_bottom_z"], rb["bottom_stock_mm"]], [rec["floor_z"], 0.], "shoulder cleanup floor")
        _assert_numbers(rb["feature_coordinate_system"]["origin"][:2], rec["center_xy"], "shoulder cleanup center")
        _assert_numbers([rb["diameter_mm"]], [2*rec["target_radial_interval_mm"][1]], "shoulder cleanup diameter")
        if upper.get('auto_tool'):
            binding=upper.get('auto_tool_native_binding',{})
            if binding.get('verified') is not True:
                raise Unsupported('Automatic shoulder needs final native tool binding')
            tool_d=binding['parameters']['1000']
            _assert_numbers([binding['parameters']['1005']],[0.],'automatic shoulder flat radius')
            outer=rec['target_radial_interval_mm'][1]
            actual_sweep=[max(0.,outer-tool_d),outer]
            _assert_numbers(rec['ideal_cleanup_sweep_mm'],actual_sweep,'automatic shoulder actual tool sweep')
            if actual_sweep[0]+upper['auto_config']['tolerance']>rec['target_radial_interval_mm'][0]:
                raise Unsupported('Actual automatic tool cannot sweep requested shoulder')
            rec.update(tool_diameter_mm=tool_d,tool_tag=binding['tool_tag'])
        face = faces[rec["face_tags"][0]]
        if int(face.OwningPart.Tag) != int(part.Tag) or int(face.GetBody().Tag) != rec["part_body_tag"]:
            raise Unsupported("Shoulder face changed owner/body")
        actual_edges = {int(edge.Tag): edge for edge in face.GetEdges()}
        _assert_equal(sorted(actual_edges), sorted(rec["inner_edge_tags"]+rec["outer_edge_tags"]), "shoulder exact two-edge topology")
        for tags, cylinder_tag in ((rec["outer_edge_tags"], rec["upper_cylinder_tag"]),
                                   (rec["inner_edge_tags"], rec["lower_cylinder_tag"])):
            for tag in tags:
                edge = actual_edges[tag]
                adjacent = sorted(int(f.Tag) for f in edge.GetFaces())
                _assert_equal(adjacent, sorted([int(face.Tag), cylinder_tag]), "shoulder edge actual adjacent faces")
        rec.update(status="satisfied_by_same_run_cleanup", satisfied=True,
                   upper_operation_tag=int(native_ops[upper["name"]].Tag),
                   pilot_operation_tag=int(native_ops[pilot["name"]].Tag),
                   native_gouge_check=True, cleanup_passes=True)
        completed.append(rec)
    return completed


def generate(part, config=None):
    if _sequence.bounded_request(config) and config.get('execute') is True:
        return _sequence.execute_with_plan_undo(part,config,sys.modules[__name__])
    return _generate_impl(part,config)


def _generate_impl(part, config=None, *, _transaction=None):
    """Atomic native CAM generation; unimplemented tasks remain explicit in receipt."""
    result = _plan_dispatch(part,config) if _transaction is not None else plan(part, config)
    result.update(action="generate", created=[], readback=[], rolled_back=False,
                  implemented_operations_verified=False,
                  verification=dict(committed_parameters=False, native_nonzero_cutting_paths=False,
                                    native_gouge_check=False,
                                    clsf_geometry=False, production_accepted=False))
    if _transaction is not None:result['transaction_source_hashes_before']=_transaction['source_hashes']
    if not result["ok"]:
        return result
    c = result["config"]
    if result.get('queue_edit_applied',{}).get('empty_queue') is True:
        try:result['queue_edit_empty_verification']=_frame_source.require_empty_queue(result)
        except Exception as exc:
            result.update(ok=False,status='rejected');_core._failure(result,exc)
        return result
    if not c["execute"]:
        result["status"] = "dry_run"
        return result
    result["ok"] = False
    if not result["operations"]:
        result.update(status="unsupported", errors=[dict(type="Unsupported", message="No executable operations in request")])
        return result
    mark = _transaction['mark'] if _transaction is not None else None
    prior_sequence_state = _transaction['before'] if _transaction is not None else None
    if _transaction is not None:nx,session,uf=_transaction['native']
    try:
        if result.get('frame_source_program'):_frame_source.require_executable(result)
        nx, session, uf = _core._nx()
        before_bodies = {int(x.Tag) for x in part.Bodies}
        before_curves = {int(x.Tag) for x in part.Curves}
        if result.get('hole_sequences'):
            result['hole_sequence_source_hashes_before']=_sequence.source_hashes()
        _sequence.assert_sources(result)
        def sequence_fresh():
            import xc_native_features,xc_feature_recognition
            captured=_analyze_config(part,c)
            if not captured['ok']:raise Unsupported('Fresh hole-sequence capture failed')
            current=captured['analysis']
            current['bodies']=[row for row in current['bodies'] if row['tag'] in before_bodies]
            selected_body=next(x for x in part.Bodies if int(x.Tag)==result['analysis']['body_tag'])
            xc_native_features.enrich(selected_body,current)
            current,measurement=_protection.normalize_repeat_volume(result['analysis'],current)
            receipt=_sequence.replay(result,part,current,xc_feature_recognition.recognize_extended(current))
            receipt['repeated_volume']=measurement
            return receipt
        def source_frame_fresh():
            import xc_native_features,xc_feature_recognition
            capture=_analyze_config(part,c)
            if not capture['ok']:raise Unsupported('Fresh source-frame capture failed')
            current=capture['analysis'];current['bodies']=[r for r in current['bodies'] if r['tag'] in before_bodies]
            selected_body=next(x for x in part.Bodies if int(x.Tag)==result['analysis']['body_tag'])
            xc_native_features.enrich(selected_body,current)
            current,measurement=_protection.normalize_repeat_volume(result['analysis'],current)
            proof=_frame_source.replay(result,current,xc_feature_recognition.recognize_extended(current),sys.modules[__name__])
            proof['repeated_volume']=measurement
            return proof
        if result.get('frame_source_program'):
            result['frame_source_preflight']=source_frame_fresh()
        if result.get('feature_decomposition'):
            import xc_native_features,xc_feature_decomposition
            result['stage']='fresh_decomposition'
            capture=_analyze_config(part,c)
            if not capture['ok']:raise Unsupported('Fresh decomposition capture failed')
            selected_body=next(x for x in part.Bodies if int(x.Tag)==result['analysis']['body_tag'])
            xc_native_features.enrich(selected_body,capture['analysis'])
            normalized,measurement=_protection.normalize_repeat_volume(result['analysis'],capture['analysis'])
            xc_feature_decomposition.assert_current(result['feature_decomposition'],normalized)
            result['decomposition_preflight']=dict(fresh_native_capture=True,exact_replay=True,
                repeated_volume=measurement,virtual_regions_created=False)
        protection=result.get('face_protection')
        protected_intents=copy.deepcopy(result['operations']) if protection else None
        protected_analysis=copy.deepcopy(result['analysis']) if protection else None
        protection_bound={}
        if result.get('hole_sequences'):
            result['hole_sequence_preflight']=sequence_fresh()
            result['hole_sequence_template_preflight']=_sequence.preflight_templates(result,session)
            if prior_sequence_state is None:prior_sequence_state=_sequence.snapshot(part,session,nx,uf,sys.modules[__name__])
            result['hole_sequence_prior_state']=copy.deepcopy(prior_sequence_state)
        if mark is None:mark = session.SetUndoMark(nx.Session.MarkVisibility.Visible, "Independent complex CAM")
        result["stage"] = "context"
        if not session.IsCamSessionInitialized():
            session.CreateCamSession()
        setup, body, program, method, tool, wp, old_tags = _create_context(part, nx, result)
        if result.get('hole_sequences'):
            result['stage']='hole_sequence_template_registration'
            result['hole_sequence_template_registration']=_sequence.register_templates(result,session,nx)
        countersink_recapture=any(s.get('auto_tool',{}).get('family')=='countersink' for s in result['operations'])
        if countersink_recapture:
            _core._blank_owned_generated_geometry(part,nx,uf,result,before_bodies,before_curves)
        def protection_fresh():
            # NX may create auxiliary blank bodies during generation. Hide only
            # bodies created by this transaction, keeping all original bodies in
            # the snapshot. The real part body is always recaptured from NX.
            import xc_native_features,xc_feature_recognition
            _core._blank_owned_generated_geometry(part,nx,uf,result,before_bodies,before_curves)
            current=_analyze_config(part,c)
            if not current['ok']:raise Unsupported('Fresh protected geometry capture failed: '+str(current['errors']))
            analysis=current['analysis']
            analysis['bodies']=[r for r in analysis['bodies'] if r['tag'] in before_bodies]
            xc_native_features.enrich(body,analysis)
            try:
                analysis,measurement=_protection.normalize_repeat_volume(protected_analysis,analysis)
                result.setdefault('protection_repeat_measurements',[]).append(measurement)
            except Exception:
                result['protection_failed_capture']=analysis
                raise
            fresh=dict(analysis=analysis,graph=xc_feature_recognition.recognize_extended(analysis),
                operations=protected_intents,face_policy=c['face_policy'])
            try:_protection.replay(protection,**fresh)
            except Exception:
                result['protection_failed_capture']=analysis
                raise
            return fresh
        def protection_native(op,tool):
            return dict(part=part,body=body,operation_object=op,tool_object=tool,
                machine_tool_view=nx.CAM.CAMSetup.View.MachineTool,geometry_view=nx.CAM.CAMSetup.View.Geometry,
                ask_tool_double=uf.Param.AskDoubleValue)
        if c['template_profile'] == 'ms_frame_v1' or any(s['kind']==_shape.AUTOMATIC_KIND for s in result['operations']):
            result['template_registration'] = _templates.register(session, nx, result['operations'])
        ball_tool = (_create_ball_tool(part, setup, nx, c, result)
                     if not c['automatic'] and any(s["kind"] == "shallow_finish" for s in result["operations"]) else None)
        auto_tools = _create_auto_tools(part,setup,nx,c,result) if c['automatic'] else {}
        cycle_method=None
        if any(s['kind'] in ('hole_drilling',_sequence.KIND) for s in result['operations']):
            subtype='DRILL_METHOD';name=c['name_prefix']+'_DRILL_METHOD'
            if any(x.Name==name for x in setup.CAMGroupCollection):raise Unsupported('Drill method name collision')
            cycle_method=setup.CAMGroupCollection.CreateMethod(setup.GetRoot(nx.CAM.CAMSetup.View.MachineMethod),
                'hole_making',subtype,nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
            _owned_new(cycle_method,part,old_tags);setup.SetTemplateStatus([cycle_method],False,False)
            result['created'].append(dict(name=cycle_method.Name,tag=int(cycle_method.Tag),kind=subtype))
        rough_tool = None
        if c['rough_tool'] is not None:
            result['stage'] = 'rough_tool'
            rough_tool = _create_rough_tool(part, setup, nx, c, result)
        faces = {int(f.Tag): f for f in body.GetFaces()}
        def plane(z):
            return part.Planes.CreatePlane(nx.Point3d(0., 0., z), nx.Vector3d(0., 0., 1.), nx.SmartObject.UpdateOption.WithinModeling)
        top_z = result["analysis"]["bounds"][5]+c["stock_top"]
        clearance_origin = [0., 0., top_z+c["clearance"]]
        step_runs = _prepare_step_runs(result["operations"], part, nx, c)
        sequential = bool(step_runs) or bool(result.get('hole_sequences')) or bool(result.get('frame_source_program'))
        result["generation_mode"] = "sequential_with_step_evidence" if sequential else "batch"
        result['stage']='pre_drill_geometry'
        pre_drill=_hole_intents.solid.create(result['operations'],body,nx,uf)
        ops = [];sequence_groups={};sequence_tools={}
        for spec in result["operations"]:
            operation_config = _operation_config(c, spec)
            run = step_runs.get(spec["name"])
            result["stage"] = spec["name"]+":create"
            if spec['kind']==_sequence.KIND:
                clearance=plane(clearance_origin[2])
                op,entry_tool=_sequence.create_step(result,spec,part=part,setup=setup,program=program,
                    method=cycle_method,geometry=wp,face=faces[spec['face_tags'][0]],clearance_plane=clearance,
                    nx=nx,core=sys.modules[__name__],groups=sequence_groups)
                sequence_tools[spec['id']]=entry_tool;ops.append(op)
                result['stage']=spec['name']+':native_generation'
                diagnostics=spec['native_generation']={}
                try:result['readback'].extend(_native_generate(setup,[op],nx,uf,diagnostics))
                finally:
                    for key in ('generation_results','generation_attempts','before_uf_readback','diagnostics_before_rollback'):
                        result.setdefault(key,[]).extend(diagnostics.get(key,[]))
                    if 'generation_failure' in diagnostics:result['generation_failure']=copy.deepcopy(diagnostics['generation_failure'])
                spec['post_generation_readback']=_sequence.readback(result,spec,part,op,entry_tool,faces[spec['face_tags'][0]])
                continue
            if spec['kind']==_shape.AUTOMATIC_KIND:
                op_tool=auto_tools[spec['auto_tool']['selected_id']]
                op=_shape.create_automatic(part,setup,program,method,op_tool,wp,spec,nx,uf,
                    sys.modules[__name__],clearance_origin)
                _owned_new(op,part,old_tags)
                result['created'].append(dict(name=op.Name,tag=int(op.Tag),kind=spec['kind']))
                ops.append(op)
                if sequential:
                    diagnostics=spec['native_generation']={}
                    try:result['readback'].extend(_native_generate(setup,[op],nx,uf,diagnostics))
                    finally:
                        for key in ('generation_results','generation_attempts','before_uf_readback','diagnostics_before_rollback'):
                            result.setdefault(key,[]).extend(diagnostics.get(key,[]))
                        if 'generation_failure' in diagnostics:result['generation_failure']=copy.deepcopy(diagnostics['generation_failure'])
                continue
            oc = setup.CAMOperationCollection
            op_tool = ball_tool if spec["kind"] == "shallow_finish" else tool
            if spec['kind'] == 'rough' and rough_tool is not None:
                op_tool = rough_tool
            if spec.get('auto_tool') is not None:
                op_tool = auto_tools[spec['auto_tool']['selected_id']]
            op_method=cycle_method if spec['kind']=='hole_drilling' else method
            op = oc.Create(program, op_method, op_tool, wp, spec["template"], spec["subtype"],
                           nx.CAM.OperationCollection.UseDefaultName.FalseValue, spec["name"])
            _owned_new(op, part, old_tags)
            if spec.get('frame_source_step'):_frame_source.prepare(spec,op,nx,uf,sys.modules[__name__])
            else:_native_strategy.prepare(spec,op,nx,uf,sys.modules[__name__])
            operation_config=_operation_config(c,spec)
            if _source_stepover(spec) is not None:
                actual_mode = int(uf.Param.AskIntValue(op.Tag, 270))
                _assert_equal(actual_mode, _source_stepover(spec)['source_mode'], 'fresh original template stepover mode')
                spec['original_template_stepover_mode'] = dict(operation_tag=int(op.Tag),uf270=actual_mode)
            result["created"].append(dict(name=str(op.Name), tag=int(op.Tag), kind=spec["kind"]))
            setup.SetTemplateStatus([op], False, False)
            _assert_equal(tuple(setup.GetTemplateStatus(op)), (False, False), "operation template flags")
            factory = _operation_factory(oc, spec["kind"])
            if protection:
                protection_bound[spec['name']]=_protection.bind_operation(protection,spec['name'],
                    fresh=protection_fresh(),native=protection_native(op,op_tool))
            result["stage"] = spec["name"]+":configure"
            with _core._builder(factory(op)) as b:
                _assert_equal(int(b.GetObject().Tag), int(op.Tag), "builder operation")
                if spec.get('template_source'):
                    spec['template_initial_values'] = _templates.initial_readback(b, spec)
                selected = [faces[t] for t in spec["face_tags"]]
                # NX builders may consume transient Direction/Plane wrappers.
                # Never reuse a prior operation's wrappers; readback compares
                # persisted native objects to numeric intent, not consumed inputs.
                clearance = plane(clearance_origin[2])
                spec["auxiliary_geometry"] = dict(clearance_plane_tag=int(clearance.Tag),
                                                   clearance_origin_abs=list(clearance_origin), tags_are_diagnostic=True)
                if spec["kind"] not in ("holes","hole_drilling","hole_thread_milling","frame_source_chamfer"):
                    direction = part.Directions.CreateDirection(nx.Point3d(0., 0., top_z), nx.Vector3d(0., 0., 1.), nx.SmartObject.UpdateOption.WithinModeling)
                    spec["auxiliary_geometry"]["direction_tag"] = int(direction.Tag)
                if spec.get('frame_source_step'):
                    _frame_source.configure(b,spec,selected,part,nx,operation_config,clearance,op,{int(op.Tag)},sys.modules[__name__])
                elif spec['kind']=='hole_thread_milling':
                    _threadmill.configure(b,spec,selected[0],part,nx,operation_config,clearance,op,{int(op.Tag)},sys.modules[__name__])
                elif spec['kind']=='hole_drilling':
                    _cycles.configure(b,spec,selected[0],part,nx,operation_config,clearance,op,{int(op.Tag)},sys.modules[__name__])
                elif spec["kind"] == "holes":
                    kwargs = {"run": run} if run is not None else {}
                    _holes.configure(b, spec, selected[0], part, nx, operation_config, clearance, op, {int(op.Tag)}, **kwargs)
                elif spec["kind"] == "shallow_finish":
                    _configure_shallow(b, spec, selected, body, nx, operation_config, direction, plane, clearance_origin)
                elif spec["kind"] == "floor_finish":
                    floor = plane(spec["floor_z"])
                    spec["auxiliary_geometry"]["floor_plane_tag"] = int(floor.Tag)
                    _configure_planar_floor(b, spec, body, nx, operation_config, direction, floor, clearance)
                    _configure_floor_boundary(b, spec, selected[0], nx, part, op, {int(op.Tag)}, uf=uf)
                else:
                    top = plane(top_z)
                    spec["auxiliary_geometry"]["top_plane_tag"] = int(top.Tag)
                    _configure_contour(b, spec, selected, body, nx, operation_config, direction, clearance, top)
                if 'thread_stock_strategy' in spec:
                    _hole_intents.solid.bind(b,op,spec,body,pre_drill,nx)
                else:
                    _hole_intents.configure_stock(b,spec,body)
                if protection:
                    spec['protection_configured']=_protection.apply(b,protection,protection_bound[spec['name']],
                        fresh=protection_fresh(),native=protection_native(op,op_tool))
                _core._commit(b)
            if spec.get('open_step'):
                _automatic.open_step.store.write(op,_automatic.open_step.MARK,spec['open_step'],nx)
            _hole_intents.persist_operation(op,spec,body,nx)
            if run is not None:
                result["stage"] = spec["name"]+":machining_area"
                with _core._builder(factory(op)) as b:
                    spec["machining_area_selection"] = _holes.select_machining_area(
                        b, spec, selected[0], part, nx, operation_config, op, {int(op.Tag)}, run)
                    _core._commit(b)
            setup.SetTemplateStatus([op], False, False)
            _assert_equal(tuple(setup.GetTemplateStatus(op)), (False, False), "committed template flags")
            if spec["kind"] in ("rough", "steep_finish"):
                spec["transfer_readback"] = _contour_transfer(op, spec, uf, configure=True)
            elif spec["kind"] == "shallow_finish":
                spec["surface_native_controls"] = _shallow_native_controls(op, uf, configure=True)
            if spec["kind"] in ("rough", "steep_finish"):
                spec["native_cut_parameters"] = _contour_cut_readback(op, spec, uf)
            elif spec["kind"] == "floor_finish":
                spec["floor_native_controls"] = _floor_native_controls(op, uf, configure=True)
            for view, parent in ((nx.CAM.CAMSetup.View.ProgramOrder, program), (nx.CAM.CAMSetup.View.MachineMethod, op_method),
                                 (nx.CAM.CAMSetup.View.MachineTool, op_tool), (nx.CAM.CAMSetup.View.Geometry, wp)):
                _assert_equal(int(op.GetParent(view).Tag), int(parent.Tag), "operation parent")
            result["stage"] = spec["name"]+":readback"
            with _core._builder(factory(op)) as b:
                spec["committed_readback"] = _read_operation_parameters(b, spec, body, nx, c, clearance_origin, run, uf)
                if protection:
                    spec['protection_committed']=_protection.require_committed(b,protection,protection_bound[spec['name']],
                        fresh=protection_fresh(),native=protection_native(op,op_tool))
            ops.append(op)
            if sequential:
                result["stage"] = spec["name"]+":native_generation"
                diagnostics = spec["native_generation"] = {}
                try:
                    result["readback"].extend(_native_generate(setup, [op], nx, uf, diagnostics))
                finally:
                    for key in ("generation_results", "generation_attempts", "before_uf_readback", "diagnostics_before_rollback"):
                        result.setdefault(key, []).extend(diagnostics.get(key, []))
                    if "generation_failure" in diagnostics:
                        result["generation_failure"] = copy.deepcopy(diagnostics["generation_failure"])
                result["stage"] = spec["name"]+":post_generation_readback"
                spec["post_generation_readback"] = _post_generation_parameters(
                    setup, op, spec, body, nx, uf, c, clearance_origin, run)
                if run is not None:
                    result["stage"] = spec["name"]+":record_generated"
                    spec["step_generation_evidence"] = _holes.record_generated(
                        op, spec, selected[0], part, nx, operation_config, run)
                # Only now can the next operation (including upper) be created.
        if not sequential:
            result["stage"] = "native_generation"
            result["readback"] = _native_generate(setup, ops, nx, uf, result)
        # Generation can normalize parameters; do not accept only pre-generation values.
        result["stage"] = "post_generation_readback"
        if countersink_recapture:
            _core._blank_owned_generated_geometry(part,nx,uf,result,before_bodies,before_curves)
        for op, spec in zip(ops, result["operations"]):
            if spec['kind']==_sequence.KIND:
                _assert_equal(tuple(setup.GetTemplateStatus(op)),(False,False),'generated entry template flags')
                entry_tool=sequence_tools[spec['id']]
                spec['post_generation_readback']=_sequence.readback(result,spec,part,op,entry_tool,faces[spec['face_tags'][0]])
                spec['auto_tool_native_binding']=dict(source_id=spec['auto_tool']['source_id'],
                    tool_tag=int(entry_tool.Tag),parameters=spec['post_generation_readback']['tool']['uf_values'],verified=True)
                if spec.get('tool_assembly'):
                    spec['assembly_postread']=_assembly.readback(setup,entry_tool,spec,sys.modules[__name__])
                continue
            if spec['kind']==_shape.AUTOMATIC_KIND:
                spec['post_generation_readback']=_shape.read_automatic(op,spec,setup,nx,uf)
            else:
                spec["post_generation_readback"] = _post_generation_parameters(
                    setup, op, spec, body, nx, uf, c, clearance_origin, step_runs.get(spec["name"]))
            if spec.get('thread_stock_strategy'):
                guard_read=spec['thread_stock_readback']
                _assert_equal(guard_read['target_body_tag'],int(pre_drill.Tag),'pre-drill target')
                _assert_equal(op.GetStringUserAttribute(_hole_intents.solid.OWNER,-1),guard_read['guard_id'],'pre-drill owner')
            if spec.get('auto_tool') is not None:
                spec['auto_tool_native_binding'] = _read_auto_tool_binding(
                    op,auto_tools[spec['auto_tool']['selected_id']],spec,nx,uf)
                if spec.get('tool_assembly'):
                    spec['assembly_postread']=_assembly.readback(setup,auto_tools[spec['auto_tool']['selected_id']],spec,sys.modules[__name__])
        if sequential:
            # Read-only final audit: never batch-regenerate a recorded pilot.
            result["stage"] = "final_native_path_readback"
            result["readback"] = _native_path_readback(ops, nx, uf)
        result["stage"] = "native_gouge_verification"
        # Verified face-mill rows have one active (floor) allowance. Keep
        # finished-part mode for the two-stock exterior contour templates.
        exterior_names=[spec['name'] for spec in result['operations']
            if spec['kind']==_shape.AUTOMATIC_KIND and not _face_mill_automatic_stock(spec)]
        result["native_verification"] = _verification.verify(part, [str(op.Name) for op in ops], execute=True,
            **({'finished_part_names':exterior_names} if exterior_names else {}))
        check_review=_verification.can_retain_for_review(result['native_verification'])
        if (not check_review and (result["native_verification"].get("ok") is not True
                or result["native_verification"].get("native_gouge_check") is not True)):
            raise Unsupported("Native gouge verification failed; see native_verification diagnostics")
        for op,spec in zip(ops,result['operations']):
            if spec['kind']=='hole_drilling':
                result['stage']=spec['name']+':cycle_clsf_verification'
                _cycles.verify_clsf(part,op,spec,sys.modules[__name__])
            elif spec['kind']=='hole_thread_milling':
                result['stage']=spec['name']+':thread_clsf_verification'
                _threadmill.verify_clsf(part,op,spec,sys.modules[__name__])
        if result.get('thread_chains'):
            result['thread_chain_verification']=_hole_intents.finalize(result,[str(op.Name) for op in ops])
        result['holder_verification']=_assembly.verify(part,ops,result['operations'],nx,sys.modules[__name__])
        holder_result=result['holder_verification']
        holder_review=(holder_result.get('review_required') is True and
                       holder_result.get('counts_checked_no_gouges') is True)
        if holder_result['applicable'] and not holder_result['ok'] and not holder_review:
            raise Unsupported('Selected holder collision check failed')
        if result.get('hole_sequences'):
            result['stage']='full_source_chain_clsf_final'
            result['hole_sequence_verification']=_sequence.finalize(result,part,ops,nx,sys.modules[__name__])
        if result.get('frame_source_program'):
            result['stage']='source_frame_clsf_final'
            result['frame_source_verification']=_frame_source.finalize(result,part,ops,nx,sys.modules[__name__])
        if protection:
            import cam_export
            from pathlib import Path
            finals=[]
            for op,spec in zip(ops,result['operations']):
                result['stage']=spec['name']+':protected_sweep_verification'
                export=cam_export.export_clsf(part,[op.Name]);spec['protection_export']=export
                if not export['ok']:raise Unsupported('Protected operation CLSF export failed')
                raw=Path(export['path']).read_bytes()
                fresh=protection_fresh()
                native=protection_native(op,auto_tools[spec['auto_tool']['selected_id']])
                context,_=_protection._bound_context(protection,protection_bound[spec['name']],fresh,native)
                spec['protection_sweep_diagnostic']=_protection.native_policy.verify_clsf_sweep(
                    protection_bound[spec['name']]['contract'],clsf_bytes=raw,**context)
                with _core._builder(_operation_factory(setup.CAMOperationCollection,spec['kind'])(op)) as b:
                    proof=_protection.finalize(b,protection,protection_bound[spec['name']],
                        fresh=fresh,native=native,clsf_bytes=raw,export_receipt=export,gouge_receipt=result['native_verification'])
                    spec['protection_final']=proof;finals.append(proof)
            result['protection_verification']=_protection.finalize_all(protection,finals,fresh=protection_fresh())
        if result["floor_coverage"]:
            result["stage"] = "shoulder_cleanup_coverage"
            result["floor_coverage"] = _finalize_floor_coverage(result, ops, step_runs, body, part, nx)
        _automatic.validate_sources(c.get("automatic_sources"))
        result["stage"] = "owned_stock_visibility"
        _core._blank_owned_generated_geometry(part, nx, uf, result, before_bodies, before_curves)
        _sequence.assert_sources(result)
        if result.get('frame_source_program'):
            result['stage']='source_frame_final_fresh'
            result['frame_source_final_fresh']=source_frame_fresh()
        if result.get('hole_sequences'):
            result['stage']='full_source_chain_final_fresh'
            result['hole_sequence_final_fresh']=sequence_fresh()
            result['hole_sequence_source_hashes_after']=_sequence.source_hashes()
            result['hole_sequence_sources_stable']=result['hole_sequence_source_hashes_before']==result['hole_sequence_source_hashes_after']
        if _transaction is not None:
            result['transaction_source_hashes_after']=_sequence.source_hashes()
            if result['transaction_source_hashes_before']!=result['transaction_source_hashes_after']:
                raise Unsupported('Source modules changed during complete CAM transaction')
        complete = not result["unsupported"]
        review_required=check_review or holder_review
        result.update(ok=complete, status=("generated_review_required" if review_required else "generated") if complete else "partial_unsupported",
                      generation_committed=True,review_required=review_required,
                      scope_complete=complete, implemented_operations_verified=not review_required,
                      undo_mark_id=int(mark), stage="complete")
        result["verification"].update(committed_parameters=True, native_nonzero_cutting_paths=True,
                                      native_gouge_check=not review_required,native_gouge_executed=True,
                                      review_required=review_required)
    except BaseException as exc:
        result["status"] = "failed"
        result["scope_complete"] = False
        if result.get('face_protection'):
            result['protection_verification']=dict(status='failed_transaction',native_verified=False)
        for coverage in result["floor_coverage"]:
            coverage.update(satisfied=False, status="failed_transaction")
        _core._failure(result, exc)
        if result.get('hole_sequences'):
            result['hole_sequence_source_hashes_after']=_sequence.source_hashes()
            result['hole_sequence_sources_stable']=result.get('hole_sequence_source_hashes_before')==result['hole_sequence_source_hashes_after']
        if _transaction is not None or result.get('hole_sequences'):_sequence.release_failed_frames(exc)
        if mark is not None:
            try:
                if _transaction is not None:_transaction['undo_attempted']=True
                session.UndoToMark(mark, None)
                session.DeleteUndoMark(mark, None)
                if prior_sequence_state is not None:
                    after=_sequence.snapshot(part,session,nx,uf,sys.modules[__name__])
                    if _transaction is not None:_transaction['after']=after
                    result['hole_sequence_rollback']=_sequence.assert_restored(prior_sequence_state,after)
                result.update(rolled_back=True, attempted_created=result["created"], created=[], readback=[],
                              diagnostic_tags_stale=True, implemented_operations_verified=False)
            except Exception as undo_exc:
                result["status"] = "failed_state_unknown"
                result["errors"].append(dict(type="RollbackFailed", message=str(undo_exc)))
    return result


def _contour_cut_readback(op, spec, uf):
    doubles = {264: spec.get('source_floor_stock',spec['stock']), 265: spec.get('source_side_stock',spec['stock']), 342: spec["stepdown"]}
    integers = {346: 0, 5400: 0, 5401: 0}  # independent floor, auto range, equal steps
    if _source_stepover(spec) is not None:
        doubles[273] = _source_stepover(spec)['source_value']
        integers[270] = _source_stepover(spec)['source_mode']
    if spec.get('source_native_stepover') is not None:
        w=spec['source_native_stepover'];doubles[w['parameter']]=w['value'];integers[270]=w['mode_value']
    rec = {str(k): float(uf.Param.AskDoubleValue(op.Tag, k)) for k in doubles}
    for key, expected in doubles.items():
        _assert_numbers([rec[str(key)]], [expected], "UF contour mm parameter %d" % key)
    for key, expected in integers.items():
        rec[str(key)] = int(uf.Param.AskIntValue(op.Tag, key))
        _assert_equal(rec[str(key)], expected, "UF contour control %d" % key)
    return rec


def _source_stepover(spec):
    return spec.get('process_strategy', {}).get('tool_process', {}).get('stepover')



def _zero_distance_below(target, cam):
    # Parent contour_commit_diagnostic_v1: NX persists 0 as ToolDep (1).
    # Only exact finite zero is scale-invariant. A nonzero percentage/function
    # cannot pass this gate, even if it happens to match a requested raw number.
    value = float(target.Value)
    if not math.isfinite(value) or value != 0. or target.InheritanceStatus or target.Intent not in (
            cam.ParamValueIntent.PartUnits, cam.ParamValueIntent.ToolDep):
        raise Unsupported("DistanceBelow must be explicit zero in mm or zero percent of tool")
    return dict(value=value, intent=str(target.Intent), effective_mm=0., inherited=False,
                normalization="zero is scale-invariant; nonzero ToolDep rejected")


def _operation_factory(collection, kind):
    if kind=='hole_thread_milling':return collection.CreateThreadMillingBuilder
    if kind=='frame_source_chamfer':return collection.CreatePlanarMillingBuilder
    methods = dict(rough="CreateCavityMillingBuilder", steep_finish="CreateZlevelMillingBuilder",
                   floor_finish="CreatePlanarMillingBuilder", shallow_finish="CreateSurfaceContourBuilder", holes="CreateBuilder",
                   hole_drilling="CreateHoleDrillingBuilder")
    if kind not in methods:
        raise Unsupported("No executable builder route for " + str(kind))
    return getattr(collection, methods[kind])


def diagnose_floor_builder(builder, uf=None, face=None):
    """Read-only JSON diagnostic for a parent's already-open native builder.

    Never creates/commits/resets/generates anything or imports/attaches NX.
    Optional parent-supplied UF session adds native 236/406 values. Exceptions
    from uninitialized placeholder getters are evidence, not empty geometry.
    """
    def attempt(record, key, read):
        try:
            record[key] = read()
        except Exception as exc:
            record.setdefault("errors", {})[key] = dict(type=type(exc).__name__, message=str(exc))

    def tag(obj):
        return None if obj is None else int(obj.Tag)

    def object_record(obj):
        if obj is None:
            return None
        record = dict(tag=int(obj.Tag), native_type=type(obj).__name__)
        attempt(record, "owner_part_tag", lambda: tag(obj.OwningPart))
        if hasattr(obj, "GetFaces"):
            attempt(record, "adjacent_face_tags", lambda: [tag(f) for f in obj.GetFaces()])
        if hasattr(obj, "GetVertices"):
            attempt(record, "vertices", lambda: [_xyz(p) for p in obj.GetVertices()])
        return record

    def member_record(item):
        if item is None:
            return None
        record = dict(tag=int(item.Tag), native_type=type(item).__name__)
        attempt(record, "geometry", lambda: object_record(item.Geometry))
        for field in ("ConnectMember", "CustomOffset", "Offset", "CustomStock", "Stock"):
            attempt(record, field, lambda field=field: str(getattr(item, field)))
        return record

    def boundary_record(boundary):
        rows = []
        for index, item in enumerate(boundary.BoundaryList.GetContents()):
            row = dict(index=index, null_slot=item is None)
            rows.append(row)
            if item is None:
                continue
            row["native_type"] = type(item).__name__
            attempt(row, "tag", lambda: tag(item))
            attempt(row, "selected_object_tag", lambda: tag(item.SelectObject.Value) if item.SelectObject is not None else None)
            attempt(row, "point_tags", lambda: [tag(x) for x in item.PointList.GetArray()] if item.PointList is not None else [])
            attempt(row, "member_geometry_tags", lambda: [tag(x.Geometry) if x is not None else None
                                                          for x in item.BoundaryMemberList.GetContents()])
            attempt(row, "members", lambda: [member_record(x) for x in item.BoundaryMemberList.GetContents()])
            for field in ("BoundaryType", "ToolSide", "ToolPosition", "PlaneType", "OffsetIntent"):
                attempt(row, field, lambda field=field: str(getattr(item, field)))
            attempt(row, "CustomOffset", lambda: bool(item.CustomOffset))
            attempt(row, "Offset", lambda: float(item.Offset))
            attempt(row, "CustomStock", lambda: bool(item.CustomStock))
            attempt(row, "Stock", lambda: float(item.Stock))
            attempt(row, "plane", lambda: dict(tag=tag(item.Plane), origin=_xyz(item.Plane.Origin),
                                                normal=_xyz(item.Plane.Normal)) if item.Plane is not None else None)
            # Only call a row known-empty when every geometry getter succeeded.
            geometry_fields = ("selected_object_tag", "point_tags", "member_geometry_tags")
            row["empty_geometry_proven"] = (all(k in row for k in geometry_fields)
                and not row["selected_object_tag"] and not any(row["point_tags"])
                and not any(row["member_geometry_tags"]))
        return dict(slot_count=len(rows), rows=rows)

    rec = dict(builder_type=type(builder).__name__, read_only=True, native_acceptance=False)
    attempt(rec, "operation_tag", lambda: tag(builder.GetObject()))
    attempt(rec, "owner_part_tag", lambda: tag(builder.GetObject().OwningPart))
    for field, key in (("TrimBoundary", "trim_boundary"), ("PartBoundary", "part_boundary"), ("BlankBoundary", "blank_boundary")):
        attempt(rec, key, lambda field=field: boundary_record(getattr(builder, field)))
    attempt(rec, "multi_depth_cut", lambda: bool(builder.CutParameters.MultiDepthCut.Toggle))
    if face is not None:
        attempt(rec, "expected_face", lambda: dict(tag=tag(face), body_tag=tag(face.GetBody()),
            owner_part_tag=tag(face.OwningPart), edge_tags=sorted(tag(e) for e in face.GetEdges())))
        key = "part_boundary" if "part_boundary" in rec else "trim_boundary"
        if "expected_face" in rec and key in rec:
            actual = {t for row in rec[key]["rows"] for t in row.get("member_geometry_tags", []) if t}
            expected = set(rec["expected_face"]["edge_tags"])
            rec["edge_comparison"] = dict(actual_member_tags=sorted(actual), missing_edge_tags=sorted(expected-actual),
                extra_member_tags=sorted(actual-expected), exact_nonempty_edge_set=bool(expected) and expected == actual,
                diagnostic_only=True, boundary=key)
    if uf is not None and rec.get("operation_tag"):
        for index in (236, 406):
            attempt(rec, "UF%d" % index, lambda index=index: int(uf.Param.AskIntValue(rec["operation_tag"], index)))
    return rec


def probe_floor_boundary(part, config=None, face_tag=None):
    """Parent-only diagnostic: append/commit/reopen ONE floor, ALWAYS Undo.

    Fresh analysis/context, no path generation or acceptance. Config accepts the
    normal numeric/tool/prefix fields; operations is forced to floor_finish and
    execute is ignored. Optional face_tag must belong to this fresh plan.
    """
    supplied = dict(config or {})
    supplied.update(operations=["floor_finish"], execute=False)
    result = plan(part, supplied)
    result.update(action="probe_floor_boundary", diagnostic_only=True, created=[],
                  native_generation_performed=False, forced_undo=True, rolled_back=False)
    if not result["ok"]:
        return result
    choices = [s for s in result["operations"] if face_tag is None or s["face_tags"] == [face_tag]]
    if not choices:
        result.update(ok=False, status="rejected", errors=[dict(type="Unsupported", message="No eligible fresh floor face for probe")])
        return result
    spec = choices[0]
    result["operations"] = [spec]
    mark = None
    try:
        nx, session, uf = _core._nx()
        mark = session.SetUndoMark(nx.Session.MarkVisibility.Visible, "Complex floor boundary diagnostic - forced Undo")
        result["stage"] = "probe:context"
        if not session.IsCamSessionInitialized():
            session.CreateCamSession()
        setup, body, program, method, tool, wp, old_tags = _create_context(part, nx, result)
        face = next(f for f in body.GetFaces() if int(f.Tag) == spec["face_tags"][0])
        oc = setup.CAMOperationCollection
        op = oc.Create(program, method, tool, wp, spec["template"], spec["subtype"],
                       nx.CAM.OperationCollection.UseDefaultName.FalseValue, spec["name"])
        _owned_new(op, part, old_tags)
        result["created"].append(dict(name=str(op.Name), tag=int(op.Tag), kind="floor_probe"))
        setup.SetTemplateStatus([op], False, False)
        c = result["config"]
        top_z = result["analysis"]["bounds"][5]+c["stock_top"]
        def plane(z):
            return part.Planes.CreatePlane(nx.Point3d(0., 0., z), nx.Vector3d(0., 0., 1.), nx.SmartObject.UpdateOption.WithinModeling)
        result["stage"] = "probe:append"
        factory = _operation_factory(oc, "floor_finish")
        with _core._builder(factory(op)) as b:
            result["template_diagnostic"] = diagnose_floor_builder(b, uf, face)
            floor, clearance = plane(spec["floor_z"]), plane(top_z+c["clearance"])
            direction = part.Directions.CreateDirection(nx.Point3d(0., 0., top_z), nx.Vector3d(0., 0., 1.), nx.SmartObject.UpdateOption.WithinModeling)
            _configure_planar_floor(b, spec, body, nx, c, direction, floor, clearance)
            _configure_floor_boundary(b, spec, face, nx, part, op, {int(op.Tag)}, _capture_only=True)
            result["before_commit_diagnostic"] = diagnose_floor_builder(b, uf, face)
            result["stage"] = "probe:commit"
            _core._commit(b)
        result["stage"] = "probe:reopen_readonly"
        with _core._builder(factory(op)) as b:
            result["committed_diagnostic"] = diagnose_floor_builder(b, uf, face)
        result.update(ok=True, status="diagnostic_captured", stage="probe:captured")
    except Exception as exc:
        result.update(ok=False, status="diagnostic_failed")
        _core._failure(result, exc)
    finally:
        if mark is not None:
            try:
                session.UndoToMark(mark, None)
                session.DeleteUndoMark(mark, None)
                result.update(rolled_back=True, diagnostic_tags_stale=True, attempted_created=result["created"], created=[])
            except Exception as exc:
                result.update(ok=False, status="failed_state_unknown")
                result["errors"].append(dict(type="RollbackFailed", message=str(exc)))
    return result


def _configure_floor_boundary(b, spec, face, nx, part, op, fresh_tags, _capture_only=False, uf=None):
    # Real face boundaries, never a bbox substituted for the cutting region.
    edited = b.GetObject()
    if (int(op.Tag) not in fresh_tags or edited is None or int(edited.Tag) != int(op.Tag)
            or int(op.OwningPart.Tag) != int(part.Tag) or int(edited.OwningPart.Tag) != int(part.Tag)):
        raise Unsupported("Fresh floor operation ownership required before resetting template boundaries")
    if (spec.get("kind") != "floor_finish" or spec.get("subtype") != "PLANAR_MILL"
            or spec.get("face_tags") != [int(face.Tag)] or int(face.OwningPart.Tag) != int(part.Tag)
            or int(face.GetBody().Tag) != spec.get("part_body_tag")):
        raise Unsupported("Floor boundary reset requires the planned real face/body/part")
    if "floor_boundary_reset" in spec:
        raise Unsupported("Floor template boundary reset may only occur once per fresh operation")
    cam = nx.CAM
    spec["floor_face_edge_tags"] = sorted(int(e.Tag) for e in face.GetEdges())
    spec["floor_owner_part_tag"] = int(part.Tag)
    if not spec["floor_face_edge_tags"]:
        raise Unsupported("Selected floor face has no real boundary edges")
    reset = spec["floor_boundary_reset"] = dict(operation_tag=int(op.Tag), owner_part_tag=int(part.Tag),
        scope="only defaults of this transaction's newly created operation", before=diagnose_floor_builder(b, face=face))
    # BoundarySetList may contain NULL slots or default BoundarySet editors.
    # Clear(Delete) deletes these operation-local sets, not their selected model
    # faces/edges. Bare Clear()/SetContents() would orphan builder-owned sets.
    for field in ("PartBoundary", "BlankBoundary", "CheckBoundary", "TrimBoundary"):
        boundary = getattr(b, field)
        boundary.BoundaryList.Clear(nx.ObjectList.DeleteOption.Delete)
        if any(item is not None for item in boundary.BoundaryList.GetContents()):
            raise Unsupported("Floor template boundary reset did not clear " + field)
    reset["after_clear"] = diagnose_floor_builder(b, face=face)
    for field in ("PartBoundary", "BlankBoundary"):
        boundary = getattr(b, field)
        boundary.InitialToolPosition = cam.BoundaryPlanarMill.ToolPositionTypes.TangentTo
        sets = list(boundary.AppendFaceBoundary(
            face, False, False, False, cam.BoundarySet.ToolSideTypes.InsideOrLeft))
        if not sets:
            raise Unsupported("No " + field + " derived from the selected floor face")
        for item in sets:
            item.ToolPosition = cam.BoundarySet.ToolPositionTypes.Contact
            item.CustomOffset, item.Offset = False, 0.
            item.OffsetIntent = cam.ParamValueIntent.PartUnits
            item.CustomStock, item.Stock = True, 0.
            item.CustomTolerance = True
            item.InTolerance = item.OutTolerance = spec["tolerance_mm"]
    if spec.get('open_step') and not _capture_only:
        _automatic.open_step.inspect(b,spec['open_step'],cam,configure=True)
    reset["after_append"] = diagnose_floor_builder(b, face=face)
    if _capture_only:
        return  # Only the forced-Undo diagnostic uses this; generate never does.
    if spec.get("convex_island") is not None:
        spec["convex_island_side_normalization"] = _convex_island_boundary(b, spec, face, nx, uf, configure=True)
    if spec.get('multiple_circular_islands') is not None:
        spec['multiple_island_side_normalization']=_islands.verify(b,spec,face,nx,uf,sys.modules[__name__],configure=True)
    if spec.get('rectangular_islands') is not None:
        spec['rectangular_island_side_normalization']=_rectangles.verify(b,spec,face,nx,uf,sys.modules[__name__],configure=True)
    if spec.get("circular_disk") is not None:
        spec["circular_disk_native_geometry"] = _circular_disk_boundary(b, spec, face, nx, uf)
    # Capture API-generated inner/outer loop sides; never force all loops
    # Inside, which could remove the native island/hole exclusion semantics.
    spec["floor_part_boundary_intent"] = _floor_boundary_readback(b.PartBoundary, spec, cam, capture=True)
    spec["floor_blank_boundary_intent"] = _floor_boundary_readback(b.BlankBoundary, spec, cam, capture=True)


def _floor_boundary_readback(boundary, spec, cam, capture=False, intent_key="floor_part_boundary_intent"):
    records = []
    expected_edges = set(spec["floor_face_edge_tags"])
    actual_edges = set()
    for item in boundary.BoundaryList.GetContents():
        if item is None:
            continue  # BoundarySetList explicitly permits NULL slots.
        source = item.SelectObject.Value if item.SelectObject is not None else None
        if source is not None and int(source.Tag) != spec["face_tags"][0]:
            raise Unsupported("Floor boundary selected an unrelated source object")
        edge_tags = []
        for member in item.BoundaryMemberList.GetContents():
            geometry = member.Geometry if member is not None else None
            if geometry is None or int(geometry.Tag) not in expected_edges:
                raise Unsupported("Floor boundary member is not a real edge of the selected face")
            if (int(geometry.OwningPart.Tag) != spec["floor_owner_part_tag"]
                    or spec["face_tags"][0] not in [int(f.Tag) for f in geometry.GetFaces()]):
                raise Unsupported("Floor boundary edge owner/adjacent face mismatch")
            _assert_equal(bool(member.CustomOffset), False, "floor member offset disabled")
            _assert_numbers([float(member.Offset)], [0.], "floor member zero offset")
            edge_tags.append(int(geometry.Tag))
        if not edge_tags:
            raise Unsupported("Floor boundary loop has no real edges")
        actual_edges.update(edge_tags)
        _assert_equal(item.BoundaryType, cam.BoundarySet.BoundaryTypes.Closed, "floor trim closed loop")
        _assert_equal(item.ToolPosition, cam.BoundarySet.ToolPositionTypes.Contact, "floor trim tool contact")
        _assert_equal(bool(item.CustomOffset), False, "floor trim custom offset disabled")
        _assert_numbers([float(item.Offset)], [0.], "floor trim zero offset")
        _assert_equal(bool(item.CustomStock), True, "floor boundary explicit stock")
        _assert_numbers([float(item.Stock)], [0.], "floor boundary zero stock")
        _assert_equal(bool(item.CustomTolerance), True, "floor boundary explicit tolerance")
        _assert_numbers([float(item.InTolerance), float(item.OutTolerance)], [spec["tolerance_mm"]]*2, "floor boundary tolerances")
        if item.ToolSide not in (cam.BoundarySet.ToolSideTypes.InsideOrLeft, cam.BoundarySet.ToolSideTypes.OutsideOrRight):
            raise Unsupported("Unknown floor trim loop tool side")
        records.append(dict(source_face_tag=spec["face_tags"][0], member_edge_tags=sorted(edge_tags),
                            tool_side=str(item.ToolSide), closed=True, tool_position="Contact", offset_mm=0., stock_mm=0.))
    if not records:
        raise Unsupported("Floor finish requires a real-face trim boundary")
    _assert_equal(sorted(actual_edges), sorted(expected_edges), "floor boundary complete edge set including holes/islands")
    records.sort(key=lambda r: (r["member_edge_tags"], r["tool_side"]))
    if not capture:
        _assert_equal(records, spec[intent_key], "committed floor edge loops")
    return records


def _convex_island_boundary(b, spec, face, nx, uf, configure=False):
    """Only the proven single convex rim may change Part Inside to Outside."""
    proof, cam = spec["convex_island"], nx.CAM
    if uf is None:
        raise Unsupported("Convex island normalization requires fresh UF geometry evidence")
    part = face.OwningPart
    if (int(face.Tag) != proof["floor_face_tag"] or int(part.Tag) != spec["floor_owner_part_tag"]
            or int(face.GetBody().Tag) != spec["part_body_tag"]):
        raise Unsupported("Convex island floor identity/owner/body changed")
    edges = {int(e.Tag): e for e in face.GetEdges()}
    _assert_equal(sorted(edges), proof["floor_edge_tags"], "island floor exact edge set")
    adjacent = {}
    for edge in edges.values():
        if int(edge.OwningPart.Tag) != int(part.Tag):
            raise Unsupported("Convex island edge belongs to another part")
        for f in edge.GetFaces():
            if int(f.OwningPart.Tag) != int(part.Tag) or int(f.GetBody().Tag) != spec["part_body_tag"]:
                raise Unsupported("Convex island adjacent face owner/body mismatch")
            adjacent[int(f.Tag)] = f
    def record(f):
        typ, point, direction, bounds, radius, _, sense = uf.Modeling.AskFaceData(f.Tag)
        uv = list(map(float, uf.Modeling.AskFaceUvMinmax(f.Tag)))
        normal = (_unit(uf.Modeling.AskFaceProps(f.Tag, [(uv[0]+uv[1])/2, (uv[2]+uv[3])/2])[5])
                  if int(typ) == 22 else [0., 0., 0.])
        return dict(tag=int(f.Tag), uf_type=int(typ), point=list(map(float, point)),
                    direction=list(map(float, direction)), bounds=list(map(float, bounds)),
                    radius=float(radius), sense=int(sense), uv_bounds=uv, normal=normal,
                    edge_tags=sorted(int(e.Tag) for e in f.GetEdges()))
    native = _floor_convex_island(record(face), [record(f) for f in adjacent.values()])
    if native is None:
        raise Unsupported("Actual floor no longer has the proven full convex cylinder above it")
    for key in ("floor_face_tag", "floor_edge_tags", "cylinder_face_tag", "edge_tag"):
        _assert_equal(native[key], proof[key], "convex island "+key)
    for key in ("center_xy", "cylinder_bounds", "expected_edge_bounds"):
        _assert_numbers(native[key], proof[key], "convex island "+key)
    _assert_numbers([native["radius"], native["floor_z"]], [proof["radius"], proof["floor_z"]], "convex island radius/Z")
    edge = edges[proof["edge_tag"]]
    _assert_equal(sorted(int(f.Tag) for f in edge.GetFaces()),
                  sorted([int(face.Tag), proof["cylinder_face_tag"]]), "convex rim exact adjacent faces")
    _assert_equal(edge.SolidEdgeType, nx.Edge.EdgeType.Circular, "convex rim circular edge type")
    vertices = list(edge.GetVertices())
    if len(vertices) != 2:
        raise Unsupported("Circular island edge must have two coincident endpoints")
    _assert_numbers(_xyz(vertices[0]), _xyz(vertices[1]), "convex rim closed edge")
    edge_bounds = list(map(float, uf.ModlGeneral.AskBoundingBox(edge.Tag)))
    _assert_numbers(edge_bounds, proof["expected_edge_bounds"], "convex rim full circle bbox")
    chosen = {}
    for field in ("PartBoundary", "BlankBoundary"):
        boundary = getattr(b, field)
        # Validate all real members/owners/closed loops/stock/tolerance before
        # identifying this one circle. No repair of an unrelated/default set.
        _floor_boundary_readback(boundary, spec, cam, capture=True)
        rows = [item for item in boundary.BoundaryList.GetContents() if item is not None]
        def ids(item):
            return sorted(int(m.Geometry.Tag) for m in item.BoundaryMemberList.GetContents())
        circle = [item for item in rows if ids(item) == [proof["edge_tag"]]]
        outer_edges = sorted(set(proof["floor_edge_tags"])-{proof["edge_tag"]})
        outer = [item for item in rows if ids(item) == outer_edges]
        if len(rows) != 2 or len(circle) != 1 or len(outer) != 1 or circle[0] is outer[0]:
            raise Unsupported("Convex island requires one exact circle loop and one exact remaining outer loop")
        _assert_equal(outer[0].ToolSide, cam.BoundarySet.ToolSideTypes.InsideOrLeft, "convex platform unchanged outer side")
        chosen[field] = circle[0]
    outside = cam.BoundarySet.ToolSideTypes.OutsideOrRight
    _assert_equal(chosen["BlankBoundary"].ToolSide, outside, "convex island Blank already outside")
    before = chosen["PartBoundary"].ToolSide
    if configure:
        if before not in (cam.BoundarySet.ToolSideTypes.InsideOrLeft, outside):
            raise Unsupported("Unknown convex island Part side")
        chosen["PartBoundary"].ToolSide = outside
    _assert_equal(chosen["PartBoundary"].ToolSide, outside, "convex island Part outside")
    return dict(edge_tag=int(edge.Tag), cylinder_face_tag=proof["cylinder_face_tag"],
                native_topology_verified=True, edge_bounds=edge_bounds, part_side_before=str(before),
                part_side=str(outside), blank_side=str(chosen["BlankBoundary"].ToolSide),
                changed=bool(configure and before != outside), changed_field="PartBoundary.ToolSide" if configure and before != outside else None,
                scope="only exact full shared convex island circle; outer and Blank sides unchanged",
                path_coverage_verified=False)


def _circular_disk_boundary(b, spec, face, nx, uf):
    proof, cam = spec["circular_disk"], nx.CAM
    if uf is None:
        raise Unsupported("Circular disk requires fresh UF geometry readback")
    edges = list(face.GetEdges())
    if (int(face.Tag) != proof["floor_face_tag"] or int(face.OwningPart.Tag) != spec["floor_owner_part_tag"]
            or int(face.GetBody().Tag) != spec["part_body_tag"] or len(edges) != 1
            or int(edges[0].Tag) != proof["edge_tag"]):
        raise Unsupported("Circular disk face/body/one-edge identity changed")
    edge = edges[0]
    adjacent = list(edge.GetFaces())
    _assert_equal(sorted(int(f.Tag) for f in adjacent),
                  sorted([int(face.Tag), proof["cylinder_face_tag"]]), "disk rim exact adjacency")
    for obj in [edge]+adjacent:
        if int(obj.OwningPart.Tag) != spec["floor_owner_part_tag"]:
            raise Unsupported("Circular disk geometry belongs to another part")
    for f in adjacent:
        _assert_equal(int(f.GetBody().Tag), spec["part_body_tag"], "disk adjacent body")
    def record(f):
        typ, point, direction, bounds, radius, _, sense = uf.Modeling.AskFaceData(f.Tag)
        uv = list(map(float, uf.Modeling.AskFaceUvMinmax(f.Tag)))
        normal = (_unit(uf.Modeling.AskFaceProps(f.Tag, [(uv[0]+uv[1])/2, (uv[2]+uv[3])/2])[5])
                  if int(typ) == 22 else [0., 0., 0.])
        return dict(tag=int(f.Tag), uf_type=int(typ), point=list(map(float, point)),
                    direction=list(map(float, direction)), bounds=list(map(float, bounds)), radius=float(radius),
                    sense=int(sense), uv_bounds=uv, normal=normal, edge_tags=[int(e.Tag) for e in f.GetEdges()])
    native = _circular_top_disk(record(face), [record(f) for f in adjacent],
                               dict(tool_diameter=2*proof["tool_radius_mm"], tolerance=spec["tolerance_mm"]))
    if native is None or native["single_circle_covers_center"] is not True:
        raise Unsupported("Actual geometry is not the planned convex top disk")
    for key in ("floor_face_tag", "cylinder_face_tag", "edge_tag"):
        _assert_equal(native[key], proof[key], "disk "+key)
    for key in ("center_xy", "cylinder_bounds", "expected_edge_bounds"):
        _assert_numbers(native[key], proof[key], "disk "+key)
    _assert_numbers([native["radius"], native["floor_z"]], [proof["radius"], proof["floor_z"]], "disk radius/Z")
    _assert_equal(edge.SolidEdgeType, nx.Edge.EdgeType.Circular, "disk circular edge type")
    vertices = list(edge.GetVertices())
    if len(vertices) != 2:
        raise Unsupported("Disk rim requires coincident endpoints")
    _assert_numbers(_xyz(vertices[0]), _xyz(vertices[1]), "disk closed circle")
    bounds = list(map(float, uf.ModlGeneral.AskBoundingBox(edge.Tag)))
    _assert_numbers(bounds, proof["expected_edge_bounds"], "disk full rim bbox")
    for field in ("PartBoundary", "BlankBoundary"):
        boundary = getattr(b, field)
        records = _floor_boundary_readback(boundary, spec, cam, capture=True)
        if len(records) != 1 or records[0]["member_edge_tags"] != [int(edge.Tag)]:
            raise Unsupported("Disk boundary must contain only its exact circular rim")
        row = next(r for r in boundary.BoundaryList.GetContents() if r is not None)
        _assert_equal(row.ToolSide, cam.BoundarySet.ToolSideTypes.InsideOrLeft, "disk "+field+" inside")
    _assert_equal(b.CutPattern.CutPattern, cam.CutPatternBuilder.Types.FollowPart, "disk FollowPart persisted")
    return dict(native_geometry_verified=True, edge_tag=int(edge.Tag), cylinder_face_tag=proof["cylinder_face_tag"],
                edge_bounds=bounds, cut_pattern="FollowPart", expected_orbit_radius_mm=proof["expected_orbit_radius_mm"],
                ideal_full_circle_sweep_mm=list(proof["ideal_full_circle_sweep_mm"]),
                full_circle_path_verified=False, target_coverage_verified=False, requires_clsf_full_circle=True)


def _floor_pattern(spec, cam, c):
    disk, requested = spec.get("circular_disk"), spec.get("cut_pattern", "ZigZag")
    if disk is None:
        _assert_equal(requested, "ZigZag", "ordinary floor pattern")
        return cam.CutPatternBuilder.Types.ZigZag
    if (requested != "FollowPart" or disk.get("kind") != "convex_top_disk"
            or disk.get("single_circle_covers_center") is not True):
        raise Unsupported("FollowPart requires the planned strict top disk")
    _assert_numbers([disk["tool_radius_mm"]], [c["tool_diameter"]/2.], "disk planned cutter radius")
    if not c["tolerance"] < disk["radius"]-c["tool_diameter"]/2. <= c["tool_diameter"]/2.:
        raise Unsupported("Disk full-circle sweep cannot cover center with this tool")
    return cam.CutPatternBuilder.Types.FollowPart


def _floor_native_controls(op, uf, configure=False):
    # PLANAR_MILL's actual CutLevelPlanar setter must persist FloorOnly=1.
    # Probe034 proves UF236/406 are invalid on VolumeBased FLOOR_FACING.
    # Do not write an unsupported index or normalize away that failure.
    method = int(uf.Param.AskIntValue(op.Tag, 236))
    _assert_equal(method, 1, "UF planar floor cut level method FloorOnly")
    # 304 is the official REGION transfer method, independent of the inactive
    # between-level selector in FloorOnly. Require retract to clearance plane.
    if configure:
        uf.Param.SetIntValue(op.Tag, 304, 1)
    transfer = int(uf.Param.AskIntValue(op.Tag, 304))
    _assert_equal(transfer, 1, "UF planar floor region transfer clearance plane")
    return dict(parameters={"236": method, "304": transfer}, region_transfer="clearance_plane",
                strategy="FloorOnly", single_level_path_verified=False, target_coverage_verified=False)


def _floor_levels(b, nx, c, configure=False):
    cam, levels = nx.CAM, b.CutLevel
    if configure:
        levels.CutLevelType = cam.CutLevelPlanar.Types.FloorOnly
        levels.TopOffCriticalDepths = False
        for key in ("DistanceFromFloor", "DistanceFromTop", "IncrementalSideStock"):
            _core._length_value(levels, key, 0., cam)
        b.ZdepthOffset, b.AdditionalPasses, b.Save2dIpw = 0., 0, False
        cp = b.CutParameters
        cp.UsePrevious2dIpw, cp.CutWallsOnly = False, False
        for key in ("BlankStock", "BlankDistance"):
            _core._length_value(cp, key, 0., cam)
        if b.MultiplePasses is not None:
            b.MultiplePasses.DoSidePasses = False
            b.MultiplePasses.DoDepthPasses = False
    _assert_equal(levels.CutLevelType, cam.CutLevelPlanar.Types.FloorOnly, "planar FloorOnly")
    _assert_equal(bool(levels.TopOffCriticalDepths), False, "floor top-off disabled")
    for key in ("DistanceFromFloor", "DistanceFromTop", "IncrementalSideStock"):
        _core._length_readback(levels, key, 0., cam)
    _assert_numbers([float(b.ZdepthOffset)], [0.], "floor Z depth offset")
    _assert_equal(int(b.AdditionalPasses), 0, "floor additional passes")
    _assert_equal(bool(b.Save2dIpw), False, "floor save 2D IPW disabled")
    for key in ("UsePrevious2dIpw", "CutWallsOnly"):
        _assert_equal(bool(getattr(b.CutParameters, key)), False, "floor "+key)
    for key in ("BlankStock", "BlankDistance"):
        _core._length_readback(b.CutParameters, key, 0., cam)
    if b.MultiplePasses is not None:
        _assert_equal(bool(b.MultiplePasses.DoSidePasses), False, "floor side multipass disabled")
        _assert_equal(bool(b.MultiplePasses.DoDepthPasses), False, "floor depth multipass disabled")
    return dict(method="FloorOnly", offset_mm=0., additional_passes=0,
                multiple_passes_available=b.MultiplePasses is not None, single_level_path_verified=False)


def _configure_planar_floor(b, spec, body, nx, c, direction, floor, clearance):
    cam = nx.CAM
    # PLANAR_MILL exposes no operation PartGeometry. Its parent workpiece is
    # already bound to the real body; the selected face edges define this op.
    b.ToolAxisFix.ToolAxisType = cam.ToolAxisFixed.Types.Fixed
    b.ToolAxisFix.Vector = direction
    feeds = b.FeedsBuilder
    feeds.SpindleRpmToggle = 1
    _core._value(feeds, "SpindleRpmBuilder", c["spindle_rpm"])
    for key, value in _feeds(c).items():
        getattr(feeds, key).Unit = cam.FeedRateUnit.PerMinute
        _core._value(feeds, key, value)
    nc = b.NonCuttingBuilder
    nc.ClearanceBuilder.ClearanceType = cam.NcmClearanceBuilder.ClearanceTypes.Plane
    nc.ClearanceBuilder.PlaneXform = clearance
    nc.InitialType = cam.NcmPlanarBuilder.InitialTypes.Clearance
    nc.FinalType = cam.NcmPlanarBuilder.FinalTypes.Clearance
    nc.TransferBetweenLevelsType = cam.NcmPlanarBuilder.TransferBetweenLevelsTypes.Clearance
    nc.TransferWithinLevelsType = cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance
    if spec.get('template_source'):
        spec['template_engage_normalization'] = _template_floor_engage(b, nx, configure=True)
    _planar_mill_ramps(nc, cam, configure=True)
    b.Geometry.AutoWallSelection = False
    b.Geometry.FloorPlane = floor
    b.CutPattern.CutPattern = _floor_pattern(spec, cam, c)
    b.BndStepover.StepoverType = cam.StepoverBuilder.StepoverTypes.Constant
    _core._length_value(b.BndStepover, "DistanceBuilder", spec["effective_stepover_mm"], cam, True)
    b.CutParameters.FloorSameAsPartStock = False
    for key in ("PartStock", "PartStockOffset", "WallStock", "FloorStock"):
        _core._length_value(b.CutParameters, key, 0., cam)
    # The actual cutting region is the native face-edge PartBoundary, not the
    # VolumeBased CutArea alias. DepthPerCut is inactive for FloorOnly as well.
    _floor_levels(b, nx, c, configure=True)


def _planar_floor_readback(b, spec, body, nx, c, clearance_origin, uf=None):
    cam, op = nx.CAM, b.GetObject()
    _planar_mill_ramps(b.NonCuttingBuilder, cam)
    if spec.get('template_source'):
        spec['template_engage_readback'] = _template_floor_engage(b, nx)
    if spec.get('open_step'):
        step=_automatic.open_step
        _assert_equal(step.store.read(op,step.MARK),spec['open_step'],'open step member record')
        step.inspect(b,spec['open_step'],cam)
    levels = _floor_levels(b, nx, c)  # Reject extra levels/offsets BEFORE any NCM exception.
    native = spec.get("post_generation_floor_native_controls", spec.get("floor_native_controls", {}))
    _assert_equal(native.get("parameters"), {"236": 1, "304": 1}, "current FloorOnly/region-transfer UF evidence")
    part = body.OwningPart
    wp = op.GetParent(cam.CAMSetup.View.Geometry)
    with _core._builder(part.CAMSetup.CAMGroupCollection.CreateMillGeomBuilder(wp)) as workpiece:
        actual_body_tags = _core._tags(workpiece.PartGeometry)
        _assert_equal(actual_body_tags, [int(body.Tag)], "planar parent workpiece true body")
    _assert_equal(b.ToolAxisFix.ToolAxisType, cam.ToolAxisFixed.Types.Fixed, "planar fixed axis")
    _assert_numbers(_xyz(b.ToolAxisFix.Vector.Vector), [0., 0., 1.], "planar +Z axis")
    _assert_numbers(_xyz(b.Geometry.FloorPlane.Origin), [0., 0., spec["floor_z"]], "planar floor Z")
    _assert_numbers(_xyz(b.Geometry.FloorPlane.Normal), [0., 0., 1.], "planar floor normal")
    _assert_equal(bool(b.Geometry.AutoWallSelection), False, "planar automatic walls")
    _assert_equal(b.CutPattern.CutPattern, _floor_pattern(spec, cam, c), "planar pattern")
    _assert_equal(b.BndStepover.StepoverType, cam.StepoverBuilder.StepoverTypes.Constant, "planar stepover mode")
    _core._length_readback(b.BndStepover, "DistanceBuilder", spec["effective_stepover_mm"], cam, True)
    _assert_equal(bool(b.CutParameters.FloorSameAsPartStock), False, "planar floor stock independent")
    for key in ("PartStock", "PartStockOffset", "WallStock", "FloorStock"):
        _core._length_readback(b.CutParameters, key, 0., cam)
    nc = b.NonCuttingBuilder
    _assert_equal(nc.ClearanceBuilder.ClearanceType, cam.NcmClearanceBuilder.ClearanceTypes.Plane, "planar clearance plane type")
    _assert_numbers(_xyz(nc.ClearanceBuilder.PlaneXform.Origin), clearance_origin, "planar clearance origin")
    _assert_numbers(_xyz(nc.ClearanceBuilder.PlaneXform.Normal), [0., 0., 1.], "planar clearance normal")
    for key, expected in (("InitialType", cam.NcmPlanarBuilder.InitialTypes.Clearance),
                          ("FinalType", cam.NcmPlanarBuilder.FinalTypes.Clearance),
                          ("TransferWithinLevelsType", cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance)):
        _assert_equal(getattr(nc, key), expected, "planar "+key)
    between = nc.TransferBetweenLevelsType
    if (between != cam.NcmPlanarBuilder.TransferBetweenLevelsTypes.Clearance
            and int(getattr(between, "value", between)) != 0):
        raise Unsupported("Unexpected inactive planar between-level value: " + str(between))
    feeds = b.FeedsBuilder
    _assert_equal(int(feeds.SpindleRpmToggle), 1, "planar spindle toggle")
    _assert_numbers([float(feeds.SpindleRpmBuilder.Value)], [c["spindle_rpm"]], "planar RPM")
    for key, value in _feeds(c).items():
        item = getattr(feeds, key)
        _assert_equal(item.Unit, cam.FeedRateUnit.PerMinute, "planar "+key+" units")
        _assert_numbers([float(item.Value)], [value], "planar "+key)
    spec["floor_boundary_last_diagnostic"] = diagnose_floor_builder(b)
    rec = dict(workpiece_body_tags=actual_body_tags, operation_geometry="real face edge boundaries",
        floor_abs_z=spec["floor_z"], clearance_origin_abs=list(clearance_origin),
        cut_pattern=spec.get("cut_pattern", "ZigZag"),
        requested_stepover_mm=spec["requested_stepover_mm"], effective_stepover_mm=spec["effective_stepover_mm"],
        stepover_reason=spec["stepover_reason"],
        floor_levels=levels, region_transfer=native["region_transfer"],
        between_levels_diagnostic=dict(actual=str(between), applicable=False,
            reason="FloorOnly + zero offsets/additional/depth passes + UF236=1; region transfer checked by UF304=1",
            clsf_single_level_verified=False),
        part_boundary=_floor_boundary_readback(b.PartBoundary, spec, cam),
        blank_boundary=_floor_boundary_readback(b.BlankBoundary, spec, cam, intent_key="floor_blank_boundary_intent"),
        single_level_path_verified=False, target_coverage_verified=False)
    if not b.Validate():
        raise Unsupported("Committed planar floor Validate returned false")
    if spec.get("convex_island") is not None:
        face = next(f for f in body.GetFaces() if int(f.Tag) == spec["face_tags"][0])
        rec["convex_island_boundary"] = _convex_island_boundary(b, spec, face, nx, uf)
    if spec.get('multiple_circular_islands') is not None:
        face=next(f for f in body.GetFaces() if int(f.Tag)==spec['face_tags'][0])
        rec['multiple_island_boundary']=_islands.verify(b,spec,face,nx,uf,sys.modules[__name__])
    if spec.get('rectangular_islands') is not None:
        face=next(f for f in body.GetFaces() if int(f.Tag)==spec['face_tags'][0])
        rec['rectangular_island_boundary']=_rectangles.verify(b,spec,face,nx,uf,sys.modules[__name__],configure=False)
    if spec.get("circular_disk") is not None:
        face = next(f for f in body.GetFaces() if int(f.Tag) == spec["face_tags"][0])
        rec["circular_disk_boundary"] = _circular_disk_boundary(b, spec, face, nx, uf)
    return rec


def _template_floor_engage(b, nx, configure=False):
    """Apply the shop ramp setting to the NX2412 planar closed-area entry.

    Shipped MS PLANAR_MILL uses RampOnShape/30% min ramp; it generated no
    path on the D10 blind floor. Native comparison recorded in reports/.
    """
    cam = nx.CAM
    e = b.NonCuttingBuilder.EngageClosedAreaBuilder
    # Match the conservative end of the 1–2 degree milling policy. The
    # approach height (mm) and minimum length (%D) are independent values.
    ramp_deg = _MILL_ENTRY_TARGET_DEG
    enums = dict(EngRetType=cam.NcmPlanarEngRetBuilder.EngRetTypes.Helical,
                 HeightFrom=cam.NcmPlanarEngRetBuilder.MeasureHeightFrom.PreviousLevel)
    if configure:
        for key, value in enums.items(): setattr(e, key, value)
        _core._length_value(e, 'HeightBuilder', 3., cam, True)
        _core._length_value(e, 'MinClearanceBuilder', 0., cam, True)
        e.MinRampLengthBuilder.InheritanceStatus = False
        e.MinRampLengthBuilder.Intent = cam.ParamValueIntent.ToolDep
        e.MinRampLengthBuilder.Value = 10.
        e.HelicalRampAngleBuilder.InheritanceStatus = False
        e.HelicalRampAngleBuilder.Value = ramp_deg
    for key, value in enums.items(): _assert_equal(getattr(e, key), value, 'template floor '+key)
    _core._length_readback(e, 'HeightBuilder', 3., cam, True)
    _core._length_readback(e, 'MinClearanceBuilder', 0., cam, True)
    _assert_equal(e.MinRampLengthBuilder.Intent, cam.ParamValueIntent.ToolDep, 'min ramp units')
    _assert_equal(bool(e.MinRampLengthBuilder.InheritanceStatus), False, 'min ramp explicit')
    _assert_equal(bool(e.HelicalRampAngleBuilder.InheritanceStatus), False, 'helix ramp explicit')
    _assert_numbers([e.MinRampLengthBuilder.Value, e.HelicalRampAngleBuilder.Value], [10., ramp_deg], 'template engage')
    return dict(type='Helical', height_mm=3., height_from='PreviousLevel',
                min_clearance_mm=0., min_ramp_percent=10., ramp_angle_degrees=float(e.HelicalRampAngleBuilder.Value),
                source='mill_planar/PLANAR_MILL; XCTOOL closed helix override of MS ramp-on-shape')


def _hole_operation_readback(b, spec, body, nx, c, clearance_origin, run=None):
    face = next(f for f in body.GetFaces() if int(f.Tag) == spec["face_tags"][0])
    # Adapter checks the persisted native plane against numeric intent;
    # its compatibility argument must not dereference a consumed input Plane.
    kwargs = {"run": run} if run is not None else {}
    rec = _holes.readback(b, face, spec, c, nx, None, **kwargs)
    _assert_numbers([spec["clearance_z"]], [clearance_origin[2]], "hole global clearance intent")
    feeds = b.FeedsBuilder
    _assert_equal(int(feeds.SpindleRpmToggle), 1, "hole spindle toggle")
    _assert_numbers([float(feeds.SpindleRpmBuilder.Value)], [c["spindle_rpm"]], "hole RPM")
    values = {}
    for key in ("FeedCutBuilder", "FeedEngageBuilder", "FeedApproachBuilder", "FeedRetractBuilder"):
        item = getattr(feeds, key)
        _assert_numbers([float(item.Value)], [_feeds(c)[key]], "hole "+key)
        _assert_equal(item.Unit, nx.CAM.FeedRateUnit.PerMinute, "hole "+key+" unit")
        values[key] = float(item.Value)
    if not b.Validate():
        raise Unsupported("Committed hole Validate returned false")
    _assert_equal(bool(b.CleanupPasses), True, "hole bottom cleanup enabled")
    rec.update(feeds=values, spindle_rpm=float(feeds.SpindleRpmBuilder.Value), cleanup_passes=True)
    return rec


def _shallow_candidates(faces, angle):
    tags = []
    threshold = math.cos(math.radians(angle))
    for f in faces:
        if f["uf_type"] == 22:
            if threshold < f["normal"][2] < 1.-1.e-7:
                tags.append(f["tag"])
        elif f["uf_type"] == 16:
            # Vertical cylindrical walls are steep throughout. Other cylinders
            # may include shallow regions; native NonSteep clips actual surfaces.
            if abs(_unit(f["direction"])[2]) < 1.-1.e-7:
                tags.append(f["tag"])
        else:
            tags.append(f["tag"])
    return tags


def _create_rough_tool(part, setup, nx, c, result):
    """Create/commit/read back a fresh rough-only bull-nose inside generate's Undo."""
    rough = c['rough_tool']
    cam, groups = nx.CAM, setup.CAMGroupCollection
    before = {int(x.Tag) for x in groups}
    name = c['name_prefix']+'_ROUGH_TOOL'
    if any(str(x.Name) == name for x in groups):
        raise Unsupported('Rough tool name already exists: ' + name)
    tool = groups.CreateTool(setup.GetRoot(cam.CAMSetup.View.MachineTool), 'mill_planar', 'MILL',
                             cam.NCGroupCollection.UseDefaultName.FalseValue, name)
    _owned_new(tool, part, before)
    result['created'].append(dict(name=str(tool.Name), tag=int(tool.Tag), kind='rough_tool'))
    setup.SetTemplateStatus([tool], False, False)
    fields = dict(TlDiameterBuilder=rough['tool_diameter'], TlCor1RadBuilder=rough['corner_radius'],
                  TlFluteLnBuilder=rough['flute_length'], TlHeightBuilder=rough['tool_length'],
                  TlShankDiaBuilder=rough['tool_diameter'], TlNumFlutesBuilder=4, TlNumberBuilder=3, TlAdjRegBuilder=3)
    with _core._builder(groups.CreateMillToolBuilder(tool)) as b:
        for key, value in fields.items():
            _core._value(b, key, value)
        _core._commit(b)
    with _core._builder(groups.CreateMillToolBuilder(tool)) as b:
        for key, value in fields.items():
            _assert_numbers([float(getattr(b, key).Value)], [value], 'rough tool '+key)
    result['rough_tool_readback'] = dict(tag=int(tool.Tag), name=name, parameters=fields,
                                        form='bull_nose: 0 < corner radius < half diameter', holder_verified=False)
    return tool


def _create_auto_tools(part,setup,nx,c,result):
    """Bind fresh library identities to distinct native tools inside this Undo."""
    import hashlib
    from pathlib import Path
    chosen={}
    for spec in result['operations']:
        if spec['kind']==_sequence.KIND:continue
        selected=spec['auto_tool']
        key=selected['selected_id']
        if key in chosen and chosen[key] != selected:
            raise Unsupported('One automatic library identity has contradictory dimensions')
        chosen[key]=selected
    out={};groups=setup.CAMGroupCollection
    if not chosen:return out
    reserved=_reserved_tool_numbers(setup,nx,_core._nx()[2])
    result['automatic_tool_number_allocation']=dict(existing=sorted(reserved),assigned=[],policy='lowest unused positive number; preserve existing tools')
    for i,(key,selected) in enumerate(chosen.items(),4):
        if hashlib.sha256(Path(selected['source']).read_bytes()).hexdigest()!=selected['sha256']:
            raise Unsupported('Automatic source library changed after fresh selection')
        d=selected['dimensions_mm'];name=c['name_prefix']+'_AT%03d'%i
        number=_next_tool_number(reserved)
        result['automatic_tool_number_allocation']['assigned'].append(dict(source_id=key,name=name,number=number))
        before={int(x.Tag) for x in groups}
        if any(str(x.Name)==name for x in groups):raise Unsupported('Automatic tool name collision: '+name)
        selected_spec=next(s for s in result['operations'] if s.get('auto_tool',{}).get('selected_id')==key)
        if selected_spec['kind']=='frame_source_chamfer':
            tool,readback=_frame_source.require_backend(selected_spec).create_tool(part,setup,nx,selected,name,number,sys.modules[__name__])
            _owned_new(tool,part,before)
            result['created'].append(dict(name=name,tag=int(tool.Tag),kind='source_frame_chamfer_tool',source_id=key))
            result.setdefault('automatic_tool_readback',[]).append(readback);out[key]=tool
            continue
        if selected.get('family') in _hole_tools.FAMILIES:
            tool,readback=_hole_tools.create(part,setup,nx,selected,name,number,sys.modules[__name__])
            result['created'].append(dict(name=name,tag=int(tool.Tag),kind='automatic_hole_tool',source_id=key))
            result.setdefault('automatic_tool_readback',[]).append(readback)
            out[key]=tool
            spec=next(s for s in result['operations'] if s['auto_tool']['selected_id']==key)
            if spec.get('tool_assembly'):
                readback['assembly']=_assembly.apply(part,setup,tool,selected,spec['tool_assembly'],sys.modules[__name__])
            continue
        metadata=_auto_tools.native_mill_metadata(selected)
        subtype='BALL_MILL' if metadata.get('native_ball') else 'MILL'
        tool=groups.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),'mill_planar',subtype,
                              nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
        _owned_new(tool,part,before)
        result['created'].append(dict(name=name,tag=int(tool.Tag),kind='automatic_tool',source_id=key))
        setup.SetTemplateStatus([tool],False,False)
        fields=dict(TlDiameterBuilder=d['D'],TlFluteLnBuilder=d['FL'],TlHeightBuilder=d['L'],
                    TlCor1RadBuilder=d['R'],TlShankDiaBuilder=metadata['shank_diameter_mm'],
                    TlNumFlutesBuilder=metadata['flute_count'],
                    TlNumberBuilder=number,TlAdjRegBuilder=number)
        with _core._builder(groups.CreateMillToolBuilder(tool)) as b:
            for field,value in fields.items():
                if field=='TlCor1RadBuilder' and metadata.get('native_ball'):continue
                _core._value(b,field,value)
            _core._commit(b)
        if metadata.get('native_ball'):
            uf=nx.UF.UFSession.GetUFSession()
            _assert_equal(list(uf.Cutter.AskTypeAndSubtype(tool.Tag)),[1,4],'automatic native ball tool')
            _assert_numbers([uf.Param.AskDoubleValue(tool.Tag,1005)],[d['R']],'automatic native ball radius')
        with _core._builder(groups.CreateMillToolBuilder(tool)) as b:
            for field,value in fields.items():
                if field=='TlCor1RadBuilder' and metadata.get('native_ball'):continue  # derived and verified via UF1005
                _assert_numbers([float(getattr(b,field).Value)],[value],'auto tool '+field)
        result.setdefault('automatic_tool_readback',[]).append(dict(name=name,tag=int(tool.Tag),
            source_id=key,source_name=selected['name'],parameters=fields,source_metadata=metadata,holder_verified=False))
        out[key]=tool
        spec=next(s for s in result['operations'] if s['auto_tool']['selected_id']==key)
        if spec.get('tool_assembly'):
            result['automatic_tool_readback'][-1]['assembly']=_assembly.apply(part,setup,tool,selected,spec['tool_assembly'],sys.modules[__name__])
    allocated={r['source_id']:r['number'] for r in result['automatic_tool_number_allocation']['assigned']}
    for key,tool in out.items():
        _finish_new_tool_registers(tool,allocated[key],_core._nx()[2])
        tool.SetUserAttribute('XC_TOOL_SOURCE_ID',-1,key,nx.Update.Option.Now)
        if tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)!=key:
            raise Unsupported('Automatic tool source identity did not persist')
    return out


def _read_auto_tool_binding(op,tool,spec,nx,uf):
    if spec['kind']=='frame_source_chamfer':
        return _frame_source.require_backend(spec).binding(op,tool,spec,nx,uf,sys.modules[__name__])
    if spec['auto_tool'].get('family') in _hole_tools.FAMILIES:
        return _hole_tools.binding(op,tool,spec,nx,uf,sys.modules[__name__])
    actual=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
    _assert_equal(int(actual.Tag),int(tool.Tag),'generated automatic operation tool parent')
    _assert_equal(int(actual.OwningPart.Tag),int(op.OwningPart.Tag),'automatic tool owning part')
    values={str(k):float(uf.Param.AskDoubleValue(tool.Tag,k)) for k in (1000,1001,1002,1005)}
    d=spec['auto_tool']['dimensions_mm']
    _assert_numbers([values[str(k)] for k in (1000,1001,1002,1005)],[d['D'],d['L'],d['FL'],d['R']],
                    'generated automatic tool shape')
    metadata=_auto_tools.native_mill_metadata(spec['auto_tool'])
    with _core._builder(tool.OwningPart.CAMSetup.CAMGroupCollection.CreateMillToolBuilder(tool)) as b:
        _assert_numbers([float(b.TlNumFlutesBuilder.Value),float(b.TlShankDiaBuilder.Value)],
                        [metadata['flute_count'],metadata['shank_diameter_mm']],
                        'generated automatic source flute count and shank')
    values['flute_count']=metadata['flute_count']
    values['shank_diameter_mm']=metadata['shank_diameter_mm']
    return dict(tool_tag=int(actual.Tag),tool_name=actual.Name,source_name=spec['auto_tool']['name'],
                source_id=spec['auto_tool']['selected_id'],parameters=values,verified=True)


def _create_ball_tool(part, setup, nx, c, result):
    c = dict(c, **(c.get('ball_tool') or {}))
    cam, groups = nx.CAM, setup.CAMGroupCollection
    before = {int(x.Tag) for x in groups}
    name = c["name_prefix"]+"_BALL_TOOL"
    if any(str(x.Name) == name for x in groups):
        raise Unsupported("Ball tool name already exists: " + name)
    tool = groups.CreateTool(setup.GetRoot(cam.CAMSetup.View.MachineTool), "mill_planar", "MILL",
                             cam.NCGroupCollection.UseDefaultName.FalseValue, name)
    _owned_new(tool, part, before)
    result["created"].append(dict(name=str(tool.Name), tag=int(tool.Tag), kind="ball_tool"))
    setup.SetTemplateStatus([tool], False, False)
    fields = dict(TlDiameterBuilder=c["tool_diameter"], TlCor1RadBuilder=c["tool_diameter"]/2,
                  TlFluteLnBuilder=c["flute_length"], TlHeightBuilder=c["tool_length"],
                  TlShankDiaBuilder=c["tool_diameter"], TlNumFlutesBuilder=2, TlNumberBuilder=2, TlAdjRegBuilder=2)
    with _core._builder(groups.CreateMillToolBuilder(tool)) as b:
        for key, value in fields.items():
            _core._value(b, key, value)
        _core._commit(b)
    with _core._builder(groups.CreateMillToolBuilder(tool)) as b:
        for key, value in fields.items():
            _assert_numbers([float(getattr(b, key).Value)], [value], "ball tool "+key)
    result["ball_tool_readback"] = dict(tag=int(tool.Tag), name=name, parameters=fields,
                                        form="ball: corner radius equals half diameter", holder_verified=False)
    return tool



def _area_controls(area,spec,cam):
    full=(spec.get('finish_region') or {}).get('area_containment')=='all'
    if full:
        return (cam.DmAmBuilder.SteepOptTypes.SteepAndNonsteep,
                area.NonSteepCutting.CutPattern,area.NonSteepCutting.Stepover,'SteepAndNonsteep')
    return (cam.DmAmBuilder.SteepOptTypes.NonSteepNonDirectional,
            area.NonSteepCutting.CutPattern,area.NonSteepCutting.Stepover,'NonSteepNonDirectional')


def _configure_shallow(b, spec, selected, body, nx, c, direction, plane, clearance_origin):
    """AREA_MILL has SurfaceContour/NonSteep/NcmSc builders, not planar NCM."""
    cam = nx.CAM
    b.DriveMethod = cam.SurfaceContourBuilder.DriveMethodTypes.AreaMilling
    _core._geometry_binding(b, "PartGeometry", [body])
    _core._geometry(b, "CutAreaGeometry", selected, 0., c["surface_tolerance"])
    b.ToolAxisFixed.ToolAxisType = cam.ToolAxisFixed.Types.Fixed
    b.ToolAxisFixed.Vector = direction
    b.ProjectionVector.DpmProjType = cam.ProjVecCiBuilder.DpmProjTypes.ProjVecToolAxis
    cp = b.CutParameters
    _core._length_value(cp, "PartStock", 0., cam)
    # IPW is disabled using official UF351 after Commit; avoid binding-language
    # differences in spelling the reserved None enum member.
    cp.Tolerances.InheritanceStatus = False
    cp.Tolerances.Value0 = c["surface_tolerance"]
    cp.Tolerances.Value1 = c["surface_tolerance"]
    area = b.DmareaMillingBuilder
    mode,pattern,step,_ = _area_controls(area,spec,cam)
    area.AmSteepOption = mode
    _core._value(area, "SteepAngle", c["steep_angle"])
    pattern.CutPattern = cam.CutPatternBuilder.Types.ZigZag
    step.StepoverType = cam.StepoverBuilder.StepoverTypes.Constant
    _core._length_value(step, "DistanceBuilder", c["surface_stepover"], cam, True)
    if (spec.get('finish_region') or {}).get('area_containment')=='all':
        area.SteepOverlapOption=True
        area.SteepOverlapType=cam.DmAmBuilder.SteepOverlapOptTypes.Angle
        _core._value(area,"SteepOverlapAngle",spec['finish_region']['overlap_angle_degrees'])
        steep=area.SteepCutting
        steep.CutPattern.CutPattern=cam.CutPatternBuilder.Types.ZlevelZig
        steep.CutLevelType=cam.AreaMillingSteepContainment.CutLevelTypes.Constant
        # NX2412 requires this write to persist distance/units, but its fresh
        # getter returns None(0). Verify CutLevelType plus the persisted mm below.
        steep.DepthPerCut.StepoverType=cam.StepoverBuilder.StepoverTypes.Constant
        _core._length_value(steep.DepthPerCut,"DistanceBuilder",c["finish_stepdown"],cam,True)
    b.FeedsBuilder.SpindleRpmToggle = 1
    _core._value(b.FeedsBuilder, "SpindleRpmBuilder", c["spindle_rpm"])
    for key, value in _feeds(c).items():
        getattr(b.FeedsBuilder, key).Unit = cam.FeedRateUnit.PerMinute
        _core._value(b.FeedsBuilder, key, value)
    nc = b.NonCuttingBuilder
    nc.CollisionCheck = True
    spec["auxiliary_geometry"]["surface_clearance_plane_tags"] = []
    def clearance(field):
        obj = plane(clearance_origin[2])
        spec["auxiliary_geometry"]["surface_clearance_plane_tags"].append(int(obj.Tag))
        field.ClearanceType = cam.NcmClearanceBuilder.ClearanceTypes.Plane
        field.PlaneXform = obj
    clearance(nc.TransferCommonClearanceBuilder)
    for name in ("TransferWithinRegionsBuilder", "TransferBetweenRegionsBuilder", "TransferInitialFinalBuilder"):
        transfer = getattr(nc, name)
        transfer.ApproachMethod = cam.NcmTransferBuilder.AppDepMethodTypes.ToolAxisClearance
        transfer.DepartureMethod = cam.NcmTransferBuilder.AppDepMethodTypes.ToolAxisClearance
        clearance(transfer.ApproachClearanceBuilder)
        clearance(transfer.DepartureClearanceBuilder)
        if name != "TransferInitialFinalBuilder":
            transfer.TraverseType = cam.NcmTransferBuilder.TraverseTypes.ShortestToClearance
            clearance(transfer.TraverseClearanceBuilder)


def _shallow_readback(b, spec, body, nx, c, clearance_origin):
    cam = nx.CAM
    spec['thread_stock_readback']=_hole_intents.read_stock(b,spec,body,sys.modules[__name__])
    _assert_equal(_core._tags(b.CutAreaGeometry), sorted(spec["face_tags"]), "surface cut area faces")
    _assert_equal(b.DriveMethod, cam.SurfaceContourBuilder.DriveMethodTypes.AreaMilling, "surface drive method")
    _assert_equal(b.ToolAxisFixed.ToolAxisType, cam.ToolAxisFixed.Types.Fixed, "surface fixed axis")
    _assert_numbers(_xyz(b.ToolAxisFixed.Vector.Vector), [0., 0., 1.], "surface tool axis")
    _assert_equal(b.ProjectionVector.DpmProjType, cam.ProjVecCiBuilder.DpmProjTypes.ProjVecToolAxis, "surface projection")
    stock = _core._length_readback(b.CutParameters, "PartStock", 0., cam)
    tol = b.CutParameters.Tolerances
    _assert_equal(bool(tol.InheritanceStatus), False, "surface tolerance inheritance")
    _assert_numbers([float(tol.Value0), float(tol.Value1)], [c["surface_tolerance"]]*2, "surface tolerance")
    area = b.DmareaMillingBuilder
    mode,pattern,step,containment = _area_controls(area,spec,cam)
    _assert_equal(area.AmSteepOption, mode, "surface area containment")
    _assert_numbers([float(area.SteepAngle.Value)], [c["steep_angle"]], "surface steep threshold")
    _assert_equal(bool(area.SteepAngle.InheritanceStatus), False, "surface angle inheritance")
    _assert_equal(pattern.CutPattern, cam.CutPatternBuilder.Types.ZigZag, "surface area pattern")
    _assert_equal(step.StepoverType, cam.StepoverBuilder.StepoverTypes.Constant, "surface step mode")
    step_rec = _core._length_readback(step, "DistanceBuilder", c["surface_stepover"], cam, True)
    if (spec.get('finish_region') or {}).get('area_containment')=='all':
        _assert_equal(bool(area.SteepOverlapOption),True,"combined surface overlap enabled")
        _assert_equal(area.SteepOverlapType,cam.DmAmBuilder.SteepOverlapOptTypes.Angle,"combined surface overlap type")
        _assert_numbers([float(area.SteepOverlapAngle.Value)],[spec['finish_region']['overlap_angle_degrees']],"combined surface overlap degrees")
        _assert_equal(bool(area.SteepOverlapAngle.InheritanceStatus),False,"combined surface overlap inheritance")
        steep=area.SteepCutting
        _assert_equal(steep.CutPattern.CutPattern,cam.CutPatternBuilder.Types.ZlevelZig,"combined surface steep pattern")
        _assert_equal(steep.CutLevelType,cam.AreaMillingSteepContainment.CutLevelTypes.Constant,"combined surface cut level")
        _assert_equal(str(steep.DepthPerCut.StepoverType),"0","combined surface depth builder has no independent step mode")
        spec['combined_steep_stepdown_readback']=_core._length_readback(steep.DepthPerCut,"DistanceBuilder",c["finish_stepdown"],cam,True)
    _assert_equal(int(b.FeedsBuilder.SpindleRpmToggle), 1, "surface spindle enabled")
    _assert_numbers([float(b.FeedsBuilder.SpindleRpmBuilder.Value)], [c["spindle_rpm"]], "surface RPM")
    feed_rec = {}
    for key, expected in _feeds(c).items():
        target = getattr(b.FeedsBuilder, key)
        _assert_numbers([float(target.Value)], [expected], "surface "+key)
        _assert_equal(target.Unit, cam.FeedRateUnit.PerMinute, "surface feed unit "+key)
        feed_rec[key] = float(target.Value)
    nc = b.NonCuttingBuilder
    _assert_equal(bool(nc.CollisionCheck), True, "surface noncutting collision check")
    def check_clearance(field):
        _assert_equal(field.ClearanceType, cam.NcmClearanceBuilder.ClearanceTypes.Plane, "surface clearance plane type")
        _assert_numbers(_xyz(field.PlaneXform.Origin), clearance_origin, "surface clearance origin")
        _assert_numbers(_xyz(field.PlaneXform.Normal), [0., 0., 1.], "surface clearance normal")
    check_clearance(nc.TransferCommonClearanceBuilder)
    for name in ("TransferWithinRegionsBuilder", "TransferBetweenRegionsBuilder", "TransferInitialFinalBuilder"):
        transfer = getattr(nc, name)
        _assert_equal(transfer.ApproachMethod, cam.NcmTransferBuilder.AppDepMethodTypes.ToolAxisClearance, name+" approach")
        _assert_equal(transfer.DepartureMethod, cam.NcmTransferBuilder.AppDepMethodTypes.ToolAxisClearance, name+" departure")
        check_clearance(transfer.ApproachClearanceBuilder)
        check_clearance(transfer.DepartureClearanceBuilder)
        if name != "TransferInitialFinalBuilder":
            _assert_equal(transfer.TraverseType, cam.NcmTransferBuilder.TraverseTypes.ShortestToClearance, name+" traverse")
            check_clearance(transfer.TraverseClearanceBuilder)
    if not b.Validate():
        raise Unsupported("Committed AREA_MILL Validate returned false")
    return dict(part_body_tags=[int(body.Tag)],part_geometry_tags=_core._tags(b.PartGeometry),
                part_geometry_representation=spec['thread_stock_readback']['geometry_representation'],cut_area_face_tags=sorted(spec["face_tags"]),
                drive_method="AreaMilling", containment=containment, tool_axis=[0., 0., 1.],
                steep_angle_degrees=c["steep_angle"], stock=stock, surface_stepover=step_rec,
                combined_surface=(dict(overlap_enabled=bool(area.SteepOverlapOption),
                    overlap_angle_degrees=float(area.SteepOverlapAngle.Value),
                    vertical_step=copy.deepcopy(spec['combined_steep_stepdown_readback']))
                    if (spec.get('finish_region') or {}).get('area_containment')=='all' else None),
                clearance_origin_abs=list(clearance_origin), feeds=feed_rec, ipw=False,
                surface_tolerance_mm=c["surface_tolerance"], scallop_height_verified=False, surface_coverage_verified=False)


def _shallow_native_controls(op, uf, configure=False):
    # Official uf_param_indices.h: 351=0 is no previous IPW, 265 is part side stock.
    if configure:
        uf.Param.SetIntValue(op.Tag, 351, 0)
    ipw = int(uf.Param.AskIntValue(op.Tag, 351))
    stock = float(uf.Param.AskDoubleValue(op.Tag, 265))
    _assert_equal(ipw, 0, "AREA_MILL UF351 no IPW")
    _assert_numbers([stock], [0.], "AREA_MILL UF265 zero part stock")
    return dict(ipw_type=ipw, part_stock_mm=stock, source="NX2412 uf_param_indices.h:351/265")
