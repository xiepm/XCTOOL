"""Independent real-cone countersink planning, never source process17 equivalence.

Pure API (no file reads or NX imports):
  recognize(analysis, cylinder_face_tag, *, capture_id, source_hashes, tolerance_mm)
  match_source(feature, source_id, *, source_bytes, source_path)
  plan(analysis, cylinder_face_tag, *, capture_id, source_hashes, source_id,
       source_bytes, source_path, native_profile, radial_clearance_mm=0.01,
       axial_clearance_mm=0.01, tolerance_mm=1e-4)
  clsf_targets(plan, msys)  # explicit absolute-to-MCS conversion, not a cycle
  configure_tool(builder, plan, **fresh_request); readback_tool(...)

Required geometry is the existing complex_cam analysis + xc_native_features
enrichment: UF face type16/17/22, point/direction/radius/radius2/uv_bounds,
reciprocal edge_tags/face_tags/body_tag, explicit UF_EVAL arc_geometry, and
trim-verified normal_samples. UF_MODL_ask_face_data (UGOPEN/uf_modl.h) defines
cone radius at point on its axis and radius2 as half-angle radians. Bounds are
NOT used as cone diameters/heights. Only two full circular boundaries per
cylinder/cone are accepted: seam/partial/split/extra edges remain unsupported.

The upper circle of one full inward cylinder must be the lower/small circle of
a full inward cone; the upper/large cone circle must adjoin a +Z plane. Explicit
closed circular edges, axis centres, cone radius/half angle, height, and actual
surface points/normals are cross-checked. Reversed UV/axis parameterization is
allowed; normals from UF_ask_face_props are already outward (never multiply
by sense again). Caller recaptures the body and hashes immediately before use.

Source row is selected by SHA256:index:offset from fresh bytes, codes (0,2,2),
never by label. Raw +250=a degrees maps to UF1004=a*pi/180. For a straight
symmetric cone its included angle is I=180-2a, NOT generally 2a. The modern
TlIncludedAngBuilder unit is supplied with parent native evidence; not guessed.

native_profile is a parent readback declaration with source_id, capture_id,
part_tag/tool_tag, template_path/template_sha256, readback_ref,
angle_unit ('degrees'/'radians'), angle_unit_evidence,
drive_point='SYS_CL_TIP', tip_plane_offset_mm=0, tip_plane_evidence, and fields:
TlTipDiameterBuilder, TlTipLengthBuilder, TlPilotDiaBuilder, TlPilotLengthBuilder,
TlCor1RadBuilder. Only a straight conical frustum with zero pilot/extra tip length
and zero corner radius is supported. All five defaults must be explicitly read.
This is caller-supplied evidence, not authentication or native qualification.
The PRT default tip diameter is preserved and NEVER inferred from raw +228.

Fixture contract: for bore D6, cone top D8, Ztop10, cone bottom9, bore bottom0,
I90 and EXPLICITLY READ d_tip=2, immersion=3, tip-plane Z=7, cone height=1.
d_tip=0 instead gives immersion4 and Z=6. No default tip diameter is assumed.
General h=(Dtop-d_tip)/(2*tan(I/2)); Ztip=Ztop-h. Require tip to fit the bore,
tip above its lower boundary with clearance, target<=source D, h<=FL<=L, and
actual cone half-angle/diameters/height to match. This is a local geometry
contract, not proof of access, stock removal, holder or whole-part clearance.

Tool builder helpers only set proven/explicit values and read back an existing
owned DrillCtskToolBuilder. They do not Commit/Create/Generate. Operation cycle,
BottomOffset/feature-depth mapping is UNKNOWN and configure_operation blocks.
CLSF targets express tip plane and MCS FEDTO target only; no cycle name, machine
cycle semantics, cutter compensation or raw-source process equivalence is inferred.
"""
import copy
import hashlib
import json
import math
import re

from ms_tool_library_reader import parse_bytes

VERSION = '0.1.0-real-cone-candidate'
PROFILE_FIELDS = ('TlTipDiameterBuilder', 'TlTipLengthBuilder', 'TlPilotDiaBuilder',
                  'TlPilotLengthBuilder', 'TlCor1RadBuilder')


class ChamferError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(code + ': ' + detail)


