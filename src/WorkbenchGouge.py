"""Workbench adapter to the installed XC native diagnostic implementation."""
from contextlib import contextmanager
from contextvars import ContextVar


# Only a newly created private coupon enables this observer. No session Tag cache.
_fixture_capture=ContextVar('xc_private_fixture_capture',default=None)

def parse(*args,**kwargs):
    from xc_gouge_diagnostics import parse as capture
    return capture(*args,**kwargs)

def check(*args,**kwargs):
    from xc_gouge_diagnostics import check as capture
    return capture(*args,**kwargs)

# Only these XC-created native operation types have a tested automatic mode.
NATIVE_TYPES = frozenset(("FaceMilling", "PlanarMilling", "CavityMilling",
                         "ZLevelMilling", "SurfaceContour", "HoleDrilling"))


def stock_policy(op, nx, *, legacy_user_stock=True):
    """Select before running the checker. A failed or warned check is never retried."""
    import math
    import re
    name = type(op).__name__
    fallback = dict(mode="finished_part_zero_stock" if legacy_user_stock else "operation_stock",
                    reason="existing_policy", native_type=name, nonuniform_allowances_verified=False)
    if name not in NATIVE_TYPES:
        return fallback
    tool = op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
    title = "XC_TOOL_SOURCE_ID"
    if not tool or not any(a and a.Title == title for a in tool.GetUserAttributes()):
        return fallback
    original = tool.GetStringUserAttribute(title, -1)
    if name == "HoleDrilling" and original.startswith("catalog:"):
        # An explicit stock override is incompatible with NX feature drilling.
        # Qualify the actual tool and feature first, then read both allowances.
        import WorkbenchCatalogCutters as catalog
        cutter=catalog.spec(tool.GetStringUserAttribute("XC_CATALOG_CODE",-1))
        catalog.verify(tool,cutter)
        if (cutter["subtype"] not in ("STD_DRILL","COUNTER_BORE") or
                op.GetStringAttribute("XC_P4_ADAPTER") not in
                ("hole_making/DRILLING","hole_making/BORING_REAMING","hole_making/SPOT_DRILLING")):
            raise ValueError("目录刀具的钻孔类型未核实")
    elif not re.fullmatch(r"[0-9a-fA-F]{64}:[0-9]+:[0-9]+(?::override:[0-9a-fA-F]{64})?", original):
        return fallback
    # The public UF_PARAM_STOCK_FLOOR / STOCK_PART fields are in part units.
    # On the face-mill template the second one is NOT a side-cut allowance.
    if op.OwningPart.PartUnits != nx.BasePart.Units.Millimeters:
        return fallback
    params = nx.UF.UFSession.GetUFSession().Param
    floor = float(params.AskDoubleValue(op.Tag, 264))
    part = float(params.AskDoubleValue(op.Tag, 265))
    if not all(math.isfinite(v) for v in (floor,part)):
        raise ValueError("原生工序余量读取异常，请先检查工序")
    mode, reason = "operation_stock", "xc_native_stock"
    if floor < 0 or part < 0:
        mode, reason = "finished_part_zero_stock", "negative_stock"
    elif name != "FaceMilling" and abs(floor - part) > 1.e-7:
        # Native 2D checking rejects different side/floor stocks. Never
        # represent this as a completed verification of separate allowances.
        mode, reason = "finished_part_zero_stock", "unequal_stock"
    return dict(mode=mode, reason=reason, native_type=name, source_id=original,
                uf_stock_floor_mm=floor, uf_stock_part_mm=part,
                nonuniform_allowances_verified=False)


class _SurfaceCheck:
    """Keep the original surface operation's axis context alive for this check.

    Both construction and destruction are inside the diagnostic log markers.
    Never commit a builder or regenerate a path while inspecting it.
    """
    def __init__(self, setup, op):
        self.setup, self.op = setup, op
        self.context = {}

    def GougeCheck(self, objects, holder, parametric, user_stock, stock):
        if len(objects) != 1 or objects[0].Tag != self.op.Tag:
            raise ValueError("unexpected operation for surface check")
        b = self.setup.CAMOperationCollection.CreateBuilder(self.op)
        try:
            self.context["builder"] = type(b).__name__
            from xc_gouge_diagnostics import surface_context
            self.context["axis"] = surface_context(b)
            self.setup.GougeCheck(objects, holder, parametric, user_stock, stock)
        finally:
            b.Destroy()
            self.context["closed"] = True


