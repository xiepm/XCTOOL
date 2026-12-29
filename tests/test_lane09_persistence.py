"""Save/reopen the workbench's public and private routes without NX or a user part."""
import ast
import inspect
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

import WorkbenchActions as actions
import WorkbenchDatum as datum
import WorkbenchP4Batch as batch
import WorkbenchPersistence as persistence
import WorkbenchProcess as process
import WorkbenchQuick as quick
from WorkbenchP4DisplayTests import fixture as files, session as display_session
from WorkbenchStationsTests import sample


@pytest.mark.parametrize('original', [False, True])
@pytest.mark.parametrize('fault', ['load', 'missing_load', 'partial', 'count', 'dirty', 'absent',
                                   'missing_count', 'switch', 'stale', 'reopen', 'unloaded', 'dispose'])
def test_display_failure_stays_off_result_page(tmp_path, monkeypatch, original, fault):
    names, receipt = files(tmp_path, original)
    before = {p: persistence.digest(p) for p in tmp_path.rglob('*') if p.is_file()}
    nx, session = display_session(monkeypatch, tmp_path, names)
    open_copy = session.Parts.OpenBaseDisplay
    disposed = []

    def opening(filename):
        part, load = open_copy(filename)
        index = len(session.opened)
        load.Dispose = lambda: disposed.append(index)
        if fault == 'load' or fault == 'reopen' and index == 2:
            load.NumberUnloadedParts = 1
        if fault == 'unloaded' and index == 2:
            part.IsFullyLoaded = False
        saving = part.Save

        def save(*args):
            if fault == 'absent':
                return None
            if fault == 'stale':
                part.IsModified = False
                status = NS(NumberUnsavedParts=0)
            else:
                status = saving(*args)
            if fault == 'partial':
                status.NumberUnsavedParts = 2
            if fault == 'count':
                status.NumberUnsavedParts = False
            if fault == 'missing_count':
                del status.NumberUnsavedParts
            if fault == 'dirty':
                part.IsModified = True
            if fault == 'switch':
                session.Parts.Display = NS(Tag=part.Tag+1)

            def dispose():
                disposed.append('save')
                if fault == 'dispose':
                    raise RuntimeError('dispose <failed>')
            status.Dispose = dispose
            return status

        part.Save = save
        return part, None if fault == 'missing_load' else load

    session.Parts.OpenBaseDisplay = opening
    assert batch.display_copy(nx, tmp_path, {}, receipt) is None
    again = fault in ('reopen', 'unloaded')
    assert len(session.opened) == (2 if again else 1)
    assert session.Parts.Work is None
    expected = [] if fault == 'missing_load' else [1]
    if fault not in ('load', 'missing_load', 'absent'):
        expected.append('save')
    if again:
        expected.append(2)
    assert disposed == expected
    assert before == {p: persistence.digest(p) for p in before}
    assert not (tmp_path/'display'/'evidence.txt').exists()
    batch.status(tmp_path, 'P4 验证结束，未放行', '原诊断')
    page = (tmp_path/'status.html').read_text('utf8')
    assert 'display_error.txt' in page and 'display/XC_VIEW.prt' not in page
    if fault == 'dispose':
        assert '&lt;failed&gt;' in page and '<failed>' not in page
    if fault == 'partial':
        assert '未保存部件数 2' in page


def test_both_private_worker_paths_use_one_guard():
    tree = ast.parse(inspect.getsource(batch.worker))
    calls = [n.func for n in ast.walk(tree) if isinstance(n, ast.Call)]
    assert sum(isinstance(f, ast.Name) and f.id == '_save_generated' for f in calls) == 2
    assert not any(isinstance(f, ast.Attribute) and f.attr in ('Save', 'OpenBaseDisplay') for f in calls)


