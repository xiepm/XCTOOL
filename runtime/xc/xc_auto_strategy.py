"""046 offline original-configuration candidates and independent resolved routes.

No NX/core/UI/API imports. The default strict policy is independent and rejects
overlapping blocks. Explicit source_1c9590 recovers frame matching precedence;
neither policy establishes native geometric recognizer equivalence.
See research/auto_strategy_v046/INTERFACE.md for the parent integration contract.
Only load_* functions read files; matching/resolution do not mutate inputs.
"""
import csv
import hashlib
import json
import math
from pathlib import Path

import xc_ms_strategy as frame_reader
from cam_tool_selection import CANDIDATE_SCHEMA, MACROS, choose_tool

VERSION = "0.4.6-offline-candidate"
SCHEMA = "xc.auto_strategy.v046"
ROOT = Path(__file__).resolve().parent
HOLE_SOURCE = ROOT / "reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/模圣零件-孔加工示范配置.csv"
HOLE_SHA256 = "247809abf39c920d96fe4c0baeb7c708bcc330606ea79af328b99ea31c542cc2"
DIMENSIONS = ("length_mm", "width_mm", "depth_mm", "inner_radius_mm", "bottom_radius_mm")
VALUE_KEYS = ("spindle_rpm", "cut_feed", "depth_per_cut", "stepover", "side_stock", "floor_stock")
KIND_CODES = {201: "floor_finish", 202: "shallow_finish", 203: "steep_finish",
              204: "floor_finish", 205: "rough", 301: "rough",
              302: "floor_finish", 303: "steep_finish"}
# Exact names and classes in reports/ms_frame_template_native_20261126.json.
TYPE_NAMES = {
    "型腔开放": "CavityMilling", "型腔封闭": "CavityMilling",
    "等高层切顺铣": "ZLevelMilling", "等高开放往复": "ZLevelMilling",
    "等高螺旋": "ZLevelMilling", "面铣开放": "FaceMilling",
    "面铣封闭": "FaceMilling", "CONVEX_TOP_SUR": "SurfaceContour",
}
KIND_TYPES = {"rough": "CavityMilling", "steep_finish": "ZLevelMilling",
              "floor_finish": "FaceMilling", "shallow_finish": "SurfaceContour"}
MATCH_POLICY = {
    "identity": "independent_conservative_v1",
    "ranges": "positive endpoints active; zero unbounded; inclusive; no tolerance",
    "priority": "none; unique fully-known block only",
    "height": "caller depth_mm interpreted as CSV height; not recovered original metric",
    "units": "explicit caller mm convention; original source units unknown",
    "subtype": "exact, not wildcard; missing is unknown",
    "slope_and_attributes": "unknown when active; native consumption not established",
}


class AutoStrategyError(ValueError):
    """Malformed input; distinct from an ordinary no-match or unknown result."""


def _copy(value):
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, OverflowError) as exc:
        raise AutoStrategyError("finite JSON data required") from exc


