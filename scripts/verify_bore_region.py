"""Compare a single ordinary blind-bore receipt with its archived coupon descriptors.

Read-only, no NX or IPW. Exit 0 only means that the recorded descriptors could
be compared. It never confirms a material, removed edge, region or tool path.
"""
import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re

import verify_trial_parameters as receipts

_need = receipts._require
_same = receipts._same
_digest = receipts.ncm.digest
_LIMIT = 1024 * 1024


def _raw(path):
    _need(path.is_absolute() and path.resolve() == path and path.is_file()
          and 0 < path.stat().st_size <= _LIMIT, '缺少小回执、路径重定向或文件过大 ' + path.name)
    with path.open('rb') as stream:
        data = stream.read(_LIMIT + 1)
    _need(0 < len(data) <= _LIMIT, '小回执长度异常')
    return data, hashlib.sha256(data).hexdigest()


def _load(root, approval, approval_sha256, catalog, catalog_sha256):
    hashes, docs = {}, {}

    def read(key, path, kind=dict):
        raw, hashes[key] = _raw(path)
        obj = json.loads(raw, object_pairs_hook=receipts._unique,
                         parse_float=receipts._finite, parse_constant=receipts._finite)
        _need(type(obj) is kind, key + ' 顶层类型错误')
        return obj

    ref = read('approval', approval)
    _same(hashes['approval'], approval_sha256, 'R15 认可回执摘要')
    _need(ref['state'] == 'ordinary_history_only' and ref['usable_as_r10_history'] is True
          and ref['production_release'] is False and ref['sync_authorized'] is False,
          '需要 R15 同版普通历史回执')
    key, frozen = ref['key'], ref['frozen']
    _need(re.fullmatch('[a-f0-9]{12}_[0-9]+', key) and re.fullmatch('B[0-9]+', frozen['kit'])
          and root.name.endswith('_' + key) and root.parent.name == 'runs', '批次路径不符')
    home = root.parents[1]
    case = root / 'output' / key
    folder, = (case / 'reports' / 'Current').glob('XC_*')
    for name in receipts._RECEIPTS:
        docs[name] = read(name, folder / (name + '.json'))
    for name in ('input', 'review', 'suite', 'run'):
        docs[name] = read(name, (case if name == 'run' else root) / (name + '.json'),
                          list if name == 'suite' else dict)
    keys = (*receipts._RECEIPTS, 'input', 'review', 'suite', 'run')
    _same(_digest({k: hashes[k] for k in keys}), ref['r10']['evidence_sha256'], '普通批次小回执摘要')
    docs['coverage'] = read('coverage', folder / 'coverage.json')
    for k in ('coverage', 'plan'):
        _same(hashes[k], ref['generated'][k + '_sha256'], k + ' 摘要')
    test, = docs['suite']
    source = ref['source']
    part = Path(source['part'])
    _same(docs['input']['argv'][3:7], [str(home / 'kits' / frozen['kit']), str(part.parent),
                                     str(root / 'suite.json'), str(root / 'output')], '单件运行目录')
    _need(Path(docs['review']['receipt']) == case / 'run.json'
          and Path(docs['run']['saved_path']).parent == case
          and docs['current']['coverage_sha256'] == hashes['coverage'], '普通批次输出路径或覆盖摘要不符')
    _need('bore_feed' not in test and test['key'] == key and part.name == test['part']
          and part.parent.name == 'source' and home in part.parents
          and re.fullmatch(r'XC_[0-9a-f]{16}\.prt', part.name)
          and docs['input']['part'] == source['part']
          and docs['input']['manifest'] == frozen['manifest'], '普通件来源不符')
    meta = read('metadata', part.with_suffix('.json'))
    _same(hashes['metadata'], source['metadata_sha256'], '入库读回摘要')
    _need(meta['part_sha256'] == source['part_sha256'] == docs['input']['part_sha256'],
          '源件与入库摘要不一致')
    raw, hashes['catalog'] = _raw(catalog)
    _same(hashes['catalog'], catalog_sha256, '试件索引摘要')
    index = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True))
    step, hashes['step'] = _raw(catalog.parent / 'coupons' / part.with_suffix('.step').name)
    _same(hashes['step'], meta['step_sha256'], 'STEP 摘要')
    resource = docs['plan']['workbench_binding']['resources']['hole']
    table = Path(resource['path'])
    base = home / 'kits' / frozen['kit'] / 'runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls'
    _need(table.parent == base and table.suffix == '.csv', '原表目录不符')
    raw, hashes['table'] = _raw(table)
    _need(hashes['table'] == resource['sha256'] == ref['r10']['sources']['resources']['hole'],
          '原表摘要不符')
    return ref, docs, meta, index, raw, step, hashes


