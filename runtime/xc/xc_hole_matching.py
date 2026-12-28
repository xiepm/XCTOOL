"""Offline matching for single cylinders, conical blinds and two-stage bores.

Recovered legacy matcher: 11CF70 (11EAE0 corroborates another feature layout).
No NX imports, source defaults, implicit system CSV fallback or name inference.

match_hole(feature, *, source_profile, selection_policy='strict')
  source_profile = {path: str, sha256: str, units: 'mm'}; read afresh each call.
  feature = {id: str, family: 11|12|13|15, units: 'mm', source: {
      analysis_sha256: str, part_tag: int, body_tag: int}, segments: [{
      face_tag: int, diameter_mm: float, cylinder_depth_mm: float,
      end_extension_present: bool, end_extension_mm: float,
      color: int|None, attributes: dict|None, attributes_complete: bool}]}

The caller owns current geometry recognition and the family assignment. The
analysis helper supports single through/flat-bottom blind and descending two-stage
through snapshots. Family13 depth filters and conditional selectors stay unknown.
Source/feature identities are retained; an offline function cannot attest that
the supplied snapshot is still current in NX. The source_order policy reproduces
the observed first matching conditional block, then first generic fallback.
The backward-compatible strict policy rejects same-tier overlaps.
"""
import copy
import hashlib
import json
import math
from pathlib import Path
import re

from xc_hole_strategy import load_hole_table, HoleStrategyError

SCHEMA = 'xc.hole_matching.phase23.v1'
TOLERANCE_MM = .001
DEPTH_ENABLE_MM = .01
EVIDENCE = dict(matcher_rva='0x11CF70', corroborating_rva='0x11EAE0',
    reader_rva='0x1228C0', append_rva='0x167480', copy_rva='0x11EA20',
    color_rva='0x187580', attribute_rva='0x183FD0',
    directory='research/phase23_strategy', kind='captured bytes; private static recovery',
    priority_rea_evidence_id='ev_792c5dfc2b5e081549876fc293e49314cf7c8507cd12d76ca245476b49df6266',
    priority_rea_path='research/phase23_strategy/source_priority_rea.json')


class HoleMatchingError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(code + ': ' + detail)


def _fail(code, detail):
    raise HoleMatchingError(code, detail)


def _number(value, name, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail('INVALID_NUMBER', name)
    try:
        value = float(value)
    except (ValueError, OverflowError):
        _fail('NONFINITE', name)
    if not math.isfinite(value):
        _fail('NONFINITE', name)
    if positive and value <= 0:
        _fail('INVALID_DIMENSION', name)
    return value


def _tag(value, name):
    if type(value) is not int or value <= 0:
        _fail('INVALID_IDENTITY', name)
    return value


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        _fail('INVALID_IDENTITY', 'lowercase SHA256 required')
    return value


def _json_bytes(value):
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True,
                          allow_nan=False, separators=(',', ':')).encode('ascii')
    except (TypeError, ValueError, OverflowError):
        _fail('INVALID_SNAPSHOT', 'finite strict JSON required')


def _text(value, name):
    if not isinstance(value, str) or '\0' in value:
        _fail('INVALID_TEXT', name)
    try:
        value.encode('gb18030')
    except UnicodeError:
        _fail('INVALID_TEXT', name)
    return value


def _feature(feature):
    if not isinstance(feature, dict) or not isinstance(feature.get('id'), str) or not feature['id']:
        _fail('INVALID_FEATURE', 'explicit feature id required')
    if feature.get('units') != 'mm':
        _fail('UNSUPPORTED_UNITS', 'feature units must be mm')
    if type(feature.get('family')) is not int or feature['family'] not in (11, 12, 13, 15):
        _fail('UNSUPPORTED_FAMILY', 'raw family11/12/15 or bounded two-stage family13')
    source = feature.get('source')
    if not isinstance(source, dict):
        _fail('INVALID_IDENTITY', 'recognition source required')
    _sha(source.get('analysis_sha256'))
    _tag(source.get('part_tag'), 'part_tag')
    _tag(source.get('body_tag'), 'body_tag')
    segments = feature.get('segments')
    if feature['family']==13:
        if not isinstance(segments,list) or len(segments)!=2:
            _fail('UNSUPPORTED_SEGMENT_COUNT','family13 requires two ordered segments')
        normalized=[]
        for s in segments:
            one=copy.deepcopy(feature);one.update(family=11,segments=[s])
            normalized.append(_feature(one))
        if normalized[0][0]<=normalized[1][0] or len({s[2]['face_tag'] for s in normalized})!=2:
            _fail('UNSUPPORTED_GEOMETRY','descending distinct counterbore diameters/faces required')
        return [v[0] for v in normalized],[v[1] for v in normalized],[v[2] for v in normalized]
    if not isinstance(segments, list) or len(segments) != 1:
        _fail('UNSUPPORTED_SEGMENT_COUNT', 'single-segment contract only')
    s = segments[0]
    if not isinstance(s, dict):
        _fail('INVALID_FEATURE', 'segment must be a mapping')
    _tag(s.get('face_tag'), 'face_tag')
    d = _number(s.get('diameter_mm'), 'diameter', positive=True)
    length = _number(s.get('cylinder_depth_mm'), 'cylinder depth', positive=True)
    extra = _number(s.get('end_extension_mm'), 'end extension')
    enabled = s.get('end_extension_present')
    if type(enabled) is not bool or extra < 0 or (not enabled and extra != 0):
        _fail('INVALID_DEPTH_CONTEXT', 'explicit end flag and nonnegative extension required')
    if feature['family'] == 11 and enabled:
        _fail('INVALID_DEPTH_CONTEXT', 'single through cannot supply blind end extension')
    if feature['family'] == 12 and enabled:
        _fail('INVALID_DEPTH_CONTEXT', 'source312 conical bottom uses cylinder depth without D0 extension')
    depth = _number(length + (extra if enabled else 0), 'composite depth', positive=True)
    color = s.get('color')
    if color is not None and (type(color) is not int or color < 0):
        _fail('INVALID_COLOR', 'observed nonnegative index or None required')
    attrs = s.get('attributes')
    if attrs is not None and not isinstance(attrs, dict):
        _fail('UNSUPPORTED_ATTRIBUTES', 'unique-title typed scalar map required; arrays/duplicates unsupported')
    if type(s.get('attributes_complete')) is not bool:
        _fail('INVALID_ATTRIBUTES_CONTEXT', 'explicit completeness flag required')
    if attrs is None and s['attributes_complete']:
        _fail('INVALID_ATTRIBUTES_CONTEXT', 'unknown attributes cannot be complete')
    for title, value in (attrs or {}).items():
        _text(title, 'attribute title')
        if isinstance(value, str):
            _text(value, 'attribute value')
        elif value is not None and not isinstance(value, bool):
            _number(value, 'typed attribute value')
    _json_bytes(feature)
    return d, depth, s


