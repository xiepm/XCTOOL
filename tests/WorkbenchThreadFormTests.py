"""Synthetic profiles only. No vendor drawing is distributed."""
import sys,math,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from WorkbenchThreadForm import read_form

def outline():
    a=1/math.sqrt(3)
    points=[(0,0),(1,0),(2,a),(1,2*a),(1,13),(2,14),(2,40),(0,40)]
    return list(zip(points,points[1:]))

def dxf(segments):
    text='0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n'
    for (r,z),(r1,z1) in segments:
        text+=f'0\nLINE\n10\n{r}\n20\n{z}\n11\n{r1}\n21\n{z1}\n'
    return text+'0\nENDSEC\n0\nEOF\n'

class TestForm(unittest.TestCase):
    def load(self,text):
        with tempfile.TemporaryDirectory() as folder:
            file=Path(folder)/'form.dxf'
            file.write_text(text,'ascii')
            return read_form(file)

    def test_standalone_catalog_form(self):
        from WorkbenchThreadTrial import FORM_SHA256
        profile=read_form(None)
        self.assertEqual(profile.source_sha256,FORM_SHA256)
        self.assertEqual(profile.tip,(3.,.692820323))
        self.assertEqual(len(list(profile.sections())),6)
        self.assertAlmostEqual(profile.setup(15,6.8,False),profile.tip[1])
        self.assertAlmostEqual(profile.setup(12,0,True),profile.tip[1])
        with self.assertRaises(ValueError):profile.setup(15,6.,False)
        with self.assertRaises(FileNotFoundError):read_form(Path('invalid_vendor.dxf'))

    def test_protects_segment_interior_without_blanket_offset(self):
        from WorkbenchThreadForm import external_clearance
        angle=.01
        center=6.33
        guard=[(center*math.cos(angle)-2.998,0.,4.)]
        shifts=external_clearance(guard,center,-angle,4.002,angle*2,-.004,20)
        self.assertGreater(shifts[0],.002)
        self.assertEqual(shifts[0],shifts[1])
        self.assertEqual(shifts[-1],0.)
        self.assertLess(shifts[2],shifts[1])
        with self.assertRaises(ValueError):
            external_clearance([(3.4,0,4.)],center,-angle,4.002,angle*2,-.004,20)
        self.assertEqual(external_clearance([(3.,0,1.)],center,-angle,4.002,angle*2,-.004,3),[0.]*4)

    def test_reopen_requires_all_native_checks(self):
        from WorkbenchThreadTrial import clean_check
        native=dict(completed=True,native_status='Checked',gouges=0,holder_collisions=0,
                    diagnostics=dict(execution_observed=True,codes=[]),check_scope=dict(holder_requested=True))
        self.assertTrue(clean_check(native))
        for change in [dict(gouges=1),dict(holder_collisions=1),dict(completed=False),
                       dict(diagnostics=dict(execution_observed=False,codes=[])),
                       dict(check_scope=dict(holder_requested=False)),dict(native_status=None)]:
            self.assertFalse(clean_check(dict(native,**change)))

    def test_unordered_reversed(self):
        form=self.load(dxf([(b,a) for a,b in reversed(outline())]))
        self.assertAlmostEqual(form.setup(10,4.5,False),1/math.sqrt(3))
        self.assertAlmostEqual(form.setup(12,0,True),1/math.sqrt(3))
        self.assertEqual([round(a)for l,a,r,s in form.sections()],[0,30,150,90,45,90])
        self.assertAlmostEqual(sum(l*math.sin(math.radians(a)) for l,a,r,s in form.sections()),40)

    def test_reject(self):
        src=dxf(outline())
        for text in (src.replace('70\n4','70\n1'),src.replace('LINE','ARC',1),src.replace('20\n0','30\n1\n20\n0',1),
                     src.replace('11\n2','11\nnan',1),src.replace('11\n2','11\n3',1),
                     dxf(outline()[1:]),dxf(outline()+[outline()[0]]),src[:-5]):
            with self.assertRaises(ValueError):self.load(text)
        form=self.load(src)
        for args in [(15,5,False),(1,4,False),(1,0,False),(1,5,True),(math.nan,9,False)]:
            with self.assertRaises(ValueError):form.setup(*args)

    def test_segment_interior_and_rapid(self):
        from WorkbenchThreadForm import swept_at
        form=self.load(dxf(outline()))
        path=[(-4,0,0,0),(4,0,0,1),(4,8,0,0)]
        self.assertEqual(swept_at(form,path,(0,1.99,form.tip[1])),(True,False))
        self.assertEqual(swept_at(form,path,(0,1.99,0)),(False,False))
        self.assertEqual(swept_at(form,path,(4,4,form.tip[1])),(False,True))
        self.assertEqual(swept_at(form,path,(0,0,2)),(False,False))
        self.assertEqual(swept_at(form,[(0,0,-4,0),(0,0,4,1)],(0,1.99,0)),(True,False))
        with self.assertRaises(ValueError):swept_at(form,path,[0,0,math.inf])

    def test_motion_contract(self):
        from WorkbenchThreadForm import linear_motion
        text=('TOOL PATH/VERIFY_882132,TOOL,TEST_882132\nMSYS/0,0,0,1,0,0,0,1,0\n'
              'RAPID\nGOTO/0,0,10\nFEDRAT/MMPM,150\nGOTO/0,0,1,0,0,1\nEND-OF-PATH\n')
        self.assertEqual(linear_motion(text),[(0,0,10,False),(0,0,1,True)])
        for bad in [text.replace('1,0,0,1','1,1,0,0'),text.replace('150','0'),text.replace('MSYS/0','MSYS/1'),
                    text+'RAPID\n',text.replace('RAPID','CIRCLE/0,0,0,1')]:
            with self.assertRaises(ValueError):linear_motion(bad)

    def test_control_grid_and_sign(self):
        from WorkbenchThreadForm import control_grid,point_state
        h=dict(depth_mm=12.,center=[300.,45.,32.],hand='right',
               nominal_helix_verified=True,passes=[dict(pitch_mm=1.25)]*5)
        angles,zs=control_grid(h)
        self.assertEqual((len(angles),len(zs)),(24,320))
        self.assertTrue(all(20.<z<32. for z in zs))
        with self.assertRaises(ValueError):control_grid(dict(h,hand='left'))
        for outer,solid,empty in [(True,4.,3.),(False,3.,4.)]:
            self.assertEqual(point_state(1,empty,3.5,outer),'missing')
            self.assertEqual(point_state(2,solid,3.5,outer),'residual')
            self.assertEqual(point_state(1,solid,3.5,outer),'match')
            self.assertEqual(point_state(3,empty,3.5,outer),'boundary')
        with self.assertRaises(ValueError):point_state(0,3.5,3.5,True)
