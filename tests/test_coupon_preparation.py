"""Exercise the batch/interactive handoff with no NX process or CAM side effects."""
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS
import runpy
import sys
import pytest

@pytest.fixture
def handoff(monkeypatch):
    module=ModuleType('NXOpen')
    monkeypatch.setitem(sys.modules,'NXOpen',module)
    for key in ('UF','Layer','CAM'):
        sub=ModuleType('NXOpen.'+key)
        setattr(module,key,sub)
        monkeypatch.setitem(sys.modules,sub.__name__,sub)
    call=runpy.run_path(str(Path(__file__).with_name('NxCouponCam.py')))['plan_with_preparation']
    body=NS(Tag=11,GetFaces=lambda:[NS(Tag=9),NS(Tag=2)])
    ctx=NS(api=NS())
    proof=dict(body_tag=11,face_tags=[2,9],after=2)
    return call,body,ctx,proof

@pytest.mark.parametrize('trace',[False,True])
def test_review_follows_dialog(handoff,trace):
    call,body,ctx,proof=handoff
    if trace:proof['face_trace']={'scope':'NX_session'}
    def plan(action):
        assert action=='plan' and ctx.api.preparation is proof and ctx.body is body
        r={'face_review':{}}
        if trace:r['face_trace']=dict(proof['face_trace'])
        return r
    ctx.invoke=plan
    assert 'face_review' in call(ctx,body,proof)

@pytest.mark.parametrize('bad',[{'body_tag':4},{'face_tags':[2,8]},{'after':3}])
def test_stale_inventory_never_plans(handoff,bad):
    call,body,ctx,proof=handoff
    with pytest.raises(ValueError,match='inventory changed'):
        call(ctx,body,dict(proof,**bad))

def test_dropped_trace_never_generates(handoff):
    call,body,ctx,proof=handoff
    ctx.invoke=lambda action:{'face_review':{}}
    with pytest.raises(ValueError,match='snapshot'):
        call(ctx,body,dict(proof,face_trace={'scope':'NX_session'}))

@pytest.fixture
def claim(handoff):
    return handoff[0].__globals__['claim_trial']

@pytest.mark.parametrize('old',['{}','{"complete":false}','{"complete":true}'])
def test_never_inherit_existing_success_or_failure(claim,tmp_path,old):
    dest=tmp_path/'one'
    dest.mkdir()
    (dest/'run.json').write_text(old,encoding='utf8')
    with pytest.raises(FileExistsError,match='fresh output'):
        claim(tmp_path,{'key':'one'})
    assert (dest/'run.json').read_text('utf8')==old

def test_exclusive_case_and_no_reuse(claim,tmp_path):
    case={'key':'A_1'}
    assert claim(tmp_path,case)==tmp_path/'A_1'
    with pytest.raises(FileExistsError):claim(tmp_path,case)

@pytest.mark.parametrize('bad',['',' ','.','..','D:shared','one/two','one\\two'])
def test_single_directory_per_job(claim,tmp_path,bad):
    with pytest.raises(ValueError):claim(tmp_path,{'key':bad})

def test_isolated_only_with_private_database_and_one_owner(claim,tmp_path):
    case={'key':'pair','isolated':True}
    with pytest.raises(ValueError,match='private tool'):claim(tmp_path,case)
    db=tmp_path/'pair/reports/Current/XC_batch/solid_tools/metric/tool_database.dat'
    db.parent.mkdir(parents=True)
    db.write_bytes(b'fixture')
    assert claim(tmp_path,case)==tmp_path/'pair'
    with pytest.raises(FileExistsError):claim(tmp_path,case)
