"""Opt-in captured child selection, with no IO, NX, tool choice or new strategy.

select_child(children, wanted_label=..., initial_output=..., policy=SOURCE_POLICY)
replays C5810 including its existing output state. resolve_frame_child(row,
tool_record, policy=SOURCE_POLICY, source={...}) replays proved frame callers of
1D9E20. `row` is an original reader row (fields/name/process_type/tool_parameters).
Tool records/children use ms_tool_library_reader's original shape. No dimensions,
units or numeric slot meanings are inferred. The original child stays unchanged;
runtime label normalization is returned separately. `selection_ready` requires a
new copy from this vector, not merely preserved prior output.

initial_output uses {label, code, numeric_raw_hex, original_child, child_index};
only label is required, numeric state may remain unknown (None). Frame's initial
label must equal row.tool_parameters: these occupy the same source memory slot.
Default initial_output retains that input label and unknown numeric state.

source is caller provenance, retained/sealed but NOT authenticated by this pure
module. Parent binds fresh CSV/library/module SHA and native context separately.
assert_current(receipt, **fresh_arguments) replays all input/state/provenance.
Unknown frame dispatchers stay unknown. No hole-to-frame name inference: the
frame assembly at1D9FF2 itself calls73D00. In the original default row406/422,
501 maps to empty, '平面倒角' misses both C3 labels, so first child is '点孔'.
"""
import copy
import hashlib
import json

VERSION = '0.1.0'
SOURCE_POLICY = 'captured_source_child_v1'
SCHEMA = 'xc.source_child.v1'
_MARKER = bytes.fromhex('7bd7d4b6af')  # Five bytes: {自动 (no closing brace).
_TYPE_LABELS = {101: '开粗', 102: '中光曲面', 103: '中光平面', 112: '中光侧面',
                104: '光曲面', 105: '光平面', 106: '光侧面', 107: '钻孔'}
_PROCESS_LABELS = dict(zip(range(11, 32), (
    '打点', '钻孔', '铣孔', '铰孔', '攻牙', '铣牙', '钻倒角', '铣倒角', '镗孔',
    '面铣选底', '2D仅底面', '2D恒定', '型腔粗', '等高粗', '型腔光底', '等高精',
    '钻埋头', '特征钻孔', '底壁铣选底面', '底壁铣选壁', '埋头倒角')))

# These dispatcher-to-setup calls were read from saved instructions, not inferred
# from matching operation names. Other source process types remain unqualified.
FRAME_CALLERS = {
    101: dict(entry='1ED3C0', setup_call='1ED528', range=[0x1ed3c0, 0x1edd54],
              sha256='c2c6561e1556a3bfbc23023900897e4cd107369b62ebdacbccff61b66ae0608b',
              condition='nonempty shape vector; created operation reader type0x105; setup reached'),
    103: dict(entry='1EEDE0', setup_call='1EEF64', range=[0x1eede0, 0x1ef721],
              sha256='970a3b17015e5ebed8d177dedc1a2d505a85f3501d0e15eb0f6ea50ce4910b88',
              condition='nonempty shape vector; created operation reader type0x6E; setup reached'),
    602: dict(entry='1E8CC0', setup_call='1E8E13', range=[0x1e8cc0, 0x1e9092],
              sha256='c639e2188fcc500fdcf2d6550c8f8c96fe6b66afdf4bbe7981dc9e1510648a1f',
              condition='valid owner/context; created operation reader type0x107; setup reached'),
    202: dict(entry='1DBDB0', setup_call='1DBFE0', range=[0x1dbdb0, 0x1dca71],
              sha256='cf6bac4db3480d1d043fed723a708005057f0cfcd53d2abfbdc1083d6ba01450'),
    301: dict(entry='1DF820', setup_call='1DF993', range=[0x1df820, 0x1e02c4],
              sha256='e5e37826d1ddd755c5fba6b69ca9ba1c413c000813ad7bc43f5c4b1942f9ff0e'),
    303: dict(entry='1E0CA0', setup_call='1E0E17', range=[0x1e0ca0, 0x1e17c4],
              sha256='0657dceb3444850cd3050c138130d54924e5164b8d836bb5e7991df3d26f865b'),
    501: dict(entry='1E1FF0', setup_call='1E21B6', range=[0x1e1ff0, 0x1e34c4],
              sha256='4e599fed47ccaa6fea9e479c7a1e73981ee9aa9bf7dc3f9700f515b1131564df',
              condition='nonempty feature vector; created operation record type0x6E; setup branch reached'),
}

