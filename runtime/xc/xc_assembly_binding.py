"""Source holder profiles on explicit automatic-tool selections."""
import math
import re

import xc_tool_assembly as assembly


def attach_plan(result,config):
    requests=config.get('tool_assemblies',{})
    selected={s['auto_tool']['selected_id']:s['auto_tool'] for s in result['operations']}
    if set(requests)-set(selected):raise ValueError('Assembly selection does not identify a currently selected tool')
    for spec in result['operations']:
        tool=spec['auto_tool'];key=tool['selected_id']
        if key in requests:
            if 'tool_dimensions_mm' in requests[key]:raise ValueError('Assembly cannot override selected cutter dimensions')
            request=dict(requests[key])
            if 'prefer_for_drilling' in request:
                if request.pop('prefer_for_drilling') is not True or not (
                        tool.get('family')=='drill' and spec.get('kind')=='hole_drilling'
                        and spec.get('cycle_policy')=='independent drill on freshly recognized single through cylinder'
                        and not spec.get('thread_chain') and config.get('automatic_sources',{}).get('tool_library',{}).get('sha256')==tool['sha256']):
                    raise ValueError('该刀具优先设置仅用于本库独立通孔钻削')
            if 'prefer_matching_mill' in request:
                mode=request.pop('prefer_matching_mill')
                if mode not in ('rough','finish','rough_diameter','finish_diameter'):
                    raise ValueError('未知的铣削优先设置')
                policy=('explicit original record for same family and D, fresh bounds and reach'
                        if mode.endswith('_diameter') else 'explicit assembly for same source family, D, R, L and FL')
                mode=mode.removesuffix('_diameter')
                if (config.get('automatic_sources',{}).get('tool_library',{}).get('sha256')!=tool.get('sha256') or
                    tool.get('sourcekind') not in ('flat','bull_nose','ball') or
                    not any(d.get('selected_id')==key and d.get('tie_policy')==policy
                            and (d.get('operation_kind')=='rough' if mode=='rough' else d.get('operation_kind') in ('steep_finish','floor_finish','shallow_finish')) for d in result.get('automatic_tool_decisions',[]))):
                    raise ValueError('铣刀优先记录仅用于已核对的独立同规格选刀')
            spec['tool_assembly']=assembly.prepare_assembly(tool_dimensions_mm=tool['dimensions_mm'],**request)


def straight_shank(builder):
    """Only an explicitly straight, positive native shank has a usable diameter."""
    try:
        if getattr(builder,'UseTaperedShank',None) is not False:
            return None
        diameter=getattr(getattr(builder,'TlShankDiaBuilder',None),'Value',None)
    except Exception:
        # An unsupported native property is unknown. Do not substitute the cutting diameter.
        return None
    if type(diameter) in (float,int) and math.isfinite(diameter) and diameter>0:
        return diameter
    return None


def covers_mount(dimensions,record):
    """Do not bridge an unmodeled interval from the flutes to the holder."""
    def finite(x):
        return type(x) in (int,float) and math.isfinite(x)
    try:
        flute,length=dimensions['FL'],dimensions['L']
        offset=record['holder']['offset_mm']
        if (not all(map(finite,(flute,length,offset))) or not 0<flute<=length
                or not 0<=offset<=length-flute or not record['holder']['sections']):
            return False
        diameter=record['straight_shank_diameter_mm']
        shank=record['shank']
        if shank is None:
            return finite(diameter) and diameter>0
        start=shank['start_mm']
        lengths=[s['length_mm'] for s in shank['sections']]
        return (diameter is None and finite(start) and start==flute and bool(lengths)
                and all(finite(v) and v>0 for v in lengths)
                and length-offset<=math.fsum([start,*lengths])<=length)
    except (KeyError,TypeError,ValueError,OverflowError):
        return False


