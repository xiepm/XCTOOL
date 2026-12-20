"""Hole-v3 bytes and pure source-field resolution backed by captured code.

RVA1228C0 proves all 19 indices despite the sample's stale 18-column comment.
RVA143D00/1479F0 and callers prove drill/mill/ream field consumption. Native
modern drilling is a separate adapter; old internal cycle writes are not guessed.
"""
import copy
import csv
import hashlib
import json
import math
from pathlib import Path
from xc_strategy_fields import _child_value, _number, _source

ROOT = Path(__file__).resolve().parent
FOLDER = ROOT / 'reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls'
SOURCE = FOLDER / '模圣零件-孔加工示范配置.csv'
SOURCE_SHA256 = '247809abf39c920d96fe4c0baeb7c708bcc330606ea79af328b99ea31c542cc2'
DECLARED_SOURCE = FOLDER / '铝材反面.csv'
DECLARED_SHA256 = 'bbda19d65ef112fb3694b00629e3ba1b4718135b4b3ff1fb4db39f4f8c91ddaa'
HEADER18 = tuple('策略名称,调用模板,调用操作,加工方式,加工孔段,刀具,自动选刀规则,切削类型,起点类型,深度类型,顶部偏置,指定深度,底部偏置,转速,进给,切深,侧余量,底余量'.split(','))
HEADER19 = tuple('策略名称,调用模板,调用操作,加工方式,加工孔段,刀具,刀具用途,自动选刀规则,刀具参数,起点类型,深度类型,顶部偏置,指定深度,底部偏置,转速,进给,切深,侧余量,底余量'.split(','))
FIELDS19 = tuple('name template subtype process_type hole_segment tool_name tool_use auto_tool_rule tool_parameters start_type depth_type top_offset specified_depth bottom_offset spindle_rpm cut_feed depth_per_cut side_stock floor_stock'.split())
SCHEMA = 'xc.hole_strategy.phase23.v1'
FIELD_OFFSETS = dict(zip(FIELDS19, (
    0x10, 0x580, 0x5A0, 0x30, 0x34, 0x40, 0x538, 0x518, 0x4A8,
    0x5C0, 0x5C4, 0x5C8, 0x5D0, 0x5D8, 0x5E0, 0x5E8, 0x5F0, 0x5F8, 0x600)))
NUMERIC_FIELDS = ('spindle_rpm', 'cut_feed', 'depth_per_cut', 'side_stock', 'floor_stock')
CONSUMERS = {12: '0x12E890', 13: '0x12FF60', 14: '0x1310D0'}
AUTO_CHILD_NAMES = {12: '钻孔', 13: '铣孔', 14: '铰孔'}
EVIDENCE = dict(reader_rva='0x1228C0', field_consumer_rva='0x1479F0',
                feed_setup_rva='0x143D00', writer_rva='0x9E620',
                auto_child_rva='0x73D00', directory='research/phase23_strategy',
                method='private captured-map Ghidra readOnly/noanalysis; no native execution')


class HoleStrategyError(ValueError):
    pass


def _finite(raw, name):
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HoleStrategyError('invalid numeric ' + name) from exc
    if not math.isfinite(value):
        raise HoleStrategyError('nonfinite numeric ' + name)
    return value


HEADER22=HEADER19+('铣孔攻丝直径','铣孔大径','铣孔小径')
FIELDS22=FIELDS19+('mill_tap_diameter','mill_major_diameter','mill_minor_diameter')
HEADER17=HEADER19[:6]+('切削类型',)+HEADER19[9:]
FIELDS17=FIELDS19[:6]+('cut_type',)+FIELDS19[9:]
# Only the exact known headerless V4 export inherits the sibling schema.
HEADERLESS_V4='f36095af4ffdf07574e77e8918fb54f0e6fb98c6786b165ce01f1c55555f5f52'


def _structural_cells(cells, count, line, width):
    # Observed spreadsheet-export padding is accepted only when ALL surplus
    # cells are empty. Actual 19-field strategy records are never shortened.
    if len(cells) == count:
        return cells
    if len(cells) == width and count < width and all(x == '' for x in cells[count:]):
        return cells[:count]
    raise HoleStrategyError('invalid structural record width at line %d' % line)


def parse_hole_table(data, *, source_path, interpretation_units, expected_sha256=None):
    """The legacy executable chain consumes V3 only. No schema conversion."""
    table=parse_selected_table(data,source_path=source_path,interpretation_units=interpretation_units,
                               expected_sha256=expected_sha256)
    if table['version']!=3:raise HoleStrategyError('explicit V3 execution required')
    return table


