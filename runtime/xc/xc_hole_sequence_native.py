"""Production bridge for the bounded, independent 866 -> 867 -> 868 route.

Import is offline. Native functions are called only by the owner's outer Undo
transaction. No original DLL, implicit source substitution, or partial chain.
"""
import copy
import hashlib
import math
from pathlib import Path

import xc_hole_sequence_binding as binding
import xc_hole_entry_native as entry
import xc_hole_matching as matching
import xc_hole_strategy as strategy
import xc_hole_tools as hole_tools
import xc_tool_presets as presets
import xc_part_process_config as process_config
from ms_tool_library_reader import parse_bytes

VERSION = '0.1.2-phase23-full-chain'
PROFILE = 'ms_hole_full_chain_v1'
KIND = 'hole_entry_sequence'
ROOT = Path(__file__).resolve().parent
SOURCE_MODULES = ('cam_verification.py','xc_gouge_diagnostics.py','xc_assembly_binding.py','xc_hole_intents.py','xc_pre_drill_solid.py','xc_open_step.py','complex_cam.py','xc_auto_plan.py','api_entry.py','xc_hole_sequence_native.py',
    'xc_hole_sequence_binding.py','xc_hole_entry_native.py','xc_hole_entry_contracts.py',
    'xc_hole_matching.py','xc_hole_strategy.py','xc_hole_sequence.py','xc_part_process_config.py',
    'xc_feature_recognition.py','xc_native_features.py','xc_decomposition_binding.py','xc_rectangular_islands.py',
    'xc_threadmill_route.py','xc_hole_tools.py','xc_frame_source_program.py','xc_frame_source_native.py',
    'xc_frame_source_fields.py','xc_frame_source_matching.py','xc_frame_source_metrics.py',
    'xc_auto_strategy.py','xc_strategy_fields.py','xc_template_routes.py','xc_source_child.py','xc_frame_chamfer.py','xc_queue_edit.py','xc_source_edge_geometry.py','xc_setup_binding.py','xc_shape_source_native.py','xc_shape_curved_exterior.py','xc_2d_recognition.py','xc_shape_source_program.py','ms_tool_library_reader.py')


def source_hashes():
    return {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in SOURCE_MODULES}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_config(c):
    request = c.get('process_selection')
    full = c.get('hole_strategy_profile') == PROFILE
    if full or request is not None:
        require(c['automatic'] and 'holes' in c['operations'], 'Source hole configuration requires automatic holes')
    if full:
        require(c['automatic_hole_method'] == 'mixed', 'Full source chain requires automatic_hole_method=mixed')
    if request is not None:
        require(c['hole_strategy_profile'] in ('ms_hole_demo_v1', PROFILE), 'Explicit source selection requires explicit hole profile')
        require(type(request) is dict and set(request) == {'domains', 'selections'}, 'process_selection requires domains and selections only')
        require(request['domains'] == ['hole'], 'Only the hole process-selection domain is executable')
        values = request['selections']
        require(type(values) is dict and not set(values)-{'tool_library', 'hole'}, 'Unknown source selection key')
        for value in values.values():
            process_config._name(value)


def resolve_config(c):
    validate_config(c)
    request = c.get('process_selection')
    if request is None and c.get('automatic_sources') and c.get('hole_strategy_profile')==PROFILE:
        refs=c['automatic_sources']
        request=dict(domains=['hole'],selections={k:Path(refs[k]['path']).stem for k in ('tool_library','hole')})
    result=None if request is None else process_config.resolve(**request)
    if result is not None and c.get('automatic_sources'):
        actual=process_config.for_plan(result,'hole')
        require(actual['tool_library']['sha256']==c['automatic_sources']['tool_library']['sha256'],'Hole tool library differs from confirmed workbench library')
        require(actual['strategy']['sha256']==c['automatic_sources']['hole']['sha256'],'Hole strategy differs from confirmed workbench template')
    return result


def sources(contract, automatic_sources=None):
    if contract is not None:
        selected = process_config.for_plan(contract, 'hole')
        return dict(source_bytes=selected['strategy_bytes'], source_path=selected['strategy']['path'],
                    library_bytes=selected['tool_library_bytes'], library_path=selected['tool_library']['path'])
    if automatic_sources is not None:
        table=automatic_sources['hole'];library=automatic_sources['tool_library']
        return dict(source_bytes=Path(table['path']).read_bytes(),source_path=table['path'],
                    library_bytes=Path(library['path']).read_bytes(),library_path=library['path'])
    return dict(source_bytes=strategy.SOURCE.read_bytes(), source_path=str(strategy.SOURCE),
                library_bytes=presets.SOURCE.read_bytes(), library_path=str(presets.SOURCE))


