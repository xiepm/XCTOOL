"""Check original NX operation/fixture identities. Session tags never cross a reopen."""
import hashlib
import re

import WorkbenchStations as stations


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def _tag(value):
    return type(value) is int and value>0


def _measured(stage,entries,name):
    """WorkbenchAccess.measured stores actual execution order, independent of CLSF import."""
    names=stage['operations']
    measured=stage['index_measurement']
    tools=measured['tool_tags']
    frames=measured['geometry_tags']
    require(isinstance(names,list) and names and len(set(names))==len(names)
            and all(isinstance(a,list) and len(a)==len(names) for a in (tools,frames,measured['minutes']))
            and all(map(_tag,tools+frames)) and not set(tools).intersection(frames),
            'INVALID_MEASURED_ORDER')
    rows={r['name']:r for r in entries}
    require(len(rows)==len(entries) and set(rows)==set(names),'AMBIGUOUS_MEASURED_OPERATION')
    assigned={}
    by_tag={}
    for key,tag in zip(names,tools):
        source=rows[key]['tool']
        require(isinstance(source,str) and source and assigned.setdefault(source,tag)==tag
                and by_tag.setdefault(tag,source)==source,'MEASURED_TOOL_ALIAS')
    i=names.index(name)
    return tools[i],frames[i]


def stage_parent(stage,entry,replay,saved,entries):
    """Bind independent operation-order and builder witnesses. Never copy a QC tag into the source."""
    from WorkbenchInterference import _digest
    tool=saved
    assembly=saved['assembly']
    uid=saved['source_id']
    candidates={}
    if 'tag' in saved:
        candidates['stage_tool']=saved['tag']
    if 'native_tool_tag' in assembly:
        candidates['assembly_builder']=assembly['native_tool_tag']
        require(assembly.get('selected_tool_id')==uid,'ASSEMBLY_SOURCE_CHANGED')
    if 'selected_tool_id' in assembly:
        require(assembly['selected_tool_id']==uid,'ASSEMBLY_SOURCE_CHANGED')
    parents=replay['parent_readback']
    geom=parents[3]
    require(len(geom)==4 and _tag(geom[1]) and _tag(geom[3])
            and list(geom)==[replay['parents'][3],geom[1]]*2,'GEOMETRY_PARENT_CHANGED')
    if 'index_measurement' in stage:
        tag,frame=_measured(stage,entries,entry['name'])
        require(frame==geom[1],'MEASURED_FRAME_CHANGED')
        candidates['index_measurement']=tag
    require(candidates and all(map(_tag,candidates.values())) and len(set(candidates.values()))==1,
            'MISSING_OR_CHANGED_TOOL_TAG')
    actual=next(iter(candidates.values()))
    require(list(parents[2])==[saved['name'],actual]*2 and _tag(parents[2][1]) and _tag(parents[2][3]),
            'MEASURED_TOOL_CHANGED')
    if 'tag' not in saved:
        tool=dict(saved,tag=actual)
    binding=dict(operation_tag=entry['gouge']['tag'],tool_tag=actual,tag_sources=list(candidates),
                 geometry_tag=geom[1],tool_source_id=uid,plan_sha256=assembly['plan_sha256'],
                 source_records=assembly.get('source_records'),fixture_sha256=_digest(stage.get('fixture')))
    layout=(stage.get('multiside') or {}).get('fixtures')
    if layout is not None:
        axis=stations.direction(entry['axis'])
        matches=[f for f in layout if stations.direction(f['axis'])==axis
                 and _tag(f['guard_tag']) and replay['guard_tags']==[f['guard_tag']]]
        require(len(matches)==1 and _tag(matches[0]['station']),'AMBIGUOUS_FIXTURE_REFERENCE')
        f=matches[0]
        binding.update(axis=list(axis),support=list(stations.direction(f['support'])),
                       ordinal=f['station'],guard_tag=f['guard_tag'])
    return tool,binding


def axis_match(binding,axis):
    require('axis' not in binding or binding['axis']==list(axis),'FIXTURE_AXIS_CHANGED')

def plate_reference(bodies,tags):
    """Recognize only the project's single virtual block. A name cannot certify a physical fixture."""
    if len(tags)!=1 or tags[0] not in bodies:
        return None
    body=bodies[tags[0]]
    if (getattr(body,'Name',None)!='XC_VIRTUAL_TEST_PLATE' or not getattr(body,'IsBlanked',False)
            or not body.IsSolidBody or [f.FeatureType for f in body.GetFeatures()]!=['BLOCK']):
        return None
    return dict(name=body.Name,kind='BLOCK',virtual=True)


