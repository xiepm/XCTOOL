"""Chronological companion to verify_corner_clearance. No IPW or generation.

A complete disk can lie inside a projected sweep and still touch its floor.
Only strictly earlier, compatible cuts count. Link occupancy, including a
coincident arc end, does not turn a move into a material-removal witness.
"""
import argparse
from dataclasses import dataclass
import json
import math
import re
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))

import verify_corner_clearance as base

require, trace = base.require, base.trace
EPS = 1.e-10
CL = base.CL_ERROR


@dataclass(frozen=True)
class Source:
    number: int
    name: str
    radius: float
    tolerance: float
    minimum: float
    cuts: tuple
    compensated: bool
    rejected: int


@dataclass(frozen=True)
class Projection:
    line: int
    z: float
    distance: float
    radial: float
    axial: float
    xy_margin: float
    z_margin: float


def distance(leg, xy):
    """Exact nearest point on a finite line or oriented circular sweep in XY."""
    if not leg.arc:
        return base.indexed.distance(leg.p, leg.q)(*xy)
    x, y, r, start, turn = leg.arc
    require(0 < abs(turn) <= math.tau and r > 0 and leg.p[2] == leg.q[2]
            and all(math.dist(leg.point(i), p) <= CL for i,p in enumerate((leg.p,leg.q))),
            '非等高弧或端点误差超界')
    dx, dy = xy[0]-x, xy[1]-y
    delta = ((math.atan2(dy,dx)-start) * (1 if turn > 0 else -1)) % math.tau
    ends = min(math.dist(xy,leg.point(i)[:2]) for i in (0,1))
    # The closest radial point is admissible only on the recorded sector.
    if delta <= abs(turn) or math.tau-delta <= 1.e-14:
        return min(ends, abs(math.hypot(dx,dy)-r))
    return ends


def sagitta(leg):
    """Maximum centerline error if one were to use a single chord instead."""
    if not leg.arc:
        return 0.
    require(0 < abs(leg.arc[4]) <= math.tau, '多圈弧不可用作单段')
    return 2*leg.arc[2]*math.sin(abs(leg.arc[4])/4)**2


def projection(src, leg, point, proof):
    require(not src.compensated and leg.p[2] == leg.q[2] and leg in src.cuts,
            '刀补、非等高或非切削段不可授权')
    d = distance(leg,point[:2])
    radial = src.radius-proof.r-d
    axial = point[2]-leg.q[2]
    return Projection(leg.line, leg.q[2], d, radial, axial,
                      src.radius-base.EDGE-src.tolerance-CL-proof.outer-d,
                      point[2]-(leg.q[2]+src.tolerance+CL+proof.axial))


def mesh_note(gap, chord):
    """Only a reason for caution. Chord tolerance is not a local stock error bound."""
    if chord is None or not math.isfinite(chord) or chord <= 0 or not math.isfinite(gap):
        return '缺局部误差证据'
    if gap <= EPS:
        return '零余量或重叠'
    if gap <= chord + EPS:
        return '间隙不大于历史弦差'
    return '仅尺度比较，未证局部误差'


def _cut_leg(move, lines, origin, diameter):
    # Exterior roughing may contain other sector angles than the pocket's
    # quarter turns. Use the same CIRCLE and direction parser as R9.
    a,b = (tuple(x+y for x,y in zip(p,origin)) for p in (move.start,move.end))
    arc = ()
    if move.kind == '圆弧':
        line = lines[move.line-2]
        require(line.startswith('CIRCLE/'), '缺圆弧定义')
        c, start, sweep, turns = base.entry._arc(line[7:],move.start,move.end,diameter)
        require(int(turns or 1) == 1, '不支持多圈')
        arc = (c[0]+origin[0], c[1]+origin[1], c[6], start, -c[5]*sweep)
    require(move.kind in ('直线','圆弧','近轴') and a[2] == b[2], '不支持的切削段')
    leg = base.Leg(move.line,a,b,arc)
    if arc:
        distance(leg,a[:2])
    return leg


