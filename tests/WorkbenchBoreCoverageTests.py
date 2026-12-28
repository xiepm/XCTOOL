"""Synthetic D12 references and topology. No private NX files or installed tool library."""
from copy import deepcopy
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/k) for k in ('src', 'runtime/xc', 'runtime/p08')]
import WorkbenchCoverage as coverage
import WorkbenchCsvBoreMill as bm


def example(table):
    # Top plane 1 -- edge 11 -- cone 7 -- edge 12 -- cylinder 8 -- edge 13 -- floor 9.
    # The original planar contour is edge 12 projected to the elevation of plane 1.
    x, y, z, floor = 16., 14., 21., 6.
    b = z-.3
    def arc(tag, faces, level, r):
        point = [x+r, y, level]
        return dict(tag=tag, face_tags=faces, vertices=[point, list(point)], circular=True,
                    body_tag=65, arc_geometry=dict(center=[x,y,level], radius=r, axis=[0,0,1],
                                                   sweep_radians=math.tau))
    edges = [arc(11, [1,7], z, 6.3), arc(12, [7,8], b, 6.), arc(13, [8,9], floor, 6.)]
    common = dict(attributes=[], attributes_complete=True, direction=[0.,0.,1.], sense=-1,
                  uv_bounds=[0.,math.tau], color=1)
    faces = [dict(tag=i, uf_type=22) for i in range(1,7)]
    faces[0].update(point=[13.,13.,z], normal=[0,0,1], edge_tags=[11])
    faces.extend([
        dict(common, tag=7, uf_type=17, point=[x,y,z-.15], normal=[0.,0.,math.sqrt(.5)], radius=6.15,
             radius2=math.pi/4, bounds=[x-6.3,y-6.3,b,x+6.3,y+6.3,z], edge_tags=[11,12]),
        dict(common, tag=8, uf_type=16, point=[x,y,10.], radius=6.,
             bounds=[x-6,y-6,floor,x+6,y+6,b], edge_tags=[12,13]),
        dict(common, tag=9, uf_type=22, normal=[0,0,1], edge_tags=[13],
             bounds=[x-6,y-6,floor,x+6,y+6,floor])])
    seg = dict(face_tag=8, diameter=12., depth=b-floor, top_z=b, bottom_z=floor)
    hole = dict(kind='unknown', termination='unknown', through=False, face_tags=[8], center=[x,y,b],
                segments=[seg], entry_z=b, bottom_z=floor, depth=b-floor, bottom_face_tags=[9],
                entry_face_tags=[], exit_face_tags=[])
    analysis = dict(part_tag=64, body_tag=65, units='mm', bounds=[0,0,0,37,31,z], faces=faces,
                    edges=edges, holes=[hole])
    values = dict(DEPTH=z-floor, DEPTH_1=z-floor, DIAMETER_1=12., X_POSITION=x, Y_POSITION=y, Z_POSITION=z,
                  X_ORIENTATION_D=0., Y_ORIENTATION_D=0., Z_ORIENTATION_D=-1.)
    obs = dict(mode='Parametric', type='STEP1POCKET', parameters=dict(values=values, errors=[]))
    native = dict(status='ok', restored=True, threads=[], direction=[0,0,1],
                  features=[dict(face_tags=[7,8,9], observations=[obs])])
    fc = dict(total_faces=9, references=[dict(tag=t) for t in range(1,7)], unassigned=[],
              feature_faces=3, records=[dict(id='H_001', kind='blind_bore', face_tags=[7,8,9])])
    plan = dict(analysis=analysis, nx_feature_recognition=native,
                face_review=dict(body_tag=65, coverage=fc))
    feature, origin, _ = bm.prove(plan, 1)
    plan['original_hole_matches'] = {'H_001': dict(feature=feature)}
    stages = []
    steel = table in bm.STEEL
    for n, (sha, subtype, builder, tool, kind, _) in bm.PROFILES[table].items():
        stages.append(dict(csv_sha256=table, row_sha256=sha, line=n, nx_subtype=True, unique_tool=True,
                           template='DK-45' if steel else 'DK-6061', nx_builder=builder, tool=tool,
                           subtype=subtype, process_type=kind, native_sha256=bm.STEEL_NATIVE if steel else bm.NATIVE))
    dims = dict(family=15, segments=1, shoulder_face_tags=[], cone_face_tags=[7], seed_face_tags=[8],
                axial_segments=[seg], diameter_mm=12., depth_mm=b-floor)
    item = dict(feature_id='H_001', kind='blind_bore', level='P1', state='csv', base_status='unknown',
                source=dict(sha256=table, line=500), limits=[bm.NOTICE], name='精孔D12盲铣',
                stages=stages, thread_data=[], face_tags=[7,8,9], dimensions=dims)
    plan['process_lookup'] = dict(items=[item])
    steps = [dict(name='STAGE_%s'%a['line'], source=deepcopy(a), builder=a['nx_builder'], feature='H_001',
                  tool=bm.uid(a), geom_tags=[tag], retained=True, length=10., segment=dict(face_tag=8))
             for a, tag in zip(stages, [11,11,8,8,12])]
    steps[-1].pop('segment')
    steps[-1].update(cycle_origin=origin, nominal_rim=dict(center=[x,y,z], radius_mm=6.), raw_diagnostics=[],
                     clsf_sha256='c'*64, full=dict(passed=True, matched=True, part_tags=[65], guard_tags=[66],
                         source_sha256='c'*64, gouge=dict(holder_collisions=0, gouges=0),
                         allowances=dict(PartStock=0., FloorStock=0., WallStock=0., CheckStock=0.)))
    names = [e['name'] for e in steps]
    probes = dict(mesh_sha256='a'*64, face_count=9, sample_count=9, boundary_or_nonmanifold_edges=0,
                  stock=0, missing=0, faces={str(i):dict(count=1,stock=[],missing=[]) for i in range(1,10)})
    state = dict(operations=list(names), csv_frame=dict(steps=steps), final_verification='original',
                 original=dict(residual=probes, mesh=dict(file_sha256='a'*64)))
    info = dict(part_tag=64, operations=list(names), held=[], replay=dict(passed=names, pending=[], transient=[]))
    return plan, state, info


