"""Public XC17 reader contract. In-memory geometry only, no controller or vendor SDK.

Run with the repository's src/ and scripts/. A split development checkout can
point XC_MOUNTED_INTEGRATION at a complete source checkout. Never search a
sibling lane, read a receipt, call a launcher or fall back to another version.
"""
from copy import deepcopy
from hashlib import sha256
from importlib import import_module
from importlib.util import find_spec
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest


TICKET = '10-batch-000000000000'  # wire-format fixture only
SAVED = sha256(b'in-memory public test, no saved part').hexdigest()
PARSER = 'a634429c21341a468cb59ffd8151945d84b2fe37d9aa7d0147fb38fec55abeb2'
CLS = (
    'TOOL PATH/端面,TOOL,T1\nRAPID\nGOTO/0,0,5,0,0,1\n'
    'FEDRAT/MMPM,100.0000\nGOTO/1,0,5\n'
    'CIRCLE/0,0,5,0,0,1,1\nGOTO/0,1,5\n'
    'RAPID\nGOTO/0,1,9\nGOTO/0,1,8\nFEDRAT/100.0000\nGOTO/1,1,8\nEND-OF-PATH\n'
    'TOOL PATH/轮廓,TOOL,T2\nRAPID\nGOTO/1,1,8,0,0,1\n'
    'FEDRAT/MMPM,80.0000\nGOTO/2,1,8\nEND-OF-PATH\n'
).encode('gb18030')
DIGEST = sha256(CLS).hexdigest()


@pytest.fixture(scope='module')
def public():
    """Start with no cached project imports and no tests/ or development paths."""
    root = Path(os.environ.get('XC_MOUNTED_INTEGRATION', Path(__file__).resolve().parents[1])).resolve(strict=True)
    src, scripts = root/'src', root/'scripts'
    parser = scripts/'verify_corner_callbacks.py'
    if 'XC_MOUNTED_INTEGRATION' not in os.environ and not parser.is_file():
        pytest.skip('requires the public scripts/ directory, no private fallback')
    assert parser.stat().st_size < 100_000 and sha256(parser.read_bytes()).hexdigest() == PARSER
    old_path = sys.path[:]

    def selected(name):
        return name.startswith(('Workbench', 'Lane10')) or name == 'verify_corner_callbacks'

    loaded = {name: module for name, module in sys.modules.items() if selected(name)}
    try:
        for name in loaded:
            del sys.modules[name]
        # No project paths outside this source root. Include only the Python
        # standard library alongside the two directories used for pure parsing.
        prefix = Path(sys.base_prefix)
        sys.path[:] = [str(p) for p in (src, scripts, prefix/'Lib', prefix/'DLLs',
                                        prefix/'lib'/('python%d.%d' % sys.version_info[:2]))]
        assert find_spec('Lane10FeedTrace') is None and find_spec('Lane10OpenIPW') is None
        api = NS(root=root, peer=import_module('verify_corner_callbacks'),
                 geometry=import_module('WorkbenchCsvCallbackCoverage'),
                 replay=import_module('WorkbenchCsvBatchReplay'),
                 feed=import_module('WorkbenchCsvFeedCoverage'),
                 audit=import_module('WorkbenchCsvCallbackAudit'),
                 old=import_module('WorkbenchMotionFeedEvents'))
        assert Path(api.peer.__file__).resolve() == parser
        if (src/'WorkbenchCsvTrace17.py').is_file():
            api.xc = import_module('WorkbenchCsvTrace17')
            assert api.xc._reader() is api.peer
        for key, mod in sys.modules.items():
            if selected(key):
                assert Path(mod.__file__).resolve().parent in (src, scripts), key
        yield api
    finally:
        sys.path[:] = old_path
        for name in tuple(sys.modules):
            if selected(name):
                del sys.modules[name]
        sys.modules.update(loaded)


