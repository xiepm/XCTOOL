"""Metric contract, negative cases and traceable product matches. No NX required."""
from pathlib import Path
import json
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    import WorkbenchCatalogCutters as catalog
    from WorkbenchProcessLimits import assess
finally:
    sys.path.pop(0)


def product(code, **fields):
    t=catalog.spec(code)
    dims=t["dimensions_mm"]
    result=dict(tool=catalog.PREFIX+t["name"], tool_id=t["selected_id"], material="S50C",
                kind=t["sourcekind"], flutes=t["teeth"], d=dims["D"], length=dims["L"],
                fl=dims["FL"], radius=dims["R"])
    result.update(fields)
    return result


class WorkbenchProcessLimitsTests(unittest.TestCase):
    def test_unbound_never_invents_rates(self):
        result=assess(dict(kind="flat", tool="D10", material="S50C", d=10, rpm=8000,
                           feed=2000, flutes=2, helix_diameter=8, ramp_deg=1))
        self.assertEqual(result["derived"]["fz_mm_tooth"], .125)
        self.assertAlmostEqual(result["derived"]["vc_m_min"], 80*math.pi)
        self.assertAlmostEqual(result["derived"]["helix_pitch_mm"], 8*math.pi*math.tan(math.radians(1)))
        self.assertIsNone(result["recommendation"])
        self.assertTrue(result["review"])
        self.assertFalse(result["production_release"])

    def test_real_catalogue_ids_and_synthetic_materials(self):
        for code,material,expected in [("08-00100-00020","S50C",(50000,40,.01)),
                                      ("08-00200-01003","S50C",(40000,150,.005)),
                                      ("08-00200-03060","S50C",(20000,60,.002)),
                                      ("08-00200-01003","SUS304",(32000,120,.005)),
                                      ("08-00200-03060","COPPER",(22000,65,.002))]:
            row=product(code,material=material,subtype="SLOTTING")
            with self.subTest(code=code,material=material):
                ref=assess(row)["recommendation"]
                self.assertEqual((ref["rpm"],ref["feed_mm_min"][0],ref["ap_mm"]),expected)
                self.assertEqual(ref,assess(dict(row,tool_id=None))["recommendation"])
                self.assertIsNone(assess(dict(row,material="unknown"))["recommendation"])

    def test_slot_is_not_side_milling(self):
        row=product("08-00100-00020",subtype="SIDE_MILLING")
        self.assertIsNone(assess(row)["recommendation"])
        self.assertEqual(assess(dict(row,material="铝合金"))["recommendation"]["ae_mm"],.04)
        self.assertIsNone(assess(dict(row,subtype="UNCLASSIFIED"))["recommendation"])

    def test_missing_material_still_detects_excessive_micro_load(self):
        for code,ap,limit,ap_flag in (
                ("08-00200-01003",.04,.001875,True),
                ("08-00100-00020",.08,.0009,False),
                ("08-00200-03060",.025,.0015,True)):
            with self.subTest(code=code):
                row=product(code,material="",rpm=3000,feed=600,stepdown=ap)
                result=assess(row)
                self.assertIsNone(result["recommendation"])
                msg=" ".join(result["errors"])
                self.assertIn("超出已核对照，不可放行",msg)
                self.assertIn("fz 0.1 > %g mm/齿"%limit,msg)
                self.assertEqual("ap " in msg,ap_flag)
                self.assertIn("F 600",msg)
                self.assertTrue(any("非刀具极限" in text for text in result["review"]))
                self.assertIsNone(assess(dict(row,material="S50C",subtype="SLOTTING"))["recommendation"])

    def test_extrema_are_not_recipes_or_diameter_defaults(self):
        row=product("08-00200-03060",material="",rpm=20000,feed=60,stepdown=.002)
        self.assertFalse(assess(row)["errors"])
        self.assertIsNone(assess(row)["recommendation"])
        self.assertTrue(assess(dict(row,stepdown=.00201))["errors"])
        self.assertTrue(assess(dict(row,rpm=10000))["errors"])
        self.assertFalse(assess(dict(row,tool="UNBOUND",tool_id="",feed=600))["errors"])

    def test_identity_and_geometry(self):
        row=product("08-00200-01003")
        for change in [dict(d=.2),dict(flutes=4),dict(tool_id=row["tool_id"]+"0"),
                       dict(tool="XC_CATALOG_NS_MHR230_D03"),dict(length=.1)]:
            result=assess(dict(row,**change))
            self.assertTrue(result["errors"])
            self.assertIsNone(result["recommendation"])

    def test_tool_geometry_is_checked_even_without_a_matching_cycle(self):
        for code,kind in (("8712500","flat"),("08-00200-01003","drill"),("CUSTOM_FLAT_D8","drill")):
            row=product(code,kind=kind)
            original=assess(row)
            self.assertFalse(original["errors"])
            self.assertIsNone(original["recommendation"])
            changed=assess(dict(row,fl=row["fl"]*.9))
            self.assertIn("实读刀具 fl 与目录 "+code+" 不符",changed["errors"])
            self.assertIsNone(changed["recommendation"])

    def test_drilling_references_require_hardness_and_coolant(self):
        for code,rpm,fn in [("8712500",5800,[.10,.20]),("8706600",4800,[.12,.24])]:
            row=product(code,coolant="INTERNAL_WATER_SOLUBLE",hardness_hb=200)
            ref=assess(row)["recommendation"]
            self.assertEqual((ref["rpm"],ref["fn_mm_rev"]),(rpm,fn))
            for change in [dict(hardness_hb=None),dict(hardness_hb=240),dict(coolant="OFF")]:
                self.assertIsNone(assess(dict(row,**change))["recommendation"])
        drill=assess(product("R1003.6",depth=15))
        self.assertIsNone(drill["recommendation"])
        self.assertIn("14.4",drill["ranges"]["depth"])

    def test_feed_sync_only_for_tapping(self):
        row=dict(pitch=1.25,thread_starts=2,feed=2500,rpm=1000,kind="tap")
        self.assertEqual(assess(row)["derived"]["tap_feed_mm_min"],2500)
        self.assertTrue(assess(dict(row,feed=1250))["errors"])
        self.assertNotIn("tap_feed_mm_min",assess(dict(row,kind="thread_mill"))["derived"])

    def test_invalid_or_missing(self):
        for bad in (dict(rpm=math.inf),dict(d=math.nan),dict(flutes=1.5),dict(d=True),
                    dict(stepdown=2,fl=1),dict(rpm=10000,rpm_max=6000),dict(ramp_deg=95)):
            result=assess(bad)
            self.assertTrue(result["errors"])
            json.dumps(result,allow_nan=False)
        self.assertTrue(assess({})["review"])

    def test_invalid_explicit_caps_and_optional_metric_feeds(self):
        for field in ("rpm_max","tool_rpm_max","feed_max","ramp_max","stickout","reach",
                      "engage_feed","departure_feed","step_feed","traverse_feed"):
            with self.subTest(field=field):
                self.assertFalse(assess({field:None})["errors"])
            for value in (0,-1,False,True,"1000",math.inf,math.nan):
                with self.subTest(field=field,value=value):
                    result=assess({field:value})
                    self.assertIn(field," ".join(result["errors"]))
                    self.assertIsNone(result["recommendation"])
                    self.assertFalse(result["production_release"])
                    json.dumps(result,allow_nan=False)
        self.assertTrue(assess(dict(ramp_max=90.1))["errors"])
        self.assertTrue(assess(dict(point_angle=181.))["errors"])
        self.assertFalse(assess(dict(ramp_max=90.,point_angle=180.))["errors"])

    def test_actual_rates_use_independent_caps(self):
        for field in ("feed","approach_feed","retract_feed","engage_feed","departure_feed",
                      "step_feed","traverse_feed"):
            with self.subTest(field=field):
                row={field:300., "feed_max":300.}
                self.assertFalse(assess(row)["errors"])
                row[field]=300.5
                self.assertIn(field+" 超过已给定的 feed_max"," ".join(assess(row)["errors"]))
        for cap,other in [("rpm_max","tool_rpm_max"),("tool_rpm_max","rpm_max")]:
            row={"rpm":6000.,cap:6000.,other:7000.}
            self.assertFalse(assess(row)["errors"])
            self.assertIn("rpm 超过已给定的 "+cap,assess(dict(row,rpm=6001.))["errors"])
        self.assertIn("ramp_deg 超过已给定的 ramp_max",assess(dict(ramp_deg=2,ramp_max=1.))["errors"])
        self.assertFalse(assess(dict(ramp_deg=1.,ramp_max=1.))["errors"])

    def test_raw_feeds_and_dormant_angles_are_not_commands(self):
        result=assess(dict(kind="flat",feed=20.,feed_max=30.,traverse_feed_raw=[0.,"3"],
                           engage_feed_raw=[75.,"4"],step_feed_raw=[100,"2"],ramp_max=1.,
                           closed_helix_setting=5.,open_ramp_setting=4.,closed_ramp_setting=3.))
        self.assertFalse(result["errors"])
        for key in ("traverse_feed","engage_feed","step_feed","ramp_max"):
            self.assertIn(key," ".join(result["review"]))
        for kind in ("flat","drill"):
            axial=assess(dict(kind=kind,ramp_deg=90.,helix_diameter=20.))
            self.assertNotIn("helix_pitch_mm",axial["derived"])

    def test_reach_and_flutes_are_not_the_feature_depth(self):
        row=dict(kind="flat",fl=4.,length=40.,stickout=20.,reach=12.,stepdown=4.,depth=25.)
        result=assess(row)
        self.assertFalse(result["errors"])
        self.assertTrue(any("有效长或伸出量" in msg for msg in result["review"]))
        for change in (dict(reach=41.),dict(fl=41.),dict(stickout=40.),dict(stepdown=5.),
                       dict(fl=None,stepdown=15.),dict(fl=None,reach=None,stepdown=21.),
                       dict(fl=None,reach=None,stickout=None,stepdown=41.)):
            with self.subTest(change=change):
                self.assertTrue(assess(dict(row,**change))["errors"])
        # A drill peck interval, holder clearance and neck geometry need separate evidence.
        self.assertFalse(assess(dict(row,kind="drill",stepdown=15.))["errors"])
        for change in (dict(reach=25.),dict(fl=24.)):
            result=assess(dict(row,**change))
            self.assertTrue(result["review"])
            self.assertFalse(result["errors"])

    def test_reference_above_cap_is_withheld_without_changing_command(self):
        request=product("08-00100-00020",subtype="SLOTTING",rpm=25000.,feed=20.)
        for key,cap in (("tool_rpm_max",30000.),("rpm_max",30000.),("feed_max",30.)):
            with self.subTest(key=key):
                row={**request,key:cap}
                result=assess(row)
                self.assertFalse(result["errors"])
                self.assertIsNone(result["recommendation"])
                self.assertIn("厂商参考条件超出 "+key," ".join(result["review"]))
                self.assertEqual(row,{**request,key:cap})
        ref=assess(dict(request,rpm_max=50000.,tool_rpm_max=50000.,feed_max=40.))
        self.assertEqual(ref["recommendation"]["rpm"],50000.)
        drill=product("8712500",coolant="INTERNAL_WATER_SOLUBLE",hardness_hb=200.,hardness_hrc=30.)
        result=assess(drill)
        self.assertFalse(result["errors"])
        self.assertIsNone(result["recommendation"])
        self.assertIn("HB 与 HRC"," ".join(result["review"]))

    def test_taper_is_not_tapping(self):
        base=dict(pitch=1.,thread_starts=2,feed=1000.,rpm=1000.)
        for sub in ("G84","TAPPING","RIGID_TAPPING","TAP","攻丝"):
            result=assess(dict(base,subtype=sub))
            self.assertEqual(result["derived"]["tap_feed_mm_min"],2000.)
            self.assertTrue(result["errors"])
        for sub in ("TAPER","TAPERED_HOLE","THREAD_MILLING"):
            result=assess(dict(base,subtype=sub))
            self.assertNotIn("tap_feed_mm_min",result["derived"])
            self.assertFalse(result["errors"])


if __name__=="__main__":
    unittest.main()
