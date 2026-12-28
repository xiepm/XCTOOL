"""Native inherited feed diagnostics and exact net-stock pocket regression."""
import json
import os
from pathlib import Path
from types import SimpleNamespace as NS
import pytest
import WorkbenchPreflight as pf
import WorkbenchProcess as process
import WorkbenchRegionPlan as region
import WorkbenchCsvFrame as frame


def test_history_preserves_bound_diagnostic_and_recommendation_veto(tmp_path,monkeypatch):
    rows=[dict(name=name,kind='flat',subtype='CAVITY_MILL',tool_id='T1',tool='flat',
          d=6.,fl=10.,length=50.,flutes=2,radius=0.,rpm=2000.,feed=300.,
          stepdown=.8,stepover=2.,tolerance=.01,allowance=.1) for name in ('A','B')]
    ctx=dict(part=None)
    nx=NS(UF=NS(UFSession=NS(GetUFSession=lambda:None)))
    def snapshot(part,nx,op,*args):
        return dict(record=dict(rows[op.Name=='B']),native=[],unresolved=[])
    def bound(items,context,errors,review):
        current=items[-1]['assessment']
        current['review'].append('UF4003 stored differs')
        review.append(context['name']+' · UF4003 stored differs')
        current['recommendation']=None
    monkeypatch.setattr(process,'snapshot',snapshot)
    monkeypatch.setattr(process,'crosscheck',lambda *args:None)
    monkeypatch.setattr(pf,'_apply_bound_check',bound)
    monkeypatch.setattr(pf,'_assess',lambda *args:dict(review=[],errors=[],recommendation={'code':'X'}))
    region.bind_guard(ctx,nx,{}, {},tmp_path,pf.check(rows))
    for name in ('A','B'):
        frame._frame_path(ctx,nx,NS(Name=name),dict(name=name,source=dict(process_type='13')),
                         lambda c,_,op:c['before_path'](op))
        assert 'frame_path_event' not in ctx
    check=json.loads((tmp_path/'prepath.json').read_bytes())
    assert sorted(check['review'])==[name+' · UF4003 stored differs' for name in ('A','B')]
    assert check['summary']['references']==0
    assert all(v['assessment']['recommendation'] is None for v in check['items'])


@pytest.mark.skipif(not os.environ.get('XC_NET_FRAME_CASE'),reason='Private wide pocket receipt not supplied')
def test_net_wide_pocket_with_directly_bound_library(monkeypatch):
    import WorkbenchMatch as match,WorkbenchCsvPocket as pocket
    import xc_part_process_config as cfg
    p=json.loads(Path(os.environ['XC_NET_FRAME_CASE']).read_bytes())
    bound=p['workbench_binding']['resources']
    root=next(v for v in Path(bound['frame']['path']).parents if v.name=='installed')
    monkeypatch.setattr(match.xc,'INSTALLED_ROOT',root)
    q=match.search(cfg,p,bound,p['process_lookup']['context'])
    row,=frame.selection(q)
    assert [s['line'] for s in row['stages']]==[1152,1153,1154,1155]
    assert pocket.independent(dict(p,process_lookup=q))
    region,top=p['template_matches']
    assert match.stock_reference(p,bound,top)
    for obj,key,value in [(region['rows'][0],'row_sha256','0'*64),
                          (bound['tool_library'],'sha256','0'*64),
                          (region['descriptor'],'width_mm',33.0),
                          (p['config'],'stock_bottom',.1),
                          (p['nx_feature_recognition'],'restored',False)]:
        old=obj[key]
        obj[key]=value
        assert not match.stock_reference(p,bound,top)
        obj[key]=old


@pytest.mark.skipif(not os.getenv('XC_OPEN40'), reason='archived corner trial not supplied')
def test_corner_uses_verified_geometry_and_parent(monkeypatch):
    from copy import deepcopy
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    import verify_trial_parameters as audit
    root = Path(os.environ['XC_OPEN40'])
    result = audit.verify(root)
    assert result['bound_operations'] == 8 and result['production_release'] is False
    folder, = root.glob('output/*/reports/Current/*/current.json')
    docs = {k: json.loads((folder.parent / (k + '.json')).read_bytes())
            for k in ('plan', 'stages', 'parameters', 'preflight')}

    def replay(d):
        ev = d['stages']['auxiliary'][-1]
        assert ev['name'] == 'REST_CORNER_01'
        return audit._corner_config(d, ev, d['parameters']['operations'][-1]['record'],
                                    d['preflight']['items'][-1]['record'])

    local = replay(docs)
    assert (local['cut_feed'], local['approach_feed']) == (90.66, 45.33)
    for fault in ('parent', 'radius', 'tags', 'preflight', 'diameter', 'center'):
        changed = deepcopy(docs)
        ev = changed['stages']['auxiliary'][-1]
        if fault == 'parent':
            ev['after_finish'] = 'REST_TOP'
        elif fault == 'radius':
            ev['radius_mm'] += .001
        elif fault == 'tags':
            next(f for f in changed['plan']['analysis']['faces']
                 if f['tag'] == ev['corner_tags'][0])['sense'] = 1
        elif fault == 'preflight':
            changed['preflight']['items'][-1]['record']['stepdown'] *= 2
        elif fault == 'diameter':
            changed['parameters']['operations'][-1]['record']['d'] = 1.5
        else:
            ev['center_feed'] = changed['parameters']['operations'][-1]['record']['feed'] = 600.
        with pytest.raises((ValueError, KeyError)):
            replay(changed)
