"""Read-only replay of open-pocket link feeds and ideal commanded times.

This is a separate CLS modal walk over the R9 geometry. It does not change
speeds, choose a rapid rate, assume an IPW, or measure machine cycle time.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
import math
from pathlib import Path
import re
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))

import verify_corner_clearance as b
import verify_corner_history as history
import verify_corner_option as options  # Only native() reads settings. No proposal.
import WorkbenchMotionFeedEvents as mom

need = b.require
finite = b.entry._finite
IN, CUT, OUT = b.ROLES[:3], b.ROLES[3:6], b.ROLES[6:]
LINK = '横移'
Q = .00005  # CLSF_STANDARD, Real "%.4f", last displayed digit / 2
SLOTS = {11:'Engage', 12:'Retract', 13:'Approach', 14:'Departure', 16:'Traversal',
         17:'Cut', 18:'FirstCut', 19:'Stepover'}


@dataclass(frozen=True)
class Portion:
    whole: bool
    length: float
    side: str


def above(leg, limit):
    """Exact vertical clip or constant-height arc. Touching the plane is not wholly outside."""
    p, q = leg.p, leg.q
    need(all(finite(v) for v in (*p,*q,limit,leg.length)) and leg.length > 0
         and (p[2] == q[2] or (not leg.arc and p[:2] == q[:2])), '只支持轴向或等高运动')
    low, high = sorted((p[2], q[2]))
    if low > limit:
        return Portion(True,leg.length,'整段')
    if high <= limit:
        return Portion(False,0.,'无')
    return Portion(False,high-limit,'前缀' if p[2] > q[2] else '后缀')


@dataclass(frozen=True)
class Segment:
    report: object
    source: int       # explicit FEDRAT or RAPID in this operation
    unit_line: int    # MMPM declaration, not the feed source
    fresh: bool
    feed: float | None
    color: int
    slots: tuple      # value agreement only
    event: str | None
    nominal: Portion
    guarded: Portion

    @property
    def role(self):
        return self.report.role

    @property
    def leg(self):
        return self.report.leg

    @property
    def seconds(self):
        return self.leg.length*60/self.feed if self.feed else None


def _slots(feed, rates):
    if feed is None:
        return tuple(k for k in SLOTS if rates.get(k) == 'RAPID')
    return tuple(k for k in SLOTS if finite(rates.get(k)) and abs(rates[k]-feed) <= Q+1.e-10)


def _event(mark, feed, slots):
    """Even a matching MOM motion name does not prove the controlling Builder or its inheritance."""
    if not mark:
        return None
    name, unit, value = mark[:3]
    if name not in mom.ROLES or unit != 'MMPM' or not finite(value) or value <= 0:
        return '待核 '+str(name)
    if feed is None or abs(feed-value) > Q+1.e-10 or mom.ROLES[name] not in slots:
        return '冲突 '+name
    if len(mark) == 5 and (mark[3] != 'MMPM' or not finite(mark[4]) or abs(mark[4]-value) > Q+1.e-10):
        return '待核 '+name+' 参考进给'
    return name


def replay(block, reports, origin, proof, rates, events=None):
    """Follow explicit words in sequence. Paint changes and circles do not reset feed.

    Units remain MMPM across a rapid. The prior feed is deliberately invalidated.
    A second explicit word of equal value starts a *new* chain.
    """
    history.ordered(reports)
    lines = block.splitlines()
    need(lines[-1] == 'END-OF-PATH' and lines[2].startswith('MSYS/')
         and b.trace.numbers(lines[2][5:]) == list(origin)+b.trace.IDENTITY[3:], 'MSYS 或工序尾不符')
    events = events or {}
    need(set(events) <= {v.leg.line for v in reports}, 'MOM 错行或首点无上游')
    segments = []
    prev = pending_circle = feed = color = None
    unit = source = 0
    rapid = fresh = False
    for i, text in enumerate(lines[3:-1],4):
        where = ' L%d' % i
        need(pending_circle is None or text.startswith('GOTO/'), '圆弧被截断'+where)
        if text == 'RAPID':
            need(not fresh, '进给指令未消费'+where)
            rapid, fresh, source, feed = True, True, i, None
        elif text.startswith('FEDRAT/'):
            need(not fresh, '重复指令无运动'+where)
            parts = text[7:].split(',')
            if parts[0] == 'MMPM':
                unit = i
                parts = parts[1:]
            need(unit and len(parts) == 1 and re.fullmatch(r'\d+\.\d{4}',parts[0]),
                 '进给单位或格式不符'+where)
            feed, fresh, source = float(parts[0]), True, i
            need(finite(feed) and feed > Q, '无有效进给'+where)
        elif text.startswith('PAINT/COLOR,'):
            color = int(text.split(',')[1])
        elif text.startswith('CIRCLE/'):
            need(prev is not None and not rapid, '圆弧起点或模式无效'+where)
            pending_circle = text[7:]
        elif text.startswith('GOTO/'):
            values = b.trace.numbers(text[5:])
            need(len(values) == 3 or (len(values) == 6 and values[3:] == [0.,0.,1.]), '刀轴不符'+where)
            point = tuple(a+d for a,d in zip(values[:3],origin))
            if prev is None:
                need(rapid and not pending_circle and point == reports[0].leg.p, '首刀位不符')
            else:
                need(len(segments) < len(reports) and (rapid or feed is not None),
                     '缺重发进给或存在多余刀位'+where)
                r = reports[len(segments)]
                leg = r.leg
                need(i == leg.line and prev == leg.p and point == leg.q and bool(pending_circle) == bool(leg.arc)
                     and rapid == (r.role == LINK), '刀位、顺序或快移不符'+where)
                if pending_circle:
                    c, start, turn, count = b.entry._arc(
                        pending_circle,tuple(a-d for a,d in zip(prev,origin)),tuple(values[:3]),2*proof.r)
                    arc = (origin[0]+c[0],origin[1]+c[1],c[6],start,-c[5]*turn)
                    need(int(count or 1) == 1 and all(abs(x-y) < 1.e-9 for x,y in zip(arc,leg.arc)),
                         '弧线几何不符'+where)
                outside = above(leg,proof.top)
                strict = above(leg,proof.top+proof.axial+1.e-10)
                need(strict.whole == (r.finding.kind == b.OUT), '净空证据和高度不符'+where)
                slots = _slots(feed,rates)
                segments.append(Segment(r,source,unit,fresh,feed,color,slots,_event(events.get(i),feed,slots),
                                        outside,strict))
            prev, rapid, pending_circle, fresh = point,False,None,False
        else:
            need(text in ('$$ centerline data','PAINT/PATH','PAINT/TOOL,NOMORE')
                 or text.startswith(('PAINT/SPEED,','LOAD/TOOL,','SPINDL/RPM,')), '意外刀位语句'+where)
    need(not fresh and not pending_circle and len(segments) == len(reports), '进给悬空或刀位缺失')
    return segments


def _settings(row, tool, plan, event):
    rec, fields = row['record'], row['ncm']['fields']
    source = b.trace._corner_source(plan['config'],event,row)
    cfg = options.native(rec,fields,tool,plan)
    native = {v['id']:v for v in row['native']}
    rates = b.trace._rates(row)
    need(type(fields['TransferBetweenRegionsBuilder.Type']) is int
         and fields['TransferBetweenRegionsBuilder.Type'] == 0, '区域转移类型不是原 Clearance')
    safe = {k:b.ncm._distance(fields[k],rec['d']) for k in (
        'Root.InitialSafeDistanceBuilder','Root.FinalSafeDistanceBuilder',
        'Root.TransferWithinLevelsSafeDistanceBuilder','TransferBetweenRegionsBuilder.SafeDistanceBuilder')}
    for k in SLOTS:
        v = native[k]
        need(v['type'] == 4 and type(v['inherited']) is bool and (rates[k] == 'RAPID' if k == 16 else
             v['value'] == [rates[k],'mm/min'] and finite(rates[k]) and rates[k] > 0),
             '进给槽位或单位不符 UF%d' % k)
    return dict(clearance=cfg['clearance'],radius=cfg['lead'],safe=safe,source=source,
                between=fields['Root.TransferBetweenLevelsSafeDistanceBuilder'],
                rates=rates, inherited={k:native[k]['inherited'] for k in SLOTS},
                rapid=native.get(10,{}).get('value'))


def groups(segments, cfg):
    """Pair complete movements by chronology. Section names describe geometry only."""
    packs = {}
    for s in segments:
        packs.setdefault(s.report.group,[]).append(s)
    result = []
    for number, seq in packs.items():
        roles = (*b.ROLES,LINK) if number < len(packs) else b.ROLES
        need(tuple(s.role for s in seq) == roles, '组内角色或横移次序不符')
        a, z, arc, first, _, _, ret, lift, leave = seq[:9]
        need(a.fresh and first.fresh and ret.fresh and all(s.feed for s in seq[:9])
             and all(s.color == c for s,c in zip(seq,(211,42,42,31,31,31,37,37,211,186))),
             '运动边界、颜色或指令不符')
        need(all(abs(p[2]-cfg['clearance']) <= b.CL_ERROR for p in (a.leg.p,leave.leg.q))
             and all(abs(s.leg.arc[2]-cfg['radius']) <= b.CL_ERROR for s in (arc,ret)),
             '实际净空面或引退弧与原设置不符')
        # No inference about which one of several equal-valued settings was used.
        safe = [tuple(k for k,v in cfg['safe'].items() if abs(v-s.leg.length) <= b.CL_ERROR)
                for s in (z,lift)]
        same = len({s.source for s in (a,z,arc)}) == 1
        entry = seq[:3]
        result.append(dict(group=number, segments=tuple(seq), entry=tuple(entry), same=same,
                           all_outside=all(s.guarded.whole for s in entry), safe_matches=safe,
                           same_level=bool(result) and result[-1]['level'] == z.leg.q[2], level=z.leg.q[2]))
    return result


def totals(items):
    """Only finite feed-controlled commands enter this ledger. No rapid time is imputed."""
    seq = tuple(items)
    need(all(s.feed and finite(s.feed) and s.feed > 0 for s in seq), '快移或未知进给不得计时')
    out = dict(count=len(seq),mm=math.fsum(s.leg.length for s in seq),
               seconds=math.fsum(s.seconds for s in seq),measured_seconds=None)
    for k in ('nominal','guarded'):
        portions = [(s,getattr(s,k)) for s in seq]
        whole = [s for s,v in portions if v.whole]
        out[k] = dict(whole=len(whole), partial=sum(v.length > 0 and not v.whole for _,v in portions),
                      whole_mm=math.fsum(s.leg.length for s in whole),
                      whole_seconds=math.fsum(s.seconds for s in whole),
                      mm=math.fsum(v.length for _,v in portions),
                      seconds=math.fsum(v.length*60/s.feed for s,v in portions))
    return out


def uncertainty(s):
    """Diagnostic rounding envelope, not a geometric tolerance or acceptance gate.

    Endpoint/center uncertainty bounded by R9 CL_ERROR. Each endpoint radial
    vector has error <= 2e. For a quarter circle away from a branch change,
    its direction error is <= asin(2e/R). Include radius and speed rounding.
    """
    e = b.CL_ERROR
    length = 2*e
    if s.leg.arc:
        _,_,r,_,turn = s.leg.arc
        need(r > 2*e and abs(abs(turn)-math.pi/2) <= .0003/r, '圆弧不在四分之一圆诊断范围')
        length = e*abs(turn)+(r+e)*2*math.asin(2*e/r)
    time = (60*length+s.seconds*Q)/(s.feed-Q) if s.feed else 0.
    return length,time


def _buckets(parts):
    sections = {}
    for s in parts:
        row = sections.setdefault(s.role,[0.,0.,0.,0.,False])
        le, te = uncertainty(s)
        row[0] += s.leg.length
        row[1] += s.seconds or 0.
        row[2] += le
        row[3] += te
        row[4] |= s.feed is None
    return sections


def _subsets(sections, length, seconds=None):
    """Test only the hypothesis 'all occurrences of a geometric role count alike'.

    No identification of an individual event follows even from a unique fit.
    Rapid time is unknown and nonnegative. Include every possible role subset.
    """
    names = list(sections)
    matches = []
    for mask in range(1,1 << len(names)):
        roles = tuple(k for j,k in enumerate(names) if mask & (1<<j))
        mm, time, le, te, rapid = (math.fsum(sections[k][j] for k in roles) for j in range(5))
        if abs(length-mm) > le:
            continue
        if seconds is not None and (seconds < time-te or (not rapid and seconds > time+te)):
            continue
        matches.append(dict(roles=roles,mm=mm,seconds=None if rapid else time,
                            length_error=le,time_error=None if rapid else te))
    return matches


def ledger(segments, row, event, check):
    native = {v['id']:v for v in row['native']}
    def value(key, kind):
        v = native.get(key)
        if v is None or v.get('value') is None:
            return None
        need(v['type'] == kind and finite(v['value']) and v['value'] >= 0,
             '刀路统计字段异常 UF%d' % key)
        return v['value']
    fields = {k:value(k,6 if k in (124,142,158) else 16) for k in (124,125,142,143,158,159)}
    need(finite(event['length']) and finite(check['cut_length'])
         and event['length'] > 0 and check['cut_length'] > 0, '源工序或临时导入长度缺失')
    parts = _buckets(segments)
    length, seconds, le, te = (math.fsum(v[i] for v in parts.values()) for i in range(4))
    total = 60*fields[124] if fields[124] is not None else None
    cut = 60*fields[142] if fields[142] is not None else None
    comparison = []
    if fields[125] is None or abs(fields[125]-length) > le:
        comparison.append('UF125 总长缺失或超出导出舍入范围')
    if total is None or total < seconds-te:
        comparison.append('UF124 缺失或小于已知进给时长下界')
    if fields[143] is None or abs(fields[143]-event['length']) > 1.e-8 or cut is None:
        comparison.append('UF142/143 缺失或与原工序长度不一致')
    source = (_subsets(parts,fields[143],cut) if fields[143] is not None and cut is not None else [])
    imported = _subsets(parts,check['cut_length'])
    if not source or not imported:
        comparison.append('按整类汇总无法解释原工序或临时回放统计')
    return dict(uf=fields,estimated=total,cut=cut,length=length,feed_seconds=seconds,
                rapid_mm=math.fsum(s.leg.length for s in segments if s.feed is None),
                residual=total-seconds if total is not None else None, error_mm=le,error_seconds=te,
                source=source,imported=imported,imported_mm=check['cut_length'],notes=comparison,
                measured_seconds=None,rapid_seconds=None)


def qc_compare(block, name, verification, returned, segments):
    """Compare the temporary QC import. Preserve ordering and every motion word.

    The returned CLS is not a source operation. Its changed display colors
    are reported as a counterexample to a semantic join by PAINT.
    """
    original = ('TOOL PATH/'+block).splitlines()
    expected = ['TOOL PATH/QC_'+original[0][len('TOOL PATH/'):],*original[1:]]
    need(original[0].startswith('TOOL PATH/'+name+',TOOL,') and verification.splitlines() == expected,
         '临时回放输入除工序名外发生变化')
    def walk(lines):
        tokens, colors = [], []
        color = None
        for i,s in enumerate(lines,1):
            if s.startswith('PAINT/COLOR,'):
                color = int(s.split(',')[1])
            elif s.lower() != '$$ centerline data':
                tokens.append(s)
                if s.startswith('GOTO/'):
                    need(color is not None, '回放颜色缺失')
                    colors.append((i,color))
        return tokens,colors
    a, before = walk(expected)
    c, after = walk(returned.splitlines())
    need(a == c and len(before) == len(after) == len(segments)+1,
         '临时回放坐标、圆弧、进给或指令顺序变化')
    result = []
    for s,(line,old),(target,new) in zip(segments,before[1:],after[1:]):
        need(line == s.leg.line and s.color == old,'原刀位颜色或位置不符')
        if old != new:
            result.append((line,target,s.role,old,new))
    return result


def drift(s):
    # A different effective rate is a discrepancy against that *phase*.
    # It is not evidence that a particular native Builder was in control.
    keys = ((11,13) if s.role in IN else (17,18,19) if s.role in CUT else
            (12,14) if s.role in OUT else (16,))
    return not set(s.slots).intersection(keys) or (s.event or '').startswith('冲突')


def inspect(folder, summary, operation=None, native_dir=None):
    data = b.inspect(folder,summary,operation)
    root, docs = b._read(folder,summary)
    blocks, checks = b._clsf(root,docs)
    name = data['name']
    st, info, plan = docs['stages'],docs['current'],docs['plan']
    row, = (v for v in docs['parameters']['operations'] if v['id'] == name)
    tool, = (v for v in st['tools'] if v['name'] == row['record']['tool'])
    ev, = (v for v in st['auxiliary'] if v['name'] == name)
    need(data['digest'] == st['cleanup']['clsf_sha256'] and data['parent'] == ev['after_finish']
         and checks['scope'] == 'current_session_3d_replay', '清角工序、回放或来源变化')
    cfg = _settings(row,tool,plan,ev)
    raw = b.trace._small(root/'cleanup.cls',data['digest']).decode('gb18030')
    prefix = 'TOOL PATH/'+blocks[name]
    need(raw.count(prefix) == 1, '整批工序定位不唯一')
    line_shift = len(raw[:raw.index(prefix)].splitlines())
    events = {}
    if native_dir:
        observations = mom.recorded(native_dir,b.trace._small,info['named_cls_sha256'],
                                    info['label_encoding'],st['operations'],docs['run']['saved_sha256'])
        events = observations[name]
    proof = data['proof']
    segments = replay(blocks[name],data['reports'],data['origin'],proof,cfg['rates'],events)
    packs = groups(segments,cfg)
    by_role = {k:totals(s for s in segments if s.role == k) for k in b.ROLES}
    feeds = {k:totals(s for s in segments if s.role in roles)
             for k,roles in [('in',IN),('cut',CUT),('out',OUT)]}
    finite_feeds = [s for s in segments if s.feed is not None]
    windows = {}
    for s in finite_feeds:
        windows.setdefault(s.source,[]).append(s)
    whole_windows = [key for key,seq in windows.items() if all(s.guarded.whole for s in seq)]
    check = checks['checks'][name]
    def qc_file(suffix):
        path = root/'current_full'/(name+'_'+suffix+'.cls')
        return b.trace._small(path,check[suffix+'_sha256']).decode('gb18030')
    changes = qc_compare(blocks[name],name,qc_file('verification'),qc_file('returned'),segments)
    book = ledger(segments,row,ev,check)
    mismatches = [s.leg.line for s in segments if drift(s)]
    budgets = {}
    for name_key, chosen in [('下降与引入',IN),('退出与离开',OUT),('设计切削',CUT),('进退合计',IN+OUT)]:
        t = totals(s for s in finite_feeds if s.role in chosen)
        budgets[name_key] = dict(nominal=t['nominal']['seconds'], guarded=t['guarded']['seconds'],
                                 whole=t['guarded']['whole_seconds'], actual=None, saved=None)
    unmatched = [g['group'] for g in packs if not all(g['safe_matches'])]
    if unmatched:
        book['notes'].append('轴降或抬刀长度没有匹配的安全距离设置，组号 '+str(unmatched))
    return dict(name=name,digest=data['digest'],origin=data['origin'],top=proof.top,axial=proof.axial,
                qc_changes=changes,budgets=budgets,
                shift=line_shift,settings=cfg,groups=packs,segments=segments,roles=by_role,phases=feeds,
                whole_windows=whole_windows,windows=len(windows),book=book,conflicts=mismatches,
                matches_cut_rate=totals(s for s in finite_feeds if 17 in s.slots),
                candidates=[s for s in finite_feeds if s.guarded.whole], enabled=False,production_release=False)


def _sec(value):
    return '未核' if value is None else '%.6f' % value


def display(data, group=None, detail=False):
    cfg, book = data['settings'], data['book']
    packs = data['groups']
    need(group is None or 1 <= group <= len(packs), '组号越界')
    print(data['name'],data['digest'],'只读，运动归属与机床时间待核')
    print('绝对初块顶 %.6f，原净空 %.6f，顶面保护量 %.6f mm' %
          (data['top'],cfg['clearance'],data['axial']))
    print(cfg['source'])
    print('UF 槽位回读（同值不能判定驱动）', '  '.join(
        '%d %s=%s %s' % (k,v,cfg['rates'][k],'继承' if cfg['inherited'][k] else '独立')
        for k,v in SLOTS.items()))
    print('UF10',cfg['rapid'],' 旧层间距离',cfg['between'],' 开区 Arc / 退出 SameAsEngage R%g' % cfg['radius'])
    print('原生安全距离设置 mm',cfg['safe'])
    print('层内与区域间 Clearance，旧层间类型 PrevPlane。尺寸相同不能分配槽位。')
    print('沿用表示 CLS 指令连续有效。接近、轴降与引弧按几何分段，不推断 Builder 继承。')
    print('G 进给源L / 外下降L、轴降L、引弧L / 首切进给L  外下降整批行  绝对分界Z  名义顶上mm/秒  保留间隙后mm/秒  接续')
    for g in packs:
        if group and group != g['group']:
            continue
        a,z,arc = g['entry']
        t = totals(g['entry'])
        p,q = t['nominal'],t['guarded']
        print('%02d F%g@%d / %d,%d,%d / %d   %d   %.4f   %.4f/%.4f   %.4f/%.4f   %s %s' %
              (g['group'],a.feed,a.source,a.leg.line,z.leg.line,arc.leg.line,g['segments'][3].source,
               a.leg.line+data['shift'],a.leg.q[2],p['mm'],p['seconds'],q['mm'],q['seconds'],
               '同指令' if g['same'] else '有重发','同层' if g['same_level'] else '首组或换层'))
        if detail or group:
            print('  轴降/抬刀同尺寸设置',g['safe_matches'])
            for s in g['segments']:
                mode = 'RAPID' if s.feed is None else 'F%g' % s.feed
                print('  L%d 整批L%d %s C%d %s@L%d %s 路程%.6f mm 名义%s s 盒外%s %.6f mm '
                      '保留间隙%s %.6f mm %s 同值槽%s MOM=%s' %
                      (s.leg.line,s.leg.line+data['shift'],s.role,s.color,mode,s.source,
                       '显式' if s.fresh else '沿用',s.leg.length,_sec(s.seconds),s.nominal.side,
                       s.nominal.length,s.guarded.side,s.guarded.length,s.report.finding.kind,
                       s.slots,s.event or '待核'))
    print('总计按全工序。每行分别为段数、全程mm/秒、名义顶上mm/秒、保护后mm/秒、保护后整段数/mm/秒')
    for key,t in {**data['roles'],**data['phases'],'UF17同值':data['matches_cut_rate']}.items():
        p,q = t['nominal'],t['guarded']
        print('%s %d %.6f/%.6f %.6f/%.6f %.6f/%.6f %d/%.6f/%.6f' %
              (key,t['count'],t['mm'],t['seconds'],p['mm'],p['seconds'],q['mm'],q['seconds'],
               q['whole'],q['whole_mm'],q['whole_seconds']))
    print('理论上限及实测对照（秒），各行口径不叠加')
    print('范围 名义顶上上限 保护后含分段上限 保护后只计整段上限 机床实测 实测节省')
    for name_key, vals in data['budgets'].items():
        print(name_key,*(_sec(v) for v in vals.values()))
    print('盒外整段候选（工序内L）',[s.leg.line for s in data['candidates']])
    print('进给指令数',data['windows'],'整条指令覆盖范围均在保护线外',data['whole_windows'],
          '疑似冲突L',data['conflicts'])
    print('原生统计原值',book['uf'])
    print('CLS 总长 %.6f mm，快移 %.6f mm，已知进给名义 %.6f s，UF124/142 按分钟折秒 %s/%s，'
          '总量差 %s s，快移时长未核' % (book['length'],book['rapid_mm'],book['feed_seconds'],
                                      _sec(book['estimated']),_sec(book['cut']),_sec(book['residual'])))
    print('CLS 总量舍入敏感性界，长度 %.6f mm，已知进给时间 %.6f s' % (book['error_mm'],book['error_seconds']))
    print('按整类同计假设，原工序长度与时间可对应',
          [(v['roles'],round(v['mm'],6),_sec(v['seconds'])) for v in book['source']])
    print('临时导入回放切削长 %.6f mm，长度可对应' % book['imported_mm'], [v['roles'] for v in book['imported']])
    print('临时回放颜色变化 (几何段,原色,回放色)',dict(Counter(v[2:] for v in data['qc_changes'])))
    print('MOM 观察',dict(Counter(s.event or '未观测' for s in data['segments'])),'回读核对',book['notes'])
    print('只有候选部分的名义时间用于理论上限。原机床实测时间、实际节省未核，不改进给或快移。')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch')
    parser.add_argument('summary')
    parser.add_argument('--operation')
    parser.add_argument('--group',type=int)
    parser.add_argument('--segments',action='store_true')
    parser.add_argument('--native-dir',help='只读、可选的 R8 私有 MOM 标记回执')
    opts = parser.parse_args(argv)
    try:
        data = inspect(opts.batch,opts.summary,opts.operation,opts.native_dir)
        display(data,opts.group,opts.segments)
        return 2 if data['conflicts'] or data['book']['notes'] else 1
    except (OSError, ValueError, KeyError, IndexError, AttributeError, TypeError,
            StopIteration, ArithmeticError) as ex:
        print('证据缺失或冲突，停止核对',str(ex),file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
