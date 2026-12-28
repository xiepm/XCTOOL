"""Exercise the standalone read-only template API in a relocated, isolated runtime."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch


RUNTIME = Path(__file__).resolve().parents[1] / "runtime/xc"


class Group:
    def __init__(self, tag, owner):
        self.Tag, self.OwningPart = tag, owner
        self.Name, self.JournalIdentifier = "工艺组", f"GROUP {tag}"
        self.members = []

    def GetMembers(self):
        return self.members


class Parts(list):
    def __init__(self, target, template):
        super().__init__([target])
        self.Work = self.Display = target
        self.source = template
        self.opens = 0
        self.status = NS(NumberUnloadedParts=1, GetStatusDescription=lambda i: "部件载入提示",
                         Dispose=Mock())

    def OpenBase(self, path):
        self.opens += 1
        self.append(self.source)
        return self.source, self.status


class TemplateBrowserTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.base = root / "NX"
        self.metric = self.base / "mach/resource/template_part/metric"
        self.metric.mkdir(parents=True)
        self.prt = self.metric / "mill_planar.prt"
        self.prt.touch()
        self.runtime = root / "独立版/xc"
        self.runtime.mkdir(parents=True)
        for name in ("template_assistant.py", "template_catalog.py", "api_entry.py"):
            shutil.copyfile(RUNTIME / name, self.runtime / name)
        self.user = self.runtime / "Application/templates"
        self.user.mkdir(parents=True)
        self.custom = self.user / "试铣.PRT"
        self.custom.touch()

        self.target = NS(Tag=5, FullPath=str(root / "当前工程.prt"), Leaf="当前工程")
        self.part = NS(Tag=6, FullPath=str(self.prt), Leaf="mill_planar", IsModified=True,
                       PartUnits="Millimeters")
        self.ops = [NS(Tag=i, Name="原始名", JournalIdentifier=f"OP {i}", OwningPart=self.part)
                    for i in (31, 32)]
        self.part.CAMSetup = NS(Tag=7, CAMOperationCollection=self.ops,
                                GetTemplateStatus=lambda op: (op.Tag == 31, op.Tag == 32))
        self.parts = Parts(self.target, self.part)
        self.group = Group(11, self.target)
        child = Group(12, self.target)
        self.group.members = [child, self.ops[0]]
        child.members = [self.group]
        self.target.CAMSetup = NS(Tag=8, GetRoot=lambda view: self.group,
                                  GetTemplateStatus=lambda obj: (obj.Tag == 12, False),
                                  CopyObjects=Mock(side_effect=AssertionError("copy attempted")))
        self.session = NS(Parts=self.parts, IsCamSessionInitialized=lambda: True,
                          GetEnvironmentVariableValue=lambda key: "",
                          CAMSession=NS(GetTemplateTypes=lambda: ["mill_planar", "UNLISTED"],
                                        GetTemplateSubtypes=Mock(return_value=["FACE_MILLING"])))
        nx, cam = ModuleType("NXOpen"), ModuleType("NXOpen.CAM")
        nx.Session, nx.CAM = NS(GetSession=lambda: self.session), cam
        cam.NCGroup = Group
        cam.CAMSetup = NS(View=NS(ProgramOrder=1, MachineMethod=2, MachineTool=3, Geometry=4))
        cam.CAMSession = NS(ObjectSubtype=NS(Operation=99))
        for handle in (patch.dict(sys.modules, {"NXOpen": nx, "NXOpen.CAM": cam}),
                       patch.object(sys, "path", list(sys.path)),
                       patch.dict(os.environ, {"UGII_BASE_DIR": str(self.base), "UGII_ROOT_DIR": ""})):
            handle.start()
            self.addCleanup(handle.stop)
        spec = importlib.util.spec_from_file_location("_test_xc_api", self.runtime / "api_entry.py")
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)
        self.browser = self.api._local_module("template_assistant")

    def invoke(self, action, **args):
        return json.loads(self.api.invoke("templates/" + action, json.dumps(args, ensure_ascii=False)))

    def test_list_relocated_runtime_and_no_duplicate_or_recursive_scan(self):
        (self.user / "test.txt").touch()
        (self.user / "sub").mkdir()
        nested = self.user / "sub/nested.prt"
        nested.touch()
        dirs = [str(self.user), str(self.user), str(self.metric)]
        self.assertEqual(self.invoke("list", user_dirs=dirs), [str(self.prt), str(self.custom)])
        files = self.browser.list_templates(user_dirs=dirs, recursive=True)
        self.assertEqual(len(files["roots"]), 2)
        self.assertEqual({r["path"] for r in files["templates"]},
                         {str(self.prt), str(self.custom), str(nested)})
        self.assertEqual(self.parts.opens, 0)

    def test_environment_fallback_and_absent_installation(self):
        os.environ["UGII_BASE_DIR"] = ""
        os.environ["UGII_ROOT_DIR"] = str(self.base / "UGII")
        self.assertEqual(self.invoke("list"), [str(self.prt)])
        os.environ["UGII_ROOT_DIR"] = ""
        isolated = self.browser.list_templates(user_dirs=[self.user])
        self.assertEqual([r["name"] for r in isolated["templates"]], ["试铣"])
        self.assertTrue(isolated["warnings"])
        self.session.GetEnvironmentVariableValue = lambda k: str(self.base) if k == "UGII_BASE_DIR" else ""
        self.assertEqual(self.invoke("list"), [str(self.prt)])

    def test_invalid_directories_and_report_unavailable(self):
        for bad in (str(self.user), {"a": str(self.user)}, [""], [None]):
            with self.subTest(bad=bad):
                self.assertFalse(self.invoke("list", user_dirs=bad)["ok"])
        result = self.browser.list_templates(user_dirs=[self.user / "missing"])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertEqual(result["templates"][0]["path"], str(self.prt))

    def test_resolved_path_cannot_escape_template_directory(self):
        external = self.user.parent / "elsewhere.prt"
        external.touch()
        link = self.user / "link.prt"
        link.touch()
        # Model a junction target without requiring Windows symlink privileges.
        resolve = Path.resolve
        def redirected(path, *args, **kwargs):
            return external if path == link else resolve(path, *args, **kwargs)
        with patch.object(Path, "resolve", redirected):
            self.assertEqual(self.invoke("list", user_dirs=[str(self.user)]),
                             [str(self.prt), str(self.custom)])

    def test_inspect_keeps_operation_ids_template_status_and_user_state(self):
        result = self.invoke("inspect", template_path=str(self.prt))
        self.assertTrue(result["ok"])
        self.assertIn("部件载入提示", result["warnings"])
        self.assertEqual(result["part"]["tag"], 6)
        self.assertEqual(result["cam_setup_tag"], 7)
        self.assertEqual(result["load_policy"], "retain_loaded")
        self.assertTrue(result["ownership_consistent"])
        self.assertTrue(result["is_modified"])
        self.assertEqual([(row["id"], row["name"], row["tag"], row["use_as_template"],
                           row["create_with_parent"]) for row in result["operations"]],
                         [("OP 31", "原始名", 31, True, False), ("OP 32", "原始名", 32, False, True)])
        self.ops[0].OwningPart = self.target
        second = self.invoke("inspect", template_path=str(self.prt))
        self.assertFalse(second["ownership_consistent"])
        self.assertEqual(second["operations"][0]["owning_part"]["tag"], self.target.Tag)
        self.assertEqual(self.parts.opens, 1)
        self.parts.status.Dispose.assert_called_once()
        self.assertIs(self.parts.Work, self.target)
        self.assertIs(self.parts.Display, self.target)
        self.assertTrue(self.part.IsModified)

    def test_no_implicit_cam_switch_and_reject_wrong_or_unavailable_part(self):
        self.session.IsCamSessionInitialized = lambda: False
        self.assertFalse(self.invoke("inspect", template_path=str(self.prt))["ok"])
        self.assertFalse(self.invoke("capabilities")["cam_initialized"])
        self.session.IsCamSessionInitialized = lambda: True
        self.assertFalse(self.invoke("inspect", template_path=str(self.prt.with_suffix(".txt")))["ok"])
        self.assertFalse(self.invoke("inspect", template_path=str(self.metric / "absent.prt"))["ok"])
        self.assertEqual(self.parts.opens, 0)
        self.assertFalse(self.invoke("inspect", template_path=str(self.custom))["ok"])
        self.parts.status.Dispose.assert_called_once()

    def test_capabilities_registered_types_only_and_no_creation(self):
        result = self.invoke("capabilities", template_type="mill_planar")
        self.assertEqual(result["template_types"], ["mill_planar"])
        self.assertEqual(result["template_sources"]["mill_planar"]["path"], str(self.prt))
        self.assertEqual(result["excluded_type_count"], 1)
        self.assertEqual(result["operation_subtypes"], ["FACE_MILLING"])
        self.assertEqual(set(result["parents"]), {"program", "method", "tool", "geometry"})
        self.assertTrue(all([v["id"] for v in rows] == ["GROUP 11"]
                            for rows in result["parents"].values()))
        self.assertFalse(self.invoke("capabilities", template_type="UNLISTED")["ok"])
        self.session.CAMSession.GetTemplateSubtypes.assert_called_once_with("mill_planar", 99)
        self.assertTrue(result["copy_api_present"])
        self.assertFalse(result["copy_api_available"])
        self.assertFalse(result["cross_part_copy_supported"])
        self.assertEqual(result["supported_create_modes"], [])
        self.assertEqual(result["experimental_create_modes"], [])
        self.assertFalse(hasattr(self.browser, "create_operation"))
        self.assertFalse(hasattr(self.browser.TemplateAssistant, "create_operation"))
        self.assertFalse(self.invoke("create", mode="template", confirm=True)["ok"])
        self.target.CAMSetup.CopyObjects.assert_not_called()
        self.assertEqual(self.parts.opens, 0)


if __name__ == "__main__":
    unittest.main()
