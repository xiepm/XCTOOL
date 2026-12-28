"""Independent Open40 feed callback sidecar. No CLS comments or motion edits."""
import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import re
import sys

TRACE = 'callbacks.tsv'
FORMAT = 'XC17_FEED_TRACE'
FIELDS = ('path','tool','x','y','z','role','unit','value',
          'engage_unit','engage_value','first_cut_unit','first_cut_value')
Q = Decimal('0.00005')
ROLES = {'ENGAGE':11,'RETRACT':12,'APPROACH':13,'TRAVERSAL':16,'CUT':17,'FIRSTCUT':18,'STEPOVER':19}


def need(ok,message):
    if not ok:
        raise ValueError(message)


def identity(ticket,saved):
    need(re.fullmatch(r'10-batch-[0-9a-f]{12}',ticket) and re.fullmatch('[0-9a-f]{64}',saved),
         '观察身份无效')
    return 'XC17\t'+ticket+'\t'+saved


def observer(path,ticket,saved):
    """Append only to the new *external* sidecar, never to any MOM output stream.

    The wrapper logs before delegating. The Tcl stack distinguishes the two sites
    even when all numerical values coincide. Indexes identify calls, not NX UIDs.
    """
    name=path.as_posix()
    need(path.is_absolute() and path.name==TRACE and not any(x in name for x in '{}\n\r\t'),
         '回调记录路径无效')
    return (r"""
if {[namespace exists ::xc17] || [llength [info commands ::XC17_saved_*]]} {
    error "XC17 callback namespace already active"
}
namespace eval ::xc17 {
    variable out [open {@PATH@} {WRONLY CREAT EXCL}]
    fconfigure $out -encoding ascii -translation lf -buffering line
    variable serial 0
    variable op 0
    variable points 0
    puts $out {@HEADER@}
    proc field {key} {
        if {![info exists ::$key]} {return -}
        set code ""
        binary scan [encoding convertto utf-8 [set ::$key]] H* code
        return $code
    }
    proc log {kind args} {
        variable out
        variable op
        variable serial
        puts $out [join [concat [list $kind [incr serial] $op] $args] "\t"]
    }
}
rename MOM_start_of_path ::XC17_saved_start
rename MOM_end_of_path ::XC17_saved_end
rename MOM_end_of_program ::XC17_saved_finish
rename FEDRAT_output ::XC17_saved_fed
proc MOM_start_of_path {} {
    incr ::xc17::op
    set ::xc17::points 0
    ::xc17::log B [::xc17::field mom_path_name] [::xc17::field mom_tool_name]
    uplevel 1 ::XC17_saved_start
}
proc FEDRAT_output {} {
    set caller UNKNOWN
    if {[info level] >= 2} {set caller [namespace tail [lindex [info level -1] 0]]}
    set motion $caller
    if {$caller eq "GOTO_output" && [info level] >= 3} {
        set motion [namespace tail [lindex [info level -2] 0]]
    }
    set point [expr {$::xc17::points + 1}]
    set row [list $point $caller $motion]
    foreach key {mom_path_name mom_tool_name mom_mcs_goto(0) mom_mcs_goto(1) mom_mcs_goto(2)
                 mom_motion_type mom_feed_rate_mode mom_programmed_feed_rate
                 mom_feed_engage_unit mom_feed_engage_value
                 mom_feed_first_cut_unit mom_feed_first_cut_value} {
        lappend row [::xc17::field $key]
    }
    ::xc17::log F {*}$row
    if {$caller eq "GOTO_output"} {incr ::xc17::points}
    uplevel 1 ::XC17_saved_fed
}
proc MOM_end_of_path {} {
    ::xc17::log E $::xc17::points [::xc17::field mom_path_name] [::xc17::field mom_tool_name]
    uplevel 1 ::XC17_saved_end
}
proc MOM_end_of_program {} {
    ::xc17::log Z
    close $::xc17::out
    foreach {name suffix} {MOM_start_of_path start MOM_end_of_path end
                            FEDRAT_output fed MOM_end_of_program finish} {
        rename ::$name {}
        rename ::XC17_saved_$suffix ::$name
    }
    namespace delete ::xc17
    uplevel 1 ::MOM_end_of_program
}
""".replace('@PATH@',name).replace('@HEADER@',identity(ticket,saved)))


def _field(token):
    if token=='-':
        return None
    need(len(token)<=1024 and re.fullmatch(r'(?:[0-9a-f]{2})*',token),'非规范回调字段')
    value=bytes.fromhex(token).decode('utf8')
    need(not any(c in value for c in '\r\n\t\0'),'回调字段含控制字符')
    return value


def _number(text):
    need(isinstance(text,str) and len(text)<=64 and
         re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d{1,2})?',text,flags=re.ASCII),
         '回调数值缺失或无效')
    return Decimal(text)


