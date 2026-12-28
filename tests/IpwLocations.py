"""Read-only location diagnostics for NxIndexedNameReopen. Never read native meshes.

The exact multiset comparison and the closest programmed feed observations are
independent. Neither changes a flag, a grid, a tolerance or an acceptance result.
"""
from collections import Counter
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import re


_FIELDS = {
    'odd_nonzero_edges': 'odd_examples_mm',
    'boundary_edges': 'boundary_examples_mm',
    'nonmanifold_edges': 'nonmanifold_examples_mm',
    'winding_conflicts': 'winding_examples_mm',
    'repeated_vertices': 'repeated_examples_mm',
    'collinear_triangles': 'collinear_examples_mm',
}


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _small(path, *, witness=False):
    p = Path(path)
    _check((p.suffix == '.json' and p.name.lower() != 'final_ipw.json') if witness
           else p.name == 'report.json', '只允许小回执')
    _check(p.stat().st_size <= 2*1024*1024, '回执过大，拒绝整读')
    result = json.loads(p.read_bytes())
    _check(isinstance(result, dict), '回执格式无效')
    return result


def _point(p):
    _check(isinstance(p,list) and len(p) == 3 and all(
        type(v) in (int,float) and math.isfinite(v) for v in p), '位置坐标无效')
    return tuple(p)


def _observations(row, witness=None):
    raw = row.get('raw_topology') or {}
    mesh = row['mesh']
    _check(not raw or raw['triangles'] == mesh['triangles'], '拓扑片数不符')
    if witness is not None:
        _check(not raw and witness.get('production_release') is False
               and witness['mesh'] == mesh['file_sha256'] and witness['triangles'] == mesh['triangles'],
               '外部位置见证与网格不符或已有原始实测')
        # An old witness binds its own odd edge list only. Never infer another
        # class of defect from that list, or turn VTK lines into locations.
        raw = dict(odd_examples_mm=witness['odd_edges'],
                   repeated_vertices=witness.get('collapsed_repeated_vertices'))
    results = {}
    seen_triangles = set()
    for kind, field in _FIELDS.items():
        n = raw.get(kind)
        values = raw.get(field, [])
        _check(isinstance(values,list) and len(values) <= 24 and (
            (n is None and (not values or witness is not None))
            or type(n) is int and n >= len(values)), '原始异常总数与位置样例不符')
        records = Counter()
        for sample in values:
            triangle = kind in ('repeated_vertices','collinear_triangles')
            if triangle:
                i = sample['triangle']
                _check(type(i) is int and 1 <= i <= mesh['triangles'] and i not in seen_triangles,
                       '异常三角片序号无效')
                seen_triangles.add(i)
                points = sample['points']
            elif kind == 'nonmanifold_edges':
                f,r = sample['forward'],sample['reverse']
                _check(type(f) is type(r) is int and min(f,r) >= 0 and f+r > 2, '非流形边关联次数无效')
                points = sample['points']
            else:
                points = sample
            _check(isinstance(points,list) and len(points) == (3 if triangle else 2), '样例端点数量无效')
            key = tuple(sorted(map(_point,points)))
            if triangle:
                _check((len(set(key)) < 3) == (kind == 'repeated_vertices'), '退化三角片类型不符')
                if kind == 'collinear_triangles':
                    u,v,w = [tuple(map(Fraction,p)) for p in key]
                    axis = next(i for i in range(3) if u[i] != w[i])
                    t = (v[axis]-u[axis])/(w[axis]-u[axis])
                    _check(0 < t < 1 and all(b-a == t*(c-a) for a,b,c in zip(u,v,w)),
                           '三角片样例并不严格共线')
            else:
                _check(key[0] != key[1] and key not in records, '零长或重复的异常边样例')
            records[key] += 1
        results[kind] = (n,records)
    return results


def _frame(report):
    if 'ipw_frame' not in report:
        return 'legacy_unconfirmed'
    required = dict(basis='work_part_absolute',units='mm',part_sha256=report['source_sha256'])
    _check(report['ipw_frame'] == required, 'IPW 坐标系、单位或工件不符')
    return 'work_part_absolute_mm'


def _summary(report, name):
    row = report['density'][name]
    return dict(profile=name, request=row['profile']['ipw'], source_sha256=report['source_sha256'],
                mesh_sha256=row['mesh']['file_sha256'], cls_sha256=row['cls_sha256'],
                frame=_frame(report), order=report.get('density_order'),
                checkpoint_timing=report.get('checkpoint_timing'),
                regenerated=report['regenerate_requested'], source_passed=report['passed'],
                flags=row['flags'], vtk_edges=[p['boundary_or_nonmanifold_edges'] for p in row['probes']])