def _outside(value, lo, hi):
    # Preserve original subtraction comparisons, including exact boundary FP.
    return ((value < lo and abs(value - lo) > TOLERANCE_MM) or
            (value > hi and abs(value - hi) > TOLERANCE_MM))


def _candidate(block, feature, d, depth, observed):
    out = dict(block_id=block['id'], name=block['name'], source=copy.deepcopy(block['source']),
               row_lines=list(block['row_lines']), tier=None, status='rejected', diagnostics=[])
    if block['family'] != feature['family']:
        out['diagnostics'].append('FAMILY_MISMATCH')
        return out
    if not block['segments']:
        # There is no declared predicate to evaluate. Keep its rows visible
        # for review without turning it into a wildcard for this entire family.
        out['diagnostics'].append('MISSING_SOURCE_SEGMENTS')
        return out
    if feature['family']==13:
        if len(block['segments'])!=2:
            out['diagnostics'].append('SEGMENT_COUNT_MISMATCH');return out
        checks=[]
        for i,s in enumerate(block['segments']):
            one=dict(block,segments=[s],family=11)
            checks.append(_candidate(one,dict(feature,family=11),d[i],depth[i],observed[i]))
        out['segment_checks']=checks
        out['tier']='conditional' if any(c['tier']=='conditional' for c in checks) else 'generic'
        out['diagnostics']=[str(i+1)+':'+v for i,c in enumerate(checks) for v in c['diagnostics']]
        out['status']='rejected' if any(c['status']=='rejected' for c in checks) else 'unknown' if any(c['status']=='unknown' for c in checks) else 'matched'
        # Geometry-to-legacy +48/+D0 depth and multisegment selector ownership
        # still need native boundary evidence. Do not silently accept those CSVs.
        if out['status']!='rejected' and any(c.get('depth_filter_enabled') or c['tier']=='conditional' for c in checks):
            out['status']='unknown';out['diagnostics'].append('MULTI_DEPTH_OR_SELECTOR_UNQUALIFIED')
        return out
    if len(block['segments']) != 1:
        out['diagnostics'].append('SEGMENT_COUNT_MISMATCH')
        return out
    s = block['segments'][0]
    out['segment_line'] = s['line']
    lo, hi = s['diameter_range']
    # Reader 1228C0 drops invalid D segments. They must not become wildcards.
    if hi <= .01 or not (lo < hi or abs(hi - lo) < .0001):
        out['diagnostics'].append('SOURCE_SEGMENT_NOT_ACCEPTED_BY_READER')
        return out
    if _outside(d, lo, hi):
        out['diagnostics'].append('DIAMETER_OUT_OF_RANGE')
        return out
    low, high = s['depth_range']
    out['depth_filter_enabled'] = high > DEPTH_ENABLE_MM and low <= high
    pending_depth = out['depth_filter_enabled'] and 'conical_entry' in feature.get('source',{})
    if out['depth_filter_enabled'] and not pending_depth and _outside(depth, low, high):
        out['diagnostics'].append('DEPTH_OUT_OF_RANGE')
        return out
    color_enabled = 0 < s['color'] < 217
    title, value = s['attribute_title'], s['attribute_value']
    _text(title, 'source attribute title')
    _text(value, 'source attribute value')
    attr_enabled = bool(title) and bool(value)
    out.update(tier='conditional' if color_enabled or title or value else 'generic',
               predicates=dict(color_enabled=color_enabled, attribute_enabled=attr_enabled,
                               color=s['color'], attribute_title=title, attribute_value=value))
    failures, unknowns = [], []
    if bool(title) != bool(value):
        unknowns.append('INCOMPLETE_SOURCE_ATTRIBUTE_SELECTOR')
    if color_enabled:
        if observed.get('color') is None:
            unknowns.append('COLOR_NOT_OBSERVED')
        elif observed['color'] != s['color']:
            failures.append('COLOR_MISMATCH')
    if attr_enabled:
        attrs = observed.get('attributes')
        if attrs is None:
            unknowns.append('ATTRIBUTES_NOT_OBSERVED')
        elif title not in attrs:
            (failures if observed['attributes_complete'] else unknowns).append(
                'STRING_ATTRIBUTE_MISSING' if observed['attributes_complete'] else 'ATTRIBUTE_ENUMERATION_INCOMPLETE')
        elif not isinstance(attrs[title], str):
            # Only UF_ATTR_string (5) is consumed, never stringify numbers.
            (failures if observed['attributes_complete'] else unknowns).append(
                'STRING_ATTRIBUTE_MISSING' if observed['attributes_complete'] else 'ATTRIBUTE_ENUMERATION_INCOMPLETE')
        elif attrs[title] != value:
            failures.append('ATTRIBUTE_VALUE_MISMATCH')
        elif not observed['attributes_complete']:
            unknowns.append('ATTRIBUTE_ENUMERATION_INCOMPLETE')
    if pending_depth:
        # A conical entry needs a separate depth proof. Do not discard
        # conflicting or unread selectors just because depth is unresolved.
        if not feature['source']['conical_entry']:
            unknowns.append('MISSING_CONICAL_ENTRY_EVIDENCE')
        if not (failures or unknowns):
            # Existing dedicated adapters consume this unresolved geometry
            # tier and separately recheck selectors against the cylinder.
            out['tier']='generic'
        unknowns.append('CONICAL_ENTRY_DEPTH_FILTER_UNQUALIFIED')
    out['diagnostics'] = failures + unknowns
    out['status'] = 'rejected' if failures else ('unknown' if unknowns else 'matched')
    return out


