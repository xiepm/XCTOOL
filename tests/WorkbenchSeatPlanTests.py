"""Boundary contracts for predrilled shoulders and exterior raster candidates."""
import math

import pytest

import WorkbenchIndexed as ix


def seat(inner=3.6,outer=6.,tool=2.,step=3.,tol=.01):
    return dict(pilot=dict(center=[-3.,7.,20.],axis=list(ix.Z),diameter=inner,depth=12.5),
                shoulder=dict(center=[-3.,7.,20.],axis=list(ix.Z),diameter=outer,depth=6.5),
                tip=1.,mill=dict(sourcekind='flat',dimensions_mm=dict(D=tool,R=0.,FL=12.,L=40.)),
                depth_per_cut=step,tolerance=tol)


@pytest.mark.parametrize('step,expected',[(.4,.4),(1.,1.),(3.,1.)])
def test_direct_entry_keeps_both_clearance_and_layer_limit(step,expected):
    s=ix.seat_plan(**seat(step=step))
    assert s['pattern']=='Spiral'
    assert s['tool_diameter_mm']==2.
    assert s['radial_gap_mm']==pytest.approx(.8)
    assert s['layer_limit_mm']==expected


@pytest.mark.parametrize('inner,outer,tool,tol,want',[
    (6.,10.,6.,.01,'Helical'),              # equal diameter pilot and mill
    (4.,10.,6.,.01,'Helical'),              # no axial clearance
    (3.4,3.78,2.,.01,'Helical'),            # NX 1.89 cutoff
    (3.4,3.781,2.,.01,'Spiral'),
    (2.,5.,2.,.01,'HelicalAndSpiral'),
    (2.19,5.,2.,.01,'HelicalAndSpiral'),
    (2.2,5.,2.,.01,'HelicalAndSpiral'),     # gap equals 5% of cutter
    (2.201,5.,2.,.01,'Spiral'),
    (2.5,5.,2.,.125,'HelicalAndSpiral'),    # tolerance controls gap
    (2.501,5.,2.,.125,'Spiral'),
    (3.6,7.399,2.,.01,'Spiral'),
    (3.6,7.4,2.,.01,'HelicalAndSpiral'),    # last orbit barely overlaps
    (3.6,8.,2.,.01,'HelicalAndSpiral'),     # last orbit leaves an island
    (3.5,7.,2.,.125,'HelicalAndSpiral'),    # tolerance controls overlap
])
def test_geometric_limit_selects_fallback(inner,outer,tool,tol,want):
    plan=ix.seat_plan(**seat(inner,outer,tool,tol=tol))
    assert plan['pattern']==want
    assert plan['radial_gap_mm']==pytest.approx((inner-tool)/2)


@pytest.mark.parametrize('field',[
    'pilot.diameter','pilot.depth','shoulder.diameter','shoulder.depth',
    'tip','depth_per_cut','tolerance','mill.dimensions_mm.D','mill.dimensions_mm.L',
    'mill.dimensions_mm.FL'])
@pytest.mark.parametrize('bad',[-1.,0.,math.inf,math.nan])
def test_nonpositive_or_nonfinite_dimensions_never_route(field,bad):
    args=seat()
    target=args
    *parents,key=field.split('.')
    for name in parents:target=target[name]
    target[key]=bad
    with pytest.raises(ValueError):ix.seat_plan(**args)


@pytest.mark.parametrize('fault',['equal','narrower','oversize','ball','corner','reach','shank',
                                  'tilted','reverse','shift','center_z','nan','inf','missing_z',
                                  'tip_only','depth_guard'])