def _fail(code, detail):
    raise ChamferError(code, detail)


def _json(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=True, allow_nan=False).encode('ascii')
    except (ValueError, TypeError, OverflowError):
        _fail('INVALID_JSON', 'finite strict JSON required')


def _hash(value):
    return hashlib.sha256(_json(value)).hexdigest()


def _num(value, label):
    if type(value) not in (int, float): _fail('INVALID_NUMBER', label)
    try: value = float(value)
    except OverflowError: _fail('NONFINITE', label)
    if not math.isfinite(value): _fail('NONFINITE', label)
    return value


def _vec(value, label, n=3):
    if not isinstance(value, (list, tuple)) or len(value) != n: _fail('INVALID_VECTOR', label)
    return [_num(x, label) for x in value]


def _tag(value):
    if type(value) is not int or value <= 0: _fail('INVALID_OWNER', 'positive native tag required')
    return value


def _text(value, label):
    if not isinstance(value, str) or not value.strip(): _fail('MISSING_PROVENANCE', label)
    return value


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        _fail('INVALID_SHA256', 'lowercase SHA256 required')
    return value


def _close(a, b, tol, label):
    if abs(a-b) > tol: _fail('GEOMETRY_MISMATCH', label)


def _axis(value):
    v = _vec(value, 'axis')
    if math.hypot(v[0], v[1]) > 1.e-10 or abs(abs(v[2])-1.) > 1.e-10:
        _fail('UNSUPPORTED_AXIS', 'absolute Z unit axis required')


def _seal(value):
    return dict(value, sha256=_hash(value))


def _sealed(value):
    if not isinstance(value, dict) or value.get('sha256') != _hash({k:v for k,v in value.items() if k != 'sha256'}):
        _fail('STALE_OR_MODIFIED', 'contract hash differs')