class Stream:
    def __init__(self,raw,ticket,saved):
        need(len(raw)<=2_000_000 and raw.endswith(b'\n') and b'\r' not in raw, '回调记录截断或超限')
        self.rows=iter(raw[:-1].decode('ascii').split('\n'))
        need(next(self.rows,None)==identity(ticket,saved),'回调与授权或保存件不符')
        self.serial=0
        self.op=0

    def pop(self,kind,length):
        self.serial+=1
        row=next(self.rows,'').split('\t')
        need(len(row)==length+3 and row[:3]==[kind,str(self.serial),str(self.op)],
             '回调缺失、重复或跨工序，记录号 %d'%self.serial)
        return row[3:]

    def begin(self,label,tool):
        self.op+=1
        self.names=[label,tool]
        need(list(map(_field,self.pop('B',2)))==self.names,'工序开始身份变化')

    def event(self,point,site,xyz):
        record=self.pop('F',3+len(FIELDS))
        num,caller,motion=record[:3]
        raw=dict(zip(FIELDS,map(_field,record[3:])))
        need(num==str(point) and [raw['path'],raw['tool']]==self.names,'回调点序或工序刀具不符')
        if site=='arc_before':
            need(caller==motion=='MOM_circular_move','缺弧前回调')
        elif site=='arc_endpoint':
            need(caller=='GOTO_output' and motion=='MOM_circular_move','缺同弧终点回调')
        else:
            need(caller=='GOTO_output' and motion in ('MOM_initial_move','MOM_first_move',
                 'MOM_linear_move','MOM_rapid_move'),'非圆弧端点的调用位置异常')
            need((motion not in ('MOM_initial_move','MOM_first_move') or point==1)
                 and (motion!='MOM_rapid_move' or site in ('anchor','rapid')), '首点或快移位置异常')
        need(all(abs(_number(raw[k])-p)<=Q for k,p in zip(('x','y','z'),xyz)),'回调与 GOTO 终点不符')
        return dict(serial=self.serial,ordinal=self.op,point=point,caller=caller,motion=motion,
                    site=site,raw=raw)

    def end(self,points):
        row=self.pop('E',3)
        need(row[0]==str(points) and list(map(_field,row[1:]))==self.names,'工序结束身份或点数不符')

    def finish(self):
        self.pop('Z',0)
        need(next(self.rows,None) is None,'回调记录有尾随内容')


def _paired(first,last):
    """Two callbacks are one arc only if every recorded fact agrees.

    Keep both strings when the same number has two equivalent decimal spellings.
    """
    for key,a in first['raw'].items():
        other=last['raw'][key]
        if a==other:
            continue
        numeric=key in ('x','y','z','value','engage_value','first_cut_value')
        need(numeric and _number(a)==_number(other),'同弧回调矛盾 '+key)


def _feed(raw,mode,word,unit):
    role=raw['role']
    value=_number(raw['value'])
    need(role and re.fullmatch('[A-Z0-9_]+',role),'缺原始运动类别')
    if mode=='RAPID':
        need(role in ('RAPID','TRAVERSAL') and value==0,'快移与回调冲突')
        return 'rapid',None
    need(role!='RAPID' and value>0,'非快移与回调冲突')
    if mode=='F':
        need(abs(value-_number(word[7:].split(',')[-1]))<=Q,'回调与刀位进给冲突')
        if unit and raw['unit'] not in (None,'','NONE','NA'):
            need(unit==raw['unit'],'回调与刀位进给单位冲突')
    if role not in ROLES or raw['unit']!='MMPM':
        return 'unverified',None
    if role in ('ENGAGE','FIRSTCUT'):
        key='engage' if role=='ENGAGE' else 'first_cut'
        ref=raw[key+'_value']
        if raw[key+'_unit']!='MMPM' or not ref or ref=='NA':
            return 'reference_unverified',None
        if abs(_number(ref)-value)>Q:
            return 'reference_conflict',None
    return 'programmed_only',str(value)


