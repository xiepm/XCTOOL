"""Recovered source501 tool/parameter contract, without launching NX.

Original calls: 1DA820 -> 1E1FF0 -> 1D9E20 / 206AE0 / 9E620 / 92E10.
This is a source-row adapter, not a replacement machining strategy. Geometry
execution remains blocked until descriptor+108 is bound to fresh geometry and
the native adapter is implemented. No guessed floor boundaries, child or simulation.
"""
import copy
import math

import xc_strategy_fields as fields

VERSION = '0.1.0-source-contract'
SOURCE_FRAME_CONTRACT = 'xc.frame_source.chamfer501.v1'
EVIDENCE = dict(
    caller_rva='0x1E1FF0', descriptor_rva='0x1B72F0', consumer_rva='0x206AE0',
    writer_rva='0x9E620', transform_rva='0x92E10', tool_writer_rva='0xBDA10',
    rea_evidence_id='ev_9eb65c31c8edb6023bc27e0186f53a69092ee0e0a33428f756d0b5619e033149',
    carrier_sha256='90f71bd03d5877e8799a72442caa274d923e819b336e7d8d8347aeae33416644',
    scope='historical partial captured code; not original source or native qualification',
    caller='research/phase23_strategy/parent_frame_chamfer.json',
    descriptor='research/phase23_strategy/parent_chamfer_descriptor.json')


def _require(value, message):
    if not value:
        raise ValueError(message)


def boundary_recipe(family, edge_tags, *, origin, matrix, descriptor_reference):
    """Compile 1E1FF0's type14 record through 946F0, without NX calls.

    Inputs are the descriptor's already-qualified edge list and frame, not
    arbitrary floor edges. This function cannot certify their provenance.
    Material side is the UF enum; it is NOT the modern ToolSide enum.
    """
    _require(type(family) is int and family in (11,12), 'OPEN_OR_UNKNOWN_SOURCE501_FAMILY')
    _require(isinstance(edge_tags,list) and 0 < len(edge_tags) <= 2000 and
             all(type(t) is int and t > 0 for t in edge_tags) and
             len(set(edge_tags)) == len(edge_tags), 'INVALID_DESCRIPTOR_EDGE_LIST')
    _require(isinstance(origin,(list,tuple)) and len(origin)==3 and
             isinstance(matrix,(list,tuple)) and len(matrix)==9, 'INVALID_DESCRIPTOR_FRAME')
    point=[fields._number(v,'origin') for v in origin]
    axes=[fields._number(v,'matrix') for v in matrix]
    x,y,z=axes[:3],axes[3:6],axes[6:]
    dot=lambda a,b:sum(u*v for u,v in zip(a,b))
    cross=[x[1]*y[2]-x[2]*y[1],x[2]*y[0]-x[0]*y[2],x[0]*y[1]-x[1]*y[0]]
    _require(all(abs(dot(v,v)-1)<1e-8 for v in (x,y,z)) and
             all(abs(dot(a,b))<1e-8 for a,b in ((x,y),(x,z),(y,z))) and
             all(abs(a-b)<1e-8 for a,b in zip(cross,z)), 'INVALID_DESCRIPTOR_ORIENTATION')
    reference=fields._source(descriptor_reference,'descriptor_reference')
    # 1261A00 = int32[4](1,0,0,2): three ignore flags, raw tool position.
    member=dict(has_stock=0,stock=0.,has_tolerances=0,tolerances=[.01,.01],
        has_feedrate=0,feedrate_unit=1,feedrate_value=33.,
        has_blank_distance=0,blank_distance=0.,has_tool_position=0,tool_position=2)
    return dict(schema='xc.source501.boundary_recipe.v1', descriptor_reference=reference,
        descriptor_geometry_verified=False,native_verified=False,source_family=family,
        clear_existing_part_boundaries=True,api='UF_CAMBND_append_bnd_from_curve',
        geometry_type=0,curve_tags=list(edge_tags),
        boundary_data=dict(boundary_type=0,plane_type=0,origin=point,matrix=axes,
            material_side=1 if family==11 else 2,ignore_holes=1,ignore_islands=0,
            ignore_chamfers=0,app_data=None),
        member_app_data=[copy.deepcopy(member) for _ in edge_tags],
        source_limit=2000,over_limit_policy='reject rather than source silent cap',
        evidence=dict(writer_rva='0x946F0',table_offset='0x190',
            sdk='UGOPEN/uf_cambnd.h UF_CAMBND_boundary_data_s and UF_CAMBND_app_data_s',
            constants_rva='0x1261A00',constant_hex='01000000000000000000000002000000',
            side_semantics='UF_CAM_material_side_in_left=1/out_right=2; material, not cutter side'))


