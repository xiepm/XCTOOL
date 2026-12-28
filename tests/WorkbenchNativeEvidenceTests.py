import sys,json,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).parents[1]/'src'))
import WorkbenchNativeEvidence as e, WorkbenchProcess as p, WorkbenchDatum as d
import WorkbenchCurrent as current

modes=NS(Constant=1,NotSet=0,PercentToolFlat=3,UseCutDepth=10,Multiple=4,UserDefined=20)
nx=NS(CAM=NS(StepoverBuilder=NS(StepoverTypes=modes)))


def table(*items):
    return NS(GetNumberOfStepovers=lambda:len(items),GetData=items.__getitem__)


def read(field,flag,mode,passes=None,items=(),users=(),kind=22):
    step=NS(StepoverType=mode,MultipleBuilder=table(*items),UserDefined=table(*users))
    b=NS(BndStepover=step,CycleTable=NS(AxialStepover=step),AxialStepover=step)
    index,pass_id=e._STEPS[field]
    rows=[dict(id=field,pending='复合或内部参数',type=kind,inherited=False),
          dict(id=index,value=flag),dict(id=pass_id,value=passes if passes is not None else [0,[]])]
    e.collect(rows,None,None,b,nx)
    a=dict(errors=[],derived={})
    p.crosscheck(dict(native=rows,record={}),a)
    return rows[0],a['errors']


