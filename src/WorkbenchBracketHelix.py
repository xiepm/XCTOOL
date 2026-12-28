"""Measure the +Y bracket bore on the exported, unmodified NX centreline.

A helical turn, an entire axial layer and a radial stepover are different
quantities. This proof does not certify the cutter, cutting load or IPW.
"""
import math
from WorkbenchP4Motion import numbers, dot

# Independent four-place CLSF rounding of points, centres and radii.
EPS = .00025
Z = [0., 0., 1.]


def _check(ok, reason):
    if not ok:
        raise ValueError('支架大孔 · '+reason)


def _frame(ms, segment):
    """MSYS stores world-from-local rows. Invert the orthonormal frame."""
    relative = [a-b for a, b in zip(segment['center'], ms[:3])]
    u, v = ms[3:6], ms[6:]
    _check(len(ms) == 9 and len(segment['center']) == 3
           and all(math.isfinite(a) for a in relative)
           and abs(dot(u,u)-1.) < 1.e-6 and abs(dot(v,v)-1.) < 1.e-6
           and abs(dot(u,v)) < 1.e-6, 'MSYS 不正交或孔心无效')
    w = [u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3] for i in range(3)]
    axes = list(zip(u,v,w))
    _check(tuple(segment['axis']) == (0,1,0) and math.dist(axes[2],segment['axis']) < 1.e-6,
           'MSYS 刀轴与 +Y 孔轴不符')
    return [dot(row, relative) for row in axes]


def _angle(p, q, center):
    a = math.atan2(p[1]-center[1],p[0]-center[0])
    b = math.atan2(q[1]-center[1],q[0]-center[0])
    return (b-a)%math.tau if p[:2] != q[:2] else math.tau


def _moves(lines, d, center, limit, floor):
    """Parse only rapid positioning and fed lines/arcs, retaining modal feeds."""
    point = arc = feed = None
    rapid = False
    for l in lines:
        _check(arc is None or l.startswith('GOTO/'), '圆弧缺少终点')
        if l == 'RAPID':
            _check(not rapid, '重复快速指令')
            rapid = True
        elif l.startswith('FEDRAT/'):
            f, = numbers(l.removeprefix('FEDRAT/').removeprefix('MMPM,'))
            _check(not rapid and f > 0., '进给或单位不符')
            feed = f
        elif l.startswith('CIRCLE/'):
            body, sep, repeat = l[7:].partition(',TIMES,')
            c = numbers(body)
            _check(point is not None and not rapid and len(c) == 11 and c[3:6] == [0.,0.,-1.]
                   and c[6] > EPS and abs(c[9]-d) < .0001 and c[10] == 0., '圆弧起点、方向或刀径不符')
            _check(not sep or (repeat.isdecimal() and 0 < int(repeat) < 1000000), 'TIMES 无效')
            arc = c, int(repeat) if sep else None
        elif l.startswith('GOTO/'):
            q = numbers(l[5:])
            _check((len(q) == 3 and point is not None or q[3:] == Z)
                   and math.dist(q[:2],center) <= limit+EPS and q[2] >= floor-EPS,
                   '刀轴变化、刀位越界或低于孔底')
            if point is None:
                _check(rapid, '缺少快速定位')
            else:
                _check(rapid or feed is not None, '未指定切削进给')
                if arc:
                    c, _ = arc
                    _check(abs(c[2]-q[2]) <= EPS and all(
                        abs(math.dist(c[:2],v[:2])-c[6]) <= EPS for v in (point,q)),
                        '圆弧端点或层高不符')
                    # An off-centre lead may have a large supporting circle.
                    # Its radial maximum occurs at an endpoint or on the
                    # outward ray from the bore axis through the arc centre.
                    dist = math.dist(c[:2],center)
                    if dist+c[6] > limit+EPS:
                        outward = math.atan2(c[1]-center[1],c[0]-center[0])
                        start = math.atan2(point[1]-c[1],point[0]-c[0])
                        _check(dist > EPS and (outward-start)%math.tau > _angle(point,q,c),
                               '圆弧扫过目标孔壁')
                yield point, q, arc, rapid
            point, arc, rapid = q, None, False
        else:
            raise ValueError('支架大孔含未验证刀位指令 '+l[:32])
    _check(arc is None and not rapid, '末段动作不完整')