def source_records(plan):
    """Compact resource identities from a native-readback-validated assembly plan."""
    records={}
    for kind,row in plan['selected'].items():
        key=row['id']
        digest=plan['catalog_sources'][kind]['sha256']
        parts=key.split(':')
        if (len(parts)!=4 or parts[:2]!=[kind,digest] or parts[3]!=row['record_sha256']
                or not parts[2].isdigit() or plan['request'][kind+'_id']!=key
                or not all(re.fullmatch('[0-9a-f]{64}',v) for v in (digest,parts[3]))):
            raise ValueError('Invalid assembly source record')
        records[kind]=key
    if not records:
        raise ValueError('Missing assembly source records')
    shank=plan['request'].get('shank_source')
    # Rebuild against a caller-selected trusted catalog on reopen. Never load a
    # path from a saved report, or manufacture a missing independent shank source.
    request={k:v for k,v in plan['request'].items() if k not in ('directory','shank_source')}
    return dict(records=records,request=assembly._json_copy(request),
                shank_source_sha256=assembly._digest(shank) if shank else None)


def profile_readback(builder,plan):
    """Preserve the explicit section readback and the independent native straight-shank mode."""
    record=assembly.readback_native(builder,plan,part_units='mm',tolerance=.0001)
    if plan.get('schema')==assembly.SCHEMA:
        record['source_records']=source_records(plan)
    record['straight_shank_diameter_mm']=straight_shank(builder)
    record['shank_extent_complete']=covers_mount(plan['request']['tool_dimensions_mm'],record)
    return record


def matches_stage_builder(builder,tool):
    """Compare an existing NX builder with the recorded native readback, not a nominal preset.

    This does not re-approve a plan or write the builder. A different measurement,
    even inside the original plan tolerance, invalidates saved distance bounds.
    """
    def equal(a,b):
        return (type(a) in (int,float) and type(b) in (int,float)
                and math.isfinite(a) and math.isfinite(b) and a==b)

    def sections_match(native,saved):
        sections=saved['sections']
        if not sections or native.NumberOfSections!=len(sections):
            return False
        keys=('lower_diameter_mm','length_mm','native_taper','upper_diameter_mm','corner_radius_mm')
        for i,section in enumerate(sections):
            values=native.GetAllParameters(native.GetSection(i))
            if (type(section['index']) is not int or section['index']!=i or len(values)!=len(keys)
                    or not all(equal(v,section[k]) for v,k in zip(values,keys))):
                return False
        return True

    p=tool['parameters']
    read=tool['assembly']
    keys=['TlDiameterBuilder','TlFluteLnBuilder','TlHeightBuilder','TlNumberBuilder','TlAdjRegBuilder']
    keys.append('TlPointAngBuilder' if 'TlPointAngBuilder' in p else 'TlCor1RadBuilder')
    if 'TlNumFlutesBuilder' in p:
        keys.append('TlNumFlutesBuilder')
    if (not all(read.get(k) is True for k in ('ok','native_verified','builder_readback_matches'))
            or not all(equal(getattr(builder,k).Value,p[k]) for k in keys)
            or not covers_mount(dict(FL=p['TlFluteLnBuilder'],L=p['TlHeightBuilder']),read)):
        return False
    holder=builder.HolderSectionBuilder
    offset=holder.TlHolderOffsetBuilder
    if (offset.InheritanceStatus is not False or not equal(offset.Value,read['holder']['offset_mm'])
            or not sections_match(holder,read['holder'])):
        return False
    if read['shank'] is None:
        d=straight_shank(builder)
        return equal(d,read['straight_shank_diameter_mm']) and equal(d,p['TlShankDiaBuilder'])
    return (builder.UseTaperedShank is True
            and equal(builder.ShankSectionBuilder.ProfileStartPosition,read['shank']['start_mm'])
            and sections_match(builder.ShankSectionBuilder,read['shank']))


