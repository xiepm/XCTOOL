"""Read-only audit of adjacent operation evidence in private NX coupon runs.

Run with python -B -X utf8 scripts/verify_fixture_gaps.py RUN [RUN ...].
Exit 1 means review still required, 2 means incomplete or inconsistent inputs.
This archive-only command has no release mode. It never opens a PRT or IPW.
"""
import argparse
from dataclasses import dataclass,field
import hashlib
import json
from pathlib import Path,PureWindowsPath
import re
import sys

if __name__=='__main__':
    sys.dont_write_bytecode=True
    sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p)
                  for p in ('src','runtime/xc','runtime/p08','runtime/xc/validation')]

import WorkbenchFixtureLinks as links
from WorkbenchFixtureEvents import register_issues
import WorkbenchGouge as gouge
from WorkbenchFixtureBinding import require
from WorkbenchInterference import _digest
from WorkbenchProcess import verify_headers


ERRORS=(OSError,ValueError,KeyError,IndexError,TypeError,AttributeError,ArithmeticError)
FIELDS={1038:'Tool Number',1040:'Tool Length Adjust Register',1041:'Tool Cutcom Register',
        230:'Cutcom Type',233:'Cutcom Register',234:'Cutcom Register Output Flag',235:'Cutcom Plane Output Flag'}
REQUESTS={
    'ORDER':'核对同批 stages、current、checks、parameters 的摘要和工序向量。按原工序分别导出 QC 前后刀位。',
    'LINK':'用 GetTransitionPathOperation 查询已有过渡对象。用 CAMSetup.OutputClsf 分别输出已有过渡、整组和单道 CLSF_STANDARD 公制刀位。'
           '若仍缺段，另取有工序归属的连续原生移动事件，含起止位置、刀轴、坐标系、运动模式和曲线定义。',
    'LOAD':'补原生换刀或重装事件，包括前刀退至换刀位、换刀时的运动及状态、后刀到达起点。LOAD 指令只记录选择。',
    'CUTCOM':'核对 ToolChangeSetting、UF Param 刀具 1038/1040/1041、工序 230/234/235 及逐次 CUTCOM。233 仅作历史对照。'
             '另核对控制器实际偏置表与生效区间、补偿后的完整轨迹。寄存器号不代表偏置量。',
    'FRAME':'补换装前后程序组、工件、支承、MCS 和坐标变换，含转位及重夹的连续运动。',
    'TOOL':'同会话回读 MachineTool 父刀、刀柄各段、安装偏置及刀杆。对照实装清单、实测伸出量和刀杆来源。',
    'GUARD':'从实际 QC builder 导出 PartGeometry/CheckGeometry 的全部实体、装配变换及支承关联，'
            '补真实夹具、压板、夹爪与工件定位实证及要求间隙。虚拟底板不能代替。',
    'MACHINE':'另核进场、最终退出、完整机床轴运动与独立验证。CLSF 的名义刀位不能证明机床动作。',
}


def _limit(path):
    require(path.suffix in ('.json','.cls') and not path.is_symlink() and path.resolve()==path
            and path.is_file() and path.stat().st_size<=2*1024**2,'MISSING_REDIRECTED_OR_LARGE_FILE')


def _read(path):
    _limit(path)
    return path.read_bytes()


def _json(path):
    return json.loads(_read(path))


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _error(exc):
    return str(exc) if re.fullmatch('[A-Z_0-9]+',str(exc)) else type(exc).__name__


@dataclass
class Observation:
    name:str
    label:str=''
    source:dict=field(default_factory=dict)
    support:dict=field(default_factory=dict)
    holder:str='UNKNOWN'
    sections:int=0
    shank:str='UNKNOWN'
    registers:dict=field(default_factory=dict)
    cutcom:list=field(default_factory=list)
    faults:list=field(default_factory=list)
    missing:list=field(default_factory=list)


@dataclass
class Boundary:
    connection:links.Connection
    motion:str
    compensation:str
    records:list
    needs:tuple
    gaps:tuple