def _ids(tags):
    _need(type(tags) is list and tags and all(type(t) is int and t > 0 for t in tags)
          and len(set(tags)) == len(tags), '标识缺失、重复或类型错误')
    return set(tags)


def _by_tag(items):
    _ids([v['tag'] for v in items])
    return {v['tag']: v for v in items}


def _incidence(faces):
    return {t: (f['uf_type'], _ids(f['edge_tags'])) for t, f in faces.items()}


def _owners(incidence):
    result = {}
    for face, (_, edges) in incidence.items():
        for edge in edges:
            result.setdefault(edge, set()).add(face)
    return result


def _trace(plan, wall):
    analysis, trace = plan['analysis'], plan['face_trace']
    prep = plan['face_review']['preparation']
    _need(trace['schema'] == 'xc.face_trace/1' and trace['scope'] == 'NX_session'
          and trace['part_tag'] == analysis['part_tag']
          and trace['body_tag'] == analysis['body_tag'] == prep['body_tag'], '优化追踪作用域不符')
    before, after = (_incidence(_by_tag(trace[k])) for k in ('before', 'optimized'))
    _need(prep['changed'] is True and prep['before'] == len(before) and prep['after'] == len(after)
          and _ids(prep['face_tags']) == before.keys() == after.keys()
          and after == _incidence(_by_tag(analysis['faces'])), '优化前后面清单不符')
    diff = sorted(t for t in before if before[t] != after[t])
    a, b = _owners(before), _owners(after)
    _need(diff == [wall] and before[wall][0] == after[wall][0] == 16
          and len(a) == len(b) + 1 and all(a.get(e) == v for e, v in b.items()),
          '变化超出单个孔壁私有边，不能排除共享边或面变化')
    gone, = a.keys() - b.keys()
    _need(a[gone] == {wall}, '消失边并非仅归属孔壁')
    return dict(scope=trace['scope'], part=trace['part_tag'], body=trace['body_tag'],
                changed=diff, faces=[len(before), len(after)], edges=[len(a), len(b)],
                before=sorted(before[wall][1]), after=sorted(after[wall][1]),
                lost_edge=gone, lost_edge_owners=sorted(a[gone]), shared_owner_changes=[],
                lost_edge_curve_recorded=False, tolerance_mm=prep['tolerance_mm'])


def _number(x):
    _need(type(x) in (int, float) and math.isfinite(x), '无效几何数值')
    return x


def _equal(x, y):
    # Roundoff in a derived coordinate only. Cross-session rows compare exactly.
    _need(abs(_number(x) - _number(y)) <= 8 * math.ulp(max(1., abs(x), abs(y))),
          '孔径、深度、圆弧或平面坐标不符')


def _point(point, xyz):
    _need(len(point) == len(xyz) == 3, '点坐标不完整')
    for x, y in zip(point, xyz):
        _equal(x, y)