def recognize(analysis, cylinder_face_tag, *, capture_id, source_hashes, tolerance_mm=1.e-4):
    """Prove a complete upper-mouth cone from fresh explicit native topology."""
    _json(analysis); _text(capture_id, 'capture_id')
    tol = _num(tolerance_mm, 'tolerance_mm')
    if not 0 < tol <= .001: _fail('INVALID_TOLERANCE', '0<tolerance<=0.001 mm required')
    if analysis.get('units') != 'mm' or analysis.get('geometry_supported') is not True:
        _fail('UNSUPPORTED_ANALYSIS', 'supported metric native analysis required')
    part, body = _tag(analysis.get('part_tag')), _tag(analysis.get('body_tag'))
    if not isinstance(source_hashes, dict) or not source_hashes: _fail('MISSING_PROVENANCE', 'source_hashes')
    for key, value in source_hashes.items(): _text(key, 'source hash label'); _sha(value)
    faces, edges = {}, {}
    for row in analysis.get('faces', []):
        tag = _tag(row['tag'])
        if type(row.get('uf_type')) is not int: _fail('INVALID_FACE_TYPE','integer UF type required')
        for eid in row.get('edge_tags', []): _tag(eid)
        if tag in faces: _fail('AMBIGUOUS_TOPOLOGY', 'duplicate face tag')
        if row.get('part_tag', part) != part or row.get('body_tag', body) != body:
            _fail('FOREIGN_OWNER', 'face owner')
        faces[tag] = row
    for row in analysis.get('edges', []):
        tag = _tag(row['tag'])
        for fid in row.get('face_tags', []): _tag(fid)
        if tag in edges or row.get('body_tag') != body: _fail('FOREIGN_OWNER', 'duplicate/foreign edge')
        edges[tag] = row
    cyl = faces.get(_tag(cylinder_face_tag))
    if not cyl or cyl.get('uf_type') != 16: _fail('UNSUPPORTED_CYLINDER', 'explicit cylinder face required')

    def circle(edge, owner):
        if edge.get('circular') is not True or edge.get('linear') is not False or edge.get('arc_geometry_error'):
            _fail('UNPROVEN_CIRCLE', 'native analytic circle required')
        tags = edge.get('face_tags', [])
        if len(tags) != 2 or len(set(tags)) != 2 or owner['tag'] not in tags:
            _fail('NONMANIFOLD', 'two distinct adjacent faces required')
        for t in tags:
            if t not in faces or edge['tag'] not in faces[t].get('edge_tags', []):
                _fail('INCOMPLETE_ADJACENCY', 'reciprocal face/edge relation required')
        arc = edge.get('arc_geometry')
        if not isinstance(arc, dict): _fail('UNPROVEN_CIRCLE', 'explicit UF_EVAL arc_geometry required')
        _text(arc.get('provenance'), 'arc provenance')
        c, r = _vec(arc.get('center'), 'circle center'), _num(arc.get('radius'), 'circle radius')
        _axis(arc.get('axis'))
        if r <= tol: _fail('DEGENERATE_CIRCLE', 'positive resolved radius required')
        _close(abs(_num(arc.get('sweep_radians'), 'circle sweep')), math.tau, 1.e-7, 'circle not full 2pi')
        vertices = edge.get('vertices', [])
        if len(vertices) != 2: _fail('UNPROVEN_CIRCLE', 'native start/end vertices required')
        p, q = [_vec(v, 'edge vertex') for v in vertices]
        if math.dist(p, q) > tol: _fail('OPEN_CIRCLE', 'full circle endpoints disagree')
        for v in (p, q):
            _close(v[2], c[2], tol, 'circle plane')
            _close(math.dist(v[:2], c[:2]), r, tol, 'circle radius/vertex')
        return dict(edge_tag=edge['tag'], center_mm=c, radius_mm=r,
                    other_face_tag=next(t for t in tags if t != owner['tag']))

    def ends(face):
        _axis(face['direction']); uv = _vec(face.get('uv_bounds'), 'UV limits', 4)
        _close(abs(uv[1]-uv[0]), math.tau, 1.e-7, 'surface not full 2pi')
        if uv[2] == uv[3]: _fail('DEGENERATE_FACE', 'zero V span')
        tags = face.get('edge_tags', [])
        if len(tags) != 2 or len(set(tags)) != 2: _fail('UNSUPPORTED_TRIM', 'exactly two closed circular boundaries required')
        if any(face['tag'] in e.get('face_tags', []) and e['tag'] not in tags for e in edges.values()):
            _fail('INCOMPLETE_ADJACENCY', 'unlisted incident edge')
        if any(t not in edges for t in tags): _fail('INCOMPLETE_ADJACENCY', 'missing edge')
        result = sorted((circle(edges[t], face) for t in tags), key=lambda x:x['center_mm'][2])
        if result[1]['center_mm'][2]-result[0]['center_mm'][2] <= tol:
            _fail('DEGENERATE_FACE', 'positive axial height required')
        axis_point = _vec(face['point'], 'face axis point')
        for end in result:
            if math.dist(axis_point[:2], end['center_mm'][:2]) > tol:
                _fail('NONCOAXIAL', 'edge circle differs from face axis')
        return result

    lower, junction = ends(cyl)
    small_r = _num(cyl['radius'], 'cylinder radius')
    for end in (lower, junction): _close(end['radius_mm'], small_r, tol, 'cylinder circle radius')
    cone = faces[junction['other_face_tag']]
    if cone.get('uf_type') != 17: _fail('NO_REAL_CONE', 'upper cylinder edge must adjoin actual UF cone')
    small, large = ends(cone)
    if small['edge_tag'] != junction['edge_tag'] or small['other_face_tag'] != cyl['tag']:
        _fail('WRONG_CONE_END', 'cylinder must adjoin the lower/small cone circle')
    _close(small['radius_mm'], small_r, tol, 'cone/cylinder small radius')
    if math.dist(small['center_mm'][:2], large['center_mm'][:2]) > tol:
        _fail('NONCOAXIAL', 'cone ends')
    rise = large['center_mm'][2]-small['center_mm'][2]
    dr = large['radius_mm']-small_r
    if dr <= tol: _fail('NOT_UPPER_INTERNAL_CONE', 'cone must widen toward +Z')
    beta = _num(cone['radius2'], 'UF cone half angle radians')
    if not 0 < beta < math.pi/2: _fail('INVALID_CONE_ANGLE', '0<half angle<pi/2 required')
    _close(dr, rise*math.tan(beta), tol, 'cone circle radii/height/UF half angle')
    cp = _vec(cone['point'], 'cone axis point')
    _close(_num(cone['radius'], 'cone radius at axis point'),
           small_r+(cp[2]-small['center_mm'][2])*math.tan(beta), tol, 'UF radius at reference plane')
    plane = faces[large['other_face_tag']]
    if plane.get('uf_type') != 22 or _vec(plane['normal'], 'entry plane normal') != [0.,0.,1.]:
        _fail('NO_PLUS_Z_ENTRY_PLANE', 'upper cone circle must adjoin an outward +Z plane')
    _close(_vec(plane['point'], 'entry plane point')[2], large['center_mm'][2], tol, 'entry plane Z')

    def inward_samples(face, z0, z1, r0, slope):
        samples = face.get('normal_samples')
        if not isinstance(samples, list) or not samples: _fail('UNKNOWN_NORMAL', 'trim-verified normals required')
        centre = _vec(face['point'], 'sample axis')[:2]
        for sample in samples:
            if (sample.get('trimmed_membership_verified') is not True or
                    type(sample.get('containment')) is not int or sample['containment'] not in (1,3)):
                _fail('UNKNOWN_NORMAL', 'sample must belong to selected trimmed face')
            p, normal = _vec(sample.get('point'), 'normal point'), _vec(sample.get('normal'), 'normal')
            if not z0-tol <= p[2] <= z1+tol: _fail('UNKNOWN_NORMAL', 'sample outside axial trim')
            radial = [p[i]-centre[i] for i in (0,1)]; radius = math.hypot(*radial)
            if radius <= tol: _fail('UNKNOWN_NORMAL', 'sample on axis')
            _close(radius, r0+(p[2]-z0)*slope, tol, 'normal sample not on analytic surface')
            scale = math.sqrt(1+slope*slope)
            expected = [-radial[0]/radius/scale, -radial[1]/radius/scale, slope/scale]
            if math.dist(normal, expected) > 1.e-6:
                _fail('WRONG_MATERIAL_SIDE', 'normal must point inward/upward into hole void')
    inward_samples(cyl, lower['center_mm'][2], junction['center_mm'][2], small_r, 0.)
    inward_samples(cone, small['center_mm'][2], large['center_mm'][2], small_r, math.tan(beta))
    selected_faces = sorted({cyl['tag'], cone['tag'], plane['tag']})
    selected_edges = sorted({lower['edge_tag'], small['edge_tag'], large['edge_tag']})
    return _seal(dict(version=VERSION, status='recognized_real_upper_cone',
        scope=dict(capture_id=capture_id, part_tag=part, body_tag=body, units='mm',
                   analysis_sha256=_hash(analysis), source_hashes=copy.deepcopy(source_hashes)),
        cylinder_face_tag=cyl['tag'], cone_face_tag=cone['tag'], entry_plane_face_tag=plane['tag'],
        face_tags=selected_faces, edge_tags=selected_edges, center_xy_mm=large['center_mm'][:2],
        bore_diameter_mm=2*small_r, target_diameter_mm=2*large['radius_mm'],
        entry_plane_z_mm=large['center_mm'][2], cone_bottom_z_mm=small['center_mm'][2],
        cylinder_bottom_z_mm=lower['center_mm'][2], cone_height_mm=rise,
        half_angle_rad=beta, included_angle_deg=math.degrees(2*beta), tolerance_mm=tol,
        original_faces=[copy.deepcopy(faces[t]) for t in selected_faces],
        original_edges=[copy.deepcopy(edges[t]) for t in selected_edges],
        native_verified=False, original_process17_equivalent=False))


