"""Show the selected open approach only while evaluating that isolated mode."""
import pytest
import WorkbenchIndexed as indexed
import WorkbenchWeb as web
from test_lane09_web import case


@pytest.mark.parametrize('rotated',[False,True])
@pytest.mark.parametrize('mode',['Arc','AlongVector'])
def test_scoped_approach_preview_preserves_labels_and_resets(mode,rotated):
    _,job=case(rotated)
    roots=[tuple(v['axis']) for v in job['web']['roots']]
    def collect():
        return [next(indexed.preview(job,axis)) for axis in roots]
    normal=collect()
    assert all('按在制品清根' in desc and '开区侧向引入试算' not in desc for _,desc in normal)
    with web.root_entry_trial(mode):
        trial=collect()
        for axis,(title,desc),(plain,info) in zip(roots,trial,normal):
            assert title==plain and desc.startswith(info)
            assert desc.endswith(web.root_region(web.END[axis])) and mode in desc
    assert collect()==normal
