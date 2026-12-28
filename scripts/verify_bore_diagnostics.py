"""Inspect a raw stages.json failure, or precheck the next isolated bore probe. No NX calls."""
import argparse
import ast
from collections import Counter
import json
import math
from pathlib import Path
import re

import verify_bore_trial_inputs as inputs
from verify_trial_parameters import _diagnostic, _finite, _require, _same, _unique

# Exact reviewed artifact. Never import an installation, journal or candidate checkout.
R12 = 'e014c4cb861e46e749f8e28a2b4308eb1445651eb27749ac0d647e4cbb39d5a0'
_ENUM = ('AskRequiredParams', 'AskInheritedParams')
_PHASES = ('initial', 'recalculate', 'write_UF4003', 'write_UF4004', 'post_commit')
_TAIL = re.compile(r'^(?:WorkbenchBoreFeedProof\.)?ParameterIssue: 孔铣名义值试算 · (.+)$')


def _boundary():
    return dict(simulation_only=True, production_release=False, nx_started=False,
                native_verified=False, software_authorized=False, sync_authorized=False)


def _int(value):
    return type(value) is int and value >= 0


def _text(value):
    return type(value) is str and bool(value.strip())


def _positions(d):
    """Validate R12's zero-based, active-prefix positions without rebuilding a raw UF buffer."""
    code, source = d['code'], d['source']
    n, size = d['count'], d['length']
    _require(_int(n) and _int(size) and 0 < n <= size, '有效索引数与缓冲区长度不符')
    if source in _ENUM:
        _require(d['count_type'] == 'int' and _text(d['buffer_type']) and
                 (n == size if source == _ENUM[0] else size <= 1200), '枚举类型或长度不符')
    else:
        _require(source == 'native' and n == size, '证据行来源或长度不符')
    dup, bad, types = d['duplicates'], d['non_integer'], d['types']
    _require(type(dup) is dict and type(bad) is list and type(types) is dict and (bad or dup)
             and _int(d['unique_ints']) and all(_text(k) and _int(v) and v > 0 for k, v in types.items())
             and sum(types.values()) == n, '清单缺少位置、类型或计数')
    occupied, nonintegers = set(), Counter()
    last = -1
    for i, kind in bad:
        _require(_int(i) and last < i < n and _text(kind) and kind != 'int', '非整数索引位置或类型异常')
        nonintegers[kind] += 1
        occupied.add(i)
        last = i
    integer_count = n-len(bad)
    if integer_count:
        nonintegers['int'] = integer_count
    _same(dict(nonintegers), types, '有效元素类型统计')
    for k, positions in dup.items():
        _require(str(int(k)) == k and type(positions) is list and len(positions) >= 2, '缺少重复索引或位置')
        last = -1
        for i in positions:
            _require(_int(i) and last < i < n and i not in occupied, '重复位置冲突、乱序或越界')
            occupied.add(i)
            last = i
    _same(d['unique_ints'], integer_count-sum(len(v)-1 for v in dup.values()), '唯一整数索引数')
    if source in _ENUM:
        _require('conflicts' not in d and 'uf_types' not in d, '枚举不能报告实参冲突')
        _same(d['expected_uf_types'], {k: inputs.bore._TYPES.get(int(k)) for k in dup}, '预期类型')
        expected = 'non_integer_index' if bad else 'duplicate_enumeration'
    else:
        kinds, conflicts = d['uf_types'], d['conflicts']
        _require(type(kinds) is dict and kinds.keys() == dup.keys() and type(conflicts) is list
                 and all(type(k) is int and str(k) in dup for k in conflicts)
                 and len(set(conflicts)) == len(conflicts), '重复回读行与冲突索引不符')
        for k, rows in kinds.items():
            _require(type(rows) is list and len(rows) == len(dup[k]) and all(_int(x) for x in rows)
                     and (len(set(rows)) == 1 or int(k) in conflicts), '回读类型列表与重复位置不符')
        expected = 'conflicting_readback' if conflicts else 'non_integer_index' if bad else 'duplicate_readback'
    _same(code, expected, '清单诊断分型')


