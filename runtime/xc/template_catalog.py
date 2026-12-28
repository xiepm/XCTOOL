"""Read-only filesystem side of the original XC NX template browser."""
import os
from pathlib import Path


def nx_base(nx_base_dir=None):
    """Resolve an installation, never guess a local drive or scan the process cwd."""
    base = nx_base_dir or os.environ.get("UGII_BASE_DIR")
    if base:
        return Path(base).expanduser()
    root = os.environ.get("UGII_ROOT_DIR")
    if root:
        return Path(root).expanduser().parent
    return None


def list_templates(nx_base_dir=None, user_dirs=None, recursive=False):
    """List metric NX templates and explicitly selected folders, without loading PRTs."""
    if user_dirs is not None and not isinstance(user_dirs, (list, tuple)):
        raise ValueError("user_dirs must be a list of directory paths")
    result = {"ok": True, "templates": [], "roots": [], "warnings": []}
    roots = []
    base = nx_base(nx_base_dir)
    if base is None:
        result["warnings"].append("未找到 NX 安装目录，仅列出显式指定的模板目录")
    else:
        mach = base / "mach"
        if not mach.is_dir() and (base / "MACH").is_dir():
            mach = base / "MACH"
        roots.append((mach / "resource/template_part/metric", "official"))
    for value in user_dirs or ():
        if not isinstance(value, (str, os.PathLike)) or not str(value).strip():
            raise ValueError("user_dirs must contain non-empty directory paths")
        roots.append((Path(value), "user"))

    seen_roots, seen_files = set(), set()
    for directory, source in roots:
        try:
            directory = directory.expanduser().resolve()
            if directory in seen_roots:
                continue
            seen_roots.add(directory)
            result["roots"].append({"path": str(directory), "source": source})
            if not directory.is_dir():
                result["warnings"].append("模板目录不可用 " + str(directory))
                continue
            candidates = directory.rglob("*") if recursive else directory.iterdir()
            for candidate in candidates:
                if candidate.suffix.lower() != ".prt":
                    continue
                try:
                    path = candidate.resolve(strict=True)
                    if (path in seen_files or not path.is_relative_to(directory)
                            or path.suffix.lower() != ".prt" or not path.is_file()):
                        continue
                except (OSError, RuntimeError) as exc:
                    result["warnings"].append(f"{candidate} · {exc}")
                    continue
                seen_files.add(path)
                result["templates"].append({"path": str(path), "name": path.stem,
                                            "source": source, "root": str(directory)})
        except (OSError, RuntimeError) as exc:
            result["warnings"].append(f"{directory} · {exc}")
    result["templates"].sort(key=lambda row: (row["name"].casefold(), row["path"]))
    return result


def filter_registered_types(registered_types, nx_base_dir=None, user_dirs=None):
    """Match exact NX identifiers. Registration alone does not identify a source file."""
    catalog = list_templates(nx_base_dir=nx_base_dir, user_dirs=user_dirs)
    sources = {}
    for row in catalog["templates"]:
        name = row["name"]
        if name not in sources or row["source"] == "official":
            sources[name] = row
    registered = [str(key) for key in registered_types]
    allowed = [key for key in registered if key in sources]
    return {"template_types": allowed, "template_sources": {key: sources[key] for key in allowed},
            "excluded_type_count": len(registered) - len(allowed), "warnings": catalog["warnings"]}