def apply(part,setup,tool,selected,plan,core):
    factory=getattr(setup.CAMGroupCollection,selected.get('builder','CreateMillToolBuilder'))
    with core._core._builder(factory(tool)) as b:
        result=assembly.apply_native(b,plan,part_units='mm',replace=True,tolerance=.0001)
        core._core._commit(b)
    with core._core._builder(factory(tool)) as b:
        result=profile_readback(b,plan)
    # Several P4 creators assign XC_TOOL_SOURCE_ID only after this call.
    # Keep the actual parent tag and requested ID distinct from a persisted stamp.
    result.update(native_verified=True,persistence_verified=False,native_tool_tag=int(tool.Tag),
                  selected_tool_id=selected.get('selected_id'))
    return result


def readback(setup,tool,spec,core):
    factory=getattr(setup.CAMGroupCollection,spec['auto_tool'].get('builder','CreateMillToolBuilder'))
    with core._core._builder(factory(tool)) as b:
        r=profile_readback(b,spec['tool_assembly'])
    r.update(native_verified=True,persistence_verified=False)
    if hasattr(tool,'Tag'):
        r.update(native_tool_tag=int(tool.Tag),selected_tool_id=spec['auto_tool'].get('selected_id'))
    return r


def holder_observed(row):
    """A requested check and old zero counters are not execution evidence."""
    diag=row.get('diagnostics')
    scope=row.get('check_scope')
    return (row.get('status')=='OBSERVED' and not row.get('error') and row.get('completed') is True
            and row.get('native_status') in ('1','Checked','3','Gouges')
            and all(type(row.get(k)) is int and row[k]>=0 for k in ('gouges','holder_collisions'))
            and isinstance(scope,dict) and scope.get('holder_requested') is True
            and scope.get('parametric_tool') is True and isinstance(diag,dict)
            and diag.get('execution_observed') is True
            and diag.get('status') in ('OBSERVED_NO_DIAGNOSTIC','WARNINGS')
            and isinstance(diag.get('codes'),list) and not any(code in diag['codes']
                for code in ('NATIVE_DIALOG','EXECUTION_NOT_OBSERVED','INCOMPLETE_LOG_INTERVAL'))
            and isinstance(diag.get('log_sha256'),str)
            and re.fullmatch('[0-9a-f]{64}',diag['log_sha256']) is not None)


def _bound_profile(spec,tool):
    """Use the post-generation builder readback for this operation's actual parent."""
    try:
        binding=spec['auto_tool_native_binding']
        selected=spec['auto_tool']
        plan=spec['tool_assembly']
        read=spec['assembly_postread']
        source=selected['selected_id']
        if ('native_tool_tag' in read and (type(read['native_tool_tag']) is not int
                or read['native_tool_tag']!=int(tool.Tag)) or 'selected_tool_id' in read
                and read['selected_tool_id']!=source or 'source_records' in read
                and read['source_records']!=source_records(plan)):
            return False
        if 'explicit_override' in selected:
            # xc_hole_tools.binding retains the source ID. The requested assembly
            # is keyed by the independently identified effective tap geometry.
            override=selected['explicit_override']
            if not (override['ok'] is True and override['effective_id']==source
                    and override['source_id']==selected['id']==selected['thread_intent']['source_id']
                    and override['effective']['dimensions_mm']==selected['dimensions_mm']):
                return False
            source=override['source_id']
        if not (binding['verified'] is True and type(binding['tool_tag']) is int
                and binding['tool_tag']==int(tool.Tag)>0 and binding['source_id']
                and binding['source_id']==source
                and read['ok'] is True and read['native_verified'] is True
                and read['builder_readback_matches'] is True
                and re.fullmatch('[0-9a-f]{64}',read['plan_sha256'])
                and read['plan_sha256']==plan['plan_sha256']):
            return False

        def matches(value,expected):
            return (type(value) in (int,float) and type(expected) in (int,float)
                    and math.isfinite(value) and math.isfinite(expected)
                    and abs(value-expected)<=.0001)  # same millimetre tolerance as readback()

        dims=plan['request']['tool_dimensions_mm']
        if not all(matches(dims[k],selected['dimensions_mm'][k]) and dims[k]>0 for k in ('D','L','FL')):
            return False
        if not matches(read['holder']['offset_mm'],plan['holder_offset_mm']) or not covers_mount(dims,read):
            return False
        for kind in ('holder','shank'):
            expected=plan[kind+'_sections']
            if kind=='shank':
                if expected is None:
                    return read[kind] is None
                if not matches(read[kind]['start_mm'],plan['shank_start_mm']):
                    return False
            sections=read[kind]['sections']
            if not sections or len(sections)!=len(expected):
                return False
            for i,(actual,target) in enumerate(zip(sections,expected)):
                if (type(actual['index']) is not int or actual['index']!=i
                        or not all(matches(actual[k],target[k]) and actual[k]>0
                                   for k in ('lower_diameter_mm','upper_diameter_mm','length_mm'))
                        or not matches(actual['corner_radius_mm'],target['corner_radius_mm'])):
                    return False
        return True
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError):
        return False