def _complete(row):
    prefs = row.get('preferences') or {}
    read = prefs.get('native_readback') or {}
    ipw = row['profile']['ipw']
    reset = row.get('cache_reset') or {}
    return (type(ipw.get('needle_count')) is int and ipw['needle_count'] > 0
            and type(ipw.get('model_refinement')) is bool
            and type(ipw.get('chordal_tolerance_mm')) in (int,float)
            and 0 < ipw['chordal_tolerance_mm'] < math.inf
            and prefs.get('profile') == ipw and prefs.get('restored') is True
            and read.get('IpwToleranceMode') == '1' and read.get('VisualizeAnimationAccuracy') == '0'
            and all(read.get('IpwNeedleCount'+k) == str(ipw['needle_count']) for k in ('Coarse','Medium','Fine'))
            and read.get('VisualizeIpwModelRefinement') == str(ipw['model_refinement'])
            and float(read.get('VisualizeChordalTolerance','nan')) == ipw['chordal_tolerance_mm']
            and reset.get('status') == 'CLEARED' and reset.get('paths_unchanged') is True
            and reset.get('api') == 'NXOpen.CAM.CAMSetup.Delete3dWorkpieces'
            and row.get('checkpoint_removed') is True and 'duplicate_of' not in row
            and bool(re.fullmatch('[a-f0-9]{64}',row.get('triangle_multiset_sha256',''))))


def _compare(a,b,first,second):
    left,right = _summary(a,first),_summary(b,second)
    x,y = a['density'][first],b['density'][second]
    reasons = []
    if left['frame'] != right['frame'] or left['frame'] == 'legacy_unconfirmed':
        reasons.append('frame_unconfirmed')
    if x['profile'] != y['profile']:
        reasons.append('different_profile')
    if (left['order'] != list(a['density']) or right['order'] != list(b['density'])
            or left['order'] != right['order'] or first != second):
        reasons.append('order_changed_or_unknown')
    else:
        # A warm profile is comparable only if its whole prefix is accounted for.
        for key in left['order'][:left['order'].index(first)]:
            u,v = a['density'][key],b['density'][key]
            if (u['profile'] != v['profile'] or not _complete(u) or not _complete(v)
                    or u.get('lifecycle') != x.get('lifecycle') or v.get('lifecycle') != y.get('lifecycle')):
                reasons.append('prior_replay_changed_or_unknown')
                break
    if not left['checkpoint_timing'] or left['checkpoint_timing'] != right['checkpoint_timing']:
        reasons.append('checkpoint_changed_or_unknown')
    if not all(_complete(row) and (name == 'repeat' or row.get('same_as_saved') == [])
               for name,row in ((first,x),(second,y))):
        reasons.append('replay_incomplete_or_reused')
    same_export = any(x['mesh'][k].lower() == y['mesh'][k].lower()
                      for k in ('file_sha256','triangle_sha256'))
    same_faces = None
    if all(row.get('triangle_multiset_sha256') for row in (x,y)):
        same_faces = x['triangle_multiset_sha256'].lower() == y['triangle_multiset_sha256'].lower()
        _check(not same_export or same_faces, '同一网格与无序三角片摘要冲突')
    before,after = _observations(x),_observations(y)
    diff = {}
    for kind in _FIELDS:
        count_a, ca = before[kind]
        count_b, cb = after[kind]
        complete = count_a == ca.total() and count_b == cb.total()
        item = diff[kind] = dict(count_a=count_a,count_b=count_b,shown_a=ca.total(),shown_b=cb.total(),
                                status='pending', repeated=None, only_a=None, only_b=None)
        if 'frame_unconfirmed' in reasons:
            continue
        # Winding alone can differ when vertex order changes.
        identical = same_export or same_faces and kind != 'winding_conflicts'
        if identical and count_a is not None and count_b is not None:
            _check(count_a == count_b and (not complete or ca == cb), '同一原始网格的位置证据冲突')
        item['shared_sample_minimum'] = (ca & cb).total()
        if complete and not reasons:
            item.update(status='complete', repeated=list((ca & cb).elements()),
                        only_a=list((ca-cb).elements()), only_b=list((cb-ca).elements()))
    return dict(a=left,b=right,blockers=reasons,locations=diff,same_ordered_export=same_export,
                same_triangle_multiset=same_faces,
                production_release=False,quality_pass=False,
                scope='Exact coordinates by kind and multiplicity. Only B means new coordinates, not causation.')