def _verify(text, key, segment, tool_d, radius, pitch, layer_limit):
    depth, dia = segment['depth'], segment['diameter']
    _check(all(type(v) in (int,float) and 0. < v < math.inf
               for v in (depth,dia,tool_d,radius,pitch,layer_limit))
           and radius < tool_d/2 and tool_d+2*radius < dia
           and abs(segment.get('native_depth',depth)-depth) <= EPS
           and abs(segment.get('native_diameter',dia)-dia) <= EPS, '孔径、深度或螺旋参数不符')
    limit = (dia-tool_d)/2
    # Isolate the operation by its complete key, never a prefix or sequence number.
    blocks = [b for b in text.split('TOOL PATH/')[1:] if b.startswith(key+',TOOL,')]
    _check(len(blocks) == 1, '工序缺失或重复')
    lines = [l for l in blocks[0].splitlines() if l and not l.startswith('PAINT/')]
    _check(lines[1].startswith('TLDATA/MILL,') and lines[2].startswith('MSYS/')
           and lines[3] == '$$ centerline data' and lines[-1] == 'END-OF-PATH', '刀位头尾不完整')
    tool = numbers(lines[1][12:])
    _check(len(tool) == 5 and abs(tool[0]-tool_d) < .0001 and tool[1] == 0.
           and tool[2] >= depth and tool[3:] == [0.,0.], '平底刀尺寸不符')
    x, y, top = _frame(numbers(lines[2][5:]),segment)
    center, floor = (x,y), top-depth
    path = lines[5:-1] if lines[4].startswith('LOAD/TOOL,') else lines[4:-1]
    moves = list(_moves(path,tool_d,center,limit,floor))
    start, entry, first_arc, _ = moves[0]
    exit_point, last, last_arc, fast = moves[-1]
    def offset(p):
        return math.dist(p[:2],center)
    _check(not first_arc and not last_arc and fast and start[2] > entry[2] >= top-EPS
           and abs(last[2]-start[2]) <= EPS and abs(exit_point[2]-floor) <= EPS
           and all(offset(q) <= EPS for q in (start,entry,exit_point,last)),
           '快速定位、入口高度或孔底退刀不符')
    layers = []
    current = None
    for p, q, arc, fast in moves[1:-1]:
        _check(not fast, '层内存在快速移动')
        drop = p[2]-q[2]
        if not arc:
            _check(abs(drop) < 1.e-8, '未沿螺旋下降或直线扎刀')
            if current:
                _check(current['closed'], '终圈前存在未核对的直线')
            continue
        c, n = arc
        if drop > 0.:
            _check(offset(c) <= EPS and abs(c[6]-radius) <= EPS
                   and all(abs(offset(q0)-radius) <= EPS for q0 in (p,q)),
                   '螺旋孔心或刀心半径不符')
            turns = (n or 1)-1 + _angle(p,q,center)/math.tau
            _check(turns > 0 and abs(drop-turns*pitch) <= .00011, '螺旋末段方向、圈数或每转降深不符')
            # Adjacent descending arcs may split a fractional last turn.
            # They belong to one layer until a flat cutting pass intervenes.
            if current is None or current['closed']:
                current = dict(start=p[2], turns=0., sweep=0., expanded=False, closed=False)
                layers.append(current)
            _check(not current['expanded'] and not current['sweep'], '上一层未完成外展或终圈')
            current['turns'] += turns
            current['floor'] = q[2]
            _check(current['start']-q[2] <= layer_limit+.00011, '实际单层下降量超过上限')
            continue
        _check(drop == 0. and n is None, '未核实的轴向移动或重复圆弧')
        if not current or current['closed']:
            continue
        if offset(c) <= EPS and abs(c[6]-limit) <= EPS:
            _check(current['expanded'], '缺少从螺旋入口向孔壁的实际外展')
            current['sweep'] += _angle(p,q,center)
            current['closed'] = current['sweep'] >= math.tau-1.e-12
        else:
            _check(not current['sweep'] and offset(q) > offset(p)+EPS,
                   '外展中断或终圈不连续')
            current['expanded'] = True
    _check(current and current['closed'] and abs(current['floor']-floor) <= EPS,
           '最终层未闭合或未铣至孔底')
    drops = [a['start']-a['floor'] for a in layers]
    turns = [a['turns'] for a in layers]
    pitches = [dz/n for dz,n in zip(drops,turns)]
    _check(all(abs(pitch-v) <= .00011 for v in pitches), '整层实测螺距不符')
    angles = [math.degrees(math.atan2(v,math.tau*radius)) for v in pitches]
    return dict(layers=len(layers), closed_orbits=len(layers), radius_mm=radius,
                layer_drops_mm=drops, max_layer_mm=max(drops), turns=turns,
                pitch_mm=pitches, max_pitch_mm=max(pitches), angles_deg=angles,
                max_ramp_deg=max(angles), radial_stepover_verified=False, requires_ipw=True)


def verify(text, key, segment, tool_d, radius, pitch, layer_limit):
    """Check a single +Y bore, without accessing an NX session."""
    try:
        return _verify(text,key,segment,tool_d,radius,pitch,layer_limit)
    except (TypeError, KeyError, AttributeError, IndexError, ArithmeticError) as exc:
        raise ValueError('支架大孔螺旋刀位或输入不完整') from exc