def _number(value, key, minimum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AutoStrategyError("finite number required: " + key)
    try:
        valid = math.isfinite(value)
    except OverflowError:
        valid = False
    if not valid or (minimum is not None and value < minimum):
        raise AutoStrategyError("invalid finite value: " + key)
    return value


def _integer(value, key):
    if type(value) is not int or value < 0:
        raise AutoStrategyError("nonnegative integer required: " + key)
    return value


def _source_number(text):
    try:
        value = float(text)
    except (TypeError, ValueError) as exc:
        raise AutoStrategyError("invalid source numeric literal: " + str(text)) from exc
    return _number(value, "source", 0)


def _diag(code, **details):
    return dict(code=code, **details)


def _catalog(source, domain, units):
    if units != "mm":
        raise AutoStrategyError("explicit interpretation_units='mm' required")
    return dict(schema=SCHEMA, version=VERSION, domain=domain, source=_copy(source),
                source_units=None, interpretation_units=units, blocks=[], rows=[],
                match_policy=_copy(MATCH_POLICY), native_verified=False)


def frame_catalog(parsed, *, interpretation_units, selection_policy='strict'):
    """Pure normalization of xc_ms_strategy.parse_strategy_file() v4 output."""
    parsed = _copy(parsed)
    if selection_policy not in ('strict','source_1c9590'):
        raise AutoStrategyError('unknown frame selection_policy')
    if parsed.get("version") != 4:
        raise AutoStrategyError("only exact frame v4/30-column schema supported")
    out = _catalog(parsed["source"], "frame", interpretation_units)
    if selection_policy == 'source_1c9590':
        from xc_frame_source_matching import MATCH_POLICY as source_policy
        out['match_policy'] = _copy(source_policy)
    out["bound_tool_library"] = parsed.get("bound_tool_library")
    for b in parsed["blocks"]:
        cells = b["recognition"]["cells"]
        if len(cells) != 16:
            raise AutoStrategyError("frame recognition requires 16 columns")
        numbers = [_source_number(v) for v in cells[:14]]
        if numbers[0] != int(numbers[0]) or numbers[13] != int(numbers[13]):
            raise AutoStrategyError("recognition mode/color must be integers")
        ranges = {name: numbers[1 + 2*i:3 + 2*i] for i, name in enumerate(DIMENSIONS)}
        for low, high in ranges.values():
            if selection_policy == 'strict' and high > 0 and low > high:
                raise AutoStrategyError("reversed active source range")
        out["blocks"].append(dict(
            id=parsed["source"]["sha256"] + ":" + str(b["line"]),
            source=dict(parsed["source"], line=b["line"]), name=b["name"],
            family=int(b["system_type"]), subtype=int(b["subtype"]),
            recognition=dict(line=b["recognition"]["line"], cells=cells,
                             mode=int(numbers[0]), ranges=ranges,
                             slope_range=numbers[11:13], color=int(numbers[13]),
                             attribute_title=cells[14], attribute_value=cells[15]),
            row_lines=b["row_lines"]))
    for r in parsed["rows"]:
        if len(r["cells"]) != 30 or set(r["fields"]) != set(frame_reader.FIELDS):
            raise AutoStrategyError("frame strategy requires exact known 30-column schema")
        if list(r["cells"]) != [r["fields"][k] for k in frame_reader.FIELDS]:
            raise AutoStrategyError("row fields/cells disagree")
        row = _copy(r)
        row["block_id"] = parsed["source"]["sha256"] + ":" + str(r["source"]["block_line"])
        out["rows"].append(row)
    return out


def load_frame_catalog(path=frame_reader.SOURCE, *, interpretation_units, expected_sha256=None, selection_policy='strict'):
    """Read-only convenience; default demonstration file is SHA pinned."""
    if Path(path).resolve() == frame_reader.SOURCE.resolve() and expected_sha256 is None:
        expected_sha256 = frame_reader.SOURCE_SHA256
    raw=Path(path).read_bytes()
    if any(line.split(b',',1)[0]==b'version=6' for line in raw.splitlines()):
        if interpretation_units!='mm' or (expected_sha256 is not None and hashlib.sha256(raw).hexdigest()!=expected_sha256):
            raise AutoStrategyError('explicit mm and unchanged frame table required')
        import xc_frame_source_program as frame
        return frame._v6_catalog(raw,str(Path(path).resolve()))
    return frame_catalog(frame_reader.parse_strategy_file(path, expected_sha256=expected_sha256),
                         interpretation_units=interpretation_units, selection_policy=selection_policy)


def hole_catalog(data, source_path, *, interpretation_units, expected_sha256=None):
    """Pure v3 hole candidate reader. Preserve 18-header/19-data schema conflict.

    Only the unchanged first six strategy columns are named. The remaining
    thirteen cells stay opaque; no guessed column insertion or depth semantics.
    """
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise AutoStrategyError("source_sha256_mismatch")
    if any(line.split(b',',1)[0] in (b'version=1',b'version=4') for line in data.splitlines()):
        import xc_hole_strategy as holes
        result=holes.parse_selected_table(data,source_path=str(source_path),interpretation_units=interpretation_units,expected_sha256=digest)
        result.update(domain='hole',schema=SCHEMA,source_version=result['version'],version=VERSION)
        for b in result['blocks']:
            for seg in b['segments']:
                seg['ranges']=dict(diameter_mm=seg['diameter_range'],depth_mm=seg['depth_range'])
        return result
    out = _catalog(dict(path=str(source_path), sha256=digest, encoding="gb18030"),
                   "hole", interpretation_units)
    block = None
    version = None
    in_strategies = False
    for line, text in enumerate(data.decode("gb18030").splitlines(), 1):
        if not text.strip():
            continue
        if text.startswith("#策略名称,"):
            header = next(csv.reader([text[1:]], strict=True))
            if len(header) != 18 or block is None:
                raise AutoStrategyError("unknown hole strategy header")
            block["strategy_header"] = header
            in_strategies = True
            continue
        if text.startswith("#"):
            continue
        cells = next(csv.reader([text], strict=True))
        if cells == ["version=3"] and version is None:
            version = 3
            continue
        if version != 3:
            raise AutoStrategyError("only hole version=3 supported")
        if cells[0].startswith("绑定刀库="):
            if len(cells) != 1 or block is not None:
                raise AutoStrategyError("invalid hole library binding")
            out["bound_tool_library"] = dict(raw=cells[0].split("=", 1)[1], line=line)
        elif cells[0] == "[MSHOLE]":
            if len(cells) != 3:
                raise AutoStrategyError("invalid hole block")
            block = dict(id=digest + ":" + str(line), name=cells[1], family=int(cells[2]),
                         source=dict(out["source"], line=line), segments=[], row_lines=[])
            out["blocks"].append(block)
            in_strategies = False
        elif block is None:
            raise AutoStrategyError("hole data without block")
        elif not in_strategies:
            if len(cells) != 7:
                raise AutoStrategyError("hole segment requires seven columns")
            nums = [_source_number(x) for x in cells[:5]]
            if any(hi > 0 and lo > hi for lo, hi in (nums[:2], nums[2:4])):
                raise AutoStrategyError("reversed hole segment range")
            if nums[4] != int(nums[4]):
                raise AutoStrategyError("hole color must be integer")
            block["segments"].append(dict(line=line, cells=cells,
                ranges={"diameter_mm": nums[:2], "depth_mm": nums[2:4]},
                color=int(nums[4]), attribute_title=cells[5], attribute_value=cells[6]))
        else:
            if len(cells) != 19:
                raise AutoStrategyError("unsupported hole row width; expected observed 19")
            row = dict(id=digest + ":" + str(block["source"]["line"]) + ":" + str(line),
                       block_id=block["id"], cells=cells, raw_line=text,
                       source=dict(out["source"], line=line, block_line=block["source"]["line"],
                                   row_sha256=hashlib.sha256(text.encode("gb18030")).hexdigest()),
                       fields=dict(zip(("name", "template", "subtype", "process_type",
                                        "hole_segment", "tool_name"), cells[:6])),
                       opaque_tail=cells[6:], schema_status="unresolved_18_header_19_record")
            block["row_lines"].append(line)
            out["rows"].append(row)
    if not out["blocks"] or any(not b["row_lines"] for b in out["blocks"]):
        raise AutoStrategyError("incomplete hole strategy blocks")
    # The actual demonstration file contains two M16 blocks without any segment
    # rows. Preserve them as UNKNOWN; an empty predicate must never match all holes.
    for block in out["blocks"]:
        block["recognition_status"] = "available" if block["segments"] else "missing_segments"
    return out


def load_hole_catalog(path=HOLE_SOURCE, *, interpretation_units, expected_sha256=None):
    if Path(path).resolve() == HOLE_SOURCE.resolve() and expected_sha256 is None:
        expected_sha256 = HOLE_SHA256
    return hole_catalog(Path(path).read_bytes(), str(Path(path).resolve()),
                        interpretation_units=interpretation_units, expected_sha256=expected_sha256)


def _feature(feature):
    f = _copy(feature)
    if not isinstance(f, dict) or not isinstance(f.get("id"), str) or not f["id"]:
        raise AutoStrategyError("feature requires nonempty string id")
    if f.get("domain", "frame") not in ("frame", "hole"):
        raise AutoStrategyError("unknown feature domain")
    for key in ("family", "subtype", "color"):
        if f.get(key) is not None:
            _integer(f[key], key)
    for key in DIMENSIONS + ("slope_angle", "diameter_mm"):
        if f.get(key) is not None:
            _number(f[key], key, 0)
    if f.get("units", "mm") != "mm":
        raise AutoStrategyError("feature units must be mm")
    return f


def _conditions(values, recognition, prefix=""):
    checks = []
    for key, (low, high) in recognition["ranges"].items():
        if low == high == 0:
            continue
        actual = values.get(key)
        if actual is not None:
            _number(actual, key, 0)
        state = "unknown" if actual is None else (
            "no_match" if (low > 0 and actual < low) or (high > 0 and actual > high) else "match")
        checks.append(dict(field=prefix + key, bounds=[low, high], actual=actual, status=state))
    color = recognition["color"]
    if color:
        actual = values.get("color")
        if actual is not None:
            _integer(actual, "color")
        checks.append(dict(field=prefix + "color", expected=color, actual=actual,
                           status="unknown" if actual is None else "match" if actual == color else "no_match"))
    if recognition["attribute_title"] or recognition["attribute_value"]:
        checks.append(dict(field=prefix + "attributes", status="unknown",
                           reason="original_attribute_predicate_unresolved",
                           raw=[recognition["attribute_title"], recognition["attribute_value"]]))
    if any(recognition.get("slope_range", [])):
        checks.append(dict(field="slope_angle", status="unknown", reason="source_angle_unit_and_predicate_unresolved"))
    return checks


def _state(checks):
    states = {c["status"] for c in checks}
    return "no_match" if "no_match" in states else "unknown" if "unknown" in states else "match"


def _row_intent(row, domain):
    f = row["fields"]
    if domain == "hole":
        return "holes", None, [_diag("HOLE_SCHEMA_UNRESOLVED", header_columns=18, record_columns=19)]
    try:
        code = int(f["process_type"])
    except ValueError:
        return None, None, [_diag("UNSUPPORTED_PROCESS_CODE", raw=f["process_type"])]
    kind = KIND_CODES.get(code)
    nx_type = TYPE_NAMES.get(f["subtype"]) if f["template"] == "ms_cam_frame" else None
    diagnostics = []
    if kind is None:
        diagnostics.append(_diag("UNSUPPORTED_PROCESS_CODE", raw=f["process_type"]))
    if nx_type is None or (kind and nx_type != KIND_TYPES[kind]):
        diagnostics.append(_diag("TEMPLATE_PROCESS_TYPE_UNRESOLVED", process_code=code,
                                 template=f["template"], subtype=f["subtype"]))
    return kind, "NXOpen.CAM." + nx_type if nx_type else None, diagnostics


def match_feature(feature, catalog, *, selection_policy='strict'):
    """Return all surviving rows. Unknowns never authorize automatic selection.

    Parent geometry facts are copied but not certified. No bbox/name heuristic,
    subtype default, first-match precedence, global-operation fallback or NX call.
    """
    f = _feature(feature)
    catalog = _copy(catalog)
    if catalog.get("schema") != SCHEMA or catalog.get("interpretation_units") != "mm":
        raise AutoStrategyError("expected normalized explicit-mm strategy catalog")
    if selection_policy == 'source_1c9590':
        import xc_frame_source_matching as source_matching
        return source_matching.match(f,catalog,schema=SCHEMA,version=VERSION,row_intent=_row_intent)
    if selection_policy != 'strict':
        raise AutoStrategyError('unknown frame selection_policy')
    domain = f.get("domain", "frame")
    result = dict(schema=SCHEMA, version=VERSION, feature_id=f["id"], status="no_match",
                  selected_block_id=None, blocks=[], candidates=[], diagnostics=[],
                  match_policy=_copy(MATCH_POLICY), source=catalog["source"],
                  native_verified=False, original_semantics_complete=False)
    if domain != catalog["domain"]:
        result["diagnostics"].append(_diag("DOMAIN_MISMATCH"))
        return result
    for b in catalog["blocks"]:
        checks = [dict(field="family", expected=b["family"], actual=f.get("family"),
                       status="unknown" if f.get("family") is None else
                       "match" if f["family"] == b["family"] else "no_match")]
        if domain == "frame":
            checks.append(dict(field="subtype", expected=b["subtype"], actual=f.get("subtype"),
                               status="unknown" if f.get("subtype") is None else
                               "match" if f["subtype"] == b["subtype"] else "no_match"))
            if b["recognition"]["mode"] != 0:
                checks.append(dict(field="recognition_mode", status="unknown", reason="unrecovered_mode"))
            checks.extend(_conditions(f, b["recognition"]))
        else:
            segments = f.get("segments")
            if not b["segments"]:
                checks.append(dict(field="source_segments", status="unknown", reason="source_block_missing_segments"))
            elif segments is None:
                checks.append(dict(field="segments", status="unknown", reason="ordered_segments_required"))
            elif not isinstance(segments, list) or not all(isinstance(s, dict) for s in segments):
                raise AutoStrategyError("segments must be a list of mappings")
            elif len(segments) != len(b["segments"]):
                checks.append(dict(field="segment_count", status="no_match"))
            else:
                for i, (values, recognition) in enumerate(zip(segments, b["segments"])):
                    checks.extend(_conditions(values, recognition, "segments[%d]." % i))
        if not b["row_lines"]:
            checks.append(dict(field="strategy_rows", status="unknown", reason="missing_strategy_rows"))
        result["blocks"].append(dict(id=b["id"], name=b["name"], source=b["source"],
                                      status=_state(checks), conditions=checks))
    matches = [b for b in result["blocks"] if b["status"] == "match"]
    unknowns = [b for b in result["blocks"] if b["status"] == "unknown"]
    if len(matches) > 1:
        result["status"] = "ambiguous"
        result["diagnostics"].append(_diag("OVERLAPPING_BLOCKS", ids=[b["id"] for b in matches]))
    elif unknowns:
        result["status"] = "unknown"
        result["diagnostics"].append(_diag("UNRESOLVED_MATCH_CONDITIONS", ids=[b["id"] for b in unknowns]))
    elif len(matches) == 1:
        result.update(status="matched", selected_block_id=matches[0]["id"])
    by_id = {b["id"]: b for b in result["blocks"]}
    for row in catalog["rows"]:
        block = by_id[row["block_id"]]
        if block["status"] == "no_match":
            continue
        kind, expected_type, diags = _row_intent(row, domain)
        result["candidates"].append(dict(
            id=row["id"], feature_id=f["id"], feature=_copy(f), block_id=block["id"],
            source=row["source"], fields=row["fields"], raw_cells=row["cells"], domain=domain,
            kind=kind, match_status=block["status"], selected=block["id"] == result["selected_block_id"],
            template=row["fields"]["template"], subtype=row["fields"]["subtype"],
            expected_nx_type=expected_type, diagnostics=diags, match_conditions=block["conditions"],
            bound_tool_library=catalog.get("bound_tool_library"),
            native_verified=False, original_semantics_complete=False))
    return result


def match_features(features, catalog):
    """Pure batch; retain caller feature order and per-feature source row order."""
    if not isinstance(features, list):
        raise AutoStrategyError("features must be a list")
    checked = [_feature(f) for f in features]
    if len({f["id"] for f in checked}) != len(checked):
        raise AutoStrategyError("duplicate feature id")
    return dict(schema=SCHEMA, version=VERSION,
                features=[match_feature(f, catalog) for f in checked], native_verified=False)


def inspect_auto_rule(raw):
    """Describe, never evaluate, D/R/H/D-FTR expressions and unknown S/rounding."""
    if not isinstance(raw, str):
        raise AutoStrategyError("automatic rule must be a string")
    return dict(raw=raw, status="requires_resolved_bounds", applied=False,
                recognized_tokens=[token for token in ("[D:", "[R:", "[H:", "[D-FTR:") if token in raw],
                feature_scalar_S=None, source_units=None, rounding=None,
                reason="no_feature_scalar_or_expression_evaluation; caller supplies six resolved bounds")


def _tool_geometry(tool):
    fields = ("diameter_mm", "tool_length_mm", "flute_length_mm", "corner_radius_mm")
    d, length, flute, radius = [_number(tool.get(k), k, 0) for k in fields]
    if min(d, length, flute) <= 0 or flute > length or radius > d / 2:
        raise AutoStrategyError("invalid tool geometry")
    shape = "flat" if radius == 0 else "ball" if radius == d / 2 else "bull_nose"
    if tool.get("class_code") != {"flat": 101, "ball": 102, "bull_nose": 103}[shape]:
        raise AutoStrategyError("tool class/shape inconsistent or unsupported")
    return dict(id=tool["id"], name=tool["name"], tool_shape=shape, tool_diameter=d,
                tool_length=length, flute_length=flute, corner_radius=radius)


def resolve_route(candidate, *, tool_catalog, current_values, geometry_binding,
                  supported_types, resolved_bounds=None):
    """Resolve a selected original row with explicit independent parent inputs.

    No original child/units/offset inheritance, no hidden fallback. 'resolved'
    means integration data only, not native approval. See the interface document.
    Named reference tools and macro ties remain blocked until their contracts
    are implemented. FaceMilling is not silently converted to PlanarMilling.
    """
    result = dict(schema=SCHEMA, version=VERSION, status="blocked", route=None,
                  diagnostics=[], native_verified=False, original_semantics_complete=False)
    try:
        c = _copy(candidate)
        if not isinstance(c, dict) or not isinstance(supported_types, dict):
            raise AutoStrategyError("candidate and supported_types must be mappings")
        if c.get("selected") is not True or c.get("match_status") != "match":
            raise AutoStrategyError("selected fully-known unique block required")
        if c.get("domain") != "frame" or c.get("diagnostics"):
            raise AutoStrategyError("unresolved source schema or operation/template mapping")
        if (set(c["fields"]) != set(frame_reader.FIELDS) or
                c.get("raw_cells") != [c["fields"][key] for key in frame_reader.FIELDS]):
            raise AutoStrategyError("candidate raw cells/fields disagree")
        kind, nx_type, diags = _row_intent(dict(fields=c["fields"]), "frame")
        if diags or kind != c.get("kind") or nx_type != c.get("expected_nx_type"):
            raise AutoStrategyError("inconsistent candidate operation intent")
        if nx_type not in supported_types.get(kind, []):
            raise AutoStrategyError("parent builder does not support exact source NX type: " + str(nx_type))
        binding = _copy(geometry_binding)
        if (not isinstance(binding, dict) or binding.get("feature_id") != c["feature_id"] or binding.get("kind") != kind
                or not binding.get("evidence")):
            raise AutoStrategyError("explicit per-feature/kind geometry binding evidence required")
        reach = _number(binding.get("required_reach_mm"), "required_reach_mm", 0)
        f = c["fields"]
        if f["reference_tool"]:
            raise AutoStrategyError("reference-tool/native previous-operation semantics unresolved: " + f["reference_tool"])
        if f["face_color"] or f["face_attribute"]:
            raise AutoStrategyError("row-level face subset predicate not replayed")
        catalog = _copy(tool_catalog)
        if (not isinstance(catalog, dict) or catalog.get("schema") != CANDIDATE_SCHEMA
                or catalog.get("units") != "mm" or not catalog.get("source")):
            raise AutoStrategyError("explicit normalized mm tool catalog with source required")
        tools = catalog.get("tools")
        if not isinstance(tools, list) or not all(isinstance(t, dict) for t in tools):
            raise AutoStrategyError("tools must be a list")
        ids = [t.get("id") for t in tools]
        if any(type(i) not in (str, int) or i == "" for i in ids) or len(set(ids)) != len(ids):
            raise AutoStrategyError("unique nonempty tool ids required")
        if f["tool_name"] in MACROS:
            selection = choose_tool(catalog, f["tool_name"], resolved_bounds, int(f["tool_use"]))
            result["tool_selection"] = selection
            result["auto_rule"] = inspect_auto_rule(f["auto_tool_rule"])
            if not selection["ok"]:
                raise AutoStrategyError("automatic tool selection unresolved or no eligible tool")
            if len(selection["largest_tie_ids"]) != 1:
                raise AutoStrategyError("ambiguous equal-diameter automatic tools")
            original_tool = selection["selected"]
        elif not f["tool_name"] or "{" in f["tool_name"]:
            raise AutoStrategyError("unsupported tool expression")
        else:
            named = [t for t in tools if t.get("name") == f["tool_name"]]
            if len(named) != 1:
                raise AutoStrategyError("missing or ambiguous exact named tool: " + f["tool_name"])
            original_tool = named[0]
        tool = _tool_geometry(original_tool)
        if tool["flute_length"] < reach:
            raise AutoStrategyError("tool flute length below parent required reach")
        if kind in ("floor_finish", "steep_finish") and tool["tool_shape"] != "flat":
            raise AutoStrategyError("nonflat floor/steep integration not qualified")
        if kind == "rough" and tool["tool_shape"] == "ball":
            raise AutoStrategyError("ball rough integration not qualified")
        if kind == "shallow_finish" and tool["tool_shape"] != "ball":
            raise AutoStrategyError("current shallow integration requires explicit ball; cannot substitute source flat")
        if not isinstance(current_values, dict) or set(current_values) != set(VALUE_KEYS):
            raise AutoStrategyError("supply exactly six current per-op cutting values")
        values = {k: _number(current_values[k], k, 0) for k in VALUE_KEYS}
        if any(values[k] <= 0 for k in VALUE_KEYS[:4]):
            raise AutoStrategyError("spindle/feed/depth/step must be positive")
        if values["stepover"] > tool["tool_diameter"] or values["depth_per_cut"] > tool["flute_length"]:
            raise AutoStrategyError("stepover/depth exceeds tool dimensions")
        unapplied = {k: v for k, v in f.items() if k not in (
            "name", "template", "subtype", "process_type", "tool_name", "tool_use", "auto_tool_rule")}
        result["diagnostics"].extend([
            _diag("INDEPENDENT_GEOMETRY_AND_PARAMETERS", original_fields_applied=False),
            _diag("ORIGINAL_LIBRARY_PRECEDENCE_UNRESOLVED", bound_library=c.get("bound_tool_library")),
            _diag("SOURCE_CHILD_SENTINELS_UNITS_AND_OFFSETS_UNAPPLIED", fields=unapplied),
        ])
        result.update(status="resolved", route=dict(
            feature_id=c["feature_id"], kind=kind, row_id=c["id"], block_id=c["block_id"],
            source=c["source"], original_template=c["template"], template="xc_ms_frame_v1",
            subtype=c["subtype"], expected_nx_type=nx_type,
            template_sha256=frame_reader.TEMPLATE_SHA256,
            tool=tool, tool_source=catalog["source"], config=_copy(values),
            geometry_binding=binding, original_fields=f, unapplied_fields=unapplied,
            parameter_provenance={k: dict(source="explicit_current_per_op_input", original_applied=False)
                                  for k in values},
            scope="independent parent geometry/current parameters; source template and tool identity only",
            native_verified=False, original_semantics_complete=False))
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        result["diagnostics"].append(_diag("ROUTE_BLOCKED", reason=str(exc)))
    return result


def group_frontiers(feature_queues):
    """Pure transcription of saved 1D4970 model, not a global route sorter.

    Each queue contains JSON records with group_key (exact original tool key).
    Local sequence is preserved; no tool-id/name substitutions or merges.
    """
    queues = _copy(feature_queues)
    if not isinstance(queues, list) or not all(isinstance(q, list) for q in queues):
        raise AutoStrategyError("list of per-feature queues required")
    for q in queues:
        for item in q:
            if not isinstance(item, dict) or not isinstance(item.get("group_key"), str) or not item["group_key"]:
                raise AutoStrategyError("each strategy requires a nonempty exact group_key")
    work = [[dict(feature_index=i, strategy_index=j, item=item) for j, item in enumerate(q)]
            for i, q in enumerate(queues)]
    batches = []

    def prefix(queue):
        key = queue[0]["item"]["group_key"]
        end = next((i for i, t in enumerate(queue) if t["item"]["group_key"] != key), len(queue))
        return queue[:end]

    while any(work):
        first = next(i for i, q in enumerate(work) if q)
        batch = prefix(work[first])
        key = batch[0]["item"]["group_key"]
        for q in work[first + 1:]:
            if q and q[0]["item"]["group_key"] == key:
                batch.extend(prefix(q))
            elif any(t["item"]["group_key"] == key for t in q):
                batch = prefix(q)
                key = batch[0]["item"]["group_key"]
        batches.append(batch)
        chosen = {(t["feature_index"], t["strategy_index"]) for t in batch}
        work = [[t for t in q if (t["feature_index"], t["strategy_index"]) not in chosen] for q in work]
    return batches