def checked_operation(setup, op, nx, *, holder, legacy_user_stock=True):
    choice = stock_policy(op, nx, legacy_user_stock=legacy_user_stock)
    adapter = None
    if type(op).__name__ == "SurfaceContour" and not legacy_user_stock and nx.Session.GetSession().IsBatch:
        adapter = _SurfaceCheck(setup, op)
    observed = check(adapter or setup, op, nx, holder=holder,
                     user_stock=choice["mode"]=="finished_part_zero_stock", stock=0.)
    observed["stock_policy"] = choice
    if adapter is not None:
        observed["surface_context"] = adapter.context
    observer=_fixture_capture.get()
    if observer is not None:
        observer.observe(setup,op,nx,observed)
    return observed


def _path_metrics(op):
    import math
    if not op.AskPathExists() or str(op.GetStatus()).split('.')[-1] not in ('0','1','4','Complete','Repost','Approved'):
        return None
    lengths = (op.GetToolpathLength(), op.GetToolpathCuttingLength())
    return lengths if all(math.isfinite(v) and v > 0 for v in lengths) else None


def stage_evidence(name, tag, evidence):
    """Join the original stage and current_full records without a name-only tool fallback."""
    import hashlib
    stage, entry, replay = (evidence[k] for k in ('stages','entry','replay'))
    raw=evidence['clsf_bytes']
    digest=hashlib.sha256(raw).hexdigest()
    stock='retained' not in entry and stage.get('stock')==entry and name in stage['operations']
    if (stage.get('production_release') is not False or entry['name']!=name
            or (entry.get('retained') is not True and not stock) or entry.get('error')
            or not entry.get('tool') or entry['gouge']['name']!=name
            or not (type(tag) is int and type(entry['gouge']['tag']) is int and entry['gouge']['tag']==tag>0)
            or replay['source']!=name or replay['path_unchanged'] is not True
            or not digest==replay['source_sha256']==replay['original_clsf']==replay['after_sha256']
            or ('clsf_sha256' in entry and entry['clsf_sha256']!=digest)
            or ('guard_tag' in entry and replay['guard_tags']!=[entry['guard_tag']])):
        raise ValueError('STAGE_REPLAY_MISMATCH')
    entries=[]
    if 'rows' in stage:
        from WorkbenchCurrent import source_entries
        entries=source_entries(stage)
        retained=[r for r in entries if r['name']==name]
        if stage['operations'].count(name)!=1 or retained!=[entry]:
            raise ValueError('AMBIGUOUS_STAGE_OPERATION')
    # WorkbenchCurrent exports *_before.cls when the generation step has no
    # dedicated digest. Never fill that field by copying the replay's own hash.
    if ('clsf_sha256' not in entry and ('rows' not in stage or evidence.get('before_bytes')!=raw
            or evidence.get('after_bytes')!=raw)):
        raise ValueError('MISSING_INDEPENDENT_EXPORTS')
    if any(k in evidence and evidence[k]!=raw for k in ('before_bytes','after_bytes')):
        raise ValueError('INDEPENDENT_EXPORT_CHANGED')
    tools = [t for t in stage['tools'] if t['source_id']==entry['tool'] and t['name']==replay['parents'][2]]
    if len(tools)!=1:
        raise ValueError('AMBIGUOUS_STAGE_TOOL')
    from WorkbenchFixtureBinding import stage_parent
    tool,binding=stage_parent(stage,entry,replay,tools[0],entries)
    if 'parent_binding' in evidence and binding!=evidence['parent_binding']:
        raise ValueError('PARENT_BINDING_CHANGED')
    return dict(evidence,tool=tool,parent_binding=binding,fixture=stage.get('fixture'),segment=entry.get('segment'))


