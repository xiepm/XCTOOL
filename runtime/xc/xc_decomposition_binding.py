"""Consume proved compound floor widths without creating virtual operations.

The entire existing trimmed floor remains the native machining region. A
rectangle cover only constrains cutter diameter; it does not certify reach,
removed volume, sharp-corner cleanup, or a virtual boundary's machinability.
"""
import copy
import math

VERSION = '0.1.0'


def floor_passage_limits(details):
    """Constrain only recessed rectangular shelves with proved inner loops.

    This is a conservative cutter-disc fit inside the trimmed floor, including
    downward openings. It does not assign an island role or alter boundaries.
    Top lands without a complete rising outer wall retain their existing route.
    """
    result = {}
    tol = 1.e-6

    def rectangle(loop):
        segments = loop.get('segments', [])
        if loop.get('kind') != 'polygon' or len(segments) != 4 or any(s.get('kind') != 'line' for s in segments):
            return False
        vectors = []
        for s, following in zip(segments, segments[1:] + segments[:1]):
            a, b = s['start'], s['end']
            if any(not math.isfinite(x) for x in a+b) or math.dist(b, following['start']) > tol:
                return False
            v = [b[j]-a[j] for j in (0, 1)]; length = math.hypot(*v)
            if length <= tol:return False
            vectors.append([x/length for x in v])
        return all(abs(sum(a[j]*b[j] for j in (0,1))) < 1.e-7
                   for a,b in zip(vectors,vectors[1:]+vectors[:1]))

    def distance(point, segment):
        a,b=segment['start'],segment['end'];v=[b[i]-a[i] for i in (0,1)]
        t=max(0.,min(1.,sum((point[i]-a[i])*v[i] for i in (0,1))/sum(x*x for x in v)))
        return math.hypot(*(point[i]-a[i]-t*v[i] for i in (0,1)))

    # A recessed C/U-shaped shelf can have downward rims and no uniform
    # wall depth. Its proved rectangle cover still constrains a floor-only
    # cutter disc; this is not a pocket classifier or roughing width rule.
    domains={tuple(r.get('seed_face_tags',[])):r for r in details.get('analytic_floor_domains',[])}
    for region in details.get('planar_regions', []):
        domain=domains.get(tuple(region.get('seed_face_tags',[])),{})
        boundary=domain.get('boundary',{});loops=boundary.get('loops',[])
        if (domain.get('status')!='proven_trimmed_domain' or boundary.get('status')!='proven'
            or len(loops)!=1 or loops[0].get('kind')!='polygon' or loops[0].get('nesting_depth')!=0):continue
        edges=loops[0].get('segments',[])
        if len(edges)<=4 or any(e.get('kind')!='line' for e in edges):continue
        if any(math.dist(e['end'],following['start'])>tol for e,following in zip(edges,edges[1:]+edges[:1])):continue
        children=region.get('constituents',[])
        if (region.get('status')!='proven_planar_cover' or
            not region.get('rectangle_cover_complete') or len(children)<2 or
            not any(d.get('connector_kind')=='planar_wall_strip' and d.get('depth_mm',0)>tol
                    for d in region.get('depth_evidence',[]))):continue
        widths=[float(c['width_mm']) for c in children]
        if not all(math.isfinite(w) and w>tol for w in widths):raise ValueError('Invalid shelf cover width')
        tags=region['seed_face_tags']
        if len(tags)!=1:continue
        result[tags[0]]=dict(feature_id=region['feature_id'],seed_face_tags=list(tags),
            width_mm=min(widths),constituent_keys=[c['stable_key'] for c in children],
            region_key=region['stable_key'],analysis_sha256=details['scope']['analysis_sha256'],
            source_sha256=copy.deepcopy(details['scope']['source_sha256']),
            policy='floor-only cutter disc bounded by proved recessed shelf rectangle cover',
            scope='trimmed floor only; no change to roughing or feature classification',coverage_verified=False)

    for region in details.get('analytic_floor_domains', []):
        boundary=region.get('boundary', {});loops=boundary.get('loops', [])
        if region.get('status')!='proven_trimmed_domain' or boundary.get('status')!='proven' or len(loops)<2:
            continue
        outer=[l for l in loops if l.get('nesting_depth')==0]
        inner=[l for l in loops if l.get('nesting_depth')==1]
        if len(outer)!=1 or len(inner)!=len(loops)-1 or not all(rectangle(l) for l in loops):continue
        walls={r['side_face_tag']:r for r in region.get('depth_evidence', [])
               if r.get('connector_kind')=='planar_wall_strip' and r.get('depth_mm',0)>tol
               and abs(r.get('tilt_from_vertical_deg',999))<1.e-7}
        if not all(s['adjacent_face_tag'] in walls for s in outer[0]['segments']):continue
        pairs=[]
        for i,left in enumerate(loops):
            for right in loops[i+1:]:
                gap=min(distance(p,s) for a,b in ((left,right),(right,left))
                        for edge in a['segments'] for p in (edge['start'],edge['end']) for s in b['segments'])
                pairs.append(dict(edge_tags=[list(left['edge_tags']),list(right['edge_tags'])],gap_mm=gap))
        if not pairs or min(p['gap_mm'] for p in pairs)<=tol:continue
        tags=region['seed_face_tags']
        if len(tags)!=1:raise ValueError('Ambiguous recessed floor passage')
        if tags[0] in result and result[tags[0]]['width_mm']<=min(p['gap_mm'] for p in pairs):continue
        result[tags[0]]=dict(feature_id=region['feature_id'],seed_face_tags=list(tags),
            width_mm=min(p['gap_mm'] for p in pairs),loop_clearances=pairs,
            region_key=region['stable_key'],outer_wall_faces=sorted(walls),
            analysis_sha256=details['scope']['analysis_sha256'],source_sha256=copy.deepcopy(details['scope']['source_sha256']),
            policy='floor-only cutter disc inside proved rectangular trim; no boundary-side changes',
            scope='recessed floor only; not global roughing diameter',coverage_verified=False)
    return result