def _original(key,evidence):
    import json
    import WorkbenchGouge as gouge
    import WorkbenchInterference as model
    from WorkbenchCurrent import source_entries

    data=evidence['reopen']
    info=data['info']
    run=data['run']
    require(run['complete'] is True and run['operations']==info['operations']
            and run['replay']['sha256']==info['replay']['sha256']
            and isinstance(run['saved_sha256'],str) and re.fullmatch('[a-f0-9]{64}',run['saved_sha256'])
            and run['saved_sha256']==data['opened_sha256'],'UNBOUND_SAVED_COPY')
    require(info['production_release'] is False and info['stations']
            and hashlib.sha256(data['stages_bytes']).hexdigest()==info['stages_sha256']
            and hashlib.sha256(data['checks_bytes']).hexdigest()==info['replay']['sha256'],
            'UNBOUND_REOPEN_RECEIPTS')
    state=json.loads(data['stages_bytes'])
    proof=json.loads(data['checks_bytes'])
    require(proof['scope']=='current_session_3d_replay' and proof['reopened'] is False
            and proof['production_release'] is False and info['operations']==state['operations']==proof['expected']
            and set(proof['checks'])==set(proof['expected']) and key in info['replay']['passed']
            and key not in info['replay']['pending'] and info['fixture']==state['fixture']
            and state['fixture']['model']=='virtual_test_plate','UNBOUND_REFERENCE_FIXTURE')
    record=proof['checks'][key]
    entry,=[row for row in source_entries(state) if row['name']==key]
    bound=gouge.stage_evidence(key,entry['gouge']['tag'],dict(evidence,stages=state,entry=entry,replay=record))
    if 'fixture_replay' in proof:
        extension=proof['fixture_replay']
        require(extension['scope']=='CURRENT_SESSION' and not any(
                    'fixture_envelope' in item for item in proof['checks'].values()),
                'AMBIGUOUS_REOPEN_REFERENCE')
        check_extension(extension,proof,info['stages_sha256'])
        row,=[r for r in extension['operations'] if r['name']==key]
        require(row['support']['status']=='REFERENCE_ONLY','UNBOUND_REFERENCE_SUPPORT')
        ref=row['fixture_envelope']
    else:
        ref=record['fixture_envelope']
    binding=bound['parent_binding']
    require(ref.get('live_stage_readback') is True and ref.get('plate_reference')
            and ref['guard_scope']=='VIRTUAL_TEST_PLATE' and binding.get('source_records')
            and binding.get('guard_tag') and binding.get('ordinal') and binding.get('support')
            and len(ref['guards'])==len(ref['part_tags'])==1
            and ref['guards'][0]['tag']==binding['guard_tag'],'INCOMPLETE_REOPEN_REFERENCE')
    before=dict(bound,guard_bounds={r['tag']:r['bounds_mm'] for r in ref['guards']},
                plate_reference=ref['plate_reference'],live_stage_readback=True)
    if 'required_clearance_mm' in ref:
        before.update(required_clearance_mm=ref['required_clearance_mm'],
                      clearance_reference=ref['clearance_reference'])
    require(model.verify_segment_bounds(key,before,ref,tool_name=bound['tool']['name'],
            tool_tag=binding['tool_tag'],geometry_tag=binding['geometry_tag']),'STALE_SEGMENT_REFERENCE')
    return bound,ref


def _ordered_group(part,nx,info,key,op,bound):
    import WorkbenchProcess as process
    ops=[o for o in part.CAMSetup.CAMOperationCollection if process.attr(o,process.ID) in info['operations']]
    by_id={process.attr(o,process.ID):o for o in ops}
    require(len(by_id)==len(ops)==len(info['operations']) and by_id[key].Tag==op.Tag
            and process.attr(op,process.TRIAL)=='REVIEW','AMBIGUOUS_REOPEN_OPERATION')
    stations.confirm(part,nx,[by_id[k] for k in info['operations']],info)
    station,=[s for s in info['stations'] if key in s['operations']]
    group=op.GetParent(nx.CAM.CAMSetup.View.ProgramOrder)
    parent=bound['parent_binding']
    require(station['id']==bound['replay']['parents'][0]==stations.attribute(group,stations.ID)
            and _tag(station['ordinal']) and station['ordinal']==parent['ordinal']
            and stations.stored(group)==tuple(parent['support']),'RECLAMP_OR_STATION_CHANGED')
    if 'station_review' in info:
        placement,=[r for r in info['station_review'] if key in r['operations']]
        require(placement['guard_tag']==parent['guard_tag'] and placement['station']==parent['ordinal']
                and stations.direction(placement['axis'])==tuple(parent['axis'])
                and stations.direction(placement['support'])==tuple(parent['support']),
                'SAVED_PLACEMENT_CHANGED')
    return group


