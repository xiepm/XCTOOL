"""No NX edits. Check approval identity after moving an assembly with its job."""
from types import SimpleNamespace
import pytest
import WorkbenchHolders as holders


def tool_with(*pairs):
    attrs = [SimpleNamespace(Title=k, StringValue=v) for k, v in pairs]
    return SimpleNamespace(GetUserAttributes=lambda: attrs, Name='MILL_D10')


def test_orphan_stamp_needs_review(monkeypatch):
    tool = tool_with((holders.ATTRIBUTE, 'abc'))
    monkeypatch.setattr(holders, 'native_tools', lambda *args: [tool])
    assert holders.requires_review({}, None, [], None)
    with pytest.raises(ValueError):
        holders._active_approval(tool, {})


def test_duplicate_uid_rejected():
    tool = tool_with(('XC_TOOL_SOURCE_ID', 'a'), ('XC_TOOL_SOURCE_ID', 'a'))
    with pytest.raises(ValueError, match='不唯一'):
        holders._active_approval(tool, {'a': {}})


def test_unmarked_unbound_does_not_imply_approval(monkeypatch):
    tool = tool_with(('XC_TOOL_SOURCE_ID', 'a'))
    monkeypatch.setattr(holders, 'native_tools', lambda *args: [tool])
    assert not holders.requires_review({}, None, [], None)
    assert holders._active_approval(tool, {}) is None
    assert holders.requires_review({'xc_tool_assemblies': {'a': {}}}, None, [], None)


def test_mismatch_native_mark_rejected_before_readback():
    tool = tool_with(('XC_TOOL_SOURCE_ID', 'a'), (holders.ATTRIBUTE, 'native'))
    with pytest.raises(ValueError, match='不符'):
        holders._active_approval(tool, {'a': {'plan': {'plan_sha256': 'stored'}}})
