"""Source holder profiles on explicit automatic-tool selections."""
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


def apply(part,setup,tool,selected,plan,core):
    factory=getattr(setup.CAMGroupCollection,selected.get('builder','CreateMillToolBuilder'))
    with core._core._builder(factory(tool)) as b:
        result=assembly.apply_native(b,plan,part_units='mm',replace=True,tolerance=.0001)
        core._core._commit(b)
    with core._core._builder(factory(tool)) as b:
        result=assembly.readback_native(b,plan,part_units='mm',tolerance=.0001)
    result.update(native_verified=True,persistence_verified=False)
    return result


def readback(setup,tool,spec,core):
    factory=getattr(setup.CAMGroupCollection,spec['auto_tool'].get('builder','CreateMillToolBuilder'))
    with core._core._builder(factory(tool)) as b:
        r=assembly.readback_native(b,spec['tool_assembly'],part_units='mm',tolerance=.0001)
    r.update(native_verified=True,persistence_verified=False)
    return r


def verify(part,ops,specs,nx,core):
    chosen=[(op,spec) for op,spec in zip(ops,specs) if 'tool_assembly' in spec]
    if not chosen:return dict(applicable=False)
    rows=[]
    before={int(o.Tag):core._core._path_record(o) for o,_ in chosen}
    import xc_gouge_diagnostics as diagnostics
    for op,spec in chosen:
        observed=diagnostics.check(part.CAMSetup,op,nx,holder=True,user_stock=False,stock=0.)
        after=core._core._path_record(op)
        row=dict(name=op.Name,status=observed.get('native_status','ERROR'),
            gouges=observed.get('gouges'),holder_collisions=observed.get('holder_collisions'),
            completed=observed.get('completed',False),diagnostics=observed['diagnostics'],
            path_unchanged=before[int(op.Tag)]==after)
        row['counts_checked_no_gouges']=(row['completed'] and row['status'] in ('1','Checked')
            and row['gouges']==0 and row['holder_collisions']==0 and row['path_unchanged'])
        row['ok']=row['counts_checked_no_gouges'] and row['diagnostics']['status']=='OBSERVED_NO_DIAGNOSTIC'
        if observed.get('error'):row['error']=observed['error']
        rows.append(row);spec['holder_collision_verification']=row
    counts=all(r['counts_checked_no_gouges'] for r in rows)
    ok=all(r['ok'] for r in rows)
    return dict(ok=ok,applicable=True,operations=rows,holder_checked=True,
        counts_checked_no_gouges=counts,review_required=counts and not ok,
        scope='actual selected holder and tool against configured part/check geometry; no fixture or machine certificate')
