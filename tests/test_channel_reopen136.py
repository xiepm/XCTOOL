"""Offline checks for both channel IPW prefixes and the +Y two-tool entry."""
from contextlib import nullcontext
import hashlib
import json
import sys
from types import SimpleNamespace as NS

import pytest

from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/p) for p in ('src','runtime/xc','runtime/p08','tests')]
import WorkbenchCatalogCutters as catalog
import WorkbenchDatum as datum
import WorkbenchIndexedEntry as entry
import WorkbenchMaterial as material


def sha(data):
    return hashlib.sha256(data).hexdigest()


def channel(dia=8):
    names = ['SRC_FRONT', 'SRC_BACK', 'ROUGH_SIDE', 'FINISH_SIDE']
    axis = [0., 1., 0.]
    plan = dict(config=dict(setup_binding=dict(blank=dict(kind='auto_block',
                bounds=[-34., 0., -24., 34., 19., 24.]))))
    pair = dict(rough=f'D{dia}-粗', finish='D6-精', allowance=.2)
    job = dict(strategy='channel', channel_pair=pair, origin=[0.,19.,0.], cuts={}, side=axis,
               fixtures=[dict(axis=axis, support=axis, guard_tag=44, station=2)])
    state = dict(multiside=job, operations=names, final_verification='cleanup', auxiliary=[])
    rows, blocks = [], []
    for key in names[:2]:
        rows.append(dict(id=key))
        state['auxiliary'].append(dict(name=key, retained=True))
        blocks.append(f'TOOL PATH/{key},TOOL,FACE\nEND-OF-PATH\n'.encode())
    for key, role, size in zip(names[2:], ('rough', 'finish'), (dia, 6)):
        uid = pair[role+'_id'] = catalog.V9+':'+role
        job['cuts'][pair[role]] = dict(selected_id=uid)
        state['auxiliary'].append(dict(name=key, axis=axis, guard_tag=44, tool=uid, retained=True))
        fields = {'Root.InitialType':0, 'Root.FinalType':0, 'Root.TransferWithinLevelsType':3,
                  'Root.CollisionCheck':True, 'TransferBetweenRegionsBuilder.Type':0,
                  'EngageClosedAreaBuilder.HeightBuilder':dict(unit='mm',value=.45),
                  'EngageClosedAreaBuilder.EngRetType':3, 'EngageClosedAreaBuilder.HeightFrom':1,
                  'Root.TransferWithinLevelsSafeDistanceBuilder':dict(unit='mm',value=3.),
                  'TransferBetweenRegionsBuilder.SafeDistanceBuilder':dict(unit='mm',value=3.)}
        record = dict(tool='T_'+role, tool_id=uid, kind='flat', d=size, radius=0., tolerance=.001,
                      ipw_check=True, collision_check=True, closed_helix_setting=1., closed_ramp_setting=1.,
                      engage_feed=150., approach_feed=150., stepdown=1.)
        rows.append(dict(id=key, record=record, ncm=dict(fields=fields),
                         native=[dict(id=304,value=1),dict(id=351,value=int(role=='finish'))]))
        blocks.append((f'TOOL PATH/{key},TOOL,T_{role}\nTLDATA/MILL,{size},0,75,0,0\n'
                       'MSYS/0,19,0,1,0,0,0,0,1\nRAPID\nGOTO/2.6562,-1.9156,10,0,0,1\n'
                       'FEDRAT/MMPM,150\nGOTO/2.6562,-1.9156,0.4500\n'
                       'CIRCLE/0,-2.4,-.8,0,0,-1,2.7,0.002,0.5,6,0,TIMES,5\n'
                       'GOTO/0,0.3,-0.8\nEND-OF-PATH\n').encode())
    files = {'before_labels.cls':b''.join(blocks), 'samples.json':b'{"42": [[1,2,3]]}'}
    for tag,event in enumerate(state['auxiliary'],1):
        event['gouge']=dict(tag=tag)
    state['cleanup'] = dict(clsf_sha256=sha(files['before_labels.cls']))
    for stage, count in [('original',1), ('channel_rough',3)]:
        prefix = state[stage+'_operations'] = names[:count]
        path = files[stage+'.cls'] = b''.join(blocks[:count])
        y = 19.-count
        data = files[stage+'/final_ipw.json'] = json.dumps(dict(units='mm', source='NX_native_toolpath_IPW',
                triangles=[[[-5., y, -5.],[5., y, -5.],[1., y, 5.]]])).encode()
        mesh = dict(file_sha256=sha(data), triangles=1, serialized_bytes=len(data))
        scan = dict(mesh_sha256=sha(data), triangles=1, missing=0, boundary_or_nonmanifold_edges=0,
                    sample_count=1, faces={'42':dict(count=1)}, offset_mm=.18)
        files[stage+'/comparison.json'] = json.dumps(scan).encode()
        files[stage+'/fine.json'] = json.dumps(dict(scan,offset_mm=.06)).encode()
        motion = dict(unresolved=[], operations={n:dict(clear=True) for n in prefix})
        state[stage] = dict(mesh=mesh, status='MESH_GENERATED', motion=motion, operations=count,
                            clsf_sha256=sha(path), residual=scan)
        files[stage+'/material.json'] = json.dumps(dict(mesh=mesh, status='MESH_GENERATED',
             profile=material.multiside_initial_profile(), production_release=False, checkpoint_removed=True,
             cache_reset=dict(paths_unchanged=True,status='CLEARED'),
             operations=[dict(name=n,status='GENERATED',tag=i) for i,n in enumerate(prefix,1)])).encode()
    return state, plan, dict(operations=rows), files