EVIDENCE = {
    'capture': dict(path='research/phase2/runtime/recovery/block-text-1000.bin',
        sha256='c7cfc4da51ef67684b6616a673b32d7a661d8b5584d58043911e317b7798cb5c',
        base='0x7ffb2d590000', block_start_rva='0x1000',
        limitation='historical captured runtime bytes; no official source authentication'),
    'selector': dict(path='research/phase23_strategy/hole_ui_priority/auto_child/evidence.json',
        sha256='9e8937e52355f35c035e8a32b359b44102126f1aec9dcca635dadf50a473f584',
        functions=['C5810', 'C5A50', '71E40', '53210', '18D50', '186B0'],
        process_map='073D00.structured.json: 1036 code + 84 jump-table bytes, not linear table disassembly'),
    'library_owner': dict(path='research/phase23_strategy/hole_ui_priority/owner_library_chain.json',
        sha256='29a9e1b9b1580363a69ea4e6c4b005337266a96115b9cffe92dd1eb9ea57f7ff'),
    'tool_binding': dict(range=[0x1d4210, 0x1d4966],
        sha256='16ccebd2194a66c64cec6a7328fa78701480c2b3f89218cffa52dde4508b6174',
        path='research/phase2/runtime/recovery/phase3/frame_strategy_prepare_1D4210.c',
        rule='named tool search in owner+2F8; selected record copied to row+98, not child selection'),
    'tool_copy': dict(range=[0xb9090, 0xb96a4],
        sha256='6012533e594cb9c0ff342ea13077aa7fb0c013e1148303a8590699bd00685230',
        path='research/phase2/runtime/recovery/phase3/continuation01/tool_copy_B9090.c',
        child_vector='B9659/B9660 pass source/destination+438 to vector copierC4250'),
    'frame_setup': dict(path='research/phase2/runtime/recovery/phase3/continuation01/frame_operation_setup_1D9E20.c',
        range=[0x1d9e20, 0x1da816],
        sha256='2d816415d94854264df6157c1d855d21190a8283ed2295322eff9cbf939be3a6',
        calls=dict(explicit='1D9FCF', process_map='1D9FF2', process='1DA04C',
                   strategy_name='1DA0AB', final_first_copy='1DA0FE'),
        memory=dict(tool='row+98', children='row+4D0/+4D8', output='row+500',
                    input_and_output_label='row+508', process='row+30', strategy_name='row+10')),
    'instruction_windows': {
        '1DB052': '3df501000075154883c2084803d34c8d4597e8876f0000',
        '1E21A7': '4c8d87f80200004c8bce498bd48bcbe8657cffff',
        '1D9FB6': '4c8d8e00050000488d8e98000000c6442420014c8d458033d2e83cb8eeff',
        '1D9FEB': '8b5630488d4da0e8099de9ff',
        '1DA033': '4c8d8e00050000488d8e98000000c6442420004c8d458033d2e8bfb7eeff',
        '1DA092': '4c8d8e00050000488d8e98000000c6442420014c8d458033d2e860b7eeff',
        '1DA0F0': '488d8e00050000488b96d0040000e84db9eeff',
    },
    'usage_path': {
        'dialog': 'D:/MS_NXTOOLS/Application/dlxs/MSPartAutoCamSelect.dlx',
        'dialog_sha256': 'f1fd31a4366f4353529c411fd3baed28fa9e12598dfe7740def6d20dd2ad892d',
        'bindings': 'research/ui_reuse_v1/parameter_bindings.md',
        'reader': 'research/ui_reuse_v1/select_read_validate_C051D0.annotated.c',
        'reader_sha256': 'c799cd3df9c857385384c9057e807c5f739348b86de9f48dea353ed1eaa3fca2',
        'controls': [
            dict(id='selectionPart', read='C051D0 SelectedObjects/89870', target='owner+40'),
            dict(id='toggleMachFrame', label='加工框', slot='153B608', read='C051D0 bool/8B180'),
            dict(id='enumUserFrameTemplName', slot='153B5F8', read='C051D0 string/86700', target='owner+3F8'),
            dict(id='buttonUserFrameTemplName', slot='153B400', read='C051D0 alternate string/8BBE0', target='owner+3F8'),
            dict(id='enumToolmagazineNames', label='刀库', slot='153B588', read='C051D0 string/86700', target='owner+390')],
        'conditions': 'enumDirType==0; frame enum vs button selected by global153B0EC',
        'chain': ['C051D0 UI -> selected frame table / main library',
                  'BC13D0/1467B0 -> owner+2F8 catalog; piece+2A8 override is a separate choice',
                  '1C3F50 CSV reader -> source501 row name/tool/parameters',
                  '1D4210 -> B9090: selected tool copied to row+98 including child vector',
                  '1DA820 dispatch501 at1DB052/1DB064 -> 1E1FF0',
                  '1E21B6 -> 1D9E20 -> C5810/C5A50',
                  '1E2F9D passes selected row+500 child to206AE0 at1E2FB9'],
        'unknown': 'Complete interactive editing history and unreviewed frame dispatchers are not reconstructed.'},
}


