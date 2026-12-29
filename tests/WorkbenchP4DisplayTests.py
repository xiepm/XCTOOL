"""Offline checks for the isolated, unapproved bilingual P4 display copy."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

import WorkbenchP4Batch as batch
import WorkbenchProcess as process
import WorkbenchStations as stations


class Op:
    def __init__(self, name, tag, attrs=None):
        self.Name, self.Tag, self.attrs = name, tag, attrs or {}

    def GetStringUserAttribute(self, key, index):
        return self.attrs[key]

    def AskPathExists(self):
        return True

    def GetStatus(self):
        return 'Complete'

    def GetToolpathCuttingLength(self):
        return 2.


class Group:
    def __init__(self, *members):
        self.members = members

    def GetMembers(self):
        return self.members


def cls(names):
    return ''.join('TOOL PATH/' + n + ',TOOL,T1\nGOTO/0,0,1\n' for n in names).encode()


def fixture(folder, original):
    names = ['SRC_STOCK', 'SRC_001_01', 'CV_01_01', 'REST_01'] if original else [
        'P4_STOCK', 'P4_001_ROU', 'P4_EXTRA_001', 'P4_TAP_001']
    path = folder / 'P4_TEST.prt'
    path.write_text(json.dumps([[n, {}] for n in names]))
    rec = folder / ('stages.json' if original else 'native.json')
    (folder / 'after.cls').write_bytes(cls(names))
    steps = [dict(name=n) for n in names]
    data = dict(operations=names, stock=steps[0], final_verification='after',
                after={'clsf_sha256': batch.digest(folder / 'after.cls')})
    if original:
        data.update(rows=[dict(native=[dict(attempts=[dict(steps[1], retained=True)])])],
                    csv_frame=dict(steps=[dict(steps[2], retained=True)]), repair=[steps[3]])
    else:
        data.update(rows=[dict(attempts=[dict(steps[1], error='rejected'), steps[1]])],
                    repair=[steps[2], dict(name='rolled_back')], thread_trials=[steps[3]])
    rec.write_text(json.dumps(data))
    receipt = dict(sha256=batch.digest(path), native_sha256=batch.digest(rec),
                   clsf=data['after']['clsf_sha256'], complete=False, production_release=False)
    if original:
        (folder / 'review').mkdir()
        (folder / 'review' / 'receipt.json').write_text(json.dumps(receipt))
    return names, receipt if original else None


def session(monkeypatch, folder, names, fault=None):
    """Simulate an unordered CAM collection and a separate native program tree."""
    show = folder / 'display' / 'XC_VIEW.prt'
    s = NS(IsBatch=True, Parts=NS(Work=None, Display=None), opened=[], IsCamSessionInitialized=lambda: True)

    def open_copy(file):
        assert s.Parts.Work is None and Path(file) == show
        s.opened.append(file)
        reopening = len(s.opened) == 2
        ops = [Op(name, i, attrs) for i, (name, attrs) in enumerate(json.loads(show.read_bytes()))]
        if reopening and fault == 'trial':
            ops[-1].attrs.clear()
        if reopening and fault == 'order':
            ops.reverse()
        if reopening and fault == 'id':
            ops[-1].attrs[process.ID] = names[0]

        def export(vector, fmt, out, units):
            body = cls([o.Name for o in vector])
            if reopening and fault == 'path':
                body = body.replace(b'GOTO/0,0,1', b'GOTO/1,1,1')
            Path(out).write_bytes(body)

        def save(*args):
            assert not reopening
            show.write_text(json.dumps([[o.Name, o.attrs] for o in ops]))
            part.IsModified = False
            return NS(NumberUnsavedParts=0, Dispose=lambda: None)

        station = Group(*ops)
        station.Tag = 1100 if reopening else 1010
        station.Name = 'DRIFT' if fault == 'station' and reopening else 'OP10（正面）'
        station.GetStringUserAttribute = lambda key, _: {stations.ID: 'OP10'}[key]
        for op in ops:
            op.GetParent = lambda _: station
        setup = NS(GetRoot=lambda _: Group(station), CAMOperationCollection=ops[::-1], OutputClsf=export)
        if reopening and fault == 'extra':
            setup.CAMOperationCollection.append(Op('unexpected', 99))
        def close(*_):
            s.Parts.Work = s.Parts.Display = None

        part = NS(FullPath=file, Tag=1, CAMSetup=setup, Save=save, IsModified=not reopening,
                  IsFullyLoaded=True, Close=close)
        s.Parts.Work = s.Parts.Display = part
        return part, NS(NumberUnloadedParts=0, Dispose=lambda: None)

    def attach(part, nx, ops, state, plan, entries, dest, info):
        assert set(entries) == set(names)
        assert [o.Name for o in ops] == names == list(info['operations'])
        assert info['production_release'] is False
        before = cls(names)
        if fault == 'source':
            before = before.replace(b'GOTO/0,0,1', b'GOTO/1,1,1')
        (dest / 'before_labels.cls').write_bytes(before)
        labels = process.titles(names, entries, state)
        for op in ops:
            op.attrs = {process.ID: op.Name, process.TRIAL: 'REVIEW'}
            op.Name = labels[op.Name]
        (dest / 'named.cls').write_bytes(cls([o.Name for o in ops]))
        (dest / 'parameters.json').write_bytes(b'{}')
        (dest / 'parameters.html').write_text('review')
        info.update(labels=labels, stations=[dict(id='OP10', label='OP10（正面）', operations=names)],
                    parameter_summary=dict(errors=1, review=2),
                    parameters_sha256=batch.digest(dest / 'parameters.json'),
                    named_cls_sha256=batch.digest(dest / 'named.cls'))

    monkeypatch.setattr(process, 'attach', attach)
    s.Parts.OpenBaseDisplay = open_copy
    flags = NS(FalseValue=False, CloseModified=False)
    base = NS(SaveComponents=flags, CloseAfterSave=flags, CloseWholeTree=flags, CloseModified=flags)
    cam = NS(Operation=Op, NCGroup=Group, CAMSetup=NS(View=NS(ProgramOrder=0), OutputUnits=NS(Metric=0)))
    return NS(Session=NS(GetSession=lambda: s), BasePart=base, CAM=cam), s


@pytest.mark.parametrize('original', [True, False])
def test_trial_keeps_original_and_reopens_display_only(tmp_path, monkeypatch, original):
    names, receipt = fixture(tmp_path, original)
    nx, s = session(monkeypatch, tmp_path, names)
    initial = {p: batch.digest(p) for p in tmp_path.rglob('*') if p.is_file()}
    batch.display_copy(nx, tmp_path, {}, receipt)
    assert len(s.opened) == 2 and s.Parts.Work is None
    assert initial == {p: batch.digest(p) for p in initial}
    if original:
        assert receipt['complete'] is receipt['production_release'] is False
    dest = tmp_path / 'display'
    text = (dest / 'evidence.txt').read_text('utf8')
    assert all(h in text for h in initial.values())
    assert all(key + '\t' in text for key in names)
    assert 'OP10（正面）' in text
    assert batch.digest(dest / 'reopened.cls') == batch.digest(dest / 'named.cls')
    assert batch.digest(dest / 'XC_VIEW.prt') in text
    batch.status(tmp_path, '原表验证结束 · 未放行' if original else 'P4 验证结束，未放行', '原诊断')
    page = (tmp_path / 'status.html').read_text('utf8')
    assert all(x in page for x in ['display/XC_VIEW.prt', 'display/parameters.html', '未放行', '1 道拦截', '原诊断'])
    batch.status(tmp_path, '验证中断', '失败')
    assert 'XC_VIEW.prt' not in (tmp_path / 'status.html').read_text('utf8')


@pytest.mark.parametrize('fault', ['source', 'order', 'trial', 'id', 'path', 'station', 'extra', 'hash', 'not_batch', 'work'])
def test_changed_or_nonisolated_copy_is_never_linked(tmp_path, monkeypatch, fault):
    names, receipt = fixture(tmp_path, True)
    nx, s = session(monkeypatch, tmp_path, names, fault)
    original = (tmp_path / 'P4_TEST.prt').read_bytes()
    if fault == 'hash':
        receipt['sha256'] = 'stale'
    if fault == 'not_batch':
        s.IsBatch = False
    if fault == 'work':
        s.Parts.Work = object()
    batch.display_copy(nx, tmp_path, {}, receipt)
    assert (tmp_path / 'P4_TEST.prt').read_bytes() == original
    assert not (tmp_path / 'display' / 'evidence.txt').exists()
    links = batch._display_links(tmp_path)
    assert 'display_error.txt' in links and 'XC_VIEW.prt' not in links
    if fault in ('hash', 'not_batch', 'work'):
        assert not s.opened


def test_duplicate_or_missing_owner_rejected():
    for entries in [[], [{'name': 'x'}, {'name': 'x'}]]:
        with pytest.raises(ValueError):
            batch._display_entries({'rows': [{'attempts': entries}], 'operations': ['x']}, False)


def test_stale_on_disk_review_is_not_reused(tmp_path, monkeypatch):
    names, receipt = fixture(tmp_path, True)
    nx, s = session(monkeypatch, tmp_path, names)
    (tmp_path / 'review' / 'receipt.json').write_text(json.dumps(dict(receipt, complete=True)))
    batch.display_copy(nx, tmp_path, {}, receipt)
    assert not s.opened
    assert 'display_error.txt' in batch._display_links(tmp_path)
