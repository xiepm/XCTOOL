from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import WorkbenchP4 as p4,WorkbenchCsvFrame as frame

def cutter(h=p4.FBSJ6,name='D12'):
    return dict(name=name,sha256=h,selected_id=h+':23:10624',sourcekind='flat',
                dimensions_mm=dict(D=12.,R=0.,L=65.,FL=25.))

def test_fbsj_v6_exact_unique(monkeypatch):
    t=cutter()
    ref=dict(sha256=p4.FBSJ6)
    rows=[t,cutter(name='D12-粗')]
    monkeypatch.setattr(p4,'mills',lambda r:rows)
    assert p4.stock_tool(ref,20.)==t
    assert p4.stock_tool(ref,25.1) is None
    rows.append(dict(t))
    assert p4.stock_tool(ref,20.) is None
    rows.pop()
    t['selected_id']=t['sha256']+':23:10625'
    assert p4.stock_tool(ref,20.) is None
    t['selected_id']='x:23:10624'
    with pytest.raises(ValueError):p4.stock_tool(ref,20.)

@pytest.mark.parametrize('attr,value',[('D',11.),('FL',70.),('L',float('nan')),('R',.5)])
def test_reject_incompatible_dimensions(monkeypatch,attr,value):
    t=cutter()
    t['dimensions_mm'][attr]=value
    monkeypatch.setattr(p4,'mills',lambda r:[t])
    assert p4.stock_tool(dict(sha256=p4.FBSJ6),20.) is None

def test_stock_not_cross_bound(monkeypatch):
    h='e'*64
    rows=[cutter(h)]
    monkeypatch.setattr(p4,'mills',lambda r:rows)
    assert p4.stock_tool(dict(sha256=h),20.) is None
    rows.append(cutter(h,'D12-粗'))
    assert p4.stock_tool(dict(sha256=h),20.)==rows[1]
    with pytest.raises(ValueError):p4.stock_tool(dict(sha256=h),0.)

@pytest.mark.parametrize('h',sorted(frame.FRAME6))
def test_v6_frame_source(h):
    lookup=dict(tool_library=dict(sha256=p4.FBSJ6))
    s=dict(csv_sha256=h,unique_tool=True,nx_subtype='PLANAR_MILL')
    r=dict(source=dict(sha256=h),level='P1',stages=[s])
    assert frame.matched_frame(lookup,r)
    assert frame.matched_frame(lookup,dict(r,level='P2'))
    assert not frame.matched_frame({},r)
    assert not frame.matched_frame(lookup,dict(r,level='P3'))
    for rows in ([],[s,dict(s,unique_tool=False)],[dict(s,csv_sha256='other')],[dict(s,nx_subtype='')]):
        assert not frame.matched_frame(lookup,dict(r,stages=rows))
