"""Supplemental D12 original-CSV checks. Nominal NX centreline only.

Call alongside the two material probes. No inference about physical offset
registers, part tolerances, machine cycles, or release for machining.
"""
import hashlib
import json
import math
from pathlib import Path

import WorkbenchCsvBoreMill as bm
import WorkbenchP4Motion as motion
from WorkbenchCsvExterior import require
from WorkbenchCsvPilot import close, same


# CLS coordinates are written to four decimals. The allowance below is for
# comparing a rounded centre, radius and point, not an inspection tolerance.
_EPS = .00016


def _sweep(lines, center, radius, levels, rate, register=0, helix=None):
    """Prove a single continuous fed orbit on each requested level.

    In these NX files a -Z CIRCLE uses increasing XY polar angle. TIMES
    includes the final partial turn. Its sloped travel is never counted as
    coverage of the floor.
    """
    prev = arc = feed = None
    active = False
    reached = []
    turns = []
    last = None
    ramp = False
    x, y = center[:2]
    for line in lines:
        if line == 'RAPID':
            require(arc is None and not active, '刀补或圆弧内插出现快移')
            feed = None
        elif line.startswith('FEDRAT/'):
            fields = line[7:].split(',')
            require(len(fields) == 1 or fields[:-1] == ['MMPM'], '未核实的进给单位')
            feed = float(fields[-1])
            require(0 < feed < math.inf and arc is None, '进给数值或圆弧顺序不符')
        elif line.startswith('CUTCOM/'):
            require(register and arc is None and
                    line == ('CUTCOM/OFF' if active else 'CUTCOM/LEFT,%d,XYPLAN' % register),
                    '刀补开闭或寄存器不符')
            active = not active
        elif line.startswith('CIRCLE/'):
            require(prev is not None and arc is None and feed == rate, '圆弧缺少起点或切削进给')
            data, _, repeat = line[7:].partition(',TIMES,')
            arc = motion.numbers(data)
            require(arc[3:6] == [0., 0., -1.] and arc[6] > 0 and
                    math.dist(arc[:2], center[:2]) + arc[6] <= radius + _EPS,
                    '圆弧刀轴或径向包络不符')
        elif line.startswith('GOTO/'):
            point = motion.numbers(line[5:])
            require(len(point) == 3 or (len(point) == 6 and point[3:] == [0., 0., 1.]), '刀轴不符')
            pt = point[:3]
            require(math.dist(pt[:2], center[:2]) <= radius + _EPS, '刀位越出径向包络')
            if arc is not None:
                require(abs(pt[2]-arc[2]) < _EPS and
                        all(abs(math.dist(q[:2], arc[:2])-arc[6]) < _EPS for q in (prev, pt)),
                        '圆弧起止点不在指定圆上')
                wall = math.dist(arc[:2], center[:2]) < _EPS and abs(arc[6]-radius) < _EPS
                a, b = (math.atan2(q[1]-y, q[0]-x) for q in (prev, pt))
                sweep = (b-a) % math.tau
                if repeat:
                    require(helix and wall and not reached and not ramp and len(levels) == 1,
                            '螺旋下刀位置或次数不符')
                    start, pitch = helix
                    revs = (start-levels[0])/pitch
                    # Reject a shifted exit even when the integer TIMES matches.
                    error = math.remainder(sweep - revs*math.tau, math.tau)
                    require(abs(prev[2]-start) < _EPS and pt[2] == levels[0] and
                            int(repeat) == math.ceil(revs-1.e-7) and abs(error)*radius < _EPS,
                            '螺旋下刀起点、终点或实际螺距不符')
                    ramp = True
                else:
                    require(prev[2] == pt[2], '平面圆弧跨越切削层')
                    if wall:
                        require(active == bool(register) and .01 < sweep < math.pi,
                                '孔壁圆弧补偿或跨角不符')
                        if not reached or pt[2] != reached[-1]:
                            reached.append(pt[2])
                            turns.append(0.)
                        else:
                            require(prev == last, '同层轮廓不连续')
                        turns[-1] += sweep
                        last = pt
                arc = None
            prev = pt
    require(not active and arc is None and ramp == bool(helix) and reached == levels and
            reached and all(math.tau-1.e-10 <= t < math.tau+math.pi for t in turns),
            '未证明各指定层均有连续整周进给')


