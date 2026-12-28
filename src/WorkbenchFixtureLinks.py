"""Adjacent NX CLSF diagnostics. No missing move is inferred across END-OF-PATH.

Use the exact final ordered export and both independent per-operation exports.
Only a live R6 observation can enable a geometric bound. Archive readings are
useful to locate omissions, never to recover old session geometry.
"""
from dataclasses import dataclass,field
import hashlib
import json
from pathlib import Path
import re

import WorkbenchFixtureBinding as binding
import WorkbenchGouge as gouge
import WorkbenchInterference as model
from WorkbenchFixtureBinding import require


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _code(exc):
    return str(exc) if re.fullmatch('[A-Z_]+',str(exc)) else 'UNVERIFIED_LINK_INPUT'


@dataclass
class Move:
    lines: tuple
    mode: str
    start: tuple
    end: tuple
    curve: object=None
    bounds: dict=field(default_factory=dict)
    witness: tuple=()
    evaluations: int=0


@dataclass
class Connection:
    previous: str
    current: str
    reasons: list=field(default_factory=list)
    start: tuple=()
    end: tuple=()
    lines: tuple=()
    moves: list=field(default_factory=list)
    complete: bool=False
    lower_bound_mm: object=None

    def hold(self,reason):
        if reason not in self.reasons:
            self.reasons.append(reason)


@dataclass
class Frame:
    origin: tuple
    rows: tuple

    @property
    def axis(self):
        return tuple(row[2] for row in self.rows)

    def world(self,point):
        return tuple(o+sum(a*b for a,b in zip(row,point)) for o,row in zip(self.origin,self.rows))


def _frame(text):
    require(text.startswith('MSYS/'),'MISSING_MSYS')
    m=model._coordinates(text[5:].split(','))
    u,v=m[3:6],m[6:]
    require(len(m)==9 and sorted(map(abs,u))==sorted(map(abs,v))==[0,0,1]
            and not any(a*b for a,b in zip(u,v)),'UNSUPPORTED_FRAME')
    w=[u[i-2]*v[i-1]-u[i-1]*v[i-2] for i in range(3)]
    return Frame(tuple(m[:3]),tuple(tuple(r) for r in (u,v,w)))


def _point(line,*,first=False):
    require(line.startswith(('GOTO/','FROM/')),'MISSING_POSITION')
    p=model._coordinates(line[5:].split(','))
    require((not first and len(p)==3) or (len(p)==6 and p[3:]==[0,0,1]),'UNSUPPORTED_TOOL_AXIS')
    return tuple(p[:3])


def _blocks(raw):
    """Separate blocks without treating adjacent block headers as motion."""
    blocks=[]
    active=None
    for n,line in enumerate(raw.decode('gb18030').splitlines(),1):
        if line.startswith('TOOL PATH/'):
            require(active is None,'NESTED_OPERATION')
            active=[]
        require(active is not None,'UNASSIGNED_ORDERED_RECORD')
        if not line.startswith('PAINT/'):
            active.append((n,line))
        if line=='END-OF-PATH':
            blocks.append(active)
            active=None
    require(active is None and blocks,'TRUNCATED_ORDERED_EXPORT')
    return blocks


def _phase(folder,stage):
    name=stage['final_verification']
    require(name in ('cleanup','original','before','after'),'UNKNOWN_FINAL_PHASE')
    path=folder/(name+'.cls')
    require(path.is_file() and not path.is_symlink(),'MISSING_ORDERED_EXPORT')
    raw=path.read_bytes()
    record=stage[name]
    require(_sha(raw)==record['clsf_sha256'] and type(record['goto']) is int
            and record['goto']==sum(l.startswith(b'GOTO/') for l in raw.splitlines()),
            'CHANGED_ORDERED_EXPORT')
    return raw


@dataclass
class PathBlock:
    frame: Frame
    start: tuple
    end: tuple
    first: tuple
    last: tuple
    prefix: list
    suffix: list
    loaded: bool
    compensation: bool


