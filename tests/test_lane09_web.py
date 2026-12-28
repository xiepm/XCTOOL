"""No NX. Use the indexed scheduler and preflight, with a capture in place of the builder."""
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path

import pytest

import WorkbenchIndexed as indexed
import WorkbenchPreflight as preflight
import WorkbenchWeb as web
from WorkbenchWebTests import fixture


def case(rotated=False,machine='5',allowance=.2,wide=True):
    r,job,side=fixture(rotated,2)
    n=next(iter(side))
    def point(x,y,z):
        return [y+41,x-7,z+90] if rotated else [x+41,y-7,z+90]
    faces=r['analysis']['faces']
    faces.append(dict(tag=9,uf_type=22,normal=list(n),point=point(-28,9,8),
                      bounds=point(-28,9,8)+point(24,9,55)))
    diameter=39. if wide else 32.
    radius=diameter/2
    faces.append(dict(tag=81,uf_type=16,sense=-1,radius=radius,uv_bounds=[0.,math.tau,0.,.008],
                      bounds=point(-2-radius,1,32-radius)+point(-2+radius,9,32+radius),
                      direction=[-v for v in n]))
    bore=dict(kind='radial_through_bore',feature_id='B',face_tags=[81],dimensions=dict(
              native_basis='nx_axis_and_end_planes',access_axis=list(n),diameter_mm=diameter,
              entry_face_tag=9,exit_face_tag=4,entry_center_mm=point(-2,9,32),
              end_center_mm=point(-2,1,32),depth_mm=8.,nx_envelope_mm=8.))
    job.update(large=[bore],holes=[],shell=[6,7,8,9],shell_groups={'腹板面':[9]})
    r['config']['setup_binding']['blank']['kind']='auto_block'
    r['config'].update(finish_allowance=allowance,depth_per_cut=1.,stepover=4.,
                       spindle_rpm=3000.,cut_feed=600.,approach_feed=150.,retract_feed=600.)
    r['process_lookup']=dict(items=[bore],tool_library=dict(sha256=web.catalog.V9))
    layout=web.plan(r,job,side)
    frames=indexed.placements(dict(machine=machine,allow_flip=True),web.axes(layout),ordered=True)
    def tool(d,role):
        name='D%d-'%d+role
        return dict(name=name,sourcekind='flat',sha256=web.catalog.V9,teeth=2,
                    selected_id=web.catalog.V9+':'+name,dimensions_mm=dict(D=d,R=0.,L=75.,FL=50.))
    mills=web.tools(layout,[tool(6,'精'),tool(6,'粗'),tool(12,'粗')])
    job.update(web=layout,axes=[f['axis'] for f in frames],fixtures=frames,
               cuts={t['name']:t for t in mills})
    return r,job


def schedule(job,seen=(7,8,9,81)):
    rows={}
    calls=[]
    events=[]
    def mill(name,cutter,tags):
        row=dict(face_tags=tags,axis=frame['axis'])
        tool=job['cuts'][cutter]
        ev=dict(name=name,face_tags=tags,axis=frame['axis'],guard_tag=frame['guard_tag'],
                tool=tool['selected_id'])
        web.apply(job,name,tool,row,ev)
        rows[name]=row
        calls.append(name)
        ev.update(retained=True,length=10.,gouge=dict(completed=True,native_status='1',
                  diagnostics=dict(execution_observed=True,codes=[]),
                  check_scope=dict(holder_requested=True),gouges=0,holder_collisions=0))
        events.append(ev)
    def intermediate():
        calls.append('inspect rough stock')
        return set(seen)
    for frame in job['fixtures']:
        frame['guard_tag']=300+frame['station']
        indexed.regions(job,frame['axis'],mill,intermediate)
    return rows,calls,events


@pytest.mark.parametrize('rotated',[False,True])
@pytest.mark.parametrize('machine,wide,reserve,ipw',[
    ('5',True,.2,True), ('3',True,.2,False), ('5',False,.2,False), ('5',True,.06,False)])
@web.faced_stock_trial()
def test_candidate_and_binding_share_tools_stock_and_order(rotated,machine,wide,reserve,ipw):
    plan,job=case(rotated,machine,reserve,wide)
    before=deepcopy(job)
    groups={}
    report=preflight.candidate_check(None,plan,job,chain=[],preview=groups)
    assert job==before and report['allowed'] and not report['production_release']
    candidates={i['record']['name']:i['record'] for i in report['items']}
    pair=web.side_cuts(job)
    assert [c.input_after for c in pair]==['WEB_BACK' if ipw else None,web.ROUGH]
    rows,calls,events=schedule(job)
    assert list(candidates)==list(rows)==[k for group in groups.values() for k,_ in group]
    assert calls[:5]==['SRC_TOP','WEB_BACK',web.ROUGH,'inspect rough stock',web.FINISH]
    assert len(rows)==6 and all(rows[k]['ipw_rest'] for k in calls[-2:])
    assert bool(rows[web.ROUGH].get('ipw_rest'))==ipw and rows[web.FINISH]['ipw_rest']
    for cut,ev in zip(pair,events[2:4],strict=True):
        name=cut.name
        t=candidates[name]
        assert not t['conditional'] and t['subtype']=='CAVITY_MILL' and t['tool']==cut.cutter
        assert t['tool_id']==ev['tool'] and t['allowance']==rows[name].get('allowance',0.)==cut.allowance
        assert t['stepdown']==1. and t['stepover']==min(.4*t['d'],4.)
        assert (t['rpm'],t['feed'],t['approach_feed'],t['retract_feed'])==(3000.,600.,150.,600.)
        assert rows[name]['index_links'] and rows[name]['face_tags']==[]
        assert not set(rows[name]).intersection({'rest_min','local_links','rest_top'})
        if ipw:assert ev['region']==cut.region


