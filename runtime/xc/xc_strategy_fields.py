"""Pure, source-traceable frame parameter intents. No NX or file access.

Scope: 1D9E20 feed setup and pocket type 0x104 -> 206AE0 -> 9E620.
Source child selection is distinct from NX parameter data-source inheritance.
The result is an intent for a caller's fresh operation, never a native receipt.
"""
import copy
import hashlib
import json
import math
import struct

SCHEMA = 'xc.strategy_fields.phase23.v1'
FIELDS = ('spindle_rpm', 'cut_feed', 'depth_per_cut', 'stepover', 'side_stock', 'floor_stock')
CHILD_OFFSETS = {'spindle_rpm': 0x28, 'cut_feed': 0x30, 'depth_per_cut': 0x48,
                 'side_stock': 0x50, 'floor_stock': 0x58}
EVIDENCE = {
    'feed': {'consumer_rva': '0x1D9E20', 'writers_rva': ['0xC66A0', '0xC6950'],
             'path': 'research/tool_process_v1/README.md', 'threshold_rva': '0x1261498'},
    'pocket': {'caller_rva': '0x1DF820', 'consumer_rva': '0x206AE0', 'writer_rva': '0x9E620',
               'path': 'research/tool_process_depth_v1/evidence.json',
               'new_rea_path': 'research/phase23/rea_process_consumer.json',
               'new_rea_evidence_id': 'ev_636186ba5f891737e0dd4ed6d7ffb017f42d70421f5e695ff373a44879f03d2e',
               'carrier_sha256': '6e2cc01e4fd980a2c6798bab912421237083cff97d9fca723e930055abecc333',
               'carrier_scope': 'derived partial static carrier, not runtime verification'},
    'data_source': {'read_rva': '0x990C0', 'restore_rva': '0x99100',
                    'enum_semantics': None},
}


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(name + ' must be a finite numeric literal')
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(name + ' must be a finite numeric literal') from exc
    if not math.isfinite(number):
        raise ValueError(name + ' must be finite')
    return number


def _source(value, name):
    if not isinstance(value, dict) or not value:
        raise ValueError(name + ' requires nonempty caller provenance')
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(name + ' must be strict JSON provenance') from exc
    return copy.deepcopy(value)


def _child_value(child, offset):
    if not isinstance(child, dict):
        raise ValueError('selected named child is required for ' + hex(offset))
    raw_hex = child.get('numeric_raw_hex')
    if not isinstance(raw_hex, str):
        raise ValueError('child.numeric_raw_hex is required')
    try:
        data = bytes.fromhex(raw_hex)
    except ValueError as exc:
        raise ValueError('invalid child hex') from exc
    if len(data) != 76:
        raise ValueError('named child payload must be exactly 76 bytes')
    numeric_offset = child.get('numeric_offset')
    if type(numeric_offset) is not int or numeric_offset < 0:
        raise ValueError('child.numeric_offset must be a nonnegative integer')
    slot = offset - 0x28
    value = _number(struct.unpack_from('<d', data, slot)[0], 'child' + hex(offset))
    return value, dict(kind='named_tool_process', child_memory_offset=hex(offset),
                       file_offset=numeric_offset + slot,
                       payload_sha256=hashlib.sha256(data).hexdigest(),
                       raw_hex=data[slot:slot + 8].hex())


