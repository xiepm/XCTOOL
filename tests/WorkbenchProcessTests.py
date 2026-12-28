from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).parents[1]/'src'))
import WorkbenchProcess as p


class ProcessTests(unittest.TestCase):
    def test_title_and_collision(self):
        names=['SRC_DR_001_1','SRC_DR_002_1','SRC_FRONT']
        mapping=p.titles(names,{}, {},['TOPROUGH（正面开粗）'])
        self.assertEqual(mapping['SRC_FRONT'],'TOPROUGH_01（正面开粗）')
        self.assertEqual(len(set(mapping.values())),3)
        with self.assertRaises(ValueError):p.titles(names*2,{},{})

    def test_native_only_name_can_change(self):
        names={'A':'TOP（正面）','B':'BACK（反面）'}
        raw=b'TOOL PATH/A,TOOL,D10\r\nGOTO/0.05,0.02,0.0\r\nTOOL PATH/B,TOOL,D6\r\n'
        after=raw.replace(b'/A,',b'/'+names['A'].encode('gb18030')+b',').replace(b'/B,',b'/'+names['B'].encode('gb18030')+b',')
        self.assertEqual(p.verify_headers(raw,after,names),'gb18030')
        for tamper in [after.replace(b'D6',b'D8'),after.replace(b'0.02',b'0.04'),after[1:],raw]:
            with self.assertRaises(ValueError):p.verify_headers(raw,tamper,names)
        with self.assertRaises(ValueError):p.verify_headers(raw,after,{'A':'TOP（正面）'})

    def test_positive_inputs(self):
        for v in [0,False,None,-1,float('nan'),float('inf')]:
            with self.assertRaises(ValueError):p.check_config({'config':{'cut_feed':v}})
        p.check_config({'config':{'cut_feed':20,'stepover':.02}})

    def test_unit_preservation(self):
        f=SimpleNamespace(FeedCutBuilder=SimpleNamespace(Value=.2,Unit='2'))
        rows=[{'id':17,'pending':'pointer'},{'id':10,'pending':'pointer'}]
        p.resolve_feeds(f,rows,{})
        self.assertEqual(rows[0]['value'],[.2,'mm/rev'])
        self.assertIn('pending',rows[1])

    def test_fixture_and_motion_controls(self):
        a=dict(derived={'fz_mm_tooth':.125},errors=[],review=[])
        p.crosscheck({'native':[{'id':5765,'value':1},{'id':4004,'value':.2}],'record':{}},a)
        self.assertEqual(len(a['errors']),1)
        self.assertTrue(a['review'])
        p.check_limits(dict(tool_rpm_max=6000,rpm=8000,ramp_max=1,ramp_deg=2,engage_feed=900,feed_max=850),a)
        self.assertEqual(len(a['errors']),4)

    def test_uf_angle_to_degrees(self):
        param=SimpleNamespace(AskDoubleValue=lambda tag,k:2.094395102393 if k==1016 else 2,AskIntValue=lambda tag,k:2)
        r=p._read_tool(SimpleNamespace(Param=param),SimpleNamespace(Name='Test',Tag=1),{})
        self.assertAlmostEqual(r['point_angle'],120.)

    def test_unknown_is_not_zero(self):
        o=SimpleNamespace(GetStringUserAttribute=lambda k,i:dict(H='NaN',C='12000').get(k))
        r={};warnings=[]
        p._conditions(o,{'rpm_max':'C','hardness_hb':'H','stickout':'A'},r,warnings)
        self.assertEqual(r,{'rpm_max':12000.})
        self.assertEqual(len(warnings),1)


