"""Exercise NX program membership, logical IDs and physical remounts offline."""
import json
from types import SimpleNamespace as NS

import pytest

import WorkbenchStations as stations


ORDER = 'program-order'
FRONT = (0., 0., 1.)
BACK = (0., 0., -1.)
TILT = (0., .6, .8)


class Node:
    def __init__(self, tree, name, parent=None):
        self.Name, self.parent = name, parent
        self.Tag = 100 + len(tree.nodes)
        tree.nodes[self.Tag] = self
        self.members = []
        self.attributes = {}
        if parent is not None:
            parent.members.append(self)

    def GetMembers(self):
        return list(self.members)

    def GetParent(self, view=None):
        assert view in (None, ORDER)
        return self.parent

    def GetStringUserAttribute(self, key, index):
        assert index == -1
        return self.attributes[key]

    def SetUserAttribute(self, key, index, value, option):
        assert index == -1 and option == 'now'
        self.attributes[key] = value


class Tree:
    def __init__(self):
        self.nodes = {}
        self.root = Node(self, 'NC_PROGRAM')
        class Groups(list):
            CreateProgram = self.create
        self.setup = NS(CAMGroupCollection=Groups(), CAMOperationCollection=[], GetRoot=self.get_root)
        self.part = NS(CAMSetup=self.setup)
        self.nx = NS(CAM=NS(CAMSetup=NS(View=NS(ProgramOrder=ORDER)),
                            NCGroupCollection=NS(UseDefaultName=NS(FalseValue=False))),
                     Update=NS(Option=NS(Now='now')))
        self.uf = NS(Obj=NS(SetName=self.rename))

    def create(self, parent, template, subtype, default, name):
        assert (template, subtype, default) == ('mill_planar', 'PROGRAM', False)
        return Node(self, name, parent)

    def get_root(self, view):
        assert view == ORDER
        return self.root

    def rename(self, tag, name):
        self.nodes[tag].Name = name

    def start(self):
        root = Node(self, 'SRC_PROGRAM', self.root)
        return stations.start({'setup': self.setup, 'program': root}, self.nx)

    def state(self):
        return {k: (v.Name, dict(v.attributes), [m.Tag for m in v.members])
                for k, v in self.nodes.items()}

    def publish(self, ops):
        info = stations.publish(self.part, self.nx, self.uf, ops)
        info['operations'] = [op.Name for op in ops]
        info['labels'] = {op.Name: 'MILL_%02d（铣削）' % i for i, op in enumerate(ops, 1)}
        for op in ops:
            op.attributes['XC_PROCESS_ID'] = op.Name
            op.Name = info['labels'][op.Name]
        return info


def sample():
    tree = Tree()
    user = Node(tree, 'USER_PROGRAM', tree.root)
    Node(tree, 'MANUAL', user)
    ctx = tree.start()
    front = ctx['program']
    a = Node(tree, 'SRC_FRONT', front)
    b = Node(tree, 'REST_LANDS', front)
    back = stations.select(ctx, tree.nx, BACK, expected=2)
    c = Node(tree, 'SRC_BACK', back)
    return tree, ctx['xc_program_root'], front, back, [a, b, c]


def test_support_is_not_tool_axis_and_revisiting_a_support_is_a_remount():
    t = Tree()
    ctx = t.start()
    root = ctx['xc_program_root']
    first = ctx['program']
    assert root.Name == root.attributes[stations.ID] == 'SRC_PROGRAM'
    assert first.Name == first.attributes[stations.ID] == 'OP10_FRONT'
    assert stations.stored(first) == FRONT
    for i, tool_axis in enumerate([FRONT, (1., 0., 0.), TILT]):
        group = stations.select(ctx, t.nx, (1.e-8, 0., 1.), expected=1)
        assert group is first
        Node(t, 'INDEX_%d' % i, group).tool_axis = tool_axis
    second = stations.select(ctx, t.nx, TILT, expected=2)
    Node(t, 'SIDE', second)
    last = stations.select(ctx, t.nx, FRONT, expected=3)
    Node(t, 'TOP_FINISH', last)
    assert last is not first and stations.stored(second) == pytest.approx(TILT)
    assert [g.Name for g in root.GetMembers()] == ['OP10_FRONT', 'OP20_TILT', 'OP30_FRONT']
    ops = [o for g in root.GetMembers() for o in g.GetMembers()]
    info = t.publish(ops)
    assert [g['ordinal'] for g in info['stations']] == [1, 2, 3]
    assert info['stations'][0]['operations'] == ['INDEX_0', 'INDEX_1', 'INDEX_2']
    assert info['stations'][1]['label'] == 'OP20_TILT（斜向装夹）'
    assert info['stations'][2]['label'] == 'OP30_FRONT（正面装夹）'
    stations.confirm(t.part, t.nx, ops, info)


