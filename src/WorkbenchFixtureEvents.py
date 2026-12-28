"""Opt-in NX 2412 observations for an already generated private, metric coupon.

No NX import on disk. No generation, path acquisition, path save, replay or post.
A host which already owns a Path can lend it to read_borrowed. Otherwise the
observer uses existing transition operations and independent CLSF exports only.
"""
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import re

import WorkbenchFixtureBinding as binding
import WorkbenchFixtureCapture as capture
import WorkbenchFixtureLinks as links
import WorkbenchGouge as gouge
import WorkbenchInterference as model
import WorkbenchProcess as process
from WorkbenchFixtureBinding import require


# UGOPEN/uf_param_indices.h, NX 2412. 233 is the historical number, not the
# authoritative tool register. 234 determines whether the number is emitted.
TOOL_FIELDS=(1038,1040,1041)
OP_FIELDS=(230,233,234,235,*TOOL_FIELDS)
ROLES=('Before','Between','After','BeforeToolChange','AfterToolChange')
NOTICE='REVIEW_REQUIRED | NO_INFERRED_MOTION | NO_PHYSICAL_OR_CONTROLLER_PROOF | NO_RELEASE'


def register_issues(registers,number):
    issues=[]
    if registers.get(234)!=1:
        issues.append('CUTCOM_REGISTER_OUTPUT_UNVERIFIED')
    if registers.get(235)!=1:
        issues.append('CUTCOM_PLANE_OUTPUT_UNVERIFIED')
    if registers.get(1041)!=number:
        issues.append('CUTCOM_REGISTER_MISMATCH')
    if registers.get(233)!=registers.get(1041):
        issues.append('LEGACY_REGISTER_DISCREPANCY')
    if registers.get(230) not in (1,2):
        issues.append('CUTCOM_TYPE_UNVERIFIED')
    return issues


def _enum(value,kind,names):
    for name in names.split():
        if value==getattr(kind,name):
            return name
    raise ValueError('UNSUPPORTED_SDK_ENUM')


def _finite(value):
    require(type(value) in (float,int) and math.isfinite(value),'INVALID_NATIVE_SCALAR')
    return value


def _xyz(point):
    return tuple(_finite(v) for v in (point.X,point.Y,point.Z))


@contextmanager
def _transient(obj):
    require(obj is not None,'MISSING_TRANSIENT')
    try:
        yield obj
    finally:
        obj.Dispose()


def _owner(data):
    with _transient(data):
        return capture._tag(data.GetOperation()),capture._tag(data.GetTool())


def _ude(path,event,cam):
    found,name=path.IsToolpathEventUde(event)
    require(found is True and name,'UNBOUND_UDE')
    ude=path.GetUde(event)
    names=list(ude.GetParameterNames())
    require(name==ude.UdeName and len(names)==len(set(names))==ude.NumberOfParameters,'CHANGED_UDE')
    values=[]
    for key in names:
        p=ude.GetParameter(key)
        kind=_enum(p.TypeOfParameter,cam.UdeParameter.ParameterTypes,
                   'Integer Double Boolean String Option Point Vector Legend Group Csys')
        active=p.ParameterActive
        # Do not dereference selected geometry or equate a UDE name with a
        # controller action. Keep unsupported arguments explicitly unresolved.
        value='NOT_READ'
        if active and kind in ('Integer','Double','Boolean','String','Option'):
            value=getattr(p,kind+'Value')
        values.append((key,kind,active,value))
    return name,ude.OutputLoadTool,values


def _motion(path,event,cam):
    motion,mtype,shape=path.IsToolpathEventAMotion(event)
    require(motion is True,'MOTION_TYPE_CONFLICT')
    mode=_enum(mtype,cam.CamPathMotionType,'Undefined Rapid Engage Cut Retract FirstCut Approach '
               'Stepover Departure Return Traversal SideCut From Gohome Cycle InternalLift')
    geometry=_enum(shape,cam.CamPathMotionShapeType,'Undefined Linear Circular Helical Nurbs')
    if geometry not in ('Linear','Circular','Helical'):
        return mode,geometry,'UNSUPPORTED_MOTION_SHAPE'
    reader={'Linear':'GetLinearMotion','Circular':'GetCircularMotion','Helical':'GetHelixMotion'}[geometry]
    with _transient(getattr(path,reader)(event)) as data:
        require(data.MotionType==mtype,'MOTION_TYPE_CONFLICT')
        feed,unit=data.GetFeedrate()
        endpoint,axis=_xyz(data.EndPoint),_xyz(data.ToolAxis)
        require(any(axis),'ZERO_TOOL_AXIS')
        row=[mode,geometry,endpoint,axis,_finite(feed),
             _enum(unit,cam.CamPathFeedUnitType,'PerMinute PerRevolution NotSet'),
             data.IsContact,data.IsCustomFeedrate]
        if geometry!='Linear':
            radius=_finite(data.ArcRadius)
            normal=_xyz(data.ArcAxis)
            require(radius>0 and any(normal),'INVALID_ARC')
            row.extend((_xyz(data.ArcCenter),normal,radius,
                        _enum(data.Direction,cam.CamPathDir,'Clockwise Counterclockwise')))
            if geometry=='Helical':
                row.append(_finite(data.NumberOfRevolutions))
        return tuple(row)