def reader(files):
    def read(key, digest):
        raw = files[key]
        if digest is not None and sha(raw)!=digest:
            raise ValueError('changed '+key)
        return raw
    return read


@pytest.mark.parametrize('diameter', [8,6])
def test_channel_entry_reuses_orthogonal_helix_checker(diameter):
    state, plan, audit, files = channel(diameter)
    raw = files['before_labels.cls']
    result = entry.verify(state,plan,audit,raw)
    assert [q['id'] for q in result] == list(entry.CHANNEL)
    assert all(q['above_blank']==1 and abs(q['max_ramp_deg']-1.)<=.001 for q in result)
    # New channel pairs may not claim the historical height bypass.
    with pytest.raises(ValueError):
        entry.verify(state,plan,audit,raw,historical=True)
    assert entry.targets(dict(multiside=dict(strategy='channel'),operations=['SRC_SIDE']))==()
    assert entry.targets(dict(multiside=dict(strategy='prismatic',web=dict(side_axis=[0.,-1.,0.]))))==entry.WEB
    mark = entry.distance((0.,0.),(0.,0.))
    assert entry.covers(0.,0.,1.,[(0.,mark,4.)],3.)
    assert not entry.covers(0.,0.,1.,[(0.,mark,3.)],4.)


@pytest.mark.parametrize('change', [
    lambda s,a:s['auxiliary'][2].update(guard_tag=45),
    lambda s,a:s['multiside']['fixtures'][0].update(support=[0.,0.,1.]),
    lambda s,a:s['multiside'].pop('channel_pair'),
    lambda s,a:s['multiside'].update(strategy='prismatic'),
    lambda s,a:s['multiside']['channel_pair'].update(rough_id='changed'),
    lambda s,a:a[-1]['native'][1].update(value=0),
    lambda s,a:a[-2]['record'].update(d=6.),
    lambda s,a:a[-1]['record'].update(closed_helix_setting=15.),
    lambda s,a:a[-2]['ncm']['fields']['EngageClosedAreaBuilder.HeightBuilder'].update(value=3.),
    lambda s,a:a[-1]['ncm']['fields'].update({'Root.TransferWithinLevelsType':0}),
])
def test_no_entry_bypass_by_mixed_guard_changed_ipw_or_parameters(change):
    state, plan, audit, files = channel()
    change(state,audit['operations'])
    with pytest.raises(ValueError):
        entry.verify(state,plan,audit,files['before_labels.cls'])


def test_checked_hash_alone_does_not_prove_helix_angle():
    state, plan, audit, files = channel()
    raw = files['before_labels.cls'].replace(b'TIMES,5',b'TIMES,4')
    state['cleanup']['clsf_sha256'] = sha(raw)
    with pytest.raises(ValueError,match='坡角'):
        entry.verify(state,plan,audit,raw)


def with_drop(name,x,y,*,first=11.,last=8.,mode='FEDRAT/150',shift=0.,terminal=False):
    """A split NX approach in the +Y frame of the J008 trials."""
    state,plan,audit,files=channel()
    plan['config']['setup_binding']['blank']['bounds']=[-176.,-1.,-25.,176.,21.,26.]
    state['multiside']['origin']=[0.,10.,26.]
    raw=files['before_labels.cls'].replace(b'MSYS/0,19,0,',b'MSYS/0,10,26,')
    raw=raw.replace(b'GOTO/2.6562,-1.9156,10,',b'GOTO/2.6562,-1.9156,21,')
    raw=raw.replace(b',0.4500\n',b',11.4500\n').replace(b',-.8,',b',10.2,').replace(b',-0.8\n',b',10.2\n')
    audit['operations'][state['operations'].index(name)]['record']['feed']=600.
    lines=(f'RAPID\nGOTO/{x},{y},21\n{mode}\nGOTO/{x},{y},{first}\n'
           f'GOTO/{x+shift},{y},{last}\n')
    if not terminal:
        lines+=f'FEDRAT/600\nGOTO/{x+1},{y},{last}\n'
    pos=raw.index(b'END-OF-PATH',raw.index(b'TOOL PATH/'+name.encode()+b','))
    raw=raw[:pos]+lines.encode()+raw[pos:]
    state['cleanup']['clsf_sha256']=sha(raw)
    return state,plan,audit,raw


