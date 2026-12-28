"""The first failed feature must remain visible even when calculation never started."""
from copy import deepcopy
import pytest
from WorkbenchOriginal import _check_frame_failures


def test_failed_feature_not_obscured_by_missing_prepath():
    failures={'H_001': '  File "local/path/tag.py", line 35\nValueError: 孔铣名义值试算 · 原生标识异常或重复\n',
              'H_002': 'secondary'}
    state={'csv_frame':{'planned':3,'failures':failures},'operations':[]}
    original=deepcopy(state)
    with pytest.raises(ValueError) as exc:
        _check_frame_failures(state)
    text=str(exc.value)
    assert 'H_001' in text and '原生标识异常或重复' in text and '2 项' in text
    assert 'secondary' not in text and 'local/path' not in text and state==original


@pytest.mark.parametrize('bad',[{'H_003':''},{'':None},['bad'],{'H_003':'x'*1000}])
def test_malformed_error_does_not_allow_partial_result(bad):
    with pytest.raises(ValueError) as exc:
        _check_frame_failures({'csv_frame':{'failures':bad},'prepath_sha256':'untrusted'})
    assert len(str(exc.value)) < 300


@pytest.mark.parametrize('state',[{}, {'csv_frame':{'failures':{}}}])
def test_without_failure_continue_to_existing_checks(state):
    assert _check_frame_failures(state) is None


@pytest.mark.parametrize('fixed,source',[(False,'AskRequiredParams'),(True,'AskInheritedParams')])
def test_long_parameter_error_remains_machine_readable_after_rollback(fixed,source):
    from WorkbenchBoreFeedProof import _ids, ParameterIssue
    from WorkbenchCsvFrame import _failure_trace
    from verify_bore_diagnostics import _failure
    indexes=list(range(325))+list(range(29))
    try:
        _ids((len(indexes),indexes),fixed=fixed,operation='CV_01_01')
    except ParameterIssue as issue:
        trace=_failure_trace(issue)
    else:
        pytest.fail('duplicate indices were accepted')
    assert len(trace.splitlines()[-1])>780
    steps=[dict(feature='H_001',name='CV_01_01',rolled_back=True,retained=False)]
    evidence=_failure('H_001',trace,steps)
    assert evidence['operation_bound'] and evidence['classification']=='duplicate_enumeration'
    assert evidence['diagnostic']['count']==354 and evidence['diagnostic']['unique_ints']==325
    assert evidence['diagnostic']['source']==source
    assert _failure('H_001',trace[-780:],steps)['operation_bound'] is False
    with pytest.raises(ValueError) as error:
        _check_frame_failures({'csv_frame':{'failures':{'H_001':trace}}})
    text=str(error.value)
    assert all(piece in text for piece in ('H_001','CV_01_01',source,'参数索引重复','stages.json'))
    assert len(text)<220 and 'duplicates' not in text


def test_unrelated_trace_keeps_previous_limit():
    from WorkbenchCsvFrame import _failure_trace
    try:
        raise RuntimeError('x'*1024)
    except RuntimeError as exc:
        assert len(_failure_trace(exc))==780