class SourceChildError(ValueError):
    pass


def _require(value, message):
    if not value:
        raise SourceChildError(message)


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def _json_copy(value):
    try:
        _digest(value)
    except (ValueError, TypeError) as exc:
        raise SourceChildError('FINITE_JSON_PROVENANCE_REQUIRED') from exc
    return copy.deepcopy(value)


def _bytes(value):
    _require(type(value) in (str, bytes), 'GB18030_LABEL_REQUIRED')
    try:
        raw = value.encode('gb18030') if type(value) is str else value
        raw.decode('gb18030', errors='strict')
        return raw
    except UnicodeError as exc:
        raise SourceChildError('INVALID_GB18030_LABEL') from exc


def _hex(value, length=None):
    _require(type(value) is str and len(value) % 2 == 0 and
             all(c in '0123456789abcdefABCDEF' for c in value), 'INVALID_RAW_HEX')
    raw = bytes.fromhex(value)
    _require(length is None or len(raw) == length, 'CHILD_NUMERIC_MUST_BE_76_BYTES')
    return raw


def _int(value):
    _require(type(value) is int and -(2**31) <= value < 2**31, 'INT32_REQUIRED')
    return value


def _prepare(children):
    _require(type(children) is list, 'ORDERED_CHILD_LIST_REQUIRED')
    work = []
    seen = set()
    for index, child in enumerate(children):
        _require(type(child) is dict, 'PARSED_CHILD_REQUIRED')
        original = _json_copy(child)
        try:
            offset = child['offset']; numeric_offset = child['numeric_offset']
            code = _int(child['code']['value']); label = child['label']
            raw = _hex(label['raw_hex']); numeric = _hex(child['numeric_raw_hex'], 76)
            _require(raw.decode('gb18030') == label['value'], 'LABEL_BYTES_CONFLICT')
            _require(type(offset) is int and offset >= 0 and offset not in seen,
                     'UNIQUE_CHILD_OFFSET_REQUIRED')
            _require(child['code']['offset'] == offset and label['offset'] == offset + 4 and
                     type(numeric_offset) is int and numeric_offset == offset + 5 + len(raw) and
                     label['byte_length'] == len(raw) and child['end_offset'] == numeric_offset + 76,
                     'CHILD_BYTE_LAYOUT_CONFLICT')
        except (KeyError, UnicodeError, TypeError) as exc:
            raise SourceChildError('PARSED_CHILD_REQUIRED') from exc
        seen.add(offset)
        work.append(dict(index=index, original=original, code=code, label_raw=raw,
                         numeric_sha256=hashlib.sha256(numeric).hexdigest()))
    return work


def _state(initial_output, default_label=b''):
    value = dict(label=default_label.decode('gb18030'), code=None,
                 numeric_raw_hex=None, original_child=None, child_index=None)
    if initial_output is not None:
        _require(type(initial_output) is dict and 'label' in initial_output and
                 not set(initial_output) - set(value) - {'label_raw_hex'}, 'INVALID_OUTPUT_STATE')
        value.update(_json_copy(initial_output))
    raw = _bytes(value['label']) if 'label_raw_hex' not in value else _hex(value['label_raw_hex'])
    _require(raw.decode('gb18030') == value['label'], 'OUTPUT_LABEL_BYTES_CONFLICT')
    if value['code'] is not None:
        _int(value['code'])
    if value['numeric_raw_hex'] is not None:
        _hex(value['numeric_raw_hex'], 76)
    if value['original_child'] is not None:
        child = _prepare([value['original_child']])[0]
        _require(value['numeric_raw_hex'] == child['original']['numeric_raw_hex'] and
                 value['code'] == child['code'], 'OUTPUT_CHILD_BYTES_CONFLICT')
    _require(value['child_index'] is None or type(value['child_index']) is int and value['child_index'] >= 0,
             'INVALID_OUTPUT_CHILD_INDEX')
    value['label_raw_hex'] = raw.hex()
    return value


