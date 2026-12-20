"""Pure largest-eligible-tool selection. No NX, filesystem, API or UI access.

select_tool(native_catalog_receipt, macro, resolved_bounds, operation_purpose=0,
            *, purpose_by_tag=None) is the native-catalog adapter + selection.
choose_tool(candidates, macro, resolved_bounds, operation_purpose=0) is the core;
chooseTool is an alias. Importing this module has no side effects.

Bounds MUST already be resolved/rounded: d_min_mm,d_max_mm,r_min_mm,r_max_mm,
h_min_mm,h_max_mm. H is UF1001 total tool length, NOT UF1002 flute length.
No feature scalar, relative bound parsing, named-tool lookup or fallback relaxation.

Observed rule source: research/phase2/runtime/recovery/phase3/continuation01/
implementation_contract_v2.md and contracts.json, TOOL-NORMALIZE/TOOL-SELECT.
This is an independent implementation of rules observed in that captured sample;
official origin/native input-output equivalence is not asserted. Equal diameters
keep input order (our policy; original tie behavior unknown). Negative finite
angles pass the observed upper-bound-only <0.01 degree test, not an abs() test.
Selection is only among supplied candidates; it is not machining suitability.
"""

import copy
import hashlib
import json
import math

VERSION = "0.1.0"
CANDIDATE_SCHEMA = "xc.tool_selection_candidates.v1"
RESULT_SCHEMA = "xc.tool_selection.v1"
MACROS = {"{自动铣刀}": (101, 1), "{自动圆鼻刀}": (103, 1), "{自动球刀}": (102, 4)}
BOUND_KEYS = {"d_min_mm", "d_max_mm", "r_min_mm", "r_max_mm", "h_min_mm", "h_max_mm"}
NUMBER_FIELDS = ("diameter_mm", "corner_radius_mm", "tool_length_mm", "angle1003_deg", "angle1004_deg")
DEGREES_PER_RADIAN = 57.29577951308235


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(name + " must be a finite number")
    return float(value)


def _integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(name + " must be an integer")
    return value


def _json_copy(value):
    # Reject native objects and NaN before returning a JSON-safe evidence result.
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _result():
    return dict(schema=RESULT_SCHEMA, version=VERSION, action="select_tool", ok=False,
                status="unsupported_input", selected=None, selected_id=None, errors=[],
                ordered_ids=[], eligible_ids=[], largest_tie_ids=[], candidates=[],
                source=None, excluded=[], tie_policy="input_order",
                rule_scope="supplied normalized candidates; no machining/clearance approval")


