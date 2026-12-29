"""The user should know which cut or scan stopped an otherwise valid repair."""
import pytest
import WorkbenchRecut as qc


def scans():
    return [dict(offset_mm=offset,stock=30,missing=0,boundary_or_nonmanifold_edges=0)
            for offset in (.18,.06)]


def test_stock_before_repair_is_not_a_defect(monkeypatch):
    monkeypatch.setattr(qc,'valid',lambda ev:ev['ok'])
    qc.require_recut_input({'motion':{'unresolved':[]}},[dict(ok=True)],scans(),'停止补加工')


def test_unverified_web_names_the_station_and_point(monkeypatch):
    monkeypatch.setattr(qc,'valid',lambda ev:ev['ok'])
    motion=dict(unresolved=['SRC_WEB'],operations={'SRC_WEB':dict(error='直降净空待核 L1062')})
    series=scans()
    series[1].update(missing=4,boundary_or_nonmanifold_edges=2)
    with pytest.raises(ValueError) as e:
        qc.require_recut_input({'motion':motion},[dict(ok=False,name='OP2')],series,'停止补加工')
    assert all(k in str(e.value) for k in
               ('停止补加工','SRC_WEB','L1062','OP2','0.06 mm','缺料 4 点','异常边 2 条'))


def test_unknown_motion_never_authorizes_cleanup():
    with pytest.raises(ValueError,match='刀位复核结果缺失'):
        qc.require_recut_input({},[],scans(),'未通过')
    with pytest.raises(ValueError,match='双档'):
        qc.require_recut_input({'motion':{'unresolved':[]}},[],scans()[:1],'未通过')
