"""Public, offline mouth checks. No native session, saved analysis or user assets.

Normally use the adjacent source tree. For a read-only comparison run this
file alone with XC_LANE03_REVIEW_ROOT pointing at the tree to review.
"""
from copy import deepcopy
import hashlib
import math
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest


ROOT = Path(os.environ.get('XC_LANE03_REVIEW_ROOT', Path(__file__).resolve().parents[1])).resolve()
POSES = {'up': (1, 2, 3), 'mirror_x': (-1, 2, 3), 'mirror_y': (1, -2, 3),
         'swap': (2, 1, 3), 'mirror_z': (1, 2, -3), 'flip': (1, -2, -3),
         'left': (-3, 2, 1), 'right': (3, 2, -1), 'front': (1, -3, 2), 'back': (1, 3, -2)}
CENTERS = ((-14., 2., 3.), (0., -2., 3.), (14., 1., 4.))
ROLES = ('mouth', 'neck', 'exit')


def digest(path):
    assert path.is_file() and path.stat().st_size < 2*1024*1024
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope='module')
def rt():
    assert 'NXOpen' not in sys.modules
    dirs = [ROOT/d for d in ('runtime/xc', 'runtime/p08', 'src', 'runtime/xc/validation')]
    hm_dir = dirs[0]
    with pytest.MonkeyPatch.context() as change:
        change.setattr(sys, 'path', [str(d) for d in dict.fromkeys([hm_dir]+dirs)] + sys.path)
        import complex_cam as cc
        import xc_hole_matching as hm
        import xc_template_match as tm
        import xc_hole_process as hp
        import xc_nx_bore_groups as bg
        import xc_feature_coverage as fc
        import xc_multiview as mv
        import xc_nx_regions as regions
        modules = (cc, hm, tm, hp, bg, fc, mv, regions, tm.geo, hp.strategy)
        assert all(Path(m.__file__).resolve().parent == (hm_dir if m is hm else dirs[0])
                   for m in modules), 'Run separately for alternate root'
        assert tm.holes is hp.matching is hm and mv.ring is bg.ring
        before = {m.__name__: digest(Path(m.__file__)) for m in modules}
        yield NS(cc=cc, hm=hm, tm=tm, hp=hp, bg=bg, fc=fc, mv=mv, regions=regions)
        assert {m.__name__: digest(Path(m.__file__)) for m in modules} == before
        assert 'NXOpen' not in sys.modules


def vector(pose, p):
    return [p[abs(i)-1] * (1 if i > 0 else -1) for i in POSES[pose]]


def point(pose, p):
    return [v+t for v, t in zip(vector(pose, p), (23., -13., 11.))]


def box(pose, lo, hi):
    p, q = point(pose, lo), point(pose, hi)
    return [min(a, b) for a, b in zip(p, q)] + [max(a, b) for a, b in zip(p, q)]


