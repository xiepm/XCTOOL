"""B12 independent CSV reopening preflight. Only perform the read-only reference checks.

Never dispatch a ticket or call an NX entry point. This checks the installed
Python reference readers against one saved private run. A pass neither opens
the part in NX nor attests that any operation survived reopening.
"""
import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import template_r9_receipts as audit
from template_serial import require, fingerprint

ROOT, KIT, QUEUE = audit.ROOT, audit.KIT, audit.QUEUE
FROZEN = ROOT / 'B12src'
JOURNAL = FROZEN / 'tests/NxIndexedNameReopen.py'
SNAPSHOT = '90da79e37302e82e5ad65c2ac8062a0aaa447b511796343681f6f8dfe5052e73'
RUNNER = '2af931985ea1fb0f2078391fbb2258f595a1035a94cf650d91a8564ee1f3d4cd'
LOCK = '56e71673f7ee26c66580198e922276d20bea57db38a5e2f5dcbe8966f5f26bb4'
BATCH_FILES = ('current.json', 'stages.json', 'parameters.json', 'coverage.json', 'plan.json',
               'report.html', 'preflight.json', 'preflight_comparison.json', 'prepath.json',
               'named.cls', 'before_labels.cls')
EXTRA_FILES = ('original/material.json', 'current_full/checks.json',
               'original/comparison.json', 'original/fine.json', 'cleanup/comparison.json', 'cleanup/fine.json')


def _hash(path):
    # One private saved part, bounded receipt files and installed sources only.
    # No large CAD or IPW file may be opened, even if a receipt points at one.
    require(path.resolve() == path and path.is_file() and not path.is_symlink()
            and (path.suffix in ('.py', '.dll', '.cls', '.html', '.json', '.sha256', '.csv', '.ms')
                 or path.name == 'P4_TEST.prt')
            and (path.suffix == '.py' or 'ipw' not in path.name.lower())
            and 0 < path.stat().st_size <= 8 * 1024**2, '缺失、路径不符或超限 ' + str(path))
    digest = hashlib.sha256()
    with path.open('rb') as file:
        for block in iter(lambda: file.read(65536), b''):
            digest.update(block)
    return digest.hexdigest()


def _pin(path, expected):
    require(audit.valid(expected) and _hash(path) == expected, '文件摘要不符 ' + str(path))
    return expected


def _local(rel):
    return KIT / 'dist/v0523' / Path(rel).name if rel.startswith(('src/', 'bin/')) else KIT / rel


def installation(ref):
    _pin(ROOT / 'B12-snapshot.json', SNAPSHOT)
    snapshot = audit._load(audit._bytes(ROOT / 'B12-snapshot.json'))
    install = audit._load(audit._bytes(KIT / 'installation.json'))
    require(install['Isolated'] is True and install['Manifest'].lower() == snapshot['payload'] == audit.MANIFEST,
            '安装或快照不是 B12 私有载荷')
    for folder in (KIT, FROZEN):
        _pin(folder / 'payload.sha256', audit.MANIFEST)
    journal = _pin(JOURNAL, snapshot['changes']['tests/NxIndexedNameReopen.py'])
    _pin(ROOT / 'reopen.py', RUNNER)
    _pin(ROOT / 'nx_wait.py', LOCK)
    entries = [line.split('  ', 1) for line in (FROZEN / 'payload.sha256').read_text('utf8').splitlines()]
    inventory = audit._unique((rel, digest) for digest, rel in entries)
    code = {_local(rel): digest for rel, digest in inventory.items() if rel.endswith(('.py', '.dll'))
            or (rel.startswith('src/') and rel.endswith('.json'))}
    for path, digest in code.items():
        _pin(path, digest)
    for item in ref['resources'].values():
        path = Path(item['path'])
        require(inventory[path.relative_to(KIT).as_posix()] == _pin(path, item['sha256']), '所选资源不属于安装')
    fixed = dict(manifest=audit.MANIFEST, snapshot=SNAPSHOT, journal=journal, launcher=RUNNER,
                 lock_runner=LOCK, code_and_config=len(code), datum=inventory['src/WorkbenchDatum.py'],
                 current=inventory['src/WorkbenchCurrent.py'], frame=inventory['src/WorkbenchCsvFrame.py'])
    return fixed, code


@contextmanager
def readers(code):
    """Avoid using the lane's editable workbench modules in place of the installation."""
    previous = sys.path[:]
    names = {path.stem for path in code if path.suffix == '.py' and path.stem != '__init__'}
    require('NXOpen' not in sys.modules, '仅允许独立离线进程')
    cached = {k: sys.modules.pop(k) for k in names if k in sys.modules}
    try:
        sys.path[:0] = [str(KIT / folder) for folder in ('dist/v0523', 'runtime/xc', 'runtime/p08')]
        spec = importlib.util.spec_from_file_location('_lane07_b12_reopen_references', JOURNAL)
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)  # __main__ is never invoked.
        yield helper
        require('NXOpen' not in sys.modules, '离线预检不得加载 NXOpen')
        for key in names.intersection(sys.modules):
            path = Path(sys.modules[key].__file__).resolve()
            require(path in code, '混入其他版本 ' + key)
            _pin(path, code[path])
    finally:
        sys.path[:] = previous
        for name in names:
            sys.modules.pop(name, None)
        sys.modules.update(cached)


