"""Read-only XC NX template browser. No CAM creation, copying or edits."""
from pathlib import Path

if __package__:
    from . import template_catalog as catalog
else:
    import template_catalog as catalog


API_REVISION = "2026-11-24.template-only.3"
PARENT_VIEWS = {"program": "ProgramOrder", "method": "MachineMethod",
                "tool": "MachineTool", "geometry": "Geometry"}
COPY_DISABLED_REASON = "模板浏览器仅供查询，不支持复制或创建工序"


def _installation(base, session=None):
    local = catalog.nx_base(base)
    if local is not None:
        return local
    # NX journals can expose the environment through Session only.
    if session is None:
        try:
            import NXOpen
            session = NXOpen.Session.GetSession()
        except (ImportError, AttributeError, RuntimeError):
            return None
    value = getattr(session, "GetEnvironmentVariableValue", None)
    if value:
        for key in ("UGII_BASE_DIR", "UGII_ROOT_DIR"):
            try:
                path = value(key)
            except Exception:
                continue
            if path:
                return Path(path) if key == "UGII_BASE_DIR" else Path(path).parent
    return None


def list_templates(nx_base_dir=None, user_dirs=None, recursive=False):
    return catalog.list_templates(_installation(nx_base_dir), user_dirs, recursive)


def _tag(obj):
    return int(obj.Tag) if obj is not None else None


def _part_record(part):
    if not _tag(part):
        return None
    return {"tag": _tag(part), "path": str(part.FullPath), "name": str(part.Leaf)}


def _record(obj):
    return {"id": str(obj.JournalIdentifier), "name": str(obj.Name), "tag": _tag(obj),
            "nx_type": type(obj).__module__ + "." + type(obj).__name__,
            "owning_part": _part_record(obj.OwningPart)}


class TemplateAssistant:
    """Lazy NX imports also allow direct read-only contract tests with injected objects."""

    def __init__(self, session=None, nx=None, cam=None):
        if nx is None or cam is None:
            import NXOpen
            import NXOpen.CAM
            nx, cam = NXOpen, NXOpen.CAM
        self.cam = cam
        self.session = session if session is not None else nx.Session.GetSession()

    def _groups(self, setup, view):
        pending = [setup.GetRoot(getattr(self.cam.CAMSetup.View, view))]
        seen = set()
        while pending:
            group = pending.pop()
            if not isinstance(group, self.cam.NCGroup) or not _tag(group) or _tag(group) in seen:
                continue
            seen.add(_tag(group))
            yield group
            pending.extend(reversed(list(group.GetMembers())))

    def _template_part(self, path):
        path = Path(path).expanduser().resolve()
        if path.suffix.lower() != ".prt" or not path.is_file():
            raise ValueError("请选择已存在的 .prt 模板文件 " + str(path))
        parts = self.session.Parts
        for part in parts:
            if part.FullPath and Path(part.FullPath).resolve() == path:
                return part, []
        # OpenBase is nondisplayed. Closing a newly loaded source would invalidate
        # objects still referenced by the user's NX Undo history.
        work, display = _tag(parts.Work), _tag(parts.Display)
        part, status = parts.OpenBase(str(path))
        warnings = []
        try:
            if status is not None:
                warnings.extend(str(status.GetStatusDescription(i))
                                for i in range(status.NumberUnloadedParts))
        finally:
            if status is not None:
                status.Dispose()
        if not _tag(part) or not part.FullPath or Path(part.FullPath).resolve() != path:
            raise RuntimeError("NX 未载入所选模板 " + str(path))
        if (_tag(parts.Work), _tag(parts.Display)) != (work, display):
            raise RuntimeError("工作部件或显示部件已变化，请刷新后重试")
        warnings.append("已在后台载入模板并保留在当前会话中，以保留撤销所需的对象")
        return part, warnings

    def inspect_template(self, path):
        if not self.session.IsCamSessionInitialized():
            raise ValueError("请先进入 NX 加工模块，再查看模板工序")
        part, warnings = self._template_part(path)
        result = {"ok": True, "part": _part_record(part), "path": str(part.FullPath),
                  "part_units": str(part.PartUnits), "is_modified": bool(part.IsModified),
                  "operations": [], "cam_setup_tag": None, "source_left_loaded": True,
                  "load_policy": "retain_loaded", "warnings": warnings}
        setup = part.CAMSetup
        if _tag(setup):
            result["cam_setup_tag"] = _tag(setup)
            for op in setup.CAMOperationCollection:
                row = _record(op)
                row["owner_matches_container"] = _tag(op.OwningPart) == _tag(part)
                use, create = setup.GetTemplateStatus(op)
                row.update(use_as_template=bool(use), create_with_parent=bool(create))
                result["operations"].append(row)
        result["ownership_consistent"] = all(row["owner_matches_container"]
                                             for row in result["operations"])
        return result

    def get_capabilities(self, template_type=None, nx_base_dir=None, user_dirs=None):
        work = self.session.Parts.Work
        initialized = bool(self.session.IsCamSessionInitialized())
        result = {"ok": True, "api_revision": API_REVISION, "cam_initialized": initialized,
                  "work_part": str(work.FullPath or work.Leaf) if work else None,
                  "template_types": [], "operation_subtypes": [], "parents": {},
                  "copy_api_available": False, "copy_api_present": False,
                  "cross_part_copy_supported": False, "copy_disabled_reason": COPY_DISABLED_REASON,
                  "supported_create_modes": [], "experimental_create_modes": [],
                  "template_sources": {}, "excluded_type_count": 0, "warnings": [],
                  "source_filter": "registered_name_and_allowed_prt"}
        if not initialized:
            return result
        session = self.session.CAMSession
        result.update(catalog.filter_registered_types(session.GetTemplateTypes(),
                      _installation(nx_base_dir, self.session), user_dirs))
        if template_type is not None:
            if template_type not in result["template_types"]:
                raise ValueError("未在允许的模板目录中找到 NX 注册类型 " + str(template_type))
            result["operation_subtypes"] = list(session.GetTemplateSubtypes(
                template_type, self.cam.CAMSession.ObjectSubtype.Operation))
        setup = work.CAMSetup if work is not None else None
        if _tag(setup):
            result["copy_api_present"] = callable(getattr(setup, "CopyObjects", None))
            result["parents"] = {key: [_record(g) for g in self._groups(setup, view)
                                      if not setup.GetTemplateStatus(g)[0]]
                                 for key, view in PARENT_VIEWS.items()}
        return result


def inspect_template(path):
    return TemplateAssistant().inspect_template(path)


def get_capabilities(template_type=None, nx_base_dir=None, user_dirs=None):
    return TemplateAssistant().get_capabilities(template_type, nx_base_dir, user_dirs)