def read_borrowed(path,nx,operation_tag,tool_tag,emit):
    """Stream the given Path only. Its lifetime and any required SavePath stay with its owner.

    A motion supplies its endpoint in the Path's own coordinates. Never connect
    it to the last endpoint of a different operation or assume an ABS frame.
    """
    cam=nx.CAM
    owner=(operation_tag,tool_tag)
    require(_owner(path.GetReferenceData())==owner,'WRONG_BORROWED_OWNER')
    count=path.NumberOfToolpathEvents
    sub=path.HasSubPath()
    require(type(count) is int and count>0 and type(sub) is bool,'EMPTY_OR_INVALID_PATH')
    event=path.GetFirstEvent()
    for index in range(1,count+1):
        with _transient(event):
            require(path.IsFirstEvent(event)==(index==1) and path.IsLastEvent(event)==(index==count),
                    'EVENT_ORDER_CHANGED')
            source=_owner(path.GetSubPathData(event)) if sub else owner
            kind=_enum(path.GetToolpathEventType(event),cam.CamPathToolpathEventType,
                       'Motion Ude System LevelMarker Marker')
            if kind=='Motion':
                value=_motion(path,event,cam)
            elif kind=='Ude':
                value=_ude(path,event,cam)
            elif kind=='Marker':
                with _transient(path.GetMarker(event)) as marker:
                    value=(_enum(marker.MarkerType,cam.PathMarker.Type,'System Pattern Region'),
                           'MARKER_MEANING_UNVERIFIED')
            else:
                value='SYSTEM_OR_LEVEL_SEMANTICS_UNVERIFIED'
            emit(index,source,kind,value)
            following=event.GetNext()
        if index==count and following is not None:
            following.Dispose()
            raise ValueError('EVENT_COUNT_CHANGED')
        event=following
    require(path.NumberOfToolpathEvents==count and _owner(path.GetReferenceData())==owner,
            'BORROWED_PATH_CHANGED')
    return count


def _error(exc):
    return str(exc) if isinstance(exc,ValueError) and re.fullmatch('[A-Z_0-9]+',str(exc)) else type(exc).__name__


def _registers(nx,op,tool):
    param=nx.UF.UFSession.GetUFSession().Param
    def ask(obj,fields):
        result={}
        for field in fields:
            try:
                value=param.AskIntValue(obj.Tag,field)
                require(type(value) is int,'NON_INTEGER_PARAMETER')
                result[field]=value
            except Exception as exc:
                result[field]='UNREAD_'+_error(exc)
        return result
    return ask(op,OP_FIELDS),ask(tool,TOOL_FIELDS)


