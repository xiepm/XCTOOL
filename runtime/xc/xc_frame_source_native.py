"""Core adapter for explicitly selected complete source-frame programs.

Source matching and raw rows stay in xc_frame_source_program. This adapter
never supplies a BODY fallback or drops a row. NX is imported only by the core.
"""
import copy
import hashlib
import importlib
import sys
from pathlib import Path

import xc_frame_source_program as program
import xc_feature_recognition as recognition
import xc_assembly_binding as assembly
import xc_queue_edit as queue_edit

PROFILE=program.PROFILE
CHAMFER_CONTRACT='xc.frame_source.chamfer501.v1'
VERSION='0.1.1-contract-replay'
CONTRACT_SCHEMA='xc.frame_source.contract.v1'
EXECUTION_HOOKS=('configure','readback','create_tool','binding','verify_clsf')
SOURCE_MODULES=('complex_cam.py','xc_auto_plan.py','api_entry.py','xc_frame_source_native.py',
    'xc_frame_source_program.py','xc_frame_source_fields.py','xc_frame_source_matching.py',
    'xc_frame_source_metrics.py','xc_source_child.py','xc_frame_chamfer.py','xc_auto_strategy.py',
    'xc_strategy_fields.py','xc_template_routes.py','xc_ms_strategy.py','xc_auto_tools.py',
    'ms_tool_library_reader.py','xc_queue_edit.py','xc_hole_sequence_native.py',
    'xc_feature_recognition.py','xc_native_features.py','xc_source_edge_geometry.py',
    'xc_part_process_config.py','xc_source_chain_geometry.py','xc_part_source_native.py')


def validate_zero_auto_blank(blank_type,offsets):
    """Preserve NX's measured offsets, allowing only1e-12 mm roundoff.

    Failed native357 read -3.55e-15/-1.78e-15 after requesting six zeros;
    the same values survived Save/Close/Open. This is a readback tolerance,
    not a request to alter the blank or admit a nonzero stock allowance.
    """
    import math
    values=list(offsets)
    if str(blank_type)!='3' or len(values)!=6 or not all(
            type(v) in (int,float) and math.isfinite(v) and abs(v)<=1e-12 for v in values):
        raise ValueError('SOURCE_FRAME_CONTEXT_BLANK')
    return dict(type=str(blank_type),offsets=values,absolute_tolerance_mm=1e-12,matches_zero=True)


def _source_hashes():
    root=Path(__file__).resolve().parent
    return {name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in SOURCE_MODULES}


def _planning_config(config):
    value=copy.deepcopy(config);value.pop('execute',None)
    if value.get('queue_edit') is None:value.pop('queue_edit',None)
    return value


def _operation_identity(spec):
    # Native readback/generation receipts and resolved template values may be
    # added later. The original row, tool, template and geometry may not change.
    keys=('name','kind','template','subtype','face_tags','auto_tool','part_body_tag',
        'automatic_feature_id','template_source','frame_source_step','frame_source_order')
    return {key:copy.deepcopy(spec[key]) for key in keys if key in spec}


def _contract_data(result,hashes):
    intents=copy.deepcopy(result.get('frame_source_operation_intents',[]))
    adaptations=copy.deepcopy(result.get('frame_source_adaptations',[]))
    original_adaptations=copy.deepcopy(result.get('frame_source_original_adaptations'))
    # Native-only observations are deliberately not planning inputs. They are
    # never used to select edges, change eligibility or resolve an execution gap.
    # Pure replay and queue fingerprints must not depend on whether NX is loaded.
    for rows in (adaptations,original_adaptations or []):
        for item in rows:
            item['adapted'].get('candidate',{}).pop('native_edge_diagnostic',None)
    for spec in intents:
        if 'auto_config' in spec:spec['auto_config']=_planning_config(spec['auto_config'])
    for item in adaptations:
        spec=item['adapted'].get('spec')
        if isinstance(spec,dict) and 'auto_config' in spec:spec['auto_config']=_planning_config(spec['auto_config'])
    return dict(schema=CONTRACT_SCHEMA,profile=PROFILE,config=_planning_config(result['config']),
        program_sha256=result['frame_source_program']['program_sha256'],source_modules=hashes,
        adaptations=adaptations,operation_intents=intents,
        execution=copy.deepcopy(result['frame_source_execution']),
        queue_edit_applied=copy.deepcopy(result.get('queue_edit_applied')),
        original_program_sha256=result.get('frame_source_original_program',{}).get('program_sha256'),
        original_adaptations=original_adaptations,
        operation_identities=[_operation_identity(spec) for spec in result['operations']])


def _seal(result):
    # Raw observations remain reviewable, separate from stable identity inputs.
    result['frame_source_analysis_evidence']=program.analysis_evidence(result['analysis'])
    data=_contract_data(result,_source_hashes())
    result['frame_source_contract_sha256']=program.digest(data)
    result['frame_source_contract']=dict(data,sha256=result['frame_source_contract_sha256'])
    result['queue_edit_base']=queue_edit.for_plan(result)
    return result


def _assert_contract(result):
    contract=copy.deepcopy(result['frame_source_contract']);expected=contract.pop('sha256')
    program.assert_sealed(result['frame_source_program'])
    if result.get('frame_source_original_program'):program.assert_sealed(result['frame_source_original_program'])
    if (result.get('frame_source_analysis_evidence')!=program.analysis_evidence(result['analysis']) or
            program.analysis_digest(result['analysis'])!=result['frame_source_program']['analysis_sha256']):
        raise ValueError('Source-frame analysis evidence changed')
    if (program.digest(contract)!=expected or result.get('frame_source_contract_sha256')!=expected or
            _contract_data(result,_source_hashes())!=contract or result.get('queue_edit_base')!=queue_edit.for_plan(result)):
        raise ValueError('Source-frame contract changed: rows, tools, adapters, scope, intent or modules')
    return contract


def validate_config(c):
    profile=c.get('frame_strategy_profile');source=c.get('frame_source')
    if c.get('queue_edit') is not None:
        if profile!=PROFILE:raise ValueError('QUEUE_EDIT_SOURCEFRAME_ONLY')
        c['queue_edit']=queue_edit.validate_request(c['queue_edit'])
    if profile is None:
        if source is not None:raise ValueError('frame_source requires explicit frame_strategy_profile')
        return
    if profile!=PROFILE:raise ValueError('Unknown frame_strategy_profile')
    if (not c['automatic'] or c['template_profile']!='ms_frame_v1' or 'holes' in c['operations'] or
            c['hole_strategy_profile'] is not None or c['process_selection'] is not None or
            c['tap'] is not None or c['thread_mill'] is not None or c['face_policy'] is not None):
        raise ValueError('Source-frame profile requires automatic ms_frame_v1, frame-only scope and no mixed source/intent/policy route')
    if c['stock_top']!=0:raise ValueError('Source-frame current adapter requires zero independent top stock')
    if isinstance(source,dict) and set(source)=={'selection_contract'}:
        import xc_part_process_config as selected_config
        selected_config.for_plan(source['selection_contract'],'frame')
        c['frame_source']=copy.deepcopy(source)
    else:
        c['frame_source']=program.validate_request(source)


def chamfer():
    try:module=importlib.import_module('xc_frame_chamfer')
    except ModuleNotFoundError as exc:
        if exc.name!='xc_frame_chamfer':raise
        return None
    if getattr(module,'SOURCE_FRAME_CONTRACT',None)!=CHAMFER_CONTRACT:return None
    return module


def _features(graph):
    return [f for f in graph['features'] if f.get('family') is not None and not f['id'].startswith('H_')]