def live_stage_match(part, tool, saved, *, reopened_plan=None):
    """Read only the actual parent, including each native section and the local mount."""
    from xc_assembly_binding import matches_stage_builder,profile_readback
    if ((reopened_plan is None and saved.get('tag')!=int(tool.Tag)) or tool.Name!=saved['name']
            or int(tool.OwningPart.Tag)!=int(part.Tag) or not saved['source_id']
            or tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)!=saved['source_id']):
        return False
    if hasattr(tool,'GetUserAttributes'):
        stamps=[a.StringValue for a in tool.GetUserAttributes() if a and a.Title=='XC_ASSEMBLY_PLAN_SHA256']
        if stamps and stamps!=[saved['assembly']['plan_sha256']]:
            return False
    groups=part.CAMSetup.CAMGroupCollection
    factory=groups.CreateDrillStdToolBuilder if 'TlPointAngBuilder' in saved['parameters'] else groups.CreateMillToolBuilder
    builder=factory(tool)
    try:
        if reopened_plan is not None:
            read=profile_readback(builder,reopened_plan)
            old=saved['assembly']
            if (not old.get('source_records') or read.get('builder_readback_matches') is not True
                    or read.get('shank_extent_complete') is not True or any(read[k]!=old[k] for k in
                    ('plan_sha256','source_records','holder','shank','straight_shank_diameter_mm'))):
                return False
        return matches_stage_builder(builder,saved)
    finally:
        builder.Destroy()


def _live_envelope(op, nx, evidence, profile):
    """Check live guard identity while it is available. Never infer jaws from a plate gap."""
    import WorkbenchInterference as interference
    if evidence is None:
        return interference.pending('MISSING_FIXTURE_EVIDENCE')
    if 'reopen' in evidence:
        from WorkbenchFixtureBinding import reopened
        return reopened(op,nx,evidence)
    if 'stages' in evidence or 'entry' in evidence:
        try:
            evidence = stage_evidence(op.Name,int(op.Tag),evidence)
        except ValueError as exc:
            return interference.unchecked(evidence,str(exc))
    part = op.OwningPart
    if part.PartUnits != nx.BasePart.Units.Millimeters:
        return interference.unchecked(evidence,'UNSUPPORTED_UNITS')
    view = nx.CAM.CAMSetup.View
    tool = op.GetParent(view.MachineTool)
    geometry = op.GetParent(view.Geometry)
    if 'stages' in evidence:
        if not live_stage_match(part,tool,evidence['tool']):
            return interference.unchecked(evidence,'STAGE_ASSEMBLY_NOT_BOUND')
        evidence=dict(evidence,live_stage_readback=True)
    if profile is not None:
        saved = evidence['tool']['assembly']
        if any(k not in saved or saved[k] != profile[k] for k in
               ('plan_sha256','holder','shank','straight_shank_diameter_mm')):
            return interference.unchecked(evidence,'ASSEMBLY_READBACK_CHANGED')
    replay = evidence['replay']
    bodies = {int(b.Tag):b for b in part.Bodies if b.IsSolidBody}
    if not set(replay['part_tags'] + replay['guard_tags']) <= bodies.keys():
        return interference.unchecked(evidence,'MISSING_LIVE_GUARD_OR_PART')
    if any(getattr(bodies[t],'Name',None)=='XC_LANE05_ARC_CONTROL' for t in replay['guard_tags']):
        evidence = dict(evidence,fixture=dict(model='virtual_arc_control'))
    elif any(getattr(bodies[t],'Name',None) in ('XC_VIRTUAL_TEST_PLATE','XC_TEMP_DIRECTION_CHECK')
           for t in replay['guard_tags']):
        evidence = dict(evidence, fixture=dict(model='virtual_test_plate'))
    if 'station' in evidence or 'stages' in evidence:
        group = op.GetParent(view.ProgramOrder)
        if list(replay['parent_readback'][0][:2]) != [group.Name,int(group.Tag)]:
            return interference.unchecked(evidence,'PROGRAM_GROUP_CHANGED')
        binding=evidence.get('parent_binding') or {}
        if 'support' in binding:
            import WorkbenchStations as stations
            if (stations.attribute(group,stations.ID)!=replay['parents'][0]
                    or stations.stored(group)!=tuple(binding['support'])
                    or ('station' in evidence and evidence['station'].get('ordinal')!=binding['ordinal'])):
                return interference.unchecked(evidence,'RECLAMP_OR_STATION_CHANGED')
    box = nx.UF.UFSession.GetUFSession().ModlGeneral.AskBoundingBox
    bounds = {tag:list(box(tag)) for tag in replay['guard_tags']}
    if 'guard_bounds' in evidence and evidence['guard_bounds'] != bounds:
        return interference.unchecked(evidence,'GUARD_BOUNDS_CHANGED')
    if 'stages' in evidence:
        from WorkbenchFixtureBinding import plate_reference
        reference=plate_reference(bodies,replay['guard_tags'])
        if 'plate_reference' in evidence and reference!=evidence['plate_reference']:
            return interference.unchecked(evidence,'REFERENCE_PLATE_CHANGED')
        evidence=dict(evidence,plate_reference=reference)
    finding = interference.assess(op.Name, dict(evidence,guard_bounds=bounds),
        tool_name=tool.Name, tool_tag=int(tool.Tag), geometry_tag=int(geometry.Tag))
    return finding