@pytest.mark.parametrize('fault', ['ok', 'partial', 'dirty', 'unchanged', 'wrong_path', 'interactive', 'empty'])
def test_private_worker_never_confirms_a_failed_save(tmp_path, fault):
    target = tmp_path/'P4_TEST.prt'
    target.write_bytes(b'blank')
    old = persistence.digest(target)
    calls = []
    part = NS(FullPath=str(target), Tag=8, IsModified=True, Close=lambda *_: calls.append('close'))
    session = NS(IsBatch=fault != 'interactive', Parts=NS(Work=part, Display=part))
    flags = NS(FalseValue=False, CloseModified=False)
    nx = NS(BasePart=NS(SaveComponents=flags, CloseAfterSave=flags, CloseWholeTree=flags, CloseModified=flags))
    if fault == 'wrong_path':
        part.FullPath = str(tmp_path/'other.prt')

    def save(components, close):
        assert components is close is False
        calls.append('save')
        if fault != 'unchanged':
            target.write_bytes(b'' if fault == 'empty' else b'with paths')
        part.IsModified = fault == 'dirty'
        return NS(NumberUnsavedParts=int(fault == 'partial'), Dispose=lambda: calls.append('dispose'))

    part.Save = save
    if fault == 'ok':
        batch._save_generated(nx, session, part, target, old)
        assert calls == ['save', 'dispose']
    else:
        with pytest.raises(ValueError):
            batch._save_generated(nx, session, part, target, old)
        if fault in ('interactive', 'wrong_path'):
            assert calls == [] and persistence.digest(target) == old
        else:
            assert calls == ['save', 'dispose', 'close']


def current_case(tmp_path, monkeypatch, route='current_part'):
    tree, program, front, back, ops = sample()
    part, nx = tree.part, tree.nx
    info = tree.publish(ops)
    for op in ops:
        op.attributes[process.TRIAL] = 'REVIEW'
    tree.setup.CAMOperationCollection[:] = ops
    info.update(production_release=False, status='review', part_name='Example')
    info = json.loads(json.dumps(info))
    target = tmp_path/'Example.prt'
    target.write_bytes(b'blank')
    part.Tag, part.Leaf, part.FullPath, part.IsModified = 69, 'Example', str(target), True
    part.IsFullyLoaded = True
    nx.BasePart = NS(SaveComponents=NS(FalseValue=False), CloseAfterSave=NS(FalseValue=False))
    nx.NXException = RuntimeError
    live = NS(XC=tmp_path/'xc', DATA=tmp_path/'data', get_setup=lambda *_: tree.setup,
              enter_cam=lambda *_: None, row=lambda text, token='': token+'\t'+text)

    def save(*args):
        target.write_bytes(b'revision 1')
        part.IsModified = False
        return NS(NumberUnsavedParts=0, Dispose=lambda: None)

    part.Save = save
    monkeypatch.setattr(actions.xc, 'status_row', lambda *_: '@tool_library\ttest')
    monkeypatch.setattr(actions.xc, 'summary', lambda *_: [])
    monkeypatch.setattr(actions, 'batch_dispatch', lambda *_: [])
    monkeypatch.setattr(datum, 'resolve', lambda *_: NS(Name='MCS'))
    monkeypatch.setattr(datum, 'describe', lambda *_: dict(origin=(0., 0., 0.)))
    path = actions.task_path(live, part)
    state = actions.load_task(path)
    reports = live.XC/'reports'
    if route == 'current_part':
        folder = reports/'Current'/'XC_EXAMPLE'
        record = folder/'current.json'
        entry = dict(mode=route, attempted=True, directory=str(folder), receipt=str(record), result=info)
    else:
        folder = reports if route == 'geometry_automatic' else reports/'SRC_123'
        shown = folder/'Labels_123'
        record = shown/'names.json'
        entry = dict(attempted=True, directory=str(folder), result=dict(xc_display_directory=str(shown)))
        if route == 'geometry_automatic':
            entry.update(mode=route)
        if route == 'source_partial':
            info.update(scope_incomplete=True, incomplete_operations=[info['operations'][0]])
    record.parent.mkdir(parents=True)
    actions.m.write_json(record, info)
    state.update(xc_last_execution=entry)
    state['events'].append(dict(action_id='create', actual_provider='XCTOOL', result=entry))
    actions.m.write_json(path, state)

    def dispatch(action):
        return '\n'.join(actions.dispatch(action, 'XCTOOL', '', live, None, nx, None, part))

    def reopen():
        part.Tag += 900
        for node in tree.nodes.values():
            node.Tag += 2000
        tree.setup.CAMOperationCollection.reverse()

    return NS(tree=tree, part=part, target=target, ops=ops, front=front, back=back, program=program,
              path=path, record=record, info=info, dispatch=dispatch, reopen=reopen)


