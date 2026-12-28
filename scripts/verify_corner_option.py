"""Offline alternative for a single straight open slot. Never an NC writer.

Reconstruct only a mathematical candidate. Keep the rounded end and C31
cuts, move the vertical legs outside the original stock, and grade the
incoming and outgoing curves by their projected arclength. No NX imports,
toolpath edits, machining approval, or inference of a cutter's ramp limit.
"""
import argparse
from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

import verify_corner_history as history

b = history.base
need = b.require
EPS = 1.e-8
HEADERS = Path('D:/Program Files/Siemens/NX2412/UGOPEN/NXOpen')
# Records a local SDK audit. Fixed header versions do not imply the installed
# operation accepts a combination, or will retain it in the generated CL.
SDK = {
    'CavityMillingBuilder': 'bec6593da7d91a7937970a9995e6ef7b4b5317d1ec172c920f17367ea87776ab',
    'PlanarOperationBuilder': '7f186e86442ef091d12ac8a202eee914b91c974e47757e7bcca9a68da375a0d4',
    'NcmPlanarBuilder': 'f46dc0dcc9581afc1aed0aafcd463d89ca4fcbd906af5f3c50b275a1f64020c2',
    'NcmPlanarEngRetBuilder': '0630207482ba34f1b27f701997c4a792489841635958db891b2064b6fd482cd8',
}


def sdk():
    for name,pin in SDK.items():
        p = HEADERS/('CAM_'+name+'.hxx')
        need(p.resolve() == p and p.is_file() and p.stat().st_size < 200000
             and hashlib.sha256(p.read_bytes()).hexdigest() == pin, 'NX 2412 SDK 版本待核 '+name)


@dataclass(frozen=True)
class Setup:
    proof: object
    box: tuple
    mouth: float
    outer_x: float
    clearance: float
    lead: float
    rise: float
    minimum: float
    tolerance: float
    floor_cut: object
    min_length: float
    effect: float


def native(rec, fields, tool, plan):
    open_key = 'EngageOpenAreaBuilder.'
    close = 'EngageClosedAreaBuilder.'
    exit_key = 'RetractAreaBuilder.'
    def length(key):
        return b.ncm._distance(fields[open_key+key],rec['d'])
    expected = {
        'Root.InitialType':0, 'Root.FinalType':0, 'ClearanceBuilder.ClearanceType':3,
        'Root.TransferWithinLevelsType':3, 'Root.TransferWithinLevelsWith':0,
        'Root.TransferBetweenLevelsType':0,
        'EngageInitialOpenBuilder.EngRetType':0, 'EngageInitialClosedBuilder.EngRetType':0,
        'RetractFinalBuilder.EngRetType':0, close+'EngRetType':3, open_key+'EngRetType':7,
        exit_key+'EngRetType':2, open_key+'IfEngageDoesNotFit':1,
        open_key+'HeightFrom':1, open_key+'MinimumClearance':1, exit_key+'MinimumClearance':2,
    }
    for k,v in expected.items():
        need(type(fields[k]) is int and fields[k] == v, '本次比较的 NCM 模态不符 '+k)
    for k in ('ExtendBeforeArc','ExtendAfterArc'):
        f = fields[open_key+k]
        need(f['value'] == 0 and f['unit'] == 'mm' and f['intent'] == 0, '原弧已有延伸')
    need(all(fields['TransferAvoidance'+item+'Builder.'+field] == 0
             for item in ('From','Start','Return','Gohome') for field in ('PointStatus','ToolAxisStatus'))
         and fields['Root.LimitEngRetToCutRegion'] is False, '存在自定义起止点或切削区限制')
    need(fields['Root.CollisionCheck'] is True and fields[open_key+'StartAtArcCenter'] is False
         and fields[open_key+'UseEffectDist'] is True and fields[open_key+'IgnoreBlankOnTrimSide'] is False
         and fields[open_key+'RampAngle'] == rec['open_ramp_setting'] == 0.
         and fields[open_key+'SwingAngle'] == 0. and fields[open_key+'ArcAngle'] == 90.
         and fields[close+'HelicalRampAngleBuilder']['value'] == rec['closed_helix_setting'],
         '角度、起点、修剪或碰撞检查变化')
    clear = plan['config']['setup_binding']['clearance']
    plane = fields['ClearanceBuilder.PlaneXform']
    need(plane == clear['origin'] + clear['normal'] and plane[3:] == [0.,0.,1.],
         '工作平面和原生净空面不符')
    p = tool['parameters']
    assembly = tool['assembly']
    need(rec['builder'] == 'CavityMillingBuilder' and rec['subtype'] == 'CAVITY_MILL'
         and rec['kind'] == 'flat' and rec['radius'] == 0 and rec['flutes'] == p['TlNumFlutesBuilder']
         and rec['d'] == p['TlDiameterBuilder'] == p['TlShankDiaBuilder']
         and rec['tool_id'] == tool['source_id'] == assembly['selected_tool_id']
         and assembly['native_verified'] is True and assembly['builder_readback_matches'] is True
         and rec['floor_stock'] == rec['wall_stock'] == rec['allowance'] == 0.
         and rec['ipw_check'] is True and rec['collision_check'] is True,
         '刀具、直柄、工序类型、余量或原生检查不符')
    return dict(lead=length('RadiusBuilder'),rise=length('HeightBuilder'),
                clearance=plane[2],minimum=length('MinClearanceBuilder'),
                effect=length('EffectDistBuilder'),min_length=length('MinRampLengthBuilder'))


