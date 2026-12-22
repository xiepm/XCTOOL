"""Workbench adapter to the installed XC native diagnostic implementation."""
from contextlib import contextmanager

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
            if self.context["builder"] != "SurfaceContourBuilder":
                raise ValueError("unexpected NX surface builder")
            axis = b.ToolAxisFixed or b.ToolAxisVariable
            if axis is None:
                raise ValueError("missing NX surface tool axis")
            self.context["axis"] = str(axis.ToolAxisType)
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
    return observed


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
