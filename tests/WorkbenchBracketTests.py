"""Fixed-axis contracts, based on synthetic triangles and bundled public resources."""
from pathlib import Path
import json
import pytest
import WorkbenchBracket as bracket
import WorkbenchPassages as passage
import WorkbenchFixedReport as panel
from WorkbenchCurrent import require_parametric
from types import SimpleNamespace as NS
from xc_feature_coverage import supported_transitions

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('axis',range(3))
def test_projected_passage_rejects_membrane_and_lip(axis):
    import numpy as np
    vector=[float(i==axis) for i in range(3)]
    bore=dict(feature_id='A',axis=vector,center=[0.,0.,0.],diameter=8.)
    def proof(xy):
        pts=np.insert(np.array(xy,dtype=float),axis,2.,axis=1)
        return passage.check(pts,bore,.06)
    assert proof([[4,-5],[4,5],[8,2]])['passed']
    assert not proof([[3,-5],[3,5],[8,2]])['passed']
    assert proof([[-6,-6],[6,-6],[0,8]])['clear_diameter_mm']==0.
    assert proof([[5,0],[5,0],[5,0]])['passed']
    with pytest.raises(ValueError):proof([[5,0],[5,0],[float('nan'),1]])


def test_planar_support_not_a_bevel():
    def bevel(tag,size,parents):
        return dict(entity='chamfer',size_mm=size,face_tag=tag,support_face_tags=parents)
    items=[bevel(1,8,[2,3]),bevel(2,1,[1,5]),bevel(3,1,[1,6]),bevel(4,6,[2,3])]
    assert [v['face_tag'] for v in supported_transitions(items)]==[2,3,4]


def test_empty_path_or_unbound_drill_cannot_be_silently_regenerated():
    nx=NS(NXObject=NS(AttributeType=NS(String=1)))
    require_parametric([NS(HasUserAttribute=lambda *a:False)],nx)
    fixed=NS(HasUserAttribute=lambda *a:True,GetStringUserAttribute=lambda *a:'XCTOOL fixed-axis CLSF')
    with pytest.raises(ValueError,match='固定轴'):require_parametric([fixed],nx)


def test_synthetic_snapshot_rejects_false_pass():
    import jsonschema
    sample=json.loads((ROOT/'examples/xc_fixed_axis.json').read_bytes())
    schema=json.loads((ROOT/'schemas/xc_fixed_axis.schema.json').read_bytes())
    jsonschema.validate(sample,schema)
    assert '待检查' in panel.html(sample)
    sample['simulation_clear']=True
    with pytest.raises(jsonschema.ValidationError):jsonschema.validate(sample,schema)


def test_plan_uses_local_reach_and_finishes_both_ledge_edges():
    g=dict(bounds=[0.,0.,0.,88.,17.,80.],blank=[-1.,-1.,0.,89.,18.,81.],
           wl=12.,wr=76.,ledge=70.,web=9.,bevel=1.,radius=4.)
    tool=dict(dimensions_mm={'D':10.})
    schedule=list(bracket.slabs(g,tool))
    assert {axis for _,axis,_ in schedule}==set(panel.LABELS)
    for name,axis,paths in schedule:
        if name not in ('LEFT','RIGHT'):continue
        x=g['wl'] if name=='LEFT' else g['wr']
        assert paths[-1][-2:]==[(x,18.,65.),(x,-1.,65.)]
    assert list(bracket.finish_web(g,tool))[-1][1]==g['web']


def test_drill_identity_checks_full_library():
    import WorkbenchP4 as p4,xc_hole_tools
    source=next((ROOT/'runtime/installed').rglob('XCWB_V9_Complex.ms'))
    drill=next(t for t in xc_hole_tools.catalog(source)['tools'] if t['name']=='Z6.5' and t['family']=='drill')
    drill.update(point_angle=drill['fields']['230']['value'])
    assert p4.library_drill(drill)
    assert not p4.library_drill(dict(drill,selected_id='virtual:TEST'))
    with pytest.raises(ValueError):p4.library_drill(dict(drill,point_angle=1.))
    with pytest.raises(ValueError):p4.library_drill(dict(drill,offset=0,selected_id='unknown'))


def test_protected_features_and_user_choices_avoid_fixed_route():
    item=dict(level='P4',kind='through_bore',thread_data=[])
    plan=dict(analysis=dict(units='mm'),config=dict(face_policy={'protected':[12]}),
              process_lookup=dict(items=[item]))
    assert bracket.profile(plan) is None
    plan['config']=dict(automatic_rough_family='mixed',automatic_hole_method='mill_only')
    assert bracket.profile(plan) is None
    item.update(thread_data=['explicit'])
    assert bracket.profile(plan) is None
