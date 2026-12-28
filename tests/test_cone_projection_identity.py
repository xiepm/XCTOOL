"""Reconcile the source cylinder, qualified cone and graph without mutation."""
from copy import deepcopy
import pytest
import xc_template_match as tm
from test_lane06_multihole import pair, FRONT, PILOT

@pytest.mark.parametrize('label',[FRONT,PILOT])
@pytest.mark.parametrize('bad',['none','other_cone','other_edge','body_angle','stale_exit','wrong_width','wrong_index'])
def test_two_qualified_cones(label,bad):
    p=pair(label,(6.,6.))
    a,g=p['analysis'],p['automatic_features']
    one,two=g['features']
    rim=one['hole']['conical_entry']
    other=two['hole']['conical_entry']
    assert rim['face_tag']!=other['face_tag']
    if bad=='other_cone':rim['face_tag']=other['face_tag']
    if bad=='other_edge':rim['large_edge_tag']=other['large_edge_tag']
    if bad=='body_angle':next(f for f in a['faces'] if f['tag']==rim['face_tag'])['radius2']*=.95
    if bad=='stale_exit':one['hole']['exit_face_tags']=[6]
    if bad=='wrong_width':one['width_mm']=8.
    if bad=='wrong_index':one['id']='H_003'
    prior=deepcopy((a,g))
    inputs,issues=tm._hole_inputs(a,g)
    assert (a,g)==prior
    assert inputs[1][1]['kind']=='countersunk_through_bore'
    if bad=='none':
        assert inputs[0][1]['kind']=='countersunk_through_bore'
        assert issues=={}
    else:assert issues=={one['id']:'AXIAL_MAPPING_CONFLICT'}
