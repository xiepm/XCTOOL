"""Auxiliary geometry changes must invalidate stale outputs, independent of path length."""
import copy,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import WorkbenchGeometry as g
import WorkbenchMaterial as material

class GeometryTests(unittest.TestCase):
    def test_null_optional_attributes_are_ignored_but_existing_unreadable_is_not(self):
        obj=S(GetUserAttributes=lambda:[None])
        self.assertIsNone(g._attribute(obj,g.ROLE))
        obj.GetUserAttributes=lambda:[S(Title=g.ROLE)]
        obj.GetStringUserAttribute=Mock(side_effect=RuntimeError('bad marker'))
        with self.assertRaisesRegex(RuntimeError,'bad marker'):g._attribute(obj,g.ROLE)
    def test_boundary_endpoints_are_recorded_not_just_entity_tag(self):
        Line=type('Line',(),{})
        line=Line();line.Tag=8;line.StartPoint=S(X=0,Y=0,Z=25);line.EndPoint=S(X=10,Y=0,Z=25)
        before=g._curve(line,None)
        line.EndPoint.X=9
        self.assertNotEqual(before,g._curve(line,None))
    def test_unknown_curve_and_nonfinite_position_cannot_be_silently_accepted(self):
        with self.assertRaisesRegex(ValueError,'尚不支持'):g._curve(S(),None)
        with self.assertRaises(ValueError):g._finite([0,float('nan'),1])
    def test_all_auxiliary_changes_invalidate_material_even_with_identical_paths(self):
        snap=dict(operations=[dict(valid=True,status='0',length=10)],
                  auxiliary_geometry=dict(schema='xcwb.auxiliary_geometry/1.0',
                      caps=[dict(tag=1,operation='rough',z=25)],
                      operations=[dict(cap_part_sets=[1],boundaries=[dict(end=[80,10,25])])]))
        variants=[]
        changed=copy.deepcopy(snap);changed['auxiliary_geometry']['caps'][0]['z']=24;variants.append(changed)
        changed=copy.deepcopy(snap);changed['auxiliary_geometry']['caps'][0]['operation']='foreign';variants.append(changed)
        changed=copy.deepcopy(snap);changed['auxiliary_geometry']['caps']=[];variants.append(changed)
        changed=copy.deepcopy(snap);changed['auxiliary_geometry']['operations'][0]['cap_part_sets']=[];variants.append(changed)
        changed=copy.deepcopy(snap);changed['auxiliary_geometry']['operations'][0]['boundaries'][0]['end'][0]=79;variants.append(changed)
        changed=copy.deepcopy(snap);changed.pop('auxiliary_geometry');variants.append(changed)
        for changed in variants:
            with self.subTest(changed=changed),tempfile.TemporaryDirectory() as td:
                result=material.package_evidence(dict(provider='XCTOOL',snapshot=snap),'XCTOOL',changed,None,td)
                self.assertEqual(result['status'],'STALE')
                self.assertFalse(list(Path(td).iterdir()))
    def test_arc_orientation_changes_the_snapshot_even_with_same_center_radius_angles(self):
        Arc=type('Arc',(),{})
        a=Arc();a.Tag=9;a.CenterPoint=S(X=80,Y=60,Z=25);a.Radius=8;a.StartAngle=0;a.EndAngle=1.57
        matrix=[1.,0.,0.,0.,1.,0.,0.,0.,1.]
        uf=S(Curve=S(AskArcData=lambda tag:S(MatrixTag=4)),Csys=S(AskMatrixValues=lambda tag:list(matrix)))
        before=g._curve(a,uf)
        matrix[:]=[0.,1.,0.,-1.,0.,0.,0.,0.,1.]
        self.assertNotEqual(before,g._curve(a,uf))
    def test_post_status_normalization_preserves_auxiliary_geometry(self):
        snap=dict(operations=[dict(valid=True,status='0',length=10)],auxiliary_geometry=dict(caps=[dict(tag=1,z=25)]))
        other=copy.deepcopy(snap);other['operations'][0]['status']='1'
        self.assertEqual(material.association_snapshot(snap),material.association_snapshot(other))
        other['auxiliary_geometry']['caps'][0]['z']=24
        self.assertNotEqual(material.association_snapshot(snap),material.association_snapshot(other))
if __name__=='__main__':unittest.main()
