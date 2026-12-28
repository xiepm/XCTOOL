"""Supplement WorkbenchCurrent.replay_valid with same-session identity and raw export evidence.

This reader neither changes receipts nor transfers verification across a reopen.
The live caller retains the original verdict and requires a second matching read.
"""
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re

from WorkbenchFixtureBinding import require,_tag
import WorkbenchFixtureCapture as capture
import WorkbenchP4Recheck as qc


@dataclass(frozen=True)
class Selection:
    part:int
    operation:int
    workpiece:int
    guard:int
    parents:tuple


def observe(part,nx,op,body,guards):
    """Call on each side of check_import, while the source and selected solids still exist."""
    if guards is None:
        return None  # an undo-scoped directional guard needs a witness inside check_import
    parts=nx.Session.GetSession().Parts
    require(parts.Work and parts.Display and capture._tag(parts.Work)==capture._tag(part)
            ==capture._tag(parts.Display),'ACTIVE_PART_CHANGED')
    guard,=guards
    work,check=(capture._native_body(part,obj,nx) for obj in (body,guard))
    tags=[capture._tag(b) for b in part.Bodies]
    require(work!=check and tags.count(work)==tags.count(check)==1
            and capture._tag(op.OwningPart)==capture._tag(part),'FOREIGN_OR_ALIAS_SELECTION')
    return Selection(part.Tag,capture._tag(op),work,check,capture._identity(capture._parents(op,nx)))


def _raw(path):
    require(path.resolve()==path and not path.is_symlink() and path.is_file()
            and path.stat().st_size<=2**21,'MISSING_OR_UNBOUNDED_FILE '+path.name)
    return path.read_bytes()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _identity(part,operation,record):
    require(all(type(record[key]) is list and len(record[key])==1 for key in ('part_tags','guard_tags')),
            'AMBIGUOUS_SELECTION')
    work,=record['part_tags']
    guard,=record['guard_tags']
    values=record['parent_readback']
    require(len(values)==4 and all(len(v)==4 and _tag(v[1]) and _tag(v[3]) for v in values)
            and [p[0] for p in values]==record['parents'] and all(p[:2]==p[2:] for p in values[2:]),
            'PARENT_READBACK_CHANGED')
    # Import can own a different temporary program or method. Compare the *source*
    # parents across reads, not the tags of distinct temporary verification objects.
    parents=tuple((p[0],p[1]) for p in values)
    tags=(part,operation,work,guard,record['gouge']['tag'],*(p[1] for p in parents))
    require(all(map(_tag,tags)) and len(set(tags))==len(tags),'TAG_ALIAS_OR_MISSING')
    return Selection(part,operation,work,guard,parents)


def _roundtrip(root,name,entry,record):
    """Hash the actual three files. Bind both QC headers before canonical() hides their names."""
    def read(role):
        data=_raw(root/(name+'_'+role+'.cls'))
        require(_sha(data)==record[role+'_sha256'],'FILE_DIGEST_CHANGED '+role)
        return data
    source,verification,returned=map(read,('source','verification','returned'))
    tool=record['parents'][2]
    text=source.decode('gb18030').replace('\r\n','\n').replace('\r','\n')
    header='TOOL PATH/'+name+',TOOL,'+tool
    qc_header='TOOL PATH/QC_'+name+',TOOL,'+tool
    require(text.splitlines()[0]==header and returned.decode('gb18030').splitlines()[0]==qc_header,
            'SOURCE_OR_QC_HEADER_CHANGED')
    expanded,cycle=qc.cycle_motion(text,entry.get('segment'))
    expected=expanded.replace(header,qc_header,1)
    require(record['cycle']==cycle and verification==expected.replace('\n','\r\n').encode('gb18030')
            and qc.canonical(expected)==qc.canonical(returned.decode('gb18030'))
            and type(record['motions']) is int
            and record['motions']==sum(s.startswith('GOTO/') for s in expected.splitlines())>=2,
            'QC_ROUNDTRIP_CHANGED')
    require(record['source']==name and record['gouge']['name']=='QC_'+name
            and record['passed'] is True and record['matched'] is True and record['production_release'] is False
            and not record.get('error') and type(record['import_code']) is int and record['import_code']==0
            and type(record['cut_length']) in (int,float) and math.isfinite(record['cut_length'])
            and record['cut_length']>0,'UNVERIFIED_QC_RECORD')
    return source


