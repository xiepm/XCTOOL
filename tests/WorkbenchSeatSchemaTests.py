"""Validate the standalone shoulder evidence contracts using synthetic geometry."""
import json
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "runtime" / "xc")]
try:
    from WorkbenchIndexed import seat_plan
    from WorkbenchP4Motion import seat_motion
finally:
    del sys.path[:2]


def contract(name):
    def load(suffix):
        path = ROOT / "schemas" / f"xc_seat_{name}.{suffix}.json"
        return json.loads(path.read_text(encoding="utf-8"))

    schema = load("schema")
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema), load("example")


def synthetic_pair(inner, outer, levels):
    """Four mm flat cutter, concentric bores and quarter-circle closing moves."""
    base = dict(axis=[0, 0, 1], center=[0, 0, 0])
    pilot = dict(base, diameter=inner, depth=8)
    seat = dict(base, diameter=outer, depth=-levels[-1])
    cutter = dict(sourcekind="flat", dimensions_mm=dict(D=4, L=50, FL=12, R=0))
    plan = seat_plan(pilot, seat, 1., cutter, 1.5, .01)
    route = dict(pilot=pilot, shoulder=seat, tip_mm=1., seat_plan=plan)
    lines = ["MSYS/0,0,0,1,0,0,0,1,0", "TLDATA/MILL,4,0,50,0,0",
             "$$ centerline data", "GOTO/0,0,5,0,0,1"]

    def arc(cx, radius, x, y, z, repeat=""):
        lines.append(f"CIRCLE/{cx},0,{z},0,0,-1,{radius},0,0,4,0{repeat}")
        lines.append(f"GOTO/{x},{y},{z}")

    radius = (outer - 4) / 2
    for z in levels:
        if plan["pattern"] == "Spiral":
            lines.append(f"GOTO/0,0,{z}")
            arc(radius / 2, radius / 2, radius, 0, z)
        else:
            # A single 1 degree helix at radius 1.5 followed by any expansion.
            lines.append("GOTO/0,0,0")
            arc(.75, .75, 1.5, 0, 0)
            arc(0, 1.5, 1.5, 0, z, ",TIMES,1")
            if radius > 1.5:
                arc((radius + 1.5) / 2, (radius - 1.5) / 2, radius, 0, z)
        for x, y in ((0, radius), (-radius, 0), (0, -radius), (radius, 0)):
            arc(0, radius, x, y, z)
        arc(radius / 2, radius / 2, 0, 0, z)
    lines.append("GOTO/0,0,5")
    return plan, seat_motion(lines, route)


class WorkbenchSeatSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan, cls.plan_example = contract("plan")
        cls.motion, cls.motion_example = contract("motion")

    def check_pair(self, plan, motion):
        self.plan.validate(plan)
        self.motion.validate(motion)
        for field in ("pattern", "radial_gap_mm"):
            self.assertEqual(plan[field], motion[field])
        self.assertEqual(motion["closed_orbits"], motion["layers"])
        expected = 0 if plan["pattern"] == "Spiral" else motion["layers"]
        for field in ("pitch_mm", "angles_deg"):
            self.assertEqual(len(motion[field]), expected)

    def test_examples_match_two_layer_spiral(self):
        self.check_pair(self.plan_example, self.motion_example)
        self.assertEqual(synthetic_pair(6, 10, [-1.5, -3.0]),
                         (self.plan_example, self.motion_example))

    def test_both_helical_patterns_with_cutter_wider_than_pilot(self):
        for outer, pattern, covered in ((7, "Helical", True), (14, "HelicalAndSpiral", False)):
            with self.subTest(pattern=pattern):
                plan, motion = synthetic_pair(3, outer, [-.1645])
                self.check_pair(plan, motion)
                self.assertEqual(plan["pattern"], pattern)
                self.assertEqual(motion["annulus_by_orbit"], covered)
                self.assertFalse(self.motion.is_valid(dict(motion, pitch_mm=[])))
                self.assertFalse(self.motion.is_valid(dict(motion, angles_deg=[2.])))

    def test_incomplete_or_contradictory_evidence(self):
        for validator, obj in ((self.plan, self.plan_example), (self.motion, self.motion_example)):
            for key in obj:
                with self.subTest(missing=key):
                    self.assertFalse(validator.is_valid({k: v for k, v in obj.items() if k != key}))
            self.assertFalse(validator.is_valid(dict(obj, radial_gap_mm=0)))
            self.assertFalse(validator.is_valid(dict(obj, production_release=True)))
        for update in (dict(tool_diameter_mm=0), dict(layer_limit_mm=-1), dict(pattern="Other")):
            self.assertFalse(self.plan.is_valid(dict(self.plan_example, **update)))
        for update in (dict(pitch_mm=[.1]), dict(angles_deg=[1.]), dict(annulus_by_orbit=False),
                       dict(layers=0), dict(closed_orbits=0), dict(requires_ipw=False)):
            self.assertFalse(self.motion.is_valid(dict(self.motion_example, **update)))


if __name__ == "__main__":
    unittest.main()
