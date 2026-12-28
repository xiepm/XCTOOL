"""Negative controls for native IPW boundaries and attributions."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
import tempfile

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
import WorkbenchCutWitness as witness
import WorkbenchCoverage as coverage


def frame(position, a, b, missing=()):
    face = lambda stocks: {'15': dict(count=4, stock=list(stocks), missing=list(missing))}
    return position, face(a), face(b)


def cut_report():
    return [frame(0,[0,1,2],[0,1,2,3]),frame(1,[2],[2,3]),frame(3,[2],[2,3]),frame(4,[],[])]


def result(steps):
    return witness.transitions(15, steps, {0,3}, ['ROUGH','A','B','FINISH'])


class TestCutWitness(unittest.TestCase):
    def test_ordered_material_transitions(self):
        self.assertEqual(result(cut_report()), [dict(operation='ROUGH',primary=2,fine=2),
                                                 dict(operation='FINISH',primary=1,fine=2)])
        # Traversing a face twice does not double count a cut.
        self.assertEqual(result([frame(0,[0],[0]),frame(1,[],[]),frame(3,[],[]),frame(4,[],[])]),
                         [dict(operation='ROUGH',primary=1,fine=1)])

    def test_negative_controls(self):
        for name, pos, new in [
            ('same count but different IDs',2,frame(3,[1],[2,3])),
            ('stock returns',2,frame(3,[1,2],[2,3])),
            ('lost substrate',1,frame(1,[2],[2,3],[0])),
            ('missing in the raw blank',0,frame(0,[0,1,2],[0,1,2,3],[2])),
            ('one offset only',1,frame(1,[2],[0,1,2,3])),
            ('cannot attribute across two operations',2,frame(3,[],[])),
            ('residue',3,frame(4,[],[2])),
        ]:
            with self.subTest(name=name):
                steps = cut_report()
                steps[pos] = new
                with self.assertRaises(ValueError):
                    result(steps)
        with self.assertRaises(ValueError):
            result([frame(0,[],[]),frame(1,[],[])])

    def test_boundaries(self):
        aux = [dict(name='op'+str(i),retained=i!=2) for i in (1,2,5,6)]
        state = dict(operations=['op'+str(i) for i in range(7)],auxiliary=aux)
        self.assertEqual(witness.boundaries(state), ({1,5,6},[0,1,2,5,6,7]))
        state['auxiliary'][1]['name']='op1'
        state['auxiliary'][1]['retained']=True
        with self.assertRaises(ValueError):
            witness.boundaries(state)

    def test_missing_witness_is_not_a_complete_link(self):
        rows = [dict(feature_id='LEFT', kind='shell', face_tags=[15], linked=True, operations=['FINISH'])]
        issues = []
        coverage._flange_links(None, {}, {}, {15}, rows, [], issues)
        self.assertFalse(rows[0]['linked'])
        self.assertIsNone(rows[0]['region_confirmed'])
        self.assertTrue(issues)
        self.assertEqual(rows[0]['operations'], [])

    def test_receipts(self):
        def read(key):
            return json.loads((ROOT/'schemas'/('xc_'+key+'.json')).read_bytes())
        def validator(key):
            schema = read(key+'.schema')
            Draft202012Validator.check_schema(schema)
            return Draft202012Validator(schema)
        steps = read('stock_steps.example')
        stock_schema = validator('stock_steps')
        stock_schema.validate(steps)
        stock_schema.validate(dict(error='missing'))
        with self.assertRaises(ValidationError):
            stock_schema.validate(dict(**steps,error='failed'))
        sample = read('coverage_cuts.example')
        region_schema = validator('coverage')
        region_schema.validate(sample)
        cuts = [v for v in sample['regions'] if 'cut_samples' in v]
        self.assertEqual(sum(len(v['cut_samples']) for v in cuts),12)
        for row in cuts:
            self.assertEqual(row['operations'], [k['operation'] for k in row['cut_samples']])
        for k,v in [('linked',False),('region_confirmed',None),('kind','through_bore')]:
            before = deepcopy(cuts[0])
            cuts[0][k] = v
            with self.assertRaises(ValidationError):
                region_schema.validate(sample)
            cuts[0].update(before)

    def test_snapshot_content_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('final_ipw','comparison','fine'):
                (root/(name+'.json')).write_bytes(b'initial')
            mesh = dict(triangles=20,volume_mm3=7.)
            stamp = witness.checkpoint(root,0,mesh)
            for name in ('final_ipw','comparison','fine'):
                path = root/(name+'.json')
                path.write_bytes(b'changed')
                self.assertNotEqual(witness.checkpoint(root,0,mesh),stamp)
                path.write_bytes(b'initial')

    def test_axis_after_json_roundtrip(self):
        import WorkbenchRecut
        from unittest.mock import patch
        state = dict(operations=['M'], original_operations=['M'], final_verification='original',
                     stock_steps=dict(checkpoints=[dict(after=0),dict(after=1)],samples_sha256='x'),
                     tools=[dict(source_id='D12')], auxiliary=[
                         dict(name='M', axis=(0,0,1), retained=True, tool='D12', gouge={'tag': 4},
                              native_builder='CavityMillingBuilder')],
                     original=dict(motion=dict(unresolved=[],operations={'M':dict(clear=True,axis=[0.,0.,1.])})))
        with tempfile.TemporaryDirectory() as d, patch.object(witness,'source',return_value={
                'operations':[dict(tag=4)]}), patch.object(witness,'digest',return_value='x'), \
                patch.object(WorkbenchRecut,'valid',return_value=True), \
                patch.object(witness,'checkpoint',side_effect=ValueError('checkpoint reached')):
            (Path(d)/'samples.json').write_text('{"15":[[0,0,0,0,0,1]]}',encoding='utf8')
            for test in (state,json.loads(json.dumps(state))):
                with self.assertRaisesRegex(ValueError,'checkpoint reached'):
                    witness.read(d,test,{15},coverage._per_face)
            state['auxiliary'][0]['axis'] = (0,0,-1)
            with self.assertRaisesRegex(ValueError,'刀路'):
                witness.read(d,state,{15},coverage._per_face)
