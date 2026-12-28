"""Synthetic archived receipts. No NX, operator folders, or production release."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import template_evidence as te


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / 'one'
        self.folder.mkdir()
        self.key = 'a' * 64, 42, 'b' * 64
        self.fields = dict(name='Drill', template='A', subtype='B', tool_name='D7', process_type='12')
        self.item = dict(path='A.csv', table='A', block=30, family='Hole', condition='Through',
                         fields=self.fields, target=('A', 'B'), native=dict(sha256='c' * 64, builder='Builder'))
        self.catalog = {self.key: self.item}
        self.src = dict(csv_sha256=self.key[0], line=42, row_sha256=self.key[2], nx_subtype=True,
                        native_sha256='c' * 64, template='A', subtype='B', title='Drill', tool='D7',
                        parameter_source=dict(self.fields), process_type='12', nx_builder='Builder', unique_tool=True)
        self.match = dict(state='csv', source=dict(sha256=self.key[0], line=30), feature_id='H1',
                          stages=[dict(self.src)])
        self.plan = dict(process_lookup=dict(items=[self.match]), analysis=dict(body_tag=7, faces=[dict(tag=8)]))
        self.save('plan.json', self.plan)
        cls = self.save('CV01.cls', b'example')
        gouge = dict(completed=True, native_status='Checked', gouges=0, holder_collisions=0,
                     diagnostics=dict(execution_observed=True, codes=[]),
                     check_scope=dict(holder_requested=True, parametric_tool=True))
        self.step = dict(source=self.src, feature='H1', name='CV01', retained=True, length=8.0,
                         builder='Builder', actual=dict(cut_feed=120, spindle_rpm=1000), tool='tool:1',
                         clsf_sha256=cls, gouge=gouge)
        self.clean = dict(stock=0, missing=0, boundary_or_nonmanifold_edges=0)
        mesh = self.save('original/final_ipw.json', b'IPW')
        scan = dict(self.clean, mesh_sha256=mesh, faces={'8': dict(count=4)}, offset_mm=.2, quality_pass=False)
        end = dict(status='MESH_GENERATED', clsf_sha256=self.save('original.cls', b'final'),
                   motion=dict(unresolved=[], operations=dict(CV01=dict(clear=True))),
                   mesh=dict(file_sha256=mesh), residual=scan)
        self.state = dict(operations=['CV01'], rows=[], csv_frame=dict(steps=[self.step], planned=1),
                          final_verification='original', original=end)
        self.q = dict(verified=True, passed=True, source='CV01', matched=True, gouge=gouge, path_unchanged=True,
                      part_tags=[7], guard_tags=[9], original_clsf=cls, source_sha256=cls, after_sha256=cls,
                      allowances=dict(PartStock=0., FloorStock=0., WallStock=0., CheckStock=0.))
        self.info = dict(operations=['CV01'], scan=self.clean, warnings={}, production_release=False,
                         replay=dict(passed=['CV01'], pending=[], transient=[]), held=[], pending=[], unresolved=[],
                         report_sha256=self.save('report.html', b'example report'))
        self.sync()

    def save(self, name, data):
        path = self.folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return te.digest(path)

    def sync(self):
        self.save('stages.json', self.state)
        self.info['replay']['sha256'] = self.save('current_full/checks.json',
                                                  dict(expected=['CV01'], checks=dict(CV01=self.q)))
        self.save('current.json', self.info)

    def result(self):
        return te.audit(self.folder, self.catalog)[0][self.key]

    def test_catalog_matches_disk(self):
        catalog = te.inventory()
        self.assertEqual(len(catalog), 5273)
        self.assertEqual(len({k[0] for k in catalog}), 40)
        self.assertTrue(all((ROOT / d['path']).is_file() for d in catalog.values()))

    def test_lookup_requires_file_line_row_and_feature(self):
        self.assertEqual(te.matches(self.plan, self.catalog), {(self.key, 'H1')})
        for k, v in [('csv_sha256', 'x' * 64), ('line', 43), ('line', 42.0), ('row_sha256', 'c' * 64)]:
            with patch.dict(self.match['stages'][0], {k: v}):
                self.assertEqual(te.matches(self.plan, self.catalog), set())
        for change in [dict(state='recipe'), dict(feature_id=''), dict(source=dict(sha256=self.key[0], line=29))]:
            with patch.dict(self.match, change):
                self.assertEqual(te.matches(self.plan, self.catalog), set())
        self.step['feature'] = 'H2'
        self.sync()
        self.assertEqual(self.result()['level'], 2)

    def test_generation_replay_batch_and_additional_sampling(self):
        self.assertEqual(self.result()['level'], 5)
        self.save('original/fine.json', self.state['original']['residual'])
        self.assertEqual(self.result()['level'], 4)
        self.save('original/fine.json', dict(self.state['original']['residual'], offset_mm=.05))
        self.assertEqual(self.result()['level'], 6)
        self.save('original/fine.json', dict(self.state['original']['residual'], missing=1))
        self.assertEqual(self.result()['level'], 4)
        self.save('current_full/checks.json', {})
        self.assertEqual(self.result()['level'], 3)
        self.save('CV01.cls', b'changed')
        self.assertEqual(self.result()['level'], 2)
        (self.folder / 'stages.json').unlink()
        self.assertEqual(self.result()['level'], 1)

    def _wall_chain(self):
        """Isolate the audit/journal boundary. The NX geometry reader is tested separately."""
        parents = ['CV_01_01', 'CV_01_02', 'CV_01_03']
        rest = 'REST_BORE_01'
        order = parents + [rest]
        steps, checks = [], {}
        self.catalog.clear()
        for i, name in enumerate(order):
            cls = self.save(name+'.cls', name.encode())
            proof = dict(self.q, source=name, source_sha256=cls, after_sha256=cls, original_clsf=cls,
                         verification_sha256=cls, returned_sha256=cls, production_release=False)
            checks[name] = proof
            if name == rest:
                for d in ('csv_full', 'current_full'):
                    for suffix in ('source', 'verification', 'returned'):
                        self.save(f'{d}/{name}_{suffix}.cls', name.encode())
                self.save(f'current_full/{name}_after.cls', name.encode())
                child = dict(self.step, name=name, clsf_sha256=cls, full=proof,
                             derived_from=parents[-1], parent_clsf_sha256=steps[-1]['clsf_sha256'])
                del child['source']
                continue
            src = dict(self.src, line=42+i, row_sha256=str(i)*64)
            self.catalog[te.identity(src)] = self.item
            steps.append(dict(self.step, source=src, name=name, clsf_sha256=cls, full=proof))
        self.match['stages'] = [s['source'] for s in steps]
        self.save('plan.json', self.plan)
        cleanup = dict(self.state['original'], clsf_sha256=self.save('cleanup.cls', b'4 paths'),
                       motion=dict(unresolved=[], operations={n:dict(clear=True) for n in order}))
        self.save('cleanup/final_ipw.json', b'IPW')
        self.save('cleanup/fine.json', dict(cleanup['residual'], offset_mm=.06))
        self.state.update(original_operations=parents, operations=order, csv_frame=dict(steps=steps, planned=3),
                          auxiliary=[child], final_verification='cleanup', cleanup=cleanup)
        self.save('stages.json', self.state)
        self.info['operations'] = order
        sha = self.save('current_full/checks.json', dict(expected=order, checks=checks))
        self.info['replay'].update(passed=order, sha256=sha)
        self.save('current.json', self.info)
        return dict(plan=self.plan, state=self.state, info=self.info, csv={e['name']:e for e in steps},
                    entries={e['name']:e for e in steps+[child]})

    def test_bore_finish_is_auxiliary_and_must_pass_independent_readback(self):
        import WorkbenchDatum as datum
        refs = self._wall_chain()
        with patch.object(datum, '_read_recalculation', return_value=refs) as readback:
            rows, outside, _ = te.audit(self.folder, self.catalog)
            readback.assert_called_once_with(self.folder.resolve())
            self.assertEqual(len(rows), 3)
            self.assertEqual([v['level'] for v in rows.values()], [6]*3)
            self.assertEqual(rows[next(k for k in rows if k[1] == 44)]['derived'], 'REST_BORE_01')
            self.assertEqual([r[1:4] for r in outside], [['REST_BORE_01', '派生精修', 'CV_01_03']])
            for name in ('cleanup/fine.json', 'csv_full/REST_BORE_01_verification.cls',
                         'current_full/REST_BORE_01_returned.cls', 'current_full/REST_BORE_01_after.cls'):
                with self.subTest(missing=name):
                    file = self.folder / name
                    old = file.read_bytes()
                    file.unlink()
                    rows, _, _ = te.audit(self.folder, self.catalog)
                    self.assertEqual([v['level'] for v in rows.values()], [4]*3)
                    file.write_bytes(old)
            readback.side_effect = ValueError('孔壁整圆或 IPW 五层截面复验不一致')
            rows, _, reason = te.audit(self.folder, self.catalog)
            self.assertIn('五层截面', reason)
            self.assertEqual([v['level'] for v in rows.values()], [4]*3)

    def test_bore_finish_rejects_modules_from_an_old_kit(self):
        import WorkbenchDatum as datum
        refs = self._wall_chain()
        with patch.object(datum, '_read_recalculation', return_value=refs) as readback:
            with patch.object(te.current, '__file__', str(self.root/'other'/'WorkbenchCurrent.py')):
                rows, _, reason = te.audit(self.folder, self.catalog)
                self.assertIn('不属于本版', reason)
                self.assertEqual([v['level'] for v in rows.values()], [4]*3)
            with patch.dict(sys.modules, WorkbenchBoreFinish=None):
                rows, _, reason = te.audit(self.folder, self.catalog)
                self.assertIn('无法复核', reason)
                self.assertEqual([v['level'] for v in rows.values()], [4]*3)
            readback.assert_not_called()

    def test_zlevel_slot_uses_hashed_endpoint_not_tool_compensation(self):
        import WorkbenchCsvSlot as slot
        catalog = te.inventory()
        key = slot.TABLE, 213, slot.HASHES[213]
        item = catalog[key]
        fields = item['fields']
        src = dict(self.src, csv_sha256=key[0], line=key[1], row_sha256=key[2],
                   native_sha256=slot.PRT, nx_builder='ZLevelMillingBuilder',
                   title=fields['name'], template=fields['template'], subtype=fields['subtype'],
                   tool=fields['tool_name'], process_type='303', parameter_source=fields)
        values = dict(spindle_rpm=9000., cut_feed=2600., side_stock=.1, floor_stock=.1, depth_per_cut=.35)
        actual = dict(values, distance=.35, per_minute=True, spindle_enabled=True, change=False,
                      zoffset=0., range_type='1')
        self.step.update(source=src, builder=src['nx_builder'], tool=slot.uid(src), actual=actual,
                         geom_tags=[8,9,10,11], writes=dict(values, bottom_offset=2.),
                         consumer=dict(label=fields['tool_parameters'], values=values))
        self.match.update(stages=[src], face_tags=self.step['geom_tags'])
        self.plan['analysis']['bounds'] = [-12., -9., 3., 12., 9., 10.]
        self.save('plan.json', self.plan)
        self.state['tools'] = [dict(name='D6C', source_id=self.step['tool'], parameters=dict(
            TlDiameterBuilder=6., TlCor1RadBuilder=0., TlHeightBuilder=75.))]
        text = ('TOOL PATH/CV01,TOOL,D6C\nTLDATA/MILL,6,0,75,0,0\nMSYS/0,0,0,1,0,0,0,1,0\n'
                '$$ centerline data\nGOTO/1,2,10,0,0,1\nGOTO/1,2,1\nEND-OF-PATH\n')

        def bind(data):
            sha = self.save('CV01.cls', data.encode())
            self.step.update(clsf_sha256=sha, full=dict(self.q, source_sha256=sha))
            self.sync()
            te.binding(self.folder, self.step, item, {'CV01': 1})

        # Isolate the level/CLSF checks. Full slot topology is tested in WorkbenchNetFrameTests.
        with patch.object(slot, 'validate_volume', return_value=True):
            bind(text)
            self.assertNotIn('bottom_offset', self.step['actual'])
            for old, new in [('1,2,1\n', '1,2,1.1\n'), ('1,2,1\n', '1,2,0.9\n'),
                             ('1,2,1\n', '1,2,nan\n'), ('MSYS/0', 'MSYS/1'),
                             ('TOOL,D6C', 'TOOL,D7C'), ('0,0,1\nGOTO', '0,1,0\nGOTO')]:
                with self.subTest(change=new), self.assertRaises(ValueError):
                    bind(text.replace(old, new))
            with patch.dict(actual, zoffset=2.), self.assertRaises(ValueError):
                bind(text)
            with patch.dict(self.step['writes'], bottom_offset=1.), self.assertRaises(ValueError):
                bind(text)
        with patch.object(slot, 'validate_volume', return_value=False), self.assertRaises(ValueError):
            bind(text)

    def test_notch_level_needs_the_seven_walls_source_and_actual_cl(self):
        import WorkbenchCsvNotch as notch
        import WorkbenchCsvChamfer as ch
        table = sorted((k, v) for k, v in te.inventory().items() if k[0] == notch.HASH)
        stages = []
        for (h, line, digest), item in table:
            f = item['fields']
            stages.append(dict(self.src, csv_sha256=h, line=line, row_sha256=digest,
                               native_sha256=item['native']['sha256'], nx_builder=item['native']['builder'],
                               title=f['name'], template=item['target'][0], subtype=item['target'][1],
                               tool=f['tool_name'], process_type=f['process_type'], parameter_source=f))
        src = stages[1]
        spec = dict(top=8, walls=list(range(10, 17)))
        self.match.update(stages=stages, feature_id='EXTERIOR', kind='exterior', level='P1',
                          source=dict(sha256=notch.HASH, line=26), dimensions=dict(seed_face_tags=[8]))
        self.plan.update(workbench_binding=dict(resources=dict(tool_library=dict(sha256=ch.LIB))))
        self.plan['analysis'].update(bounds=[-72., -50., 3., 72., 50., 21.])
        self.save('plan.json', self.plan)
        key = ch.LIB + ':24:11086'
        feed = dict(spindle_rpm=8000., cut_feed=2500.)
        actual = dict(feed, zoffset_toggle=False, zoffset=0., ref_diameter=10., ref_id=key,
                      range_mode=1, floor_stock=.02, part_stock=0., level_step=.3)
        writes = dict(zoffset_toggle=False, cut_level_bottom_offset=.2, ref_id=key)
        self.step.update(source=src, feature='EXTERIOR', builder=src['nx_builder'], tool=ch.uid(src),
                         actual=actual, geom_tags=list(spec['walls']), writes=writes, prior=feed)
        self.state['tools'] = [dict(name='D4', source_id=self.step['tool'], parameters=dict(
            TlDiameterBuilder=4., TlCor1RadBuilder=0., TlHeightBuilder=75.))]
        text = ('TOOL PATH/CV01,TOOL,D4\nTLDATA/MILL,4,0,75,0,0\nMSYS/0,0,0,1,0,0,0,1,0\n'
                '$$ centerline data\nGOTO/1,2,10,0,0,1\nGOTO/1,2,3.2\nEND-OF-PATH\n')

        def bind(data):
            sha = self.save('CV01.cls', data.encode())
            self.step.update(clsf_sha256=sha, full=dict(self.q, source_sha256=sha))
            self.sync()
            te.binding(self.folder, self.step, table[1][1], {'CV01': 1})

        with patch.object(notch, 'model', return_value=spec):
            bind(text)
            self.assertNotIn('cut_level_bottom_offset', actual)
            for old, new in [('3.2', '3.0'), ('3.2', '3.201'), ('3.2', 'nan'), ('MSYS/0', 'MSYS/1'),
                             ('TOOL,D4', 'TOOL,D6'), ('0,0,1\nGOTO', '0,1,0\nGOTO')]:
                with self.subTest(change=new), self.assertRaises(ValueError):
                    bind(text.replace(old, new))
            for row, delta in ((actual, dict(ref_diameter=6.)), (actual, dict(cut_level_bottom_offset=.4)),
                               (writes, dict(cut_level_bottom_offset=.3)), (self.step, dict(geom_tags=[10])),
                               (actual, dict(zoffset=.2)), (self.q, dict(part_tags=[8]))):
                with self.subTest(delta=delta), patch.dict(row, delta), self.assertRaises(ValueError):
                    bind(text)

    def test_unrelated_builder_cannot_skip_unread_offset(self):
        self.step['writes'] = dict(bottom_offset=2.)
        self.sync()
        self.assertEqual(self.result()['level'], 2)

    def test_copy_ipw_requires_same_samples_complete_motion_and_mesh(self):
        sha = self.save('review/final_ipw.json', b'mesh')
        material = dict(status='MESH_GENERATED', production_release=False, mesh=dict(file_sha256=sha),
                        operations=[dict(name='CV01', status='GENERATED')], profile=dict(ipw=dict(needle_count=3200)))
        scan = dict(self.clean, sample_count=3, mesh_sha256=sha, offset_mm=.35,
                    faces={'8': dict(count=3, stock=[], missing=[])})

        def inspect():
            self.save('review/material.json', material)
            self.save('review/comparison.json', scan)
            return te._copy_ipw(self.folder/'review', ['CV01'], {'8':3}, .35)

        self.assertEqual(inspect(), (sha, 3200))
        for delta in (dict(missing=1), dict(stock=1), dict(boundary_or_nonmanifold_edges=2),
                      dict(mesh_sha256='changed'), dict(offset_mm=.36), dict(sample_count=4),
                      dict(faces={'8': dict(count=3, stock=[0], missing=[])})):
            with self.subTest(delta=delta), patch.dict(scan, delta), self.assertRaises(ValueError):
                inspect()
        with patch.dict(material['operations'][0], status='PENDING'), self.assertRaises(ValueError):
            inspect()

    def test_copy_requires_unchanged_verification_and_returned_cls(self):
        proof = dict(self.q, production_release=False)
        for k in ('source', 'verification', 'returned'):
            text = b'example' if k=='source' else k.encode()
            proof[k+'_sha256'] = self.save('review/CV01_'+k+'.cls', text)
        te._copy_checks(self.folder/'review', self.step, proof)
        self.save('review/CV01_returned.cls', b'not the same')
        with self.assertRaises(ValueError):
            te._copy_checks(self.folder/'review', self.step, proof)

    def test_copy_does_not_change_current_levels_or_double_count(self):
        output = self.root/'out'
        proof = dict(keys=[self.key], names=['CV01'], original='A', repeated='B', samples=14,
                     offset=.35, receipt='R', part='P')
        self.info['warnings']['CV01'] = ['review']
        self.sync()
        with patch.object(te, 'inventory', return_value=self.catalog), patch.object(te, 'reopened_rear', return_value=proof):
            _, counts = te.export([self.folder], output, rear_copies=[self.folder, self.folder])
        self.assertEqual(counts[te.LEVELS[4]], 1)
        self.assertEqual(counts[te.LEVELS[5]], 0)
        self.assertEqual(counts[te.LEVELS[6]], 0)
        with (output/'reopened.csv').open(encoding='utf-8-sig') as f:
            row, = csv.DictReader(f)
        self.assertEqual(row['line'], '42')
        self.assertEqual(te.rear_report([self.folder], output, self.catalog), 0)

    def test_no_execution_for_unbound_or_derived_operations(self):
        self.state['csv_frame']['steps'] = []
        self.state['auxiliary'] = [dict(self.step, derived_from='CV00')]
        self.sync()
        rows, outside, _ = te.audit(self.folder, self.catalog)
        self.assertEqual(rows[self.key]['level'], 1)
        self.assertEqual(outside[0][3], 'CV00')

    def test_redirect_is_recorded_without_original_credit(self):
        self.src['template'] = 'New'
        self.item['target'] = ('New', 'B')
        self.sync()
        self.assertTrue(self.result()['redirect'])
        self.assertEqual(self.result()['level'], 2)

    def test_ambiguous_or_unretained_not_generated(self):
        for change in [dict(length=0), dict(retained=False), dict(tool=''), dict(builder='Other'),
                       dict(writes=dict(cut_feed=121)), dict(rolled_back=True),
                       dict(native_builder='Other'), dict(actual={}), dict(name='../CV01')]:
            with patch.dict(self.step, change):
                self.sync()
                self.assertEqual(self.result()['level'], 2)
        self.state['csv_frame']['steps'].append(self.step)
        self.sync()
        self.assertEqual(self.result()['level'], 2)

    def test_unclear_simulation_or_changed_replay_cannot_pass(self):
        for change in [dict(warnings={'CV01': ['review']}), dict(scan=dict(self.clean, stock=1))]:
            with patch.dict(self.info, change):
                self.sync()
                self.assertEqual(self.result()['level'], 4)
        for change in [dict(verified=False), dict(path_unchanged=False), dict(part_tags=[99]),
                       dict(after_sha256='x' * 64), dict(gouge=dict(self.q['gouge'], holder_collisions=1))]:
            with patch.dict(self.q, change):
                self.sync()
                self.assertEqual(self.result()['level'], 3)

    def test_export_deduplicates_folder_and_keeps_unchecked_rows(self):
        self.catalog[('d' * 64, 42, self.key[2])] = dict(self.item, table='D', path='D.csv')
        output = self.root / 'out'
        with patch.object(te, 'inventory', return_value=self.catalog):
            runs, counts = te.export([self.folder, self.root], output)
        self.assertEqual(sum(counts.values()), 2)
        self.assertEqual(sum(runs.values()), 1)
        with (output / 'operations.csv').open(encoding='utf-8-sig') as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[1][12], te.LEVELS[5])
        self.assertEqual(rows[2][12], te.LEVELS[0])
        self.assertEqual(len(rows[1]), len(rows[0]))
        self.assertIn('#AAAAAAAA-L42', rows[1][-3])
        self.assertIn('#DDDDDDDD-L42', rows[2][-3])
        self.assertEqual(rows[1][-1], '')  # No station evidence in this legacy run.

    def test_coupon_match_never_supplies_an_execution(self):
        path = self.root / 'lookup.csv'
        self.match['state'] = 'recipe'
        self.save('plan.json', self.plan)
        (self.folder / 'stages.json').unlink()
        columns = ['digest', 'operation_line', 'row_sha256', 'table', 'block', 'operation', 'tool',
                   'case', 'observed', 'match']
        for status, level in [('matched', 1), ('selected', 0), ('dimension_candidate', 0), ('unmatched', 0)]:
            with path.open('w', encoding='utf-8', newline='') as f:
                writer = csv.writer(f)
                writer.writerow(columns)
                writer.writerow([*self.key, 'A', 30, 'Drill', 'D7', 'case_1', 'test', status])
            with patch.object(te, 'inventory', return_value=self.catalog):
                _, counts = te.export([self.folder], self.root / 'out', path)
            self.assertEqual(counts[te.LEVELS[level]], 1)
        with self.assertRaises(ValueError):
            te.coupon_lookups(path, {})

    def test_receipt_path_requires_unchanged_group_order_and_named_clsf(self):
        keys = ['CV01', 'REST_BORE_01']
        before = b'TOOL PATH/CV01,TOOL,D7\nTOOL PATH/REST_BORE_01,TOOL,D5\n'
        labels = dict(zip(keys, ['DRILL（钻孔）', 'REST（补铣）']))
        named = before
        for key, label in labels.items():
            named = named.replace(key.encode(), label.encode('gb18030'))
        self.save('before_labels.cls', before)
        info = dict(labels=labels, operations=keys, label_encoding='gb18030',
                    stages_sha256=self.save('stages.json', dict(operations=keys)),
                    named_cls_sha256=self.save('named.cls', named),
                    program=dict(id='P', label='PROGRAM（加工程序）'),
                    stations=[dict(id='A', label='FRONT（正面装夹）', ordinal=1, operations=keys[:1]),
                              dict(id='B', label='BACK（反面装夹）', ordinal=2, operations=keys[1:])])
        self.save('current.json', info)
        self.assertEqual(te.receipt_names(self.folder)[keys[1]],
                         'PROGRAM（加工程序） / BACK（反面装夹） / REST（补铣） [REST_BORE_01]')
        info['stations'].reverse()
        self.save('current.json', info)
        with self.assertRaises(ValueError):
            te.receipt_names(self.folder)
        info['stations'].reverse()
        info['named_cls_sha256'] = self.save('named.cls', named.replace(b'D7', b'D8'))
        self.save('current.json', info)
        with self.assertRaises(ValueError):
            te.receipt_names(self.folder)

    def test_distinct_files_with_identical_titles_stay_separate(self):
        self.catalog[('d' * 64, 42, self.key[2])] = dict(self.item, path='D.csv')
        output = self.root / 'out'
        with patch.object(te, 'inventory', return_value=self.catalog):
            te.export([self.folder], output)
        report = (output / 'index.html').read_text(encoding='utf-8')
        self.assertIn('a' * 8, report)
        self.assertIn('d' * 8, report)


if __name__ == '__main__':
    unittest.main()