def match_source(feature, source_id, *, source_bytes, source_path):
    """One exact source countersink; unsupported family/angle/reach never falls back."""
    _sealed(feature); _text(source_path, 'source_path')
    if not isinstance(source_bytes, bytes): _fail('INVALID_SOURCE', 'fresh source bytes required')
    if not isinstance(source_id, str) or not re.fullmatch(r'[0-9a-f]{64}:(0|[1-9][0-9]*):(0|[1-9][0-9]*)', source_id):
        _fail('INVALID_SOURCE_ID', 'exact librarySHA:index:offset required')
    sha, index, offset = source_id.split(':')
    if hashlib.sha256(source_bytes).hexdigest() != sha: _fail('SOURCE_CHANGED', 'library hash differs')
    table = parse_bytes(source_bytes, source_path)
    rows = [r for r in table['records'] if r['index']==int(index) and r['offset']==int(offset)]
    if len(rows) != 1: _fail('SOURCE_ID_NOT_FOUND', source_id)
    row = rows[0]; _json(row)
    codes = [x['value'] for x in row['integers_a']]
    if codes != [0,2,2]: _fail('UNSUPPORTED_TOOL_FAMILY', 'only original UF countersink (0,2,2)')
    fields = row['fields_by_memory_offset']
    d = {k:_num(fields[mem]['value'], 'source+'+mem) for k,mem in
         (('D','1B0'),('R','1D0'),('L','268'),('FL','2B0'))}
    a = _num(fields['250']['value'], 'source tip angle +250')
    flutes = fields['2B8']['value']
    if not (0<d['FL']<=d['L'] and d['D']>0 and d['R']==0 and 0<a<90
            and type(flutes) is int and flutes>0): _fail('INVALID_SOURCE_GEOMETRY', 'D/R/L/FL/angle/flutes')
    included = 180.-2*a
    if abs(included-feature['included_angle_deg']) > 1.e-5:
        _fail('ANGLE_MISMATCH', 'source included angle differs from actual cone')
    if d['D'] < feature['target_diameter_mm']:
        _fail('TOOL_TOO_SMALL', 'source maximum diameter below actual top diameter')
    original = dict(id=source_id, selected_id=source_id, source_path=source_path,
        library_sha256=sha, record_sha256=hashlib.sha256(source_bytes[row['offset']:row['end_offset']]).hexdigest(),
        index=row['index'], offset=row['offset'], end_offset=row['end_offset'], name=row['name']['value'], codes=codes)
    return _seal(dict(original=original, original_record=copy.deepcopy(row), dimensions_mm=d,
        source_units=None, interpretation_units='mm',
        source_tip_angle_deg=a, uf1004_angle_rad=math.radians(a), included_angle_deg=included,
        flute_count=flutes, feature_sha256=feature['sha256'], used_label_inference=False,
        angle_conversion='I=180-2*a; source UF1004 angle from plane perpendicular to tool axis',
        native_tip_profile='unknown until explicit parent readback', original_process17_equivalent=False))


