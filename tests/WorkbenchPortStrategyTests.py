"""Synthetic coaxial ports, independent of any customer part or NX session."""
import math
from types import SimpleNamespace

import pytest

import WorkbenchCatalogCutters as catalog
import WorkbenchIndexed as ix
import WorkbenchPassages as passages


def geometry(diameter=6.,upper=10.,shoulder=13.,exit_z=6.):
    top=21.
    bore=upper or diameter
    kinds=[22,17,16]+([22,16] if upper else [])+[22]
    faces={i:dict(uf_type=kind,sense=-1,direction=ix.Z,normal=ix.Z,point=[2.,4.,top],
                  edge_tags=[],radius2=math.pi/4) for i,kind in enumerate(kinds)}
    end=len(kinds)-1
    faces[end].update(normal=ix.BACK,point=[2.,4.,exit_z])
    rings=[(top,bore+1.),(top-.5,bore)]
    if upper:rings.extend([(shoulder,bore),(shoulder,diameter)])
    rings.append((exit_z,diameter))
    edges={}
    for i,(z,d) in enumerate(rings):
        edges[i]=dict(face_tags=[i,i+1],arc_geometry=dict(axis=ix.Z,center=[2.,4.,z],
                       radius=d/2,sweep_radians=math.tau))
        for tag in (i,i+1):faces[tag]['edge_tags'].append(i)
    segments=[dict(face_tag=t,diameter=rings[t][1],top_z=rings[t-1][0],bottom_z=rings[t][0])
              for t in range(2,end,2)]
    dims=dict(diameter_mm=diameter,axial_segments=segments,seed_face_tags=[s['face_tag'] for s in segments],
              shoulder_face_tags=[3] if upper else [])
    v=dict(feature_id='test',kind='stepped_unknown_bore' if upper else 'countersunk_through_bore',
           face_tags=list(range(1,end)),dimensions=dims)
    return v,faces,edges,top


def port(*args,**kwargs):
    return ix.mouth_port(*geometry(*args,**kwargs))


def library(diameter,flute=35.,angle=120.):
    drill=dict(index=1,family='drill',name='Z%g'%diameter,sha256=catalog.V9,reasons=[],
               selected_id=catalog.V9+':1:0',fields={'230':{'value':angle},'2B8':{'value':2}},
               dimensions_mm=dict(D=diameter,FL=flute,L=50.,R=0.))
    return dict(sha256=catalog.V9,tools=[drill])


def mills(flute=25.):
    return [dict(name='D%d-精'%d,selected_id=catalog.V9+':%d'%d,sourcekind='flat',
                 dimensions_mm=dict(D=d,FL=flute,L=50.,R=0.)) for d in (6,2)]


@pytest.mark.parametrize('d,upper,mill',[(2.6,6.,2.),(3.6,6.,2.),(6.,10.,6.),(6.2,10.,6.),
                                         (8.,12.,6.),(15.,16.,6.)])
def test_complete_port_prefers_matching_v9_drill_even_above_six(d,upper,mill):
    row=port(d,upper)
    route,steps=ix.port_route(row,library(d),mills(),1.)
    drill,seat=steps
    assert drill[1]=='DRILLING' and seat[1]=='HOLE_MILLING'
    assert route['tool'].startswith(catalog.V9+':') and drill[2]['dimensions_mm']['D']==d
    assert seat[2]['dimensions_mm']['D']==mill and route['mill']==seat[2]['selected_id']
    assert drill[0]['face_tag']==4 and seat[0]['face_tag']==2
    assert route['pilot']['center']==route['shoulder']['center']==[2.,4.,21.]
    assert route['shoulder']['depth']==8. and route['shoulder']['diameter']==upper


@pytest.mark.parametrize('d,upper',[(2.59,6.),(6.,16.1),(8.,8.),(9.,8.),(0.,6.),(16.1,None)])
def test_geometric_bounds_still_apply(d,upper):
    assert port(d,upper) is None


@pytest.mark.parametrize('d',[3.6,5.1])
def test_exact_catalog_supplement_only_when_v9_lacks_size(d):
    row=port(d,None)
    route,steps=ix.port_route(row,library(d+.01),[],1.)
    assert len(steps)==1 and 'shoulder' not in route
    assert route['tool']==catalog.port_drill(d,16.)[0]['selected_id']
    assert steps[0][2]['dimensions_mm']['D']==d
    for wrong in (d-.01,d+.01):
        with pytest.raises(ValueError):ix.port_route(port(wrong,None),library(d),[],1.)


@pytest.mark.parametrize('fault',['missing','wrong_d','wrong_label','virtual','bad_angle','one_flute',
                                  'too_short','missing_mill','short_mill','thread','reverse','unproven',
                                  'missing_face','changed_bore','invalid_shoulder','below_exit'])