def _live_guard(part,nx,op,ref):
    import complex_cam as cc
    builder=part.CAMSetup.CAMOperationCollection.CreateBuilder(op)
    try:
        part_tag,=cc._core._tags(builder.PartGeometry)
        guard,=cc._core._tags(builder.CheckGeometry)
    finally:
        builder.Destroy()
    solids={int(b.Tag):b for b in part.Bodies if b.IsSolidBody}
    require(_tag(part_tag) and _tag(guard) and part_tag!=guard and part_tag in solids
            and plate_reference(solids,[guard])==ref['plate_reference']
            and [t for t,b in solids.items() if b.Name==ref['plate_reference']['name']]==[guard],
            'REOPEN_CHECK_BODY_CHANGED')
    box=list(nx.UF.UFSession.GetUFSession().ModlGeneral.AskBoundingBox(guard))
    require(box==ref['guards'][0]['bounds_mm'],'REOPEN_GUARD_MOVED')
    return part_tag,guard


def reopened(op,nx,evidence):
    """Identity crosswalk only. Always invalidate the saved clearance at a session boundary."""
    import WorkbenchProcess as process
    import WorkbenchGouge as gouge
    import WorkbenchInterference as model
    try:
        part=op.OwningPart
        require(part.PartUnits==nx.BasePart.Units.Millimeters and evidence['units']=='mm','UNSUPPORTED_UNITS')
        key=process.attr(op,process.ID)
        require(key,'MISSING_PERSISTED_OPERATION_ID')
        data=evidence['reopen']
        bound,ref=_original(key,evidence)
        group=_ordered_group(part,nx,data['info'],key,op,bound)
        view=nx.CAM.CAMSetup.View
        tool=op.GetParent(view.MachineTool)
        geometry=op.GetParent(view.Geometry)
        require(geometry.Name==bound['replay']['parents'][3],'REOPEN_GEOMETRY_PARENT_CHANGED')
        require(data['plan'] and gouge.live_stage_match(part,tool,bound['tool'],reopened_plan=data['plan']),
                'REOPEN_ASSEMBLY_CHANGED')
        # Only the published display title may differ. Keep both byte streams unmodified.
        first,sep,body=data['export_bytes'].partition(b'\n')
        require(sep and first.decode('gb18030').rstrip('\r')=='TOOL PATH/'+op.Name+',TOOL,'+tool.Name
                and body==evidence['clsf_bytes'].partition(b'\n')[2],'REOPEN_CLSF_CHANGED')
        target,guard=_live_guard(part,nx,op,ref)
        previous=dict(operation=ref['operation_tag'],tool=ref['tool_tag'],geometry=ref['geometry_tag'],
                      program=ref['program_group']['tag'],workpiece=ref['part_tags'][0],guard=ref['guards'][0]['tag'])
        current=dict(operation=int(op.Tag),tool=int(tool.Tag),geometry=int(geometry.Tag),program=int(group.Tag),
                     workpiece=target,guard=guard)
        for values in (previous,current):
            require(all(map(_tag,values.values())) and len(set(values.values()))==len(values),'REOPEN_TAG_ALIAS')
        result=model.unchecked(bound,'REOPEN_REQUIRES_FRESH_REPLAY')
        result.update(identity_mapping=dict(process_id=key,previous=previous,current=current,
            tool_source_id=ref['tool_source_id'],plan_sha256=ref['plan_sha256'],
            saved_part_sha256=data['opened_sha256'],
            reopened_clsf_sha256=hashlib.sha256(data['export_bytes']).hexdigest()),
            clearance_reused=False,scope='virtual_plate_reopen_identity_only')
        return result
    except Exception as exc:
        # NX properties may be unavailable on inherited or unsupported builders.
        return dict(model.pending('REOPEN_IDENTITY_UNVERIFIED'),error=str(exc),clearance_reused=False)

def _resources(records):
    """Accept only a complete request and its corresponding catalog selections."""
    if records is None:
        return False
    request=records['request']
    require(set(records)=={'records','request','shank_source_sha256'} and set(request)=={
        'tool_dimensions_mm','stickout_mm','holder_offset_mm','gripper_id','extension_id','hilt_id',
        'extension_length_mm','shank_start_mm','shank_sections'}
        and set(request['tool_dimensions_mm'])=={'D','L','FL'},'ASSEMBLY_REQUEST_MISMATCH')
    ids={k:request[k+'_id'] for k in ('gripper','extension','hilt') if request[k+'_id'] is not None}
    dims=request['tool_dimensions_mm']
    require(ids and records['records']==ids and all(re.fullmatch(
            kind+r':[0-9a-f]{64}:[0-9]+:[0-9a-f]{64}',value) for kind,value in ids.items())
            and (request['extension_length_mm'] is None or 'extension' in ids)
            and 0<dims['FL']<=request['stickout_mm']<=dims['L'] and dims['D']>0
            and 0<=request['holder_offset_mm']<=dims['L'],'ASSEMBLY_REQUEST_MISMATCH')
    sections=request['shank_sections']
    start=request['shank_start_mm']
    origin=records['shank_source_sha256']
    require((sections is None and start is None and origin is None)
            or (isinstance(sections,list) and sections and start is not None
                and all(set(s)=={'lower_diameter_mm','length_mm','taper_degrees','corner_radius_mm'}
                        and s['lower_diameter_mm']>0 and s['length_mm']>0 and s['corner_radius_mm']>=0
                        for s in sections)
                and isinstance(origin,str) and re.fullmatch('[0-9a-f]{64}',origin)
                and dims['FL']<=start and start+sum(r['length_mm'] for r in sections)<=dims['L']),
            'SHANK_REQUEST_MISMATCH')
    return True


