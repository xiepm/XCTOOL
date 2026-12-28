"""Receipt and UI must not conflate an empty held list with parameter approval."""
from pathlib import Path
import sys
import pytest
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','runtime/xc','runtime/p08')]
import WorkbenchAutoCam as auto


def status(summary,held=None,simulation=True):
    return auto._current_status(dict(operations=list(range(9)),held=held or [],parameter_summary=summary,
        fixed_axis=dict(simulation_clear=simulation,checks=[dict(stock=0,missing=0)],virtual=0,custom=0)))


def test_visible_after_generation():
    q = status(dict(count=9,review=9,errors=0))
    assert q.startswith('未放行 · 参数待核 9 道 · 未完成 0 项 · 仿真通过')
    assert '待核 0' not in q
    assert '原始余料/缺料 0/0' in q


@pytest.mark.parametrize('s',[{},None,dict(count=8,review=0,errors=0),
        dict(count=9,review=False,errors=0),dict(count=9,review=10,errors=0)])
def test_fail_closed_if_parameter_counts_missing(s):
    assert '参数未核清' in status(s)
    assert '参数待核 0' not in status(s)


def test_held_separate_and_no_blanket_pass():
    r=status(dict(count=9,review=7,errors=2),['H1'])
    assert '参数拦截 2 道 · 参数待核 7 道 · 未完成 1 项' in r
    assert '仿真通过' not in r
    assert '仿真需复查' in r
    assert '未放行' in r
    q=auto._current_status(dict(operations=['A'],held=[],parameter_summary=dict(count=1,review=1,errors=0)))
    assert '参数待核 1 道' in q and '仿真通过' not in q


def generated(tmp_path):
    import hashlib,json
    order=['B','A']
    labels=dict(A='FINE（精铣）',B='ROUGH（开粗）')
    i=dict(operations=order,labels=labels,production_release=False,
           program=dict(label='XC_PROGRAM（加工程序）'),
           stations=[dict(label='OP10_FRONT（正面装夹）',ordinal=1,id='OP10_FRONT',
                          support=[0.,0.,1.],operations=order)])
    ops=[dict(id=k,label=labels[k],record=dict(name=k,tool='T1',source_name='D12'),
              assessment=dict(errors=[],review=['缺少轴向切深'] if k=='B' else [])) for k in order]
    items=[dict(id=k,status='conditional_not_executed' if k=='C' else 'matched',
                conditional=k=='C',actual_index=None if k=='C' else order.index(k)+1)
           for k in ['A','C','B']]
    i['parameter_summary']=dict(count=2)
    i['preflight_comparison']=dict(actual=2,conditional_not_executed=1)
    for name,field,data in [('parameters','parameters_sha256',dict(summary=i['parameter_summary'],operations=ops)),
           ('preflight_comparison','comparison_sha256',dict(summary=i['preflight_comparison'],items=items))]:
        raw=json.dumps(dict(data,production_release=False)).encode()
        (tmp_path/(name+'.json')).write_bytes(raw)
        i[field]=hashlib.sha256(raw).hexdigest()
    return i


def test_show_committed_order_and_separate_conditionals(tmp_path):
    i=generated(tmp_path)
    result=auto._generated_rows(tmp_path,i,dict(C='WALL（修壁）'))
    assert [k for k,v in result]==['XC_PROGRAM（加工程序）','OP10_FRONT（正面装夹）',
                                  'ROUGH（开粗）','FINE（精铣）','未执行的条件工序','WALL（修壁）']
    assert '缺少轴向切深' in result[2][1] and 'D12 / T1' in result[2][1]
    assert '2 道' in result[0][1] and '本次未执行' in result[-1][1]


@pytest.mark.parametrize('file',['parameters','preflight_comparison'])
def test_refuse_altered_receipts(tmp_path,file):
    i=generated(tmp_path)
    (tmp_path/(file+'.json')).write_bytes(b'{}')
    with pytest.raises(ValueError,match='摘要'):
        auto._generated_rows(tmp_path,i,{})


def test_reject_misassigned_operations(tmp_path):
    i=generated(tmp_path)
    i['stations'][0]['operations']=['A','B']
    with pytest.raises(ValueError,match='装夹'):
        auto._generated_rows(tmp_path,i,{})