def _contour_spec(step,c,analysis,core,index):
    tool=copy.deepcopy(step['tool']);kind={301:'rough',303:'steep_finish'}[step['process_type']]
    # Use the caller's already-bound planner, not a reverse runtime import.
    lc=core._automatic._local_config(c,tool,kind,index)
    lc.pop('frame_strategy_profile',None);lc.pop('frame_source',None)
    lc['template_profile']='ms_frame_v1'
    scope=step['geometry_scope']
    spec=dict(part_body_tag=analysis['body_tag'],stock=None,stepdown=None,accessibility_proven=False)
    # The source program is not synthesized by the independent manual planner.
    # Values below are previews of proven consumers. Native UF270 and remaining
    # template controls still need their own binding, and cannot use UI defaults.
    preview=step.get('field_preview',{}).get('fields',{})
    for key in ('spindle_rpm','cut_feed','depth_per_cut'):
        if preview.get(key,{}).get('action')=='write':lc[key]=preview[key]['value']
    if preview.get('depth_per_cut',{}).get('action')=='write':spec['stepdown']=lc['depth_per_cut']
    for key in ('side_stock','floor_stock'):
        if preview.get(key,{}).get('action')=='write':spec['source_'+key]=preview[key]['value']
    spec['stock']=spec.get('source_side_stock')
    # Both source301 and303 collect each descriptor's seed before its sides.
    # Original case20 readback confirms 5 faces for each slot and 10 after
    # merging the two 303 side operations. "steep_finish" must not drop floors.
    selected=scope['seed_face_tags']+scope['side_face_tags']
    spec.update(name=c['name_prefix'][:13]+'_SRC_%03d'%index,kind=kind,
        template=core._templates.TYPE,subtype=step['template']['subtype'],
        template_source=core._templates.evidence(),face_tags=sorted(set(selected)),
        auto_tool=tool,auto_config=lc,automatic_feature_id=scope['feature_id'],
        frame_source_step=copy.deepcopy(step),frame_source_order=step['order'],
        parameter_policy='exact source named tool and ordered row; source301/303 consumer; bounded regional native geometry adapter',
        original_semantics_complete=False)
    return spec


def _native_part_module(part):
    """No import or session lookup for offline inputs or duck-typed stand-ins."""
    nx=sys.modules.get('NXOpen')
    cls=getattr(nx,'Part',None)
    return nx if isinstance(cls,type) and issubclass(type(part),cls) else None


def _attach_native_edge_diagnostics(result,part,analysis):
    rows=result.get('frame_source_adaptations',[])
    nx=_native_part_module(part)
    if not rows or nx is None:return result
    for item in rows:
        candidate=item['adapted'].get('candidate')
        if not isinstance(candidate,dict):continue
        note=dict(schema='xc.source501.native_edge_diagnostic.v1',status='query_failed',
            reader='xc_source_edge_geometry.capture_descriptor_edges',candidate_only=True,
            used_for_execution=False,chain_order_verified=False,source_side_faces_equivalent=False,
            cam_created=False,simulation_called=False,reader_called=False,result=None,errors=[])
        try:
            scope=candidate['geometry_scope'];sides=scope['side_face_tags']
            if (int(part.Tag)!=analysis['part_tag'] or scope['part_tag']!=analysis['part_tag'] or
                    scope['body_tag']!=analysis['body_tag'] or scope['analysis_sha256']!=program.analysis_digest(analysis)):
                raise ValueError('SOURCE501_DIAGNOSTIC_OWNER_OR_ANALYSIS_CHANGED')
            if nx.Session.GetSession().Parts.Work!=part:raise ValueError('SOURCE501_DIAGNOSTIC_NOT_WORK_PART')
            body_type=getattr(nx,'Body',None)
            if not isinstance(body_type,type):raise ValueError('SOURCE501_NATIVE_BODY_TYPE_UNAVAILABLE')
            bodies=[b for b in part.Bodies if issubclass(type(b),body_type) and int(b.Tag)==scope['body_tag']]
            if len(bodies)!=1 or bodies[0].OwningPart!=part or bodies[0].IsOccurrence:
                raise ValueError('SOURCE501_DIAGNOSTIC_BODY_OWNER_CHANGED')
            if (not isinstance(sides,list) or not sides or any(type(t) is not int or t<=0 for t in sides)
                    or len(set(sides))!=len(sides)):
                raise ValueError('SOURCE501_DIAGNOSTIC_SIDE_SCOPE_REQUIRED')
            reader=importlib.import_module('xc_source_edge_geometry')
            note['reader_called']=True
            captured=reader.capture_descriptor_edges(part,bodies[0],list(sides))
            if (captured.get('schema')!='xc.source501.edge_candidates.v1' or
                    captured.get('part_tag')!=scope['part_tag'] or captured.get('body_tag')!=scope['body_tag'] or
                    captured.get('side_face_tags')!=sorted(sides)):
                raise ValueError('SOURCE501_DIAGNOSTIC_CAPTURE_SCOPE_CHANGED')
            for flag in ('chain_order_verified','source_side_faces_equivalent','cam_created','simulation_called'):
                if captured.get(flag) is not False:raise ValueError('SOURCE501_DIAGNOSTIC_UNQUALIFIED_FLAG_'+flag)
            note.update(status='queried_candidates',result=copy.deepcopy(captured),
                capture_sha256=program.digest(captured))
        except Exception as exc:
            note['errors'].append(dict(type=type(exc).__name__,message=str(exc)))
        note['diagnostic_sha256']=program.digest(note)
        candidate['native_edge_diagnostic']=note
    return result


def plan(part,c,analysis,graph,core):
    result=_plan_queue(part,c,analysis,graph,core)
    return _attach_native_edge_diagnostics(result,part,analysis)


def _plan_queue(part,c,analysis,graph,core):
    """Replay each explicit single-feature edit against its fresh previous plan."""
    validate_config(c)
    edit=c.get('queue_edit')
    if edit is None:return _plan_unedited(part,c,analysis,graph,core)
    previous_config=copy.deepcopy(c)
    if edit['previous'] is None:previous_config.pop('queue_edit',None)
    else:previous_config['queue_edit']=edit['previous']
    previous=_plan_queue(part,previous_config,analysis,graph,core)
    if 'queue_edit_base' not in previous:raise ValueError('QUEUE_EDIT_NO_SOURCE_PLAN')
    receipt=queue_edit.apply_to_fresh(previous,edit)
    if receipt['empty_queue']:
        result=copy.deepcopy(previous)
        # This is an explicit edited queue, not a claim that the original
        # matcher returned no rows. Original source program remains below.
        empty=copy.deepcopy(previous['frame_source_program'])
        previous_program_sha256=empty.pop('program_sha256')
        empty.update(steps=[],frontiers=[],input_features=[],matches=[],executable_steps=[],errors=[],
            ready=False,source_bound=False,status='empty_by_explicit_queue_edit',
            queue_edit_origin=dict(previous_program_sha256=previous_program_sha256,
                request_sha256=queue_edit.digest(edit),action='clear_last_feature_pending_queue'))
        empty['program_sha256']=program.digest(empty)
        result['frame_source_program']=empty
        result.update(ok=True,status='empty_queue',operations=[],unsupported=[],errors=[],
            scope_complete=False,frame_source_operation_intents=[],frame_source_adaptations=[],
            automatic_strategy_matches={},automatic_tool_decisions=[],automatic_strategy_applications=[],
            frame_source_execution=dict(ready=False,status='empty_queue',ordered_step_ids=[],ordered_names=[],
                native_verified=False,original_semantics_complete=False))
    else:
        active_graph=copy.deepcopy(graph)
        active_graph['features']=[f for f in graph['features'] if f['id'] in receipt['retained_feature_ids']]
        clean_config=copy.deepcopy(c);clean_config.pop('queue_edit',None)
        result=_plan_unedited(part,clean_config,analysis,active_graph,core)
    result['config']=copy.deepcopy(c)
    result['queue_edit_applied']=receipt
    result['frame_source_original_program']=copy.deepcopy(previous.get('frame_source_original_program',previous['frame_source_program']))
    result['frame_source_original_adaptations']=copy.deepcopy(previous.get('frame_source_original_adaptations',previous['frame_source_adaptations']))
    return _seal(result)