class LiveProgramTests(unittest.TestCase):
    class Op:
        def __init__(self,tag,name,key=''):
            self.Tag,self.Name,self.key=tag,name,key

        def GetStringUserAttribute(self,field,index):
            if not self.key or field!=p.ID:raise KeyError(field)
            return self.key

        def GetParent(self,view):
            return None

    class Group:
        def __init__(self,tag,name,*members):
            self.Tag,self.Name,self.members=tag,name,list(members)

        def GetMembers(self):
            return self.members

    def setUp(self):
        ns=SimpleNamespace
        self.first=self.Op(10,'TOPROUGH（正面开粗）','SRC_FRONT')
        self.second=self.Op(11,'手工槽 <A&B>（侧）')
        self.third=self.Op(12,'DRILL')
        self.outside=self.Op(13,'SIDE_BACK')
        self.station=self.Group(2,'OP10_FRONT（正面装夹）',self.first,self.second)
        self.program=self.Group(3,'PROGRAM',self.station)
        self.root=self.Group(1,'NC_PROGRAM',self.program,self.Group(4,'My <custom> group',self.third))
        def get_root(view):
            self.assertEqual(view,'ProgramOrder')
            return self.root
        self.collection=[self.outside,self.third,self.second,self.first]
        self.setup=ns(CAMOperationCollection=self.collection,GetRoot=get_root)
        self.part=ns(CAMSetup=self.setup,PartUnits='mm',Leaf='SYNTHETIC_PRT')
        self.nx=ns(CAM=ns(Operation=self.Op,NCGroup=self.Group,
            CAMSetup=ns(View=ns(ProgramOrder='ProgramOrder'))),BasePart=ns(Units=ns(Millimeters='mm')),
            UF=ns(UFSession=ns(GetUFSession=lambda:object())))

    def test_nested_order_and_private_report(self):
        from jsonschema import Draft202012Validator
        before=[vars(o).copy() for o in self.collection]
        seen=[]
        def snapshot(part,nx,op,*args):
            seen.append(op.Tag)
            return dict(record=dict(name=p.identity(op)),native=[],unresolved=[])
        with TemporaryDirectory() as folder,patch.object(p,'snapshot',side_effect=snapshot),\
                patch.dict(sys.modules,{'NXOpen':self.nx,'NXOpen.UF':self.nx.UF}):
            path,message=p.live(self.part,self.nx,{},folder)
            audit=json.loads(path.with_name('parameters.json').read_bytes())
            html=path.read_text('utf8')
        self.assertEqual(seen,[10,11,12,13])
        self.assertEqual(before,[vars(o).copy() for o in self.collection])
        self.assertIn('禁止上机',message)
        self.assertFalse(audit['production_release'])
        self.assertEqual(audit['summary']['count'],4)
        ops=audit['operations']
        self.assertEqual([r['id'] for r in ops],['SRC_FRONT',self.second.Name,'DRILL','SIDE_BACK'])
        self.assertEqual(ops[0]['label'],self.first.Name)
        self.assertIn('手工槽',ops[1]['label'])
        self.assertIn('DRILL',ops[2]['label'])
        self.assertEqual([r['record']['name'] for r in ops],[r['id'] for r in ops])
        schema=Path(__file__).parents[1]/'schemas/xc_process_audit.schema.json'
        Draft202012Validator(json.loads(schema.read_bytes())).validate(audit)
        self.assertIn('TOPROUGH（正面开粗） · NC_PROGRAM › PROGRAM › OP10_FRONT（正面装夹）',html)
        self.assertIn('手工槽 &lt;A&amp;B&gt;（侧）',html)
        self.assertIn('DRILL · NC_PROGRAM › My &lt;custom&gt; group',html)
        self.assertNotIn('<custom>',html)
        self.assertIn('SIDE_BACK · 程序树外 · 未分配 · 顺序未定',html)

    def test_tag_not_wrapper_and_unassigned_tail(self):
        self.station.members[0]=self.Op(10,self.first.Name)
        self.root.members.append(self.Op(20,'TEMP'))
        with self.assertRaisesRegex(ValueError,'不一致'):
            p._live_program(self.setup,self.nx)
        self.root.members.pop()
        self.outside.GetParent=lambda view:self.Group(99,'离线程序')
        items=p._live_program(self.setup,self.nx)
        self.assertIs(items[0][0],self.first)
        self.assertEqual(items[-1],(self.outside,'程序树外 · 离线程序 · 顺序未定'))
        self.root.members=[]
        def unavailable(view):
            raise RuntimeError('No program parent')
        self.outside.GetParent=unavailable
        items=p._live_program(self.setup,self.nx)
        self.assertEqual([op for op,path in items],self.collection)
        self.assertTrue(all('顺序未定' in path for op,path in items))

    def test_duplicate_or_cyclic_tree_is_not_a_schedule(self):
        for member in [self.station,self.program,self.root,self.first]:
            with self.subTest(member=member.Name):
                self.root.members.append(member)
                with self.assertRaisesRegex(ValueError,'重复|多次'):
                    p._live_program(self.setup,self.nx)
                self.root.members.pop()
        self.collection.append(self.first)
        with self.assertRaisesRegex(ValueError,'重复'):
            p._live_program(self.setup,self.nx)

    def test_duplicate_identity_still_blocked(self):
        self.third.key=self.first.key
        with self.assertRaisesRegex(ValueError,'重复工序标识'):
            p.live(self.part,self.nx,{},None)
        self.collection.clear()
        with self.assertRaisesRegex(ValueError,'没有加工工序'):
            p.live(self.part,self.nx,{},None)

    def test_incomplete_audit_cannot_be_attached_to_wrong_groups(self):
        with patch.object(p,'inspect',return_value={'operations':[{'id':'DRILL'}]}):
            with self.assertRaisesRegex(ValueError,'程序顺序不一致'):
                p.live(self.part,self.nx,{},None)