def _drill(ev, origin):
    """cycle_motion already re-parsed the single G81/G83 in motion.inspect."""
    a = ev['source']
    q = ev['actual']
    cycle = ev['full']['cycle']
    pilot = a['line'] == 509
    z = origin['center'][2]
    if pilot:
        seg = bm.pilot(origin, a)
        end = z - origin['depth'] + float(a['parameter_source']['floor_stock'])
        require(ev['segment'] == seg and q['cycle'] == 6 and q['depth_type'] == 0 and
                q['peck_mode'] == 1 and close(q['peck'], seg['peck_mm']) and
                close(cycle['peck_mm'], seg['peck_mm']), '预钻啄钻方式或步距不符')
    else:
        seg = dict(origin, depth=1.5, ptp='DRILLING')
        end = z - seg['depth']
        require(ev['segment'] == seg and q['cycle'] == 4 and q['depth_type'] == 1 and
                q['peck_mode'] == q['peck'] == 0 and 'peck_mm' not in cycle and
                close(float(a['parameter_source']['specified_depth']), q['depth']) and
                close(q['depth'], seg['depth']), '点钻深度或单次循环方式不符')
    require(math.dist(cycle['entry'], seg['center']) < _EPS and
            abs(cycle['entry'][2]+cycle['feedto']-end) < _EPS and
            close(cycle['rate'], q['cut_feed']) and close(cycle['clear'], .5),
            '实际孔循环起点、进给、间隙或钻尖终点不符')


def _cut(lines, ev, origin, row, tool):
    a = ev['source']
    line, q, f = a['line'], ev['actual'], a['parameter_source']
    p = tool['parameters']
    rate = float(f['cut_feed'])
    require(ev['builder'] == a['nx_builder'] and
            close(q['spindle_rpm'], float(f['spindle_rpm'])) and
            close(q.get('feed', q.get('cut_feed')), rate), '构建器、主轴或切削进给与原表不符')
    if line in (508, 509):
        if line == 509:
            require(close(p['TlDiameterBuilder'], 10.) and close(p['TlPointAngBuilder'], 120.),
                    '预钻刀径或钻尖角不符')
        _drill(ev, origin)
        return
    center = origin['center']
    top = center[2]
    require(close(p['TlDiameterBuilder'], 6.) and close(p['TlCor1RadBuilder'], 0.) and
            close(q['side_stock'], float(f['side_stock'])) and close(q['floor_stock'], 0.) and
            close(q['floor_stock'], float(f['floor_stock'])), '刀径、圆角或余量不符')
    if line == 512:
        # A sharp 90-degree included angle produces R6.3 on the top plane
        # and R6 at Z(top)-0.3. The negative source DPC is not a step depth.
        require('segment' not in ev and tool['chamfer_45'] and close(p['TlTaperAngBuilder'], 45.)
                and close(float(f['depth_per_cut']), -2.) and close(q['side_stock'], -.3) and
                close(q['floor'], top-2.) and close(float(f['bottom_offset']), 2.),
                '孔口倒角刀、侧值或底平面不符')
        _sweep(lines, center, 4.3, [q['floor']], rate)
        return
    rough = line == 510
    side, step, offset = (.1, .5, .3) if rough else (0., 8., 0.)
    hole = ev['hole']
    diameter = origin['diameter'] - 2.*side
    require(ev['depth_control'] == ('AxialDistance' if rough else 'AxialStepover') and
            sorted(hole['tags']) == sorted(row['face_tags']) and
            same([hole['diameter'], hole['depth']], [diameter, origin['depth']]) and
            same([q[k] for k in ('side_stock','depth_per_cut','top_offset','bottom_offset')],
                 [side, step, offset, 0.]) and
            same([float(f[k]) for k in ('depth_per_cut','top_offset','bottom_offset')], [step, offset, 0.]),
            '孔铣面组、孔径、孔深、有效分层方式或偏置不符')
    register = bm.register(lines, ev, tool)
    _sweep(lines, center, (diameter-p['TlDiameterBuilder'])/2, ev['levels_mm'], rate,
           register, (top+offset, step) if rough else None)


def _block(folder, block, ev, tool, previous):
    name = ev['name']
    check = tool['tool_check']
    number = check['number']
    require(name.isascii() and name.replace('_','').isalnum() and
            ev['tool'] == check['selected_id'] == tool['source_id'] and
            type(number) is int and number > 0 and number == check['length_register'] ==
            check['radius_register'] == tool['parameters']['TlNumberBuilder'] ==
            tool['parameters']['TlAdjRegBuilder'], '刀具名称、身份或寄存器不符')
    raw = (folder/(name+'.cls')).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == ev['clsf_sha256'], '单道刀位文件摘要不符')
    lines = raw.decode('gb18030').splitlines()
    load = 'LOAD/TOOL,%d,ADJUST,%d' % (number, number)
    require(lines[0] == 'TOOL PATH/'+name+',TOOL,'+tool['name'] and
            [l for l in lines if l.startswith('LOAD/')] == [load], '刀位标题或 T/H 指令变化')
    batch = ('TOOL PATH/'+block).splitlines()
    key = (ev['tool'], tool['name'], number)
    # A rim cutter may also spot the following hole. Only an unchanged
    # assembly and register can explain a modal LOAD in the combined CLSF.
    require(lines == batch or (key == previous and ev['source']['line'] == 508 and
                               batch == [l for l in lines if l != load]), '单道和整批刀位不一致')
    return lines, key