def match_hole(feature, *, source_profile, selection_policy='strict'):
    """Fresh explicit v3 source -> chosen block and original ordered rows.

    source_order preserves original priority. Unknown predicates block only when
    they could precede the chosen conditional block, or defeat generic fallback.
    Rejected/unknown results never expose executable rows. No system fallback.
    """
    result = dict(schema=SCHEMA, ok=False, status='invalid', rows=[], selected_block=None,
                  candidates=[], errors=[], evidence=copy.deepcopy(EVIDENCE),
                  native_verified=False, original_semantics_complete=False,
                  freshness_verified=False, original_winner_id=None,
                  policy=dict(selection_policy=selection_policy,
                              same_tier_ambiguity='first_in_source_order' if selection_policy=='source_order' else 'reject',
                              source_profile='explicit file plus hash',
                              system_csv_fallback=False, supported_raw_families=[11, 12, 13, 15],
                              supported_segment_count=[1,2]))
    try:
        if selection_policy not in ('strict','source_order'):
            _fail('INVALID_SELECTION_POLICY','strict or source_order required')
        d, depth, observed = _feature(feature)
        if not isinstance(source_profile, dict) or source_profile.get('units') != 'mm':
            _fail('INVALID_SOURCE_PROFILE', 'explicit path/SHA256/mm profile required')
        path = source_profile.get('path')
        if not isinstance(path, str) or not path:
            _fail('INVALID_SOURCE_PROFILE', 'explicit path required')
        expected = _sha(source_profile.get('sha256'))
        table = load_hole_table(path, interpretation_units='mm', expected_sha256=expected)
        result.update(source=table['source'], bound_tool_library=table['bound_tool_library'],
                      feature=copy.deepcopy(feature), feature_sha256=hashlib.sha256(_json_bytes(feature)).hexdigest(),
                      consumed_dimensions=dict(diameter_mm=d, depth_mm=depth,
                          depth_formula='segment+48 + (segment+A0 != 0 ? segment+D0 : 0)'),
                      source_identity_verified=True)
        rows_by_block = {}
        for row in table['rows']:
            rows_by_block.setdefault(row['block_id'], []).append(row)
        for block in table['blocks']:
            c = _candidate(block, feature, d, depth, observed)
            rows=rows_by_block.get(block['id'],[])
            c['row_ids'] = [r['id'] for r in rows]
            if c['status']!='rejected' and (not rows or [r['source']['line'] for r in rows]!=c['row_lines']):
                c['status']='unknown'
                c['diagnostics'].append('MISSING_STRATEGY_ROWS')
            result['candidates'].append(c)
        matches = [c for c in result['candidates'] if c['status'] == 'matched']
        conditional = [c for c in matches if c['tier'] == 'conditional']
        generic = [c for c in matches if c['tier'] == 'generic']
        unknown = [c for c in result['candidates'] if c['status'] == 'unknown']
        winners = conditional or generic
        result['matching_block_ids'] = [c['block_id'] for c in matches]
        result['preferred_block_ids'] = [c['block_id'] for c in winners]
        blocking_unknown=unknown
        if selection_policy=='source_order' and conditional:
            first=result['candidates'].index(conditional[0])
            blocking_unknown=[x for x in result['candidates'][:first] if x['status']=='unknown']
        result['blocking_unknown_block_ids']=[x['block_id'] for x in blocking_unknown]
        if blocking_unknown:
            result.update(status='unknown', errors=['UNRESOLVED_CONDITIONAL_CANDIDATES'])
        elif not winners:
            result.update(status='no_match', errors=['NO_MATCH_IN_EXPLICIT_PROFILE'])
        else:
            result['original_winner_id'] = winners[0]['block_id']
            if len(winners) != 1 and selection_policy=='strict':
                result.update(status='ambiguous', errors=['MULTIPLE_MATCHES_IN_PREFERRED_TIER'])
            else:
                selected = next(b for b in table['blocks'] if b['id'] == winners[0]['block_id'])
                result.update(ok=True, status='matched', selected_block=copy.deepcopy(selected),
                              rows=copy.deepcopy(rows_by_block[selected['id']]))
    except (HoleMatchingError, HoleStrategyError, OSError) as exc:
        code = getattr(exc, 'code', 'SOURCE_ERROR')
        result.update(status='unsupported' if code.startswith('UNSUPPORTED_') else 'invalid',
                      errors=[dict(code=code, detail=str(exc))], rows=[])
    return result


def _step_cone(analysis,h,f,c,top,edges):
    """NX STEP may split the junction into two semicircles and retain both seams.
    Use measured seam endpoints and UF arcs. Loose UF bounds are never dimensions.
    """
    if not top or top['uf_type']!=22 or len(f['edge_tags'])!=4 or len(c['edge_tags'])!=3:return h
    ft,ct=set(f['edge_tags']),set(c['edge_tags'])
    junction=ft&ct
    entry=ft&set(top['edge_tags'])
    if len(junction)!=2 or len(entry)!=1 or entry&junction:return h
    tags=ft|ct
    if any(tag not in edges or edges[tag].get('body_tag')!=analysis['body_tag'] for tag in tags):return h
    def near(x,y):return abs(x-y)<1.e-6
    def same(p,q):return len(p)==len(q)==3 and math.dist(p,q)<1.e-6
    x,y,z=h['center'];s=h['segments'][0];b=s['bottom_z'];r=s['diameter']/2
    if not (r>0 and z>b and near(analysis['bounds'][5],z) and near(top['point'][2],z)
            and same(top.get('normal',[]),[0,0,1]) and same(f['point'][:2]+[z],[x,y,z])):return h
    def vertices(e):
        vs=e.get('vertices',[])
        if len(vs)!=2 or not all(len(p)==3 and all(math.isfinite(v) for v in p) for p in vs):return []
        return sorted(vs,key=lambda p:p[2])
    for t in (f,c):
        if t['sense']!=-1 or not near(t['uv_bounds'][1]-t['uv_bounds'][0],2*math.pi):return h
        if not (near(t['point'][0],x) and near(t['point'][1],y) and near(t['direction'][0],0)
                and near(t['direction'][1],0) and near(abs(t['direction'][2]),1)):return h
    (es,)=entry
    points=[]
    for tag in sorted(junction)+[es]:
        e=edges[tag];arc=e.get('arc_geometry',{});vs=vertices(e)
        cap=top if tag==es else c
        level=z if tag==es else b
        if (not vs or not e.get('circular') or set(e['face_tags'])!={f['tag'],cap['tag']} or
            not arc or not same(arc['center'],[x,y,level]) or not near(arc['radius'],r)
            or not near(abs(arc['axis'][2]),1.) or not near(arc['sweep_radians'],math.pi*(2 if tag==es else 1))
            or not all(near(p[2],level) and near(math.hypot(p[0]-x,p[1]-y),r) for p in vs)):return h
        if tag==es:
            if not same(*vs):return h
            start=vs[0]
        else:
            if not near(math.dist(*vs),2*r):return h
            if points and not (same(points[0],vs[1]) and same(points[1],vs[0])):return h
            points=vs
    seams=[]
    for t,ids in [(c,ct-junction),(f,ft-junction-entry)]:
        if len(ids)!=1:return h
        e=edges[next(iter(ids))];vs=vertices(e)
        if not vs or not e.get('linear') or e['face_tags']!=[t['tag']]:return h
        seams.append(vs)
    (tip,q),(p,u)=seams
    apex=tip[2];angle=c['radius2']
    if not (same(u,start) and same(p,start[:2]+[b]) and same(tip,[x,y,apex])
            and any(same(q,a) and same(p,d) for a,d in (points,points[::-1]))
            and analysis['bounds'][2]<apex<c['point'][2]<b and 0<angle<math.pi/2
            and near((b-apex)*math.tan(angle),r) and near((c['point'][2]-apex)*math.tan(angle),c['radius'])
            and len(c.get('normal',[]))==3 and near(c['normal'][2],math.sin(angle))):return h
    # NX pads the bounding box of a STEP cone. Check containment, never use the padding as stock.
    bounds=[x-r,y-r,apex,x+r,y+r,b]
    if not all(-1.e-6<=(t-d)*(1 if i>=3 else -1)<=.005 for i,(t,d) in enumerate(zip(c['bounds'],bounds))):return h
    out=copy.deepcopy(h)
    out.update(kind='blind',termination='blind',through=False,bottom_face_tags=[c['tag']],
        conical_bottom=dict(face_tag=c['tag'],junction_edge_tag=min(junction),entry_edge_tag=es,
            apex=[x,y,apex],junction_z=b,depth=b-apex,included_angle_degrees=math.degrees(2*angle),
            source='NX STEP full circle; paired semicircles %s and both axial seams; cylinder depth only'%sorted(junction)))
    return out