def match(analysis, index, data):
    feature = matching.feature_from_analysis(analysis, index)
    from xc_template_match import single_bore_rejection
    rejection = single_bore_rejection(analysis, index, feature)
    if rejection is not None:
        return rejection
    return matching.match_hole(feature, source_profile=dict(
        path=data['source_path'], sha256=hashlib.sha256(data['source_bytes']).hexdigest(), units='mm'),selection_policy='source_order')


def numeric_cycle(feature, c, index, reach, contract):
    """Existing numeric profile, but selected file is the actual tool source.

    Numeric mode keeps its requested single-operation semantics. It does not
    acquire the full-chain readiness or execute unrequested source rows.
    """
    if contract is None:
        import xc_hole_cycles
        return xc_hole_cycles.plan(feature, c, index, reach)
    h = feature['hole']; method = c['automatic_hole_method']
    require(method in ('mixed', 'mill', 'drill', 'ream', 'bore'), 'Selected numeric profile has no tap/countersink process adapter')
    if method == 'mill': return dict(handled=False, operations=[], unsupported=[], decision=None)
    require(h['termination'] == 'through' and len(h['segments']) == 1, 'Selected numeric cycle requires single through hole')
    data = sources(contract); family = 'drill' if method in ('mixed', 'drill') else method
    chosen = hole_tools.select(family, h['segments'][0]['diameter'], max(reach, h['depth']), source_path=data['library_path'])
    require(chosen['sha256'] == hashlib.sha256(data['library_bytes']).hexdigest(), 'Selected library changed during selection')
    if not chosen['ok']:
        return dict(handled=True, operations=[], decision=chosen, unsupported=[dict(kind='holes', feature_id=feature['id'],
            code='NO_ELIGIBLE_SELECTED_LIBRARY_TOOL', decision=chosen)])
    selected = copy.deepcopy(chosen['selected']); d = selected['dimensions_mm']; lc = copy.deepcopy(c)
    lc.update(automatic=False, process_selection=None, hole_strategy_profile=None, ball_tool=None, rough_tool=None,
        strategy_profile=None, face_policy=None, tool_assemblies={}, operations=['holes'], tool_diameter=d['D'],
        tool_length=d['L'], flute_length=d['FL'], stepover=min(c['stepover'],d['D']*.4), depth_per_cut=min(c['depth_per_cut'],d['FL']))
    spec = dict(name=c['name_prefix'][:16]+'_'+family.upper()+'_%03d'%index, kind='hole_drilling',
        template='hole_making', subtype='DRILLING' if family=='drill' else 'BORING_REAMING',
        face_tags=[h['segments'][0]['face_tag']], automatic_feature_id=feature['id'], auto_tool=selected, auto_config=lc,
        hole=dict(center=list(h['center']), diameter=h['segments'][0]['diameter'], depth=h['depth'],
            entry_z=h['entry_z'], bottom_z=h['bottom_z'], through=True),
        cycle_type='Drill,Deep' if family=='drill' else 'Drill,Bore', cycle_max_step_mm=lc['depth_per_cut'] if family=='drill' else None,
        cycle_policy='independent requested numeric cycle; explicit selected source file',
        parameter_policy='selected original tool geometry plus requested source numeric row only')
    return dict(handled=True, operations=[spec], unsupported=[], decision=chosen)


def templates():
    paths = dict(source_hole=ROOT/'Application/templates/xc_ms_hole_v1.prt',
                 source_tool=ROOT/'Application/templates/xc_ms_base_v1.prt',
                 modern=(Path(__import__('os').environ.get('UGII_BASE_DIR',''))/'MACH/resource/template_part/metric/hole_making.prt'))
    return {role: dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest()) for role, path in paths.items()}


