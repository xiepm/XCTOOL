"""Read-only open-pocket tangent ledger. GOTO geometry cannot attest physical cutting."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import sys

import verify_corner_witness as motion
from verify_trial_parameters import _measure, _require, _same, _unique_index
import WorkbenchProcessLimits as limits


SLOTS = {11: 'Engage', 12: 'Retract', 13: 'Approach', 14: 'Departure',
         17: 'Cut', 18: 'First Cut', 19: 'Stepover'}


def _native(op):
    fields = {f['id']: f for f in op['native']}
    _require(len(fields) == len(op['native']), '重复原生参数')
    return fields


def _bind_records(docs):
    state = docs['stages']
    ops = _unique_index(docs['parameters']['operations'], 'id', '执行')
    tools = _unique_index(state['tools'], 'name', '刀具')
    planned = _unique_index([i['record'] for i in docs['prepath']['items']], 'name', '算前')
    _same(list(ops), state['operations'], '执行顺序')
    _same(list(planned), list(ops), '算前顺序')
    for name, op in ops.items():
        row = op['record']
        tool = tools[row['tool']]
        _require(row['name'] == name and row['tool_id'] == tool['source_id']
                 and row['source_name'] == tool['source_name'], '刀具来源不符 ' + name)
        for k in ('tool', 'tool_id', 'source_name', 'kind', 'flutes'):
            _same(planned[name][k], row[k], name + ' ' + k)
        for k in ('d', 'radius', 'fl', 'length', 'feed', 'rpm', 'tolerance', 'in_tolerance', 'out_tolerance'):
            _measure(planned[name][k], row[k], name + ' ' + k)
        _require(row['kind'] == 'flat' and row['radius'] == 0 and 0 < row['fl'] <= row['length']
                 and row['d'] > 0 and row['tolerance'] == row['in_tolerance'] == row['out_tolerance'] > 0,
                 '只支持公差一致的平底刀')
    return ops


def _check_tool_changes(docs, ops, blocks):
    tools = _unique_index(docs['stages']['tools'], 'name', '换刀')
    active = None
    for name, op in ops.items():
        row, block = op['record'], blocks[name]
        params = tools[row['tool']]['parameters']
        number, register = params['TlNumberBuilder'], params['TlAdjRegBuilder']
        _require(all(type(x) is int and x > 0 for x in (number, register)), '刀号或调整号异常')
        expected = 'LOAD/TOOL,%d,ADJUST,%d' % (number, register)
        changes = [w for w in block if w.startswith('LOAD/')]
        first = next((i for i, w in enumerate(block) if w.startswith('GOTO/')), -1)
        _require((changes == [expected] and block.index(expected) < first)
                 or (not changes and active == row['tool_id']), '换刀记录或刀具继承不符 ' + name)
        for word in block:
            if word.startswith('CUTCOM/LEFT,'):
                _same(word, 'CUTCOM/LEFT,%d,XYPLAN' % register, '刀补寄存器')
        active = row['tool_id']


def _drive(event, key, raw):
    """CSV -1 preserves that operation's prior value. It does not set UF inheritance."""
    prior = event['prior'][key]
    _require(limits.finite_number(prior) and prior > 0, '缺原有值 ' + key)
    writes = event['writes']
    if raw == '-1' or raw is None:  # None only for a derived finish with no CSV row
        _require(key not in writes, '保留原值时出现写入 ' + key)
        target = prior
    else:
        _require(isinstance(raw, str) and re.fullmatch(r'\d+(?:\.\d+)?', raw), '原表数值无效 ' + key)
        target = motion.trial._finite(raw)
        _require(target > 0, '非正驱动 ' + key)
        _measure(writes.get(key), target, '原表写入 ' + key)
    _measure(event['actual'][key], target, '生效值 ' + key)
    return dict(raw=raw, prior=prior, written=key in writes, effective=target)


