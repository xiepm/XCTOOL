"""Air-feed separation is a trial only. The CLSF must also prove clearance."""
import math
import pytest
import WorkbenchEntryAudit as entry
import WorkbenchMicroTrial as micro
import WorkbenchIndexed as indexed
import WorkbenchIntersection as ui


def case():
    row=dict(d=.2,fl=.3,kind='micro',name='REST_MARK',subtype='CAVITY_MILL',
             engage_feed=.6,departure_feed=.6,approach_feed=.6,retract_feed=.6,
             feed=2.4,step_feed=2.4,feed_max=200.)
    cfg=dict(approach_feed=150.,retract_feed=250.,cut_feed=300.)
    proof=dict(reference={'code':micro.MSE},production_release=False,simulation_only=True)
    return row,cfg,proof


def test_transfer_is_bounded_and_preserves_contact_speeds():
    row,cfg,proof=case()
    row.update(feed_max=130.)
    micro.split_air(row,cfg,proof)
    assert row['approach_feed']==proof['air_transfer_mm_min']==130.
    assert row['retract_feed']==row['departure_feed']==.6
    assert row['engage_feed']==row['departure_feed']==.6
    assert row['feed']==row['step_feed']==2.4
    row,cfg,proof=case()
    cfg['feed_max']=2.4
    micro.split_air(row,cfg,proof)
    assert 'air_transfer_mm_min' not in proof
    assert row['approach_feed']==.6


@pytest.mark.parametrize('bad',[None,0,True,float('nan'),-1])
def test_no_air_feed_without_trusted_limits(bad):
    row,cfg,proof=case()
    cfg['approach_feed']=bad
    with pytest.raises(ValueError):
        micro.split_air(row,cfg,proof)
    assert row['engage_feed']==row['approach_feed']==.6


def test_no_substitute_trial():
    row,cfg,proof=case()
    proof['reference']['code']=micro.MHR_LONG
    with pytest.raises(ValueError):
        micro.split_air(row,cfg,proof)


def test_full_disk_and_not_center_point_or_paint():
    row,cfg,proof=case()
    micro.split_air(row,cfg,proof)
    def test(z,prior=(),x=0):
        path=['RAPID','GOTO/0,0,8,0,0,1','FEDRAT/MMPM,150','PAINT/COLOR,211',
              'GOTO/%s,0,%s'%(x,z),'GOTO/%s,0,8'%x,'END-OF-PATH']
        entry._trace(path,(0,0,0,1,0,0,0,1,0),row,(-10,-10,-5,10,10,1),list(prior))
    test(2.)
    deep=[(-1.,lambda x,y: math.hypot(x,y),2.)]
    test(.9,deep)
    for prior,x in (([],0),([(-1.,lambda x,y:1.91,2.)],0),(deep,.1)):
        with pytest.raises(ValueError,match='净空'):
            test(.9,prior,x)


def test_short_strokes_bound_corner_residue():
    def sharp(length):
        edges={k:dict(linear=True,vertices=[(0,0,0),point])
               for k,point in enumerate(((0,.5,0),(length,0,0)))}
        return indexed.sharp_floors([1],{1:{'edge_tags':[0,1]}},edges)
    assert sharp(.59)==[1]
    assert sharp(.7)==[]


def test_disallow_unverified_probe_rows(tmp_path):
    state={'multiside':{'edge_review':{'confirmed':1,'detail_sha256':'0'*64}},
           'final_verification':'cleanup','cleanup':{'residual':{}}}
    assert '无法核实' in ui.probe_rows(state,tmp_path)
    assert ui.probe_rows({},tmp_path)==''


@pytest.mark.parametrize('z,unknown',[(8.,0),(7.,1)])
def test_only_level_link_between_two_axial_moves_is_classified(z,unknown):
    from WorkbenchMicroTrialTests import _section
    path='\n'.join(['PAINT/COLOR,211','FEDRAT/MMPM,10','GOTO/1,0,8',
                    'PAINT/COLOR,186','GOTO/2,0,%g'%z,'PAINT/COLOR,211','GOTO/2,0,2'])
    pieces=micro.motion_split(_section(path),units='mm')['segments']
    assert pieces['unknown']['count']==unknown
    assert pieces['transfer']['count']==3-unknown


@pytest.mark.parametrize('delta,flag',[(.00005,False),(.0002,True)])
def test_timing_disagreement_does_not_round_the_receipt(monkeypatch,delta,flag):
    sample=dict(name='REST_MARK',nx_minutes=1.,feed_minutes=1.+delta,
                unallocated_minutes=-delta,segments={'unknown':{'count':0}})
    monkeypatch.setattr(micro,'_micro_sections',lambda *a:([sample],1.))
    q=micro.motion_audit(None,None)
    assert bool(q['issues'])==flag
    assert q['operations'][0]['unallocated_minutes']==-delta
    assert not q['production_release']