def _align(batch,bound,previous_tool):
    """Only the redundant LOAD on a continuing tool may disappear.

    Require a unique, intact per-operation core in the ordered block. The only
    potential link records are additional records at its two boundaries.
    """
    original,=_blocks(bound['clsf_bytes'])
    tool=bound['tool']
    p=tool['parameters']
    header=[s for _,s in original[:4]]
    require(header==[s for _,s in batch[:4]] and header[3]=='$$ centerline data'
            and header[1].startswith('TLDATA/'),'ORDERED_HEADER_CHANGED')
    frame=_frame(header[2])
    load='LOAD/TOOL,%s,ADJUST,%s'%(p['TlNumberBuilder'],p['TlAdjRegBuilder'])
    single=[s for _,s in original[4:-1]]
    live=batch[4:-1]
    require(single and single[0]==load,'MISSING_SINGLE_TOOL_LOAD')
    loaded=bool(live and live[0][1]==load)
    if loaded:
        live=live[1:]
    else:
        require(previous_tool==model._digest(tool),'MISSING_TOOL_CHANGE')
    require(not any(s.startswith(('LOAD/','SELECT/','MSYS/','TLDATA/')) for _,s in live),
            'UNSUPPORTED_MODAL_CHANGE')
    single=single[1:]
    commands=[s for _,s in live]
    # Search whole lines including modal records. Reject repeated or truncated cores.
    needle='\n'+'\n'.join(single)+'\n'
    text='\n'+'\n'.join(commands)+'\n'
    pos=text.find(needle)
    require(pos>=0 and text.rfind(needle)==pos,'ORDERED_OPERATION_MISMATCH')
    offset=text.count('\n',0,pos)
    core=live[offset:offset+len(single)]
    require([s for _,s in core]==single,'ORDERED_OPERATION_MISMATCH')
    indexes=[i for i,s in enumerate(single) if s.startswith('GOTO/')]
    require(len(indexes)>=2 and indexes[-1]==len(single)-1,'UNSUPPORTED_PATH_END')
    first,last=core[indexes[0]],core[indexes[-1]]
    before=live[:offset]
    # The current source's first GOTO is included only as an actual terminal
    # record, and never as a move starting at a previous block's last point.
    prefix=before+core[:indexes[0]+1] if before else []
    suffix=live[offset+len(single):]
    return PathBlock(frame,frame.world(_point(first[1],first=True)),frame.world(_point(last[1])),
                     first,last,prefix,[last]+suffix if suffix else [],loaded,
                     any(s.startswith('CUTCOM/') for s in commands))


def _chain(lines,frame,diameter):
    """Parse one continuous region of the same TOOL PATH block, without fabricated records."""
    start=None
    circle=None
    mode=None
    moves=[]
    for n,s in lines:
        if s.startswith(('GOTO/','FROM/')):
            require(start is None or not s.startswith('FROM/'),'REPEATED_LINK_ORIGIN')
            point=_point(s)
            if start is not None:
                require(mode in ('RAPID','FEED'),'UNSPECIFIED_LINK_MODE')
                curve=model._circle(circle,start,point,diameter,frame.world) if circle else None
                moves.append(Move((begin,n),curve['kind'] if curve else mode,
                                  frame.world(start),frame.world(point),curve))
            start,begin=point,n
            circle=None
            if mode=='RAPID':
                mode=None
        elif s=='RAPID':
            require(circle is None and mode!='RAPID','INVALID_LINK_RAPID')
            mode='RAPID'
        elif s.startswith('FEDRAT/MMPM,'):
            require(circle is None and mode!='RAPID' and model._coordinates([s[12:]])[0]>0,
                    'UNVERIFIED_LINK_FEED')
            mode='FEED'
        elif s.startswith('CIRCLE/'):
            require(start is not None and circle is None and mode=='FEED','UNVERIFIED_LINK_ARC')
            circle=s
        else:
            raise ValueError('UNSUPPORTED_LINK_RECORD')
    require(moves and lines[-1][1].startswith('GOTO/') and circle is None,'INCOMPLETE_LINK')
    return moves