def _source(docs, ops, blocks):
    state = docs['stages']
    events = state['csv_frame']['steps']
    finish, corner = state['auxiliary'][-2:]
    item = _unique_index(docs['plan']['process_lookup']['items'], 'feature_id', '特征')[corner['feature']]
    source = item['source']
    _same([e['source'] for e in events], item['stages'], '原表阶段行')
    _same(state['original_operations'], [state['operations'][0]]+[e['name'] for e in events], '原表工序')
    _same(state['original_operations']+[e['name'] for e in state['auxiliary']], list(ops), '派生顺序')
    _require(len(events) == 3 and corner['after_finish'] == finish['name'] and corner['retained'] is True
             and corner['tool'] == ops[corner['name']]['record']['tool_id']
             and len({e['source']['line'] for e in events}) == len(events)
             and finish['derived_from'] == events[-1]['name'] and finish['tool'] == events[-1]['tool']
             and finish['actual']['area'] == corner['face_tags'] and finish['tool'] != corner['tool']
             and 'source' not in finish and 'source' not in corner, '清根、精修或父链异常')
    for k in ('side_stock', 'floor_stock', 'bottom_offset'):
        _measure(finish['actual'][k], 0, '精修 ' + k)
    history = []
    for e in events+[finish]:
        name = e['name']
        row, fields = ops[name]['record'], _native(ops[name])
        _require(e['retained'] is True and e['feature'] == item['feature_id'] and e['tool'] == row['tool_id'],
                 '源工序刀具或特征不符 ' + name)
        src = None if e is finish else e['source']
        f = dict(cut_feed=None, spindle_rpm=None)
        if src is not None:
            f = src['parameter_source']
            _require(src['csv_sha256'] == source['sha256'] and re.fullmatch('[0-9a-f]{64}', src['row_sha256'])
                     and src['tool'] == f['tool_name'] == row['source_name'] and src['template'] == f['template']
                     and f['cut_feed'] is not None and f['spindle_rpm'] is not None, '原表或刀具不一致')
        feed = _drive(e, 'cut_feed', f['cut_feed'])
        rpm = _drive(e, 'spindle_rpm', f['spindle_rpm'])
        _measure(feed['effective'], row['feed'], name+' 进给')
        _measure(rpm['effective'], row['rpm'], name+' 转速')
        rate, speed = fields[17], fields[4005]
        _require(rate['type'] == 4 and rate['name'] == 'Feed Cut' and rate['value'][1] == 'mm/min'
                 and speed['type'] == 6 and speed['name'] == 'Spindle RPM'
                 and rate['inherited'] is speed['inherited'] is False, '原表槽位、模式或单位漂移')
        _measure(rate['value'][0], row['feed'], name+' UF17')
        _measure(speed['value'], row['rpm'], name+' UF4005')
        words = [w for w in blocks[name] if w.startswith('FEDRAT/')]
        _require(words and words[0].startswith('FEDRAT/MMPM,'), '原表刀位缺进给模式')
        for word in words:
            value, = motion._numbers(word[7:].removeprefix('MMPM,'))
            _measure(value, row['feed'], name+' 归档刀位进给')
        history.append(dict(operation=name, source_line=src['line'] if src else None,
                            row_sha256=src['row_sha256'] if src else None, template=src['template'] if src else None,
                            tool_id=row['tool_id'], tool=row['source_name'], diameter_mm=row['d'],
                            feed_mm_min=feed, spindle_rpm=rpm, clsf_feed_words=words))
    return dict(csv_sha256=source['sha256'], match_line=source['line'], feature=item['feature_id'],
                history=history, corner_source='global_config_with_internal_arc_factor',
                copied_parent_feed=False, feature_limits=item['limits'])


