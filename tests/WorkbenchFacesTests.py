"""Current-part native CAM and datum contracts without a running NX session."""
import math
from types import SimpleNamespace as NS
import pytest
import WorkbenchFaces as faces
import WorkbenchCurrent as current
import WorkbenchCsvMilling as milling


def test_nine_points_follow_bound_stock_and_fallback():
    part={'bounds':[1.,3.,0.,11.,23.,2.]}
    blank={'bounds':[-10.,0.,-1.,14.,30.,4.]}
    points=faces.recommended(dict(body=part,blank=blank))
    assert len(set(points))==9
    assert points[4]==(2.,15.,4.) and points[2]==(14.,0.,4.)
    assert all(z==4. for x,y,z in points)
    assert faces.recommended(dict(body=part,blank=None))[4]==(6.,13.,2.)


@pytest.mark.parametrize('bad',[[],[1,2,3,1,4,6],[1,2,3,4,5,math.inf]])
def test_invalid_extents_have_no_candidates(bad):
    with pytest.raises(ValueError):faces.candidates(bad)


def test_no_out_of_tolerance_body():
    a=dict(area=10.,volume=2.,bounds=[0.,0.,0.,1.,1.,2.],faults=0)
    faces.validate_delta(a,dict(a,volume=2.000001),.001)
    for b in [dict(a,faults=1),dict(a,volume=2.5),dict(a,bounds=[0.,0.,0.,1.,1.,2.03])]:
        with pytest.raises(ValueError):faces.validate_delta(a,b,.01)
    with pytest.raises(ValueError):faces.validate_delta(a,a,.1)


def test_user_mcs_is_not_absolute_model_coordinates():
    lines=['MSYS/110,85,35,1,0,0,0,1,0','GOTO/33,25,-8','CIRCLE/33,25,-8,0,0,1,2']
    ev=dict(source=dict(process_type='13'),segment=dict(center=[143.,110.,35.]),
            effective=dict(target_diameter=10.,target_depth=8.),mcs_origin=[110.,85.,35.])
    tool=dict(parameters=dict(TlDiameterBuilder=6.))
    assert milling.validate_path(lines,ev,tool)==[-8.]
    for alt in [[],['MSYS/110,85,35,0,1,0,1,0,0'],['MSYS/0,0,0,1,0,0,0,1,0'],
                ['MSYS/nan,85,35,1,0,0,0,1,0'],lines[0:1]*2]:
        with pytest.raises(ValueError):milling.validate_path(alt+lines[1:],ev,tool)
    with pytest.raises(ValueError):milling.validate_path(lines+['GOTO/35.001,25,-8'],ev,tool)


def test_only_own_live_part_and_trial_directory_are_eligible(tmp_path):
    p=NS(Tag=11)
    x=NS(IsBatch=False,Parts=NS(Work=p,Display=p))
    nx=NS(Session=NS(GetSession=lambda:x))
    assert not current.allowed(nx,p)
    token=current._active.set((p.Tag,tmp_path.resolve()))
    try:
        assert current.allowed(nx,p,tmp_path/'csv_full')
        assert not current.allowed(nx,p,tmp_path/'elsewhere')
        assert not current.allowed(nx,NS(Tag=42))
        x.Parts.Display=NS(Tag=42)
        assert not current.allowed(nx,p)
    finally:current._active.reset(token)
    assert not current.allowed(nx,p)


def test_warnings_and_missing_checks_stay_visible():
    a=dict(rows=[],stock=dict(name='STOCK'),csv_frame=dict(failures={'H_A':'details'}))
    q=current.summarize(a)
    assert 'STOCK' in q['warnings'] and q['pending']==['H_A']
    assert q['scan']['stock'] is None and q['unresolved'] is None


def good_replay():
    return dict(source='SRC_01',passed=True,matched=True,part_tags=[11],guard_tags=[17],
                original_clsf='abc',source_sha256='abc',path_unchanged=True,
                allowances={k:0. for k in ('PartStock','FloorStock','WallStock','CheckStock')},
                gouge=dict(completed=True,native_status='Checked',gouges=0,holder_collisions=0,
                           diagnostics=dict(execution_observed=True,codes=[]),
                           check_scope=dict(holder_requested=True,parametric_tool=True)))


def test_independent_replay_is_bound_to_body_paths_fixture_and_allowances():
    item=good_replay()
    assert current.replay_valid('SRC_01',item,11)
    for change in (dict(path_unchanged=False),dict(guard_tags=[11]),dict(part_tags=[16]),
                   dict(guard_tags=[]),dict(original_clsf=None),dict(original_clsf='different'),
                   dict(matched=False),dict(allowances={}),dict(allowances=dict(item['allowances'],FloorStock=.1))):
        assert not current.replay_valid('SRC_01',dict(item,**change),11)
    for k,v in [('holder_collisions',1),('gouges',1),('completed',False),('native_status','NotChecked')]:
        assert not current.replay_valid('SRC_01',dict(item,gouge=dict(item['gouge'],**{k:v})),11)
    item['gouge']['diagnostics']['codes'].append('FEATURE_BOX_FAILED')
    assert not current.replay_valid('SRC_01',item,11)


def test_current_report_keeps_primary_warning_and_snapshot(tmp_path):
    import json,hashlib
    job=tmp_path/'reports'/'Current'/'XC_one'
    (job/'current_full').mkdir(parents=True)
    data=dict(expected=['SRC_01'],checks={'SRC_01':dict(good_replay(),verified=True)})
    raw=json.dumps(data).encode()
    (job/'current_full'/'checks.json').write_bytes(raw)
    info=dict(mode='整件',operations=['SRC_01'],part_name='test<file>',replay=dict(
            passed=['SRC_01'],pending=[],transient=[],sha256=hashlib.sha256(raw).hexdigest()),
            warnings={'SRC_01':['FEATURE_BOX_FAILED']},scan=dict(stock=0,missing=None,
            boundary_or_nonmanifold_edges=0),recut_count=0,recut='未执行',held=[],unresolved=[])
    info['report_sha256']=current.write_report(job,info)
    event=dict(mode='current_part',directory=str(job),result=info)
    state=dict(xc_last_execution=event)
    path=current.report_file(state,tmp_path)
    page=path.read_text('utf8')
    assert '特征框创建失败' in page and '1 / 1 道通过' in page
    assert 'test&lt;file&gt;' in page and '疑似缺料点 未查' in page
    with pytest.raises(ValueError):current.report_file(state,tmp_path/'different')
    path.write_text('changed',encoding='utf8')
    with pytest.raises(ValueError):current.report_file(state,tmp_path)
    (job/'current_full'/'checks.json').write_bytes(b'{}')
    with pytest.raises(ValueError):current.write_report(job,info)
