"""Read-only verification of archived serial trials, without trusting today's launch entry."""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re

import template_migration as migration
from template_retest import unique
from template_serial import fingerprint, require, rows, sha, small


JOURNAL = Path('tests/NxCouponCam.py')


def direct(path):
    require(path.is_absolute() and path.resolve() == path and not path.is_symlink() and path.is_file(),
            '缺失或重定向的冻结文件 ' + str(path))
    return path


@dataclass(frozen=True)
class Journal:
    source: Path
    digest: str

    @property
    def original(self):
        return self.source.parent / 'integration' / JOURNAL

    def live_digest(self):
        """Informational only. A missing or redirected live entry cannot grant dispatch rights."""
        try:
            return sha(direct(self.original))
        except (OSError, ValueError):
            return ''

    @classmethod
    def read(cls, source):
        require(re.fullmatch(r'B[0-9]{2,3}src', source.name) and source.resolve() == source,
                '应指定主控的冻结源码目录')
        snapshot = small(direct(source.parent / (source.name[:-3] + '-snapshot.json')))
        payload = sha(direct(source / 'payload.sha256'))
        digest = sha(direct(source / JOURNAL))
        require(payload == snapshot['payload'] == snapshot['changes']['payload.sha256']
                and digest == snapshot['changes'][JOURNAL.as_posix()], '冻结脚本或载荷与快照不符')
        return cls(source, digest)


def read_index(index, expected, journal):
    """Only the one historical launch path is witnessed by frozen bytes. Verify every other pin in place."""
    require(Journal.read(journal.source) == journal, '核验期间冻结脚本变化')
    require(index.name in ('files.csv', 'bindings.csv') and
            sha(direct(index)) == expected == direct(index.with_suffix('.sha256')).read_text('ascii').strip(),
            '历史清单与独立摘要不符')
    field = 'file' if index.name == 'files.csv' else 'path'
    pins = {}
    for row in rows(index):
        path = Path(row[field])
        digest = row['sha256']
        require(path not in pins and re.fullmatch('[0-9a-f]{64}', digest), '重复路径或无效摘要')
        if path == journal.original:
            require(digest == journal.digest == sha(direct(journal.source / JOURNAL)),
                    '历史入口与冻结真实脚本摘要不同')
        else:
            require(sha(direct(path)) == digest, '冻结资产发生变化 ' + str(path))
        pins[path] = digest
    root = journal.source.parent
    sources = {p.parent for p in pins if p.name == 'payload.sha256' and p.parent.parent == root
               and re.fullmatch(r'B[0-9]{2,3}src', p.parent.name)}
    require(journal.original in pins and root / 'nx_serial.py' in pins
            and any(pins.get(p / JOURNAL) == journal.digest for p in sources),
            '历史清单缺主控入口、原版脚本或载荷')
    return pins


def read_queue(queue, expected, journal):
    pins = read_index(queue / 'files.csv', expected, journal)
    require(queue / 'tasks.csv' in pins and queue / 'rows.csv' in pins, '队列未绑定任务或原行')
    tasks = list(rows(queue / 'tasks.csv'))
    require(tasks and len(unique(tasks, 'case')) == len(tasks), '历史队列任务异常')
    root = journal.source.parent
    for t in tasks:
        source = Path(t['source'])
        part = Path(t['folder']) / t['part']
        require(re.fullmatch(r'B[0-9]{2,3}', t['kit']) and source == root / (t['kit'] + 'src')
                and pins.get(source / JOURNAL) == t['script'] == journal.digest
                and pins.get(source / 'payload.sha256') == t['manifest']
                and Path(t['controller']) == root / 'nx_serial.py', '历史任务脚本或载荷不符')
        require(not part.with_suffix('.error').exists() and pins.get(part) == t['part_sha256']
                and pins.get(part.with_suffix('.json')) == t['readback_sha256'], '历史输入或读回异常')
        if not t['hold']:
            suite = Path(t['suite'])
            require(suite in pins and fingerprint(unique(small(suite), 'key')[t['case']]) == t['job_sha256'],
                    '历史套件与作业不符')
    return tasks