@pytest.mark.parametrize('route', ['current_part', 'geometry_automatic', 'source', 'source_partial'])
def test_save_and_reopen_match_physical_mounts_not_session_tags(tmp_path, monkeypatch, route):
    obj = current_case(tmp_path, monkeypatch, route)
    saved = obj.dispatch('save')
    assert '文件已保存' in saved and '尚未重开' in saved
    assert '文件摘要与工作台上次保存一致' not in saved
    before = [(op.Name, op.parent.Name, dict(op.attributes)) for op in obj.ops]
    obj.reopen()
    summary = obj.dispatch('refresh')
    assert '2 次装夹、3 道工序的双语名称与归属一致' in summary
    assert '文件摘要与工作台上次保存一致，未放行' in summary
    assert ('仍有工序或范围未完成' in summary) == (route == 'source_partial')
    assert before == [(op.Name, op.parent.Name, dict(op.attributes)) for op in obj.ops]


@pytest.mark.parametrize('fault', ['title', 'station', 'program', 'membership', 'order', 'id', 'trial',
                                   'missing', 'duplicate', 'record', 'foreign', 'digest', 'dirty', 'stale_job', 'load'])
def test_refresh_never_uses_old_save_as_a_name_check(tmp_path, monkeypatch, fault):
    obj = current_case(tmp_path, monkeypatch)
    assert '尚未重开' in obj.dispatch('save')
    obj.reopen()
    op = obj.ops[0]
    if fault == 'title':
        op.Name = 'MILL'
    elif fault == 'station':
        obj.front.Name = 'OP10'
    elif fault == 'program':
        obj.program.Name = 'Changed'
    elif fault == 'membership':
        op.parent = obj.back
    elif fault == 'order':
        obj.front.members.reverse()
    elif fault == 'id':
        del op.attributes[process.ID]
    elif fault == 'trial':
        del op.attributes[process.TRIAL]
    elif fault == 'duplicate':
        obj.tree.setup.CAMOperationCollection.append(op)
    elif fault == 'missing':
        obj.record.unlink()
    elif fault == 'record':
        actions.m.write_json(obj.record, dict(obj.info, status='changed'))
    elif fault == 'digest':
        obj.target.write_bytes(b'unrelated')
    elif fault == 'dirty':
        obj.part.IsModified = True
    elif fault == 'load':
        obj.part.IsFullyLoaded = False
    elif fault == 'foreign':
        state = actions.load_task(obj.path)
        state['xc_last_execution']['receipt'] = str(tmp_path/'current.json')
        actions.m.write_json(obj.path, state)
    elif fault == 'stale_job':
        state = actions.load_task(obj.path)
        state['xc_last_execution'] = dict(mode='p4_batch', attempted=True)
        actions.m.write_json(obj.path, state)
        op.Name = 'DRIFT'
    summary = obj.dispatch('refresh')
    assert '装夹名称待核' in summary and '未放行' in summary
    assert '文件摘要与工作台上次保存一致' not in summary
    assert '双语名称与归属一致' not in summary


@pytest.mark.parametrize('role', ['station', 'op', 'program'])
def test_even_a_matching_tree_requires_both_languages(tmp_path, monkeypatch, role):
    obj = current_case(tmp_path, monkeypatch)
    if role == 'station':
        obj.front.Name = obj.info['stations'][0]['label'] = 'OP10'
    elif role == 'op':
        obj.ops[0].Name = obj.info['labels'][obj.info['operations'][0]] = '（铣削）'
    else:
        obj.program.Name = obj.info['program']['label'] = 'XC_PROGRAM（ABC）'
    actions.m.write_json(obj.record, obj.info)
    state = actions.load_task(obj.path)
    state['xc_last_execution']['result'] = obj.info
    actions.m.write_json(obj.path, state)
    rows = obj.dispatch('save')
    assert '文件已保存' in rows and '双语名称不完整' in rows
    assert '尚未重开' not in rows