def _files(folder,stage,name,record,part):
    import WorkbenchCurrent as current
    import WorkbenchGouge as gouge
    require(re.fullmatch('[A-Za-z0-9_.-]+',name) and name not in ('.','..'),'BAD_OPERATION_KEY')
    entry,=[e for e in current.source_entries(stage) if e['name']==name]
    identity=_identity(part,entry['gouge']['tag'],record)
    require(current.replay_valid(name,record,identity.workpiece)
            and record['original_clsf']==record['source_sha256']==record['after_sha256'],
            'REPLAY_OR_AFTER_UNBOUND')
    root=folder/'current_full'
    source=_roundtrip(root,name,entry,record)
    after=_raw(root/(name+'_after.cls'))
    require(after==source,'AFTER_FILE_CHANGED')
    evidence=dict(stages=stage,entry=entry,replay=record,clsf_bytes=source,after_bytes=after)
    if 'clsf_sha256' not in entry:
        evidence['before_bytes']=_raw(root/(name+'_before.cls'))
    gouge.stage_evidence(name,identity.operation,evidence)
    if 'full' in entry:
        prior=entry['full']
        require(isinstance(prior,dict) and _identity(part,identity.operation,prior)==identity
                and prior['source']==name and prior['source_sha256']==record['source_sha256'],
                'SAME_SESSION_IDENTITY_CHANGED')
    return entry,identity,source


def check_current(folder,stage,name,record,before,after):
    """Additional live predicate, including actual selected entities. Never anchor on the record alone."""
    require(isinstance(before,Selection) and before==after,'SELECTION_UNOBSERVED_OR_CHANGED')
    _,identity,_=_files(Path(folder).resolve(),stage,name,record,before.part)
    require(identity==before,'SAME_SESSION_IDENTITY_CHANGED')
    return True


def valid(folder,stage,name,record,before,after):
    """Boolean adapter for the original passed/pending branch. Unsupported data stays pending."""
    try:
        return check_current(folder,stage,name,record,before,after)
    except (OSError,KeyError,ValueError,IndexError,TypeError,AttributeError,ArithmeticError):
        return False


def check_archived(folder,stage,name,record,part):
    """Offline comparison for entries carrying a separate, earlier csv_full same-session import."""
    folder=Path(folder).resolve()
    entry,_,source=_files(folder,stage,name,record,part)
    prior=entry.get('full')
    require(isinstance(prior,dict),'NO_INDEPENDENT_SESSION_SELECTION')
    require(_roundtrip(folder/'csv_full',name,entry,prior)==source,'EARLIER_SOURCE_CHANGED')
    return True


def archive(folder,*,stages_sha256,checks_sha256):
    """Require independent pins. Return a diagnostic outcome for every operation, including missing ones."""
    path=Path(folder).resolve()
    info=json.loads(_raw(path/'current.json'))
    raw=_raw(path/'stages.json')
    checks=_raw(path/'current_full/checks.json')
    require(stages_sha256==info['stages_sha256']==_sha(raw)
            and checks_sha256==info['replay']['sha256']==_sha(checks),'ARCHIVE_DIGEST_CHANGED')
    stage,proof=json.loads(raw),json.loads(checks)
    names=info['operations']
    passed,pending=info['replay']['passed'],info['replay']['pending']
    require(names and len(names)==len(set(names)) and names==stage['operations']==proof['expected']
            and set(names)==set(proof['checks']) and proof['scope']=='current_session_3d_replay'
            and passed==[k for k in names if proof['checks'][k]['verified'] is True]
            and pending==[k for k in names if k not in passed]
            and proof['reopened'] is False and info['production_release'] is False
            and stage['production_release'] is False and proof['production_release'] is False,
            'INVALID_SESSION_SCOPE')
    findings=[]
    for name in names:
        try:
            record=proof['checks'][name]
            require(record['verified'] is True and name in info['replay']['passed']
                    and name not in info['replay']['pending'],'ORIGINAL_REPLAY_PENDING')
            check_archived(path,stage,name,record,info['part_tag'])
            reason='ARCHIVED_EXPORTS_AND_SELECTION_MATCH'
        except (OSError,KeyError,ValueError,IndexError,TypeError,AttributeError,ArithmeticError) as exc:
            reason=str(exc) if isinstance(exc,ValueError) else type(exc).__name__
        findings.append((name,reason))
    return findings


