"""L03 R8. Read-only placement checks with real OCCT surfaces and synthetic FBM attributes.

Tags are local indices from each transformed body. No NX observations, table
approvals or machine accessibility claims are manufactured by this test.
"""
from copy import deepcopy
import math

import pytest

import Lane03Coupons as coupons
import complex_cam as cc
import xc_feature_coverage as fc
import xc_multiview as mv
import xc_nx_classification as classify
import xc_template_match as tm
from xc_nx_regions import Body
from test_lane03_preflight import graph
from test_lane03_segments import BORES, REF, axial, prepare_bores, table


POSES={
    'translated':((0,0,1),0),
    'spun':((0,0,1),37),
    'flip':((1,0,0),180),
    'right':((0,1,0),90),
    'left':((0,1,0),-90),
    'front':((1,0,0),90),
    'back':((1,0,0),-90),
    'mirror_wall':((1,2,0),None),
    'mirror_end':((0,0,1),None),
    'mirror_oblique':((1,-3,2),None),
    'tilted':((2,3,-4),41.25),
    'opposite_tilt':((-5,1,2),143.8),
}
FORWARD={'translated','spun','mirror_wall'}
INVERTED={'flip','mirror_end'}


def placement(name):
    from OCP.gp import gp_Ax1,gp_Ax2,gp_Dir,gp_Pnt,gp_Trsf,gp_Vec
    normal,angle=POSES[name]
    tr=gp_Trsf()
    if angle is None:tr.SetMirror(gp_Ax2(gp_Pnt(),gp_Dir(*normal)))
    else:tr.SetRotation(gp_Ax1(gp_Pnt(),gp_Dir(*normal)),math.radians(angle))
    tr.SetTranslationPart(gp_Vec(19.,-32.,7.5))
    return tr


def moved(solid,tr):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopoDS import TopoDS
    shape=BRepBuilderAPI_Transform(solid,tr,True).Shape()
    solids=coupons.shape_map(shape,TopAbs_SOLID)
    assert solids.Extent()==1
    result=TopoDS.Solid_s(solids.FindKey(1))
    assert BRepCheck_Analyzer(result).IsValid()
    return result


@pytest.fixture(scope='module')
def originals(tmp_path_factory):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
    from OCP.gp import gp_Ax2,gp_Dir,gp_Pnt
    path=tmp_path_factory.mktemp('rotation')/'bores'
    prepare_bores(path)
    bodies={name:coupons.step_solid(path/(name+'.step')) for name in BORES}
    # Cut only the centre wall. Its radius grows from 4 to 4.5 mm inwards.
    cone=BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(0,0,7),gp_Dir(0,0,1)),4.5,4.,3.).Shape()
    cut=BRepAlgoAPI_Cut(bodies['coaxial'],cone)
    assert cut.IsDone()
    bodies['taper']=cut.Shape()
    return bodies