def tool_contract(selected):
    """Exact (0,1,5) source shape; never infer C3 dimensions from its label."""
    record = selected['original_record']
    codes = [x['value'] for x in record['integers_a']]
    _require(codes == [0, 1, 5], 'SOURCE501_REQUIRES_CHAMFER_MILL_0_1_5')
    raw = record['fields_by_memory_offset']
    slots = ('1B0', '268', '2B0', '1D0', '200', '248')
    values = {k: fields._number(raw[k]['value'], k) for k in slots}
    d, length, flute, radius, chamfer, angle = [values[k] for k in slots]
    _require(d > 0 and length >= flute > 0 and 0 <= radius < d/2 and
             0 < chamfer <= flute and 0 < angle < 90, 'INVALID_SOURCE_CHAMFER_SHAPE')
    if angle==45.:
        _require(chamfer<=d/2,'SOURCE_CHAMFER_CROSSES_TOOL_CENTERLINE')
    _require(selected['dimensions_mm'] == dict(D=d, R=radius, L=length, FL=flute),
             'SOURCE_TOOL_DIMENSIONS_CHANGED')
    writes = [dict(parameter=p, value=v, unit=u, source_field=k,
                   file_offset=raw[k]['offset']) for p, k, v, u in (
        (1000, '1B0', d, 'mm'), (1001, '268', length, 'mm'),
        (1002, '2B0', flute, 'mm'), (1005, '1D0', radius, 'mm'),
        (7357, '200', chamfer, 'mm'), (1003, '248', math.radians(angle), 'radians'))]
    flutes=raw['2B8']['value']
    _require(type(flutes) is int and flutes>0,'INVALID_SOURCE_CHAMFER_FLUTES')
    writes.append(dict(parameter=1017,value=flutes,kind='uf_int',unit='count',
                       source_field='2B8',file_offset=raw['2B8']['offset']))
    return dict(ok=True, source_id=selected['source_id'], source_name=selected['name'],
        source_codes=codes, source_fields=copy.deepcopy({k:raw[k] for k in slots}),
        dimensions_mm=copy.deepcopy(selected['dimensions_mm']),
        original_template='mill_msbase', original_subtype='CHAMFER_MILL',
        nx_builder='CreateMillToolBuilder', cutter_subtype='ChamferTool',
        writes=writes, chamfer_length_mm=chamfer, taper_angle_degrees=angle,flutes=flutes,
        tip_diameter_inferred=False, native_verified=False, evidence=copy.deepcopy(EVIDENCE))


def resolve_fields(raw, child, *, source, template_side_stock=None,
                   detected_chamfer_depth=None, use_detected_chamfer=False):
    """501's four enable bytes are [1,0,0,0], not the 301 four-field mask.

    The existing operation's stock is relevant for preserve sentinels: source
    reads the template operation record, then negates its side stock even when
    206AE0 skips its write. Caller must supply the actual template value then.
    """
    out = dict(ok=False, status='blocked', fields={}, writes=[], errors=[],
        source=fields._source(source, 'source'), evidence=copy.deepcopy(EVIDENCE),
        consumer_enable_bytes=[1,0,0,0], native_verified=False)
    try:
        for k in fields.FIELDS:
            _require(k in raw, 'MISSING_SOURCE_FIELD_' + k)
            fields._number(raw[k], k)
        proposed = []
        for name, offset in (('spindle_rpm',0x28), ('cut_feed',0x30)):
            x = fields._number(raw[name], name)
            item = out['fields'][name] = dict(raw=raw[name], action='preserve')
            if x <= -.999:
                continue
            value, origin = (x, dict(kind='strategy_literal')) if x > 0 else fields._child_value(child, offset)
            _require(value > 0, 'NONPOSITIVE_CONSUMED_' + name)
            item.update(action='write', value=value, origin=origin)
            proposed.append(dict(field=name, value=value, kind='builder_value',
                target='FeedsBuilder.'+('SpindleRpmBuilder.Value' if name=='spindle_rpm' else 'FeedCutBuilder.Value'),
                unit='rpm' if name=='spindle_rpm' else 'mm/min', source=origin))
        x = fields._number(raw['side_stock'], 'side_stock')
        if x <= -188:
            # Negation still occurs, but the pre-existing O+21 enable flag
            # controls the later write. A numeric UF value alone is insufficient.
            raise ValueError('SOURCE501_TEMPLATE_STOCK_ENABLE_STATE_NOT_BOUND')
        elif x < -88:
            stock, origin = fields._child_value(child, 0x50)
        else:
            stock, origin = x, dict(kind='strategy_literal')
        _require(type(use_detected_chamfer) is bool, 'EXPLICIT_DETECTED_CHAMFER_SWITCH_REQUIRED')
        if use_detected_chamfer:
            _require(detected_chamfer_depth is not None, 'SOURCE501_REQUIRES_DESCRIPTOR_CHAMFER_DEPTH')
            found = fields._number(detected_chamfer_depth, 'detected_chamfer_depth')
            _require(found > .01, 'SOURCE501_CHAMFER_OVERRIDE_NOT_PROVEN')
            stock, origin = found, dict(kind='descriptor_100_with_nonempty_E8_and_owner_5D9')
        signed_stock = -abs(stock)
        _require(signed_stock > -50, 'SOURCE501_WRITER_WOULD_SKIP_SIDE_STOCK')
        out['fields']['side_stock'] = dict(raw=raw['side_stock'], action='write',
            value=signed_stock, origin=origin, rule='1E1FF0 negative absolute after 206AE0')
        proposed.append(dict(field='side_stock', value=signed_stock, kind='uf_double', parameter=265, unit='mm', source=origin))
        out['fields']['floor_stock'] = dict(raw=raw['floor_stock'], action='force_zero', value=0.,
            rule='1E1FF0 explicitly enables O+22 and zeros O+1E0')
        proposed.extend([dict(field='floor_same_as_part', kind='uf_int', parameter=346, value=0),
                         dict(field='floor_stock', kind='uf_double', parameter=264, value=0., unit='mm')])
        for name in ('depth_per_cut','stepover'):
            out['fields'][name] = dict(raw=raw[name], action='preserve',
                reason='501 caller disables this 206AE0 branch; keep source-template mode/value')
        bottom = fields._number(raw['bottom_offset'], 'bottom_offset')
        out['bottom_transform'] = dict(raw=raw['bottom_offset'], local_z_offset_mm=-abs(bottom),
            rule='1E1FF0 T+3A90 then 92E10 UF_PARAM_set_tag_value UF_PARAM_FLOOR=3007',
            create_api='UF_SO_create_xform_doubles',update_option=0,scale=1.,
            setter_api='UF_PARAM_set_tag_value',parameter=3007,
            frame_api=['UF_MTX3_x_vec','UF_MTX3_y_vec'],native_verified=False)
        out.update(ok=True, status='source_fields_resolved', writes=proposed)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        out['errors'].append(dict(code='SOURCE501_FIELDS_UNRESOLVED', message=str(exc)))
    return out