@pytest.mark.parametrize('mode', ['p4_batch', 'current_part', 'rolled_back', 'unknown', 'legacy', 'partial'])
def test_quick_does_not_attach_a_queued_private_copy_to_the_open_part(monkeypatch, mode):
    setup = NS(CAMOperationCollection=[], Tag=8)
    part = NS(Tag=5, Bodies=[], CAMSetup=setup)
    session = NS(Parts=NS(Display=part), IsCamSessionInitialized=lambda: True, IsBatch=False,
                 SetUndoMark=lambda *_: 1)
    nx = NS(Session=NS(GetSession=lambda: session, MarkVisibility=NS(Visible=1)))
    live = NS(get_setup=lambda *_: setup, enter_cam=lambda *_: None)
    attached = []
    actual = mode if mode in ('p4_batch', 'current_part') else 'geometry_automatic'
    result = {
        'rolled_back': dict(rolled_back=True, xc_display_directory='stale'),
        'unknown': dict(xc_display_error='failed_state_unknown'),
        'legacy': dict(ok=True, xc_display_directory='new'),
        'partial': dict(generation_committed=True, scope_complete=False, xc_display_directory='new')
    }.get(mode, {})
    notice = 'worker pending' if mode == 'p4_batch' else mode

    def run(c, trial, live, nx, **kwargs):
        trial['xc_last_execution'] = dict(mode=actual, attempted=True, result=result)
        return [notice]

    monkeypatch.setitem(sys.modules, 'WorkbenchAutoCam', NS(run=run))
    monkeypatch.setitem(sys.modules, 'WorkbenchStrategy', NS(context=lambda *_: {}, rear=lambda _: False))
    monkeypatch.setitem(sys.modules, 'WorkbenchMachine', NS(select=lambda *_: True))
    monkeypatch.setattr(quick, 'proposal', lambda *_: {'events': []})
    monkeypatch.setattr(quick, 'start', lambda *_: (setup, True))
    monkeypatch.setattr(quick, 'prepare', lambda *a, **kw: ('review', {}))
    monkeypatch.setattr(actions, 'batch_dispatch', lambda a, *_: attached.append(a) or ['\tattached'])
    state = {}
    rows = quick.launch(part, nx, live, None, state)
    assert state['events'][-1]['result']['mode'] == actual
    current = mode in ('legacy', 'partial', 'current_part')
    assert (rows, attached) == (([notice, 'attached'], ['existing']) if current else ([notice], []))


@pytest.mark.parametrize('mode', ['p4_batch', 'current_part', 'cancel', 'source'])
def test_manual_ignores_previous_completion_on_cancel_or_private_launch(tmp_path, monkeypatch, mode):
    obj = current_case(tmp_path, monkeypatch)
    obj.dispatch('save')
    calls = []

    def dialog(c, state, live, nx):
        if mode != 'cancel':
            entry = dict(attempted=True)
            if mode != 'source':
                entry['mode'] = mode
            else:
                entry['result'] = dict(ok=True, xc_display_directory='new')
            state['xc_last_execution'] = entry
        return ['\tresult']

    monkeypatch.setattr(datum, 'output', lambda *_: None)
    monkeypatch.setattr(actions.xc, 'auto_dialog', dialog)
    monkeypatch.setattr(actions.xc, 'source_dialog', dialog)
    monkeypatch.setattr(actions, 'batch_dispatch', lambda a, *_: calls.append(a) or [])
    obj.dispatch('source_create' if mode == 'source' else 'manual_create')
    current = mode in ('current_part', 'source')
    assert calls == (['begin', 'batch'] if current else ['begin'])
    assert ('saved_part_sha256' in actions.load_task(obj.path)) is (not current)


@pytest.mark.parametrize('original', [True, False])
@pytest.mark.parametrize('fault', ['ok', 'op', 'station', 'dirty', 'XC_VIEW.prt', 'names.json',
                                   'named.cls', 'reopened.cls', 'parameters.json', 'evidence', 'incomplete'])
