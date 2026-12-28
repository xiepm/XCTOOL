"""Scope the frame witness to the exact builder call even across failures."""
import pytest
import WorkbenchCsvFrame as frame
import WorkbenchCsvSlot as slot


@pytest.mark.parametrize('e',[dict(source=dict(process_type=t,csv_sha256='a'*64)) for t in ('301','303','503')]+[dict(derived_from='CV_01_01')])
def test_scoped_event_and_rollback(e):
    ctx={}
    def calculate(c,nx,op):
        assert c['frame_path_event'] is e
        with pytest.raises(ValueError,match='尚未结束'):
            frame._frame_path(c,nx,op,e,calculate)
        if op=='error':raise ValueError('guard rejected')
        return op
    with pytest.raises(ValueError,match='guard rejected'):
        frame._frame_path(ctx,None,'error',e,calculate)
    assert ctx=={}
    assert frame._frame_path(ctx,None,'good',e,calculate)=='good'
    assert ctx=={}


@pytest.mark.parametrize('source',[dict(process_type='503',csv_sha256=slot.TABLE),dict(process_type='15')])
def test_dedicated_inheritance_does_not_use_frame_rules(source):
    def calculate(c,nx,op):
        assert 'frame_path_event' not in c
        return 'own adapter'
    assert frame._frame_path({},None,'op',dict(source=source),calculate)=='own adapter'
