"""Exercise the dialog lifetime and result presentation with NX-free doubles."""
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace as NS

import pytest

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','runtime/xc','runtime/p08')]
import WorkbenchAutoCam as auto
import WorkbenchCurrent as current
import XCToolAuto as ribbon


@pytest.fixture
def scene(monkeypatch):
    events=[]
    nx=ModuleType('NXOpen')
    nx.__path__=[]
    nx.BlockStyler=NS(BlockDialog=NS(DialogMode=NS(Edit='edit'),DialogResponse=NS(Ok='ok')))
    status=NS(SetStatus=lambda text:events.append(('status',text)))
    nx.UF=NS(UFSession=NS(GetUFSession=lambda:NS(Ui=status)))
    monkeypatch.setitem(sys.modules,'NXOpen',nx)
    monkeypatch.setitem(sys.modules,'NXOpen.BlockStyler',nx.BlockStyler)
    monkeypatch.setitem(sys.modules,'NXOpen.UF',nx.UF)
    nx.NXMessageBox=NS(DialogType=NS(Warning='warning'))
    nx.UI=NS(GetUI=lambda:NS(NXMessageBox=NS(Show=lambda title,kind,text:events.append((kind,text)))))
    view=NS(LockRotations=False,UpdateDisplay=lambda:events.append('refresh'))
    part=NS(Tag=1,ModelingViews=NS(WorkView=view))
    session=NS(IsBatch=False,Parts=NS(Work=part,Display=part),LogFile=NS(WriteLine=lambda line:events.append(('log',line))))
    nx.Session=NS(GetSession=lambda:session)
    ctx=NS(part=part,executed=False,frame_strategy_profile=None,api=NS(p4_config={}),
           plan={'process_lookup':{'counts':{'P4':1}}},automatic_sources={'tool_library':{}})
    def generate(context,api,root):
        assert events[-1]=='dispose'
        assert not context.executed
        events.append('generate')
        context.executed=True
        context.current_job=(root,{})
    monkeypatch.setattr(auto,'generate_current',generate)
    return NS(nx=nx,ctx=ctx,events=events,view=view,session=session)


def test_real_plan_callbacks_cannot_generate_before_disposal(scene,monkeypatch):
    class Select:
        error=None
        def __init__(self,ctx):pass
        def run(self):return 'ok'

    class Plan:
        error=None
        def __init__(self,ctx):
            self.c=ctx
            self.busy=False
            self._planar_ready=True
            self.blocks=dict(enumGenerateType=NS(ValueAsString=current.MODE),buttonOperAll=NS(Show=True),
                             labelInfo=NS(Label=''))
            self.dialog=NS(LaunchInDialogMode=self.launch,Dispose=lambda:scene.events.append('dispose'))
            self.check_current=lambda:scene.events.append('check')
        def refresh_queue_control(self):pass
        def launch(self,mode):
            assert mode=='edit'
            self.preview_error='invalid preview'
            self.refresh_queue_control()
            assert not self.blocks['buttonOperAll'].Show
            assert self.ok()==1 and not self.c.current_requested
            self.preview_error=None
            assert self.apply()==1 and self.clear_pending()==1
            assert not self.c.current_requested and not scene.events
            assert self.ok()==0 and self.c.current_requested
            assert scene.events==['check']
            return 'ok'

    ui=NS(SelectDialog=Select,PlanDialog=Plan,ROOT=Path('synthetic'))
    monkeypatch.setattr(auto,'make_context',lambda *a:(ui,scene.ctx))
    monkeypatch.setattr(auto.xc,'selections',lambda *a:{'tool_library':'library'})
    monkeypatch.setattr(auto.labels,'resource',lambda *a:'synthetic')
    monkeypatch.setattr(current,'finish',lambda *a:['generated'])
    monkeypatch.setitem(sys.modules,'WorkbenchThreads',NS(invalidate=lambda state:None))
    state={}
    assert auto._dialog(None,state,None,scene.nx,None,None)==['generated']
    assert state['xc_last_execution']['attempted']
    assert scene.events==['check','dispose','generate','refresh']


@pytest.mark.parametrize('case',['cancel','not_requested','executed','legacy','dispose_error','launch_error'])
def test_no_accidental_generation(scene,case):
    def launch(mode='legacy'):
        scene.events.append(mode)
        if case=='launch_error':raise RuntimeError('launch')
        scene.ctx.current_requested=case not in ('not_requested','legacy')
        scene.ctx.executed=case=='executed'
        return 'cancel' if case=='cancel' else 'ok'
    def dispose():
        scene.events.append('dispose')
        if case=='dispose_error':raise RuntimeError('dispose')
    dialog=NS(Launch=launch,LaunchInDialogMode=launch,Dispose=dispose)
    if case=='legacy':scene.ctx.api.p4_config=None
    planner=NS(c=scene.ctx,dialog=dialog)
    if case.endswith('_error'):
        with pytest.raises(RuntimeError,match=case.split('_')[0]):
            auto._run_plan(planner,scene.nx,None,{})
    else:
        auto._run_plan(planner,scene.nx,None,{})
    assert scene.events==['legacy' if case=='legacy' else 'edit','dispose']


def test_refresh_skips_swapped_part_and_preserves_committed_result_on_error(scene):
    lines=['generated']
    scene.session.Parts.Display=NS(Tag=2)
    auto.restore_viewport(scene.ctx.part,scene.nx,lines)
    assert not scene.events and '切换' in lines[-1]
    scene.session.Parts.Display=scene.ctx.part
    scene.view.UpdateDisplay=lambda:1/0
    auto.restore_viewport(scene.ctx.part,scene.nx,lines)
    assert lines[0]=='generated' and '刷新未完成' in lines[-1]


def test_locked_view_rotates_after_generation_not_in_other_parts_or_batch(scene):
    scene.view.LockRotations=True
    msg=[]
    scene.session.IsBatch=True
    auto.restore_viewport(scene.ctx.part,scene.nx,msg)
    assert scene.view.LockRotations and not scene.events
    scene.session.IsBatch=False
    scene.session.Parts.Display=NS(Tag=2)
    auto.restore_viewport(scene.ctx.part,scene.nx,msg)
    assert scene.view.LockRotations and not scene.events
    scene.session.Parts.Display=scene.ctx.part
    auto.restore_viewport(scene.ctx.part,scene.nx,msg)
    assert not scene.view.LockRotations and scene.events==['refresh'] and '中键' in msg[-1]


def test_success_uses_status_and_preserves_late_warning(scene):
    ribbon._notify(scene.nx,['已在当前工程生成 2 道工序'])
    assert scene.events[-1][0]=='status'
    assert not any(item[0]=='warning' for item in scene.events)
    ribbon._notify(scene.nx,['工序']*15+['三维复查未通过'])
    kind,text=scene.events[-1]
    assert kind=='warning' and '三维复查未通过' in text
