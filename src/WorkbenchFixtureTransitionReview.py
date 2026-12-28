"""Secondary, read-only comparison of R9 archive boundaries and returned R11 evidence.

File order, transition object identity and execution time are separate facts.
The archive and the supervised return are never joined by operation name.
"""
from collections import defaultdict
import json

import WorkbenchFixtureEvents as events
import WorkbenchFixtureLinks as links
from WorkbenchFixtureBinding import require


NOTICE='EFFECTIVE_CUTCOM_UNKNOWN | EXECUTION_TIMELINE_UNKNOWN | NO_RELEASE'


def category(edge,left,right):
    """Compare recorded tool and compensation settings, not the effective controller state."""
    if edge.motion=='UNBOUND' or any(op.faults or not op.registers or not op.source for op in (left,right)):
        return 'UNBOUND'
    a,b=left.source,right.source
    load=[s for _,s in edge.records if s.startswith('LOAD/')]
    changed=a['tool_tag']!=b['tool_tag']
    if changed!=(a['tool_source_id']!=b['tool_source_id']):
        return 'TOOL_IDENTITY_UNVERIFIED'
    if changed:
        expected='LOAD/TOOL,%d,ADJUST,%d'%(right.registers[1038],right.registers[1040])
        return 'TOOL_CHANGE_DECLARED' if load==[expected] else 'LOAD_UNVERIFIED'
    if load or any(a[k]!=b[k] for k in ('assembly_readback_sha256','plan_sha256')):
        return 'RELOAD_OR_ASSEMBLY_CHANGE'
    if any(left.registers[k]!=right.registers[k] for k in events.TOOL_FIELDS):
        return 'TOOL_REGISTERS_DIFFER'
    if edge.compensation=='BOUNDARY_COMMAND':
        return 'BOUNDARY_CUTCOM_REVIEW'
    def setting(op):
        return (op.registers[230],op.registers[234],op.registers[235],tuple(s for _,s in op.cutcom))
    return 'SAME_TOOL_'+('SAME' if setting(left)==setting(right) else 'CHANGED')+'_CUTCOM_DECLARATIONS'


def _records(items):
    return ' '.join('%s=%s'%item for item in items) or '-'


def archive_lines(report):
    """One row per adjacent pair even if a source is missing. Only R9's bound lines can supply order."""
    yield '%s | %s | %s'%(report.case,report.identity.get('ordered','UNBOUND'),NOTICE)
    for message in report.errors:
        yield '  INPUT_REVIEW '+message
    for edge,left,right in zip(report.boundaries,report.observations,report.observations[1:]):
        p=edge.connection
        require((left.name,right.name)==(p.previous,p.current),'PAIR_ORDER_CHANGED')
        yield '%s -> %s | %s'%(p.previous,p.current,category(edge,left,right))
        if not p.lines:
            yield '  UNBOUND_ORDER'
            continue
        # Only the declarations inside the interval are listed as boundary events.
        def reading(op):
            return (op.source.get('operation_tag'),op.source.get('tool_tag'),
                    *(op.registers.get(i) for i in (1038,1040,1041,230,234,235)))
        yield '  op,tool,UF1038/1040/1041/230/234/235 %s -> %s'%(reading(left),reading(right))
        yield '  CLSF_ORDER %d=GOTO %s %d=GOTO'%(p.lines[0],_records(edge.records),p.lines[1])
        yield '  LEFT_CUTCOM %s | RIGHT_CUTCOM %s'%(_records(left.cutcom),_records(right.cutcom))
        state='ENDPOINTS_ONLY' if edge.motion=='ABSENT' else edge.motion
        yield '  %s | ABS mm %s / %s | explicit moves %d'%(state,tuple(map(float,p.start)),
                                                             tuple(map(float,p.end)),len(p.moves))
        if 'LOAD' in edge.needs:
            yield '  TOOL_CHANGE_SEQUENCE_UNKNOWN'


def _trace(folder,tag,stamp,recorded):
    """Reparse the actual exported block. Never connect the first point to another block."""
    path=folder/('transition_%d.cls'%tag)
    require(path.resolve()==path and not path.is_symlink() and path.stat().st_size<=2**21,
            'UNSUPPORTED_TRANSITION_FILE')
    raw=path.read_bytes()
    require(events._sha(raw)==stamp,'TRANSITION_DIGEST_CHANGED')
    block,=links._blocks(raw)
    frame,moves=events._trace(block)
    require(recorded==[[list(m.lines),m.mode,list(map(float,m.start)),list(map(float,m.end))]
                       for m in moves],'MOVEMENT_LOG_CHANGED')
    return block,frame,[moves[0].start]+[m.end for m in moves]


