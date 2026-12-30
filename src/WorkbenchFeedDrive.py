"""Verify nominal values without changing RPM or any NX feed driver.
This does not certify effective engagement or a peripheral cutting feed.
"""
from math import isfinite, isclose

_FEEDS = ('FeedCut', 'FeedApproach', 'FeedEngage', 'FeedDeparture',
          'FeedStepover', 'FeedFirstCut', 'FeedLastCut', 'FeedRetract', 'FeedTraversal',
          'FeedRapid', 'FeedCrossover', 'FeedReturn', 'FeedSideCut')


def _positive(x):
    if type(x) not in (int, float) or not isfinite(x) or x <= 0:
        raise ValueError('工序进给校验缺有效转速、切削进给、每齿值或刃数')
    return x


def _capture(fb, nx, tool):
    if fb.SpindleRpmToggle != 1 or fb.FeedCutBuilder.Unit != nx.CAM.FeedRateUnit.PerMinute:
        raise ValueError('工序必须明确启用转速和每分钟进给')
    count = nx.UF.UFSession.GetUFSession().Param.AskIntValue(tool.Tag, 1017)
    if type(count) is not int or count <= 0:
        raise ValueError('工序刀具刃数无效')
    data = tuple((p.Value, str(p.Unit), p.InheritanceStatus)
                 for p in (getattr(fb, name+'Builder') for name in _FEEDS))
    if any(type(v) not in (int, float) or not isfinite(v) or v < 0 or type(inherited) is not bool
           for v, unit, inherited in data) or type(fb.SpindleRpmBuilder.InheritanceStatus) is not bool:
        raise ValueError('工序进给值无效')
    return _positive(fb.SpindleRpmBuilder.Value), count, data, fb.SpindleRpmBuilder.InheritanceStatus


def _check(fb, nx, tool, before, op=None):
    if _capture(fb, nx, tool) != before:
        raise ValueError('工序每齿进给更新改变了转速、刃数、进给或单位')
    rpm, count, data, _ = before
    expected = _positive(_positive(data[0][0]) / rpm / count)
    values = [fb.FeedPerToothBuilder.Value]
    if op is not None:
        values.append(nx.UF.UFSession.GetUFSession().Param.AskDoubleValue(op.Tag, 4004))
    if any(not isclose(_positive(x), expected, rel_tol=1.e-7, abs_tol=1.e-10) for x in values):
        raise ValueError('工序每齿进给与切削进给、转速和刀具刃数不一致')


def _uncompensated(nx, op):
    mode = nx.UF.UFSession.GetUFSession().Param.AskIntValue(op.Tag, 201)
    if type(mode) is not int or mode != 0:
        raise ValueError('工序圆弧进给补偿生效或未知，无法按每分钟进给核对')


def sync(fb, nx, tool, op):
    """Run on a new operation only. Preserve every template feed and its unit."""
    _uncompensated(nx, op)
    before = _capture(fb, nx, tool)
    _positive(before[2][0][0])
    fb.RecalculateData(nx.CAM.FeedsBuilder.RecalculateBasedOn.CutFeedRate)
    _check(fb, nx, tool, before)
    return before


def verify(fb, nx, tool, before, op):
    """Read both the reopened builder and the persisted native UF parameter."""
    _uncompensated(nx, op)
    _check(fb, nx, tool, before, op)


def _near(x, target):
    return isclose(_positive(x),target,rel_tol=1.e-7,abs_tol=1.e-10)


def _rpm_capture(fb,nx,tool,op,drill):
    """Validate an RPM-driven metric process. A drilling cycle has no UF201."""
    mode=fb.SpindleModeBuilder.Value
    if op.OwningPart.PartUnits != nx.BasePart.Units.Millimeters or type(mode) is not int or mode!=0:
        raise ValueError('名义切速核对仅支持毫米制和固定转速')
    if tool.Tag != op.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag:
        raise ValueError('转速核对时刀具已变化')
    if not drill:
        _uncompensated(nx,op)
    api=nx.UF.UFSession.GetUFSession().Param
    d=_positive(api.AskDoubleValue(tool.Tag,1000))
    if any(api.AskDoubleValue(tool.Tag,i)!=0. for i in ((1005,) if drill else (1003,1004,1005,1008))):
        raise ValueError('名义切速核对需要直刃平刀或已核实的钻头')
    return d,_capture(fb,nx,tool)