def corridor(setup):
    """Prove the XY tube through the opening for the supported U-shaped floor pass.

    For each tool-tip point intersecting the original stock, x >= x0 uses
    the union of the two parallel eroded capsules. The remaining end cap
    must be covered by the transverse cut. Never bridge an unswept strip.
    """
    q = setup
    proof,src = q.proof,q.floor_cut
    slot = proof.slot
    need(math.dist(slot.u,(1.,0.)) <= EPS and abs(slot.origin[0]+slot.end-q.mouth) <= EPS
         and slot.floor < slot.top <= q.box[5] and q.mouth <= q.box[3]
         and q.clearance > q.box[5]+proof.axial
         and q.outer_x-proof.outer > q.box[3]+q.minimum+EPS,
         '仅支持沿正 X 贯通外缘的单开口，外侧空间或净空不足')
    need(len(src.cuts) == 3 and not src.compensated and src.rejected == 0
         and abs(src.minimum-slot.floor) < EPS and q.lead > proof.outer-proof.r
         and 0 < q.rise < q.clearance-slot.top and q.minimum > 0 and q.min_length > 0
         and 0 < proof.r < slot.radius < src.radius < slot.half,
         '前刀必须具有完整无补偿的底侧三段扫掠')
    a,c,d = src.cuts
    need(all(not leg.arc and abs(leg.p[2]-slot.floor) < EPS and leg.p[2] == leg.q[2]
             for leg in (a,c,d)) and a.q == c.p and c.q == d.p
         and a.line < c.line < d.line, '前刀扫掠断开、变深或错序')
    x0,y = c.p[:2]
    mid = slot.origin[1]
    w = y-mid
    need(abs(w-slot.half+src.radius) <= EPS and abs(x0-slot.origin[0]+slot.radius-src.radius) <= EPS
         and abs(c.q[0]-x0) <= EPS and abs(c.q[1]-mid+w) <= EPS
         and a.p[1] == y and d.q[1] == c.q[1]
         and min(a.p[0],d.q[0]) > q.box[3]+src.tolerance+b.CL_ERROR
         and x0 < q.mouth < q.outer_x, '前刀未沿槽底延伸至初始块外或横切不符')
    inner = src.radius-b.EDGE-src.tolerance-b.CL_ERROR
    need(inner > w+EPS, '两条前道扫掠之间存在未证狭带')
    need([l.line for l in src.cuts] == [v.line for v in proof.supports]
         and all(abs(v.radius-inner) < EPS and abs(v.level-slot.floor-src.tolerance-b.CL_ERROR) < EPS
                 and v.distance(*l.p[:2]) < EPS and v.distance(*l.q[:2]) < EPS
                 for v,l in zip(proof.supports,src.cuts)), '前序扫掠与 R9 证据不符')
    return x0,w,inner


def tube(setup, strip, points):
    """Check a continuous axis-aligned line / quarter arc via its exact rectangle."""
    x0,w,inner = strip
    proof = setup.proof
    x = min(p[0] for p in points)
    y = max(abs(p[1]-proof.slot.origin[1]) for p in points)
    reach = y+proof.outer
    need(max(w,reach-w) < inner-EPS and
         math.hypot(max(0.,x0-x+proof.outer),max(0.,reach-w)) < inner-EPS,
         '刀尖圆盘超出已证前道投影')
    need(proof.slot.wall((x,proof.slot.origin[1]+y)) > proof.outer+EPS,
         '刀尖到圆角或侧壁正余量不足')