class ModeTests(unittest.TestCase):
    def test_count_is_not_a_pitch(self):
        enum=NS(Number=5,Multiple=4,UserDefined=20)
        cylinder=NS(CutPatternTypes=NS(Helical=1),DepthPerRevolutionTypes=NS(Distance=0))
        api=NS(CAM=NS(StepoverBuilder=NS(StepoverTypes=enum),CylinderMillingBuilder=cylinder))
        b=type('CylinderMillingBuilder',(),{})()
        b.CutPattern=1
        b.DepthPerRevolution=0
        b.AxialDistance=NS(Value=.5)
        b.AxialStepover=NS(StepoverType=5,MultipleBuilder=table(),NumberOfStepovers=1)
        uf={7236:2,7235:1,7246:[0,[]],7450:0,7451:.5}
        def check(values):
            return e.step_evidence(7247,api,b,values)
        good=check(uf)
        self.assertEqual(good['status'],'inactive')
        self.assertEqual(good['fields'],dict(NumberOfStepovers=1,AxialDistance=.5))
        for key,value in [(7236,6),(7235,2),(7235,True),(7246,[1,[1]]),
                          (7450,1),(7451,.51),(7451,None),(7451,float('nan'))]:
            self.assertEqual(check({**uf,key:value})['status'],'unresolved')
        b.DepthPerRevolution=1
        self.assertEqual(check(uf)['status'],'unresolved')
        b.DepthPerRevolution=0
        b.CutPattern=3
        self.assertEqual(check(uf)['status'],'unresolved')
        b.CutPattern=1
        b.AxialStepover.MultipleBuilder=table((1,1.,0))
        self.assertEqual(check(uf)['status'],'unresolved')

    def test_uf_nx_pairs(self):
        for key,flag,mode in [(1690,1,1),(1690,4,3),(1690,7,10),(7247,6,1),(7465,0,0)]:
            with self.subTest(uf=key,mode=mode):
                a,errors=read(key,flag,mode,passes=[2,[0,0]],items=[(0,0.,0)])
                self.assertEqual(errors,[])
                self.assertEqual(a['effective']['status'],'inactive')
                self.assertNotIn('value',a)
                self.assertIn('pending',a)

    def test_missing_or_conflicting(self):
        for args in [(1690,4,1),(7247,1,1),(7465,0,0,[2,[0]]),(7465,0,0,[1,[3]]),
                     (7465,0,0,None,(),[(2,1,0)]),(1690,1,1,None,[(2,1,0)]),
                     (1690,1,1,None,[(0,float('nan'),0)]),(1690,True,1),(1690,1,13)]:
            with self.subTest(case=args):
                row,errors=read(*args)
                self.assertTrue(errors)
                self.assertEqual(row['effective']['status'],'unresolved')
        self.assertTrue(read(7465,0,0,kind=4)[1])

    def test_multiple(self):
        row,errors=read(1690,3,4,items=[(3,.125,0),(2,.375,0)])
        self.assertTrue(errors)
        self.assertEqual([q['passes'] for q in row['effective']['entries']],[3,2])
        self.assertIn('0.375',e.describe(row))
        row,errors=read(7465,3,20,users=[(1,-.2,1)])
        self.assertIn('非正',errors[0])

    def test_preserve_locks(self):
        field=dict(id=146,pending='内部',inherited=True,type=8)
        changed=field.copy()
        e.collect([field],NS(IsToolPathLocked=lambda op:False),None,None,None)
        e.collect([changed],NS(IsToolPathLocked=lambda op:True),None,None,None)
        self.assertEqual(e.totals([dict(native=[field,changed])])['inactive'],1)
        self.assertTrue(d._check_native_parameters('a',[field],[changed]))
        old={k:v for k,v in field.items() if k!='effective'}
        self.assertFalse(d._check_native_parameters('a',[old],[field]))
        self.assertTrue(d._check_native_parameters('a',[field],[old]))

    def test_display_readback_preserves_raw_pending_on_partial_reads(self):
        data=json.loads((Path(__file__).parents[1]/'schemas/xc_process_audit.example.json').read_bytes())
        displays=[q for q in data['operations'][0]['native'] if q['id'] in (5,7)]
        source={k:v for q in displays for k,v in q['effective']['fields'].items()}
        original=[q.pop('effective')['fields'] for q in displays]
        def collect(fields):
            e.collect(displays,None,None,NS(PathDisplayOptions=NS(**fields)),None)
            for q in displays:
                self.assertIn('pending',q)
                self.assertNotIn('value',q)
                self.assertEqual(q['effective']['status'],'partial')
            return [q['effective']['fields'] for q in displays]
        self.assertEqual(collect(source),original)
        for key,bad in [('ReplaySpeed',11),('ReplaySpeed',True),('PercentOfTool',float('nan')),
                        ('LineNumberDisplayFlag',1),('PatternFile',None)]:
            with self.subTest(field=key,value=bad):
                altered=collect(dict(source,**{key:bad}))
                self.assertEqual(altered,[{k:v for k,v in row.items() if k!=key} for row in original])
        self.assertEqual(collect({k:v for k,v in source.items() if k!='ReplaySpeed'})[0]['PathDisplayType'],0)
        displays[0]['type']=10
        e.collect(displays,None,None,NS(PathDisplayOptions=NS(**source)),None)
        self.assertEqual(displays[0]['effective']['status'],'unresolved')

    def test_typed_channel_read_does_not_promote_or_erase_failed_reads(self):
        from jsonschema import Draft202012Validator
        folder=Path(__file__).parents[1]/'schemas'
        data=json.loads((folder/'xc_process_audit.example.json').read_bytes())
        schema=Draft202012Validator(json.loads((folder/'xc_process_audit.schema.json').read_bytes()))
        schema.validate(data)
        q,=[q for q in data['operations'][0]['native'] if q['id']==2034]
        def read_list(raw):
            def getter(title):
                self.assertEqual(title,'All Channel IDS')
                if isinstance(raw,Exception):raise raw
                return raw
            e.collect([q],None,NS(GetStringArrayValue=getter),NS(ChannelName=''),None)
            self.assertNotIn('value',q)
            self.assertIn('pending',q)
            self.assertEqual(q['effective']['status'],'partial')
            schema.validate(data)
            return q['effective']['channel_ids']
        self.assertEqual(read_list(()),[])
        self.assertIn('设备通道列表 []',e.describe(q))
        for bad in [None,RuntimeError('no array'),0,'',('A',1)]:
            self.assertIsNone(read_list(bad))
            self.assertNotIn('设备通道列表 []',e.describe(q))
        q['effective']['channel_ids']=[1]
        self.assertFalse(schema.is_valid(data))
        q['type']=10
        q['effective']['channel_ids']=[]
        self.assertFalse(schema.is_valid(data))
        e.collect([q],None,None,NS(ChannelName=''),None)
        self.assertEqual(q['effective']['status'],'unresolved')

    def test_replay_only_projects_the_proven_empty_legacy_channel_case(self):
        def rows(view):
            return [dict(id=2034,name='All Channel IDS',type=20,inherited=False,pending='raw',effective=view)]
        def changed(old,new):
            return d._check_native_parameters('Test',rows(old),rows(new))
        old=dict(via='ChannelName',status='partial',fields=dict(channel=''))
        empty=dict(old,channel_ids=[])
        self.assertFalse(changed(old,empty))
        self.assertTrue(changed(empty,old))
        for change in (dict(channel_ids=None),dict(channel_ids=['A']),dict(fields=dict(channel='A')),
                       dict(via='Other'),dict(status='unresolved')):
            new=dict(empty,**change)
            self.assertTrue(changed(old,new))
            self.assertTrue(changed(empty,new))
        self.assertTrue(changed(dict(empty,channel_ids=['A','B']),dict(empty,channel_ids=['B','A'])))
        self.assertTrue(changed(dict(empty,channel_ids=None),empty))

    def test_motion_report(self):
        sample=Path(__file__).resolve().parents[1]/'schemas/xc_micro_motion.example.json'
        audit=json.loads(sample.read_bytes())
        name=audit['operations'][0]['name']
        with TemporaryDirectory() as f,patch('WorkbenchMicroTrial.motion_audit',return_value=audit):
            self.assertFalse(current.micro_html(Path(f),{},{}))
            out=current.micro_html(Path(f),{},dict(micro_trials=['test'],labels={name:'DEMO（示例）<x>'},
                stations=[dict(label='OP10_FRONT（正面装夹）',operations=[name])]))
            self.assertIn('DEMO（示例）&lt;x&gt;',out)
            self.assertEqual(json.loads((Path(f)/'micro_motion.json').read_bytes()),audit)
        with TemporaryDirectory() as f:
            out=current.micro_html(Path(f),{},dict(micro_trials=['test']))
            self.assertIn('待核',out)
            self.assertFalse(json.loads((Path(f)/'micro_motion.json').read_bytes())['available'])