def _prior(root, docs, blocks, checks, number, box, origin, previous):
    st = docs['stages']
    row = docs['parameters']['operations'][number-1]
    name, rec = row['id'], row['record']
    before = docs['prepath']['items'][number-1]['record']
    motion = st['cleanup']['motion']['operations'][name]
    require(name == rec['name'] == st['operations'][number-1]
            and all(rec[k] == v for k,v in before.items())
            and motion['refixture'] is False and motion['axis'] == [0.,0.,1.]
            and rec['kind'] == 'flat' and rec['radius'] == 0.
            and rec['collision_check'] is True and rec['ipw_check'] is True
            and all(base.entry._finite(rec[k]) and rec[k] > 0 for k in
                    ('d','length','fl','tolerance','in_tolerance','out_tolerance')), '算前、刀具或坐标变化 '+name)
    base.ncm.bound_snapshot(name, docs['prepath']['ncm_sha256'], {name:row['ncm']})
    tool, = (t for t in st['tools'] if t['name'] == rec['tool'])
    block = blocks[name]
    trace._tool_binding(block,rec,tool,previous)
    # The solo replay re-emits LOAD on an unchanged cutter. Verify it and
    # remove only that line when comparing to the aggregate, never renumber it.
    require(re.fullmatch('[A-Za-z0-9_-]+',name), '工序标识异常')
    csv = [s for s in st['csv_frame']['steps'] if s['name'] == name]
    if csv:
        # Frozen B08 WorkbenchCurrent uses the already-exported per-CSV
        # artifact as its original instead of writing a second "_before".
        step, = csv
        v = checks['checks'][name]
        require(step['retained'] is True and step['tool'] == rec['tool_id'] and step['mcs_origin'] == origin
                and v['source'] == name and v['production_release'] is False
                and all(v[k] is True for k in ('matched','verified','path_unchanged','passed'))
                and v['motions'] == block.count('GOTO/') and v['original_clsf'] == step['clsf_sha256']
                == v['after_sha256'] == v['source_sha256'], 'CSV 原刀位或回放不符 '+name)
        trace._single_export(root,step,rec,tool,block)
        for suffix in ('source','after'):
            trace._small(root/'current_full'/(name+'_'+suffix+'.cls'),v['original_clsf'])
    elif not any(s.startswith('LOAD/') for s in block.splitlines()):
        check = checks['checks'][name]
        raw = trace._small(root/'current_full'/(name+'_source.cls'),check['source_sha256']).decode('gb18030')
        trace._tool_binding(raw,rec,tool,None)
        require([s for s in raw.splitlines() if not s.startswith('LOAD/')] == ('TOOL PATH/'+block).splitlines(),
                '单道换刀之外存在差异 '+name)
        base._replay(root,checks,name,raw[len('TOOL PATH/'):])
    else:
        base._replay(root,checks,name,block)
    moves, _ = trace._trace(block,rec,trace._rates(row),trace.History(box,origin),row['ncm']['fields'])
    low = min(min(m.start[2],m.end[2]) for m in moves)+origin[2]
    tol = max(rec[k] for k in ('in_tolerance','out_tolerance','tolerance'))
    require(len(moves)+1 == motion['points'] and rec['length'] >= rec['fl']
            and rec['fl']+low > box[5]+base.AXIAL+tol, '点数或有效直刃不足 '+name)
    comp = 'CUTCOM/' in block
    lines = block.splitlines()
    paths = [m for m in moves if m.color == 31]
    cuts = tuple(_cut_leg(m,lines,origin,rec['d']) for m in paths
                 if not comp and m.mode == 'F' and not m.difference and m.direction == '平'
                 and m.xy > CL and m.kind in ('直线','圆弧','近轴'))
    return Source(number,name,rec['d']/2,tol,low,cuts,comp,len(paths)-len(cuts))


def ordered(reports):
    """Validate the original sequence. Never sort or search a future group by XY."""
    require(reports, '缺完整进退链')
    roles = (*base.ROLES,'横移')
    for i,row in enumerate(reports):
        require(row.group == 1+i//len(roles) and row.role == roles[i%len(roles)],
                '组号、段次或连接次序变化')
        if i:
            prev = reports[i-1].leg
            require(prev.line < row.leg.line and prev.q == row.leg.p, '原刀位错序、重号或断开')
        if row.role in ('引弧','退弧','清角弧'):
            require(row.leg.arc, '缺圆弧')
            distance(row.leg,row.leg.p[:2])
        if row.role in ('轴降','抬刀'):
            p,q = row.leg.p,row.leg.q
            require(not row.leg.arc and p[:2] == q[:2] and
                    (p[2] > q[2] if row.role == '轴降' else p[2] < q[2]), '轴向运动变化')
        if row.role in ('切入线','清角弧','切出线'):
            require(row.leg.p[2] == row.leg.q[2] and bool(row.leg.arc) == (row.role == '清角弧'),
                    '切削段高度或轨迹类型不符')
        require((row.finding.kind == base.CUT) == (row.role in ('切入线','清角弧','切出线')),
                '切削角色与工序行不符')
    require(reports[-1].role == '离开', '缺末组离开')


