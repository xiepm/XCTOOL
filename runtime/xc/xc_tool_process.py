"""Evidence-backed fields from the observed v6 named tool-process payload.

Spindle/feed and the qualified row83 depth/percent-step/stock inheritance are
resolved here. Other slots remain explicit unknowns. No vendor binary is loaded.
"""
import hashlib
import math
import struct

EVIDENCE = {
    'named_lookup': 'ev_3c59c2fdf0581730663b0d861d7f2ebc6ae23ae03b19ff069e41dbfecd2dcc74',
    'child_copy': 'ev_3bd2a25709313d21e46a6cec5d2d1247a5af3c91d97be9b8c57ace895c030684',
    'spindle_writer': 'ev_268fffd8ba7316f9d97bb9e6d2386a61bd34c5ece2d30e9c0fd06ed4c3682d92',
    'feed_writer': 'ev_d484bf5a4481b9766a38cdcf65bcd0ca161985ea3b8f11517d46fbaae1b169cb',
}


def decode(child):
    data = bytes.fromhex(child['numeric_raw_hex'])
    if len(data) != 76:
        raise ValueError('named tool-process payload must contain exactly 76 bytes')
    slots = struct.unpack('<8d3i', data)
    values = dict(zip(('spindle_rpm', 'cut_feed'), slots[:2]))
    if not all(math.isfinite(v) and v > 0 for v in values.values()):
        raise ValueError('named spindle/feed must be finite and positive')
    fields = {key: dict(value=value, file_offset=child['numeric_offset']+8*i,
                       child_memory_offset=hex(0x28+8*i),
                       strategy_memory_offset=hex(0x528+8*i),
                       nx_property=('FeedsBuilder.SpindleRpmBuilder.Value' if i == 0
                                    else 'FeedsBuilder.FeedCutBuilder.Value'))
              for i, (key, value) in enumerate(values.items())}
    return dict(status='partially_resolved', resolved_values=values, fields=fields,
                payload_sha256=hashlib.sha256(data).hexdigest(), evidence=dict(EVIDENCE),
                unresolved_child_memory_offsets=[hex(x) for x in (0x38,0x40,0x48,0x50,0x58,0x60,0x68,0x6c,0x70)],
                feed_source_unit=None, applied_feed_unit='mm/min',
                unit_policy='explicit metric NX integration convention; source payload has no proven unit field')


def resolve_feed_fields(raw_fields, child):
    """Original frame setup: raw > -0.999; <=0 selects the named child slot.

    This bounded route supports positive literals and zero inheritance only.
    Negative sentinels retain their explicit unsupported status.
    """
    decoded = decode(child)
    values, provenance = {}, {}
    for key in ('spindle_rpm', 'cut_feed'):
        raw = raw_fields[key]
        number = float(raw)
        if not math.isfinite(number) or number < 0:
            raise ValueError('unsupported original feed sentinel: '+key)
        inherited = number == 0
        values[key] = decoded['resolved_values'][key] if inherited else number
        provenance[key] = dict(source='named_tool_process' if inherited else 'strategy_literal',
                               applied_original_value=True, original_raw=raw,
                               field=decoded['fields'][key] if inherited else None,
                               rule='zero_inherits_named_child',
                               implementation='frame_operation_setup_1D9E20',
                               native_generation_verified=False)
    return values, provenance, decoded


def resolve_rough_fields(raw_fields, child, diameter):
    """Pinned row83 pocket route with native template mode4, flat D8C.

    Depth/step/stock consumers: research/tool_process_depth_v1/README.md.
    Do not generalize the template mode to other rows, tools or subtypes.
    """
    values, provenance, decoded = resolve_feed_fields(raw_fields, child)
    expected = dict(depth_per_cut='-1', stepover='-200', side_stock='-100', floor_stock='-100')
    if any(raw_fields.get(k) != v for k,v in expected.items()) or diameter != 8:
        raise ValueError('Unqualified depth/step/stock route: requires exact row83 and flat D8C')
    slots = struct.unpack('<8d3i', bytes.fromhex(child['numeric_raw_hex']))
    percent, depth, side, floor = slots[3:7]
    if (not all(math.isfinite(v) for v in (percent,depth,side,floor))
            or not 0 < percent <= 100 or depth <= 0 or min(side,floor) < 0):
        raise ValueError('Nonphysical original roughing process values')
    if side != floor:
        raise ValueError('Different original side/floor stocks require a separate-stock adapter')
    fields = {
        'depth_per_cut': (4, depth, 342),
        'stepover': (3, percent, 273),
        'side_stock': (5, side, 265),
        'floor_stock': (6, floor, 264),
    }
    for key,(slot,value,uf) in fields.items():
        decoded['fields'][key] = dict(value=value,file_offset=child['numeric_offset']+8*slot,
            child_memory_offset=hex(0x28+8*slot),uf_parameter=uf)
    values.update(depth_per_cut=depth,stepover=diameter*percent/100,finish_allowance=side)
    for key in ('depth_per_cut','stepover','finish_allowance'):
        rawkeys=('side_stock','floor_stock') if key=='finish_allowance' else (key,)
        provenance[key]=dict(source='named_tool_process',applied_original_value=True,
            original_raw={k:raw_fields[k] for k in rawkeys},
            fields={k:decoded['fields'][k] for k in rawkeys},
            implementation='pocket type0x104 -> 206AE0 -> 9E620 -> UF',
            native_generation_verified=False)
    decoded.update(resolved_values=dict(values),
        stepover=dict(source_value=percent,source_mode=4,builder_type='PercentToolFlat',
                      effective_distance_mm=diameter*percent/100,tool_diameter_mm=diameter,
                      requires_fresh_operation_mode_readback=True),
        unresolved_child_memory_offsets=['0x38','0x60','0x68','0x6c','0x70'],
        depth_step_evidence='research/tool_process_depth_v1/evidence.json',
        fixed_row_only=True)
    return values,provenance,decoded
