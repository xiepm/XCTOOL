"""Re-check display names and original IDs at the point of action."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'runtime/xc'),str(ROOT/'src')]
import xc_command_ui as ui


def test_display_only_and_search_uses_original_keys():
    rows=[dict(name=n,key=i,path=str(i)) for i,n in enumerate(('DK-45','DK-45','xc_ms_hole_v1','mill_planar'))]
    ui._titles(rows)
    assert [q['caption'] for q in rows]==['Holes45（45钢孔加工）','Holes45_02（45钢孔加工）',
                                           'XCHoleV1（孔加工）','PlanarMill（平面铣）']
    assert rows[1]['name']=='DK-45' and rows[1]['key']==1 and rows[1]['path']=='1'


def op():
    def attr(k,i):
        assert k=='XC_PROCESS_ID' and i==-1
        return 'XC_ENTRY_05'
    return ui._identity(SimpleNamespace(Tag=3,Name='DRILL_02（钻孔）',GetStringUserAttribute=attr))


def test_user_existing_operations_remain_separate():
    one=op()
    user=ui._identity(SimpleNamespace(Tag=4,Name='XC_ENTRY_04'))
    assert ui.explicit_scope([one,user],prefix='DRILL')==[one]
    assert ui.explicit_scope([one],prefix='XC_ENTRY')==[one]
    with pytest.raises(ValueError,match='不同工序'):ui.explicit_scope([one,user],prefix='XC_ENTRY')
    assert ui.explicit_scope([one,user],selected_tags=[4])==[user]


def model():
    current=dict(part_tag=10,part_path='demo.prt',operations=[op()])
    past=[]
    def invoke(action,cfg):
        past.append((action,json.loads(cfg)))
        if action=='tools/list':
            return json.dumps(dict(source=dict(part_tag=10,part_path='demo.prt'),
                                   operations=[dict(tag=3,name='DRILL_02（钻孔）')]))
        return '{"ok":true}'
    return ui.CommandModel('verify',SimpleNamespace(invoke=invoke),lambda:current),current,past


def test_selected_original_invokes_actual_name():
    m,_,calls=model()
    q,=ui.explicit_scope(m.refresh(),prefix='XC_ENTRY')
    assert m.act([q['key']])['ok']
    assert calls[-1]==('verify',{'operation_names':['DRILL_02（钻孔）']})


def test_changed_identity_prevents_action_and_stale_selection():
    m,current,calls=model()
    m.refresh()
    current['operations'][0]['process_id']='XC_ENTRY_09'
    with pytest.raises(ValueError,match='身份'):m.act([3])
    current['operations'].clear()
    with pytest.raises(ValueError,match='目录'):m.refresh()
    assert not m.rows and all(v[0]=='tools/list' for v in calls)