def _export(folder,stage,entries,proof,key):
    """Read only the operation's original, after, and (when needed) independent before export."""
    import re
    import WorkbenchGouge as gouge
    from WorkbenchInterference import _digest
    from xc_assembly_binding import holder_observed
    from WorkbenchVerification import verdict
    check=proof['checks'][key]
    require(re.fullmatch(r'[A-Za-z0-9_.-]+',key) and key not in ('.','..'),'INVALID_SOURCE_NAME')
    def read(suffix):
        path=folder/'current_full'/(key+'_'+suffix+'.cls')
        require(path.is_file() and not path.is_symlink(),'MISSING_EXPORT')
        return path.read_bytes()
    entry,=[a for a in entries if a.get('name')==key]
    raw=read('source')
    evidence=dict(units='mm',clsf_bytes=raw,stages=stage,entry=entry,replay=check,after_bytes=read('after'))
    if 'clsf_sha256' not in entry:
        evidence['before_bytes']=read('before')
    bound=gouge.stage_evidence(key,entry['gouge']['tag'],evidence)
    parent=bound['parent_binding']
    tool=bound['tool']
    lines=raw.splitlines()
    motions=sum(line.startswith(b'GOTO/') for line in lines)
    require(check['matched'] is True and check['production_release'] is False
            and type(check['motions']) is int and check['motions']==motions and motions>=2
            and lines[0].decode('gb18030')=='TOOL PATH/'+key+',TOOL,'+tool['name']
            and lines[-1]==b'END-OF-PATH','UNBOUND_SOURCE_MOVES')
    guards,parts=check['guard_tags'],check['part_tags']
    require(isinstance(guards,list) and isinstance(parts,list) and guards and parts
            and all(map(_tag,guards+parts)) and len(set(guards+parts))==len(guards)+len(parts),
            'UNBOUND_GUARDS')
    group=check['parent_readback'][0]
    require(len(group)==4 and group[0]==check['parents'][0] and group[0] and _tag(group[1]),
            'UNBOUND_PROGRAM_GROUP')
    tags=[parent['operation_tag'],parent['tool_tag'],parent['geometry_tag'],group[1]]+guards+parts
    require(len(set(tags))==len(tags) and isinstance(tool['source_id'],str) and tool['source_id'].strip()
            and re.fullmatch('[0-9a-f]{64}',parent['plan_sha256']),'UNBOUND_ASSEMBLY_IDENTITY')
    source=entry['gouge']
    qc=check.get('gouge') or {}
    native=bool(check.get('passed') is True and check.get('verified') is True and not check.get('error')
                and qc.get('name')=='QC_'+key and holder_observed(qc) and holder_observed(source)
                and verdict([source,qc],require_holder=True)=='CHECKED_NO_GOUGES')
    descriptor=dict(source_sha256=check['source_sha256'],expected_segments=motions-1,
        authority='STAGE_CLSF' if 'clsf_sha256' in entry else 'BEFORE_AND_AFTER',
        operation_tag=parent['operation_tag'],tool_tag=parent['tool_tag'],geometry_tag=parent['geometry_tag'],
        program_id=group[0],program_tag=group[1],part_tags=parts[:],guard_tags=guards[:],
        tool_source_id=tool['source_id'],plan_sha256=parent['plan_sha256'],assembly_readback_sha256=_digest(tool),
        assembly_sources_recorded=_resources(parent.get('source_records')),
        cutter_compensation=any(line.startswith(b'CUTCOM/') for line in lines),
        native_checks_clear=native)
    return bound,descriptor


