"""Repeated NX mesh comparisons must preserve the identity and sign of each sampled point."""
import sys
from pathlib import Path
from copy import deepcopy
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import WorkbenchP4Audit as audit

def samples():
    probes={'7':[[1,2,3,0,0,1],[2,2,3,0,0,1]],'9':[[5,2,3,0,0,1]]}
    base=dict(offset_mm=.2,face_count=2,sample_count=3,stock=1,missing=1,
              faces={'7':dict(count=2,missing=[0],stock=[1]),'9':dict(count=1,missing=[],stock=[])})
    return probes,base,deepcopy(base)

def test_detect_relocated_probes_and_retain_source():
    probes,initial,other=samples()
    assert audit.probe_delta(initial,other,probes)==dict(stock=(0,0),missing=(0,0))
    other['faces']['7']['missing']=[]
    other['faces']['9']['missing']=[0]
    other['faces']['7']['stock']=[0]
    snapshot=deepcopy(other)
    assert audit.probe_delta(initial,other,probes)==dict(stock=(1,1),missing=(1,1))
    assert other==snapshot and initial==samples()[1]

def test_reduction_and_growth_have_independent_signs():
    probes,initial,other=samples()
    other['faces']['9']['stock']=[0]
    other['stock']+=1
    other['faces']['7']['missing']=[]
    other['missing']=0
    assert audit.probe_delta(initial,other,probes)==dict(stock=(1,0),missing=(0,1))

@pytest.mark.parametrize('field,invalid',[
    ('offset_mm',.2001),('offset_mm',float('nan')),('face_count',3),
    ('sample_count',2),('faces',{}),('missing',0),('stock',0)])
def test_reject_malformed_totals(field,invalid):
    probes,initial,other=samples()
    other[field]=invalid
    with pytest.raises(ValueError):audit.probe_delta(initial,other,probes)

@pytest.mark.parametrize('invalid',[[1,1],[-1],[2],[False],[0.0],['1']])
def test_reject_ambiguous_indices(invalid):
    probes,initial,other=samples()
    other['faces']['7']['missing']=invalid
    other['missing']=len(invalid)
    with pytest.raises(ValueError):audit.probe_delta(initial,other,probes)

def test_refuse_to_ignore_an_unsampled_face():
    probes,initial,other=samples()
    probes['9']=[]
    for value in (initial,other):
        value['sample_count']-=1
        value['faces']['9']['count']=0
    with pytest.raises(ValueError):audit.probe_delta(initial,other,probes)
