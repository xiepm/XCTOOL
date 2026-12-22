"""Regression tests for automatic preparation, V9 matches and catalog limits."""
import copy
from types import SimpleNamespace as NS
import pytest
import WorkbenchQuick as quick
import WorkbenchCatalogCutters as cat
import WorkbenchP4Batch as jobs
import WorkbenchWhole as whole
import WorkbenchCsvFrame as frame
import xc_setup_binding as binding


def test_first_run_defaults_are_staged_and_bound_to_real_resources():
    import xc_part_process_config as cfg
    from WorkbenchAutoCam import resources
    original={'events':[]}
    staged=quick.proposal(cfg,original)
    assert original=={'events':[]}
    selected=resources(cfg,staged)
    assert set(selected)=={'tool_library','frame','hole','shape'}
    assert selected['tool_library']['sha256']==cat.V9
    assert selected['frame']['sha256'] in frame.V9
    assert quick.proposal(cfg,staged)==staged
    corrupt=copy.deepcopy(staged)
    corrupt['xc_selection']['frame']['sha256']='broken'
    with pytest.raises((ValueError,RuntimeError)):quick.proposal(cfg,corrupt)


def test_zero_height_is_only_valid_for_faces():
    dirs=[[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]]
    obj=NS(Tag=42)
    uf=NS(ModlGeneral=NS(AskBoundingBoxExact=lambda t,c:([5.,7.,1.],dirs,[4.,20.,0.])))
    assert binding.exact_bounds(obj,uf,face=True)==[5.,7.,1.,9.,27.,1.]
    with pytest.raises((ValueError,RuntimeError)):binding.exact_bounds(obj,uf)


def test_frame_only_stock_route_requires_a_complete_bound_plan(monkeypatch):
    import WorkbenchPlanar as flat
    sha=next(iter(frame.V9))
    row=dict(kind='rounded_rectangular_pocket',level='P2',state='csv',
             source={'sha256':sha},stages=[dict(process_type='301'),dict(process_type='503')])
    ref=dict(kind='exterior',level='REF',state='reference')
    monkeypatch.setattr(frame,'selection',lambda q:[row])
    monkeypatch.setattr(flat,'split',lambda p:[(row,''),(ref,'基准')])
    setup=dict(part_tag=10,body={'tag':16},blank={'kind':'auto_block'},clearance={'origin':[0,0,33]},mcs_origin=[65,45,23])
    p=dict(analysis=dict(units='mm',unclassified_surface_tags=[],part_tag=10,body_tag=16),
           process_lookup=dict(items=[row,ref]),config=dict(setup_binding=setup,mcs_origin=[65,45,23]),
           workbench_binding={'resources':{'frame':{'sha256':sha}}})
    assert jobs.bound_frames(p) and whole.eligible(p)
    for key,bad in [('part_tag',11),('body',{'tag':12}),('blank',None),('clearance',None),('mcs_origin',[0,0,0])]:
        assert not jobs.bound_frames(dict(p,config=dict(p['config'],setup_binding=dict(setup,**{key:bad}))))
    p['process_lookup']['items'].append({'level':'P5'})
    assert not jobs.bound_frames(p)
    p['process_lookup']['items'].pop()
    p['analysis']['unclassified_surface_tags']=[5]
    assert not jobs.bound_frames(p)


def test_twenty_mm_counterbore_requires_proven_pilot():
    a=dict(center=[10,10,22],diameter=20.,depth=9.,axis=[0,0,1])
    b=dict(center=[10,10,13],diameter=12.,depth=13.,axis=[0,0,1])
    for sub,dia,tip in [('COUNTERBORING',19.8,1.6),('BORING',20.,1.8)]:
        segment=dict(a)
        tool=cat.select({'segments':[a,b]},sub,segment,None)
        assert segment['depth']==9.+tip and tool['dimensions_mm']['D']==dia
        assert cat.fields(tool)['TlPilotDiaBuilder']==7.5
    for key,bad in [('depth',1.8),('diameter',10.),('center',[10,11,13]),('axis',[0,1,0])]:
        assert not cat.stacked([a,dict(b,**{key:bad})])


def test_straight_hole_only_accepts_matched_tools():
    stages=[dict(subtype=s) for s in ('SPOT_DRILLING','DRILLING')]
    seg=dict(axis=[0.,0.,1.],depth=20.,diameter=8.)
    ref=dict(sha256=cat.V9)
    row=dict(kind='through_bore',stages=stages)
    assert cat.route(ref,row,[seg])
    for key,bad in [('axis',[1,0,0]),('diameter',7.95),('depth',25.)]:
        assert not cat.route(ref,row,[dict(seg,**{key:bad})])