def test_display_refresh_uses_the_private_reopen_not_a_workbench_task(tmp_path, monkeypatch, original, fault):
    folder = tmp_path/'reports'/'P4'/'P4_NEW'
    folder.mkdir(parents=True)
    names, receipt = files(folder, original)
    nx, session = display_session(monkeypatch, folder, names)
    trained_open = session.Parts.OpenBaseDisplay
    opened = []

    def open_copy(filename):
        pair = trained_open(filename)
        opened.append(pair[0])
        return pair

    session.Parts.OpenBaseDisplay = open_copy
    assert batch.display_copy(nx, folder, {}, receipt)
    part = opened[1]
    dest = folder/'display'
    assert 'display/XC_VIEW.prt' in batch._display_links(folder)
    if fault == 'op':
        part.CAMSetup.CAMOperationCollection[0].Name = 'CHANGED'
    elif fault == 'station':
        part.CAMSetup.CAMOperationCollection[0].GetParent(0).Name = 'CHANGED'
    elif fault == 'dirty':
        part.IsModified = True
    elif fault == 'incomplete':
        part.IsFullyLoaded = False
    elif fault == 'evidence':
        with (dest/'evidence.txt').open('a', encoding='utf8') as f:
            f.write('display/XC_VIEW.prt  duplicate\n')
    elif fault != 'ok':
        (dest/fault).write_bytes(b'changed')
    summary = persistence.names_notice(part, nx, {}, NS(XC=tmp_path))
    if fault == 'ok':
        assert '展示副本与独立重开记录一致，未放行' in summary
        assert '1 次装夹、4 道工序' in summary
    else:
        assert '装夹名称待核' in summary and '重开记录一致' not in summary
        if fault not in ('op', 'station', 'dirty', 'incomplete'):
            links = batch._display_links(folder)
            assert '双语展示副本待核' in links and 'href="display/XC_VIEW.prt"' not in links
    raw = NS(FullPath=str(folder/'P4_TEST.prt'))
    assert '保留内部标识' in persistence.names_notice(raw, nx, {}, NS(XC=tmp_path))


def test_actual_modification_cannot_be_confirmed_by_unchanged_bytes(tmp_path, monkeypatch):
    obj = current_case(tmp_path, monkeypatch)
    assert '尚未重开' in obj.dispatch('save')
    assert '尚未重开' in obj.dispatch('save')  # clean saves can be idempotent
    obj.part.IsModified = True
    with pytest.raises(ValueError, match='修改前后文件未变化'):
        obj.dispatch('save')
    assert 'saved_part_sha256' not in actions.load_task(obj.path)
    assert '磁盘版本待核' in obj.dispatch('refresh')


def test_unverified_legacy_naming_overrides_prior_success(tmp_path, monkeypatch):
    obj = current_case(tmp_path, monkeypatch)
    state = actions.load_task(obj.path)
    state['events'].append(dict(implementation_ref='WorkbenchProcess.finish_legacy',
                                lifecycle_state='UNVERIFIED', result=dict(xc_display_error='命名失败')))
    actions.m.write_json(obj.path, state)
    summary = obj.dispatch('save')
    assert '文件已保存' in summary and '命名失败' in summary and '归属一致' not in summary
    assert '命名失败' in obj.dispatch('refresh')


@pytest.mark.parametrize('fault', ['leaf', 'legacy_directory', 'older_display', 'unrelated'])
def test_no_receipt_from_a_different_part_or_display(tmp_path, monkeypatch, fault):
    obj = current_case(tmp_path, monkeypatch, 'source' if fault == 'legacy_directory' else 'current_part')
    if fault == 'leaf':
        obj.part.Leaf = 'Another'
    elif fault == 'legacy_directory':
        state = actions.load_task(obj.path)
        state['xc_last_execution']['result']['xc_display_directory'] = str(tmp_path/'Labels_COPY')
        actions.m.write_json(obj.path, state)
    else:
        path = tmp_path/'reports'/'P4'/'P4_OLD'/'display'/'XC_VIEW.prt'
        if fault == 'unrelated':
            path = tmp_path/'unrelated'/'XC_VIEW.prt'
        notice = persistence.names_notice(NS(FullPath=str(path), IsFullyLoaded=True), None, {}, NS(XC=tmp_path))
        assert ('重开命名回执' in notice) == (fault == 'older_display')
        return
    assert '装夹名称待核' in obj.dispatch('save')