def select_rows(matched, data, hole):
    """Literal source references, or unique numeric D/reach; never label geometry."""
    library = parse_bytes(data['library_bytes'], data['library_path'])
    bindings, diagnostics = [], []
    for row in matched.get('rows', []):
        f = row['fields']; process = int(f['process_type']); candidates = []
        expected = {11: (0, 2, 0), 12: (0, 2, 0), 17: (0, 1, 1)}.get(process)
        # Entry/mouth tools reach their source-derived tip target, not the
        # complete drilled cylinder. The drill's point extension is checked by
        # frozen entry.plan again after its real tool angle is selected.
        reach = (entry.legacy_target(process, cycle_type=4, specified_depth_mm=float(f['specified_depth']),
                 side_stock_mm=float(f['side_stock']), cylinder_diameter_mm=hole['segments'][0]['diameter'])['value_mm']
                 if process in (11,17) else hole['depth'])
        for rec in library['records']:
            codes = tuple(x['value'] for x in rec['integers_a'])
            v = {k: x['value'] for k, x in rec['fields_by_memory_offset'].items()}
            reasons = []
            if codes != expected: reasons.append('UNSUPPORTED_PROCESS_TOOL_FAMILY')
            if f['tool_name'] != '{自动}' and rec['name']['value'] != f['tool_name']: reasons.append('SOURCE_LITERAL_NAME_MISMATCH')
            dims = [v[k] for k in ('1B0', '268', '2B0')]
            if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in dims):
                reasons.append('INVALID_DIMENSIONS')
            elif dims[1] < dims[2] or dims[2] < reach: reasons.append('INSUFFICIENT_REACH')
            if process in (11,17):
                angle = v['230'] if process==11 else 180-2*v['250']
                if not math.isfinite(angle) or not 0 < angle < 180:
                    reasons.append('INVALID_INCLUDED_ANGLE')
                elif not math.isfinite(v['1B0']) or v['1B0']/2/math.tan(math.radians(angle/2))+1.e-7 < reach:
                    reasons.append('SOURCE_TARGET_EXCEEDS_CONICAL_TIP')
            if f['tool_name'] == '{自动}':
                if process != 12: reasons.append('UNSUPPORTED_AUTOMATIC_PROCESS')
                if not math.isfinite(v['1B0']) or abs(v['1B0']-hole['segments'][0]['diameter']) > 1.e-6:
                    reasons.append('DIAMETER_MISMATCH')
            identity = '%s:%d:%d' % (library['sha256'], rec['index'], rec['offset'])
            candidates.append(dict(id=identity, name=rec['name']['value'], codes=list(codes), reasons=reasons, eligible=not reasons))
        eligible = [x for x in candidates if x['eligible']]
        diagnostics.append(dict(row_id=row['id'], candidates=candidates, eligible_ids=[x['id'] for x in eligible],
            policy='unique literal source reference or exact numeric drill diameter/reach; no original priority claim'))
        if len(eligible) == 1:
            bindings.append(dict(row_id=row['id'], tool_id=eligible[0]['id'],
                reference='source row tool reference and unique parsed numeric family/diameter/reach'))
    return bindings, diagnostics


def request(part, analysis, graph, feature, contract, *, scope_id=None):
    data = sources(contract)
    matched = match(analysis, feature['hole_index'], data)
    # An unsupported selection must not trigger tool selection or a native capture.
    require(matched.get('ok') is True and matched.get('rows'),
            'No complete selected hole chain: '+str(matched.get('errors')))
    require(matched.get('feature', {}).get('id') == feature['id']
            and feature['id'] == 'H_%03d' % feature['hole_index'], 'Inconsistent hole identity')
    hole = analysis['holes'][feature['hole_index']-1]
    require(feature.get('seed_face_tags') == hole['face_tags'], 'Inconsistent hole wall selection')
    chosen, decisions = select_rows(matched, data, hole)
    scope_id = scope_id or 'automatic:' + feature['id']
    body = next(x for x in part.Bodies if int(x.Tag) == analysis['body_tag'])
    face = next(x for x in body.GetFaces() if int(x.Tag) == hole['face_tags'][0])
    capture = entry.capture_geometry(part, face, scope_id=scope_id, capture_ref='automatic fresh native BRep')
    table = strategy.parse_hole_table(data['source_bytes'], source_path=data['source_path'], interpretation_units='mm')
    source_ref = ('explicit process_config '+contract['contract_id'] if contract is not None else
        'ms_hole_full_chain_v1 explicit independent pinned CSV/main-library pairing; original alias precedence unknown')
    args = dict(matched=matched, analysis=analysis, graph=graph, feature_id=feature['id'],
        scope=binding.make_scope(analysis, graph, scope_id=scope_id, part_path=str(part.FullPath)),
        geometry_capture=capture, bindings=chosen, templates=templates(),
        library_binding=dict(source_label=table['bound_tool_library']['raw'],
            library_sha256=hashlib.sha256(data['library_bytes']).hexdigest(), reference=source_ref),
        material_context=dict(mode='not_requested', reference='no material coefficient selection'),
        reference_policy=entry.POLICY, **data)
    if contract is not None:
        resolved=process_config.for_plan(contract,'hole')
        args['library_binding']['library_resolution']=copy.deepcopy(resolved.get('library_resolution'))
        args['library_binding']['selected_library_name']=resolved.get('selected_library_name')
        args['library_binding']['effective_library_name']=resolved.get('effective_library_name')
    return args, decisions


def core_specs(prepared, c):
    """Keep frozen binding specs intact; convert a separate execution envelope."""
    require(prepared['ready'], 'Unsupported full source chain')
    out = []
    for original in prepared['specs']:
        spec = copy.deepcopy(original); selected = spec['auto_tool']; dims = selected['dimensions_mm']
        selected['selected_id'] = selected['source_id']
        lc = copy.deepcopy(c)
        lc.update(automatic=False, process_selection=None, hole_strategy_profile=None, face_policy=None, tool_assemblies={},
            tool_diameter=dims['D'], tool_length=dims['L'], flute_length=dims['FL'],
            spindle_rpm=spec['operation_config']['spindle'], cut_feed=spec['operation_config']['feed'])
        spec.update(name=original['name'].upper(), hole_sequence_id=prepared['binding_sha256'], template=original['template']['type'],
            subtype=original['template']['subtype'], entry_template=copy.deepcopy(original['template']), auto_config=lc)
        out.append(spec)
    return out


