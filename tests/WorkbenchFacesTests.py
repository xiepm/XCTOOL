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