@pytest.fixture(scope='module')
def r19(public):
    if not hasattr(public, 'xc'):
        pytest.skip('this source snapshot predates the R19 offline adapter')
    return public.xc


def _move(a, b, start, end, mode, source=None, feed=None, role=17, kind='直线'):
    return NS(start_line=a, line=b, start=start, end=end, kind=kind, mode=mode, source=source,
              feed=feed, role=role, first_candidate=False)


@pytest.fixture(scope='module')
def sample(public):
    # Independent hand-specified source, endpoint and UF expectations. These
    # are not extracted from a peer join and never form a real review receipt.
    a = {'id': 'OP_A', 'label': '端面', 'record': {'tool': 'T1', 'tool_id': 'fixture-A', 'd': 1}}
    b = {'id': 'OP_B', 'label': '轮廓', 'record': {'tool': 'T2', 'tool_id': 'fixture-B', 'd': 1}}
    moves = (
        _move(3,5,(0,0,5),(1,0,5),'F',4,100),
        _move(5,7,(1,0,5),(0,1,5),'F',4,100,kind='圆弧'),
        _move(7,9,(0,1,5),(0,1,9),'RAPID',8),
        _move(9,10,(0,1,9),(0,1,8),'未知',role=11,kind='轴向'),
        _move(10,12,(0,1,8),(1,1,8),'F',11,100),
    )
    later = (_move(3,5,(1,1,8),(2,1,8),'F',4,80),)
    ops = tuple(public.replay.Operation(row,'fixture',start,True,legs,(),())
                for row, start, legs in ((a,1,moves),(b,14,later)))
    guard = NS(unresolved=('fixture-entry',), production_release=False)
    baseline = public.replay.Replay(None,None,None,(),(),{},ops,guard)
    standard = NS(named_sha256=DIGEST, saved_sha256=SAVED, observed_sha256=None,
                  original=NS(name='OP_A'), rates=((11,100),(17,100)),
                  unknown=(NS(line=10,batch_line=10),))
    scope = NS(standard=standard, observed_counts={'OP_A':0,'OP_B':0})
    coverage = public.feed.Coverage(baseline, scope, (), baseline.unknown_feed_lines)
    geom = public.geometry.geometry(coverage, CLS)
    ledger = public.geometry.diagnose(geom, CLS)
    refs = dict(operations=['OP_A','OP_B'], labels={'OP_A':'端面','OP_B':'轮廓'},
                tools=[a['record'],b['record']], cls_sha256=DIGEST, saved_sha256=SAVED)
    assert public.geometry.verify_trace(coverage, ledger) == ()
    return NS(pair=(coverage, ledger), refs=refs)


def _hex(value):
    return '-' if value is None else value.encode('utf8').hex()


def _rows():
    rows = [['XC17',TICKET,SAVED]]
    labels = (('端面','T1'), ('轮廓','T2'))

    def add(kind, ordinal, *tail):
        rows.append([kind, str(len(rows)), str(ordinal), *tail])

    def event(order, point, motion, xyz, role, unit, value, *, caller='GOTO_output', ref=(None,None)):
        payload = (*labels[order-1], *xyz, role, unit, value, *ref, None, '')
        add('F', order, str(point), caller, motion, *map(_hex,payload))

    add('B',1,*map(_hex,labels[0]))
    event(1,1,'MOM_initial_move','005','RAPID',None,'0')
    event(1,2,'MOM_linear_move','105','CUT','MMPM','100')
    event(1,3,'MOM_circular_move','015','CUT','MMPM','100',caller='MOM_circular_move')
    event(1,3,'MOM_circular_move','015','CUT','MMPM','100.000')
    event(1,4,'MOM_rapid_move','019','RAPID',None,'0')
    event(1,5,'MOM_linear_move','018','ENGAGE','MMPM','100',ref=('MMPM','100'))
    event(1,6,'MOM_linear_move','118','CUT','MMPR','100')
    add('E',1,'6',*map(_hex,labels[0]))
    add('B',2,*map(_hex,labels[1]))
    event(2,1,'MOM_initial_move','118','RAPID',None,'0')
    event(2,2,'MOM_linear_move','218','CUT','MMPM','80')
    add('E',2,'2',*map(_hex,labels[1]))
    add('Z',2)
    return rows