def _geometry(a, archived):
    """Require one upright blind bore and bijective, tag-free boundary descriptors."""
    _need(a['units'] == 'mm' and a['supported_version'] is True, '单位或 NX 版本不符')
    h, = a['holes']
    seg, = h['segments']
    wall, = h['face_tags']
    floor, = h['bottom_face_tags']
    entry, = h['entry_face_tags']
    _ids([wall, floor, entry])
    _need(h['kind'] == h['termination'] == 'blind' and h['through'] is False and not h['exit_face_tags']
          and seg['face_tag'] == wall, '非单段盲孔')
    faces, edges = _by_tag(a['faces']), _by_tag(a['edges'])
    owners = _owners(_incidence(faces))
    _need(owners.keys() == edges.keys() and all(_ids(e['face_tags']) == owners[t]
          and e['body_tag'] == a['body_tag'] for t, e in edges.items()), '面边双向邻接不符')
    keys = {t: (f['uf_type'], tuple(f['bounds'])) for t, f in faces.items()}
    _need(len(set(keys.values())) == len(faces), '面描述无法一一对应')
    x, y, z = h['center']
    low, r = h['bottom_z'], faces[wall]['radius']
    _need(_number(r) > 0 and z > low, '孔尺寸非正')
    for left, right in ((2*r, seg['diameter']), (z-low, seg['depth']), (z-low, h['depth']),
                        (z, h['entry_z']), (z, seg['top_z']), (low, seg['bottom_z'])):
        _equal(left, right)
    cyl = faces[wall]
    _need(cyl['uf_type'] == 16 and cyl['sense'] == -1 and cyl['direction'] == [0, 0, 1],
          '孔壁面型、内外侧或轴向不符')
    _equal(cyl['uv_bounds'][1] - cyl['uv_bounds'][0], math.tau)
    _point(cyl['bounds'][:3], [x-r, y-r, low])
    _point(cyl['bounds'][3:], [x+r, y+r, z])
    _point(cyl['point'], [x, y, (low+z)/2])
    rings, ends = {}, []
    for role, tag, height in (('floor', floor, low), ('entry', entry, z)):
        plane = faces[tag]
        _need(plane['uf_type'] == 22 and plane['normal'] == plane['direction'] == [0, 0, 1],
              '孔底或入口平面方向不符')
        for q in (plane['point'][2], plane['bounds'][2], plane['bounds'][5]):
            _equal(q, height)
        edge, = [k for k, v in owners.items() if v == {wall, tag}]
        row = edges[edge]
        _need(row['circular'] is True and row['linear'] is False, '缺少上下整圆')
        arc = row['arc_geometry']
        _point(arc['axis'], cyl['direction'])
        _point(arc['center'], [x, y, height])
        _equal(arc['radius'], r)
        _equal(arc['sweep_radians'], math.tau)
        p, q = row['vertices']
        _point(p, q)
        _equal(p[2], height)
        _equal(math.hypot(p[0]-x, p[1]-y), r)
        rings[role] = edge
        ends.append(p)
    _need(faces[floor]['edge_tags'] == [rings['floor']], '孔底存在其他边界')
    private = [k for k, v in owners.items() if len(v) != 2]
    _need(len(private) == int(archived) and set(cyl['edge_tags']) == set(rings.values()) | set(private),
          '额外私有边、共享边或孔壁分割')
    seam = None
    if archived:
        k, = private
        row = edges[k]
        _need(owners[k] == {wall} and row['linear'] is True and row['circular'] is False
              and sorted(row['vertices']) == sorted(ends) and ends[0][:2] == ends[1][:2],
              '入库私有边不满足两整圆之间的轴向直线条件')
        seam = dict(tag=k, vertices=ends)
    # The two UF plane reference points may slide in the same plane. Keep
    # normal, signed plane height, bounds, UV and all sampled points intact.
    face_rows = []
    for t in sorted(keys, key=keys.get):
        f = faces[t]
        _need(f['normal_samples'] and f['attributes_complete'] is True and f['attributes'] == {},
              '面采样缺失或有待复核的面属性')
        data = {k: v for k, v in f.items() if k not in ('tag', 'edge_tags')}
        if t == floor:
            _need(len(f['point']) == 3 and all(math.isfinite(_number(c)) for c in f['point']),
                  '孔底面参考点无效')
            data['point'] = [0., 0., f['point'][2]]
        face_rows.append(data)
    shared = [dict(owners=sorted(keys[v] for v in owners[t]),
                   curve={k: v for k, v in row.items() if k not in ('tag', 'face_tags', 'body_tag')})
              for t, row in edges.items() if t not in private]
    _need(len(set(map(_digest, shared))) == len(shared), '共享边描述不唯一')
    descriptor = dict(units=a['units'], release=a['nx_release'], bounds=a['bounds'],
                      volume=a['native_volume_mm3'], volume_source=a['volume_source'],
                      faces=face_rows, edges=sorted(shared, key=_digest),
                      roles=[keys[t] for t in (wall, floor, entry)],
                      center=h['center'], depth=h['depth'], diameter=seg['diameter'], bottom_z=low)
    return dict(wall=wall, floor=floor, entry=entry, rings=rings, seam_candidate=seam,
                floor_reference=faces[floor]['point'], part=a['part_tag'], body=a['body_tag']), descriptor


