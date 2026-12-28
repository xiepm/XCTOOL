"""Pre-CAM checks for the non-strategy multiview generator, without NX."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from jsonschema import Draft202012Validator
from WorkbenchMultisidePreviewTests import legacy_case
import WorkbenchMultiside as multi
import WorkbenchOriginal as original
import WorkbenchPreflightComparison as comparison
import WorkbenchProcess as process
import WorkbenchRegionPlan as schedule


def prepared(p):
    rows=multi.p4.build(p)
    original.prepare(p,rows)
    return rows


@pytest.mark.parametrize('model',['3','4B'])
def test_projection_preserves_source_role_order_and_real_drill_limits(monkeypatch,model):
    p,job=legacy_case(monkeypatch,model)
    old=deepcopy((p,job))
    titles,_,pre=multi.legacy_preview(p,job,with_preflight=True)
    assert old==(p,job)
    rows=prepared(p)
    chain=multi.drills(p,rows,job)
    assert pre==multi.legacy_preflight(None,p,job,rows,chain)
    schema=Path(__file__).resolve().parents[1]/'schemas'/'xc_preflight.schema.json'
    Draft202012Validator(json.loads(schema.read_bytes())).validate(pre)
    assert pre['allowed'] and pre['simulation_only'] and not pre['production_release']
    assert [v['record']['name'] for v in pre['items'] if v['conditional']]==['REST_LANDS','REST_BEVEL']
    records={v['record']['name']:v['record'] for v in pre['items']}
    assert list(records)==list(titles) and len(titles)==12
    for key in ('SRC_FRONT','SRC_BACK','SRC_SIDE','REST_LANDS'):
        r=records[key]
        assert r['ramp_deg']==1 and r['allowance']==r['floor_stock']==r['wall_stock']==0.
        assert r['engage_feed']==150 and r['step_feed']==r['departure_feed']==600
        assert r['in_tolerance']==r['out_tolerance']==r['tolerance']==.001
    assert records['REST_LANDS']['stepover']==records['REST_LANDS']['stepdown']==.8
    assert records['REST_BEVEL']['stepdown']==.016 and records['REST_BOSS']['stepdown']==.025
    assert 'ramp_deg' not in records['REST_BEVEL'] and records['REST_BOSS']['stepover'] is None
    assert records['F1_1']['kind']=='drill' and records['F1_1']['depth']==4.
    assert records['S1_1']['subtype']=='SPOT_DRILLING' and records['S1_1']['kind']=='spot'
    sink=records['B1_2']
    assert sink['subtype']=='COUNTERSINKING' and sink['kind']=='spot'
    assert 'tolerance' not in sink  # inherited from NX, not a shop default
    mapped=dict(sink,subtype='SPOT_DRILLING',builder='HoleDrillingBuilder')
    assert [x['kind'] for x in comparison._changes(sink,mapped)]==['mapped_subtype']
    mapped['builder']='WrongBuilder'
    assert [x['kind'] for x in comparison._changes(sink,mapped)]==['subtype']


@pytest.mark.parametrize('fault',['missing','duplicate','moved','wrong_support','virtual','missing_flutes','bad_feed'])
def test_incomplete_or_changed_bindings_are_rejected_before_setup(monkeypatch,fault):
    p,job=legacy_case(monkeypatch,'3')
    rows=prepared(p)
    chain=multi.drills(p,rows,job)
    if fault=='missing':chain.pop()
    if fault=='duplicate':chain[-1]=chain[0]
    if fault=='moved':chain[0][3]['axis']=multi.BACK
    if fault=='wrong_support':job['fixtures'][-1].update(station=2,support=multi.BACK)
    if fault=='virtual':chain[1][2]['selected_id']='virtual:placeholder'
    if fault=='missing_flutes':del job['cuts']['D6-精']['teeth']
    if fault=='bad_feed':p['config']['cut_feed']=float('nan')
    with pytest.raises(ValueError):multi.legacy_preflight(None,p,job,rows,chain)


@pytest.mark.parametrize('rpm',['2999','NaN'])
def test_machine_limit_stops_execution_before_p4_context(monkeypatch,tmp_path,rpm):
    p,job=legacy_case(monkeypatch,'3')
    part=NS(GetStringUserAttribute=lambda key,_:rpm if key=='XC_MAX_RPM' else '')
    pre=multi.legacy_preview(p,job,part=part,with_preflight=True)[2]
    assert not pre['allowed'] and pre['errors']
    monkeypatch.setattr(multi.p4,'context',lambda *_:pytest.fail('created a setup after failed preflight'))
    state=dict(rows=prepared(p),operations=[])
    with pytest.raises(ValueError,match='预检拒绝'):
        multi.execute(part,None,p,tmp_path,state,job)
    assert json.loads((tmp_path/'preflight.json').read_bytes())==pre
    assert not state.get('preflight_sha256') and not (tmp_path/'prepath.json').exists()


def test_guard_stops_legacy_15_degree_helix_before_calculation(monkeypatch,tmp_path):
    p,job=legacy_case(monkeypatch,'4B')
    pre=multi.legacy_preview(p,job,with_preflight=True)[2]
    state={}
    schedule.seal(pre,tmp_path,state)
    assert state['preflight_sha256']==hashlib.sha256((tmp_path/'preflight.json').read_bytes()).hexdigest()
    nx=NS(UF=NS(UFSession=NS(GetUFSession=lambda:None)))
    ctx=dict(part=None,setup=NS(GenerateToolPath=lambda _:pytest.fail('computed rejected helix')))
    schedule.bind_guard(ctx,nx,p,state,tmp_path,pre)
    rec=dict(pre['items'][0]['record'],ramp_deg=15.)
    monkeypatch.setattr(process,'snapshot',lambda *_:dict(record=rec,unresolved=[]))
    monkeypatch.setattr(process,'crosscheck',lambda *_:None)
    with pytest.raises(ValueError,match='ramp_deg'):
        multi.p4.calculate(ctx,NS(Name='SRC_FRONT'))
    assert not json.loads((tmp_path/'prepath.json').read_bytes())['allowed']
