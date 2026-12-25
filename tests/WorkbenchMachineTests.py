"""Synthetic unit cases for fixed-axis planning and NX readback boundaries."""
from types import SimpleNamespace as NS
from pathlib import Path
import json,math,xml.etree.ElementTree as ET
import pytest
import WorkbenchMachine as machine
import WorkbenchAccess as access
import WorkbenchStrategy as strategy
import WorkbenchQuick as quick
from WorkbenchPaths import XC,ROOT

X,Y,Z,BACK=(1,0,0),(0,1,0),access.Z,access.BACK

@pytest.mark.parametrize('model,allowed',[
    ('3',{Z}),('4A',{Z,Y}),('4B',{Z,X}),('4C',{Z}),('5',{Z,X,Y})])
def test_profiles(model,allowed):
    ctx={'machine':model}
    assert {a for a in [X,Y,Z,BACK] if machine.permitted(ctx,a)}==allowed
    assert not machine.reachable(ctx,BACK,BACK)
    ctx['allow_flip']=True
    assert machine.permitted(ctx,BACK) and not machine.reachable(ctx,BACK,Z)
    assert not machine.reachable(ctx,Z,BACK)
    assert machine.reachable(ctx,[-.6,0,.8])==(model in ('4B','5'))
    assert machine.reachable(ctx,[0,.6,.8])==(model in ('4A','5'))
    assert machine.reachable(ctx,[.36,.48,.8])==(model=='5')


def test_fail_closed():
    assert not machine.permitted({},X)
    for a in (None,[1,1,1],[0,0,1.003],[0,math.nan,0],[0,False,1]):
        assert not machine.permitted({'machine':'5','allow_flip':True},a)
    for obj in [dict(machine='4'),dict(machine='6'),dict(allow_flip='yes')]:
        with pytest.raises(ValueError):machine.settings(obj)
    ops=[NS(Name='A')]
    res={'original':{'motion':{'operations':{'A':{'axis':X}}}}}
    machine.verify_result({'machine':'4B'},res,ops)
    with pytest.raises(ValueError):machine.verify_result({'machine':'4A'},res,ops)
    with pytest.raises(ValueError):machine.verify_result({'machine':'5'},{},ops)


def test_first_run_machine_is_not_a_material_or_fixture():
    import xc_part_process_config as cfg
    s=dict(events=[],xc_machine='4A',xc_allow_flip=False)
    ctx=strategy.context(None,s)
    assert ctx==dict(machine='4A',allow_flip=False)
    from WorkbenchAutoCam import resources
    assert resources(cfg,quick.proposal(cfg,s,ctx))==resources(cfg,quick.proposal(cfg,dict(events=[])))


def test_dialog_requires_axis_and_disposes_on_cancel():
    ids={i.get('id') for i in ET.parse(XC/'Application/dlxs/XCMachine.dlx').iter('item')}
    class Block:
        def SetEnumMembers(self,labels):self.values=labels
    class Fake:
        TopBlock=NS(FindBlock={k:Block() for k in ids}.__getitem__)
        def __getattr__(self,key):
            assert key.startswith('Add')
            return lambda cb:setattr(self,key[3:-7],cb)
        def Launch(self):
            self.Initialize()
            self.DialogShown()
            assert not self.EnableOKButton()
            b=self.TopBlock.FindBlock('enumSourceMode')
            b.ValueAsString=b.values[2]
            self.Update(b)
            a=self.TopBlock.FindBlock('enumSourceTool')
            assert a.Show and not self.EnableOKButton()
            a.ValueAsString=a.values[2]
            self.Update(a)
            assert self.EnableOKButton() and self.Apply()==0
            return self.response
        def Dispose(self):self.disposed=True
    dlg=Fake()
    nx=NS(UI=NS(GetUI=lambda:NS(CreateDialog=lambda path:dlg)),
          BlockStyler=NS(BlockDialog=NS(DialogResponse=NS(Ok=1))))
    dlg.response=0
    assert machine.Selector(nx).run() is None and dlg.disposed
    dlg.response=1
    assert machine.Selector(nx).run()==dict(machine='4B',allow_flip=False)


def test_holder_and_support():
    section=[dict(lower_diameter_mm=28,upper_diameter_mm=28,length_mm=30)]
    def gap(plate):return access.margin(X,[20,10,4],12.,4.,14.,section,[0,0,0,20,20,30],plate)
    assert gap(Z)<0<gap(BACK)
    with pytest.raises(ValueError):access.margin(Z,[0,0,7],9,3,7,section,[0,0,0,5,5,10],Z)


def test_shared_setup_before_unnecessary_index():
    def opt(a,gap,p=Z):return dict(plate=p,axis=a,gap=gap)
    res=access.choose({'A':[opt(X,3),opt(Y,9),opt(X,11,BACK)],'B':[opt(X,5)],
        'C':[opt(Y,-1),opt(Y,5,BACK)],'D':[opt(X,math.nan)]})
    assert res=={'A':opt(X,3),'B':opt(X,5),'C':opt(Y,5,BACK)}


def test_grouping_preserves_spot_before_drill_and_plate_boundary():
    def make(i):
        def phase(sub):return dict(stage=dict(subtype=sub),targets=[dict(feature_drill=True,
            segment=dict(center=[0,i*5,2],diameter=2,backing=BACK if i==3 else Z),tool={'selected_id':sub})])
        return dict(kind=access.CONE,axis=X,native=[phase(s) for s in access.CHAIN],id=i)
    pairs=access.schedule([make(i) for i in (1,2,3)])
    assert len(pairs)==5 and pairs[-1][0]['id']==3
    for n in (1,2,3):
        assert [s['stage']['subtype'] for row,stages in pairs if row['id']==n for s in stages]==access.CHAIN

def test_machine_fragments_and_support_recheck():
    import jsonschema
    example=json.loads((ROOT/'examples/xc_machine_index.json').read_bytes())
    def props(name):return json.loads((ROOT/('schemas/'+name+'.schema.json')).read_bytes())['properties']
    x=props('xc_process_lookup')
    sig=props('xc_p4_request')['signature']['properties']
    for key,sch in [('task',props('task')),('signature',sig)]:
        for k,v in example[key].items():jsonschema.validate(v,sch[k])
    jsonschema.validate(example['context'],x['context'])
    jsonschema.validate(example['indexing'],x['items']['items']['properties']['indexing'])
    for name,k in [('xc_p4_original','index_measurement'),('xc_current','index_review')]:
        jsonschema.validate(example[k],props(name)[k])
    op=NS(Name='SIDE')
    res={'original':{'motion':{'operations':{'SIDE':{'axis':X,'backing':BACK}}}}}
    with pytest.raises(ValueError):machine.verify_result(example['context'],res,[op])
    machine.verify_result(dict(example['context'],allow_flip=True),res,[op])


def test_single_port_count_and_flip_suggestion():
    p={'context':{'machine':'4B'},'items':[dict(level='P5',dimensions={'observed_axes':[Y,[0,-1,0]]}),
        dict(level='P5',dimensions=dict(access_axis=BACK)),dict(level='P4',dimensions=dict(access_axis=Z))]}
    assert len(access.reorient(p))==2
    p['context']['allow_flip']=True
    rows=access.reorient(p)
    assert len(rows)==1 and rows[0][0]=='需另装 · +Y 或 -Y' and rows[0][1].startswith('1 ')
    p['context']['machine']='4A'
    assert not access.reorient(p)
    p['items']=[dict(level='P5',dimensions=dict(access_axis=u)) for u in
                [[.6,0,.8],[-.6,0,.8],[.6,0,.8]]]
    assert len(access.reorient(p))==2
