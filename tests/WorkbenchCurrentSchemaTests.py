"""Offline contract checks for current.json. Fixtures are entirely synthetic."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator


SCHEMAS = Path(__file__).resolve().parents[1] / 'schemas'


def read(name):
    return json.loads((SCHEMAS / name).read_bytes())


class WorkbenchCurrentSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = read('xc_current.schema.json')
        Draft202012Validator.check_schema(schema)
        cls.validator = Draft202012Validator(schema)
        cls.stations = Draft202012Validator(read('xc_stations.schema.json'))

    def setUp(self):
        self.data = read('xc_current.example.json')
        self.fixed = self.data['fixed_axis']
        self.edge = self.fixed['edge_review']

    def test_coverage_link(self):
        self.reject(('stages_sha256',), None, 'a'*63, 'a'*64+'\n', 'Z'*64)
        legacy = deepcopy(self.data)
        del legacy['stages_sha256']
        self.validator.validate(legacy)
        self.reject(('coverage_sha256',), ..., 'a'*63, 'Q'*64)
        self.reject(('coverage_summary',), ..., '')

    def reject(self, path, *values):
        for value in values:
            with self.subTest(path=path, value=value):
                changed = deepcopy(self.data)
                node = changed
                for key in path[:-1]:
                    node = node[key]
                if value is ...:
                    del node[path[-1]]
                else:
                    node[path[-1]] = value
                self.assertFalse(self.validator.is_valid(changed))

    def test_synthetic_snapshot_and_summary_counts(self):
        self.validator.validate(self.data)
        self.stations.validate(self.data)
        ids = self.data['operations']
        self.assertEqual(ids, [op for g in self.data['stations'] for op in g['operations']])
        self.assertEqual(ids, [op for g in self.data['station_review'] for op in g['operations']])
        self.assertEqual(ids, [op['name'] for op in self.fixed['steps']])
        self.assertEqual(set(ids), set(self.data['labels']))
        for source,field in [('xc_preflight', 'preflight'), ('xc_process_audit', 'parameter_summary'),
                             ('xc_preflight_comparison', 'preflight_comparison')]:
            schema = read(source + '.schema.json')
            summary = schema['properties']['summary']
            Draft202012Validator({'$defs': schema['$defs'], **summary}).validate(self.data[field])
        comp = self.data['preflight_comparison']
        self.assertEqual(comp['planned'], self.data['preflight']['count'])
        self.assertEqual(comp['planned'], comp['matched'] + comp['missing'] + comp['conditional_not_executed'])
        self.assertEqual(comp['actual'], comp['matched'] + comp['extra'])
        self.assertEqual(comp['actual'], len(ids))
        self.assertEqual(self.data['parameter_summary']['count'], len(ids))
        expected = [{k:x[k] for k in ('offset_mm', 'stock', 'missing')} for x in self.fixed['checks']]
        self.assertEqual(self.edge['raw'], expected)
        self.assertEqual(self.edge['confirmed'], sum(x['stock'] + x['missing'] for x in expected))

    def test_previous_formats_in_order_of_decreasing_detail(self):
        # Pre-path readback was not present in the first comparison reports.
        self.data['label_encoding'] = 'gb18030'
        del self.data['prepath_sha256']
        self.validator.validate(self.data)
        for k in ('preflight_comparison', 'comparison_sha256', 'preflight_sha256', 'micro_trials'):
            del self.data[k]
        self.validator.validate(self.data)  # Standalone preflight summary
        del self.data['preflight']
        self.validator.validate(self.data)
        del self.data['program'], self.data['stations']
        self.validator.validate(self.data)  # Named operations, no station groups
        for k in ('labels','label_encoding','named_cls_sha256','parameters_sha256','parameter_summary',
                  'opposed_summary'):
            del self.data[k]
        del self.fixed['edge_review'], self.fixed['edge_validated']
        for step in self.fixed['steps']:
            del step['nx_minutes']
        self.assertFalse(self.validator.is_valid(self.data))  # Raw deviations alone cannot pass
        for check in self.fixed['checks'] + [self.data['scan']]:
            check.update(stock=0, missing=0)
        self.validator.validate(self.data)
        self.reject(('station_review',), ...)
        self.reject(('fixed_axis',), ...)
        self.reject(('fixed_axis', 'checks', 0, 'stock'), 1)
        self.reject(('fixed_axis', 'checks', 1, 'missing'), 1)
        del self.data['station_review'], self.data['fixed_axis']
        for mode in ('整件', '平面', '匹配工序'):
            self.validator.validate(dict(self.data, mode=mode))

    def test_strict_names_summaries_and_digests(self):
        self.reject(('unexpected',), 'field')
        self.reject(('labels', 'SRC_FRONT'), '中文', 'FRONT', 'FRONT()', 12)
        self.reject(('program', 'label'), 'PROGRAM(程序)')
        self.reject(('stations', 0, 'ordinal'), 0, 1.5)
        self.reject(('stations', 0, 'support'), [1,0], [0,0,2])
        self.reject(('stations', 0, 'operations'), [], ['A', 'A'])
        self.reject(('label_encoding',), 'utf16')
        self.reject(('opposed_summary',), {}, [None])
        self.reject(('micro_trials',), [' '], [1])
        self.reject(('preflight_comparison','conditional_not_executed'), -1, 1.5, ...)
        self.reject(('preflight','conditional'), False, -1, ...)
        self.reject(('parameter_summary','native'), None, -1, ...)
        for k in ('labels','program','stations','parameters_sha256','preflight_sha256',
                  'comparison_sha256','micro_trials','preflight_comparison'):
            self.reject((k,), ...)
        for k in ('report_sha256','parameters_sha256','named_cls_sha256','preflight_sha256',
                  'comparison_sha256','prepath_sha256'):
            self.reject((k,), 'g' * 64, '7' * 63, '7' * 64 + '\n', None)
        for v in ('A' * 64, '0' * 64):
            obj = dict(self.data, prepath_sha256=v)
            self.validator.validate(obj)
            self.stations.validate(obj)
        self.data.update(mode='整件', program=None)
        self.data.pop('opposed_summary')
        self.data.pop('station_review')
        self.data['stations'][0]['support'] = None
        self.validator.validate(self.data)
        self.stations.validate(self.data)

    def test_review_cannot_bypass_hold_or_mesh_failures(self):
        self.reject(('status',), 'released')
        self.reject(('production_release',), True)
        self.reject(('fixed_axis', 'production_release'), True)
        self.reject(('fixed_axis', 'virtual'), 1)
        self.reject(('fixed_axis', 'custom'), 1)
        self.reject(('fixed_axis', 'steps', 0, 'nx_minutes'), None, 0, -1)
        self.reject(('fixed_axis', 'steps', 0, 'unbound'), 1)
        self.reject(('fixed_axis', 'checks', 1, 'boundary_or_nonmanifold_edges'), 1)
        self.reject(('fixed_axis', 'checks', 0, 'offset_mm'), 0.06)
        self.reject(('fixed_axis', 'edge_validated'), False, ...)
        self.reject(('fixed_axis', 'edge_review'), None, ...)
        port = dict(feature_id='EXAMPLE', diameter_mm=2, clear_diameter_mm=1.8,
                    radial_margin_mm=0.1, passed=False)
        self.reject(('fixed_axis', 'passages'), [port])
        self.reject(('fixed_axis', 'galleries'), [dict(port, checked_mm=5)])

    def test_verified_probe_requires_complete_evidence(self):
        key = ('fixed_axis','edge_review')
        for field in ('raw', 'unresolved', 'oblique_checked', 'oblique_open', 'edge_probe', 'detail',
                      'guard_mm', 'segments', 'mesh_sha256', 'detail_sha256', 'samples_sha256'):
            self.reject(key + (field,), ...)
        self.reject(key + ('production_release',), True)
        self.reject(key + ('error',), 'incomplete')
        self.reject(key + ('oblique_ok',), False)
        self.reject(key + ('oblique_open',), [1])
        self.reject(key + ('edge_probe', 'passed'), False)
        self.reject(key + ('edge_probe', 'edges'), 0)
        self.reject(key + ('edge_probe', 'limit'), 0.3)
        self.reject(key + ('confirmed',), 0)
        self.reject(key + ('raw',), self.edge['unresolved'], self.edge['raw'][::-1])
        self.reject(key + ('raw', 0, 'stock'), -1, ...)
        self.reject(key + ('unresolved',), [], self.edge['raw'])
        self.reject(key + ('unresolved', 0, 'missing'), 1)
        self.reject(key + ('unresolved', 1, 'stock'), 1)
        self.reject(key + ('detail_sha256',), 'x')

    def test_failed_or_unrequested_probe_stays_distinguishable(self):
        self.fixed.update(simulation_clear=False, edge_validated=False, edge_review=None)
        self.validator.validate(self.data)
        self.reject(('fixed_axis', 'simulation_clear'), True)
        for scan in self.fixed['checks'] + [self.data['scan']]:
            scan.update(stock=0, missing=0)
        self.fixed['simulation_clear'] = True
        self.validator.validate(self.data)
        self.fixed.update(simulation_clear=False, edge_review=dict(
            scope='local probe segments only', confirmed=0, oblique_ok=False,
            production_release=False, error='synthetic incomplete probe'))
        self.validator.validate(self.data)
        self.reject(('fixed_axis', 'simulation_clear'), True)
        self.reject(('fixed_axis', 'edge_validated'), True)


if __name__ == '__main__':
    unittest.main()