@pytest.mark.parametrize('fault', ['ok', 'wrong', 'load_error', 'work', 'partial'])
def test_teaching_copy_requires_a_complete_active_load(tmp_path, monkeypatch, fault):
    original = tmp_path/'examples'/'CONTROL.prt'
    original.parent.mkdir()
    original.write_bytes(b'teaching')
    called = []
    live = NS(DATA=tmp_path/'data', enter_cam=lambda *_: called.append('enter'))
    session = NS(Parts=NS())

    def opening(filename):
        assert Path(filename).parent.parent == live.DATA/'Examples'
        assert Path(filename).read_bytes() == original.read_bytes()
        part = NS(FullPath=filename if fault != 'wrong' else str(original), Tag=1,
                  IsFullyLoaded=fault != 'partial')
        session.Parts.Work = part
        session.Parts.Display = part if fault != 'work' else NS(Tag=99)
        return part, NS(NumberUnloadedParts=int(fault == 'load_error'), Dispose=lambda: called.append('dispose'))

    session.Parts.OpenBaseDisplay = opening
    monkeypatch.setattr(actions, 'project_root', lambda: tmp_path)
    monkeypatch.setattr(actions.xc, 'confirm', lambda *_: called.append('confirm'))
    if fault == 'ok':
        result = actions.open_example(live, None, session, 'XCTOOL')
        assert '已打开教学副本' in result[0] and called == ['dispose']+['confirm']*4+['enter']
    else:
        with pytest.raises(ValueError, match='教学副本'):
            actions.open_example(live, None, session, 'XCTOOL')
        assert called == ['dispose'] and not (live.DATA/'Tasks').exists()
    assert original.read_bytes() == b'teaching'


def test_saved_prt_with_failed_task_update_is_not_a_complete_save(tmp_path, monkeypatch):
    obj = current_case(tmp_path, monkeypatch)
    state = actions.load_task(obj.path)
    state['saved_part_sha256'] = persistence.digest(obj.target)
    write = actions.m.write_json
    write(obj.path, state)

    def broken(path, task):
        if 'saved_part_sha256' in task:
            raise PermissionError('read only')
        write(path, task)

    monkeypatch.setattr(actions.m, 'write_json', broken)
    with pytest.raises(ValueError, match='NX 文件已保存，任务记录写入失败'):
        obj.dispatch('save')
    assert obj.target.read_bytes() == b'revision 1'
    assert 'saved_part_sha256' not in actions.load_task(obj.path)


def test_refresh_after_queue_is_not_a_batch_read(tmp_path, monkeypatch):
    obj = current_case(tmp_path, monkeypatch)
    state = actions.load_task(obj.path)
    state.update(events=[], xc_last_execution=dict(mode='p4_batch', attempted=True))
    actions.m.write_json(obj.path, state)
    obj.tree.setup.CAMOperationCollection.clear()
    monkeypatch.setattr(actions, 'batch_dispatch', lambda *_: pytest.fail('no current batch'))
    rows = obj.dispatch('refresh')
    assert '独立副本未写入当前工程' in rows
    assert '后处理批次未同步' not in rows and '归属一致' not in rows


@pytest.mark.parametrize('case', ['nested', 'chain_lost', 'source_pending'])
def test_live_legacy_receipt_keeps_chain_and_partial_names(tmp_path, monkeypatch, case):
    from WorkbenchChainNameTests import make_chains
    from WorkbenchLegacyNameTests import batch as old_batch
    reports = tmp_path/'reports'
    source = case == 'source_pending'
    folder = reports/'SRC_123' if source else reports
    if source:
        tree, before, ops, receipt = old_batch(monkeypatch, pending=(1,), existing=True)
    else:
        tree, before, program, chains, ops, receipt = make_chains(monkeypatch)
    process.finish_legacy(tree.part, tree.nx, before, receipt, folder, source=source)
    assert receipt.get('xc_display_directory'), receipt.get('xc_display_error')
    entry = dict(attempted=True, directory=str(folder), result=process.legacy_result(receipt, 'ok'))
    if not source:
        entry['mode'] = 'geometry_automatic'
    assert persistence.published_here(entry)
    target = tmp_path/'work.prt'
    target.write_bytes(b'saved')
    tree.part.FullPath = str(target)
    tree.part.IsFullyLoaded = True
    tree.part.IsModified = False
    for node in tree.nodes.values():
        node.Tag += 4000
    if case == 'chain_lost':
        chains[0].Name = 'CHAIN'
    state = dict(xc_last_execution=entry, saved_part_sha256=persistence.digest(target))
    notice = persistence.names_notice(tree.part, tree.nx, state, NS(XC=tmp_path))
    if case == 'chain_lost':
        assert '装夹名称待核' in notice and '孔工艺链' in notice
    else:
        assert '1 次装夹、%d 道工序'%len(ops) in notice, notice
        assert '摘要与工作台上次保存一致' in notice and '未放行' in notice
        assert ('仍有工序或范围未完成' in notice) == source