def _process(docs, report, op):
    row, fields = op['record'], _native(op)
    slots = {}
    for k, name in SLOTS.items():
        _same(fields[k]['name'], 'Feed '+name, '进给槽名 UF%d' % k)
        _same(fields[k]['value'], report['native_feeds'][str(k)], '槽值 UF%d' % k)
        slots[str(k)] = dict(name=name, mm_min=fields[k]['value'][0], inherited=fields[k]['inherited'])
    for k, name in ((4000, 'Part Material'), (4001, 'Tool Material')):
        _require(fields[k]['type'] == 9 and fields[k]['name'] == name, '材质引用类型异常')
    _require(row['collision_check'] is row['ipw_check'] is True and type(row['flutes']) is int
             and row['flutes'] > 0 and row['rpm'] > 0 and fields[230]['value'] == 0,
             '进给计算、刀补或原始检查状态不完整')
    assessment = limits.assess(row)
    _require(not assessment['errors'] and not row['material'] and not docs['plan']['process_lookup']['context']
             and assessment['recommendation'] is op['assessment']['recommendation'] is None,
             '材料或目录依据变化，需单独核验适用条件')
    for key, uf in (('fz_mm_tooth', 4004), ('vc_m_min', 4003)):
        _measure(assessment['derived'][key], op['assessment']['derived'][key], '名义量 ' + key)
        _measure(fields[uf]['value'], assessment['derived'][key], '储存量 UF%d' % uf)
    tool = _unique_index(docs['stages']['tools'], 'name', '刀具')[row['tool']]
    ratio = report['center_radius_mm']/report['wall_radius_mm']
    base = report['nominal_base_mm_min']
    _measure(row['feed'], math.floor(100*(base*ratio))/100, '圆弧折减')
    _measure(row['approach_feed'], min(report['configured_approach_mm_min'], row['feed']/2), '进刀连带折减')
    # Sandvik's finishing application note is a conditional comparison only.
    # The generator uses a rough strategy and no catalogue product is identified.
    screen = dict(source='https://www.sandvik.coromant.com/en-us/knowledge/milling/milling-inside-corners',
                  finishing_reference_d_mm=1.5*report['wall_radius_mm'], applicability_verified=False,
                  diameter_minus_reference_mm=row['d']-1.5*report['wall_radius_mm'])
    return dict(slots=slots, flags=report['native_flags'], base_mm_min=base, center_ratio=ratio,
                geometry_screen=screen, save_contact_display=fields[83]['value'],
                wall_radius_mm=report['wall_radius_mm'], center_radius_mm=report['center_radius_mm'],
                unrounded_mm_min=base*ratio, configured_rpm=row['rpm'], spindle_word_verified=False,
                tool_id=row['tool_id'], tool=row['source_name'], diameter_mm=row['d'], flutes=row['flutes'],
                holder_verified=tool['holder_verified'], nominal_fz_mm_tooth=assessment['derived']['fz_mm_tooth'],
                nominal_vc_m_min=assessment['derived']['vc_m_min'], actual_chip_thickness_mm=None,
                d_over_wall_radius=row['d']/report['wall_radius_mm'], strategy='rough',
                material_tags_only={str(k): fields[k]['value'] for k in (4000, 4001)},
                work_material_grade=None, tool_grade=None, recommendation=None,
                catalog_review=assessment['review'], recorded_review=op['assessment']['review'])


def _snapshots(state, tags):
    # Only compare aggregate probe counts. No access to a mesh or invented after-finish IPW.
    out = []
    for stage, order in (('original', state['original_operations']), ('cleanup', state['operations'])):
        data = state[stage]
        residual = data['residual']
        _require(data['operations'] == len(order) and data['status'] == 'MESH_GENERATED'
                 and residual['boundary_or_nonmanifold_edges'] == 0, '阶段采样不完整')
        counts = {}
        for tag in tags:
            f = residual['faces'][str(tag)]
            _require(type(f['count']) is int and f['count'] > 0 and not f['missing']
                     and all(type(i) is int and 0 <= i < f['count'] for i in f['stock'])
                     and len(set(f['stock'])) == len(f['stock']), '采样序号或缺失状态异常')
            counts[str(tag)] = dict(tested=f['count'], stock=len(f['stock']))
        out.append(dict(after=order[-1], operations=len(order), offset_mm=residual['offset_mm'],
                        quality_pass=residual['quality_pass'], method=residual['method'],
                        corner_probes=counts, mesh_sha256=residual['mesh_sha256']))
    _measure(out[0]['offset_mm'], out[1]['offset_mm'], '取样偏移')
    return out


def _envelope(a, b, row, center=None, radius=None, *, quarter=False):
    """Upper cover of a nominal sweep, infinite above its lowest tip.

    Earlier operations use a whole disk even for a partial arc or helix.
    Only the independently classified planar R9 quarter arcs use sectors.
    Overlap with any cover cannot establish that metal was removed.
    """
    pad = row['tolerance'] + motion.EPS
    r = row['d']/2 + pad
    lo = min(a[2], b[2])-pad
    if center is not None:
        ends = [math.dist(q[:2], center) for q in (a, b)]
        _require(radius > motion.EPS and all(abs(e-radius) <= motion.EPS for e in ends), '前序圆弧半径不符')
        if quarter:
            x, y = a[0]-center[0], a[1]-center[1]
            u, v = b[0]-center[0], b[1]-center[1]
            angle = math.atan2(x*v-y*u, x*u+y*v)
            _require(a[2] == b[2] and angle > 0 and abs(angle-math.pi/2)*radius <= motion.EPS,
                     '非已核实的平面四分之一圆')
            return a[:2], b[:2], lo, r, center, radius
        return center, center, lo, r+max(radius, *ends), None, None
    return a[:2], b[:2], lo, r, None, None