def plate(rt, pose='up', *, conical=True):
    """Three independent axial bores, two equal diameters, common support planes.

    The analytic blank, plane boundary and each circle are built together.
    Indices here have meaning only in this in-memory example.
    """
    data = dict(units='mm', body_tag=210, part_tag=302, faces=[], edges=[],
                bounds=box(pose, (-24., -12., 0.), (24., 12., 8.)))
    faces = {}

    def face(t, kind, p, n, lo, hi, r=0., angle=0.):
        f = dict(tag=t, uf_type=kind, point=point(pose,p), sense=1 if kind == 22 else -1,
                 direction=vector(pose, n if kind == 22 else (0.,0.,1.)), normal=vector(pose,n),
                 uv_bounds=[0., math.tau, 0., 1.], bounds=box(pose,lo,hi),
                 radius=r, radius2=angle, edge_tags=[], color=129, attributes={}, attributes_complete=True)
        data['faces'].append(f)
        faces[t] = f

    def edge(a, b, p, q, center=None, radius=None):
        t = 500+len(data['edges'])
        e = dict(tag=t, body_tag=data['body_tag'], face_tags=[a,b], circular=center is not None,
                 linear=center is None, vertices=[point(pose,p),point(pose,q)])
        if center is not None:
            e['arc_geometry'] = dict(center=point(pose,center), radius=radius,
                                     axis=vector(pose, (0.,0.,1.)), sweep_radians=math.tau)
        for k in (a,b):
            faces[k]['edge_tags'].append(t)
        data['edges'].append(e)

    corners = [(-24.,-12.), (24.,-12.), (24.,12.), (-24.,12.)]
    for z, tag, sign in ((0.,1,-1.), (8.,2,1.)):
        face(tag,22,(0.,0.,z),(0.,0.,sign),(-24.,-12.,z),(24.,12.,z))
    for i,n in enumerate(((0.,-1.,0.),(1.,0.,0.),(0.,1.,0.),(-1.,0.,0.))):
        p, q = corners[i], corners[(i+1)%4]
        face(3+i,22,(*p,0.),n,(*p,0.),(*q,8.))
    for i,p in enumerate(corners):
        q = corners[(i+1)%4]
        edge(3+i,3+(i+3)%4,(*p,0.),(*p,8.))
        edge(3+i,1,(*p,0.),(*q,0.))
        edge(3+i,2,(*p,8.),(*q,8.))
    for i,(x,y,r) in enumerate(CENTERS):
        wall, cone = 11+2*i, 12+2*i
        z = 7.5 if conical else 8.
        face(wall,16,(x,y,z/2),(-1.,0.,0.),(x-r,y-r,0.),(x+r,y+r,z),r)
        if conical:
            big = r+8.-z
            c = math.sqrt(.5)
            face(cone,17,(x,y,8.),(-c,0.,c),(x-big,y-big,z),(x+big,y+big,8.),big, math.pi/4)
            edge(2,cone,(x+big,y,8.),(x+big,y,8.),(x,y,8.),big)
        edge(cone if conical else 2,wall,(x+r,y,z),(x+r,y,z),(x,y,z),r)
        edge(wall,1,(x+r,y,0.),(x+r,y,0.),(x,y,0.),r)
    data['holes'], data['excluded_cylinders'] = rt.cc._hole_candidates(data['faces'],data['bounds'])
    assert not rt.regions.Body(data).invalid
    return data


def interfaces(a, index):
    wall = 11+2*(index-1)
    def between(left, right):
        e, = [e for e in a['edges'] if set(e['face_tags']) == {left,right}]
        return e
    result = dict(exit=between(wall,1))
    if any(f['tag'] == wall+1 for f in a['faces']):
        result.update(mouth=between(wall+1,2), neck=between(wall,wall+1))
    else:
        result.update(mouth=between(wall,2))
    return result


def graph(rt, a):
    rows = []
    for idx in range(1,len(a['holes'])+1):
        h = deepcopy(rt.hm.normalized_hole(a,idx))
        assert h['kind'] == 'through' and h['through'] is True
        rows.append(dict(id='H_%03d'%idx, hole_index=idx, kind='through_bore', hole=h,
                         width_mm=h['segments'][0]['diameter'], depth_mm=h['depth'],
                         seed_face_tags=list(h['face_tags'])))
    return dict(features=rows, extensions=dict(horizontal_regions=[]))


def cut(edge):
    # A geometrically consistent 270 degree arc, not merely a different
    # sweep flag. Rotate the end radius in the circle's own oriented plane.
    g = edge['arc_geometry']
    u = g['axis']
    c = g['center']
    v = [x-y for x,y in zip(edge['vertices'][0],c)]
    theta = math.copysign(1.5*math.pi,g['sweep_radians'])
    right = [u[(i+1)%3]*v[(i+2)%3] - u[(i+2)%3]*v[(i+1)%3] for i in range(3)]
    g['sweep_radians'] = theta
    edge['vertices'][1] = [x+math.cos(theta)*y+math.sin(theta)*z for x,y,z in zip(c,v,right)]


def sink(rt, a, idx):
    return rt.mv.sink(rt.regions.Body(a), 11+2*(idx-1))


