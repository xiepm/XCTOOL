"""Bounded source scalar adapter for proven single-loop +Z frame features.

1B8070 initializes S=.01 for non-boss/no-inner-loop features and leaves it
there when the outer loop has no circular edges. A boss with no inner-loop
class11 takes S=-1 before examining arcs. This is not S=min(slot width).
"""
import copy
import xc_feature_recognition as geometry

VERSION='0.1.0'
EVIDENCE=dict(aggregate='research/phase23_strategy/frame_size_aggregate_1B8070.c',
    loops='research/phase23_strategy/frame_outer_inner_loops_1837E0.c',
    slope='research/phase23_strategy/frame_subtype_angle_1B6ED0.c',
    consumer='research/phase2/runtime/recovery/phase3/continuation02/strategy_dispatch_1DA820.c',
    provenance='historical capture; not untouched original source; independent native topology adapter')


def attach(feature,analysis):
    f=copy.deepcopy(feature)
    # Discard caller-provided raw metrics before reconstructing current evidence.
    f.pop('source_feature_size_raw',None);f.pop('source_slope_raw',None)
    proof=dict(status='unknown',evidence=copy.deepcopy(EVIDENCE),
        part_tag=analysis.get('part_tag'),body_tag=analysis.get('body_tag'),
        source_classifier_equivalent=False)
    f['source_metric_evidence']=proof
    tags=f.get('seed_face_tags',[])
    faces={v['tag']:v for v in analysis.get('faces',[])}
    edges={v['tag']:v for v in analysis.get('edges',[])}
    f['match_faces']=[dict(face_tag=t,color=faces.get(t,{}).get('color'),
        attributes=copy.deepcopy(faces.get(t,{}).get('attributes')),
        attributes_complete=faces.get(t,{}).get('attributes_complete',False)) for t in tags]
    if len(tags)!=1 or tags[0] not in faces or f.get('unresolved'):
        proof['reason']='single fresh fully classified seed face required';return f
    face=faces[tags[0]]
    if analysis.get('units')!='mm' or not geometry._horizontal(face):
        proof['reason']='metric +Z planar face required';return f
    owned=all(t in edges and edges[t].get('body_tag')==analysis['body_tag'] and
        len(edges[t]['face_tags'])==2 and tags[0] in edges[t]['face_tags'] for t in face['edge_tags'])
    if not owned:
        proof['reason']='current manifold edges and body owner required';return f
    rectangular=geometry._rectangle(face,edges)
    circular_boss=(f.get('kind')=='circular_boss_top' and f.get('family')==11 and len(face['edge_tags'])==1
        and edges[face['edge_tags'][0]].get('circular') is True
        and len(f.get('edge_evidence',[]))==1 and f['edge_evidence'][0].get('role')=='disk_support')
    if not ((rectangular and f.get('kind') in ('closed_pocket','open_pocket','boss_or_top_plane')) or circular_boss):
        proof['reason']='arc/inner-loop source scalar branches not qualified by this adapter';return f
    if f.get('family') not in (11,12,13):
        proof['reason']='source family mapping unavailable';return f
    scalar=-1. if f['family']==11 else .01
    f['source_feature_size_raw']=scalar
    proof.update(status='qualified_source_branch',S=scalar,inner_loop_count=0,
        outer_edge_tags=list(face['edge_tags']),all_outer_edges_linear=rectangular,
        branch='boss_without_inner_loop_class11' if scalar<0 else 'nonboss_no_inner_loop_no_outer_arc',
        dimensions_policy='existing independently measured length/width/depth; not full original descriptor recreation')
    if rectangular and all(x.get('role') in ('wall_above','rim_below') for x in f['edge_evidence']):
        f['source_slope_raw']=0.;proof['slope_branch']='zero initialization; no sloped side plane'
    return f
