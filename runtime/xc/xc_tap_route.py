"""Explicit threaded intent on a nominal cylindrical face; never parse tool names."""
import copy,math
from pathlib import Path
import xc_hole_tool_overrides as overrides
import xc_hole_tools as tools


def select(request,hole,reach,source_path=None):
    keys={'source_id','nominal_diameter_mm','minor_diameter_mm','pitch_mm','hand',
          'lead_length_mm','included_angle_degrees','reference'}
    if not isinstance(request,dict) or set(request)!=keys:raise ValueError('Tap requires complete explicit thread/tool intent')
    for key in keys-{'source_id','hand','reference'}:
        v=request[key]
        if type(v) not in (float,int) or not math.isfinite(v) or v<=0:raise ValueError('Invalid tap '+key)
    if not isinstance(request['reference'],str) or not request['reference'].strip():raise ValueError('Tap intent reference required')
    d,pitch,minor=request['nominal_diameter_mm'],request['pitch_mm'],request['minor_diameter_mm']
    if not 0<minor<d or abs(hole['segments'][0]['diameter']-d)>1.e-6:
        raise ValueError('Thread intent must match the current nominal-diameter cylinder')
    angle=request['included_angle_degrees'];lead=request['lead_length_mm']
    if not 0<angle<180 or not 0<d-2*lead*math.tan(math.radians(angle/2))<d:
        raise ValueError('Explicit tap lead produces an invalid tip diameter')
    rows=[r for r in tools.catalog(source_path)['tools'] if r['id']==request['source_id'] and r['family']=='tap']
    if len(rows)!=1:raise ValueError('Exact original tap source ID required')
    selected=copy.deepcopy(rows[0]);raw=Path(selected['source']).read_bytes()
    overlay=overrides.resolve_tap_override(request['source_id'],source_bytes=raw,source_path=selected['source'],
        nominal_diameter_mm=d,pitch_mm=pitch,hand=request['hand'],required_flute_mm=reach+lead,
        field_provenance={k:dict(kind='explicit_thread_intent',reference=request['reference']) for k in overrides.KEYS})
    invalid=set(selected['reasons'])-{'MISSING_THREAD_PITCH','TAP_NOMINAL_DIAMETER_NOT_ESTABLISHED'}
    if invalid:raise ValueError('Invalid source tap geometry: '+str(sorted(invalid)))
    selected['source_dimensions_mm']=copy.deepcopy(selected['dimensions_mm'])
    selected.update(dimensions_mm=copy.deepcopy(overlay['effective']['dimensions_mm']),
        selected_id=overlay['effective_id'],reasons=[],explicit_override=overlay,thread_intent=copy.deepcopy(request),
        shape_policy='explicit nominal diameter, pitch and lead geometry; original L/FL/flutes; straight shank=D')
    return dict(ok=True,status='selected_explicit_thread_tool',family='tap',selected=selected,
        selected_id=selected['selected_id'],errors=[],original_priority_recovered=False)


def fresh(selected):
    return overrides.verify_tap_override(selected['explicit_override'],source_bytes=Path(selected['source']).read_bytes(),source_path=selected['source'])


def fields(selected):
    fresh(selected);i=selected['thread_intent']
    return dict(TlPitchBuilder=i['pitch_mm'],TlTipLengthBuilder=i['lead_length_mm'],
        TlIncludedAngBuilder=i['included_angle_degrees'])


def values(spec):
    i=spec['auto_tool']['thread_intent']
    return dict(ThreadMajorDiameter=i['nominal_diameter_mm'],ThreadMinorDiameter=i['minor_diameter_mm'],
        ThreadPitch=i['pitch_mm'],ThreadLength=spec['hole']['depth'])


def configure(b,spec,nx):
    feature=b.GetFeatureGeometry().GeometryList.GetContents()[0].GetFeature()
    for key,value in values(spec).items():feature.OverrideAttributeValue(key,float(value))
    b.GetFeatureGeometry().UseModelDepth=False


def readback(b,spec,nx,core):
    hb=b.Geometry.HoleBossGeom;rows=[x for x in hb.ThreadedHoleList.GetContents() if x]
    core._assert_equal(len(rows),1,'one actual threaded cylinder')
    row=rows[0];v=values(spec);feature=b.GetFeatureGeometry().GeometryList.GetContents()[0].GetFeature()
    for key,value in v.items():
        core._assert_equal(feature.IsAttributeOverridden(key),True,'explicit local thread attribute '+key)
        core._assert_numbers([feature.GetAttributeDoubleValue(key)],[value],'thread '+key)
    core._assert_equal(hb.Rotation,nx.CAM.HoleBossGeom.RotationTypes.RightHand,'right handed thread')
    core._assert_equal(row.DepthLimit,nx.CAM.HoleBossSet.DepthLimitTypes.Blind if spec.get('blind_depth') else nx.CAM.HoleBossSet.DepthLimitTypes.Through,'thread geometry limit')
    core._assert_numbers([row.MajorDiameter,row.MinorDiameter,hb.Pitch,row.Depth],
        [v['ThreadMajorDiameter'],v['ThreadMinorDiameter'],v['ThreadPitch'],spec['blind_depth']['model_depth_mm'] if spec.get('blind_depth') else v['ThreadLength']],'actual threaded geometry')
    core._assert_equal(b.FeedsBuilder.ToolDirectionBuilder.Value,1,'tap spindle clockwise')
    return dict(attributes=v,rotation='right',spindle_direction_value=1,
        feature_type='NXHOLETHREAD',nominal_model_cylinder=True,pre_drill_not_generated=True,
        source_override_sha256=spec['auto_tool']['explicit_override']['override_sha256'])
