"""Tool changes must agree with the actual parent, even when both exports share a stale override."""
import sys
from pathlib import Path
from types import SimpleNamespace as Obj
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import WorkbenchSpindle as sp
import WorkbenchCsvMilling as mill

def example():
    plan=[('A','BALL',2,9),('B','BALL',2,9),('C','ROUGH',5,6)]
    standard=[];advanced=[]
    for i,(name,key,n,a) in enumerate(plan):
        head=['TOOL PATH/'+name+',TOOL,'+key,'TLDATA/MILL,6.0000']
        tail=['RAPID','GOTO/1,2,3','GOTO/1,2,2','END-OF-PATH']
        if i!=1:head+=['LOAD/TOOL,%d,ADJUST,%d'%(n,a)]
        standard+=head+tail
        advanced+=head+([] if i==1 else ['SELECT/TOOL,%d'%(5 if i==0 else 2)])+tail
    return standard,advanced,plan

def test_omitted_reload_preselection_and_wraparound():
    a,b,p=example()
    assert sp.check_tools(a,b,p)==3
    assert sp.check_tools(a[:7],[t for t in b[:8]if not t.startswith('SELECT/')],p[:1])==1
    with pytest.raises(ValueError):sp.check_tools(a[:7],b[:8],p[:1])

@pytest.mark.parametrize('old,new',[
    ('LOAD/TOOL,2,ADJUST,9','LOAD/TOOL,10,ADJUST,10'),
    ('LOAD/TOOL,2,ADJUST,9','LOAD/TOOL,2,ADJUST,8'),
    ('LOAD/TOOL,5,ADJUST,6',''),
    ('SELECT/TOOL,5','SELECT/TOOL,10'),
    ('SELECT/TOOL,2','SELECT/TOOL,7'),
    ('SELECT/TOOL,5',''),
    ('TOOL PATH/B,TOOL,BALL','TOOL PATH/B,TOOL,ROUGH'),
    ('LOAD/TOOL,5,ADJUST,6','LOAD/TOOL,5,ADJUST,6,OFF')])
def test_common_wrong_tool_commands(old,new):
    a,b,p=example()
    with pytest.raises(ValueError):sp.check_tools([x.replace(old,new)for x in a],[x.replace(old,new)for x in b],p)

def test_load_order_and_duplicate():
    a,b,p=example()
    for i in [0,1]:
        for j in (2,5):
            items=[a[:],b[:]]
            items[i].insert(j,items[i][2])
            with pytest.raises(ValueError):sp.check_tools(*items,p)
        items=[a[:],b[:]]
        items[i].insert(5,items[i].pop(2))
        with pytest.raises(ValueError):sp.check_tools(*items,p)
    with pytest.raises(ValueError):sp.check_tools(a,b,[])

def test_parent_and_record():
    def tool(name,n,d):
        return dict(name=name,parameters=dict(TlNumberBuilder=n,TlAdjRegBuilder=d))
    a,b,p=example()
    rec=dict(operations=['A','B','C'],tools=[tool('BALL',2,9),tool('ROUGH',5,6)])
    proof=dict(persisted=True,checks=[dict(name=q[0],tool=q[1],number=q[2],valid=True,tool_matches=True)for q in p])
    assert sp.tool_plan(rec,proof)==p
    for invalid in (tool('OTHER',2,3),tool('rough',7,9),tool('EXTRA',1,0),tool('G',0,1)):
        with pytest.raises(ValueError):sp.tool_plan(dict(rec,tools=rec['tools']+[invalid]),proof)
    proof['checks'][1]['number']=10
    with pytest.raises(ValueError):sp.tool_plan(rec,proof)

def test_inherit_enabled_registers_only():
    change=Obj()
    for key in ('Number','AdjustRegister','CutcomRegister'):
        setattr(change,key,Obj(Value=10,InheritanceStatus=False))
        setattr(change,key+'Toggle',key!='CutcomRegister')
    b=Obj(ToolChangeSetting=change)
    tool=Obj(Tag=185)
    nx=Obj(UF=Obj(UFSession=Obj(GetUFSession=lambda:Obj(Param=Obj(AskIntValue=lambda tag,index:{1038:2,1040:9}[index])))))
    mill.inherit_registers(b)
    assert change.Number.InheritanceStatus and change.AdjustRegister.InheritanceStatus
    assert not change.CutcomRegister.InheritanceStatus
    with pytest.raises(ValueError):mill.check_registers(b,tool,nx)
    change.Number.Value=2;change.AdjustRegister.Value=9
    mill.check_registers(b,tool,nx)
    change.AdjustRegister.InheritanceStatus=False
    with pytest.raises(ValueError):mill.check_registers(b,tool,nx)
