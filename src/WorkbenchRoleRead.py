"""Read-only NX 2412 face evidence for a pending UF 8100 (Geometry Roles).

UF_PARAM_TYPE_VLA_STRING is not a scalar string. CAMObject.GetStringArrayValue
rejected the UF title on the tested hole builders. Do not manufacture that
array from the associated faces. Keep the original UF parameter pending.
"""
from collections import Counter
import math
from WorkbenchProcessLimits import finite_number


def _require(ok):
    if not ok:
        raise ValueError('incomplete geometry evidence')


def _numbers(seq, n):
    _require(len(seq) == n and all(finite_number(v) for v in seq))
    return list(seq)


def _bound_faces(part, b, feature_type):
    geom = b.Geometry.HoleBossGeom
    holes = geom.HoleList.GetContents()
    if feature_type == 'NXHOLE':
        # A machining area can include a single wall of a multi-step bore.
        # Collect all related faces, without treating all of them as selected.
        hole, = holes
        faces = hole.GetMachiningFeature().GetFaces()
        _require(len(faces) > 0)
        return 'CAMFeature.GetFaces', faces
    # NXHOLECENTER has no populated HoleList. Query FBM on each work-solid
    # face, including hidden solids. Do not infer a bore from a drill diameter.
    _require(feature_type == 'NXHOLECENTER' and len(holes) == 0)
    bodies = [body for body in part.Bodies if body.IsSolidBody]
    _require(bodies and not any(body.IsOccurrence for body in bodies))
    return 'Body.GetFaces', [face for body in bodies for face in body.GetFaces()]


def _geometry(uf, face, name):
    kind, _, axis, box, radius, _, sense = uf.Modeling.AskFaceData(face.Tag)
    bounds = _numbers(box, 6)
    _require(type(kind) is int and kind > 0 and type(sense) is int and sense in (-1, 1))
    _require(all(lo <= hi for lo, hi in zip(bounds[:3], bounds[3:])))
    record = dict(area=name, uf_type=kind, sense=sense, bounds_mm=bounds)
    if kind == 16:
        direction = _numbers(axis, 3)
        _require(abs(math.hypot(*direction) - 1.) < 1.e-6 and _numbers([radius], 1)[0] > 0)
        record.update(axis=direction, radius_mm=radius)
    return record


def _roles(op, b, nx, g, area):
    uf = nx.UF.UFSession.GetUFSession()
    param = uf.Param.AskParamAttributes(8100)
    _require(param.Name == 'Geometry Roles' and int(str(param.Type)) == 20)
    part = op.OwningPart
    units = part.PartUnits
    _require(type(units) not in (bool,float) and units is not None and units == nx.BasePart.Units.Millimeters)
    feature_type = op.GetInProcessFeatureType()
    _require(feature_type == uf.Param.AskStrValue(op.Tag, 8101))
    _require((type(b).__name__, feature_type) in {('HoleDrillingBuilder', 'NXHOLECENTER'),
              ('HoleDrillingBuilder', 'NXHOLE'), ('CylinderMillingBuilder', 'NXHOLE')})
    # Explicitly bounded to the single feature per operation confirmed in NX.
    group, = g.GeometryList.GetContents()
    feature = group.GetFeature()
    source, faces = _bound_faces(part, b, feature_type)
    records, seen, bodies = [], set(), set()
    for face in faces:
        _require(face.Tag not in seen)
        seen.add(face.Tag)
        name = feature.GetMachiningArea(face)
        _require(type(name) is str)
        if not name and feature_type == 'NXHOLECENTER':
            continue
        _require(name.strip() and name == name.strip())
        owner = face.GetBody()
        _require(owner.IsSolidBody and not owner.IsOccurrence and owner.OwningPart.Tag == part.Tag)
        bodies.add(owner.Tag)
        records.append(_geometry(uf, face, name))
    selected = [r for r in records if r['area'] == area]
    _require(len(bodies) == 1 and selected)
    if area.startswith('FACES_CYLINDER_'):
        _require(all(r['uf_type'] == 16 and r['sense'] == -1 for r in selected))
    # Preserve split-wall multiplicity. Never serialize NX session tags.
    records.sort(key=lambda f: (f['area'], f['uf_type'], f['sense'], f['bounds_mm'],
                                f.get('axis', []), f.get('radius_mm', 0)))
    return dict(feature_type=feature_type, source=source+' + FBM.Feature.GetMachiningArea',
                selected_count=len(selected), faces=records)


def read(op, b, nx):
    """Only the R13r typed view. Never probe the UF 8100 string array."""
    evidence = dict(via='GetFeatureGeometry', status='unresolved',
                    message='无法核实特征加工区域、模型深度来源或关联面，原始角色列表待核')
    if type(b).__name__ not in ('CylinderMillingBuilder','HoleDrillingBuilder'):
        return evidence
    try:
        g = b.GetFeatureGeometry()
        area, depth = g.GetMachiningArea(), g.UseModelDepth
        _require(type(area) is str and type(depth) is bool)
        evidence['fields'] = dict(area=area, model_depth=depth)
        _require(area.strip() and area == area.strip())
        roles = _roles(op, b, nx, g, area)
        counts = Counter(item['area'] for item in roles['faces'])
        detail = '、'.join('%s × %d' % item for item in sorted(counts.items()))
        evidence.update(status='partial', roles=roles,
            message='选区对应 %d 面，关联区域 %s。原始角色列表仍待核' % (roles['selected_count'], detail))
    except ValueError:
        # Invalid/mismatched evidence does not prove a failed NX API call.
        pass
    except Exception:
        # NX may not expose a typed geometry builder on legacy operations.
        # The caller still has the original pending item and any readable fields.
        evidence['message'] = '读取失败 · '+evidence['message']
    return evidence