def _validate(d):
    code, source = d['code'], d['source']
    _require(_text(d['operation']) and _text(source) and _text(code), '缺工序或异常来源')
    if code in ('non_integer_index', 'duplicate_enumeration', 'duplicate_readback', 'conflicting_readback'):
        _positions(d)
    elif code in ('invalid_pair', 'invalid_count_or_buffer'):
        _require(source in _ENUM, '无效清单来源')
        if code == 'invalid_pair':
            _require(_text(d['pair_type']), '未记录返回类型')
        else:
            _require(_text(d['count_type']) and _text(d['buffer_type']) and
                     (d['length'] is None or _int(d['length'])) and
                     (type(d['count']) is int if d['count_type'] == 'int' else d['count'] is None), '缺少清单形状')
    elif code == 'uf_type_conflict':
        index = d['index']
        _require(source == 'AskParamAttributes' and type(index) is int and index in inputs.bore._TYPES
                 and d['actual'] != str(d['expected']) and _text(d['actual_type']), '原生类型冲突缺依据')
        _same(d['expected'], inputs.bore._TYPES[index], '受控 UF 类型')
    elif code == 'driver_conflict':
        _require(source in _PHASES, '驱动阶段异常')
        if 'index' in d:
            _require(type(d['index']) is int and d['index'] in (17, 4005)
                     and all(inputs.bore.finite_number(d[k]) and d[k] > 0 for k in ('actual', 'inherited', 'planned'))
                     and not d['actual'] == d['inherited'] == d['planned'], '驱动冲突无差异')
        else:
            _require(type(d['tool_changed']) is bool and type(d['changed']) is list and type(d['indices']) is list
                     and all(_text(k) for k in d['changed']) and all(_int(i) for i in d['indices'])
                     and (d['changed'] or d['tool_changed']), '驱动变更缺依据')
    else:
        phases = {'write_conflict': ('write_UF4003', 'write_UF4004', 'before_commit'),
                  'nominal_conflict': ('recalculate', 'post_commit'),
                  'builder_uf_conflict': ('initial', 'post_commit'), 'persistence_conflict': ('post_commit',)}
        _require(code in phases and source in phases[code] and type(d['index']) is int
                 and d['index'] in inputs.bore._NOMINAL and 'duplicates' not in d, '未知分型、阶段或名义索引')
        a, b = d['actual'], d['expected']
        _require(all(inputs.bore.finite_number(v) and v > 0 for v in (a, b)) and a != b, '缺少名义实参差异')
        if code in ('write_conflict', 'nominal_conflict'):
            _require(not math.isclose(a, b, rel_tol=1.e-12, abs_tol=1.e-10), '名义量未超原门限')
            if code == 'nominal_conflict' or (source.startswith('write_UF') and source != 'write_UF%d' % d['index']):
                _require(inputs.bore.finite_number(d['before']) and d['before'] > 0 and d['before'] != a,
                         '重算或连带变更缺少原值')
        else:
            _require(d['actual_type'] == type(a).__name__ and d['expected_type'] == type(b).__name__,
                     '名义量类型记录不符')
    return code


def _decode(raw):
    """Only the terminal exception is authoritative. Keep the full supplied string intact."""
    _require(_text(raw), '缺原始异常文本')
    final = raw.rstrip('\r\n').splitlines()[-1]
    match = _TAIL.fullmatch(final)
    if not match:
        _require('ParameterIssue:' not in final, '参数异常截断或非冻结格式')
        return None
    return json.loads(match[1], object_pairs_hook=_unique, parse_float=_finite, parse_constant=_finite)