def review_replay(op, nx, stages, entry, replay, clsf_bytes, *, required_clearance_mm=None,
                  clearance_reference=None,before_bytes=None,after_bytes=None):
    """Hook for WorkbenchCurrent.replay_current immediately after replay_valid.

    Accept only this invocation's metric export. No generation, re-export or
    second GougeCheck. Missing live guards and stale snapshots remain pending.
    """
    import WorkbenchInterference as interference
    evidence = dict(units='mm',stages=stages,entry=entry,replay=replay,clsf_bytes=clsf_bytes,
                    required_clearance_mm=required_clearance_mm,clearance_reference=clearance_reference)
    if before_bytes is not None:evidence['before_bytes']=before_bytes
    if after_bytes is not None:evidence['after_bytes']=after_bytes
    try:
        return _live_envelope(op,nx,evidence,None)
    except Exception as exc:
        return dict(interference.unchecked(evidence,'READBACK_FAILED'),error=str(exc))


def fixture_replay(folder, proof=None, *, nx=None, ops=None, required_clearance_mm=None,
                   clearance_reference=None):
    """Return a self-contained diagnostic extension. Never write files or run a second GougeCheck.

    In replay_current, before writing checks.json, assign:
        proof['fixture_replay'] = fixture_replay(folder, proof, nx=nx, ops=ops)
    With folder alone, authenticate a saved Current receipt for archive diagnostics only.
    """
    from WorkbenchFixtureBinding import replay_report
    return replay_report(folder,proof,nx,ops,dict(required_clearance_mm=required_clearance_mm,
                                                clearance_reference=clearance_reference),
                         capture=_fixture_capture.get() if proof is not None else None)


# Reviewed xc.fixture_replay.v1 contract. A replacement, including {} or a
# document with external references, must not weaken the offline validator.
_FIXTURE_SCHEMA_SHA256='72162afc2b72db7b3b36f3d37d8348a80172286991fd3dd26f94c84b031da9d8'


def _fixture_replay_schema():
    """Read only <this package>/schemas, for src or the private installed layout."""
    import hashlib
    import json
    from pathlib import Path

    module=Path(__file__)
    if not module.is_absolute() or module.resolve(strict=True)!=module or module.is_symlink():
        raise ValueError('INVALID_FIXTURE_MODULE_LOCATION')
    here=module.parent
    if here.name=='src':
        root=here.parent
    elif here.name=='v0523' and here.parent.name=='dist':
        root=here.parent.parent
    else:
        raise ValueError('UNKNOWN_FIXTURE_PACKAGE_LAYOUT')
    path=root/'schemas'/'xc_fixture_replay.schema.json'
    if path.resolve(strict=True)!=path or path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError('INVALID_FIXTURE_SCHEMA_LOCATION')
    with path.open('rb') as stream:
        raw=stream.read(128*1024)
    if hashlib.sha256(raw).hexdigest()!=_FIXTURE_SCHEMA_SHA256:
        raise ValueError('FIXTURE_SCHEMA_CHANGED')
    return json.loads(raw)


def validate_fixture_replay(report, *, proof=None, stages_sha256=None, folder=None):
    """Offline Draft 2020-12 and semantic checks. NX generation has no jsonschema dependency."""
    from jsonschema import Draft202012Validator
    from WorkbenchFixtureBinding import check_extension,verify_files
    Draft202012Validator(_fixture_replay_schema()).validate(report)
    if folder is not None:
        return verify_files(report,folder,proof)
    return check_extension(report,proof,stages_sha256)