def _plan_unedited(part,c,analysis,graph,core):
    validate_config(c)
    result=core._reply('plan',config=copy.deepcopy(c),analysis=analysis,automatic_features=graph,
        operations=[],unsupported=[],hole_plan=[],floor_coverage=[],scope_complete=False,
        process_config=None,hole_sequences=[],automatic_tool_decisions=[],automatic_strategy_applications=[],
        frame_source_adaptations=[])
    features=_features(graph)
    request=c['frame_source']
    sources=(program.load_selected_sources(request['selection_contract'])
        if set(request)=={'selection_contract'} else program.load_sources(request))
    result['process_config']=copy.deepcopy(sources.get('selection_contract'))
    p=program.plan(analysis,features,sources=sources,required_flute_mm=analysis['size'][2])
    result['frame_source_program']=p
    result['automatic_strategy_matches']={m['feature_id']:m for m in p['matches']}
    if not features:
        result.update(ok=True,status='empty_source_features',frame_source_operation_intents=[],
            frame_source_execution=dict(ready=False,status='no_frame_features',ordered_step_ids=[],ordered_names=[],
                native_verified=False,original_semantics_complete=False))
        return _seal(result)
    errors=[e for e in p['errors'] if 'row_id' not in e];specs=[];module=chamfer()
    for index,step in enumerate(p['steps'],1):
        result['automatic_tool_decisions'].append(copy.deepcopy(step['tool_selection']))
        if step['process_type']==501 and module is not None:
            adapted=module.plan_row(copy.deepcopy(step),config=copy.deepcopy(c),geometry=copy.deepcopy(analysis))
            # The complete backend candidate is reviewable even while its
            # boundary/transform or other native consumption remains unknown.
            result['frame_source_adaptations'].append(dict(step_id=step['id'],row_id=step['row_id'],
                order=step['order'],source=copy.deepcopy(step['source']),backend='xc_frame_chamfer',
                adapted=copy.deepcopy(adapted)))
            required_source_errors=list(step['tool_selection']['errors'])
            required_source_errors.extend(e for e in step['errors'] if e in (
                'SOURCE_CHILD_SELECTION_NOT_READY','FRAME_CALLER_UNPROVEN',
                'SOURCE_TEMPLATE_NOT_BOUND','SOURCE_REFERENCE_TOOL_CONSUMER_NOT_BOUND'))
            errors.extend(dict(row_id=step['row_id'],code=e) for e in required_source_errors)
            if adapted.get('ready') is not True:
                errors.append(dict(row_id=step['row_id'],code='SOURCE501_NOT_READY',details=adapted.get('errors')));continue
            if required_source_errors:continue
            missing=[name for name in EXECUTION_HOOKS if not callable(getattr(module,name,None))]
            if missing:
                errors.append(dict(row_id=step['row_id'],code='SOURCE501_EXECUTION_HOOKS_NOT_BOUND',missing=missing));continue
            spec=adapted.get('spec')
            if not isinstance(spec,dict) or spec.get('kind')!='frame_source_chamfer':
                raise ValueError('501 backend must return its dedicated source kind')
            spec=copy.deepcopy(spec)
            if spec.get('auto_tool',{}).get('source_id',spec.get('auto_tool',{}).get('id'))!=step['tool']['id']:
                raise ValueError('501 backend changed the source tool identity')
            if spec['auto_tool'].get('dimensions_mm')!=step['tool']['dimensions_mm']:
                raise ValueError('501 backend changed original tool dimensions')
            spec['auto_tool']['selected_id']=step['tool']['id']
            for key in ('frame_strategy_profile','frame_source'):spec['auto_config'].pop(key,None)
            spec.update(frame_source_step=copy.deepcopy(step),frame_source_order=step['order'])
            specs.append(spec)
        elif not step['ready']:
            errors.extend(dict(row_id=step['row_id'],code=code) for code in step['errors'])
        else:
            specs.append(_contour_spec(step,c,analysis,core,index))
            errors.append(dict(row_id=step['row_id'],code='SOURCE_CONTOUR_TEMPLATE_BINDING_PENDING',
                detail='Preserve source template cut pattern/level/reference controls; independent contour setters are not source equivalence'))
    result['frame_source_operation_intents']=copy.deepcopy(specs)
    # No executable subset: retain the complete program and every diagnostic.
    if errors or len(specs)!=len(p['steps']):
        result.update(status='unsupported_source_frame',unsupported=errors,operations=[],
            frame_source_execution=dict(ready=False,status='source_contract_pending',errors=copy.deepcopy(errors),
                native_verified=False,original_semantics_complete=False))
        return _seal(result)
    by_id={s['frame_source_step']['id']:s for s in specs}
    if len({s['name'] for s in specs})!=len(specs):raise ValueError('Duplicate source operation name')
    result['operations']=[by_id[r['item']['step_id']] for batch in p['frontiers'] for r in batch]
    result['frame_source_execution']=dict(ready=True,ordered_step_ids=[s['frame_source_step']['id'] for s in result['operations']],
        ordered_names=[s['name'] for s in result['operations']],program_sha256=p['program_sha256'],
        native_verified=False,original_semantics_complete=False)
    assembly.attach_plan(result,c)
    result.update(ok=True,status='planned_source_frame',scope_complete=True,geometry_supported=True,
        mcs=dict(origin=[analysis['bounds'][0],analysis['bounds'][1],analysis['bounds'][5]],
            x_axis=[1.,0.,0.],y_axis=[0.,1.,0.],tool_axis=[0.,0.,1.]))
    return _seal(result)


def replay(result,analysis,graph,core=None):
    """Replan all source rows and adapters, not only the upstream matcher receipt."""
    contract=_assert_contract(result)
    if core is None:core=importlib.import_module('complex_cam')
    fresh=plan(None,core._config(contract['config']),analysis,graph,core)
    if fresh.get('frame_source_contract')!=result['frame_source_contract']:
        raise ValueError('Source-frame contract changed on fresh source/geometry/adapter replay')
    return dict(ok=True,program_sha256=contract['program_sha256'],
        contract_sha256=result['frame_source_contract_sha256'],source_and_geometry_replayed=True,
        adapters_replayed=True,execution_gate_replayed=True)


def require_backend(spec):
    step=spec.get('frame_source_step',{})
    if step.get('process_type')!=501:
        raise ValueError('SOURCE_CONTOUR_TEMPLATE_BINDING_PENDING: no independent contour fallback')
    module=chamfer()
    if module is None or any(not callable(getattr(module,name,None)) for name in EXECUTION_HOOKS):
        raise ValueError('SOURCE501_EXECUTION_HOOKS_NOT_BOUND')
    if spec['kind']!='frame_source_chamfer' or step['template']['nx_type']!='NXOpen.CAM.PlanarMilling':
        raise ValueError('Source501 native dispatch/class changed')
    return module


def require_executable(result):
    """Precontext gate; source/adapter review envelopes cannot create native CAM."""
    _assert_contract(result)
    if result['frame_source_execution'].get('ready') is not True or not result['operations']:
        raise ValueError('Source-frame execution chain is not connected')
    expected=[row['item']['step_id'] for batch in result['frame_source_program']['frontiers'] for row in batch]
    if [s['frame_source_step']['id'] for s in result['operations']]!=expected:
        raise ValueError('Source-frame rows/order changed or a row was omitted')
    for spec in result['operations']:require_backend(spec)


def require_empty_queue(result):
    _assert_contract(result)
    receipt=result.get('queue_edit_applied',{})
    if (result.get('status')!='empty_queue' or receipt.get('empty_queue') is not True or
            receipt.get('retained_feature_ids')!=[] or receipt.get('existing_cam_deleted') is not False or result['operations']):
        raise ValueError('QUEUE_EDIT_EMPTY_STATE_NOT_PROVEN')
    return dict(ok=True,contract_sha256=result['frame_source_contract_sha256'],
        plan_fingerprint=result['queue_edit_base']['plan_fingerprint'],existing_cam_deleted=False,
        no_cam_creation=True)


def configure(b,spec,selected_faces,part,nx,c,clearance,op,fresh_tags,core):
    return require_backend(spec).configure(b,spec,selected_faces,part,nx,c,clearance,op,fresh_tags,core)