def returned(host,token,seal,anchor):
    """Read an already verified R11 capture. Do not graft observations onto a different trial."""
    from WorkbenchInterference import _digest
    require(host.verify_return(token,seal,anchor) is True,'UNVERIFIED_RETURN')
    root=host.BASE/'software'/token/'output/capture'
    folder,=[p for p in (root/host.KEY/'reports/Current').glob('XC_*') if p.is_dir()]
    info=json.loads(_raw(folder/'current.json'))
    stage=json.loads(_raw(folder/'stages.json'))
    proof=json.loads(_raw(folder/'current_full/checks.json'))
    report=json.loads(_raw(root/'fixture_replay.json'))
    raw=[line[3:].split(' | ',1) for line in _raw(root/'qc_readings.txt').decode('utf8').splitlines()
         if line.startswith('QC ')]
    prefix='  Named operation '
    named=[json.loads(line[len(prefix):]) for line in _raw(root/'before_close.txt').decode('utf8').splitlines()
           if line.startswith(prefix)]
    require([k for k,_ in raw]==info['operations']==[r['name'] for r in report['operations']]
            and len(named)==len(raw) and proof['reopened'] is False,'CAPTURE_ORDER_CHANGED')
    result=[]
    for (name,text),now,row in zip(raw,named,report['operations']):
        item=json.loads(text)
        require(isinstance(item,dict),'NO_NATIVE_QC_WITNESS '+name)
        original=item['original']
        record=proof['checks'][name]
        _,selection,_=_files(folder,stage,name,record,info['part_tag'])
        src=row['source']
        require(original['tag']==selection.operation==now['tag']==src['operation_tag']
                and original['name']==name and now['name']==info['labels'][name]
                and original['frame']==now['frame'] and item['parents']==record['parent_readback']
                and original['parents']==[p[:2] for p in item['parents']]
                and [p[1] for p in now['parents']]==[p[1] for p in original['parents']]
                and [r['tag'] for r in item['readings']]==[selection.guard]==src['guard_tags']
                and src['part_tags']==[selection.workpiece]
                and item['source']==record['source_sha256']==src['source_sha256']
                and item['assembly']==src['assembly_readback_sha256']
                and item['allowances']==record['allowances'] and item['qc']==_digest(record['gouge']),
                'CAPTURE_SELECTION_CHANGED '+name)
        result.append((name,selection))
    require(host.verify_return(token,seal,anchor) is True,'CHANGED_RETURN')
    return result


def reopened_reference(op,nx,evidence,body,guards):
    """Map the saved identities via the R4 checks. A new live check is always required."""
    from WorkbenchFixtureBinding import reopened
    result=reopened(op,nx,evidence)
    require(result.get('clearance_reused') is False and result.get('reasons')==['REOPEN_REQUIRES_FRESH_REPLAY']
            and 'identity_mapping' in result,'REOPEN_IDENTITY_UNVERIFIED')
    mapping=result['identity_mapping']
    source=json.loads(evidence['reopen']['checks_bytes'])['checks'][mapping['process_id']]
    old=mapping['previous']
    require(source['part_tags']==[old['workpiece']] and source['guard_tags']==[old['guard']],
            'SAVED_SELECTION_CHANGED')
    new=observe(op.OwningPart,nx,op,body,guards)
    require(new and mapping['current']==dict(operation=new.operation,workpiece=new.workpiece,guard=new.guard,
            program=new.parents[0][1],tool=new.parents[2][1],geometry=new.parents[3][1]),
            'REOPEN_SELECTION_CHANGED')
    return result
