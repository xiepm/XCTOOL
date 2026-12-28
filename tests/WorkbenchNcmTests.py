"""Synthetic control and witness checks only."""
from pathlib import Path
import json,sys,unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from copy import deepcopy
from jsonschema import Draft202012Validator
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
try:
    import WorkbenchNcm as n
    import WorkbenchNcmPair as pair
finally:sys.path.pop(0)


def load(path):
    return json.loads((ROOT/'schemas'/path).read_bytes())


class Controls(unittest.TestCase):
    def test_schema_examples(self):
        for base,token in [('xc_process_audit','.ncm'),('xc_preflight','.ncm'),('xc_ncm_witness','')]:
            schema=load(base+'.schema.json')
            Draft202012Validator.check_schema(schema)
            Draft202012Validator(schema).validate(load(base+token+'.example.json'))
        op=load('xc_process_audit.ncm.example.json')['operations'][0]
        self.assertEqual(load('xc_preflight.ncm.example.json')['ncm_sha256'][op['id']],n.digest(op['ncm']))

    def test_explicit_controls(self):
        data=load('xc_process_audit.ncm.example.json')['operations'][0]['ncm']
        self.assertIn('9 mm',n.render(data,10.0))
        self.assertIn('待核字段 1',n.render(data,10.0))
        self.assertIsNone(n.capture(SimpleNamespace()))
        self.assertEqual(len(pair.FIELDS),195)
        self.assertRaises(ValueError,n._read,'Radius',float('inf'))
        self.assertRaises(ValueError,n.digest,{'x':float('nan')})

    def test_ramps_and_dormant_controls(self):
        data=load('xc_process_audit.ncm.example.json')['operations'][0]['ncm']
        def check(mode,angle,limit=2.0):
            f=data['fields']
            f['EngageClosedAreaBuilder.EngRetType']=mode
            f['EngageClosedAreaBuilder.HelicalRampAngleBuilder']={'value':angle}
            f['EngageClosedAreaBuilder.RampAngle']=angle
            result=dict(errors=[],review=[])
            n.check(data,{} if limit is None else dict(ramp_max=limit),result)
            return result
        for mode in (3,4,5):
            self.assertTrue(check(mode,2.01)['errors'])
            self.assertTrue(check(mode,0)['errors'])
            self.assertFalse(check(mode,1.99)['errors'])
            self.assertTrue(any('允许坡角' in v for v in check(mode,2.0,None)['review']))
        self.assertFalse(check(13,50)['errors'])
        data['fields']['Root.InitialSafeDistanceBuilder']={'value':-1}
        self.assertTrue(check(3,1.0)['errors'])


class Witness(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f=Path(t.name)
        self.p=SimpleNamespace(FullPath=str(self.f/'sample.prt'))
        Path(self.p.FullPath).write_bytes(b'example')
        for f in load('xc_ncm_witness.example.json')['inputs']:
            if f!='prt':(self.f/f).write_bytes(f.encode())
        op=dict(id='A',assessment=dict(errors=[]),
                native=[dict(id=k,name=nm,type=kind,value=0,inherited=False) for k,(nm,kind) in pair.KEYS.items()],
                ncm=dict(via='NcmPlanarBuilder',fields=dict.fromkeys(pair.FIELDS,0),unread=[]))
        self.refs=dict(folder=self.f,audit={'operations':[op]})
        self.other=deepcopy(self.refs['audit'])
        self.other['operations'][0]['native'][0]['value']=2.5
        self.docs={}
        for mode,audit in [('ui',self.refs['audit']),('batch',self.other)]:
            self.docs[mode]=dict(version=1,production_release=False,mode=mode,
                inputs=pair.binding(self.p.FullPath,self.f),operations=pair.view(audit))

    def read_pair(self):
        for mode,doc in self.docs.items():
            (self.f/(mode+'.json')).write_text(json.dumps(doc),encoding='utf8')
        return pair.load(self.f,self.p,self.refs)

    def test_replay_is_scoped(self):
        saved=deepcopy(self.refs)
        w=self.read_pair()
        self.assertEqual(w['changes'],[('A',216)])
        pair.check(w,self.other,self.f,self.p)
        op=self.refs['audit']['operations'][0]
        self.assertIs(pair.reference(None,op),op['native'])
        self.assertEqual(pair.reference(w,op),self.other['operations'][0]['native'])
        self.assertEqual(saved,self.refs)
        self.assertRaises(ValueError,pair.check,w,self.refs['audit'],self.f,self.p)
        (self.f/'named.cls').write_bytes(b'changed')
        self.assertRaises(ValueError,pair.check,w,self.other,self.f,self.p)

    def test_changed_or_missing_settings_rejected(self):
        w=self.read_pair()
        for mutate in [lambda op:op['ncm']['fields'].update({'Root.InitialType':1234}),
                       lambda op:op['ncm']['unread'].append('unread'),
                       lambda op:op['native'].pop(),lambda op:op['native'][1].update(name='different'),
                       lambda op:op['native'][0].update(inherited=True),lambda op:op.update(id='B')]:
            audit=deepcopy(self.other)
            mutate(audit['operations'][0])
            self.assertRaises(ValueError,pair.check,w,audit,self.f,self.p)

    def test_wrong_mode_or_receipt_rejected(self):
        docs=deepcopy(self.docs)
        for mutate in [lambda d:d.update(mode='ui'),lambda d:d.update(production_release=True),
                       lambda d:d['inputs'].update(prt='1'*64),
                       lambda d:d['operations']['A'].update(ncm_sha256='2'*64),
                       lambda d:d['operations']['A']['raw'].update({'216':[True,2.5]}),
                       lambda d:d['operations']['A']['raw'].update({'224':[False,True]})]:
            self.docs=deepcopy(docs)
            mutate(self.docs['batch'])
            self.assertRaises(ValueError,self.read_pair)
        self.docs=deepcopy(docs)
        self.docs['ui']['operations']['A']['raw']['216'][1]=3.5
        self.assertRaises(ValueError,self.read_pair)