def _prior(words, row, origin, top, meta, cutcom):
    """Accept only archived fixed-axis GOTO pairs with a declared metric frame."""
    _require(meta['axis'] == [0., 0., 1.] and meta['clear'] is True and meta['refixture'] is False,
             '前序轴向、装夹或运动检查不符')
    _require(words[1].startswith('TLDATA/MILL,') and words[2].startswith('MSYS/'), '缺前序刀位头')
    _same(motion._numbers(words[1][12:]), [row['d'], 0., row['length'], 0., 0.], '前序刀位刀径')
    axes = motion._numbers(words[2][5:])
    _require(len(axes) == 9 and axes[3:] == [1., 0., 0., 0., 1., 0.]
             and math.dist(axes[:3], origin) <= motion.EPS, '前序坐标不符')
    modes = [w for w in words if w.startswith('CUTCOM/')]
    if modes:
        _require(len(modes) == 2 and re.fullmatch('CUTCOM/LEFT,[0-9]+,XYPLAN', modes[0])
                 and modes[1] == 'CUTCOM/OFF' and meta['nominal_centerline'] is True
                 and meta['controller_compensation_verified'] is False, '刀补模型变化')
        _measure(meta['virtual_wear_mm'], 0, '名义刀补')
    _same(cutcom, int(bool(modes)), '前序 UF230')
    spans = []
    prev = circle = None
    for word in words[3:-1]:
        if word.startswith(('PAINT/', '$$')):
            continue
        if circle is not None:
            _require(word.startswith('GOTO/'), '前序圆弧缺终点')
        if word.startswith('CIRCLE/'):
            raw, repeat, count = word[7:].partition(',TIMES,')
            circle = motion._numbers(raw)
            _require(prev and (not repeat or re.fullmatch('[1-9][0-9]*', count))
                     and len(circle) == 11 and circle[3:5] == [0., 0.] and abs(circle[5]) == 1.
                     and circle[7:] == [2*row['tolerance'], .5, row['d'], 0.], '不支持的前序圆弧')
        elif word.startswith('GOTO/'):
            xyz = motion._numbers(word[5:])
            _require(len(xyz) == 6 and xyz[3:] == [0., 0., 1.] or prev is not None and len(xyz) == 3,
                     '前序刀轴或坐标维数错误')
            point = xyz[:3]
            if prev is None:
                _require(point[2] > top, '前序起点未证')
            elif circle is not None:
                _measure(circle[2], point[2], '前序圆弧终高')
                spans.append(_envelope(prev, point, row, circle[:2], circle[6]))
            else:
                spans.append(_envelope(prev, point, row))
            prev, circle = point, None
        else:
            _require(word == 'RAPID' or word.startswith(('LOAD/TOOL,', 'FEDRAT/', 'CUTCOM/')),
                     '未知前序运动 ' + word[:48])
    _require(spans and circle is None and len(spans)+1 == meta['points'] and prev[2] > top,
             '前序终点、圆弧或点数不符')
    return spans


def _separation(p, span):
    """Strictly positive iff p is outside the (closed) padded sweep cover."""
    a, b, z, radius, center, arc_r = span
    if center is not None:
        # A point's radial projection is on this short CCW arc only between
        # the two bounding rays. Otherwise the nearest point is an endpoint.
        x, y = p[0]-center[0], p[1]-center[1]
        left = (a[0]-center[0])*y - (a[1]-center[1])*x
        right = x*(b[1]-center[1]) - y*(b[0]-center[0])
        distance = (abs(math.hypot(x, y)-arc_r) if left >= 0 and right >= 0
                    else min(math.dist(p[:2], a), math.dist(p[:2], b)))
        return max(z-p[2], distance-radius)
    dx, dy = b[0]-a[0], b[1]-a[1]
    norm2 = dx*dx + dy*dy
    x, y = p[0]-a[0], p[1]-a[1]
    scale = max(0., min(1., (x*dx+y*dy)/norm2)) if norm2 else 0.
    return max(z-p[2], math.hypot(x-scale*dx, y-scale*dy)-radius)