def _conical_bottom(analysis, h):
    """Source312 family12: full axial cylinder closed by one complete cone.

    Retain the circular junction as the cylinder bottom. The cone's apex is
    independent evidence; it is not added to the CSV matching depth. The
    legacy drilling consumer derives its tip travel from the selected tool.
    """
    if (h.get('kind')!='unknown' or h.get('termination')!='unknown' or
            h.get('through') is not False or len(h.get('segments',[]))!=1 or
            len(h.get('entry_face_tags',[]))!=1 or h.get('exit_face_tags')!=[] or
            h.get('bottom_face_tags')!=[]):return h
    faces={f['tag']:f for f in analysis['faces']}
    edges={e['tag']:e for e in analysis.get('edges',[])}
    s=h['segments'][0];f=faces.get(s['face_tag']);cx,cy,zt=h['center']
    if not f or f['uf_type']!=16:return h
    cones=[c for c in faces.values() if c['uf_type']==17 and set(c['edge_tags'])&set(f['edge_tags'])]
    if len(cones)!=1:return h
    c=cones[0];top=faces.get(h['entry_face_tags'][0]);zb=s['bottom_z'];r=s['diameter']/2
    def near(a,b):return abs(a-b)<1.e-6
    for value in c['point']+c['direction']+c['bounds']+c['uv_bounds']+c.get('normal',[])+[c['radius'],c['radius2'],cx,cy,zt,zb,r]:
        _number(value,'conical bottom')
    if len(c['edge_tags'])==3:return _step_cone(analysis,h,f,c,top,edges)
    angle=c['radius2'];apex=c['bounds'][2]
    # Optimize Face can remove both seams but keep the padded STEP box.
    # Accept an analytic apex only with the complete UF circle at the cylinder bottom.
    if 0<angle<math.pi/2 and len(c['edge_tags'])==1:
        arc=edges.get(c['edge_tags'][0],{}).get('arc_geometry') or {}
        tip=zb-r/math.tan(angle)
        if (not near(apex,tip) and 0.<tip-apex<=.005 and arc
                and len(arc.get('center',[]))==3 and math.dist(arc['center'],[cx,cy,zb])<1.e-6
                and near(arc.get('radius',-1),r) and near(arc.get('sweep_radians',0),2*math.pi)
                and len(arc.get('axis',[]))==3 and near(abs(arc['axis'][2]),1.)
                and near(c['point'][2]-c['radius']/math.tan(angle),tip)):
            apex=tip
    if not (r>0 and c['sense']==-1 and 0<angle<math.pi/2 and
            near(c['point'][0],cx) and near(c['point'][1],cy) and
            near(c['direction'][0],0.) and near(c['direction'][1],0.) and near(abs(c['direction'][2]),1.) and
            near(c['uv_bounds'][1]-c['uv_bounds'][0],2*math.pi) and len(c['edge_tags'])==1 and
            analysis['bounds'][2]<apex<zb<zt and near(zt,analysis['bounds'][5]) and near(c['bounds'][5],zb) and
            near((zb-apex)*math.tan(angle),r) and apex<c['point'][2]<zb and
            near(c['radius'],(c['point'][2]-apex)*math.tan(angle)) and
            len(c.get('normal',[]))==3 and near(c['normal'][2],math.sin(angle)) and
            all(near(c['bounds'][j],v) for j,v in [(0,cx-r),(1,cy-r),(3,cx+r),(4,cy+r)])):
        return h
    if not (top and top['uf_type']==22 and len(top.get('normal',[]))==3 and near(top['normal'][2],1.) and
            near(top['point'][2],zt) and len(f['edge_tags'])==2):return h
    circles=[]
    for tag in f['edge_tags']:
        e=edges.get(tag)
        if not e or not e.get('circular') or e.get('body_tag')!=analysis['body_tag'] or len(e.get('face_tags',[]))!=2 or f['tag'] not in e['face_tags']:return h
        vs=e.get('vertices',[])
        if len(vs)!=2 or any(len(v)!=3 for v in vs):return h
        for v in vs:
            for value in v:_number(value,'conical bottom circular endpoint')
        if math.dist(vs[0],vs[1])>1.e-6 or not near(math.hypot(vs[0][0]-cx,vs[0][1]-cy),r):return h
        circles.append(dict(tag=tag,z=vs[0][2],faces=e['face_tags']))
    lower,upper=sorted(circles,key=lambda e:e['z'])
    if not (near(lower['z'],zb) and near(upper['z'],zt) and
            set(lower['faces'])=={f['tag'],c['tag']} and c['edge_tags']==[lower['tag']] and
            set(upper['faces'])=={f['tag'],top['tag']} and upper['tag'] in top['edge_tags']):return h
    out=copy.deepcopy(h)
    out.update(kind='blind',termination='blind',through=False,bottom_face_tags=[c['tag']],
        conical_bottom=dict(face_tag=c['tag'],junction_edge_tag=lower['tag'],entry_edge_tag=upper['tag'],
            apex=[cx,cy,apex],junction_z=zb,depth=zb-apex,included_angle_degrees=math.degrees(2*angle),
            source='original312 family12; segment48 cylinder depth and A4/D0 zero; saved native geometry'))
    return out


