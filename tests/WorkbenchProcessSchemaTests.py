"""Check the parameter audit wire format using synthetic, non-production inputs."""
from copy import deepcopy
import json
import math
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
try:
    import WorkbenchCatalogCutters as catalog
    import WorkbenchProcess as process
    import WorkbenchProcessLimits as limits
finally:
    sys.path.pop(0)


def load(kind):
    return json.loads((ROOT/'schemas'/f'xc_process_audit.{kind}.json').read_bytes())


class WorkbenchProcessSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema=load('schema')
        Draft202012Validator.check_schema(schema)
        cls.validator=Draft202012Validator(schema)

    def setUp(self):
        self.data=load('example')
        self.op=self.data['operations'][0]

    def test_example_and_operation_counts(self):
        self.validator.validate(self.data)
        self.assertFalse(self.data['production_release'])
        ops=self.data['operations']
        checks=[o['assessment'] for o in ops]
        summary=self.data['summary']
        self.assertEqual(summary['count'],len(ops))
        self.assertEqual(summary['errors'],sum(bool(c['errors']) for c in checks))
        self.assertEqual(summary['review'],sum(bool(c['review']) and not c['errors'] for c in checks))
        self.assertEqual(summary['references'],sum(c['recommendation'] is not None for c in checks))
        self.assertEqual(summary['native'],sum(len(o['native']) for o in ops))
        self.assertEqual(summary['unread'],sum('pending' in p for o in ops for p in o['native']))

    def test_role_faces_are_partial_and_cylinders_require_an_axis(self):
        field=next(n for n in self.op['native'] if n['id']==8100)['effective']
        self.validator.validate(self.data)
        field['status']='inactive'
        self.assertFalse(self.validator.is_valid(self.data))
        field['status']='partial'
        del field['roles']['faces'][0]['axis']
        self.assertFalse(self.validator.is_valid(self.data))

    def test_runtime_assessment_and_bilingual_name(self):
        item=catalog.spec('08-00200-01003')
        dims=item['dimensions_mm']
        candidate=dict(tool_id=item['selected_id'],material='S50C',kind=item['sourcekind'],
                       d=dims['D'],length=dims['L'],fl=dims['FL'],flutes=item['teeth'],radius=dims['R'])
        self.op['label']=process.titles(['SRC_FRONT'],{},{})['SRC_FRONT']
        for record,reference,error in [({},False,False), (candidate,True,False),
                                       (dict(candidate,d=-1),False,True)]:
            with self.subTest(reference=reference,error=error):
                check=limits.assess(record)
                self.assertEqual(check['recommendation'] is not None,reference)
                self.assertEqual(bool(check['errors']),error)
                self.op.update(record=record,assessment=check)
                self.data['summary'].update(errors=int(error),review=int(bool(check['review']) and not error),
                                            references=int(reference))
                self.validator.validate(self.data)

    def test_forward_fields_and_unread_native_values(self):
        self.data['future']={}
        self.op['record']['diameter_raw']=None
        self.op['native']=[dict(id=23,pending='未读回',inherited=None),
                           dict(id=74,value=[0.,1.,0.],extra=True)]
        self.op['unresolved']=['等待回读']
        self.op['assessment']['extra']={'note':'合成'}
        self.data['summary'].update(native=2,unread=1,extra=0)
        self.validator.validate(self.data)

    def test_missing_evidence_cannot_validate(self):
        for path in [(),('operations',0),('operations',0,'assessment'),('summary',)]:
            section=self.data
            for name in path:section=section[name]
            for field in section:
                if path==('operations',0,'assessment') and field=='production_release':continue
                with self.subTest(path=path,field=field):
                    copy=deepcopy(self.data)
                    reduced=copy
                    for name in path:reduced=reduced[name]
                    del reduced[field]
                    self.assertFalse(self.validator.is_valid(copy))

    def test_wrong_types_and_false_release(self):
        for change in [dict(production_release=True),dict(version=2),dict(part=''),dict(operations={})]:
            self.assertFalse(self.validator.is_valid(dict(self.data,**change)))
        for k in self.data['summary']:
            for v in [-1,False,1.2,'1']:
                self.assertFalse(self.validator.is_valid(dict(self.data,summary=dict(self.data['summary'],**{k:v}))))
        for change in [dict(id=' '),dict(label='DRILL'),dict(label='DRILL(钻孔)'),dict(label='DRILL（Test）'),
                       dict(label='钻孔（钻孔）'),dict(record=[]),dict(native=[{}]),dict(native=[{'id':'12'}]),
                       dict(unresolved=[2])]:
            self.assertFalse(self.validator.is_valid(dict(self.data,operations=[dict(self.op,**change)])))
        for change in [dict(production_release=True),dict(errors=[1]),dict(review={}),dict(sources=[{}]),
                       dict(ranges={'d':2}),dict(derived={'depth_d':'4'}),dict(recommendation=[]),
                       dict(recommendation={'feed_mm_min':[1.]})]:
            assessment=dict(self.op['assessment'],**change)
            self.assertFalse(self.validator.is_valid(dict(self.data,operations=[dict(self.op,assessment=assessment)])))


class WorkbenchBoreSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def preflight(kind):
            return json.loads((ROOT/'schemas'/f'xc_preflight.{kind}.json').read_bytes())
        cls.pre = preflight('boremill.example')
        cls.post = load('boremill.example')
        cls.pre_validator = Draft202012Validator(preflight('schema'))
        cls.post_validator = Draft202012Validator(load('schema'))

    def test_five_steps_are_synthetic_and_still_under_review(self):
        self.assertIs(self.pre['simulation_only'], True)
        self.assertEqual(len(self.pre['review']), 5)
        for data, key, validator in ((self.pre, 'items', self.pre_validator),
                                     (self.post, 'operations', self.post_validator)):
            validator.validate(data)
            self.assertIs(data['production_release'], False)
            self.assertEqual(len(data[key]), 5)
            self.assertEqual(data['summary']['count'], 5)
            self.assertEqual(data['summary']['review'], 5)
            self.assertEqual(data['summary']['references'], 0)
            for op in data[key]:
                self.assertTrue(op['record']['name'].startswith('DEMO_'))
                self.assertNotIn('tool_id', op['record'])
                check = op['assessment']
                self.assertTrue(check['review'])
                self.assertFalse(check['errors'])
                self.assertIsNone(check['recommendation'])
                self.assertIs(check['production_release'], False)
        native = [value for op in self.post['operations'] for value in op['native']]
        self.assertEqual(self.post['summary']['native'], len(native))
        self.assertEqual(self.post['summary']['unread'], sum('pending' in v for v in native))
        self.assertGreater(self.post['summary']['unread'], 0)

    def test_active_mode_and_projected_dimensions_match_across_examples(self):
        for planned, observed in zip(self.pre['items'], self.post['operations']):
            record = observed['record']
            self.assertEqual(observed['id'], record['name'])
            for k, v in planned['record'].items():
                self.assertEqual(record[k], v)
        spot, drill, rough, finish, rim = [op['record'] for op in self.post['operations']]
        self.assertNotIn('peck_mm', spot)
        self.assertEqual((drill['depth'], drill['peck_mm']), (15, 1.5))
        self.assertEqual((rough['axial_mode'], rough['stepdown']), ('AxialDistance', .5))
        diameter = rough['hole_diameter'] - 2 * rough['wall_stock'] - rough['d']
        self.assertAlmostEqual(rough['helix_diameter'], diameter)
        self.assertAlmostEqual(rough['ramp_deg'], math.degrees(math.atan(.5/(math.pi*diameter))))
        self.assertTrue(rough['ramp_source'])
        self.assertEqual((finish['axial_mode'], finish['stepdown']), ('AxialStepover', 8))
        self.assertNotIn('helix_diameter', finish)
        self.assertNotIn('stepdown', rim)
        self.assertEqual((rim['depth'], rim['wall_stock']), (2, -.3))
        self.assertEqual((rim['taper_angle_deg'], rim['chamfer_width_mm']), (45, 3))
        self.assertNotIn('taper_angle_deg', self.pre['items'][-1]['record'])
        self.assertNotIn('chamfer_width_mm', self.pre['items'][-1]['record'])

    def test_typed_values_and_unmeasured_candidates(self):
        for index, field in [(1, 'peck_mm'), (2, 'helix_diameter'),
                             (4, 'taper_angle_deg'), (4, 'chamfer_width_mm')]:
            for value in (None, self.post['operations'][index]['record'][field], False, '3 mm'):
                with self.subTest(field=field, value=value):
                    pre, post = deepcopy(self.pre), deepcopy(self.post)
                    pre['items'][index]['record'][field] = value
                    post['operations'][index]['record'][field] = value
                    number = type(value) in (int, float)
                    self.assertEqual(self.pre_validator.is_valid(pre), number or value is None)
                    self.assertEqual(self.post_validator.is_valid(post), number)
        for data, key, validator in ((self.pre, 'items', self.pre_validator),
                                     (self.post, 'operations', self.post_validator)):
            bad = deepcopy(data)
            bad[key][2]['record']['axial_mode'] = 'Unknown'
            self.assertFalse(validator.is_valid(bad))
        bad = deepcopy(self.pre)
        bad['items'][2]['record']['ramp_source'] = 1
        self.assertFalse(self.pre_validator.is_valid(bad))


if __name__=='__main__':
    unittest.main()