def parse_selected_table(data, *, source_path, interpretation_units, expected_sha256=None):
    """Pure bytes -> version 1, 3 or 4 blocks/rows, raw identity and schema uncertainty.

    RVA1228C0 version3 indices, not either comment header, determine the schema.
    Both known header forms are retained verbatim, and the mismatch is explicit.
    """
    if not isinstance(data, bytes):
        raise HoleStrategyError('data must be bytes')
    if interpretation_units != 'mm':
        raise HoleStrategyError('explicit interpretation_units=mm required')
    if not isinstance(source_path, str) or not source_path:
        raise HoleStrategyError('source_path is required for provenance')
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise HoleStrategyError('source_sha256_mismatch')
    result = dict(schema=SCHEMA, ok=True, version=None,
                  source=dict(path=source_path, sha256=digest, size=len(data), encoding='gb18030'),
                  source_units=None, interpretation_units='mm', bound_tool_library=None,
                  blocks=[], rows=[], native_verified=False, runtime_schema_verified=False,
                  source_schema_verified=True, original_semantics_complete=False,
                  evidence=dict(reader_rva='0x1228C0', dispatcher_rva='0x12B660',
                    sample_header_columns=18, observed_record_columns=19,
                    sibling_declared_header=dict(path=str(DECLARED_SOURCE), sha256=DECLARED_SHA256,
                                                columns=list(HEADER19)),
                    sibling_is_runtime_proof=False))
    records=[l.split(b',',1)[0] for l in data.splitlines() if l.startswith(b'version=')]
    if len(records)!=1 or records[0] not in (b'version=1',b'version=3',b'version=4'):
        raise HoleStrategyError('unsupported or repeated hole version')
    version=int(records[0][-1:])
    fields={1:FIELDS17,3:FIELDS19,4:FIELDS22}[version]
    headers={1:(HEADER17,),3:(HEADER18,HEADER19),4:(HEADER22,)}[version]
    width=len(fields)
    if version!=3:
        result.update(evidence=dict(method='CSV layout',record_columns=width,
                      headerless_pinned=digest==HEADERLESS_V4),source_schema_verified=False)
    block = None
    header = None
    offset = 0
    for number, raw in enumerate(data.splitlines(keepends=True), 1):
        raw_line = raw.rstrip(b'\r\n')
        byte_offset = offset
        offset += len(raw)
        try:
            text = raw_line.decode('gb18030')
            cells = next(csv.reader([text], strict=True))
        except (UnicodeError, csv.Error) as exc:
            raise HoleStrategyError('invalid encoded CSV at line %d' % number) from exc
        if not cells or all(not c.strip() for c in cells):
            continue
        first = cells[0]
        if first.startswith('#'):
            if first == '#策略名称':
                if block is None or header is not None:
                    raise HoleStrategyError('misplaced or repeated strategy header at line %d' % number)
                header = tuple([first[1:]] + cells[1:])
                if header not in headers:
                    raise HoleStrategyError('unsupported exact hole header at line %d' % number)
                block['header'] = dict(line=number, columns=list(header), column_count=len(header))
            continue
        if first.startswith('version='):
            if result['version'] is not None or _structural_cells(cells, 1, number, width) != ['version='+str(version)]:
                raise HoleStrategyError('invalid hole version declaration')
            result['version'] = version
            continue
        if result['version'] != version:
            raise HoleStrategyError('version required before data')
        if first.startswith('绑定刀库='):
            _structural_cells(cells, 1, number, width)
            if block is not None or result['bound_tool_library'] is not None:
                raise HoleStrategyError('misplaced or duplicate library binding')
            result['bound_tool_library'] = dict(raw=first.split('=', 1)[1], line=number)
            continue
        if first == '[MSHOLE]':
            block_fields = _structural_cells(cells, 3, number, width)
            if version==3 and block is not None and not block['row_lines']:
                raise HoleStrategyError('block has no strategy rows')
            family = _finite(block_fields[2], 'hole family')
            if family != int(family):
                raise HoleStrategyError('hole family must be an integer')
            block = dict(id='%s:%d' % (digest, number), name=block_fields[1], family=int(family),
                         source=dict(result['source'], line=number), segments=[], row_lines=[], header=None)
            result['blocks'].append(block)
            header = None
            continue
        if block is None:
            raise HoleStrategyError('hole data without block')
        if header is None and digest==HEADERLESS_V4 and len(cells)==width and any(cells[7:]):
            header=HEADER22
            block['header']=dict(line=None,columns=list(header),column_count=width,pinned_export=True)
        if header is None:
            segment = _structural_cells(cells, 7, number, width)
            values = [_finite(v, 'segment column %d' % i) for i, v in enumerate(segment[:5])]
            if any(v < 0 for v in values) or values[4] != int(values[4]):
                raise HoleStrategyError('invalid segment range/color')
            if any(hi > 0 and lo > hi for lo, hi in (values[:2], values[2:4])):
                raise HoleStrategyError('reversed segment range')
            block['segments'].append(dict(line=number, cells=segment,
                diameter_range=values[:2], depth_range=values[2:4], color=int(values[4]),
                attribute_title=segment[5], attribute_value=segment[6]))
            continue
        if len(cells) != width or (version!=3 and (not all(cells[:3]) or not cells[3].isdigit())):
            raise HoleStrategyError('strategy requires exactly %d cells at line %d, got %d' % (width,number,len(cells)))
        source = dict(result['source'], line=number, block_line=block['source']['line'],
                      header_line=block['header']['line'], byte_offset=byte_offset,
                      byte_length=len(raw_line), row_sha256=hashlib.sha256(raw_line).hexdigest())
        row = dict(id='%s:%d:%d' % (digest, block['source']['line'], number),
                   block_id=block['id'], source=source, raw_line=text, cells=cells,
                   declared_header=list(header),
                   fields=dict(zip(fields, cells)),
                   schema_status='recovered_v3_19' if version==3 else 'csv_v%d_%d'%(version,width), header_mismatch=len(header) != width,
                   source_schema_verified=version==3, runtime_schema_verified=False, native_verified=False,
                   field_sources={key: dict(index=i, strategy_memory_offset=hex(FIELD_OFFSETS[key]),
                                            reader_rva='0x1228C0') for i, key in enumerate(FIELDS19)} if version==3 else {k:dict(index=i,header=header[i]) for i,k in enumerate(fields)},
                   opaque_columns=[])
        result['rows'].append(row)
        block['row_lines'].append(number)
    if result['version'] != version or not result['blocks'] or not result['rows'] or (version==3 and any(not b['row_lines'] for b in result['blocks'])):
        raise HoleStrategyError('empty or incomplete hole table')
    for b in result['blocks']:
        b['recognition_status'] = 'missing_strategy_rows' if not b['row_lines'] else 'declared_segments' if b['segments'] else 'missing_segments_unknown'
    result['counts'] = dict(blocks=len(result['blocks']), rows=len(result['rows']),
                            blocks_without_segments=sum(not b['segments'] for b in result['blocks']))
    return result