def _boundary(row):
    return row.leg.q if row.role == '轴降' else row.leg.p


def timeline(reports, index, proof, tolerance, chord):
    """Separate the chronological prefix, adjacent link, and excluded suffix."""
    target = reports[index]
    require(target.role in ('轴降','抬刀'), '需要轴向目标段')
    p = _boundary(target)
    prefix, future = reports[:index],reports[index+1:]
    link = future[0] if target.role == '轴降' else prefix[-1]
    entering = target.role == '轴降'
    require(link.group == target.group and link.role == ('引弧' if entering else '退弧')
            and (link.leg.p if entering else link.leg.q) == p, '相邻弧不属于当前组或未衔接')
    earlier = [r for r in prefix if r.group != target.group]
    same = [r for r in prefix if r.group == target.group]
    require(all(r.group < target.group for r in earlier) and
            all(r.leg.line < target.leg.line for r in prefix) and
            all(r.leg.line > target.leg.line for r in future), '禁止跨序借用')
    # C37/C42 endpoint coincidence is only a footprint, never a C31 witness.
    def cuts(rows):
        return [r.leg for r in rows if r.finding.kind == base.CUT and r.leg.q[2] <= p[2]+EPS]
    local, older = cuts(same), cuts(earlier)
    minima = {}
    for label,legs in (('local',local),('other',older)):
        # One uncovered point (the disk center) disproves full containment.
        # Covering that point would not prove the rest of the disk clear.
        if legs:
            minima[label] = min(distance(leg,p[:2])-proof.r for leg in legs)
    # Same corner, same role, immediately preceding *higher* layer, for
    # offset diagnostics only. Neither that layer nor another group's link
    # can be credited to the current group.
    def side(r):
        return proof.slot.local(_boundary(r))[1]
    peer = next((r for r in reversed(earlier) if r.role == target.role and side(r)*side(target) > 0
                 and _boundary(r)[2] > p[2]+EPS), None)
    offset = None
    if peer:
        q = _boundary(peer)
        d = math.dist(q[:2],p[:2])
        offset = dict(line=peer.leg.line, xy=d, dz=q[2]-p[2], note=mesh_note(d,chord))
    # A preceding C42/C37 may reach the center but is not a clearing
    # operation. One uncovered rim point can also refute union coverage.
    # No collection of such points is used to certify a clear disk.
    def links(rows):
        return {r.leg.line:distance(r.leg,p[:2])-proof.r for r in rows
                if r.role in ('引弧','退弧') and r.leg.q[2] <= p[2]+EPS}
    prior_layer = [r.leg for r in earlier if min(r.leg.p[2],r.leg.q[2]) <= p[2]+EPS]
    rim_gap = None
    if prior_layer:
        u,v = proof.slot.u
        dy = math.copysign(proof.r,side(target))
        rim = (p[0]-v*dy,p[1]+u*dy)
        rim_gap = min(distance(leg,rim)-proof.r for leg in prior_layer)
    return dict(prior=len(prefix), future=len(future), prior_groups=len(earlier), within=len(same),
                prior_links=links(earlier), same_links=links(same), prior_rim=rim_gap,
                local=[x.line for x in local], other=[x.line for x in older], center_gap=minima,
                later_cuts=[x.line for x in cuts(future)], peer=offset,
                adjacent=link.leg.line, future_arc=entering, sagitta=sagitta(link.leg),
                error_pair=2*(tolerance+CL))


def earlier_paths(sources, point, proof):
    by_op = []
    for i,src in enumerate(sources,1):
        require(src.number == i and src.radius > 0 and src.tolerance > 0, '前序顺序或公差错误')
        candidates = [projection(src,l,point,proof) for l in src.cuts if l.q[2] <= point[2]+EPS]
        fit = [c for c in candidates if c.xy_margin > EPS]
        best = max(fit,key=lambda c:(c.z_margin,c.xy_margin)) if fit else None
        if src.compensated:
            reason = '刀补未核'
        elif src.minimum > point[2]+EPS:
            reason = '刀尖高于此层'
        elif not candidates:
            reason = '无合格等高切削'
        elif best is None:
            reason = ('同深及更深候选不相交' if all(c.distance > src.radius+proof.r+EPS for c in candidates)
                      else '单段不足以包住刀尖')
        elif abs(best.axial) <= EPS:
            reason = '投影覆盖，轴向零余量'
        elif best.z_margin <= EPS:
            reason = '投影覆盖，轴向不足'
        else:
            reason = '前道名义覆盖，仍核目标边界'
        by_op.append(dict(number=i,name=src.name,minimum=src.minimum,rejected=src.rejected,
                          candidates=len(candidates),best=best,reason=reason))
    return by_op