@pytest.mark.parametrize('seen',[(7,8,9),(7,8,81),(7,9,81),()])
def test_missing_stock_stops_before_finishing(seen):
    _,job=case()
    for f in job['fixtures']:f['guard_tag']=11
    calls=[]
    with pytest.raises(ValueError,match='余量'):
        web.run(job,tuple(job['web']['side_axis']),lambda key,*a,**kw:calls.append(key),lambda:set(seen))
    assert calls==[web.ROUGH]


@pytest.mark.parametrize('fault',['new_station','check_body','allowance','finish_tool'])
def test_intermediate_cannot_switch_inputs_before_finish(fault):
    _,job=case()
    for f in job['fixtures']:f['guard_tag']=11
    calls=[]
    def intermediate():
        if fault=='new_station':job['fixtures'][1]['station']=2
        if fault=='check_body':
            for f in job['fixtures']:f['guard_tag']=12
        if fault=='allowance':job['web']['allowance']=.25
        if fault=='finish_tool':job['cuts']['D6-精']['selected_id']+=':new'
        return {7,8,9,81}
    with pytest.raises(ValueError,match='粗铣后装夹'):
        web.run(job,tuple(job['web']['side_axis']),lambda key,*a,**kw:calls.append(key),intermediate)
    assert calls==[web.ROUGH] and 'initial_faces' not in job


@pytest.mark.parametrize('field,value',[
    ('native_basis',None),('entry_face_tag',7),('exit_face_tag',9),('entry_center_mm',None),
    ('end_center_mm',[0.,0.,0.]),('depth_mm',math.nan),('depth_mm',6.)])
@web.faced_stock_trial()
def test_unproven_bore_never_selects_the_faced_stock(field,value):
    _,job=case()
    job['large'][0]['dimensions'][field]=value
    assert web.side_cuts(job)[0].input_after is None


@web.faced_stock_trial()
def test_unequal_shoulder_spans_do_not_authorize_the_new_input():
    _,job=case()
    job['web']['roots'][0]['vertices'][0][1]+=.4
    assert web.side_cuts(job)[0].input_after is None
    job['web']['roots'][0]['vertices'][0][1]=math.nan
    assert web.side_cuts(job)[0].input_after is None


@pytest.mark.parametrize('fault',['missing_guard','other_guard','guard_bool','wrong_tool','face','axis'])
def test_no_fallback_from_broken_binding(fault):
    _,job=case()
    for f in job['fixtures']:f['guard_tag']=11
    row=dict(face_tags=[],axis=job['web']['side_axis'])
    tool=deepcopy(job['cuts']['D12-粗'])
    if fault=='missing_guard':del job['fixtures'][0]['guard_tag']
    if fault=='other_guard':job['fixtures'][1]['guard_tag']=12
    if fault=='guard_bool':job['fixtures'][2]['guard_tag']=True
    if fault=='wrong_tool':tool['selected_id']+=':changed'
    if fault=='face':row['face_tags']=[9]
    if fault=='axis':row['axis']=job['web']['rear_axis']
    with pytest.raises(ValueError):web.apply(job,web.ROUGH,tool,row,{})


def receipt():
    plan,job=case()
    rows,_,events=schedule(job)
    prefix=list(rows)[:3]
    paths={k:dict(clear=True,axis=rows[k]['axis']) for k in prefix}
    stock=dict(status='MESH_GENERATED',operations=len(prefix),motion=dict(unresolved=[],operations=paths))
    state=dict(multiside=job,operations=list(rows),auxiliary=events,original_operations=prefix,original=stock)
    audit=dict(operations=[])
    fields={'Root.InitialType':0,'Root.FinalType':0,'Root.TransferWithinLevelsType':3,
            'TransferBetweenRegionsBuilder.Type':0,'Root.CollisionCheck':True}
    for ev in events:
        name=ev['name']
        d=12. if name==web.ROUGH else 6.
        reserve=rows[name].get('allowance',0.)
        rec=dict(tool_id=ev['tool'],kind='flat',builder='CavityMillingBuilder',ipw_check=True,
                 collision_check=True,d=d,fl=50.,length=75.,radius=0.,allowance=reserve,
                 wall_stock=reserve,floor_stock=reserve,stepdown=1.,stepover=min(.4*d,4.),
                 feed=600.,step_feed=600.,engage_feed=150.,approach_feed=150.,rpm=3000.,
                 retract_feed=600.,departure_feed=600.,depth=16.)
        native=[dict(id=304,value=1),dict(id=351,value=int(rows[name].get('ipw_rest',False))),
                dict(id=355,value=0.)]
        audit['operations'].append(dict(id=name,record=rec,native=native,ncm=dict(fields=fields)))
    return plan,state,audit


