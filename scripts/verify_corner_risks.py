"""Read-only risk ledger for the B08 +Z corner path, without NX or IPW files.

A stock plane, a nominal swept tip, a virtual backing plate and an observed
operation-wide holder check answer four separate questions. No motion, clock,
feed ownership or physical clearance is inferred from a zero violation count.
"""
import argparse
from collections import Counter, defaultdict
import math
from pathlib import Path
import re
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    home = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(home/'src'), str(home/'runtime/xc')]

import verify_corner_ncm as ncm
import verify_corner_tools as tools

v, scope = ncm.v, ncm.scope
b, need = v.b, v.need
COMMON = ('未绑定逐段原生事件与参数所有者', '无独立改动前后全路径对照',
          '无实夹具与机床验证', '无重开装配和实刀能力证明', '无逐段实测时钟')
CLEAR, PRIOR, HOLD, DESIGN, TRAVERSE = ('完整盒外对照', '仅复放名义扫掠', '接触范围待核',
                                        '保留设计切削', '仅复放标称横移')


def _tag(x):
    return type(x) is int and x > 0


def _observed(g, name, uid):
    """Operation-wide call only. Neither timing text nor status codes identify a segment."""
    diag, request, policy = g['diagnostics'], g['check_scope'], g['stock_policy']
    need(g['name'] == name and _tag(g['tag']) and g['completed'] is True and g['status'] == 'OBSERVED'
         and g['native_status'] == '1' and request['holder_requested'] is request['parametric_tool'] is True
         and request['user_stock'] is False and v.finite(request['stock_mm']) and request['stock_mm'] == 0
         and policy['source_id'] == uid and policy['mode'] == 'operation_stock'
         and policy['native_type'] == 'CavityMilling' and policy['nonuniform_allowances_verified'] is False
         and all(v.finite(policy[k]) and policy[k] == 0 for k in ('uf_stock_floor_mm','uf_stock_part_mm'))
         and all(type(g[k]) is int and g[k] == 0 for k in ('holder_collisions','gouges'))
         and g['points'] == g['holder_points'] == [], name+' 原生检查范围或计数变化')
    start = re.fullmatch(r'XCWB_GOUGE_BEGIN ([0-9a-f]{32})',diag['begin_marker'])
    need(start and diag['end_marker'] == 'XCWB_GOUGE_END '+start[1]
         and diag['status'] == 'OBSERVED_NO_DIAGNOSTIC' and diag['execution_observed'] is True
         and diag['messages'] == diag['codes'] == [] and diag['start_offset'] < diag['end_offset']
         and 'Operation '+name+' gouge check timings ' in diag['raw_text']
         and re.fullmatch('[0-9a-f]{64}',diag['log_sha256']), name+' 缺执行记录或标记')
    return dict(name=name, tag=g['tag'], marker=start[1], log=diag['log_sha256'],
                holder_requested=True, per_segment=False)