def _wire(rows):
    return ''.join('\t'.join(row)+'\n' for row in rows).encode('ascii')


def _join(public, sample, raw, refs=None):
    return public.peer.join(CLS, CLS, CLS, raw, refs or sample.refs, TICKET)


def _compare(public, sample, raw, result):
    return public.audit.compare(*sample.pair, result, ticket=TICKET, callback_sha256=sha256(raw).hexdigest())


def _offline(xc, sample, raw, **opts):
    opts = dict(dict(ticket=TICKET, before=CLS, observed=CLS, after=CLS,
                     callbacks=raw, callback_sha256=sha256(raw).hexdigest()), **opts)
    return xc.offline(sample.pair, **opts)


def test_independent_baseline_and_noninteractive_join(public, sample):
    raw = _wire(_rows())
    joined = _join(public, sample, raw)
    check = _compare(public, sample, raw, joined)
    assert len(raw.splitlines()) == 15
    assert not joined['audited'] and not joined['production_release'] and not joined['intervention']
    assert joined['state'] == check.state == 'needs_review' and not check.production_release
    assert check.counts == (('OP_A',1,5,1,7,3,1), ('OP_B',1,1,0,2,1,0))
    assert len(set(check.mapped_lines)) == len(check.mapped_lines) == 6
    assert check.unknown_lines == (('OP_A',10,10),)
    assert check.entry_pending == 1 and check.native_uid_count == 0
    first, arc, rapid, missing, bare = joined['operations']['OP_A']['segments']
    assert first['unit_line'] == arc['unit_line'] == 4
    assert [c['site'] for c in arc['calls']] == ['arc_before','arc_endpoint']
    assert [c['raw']['value'] for c in arc['calls']] == ['100','100.000']
    assert rapid['source'] == 8 and missing['recent_rapid'] == (8,9)
    assert missing['standard_mode'] == 'unknown' and missing['status'] == 'programmed_only'
    assert missing['source'] is missing['word'] is missing['unit'] is None
    assert bare['source'] == 11 and bare['unit_line'] is bare['unit'] is None
    assert bare['status'] == 'unverified' and bare['programmed_mm_min'] is None
    second = joined['operations']['OP_B']['anchor']
    assert second['previous'] is second['unit'] is None and second['batch_line'] == 16
    assert second['calls'][0]['raw']['first_cut_unit'] is None
    assert second['calls'][0]['raw']['first_cut_value'] == ''


def test_public_cli_cannot_return_without_private_launcher(public, capsys):
    # Stop before touching the real controller, even on this development host.
    if find_spec('Lane10FeedTrace') is not None:
        pytest.fail('a launcher is visible in the pure-parser process')
    assert public.peer.main([TICKET]) == 2
    assert 'Lane10FeedTrace' in capsys.readouterr().err
    assert 'Lane10FeedTrace' not in sys.modules


def test_standard_trace_cli_is_available_but_rejects_an_empty_case(public, tmp_path, capsys):
    # Only the CSV entry of this module is a CLI. It has no XC17 ticket fallback.
    ramp = import_module('WorkbenchRampTrace')
    assert ramp.csv_motion_main([str(tmp_path), str(tmp_path/'missing.json')]) == 2
    assert 'INVALID' in capsys.readouterr().err
    assert Path(sys.modules['WorkbenchCsvMotionTrace'].__file__).resolve().parent == public.root/'src'
    assert 'Lane10FeedTrace' not in sys.modules