def test_saved_mode_is_not_inferred_from_new_geometry():
    with web.faced_stock_trial():
        plan,state,audit=receipt()
    assert web.check_chain(state,audit)
    web.check_request(state['multiside'],plan,audit)
    audit['operations'][2]['native'][1]['value']=0
    with pytest.raises(ValueError,match='毛坯模式'):web.check_chain(state,audit)
    for row in state['auxiliary']:row['region']=web.META[row['name']]
    assert not web.check_chain(state,audit)
    audit['operations'][2]['native'][1]['value']=1
    with pytest.raises(ValueError,match='毛坯模式'):web.check_chain(state,audit)


@pytest.mark.parametrize('fault',['order','guard','prior','allowance','stock','region','skip_finish',
                                  'duplicate','missing_ipw','collision','mode_bool','discard_stock'])
def test_cannot_relabel_or_reorder_stock_evidence(fault):
    with web.faced_stock_trial():
        plan,state,audit=receipt()
    if fault=='order':
        state['operations'].insert(2,'EXTRA')
        state['original_operations']=state['operations'][:4]
    if fault=='guard':state['multiside']['fixtures'][0]['guard_tag']+=1
    if fault=='prior':state['auxiliary'][1]['gouge']['gouges']=1
    if fault=='allowance':audit['operations'][2]['record']['wall_stock']=0.
    if fault=='stock':state['original']['motion']['unresolved']=['WEB_BACK']
    if fault=='region':state['auxiliary'][3]['region']=web.META[web.FINISH]
    if fault=='skip_finish':state['operations'].remove(web.FINISH)
    if fault=='duplicate':audit['operations'].append(audit['operations'][2])
    if fault=='missing_ipw':audit['operations'][3]['native'][1]['value']=0
    if fault=='collision':audit['operations'][2]['record']['collision_check']=False
    if fault=='mode_bool':audit['operations'][2]['native'][1]['value']=True
    if fault=='discard_stock':audit['operations'][3]['native'][2]['value']=.015
    with pytest.raises(ValueError):
        web.check_chain(state,audit)
        web.check_request(state['multiside'],plan,audit)


@pytest.mark.parametrize('key,value',[('rpm',3300.),('feed',650.),('approach_feed',600.),
    ('engage_feed',155.),('step_feed',None),('stepdown',1.1),('stepover',4.),('d',12.),
    ('depth',18.),('length',float('nan')),('fl',True)])
def test_finish_cannot_use_rough_values_or_change_drives(key,value):
    plan,state,audit=receipt()
    audit['operations'][3]['record'][key]=value
    with pytest.raises(ValueError):web.check_request(state['multiside'],plan,audit)


def archive(variable,*,profile=None):
    """Opt in with a local receipt. Never load IPW facets or write a receipt."""
    root=Path(os.environ[variable])
    def read(name,digest=None):
        import re
        assert name in {'current.json','stages.json','plan.json','samples.json','parameters.json','original.cls',
                        'original/comparison.json','original/fine.json','preflight.json','before_labels.cls',
                        'prepath.json','cleanup/material.json'} or re.fullmatch(r'(?:cut_ipw/[0-9]+|cleanup)/(?:comparison|fine)\.json',name)
        raw=(root/name).read_bytes()
        assert digest is None or hashlib.sha256(raw).hexdigest()==digest
        return raw
    info=json.loads(read('current.json'))
    state=json.loads(read('stages.json',info['stages_sha256']))
    audit=json.loads(read('parameters.json',info['parameters_sha256']))
    plan=json.loads(read('plan.json'))
    job=state['multiside']
    result=web.replay(state,read,audit,benchmark=profile is not None)
    if profile is not None:profile.update(result)
    web.check_request(job,plan,audit)
    return info,state,audit,plan,read


@pytest.mark.skipif(not os.getenv('XC_WEB_BASELINE'),reason='optional local archived web receipt')
@web.faced_stock_trial()
def test_archived_web_replay_and_new_candidate():
    info,state,audit,plan,read=archive('XC_WEB_BASELINE')
    job=state['multiside']
    assert not web.check_chain(state,audit)
    pair=web.side_cuts(job)
    assert [c.input_after for c in pair]==['WEB_BACK',web.ROUGH]
    pre=json.loads(read('preflight.json',info['preflight_sha256']))
    planned={item['record']['name']:item['record'] for item in pre['items']}
    for cut in pair:
        tool=job['cuts'][cut.cutter]
        row=dict(axis=job['web']['side_axis'],face_tags=[])
        web.apply(job,cut.name,tool,row,{})
        assert row['ipw_rest'] and planned[cut.name]['tool_id']==tool['selected_id']
        assert row.get('allowance',0.)==planned[cut.name]['allowance']
