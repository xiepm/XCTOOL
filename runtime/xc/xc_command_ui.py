"""Independent NX2412 Block Styler command browser. Offline import is safe.

main(command) -> JSON launch receipt for Session.Execute/C#; the UI itself uses
tables and fields. Only an explicit action button can verify/export operations.
SDK: UGOPEN/SampleNXOpenApplications/Python/BlockStyler/TreeListDemo.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import threading

VERSION = "0.2.2"
ROOT = Path(__file__).resolve().parent
DLX = ROOT / "Application" / "dlxs" / "XCCommandBrowser.dlx"
COMMANDS = ("templates", "tools", "verify", "export")
LAST_RESULT = None
REFERENCE_TEMPLATE_DIRS = [str(ROOT / 'reference/MS_NXTOOLS' / p) for p in (
    'Template/Cam/PartAutoCam', 'Template/Cam/HoleAutoCam', 'Template/Cam/Cambase',
    'MosmData/MsAutoCamMassed/SysSource/CamOptTemplate',
    'MosmData/MsAutoCamMassed/SysSource/CamOptTemplate/UserTemplate')]


def _load_api():
    path = ROOT / "api_entry.py"
    source = path.read_bytes()
    spec = importlib.util.spec_from_file_location("_xc_command_api", path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(source, str(path), "exec"), module.__dict__)
    module._source_sha256 = hashlib.sha256(source).hexdigest()
    return module


def _load_reference():
    path = ROOT / "xc_reference_catalog.py"
    source = path.read_bytes()
    spec = importlib.util.spec_from_file_location("_xc_command_reference", path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(source, str(path), "exec"), module.__dict__)
    module._source_sha256 = hashlib.sha256(source).hexdigest()
    return module


def _text(value):
    if value is None:
        return "未提供"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return "%.6g" % value
    return str(value)


def result_status(result):
    """Do not flatten partial/unverified/unsupported into a success badge."""
    if not isinstance(result, dict):
        return "读取完成"
    errors = result.get("errors") or []
    messages = [str(e.get("message", e.get("code", "错误"))) if isinstance(e, dict) else str(e)
                for e in errors]
    if result.get("error"):
        messages.insert(0, str(result["error"]))
    status = str(result.get("status", "读取完成" if result.get("ok") is True else "未完成"))
    if result.get("ok") is not True:
        status = "未通过 / " + status
    if result.get("supported_complete") is False:
        status += "；存在未支持或未完整读取的刀具"
    if messages:
        status += "；" + "；".join(messages[:3])
    return status


def _titles(rows):
    """Decorate display text without changing lookup keys, paths or reference names."""
    from xc_direct_names import workbench
    with workbench(ROOT) as (labels, _, _):
        used = set()
        for row in rows:
            value = labels.template(row["name"])
            caption, number = value, 1
            while caption.casefold() in used:
                number += 1
                caption = value.replace("（", "_%02d（" % number, 1)
            row["caption"] = caption
            used.add(caption.casefold())


def _identity(operation):
    try:
        process = operation.GetStringUserAttribute("XC_PROCESS_ID", -1)
    except Exception:
        process = ""
    return dict(tag=int(operation.Tag), name=str(operation.Name), process_id=process or "")


def explicit_scope(operations, selected_tags=None, prefix=None):
    """Keep collection order and reject empty/ambiguous scope; never all by default."""
    if (selected_tags is None) == (prefix is None):
        raise ValueError("请明确选择工序，或输入前缀后点击选择；不能同时使用两种范围")
    if prefix is not None:
        if not isinstance(prefix, str) or not prefix.strip() or any(c in prefix for c in "*?\r\n"):
            raise ValueError("请输入非空的字面前缀，不使用通配符")
        prefix = prefix.strip()
        visible = [r for r in operations if r["name"].startswith(prefix + "_")]
        original = [r for r in operations if r.get("process_id", "").startswith(prefix + "_")]
        if visible and original and visible != original:
            raise ValueError("名称和原编号匹配到不同工序，请在列表中明确选择")
        chosen = original or visible
    else:
        tags = list(selected_tags)
        if not tags or len(set(tags)) != len(tags):
            raise ValueError("请至少选择一个不同的工序")
        chosen = [r for r in operations if r["tag"] in tags]
        if len(chosen) != len(tags):
            raise ValueError("选择已失效，请刷新列表")
    if not chosen:
        raise ValueError("没有匹配工序；前缀按“输入值_”匹配")
    for row in chosen:
        if sum(r["name"] == row["name"] for r in operations) != 1:
            raise ValueError("工序同名，API不能唯一定位：" + row["name"])
    return chosen


class CommandModel:
    """Injected API and identity reader allow meaningful offline failure tests."""
    def __init__(self, command, api, read_identity, reference_catalog=None):
        if command not in COMMANDS:
            raise ValueError("command 必须为 templates/tools/verify/export")
        self.command, self.api, self.read_identity = command, api, read_identity
        self.thread = threading.get_ident()
        self.identity = read_identity()
        self.rows, self.catalog, self.result = [], None, None
        self.reference_catalog = reference_catalog
        self.busy = False

    def guard(self):
        if threading.get_ident() != self.thread:
            raise ValueError("请在创建窗口的 NX UI 线程操作")
        now = self.read_identity()
        if (now["part_tag"], now["part_path"]) != (self.identity["part_tag"], self.identity["part_path"]):
            raise ValueError("工作部件已改变，请关闭并重新打开窗口")
        return now

    def invoke(self, action, config):
        self.guard()
        result = json.loads(self.api.invoke(action, json.dumps(config, ensure_ascii=False)))
        self.guard()
        if not isinstance(result, (dict, list)):
            raise ValueError("API回执类型错误")
        self.result = result
        if isinstance(result, dict) and result.get("error"):
            raise ValueError(str(result["error"]))
        return result

    def refresh(self):
        self.rows = []  # a failed refresh cannot leave old actionable rows
        if self.command == "templates":
            self.guard()
            reference = self.reference_catalog.list_resources() if self.reference_catalog is not None else None
            warnings = list(reference["warnings"]) if reference else []
            try:
                result = self.invoke("templates/list", {'user_dirs':REFERENCE_TEMPLATE_DIRS + [str(ROOT / "Application/templates")]})
                if not isinstance(result, list) or any(not isinstance(p, str) for p in result):
                    raise ValueError("模板列表回执无效")
            except Exception as exc:
                if reference is None or not reference["resources"]:
                    raise
                warnings.append("NX模板列表未就绪：" + str(exc))
                result = []
            self.rows = [dict(key=p, name=Path(p).stem, path=p, source_kind="nx_template",
                              source_label="模圣 CAM 模板" if Path(p).parent in [Path(d) for d in REFERENCE_TEMPLATE_DIRS]
                              else "NX模板") for p in result]
            if reference is not None:
                self.rows.extend(dict(key="reference::" + r["id"], name=r["name"], path=r["path"],
                    source_kind="ms_reference", source_label="模圣参考配置 / " + r["category_label"],
                    reference_id=r["id"], expected_sha256=r["sha256"]) for r in reference["resources"])
                self.result = dict(ok=True, status="模板与参考目录已读取" if not warnings else "部分来源待就绪",
                                   warnings=warnings, reference_status=reference["status"],
                                   reference_count=len(reference["resources"]), native_template_count=len(result))
            self.guard()
            _titles(self.rows)
        else:
            result = self.invoke("tools/list", {})
            if not isinstance(result, dict) or not isinstance(result.get("operations"), list):
                raise ValueError("刀具目录回执无效")
            self.catalog = result
            source = result.get("source") or {}
            if (source.get("part_tag"), source.get("part_path")) != (
                    self.identity["part_tag"], self.identity["part_path"]):
                raise ValueError("刀具目录来源与当前部件不一致；" + result_status(result))
            field = "tools" if self.command == "tools" else "operations"
            fresh = [dict(row, key=row["tag"]) for row in result[field]]
            if field == "operations":
                live = self.guard()["operations"]
                by_tag = {r["tag"]: r for r in live}
                if (len(by_tag) != len(live) or len(by_tag) != len(fresh)
                        or {r["tag"] for r in fresh} != set(by_tag)
                        or any(r["name"] != by_tag[r["tag"]]["name"] for r in fresh)):
                    raise ValueError("工序目录与当前工程不符，请刷新")
                for row in fresh:
                    row["process_id"] = by_tag[row["tag"]].get("process_id", "")
            self.rows = fresh
        return self.rows

    def act(self, keys):
        if self.busy:
            raise ValueError("操作正在执行")
        self.busy = True
        try:
            current = self.guard()
            selected = [row for row in self.rows if row["key"] in keys]
            if not keys or len(selected) != len(keys) or len(set(keys)) != len(keys):
                raise ValueError("请选择有效列表行")
            if self.command in ("templates", "tools"):
                if len(selected) != 1:
                    raise ValueError("一次检视一条记录")
                row = selected[0]
                if self.command == "templates":
                    if row.get("source_kind") == "ms_reference":
                        result = self.reference_catalog.inspect_resource(
                            row["reference_id"], expected_sha256=row["expected_sha256"])
                        result["display_fields"] = self.reference_catalog.display_rows(result)
                        self.guard()
                        self.result = result
                        return result
                    return self.invoke("templates/inspect", {"template_path": row["path"]})
                return dict(ok=True, status="catalog_record", tool=row,
                            operations=[op for op in self.catalog["operations"] if op.get("tool_tag") == row["tag"]])
            chosen = explicit_scope(self.rows, selected_tags=keys)
            # Re-resolve from fresh NX wrappers; name equality alone is not sufficient.
            fresh = explicit_scope(current["operations"], selected_tags=[r["tag"] for r in chosen])
            def signature(rows):
                return [(r["tag"], r["name"], r.get("process_id", "")) for r in rows]
            if signature(chosen) != signature(fresh):
                raise ValueError("工序身份或顺序已变化，请刷新后重新选择")
            return self.invoke("verify" if self.command == "verify" else "export_clsf",
                               {"operation_names": [r["name"] for r in chosen]})
        finally:
            self.busy = False


def detail_rows(result):
    """Readable native fields, never a JSON editor or a raw JSON dump."""
    if result.get("reference_document") is True:
        return result["display_fields"]
    rows = [("状态", result_status(result))]
    if "tool" in result:
        tool = result["tool"]
        for key, label in [("name", "刀具"), ("tag", "Tag"), ("kind", "类型"),
                           ("tool_number", "刀号"), ("status", "支持状态")]:
            rows.append((label, _text(tool.get(key))))
        for key, label in [("diameter_mm", "直径 mm"), ("flute_length_mm", "刃长 mm"),
                           ("tool_length_mm", "总长 mm"), ("corner_radius_mm", "圆角 mm")]:
            rows.append((label, _text(tool.get("parameters", {}).get(key))))
        for item in tool.get("unsupported", []):
            rows.append(("未支持原因", str(item)))
        for item in tool.get("errors", []):
            rows.append(("读取错误", str(item.get("message", item.get("code", "未知")))))
    for key, label in [("path", "文件"), ("part_path", "来源部件"), ("bytes", "文件字节"),
                       ("source_left_loaded", "模板保留在会话"), ("ownership_consistent", "归属一致"),
                       ("native_gouge_check", "已执行原生过切检查"),
                       ("material_removal_verified", "完整材料去除已证明")]:
        if key in result:
            rows.append((label, _text(result[key])))
    for warning in result.get("warnings", []):
        rows.append(("提示", str(warning)))
    for op in result.get("operations", []):
        if isinstance(op, str):
            rows.append(("已导出工序", op))
        elif "gouge_check_passed" in op or "native_path_valid" in op:
            rows.append((op.get("name", "工序"), "刀路 %s；切削 %s mm；过切数 %s；检查通过 %s" % (
                _text(op.get("native_path_valid")), _text(op.get("cutting_length_mm")),
                _text(op.get("gouge_count")), _text(op.get("gouge_check_passed")))))
        else:
            rows.append((op.get("name", "工序"), "Tag %s；%s" % (
                _text(op.get("tag")), "模板可用 " + _text(op.get("use_as_template"))
                if "use_as_template" in op else "关联刀具 " + _text(op.get("tool_name")))))
    return rows


class CommandDialog:
    def __init__(self, command, nx, api):
        self.nx, self.session = nx, nx.Session.GetSession()
        self.ui = nx.UI.GetUI()
        self.model = CommandModel(command, api, self.identity,
                                  _load_reference() if command == "templates" else None)
        self.dialog = self.ui.CreateDialog(str(DLX))
        self.blocks, self.nodes, self.details = {}, [], []
        self.ready, self.updating, self.error = False, False, None
        self.dialog.AddInitializeHandler(self.initialize)
        self.dialog.AddDialogShownHandler(self.shown)
        self.dialog.AddUpdateHandler(self.update)
        self.dialog.AddOkHandler(lambda: 0)  # closing never runs an action
        self.dialog.AddApplyHandler(self.apply)

    def identity(self):
        p = self.session.Parts.Work
        result = dict(part_tag=int(p.Tag) if p else None, part_path=str(p.FullPath) if p else None,
                      operations=[])
        if self.model_command_operations() and p is not None and self.session.IsCamSessionInitialized():
            setup = p.CAMSetup
            if setup is not None:
                result["operations"] = [_identity(o) for o in setup.CAMOperationCollection]
        return result

    def model_command_operations(self):
        # During model construction only identity is needed; action-time reads are fresh.
        return hasattr(self, "model") and self.model.command in ("verify", "export")

    def initialize(self):
        try:
            for key in ("groupBrowse", "groupDetails", "labelHeader", "stringFilter", "buttonRefresh",
                        "buttonScope", "buttonAction", "treeItems", "treeDetails", "labelStatus"):
                self.blocks[key] = self.dialog.TopBlock.FindBlock(key)
            command = self.model.command
            title = dict(templates="模板助手 / 模圣参考配置", tools="实际刀具目录", verify="选定工序过切检查", export="选定工序导出 CLSF")[command]
            self.blocks["groupBrowse"].Label = title
            self.blocks["groupDetails"].Label = "字段 / 结果"
            self.blocks["labelHeader"].Label = dict(
                templates="模圣参考配置只读展示；检视NX模板会加载所选PRT并保留在会话，不创建工序。",
                tools="当前毫米制部件的实际刀具与关联工序；未支持参数不填造。",
                verify="选择工序后点击检查；更新验证状态，不重算刀路。",
                export="选择工序后导出新 CLSF；CLSF 不是生产 NC。")[command]
            self.blocks["stringFilter"].Label = "名称或原编号前缀（匹配 前缀_）" if command in ("verify", "export") else "名称 / 路径筛选"
            self.blocks["stringFilter"].Value = ""
            self.blocks["buttonRefresh"].Label = "刷新列表 / 清除选择"
            self.blocks["buttonScope"].Label = "按前缀明确选中" if command in ("verify", "export") else "筛选列表"
            self.blocks["buttonAction"].Label = dict(templates="查看参考字段 / 检视NX模板", tools="查看所选刀具及关联", verify="检查选定工序", export="导出选定工序 CLSF")[command]
            self.blocks["labelStatus"].Label = "等待读取"
            self.blocks["treeItems"].SelectionModeAsString = "Multiple" if command in ("verify", "export") else "Single"
        except Exception as exc:
            self.report(exc)

    def shown(self):
        try:
            if self.error:
                return
            columns = (["来源", "名称", "路径"] if self.model.command == "templates" else
                       ["刀具", "类型", "直径 mm", "刃长 mm", "总长 mm", "圆角 mm", "刀号", "状态"]
                       if self.model.command == "tools" else ["工序", "原编号", "Tag", "关联刀具", "关联状态"])
            for i, title in enumerate(columns):
                self.blocks["treeItems"].InsertColumn(i, title, 500 if title == "路径" else
                                                     250 if i == 0 or title == "名称" else 100)
            self.blocks["treeDetails"].InsertColumn(0, "字段 / 工序", 220)
            self.blocks["treeDetails"].InsertColumn(1, "值 / 结果", 660)
            self.ready = True
            self.refresh()
        except Exception as exc:
            self.report(exc)

    def clear(self, tree, records):
        for node, _ in records:
            tree.DeleteNode(node)
        records.clear()

    def row(self, tree, values):
        node = tree.CreateNode(_text(values[0]))
        tree.InsertNode(node, self.nx.BlockStyler.Node.Null, self.nx.BlockStyler.Node.Null,
                        self.nx.BlockStyler.Tree.NodeInsertOption.Last)
        for i, value in enumerate(values[1:], 1):
            node.SetColumnDisplayText(i, _text(value))
        return node

    def populate(self, rows):
        tree = self.blocks["treeItems"]
        self.clear(tree, self.nodes)
        for row in rows:
            if self.model.command == "templates":
                values = [row.get("source_label", "NX模板"), row["caption"], row["path"]]
            elif self.model.command == "tools":
                p = row.get("parameters", {})
                values = [row["name"], row.get("kind") or row.get("cutter_type_name"), p.get("diameter_mm"),
                          p.get("flute_length_mm"), p.get("tool_length_mm"), p.get("corner_radius_mm"),
                          row.get("tool_number"), row.get("status")]
            else:
                values = [row["name"], row["process_id"], row["tag"], row.get("tool_name"), row.get("status")]
            self.nodes.append((self.row(tree, values), row["key"]))
        if self.nodes:
            tree.SelectNodes([n for n, _ in self.nodes], False, True)

    def refresh(self):
        self.clear(self.blocks["treeItems"], self.nodes)
        self.clear(self.blocks["treeDetails"], self.details)
        rows = self.model.refresh()
        self.populate(rows)
        self.blocks["labelStatus"].Label = "%s；%s 行；尚未执行选定操作" % (result_status(self.model.result), len(rows))
        if isinstance(self.model.result, dict):
            for warning in self.model.result.get("warnings", []):
                self.details.append((self.row(self.blocks["treeDetails"], ["来源提示", warning]), "来源提示"))

    def scope(self):
        value = self.blocks["stringFilter"].Value
        if self.model.command in ("verify", "export"):
            tree = self.blocks["treeItems"]
            if self.nodes:
                tree.SelectNodes([n for n, _ in self.nodes], False, True)
            selected = explicit_scope(self.model.rows, prefix=value)
            keys = {r["tag"] for r in selected}
            tree.SelectNodes([n for n, key in self.nodes if key in keys], True, True)
            self.blocks["labelStatus"].Label = "已明确选中 %s 个工序；点击操作按钮执行" % len(keys)
        else:
            value = value.strip().casefold()
            rows = [r for r in self.model.rows if value in (
                r["name"] + " " + r.get("caption", "") + " " + str(r.get("path", "")) + " " + r.get("source_label", "")).casefold()]
            self.populate(rows)
            self.blocks["labelStatus"].Label = "显示 %s 行；请选一行检视" % len(rows)

    def action(self):
        global LAST_RESULT
        tags = {int(n.Tag) for n in (self.blocks["treeItems"].GetSelectedNodes() or ())}
        keys = [key for n, key in self.nodes if int(n.Tag) in tags]
        result = self.model.act(keys)
        LAST_RESULT = result
        self.clear(self.blocks["treeDetails"], self.details)
        for title, value in detail_rows(result):
            self.details.append((self.row(self.blocks["treeDetails"], [title, value]), title))
        self.blocks["labelStatus"].Label = result_status(result)

    def report(self, exc):
        self.error = str(exc)
        if "labelStatus" in self.blocks:
            self.blocks["labelStatus"].Label = "未完成：" + self.error
        self.ui.NXMessageBox.Show("XC 辅助命令", self.nx.NXMessageBox.DialogType.Error, self.error)

    def update(self, block):
        if not self.ready or self.updating:
            return 0
        try:
            self.updating = True
            for key, call in [("buttonRefresh", self.refresh), ("buttonScope", self.scope), ("buttonAction", self.action)]:
                if block == self.blocks[key]:
                    call()
                    self.error = None
                    break
            return 0
        except Exception as exc:
            self.report(exc)
            return 1
        finally:
            self.updating = False

    def apply(self):
        self.blocks["labelStatus"].Label = "请使用列表上方明确命名的操作按钮；应用不执行检查或导出。"
        return 0


def main(command="templates"):
    """C# dispatcher: Session.Execute(..., 'main', new object[] { command })."""
    global LAST_RESULT
    LAST_RESULT = None
    if command not in COMMANDS:
        raise ValueError("command 必须为 templates/tools/verify/export")
    import NXOpen
    ui = None
    try:
        if NXOpen.Session.GetSession().Parts.Work is None:
            title = dict(templates="模板助手", tools="刀具目录", verify="工序检查", export="CLSF导出")[command]
            message = "请先打开一个零件，再使用" + title + "。"
            result = dict(ok=False, command=command, version=VERSION, status="no_work_part",
                          message=message, error=message, action_executed=False,
                          last_action_ok=None, last_action_status=None)
            try:
                NXOpen.UI.GetUI().NXMessageBox.Show(
                    "XC 辅助命令", NXOpen.NXMessageBox.DialogType.Information, message)
            except Exception as exc:
                result["notification_warning"] = str(exc)
            return json.dumps(result, ensure_ascii=False)
        import NXOpen.BlockStyler
        api = _load_api()
        ui = CommandDialog(command, NXOpen, api)
        ui.dialog.Launch()
        result = dict(ok=ui.error is None and ui.ready, command=command, version=VERSION,
                      status="closed" if ui.error is None else "ui_error", error=ui.error,
                      api_source_sha256=api._source_sha256, action_executed=LAST_RESULT is not None,
                      reference_catalog_sha256=getattr(ui.model.reference_catalog, "_source_sha256", None),
                      last_action_ok=LAST_RESULT.get("ok") if isinstance(LAST_RESULT, dict) else None,
                      last_action_status=result_status(LAST_RESULT) if LAST_RESULT is not None else None)
    except Exception as exc:
        result = dict(ok=False, command=command, version=VERSION, status="ui_error", error=str(exc))
        NXOpen.UI.GetUI().NXMessageBox.Show("XC 辅助命令", NXOpen.NXMessageBox.DialogType.Error, str(exc))
    finally:
        if ui is not None:
            ui.dialog.Dispose()
    return json.dumps(result, ensure_ascii=False)
