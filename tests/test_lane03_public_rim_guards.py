"""Negative integration checks for a shared plate: both public hole lookup policies.

Run this file separately when comparing a different source tree. The only
CSV used here is the packaged demo source, checked against its digest.
"""
from copy import deepcopy
import math
from pathlib import Path

import pytest

from test_lane03_public_rims import (CENTERS, ROOT, ROLES, cut, digest, good, graph, interfaces,
                                     plate, point, rt, sink, vector, box)


def through_crossing(rt, pose):
    """Give bore 1 a real side opening without cutting any of its three rims.

    A transverse cylinder of radius 1 runs through the vertical wall at Z=4
    between opposite Y planes. Its two disconnected wall patches each
    have one exterior circle and one noncircular intersection loop. At
    x=x0+1, z=4 the interface is at y0 +/- sqrt(R**2-1).
    """
    a = plate(rt,pose)
    by_tag = {f['tag']:f for f in a['faces']}
    cx,cy,r = CENTERS[0]
    for side,outer,t in ((-1,3,101),(1,5,102)):
        extent = cy+side*math.sqrt(r*r-1.)
        y = 12.*side
        axis = vector(pose,(0.,side,0.))
        patch = dict(tag=t, uf_type=16, sense=-1, radius=1., radius2=0.,
                     direction=axis, point=point(pose,(cx,y,4.)),
                     normal=vector(pose,(-1.,0.,0.)), edge_tags=[],
                     uv_bounds=[0.,math.tau,0.,abs(y-extent)], color=129,
                     bounds=box(pose,(cx-1.,extent,3.),(cx+1.,y,5.)),
                     attributes={}, attributes_complete=True)
        a['faces'].append(patch)
        for other,ordinate in ((outer,y),(11,extent)):
            eid = 500+len(a['edges'])
            pos = point(pose,(cx+1.,ordinate,4.))
            edge = dict(tag=eid, body_tag=a['body_tag'], face_tags=[other,t], linear=False,
                        circular=other==outer, vertices=[pos,list(pos)])
            if other == outer:
                edge['arc_geometry'] = dict(center=point(pose,(cx,y,4.)),radius=1.,
                                            axis=list(axis),sweep_radians=math.tau)
            a['edges'].append(edge)
            by_tag[other]['edge_tags'].append(eid)
            patch['edge_tags'].append(eid)
    a['holes'],a['excluded_cylinders'] = rt.cc._hole_candidates(a['faces'],a['bounds'])
    assert not rt.regions.Body(a).invalid
    assert [h['face_tags'] for h in a['holes']] == [[11],[13],[15]]
    assert {t['face_tag'] for t in a['excluded_cylinders']} == {101,102}
    return a


def rows(rt,a,idx):
    import xc_hole_sequence_native as sequence
    assert Path(sequence.__file__).resolve().parent == ROOT/'runtime/xc'
    assert sequence.matching is rt.hm
    source = rt.hp.strategy.SOURCE
    assert source.resolve().is_relative_to(ROOT) and digest(source) == rt.hp.strategy.SOURCE_SHA256
    selected = dict(source_path=str(source),source_bytes=source.read_bytes())
    result = {}
    for name,lookup in [('direct',lambda: rt.hp.match(a,idx,'ms_hole_demo_v1')),
                        ('sequence',lambda: sequence.match(a,idx,selected))]:
        try:
            match = lookup()
        except rt.hm.HoleMatchingError as exc:
            result[name] = (exc.code,[])
        else:
            assert not match['native_verified'] and not match['freshness_verified']
            result[name] = (match['status'], [r['source']['line'] for r in match['rows']])
    return result


def fresh_rows(rt,a):
    """Read the actual recognized hole nodes, separate from the projection test."""
    data = deepcopy(a)
    bounds = data['bounds']
    data.update(geometry_supported=True,size=[bounds[j+3]-bounds[j] for j in range(3)],
                horizontal_face_tags=[f['tag'] for f in data['faces'] if rt.cc._horizontal(f)])
    for f in data['faces']:
        if f['uf_type'] == 22:
            f.setdefault('radius',0.)
    for e in data['edges']:
        e.setdefault('kind','Linear' if e['linear'] else 'Circular' if e['circular'] else 'Other')
    recognized = rt.tm.geo.recognize_extended(data)
    assert not recognized['extensions']['native_verified']
    holes = [f for f in recognized['features'] if 'hole_index' in f]
    assert len(holes) == len(data['holes'])
    assert all(f['hole'] == data['holes'][f['hole_index']-1] for f in holes)
    return template_rows(rt,data,dict(recognized,features=holes))


def template_rows(rt,a,g):
    """Use the real source-order evaluator with an axial-only graph."""
    source = rt.hp.strategy.SOURCE
    assert source.resolve().is_relative_to(ROOT) and digest(source) == rt.hp.strategy.SOURCE_SHA256
    refs = dict(hole=dict(path=str(source),sha256=rt.hp.strategy.SOURCE_SHA256))
    items,frames,matches = rt.tm.evaluate(a,g,refs,None)
    assert not frames and len(items) == len(matches) == len(g['features'])
    return {key:(m['status'],[r['source']['line'] for r in m['rows']]) for key,m in matches.items()}


