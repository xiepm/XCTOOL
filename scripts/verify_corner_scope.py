"""Read-only R8 event scope for saved open-pocket entries. No intervention path."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import math
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

import verify_corner_links as links

b, mom, need = links.b, links.mom, links.need
OUTSIDE, CROSS, BELOW = '完全盒外且高于保护面', '与保护面相交', '未高于保护面'
MISSING, INCOMPLETE = '本步无原始标记', '本组标记不全或角色未分开'
SHARED, LINKED = '共享指令影响切入', '同一进给指令还控制其他运动'
UNBOUND, OWNER = '来源未证', '原生进给槽作用范围未证'
CONFLICT, UNKNOWN = '事件进给或参考值冲突', '事件单位或参考值未证'
UNMAPPED, DIFFERENT = '原始类别未映射', '事件类别与分段假设不符'
PHYSICAL = ('缺真实夹具、装夹与机床验证','缺实物刀具及切入能力','缺实时材料和整刀净空',
            '缺单段独立控制与前后回读')
EXPECTED = dict(zip(links.IN,('APPROACH','ENGAGE','ENGAGE')))


@dataclass(frozen=True)
class Marker:
    operation: str
    digest: str
    group: int
    line: int
    source: int
    start: tuple
    end: tuple
    event: tuple


def bind(d, s, raw):
    return Marker(d['name'],d['digest'],s.report.group,s.leg.line,s.source,s.leg.p,s.leg.q,tuple(raw))


def _placement(standard, observed, names):
    """R8 writes before FEDRAT_output. Never shift an event to another endpoint."""
    events = mom.markers(standard,observed,names)
    local = ordinal = 0
    prior = ''
    for line in observed.splitlines():
        if line.startswith(mom.PREFIX):
            need(not prior.startswith(('FEDRAT/','CIRCLE/')) and prior != 'RAPID',
                 '标记晚于本步指令或跨过快移')
            continue
        local += 1
        if line.startswith('TOOL PATH/'):
            ordinal += 1
            local = 1
        if line.startswith('GOTO/') and ordinal:
            mark = events[names[ordinal-1]].get(local)
            if mark:
                need(len(mark) == (5 if mark[0] in ('ENGAGE','FIRSTCUT') else 3),
                     '标记与原始 R8 角色格式不符')
        prior = line
    return events


def read_markers(d, folder, summary, where, signed=None):
    root, docs = b._read(folder,summary)
    info, names = docs['current'],docs['stages']['operations']
    need(d['digest'] == docs['stages']['cleanup']['clsf_sha256'] and d['name'] in names,
         '运动与标记的工序或刀位不符')
    part = docs['run']['saved_sha256']
    expected, encoding = info['named_cls_sha256'],info['label_encoding']
    standard = b.trace._small(root/'named.cls',expected)
    folder = Path(where).absolute()
    files = ('before.cls','observed_'+part+'.cls','after.cls')
    def read(path, digest=None):
        need(path.parent == folder and path.name in files and path.stat().st_nlink == 1,
             '标记目录、文件或链接不符')
        data = b.trace._small(path)
        h = sha256(data).hexdigest()
        need((digest is None or h == digest) and (signed is None or signed[path.name] == h),
             '标记或重开标准刀位摘要不符')
        return data
    marks = mom.recorded(folder,read,expected,encoding,names,part)
    raw = read(folder/files[1])
    need(_placement(standard.decode(encoding),raw.decode(encoding),names) == marks, '读取标记期间内容变化')
    pairs = marks[d['name']]
    index = {s.leg.line:s for s in d['segments']}
    need(set(pairs) <= set(index), '标记落在首点或未知行')
    return {key:bind(d,index[key],event) for key,event in pairs.items()}


def classify(s,limit):
    # Tangency, including at the upper endpoint, must not count as a free move.
    need(s.guarded == links.above(s.leg,limit+1.e-10),'保护段与原始几何不一致')
    if s.guarded.whole:
        need(s.nominal.whole and s.report.finding.kind == b.OUT, '保护面与原盒外分类矛盾')
        return OUTSIDE
    return CROSS if max(s.leg.p[2],s.leg.q[2]) >= limit else BELOW


def _event(d, s, mark):
    if mark is None:
        return MISSING
    need(mark == bind(d,s,mark.event), '标记串组、错工序、指令或端点变化')
    raw = mark.event
    role = raw[0]
    if role not in mom.ROLES:
        return UNMAPPED
    if len(raw) != (5 if role in ('ENGAGE','FIRSTCUT') else 3):
        return UNKNOWN
    if raw[1] != 'MMPM' or not b.entry._finite(raw[2]) or raw[2] <= 0:
        return UNKNOWN
    if abs(raw[2]-s.feed) > links.Q+1.e-10:
        return CONFLICT
    if role != EXPECTED[s.role]:
        return DIFFERENT
    if mom.ROLES[role] not in s.slots:
        return CONFLICT
    if len(raw) == 5:
        if raw[3] != 'MMPM' or not b.entry._finite(raw[4]) or raw[4] <= 0:
            return UNKNOWN
        if abs(raw[4]-d['settings']['rates'][11]) > links.Q+1.e-10:
            return CONFLICT
    return role


def _segment_check(d):
    """Recheck grouping, explicit command changes and the rapid boundary after joining."""
    seq = d['segments']
    history = links.history
    history.ordered([s.report for s in seq])
    need(d['groups'] == links.groups(seq,d['settings']), '分组与逐段记录不一致')
    prev = None
    last_line = 0
    for s in seq:
        if s.fresh:
            need(last_line < s.source < s.leg.line, '显式指令错位或越过快移')
        last_line = s.leg.line
        if s.feed is None:
            need(s.role == links.LINK and s.fresh, '快移边界变化')
            prev = None
            continue
        need(s.unit_line and s.unit_line <= s.source < s.leg.line and not links.drift(s),
             '进给或单位无法追溯')
        if not s.fresh:
            need(prev and s.source == prev.source and s.feed == prev.feed, '越过快移或借用上一指令')
        prev = s


def _owner(builder,slot,d):
    if not builder or slot is None:
        return False
    proof = builder.get(str(slot),{})
    return (proof.get('self_defined') is True and proof.get('inherited') is False
            and proof.get('builder_inherited') is False and proof.get('owner') == builder.get('op')
            and type(proof.get('owner')) is int and proof['owner'] > 0
            and proof.get('label') == links.SLOTS[slot]
            and str(proof.get('unit','')).split('.')[-1] in ('1','PerMinute')
            and b.entry._finite(proof.get('value')) and proof['value'] == d['settings']['rates'][slot])


def evaluate(d, markers, *, audited=False, builder=None):
    """'audited' describes a ticket and immutable export only. No machining release."""
    _segment_check(d)
    windows = defaultdict(list)
    by_line = {}
    for s in d['segments']:
        by_line[s.leg.line] = s
        if s.feed is not None:
            windows[s.source].append(s)
    for line, mark in markers.items():
        need(line in by_line and mark == bind(d,by_line[line],mark.event), '标记串组、重复或不属于本工序')
        if by_line[line].feed is None:
            need(mark.event[0] in ('RAPID','TRAVERSAL') and mark.event[2] in (None,0),
                 '非快移标记越过快移边界')
    entries = [s for s in d['segments'] if s.role in links.IN]
    states = {s.leg.line:_event(d,s,markers.get(s.leg.line)) for s in entries}
    complete = {g['group'] for g in d['groups'] if all(
        states[s.leg.line] == EXPECTED[s.role] for s in g['entry'])}
    # A per-operation setting can affect other groups even if a separate
    # FEDRAT is visible at each of the group's geometric boundaries.
    affected = defaultdict(list)
    for seg in d['segments']:
        mark = markers.get(seg.leg.line)
        if mark and mark.event[0] in mom.ROLES:
            affected[mom.ROLES[mark.event[0]]].append(seg.leg.line)
    items = []
    for s in entries:
        index = s.leg.line
        mark = markers.get(index)
        state = states[index]
        window = windows[s.source]
        zone = classify(s,d['top']+d['axial'])
        stops = []
        if zone != OUTSIDE:
            stops.append(zone)
        if len(window) != 1:
            stops.append(SHARED if any(q.role in links.IN[1:] or q.role in links.CUT
                                       for q in window if q != s) else LINKED)
        if state not in mom.ROLES:
            stops.append(state)
        if s.report.group not in complete:
            stops.append(INCOMPLETE)
        if len(complete) != len(d['groups']):
            stops.append('其他组或本组仍有未核事件')
        if not audited or state not in mom.ROLES:
            stops.append(UNBOUND)
        slot = mom.ROLES.get(state)
        raw_slot = mom.ROLES.get(mark.event[0]) if mark else None
        observed = affected.get(raw_slot,[])
        if len(observed)>1:
            stops.append('同一运动类别涉及多段')
        if not audited or not _owner(builder,slot,d):
            stops.append('槽位定义者、单位或值未证')
        # A motion name + numerical agreement is not an original NX event ID,
        # a custom-feed flag or proof of an independently editable submotion.
        stops.extend((OWNER,*PHYSICAL))
        items.append(dict(group=s.report.group,line=index,role=s.role,source=s.source,
                          window=tuple(q.leg.line for q in window),zone=zone,nominal=s.nominal.side,
                          batch_line=d['shift']+index,z=(s.leg.p[2],s.leg.q[2]),feed=s.feed,
                          seconds=s.seconds,whole_seconds=s.seconds if zone==OUTSIDE else 0.,
                          expected=EXPECTED[s.role],raw_slot=raw_slot,
                          marker=mark.event if mark else None,state=state,slot=slot,
                          observed_peers=tuple(observed),reasons=tuple(stops),allowed=False))
    possible = [r for r in items if r['zone'] == OUTSIDE]
    return dict(operation=d['name'],digest=d['digest'],items=items,groups=len(d['groups']),
                top=d['top'],guard=d['top']+d['axial'],
                complete=len(complete),audited=audited,direct=sum(r['marker'] is not None for r in items),
                sources=len({r['source'] for r in items}),exterior=len(possible),
                shared=sum(SHARED in r['reasons'] for r in possible),
                upper_seconds=math.fsum(r['whole_seconds'] for r in items),
                usable_seconds=None,interventions=[],enabled=False,production_release=False)


def inspect(folder,summary,*,native_dir=None,ticket=None):
    d = links.inspect(folder,summary)
    signed = builder = None
    if ticket:
        need(native_dir is None, '不能混用授权标记与零散文件')
        from Lane10OpenFeed import audit, BATCH, SUMMARY
        need(Path(folder).absolute() == BATCH and Path(summary).absolute() == SUMMARY,
             '授权标记只接受其原始批次及汇总')
        receipt = audit(ticket)
        native_dir = receipt['ticket']['output']
        signed = receipt['artifacts']
        builder = receipt['builder']
    markers = read_markers(d,folder,summary,native_dir,signed) if native_dir else {}
    return evaluate(d,markers,audited=bool(ticket),builder=builder)


def display(report,group=None):
    need(group is None or 1 <= group <= report['groups'], '组号越界')
    print(report['operation'],report['digest'],'授权回执已核' if report['audited'] else '无已核授权回执')
    print('运动组 %d，附带标记 %d/%d，三步角色与数值齐全 %d 组，显式进给语句 %d 条' %
          (report['groups'],report['direct'],len(report['items']),report['complete'],report['sources']))
    print('初块顶 Z%.6f，保护面 Z%.6f。同类段数按已附事件统计。' % (report['top'],report['guard']))
    for r in report['items']:
        if group and r['group'] != group:
            continue
        print('组%02d L%d 整批L%d %s Z%.5f→%.5f %s F%.4f 来源L%d 覆盖%s 标记%s %s 对照槽%s' %
              (r['group'],r['line'],r['batch_line'],r['role'],*r['z'],r['zone'],r['feed'],r['source'],
               r['window'],r['marker'],r['state'],r['slot']))
        if group:
            print('  假设类别',r['expected'],'原始类别对应槽',r['raw_slot'],'同类段数',len(r['observed_peers']))
            print('  拒绝干预','，'.join(r['reasons']))
    print('完全盒外 %d 段，共享指令影响切入 %d 段，理论整段上限 %.6f s' %
          (report['exterior'],report['shared'],report['upper_seconds']))
    print('拒绝原因',dict(Counter(k for r in report['items'] for k in r['reasons'])))
    print('可单段干预 0，实际节省未核。没有自动改速或快移入口。')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder')
    p.add_argument('summary')
    g = p.add_mutually_exclusive_group()
    g.add_argument('--native-dir',help='只读未绑定 R8 原始标记，不能代替授权回执')
    g.add_argument('--ticket',help='只读已交还的本组单次 R8 回执')
    p.add_argument('--group',type=int)
    args = p.parse_args(argv)
    try:
        report = inspect(args.folder,args.summary,native_dir=args.native_dir,ticket=args.ticket)
        display(report,args.group)
        return 2 if any(r['state']==CONFLICT for r in report['items']) else 1
    except (ValueError,KeyError,TypeError,OSError,IndexError,ImportError,AttributeError,
            ArithmeticError,StopIteration) as exc:
        print('拒绝，证据不符',str(exc),file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
    sys.exit(main())