def test_old_in_band_markers_do_not_become_sidecar_records(public, sample):
    coverage, ledger = sample.pair
    mark = b'$$ XCFEED CUT MMPM 100\n'
    one = CLS.replace(b'CIRCLE/', mark+b'CIRCLE/')
    both = one.replace(b'GOTO/0,1,5', mark+b'GOTO/0,1,5')
    old = public.old.markers(CLS.decode('gb18030'), one.decode('gb18030'), ['OP_A','OP_B'])
    assert old == {'OP_A': {7: ('CUT','MMPM',100)}, 'OP_B': {}}
    with pytest.raises(ValueError):
        public.old.markers(CLS.decode('gb18030'), both.decode('gb18030'), ['OP_A','OP_B'])
    assert public.geometry.diagnose(ledger.geometry, both).arc_totals == {'duplicate_same':1}
    with pytest.raises(ValueError):
        public.peer.join(CLS,one,CLS,_wire(_rows()),sample.refs,TICKET)
    rebound = dict(sample.refs, cls_sha256=sha256(one).hexdigest())
    with pytest.raises(ValueError):
        public.peer.join(one,one,one,_wire(_rows()),rebound,TICKET)
    with pytest.raises(ValueError):
        public.old.markers(CLS.decode('gb18030'), _wire(_rows()).decode('ascii'), ['OP_A','OP_B'])
    assert coverage.unknown_feed_lines == (('OP_A',10,10),)


def test_old_reader_requests_only_its_own_format(public, tmp_path):
    seen = []
    def small(path, pin=None):
        assert path.parent == tmp_path
        seen.append((path.name, pin))
        return CLS if pin else CLS.replace(b'CIRCLE/', b'$$ XCFEED CUT MMPM 100\nCIRCLE/')

    old = public.old.recorded(tmp_path, small, DIGEST, 'gb18030', ['OP_A','OP_B'], SAVED)
    assert old['OP_A'][7] == ('CUT','MMPM',100)
    assert seen == [('before.cls', DIGEST), ('after.cls', DIGEST), ('observed_'+SAVED+'.cls', None)]


@pytest.mark.parametrize('field', ['tool_id','ticket','batch_previous','raw_tool','unit_line',
                                   'previous_rapid','native_uid','state','release','counters'])
def test_independent_recheck_rejects_borrowed_identity_or_credit(public, sample, field):
    raw = _wire(_rows())
    refs = deepcopy(sample.refs)
    if field == 'tool_id':
        # The physical wire has tool names only. join takes the UID from its
        # caller, so a changed reference list must fail the second reader.
        refs['tools'][0]['tool_id'] = 'fixture-B'
    data = _join(public, sample, raw, refs)
    seg = data['operations']['OP_A']['segments'][3]
    if field == 'tool_id':
        assert seg['tool_id'] == 'fixture-B' and not data['audited']
    elif field == 'ticket':
        data['ticket'] = '10-batch-111111111111'
    elif field == 'batch_previous':
        seg['batch_previous'] = 7
    elif field == 'raw_tool':
        seg['calls'][0]['raw']['tool'] = 'T2'
    elif field == 'unit_line':
        seg.update(unit='MMPM', unit_line=4)
    elif field == 'previous_rapid':
        seg['recent_rapid'] = (2,3)
    elif field == 'native_uid':
        seg['native_event_uid'] = str(seg['calls'][0]['serial'])
    elif field == 'state':
        data['state'] = 'passed'
    elif field == 'release':
        data['production_release'] = True
    elif field == 'counters':
        data['summary']['OP_A']['unknown'] = 0
    with pytest.raises(ValueError):
        _compare(public, sample, raw, data)