def nominal(ctx,nx,b,op,uid,*,drill=False,indexed=None):
    """Only called by creation sites with straight end mills or a bound G83 drill.

    Do not set any driver. UF4003 is the nominal peripheral speed, not a
    recommendation and not the speed at an arbitrary point of the cutting edge.
    """
    from math import pi
    tool=ctx['tools'][uid]
    if op.AskPathExists():
        raise ValueError('不能改写已存在刀路的工序')
    allowed=('PointToPointBuilder',) if drill else (
        'CavityMillingBuilder','ZLevelMillingBuilder','VolumeBased25DMillingOperationBuilder')
    if indexed is not None:
        allowed=('CylinderMillingBuilder',) if indexed=='port' else ('CavityMillingBuilder','ZLevelMillingBuilder')
        if drill or indexed not in ('port','micro'):
            raise ValueError('多面工步名义值仅适用于孔铣或已核实的微刀')
    if type(b).__name__ not in allowed:
        raise ValueError('名义切速校验遇到未适配的工序类型')
    spec,=[r for r in ctx['tool_readback'] if r['source_id']==uid]
    params=spec['parameters']
    fb=b.FeedsBuilder
    d,before=_rpm_capture(fb,nx,tool,op,drill)
    rpm,teeth,rates,_=before
    if (spec['name']!=tool.Name or not _near(params['TlDiameterBuilder'],d)
            or type(params['TlNumFlutesBuilder']) is not int or params['TlNumFlutesBuilder']!=teeth):
        raise ValueError('切速校验与绑定刀具的直径或刃数不符')
    if drill:
        if spec.get('spot_drill') or spec.get('reamer') or spec.get('chamfer_45'):
            raise ValueError('G83 刀具用途不符')
        angle=nx.UF.UFSession.GetUFSession().Param.AskDoubleValue(tool.Tag,1016)
        if not 0.<angle<pi or not _near(params['TlPointAngBuilder'],angle*180./pi):
            raise ValueError('G83 钻尖角与绑定刀具不符')
    elif params.get('TlCor1RadBuilder')!=0. or params.get('TlTaperAngBuilder',0.)!=0.:
        raise ValueError('只允许已核对的直刃平底刀')
    vc=_positive(pi*d*rpm/1000.)
    fz=_positive(_positive(rates[0][0])/rpm/teeth)
    if indexed is not None:
        import WorkbenchCatalogCutters as catalog
        if indexed=='micro':
            t=spec.get('catalog') or {}
            if (t.get('sourcekind')!='micro' or t.get('selected_id')!=uid or t!=catalog.spec(t['catalog_code'])
                    or not _near(t['dimensions_mm']['D'],d) or t['teeth']!=teeth):
                raise ValueError('多面微刀身份或切刃参数不符')
        elif (not uid.startswith(catalog.V9+':') or spec.get('source_metadata',{}).get('source_id')!=uid):
            raise ValueError('多面孔铣刀未绑定选用的 V9 记录')
        # The cylinder template can store two zeros. Do not drive NX
        # from either of these stale values or change any active feed.
        for field,expected in ((fb.SurfaceSpeedBuilder,vc),(fb.FeedPerToothBuilder,fz)):
            value=field.Value
            if type(value) not in (float,int) or not isfinite(value) or value<0:
                raise ValueError('多面名义参数缺失或无效')
            if value==0 or not _near(value,expected):
                field.Value=expected
                if _rpm_capture(fb,nx,tool,op,False)!=(d,before) or not _near(field.Value,expected):
                    raise ValueError('多面名义值未写入或改变了转速/进给')
    elif not _near(fb.SurfaceSpeedBuilder.Value,vc) or not _near(fb.FeedPerToothBuilder.Value,fz):
        fb.RecalculateData(nx.CAM.FeedsBuilder.RecalculateBasedOn.SpindleSpeed)
        _check(fb,nx,tool,before)
        # NX 2412 can retain the template's display speed when RPM did
        # not change. Never use RecalculateBasedOn.SurfaceSpeed (drives RPM).
        if not _near(fb.SurfaceSpeedBuilder.Value,vc):
            fb.SurfaceSpeedBuilder.Value=vc
    proof=(drill,d,before,vc)
    verify_nominal(b,nx,tool,op,proof,persisted=False)
    return proof


def verify_nominal(b,nx,tool,op,proof,*,persisted=True):
    drill,d,before,vc=proof
    fb=b.FeedsBuilder
    if _rpm_capture(fb,nx,tool,op,drill)!=(d,before):
        raise ValueError('名义切速更新改变了转速、刀具、进给或单位')
    _check(fb,nx,tool,before,op if persisted else None)
    if not _near(fb.SurfaceSpeedBuilder.Value,vc):
        raise ValueError('名义切速与转速、直径不符')
    if persisted:
        api=nx.UF.UFSession.GetUFSession().Param
        if (not _near(api.AskDoubleValue(op.Tag,4003),vc)
                or not _near(api.AskDoubleValue(op.Tag,4005),before[0])
                or api.AskIntValue(op.Tag,4008)!=0 or api.AskIntValue(op.Tag,4013)!=1):
            raise ValueError('提交后 NX 转速、切速或驱动方式不一致')