def good(rt, a, idx, pose):
    kind, faces, d = sink(rt, a, idx)
    x, y, r = CENTERS[idx-1]
    assert kind == 'mv_sink_through' and set(faces) == {11+2*(idx-1),12+2*(idx-1)}
    assert d['entry_face_tag'] == 2 and d['exit_face_tag'] == 1
    assert d['access_axis'] == vector(pose,(0.,0.,1.))
    assert d['entry_center_mm'] == point(pose,(x,y,8.))
    assert (d['diameter_mm'],d['second_diameter_mm'],d['depth_mm']) == (2*r,2*r+1.,8.)


@pytest.mark.parametrize('pose', POSES)
@pytest.mark.parametrize('reverse_arc', (False,True))
def test_shared_planes_and_signed_views(rt, pose, reverse_arc):
    a = plate(rt, pose)
    if reverse_arc:
        for e in a['edges']:
            if e['circular']:
                arc = e['arc_geometry']
                arc['axis'] = [-v for v in arc['axis']]
                arc['sweep_radians'] *= -1
            e['face_tags'].reverse()
        a['edges'].reverse()
        a['faces'].reverse()
    before = deepcopy(a)
    for i in (1,2,3):
        good(rt,a,i,pose)
    if POSES[pose][-1] == 3:
        g = graph(rt,a)
        assert len(g['features']) == 3
        assert not rt.tm._hole_inputs(a,g)[1]
        for i in (1,2,3):
            entry = rt.hm.feature_from_analysis(a,i)['source']['conical_entry']
            assert entry['large_edge_tag'] == interfaces(a,i)['mouth']['tag']
            assert entry['small_edge_tag'] == interfaces(a,i)['neck']['tag']
    else:
        for i in range(1,len(a['holes'])+1):
            h = rt.hm.normalized_hole(a,i)
            assert not h.get('conical_entry') and h['kind'] != 'through'
        if abs(POSES[pose][-1]) != 3:
            assert not a['holes'] and len(a['excluded_cylinders']) == 3
    assert a == before


@pytest.mark.parametrize('pose', POSES)
@pytest.mark.parametrize('role', ROLES)
def test_cropped_arc_on_one_coplanar_bore(rt, pose, role):
    a = plate(rt,pose)
    forward = POSES[pose][-1] == 3
    g = graph(rt,a) if forward else None
    edge = interfaces(a,2)[role]
    cut(edge)
    arc = edge['arc_geometry']
    rt.bg.ring(edge,arc['axis'],arc['center'],arc['radius'],full=False)
    with pytest.raises(ValueError):
        rt.bg.ring(edge,arc['axis'],arc['center'],arc['radius'])
    with pytest.raises(rt.mv.REJECT):
        sink(rt,a,2)
    for i in (1,3):
        good(rt,a,i,pose)
    if forward:
        assert rt.hm.normalized_hole(a,2)['kind'] == 'unknown'
        with pytest.raises(rt.hm.HoleMatchingError) as err:
            rt.hm.feature_from_analysis(a,2)
        assert err.value.code == 'UNSUPPORTED_FAMILY'
        assert rt.tm._hole_inputs(a,g)[1] == {'H_002':'AXIAL_MAPPING_CONFLICT'}
        for idx in (1,3):
            assert rt.hm.feature_from_analysis(a,idx)['family'] == 11


@pytest.mark.parametrize('pose', ['up','mirror_z','mirror_x'])
@pytest.mark.parametrize('role', ['mouth','exit'])
def test_plain_through_uses_its_own_both_complete_rims(rt, pose, role):
    a = plate(rt,pose,conical=False)
    g = graph(rt,a)
    assert not rt.tm._hole_inputs(a,g)[1]
    cut(interfaces(a,1)[role])
    assert rt.tm._hole_inputs(a,g)[1] == {'H_001':'AXIAL_SEGMENT_CONFLICT'}
    feature = rt.hm.feature_from_analysis(a,1)
    result = rt.tm.single_bore_rejection(a,1,feature)
    assert result['status'] == 'invalid' and not result['rows']
    assert result['errors'][0]['code'] == 'AXIAL_SEGMENT_CONFLICT'
    assert rt.hp.match(a,1,'ms_hole_demo_v1')['status'] == 'invalid'
    assert not rt.tm.single_bore_rejection(a,2,rt.hm.feature_from_analysis(a,2))
