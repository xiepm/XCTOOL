"""History is read-only. A valid archived digest must never unlock a stale bridge."""
import pytest
import prepare_bore_probe as gate


@pytest.mark.parametrize('mode', ['inspect', 'stage', 'review'])
def test_archive_is_readable_but_not_runnable(tmp_path, monkeypatch, mode):
    sequence = []
    binding = {'face_trace': {'region_confirmed': None}}
    def check(*args, inspect_archive=False):
        sequence.append(inspect_archive)
        if not inspect_archive:
            raise ValueError('changed bridge')
        return binding, {}, {}, {}
    monkeypatch.setattr(gate, '_inspect', check)
    monkeypatch.setattr(gate, '_private', lambda *a: pytest.fail('stale hooks reached I/O'))
    result = gate.verify(mode, tmp_path/'runs'/'case', ordinary_input=tmp_path, kit='B12',
                         approval=tmp_path/'approval.json', expected_approval_sha256='1'*64,
                         expected_snapshot_sha256='2'*64, expected_manifest_sha256='3'*64,
                         expected_inputs_sha256='4'*64, expected_generated_sha256='5'*64,
                         expected_history_sha256='6'*64, probe=tmp_path if mode=='review' else None,
                         expected_binding_sha256=None if mode=='inspect' else gate.trial.bore.digest(binding))
    assert sequence == ([True] if mode=='inspect' else [True, False])
    if mode=='inspect':
        assert result['state']=='ordinary_bound_only'
    else:
        assert result['phase']=='live_binding' and 'changed bridge' in result['reason']
    assert not result['nx_started'] and 'nx_serial_argv' not in result
    assert not result['ready_for_sync'] and not result['production_release']


def test_archive_requires_bound_after_result():
    for command in ('before','after'):
        result = gate.baseline.verify(command, None, kit='B12', source=None, suite=None,
                                      expected_snapshot_sha256=None, expected_reference_sha256=None,
                                      inspect_archive=True)
        assert '历史只读' in result['reason'] and not result['ordinary_inputs_ready']
