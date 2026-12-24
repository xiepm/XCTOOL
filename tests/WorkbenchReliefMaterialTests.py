"""Keep the side-access native IPW profile consistent through failures and nested replays."""
from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import patch

import pytest
from types import SimpleNamespace

import WorkbenchCsvFrame as frame

import WorkbenchMaterial as mat
import WorkbenchRegions as regions


def test_round_pocket_precision_does_not_loosen_existing_finish():
    t=SimpleNamespace(Value0=.01,Value1=.00025,InheritanceStatus=True)
    point=SimpleNamespace(Coordinates=SimpleNamespace(X=1,Y=2,Z=3))
    builder=SimpleNamespace(UseExactPositioning=True,CutParameters=SimpleNamespace(Tolerances=t),
                            NonCuttingBuilder=SimpleNamespace(GetRegionStartPoints=lambda:[point]))
    ev=dict(finish_tolerance_mm=frame.pin_finish_tolerance(builder.CutParameters),start_point=[1,2,3])
    assert ev['finish_tolerance_mm']==[.001,.00025] and not t.InheritanceStatus
    frame.verify_finish_tolerance(builder,ev)
    builder.UseExactPositioning=False
    with pytest.raises(ValueError,match='NX'):
        frame.verify_finish_tolerance(builder,ev)
    builder.UseExactPositioning=True
    t.Value0=.01
    with pytest.raises(ValueError):
        frame.verify_finish_tolerance(builder,ev)
    t.Value1=0.
    with pytest.raises(ValueError):
        frame.pin_finish_tolerance(builder.CutParameters)


def test_indexed_bore_match_requires_unique_current_cylinder():
    face=SimpleNamespace(Tag=41)
    other=SimpleNamespace(Tag=42)
    item=SimpleNamespace(Type='STEP1HOLE',GetFaces=lambda:[face])
    composite=SimpleNamespace(Type='STEP1HOLE',GetFaces=lambda:[face,other])
    wrong=SimpleNamespace(Type='STEP1POCKET',GetFaces=lambda:[face])
    assert regions.unique_bores([item],{41})=={41:item}
    for choices in ([],[item,item],[composite],[wrong]):
        with pytest.raises(ValueError):
            regions.unique_bores(choices,{41})
    with pytest.raises(ValueError):
        regions.unique_bores([item],{42})
    assert regions.indexed_features(None,7,[dict(kind='through_bore')],None)=={}


def test_relief_has_private_settings():
    before = deepcopy(mat.PROFILE)
    local = mat.relief_profile()
    assert local['ipw']['needle_count'] == 1500
    assert local['ipw']['chordal_tolerance_mm'] == .0005
    assert local['ipw']['model_refinement'] is False
    local['ipw'].clear()
    local['resource_budget'].clear()
    assert mat.PROFILE == before
    assert mat.relief_profile()['ipw']['needle_count'] == 1500
    assert mat.relief_profile()['resource_budget'] == before['resource_budget']


@pytest.mark.parametrize('failure', [False, True])
def test_precision_precedes_first_cut_and_restores_on_exit(failure):
    history = []

    @contextmanager
    def preferences(desc):
        assert desc['execution']['numerical_profile'] == mat.relief_profile()
        history.append('bound')
        try:
            yield {}
        finally:
            history.append('restored')

    def generate(*args):
        assert history == ['bound']
        history.append('paths')
        if failure:
            raise ValueError('controlled failure')
        return 3

    args = (None, None, {}, None, {}, dict(reliefs=[dict(feature='A')]), [], {})
    with patch.object(mat, '_runtime', return_value=(None, preferences)), patch.object(regions, '_execute', generate):
        if failure:
            with pytest.raises(ValueError, match='controlled failure'):
                regions.execute(*args)
        else:
            assert regions.execute(*args) == 3
    assert history == ['bound', 'paths', 'restored']


def test_other_regions_keep_their_settings():
    with patch.object(mat, '_runtime', side_effect=AssertionError), patch.object(regions, '_execute', return_value=2):
        assert regions.execute(None, None, {}, None, {}, dict(reliefs=[]), [], {}) == 2