def _failure(feature, raw, steps):
    out = dict(feature=feature, raw_failure=raw, classification='untyped', operation_bound=False,
               position_base=0, reconstructed_indices=False, raw_indices=None)
    try:
        _require(_text(feature), '缺少特征')
        if type(raw) is dict:
            # Allow an explicit wrapper retaining the original traceback and diagnostic.
            trace = _decode(raw['traceback'])
            _require(trace is not None, '原始异常未分型，不能用附加字段补证')
            _same(raw['diagnostic'], trace, '附加诊断与原始异常')
        else:
            trace = _decode(raw)
        if trace is None:
            return out
        out['diagnostic'] = trace
        code = _validate(trace)
        if trace['source'] in _ENUM and 'raw_indices' in trace:
            # A future explicit attachment must agree with every index position.
            # Frozen R12 reports positions only. Never synthesize its missing list.
            items = trace['raw_indices']
            _require(type(items) is list and len(items) == trace['length'], '原始索引数组长度不符')
            out['raw_indices'] = items
            if code in ('duplicate_enumeration', 'non_integer_index'):
                actual, active = {}, items[:trace['count']]
                for i, key in enumerate(active):
                    if type(key) is int:
                        actual.setdefault(str(key), []).append(i)
                _same({k: positions for k, positions in actual.items() if len(positions) > 1},
                      trace['duplicates'], '原始重复索引位置')
                _same([[i, type(k).__name__] for i, k in enumerate(active) if type(k) is not int],
                      trace['non_integer'], '原始非整数位置')
        matches = [i for i, ev in enumerate(steps)
                   if ev.get('feature') == feature and ev.get('name') == trace['operation']]
        _require(len(matches) == 1, '诊断工序与特征无法唯一关联')
        index, = matches
        _require(steps[index]['rolled_back'] is True and steps[index]['retained'] is False, '回退状态冲突')
        out.update(classification=code, step_index=index, operation_bound=True)
        if trace['source'] in ('write_UF4003', 'write_UF4004'):
            out['write_target'] = int(trace['source'][8:])
        if 'index' in trace:
            out['observed_index'] = trace['index']
    except inputs._ERRORS as exc:
        out.update(classification='invalid', reason=str(exc)[:320])
    return out


def inspect(path, *, expected_sha256=None):
    out = dict(_boundary(), state='invalid', failures=[])
    try:
        path = Path(path).absolute()
        _require(path.name == 'stages.json', '需要原始 stages.json')
        stages, sha = _diagnostic(path)
        out['stages_sha256'] = sha
        _require(expected_sha256 is None or sha == expected_sha256, '指定阶段摘要不符', 'digest_mismatch')
        csv = stages['csv_frame']
        _require(stages['production_release'] is csv['production_release'] is False
                 and type(csv['steps']) is list and all(type(ev) is dict for ev in csv['steps']), '不适用的阶段回执')
        failures = csv.get('failures', {})
        _require(type(failures) is dict, '异常清单类型错误')
        rows = [dict(_failure(k, v, csv['steps']), failure_index=i)
                for i, (k, v) in enumerate(failures.items())]
        counts = dict(Counter(row['classification'] for row in rows))
        out.update(failures=rows, counts=counts, state='no_failure_record' if not rows else
                   'invalid' if 'invalid' in counts else 'untyped' if 'untyped' in counts else 'failure_observed')
    except inputs._ERRORS as exc:
        out.update(state=getattr(exc, 'state', 'invalid'), reason=str(exc)[:320])
    return out


def _capture(frame):
    """Describe the static error sink. No claims about execution or unreviewed handlers."""
    tree = ast.parse(frame)
    fn, = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'append']
    target = ast.parse("report.setdefault('failures', {})[r['feature_id']] = None").body[0].targets[0]
    hits = [node for node in ast.walk(fn) if isinstance(node, ast.Assign) and len(node.targets) == 1
            and ast.dump(node.targets[0]) == ast.dump(target)]
    if len(hits) != 1:
        return dict(mode='unreviewed', untruncated=False)
    sink = hits[0].value
    call = ast.parse('traceback.format_exc()', mode='eval').body
    if ast.dump(sink) == ast.dump(call):
        return dict(mode='full_trace', untruncated=True, line=hits[0].lineno)
    if isinstance(sink, ast.Subscript) and ast.dump(sink.value) == ast.dump(call):
        return dict(mode='trace_slice', untruncated=False, line=hits[0].lineno, selection=ast.unparse(sink.slice))
    return dict(mode='unreviewed', untruncated=False, line=hits[0].lineno)


