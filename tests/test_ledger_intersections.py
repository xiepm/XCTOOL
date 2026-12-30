"""Small offline receipt, re-open, tamper and overlap tests. No NX process."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as Obj
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'runtime'/'xc')]
import WorkbenchCoverage as coverage
import WorkbenchLedger as ledger


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    data = value if isinstance(value, bytes) else ledger._bytes(value)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


NX = Obj(CAM=Obj(CAMSetup=Obj(View=Obj(ProgramOrder=1), OutputUnits=Obj(Metric=1))),
         Update=Obj(Option=Obj(Now=1)))
Z = [0, 0, 1]
TOOLS = ['spot-tool', 'drill-tool']


class Object:
    def __init__(self, name, tag, parent=None, **attrs):
        self.Tag, self.Name, self.parent, self.attrs = tag, name, parent, attrs
        self.children = []
        if parent:
            parent.children.append(self)

    def GetParent(self, *args):
        return self.parent

    def GetMembers(self):
        return self.children

    def GetUserAttributes(self):
        return [Obj(Title=t) for t in self.attrs]

    def SetUserAttribute(self, title, index, value, policy):
        self.attrs[title] = value

    def GetStringUserAttribute(self, title, index):
        return self.attrs[title]

    def AskPathExists(self):
        return True

    def GetStatus(self):
        return 'Complete'

    def GetToolpathCuttingLength(self):
        return 1.


def fixture(root, name='XC_first', prefix='', part=None, fid='H_027'):
    folder = root/'reports'/'Current'/name
    n1, n2 = names = [prefix+k for k in ('CENTER', 'DRILL')]
    aid = prefix+'OP10_FRONT'
    program = prefix+'SRC_PROGRAM'
    labels = {n:n+'（测试）' for n in names}
    support = [0, 0, -1]
    descriptor = dict(diameter_mm=4., depth_mm=8., access_axis=support, entry_center_mm=[3., 2., 0.])
    item = dict(feature_id=fid, face_tags=[42], kind='indexed_cone_bore', descriptor=descriptor)
    face = dict(tag=42, bounds=[1, 0, 0, 5, 4, 8], uf_type=16, direction=support, radius=2., radius2=0, sense=-1)
    analysis = dict(part_tag=10, body_tag=20, units='mm', native_volume_mm3=830., bounds=[0, 0, 0, 10, 10, 10],
                    faces=[face], edges=[dict(kind='2', vertices=[[1, 2, 0]], face_tags=[42], tag=53)])
    blank = dict(kind='auto_block', bounds=[-1,-1,0,11,11,11])
    plan = dict(analysis=analysis, template_matches=[item],
                process_lookup=dict(context=dict(machine='5', allow_flip=True)),
                config=dict(setup_binding=dict(blank=blank,mcs_origin=[0,0,10],fixture_offset=1)))
    write(folder/'plan.json', plan)
    attempts = [dict(name=n, retained=True, stage=dict(subtype=t), axis=support, length=1., tool=u, guard_tag=100)
                for n,t,u in zip(names, ('SPOT_DRILLING','DRILLING'), TOOLS)]
    segment = dict(center=[3, 2, 0], diameter=4., depth=8., axis=support)
    row = dict(feature_id=fid, face_tags=[42], axis=support, status='PATH', segments=[segment],
               native=[dict(attempts=[a]) for a in attempts])
    motion = {n:dict(clear=True, axis=support, reached=True, within_flute=True, axis_match=True) for n in names}
    stage = dict(operations=names, production_release=False, status='REVIEW', rows=[row], final_verification='cleanup',
                 cleanup=dict(motion=dict(unresolved=[], operations=motion)))
    region = dict(feature_id=fid, face_tags=[42], kind=item['kind'], linked=True, region_confirmed=True, operations=names)
    scan = dict(face_count=1, sample_count=100, stock=0, missing=0, boundary_or_nonmanifold_edges=0)
    info = dict(operations=names, labels=labels, program=dict(id=program,label=program+'（加工程序）'),
                part_tag=10, held=[], status='review', production_release=False, unresolved=[],
                fixed_axis=dict(checks=[dict(scan, offset_mm=v) for v in (.18, .06)],
                                steps=[dict(name=n, axis='−Z') for n in names], setups=['−Z']),
                stations=[dict(ordinal=1, id=aid, label=aid+'（正面装夹）', support=Z, operations=names)])
    check = dict(production_release=False, checks={n:dict(source=n, guard_tags=[100], verified=True, passed=True,
                                                          path_unchanged=True) for n in names})
    info['replay'] = dict(passed=names, pending=[], transient=[],
                          sha256=write(folder/'current_full'/'checks.json', check))
    audit = dict(schema='xc.coverage/1', available=True, production_release=False, part_tag=10, body_tag=20,
                 summary='试算', regions=[region], overlap_regions=coverage._overlap(stage,info,[region],{42}))
    info['coverage_summary'] = audit['summary']
    params = dict(production_release=False, operations=[dict(id=n,label=labels[n]) for n in names])
    for file,value in [('coverage.json', audit), ('stages.json', stage), ('parameters.json', params),
                       ('named.cls', b'saved CLSF'), ('report.html', b'checked')]:
        info[ledger._FILES[file]] = write(folder/file,value)
    write(folder/'current.json',info)
    if part is None:
        part = Object('part',10)
        part.tree = Object('NC_PROGRAM',20)
        part.CAMSetup = Obj(CAMOperationCollection=[], CAMGroupCollection=[], GetRoot=lambda view:part.tree,
                            OutputClsf=lambda ops,fmt,path,unit:Path(path).write_bytes(b'saved CLSF'))
    start = 1000 + len(part.CAMSetup.CAMOperationCollection)*10
    parent = Object(info['program']['label'], start, part.tree, XC_GROUP_ID=program)
    group = Object(info['stations'][0]['label'], start+1, parent,
                   XC_GROUP_ID=aid, XC_STATION_SUPPORT='0,0,1')
    part.CAMSetup.CAMGroupCollection.extend([parent,group])
    for i,n in enumerate(names):
        part.CAMSetup.CAMOperationCollection.append(Object(labels[n],start+2+i,group,XC_PROCESS_ID=n,XC_TRIAL_ONLY='REVIEW'))
    tools = {a['stage']['subtype']:(dict(selected_id=a['tool']),1.) for a in attempts}
    opts = {fid: [dict(axis=support, center=segment['center'], gap=2., plate=Z, tools=tools)]}
    return part, folder, plan, opts


class LedgerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.part,self.folder,self.plan,self.opts = fixture(self.root)

    def save(self):
        book = ledger.save(self.part,NX,self.folder)
        self.assertEqual('ready',book.status,book.summary)
        return book

    def load(self, **kwargs):
        return ledger.load(self.part,self.root,nx=NX,analysis=self.plan['analysis'],**kwargs)

    def test_save_verify_reopen_and_scoped_dedup(self):
        stored = self.save()
        self.assertFalse(stored.verified)
        record = read(self.folder/'ledger.json')
        Draft202012Validator(read(ROOT/'schemas'/'xc_processed_ledger.schema.json')).validate(record)
        self.assertNotIn('face_tags',str(record))
        self.part.Tag = 222
        a = self.plan['analysis']
        a.update(part_tag=222,body_tag=333)
        a['faces'][0]['tag'] = 600
        a['edges'][0].update(tag=601,face_tags=[600])
        self.plan['template_matches'][0]['face_tags'] = [600]
        book = self.load()
        self.assertEqual(book.status,'ready',book.summary)
        before = deepcopy(self.opts)
        with ledger.scope(book):
            identity = book.records[0]['identity']
            self.assertTrue(ledger.hit(identity))
            self.assertEqual(ledger.overlap({'H_027':[identity]}),{'H_027':[identity]})
            remaining, errors = ledger.candidates(ledger.active(),self.plan,self.opts)
            self.assertFalse(remaining)
            self.assertIn('H_027',errors)
        self.assertEqual(before,self.opts)
        self.assertFalse(ledger.hit(identity))

    def test_missing_attribute_and_stale_program(self):
        self.assertEqual(ledger.load(Object('empty',1),self.root,nx=NX).status,'empty')
        self.assertEqual(self.load().status,'review')
        self.save()
        self.assertFalse(self.load(verify_paths=False).verified)
        self.part.CAMSetup.OutputClsf = lambda ops,fmt,path,unit:Path(path).write_bytes(b'changed')
        self.assertEqual(self.load().status,'review')
        self.part.CAMSetup.CAMOperationCollection[0].Name = 'renamed'
        self.assertIn('工序',self.load().summary)

    def test_every_digest_and_cross_part_guard(self):
        self.save()
        for file in (*ledger._FILES,'current.json','plan.json','current_full/checks.json','ledger.json'):
            with self.subTest(file=file):
                path = self.folder/file
                saved = path.read_bytes()
                path.write_bytes(saved+b' ')
                book = self.load()
                self.assertEqual(book.status,'review')
                self.assertEqual(ledger.candidates(book,self.plan,self.opts),(self.opts,{}))
                path.write_bytes(saved)
        self.plan['analysis']['faces'][0]['radius'] += .001
        self.assertEqual(self.load().status,'review')
        self.part.attrs[ledger.ATTRIBUTE] = '1:../XC_other:'+'a'*64
        self.assertEqual(self.load().status,'review')

    def test_changed_parameters_and_thread_preserve_candidates(self):
        self.save()
        book = self.load()
        for field, value in [('axis',Z),('gap',0.),('center',[0.,0.,0.]),('tools',{})]:
            opts = deepcopy(self.opts)
            opts['H_027'][0][field] = value
            self.assertEqual(ledger.candidates(book,self.plan,opts),(opts,{}))
        for field,value in [('threads',['M4']), ('rows',[{}]), ('kind','indexed_stepped_bore')]:
            plan = deepcopy(self.plan)
            plan['template_matches'][0][field] = value
            self.assertEqual(ledger.candidates(book,plan,self.opts),(self.opts,{}))
        changed = deepcopy(self.plan)
        changed['config']['setup_binding']['blank']['bounds'][3] += .2
        self.assertEqual(ledger.candidates(book,changed,self.opts),(self.opts,{}))
        changed = deepcopy(self.plan)
        changed['config']['setup_binding']['mcs_origin'][0] += .1
        self.assertEqual(ledger.candidates(book,changed,self.opts),(self.opts,{}))

    def test_prelookup_uses_explicit_conditions_and_rechecks_final_plan(self):
        self.save()
        book = self.load()
        preview = deepcopy(self.plan)
        current = preview.pop('process_lookup')['context']
        self.assertEqual(ledger.candidates(book,preview,self.opts),(self.opts,{}))
        self.assertEqual(ledger.candidates(book,preview,self.opts,conditions=current)[0],{})
        for changed in (None, {}, {'machine':'5'}, {'allow_flip':True},
                        dict(current,machine='4A'), dict(current,allow_flip=False),
                        dict(current,material='6061'), dict(current,fixture='压板')):
            with self.subTest(context=changed):
                for data in (preview,self.plan):
                    self.assertEqual(ledger.candidates(book,data,self.opts,conditions=changed),(self.opts,{}))
                stale = dict(preview,process_lookup=dict(context=changed))
                self.assertEqual(ledger.candidates(book,stale,self.opts,conditions=current),(self.opts,{}))
                self.assertEqual(ledger.candidates(book,stale,self.opts),(self.opts,{}))

    def test_material_fixture_and_support_changes_keep_the_drilling_chain(self):
        ctx = self.plan['process_lookup']['context']
        ctx.update(material='6061',fixture='夹具 A')
        write(self.folder/'plan.json',self.plan)
        self.save()
        book = self.load()
        self.assertFalse(ledger.candidates(book,self.plan,self.opts)[0])
        for key,value in [('material','7075'),('fixture','夹具 B'),('fixture',None),('material',None)]:
            with self.subTest(field=key,value=value):
                changed = deepcopy(ctx)
                if value is None:
                    del changed[key]
                else:
                    changed[key] = value
                plan = dict(self.plan,process_lookup=dict(context=changed))
                self.assertEqual(ledger.candidates(book,plan,self.opts),(self.opts,{}))
        for plate in ([0,0,-1],None):
            opts = deepcopy(self.opts)
            opts['H_027'][0]['plate'] = plate
            self.assertEqual(ledger.candidates(book,self.plan,opts),(opts,{}))

    def test_legacy_or_malformed_context_allows_review_but_never_suppresses(self):
        for index,ctx in enumerate((None, {}, {'machine':'3'}, {'machine':'5','allow_flip':1},
                                    {'machine':'invalid','allow_flip':False},
                                    {'machine':'4B','allow_flip':True,'material':' '})):
            with self.subTest(context=ctx):
                part,folder,plan,opts = fixture(self.root,'XC_old%d'%index)
                if ctx is None:
                    del plan['process_lookup']
                else:
                    plan['process_lookup']['context'] = ctx
                write(folder/'plan.json',plan)
                self.assertEqual(ledger.save(part,NX,folder).status,'ready')
                book = ledger.load(part,self.root,nx=NX,analysis=plan['analysis'])
                self.assertTrue(book.verified,book.summary)
                self.assertTrue(book.records[0]['confirmed'])
                self.assertFalse(book.hit(book.records[0]['identity']))
                self.assertEqual(ledger.candidates(book,self.plan,opts),(opts,{}))

    def test_change_of_context_does_not_replace_the_previous_receipt(self):
        self.save()
        old = self.part.attrs[ledger.ATTRIBUTE]
        part,folder,plan,_ = fixture(self.root,'XC_changed','P2_',self.part)
        plan['process_lookup']['context']['allow_flip'] = False
        write(folder/'plan.json',plan)
        self.assertEqual(ledger.save(part,NX,folder).status,'review')
        self.assertEqual(part.attrs[ledger.ATTRIBUTE],old)
        self.assertFalse((folder/'ledger.json').exists())

    def test_session_derived_feature_names_are_not_persistent_identifiers(self):
        part,folder,plan,opts = fixture(self.root,'XC_alias',fid='GEO_42')
        saved = ledger.save(part,NX,folder)
        self.assertEqual(saved.status,'ready',saved.summary)
        plan['template_matches'][0].update(feature_id='GEO_555',face_tags=[555])
        plan['analysis']['faces'][0]['tag'] = 555
        plan['analysis']['edges'][0]['face_tags'] = [555]
        opts['GEO_555'] = opts.pop('GEO_42')
        book = ledger.load(part,self.root,nx=NX,analysis=plan['analysis'])
        self.assertTrue(book.verified,book.summary)
        self.assertEqual(ledger.candidates(book,plan,opts)[0],{})
        plan['template_matches'][0]['descriptor']['diameter_mm'] = 4.01
        self.assertEqual(ledger.candidates(book,plan,opts),(opts,{}))

    def test_unconfirmed_and_dirty_scan_preserved(self):
        for file in ('coverage.json','current.json'):
            p = self.folder/file
            data = read(p)
            if file == 'coverage.json':
                data['regions'][0]['region_confirmed'] = False
                digest = write(p,data)
            else:
                data['coverage_sha256'] = digest
                data['fixed_axis']['checks'][0]['missing'] = 1
                write(p,data)
        self.save()
        book = self.load()
        self.assertEqual(book.status,'ready')
        self.assertFalse(book.records[0]['confirmed'])
        self.assertEqual(ledger.candidates(book,self.plan,self.opts),(self.opts,{}))

    def test_through_chain_requires_own_passage_and_no_foreign_steps(self):
        folder = self.folder
        info = read(folder/'current.json')
        state = read(folder/'stages.json')
        audit = read(folder/'coverage.json')
        audit['regions'][0]['kind'] = 'radial_through_bore'
        _,faces = ledger._shape(self.plan['analysis'])
        checks = read(folder/'current_full'/'checks.json')['checks']
        def confirmed():
            record, = ledger._rows(info,state,audit,faces,checks)
            return record['confirmed']
        self.assertFalse(confirmed())
        witness = dict(feature_id='H_027',diameter_mm=4.,passed=False)
        info['fixed_axis']['passages'] = [witness]
        self.assertFalse(confirmed())
        witness['passed'] = True
        self.assertTrue(confirmed())
        witness['feature_id'] = 'H_028'
        self.assertFalse(confirmed())
        witness['feature_id'] = 'H_027'
        audit['overlap_regions'][0]['feature_ids'].append('H_028')
        self.assertFalse(confirmed())

    def test_chain_preserves_previous_and_never_overwrites(self):
        self.save()
        head = self.part.attrs[ledger.ATTRIBUTE]
        part,folder,plan,opts = fixture(self.root,'XC_second','P2_',self.part)
        result = ledger.save(part,NX,folder)
        self.assertEqual(result.status,'ready',result.summary)
        self.assertEqual(read(folder/'ledger.json')['previous'],head)
        book = self.load()
        self.assertEqual(len(book.batches),2,book.summary)
        self.assertFalse(book.hit(book.records[0]['identity']))
        latest = part.attrs[ledger.ATTRIBUTE]
        self.assertEqual(ledger.save(part,NX,folder).status,'review')
        self.assertEqual(part.attrs[ledger.ATTRIBUTE],latest)
        (self.folder/'report.html').write_bytes(b'changed')
        self.assertEqual(self.load().status,'review')

class OverlapTests(unittest.TestCase):
    def test_face_intersection_and_html_are_diagnostic_only(self):
        import WorkbenchCoverageTests as wt
        p,s,c = wt.plate()
        s['auxiliary'][0]['face_tags'] = [7,8]  # partial, may not count as a link
        c['stations'] = [dict(id='OP10',support=Z,operations=['FACE']),
                         dict(id='OP20',support=[0,0,-1],operations=['DRILL'])]
        c['labels'] = {'FACE':'<unsafe>'}
        before = deepcopy((p,s,c))
        audit = coverage.audit(p,s,c)
        self.assertTrue(audit['available'],audit)
        self.assertEqual(before,(p,s,c))
        self.assertEqual(audit['regions'][0]['operations'],['DRILL'])
        overlap, = audit['overlap_regions']
        self.assertEqual(overlap['face_tags'],[7])
        self.assertEqual(overlap['scope'],'cross_support')
        self.assertEqual(overlap['operations'],['FACE','DRILL'])
        html = coverage.overlap_html(audit,c)
        self.assertIn('待核',html)
        self.assertIn('&lt;unsafe&gt;',html)
        self.assertNotIn('<unsafe>',html)
        self.assertEqual(audit,read(ROOT/'schemas'/'xc_coverage_overlap.example.json'))
        Draft202012Validator(read(ROOT/'schemas'/'xc_coverage.schema.json')).validate(audit)
        self.assertIs(audit['production_release'],False)

    def test_same_station_reclamp_and_unknown_support(self):
        names = ['ROUGH','FINISH']
        rows = [dict(feature_id='F1',face_tags=[10,11],operations=names)]
        s = dict(operations=names)
        for support,scope in ((Z,'same_support'),(None,'unknown')):
            stations = [dict(id='s1',support=Z,operations=['ROUGH']),
                        dict(id='s2',support=support,operations=['FINISH'])]
            overlap, = coverage._overlap(s,dict(stations=stations),rows,{10,11})
            self.assertEqual(overlap['scope'],scope)
            self.assertEqual(overlap['face_tags'],[10,11])
        c = dict(stations=[dict(id='s1',support=Z,operations=names)])
        overlap, = coverage._overlap(s,c,rows,{10,11})
        self.assertEqual(overlap['scope'],'same_station')
        self.assertTrue(all(x['source']=='region' for x in overlap['assignments']))
        s.update(auxiliary=[dict(name=n,retained=True,face_tags=[t]) for n,t in zip(names,(10,11))])
        self.assertEqual(coverage._overlap(s,c,rows,{10,11}),[])

    def test_one_path_shared_by_two_regions_is_not_second_operation(self):
        rows = [dict(feature_id=fid,face_tags=[7],operations=['X']) for fid in ['A','B']]
        self.assertEqual(coverage._overlap(dict(operations=['X']),{},rows,{7}),[])


if __name__=='__main__':
    unittest.main()