def review_operation(setup, op, nx, *, fixture_checks=None, profile=None):
    """Additional review for the workbench. Do not alter raw P4 or material receipts."""
    import WorkbenchInterference as interference

    before = _path_metrics(op)
    if before is None:
        return dict(name=op.Name,tag=int(op.Tag),status='SKIPPED_INVALID_PATH',completed=False,
                    native_status='NOT_RUN',error='无有效刀路，未运行过切检查')
    row = checked_operation(setup, op, nx, holder=True)
    if row.get('name') != op.Name or row.get('tag') != int(op.Tag):
        raise ValueError('原生检查回执与当前工序不一致')
    row['path_unchanged'] = False
    evidence = None
    try:
        # A length witness detects changes, but cannot certify bytewise equivalence.
        row['path_unchanged'] = before == _path_metrics(op)
        evidence = fixture_checks.get(int(op.Tag)) if fixture_checks else None
        finding = _live_envelope(op, nx, evidence, profile)
        if finding['status'] == 'CLEAR':
            from WorkbenchVerification import verdict
            if verdict([row],require_holder=True) != 'CHECKED_NO_GOUGES':
                finding['status'] = 'REVIEW_REQUIRED'
                finding['reasons'].append('CURRENT_CHECK_NOT_CLEAR')
        row['fixture_envelope'] = finding
    except Exception as exc:
        # Keep the native result even if a transient guard has disappeared.
        row['fixture_envelope'] = interference.unchecked(evidence,'READBACK_FAILED')
        row['fixture_envelope']['error'] = str(exc)
    return row


# The 2D checker can reuse facets from the stock pass. Select the policy
# before that pass and keep it through the original operation checks only.
_NOTCH_WIDTH_MM = 6.0

def notch_plan(rows):
    return bool(rows) and all(
        row.get('rule') == 'XC-corner_through_notch'
        and row.get('kind') in ('corner_through_notch','through_notch')
        and row.get('axis') == [0.,0.,1.]
        and [st.get('subtype') for st in row.get('stages',())] == ['PLANAR_MILL','PLANAR_PROFILE']
        and all(st.get('template') == 'ms_cam_frame' for st in row['stages'])
        for row in rows)


@contextmanager
def notch_mesh(nx,part,rows,*,extra=False):
    """Limit facet width in the isolated P4 run. Do not change chordal tolerances."""
    if (extra or not notch_plan(rows) or not nx.Session.GetSession().IsBatch
            or part.PartUnits!=nx.BasePart.Units.Millimeters):
        yield None
        return
    import math
    fac=nx.UF.UFSession.GetUFSession().Facet
    old=fac.AskDefaultParameters()
    def snapshot(p):
        return {k:str(getattr(p,k)) for k in dir(p) if not k.startswith('_') and not callable(getattr(p,k))}
    prior=snapshot(old)
    width=float(old.MaxFacetSize) if old.SpecifyMaxFacetSize else None
    if width is not None and (not math.isfinite(width) or width<=0):
        raise ValueError('NX 当前三角片宽度无效')
    target=_NOTCH_WIDTH_MM if width is None else min(width,_NOTCH_WIDTH_MM)
    active=fac.AskDefaultParameters()
    if active is old or snapshot(active)!=prior:
        raise ValueError('NX 三角片参数快照不一致')
    active.SpecifyMaxFacetSize=True
    active.MaxFacetSize=target
    try:
        fac.SetDefaultParameters(active)
        live=fac.AskDefaultParameters()
        actual=snapshot(live)
        if (not live.SpecifyMaxFacetSize or live.MaxFacetSize!=target or
                any(actual.get(k)!=v for k,v in prior.items()if k not in ('SpecifyMaxFacetSize','MaxFacetSize'))):
            raise ValueError('NX 三角片宽度回读或其他网格参数不一致')
        evidence=dict(prior_mm=width,limit_mm=target,restored=False)
        yield evidence
    finally:
        fac.SetDefaultParameters(old)
        if snapshot(fac.AskDefaultParameters())!=prior:
            raise RuntimeError('NX 三角片参数恢复失败')
    evidence['restored']=True
