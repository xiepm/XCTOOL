"""Bind actual NX SingleMoves to measured per-minute values without changing receipts."""
from copy import deepcopy
import hashlib

import pytest

import WorkbenchNativeDrill as drill


# T132K/J027, SRC_DR_006_2 (+Y). Retain the four-place CLSF positions and
# modal return, but omit non-motion paint instructions and private tool IDs.
NAME = 'SRC_DR_006_2'
BLOCK = """TOOL PATH/SRC_DR_006_2,TOOL,P4_Z3.3
TLDATA/DRILL,MILL,3.3000,0.0000,50.0000,120.0000,35.0000
MSYS/0.0000,8.0000,37.0000,1.0000000,0.0000000,0.0000000,0.0000000,0.0000000,1.0000000
RAPID
GOTO/-23.5700,17.4300,19.0000,0.0000000,0.0000000,1.0000000
FEDRAT/MMPM,150.0000
GOTO/-23.5700,17.4300,3.0000
FEDRAT/600.0000
GOTO/-23.5700,17.4300,-9.1026
GOTO/-23.5700,17.4300,3.0000
RAPID
GOTO/-23.5700,17.4300,19.0000
END-OF-PATH
"""


def sample(block=BLOCK):
    raw = block.encode('ascii')
    rec = dict(name=NAME, builder='HoleDrillingBuilder', subtype='DRILLING',
               tool_id='fixture:drill', tool='P4_Z3.3', approach_feed=150., feed=600., retract_feed=600.)
    seg = dict(center=[-23.570000000000007, 8., 19.57], axis=[0, 1, 0], depth=9.102627944162878,
               explicit_nx_drill=True, clearance_abs=27., approach_mm=3.)
    move = dict(source='NX SingleMoves', axis=[0., 1., 0.], clear=3., feedto=-seg['depth'],
                return_verified=True)
    event = dict(name=NAME, segment=seg, retained=True, motion_readback=move, tool=rec['tool_id'],
                 native_builder=rec['builder'], adapter='hole_making/DRILLING',
                 stage=dict(subtype='COUNTERBORING'))
    step = dict(name=NAME, status='CHECKED', attempts=[event])
    # The digest covers even the deliberately corrupted samples. A hash check
    # alone cannot detect a changed feed value or a wrong feed unit.
    final = dict(clsf_sha256=hashlib.sha256(raw).hexdigest(),
                 motion=dict(operations={NAME: dict(single_moves=deepcopy(move))}))
    state = dict(rows=[dict(native=[step])], final_verification='cleanup', cleanup=final,
                 operations=[NAME], production_release=False)
    audit = dict(operations=[dict(id=NAME, record=rec)], production_release=False)
    return state, audit, raw


def test_side_drill_modal_return_and_independent_retract_are_read_only():
    args = sample()
    original = deepcopy(args)
    assert drill.verify_feeds(*args) == 1
    assert args == original
    state, audit, raw = sample(BLOCK.replace('-9.1026\n', '-9.1026\nFEDRAT/450\n'))
    audit['operations'][0]['record']['retract_feed'] = 450.
    assert drill.verify_feeds(state, audit, raw) == 1


@pytest.mark.parametrize('before,after,reason', [
    ('MMPM,150', 'MMPR,150', '未证实进给单位'),
    ('MMPM,150', '150', '未证实进给单位'),
    ('MMPM,150', 'MMPM,999', 'approach_feed'),
    ('FEDRAT/600', 'FEDRAT/6000', '不符 feed'),
    ('FEDRAT/600', 'FEDRAT/IPM,600', '未证实进给单位'),
    ('FEDRAT/600', 'FEDRAT/MMPM,600,600', '未证实进给单位'),
    ('FEDRAT/600', 'FEDRAT/0', '进给无效'),
    ('FEDRAT/600.0000', 'FEDRAT/NaN', '进给无效'),
    ('FEDRAT/600', 'FEDRAT/6000\nFEDRAT/600', '未用于运动'),
    ('-9.1026\n', '-9.1026\nFEDRAT/450\n', 'retract_feed'),
    ('-9.1026\n', '-9.1026\n FEDRAT/450\n', '未识别'),
    ('-9.1026', '-19.1026', '深度或退刀不符'),
    ('P4_Z3.3', 'P4_Z6', '刀具或构造器'),
])
def test_matching_digest_does_not_excuse_a_wrong_feed_or_binding(before, after, reason):
    assert before in BLOCK
    with pytest.raises(ValueError, match=reason):
        drill.verify_feeds(*sample(BLOCK.replace(before, after)))


@pytest.mark.parametrize('value', [None, True, '600', 0., float('nan'), float('inf'), 599.99])
def test_refuse_unmeasured_or_inconsistent_feeds(value):
    state, audit, raw = sample()
    rec = audit['operations'][0]['record']
    if value is None:
        del rec['feed']
    else:
        rec['feed'] = value
    with pytest.raises(ValueError, match='不符 feed'):
        drill.verify_feeds(state, audit, raw)
    rec.update(feed=600., feed_raw=600.)
    with pytest.raises(ValueError, match='不符 feed'):
        drill.verify_feeds(state, audit, raw)


def test_cycle_routing_and_feed_units_do_not_leak_between_blocks():
    prefix = 'TOOL PATH/OLD,TOOL,D\nFEDRAT/MMPM,150\nCYCLE/DRILL\nCYCLE/OFF\nEND-OF-PATH\n'
    state, audit, raw = sample(prefix + BLOCK.replace('MMPM,150', '150'))
    state['operations'].insert(0, 'OLD')
    audit['operations'].insert(0, dict(id='OLD', record=dict(builder='HoleDrillingBuilder')))
    with pytest.raises(ValueError, match='未证实进给单位'):
        drill.verify_feeds(state, audit, raw)
    legacy = dict(name='OLD', retained=True, segment=dict(ptp=True))
    assert drill.verify_feeds(dict(rows=[dict(native=[dict(attempts=[legacy])])]), {}, prefix.encode()) == 0
    assert drill.verify_feeds({}, {}, prefix.encode()) == 0


def test_single_move_receipts_and_operation_identity_must_agree():
    state, audit, raw = sample()
    step = state['rows'][0]['native'][0]
    step['attempts'].append(dict(retained=False, segment=dict(explicit_nx_drill=True)))
    assert drill.verify_feeds(state, audit, raw) == 1
    with pytest.raises(ValueError, match='摘要'):
        drill.verify_feeds(state, audit, raw+b'\n')
    with pytest.raises(ValueError, match='顺序'):
        drill.verify_feeds(state, dict(operations=[]), raw)
    step['attempts'].append(deepcopy(step['attempts'][0]))
    with pytest.raises(ValueError, match='回读不一致'):
        drill.verify_feeds(state, audit, raw)
    step['attempts'].pop()
    step['attempts'][0]['motion_readback']['return_verified'] = False
    with pytest.raises(ValueError, match='回读不一致'):
        drill.verify_feeds(state, audit, raw)
    state['rows'].clear()
    with pytest.raises(ValueError, match='整批刀位不一致'):
        drill.verify_feeds(state, audit, raw)
