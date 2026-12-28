"""Offline micro_motion.json contracts using synthetic CLSF only."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'runtime'/'xc')]
import WorkbenchMicroTrial as micro


def load(kind):
    return json.loads((ROOT/'schemas'/f'xc_micro_motion.{kind}.json').read_bytes())


CLSF = """TOOL PATH/REST_MARK,TOOL,EXAMPLE
TLDATA/MILL,0.2,0,5,0,0
MSYS/0,0,0,1,0,0,0,1,0
RAPID
GOTO/0,0,1,0,0,1
PAINT/COLOR,42
FEDRAT/MMPM,4
GOTO/0,0,0
PAINT/COLOR,31
FEDRAT/MMPM,12
GOTO/3,0,0
RAPID
GOTO/3,0,1
END-OF-PATH
"""


class MicroMotionSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = load('schema')
        Draft202012Validator.check_schema(schema)
        cls.validator = Draft202012Validator(schema)

    def audit(self, *, color=31, minutes=.625, invalid_hash=False, phase='cleanup'):
        data = (CLSF.replace('REST_MARK', 'OTHER') +
                CLSF.replace('COLOR,31', 'COLOR,' + str(color))).encode('gb18030')
        digest = '0'*64 if invalid_hash else hashlib.sha256(data).hexdigest()
        state = dict(final_verification=phase, production_release=False,
                     operations=['OTHER', 'REST_MARK'], index_measurement=dict(minutes=[1., minutes]),
                     auxiliary=[dict(name='REST_MARK', retained=True, tool='example')],
                     tools=[dict(name='EXAMPLE', source_id='example', catalog=dict(sourcekind='micro'))])
        state[phase] = dict(clsf_sha256=digest, operations=2,
                            motion=dict(operations=dict(REST_MARK=dict(points=4))))
        with TemporaryDirectory() as dirname:
            folder = Path(dirname)
            (folder/(phase+'.cls')).write_bytes(data)
            import WorkbenchCurrent as current
            view = dict(micro_trials=['test'], labels=dict(REST_MARK='ENGRAVE（浅槽刻字）'),
                        stations=[dict(label='OP10_FRONT（正面装夹）', operations=['REST_MARK'])])
            current.micro_html(folder, state, view)
            path = folder/'micro_motion.json'
            doc = json.loads(path.read_bytes())
        self.validator.validate(doc)
        self.assertIs(doc['production_release'], False)
        return doc

    def test_example_matches_both_supported_phases(self):
        example = load('example')
        self.validator.validate(example)
        for phase in ('original', 'cleanup'):
            self.assertEqual(self.audit(phase=phase), example)

    def test_unavailable_requires_reason_and_forbids_partial_results(self):
        doc = self.audit(invalid_hash=True)
        self.assertFalse(doc['available'])
        self.assertTrue(doc['issues'])
        self.assertEqual(doc['operations'], [])
        for change in [dict(issues=[]), dict(issues=[' ']), dict(operations=load('example')['operations']),
                       dict(nx_minutes=1), dict(micro_minutes=2), dict(other_minutes=0),
                       dict(production_release=True), dict(available=True)]:
            with self.subTest(change=change):
                self.assertFalse(self.validator.is_valid(dict(doc, **change)))

    def test_negative_difference_and_unclassified_feed_require_review(self):
        for args in [dict(minutes=.25), dict(color=999), dict(minutes=.25, color=999)]:
            with self.subTest(args=args):
                doc = self.audit(**args)
                self.assertTrue(doc['available'])
                self.assertTrue(doc['issues'])
                self.assertFalse(self.validator.is_valid(dict(doc, issues=[])))
                row, = doc['operations']
                self.assertEqual(row['feed_minutes'], .5)
                self.assertEqual(row['unallocated_minutes'] < 0, 'minutes' in args)
                self.assertEqual(row['segments']['unknown']['count'], int('color' in args))

    def test_success_requires_complete_identified_records(self):
        doc = load('example')
        row, = doc['operations']
        for record in (doc, row, row['segments'], *row['segments'].values()):
            for key in list(record):
                with self.subTest(missing=key):
                    saved = record.pop(key)
                    self.assertFalse(self.validator.is_valid(doc))
                    record[key] = saved
        for change in [dict(production_release=True), dict(summary=' '), dict(operations=[]),
                       dict(nx_minutes=0), dict(micro_minutes=-1), dict(other_minutes=-1)]:
            self.assertFalse(self.validator.is_valid(dict(doc, **change)))
        for change in [dict(name=' '), dict(nx_minutes=None), dict(feed_minutes=-1),
                       dict(unallocated_minutes=None)]:
            self.assertFalse(self.validator.is_valid(dict(doc, operations=[dict(row, **change)])))

    def test_rapid_has_no_clock_and_empty_groups_have_no_travel(self):
        for name, change in [('rapid', dict(minutes=0)), ('profile', dict(minutes=None)),
                             ('engage', dict(length_mm=-1)), ('cross', dict(length_mm=2)),
                             ('unknown', dict(minutes=.5)), ('depart', dict(count=-1)),
                             ('transfer', dict(count=1.2))]:
            with self.subTest(name=name, change=change):
                doc = load('example')
                doc['operations'][0]['segments'][name].update(change)
                self.assertFalse(self.validator.is_valid(doc))
        doc = load('example')
        segments = doc['operations'][0]['segments']
        for name in segments:
            segments[name] = deepcopy(segments['unknown'])
        segments['rapid']['minutes'] = None
        self.assertFalse(self.validator.is_valid(doc))


if __name__ == '__main__':
    unittest.main()