def load_hole_table(path=SOURCE, *, interpretation_units, expected_sha256=None):
    path = Path(path).resolve()
    if expected_sha256 is None:
        expected_sha256 = {SOURCE.resolve(): SOURCE_SHA256, DECLARED_SOURCE.resolve(): DECLARED_SHA256}.get(path)
    return parse_selected_table(path.read_bytes(), source_path=str(path),
                           interpretation_units=interpretation_units, expected_sha256=expected_sha256)


def resolve_hole_fields(row, child=None, *, native_mode=None, source=None,
                        requested_fields=None, interpretation_units='mm'):
    """Resolve process12/13/14 source values; separately gate native write intents.

    ok means requested source values resolved. execution_ready means every
    requested intent maps to the original operation context, NOT native verified.
    native_mode: {operation_type:0x1c2|0xa8c, source:{...}, tool_valid:True,
                  api_family:'point_to_point'|'hole_milling',
                  cut_pattern: UF300 integer for milling depth}.
    Modern DRILLING/REAM needs a separate adapter. Legacy et0776 cycle storage
    is exposed as operation_updates, never substituted with UF342.
    """
    out = dict(schema=SCHEMA, ok=False, status='blocked', source=None, fields={},
               operation_updates=[], writes=[], errors=[], native_blockers=[],
               native_verified=False, execution_ready=False, source_identity_verified=False,
               source_schema_verified=True, original_semantics_complete=False,
               evidence=copy.deepcopy(EVIDENCE),
               unresolved=['geometry/start/depth references and actual feature attachment',
                           'modern drilling builder mapping and native readback',
                           'legacy et0136/et0746/et0776 cycle member semantics',
                           'conditional wall-stock/data-source writer side effects'],
               adapter_policy=dict(units='mm', feed_units='mm/min', source_units_proven=False,
                                   finite_requested_fields=True, milling_stocks_nonnegative=True,
                                   atomic_native_writes=True))
    try:
        if interpretation_units != 'mm' or not isinstance(row, dict):
            raise ValueError('metric parsed hole row required')
        cells = row.get('cells')
        if not isinstance(cells, list) or len(cells) != 19 or any(not isinstance(c, str) for c in cells):
            raise ValueError('exactly 19 string cells required')
        out['source'] = _source(row.get('source') if source is None else source, 'source')
        expected = dict(zip(FIELDS19, cells))
        if (row.get('fields') != expected or row.get('schema_status') != 'recovered_v3_19'
                or tuple(row.get('declared_header', ())) not in (HEADER18, HEADER19)):
            raise ValueError('FIELD_MAPPING_MISMATCH: recovered v3 row required')
        p = _number(expected['process_type'], 'process_type')
        if p != int(p) or int(p) not in CONSUMERS:
            raise ValueError('only recovered process12 drill /13 mill /14 ream supported')
        process = int(p)
        wanted = NUMERIC_FIELDS if requested_fields is None else tuple(requested_fields)
        if not wanted or len(set(wanted)) != len(wanted) or set(wanted) - set(NUMERIC_FIELDS):
            raise ValueError('requested_fields must be unique supported numeric fields')
        out.update(process_type=process, consumer_rva=CONSUMERS[process],
                   requested_fields=list(wanted), unapplied_fields=[k for k in FIELDS19 if k not in wanted])
        out['reference_inputs'] = {k: expected[k] for k in
            ('hole_segment', 'start_type', 'depth_type', 'top_offset', 'specified_depth', 'bottom_offset')}
        out['named_child_contract'] = dict(raw=expected['tool_parameters'],
            auto_process_name=AUTO_CHILD_NAMES[process], caller_supplied=True,
            original_fallbacks=['process name', 'strategy name', 'first available child'],
            adapter_fallback=False)
    except (ValueError, TypeError, OverflowError) as exc:
        out['errors'].append(dict(code='INVALID_ROW_OR_REQUEST', message=str(exc)))
        return out

    gates = dict(spindle_rpm=True, cut_feed=True, floor_stock=True,
                 depth_per_cut=process != 14, side_stock=process == 13)
    for key in wanted:
        f = dict(action='preserve', value=None, origin=None,
                 strategy_memory_offset=hex(FIELD_OFFSETS[key]))
        out['fields'][key] = f
        try:
            x = _number(expected[key], key)
            f.update(raw=expected[key], raw_number=x, strategy_value_after=x)
            if not gates[key]:
                f['rule'] = 'disabled_by_original_caller'
                continue
            offset = None
            if key in ('spindle_rpm', 'cut_feed'):
                f['consumer_rva'] = '0x143D00'
                if x <= -.999:
                    f['rule'] = 'at_or_below_minus_0_999_preserves'
                    continue
                if x <= 0:
                    offset = 0x28 if key == 'spindle_rpm' else 0x30
                f['rule'] = 'enabled_nonpositive_selects_child'
            elif key == 'depth_per_cut':
                f['consumer_rva'] = '0x1479F0'
                if abs(x + 2.) <= .01:
                    f['rule'] = 'abs_raw_plus_2_le_0_01_preserves'
                    continue
                if x < 0:
                    offset = 0x48
                f['rule'] = 'negative_selects_child48_then_positive_gate'
            else:
                f['consumer_rva'] = '0x1479F0'
                if x <= -188.:
                    f['rule'] = 'at_or_below_minus188_preserves'
                    continue
                if x < -88.:
                    offset = 0x50 if key == 'side_stock' else 0x58
                f['rule'] = 'minus188_lt_raw_lt_minus88_selects_child'
            value, origin = (x, dict(kind='strategy_literal')) if offset is None else _child_value(child, offset)
            f.update(value=value, origin=origin)
            if key == 'depth_per_cut':
                f['strategy_value_after'] = value
                if value <= 0:
                    if offset is not None:
                        raise ValueError('adapter rejects consumed nonpositive depth child')
                    continue
            if key in ('spindle_rpm', 'cut_feed') and value <= 0:
                raise ValueError('adapter requires positive consumed spindle/feed')
            if process == 13 and key in ('side_stock', 'floor_stock') and value < 0:
                raise ValueError('adapter rejects negative milling stock')
            f['action'] = 'write'
            f['unit'] = 'rpm' if key == 'spindle_rpm' else 'mm/min' if key == 'cut_feed' else 'mm'
            if key == 'floor_stock' and process in (12, 14):
                f['meaning'] = 'floor_stock_and_blind_hole_depth_offset'
                f['floor_uf_value_gate'] = value > -50.
                out['operation_updates'].append(dict(field=key, value=value,
                    enable_offset='0x22', value_offset='0x1e0',
                    source=copy.deepcopy(origin), preserved_after_copy=True))
            if key not in ('spindle_rpm', 'cut_feed'):
                final = {'depth_per_cut': (0x89, 0x498) if process == 12 else (0x2D, 0x240),
                         'side_stock': (0x21, 0x1D8),
                         'floor_stock': (0x8C, 0x4B0) if process in (12, 14) else (0x22, 0x1E0)}[key]
                out['operation_updates'].append(dict(field=key, value=value,
                    enable_offset=hex(final[0]), value_offset=hex(final[1]), source=copy.deepcopy(origin)))
        except (ValueError, TypeError, OverflowError) as exc:
            f['action'] = 'blocked'
            out['errors'].append(dict(field=key, code='UNRESOLVED_OR_UNSAFE_FIELD', message=str(exc)))
    if out['errors']:
        out['operation_updates'] = []
        return out
    out.update(ok=True, status='source_resolved')
    try:
        context = _source(native_mode, 'native_mode')
        _source(context.get('source'), 'native_mode.source')
        required_type = 0xA8C if process == 13 else 0x1C2
        if type(context.get('operation_type')) is not int or context['operation_type'] != required_type:
            raise ValueError('original operation type mismatch; modern drilling needs its own adapter')
        required_family = 'hole_milling' if process == 13 else 'point_to_point'
        if context.get('api_family') != required_family:
            raise ValueError('explicit api_family=%s required; operation type alone does not identify builder API' % required_family)
        out['native_mode'] = context
    except (ValueError, TypeError) as exc:
        out['native_blockers'].append(dict(code='NATIVE_CONTEXT_REQUIRED', message=str(exc)))
        return out
    proposed = []
    for key, f in out['fields'].items():
        if f['action'] != 'write':
            continue
        write = dict(field=key, value=f['value'], unit=f['unit'], source=copy.deepcopy(f['origin']))
        if key in ('spindle_rpm', 'cut_feed'):
            if context.get('tool_valid') is not True or not expected['tool_name'] or expected['tool_name'].lower() == 'none':
                out['native_blockers'].append(dict(field=key, code='BOUND_VALID_TOOL_REQUIRED'))
            write.update(kind='builder_value', target='FeedsBuilder.' +
                         ('SpindleRpmBuilder.Value' if key == 'spindle_rpm' else 'FeedCutBuilder.Value'))
        elif process == 12 and key == 'depth_per_cut':
            out['native_blockers'].append(dict(field=key, code='LEGACY_CYCLE_ADAPTER_REQUIRED',
                operation_value_offset='0x498', cycle_type_parameter=850,
                source_cycle_branches=[1, 6, 7, 8],
                reason='et0136/et0746/et0776 private cycle fields; no modern or UF342 substitution'))
            continue
        elif process in (12, 14) and key == 'floor_stock':
            if f['floor_uf_value_gate']:
                proposed.append(dict(write, kind='uf_double', parameter=264,
                    preceding_writer_effect=dict(kind='uf_int', parameter=346, value=0,
                                                  later_operation_field_override_unknown=True)))
            write.update(kind='builder_value', target='PointToPointBuilder.DepthOffsetBlindHole')
        elif key == 'depth_per_cut':
            pattern = context.get('cut_pattern')
            if type(pattern) is not int:
                out['native_blockers'].append(dict(field=key, code='FRESH_UF300_REQUIRED'))
                continue
            write.update(kind='uf_double', parameter=7245 if pattern == 16 else 7451,
                         mode_parameter=300, mode_value=pattern)
            if pattern != 16:
                write['preceding_writer_effect'] = dict(kind='uf_int', parameter=7450, value=0)
        else:
            write.update(kind='uf_double', parameter=265 if key == 'side_stock' else 264)
            if key == 'floor_stock':
                write['preceding_writer_effect'] = dict(kind='uf_int', parameter=346, value=0,
                                                       later_operation_field_override_unknown=True)
        proposed.append(write)
    if not out['native_blockers']:
        out.update(execution_ready=True, status='requested_field_intents_ready', writes=proposed)
    return out