def _entry_interfaces(a,h,wall,cone,top,upper,lower):
    """Bind all three complete UF circles to this bore's solid and planes."""
    from xc_nx_bore_groups import ring
    tol=1.e-6
    # A transverse cut can leave all three rims intact. Only the neck and
    # exit may bound this wall. Shared support planes can have other holes.
    if h.get('crossing_face_tags') or len(wall['edge_tags'])!=2:return False
    seg,=h['segments']
    x,y,z=h['center']
    bottom,=[face for face in a['faces'] if face['tag']==h['exit_face_tags'][0]]
    if bottom['uf_type']!=22 or math.dist(bottom['normal'],(0.,0.,-1.))>=tol:return False
    if math.dist(top['normal'],(0.,0.,1.))>=tol:return False
    for side in (wall,cone):
        if math.dist(side['point'][:2],(x,y))>=tol or min(
                math.dist(side['direction'],(0.,0.,sign)) for sign in (-1.,1.))>=tol:return False
    r=seg['diameter']/2
    high=top['point'][2]
    low=bottom['point'][2]
    if not (high>z>low and r>0 and abs(wall['radius']-r)<tol and
            abs(z-low-seg['depth'])<tol and abs(low-seg['bottom_z'])<tol):return False
    large=r+(high-z)*math.tan(cone['radius2'])
    if abs(cone['radius']-r-(cone['point'][2]-z)*math.tan(cone['radius2']))>=tol:return False
    used=set()
    for left,right,height,radius,expected in (
            (top,cone,high,large,upper['edge_tag']),
            (cone,wall,z,r,lower['edge_tag']),
            (wall,bottom,low,r,None)):
        eid,=set(left['edge_tags']).intersection(right['edge_tags'])
        if type(eid) is not int or eid in used or (expected is not None and eid!=expected):return False
        used.add(eid)
        edge,=[e for e in a['edges'] if e['tag']==eid]
        owners=sorted([left['tag'],right['tag']])
        if (edge['body_tag']!=a['body_tag'] or sorted(edge['face_tags'])!=owners or
                sorted(f['tag'] for f in a['faces'] for tag in f['edge_tags'] if tag==eid)!=owners):
            return False
        ring(edge,(0.,0.,1.),(x,y,height),radius,tolerance=tol)
    # Check incoming references too. An incomplete face inventory must not
    # hide an extra interface still recorded on a neighbouring edge.
    sides={wall['tag'],cone['tag']}
    return not any(e['tag'] not in used and sides.intersection(e.get('face_tags') or ()) for e in a['edges'])


def normalized_hole(analysis, hole_index):
    """Admit the source220 axial45-degree entry cone above one through bore.

    Keep the cylinder's top/depth for matching and ordinary drilling. The
    separate cone descriptor supplies the large circular edge; the native
    consumer keeps that binding distinct from its selected start plane.
    No snapshot is changed. A separate source312 adapter admits a complete
    conical bottom; other lower cones remain outside the supported topology.
    Complete native edges and reciprocal faces are needed.
    """
    h=analysis['holes'][hole_index-1]
    # The cone belongs in the graph projection, never in the raw inventory.
    # Direct lookups must not reuse a projection from a different snapshot.
    if isinstance(h,dict) and h.get('conical_entry') is not None:
        _fail('UNSUPPORTED_GEOMETRY','conical entry must be qualified from raw topology')
    if not isinstance(h,dict) or h.get('kind')!='unknown':return h
    bottom=_conical_bottom(analysis,h)
    if bottom.get('kind')!='unknown':return bottom
    if (h.get('termination')!='unknown' or h.get('through') is not False or
            len(h.get('segments',[]))!=1 or h.get('entry_face_tags')!=[] or
            h.get('bottom_face_tags')!=[] or len(h.get('exit_face_tags',[]))!=1):return h
    faces={f['tag']:f for f in analysis['faces']};edges={e['tag']:e for e in analysis.get('edges',[])}
    s=h['segments'][0];f=faces.get(s['face_tag']);cx,cy,zt=h['center']
    if not f or f['uf_type']!=16:return h
    candidates=[c for c in faces.values() if c['uf_type']==17 and set(c['edge_tags'])&set(f['edge_tags'])]
    if len(candidates)!=1:return h
    c=candidates[0]
    def near(a,b):return abs(a-b)<1.e-6
    vals=c['point']+c['direction']+c['bounds']+c['uv_bounds']+[c['radius'],c['radius2'],cx,cy,zt,s['diameter']]
    for value in vals:_number(value,'conical entry')
    if not (c['sense']==-1 and near(c['point'][0],cx) and near(c['point'][1],cy) and
            near(abs(c['direction'][2]),1.) and near(c['direction'][0],0.) and near(c['direction'][1],0.) and
            near(c['uv_bounds'][1]-c['uv_bounds'][0],2*math.pi) and near(c['radius2'],math.pi/4) and
            near(c['bounds'][2],zt) and near(s['top_z'],zt) and c['bounds'][5]>zt and len(c['edge_tags'])==2):return h
    circles=[]
    for tag in c['edge_tags']:
        e=edges.get(tag)
        if not e or not e.get('circular') or e.get('body_tag')!=analysis['body_tag'] or len(e.get('face_tags',[]))!=2 or c['tag'] not in e['face_tags']:return h
        vs=e.get('vertices',[])
        if len(vs)!=2 or any(len(v)!=3 for v in vs):return h
        for v in vs:
            for value in v:_number(value,'conical circular endpoint')
        if math.dist(vs[0],vs[1])>1.e-6:return h
        diameter=2*math.hypot(vs[0][0]-cx,vs[0][1]-cy)
        circles.append(dict(edge_tag=tag,face_tags=e['face_tags'],z=vs[0][2],diameter=diameter))
    lower,upper=sorted(circles,key=lambda e:e['z'])
    if not (near(lower['z'],zt) and near(lower['diameter'],s['diameter']) and f['tag'] in lower['face_tags'] and
            near(upper['z'],c['bounds'][5]) and upper['diameter']>lower['diameter'] and
            near((upper['diameter']-lower['diameter'])/2,upper['z']-lower['z'])):return h
    top=faces.get(next(t for t in upper['face_tags'] if t!=c['tag']))
    if not top or top['uf_type']!=22 or upper['edge_tag'] not in top['edge_tags'] or not near(top['normal'][2],1.) or not near(top['point'][2],upper['z']):return h
    if not all(near(c['bounds'][j],v) for j,v in [(0,cx-upper['diameter']/2),(1,cy-upper['diameter']/2),(3,cx+upper['diameter']/2),(4,cy+upper['diameter']/2)]):return h
    if not near(c['radius'],lower['diameter']/2+c['point'][2]-lower['z']):return h
    try:
        if not _entry_interfaces(analysis,h,f,c,top,upper,lower):return h
    except (KeyError,IndexError,TypeError,ValueError,OverflowError):
        return h
    out=copy.deepcopy(h)
    out.update(kind='through',termination='through',through=True,entry_face_tags=[c['tag']],
        conical_entry=dict(face_tag=c['tag'],large_edge_tag=upper['edge_tag'],small_edge_tag=lower['edge_tag'],
            large_diameter=upper['diameter'],small_diameter=lower['diameter'],depth=upper['z']-lower['z'],
            large_center=[cx,cy,upper['z']],small_center=[cx,cy,lower['z']],top_face_tag=top['tag'],
            source='11B750/118B50/1177A0; source220 actual family11 and A0/A4/C0/C8/D0/108',depth_filter_qualified=False))
    return out