def _sample(line, arc, high, blank, row, prior):
    """Seek one point inside the current sweep but outside every prior cover.

    Sample fractions select test points only. The proof uses positive margins
    after padding. A miss is inconclusive, including when an arc disk occludes p.
    """
    a, b = line['start_mcs'], line['end_mcs']
    joint = arc['start_mcs'] if line['role'] == 'line_in' else arc['end_mcs']
    axis = [(u-c)/arc['radius_mm'] for u, c in zip(joint, arc['center_xy'])]
    z = (a[2]+high)/2
    r, pad = row['d']/2, row['tolerance']+motion.EPS
    for fraction in (.5, .75, .25):
        xy = [x+fraction*(y-x) for x, y in zip(a[:2], b[:2])]
        for scale in (.98, .96, .99):
            p = [x+v*r*scale for x, v in zip(xy, axis)]+[z]
            margin = min(r-math.dist(xy, p[:2])-pad, z-a[2]-pad, a[2]+row['fl']-z-pad,
                         *(min(x-blank[j], blank[j+3]-x)-motion.EPS for j, x in enumerate(p)))
            for span in prior:
                if margin <= 0:
                    break
                margin = min(margin, _separation(p, span))
            if margin > 0:
                return dict(point_mcs_mm=p, center_fraction=fraction, margin_mm=margin,
                            earlier_spans=len(prior), physical_contact_verified=False)
    return None


def _contact(m, top):
    """Use R9's initial-stock clipping only. No IPW clearance inference."""
    length, air = m['length_mm'], m['above_stock_mm']
    if length is None:
        return 'unknown'
    _require(0 <= air <= length and length > 0, '初始毛坯分段长度异常')
    if air == length and min(m['start_mcs'][2], m['end_mcs'][2]) > top:
        return 'known_air'
    return 'partial_air_unknown' if air > 0 else 'unknown'


def _ledger(report, docs, ops, blocks, process):
    origin = report['origin_mm']
    cfg = docs['plan']['config']
    bounds = cfg['setup_binding']['blank']['bounds']
    _require(len(bounds) == 6 and all(limits.finite_number(x) for x in bounds)
             and all(a < b for a, b in zip(bounds, bounds[3:])), '初始毛坯边界异常')
    blank = [v-o for v, o in zip(bounds, origin*2)]
    meta = docs['stages']['cleanup']['motion']['operations']
    name = report['operation']
    _require(list(ops)[-1] == name, '清根未位于工序末尾')
    spans, previous = [], {}
    for n, op in ops.items():
        if n == name:
            break
        earlier = _prior(blocks[n], op['record'], origin, blank[5], meta[n], _native(op)[230]['value'])
        previous[n] = len(earlier)
        spans.extend(earlier)
    _require(meta[name]['refixture'] is False, '清根装夹变化')
    row = ops[name]['record']
    top = docs['plan']['analysis']['bounds'][5]
    levels = [top]+report['summary']['levels_part_z_mm']
    moves = report['segments']
    for i, m in enumerate(moves):
        feed = m['feed_mm_min']
        m.update(material_state=_contact(m, blank[5]), actual_machine_time_upper_s=None,
                 compatible_slots=[int(k) for k, slot in process['slots'].items() if slot['mm_min'] == feed],
                 unique_slot_verified=False)
        if feed is not None:
            _require(m['compatible_slots'], '未匹配原生进给')
            _measure(m['feed_seconds'], 60*m['length_mm']/feed, '名义时间')
        if m['role'] in ('line_in', 'line_out'):
            arc = moves[i+(1 if m['role'] == 'line_in' else -1)]
            _require(arc['role'] == 'corner' and arc['pass_index'] == m['pass_index']
                     and arc['command_line'] == m['command_line'] and arc['feed_mm_min'] == feed
                     and m['kind'] == 'straight' and m['radius_mm'] is None, '直线与圆弧未共用同一条进给')
            prior_level = levels[m['layer']-1]-origin[2]
            sample = _sample(m, arc, prior_level, blank, row, spans)
            _require(not sample or m['material_state'] == 'unknown', '名义余料与空气段冲突')
            m.update(arc_goto_line=arc['goto_line'], adjacent_radius_mm=arc['radius_mm'],
                     nominal_stock_sample=sample, whole_line_contact_verified=False,
                     nominal_removable_upper_s=m['feed_seconds'],
                     nominal_gap_to_global_s=m['feed_seconds']-60*m['length_mm']/process['base_mm_min'])
        if m['start_mcs'] is not None:
            spans.append(_envelope(m['start_mcs'], m['end_mcs'], row, m.get('center_xy'), m['radius_mm'],
                                   quarter=m['kind'] == 'arc'))
    focus = [m for m in moves if 'nominal_stock_sample' in m]
    samples = [m['nominal_stock_sample'] for m in focus if m['nominal_stock_sample']]
    summary = report['summary']
    _same(len(focus), summary['adjacent_straights']['count'], '相切段覆盖')
    _require(len(focus) == 2*len(set(m['command_line'] for m in focus)), '共用进给组数不符')
    return dict(previous_spans=previous, motion_counts=dict(Counter(m['material_state'] for m in moves)),
                tangents=len(focus), tangent_counts=dict(Counter(m['material_state'] for m in focus)),
                tangent_mm=summary['adjacent_straights']['length_mm'],
                nominal_stock_hits=len(samples), inconclusive_samples=len(focus)-len(samples),
                min_sample_margin_mm=min((v['margin_mm'] for v in samples), default=None),
                observation_basis='archived_toolpath_only',
                tangent_nominal_upper_s=math.fsum(m['nominal_removable_upper_s'] for m in focus),
                tangent_nominal_gap_to_global_s=math.fsum(m['nominal_gap_to_global_s'] for m in focus),
                known_above_blank_feed_s=summary['feed']['above_stock_feed_seconds'],
                unknown_contact_feed_s=summary['contact_unknown_feed_seconds'],
                confirmed_contact_segments=0, measured_contact_seconds=None,
                actual_machine_time_upper_s=None, after_finish_ipw_verified=False)