def readback(b,spec,body,nx,c,clearance_origin,core):
    return require_backend(spec).readback(b,spec,body,nx,c,clearance_origin,core)


def prepare(spec,op,nx,uf,core):
    step=spec.get('frame_source_step')
    if step is None:return
    if step['process_type']==501:return
    expected={301:'CavityMilling',303:'ZLevelMilling'}[step['process_type']]
    core._assert_equal(type(op).__name__,expected,'source native operation class')
    mode=dict(operation_type=0x104 if step['process_type']==301 else 0x107,
        source=dict(operation_tag=int(op.Tag),native_class=type(op).__name__,template=spec['template'],subtype=spec['subtype']))
    if step['process_type']==301:mode['stepover_type']=int(uf.Param.AskIntValue(op.Tag,270))
    resolved=program.resolve_fields(step,native_mode=mode)
    spec['resolved_strategy_fields']=resolved
    if not resolved['ok']:raise core.Unsupported('Source frame fields rejected: '+str(resolved['errors']))
    actual={w['field']:w for w in resolved['writes']}
    # Until a template-preserve native capture is bound, never substitute current
    # UI values for a source sentinel that requested preservation.
    if not {'spindle_rpm','cut_feed','depth_per_cut','side_stock','floor_stock'}<=set(actual):
        raise core.Unsupported('Source preservation requires fresh template-value binding')
    c=spec['auto_config']
    for key in ('spindle_rpm','cut_feed','depth_per_cut'):c[key]=actual[key]['value']
    spec['stepdown']=c['depth_per_cut'];c['finish_stepdown']=spec['stepdown']
    if spec['stepdown']>c['flute_length']:raise core.Unsupported('Source depth exceeds actual flute length')
    spec['source_side_stock']=actual['side_stock']['value'];spec['source_floor_stock']=actual['floor_stock']['value']
    if 'stepover' in actual:spec['source_native_stepover']=actual['stepover']
    elif step['process_type']==301:raise core.Unsupported('Source301 template-step preservation not bound')
    else:spec['source_stepover_consumed']=False
    core._config(c)


def check_program_order(result,operations,nx):
    expected=result['frame_source_execution']['ordered_names']
    if [str(o.Name) for o in operations]!=expected:raise ValueError('Source operation order changed')
    parents=[o.GetParent(nx.CAM.CAMSetup.View.ProgramOrder) for o in operations]
    if len({int(p.Tag) for p in parents})!=1:raise ValueError('Source operations split across unexpected programs')
    if [str(o.Name) for o in parents[0].GetMembers()]!=expected:raise ValueError('Native program order differs from source frontier')
    return dict(ok=True,ordered_names=expected,group_tag=int(parents[0].Tag))


def _clsf_identity(raw,operation_name,tool_name,encoding):
    """Use the native exporter's strict decoder for localized operation names."""
    if encoding not in ('utf-8-sig','mbcs'):
        raise ValueError('Source contour CLSF encoding not bound to export readback')
    lines=[line.strip() for line in raw.decode(encoding).splitlines()]
    headers=[line for line in lines if line.startswith('TOOL PATH/')]
    if headers!=['TOOL PATH/'+operation_name+',TOOL,'+tool_name] or lines.count('END-OF-PATH')!=1:
        raise ValueError('Source contour CLSF operation/tool identity mismatch')
    return dict(encoding=encoding,header=headers[0],unique_operation=True)


def finalize(result,part,operations,nx,core):
    import cam_export
    require_executable(result)
    order=check_program_order(result,operations,nx);receipts=[]
    for op,spec in zip(operations,result['operations']):
        if spec['kind']=='frame_source_chamfer':
            module=chamfer()
            if module is None:raise ValueError('501 backend disappeared')
            proof=module.verify_clsf(part,op,spec,core)
            if proof.get('ok') is not True:raise ValueError('Source501 final CLSF rejected')
            receipts.append(proof);continue
        tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        core._read_auto_tool_binding(op,tool,spec,nx,core._core._nx()[2])
        exported=cam_export.export_clsf(part,[str(op.Name)])
        if exported.get('ok') is not True:raise ValueError('Unique source contour export failed')
        raw=Path(exported['path']).read_bytes()
        identity=_clsf_identity(raw,str(op.Name),str(tool.Name),
            exported.get('clsf_readback',{}).get('encoding','utf-8-sig'))
        receipts.append(dict(ok=True,operation=str(op.Name),source_row_id=spec['frame_source_step']['row_id'],
            export=exported,sha256=hashlib.sha256(raw).hexdigest(),
            clsf_identity=identity,
            scope='unique CLSF identity only; native path/readback/gouge gates are separate',coverage_verified=False))
    return dict(ok=True,program_order=order,operations=receipts,original_semantics_complete=False)