def execution_binding(prepared):
    """NX normalizes CAM names to uppercase; preserve the original source seal.

    The projected receipt differs ONLY in native operation names. Fresh replay
    always uses the unchanged source binding, never this execution projection.
    """
    binding._check(prepared)
    projected = copy.deepcopy(prepared)
    for spec in projected['specs']: spec['name'] = spec['name'].upper()
    projected.pop('binding_sha256')
    return binding._sealed(projected)


def plan_all(part, analysis, graph, c, contract):
    results, specs, decisions, matches = [], [], [], {}
    for feature in graph['features']:
        if not feature['id'].startswith('H_'): continue
        try:
            args, ds = request(part, analysis, graph, feature, contract,
                scope_id=c['name_prefix']+':automatic:'+feature['id'])
            prepared = binding.plan(**args); decisions.extend(ds); matches[feature['id']] = args['matched']
        except (ValueError, KeyError, StopIteration, TypeError) as exc:
            # Preserve ALL matched rows even if geometry/native capture cannot qualify.
            matched = match(analysis, feature['hole_index'], sources(contract))
            matches[feature['id']] = matched
            prepared = dict(ready=False, status='blocked', feature_id=feature['id'], specs=[],
                source_row_ids=[r['id'] for r in matched.get('rows', [])],
                steps=[dict(index=i, source_row=r, row_id=r['id'], ready=False) for i, r in enumerate(matched.get('rows', []))],
                errors=[dict(code='UNSUPPORTED_FULL_SOURCE_CHAIN', detail=str(exc))])
        results.append(prepared)
        if prepared['ready']: specs.extend(core_specs(prepared, c))
    return dict(ready=bool(results) and all(p['ready'] for p in results), sequences=results,
                specs=specs if results and all(p['ready'] for p in results) else [], decisions=decisions, matches=matches)


def assert_sources(result):
    if result.get('hole_sequence_source_hashes_before') is not None:
        require(result['hole_sequence_source_hashes_before'] == source_hashes(), 'Source modules changed during sequence execution')
    contract = result.get('process_config')
    if contract is not None: process_config.assert_current(contract)
    for p in result.get('hole_sequences', []):
        require(p['ready'], 'Unready full source chain cannot execute')
        for source in [p['entry_plan']['source'], p['entry_plan']['library'], *p['entry_plan']['templates'].values()]:
            require(hashlib.sha256(Path(source['path']).read_bytes()).hexdigest() == source['sha256'], 'Source/template changed after plan')


def replay(result, part, analysis, graph):
    assert_sources(result)
    for prepared in result.get('hole_sequences', []):
        feature = next(f for f in graph['features'] if f['id'] == prepared['feature_id'])
        args, _ = request(part, analysis, graph, feature, result.get('process_config'),scope_id=prepared['scope']['id'])
        binding.assert_current(prepared, **args)
    return dict(ok=True, fresh_graph=True, all_rows_replayed=True)


def prepared_for(result, spec):
    p = next(p for p in result['hole_sequences'] if p['binding_sha256'] == spec['hole_sequence_id'])
    expected = core_specs(p, result['config'])[spec['entry_index']]
    for key in ('id', 'name', 'source_row_id', 'entry_index', 'face_tags', 'template', 'subtype', 'auto_tool', 'operation_config'):
        require(spec[key] == expected[key], 'Execution envelope differs from frozen sequence: '+key)
    return p


def preflight_templates(result, session):
    """Read sources/loaded-part collisions without querying an absent CAMSetup."""
    assert_sources(result)
    seen = set();paths=[]
    for p in result.get('hole_sequences',[]):
        for role in ('source_tool', 'modern'):
            path = Path(p['entry_plan']['templates'][role]['path'])
            if path in seen: continue
            seen.add(path)
            for loaded in session.Parts:
                if loaded.FullPath and Path(loaded.FullPath).stem.lower() == path.stem.lower():
                    require(Path(loaded.FullPath).resolve() == path.resolve() and not loaded.IsModified, 'Template collision or unsaved template')
            paths.append(str(path))
    return dict(ok=True,paths=paths,cam_template_query_performed=False)


def register_templates(result, session, nx):
    """After core creates CAMSetup, within its Undo and before source tools.

    Parent entry_auto01 proved that GetTemplateTypes itself needs this setup;
    creating a CAM session alone is insufficient on a fresh geometry part.
    """
    checked=preflight_templates(result,session)
    for value in checked['paths']:
        path=Path(value)
        if path.stem not in session.CAMSession.GetTemplateTypes():session.CAMSession.AddTemplateType(value)
    return dict(ok=True,paths=checked['paths'],registered_after_context=True)