def resolve_frame_fields(raw_fields, child=None, *, native_mode, source,
                         tool_dimensions=None, enabled=None, interpretation_units='mm'):
    """Resolve six frame fields without applying them or changing caller data.

    native_mode: {operation_type: 0x104, stepover_type: UF270 int or None,
                  source: nonempty provenance dict from the caller's operation}.
    UF270 is necessary only for a step value that is to be written. This function
    does not authenticate caller provenance or certify it as a native readback.
    source: caller's strategy row/library identity (paths, hashes, line/index).
    tool_dimensions: optional explicit {D, R}; conversion is supplied ONLY for
    R==0 with mode4. Otherwise preserve percent/scallop semantics, never mm guess.

    Original skip branches mean PRESERVE, not clear/disable. Adapter policy
    rejects consumed nonphysical values, negative stock and percent >100 even
    where original code would write them. Such policies are explicitly labeled.
    Any blocked field empties writes: partial proposals cannot silently apply.
    """
    out = dict(schema=SCHEMA, ok=False, status='blocked', fields={}, writes=[], errors=[],
               source=None, native_mode=None, native_verified=False,
               original_semantics_complete=False, source_identity_verified=False,
               unresolved=['child+0x60/+0x68/+0x6c/+0x70',
                           'child+0x38/+0x40 original UI names',
                           'internal NX data-source enum and final effective value',
                           'conditional wall-stock UF3018 and cut-level C6510 side effects',
                           'hole consumer rules are a different scope'],
               evidence=copy.deepcopy(EVIDENCE),
               integration_requirements=['fresh operation type/UF270 readback',
                   'explicit caller decision on NX inheritance, followed by effective-value readback',
                   'post-commit and post-generation parameter/tool readback',
                   'source row/library hash and selected named-child identity verification'],
               adapter_policy={'length_units': 'mm', 'feed_units': 'mm/min',
                   'source_units_proven': False, 'nonnegative_stock': True,
                   'percent_range': '(0,100]', 'partial_apply': False})
    try:
        out['source'] = _source(source, 'source')
        if interpretation_units != 'mm':
            raise ValueError('only explicit metric interpretation is supported')
        if not isinstance(raw_fields, dict) or any(k not in raw_fields for k in FIELDS):
            raise ValueError('raw_fields requires all six frame fields')
        if not isinstance(native_mode, dict):
            raise ValueError('native_mode context is required')
        context = _source(native_mode, 'native_mode')
        _source(context.get('source'), 'native_mode.source')
        if type(context.get('operation_type')) is not int or context['operation_type'] != 0x104:
            raise ValueError('only evidenced pocket operation type 0x104 is supported')
        mode = context.get('stepover_type')
        if mode is not None and type(mode) is not int:
            raise ValueError('native_mode.stepover_type must be UF270 integer or None')
        out['native_mode'] = context
        gates = {k: True for k in FIELDS}
        if enabled is not None:
            if (not isinstance(enabled, dict) or set(enabled) - set(FIELDS)
                    or any(type(v) is not bool for v in enabled.values())):
                raise ValueError('enabled requires known fields and boolean flags')
            gates.update(enabled)
        dims = None
        if tool_dimensions is not None:
            if not isinstance(tool_dimensions, dict) or not {'D', 'R'} <= set(tool_dimensions):
                raise ValueError('tool_dimensions requires explicit D and R')
            dims = {k: _number(tool_dimensions[k], 'tool.' + k) for k in ('D', 'R')}
            if dims['D'] <= 0 or not 0 <= dims['R'] <= dims['D'] / 2:
                raise ValueError('invalid explicit tool dimensions')
        # Unconsumed fields stay visible, without pretending this is a full row resolver.
        out['unapplied_field_names'] = sorted(set(raw_fields) - set(FIELDS))
    except (ValueError, TypeError) as exc:
        out['errors'].append(dict(code='INVALID_CONTEXT', message=str(exc)))
        return out

    proposed = []
    for key in FIELDS:
        f = dict(action='preserve', value=None, origin=None, rule=None,
                 source_operation_write=False, source_writer_value_gate=False)
        out['fields'][key] = f
        try:
            x = _number(raw_fields[key], key)
            f['raw'] = raw_fields[key]
            f['raw_number'] = x
            f['strategy_value_after'] = x
            if not gates[key]:
                f['rule'] = 'caller_disabled_field'
                continue
            offset = None
            if key in ('spindle_rpm', 'cut_feed'):
                f['consumer_rva'] = '0x1D9E20'
                if x <= -.999:
                    f['rule'] = 'raw_at_or_below_minus_0_999_preserves'
                    continue
                if x <= 0:
                    offset = CHILD_OFFSETS[key]
                f['rule'] = 'raw_gt_minus_0_999_then_nonpositive_inherits'
            elif key == 'depth_per_cut':
                f['consumer_rva'] = '0x206AE0'
                if abs(x + 2.) <= .01:
                    f['rule'] = 'abs_raw_plus_2_le_0_01_preserves'
                    continue
                if x < 0:
                    offset = 0x48
                f['rule'] = 'negative_selects_child_48_then_positive_operation_gate'
            elif key == 'stepover':
                f['consumer_rva'] = '0x206AE0'
                if abs(x + 1.) <= .01:
                    f['rule'] = 'abs_raw_plus_1_le_0_01_preserves'
                    continue
                if -188. < x < 0:
                    offset = 0x38
                elif x < -188.:
                    offset = 0x40
                f['rule'] = 'minus188_split_child38_or40_then_positive_operation_gate'
            else:
                f['consumer_rva'] = '0x206AE0'
                if x <= -188.:
                    f['rule'] = 'raw_at_or_below_minus188_preserves'
                    continue
                if x < -88.:
                    offset = CHILD_OFFSETS[key]
                f['rule'] = 'minus188_lt_raw_lt_minus88_selects_child_stock'
            value, origin = (x, dict(kind='strategy_literal')) if offset is None else _child_value(child, offset)
            f.update(value=value, origin=origin)
            if key in ('depth_per_cut', 'stepover'):
                f['strategy_value_after'] = value
                if value <= 0:
                    if offset is not None:
                        raise ValueError('adapter rejects consumed nonpositive depth/step child value')
                    f['rule'] += '; no_operation_update'
                    continue
            f['source_operation_write'] = True
            f['source_writer_value_gate'] = value > -50. if key not in ('spindle_rpm', 'cut_feed') else True
            if key in ('side_stock', 'floor_stock') and value < 0:
                raise ValueError('adapter rejects negative stock; original consumer/writer behavior retained above')
            if key in ('spindle_rpm', 'cut_feed') and value <= 0:
                raise ValueError('adapter requires positive consumed spindle/feed')
            write = dict(field=key, value=value, source=copy.deepcopy(origin))
            if key in ('spindle_rpm', 'cut_feed'):
                write.update(kind='builder_value', target='FeedsBuilder.' + (
                    'SpindleRpmBuilder.Value' if key == 'spindle_rpm' else 'FeedCutBuilder.Value'),
                    unit='rpm' if key == 'spindle_rpm' else 'mm/min')
            else:
                write.update(kind='uf_double', unit='mm')
                if key == 'stepover':
                    if mode not in (1, 2, 4):
                        raise ValueError('fresh UF270 mode 1/2/4 required; no mode guessing or replacement')
                    write['parameter'] = {1: 272, 2: 271, 4: 273}[mode]
                    write['unit'] = {1: 'mm', 2: 'mm_scallop_height', 4: 'percent'}[mode]
                    write['mode_parameter'], write['mode_value'] = 270, mode
                    write['changes_mode'] = False
                    if mode == 4:
                        if value > 100:
                            raise ValueError('adapter percent range is (0,100], not a recovered source upper bound')
                        f['flat_tool_equivalent_mm'] = dims['D'] * (value / 100.) if dims and dims['R'] == 0 else None
                        if f['flat_tool_equivalent_mm'] is None:
                            f['conversion_unknown'] = 'nonflat or absent tool; percentage is preserved'
                else:
                    write['parameter'] = {'depth_per_cut': 342, 'side_stock': 265, 'floor_stock': 264}[key]
                if write['parameter'] in (272, 342):
                    write['nx_data_source'] = 'original saves/restores via 990C0/99100; enum unknown'
                if key == 'floor_stock':
                    write['preceding_writer_effect'] = dict(kind='uf_int', parameter=346, value=0,
                        later_operation_field_override_unknown=True)
            f['action'] = 'write'
            f['unit'] = write['unit']
            proposed.append(write)
        except (ValueError, TypeError, OverflowError) as exc:
            f['action'] = 'blocked'
            out['errors'].append(dict(field=key, code='UNRESOLVED_OR_UNSAFE_FIELD', message=str(exc)))
    if not out['errors']:
        out.update(ok=True, status='resolved' if proposed else 'preserve', writes=proposed)
    return out