def verify(root, *, expected_sha256=None):
    result = dict(scope='offline_open_corner_diagnostic', production_release=False,
                  simulation_only=True, parameter_change_authorized=False, material_contact_verified=False)
    try:
        root = Path(root).resolve()
        report = motion.verify(root, expected_sha256=expected_sha256)
        if report['state'] != 'review_required':
            return dict(result, state=report['state'], reason=report['reason'])
        hashes = {}
        folder, docs, _, _ = motion._docs(root, hashes)
        raw = motion._file(folder/'cleanup.cls', hashes, 'cleanup.cls', report['hashes']['cleanup.cls'])
        _require(all(report['hashes'][k] == v for k, v in hashes.items()),
                 '轨迹和来源不是同一快照', 'digest_mismatch')
        ops = _bind_records(docs)
        text = raw.decode('gb18030')
        blocks = {n: motion._block(text, list(ops), n, op['record']['tool'])[1] for n, op in ops.items()}
        _check_tool_changes(docs, ops, blocks)
        source = _source(docs, ops, blocks)
        process = _process(docs, report, ops[report['operation']])
        snapshots = _snapshots(docs['stages'], sorted({m['corner_tag'] for m in report['segments']}))
        summary = _ledger(report, docs, ops, blocks, process)
        result.update(state='review_required', case=report['case'], operation=report['operation'],
                      evidence_sha256=report['evidence_sha256'], clsf_sha256=hashes['cleanup.cls'],
                      source=source, process=process, snapshots=snapshots, summary=summary,
                      native_metrics=report['native_metrics'], findings=report['findings'],
                      assumptions=['solid_auto_block', 'recorded_fixed_axis_pairs_only', 'ideal_flat_tools',
                                   'zero_virtual_wear_only', 'positive_sample_not_whole_segment',
                                   'no_ipw_after_finish_or_measured_contact', 'constant_programmed_feed_only'],
                      holds=['work_and_tool_grades', 'effective_edges_and_engagement', 'holder_and_overhang',
                             'coolant_and_chip_evacuation', 'controller_and_machine_limits', 'per_move_stock'],
                      segments=report['segments'])
    except motion.trial.Issue as exc:
        result.update(state=exc.state, reason=str(exc)[:320])
    except (OSError, ValueError, KeyError, TypeError, IndexError, ArithmeticError, AttributeError, RecursionError) as exc:
        result.update(state='invalid', reason=type(exc).__name__+' · '+str(exc)[:320])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--expected-sha256', help='pinned R9 evidence digest')
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--summary', action='store_true')
    view.add_argument('--tangents', action='store_true')
    args = parser.parse_args(argv)
    result = verify(args.root, expected_sha256=args.expected_sha256)
    if args.summary:
        result.pop('segments', None)
    elif args.tangents and 'segments' in result:
        result['segments'] = [m for m in result['segments'] if m['role'] in ('line_in', 'line_out')]
    print(json.dumps(result, allow_nan=False, ensure_ascii=True, sort_keys=True))
    return 1 if result['state'] == 'review_required' else 2


if __name__ == '__main__':
    sys.exit(main())