def _copy_child(candidate, output, trace, stage, reason):
    original = candidate['original']
    output.update(label=candidate['label_raw'].decode('gb18030'),
        label_raw_hex=candidate['label_raw'].hex(), code=candidate['code'],
        numeric_raw_hex=original['numeric_raw_hex'], original_child=copy.deepcopy(original),
        child_index=candidate['index'])
    trace.append(dict(stage=stage, event='copy_child', reason=reason, index=candidate['index'],
                      offset=original['offset'], payload_sha256=candidate['numeric_sha256']))


def _run(work, wanted, type_hint, allow_first, output, trace, stage):
    trace.append(dict(stage=stage, event='call_C5810', wanted=wanted.decode('gb18030'),
        wanted_raw_hex=wanted.hex(), type_hint=type_hint, allow_first=allow_first,
        initial_output=copy.deepcopy(output)))
    if type_hint > 0 and not wanted:
        wanted = _TYPE_LABELS.get(type_hint, '').encode('gb18030')
        trace.append(dict(stage=stage, event='normalize_request_71E40', label=wanted.decode('gb18030')))
        if not wanted:
            trace.append(dict(stage=stage, event='unknown_type_early_return', temporary_wanted_cleared=True))
            return
    for child in work:
        if not child['label_raw']:
            child['label_raw'] = _TYPE_LABELS.get(child['code'], '').encode('gb18030')
            trace.append(dict(stage=stage, event='normalize_child_71E40', index=child['index'],
                              effective_label=child['label_raw'].decode('gb18030')))
        equal = bool(child['label_raw']) and child['label_raw'] == wanted
        trace.append(dict(stage=stage, event='compare', index=child['index'], equal=equal))
        if equal:
            _copy_child(child, output, trace, stage, 'first_exact_match')
            break
    if not output['label_raw_hex'] and allow_first and work:
        _copy_child(work[0], output, trace, stage, 'empty_output_first_child')
    trace.append(dict(stage=stage, event='return_C5810', output_label=output['label'],
                      temporary_wanted_cleared=True))


def _finish(api, inputs, work, output, trace, errors=None, caller=None):
    errors = errors or []
    copied = any(t['event'] == 'copy_child' for t in trace)
    result = dict(schema=SCHEMA, version=VERSION, policy=SOURCE_POLICY, api=api,
        input_sha256=_digest(inputs), source=_json_copy(inputs['source']),
        ok=not errors, errors=errors, selection_ready=copied and not errors,
        status='unknown' if errors else 'selected' if copied else 'output_preserved',
        selected=copy.deepcopy(output['original_child']), selected_index=output['child_index'],
        effective_label=output['label'], runtime_output=copy.deepcopy(output),
        payload_sha256=(hashlib.sha256(_hex(output['numeric_raw_hex'], 76)).hexdigest()
                        if output['numeric_raw_hex'] is not None else None),
        effective_children=[dict(index=c['index'], original=copy.deepcopy(c['original']),
            effective_label=c['label_raw'].decode('gb18030'), effective_label_raw_hex=c['label_raw'].hex()) for c in work],
        trace=trace, caller=caller, evidence=copy.deepcopy(EVIDENCE),
        provenance_verified=False, native_verified=False, production=False,
        source_units=None, numeric_semantics_interpreted=False)
    result['result_sha256'] = _digest(result)
    return result


def _opt_in(policy):
    _require(policy == SOURCE_POLICY, 'SOURCE_POLICY_OPT_IN_REQUIRED')


def select_child(children, *, wanted_label, type_hint=0, allow_first=False,
                 initial_output=None, policy=None, source=None):
    """Replay exactly one C5810 call. Original children and output never mutate."""
    _opt_in(policy)
    _int(type_hint)
    _require(type(allow_first) is bool, 'BOOLEAN_ALLOW_FIRST_REQUIRED')
    work = _prepare(children); output = _state(initial_output); wanted = _bytes(wanted_label)
    inputs = dict(children=children, wanted_raw_hex=wanted.hex(), type_hint=type_hint,
                  allow_first=allow_first, initial_output=output, source=source)
    inputs = _json_copy(inputs)
    trace = []
    _run(work, wanted, type_hint, allow_first, output, trace, 'C5810')
    return _finish('select_child', inputs, work, output, trace)


