"""NX-independent regression checks for parts with generated or multiple source MCSs."""
import sys
from pathlib import Path
from types import SimpleNamespace as Obj
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'runtime'/'xc')]
import WorkbenchDatum as datum
import WorkbenchXctool as xc
import WorkbenchPaths
import xc_setup_binding as binding


class Entity:
    def __init__(self,tag,name,parent=None):
        self.Tag,self.Name,self.parent,self.attrs=tag,name,parent,{}
    def GetParent(self,*args):return self.parent
    def HasUserAttribute(self,key,kind,index):return key in self.attrs
    def GetStringUserAttribute(self,key,index):return self.attrs[key]
    def SetUserAttribute(self,key,index,value,option):self.attrs[key]=value


class OrientGeometry(Entity):pass
class FeatureGeometry(Entity):pass


@pytest.fixture
def rig(monkeypatch):
    nx=Obj(NXObject=Obj(AttributeType=Obj(String=1)),Update=Obj(Option=Obj(Now=1)),
           CAM=Obj(CAMSetup=Obj(View=Obj(ProgramOrder=1,Geometry=2,MachineTool=3))))
    main=OrientGeometry(1,'MCS_MAIN')
    out=OrientGeometry(2,'SRC_MCS')
    side=OrientGeometry(3,'SRC_007_01_MCS',out)
    groups=[main,out,side]
    program=Entity(4,'SRC_PROGRAM')
    wp=FeatureGeometry(5,'SRC_WORKPIECE',out)
    tool=Entity(6,'P4_TEST_TS20')
    op=Entity(7,'SRC_001_01')
    op.GetParent={1:program,2:wp,3:tool}.__getitem__
    part=Entity(10,'CONTROL')
    setup=part.CAMSetup=Obj(CAMGroupCollection=groups+[program,wp],CAMOperationCollection=[op])
    for g in groups:
        g.desc=dict(main=g!=side,basis=(1,0,0,0,1,0,0,0,1),offset=0,origin=(110,85,35))
    monkeypatch.setattr(datum,'describe',lambda setup,g,nx:g.desc)
    monkeypatch.setattr(binding,'capture',lambda part,nx,tag:dict(body=dict(tag=32)))
    return Obj(part=part,nx=nx,setup=setup,groups=groups,op=op,tool=tool,
               choose=lambda *tags:datum.choose(part,nx,setup,groups,tags))


def test_old_control_recovery_requires_workpiece_link(rig,monkeypatch):
    assert rig.choose() is rig.groups[0]
    monkeypatch.setattr(binding,'capture',lambda part,nx,tag:dict(body=dict(tag=tag)))
    with pytest.raises(ValueError,match='切换加工基准'):rig.choose()
    rig.setup.CAMOperationCollection=[]
    with pytest.raises(ValueError,match='切换加工基准'):rig.choose()
    assert rig.choose(2) is rig.groups[1]
    with pytest.raises(ValueError,match='多套'):rig.choose(1,2)


@pytest.mark.parametrize('key,value',[('origin',(110,85,35.1)),('offset',1),
                                     ('basis',(1,0,0,0,0,1,0,-1,0))])
def test_mismatched_old_frame_is_never_auto_adopted(rig,key,value):
    rig.groups[1].desc[key]=value
    with pytest.raises(ValueError,match='切换加工基准'):rig.choose()


def test_confirmed_id_survives_rename_renumber_and_rejects_stale_copy(rig):
    main,other,side=rig.groups
    datum.remember(rig.part,rig.nx,main)
    main.Tag,main.Name=17,'Renamed'
    assert rig.choose(2) is main
    other.attrs.update(main.attrs)
    with pytest.raises(ValueError,match='复制'):rig.choose()
    datum.remember(rig.part,rig.nx,other)
    assert rig.choose(17) is other
    rig.groups.remove(other)
    with pytest.raises(ValueError,match='删除'):rig.choose()


def test_reject_stale_selection_before_any_write(rig):
    g=rig.groups[0]
    token=datum.ticket(rig.part,g,g.desc)
    rig.nx.Session=Obj(GetSession=lambda:Obj(Parts=Obj(Work=rig.part,Display=rig.part)))
    g.desc['offset']=3
    with pytest.raises(ValueError,match='重新选择'):datum.confirm(rig.part,rig.nx,token)
    assert not rig.part.attrs


def test_simulated_reentry_rejects_unmarked_cutters_and_unrelated_operations(rig):
    rec=dict(tag=7,tool_tag=6,tool=rig.tool.Name,name=rig.op.Name,diameter=20,library_matches=0)
    def check():return datum.simulation_scope(rig.part,rig.nx,[rig.op],[rec])
    with pytest.raises(ValueError):check()
    rig.tool.attrs['XC_TEST_TOOL']='simulation geometry only'
    assert '禁止输出 NC' in check() and rec['library_matches']==0
    with pytest.raises(ValueError,match='禁止输出 NC'):datum.verify_program_tools(rig.part,rig.nx)
    rig.tool.Name='REAL_TOOL'
    with pytest.raises(ValueError):check()
    rig.tool.Name=rec['tool']
    rig.setup.CAMOperationCollection=[]
    with pytest.raises(ValueError):check()


def test_portable_selection_requires_relative_path_origin_and_manifest_digest(tmp_path,monkeypatch):
    monkeypatch.setattr(WorkbenchPaths,'ROOT',tmp_path)
    rel=Path('runtime/installed/tools/V9.ms')
    entry=dict(origin='installed',selection_key='V9',name='V9',sha256='a'*64,path=str(tmp_path/rel))
    saved=dict(entry,path=str(tmp_path/'old'/rel))
    assert not xc.same_bundled_asset(saved,entry)
    (tmp_path/'payload.sha256').write_text(entry['sha256']+'  '+rel.as_posix()+'\n')
    assert xc.same_bundled_asset(saved,entry)
    for change in (dict(sha256='b'*64),dict(path=str(tmp_path/'V9.ms')),dict(origin='reference')):
        assert not xc.same_bundled_asset(dict(saved,**change),entry)