def _support(key,bound,info,op,nx):
    """Keep a program attribute separate from an actual station-to-guard association."""
    parent=bound['parent_binding']
    program=bound['replay']['parents'][0]
    observed=None
    ordinal=None
    try:
        if info is not None:
            groups=[g for g in info.get('stations',[]) if key in g['operations']]
            if not groups or groups[0].get('support') is None:
                return dict(status='MISSING')
            require(len(groups)==1 and groups[0]['id']==program,'STATION_CONFLICT')
            ordinal=groups[0]['ordinal']
            require(_tag(ordinal),'STATION_CONFLICT')
            observed=stations.direction(groups[0]['support'])
        elif op is not None:
            group=op.GetParent(nx.CAM.CAMSetup.View.ProgramOrder)
            observed=stations.stored(group)
            if observed is None:
                return dict(status='MISSING')
            require(stations.attribute(group,stations.ID)==program and int(group.Tag)==bound['replay']['parent_readback'][0][1],
                    'STATION_CONFLICT')
        if observed is None:
            return dict(status='MISSING')
        if 'support' not in parent:
            return dict(status='PROGRAM_ONLY',direction=list(observed),ordinal=ordinal)
        require(tuple(parent['support'])==observed and ordinal in (None,parent['ordinal']),
                'STATION_CONFLICT')
        return dict(status='REFERENCE_ONLY',direction=list(observed),ordinal=parent['ordinal'])
    except Exception:
        return dict(status='CONFLICT')


def _fixture_row(folder,stage,entries,proof,key,info,op,nx,requirement,capture=None):
    import WorkbenchGouge as gouge
    import WorkbenchInterference as model
    source=None
    support=dict(status='MISSING')
    bound=dict(stages=stage)
    try:
        bound,source=_export(folder,stage,entries,proof,key)
        support=_support(key,bound,info,op,nx)
        if info is not None:
            finding=model.unchecked(bound,'ARCHIVE_WITHOUT_LIVE_BOUNDS')
            # A stored program support never supplies the missing guard box.
            try:
                model._profiles(bound['tool'],finding['reasons'])
                axis,_,_,_=model._points(bound['clsf_bytes'],key,bound['tool'])
                axis_match(bound['parent_binding'],axis)
            except (KeyError,TypeError,ValueError,ArithmeticError,IndexError,AttributeError) as exc:
                code=str(exc)
                finding['reasons'].append(code if re.fullmatch('[A-Z_]+',code) else 'UNSUPPORTED_MOTION')
        else:
            finding=(capture.assess(op,bound,requirement) if capture is not None else
                     gouge._live_envelope(op,nx,dict(bound,**requirement),None))
            _gate(finding,support,source)
    except Exception as exc:
        code=str(exc)
        finding=model.unchecked(bound,code if re.fullmatch('[A-Z_]+',code) else 'REPLAY_INPUT_UNVERIFIED')
    return dict(name=key,source=source,support=support,fixture_envelope=finding,
                missing=_missing(source,support,finding))


def _gate(finding,support,source):
    if finding['status']=='CLEAR' and (support['status']!='REFERENCE_ONLY'
            or not source['assembly_sources_recorded'] or not source['native_checks_clear']):
        finding['status']='REVIEW_REQUIRED'
        finding['reasons'].append('INCOMPLETE_REPLAY_REFERENCE')


def _missing(source,support,finding):
    gaps=[]
    if source is None:
        gaps.append('UNBOUND_SOURCE')
    else:
        if not source['native_checks_clear']:gaps.append('NATIVE_CHECK_NOT_CLEAR')
        if not source['assembly_sources_recorded']:gaps.append('MISSING_ASSEMBLY_RESOURCES')
        if source['cutter_compensation']:gaps.append('UNRESOLVED_CUTTER_COMPENSATION')
    if support['status']!='REFERENCE_ONLY':
        gaps.append('SUPPORT_'+support['status'])
    if not finding.get('live_stage_readback'):gaps.append('NO_LIVE_ASSEMBLY_READBACK')
    if not finding.get('guards'):gaps.append('NO_LIVE_GUARD_BOUNDS')
    if 'required_clearance_mm' not in finding:gaps.append('MISSING_CLEARANCE_REQUIREMENT')
    if 'UNCONFIRMED_SHANK_SOURCE' in finding['reasons']:gaps.append('UNCONFIRMED_SHANK_SOURCE')
    if finding['segment_coverage']['status']!='ALL_MODELED_COMPONENTS':gaps.append('UNCHECKED_SEGMENTS')
    return gaps


def _links(rows):
    from WorkbenchInterference import transitions
    result=[]
    for left,right in zip(rows,rows[1:]):
        a,b=left['source'],right['source']
        if (not a or not b or any(x['support']['status'] in ('MISSING','CONFLICT') for x in (left,right))):
            reason='UNKNOWN_SETUP'
        elif (left['support']!=right['support'] or any(a[k]!=b[k] for k in
                ('program_id','program_tag','guard_tags','part_tags'))):
            reason='SETUP_OR_GUARD_CHANGE'
        elif a['geometry_tag']!=b['geometry_tag']:
            reason='INDEX_OR_FRAME_CHANGE'
        elif any(a[k]!=b[k] for k in ('tool_tag','assembly_readback_sha256','plan_sha256')):
            reason='TOOL_CHANGE'
        elif all(r['fixture_envelope'].get('program_group') for r in (left,right)):
            reason=transitions([left,right])[0]['reason']
        else:
            reason='NO_LINK_MOTION'
        result.append(dict(previous=left['name'],current=right['name'],status='REVIEW_REQUIRED',reason=reason))
    return result