def source_omitted_expansions(analysis):
    """Account for source302's lower expansion without programming that face.

    The original tree lists the upper through cylinder only. A lower unknown
    cylinder may be omitted only when it has no +Z entry, shares a complete
    downward annular shoulder with a unique narrower through cylinder, and
    exits at the body's bottom. Keep the raw recognition and face identities.
    This is source parity evidence, not a claim of complete material removal.
    """
    holes=analysis['holes']
    if not any(h.get('kind')=='unknown' for h in holes):return []
    faces={f['tag']:f for f in analysis['faces']}
    edges={e['tag']:e for e in analysis['edges']};proof=[]
    for index,h in enumerate(holes,1):
        if h.get('kind')!='unknown':continue
        # The earlier source220 conical-entry adapter resolves its cylinder;
        # it is a programmed feature, never an omitted lower expansion.
        if normalized_hole(analysis,index).get('kind')!='unknown':continue
        def require(ok,detail):
            if not ok:_fail('SOURCE_OMISSION_UNQUALIFIED',detail)
        require(h.get('termination')=='unknown' and h.get('through') is False and
                h.get('entry_face_tags')==[] and h.get('bottom_face_tags')==[] and
                len(h.get('segments',[]))==1 and len(h.get('exit_face_tags',[]))==1,
                'lower expansion topology')
        lower=h['segments'][0];lf=faces.get(lower['face_tag'])
        require(lf is not None and h.get('face_tags')==[lf['tag']], 'lower face identity')
        candidates=[]
        for upper_index,u in enumerate(holes,1):
            if u.get('kind')!='through' or len(u.get('segments',[]))!=1:continue
            s=u['segments'][0];uf=faces.get(s['face_tag'])
            if uf is None or s['diameter']>=lower['diameter']:continue
            if any(abs(s['bottom_z']-lower['top_z'])>1e-7 or
                   abs(u['center'][k]-h['center'][k])>1e-7 for k in (0,1)):continue
            shoulders=[f for f in faces.values() if f.get('uf_type')==22 and
                len(f.get('edge_tags',[]))==2 and
                all(abs(f['normal'][k]-[0.,0.,-1.][k])<1e-7 for k in range(3)) and
                all(abs(f['bounds'][k]-lower['top_z'])<1e-7 for k in (2,5)) and
                all(len(set(f['edge_tags'])&set(c['edge_tags']))==1 for c in (uf,lf))]
            if len(shoulders)==1:candidates.append((upper_index,u,uf,shoulders[0]))
        require(len(candidates)==1,'unique connected upper cylinder and downward annulus')
        upper_index,u,uf,shoulder=candidates[0]
        require(u['exit_face_tags']==[shoulder['tag']] and len(u['entry_face_tags'])==1 and
                abs(u['entry_z']-analysis['bounds'][5])<1e-7 and
                abs(h['bottom_z']-analysis['bounds'][2])<1e-7,'exterior endpoints')
        for hole,face in ((u,uf),(h,lf)):
            require(len(face['edge_tags'])==2 and all(abs(face['point'][k]-hole['center'][k])<1e-7 for k in (0,1)),
                    'complete coaxial cylinder')
            for tag in face['edge_tags']:
                e=edges.get(tag)
                require(e is not None and e.get('circular') is True and e.get('body_tag')==analysis['body_tag'] and
                        face['tag'] in e.get('face_tags',[]),'native circular adjacency')
        for tag in shoulder['edge_tags']:
            e=edges[tag]
            require(len(e['face_tags'])==2 and shoulder['tag'] in e['face_tags'] and
                    len(set(e['face_tags'])&{uf['tag'],lf['tag']})==1,'annular edge ownership')
        feature_from_analysis(analysis,upper_index)
        projected=copy.deepcopy(analysis)
        projected['holes'][index-1].update(kind='through',termination='through',through=True,
                                          entry_face_tags=[shoulder['tag']])
        feature_from_analysis(projected,index)
        proof.append(dict(hole_index=index,upper_hole_index=upper_index,face_tag=lf['tag'],
            upper_face_tag=uf['tag'],shoulder_face_tag=shoulder['tag'],
            reason='source302 lists only the upper through cylinder; lower expansion has no +Z entry',
            programmed=False,complete_material_removal=False))
    if len({p['upper_hole_index'] for p in proof})!=len(proof):
        _fail('SOURCE_OMISSION_UNQUALIFIED','multiple expansions on one upper cylinder')
    return proof