def _station(docs, checks, name):
    info, st, plan = (docs[k] for k in ('current','stages','plan'))
    setup, geom = plan['config']['setup_binding'], plan['analysis']
    station, = info['stations']
    names, items = st['operations'], checks['checks']
    part, guard = setup['body']['tag'], items[name]['guard_tags']
    need(checks['scope'] == 'current_session_3d_replay' and checks['reopened'] is False
         and 'fixture_replay' not in checks and checks['production_release'] is False
         and info['replay'] == docs['run']['replay'] and info['replay']['pending'] == []
         and names == checks['expected'] == info['replay']['passed'] == station['operations']
         and len(names) == len(items) and set(items) == set(names) and station['support'] == [0.,0.,1.]
         and info['fixed_axis']['setups'] == ['+Z'], '非同一正面装夹或回放范围变更')
    need(geom['units'] == 'mm' and setup['part_tag'] == geom['part_tag'] == info['part_tag']
         and _tag(part) and part == geom['body_tag'] and len(guard) == 1 and _tag(guard[0])
         and guard != [part] and setup['mcs_origin'] == docs['run']['origin']
         and st['fixture'] == info['fixture'] == dict(model='virtual_test_plate',gap_mm=6.),
         '检查体与零件、坐标系或虚拟底板不符')
    parents = items[name]['parent_readback']
    for op, q in items.items():
        need(q['source'] == op and q['verified'] is q['matched'] is q['path_unchanged'] is q['passed'] is True
             and q['production_release'] is False and q['part_tags'] == [part] and q['guard_tags'] == guard
             and q['parents'][0] == q['parent_readback'][0][0] == station['id']
             and q['parent_readback'][0][:2] == parents[0][:2], op+' 回放检查体或装夹串组')
    for step in st['csv_frame']['steps']:
        need(step['full']['guard_tags'] == guard and step['full']['part_tags'] == [part],
             step['name']+' 源检查体变化')
    box, stock = setup['body']['bounds'], setup['blank']['bounds']
    need(box == geom['bounds'] and setup['blank'] == docs['run']['blank']
         and len(box) == len(stock) == 6 and all(v.finite(x) for x in box+stock)
         and all(stock[k] <= box[k] < box[k+3] <= stock[k+3] for k in range(3)),
         '毛坯或部件范围不符')
    # Frozen WorkbenchP4.virtual_base, model coordinates, never a live guard readback.
    return dict(id=station['id'], tag=parents[0][1], body=part, guard=guard[0],
                plate_z=(box[2]-16.,box[2]-st['fixture']['gap_mm']), part_top=box[5],
                blank_top=stock[5], clearance=setup['clearance'], members=tuple(names),
                live_guard_bounds=None, physical_fixture=False, reopened=False)


def _native(row):
    native = {x['id']:x for x in row['native']}
    need(len(native) == len(row['native']) and all(type(i) is int for i in native), 'UF 键无效')
    result = {}
    for kind, keys in ((0,(375,5550)),(3,(351,377,5763,5764,5765)),(9,(3000,3002,3008,7430)),
                       (15,(1062,16010)),(16,(330,1000,1001,1002,1049,7425,7426))):
        for i in keys:
            field = native[i]
            x = field['value']
            need(field['type'] == kind and type(field['inherited']) is bool and
                 (type(x) is bool if kind == 0 else type(x) is int if kind in (3,9) else
                  v.finite(x) if kind == 16 else type(x) is list and len(x) == 2 and _tag(x[0])
                  and type(x[1]) is list and all(_tag(z) for z in x[1])
                  and x[0] == len(x[1]) == len(set(x[1]))), 'UF%d 类型或来源缺失' % i)
            result[i] = x
    need(result[375] and result[5550] and result[330] == 0 and result[351] == 1
         and all(result[k] == 0 for k in (5764,5765)) and all(_tag(result[k]) for k in (3000,3002,3008))
         and set(result[1062][1]).isdisjoint(result[16010][1]), '原生检查配置或对象变化')
    # Preserve UF tag-valued fields verbatim. Never substitute them for _tags(CheckGeometry).
    return result


