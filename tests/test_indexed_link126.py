"""Legacy multiview: P4 drill rows coexist with the separate P5 manifest."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from WorkbenchCoverage import audit
from WorkbenchMachine import Z, BACK
from WorkbenchMultiside import setups


def case(machine='4B', side=(1, 0, 0)):
    context = dict(machine=machine, allow_flip=True)
    fixtures = setups(context, side)
    for fixture in fixtures:
        fixture['guard_tag'] = 100 + fixture['station']
    p5 = dict(feature_id='land', kind='mv_land', level='P5', face_tags=[4])
    job = dict(axes=[Z, BACK, side], fixtures=fixtures, items=[p5],
               links={'land': ['mill']}, confirmed={'land': True})
    items, rows, motion = [p5], [], {}

    def drill(key, kind, tags, axis, names, types):
        front = axis == Z
        dims = dict(seed_face_tags=tags[:1])
        if front:
            dims['cone_face_tags'] = tags[1:]
        else:
            dims['access_axis'] = axis
        stages = [dict(subtype=t) for t in types]
        item = dict(feature_id=key, kind=kind, face_tags=tags, dimensions=dims,
                    level='P4', state='recipe', thread_data=[], stages=stages)
        items.append(item)
        segment = dict(face_tag=tags[0], axis=axis)
        row = dict(deepcopy(item), axis=axis, status='PATH', segments=[segment], native=[], thread=[])
        rows.append(row)
        for i, (name, stage) in enumerate(zip(names, stages), 1):
            cutting = stage['subtype'] == 'DRILLING'
            moves = dict(axis=axis, source='NX SingleMoves', return_verified=True)
            ev = dict(name=name, stage=deepcopy(stage), index=i, length=5., retained=True,
                      segment=dict(segment), motion_readback=moves,
                      native_feature=dict(face_tag=tags[0], type='NXHOLE' if cutting else 'NXHOLECENTER'),
                      adapter='hole_making/DRILLING' if cutting else 'hole_making/SPOT_DRILLING',
                      native_builder='HoleDrillingBuilder', axis=axis, setup_axis=axis,
                      guard_tag=101 if front else 102)
            motion[name] = dict(axis=axis, reached=True, clear=True, axis_match=True,
                                ptp_match=True, within_flute=True, single_moves=dict(moves))
            if front:
                ev['segment']['rim'] = tags[1]
            else:
                ev['segment']['backing'] = motion[name]['backing'] = BACK
            row['native'].append(dict(name=name, stage=deepcopy(stage), index=i,
                                      status='CHECKED', attempts=[ev]))

    drill('top', 'countersunk_through_bore', [1, 2], Z, ['pilot', 'rim'], ['DRILLING', 'COUNTERSINKING'])
    drill('radial', 'radial_through_bore', [3], side, ['spot', 'through'], ['SPOT_DRILLING', 'DRILLING'])
    if machine == '3':
        radial = items[-1]
        radial['level'] = 'P5'
        job['items'].append(radial)
        job['links']['radial'] = ['spot', 'through']
        job['confirmed']['radial'] = True
    fc = dict(total_faces=4, feature_faces=4, references=[], unassigned=[],
              records=[dict(id=v['feature_id'], kind=v['kind'], face_tags=list(v['face_tags'])) for v in items])
    plan = dict(analysis=dict(part_tag=11, body_tag=12, faces=[dict(tag=t) for t in range(1, 5)]),
                face_review=dict(body_tag=12, coverage=fc), process_lookup=dict(items=items, context=context))
    order = ['pilot', 'rim', 'mill', 'spot', 'through']
    state = dict(multiside=job, rows=rows, operations=order, final_verification='final',
                 final=dict(motion=dict(operations=motion)),
                 auxiliary=[dict(name='mill', feature='land', face_tags=[4], length=6., retained=True)])
    stations = [dict(ordinal=1, support=Z, operations=order[:2]),
                dict(ordinal=2, support=BACK, operations=order[2:])]
    if machine == '3':
        stations[1]['operations'] = ['mill']
        stations.append(dict(ordinal=3, support=side, operations=order[-2:]))
    info = dict(part_tag=11, operations=list(order), held=[], stations=stations,
                replay=dict(passed=list(order), pending=[], transient=[]))
    return plan, state, info


class IndexedLinkTests(unittest.TestCase):
    def check(self, data, expected):
        before = deepcopy(data)
        report = audit(*data)
        self.assertEqual(data, before)
        self.assertTrue(report['available'], report)
        self.assertFalse(report['production_release'])
        regions = {v['feature_id']: v for v in report['regions']}
        self.assertEqual({k for k, v in regions.items() if v['linked']}, set(expected))
        return regions, report

    def test_p4_direct_drills_and_p5_partition_coexist_without_confirmation(self):
        for machine, side in [('3', (1, 0, 0)), ('4A', (0, -1, 0)), ('4B', (1, 0, 0)), ('5', (-1, 0, 0))]:
            with self.subTest(machine=machine):
                regions, report = self.check(case(machine, side), {'land', 'top', 'radial'})
                self.assertEqual(regions['top']['operations'], ['pilot', 'rim'])
                self.assertEqual(regions['radial']['operations'], ['spot', 'through'])
                self.assertIsNone(regions['top']['region_confirmed'])
                self.assertIs(regions['radial']['region_confirmed'], True if machine == '3' else None)
                self.assertIn('部分区域缺双档确认或仍待核', report['issues'])

    def test_conflicting_or_incomplete_side_evidence_never_backfills(self):
        for error in ('order', 'partial', 'held', 'pending', 'wall', 'axis', 'guard', 'support', 'station',
                      'incompatible', 'motion', 'moves', 'stages', 'alias', 'explicit', 'confirmed', 'duplicate'):
            with self.subTest(error=error):
                p, s, i = case()
                job = s['multiside']
                row = s['rows'][1]
                ev = row['native'][1]['attempts'][0]
                if error == 'order':
                    for lst in [s['operations'], i['operations'], i['stations'][1]['operations']]:
                        lst[-2:] = ['through', 'spot']
                elif error == 'partial':
                    row['native'].pop()
                elif error == 'held':
                    i['held'].append('radial')
                elif error == 'pending':
                    i['replay']['transient'].append('through')
                elif error == 'wall':
                    ev['native_feature']['face_tag'] = 1
                elif error == 'axis':
                    ev['setup_axis'] = BACK
                elif error == 'guard':
                    job['fixtures'][1]['guard_tag'] = 700
                elif error == 'support':
                    ev['segment']['backing'] = Z
                elif error == 'station':
                    i['stations'][1]['operations'].remove('through')
                elif error == 'incompatible':
                    p['process_lookup']['context']['machine'] = '4A'
                elif error == 'motion':
                    s['final']['motion']['operations']['through']['ptp_match'] = False
                elif error == 'moves':
                    ev['motion_readback']['return_verified'] = False
                elif error == 'stages':
                    row['native'][0]['stage']['subtype'] = 'DRILLING'
                elif error == 'alias':
                    job['links']['land'].append('through')
                elif error == 'explicit':
                    job['links']['radial'] = []
                elif error == 'confirmed':
                    job['confirmed']['radial'] = True
                elif error == 'duplicate':
                    p['process_lookup']['items'].append(deepcopy(p['process_lookup']['items'][-1]))
                # A contradictory overall fixture layout invalidates both P4 links.
                expected = {'land'} if error in ('incompatible', 'guard') else {'land', 'top'}
                self.check((p, s, i), expected)

    def test_missing_p5_link_or_strategy_cannot_use_direct_fallback(self):
        p, s, i = case('3')
        del s['multiside']['links']['radial']
        self.check((p, s, i), {'land', 'top'})
        p, s, i = case()
        s['multiside']['strategy'] = 'prismatic'
        self.check((p, s, i), {'land'})

    def test_missing_countersink_rim_keeps_hole_unlinked(self):
        p, s, i = case()
        del s['rows'][0]['native'][1]['attempts'][0]['segment']['rim']
        self.check((p, s, i), {'land', 'radial'})

    def test_bound_hole_must_own_the_complete_face_set(self):
        p, s, i = case()
        bound = s['multiside']['bound_bores'] = {'1': 400, '2': 400, '3': 401}
        self.check((p, s, i), {'land', 'top', 'radial'})
        bound['2'] = 402
        self.check((p, s, i), {'land', 'radial'})
        bound['2'] = 401
        self.check((p, s, i), {'land'})


if __name__ == '__main__':
    unittest.main()