def create_step(result, spec, *, part, setup, program, method, geometry, face, clearance_plane, nx, core, groups):
    """All builders owned here or inside frozen entry; never nested operation builders."""
    p = prepared_for(result, spec); index = spec['entry_index']; key = p['binding_sha256']
    collection = setup.CAMGroupCollection
    if key not in groups:
        require(index == 0, 'Source program order must begin with first row')
        name = 'XC_CHAIN_'+key[:16].upper()
        require(not any(str(x.Name) == name for x in collection), 'Chain program name collision')
        group = collection.CreateProgram(program, 'mill_planar', 'PROGRAM', nx.CAM.NCGroupCollection.UseDefaultName.FalseValue, name)
        setup.SetTemplateStatus([group], False, False); groups[key] = group
        result['created'].append(dict(name=name, tag=int(group.Tag), kind='hole_sequence_program'))
    group = groups[key]
    require([str(x.Name) for x in group.GetMembers()] == [s['name'].upper() for s in p['specs'][:index]], 'Actual source program order changed')
    name = spec['name']+'_T'
    require(not any(str(x.Name) == name for x in collection), 'Chain tool name collision')
    before = {int(x.Tag) for x in collection}
    tool = collection.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool), spec['auto_tool']['template'],
        spec['auto_tool']['subtype'], nx.CAM.NCGroupCollection.UseDefaultName.FalseValue, name)
    core._owned_new(tool, part, before); setup.SetTemplateStatus([tool], False, False)
    result['created'].append(dict(name=name, tag=int(tool.Tag), kind='hole_sequence_tool', source_id=spec['auto_tool']['source_id']))
    spec['entry_tool_readback'] = entry.configure_tool(p['entry_plan'], index, part=part, tool=tool)
    # These are separate builders, each released before operation creation.
    with core._core._builder(getattr(collection, spec['auto_tool']['builder'])(tool)) as builder:
        uf=nx.UF.UFSession.GetUFSession()
        occupied=core._reserved_tool_numbers(setup,nx,uf,exclude=(int(tool.Tag),))
        number=101
        while number in occupied:number+=1
        core._core._value(builder, 'TlNumberBuilder', number); core._core._value(builder, 'TlAdjRegBuilder', number)
        core._core._commit(builder)
    if spec.get('tool_assembly'):
        spec['assembly_configured'] = core._assembly.apply(part, setup, tool, spec['auto_tool'], spec['tool_assembly'], core)
    core._finish_new_tool_registers(tool,number,uf)
    before_ops = {int(x.Tag) for x in setup.CAMOperationCollection}
    op = setup.CAMOperationCollection.Create(group, method, tool, geometry, spec['template'], spec['subtype'],
        nx.CAM.OperationCollection.UseDefaultName.FalseValue, spec['name'])
    core._owned_new(op, part, before_ops); setup.SetTemplateStatus([op], False, False)
    spec['entry_parent_tags']=dict(program_tag=int(group.Tag),method_tag=int(method.Tag),
        tool_tag=int(tool.Tag),geometry_tag=int(geometry.Tag))
    result['created'].append(dict(name=str(op.Name), tag=int(op.Tag), kind=KIND))
    spec['entry_configured'] = entry.configure(p['entry_plan'], index, part=part, operation=op, tool=tool,
        face=face, clearance_plane=clearance_plane, fresh_operation_tags={int(op.Tag)})
    rb = entry.readback(p['entry_plan'], index, part=part, operation=op, tool=tool, face=face)
    spec['committed_readback'] = rb
    return op, tool


def readback(result, spec, part, op, tool, face):
    p = prepared_for(result, spec)
    import NXOpen as nx
    import auto_cam
    actual={key:int(op.GetParent(view).Tag) for key,view in (
        ('program_tag',nx.CAM.CAMSetup.View.ProgramOrder),('method_tag',nx.CAM.CAMSetup.View.MachineMethod),
        ('tool_tag',nx.CAM.CAMSetup.View.MachineTool),('geometry_tag',nx.CAM.CAMSetup.View.Geometry))}
    require(actual==spec['entry_parent_tags'],'Committed sequence parent binding changed')
    geometry=op.GetParent(nx.CAM.CAMSetup.View.Geometry)
    require(int(geometry.OwningPart.Tag)==int(part.Tag),'Foreign sequence geometry parent')
    with auto_cam._builder(part.CAMSetup.CAMGroupCollection.CreateMillGeomBuilder(geometry)) as builder:
        require(auto_cam._tags(builder.PartGeometry)==[p['scope']['body_tag']],'Sequence workpiece body binding changed')
    return entry.readback(p['entry_plan'], spec['entry_index'], part=part, operation=op, tool=tool, face=face)