def _model(d, docs, checks, kit, record):
    name = d['name']
    st, station = docs['stages'], _station(docs, checks, name)
    row, = (x for x in docs['parameters']['operations'] if x['id'] == name)
    ev, = (x for x in st['auxiliary'] if x['name'] == name)
    prev, = (x for x in st['auxiliary'] if x['name'] == ev['after_finish'])
    index = st['operations'].index(name)
    rec, q = row['record'], checks['checks'][name]
    tool, = (x for x in st['tools'] if x['name'] == rec['tool'])
    asm, meta = tool['assembly'], tool['source_metadata']
    parents = q['parent_readback']
    need(index and ev['after_finish'] == st['operations'][index-1]
         and prev['actual']['part'] == q['part_tags'] and ev['face_tags'] == prev['actual']['area']
         and all(x['axis'] == [0.,0.,1.] for x in (ev,prev)) and len(parents) == 4
         and [a[0] for a in parents] == q['parents']
         and all(len(x) == 4 and x[:2] == x[2:] and _tag(x[1]) for x in parents[2:])
         and parents[2][:2] == [tool['name'],tool['tag']] and q['import_code'] == 0
         and q['allowances'] == dict(PartStock=0.,FloorStock=0.,WallStock=0.,CheckStock=0.)
         and all(v.finite(x) for x in q['allowances'].values()), '前道、源与临时回放的父组或余量有误')
    need(tool['source_id'] == meta['source_id'] == rec['tool_id'] == ev['tool']
         and tool['holder_verified'] is meta['holder_verified'] is asm['persistence_verified'] is False
         and meta['shank_policy'] == 'source_zero_unspecified_straight_shank_equal_cutter'
         and meta['shank_diameter_mm'] == asm['straight_shank_diameter_mm'] == rec['d'],
         '源柄径、装配或持久化口径变化')
    original, replay = (_observed(g,op,rec['tool_id']) for g,op in
                        ((ev['gouge'],name),(q['gouge'],'QC_'+name)))
    need(all(original[k] != replay[k] for k in ('tag','marker','log')), '原生与临时回放检查串用')
    uf, model = _native(row), tools._assembly(tool,rec,kit)
    height, fl = rec['length'], rec['fl']
    need(uf[1000] == rec['d'] and uf[1001] == height and uf[1002] == fl
         and uf[1062][0] == model['sections'] and 0 <= uf[1049] == model['holder_offset'] <= height-fl
         and fl <= model['stickout'] <= height, '刀柄截面、长度或偏置参考不符')
    plane = station['clearance']
    fields = row['ncm']['fields']
    need(plane['normal'] == [0.,0.,1.] and plane['origin'][2] == d['settings']['clearance']
         and fields['ClearanceBuilder.PlaneXform'] == plane['origin']+plane['normal']
         and fields['Root.CollisionCheck'] is True and fields['RetractAreaBuilder.EngRetType'] == 2
         and record['decoded']['EngageOpenAreaBuilder.EngRetType'] == 'Arc'
         and station['blank_top'] == d['top'] and d['digest'] == st['cleanup']['clsf_sha256']
         and d['origin'] == docs['run']['origin'], '净空平面、引退弧或坐标变化')
    motion = st['cleanup']['motion']
    m = motion['operations'][name]
    low = min(min(s.leg.p[2],s.leg.q[2]) for s in d['segments'])
    plate = station['plate_z'][1]
    # Same fixed-axis, non-tilted case as B08 WorkbenchP4Motion. Compare
    # before rounding. These are projections, never distances to actual jaws.
    need(motion['scope'] == 'Virtual backing plane per fixed axis, stock AABB, between operations disconnected. No machine model.'
         and motion['unresolved'] == [] and m['refixture'] is False and m['clear'] is True
         and m['axis'] == ev['axis'] and q['motions'] == m['points'] == 1+len(d['segments'])
         and all(v.finite(m[k]) and abs(m[k]-x) < 1.e-9 for k,x in (
             ('clsf_tip_min_mm',low),('support_projection_mm',plate),('plate_clearance_mm',low-plate),
             ('holder_clearance_lower_bound_mm',low-plate+fl))), '刀尖、刃长与底板投影口径不符')
    return dict(operation=name, ordinal=index+1, parent=prev['name'], station=station, uf=uf,
                uid=rec['tool_id'], tool=tool['name'], tool_tag=tool['tag'], face=ev['face_tags'],
                source=original, replay=replay, motion=m, model=model, flute=fl, mount=height-uf[1049],
                request=model['stickout'], guard=station['guard'], guard_z=plate,
                target=station['part_top'], stock=station['blank_top'], verified_material=False,
                shank_verification='UNCONFIRMED_SHANK_SOURCE', physical_holder=False)


