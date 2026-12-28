"""Offline P4 source-row ledger and bounded coupon queue. Never launches NX.

plan   --output W --limit 6 [--receipts DIR] [--index operations.csv]
       [--archive DIR] [--resume PREVIOUS_WAVE] [--role frame] [--kind 盲腰槽]
prepare W  (development Python with CadQuery for missing STEP models)
jobs W --output W/check1  (after NxCouponReadback, replays CouponMatch)

Keep previous waves, archives and receipts read-only. Each wave owns its
coupons/, nxread/, runs/ and isolated/ directories. Run jobs only in fresh
test sessions. All records describe software trials, never production approval.
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import shutil
import sys

import template_evidence as te
from template_evidence import digest, read, require

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
import FeatureCoupons as fc
import CouponMatch
import CouponSuites

KEY = ['csv_sha256', 'line', 'row_sha256']
FLAGS = ['hit', 'unique_tool', 'started', 'original_path', 'replay', 'batch_scan', 'double_scan',
         'assisted_scan', 'derived', 'redirect', 'equivalent', 'failure', 'scan_failure', 'pending']
BLOCK = ['case', 'csv_sha256', 'block', 'chain_sha256', 'geometry_sha256']


def csv_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        yield from csv.DictReader(stream)


def write_csv(path, header, rows):
    with path.open('x', encoding='utf-8-sig', newline='') as stream:
        out = csv.writer(stream)
        out.writerow(header)
        out.writerows(rows)


def fingerprint(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()


def keys(case):
    return [(case['table_sha256'], op['line'], op['sha256']) for op in case['operations']]


def stamp(case):
    return [case['id'], case['table_sha256'], str(case['line']), fingerprint(keys(case)),
            fc.geometry_digest(case['geometry'])]


def step_name(case):
    return 'XC_' + fc.geometry_digest(case['geometry'])[:16] + '.step'


def cases():
    # Do not pass historical successes to build_cases: retain the full denominator.
    rows = fc.build_cases(set())
    result = {c['id']: c for c in rows}
    require(len(rows) == len(result), '试件标识冲突')
    return result


def archive_models(roots, *, issues=None, only=None):
    """Reuse the exact geometry, including attributes. Never select a PRT by filename alone."""
    result, checked = {}, {}
    for base in roots:
        source = base / 'coupons' / 'cases.json'
        for c in read(source):
            model = c.get('model')
            if not model:
                if issues is not None:
                    issues[fc.geometry_digest(c['geometry'])].append((base, '归档试件缺少模型记录'))
                continue
            identity = fc.geometry_digest(c['geometry'])
            if only is not None and identity not in only:
                continue
            try:
                if (base, identity) in checked:
                    require(checked[base, identity] == model, '同一几何有冲突的 STEP 记录')
                    continue
                checked[base, identity] = model
                require(model['step'] == step_name(c), '试件几何与文件名不符 ' + c['id'])
                step = source.parent / model['step']
                prt = (base / 'nxread' / step.name).with_suffix('.prt')
                proof = prt.with_suffix('.json')
                require(digest(step) == model['sha256'], '试件 STEP 摘要不符 ' + str(step))
                require(not prt.with_suffix('.error').exists(), '存在 NX 导入错误记录')
                hashes = ()
                if prt.exists() or proof.exists():
                    saved = read(proof)
                    require(saved['step_sha256'] == model['sha256'] and digest(prt) == saved['part_sha256']
                            and saved['analysis'], '试件 NX 回读不符 ' + str(prt))
                    hashes = (saved['part_sha256'], digest(proof))
                if identity not in result or (hashes and not result[identity][2]):
                    result[identity] = base, model, hashes
            except te.ERRORS as exc:
                if issues is None:
                    raise
                issues[identity].append((base, str(exc)))
    return result


def history(catalog, by_key, extra, dest):
    """Historical exports are scheduling hints only, even if all links look complete."""
    archive = ROOT / 'docs/xc068/operations.csv'
    sources = [archive, ROOT / 'docs/xc090/coverage.csv', ROOT / 'docs/xc091/coverage.csv', *extra]
    hints = defaultdict(set)
    parts = {}
    with dest.open('x', encoding='utf-8-sig', newline='') as stream:
        out = csv.writer(stream)
        out.writerow([*KEY, 'index', 'index_sha256', 'record_line', 'reported', 'coupon',
                      'operation_id', 'tool_id', 'derived', 'clsf_sha256', 'mesh_sha256', 'stages_sha256'])
        for path in dict.fromkeys(p.resolve() for p in sources):
            sha = digest(path)
            seen = set()
            for number, r in enumerate(csv_rows(path), 2):
                if '模板 SHA256' in r:
                    key = r['模板 SHA256'], int(r['工序行']), r['行 SHA256']
                else:
                    key = r['csv_sha256'], int(r['line']), r['row_sha256']
                require(key in catalog and key not in seen, f'索引重复或原表不符 {path} L{number}')
                seen.add(key)
                c, fields = by_key[key], catalog[key]['fields']
                if '模板 SHA256' in r:
                    require((r['模板'], r['来源'], int(r['块行']), r['工序名称'], r['刀具']) ==
                            (c['table'], c['origin'], c['line'], fields['name'], fields['tool_name']),
                            '试件索引的配置或工序不符')
                    status = r['状态']
                    require(status in ('有回执', '待精加工', '待验证'), '未知历史状态')
                    parts[key] = r['候选试件']
                    if status == '待验证':
                        continue
                    reason = 'history' if status == '有回执' else 'finish_review'
                    trace = [status, parts[key], '', '', '', '', '', '']
                elif '最佳证据' in r:
                    block = catalog[key]['block']
                    require((r['模板'], r['工序'], r['原指定刀具']) ==
                            (c['table'], fields['name'], fields['tool_name'])
                            and (block is None or int(r['块行']) == block), '回执索引的配置或工序不符')
                    level = te.LEVELS.index(r['最佳证据'])
                    if not level:
                        continue
                    reason = 'history' if level >= 5 else 'prior_attempt' if level >= 2 else 'prior_lookup'
                    trace = [r['最佳证据'], r['回执目录'], r['工序ID'], r['实际刀具ID'], r['另有派生工序'],
                             r['CLS指纹'], r['IPW指纹'], r['stages指纹']]
                else:
                    require(r['table'] == c['table'] and int(r['block']) == c['line'], '批次覆盖索引不符')
                    reason = 'history'
                    trace = ['coverage', r['coupon'], r['operation'], r['tool_id'], r['finish_operation'],
                             r['clsf_sha256'], r['ipw_sha256'], r['stages_sha256']]
                if reason == 'history' and '模板 SHA256' not in r:
                    if not all(len(h) == 64 and all(ch in '0123456789abcdef' for ch in h)
                               for h in trace[-3:]) or not trace[2] or not trace[3]:
                        reason = 'prior_attempt'
                hints[key].add(reason)
                out.writerow([*key, path, sha, number, *trace])
            if path == archive.resolve():
                require(len(seen) == len(catalog), '历史试件索引缺行')
    return hints, parts


class Ledger:
    """Row flags are existential. Never join partial attempts into a higher evidence level."""
    def __init__(self, stream):
        self.flags = defaultdict(set)
        self.writer = csv.writer(stream)
        self.writer.writerow([*KEY, 'source', 'feature', 'operation_id', 'actual_tool_id', 'scope',
                              'children', 'plan_sha256', 'stages_sha256', 'clsf_sha256', 'mesh_sha256',
                              'scan', 'failure_detail', 'review_reason', *FLAGS])

    def observe(self, key, event):
        level = event['level']
        flags = set()
        if level == 1:
            flags.add('hit')
        if event.get('unique_tool') is True:
            flags.add('unique_tool')
        if level >= 2:
            flags.add('started')
        if level >= 3:
            flags.add('original_path')
        if level >= 4:
            flags.add('replay')
        if level >= 5:
            if event.get('assisted'):
                flags.add('assisted_scan')
            else:
                flags.add('batch_scan')
                if level == 6:
                    flags.add('double_scan')
        for flag in ('derived', 'redirect', 'equivalent', 'failure', 'scan_failure', 'started'):
            if event.get(flag):
                flags.add(flag)
        if level == 2 or event.get('reason') or flags.intersection({'failure', 'scan_failure'}):
            flags.add('pending')
        self.flags[key].update(flags)
        self.writer.writerow([*key, event['folder'], event.get('feature'), event.get('name'),
                              event.get('tool'), event.get('scope', te.LEVELS[level]), event.get('derived'),
                              event.get('plan'), event.get('stages'), event.get('cls'), event.get('mesh'),
                              json.dumps(event.get('scan', {}), ensure_ascii=False, sort_keys=True),
                              event.get('failure'), event.get('reason'), *(int(k in flags) for k in FLAGS)])


def inspect_runs(roots, all_cases, ledger, path):
    """A job can fail in prepare, before plan.json or a single CSV stage exists."""
    seen = set()
    with path.open('x', encoding='utf-8-sig', newline='') as stream:
        out = csv.writer(stream)
        out.writerow(['run', 'sha256', 'case', 'stage', 'complete', 'error'])
        for base in roots:
            for file in sorted(base.rglob('run.json')):
                file = file.resolve()
                if file in seen:
                    continue
                seen.add(file)
                sha = digest(file)
                try:
                    run = read(file)
                    job = run.get('test') or {}
                    c = all_cases.get(job.get('key'))
                    if not c:
                        out.writerow([file, sha, '', '', '', '未绑定试件配置'])
                        continue
                    require(job.get('target') == c['table_sha256'] and
                            job.get('part') == Path(step_name(c)).with_suffix('.prt').name, '任务来源或试件不符')
                    error = run.get('error', '')
                    out.writerow([file, sha, c['id'], run.get('stage'), run.get('complete'), error])
                except te.ERRORS as exc:
                    out.writerow([file, sha, '', '', '', '读取待核 ' + str(exc)])
                    continue
                for key in keys(c):
                    ledger.observe(key, dict(level=0, folder=str(file), scope='试件任务', failure=error, started=True,
                                             reason='试件执行待核' if run.get('complete') is not True else ''))


def load_blocks(wave, all_cases):
    """Bind reservations to the complete ordered chain, never a short id or title."""
    path = wave / 'blocks.csv'
    require(digest(path) == (wave / 'blocks.sha256').read_text('ascii').strip(), '调度文件已变化')
    found = set()
    for r in csv_rows(path):
        ident = r['case']
        require(ident in all_cases and ident not in found and
                [r[k] for k in BLOCK] == stamp(all_cases[ident]), '配置块重复、来源或几何已变化 ' + ident)
        found.add(ident)
        yield r
    require(len(found) == len(all_cases), '配置块缺失')


def review_status(flags, hints):
    if flags.intersection({'failure', 'scan_failure'}):
        return 'failure_review'
    if 'redirect' in flags:
        return 'redirect_review'
    if 'pending' in flags:
        return 'attempt_review'
    if 'assisted_scan' in flags:
        return 'assisted_review'
    if 'batch_scan' in flags:
        return 'scan_recorded'
    if flags.intersection({'original_path', 'started'}):
        return 'execution_review'
    if 'history' in hints:
        return 'history_review'
    if 'finish_review' in hints:
        return 'finish_review'
    if 'prior_attempt' in hints:
        return 'index_review'
    if 'previous_review' in hints:
        return 'previous_review'
    return 'candidate'


def choose(candidates, models, limit):
    """Prefer existing verified inputs, then cover more new rows per geometry."""
    groups = defaultdict(list)
    for c in candidates:
        groups[fc.geometry_digest(c['geometry'])].append(c)

    def rank(identity):
        group = groups[identity]
        model = models.get(identity)
        return (not (model and model[2]), not model,
                not any(c.get('matched') for c in group), bool(group[0]['geometry'].get('notes')),
                -sum(sorted((len(c['operations']) for c in group), reverse=True)[:limit]), identity)

    result = []
    for identity in sorted(groups, key=rank):
        group = sorted(groups[identity],
                       key=lambda c: (not c.get('matched'), -len(c['operations']), c['id']))
        result.extend(group[:limit - len(result)])
        if len(result) == limit:
            break
    return result


def plan(output, *, limit, receipts=(), indexes=(), archives=(), resume=(), matches=(), role='', kind='',
         geometry=''):
    require(limit > 0, '试件数量必须为正')
    output.mkdir(parents=True, exist_ok=False)
    catalog = te.inventory()
    all_cases = cases()
    by_key = {key: c for c in all_cases.values() for key in keys(c)}
    require(by_key.keys() == catalog.keys(), '试件与原表工序范围不符')
    hints, parts = history(catalog, by_key, indexes, output / 'history.csv')
    reserved = set()
    sources = list(receipts)
    model_roots = list(archives)
    for wave in resume:
        for r in load_blocks(wave, all_cases):
            if r['decision'] in ('selected', 'reserved'):
                reserved.add(r['case'])
            elif r['decision'] in ('review', 'archive_review'):
                # Omitting a prior raw input cannot turn an unresolved attempt into a new job.
                for key in keys(all_cases[r['case']]):
                    hints[key].add('previous_review')
        for name in ('runs', 'isolated'):
            if (wave / name).is_dir():
                sources.append(wave / name)
        if (wave / 'coupons/cases.json').is_file():
            model_roots.append(wave)
    issues = defaultdict(list)
    if geometry:
        require(any(fc.geometry_digest(c['geometry']) == geometry for c in all_cases.values()),
                '几何描述完整摘要不在当前试件目录中')
    models = archive_models(dict.fromkeys(p.resolve() for p in model_roots), issues=issues,
                            only={geometry} if geometry else None)
    write_csv(output / 'archive_issues.csv', ['geometry_sha256', 'archive', 'reason'],
              ([identity, base, why] for identity, items in issues.items() for base, why in items))
    sources = list(dict.fromkeys(p.resolve() for p in sources))
    with (output / 'attempts.csv').open('x', encoding='utf-8-sig', newline='') as stream:
        ledger = Ledger(stream)
        if sources:
            te.export(sources, output / 'evidence', catalog=catalog, on_attempt=ledger.observe, streaming_only=True)
        inspect_runs(sources, all_cases, ledger, output / 'runs.csv')
        for path in dict.fromkeys(p.resolve() for p in matches):
            for key, (status, ident) in te.coupon_lookups(path, catalog).items():
                require(ident == by_key[key]['id'], '匹配记录的试件配置不符')
                ledger.observe(key, dict(level=int(status == 'matched'), folder=str(path), scope=status,
                                         failure='试件读取失败' if status == 'error' else '',
                                         reason='' if status == 'matched' else '试件未精确命中'))
    flags = ledger.flags
    status = {key: review_status(flags[key], hints[key]) for key in catalog}
    candidates, decisions = [], {}
    for ident, c in all_cases.items():
        rows = keys(c)
        # Never shorten an operation chain to omit a failed or previously run stage.
        if ident in reserved:
            decisions[ident] = 'reserved'
        elif fc.geometry_digest(c['geometry']) in issues:
            decisions[ident] = 'archive_review'
        elif any(status[key] != 'candidate' for key in rows):
            decisions[ident] = 'review'
        elif ((role and c['role'] != role) or (kind and c['geometry']['kind'] != kind) or
              (geometry and fc.geometry_digest(c['geometry']) != geometry)):
            decisions[ident] = 'filtered'
        elif any(catalog[key]['target'] != (catalog[key]['fields']['template'], catalog[key]['fields']['subtype'])
                 for key in rows):
            decisions[ident] = 'redirect_review'
        else:
            decisions[ident] = 'queued'
            candidates.append(dict(c, matched=all('hit' in flags[key] for key in rows)))
    chosen = choose(candidates, models, limit)
    for c in chosen:
        decisions[c['id']] = 'selected'
    counts = Counter(decisions.values())
    table_counts = defaultdict(Counter)
    with (output / 'rows.csv').open('x', encoding='utf-8-sig', newline='') as stream:
        out = csv.writer(stream)
        out.writerow([*KEY, 'role', 'table', 'source', 'block', 'condition', 'operation', 'requested_tool',
                      'template', 'subtype', 'case', 'kind', 'indexed_coupons', 'index_hints',
                      *FLAGS, 'row_state', 'block_decision'])
        for key, item in catalog.items():
            c, fields = by_key[key], item['fields']
            decision = decisions[c['id']]
            out.writerow([*key, c['role'], c['table'], item['path'], c['line'], c['block'], fields['name'],
                          fields['tool_name'], fields['template'], fields['subtype'], c['id'], c['geometry']['kind'],
                          parts.get(key, ''), ','.join(sorted(hints[key])), *(int(k in flags[key]) for k in FLAGS),
                          status[key], decision])
            numbers = table_counts[key[0], c['table']]
            numbers.update(flags[key])
            numbers['rows'] += 1
            numbers['index_only'] += int(status[key] == 'history_review')
            numbers['selected'] += int(decision == 'selected')
    columns = ['rows', *FLAGS, 'index_only', 'selected']
    write_csv(output / 'tables.csv', ['csv_sha256', 'table', *columns],
              ([*k, *(nums[col] for col in columns)] for k, nums in sorted(table_counts.items())))
    order = [c['id'] for c in chosen]
    blocks = output / 'blocks.csv'
    with blocks.open('x', encoding='utf-8-sig', newline='') as stream:
        out = csv.writer(stream)
        out.writerow([*BLOCK, 'role', 'table', 'kind', 'condition', 'lines', 'notes', 'decision', 'reuse',
                      'step_sha256', 'part_sha256', 'readback_sha256'])
        for ident in order + sorted(set(all_cases).difference(order)):
            c = all_cases[ident]
            identity = stamp(c)
            base, model, hashes = models.get(identity[-1], ('', {}, ()))
            out.writerow([*identity, c['role'], c['table'], c['geometry']['kind'], c['block'],
                          ','.join(str(k[1]) for k in keys(c)), ' / '.join(c['geometry']['notes']),
                          decisions[ident], base, model.get('sha256'), *(hashes or ('', ''))])
    (output / 'blocks.sha256').write_text(digest(blocks), 'ascii')
    return dict(tables=len(table_counts), rows=len(catalog), blocks=len(all_cases),
                decisions=dict(counts), states=dict(Counter(status.values())),
                scheduled_rows=sum(len(keys(c)) for c in chosen),
                geometries=len({step_name(c) for c in chosen}), cases=order)


def selected(wave):
    all_cases = cases()
    chosen = [(all_cases[r['case']], r) for r in load_blocks(wave, all_cases) if r['decision'] == 'selected']
    require(chosen, '此批没有待准备的试件')
    require(len({step_name(c) for c, _ in chosen}) == len({r['geometry_sha256'] for _, r in chosen}),
            '不同几何共用了 STEP 文件名')
    return chosen


def copy_checked(source, target, expected):
    require(digest(source) == expected, '复用文件已变化 ' + str(source))
    if not target.exists():
        with source.open('rb') as incoming, target.open('xb') as outgoing:
            shutil.copyfileobj(incoming, outgoing)
    require(digest(target) == expected, '副本摘要不符 ' + str(target))


def prepare(wave, *, reuse_only=False):
    """Materialize only this wave. Save a checkpoint after each distinct geometry."""
    chosen = selected(wave)
    if reuse_only:
        require(all(r['reuse'] and r['step_sha256'] and r['part_sha256'] and r['readback_sha256']
                    for _, r in chosen), '只复用已核实试件，缺 STEP、PRT 或 NX 回读')
    folder, native = wave / 'coupons', wave / 'nxread'
    folder.mkdir(exist_ok=True)
    native.mkdir(exist_ok=True)
    dest = folder / 'cases.json'
    seal = wave / 'cases.sha256'
    if seal.exists():
        require(digest(dest) == seal.read_text('ascii').strip(), '已准备的试件清单发生变化')
    previous = archive_models([wave]) if dest.is_file() else {}
    reuse = {r['geometry_sha256'] for _, r in chosen if r['reuse']}
    archives = archive_models(dict.fromkeys(Path(r['reuse']) for _, r in chosen if r['reuse']), only=reuse)
    groups = defaultdict(list)
    for c, r in chosen:
        groups[r['geometry_sha256']].append(c)
    require(previous.keys() <= groups.keys(), '不覆盖其他试件')
    for geometry, (_, model, _) in previous.items():
        for case in groups[geometry]:
            case['model'] = model
    models = {}
    for c, r in chosen:
        identity = r['geometry_sha256']
        if identity in models:
            continue
        step = folder / step_name(c)
        if r['reuse']:
            base, model, hashes = archives[identity]
            require(base == Path(r['reuse']) and model['sha256'] == r['step_sha256']
                    and (hashes or ('', '')) == (r['part_sha256'], r['readback_sha256']), '试件归档变化')
            copy_checked(base / 'coupons' / step.name, step, model['sha256'])
            if hashes:
                for ext, sha in zip(('.prt', '.json'), hashes):
                    target = (native / step.name).with_suffix(ext)
                    copy_checked(base / 'nxread' / target.name, target, sha)
        elif identity in previous:
            model = previous[identity][1]
        else:
            require(not step.exists(), '无法复用没有回执的 STEP ' + str(step))
            model = fc.make_step((str(step), c['geometry']))
            require(model['step'] == step.name and model['sha256'] == digest(step), 'STEP 回读不符')
        models[identity] = model
        for case in groups[identity]:
            case['model'] = model
        if identity not in previous:
            partial = dest.with_suffix('.tmp')
            partial.write_text(json.dumps([q for q, _ in chosen if 'model' in q], ensure_ascii=False,
                                          allow_nan=False, indent=1), 'utf-8')
            partial.replace(dest)
    require(read(dest) == [c for c, _ in chosen], '试件准备记录冲突')
    if not seal.exists():
        seal.write_text(digest(dest), 'ascii')
    return dict(cases=len(chosen), geometries=len(models), reused=len(archives.keys() & models.keys()))


def net_pocket(case, catalog, tool_library):
    """Only the existing closed-pocket protocol requests a net blank at the origin."""
    import WorkbenchCsvPocket as pocket
    h, line, g = case['table_sha256'], case['line'], case['geometry']
    require(case['role'] == 'frame' and (g['family'], g['subtype']) == (12, 0)
            and h in pocket.TABLES and tool_library == pocket.TABLES[h]
            and line in pocket.block_map(h), '此配置或刀库不属于原净尺寸型腔协议')
    chain = keys(case)
    require(tuple(catalog[k]['fields']['process_type'] for k in chain) == pocket.block_map(h)[line]
            and pocket.wide_steps(h, line, [dict(row_sha256=k[2]) for k in chain],
                                  dict(width_mm=g['width'], depth_mm=g['depth'], inner_radius_mm=g['radius'])),
            '净尺寸型腔的原行或试件范围不符')
    # NxCouponCam.configure_blank re-reads the six offsets and MCS before planning.
    return dict(top=0., side=0.)


def jobs(wave, output, *, net_blank=False, freeze=False):
    """Re-run the adapter on the actual NX readbacks. The queue cannot manufacture a match."""
    chosen = selected(wave)
    folder = wave / 'coupons'
    require(digest(folder / 'cases.json') == (wave / 'cases.sha256').read_text('ascii').strip(),
            '试件清单发生变化')
    saved = read(folder / 'cases.json')
    require(len(saved) == len(chosen), '试件准备未完成')
    for (c, _), item in zip(chosen, saved):
        require(dict(c, model=item['model']) == item and item['model']['step'] == step_name(c),
                '试件配置、工序链或模型不符 ' + c['id'])
    output.mkdir(parents=True, exist_ok=False)
    match_path = output / 'match.csv'
    CouponMatch.replay(folder, wave / 'nxread', match_path, strict=True)
    catalog = te.inventory()
    lookup = te.coupon_lookups(match_path, catalog)
    regular, isolated, decisions = [], [], []
    for c, (_, r) in zip(saved, chosen):
        ident = c['id']
        statuses = [lookup.get(k, ('missing', '')) for k in keys(c)]
        if any((wave / channel / ident).exists() for channel in ('runs', 'isolated')):
            decision = 'started_review'
        elif not all(pair == ('matched', ident) for pair in statuses):
            decision = 'match_review'
        elif r['readback_sha256'] and digest(
                (wave / 'nxread' / step_name(c)).with_suffix('.json')) != r['readback_sha256']:
            decision = 'archive_review'
        else:
            import WorkbenchXctool as xc
            job = CouponSuites.coupon_job(c)
            refs = {role: xc.item(fc.cfg, role, key) for role, key in job['selection']}
            require(refs[c['role']]['sha256'] == c['table_sha256'], '任务选表与原表不符')
            if net_blank:
                job['blank'] = net_pocket(c, catalog, refs['tool_library']['sha256'])
            if c['role'] == 'hole':
                isolated.append(job)
                decision = 'isolated'
            else:
                regular.append(job)
                decision = 'runs'
        decisions.append([*stamp(c), decision, ','.join(s for s, _ in statuses)])
    write_csv(output / 'dispatch.csv', [*BLOCK, 'decision', 'matches'], decisions)
    for filename, items in (('jobs.json', regular), ('drill_jobs.json', isolated)):
        (output / filename).write_text(json.dumps(items, ensure_ascii=False, allow_nan=False), 'utf-8')
    if freeze:
        seal_dispatch(wave, output, catalog, saved)
    return dict(regular=len(regular), isolated=len(isolated), review=len(saved) - len(regular) - len(isolated))


def launch_bindings(wave, dispatch, catalog, saved):
    """Compute launch parameters from the current package, including all explicit selections."""
    import WorkbenchXctool as xc
    index = {c['id']: c for c in saved}
    lookup = te.coupon_lookups(dispatch / 'match.csv', catalog)
    models = archive_models([wave])
    jobs_seen = set()
    for filename in ('jobs.json', 'drill_jobs.json'):
        batch = read(dispatch / filename)
        for start, job in enumerate(batch):
            ident = job['key']
            require(ident in index and ident not in jobs_seen, '未知或重复的试件任务 ' + ident)
            jobs_seen.add(ident)
            c = index[ident]
            require((filename == 'drill_jobs.json') == (c['role'] == 'hole')
                    and all(lookup.get(k) == ('matched', ident) for k in keys(c)), '任务分流或工序匹配已变化')
            expected = CouponSuites.coupon_job(c)
            refs = {r: xc.item(fc.cfg, r, name)['sha256'] for r, name in expected['selection']}
            require(refs[c['role']] == c['table_sha256'], '工艺表版本发生变化 ' + ident)
            if 'blank' in job and 'blank' not in expected:
                expected['blank'] = net_pocket(c, catalog, refs['tool_library'])
            require(fingerprint(job) == fingerprint(expected), '工艺选择、试件或毛坯不符 ' + ident)
            _, model, hashes = models[fc.geometry_digest(c['geometry'])]
            require(hashes and model == c['model'], '缺少该试件的 NX 读回')
            analysis = read((wave / 'nxread' / job['part']).with_suffix('.json'))['analysis']
            volume = model['volume_mm3']
            # Same volume discrimination as NxCouponReadback.inspect. Never infer new geometry.
            require(analysis['units'] == 'mm' and len(analysis['faces']) == model['faces'] > 0 and volume > 0
                    and abs(analysis['native_volume_mm3'] - volume) <= max(.005, volume * .00005),
                    '试件单位、面数或体积回读不符 ' + ident)
            bound = []
            for k in keys(c):
                row = catalog[k]
                require(row['target'] == (row['fields']['template'], row['fields']['subtype'])
                        and row['native']['sha256'] and row['native']['builder'], '原生绑定待核')
                bound.append([*k, *row['target'], row['native']['builder'], row['native']['sha256']])
            yield [*stamp(c), filename, str(start), str(len(batch)), fingerprint(job), job['part'],
                   model['sha256'], *hashes, *(refs.get(r, '') for r in ('tool_library', 'frame', 'hole', 'shape')),
                   fingerprint(bound), ','.join(str(k[1]) for k in keys(c))]


def dispatch_files(wave, dispatch):
    # Exact bytes of the replay adapter and the journal. A different checkout may
    # reuse unchanged inputs, but must regenerate a dispatch if these have changed.
    for name in ('scripts/template_queue.py', 'scripts/template_evidence.py', 'tests/CouponMatch.py',
                 'tests/CouponSuites.py', 'tests/FeatureCoupons.py', 'tests/NxCouponCam.py',
                 'runtime/xc/xc_template_match.py', 'runtime/xc/xc_feature_recognition.py',
                 'src/WorkbenchCsvPocket.py', 'src/WorkbenchQuick.py'):
        yield 'code/' + name, digest(ROOT / name)
    for name in ('blocks.csv', 'coupons/cases.json'):
        yield 'wave/' + name, digest(wave / name)
    for name in ('jobs.json', 'drill_jobs.json', 'dispatch.csv', 'match.csv', 'inputs.csv'):
        yield 'dispatch/' + name, digest(dispatch / name)


def seal_dispatch(wave, dispatch, catalog, saved):
    headings = [*BLOCK, 'jobs', 'start', 'stride', 'job_sha256', 'part', 'step_sha256', 'part_sha256',
                'readback_sha256', 'library_sha256', 'frame_sha256', 'hole_sha256', 'shape_sha256',
                'native_binding_sha256', 'lines']
    write_csv(dispatch / 'inputs.csv', headings, launch_bindings(wave, dispatch, catalog, saved))
    path = dispatch / 'files.csv'
    write_csv(path, ['file', 'sha256'], dispatch_files(wave, dispatch))
    (dispatch / 'files.sha256').write_text(digest(path), 'ascii')


def verify_dispatch(wave, dispatch, *, runs, case=''):
    """Read-only pre-launch check. An interrupted output is never a fresh trial."""
    path = dispatch / 'files.csv'
    require(digest(path) == (dispatch / 'files.sha256').read_text('ascii').strip(), '调度校验表失效')
    require([(r['file'], r['sha256']) for r in csv_rows(path)] == list(dispatch_files(wave, dispatch)),
            '调度输入或代码版本变化，请在新目录重新匹配')
    selected_cases = selected(wave)
    saved = read(wave / 'coupons/cases.json')
    require(len(saved) == len(selected_cases) and
            all(item == dict(c, model=item['model']) and item['model']['step'] == step_name(c)
                for item, (c, _) in zip(saved, selected_cases)), '原始配置或几何发生变化')
    rows = list(csv_rows(dispatch / 'inputs.csv'))
    require([list(r.values()) for r in rows] == list(launch_bindings(wave, dispatch, te.inventory(), saved)),
            '回读、资源或原生绑定变化，请在新目录重新匹配')
    requested = [r for r in rows if not case or r['case'] == case]
    require(requested, '没有相应可投递任务')
    require(not runs.exists() or runs.is_dir(), '结果目录不是文件夹')
    for r in requested:
        for root in (runs, wave / 'runs', wave / 'isolated'):
            dest = root / r['case']
            require(not dest.exists() and not dest.is_symlink(), '已有结果或中断目录，禁止重复投递 ' + str(dest))
    return [(r['case'], r['jobs'], int(r['start']), int(r['stride'])) for r in requested]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='action', required=True)
    review = sub.add_parser('plan', help='reconcile source rows and reserve a bounded wave in a new directory')
    review.add_argument('--output', type=Path, required=True)
    review.add_argument('--limit', type=int, required=True, help='maximum complete configurations')
    review.add_argument('--role', choices=('frame', 'hole', 'shape'), default='')
    review.add_argument('--kind', default='', help='exact feature name from the coupon inventory')
    review.add_argument('--geometry', default='', help='complete geometry_sha256 from an earlier blocks.csv')
    for flag, dest in [('receipts', 'receipts'), ('index', 'indexes'), ('archive', 'archives'),
                       ('resume', 'resume'), ('matches', 'matches')]:
        review.add_argument('--' + flag, dest=dest, type=Path, action='append', default=[],
                            help='repeat for additional inputs')
    build = sub.add_parser('prepare', help='reuse or create only selected geometry')
    build.add_argument('wave', type=Path)
    build.add_argument('--reuse-only', action='store_true', help='require existing STEP, PRT and NX JSON')
    issue = sub.add_parser('jobs', help='replay matches and export pending NxCouponCam and IsolatedDrilling jobs')
    issue.add_argument('wave', type=Path)
    issue.add_argument('--output', type=Path, required=True, help='new dispatch directory')
    issue.add_argument('--net-blank', action='store_true', help='apply the existing net-size pocket protocol')
    issue.add_argument('--freeze', action='store_true', help='bind job inputs, replay code and resources')
    verify = sub.add_parser('verify', help='recheck frozen inputs and refuse already-started jobs')
    verify.add_argument('wave', type=Path)
    verify.add_argument('dispatch', type=Path)
    verify.add_argument('--runs', type=Path, required=True, help='actual NX result root for this wave')
    verify.add_argument('--case', default='', help='one complete case key, otherwise check all')
    options = vars(parser.parse_args(argv))
    action = options.pop('action')
    print({'plan': plan, 'prepare': prepare, 'jobs': jobs, 'verify': verify_dispatch}[action](**options))


if __name__ == '__main__':
    main()
