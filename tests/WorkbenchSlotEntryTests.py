"""Use a geometric slot start, never the order of topology tags."""
from types import SimpleNamespace as NS
from itertools import permutations
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
try:import WorkbenchCsvFrame as frame
finally:sys.path.pop(0)


class SlotEntry(unittest.TestCase):
    def setUp(self):
        self.f={15:dict(uf_type=22,bounds=[0.,0.,-2.,18.,0.,3.],normal=[0.,1.,0.]),
                22:dict(uf_type=22,bounds=[0.,10.,-2.,18.,10.,3.],normal=[0.,-1.,0.]),
                32:dict(uf_type=16,radius=5.),39:dict(uf_type=16,radius=5.)}
        self.item=dict(face_tags=list(self.f),dimensions=dict(side_face_tags=list(self.f),
                       length_mm=28.,width_mm=10.,depth_mm=5.))

    def test_topology_reordering(self):
        for ids in permutations(self.f):
            self.item['dimensions']['side_face_tags']=list(ids)
            self.assertEqual(frame.slot_wall_start(self.f,self.item),[9.,0.,-2.])

    def test_blind_floor_must_belong_to_the_two_walls(self):
        item=dict(self.item,kind='capsule_slot',face_tags=[51,*self.f],
                  dimensions=dict(self.item['dimensions'],seed_face_tags=[51]))
        floor=dict(uf_type=22,bounds=[-5,0,-2,23,10,-2],normal=[0.,0.,1.])
        info={51:floor,**self.f}
        self.assertEqual(frame.slot_wall_start(info,item),[9.,0.,-2.])
        for change in [dict(normal=[0,0,-1]),dict(bounds=[-5,0,-1,23,10,-1]),
                       dict(bounds=[-5,0,-2,23,10,-1]),dict(uf_type=16)]:
            self.assertRaises(ValueError,frame.slot_wall_start,{51:{**floor,**change},**self.f},item)
        self.assertRaises(ValueError,frame.slot_wall_start,info,dict(item,face_tags=list(self.f)))

    def test_exact_positioning_still_required_after_reopen(self):
        p=NS(Coordinates=NS(X=9.,Y=0.,Z=-2.))
        b=NS(UseExactPositioning=False,NonCuttingBuilder=NS(GetRegionStartPoints=lambda:[p]))
        ev=dict(exact_slot=True,start_point=[9.,0.,-2.])
        self.assertRaises(ValueError,frame.verify_entry,b,ev)
        b.UseExactPositioning=True
        frame.verify_entry(b,ev)

    def test_y_axis(self):
        for k in (15,22):
            r=self.f[k]
            for i in (0,3):r['bounds'][i:i+2]=r['bounds'][i:i+2][::-1]
            r['normal'][:2]=r['normal'][:2][::-1]
        self.assertEqual(frame.slot_wall_start(self.f,self.item),[0.,9.,-2.])

    def test_bad_geometry(self):
        for k,v in [(32,dict(radius=4)),(22,dict(normal=[0.,1.,0.])),
                    (15,dict(bounds=[0,0,-2,18,0,4])),(39,dict(uf_type=22))]:
            self.assertRaises(ValueError,frame.slot_wall_start,{**self.f,k:{**self.f[k],**v}},self.item)

    def test_flipped_entry_or_missing_point_rejected(self):
        p=NS(Coordinates=NS(X=9.,Y=0.,Z=-2.))
        pts=[p]
        b=NS(NonCuttingBuilder=NS(GetRegionStartPoints=lambda:pts))
        ev=dict(start_point=[9.,0.,-2.],name='CV_01_01')
        frame.verify_entry(b,ev)
        p.Coordinates.Y=10.
        self.assertRaises(ValueError,frame.verify_entry,b,ev)
        pts.clear()
        self.assertRaises(ValueError,frame.verify_entry,b,ev)
        frame.verify_entry(b,{})