def finalize(result, part, ops, nx, core):
    import cam_export
    finals = []
    by_name = {str(x.Name): x for x in ops}; specs = {s['name']: s for s in result['operations']}
    for p in result.get('hole_sequences', []):
        projected = execution_binding(p)
        created, rbs, texts, exports = [], [], [], []
        group = None; context = None
        for original in projected['specs']:
            op = by_name[original['name']]; spec = specs[original['name']]
            parents = {key: op.GetParent(view) for key, view in (
                ('program_tag', nx.CAM.CAMSetup.View.ProgramOrder), ('method_tag', nx.CAM.CAMSetup.View.MachineMethod),
                ('geometry_tag', nx.CAM.CAMSetup.View.Geometry), ('tool_tag', nx.CAM.CAMSetup.View.MachineTool))}
            for obj in [op, *parents.values()]: require(int(obj.OwningPart.Tag) == int(part.Tag), 'Foreign sequence object')
            actual = dict(part_tag=int(part.Tag), body_tag=p['scope']['body_tag'], face_tag=original['face_tags'][0],
                **{k: int(v.Tag) for k, v in parents.items() if k != 'tool_tag'})
            if context is not None: require(actual == context, 'Sequence parent context changed')
            context = actual; group = parents['program_tag']
            face = next(f for b in part.Bodies if int(b.Tag) == actual['body_tag'] for f in b.GetFaces() if int(f.Tag) == actual['face_tag'])
            rbs.append(readback(result, spec, part, op, parents['tool_tag'], face))
            created.append(dict(spec_id=original['id'], scope_id=p['scope']['id'],
                **{k: actual[k] for k in ('part_tag', 'body_tag', 'face_tag')}, operation_name=str(op.Name),
                operation_tag=int(op.Tag), tool_tag=int(parents['tool_tag'].Tag), tool_source_id=original['auto_tool']['source_id'],
                parents={k: int(v.Tag) for k, v in parents.items()}))
            exported = cam_export.export_clsf(part, [str(op.Name)])
            require(exported.get('ok') is True, 'Unique sequence CLSF export failed')
            raw = Path(exported['path']).read_bytes(); texts.append(raw.decode('utf-8-sig'))
            exports.append(dict(exported, sha256=hashlib.sha256(raw).hexdigest()))
        require(len({e['path'] for e in exports}) == 3, 'Sequence exports reused a path')
        native = copy.deepcopy(result['native_verification'])
        names = [s['name'] for s in projected['specs']]
        native['operations'] = [r for r in native['operations'] if r['name'] in names]
        final = binding.finalize(projected, context=context, created=created, readbacks=rbs, clsf_texts=texts,
            native_verification=native, program_order=[str(o.Name) for o in group.GetMembers()])
        final.update(exports=exports, source_binding_sha256=p['binding_sha256'],
            native_name_policy='uppercase only; original source plan retained and freshly replayed')
        finals.append(final)
    return finals


def snapshot(part, session, nx, uf, core, *, allow_unavailable_cam=False):
    """Part-wide UF inventory includes temporary objects and all statuses.

    Unknown UF inventory support rejects before mutation. Opening builders just
    to inspect unrelated ops is avoided (some builders mark a part modified).
    """
    objects = []; ownership=[]; tag = 0; seen = set()
    while True:
        tag = int(uf.Obj.CycleAll(part.Tag, tag))
        if not tag: break
        require(tag not in seen, 'UF object inventory did not advance'); seen.add(tag)
        objects.append([tag, *map(int, uf.Obj.AskTypeAndSubtype(tag))])
        ownership.append([tag,int(uf.Obj.AskOwningPart(tag)),int(uf.Obj.AskStatus(tag))])
    operations = []; groups = []
    cam_inventory=dict(status='read',collections_read=True,session_initialized=None,diagnostics=[])
    try:
        # A loaded part can expose CAMSetup.Tag while CAM collections throw
        # "no CAM session". Read-only planning must not create a CAM session
        # merely to inspect unrelated operations, or infer empty CAM from it.
        if allow_unavailable_cam:
            cam_inventory['session_initialized']=bool(session.IsCamSessionInitialized())
        if allow_unavailable_cam and not cam_inventory['session_initialized']:
            cam_inventory.update(status='unavailable_no_cam_session',collections_read=False,
                diagnostics=[dict(code='CAM_SESSION_NOT_INITIALIZED',
                    message='CAM collections not read; source plan remains reviewable; no CAM session created')])
        else:
            try: setup = part.CAMSetup
            except nx.NXException:
                if allow_unavailable_cam:raise
                setup = None
            if setup is None or not int(setup.Tag):cam_inventory['status']='no_setup'
            else:
                for op in setup.CAMOperationCollection:
                    operations.append(dict(tag=int(op.Tag), name=str(op.Name), path=core._core._raw_path_record(op),
                        parents=[int(op.GetParent(v).Tag) for v in (nx.CAM.CAMSetup.View.ProgramOrder,
                            nx.CAM.CAMSetup.View.MachineTool, nx.CAM.CAMSetup.View.MachineMethod, nx.CAM.CAMSetup.View.Geometry)]))
                for group in setup.CAMGroupCollection:
                    groups.append(dict(tag=int(group.Tag), name=str(group.Name), members=[int(x.Tag) for x in group.GetMembers()]))
    except Exception as exc:
        if not allow_unavailable_cam:raise
        operations=[];groups=[]
        cam_inventory.update(status='unavailable',collections_read=False,
            diagnostics=[dict(code='CAM_BINDING_SNAPSHOT_UNAVAILABLE',type=type(exc).__name__,message=str(exc))])
    return dict(part_tag=int(part.Tag), stored_objects=sorted(objects),object_ownership_status=sorted(ownership),
        cam_inventory=cam_inventory,
        operations=sorted(operations, key=lambda x:x['tag']),
        groups=sorted(groups, key=lambda x:x['tag']), features=sorted(int(x.Tag) for x in part.Features),
        planes=sorted(int(x.Tag) for x in part.Planes),
        protected_state=dict(work=int(session.Parts.Work.Tag), display=int(session.Parts.Display.Tag),
            parts=sorted([int(p.Tag), str(p.FullPath), bool(p.IsModified)] for p in session.Parts)))