def receipt(case, pins, journal):
    """Bind the actual command, suite and saved copy to the original release. No replay is inferred."""
    root = journal.source.parent
    folder = Path(case['attempt'])
    dest = folder / 'output' / case['case']
    inp, suite, review, raw = (folder / 'input.json', folder / 'suite.json', folder / 'review.json', dest / 'run.json')
    require(folder.parent == root / 'runs' and inp in pins and suite in pins and
            pins.get(review) == case['review_sha256'] and pins.get(raw) == case['receipt_sha256'],
            '原始小回执未绑定')
    args, claim, run = small(inp), small(review), small(raw)
    job, = small(suite)
    migration.receipt_gate(case, run, claim, args, pins.get(dest / 'P4_TEST.prt'))
    argv = args['argv']
    require(isinstance(argv, list) and len(argv) == 10 and Path(argv[0]).name == 'run_journal.exe'
            and Path(argv[1]) == journal.original and argv[2] == '-args'
            and args['script'] == journal.digest and Path(argv[3]) == root / 'kits' / case['kit']
            and Path(argv[4]) == Path(case['folder']) and Path(argv[5]) == suite and Path(argv[6]) == folder / 'output'
            and argv[7:] == ['0', '1', 'save-review-copy'], '运行入口、版本或参数不符')
    require(job == run['test'] and job['key'] == case['case'] and job['part'] == case['part']
            and Path(args['part']) == Path(case['folder']) / case['part'], '历史输入、套件或任务不符')
    report = Path(case['report'])
    require(report.parent == dest / 'reports/Current' and pins.get(dest / 'plan.json') == case['requested_sha256']
            and pins.get(report / 'plan.json') == case['plan_sha256']
            and pins.get(report / 'stages.json') == case['stages_sha256'], '计划或阶段错配')
    require(Path(claim['receipt']) == raw and claim['operations'] == run['operations'] and claim['scan'] == run['scan']
            and case['complete'] == 'True' and run['stage'] == case['stage'] and not run.get('error')
            and Path(run['saved_path']) == dest / 'P4_TEST.prt', '历史保存回执不完整')


def verify_replay(case, detail):
    """Recheck an archived observation against the original step and CLS, without inferring quality."""
    report = Path(case['report'])
    state = small(report / 'stages.json')
    steps = unique(state['csv_frame']['steps'], 'name')
    for row in detail:
        if row['audit_level'] < 4:
            continue
        name = row['operation_id']
        step = steps[name]
        source = step['source']
        require(name in state['original_operations'] and name in state['operations']
                and not any(a.get('name') == name for a in state.get('auxiliary', []))
                and 'derived_from' not in step and 'derived_from' not in source
                and step['retained'] is True and not step.get('rolled_back') and not step.get('error')
                and migration.key(row) == migration.key(source) and row['csv_sha256'] == case['csv_sha256']
                and row['native_sha256'] == source['native_sha256'] and row['builder'] == source['nx_builder']
                and row['actual_tool_id'] == step['tool'] == row['catalog_tool_id'] and row['actual_tool_id'],
                '历史原行、刀具或工序错配')
        cls = report / (name + '.cls')
        require(cls.parent == report and row['cls_sha256'] == step['clsf_sha256'] == sha(direct(cls)),
                '历史刀位摘要错配')


def read_pair(bundle, expected, journal):
    pins = read_index(bundle / 'bindings.csv', expected, journal)
    require(all(bundle / n in pins for n in ('cases.csv', 'rows.csv', 'releases.csv', 'historical_checks.csv',
                                             'priority.csv')), '迁移清单不全')
    release, = rows(bundle / 'releases.csv')
    prior = bundle.parent / release['prior_kit']
    target = Path(release['target_source'])
    require(prior / 'bindings.csv' in pins and bundle.name == release['target_kit']
            and target == journal.source.parent / (bundle.name + 'src')
            and pins.get(target / 'payload.sha256') == release['target_manifest'] != release['prior_manifest']
            and pins.get(target / JOURNAL) == release['target_script'], '迁移快照版本或原始凭证不符')
    old = migration.verify_seal(prior)
    require(all(prior / x in old for x in ('scope.csv', 'cases.csv', 'rows.csv', 'observations.csv')),
            '旧快照缺少范围或回放索引')
    scope, = rows(prior / 'scope.csv')
    queue = Path(scope['queue'])
    require(scope['kit'] == release['prior_kit'] and scope['source'] == release['prior_source']
            and scope['manifest'] == release['prior_manifest'] and scope['queue_sha256'] == release['queue_sha256']
            == pins.get(queue / 'files.csv') == old.get(queue / 'files.csv'), '历史队列或载荷跨包')
    tasks = read_queue(queue, scope['queue_sha256'], journal)
    saved = {}
    for task, case in zip(tasks, rows(prior / 'cases.csv'), strict=True):
        require(all(case[k] == v for k, v in task.items()) and all(task[k] == scope[k] for k in
                ('source', 'manifest', 'script', 'kit', 'controller')), '试件来源或版本不符')
        if case['state'] == 'saved_review':
            receipt(case, pins, journal)
            saved[case['case']] = case
    raw = list(rows(prior / 'rows.csv'))
    require(len(raw) == len({migration.key(r) for r in raw}), '原行键重复')
    for r, base, obs in zip(raw, rows(queue / 'rows.csv'), rows(prior / 'observations.csv'), strict=True):
        require(all(r[k] == v for k, v in base.items()) and migration.key(r) == migration.key(obs)
                and r['case'] == obs['case'] and r['replay'] == obs['queue_replay']
                and r['gap'] == obs['queue_gap'], '原行、单刀回放或缺口错位')
        r['audit_level'] = int(obs['audit_level'])
        require(obs['single_replay'] == str(int(r['audit_level'] >= 4))
                and (r['audit_level'] < 4 or r['case'] in saved), '单刀回放缺已保存的真实来源')
    for name, case in saved.items():
        verify_replay(case, [r for r in raw if r['case'] == name])
    return tasks, raw, saved