def anchor(docs, blocks, sources, event, box, origin, clearance):
    """A real preceding D4 floor-operation approach outside the blank."""
    st = docs['stages']
    candidates = []
    for step in st['csv_frame']['steps']:
        if step['feature'] != event['feature'] or step['geom_tags'] != event['face_tags']:
            continue
        i = st['operations'].index(step['name'])
        src = sources[i]
        if src.compensated or not src.cuts or src.radius != sources[-1].radius:
            continue
        if not any(abs(l.q[2]-sources[-1].minimum) <= EPS for l in src.cuts):
            continue
        row = docs['parameters']['operations'][i]
        moves,_ = b.trace._trace(blocks[src.name],row['record'],b.trace._rates(row),
                                 b.trace.History(box,origin),row['ncm']['fields'])
        first = moves[0]
        x = first.end[0]+origin[0]
        if (first.kind == '轴向' and first.direction == '降'
                and abs(first.start[2]+origin[2]-clearance) < EPS
                and x-src.radius-src.tolerance-b.CL_ERROR > box[3]+b.EDGE):
            candidates.append((x,src.number,first.line))
    need(len(candidates) == 1,'缺唯一的前序外侧入口基准')
    return candidates[0]


@dataclass(frozen=True)
class Piece:
    start: tuple
    end: tuple
    center: tuple = ()
    turn: int = 0   # +1 CCW, -1 CW, always a quarter turn

    def tangent(self, at_end):
        x,y = self.end if at_end else self.start
        if self.turn:
            dx,dy = self.turn*(self.center[1]-y),self.turn*(x-self.center[0])
        else:
            dx,dy = self.end[0]-self.start[0],self.end[1]-self.start[1]
        d = math.hypot(dx,dy)
        need(d > EPS,'零长度切向')
        return dx/d,dy/d

    @property
    def run(self):
        return math.dist(self.start,self.center)*math.pi/2 if self.turn else math.dist(self.start,self.end)


@dataclass(frozen=True)
class Route:
    group: int
    line: int
    incoming: bool
    pieces: tuple
    points: tuple
    planar: float
    slope: float
    hold_xy: float
    hold_z: float
    hold: float
    contact: tuple


def quarter(piece,r):
    # Enforce exact axis-aligned quadrants. Their full swept rectangle is
    # defined by the two endpoints, including each extremum along X and Y.
    need(piece.turn in (-1,1) and len(piece.center) == 2, '缺弧心或弧向')
    cx,cy = piece.center
    dx,dy = piece.start[0]-cx,piece.start[1]-cy
    need(min(abs(dx),abs(dy)) < EPS and abs(math.hypot(dx,dy)-r) < EPS
         and math.dist(piece.end,(cx-piece.turn*dy,cy+piece.turn*dx)) < EPS,
         '要求轴对齐、等半径、保留转向的四分之一弧')


def shape(q, arc, cut, incoming):
    """Construct from the C31 junction outward, reversing for the actual entry."""
    need(arc.arc and abs(arc.arc[4]-math.pi/2) < EPS and abs(arc.arc[2]-q.lead) < EPS
         and cut.p[2] == cut.q[2] == arc.p[2] == arc.q[2] and not cut.arc,
         '原进退弧或切削线与 NCM 不符')
    start,end = (arc.q,arc.p) if incoming else (arc.p,arc.q)
    need(start == (cut.p if incoming else cut.q),'引退与切削段断开')
    lead = Piece(start[:2],end[:2],arc.arc[:2],-1 if incoming else 1)
    quarter(lead,q.lead)
    tail = Piece(cut.q[:2],cut.p[:2]) if incoming else Piece(cut.p[:2],cut.q[:2])
    need(math.dist(lead.tangent(False),tail.tangent(True)) < EPS,'原进退弧不切向')
    # For this slot, increasing X and decreasing absolute Y cannot reduce
    # wall distance. Use the enclosing rectangle, not a few samples.
    slot = q.proof.slot
    x = min(lead.start[0],lead.end[0])
    y = max(abs(p[1]-slot.origin[1]) for p in (lead.start,lead.end))
    need(slot.wall((x,slot.origin[1]+y)) >= q.proof.r-EPS
         and abs(slot.wall(start)-q.proof.r) < EPS, '原弧非目标壁名义相切或已越界')
    parts = [lead]
    dx,dy = lead.tangent(True)
    if abs(dx) < EPS and abs(abs(dy)-1.) < EPS:
        # The original tangent faces across the slot. One more reverse
        # quadrant turns toward the mouth, without an XY cusp.
        x,y = lead.end
        center = (x+q.lead,y)
        bend = Piece(lead.end,(x+q.lead,y+dy*q.lead),center,-1 if dy > 0 else 1)
        quarter(bend,q.lead)
        parts.append(bend)
    start_line = parts[-1].end
    need(q.outer_x-start_line[0] > q.min_length, '外侧直线长度不足')
    parts.append(Piece(start_line,(q.outer_x,start_line[1])))
    for a,c in zip(parts,parts[1:]):
        need(a.end == c.start and math.dist(a.tangent(True),c.tangent(False)) < EPS,'非切向折返')
    return tuple(parts)


