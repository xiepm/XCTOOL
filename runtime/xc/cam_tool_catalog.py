"""Read-only NX2412 CAM cutter inventory; MS_CAM_EXPORT_CUTTER_BTN subset.

Parent/native entry points (import is inert):
    result = catalog()                  # current Work part, existing CAM setup
    result = catalog(session.Parts.Work)
    export_json(result)                 # explicit filesystem action only
    export_csv(result, "tools_001.csv") # basename only; exclusive creation

No builder, NX mutation, application switch, save, tool library or bridge calls.
Only mm is supported: BasePart.Units.Millimeters AND UF_PART_METRIC (1).
Supported forms: UF MILL_5 flat/ball, MILL_BALL ball, with zero taper/tip.
Other types/forms retain actual available values but are explicitly unsupported.
Flute length is UF's tooth span, not a guarantee of cutting reach. Tool length
is UF_PARAM_TL_HEIGHT, not holder/assembly length. Tool number is not pocket ID.
Tags identify objects within this session; names/numbers are NOT unique keys.

ok means inventory read consistently, not every tool is supported or CAM safe.
supported_complete additionally requires every tool supported and every operation
associated with a supported tool. Failed reads/unresolved associations set ok=False
while preserving partial evidence. No path/gouge/production validation is implied.
Exports accept such partial receipts and preserve their status. JSON is lossless;
CSV has tool/operation/diagnostic rows and spreadsheet-safe textual cells.

SDK sources: NX2412 UGOPEN/uf_object_types.h (tool object type 109), uf_cutter.h
(cutter types/subtypes), uf_param_indices.h (indices below), uf_part_types.h,
NXOpen/CAM_Operation.hxx GetParent(MachineTool), CAM_NCGroup.hxx GetParent,
CAM_CAMSetup.hxx GetRoot. UF Python out arguments are returned as values/tuples.
Native acceptance is performed by the parent; offline tests use doubles only.
"""

import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import uuid

VERSION = "0.1.0"
SCHEMA = "xc.cam_tool_catalog.v1"
EXPORT_ROOT = Path(__file__).resolve().parent / "exports"
PARAMS = {
    "diameter_mm": 1000, "tool_length_mm": 1001, "flute_length_mm": 1002,
    "taper_angle_rad": 1003, "tip_angle_rad": 1004, "corner_radius_mm": 1005,
}
TOOL_NUMBER_PARAM = 1038
MILL_SUBTYPES = {1: "MILL_5", 2: "MILL_7", 3: "MILL_10", 4: "MILL_BALL",
                 5: "MILL_CHAMFER", 6: "MILL_SPHERICAL", 7: "MILL_DOVETAIL",
                 8: "MILL_FRONT_BACK_CHAMFER"}
CUTTER_TYPES = {1: "MILL", 2: "DRILL", 3: "TURN", 4: "GROOVE", 5: "THREAD",
                7: "BARREL", 8: "T", 9: "FORM", 11: "SOLID", 12: "LASER"}
GEOMETRY_TOL_MM = 1.e-6
ANGLE_TOL_RAD = 1.e-10


def _error(code, message, **extra):
    return dict(code=code, message=str(message), **extra)


def _tag(obj):
    return 0 if obj is None else int(obj.Tag)


def _identity(obj):
    tag = _tag(obj)
    if tag <= 0:
        raise ValueError("Expected a live, non-null NX object")
    return dict(tag=tag, name=str(obj.Name))


def _state(part, session):
    return dict(part_tag=_tag(part), part_path=str(part.FullPath),
                modified=bool(part.IsModified), work_tag=_tag(session.Parts.Work),
                display_tag=_tag(session.Parts.Display))