def projections(leg, refs, limit):
    """For a +Z line or horizontal arc the lowest tip Z is attained at an endpoint."""
    p, q = leg.p[2], leg.q[2]
    need(v.finite(p) and v.finite(q) and (not leg.arc or p == q), '不外推非等高弧')
    z = min(p,q)
    # Three distinct origins. Never transfer the stickout request into the mount.
    return dict(start=p, end=q, tip_to_protection=z-limit, tip_to_stock=z-refs['stock'],
                tip_to_part_box=z-refs['target'], tip_to_plate=z-refs['guard_z'],
                holder_plate_bound=z-refs['guard_z']+refs['flute'],
                model_mount_to_stock=z+refs['mount']-refs['stock'],
                shank_to_stock=z+refs['flute']-refs['stock'])


def _drivers(d, record):
    """Keep literal command extent separate from potential Builder/configuration fan-out."""
    scope._segment_check(d)
    need(d['name'] == record['name'] and not d['conflicts']
         and all(record['raw'][k] == 0 for k in (4006,4016,7200,19800))
         and all(record['rates'][k] == d['settings']['rates'][k]
                 and record['inherited'][k] is d['settings']['inherited'][k]
                 for k in record['keys']), '原始刀位或参数回读冲突')
    windows, by_key = defaultdict(list), defaultdict(list)
    lookup = {}
    for s in d['segments']:
        line = s.leg.line
        need(s.event is None and s.slots == v._slots(s.feed,d['settings']['rates'])
             and s.slots, '基线混入外部标记或槽位缺失 L%d' % line)
        windows[s.source].append(line)
        keys = tuple(sorted({record['keys'][k] for k in s.slots if k in record['keys']}))
        need(bool(keys) == bool(s.feed), '进给配置或快移边界不明 L%d' % line)
        lookup[line] = keys
        for key in keys:
            by_key[key].append(line)
    # Frozen WorkbenchSlotCorner.parameters uses min(input approach, local cut/2).
    # Record the presently binding terms. This is not an instruction to edit either.
    cap = record['rates'][17]/2
    need(record['rates'][13] == min(record['approach'],cap), '局部接近来源变化')
    cut_lines = set(by_key['cut_feed'])
    if cap <= record['approach']:
        cut_lines.update(by_key['approach_feed'])
    domains = {k:tuple(lines) for k,lines in by_key.items()}
    return dict(commands={k:tuple(ls) for k,ls in windows.items()}, keys=lookup, local=domains,
                cut_input=tuple(sorted(cut_lines)), approach_cap=cap, approach_input=record['approach'],
                inherited=tuple(k for k,x in d['settings']['inherited'].items() if x),
                distances=record['distances'], actual_owner=None)


def exposure(s, limit):
    zone = scope.classify(s,limit)
    f = s.report.finding
    need((f.kind == b.OUT) == s.guarded.whole and (s.role in v.CUT) == (f.kind == b.CUT)
         and (bool(f.sources) == (f.kind == b.SWEPT)), '扫掠归属与保护分类矛盾')
    if s.role == v.LINK:
        need(s.feed is None and zone == scope.OUTSIDE, '横移越过保护面或混入进给')
        return zone, TRAVERSE, ('快移无实际速度与机床插补轨迹',)
    if f.kind == b.OUT:
        return zone, CLEAR, ()
    reasons = ['需逐时刻输入材料与整刀包络']
    if zone == scope.CROSS:
        reasons.append('整段穿越或触及保护面')
    if f.kind == b.CUT:
        return zone, DESIGN, (*reasons,'设计切削不可当空程')
    if f.kind == b.SWEPT:
        return zone, PRIOR, (*reasons,'仅前道名义扫掠')
    need(f.kind in (b.RISK,b.MISSING) and f.reason, '无可核实的接触范围')
    return zone, HOLD, (*reasons,f.reason)


def _fit(matches, role):
    values = {role in m['roles'] for m in matches}
    return next(iter(values)) if len(values) == 1 else None


