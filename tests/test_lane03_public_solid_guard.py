"""Cross-check the analytic negative with independent in-memory OCCT cuts.

Requires only test sources and the demo table. No STEP files are written.
Face tags come from each body separately. The tested runtime is selected
before the existing OCCT snapshot helper is imported.
"""
from copy import deepcopy
import math

import pytest

from test_lane03_public_rims import CENTERS, graph, rt
from test_lane03_public_rim_guards import fresh_rows, rows, template_rows
from test_lane03_public_step_rims import occt


def build(occt, crossing):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeCone
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopoDS import TopoDS

    def subtract(body, tool):
        op = BRepAlgoAPI_Cut(body, tool.Shape())
        assert op.IsDone()
        return op.Shape()

    body = BRepPrimAPI_MakeBox(gp_Pnt(-24,-12,0),gp_Pnt(24,12,8)).Shape()
    for x,y,r in CENTERS:
        axis = gp_Ax2(gp_Pnt(x,y,-1),gp_Dir(0,0,1))
        body = subtract(body,BRepPrimAPI_MakeCylinder(axis,r,10.))
        cone = gp_Ax2(gp_Pnt(x,y,7.5),gp_Dir(0,0,1))
        body = subtract(body,BRepPrimAPI_MakeCone(cone,r,r+1.,1.))
    if crossing:
        lateral = gp_Ax2(gp_Pnt(CENTERS[0][0],-13.,4.),gp_Dir(0,1,0))
        body = subtract(body,BRepPrimAPI_MakeCylinder(lateral,1.,26.))
    solids = occt.shape_map(body,TopAbs_SOLID)
    assert solids.Extent() == 1
    solid = TopoDS.Solid_s(solids.FindKey(1))
    assert BRepCheck_Analyzer(solid).IsValid()
    return solid


@pytest.mark.parametrize('crossing',[False,True],ids=['clean','crossing'])
def test_solid_bore_with_intact_circles(rt,occt,crossing):
    from test_lane03_rotation import snapshot, cc, Body
    assert cc is rt.cc and Body is rt.regions.Body
    a = snapshot(build(occt,crossing))
    for face in a['faces']:
        face.update(attributes={},attributes_complete=True,color=0)
    b = Body(a)
    assert not b.invalid and len(a['holes']) == 3
    def index(i):
        x,y,_ = CENTERS[i]
        j, = [j for j,h in enumerate(a['holes'],1) if math.dist(h['center'][:2],(x,y)) < 1e-7]
        return j
    target,neighbor,third = map(index,range(3))
    wall, = a['holes'][target-1]['face_tags']
    other, = a['holes'][neighbor-1]['face_tags']
    cone, = [t for t in b.adj[wall].values() if b.faces[t]['uf_type'] == 17]
    circular = {e for tag in (wall,cone) for e in b.adj[tag] if b.edges[e]['circular']}
    assert len(circular) == 3
    cx,cy,r = CENTERS[0]
    for z,radius in ((0.,r),(7.5,r),(8.,r+.5)):
        edge, = [b.edges[e] for e in circular if abs(b.edges[e]['arc_geometry']['center'][2]-z) < 1e-7]
        rt.bg.ring(edge,[0.,0.,1.],[cx,cy,z],radius)
    cuts = [(e,t) for e,t in b.adj[wall].items() if e not in circular]
    peers = {t for e,t in cuts}
    assert len(peers) == (2 if crossing else 0)
    assert peers == {f['face_tag'] for f in a['excluded_cylinders']}
    for e,t in cuts:
        f = b.faces[t]
        assert f['uf_type'] == 16 and f['sense'] == -1 and abs(f['direction'][1]) > .999999
        assert f['radius'] == pytest.approx(1.) and b.adj[t][e] == wall
        assert not b.edges[e]['linear'] and not b.edges[e]['circular']
    assert rt.mv.sink(b,other)[0] == 'mv_sink_through'
    if crossing:
        with pytest.raises(rt.mv.REJECT):
            rt.mv.sink(b,wall)
    else:
        assert rt.mv.sink(b,wall)[0] == 'mv_sink_through'
    before = deepcopy(a)
    selected = rows(rt,a,target)
    for i in (neighbor,third):
        assert rt.hm.normalized_hole(a,i)['conical_entry']
    assert all(status == 'matched' and lines for status,lines in rows(rt,a,neighbor).values())
    key = 'H_%03d'%target
    raw = fresh_rows(rt,a)
    assert raw['H_%03d'%neighbor][0] == 'matched'
    selected['raw_graph'] = raw[key]
    projected = rt.hm.normalized_hole(a,target)
    if projected['kind'] == 'through':
        g = graph(rt,a)
        issues = rt.tm._hole_inputs(a,g)[1]
        template = template_rows(rt,a,g)
        assert template['H_%03d'%neighbor][0] == 'matched'
        selected['template'] = template[key]
    else:
        assert crossing and projected['kind'] == 'unknown' and 'conical_entry' not in projected
        issues = {}
    assert a == before
    if not crossing:
        assert not issues and all(s == 'matched' and lines for s,lines in selected.values())
    elif (any(s == 'matched' or lines for s,lines in selected.values())
          or (projected['kind'] == 'through' and key not in issues)):
        pytest.fail(f'Intact rims with {len(peers)} transverse walls, {key}: graph={issues} rows={selected}',
                    pytrace=False)
