"""Offline main-library selection only. No NX toolpath is exercised here."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

import WorkbenchCsvPocket as pocket
import WorkbenchXctool as xc
import xc_part_process_config as cfg


POLICY = Path(pocket.__file__).with_name('WorkbenchFramePolicy.json')
CASES = [('铝件编程配置9-1', 'FBSJ自动钻孔刀库', pocket.MAIN_TABLE),
         ('模圣零件编程示范配置', '模圣零件自动编程示范刀库', pocket.slot.TABLE)]


def selected(frame, library):
    res = {k: deepcopy(xc.item(cfg, k, 'installed::' + name))
           for k, name in [('frame', frame), ('tool_library', library)]}
    return dict(workbench_binding=dict(resources=res),
                process_lookup=dict(tool_library=deepcopy(res['tool_library'])))


def test_extract_is_path_free_and_keeps_limits():
    raw = POLICY.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == '62845c8a264544c49c8ae565d73f93c2d111a0c731e765c9cc4fa37034424f12'
    data = json.loads(raw)
    assert b'/' not in raw and b'\\' not in raw
    assert data['source_sha256'] == cfg.FRAME_LIBRARY_POLICY['evidence']['sha256']
    assert data['source_sha256'] == '0081a1d5fea1f21aaaf6757efffa1551a0928f27433ec8829b544892570bcf7f'
    assert sorted(data['frame_sha256']) == sorted(case[2] for case in CASES)
    assert [c['case'] for c in data['cases']] == [17, 18]
    assert all(set(c) == {'case', 'compare_sha256'} for c in data['cases'])
    assert data['empty_main_fallback_verified'] is False
    assert data['all_versions_native_verified'] is False
    assert data['whole_feature_complete'] is False


@pytest.mark.parametrize('frame,library,sha', CASES)
def test_relocated_selection_requires_only_shipped_resources(monkeypatch, tmp_path, frame, library, sha):
    plan = selected(frame, library)
    resources = plan['workbench_binding']['resources']
    assert resources['frame']['sha256'] == sha
    for ref in resources.values():
        src = Path(ref['path'])
        dest = tmp_path / src.name
        dest.write_bytes(src.read_bytes())
        ref['path'] = str(dest)
    plan['process_lookup']['tool_library'] = deepcopy(resources['tool_library'])
    monkeypatch.setattr(cfg, '__file__', str(tmp_path / 'xc_part_process_config.py'))
    monkeypatch.setattr(pocket, '__file__', str(tmp_path / 'WorkbenchCsvPocket.py'))
    extract = tmp_path / POLICY.name
    raw = POLICY.read_bytes()
    with pytest.raises(ValueError, match='规则证据'):
        pocket.confirm_main(plan)
    extract.write_bytes(raw)
    assert pocket.confirm_main(plan)
    # Valid JSON with the same claimed source hash must not replace the pinned bytes.
    extract.write_bytes(raw + b' ')
    with pytest.raises(ValueError, match='规则证据'):
        pocket.confirm_main(plan)
    extract.write_bytes(raw)
    for ref in resources.values():
        dest = Path(ref['path'])
        original = dest.read_bytes()
        dest.write_bytes(original + b' ')
        with pytest.raises(ValueError, match='绑定主刀库'):
            pocket.confirm_main(plan)
        dest.write_bytes(original)


@pytest.mark.parametrize('change', [
    dict(policy='fallback'), dict(evidence=dict(sha256='0' * 64)), dict(evidence=None),
    dict(verification='unverified'), dict(scope=[]), dict(native_observed_scope='all'),
    dict(native_verified=True), dict(empty_main_fallback_verified=True),
    dict(multi_piece_override_lifecycle_verified=True)])
def test_changed_origin_or_scope_cannot_authorize_a_library(change):
    for _, _, sha in CASES:
        assert not pocket.library_policy(dict(cfg.FRAME_LIBRARY_POLICY, **change), sha)


def test_policy_does_not_authorize_other_tables_or_mixed_bindings():
    assert not pocket.library_policy(cfg.FRAME_LIBRARY_POLICY, 'f' * 64)
    for k, (frame, library, _) in enumerate(CASES):
        wrong = CASES[1 - k][1]
        with pytest.raises(ValueError, match='绑定主刀库'):
            pocket.confirm_main(selected(frame, wrong))
        plan = selected(frame, library)
        plan['process_lookup']['tool_library'] = xc.item(cfg, 'tool_library', 'installed::' + wrong)
        with pytest.raises(ValueError, match='绑定主刀库'):
            pocket.confirm_main(plan)
