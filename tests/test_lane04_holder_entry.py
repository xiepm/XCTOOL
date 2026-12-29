"""XCTOOL holder dialog and task reload. No session, PRT, native builder or toolpath."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS

import pytest
import WorkbenchHolders as holders
import WorkbenchXctool as xc
import xc_part_process_config as cfg


def test_public_legacy_source_needs_a_new_choice_and_assembly():
    state = dict(events=[])
    ref = xc.confirm(cfg, state, 'tool_library', 'installed::XCWB_V9_Complex')
    old = {k: ref[k] for k in ('path', 'sha256')}
    state['xc_selection']['tool_library'] = old
    with pytest.raises(ValueError, match='重新确认'):
        holders.table(cfg, state)
    xc.confirm(cfg, state, 'tool_library', ref['selection_key'])
    original, library = holders.table(cfg, state, recorded=old)
    assert original == ref
    with pytest.raises(holders.SourceConflict):
        holders.table(cfg, state, recorded=dict(old, sha256='0'*64))
    uid = library.read('D10-精')['selected_id']
    row = library.read_source(uid)
    part = NS(Tag=3, FullPath='fixture')
    choice = next(x for x in holders.start(cfg, state, part, uid)
                  if not x['selection'].get('extension_id'))
    selection = json.dumps(choice['selection'])

    def fill():
        fields = holders.fields(cfg, state, part, selection)
        return [value for _, value in fields]

    # The virtual dimensions are only for checking the form and persisted plan.
    values = fill()
    values[1:5] = [str(row['dimensions_mm']['FL']), '0', '', '离线虚拟装配']
    previous = holders.prepare(cfg, state, part, values)
    previous['tool']['source'] = old
    state['xc_tool_assemblies'] = {uid: previous}
    with pytest.raises(ValueError, match='重新确认'):
        holders.validate_binding(previous, ident=uid)
    edit = fill()
    assert edit[1:5] == ['', '', '', '']
    fresh = holders.prepare(cfg, state, part, values)
    assert state['xc_tool_assemblies'][uid] == previous
    assert fresh['tool'] == holders.holder_tool(ref, row)
    # An imported card may carry the complete xc.confirm receipt, including
    # confirmed_at. Exact raw record, origin and plan remain mandatory.
    persisted = json.loads(json.dumps(fresh))
    persisted['tool']['source'] = deepcopy(state['xc_selection']['tool_library'])
    attrs = [NS(Title='XC_TOOL_SOURCE_ID', StringValue=uid),
             NS(Title=holders.ATTRIBUTE, StringValue=fresh['plan']['plan_sha256'])]
    tool = NS(Name='test', GetUserAttributes=lambda: attrs)
    assert holders._active_approval(tool, {uid: persisted}) == (persisted, fresh['plan'])
    persisted['tool']['source']['origin'] = 'reference'
    with pytest.raises(holders.SourceConflict):
        holders._active_approval(tool, {uid: persisted})