def _damage(what):
    rows = _rows()
    changes = {
        'header': (1,2,'0'*64), 'nonzero_anchor': (3,13,_hex('100')),
        'unit_on_active': (4,12,_hex('MMPR')), 'arc_site': (5,4,'GOTO_output'),
        'arc_delta': (6,13,_hex('100.000001')), 'arc_ref': (6,15,_hex('1')),
        'arc_unit': (6,12,_hex('MMPR')), 'rapid_role': (7,11,_hex('CUT')),
        'unknown_point': (8,3,'4'), 'wrong_tool': (8,7,_hex('T2')),
        'unknown_position': (8,10,_hex('8.0001')), 'non_finite': (8,13,_hex('NaN')),
        'invalid_hex': (8,11,'5A'), 'end_count': (10,3,'5'),
        'wrong_path': (11,3,_hex('端面')), 'same_xyz_next_operation': (12,2,'1'),
        'end': (15,0,'E')}
    if what in changes:
        line, col, value = changes[what]
        rows[line-1][col] = value
    elif what == 'double_endpoint':
        rows.insert(6, list(rows[5]))
    else:
        rows.pop({'no_anchor':2,'no_arc_start':4,'no_arc_end':5,'no_unknown':7}[what])
    for serial, r in enumerate(rows[1:],1):
        r[1] = str(serial)
    return _wire(rows)


@pytest.fixture(params=[
    'header','nonzero_anchor','unit_on_active','arc_site','arc_delta','arc_ref',
    'arc_unit','rapid_role','unknown_point','wrong_tool','unknown_position','non_finite',
    'invalid_hex','end_count','wrong_path','same_xyz_next_operation','end','double_endpoint',
    'no_anchor','no_arc_start','no_arc_end','no_unknown'])
def damaged(request):
    return _damage(request.param)


def test_peer_rejects_corrupt_records(public, sample, damaged):
    with pytest.raises(ValueError):
        _join(public, sample, damaged)
    assert sample.pair[0].unknown_feed_lines == (('OP_A',10,10),)


def test_r19_independently_rejects_same_corruption(r19, sample, damaged):
    # Direct second decoder, even when the first one has refused the file.
    with pytest.raises(ValueError):
        r19._wire(damaged, TICKET, *sample.pair)
    assert sample.pair[0].unknown_feed_lines == (('OP_A',10,10),)


def test_offline_sidecar_has_no_receipt_or_formal_authority(r19, sample):
    result = _offline(r19, sample, _wire(_rows()))
    assert not result.audited and not result.production_release and not result.intervention
    assert result.state == 'needs_review' and result.receipt_sha256 is None
    assert result.reasons == {'numeric_match':1}
    row, = result.positions
    assert (row.line, row.batch_line, row.tsv_line, row.point, row.uf) == (10,10,8,5,11)
    assert row.definition == 'offline' and len(result.unknown_feed_lines) == 1
    assert result.entry_review.unresolved == ('fixture-entry',)
    if find_spec('Lane10FeedTrace') is not None:
        pytest.fail('the public parser must not see private launchers')
    with pytest.raises(ValueError, match='ENTRY'):
        r19.returned(sample.pair, ticket=TICKET, receipt_sha256='0'*64)
    assert 'Lane10FeedTrace' not in sys.modules


@pytest.mark.parametrize('key', ['before','observed','after','callback_sha256'])
def test_missing_or_mismatched_inputs_stay_refused(r19, sample, key):
    value = CLS+b' ' if key != 'callback_sha256' else DIGEST
    with pytest.raises(ValueError):
        _offline(r19, sample, _wire(_rows()), **{key:value})


@pytest.mark.parametrize('index,value,status', [
    (11,'CUT','role_conflict'), (12,'MMPR','unverified'), (13,'99','reference_conflict'),
    (14,'PERCENT','reference_unverified'), (15,None,'reference_unverified')])
def test_mismatched_entry_or_unit_does_not_reduce_unknowns(r19, sample, index, value, status):
    rows = _rows()
    rows[7][index] = _hex(value)
    result = _offline(r19, sample, _wire(rows))
    assert result.reasons == {status:1}
    assert result.unknown_feed_lines == (('OP_A',10,10),)
    assert result.entry_review.unresolved == ('fixture-entry',)