def plan(analysis, cylinder_face_tag, *, capture_id, source_hashes, source_id,
         source_bytes, source_path, native_profile, radial_clearance_mm=.01,
         axial_clearance_mm=.01, tolerance_mm=1.e-4):
    feature = recognize(analysis, cylinder_face_tag, capture_id=capture_id,
                        source_hashes=source_hashes, tolerance_mm=tolerance_mm)
    tool = match_source(feature, source_id, source_bytes=source_bytes, source_path=source_path)
    if not isinstance(native_profile, dict): _fail('UNKNOWN_TIP_PROFILE', 'explicit PRT/tool readback required')
    p = copy.deepcopy(native_profile); _json(p)
    for key in ('template_path','readback_ref','angle_unit_evidence','tip_plane_evidence'):
        _text(p.get(key), key)
    _sha(p.get('template_sha256')); _tag(p.get('tool_tag')); _tag(p.get('part_tag'))
    if (p.get('source_id')!=source_id or p.get('capture_id')!=capture_id
            or p.get('part_tag')!=feature['scope']['part_tag']):
        _fail('STALE_TIP_PROFILE', 'tool readback source/capture/part differs')
    if p.get('drive_point')!='SYS_CL_TIP' or _num(p.get('tip_plane_offset_mm'), 'tip plane offset')!=0:
        _fail('UNKNOWN_DRIVE_POINT', 'proven physical tip plane at SYS_CL_TIP required')
    unit = p.get('angle_unit')
    if unit not in ('degrees','radians'): _fail('UNKNOWN_ANGLE_UNIT', 'parent native builder-unit evidence required')
    f = p.get('fields')
    if not isinstance(f,dict) or set(f)!=set(PROFILE_FIELDS):
        _fail('UNKNOWN_TIP_PROFILE', 'all five explicit native default fields required')
    defaults = {k:_num(f[k],k) for k in PROFILE_FIELDS}
    tip = defaults['TlTipDiameterBuilder']
    if tip<0 or any(defaults[k]!=0 for k in PROFILE_FIELDS[1:]):
        _fail('UNSUPPORTED_TIP_PROFILE', 'only straight frustum with no pilot/extra tip length/corner supported')
    radial = _num(radial_clearance_mm,'radial clearance'); axial = _num(axial_clearance_mm,'axial clearance')
    if min(radial,axial)<0: _fail('INVALID_CLEARANCE','nonnegative explicit clearances required')
    if tip>=feature['bore_diameter_mm'] or tip+2*radial>feature['bore_diameter_mm']:
        _fail('TIP_DOES_NOT_FIT', 'readback tip must clear actual lower bore')
    slope = math.tan(math.radians(tool['included_angle_deg']/2))
    immersion = (feature['target_diameter_mm']-tip)/(2*slope)
    tip_z = feature['entry_plane_z_mm']-immersion
    full_cone = (tool['dimensions_mm']['D']-tip)/(2*slope)
    if not all(math.isfinite(v) for v in (slope,immersion,tip_z,full_cone)):
        _fail('NONFINITE','derived tool target')
    if immersion<=0 or immersion>tool['dimensions_mm']['FL'] or full_cone>tool['dimensions_mm']['L']:
        _fail('INSUFFICIENT_TOOL_REACH','target immersion<=FL<=L and full cone height<=L required')
    if tip_z<feature['cylinder_bottom_z_mm']+axial:
        _fail('INSUFFICIENT_BORE_DEPTH','physical tip would cross lower cylinder boundary/clearance')
    lower_d = tip+2*(feature['cone_bottom_z_mm']-tip_z)*slope
    _close(lower_d,feature['bore_diameter_mm'],2*tolerance_mm,'tool diameter at cone/cylinder junction')
    d = tool['dimensions_mm']
    fields = dict(TlDiameterBuilder=d['D'],TlHeightBuilder=d['L'],TlFluteLnBuilder=d['FL'],
                  TlNumFlutesBuilder=tool['flute_count'],
                  TlIncludedAngBuilder=tool['included_angle_deg'] if unit=='degrees' else math.radians(tool['included_angle_deg']))
    field_origins = {key:dict(memory_offset='0x'+mem,
        file_offset=tool['original_record']['fields_by_memory_offset'][mem]['offset'],
        source_id=source_id,record_sha256=tool['original']['record_sha256']) for key,mem in
        (('TlDiameterBuilder','1B0'),('TlHeightBuilder','268'),('TlFluteLnBuilder','2B0'),
         ('TlNumFlutesBuilder','2B8'),('TlIncludedAngBuilder','250'))}
    field_origins['TlIncludedAngBuilder'].update(conversion='180-2*a degrees',
        builder_unit=unit,unit_evidence=p['angle_unit_evidence'])
    return _seal(dict(version=VERSION,status='independent_real_cone_plan',feature=feature,source_tool=tool,
        native_profile=p,tool_builder_fields=fields,preserved_native_defaults=defaults,
        field_provenance=field_origins,effective_tool_id=source_id+':coneprofile:'+_hash(dict(profile=p,fields=fields)),
        target=dict(drive_point='SYS_CL_TIP',tip_plane_offset_mm=0.,center_xy_mm=feature['center_xy_mm'],
                    entry_plane_z_mm=feature['entry_plane_z_mm'],diameter_at_entry_plane_mm=feature['target_diameter_mm'],
                    tip_diameter_mm=tip,tip_z_abs_mm=tip_z,immersion_mm=immersion,
                    cone_height_mm=feature['cone_height_mm'],diameter_at_cone_bottom_mm=lower_d,
                    full_tool_cone_height_mm=full_cone),
        request=dict(cylinder_face_tag=cylinder_face_tag,capture_id=capture_id,source_hashes=copy.deepcopy(source_hashes),
                     source_id=source_id,source_path=source_path,radial_clearance_mm=radial,
                     axial_clearance_mm=axial,tolerance_mm=tolerance_mm),
        operation_mapping='unknown: native cycle/feature depth and BottomOffset require parent probe',
        generation_allowed=False,native_verified=False,original_process17_equivalent=False,
        source_process_fields_applied=False,whole_part_clearance_proven=False))