@pytest.mark.parametrize('table', list(bm.PROFILES))
def test_original_d12_rim_keeps_the_top_reference_separate(table):
    p, s, c = example(table)
    before = deepcopy((p,s,c))
    out = coverage.audit(p,s,c)
    assert out['available'] and not out['issues'] and not out['unverified_operations']
    region, = out['regions']
    assert region['linked'] and region['operations'] == s['operations']
    assert region['face_tags'] == [7,8,9] and out['reference_face_tags'] == list(range(1,7))
    assert out['counts']['region_faces'] == 3 and not out['reference_links']
    assert not out['production_release'] and before == (p,s,c)


@pytest.mark.parametrize('change', [
    'large_lip','cylinder_tag','floor_edge','foreign_body','broken_sweep','wrong_center',
    'wrong_reference','wrong_projection','wrong_radius','wrong_origin','wrong_source',
    'wrong_tool','wrong_builder','wrong_datum','missing_projection','missing_step','pending','guard'])
def test_inconsistent_projected_rim_never_completes_a_four_step_link(change):
    p,s,c = example(bm.STEEL[0])
    rim = s['csv_frame']['steps'][-1]
    edges = p['analysis']['edges']
    if change == 'large_lip': rim['geom_tags'] = [11]
    elif change == 'cylinder_tag': rim['geom_tags'] = [8]
    elif change == 'floor_edge': rim['geom_tags'] = [13]
    elif change == 'foreign_body': edges[1]['body_tag'] = 67
    elif change == 'broken_sweep': edges[1]['arc_geometry']['sweep_radians'] = math.pi
    elif change == 'wrong_center': edges[1]['arc_geometry']['center'][0] += .1
    elif change == 'wrong_reference':
        fc = p['face_review']['coverage']
        fc['references'].pop(0)
        fc['unassigned'] = [1]
    elif change == 'wrong_projection': rim['nominal_rim']['center'][2] -= .3
    elif change == 'wrong_radius': rim['nominal_rim']['radius_mm'] = 6.3
    elif change == 'wrong_origin': rim['cycle_origin']['face_tag'] = 7
    elif change == 'wrong_source': rim['source']['row_sha256'] = 'f'*64
    elif change == 'wrong_tool': rim['tool'] += '_other'
    elif change == 'wrong_builder': rim['builder'] = 'PointToPointBuilder'
    elif change == 'wrong_datum': p['original_hole_matches']['H_001']['feature']['source']['conical_entry']['top_face_tag'] = 3
    elif change == 'missing_projection': rim.pop('nominal_rim')
    elif change == 'missing_step': s['csv_frame']['steps'].pop()
    elif change == 'pending': c['replay']['pending'] = [rim['name']]
    elif change == 'guard': rim['full']['gouge']['holder_collisions'] = 1
    out = coverage.audit(p,s,c)
    assert out['available'] and out['issues'] and not out['regions'][0]['linked']
    assert rim['name'] in out['unverified_operations']
    # The entrance of both PTP cycles also depends on this top plane and
    # an inner cone/cylinder joint belonging to the same solid.
    first = 2 if change in ('foreign_body', 'wrong_reference') else 0
    assert out['regions'][0]['operations'] == s['operations'][first:4]