def assert_restored(before, after):
    require(before == after, 'Whole-job rollback left changed native objects, prior paths/parents, or part state')
    checked=['stored_objects','object_ownership_status','operations','groups','features','planes','protected_state']
    cam=before.get('cam_inventory')
    if cam is not None:
        checked.append('cam_inventory')
        if not cam['collections_read']:checked=[k for k in checked if k not in ('operations','groups')]
    return dict(ok=True,exact_prior_state=True,checked=checked,
        native_cam_collections_verified=cam['collections_read'] if cam is not None else None)


def bounded_request(config):
    return (isinstance(config,dict) and config.get('automatic') is True and
        (config.get('hole_strategy_profile')==PROFILE or config.get('automatic_hole_method')=='thread_mill' or
         config.get('frame_strategy_profile')=='ms_frame_source_1c9590_v1'))


def rollback_transaction(transaction, part, core):
    nx,session,uf=transaction['native'];transaction['undo_attempted']=True
    session.UndoToMark(transaction['mark'],None)
    session.DeleteUndoMark(transaction['mark'],None)
    kwargs={'allow_unavailable_cam':True} if transaction.get('allow_unavailable_cam') else {}
    after=snapshot(part,session,nx,uf,core,**kwargs)
    transaction['after']=after
    return assert_restored(transaction['before'],after)


def execute_with_plan_undo(part, config, core):
    """The job mark precedes FIRST plan, including lazy native matrix creation."""
    transaction=None
    try:
        nx,session,uf=core._core._nx()
        before=snapshot(part,session,nx,uf,core)
        hashes=source_hashes()
        mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'Independent CAM including fresh plan')
        transaction=dict(native=(nx,session,uf),before=before,mark=mark,undo_attempted=False,source_hashes=hashes)
        result=core._generate_impl(part,config,_transaction=transaction)
        empty_queue=result.get('queue_edit_empty_verification',{}).get('no_cam_creation') is True
        if (not result['ok'] or empty_queue) and not transaction['undo_attempted']:
            result['hole_sequence_rollback']=rollback_transaction(transaction,part,core)
            result.update(rolled_back=True,diagnostic_tags_stale=True)
            if empty_queue:result['queue_edit_readonly_verified']=True
        result['transaction_includes_first_plan']=True
        result['transaction_prior_state']=before
        if transaction.get('after') is not None:result['transaction_after_rollback']=transaction['after']
        return result
    except BaseException as exc:
        result=core._reply('generate',ok=False,status='failed',rolled_back=False,created=[],readback=[])
        core._core._failure(result,exc);release_failed_frames(exc)
        if transaction is not None and not transaction['undo_attempted']:
            try:
                result['hole_sequence_rollback']=rollback_transaction(transaction,part,core)
                result['rolled_back']=True
            except Exception as undo:
                result['status']='failed_state_unknown';result['errors'].append(dict(type='RollbackFailed',message=str(undo)))
        elif transaction is not None:
            result['status']='failed_state_unknown'
        return result


