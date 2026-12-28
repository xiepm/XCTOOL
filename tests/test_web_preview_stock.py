import pytest
from contextlib import nullcontext
import WorkbenchIndexed as indexed
import WorkbenchWeb as web
from test_lane09_web import case

@pytest.mark.parametrize('rotated',[True,False])
@pytest.mark.parametrize('machine',['3','5'])
@pytest.mark.parametrize('trial',[True,False])
def test_web_preview_uses_same_stock_as_native_pair(rotated,machine,trial):
    _,job=case(rotated=rotated,machine=machine)
    axis=tuple(job['web']['side_axis'])
    with web.faced_stock_trial() if trial else nullcontext():
        output=indexed.preview(job,axis)
        rough,finish=next(output),next(output)
        assert ('接续背面找平后的三维在制品' in rough[1]) == (trial and machine=='5')
        assert ('以初始毛坯计算' in rough[1]) == (not trial or machine=='3')
        assert '接续侧面开粗后的三维在制品' in finish[1]
        assert [i[1].split(' · ')[0] for i in (rough,finish)]==[cut.cutter for cut in web.side_cuts(job)]