def plan_row(step, *, config, geometry):
    """Retain recovered intent and exact remaining gaps; never drop source501."""
    out = dict(ready=False, native_verified=False, errors=[], candidate={}, evidence=copy.deepcopy(EVIDENCE))
    try:
        _require(step['process_type']==501 and step['raw_fields']['subtype']=='PLANAR_CHAMFER',
                 'WRONG_SOURCE501_ROW')
        _require(step['template']['nx_type']=='NXOpen.CAM.PlanarMilling', 'WRONG_SOURCE501_TEMPLATE_CLASS')
        out['candidate']['tool'] = tool_contract(step['tool'])
        resolved = resolve_fields(step['raw_fields'], step.get('child'), source=step['source'])
        out['candidate']['parameters'] = resolved
        if not resolved['ok']:
            out['errors'].extend(resolved['errors'])
        scope=step['geometry_scope']
        _require(scope['part_tag']==geometry['part_tag'] and scope['body_tag']==geometry['body_tag'],
                 'SOURCE501_GEOMETRY_OWNER_CHANGED')
        out['candidate']['geometry_scope']=copy.deepcopy(scope)
        out['candidate']['source_boundary']=dict(descriptor_edges='descriptor+108/+110',
            descriptor_builder_rva='0x1B72F0', boundary_writer_rva='0x946F0',
            family11_material_side=1, other_family_material_side=2, family13_open=True,
            coordinate_origin='17B570 argument6: upper box corner mapped through descriptor frame',
            edge_predicate=dict(reject_convexity=[0x5C28,0x5C2E],
                reject_names=['smooth_ccv_c','concave_c'],
                both_endpoint_z_distance_strictly_less_mm=.01,
                height_reference='17B570 argument6 transformed by17AD90',
                classifier='PK_EDGE_ask_convexity; have_angular_tolerance=1; .5 degrees'),
            chain_order_api='SC_sort_wireframes_2 then SC_loop::ask_wireframes (485410)',
            chain_order_evidence='research/source501_chain_contract_v1/bindings_corrected.json',
            native_edge_reader='xc_source_edge_geometry.capture_descriptor_edges',
            local_z_offset=resolved.get('bottom_transform'))
        out['errors'].extend([
            dict(code='SOURCE501_DESCRIPTOR_EDGES_NOT_BOUND',
                 message='Descriptor+108 uses 1B72F0/PK_EDGE_ask_convexity filter, endpoint height and ordered chains; do not substitute floor edges'),
            dict(code='SOURCE501_NATIVE_EXECUTOR_NOT_BOUND',
                 message='UF boundary/transform calls are identified; native execution adapter is not yet implemented')])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        out['errors'].append(dict(code='SOURCE501_ROW_UNRESOLVED',message=str(exc)))
    return out