def _read_tool(group, object_codes, uf):
    row = dict(**_identity(group), object_type=object_codes[0],
               object_subtype=object_codes[1], cutter_type=None, cutter_subtype=None,
               cutter_type_name=None, cutter_subtype_name=None, kind=None,
               status="unsupported", parameters={key: None for key in PARAMS},
               tool_number=None, operation_tags=[], errors=[], unsupported=[])
    try:
        ct, cs = (int(x) for x in uf.Cutter.AskTypeAndSubtype(group.Tag))
        row.update(cutter_type=ct, cutter_subtype=cs,
                   cutter_type_name=CUTTER_TYPES.get(ct, "UNKNOWN"),
                   cutter_subtype_name=MILL_SUBTYPES.get(cs, "UNKNOWN") if ct == 1 else None)
    except Exception as exc:
        row["errors"].append(_error("CUTTER_TYPE_READ_FAILED", exc))
        row["status"] = "error"
        return row
    try:
        number = uf.Param.AskIntValue(group.Tag, TOOL_NUMBER_PARAM)
        if isinstance(number, bool) or not isinstance(number, int) or number < 0:
            raise ValueError("Tool number must be a non-negative native integer")
        row["tool_number"] = number  # zero is an actual native value, never a fallback
    except Exception as exc:
        row["errors"].append(_error("TOOL_NUMBER_READ_FAILED", exc))
    if ct != 1:
        row["unsupported"].append("CUTTER_TYPE_NOT_SUPPORTED")
    else:
        for key, index in PARAMS.items():
            try:
                value = uf.Param.AskDoubleValue(group.Tag, index)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ValueError("Expected finite native numeric parameter")
                row["parameters"][key] = float(value)
            except Exception as exc:
                row["errors"].append(_error("PARAMETER_READ_FAILED", exc, field=key, uf_index=index))
        if cs not in (1, 4):
            row["unsupported"].append("MILL_SUBTYPE_NOT_SUPPORTED")
        if not row["errors"]:
            p = row["parameters"]
            d, length, flute, radius = (p[k] for k in
                ("diameter_mm", "tool_length_mm", "flute_length_mm", "corner_radius_mm"))
            if d <= 2 * GEOMETRY_TOL_MM or length <= 0 or flute <= 0 or flute > length + GEOMETRY_TOL_MM:
                row["unsupported"].append("INVALID_LENGTHS")
            if radius < 0 or radius > d / 2 + GEOMETRY_TOL_MM:
                row["unsupported"].append("INVALID_CORNER_RADIUS")
            if abs(p["taper_angle_rad"]) > ANGLE_TOL_RAD or abs(p["tip_angle_rad"]) > ANGLE_TOL_RAD:
                row["unsupported"].append("TAPERED_OR_POINTED_FORM")
            if not row["unsupported"]:
                if abs(radius - d / 2) <= GEOMETRY_TOL_MM:
                    row["kind"] = "mill_ball"
                elif cs == 1 and radius <= GEOMETRY_TOL_MM:
                    row["kind"] = "mill_flat"
                else:
                    row["unsupported"].append("CORNER_FORM_NOT_SUPPORTED")
    if row["errors"]:
        row["status"] = "error"
    elif row["kind"]:
        row["status"] = "supported"
    return row


def _association(op, view, root_tag, groups, tools):
    row = dict(**_identity(op), status="unresolved", tool_tag=None,
               tool_name=None, parent_chain=[], errors=[])
    try:
        parent = op.GetParent(view)
        seen = set()
        while _tag(parent):
            ident = _identity(parent)
            tag = ident["tag"]
            if tag in seen:
                raise ValueError("Cycle in MachineTool parent chain")
            seen.add(tag)
            row["parent_chain"].append(ident)
            if tag in tools:
                row.update(tool_tag=tag, tool_name=tools[tag]["name"], status="resolved")
                return row
            if tag == root_tag:
                break
            if tag not in groups:
                raise ValueError("MachineTool parent absent from current CAMGroupCollection")
            parent = parent.GetParent()
        row["errors"].append(_error("NO_ASSIGNED_TOOL", "MachineTool chain has no catalogued cutter"))
    except Exception as exc:
        row["errors"].append(_error("TOOL_ASSOCIATION_READ_FAILED", exc))
    return row


def _duplicates(rows, key):
    by_value = {}
    for row in rows:
        if row[key] is not None:
            by_value.setdefault(row[key], []).append(row["tag"])
    return [dict(value=value, tags=tags) for value, tags in by_value.items() if len(tags) > 1]