def _bound_records(folder, result, names):
    raw = (folder/'prepath.json').read_bytes()
    require(hashlib.sha256(raw).hexdigest() == result['prepath_sha256'], '孔铣算前数据摘要变化')
    bound = json.loads(raw)
    records = [item['record'] for item in bound['items']]
    require(bound['allowed'] is True and bound['production_release'] is False and
            bound['simulation_only'] is True and bound['errors'] == [] and
            [r['name'] for r in records] == names, '孔铣算前记录与刀位顺序不符')
    return records


def _ramp(lines, ev, origin, tool, analysis, record):
    from WorkbenchRampTrace import measure
    actual = ev['actual']
    require(record['name'] == ev['name'] and record['tool_id'] == ev['tool']
            and record['tool'] == tool['name'] and record['builder'] == ev['builder']
            and record['axial_mode'] == ev['depth_control'] and
            same([record[k] for k in ('rpm','feed','d','hole_diameter','wall_stock','stepdown')],
                 [actual['spindle_rpm'],actual['cut_feed'],tool['parameters']['TlDiameterBuilder'],
                  origin['diameter'],actual['side_stock'],actual['depth_per_cut']]),
            '螺旋进刀参数未绑定到当前孔和刀具')
    center = origin['center']
    report = measure('\n'.join(lines), record, units=analysis['units'], center=center,
                     start_z=center[2]+actual['top_offset'], end_z=ev['levels_mm'][0],
                     part_top=analysis['bounds'][5])
    require(report['configuration_match'], '、'.join(report['errors']+report['incomplete']))
    return report


def _verify(folder, result, plan):
    import WorkbenchCsvFrame as frame
    rows = frame.ordered(plan)
    require(rows and all(bm.valid(r) for r in rows) and bm.plate(plan, rows), '无法证明独立 D12 孔板')
    steps = result['csv_frame']['steps']
    names = [e['name'] for e in steps]
    proof = result['original']
    require(result['final_verification'] == 'original' and result['production_release'] is False and
            names == result['operations'] == result['original_operations'] and
            len(set(names)) == len(names) == len(rows)*5 == result['csv_frame']['planned'] ==
            proof['operations'], '原始工序、孔数或唯一性不符')
    path = folder/'original.cls'
    raw = path.read_bytes()
    blocks = raw.decode('gb18030').split('TOOL PATH/')
    require(hashlib.sha256(raw).hexdigest() == proof['clsf_sha256'] and not blocks.pop(0) and
            len(blocks) == len(steps), '原始整批刀位摘要、文件头或工序数不符')
    # Reuse bm.order, require_guard, cycle_motion, validate_path, tool envelope
    # and support checks on the actual combined program, not its status alone.
    checked = motion.inspect(path, result, plan['analysis']['bounds'])
    require(not checked['unresolved'] and list(checked['operations']) == names and
            checked == proof['motion'], '整批刀位复算与原回执不符或含未核项')
    records = _bound_records(folder, result, names)
    previous = None
    for i, row in enumerate(rows):
        origin = bm.rim_geometry(plan, row)
        for j, stage in enumerate(row['stages']):
            ev = steps[5*i+j]
            try:
                require(ev['source'] == stage and ev['feature'] == row['feature_id'] and
                        ev['retained'] and ev['tool'] == bm.uid(stage) and
                        (ev['segment'] if stage['process_type'] == '13' else ev['cycle_origin']) == origin,
                        '工序、来源、孔位或刀具未对应原计划')
                tool, = [t for t in result['tools'] if t['source_id'] == ev['tool']
                         and t['name'] == blocks[5*i+j].splitlines()[0].partition(',TOOL,')[2]]
                lines, previous = _block(folder, blocks[5*i+j], ev, tool, previous)
                _cut(lines, ev, origin, row, tool)
                if stage['line'] == 510:
                    _ramp(lines, ev, origin, tool, plan['analysis'], records[5*i+j])
            except (KeyError, ValueError, IndexError, TypeError, OSError, ArithmeticError) as exc:
                raise ValueError('%s / %s 行 %s · %s' %
                                 (ev['name'], row['feature_id'], stage['line'], exc)) from exc


def verify(folder, result, plan):
    """Return pending reasons for the isolated five-step branch. No mutations."""
    try:
        _verify(Path(folder), result, plan)
    except (KeyError, ValueError, IndexError, TypeError, OSError, ArithmeticError, AttributeError) as exc:
        return ['D12 盲孔几何与原表刀位待核 · '+str(exc)]
    return []