def _entry(project, entry):
    raw, sha = inputs._file(project / 'src/WorkbenchBoreFeedProof.py')
    _same(sha, entry['hooks']['WorkbenchBoreFeedProof'], 'R10 已审入口')
    tree = ast.parse(raw)
    inputs._chain(tree, '_native', 'required=_ids(api.AskRequiredParams(tag),operation=operation)',
                  'inherited=_ids(api.AskInheritedParams(tag),True,operation=operation)')
    inputs._chain(tree, '_snapshot', "raw,inherited,required=_native(api,op.Tag,q['name'])")
    inputs._chain(tree, '_native_digest', "_check_readback(native, op['id'])")
    frame, frame_hash = inputs._file(project / 'src/WorkbenchCsvFrame.py')
    original, original_hash = inputs._file(project / 'src/WorkbenchOriginal.py')
    _same(original_hash, entry['hooks']['WorkbenchOriginal'], '原表异常摘要入口')
    original_ast = ast.parse(original)
    brief = [n for n in original_ast.body if isinstance(n, ast.FunctionDef) and n.name == '_check_frame_failures']
    summary_call = any(isinstance(n, ast.Call) and ast.unparse(n) == '_check_frame_failures(result)'
                       for n in ast.walk(original_ast))
    capture = _capture(frame)
    capture['summary_hook_present'] = len(brief) == 1 and summary_call
    return dict(r10_ast_compatible=True, proof_sha256=sha, proof_frozen=sha == R12,
                frame_sha256=frame_hash, error_capture=capture)


def _frame_binding(controller, tag, manifest, expected):
    # CsvFrame is not among R10's five hooks. Check it independently.
    _require(type(tag) is str and re.fullmatch('[A-Za-z0-9_-]+', tag) and manifest, '缺少已核验的隔离包')
    kit = controller / 'kits' / tag
    _require(kit.resolve() == kit, '隔离包越界')
    data, digest = inputs._file(kit/'payload.sha256')
    _same(digest, manifest, '隔离包清单')
    rel = 'src/WorkbenchCsvFrame.py'
    rows = [line.split('  ', 1) for line in data.decode('utf8').splitlines()]
    listed, = [v for v, path in rows if path == rel]
    _same(listed, expected, '安装清单异常保留模块')
    _same(inputs._file(kit/'dist/v0523/WorkbenchCsvFrame.py')[1], expected, '安装版异常保留模块')
    return True


def precheck(history, *, kit=None, source=None, suite=None):
    """Add frozen proof and failure-retention checks only. Never approve a sync or start a job."""
    history = Path(history).resolve()
    controller = history.parent.parent
    base = inputs.verify(history, kit=kit, mode='probe', source=source, suite=suite)
    out = dict(_boundary(), state='blocked', r10=base, r10_ast_compatible=False,
               frame_bound=False, diagnostic_inputs_ready=False, warnings=[], issues=list(base['issues']))
    entry = base.get('entry')
    if not entry:
        return out
    try:
        out.update(_entry(controller / 'integration', entry))
        if entry['review_conflict']:
            out['issues'].append(dict(stage='review_conflict', reason=entry['review_conflict']))
        if not out['proof_frozen']:
            out['issues'].append(dict(stage='changed_proof', reason='受审 R12 模块摘要不符'))
        if not out['error_capture']['untruncated']:
            # R10 decides ordinary probe input readiness. Truncation is an
            # observability warning, never permission to infer missing indices.
            out['warnings'].append(dict(stage='retention_unverified', reason='异常保留有截断或接线未核实'))
        if base.get('manifest'):
            out['frame_bound'] = _frame_binding(controller, kit, base['manifest'], out['frame_sha256'])
        out['diagnostic_inputs_ready'] = bool(base['ready_for_batch'] and out['frame_bound'] and not out['issues'])
        if out['diagnostic_inputs_ready']:
            out['state'] = 'probe_inputs_only'
    except inputs._ERRORS as exc:
        out['issues'].append(dict(stage='diagnostic_entry_unverified', reason=str(exc)[:320]))
    return out