def snapshot(solid):
    """Retain real topology and circular rims. Exclude only true periodic seams."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface,BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle,GeomAbs_Line,GeomAbs_Cone
    from OCP.TopAbs import TopAbs_FACE,TopAbs_EDGE,TopAbs_REVERSED
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt,gp_Vec
    a=coupons.occt_snapshot(solid)
    faces=coupons.shape_map(solid,TopAbs_FACE)
    edges=coupons.shape_map(solid,TopAbs_EDGE)
    a.update(body_tag=31,part_tag=32,edges=[])
    owners={}
    for f in a['faces']:
        face=TopoDS.Face_s(faces.FindKey(f['tag']))
        surface=BRepAdaptor_Surface(face)
        f['edge_tags']=[e for e in f['edge_tags']
                        if not BRep_Tool.IsClosed_s(TopoDS.Edge_s(edges.FindKey(e)),face)]
        for e in f['edge_tags']:owners.setdefault(e,[]).append(f['tag'])
        u,U,v,V=surface.FirstUParameter(),surface.LastUParameter(),surface.FirstVParameter(),surface.LastVParameter()
        p,du,dv=gp_Pnt(),gp_Vec(),gp_Vec()
        surface.D1((u+U)/2,(v+V)/2,p,du,dv)
        n=du.Crossed(dv).Normalized()
        if face.Orientation()==TopAbs_REVERSED:n.Reverse()
        f.update(normal=list(n.Coord()),uv_bounds=[u,U,v,V])
        if f['uf_type']==22:
            s=surface.Plane()
        elif f['uf_type']==16:
            s=surface.Cylinder()
        else:
            assert surface.GetType()==GeomAbs_Cone
            s=surface.Cone()
            f.update(uf_type=17,radius=s.RefRadius(),radius2=s.SemiAngle())
        if f['uf_type'] in (16,17):
            radial=gp_Vec(s.Location(),p)
            axis=gp_Vec(s.Axis().Direction())
            radial.Subtract(axis.Multiplied(radial.Dot(axis)))
            f['sense']=-1 if n.Dot(radial)<0 else 1
        f.update(direction=list(s.Axis().Direction().Coord()),point=list(s.Location().Coord()))
    for tag,adjacent in owners.items():
        assert len(adjacent)==2
        c=BRepAdaptor_Curve(TopoDS.Edge_s(edges.FindKey(tag)))
        lo,hi=c.FirstParameter(),c.LastParameter()
        edge=dict(tag=tag,body_tag=a['body_tag'],face_tags=adjacent,linear=c.GetType()==GeomAbs_Line,
                  circular=c.GetType()==GeomAbs_Circle,vertices=[list(c.Value(t).Coord()) for t in (lo,hi)])
        if edge['circular']:
            circle=c.Circle()
            edge.update(arc_geometry=dict(center=list(circle.Location().Coord()),radius=circle.Radius(),
                                          axis=list(circle.Axis().Direction().Coord()),sweep_radians=hi-lo))
        a['edges'].append(edge)
    assert not Body(a).invalid
    a['holes'],a['excluded_cylinders']=cc._hole_candidates(a['faces'],a['bounds'])
    return a


def measured_chain(a,tr):
    """Local reference from construction, compared with the measured transformed rings."""
    from OCP.gp import gp_Pnt,gp_Vec
    b=Body(a)
    axis=list(gp_Vec(0,0,1).Transformed(tr).Coord())
    expected=[list(gp_Pnt(0,0,z).Transformed(tr).Coord()) for z in (12,10,7,0)]
    walls=sorted((t for t,f in b.faces.items() if f['uf_type']==16),key=lambda t:-b.faces[t]['radius'])
    assert [2*b.faces[t]['radius'] for t in walls]==pytest.approx([12,8,5])
    planes=[]
    for i,t in enumerate(walls):
        wall=mv._axial(b,t,axis,-1)
        assert len(b.adj[t])==2
        for j in (i,i+1):
            tag,=[other for other in b.adj[t].values() if b.faces[other]['uf_type']==22
                  and abs(mv.dot(mv.sub(expected[j],b.faces[other]['point']),axis))<1.e-6]
            sign=1 if j<3 else -1
            mv._support(b,tag,[sign*x for x in axis],expected[j])
            center,radius=mv._rim(b,t,tag,axis)
            assert center==pytest.approx(expected[j]) and radius==pytest.approx(wall['radius'])
            assert mv._offset(expected[0],center,axis)==pytest.approx((0,2,5,12)[j])
            if j==len(planes):planes.append(tag)
            else:assert planes[j]==tag
    assert len(set(planes))==4 and b.connected(set(walls+planes))
    return walls,planes,axis


def candidate(a):
    """Attach one controlled Parametric observation to the current measured geometry."""
    p,it=axial()
    p['analysis']=a
    h,=a['holes']
    walls=h['face_tags']
    shoulders=tm._shoulders(a,h)
    it['face_tags']=sorted(walls+shoulders)
    it['descriptor'].update(seed_face_tags=list(walls),shoulder_face_tags=shoulders,
                            entry_center_mm=list(h['center']),axial_segments=deepcopy(h['segments']))
    for source in (it['nx_features'],p['nx_feature_recognition']['features']):
        group,=source
        group['face_tags']=list(it['face_tags'])
        v=group['observations'][0]['parameters']['values']
        v.update({key+'_POSITION':x for key,x in zip('XYZ',h['center'])})
    p['nx_feature_recognition']['regions'][0]['face_tags']=list(it['face_tags'])
    return p,it


@pytest.mark.parametrize('name',POSES)
def test_exact_wall_shoulder_and_signed_entry_follow_the_transform(originals,name):
    tr=placement(name)
    solid=moved(originals['coaxial'],tr)
    a=snapshot(solid)
    frozen=deepcopy(a)
    walls,planes,axis=measured_chain(a,tr)
    if name in FORWARD|INVERTED:
        h,=a['holes']
        forward=name in FORWARD
        if not forward:
            walls=walls[::-1]
            planes=planes[::-1]
        assert axis==pytest.approx([0,0,1 if forward else -1])
        assert h['face_tags']==walls and h['top_down_diameters_nonincreasing'] is forward
        assert h['entry_face_tags']==planes[:1] and h['exit_face_tags']==planes[-1:]
        assert tm._shoulders(a,h)==planes[1:3]
        p,it=candidate(a)
        issues=fc.axial_diagnostics([it],a,p['nx_feature_recognition'])
        assert issues==({} if forward else {'whole':'AXIAL_REVERSE_SHOULDER'})
    else:
        assert not a['holes'] and {f['face_tag'] for f in a['excluded_cylinders']
                                   if f['code']=='NON_VERTICAL_CYLINDER'}==set(walls)
    assert a==frozen
    # A physically reoriented model can be evaluated in the original work frame.
    # This round trip is a test oracle only, never automatic setup authorization.
    back=snapshot(moved(solid,tr.Inverted()))
    p,it=candidate(back)
    assert not fc.segment_issues(back,[it],p['nx_feature_recognition'])
    assert back['volume']==pytest.approx(a['volume'],abs=1.e-5)


@pytest.mark.parametrize('name',['translated','flip','mirror_wall','mirror_end','tilted','mirror_oblique'])
@pytest.mark.parametrize('kind',['eccentric','reverse','taper'])
def test_counterexamples_never_become_three_stage_forward_holes(originals,name,kind):
    tr=placement(name)
    body=moved(originals[kind],tr)
    for a in (snapshot(body),snapshot(moved(body,tr.Inverted()))):
        assert not any(len(h['segments'])==3 and h['through'] and h['top_down_diameters_nonincreasing']
                       for h in a['holes'])
        if kind=='taper':assert sum(f['uf_type']==17 for f in a['faces'])==1


@pytest.mark.parametrize('name',[k for k in POSES if k not in FORWARD])
def test_reorientation_cannot_retain_a_previous_forward_preview(originals,monkeypatch,name):
    a=snapshot(moved(originals['coaxial'],placement('translated')))
    p,it=candidate(a)
    calls=[]
    def load(path,**kwargs):
        calls.append(path)
        return table()
    monkeypatch.setattr(tm.holes,'load_hole_table',load)
    tm.resolve_native_holes([it],REF,a,p['nx_feature_recognition'])
    assert len(it['rows'])==3 and not it['execution_ready']
    changed=snapshot(moved(originals['coaxial'],placement(name)))
    frozen=deepcopy(changed)
    tm.resolve_native_holes([it],REF,changed,p['nx_feature_recognition'])
    assert calls==[REF['path']] and not it['rows'] and not it.get('dimension_options')
    assert fc.recorded_axial_issue(it) and not it['execution_ready'] and changed==frozen


@pytest.mark.parametrize('fault',['swapped','inward','exit_as_entry','missing_exit','other_rim','eccentric_arc',
                                  'lost_ends','partial','tilted_axis','nonunit_axis','missing_arc','wrong_cap','reused_id'])
def test_stale_end_and_rim_evidence_blocks_the_original_table(originals,monkeypatch,fault):
    a=snapshot(moved(originals['coaxial'],placement('mirror_wall')))
    p,it=candidate(a)
    native=p['nx_feature_recognition']
    calls=[]
    def load(path,**kwargs):
        calls.append(path)
        return table()
    monkeypatch.setattr(tm.holes,'load_hole_table',load)
    tm.resolve_native_holes([it],REF,a,native)
    assert len(it['rows'])==3 and calls==[REF['path']]
    h,=a['holes']
    inlet,=h['entry_face_tags']
    outlet,=h['exit_face_tags']
    b=Body(a)
    if fault=='swapped':h['entry_face_tags'],h['exit_face_tags']=[outlet],[inlet]
    if fault=='inward':b.faces[inlet]['normal']=[0,0,-1]
    if fault=='exit_as_entry':it['descriptor']['entry_face_tag']=outlet
    if fault=='missing_exit':h['exit_face_tags']=[]
    if fault=='lost_ends':
        del h['entry_face_tags'],h['exit_face_tags']
    if fault=='wrong_cap':h['entry_face_tags']=[it['descriptor']['shoulder_face_tags'][0]]
    if fault=='reused_id':h['exit_face_tags']=[inlet]
    if fault in ('partial','tilted_axis','nonunit_axis','missing_arc'):
        rim=mv._edge(b,h['face_tags'][-1],outlet)
        if fault=='partial':rim['arc_geometry']['sweep_radians']=math.pi
        if fault=='tilted_axis':rim['arc_geometry']['axis']=[1,0,0]
        if fault=='nonunit_axis':rim['arc_geometry']['axis']=[1,0,1]
        if fault=='missing_arc':del rim['arc_geometry']
    if fault in ('other_rim','eccentric_arc'):
        edges=[b.edges[e] for e in b.adj[h['face_tags'][1]]]
        if fault=='other_rim':
            edges[0]['arc_geometry'],edges[1]['arc_geometry']=edges[1]['arc_geometry'],edges[0]['arc_geometry']
        else:edges[0]['arc_geometry']['center'][0]+=.25
    frozen=deepcopy((a,native))
    tm.resolve_native_holes([it],REF,a,native)
    assert calls==[REF['path']] and not it['rows'] and not it.get('dimension_options')
    assert not it['execution_ready'] and (a,native)==frozen
    assert fc.segment_issues(a,[it],native)=={'whole'}
    if fault!='exit_as_entry':
        _,issues=tm._hole_inputs(a,graph(p))
        assert 'whole' in issues


@pytest.mark.parametrize('field',['entry_face_tags','exit_face_tags'])
def test_graph_from_a_different_orientation_cannot_override_current_ends(originals,field):
    a=snapshot(moved(originals['coaxial'],placement('spun')))
    p,_=candidate(a)
    g=graph(p)
    assert not tm._hole_inputs(a,g)[1]
    h=g['features'][0]['hole']
    h[field]=h['entry_face_tags' if field=='exit_face_tags' else 'exit_face_tags']
    assert tm._hole_inputs(a,g)[1]=={'whole':'AXIAL_MAPPING_CONFLICT'}


def test_surface_and_arc_sign_are_not_the_entrance_direction(originals):
    a=snapshot(moved(originals['coaxial'],placement('spun')))
    p,it=candidate(a)
    for f in a['faces']:
        f['direction']=[-x for x in f['direction']]
    for e in a['edges']:
        if e['circular']:
            arc=e['arc_geometry']
            arc.update(axis=[-x for x in arc['axis']],sweep_radians=-arc['sweep_radians'])
    assert not fc.axial_diagnostics([it],a,p['nx_feature_recognition'])
    assert not tm._hole_inputs(a,graph(p))[1]


@pytest.mark.parametrize('name',['translated','flip','mirror_wall','mirror_end'])
@pytest.mark.parametrize('kind',['eccentric','taper','reverse'])
def test_fragment_of_rejected_stack_does_not_reach_hole_matcher(originals,monkeypatch,name,kind):
    a=snapshot(moved(originals[kind],placement(name)))
    features=[]
    for i,h in enumerate(a['holes'],1):
        features.append(dict(id='h'+str(i),hole_index=i,hole=deepcopy(h),kind=h['kind']+'_bore',
                             width_mm=min(t['diameter'] for t in h['segments']),depth_mm=h['depth'],
                             seed_face_tags=list(h['face_tags'])))
    for face in a['faces']:
        face.update(color=0,attributes={},attributes_complete=True)
    reads=[]
    def record(f,**kwargs):
        reads.append((f['family'],f['source']['hole_index'],f['segments'][0]['diameter_mm']))
        return dict(status='unsupported',ok=False,errors=['offline'],rows=[])
    monkeypatch.setattr(tm.holes,'match_hole',record)
    g=dict(extensions=dict(horizontal_regions=[]),features=features)
    frozen=deepcopy((a,g))
    items,_,_=tm.evaluate(a,g,dict(hole=REF),{})
    assert (a,g)==frozen
    assert not reads, ([(h['kind'],h['entry_face_tags'],h['exit_face_tags']) for h in a['holes']],reads)
    assert all(not it['rows'] for it in items)
    fragments=[it for it in items if it['kind']=='through_bore']
    if kind!='reverse':
        fragment,=fragments
        assert 'AXIAL_SEGMENT_CONFLICT' in fragment['errors'] and fragment['execution_ready'] is False
        assert fragment['feature_id'] in fc.segment_issues(a,items,{})
        native=dict(regions=[],face_inventory=dict(unexplained=[],other_direction_only=[]))
        layer=dict(items=[dict(feature_id=fragment['feature_id'],entity='round_hole')])
        classify.refine(a,fragments,native,layer,tm)
        assert layer['geometry_review']['unresolved_ids']==[fragment['feature_id']]
        assert layer['geometry_review']['classified_records']==0


@pytest.mark.parametrize('stages',[1,2])
@pytest.mark.parametrize('name',['translated','mirror_wall'])
def test_one_and_two_stage_controls_are_not_three_section_fragments(stages,name):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2,gp_Dir,gp_Pnt
    solid=BRepPrimAPI_MakeBox(gp_Pnt(-10,-10,0),gp_Pnt(10,10,12)).Shape()
    for r,lo in [(2.5,-1.),(4.,7.)][:stages]:
        tool=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0,0,lo),gp_Dir(0,0,1)),r,14.).Shape()
        cut=BRepAlgoAPI_Cut(solid,tool)
        assert cut.IsDone()
        solid=cut.Shape()
    a=snapshot(moved(solid,placement(name)))
    h,=a['holes']
    assert h['through'] and len(h['segments'])==stages
    b=Body(a)
    assert not any(fc._continues_across_shoulders(b,t) for t in h['face_tags'])
    g=graph(dict(analysis=a))
    g['features'][0].update(kind=h['kind']+'_bore',hole=h)
    assert not tm._hole_inputs(a,g)[1]