def _summary(scope,stages_sha256,checks_sha256,rows):
    from WorkbenchInterference import envelope_status
    grade=envelope_status(rows)
    return dict(schema='xc.fixture_replay.v1',scope=scope,stages_sha256=stages_sha256,
        checks_sha256=checks_sha256,expected=[r['name'] for r in rows],operations=rows,
        status=grade if grade in ('ENVELOPE_INTERFERENCE','INSUFFICIENT_CLEARANCE') else 'REVIEW_REQUIRED',
        recorded_segments=sum(r['source']['expected_segments'] for r in rows if r['source']),
        bounded_segments=sum(r['fixture_envelope']['segment_coverage']['bounded'] for r in rows),
        unbound_operations=sum(r['source'] is None for r in rows),
        fixture_transitions=_links(rows),incoming_motion_checked=False,index_connections_checked=False,
        physical_fixture_verified=False,physical_assembly_verified=False,solid_collision_verified=False,
        production_release=False)

def replay_report(folder,proof,nx,ops,requirement,*,capture=None):
    import json
    from pathlib import Path
    from WorkbenchCurrent import source_entries
    from WorkbenchInterference import _digest
    folder=Path(folder)
    stage_bytes=(folder/'stages.json').read_bytes()
    digest=hashlib.sha256(stage_bytes).hexdigest()
    stage=json.loads(stage_bytes)
    info=None
    if proof is None:
        require(nx is None and ops is None,'ARCHIVE_CANNOT_USE_LIVE_TAGS')
        info=json.loads((folder/'current.json').read_bytes())
        raw=(folder/'current_full'/'checks.json').read_bytes()
        require(info['production_release'] is False and digest==info['stages_sha256']
                and hashlib.sha256(raw).hexdigest()==info['replay']['sha256']
                and info['fixture']==stage['fixture'] and info['operations']==stage['operations'],
                'UNBOUND_ARCHIVE')
        proof=json.loads(raw)
    else:
        require(nx is not None and ops is not None and 'fixture_replay' not in proof
                and not any('fixture_envelope' in item for item in proof['checks'].values()),
                'EXPECTED_FRESH_REPLAY')
    names=proof['expected']
    require(stage['production_release'] is proof['production_release'] is False and proof['reopened'] is False
            and proof['scope']=='current_session_3d_replay' and isinstance(names,list) and names
            and names==stage['operations'] and len(set(names))==len(names) and set(names)==set(proof['checks']),
            'INVALID_REPLAY_ORDER')
    if info is None:
        ops=list(ops)
        require([o.Name for o in ops]==names and len({int(o.Tag) for o in ops})==len(names),'LIVE_ORDER_CHANGED')
    if capture is not None:
        capture.seal(folder,nx,ops,digest)
    entries=source_entries(stage)
    rows=[_fixture_row(folder,stage,entries,proof,key,info,None if info is not None else ops[i],nx,requirement,capture)
          for i,key in enumerate(names)]
    result=_summary('ARCHIVE_DIAGNOSTIC' if info is not None else 'CURRENT_SESSION',
                    digest,_digest(proof['checks']),rows)
    check_extension(result,proof,digest)
    if capture is not None:
        capture.record(result)
    return result