def choose_tool(candidates, macro, resolved_bounds, operation_purpose=0):
    """Return selected/no_eligible_tool/unsupported_input with per-tool reasons.

Candidate envelope: schema=CANDIDATE_SCHEMA, units='mm', tools=[...], source={...}.
Tool: id (unique string/int), class_code (sample type28, NOT UF type), uf_type,
uf_subtype, purpose (integer or None), and NUMBER_FIELDS in mm/degrees.
class_code 101/102/103 are sample flat/ball/bull families; class_code0 uses
the documented UF type/subtype fallback. These are not NXOpen enum ordinals.
"""
    result = _result()
    try:
        if not isinstance(candidates, dict) or candidates.get("schema") != CANDIDATE_SCHEMA or candidates.get("units") != "mm":
            raise ValueError("Expected normalized mm candidate envelope")
        if macro not in MACROS:
            raise ValueError("Only the three exact automatic macros are supported; named tools use another rule")
        if not isinstance(resolved_bounds, dict) or set(resolved_bounds) != BOUND_KEYS:
            raise ValueError("Supply exactly the six resolved D/R/H mm bounds; no inferred defaults")
        bounds = {k: _number(v, k) for k, v in resolved_bounds.items()}
        if bounds["d_min_mm"] > bounds["d_max_mm"]:
            raise ValueError("Diameter bounds are reversed")
        if bounds["h_max_mm"] > 0 and bounds["h_min_mm"] > bounds["h_max_mm"]:
            raise ValueError("Active length bounds are reversed")
        bull = macro == "{自动圆鼻刀}"
        if bull and bounds["r_max_mm"] > 0 and bounds["r_min_mm"] > bounds["r_max_mm"]:
            raise ValueError("Active radius bounds are reversed")
        purpose = _integer(operation_purpose, "operation_purpose")
        if not isinstance(candidates.get("tools"), list):
            raise ValueError("tools must be a list")
        result.update(source=_json_copy(candidates.get("source")), excluded=_json_copy(candidates.get("excluded", [])),
                      macro=macro, bounds=bounds, operation_purpose=purpose)
        normalized, seen = [], set()
        for original in candidates["tools"]:
            if not isinstance(original, dict):
                raise ValueError("Each candidate must be a mapping")
            row = _json_copy(original)
            ident = row.get("id")
            if isinstance(ident, bool) or not isinstance(ident, (str, int)) or ident == "":
                raise ValueError("Candidate id must be a nonempty string or integer")
            if ident in seen:
                raise ValueError("Duplicate candidate id: " + str(ident))
            seen.add(ident)
            for key in ("class_code", "uf_type", "uf_subtype"):
                row[key] = _integer(row.get(key), key)
                if row[key] < 0:
                    raise ValueError(key + " cannot be negative")
            for key in NUMBER_FIELDS:
                row[key] = _number(row.get(key), key)
            if row["diameter_mm"] <= 0 or row["tool_length_mm"] <= 0 or row["corner_radius_mm"] < 0:
                raise ValueError("Candidate physical dimensions are invalid")
            if row.get("purpose") is not None:
                _integer(row["purpose"], "candidate purpose")
            elif purpose >= 102:
                raise ValueError("Purpose-filtered request requires explicit purpose for every candidate")
            normalized.append(row)

        # Stable sort is deliberate independent tie handling; do not use tag/name.
        ordered = sorted(normalized, key=lambda t: t["diameter_mm"], reverse=True)
        result["ordered_ids"] = [t["id"] for t in ordered]
        primary, fallback_subtype = MACROS[macro]
        eligible = []
        for row in ordered:
            reasons = []
            if not (row["class_code"] == primary or
                    (row["class_code"], row["uf_type"], row["uf_subtype"]) == (0, 1, fallback_subtype)):
                reasons.append("FAMILY_MISMATCH")
            if purpose >= 102 and row["purpose"] != purpose:
                reasons.append("PURPOSE_MISMATCH")
            for key in ("angle1003_deg", "angle1004_deg"):
                if not row[key] < 0.01:
                    reasons.append(key.upper() + "_NOT_LT_0_01")
            if not bounds["d_min_mm"] <= row["diameter_mm"] <= bounds["d_max_mm"]:
                reasons.append("DIAMETER_OUT_OF_RANGE")
            if bounds["h_max_mm"] > 0 and not bounds["h_min_mm"] <= row["tool_length_mm"] <= bounds["h_max_mm"]:
                reasons.append("TOOL_LENGTH_OUT_OF_RANGE")
            if bull and bounds["r_max_mm"] > 0 and not bounds["r_min_mm"] <= row["corner_radius_mm"] <= bounds["r_max_mm"]:
                reasons.append("CORNER_RADIUS_OUT_OF_RANGE")
            result["candidates"].append(dict(id=row["id"], eligible=not reasons,
                                               diameter_mm=row["diameter_mm"], reasons=reasons))
            if not reasons:
                eligible.append(row)
        result["eligible_ids"] = [t["id"] for t in eligible]
        if eligible:
            result.update(ok=True, status="selected", selected=copy.deepcopy(eligible[0]), selected_id=eligible[0]["id"],
                          largest_tie_ids=[t["id"] for t in eligible if t["diameter_mm"] == eligible[0]["diameter_mm"]])
        else:
            result["status"] = "no_eligible_tool"
    except (ValueError, TypeError, OverflowError) as exc:
        result["errors"].append(dict(code="UNSUPPORTED_INPUT", message=str(exc)))
    return result