def recheck_span(row, past, sources, proof, tolerance):
    """Recheck only the R9-covered part, independently for each prior cut."""
    p = _boundary(row)
    low = p[2]+row.finding.remaining
    high = max(row.leg.p[2],row.leg.q[2])
    if row.finding.remaining <= 0 or high-low <= EPS or row.leg.p[:2] != row.leg.q[:2]:
        return None
    a,b = (*p[:2],low),(*p[:2],high)
    span = base.Leg(row.leg.line,b,a) if row.role == '轴降' else base.Leg(row.leg.line,a,b)
    witnesses = []
    for v,src in zip(past,sources):
        c = v['best']
        if c is None:
            continue
        require(v['number'] == src.number and v['name'] == src.name, '候选来源不符')
        leg, = [s for s in src.cuts if s.line == c.line]
        require(projection(src,leg,p,proof) == c, '先行扫掠已变化')
        # XY is constant, so the closest point belongs to the same earlier
        # disk for both ends and every interior position of this axial leg.
        support = base.Support(leg.line,lambda x,y,l=leg:distance(l,(x,y)),
                               leg.q[2]+src.tolerance+CL,src.radius-base.EDGE-src.tolerance-CL,src.radius)
        test = base.Proof(proof.slot,proof.top,[support],proof.r,tolerance)
        if test.check(span).kind == base.SWEPT:
            witnesses.append((src.number,leg.line))
    return dict(start=span.p[2],end=span.q[2],witnesses=witnesses) if witnesses else None


def history(data, sources, tolerance, chord):
    reports, proof = data['reports'], data['proof']
    ordered(reports)
    require(len(sources)+1 == data['number'] and sources[-1].name == data['parent']
            and len(set(v.name for v in sources)) == len(sources) and data['name'] not in
            {v.name for v in sources}, '前缀或前道身份不符')
    require(abs(proof.axial-(base.AXIAL+tolerance+CL)) < EPS
            and abs(proof.outer-(proof.r+base.EDGE+tolerance+CL)) < EPS, '清角余量变化')
    results = []
    for index,row in enumerate(reports):
        if row.role not in ('轴降','抬刀') or row.finding.kind not in (base.RISK,base.MISSING):
            continue
        p = _boundary(row)
        past = earlier_paths(sources,p,proof)
        time = timeline(reports,index,proof,tolerance,chord)
        threshold = min((p[2]-v['best'].z_margin for v in past if v['best']),default=None)
        if threshold is not None:
            threshold = max(threshold,proof.slot.floor+proof.axial)
        wall = proof.slot.wall(p)-proof.r
        # The floor constraint applies even if another sweep were deeper.
        floor = p[2]-proof.slot.floor
        results.append(dict(group=row.group,role=row.role,line=row.leg.line,point=p,wall=wall,
                            floor=floor,prior=past,timeline=time,threshold=threshold,
                            span=recheck_span(row,past,sources,proof,tolerance),
                            unresolved=row.finding.remaining,mesh_note=mesh_note(floor,chord)))
    require(results, '没有可定位的轴向待核段')
    return results


def inspect(folder, summary, operation=None):
    # R9 remains the only source of motion classification and its existing
    # holds. This second pass only explains the witnesses for axial holds.
    data = base.inspect(folder,summary,operation)
    root, docs = base._read(folder,summary)
    blocks, checks = base._clsf(root,docs)
    st = docs['stages']
    names, n = st['operations'], data['number']
    station, = docs['current']['stations']
    require(n == len(names) and names[-1] == data['name'] and station['operations'] == names
            and station['support'] == [0.,0.,1.] and data['digest'] == st['cleanup']['clsf_sha256'],
            '刀位批次、装夹或前缀不符')
    box,origin = base.entry._blank(docs['plan'],docs['plan']['analysis']['bounds'])
    require(origin == data['origin'] and [i+1 for i,s in enumerate(blocks[names[-1]].splitlines())
            if s.startswith('GOTO/')][1:] == [r.leg.line for r in data['reports']], '工序刀位行映射变化')
    rows = docs['parameters']['operations']
    sources = [_prior(root,docs,blocks,checks,j+1,box,origin,rows[j-1]['record']['tool_id'] if j else None)
               for j in range(n-1)]
    require([l.line for l in sources[-1].cuts] == [s.line for s in data['proof'].supports],
            '前道与原净空证据不符')
    rec = rows[-1]['record']
    tolerance = max(rec[k] for k in ('in_tolerance','out_tolerance','tolerance'))
    material = json.loads(trace._small(root/'cleanup/material.json'))
    require(material['mesh'] == st['cleanup']['mesh'] and material['production_release'] is False
            and [v['name'] for v in material['operations'] if v['status'] == 'GENERATED'] == names,
            '材料回执不符')
    chord = material['profile']['ipw']['chordal_tolerance_mm']
    require(base.entry._finite(chord) and chord > 0, '缺历史弦差')
    return dict(name=data['name'],digest=data['digest'],stops=data['stops'],chord=chord,
                sources=sources,results=history(data,sources,tolerance,chord))


