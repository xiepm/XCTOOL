"""No NX session, no real part, and no production release in these checks."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'runtime'/'xc')]
import WorkbenchPreflight as pf
import WorkbenchCatalogCutters as catalogue


def example():
    r = dict(config=dict(spindle_rpm=3000., cut_feed=600., approach_feed=150.,
                         retract_feed=600., depth_per_cut=1., stepover=4.),
             process_lookup=dict(context={}), analysis=dict(faces=[{'tag': 1}]))
    job = dict(strategy='opposed', bulk=dict(rough='R', stepdown=4., allowance=.2),
               floors=[], large=[], shell_groups={}, bevels=[1], inside_bevels=[1],
               marking_floors=[2,3], sharp_marks=[3], flat=[])
    return r, job


def reference():
    t = catalogue.spec('08-00100-00020')
    return dict(name='SLOT', subtype='SLOTTING', kind='micro', tool=t['name'],
                tool_id=t['selected_id'], d=.2, fl=.4, length=45., flutes=2,
                rpm=50000., feed=40., stepdown=.01, stepover=.2)


class SyntheticPart:
    """Only the string-attribute interface used by the preview and final schedule."""
    def __init__(self, **attrs):
        self.attrs = attrs

    def GetStringUserAttribute(self, name, index):
        if index != -1:
            raise ValueError(index)
        return self.attrs[name]


class Preflight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = json.loads((ROOT/'schemas'/'xc_preflight.schema.json').read_bytes())
        Draft202012Validator.check_schema(schema)
        cls.validator = Draft202012Validator(schema)

    def check_report(self, result):
        self.validator.validate(json.loads(json.dumps(result, allow_nan=False)))
        items = result['items']
        checks = [i['assessment'] for i in items]
        self.assertEqual(result['summary'], dict(
            count=len(items), conditional=sum(i['conditional'] for i in items),
            errors=sum(bool(a['errors']) for a in checks),
            review=sum(bool(a['review']) and not a['errors'] for a in checks),
            references=sum(a['recommendation'] is not None for a in checks)))

    def test_example_and_invalid_release_or_evidence(self):
        report = json.loads((ROOT/'schemas'/'xc_preflight.example.json').read_bytes())
        self.check_report(report)
        record = report['items'][0]['record']
        self.assertEqual(pf.check(record), report)
        self.assertFalse(report['allowed'])
        self.assertEqual(report['summary']['errors'], 1)
        for path, value in [
                (('allowed',), 1), (('production_release',), True), (('simulation_only',), False),
                (('summary','conditional'), -1), (('items',0,'conditional'), False),
                (('items',0,'assessment','production_release'), True),
                (('items',0,'assessment','recommendation'), dict(code='TEST',rpm=1,feed_mm_min=[1,2]))]:
            with self.subTest(path=path):
                altered = deepcopy(report)
                section = altered
                for key in path[:-1]:
                    section = section[key]
                section[path[-1]] = value
                self.assertFalse(self.validator.is_valid(altered))
        for field in report:
            with self.subTest(missing=field):
                self.assertFalse(self.validator.is_valid({k:v for k,v in report.items() if k!=field}))

    def test_candidate_check_machine_caps_and_conditional_prismatic_rest(self):
        r, _ = example()
        r['process_lookup']['context']['material'] = 'S50C'
        face = dict(kind='closed_pocket', face_tags=[1], dimensions=dict(seed_face_tags=[1]))
        cuts = {f'D{d}-精':dict(name=f'D{d}-精', sourcekind='flat', teeth=2, selected_id=f'D{d}',
                              dimensions_mm=dict(D=d, FL=8., L=40., R=0.)) for d in (2,6)}
        job = dict(strategy='prismatic', axes=[[0,0,1]], items=[face], cuts=cuts)
        part = SyntheticPart(XC_MAX_RPM='2500', XC_MAX_FEED_MM_MIN='400', XC_HB='175')
        chain = [(dict(feature_id='A'), dict(name='DEMO_SPOT',stage=dict(subtype='SPOT_DRILLING')),
                  dict(name='SPOT',sourcekind='drill',teeth=2,selected_id='spot',point_angle=90.,
                       dimensions_mm=dict(D=4.,FL=5.,L=40.,R=0.)), dict(depth=.5,diameter=2.))]
        snapshot = deepcopy((r, job, chain))
        preview = pf.candidate_check(part, r, job)
        final = pf.candidate_check(part, r, job, chain)
        self.assertEqual((r, job, chain), snapshot)
        self.check_report(preview)
        self.check_report(final)
        self.assertEqual(preview['items'], final['items'][1:])
        self.assertEqual(final['summary'], dict(count=3,conditional=1,errors=3,review=0,references=0))
        self.assertFalse(final['allowed'])
        self.assertTrue(final['simulation_only'])
        self.assertFalse(final['production_release'])
        self.assertEqual([v['conditional'] for v in final['items']], [False,False,True])
        self.assertEqual(final['items'][0]['record']['kind'], 'spot')
        self.assertEqual(final['items'][2]['record']['name'], 'REST_LANDS')
        for item in final['items']:
            row = item['record']
            self.assertEqual((row['material'],row['hardness_hb']), ('S50C',175.))
            self.assertEqual((row['rpm'],row['feed']), (3000.,600.))
            self.assertEqual((row['rpm_max'],row['feed_max']), (2500.,400.))
            self.assertNotIn('hardness_hrc', row)
            self.assertIn('rpm 超过', ' '.join(item['assessment']['errors']))
            self.assertIn('feed 超过', ' '.join(item['assessment']['errors']))

    def test_candidate_invalid_attributes_remain_unresolved(self):
        r, job = example()
        part = SyntheticPart(XC_MAX_RPM='nan', XC_MAX_FEED_MM_MIN='600 mm/min', XC_HRC='inf')
        result = pf.candidate_check(part, r, job, [])
        self.check_report(result)
        for attr in part.attrs:
            self.assertIn(attr, ' '.join(result['review']))
        for item in result['items']:
            self.assertFalse({'rpm_max','feed_max','hardness_hrc'} & item['record'].keys())
        self.assertEqual(result['summary']['errors'], 3)
        self.assertEqual(result['summary']['references'], 0)

    def test_conditional_micro_tools_without_material(self):
        r, job = example()
        initial = deepcopy((r, job))
        result = pf.plan(r, job)
        self.check_report(result)
        self.assertEqual((r, job), initial)
        self.assertEqual(result['summary']['count'], 9)
        self.assertEqual(result['summary']['conditional'], 4)
        self.assertEqual(result['summary']['errors'], 3)
        self.assertFalse(result['allowed'])
        self.assertTrue(result['simulation_only'])
        self.assertFalse(result['production_release'])
        bad = {v['record']['name']:v for v in result['items'] if v['assessment']['errors']}
        self.assertEqual(set(bad), {'REST_CORNER', 'REST_MARK', 'REST_SHARP'})
        for key, d, ap in [('REST_CORNER', .3, .025), ('REST_MARK', .2, .08), ('REST_SHARP', .1, .04)]:
            item = bad[key]
            self.assertTrue(item['conditional'])
            row, assessment = item['record'], item['assessment']
            self.assertEqual((row['d'],row['rpm'],row['feed']), (d,3000,600))
            self.assertAlmostEqual(row['stepdown'], ap)
            self.assertNotIn('stickout', row)
            self.assertAlmostEqual(assessment['derived']['fz_mm_tooth'], .1)
            self.assertIsNone(assessment['recommendation'])
            self.assertIn('超出已核对照', ' '.join(assessment['errors']))
        json.dumps(result, allow_nan=False)

    def test_current_material_and_explicit_machine_limits_are_not_overridden(self):
        t = reference()
        before = deepcopy(t)
        r = pf.check(t, material='S50C')
        self.check_report(r)
        self.assertEqual(r['summary']['references'], 1)
        self.assertEqual(t, before)
        self.assertFalse(r['production_release'])
        t.update(material='S50C', ramp_deg=1., engage_feed=160., rpm_max=20000.)
        constraints = dict(rpm_max=35000., feed_max=100., tools={
            t['tool_id']:dict(tool_rpm_max=25000., ramp_max=.75, verified=True,
                              stickout=14., reach=.3)})
        snapshot = deepcopy((t,constraints))
        report = pf.check(t, material='SUS304', machine=constraints)
        self.assertEqual((t,constraints), snapshot)
        messages = ' '.join(report['errors'])
        for expected in ('材料不一致','约束来源冲突','rpm_max','engage_feed','tool_rpm_max','ramp_max'):
            self.assertIn(expected, messages)
        self.assertEqual(report['items'][0]['record']['rpm_max'], 20000.)
        self.assertEqual(report['items'][0]['record']['stickout'], 14.)
        self.assertIsNone(report['items'][0]['assessment']['recommendation'])
        self.assertEqual(report['items'][0]['record']['rpm'], 50000.)

    def test_invalid_or_absent_production_evidence(self):
        for mode in (False, None, 'false', 1):
            report = pf.check(reference(), simulation=mode, material='S50C')
            self.check_report(report)
            self.assertFalse(report['allowed'])
            self.assertFalse(report['production_release'])
            self.assertTrue(report['errors'])
        self.assertTrue(pf.check([])['review'])
        t = dict(reference(), rpm=float('nan'), tool_id='virtual:1')
        result = pf.check(t, machine=dict(tools={'virtual:1':dict(verified=True,tool_rpm_max=-1)}))
        self.check_report(result)
        self.assertIn('未核实现场实刀', ' '.join(result['review']))
        self.assertIn('无效的上限', ' '.join(result['errors']))
        json.dumps(result, allow_nan=False)
        with self.assertRaises(ValueError):
            pf.check(t, machine=dict(tools=[]))

    def test_empty_missing_or_ambiguous_operation_never_authorized(self):
        for items in ([], [dict(reference(), name='  ')],
                      [reference(), dict(reference(), name=' slot ')],
                      [{k:v for k,v in reference().items() if k!='name'}]):
            with self.subTest(items=items):
                report = pf.check(items, material='S50C')
                self.check_report(report)
                self.assertFalse(report['allowed'])
                self.assertTrue(report['errors'])
                altered = dict(report, allowed=True, errors=[])
                self.assertFalse(self.validator.is_valid(altered))
        valid = pf.check(reference(), material='S50C')
        self.assertTrue(valid['allowed'])
        self.check_report(valid)
        valid['items'][0]['assessment'].update(errors=['冲突'], recommendation=None)
        self.assertFalse(self.validator.is_valid(valid))

    def test_partial_preview_cannot_be_approved_by_rate_substitution(self):
        from unittest.mock import patch
        r,job=example()
        job['holes']=[{}]
        with patch.object(pf,'_preview_holes',side_effect=ValueError('unbound')):
            report = pf.candidate_check(SyntheticPart(),r,job)
        self.check_report(report)
        self.assertTrue(report['items'])
        self.assertFalse(report['allowed'])
        self.assertIn('预览未能绑定全部钻孔候选', ' '.join(report['errors']))
        self.assertFalse(any('micro_trial' in i for i in report['items']))

    def test_incompatible_reference_is_not_rescaled(self):
        t = dict(reference(), rpm=25000., feed=20.)
        result = pf.check(t, material='S50C', machine=dict(rpm_max=30000., feed_max=500.))
        self.assertFalse(result['errors'])
        self.assertIn('厂商参考条件超出 rpm_max', ' '.join(result['review']))
        self.assertEqual(result['summary']['references'], 0)
        self.assertEqual(result['items'][0]['record']['rpm'], 25000.)
        self.assertEqual(result['items'][0]['record']['feed'], 20.)
        self.assertIsNone(result['items'][0]['assessment']['recommendation'])

    def test_replayed_side_and_rear_axes(self):
        r, _ = example()
        job = dict(strategy='channel', axes=[[0,0,1],[0,-1,0],[0,1,0]],
                   rear=[0,-1,0], side=[0,1,0], rear_faces=[4],
                   items=[], large=[], shell=[], top=[1])
        result = pf.plan(r, job, [])
        self.assertEqual([i['record']['name'] for i in result['items']],
                         ['SRC_FRONT','SRC_BACK','SRC_SIDE'])
        self.assertIsInstance(job['rear'], list)

    def test_fixture_numbers_follow_support_changes_and_not_axis_count(self):
        r,_=example()
        z,y,x=(0,0,1),(0,1,0),(1,0,0)
        axes=[z,y,x]
        job=dict(strategy='channel',axes=axes,rear=y,side=x,rear_faces=[4],
                 items=[],large=[],shell=[],top=[1])
        for supports,ordinals in [([z,z,y],[1,1,2]),([z,y,z],[1,2,3])]:
            job['fixtures']=[dict(axis=list(axis),support=list(plate),station=n)
                             for axis,plate,n in zip(axes,supports,ordinals)]
            snapshot=deepcopy(job)
            groups={}
            pre=pf.candidate_check(None,r,job,[],preview=groups)
            self.check_report(pre)
            self.assertEqual(job,snapshot)
            self.assertEqual(list(groups),axes)
            expanded=pf.candidate_rows(groups,pre)
            self.assertEqual(list(expanded),list(groups))
            for pos,key in enumerate(('SRC_FRONT','SRC_BACK','SRC_SIDE')):
                self.assertIn(key,pf.frame_rows(expanded,pos,axes[pos])[0][1])
            for bad in (0,1,2.5,True,'3',4):
                job['fixtures'][-1]['station']=bad
                with self.assertRaisesRegex(ValueError,'编号'):
                    pf.plan(r,job,[])

    def test_reject_inconsistent_fixture_order_or_ambiguous_original_ids(self):
        r,job=example()
        z,b=(0,0,1),(0,0,-1)
        job.update(axes=[z,b,z],fixtures=[dict(axis=v,support=v,station=i)
                                          for i,v in enumerate([z,b,z],1)])
        groups={}
        # Repeated axes are rejected before the normal builder can emit IDs.
        with self.assertRaisesRegex(ValueError,'加工方向缺失或分配到多个工位'):
            pf.plan(r,job,[],preview=groups)
        self.assertFalse(groups)
        # Exercise the independent duplicate-ID guard even with unique axes.
        from unittest.mock import patch
        def duplicate(job,axis,mill,*args):
            mill('SRC_FRONT',job['bulk']['rough'])
        with patch('WorkbenchIndexed.regions',side_effect=duplicate):
            unique=dict(job,axes=[z,b],fixtures=job['fixtures'][:2])
            with self.assertRaisesRegex(ValueError,'编号重复'):
                pf.plan(r,unique,[],preview=groups)
        self.assertFalse(groups)
        job['fixtures'][2]['station']=1
        with self.assertRaisesRegex(ValueError,'编号'):
            pf.plan(r,job,[])
        job['fixtures'][1]['axis']=z
        with self.assertRaisesRegex(ValueError,'刀轴顺序'):
            pf.plan(r,job,[])
        job['fixtures'].pop()
        with self.assertRaisesRegex(ValueError,'数量'):
            pf.plan(r,job,[])

    def test_shoulder_depth_and_bound_assembly(self):
        r, _ = example()
        r['config'].update(rpm_max=2500., feed_max=550.)
        job = dict(port_routes={'A':dict(seat_plan=dict(pattern='Spiral',layer_limit_mm=.45))})
        tool = dict(name='MILL', sourcekind='flat', teeth=4, selected_id='cutter',
                    dimensions_mm=dict(D=4.,FL=8.,L=48.,R=0.))
        chain = [(dict(feature_id='A'), dict(stage=dict(subtype='HOLE_MILLING'),name='SEAT'),
                  tool, dict(depth=5., diameter=8.))]
        pre = deepcopy((r,job,chain))
        result = pf.plan(r, job, chain, machine=dict(rpm_max=4000.,tools={
            'another':dict(verified=True,stickout=22.)}))
        self.assertEqual((r,job,chain), pre)
        row = result['items'][0]['record']
        self.assertEqual((row['stepdown'],row['depth'],row['hole_diameter']), (.45,5.,8.))
        self.assertNotIn('stickout', row)
        self.assertIn('rpm 超过', ' '.join(result['errors']))
        self.assertIn('feed 超过', ' '.join(result['errors']))

    def test_explicit_trial_rates_do_not_leak_into_rear_bore(self):
        r, job = example()
        t = dict(name='D2-精', sourcekind='flat', teeth=2, selected_id='test',
                 dimensions_mm=dict(D=2.,FL=11.,L=48.,R=0.))
        job.update(cuts={t['name']:t}, marking_floors=[], sharp_marks=[],
                   inside_bevels=[], bevels=[],
                   trial_rates={t['name']:dict(spindle_rpm=9000., cut_feed=1000.,
                                               approach_feed=250., retract_feed=1000.)},
                   flat=[dict(face_tags=[7], dimensions=dict(diameter_mm=3.,depth_mm=2.))])
        rows = {x['record']['name']:x['record'] for x in pf.plan(r,job,[])['items']}
        land, rear = rows['REST_LANDS'], rows['REST_FLAT_01']
        self.assertTrue(land['trial_rates'])
        self.assertEqual((land['rpm'],land['feed'],land['approach_feed']), (9000.,1000.,1000.))
        self.assertEqual((land['stepdown'],land['stepover']), (1.5,1.))
        self.assertNotIn('trial_rates', rear)
        self.assertEqual((rear['rpm'],rear['feed'],rear['depth']), (3000.,600.,2.))


if __name__ == '__main__':
    unittest.main()