def diameter_limits(details):
    result = {}
    for region in details['planar_regions']:
        if (region.get('status') != 'proven_planar_cover'
                or not region.get('rectangle_cover_complete')
                or not region.get('constituents')
                or region.get('depth_mm') is None or region['depth_mm'] <= 0):
            continue
        children = region['constituents']
        # A top land's rectangle cover is not a recess. Require the real side
        # strips, rather than treating every narrow material strip as a slot.
        if not all(all(row['inward_vertical_plane_verified']
                       for side in child['boundary_evidence']
                       for row in side['native_boundary']) for child in children):
            continue
        widths = [float(child['width_mm']) for child in children]
        if not all(math.isfinite(w) and w > 0 for w in widths):
            raise ValueError('Invalid proved channel width')
        tags = region['seed_face_tags']
        if len(tags) != 1 or tags[0] in result:
            raise ValueError('Ambiguous whole-floor decomposition binding')
        result[tags[0]] = dict(feature_id=region['feature_id'],seed_face_tags=list(tags),
            width_mm=min(widths),depth_mm=region['depth_mm'],
            decomposition_kind=region['kind'],region_key=region['stable_key'],
            constituent_keys=[c['stable_key'] for c in children],
            source_sha256=copy.deepcopy(details['scope']['source_sha256']),
            analysis_sha256=details['scope']['analysis_sha256'],
            policy='conservative whole-trimmed-floor cutter width bound',
            creates_virtual_operations=False,coverage_verified=False)
    return result


def bound(maximum, limits, feature=None):
    proofs = ([limits[t] for t in feature.get('seed_face_tags',[]) if t in limits]
              if feature is not None else list(limits.values()))
    return min([maximum] + [p['width_mm'] for p in proofs]), copy.deepcopy(proofs)
