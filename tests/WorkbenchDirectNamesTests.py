"""Interactive direct journals and the independent API share the legacy guard."""
import json
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

# Allow running this regression independently of pytest collection order.
ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / 'src', ROOT / 'runtime/xc', ROOT / 'runtime/p08'):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import api_entry as api
import xc_direct_names as direct
import xc_part_autocam_ui as auto_ui
import xc_part_source_ui as source_ui
import WorkbenchActions as actions
import WorkbenchAutoCam as auto
import WorkbenchLabels as labels
import WorkbenchLive as live
import WorkbenchProcess as process
import WorkbenchStations as stations
import WorkbenchXctool as xc
import WorkbenchThreads as threads
from WorkbenchLegacyNameTests import batch


@pytest.fixture
def fixture(monkeypatch, tmp_path):
    tree, initial, ops, source = batch(monkeypatch, existing=True, skip=False)
    nx = tree.nx
    nx.BlockStyler = NS(BlockDialog=NS(DialogResponse=NS(Ok=1)))
    for key in ('BlockStyler', 'CAM'):
        monkeypatch.setitem(sys.modules, 'NXOpen.' + key, getattr(nx, key))
    session = nx.Session.GetSession()
    session.Parts = NS(Work=tree.part)
    session.IsBatch = False
    session.IsCamSessionInitialized = lambda: True
    tree.setup.Tag = 2000
    tree.setup.CAMOperationCollection = tree.setup.CAMOperationCollection[:1]
    tree.setup.CAMGroupCollection.remove(ops[0].parent)
    result = dict(ok=True, status='generated', generation_committed=True,
                  created=[dict(tag=o.Tag, name=o.Name) for o in ops],
                  operations=[dict(name=o.Name, subtype='CAVITY_MILL') for o in ops])
    calls = []

    def run(part, *args, **kwargs):
        assert part is tree.part
        calls.append('generate')
        tree.setup.CAMOperationCollection.extend(reversed(ops))
        tree.setup.CAMGroupCollection.append(ops[0].parent)
        return source if kwargs.get('source') else result

    finish = process.finish_legacy

    def named(part, nx, before, receipt, directory, **kwargs):
        assert before == initial
        calls.append('name')
        return finish(part, nx, before, receipt, tmp_path, **kwargs)

    backend = NS(generate=run, __file__='synthetic.py')
    monkeypatch.setattr(api, 'ROOT', str(tmp_path))
    monkeypatch.setattr(api, '_local_module', lambda name: backend)
    monkeypatch.setattr(api, '_backend', lambda part, cfg, m: (backend, cfg, 'auto'))
    monkeypatch.setattr(actions, 'task_path', lambda *a: tmp_path / 'task.json')
    monkeypatch.setattr(process, 'finish_legacy', named)
    return NS(tree=tree, nx=nx, session=session, ops=ops, source=source, initial=initial,
              backend=backend, calls=calls, result=result, folder=tmp_path)


def _check(f, info):
    assert f.calls == ['generate', 'name']
    assert info['production_release'] is False and info['review_required']
    assert info['stations'][0]['label'] == 'OP10_SETUP_02（工件装夹）'
    assert all('（' in op.Name and op.Name.endswith('）') for op in f.ops)
    assert all(process.attr(op, process.TRIAL) == 'REVIEW' for op in f.ops)
    assert [process.identity(op) for op in f.ops] == info['operations']
    for tag in set(f.initial[0]) | f.initial[1]:
        assert f.tree.state()[tag] == f.tree.start_state[tag]
    stations.confirm(f.tree.part, f.nx, f.ops, info)


@pytest.mark.parametrize('bound', [False, True])
def test_api_and_embedded_dialog_use_one_naming_commit(fixture, monkeypatch, bound):
    f = fixture
    original_path = sys.path[:]
    if bound:
        monkeypatch.setattr(auto, 'setup_values', lambda *a: {})
        monkeypatch.setattr(auto, 'resources', lambda *a: {})
        entry = auto.BoundApi(api, None, {}, f.tree.part, f.nx, {}, {})
    else:
        entry = api
    result = json.loads(entry.invoke('execute', '{}'))
    _check(f, result['xc_display'])
    assert sys.path == original_path and not api._workbench_names.get()
    assert result['created'] == f.result['created']
    assert not (f.folder / 'task.json').exists()


def test_batch_verification_receipt_and_tree_keep_original_identifiers(fixture):
    f = fixture
    f.session.IsBatch = True
    result = json.loads(api.invoke('execute'))
    assert f.calls == ['generate'] and 'xc_display' not in result
    assert [o.Name for o in f.ops] == [v['name'] for v in result['created']]
    assert not f.tree.exports and f.tree.state() == f.tree.start_state


