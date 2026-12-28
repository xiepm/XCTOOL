"""Standalone metric CLSF helix and unsafe downward-motion witnesses."""
import unittest
import math
import json
from pathlib import Path
import sys
sys.path[:0] = [str(Path(__file__).resolve().parents[1]/k) for k in ("src", "runtime/xc", "runtime/p08")]
from WorkbenchRampTrace import measure

# Synthetic hand-checked quarter arc after two complete turns.
TEXT = """TOOL PATH/H1,TOOL,T
TLDATA/MILL,6,0,75,0,0
MSYS/0,0,0,1,0,0,0,1,0
RAPID
GOTO/10,20,35,0,0,1
RAPID
GOTO/10,20,24.3
FEDRAT/MMPM,100
GOTO/12.9,20,24.3
CIRCLE/10,20,23.175,0,0,-1,2.9,TIMES,3
GOTO/10,22.9,23.175
END-OF-PATH
"""
PARAMS=dict(name='H1',axial_mode='AxialDistance',hole_diameter=12.,d=6.,wall_stock=.1,stepdown=.5,
            helix_diameter=5.8,ramp_deg=math.degrees(math.atan2(.5,math.pi*5.8)),feed=100.)
META=dict(units='mm',center=[10.,20.],part_top=24.,start_z=24.3,end_z=23.175)