def _frozen(controller, kit, expected=None):
    """Bind the source snapshot without importing any journal or opening a model."""
    _require(type(kit) is str and re.fullmatch('B[0-9]{2,3}', kit), '需指定单一冻结版本')
    project = controller/(kit+'src')
    summary, fingerprint = _diagnostic(controller/(kit+'-snapshot.json'))
    _require(expected is None or fingerprint == expected, '冻结快照摘要不符', 'digest_mismatch')
    data, manifest = inputs._file(project/'payload.sha256')
    _same(summary['payload'], manifest, '冻结清单')
    _same(summary['changes']['payload.sha256'], manifest, '变更清单')
    files = _unique(line.split('  ', 1)[::-1] for line in data.decode('utf8').splitlines())
    entry = inputs._wiring(project)
    _same(summary['changes']['tests/NxCouponCam.py'], entry['script'], '冻结批处理脚本')
    for name, sha in entry['hooks'].items():
        _same(files['src/'+name+'.py'], sha, '冻结入口 '+name)
    for rel in ('src/WorkbenchCsvFrame.py', 'runtime/xc/complex_cam.py'):
        _same(files[rel], inputs._file(project/rel)[1], '冻结实现 '+rel)
    original, digest = inputs._file(project/'src/WorkbenchOriginal.py')
    _same(digest, entry['hooks']['WorkbenchOriginal'], '冻结错误摘要入口')
    summary_hook = any(isinstance(n, ast.If) and ast.unparse(n.test) == 'isolated'
                       and any(ast.unparse(stmt) == '_check_frame_failures(result)' for stmt in n.body)
                       for n in ast.walk(ast.parse(original)))
    return dict(kit=kit, snapshot_sha256=fingerprint, manifest=manifest, script=entry['script'],
                proof_sha256=entry['hooks']['WorkbenchBoreFeedProof'],
                r12=entry['hooks']['WorkbenchBoreFeedProof'] == R12, summary_hook=summary_hook,
                implementation_sha256=files['runtime/xc/complex_cam.py']), files


def snapshot(history, *, kit, expected_snapshot_sha256=None):
    """Keep snapshot integrity separate from R10's compatibility with a historical baseline."""
    out = dict(_boundary(), state='invalid', historical_match=False, snapshot_checked=False)
    try:
        root = Path(history).resolve()
        home = root.parent.parent
        frozen, files = _frozen(home, kit, expected_snapshot_sha256)
        out.update(frozen=frozen, snapshot_checked=True)
        info, _, assets = inputs._history(root)
        compared = []
        for rel, original in assets.items():
            path = home/(kit+'src')/rel
            _same(files[rel], inputs._hash(path), '归档资产 '+rel)
            compared.append(dict(path=rel, historical=original, candidate=files[rel], match=original == files[rel]))
        matches = all(row['match'] for row in compared)
        out.update(state='source_comparison_only' if matches else 'historical_mismatch',
                   historical_match=matches, historical_key=info['key'], assets=compared)
    except inputs._ERRORS as exc:
        out.update(state=getattr(exc, 'state', 'invalid'), reason=str(exc)[:320])
    return out


class _BadNumber(str):
    """Keep a bad token only long enough to report its original field path."""


def _float_word(word):
    value = float(word)
    return value if math.isfinite(value) else _BadNumber(word)


def _number_faults(value, path, faults, operation=None, uf=None):
    if type(value) is _BadNumber:
        faults.append(dict(field=path, operation=operation, uf=uf, token=str(value)))
    elif type(value) is list:
        for i, child in enumerate(value):
            _number_faults(child, '%s[%d]' % (path, i), faults, operation, uf)
    elif type(value) is dict:
        op = value.get('operation') or value.get('name')
        if path.endswith(']') and '.operations[' in path and '.native[' not in path:
            op = value.get('id')
        if _text(op) and '.native[' not in path:
            operation = op
        key = value.get('id') if '.native[' in path else value.get('index')
        if type(key) is int:
            uf = key
        for name, child in value.items():
            _number_faults(child, path+'.'+name, faults, operation, uf)


def _cold_json(path, out, kind=dict):
    raw, sha = inputs._file(path)
    out['hashes'][path.name] = sha
    doc = json.loads(raw, parse_constant=_BadNumber, parse_float=_float_word, object_pairs_hook=_unique)
    _require(type(doc) is kind, '回执容器不符 '+path.name)
    _number_faults(doc, path.name, out['nonfinite'])
    _require(not out['nonfinite'], '回执中有非有限数值', 'nonfinite_parameter')
    return doc