def compile_group_batch(result,*,existing_snapshot=None):
    """Compile every matched row into the recovered source groups.

    This bounded builder uses an explicit, already prepared CAM context. It
    does not enable the legacy whole-part execution gate, or claim original
    recognition, tool-reuse, blank creation, cancellation or failure semantics.
    """
    _assert_contract(result)
    p=result['frame_source_program'];grouping=p['source_grouping_preview']
    def need(ok,message):
        if not ok:raise ValueError('SOURCE_GROUP_BATCH_'+message)
    if p['status']=='empty_source_features':
        geometry=program.qualify_empty_features(result['analysis'])
        need(result.get('status')=='empty_source_features' and not result.get('queue_edit_applied') and
             not p['input_features'] and not p['steps'] and not p['frontiers'] and not p['errors'] and
             not result['operations'] and grouping['disk_merge_setting_bound'],'EMPTY_SOURCE_FEATURES')
        out=dict(schema='xc.frame_source.group_batch.v1',contract_sha256=result['frame_source_contract_sha256'],
            part_tag=result['analysis']['part_tag'],body_tag=result['analysis']['body_tag'],groups=[],tools={},
            geometric_qualification=geometry,source_row_count=0,operation_count=0,empty_source_features=True,
            whole_part_complete=False,context_creation_verified=False,scope=geometry['policy'])
        if existing_snapshot is not None:out['existing_tools']=copy.deepcopy(existing_snapshot)
        out['sha256']=program.digest(out);return out
    need(p['source_feature_order']['qualified'],'FEATURE_ORDER_UNBOUND')
    geometric_order=program.feature_order_preview(result['analysis'],p['input_features'],require_geometry=True)
    need(geometric_order['qualified'] and bool(geometric_order['keys']),'FRESH_RECTANGULAR_GEOMETRY')
    need(not result.get('queue_edit_applied'),'QUEUE_EDIT_UNBOUND')
    need(bool(p['steps']) and grouping['disk_merge_setting_bound'],'SELECTED_MERGE_REQUIRED')
    allowed={'SOURCE_REFERENCE_TOOL_CONSUMER_NOT_BOUND','SOURCE_GEOMETRY_OR_TEMPLATE_PARAMETERS_NOT_BOUND',
             'PROCESS_501_NATIVE_CONSUMER_NOT_BOUND','TOOL_PROFILE_NATIVE_ADAPTER_REQUIRED'}
    need(all(e.get('code') in allowed|{'MULTI_FEATURE_NATIVE_FRONTIER_NOT_BOUND'} for e in p['errors']),'PROGRAM_ERROR')
    by_id={s['id']:s for s in p['steps']};seen=[];groups=[];tools={}
    for batch_index,batch in enumerate(grouping['batches']):
        for group in batch:
            ids=group['member_step_ids'];need(bool(ids) and ids[0]==group['representative_step_id'],'REPRESENTATIVE')
            need(all(i in by_id and i not in seen for i in ids) and len(set(ids))==len(ids),'MEMBERSHIP')
            seen.extend(ids);members=[by_id[i] for i in ids];first=members[0]
            for step in members:
                raw=step['raw_fields'];scope=step['geometry_scope'];kind=step['process_type']
                need(set(step['errors'])<=allowed,'ROW_ERROR')
                need(kind in (301,303,501) and kind==first['process_type'],'PROCESS_TYPE')
                need(scope['feature_kind']=='closed_pocket' and len(scope['seed_face_tags'])==1 and
                     len(scope['side_face_tags'])==4,'RECTANGULAR_SCOPE')
                need(scope['source_metrics'].get('S')==.01 and scope['source_metrics'].get('all_outer_edges_linear') is True,
                     'SOURCE_METRICS')
                need(scope['part_tag']==result['analysis']['part_tag'] and scope['body_tag']==result['analysis']['body_tag'],
                     'OWNER')
                expected={'method_type':'1','area_face_type':'1','floor_face_type':'1','protection_face_type':'0',
                    'boundary_type':'1','trim_boundary_type':'1' if kind==501 else '0','check_body_type':'0',
                    'cut_level_type':'0','entry_point_type':'1','top_offset':'0'}
                need(all(raw[k]==v for k,v in expected.items()),'GEOMETRY_CONTROLS')
                need(kind==501 or raw['bottom_offset']=='0','CONTOUR_OFFSET')
                need(all(raw[k]=='' for k in ('face_color','face_attribute','cutting_parameters','non_cutting_parameters')),
                     'EXTRA_CONTROLS')
                need(step['template']['source']['sha256']=='7879a0d9049da3efd1a699b0e517d930428320a9cf28f9bfefc9a1e7e18c38ce',
                     'TEMPLATE_VERSION')
                selected=step['tool'];need(selected is not None,'MISSING_TOOL')
                codes=[v['value'] for v in selected['original_record']['integers_a']]
                need(codes==([0,1,5] if kind==501 else [101,1,1]),'TOOL_SHAPE')
                need(kind==501 or selected['dimensions_mm']['R']==0.,'TOOL_RADIUS')
                metadata=selected['integer_metadata']['writes']
                need([w['parameter'] for w in metadata]==[1017,1038,1040,1041] and
                     all(type(w['value']) is int and w['value']>0 for w in metadata),'TOOL_METADATA')
                name=selected['name']
                need(name not in tools or tools[name]==selected,'CONFLICTING_TOOL')
                tools[name]=copy.deepcopy(selected)
                if kind==501:
                    need(not raw['reference_tool'],'CHAMFER_REFERENCE')
                    need(chamfer().resolve_fields(raw,step['child'],source=step['source'])['ok'],'CHAMFER_FIELDS')
            groups.append(dict(index=len(groups)+1,batch_index=batch_index,representative_step_id=ids[0],
                member_step_ids=list(ids),member_rows=[s['source']['line'] for s in members],
                process_type=first['process_type'],name=result['config']['name_prefix']+'_SG%03d'%(len(groups)+1),
                step=copy.deepcopy(first),members=copy.deepcopy(members),
                face_tags=list(dict.fromkeys(t for s in members for t in
                    s['geometry_scope']['seed_face_tags']+s['geometry_scope']['side_face_tags']))))
    need(set(seen)==set(by_id) and len(seen)==len(by_id),'ROW_COVERAGE')
    for group in groups:
        ref=group['step']['raw_fields']['reference_tool']
        if ref:
            selected=group['step'].get('reference_tool',{}).get('selected')
            need(ref in tools and selected is not None and selected['source_id']==tools[ref]['source_id'],
                 'REFERENCE_TOOL_NOT_IN_BATCH')
        if group['process_type']==501:
            need(len({s['raw_fields']['bottom_offset'] for s in group['members']})==1,'CHAMFER_MULTI_LEVEL')
            keys={x['feature_id']:x for x in geometric_order['keys']}
            need(len({keys[s['geometry_scope']['feature_id']]['upper_z'] for s in group['members']})==1,
                 'CHAMFER_MULTI_HEIGHT')
    import xc_part_source_native as coordinator
    tools=coordinator.bind_library_tools(tools,existing_snapshot,part_tag=result['analysis']['part_tag'],
        source='1D9E20:1DA150 919F0 ->1DA155 tag;1DA15A skips creation;existing cutter bound')
    out=dict(schema='xc.frame_source.group_batch.v1',contract_sha256=result['frame_source_contract_sha256'],
        part_tag=result['analysis']['part_tag'],body_tag=result['analysis']['body_tag'],
        groups=groups,tools=tools,geometric_qualification=geometric_order,source_row_count=len(seen),operation_count=len(groups),
        whole_part_complete=False,context_creation_verified=False,
        scope='bounded axis-aligned rectangular +Z pockets; explicit existing context; qualified new or existing named tools')
    if existing_snapshot is not None:out['existing_tools']=copy.deepcopy(existing_snapshot)
    out['sha256']=program.digest(out)
    return out


def _append_group_boundary(op,recipe,nx,uf,session):
    """NX2412 documented C ABI; Python wrapper fault recorded in case23/24."""
    import ctypes as C
    class App(C.Structure):
        _fields_=[('has_stock',C.c_int),('stock',C.c_double),('has_tolerances',C.c_int),
            ('tolerances',C.c_double*2),('has_feedrate',C.c_int),('feedrate_unit',C.c_int),
            ('feedrate_value',C.c_double),('has_blank_distance',C.c_int),('blank_distance',C.c_double),
            ('has_tool_position',C.c_int),('tool_position',C.c_int)]
    class Boundary(C.Structure):
        _fields_=[('boundary_type',C.c_int),('plane_type',C.c_int),('origin',C.c_double*3),
            ('matrix',C.c_double*9),('material_side',C.c_int),('ignore_holes',C.c_int),
            ('ignore_islands',C.c_int),('ignore_chamfers',C.c_int),('app_data',C.POINTER(App))]
    if C.sizeof(App)!=80 or C.sizeof(Boundary)!=128 or Boundary.app_data.offset!=120:
        raise ValueError('SOURCE_GROUP_BATCH_BOUNDARY_ABI')
    path=Path(session.GetEnvironmentVariableValue('UGII_BASE_DIR'))/'NXBIN/libufun_cam.dll'
    if hashlib.sha256(path.read_bytes()).hexdigest()!='8d83e0f99c7e16edcaa6c9028dcf7ad1b896c396eb00a835feef598d4e513cd8':
        raise ValueError('SOURCE_GROUP_BATCH_UNQUALIFIED_CAM_LIBRARY')
    dll=C.CDLL(str(path));fn=dll.UF_CAMBND_append_bnd_from_curve
    fn.argtypes=[C.c_uint32,C.c_int,C.c_int,C.POINTER(C.c_uint32),C.POINTER(Boundary),C.POINTER(C.POINTER(App))]
    fn.restype=C.c_int
    b=Boundary()
    for key,value in recipe['boundary_data'].items():
        if key in ('origin','matrix'):getattr(b,key)[:]=value
        else:setattr(b,key,value)
    apps=[]
    for data in recipe['member_app_data']:
        ad=App()
        for key,value in data.items():
            if key=='tolerances':ad.tolerances[:]=value
            else:setattr(ad,key,value)
        apps.append(ad)
    tags=recipe['curve_tags'];pointers=(C.POINTER(App)*len(apps))(*[C.pointer(ad) for ad in apps])
    status=fn(int(op.Tag),recipe['geometry_type'],len(tags),(C.c_uint32*len(tags))(*tags),C.byref(b),pointers)
    if status:raise RuntimeError('UF_CAMBND_append_bnd_from_curve returned '+str(status))


def _validate_group_mcs(record):
    """Absolute identity MCS; original295 also preserves an identity RCS."""
    if (record.get('coordinate_class')!='CartesianCoordinateSystem' or record.get('owned') is not True or
            record.get('origin')!=[0.,0.,0.] or record.get('matrix')!=[1.,0.,0.,0.,1.,0.,0.,0.,1.] or
            type(record.get('rcs_tag')) is not int or record['rcs_tag']<0):
        raise ValueError('SOURCE_GROUP_MCS_UNSUPPORTED_FRAME')
    if record['rcs_tag']:
        rcs=record.get('rcs',{})
        if (rcs.get('coordinate_class')!='CartesianCoordinateSystem' or rcs.get('owned') is not True or
                rcs.get('origin')!=[0.,0.,0.] or rcs.get('matrix')!=[1.,0.,0.,0.,1.,0.,0.,0.,1.]):
            raise ValueError('SOURCE_GROUP_MCS_UNSUPPORTED_FRAME')
    return record


