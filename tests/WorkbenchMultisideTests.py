"""Public synthetic tests, independent of customer part paths and tags."""
from types import SimpleNamespace
import pytest
import WorkbenchMultiside as multi
import WorkbenchMachine as machine
import WorkbenchPassages as passage
import WorkbenchCatalogCutters as catalog

X,Y=(1,0,0),(0,1,0)

@pytest.mark.parametrize('axis,model,stations',[
    (X,'3',3),(Y,'3',3),(X,'4A',3),(X,'4B',2),(Y,'4A',2),(Y,'4B',3),
    (X,'4C',3),(X,'5',2),(Y,'5',2)])
def test_axis_does_not_imply_permission_to_flip(axis,model,stations):
    context=dict(machine=model,allow_flip=False)
    assert not multi.setups(context,axis)
    context['allow_flip']=True
    job=multi.setups(context,axis)
    assert [a['station'] for a in job]==[1,2,stations]
    assert job[-1]['support']==(machine.BACK if stations==2 else axis)
    assert not multi.setups(context,[.6,.8,0])


def test_manual_reclamp_is_bound_to_the_actual_guard_and_axis():
    ctx=dict(machine='3',allow_flip=True)
    frames=multi.setups(ctx,X)
    for i,f in enumerate(frames):f['guard_tag']=i+10
    proof=dict(operations={'A':dict(axis=X)})
    result=dict(rows=[],multiside=dict(axes=[machine.Z,machine.BACK,X],fixtures=frames),
                original=dict(motion=proof),auxiliary=[dict(name='A',axis=X,guard_tag=12)])
    operations=[SimpleNamespace(Name='A')]
    machine.verify_result(ctx,result,operations)
    with pytest.raises(ValueError):machine.verify_result(dict(ctx,allow_flip=False),result,operations)
    proof['operations']['A']['axis']=Y
    with pytest.raises(ValueError):machine.verify_result(ctx,result,operations)
    proof['operations']['A']['axis']=X
    result['auxiliary'][0]['guard_tag']=11
    with pytest.raises(ValueError):machine.verify_result(ctx,result,operations)


def test_inside_membrane_and_remote_wall_are_distinct():
    np=pytest.importorskip('numpy')
    hole=dict(axis=X,center=(0,0,0),diameter=3.,feature_id='A')
    wall=[(-3,1.5,-2),(-6,1.5,0),(-3,1.5,2)]
    def cap(x):
        return [(x,-3,-3),(x,3,-3),(x,0,3)]
    def check(*triangles,**kw):
        return passage.check(np.array([wall,*triangles],float),dict(hole,**kw),.06)['passed']
    assert not check(cap(-12))
    assert check(cap(-12),exit_mm=7.15)
    assert not check(cap(-12),cap(-7),exit_mm=7.15)
    assert not check(cap(-7.15),exit_mm=7.15)
    assert not check(cap(-1),exit_mm=7.15)
    assert not check([(-7,-3,-3),(-8,3,-3),(-7,0,3)],exit_mm=7.15)
    with pytest.raises(ValueError):check(cap(-12),exit_mm=float('nan'))


def test_conservative_tip_mapping_and_spot_reach():
    t=catalog.spec('9055010083000')
    assert t['dimensions_mm']['L']==t['physical_length_mm']+t['tip_projection_mm']
    assert t['minimum_bore_mm']==2*t['tip_projection_mm']
    assert catalog.fields(t)['TlPointAngBuilder']==90
    assert catalog.spec('9007230060000')['dimensions_mm']['FL']==16.


def test_missing_or_transient_replay_never_resolves_region():
    info=dict(warnings={},pending=[],unresolved=[])
    state=dict(multiside={},operations=['A'])
    for replay in (dict(pending=['A']),dict(pending=[],transient=['A']),dict(pending=[],transient=[],passed=[])):
        assert not multi.resolved(state,info,replay)
    assert not multi.plan({'process_lookup':{}})


@pytest.mark.parametrize('failed',['stock','guard','builder','virtual','direction','passage','warning','stale'])
def test_group_is_held_if_either_of_two_shared_cuts_lacks_evidence(failed):
    axes=[machine.Z,machine.BACK]
    entries=[dict(name=name,axis=axes[i],guard_tag=i+1,retained=True,tool='library:1',
                  native_builder='CavityMillingBuilder') for i,name in enumerate(('front','back'))]
    fixtures=[dict(axis=v['axis'],guard_tag=v['guard_tag']) for v in entries]
    job=dict(items=[dict(feature_id='outer')],fixtures=fixtures,links={'outer':['front','back']},
             confirmed={'outer':True})
    move={v['name']:dict(axis=v['axis'],clear=True) for v in entries}
    state=dict(rows=[],auxiliary=entries,operations=['front','back'],passages=[dict(passed=True)],
               multiside=job,final_verification='cleanup',planar_recut=dict(status='clear'),
               cleanup=dict(motion=dict(operations=move)))
    info=dict(warnings={},unresolved=[],pending=[])
    replay=dict(passed=['front','back'],pending=[],transient=[])
    assert multi.resolved(state,info,replay)=={'outer'}
    if failed=='stock':job['confirmed']['outer']=False
    if failed=='guard':entries[1]['guard_tag']=1
    if failed=='builder':entries[1].pop('native_builder')
    if failed=='virtual':entries[1]['tool']='virtual:test'
    if failed=='direction':move['back']['axis']=X
    if failed=='passage':state['passages'][0]['passed']=False
    if failed=='warning':info['warnings']={'back':[1]}
    if failed=='stale':replay['transient'].append('back')
    assert not multi.resolved(state,info,replay)


def test_all_milling_and_drilling_headers_share_the_datum():
    text='TOOL PATH/A,TOOL,MILL\nMSYS/2,3,4,1,0,0,0,1,0\nTOOL PATH/B,TOOL,DRILL\nMSYS/2,3,4,0,0,1,1,0,0\n'
    multi.verify_origins(text,['A','B'],[2,3,4])
    for altered in (text.replace('2,3,4,0','0,0,0,0'),text.replace('PATH/B','PATH/A'),text.replace('MSYS','OMITTED')):
        with pytest.raises(ValueError):multi.verify_origins(altered,['A','B'],[2,3,4])
