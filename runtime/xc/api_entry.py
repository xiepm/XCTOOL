"""NX Session.Execute boundary for the independent CAM add-in."""
import json
import os
import sys
import importlib.util
import hashlib
from contextvars import ContextVar
from datetime import datetime

# Per invocation, never a configuration switch. BoundApi has its own state
# and completion hook. Batch evidence must retain the original identifiers.
_workbench_names = ContextVar('xc_workbench_names', default=False)

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

LOCAL_DEPENDENCIES = {
    "template_assistant": ("template_catalog",),
    "xc_part_autocam_ui": ("xc_setup_binding", "xc_process_presets", "xc_tool_presets", "xc_ms_strategy", "xc_hole_tools", "xc_process_selection_ui", "xc_threadmill_route", "xc_queue_edit"),
    "xc_process_selection_ui": ("xc_part_process_config",),
    "xc_2d_cam": ("xc_2d_recognition", "xc_auto_tools", "auto_cam", "profile_planar", "cam_verification"),
    "auto_cam": ("profile_planar",),
    "cam_verification": ("xc_gouge_diagnostics",),
    "complex_holes": ("auto_cam",),
    "complex_cam": ("xc_thread_persistence", "xc_hole_intents", "xc_auto_tools", "xc_setup_binding", "auto_cam", "complex_holes", "cam_verification", "xc_template_routes", "xc_ms_strategy", "xc_auto_plan", "xc_hole_cycles", "xc_hole_tools", "xc_strategy_native", "xc_island_boundaries", "xc_assembly_binding", "xc_hole_process", "xc_protection_binding", "xc_hole_sequence_native", "xc_rectangular_islands", "xc_threadmill_route", "xc_frame_source_native", "xc_shape_source_native"),
    "xc_hole_sequence_native": ("auto_cam", "xc_hole_sequence_binding", "xc_hole_entry_native", "xc_hole_matching", "xc_hole_strategy", "xc_hole_tools", "xc_tool_presets", "xc_part_process_config", "cam_export"),
    "xc_hole_sequence_binding": ("xc_hole_sequence", "xc_hole_entry_native", "xc_hole_matching", "xc_feature_recognition"),
    "xc_hole_sequence": ("xc_hole_strategy", "xc_hole_matching", "xc_hole_tool_overrides", "xc_hole_cycles", "xc_strategy_fields", "ms_tool_library_reader"),
    "xc_hole_entry_contracts": ("xc_hole_strategy", "ms_tool_library_reader"),
    "xc_hole_entry_native": ("xc_hole_entry_contracts", "xc_hole_strategy", "xc_hole_matching", "xc_feature_recognition", "ms_tool_library_reader"),
    "xc_rectangular_islands": (),
    "xc_protection_binding": ("xc_face_policy", "xc_face_policy_native", "xc_feature_recognition", "xc_ms_strategy", "xc_tool_presets"),
    "xc_face_policy_native": ("xc_face_policy", "xc_feature_recognition"),
    "xc_face_policy": ("xc_feature_recognition",),
    "xc_hole_process": ("xc_hole_matching", "xc_hole_strategy", "ms_tool_library_reader"),
    "xc_hole_matching": ("xc_hole_strategy",),
    "xc_hole_strategy": ("xc_strategy_fields",),
    "xc_assembly_binding": ("xc_tool_assembly", "xc_gouge_diagnostics"),
    "xc_strategy_native": ("xc_strategy_fields", "xc_auto_strategy"),
    "xc_open_step": ("xc_thread_persistence",),
    "xc_template_match": ("xc_feature_recognition", "xc_frame_source_metrics", "xc_frame_source_matching", "xc_hole_matching", "xc_shape_source_program", "xc_auto_strategy"),
    "xc_auto_plan": ("xc_nx_bore_groups", "xc_nx_features", "xc_nx_regions", "xc_feature_coverage", "xc_nx_classification", "xc_template_match", "xc_open_step", "xc_hole_intents", "xc_feature_recognition", "xc_feature_decomposition", "xc_decomposition_binding", "xc_auto_tools", "xc_auto_strategy", "xc_tool_process", "xc_hole_cycles", "xc_native_features", "xc_island_boundaries", "xc_assembly_binding", "xc_hole_process", "xc_protection_binding", "xc_hole_sequence_native", "xc_rectangular_islands", "xc_threadmill_route", "xc_frame_source_native", "xc_shape_source_native"),
    "xc_feature_decomposition": ("xc_feature_recognition",),
    "xc_native_features": ("xc_feature_recognition",),
    "xc_hole_cycles": ("xc_hole_tools", "xc_tap_route", "xc_countersink_route", "cam_export"),
    "xc_countersink_route": ("xc_hole_tools", "xc_chamfer_cam", "xc_native_features"),
    "xc_chamfer_cam": ("ms_tool_library_reader",),
    "xc_pre_drill_solid": ("xc_thread_persistence",),
    "xc_hole_intents": ("xc_pre_drill_solid", "cam_verification", "xc_thread_persistence", "xc_hole_cycles", "xc_hole_tools", "xc_tap_route"),
    "xc_tap_route": ("xc_hole_tools", "xc_hole_tool_overrides"),
    "xc_hole_tool_overrides": ("ms_tool_library_reader",),
    "xc_hole_tools": ("xc_thread_persistence", "xc_tool_presets", "xc_threadmill_route"),
    "xc_threadmill_route": ("ms_tool_library_reader", "cam_export"),
    "xc_auto_tools": ("xc_tool_presets", "cam_tool_selection"),
    "xc_auto_strategy": ("xc_ms_strategy", "cam_tool_selection", "xc_frame_source_matching"),
    "xc_frame_source_matching": (),
    "xc_frame_source_metrics": ("xc_feature_recognition",),
    "xc_frame_source_fields": ("xc_strategy_fields",),
    "xc_source_child": (),
    "xc_frame_chamfer": ("xc_strategy_fields",),
    "xc_frame_source_program": ("xc_auto_strategy", "xc_auto_tools", "xc_frame_source_matching", "xc_frame_source_metrics", "xc_ms_strategy", "xc_strategy_fields", "xc_frame_source_fields", "xc_source_child", "ms_tool_library_reader"),
    "xc_queue_edit": (),
    "xc_source_edge_geometry": (),
    "xc_shape_source_program": ("xc_part_process_config", "xc_frame_source_program", "xc_ms_strategy", "xc_source_child", "ms_tool_library_reader"),
    "xc_shape_source_native": ("xc_shape_source_program", "xc_frame_source_native", "xc_shape_curved_exterior"),
    "xc_shape_curved_exterior": ("xc_2d_recognition",),
    "xc_frame_source_native": ("xc_frame_source_program", "xc_feature_recognition", "xc_assembly_binding", "xc_frame_chamfer", "xc_queue_edit", "xc_source_edge_geometry", "cam_export"),
    "xc_ms_strategy": ("xc_tool_presets", "xc_tool_process"),
    "xc_tool_presets": ("ms_tool_library_reader",),
    "template_assistant": ("template_catalog",),
    "cam_export": ("cam_verification",),
}