def _cold_binding(root, folder, kit, out, expected):
    home = root.parent.parent
    frozen, files = _frozen(home, kit, expected)
    out['frozen'] = frozen
    test, = _cold_json(root/'suite.json', out, list)
    request = _cold_json(root/'input.json', out)
    plan, pre = (_cold_json(folder/(key+'.json'), out) for key in ('plan', 'preflight'))
    item, = inputs.bores.sequence(plan['process_lookup'])
    selection = (test['target'], item['source']['line'])
    _same(test['bore_feed'], dict(mode='probe', line=selection[1]), '只读试验选项')
    _require(not test.get('isolated') and test['key'] == folder.parents[2].name, '批次与工件不符')
    argv = request['argv']
    _require(Path(argv[3]) == home/'kits'/kit and argv[7:] == ['0','1','save-review-copy']
             and Path(argv[1]) == home/'integration/tests/NxCouponCam.py', '冻结包或入口不符')
    out['batch'] = inputs.bore.batch_id(request, folder)
    row, records, route = inputs.bore._scope(plan, pre, selection)
    sources = inputs.bore.sources(plan, request, selection, test, 'probe', None)
    for k in ('manifest', 'script', 'implementation_sha256'):
        _same(sources[k], frozen[k], '批次来源 '+k)
    selected = {}
    for key, asset in plan['workbench_binding']['resources'].items():
        rel = Path(asset['path']).relative_to(home/'kits'/kit).as_posix()
        _require(rel.startswith('runtime/installed/') and '..' not in rel.split('/'), '资源路径冲突')
        _same(sources['resources'][key], files[rel], '冻结资源 '+key)
        selected[key] = 'installed::'+Path(rel).stem
    _same(_unique(test['selection']), selected, '原表与刀库选择')
    _same(row['stages'][0]['native_sha256'],
          files['runtime/xc/reference/MS_NXTOOLS/Template/Cam/HoleAutoCam/DK-45.prt'], '钢件母版')
    out.update(feature=row['feature_id'], route=route, planned=[q['name'] for q in records])
    # Single-bore contract from WorkbenchCsvFrame.append and WorkbenchBoreFinish.spec.
    _same(out['planned'], ['CV_01_%02d' % i for i in range(1, 4)]+['REST_BORE_01'], '原表与独立精修顺序')
    _require(len(records) == 4 and len(row['stages']) == 3 and all(
        e['conditional'] is False and e['assessment']['errors'] == [] for e in pre['items']), '排程或预检缺失')
    for record in records:
        _require(all(inputs.bore.finite_number(record[k]) and record[k] > 0 for k in ('rpm','feed','d')),
                 '非正或类型错误的预检驱动 '+record['name'])
    return test, request, row, records, pre


def _rollback(stages, run, review, folder, *, check_summary=False):
    """Require both the local CSV rollback and the outer trial receipt. No claim about live NX state."""
    csv = stages['csv_frame']
    last = str(run.get('error', '')).rstrip().splitlines()
    checks = dict(
        frame_closed=bool(csv['steps']) and all(e.get('rolled_back') is True and e.get('retained') is False
                                               for e in csv['steps']),
        no_retained_operations=stages.get('operations') == [] and stages.get('auxiliary', []) == []
                               and stages.get('original_operations', []) == [],
        outer_undo=bool(last) and last[-1].startswith('ValueError: 本次生成已回退 · ')
                   and '未确认完整回退' not in run['error'],
        batch_failed=run.get('complete') is False and run.get('stage') == review.get('stage') == 'generate'
                     and type(review.get('rc')) is int and review['rc'] == 0,
        no_saved_result=review.get('saved_verified') is False and 'saved_path' not in run
                        and 'saved_sha256' not in run and 'operations' not in run and 'operations' in review
                        and review['operations'] is None and review.get('scan') is None,
        no_seal=not any((folder/name).exists() for name in ('bore_feed/sealed.json', 'bore_feed/trial_report.json',
                                                             'current.json', 'parameters.json')),
        input_unchanged=review.get('input_unchanged') is True,
        no_release=review.get('production_release') is stages.get('production_release')
                   is csv.get('production_release') is False)
    if check_summary:
        # The B11 wrapper quotes only the first 200 characters. Use it for
        # correlation, never to reconstruct or classify the underlying issue.
        _require(type(csv['failures']) is dict and csv['failures'], '原表失败容器不符')
        key, trace = next(iter(csv['failures'].items()))
        terminal = trace.strip().splitlines()[-1] if _text(trace) else ''
        if terminal.startswith(('ValueError: ', 'RuntimeError: ', 'NXException: ')):
            terminal = terminal.partition(': ')[2]
        reason = ' '.join(terminal.split())[:200] or '请查看工序失败记录'
        label = ' '.join(key.split())[:48] or '未知特征'
        summary = '原表工序 %s 失败 · %s（共 %d 项失败，本批不保留）' % (label, reason, len(csv['failures']))
        checks['feature_summary'] = bool(last) and last[-1] == 'ValueError: 本次生成已回退 · '+summary
    return dict(checks=checks, reported_complete=all(checks.values()), live_undo_verified=False,
                missing=[k for k, ok in checks.items() if not ok])