def _inventory(part, nx, uf):
    setup = part.CAMSetup
    if setup is None or not _tag(setup):
        raise ValueError("Current part has no existing CAM setup; initialization is not allowed")
    groups = list(setup.CAMGroupCollection)
    operations = list(setup.CAMOperationCollection)
    group_map = {_tag(g): g for g in groups}
    if 0 in group_map or len(group_map) != len(groups):
        raise ValueError("Null or duplicate tag in CAMGroupCollection")
    if any(_tag(op) <= 0 for op in operations) or len({_tag(op) for op in operations}) != len(operations):
        raise ValueError("Null or duplicate tag in CAMOperationCollection")
    tools, group_rows, errors = [], [], []
    for group in groups:
        ident = _identity(group)
        try:
            codes = tuple(int(x) for x in uf.Obj.AskTypeAndSubtype(group.Tag))
            if len(codes) != 2:
                raise ValueError("UF object type result must contain type and subtype")
            group_rows.append(dict(**ident, object_type=codes[0], object_subtype=codes[1]))
            if codes[0] == 109:
                tools.append(_read_tool(group, codes, uf))
        except Exception as exc:
            errors.append(_error("GROUP_READ_FAILED", exc, tag=ident["tag"]))
    tools.sort(key=lambda r: r["tag"])
    by_tag = {r["tag"]: r for r in tools}
    view = nx.CAM.CAMSetup.View.MachineTool
    root_tag = _tag(setup.GetRoot(view))
    links = [_association(op, view, root_tag, group_map, by_tag) for op in operations]
    links.sort(key=lambda r: r["tag"])
    for link in links:
        if link["tool_tag"] in by_tag:
            by_tag[link["tool_tag"]]["operation_tags"].append(link["tag"])
    return dict(setup_tag=_tag(setup), machine_tool_root_tag=root_tag,
                groups=sorted(group_rows, key=lambda r: r["tag"]), tools=tools,
                operations=links, errors=errors)


def _catalog(part, nx, uf, session):
    """Injected dependencies for offline tests; public callers use catalog()."""
    result = dict(schema=SCHEMA, version=VERSION, action="catalog", ok=False,
                  status="rejected", supported_complete=False, read_only=True,
                  created_utc=datetime.now(timezone.utc).isoformat(), source=None,
                  tools=[], operations=[], groups=[], errors=[], diagnostics={}, counts=None,
                  parameter_sources={**{k: dict(api="UF.Param.AskDoubleValue", index=v)
                                         for k, v in PARAMS.items()},
                                     "tool_number": dict(api="UF.Param.AskIntValue", index=1038)},
                  read_only_check=None)
    before = None
    try:
        work = session.Parts.Work
        if part is None:
            part = work
        if part is None or _tag(part) <= 0 or _tag(part) != _tag(work):
            raise ValueError("catalog requires the current Work part")
        before = _state(part, session)
        uf_units = int(uf.Part.AskUnits(part.Tag))
        is_mm = part.PartUnits == nx.BasePart.Units.Millimeters
        result["source"] = dict(before, nx_millimeters=is_mm, uf_units=uf_units,
                                units="mm" if is_mm and uf_units == 1 else None,
                                identity_scope="NX session tags + current part path; unsaved edits allowed")
        if not is_mm or uf_units != 1:
            raise ValueError("Only mm parts with matching BasePart and UF_PART_METRIC=1 are supported")
        first = _inventory(part, nx, uf)
        result.update(first)
        second = _inventory(part, nx, uf)
        stable = first == second
        after = _state(session.Parts.Work, session)
        result["read_only_check"] = dict(before=before, after=after,
                                          state_unchanged=before == after, inventory_stable=stable)
        if before != after or not stable:
            result["errors"].append(_error("STATE_CHANGED_DURING_READ", "State or inventory changed during catalog"))
        for row_type in ("tools", "operations"):
            for row in result[row_type]:
                for error in row["errors"]:
                    result["errors"].append(dict(error, object_kind=row_type, tag=row["tag"]))
        result["diagnostics"] = dict(duplicate_tool_names=_duplicates(result["tools"], "name"),
            duplicate_operation_names=_duplicates(result["operations"], "name"),
            duplicate_tool_numbers=_duplicates(result["tools"], "tool_number"))
        result["counts"] = dict(tools=len(result["tools"]), operations=len(result["operations"]),
            supported_tools=sum(t["status"] == "supported" for t in result["tools"]),
            unsupported_tools=sum(t["status"] == "unsupported" for t in result["tools"]),
            tool_read_errors=sum(t["status"] == "error" for t in result["tools"]),
            unresolved_operations=sum(o["status"] == "unresolved" for o in result["operations"]))
        result["ok"] = not result["errors"]
        result["status"] = "complete" if result["ok"] else "partial"
        result["supported_complete"] = result["ok"] and all(t["status"] == "supported" for t in result["tools"])
    except Exception as exc:
        result["errors"].append(_error("CATALOG_REJECTED", exc))
        if before is not None:
            try:
                after = _state(session.Parts.Work, session)
                result["read_only_check"] = dict(before=before, after=after, state_unchanged=before == after)
            except Exception as state_exc:
                result["errors"].append(_error("STATE_READ_FAILED", state_exc))
    return result


