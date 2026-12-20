"""Read copied MS reference data without NX, plugin code, or licence services.

Default root: XC/reference/MS_NXTOOLS. No fallback to the original installation.
Text is data only: no eval, template loading, writes, or strategy execution.
"""
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath

VERSION = "0.1.0"
ROOT = Path(__file__).resolve().parent / "reference" / "MS_NXTOOLS"
XC_ROOT = Path(__file__).resolve().parent
SOURCE = "MosmData/MsAutoCamMassed/SysSource/"
MAX_FILE_BYTES = 16 * 1024 * 1024
CONFIG_NAMES = {
    "ms_part_cam_auto_config.txt", "ms_part_cam_auto_find_tool_diam_from_size.txt",
    "ms_toolmagazine_config.txt", "ms_tool_paramtype_name.txt", "ms_hole_auto_cam.txt",
    "ms_ele_auto_cam_combo_option.txt", "ms_ele_auto_cam_config.txt", "ms_ele_autocam_config.txt",
    "ms_ele_auto_cam_list_column.txt", "ms_ele_auto_cam_ele_color.txt",
    "ms_cam_auxiliary_param_list.txt", "ms_cam_auxiliary_param_config.txt",
    "ms_cam_auxiliary_insert_opers.txt", "ms_cam_auxiliary_config.txt",
    "ms_cam_auxiliary_left_toolbar.txt", "ms_cams_program_config.txt",
    "ms_cams_oper_params_config.txt", "ms_plunge_milling_tool_config.txt",
}
LABELS = {
    "configuration": "原始配置", "frame_strategy": "框/槽策略", "shape_strategy": "外形策略",
    "hole_strategy": "孔策略", "process_route": "工艺路线", "direction": "方位配置",
    "combination": "组合配置", "frame_options": "框加工选项", "hole_options": "孔加工选项",
    "tool_library": "刀库名称（二进制未解析）",
    "frame_strategy_2d": "2D框/槽策略", "shape_strategy_2d": "2D外形策略",
    "hole_strategy_2d": "2D孔策略",
}
CSV_HEADERS = {"策略名称", "识别类型", "孔段最小直径", "工艺名称", "组合名称", "方位名称", "基本信息"}
REF_KEYS = {
    "MS_PART_AUTO_CAM_TOOL_MAGAZINE_NAME": ("ToolManagement/ToolMagazineList", ".ms"),
    "MS_PART_CAM_AUTO_SELECT_DAOKU_NAME": ("ToolManagement/ToolMagazineList", ".ms"),
    "MS_PART_AUTO_CAM_SHAPE_TEMPL_NAME": ("CamFrame/ShapeTempls", ".csv"),
    "MS_PART_AUTO_CAM_FRAME_TEMPL_NAME": ("CamFrame/FrameTempls", ".csv"),
    "MS_PART_AUTO_CAM_HOLE_TEMPL_NAME": ("CamHole/HoleTempls", ".csv"),
    "绑定刀库": ("ToolManagement/ToolMagazineList", ".ms"),
}


def _root(root):
    result = Path(ROOT if root is None else root).resolve()
    if root is None:
        try:
            result.relative_to(XC_ROOT.resolve())
        except ValueError:
            raise ValueError("Default reference root must remain inside XC") from None
    return result