def _program(part,nx):
    """Traverse the actual program tree. Never append several unassigned operations as a sequence."""
    setup=part.CAMSetup
    view=nx.CAM.CAMSetup.View.ProgramOrder
    seen=set()
    result=[]
    def walk(group,parents):
        tag=capture._tag(group)
        require(tag not in seen,'DUPLICATE_PROGRAM_GROUP')
        seen.add(tag)
        for child in group.GetMembers():
            if isinstance(child,nx.CAM.NCGroup):
                walk(child,parents+(tag,))
            else:
                key=capture._tag(child)
                require(key not in seen and isinstance(child,nx.CAM.Operation)
                        and child.GetParent(view).Tag==tag,'INVALID_PROGRAM_MEMBER')
                seen.add(key)
                result.append((child,parents+(tag,)))
    walk(setup.GetRoot(view),())
    return result


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _snapshot(ctx,nx,copy,folder,report,bound):
    session=nx.Session.GetSession()
    part=ctx.part
    require(session.IsBatch and part.Tag==session.Parts.Work.Tag==session.Parts.Display.Tag
            and Path(part.FullPath).resolve(strict=True)==copy and ctx.current_job[0].resolve()==folder
            and ctx.current_job[1]['part_tag']==part.Tag,'PRIVATE_SESSION_CHANGED')
    capture._part_space(part,nx)
    program=_program(part,nx)
    rows=report['operations']
    info=ctx.current_job[1]
    require(len(program)==len(rows) and info['operations']==report['expected'],'PROGRAM_ORDER_CHANGED')
    signatures=[]
    for (op,branch),row,evidence in zip(program,rows,bound):
        key,src=row['name'],row['source']
        parents=capture._parents(op,nx)
        group,_,tool,geometry=parents
        require(op.Tag==src['operation_tag'] and op.Name==info['labels'][key] and op.AskPathExists()
                and op.OwningPart.Tag==tool.OwningPart.Tag==part.Tag
                and process.attr(op,process.ID)==key and process.attr(op,process.TRIAL)=='REVIEW'
                and [p.Tag for p in parents]==[r[1] for r in evidence['replay']['parent_readback']]
                and list(src['part_tags'])==[ctx.body.Tag]
                and gouge.live_stage_match(part,tool,evidence['tool']),'LIVE_BINDING_CHANGED')
        if 'direction' in row['support']:
            require(capture.stations.stored(group)==tuple(row['support']['direction'])
                    and capture.stations.attribute(group,capture.stations.ID)==src['program_id'],
                    'PROGRAM_SUPPORT_CHANGED')
        frame=capture._frame(part.CAMSetup,geometry,nx,evidence['clsf_bytes'])
        signatures.append((key,op.Tag,branch,capture._identity(parents),frame,
                           capture.stations.attribute(group,capture.stations.SUPPORT),_registers(nx,op,tool)))
    inventory=tuple(sorted((o.Tag,o.Name) for o in part.CAMSetup.CAMOperationCollection))
    bodies=tuple(sorted(b.Tag for b in part.Bodies))
    return [op for op,_ in program],(part.Tag,signatures,inventory,bodies)


def _probes(ops,nx):
    """NX describes the role of Between, not which neighbor owns it. Retain the query site."""
    groups={}
    for op in ops:
        group=op.GetParent(nx.CAM.CAMSetup.View.ProgramOrder)
        groups[group.Tag]=group
    for owner in [*ops,*groups.values()]:
        for role in ROLES:
            try:
                selector=getattr(nx.CAM.CAMObject.TransitionPathTypes,role)
                target=owner.GetTransitionPathOperation(selector)
                if target is None:
                    status='NOT_RETURNED'
                else:
                    capture._tag(target)
                    status='HAS_PATH' if target.AskPathExists() is True else 'NO_EXISTING_PATH'
            except Exception as exc:
                target=None
                status='QUERY_UNAVAILABLE_'+_error(exc)
            yield (owner.Tag,role,status,target.Tag if target is not None else None),target