def rows(d, refs, drivers, anchor):
    changes = {line:(target,old,new) for line,target,_,old,new in d['qc_changes']}
    last, limit = anchor, d['top']+d['axial']
    rapid = (anchor-1,anchor)
    for s in d['segments']:
        f, line, group = s.report.finding, s.leg.line, s.report.group
        zone, comparison, gaps = exposure(s,limit)
        # R17 treats RAPID as a unit barrier. An explicit number afterwards
        # identifies a command but is not a fresh MMPM declaration.
        if s.feed is None:
            rapid = (s.source,line)
        unit_line = s.unit_line if s.feed and s.unit_line > rapid[1] else None
        if s.feed and not unit_line:
            gaps += ('快移后未重发单位，时长仅按回读槽单位估算',)
        cmd = drivers['commands'][s.source]
        keys = drivers['keys'][line]
        if len(cmd)>1:
            gaps += ('同一刀位指令覆盖多段',)
        if len(s.slots)>1:
            gaps += ('同值槽位无法区分',)
        if any(k in drivers['inherited'] for k in s.slots):
            gaps += ('候选槽存在继承',)
        if any(len(drivers['local'][k])>1 for k in keys):
            gaps += ('同一配置可影响其他段',)
        if line in drivers['cut_input'] and 'approach_feed' in keys:
            gaps += ('局部接近受刀心切削进给限幅',)
        if s.role in (v.IN[-1],v.OUT[0]):
            gaps += ('开区引退弧设置关联',)
        matches = tuple(k for k,x in drivers['distances'].items() if v.finite(x)
                        and abs(x-s.leg.length) <= b.CL_ERROR and s.role in (v.IN[1],v.OUT[1]))
        if matches:
            gaps += ('同长安全距离未逐段归属',)
        if drivers['distances'][ncm.LEVEL] is None and s.role == v.LINK and not d['groups'][group]['same_level']:
            gaps += (ncm.NO_LINK,)
        imported = _fit(d['book']['imported'],s.role)
        if imported is None:
            gaps += ('临时导入切削长无法归属该段',)
        if d['book']['notes']:
            gaps += ('工序统计缺失或与刀位不一致',)
        if line in changes:
            gaps += ('临时回放颜色改变',)
        yield dict(operation=refs['operation'], ordinal=refs['ordinal'], group=group,
                   line=line, start_line=last, batch_line=line+d['shift'], role=s.role,
                   circle=line-1 if s.leg.arc else None, xyz=(s.leg.p,s.leg.q), length=s.leg.length,
                   guard_tag=refs['guard'], zone=zone, z=projections(s.leg,refs,limit),
                   above_mm=s.guarded.length, above_side=s.guarded.side, finding=f.kind,
                   prior=refs['parent'], support=f.sources, unproved_mm=f.remaining if comparison == HOLD else None,
                   unproved_side=('前缀' if s.role in v.OUT else '后缀') if comparison == HOLD else None,
                   recent_rapid=rapid, unit_line=unit_line, unit='MMPM' if unit_line else None,
                   feed=s.feed, source=s.source, fresh=s.fresh, covered=cmd, slots=s.slots, keys=keys,
                   distances=matches, qc_change=changes.get(line), source_fit=_fit(d['book']['source'],s.role),
                   qc_fit=imported, nominal_seconds=s.seconds, measured_seconds=None, assigned_residual=None,
                   offline=comparison, gaps=gaps+COMMON, independent_change=False, production_release=False)
        last = line