def _compare(meta, plan):
    old, before = _geometry(meta['analysis'], True)
    now, after = _geometry(plan['analysis'], False)
    trace = _trace(plan, now['wall'])
    _same(before, after, '去除入库接缝候选后的面、边、邻接、体积与孔描述')
    return dict(archive=old, current=now, trace=trace, descriptor_sha256=_digest(after),
                matched_faces=len(after['faces']), matched_shared_edges=len(after['edges']),
                center=after['center'], depth_mm=after['depth'], diameter_mm=after['diameter'],
                volume_mm3=after['volume'], floor_plane_z=after['bottom_z'],
                interpretation='consistent_with_seam_suppression_only',
                edge_identity_proven=False, same_session_geometry_equivalence_proven=False)


def _step_citation(raw, g):
    """Locate textual citations in the pinned coupon only. No shape reconstruction."""
    text = raw.decode('ascii')
    _need('SI_UNIT(.MILLI.,.METRE.)' in text, 'STEP 单位缺证')
    seam, p, q = _one(re.findall(r"^(#\d+) = SEAM_CURVE\('',#\d+,\((#\d+),(#\d+)\),", text, re.M))
    edge, start, end = _one(re.findall(r"^(#\d+) = EDGE_CURVE\('',(#\d+),(#\d+),"
                                      + seam + r",\.T\.\);", text, re.M))
    vertices = []
    for ref in (start, end):
        point = _one(re.findall('^' + ref + r" = VERTEX_POINT\('',(#\d+)\);", text, re.M))
        xyz = _one(re.findall('^' + point + r" = CARTESIAN_POINT\('',\(([^)]+)\)\);", text, re.M))
        vertices.append([float(v) for v in xyz.split(',')])
    _same(sorted(vertices), sorted(g['archive']['seam_candidate']['vertices']), 'STEP 与入库轴向边端点')
    uses = re.findall(r"^(#\d+) = ORIENTED_EDGE\('',\*,\*," + edge + r",\.([TF])\.\);", text, re.M)
    _need(sorted(v for _, v in uses) == ['F', 'T'] and p != q, 'STEP 接缝缺少正反双向引用')
    loop = _one([n for n, ids in re.findall(r"^(#\d+) = EDGE_LOOP\('',\(([^)]*)\)\);", text, re.M)
                 if all(ids.split(',').count(k) == 1 for k, _ in uses)])
    bound = _one(re.findall(r"^(#\d+) = FACE_BOUND\(''," + loop + r",\.T\.\);", text, re.M))
    face, cylinder = _one(re.findall(r"^(#\d+) = ADVANCED_FACE\('',\(" + bound + r"\),(#\d+),\.F\.\);",
                                     text, re.M))
    radius = _one(re.findall('^' + cylinder + r" = CYLINDRICAL_SURFACE\('',#\d+,([^)]*)\);", text, re.M))
    _equal(float(radius)*2, g['diameter_mm'])
    _need(all(text.count(k + " = PCURVE(''," + cylinder + ",") == 1 for k in (p, q)),
          'STEP 两条参数曲线未同时归属圆柱面')
    return dict(face=face, cylinder=cylinder, seam=seam, edge=edge, loop=loop, oriented_edges=uses,
                pcurves=[p, q], vertices=vertices, scope='archived_STEP_text_only')


