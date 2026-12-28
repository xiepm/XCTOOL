"""Measure the actual NX +Z blind-bore helix from a single metric CLSF.

The result describes the exported cutter centreline. It does not infer that
a real tool is centre-cutting, or supply a manufacturer's maximum ramp angle.
"""
import math

import WorkbenchCsvBores as bores
import WorkbenchCsvMilling as milling
from WorkbenchBoreCircle import EPS
from WorkbenchCsvExterior import require
from WorkbenchP4Motion import numbers


def _helix(center, radius, start, end, last_turn, drop, pitch):
    # In this NX export a -Z normal follows increasing XY polar angles.
    # TIMES counts the last partial revolution, not just complete turns.
    u, v = start[0]-center[0], start[1]-center[1]
    w, t = end[0]-center[0], end[1]-center[1]
    angle = math.atan2(u*t-v*w, u*w+v*t) % math.tau
    if math.dist(start[:2], end[:2]) <= EPS:
        angle = math.tau
    turns = last_turn-1 + angle/math.tau
    actual_drop = start[2]-end[2]
    require(turns > 0. and actual_drop > 0. and abs(actual_drop-drop) <= EPS
            and abs(turns*pitch-actual_drop) <= EPS, '孔粗铣螺旋圈数或降深不符')
    # Also predict XY from the *model* drop and inherited pitch. Merely
    # checking rounded Z would accept a shifted last point on the circle.
    expected = math.tau * (drop/pitch-(last_turn-1))
    cos, sin = math.cos(expected), math.sin(expected)
    require(math.hypot(u*cos-v*sin-w, u*sin+v*cos-t) <= EPS,
            '孔粗铣螺旋末段角度不符')
    measured = actual_drop/turns
    require(abs(measured-pitch) < .0001, '孔粗铣实际螺距不符')
    return dict(radius_mm=radius, turns=turns, pitch_mm=measured,
                ramp_deg=math.degrees(math.atan2(measured, math.tau*radius)))