def assert_current(prepared, **fresh_request):
    current = plan(**fresh_request)
    if _hash(current)!=_hash(prepared): _fail('STALE_OR_MODIFIED','plan differs from fresh geometry/source/readback')
    return current


def clsf_targets(prepared, msys):
    """Absolute tip target expressed in explicit +Z orthonormal CLSF MSYS mm."""
    _sealed(prepared)
    v = _vec(msys,'MSYS origin and X/Y basis',9)
    ex,ey=v[3:6],v[6:9]
    cross=[ex[1]*ey[2]-ex[2]*ey[1],ex[2]*ey[0]-ex[0]*ey[2],ex[0]*ey[1]-ex[1]*ey[0]]
    if (abs(math.hypot(*ex)-1)>1.e-10 or abs(math.hypot(*ey)-1)>1.e-10
            or math.dist(cross,[0.,0.,1.])>1.e-10):
        _fail('UNSUPPORTED_MCS','orthonormal absolute +Z MCS required')
    t=prepared['target']; delta=[t['center_xy_mm'][0]-v[0],t['center_xy_mm'][1]-v[1],t['tip_z_abs_mm']-v[2]]
    xyz=[sum(delta[i]*axis[i] for i in range(3)) for axis in (ex,ey,[0.,0.,1.])]
    return dict(plan_sha256=prepared['sha256'],msys_mm=list(msys),tip_xyz_mcs_mm=xyz,
                fedto_target_mcs_mm=xyz[2],entry_plane_z_mcs_mm=t['entry_plane_z_mm']-v[2],
                cycle_key=None,cycle_mapping_verified=False,native_verified=False,
                meaning='geometric physical-tip target only; cycle FEDTO semantics must be verified by parent')