def _one(values):
    _need(len(values) == 1, '缺失或歧义的 STEP 接缝引用')
    return values[0]


def _links(ref, docs, g):
    links = ref['generated']['links']
    coverage, state = docs['coverage'], docs['stages']
    region, = coverage['regions']
    feature, names = region['feature_id'], region['operations']
    now = g['current']
    tags = sorted((now['wall'], now['floor']))
    _need(not state.get('multiside') and 'stock_steps' not in state and region['kind'] == 'blind_bore'
          and region['linked'] is True and region['region_confirmed'] is links['region_confirmed'] is None
          and region['face_tags'] == links['faces'] == tags and feature == links['feature']
          and coverage['issues'] == links['coverage_issues'] and coverage['issues'], '区域复核或优化待核状态不符')
    steps = state['csv_frame']['steps']
    child, = state['auxiliary']
    all_steps = steps + [child]
    _need(len(steps) == 3 and len(set(names)) == 4
          and names == links['operations'] == state['operations'] == [s['name'] for s in all_steps]
          and child['derived_from'] == links['parent'] == names[2]
          and child['parent_clsf_sha256'] == steps[2]['clsf_sha256']
          and child['face_tags'] == [now['wall']], '原表三道与派生工序关联不符')
    for s in all_steps:
        _need(s['feature'] == feature and s['retained'] is True and s['full']['passed'] is True
              and s['builder'] == 'CylinderMillingBuilder' and s['geom_tags'] == [now['wall']]
              and s['hole']['tags'] == tags, '工序区域或保留状态不符 ' + s['name'])
        _same(s['segment'], dict(face_tag=now['wall'], center=g['center'], depth=g['depth_mm'],
                                 diameter=g['diameter_mm'], axis=[0., 0., 1.]), '工序目标孔段')
    return dict(feature=feature, faces=tags, operations=names, linked=True,
                region_confirmed=None, coverage_issues=coverage['issues'],
                confirmation_gap='ordinary_blind_bore_without_multiside_confirmation',
                cut_region_verified=False)