def check_extension(report,proof=None,stage_digest=None):
    """Cross-field invariants which JSON Schema cannot express. No NX dependency."""
    from WorkbenchInterference import _digest
    rows=report['operations']
    require(rows and len(set(report['expected']))==len(rows),'DUPLICATE_REPLAY_OPERATION')
    recomputed=_summary(report['scope'],report['stages_sha256'],report['checks_sha256'],rows)
    require(_digest(recomputed)==_digest(report),'REPLAY_SUMMARY_CHANGED')
    if proof is not None:
        require(proof['scope']=='current_session_3d_replay' and proof['reopened'] is False
                and proof['production_release'] is False and set(proof['checks'])==set(report['expected'])
                and proof['expected']==report['expected'] and _digest(proof['checks'])==report['checks_sha256']
                and report['stages_sha256']==stage_digest,'EXTENSION_UNBOUND')
    for row in rows:
        src,finding,support=row['source'],row['fixture_envelope'],row['support']
        require(row['missing']==_missing(src,support,finding),'REPLAY_GAPS_CHANGED')
        if 'direction' in support:
            stations.direction(support['direction'])
        coverage=finding['segment_coverage']
        count=coverage['expected']
        if src is None:
            require(count is None and coverage['status']=='NOT_CHECKED' and 'source_sha256' not in finding
                    and support['status']=='MISSING','BOUND_WITHOUT_SOURCE')
        else:
            tags=[src[k] for k in ('operation_tag','tool_tag','geometry_tag','program_tag')]
            tags+=src['part_tags']+src['guard_tags']
            require(count==src['expected_segments'] and finding['source_sha256']==src['source_sha256']
                    and len(set(tags))==len(tags),
                    'SOURCE_COVERAGE_CHANGED')
            if proof is not None:
                check=proof['checks'][row['name']]
                parents=check['parent_readback']
                require(check['source']==row['name'] and check['motions']==count+1
                        and src['source_sha256']==check['source_sha256']==check['original_clsf']==check['after_sha256']
                        and check['guard_tags']==src['guard_tags'] and check['part_tags']==src['part_tags']
                        and list(parents[0][:2])==[src['program_id'],src['program_tag']]
                        and parents[2][1]==src['tool_tag']==parents[2][3]
                        and parents[3][1]==src['geometry_tag']==parents[3][3],'CHECK_SOURCE_CHANGED')
        if count is not None:
            require(type(count) is int and count>0,'INVALID_SEGMENT_COUNT')
        complete=coverage['status']=='ALL_MODELED_COMPONENTS'
        require(coverage['bounded']==(count if complete else 0)
                and coverage['unverified_ranges']==([] if complete or count is None else [[1,count]]),
                'UNVERIFIED_RANGES_CHANGED')
        if coverage['status']=='NOT_CHECKED':
            require(finding['status']=='REVIEW_REQUIRED' and 'segment_bounds' not in finding,
                    'UNSUPPORTED_CLEARANCE')
            continue
        require(report['scope']=='CURRENT_SESSION' and finding['live_stage_readback'] is True and src
                and row['name']==finding['operation'] and all(src[k]==finding[k] for k in
                ('operation_tag','tool_tag','geometry_tag','plan_sha256','assembly_readback_sha256',
                 'tool_source_id','part_tags')) and src['guard_tags']==coverage['guard_tags']
                and src['guard_tags']==[g['tag'] for g in finding['guards']],'MODEL_SOURCE_CHANGED')
        p=finding['parent_binding']
        group=finding['program_group']
        require(all(p[k]==src[k] for k in ('operation_tag','tool_tag','geometry_tag','tool_source_id','plan_sha256'))
                and _resources(p['source_records'])==src['assembly_sources_recorded']
                and group['name']==src['program_id'] and group['tag']==src['program_tag']
                and group.get('ordinal',support.get('ordinal'))==support.get('ordinal'),
                'PARENT_RECORD_CHANGED')
        require(sorted(map(abs,stations.direction(finding['axis'])))==[0,0,1],'UNSUPPORTED_FRAME')
        require(('support' in p)==(support['status']=='REFERENCE_ONLY'),'SUPPORT_IDENTITY_CHANGED')
        if support['status']=='REFERENCE_ONLY':
            require(p['support']==support['direction'] and p['ordinal']==support['ordinal']
                    and p['axis']==finding['axis'] and src['guard_tags']==[p['guard_tag']],'SUPPORT_CHANGED')
        for guard in finding['guards']:
            b=guard['bounds_mm']
            require(len(b)==6 and all(a<c for a,c in zip(b,b[3:])),'INVALID_GUARD_BOX')
        segments=finding['segment_bounds']
        counts=coverage['section_counts']
        evaluations=len(coverage['guard_tags'])*sum(counts.values())
        require(len(segments)==count and evaluations==coverage['evaluations_per_segment']
                and set(counts)==set(finding['components'])
                and complete==(set(counts)=={'cutter','shank','transition','holder'}),
                'INCOMPLETE_COMPONENTS')
        actual=dict(line=0,arc=0,helix=0)
        for index,segment in enumerate(segments,1):
            values=segment['component_lower_mm']
            require(type(segment['segment']) is int and segment['segment']==index
                    and segment['evaluations']==evaluations and values.keys()==counts.keys()
                    and segment['guard_tag'] in coverage['guard_tags']
                    and 0<=segment['section']<counts[segment['component']]
                    and segment['lower_bound_mm']==min(values.values())==values[segment['component']],
                    'SEGMENT_RECORD_CHANGED')
            actual[segment['motion'].lower()]+=1
        require(actual==finding['motion_counts'],'MOTION_TYPES_CHANGED')
        groups=[(finding['components'],1)]
        if finding.get('drill_return',{}).get('status')=='BOUND_SINGLE_MOVES':
            require(count==4 and actual['line']==4,'DRILL_RETURN_CHANGED')
            groups.append((finding['drill_return']['components'],3))
        for witnesses,start in groups:
            require(witnesses.keys()==counts.keys(),'MISSING_WITNESS')
            for component,w in witnesses.items():
                i=w['segment']
                require(start<=i<=count and w['motion']==segments[i-1]['motion']
                        and w['guard_tag'] in coverage['guard_tags'] and 0<=w['section']<counts[component]
                        and w['lower_bound_mm']==segments[i-1]['component_lower_mm'][component]
                        ==min(r['component_lower_mm'][component] for r in segments[start-1:]),
                        'WRONG_COMPONENT_WITNESS')
        gap=finding['lower_bound_mm']
        require(gap==min(r['lower_bound_mm'] for r in segments),'WRONG_MINIMUM')
        if finding['status']=='CLEAR':
            require(complete and gap>0 and gap>=finding['required_clearance_mm'] and not finding['reasons']
                    and src['native_checks_clear'] and not src['cutter_compensation'],'UNSUPPORTED_CLEARANCE')
        require((finding['status']=='ENVELOPE_INTERFERENCE')==(gap<=0),'CONTACT_WITNESS_CHANGED')
        require((finding['status']=='INSUFFICIENT_CLEARANCE')==(0<gap<finding.get('required_clearance_mm',0)),
                'WRONG_CLEARANCE_THRESHOLD')
    return True