@dataclass
class Audit:
    run:Path
    names:list=field(default_factory=list)
    case:str=''
    kind:str=''
    phase:str=''
    identity:dict=field(default_factory=dict)
    fixture:str='UNKNOWN'
    observations:list=field(default_factory=list)
    boundaries:list=field(default_factory=list)
    errors:list=field(default_factory=list)


def _commands(observation,block):
    """Keep exact lines. Pair ON/OFF within the block, never assume the inherited initial mode."""
    active=None
    for n,text in block:
        if not text.startswith('CUTCOM'):
            continue
        observation.cutcom.append((n,text))
        if text=='CUTCOM/OFF':
            if active is None:
                observation.faults.append('CUTCOM_OFF_WITHOUT_ON')
            active=None
            continue
        match=re.fullmatch(r'CUTCOM/(LEFT|RIGHT),([0-9]+),XYPLAN',text)
        if not match:
            observation.faults.append('UNSUPPORTED_CUTCOM')
            continue
        if active is not None:
            observation.faults.append('REPEATED_CUTCOM_ON')
        active=int(match[2])
        if observation.registers:
            observation.faults.extend(register_issues(observation.registers,active))
    if active is not None:
        observation.faults.append('CUTCOM_OFF_MISSING')
    if observation.registers and bool(observation.registers[230])!=bool(observation.cutcom):
        observation.faults.append('CUTCOM_MODE_MISMATCH')
    if observation.source and bool(observation.cutcom)!=observation.source['cutter_compensation']:
        observation.faults.append('ORDERED_CUTCOM_DIFFERS_FROM_SOURCE')


def _registers(op,item,tool):
    require(item['id']==item['record']['name']==op.name and item['label']==op.label
            and item['record']['tool_id']==op.source['tool_source_id']
            and item['record']['tool']==tool['name'],'PARAMETER_PARENT_CHANGED')
    result={}
    for field_id,title in FIELDS.items():
        matches=[r for r in item['native'] if r.get('id')==field_id]
        require(len(matches)==1,'AMBIGUOUS_OR_MISSING_UF_'+str(field_id))
        row=matches[0]
        require(row['name']==title and row['type']==3 and type(row.get('value')) is int,
                'UNREAD_UF_'+str(field_id))
        if field_id in (1038,1040,1041):
            require(row.get('inherited') is True,'TOOL_REGISTER_NOT_INHERITED_'+str(field_id))
        result[field_id]=row['value']
    p=tool['parameters']
    require((result[1038],result[1040])==(p['TlNumberBuilder'],p['TlAdjRegBuilder']),
            'LOAD_REGISTER_MISMATCH')
    return result


def _observe(row,stage,info,block,item):
    name=row['name']
    op=Observation(name,info['labels'][name],row['source'] or {},row['support'],missing=list(row['missing']))
    if not op.source:
        op.faults.extend(['UNBOUND_OPERATION',*row['fixture_envelope']['reasons']])
    else:
        try:
            src=op.source
            tools=[t for t in stage['tools'] if t['source_id']==src['tool_source_id']]
            require(len(tools)==1,'AMBIGUOUS_TOOL_SOURCE')
            tool=tools[0]
            require(_digest(dict(tool,tag=src['tool_tag']))==src['assembly_readback_sha256']
                    and tool['assembly']['plan_sha256']==src['plan_sha256'],'ASSEMBLY_CHANGED')
            assembly=tool['assembly']
            if (src['assembly_sources_recorded'] and assembly.get('native_verified') is True
                    and assembly.get('builder_readback_matches') is True and assembly.get('holder',{}).get('sections')):
                op.holder='CATALOG_MODEL_ONLY'
                op.sections=len(assembly['holder']['sections'])
            else:
                op.missing.append('HOLDER_MODEL_UNVERIFIED')
            op.shank=(tool.get('source_metadata') or {}).get('shank_policy') or 'UNKNOWN'
            if item is None:
                op.faults.append('NATIVE_REGISTERS_UNAVAILABLE')
            else:
                op.registers=_registers(op,item,tool)
        except ERRORS as exc:
            op.faults.append(_error(exc))
    _commands(op,block)
    return op