def catalog_candidates(receipt, *, purpose_by_tag=None):
    """Normalize frozen catalog 0.1.0 receipt using measured flat/ball shape.

This mapping is our adapter, not a claim that native MILL_5 ball has raw sample
class_code102. Excluded unsupported/error tools stay explicit. No purpose field
exists in catalog0.1.0; only a caller-supplied tag-keyed mapping supplies it.
Invalid/incomplete receipt raises ValueError/TypeError, without querying NX.
"""
    if not isinstance(receipt, dict) or receipt.get("schema") != "xc.cam_tool_catalog.v1" or receipt.get("version") != "0.1.0":
        raise ValueError("Expected frozen catalog0.1.0 receipt")
    if receipt.get("action") != "catalog" or receipt.get("ok") is not True or receipt.get("status") != "complete" or receipt.get("errors") != []:
        raise ValueError("A complete, error-free native catalog read is required")
    source = receipt.get("source")
    check = receipt.get("read_only_check")
    if (not isinstance(source, dict) or source.get("units") != "mm" or source.get("nx_millimeters") is not True
            or type(source.get("uf_units")) is not int or source["uf_units"] != 1
            or not isinstance(check, dict) or check.get("state_unchanged") is not True or check.get("inventory_stable") is not True):
        raise ValueError("Catalog mm units and read consistency must be established")
    if not isinstance(receipt.get("tools"), list):
        raise ValueError("Catalog tools must be a list")
    purposes = {} if purpose_by_tag is None else purpose_by_tag
    if not isinstance(purposes, dict):
        raise ValueError("purpose_by_tag must be an integer-tag-keyed mapping")
    for tag, purpose in purposes.items():
        if _integer(tag, "purpose tag") <= 0:
            raise ValueError("Purpose tag must be positive")
        _integer(purpose, "purpose code")
    result = dict(schema=CANDIDATE_SCHEMA, units="mm", tools=[], excluded=[], source=dict(
        catalog_version=receipt["version"], catalog_created_utc=receipt.get("created_utc"),
        native_source=_json_copy(source), purpose_source="caller mapping" if purposes else "not supplied",
        purpose_by_tag={str(tag): purpose for tag, purpose in purposes.items()},
        classification_mapping="independent measured-shape mapping: flat=>101, ball=>102",
        canonical_receipt_sha256=hashlib.sha256(json.dumps(receipt, sort_keys=True, ensure_ascii=False,
                                                         allow_nan=False, separators=(",", ":")).encode("utf-8")).hexdigest()))
    seen = set()
    for row in receipt["tools"]:
        if not isinstance(row, dict):
            raise ValueError("Malformed tool row")
        tag = _integer(row.get("tag"), "tool tag")
        if tag <= 0 or tag in seen:
            raise ValueError("Invalid or duplicate tool tag")
        seen.add(tag)
        if row.get("status") == "unsupported":
            if row.get("errors") != []:
                raise ValueError("Unsupported row contains read errors in a complete receipt")
            result["excluded"].append(dict(tag=tag, name=row.get("name"), reason="CATALOG_UNSUPPORTED", details=_json_copy(row.get("unsupported"))))
            continue
        if row.get("status") != "supported" or row.get("errors") != [] or row.get("unsupported") != []:
            raise ValueError("Tool row contradicts complete catalog read")
        if row.get("kind") not in ("mill_flat", "mill_ball") or row.get("cutter_type") != 1 or row.get("cutter_subtype") not in (1, 4):
            raise ValueError("Supported tool classification is inconsistent")
        p = row.get("parameters")
        if not isinstance(p, dict):
            raise ValueError("Native parameters missing")
        numbers = {k: _number(p.get(k), k) for k in ("diameter_mm", "corner_radius_mm", "tool_length_mm", "flute_length_mm", "taper_angle_rad", "tip_angle_rad")}
        d, r = numbers["diameter_mm"], numbers["corner_radius_mm"]
        if (d <= 2e-6 or r < 0 or r > d / 2 + 1e-6 or numbers["tool_length_mm"] <= 0 or numbers["flute_length_mm"] <= 0
                or numbers["flute_length_mm"] > numbers["tool_length_mm"] + 1e-6
                or abs(numbers["taper_angle_rad"]) > 1e-10 or abs(numbers["tip_angle_rad"]) > 1e-10):
            raise ValueError("Native dimensions contradict catalog0.1.0 supported shape")
        if row["kind"] == "mill_flat":
            if row["cutter_subtype"] != 1 or r > 1e-6:
                raise ValueError("Flat shape/radius mismatch")
        elif abs(r - d / 2) > 1e-6:
            raise ValueError("Ball shape/radius mismatch")
        result["tools"].append(dict(id=tag, name=row.get("name"), class_code=101 if row["kind"] == "mill_flat" else 102,
            uf_type=row["cutter_type"], uf_subtype=row["cutter_subtype"], purpose=purposes.get(tag),
            diameter_mm=d, corner_radius_mm=r, tool_length_mm=numbers["tool_length_mm"],
            angle1003_deg=numbers["taper_angle_rad"] * DEGREES_PER_RADIAN,
            angle1004_deg=numbers["tip_angle_rad"] * DEGREES_PER_RADIAN,
            native_tool_number=row.get("tool_number"), native_kind=row["kind"],
            flute_length_mm=numbers["flute_length_mm"]))
    if set(purposes) - seen:
        raise ValueError("Purpose mapping references absent tool tags")
    return result


def select_tool(receipt, macro, resolved_bounds, operation_purpose=0, *, purpose_by_tag=None):
    """Convenience adapter for native catalog receipts; no reread or tool binding."""
    try:
        candidates = catalog_candidates(receipt, purpose_by_tag=purpose_by_tag)
    except (ValueError, TypeError, OverflowError) as exc:
        result = _result()
        result["errors"].append(dict(code="INVALID_CATALOG", message=str(exc)))
        return result
    return choose_tool(candidates, macro, resolved_bounds, operation_purpose)


chooseTool = choose_tool