def control(rt,a):
    good(rt,a,2,'up')
    assert all(status == 'matched' and lines for status, lines in rows(rt,a,2).values())
    assert fresh_rows(rt,a)['H_002'] == rows(rt,a,2)['sequence']


def reject(rt, a, g):
    before = deepcopy(a)
    with pytest.raises(rt.mv.REJECT):
        sink(rt,a,1)
    for other in (2,3):
        assert rt.hm.feature_from_analysis(a,other)['family'] == 11
    issues = rt.tm._hole_inputs(a,g)[1]
    selected = rows(rt,a,1)
    template = template_rows(rt,a,g)
    selected['template'] = template['H_001']
    raw = fresh_rows(rt,a)
    selected['raw_graph'] = raw['H_001']
    assert raw['H_002'] == template['H_002']
    assert template['H_002'][0] == 'matched' and template['H_002'][1]
    assert set(issues) <= {'H_001'}
    assert all(status == 'matched' and lines for status,lines in rows(rt,a,2).values())
    assert a == before
    if any(status == 'matched' or lines for status,lines in selected.values()) or 'H_001' not in issues:
        pytest.fail(f'Unresolved bore 1 reached lookup: graph={issues} rows={selected}',pytrace=False)


def test_bound_demo_source_positive_and_negative_control(rt):
    a = plate(rt)
    control(rt,a)
    g = graph(rt,a)
    assert rows(rt,a,1) == rows(rt,a,2)
    cut(interfaces(a,1)['neck'])
    reject(rt,a,g)


@pytest.mark.parametrize('pose',['up','mirror_x','mirror_y'])
def test_crossing_sidewall_never_becomes_an_independent_bore(rt,pose):
    a = through_crossing(rt,pose)
    g = graph(rt,plate(rt,pose))
    reject(rt,a,g)


@pytest.mark.parametrize('pose',['up','mirror_x'])
@pytest.mark.parametrize('role',ROLES)
def test_saved_normalization_cannot_bypass_fresh_circular_interfaces(rt,pose,role):
    a = plate(rt,pose)
    g = graph(rt,a)
    # Only change a copy. A prior projection can never attest new edges.
    a['holes'][0] = deepcopy(g['features'][0]['hole'])
    cut(interfaces(a,1)[role])
    reject(rt,a,g)


@pytest.mark.parametrize('fault',['edge_only_wall','edge_only_cone','explicit_crossing'])
def test_incomplete_inventory_still_preserves_conflict(rt,fault):
    a = plate(rt,'mirror_x')
    g = graph(rt,a)
    if fault == 'explicit_crossing':
        a['holes'][0]['crossing_face_tags'] = [101]
    else:
        # Simulate one lost face-side owner list. A new edge still points at
        # the wall or the cone. None of the original circular records changed.
        tag = 11 if fault == 'edge_only_wall' else 12
        e = deepcopy(a['edges'][0])
        e.update(tag=708,face_tags=[tag,3])
        a['edges'].append(e)
        next(f for f in a['faces'] if f['tag'] == 3)['edge_tags'].append(e['tag'])
    original = deepcopy(a)
    assert rt.hm.normalized_hole(a,1)['kind'] == 'unknown'
    assert rt.tm._hole_inputs(a,g)[1] == {'H_001':'AXIAL_MAPPING_CONFLICT'}
    assert set(status for status,lines in rows(rt,a,1).values()) == {'UNSUPPORTED_FAMILY'}
    assert all(status == 'matched' and lines for status,lines in rows(rt,a,2).values())
    assert a == original


def test_only_graph_may_carry_a_derived_cone(rt):
    a = plate(rt)
    g = graph(rt,a)
    assert not rt.tm._hole_inputs(a,g)[1]
    assert template_rows(rt,a,g)['H_001'] == rows(rt,a,1)['sequence']
    a['holes'][0] = deepcopy(g['features'][0]['hole'])
    with pytest.raises(rt.hm.HoleMatchingError) as exc:
        rt.hm.normalized_hole(a,1)
    assert exc.value.code == 'UNSUPPORTED_GEOMETRY'
    assert all(status == 'UNSUPPORTED_GEOMETRY' and not lines for status,lines in rows(rt,a,1).values())
    assert all(status == 'matched' and lines for status,lines in rows(rt,a,2).values())


@pytest.mark.parametrize('pose',['flip','mirror_z'])
def test_upside_down_mouth_is_not_a_forward_opening(rt,pose):
    a = plate(rt,pose)
    raw = fresh_rows(rt,a)
    assert len(raw) == 3
    for i in (1,2,3):
        good(rt,a,i,pose)
        assert all(status != 'matched' and not lines for status,lines in rows(rt,a,i).values())
        assert raw['H_%03d'%i] == ('unsupported',[])


@pytest.mark.parametrize('role',ROLES)
def test_equal_radius_on_same_plane_is_not_the_same_circle(rt,role):
    a = plate(rt,'mirror_x')
    g = graph(rt,a)
    target = interfaces(a,1)[role]
    source = interfaces(a,2)[role]
    assert target['arc_geometry']['radius'] == source['arc_geometry']['radius']
    assert target['arc_geometry']['center'][2] == source['arc_geometry']['center'][2]
    assert target['arc_geometry']['center'] != source['arc_geometry']['center']
    for field in ('arc_geometry','vertices'):
        target[field] = deepcopy(source[field])
    reject(rt,a,g)
