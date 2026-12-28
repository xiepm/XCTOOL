"""Count the retained CSV rows of a complete, single-table trial.

The original toolpath prefix can include stock. The table denominator also
includes directly derived cuts. An after_finish link alone does neither.
This is a read-only supplement to the two existing receipt verifiers.
"""
from pathlib import Path
from typing import NamedTuple
import hashlib
import json
import re

from WorkbenchNcm import digest


def _need(condition, reason):
    if not condition:
        raise ValueError(reason)


def _sha(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value) is not None


def _text(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _equal(left, right):
    # The receipt contract distinguishes True, 1 and 1.0.
    return digest(left) == digest(right)


class Original(NamedTuple):
    name: str
    feature: str
    line: int
    csv_sha256: str
    row_sha256: str
    native_sha256: str


class Counts(NamedTuple):
    operations: tuple
    originals: tuple
    derived: tuple
    independent: tuple

    @property
    def table_operations(self):
        return len(self.originals) + len(self.derived)

    @property
    def bound_operations(self):
        return len(self.operations)

    def check_totals(self, summary):
        for key, count in (('matched', self.bound_operations),
                           ('bound_operations', self.bound_operations),
                           ('table_operations', self.table_operations)):
            _need(type(summary.get(key)) is int and summary[key] == count, key + ' 分母不符')


def _source(step, item, resources):
    src = step['source']
    ref = item['source']
    _need(not any(k in obj for obj in (step, src, item, ref)
                  for k in ('derived_from', 'after_finish', 'parent_clsf_sha256')),
          '原表行混入派生来源')
    line = src['line']
    _need(type(line) is int and line > 0 and src['unique_tool'] is True and src['nx_subtype'] is True
          and all(_sha(src[k]) for k in ('csv_sha256', 'row_sha256', 'native_sha256')),
          '原表行号、摘要或原生绑定无效')
    matches = [r for r in ('frame', 'hole') if r in resources and
               resources[r]['sha256'] == ref['sha256'] == src['csv_sha256']
               and resources[r]['path'] == ref['path']]
    _need(len(matches) == 1 and type(ref['line']) is int and ref['line'] > 0,
          '表头、工序表或资源归属不符')
    _need(step['builder'] == src['nx_builder'] and
          sum(_equal(src, candidate) for candidate in item['stages']) == 1,
          '原表行未唯一绑定到规划工步')
    return Original(step['name'], step['feature'], line, src['csv_sha256'],
                    src['row_sha256'], src['native_sha256'])


def count_rows(plan, stages, audit, current):
    """Pure structural check for already verified, retained CSV trial documents.

    Caller still owns receipt hashes, readback, replay and eligibility checks.
    Invoke only for the complete csv_frame scope, never a multi-side report.
    """
    frame = stages['csv_frame']
    steps, aux = frame['steps'], stages['auxiliary']
    stock = [stages['stock']] if 'stock' in stages else []
    _need(not stages['rows'] and 'multiside' not in stages and steps
          and type(frame['planned']) is int and frame['planned'] == len(steps)
          and all(e.get('retained') is True for e in steps + aux)
          and all(e.get('retained', True) is True for e in stock)
          and stages['final_verification'] == 'cleanup', '未保留完整的原表试算')
    _need(all(doc['production_release'] is False and doc.get('simulation_only', True) is True
              for doc in (stages, frame, audit, current))
          and plan.get('production_release', False) is False,
          '缺试算边界')
    events = stock + steps + aux
    names = [e['name'] for e in events]
    rows = audit['operations']
    _need(all(map(_text, names)) and len(set(names)) == len(names)
          and names == stages['operations'] == current['operations'] == [r['id'] for r in rows]
          and stages['original_operations'] == [e['name'] for e in stock + steps],
          '原刀位前缀、工序次序或唯一性不符')
    labels = current['labels']
    _need(set(labels) == set(names) and all(map(_text, labels.values()))
          and len(set(labels.values())) == len(names)
          and [labels[n] for n in names] == [r['label'] for r in rows], '命名标签重复或归属不符')
    records = {}
    for event, op in zip(events, rows):
        name, rec = op['id'], op['record']
        _need(rec['name'] == name and _text(rec['tool_id']) and rec['tool_id'] == event['tool']
              and rec['builder'] == event.get('native_builder', event.get('builder'))
              and event.get('builder', rec['builder']) == rec['builder'], '刀具或构建器不符 ' + name)
        records[name] = rec
    resources = plan['workbench_binding']['resources']
    lookup = plan['process_lookup']
    _need(_equal(resources, plan['config']['automatic_sources'])
          and _equal(lookup['tool_library'], resources['tool_library']), '规划资源不符')
    items = {i['feature_id']: i for i in lookup['items']}
    _need(len(items) == len(lookup['items']), '特征重复')
    originals, by_feature, parents = [], {}, {}
    for step in steps:
        feature = step['feature']
        orig = _source(step, items[feature], resources)
        _need(records[orig.name]['subtype'] == step['source']['subtype'], '原表子类型不符')
        by_feature.setdefault(feature, []).append(orig.line)
        originals.append(orig)
        parents[orig.name] = step
    _need(len({o.csv_sha256 for o in originals}) == 1, '单批次存在多张原表')
    _need(set(by_feature) == {key for key, item in items.items() if item.get('state') == 'csv'},
          '已选原表特征与保留工序不符')
    for feature, lines in by_feature.items():
        item = items[feature]
        _need(len(set(lines)) == len(lines) and _equal(lines, item['base_lines'])
              and _equal(lines, [s['line'] for s in item['stages']]), '同特征原表行重复、缺失或错序')
    independent, derived = [], {}
    for event in stock + aux:
        key = event['name']
        _need('source' not in event, '非原表工序携带原行 ' + key)
        if 'derived_from' in event:
            parent = event['derived_from']
            _need(event in aux and parent in parents and 'after_finish' not in event
                  and parent not in derived.values(), '派生工序父行无效或重复 ' + key)
            base = parents[parent]
            _need(event['feature'] == base['feature'] and event['tool'] == base['tool']
                  and event['builder'] == base['builder']
                  and records[parent]['subtype'] == records[key]['subtype'], '派生行与母工序不符 ' + key)
            if 'parent_clsf_sha256' in event or 'segment' in base:
                _need(_sha(event.get('parent_clsf_sha256'))
                      and event['parent_clsf_sha256'] == base.get('clsf_sha256'), '父刀位摘要不符')
            derived[key] = parent
        else:
            _need(not any(k in event for k in ('parent_clsf_sha256', 'actual', 'prior', 'inherited')),
                  '派生工序缺母行 ' + key)
            _need(not any(records[key]['subtype'] == records[name]['subtype'] for name in parents),
                  '同原表子类型的工序缺少来源 ' + key)
            if 'after_finish' in event or 'center_feed' in event:
                previous = event.get('after_finish')
                _need(previous in derived and 'center_feed' in event
                      and event['feature'] == parents[derived[previous]]['feature']
                      and names.index(previous) + 1 == names.index(key), '清根顺序或特征不符')
            independent.append(key)
    counts = Counts(tuple(names), tuple(originals), tuple(derived.items()), tuple(independent))
    _need(counts.bound_operations == counts.table_operations + len(independent), '工序分组不完整')
    return counts


def _unique(pairs):
    result = dict(pairs)
    _need(len(result) == len(pairs), '回执含重复键')
    return result


def check_trace(folder, summary, *, expected_sha256, loaded=None):
    """Recheck the trace reader against a separately frozen parameter review.

    The expected SHA-256 is the reviewer's 11-file evidence digest, not the
    plan hash. Pass loaded=(plan, st, data, info) from the same _batch call.
    No paths from the receipts are opened. No fallback for an invalid review.
    """
    import WorkbenchCsvMotionTrace as trace
    import WorkbenchNativeEvidence as evidence

    folder = Path(folder).absolute()
    _need(summary.get('scope') == 'batch' and summary.get('state') == 'readback_complete_review'
          and summary.get('production_release') is False and summary.get('simulation_only') is True
          and _sha(expected_sha256) and summary.get('evidence_sha256') == expected_sha256,
          '非完整审核或指定冻结摘要不符')
    roots = [d for d in (folder/'output').glob('*/reports/Current/XC_*') if d.is_dir()]
    _need(len(roots) == 1 and roots[0].parents[2].name == summary['case'], '非唯一试算批次')
    root = roots[0]
    paths = {k: root/(k+'.json') for k in ('current', 'plan', 'stages', 'parameters',
                                            'preflight', 'prepath', 'preflight_comparison')}
    paths.update({k: folder/(k+'.json') for k in ('input', 'suite', 'review')})
    paths['run'] = root.parents[2]/'run.json'
    docs, hashes = {}, {}
    for key, path in paths.items():
        raw = trace._small(path)
        hashes[key] = hashlib.sha256(raw).hexdigest()
        docs[key] = json.loads(raw, object_pairs_hook=_unique)
    _need(digest(hashes) == expected_sha256 and hashes['plan'] == summary['plan_sha256'],
          '批次、冻结版本或规划摘要不符')
    plan, stages, audit, info = (docs[k] for k in ('plan', 'stages', 'parameters', 'current'))
    if loaded is not None:
        _need(_equal(loaded, (plan, stages, audit, info)), '当前传入快照与冻结文档不同')
    for key in ('preflight', 'prepath', 'stages', 'parameters', 'preflight_comparison'):
        field = 'comparison_sha256' if key == 'preflight_comparison' else key+'_sha256'
        _need(info[field] == hashes[key] and
              (key not in ('preflight', 'prepath') or stages[field] == hashes[key]),
              '回执内部摘要不符 ' + key)
    run, review, request = docs['run'], docs['review'], docs['input']
    _need(_sha(request['script']) and _sha(request['manifest'])
          and request['part_sha256'] == run['part_sha256'] == summary['input_part_sha256']
          and _equal(docs['suite'], [run['test']]) and run['test']['key'] == summary['case']
          and Path(review['receipt']) == paths['run'] and run['complete'] is True
          and review['saved_verified'] is True and review['input_unchanged'] is True
          and type(review['rc']) is int and review['rc'] == 0 and review['production_release'] is False
          and run.get('production_release', False) is False and review['stage'] == run['stage'] == 'verify',
          '试算输入、冻结版本、生成或保存状态不符')
    counts = count_rows(plan, stages, audit, info)
    counts.check_totals(summary)
    names = list(counts.operations)
    pairs = summary['fixed_rpm_milling']
    _need(summary['missing'] == summary['stored_speed_differences'] == summary['stored_feed_differences'] == []
          and _equal(summary['nominal_pairs_matched'], counts.bound_operations)
          and all(pair['speed_matches'] is True and pair['feed_matches'] is True for pair in pairs),
          '存在缺项或名义参数差异')
    _need(names == review['operations'] == run['operations'] == [p['name'] for p in pairs]
          == [i['record']['name'] for i in docs['prepath']['items']]
          and counts.originals[0].csv_sha256 == run['test']['target']
          and _equal(audit['summary'], summary['summary']) and _equal(info['parameter_summary'], audit['summary'])
          and _equal(summary['standard_clsf']['operations_with_cut_feed'], counts.bound_operations)
          and _equal(summary['summary']['count'], counts.bound_operations)
          and _equal(summary['conditional_not_executed'], info['preflight_comparison']['conditional_not_executed']),
          '工序对照、表格来源或参数总计不符')
    for pair, op in zip(pairs, audit['operations']):
        proof = evidence.fixed_rpm_evidence(op['native'], op['record'])
        _need(_equal(pair, proof), '逐行名义参数不符 ' + op['id'])
    _need(_equal(summary['pending'], evidence.pending_counts(audit['operations'])), '未读分组不符')
    trace._pending(audit['operations'], audit['summary'], summary)
    # An equal count or even matching names in both JSON files cannot
    # substitute for a separate, byte-bound labelled toolpath.
    raw = trace._small(root/'cleanup.cls', stages['cleanup']['clsf_sha256'])
    trace._small(root/'before_labels.cls', stages['cleanup']['clsf_sha256'])
    named = trace._small(root/'named.cls', info['named_cls_sha256'])
    blocks = trace._blocks(raw.decode('gb18030'), names, info['labels'], named.decode(info['label_encoding']))
    prefix = trace._small(root/'original.cls', stages['original']['clsf_sha256'])
    _need(prefix.decode('gb18030') == ''.join('TOOL PATH/' + b for b in blocks[:len(stages['original_operations'])]),
          '原始刀位前缀不符')
    trace._compare_spindles(names, blocks, summary['standard_clsf'])
    return counts