def replay_feature_from_analysis(analysis, original):
    """Reproduce an existing native hole snapshot after JSON round-trip.

    complex_cam._classify indexes the very same face dictionaries in planes
    and cylinders. The existing identity routine copies that object graph
    before normalizing signed zeros in face UV bounds. JSON separates the
    indices, so rebuild only the exact native projections. Never edit the
    receipt, substitute a hash, or normalize other geometry here.
    """
    saved = original['feature']
    if hashlib.sha256(_json_bytes(saved)).hexdigest() != original['feature_sha256']:
        _fail('INVALID_IDENTITY', 'recorded hole feature digest differs')
    view = analysis
    order = analysis.get('source_body_face_order') or {}
    if order.get('api') == 'UF_MODL_ask_body_faces':
        faces = analysis['faces']
        tags = [_tag(f['tag'], 'native face') for f in faces]
        if (order.get('body_tag') != analysis['body_tag'] or order.get('part_tag') != analysis['part_tag']
                or len(set(tags)) != len(tags) or sorted(order['face_tags']) != sorted(tags)):
            _fail('INVALID_IDENTITY', 'native face order or body membership differs')
        view = dict(analysis)
        for key, kind in (('planes', 22), ('cylinders', 16)):
            index = [f for f in faces if f['uf_type'] == kind]
            recorded = analysis.get(key)
            if (not isinstance(recorded, list) or len(recorded) != len(index)
                    or any(_json_bytes(a) != _json_bytes(b) for a, b in zip(recorded, index))):
                _fail('INVALID_IDENTITY', 'native face index differs: ' + key)
            view[key] = index
    fresh = feature_from_analysis(view, saved['source']['hole_index'])
    if _json_bytes(fresh) != _json_bytes(saved):
        _fail('INVALID_IDENTITY', 'hole feature or analysis digest differs')
    return fresh


def feature_from_analysis(analysis, hole_index):
    """Normalize an existing current analysis; no native access/freshness claim.

    Indices are one-based. Only single vertical, complete cylindrical through or
    flat-bottom blind holes are handled here. Conical end extension must be
    supplied explicitly to match_hole by a recognizer with that evidence.
    """
    if not isinstance(analysis, dict) or analysis.get('units') != 'mm':
        _fail('INVALID_SNAPSHOT', 'metric analysis required')
    # Share the existing geometry identity contract with frame and hole plans.
    # Preserve raw observations: only volume measurement bins and UV signed zero
    # are normalized. Otherwise a few volume-measurement ulps change every
    # nested match seal even when the outer analysis seal remains unchanged.
    from xc_frame_source_program import analysis_digest
    try:
        digest = analysis_digest(analysis)
    except (TypeError, ValueError) as exc:
        _fail('INVALID_SNAPSHOT', str(exc))
    holes = analysis.get('holes')
    if not isinstance(holes, list) or type(hole_index) is not int or not 1 <= hole_index <= len(holes):
        _fail('INVALID_HOLE_INDEX', 'one-based existing hole index required')
    h = normalized_hole(analysis,hole_index)
    conical_bottom = (analysis['holes'][hole_index-1].get('kind')=='unknown' and h.get('conical_bottom'))
    if h.get('conical_bottom') and not conical_bottom:
        _fail('UNSUPPORTED_GEOMETRY','conical bottom must be qualified from raw topology')
    if isinstance(h,dict) and h.get('kind')=='stepped_through':
        return _stepped_from_analysis(analysis,hole_index,digest)
    if not isinstance(h, dict) or h.get('kind') not in ('through', 'blind'):
        _fail('UNSUPPORTED_FAMILY', 'single through / flat blind only')
    if h.get('termination') != h['kind'] or h.get('through') is not (h['kind'] == 'through'):
        _fail('INCONSISTENT_TOPOLOGY', 'kind/termination/through disagree')
    segments = h.get('segments')
    if not isinstance(segments, list) or len(segments) != 1:
        _fail('UNSUPPORTED_SEGMENT_COUNT', 'single cylinder only')
    s = segments[0]
    if not isinstance(s, dict):
        _fail('INVALID_SNAPSHOT', 'segment mapping required')
    tag = _tag(s.get('face_tag'), 'segment face')
    if h.get('face_tags') != [tag]:
        _fail('INCONSISTENT_TOPOLOGY', 'hole face ids differ from segment')
    faces = analysis.get('faces')
    if not isinstance(faces, list) or any(not isinstance(f, dict) for f in faces):
        _fail('INVALID_SNAPSHOT', 'face inventory required')
    for face in faces:
        _tag(face.get('tag'), 'inventory face')
    by_tag = {f.get('tag'): f for f in faces}
    if len(by_tag) != len(faces) or tag not in by_tag:
        _fail('INVALID_IDENTITY', 'missing or duplicate face ids')
    f = by_tag[tag]
    direction, uv = f.get('direction', []), f.get('uv_bounds', [])
    bounds = f.get('bounds')
    if (f.get('uf_type') != 16 or f.get('sense') != -1 or
            not isinstance(direction, list) or len(direction) != 3 or
            not isinstance(uv, list) or len(uv) != 4 or
            not isinstance(bounds, list) or len(bounds) != 6):
        _fail('UNSUPPORTED_GEOMETRY', 'inward complete axial cylinder required')
    for value in direction + uv + bounds:
        _number(value, 'face geometry')
    if (abs(_number(direction[2], 'axis z')) < .9999999 or
            abs(_number(uv[1], 'u max') - _number(uv[0], 'u min') - 2 * math.pi) > 1e-6):
        _fail('UNSUPPORTED_GEOMETRY', 'partial/tilted cylinder')
    d = _number(s.get('diameter'), 'diameter', positive=True)
    depth = _number(s.get('depth'), 'depth', positive=True)
    top, bottom = _number(s.get('top_z'), 'top'), _number(s.get('bottom_z'), 'bottom')
    if any(abs(a - b) > 1e-6 for a, b in (
        (d, 2 * _number(f.get('radius'), 'radius', positive=True)),
        (depth, top - bottom), (depth, _number(h.get('depth'), 'hole depth')),
        (top, _number(h.get('entry_z'), 'entry')), (bottom, _number(h.get('bottom_z'), 'bottom')),
        (top, bounds[5]), (bottom, bounds[2]))):
        _fail('INCONSISTENT_DIMENSIONS', 'segment/face/hole dimensions disagree')
    entry, exits, caps = h.get('entry_face_tags'), h.get('exit_face_tags'), h.get('bottom_face_tags')
    if not isinstance(entry, list) or not entry or not isinstance(exits, list) or not isinstance(caps, list):
        _fail('INCONSISTENT_TOPOLOGY', 'entry/exit/cap evidence required')
    if h['kind'] == 'through':
        if not exits or caps:
            _fail('INCONSISTENT_TOPOLOGY', 'through must have exit and no cap')
    elif exits or not caps:
        _fail('INCONSISTENT_TOPOLOGY', 'blind must have cap and no exit')
    for t in entry + exits + caps:
        _tag(t, 'adjacent face')
        face = by_tag.get(t)
        if face is None:
            _fail('INCONSISTENT_TOPOLOGY', 'adjacent face absent from snapshot')
        for edges in (f.get('edge_tags'), face.get('edge_tags')):
            if not isinstance(edges, list) or not edges:
                _fail('INCONSISTENT_TOPOLOGY', 'nonempty edge ids required')
            for edge in edges:
                _tag(edge, 'edge')
        if not set(f['edge_tags']).intersection(face['edge_tags']):
            _fail('INCONSISTENT_TOPOLOGY', 'entry/exit/cap must share a cylinder edge')
        if t in caps:
            if conical_bottom and t==conical_bottom['face_tag']:
                continue
            if any(other.get('uf_type')==16 and other.get('sense')==1 and
                   set(other.get('edge_tags',[])) & set(face['edge_tags']) for other in by_tag.values()):
                _fail('UNSUPPORTED_GEOMETRY','blind cap contains a boss')
            normal = face.get('direction', [])
            point = face.get('point', [])
            if (face.get('uf_type') != 22 or not isinstance(normal, list) or len(normal) != 3 or
                    not isinstance(point, list) or len(point) != 3 or
                    abs(_number(normal[2], 'cap normal')) < .9999999 or
                    abs(_number(point[2], 'cap z') - bottom) > 1e-6):
                _fail('UNSUPPORTED_GEOMETRY', 'conical/unknown cap needs explicit extension evidence')
    attrs = copy.deepcopy(f.get('attributes'))
    feature = dict(id='H_%03d' % hole_index, family=12 if conical_bottom else 11 if h['kind'] == 'through' else 15, units='mm',
        source=dict(analysis_sha256=digest, part_tag=analysis.get('part_tag'), body_tag=analysis.get('body_tag'),
                    hole_index=hole_index, geometry_adapter='single axial native analysis snapshot',
                    freshness='caller must provide current analysis; offline not attested'),
        segments=[dict(face_tag=tag, diameter_mm=d, cylinder_depth_mm=depth,
            end_extension_present=False, end_extension_mm=0., color=f.get('color'),
            attributes=attrs, attributes_complete=f.get('attributes_complete', False))])
    _feature(feature)
    if h.get('conical_entry'):feature['source']['conical_entry']=copy.deepcopy(h['conical_entry'])
    if conical_bottom:feature['source']['conical_bottom']=copy.deepcopy(conical_bottom)
    return feature