def catalog(part=None):
    """Read current Work part. No file, model, CAM or session mutation."""
    import NXOpen
    import NXOpen.CAM
    import NXOpen.UF
    return _catalog(part, NXOpen, NXOpen.UF.UFSession.GetUFSession(), NXOpen.Session.GetSession())


def _validate_receipt(result):
    if not isinstance(result, dict) or result.get("schema") != SCHEMA or result.get("action") != "catalog":
        raise ValueError("Expected a cam_tool_catalog catalog receipt")
    if not isinstance(result.get("tools"), list) or not isinstance(result.get("operations"), list):
        raise ValueError("Invalid catalog collections")
    # Validate/clone before any filesystem write; reject NaN, native objects, etc.
    return json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False))


def _export(data, extension, filename):
    if filename is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
        filename = "cam_tools_{}_{}.{}".format(stamp, uuid.uuid4().hex, extension)
    if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,150}\." + extension, filename):
        raise ValueError("filename must be a safe basename ending in ." + extension)
    if filename.split(".", 1)[0].upper() in {"CON", "PRN", "AUX", "NUL", *["COM" + str(n) for n in range(10)], *["LPT" + str(n) for n in range(10)]}:
        raise ValueError("Windows device filenames are forbidden")
    root = EXPORT_ROOT.absolute()
    if os.path.normcase(str(root.resolve())) != os.path.normcase(str(root)):
        raise ValueError("Export root must not redirect through a junction or symlink")
    target = root / filename
    if target.is_symlink() or target.resolve().parent != root.resolve():
        raise ValueError("Export target must stay inside exports")
    root.mkdir(parents=True, exist_ok=True)
    # Exclusive creation enforces no overwrite even if a name is concurrently taken.
    with target.open("xb") as stream:
        stream.write(data)
    return dict(ok=True, action="export_" + extension, path=str(target),
                bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), overwrite=False)


def export_json(result, filename=None):
    """Explicit export under this runtime's exports directory; never replaces a file."""
    result = _validate_receipt(result)
    data = (json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    return _export(data, "json", filename)


def _csv_text(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, allow_nan=False)
    text = str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else text


def export_csv(result, filename=None):
    """Explicit UTF-8 BOM CSV: tool rows, operation rows, and one summary row."""
    result = _validate_receipt(result)
    fields = ["row_type", "schema", "version", "created_utc", "catalog_ok", "supported_complete", "part_path", "part_tag", "units",
              "tag", "name", "status", "kind", "cutter_type", "cutter_subtype", "tool_number",
              *PARAMS, "tool_tag", "tool_name", "operation_tags", "parent_chain", "unsupported", "errors", "diagnostics"]
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    source = result.get("source") or {}
    common = dict(schema=result.get("schema"), version=result.get("version"), created_utc=result.get("created_utc"),
                  catalog_ok=result.get("ok"), supported_complete=result.get("supported_complete"),
                  part_path=source.get("part_path"), part_tag=source.get("part_tag"), units=source.get("units"))
    for row_type, rows in (("tool", result["tools"]), ("operation", result["operations"]),
                           ("summary", [dict(status=result.get("status"), errors=result.get("errors"), diagnostics=result.get("diagnostics"))])):
        for row in rows:
            values = dict(common, **{k: v for k, v in row.items() if k in fields})
            values.update({k: v for k, v in row.get("parameters", {}).items() if k in PARAMS})
            values["row_type"] = row_type
            writer.writerow({k: _csv_text(v) for k, v in values.items()})
    return _export(buf.getvalue().encode("utf-8-sig"), "csv", filename)
