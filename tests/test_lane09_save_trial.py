"""Portable v4.save and trial marker tests. All NX objects and saves are doubles."""
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

import WorkbenchActions as actions
import WorkbenchDatum as datum
import WorkbenchProcess as process
import WorkbenchStations as stations
from WorkbenchStationsTests import sample


@pytest.fixture
def task(tmp_path, monkeypatch):
    path = tmp_path / 'task.json'
    target = tmp_path / 'old.prt'
    target.write_bytes(b'previous revision')
    setup = NS(CAMOperationCollection=[])
    part = NS(CAMSetup=setup, FullPath=str(target), Tag=7, IsModified=True)
    nx = NS(BasePart=NS(SaveComponents=NS(FalseValue=False), CloseAfterSave=NS(FalseValue=False)))
    live = NS(row=lambda text, token='': token + '\t' + text, get_setup=lambda *_: setup)
    monkeypatch.setattr(actions, 'task_path', lambda *_: path)
    monkeypatch.setattr(actions.xc, 'status_row', lambda *_: '@tool_library\ttest')
    state = actions.load_task(path)
    state['saved_part_sha256'] = sha256(target.read_bytes()).hexdigest()
    actions.m.write_json(path, state)
    return NS(path=path, target=target, part=part, setup=setup,
              dispatch=lambda action: actions.dispatch(action, 'XCTOOL', '', live, None, nx, None, part),
              update=lambda **kw: actions.m.write_json(path, dict(state, **kw)),
              read=lambda: actions.load_task(path))


@pytest.mark.parametrize('fault', ['none', 'partial', 'dirty', 'no_status', 'move', 'throw',
                                    'bad_count', 'bad_dirty', 'dispose', 'missing_file'])
def test_v4_save_only_records_a_confirmed_revision(task, fault):
    calls = []

    def dispose():
        calls.append('dispose')
        if fault == 'dispose':
            raise RuntimeError('dispose failed')

    def save(components, close):
        assert components is close is False
        calls.append('save')
        if fault == 'throw':
            raise RuntimeError('save failed')
        if fault == 'no_status':
            return None
        if fault == 'move':
            task.part.FullPath += '.moved'
        if fault == 'missing_file':
            task.target.unlink()
        if fault == 'none':
            task.target.write_bytes(b'new revision')
        task.part.IsModified = None if fault == 'bad_dirty' else fault == 'dirty'
        return NS(NumberUnsavedParts=False if fault == 'bad_count' else int(fault == 'partial'),
                  Dispose=dispose)

    task.part.Save = save
    if fault == 'none':
        rows = task.dispatch('save')
        assert any('已保存 NX 工程' in row for row in rows)
        assert task.read()['saved_part_sha256'] == sha256(b'new revision').hexdigest()
    else:
        with pytest.raises((ValueError, RuntimeError, FileNotFoundError)):
            task.dispatch('save')
        assert 'saved_part_sha256' not in task.read()
    assert calls == (['save'] if fault in ('throw', 'no_status') else ['save', 'dispose'])


@pytest.mark.parametrize('fault', ['none', 'id_lost', 'trial_lost', 'wrong', 'read_error'])
def test_rename_verifies_marker_before_export(tmp_path, fault):
    tree, _, _, _, ops = sample()
    op = ops[0]
    logical = op.Name
    written = []
    setter = op.SetUserAttribute
    getter = op.GetStringUserAttribute

    def write(key, index, value, option):
        if fault == 'trial_lost' and key == process.TRIAL or fault == 'id_lost' and key == process.ID:
            return
        if fault == 'wrong' and key == process.TRIAL:
            value = 'OTHER'
        setter(key, index, value, option)

    def read(key, index):
        if fault == 'read_error' and key == process.TRIAL:
            raise RuntimeError('unavailable')
        return getter(key, index)

    def export(objects, kind, path, units):
        written.append([o.Name for o in objects])
        Path(path).write_bytes(b'mock')

    op.SetUserAttribute = write
    op.GetStringUserAttribute = read
    op.AskPathExists = lambda: True
    op.GetStatus = lambda: 'Complete'
    op.GetToolpathCuttingLength = lambda: 1.0
    tree.setup.OutputClsf = export
    tree.nx.CAM.CAMSetup.OutputUnits = NS(Metric=1)
    args = (tree.part, tree.nx, [op], tree.uf, tmp_path, {logical: 'MILL（铣削）'})
    if fault == 'none':
        assert process.rename(*args) == b'mock'
        assert written == [['MILL（铣削）']]
    else:
        with pytest.raises(ValueError, match='试算标记'):
            process.rename(*args)
        assert written == []


def test_trial_receipt_rechecks_flags_at_window_close():
    tree, _, _, _, ops = sample()
    info = tree.publish(ops)
    # The standalone station naming utility does not own trial state.
    stations.confirm(tree.part, tree.nx, ops, info)
    info['production_release'] = False
    for op in ops:
        op.attributes[process.TRIAL] = 'REVIEW'
    stations.confirm(tree.part, tree.nx, ops, info)
    del ops[-1].attributes[process.TRIAL]
    with pytest.raises(ValueError, match='试算标记'):
        stations.confirm(tree.part, tree.nx, ops, info)


class NextCheck(Exception):
    """Stop before the next tool check. This suite never calls a postprocessor."""


@pytest.mark.parametrize('command', ['post', 'native_post'])
@pytest.mark.parametrize('case', ['manual', 'cancel', 'copy', 'normal', 'id_only', 'trial_only',
                                  'empty_trial', 'read_error', 'bad_list', 'last', 'old', 'legacy'])
def test_both_outputs_check_trial_evidence_first(task, monkeypatch, command, case):
    def attributes():
        if case == 'read_error':
            raise RuntimeError('NX attribute lookup failed')
        if case == 'bad_list':
            return None
        titles = {
            'normal': [process.ID, process.TRIAL],
            'id_only': [process.ID],
            'trial_only': [process.TRIAL],
            'empty_trial': [process.TRIAL],
        }.get(case, ['MANUAL_NOTE'])
        return [NS(Title=k, StringValue='' if case == 'empty_trial' else 'REVIEW') for k in titles]

    manual = NS(GetUserAttributes=lambda: [])
    task.setup.CAMOperationCollection[:] = [manual, NS(GetUserAttributes=attributes)]
    saved = dict(mode='current_part', attempted=True, result={'operations': ['SRC_TOP'],
                                                             'production_release': False})
    cancelled = dict(mode='geometry_automatic', attempted=False, result={})
    if case == 'last':
        task.update(xc_last_execution=saved)
    elif case == 'old':
        task.update(xc_last_execution=cancelled, events=[
            dict(action_id='create', actual_provider='XCTOOL', result=saved)])
    elif case == 'legacy':
        task.update(xc_last_execution=dict(attempted=True, result={'xc_display_directory': 'Labels_A'}))
    elif case == 'cancel':
        task.update(xc_last_execution=cancelled)
    elif case == 'copy':
        task.update(xc_last_execution=dict(saved, mode='p4_batch'))

    def stop(*_):
        raise NextCheck

    monkeypatch.setattr(datum, 'verify_program_tools', stop)
    if case in ('manual', 'cancel', 'copy'):
        with pytest.raises(NextCheck):
            task.dispatch(command)
    else:
        with pytest.raises(ValueError, match='禁止输出 NC'):
            task.dispatch(command)