def _numbers(text):
    numbers = tuple(map(float,text.split(',')))
    _check(all(map(math.isfinite,numbers)), '刀位存在非有限数')
    return numbers


def _dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def _msys(data):
    # Same MSYS rows and validity checks as WorkbenchP4Motion.inspect_block.
    _check(len(data) == 9, 'MSYS 字段不完整')
    o,u,v = data[:3],data[3:6],data[6:]
    _check(abs(_dot(u,u)-1.) <= 1.e-6 and abs(_dot(v,v)-1.) <= 1.e-6
           and abs(_dot(u,v)) <= 1.e-6, 'MSYS 非正交')
    w = tuple(u[(i+1)%3]*v[(i+2)%3]-v[(i+1)%3]*u[(i+2)%3] for i in range(3))
    axis = (u[2],v[2],w[2])
    return (lambda p: tuple(a+_dot(b,p) for a,b in zip(o,(u,v,w)))), axis


def _paths(path, report):
    """Stream verified fixed-axis CLSF. Each block resets its own modal state."""
    path = Path(path)
    _check(path.suffix.lower() == '.cls' and report['encoding'] in ('gb18030','utf8','utf-8'),
           '需要原始公制 CLSF')
    actual = report['regenerated' if report['regenerate_requested'] else 'reopened']
    order = report['operations']
    stations = [(op,group['id']) for group in report['stations'] for op in group['operations']]
    _check(actual['order'] == [op for op,_ in stations] == order and len(order) == len(set(order))
           and set(actual['checks']) == set(order), '程序与装夹工序范围不同')
    digest = hashlib.sha256()
    block = None
    index = 0
    with path.open('rb') as stream:
        for line_number, data in enumerate(stream,1):
            digest.update(data)
            line = data.decode(report['encoding']).strip()
            if line.startswith('TOOL PATH/'):
                _check(block is None and index < len(order), '刀位工序边界不符')
                op, station = stations[index]
                row = actual['checks'][op]
                _check(row['valid'] is True and line == 'TOOL PATH/'+row['label']+',TOOL,'+row['tool'],
                       '刀位名称或刀具与重开回执不一致')
                index += 1
                block = dict(id=op,ordinal=index,station=station,label=row['label'],builder=row['builder'],
                             tool=row['tool'],linear_feeds=0,arc_feeds=0,rapid_moves=0)
                world = last = None
                rapid = arc = feed = centerline = False
                continue
            _check(block is not None, '工序以外的刀位记录')
            if line.startswith('TLDATA/'):
                _check('diameter_mm' not in block and line.startswith(('TLDATA/DRILL,MILL,','TLDATA/MILL,')),
                       '不支持的刀具数据')
                dimensions = _numbers(line.split('MILL,',1)[1])
                _check(len(dimensions) == 5 and dimensions[0] > 0, '刀位刀径无效')
                block['diameter_mm'] = dimensions[0]
            elif line.startswith('MSYS/'):
                _check(world is None and not centerline, '工序内重复 MSYS')
                block['msys'] = _numbers(line[5:])
                world, block['axis'] = _msys(block['msys'])
            elif line == '$$ centerline data':
                _check(not centerline and world and 'diameter_mm' in block, '工序缺少 MSYS 或刀具')
                centerline = True
            elif line == 'RAPID':
                _check(not rapid and not arc, '重复快移或圆弧未闭合')
                rapid = True
            elif line.startswith('FEDRAT/'):
                value = line[7:]
                if value.startswith('MMPM,'):
                    feed = True
                    value = value[5:]
                _check(feed and not rapid and not arc and math.isfinite(float(value)) and float(value) > 0.,
                       '未确认公制进给')
            elif line.startswith('CIRCLE/'):
                text,marker,turns = line[7:].partition(',TIMES,')
                c = _numbers(text)
                _check(last and feed and not rapid and not arc and len(c) == 11
                       and c[3:6] in ((0.,0.,1.),(0.,0.,-1.)) and c[6] > 0
                       and (not marker or int(turns) > 0), '圆弧数据或轴向不符')
                arc = True
            elif line.startswith('GOTO/'):
                q = _numbers(line[5:])
                _check(centerline and (len(q) == 3 and last is not None or q[3:] == (0.,0.,1.))
                       and (rapid or feed and last), '刀位缺少初始轴向、快移或公制进给')
                point = world(q[:3])
                _check(all(map(math.isfinite,point)), '刀位转换溢出')
                if rapid:
                    block['rapid_moves'] += 1
                else:
                    block['arc_feeds' if arc else 'linear_feeds'] += 1
                    yield block, line_number, last, point, arc
                last,rapid,arc = point,False,False
            elif line == 'END-OF-PATH':
                _check(last and not rapid and not arc and block['linear_feeds']+block['arc_feeds'],
                       '刀位不完整或无可核对的进给')
                block = None
            elif not line.startswith(('PAINT/','LOAD/TOOL,')):
                raise ValueError('未支持的运动指令，保留位置待核 '+line[:32])
    _check(block is None and index == len(order) and digest.hexdigest() == report['inputs']['named.cls'],
           '刀位范围或 SHA-256 不符')