def join(standard,observed,after,trace,refs,ticket):
    """Exact bytes and chronological one-to-one coverage. No rate propagation from MOM."""
    need(standard==observed==after and len(standard)<=2_000_000
         and sha256(standard).hexdigest()==refs['cls_sha256'],'三份标准刀位正文或归档摘要不符')
    names,tools,labels=refs['operations'],refs['tools'],refs['labels']
    need(len(names)==len(tools)==len(set(names))==len(set(labels.values()))>0
         and set(names)==set(labels),'工序清单或标签不唯一')
    stream=Stream(trace,ticket,refs['saved_sha256'])
    rows=standard.decode('gb18030').splitlines()
    index=0
    operations={}
    for order,(name,tool) in enumerate(zip(names,tools),1):
        label=labels[name]
        need(index<len(rows) and rows[index]=='TOOL PATH/'+label+',TOOL,'+tool['tool']
             and tool['tool_id'],'刀位顺序、刀具或标签不符')
        start=index
        index+=1
        stream.begin(label,tool['tool'])
        events=[]
        source=word=unit=unit_line=previous=circle=rapid=None
        pending=False
        count=0
        while index<len(rows) and rows[index]!='END-OF-PATH':
            x=rows[index]
            index+=1
            line=index-start
            need(not x.startswith('TOOL PATH/') and (circle is None or x.startswith('GOTO/')),
                 '工序边界或弧端点缺失')
            if x=='RAPID' or x.startswith('FEDRAT/'):
                need(not pending,'同一运动前多个进给或快移指令')
                pending=True
                source,word=line,x
                if x=='RAPID':
                    unit=unit_line=None
                else:
                    pair=x[7:].split(',')
                    if len(pair)==2:
                        need(pair[0]=='MMPM','标准单位不受支持')
                        unit,unit_line='MMPM',line
                    need(len(pair) in (1,2) and _number(pair[-1])>0,'标准进给无效')
            elif x.startswith('CIRCLE/'):
                need(previous and word!='RAPID','首点或快移不能作圆弧')
                circle=line
            elif x.startswith('GOTO/'):
                count+=1
                point=tuple(map(_number,x[5:].split(',')))
                need(len(point)==3 or (len(point)==6 and point[3:]==(0,0,1)),'刀位或刀轴不符')
                mode='RAPID' if word=='RAPID' else 'F' if word else 'unknown'
                if previous is None:
                    need(mode=='RAPID' and len(point)==6,'首点缺快移或刀轴')
                    kind='anchor'
                else:
                    kind='rapid' if mode=='RAPID' else 'arc' if circle else 'linear'
                if circle:
                    calls=(stream.event(count,'arc_before',point),stream.event(count,'arc_endpoint',point))
                    _paired(*calls)
                else:
                    calls=(stream.event(count,kind,point),)
                status,rate=_feed(calls[-1]['raw'],mode,word,unit)
                if mode=='RAPID':
                    rapid=(source,line)
                item=dict(operation=name,ordinal=order,label=label,tool=tool['tool'],tool_id=tool['tool_id'],
                          line=line,batch_line=index,previous=previous,
                          batch_previous=start+previous if previous else None,
                          start=rows[start+previous-1] if previous else None,end=x,kind=kind,
                          circle=circle,circle_word=rows[start+circle-1] if circle else None,
                          standard_mode=mode,source=source,word=word,unit=unit,unit_line=unit_line,
                          recent_rapid=rapid,calls=calls,status=status,programmed_mm_min=rate,
                          native_event_uid=None)
                if previous is None:
                    anchor=item
                else:
                    events.append(item)
                previous=line
                if mode=='RAPID':
                    source=word=None
                pending=False
                circle=None
            else:
                need(x.startswith(('TLDATA/','MSYS/','$$ centerline data','PAINT/','LOAD/','SPINDL/',
                                   'CUTCOM/')),'未覆盖的标准刀位指令')
        need(index<len(rows) and count>=2 and not pending and circle is None,'工序截断、空段或未消费指令')
        stream.end(count)
        index+=1
        operations[name]=dict(name=name,label=label,tool_id=tool['tool_id'],first_line=start+1,
                              last_line=index,anchor=anchor,segments=tuple(events))
    need(index==len(rows),'存在额外标准工序或尾行')
    stream.finish()
    return dict(operations=operations,summary=summary(operations),ticket=ticket,
                cls_sha256=refs['cls_sha256'],saved_sha256=refs['saved_sha256'],
                callback_sha256=sha256(trace).hexdigest(),state='needs_review',
                audited=False,production_release=False,intervention=False)


def summary(operations):
    result={}
    for name,op in operations.items():
        seq=op['segments']
        modes=Counter(q['standard_mode'] for q in seq)
        result[name]=dict(anchors=1,segments=len(seq),arcs=sum(q['kind']=='arc' for q in seq),
                          callbacks=1+sum(len(q['calls']) for q in seq),
                          rapid=modes['RAPID'],feed=modes['F'],unknown=modes['unknown'],
                          statuses=dict(Counter(q['status'] for q in seq)))
    return result


def returned(ticket):
    """Only the controller's returned, digested evidence can enter this interface."""
    from Lane10FeedTrace import audit, replay
    receipt=audit(ticket)
    data=replay(receipt)
    data['audited']=True
    return data


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ticket')
    parser.add_argument('--operation')
    parser.add_argument('--line',type=int)
    args=parser.parse_args(argv)
    try:
        report=returned(args.ticket)
        print(report['state'],report['cls_sha256'],report['callback_sha256'])
        for name,row in report['summary'].items():
            print(name,row)
        need(args.line is None or args.operation,'行号须指定工序')
        if args.operation:
            op=report['operations'][args.operation]
            found=False
            for q in (op['anchor'],*op['segments']):
                if args.line is None or q['line']==args.line:
                    print(q)
                    found=True
            need(found,'无对应 GOTO 行')
        return 1
    except (ValueError,OSError,KeyError,TypeError,IndexError,AttributeError,ArithmeticError,ImportError) as exc:
        print('拒绝，回调观察未核',str(exc),file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
    sys.exit(main())