def display(report):
    print('REVIEW',report['name'],'SHA256='+report['digest'])
    print('绝对坐标 mm。L 从各自 TOOL PATH 算起。材料回执所在工序',report['stops'],
          '历史弦差',report['chord'],'只作尺度比较。')
    print('前道按程序顺序列出。候选仅含同深或更深、未启用刀补的合格等高 C31。')
    for r in report['results']:
        print('组%d L%d %s (%.4f,%.4f,%.4f) 壁距余量%.4f 底面余量%.4f 仍未证≤%.4f' %
              (r['group'],r['line'],r['role'],*r['point'],r['wall'],r['floor'],r['unresolved']))
        for v in r['prior']:
            detail = ''
            b = v['best']
            if b:
                detail = ' L%d 刀心距%.4f 径向余量%.4f 扣界后%.5f 轴向扣界后%+.5f' % (
                    b.line,b.distance,b.radial,b.xy_margin,b.z_margin)
            print('  #%d %s 最低Z%.4f 候选%d 排除C31数%d %s%s' % (
                v['number'],v['name'],v['minimum'],v['candidates'],v['rejected'],v['reason'],detail))
        span = r['span']
        if span:
            print('  独立复核名义连续段 Z%.4f→%.4f 支持源' % (span['start'],span['end']),
                  ' '.join('#%d L%d'%item for item in span['witnesses']))
        t = r['timeline']
        print('  本道在此之前%d段 其他组%d 本组%d 后续%d段全部排除' %
              (t['prior'],t['prior_groups'],t['within'],t['future']))
        for label,k in (('本组','local'),('前组','other')):
            print('  同深或更深的先行切削',label,t[k],
                  ('刀心至最近扫掠外缘%+.6f' % t['center_gap'][k]) if t[k] else '')
        print('  后续同深或更深 C31 排除',t['later_cuts'])
        for label,links in (('本组',t['same_links']),('前组',t['prior_links'])):
            if links:
                print('  '+label+'先行引退弧至本刀心的外缘间距，未计清料',
                      ' '.join('L%d %+.6f' % pair for pair in links.items()))
        if t['prior_rim'] is not None:
            print('  前组同深全部运动至本刀同侧缘间距%+.6f，扣误差后%+.6f' %
                  (t['prior_rim'],t['prior_rim']-t['error_pair']))
        print('  相邻弧L%d %s 端点重合，未计清料。单弦弓高约%.6f，双段坐标与工序公差合计%.5f' %
              (t['adjacent'],'尚未开始' if t['future_arc'] else '已结束',t['sagitta'],t['error_pair']))
        if t['peer']:
            p = t['peer']
            print('  前层同侧 L%d 高%.4f XY偏移%.4f %s' % (p['line'],p['dz'],p['xy'],p['note']))
        if r['threshold'] is not None:
            print('  所列前序单段证明要求 Z>%.5f。%s，保留原待核。' % (r['threshold'],r['mesh_note']))
    print('仅核对导出名义几何。未取得逐段实测材料，未作连续实物净空或生产放行。')


def main(argv=None):
    p = argparse.ArgumentParser(description='只读追踪清角轴向段的前序扫掠。1 待核，2 缺证或不支持。')
    p.add_argument('folder',type=Path)
    p.add_argument('summary',type=Path)
    p.add_argument('--operation')
    args = p.parse_args(argv)
    try:
        display(inspect(args.folder,args.summary,args.operation))
        return 1
    except (ValueError,OSError,KeyError,IndexError,TypeError,AttributeError,ArithmeticError,StopIteration) as exc:
        print('缺证或不支持，禁止放行',str(exc),file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