def _nearest(p, a, b, arc):
    if arc:
        # No invented chord, helix pitch or controller interpolation.
        return min((a,b), key=lambda q:math.dist(p,q))
    d = tuple(v-u for u,v in zip(a,b))
    norm = _dot(d,d)
    if norm == 0.:
        return a
    t = _dot(tuple(x-y for x,y in zip(p,a)),d)/norm
    return tuple(x+min(1.,max(0.,t))*v for x,v in zip(a,d))


def _proximity(report, path, points, *, after=None):
    operations = {}
    best = {p:{} for p in points}
    for op,line,a,b,arc in _paths(path,report):
        # Always validate the whole CLSF, but never attribute a prefix finding
        # to motion which has not yet run.
        if after is not None and op['ordinal'] > after:
            continue
        key = op['id']
        operations[key] = op
        for p,choices in best.items():
            q = _nearest(p,a,b,arc)
            distance = math.dist(p,q)
            if key not in choices or distance < choices[key]['distance_mm']:
                axis = op['axis']
                delta = tuple(x-y for x,y in zip(p,q))
                scale = _dot(delta,axis)/_dot(axis,axis)
                radial = math.hypot(*(v-scale*u for v,u in zip(delta,axis)))
                choices[key] = dict(operation=key,line=line,point_mm=q,distance_mm=distance,
                                    axial_mm=scale*math.hypot(*axis), radial_mm=radial,
                                    radial_minus_nominal_radius_mm=radial-op['diameter_mm']/2,
                                    motion='arc_endpoint' if arc else 'linear_feed')
    ranked = []
    for p, choices in best.items():
        nearest = sorted(choices.values(),key=lambda row:row['distance_mm'])
        # Keep all exact ties at the third position. This is a display limit only.
        ranked.append(dict(point_mm=p,candidates=[item for item in nearest
                           if len(nearest) <= 3 or item['distance_mm'] <= nearest[2]['distance_mm']]))
    return dict(operations=operations,observations=ranked,
                scope='Point to programmed feed segments and arc endpoints only. No rapids, arc interiors, cutter sweep or causation.')


def _locate(report, name, cls=None, witness=None):
    summary = _summary(report,name)
    observations = _observations(report['density'][name],witness)
    positions = {}
    points = set()
    for kind,(n,items) in observations.items():
        for key in items:
            points.update(key)
        positions[kind] = dict(total=n,shown=items.total(),complete=n == items.total(),
                               samples=list(items.elements()))
    result = dict(summary=summary,locations=positions,quality_pass=False,production_release=False,
                  position_source='external_witness' if witness else 'report',
                  scope='Diagnostic candidates only. Legacy positions assume native work-part mm; no frame confirmation.')
    result['proximity'] = _proximity(report,cls,sorted(points)) if cls and points else None
    return result


def diagnose(args, compare_density):
    """Use the existing journal checks before processing either report."""
    if args[0] == 'locate-density':
        _check(3 <= len(args) <= 5, 'locate-density REPORT PROFILE [NAMED.cls [EDGE_WITNESS.json]]')
        report = _small(args[1])
        compare_density(report,report,args[2])
        return _locate(report,args[2],args[3] if len(args) > 3 else None,
                       _small(args[4],witness=True) if len(args) == 5 else None)
    _check(args[0] == 'compare-locations' and len(args) in (4,5),
           'compare-locations A/report.json B/report.json PROFILE [PROFILE_B]')
    a,b = map(_small,args[1:3])
    compare_density(a,b,*args[3:])
    return _compare(a,b,args[3],args[-1])