def admission(matrix, drivers):
    """Named comparison sets only. Neither comparison permits a feed change."""
    controls = {x['line'] for x in matrix if x['offline'] == CLEAR}
    commands = drivers['commands']
    complete = tuple(src for src,ls in commands.items() if ls and controls.issuperset(ls))
    isolated = tuple(src for src in complete if len(commands[src]) == 1)
    independent = tuple(key for key,ls in drivers['local'].items()
                        if len(ls) == 1 and ls[0] in controls)
    crossings = tuple(x['line'] for x in matrix if x['zone'] == scope.CROSS)
    return dict(geometry_controls=tuple(sorted(controls)), crossing_controls=crossings,
                outside_commands=complete, single_line_commands=isolated, one_line_config=independent,
                unknown_material=tuple(x['line'] for x in matrix if x['offline'] == HOLD),
                clock_unassigned=tuple(x['line'] for x in matrix), isolated_trial=False,
                missing=COMMON)


def inspect(folder, summary):
    folder = Path(folder).absolute()
    d = v.inspect(folder, summary)
    root, docs = b._read(folder,summary)
    blocks, checks = b._clsf(root,docs)
    mapping = ncm.frozen_sources(docs['input'])
    kit, files = tools._kit(folder,docs)
    # Read small source files as data only. The frozen kit is never on sys.path.
    for key in ('Original','Current','P4Recheck','P4Motion','Interference'):
        rel = Path('src')/('Workbench'+key+'.py')
        ncm._bytes(kit/'dist/v0523'/rel.name,files[rel])
    record = ncm.readback(docs,d['name'],ncm.sdk(),mapping)
    refs = _model(d,docs,checks,kit,record)
    drivers = _drivers(d,record)
    lines = blocks[d['name']].splitlines()
    anchor = next(i for i,t in enumerate(lines,1) if t.startswith('GOTO/'))
    need(anchor > 1 and lines[anchor-2] == 'RAPID' and anchor < d['segments'][0].leg.line,
         '工序首点不是独立快移锚点')
    matrix = tuple(rows(d,refs,drivers,anchor))
    need([anchor]+[r['line'] for r in matrix] == [i for i,t in enumerate(lines,1) if t.startswith('GOTO/')]
         and all(bool(r['circle']) == lines[r['line']-2].startswith('CIRCLE/') for r in matrix),
         '遗漏首点、圆弧或运动行')
    need(math.isclose(math.fsum(r['nominal_seconds'] for r in matrix if r['feed']),
                      d['book']['feed_seconds'],abs_tol=1.e-9), '名义时长不封闭')
    return dict(name=d['name'], digest=d['digest'], batch_shift=d['shift'], refs=refs, drivers=drivers,
                anchor=dict(line=anchor, source=anchor-1, previous=None, seconds=None),
                limit=d['top']+d['axial'], book=d['book'], rows=matrix, groups=len(d['groups']),
                admission=admission(matrix,drivers),
                missing_rapid=tuple(r['line'] for r in matrix if not r['feed']),
                missing_unit=tuple(r['line'] for r in matrix if r['feed'] and not r['unit']),
                material_stops=b._material_stops(root,docs['stages']), independent_change=False,
                edits=(), state='needs_review', production_release=False)


def _lines(values):
    return '/'.join(map(str,values)) or '无'


