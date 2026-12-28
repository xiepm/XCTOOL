"""Read-only precheck for nx_serial's isolated bore probe and pinned sync.

Use the historical single-bore batch as an input reference. It cannot stand
in for a new probe. No journal import, NX calls, output writes or NC release.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re

import verify_trial_parameters as receipts
import WorkbenchBoreFeedProof as bore
import WorkbenchBoreFinish as finish
import WorkbenchCsvBores as bores
import WorkbenchCsvMilling as milling
from WorkbenchSpindle import blocks

_MODULES = ('WorkbenchCurrent', 'WorkbenchOriginal', 'WorkbenchBoreFinish',
            'WorkbenchCsvMilling', 'WorkbenchBoreFeedProof')
_ERRORS = (ValueError, TypeError, OSError, KeyError, IndexError, AttributeError,
           ArithmeticError, RecursionError, SyntaxError, ImportError, RuntimeError)


def _need(ok, reason):
    if not ok:
        raise ValueError(reason)


def _file(path):
    return finish._trial_file(path)


def _hash(path):
    # Stream only explicitly selected private inputs. Never follow paths from
    # input.json to a source part, a saved copy, a machine or an IPW.
    _need(path.is_file() and path.resolve() == path and path.stat().st_size > 0,
          '文件缺失、为空或越界 ' + path.name)
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(65536), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _standard(folder, state, shots):
    """The six historical exports have no obligation to contain SPINDL."""
    events = state['csv_frame']['steps'] + state['auxiliary']
    names = [s['name'] for s in shots]
    _need(names == state['operations'] == [e['name'] for e in events]
          and all(re.fullmatch('[A-Za-z0-9_]+', n) for n in names)
          and all(e['retained'] is True for e in events), '工序顺序或留存状态不符')
    paths, individual, original = {}, {}, {}
    for key, order, owner in ([(e['name'], [e['name']], e) for e in events] +
                              [('original', names[:3], state['original']), ('cleanup', names, state['cleanup'])]):
        raw, paths[key] = _file(folder / (key + '.cls'))
        receipts._same(paths[key], owner['clsf_sha256'], key + ' 刀位摘要')
        lines = raw.decode('gb18030').splitlines()
        active = None
        for name, sec in blocks(lines, order, False).items():
            i = names.index(name)
            driver, ev = shots[i]['drivers'], events[i]
            words = sec['core']
            _need(words[0] == 'TOOL PATH/' + name + ',TOOL,' + driver['tool']
                  and len(set(sec['spindle'])) <= 1
                  and all(bore._same(rpm, driver['values']['4005']) for rpm in sec['rpm']),
                  '标准刀位刀具或转速冲突 ' + name)
            bore._feed_words(words, driver['values']['17'][0])
            loads = [w for w in words if w.startswith('LOAD/')]
            if loads:
                _need(len(loads) == 1 and not any(w.startswith(('GOTO/', 'FROM/', 'CIRCLE/', 'CYCLE/'))
                                                  for w in words[:words.index(loads[0])]), '换刀位置异常 ' + name)
                active = driver['tool'], loads[0]
            _need(active == (driver['tool'], 'LOAD/TOOL,%d,ADJUST,%d' % tuple(driver['numbers'])),
                  '未绑定刀号或补偿号 ' + name)
            core = [w for w in words if not w.startswith('LOAD/')]
            if key == name:
                event = dict(ev, source=events[2]['source']) if i == 3 else ev
                tool, = [t for t in state['tools'] if t['source_id'] == ev['tool']]
                receipts._same(milling.validate_path(lines, event, tool), ev['levels_mm'], name + ' 切削层')
                individual[name] = core
            else:
                _need(core == individual[name], '组合与逐道运动不符 ' + name)
                if key == 'original':
                    original[name] = words
                elif name in original:
                    _need(words == original[name], '孔侧精修改变原三道刀位 ' + name)
    return paths


def _observations(ops, state, plan):
    """The source catalog excludes the derived pass. Keep all four in the audit."""
    from WorkbenchCsvFrame import require_guard
    steps = state['csv_frame']['steps']
    catalog = receipts._unique_index(steps, 'name', '原表工序')
    wall = finish._source(state)
    _need(finish.closes(state, wall), '精修前后父工序、刀位或余量不符')
    child, = state['auxiliary']
    events = steps + [child]
    _need(len(events) == len(ops) == 4, '孔铣工序数不符')
    result = []
    for ev, op in zip(events, ops):
        require_guard(ev)
        r, actual = op['record'], ev['actual']
        _need(ev['name'] == op['id'] == ev['full']['source'] and not ev.get('rolled_back')
              and ev['full']['production_release'] is False and ev['full']['matched'] is True
              and ev['full']['passed'] is True and ev['full']['parents'][2] == r['tool']
              and ev['raw_diagnostics'] == [], '逐道回放或刀具不符')
        if ev is child:
            bores.verify_depth(plan, dict(child, source=wall['source']))
        else:
            bores.verify_depth(plan, ev)
            bores.verify_preceding(ev, catalog, state['original_operations'])
        native = {v['id']: v for v in op['native']}
        _need(len(native) == len(op['native']) and native.keys() >= bore._REQUIRED | bore._TYPES.keys()
              and native.keys() & receipts.process._FEEDS.keys() == set(bore._FEEDS), '缺少原生驱动或进给槽')
        inherited = {k for k in bore._TYPES if native[k]['inherited'] is True}
        _need(inherited.isdisjoint({17, 4003, 4004, 4005, 4008}), '原生转速或名义值不可独立核对')
        values = {str(k): native[k]['value'] for k in bore._TYPES if k not in bore._NOMINAL}
        _need(all(type(values[str(k)]) is int for k in bore._INTS)
              and all(values[str(k)] == 0 for k in (201, 4008, 4011, 4012, 4014, 4015, 7200, 19800))
              and values['4013'] == 1 and values['4009'] == values['4010'] == '', '主轴或补偿覆盖状态异常')
        for k in bore._FEEDS:
            rate, unit = values[str(k)]
            _need(bore.finite_number(rate) and rate >= 0
                  and unit in {receipts.process._UNITS[v] for v in ('1', '3', '4')}, '进给单位或数值异常 UF%d' % k)
        drivers = dict(tool=r['tool'], uid=r['tool_id'], d=r['d'], z=r['flutes'], values=values,
                       required=sorted(native), inherited=sorted(inherited), pattern=ev['depth_control'],
                       step=actual['level_count' if ev['depth_control'] == 'LevelCount' else 'depth_per_cut'],
                       stock=[actual['side_stock'], actual['floor_stock']],
                       numbers=[native[k]['value'] for k in (1038, 1040)])
        result.append(dict(name=op['id'], drivers=drivers, after=[native[k]['value'] for k in bore._NOMINAL]))
    return result


def _history(root):
    summary = {}
    folder, docs, batch, hashes = receipts._receipts(root, summary)
    _need(batch and folder.resolve() == folder and folder.parents[4] == root
          and summary['matched'] == summary['bound_operations'] == summary['table_operations'] == 4
          and summary['conditional_not_executed'] == summary['unresolved_operations'] == 0,
          '需要唯一、完整的四道原表钢件历史批次')
    plan, pre, state = docs['plan'], docs['preflight'], docs['stages']
    request, test = batch['input'], batch['suite'][0]
    _need(request['argv'][7:] == ['0', '1', 'save-review-copy'] and not test.get('isolated')
          and 'bore_feed' not in test and docs['current']['mode'] == '匹配工序', '需原始单件原表基准')
    bore.batch_id(request, folder)
    for doc in (batch['run'], docs['current']):
        _need(doc['held'] == doc['pending'] == doc['unresolved'] == [] and doc['warnings'] == {}
              and doc['replay']['passed'] == doc['operations']
              and doc['replay']['pending'] == doc['replay']['transient'] == [], '基准回放未闭合')
    for doc in (batch['run'], docs['current'], batch['review']):
        receipts._same(doc['scan'], dict(stock=0, missing=0, boundary_or_nonmanifold_edges=0), '历史采样')
    item, = bores.sequence(plan['process_lookup'])
    selection = (test['target'], item['source']['line'])
    row, records, route = bore._scope(plan, pre, selection)
    sources = bore.sources(plan, request, selection, test, 'probe', None)
    _need(milling.eligible(row) and not bores.cycles.drills.group(row)
          and all(float(a['parameter_source']['side_stock']) == -200. for a in row['stages'])
          and [r['name'] for r in records] == state['operations'], '未绑定原表继承孔精修')
    pre_bytes = json.dumps(pre, ensure_ascii=False, allow_nan=False).encode()
    receipts._same(hashlib.sha256(pre_bytes).hexdigest(), hashes['preflight'], '诊断入口预检序列化')
    ops = docs['parameters']['operations']
    # Validate only post-path observations from the archive. Never generate a
    # trial report, a hypothetical pre-commit snapshot or any missing export.
    shots = _observations(ops, state, plan)
    rows = []
    for op, shot, planned in zip(ops, shots, records):
        bore._native_digest(op, shot, False)
        d = shot['drivers']
        step = d['step']
        _need(d['values']['4005'] == planned['rpm'] and d['values']['17'] == [planned['feed'], 'mm/min']
              and d['stock'] == [planned['wall_stock'], planned['floor_stock']]
              and (type(step) is int and step == 1 if planned['axial_mode'] == 'LevelCount'
                   else step == planned['stepdown']), '驱动与四道排程不符 ' + op['id'])
        proof = receipts.evidence.fixed_rpm_evidence(op['native'], op['record'])
        rows.append(dict(name=op['id'], source_tool=planned['tool'], tool=d['tool'], d=d['d'], z=d['z'],
                         inherited_feeds=sorted(set(d['inherited']).intersection(bore._FEEDS)),
                         rpm=planned['rpm'], feed_mm_min=planned['feed'], axial=d['pattern'], step=step,
                         stored_vc=proof['stored_vc'], calculated_vc=proof['calculated_vc'],
                         stored_fz=proof['stored_fz'], calculated_fz=proof['calculated_fz']))
    paths = _standard(folder, state, shots)
    replay, replay_hash = receipts._diagnostic(folder / 'current_full' / 'checks.json')
    receipts._same(replay_hash, docs['current']['replay']['sha256'], '历史逐道回放摘要')
    bore.check_replay(replay, dict(shots=shots, paths=paths))
    kit = Path(request['argv'][3])
    refs = {role: Path(v['path']).relative_to(kit).as_posix()
            for role, v in plan['workbench_binding']['resources'].items()}
    receipts._same(dict(test['selection']), {k: 'installed::' + Path(v).stem for k, v in refs.items()},
                   '基准资源选择')
    _need(len(test['selection']) == len(refs) and all(ref.startswith('runtime/installed/')
          and Path(ref).suffix in ('.ms', '.csv') for ref in refs.values()), '基准资源不完整或越界')
    assets = {refs[k]: v for k, v in sources['resources'].items()}
    assets['runtime/xc/complex_cam.py'] = sources['implementation_sha256']
    template = row['stages'][0]
    assets['runtime/xc/reference/MS_NXTOOLS/Template/Cam/HoleAutoCam/DK-45.prt'] = template['native_sha256']
    info = dict(key=test['key'], line=selection[1], stage_lines=[a['line'] for a in row['stages']],
                plan_status=plan['status'], route=route, rows=rows, native=summary['summary']['native'],
                unread=summary['summary']['unread'], pending=summary['pending'], standard_paths=paths,
                standard_spindle_missing=summary['standard_clsf']['missing_spindle'],
                missing_conditions=summary['missing_conditions'], sources=sources,
                evidence_sha256=summary['evidence_sha256'], usable_as_probe=False)
    return info, test, assets


def _chain(tree, function, *expressions, diagnostic=False):
    """Static presence and order of the reviewed handoffs. Never import a journal."""
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function]
    _need(len(found) == 1, '入口缺失或重复 ' + function)
    fn = found[0]
    if diagnostic:
        defaults = dict(zip((k.arg for k in fn.args.kwonlyargs), fn.args.kw_defaults))
        v = defaults.get('bore_diagnostic')
        _need(isinstance(v, ast.Constant) and v.value is None, function + ' 缺少默认关闭的显式上下文')
    nodes = [n for n in ast.walk(fn) if isinstance(n, (ast.Assign, ast.Call, ast.Return))]
    prior = -1
    for code in expressions:
        expected = ast.parse(code).body[0]
        if isinstance(expected, ast.Expr):
            expected = expected.value
        matches = [n for n in nodes if type(n) is type(expected) and n.lineno > prior
                   and ast.dump(n) == ast.dump(expected)]
        _need(len(matches) == 1, function + ' 缺少唯一顺序接点 ' + code[:70])
        prior = matches[0].lineno


def _reviewer(project):
    """Flag the known mixed-catalog call in an otherwise wired checkout."""
    def function(path, name):
        tree = ast.parse(_file(project / path)[0])
        fn, = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
        return ast.unparse(fn)

    guard = function('src/WorkbenchCsvBores.py', 'verify_preceding')
    review = function('scripts/verify_trial_parameters.py', '_bore_shots')
    if ('len(family) == len(keys)' in guard and "'derived_from' not in" in guard
            and "events = state['csv_frame']['steps'] + state['auxiliary']" in review
            and 'by_name = _unique_index(events,' in review and 'bores.verify_preceding(event, by_name,' in review):
        return '主控验收器把派生精修并入只允许原表行的前序清单，需分开核对后再验收 probe'
    return None


def _wiring(project):
    launcher, serial = _file(project.parent / 'nx_serial.py')
    tree = ast.parse(launcher)
    _chain(tree, 'prepare', "script=root/'integration/tests/NxCouponCam.py'")
    _chain(tree, 'trial', "dump(suite,[item])",
           "cmd=list(map(str,[nx/'NXBIN/run_journal.exe',script,'-args',kit,folder,suite,result,0,1,"
           "'save-review-copy']))",
           "dump(w/'input.json',dict(part=str(part),part_sha256=digest,manifest=sha(kit/'payload.sha256'),"
           "script=sha(script),mem=mem,argv=cmd))")
    journal, script = _file(project / 'tests/NxCouponCam.py')
    tree = ast.parse(journal)
    _chain(tree, 'bore_options', "spec=test['bore_feed']",
           "request=json.loads(bf._trial_file(here/'input.json')[0])",
           "args=dict(mode=spec['mode'], selection=(test['target'], spec['line']), request=request)",
           "args.update(control=json.loads(bf._trial_file(sealed)[0]), expected_sha256=spec['probe_sha256'])",
           "return dict(bore_diagnostic=dict(args=args))")
    _chain(tree, 'run', 'options=bore_options(sess,suite,test,out,batch,log)',
           'info=current.generate(ctx,nx,dest,batch_directory=batch,**options)')
    hooks = {}
    for name in _MODULES:
        raw, hooks[name] = _file(project / 'src' / (name + '.py'))
        tree = ast.parse(raw)
        forward = "**({'bore_diagnostic':bore_diagnostic} if bore_diagnostic is not None else {})"
        mount = "**({'mounted':mounted} if mounted is not None else {})"
        if name == 'WorkbenchCurrent':
            _chain(tree, 'generate', 'return _generate(ctx,nx,root,batch_directory=batch_directory,'
                   + forward + ')', diagnostic=True)
            _chain(tree, '_generate', 'source._generate(part,nx,routed,folder,csv_frames=csv,whole=whole,'
                   'planar_only=planar,' + mount + ',' + forward + ')',
                   "process.attach(part,nx,ops,result,plan,{q['name']:q for q in source_entries(result)},"
                   "folder,info,[name for name,_ in original.values()],protected_groups)",
                   "bore_diagnostic['sealed_sha256']=bf.seal_feed_trial(bore_diagnostic['trial'],folder,info)",
                   diagnostic=True)
        elif name == 'WorkbenchOriginal':
            _chain(tree, '_generate', '_generate_checked(part,nx,r,folder,csv_frames=csv_frames,'
                   'planar_only=planar_only,whole=whole,' + mount + ',' + forward + ')', diagnostic=True)
            _chain(tree, '_generate_checked', 'pre=finish.schedule(part,r,frame_rows,sources)',
                   'schedule.seal(pre,folder,result)', 'schedule.bind_guard(ctx,nx,r,result,folder,pre)',
                   "ctx['slot_resources']=r['workbench_binding']['resources']",
                   "bore_diagnostic['trial']=finish.begin_feed_trial(ctx,nx,folder,r,pre,**bore_diagnostic['args'])",
                   'frame.append(ctx,nx,frame_rows[len(outer):],sources,folder,result,ops,flush,offset=len(outer))',
                   'finish.finish(ctx,nx,folder,result,ops,r,flush)', diagnostic=True)
        elif name == 'WorkbenchBoreFinish':
            _chain(tree, 'begin_feed_trial', "ctx['bore_feed_trial']=trial")
            _chain(tree, 'finish', 'mill.make(ctx,nx,row,wall["source"],ev)',
                   '_finish_feed_trial(ctx,nx,folder,state,ops)')
            _chain(tree, '_finish_feed_trial', "trial.finish(state,bore.read_exports(folder,state['operations']))")
            _chain(tree, 'seal_feed_trial', 'bore.seal(trial.report,json.loads(raw),control=trial.control)',
                   "_write_trial(trial.directory/'sealed.json',sealed)")
        elif name == 'WorkbenchCsvMilling':
            _chain(tree, 'make', "trial=ctx['bore_feed_trial']", 'trial.prepare(ctx,nx,b,op,ev,inherit=inherit)',
                   'cc._core._commit(b)', 'trial.verify(ctx,nx,b,op,ev)')
        else:
            trial, = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Trial']
            for method in ('prepare', 'verify', 'finish'):
                _chain(trial, method)
            _chain(tree, 'seal')
    return dict(script=script, launcher=serial, hooks=hooks, review_conflict=_reviewer(project))


def _kit(controller, tag, entry, assets):
    _need(type(tag) is str and re.fullmatch('[A-Za-z0-9_-]+', tag), '需指定主控私有安装包名')
    kit = controller / 'kits' / tag
    _need(kit.resolve() == kit and not (kit / 'src').exists(), '安装包越界或有优先加载的 src')
    install = receipts._diagnostic(kit / 'installation.json')[0]
    data, manifest = _file(kit / 'payload.sha256')
    _need(install.get('Isolated') is True and install['Manifest'].lower() == manifest, '非隔离包或清单摘要不符')
    files = {}
    for line in data.decode('utf8').splitlines():
        digest, rel = line.split('  ', 1)
        _need(rel not in files, '清单路径重复 ' + rel)
        files[rel] = digest
    for name in reversed(_MODULES):
        rel = 'src/' + name + '.py'
        _need(rel in files and files[rel] == entry['hooks'][name] ==
              _hash(kit / 'dist/v0523' / Path(rel).name), '安装缺入口或与审查源码不符 ' + name)
    for rel, digest in assets.items():
        path = kit / rel
        _need(path.is_relative_to(kit) and '..' not in path.parts and files.get(rel) == digest == _hash(path),
              '原表、刀库、母版或实现摘要不符 ' + rel)
    return manifest


def _source(folder, test, expected):
    _need(folder is not None, '需指定主控选定的私有试件目录')
    folder = Path(folder).resolve()
    part = folder / test['part']
    _need(part.parent == folder and part.suffix.lower() == '.prt', '试件文件名无效')
    meta = receipts._diagnostic(part.with_suffix('.json'))[0]
    _need(meta['part_sha256'] == expected == _hash(part), '试件与基准或入库摘要不符')
    return expected


def _spec(suite, base, line, mode, pin):
    _need(type(suite) is list and len(suite) == 1 and type(suite[0]) is dict, '只接受一份独立单件清单')
    test = suite[0]
    _need('bore_feed' in test, '未指定 bore_feed，入口会走普通生成')
    opt = test['bore_feed']
    _need(not test.get('isolated') and type(opt) is dict and mode in ('probe', 'sync')
          and opt.get('mode') == mode and type(opt.get('line')) is int and opt['line'] == line > 0,
          '批处理类型、诊断模式或孔表块行不符')
    _need(re.fullmatch('[0-9a-f]{64}', test['target']) and test['key'] == test['target'][:12] + '_' + str(line),
          '目标表与批次键不符')
    receipts._same({k: v for k, v in test.items() if k != 'bore_feed'}, base, '试件、选表、毛坯与来源清单')
    if mode == 'probe':
        _need(set(opt) == {'mode', 'line'} and pin is None, 'probe 不得夹带同步选项')
    else:
        _need(set(opt) == {'mode', 'line', 'probe_batch', 'probe_sha256'}
              and type(opt['probe_batch']) is str and re.fullmatch('[A-Za-z0-9_-]+', opt['probe_batch']),
              '缺独立对照批次或批次名不合法')
        receipts._sha(pin, '另行指定的 probe 封存摘要')
        receipts._same(opt['probe_sha256'], pin, '独立固定的 probe 摘要')
    return opt


def _control(history, spec, base, pin, entry, manifest):
    peer = history.parent / spec['probe_batch']
    _need(peer.resolve() == peer and peer != history, '不可将历史基准或别名当作 probe')
    proof = receipts.verify_bore(peer, probe_sha256=pin)
    _need(proof['state'] == 'bore_probe_review' and proof['production_release'] is False
          and proof['simulation_only'] is True, '缺真实完整 probe · ' + proof.get('reason', proof['state']))
    data = proof['probe']
    _need(data['sealed_sha256'] == pin and data['batch'] == bore.digest(str(peer).casefold())
          and data['mode'] == 'probe' and data['route'] == base['route'], '对照摘要、批次或排程不符')
    # An ordinary successful run or a seal by itself must never arm sync.
    _need(entry and manifest, '缺少可比对的候选入口或隔离包')
    _need(not entry['review_conflict'], entry['review_conflict'])
    expected = dict(base['sources'], script=entry['script'], manifest=manifest)
    receipts._same(data['sources'], expected, '对照与候选的输入件、资源、实现、清单或脚本')
    test, = receipts._read(peer / 'suite.json', list)[0]
    receipts._same(test['bore_feed'], dict(mode='probe', line=base['line']), '显式只读对照选项')
    request = receipts._diagnostic(peer / 'input.json')[0]
    _need(request['argv'][7:] == ['0', '1', 'save-review-copy']
          and Path(request['argv'][1]) == history.parents[1] / 'integration/tests/NxCouponCam.py',
          '对照缺少同一诊断入口或独立试算副本')
    _need(data['nominal_pairs_matched'] < 4, '对照四道已一致，无偏离可验证同步')
    return data['sealed_sha256']


def verify(history, *, mode='probe', kit=None, source=None, suite=None, probe_sha256=None):
    """Accumulate independent reasons without touching any NX runtime or report."""
    result = dict(mode=mode, ready_for_batch=False, nx_started=False, native_verified=False,
                  simulation_only=True, production_release=False, issues=[])

    def check(stage, call):
        try:
            return call()
        except _ERRORS as exc:
            result['issues'].append(dict(stage=stage, reason=str(exc)[:320]))
            return None

    root = Path(history).resolve()
    controller = root.parent.parent
    archive = check('missing_parameters', lambda: _history(root))
    entry = check('missing_entry', lambda: _wiring(controller / 'integration'))
    if entry:
        result['entry'] = entry
    if archive:
        base, test, assets = archive
        result['history'] = base
        result['source_sha256'] = check('source_unverified',
                                        lambda: _source(source, test, base['sources']['part_sha256']))
        if entry:
            manifest = check('kit_unverified', lambda: _kit(controller, kit, entry, assets))
            result['manifest'] = manifest
        else:
            manifest = None
        if suite is None:
            result['issues'].append(dict(stage='missing_options', reason='缺计划使用的独立试算清单 --suite'))
        else:
            data = check('invalid_suite', lambda: receipts._read(Path(suite), list))
            if data:
                items, result['suite_sha256'] = data
                options = check('invalid_options', lambda: _spec(items, test, base['line'], mode, probe_sha256))
                if options and mode == 'sync':
                    result['probe_sha256'] = check('sync_unproved', lambda: _control(
                        root, options, base, probe_sha256, entry, manifest))
    result['ready_for_batch'] = not result['issues']
    result['state'] = mode + '_inputs_ready' if result['ready_for_batch'] else result['issues'][0]['stage']
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('history', type=Path, help='Historical baseline directory under controller/runs')
    parser.add_argument('--mode', choices=('probe', 'sync'), default='probe')
    parser.add_argument('--kit', help='Private installed kit tag under controller/kits')
    parser.add_argument('--source', type=Path, help='Private input folder supplied to nx_serial')
    parser.add_argument('--suite', type=Path, help='Explicit single-case input JSON for the next run')
    parser.add_argument('--probe-sha256', help='Independently pinned canonical digest for sync')
    result = verify(**vars(parser.parse_args(argv)))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    return 0 if result['ready_for_batch'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