def _materials(ref, docs, meta, index, raw, hashes, links):
    plan = docs['plan']
    resource = plan['workbench_binding']['resources']['hole']
    lookup = plan['process_lookup']
    item, = [v for v in lookup['items'] if v['feature_id'] == links['feature']]
    selected, = [v for v in item['ranked_plans'] if v['selected'] is True]
    row, = [v for v in index if v['case'] == ref['key']]
    lines = [int(n) for n in row['lines'].split(',')]
    test, = docs['suite']
    name, = [v for k, v in test['selection'] if k == 'hole']
    _need(item['kind'] == 'blind_bore' and item['face_tags'] == links['faces']
          and name == 'installed::' + row['table'] and row['role'] == 'hole'
          and row['table'] == selected['table'] == Path(resource['path']).stem
          and row['condition'] == selected['block']
          and int(row['block']) == selected['line'] == ref['line']
          and row['csv_sha256'] == selected['sha256'] == hashes['table']
          and lines == selected['lines'] == item['base_lines'] == ref['generated']['links']['original_lines'],
          '工件选择、配置块与原表身份不符')
    peers = [v for v in index if v['geometry_sha256'] == row['geometry_sha256']]
    _need(len({v['case'] for v in peers}) == len(peers) and
          all((v['step_sha256'], v['part_sha256'], v['readback_sha256']) ==
              (hashes['step'], meta['part_sha256'], hashes['metadata']) for v in peers),
          '相同试件的 STEP、源件或入库回读摘要不符')
    source = raw.splitlines()

    def fields(i):
        _need(0 < i <= len(source), '原表行越界')
        return next(csv.reader([source[i-1].decode('gb18030')], strict=True))

    block = selected['line']
    _need(fields(block)[:2] == ['[MSHOLE]', selected['block']] and
          fields(block+3)[5:7] == ['属性标题', '属性值'] and fields(block+4)[5:7] == ['', '']
          and fields(lines[0]-1)[:3] == ['#策略名称', '调用模板', '调用操作']
          and len(lines) == 3 and lines == list(range(block+8, block+11)), '原表块或附加属性待核')
    originals = []
    for n, s, tool in zip(lines, docs['stages']['csv_frame']['steps'], selected['tools'], strict=True):
        a, cols = s['source'], fields(n)
        _need(n == a['line'] and a['csv_sha256'] == hashes['table']
              and a['row_sha256'] == hashlib.sha256(source[n-1]).hexdigest()
              and cols[:3] == [a['title'], a['template'], a['subtype']]
              and cols[5] == a['tool'] == tool, '原表物理行、模板或刀具不符')
        originals.append(dict(line=n, title=cols[0], template=cols[1], tool=tool, sha256=a['row_sha256']))
    fit = selected['score']['material_fit']
    _need(lookup['context'] == {} and plan['process_config'] is None
          and plan['config'].get('process_selection') is None and type(fit) is int and fit == 0,
          '材料上下文或评分已变化，需另核')
    for phase, key in (('preflight', 'items'), ('prepath', 'items'), ('parameters', 'operations')):
        group = docs[phase][key]
        _same([v['record']['name'] for v in group], links['operations'], phase + ' 工序')
        for v in group:
            if phase == 'parameters':
                _need(v['record']['material'] == '' and v['id'] == v['record']['name'], '算后材料证据已变化')
            else:
                _need(v['record'].get('material', '') == '', '算前材料证据已变化')
            if phase == 'preflight':
                _need(any('缺工件材料牌号' in msg for msg in v['assessment']['review']), '缺材料待核记录')
    return dict(table=row['table'], selected_resource=name, block=block, condition=row['condition'],
                original_rows=originals, geometry_sha256=row['geometry_sha256'], template_material_fit=fit,
                selection_context=lookup['context'], material_source='template_name_only',
                coupon_tables=[{k: p[k] for k in ('case', 'table', 'decision')} for p in peers],
                source_part_sha256=meta['part_sha256'], missing_grade_operations=links['operations'],
                workpiece_grade=None, workpiece_material_confirmed=False)


def inspect(root, approval, approval_sha256, catalog, catalog_sha256):
    result = dict(production_release=False, sync_authorized=False, requires_review=True,
                  region_confirmed=None, workpiece_material_confirmed=False, nx_started=False)
    try:
        ref, docs, meta, index, raw, step, hashes = _load(root, approval, approval_sha256, catalog, catalog_sha256)
        g = _compare(meta, docs['plan'])
        citation = _step_citation(step, g)
        links = _links(ref, docs, g)
        material = _materials(ref, docs, meta, index, raw, hashes, links)
        result.update(state='descriptor_match_review', case=ref['key'], sha256=hashes,
                      evidence_sha256=_digest(hashes), geometry=g, step_citation=citation,
                      links=links, material=material)
    except (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError,
            csv.Error, StopIteration, RecursionError) as exc:
        result.update(state='incomparable', reason=str(exc) or type(exc).__name__)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, help='absolute ordinary batch path')
    parser.add_argument('--approval', type=Path, required=True)
    parser.add_argument('--approval-sha256', required=True)
    parser.add_argument('--catalog', type=Path, required=True, help='archived blocks.csv')
    parser.add_argument('--catalog-sha256', required=True)
    result = inspect(**vars(parser.parse_args(argv)))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
    return 0 if result['state'] == 'descriptor_match_review' else 2


if __name__ == '__main__':
    raise SystemExit(main())