def readonly_plan(part,config,core):
    """Standalone native plan may allocate UF temporary objects: Undo all of it.

    No UF55 filtering or assumed harmless cache; compare the complete inventory.
    Returned geometry uses real face/edge IDs, never the temporary matrix tag.
    """
    try:
        nx,session,uf=core._core._nx()
        before=snapshot(part,session,nx,uf,core,allow_unavailable_cam=True)
        transaction=dict(native=(nx,session,uf),before=before,allow_unavailable_cam=True,
            mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'Read-only bounded CAM plan'),undo_attempted=False)
    except Exception as exc:
        result=core._reply('plan',ok=False,status='failed_readonly_preflight',config=copy.deepcopy(config),
            stage='readonly_snapshot',planning_read_only_verified=False)
        core._core._failure(result,exc)
        return result
    result=None
    try:
        result=core._plan_dispatch(part,config)
    except BaseException as exc:
        result=core._reply('plan',ok=False,status='failed');core._core._failure(result,exc);release_failed_frames(exc)
    result['planning_context']=dict(cam_inventory=copy.deepcopy(before.get('cam_inventory')),
        cam_session_creation_requested=False,native_binding_verified=False)
    try:
        result['planning_rollback']=rollback_transaction(transaction,part,core)
        result['planning_read_only_verified']=True
    except Exception as exc:
        result.update(ok=False,status='failed_state_unknown',planning_read_only_verified=False)
        core._core._failure(result,exc)
    return result


def release_failed_frames(exc):
    """After recording text diagnostics, release finished builder-frame locals.

    Destroy remains mandatory in each owner. This only prevents an exception
    traceback retaining child wrappers across outer Undo; it is not a claim
    about the cause of the earlier native Close failure.
    """
    import traceback
    seen=set();pending=[exc]
    while pending:
        current=pending.pop()
        if current is None or id(current) in seen:continue
        seen.add(id(current));traceback.clear_frames(current.__traceback__)
        pending.extend([current.__cause__,current.__context__])


def persisted_readback(part, result, spec, op, *, core):
    """Read an already-open saved chain using fresh tags; never Close or generate.

    Match one current hole by physical geometry, then reparse source rows/tools.
    Old native tags and old plan owner hashes are never transplanted to the new
    session. This parameter audit alone is not a new CLSF/gouge certificate.
    """
    import NXOpen as nx
    import xc_native_features
    import xc_feature_recognition
    assert_sources(result)
    old=prepared_for(result,spec);target=old['entry_plan']['geometry']
    captured=core.analyze(part);require(captured['ok'],'Persistence geometry analysis failed')
    a=captured['analysis'];body=next(b for b in part.Bodies if int(b.Tag)==a['body_tag'])
    xc_native_features.enrich(body,a);graph=xc_feature_recognition.recognize_extended(a)
    def same(h):
        return (h['termination']=='through' and len(h['segments'])==1 and
            all(math.isclose(x,y,rel_tol=0.,abs_tol=1.e-7) for x,y in zip(
                [h['segments'][0]['diameter'],h['depth'],*h['center']],
                [target['diameter_mm'],target['depth_mm'],*target['center_mm']])))
    indexes=[i for i,h in enumerate(a['holes'],1) if same(h)]
    require(len(indexes)==1,'Persisted geometry must match one real current through hole')
    feature=next(f for f in graph['features'] if f.get('hole_index')==indexes[0])
    args,_=request(part,a,graph,feature,result.get('process_config'),scope_id=old['scope']['id']);fresh=binding.plan(**args)
    require(fresh['ready'],'Persisted chain no longer source/geometry qualified')
    require(fresh['source_row_ids']==old['source_row_ids'],'Persisted source rows changed')
    index=spec['entry_index'];source=fresh['specs'][index]['auto_tool']['source_id']
    require(source==spec['auto_tool']['source_id'],'Persisted original tool identity changed')
    require(str(op.Name)==spec['name'],'Persisted operation name differs')
    group=op.GetParent(nx.CAM.CAMSetup.View.ProgramOrder)
    require([str(x.Name) for x in group.GetMembers()]==[s['name'].upper() for s in old['specs']],
        'Persisted complete source program order differs')
    tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
    face=next(f for f in body.GetFaces() if int(f.Tag)==fresh['entry_plan']['geometry']['face_tag'])
    rb=entry.readback(fresh['entry_plan'],index,part=part,operation=op,tool=tool,face=face)
    stable={k:copy.deepcopy(rb[k]) for k in ('index','name','feature_type','drive','offset','model_depth',
        'cycle','motion','predefined','spindle','feed','feed_unit','top','bottom','peck')}
    if 'native_hole_depth_mm' in rb:stable['native_hole_depth_mm']=rb['native_hole_depth_mm']
    stable.update(source_id=source,source_row_id=spec['source_row_id'],
        tool={k:rb['tool'][k] for k in ('name','source_id','uf_type','uf_values','profile')},
        program_order=[str(x.Name) for x in group.GetMembers()], fresh_owner_and_through_geometry=True,
        clsf_revalidated=False,native_gouge_revalidated=False)
    return stable