def _boundary(ref, record, docs):
    """Bound the source and derived sets before any library reads paths from the receipts."""
    expected = [r['name'] for r in audit._blank(ref)['rows']]
    state, info = docs['stages'], docs['current']
    steps = state['csv_frame']['steps']
    require(record['case'] == ref['job']['key'] == docs['ticket']['case'] == docs['run']['test']['key']
            and record['ticket'] == docs['result']['id'] == docs['request']['id']
            and record['saved_sha256'] == docs['run']['saved_sha256']
            and docs['input']['part_sha256'] == record['part_sha256'] == ref['card']['part_sha256'],
            '授权、试件或保存摘要不一致')
    require(not ref['whole'] and not state.get('regions') and not state.get('multiside')
            and not state.get('stock') and not state.get('profile') and not state.get('repair')
            and not state.get('notch_ipw') and not state.get('channel_rough')
            and not state.get('channel_rough_operations') and not state.get('rows'),
            '混合加工链不适用独立模板重开')
    require(record['state'] == 'pending_reopen' and record['counts']['reopened'] == 0
            and all(record['counts'][k] == len(expected) for k in audit.PHASES if k != 'reopened'),
            '原行、保存、回放或材料待核 ' + str(record['issues']))
    require(expected == state['original_operations'] == [ev['name'] for ev in steps]
            and len(steps) == state['csv_frame']['planned'] and all('derived_from' not in ev for ev in steps),
            '额外工序计入原行或漏挂原行')
    for ev, row in zip(steps, ref['rows'], strict=True):
        original = ev['source']
        require(original['csv_sha256'] == row['csv_sha256'] and original['line'] == int(row['line'])
                and original['row_sha256'] == row['row_sha256'] and ev['tool'] == row['catalog_tool_id'],
                '预检原行与封存来源不符')
    children = state.get('auxiliary', [])
    require(len(children) <= 1 and not any(e.get('native_builder') for e in steps + children)
            and all(e['name'] == 'REST_FLOOR_01' and e['derived_from'] == expected[-1]
                    and e['feature'] == steps[-1]['feature'] and e['tool'] == steps[-1]['tool']
                    and not e.get('source') and e['retained'] is True for e in children),
            '底侧补铣与末道原行不匹配')
    require(state['operations'] == info['operations'] == expected + [e['name'] for e in children]
            and state['final_verification'] == ('cleanup' if children else 'original')
            and not docs['coverage'].get('cross_checks')
            and not any(x.get('cut_samples') for x in docs['coverage'].get('regions', [])),
            '非独立闭槽小回执范围')
    return expected


def _original_material(data, folder, part, state, info):
    # In workbench mode the journal binds original/material.json separately
    # from the reference reader. This receipt must precede the derived finish.
    require(data['status'] == 'MESH_GENERATED' and data['production_release'] is False
            and data['part'] == str(part) and data['part_tag'] == info['part_tag']
            and data['receipt_path'] == str(folder / 'original/material.json')
            and data['checkpoint_removed'] is True and data['cache_reset']['status'] == 'CLEARED'
            and data['cache_reset']['paths_unchanged'] is True
            and data['mesh']['file_sha256'] == state['original']['mesh']['file_sha256']
            and [v['name'] for v in data['operations']] == state['original_operations']
            and all(v['status'] == 'GENERATED' for v in data['operations']), '原材料回执与重开批次不一致')


def _sources(batch, record, docs):
    output = batch / 'output' / record['case']
    path = output / 'P4_TEST.prt'
    require(str(path) == docs['run']['saved_path'] and path.resolve() == path, '副本路径不符')
    saved = _pin(path, record['saved_sha256'])
    folder, = (output / 'reports/Current').glob('XC_*')
    state = docs['stages']
    phase = state['final_verification']
    files = [*BATCH_FILES, phase + '.cls', *(k + '.cls' for k in state['operations'])]
    evidence = {name: _hash(folder / name) for name in files}
    extra = {name: _hash(folder / name) for name in EXTRA_FILES if phase == 'cleanup'
             or not name.startswith('cleanup/')}
    material = audit._bytes(folder / 'original/material.json')
    require(hashlib.sha256(material).hexdigest() == extra['original/material.json'], '原材料回执漂移')
    _original_material(audit._load(material), folder, path, state, docs['current'])
    for name, digest in {**evidence, **extra}.items():
        if name.endswith('.json') and name != 'original/material.json':
            require(record['receipt_sha256'][name[:-5]] == digest, '核验前小回执已改变 ' + name)
    return folder, dict(part=saved, inputs=evidence, additional=extra)


