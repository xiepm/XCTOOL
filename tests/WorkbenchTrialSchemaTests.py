"""Validate synthetic trial evidence without importing NX or reading private parts."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / 'schemas'
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'runtime'/'xc')]
import WorkbenchCatalogCutters as catalog
import WorkbenchMicroTrial as micro
import WorkbenchPreflight as preflight


def load(name, kind='example'):
    return json.loads((SCHEMAS / f'xc_{name}.{kind}.json').read_bytes())


def validator(name):
    schema = load(name, 'schema')
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


class TrialSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pre = validator('preflight')
        cls.stations = validator('stations')

    def test_example_keeps_original_request_and_hypothesis_separate(self):
        trial = load('micro_trial')
        self.pre.validate(trial)
        item, = trial['items']
        r, proof = item['record'], item['micro_trial']
        self.assertTrue(proof['hypothetical'])
        self.assertNotIn('material', r)
        self.assertIsNone(item['assessment']['recommendation'])
        self.assertTrue(proof['input_errors'])
        ref = proof['reference']
        self.assertAlmostEqual(r['rpm'], ref['rpm']*proof['reference_ratio'])
        self.assertAlmostEqual(r['feed'], ref['feed_mm_min'][0]*proof['reference_ratio'])
        self.assertEqual(r['stepdown'], min(proof['request']['stepdown'], ref['ap_mm']))
        self.assertEqual(r['stepover'], proof['request']['stepover'])
        self.assertEqual(trial['summary'], dict(count=1, conditional=1, errors=0, review=1, references=0))
        # The runtime independently reconstructs the selected catalogue tool and original request.
        original = proof['request']
        cfg = dict(spindle_rpm=original['rpm'],cut_feed=original['feed'],
                   approach_feed=original['engage_feed'],retract_feed=original['retract_feed'])
        rates = micro.bind(trial, r['name'], catalog.spec(ref['code']), 'rough', cfg)
        self.assertEqual((rates['cut_feed'], rates['depth_per_cut']), (r['feed'], r['stepdown']))

    def test_candidate_check_all_three_tools_with_known_or_unknown_material(self):
        job = dict(strategy='opposed', bulk=dict(rough='R',stepdown=3.,allowance=.15),
                   floors=[], large=[], shell_groups={}, bevels=[1], inside_bevels=[1],
                   marking_floors=[2,3], sharp_marks=[3], flat=[])
        cfg = dict(spindle_rpm=4000., cut_feed=400., approach_feed=100.,
                   retract_feed=400., depth_per_cut=1., stepover=3.)
        for material in (None, 'S50C'):
            with self.subTest(material=material):
                r = dict(config=dict(cfg,material=material), analysis=dict(faces=[dict(tag=1)]))
                report = preflight.candidate_check(None, r, job, [])
                self.pre.validate(report)
                items = [i for i in report['items'] if 'micro_trial' in i]
                self.assertEqual({i['micro_trial']['reference']['code'] for i in items},
                                 {micro.MSE,micro.MHR_SHORT,micro.MHR_LONG})
                for item in items:
                    proof = item['micro_trial']
                    self.assertEqual(proof['hypothetical'], material is None)
                    self.assertEqual(item['record'].get('material'), material)
                    self.assertTrue(proof['simulation_only'])
                    self.assertFalse(proof['production_release'])

    def test_trial_evidence_cannot_be_dropped_or_promoted(self):
        trial = load('micro_trial')
        for path in [(), ('request',), ('reference',)]:
            original = trial['items'][0]['micro_trial']
            if path:
                original = original[path[0]]
            for key in original:
                with self.subTest(path=path, missing=key):
                    doc = deepcopy(trial)
                    part = doc['items'][0]['micro_trial']
                    if path:
                        part = part[path[0]]
                    del part[key]
                    self.assertFalse(self.pre.is_valid(doc))
        for update in [dict(reference_ratio=1.1), dict(reference_ratio=0), dict(sources=[]),
                       dict(reference_material='SKD61'), dict(production_release=True),
                       dict(simulation_only=False), dict(hypothetical=False), dict(input_errors='lost')]:
            doc = deepcopy(trial)
            doc['items'][0]['micro_trial'].update(update)
            self.assertFalse(self.pre.is_valid(doc))
        for update in [dict(material='S50C'),dict(hardness_hrc=20),dict(trial_rates=False),
                       dict(stepover=None),dict(ramp_deg=0),
                       dict(engage_feed=0),dict(step_feed=None),dict(departure_feed=-1),
                       dict(kind='drill'),dict(tool_id='unverified')]:
            doc = deepcopy(trial)
            doc['items'][0]['record'].update(update)
            self.assertFalse(self.pre.is_valid(doc))
        del trial['items'][0]['micro_trial']
        self.assertFalse(self.pre.is_valid(trial))

    def test_legacy_and_new_station_reports(self):
        self.pre.validate(load('preflight'))
        current = load('stations')
        self.stations.validate(current)
        for key in ('labels','program','stations'):
            self.assertFalse(self.stations.is_valid({k:v for k,v in current.items() if k!=key}))
        comparison = load('preflight_comparison')['summary']
        current.update(preflight_comparison=comparison, micro_trials=[])
        self.stations.validate(current)
        for field in ('preflight_sha256','comparison_sha256'):
            self.stations.validate(dict(current, **{field:'a'*64}))
            for value in (None, 'g'*64, '9'*63, 'b'*65, '0'*64+'\n'):
                self.assertFalse(self.stations.is_valid(dict(current, **{field:value})))
        self.assertFalse(self.stations.is_valid(dict(current, micro_trials=[' '])))
        for bad in ({}, dict(comparison, numeric_changes=-1), dict(comparison, planned=True)):
            self.assertFalse(self.stations.is_valid(dict(current, preflight_comparison=bad)))

    def test_stage_trial_rate_snapshot_and_optional_digest(self):
        data = (SCHEMAS/'xc_micro_trial.example.json').read_bytes()
        trial = json.loads(data)
        r = trial['items'][0]['record']
        rates = dict(spindle_rpm=r['rpm'], cut_feed=r['feed'], approach_feed=r['engage_feed'],
                     retract_feed=r['retract_feed'], depth_per_cut=r['stepdown'])
        aux = dict(name=r['name'], tool=r['tool_id'], simulation_only=rates)
        stage = dict(operations=[r['name']], version='v1', rows=[], production_release=False,
                     preflight=trial['summary'], auxiliary=[aux])
        self.stations.validate(stage)
        stage['preflight_sha256'] = hashlib.sha256(data).hexdigest()
        self.stations.validate(stage)
        self.assertFalse(self.stations.is_valid(dict(stage, preflight_sha256='truncated')))
        self.assertFalse(self.stations.is_valid(dict(stage, production_release=True)))
        for key in rates:
            bad = deepcopy(stage)
            del bad['auxiliary'][0]['simulation_only'][key]
            self.assertFalse(self.stations.is_valid(bad))
        # Earlier V9 milling trials recorded rates but no trial cut depth.
        aux['tool'] = 'synthetic-v9'
        del rates['depth_per_cut']
        self.stations.validate(stage)


if __name__ == '__main__':
    unittest.main()
