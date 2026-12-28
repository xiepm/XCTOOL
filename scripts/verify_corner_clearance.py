"""Read-only open-pocket corner clearance in the common +Z frame.

Only proofs about nominal swept flat tips are reported. No mesh sampling,
no assumed feed roles, no inference from the final stock to an earlier move.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))

import WorkbenchCsvMotionTrace as trace
import WorkbenchEntryAudit as entry
import WorkbenchIndexedEntry as indexed
import WorkbenchNcm as ncm
import WorkbenchSlotCorner as corner
from WorkbenchRampTrace import _E as CL_ERROR

require = entry._require
AXIAL = indexed.AXIAL_MARGIN
EDGE = indexed.EDGE_MARGIN
OUT, SWEPT, RISK, MISSING, CUT = '初块外', '前扫掠', '可能接触', '缺证', '切削'
ROLES = ('接近', '轴降', '引弧', '切入线', '清角弧', '切出线', '退弧', '抬刀', '离开')
SHA_KEYS = dict(preflight='preflight_sha256', prepath='prepath_sha256',
                parameters='parameters_sha256', preflight_comparison='comparison_sha256',
                stages='stages_sha256')


def _read(folder, summary):
    """Same 11 small JSON hashes as the batch verifier. No file from a mesh path."""
    folder = Path(folder).absolute()
    q = json.loads(trace._small(Path(summary).absolute()))
    require(q['scope'] == 'batch' and q['state'] == 'readback_complete_review'
            and q['simulation_only'] is True and q['production_release'] is False
            and re.fullmatch('[A-Za-z0-9_-]+', q['case']), '缺完整批次参数复核')
    case = folder/'output'/q['case']
    root, = (p for p in (case/'reports'/'Current').glob('XC_*') if p.is_dir())
    paths = {k: root/(k+'.json') for k in ('current', 'plan', *SHA_KEYS)}
    paths.update({k: folder/(k+'.json') for k in ('review', 'suite', 'input')}, run=case/'run.json')
    hashes, docs = {}, {}
    for name, file in paths.items():
        raw = trace._small(file)
        hashes[name] = hashlib.sha256(raw).hexdigest()
        docs[name] = json.loads(raw)
    run, rv, info, st = (docs[k] for k in ('run', 'review', 'current', 'stages'))
    require(ncm.digest(hashes) == q['evidence_sha256'] and hashes['plan'] == q['plan_sha256']
            and all(info[field] == hashes[key] for key, field in SHA_KEYS.items())
            and hashes['prepath'] == st['prepath_sha256'], '批次或算前参数摘要不符')
    require(Path(rv['receipt']) == paths['run'] and rv['rc'] == 0 and rv['saved_verified'] is True
            and rv['input_unchanged'] is True and run['complete'] is True and run['test']['key'] == q['case']
            and run['part_sha256'] == q['input_part_sha256'] == docs['input']['part_sha256']
            and all(d['production_release'] is False for d in (rv, info, st, docs['parameters'])),
            '保存回执或输入绑定不符')
    names = st['operations']
    rows = docs['parameters']['operations']
    events = st['csv_frame']['steps'] + st['auxiliary']
    # Only original CSV or directly derived steps count as table operations.
    require(names == info['operations'] == run['operations'] == rv['operations'] == [r['id'] for r in rows]
            and len(names) == q['bound_operations']
            and q['table_operations'] == sum('source' in s or 'derived_from' in s for s in events)
            and st['original_operations'] + [s['name'] for s in st['auxiliary']] == names
            and st['final_verification'] == 'cleanup', '工序、表格或派生顺序不符')
    corner.replay(st, docs['parameters'])
    return root, docs


def _clsf(root, docs):
    st, info = docs['stages'], docs['current']
    names = st['operations']
    digest = st['cleanup']['clsf_sha256']
    raw = trace._small(root/'cleanup.cls', digest)
    trace._small(root/'before_labels.cls', digest)
    named = trace._small(root/'named.cls', info['named_cls_sha256'])
    blocks = trace._blocks(raw.decode('gb18030'), names, info['labels'], named.decode(info['label_encoding']))
    require(len(names) == st['cleanup']['operations'] and raw.count(b'GOTO/') == st['cleanup']['goto'],
            '整批刀位数或工序数不符')
    checks = json.loads(trace._small(root/'current_full'/'checks.json', info['replay']['sha256']))
    require(checks['production_release'] is False and checks['expected'] == names,
            '会话回放顺序不符')
    return dict(zip(names, blocks)), checks


def _material_stops(root, st):
    stops = []
    for phase in ('original', 'cleanup'):
        info = json.loads(trace._small(root/phase/'material.json'))
        names = [v['name'] for v in info['operations']]
        require(info['production_release'] is False and info['mesh'] == st[phase]['mesh']
                and info['status'] == st[phase]['status'] == 'MESH_GENERATED'
                and names == st['operations'][:st[phase]['operations']], '材料回执前缀不符')
        stops.append(len(names))
    return stops


@dataclass(frozen=True)
class Slot:
    """Cross-section relative to the line joining the two corner centers."""
    origin: tuple
    u: tuple
    radius: float
    half: float
    floor: float
    top: float
    end: float

    def local(self, p):
        x, y = p[0]-self.origin[0], p[1]-self.origin[1]
        return self.u[0]*x+self.u[1]*y, self.u[0]*y-self.u[1]*x

    def wall(self, p):
        # Signed clearance to the rounded pocket boundary, extending both
        # side walls conservatively towards the open end. Account for fillets.
        x, y = self.local(p)
        b = abs(y) - (self.half-self.radius)
        if x < 0. and b > 0.:
            return self.radius - math.hypot(x, b)
        return min(x+self.radius, self.half-abs(y))


    def tangent(self, point, radius):
        """Nominal closest point of the flat disk on a wall at the arc junction."""
        if abs(self.wall(point)-radius) > CL_ERROR:
            return None
        x, y = self.local(point)
        dx = min(x, 0.)
        dy = math.copysign(max(abs(y)-(self.half-self.radius), 0.), y)
        d = math.hypot(dx, dy)
        if d <= CL_ERROR:
            return None
        x0, y0 = self.u
        return (point[0] + radius*(dx*x0-dy*y0)/d, point[1] + radius*(dx*y0+dy*x0)/d)


def _near(a, b):
    return entry._finite(a) and entry._finite(b) and abs(a-b) < 1.e-6


def _slot(plan, ev):
    item, = (v for v in plan['process_lookup']['items'] if v['feature_id'] == ev['feature'])
    dims = item['dimensions']
    raw = plan['analysis']['faces']
    faces = {v['tag']: v for v in raw}
    wall_tags = dims['side_face_tags']
    require(item['kind'] == 'open_pocket' and len(faces) == len(raw) and len(set(wall_tags)) == 6
            and ev['face_tags'] == dims['seed_face_tags'] and ev['axis'] == [0., 0., 1.],
            '开放槽特征、刀轴或侧面绑定不符')
    seed, = ev['face_tags']
    floor = faces[seed]
    base, top = floor['bounds'][2], plan['analysis']['bounds'][5]
    radius, width = dims['inner_radius_mm'], dims['width_mm']
    require(floor['uf_type'] == 22 and math.dist(floor['normal'], (0., 0., 1.)) < 1.e-6
            and _near(floor['bounds'][5], base) and _near(top-base, dims['depth_mm'])
            and 0 < 2*radius < width and _near(radius, ev['radius_mm']), '底面或圆角尺寸不符')
    require(len(wall_tags) == 6 and len(floor['edge_tags']) == 6
            and set(item['face_tags']) == set(wall_tags) | {seed}, '底面、岛屿或分区不符')
    sides = [faces[t] for t in wall_tags]
    require(set(floor['edge_tags']) <= set().union(*(set(v['edge_tags']) for v in sides)),
            '底面存在未核对的边')
    fillets = [v for v in sides if v['uf_type'] != 22]
    require(len(fillets) == 2 and {v['tag'] for v in fillets} == set(ev['corner_tags'])
            and all(len(set(v['edge_tags']) & set(floor['edge_tags'])) == 1 for v in sides),
            '清根角或底面邻接不符')
    for f in fillets:
        require(f['uf_type'] == 16 and f['sense'] == -1 and _near(abs(f['direction'][2]), 1.)
                and _near(f['radius'], radius) and _near(f['bounds'][2], base)
                and _near(f['bounds'][5], top) and _near(f['uv_bounds'][1]-f['uv_bounds'][0], math.pi/2),
                '非等半径竖直内四分之一圆柱')
    a, b = fillets
    back, = (v for v in sides if v['uf_type'] == 22 and all(
        set(v['edge_tags']) & set(f['edge_tags']) for f in fillets))
    u = tuple(back['normal'][:2])
    origin = tuple((a['point'][k]+b['point'][k])/2 for k in (0, 1))
    slot = Slot(origin, u, radius, width/2, base, top, dims['length_mm']-radius)
    require(_near(math.hypot(*u), 1.) and _near(back['normal'][2], 0.)
            and _near(slot.local(back['point'])[0], -radius) and slot.end > 0
            and _near(math.dist(a['point'][:2], b['point'][:2]), width-2*radius), '槽端坐标基准不符')
    mouth, = (v for v in sides if v['uf_type'] == 22 and v != back
              and not any(set(v['edge_tags']) & set(f['edge_tags']) for f in fillets))
    require(_near(slot.local(mouth['point'])[0], slot.end)
            and math.dist(mouth['normal'], (*u, 0.)) < 1.e-6, '开口位置或法向不符')
    for f in fillets:
        x, y = slot.local(f['point'])
        require(_near(x, 0.) and _near(abs(y), slot.half-radius), '圆心间距或方向不符')
        side, = (v for v in sides if v['uf_type'] == 22 and v != back
                 and set(v['edge_tags']) & set(f['edge_tags']))
        sign = math.copysign(1., y)
        require(_near(slot.local(side['point'])[1], sign*slot.half)
                and math.dist(side['normal'], (sign*u[1], -sign*u[0], 0.)) < 1.e-6,
                '槽宽、侧壁法向或圆角相切关系不符')
    return slot


@dataclass(frozen=True)
class Leg:
    line: int
    p: tuple
    q: tuple
    arc: tuple = ()

    @property
    def length(self):
        if self.arc:
            return abs(self.arc[4])*self.arc[2]
        return math.dist(self.p, self.q)

    def point(self, t):
        if not self.arc:
            return tuple(a+t*(b-a) for a, b in zip(self.p, self.q))
        x, y, r, start, turn = self.arc
        angle = start + t*turn
        return x+r*math.cos(angle), y+r*math.sin(angle), self.p[2]


def _leg(move, lines, origin, diameter):
    def absolute(p):
        return tuple(a+b for a, b in zip(p, origin))
    arc = ()
    if move.kind in ('螺旋', '圆弧'):
        text = lines[move.line-2]
        require(move.kind == '圆弧' and text.startswith('CIRCLE/'), '需等高圆弧 L%d' % move.line)
        c, start, sweep, turns = entry._arc(text[7:], move.start, move.end, diameter)
        require(int(turns or 1) == 1 and abs(sweep-math.pi/2) <= .0003/c[6],
                '引退或清角弧方向、圆心角异常 L%d' % move.line)
        arc = (origin[0]+c[0], origin[1]+c[1], c[6], start, -c[5]*sweep)
    leg = Leg(move.line, absolute(move.start), absolute(move.end), arc)
    require(leg.length > CL_ERROR and math.dist(leg.point(0.), leg.p) <= CL_ERROR
            and math.dist(leg.point(1.), leg.q) <= CL_ERROR, '短段或圆弧端点超差 L%d' % leg.line)
    return leg


@dataclass(frozen=True)
class Support:
    line: int
    distance: object
    level: float
    radius: float
    nominal: float


@dataclass(frozen=True)
class Result:
    kind: str
    sources: tuple = ()
    reason: str = ''
    remaining: float = 0.


class Proof:
    """Bounds over a whole trajectory. No finite set of clear samples suffices.

    The center of a true circular subarc remains within the (chord) radius
    2 R sin(sweep / 4) about its midpoint. Distance to a closed set is
    1-Lipschitz. A strict gap above that radius proves this entire subarc.
    A straight interval is contained if both ends fit the SAME convex capsule.
    Subdividing a failed enclosure can use different supporting capsules.
    """
    def __init__(self, slot, blank_top, supports, radius, tolerance):
        self.slot = slot
        self.top = blank_top
        self.supports = supports
        self.r = radius
        self.outer = radius + EDGE + tolerance + CL_ERROR
        self.axial = AXIAL + tolerance + CL_ERROR

    def rim(self, p):
        point = self.slot.tangent(p, self.r)
        if point is None or not self.supports:
            return None
        # A single witness distinguishes a possible missed sliver. Its absence
        # cannot establish clearance of the rest of the arc or tip.
        outside = min(s.distance(*point)-s.nominal for s in self.supports)
        return point, outside

    def _inside(self, p, h):
        x, _ = self.slot.local(p)
        return (x + self.outer + h < self.slot.end and self.slot.wall(p) > self.outer+h
                and p[2] > self.slot.floor+self.axial+1.e-10)

    def _bound(self, leg, lo, hi, budget):
        if budget[0] <= 0:
            return Result(MISSING, reason='连续包络细分不足')
        budget[0] -= 1
        a, b = leg.point(lo), leg.point(hi)
        z = min(a[2], b[2])
        if z > self.top + self.axial + 1.e-10:
            return Result(OUT)
        if not self.supports:
            return Result(MISSING, reason='无合格前序覆盖')
        if z <= self.slot.floor + self.axial + 1.e-10:
            return Result(RISK, reason='底面间隙不足')
        if not all(self._inside(p, 0.) for p in (a, b)):
            return Result(RISK, reason='壁面间隙不足或超出槽域')
        active = [s for s in self.supports if s.level+self.axial+1.e-10 < z]
        if not active:
            return Result(RISK, reason='前序深度不足')
        mid = (lo+hi)/2
        p = leg.point(mid)
        if leg.arc:
            delta = abs(leg.arc[4])*(hi-lo)
            require(delta <= math.tau, '未支持多圈弧')
            h = 2*leg.arc[2]*math.sin(delta/4)
            if self._inside(p, h):
                for s in active:
                    if s.distance(*p[:2])+self.outer+h+1.e-10 < s.radius:
                        return Result(SWEPT, (s.line,))
        else:
            for s in active:
                if max(s.distance(*a[:2]), s.distance(*b[:2])) + self.outer+1.e-10 < s.radius:
                    return Result(SWEPT, (s.line,))
        # A failed point may rule out the proof, never establish clearance.
        for point in (a, p, b):
            if not self._inside(point, 0.):
                return Result(RISK, reason='内弧触壁范围待核')
            if not any(s.distance(*point[:2])+self.outer+1.e-10 < s.radius for s in active):
                return Result(RISK, reason='前序未包住整刀尖')
        if (hi-lo)*leg.length < CL_ERROR:
            return Result(MISSING, reason='小于导出分辨界')
        left = self._bound(leg, lo, mid, budget)
        if left.kind not in (OUT, SWEPT):
            return left
        right = self._bound(leg, mid, hi, budget)
        if right.kind not in (OUT, SWEPT):
            return right
        return Result(SWEPT, tuple(sorted(set(left.sources+right.sources))))

    def check(self, leg, reverse=False):
        whole = self._bound(leg, 0., 1., [1024])
        if whole.kind in (OUT, SWEPT):
            return whole
        # Only bound a fully proved prefix (approach) or suffix (exit).
        # Even if both endpoints are clear, an unproved middle stays held.
        lo, hi = 0., 1.
        for _ in range(18):
            mid = (lo+hi)/2
            a, b = (1.-mid, 1.) if reverse else (0., mid)
            if self._bound(leg, a, b, [512]).kind in (OUT, SWEPT):
                lo = mid
            else:
                hi = mid
        return Result(whole.kind, reason=whole.reason, remaining=math.ceil(leg.length*(1.-lo)*10000)/10000)


def _replay(root, checks, name, block):
    require(re.fullmatch('[A-Za-z0-9_-]+', name), '工序名异常')
    v = checks['checks'][name]
    require(v['source'] == name and v['passed'] is True and v['production_release'] is False
            and v['path_unchanged'] is True and v['matched'] is True and v['verified'] is True
            and v['motions'] == block.count('GOTO/') and v['original_clsf'] == v['after_sha256']
            == v['source_sha256'], '会话回放或点数不符 '+name)
    for role in ('before', 'source', 'after'):
        raw = trace._small(root/'current_full'/(name+'_'+role+'.cls'), v['original_clsf'])
        require(raw.decode('gb18030') == 'TOOL PATH/'+block, '回放与整批刀位不符 '+name)


def _operation(root, docs, checks, block, ev, box, origin):
    st = docs['stages']
    name = ev['name']
    row, = (r for r in docs['parameters']['operations'] if r['id'] == name)
    rec = row['record']
    pre = docs['prepath']
    before, = (i['record'] for i in pre['items'] if i['record']['name'] == name)
    ncm.bound_snapshot(name, pre['ncm_sha256'], {name: row['ncm']})
    _replay(root, checks, name, block)
    tool, = (v for v in st['tools'] if v['name'] == rec['tool'])
    trace._tool_binding(block, rec, tool, None)
    motion = st['cleanup']['motion']['operations'][name]
    basis = rec['depth_basis']
    require(name == rec['name'] and all(rec[k] == v for k, v in before.items())
            and ev['tool'] == rec['tool_id'] and ev['retained'] is True
            and rec['kind'] == 'flat' and rec['radius'] == 0 and rec['ipw_check'] is True
            and rec['collision_check'] is True and ev['axis'] == motion['axis'] == basis['axis'] == [0., 0., 1.]
            and motion['refixture'] is False and basis['source'] == 'initial_block_clsf'
            and basis['clsf_sha256'] == st['cleanup']['clsf_sha256']
            and _near(basis['stock_top_mm'], box[5]) and all(entry._finite(rec[k]) and rec[k] > 0
            for k in ('d', 'fl', 'length', 'in_tolerance', 'out_tolerance', 'tolerance'))
            and rec['length'] >= rec['fl'] and tool['parameters']['TlShankDiaBuilder'] <= rec['d']
            and 'CUTCOM/' not in block, '算前、刀具、装夹或补偿不符 '+name)
    moves, _ = trace._trace(block, rec, trace._rates(row), trace.History(box, origin), row['ncm']['fields'])
    require(len(moves)+1 == motion['points'] and _near(min(m.end[2] for m in moves)+origin[2],
            basis['clsf_tip_min_mm']), '深度或点数不符 '+name)
    require(all(m.mode != '未知' for m in moves), '运动模态不全 '+name)
    lines = block.splitlines()
    legs = [_leg(m, lines, origin, rec['d']) for m in moves]
    atol = max(rec[k] for k in ('in_tolerance', 'out_tolerance', 'tolerance'))
    require(min(min(v.p[2], v.q[2]) for v in legs) + rec['fl'] > box[5] + AXIAL + atol,
            '刃长不能覆盖初始块 '+name)
    return rec, atol, moves, legs

def _supports(moves, legs, rec, atol, slot):
    inner = rec['d']/2 - EDGE - atol - CL_ERROR
    require(inner > 0., '前刀有效半径不足')
    result = []
    for m, leg in zip(moves, legs):
        if m.color != 31:
            continue
        require(not leg.arc and m.mode == 'F' and not m.difference and leg.p[2] == leg.q[2]
                and abs(leg.q[2]-slot.floor) <= CL_ERROR, '前道底面线段未绑定 L%d' % leg.line)
        result.append(Support(leg.line, indexed.distance(leg.p, leg.q), leg.q[2]+atol+CL_ERROR,
                              inner, rec['d']/2))
    require(result, '无先行底面等高扫掠')
    return result


@dataclass(frozen=True)
class Report:
    group: int
    role: str
    leg: Leg
    finding: Result


def _groups(moves, legs, proof):
    """An entire approach-to-return chain, including every short link."""
    require(len(moves) == len(legs), '分段计数不符')
    pending, results = [], []
    groups = 0
    for move, leg in zip(moves, legs):
        if move.color == 186:
            require(groups and not pending and move.direction == '平' and not leg.arc
                    and move.mode == 'RAPID', '多余连接或非等高横移 L%d' % leg.line)
            results.append(Report(groups, '横移', leg, proof.check(leg)))
            continue
        index = len(pending)
        role = ROLES[index]
        require(move.color == (211, 42, 42, 31, 31, 31, 37, 37, 211)[index]
                and bool(leg.arc) == (index in (2, 4, 6)) and move.mode == 'F'
                and (move.direction == '降' and move.kind == '轴向' if index < 2 else
                     move.direction == '升' and move.kind == '轴向' if index > 6 else
                     move.direction == '平'), '缺段、方向或轨迹形状不符 L%d' % leg.line)
        if index == 4:
            x, y = proof.slot.local(leg.arc[:2])
            require(abs(x) <= CL_ERROR and abs(abs(y)-proof.slot.half+proof.slot.radius) <= CL_ERROR
                    and abs(leg.arc[2]+proof.r-proof.slot.radius) <= CL_ERROR,
                    '清角弧与目标内圆角不符 L%d' % leg.line)
        finding = Result(CUT) if index in (3, 4, 5) else proof.check(leg, reverse=index >= 6)
        pending.append(Report(groups+1, role, leg, finding))
        if len(pending) == len(ROLES):
            groups += 1
            results.extend(pending)
            pending = []
    require(groups and not pending and results[-1].role == '离开' and len(results) == len(moves),
            '进退链截断或遗漏连接')
    return results


def inspect(folder, summary, operation=None):
    root, docs = _read(folder, summary)
    st, plan = docs['stages'], docs['plan']
    pre = docs['prepath']
    require(pre['allowed'] is True and pre['errors'] == [] and pre['production_release'] is False
            and pre['simulation_only'] is True and st['operations'] == [v['record']['name'] for v in pre['items']],
            '算前未绑定或存在错误')
    ev, = (s for s in st['auxiliary'] if re.fullmatch('REST_CORNER_[0-9]+', s['name'])
           and (not operation or operation == s['name']))
    parent, = (s for s in st['auxiliary'] if s['name'] == ev['after_finish'])
    number = st['operations'].index(ev['name']) + 1
    actual = parent['actual']
    require(number >= 2 and st['operations'][number-2] == parent['name'] and actual['auto_wall'] is True
            and actual['walls_only'] is False and actual['area'] == ev['face_tags']
            and actual['side_stock'] == actual['floor_stock'] == actual['bottom_offset'] == 0.,
            '清根前序或底侧精修余量不符')
    box, origin = entry._blank(plan, plan['analysis']['bounds'])
    require(origin == docs['run']['origin'] and plan['config']['setup_binding']['blank'] == docs['run']['blank'],
            '初始块或装夹原点不符')
    blocks, checks = _clsf(root, docs)
    slot = _slot(plan, ev)
    previous, t0, pm, pl = _operation(root, docs, checks, blocks[parent['name']], parent, box, origin)
    rec, t1, moves, legs = _operation(root, docs, checks, blocks[ev['name']], ev, box, origin)
    require(previous['wall_stock'] == previous['floor_stock'] == 0.
            and 0 < rec['d'] < 2*slot.radius < previous['d'], '前刀、清角刀或底面留量不符')
    supports = _supports(pm, pl, previous, t0, slot)
    proof = Proof(slot, box[5], supports, rec['d']/2, t1)
    reports = _groups(moves, legs, proof)
    return dict(name=ev['name'], parent=parent['name'], number=number,
                digest=st['cleanup']['clsf_sha256'], stops=_material_stops(root, st),
                proof=proof, reports=reports, origin=origin, allowance=previous['allowance'])


def _display(data, detail=False, group=None):
    reports = data['reports']
    proof = data['proof']
    print('REVIEW %s 前序 %s  SHA256=%s' % (data['name'], data['parent'], data['digest']))
    print('绝对坐标 mm  原点 %s  槽底 Z%.4f  初块顶 Z%.4f  刀半径 %.4f'
          % (data['origin'], proof.slot.floor, proof.top, proof.r))
    print('材料回执对应工序 %s  前道扫掠 L%s  保留前道通用留量读数 %s'
          % (data['stops'], ','.join(str(s.line) for s in proof.supports), data['allowance']))
    print('初块外及前扫掠仅证名义刀尖净空。可能接触与缺证均待核。括号内为沿路径未证长度上界 mm。')
    print('前道最低支持 Z%.5f，需严格高于此值。切点超出量仅相对前道名义等高线扫掠。'
          % min(s.level+proof.axial for s in proof.supports))
    print('各行从本工序 TOOL PATH 算 L1。进入侧从末端、退出侧从起点量未证区间。')
    require(not group or group in {r.group for r in reports}, '无指定组')
    for i in sorted({r.group for r in reports}):
        if group and i != group:
            continue
        batch = [r for r in reports if r.group == i]
        print('组%02d Z%.4f  ' % (i, batch[1].leg.q[2]) + '  '.join(
              '%sL%d %s%s' % (r.role, r.leg.line, r.finding.kind,
                              ('(%.4f)' % r.finding.remaining) if r.finding.remaining else '')
              for r in batch))
        if detail:
            for row in batch:
                leg, result = row.leg, row.finding
                text = '，'.join('L%d' % line for line in result.sources) or result.reason
                if row.role in ('引弧', '退弧'):
                    rim = proof.rim(leg.q if row.role == '引弧' else leg.p)
                    if rim:
                        point, gap = rim
                        text += ' 目标壁名义切点 (%.5f,%.5f) 超出量%+.6f' % (*point, gap)
                print('  %s L%d %s→%s %s %s %s' % (
                    row.role, leg.line, tuple(round(x, 5) for x in leg.p), tuple(round(x, 5) for x in leg.q),
                    ('R%.4f' % leg.arc[2]) if leg.arc else '', result.kind, text))
    print('全工序统计 ' + '  '.join('%s %d' % item for item in Counter(
        r.finding.kind for r in reports).items()))
    print('待补 第%d道后输入材料及第%d道内接触前后逐段状态。未验证实物、夹具、刀柄或机床，不放行。'
          % (data['number']-1, data['number']))


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读开放槽清角连续净空复核，1 待核，2 缺证或不支持。')
    parser.add_argument('folder', type=Path)
    parser.add_argument('summary', type=Path)
    parser.add_argument('--operation')
    parser.add_argument('--group', type=int)
    parser.add_argument('--detail', action='store_true')
    opts = parser.parse_args(argv)
    try:
        require(opts.group is None or opts.group > 0, '组号须为正整数')
        data = inspect(opts.folder, opts.summary, opts.operation)
        _display(data, opts.detail, opts.group)
        return 2 if any(r.finding.kind == MISSING for r in data['reports']) else 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError,
            IndexError, StopIteration) as error:
        print('缺证或不支持，勿判净空  '+str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