def _reference(ref, helper, folder, source, expected):
    # The same function is called by verify() before Part.OpenBaseDisplay.
    # Do not call verify(), snapshot(), recalculate() or any density function.
    report = {}
    info, state, entries, tools, _, csv_refs = helper.references(folder, report, via_workbench=True)
    require(report['inputs'] == source['inputs'] and list(csv_refs['csv']) == expected
            and csv_refs['state'] == state and report['operations'] == info['operations']
            and set(entries) == set(info['operations']) and csv_refs['checkpoint'] is None,
            'B12 重开引用、完整工序或独立模板不一致')
    for row, key in zip(ref['rows'], expected, strict=True):
        e = entries[key]
        require(e == csv_refs['csv'][key] and e['tool'] == row['catalog_tool_id']
                and tools[e['tool']]['source_id'] == e['tool'] and e['builder'] == row['builder']
                and e['source']['csv_sha256'] == row['csv_sha256']
                and e['source']['line'] == int(row['line']) and e['source']['row_sha256'] == row['row_sha256']
                and report['inputs'][key + '.cls'] == e['clsf_sha256'], '重开原行引用不符 ' + key)
    return report


def check_saved(ref, batch):
    record = audit.attempt(ref, batch)
    docs, hashes = audit._read(batch, ref['card']['case'], None)
    require(record['receipt_sha256'] == hashes, '两次核对间回执漂移')
    expected = _boundary(ref, record, docs)
    fixed, code = installation(ref)
    folder, source = _sources(batch, record, docs)
    with readers(code) as helper:
        report = _reference(ref, helper, folder, source, expected)
        options = helper.replay_options(['workbench'])
        require(options['via_workbench'] and options['recalc'] and not options['density'], '重开模式变化')
    require(_sources(batch, record, docs) == (folder, source)
            and audit._read(batch, record['case'], None)[1] == hashes, '复核期间副本或批次变化')
    details = dict(batch=batch.name, folder=str(folder), ticket=record['ticket'], case=record['case'],
                   installation=fixed, source=source, receipts=hashes, table=record['csv_sha256'],
                   lines=[(r['line'], r['row_sha256'], r['name'], r['actual_uid']) for r in record['rows']],
                   all_operations=report['operations'], derived=record['other_operations'],
                   mode='workbench', includes_regeneration=True)
    return dict(status='references_checked', references=len(expected), binding_sha256=fingerprint(details),
                binding=details, prior_review=report['prior_parameter_summary'])


def _closed_unstarted(case, directory):
    """Distinguish a closed, never-started appointment from a failed native run."""
    prior = []
    for path in sorted(directory.glob('07-coupon-*/closed_time.json')):
        folder = path.parent
        if (folder / 'started.json').exists() or (folder / 'result.json').exists():
            continue
        request = audit._load(audit._bytes(folder / 'request.json'))
        if request.get('job') != case or request.get('kit') != 'B12':
            continue
        require(request['lane'] == '07' and request['id'] == folder.name
                and audit._load(audit._bytes(folder / 'closed.json')) == request
                and audit._load(audit._bytes(path))['prior_status'] == 'scheduled',
                '未启动票的核销记录有冲突')
        _pin(folder / 'ticket.json', request['ticket_sha256'])
        prior.append(request['id'])
    return prior


def preflight(ref, runs, expected=None):
    case = ref['job']['key']
    folders = sorted(runs.glob('*_' + case))
    result = dict(case=case, denominator=len(ref['rows']), references=0, reopened=0, production_release=False,
                  launch_authorized=False, launched_by_preflight=False, attempts=[p.name for p in folders],
                  closed_without_start=_closed_unstarted(case, runs.parent / 'software'))
    if not folders:
        result.update(status='not_started', adapter='mixed_stock_requires_adapter' if ref['whole'] else 'independent_csv')
    elif len(folders) != 1:
        result.update(status='blocked', reason='同键存在多个批次')
    elif ref['whole']:
        result.update(status='blocked', reason='独立 CSV 重开不接受整件开粗与区域混合链')
    else:
        try:
            out = check_saved(ref, folders[0])
            require(expected is None or expected == out['binding_sha256'], '审批摘要与实际绑定不符')
            result.update(out)
        except (*audit.ERRORS, ImportError, RuntimeError) as exc:
            result.update(status='blocked', reason=str(exc))
    if expected is not None and not folders:
        result.update(status='blocked', reason='指定绑定无对应已运行批次')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读检查 B12 重开输入，不发单、不重开')
    parser.add_argument('--case')
    parser.add_argument('--expect', help='复核已送审的完整绑定 SHA-256')
    args = parser.parse_args(argv)
    try:
        refs = audit.contracts()
        if args.case:
            refs = {args.case: refs[args.case]}
        require(args.expect is None or args.case and audit.valid(args.expect), '审批摘要须对应单件')
        cases = [preflight(ref, ROOT / 'runs', args.expect) for ref in refs.values()]
    except audit.ERRORS as exc:
        print('预检失败 ' + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(cases, ensure_ascii=False, allow_nan=False))
    if any(c['status'] == 'blocked' for c in cases):
        return 2
    return 0 if all(c['status'] == 'references_checked' for c in cases) else 1


if __name__ == '__main__':
    sys.exit(main())