def verify_files(report,folder,proof=None):
    """Offline reproduction of a saved diagnostic, never a substitute for live NX readback."""
    import json
    from pathlib import Path
    import WorkbenchInterference as model
    from WorkbenchCurrent import source_entries
    folder=Path(folder)
    if report['scope']=='ARCHIVE_DIAGNOSTIC':
        fresh=replay_report(folder,None,None,None,{})
        require(model._digest(fresh)==model._digest(report),'ARCHIVED_REPLAY_CHANGED')
        return check_extension(report,proof,report['stages_sha256'])
    receipt=None
    if proof is None:
        receipt=json.loads((folder/'current.json').read_bytes())
        raw=(folder/'current_full'/'checks.json').read_bytes()
        require(receipt['production_release'] is False and receipt['stages_sha256']==report['stages_sha256']
                and hashlib.sha256(raw).hexdigest()==receipt['replay']['sha256'],'REPLAY_RECEIPT_CHANGED')
        proof=json.loads(raw)
        require('fixture_replay' in proof,'EXTENSION_MISSING')
    if 'fixture_replay' in proof:
        require(model._digest(proof['fixture_replay'])==model._digest(report),'EXTENSION_CHANGED')
    require(not any('fixture_envelope' in item for item in proof['checks'].values()),
            'AMBIGUOUS_REOPEN_REFERENCE')
    stage_bytes=(folder/'stages.json').read_bytes()
    stage=json.loads(stage_bytes)
    require(stage['operations']==report['expected'],'REPLAY_ORDER_CHANGED')
    if receipt is not None:
        require(receipt['operations']==report['expected'] and receipt['fixture']==stage['fixture'],
                'SAVED_REFERENCE_CHANGED')
    check_extension(report,proof,hashlib.sha256(stage_bytes).hexdigest())
    entries=source_entries(stage)
    for row in report['operations']:
        name=row['name']
        try:
            bound,src=_export(folder,stage,entries,proof,name)
        except (KeyError,ValueError,TypeError,OSError,IndexError):
            require(row['source'] is None,'EXPORTED_SOURCE_CHANGED')
            continue
        require(model._digest(src)==model._digest(row['source']),'SOURCE_RECORD_CHANGED')
        support=row['support']
        if receipt is not None and 'direction' in support:
            stored=_support(name,bound,receipt,None,None)
            require(stored['status']==support['status'] and stored['direction']==support['direction']
                    and support['ordinal'] in (None,stored['ordinal']),'SAVED_SUPPORT_CHANGED')
        finding=row['fixture_envelope']
        if finding['segment_coverage']['status']=='NOT_CHECKED':
            continue
        evidence=dict(bound,guard_bounds={g['tag']:g['bounds_mm'] for g in finding['guards']},
                      live_stage_readback=True,plate_reference=finding['plate_reference'],
                      required_clearance_mm=finding.get('required_clearance_mm'),
                      clearance_reference=finding.get('clearance_reference'))
        measured=model.assess(name,evidence,tool_name=bound['tool']['name'],tool_tag=src['tool_tag'],
                              geometry_tag=src['geometry_tag'])
        _gate(measured,row['support'],src)
        require(model._digest(measured)==model._digest(finding),'SEGMENT_RECOMPUTATION_FAILED')
    return True