def test_rolled_back_group_is_not_reused():
    t = Tree()
    ctx = t.start()
    root = ctx['xc_program_root']
    Node(t, 'A', ctx['program'])
    old = stations.select(ctx, t.nx, BACK)
    root.members.remove(old)
    assert stations.select(ctx, t.nx, FRONT, expected=1) is ctx['program']
    fresh = stations.select(ctx, t.nx, BACK, expected=2)
    assert fresh.Tag != old.Tag and fresh.Name == 'OP20_BACK'
    assert root.GetMembers() == [ctx['program'], fresh]


@pytest.mark.parametrize('axis', [
    (), (0., 1.), (1., 0., 0., 0.), (0., 0., 0.), (0., 0., 1.01),
    (0., float('nan'), 0.), (float('inf'), 0., 0.), ('bad', 0., 0.),
    None, '001', [0, 0, True], (0, 0, '1'), [0, 0, 10**400]
])
def test_invalid_support_never_creates_a_group(axis):
    t = Tree()
    ctx = t.start()
    before = t.state()
    with pytest.raises(ValueError):
        stations.select(ctx, t.nx, axis)
    assert t.state() == before


def test_unplanned_or_unknown_group_cannot_be_used():
    t = Tree()
    ctx = t.start()
    Node(t, 'A', ctx['program'])
    before = t.state()
    for support, ordinal in [(FRONT, 2), (BACK, 1), (BACK, 3), (FRONT, True), (BACK, 2.)]:
        with pytest.raises(ValueError):
            stations.select(ctx, t.nx, support, expected=ordinal)
        assert t.state() == before
    foreign = Node(t, 'MANUAL', ctx['xc_program_root'])
    for raw in [None, '0,0,0', '0,NaN,1', '0,0,1', '0,0,-1']:
        if raw is not None:
            foreign.attributes[stations.SUPPORT] = raw
        before = t.state()
        with pytest.raises(ValueError):
            stations.select(ctx, t.nx, FRONT)
        assert t.state() == before


def test_publish_preserves_older_program_and_reopens_with_fresh_nx_tags():
    t, root, front, back, ops = sample()
    user = t.root.GetMembers()[0]
    previous = t.state()
    info = t.publish(ops)
    assert info['program'] == {'id': 'SRC_PROGRAM', 'label': 'XC_PROGRAM（加工程序）'}
    assert root.Name == info['program']['label'] and stations.identity(root) == 'SRC_PROGRAM'
    assert [s['id'] for s in info['stations']] == ['OP10_FRONT', 'OP20_BACK']
    assert [front.Name, back.Name] == ['OP10_FRONT（正面装夹）', 'OP20_BACK（反面装夹）']
    assert [s['operations'] for s in info['stations']] == [['SRC_FRONT', 'REST_LANDS'], ['SRC_BACK']]
    for node in [t.root, user, *user.GetMembers()]:
        assert t.state()[node.Tag] == previous[node.Tag]
    # NX tags are session-local and operation collection order is not program order.
    for node in t.nodes.values():
        node.Tag += 1000
    saved = json.loads(json.dumps(info, ensure_ascii=False))
    stations.confirm(t.part, t.nx, ops[::-1], saved)
    assert stations.stored(front) == FRONT and stations.stored(back) == BACK


def test_direct_legacy_group_keeps_nx_root_and_unrelated_siblings():
    t = Tree()
    other = Node(t, 'USERS', t.root)
    Node(t, 'MANUAL', other)
    g = Node(t, 'OP40_BACK', t.root)
    ops = [Node(t, 'SRC_001_01', g)]
    before = t.state()
    info = t.publish(ops)
    assert info['program'] is None
    assert info['stations'][0]['id'] == 'OP40_BACK'
    assert g.Name == 'OP10_BACK（反面装夹）'
    assert stations.identity(g) == 'OP40_BACK'
    assert info['stations'][0]['support'] is None
    for node in [t.root, other, *other.GetMembers()]:
        assert t.state()[node.Tag] == before[node.Tag]
    stations.confirm(t.part, t.nx, ops, info)