def _group_mcs_binding(part,mcs,nx,uf,core):
    # Read the stored CSYS directly. MillOrientGeomBuilder construction may
    # mark the part modified even with no Commit; it is not a read-only probe.
    if mcs.OwningPart!=part or type(mcs).__name__!='OrientGeometry':
        raise ValueError('SOURCE_GROUP_MCS_OWNER')
    tag=uf.Param.AskTagValue(mcs.Tag,59)
    if not tag:raise ValueError('SOURCE_GROUP_MCS_MISSING_CSYS')
    cs=nx.TaggedObjectManager.GetTaggedObject(tag)
    rec=dict(coordinate_class=type(cs).__name__,owned=cs.OwningPart==part,
        mcs_group_tag=int(mcs.Tag),mcs_tag=int(tag),rcs_tag=int(uf.Param.AskTagValue(mcs.Tag,60)),
        source='UF_PARAM_MCS59/UF_PARAM_RCS60',**core._core._cs_record(cs))
    if rec['rcs_tag']:
        rcs=nx.TaggedObjectManager.GetTaggedObject(rec['rcs_tag'])
        rec['rcs']=dict(coordinate_class=type(rcs).__name__,owned=rcs.OwningPart==part,**core._core._cs_record(rcs))
    return _validate_group_mcs(rec)


def select_reusable_workpiece(candidates,*,mcs_tag,body_tag,blank_offsets):
    """Bounded identity-MCS/zero-offset selection observed in source240/243.

    Names are not identity. Empty geometry, another MCS, other part geometry
    or another blank definition cannot become an implicit reuse candidate.
    """
    def same_blank(row):
        value=row.get('auto_blank')
        if value==dict(type='3',offsets=blank_offsets):return True
        if blank_offsets!=[0.]*6 or not isinstance(value,dict) or set(value)!={'type','offsets'}:return False
        try:validate_zero_auto_blank(value['type'],value['offsets'])
        except (TypeError,ValueError):return False
        return True
    eligible=[r for r in candidates if r['parent_tag']==mcs_tag and
        r['part_entities']==[body_tag] and same_blank(r)]
    if len(eligible)>1:raise ValueError('SOURCE_GROUP_CONTEXT_AMBIGUOUS_WORKPIECE')
    return copy.deepcopy(eligible[0]) if eligible else None


def create_group_context(part,result,*,mcs,blank_offsets,record,existing_snapshot=None):
    """Prepare an explicit zero-offset context before taking the execution plan.

    The MCS and offsets are caller inputs, not a recovered general stock policy.
    Reuse a unique matching workpiece without a builder or new blank. A fresh
    workpiece materializes NX2412's auto-block before the execution replan.
    """
    import NXOpen as nx
    import NXOpen.CAM
    import NXOpen.UF
    core=importlib.import_module('complex_cam');batch=compile_group_batch(result,existing_snapshot=existing_snapshot)
    session=nx.Session.GetSession();uf=nx.UF.UFSession.GetUFSession()
    def need(ok,message):
        if not ok:raise ValueError('SOURCE_GROUP_CONTEXT_'+message)
    need(callable(record),'RECORDER')
    need(session.Parts.Work==part and int(part.Tag)==batch['part_tag'],'WORK_PART')
    need(mcs.OwningPart==part and type(mcs).__name__=='OrientGeometry','MCS_OWNER')
    mcs_binding=_group_mcs_binding(part,mcs,nx,uf,core)
    need(isinstance(blank_offsets,list) and len(blank_offsets)==6 and
         all(type(v) in (int,float) and v==0. for v in blank_offsets),'ZERO_OFFSETS_REQUIRED')
    need(core.plan(part,result['config'])['frame_source_contract']==result['frame_source_contract'],'STALE_PLAN')
    prefix=result['config']['name_prefix'];setup=part.CAMSetup;groups=setup.CAMGroupCollection
    names=[prefix+'_PROGRAM',prefix+'_WORKPIECE']
    need(not any(g.Name in names for g in groups),'NAME_COLLISION')
    import xc_hole_source_native as holes
    holes.validate_tool_names(part,batch['tools'])
    body=next(b for b in part.Bodies if int(b.Tag)==batch['body_tag'])
    candidates=[]
    for g in groups:
        if type(g).__name__!='FeatureGeometry' or g.GetParent()!=mcs:continue
        need(g.OwningPart==part,'EXISTING_WORKPIECE_OWNER')
        _,items=uf.Camgeom.AskItems(g.Tag,nx.UF.Cam.GeomType.PART)
        entities=[int(t) for item in items for t in uf.Camgeom.AskCollectorItems(item)[1]]
        row=dict(tag=int(g.Tag),name=g.Name,parent_tag=int(mcs.Tag),part_entities=entities)
        if entities==[int(body.Tag)]:
            try:
                bt,offsets=uf.Cam.AskAutoBlank(g.Tag);row['auto_blank']=dict(type=str(bt),offsets=list(offsets))
            except nx.NXException as exc:
                #The empty shipped WORKPIECE reports this documented native
                #condition; other read errors must not create a new context.
                if exc.ErrorCode!=1345029:raise
                row['auto_blank_error']=exc.ErrorCode
        candidates.append(row)
    reusable=select_reusable_workpiece(candidates,mcs_tag=int(mcs.Tag),body_tag=int(body.Tag),blank_offsets=list(blank_offsets))
    out=dict(ok=False,events=[],created_groups=[],whole_context_semantics_verified=False,
        input_mcs=int(mcs.Tag),mcs_binding=mcs_binding,input_offsets=list(blank_offsets),replan_required=True,
        workpiece_candidates=candidates,workpiece_reused=reusable is not None,blank_created=False)
    def event(kind,**data):
        out['events'].append(dict(kind=kind,**data));record(copy.deepcopy(out))
    try:
        session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XC source batch context')
        pg=groups.CreateProgram(setup.GetRoot(nx.CAM.CAMSetup.View.ProgramOrder),'mill_planar','PROGRAM',
            nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,names[0])
        out['created_groups'].append(dict(name=pg.Name,tag=int(pg.Tag)));event('program_created')
        if reusable is not None:
            wp=nx.TaggedObjectManager.GetTaggedObject(reusable['tag'])
            setup.SetTemplateStatus([pg],False,False)
            out.update(ok=True,program_tag=int(pg.Tag),workpiece_tag=int(wp.Tag),blank_body_tag=None)
            event('existing_workpiece_reused_without_blank_creation');return out
        wp=groups.CreateGeometry(mcs,'mill_planar','WORKPIECE',nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,names[1])
        out['created_groups'].append(dict(name=wp.Name,tag=int(wp.Tag)));event('workpiece_created')
        #The NX template includes an empty local MCS; source240's newly
        #created workpiece has only operation members. Remove only the empty
        #children of this just-created owned workpiece, never prior groups.
        children=list(wp.GetMembers())
        need(all(type(g).__name__=='OrientGeometry' and g.OwningPart==part and g.GetParent()==wp and not list(g.GetMembers()) for g in children),'NEW_WORKPIECE_CHILDREN')
        for child in children:
            tag=int(child.Tag);name=child.Name;uf.Obj.DeleteObject(tag)
            event('new_empty_local_mcs_removed',tag=tag,name=name)
        need(not list(wp.GetMembers()),'NEW_WORKPIECE_CHILD_REMOVAL')
        with core._core._builder(groups.CreateMillGeomBuilder(wp)) as builder:
            core._core._geometry_binding(builder,'PartGeometry',[body]);core._core._commit(builder)
        uf.Cam.SetAutoBlank(wp.Tag,nx.UF.Cam.BlankGeomType.AUTO_BLOCK_TYPE,list(blank_offsets))
        prior={int(b.Tag) for b in part.Bodies}
        event('UF_auto_blank_set',body_count=len(prior),feature_count=len(list(part.Features)))
        builder=groups.CreateMillGeomBuilder(wp)
        try:
            event('blank_builder_created',body_count=len(list(part.Bodies)),feature_count=len(list(part.Features)))
            need(builder.BlankGeometry.BlankDefinitionType==nx.CAM.GeometryGroup.BlankDefinitionTypes.AutoBlock,
                 'BLANK_DEFINITION')
            builder.Commit()
        finally:builder.Destroy()
        added=[b for b in part.Bodies if int(b.Tag) not in prior]
        need(len(added)==1 and added[0].OwningPart==part and added[0].IsSolidBody,'MATERIALIZED_BLANK')
        expected=list(uf.ModlGeneral.AskBoundingBox(body.Tag));actual=list(uf.ModlGeneral.AskBoundingBox(added[0].Tag))
        need(all(abs(a-b)<1e-7 for a,b in zip(expected,actual)),'BLANK_BOUNDING_BOX')
        setup.SetTemplateStatus([pg,wp],False,False)
        out.update(ok=True,program_tag=int(pg.Tag),workpiece_tag=int(wp.Tag),blank_body_tag=int(added[0].Tag),blank_created=True)
        event('context_prepared',blank_bounds=actual)
    except Exception as exc:
        import traceback
        out['error']=dict(type=type(exc).__name__,message=str(exc),traceback=traceback.format_exc());event('failed_with_residuals')
    return out


