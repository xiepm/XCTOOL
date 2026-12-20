"""A material result must be the untouched, ordered native assembly at both scales."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import WorkbenchThreadRaw as raw
import WorkbenchThreadRelief as rel
import WorkbenchThreadForm as form


class RawTrialTests(unittest.TestCase):
    def test_virtual_cutter_is_explicit_and_cannot_substitute_for_catalog(self):
        self.assertIs(form.trial_form(None, False), form.CATALOG_FORM)
        self.assertIs(form.trial_form(None, True), form.RELIEF_FORM)
        with self.assertRaises(ValueError):
            form.trial_form("catalog.dxf", True)
        tooth=form.RELIEF_FORM
        self.assertNotEqual(tooth.identity, form.CATALOG_FORM.identity)
        self.assertEqual(len(tooth.edge), 4)
        self.assertAlmostEqual(tooth.edge[2][1]-tooth.edge[1][1], .160)
        self.assertAlmostEqual(tooth.center_height, tooth.edge[1][1]+.080)
        self.assertEqual(raw.definition()["profile_sha256"], tooth.source_sha256)
        self.assertTrue(raw.definition()["virtual"])

    def test_groove_extents_and_both_flanks(self):
        for outer in (True,False):
            h=dict(external=outer,center=(1,2,8),depth_mm=6,passes=[dict(limit_mm=3.19 if outer else 4.12)])
            with patch.object(rel,"reference_offsets",return_value=lambda z,k:.144*k):
                groove,base,minus,plus=rel.passes(h,Path(),64)
            self.assertAlmostEqual(min(a[2] for a in groove)-.08,2-.47)
            self.assertAlmostEqual(max(a[2] for a in groove)+.08,2+1.07)
            for a,b,c in zip(base,minus,plus):
                self.assertAlmostEqual(a[2]-.144,b[2]-.08)
                self.assertAlmostEqual(a[2]+.144,c[2]+.08)
            with patch.object(rel,"reference_offsets",return_value=lambda z,k:.25*k):
                with self.assertRaises(ValueError):
                    list(rel.passes(h,Path(),64))

    def test_tetrahedron_open_duplicate_reversed_and_submicron_crack(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"ipw.json"
            a,b,c,e=(0,0,0),(1,0,0),(0,1,0),(0,0,1)
            good=[(a,c,b),(a,b,e),(a,e,c),(b,c,e)]
            def measure(triangles):
                data=dict(units="mm",source="NX_native_toolpath_IPW",triangles=triangles)
                f.write_bytes((json.dumps(data,separators=(",",":"))+"\n").encode())
                before=f.read_bytes()
                r=raw.raw_topology(f)
                self.assertEqual(f.read_bytes(),before)
                return r
            self.assertEqual(measure(good),dict(triangles=4,incidence_errors=0,opposite=True,zero_area_triangles=0))
            self.assertEqual(measure(good[:-1])["incidence_errors"],3)
            self.assertEqual(measure(good+good[:1])["incidence_errors"],3)
            self.assertFalse(measure([(a,b,c)]+good[1:])["opposite"])
            self.assertGreater(measure([((0,0,1e-12),c,b)]+good[1:])["incidence_errors"],0)
            self.assertEqual(measure([(a,b,(.5,0,0))])["zero_area_triangles"],1)

    def test_no_pass_on_incomplete_or_unresolved_samples(self):
        valid=dict(points=42,offset=.06,mesh_sha256="sha",irregular=0,residual=[],boundary=[],missing=[])
        raw.ensure(valid,"sha",42,.06,{"tag"})
        for k,v in dict(points=41,offset=.07,irregular=1,mesh_sha256="derived",
                        residual=[1],boundary=[1],missing=[1]).items():
            with self.subTest(k=k), self.assertRaises(ValueError):
                raw.ensure(dict(valid,**{k:v}),"sha",42,.06,{"tag"})

    def test_two_distinct_native_profiles_per_assembly(self):
        for external in (False,True):
            settings=[raw.settings(external,first) for first in (True,False)]
            self.assertNotEqual(settings[0],settings[1])
            for config in settings:
                self.assertGreater(config["needle_count"],0)
                self.assertGreater(config["chordal_tolerance_mm"],0.)
                self.assertLessEqual(config["chordal_tolerance_mm"],.001)

    def test_example_binds_raw_and_trial_records(self):
        import hashlib
        folder=Path(__file__).resolve().parents[1]/"examples"
        evidence=json.loads((folder/"xc_thread_relief.json").read_bytes())
        data=(folder/"xc_thread_raw.json").read_bytes()
        self.assertEqual(evidence["raw_validation_sha256"],hashlib.sha256(data).hexdigest())
        trial=json.loads(data)
        self.assertEqual(trial["cutter"],raw.definition())
        self.assertEqual(set(trial["inputs"]),set(raw.INPUTS))
        self.assertEqual(evidence["part_sha256"],trial["part_sha256"])
        self.assertNotIn("repair_sha256",evidence)
        self.assertNotEqual(trial["ipw"]["raw_sha256"],trial["ipw_uniform"]["raw_sha256"])
        for phase in ("ipw","ipw_uniform"):
            r=trial[phase]
            self.assertEqual(r["incidence_errors"],0)
            self.assertTrue(r["opposite"])
            self.assertEqual(r["zero_area_triangles"],0)