@pytest.mark.parametrize('fault', ['ok', 'partial', 'dirty', 'missing_status', 'switch', 'work', 'assembly', 'wrong_names'])
def test_live_panel_first_visible_row_never_conflates_save_and_reopen(tmp_path, monkeypatch, fault):
    import WorkbenchLive as live

    obj = current_case(tmp_path, monkeypatch)
    nx = obj.tree.nx
    session = NS(Parts=NS(Work=obj.part, Display=obj.part), IsCamSessionInitialized=lambda: True)
    if fault == 'assembly':
        session.Parts.Display = NS(Tag=888)  # work component in a different displayed assembly
    nx.Session = NS(GetSession=lambda: session)
    nx.BlockStyler = NS()
    for key, stub in [('NXOpen', nx), ('NXOpen.CAM', nx.CAM), ('NXOpen.BlockStyler', nx.BlockStyler),
                      ('xc_part_process_config', NS())]:
        monkeypatch.setitem(sys.modules, key, stub)
    monkeypatch.setattr(live, 'DATA', tmp_path/'data')
    monkeypatch.setattr(live, 'XC', tmp_path/'xc')
    save = obj.part.Save

    def save_once(*args):
        status = save(*args)
        if fault == 'partial':
            status.NumberUnsavedParts = 1
        elif fault == 'dirty':
            obj.part.IsModified = True
        elif fault == 'switch':
            obj.part.FullPath = str(tmp_path/'other.prt')
        elif fault == 'work':
            session.Parts.Work = NS(FullPath=str(obj.target), Tag=obj.part.Tag+1)
        elif fault == 'missing_status':
            return None
        return status

    def banner(action):
        result = live.run('v4.'+action, 'XCTOOL')
        return next(text for text in result.splitlines() if not text.startswith(('@provider\t', '@tool_library\t')))

    obj.part.Save = save_once
    if fault == 'wrong_names':
        obj.front.Name = 'CHANGED'
    first = banner('save')
    if fault in ('ok', 'assembly', 'wrong_names'):
        assert '文件已保存' in first
        assert ('尚未重开' in first) == (fault in ('ok', 'assembly'))
        assert ('名称待核' in first) == (fault == 'wrong_names')
        obj.reopen()
        refresh = banner('refresh')
        assert ('上次保存一致' in refresh) == (fault in ('ok', 'assembly'))
        assert ('名称待核' in refresh) == (fault == 'wrong_names')
    else:
        assert '未完成' in first and '已保存' not in first and '保存' in first
        assert 'saved_part_sha256' not in actions.load_task(obj.path)
        assert (live.DATA/'live-errors.log').is_file()


@pytest.mark.parametrize('title', ['整件试算结束', '平面试算结束', 'P4 验证结束', '原表验证结束'])
def test_no_retained_operations_cannot_offer_the_input_as_saved_output(tmp_path, title):
    (tmp_path/'P4_TEST.prt').write_bytes(b'empty')
    batch.status(tmp_path, title, '诊断保留', retained=False)
    page = (tmp_path/'status.html').read_text('utf8')
    assert '未保存工艺副本' in page and '无工序的输入副本' in page and '诊断保留' in page
    assert 'href="P4_TEST.prt"' not in page


@pytest.mark.parametrize(('content','operations','linked'), [
    (None,['ROUGH'],False),(b'', ['ROUGH'],False),(b'input',[],False),(b'cam',['ROUGH'],True)])
def test_only_link_retained_nonempty_copy(tmp_path,content,operations,linked):
    if content is not None:
        (tmp_path/'P4_TEST.prt').write_bytes(content)
    assert ('href="P4_TEST.prt"' in persistence.validation_link(tmp_path,operations)) is linked