@pytest.mark.parametrize('name,x,y,options',[
    ('FINISH_SIDE',-172.2762,-5.,{}),      # C: 2 mm nominal radial clearance
    ('ROUGH_SIDE',179.,-3.,{}),            # outside the corner by sqrt(18)-4 mm
    ('FINISH_SIDE',179.011,25.,{}),        # D6 clears where D8 would not
    ('ROUGH_SIDE',0.,25.,dict(first=15.,last=11.151)),
    ('ROUGH_SIDE',0.,55.011,dict(terminal=True)),
])
def test_open_feed_requires_full_tip_outside_initial_block(name,x,y,options):
    result=entry.verify(*with_drop(name,x,y,**options))
    assert [q['above_blank'] for q in result]==[1,1]


@pytest.mark.parametrize('x,y,options',[
    (179.3234,-.8946,dict(first=9.6864,last=9.2364)), # B: centre outside, disk inside
    (95.2484,-.8946,dict(first=9.6864,last=9.2364)),
    (179.011,25.,{}),
    (0.,55.01,{}),                        # a tangent to the enlarged disk is insufficient
    (0.,25.,dict(first=15.,last=11.15)),
    (0.,25.,dict(first=15.,terminal=True)),
    (0.,-5.,dict(shift=1.)),
    (0.,-5.,dict(mode='RAPID')),
    (0.,-5.,dict(mode='FEDRAT/600')),
])
def test_channel_rejects_unproved_or_uncontrolled_straight_approach(x,y,options):
    with pytest.raises(ValueError,match='直降'):
        entry.verify(*with_drop('ROUGH_SIDE',x,y,**options))


@pytest.mark.parametrize('stage', ['original','channel_rough'])
@pytest.mark.parametrize('fault', ['order','tag','partial','material','motion','hash','path','missing','fine'])
def test_resigned_but_mismatched_checkpoint_cannot_replace_the_saved_prefix(stage,fault):
    state, _, _, files = channel()
    record = state[stage]
    if fault=='order':
        state[stage+'_operations'][0]='OTHER'
    elif fault=='tag':
        name=stage+'/material.json'
        data=json.loads(files[name])
        data['operations'][-1]['tag']=99
        files[name]=json.dumps(data).encode()
    elif fault=='partial':
        record['operations']-=1
    elif fault=='material':
        name=stage+'/material.json'
        data=json.loads(files[name])
        data['profile']['ipw']['needle_count']=4000
        files[name]=json.dumps(data).encode()
    elif fault=='motion':
        record['motion']['unresolved']=['BAD']
    elif fault=='hash':
        files[stage+'/final_ipw.json']+=b'\n'
    elif fault=='path':
        files[stage+'.cls']+=b'\n'
        record['clsf_sha256']=sha(files[stage+'.cls'])
    else:
        name=stage+'/fine.json'
        scan=json.loads(files[name])
        if fault=='missing':scan['missing']=1
        else:scan['mesh_sha256']='0'*64
        files[name]=json.dumps(scan).encode()
    with pytest.raises(ValueError):
        entry.channel_checkpoints(state,reader(files),files['before_labels.cls'])


def test_replay_generates_both_ipws_in_order_before_finishing(monkeypatch):
    state, _, audit, files = channel()
    calls=[]
    proof=NS(check_chain=lambda st,a:calls.append(('check',st is state and a is audit)),
             stock=lambda st,scans:calls.append(('stock',tuple(v['offset_mm'] for v in scans))))
    monkeypatch.setitem(sys.modules,'WorkbenchChannelProof',proof)
    points=datum._stock_checkpoint(state,reader(files),audit)
    profile=material.multiside_initial_profile()
    assert points==((1,profile),(3,profile)) and calls==[('check',True),('stock',(.18,.06))]
    setup=NS(Delete3dWorkpieces=lambda ops:calls.append(('reset',len(ops))),
             GenerateToolPath=lambda ops:calls.append(('path',ops[0].Name)))
    ops=[NS(Name=n,CanGenerateIpw=lambda:(True,''),GenerateIpw=lambda *_,k=n:calls.append(('ipw',k)))
         for n in state['operations']]
    monkeypatch.setattr(material,'valid_path',lambda op:True)
    monkeypatch.setattr(material,'_runtime',lambda:(None,lambda _:nullcontext()))
    datum._regenerate_bound(setup,ops,points)
    assert calls[2:]==[('reset',4),('path','SRC_FRONT'),('reset',1),('ipw','SRC_FRONT'),
                      ('path','SRC_BACK'),('path','ROUGH_SIDE'),('reset',3),('ipw','SRC_FRONT'),
                      ('ipw','SRC_BACK'),('ipw','ROUGH_SIDE'),('path','FINISH_SIDE')]
    calls.clear()
    with pytest.raises(ValueError):
        datum._regenerate_bound(setup,ops,points[::-1])
    assert not calls
    ops[2].CanGenerateIpw=lambda:(False,'bad rough IPW')
    with pytest.raises(ValueError,match='bad rough IPW'):
        datum._regenerate_bound(setup,ops,points)
    assert ('path','FINISH_SIDE') not in calls