def display(report, group=None, line=None):
    selected = [r for r in report['rows'] if (group is None or group == r['group'])
                and (line is None or line == r['line'])]
    need(selected, '无此组或 GOTO 终点行，首点无上游段')
    refs, book, drivers = report['refs'], report['book'], report['drivers']
    st = refs['station']
    print('待核 #%d %s ← %s  %d组 %d段  L为工序内行，整批加%d' %
          (refs['ordinal'], report['name'], refs['parent'], report['groups'],len(report['rows']),
           report['batch_shift']), report['digest'])
    print('装夹 %s  工件%d  虚拟底板%d  原工序%d / 临时回放%d  两次工序级参数刀具检查' %
          (st['id'],st['body'],st['guard'],refs['source']['tag'],refs['replay']['tag']))
    print('绝对Z mm  净空%.4f  保护%.5f  毛坯%.4f  零件盒%.4f  虚拟板顶%.4f' %
          (st['clearance']['origin'][2],report['limit'],refs['stock'],refs['target'],refs['guard_z']))
    print('刀具%s/%d  夹头%s  下界用刃长%g  模型安装参考%g  请求伸出%g  实物待核' %
          (refs['tool'],refs['tool_tag'],refs['model']['holder'],refs['flute'],refs['mount'],refs['request']))
    print('材料回执止于',report['material_stops'],'  首点L%d无上游  未定时快移 L%s' %
          (report['anchor']['line'],_lines(report['missing_rapid'])))
    print('快移后未明示单位 %d 段，按相符 UF 进给单位做名义积分' % len(report['missing_unit']))
    print('时间 s  工序估计 %s  进给名义 %.6f  差 %s 未归属  机床分段实耗未测' %
          (v._sec(book['estimated']),book['feed_seconds'],v._sec(book['residual'])))
    for note in book['notes']:
        print('统计待核',note)
    audit = report['admission']
    print('完整盒外对照 L%s  全部覆盖行均为对照的进给指令 %s  单行配置 %s' %
          (_lines(audit['geometry_controls']),_lines(audit['outside_commands']),_lines(audit['one_line_config'])))
    print('局部可能涉及段数', {k:len(ls) for k,ls in drivers['local'].items()},
          '上游切削输入可能涉及',len(drivers['cut_input']),'段，未认定逐段驱动')
    print('仅离线基线',dict(Counter(r['offline'] for r in report['rows'])),
          ' 无单段变更准入。各行共缺', '、'.join(COMMON))
    for r in selected:
        z = r['z']
        command = ('F%g  名义%.6fs' % (r['feed'],r['nominal_seconds']) if r['feed']
                   else 'RAPID  时长未核')
        raw = ' CIRCLE L%d' % r['circle'] if r['circle'] else ''
        print('组%02d %s L%d→L%d%s  整批L%d  Z%.4f→%.4f  %s  %s' %
              (r['group'],r['role'],r['start_line'],r['line'],raw,r['batch_line'],z['start'],z['end'],
               r['zone'],r['offline']))
        print('  %s  指令L%d %s → L%s  同值UF%s  %s' %
              (command,r['source'],'显式' if r['fresh'] else '沿用',_lines(r['covered']),
               _lines(r['slots']),_lines(r['keys'])))
        print('  保护面以上 %s%.5fmm  距保护面%+.5f  毛坯%+.4f  零件盒%+.4f  底板%+.4f  刀柄对板下界%+.4f' %
              (r['above_side'],r['above_mm'],z['tip_to_protection'],z['tip_to_stock'],z['tip_to_part_box'],
               z['tip_to_plate'],z['holder_plate_bound']))
        if r['feed']:
            print('  单位', 'MMPM L%d' % r['unit_line'] if r['unit'] else '未重发',
                  '最近快移 L%d→L%d' % r['recent_rapid'])
        if r['distances']:
            print('  等长设置仅作对照',_lines(r['distances']))
        if r['support']:
            print('  名义支持 %s L%s' % (r['prior'],_lines(r['support'])))
        if r['unproved_mm'] is not None:
            print('  %s未证上界 %.4fmm' % (r['unproved_side'],r['unproved_mm']))
        if r['qc_change']:
            print('  临时回放 L%d 颜色 %d→%d' % r['qc_change'])
        print('  风险', '、'.join(r['gaps'][:-len(COMMON)]) or '另见共缺项')


def main(argv=None):
    parser = argparse.ArgumentParser(description='离线清角逐段风险清单，1 待核，2 输入缺证或冲突')
    parser.add_argument('folder', type=Path)
    parser.add_argument('summary', type=Path)
    select = parser.add_mutually_exclusive_group()
    select.add_argument('--group', type=int)
    select.add_argument('--line', type=int)
    args = parser.parse_args(argv)
    try:
        display(inspect(args.folder, args.summary), args.group, args.line)
        return 1
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, AttributeError,
            IndexError, StopIteration) as exc:
        print('缺证或不支持，拒绝变更  '+str(exc),file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