def _parse(pair,a,b,diameter):
    pair.start,pair.end=a.end,b.start
    pair.lines=(a.last[0],b.first[0])
    if a.frame!=b.frame:
        pair.hold('FRAME_CHANGE')
    if b.loaded:
        pair.hold('TOOL_LOAD')
    if a.compensation or b.compensation:
        pair.hold('CUTTER_COMPENSATION')
    if not a.suffix and not b.prefix:
        pair.hold('NO_LINK_MOTION')
        pair.hold('ENDPOINT_DISCONTINUITY' if pair.start!=pair.end else 'COINCIDENT_ENDPOINTS')
        return
    if a.frame!=b.frame:
        return
    for records in (a.suffix,b.prefix):
        if not records:
            continue
        moves=_chain(records,a.frame,diameter)
        if pair.moves and pair.moves[-1].end!=moves[0].start:
            pair.hold('LINK_JOIN_GAP')
        pair.moves.extend(moves)
    if pair.moves[0].start!=pair.start:
        pair.hold('LINK_START_MISMATCH')
    if pair.moves[-1].end!=pair.end:
        pair.hold('LINK_END_MISMATCH')
    if not any(m.curve or m.start!=m.end for m in pair.moves):
        pair.hold('NO_LINK_DISPLACEMENT')
    pair.complete=not any(c in pair.reasons for c in
        ('LINK_START_MISMATCH','LINK_END_MISMATCH','LINK_JOIN_GAP','NO_LINK_DISPLACEMENT'))


def _policy(pair,left,right,capture):
    a,b=left['source'],right['source']
    if a is None or b is None:
        pair.hold('UNBOUND_OPERATION')
        return
    if any(a[k]!=b[k] for k in ('tool_tag','tool_source_id')):
        pair.hold('TOOL_CHANGE')
    if any(a[k]!=b[k] for k in ('plan_sha256','assembly_readback_sha256')):
        pair.hold('ASSEMBLY_CHANGE')
    if a['geometry_tag']!=b['geometry_tag']:
        pair.hold('GEOMETRY_PARENT_CHANGE')
    if (left['support']!=right['support'] or a['program_tag']!=b['program_tag']
            or a['program_id']!=b['program_id']):
        pair.hold('RECLAMP_OR_PROGRAM_CHANGE')
    if any(a[k]!=b[k] for k in ('part_tags','guard_tags')):
        pair.hold('CHECK_GEOMETRY_CHANGE')
    if a['cutter_compensation'] or b['cutter_compensation']:
        pair.hold('CUTTER_COMPENSATION')
    for row in (left,right):
        if row['support']['status']!='REFERENCE_ONLY':
            pair.hold('SUPPORT_'+row['support']['status'])
        for code in row['missing']:
            if code!='MISSING_CLEARANCE_REQUIREMENT':
                pair.hold(code)
        if row['fixture_envelope'].get('live_stage_readback') is not True:
            pair.hold('NO_LIVE_ASSEMBLY_READBACK')
    if capture is None:
        pair.hold('ARCHIVE_WITHOUT_LINK_CAPTURE')


def _same_setup(capture,left,right,evidence):
    """Compare the two QC observations and reread the persistent guard after the group export."""
    import WorkbenchFixtureCapture as reader
    part,nx=capture.part,capture.nx
    a,b=(capture._rows[r['name']] for r in (left,right))
    require(isinstance(a,dict) and isinstance(b,dict),'MISSING_NATIVE_OBSERVATION')
    require(a['readings']==b['readings'] and a['plate_reference']==b['plate_reference'],
            'GUARD_SHAPE_CHANGED')
    require(a['original']['frame']==b['original']['frame'],'FRAME_CHANGE')
    require(a['original']['parents']==b['original']['parents'],'OPERATION_PARENT_CHANGE')
    guards={g['tag']:list(g['bounds_mm']) for g in a['readings']}
    require(guards.keys()<=capture._bodies,'TRANSIENT_GUARD_ONLY')
    bodies={reader._tag(body):body for body in part.Bodies}
    require(bodies.keys()==capture._bodies and all(
        reader.capture_guard(part,nx,bodies[g['tag']])==g for g in a['readings']),'GUARD_SHAPE_CHANGED')
    for row,saved,bound in zip((left,right),(a,b),evidence):
        op=capture._by_name[row['name']]
        finding=row['fixture_envelope']
        require(finding['segment_coverage']['status']=='ALL_MODELED_COMPONENTS'
                and finding['guards']==[dict(tag=t,bounds_mm=v) for t,v in guards.items()]
                and saved['original']==reader._original(part,nx,op,bound['clsf_bytes'])
                and saved['assembly']==model._digest(bound['tool'])
                and gouge.live_stage_match(part,reader._parents(op,nx)[2],bound['tool']),
                'INCOMPLETE_LIVE_BINDING')
    return model._guards(evidence[0]['replay'],guards)