def _stepped_from_analysis(analysis,index,digest):
    """Two complete coaxial cylinders joined by one planar annular shoulder.

    Source88 normal UI establishes family13 and top-down CSV segment order.
    Reuse each single-cylinder topology validator on an explicit projection;
    retain original analysis identity on the resulting combined feature.
    """
    h=analysis['holes'][index-1];ss=h.get('segments')
    if h.get('termination')!='through' or h.get('through') is not True or not isinstance(ss,list) or len(ss)!=2:
        _fail('UNSUPPORTED_SEGMENT_COUNT','two-stage through only')
    if h.get('face_tags')!=[s['face_tag'] for s in ss] or h.get('bottom_face_tags'):
        _fail('INCONSISTENT_TOPOLOGY','ordered two-stage face identity')
    faces={f['tag']:f for f in analysis['faces']}
    a,b=(faces.get(s['face_tag']) for s in ss)
    if a is None or b is None or ss[0]['diameter']<=ss[1]['diameter']:
        _fail('UNSUPPORTED_GEOMETRY','descending counterbore required')
    center=h.get('center',[])
    if len(center)!=3 or any(abs(_number(f['point'][k],'axis center')-_number(center[k],'center'))>1e-7 for f in (a,b) for k in (0,1)):
        _fail('UNSUPPORTED_GEOMETRY','coaxial centers required')
    if any(abs(_number(x,'dimension')-_number(y,'dimension'))>1e-7 for x,y in [(ss[0]['bottom_z'],ss[1]['top_z']),(ss[0]['top_z'],h['entry_z']),(ss[1]['bottom_z'],h['bottom_z']),(h['depth'],h['entry_z']-h['bottom_z']),(center[2],h['entry_z'])]):
        _fail('INCONSISTENT_DIMENSIONS','two-stage axial bounds')
    shoulders=[f for f in faces.values() if f.get('uf_type')==22 and abs(f['point'][2]-ss[0]['bottom_z'])<1e-7 and abs(f['direction'][2])>.9999999 and set(f['edge_tags'])&set(a['edge_tags']) and set(f['edge_tags'])&set(b['edge_tags'])]
    if len(shoulders)!=1 or len(shoulders[0]['edge_tags'])!=2:
        _fail('UNSUPPORTED_GEOMETRY','unique complete annular shoulder required')
    shoulder=shoulders[0]['tag'];normalized=[]
    for i,s in enumerate(ss):
        projected=copy.deepcopy(analysis);one=copy.deepcopy(h)
        one.update(kind='blind' if i==0 else 'through',termination='blind' if i==0 else 'through',through=i==1,
            face_tags=[s['face_tag']],segments=[copy.deepcopy(s)],depth=s['depth'],entry_z=s['top_z'],bottom_z=s['bottom_z'],
            center=[center[0],center[1],s['top_z']],entry_face_tags=h['entry_face_tags'] if i==0 else [shoulder],
            exit_face_tags=[] if i==0 else h['exit_face_tags'],bottom_face_tags=[shoulder] if i==0 else [])
        projected['holes'][index-1]=one
        normalized.append(feature_from_analysis(projected,index)['segments'][0])
    feature=dict(id='H_%03d'%index,family=13,units='mm',source=dict(analysis_sha256=digest,part_tag=analysis['part_tag'],body_tag=analysis['body_tag'],hole_index=index,geometry_adapter='two-stage axial through counterbore with annular shoulder',freshness='caller must provide current analysis; offline not attested'),segments=normalized)
    _feature(feature);return feature