def test_new_part_requires_explicit_absence_not_a_failed_setup_read(fixture):
    f = fixture

    class Part:
        Tag = 101

        @property
        def CAMSetup(self):
            raise RuntimeError('missing setup')

    part = Part()
    f.nx.NXException = RuntimeError
    with pytest.raises(ValueError, match='工作部件'):
        direct._snapshot(part, f.nx, process)
    f.session.Parts.Work = part
    f.tree.uf.Setup = NS(AskSetup=lambda: 810)
    with pytest.raises(RuntimeError, match='missing setup'):
        direct._snapshot(part, f.nx, process)
    f.tree.uf.Setup.AskSetup = lambda: 0
    assert direct._snapshot(part, f.nx, process) == ({}, set())
    assert not f.calls and f.tree.state() == f.tree.start_state


def test_switch_after_generation_cannot_rename_a_different_part(fixture):
    f = fixture
    generate = f.backend.generate

    def switched(*args):
        result = generate(*args)
        f.session.Parts.Work = NS(Tag=8821)
        return result

    f.backend.generate = switched
    result = json.loads(api.invoke('execute'))
    assert f.calls == ['generate'] and not result['ok']
    assert '工作部件' in result['error'] and f.tree.state() == f.tree.start_state
    assert actions.legacy_review(actions.load_task(f.folder / 'task.json'), f.tree.part)


def test_ambiguous_direct_api_does_not_adopt_an_unknown_operation(fixture):
    f = fixture
    f.result['created'][0]['tag'] = 999999
    result = json.loads(api.invoke('execute'))
    assert f.calls == ['generate', 'name']
    assert result['xc_display_error'] and result['xc_display_review_required']
    assert f.tree.state() == f.tree.start_state
    assert actions.legacy_review(actions.load_task(f.folder / 'task.json'), f.tree.part)


def test_direct_api_exception_is_not_a_retry_or_creation_receipt(fixture):
    f = fixture
    generate = f.backend.generate

    def fail(*args):
        generate(*args)
        raise RuntimeError('incomplete call')

    f.backend.generate = fail
    result = json.loads(api.invoke('execute'))
    assert f.calls == ['generate'] and not result['ok']
    assert 'incomplete call' in result['error'] and f.tree.state() == f.tree.start_state
    assert actions.legacy_review(actions.load_task(f.folder / 'task.json'), f.tree.part)


@pytest.mark.parametrize('command', ['journal', 'original', 'bound_xc', 'bound_ms'])
def test_source_dialog_updates_caption_not_selection_and_binds_once(fixture, monkeypatch, command):
    f = fixture
    selected = dict.fromkeys(source_ui.BLOCKS, 'ms_cam_frame')
    contract = dict(contract_id='fixture', request=dict(reference_root=str(f.folder)))
    monkeypatch.setattr(live, 'resources', lambda *args: (None, None, selected, contract))
    monkeypatch.setattr(threads, 'load', lambda part: dict(bindings=[]))
    monkeypatch.setattr(xc, 'contract', lambda *args, **kwargs: contract)
    monkeypatch.setattr(xc, 'selections', lambda *args: selected)

    class Dialog:
        def __init__(self, nx, **kwargs):
            self.ready = False
            self.syncing = False
            self.directory = f.folder
            self.part = f.tree.part
            self.last_error = None
            self.blocks = {k: NS(ValueAsString='ms_cam_frame', Label='', SetEnumMembers=lambda values: None)
                           for k in source_ui.BLOCKS.values()}
            self.blocks['labelStatus'] = NS(Label='')
            self.initial_values = {}
            self.control = NS(generator=f.backend.generate, planner=None, result=None, attempted=False)

        def initialize(self):
            self.ready = True

        def update(self, block):
            return 0

        def shown(self):
            pass

        def render(self, rows):
            return rows

        def run(self):
            self.initialize()
            self.shown()
            block = self.blocks[source_ui.BLOCKS['frame']]
            assert 'MosmFrame（模圣框槽）' in block.Label
            if command.startswith('bound'):
                assert block.ValueAsString == selected['frame']
            else:
                block.ValueAsString = 'FBSJ-6061'
                assert self.update(block) == 0
                assert 'Frame6061（6061铝框槽）' in block.Label and block.ValueAsString == 'FBSJ-6061'
            self.display_plan = f.source['prepared_plan']
            keys = self.display_plan['operation_names']
            rows = [(k, k+'；刀具') for k in keys]
            preview = self.render(rows)
            assert preview[0][0] == 'OP10_SETUP_02（工件装夹）'
            assert preview[1][0] == 'FINISHOD_01（外形精修）'
            assert all('（' in name for name, _ in preview)
            assert not f.calls and f.tree.state() == f.tree.start_state
            self.control.attempted = True
            self.control.result = self.control.generator(self.part, source=True)
            # A post-Apply redraw must use saved names without adding a new suffix.
            after = self.render(rows)
            assert after[0][0] == f.ops[0].parent.Name
            assert [name for name, _ in after[1:]] == [o.Name for o in f.ops]
            assert [name for name, _ in after] == [name for name, _ in preview]
            assert self.render(rows) == after

    monkeypatch.setattr(source_ui, 'Dialog', Dialog)
    monkeypatch.setattr(source_ui, 'LAST_DIALOG', None)
    if command == 'journal':
        assert json.loads(source_ui.launch())['ok']
    else:
        if command == 'bound_xc':
            lines = xc.source_dialog(None, {}, live, f.nx)
        else:
            lines = live.auto_dialog(f.nx, f.tree.part, None, 'bound' if command == 'bound_ms' else '')
        assert any('OP10_SETUP_02' in row for row in lines)
        assert all(any(op.Name in row for row in lines) for op in f.ops)
    _check(f, f.source['xc_display'])