def _bounds(pair,axis,tool,boxes):
    reasons=[]
    profiles=model._profiles(tool,reasons)
    require(not reasons and set(profiles)=={'cutter','shank','transition','holder'},
            'UNVERIFIED_LINK_ASSEMBLY')
    result=[]
    expected=sum(len(v) for v in profiles.values())*len(boxes)
    for move in pair.moves:
        minima={}
        witness=None
        evaluations=0
        for component,sections in profiles.items():
            for index,(start,end,radius) in enumerate(sections):
                lo=[min(d*start,d*end) if d else -radius for d in axis]
                hi=[max(d*start,d*end) if d else radius for d in axis]
                for tag,box in boxes.items():
                    if move.curve:
                        gap=model._arc_gap(move.curve,lo,hi,box,axis)
                    elif move.mode=='RAPID':
                        # Bound the entire coordinate hull, without assuming a
                        # controller-specific straight rapid or axis sequencing.
                        gap=max(max(min(x,y)+lo[i]-box[i+3],box[i]-max(x,y)-hi[i])
                                for i,(x,y) in enumerate(zip(move.start,move.end)))
                    else:
                        gap=model._gap(move.start,move.end,lo,hi,box)
                    minima[component]=min(gap,minima.get(component,gap))
                    if witness is None or gap<witness[0]:
                        witness=(gap,component,index,tag)
                    evaluations+=1
        require(minima.keys()==profiles.keys() and evaluations==expected and witness is not None
                and witness[0]==min(minima.values()),'INCOMPLETE_LINK_BOUNDS')
        result.append(({k:model._lower_float(v) for k,v in minima.items()},witness[1:]))
    # No partial publication if the last record was invalid.
    pair.lower_bound_mm=min(min(row.values()) for row,_ in result)
    for move,(values,witness) in zip(pair.moves,result):
        move.bounds,move.witness,move.evaluations=values,witness,expected


def _inspect(folder,proof,report,*,capture=None,extra_export=None):
    from WorkbenchCurrent import source_entries
    rows=report['operations']
    pairs=[Connection(a['name'],b['name']) for a,b in zip(rows,rows[1:])]
    stage_raw=(folder/'stages.json').read_bytes()
    binding.check_extension(report,proof,_sha(stage_raw))
    stage=json.loads(stage_raw)
    require(stage['operations']==report['expected'],'LINK_ORDER_CHANGED')
    for pair,left,right in zip(pairs,rows,rows[1:]):
        _policy(pair,left,right,capture)
    try:
        raw=_phase(folder,stage)
        anchor=folder/'before_labels.cls' if capture is None else extra_export
        require(anchor.is_file() and not anchor.is_symlink(),'MISSING_REPEAT_EXPORT')
        require(anchor.read_bytes()==raw,'REPEAT_EXPORT_CHANGED')
        blocks=_blocks(raw)
        require(len(blocks)==len(rows) and all(
            block[0][1].split(',')[0]=='TOOL PATH/'+row['name'] for block,row in zip(blocks,rows)),
            'ORDERED_INVENTORY_CHANGED')
    except (OSError,ValueError,TypeError,KeyError,IndexError) as exc:
        for pair in pairs:
            pair.hold(_code(exc))
        return pairs
    entries=source_entries(stage)
    aligned=[]
    previous=None
    for row,block in zip(rows,blocks):
        try:
            evidence,src=binding._export(folder,stage,entries,proof,row['name'])
            require(src==row['source'],'OPERATION_EVIDENCE_CHANGED')
            parsed=_align(block,evidence,previous)
            previous=model._digest(evidence['tool'])
            aligned.append((parsed,evidence,None))
        except (OSError,ValueError,TypeError,KeyError,IndexError,ArithmeticError) as exc:
            previous=None
            aligned.append((None,None,_code(exc)))
    if aligned and aligned[0][0] and aligned[0][0].prefix and pairs:
        pairs[0].hold('UNVERIFIED_INITIAL_MOTION')
    if aligned and aligned[-1][0] and aligned[-1][0].suffix and pairs:
        pairs[-1].hold('UNVERIFIED_FINAL_MOTION')
    for pair,left,right,first,last in zip(pairs,rows,rows[1:],aligned,aligned[1:]):
        a,ea,error_a=first
        b,eb,error_b=last
        if error_a or error_b:
            for reason in (error_a,error_b):
                if reason:
                    pair.hold(reason)
            continue
        try:
            tool=ea['tool']
            _parse(pair,a,b,model._mm(tool['parameters']['TlDiameterBuilder']))
            if pair.complete and not pair.reasons:
                boxes=_same_setup(capture,left,right,(ea,eb))
                _bounds(pair,a.frame.axis,tool,boxes)
        except Exception as exc:
            pair.hold(_code(exc))
    return pairs


