"""Offline tests for both original colour-6 Z-level rows. No NX or generated evidence."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ('scripts', 'src', 'runtime/xc', 'runtime/p08')]
import template_evidence as evidence
import WorkbenchCsvSlope as slope


@pytest.fixture(scope='module')
def rows():
    # Both templates use the same row digest, but distinct table and tool identities.
    result = {key[0]: (key, item) for key, item in evidence.inventory().items()
              if slope.COLORS.get(key[0]) == 6 and key[1] == 28}
    assert len(result) == 2
    return result


def geometry():
    sets = []

    def create():
        items = []
        return NS(Selection=NS(Add=items.extend), GetItems=lambda: items)

    return NS(GeometryList=NS(GetContents=lambda: sets, Append=sets.append), CreateGeometrySet=create)


class ZLevelMillingBuilder:
    """Minimal NX stand-in, exercising real binding, geometry and parameter checks."""
    def __init__(self):
        self.ToolChangeSetting = NS(NumberToggle=False, AdjustRegisterToggle=False, CutcomRegisterToggle=False)
        self.FeedsBuilder = NS(SpindleRpmToggle=True, SpindleRpmBuilder=NS(Value=8000.),
                               FeedCutBuilder=NS(Unit='mm/min', Value=2000.))
        self.CutLevel = NS(GlobalDepthPerCut=NS(StepoverType=1, DistanceBuilder=NS(Value=.08)))
        self.PartGeometry, self.CheckGeometry, self.CutAreaGeometry = geometry(), geometry(), geometry()
        self.Validate, self.Commit, self.Destroy = Mock(return_value=True), Mock(), Mock()


class OtherBuilder(ZLevelMillingBuilder):
    pass


@pytest.mark.parametrize('table', [h for h, color in slope.COLORS.items() if color == 6],
                         ids=lambda h: h[:12])
@pytest.mark.parametrize('fault', [None, 'builder', 'after_commit', 'color', 'tool'])
def test_native_class_witness(rows, table, fault, monkeypatch):
    key, item = rows[table]
    f, native = item['fields'], item['native']
    a = dict(csv_sha256=table, line=key[1], row_sha256=key[2], title=f['name'], tool=f['tool_name'],
             process_type=f['process_type'], template=f['template'], subtype=f['subtype'],
             parameter_source=f, native_sha256=native['sha256'], nx_builder=native['builder'],
             nx_subtype=True, unique_tool=True)
    uid = slope.ch.uid(a)
    assert uid.startswith(slope.ch.PROFILES[table][0] + ':')
    other, = (digest for digest in rows if digest != table)
    foreign = slope.ch.uid(dict(a, csv_sha256=other))
    assert foreign != uid
    ev = dict(name='CV_01_03', feature='EXTERIOR', source=a, tool=foreign if fault == 'tool' else uid)
    setup, nx = Mock(), Mock()
    nx.Session.GetSession().IsBatch = True
    nx.CAM.FeedRateUnit.PerMinute = 'mm/min'
    nx.UF.UFSession.GetUFSession().Param.AskDoubleValue.side_effect = (
        lambda tag, field: {264: 0., 265: 0., 342: .08}[field])
    ctx = dict(setup=setup, tools={ev['tool']: NS(Tag=100)}, fixtures=[NS(Tag=8)], body=NS(Tag=11),
               exterior_specs=[dict(surface=7)], faces={7: NS(Tag=7, Color=109 if fault == 'color' else 6)},
               cfg=dict(surface_tolerance=.001), wp=Mock(), program=Mock(), method=Mock())
    oc = setup.CAMOperationCollection
    builder = OtherBuilder() if fault == 'builder' else ZLevelMillingBuilder()
    oc.CreateBuilder.return_value = builder
    if fault == 'after_commit':
        oc.CreateBuilder.side_effect = [builder, OtherBuilder()]
        with pytest.raises(ValueError, match='提交后构造器变化'):
            slope.make(ctx, nx, dict(feature_id='EXTERIOR'), a, ev)
        builder.Commit.assert_called_once()
        assert 'actual' not in ev
        return
    if fault:
        with pytest.raises(ValueError):
            slope.make(ctx, nx, dict(feature_id='EXTERIOR'), a, ev)
        builder.Commit.assert_not_called()
        if fault != 'builder':
            oc.Create.assert_not_called()
        return
    op = slope.make(ctx, nx, dict(feature_id='EXTERIOR'), a, ev)
    assert op is oc.Create.return_value
    assert ev['builder'] == type(builder).__name__ == 'ZLevelMillingBuilder'
    assert ev['actual'] == ev['prior'] and not ev['writes'] and ev['geom_tags'] == [7]
    builder.Commit.assert_called_once()
    assert oc.CreateBuilder.call_count == 2

    # Test just the identity gate of the evidence collector. There is no NX CLS here.
    monkeypatch.setattr(evidence, 'digest', lambda path: 'mock-cls')
    step = dict(ev, retained=True, length=1., clsf_sha256='mock-cls')
    count = {ev['name']: 1}
    evidence.binding(Path('.'), step, item, count)
    del step['builder']
    with pytest.raises(ValueError, match='构造器'):
        evidence.binding(Path('.'), step, item, count)
    with pytest.raises(ValueError, match='构造器'):
        evidence.binding(Path('.'), dict(step, builder='OtherBuilder'), item, count)