def _relative(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError("Use a nonempty relative path with forward slashes")
    p = PurePosixPath(value)
    if p.is_absolute() or any(x in ("..", ".") for x in value.split("/")) or ":" in value:
        raise ValueError("Reference path must stay inside the copied root")
    return p.as_posix()


def category(relative_path):
    """An explicit data allowlist excludes executable/licence modules by design."""
    rel = _relative(relative_path)
    p = PurePosixPath(rel)
    if p.parent.as_posix() == "Config" and p.name in CONFIG_NAMES:
        return "configuration"
    if (rel.startswith(("Config/cam_params_list/", "Config/cam_auxiliary_templs/"))
            and p.suffix.lower() == ".txt"):
        return "configuration"
    if not rel.startswith(SOURCE):
        return None
    tail = rel[len(SOURCE):]
    if tail.startswith("ToolManagement/ToolMagazineList/") and p.suffix.lower() == ".ms":
        return "tool_library"
    if p.suffix.lower() not in (".csv", ".txt"):
        return None
    for folder, kind in [("CamFrame/FrameTempls/", "frame_strategy"),
                         ("CamFrame/ShapeTempls/", "shape_strategy"),
                         ("CamHole/HoleTempls/", "hole_strategy"),
                         ("CamFrame2D/FrameTempls/", "frame_strategy_2d"),
                         ("CamFrame2D/ShapeTempls/", "shape_strategy_2d"),
                         ("CamHole2D/HoleTempls/", "hole_strategy_2d"),
                         ("CamProcessRoute/", "process_route"),
                         ("CamFrame/FrameDirTempls/", "direction")]:
        if tail.startswith(folder):
            return kind
    if tail == "CamFrame/ms_cam_frame_assemble_config.csv":
        return "combination"
    if p.parent.as_posix() == (SOURCE + "CamFrame").rstrip("/"):
        return "frame_options"
    if p.parent.as_posix() == (SOURCE + "CamHole").rstrip("/"):
        return "hole_options"
    return None


def _path(root, relative_path):
    rel = _relative(relative_path)
    if category(rel) is None:
        raise ValueError("Not an allowed reference data file: " + rel)
    path = (root / rel).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError("Reference link escapes the copied root") from None
    return path


def _read(path):
    # Bound reads also work while the copy is still in progress.
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("Reference file exceeds the 16 MiB inspection limit")
    return data


def decode_text(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16"), "utf-16-bom"
    if b"\x00" in data:
        raise ValueError("Binary content in a text reference; no guessed decoder")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("gb18030"), "gb18030"


def list_resources(root=None):
    """Return copied-file identities, including inventory-only tool-library names."""
    base = _root(root)
    result = dict(ok=False, status="reference_copy_pending", version=VERSION, root=str(base),
                  resources=[], warnings=[], read_only=True, generation_supported=False,
                  binding_precedence=None)
    if not base.is_dir():
        result["warnings"].append("参考副本目录尚未就绪：" + str(base))
        return result
    # Enumerate only data roots. Do not even inventory original program/licence dirs.
    for directory in (base / "Config", base / SOURCE):
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*")):
            rel = path.relative_to(base).as_posix()
            kind = category(rel)
            if kind is None or not path.is_file():
                continue
            try:
                actual = _path(base, rel)
                data = _read(actual)
                digest = hashlib.sha256(data).hexdigest()
                encoding = None if kind == "tool_library" else decode_text(data)[1]
                result["resources"].append(dict(id=rel, name=path.stem, relative_path=rel,
                    path=str(actual), category=kind, category_label=LABELS[kind],
                    bytes=len(data), sha256=digest, encoding=encoding,
                    encoding_scope="strict decode compatibility; original code page not independently proven",
                    status="binary_name_only" if kind == "tool_library" else "readable_reference"))
            except (OSError, ValueError, UnicodeError) as exc:
                result["warnings"].append(rel + ": " + str(exc))
    result["ok"] = bool(result["resources"]) and not result["warnings"]
    result["status"] = ("reference_listed" if result["ok"] else
                        "reference_partial" if result["resources"] else "reference_copy_pending")
    return result


def _lines(text):
    return [dict(line=i, raw=line) for i, line in enumerate(text.splitlines(), 1)]


def _text_rows(text):
    rows = []
    for item in _lines(text):
        line = item["raw"].strip()
        if not line or line.startswith(("#", ";")):
            continue
        row = dict(item, role="text", fields=None)
        if "=" in line:
            key, value = line.split("=", 1)
            row.update(role="key_value", key=key.strip(), value=value.strip())
        elif "," in line:
            row.update(role="unlabelled_columns", fields=next(csv.reader([item["raw"]])))
        rows.append(row)
    return rows


def _csv_rows(text):
    physical = text.splitlines(keepends=True)
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    rows, headers, blocks, comments = [], [], [], []
    previous, header, block = 0, None, None
    for fields in reader:
        first_line, last_line = previous + 1, reader.line_num
        raw = "".join(physical[previous:last_line]).rstrip("\r\n")
        previous = last_line
        first = fields[0].strip() if fields else ""
        if not first:
            continue
        if first.startswith("#"):
            comments.append(dict(line=first_line, end_line=last_line, raw=raw))
            name = first.lstrip("#").strip()
            if name in CSV_HEADERS:
                header = dict(line=first_line, columns=[name] + fields[1:])
                headers.append(header)
            continue
        row = dict(line=first_line, end_line=last_line, raw=raw, fields=fields,
                   role="data", block_line=block, header_line=header["line"] if header else None)
        if first in ("[MSFRAME]", "[MSHOLE]"):
            block = first_line
            blocks.append(dict(line=first_line, name=fields[1] if len(fields) > 1 else "", fields=fields))
            header = None
            row.update(role="block", block_line=block, header_line=None)
        elif first.startswith(("version=", "columns=", "绑定刀库=")):
            key, value = first.split("=", 1)
            row.update(role="key_value", key=key, value=value)
        if row["role"] == "data":
            columns = header["columns"] if header else None
            aligned = bool(columns) and len(columns) == len(fields) and len(set(columns)) == len(columns)
            row.update(header_columns=columns, header_width_matches=bool(columns) and len(columns) == len(fields),
                       declared_values=dict(zip(columns, fields)) if aligned else None,
                       schema_status="declared_header_aligned" if aligned else
                       "header_mismatch" if columns else "no_declared_header")
        rows.append(row)
    return rows, headers, blocks, comments


def _references(rows, base):
    found = []
    for row in rows:
        if row.get("role") != "key_value" or row.get("key") not in REF_KEYS:
            continue
        folder, suffix = REF_KEYS[row["key"]]
        value = row["value"]
        item = dict(line=row["line"], key=row["key"], value=value,
                    binding_precedence=None, resolution="filename_candidate_only")
        # Values are never allowed to inject paths or escape the copied tree.
        if not value or any(c in value for c in "/\\:") or value in (".", ".."):
            item.update(candidate=None, exists=False, error="Not a plain reference name")
        else:
            candidate = SOURCE + folder + "/" + value + suffix
            try:
                item.update(candidate=candidate, exists=_path(base, candidate).is_file())
            except ValueError as exc:
                item.update(candidate=candidate, exists=False, error=str(exc))
        found.append(item)
    return found


def inspect_resource(relative_path, root=None, expected_sha256=None):
    """Parse copied data with exact physical line/column provenance; never execute it."""
    base = _root(root)
    rel = _relative(relative_path)
    path = _path(base, rel)
    data = _read(path)
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError("Reference changed after listing; refresh before inspecting")
    kind = category(rel)
    result = dict(ok=True, status="reference_inspected", version=VERSION, reference_document=True,
                  source=dict(root=str(base), relative_path=rel, path=str(path), sha256=digest,
                              bytes=len(data), encoding=None), category=kind,
                  category_label=LABELS[kind], name=path.stem, rows=[], headers=[], blocks=[],
                  comments=[], raw_lines=[], references=[], warnings=[], binding_precedence=None,
                  read_only=True, generation_supported=False)
    if kind == "tool_library":
        result.update(status="binary_name_only", tool_library_name=path.stem,
                      tool_parameters=None, binary_decoded=False)
        result["warnings"].append("仅复用文件名；刀库二进制未解析，不推断刀径、刃长、刀号。")
        return result
    text, encoding = decode_text(data)
    result["source"]["encoding"] = encoding
    result["raw_lines"] = _lines(text)
    if path.suffix.lower() == ".csv":
        result["rows"], result["headers"], result["blocks"], result["comments"] = _csv_rows(text)
    else:
        result["rows"] = _text_rows(text)
        result["comments"] = [r for r in result["raw_lines"] if r["raw"].lstrip().startswith(("#", ";"))]
    result["references"] = _references(result["rows"], base)
    result["versions"] = [dict(line=r["line"], value=r["value"]) for r in result["rows"] if r.get("key") == "version"]
    result["schema_mismatch_lines"] = [r["line"] for r in result["rows"] if r.get("schema_status") == "header_mismatch"]
    if result["schema_mismatch_lines"]:
        result["status"] = "reference_schema_unresolved"
        result["warnings"].append("表头与数据不匹配；保留列号，不将错位值绑定到刀路参数。")
    duplicates = {}
    for block in result["blocks"]:
        duplicates.setdefault(block["name"], []).append(block["line"])
    result["duplicate_block_names"] = {k: v for k, v in duplicates.items() if len(v) > 1}
    result["warnings"].append("配置只供浏览；特殊值/选刀规则/绑定优先级未自动解释，不执行生成。")
    return result


def display_rows(document, limit=500):
    """Field/value rows for native UI or text; explicit truncation, no invented schema."""
    source = document["source"]
    rows = [("类别", "模圣参考配置 / " + document["category_label"]),
            ("文件", source["path"]), ("原相对路径", source["relative_path"]),
            ("SHA256", source["sha256"]), ("编码", source["encoding"] or "二进制未解码"),
            ("状态", document["status"]), ("绑定优先级", "未确定"), ("生成执行", "未接入；只读浏览")]
    if document.get("tool_library_name"):
        rows.append(("刀库名称（文件名）", document["tool_library_name"]))
    rows.extend(("提示", str(w)) for w in document["warnings"])
    rows.extend(("版本 L%d" % v["line"], v["value"]) for v in document.get("versions", []))
    for ref in document["references"]:
        rows.append(("文件引用 L%d / %s" % (ref["line"], ref["key"]),
                     "%s；副本%s；优先级未知" % (ref.get("candidate") or ref["value"], "存在" if ref["exists"] else "未找到")))
    seen = set()
    for header in document["headers"]:
        columns = tuple(header["columns"])
        if columns not in seen:
            seen.add(columns)
            rows.append(("声明表头 L%d / %d列" % (header["line"], len(columns)),
                         " | ".join("%02d:%s" % (i, c) for i, c in enumerate(columns, 1))))
    entries = document["rows"]
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
        raise ValueError("limit must be None or a positive integer")
    shown = entries if limit is None else entries[:limit]
    for row in shown:
        label = "L%d" % row["line"]
        if row.get("role") == "key_value":
            rows.append((label + " / " + row["key"], row["value"]))
        elif row.get("declared_values") is not None:
            rows.append((label + " / " + str(row["fields"][0]),
                         " | ".join(k + "=" + v for k, v in row["declared_values"].items())))
        elif row.get("fields") is not None:
            label += " / 未映射列" if row.get("schema_status") in ("header_mismatch", "no_declared_header") else " / 原始列"
            rows.append((label, " | ".join("列%02d=%s" % (i, v) for i, v in enumerate(row["fields"], 1))))
        else:
            rows.append((label, row["raw"]))
    if len(shown) < len(entries):
        rows.append(("展示截断", "已显示%d/%d行；inspect_resource保留全部原始行；CLI inspect无截断" % (len(shown), len(entries))))
    return rows


def format_list(catalog):
    lines = ["模圣参考配置 | " + catalog["status"], "副本目录: " + catalog["root"]]
    for row in catalog["resources"]:
        lines.append("[%s] %s | %s | %s" % (row["category_label"], row["name"],
                     row["encoding"] or "二进制名称", row["relative_path"]))
    lines.extend("提示: " + w for w in catalog["warnings"])
    return "\n".join(lines)


def main(argv=None):
    """CLI emits human-readable text by default; output is stdout only."""
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "inspect"), nargs="?", default="list")
    parser.add_argument("relative_path", nargs="?")
    parser.add_argument("--root")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.action == "inspect":
        if not args.relative_path:
            parser.error("inspect requires relative_path")
        result = inspect_resource(args.relative_path, args.root)
        text = "\n".join(k + ": " + v for k, v in display_rows(result, limit=None))
    else:
        result = list_resources(args.root)
        text = format_list(result)
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else text)
    return result


if __name__ == "__main__":
    main()