def test_must_bind_input_digest_status_and_order(tmp_path):
    import hashlib
    import pytest
    import WorkbenchBoreCheck as check
    data = dict(allowed=True, production_release=False, simulation_only=True, errors=[],
                items=[dict(record=dict(name='A')),dict(record=dict(name='B'))])
    def read(meta, names, change=False):
        path = tmp_path/'prepath.json'
        path.write_bytes(json.dumps(meta).encode())
        info = dict(prepath_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        if change:
            path.write_bytes(path.read_bytes()+b' ')
        return check._bound_records(tmp_path, info, names)
    names = ['A','B']
    assert [r['name'] for r in read(data,names)] == names
    for key,val in [('allowed',False),('production_release',True),('simulation_only',False),('errors',['x'])]:
        with pytest.raises(ValueError):
            read(dict(data,**{key:val}),names)
    with pytest.raises(ValueError):
        read(data,list(reversed(names)))
    with pytest.raises(ValueError):
        read(data,names,True)


def test_bind_helix_to_tool_and_native_values():
    import pytest
    import WorkbenchBoreCheck as check
    record = dict(PARAMS, tool_id='UID', tool='D6', rpm=1000., builder='CylinderMillingBuilder')
    event = dict(name='H1',tool='UID',builder='CylinderMillingBuilder',depth_control='AxialDistance',
                 levels_mm=[23.175],actual=dict(spindle_rpm=1000.,cut_feed=100.,side_stock=.1,
                 top_offset=.3,depth_per_cut=.5))
    args = (TEXT.splitlines(),event,dict(center=[10.,20.,24.],diameter=12.),
            dict(name='D6',parameters=dict(TlDiameterBuilder=6.)),
            dict(units='mm',bounds=[0.,0.,0.,30.,30.,24.]))
    assert check._ramp(*args,record)['configuration_match']
    for key,val in [('tool_id','other'),('name','H2'),('ramp_max',1.),('feed',101.),('stepdown',1.)]:
        with pytest.raises(ValueError):
            check._ramp(*args,dict(record,**{key:val}))


class TestMeasure(unittest.TestCase):
    def inspect(self,cls=TEXT,record=None,**kwargs):
        out=measure(cls,PARAMS if record is None else record,**dict(META,**kwargs))
        self.assertIs(out['production_release'],False)
        json.dumps(out,allow_nan=False)
        return out

    def test_nominal(self):
        r=self.inspect()
        self.assertTrue(r['configuration_match'],r)
        self.assertTrue(r['review'])
        h,=r['measured']
        self.assertAlmostEqual(h['angle_deg'],PARAMS['ramp_deg'])
        self.assertAlmostEqual(h['pitch_mm'],.5)
        self.assertAlmostEqual(h['helix_diameter'],5.8)
        self.assertAlmostEqual(h['turns'],2.25)
        self.assertEqual(h['direction'],'CCW')
        self.assertEqual(h['times'],3.)
        self.assertEqual(r['descents'][0]['mode'],'rapid')
        self.assertIs(r['descents'][0]['above_part_top'],True)

    def test_positive_z_is_cw(self):
        r=self.inspect(TEXT.replace('-1,2.9','1,2.9').replace('22.9','17.1'))
        self.assertTrue(r['configuration_match'],r)
        self.assertEqual(r['measured'][0]['direction'],'CW')

    def test_last_full_turn(self):
        s=TEXT.replace('10,22.9,23.175','12.9,20,23.175').replace('23.175','22.8')
        r=self.inspect(s,end_z=22.8)
        self.assertTrue(r['configuration_match'],r)
        self.assertAlmostEqual(r['measured'][0]['turns'],3.)

    def test_steep(self):
        r=self.inspect(TEXT.replace('TIMES,3','TIMES,2'))
        self.assertFalse(r['configuration_match'])
        self.assertIn('过陡',str(r['errors']))
        self.assertAlmostEqual(r['measured'][0]['pitch_mm'],.9)

    def test_bad_last_angle_even_if_times_retained(self):
        r=self.inspect(TEXT.replace('10,22.9','10,17.1'))
        self.assertIn('下降量不足',str(r['errors']))

    def test_tool_limit_only_when_given(self):
        self.assertTrue(self.inspect()['configuration_match'])
        r=self.inspect(record=dict(PARAMS,ramp_max=1.4))
        self.assertIn('实刀限值',str(r['errors']))
        self.assertFalse(r['configuration_match'])
        self.assertTrue(self.inspect(record=dict(PARAMS,ramp_max=1.8))['configuration_match'])

    def test_axial(self):
        r=self.inspect(TEXT.replace('FEDRAT/MMPM,100','FEDRAT/MMPM,100\nGOTO/10,20,23.6'))
        self.assertIn('纯轴向',str(r['errors']))
        self.assertEqual(r['descents'][1]['kind'],'axial')
        self.assertEqual(r['descents'][1]['angle_deg'],90.)

    def test_linear_descent(self):
        r=self.inspect(TEXT.replace('FEDRAT/MMPM,100','FEDRAT/MMPM,100\nGOTO/10.25,20,23.6'))
        self.assertIn('进入段坡角',str(r['errors']))
        self.assertGreater(r['descents'][1]['angle_deg'],60.)

    def test_no_helix(self):
        s=TEXT.replace('CIRCLE/10,20,23.175,0,0,-1,2.9,TIMES,3\n','')
        self.assertIn('未找到下降螺旋',str(self.inspect(s)['incomplete']))

    def test_feed_and_rapid(self):
        for s in [TEXT.replace('MMPM,100','MMPM,200'),TEXT.replace('RAPID\nGOTO/10,20,24','GOTO/10,20,24'),
                  TEXT.replace('10,20,24.3','10,20,23.8'),TEXT.replace('MMPM,100','MMPR,100')]:
            self.assertFalse(self.inspect(s)['configuration_match'])

    def test_binding(self):
        for key,value in [('name','H2'),('d',5.),('wall_stock',0.),('stepdown',.4),
                          ('axial_mode','AxialStepover'),('helix_diameter',6.),('ramp_deg',1.)]:
            self.assertFalse(self.inspect(record=dict(PARAMS,**{key:value}))['configuration_match'],key)
        for key,val in [('end_z',23.),('center',(10.,20.7)),('units',None),('part_top',None),('start_z',24.)]:
            self.assertFalse(self.inspect(**{key:val})['configuration_match'],key)

    def test_absent(self):
        for k in PARAMS:
            a=PARAMS.copy();a.pop(k)
            self.assertFalse(self.inspect(record=a)['configuration_match'],k)
        for s in ['',TEXT+TEXT,TEXT.replace('TIMES,3','TIMES,1.2'),TEXT.replace('END-OF-PATH',''),
                  TEXT.replace('0,0,-1,2.9','0,1,0,2.9'),TEXT.replace('22.9','22.8')]:
            self.assertFalse(self.inspect(s)['configuration_match'])

    def test_translation(self):
        s=TEXT.replace('MSYS/0,0,0','MSYS/10,20,0')
        self.assertTrue(self.inspect(s,center=[20,40])['configuration_match'])
        self.assertFalse(self.inspect(s)['configuration_match'])
