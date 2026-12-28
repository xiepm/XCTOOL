"""Read-only audit of NX open-pocket corner CLSF, independent of configuration acceptance.

One row per destination, preserving the initial unknown rapid span. Exit 1
means a reviewable witness with unresolved contact or feed scope. Exit 2
means invalid or incomplete evidence. No NX, IPW, resource or part access.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import sys

import verify_trial_parameters as trial
from verify_trial_parameters import _measure, _require, _same, _unique_index
import WorkbenchP4Recheck as qc
import WorkbenchSlotCorner as corner
from WorkbenchBoreCircle import EPS  # four-decimal NX CLSF coordinate rounding
from WorkbenchNativeEvidence import fixed_rpm_evidence
from WorkbenchProcessLimits import finite_number

_DEFAULT = 'REST_CORNER_01'
_DECIMAL = re.compile(r'-?[0-9]+(?:\.[0-9]+)?')
_LIMIT = 2 * 1024 * 1024


def _file(path, hashes, label, expected=None):
    _require(path.resolve() == path and path.is_file(), '缺少本批文件或路径越界 ' + label, 'incomplete')
    with path.open('rb') as stream:
        raw = stream.read(_LIMIT + 1)
    _require(0 < len(raw) <= _LIMIT, '小回执为空或超限 ' + label)
    hashes[label] = hashlib.sha256(raw).hexdigest()
    if expected is not None:
        _require(hashes[label] == expected, '文件摘要不符 ' + label, 'digest_mismatch')
    return raw


def _docs(root, hashes):
    folders = [p for p in (root / 'output').glob('*/reports/Current/XC_*') if p.is_dir()]
    _require(len(folders) == 1 and folders[0].resolve() == folders[0], '请指定唯一原始批次根目录', 'incomplete')
    folder, = folders
    docs = {}
    for key in trial._RECEIPTS:
        path = folder / (key + '.json')
        _require(path.is_file() and path.resolve() == path, '缺少本批小回执 ' + key, 'incomplete')
        docs[key], hashes[key] = trial._read(path)
        _require(docs[key].get('production_release', key != 'plan') is False, '非试算回执 ' + key)
    for key, field in trial._HASHES.items():
        _require(docs['current'][field] == hashes[key], '当前回执摘要冲突 ' + key, 'digest_mismatch')
        if key in ('preflight', 'prepath'):
            _same(docs['stages'][field], hashes[key], '算前证据 ' + key)
    for p in (root / 'input.json', root / 'suite.json', root / 'review.json', folder.parents[2] / 'run.json'):
        _require(p.resolve() == p, '批处理回执路径越界')
    # The corner ledger is supplemental. Do not reinterpret the base verifier's
    # global feed as a per-arc command or silently override its overall result.
    batch = trial._batch(root, folder, docs, hashes, {})
    cfg = trial._configuration(docs['plan'], docs['current'])
    caps = trial._source(docs['plan'])
    for key in ('preflight', 'prepath'):
        trial._review_rows(docs[key], key, caps)
    trial._bound_plan(docs['preflight'], docs['prepath'])
    trial._complete(docs, caps, {})
    _require(docs['stages']['final_verification'] == 'cleanup' and docs['stages']['status'] == 'REVIEW',
             '缺少清理后阶段')
    for receipt in (batch['run'], docs['current']):
        _require(receipt['held'] == receipt['pending'] == receipt['unresolved'] == []
                 and receipt['warnings'] == {} and receipt['replay']['passed'] == receipt['operations']
                 and receipt['replay']['pending'] == receipt['replay']['transient'] == [], '存在未完成的回放或工序')
    return folder, docs, batch, cfg


def _block(text, names, name, tool):
    lines = text.splitlines()
    headers = [(i, line.split('/', 1)[1].split(',', 1)[0]) for i, line in enumerate(lines)
               if line.startswith('TOOL PATH/')]
    _same([v for _, v in headers], names, '整组工序顺序')
    idx = names.index(name)
    start = headers[idx][0]
    stop = headers[idx + 1][0] if idx + 1 < len(headers) else len(lines)
    part = lines[start:stop]
    _require(part[0] == 'TOOL PATH/' + name + ',TOOL,' + tool and part[-1] == 'END-OF-PATH'
             and part.count('END-OF-PATH') == 1, '清根工序名、刀具或结束标志不符')
    return start + 1, part


def _path(folder, docs, name, row, hashes):
    current, state = docs['current'], docs['stages']
    names = state['operations']
    raw = _file(folder / 'cleanup.cls', hashes, 'cleanup.cls', state['cleanup']['clsf_sha256'])
    _same(row['depth_basis']['clsf_sha256'], hashes['cleanup.cls'], '清根深度来源')
    _file(folder / 'before_labels.cls', hashes, 'before_labels.cls', hashes['cleanup.cls'])
    first, lines = _block(raw.decode('gb18030'), names, name, row['tool'])
    canonical = qc.canonical('\n'.join(lines))
    labeled = _file(folder / 'named.cls', hashes, 'named.cls', current['named_cls_sha256'])
    labels = [current['labels'][k] for k in names]
    _require(len(set(labels)) == len(labels), '工序标签重复')
    _, renamed = _block(labeled.decode('gb18030'), labels, current['labels'][name], row['tool'])
    _same(qc.canonical('\n'.join(renamed)), canonical, '改名前后清根刀位')
    replay = folder / 'current_full'
    data = _file(replay / 'checks.json', hashes, 'checks.json', current['replay']['sha256'])
    check = json.loads(data, object_pairs_hook=trial._unique, parse_float=trial._finite, parse_constant=trial._finite)
    _require(check['expected'] == names and check['production_release'] is False, '回放工序顺序不符')
    proof = check['checks'][name]
    _require(proof['source'] == name and proof['parents'][2] == row['tool']
             and proof['verified'] is proof['passed'] is proof['matched'] is proof['path_unchanged'] is True
             and proof['production_release'] is False and proof['original_codes'] == []
             and proof['original_clsf'] == proof['source_sha256'] == proof['after_sha256'], '未证明逐道独立回放')
    for key, field in (('before', 'original_clsf'), ('source', 'source_sha256'), ('after', 'after_sha256'),
                       ('verification', 'verification_sha256'), ('returned', 'returned_sha256')):
        filename = name + '_' + key + '.cls'
        content = _file(replay / filename, hashes, filename, proof[field]).decode('gb18030')
        op = 'QC_' + name if key in ('verification', 'returned') else name
        _block(content, [op], op, row['tool'])
        _same(qc.canonical(content), canonical, '清根指令、运动或进给变化 ' + key)
    return first, lines, proof


def _native(op, event):
    row = op['record']
    _require(not op['unresolved'] and not op['assessment']['errors'], '清根原生回读不完整')
    fields = {p['id']: p for p in op['native']}
    _require(len(fields) == len(op['native']), '原生参数标识重复')
    controls = {}
    for key, attr in ((11, 'engage_feed'), (12, 'retract_feed'), (13, 'approach_feed'),
                      (14, 'departure_feed'), (17, 'feed'), (18, 'feed'), (19, 'step_feed')):
        item = fields[key]
        _require(item['type'] == 4 and item['via'] == 'FeedsBuilder' and item['inherited'] is False
                 and item['value'][1] == 'mm/min', '清根进给槽、单位或继承不符 UF%d' % key)
        _measure(item['value'][0], row[attr], '进给 UF%d' % key)
        controls[str(key)] = item['value']
    for key in (201, 207, 7200, 19800):
        _same(fields[key]['type'], 3, '开关类型 UF%d' % key)
        _same(fields[key]['value'], 0, '补偿、减速或优化开关 UF%d' % key)
    speed = fixed_rpm_evidence(op['native'], row)
    _require(speed['speed_matches'] and speed['feed_matches'], '名义切速或每齿进给不符')
    metrics = {}
    for key, label, kind in ((124, 'Toolpath Time', 6), (125, 'Toolpath Length', 16),
                             (142, 'Toolpath Cutting Time', 6), (143, 'Toolpath Cutting Length', 16),
                             (158, 'Toolpath Non-Cutting Time', 6), (159, 'Toolpath Non-Cutting Length', 16),
                             (10250, 'Cse Material Cutting Time', 6), (10251, 'Cse Air Cutting Time', 6)):
        field = fields[key]
        value = field['value']
        _require(field['name'] == label and field['type'] == kind and field['inherited'] is False
                 and finite_number(value) and value >= 0, '时间或长度字段缺失 UF%d' % key)
        metrics[str(key)] = value
    _require(0 < metrics['142'] <= metrics['124'] and 0 < metrics['143'] <= metrics['125'],
             '原生时间或行程记录冲突')
    _measure(metrics['143'], event['length'], 'UF143 阶段长度')
    return controls, metrics, {str(k): fields[k]['value'] for k in (201, 207, 7200, 7207, 19800)}


def _binding(docs, batch, resources, name):
    state, plan, audit = docs['stages'], docs['plan'], docs['parameters']
    corner.replay(state, audit)
    event = _unique_index(state['auxiliary'], 'name', '补加工')[name]
    op = _unique_index(audit['operations'], 'id', '实际工序')[name]
    row = op['record']
    planned, = [item['record'] for item in docs['preflight']['items'] if item['record']['name'] == name]
    step, = [v for v in docs['current']['fixed_axis']['steps'] if v['name'] == name]
    tool = _unique_index(state['tools'], 'name', '刀具')[row['tool']]
    trial._tool_binding(op, planned, event, step, tool, None, resources['tool_library'])
    _same(op['label'], docs['current']['labels'][name], '清根标签')
    _same(event['native_builder'], row['builder'], '清根构建器')
    feature = _unique_index(plan['process_lookup']['items'], 'feature_id', '工件特征')[event['feature']]
    dim, source, cfg = feature['dimensions'], feature['source'], plan['config']
    test, = batch['suite']
    _require(feature['kind'] == 'open_pocket' and source['sha256'] == test['target'] == resources['frame']['sha256']
             and test['key'] == test['target'][:12] + '_' + str(source['line'])
             and plan['analysis']['units'] == plan['process_lookup']['units'] == 'mm'
             and event['axis'] == [0., 0., 1.] and event['face_tags'] == dim['seed_face_tags'],
             '开放槽工件、方向、单位或原表不符')
    radius = dim['inner_radius_mm']
    _measure(radius, event['radius_mm'], '内圆角半径')
    _require(radius - row['d']/2 > max(.1, 5.*cfg['tolerance']), '缺少刀心半径余量')
    local = corner.parameters(cfg, dict(radius=radius, tool=dict(dimensions_mm=dict(D=row['d']))))
    for field, attr in (('feed', 'cut_feed'), ('approach_feed', 'approach_feed'),
                        ('retract_feed', 'retract_feed'), ('rpm', 'spindle_rpm'),
                        ('stepdown', 'depth_per_cut'), ('stepover', 'stepover')):
        _measure(row[field], local[attr], '清根来源 ' + attr)
        _measure(planned[field], local[attr], '排程 ' + attr)
    for field, source_field in (('step_feed', 'feed'), ('engage_feed', 'approach_feed'),
                                ('departure_feed', 'retract_feed')):
        _measure(row[field], row[source_field], '清根有效值 ' + field)
    _require(0 < row['approach_feed'] < row['feed'] < cfg['cut_feed'] and row['retract_feed'] > 0,
             '该刀位不适用内圆角降速核验')
    faces = {f['tag']: f for f in plan['analysis']['faces']}
    _same(len(faces), len(plan['analysis']['faces']), '面标识唯一性')
    tags = sorted(t for t in dim['side_face_tags'] if faces[t]['uf_type'] != 22)
    _same(tags, sorted(event['corner_tags']), '清根圆角面')
    floor, = event['face_tags']
    floor_z, top_z = faces[floor]['bounds'][2], plan['analysis']['bounds'][5]
    _measure(top_z - floor_z, dim['depth_mm'], '槽底深度')
    corners = []
    for tag in tags:
        face = faces[tag]
        _require(face['uf_type'] == 16 and face['sense'] == -1
                 and abs(abs(face['direction'][2]) - 1) < 1.e-6
                 and abs(face['uv_bounds'][1] - face['uv_bounds'][0] - math.pi/2) < 1.e-5, '非竖直内圆角')
        _measure(face['radius'], radius, '几何内圆角')
        _measure(face['bounds'][2], floor_z, '内圆角底面')
        _measure(face['bounds'][5], top_z, '内圆角顶面')
        corners.append(dict(tag=tag, center=face['point'][:2], bounds=face['bounds']))
    _measure(math.dist(*(f['center'] for f in corners)), dim['width_mm'] - 2*radius, '圆角轴线间距')
    blank = cfg['setup_binding']['blank']
    _require(blank['kind'] == 'auto_block', '缺少初始毛坯上界')
    stock_z = blank['bounds'][5]
    _measure(stock_z, top_z + cfg['stock_top'], '初始毛坯顶面')
    _measure(row['depth_basis']['stock_top_mm'], stock_z, '初始毛坯读取')
    feeds, metrics, flags = _native(op, event)
    params = tool['parameters']
    return dict(name=name, row=row, origin=cfg['mcs_origin'], diameter=row['d'], corners=corners,
                wall_radius_mm=radius, center_radius_mm=radius - row['d']/2, base_mm_min=cfg['cut_feed'],
                approach_mm_min=cfg['approach_feed'], center_mm_min=local['cut_feed'], feeds=feeds,
                metrics=metrics, flags=flags, stock_z=stock_z, top_z=top_z, floor_z=floor_z,
                tool_number=params['TlNumberBuilder'], adjust=params['TlAdjRegBuilder'])


def _numbers(word):
    values = word.split(',')
    _require(all(_DECIMAL.fullmatch(v) for v in values), '刀位数值格式错误')
    return [trial._finite(v) for v in values]


def _arc(circle, start, end, ctx):
    # WorkbenchBoreCircle._arc documents this NX -Z CIRCLE convention.
    _require(len(circle) == 11 and circle[3:6] == [0., 0., -1.] and circle[6] > EPS
             and circle[7:] == [2*ctx['row']['tolerance'], .5, ctx['diameter'], 0.]
             and start[2] == end[2] == circle[2], '仅核对本模板的平面圆弧、刀径及法向')
    center = circle[:2]
    radius = circle[6]
    _require(all(abs(math.dist(p[:2], center)-radius) <= EPS for p in (start, end)), '圆弧端点不在给定半径')
    x, y = start[0]-center[0], start[1]-center[1]
    u, v = end[0]-center[0], end[1]-center[1]
    sweep = math.atan2(x*v-y*u, x*u+y*v)
    _require(sweep > 0 and abs(sweep-math.pi/2)*radius <= EPS, '圆弧反向、非四分之一圆或退化')
    return radius*sweep, dict(radius_mm=radius, center_xy=center, sweep_deg=math.degrees(sweep))


def _parse(first, lines, ctx):
    """Keep one record per GOTO. CIRCLE qualifies the next GOTO, never a second move."""
    row = ctx['row']
    _require(lines[0] == 'TOOL PATH/' + ctx['name'] + ',TOOL,' + row['tool'] and lines[-1] == 'END-OF-PATH',
             '清根刀位头尾不完整')
    headers, moves = [], []
    previous = circle = rate = command = arc_line = None
    metric = rapid = unused = False
    for lineno, word in enumerate(lines[1:-1], first+1):
        if word.startswith(('PAINT/', '$$')):
            continue
        if circle is not None:
            _require(word.startswith('GOTO/'), 'CIRCLE 后缺少唯一终点')
        if word.startswith('TLDATA/MILL,'):
            _same(_numbers(word.partition(',')[2]), [ctx['diameter'], 0., row['length'], 0., 0.], '刀位刀具')
            headers.append('tool')
        elif word.startswith('MSYS/'):
            data = _numbers(word[5:])
            _require(len(data) == 9 and data[3:] == [1., 0., 0., 0., 1., 0.]
                     and math.dist(data[:3], ctx['origin']) <= EPS, '坐标系或原点不符')
            headers.append('axes')
        elif word.startswith('LOAD/'):
            _same(word, 'LOAD/TOOL,%d,ADJUST,%d' % (ctx['tool_number'], ctx['adjust']), '刀号或补偿号')
            headers.append('load')
        elif word == 'RAPID':
            _require(not rapid and not unused, '重复快速或未用进给')
            rapid, rate, command = True, None, lineno
        elif word.startswith('FEDRAT/'):
            match = re.fullmatch(r'FEDRAT/(MMPM,)?([0-9]+(?:\.[0-9]+)?)', word)
            _require(match and not rapid and not unused and (metric or match[1]), '缺少每分钟进给模式或指令冲突')
            rate = trial._finite(match[2])
            _require(rate > 0, '进给必须为正')
            metric = unused = True
            command = lineno
        elif word.startswith('CIRCLE/'):
            _require(previous is not None and rate is not None and not rapid, '圆弧起点或进给未证')
            circle, arc_line = _numbers(word[7:]), lineno
        elif word.startswith('GOTO/'):
            _require(headers == ['tool', 'axes', 'load'], '刀具、坐标系或换刀记录缺失或重复')
            data = _numbers(word[5:])
            _require(len(data) == 3 or (len(data) == 6 and data[3:] == [0., 0., 1.]), '刀轴或终点维数不符')
            point = data[:3]
            _require((moves or rapid and len(data) == 6) and (rapid or rate is not None), '首点或运动进给未证')
            length = None if previous is None else math.dist(previous, point)
            detail = dict(radius_mm=None)
            if rapid:
                kind = 'rapid'
                _require(point[2]+ctx['origin'][2] > ctx['stock_z'] and
                         (previous is None or previous[2] == point[2]), '快速运动不在同一毛坯上方平面')
            elif circle is not None:
                kind = 'arc'
                length, detail = _arc(circle, previous, point, ctx)
            elif previous[:2] == point[:2]:
                kind = 'down' if previous[2] > point[2] else 'up'
            else:
                _require(previous[2] == point[2], '未核实斜向运动')
                kind = 'straight'
            _require(length is None or finite_number(length) and length > 0, '退化或非有限运动')
            # Clip the commanded path, not an extrapolated machine cycle,
            # against the initial blank plane. No prior IPW occupancy inferred.
            z = point[2]+ctx['origin'][2]
            above = time = above_time = None
            if length is not None:
                z0 = previous[2]+ctx['origin'][2]
                lo, hi = sorted((z0, z))
                above = length if lo > ctx['stock_z'] else 0.
                if lo <= ctx['stock_z'] < hi:
                    above = length*(hi-ctx['stock_z'])/(hi-lo)
                if not rapid:
                    time, above_time = 60*length/rate, 60*above/rate
            unknown = []
            if previous is None:
                unknown.append('initial_rapid_start')
            if rapid:
                unknown.append('rapid_time')
            if length is not None and above < length:
                unknown.append('contact_below_initial_top')
            moves.append(dict(goto_line=lineno, command_line=command, circle_line=arc_line, kind=kind,
                              start_mcs=previous, end_mcs=point, end_part_z_mm=z, feed_mm_min=rate,
                              length_mm=length, feed_seconds=time, above_stock_mm=above,
                              above_stock_feed_seconds=above_time, unproven=unknown, **detail))
            previous, rapid, unused, circle, arc_line = point, False, False, None, None
        else:
            raise ValueError('不支持的清根刀位指令 L%d %s' % (lineno, word[:60]))
    _require(moves and circle is None and not rapid and not unused and headers == ['tool', 'axes', 'load'],
             '刀位为空或存在未闭合指令')
    return moves


def _tangent(line, arc, joint):
    start, end = line['start_mcs'], line['end_mcs']
    direction = [(b-a)/line['length_mm'] for a, b in zip(start[:2], end[:2])]
    x, y = [v-c for v, c in zip(joint[:2], arc['center_xy'])]
    _require(math.dist([u*arc['radius_mm'] for u in direction], [-y, x]) <= EPS, '进退直线与圆弧未顺向相切')


def _classify(moves, ctx):
    groups = []
    for segment in moves:
        if segment['kind'] == 'rapid':
            groups.append([])
        groups[-1].append(segment)
    seen = set()
    levels = []
    # Delimit by geometry and motion order, independently of F and PAINT.
    pattern = ['rapid', 'down', 'down', 'arc', 'straight', 'arc', 'straight', 'arc', 'up', 'up']
    roles = ['rapid', 'outer_down', 'inner_down', 'lead_in', 'line_in', 'corner',
             'line_out', 'lead_out', 'inner_up', 'outer_up']
    origin, row = ctx['origin'], ctx['row']
    expected = [None, *([row['approach_feed']]*3), *([row['feed']]*3), *([row['retract_feed']]*3)]
    for index, group in enumerate(groups, 1):
        _same([s['kind'] for s in group], pattern, '清根进退顺序或弧线拓扑 %d' % index)
        _, _, _, lead, entry, arc, exit_line, departure, _, _ = group
        for line, first, second in ((entry, lead, arc), (exit_line, arc, departure)):
            _tangent(line, first, line['start_mcs'])
            _tangent(line, second, line['end_mcs'])
        center = [v+o for v, o in zip(arc['center_xy'], origin)]
        match = [f for f in ctx['corners'] if math.dist(center, f['center']) <= EPS]
        _require(len(match) == 1 and abs(arc['radius_mm']-ctx['center_radius_mm']) <= EPS,
                 '内圆角轴心或刀心半径不符')
        face, = match
        for point in (arc['start_mcs'], arc['end_mcs']):
            for k in (0, 1):
                outer = face['center'][k] + (point[k]+origin[k]-center[k])*ctx['wall_radius_mm']/arc['radius_mm']
                _require(face['bounds'][k]-EPS <= outer <= face['bounds'][k+3]+EPS, '刀心弧不在目标象限')
        level = arc['end_part_z_mm']
        key = (face['tag'], level)
        _require(ctx['floor_z']-EPS <= level < ctx['top_z'] and key not in seen, '清根层位越界或重复')
        seen.add(key)
        if not levels or levels[-1] != level:
            high = levels[-1] if levels else ctx['top_z']
            _require(0 < high-level <= row['stepdown']+EPS, '清根层序或层距不符')
            levels.append(level)
        for segment, role, target in zip(group, roles, expected):
            segment.update(role=role, pass_index=index, layer=len(levels), corner_tag=face['tag'])
            if target is not None:
                _measure(segment['feed_mm_min'], target, 'L%d %s 生效进给' % (segment['goto_line'], role))
            if role == 'corner':
                # Nominal concentric geometry only, not a measured chip load.
                segment['concentric_wall_equivalent_mm_min'] = (
                    segment['feed_mm_min']*ctx['wall_radius_mm']/segment['radius_mm'])
            elif role in ('line_in', 'line_out'):
                segment['unproven'].append('straight_reduction_basis')
            elif role in ('outer_down', 'inner_down', 'lead_in') and target < ctx['approach_mm_min']:
                segment['unproven'].append('approach_reduction_basis')
            elif role == 'lead_out':
                segment['unproven'].append('departure_contact')
    _require(abs(levels[-1]-ctx['floor_z']) <= EPS
             and seen == {(f['tag'], z) for f in ctx['corners'] for z in levels}, '每层两个圆角必须齐全并到达底面')
    return levels


def _totals(moves):
    def known(key):
        return [m[key] for m in moves if m[key] is not None]
    return dict(count=len(moves), measured_spans=len(known('length_mm')),
                length_mm=math.fsum(known('length_mm')), timed=len(known('feed_seconds')),
                feed_seconds=math.fsum(known('feed_seconds')),
                above_stock_mm=math.fsum(known('above_stock_mm')),
                above_stock_feed_seconds=math.fsum(known('above_stock_feed_seconds')))


def _summary(ctx, moves, levels, proof):
    def by_role(*roles):
        return _totals([m for m in moves if m['role'] in roles])
    totals = _totals(moves)
    feed = _totals([m for m in moves if m['feed_mm_min'] is not None])
    rapid = by_role('rapid')
    inner = by_role('inner_down', 'lead_in', 'line_in', 'corner', 'line_out', 'lead_out', 'inner_up')
    outer = by_role('outer_down', 'outer_up')
    linear = by_role('line_in', 'line_out')
    arcs = by_role('corner')
    uf = ctx['metrics']
    # UF124/142 are archived toolpath fields, not controller timestamps.
    # The two outer strokes are a reconstruction hypothesis, not an NX motion tag.
    residual = 60*uf['124']-feed['feed_seconds']
    delta = 60*(uf['124']-uf['142'])
    _require(abs(totals['length_mm']-uf['125']) <= len(moves)*EPS, '刀位行程与 UF125 不闭合')
    _require(residual >= -60*EPS*math.fsum(1/m['feed_mm_min'] for m in moves if m['feed_mm_min']),
             '定进给时间已超过 UF124，无法闭合')
    return dict(points=len(moves), layer_count=len(levels), levels_part_z_mm=levels,
                by_role={role: by_role(role) for role in dict.fromkeys(m['role'] for m in moves)},
                corner_arcs=arcs, adjacent_straights=linear,
                vertical_down=by_role('outer_down', 'inner_down'), vertical_up=by_role('inner_up', 'outer_up'),
                reduced_horizontal=by_role('line_in', 'corner', 'line_out'),
                reduced_entry=by_role('outer_down', 'inner_down', 'lead_in'),
                feed=feed, rapid=rapid, known_motion=totals,
                contact_unknown_feed_seconds=feed['feed_seconds']-feed['above_stock_feed_seconds'],
                native_seconds=60*uf['124'], native_cutting_seconds=60*uf['142'],
                native_difference_seconds=delta, above_stock_vs_difference_seconds=delta-feed['above_stock_feed_seconds'],
                unresolved_seconds=residual, length_residual_mm=uf['125']-totals['length_mm'],
                inner_motion_hypothesis=inner, outer_vertical_hypothesis=outer,
                cutting_length_residual_mm=uf['143']-inner['length_mm'],
                cutting_time_residual_seconds=60*uf['142']-inner['feed_seconds'],
                imported_cut_length_mm=proof['cut_length'],
                air_cutting_seconds=None, rapid_seconds=None, machine_cycle_seconds=None,
                unproven_counts=dict(Counter(reason for m in moves for reason in m['unproven'])))


def verify(root, *, name=_DEFAULT, expected_sha256=None):
    result = dict(operation=name, production_release=False, simulation_only=True,
                  parameter_change_authorized=False, material_contact_verified=False,
                  scope='offline_corner_motion_only')
    try:
        root = Path(root).resolve()
        _require(isinstance(name, str) and re.fullmatch('REST_CORNER_[0-9]+', name), '无效的清根工序标识')
        hashes = {}
        folder, docs, batch, resources = _docs(root, hashes)
        ctx = _binding(docs, batch, resources, name)
        first, lines, proof = _path(folder, docs, name, ctx['row'], hashes)
        moves = _parse(first, lines, ctx)
        motion = docs['stages']['cleanup']['motion']['operations'][name]
        _require(motion['points'] == len(moves) == proof['motions']
                 and motion['axis'] == [0., 0., 1.] and motion['clear'] is True, '清根运动计数或方向不符')
        _measure(min(m['end_part_z_mm'] for m in moves), motion['clsf_tip_min_mm'], '最低刀位')
        levels = _classify(moves, ctx)
        summary = _summary(ctx, moves, levels, proof)
        digest = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
        if expected_sha256 is not None:
            _require(expected_sha256 == digest, '指定证据摘要不符', 'digest_mismatch')
        result.update(state='review_required', evidence_sha256=digest, hashes=hashes,
                      case=batch['suite'][0]['key'], part_sha256=batch['input']['part_sha256'],
                      clsf='cleanup.cls', first_line=first, last_line=first+len(lines)-1,
                      origin_mm=ctx['origin'], initial_top_mm=ctx['stock_z'], tool=ctx['row']['tool_id'],
                      diameter_mm=ctx['diameter'], wall_radius_mm=ctx['wall_radius_mm'],
                      center_radius_mm=ctx['center_radius_mm'], nominal_base_mm_min=ctx['base_mm_min'],
                      center_feed_mm_min=ctx['center_mm_min'], configured_approach_mm_min=ctx['approach_mm_min'],
                      native_feeds=ctx['feeds'], native_metrics=ctx['metrics'], native_flags=ctx['flags'],
                      configured_rpm=ctx['row']['rpm'], spindle_word_verified=False, summary=summary, segments=moves,
                      findings=['center_feed_on_tangent_straights', 'air_cutting_time_not_measured',
                                'rapid_time_unproven', 'contact_and_machine_time_unproven'])
        if ctx['row']['approach_feed'] < ctx['approach_mm_min']:
            result['findings'].append('reduction_also_limits_entry')
    except trial.Issue as exc:
        result.update(state=exc.state, reason=str(exc)[:320])
    except (OSError, ValueError, KeyError, TypeError, IndexError, ArithmeticError, AttributeError, RecursionError) as exc:
        result.update(state='invalid', reason=type(exc).__name__ + ' · ' + str(exc)[:320])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, help='original single case NX batch root')
    parser.add_argument('--operation', default=_DEFAULT)
    parser.add_argument('--expected-sha256')
    parser.add_argument('--summary', action='store_true', help='omit the individual GOTO ledger')
    args = parser.parse_args(argv)
    result = verify(args.root, name=args.operation, expected_sha256=args.expected_sha256)
    if args.summary:
        result.pop('segments', None)
    print(json.dumps(result, allow_nan=False, ensure_ascii=True, sort_keys=True))
    return 1 if result['state'] == 'review_required' else 2


if __name__ == '__main__':
    sys.exit(main())