def verify(part,ops,specs,nx,core):
    ops,specs=list(ops),list(specs)
    if len(ops)!=len(specs) or any('assembly_postread' in s and 'tool_assembly' not in s for s in specs):
        raise ValueError('Operation and assembly plan counts differ')
    chosen=[(op,spec) for op,spec in zip(ops,specs) if 'tool_assembly' in spec]
    if not chosen:return dict(applicable=False)
    if (len({int(op.Tag) for op in ops})!=len(ops) or len({op.Name for op in ops})!=len(ops)
            or any(not op.Name or op.Name!=spec.get('name') for op,spec in zip(ops,specs))):
        raise ValueError('Missing, ambiguous or reordered operation in assembly check')
    rows=[]
    before={int(o.Tag):core._core._path_record(o) for o,_ in chosen}
    import xc_gouge_diagnostics as diagnostics
    for op,spec in chosen:
        observed=diagnostics.check(part.CAMSetup,op,nx,holder=True,user_stock=False,stock=0.)
        after=core._core._path_record(op)
        tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        bound=_bound_profile(spec,tool)
        executed=(holder_observed(observed) and observed.get('name')==op.Name
                  and observed.get('tag')==int(op.Tag))
        row=dict(name=op.Name,status=observed.get('native_status','ERROR'),
            gouges=observed.get('gouges'),holder_collisions=observed.get('holder_collisions'),
            completed=observed.get('completed',False),diagnostics=observed.get('diagnostics'),
            points=observed.get('points'),holder_points=observed.get('holder_points'),
            holder_checked=executed and bound and before[int(op.Tag)]==after,check_scope=observed.get('check_scope'),
            path_unchanged=before[int(op.Tag)]==after)
        row['counts_checked_no_gouges']=(executed and row['status'] in ('1','Checked')
            and row['gouges']==0 and row['holder_collisions']==0 and row['path_unchanged']
            and not observed.get('points') and not observed.get('holder_points'))
        row['ok']=(row['counts_checked_no_gouges'] and bound
                   and row['diagnostics']['status']=='OBSERVED_NO_DIAGNOSTIC' and not row['diagnostics']['codes'])
        if observed.get('error'):row['error']=observed['error']
        elif not executed:row['error']='Holder check execution, scope or counters not established'
        elif not bound:row['error']='Selected holder geometry or native parent not verified'
        rows.append(row);spec['holder_collision_verification']=row
    counts=all(r['counts_checked_no_gouges'] for r in rows)
    ok=all(r['ok'] for r in rows)
    return dict(ok=ok,applicable=True,operations=rows,holder_checked=all(r['holder_checked'] for r in rows),
        counts_checked_no_gouges=counts,review_required=counts and not ok,
        scope='actual selected holder and tool against configured part/check geometry; no fixture or machine certificate')