def test_incompatible_geometry_is_rejected(fault):
    args=seat(tol=.125)
    p,s,t=args['pilot'],args['shoulder'],args['mill']
    dims=t['dimensions_mm']
    if fault=='equal':s['diameter']=p['diameter']
    if fault=='narrower':s['diameter']=p['diameter']-.01
    if fault=='oversize':dims['D']=s['diameter']
    if fault=='ball':t['sourcekind']='ball'
    if fault=='corner':dims['R']=.01
    if fault=='reach':dims['FL']=s['depth']
    if fault=='shank':dims['L']=dims['FL']-.001
    if fault=='tilted':s['axis']=[0.,1.,0.]
    if fault=='reverse':p['axis']=s['axis']=list(ix.BACK)
    if fault=='shift':p['center'][0]+=.001
    if fault=='center_z':s['center'][2]+=.001
    if fault=='nan':s['center'][1]=math.nan
    if fault=='inf':p['center'][2]=s['center'][2]=math.inf
    if fault=='missing_z':p['center'].pop()
    if fault=='tip_only':p['depth']=s['depth']+.5
    if fault=='depth_guard':p['depth']=s['depth']+args['tip']+args['tolerance']
    with pytest.raises(ValueError):ix.seat_plan(**args)


def ledge():
    face=dict(tag=1,uf_type=22,normal=list(ix.BACK),point=[4.,2.,2.],
              bounds=[0.,0.,2.,16.,12.,2.],edge_tags=[11])
    edge=dict(tag=11,face_tags=[1,10],linear=True,vertices=[[0.,1.,2.],[0.,7.,2.]])
    return dict(bounds=[0.,0.,0.,16.,12.,7.],faces=[face],edges=[edge]),dict(rear_faces=[1])


@pytest.mark.parametrize('axis,plane',[(0,0.),(0,16.),(1,0.),(1,12.)])
def test_inclusive_straight_run_on_any_exterior_side(axis,plane):
    a,j=ledge()
    v=a['edges'][0]['vertices']
    for p,s in zip(v,(1.,7.)):
        p[axis],p[1-axis]=plane,s
    assert ix.open_terraces(a,j,6.)
    v[1][1-axis]-=.0001
    assert not ix.open_terraces(a,j,6.)


@pytest.mark.parametrize('diameter',[-1.,0.,math.nan,math.inf,-math.inf])
def test_invalid_raster_diameter(diameter):
    a,j=ledge()
    assert not ix.open_terraces(a,j,diameter)


@pytest.mark.parametrize('fault',['none','internal','diagonal','sloped','curve','detached','missing',
                                  'three_points','curved_face','backwards','narrow','bad_normal',
                                  'bad_span','bad_endpoint','beyond_face','beyond_part','collapsed','wrong_height'])
def test_bounds_alone_do_not_prove_an_open_ledge(fault):
    a,j=ledge()
    f,e=a['faces'][0],a['edges'][0]
    v=e['vertices']
    if fault=='none':j['rear_faces']=[]
    if fault=='internal':v[0][0]=v[1][0]=1.
    if fault=='diagonal':v[1]=[16.,0.,2.]
    if fault=='sloped':v[1][2]+=.001
    if fault=='curve':e['linear']=False
    if fault=='detached':e['face_tags']=[2,3]
    if fault=='missing':a['edges']=[]
    if fault=='three_points':v.append([0.,10.,2.])
    if fault=='curved_face':f['uf_type']=16
    if fault=='backwards':f['normal']=list(ix.Z)
    if fault=='narrow':f['bounds'][3]=5.999
    if fault=='bad_normal':f['normal'][0]=math.nan
    if fault=='beyond_face':f['bounds'][4]=6.9
    if fault=='beyond_part':a['bounds'][4]=6.9
    if fault=='bad_span':f['bounds'][3]=math.inf
    if fault=='bad_endpoint':v[1][1]=math.inf
    if fault=='collapsed':v[1]=v[0]
    if fault=='wrong_height':f['point'][2]=3.
    assert not ix.open_terraces(a,j,6.)


def test_every_selected_ledge_needs_its_own_straight_run():
    a,j=ledge()
    f,e=a['faces'][0],a['edges'][0]
    f['edge_tags'].insert(0,10)  # missing candidate before a valid one
    j['rear_faces'].append(2)
    a['faces'].append(dict(f,tag=2,edge_tags=[12]))
    a['edges'].append(dict(e,tag=12,face_tags=[2],vertices=[[2.,12.,2.],[9.,12.,2.]]))
    assert ix.open_terraces(a,j,6.)
    a['edges'][1]['linear']=False
    assert not ix.open_terraces(a,j,6.)