def _local_module(name, required=True):
    """Bind exact source bytes and dependencies, including same-path updates."""
    # A retained UI API object can outlive Session.Execute's import context.
    # Module import-time setup alone cannot guarantee a later callback's path.
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    names = set()
    def collect(item):
        if item in names:
            return
        names.add(item)
        for dependency in LOCAL_DEPENDENCIES.get(item, ()):
            collect(dependency)
    collect(name)
    absent = object()
    before = {key: sys.modules.get(key, absent) for key in names}
    try:
        return _load_local_module(name, required)
    except Exception:
        # A failed parent import must also restore successful child reloads.
        for key, previous in before.items():
            if previous is absent:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = previous
        raise


def _load_local_module(name, required=True):
    filename = os.path.join(ROOT, name + ".py")
    if not os.path.isfile(filename):
        if required:
            raise FileNotFoundError(filename)
        return None
    dependencies = tuple((dep, id(_local_module(dep))) for dep in LOCAL_DEPENDENCIES.get(name, ()))
    with open(filename, "rb") as stream:
        source = stream.read()
    digest = hashlib.sha256(source).hexdigest()
    existing = sys.modules.get(name)
    actual = os.path.normcase(os.path.abspath(getattr(existing, "__file__", "")))
    if (existing is not None and actual == os.path.normcase(filename)
            and getattr(existing, "_xc_source_sha256", None) == digest
            and getattr(existing, "_xc_dependency_bindings", None) == dependencies):
        return existing
    spec = importlib.util.spec_from_file_location(name, filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        # Compile the bytes just hashed. Timestamp-based .pyc caches can retain
        # old code when a development update preserves size and mtime.
        exec(compile(source, filename, "exec"), module.__dict__)
        module._xc_source_sha256 = digest
        module._xc_dependency_bindings = dependencies
    except Exception:
        if existing is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = existing
        raise
    return module


def _backend(part, config, block):
    config = dict(config)
    workflow = config.pop("workflow", "auto")
    if workflow not in ("auto", "block", "complex"):
        raise ValueError("workflow must be auto, block or complex")
    if config.get('automatic') is True:
        return _local_module('complex_cam'), config, 'complex'
    if workflow == "block":
        return block, config, "block"
    if workflow == "auto":
        analysis = block.analyze(part)
        if analysis.get("ok"):
            return block, config, "block"
    complex_module = _local_module("complex_cam")
    return complex_module, config, "complex"


def _operation_names(operations, names, prefix):
    """Look up renamed operations by immutable IDs, rejecting stale or copied IDs."""
    pairs = []
    for op in operations:
        try:
            key = op.GetStringUserAttribute("XC_PROCESS_ID", -1) or op.Name
        except Exception:
            key = op.Name
        pairs.append((key, op.Name))
    if names is None:
        if not isinstance(prefix, str) or not prefix:
            raise ValueError("name_prefix must be a nonempty string")
        names = [key for key, _ in pairs if key.startswith(prefix + "_")]
    if not isinstance(names, list):
        raise ValueError("operation_names must be a list")
    result = []
    for name in names:
        matches = [actual for key, actual in pairs if name in (key, actual)]
        if len(matches) != 1:
            raise ValueError("Missing or ambiguous operation ID " + str(name))
        result.append(matches[0])
    if len(set(result)) != len(result):
        raise ValueError("Duplicate operation selection")
    return result


def invoke(action, config_json="{}"):
    """Return a JSON string; only explicit execute/create actions modify CAM."""
    try:
        import NXOpen
        config = json.loads(config_json)
        if not isinstance(config, dict):
            raise ValueError("Configuration must be a JSON object")
        part = NXOpen.Session.GetSession().Parts.Work
        if action == "defaults":
            auto_cam = _local_module("auto_cam")
            result = dict(auto_cam.DEFAULT_CONFIG, workflow="auto", name_prefix="XC")
            result.pop("operations", None)
            # Shared auto defaults must remain valid for either routed backend.
            # Backend-specific parameters are supplied by that backend's own defaults.
            result.pop("profile_tool_overhang", None)
        elif action in ("analyze", "plan", "execute"):
            auto_cam = _local_module("auto_cam")
            backend, active_config, workflow = _backend(part, config, auto_cam)
            if action == "analyze":
                result = backend.analyze(part)
            elif action == "plan":
                result = backend.plan(part, active_config)
            else:
                def generate():
                    return backend.generate(part, dict(active_config, execute=True))
                if _workbench_names.get() or NXOpen.Session.GetSession().IsBatch:
                    result = generate()
                else:
                    import xc_direct_names
                    result = xc_direct_names.generate(part, NXOpen, generate, os.path.dirname(__file__))
            if 'template_inventory' in result:
                try:backend._automatic.template_match.attach_execution(result)
                except Exception as exc:
                    # Never hide a committed CAM transaction behind a reporting error.
                    result['template_evidence_error']=str(exc)
            result = dict(result, selected_workflow=workflow,
                          implementation_path=os.path.abspath(backend.__file__),
                          implementation_sha256=getattr(backend, "_xc_source_sha256", None))
        elif action == "templates/list":
            template_assistant = _local_module("template_assistant")
            catalog = template_assistant.list_templates(user_dirs=config.get("user_dirs"))
            result = [row["path"] for row in catalog["templates"]]
        elif action == "templates/inspect":
            template_assistant = _local_module("template_assistant")
            result = template_assistant.inspect_template(config["template_path"])
        elif action == "templates/capabilities":
            template_assistant = _local_module("template_assistant")
            result = template_assistant.get_capabilities(config.get("template_type"))
        elif action == "templates/create":
            raise NotImplementedError("模板浏览器只提供查询，请在 XCTOOL 自动编程中预览并生成工序。")
        elif action in ("tools/list", "tools/export_json", "tools/export_csv", "tools/select"):
            tool_module = _local_module("cam_tool_catalog")
            catalog = tool_module.catalog(part)
            if action == "tools/list":
                result = catalog
            elif action == "tools/select":
                selection = _local_module("cam_tool_selection")
                result = selection.select_tool(catalog, config["macro"], config["resolved_bounds"],
                                               config.get("operation_purpose", 0))
                result["catalog_ok"] = catalog.get("ok")
                result["preview_only"] = True
            else:
                export = tool_module.export_json if action == "tools/export_json" else tool_module.export_csv
                result = export(catalog, config.get("filename"))
                result = dict(result, catalog_ok=catalog.get("ok"),
                              supported_complete=catalog.get("supported_complete"),
                              catalog_errors=catalog.get("errors"),
                              tool_count=len(catalog.get("tools", [])),
                              operation_count=len(catalog.get("operations", [])))
        elif action in ("verify", "inspect_paths", "export_clsf"):
            verification = _local_module("cam_verification")
            names = config.get("operation_names")
            names = _operation_names(part.CAMSetup.CAMOperationCollection, names, config.get("name_prefix", "XC"))
            if action == "export_clsf":
                result = _local_module("cam_export").export_clsf(part, names)
            else:
                result = verification.verify(part, names, execute=action == "verify")
        else:
            raise ValueError("Unknown action: " + str(action))
    except Exception as exc:
        result = {"ok": False, "action": action, "error": type(exc).__name__ + ": " + str(exc)}
    # A recording error is reported separately and never hides NX's actual result.
    try:
        directory = os.path.join(ROOT, "receipts")
        os.makedirs(directory, exist_ok=True)
        safe_action = "".join(c if c.isalnum() else "_" for c in str(action))[:80]
        filename = datetime.now().strftime("%Y%m%d_%H%M%S_%f") + "_" + safe_action + ".json"
        with open(os.path.join(directory, filename), "w", encoding="utf-8") as stream:
            json.dump({"action": action, "result": result}, stream, ensure_ascii=False, indent=2)
    except OSError as exc:
        if isinstance(result, dict):
            result = dict(result, receipt_warning=str(exc))
    return json.dumps(result, ensure_ascii=False, allow_nan=False)


def main():
    """Journal fallback: read-only analysis in NX Listing Window."""
    import NXOpen
    listing = NXOpen.Session.GetSession().ListingWindow
    listing.Open()
    listing.WriteLine(invoke("analyze", "{}"))


def invoke_2d(action, part, curves, blank_curves, verification_bodies, config_json="{}"):
    """Explicit NX-object boundary for the independent 2D UI; no tag resolution.

    Unlike the lower-level adapter's diagnostic curve-only mode, this entry
    requires a caller-selected existing verification body. It never infers one.
    """
    try:
        import NXOpen
        if action not in ('plan', 'execute'):
            raise ValueError('2D action must be plan or execute')
        config = json.loads(config_json)
        if not isinstance(config, dict): raise ValueError('2D config must be an object')
        work = NXOpen.Session.GetSession().Parts.Work
        if part is None or work is None or int(part.Tag) != int(work.Tag):
            raise ValueError('2D entry requires the explicitly supplied current work part')
        if not isinstance(verification_bodies, (list, tuple)) or not verification_bodies:
            raise ValueError('2D UI requires explicitly selected existing verification bodies')
        backend = _local_module('xc_2d_cam')
        if action == 'plan':
            result = backend.plan(part, curves, blank_curves, config, verification_bodies=verification_bodies)
        else:
            result = backend.generate(part, curves, blank_curves, config, execute=True,
                                      verification_bodies=verification_bodies)
        result = dict(result, selected_workflow='explicit_2d_curves_with_verification_bodies',
                      implementation_path=os.path.abspath(backend.__file__),
                      implementation_sha256=getattr(backend, '_xc_source_sha256', None))
    except Exception as exc:
        result = dict(ok=False, action=action, status='entry_failed',
                      error=type(exc).__name__ + ': ' + str(exc), production=False)
    try:
        directory = os.path.join(ROOT, 'receipts')
        os.makedirs(directory, exist_ok=True)
        suffix = 'execute' if action == 'execute' else 'plan' if action == 'plan' else 'invalid'
        filename = datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '_2d_' + suffix + '.json'
        with open(os.path.join(directory, filename), 'w', encoding='utf-8') as stream:
            json.dump(dict(action=action, result=result), stream, ensure_ascii=False, indent=2, allow_nan=False)
    except (OSError, ValueError) as exc:
        result = dict(result, receipt_warning=str(exc))
    return json.dumps(result, ensure_ascii=False, allow_nan=False)


def launch_2d():
    """Native menu dispatcher entry. Opens only the independent 2D dialog."""
    return _local_module('xc_2d_cam_ui').launch()


if __name__ == "__main__":
    main()
