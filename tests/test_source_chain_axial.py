"""A failed source selection must not start native capture or select a tool."""
from copy import deepcopy
import pytest
import xc_hole_sequence_native as seq
from test_lane03_reselect import (originals,plain,analysis,graph_for,moved,placement,csv_ref)
from test_lane03_reselect_paths import data


@pytest.mark.parametrize('fault',['eccentric','taper','wrong_wall','wrong_id','good'])
def test_request_guard(monkeypatch, originals, plain, csv_ref, fault):
    a=analysis(moved(originals[fault],placement('translated')) if fault in ('eccentric','taper') else plain)
    g=graph_for(a)
    f=deepcopy(next(item for item in g['features'] if item['kind']=='through_bore'))
    if fault=='wrong_wall':f['seed_face_tags']=g['features'][1]['seed_face_tags']
    if fault=='wrong_id':f['id']='H_002'
    monkeypatch.setattr(seq,'sources',lambda _:data(csv_ref))
    class ReadyForSelection(Exception):pass
    def stop(*args):
        if fault!='good':pytest.fail('gate allowed a tool lookup')
        raise ReadyForSelection()
    monkeypatch.setattr(seq,'select_rows',stop)
    if fault=='good':
        with pytest.raises(ReadyForSelection):seq.request(None,a,g,f,None)
    else:
        with pytest.raises(ValueError, match=('AXIAL_SEGMENT_CONFLICT' if fault in ('eccentric','taper') else 'Inconsistent hole')):
            seq.request(None,a,g,f,None)
