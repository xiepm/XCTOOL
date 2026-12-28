"""Offline UF 8100 checks. NX object identity and face ordering are session-local."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).parents[1]/'src'))
import WorkbenchRoleRead as roles


def sample(builder='CylinderMillingBuilder', center=False, offset=0, reverse=False):
    typ = 'NXHOLECENTER' if center else 'NXHOLE'
    part = NS(Tag=101 + offset, PartUnits='mm')
    body = NS(Tag=102 + offset, IsOccurrence=False, IsSolidBody=True, OwningPart=part)
    names = ['FACES_CYLINDER_1', 'FACES_BOTTOM', 'FACES_CYLINDER_2', 'FACES_CYLINDER_2', '']
    faces = [NS(Tag=i + 1 + offset, area=name, GetBody=lambda: body) for i, name in enumerate(names)]
    data = {
        face.Tag: (16 if 'CYLINDER' in face.area else 22, [0, 0, 0], [0, 0, -1],
                   [i, 0, 0, i + 4, 8, 2], 2., 0., -1)
        for i, face in enumerate(faces)
    }
    body.GetFaces = lambda: list(reversed(faces)) if reverse else list(faces)
    part.Bodies = [body]
    cam = NS(GetFaces=lambda: [f for f in body.GetFaces() if f.area])
    hole_list = [] if center else [NS(GetMachiningFeature=lambda: cam)]
    feature = NS(GetMachiningArea=lambda face: face.area)
    sets = [NS(GetFeature=lambda: feature)]
    g = NS(GeometryList=NS(GetContents=lambda: sets), UseModelDepth=False,
           GetMachiningArea=lambda: 'FACES_CYLINDER_1')
    b = type(builder, (), {})()
    b.GetFeatureGeometry = lambda: g
    b.Geometry = NS(HoleBossGeom=NS(HoleList=NS(GetContents=lambda: hole_list)))
    op = NS(OwningPart=part, Tag=103 + offset, GetInProcessFeatureType=lambda: typ)
    attr = NS(Name='Geometry Roles', Type=20)
    param = NS(AskParamAttributes=lambda i: attr if i == 8100 else None,
               AskStrValue=lambda tag, i: typ if i == 8101 and tag == op.Tag else None)
    uf = NS(Param=param, Modeling=NS(AskFaceData=data.__getitem__))
    nx = NS(UF=NS(UFSession=NS(GetUFSession=lambda: uf)), BasePart=NS(Units=NS(Millimeters='mm')))
    return NS(**locals())


def read(c):
    return roles.read(c.op, c.b, c.nx)


class RoleTests(unittest.TestCase):
    def test_selected_and_related_are_separate(self):
        c = sample()
        q = read(c)
        self.assertEqual(q['status'], 'partial')
        self.assertEqual(q['fields'], dict(area='FACES_CYLINDER_1', model_depth=False))
        self.assertNotIn('value', q)
        self.assertNotIn('entries', q)
        self.assertIn('待核', q['message'])
        self.assertEqual(q['roles']['selected_count'], 1)
        self.assertEqual([x['area'] for x in q['roles']['faces']],
                         ['FACES_BOTTOM', 'FACES_CYLINDER_1', 'FACES_CYLINDER_2', 'FACES_CYLINDER_2'])
        self.assertEqual(q['roles']['faces'][1]['radius_mm'], 2.)
        self.assertNotIn('radius_mm', q['roles']['faces'][0])
        self.assertIn('CAMFeature.GetFaces', q['roles']['source'])
        self.assertEqual(read(sample(offset=110, reverse=True)), q)
        self.assertEqual(json.loads(json.dumps(q, allow_nan=False)), q)

    def test_work_solid_scan_for_center_only(self):
        c = sample('HoleDrillingBuilder', center=True)
        evidence = read(c)
        self.assertEqual(evidence['status'], 'partial')
        self.assertIn('Body.GetFaces', evidence['roles']['source'])
        self.assertEqual(len(evidence['roles']['faces']), 4)
        self.assertEqual(evidence, read(sample('HoleDrillingBuilder', True, 5, True)))
        c.hole_list.append(object())
        self.assertEqual(read(c)['status'], 'unresolved')

    def test_binding_not_interchangeable_across_holes(self):
        c = sample('HoleDrillingBuilder')
        q = read(c)
        self.assertEqual(q['status'], 'partial')
        c.faces[0].area, c.faces[2].area = c.faces[2].area, c.faces[0].area
        reread = read(c)
        self.assertEqual(reread['fields'], q['fields'])
        self.assertNotEqual(reread['roles'], q['roles'])

    def test_missing_or_inconsistent_never_inferred(self):
        for mutate in [
            lambda c: setattr(c.attr, 'Type', 10),
            lambda c: setattr(c.attr, 'Name', 'Other geometry'),
            lambda c: setattr(c.param, 'AskStrValue', lambda *_: 'NXHOLECENTER'),
            lambda c: setattr(c.part, 'PartUnits', 'inch'),
            lambda c: setattr(c.g, 'UseModelDepth', 1),
            lambda c: setattr(c.g, 'GetMachiningArea', lambda: 'FACES_CYLINDER_99'),
            lambda c: setattr(c.g, 'GetMachiningArea', lambda: ''),
            lambda c: c.sets.clear(),
            lambda c: c.sets.extend(c.sets[:]),
            lambda c: c.hole_list.clear(),
            lambda c: c.hole_list.extend(c.hole_list[:]),
            lambda c: setattr(c.cam, 'GetFaces', lambda: [c.faces[0], c.faces[0]]),
            lambda c: setattr(c.faces[0], 'GetBody', lambda: NS(IsOccurrence=False, IsSolidBody=True,
                                                                OwningPart=NS(Tag=-1), Tag=-2)),
            lambda c: setattr(c.body, 'IsOccurrence', True),
            lambda c: setattr(c.body, 'IsSolidBody', False),
            lambda c: setattr(c.feature, 'GetMachiningArea', lambda face: None),
            lambda c: c.data.pop(1),
            lambda c: c.data[1][3].__setitem__(0, float('nan')),
            lambda c: c.data[1][2].__setitem__(2, 0.),
            lambda c: c.data.update({1: c.data[2]}),
            lambda c: c.data.update({1: c.data[1][:-1]+(1,)}),
        ]:
            c = sample()
            mutate(c)
            with self.subTest(line=mutate.__code__.co_firstlineno):
                q = read(c)
                self.assertEqual(q['status'], 'unresolved')
                self.assertNotIn('roles', q)
                self.assertNotIn('value', q)
        self.assertEqual(read(sample('OtherBuilder'))['status'], 'unresolved')
        self.assertEqual(roles.read(None, None, None)['status'], 'unresolved')


if __name__ == '__main__':
    unittest.main()
