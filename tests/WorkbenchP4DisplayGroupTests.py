"""Offline P4 copy tests with empty user groups and reallocated NX tags."""
from types import SimpleNamespace as NS

import pytest

import WorkbenchP4Batch as batch
import WorkbenchProcess as process
import WorkbenchStations as stations
from WorkbenchP4DisplayTests import fixture, session
from WorkbenchStationsTests import Tree, Node, ORDER, FRONT


@pytest.mark.parametrize('original', [False, True])
@pytest.mark.parametrize('late_conflict', [None, 'station', 'operation'])
def test_isolated_display_uses_full_group_catalog_on_each_open(tmp_path, monkeypatch, original, late_conflict):
    names, receipt = fixture(tmp_path, original)
    nx, s = session(monkeypatch, tmp_path, names)
    nx.CAM.CAMSetup.View.ProgramOrder = ORDER
    nx.CAM.NCGroup = Node
    open_copy, attach = s.Parts.OpenBaseDisplay, process.attach
    snapshots = []
    saved = {}

    def open_with_groups(file):
        part, status = open_copy(file)
        ops = part.CAMSetup.GetRoot(ORDER).GetMembers()[0].GetMembers()
        tree = Tree()
        nx.Update = tree.nx.Update
        reopening = bool(snapshots)
        if reopening:
            # Deliberately recycle two former foreign tags for the new program.
            program = Node(tree, 'SRC_PROGRAM', tree.root)
            station = Node(tree, 'OP10_FRONT', program)
        user = Node(tree, 'Manual', tree.root)
        blank = Node(tree, 'Empty', user)
        Node(tree, ' xc_program（加工程序） ', blank)
        Node(tree, 'OP10_FRONT（正面装夹）', blank)
        # Also reserve a name in a different CAM view.
        method = Node(tree, 'OP10_FRONT_02（正面装夹）')
        old = [g for g in tree.nodes.values() if g is tree.root or g is method or g is user
               or g is blank or g.parent is blank]
        preview = stations.PreviewNames(NS(CAMSetup=NS(CAMGroupCollection=old, CAMOperationCollection=[])))
        if not reopening:
            program = Node(tree, 'SRC_PROGRAM', tree.root)
            station = Node(tree, 'OP10_FRONT', program)
            stations._tag(program, nx, 'SRC_PROGRAM')
            stations._tag(station, nx, 'OP10_FRONT', FRONT)
        else:
            program.Name, program.attributes = saved['program']
            station.Name, station.attributes = saved['station']
            if late_conflict:
                blank.Name = station.Name if late_conflict=='station' else ops[-1].Name
        station.members.extend(ops)
        for op in ops:
            op.GetParent = lambda view: station
        part.CAMSetup.GetRoot = tree.get_root
        part.CAMSetup.CAMGroupCollection = list(tree.nodes.values())
        snapshots.append((tree, program, station, old, preview))
        return part, status

    def attach_with_groups(part, api, ops, state, plan, entries, dest, info, *, protected):
        tree, program, station, old, preview = snapshots[-1]
        assert protected == {g.Tag for g in old}
        before = tree.state()
        actual = stations.publish(part, api, tree.uf, ops, protected)
        after = tree.state()
        assert all(before[g.Tag] == after[g.Tag] for g in old)
        assert actual['program']['label'] == preview.program() == 'XC_PROGRAM_02（加工程序）'
        assert actual['stations'][0]['label'] == preview.station(1, FRONT) == 'OP10_FRONT_03（正面装夹）'
        saved.update(program=(program.Name, dict(program.attributes)), station=(station.Name, dict(station.attributes)))
        attach(part, api, ops, state, plan, entries, dest, info)
        info.update(actual)

    s.Parts.OpenBaseDisplay = open_with_groups
    monkeypatch.setattr(process, 'attach', attach_with_groups)
    info = batch.display_copy(nx, tmp_path, {}, receipt)
    error = tmp_path/'display_error.txt'
    assert len(snapshots) == 2, error.read_text('utf8')
    assert snapshots[0][1].Tag != snapshots[1][1].Tag
    if late_conflict:
        assert info is None and '名称冲突' in error.read_text('utf8')
        assert not (tmp_path/'display'/'evidence.txt').exists()
    else:
        assert info and info['operations'] == names, error.read_text('utf8')
        assert info['stations'][0]['label'] == saved['station'][0]
        assert not error.exists()


def test_flat_top_level_and_nested_empty_user_groups():
    tree = Tree()
    user = Node(tree, 'Manual', tree.root)
    taken = Node(tree, 'OP10_SETUP（工件装夹）', user)
    station = Node(tree, 'P4', tree.root)
    op = Node(tree, 'P4_STOCK', station)
    tree.setup.CAMGroupCollection = [tree.root, user, station, taken]
    reserved = batch._display_reservations(tree.part, tree.nx, [op])
    assert set(reserved) == {user.Tag, taken.Tag, tree.root.Tag}
    info = stations.publish(tree.part, tree.nx, tree.uf, [op], set(reserved))
    assert info['program'] is None and info['stations'][0]['label'] == 'OP10_SETUP_02（工件装夹）'


def test_mixed_parents_never_expand_the_batch_to_user_roots():
    tree = Tree()
    root = Node(tree, 'Program', tree.root)
    a = Node(tree, 'A', Node(tree, 'OP10', root))
    b = Node(tree, 'B', Node(tree, 'OP20', tree.root))
    tree.setup.CAMGroupCollection = list(tree.nodes.values())
    before = tree.state()
    with pytest.raises(ValueError, match='同一顶层程序'):
        batch._display_reservations(tree.part, tree.nx, [a, b])
    assert before == tree.state()