def test_reselect_recomputes_names_and_unverified_result_never_claims_new_names(fixture):
    f = fixture
    plan = f.source['prepared_plan']
    rows = [(k, k+'；刀具') for k in plan['operation_names']]
    ctrl = NS(attempted=False, result=None)
    dialog = NS(display_plan=plan, part=f.tree.part, control=ctrl)
    original = live.source_dialog_rows(dialog, rows)
    dialog.display_plan = None
    assert live.source_dialog_rows(dialog, []) == []
    dialog.display_plan = deepcopy(plan)
    dialog.display_plan['shape_batch']['operations'][0]['process_type'] = 101
    changed = live.source_dialog_rows(dialog, rows)
    assert changed[0] == original[0] and changed[1][0] != original[1][0]
    assert changed[2:] == original[2:]
    ctrl.attempted = True
    ctrl.result = dict(xc_display_error='命名未完成')
    failed = live.source_dialog_rows(dialog, rows)
    assert [title for title, text in failed] == ['命名待核'] * len(rows)
    assert all(k in text for k, (_, text) in zip(plan['operation_names'], failed))
    assert not f.calls and f.tree.state() == f.tree.start_state


def test_automatic_journal_binds_preview_and_surfaces_failed_commit(fixture, monkeypatch):
    ctx = NS(plan={}, result={}, executed=False, prefix='SIM')
    # The native launch function reloads UI dependencies into module globals.
    monkeypatch.setattr(auto_ui, '_load_api', lambda: NS(_local_module=lambda k: getattr(auto_ui, k)))
    monkeypatch.setattr(auto_ui, 'Context', lambda nx, a: ctx)
    monkeypatch.setattr(auto_ui, 'SelectDialog', lambda c: NS(run=lambda: 1, error=None))
    fixture.result['created'].pop()

    class Plan:
        def __init__(self, context):
            self.error = None

        def run(self):
            assert self.display_names is labels
            ctx.result = json.loads(api.invoke('execute'))
            ctx.executed = True

    monkeypatch.setattr(auto_ui, 'PlanDialog', Plan)
    result = json.loads(auto_ui.launch())
    assert not result['ok'] and result['generated']
    assert result['ui_error'] == ctx.result['xc_display_error']
    assert fixture.calls == ['generate', 'name']


def test_names_context_restores_imports_even_on_failure():
    original = sys.path[:]
    with pytest.raises(RuntimeError, match='closed'):
        with direct.workbench() as (module, _, _process):
            assert Path(sys.path[0]).resolve() == Path(module.__file__).resolve().parent
            raise RuntimeError('closed')
    assert sys.path == original


def test_installed_layout_and_stale_module_are_distinguished(tmp_path, monkeypatch):
    runtime = tmp_path / 'runtime' / 'xc'
    plugin = tmp_path / 'dist' / 'v0523'
    monkeypatch.setattr(direct, '__file__', str(runtime / 'xc_direct_names.py'))
    with pytest.raises(ValueError, match='其他安装'):
        with direct.workbench(runtime):
            pytest.fail('mixed installations')
    for module in [labels, live, process]:
        monkeypatch.setattr(module, '__file__', str(plugin / (module.__name__ + '.py')))
    with direct.workbench(runtime):
        assert Path(sys.path[0]) == plugin
    with pytest.raises(ValueError, match='运行目录'):
        with direct.workbench(tmp_path / 'runtime' / 'other'):
            pytest.fail('stale bootstrap')