def _pair(pair,left,right,blocks,fixture):
    """No conversion from the separation of two endpoints into a machine movement."""
    if not pair.lines:
        state='UNBOUND'
    elif 'NO_LINK_MOTION' in pair.reasons:
        state='ABSENT'
    elif pair.complete and pair.moves:
        state='EXPLICIT_CHAIN'
    else:
        state='PARTIAL_OR_UNSUPPORTED'
    events=[]
    if pair.lines:
        a,b=pair.lines
        events=[(n,s) for block in blocks for n,s in block if a<n<b and
                s.startswith(('LOAD/','RAPID','FEDRAT/','CUTCOM','FROM/','GOTO/','CIRCLE/','END-OF-PATH'))]
    gaps=[*pair.reasons,*left.faults,*right.faults,*left.missing,*right.missing,
          'PHYSICAL_ASSEMBLY_UNVERIFIED','PHYSICAL_FIXTURE_UNVERIFIED','MACHINE_MOTION_UNVERIFIED']
    if fixture=='virtual_test_plate':
        gaps.append('VIRTUAL_TEST_PLATE')
    # A command inside an operation is not proof of the modal state on an
    # absent link, even if its final CUTCOM was OFF.
    if not pair.lines:
        scope='UNKNOWN'
    elif any(text.startswith('CUTCOM') for _,text in events):
        scope='BOUNDARY_COMMAND'
    elif left.cutcom or right.cutcom:
        scope='ADJACENT_BLOCK_ONLY'
    else:
        scope='NO_COMMAND_OBSERVED'
    if scope!='NO_COMMAND_OBSERVED' or any('CUTCOM' in g for g in gaps):
        gaps.append('EFFECTIVE_COMPENSATION_UNKNOWN')
    needs=[]
    if left.faults or right.faults or state=='UNBOUND':
        needs.append('ORDER')
    if state!='EXPLICIT_CHAIN':
        needs.append('LINK')
    if 'TOOL_CHANGE' in gaps or 'TOOL_LOAD' in gaps or 'ASSEMBLY_CHANGE' in gaps or 'MISSING_TOOL_CHANGE' in gaps:
        needs.append('LOAD')
    if 'EFFECTIVE_COMPENSATION_UNKNOWN' in gaps or not left.registers or not right.registers:
        needs.append('CUTCOM')
    if any(reason in gaps for reason in ('RECLAMP_OR_PROGRAM_CHANGE','GEOMETRY_PARENT_CHANGE',
            'CHECK_GEOMETRY_CHANGE','FRAME_CHANGE','SUPPORT_CONFLICT','SUPPORT_MISSING','UNBOUND_OPERATION')):
        needs.append('FRAME')
    return Boundary(pair,state,scope,events,tuple([*needs,'TOOL','GUARD','MACHINE']),tuple(dict.fromkeys(gaps)))


def _ordered_names(rows):
    require(isinstance(rows,list) and rows and len(rows)==len(set(rows))
            and all(re.fullmatch('[A-Za-z0-9_.-]+',x) and x not in ('.','..') for x in rows),
            'INVALID_OPERATION_VECTOR')
    return rows


