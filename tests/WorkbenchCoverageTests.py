"""Synthetic unit tests for session-scoped face, operation and IPW evidence."""
from copy import deepcopy
import json
from math import tau
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / 'schemas'
sys.path.insert(0, str(ROOT / 'src'))
from WorkbenchCoverage import audit


def plate():
    # Symbolic faces 1-6 belong to a pre-sized plate, 7-8 to two holes.
    tags = list(range(1, 9))
    refs = [dict(tag=t) for t in tags[:6]]
    fc = dict(total_faces=8, feature_faces=1, references=refs, unassigned=[8],
              records=[dict(id='H1', kind='through_bore', face_tags=[7])])
    p = dict(analysis=dict(part_tag=100, body_tag=200, faces=[dict(tag=t) for t in tags]),
             face_review=dict(body_tag=200, coverage=fc,
                              preparation=dict(body_tag=200, before=10, after=8, face_tags=tags)))
    names = ['FACE', 'DRILL']
    aux = [dict(name='FACE', face_tags=[1], retained=True, length=40.)]
    ev = dict(name='DRILL', retained=True, length=12.)
    rows = [dict(feature_id='H1', status='PATH', face_tags=[7], native=[dict(attempts=[ev])])]
    samples = {str(t): dict(count=2, stock=[], missing=[]) for t in tags}
    samples['8']['stock'] = [0]
    raw = dict(mesh_sha256='e'*64, face_count=8, sample_count=16, stock=1, missing=0,
               boundary_or_nonmanifold_edges=0, faces=samples)
    s = dict(operations=list(names), auxiliary=aux, rows=rows, final_verification='original',
             original=dict(residual=raw, mesh=dict(file_sha256='e'*64)))
    c = dict(part_tag=100, operations=list(names), held=[], production_release=False,
             replay=dict(passed=list(names), pending=[], transient=[]))
    return p, s, c


def merged(p, s):
    s['multiside'] = dict(
        items=[dict(feature_id='H1', kind='through_bore', face_tags=[7]),
               dict(feature_id='H2', kind='through_bore', face_tags=[8])],
        links={'H1': ['DRILL'], 'H2': ['DRILL']}, confirmed={'H1': True, 'H2': True})
    return s['multiside']


class CoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = json.loads((SCHEMAS / 'xc_coverage.schema.json').read_bytes())
        Draft202012Validator.check_schema(schema)
        cls.schema = Draft202012Validator(schema)

    def check(self, p, s, c):
        before = deepcopy((p, s, c))
        out = audit(p, s, c)
        self.assertEqual(before, (p, s, c))
        self.schema.validate(json.loads(json.dumps(out, allow_nan=False)))
        self.assertFalse(out['production_release'])
        return out

    def test_missing_feature_persists_despite_full_sampling(self):
        example = json.loads((SCHEMAS / 'xc_coverage.example.json').read_bytes())
        out = self.check(*plate())
        self.assertEqual(example, out)
        self.assertEqual(out['unassigned_face_tags'], [8])
        self.assertEqual(out['reference_links'], [dict(tag=1, operations=['FACE'])])
        self.assertEqual(out['counts']['sampled_faces'], 8)
        self.assertEqual(out['raw_flagged_face_tags'], [8])
        self.assertIsNone(out['regions'][0]['region_confirmed'])
        with self.assertRaises(ValidationError):
            self.schema.validate(dict(out, production_release=True))

    def test_later_recovery_preserves_raw_evidence(self):
        p, s, c = plate()
        merged(p, s)
        out = self.check(p, s, c)
        self.assertEqual(out['initial_unassigned_face_tags'], [8])
        self.assertEqual(out['unassigned_face_tags'], [])
        self.assertEqual(out['raw_flagged_face_tags'], [8])
        self.assertEqual(out['counts']['linked_regions'], 2)
        self.assertTrue(out['regions'][1]['region_confirmed'])

    def test_supplement_and_reference_faces_not_double_counted(self):
        p, s, c = plate()
        job = merged(p, s)
        job['items'].pop()
        job.update(shell=[8], shell_groups={'WALL': [8]})
        job['links']['SHELL_WALL'] = job['links'].pop('H2')
        job['confirmed']['SHELL_WALL'] = job['confirmed'].pop('H2')
        out = self.check(p, s, c)
        self.assertEqual(out['counts']['features'], 1)
        self.assertEqual(out['counts']['shell_groups'], 1)
        self.assertEqual(out['counts']['reference_faces'], 6)
        self.assertEqual(out['counts']['region_faces'], 2)
        job['shell'] = []
        self.assertFalse(self.check(p, s, c)['available'])

    def test_unverified_step_does_not_count_as_complete(self):
        for condition in ('pending', 'transient', 'missing', 'short', 'held', 'detached', 'foreign'):
            with self.subTest(condition=condition):
                p, s, c = plate()
                job = merged(p, s)
                ev = s['rows'][0]['native'][0]['attempts'][0]
                if condition in ('pending', 'transient'):
                    c['replay'][condition].append('DRILL')
                elif condition == 'missing':
                    ev['retained'] = False
                elif condition == 'short':
                    ev['length'] = 0.
                elif condition == 'held':
                    c['held'] = ['H1']
                elif condition == 'detached':
                    job['links']['H1'] = []
                else:
                    job['links']['H1'].append('OTHER')
                out = self.check(p, s, c)
                self.assertFalse(out['regions'][0]['linked'])
                self.assertIn(7, out['unlinked_face_tags'])
                self.assertTrue(out['issues'])

    def test_unique_exact_geometry_link_for_unkeyed_surface(self):
        p, s, c = plate()
        fc = p['face_review']['coverage']
        fc.update(records=[dict(id='PATCH', kind='freeform_region', face_tags=[7, 8])],
                  unassigned=[], feature_faces=2)
        s['rows'] = []
        surf = dict(name='DRILL', retained=True, length=30., face_tags=[7])
        s['auxiliary'].append(surf)
        self.assertEqual(self.check(p, s, c)['unlinked_face_tags'], [7, 8])
        surf['face_tags'] = [8, 7]
        self.assertTrue(self.check(p, s, c)['regions'][0]['linked'])
        fc['records'].append(dict(fc['records'][0], id='OTHER'))
        out = self.check(p, s, c)
        self.assertEqual(out['shared_face_tags'], [7, 8])
        self.assertEqual(out['counts']['linked_regions'], 0)

    def test_explicit_csv_identity_and_face_scope(self):
        p, s, c = plate()
        s['rows'] = []
        ev = dict(name='DRILL', retained=True, length=8., feature='H1', geom_tags=[7])
        s['csv_frame'] = dict(steps=[ev])
        self.assertTrue(self.check(p, s, c)['regions'][0]['linked'])
        ev['geom_tags'] = [8]
        self.assertFalse(self.check(p, s, c)['regions'][0]['linked'])

    def test_net_top_requires_the_exact_reference_decision(self):
        p, s, c = plate()
        fc = p['face_review']['coverage']
        fc['records'].append(dict(id='TOP', kind='top_region', face_tags=[8]))
        fc.update(feature_faces=2, unassigned=[])
        ref = dict(feature_id='TOP', face_tags=[8], kind='exterior', state='reference',
                   level='REF', stages=[], source=None)
        p['process_lookup'] = dict(items=[ref])
        out = self.check(p, s, c)
        self.assertEqual(out['counts']['features'], 1)
        self.assertEqual(out['counts']['initial_features'], 2)
        self.assertIn(8, out['reference_face_tags'])
        self.assertIn(8, out['raw_flagged_face_tags'])
        for change in (dict(level='P5'), dict(face_tags=[7]), dict(stages=[{}]), dict(source={'line': 2})):
            p['process_lookup']['items'] = [dict(ref, **change)]
            self.assertEqual(self.check(p, s, c)['unlinked_face_tags'], [8])

    def test_csv_circular_edge_is_an_entrance_not_a_face_id(self):
        p, s, c = plate()
        s['rows'] = []
        ev = dict(name='DRILL', retained=True, length=8., feature='H1', geom_tags=[10],
                  segment=dict(face_tag=7))
        s['csv_frame'] = dict(steps=[ev])
        faces = p['analysis']['faces']
        faces[0].update(edge_tags=[10], uf_type=22)
        faces[1].update(edge_tags=[12], uf_type=22)
        faces[6].update(edge_tags=[10, 12], uf_type=16)
        edge = dict(tag=10, circular=True, body_tag=200, face_tags=[1, 7],
                    arc_geometry=dict(sweep_radians=tau))
        p['analysis']['edges'] = [edge]
        self.assertTrue(self.check(p, s, c)['regions'][0]['linked'])
        fc = p['face_review']['coverage']
        fc.update(feature_faces=2, unassigned=[])
        fc['records'][0].update(face_tags=[7, 8], kind='cone_bottom_bore')
        faces[6]['edge_tags'] = [11, 12]
        faces[7].update(edge_tags=[10, 11], uf_type=17)
        edge.update(face_tags=[1, 8])
        joint = dict(tag=11, circular=True, body_tag=200, face_tags=[7, 8])
        p['analysis']['edges'].append(joint)
        self.assertTrue(self.check(p, s, c)['regions'][0]['linked'])
        for change in (dict(face_tags=[2, 8]), dict(body_tag=202), dict(circular=False),
                       dict(arc_geometry=dict(sweep_radians=3.14))):
            p['analysis']['edges'][0] = dict(edge, **change)
            self.assertFalse(self.check(p, s, c)['regions'][0]['linked'])
        p['analysis']['edges'] = [edge]
        self.assertFalse(self.check(p, s, c)['regions'][0]['linked'])

    def test_unsampled_and_missing_mesh_are_not_zero_deviation(self):
        p, s, c = plate()
        raw = s['original']['residual']
        raw['faces']['7']['count'] = 0
        raw['sample_count'] -= 2
        out = self.check(p, s, c)
        self.assertEqual(out['unsampled_face_tags'], [7])
        del s['original']['residual']
        self.assertEqual(self.check(p, s, c)['unsampled_face_tags'], list(range(1, 9)))

    def test_cross_session_or_inconsistent_evidence_is_not_reported(self):
        for condition in ('part', 'body', 'mesh', 'point', 'total', 'tags', 'duplicate', 'order', 'reference'):
            with self.subTest(condition=condition):
                p, s, c = plate()
                raw = s['original']['residual']
                if condition == 'part':
                    c['part_tag'] = 201
                elif condition == 'body':
                    p['face_review']['body_tag'] = 20
                elif condition == 'mesh':
                    raw['mesh_sha256'] = 'b'*64
                elif condition == 'point':
                    raw['faces']['8']['stock'] = [2]
                elif condition == 'total':
                    raw['stock'] += 1
                elif condition == 'tags':
                    p['face_review']['preparation']['face_tags'][0] = 99
                elif condition == 'duplicate':
                    p['analysis']['faces'][0]['tag'] = 2
                elif condition == 'order':
                    c['operations'].reverse()
                else:
                    merged(p, s)['items'][0]['face_tags'].append(1)
                out = self.check(p, s, c)
                self.assertFalse(out['available'])
                self.assertNotIn('counts', out)
        self.assertFalse(self.check({}, {}, {})['available'])
