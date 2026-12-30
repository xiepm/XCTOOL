"""Negative controls for handoff. No synthetic result is a production release."""
import copy
from types import SimpleNamespace
import pytest
import WorkbenchHandoff as h
import WorkbenchMicroTrial as micro


def case():
    ops=['face','pilot','back']
    axes=[[0,0,1],[0,0,-1]]
    groups=[dict(id='front',operations=ops[:2],support=axes[0]),
            dict(id='back',operations=ops[2:],support=axes[1])]
    mounts=[dict(station=i,axis=a,support=a,guard_tag=i+50) for i,a in enumerate(axes,1)]
    reviews=[dict(m,operations=g['operations'],replayed=len(g['operations'])) for g,m in zip(groups,mounts)]
    scans=[dict(sample_count=20,face_count=8,offset_mm=d,stock=0,missing=0,boundary_or_nonmanifold_edges=0)
           for d in (.18,.06)]
    info=dict(operations=ops,mode='多面参数化',stations=groups,production_release=False,held=[],pending=[],
              warnings={},unresolved=[],replay=dict(passed=ops),fixed_axis=dict(checks=scans),station_review=reviews)
    state=dict(operations=ops,production_release=False,final_verification='cleanup',cleanup=dict(motion=dict(unresolved=[])),
               multiside=dict(fixtures=mounts))
    entries={n:dict(axis=v['axis'],guard_tag=v['guard_tag']) for v in reviews for n in v['operations']}
    return dict(state=state,info=info,entries=entries)


def test_split_keeps_program_and_excludes_duplicate_chains():
    refs=case()
    before=copy.deepcopy(refs)
    row=dict(feature_id='H1',identity='same',operations=['pilot'])
    assert h._scope(refs,[row])==2 and refs==before
    with pytest.raises(ValueError,match='重复孔链'):
        h._scope(refs,[row,dict(row,feature_id='H2',operations=['back'])])
    with pytest.raises(ValueError,match='跨站'):
        h._scope(refs,[dict(row,operations=['pilot','back'])])


@pytest.mark.parametrize('change',[
    lambda a:a['info']['fixed_axis']['checks'][1].update(missing=1),
    lambda a:a['info']['fixed_axis']['checks'][0].update(stock=1),
    lambda a:a['info']['fixed_axis']['checks'][0].update(boundary_or_nonmanifold_edges=1),
    lambda a:a['info']['fixed_axis']['checks'][0].update(offset_mm=.17),
    lambda a:a['state']['cleanup']['motion']['unresolved'].append('pilot'),
    lambda a:a['info']['stations'][1].update(support=[0,0,1]),
    lambda a:a['info']['stations'][0]['operations'].reverse(),
    lambda a:a['info']['station_review'][1].update(guard_tag=51),
    lambda a:a['info']['station_review'][1].update(replayed=0),
    lambda a:a['entries']['back'].update(axis=[1,0,0]),
    lambda a:a['info'].update(production_release=True),
    lambda a:a['info'].update(pending=['back']),
    lambda a:a['info'].update(held=['H']),
])
def test_unknown_or_changed_is_blocked(change):
    refs=case()
    change(refs)
    with pytest.raises(ValueError):
        h._scope(refs,[])


def test_no_generation_without_upstream_ipw(monkeypatch):
    import WorkbenchMaterial as mat
    calls=[]
    from contextlib import contextmanager
    @contextmanager
    def prefs(cfg): yield {}
    monkeypatch.setattr(mat,'_runtime',lambda:(None,prefs))
    monkeypatch.setattr(mat,'require_ipw_preferences',lambda *a,**k:None)
    monkeypatch.setattr(mat,'valid_path',lambda op:True)
    setup=SimpleNamespace(Delete3dWorkpieces=lambda ops:None,GenerateToolPath=lambda ops:calls.append('cut'))
    ops=[SimpleNamespace(Name=n,CanGenerateIpw=lambda:(True,None),
           GenerateIpw=lambda a,b:calls.append((a,b))) for n in ['one','two','three']]
    for bad in [None,(3,{})]:
        with pytest.raises(ValueError):h._rebuild(setup,ops,dict(split=2,checkpoint=bad))
    assert calls==[]
    h._rebuild(setup,ops,dict(split=2,checkpoint=(1,{})))
    assert calls==[(True,True),(True,True),'cut',(True,True)]
    calls.clear()
    ops[1].CanGenerateIpw=lambda:(False,'blocked')
    with pytest.raises(ValueError):h._rebuild(setup,ops,dict(split=2,checkpoint=(1,{})))
    assert calls==[(True,True)]


def test_transfer_caps():
    cfg=dict(cut_feed=250.,approach_feed=100.,retract_feed=900.)
    assert micro.air_transfer(cfg)==100.
    assert micro.air_transfer(dict(cfg,feed_max=80.))==80.
    for bad in (0.,float('nan'),float('inf'),True,-1):
        with pytest.raises(ValueError):micro.air_transfer(dict(cfg,approach_feed=bad))