def propose(q, strip, group, incoming):
    row, arc, cut = (group[1],group[2],group[3]) if incoming else (group[7],group[6],group[5])
    p,top = (row.leg.q,row.leg.p) if incoming else (row.leg.p,row.leg.q)
    need(abs(top[2]-p[2]-q.rise) < EPS and
         (arc.leg.p if incoming else arc.leg.q) == p and top[2] < q.clearance
         and q.proof.slot.floor-EPS <= p[2] < q.proof.slot.top,'高度、层位或相邻关系变化')
    parts = shape(q,arc.leg,cut.leg,incoming)
    for seg in parts[1:]:
        tube(q,strip,(seg.start,seg.end))
    run = sum(s.run for s in parts)
    slope = math.degrees(math.atan2(q.rise,run))
    need(0 < slope < 90,'候选退化为直降或零坡度')
    # Work in projected arclength. dz/ds is shared across all pieces,
    # preserving the 3D tangent at the internal joins, but not at C31.
    joint = [(*parts[0].start,p[2])]
    s = 0.
    for seg in parts:
        s += seg.run
        joint.append((*seg.end,p[2]+q.rise*s/run))
    # Project the original lead into a plane strictly inside the prior
    # depth band. This isolates the XY proof. Charge depth separately and
    # intersect the two proven intervals, never add their lengths.
    threshold = max(q.floor_cut.minimum+q.floor_cut.tolerance+b.CL_ERROR,
                    q.proof.slot.floor)+q.proof.axial
    level = threshold+EPS
    need(level < q.proof.top and top[2] > level,'缺前序轴向空间')
    leg = arc.leg
    flat = b.Leg(leg.line,(*leg.p[:2],level),(*leg.q[:2],level),leg.arc)
    radial = q.proof.check(flat,reverse=not incoming)
    need(radial.kind in (b.RISK,b.SWEPT),'进退弧连续投影证据不足')
    depth = run*max(0.,level-p[2])/q.rise
    hold = math.ceil(max(depth,radial.remaining)*10000.)/10000.
    need(hold < run,'无可核对的先行区间')
    if incoming:
        parts = tuple(Piece(seg.end,seg.start,seg.center,-seg.turn) for seg in reversed(parts))
        joint.reverse()
    return Route(row.group,row.leg.line,incoming,parts,tuple(joint),run,slope,
                 radial.remaining,depth,hold,(*flat.p[:2],p[2]) if not incoming else (*flat.q[:2],p[2]))


def routes(q, reports):
    history.ordered(reports)
    strip = corridor(q)
    groups = [reports[i:i+len(b.ROLES)] for i in range(0,len(reports),len(b.ROLES)+1)]
    need(len(groups) >= 2 and len(groups)%2 == 0,'需要成对清角的开槽')
    result = []
    for i,g in enumerate(groups):
        c = g[4].leg
        need(abs(c.arc[2]+q.proof.r-q.proof.slot.radius) < EPS
             and abs(g[0].leg.p[2]-q.clearance) < EPS and abs(g[-1].leg.q[2]-q.clearance) < EPS
             and g[1].leg.q[2] == c.p[2] == g[7].leg.p[2], '清角弧、层深或转移面变化')
        if i%2:
            last = groups[i-1][4].leg
            need(c.p[2] == last.p[2] and (c.arc[1]-q.proof.slot.origin[1])*
                 (last.arc[1]-q.proof.slot.origin[1]) < 0, '同层不是两侧不同内角')
        elif i:
            need(c.p[2] < groups[i-1][4].leg.p[2], '层位逆序或重复')
        for incoming in (True,False):
            result.append(propose(q,strip,g,incoming))
    need(abs(result[-1].contact[2]-q.proof.slot.floor) < EPS,'末层未绑定槽底')
    return result