def _tool_builder(builder, prepared, fresh_request):
    current=assert_current(prepared,**fresh_request)
    if type(builder).__name__!='DrillCtskToolBuilder': _fail('UNSUPPORTED_BUILDER','expected DrillCtskToolBuilder')
    obj=builder.GetObject();p=current['native_profile']
    if obj.IsOccurrence or int(obj.Tag)!=p['tool_tag'] or int(obj.OwningPart.Tag)!=p['part_tag']:
        _fail('FOREIGN_OWNER','native countersink tool owner/tag differs')
    for key,value in current['preserved_native_defaults'].items():
        _close(_num(getattr(builder,key).Value,key),value,1.e-9,'native default changed: '+key)
    return current


def configure_tool(builder, prepared, **fresh_request):
    """Set only tool numeric fields, leaving PRT defaults unchanged; no Commit."""
    current=_tool_builder(builder,prepared,fresh_request)
    # Resolve every setter before mutating. Parent owns the Undo transaction.
    items={k:getattr(builder,k) for k in current['tool_builder_fields']}
    for key,item in items.items():
        if not hasattr(item,'InheritanceStatus') or not hasattr(item,'Value'):
            _fail('UNKNOWN_BUILDER_FIELD',key)
    for key,item in items.items():
        item.InheritanceStatus=False;item.Value=current['tool_builder_fields'][key]
    return dict(status='configured_pending_committed_readback',plan_sha256=current['sha256'],
                fields=copy.deepcopy(current['tool_builder_fields']),generation_allowed=False,native_verified=False)


def readback_tool(builder, prepared, **fresh_request):
    """Exact committed/reopened tool settings; parent supplies reopened builder."""
    current=_tool_builder(builder,prepared,fresh_request);actual={}
    for key,value in current['tool_builder_fields'].items():
        item=getattr(builder,key)
        if item.InheritanceStatus is not False: _fail('INHERITED_TOOL_FIELD',key)
        actual[key]=_num(item.Value,key);_close(actual[key],value,1.e-9,'tool readback '+key)
    return dict(status='tool_configuration_readback_only',plan_sha256=current['sha256'],
                fields=actual,preserved_native_defaults=copy.deepcopy(current['preserved_native_defaults']),
                generation_allowed=False,native_verified=False,operation_mapping_verified=False)


def configure_operation(*args, **kwargs):
    _fail('UNKNOWN_OPERATION_MAPPING','native countersink cycle/feature depth mapping requires parent probe; no BottomOffset guessed')