def resolve_frame_child(row, tool_record, *, policy=None, source=None, initial_output=None):
    """Replay actual frame1D9E20 selection after original tool binding, not tool search.

    Only recorded caller entries in FRAME_CALLERS are qualified. Unknown entry,
    unmatched tool binding or ambiguous tool-disabled normalization returns a
    diagnostic; no guessed caller mapping or alternate tool is selected.
    """
    _opt_in(policy)
    _require(type(row) is dict and type(tool_record) is dict, 'ROW_AND_TOOL_REQUIRED')
    try:
        f = row['fields']; raw_process = f['process_type']
        _require(type(raw_process) in (str, int) and not isinstance(raw_process, bool), 'INT32_PROCESS_REQUIRED')
        process = int(raw_process)
        if type(raw_process) is str:
            _require(str(process) == raw_process, 'CANONICAL_PROCESS_REQUIRED')
        _int(process)
        parameters = _bytes(f['tool_parameters']); strategy_name = _bytes(f['name'])
        tool_name = _bytes(f['tool_name']); bound_name = _bytes(tool_record['name']['value'])
        work = _prepare(tool_record['children'])
    except (KeyError, TypeError, ValueError) as exc:
        raise SourceChildError('INVALID_SOURCE_ROW_OR_TOOL: '+str(exc)) from exc
    output = _state(initial_output, parameters)
    _require(bytes.fromhex(output['label_raw_hex']) == parameters, 'ROW_OUTPUT_LABEL_ALIAS_CONFLICT')
    inputs = _json_copy(dict(row=row, tool_record=tool_record, initial_output=output, source=source))
    trace = []; errors = []
    if process not in FRAME_CALLERS:
        errors.append(dict(code='FRAME_CALLER_UNPROVEN', process_type=process))
    if not tool_name or tool_name == b'none':
        trace.append(dict(event='tool_disabled_return', stage='1D9E20'))
    elif tool_name != bound_name:
        errors.append(dict(code='BOUND_TOOL_NAME_DIFFERS',
                           detail='tool search/macros and existing NX object fallback belong to upstream binding'))
    elif tool_name.lower() == b'none':
        errors.append(dict(code='TOOL_DISABLED_NORMALIZATION_UNPROVEN'))
    elif not errors:
        if parameters and _MARKER not in parameters:
            _run(work, parameters, 0, True, output, trace, '1D9FCF:explicit')
        else:
            output.update(label='', label_raw_hex='')  # Numeric/code state is NOT cleared.
            process_label = _PROCESS_LABELS.get(process, '').encode('gb18030')
            trace.append(dict(stage='1D9FF2', event='process_label_73D00',
                process_type=process, label=process_label.decode('gb18030'),
                trigger='empty' if not parameters else 'substring',
                marker_byte_index=parameters.find(_MARKER)))
            if process_label:
                _run(work, process_label, 0, False, output, trace, '1DA04C:process')
            if not output['label_raw_hex']:
                _run(work, strategy_name, 0, True, output, trace, '1DA0AB:strategy_name')
        if not output['label_raw_hex'] and work:
            _copy_child(work[0], output, trace, '1DA0FE:final', 'empty_output_final_first_child')
    return _finish('resolve_frame_child', inputs, work, output, trace, errors,
                   copy.deepcopy(FRAME_CALLERS.get(process)))


def assert_current(receipt, **fresh_arguments):
    """Reject changed source, order, output state, policy, provenance or receipt."""
    _require(type(receipt) is dict and receipt.get('schema') == SCHEMA, 'INVALID_RECEIPT')
    saved = copy.deepcopy(receipt); identity = saved.pop('result_sha256', None)
    _require(identity == _digest(saved), 'RECEIPT_MODIFIED')
    api = {'select_child': select_child, 'resolve_frame_child': resolve_frame_child}.get(receipt.get('api'))
    _require(api is not None, 'UNKNOWN_REPLAY_API')
    fresh = api(**fresh_arguments)
    _require(fresh == receipt, 'SOURCE_CHILD_CHANGED')
    return fresh