def archive(folder):
    """Read only current-session receipts and the authenticated final ordered CLSF."""
    folder=Path(folder)
    report=gouge.fixture_replay(folder)
    proof=json.loads((folder/'current_full'/'checks.json').read_bytes())
    return _inspect(folder,proof,report)


def describe(pairs):
    """Human-readable audit only. No machine permission or change to the R5 contract."""
    yield 'REVIEW_REQUIRED | PHYSICAL_FIXTURE_UNVERIFIED | MACHINE_MOTION_UNVERIFIED | NO_RELEASE'
    yield (f'adjacent pairs {len(pairs)} | explicit chains {sum(p.complete for p in pairs)}'
           f' | modeled chains {sum(p.lower_bound_mm is not None for p in pairs)}')
    for pair in pairs:
        reason=','.join(pair.reasons) if pair.reasons else 'MODELED_ONLY'
        if pair.lower_bound_mm is not None and pair.lower_bound_mm<=0:
            reason='ENVELOPE_INTERFERENCE'
        positions=tuple(float(v) for v in pair.start),tuple(float(v) for v in pair.end)
        yield (f'{pair.previous} -> {pair.current} | ordered lines {pair.lines} | nominal ABS mm {positions}'
               f' | explicit chain {pair.complete} | {reason} | lower mm {pair.lower_bound_mm}')
        for i,m in enumerate(pair.moves,1):
            yield (f'  {i} | lines {m.lines} | {m.mode} | {tuple(map(float,m.start))}'
                   f' -> {tuple(map(float,m.end))} | modeled lower mm {m.bounds or "UNVERIFIED"}'
                   f' | evaluations {m.evaluations} | limiting component, section, guard {m.witness}')


def collect(capture,proof,report,out):
    """Only called by the owner's opt-in --links run, before names change or the context closes."""
    out=Path(out)
    target=out/'fixture_links.cls'
    log=out/'fixture_links.txt'
    require(gouge._fixture_capture.get() is capture and capture._sealed and not capture._closed
            and capture._report_digest==model._digest(report) and report['scope']=='CURRENT_SESSION'
            and not target.exists() and not log.exists(),'NEW_LINK_CAPTURE_REQUIRED')
    capture._context()
    nx=capture.nx
    checks=capture.folder/'current_full'/'checks.json'
    original=checks.read_bytes()
    require(model._digest(json.loads(original))==model._digest(proof),'CHANGED_NATIVE_PROOF')
    capture.part.CAMSetup.OutputClsf(list(capture.ops),'CLSF_STANDARD',str(target),nx.CAM.CAMSetup.OutputUnits.Metric)
    capture._context()
    require(checks.read_bytes()==original and tuple((op.Name,int(op.Tag)) for op in capture.ops)
            ==capture._order,'CHANGED_NATIVE_REPLAY')
    pairs=_inspect(capture.folder,proof,report,capture=capture,extra_export=target)
    headers=['ordered SHA256 '+_sha(target.read_bytes()),'stages SHA256 '+report['stages_sha256'],
             'checks SHA256 '+report['checks_sha256'],'R5 canonical SHA256 '+model._digest(report)]
    data=('\n'.join([*headers,*describe(pairs)])+'\n').encode('utf8')
    with log.open('xb') as stream:
        stream.write(data)
    print('XC_FIXTURE_LINKS_SHA256 '+_sha(data),flush=True)
    return pairs