def _reasons(rows,aligned,blocks,index,queries,issues,candidates,errors,traces):
    left,right=rows[index:index+2]
    a,b=left['source'],right['source']
    owners=(a['operation_tag'],b['operation_tag'])
    sites=(*owners,*dict.fromkeys((a['program_tag'],b['program_tag'])))
    sides=[queries[o,'Between'] for o in sites]
    tags={tag for status,tag in sides if status=='HAS_PATH'}
    active=[tag for status,tag in sides[:2] if status=='HAS_PATH']
    if any(queries[o,r][0].startswith('QUERY_UNAVAILABLE_') for o in sites for r in events.ROLES):
        yield 'QUERY_UNAVAILABLE'
    if any(status=='NO_EXISTING_PATH' for status,_ in sides):
        yield 'NO_EXISTING_PATH'
    if not tags:
        yield 'NO_BETWEEN_EXPORT'
        return
    if len(active)<2:
        yield 'ONE_SIDED' if active else 'GROUP_ONLY'
    if len(tags)!=1:
        yield 'DIFFERENT_OBJECTS'
    if issues[left['name']] or issues[right['name']]:
        yield 'MODAL_UNVERIFIED'
    if left['support']!=right['support'] or any(a[k]!=b[k] for k in (
            'tool_tag','tool_source_id','assembly_readback_sha256','plan_sha256',
            'program_tag','geometry_tag','guard_tags','part_tags')):
        yield 'DIFFERENT_PARENT_OR_SETUP'
    prev,curr=aligned[index:index+2]
    if prev.compensation or curr.compensation or curr.loaded or prev.suffix or curr.prefix:
        yield 'MODAL_OR_ORDERED_LINK_CONFLICT'
    endpoints=(prev.end,curr.start)
    # Two object tags can carry exactly the same directed endpoint pair.
    # A secondary export from a different role still makes attribution ambiguous.
    duplicate=sum(frame==prev.frame and (points[0],points[-1])==endpoints
                  for _,frame,points in traces.values())>1
    for tag in sorted(tags):
        if any(o not in sites or role!='Between' for (o,role),(status,t) in queries.items()
               if t==tag and status=='HAS_PATH'):
            yield 'OTHER_QUERY_OWNER_OR_ROLE'
        if tag in errors:
            yield errors[tag]
        if tag not in traces:
            yield 'NO_PARSEABLE_EXPORT'
            continue
        block,frame,points=traces[tag]
        if (frame!=prev.frame or frame!=curr.frame or
                not block[1][1]==blocks[index][1][1]==blocks[index+1][1][1]
                or any(s.startswith('LOAD/') for _,s in block)):
            yield 'EXPORT_CONTEXT_MISMATCH'
        ends=points[0],points[-1]
        if duplicate or ends[0]==ends[1] or any(points.count(x)>1 for x in ends):
            yield 'REPEATED_TRANSITION_ENDPOINTS'
        if ends!=endpoints:
            yield 'REVERSED_TRANSITION' if ends==endpoints[::-1] else 'ENDPOINT_MISMATCH'
    if len(candidates)!=1 or set(candidates)!=tags:
        yield 'NO_UNIQUE_R10_BINDING'


def returned(host,token,seal,anchor):
    """After release only. The original host verifies its fixed ticket, installation and three receipts.

    Use the exact same run throughout. No receipt may stand in for another archive.
    """
    require(host.verify_return(token,seal,anchor) is True,'UNVERIFIED_RETURN')
    out=host.BASE/'software'/token/'output/capture'
    current=out/host.KEY/'reports/Current'
    folder,=[p for p in current.glob('XC_*') if p.is_dir()]
    info=json.loads((folder/'current.json').read_bytes())
    report,_,blocks,aligned,_,hashes=events._inputs(folder,out,info)
    root=out/'native_events'
    queries,issues,exports,errors,pairs={},{},{},{},{}
    recorded=defaultdict(list)
    with (root/'observations.txt').open('r',encoding='utf8') as stream:
        require(json.loads(next(stream))==[events.NOTICE,list(hashes)],'RETURN_SOURCE_CHANGED')
        for line in stream:
            kind,key,*rest=json.loads(line)
            if kind=='transition query':
                role,status,tag=rest
                queries[key,role]=(status,tag)
            elif kind=='ordered declarations':
                issues[key]=rest[1]
            elif kind=='transition CLSF':
                exports[key]=rest[0]
            elif kind=='explicit nominal move':
                recorded[key].append(rest)
            elif kind=='pair':
                pairs[tuple(key)]=rest[0]
            elif kind=='unverified transition':
                errors[key]=rest[0]
    traces={}
    for tag,stamp in exports.items():
        try:
            traces[tag]=_trace(root,tag,stamp,recorded[tag])
        except (ValueError,IndexError,ArithmeticError):
            # A partial or unsupported export stays an explicit gap, even if it has a digest.
            if tag not in errors:
                raise
    rows=report['operations']
    result=[]
    for i,(left,right) in enumerate(zip(rows,rows[1:])):
        key=left['name'],right['name']
        reasons=_reasons(rows,aligned,blocks,i,queries,issues,pairs[key],errors,traces)
        result.append((key,tuple(dict.fromkeys(reasons)) or ('TWO_SIDED_NOMINAL_ONLY',)))
    require(host.verify_return(token,seal,anchor) is True,'CHANGED_RETURN')
    return result
