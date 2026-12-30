"""Postpath review publication must preserve the complete gun-drill record."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from WorkbenchGunReviewTests import _chain
import WorkbenchProcess as process
import WorkbenchPreflightComparison as comparison


def test_toolpath_reviews_in_both_receipts(tmp_path, monkeypatch):
    audit, state, path = _chain(tmp_path)
    rows = audit['operations']
    for row in rows:
        row['assessment']['errors'] = []
    audit['summary'] = dict(count=len(rows), review=1)
    pre = dict(items=deepcopy(rows), allowed=True, simulation_only=True, production_release=False,
               errors=[], summary=dict(count=len(rows)))
    raw = json.dumps(pre).encode('utf8')
    (tmp_path / 'preflight.json').write_bytes(raw)
    state.update(preflight=pre['summary'], preflight_sha256=hashlib.sha256(raw).hexdigest(), profile=True)
    import WorkbenchRadialEntry as radial
    def annotate(*args):
        args[2]['operations'][0]['assessment']['review'].append('test radial review')
    monkeypatch.setattr(radial, 'trace', annotate)
    monkeypatch.setattr(process, 'render', lambda _: '')
    info = {}
    process._publish_readback(tmp_path, state, {}, {}, path, audit, info)
    issued = json.loads((tmp_path / 'parameters.json').read_bytes())
    saved = (tmp_path / 'preflight_comparison.json').read_bytes()
    assert hashlib.sha256(saved).hexdigest() == info['comparison_sha256']
    check = json.loads(saved)
    assert comparison.compare(pre, issued) == check
    assert issued['summary']['review'] == check['summary']['actual_review'] == 2
    assert check['items'][0]['new_review'] == ['test radial review']
    warnings = check['items'][1]['new_review']
    assert len(warnings) == 6 and all(w.startswith('枪钻联核 · ') for w in warnings)
    assert not issued['production_release'] and not check['production_release']
    warnings.pop()
    assert comparison.compare(pre, issued) != check
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    import verify_trial_parameters as verify
    verify._gun_reviews(issued, state, path.read_bytes())
    issued['operations'][1]['assessment']['review'].pop()
    assert comparison.compare(pre, issued) == check
    before = deepcopy(issued)
    with pytest.raises(verify.Issue, match='枪钻联核'):
        verify._gun_reviews(issued, state, path.read_bytes())
    assert issued == before


@pytest.mark.parametrize('recipe,actual', [('COUNTERBORING', 'DRILLING'),
                                          ('BORING', 'BORING_REAMING'),
                                          ('COUNTERSINKING', 'SPOT_DRILLING')])
def test_indexed_source_cycle_requires_exact_adapter(recipe, actual, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    import verify_trial_parameters as verify
    planned = dict(subtype=recipe)
    row = dict(subtype=actual, builder='HoleDrillingBuilder')
    event = dict(stage=planned.copy(), native_builder=row['builder'], adapter='hole_making/' + actual)
    verify._indexed_step('step', row, planned, event, True)
    for bad_event in (dict(event, stage=dict(subtype=actual)), dict(event, native_builder='Other'),
                      dict(event, adapter='hole_making/' + recipe)):
        with pytest.raises(verify.Issue):
            verify._indexed_step('step', row, planned, bad_event, True)
    for bad_row in (dict(row, subtype=recipe), dict(row, builder='Other')):
        with pytest.raises(verify.Issue):
            verify._indexed_step('step', bad_row, planned, event, True)
    with pytest.raises(verify.Issue):
        verify._indexed_step('step', row, planned, event, False)