@pytest.mark.parametrize('case', [
    'empty', 'nx_root', 'missing', 'interleaved', 'mixed_parents',
    'user_op', 'user_group', 'station_order', 'operation_order', 'duplicate_name'
])
def test_rejects_unsafe_ownership_before_renaming(case):
    t, root, front, back, ops = sample()
    if case == 'empty':
        ops.clear()
    elif case == 'nx_root':
        ops = [Node(t, 'BAD', t.root)]
    elif case == 'missing':
        ops.pop()
    elif case == 'interleaved':
        ops = [ops[0], ops[2], ops[1]]
    elif case == 'mixed_parents':
        root.members.remove(back)
        back.parent = Node(t, 'USER', t.root)
        back.parent.members.append(back)
    elif case == 'user_op':
        Node(t, 'MANUAL', front)
    elif case == 'user_group':
        Node(t, 'OTHER', root)
    elif case == 'station_order':
        root.members.reverse()
    elif case == 'operation_order':
        front.members.reverse()
    elif case == 'duplicate_name':
        ops[1].Name = ops[0].Name
    before = t.state()
    with pytest.raises(ValueError):
        stations.publish(t.part, t.nx, t.uf, ops)
    assert t.state() == before


def test_uf_name_rejection_is_reported():
    t, _, _, _, ops = sample()
    t.uf.Obj.SetName = lambda tag, text: None
    with pytest.raises(ValueError, match='未保留'):
        stations.publish(t.part, t.nx, t.uf, ops)


@pytest.mark.parametrize('change', [
    'op_name', 'op_duplicate', 'lost_op', 'op_order', 'program_label', 'program_id',
    'station_label', 'station_id', 'station_order', 'extra_op', 'extra_group',
    'direction', 'lost_direction', 'moved_op', 'receipt_order', 'receipt_missing'
])
def test_confirm_detects_drift_after_publish(change):
    t, root, front, back, ops = sample()
    info = t.publish(ops)
    if change == 'op_name':
        ops[0].Name = 'EDIT'
    elif change == 'op_duplicate':
        ops[1].Name = ops[0].Name
    elif change == 'lost_op':
        ops.pop()
    elif change == 'op_order':
        front.members.reverse()
    elif change == 'program_label':
        root.Name = 'EDIT'
    elif change == 'program_id':
        root.attributes[stations.ID] = 'OTHER'
    elif change == 'station_label':
        back.Name = 'EDIT'
    elif change == 'station_id':
        front.attributes.pop(stations.ID)
    elif change == 'station_order':
        root.members.reverse()
    elif change == 'extra_op':
        Node(t, 'EXTRA', back)
    elif change == 'extra_group':
        Node(t, 'EXTRA', root)
    elif change == 'direction':
        back.attributes[stations.SUPPORT] = '0,0,1'
    elif change == 'lost_direction':
        front.attributes.pop(stations.SUPPORT)
    elif change == 'moved_op':
        back.members.append(front.members.pop())
        ops[1].parent = back
    elif change == 'receipt_order':
        info['operations'].reverse()
    elif change == 'receipt_missing':
        info['stations'].pop()
    with pytest.raises(ValueError):
        stations.confirm(t.part, t.nx, ops, info)


def test_legacy_receipt_and_escaped_html():
    assert stations.html({}) == ''
    stations.confirm(None, None, [], {})
    t, _, _, _, ops = sample()
    info = t.publish(ops)
    info['program']['label'] = 'PROGRAM<1>'
    info['stations'][0]['label'] = 'OP10&A'
    info['labels']['SRC_FRONT'] = '<script>unsafe</script>'
    text = stations.html(info)
    assert 'PROGRAM&lt;1&gt;' in text and 'OP10&amp;A' in text
    assert '<script>' not in text and '&lt;script&gt;' in text
    assert '2 道' in text and '1 道' in text


def indexed():
    t, root, front, back, ops = sample()
    info = t.publish(ops)
    names = info['operations']
    info['fixed_axis'] = dict(setups=['+Z', '+Y', '−Z'], steps=[
        dict(name=n, axis=a) for n, a in zip(names, ['+Z', '+Y', '−Z'])])
    info['station_review'] = [
        dict(station=1, support=FRONT, axis=FRONT, guard_tag=231, operations=names[:1]),
        dict(station=1, support=FRONT, axis=(0, 1, 0), guard_tag=231, operations=names[1:2]),
        dict(station=2, support=BACK, axis=BACK, guard_tag=415, operations=names[2:])]
    return t, root, front, back, ops, info