def compensation(row, block):
    f, = (v for v in row['native'] if v['id'] == 230)
    need(type(f['value']) is int and f['value'] == 0 and f['inherited'] is False
         and 'CUTCOM/' not in block, 'UF230 刀补状态或导出刀位不符')


def feature(item, ev):
    need(item['kind'] == 'open_pocket' and item['feature_id'] == ev['feature']
         and item['dimensions']['seed_face_tags'] == ev['face_tags']
         and len(set(item['dimensions']['side_face_tags'])) == 6
         and set(ev['corner_tags']) <= set(item['dimensions']['side_face_tags']),
         '不支持封闭槽、异形开口或分区底面')


def compare_length(q, reports, leads):
    """Lengths bounded by first and last clearance points. No time estimate."""
    def modified(paths):
        total = sum(math.hypot(v.planar,q.rise)+q.clearance-v.contact[2]-q.rise for v in paths)
        return total+sum(math.dist(end.points[-1][:2],start.points[0][:2])
                         for end,start in zip(paths[1::2],paths[2::2]))
    original = sum(r.leg.length for r in reports if r.finding.kind != b.CUT)
    group = leads[-4].group
    if group == 1:
        return original,modified(leads),modified(leads)
    transfer, = (row for row in reports if row.group == group-1 and row.role == '横移')
    need(abs(transfer.leg.p[2]-q.clearance) < EPS,'末层前转移不在净空面')
    earlier = sum(r.leg.length for r in reports if r.finding.kind != b.CUT
                  and r.leg.line < transfer.leg.line)
    connect = math.dist(transfer.leg.p[:2],leads[-4].points[0][:2])
    return original,modified(leads),earlier+connect+modified(leads[-4:])


def findings(q,rec,paths):
    """No input accepts unbound cutter limits or upgrades a review to execution."""
    need(paths and all(0 < p.slope < 90 and 0 < p.hold < p.planar for p in paths),
         '候选缺少有效的坡度或接触区间')
    bend = sum(len(p.pieces) == 3 for p in paths)
    required = max(p.slope for p in paths)
    return (
        ('角度','待核','最高要求 %.5f°。来自高度与平面弧长，未绑定该型号厂商允许角。' % required),
        ('半径','名义几何','引退 R%.4f，清角刀心 R%.4f，新增反向弧 %d 处。' %
         (q.lead,q.proof.slot.radius-q.proof.r,bend)),
        ('刀补','原回读','原 UF230=0 且无 CUTCOM。新路径仍须单独回读。'),
        ('刀具能力','待核','缺对应材料的底刃、斜切、曲线进给能力及实际装夹净空证据。'),
        ('原生实现','待核','开区扩展不证明能生成组合变高弧或逐层选择。禁止回退直插或漏组。'),
        ('材料接触','待核','邻切削端触及名义壁，末层同时到槽底。未取得逐段材料。'),
        ('进给','待核','原进/切/退 %g/%g/%g mm/min 不能授权新接触段，等高段交界处有坡度变化。'
         % (rec['engage_feed'],rec['feed'],rec['retract_feed'])),
    )