def _inspect(result):
    root=result.run
    review=_json(root/'review.json')
    result.names=_ordered_names(review['operations'])
    suite=_json(root/'suite.json')
    require(len(suite)==1 and re.fullmatch('[A-Za-z0-9_-]+',suite[0]['key']),'AMBIGUOUS_RUN')
    item=suite[0]
    result.case,result.kind=item['key'],item.get('kind','')
    dest=root/'output'/result.case
    log=_json(dest/'run.json')
    meta=_json(root/'input.json')
    # Compare the recorded locations only. Never open the part or a path
    # copied from a receipt. The whole archive may have moved as a unit.
    if 'receipt' in review:
        require(PureWindowsPath(review['receipt']).parts[-4:]==(root.name,'output',result.case,'run.json'),
                'FOREIGN_RECEIPT')
    if 'argv' in meta:
        args=meta['argv']
        require(PureWindowsPath(args[5]).parts[-2:]==(root.name,'suite.json')
                and PureWindowsPath(args[6]).parts[-2:]==(root.name,'output')
                and PureWindowsPath(args[4])/item['part']==PureWindowsPath(meta['part']),
                'FOREIGN_INVOCATION')
    require(review['production_release'] is False and review['rc']==0 and review['input_unchanged'] is True
            and log['complete'] is True and not log.get('error') and log['stage']==review['stage']=='verify'
            and review['operations']==log['operations']==log['replay']['passed'] and item==log['test']
            and PureWindowsPath(meta['part']).name==item['part']
            and meta['part_sha256']==log['part_sha256'] and all(re.fullmatch('[0-9a-f]{64}',meta[k])
                for k in ('manifest','part_sha256','script')),'UNBOUND_RUN')
    parent=dest/'reports/Current'
    require(parent.resolve()==parent,'REDIRECTED_REPORT_DIRECTORY')
    folders=[p for p in parent.glob('XC_*') if p.is_dir()]
    require(len(folders)==1,'AMBIGUOUS_REPORT_DIRECTORY')
    folder=folders[0]
    info=_json(folder/'current.json')
    stage=_json(folder/'stages.json')
    proof=_json(folder/'current_full/checks.json')
    require(info['operations']==stage['operations']==result.names and info['replay']==log['replay']
            and info['production_release'] is False and info['fixture']==stage['fixture']
            and set(info['labels'])==set(result.names) and len(set(info['labels'].values()))==len(result.names),
            'CURRENT_ORDER_OR_LABELS_CHANGED')
    result.fixture=(stage.get('fixture') or {}).get('model','UNKNOWN')
    result.phase=stage['final_verification']
    require(result.phase in ('original','before','after','cleanup'),'UNKNOWN_FINAL_PHASE')
    _limit(folder/(result.phase+'.cls'))
    raw=links._phase(folder,stage)
    require(raw==_read(folder/'before_labels.cls'),'CHANGED_BEFORE_LABELS')
    named=_read(folder/'named.cls')
    require(info['named_cls_sha256']==_sha(named) and
            verify_headers(raw,named,info['labels'])==info['label_encoding'],'NAMED_PATH_CHANGED')
    blocks=links._blocks(raw)
    require([b[0][1].split(',')[0] for b in blocks]==['TOOL PATH/'+k for k in result.names],
            'ORDERED_BLOCKS_CHANGED')
    # Inspect only small, designated receipts. Missing single-operation files
    # must stay local to the affected comparisons, not disappear from the list.
    for key in result.names:
        for suffix in ('source','before','after'):
            path=folder/'current_full'/(key+'_'+suffix+'.cls')
            if path.exists() or path.is_symlink():
                _limit(path)
    result.identity=dict(manifest=meta['manifest'],part=meta['part_sha256'],script=meta['script'],ordered=_sha(raw),
                         stages=info['stages_sha256'],checks=info['replay']['sha256'])
    report=gouge.fixture_replay(folder)
    require(report['scope']=='ARCHIVE_DIAGNOSTIC' and report['expected']==result.names
            and report['bounded_segments']==0 and report['production_release'] is False,
            'UNEXPECTED_ARCHIVE_SCOPE')
    pairs=links._inspect(folder,proof,report)
    require(len(pairs)==len(result.names)-1 and all(p.lower_bound_mm is None for p in pairs),
            'INCOMPLETE_PAIR_LIST')
    # A bad parameter report cannot turn genuine absence of a link into an
    # apparently verified compensation record or discard the ordered CLSF.
    entries=[None]*len(blocks)
    try:
        params=_read(folder/'parameters.json')
        require(_sha(params)==info['parameters_sha256'],'PARAMETER_HASH_CHANGED')
        table=json.loads(params)
        require(table['production_release'] is False and table['part']==info['part_name']
                and [r['id'] for r in table['operations']]==result.names,'PARAMETER_ORDER_CHANGED')
        entries=table['operations']
        result.identity['parameters']=_sha(params)
    except ERRORS as exc:
        result.errors.append('PARAMETERS_'+_error(exc))
    ops=[_observe(row,stage,info,block,item) for row,block,item in zip(report['operations'],blocks,entries)]
    result.observations=ops
    for op in ops:
        if op.faults:
            result.errors.append(op.name+' '+','.join(op.faults))
    result.boundaries=[_pair(p,ops[i],ops[i+1],blocks[i:i+2],result.fixture) for i,p in enumerate(pairs)]
    for edge in result.boundaries:
        if edge.motion=='UNBOUND':
            result.errors.append(edge.connection.previous+' -> '+edge.connection.current+' UNBOUND_ORDERED_CORE')


