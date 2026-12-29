"""Synthetic V9 through webs. No NX or production data."""
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from test_lane09_web import case, schedule, receipt, web, preflight


def select(plan,job):
    return web.plan(plan,job,{tuple(job['web']['side_axis'])})


@pytest.mark.parametrize('rotate',[False,True])
def test_large_pair_preview_and_live_binding(rotate):
    plan,job=case(rotate)
    plan['config']['automatic']=True
    old=job['web']
    layout=job['web']=select(plan,job)
    assert web.matches(layout,old) and layout['allowance']==1. and layout['automatic_stock']
    assert web.stock_label(layout)=='留 1 mm'
    preview=preflight.candidate_check(None,plan,job,chain=[],preview={})
    assert preview['allowed']
    assert [v['record']['allowance'] for v in preview['items'] if v['record']['name']==web.ROUGH]==[1.]
    rows,_,events=schedule(job,seen=(6,7,8,9,81))
    assert rows[web.ROUGH]['allowance']==events[2]['rough_allowance_mm']==1.
    assert rows[web.FINISH]['ipw_rest'] and not rows[web.FINISH].get('allowance')
    assert plan['config']['finish_allowance']==.2
    with pytest.raises(ValueError):
        schedule(job,seen=(7,8,9,81))


@pytest.mark.parametrize('fault',['bore','steps','span','mount','unknown','thread'])
def test_restricted_automatic_fallback(fault):
    plan,job=case()
    plan['config']['automatic']=True
    bore=job['large'][0]
    if fault=='bore':
        bore['dimensions']['diameter_mm']=37.9
        plan['analysis']['faces'][-1]['radius']=18.95
    if fault=='steps':plan['config']['depth_per_cut']=.8
    if fault=='span':plan['analysis']['edges'][0]['vertices'][0][1]+=.25
    if fault=='mount':job['fixtures'][2]['station']=2
    if fault=='unknown':bore['dimensions']['entry_face_tag']=999
    if fault=='thread':bore['thread_data']=['thread']
    layout=select(plan,job)
    assert layout['allowance']==.2 and '薄余量' in web.stock_label(layout)
    plan['config']['finish_allowance']=1.
    with pytest.raises(ValueError):
        select(plan,job)


def test_bound_readback_and_limits():
    plan,state,audit=receipt()
    job=state['multiside']
    plan['config']['automatic']=True
    job['web']=select(plan,job)
    job['initial_faces'].append(6)
    state['auxiliary'][2]['rough_allowance_mm']=1.
    rec=audit['operations'][2]['record']
    rec.update(allowance=1.,wall_stock=1.,floor_stock=1.)
    assert not web.check_chain(state,audit)
    web.check_request(job,plan,audit)
    rec['wall_stock']=.2
    with pytest.raises(ValueError):web.check_request(job,plan,audit)
    rec['wall_stock']=1.
    plan['config']['automatic']=False
    with pytest.raises(ValueError):web.check_request(job,plan,audit)
    for reserve in (.75,1.2,2.,2.01):
        plan['config']['finish_allowance']=reserve
        with pytest.raises(ValueError):select(plan,job)


def test_wide_schema():
    folder=Path(__file__).resolve().parents[1]/'schemas'
    validator=Draft202012Validator(json.loads((folder/'xc_web.schema.json').read_bytes()))
    example=json.loads((folder/'xc_web.automatic.example.json').read_bytes())
    plan,job=case()
    plan['config']['automatic']=True
    assert example==select(plan,job)
    validator.validate(example)
    for fault in (dict(allowance=.6),dict(allowance=2.),dict(rough_tool='D6-粗')):
        assert not validator.is_valid(dict(example,**fault))