def test_reconcile_index_between_physical_mounts_and_show_per_operation_axes():
    t, _, _, _, ops, info = indexed()
    stations.confirm(t.part, t.nx, ops[::-1], info)
    text = stations.html(info)
    assert '2 次装夹' in text and text.count('支承 ') == 2 and text.count('刀轴 ') == 3
    assert text.index('支承 +Z') < text.index('刀轴 +Y') < text.index('支承 −Z')
    assert text.index('刀轴 +Z') < text.index('刀轴 +Y') < text.index('刀轴 −Z')


def test_partial_hole_review_does_not_guess_an_axis_for_unreviewed_operations():
    t, _, _, _, ops = sample()
    info = t.publish(ops)
    frame = dict(plate=FRONT, axis=(0, 1, 0), operations=['REST_LANDS'])
    info['index_review'] = [frame]
    stations.confirm(t.part, t.nx, ops, info)
    assert stations.html(info).count('刀轴 ') == 1
    assert '刀轴 +Y' in stations.html(info)
    frame['plate'] = BACK
    with pytest.raises(ValueError):
        stations.confirm(t.part, t.nx, ops, info)
    frame['plate'] = FRONT
    frame['operations'] *= 2
    with pytest.raises(ValueError):
        stations.confirm(t.part, t.nx, ops, info)


@pytest.mark.parametrize('model', ['3+2', '4A'])
def test_tilt_on_front_plate_accepts_signed_zero_without_creating_new_mount(model):
    t, _, _, _, ops, info = indexed()
    info['station_review'][1]['axis'] = TILT
    label = model + ' (-0.000000,+0.600000,+0.800000)'
    fixed = info['fixed_axis']
    fixed['steps'][1]['axis'] = fixed['setups'][1] = label
    stations.confirm(t.part, t.nx, ops, info)
    assert '刀轴 ' + label in stations.html(info)
    # Region jobs supply a fixed-axis report without a multiside frame audit.
    info.pop('station_review')
    stations.confirm(t.part, t.nx, ops, info)
    assert '刀轴 ' + label in stations.html(info)


@pytest.mark.parametrize('change', [
    'wrong_ordinal', 'boolean', 'missing_support', 'nonfinite', 'empty', 'missing_id',
    'wrong_id', 'reparent', 'step_name', 'sequence', 'axis', 'station', 'support',
    'one_guard_per_station', 'shared_guard', 'frame_order', 'first_owner', 'frame_coverage'
])
def test_reopen_refuses_drift_across_axis_support_program_and_guard(change):
    t, root, _, _, ops, info = indexed()
    group = info['stations'][0]
    rows = info['station_review']
    if change == 'wrong_ordinal':
        group['ordinal'] = 7
    elif change == 'boolean':
        group['ordinal'] = True
    elif change == 'missing_support':
        group['support'] = None
    elif change == 'nonfinite':
        group['support'] = [0, float('nan'), 1]
    elif change == 'empty':
        info['stations'] = []
    elif change == 'missing_id':
        ops[0].attributes.clear()
    elif change == 'wrong_id':
        ops[1].attributes['XC_PROCESS_ID'] = info['operations'][0]
    elif change == 'reparent':
        t.root.members.remove(root)
        root.parent = t.root.members[0]
        root.parent.members.append(root)
    elif change == 'step_name':
        info['fixed_axis']['steps'][0]['name'] = 'RENAMED'
    elif change == 'sequence':
        info['fixed_axis']['setups'].reverse()
    elif change == 'axis':
        rows[1]['axis'] = BACK
    elif change == 'station':
        rows[1]['station'] = 2
    elif change == 'support':
        rows[1]['support'] = (1, 0, 0)
    elif change == 'one_guard_per_station':
        rows[1]['guard_tag'] = 999
    elif change == 'shared_guard':
        rows[2]['guard_tag'] = rows[1]['guard_tag']
    elif change == 'frame_order':
        rows.reverse()
    elif change == 'first_owner':
        rows[1].update(station=2, support=BACK, guard_tag=415)
    elif change == 'frame_coverage':
        rows.pop()
    before = t.state()
    with pytest.raises(ValueError):
        stations.confirm(t.part, t.nx, ops, info)
    assert t.state() == before


@pytest.mark.parametrize('value', [None, '0,NaN,1', '0,0,1'])
def test_managed_support_must_be_intact_before_any_publish_write(value):
    t, _, _, back, ops = sample()
    if value is None:
        back.attributes.pop(stations.SUPPORT)
    else:
        back.attributes[stations.SUPPORT] = value
    before = t.state()
    with pytest.raises(ValueError):
        stations.publish(t.part, t.nx, t.uf, ops)
    assert t.state() == before