def _cold_step(stages, row, records, out):
    csv = stages['csv_frame']
    events = csv['steps']
    key = row['feature_id']
    _require(type(csv['failures']) is dict and list(csv['failures']) == [key], '失败特征不唯一')
    _same(csv['planned'], len(row['stages']), '原表工序数')
    _require(type(events) is list and 0 < len(events) <= 3, '仅验收三道原表内的失败前缀')
    for i, ev in enumerate(events):
        record = records[i]
        _same(ev['name'], record['name'], '原表工序顺序')
        _same(ev['source'], row['stages'][i], '原表行与试算计划')
        _require(ev['feature'] == key and ev['tool'] == record['tool_id'] and 'derived_from' not in ev,
                 '试算刀具或孔特征不符')
        if i < len(events)-1:
            from WorkbenchCsvFrame import require_guard
            require_guard(ev)
            _require(ev['raw_diagnostics'] == [] and ev['full']['source'] == ev['name']
                     and ev['full']['production_release'] is False, '更早工序未独立核验')
        out['attempted'].append(dict(operation=ev['name'], source_line=ev['source']['line'],
                                     rolled_back=ev.get('rolled_back'), retained=ev.get('retained')))
    ev = events[-1]
    out['last_attempted'] = ev['name']
    raw = csv['failures'][key]
    result = out['failure'] = _failure(key, raw, events)
    text = raw.get('traceback') if type(raw) is dict else raw
    _require(_text(text), '原始异常文本缺失')
    final = _TAIL.fullmatch(text.rstrip('\r\n').splitlines()[-1])
    # A damaged embedded JSON token must stay locatable even if the normal
    # R13 decoder has already rejected it. Do not coerce or repair the value.
    if final:
        extra = json.loads(final[1], parse_constant=_BadNumber, parse_float=_float_word, object_pairs_hook=_unique)
        _number_faults(extra, 'stages.json.csv_frame.failures.'+key, out['nonfinite'])
        _require(not out['nonfinite'], '异常正文包含非有限值', 'nonfinite_parameter')
    d = result.get('diagnostic') or {}
    code, source = result['classification'], d.get('source')
    calls = set(re.findall(r'_ids\(api\.(AskRequiredParams|AskInheritedParams)\(tag\)', text))
    if len(calls) == 1:
        called, = calls
        _require(source is None or source == called, 'UF 枚举调用与异常来源冲突')
        source = called
    out['uf_source'] = source if source in (*_ENUM, 'AskParamAttributes', 'native') else None
    out['stage'] = ('enumeration' if source in _ENUM else 'attribute_type' if source == 'AskParamAttributes'
                    else 'final_readback' if source == 'native' else source if source in _PHASES else 'untyped')
    out['declared_operation'] = d.get('operation')
    out['driver_phase'] = source if source in _PHASES else None
    if code == 'invalid':
        _require(False, '异常正文、工序或回退状态冲突')
    if code != 'untyped':
        _require(out['frozen']['r12'] and result['step_index'] == len(events)-1, '诊断版本或失败工序不符')
        _require(source in (*_ENUM, 'AskParamAttributes', 'initial', 'post_commit'),
                 '只读 probe 原表阶段不应出现重算、写入或终态封存', 'phase_conflict')
    if code == 'uf_type_conflict':
        _require(type(d['actual']) is str, '冻结接口应记录原生类型的字符串表示')
    if code == 'invalid_count_or_buffer' and d['buffer_type'] in ('list', 'tuple'):
        # These built-ins always have both len() and indexing. A consistent
        # shape therefore cannot explain this particular frozen exception.
        n, size = d['count'], d['length']
        _require(_int(size) and (not _int(n) or n > size or
                 (n != size if source == 'AskRequiredParams' else size > 1200)), '容器异常与有效长度矛盾')
    if source in _ENUM or code != 'untyped':
        _same(ev['builder'], row['stages'][len(events)-1]['nx_builder'], '原生构建器')
        for index, field, prior, plan_field in ((17, 'cut_feed', 'feed', 'feed'),
                                                (4005, 'spindle_rpm', 'spindle', 'rpm')):
            seen = (ev['inherited'][field], ev['prior'][prior], records[len(events)-1][plan_field])
            _require(all(inputs.bore.finite_number(v) and v > 0 for v in seen) and len(set(seen)) == 1,
                     '母版或排程驱动值异常 '+field)
            if code == 'driver_conflict' and d.get('index') == index:
                _require(d['inherited'] == seen[0] and d['planned'] == seen[2],
                         '驱动异常与本工序的继承或预检值不符 '+field)
    return code