def inspect(folder, summary):
    sdk()
    chrono = history.inspect(folder,summary)
    data = b.inspect(folder,summary,chrono['name'])
    root,docs = b._read(folder,summary)
    blocks,_ = b._clsf(root,docs)
    st,plan = docs['stages'],docs['plan']
    ev, = (s for s in st['auxiliary'] if s['name'] == data['name'])
    need(chrono['digest'] == data['digest'] == st['cleanup']['clsf_sha256']
         and ev['native_builder'] == 'CavityMillingBuilder' and ev['axis'] == [0.,0.,1.]
         and len(ev['corner_tags']) == 2 and len(ev['face_tags']) == 1, '工序来源或内角绑定变化')
    item, = (s for s in plan['process_lookup']['items'] if s['feature_id'] == ev['feature'])
    feature(item,ev)
    rows = docs['parameters']['operations']
    for row in rows[-2:]:
        compensation(row,blocks[row['id']])
    row = rows[-1]
    rec = row['record']
    tool, = (v for v in st['tools'] if v['source_id'] == rec['tool_id'])
    fields = row['ncm']['fields']
    config = native(rec,fields,tool,plan)
    bounds = plan['analysis']['bounds']
    box,origin = b.entry._blank(plan,bounds)
    x,number,line = anchor(docs,blocks,chrono['sources'],ev,box,origin,config['clearance'])
    q = Setup(proof=data['proof'],box=tuple(box),mouth=bounds[3],outer_x=x,
              tolerance=max(rec[k] for k in ('in_tolerance','out_tolerance','tolerance')),
              floor_cut=chrono['sources'][-1],**config)
    need(q.floor_cut.name == data['parent'] and rec['fl'] > box[5]-q.proof.slot.floor+q.proof.axial
         and abs(q.proof.outer-q.proof.r-b.EDGE-q.tolerance-b.CL_ERROR) < EPS, '前刀、刃长或公差变化')
    leads = routes(q,data['reports'])
    held = {v['line'] for v in chrono['results']}
    focus = [v for v in leads if v.line in held]
    need(len(focus) == len(held) == 4 and focus == leads[-4:], '未证段不止最后两组或分布变化')
    # Account for all 52 replacements and 25 transfers, keeping the same
    # first and last clearance heights. Connections to other operations are unknown.
    before,proposed,last = compare_length(q,data['reports'],leads)
    return dict(name=data['name'],digest=chrono['digest'],setup=q,anchor=(number,line),
                options=leads,focus=focus,original=before,proposed=proposed,record=rec,
                tool=tool,checks=findings(q,rec,leads),last_only=last,
                enabled=False,production_release=False,material_verified=False,
                candidate_native_verified=False)


def display(d, detail=False):
    q,r = d['setup'],d['record']
    leads = d['options']
    print('离线几何候选',d['name'],'源刀位',d['digest'],'未生成、禁止启用。绝对坐标 mm。')
    print('刀具 %s %s D%g 刃长%g 总长%g 刃数%d。UF230=0 且无 CUTCOM，保留名义刀心。' %
          (r['tool'],r['source_name'],r['d'],r['fl'],r['length'],r['flutes']))
    print('原生回读 开区 Arc R%g 90° 高%g 开区坡角%g° 退刀 SameAsEngage。封闭区螺旋%g°不作刀具限值。' %
          (q.lead,q.rise,r['open_ramp_setting'],r['closed_helix_setting']))
    print('外部起降 X%.4f 来自 #%d L%d，平面 Z%.4f。初块外刀缘扣界余量 %.5f。' %
          (q.outer_x,*d['anchor'],q.clearance,q.outer_x-q.box[3]-q.proof.outer))
    print('共%d组。直线加定坡度圆弧，刀心所需角 %.5f° 至 %.5f°，附加反向四分之一弧%d处。' %
          (len(leads)//2,min(v.slope for v in leads),max(v.slope for v in leads),
           sum(len(v.pieces)==3 for v in leads)))
    print('工序内非 C31 路径长 原 %.3f 整道候选 %.3f 仅末层假设 %.3f。未计相邻工序连接和机床时间。'
          % (d['original'],d['proposed'],d['last_only']))
    print('清角刀心半径%.4f。原最小净空%g，最小斜坡长度%g，有效距离设置%g。组合轨迹能力待核。'
          % (q.proof.slot.radius-q.proof.r,q.minimum,q.min_length,q.effect))
    for v in leads if detail else d['focus']:
        print('组%d 原L%d %s 角%.5f°  平面长%.5f  邻切削端未证投影≤%.4f（XY %.4f，Z %.5f）' %
              (v.group,v.line,'引入' if v.incoming else '退出',v.slope,v.planar,v.hold,v.hold_xy,v.hold_z))
        for i,p in enumerate(v.points):
            if i == 0:
                label = '开始'
            else:
                step = v.pieces[i-1]
                label = '直线' if not step.turn else ('逆时针' if step.turn > 0 else '顺时针') + (
                    ' R%.4f 圆心(%.4f,%.4f)' % (q.lead,*step.center))
            print('  %s (%.4f,%.4f,%.5f)' % (label,*p))
    for key,state,why in d['checks']:
        print(key+state+'。'+why)
    print('仅作反例与几何比较，原有待核不变。')


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读清角外侧引入方案。1 候选仍待核，2 拒绝或缺证。')
    parser.add_argument('folder',type=Path)
    parser.add_argument('summary',type=Path)
    parser.add_argument('--detail',action='store_true')
    args = parser.parse_args(argv)
    try:
        display(inspect(args.folder,args.summary),args.detail)
        return 1
    except (ValueError,OSError,TypeError,KeyError,IndexError,StopIteration,ArithmeticError,AttributeError) as exc:
        print('拒绝候选',str(exc),file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