def remount_case():
    """A rotary index, one forced side setup and a flip on the same part."""
    import WorkbenchIndexed as indexed
    ctx = dict(machine='5', allow_flip=True)
    side = (1, 0, 0)
    axes = [FRONT, (0, 1, 0), side, BACK]
    fixtures = indexed.placements(ctx, axes, separate={side})
    job = dict(strategy='channel', axes=axes, fixtures=fixtures, separate=[side])
    entries, moves, ops = [], {}, []
    for k, f in enumerate(fixtures):
        f['guard_tag'] = 50 + f['station']
        name = 'OP_%d' % k
        entries.append(dict(name=name, axis=f['axis'], guard_tag=f['guard_tag']))
        moves[name] = dict(axis=f['axis'])
        ops.append(NS(Name=name))
    result = dict(multiside=job, rows=[], auxiliary=entries,
                  original=dict(motion=dict(operations=moves)))
    return ctx, result, ops


def test_force_side_setup_survives_json_reload_and_mixed_vector_containers():
    import WorkbenchIndexed as indexed
    import WorkbenchMachine as machine
    ctx, original, ops = remount_case()
    machine.verify_result(ctx, original, ops)
    raw = json.dumps(original)
    loaded = json.loads(raw)
    job = loaded['multiside']
    expected = indexed.placements(ctx, job['axes'], job['separate'])
    assert [f['station'] for f in expected] == [1, 1, 2, 3]
    assert [f['support'] for f in expected] == [FRONT, FRONT, (1, 0, 0), BACK]
    machine.verify_result(ctx, loaded, ops)
    assert json.dumps(loaded) == raw
    loaded['auxiliary'] = original['auxiliary']
    machine.verify_result(ctx, loaded, ops)


@pytest.mark.parametrize('change', [
    'lost_remount', 'unknown_remount', 'invalid_axis', 'duplicate_axis', 'station',
    'plate', 'different_axis', 'boolean_guard', 'guard_shared', 'guard_changed',
    'manual_nan', 'motion', 'operation_guard', 'not_allowed', 'machine', 'order',
    'missing_operation', 'duplicate_operation', 'invalid_backing'
])
def test_json_normalization_cannot_mask_setup_or_path_mismatch(change):
    import WorkbenchMachine as machine
    ctx, result, ops = remount_case()
    result = json.loads(json.dumps(result))
    job = result['multiside']
    frames = job['fixtures']
    motion = result['original']['motion']['operations']
    if change == 'lost_remount':
        job['separate'].clear()
    elif change == 'unknown_remount':
        job['separate'] = [[-1, 0, 0]]
    elif change == 'invalid_axis':
        job['separate'] = [[True, 0, 0]]
    elif change == 'duplicate_axis':
        job['separate'] *= 2
    elif change == 'station':
        frames[0]['station'] = True
    elif change == 'plate':
        frames[1]['support'] = BACK
    elif change == 'different_axis':
        frames[1]['axis'] = (0, 1, 0.0000001)
    elif change == 'boolean_guard':
        frames[2]['guard_tag'] = result['auxiliary'][2]['guard_tag'] = True
    elif change == 'guard_shared':
        frames[2]['guard_tag'] = result['auxiliary'][2]['guard_tag'] = frames[0]['guard_tag']
    elif change == 'guard_changed':
        frames[1]['guard_tag'] = result['auxiliary'][1]['guard_tag'] = 71
    elif change == 'manual_nan':
        motion['OP_2']['axis'] = [float('nan'), 0, 0]
    elif change == 'motion':
        motion['OP_2']['axis'] = [0, 1, 0]
    elif change == 'operation_guard':
        result['auxiliary'][2]['guard_tag'] = 99
    elif change == 'not_allowed':
        ctx['allow_flip'] = False
    elif change == 'machine':
        ctx['machine'] = '4C'
    elif change == 'order':
        job['axes'][1], job['axes'][2] = job['axes'][2], job['axes'][1]
    elif change == 'missing_operation':
        result['auxiliary'].pop()
    elif change == 'duplicate_operation':
        result['auxiliary'].append(result['auxiliary'][0])
    elif change == 'invalid_backing':
        motion['OP_0']['backing'] = [0, 0, True]
    with pytest.raises(ValueError):
        machine.verify_result(ctx, result, ops)
