"""Nominal +Z blind-bore wall proof for the independent zero-stock pass.

This checks the emitted *single-operation* metric centreline. The caller still
has to prove prior material removal, tool identity, gouge/IPW and re-generation.
It does not authorize a controller offset or physical cutting.
"""
import math

import WorkbenchCsvMilling as milling
from WorkbenchCsvExterior import require
from WorkbenchP4Motion import numbers

# NX exports positions to four decimals. Allow for independent rounding of
# the MSYS origin, circle centres, radii and endpoints. Not an IPW tolerance.
EPS = .00025


def _binding(ev, tool):
    s, a, h = ev['segment'], ev['actual'], ev['hole']
    params = tool['parameters']
    old = ev['inherited']['side_stock']
    require(ev['depth_control'] == 'AxialStepover' and ev['prior']['cut_pattern'] == '3'
            and ev.get('cutcom', 0) == 0
            and s['axis'] == [0., 0., 1.] and len(s['center']) == 3
            and ev['geom_tags'] == [s['face_tag']] and s['face_tag'] in h['tags']
            and a['side_stock'] == a['floor_stock'] == a['bottom_offset'] == 0.
            and s['diameter'] == ev['effective']['target_diameter']
            and abs(h['diameter'] - s['diameter']) < 1.e-6
            and abs(h['depth'] - s['depth']) < 1.e-6
            and 0 < s['depth'] == ev['effective']['target_depth'] <= a['depth_per_cut']
            and all(math.isfinite(x) for x in [*s['center'], s['depth'], s['diameter'], old,
                                                a['spindle_rpm'], a['cut_feed'], a['depth_per_cut']])
            and old > EPS, '孔侧精修的孔轴、选面、层深或余量不符')
    # Rebind the unchanged CSV row and original inherited settings. Only the
    # radial allowance changes on the child; never overwrite the source event.
    parent = dict(ev, actual=dict(a, side_stock=old),
                  effective=dict(ev['effective'], target_diameter=s['diameter'] - 2*old))
    parent.pop('derived_from', None)
    uid, diameter, prior_radius, lead = milling.pinned_bore_finish(parent)
    require(uid == ev['tool'] == tool['source_id'] and tool['source_name'] == ev['source']['tool']
            and diameter == params['TlDiameterBuilder'] and params['TlCor1RadBuilder'] == 0.
            and s['depth'] <= params['TlFluteLnBuilder'] <= params['TlHeightBuilder'] < math.inf
            and type(params['TlNumberBuilder']) is int
            and params['TlNumberBuilder'] == params['TlAdjRegBuilder'] > 0
            and lead and 0 < lead < a['cut_feed'], '孔侧精修刀具或进给不符')
    return diameter, prior_radius, lead


def _arc(c, start, end, center, radius, diameter, floor, wall):
    """Check the whole supporting circle, not just its two endpoints."""
    require(len(c) == 11 and c[3:6] == [0., 0., -1.] and EPS < c[6] <= radius + EPS
            and c[7:] == [.02, .5, diameter, 0.] and abs(c[2]-floor) <= EPS
            and math.dist(c[:2], center) + c[6] <= radius + EPS
            and all(abs(math.dist(v[:2], c[:2])-c[6]) <= EPS for v in (start, end)),
            '孔侧精修圆弧方向、半径、端点或边界不符')
    if wall:
        require(math.dist(c[:2], center) <= EPS and abs(c[6]-radius) <= EPS
                and all(abs(math.dist(v[:2], center)-radius) <= EPS for v in (start, end)),
                '孔侧精修没有落在目标同心圆')
    else:
        # The lead must meet the wall by internal tangency, not by a chord.
        dist = math.dist(c[:2], center)
        require(c[6] < radius-EPS and dist > EPS and abs(dist+c[6]-radius) <= EPS,
                '孔侧精修进退刀弧未内切')
        tangent = [v+(u-v)*radius/dist for u, v in zip(c[:2], center)]
        require(min(math.dist(q[:2], tangent) for q in (start, end)) <= EPS,
                '孔侧精修进退刀未到达相切点')
    # This NX export uses -Z CIRCLE normals with increasing polar angles.
    # Measure wall angles around the one MODEL centre. Adjacent arcs share
    # the exact same GOTO. A reverse, a long-way jump or a zero arc fails.
    x, y = center if wall else c[:2]
    u, v = start[0]-x, start[1]-y
    w, t = end[0]-x, end[1]-y
    angle = math.atan2(u*t-v*w, u*w+v*t)
    # With CUTCOM off NX omits the two straight extensions. The two
    # internally tangent lead arcs then sweep ~97.44° instead of ~89°.
    require(0. < angle <= (math.pi/2 + .05 if wall else math.radians(100.)),
            '孔侧精修圆弧反向、跳段或退化')
    return angle