def execute_group_batch(part,result,batch,*,program_group,workpiece_group,frame_template,tool_template,record,prior_context=None):
    """Build the entire bounded matching batch in the caller's empty context.

    record receives each event before another native mutation. On failure the
    receipt identifies residuals; this routine neither deletes prior user CAM
    nor claims to reproduce original Apply recovery. It never saves the part.
    """
    import NXOpen as nx
    import NXOpen.CAM
    import NXOpen.UF
    import xc_source_edge_geometry as edges
    import xc_source_chain_geometry as chains
    import xc_part_source_native as coordinator
    core=importlib.import_module('complex_cam');session=nx.Session.GetSession();uf=nx.UF.UFSession.GetUFSession()
    def need(ok,message):
        if not ok:raise ValueError('SOURCE_GROUP_BATCH_'+message)
    need(callable(record),'EVENT_RECORDER')
    need(session.Parts.Work==part and part.PartUnits==nx.BasePart.Units.Millimeters,'WORK_PART')
    need(compile_group_batch(result,existing_snapshot=batch.get('existing_tools'))==batch,'COMPILED_PLAN_CHANGED')
    fresh=core.plan(part,result['config'])
    need(fresh['frame_source_contract']==result['frame_source_contract'],'FRESH_PLAN_CHANGED')
    need(int(part.Tag)==batch['part_tag'],'PART_CHANGED')
    setup=part.CAMSetup;body=next(b for b in part.Bodies if int(b.Tag)==batch['body_tag'])
    need(all(g.OwningPart==part for g in (program_group,workpiece_group)),'CONTEXT_OWNER')
    mcs_binding=_group_mcs_binding(part,workpiece_group.GetParent(),nx,uf,core)
    context_children=list(workpiece_group.GetMembers())
    # The NX WORKPIECE template creates an empty local MCS child itself.
    if prior_context is None:
        need(not list(program_group.GetMembers()) and all(type(g).__name__=='OrientGeometry' and
             g.OwningPart==part and not list(g.GetMembers()) for g in context_children),'CONTEXT_NOT_EMPTY')
    previous=coordinator.validate_prior(part,program_group,workpiece_group,nx,prior_context)
    blank_type,offsets=uf.Cam.AskAutoBlank(workpiece_group.Tag)
    blank_readback=validate_zero_auto_blank(blank_type,offsets)
    _,part_items=uf.Camgeom.AskItems(workpiece_group.Tag,nx.UF.Cam.GeomType.PART)
    entities=[int(t) for item in part_items for t in uf.Camgeom.AskCollectorItems(item)[1]]
    need(entities==[int(body.Tag)],'CONTEXT_PART')
    import xc_hole_source_native as holes
    reused=holes.validate_tool_names(part,batch['tools'])
    need(not any(o.Name in [g['name'] for g in batch['groups']] for o in setup.CAMOperationCollection),'NAME_COLLISION')
    paths=[Path(frame_template),Path(tool_template)]
    for p,h in zip(paths,['7879a0d9049da3efd1a699b0e517d930428320a9cf28f9bfefc9a1e7e18c38ce',
                         '51031fd615542857f799d41f1dbc4be284083376a278538404b9a3784e63ffb7']):
        need(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==h,'TEMPLATE_BYTES')
    coordinator.check_templates(session,paths)
    if any(g['process_type']==501 for g in batch['groups']):
        cam_library=Path(session.GetEnvironmentVariableValue('UGII_BASE_DIR'))/'NXBIN/libufun_cam.dll'
        need(hashlib.sha256(cam_library.read_bytes()).hexdigest()==
             '8d83e0f99c7e16edcaa6c9028dcf7ad1b896c396eb00a835feef598d4e513cd8','UNQUALIFIED_CAM_LIBRARY')
    # All geometry queries precede tool/operation creation; no subset fallback.
    boundary={}
    for group in batch['groups']:
        need(all(nx.TaggedObjectManager.GetTaggedObject(t).GetBody()==body for t in group['face_tags']),'FACE_OWNER')
        if group['process_type']!=501:continue
        rows=[]
        for step in group['members']:
            e=edges.capture_descriptor_edges(part,body,step['geometry_scope']['side_face_tags'])
            ch=chains.capture_ordered_chains(part,body,e['candidate_edge_tags'])
            need(ch['cleanup_complete'] and ch['sort_return']==0 and len(ch['loops'])==1 and len(ch['loops'][0])==4,
                 'ORDERED_RECTANGULAR_RIM')
            rows.append(dict(edges=e,chains=ch,recipe=chamfer().boundary_recipe(12,ch['loops'][0],
                origin=e['bbox']['upper_world_mm'],matrix=e['frame']['matrix'],descriptor_reference=step['source'])))
        boundary[group['index']]=rows
    out=dict(schema='xc.frame_source.group_batch_receipt.v1',batch_sha256=batch['sha256'],
        ok=False,events=[],created_tools=[],reused_tools=[],created_operations=[],whole_part_complete=False,
        source_failure_semantics_verified=False,context_creation_verified=False)
    def event(kind,**data):
        out['events'].append(dict(kind=kind,**data));record(copy.deepcopy(out))
    event('preflight',context=dict(program=int(program_group.Tag),workpiece=int(workpiece_group.Tag),mcs_binding=mcs_binding),
        boundary_queries=boundary,auto_blank=blank_readback)
    if not batch['groups']:
        need(batch.get('empty_source_features') is True,'EMPTY_BATCH_UNQUALIFIED')
        out.update(ok=True,skipped_no_frame_features=True)
        event('no_frame_features',native_objects_created=False)
        return out
    try:
        session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XC source matching batch')
        coordinator.register_templates(session,paths)
        tool_objects={}
        for name,selected in batch['tools'].items():
            if name in reused:
                tool_objects[name]=nx.TaggedObjectManager.GetTaggedObject(reused[name]['tag'])
                out['reused_tools'].append(copy.deepcopy(reused[name]));event('tool_reused_unchanged',name=name)
                continue
            codes=[x['value'] for x in selected['original_record']['integers_a']]
            tc=chamfer().tool_contract(selected) if codes==[0,1,5] else None
            tool=setup.CAMGroupCollection.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),paths[1].stem,
                'CHAMFER_MILL' if tc else 'MILL',nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
            tool_objects[name]=tool;out['created_tools'].append(dict(name=name,tag=int(tool.Tag)));event('tool_created',name=name)
            event('tool_definition_attributes',name=name,receipt=coordinator.write_new_tool_classification(tool,selected,nx,stage='definition'))
            writes=tc['writes'] if tc else [dict(parameter=i,value=selected['dimensions_mm'][key])
                for i,key in [(1000,'D'),(1001,'L'),(1002,'FL')]]
            for w in writes:
                if w.get('kind')=='uf_int':uf.Param.SetIntValue(tool.Tag,w['parameter'],w['value'])
                else:uf.Param.SetDoubleValue(tool.Tag,w['parameter'],w['value'])
            for w in selected['integer_metadata']['writes']:uf.Param.SetIntValue(tool.Tag,w['parameter'],w['value'])
            event('tool_record_attributes',name=name,receipt=coordinator.write_new_tool_classification(tool,selected,nx,stage='record'))
            event('tool_holder',name=name,receipt=coordinator.materialize_tool_holder(tool,selected,nx,uf))
            setup.SetTemplateStatus([tool],False,False)
            dims={str(i):uf.Param.AskDoubleValue(tool.Tag,i) for i in [1000,1001,1002,1005]}
            ints={str(w['parameter']):uf.Param.AskIntValue(tool.Tag,w['parameter']) for w in selected['integer_metadata']['writes']}
            need(all(dims[str(i)]==selected['dimensions_mm'][key] for i,key in [(1000,'D'),(1001,'L'),(1002,'FL'),(1005,'R')]),'TOOL_DIMENSION_READBACK')
            need(all(ints[str(w['parameter'])]==w['value'] for w in selected['integer_metadata']['writes']),'TOOL_INTEGER_READBACK')
            event('tool_bound',name=name,dimensions=dims,integers=ints)
        for group in batch['groups']:
            step=group['step'];kind=group['process_type']
            seed=nx.TaggedObjectManager.GetTaggedObject(uf.Oper.Create(paths[0].stem,step['template']['subtype']))
            need(seed.OwningPart==part and type(seed).__name__=={301:'CavityMilling',303:'ZLevelMilling',501:'PlanarMilling'}[kind],'OPERATION_CLASS')
            seed.SetName(group['name']+('_SEED' if kind==501 else ''))
            out['created_operations'].append(dict(name=seed.Name,tag=int(seed.Tag),seed=kind==501));event('operation_created')
            for parent in (program_group,workpiece_group,tool_objects[step['tool']['name']]):uf.Ncgroup.AcceptMember(parent.Tag,seed.Tag)
            setup.SetTemplateStatus([seed],False,False)
            if kind==501:
                op=nx.TaggedObjectManager.GetTaggedObject(uf.Param.Duplicate(seed.Tag,group['name']))
                out['created_operations'].append(dict(name=op.Name,tag=int(op.Tag),seed=False));event('chamfer_copied')
                need(uf.Cambnd.AskBoundaries(op.Tag,nx.UF.Cam.GeomType.PART)[0]==0,'TEMPLATE_PART_BOUNDARY')
                for row in boundary[group['index']]:_append_group_boundary(op,row['recipe'],nx,uf,session)
                need(uf.Cambnd.AskBoundaries(op.Tag,nx.UF.Cam.GeomType.PART)[0]==len(boundary[group['index']]),'BOUNDARY_COUNT')
                resolved=chamfer().resolve_fields(step['raw_fields'],step['child'],source=step['source'])
            else:
                op=seed;mode=dict(operation_type=uf.Oper.AskOperType(op.Tag),source=dict(operation_tag=int(op.Tag),template=paths[0].stem))
                if kind==301:mode['stepover_type']=uf.Param.AskIntValue(op.Tag,270)
                resolved=program.resolve_fields(step,native_mode=mode)
            need(resolved['ok'],'FIELDS')
            factory={301:'CreateCavityMillingBuilder',303:'CreateZlevelMillingBuilder',501:'CreatePlanarMillingBuilder'}[kind]
            builder=getattr(setup.CAMOperationCollection,factory)(op)
            try:
                for w in resolved['writes']:
                    if w['kind']!='builder_value':continue
                    target=w['target'].split('.')[1]
                    if w['field']=='spindle_rpm':builder.FeedsBuilder.SpindleRpmToggle=1
                    else:getattr(builder.FeedsBuilder,target).Unit=nx.CAM.FeedRateUnit.PerMinute
                    core._core._value(builder.FeedsBuilder,target,w['value'])
                builder.Commit()
            finally:builder.Destroy()
            for w in resolved['writes']:
                if w['kind']=='uf_int':
                    try:uf.Param.SetIntValue(op.Tag,w['parameter'],w['value'])
                    except nx.NXException as exc:
                        if not(kind==501 and w['parameter']==346 and exc.ErrorCode==1345036 and uf.Oper.AskOperType(op.Tag)==110):raise
                        event('known_source_ignored_UF_return',parameter=346,error=1345036)
                elif w['kind']=='uf_double':
                    if kind!=501 and w['field']=='floor_stock':uf.Param.SetIntValue(op.Tag,346,0)
                    uf.Param.SetDoubleValue(op.Tag,w['parameter'],w['value'])
            if kind!=501:
                need(uf.Camgeom.AskItems(op.Tag,nx.UF.Cam.GeomType.CUT_AREA)[0]==0,'TEMPLATE_CUT_AREA')
                collector=part.ScCollectors.CreateCollector()
                collector.ReplaceRules([part.ScRuleFactory.CreateRuleFaceDumb(
                    [nx.TaggedObjectManager.GetTaggedObject(t) for t in group['face_tags']])],False)
                uf.Camgeom.AppendItems(op.Tag,nx.UF.Cam.GeomType.CUT_AREA,1,[collector.Tag],[nx.UF.Camgeom.AppData()])
                count,items=uf.Camgeom.AskItems(op.Tag,nx.UF.Cam.GeomType.CUT_AREA)
                faces=[int(t) for item in items for t in uf.Camgeom.AskCollectorItems(item)[1]]
                need(count==1 and set(faces)==set(group['face_tags']),'COLLECTOR_READBACK')
                ref=step['raw_fields']['reference_tool']
                if ref:uf.Oper.SetRefCutter(op.Tag,tool_objects[ref].Tag)
                need(uf.Oper.AskRefCutter(op.Tag)==(tool_objects[ref].Tag if ref else 0),'REFERENCE_READBACK')
            else:
                row=boundary[group['index']][0];point=list(row['edges']['bbox']['upper_world_mm']);point[2]+=resolved['bottom_transform']['local_z_offset_mm']
                xform=uf.So.CreateXformDoubles(part.Tag,nx.UF.So.UpdateOption.DONT_UPDATE,point,[1.,0.,0.],[0.,1.,0.],1.)
                uf.Param.SetTagValue(op.Tag,3007,xform)
                need(uf.Param.AskTagValue(op.Tag,3007)==xform and
                     list(uf.So.AskPointOfXform(xform))==point,'FLOOR_XFORM_READBACK')
                seed_tag=int(seed.Tag);uf.Obj.DeleteObject(seed.Tag);event('seed_deleted',tag=seed_tag)
            actual={}
            for w in resolved['writes']:
                if w['kind']=='uf_double':
                    value=uf.Param.AskDoubleValue(op.Tag,w['parameter'])
                    need(abs(value-w['value'])<1e-9,'PARAMETER_READBACK')
                    actual[str(w['parameter'])]=value
            event('configured',name=op.Name,member_rows=group['member_rows'],resolved=resolved,uf_double_readback=actual)
            setup.GenerateToolPath([op])
            need(op.AskPathExists() and op.GetToolpathLength()>0,'NO_POSITIVE_PATH')
            event('generated',name=op.Name,length=op.GetToolpathLength(),cutting_length=op.GetToolpathCuttingLength(),time=op.GetToolpathTime())
        need([o.Name for o in program_group.GetMembers()]==[x['name'] for x in previous['data']['operations']]+[g['name'] for g in batch['groups']],'PROGRAM_ORDER')
        out['ok']=True;event('batch_complete',operation_count=len(batch['groups']))
    except Exception as exc:
        import traceback
        out['error']=dict(type=type(exc).__name__,message=str(exc),traceback=traceback.format_exc());event('failed_with_residuals')
    return out