def _export(setup,nx,ops,path):
    require(not path.exists() and not path.is_symlink(),'OUTPUT_EXISTS')
    setup.OutputClsf(list(ops),'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
    require(path.is_file() and not path.is_symlink(),'MISSING_EXPORT')
    return path.read_bytes()


def _declarations(block):
    return [(n,s) for n,s in block if s.startswith(('CUTCOM','LOAD/','SELECT/','MSYS/'))]


def _modal_issues(block,readings):
    op,tool=readings
    issues=[]
    if any(type(v) is not int for d in readings for v in d.values()):
        issues.append('UF_READBACK_MISSING')
    if any(tool[k]!=op[k] for k in TOOL_FIELDS):
        issues.append('OPERATION_REGISTER_OVERRIDE')
    active=False
    declared=False
    for _,s in _declarations(block):
        if s.startswith('LOAD/'):
            if s!='LOAD/TOOL,%s,ADJUST,%s'%(tool[1038],tool[1040]):
                issues.append('LOAD_REGISTER_MISMATCH')
        elif s=='CUTCOM/OFF':
            if not active:
                issues.append('UNBOUND_CUTCOM_OFF')
            active=False
        elif s.startswith('CUTCOM'):
            match=re.fullmatch('CUTCOM/(LEFT|RIGHT),([0-9]+),XYPLAN',s)
            if not match or active:
                issues.append('UNSUPPORTED_CUTCOM_SEQUENCE')
            else:
                issues.extend(register_issues(op,int(match[2])))
            active=declared=True
    if active:
        issues.append('MISSING_CUTCOM_OFF')
    if declared!=(op[230]!=0):
        issues.append('CUTCOM_MODE_MISMATCH')
    return issues


def _trace(block):
    """Parse only moves explicitly in a single transition block, never its first position as travel."""
    require(block[2][1].startswith('MSYS/') and block[3][1]=='$$ centerline data','UNKNOWN_TRANSITION_HEADER')
    frame=links._frame(block[2][1])
    fields=block[1][1].split(',')
    require(fields[0]=='TLDATA/MILL','UNKNOWN_TRANSITION_TOOL')
    diameter=model._coordinates(fields[1:])[0]
    require(diameter>0,'UNKNOWN_TRANSITION_TOOL')
    lines=block[4:-1]
    if lines and lines[0][1].startswith('LOAD/'):
        lines=lines[1:]
    require(not any(s.startswith(('CUTCOM','LOAD/','SELECT/','MSYS/')) for _,s in lines),
            'UNSUPPORTED_TRANSITION_MODAL_CHANGE')
    moves=links._chain(lines,frame,diameter)
    require(any(m.curve or m.start!=m.end for m in moves),'NO_TRANSITION_DISPLACEMENT')
    return frame,moves


def _aligned_pairs(target,refs,nx,block,frame,moves,report,blocks,source_blocks):
    """Record possible nominal alignment. This does not establish selection, use or machine clearance."""
    if not isinstance(target,nx.CAM.Operation):
        return []
    program,_,tool,geom=capture._parents(target,nx)
    rows=report['operations']
    matches=[]
    for i,(left,right) in enumerate(zip(rows,rows[1:])):
        a,b=left['source'],right['source']
        owners=(a['operation_tag'],b['operation_tag'],a['program_tag'])
        if not refs or not all(owner in owners and role=='Between' for owner,role in refs):
            continue
        if any(a[k]!=b[k] for k in ('tool_tag','assembly_readback_sha256','geometry_tag',
                                     'program_tag','part_tags','guard_tags')):
            continue
        if ((program.Tag,tool.Tag,geom.Tag)!=(a['program_tag'],a['tool_tag'],a['geometry_tag'])
                or a['cutter_compensation'] or b['cutter_compensation']
                or left['support']!=right['support'] or tool.Name!=block[0][1].split(',TOOL,')[-1]):
            continue
        prev,curr=blocks[i:i+2]
        if (block[1][1]==source_blocks[i][1][1]==source_blocks[i+1][1][1]
                and frame==prev.frame==curr.frame and not curr.loaded
                and not (prev.compensation or curr.compensation or prev.suffix or curr.prefix)
                and prev.end==moves[0].start
                and curr.start==moves[-1].end and not any(s.startswith('LOAD/') for _,s in block)):
            matches.append((left['name'],right['name']))
    return matches


def _candidate(part,nx,target,refs,output,report,blocks,source_blocks,emit,exports):
    tag=capture._tag(target)
    require(target.OwningPart.Tag==part.Tag and tag not in {r['source']['operation_tag']
            for r in report['operations']},'FOREIGN_OR_SOURCE_ALIAS')
    path=output/('transition_%d.cls'%tag)
    raw=_export(part.CAMSetup,nx,[target],path)
    exports[path]=_sha(raw)
    emit('transition CLSF',tag,exports[path])
    block,=links._blocks(raw)
    emit('transition declarations',tag,_declarations(block))
    require(block[0][1].split(',TOOL,')[0]=='TOOL PATH/'+target.Name,'TRANSITION_HEADER_CHANGED')
    frame,moves=_trace(block)
    for m in moves:
        emit('explicit nominal move',tag,m.lines,m.mode,tuple(map(float,m.start)),tuple(map(float,m.end)))
    candidates=_aligned_pairs(target,refs,nx,block,frame,moves,report,blocks,source_blocks)
    if len(candidates)==1:
        return candidates[0]
    raise ValueError('AMBIGUOUS_TRANSITION' if candidates else 'TRANSITION_NOT_PAIRED')


def _inputs(folder,out,info):
    from WorkbenchCurrent import source_entries
    names=('current.json','stages.json','current_full/checks.json','named.cls','before_labels.cls')
    files=[folder/name for name in names]+[out/name for name in
            ('fixture_links.cls','fixture_replay.json','after_generate.cls')]
    require(all(p.is_file() and not p.is_symlink() and p.resolve()==p for p in files),
            'MISSING_LIVE_CAPTURE')
    contents=[p.read_bytes() for p in files]
    raw,stages,checks,named,before,ordered,extension,after=contents
    stage,proof,report=map(json.loads,(stages,checks,extension))
    require(model._digest(json.loads(raw))==model._digest(info) and info['production_release'] is False
            and report['scope']=='CURRENT_SESSION' and report['expected']==stage['operations']==info['operations']
            and _sha(stages)==info['stages_sha256'] and _sha(checks)==info['replay']['sha256']
            and info['fixture']==stage['fixture'] and _sha(named)==info['named_cls_sha256']
            and named==after and ordered==before==links._phase(folder,stage)
            and process.verify_headers(ordered,named,info['labels'])==info['label_encoding'],
            'STALE_OBSERVATION_INPUTS')
    binding.check_extension(report,proof,_sha(stages))
    if 'fixture_replay' in proof:
        require(proof['fixture_replay']==report,'UNBOUND_EXTENSION')
    blocks=links._blocks(ordered)
    require(len(blocks)==len(report['operations']),'ORDER_CHANGED')
    bound=[]
    aligned=[]
    previous=None
    entries=source_entries(stage)
    for row,block in zip(report['operations'],blocks):
        evidence,src=binding._export(folder,stage,entries,proof,row['name'])
        require(src==row['source'],'CHANGED_EVENT_SOURCE')
        aligned.append(links._align(block,evidence,previous))
        bound.append(evidence)
        previous=model._digest(evidence['tool'])
    return report,bound,blocks,aligned,named,tuple(map(_sha,contents))


def observe_current(ctx,nx,*,private_copy,capture_dir,borrowed=None):
    """One opt-in observation after the R8 after_generate export, before closing its private copy.

    Requires an independent supervised host. This function never acquires a Path.
    Optional borrowed maps operation tags to already held paths owned by the host.
    """
    out=Path(capture_dir).resolve(strict=True)
    copy=Path(private_copy).resolve(strict=True)
    folder,info=ctx.current_job
    folder=Path(folder).resolve(strict=True)
    require(copy.name=='P4_TEST.prt' and copy.parent.parent==out
            and folder.parent==copy.parent/'reports/Current' and folder.name.startswith('XC_'),
            'PRIVATE_COPY_REQUIRED')
    report,bound,blocks,aligned,named,hashes=_inputs(folder,out,info)
    ops,original=_snapshot(ctx,nx,copy,folder,report,bound)
    part=ctx.part
    destination=out/'native_events'
    destination.mkdir()
    log=destination/'observations.txt'
    matches={}
    exports={}
    def emit(*fields):
        stream.write(json.dumps(fields,ensure_ascii=False,allow_nan=False)+'\n')
    with log.open('x',encoding='utf8',newline='\n') as stream:
        emit(NOTICE,hashes)
        emit('program tree, parents, frame, UF operation and tool',original)
        for op,signature,block in zip(ops,original[1],blocks):
            emit('ordered declarations',signature[0],_declarations(block),_modal_issues(block,signature[-1]))
            if borrowed and op.Tag in borrowed:
                count=read_borrowed(borrowed[op.Tag],nx,op.Tag,signature[3][2][1],
                                    lambda *fields:emit('borrowed raw event',op.Tag,*fields))
                emit('events observed',op.Tag,count,'ENDPOINTS_ONLY')
            else:
                emit('NO_BORROWED_PATH',op.Tag)
        first=list(_probes(ops,nx))
        targets={}
        for query,obj in first:
            emit('transition query',*query)
            owner,role,status,tag=query
            if status=='HAS_PATH':
                targets.setdefault(tag,(obj,[]))[1].append((owner,role))
        for tag,(obj,refs) in targets.items():
            try:
                pair=_candidate(part,nx,obj,refs,destination,report,aligned,blocks,emit,exports)
                matches.setdefault(pair,[]).append(tag)
            except Exception as exc:
                emit('unverified transition',tag,_error(exc))
        for pair in zip(report['expected'],report['expected'][1:]):
            tags=matches.get(pair,[])
            emit('pair',pair,tags,'NOMINAL_CANDIDATE_ONLY' if len(tags)==1 else 'UNVERIFIED')
        require(_export(part.CAMSetup,nx,ops,destination/'repeat_named.cls')==named,'LIVE_PATH_CHANGED')
        require([q for q,_ in _probes(ops,nx)]==[q for q,_ in first],'TRANSITION_INVENTORY_CHANGED')
        require(_snapshot(ctx,nx,copy,folder,report,bound)[1]==original
                and _inputs(folder,out,info)[-1]==hashes,'SOURCE_CHANGED_DURING_OBSERVATION')
        require(all(not p.is_symlink() and _sha(p.read_bytes())==value for p,value in exports.items()),
                'CHANGED_TRANSITION_EXPORT')
        emit('end',NOTICE)
    anchor=_sha(log.read_bytes())
    print('XC_FIXTURE_EVENTS_SHA256 '+anchor,flush=True)
    return anchor