def audit(root):
    result=Audit(Path(root).resolve())
    try:
        _inspect(result)
    except ERRORS as exc:
        result.errors.append('UNBOUND_ARCHIVE '+_error(exc))
        result.observations=[Observation(k,faults=['UNBOUND_ARCHIVE']) for k in result.names]
        result.boundaries=[]
        for left,right in zip(result.observations,result.observations[1:]):
            pair=links.Connection(left.name,right.name)
            pair.hold('UNBOUND_OPERATION')
            result.boundaries.append(_pair(pair,left,right,[],result.fixture))
    return result


def _events(records):
    return ' '.join(str(n)+'='+s for n,s in records) or '-'


def describe(report):
    edges=report.boundaries
    yield (f'{report.run.name} {report.kind} {report.case} | {report.phase}.cls | {report.fixture} | '
           f'operations {len(report.names)} | pairs {len(edges)} | '
           f'no explicit motion {sum(e.motion=="ABSENT" for e in edges)} | '
           f'explicit chains {sum(e.motion=="EXPLICIT_CHAIN" for e in edges)} | '
           f'unknown {sum(e.motion in ("PARTIAL_OR_UNSUPPORTED","UNBOUND") for e in edges)}')
    if report.identity:
        yield '  SHA256 '+ ' '.join(k+'='+v for k,v in report.identity.items())
    for message in report.errors:
        yield '  INPUT_REVIEW '+message
    for op in report.observations:
        src=op.source
        if not src:
            yield f'  {op.name} UNBOUND_OPERATION'
            continue
        reg=','.join(f'{k}={v}' for k,v in op.registers.items()) or 'UNKNOWN'
        yield (f'  {op.name} / {op.label} | op {src["operation_tag"]} tool {src["tool_tag"]} {op.holder} '
               f'sections {op.sections} plan {src["plan_sha256"]} shank {op.shank} '
               f'| UF {reg} | CUTCOM {_events(op.cutcom)}')
        yield (f'    program {src["program_id"]}#{src["program_tag"]} geometry {src["geometry_tag"]} '
               f'work {src["part_tags"]} checks {src["guard_tags"]} support {op.support} '
               f'| missing {",".join(op.missing)}')
    for edge in edges:
        p=edge.connection
        yield (f'  {p.previous} -> {p.current} | lines {p.lines} | {edge.motion} '
               f'| ABS mm {tuple(map(float,p.start))} / {tuple(map(float,p.end))} '
               f'| extra moves {len(p.moves)} | CUTCOM {edge.compensation} | need {",".join(edge.needs)}')
        yield '    boundary records '+_events(edge.records)
        yield '    gaps '+','.join(edge.gaps)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--transitions',action='store_true',
                        help='compare ordered declarations and endpoints for every adjacent pair')
    parser.add_argument('runs',type=Path,nargs='+')
    args=parser.parse_args(argv)
    render=describe
    if args.transitions:
        from WorkbenchFixtureTransitionReview import archive_lines
        render=archive_lines
    print('ARCHIVE_DIAGNOSTIC | REVIEW_REQUIRED | NO_RELEASE')
    issues=False
    needed=set()
    count=0
    for path in args.runs:
        report=audit(path)
        issues|=bool(report.errors)
        for line in render(report):
            print(line)
        count+=len(report.boundaries)
        for edge in report.boundaries:
            needed.update(edge.needs)
    print(f'相邻工序对总数 {count}，实物及机床验收未执行。以下为待采证据。')
    for code,note in REQUESTS.items():
        if code in needed or (code=='ORDER' and issues):
            print(code,note)
    return 2 if issues else 1


if __name__=='__main__':
    raise SystemExit(main())