def test_invalid_route_is_not_half_scheduled(fault):
    row=port()
    d=row['dimensions']
    db=library(6.)
    tool=db['tools'][0]
    cutters=mills()
    if fault=='missing':db['tools'].clear()
    if fault=='wrong_d':tool['dimensions_mm']['D']=5.99
    if fault=='wrong_label':tool['name']='Z6.01'
    if fault=='virtual':tool['selected_id']='virtual:drill'
    if fault=='bad_angle':tool['fields']['230']['value']=90.
    if fault=='one_flute':tool['fields']['2B8']['value']=1
    if fault=='too_short':tool['dimensions_mm']['FL']=17.9
    if fault=='missing_mill':cutters=[]
    if fault=='short_mill':cutters=mills(9.)
    if fault=='thread':row['thread_data']=['M6']
    if fault=='reverse':d['access_axis']=ix.BACK
    if fault=='unproven':d['native_basis']='unknown'
    if fault=='missing_face':row['face_tags'].remove(3)
    if fault=='changed_bore':d['axial_segments'][-1]['diameter']+=.01
    if fault=='invalid_shoulder':d['axial_segments'][0]['bottom_z']=21.
    if fault=='below_exit':d['axial_segments'][0]['bottom_z']=5.
    with pytest.raises(ValueError):ix.port_route(row,db,cutters,1.)


@pytest.mark.parametrize('angle',[118.,120.,140.])
def test_drill_tip_and_entry_stock_do_not_change_shoulder_depth(angle):
    tip=3./math.tan(math.radians(angle/2))
    reach=15.+tip+1.+.2
    with pytest.raises(ValueError):ix.port_route(port(),library(6.,reach,angle),mills(),1.)
    route,_=ix.port_route(port(),library(6.,reach+.001,angle),mills(),1.)
    assert route['tip_mm']==pytest.approx(tip)
    assert route['pilot']['depth']==pytest.approx(15.+tip+.15)
    assert route['shoulder']['depth']==8.
    lower,_=ix.port_route(port(shoulder=12.),library(6.,angle=angle),mills(),1.)
    assert lower['shoulder']['depth']==9. and lower['pilot']==route['pilot']
    longer,_=ix.port_route(port(exit_z=4.),library(6.,angle=angle),mills(),1.)
    assert longer['shoulder']==route['shoulder']
    assert longer['pilot']['depth']==pytest.approx(route['pilot']['depth']+2.)


@pytest.mark.parametrize('fault',['blind','lateral','broken_ring','split_shoulder','stale_exit'])
def test_requires_proven_exit_and_unbroken_ring_chain(fault):
    v,f,e,z=geometry()
    if fault=='blind':f[5]['normal']=ix.Z
    if fault=='lateral':e[4]['arc_geometry']['axis']=[1.,0.,0.]
    if fault=='broken_ring':e[4]['arc_geometry']['sweep_radians']-=.1
    if fault=='split_shoulder':f[3]['edge_tags'].append(9)
    if fault=='stale_exit':f[5]['point'][2]+=.01
    assert ix.mouth_port(v,f,e,z) is None


def test_route_survives_preview_and_measures_each_exit_exactly_once(monkeypatch):
    import xc_hole_tools as ht
    import WorkbenchOriginal as source
    monkeypatch.setattr(ht,'catalog',lambda path:library(6.))
    tools=mills()+[dict(mills()[0],name='D6-粗',selected_id=catalog.V9+':rough')]
    monkeypatch.setattr(ix.p4,'mills',lambda ref:tools)
    monkeypatch.setattr(source,'register',lambda nx,rows:{})
    rows=[port(),port(3.6,6.),port(5.1,None),port(5.11,None)]
    for i,r in enumerate(rows):r['feature_id']='H%d'%i
    job=dict(strategy='opposed',large=rows,holes=[],marks=[],bevels=[],marking_floors=[],sharp_marks=[])
    r=dict(analysis=dict(faces=[],bounds=[0.,0.,0.,50.,30.,21.]),process_lookup=dict(tool_library=dict(path='synthetic')),
           config=dict(stock_top=1.,stock_side=.5,finish_allowance=.1,stepover=3.))
    job.update(floors=[],rear_faces=[])
    _,job['bulk']=ix.removal_plan({},job,tools,r['config'],r['analysis']['bounds'])
    ix.hole_jobs(r,job,{})
    assert set(job['port_routes'])=={'H0','H1','H2'} and set(job['port_fallback'])=={'H3'}
    state=dict(rows=[])
    chain=ix.sequence(r,job,state,SimpleNamespace())
    assert [e['stage']['subtype'] for _,e,_,_ in chain]==['DRILLING']*3+['HOLE_MILLING']*2
    assert len(job['ports'])==len(rows) and not any('through' in t['kind'] for t in state['rows'])
    assert all(p['exit_mm']==pytest.approx(15.15) for p in job['ports'])
    assert all(p['diameter']==r['dimensions']['diameter_mm'] for p,r in zip(job['ports'],rows))
    assert not any(t['feature_id']=='H3' for t in state['rows'])


def test_ipw_membrane_before_local_exit_is_not_a_clear_passage():
    row=port()
    d=row['dimensions']
    bore=dict(feature_id=row['feature_id'],axis=ix.Z,diameter=d['diameter_mm'],
              center=d['entry_center_mm'],exit_mm=d['depth_mm']+.15)
    wall=[(5.,3.,20.),(5.,5.,20.),(5.,3.,6.)]
    def cap(z):return [(-2.,1.,z),(6.,1.,z),(2.,8.,z)]
    assert not passages.check(wall+cap(6.),bore,.06)['passed']
    assert not passages.check(wall+cap(5.9),bore,.06)['passed']
    assert passages.check(wall+cap(4.),bore,.06)['passed']