def _verify(lines, ev, tool):
    s, a, src, target = ev['segment'], ev['actual'], ev['source'], ev['effective']
    f = bores.effective(ev)
    p = tool['parameters']
    d, n = p['TlDiameterBuilder'], p['TlNumberBuilder']
    pitch = a['depth_per_cut']
    depth, dia = target['target_depth'], target['target_diameter']
    require(ev['depth_control'] == 'HelicalAndSpiral' and ev['prior']['cut_pattern'] == '2'
            and ev['prior']['axial_mode'] == '0'
            and any(src['line'] == first and src['row_sha256'] == rows[0]
                    for first, rows in bores.PAIRS[src['csv_sha256']][2].values())
            and ev['builder'] == src['nx_builder'] == 'CylinderMillingBuilder' and src['subtype'] == '孔粗'
            and ev['prior']['pitch'] == pitch > 0. and a['top_offset'] > EPS and a['bottom_offset'] == 0.
            and all(math.isfinite(a[k]) and a[k] == float(f[k]) for k in
                    ('spindle_rpm', 'cut_feed', 'depth_per_cut', 'side_stock', 'floor_stock', 'top_offset', 'bottom_offset'))
            and all(math.isfinite(x) for x in s['center']) and s['axis'] == [0., 0., 1.]
            and ev['geom_tags'] == [s['face_tag']] and s['face_tag'] in ev['hole']['tags']
            and 0. < depth == s['depth']-a['floor_stock'] and dia == s['diameter']-2*a['side_stock']
            and abs(ev['hole']['diameter']-dia) < 1.e-6 and abs(ev['hole']['depth']-depth) < 1.e-6,
            '孔粗铣孔段、母版参数或余量不符')
    require(ev['tool'] == tool['source_id'] and src['tool'] == tool['source_name']
            and 0. < d < dia < math.inf and p['TlCor1RadBuilder'] == 0.
            and depth <= p['TlFluteLnBuilder'] <= p['TlHeightBuilder'] < math.inf
            and type(n) is int and n == p['TlAdjRegBuilder'] > 0, '孔粗铣原刀具不符')
    org = milling.checked_origin(lines, ev)
    x, y, z = [v-o for v, o in zip(s['center'], org)]
    center, start_z, floor, limit = (x, y), z+a['top_offset'], z-depth, (dia-d)/2
    block = [l for l in lines if l and not l.startswith('PAINT/')]
    require(block[0] == 'TOOL PATH/'+ev['name']+',TOOL,'+tool['name']
            and block[1].startswith('TLDATA/MILL,') and numbers(block[1][12:]) == [d, 0., p['TlHeightBuilder'], 0., 0.]
            and block[2].startswith('MSYS/') and block[3] == '$$ centerline data'
            and block[4] == 'LOAD/TOOL,%d,ADJUST,%d' % (n, n)
            and block[-1] == 'END-OF-PATH', '孔粗铣刀位头、刀具或刀号不符')
    path = block[5:-1]
    tail = path[10:-2]
    # No modal rapid after engagement. The only retreat starts at the cleared
    # bore centre, directly back to the original clearance along the tool axis.
    require([l.partition('/')[0] for l in path[:10]] ==
            'RAPID GOTO RAPID GOTO FEDRAT CIRCLE GOTO CIRCLE GOTO FEDRAT'.split()
            and path[0] == path[2] == path[-2] == 'RAPID' and path[-1].startswith('GOTO/')
            and path[4].startswith('FEDRAT/MMPM,') and numbers(path[4][12:]) == [.9*a['cut_feed']]
            and path[9].startswith('FEDRAT/') and numbers(path[9][7:]) == [a['cut_feed']]
            and len(tail) >= 16 and len(tail)%2 == 0
            and all(l.startswith('GOTO/' if i%2 else 'CIRCLE/') for i, l in enumerate(tail))
            and sum(',TIMES,' in l for l in path) == 1, '孔粗铣快速定位、切入或进给顺序不符')
    records = path[5:9] + tail
    pts = [numbers(l[5:]) for l in [path[1], path[3], *records[1::2], path[-1]]]
    require(len(pts[0]) == 6 and all(len(q) == 3 or q[3:] == [0., 0., 1.] for q in pts)
            and pts[0][2] == pts[-1][2] > start_z and pts[0][:2] == pts[1][:2]
            and pts[-1][:2] == pts[-2][:2] and all(math.dist(q[:2], center) <= EPS for q in (pts[1], pts[-2]))
            and all(abs(q[2]-start_z) <= EPS and q[2] > z for q in pts[1:4])
            and all(abs(q[2]-floor) <= EPS for q in pts[4:-1]), '孔粗铣快速触料、刀轴或层高异常')
    arcs = records[::2]
    raw, sep, count = arcs[2].partition(',TIMES,')
    require(sep and count == str(math.ceil((depth+a['top_offset'])/pitch-1.e-7)) and int(count) > 0,
            '孔粗铣 TIMES 与母版螺距不符')
    arcs[2] = raw
    data = [numbers(l[7:]) for l in arcs]
    wall_sweep = 0.
    for i, c in enumerate(data):
        p0, p1 = pts[i+1], pts[i+2]
        require(len(c) == 11 and c[3:6] == [0., 0., -1.] and c[6] > EPS
                and c[7:] == [.02, .5, d, 0.] and abs(c[2]-p1[2]) <= EPS
                and math.dist(c[:2], center)+c[6] <= limit+EPS
                and all(abs(math.dist(q[:2], c[:2])-c[6]) <= EPS for q in (p0, p1)),
                '孔粗铣圆弧轴向、半径、深度或端点不符')
        if i == 2:
            require(math.dist(c[:2], center) <= EPS and c[6] < min(d/2, limit)
                    and all(abs(2*v[6]-c[6]) <= EPS for v in data[:2]), '孔粗铣螺旋不同心或入口半径不符')
            proof = _helix(center, c[6], p0, p1, int(count), depth+a['top_offset'], pitch)
            continue
        u, v = p0[0]-c[0], p0[1]-c[1]
        w, t = p1[0]-c[0], p1[1]-c[1]
        angle = math.atan2(u*t-v*w, u*w+v*t)
        require(0 < angle < math.pi, '孔粗铣圆弧反向或退化')
        if 2 < i < len(data)-6:
            require(math.dist(p1[:2], center) > math.dist(p0[:2], center), '孔粗铣未向外扩展')
        if len(data)-6 <= i < len(data)-2:
            require(math.dist(c[:2], center) <= EPS and abs(c[6]-limit) <= EPS, '孔粗铣终圈半径不符')
            wall_sweep += angle
    require(wall_sweep >= math.tau-1.e-12 and len(milling.validate_path(lines, ev, tool)) == 1,
            '孔粗铣未完成单层终圈')
    return proof


def verify(lines, ev, tool):
    """Return only the measured helix, never a tool capability approval."""
    try:
        return _verify(list(lines), ev, tool)
    except (TypeError, KeyError, AttributeError, IndexError, ArithmeticError) as exc:
        raise ValueError('孔粗铣螺旋证据不完整') from exc
