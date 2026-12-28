"""Read only the public example manifest and its STEP geometry, without NX.

The second test reuses the existing OCCT coupon reader. No model snapshots,
saved user tables, or private paths are required.
"""
from copy import deepcopy
import math
import re
import sys

import pytest

from test_lane03_public_rims import ROOT, cut, digest, rt


QUICK = 'CLAMP COVER HOUSING NEST VALVE YOKE'.split()
REGIONS = 'BLOCK CROSS DIE FLOW LOCK PORT RAIL SLIDE TILT TWIN TWIN_YOKE VAULT VECTOR'.split()
PARTS = ('CONTROL FREEFORM PROFILES PROFILES_XC_RELIEF_TEST SLOTS THREAD '
         'THREAD_XC_RELIEF_TEST XC067_REAR').split()
STEPS = [f'examples/quick/{k}.step' for k in QUICK] + [f'examples/regions/{k}.step' for k in REGIONS]


@pytest.fixture(scope='module')
def samples(rt):
    manifest = ROOT/'payload.sha256'
    assert manifest.is_file() and manifest.stat().st_size < 2*1024*1024
    rows = {}
    for line in manifest.read_text(encoding='utf-8-sig').splitlines():
        sha, name = line.split('  ',1)
        assert name not in rows and re.fullmatch('[a-f0-9]{64}',sha)
        rows[name] = sha
    public = {k for k in rows if k.startswith('examples/') and k.lower().endswith(('.step','.prt'))}
    assert public == set(STEPS) | {f'examples/{k}.prt' for k in PARTS}
    source = rt.hp.strategy.SOURCE.resolve().relative_to(ROOT).as_posix()
    assert rows[source] == rt.hp.strategy.SOURCE_SHA256
    for name in sorted(public | {source}):
        path = (ROOT/name).resolve()
        assert path.is_relative_to(ROOT) and digest(path) == rows[name]
    return rows


def test_public_examples_and_demo_are_packaged_without_a_lane_journal(samples):
    for name in samples:
        assert not any(piece in name.lower() for piece in ('lane03','handoff_r','parallel011'))
    assert len(STEPS) == 19 and len(PARTS) == 8


@pytest.fixture(scope='module')
def occt(rt):
    pytest.importorskip('OCP')
    # Keep the tested runtime first when a coupon helper sets its own search path.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, 'path', list(sys.path))
        import Lane03Coupons as coupons
    return coupons


def curves(occt, solid):
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    edges = occt.shape_map(solid,TopAbs_EDGE)
    for i in range(1,edges.Extent()+1):
        e = TopoDS.Edge_s(edges.FindKey(i))
        if BRep_Tool.Degenerated_s(e):
            continue
        c = BRepAdaptor_Curve(e)
        if c.GetType() != GeomAbs_Circle:
            continue
        circ = c.Circle()
        lo,hi = c.FirstParameter(),c.LastParameter()
        arc = dict(center=list(circ.Location().Coord()),axis=list(circ.Axis().Direction().Coord()),
                   radius=circ.Radius(),sweep_radians=hi-lo)
        yield dict(tag=i,circular=True,arc_geometry=arc,vertices=[list(c.Value(t).Coord()) for t in (lo,hi)])


def check_ring(rt, e):
    arc = e['arc_geometry']
    u = arc['axis']
    args = arc['center'],arc['radius']
    complete = abs(arc['sweep_radians']-math.tau) < 1e-8
    assert complete == (math.dist(*e['vertices']) < 1e-8)
    for sign in (1,-1):
        axis = [sign*x for x in u]
        rt.bg.ring(e,axis,*args,full=False)
        if complete:
            rt.bg.ring(e,axis,*args)
            incomplete = deepcopy(e)
            cut(incomplete)
            rt.bg.ring(incomplete,axis,*args,full=False)
        else:
            incomplete = e
        with pytest.raises(ValueError):
            rt.bg.ring(incomplete,axis,*args)
    return complete


def cones(occt, solid):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone
    from OCP.TopAbs import TopAbs_FACE,TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    faces = occt.shape_map(solid,TopAbs_FACE)
    for j in range(1,faces.Extent()+1):
        face = TopoDS.Face_s(faces.FindKey(j))
        surf = BRepAdaptor_Surface(face)
        if surf.GetType() == GeomAbs_Cone:
            local = occt.shape_map(face,TopAbs_EDGE)
            edges = occt.shape_map(solid,TopAbs_EDGE)
            inventory = occt.occt_snapshot(solid)['faces']
            sides = []
            for e in curves(occt,face):
                assert abs(e['arc_geometry']['sweep_radians']-math.tau) < 1e-8
                tag = edges.FindIndex(local.FindKey(e['tag']))
                adjacent, = [f for f in inventory if f['tag'] != j and tag in f['edge_tags']]
                sides.append((round(e['arc_geometry']['radius'],5),adjacent['uf_type']))
            yield round(math.degrees(surf.Cone().SemiAngle()),5),tuple(sorted(sides))


def test_all_manifest_step_circular_edges(rt,samples,occt):
    results = {}
    conical = {}
    for name in STEPS:
        body = occt.step_solid(ROOT/name)
        full = partial = 0
        for e in curves(occt,body):
            if check_ring(rt,e):
                full += 1
            else:
                partial += 1
        key = (ROOT/name).stem
        results[key] = (full,partial)
        context = sorted(cones(occt,body))
        if context:
            conical[key] = context
        assert digest(ROOT/name) == samples[name]
    assert results == {
        'CLAMP': (4,8), 'COVER': (0,12), 'HOUSING': (0,8), 'NEST': (6,20),
        'VALVE': (6,12), 'YOKE': (4,16), 'BLOCK': (6,8), 'CROSS': (18,0),
        'DIE': (8,20), 'FLOW': (4,0), 'LOCK': (4,8), 'PORT': (8,8),
        'RAIL': (10,12), 'SLIDE': (8,16), 'TILT': (0,8), 'TWIN': (4,0),
        'TWIN_YOKE': (10,16), 'VAULT': (4,16), 'VECTOR': (0,8),
    }
    assert conical == {'CROSS': sorted([(59.,((2.5,16),(4.,16)))] +
                                       [(59.,((r,16),)) for r in (1.65,1.65,2.5,2.5)])}
