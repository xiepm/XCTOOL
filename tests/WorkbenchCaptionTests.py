"""Names in current-part notices and isolated planar/whole review reports."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS

import pytest

import WorkbenchCurrent as current
import WorkbenchPlanar as planar
import WorkbenchStations as stations
import WorkbenchWhole as whole
from WorkbenchStationsTests import sample


@pytest.fixture
def shown():
    tree, _, _, _, ops = sample()
    info = tree.publish(ops)
    stations.confirm(tree.part, tree.nx, ops, info)
    # JSON object order is not program order.
    info['labels'] = dict(reversed(info['labels'].items()))
    return json.loads(json.dumps(info))


EXPECTED = {
    'SRC_FRONT': 'OP10_FRONT（正面装夹） / MILL_01（铣削） [SRC_FRONT]',
    'REST_LANDS': 'OP10_FRONT（正面装夹） / MILL_02（铣削） [REST_LANDS]',
    'SRC_BACK': 'OP20_BACK（反面装夹） / MILL_03（铣削） [SRC_BACK]',
}


def test_operation_index_uses_retained_source_and_actual_parent(tmp_path,shown):
    folder=tmp_path/'reports'/'here'
    (tmp_path/'docs').mkdir()
    (tmp_path/'docs'/'PARAMETER_CATALOG.html').touch()
    src=dict(template='FBSJ-6061',title='通腰槽粗',csv_sha256='a'*64,row_sha256='b'*64,line=639)
    source=dict(name='SRC_FRONT',retained=True,source=src)
    rest=dict(source,name='REST_LANDS',derived_from='SRC_FRONT')
    alternate=dict(source,name='SRC_BACK',retained=False)
    state=dict(csv_frame=dict(steps=[source,alternate]),auxiliary=[rest])
    text=current.operation_index(folder,shown,state)
    assert text.count('href=')==1 and '派生工序 · '+EXPECTED['SRC_FRONT'] in text
    assert text.index('MILL_01') < text.index('MILL_02') < text.index('MILL_03')
    assert '../../docs/PARAMETER_CATALOG.html#row='+'a'*64+'-L639-'+'b'*64 in text
    assert '#AAAAAAAA-L639' in text and '未绑定原表行' in text
    src['row_sha256']='bad" onclick="'
    assert 'href=' not in current.operation_index(folder,shown,state)


def test_report_keeps_csv_native_and_derived_origins_distinct(tmp_path,shown):
    row=dict(template='DK-6061',title='孔侧',csv_sha256='b'*64,native_sha256='f'*64,
             row_sha256='9'*64,line=1044)
    source=dict(name='SRC_FRONT',retained=True,source=row,feature='H_001')
    child=dict(source,name='REST_LANDS',derived_from=source['name'])
    plan=dict(workbench_binding=dict(resources=dict(hole=dict(path='XCWB-V9吸盘孔.csv',sha256='b'*64))))
    state=dict(csv_frame=dict(steps=[source]),auxiliary=[child])
    text=current.operation_index(tmp_path,shown,state,plan)
    assert text.count('工艺表 · XCWBV9VacuumHoles（XCWB-V9吸盘孔） · #BBBBBBBB-L1044')==1
    assert text.count('NX 原生模板 · Holes6061（6061铝孔加工） · #FFFFFFFF')==1
    assert '派生工序 · '+EXPECTED['SRC_FRONT'] in text
    assert '#FFFFFFFF-L1044' not in text


def test_captions_preserve_program_and_original_operation_order(shown):
    original = deepcopy(shown)
    directory, labels = stations.review_names(shown, iter(EXPECTED))
    assert list(labels.items()) == list(EXPECTED.items())
    assert labels == stations.captions(shown)
    assert 'XC_PROGRAM（加工程序）' in directory
    assert directory.index('OP10_FRONT') < directory.index('MILL_02') < directory.index('OP20_BACK')
    assert directory.index('OP20_BACK') < directory.index('MILL_03')
    for file in ('XC_VIEW.prt', 'evidence.txt', 'parameters.html'):
        assert 'href="display/' + file + '"' in directory
    assert shown == original


def test_legacy_top_level_groups_do_not_invent_parent_or_orientation(shown):
    del shown['program']
    for group in shown['stations']:
        del group['ordinal'], group['support']
    directory, labels = stations.review_names(shown, EXPECTED)
    assert labels == EXPECTED
    assert 'XC_PROGRAM' not in directory and '未记录' in directory
    assert stations.captions(dict(operations=list(EXPECTED))) == {}


@pytest.mark.parametrize('change', ['missing', 'reversed', 'duplicated', 'extra'])
def test_display_copy_must_match_actual_retained_sequence(shown, change):
    keys = list(EXPECTED)
    if change == 'missing':
        keys.pop()
    elif change == 'reversed':
        keys.reverse()
    elif change == 'duplicated':
        keys[1] = keys[0]
    else:
        keys.append('ROLLED_BACK')
    with pytest.raises(ValueError):
        stations.review_names(shown, keys)


@pytest.mark.parametrize('change', ['order', 'missing', 'extra', 'ordinal', 'station', 'label'])
def test_no_display_directory_for_bad_ownership(shown, change):
    if change == 'order':
        shown['stations'][0]['operations'].reverse()
    elif change == 'missing':
        shown['stations'][1]['operations'].clear()
    elif change == 'extra':
        shown['stations'][1]['operations'].append('REST_LANDS')
    elif change == 'ordinal':
        del shown['stations'][0]['ordinal']
    elif change == 'station':
        del shown['stations']
    else:
        del shown['labels']['REST_LANDS']
    with pytest.raises(ValueError):
        stations.review_names(shown, EXPECTED)


@pytest.mark.parametrize('change', ['empty', 'missing_station', 'missing_program', 'duplicate',
                                    'same_group', 'same_operation', 'non_string'])
def test_ambiguous_display_names_are_not_evidence(shown, change):
    labels = shown['labels']
    front, back = shown['stations']
    if change == 'empty':
        labels['REST_LANDS'] = ' \t '
    elif change == 'missing_station':
        del front['label']
    elif change == 'missing_program':
        del shown['program']['label']
    elif change == 'duplicate':
        labels['SRC_BACK'] = ' ' + labels['SRC_FRONT'].lower()
    elif change == 'same_group':
        back['label'] = front['label'].lower()
    elif change == 'same_operation':
        shown['program']['label'] = labels['SRC_BACK']
    else:
        front['label'] = 10
    with pytest.raises(ValueError):
        stations.captions(shown)
    with pytest.raises(ValueError):
        stations.review_names(shown, EXPECTED)


def _report(folder, target, shown):
    item = dict(feature_id='F1', label='平面', kind='step_region', dimensions={}, face_tags=[2],
                thread_data=[], state='recipe', setup='正面', level='P4', name='FBSJ-6061',
                stages=[dict(subtype='台阶粗', title='台阶粗')])
    face = dict(tag=2, uf_type=22, normal=[0., 0., 1.], bounds=[0., 0., 0., 10., 10., 0.])
    plan = dict(process_lookup=dict(items=[item]), analysis=dict(faces=[face]))
    (folder / 'full_plan.json').write_text(json.dumps(plan), 'utf8')
    attempt = dict(name='SRC_FRONT', tool='AT1', retained=True)
    rejected = dict(attempt, name='ROLLED_BACK', retained=False)
    result = dict(operations=list(EXPECTED), tools=[dict(source_id='AT1', name='D6<&>')],
                  rows=[dict(feature_id='F1', native=[dict(attempts=[rejected, attempt])])],
                  csv_frame=dict(steps=[dict(attempt, name='SRC_BACK', feature='F1')]),
                  repair=[dict(attempt, name='REST_LANDS', owners=['F1'])])
    # The optional display copy must not promote an unverified material replay.
    target.report(folder, plan, result, None, shown)
    assert result['operations'] == list(EXPECTED)
    name = 'planar_report.html' if target is planar else 'whole_report.html'
    return (folder / name).read_text('utf8')


@pytest.mark.parametrize('target', [planar, whole])
def test_saved_review_maps_original_keys_and_keeps_failure_visible(tmp_path, target, shown):
    (tmp_path / 'P4_TEST.prt').write_bytes(b'saved validation copy')
    page = _report(tmp_path, target, shown)
    assert 'XC_PROGRAM（加工程序）' in page and 'display/XC_VIEW.prt' in page
    assert all(caption in page for caption in EXPECTED.values())
    assert 'ROLLED_BACK' not in page and 'href="P4_TEST.prt"' in page
    if target is planar:
        assert '补加工 ' + EXPECTED['REST_LANDS'] in page
        assert 'D6&lt;&amp;&gt;' in page and '未放行' in page
    else:
        assert '整件待复核' in page
        assert [page.index(c) for c in EXPECTED.values()] == sorted(page.index(c) for c in EXPECTED.values())


@pytest.mark.parametrize('target', [planar, whole])
def test_translated_display_without_saved_original_has_no_raw_link(tmp_path, target, shown):
    page = _report(tmp_path, target, shown)
    assert 'display/XC_VIEW.prt' in page
    assert 'href="P4_TEST.prt"' not in page and '缺少验证副本' in page


@pytest.mark.parametrize('target', [planar, whole])
def test_missing_display_copy_uses_raw_names_without_links(tmp_path, target):
    # A stale or failed display copy on disk is not a successful reopen.
    stale = tmp_path / 'display'
    stale.mkdir()
    (stale / 'evidence.txt').write_text('unverified', 'utf8')
    (stale / 'XC_VIEW.prt').write_bytes(b'')
    page = _report(tmp_path, target, None)
    assert '双语展示副本未核对' in page and all(k in page for k in EXPECTED)
    assert 'display/' not in page and 'MILL_01' not in page and 'OP10_FRONT' not in page


@pytest.mark.parametrize('target', [planar, whole])
def test_report_refuses_other_jobs_operation_list(tmp_path, target, shown):
    shown['operations'].reverse()
    with pytest.raises(ValueError):
        _report(tmp_path, target, shown)
    assert not list(tmp_path.glob('*report.html'))


def _current(folder, legacy=False):
    tree, root, front, back, ops = sample()
    info = dict(operations=[op.Name for op in ops]) if legacy else tree.publish(ops)
    info.update(mode='平面', recut_count=1, recut='需复核', held=[], unresolved=True,
                warnings={'REST_LANDS': ['FEATURE_BOX_FAILED'], 'SRC_BACK': ['DEGENERATE_TRIANGLES']},
                replay=dict(passed=['SRC_FRONT'], pending=['REST_LANDS', 'SRC_BACK'], transient=[]),
                scan=dict(stock=1, missing=0, mesh=0))
    for op in ops:
        op.AskPathExists = lambda: True
    tree.part.Tag = 99
    tree.setup.CAMOperationCollection = list(reversed(ops))
    ctx = NS(part=tree.part, current_job=(folder, info), plan=dict(process_lookup={}))
    tree.nx.Session = NS(GetSession=lambda: NS(Parts=NS(Work=tree.part), IsBatch=True))
    return ctx, tree.nx, root, front, back, ops


def test_current_notice_names_pending_operations_by_their_actual_station(tmp_path):
    ctx, nx, *_ = _current(tmp_path)
    ctx.part.CAMSetup.CAMOperationCollection.append(NS(Name='MANUAL'))
    lines = current.finish(ctx, nx)
    assert any('装夹 2 次' in s and 'OP10_FRONT' in s and 'OP20_BACK' in s for s in lines)
    pending, = [s for s in lines if '三维复查未通过' in s]
    assert EXPECTED['REST_LANDS'] in pending and EXPECTED['SRC_BACK'] in pending
    assert 'SRC_FRONT' not in pending
    assert '特征框创建失败 1 道 · ' + EXPECTED['REST_LANDS'] in lines
    assert '退化三角面 1 道 · ' + EXPECTED['SRC_BACK'] in lines
    assert any('未放行' in s for s in lines)


def test_current_legacy_notice_keeps_original_keys(tmp_path):
    ctx, nx, *_ = _current(tmp_path, legacy=True)
    lines = current.finish(ctx, nx)
    assert '特征框创建失败 1 道 · REST_LANDS' in lines
    assert not any('OP10_FRONT' in s or 'MILL_01' in s for s in lines)


@pytest.mark.parametrize('change', ['missing_path', 'renamed', 'wrong_part'])
def test_current_does_not_report_missing_operations(tmp_path, change):
    ctx, nx, _, _, _, ops = _current(tmp_path)
    if change == 'missing_path':
        ops[1].AskPathExists = lambda: False
    elif change == 'renamed':
        ops[2].Name = 'OTHER'
    else:
        nx.Session.GetSession = lambda: NS(Parts=NS(Work=NS(Tag=101)), IsBatch=True)
    with pytest.raises(ValueError):
        current.finish(ctx, nx)


@pytest.mark.parametrize('change', ['parent', 'station', 'station_id', 'remount', 'order', 'same_name'])
def test_current_must_recheck_tree_even_when_every_path_name_exists(tmp_path, change):
    ctx, nx, root, front, back, ops = _current(tmp_path)
    if change == 'parent':
        root.Name = 'OTHER_PROGRAM'
    elif change == 'station':
        front.Name = 'OTHER_GROUP'
    elif change == 'station_id':
        back.attributes[stations.ID] = 'OTHER_ID'
    elif change == 'remount':
        root.members.reverse()
    elif change == 'order':
        front.members.reverse()
    else:
        ops[1].attributes['XC_PROCESS_ID'] = 'USER_OPERATION'
    before = deepcopy(ctx.current_job[1])
    assert {op.Name for op in ops if op.AskPathExists()} == set(before['labels'].values())
    with pytest.raises(ValueError):
        current.finish(ctx, nx)
    assert ctx.current_job[1] == before