def read_retest(directory, expected, journal):
    index = directory / 'bindings.csv'
    require(sha(direct(index)) == expected, '复测清单外部摘要不符')
    links = migration.verify_seal(directory)
    require(all(directory / n in links for n in ('order.csv', 'receipts.csv', 'diagnostics.csv', 'installed.csv')),
            '复测清单不完整')
    bundle, = {Path(r['bundle']) for r in rows(directory / 'order.csv')}
    require(bundle.parent == directory.parent and bundle / 'bindings.csv' in links
            and bundle / 'bindings.sha256' in links, '复测清单跨包')
    tasks, raw, saved = read_pair(bundle, links[bundle / 'bindings.csv'], journal)
    previous = unique(rows(directory / 'receipts.csv'), 'case')
    require(previous.keys() == saved.keys(), '已保存任务与复测范围不同')
    for name, r in previous.items():
        require(all(r[k] == saved[name][field] for k, field in (
            ('prior_manifest', 'manifest'), ('prior_attempt', 'attempt'), ('prior_saved', 'saved_sha256'),
            ('prior_receipt', 'receipt_sha256'), ('prior_review', 'review_sha256'), ('prior_plan', 'plan_sha256'),
            ('stages', 'stages_sha256'), ('part_sha256', 'part_sha256'))) and
            int(r['replay']) == sum(o['case'] == name and o['audit_level'] >= 4 for o in raw), '复测历史错位')
    return tasks, raw, saved


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kind', choices=('serial', 'migration', 'retest'))
    cli.add_argument('directory', type=Path)
    cli.add_argument('--frozen', type=Path, required=True)
    cli.add_argument('--expected', required=True)
    args = cli.parse_args(argv)
    try:
        journal = Journal.read(Path(os.path.abspath(args.frozen)))
        bundle = args.directory.resolve()
        if args.kind == 'serial':
            tasks = read_queue(bundle, args.expected, journal)
            raw, saved = list(rows(bundle / 'rows.csv')), {}
        else:
            reader = read_pair if args.kind == 'migration' else read_retest
            tasks, raw, saved = reader(bundle, args.expected, journal)
        current = journal.live_digest()
        evidence = sorted((migration.key(r), saved[r['case']]['receipt_sha256'], r['operation_id'],
                           r['actual_tool_id'], r['cls_sha256']) for r in raw if r.get('audit_level', 0) >= 4)
        summary = dict(kind=args.kind, index_sha256=args.expected, witness=journal.source.name,
                       recorded_kit=tasks[0]['kit'], recorded_manifest=tasks[0]['manifest'],
                       historical_script_sha256=journal.digest, live_script_sha256=current,
                       live_matches=current == journal.digest, tasks=len(tasks), original_rows=len(raw),
                       saved=len(saved) if args.kind != 'serial' else None,
                       archived_replay=len(evidence) if args.kind != 'serial' else None,
                       archived_keys_sha256=fingerprint(evidence) if evidence else None,
                       dispatch=False, production_release=False)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        cli.error(str(exc))
    print(json.dumps(summary))
    return 0