def cold(root, *, kit, expected_stages_sha256=None, expected_snapshot_sha256=None):
    """Review failed single-feature probe generation only. No successful probe or sync state."""
    out = dict(_boundary(), state='invalid', nonfinite=[], hashes={}, attempted=[], stage=None,
               uf_source=None, rollback=None)
    try:
        root = Path(root).resolve()
        folders = [p for p in (root/'output').glob('*/reports/Current/XC_*') if p.is_dir()]
        _require(len(folders) == 1 and folders[0].resolve() == folders[0], '需要唯一的原始批次目录', 'incomplete')
        folder, = folders
        test, request, row, records, pre = _cold_binding(root, folder, kit, out, expected_snapshot_sha256)
        stages = _cold_json(folder/'stages.json', out)
        _require(expected_stages_sha256 is None or out['hashes']['stages.json'] == expected_stages_sha256,
                 '阶段摘要不符', 'digest_mismatch')
        _same(stages['preflight_sha256'], out['hashes']['preflight.json'], '预检摘要')
        _same(stages['preflight'], pre['summary'], '预检汇总')
        run_path = folder.parents[2]/'run.json'
        run = _cold_json(run_path, out)
        review = _cold_json(root/'review.json', out)
        _same(run['test'], test, '执行清单')
        _same(run['part_sha256'], request['part_sha256'], '试件摘要')
        _same(Path(review['receipt']).as_posix(), run_path.as_posix(), '主控回执位置')
        _require(stages['csv_frame'].get('failures'), '未见原表异常，转整批回读或外层诊断', 'outside_frame')
        out['batch_stage'] = run.get('stage')
        out['rollback'] = _rollback(stages, run, review, folder, check_summary=out['frozen']['summary_hook'])
        code = _cold_step(stages, row, records, out)
        for name in ('prepath.json', 'parameters.json'):
            path = folder/name
            if path.exists():
                _cold_json(path, out)
        if not out['rollback']['reported_complete']:
            out['state'] = 'rollback_unconfirmed'
        else:
            out['state'] = 'cold_untyped' if code == 'untyped' else 'cold_failure_observed'
    except inputs._ERRORS as exc:
        out.update(state=getattr(exc, 'state', 'invalid'), reason=str(exc)[:320])
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest='command', required=True)
    observe = cmds.add_parser('inspect', help='read one unmodified stages.json')
    observe.add_argument('path', type=Path)
    observe.add_argument('--expected-sha256')
    check = cmds.add_parser('precheck', help='run R10 plus the frozen R12 checks on probe inputs')
    check.add_argument('history', type=Path)
    check.add_argument('--kit', required=True)
    check.add_argument('--source', required=True, type=Path)
    check.add_argument('--suite', required=True, type=Path)
    compare = cmds.add_parser('snapshot', help='compare frozen sources with an existing historical baseline')
    compare.add_argument('history', type=Path)
    failure = cmds.add_parser('cold', help='check a failed isolated probe and both rollback records')
    failure.add_argument('root', type=Path)
    failure.add_argument('--expected-stages-sha256')
    for sub in (compare, failure):
        sub.add_argument('--kit', required=True)
        sub.add_argument('--expected-snapshot-sha256')
    args = vars(parser.parse_args(argv))
    command = args.pop('command')
    if command == 'inspect':
        result = inspect(**args)
        code = 1 if result['state'] in ('untyped', 'failure_observed', 'no_failure_record') else 2
    elif command == 'cold':
        result = cold(**args)
        code = 1 if result['state'] in ('cold_untyped', 'cold_failure_observed') else 2
    elif command == 'snapshot':
        result = snapshot(**args)
        code = 1 if result['state'] == 'source_comparison_only' else 2
    else:
        result = precheck(**args)
        code = 0 if result['diagnostic_inputs_ready'] else 2
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
