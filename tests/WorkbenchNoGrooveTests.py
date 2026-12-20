"""Regressions for the original no-relief inputs, their mixed V9 job and the strict gate."""
import math
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import WorkbenchThreadPlain as plain
import WorkbenchThreadForm as form
import WorkbenchThreadRaw as raw
import WorkbenchPlanarCheck as pc
import WorkbenchCsvReam as ream

class NoGrooveTests(unittest.TestCase):
    def test_scope_preserves_old_trial_and_binds_internal_cutter(self):
        with tempfile.TemporaryDirectory() as tmp:
            job=Path(tmp)
            f=job/'review/thread_study/form'
            f.mkdir(parents=True)
            self.assertEqual(plain.cam(f).name,'XC_WHOLE_RELIEF.prt')
            self.assertEqual(raw.definition(f),raw.definition())
            (f.parent/'plain.opt-in').write_text('hash')
            self.assertEqual(plain.cam(f).name,'XC_WHOLE_PLAIN.prt')
            self.assertEqual(plain.design(f).name,'PLAIN_DESIGN.prt')
            for external in (True,False):
                helix={'external':external}
                (job/'stages.json').write_text(json.dumps({'operations':['thread'],
                    'cleanup':{'motion':{'operations':{'thread':{'helix':helix}}}}}))
                tool=plain.cutter(f)
                self.assertEqual(tool.tip[0]*2,6 if external else 4)
                self.assertEqual(raw.definition(f)['tool'],tool.identity[1])
                self.assertGreater(tool.reach,15.)
                self.assertLess(tool.points[1][0]+.65,tool.tip[0])
                with self.assertRaises(ValueError):tool.setup(25.,6.8,False)
    def test_no_annular_motion(self):
        with patch('WorkbenchThreadRelief.reference_offsets',return_value=lambda z,k:k*.125):
            for external in (True,False):
                zone=dict(external=external,center=[0,0,20],depth_mm=12 if external else 15,
                    passes=[dict(limit_mm=3.3235 if external else 4.)],
                    lower_radius_mm=3.3235 if external else 3.4,upper_radius_mm=3.95 if external else 4.)
                paths=list(plain.plain_passes(zone,None))
                self.assertEqual(len(paths),3)
                for path in paths:
                    end=path[-1] if external else path[0]
                    self.assertGreater(end[2],20-zone['depth_mm'])
                    self.assertTrue(all((b[2]-a[2])*(-1 if external else 1)>0 for a,b in zip(path,path[1:])))
                    self.assertAlmostEqual(end[1],6.953 if external else 1.397,places=3)
                    self.assertAlmostEqual(abs((path[5][2]-path[4][2])*math.tau/(path[5][0]-path[4][0])),1.25)
    def test_reopened_plate_count_has_separate_guard(self):
        normal=dict(n=66640)
        self.assertEqual(pc._mesh_count(normal,'PlanarMilling'),66640)
        self.assertEqual(pc._mesh_count(normal,'SurfaceContour'),66652)
        mixed=dict(normal,inherited_plate_facets=12,chamfer=True,angle_rad=.022768)
        self.assertEqual(pc._mesh_count(mixed,'PlanarMilling'),66652)
        for change in [dict(chamfer=False),dict(n=66643),dict(inherited_plate_facets=11)]:
            with self.assertRaises(ValueError):pc._mesh_count(dict(mixed,**change),'PlanarMilling')
    def test_another_sample_cannot_enable_finishing_by_name(self):
        with patch('WorkbenchWhole.fingerprint',return_value='unverified'):
            self.assertFalse(ream.sample_finish(Path('SLOTS.prt'),{}))
        self.assertFalse(ream.sample_finish(Path('other.prt'),{}))
        self.assertFalse(ream.mixed_row({'kind':'through_bore'}))

    def test_last_pitch_is_counted_and_neighboring_samples_remain_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)
            # End band starts at 15 and excludes 16.25. Include numerical uncertainty.
            (f/'deviation.csv').write_text(
                'a,z,r,sweep,loss\n0,14,4,4,0\n0,15,4,3.90,-.10\n0,16.25,4,4.0598,.0598\n')
            h={'depth_mm':15.,'center':[0,0,30.]}
            text=plain.report(f,h)
            self.assertIn('未通过原件整件验收',text)
            for band in ['末一螺距','其余牙段']:
                line,=[q for q in (f/'plain.txt').read_text('utf8').splitlines() if q.startswith(band)]
                self.assertIn('超限 1 点',line)
            (f/'deviation.csv').write_text('a,z,r,sweep,loss\n0,15,4,4,0\n0,17,4,4,0\n')
            with self.assertRaisesRegex(ValueError,'missing cross sections'):
                plain.report(f,h)

    def test_original_and_relief_replays_are_separate(self):
        for outer in (True,False):
            primary=raw.settings(outer,True,True)
            second=raw.settings(outer,False,True)
            self.assertNotEqual(primary,second)
            self.assertEqual(primary,raw.settings(outer,True))
            self.assertNotEqual(second,raw.settings(outer,False))
        self.assertAlmostEqual(raw.settings(True,False)['chordal_tolerance_mm'],.00082)
        self.assertAlmostEqual(raw.settings(True,False,True)['chordal_tolerance_mm'],.00074)
        self.assertEqual(raw.settings(False,False)['needle_count'],8000)
        self.assertEqual(raw.settings(False,False,True)['needle_count'],7600)
