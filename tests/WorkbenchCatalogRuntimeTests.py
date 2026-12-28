"""Standalone command/API integration with offline, read-only NX doubles."""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

RUNTIME = Path(__file__).resolve().parents[1] / "runtime" / "xc"


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    # Keep the API's normal invocation receipts out of the source tree.
    folder = tmp_path / "独立版" / "runtime" / "xc"
    folder.mkdir(parents=True)
    for name in ("api_entry", "cam_tool_catalog", "cam_tool_selection", "xc_command_ui",
                 "cam_verification", "xc_gouge_diagnostics"):
        shutil.copyfile(RUNTIME / (name + ".py"), folder / (name + ".py"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    with patch.dict(sys.modules):
        # A module from a previously loaded installation must not be reused.
        sys.modules["cam_tool_catalog"] = NS(__file__=str(tmp_path / "old" / "cam_tool_catalog.py"))
        spec = importlib.util.spec_from_file_location("_catalog_ui", folder / "xc_command_ui.py")
        ui = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ui)
        api = ui._load_api()

        root = NS(Tag=10, Name="GENERIC_MACHINE")
        tool = NS(Tag=11, Name="粗铣 D8", GetParent=lambda: root)
        op = NS(Tag=20, Name="Rough（开粗）", GetParent=lambda view: tool,
                GetStatus=lambda: 1, AskPathExists=lambda: True,
                GetToolpathLength=lambda: 85., GetToolpathCuttingLength=lambda: 66.)
        setup = NS(Tag=30, CAMGroupCollection=[root, tool], CAMOperationCollection=[op],
                   GetRoot=lambda view: root)
        part = NS(Tag=40, FullPath=str(tmp_path / "工件.prt"), PartUnits=0, IsModified=False,
                  CAMSetup=setup)
        session = NS(Parts=NS(Work=part, Display=part))
        fields = {1000: 8., 1001: 72., 1002: 25., 1003: 0., 1004: 0., 1005: 0., 1038: 7}
        uf = NS(Part=NS(AskUnits=lambda tag: 1),
                Obj=NS(AskTypeAndSubtype=lambda tag: (109, 1) if tag == tool.Tag else (100, 0)),
                Cutter=NS(AskTypeAndSubtype=lambda tag: (1, 1)),
                Param=NS(AskIntValue=lambda tag, index: fields[index],
                         AskDoubleValue=lambda tag, index: fields[index]))
        cam = NS(CAMSetup=NS(View=NS(MachineTool=2)),
                 CAMObject=NS(Status=NS(Complete=1, Repost=2, Approved=3)))
        nx = NS(CAM=cam, UF=NS(UFSession=NS(GetUFSession=lambda: uf)),
                Session=NS(GetSession=lambda: session), BasePart=NS(Units=NS(Millimeters=0)))
        sys.modules.update({"NXOpen": nx, "NXOpen.CAM": cam, "NXOpen.UF": nx.UF})

        def invoke(action, **config):
            return json.loads(api.invoke(action, json.dumps(config)))

        def identity():
            return dict(part_tag=part.Tag, part_path=part.FullPath,
                        operations=[dict(tag=op.Tag, name=op.Name, process_id="SRC_001_01")])

        yield NS(api=api, ui=ui, folder=folder, part=part, uf=uf, op=op, fields=fields,
                 invoke=invoke, identity=identity, exports=folder / "exports")


def test_local_catalog_and_inspection_do_not_export(runtime):
    r = runtime
    mod = r.api._local_module("cam_tool_catalog")
    local = r.folder / "cam_tool_catalog.py"
    assert Path(mod.__file__) == local and mod.EXPORT_ROOT == r.exports
    assert mod._xc_source_sha256 == hashlib.sha256(local.read_bytes()).hexdigest()
    assert not r.exports.exists()
    inventory = r.invoke("tools/list")
    assert inventory["ok"] and inventory["supported_complete"] and inventory["read_only"]
    assert inventory["read_only_check"]["state_unchanged"] and inventory["read_only_check"]["inventory_stable"]
    assert inventory["tools"][0]["parameters"]["diameter_mm"] == 8.
    assert inventory["tools"][0]["tool_number"] == 7
    assert inventory["tools"][0]["operation_tags"] == [20]
    assert inventory["operations"][0]["tool_tag"] == 11
    tools = r.ui.CommandModel("tools", r.api, r.identity)
    assert [row["key"] for row in tools.refresh()] == [11]
    assert tools.act([11])["operations"][0]["tag"] == 20
    for command in ("verify", "export"):
        model = r.ui.CommandModel(command, r.api, r.identity)
        assert [row["key"] for row in model.refresh()] == [20]
    check = r.invoke("inspect_paths", operation_names=[r.op.Name])
    assert check["ok"] and check["status"] == "path_inspected"
    assert not check["native_gouge_check"] and not check["material_removal_verified"]
    assert not r.part.IsModified and not r.exports.exists()


def select(r):
    return r.invoke("tools/select", macro="{自动铣刀}", resolved_bounds=dict(
        d_min_mm=1, d_max_mm=10, r_min_mm=0, r_max_mm=0, h_min_mm=0, h_max_mm=80))


def test_partial_inventory_rejects_selection(runtime):
    r = runtime
    result = select(r)
    assert result["preview_only"] and result["selected_id"] == 11
    r.fields[1000] = float("nan")
    partial = r.invoke("tools/list")
    assert not partial["ok"] and partial["status"] == "partial"
    assert partial["tools"][0]["parameters"]["diameter_mm"] is None
    result = select(r)
    assert not result["ok"] and result["selected_id"] is None
    assert result["errors"][0]["code"] == "INVALID_CATALOG"
    assert not r.exports.exists()


def test_no_cam_setup_and_conflicting_units_fail_closed(runtime):
    r = runtime
    r.uf.Part.AskUnits = lambda tag: 2
    assert r.invoke("tools/list")["status"] == "rejected"
    r.uf.Part.AskUnits = lambda tag: 1
    r.part.CAMSetup = None
    result = r.invoke("tools/list")
    assert not result["ok"] and result["errors"][0]["code"] == "CATALOG_REJECTED"
    assert r.part.CAMSetup is None and not r.part.IsModified and not r.exports.exists()


def test_unassigned_operation_and_unsupported_cutter_remain_visible(runtime):
    r = runtime
    r.uf.Cutter.AskTypeAndSubtype = lambda tag: (2, 0)
    partial = r.invoke("tools/list")
    assert partial["ok"] and not partial["supported_complete"]
    assert partial["tools"][0]["cutter_type_name"] == "DRILL"
    assert partial["tools"][0]["status"] == "unsupported"
    r.op.GetParent = lambda view: None
    partial = r.invoke("tools/list")
    assert not partial["ok"] and partial["counts"]["unresolved_operations"] == 1
    assert partial["operations"][0]["tool_tag"] is None and not r.exports.exists()


@pytest.mark.parametrize("ext", ["json", "csv"])
def test_export_only_on_explicit_request_inside_runtime(runtime, ext):
    r = runtime
    name = "tools." + ext
    action = "tools/export_" + ext
    for invalid in ("../" + name, "NUL." + ext, "wrong.txt"):
        assert not r.invoke(action, filename=invalid)["ok"]
    assert not r.exports.exists()
    receipt = r.invoke(action, filename=name)
    path = r.exports / name
    assert receipt["ok"] and Path(receipt["path"]) == path
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == receipt["sha256"]
    assert not r.invoke(action, filename=name)["ok"] and path.read_bytes() == data
    assert not r.part.IsModified
