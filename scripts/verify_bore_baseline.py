"""Offline checks before and after a fresh ordinary single-bore baseline.

The old R10 history identifies the part, case, inputs and route. The candidate
binary identity comes from its own independently pinned snapshot. Neither the
reference nor a successful ordinary batch can serve as a probe or arm sync.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re

import verify_bore_diagnostics as diagnostics
import verify_bore_trial_inputs as trial
from verify_trial_parameters import _diagnostic, _read, _require, _same, _sha

_IMPL = 'runtime/xc/complex_cam.py'
_TEMPLATE = 'runtime/xc/reference/MS_NXTOOLS/Template/Cam/HoleAutoCam/DK-45.prt'
_ROLES = {'hole', 'tool_library', 'shape', 'frame'}
_NAMES = ['CV_01_01', 'CV_01_02', 'CV_01_03', 'REST_BORE_01']
_OPTIONS = {'bore_feed', 'bore_diagnostic', 'bore_feed_trial', 'probe_batch', 'probe_sha256', 'sealed_sha256'}


def _absolute(path):
    path = Path(path).absolute()
    _require(path.resolve() == path, '路径越界或使用别名 '+path.name)
    return path


def _case(items, reference, line):
    _require(type(items) is list and len(items) == 1 and type(items[0]) is dict, '需要唯一普通单件清单')
    case, = items
    _require(not set(case).intersection(_OPTIONS) and 'isolated' not in case, '普通基线禁止诊断、同步或隔离 PTP 选项')
    _same(case, reference, '普通件、选表、毛坯和全部输入选项')
    _require(type(line) is int and line > 0 and re.fullmatch('[0-9a-f]{64}', case['target'])
             and case['key'] == case['target'][:12]+'_'+str(line), '孔表与块行身份不符')
    _require(len(case['selection']) == len(_ROLES) and set(dict(case['selection'])) == _ROLES, '钢件选表不完整')
    return case


def _suite_hash(case):
    # nx_serial.dump writes a fresh UTF-8 copy on Windows, with indent=2.
    body = json.dumps([case], ensure_ascii=False, indent=2, allow_nan=False)
    return hashlib.sha256(body.replace('\n', '\r\n').encode()).hexdigest()


def _source(folder, case, expected):
    part = folder/case['part']
    digest = trial._source(folder, case, expected)
    meta, sha = _diagnostic(part.with_suffix('.json'))
    analysis = meta['analysis']
    _require(analysis['part_name'] == part.stem and analysis['units'] == 'mm'
             and analysis['nx_release'] == 'NX V2412' and analysis['supported_version'] is True,
             '入库件名、单位或 NX 版本不符')
    return dict(part=str(part), part_sha256=digest, metadata_sha256=sha)


def _ordinary_entry(raw):
    tree = ast.parse(raw)
    fn, = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'bore_options']
    first = ast.parse("if 'bore_feed' not in test: return {}").body[0]
    _require(ast.dump(fn.body[0]) == ast.dump(first), '入口缺少普通工序默认关闭分支')


def _launcher(home, expected):
    raw, digest = trial._file(home/'nx_serial.py')
    _same(digest, expected, '主控批处理入口')
    call, = [n.value for n in ast.parse(raw).body if isinstance(n, ast.Assign)
             and len(n.targets) == 1 and ast.unparse(n.targets[0]) == 'nx']
    _require(isinstance(call, ast.Call) and ast.unparse(call.func) == 'Path' and not call.keywords
             and len(call.args) == 1 and isinstance(call.args[0], ast.Constant), '无法核实批处理 NX 路径')
    base = Path(call.args[0].value)
    _require(base.is_absolute() and base.name == 'NX2412' and '..' not in base.parts, '批处理不属于 NX 2412')
    return str(base/'NXBIN/run_journal.exe')


def _asset_paths(assets):
    _require(len(assets) == 6 and _IMPL in assets and _TEMPLATE in assets, '历史实现、母版或四项资源缺失')
    for rel in assets:
        _require((rel in (_IMPL, _TEMPLATE) or
                  (rel.startswith('runtime/installed/') and Path(rel).suffix in ('.ms', '.csv')))
                 and Path(rel).as_posix() == rel and '..' not in Path(rel).parts and ':' not in rel,
                 '来源相对路径不符 '+rel)
    return sorted(assets)


def _candidate_assets(project, files, reference):
    """The historical implementation remains unchanged. Only a new batch can bind the new one."""
    selected = {}
    for rel in _asset_paths(reference):
        actual = trial._hash(project/rel)
        _same(actual, files[rel], '冻结来源 '+rel)
        if rel != _IMPL:
            _same(actual, reference[rel], '历史资源或钢件母版 '+rel)
        selected[rel] = actual
    return selected


def _programs(project, install, files):
    """Compare the exact Python and DLL byte set checked by nx_serial.prepare."""
    seen = set()
    for rel, digest in files.items():
        if not rel.endswith(('.py', '.dll')):
            continue
        path = Path(rel)
        _require(not path.is_absolute() and not path.anchor and '..' not in path.parts and ':' not in rel
                 and path.as_posix() == rel, '程序相对路径不符 '+rel)
        dest = Path('dist/v0523')/path.name if rel.startswith(('src/', 'bin/')) else path
        _require(dest not in seen, '清单映射到重复安装文件 '+rel)
        seen.add(dest)
        _same(trial._hash(project/path), digest, '冻结程序 '+rel)
        _same(trial._hash(install/dest), digest, '安装程序 '+rel)
    _require(_IMPL in files and 'src/WorkbenchCsvFrame.py' in files, '程序清单不全')
    return len(seen)


def _package(home, tag, pin, reference, out, *, inspect_archive=False):
    _sha(pin, '另行固定的冻结快照')
    frozen, files = diagnostics._frozen(home, tag, pin)
    out['frozen'] = frozen
    project = home/(tag+'src')
    kit = home/'kits'/tag
    selected = _candidate_assets(project, files, reference)
    out['implementation'] = dict(reference=reference[_IMPL], candidate=selected[_IMPL],
                                 changed=selected[_IMPL] != reference[_IMPL])
    _require(kit.is_dir() and kit.resolve() == kit and (kit/'installation.json').is_file(),
             '未找到对应私有安装包 '+tag, 'missing_install')
    install, install_hash = _diagnostic(kit/'installation.json')
    _require(install['Isolated'] is True and install['OwnVariable'] is False
             and Path(install['UserDir']) == kit/'nxuser', '安装范围或版本目录不符')
    _same(install['Manifest'].lower(), frozen['manifest'], '安装回执与冻结清单')
    _same(trial._file(kit/'payload.sha256')[1], frozen['manifest'], '实际安装清单与冻结清单')
    out['programs_checked'] = _programs(project, kit, files)
    # A history-only inspection must attest the sources actually installed
    # for that batch. Staging and active trials still require the live hooks.
    checkout = project if inspect_archive else home/'integration'
    live = trial._wiring(checkout)
    _same(live['script'], frozen['script'], '主控与冻结批处理入口')
    _ordinary_entry(trial._file(checkout/'tests/NxCouponCam.py')[0])
    manifest = trial._kit(home, tag, live, selected)
    _same(manifest, frozen['manifest'], 'R10 候选安装包')
    _require(not live['review_conflict'], live['review_conflict'] or '入口审查冲突')
    capture = diagnostics._entry(checkout, live)
    _require(frozen['r12'] and capture['proof_frozen'], '未绑定 R12 受审诊断实现')
    diagnostics._frame_binding(home, tag, manifest, capture['frame_sha256'])
    return dict(snapshot=frozen, installation_sha256=install_hash, launcher_sha256=live['launcher'],
                journal=_launcher(home, live['launcher']), hooks=live['hooks'],
                frame_sha256=capture['frame_sha256'], assets=selected), live


def _ordinary_only(folder, *docs):
    _require(not (folder/'bore_feed').exists(), '普通基线有额外试验刀位或封存目录')
    for doc in docs:
        _require(not set(doc).intersection(_OPTIONS), '普通回执夹带诊断或同步标记')


def _request(root, case, source, frozen, expected_suite, journal):
    home = root.parents[1]
    kit = home/'kits'/frozen['kit']
    request, _ = _diagnostic(root/'input.json')
    items, suite_hash = _read(_absolute(root/'suite.json'), list)
    _same(items, [case], '本批与测前清单')
    _same(suite_hash, expected_suite, '批处理生成的清单字节')
    _same(request['part_sha256'], source['part_sha256'], '输入工件')
    _same(request['manifest'], frozen['manifest'], '实际执行清单')
    _same(request['script'], frozen['script'], '实际执行入口')
    part = Path(source['part'])
    _require(Path(request['part']) == part and part.name == case['part'], '实际读取的私有源件不符')
    argv = request['argv']
    _require(len(argv) == 10 and Path(argv[0]) == Path(journal)
             and Path(argv[1]) == home/'integration/tests/NxCouponCam.py' and argv[2] == '-args'
             and Path(argv[3]) == kit and Path(argv[4]) == part.parent and Path(argv[5]) == root/'suite.json'
             and Path(argv[6]) == root/'output' and argv[7:] == ['0', '1', 'save-review-copy'],
             '执行包、输入输出目录或独立单件入口不符')
    dirs = trial._file(root/'journal_dirs.dat')[0].decode('ascii').splitlines()
    _same(dirs, [(kit/'runtime/xc').as_posix()], '本批运行目录')
    return request


def _links(plan, state, curr, coverage):
    """Join the original rows and their single child using only tags in this batch."""
    row, = trial.bores.sequence(plan['process_lookup'])
    csv = state['csv_frame']
    original = csv['steps']
    child, = state['auxiliary']
    _require(csv['production_release'] is False and not csv.get('failures') and csv['planned'] == 3
             and len(original) == len(row['stages']) == 3, '原表三道未闭合')
    _same(state['original_operations'], _NAMES[:3], '原始工序顺序')
    _same([ev['name'] for ev in original+[child]], _NAMES, '三道原表与独立精修')
    _same(curr['operations'], _NAMES, '最终工序顺序')
    _same(state['operations'], _NAMES, '生成工序顺序')
    _same(curr['recut_count'], 1, '补加工工序数')
    _require(curr['part_name'] == plan['analysis']['part_name'] == 'P4_TEST'
             and coverage['available'] is True and coverage['production_release'] is False
             and coverage['part_tag'] == curr['part_tag'] == plan['analysis']['part_tag']
             and coverage['unverified_operations'] == [], '覆盖回执的工件、范围或待验工序不符')
    _same(curr['coverage_summary'], coverage['summary'], '覆盖摘要')
    region, = coverage['regions']
    _require(region['linked'] is True and region['kind'] == row['kind'] == 'blind_bore'
             and region['feature_id'] == row['feature_id'], '孔关联身份不符')
    _same(region['operations'], _NAMES, '覆盖工序')
    tags = sorted(row['face_tags'])
    _require(len(tags) == len(set(tags)) == 2 and all(type(t) is int and t > 0 for t in tags),
             '柱面与孔底面标识缺失')
    _same(sorted(region['face_tags']), tags, '覆盖与计划孔面')
    wall = original[-1]
    _require('source' not in child and child['derived_from'] == wall['name'] and child['tool'] == wall['tool']
             and child['parent_clsf_sha256'] == wall['clsf_sha256'], '精修与孔侧父工序断开')
    _same(child['segment'], wall['segment'], '精修与孔侧几何')
    for ev, src in zip(original, row['stages']):
        _require('derived_from' not in ev, '原表行被派生工序替代')
        _same(ev['source'], src, '计划与实际原表行 '+ev['name'])
    for ev in original+[child]:
        _require(ev['feature'] == row['feature_id'] and ev['retained'] is True and ev.get('rolled_back', False) is False
                 and ev['builder'] == 'CylinderMillingBuilder' and ev['segment']['face_tag'] in tags
                 and ev['segment']['face_tag'] == wall['segment']['face_tag'], '工序所属孔或构建器不符 '+ev['name'])
        _same(ev['geom_tags'], [wall['segment']['face_tag']], '单孔加工面 '+ev['name'])
        _same(sorted(ev['hole']['tags']), tags, '实际孔面 '+ev['name'])
        _same(ev['full']['part_tags'], [coverage['body_tag']], '防护工件体 '+ev['name'])
    return dict(feature=row['feature_id'], operations=_NAMES, original_lines=[e['source']['line'] for e in original],
                parent=child['derived_from'], faces=tags, coverage_issues=coverage['issues'],
                region_confirmed=region.get('region_confirmed'))


def _file_matches(path, expected):
    _same(trial._file(path)[1], expected, path.name+' 实际字节')
    return expected


def _replay_files(folder, state, current, paths):
    replay, digest = _diagnostic(folder/'current_full/checks.json')
    _same(digest, current['replay']['sha256'], '四道独立回放')
    checked = {}
    for ev in state['csv_frame']['steps']+state['auxiliary']:
        name = ev['name']
        _require(name in _NAMES, '未知工序刀位')
        for sub, check in [('csv_full', ev['full']), ('current_full', replay['checks'][name])]:
            _require(check['source'] == name and check['source_sha256'] == paths[name]
                     and check['passed'] is True and check['matched'] is True
                     and check['production_release'] is False, '防护回放来源或摘要不符 '+name)
            _same(check['part_tags'], ev['full']['part_tags'], '回放工件体 '+name)
            for field in ('source', 'verification', 'returned') + (('after',) if sub == 'current_full' else ()):
                rel = sub+'/'+name+'_'+field+'.cls'
                checked[rel] = _file_matches(folder/rel, check[field+'_sha256'])
    return checked


def _generated(root, info, case, source, frozen, assets):
    """Independently re-hash the saved copy, plan pair and files named by small receipts."""
    dest = root/'output'/case['key']
    _require([p for p in (root/'output').iterdir() if p.is_dir()] == [dest], '输出含其他试件')
    folder, = (dest/'reports/Current').glob('XC_*')
    _absolute(folder)
    run, _ = _diagnostic(dest/'run.json')
    curr, _ = _diagnostic(folder/'current.json')
    state, _ = _diagnostic(folder/'stages.json')
    plan, plan_hash = _diagnostic(folder/'plan.json')
    _ordinary_only(folder, run, curr, state, state['csv_frame'], plan)
    _require(not run.get('error') and run['complete'] is True and run['stage'] == 'verify', '生成未闭合')
    _same(run['test'], case, '实际生成工件')
    _same(run['part_sha256'], source['part_sha256'], '生成所用源件')
    saved = dest/'P4_TEST.prt'
    _require(Path(run['saved_path']) == saved and saved.resolve() == saved and saved.is_file()
             and not saved.samefile(Path(source['part'])), '诊断副本缺失、越界或与原件相同')
    saved_hash = trial._hash(saved)
    _same(saved_hash, run['saved_sha256'], '实际保存副本')
    _require(saved_hash != source['part_sha256'], '保存副本仍为输入原件字节')
    _file_matches(dest/'plan.json', plan_hash)
    install = root.parents[1]/'kits'/frozen['kit']
    _require(Path(plan['implementation_path']) == install/_IMPL, '生成实现指向其他路径')
    _same(plan['implementation_sha256'], frozen['implementation_sha256'], '实际生成实现')
    for resource in plan['workbench_binding']['resources'].values():
        rel = Path(resource['path']).relative_to(install).as_posix()
        _same(resource['sha256'], assets[rel], '实际生成选表、刀库 '+rel)
    coverage, cov_hash = _diagnostic(folder/'coverage.json')
    _same(cov_hash, curr['coverage_sha256'], '实际覆盖文件')
    links = _links(plan, state, curr, coverage)
    paths = info['standard_paths']
    _same(sorted(paths), sorted(_NAMES+['original', 'cleanup']), '普通六份刀位')
    exports = _replay_files(folder, state, curr, paths)
    for name, expected in [('named.cls', curr['named_cls_sha256']), ('report.html', curr['report_sha256']),
                           ('before_labels.cls', paths['cleanup'])]:
        exports[name] = _file_matches(folder/name, expected)
    stamps = dict(r10=info['evidence_sha256'], plan=plan_hash, saved=saved_hash, coverage=cov_hash,
                  standard=paths, exports=exports)
    return dict(links=links, plan_sha256=plan_hash, saved_sha256=saved_hash, coverage_sha256=cov_hash,
                standard_files=len(paths), replay_files=len(exports)-3, generated_sha256=trial.bore.digest(stamps))


def _match_history(info, case, assets, reference, chosen, source, package):
    """R10 recomputes these fields on the new ordinary root without any substitution."""
    _same(case, chosen, '新批普通单件')
    _same(assets, package['assets'], '新历史与冻结安装的实现和资源')
    frozen = package['snapshot']
    for field in ('route', 'key', 'line', 'stage_lines'):
        _same(info[field], reference[field], '历史单件排程 '+field)
    _same([r['name'] for r in info['rows']], _NAMES, '新历史工序顺序')
    _same(info['sources']['part_sha256'], source['part_sha256'], '新历史输入零件')
    for field in ('manifest', 'script', 'implementation_sha256'):
        _same(info['sources'][field], frozen[field], '新历史生成来源 '+field)
    for field in ('resources', 'line', 'case_sha256'):
        _same(info['sources'][field], reference['sources'][field], '新旧普通件来源 '+field)
    _require(info['usable_as_probe'] is False, '普通基线不得作为 probe')


def _root(path, home, case, history, suite):
    root = _absolute(path)
    _require(root.parent == home/'runs' and root != history and not suite.is_relative_to(root)
             and re.fullmatch(r'[0-9]+_'+re.escape(case['key']), root.name), '须为独立新批次及另行指定的测前清单')
    _require(root.is_dir(), '未找到独立普通批次', 'incomplete')
    return root


def _input_stamp(reference, private, suite_hash, generated_suite, package, expected):
    stamp = trial.bore.digest(dict(reference=reference['evidence_sha256'], route=reference['route'],
                                   source=private, suite=suite_hash, generated_suite=generated_suite, package=package))
    if expected is not None:
        _require(expected == stamp, '测前与测后来源有变化', 'digest_mismatch')
    return stamp


def verify(command, history, *, kit, source, suite, expected_snapshot_sha256, expected_reference_sha256,
           root=None, expected_inputs_sha256=None, expected_generated_sha256=None, inspect_archive=False):
    out = dict(diagnostics._boundary(), state='blocked', command=command, ordinary_inputs_ready=False,
               usable_as_r10_history=False, usable_as_probe=False, reopened_verified=False)
    phase = 'reference'
    try:
        _require(command in ('before', 'after'), '只接受普通测前或测后审查')
        _require(type(inspect_archive) is bool and (not inspect_archive or
                 (command == 'after' and expected_generated_sha256 is not None)),
                 '历史只读核验必须提供已生成批次的独立摘要')
        history = _absolute(history)
        home = history.parents[1]
        _require(history.parent == home/'runs', '历史必须位于主控 runs 下')
        _sha(expected_reference_sha256, '独立固定的 R10 历史摘要')
        ref, case, old_assets = trial._history(history)
        _require(ref['evidence_sha256'] == expected_reference_sha256, '历史回执摘要不符', 'digest_mismatch')
        out.update(reference_sha256=ref['evidence_sha256'], key=ref['key'], line=ref['line'],
                   expected_route=ref['route'], expected_operations=[r['name'] for r in ref['rows']])
        _same(out['expected_operations'], _NAMES, '历史单件工序范围')
        phase = 'ordinary_suite'
        suite = _absolute(suite)
        items, selection_hash = _read(suite, list)
        chosen = _case(items, case, ref['line'])
        if command == 'after':
            root = _root(root, home, chosen, history, suite)
            _sha(expected_inputs_sha256, '测前核对摘要')
        else:
            _require(root is expected_inputs_sha256 is expected_generated_sha256 is None, '测前不得预置测后结果')
        phase = 'source'
        private = _source(_absolute(source), chosen, ref['sources']['part_sha256'])
        out['source'] = private
        phase = 'package'
        package, entry = _package(home, kit, expected_snapshot_sha256, old_assets, out,
                                  inspect_archive=inspect_archive)
        phase = 'input_binding'
        generated_suite = _suite_hash(chosen)
        out['inputs_sha256'] = _input_stamp(ref, private, selection_hash, generated_suite,
                                             package, expected_inputs_sha256)
        out['suite_sha256'] = selection_hash
        if command == 'before':
            out.update(state='ordinary_inputs_only', ordinary_inputs_ready=True)
            return out
        request = _request(root, chosen, private, package['snapshot'], generated_suite, package['journal'])
        _ordinary_only(root, request)
        phase = 'r10_history'
        actual, test, assets = trial._history(root)
        _match_history(actual, test, assets, ref, chosen, private, package)
        # Pass the new history to the original R10 package check unchanged.
        _same(trial._kit(home, kit, entry, assets), request['manifest'], 'R10 新批实际安装')
        out['r10'] = actual
        phase = 'generated_bytes'
        generated = _generated(root, actual, test, private, package['snapshot'], assets)
        out['generated'] = generated
        if expected_generated_sha256 is not None:
            _require(generated['generated_sha256'] == expected_generated_sha256, '另行封存的生成摘要不符',
                     'digest_mismatch')
        out.update(state='ordinary_history_only', usable_as_r10_history=True)
    except trial._ERRORS as exc:
        out.update(phase=phase, state=getattr(exc, 'state', 'invalid'), reason=str(exc)[:400])
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    before = commands.add_parser('before', help='Check one ordinary suite before generation')
    after = commands.add_parser('after', help='Check the new independent ordinary batch against the precheck')
    after.add_argument('root', type=Path)
    after.add_argument('--expected-inputs-sha256', required=True)
    after.add_argument('--expected-generated-sha256', help='Optional independent pin for a later repeated audit')
    for p in (before, after):
        p.add_argument('--history', required=True, type=Path, help='Earlier ordinary reference batch')
        p.add_argument('--expected-reference-sha256', required=True, help='R10 evidence_sha256 of that reference')
        p.add_argument('--kit', required=True)
        p.add_argument('--expected-snapshot-sha256', required=True)
        p.add_argument('--source', type=Path, required=True)
        p.add_argument('--suite', type=Path, required=True, help='Independent planned ordinary single-case suite')
    result = verify(**vars(parser.parse_args(argv)))
    print(json.dumps(result, ensure_ascii=True, allow_nan=False, indent=2))
    return 0 if result['state'] in ('ordinary_inputs_only', 'ordinary_history_only') else 2


if __name__ == '__main__':
    raise SystemExit(main())