def _verify(lines, ev, tool):
    d, previous, lead = _binding(ev, tool)
    s, a = ev['segment'], ev['actual']
    origin = milling.checked_origin(lines, ev)
    x, y, z = [v-o for v, o in zip(s['center'], origin)]
    center, radius, floor = (x, y), (s['diameter']-d)/2, z-s['depth']
    p = tool['parameters']
    n = p['TlNumberBuilder']
    seq = [line for line in lines if line and not line.startswith('PAINT/')]
    require(seq[0] == 'TOOL PATH/'+ev['name']+',TOOL,'+tool['name']
            and seq[1].startswith('TLDATA/MILL,')
            and numbers(seq[1][12:]) == [d, 0., p['TlHeightBuilder'], 0., 0.]
            and seq[2].startswith('MSYS/') and seq[3] == '$$ centerline data'
            and seq[4] == 'LOAD/TOOL,%d,ADJUST,%d' % (n, n)
            and seq[-1] == 'END-OF-PATH', '孔侧精修刀位头或刀号不符')
    # Limit the proof to one native floor orbit with circular engagement
    # and departure. No CUTCOM, repeats, extra feeds, rapid cuts or cycles.
    path = seq[5:-1]
    words = [line.partition('/')[0] for line in path]
    require(words == ('RAPID GOTO RAPID GOTO FEDRAT CIRCLE GOTO FEDRAT '
                      + 'CIRCLE GOTO '*5 + 'RAPID GOTO').split()
            and path[4].startswith('FEDRAT/MMPM,') and numbers(path[4][12:]) == [lead]
            and path[7].startswith('FEDRAT/') and numbers(path[7][7:]) == [a['cut_feed']]
            and all(l == 'RAPID' or l.startswith(('GOTO/', 'CIRCLE/', 'FEDRAT/')) for l in path),
            '孔侧精修进给、进退刀或整圆指令顺序不符')
    points = [numbers(l[5:]) for l in path if l.startswith('GOTO/')]
    arcs = [numbers(l[7:]) for l in path if l.startswith('CIRCLE/')]
    require(len(points[0]) == 6 and all(len(q) == 3 or q[3:] == [0., 0., 1.] for q in points)
            and all(math.dist(q[:2], center) <= radius+EPS for q in points)
            and all(abs(q[2]-floor) <= EPS for q in points[1:-1])
            and points[0][2] == points[-1][2] > z+a['top_offset']
            and points[0][:2] == points[1][:2] and points[-1][:2] == points[-2][:2]
            and all(math.dist(q[:2], center) < previous-EPS for q in (points[1], points[-2])),
            '孔侧精修刀轴、进退刀、层高或圆柱边界不符')
    angles = [_arc(c, points[i+1], points[i+2], center, radius, d, floor, 1 <= i <= 4)
              for i, c in enumerate(arcs)]
    sweep = math.fsum(angles[1:-1])
    overlap = (sweep-math.tau)*radius
    # NX adds a short overlap to the completed turn. Coordinate rounding is
    # allowed on that extension, but must not mask a gap in the exported CL.
    require(sweep >= math.tau-1.e-12 and overlap <= .5 + EPS, '孔侧精修未覆盖整圆或重复过多')
    levels = milling.validate_path(lines, ev, tool)
    require(len(levels) == 1 and abs(levels[0]-floor) <= EPS, '孔侧精修层高不符')
    return dict(nominal_centerline=True, msys_origin_mm=list(origin), center_local_mm=[x, y, z],
                radius_mm=radius, diameter_mm=s['diameter'], tool_diameter_mm=d,
                floor_local_mm=levels[0], wall_arcs=4, sweep_deg=math.degrees(sweep),
                overlap_mm=overlap, cut_feed_mmpm=a['cut_feed'], lead_feed_mmpm=lead)


def verify(lines, ev, tool):
    """Reject malformed, unsupported or incomplete centreline evidence."""
    try:
        return _verify(list(lines), ev, tool)
    except (TypeError, KeyError, AttributeError, IndexError, ArithmeticError) as exc:
        raise ValueError('孔侧精修刀位或回读数据不完整') from exc
