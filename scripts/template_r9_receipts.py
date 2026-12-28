"""Read-only B12/R9 reconciliation. Only sealed indexes and small JSON receipts.

One row is one original CSV stage.  Replays and reopening are separate
observations.  A material sample is evidence about a *batch*, never the
removal achieved by one tool.  No CAD, CLS or mesh is loaded here.
"""
import argparse
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import re
import sys

from template_ledger import ERRORS, ZERO, scoped_check, valid
from template_serial import fingerprint, require


LANE = Path(__file__).resolve().parents[1]
ROOT = LANE.parent
QUEUE = LANE / 'staging07_R9/queue'
KIT = ROOT / 'kits/B12'
PACKAGE = 'da9c19ac56e6c07e271bec4f664d89000b6bdc472363cfde3e25924aeab8d2ee'
MANIFEST = 'dcaf5ef3a4d141a6213e9de3538378719d4ac158479f450c2f841b5965b77542'
JOURNAL = 'de3984385644beb8bb810027384d7048eadc28ad040e0e046e42b568b25b682a'
PHASES = ('selected', 'tool_bound', 'native', 'saved', 'replayed', 'reopened',
          'material_batch', 'dual_batch', 'dual_zero_batch')


def _bytes(path):
    require(path.suffix in ('.json', '.csv') and 'ipw' not in path.name.lower()
            and path.resolve() == path.absolute() and not path.is_symlink()
            and path.is_file() and path.stat().st_size <= 4 * 1024**2,
            '只接受本地小回执 ' + str(path))
    return path.read_bytes()


def _unique(pairs):
    result = {}
    for key, obj in pairs:
        require(key not in result, '重复键 ' + str(key))
        result[key] = obj
    return result


def _load(raw):
    data = json.loads(raw, object_pairs_hook=_unique)
    fingerprint(data)  # also rejects NaN and Infinity
    return data


def _csv(raw):
    return list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline='')))


def contracts(queue=QUEUE):
    """Pin the queue externally. Do not invoke next or re-open the CAD inputs."""
    root = _bytes(queue / 'files.csv')
    require(sha256(root).hexdigest() == PACKAGE, 'R9 冻结清单不符')
    index = _unique((x['path'], x['sha256']) for x in _csv(root))

    def read(name):
        raw = _bytes(queue / name)
        require(sha256(raw).hexdigest() == index[name], 'R9 索引漂移 ' + name)
        return _load(raw) if name.endswith('.json') else _csv(raw)

    jobs = _unique((j['key'], j) for j in read('jobs.json'))
    resources, detail = read('resources.csv'), read('rows.csv')
    result = {}
    for card in read('cases.csv'):
        case = card['case']
        job = jobs[case]
        refs = {r['role']: dict(path=str(KIT / r['relative']), sha256=r['sha256'])
                for r in resources if r['case'] == case}
        part = Path('nxread') / job['part']
        geom = read(part.with_suffix('.json').as_posix())
        items = [r for r in detail if r['case'] == case]
        require(job['target'] == refs['frame']['sha256'] == card['csv_sha256']
                and job['part'] == card['part'] and job['setup'] == {k: card[k] for k in ('material', 'fixture')}
                and index[part.as_posix()] == geom['part_sha256'] == card['part_sha256']
                and geom['step_sha256'] == card['step_sha256'] and fingerprint(job) == card['job_sha256']
                and ','.join(r['line'] for r in items) == card['lines']
                and all((r['csv_sha256'], r['block']) == (job['target'], card['block'])
                        and r['catalog_tool_id'].split(':')[0] == refs['tool_library']['sha256']
                        for r in items), '清单、几何、模板或刀库不一致')
        result[case] = dict(job=job, card=card, rows=items, resources=refs, queue=queue,
                            geometry=geom['analysis'], whole='blank' not in job)
    require(len(result) == 3 and len(detail) == len({(r['csv_sha256'], r['line'], r['row_sha256'])
            for r in detail}) == 12, 'R9 分母不符')
    return result


def _positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def _bad(data):
    return any(data.get(k) for k in ('rolled_back', 'fallback', 'error', 'failed', 'failures')) or (
        data.get('status') in ('rolled_back', 'fallback', 'failed'))


def _row(r, i):
    return dict(line=int(r['line']), row_sha256=r['row_sha256'], process=r['process_type'],
                name=f'CV_01_{i:02}', requested=r['requested_tool'], expected_uid=r['catalog_tool_id'],
                expected_builder=r['builder'], actual_uid=None, issues=[], **dict.fromkeys(PHASES, False))


def _counts(items):
    return {k: sum(row[k] is True for row in items) for k in PHASES}


def _blank(ref):
    c = ref['card']
    return dict(case=c['case'], table=c['table'], csv_sha256=c['csv_sha256'], block=int(c['block']),
                part_sha256=c['part_sha256'], setup=ref['job']['setup'], actual_material_fixture='unverified',
                rows=[_row(r, i) for i, r in enumerate(ref['rows'], 1)], issues=[], other_operations=[],
                reopen_scope='mixed_stock_requires_adapter' if ref['whole'] else 'independent_csv',
                quality_review_required=True, production_release=False)


def _identity(ref, batch, source, suite, run):
    job = ref['job']
    folder = ref['queue'] / 'nxread'
    expected = [str(ROOT / 'integration/tests/NxCouponCam.py'), '-args', str(KIT), str(folder),
                str(batch / 'suite.json'), str(batch / 'output'), '0', '1', 'save-review-copy']
    require(re.fullmatch(r'\d{16}_' + re.escape(job['key']), batch.name) and suite == [job] and run['test'] == job,
            '试件、选表、预设或批次串件')
    require(source['manifest'] == MANIFEST and source['script'] == JOURNAL
            and source['argv'][1:] == expected and Path(source['argv'][0])
            == Path('D:/Program Files/Siemens/NX2412/NXBIN/run_journal.exe'),
            'B12 版本、脚本或调用参数不符')
    require(source['part'] == str(folder / job['part'])
            and source['part_sha256'] == run['part_sha256'] == ref['card']['part_sha256'],
            '输入试件不符')


def _selection(ref, plan, run):
    a, cfg = plan['analysis'], plan['config']
    binding = plan['workbench_binding']
    setup = binding['setup']['setup_binding']
    refs, lookup = ref['resources'], plan['process_lookup']
    require(cfg['automatic_sources'] == binding['resources'] == refs
            and lookup['tool_library'] == refs['tool_library'], '实选资源或刀库漂移')
    # proposal() checks the requested preset. Some sessions do not persist
    # material/fixture in lookup.context. Never infer a physical setup from it.
    require(all(lookup['context'].get(k, v) == v for k, v in ref['job']['setup'].items()),
            '选表上下文冲突')
    require(a['units'] == 'mm' and a['nx_release'] == 'NX V2412'
            and a['part_name'] == 'P4_TEST' and _positive(a['body_tag'])
            and a['body_tag'] == setup['body']['tag'] and a['part_tag'] == setup['part_tag']
            and a['bounds'] == setup['body']['bounds'] == ref['geometry']['bounds']
            and math.isclose(a['native_volume_mm3'], ref['geometry']['native_volume_mm3'], rel_tol=1e-10)
            and len(a['faces']) == len(ref['geometry']['faces'])
            and cfg['setup_binding'] == setup and run['origin'] == setup['mcs_origin']
            and run['blank'] == setup['blank'] and run['scope'] == ('整件' if ref['whole'] else '平面'),
            '工件、毛坯或范围不符')
    if not ref['whole']:
        require(run['blank']['offsets'] == {d + axis: 0. for d in ('Negative', 'Positive') for axis in 'XYZ'},
                '闭槽需要净毛坯')
    items = lookup['items']
    hit, = (v for v in items if v['state'] == 'csv')
    require(len(items) == 2 and any(v['kind'] == 'exterior' and v['state'] == 'reference'
                                    and not v['stages'] for v in items)
            and hit['kind'] == ('open_pocket' if ref['whole'] else 'rounded_rectangular_pocket')
            and hit['source'] == dict(refs['frame'], line=int(ref['card']['block']))
            and hit['base_lines'] == [int(r['line']) for r in ref['rows']] and not _bad(hit),
            '原表块、完整行组或独立槽特征不符')
    dim = hit['dimensions']
    require(all(math.isclose(dim[k + '_mm'], float(ref['card'][c]), abs_tol=1e-6, rel_tol=1e-10)
                for k, c in [('width', 'width'), ('length', 'length'), ('depth', 'depth'), ('inner_radius', 'radius')]),
            '槽几何漂移')
    seed, = dim['seed_face_tags']
    tags = set(dim['side_face_tags']) | {seed}
    require(hit['feature_id'] == 'F_' + str(seed) and set(hit['face_tags']) == tags
            and len(tags) == len(hit['face_tags']) and tags <= {f['tag'] for f in a['faces']},
            '槽特征面不符')
    for stage, r in zip(hit['stages'], ref['rows'], strict=True):
        pairs = dict(csv_sha256='csv_sha256', row_sha256='row_sha256', title='operation',
                     process_type='process_type', template='template', subtype='subtype', tool='requested_tool',
                     nx_builder='builder', native_sha256='native_sha256')
        require(stage['line'] == int(r['line']) and all(stage[k] == r[v] for k, v in pairs.items())
                and hit['level'] == r['level'] and stage['nx_subtype'] is True and stage['unique_tool'] is True
                and fingerprint(stage['parameter_source']) == r['field_sha256']
                and not stage.get('equivalent') and not _bad(stage), '选中原行来源不符 ' + r['line'])
    return hit


def _tool(row, spec, event, tool, record, prior, planned, before):
    uid = row['expected_uid']
    params, meta = tool['parameters'], tool['source_metadata']
    rec = record['record']
    raw = _unique((p['id'], p) for p in record['native'])
    name = tool['name']
    number = params['TlNumberBuilder']
    require(name and event['tool'] == uid == tool['source_id'] == rec['tool_id'] == meta['source_id']
            and planned['tool_id'] == before['tool_id'] == uid and planned['tool'] == spec['requested_tool']
            and before['tool'] == name and before['source_name'] == rec['source_name']
            and _positive(planned['length']) and type(planned['flutes']) is int and planned['flutes'] > 0
            and meta['flute_count'] == meta['source_fields']['2B8']['value'] == planned['flutes']
            and rec['name'] == row['name'] and rec['tool'] == name and rec['kind'] == 'flat'
            and rec['source_name'] == tool['source_name'] == spec['requested_tool']
            and type(number) is int and number > 0 and raw[5600]['via'] == 'MachineTool'
            and (raw[5600]['type'], raw[5600]['value']) == (21, name)
            and (raw[1038]['type'], raw[1038]['value']) == (3, number), '实际刀具来源、名称或刀号不符')
    for code, key, field, expected in (
            (1000, 'TlDiameterBuilder', 'd', float(spec['diameter_mm'])),
            (1001, 'TlHeightBuilder', 'length', planned['length']),
            (1002, 'TlFluteLnBuilder', 'fl', float(spec['flute_mm'])),
            (1005, 'TlCor1RadBuilder', 'radius', float(spec['corner_mm'])),
            (1017, 'TlNumFlutesBuilder', 'flutes', planned['flutes'])):
        require(raw[code]['type'] == (3 if code == 1017 else 16)
                and all(type(v) in (int, float) and v == expected
                        for v in (raw[code]['value'], params[key], rec[field], planned[field], before[field])),
                '刀具尺寸或刃数不符 ' + field)
    if spec['process_type'] == '303':
        require(prior and event['actual']['ref'] == prior and event['writes'] == dict(ref=prior, change=False)
                and event['actual'] == dict(event['prior'], ref=prior, change=False),
                '清角参考刀与前一道实绑刀具或继承值不符')
        row['reference_uid'] = prior
    row.update(tool_bound=True, tool=name, number=number)
    return raw


def _operation(row, spec, event, raw, rec, before, comparison):
    require(comparison['status'] == 'matched' and comparison['conditional'] is False
            and comparison['differences'] == [] and comparison['new_errors'] == []
            and all(before[k] == rec[k] for k in ('builder', 'subtype', 'rpm', 'feed')),
            '算前、算后工序参数对照不符')
    require(event['builder'] == rec['builder'] == spec['builder'] and rec['subtype'] == spec['subtype']
            and all(raw[k]['type'] == 10 and raw[k]['value'] == spec[col]
                    for k, col in ((105, 'template'), (106, 'subtype'))), '原生工序模板或构建器不符')
    actual = event['actual']
    _explicit(spec, event)
    require(_positive(event['length']) and valid(event['clsf_sha256'])
            and _positive(rec['rpm']) and _positive(rec['feed']) and rec['rpm'] == actual['spindle_rpm']
            and rec['feed'] == actual.get('cut_feed', actual.get('feed')), '空刀路、刀位缺证或工艺读数冲突')
    row.update(native=True, builder=event['builder'], length=event['length'], clsf_sha256=event['clsf_sha256'],
               rpm=rec['rpm'], feed=rec['feed'], pending_uf=[i for i, v in raw.items() if v.get('pending')])


def _explicit(spec, event):
    for key in ('spindle_rpm', 'cut_feed', 'depth_per_cut'):
        expected = float(spec[key])
        if expected > 0:
            require(all(_positive(part[key]) and abs(part[key] - expected) < 1.e-5
                        for part in (event['actual'], event['writes'])), '原表显式参数未落实 ' + key)


def _playback(row, proof, body, tag):
    require(proof['source'] == row['name'] and proof['production_release'] is False
            and proof['source_sha256'] == row['clsf_sha256'] and proof['part_tags'] == [body]
            and len(proof['guard_tags']) == 1 and body not in proof['guard_tags']
            and proof['parents'][2] == row['tool']
            and proof['parent_readback'][2] == [row['tool'], tag, row['tool'], tag]
            and proof['allowances'] == dict(PartStock=0., FloorStock=0., WallStock=0., CheckStock=0.)
            and proof['matched'] is proof['passed'] is True and _positive(proof['cut_length'])
            and _positive(proof['motions']) and proof['gouge']['native_status'] in ('1', 'Checked')
            and proof['gouge']['check_scope']['parametric_tool'] is True
            and proof['gouge']['check_scope']['holder_requested'] is True
            and proof['gouge']['completed'] is True and proof['gouge']['diagnostics']['execution_observed'] is True
            and proof['gouge']['diagnostics']['codes'] == []
            and all(type(proof['gouge'][k]) is int and proof['gouge'][k] == 0
                    for k in ('gouges', 'holder_collisions')), '回放工序、刀具或刀位证据缺失')


def _replay(row, event, tool, body, checks, info, motion):
    name = row['name']
    q = checks[name]
    row['gouge_holder'] = scoped_check(event, q, motion.get(name, {}))
    for proof in (event['full'], q):
        _playback(row, proof, body, tool['tag'])
    require(q['verified'] is q['path_unchanged'] is True and q['original_codes'] == []
            and q['original_clsf'] == q['after_sha256'] == row['clsf_sha256']
            and q['transient_mesh'] is False and info['passed'].count(name) == 1
            and name not in info['pending'] + info['transient'], '单刀回放未核实或刀位变化')
    row['replayed'] = True


def _scan(phase, names, docs, faces, corners):
    stage = docs['stages'][phase]
    mesh = stage['mesh']['file_sha256']
    motion = stage['motion']
    require(stage['status'] == 'MESH_GENERATED' and not stage['error'] and valid(mesh)
            and valid(stage['clsf_sha256']) and stage['operations'] == len(names)
            and set(motion['operations']) == set(names) and stage['sampled'] == len(faces),
            '材料扫描批次或运动范围不一致')
    result = dict(mesh_sha256=mesh, operations=names,
                  clear=motion['unresolved'] == [] and all(v.get('clear') is True for v in motion['operations'].values()))
    for level in ('comparison', 'fine'):
        doc = phase + '/' + level
        if level == 'fine' and doc not in docs:
            break
        raw = docs[doc]
        if level == 'comparison':
            require(raw == stage['residual'] and raw['offset_mm'] == .18, '扫描与原始材料摘要不符')
        else:
            # Match the two offsets and face populations of B12 WorkbenchRecut.fine.
            base = stage['residual']
            require(raw['offset_mm'] == .06 and raw['boundary_or_nonmanifold_edges']
                    == base['boundary_or_nonmanifold_edges']
                    and {k: v['count'] for k, v in raw['faces'].items()}
                    == {k: v['count'] for k, v in base['faces'].items()}, '双档测点或偏移不符')
        cells = raw['faces']
        require(_positive(raw['offset_mm']) and set(cells) == faces and raw['face_count'] == len(faces)
                and raw['mesh_sha256'] == mesh and raw['triangles'] == stage['mesh']['triangles']
                and _positive(raw['triangles']) and all(type(raw[k]) is int and raw[k] >= 0 for k in ZERO)
                and all(type(v['count']) is int and v['count'] > 0 for v in cells.values())
                and raw['sample_count'] == sum(v['count'] for v in cells.values())
                and all(all(type(v[k]) is list for v in cells.values())
                        and raw[k] == sum(len(v[k]) for v in cells.values()) for k in ('stock', 'missing')),
                '采样档位、面集、网格或点数不符')
        result[level] = dict({k: raw[k] for k in (*ZERO, 'sample_count', 'offset_mm')},
                             corner_faces={t: dict(samples=cells[t]['count'], stock=len(cells[t]['stock']),
                                                   missing=len(cells[t]['missing'])) for t in sorted(corners)})
    return result


def _material(out, docs, hit, names, issues):
    state, info = docs['stages'], docs['current']
    dim = hit['dimensions']
    faces = _unique((str(f['tag']), f) for f in docs['plan']['analysis']['faces'])
    corners = {str(t) for t in dim['side_face_tags'] if faces[str(t)]['uf_type'] == 16
               and math.isclose(faces[str(t)]['radius'], dim['inner_radius_mm'], abs_tol=1e-6)}
    require(corners, '内角圆柱面缺失')
    scans = out['material'] = {}
    final = state['final_verification']
    for phase in ('original', 'cleanup'):
        if phase == 'cleanup' and final != phase:
            continue
        try:
            scans[phase] = _scan(phase, state['original_operations'] if phase == 'original' else names,
                                 docs, set(faces), corners)
        except ERRORS as exc:
            issues.append(phase + ' 材料待核 ' + str(exc))
    scan = scans[final]
    require(info['scan'] == docs['run']['scan'] == {k: scan['comparison'][k] for k in ZERO},
            '最终材料摘要与回执不符')
    dual = 'fine' in scan
    zero = dual and all(scan[level][k] == 0 for level in ('comparison', 'fine') for k in ZERO)
    if not zero or not scan['clear']:
        issues.append('双档扫描有缺口、余料、缺料、网格异常或运动待核')
    # Only the final batch is associated with the retained source rows.
    for row in out['rows']:
        if row['native']:
            row.update(material_batch=True, dual_batch=dual, dual_zero_batch=zero)


def _saved(docs, hashes, output, names):
    run, review, info = docs['run'], docs['review'], docs['current']
    returned = docs['result']
    require(returned['production_release'] is False and returned['status'] == 'returned'
            and returned['folder'] == str(output.parents[1]) and returned['review_sha256'] == hashes['review']
            and returned['saved_verified'] is True, '交还票与保存复核不符')
    ticket, request = docs['ticket'], docs['request']
    require(request['id'] == returned['id'] and request['lane'] == '07' and request['mode'] == 'NX2412-batch'
            and request['kit'] == ticket['kit'] == 'B12' and request['ticket_sha256'] == hashes['ticket']
            and request['job'] == ticket['case'] == output.name and ticket['package_sha256'] == PACKAGE
            and ticket['manifest'] == MANIFEST and ticket['journal_sha256'] == JOURNAL
            and ticket['part_sha256'] == run['part_sha256'] and ticket['job_sha256'] == fingerprint(run['test'])
            and ticket['csv_sha256'] == run['test']['target'] and ticket['simulated_setup'] == run['test']['setup']
            and ticket['lines'] == ','.join(str(ev['source']['line']) for ev in docs['stages']['csv_frame']['steps'])
            and request['production_release'] is ticket['production_release'] is False, '授权与批次不一致')
    require(review['production_release'] is False and type(review['rc']) is int and review['rc'] == 0
            and review['saved_verified'] is review['input_unchanged'] is run['complete'] is True
            and not _bad(run) and review['receipt'] == str(output / 'run.json')
            and run['stage'] == review['stage'] == 'verify'
            and run['saved_path'] == str(output / 'P4_TEST.prt')
            and valid(run['saved_sha256']) and run['saved_sha256'] != run['part_sha256']
            and review['operations'] == names == info['replay']['passed']
            and review['scan'] == info['scan'] == dict.fromkeys(ZERO, 0) and info['warnings'] == {}
            and all(info[k] == [] for k in ('held', 'pending', 'unresolved')), '副本未保存或独立保存复核缺失')


def _reopen(docs, hashes, names):
    proof, state, info = docs['report'], docs['stages'], docs['current']
    # WorkbenchDatum._independent_csv refuses mixed stock/native entries.
    require(not state.get('regions') and not state.get('stock') and not state.get('multiside')
            and state['original_operations'] == [e['name'] for e in state['csv_frame']['steps']],
            'B12 独立模板重开不支持整件开粗混合链')
    require(proof['production_release'] is False and proof['source_sha256'] == docs['run']['saved_sha256']
            and not proof.get('error') and not proof.get('integrity_error')
            and all(proof[k] is True for k in ('passed', 'copy_closed', 'input_unchanged',
                                               'copy_unchanged', 'receipts_unchanged')), '重开来源或完成状态不符')
    inputs = proof['inputs']
    for key in ('plan', 'current', 'stages', 'parameters', 'preflight', 'preflight_comparison', 'prepath'):
        require(inputs[key + '.json'] == hashes[key], '重开引用不符 ' + key)
    before = proof['reopened']
    phase = state['final_verification']
    require(before['passed'] is before['clsf_equal'] is True and not before['length_changes']
            and before['order'] == proof['operations'] == names and set(before['checks']) == set(names)
            and inputs['report.html'] == info['report_sha256'] and valid(info['report_sha256'])
            and inputs['coverage.json'] == info['coverage_sha256'] == hashes['coverage']
            and valid(info['named_cls_sha256'])
            and before['clsf_sha256'] == inputs['named.cls'] == info['named_cls_sha256']
            and inputs['before_labels.cls'] == inputs[phase + '.cls'] == state[phase]['clsf_sha256'],
            '初次重开工序顺序、刀位或长度变化')
    return before['checks']


def _reopen_row(row, docs, check):
    name = row['name']
    require(docs['report']['inputs'][name + '.cls'] == row['clsf_sha256']
            and check['valid'] is True and check['trial'] == 'REVIEW'
            and check['label'] == docs['current']['labels'][name]
            and check['tool_id'] == row['actual_uid'] and check['tool'] == row['tool']
            and check['number'] == row['number'] and check['builder'] == row['builder']
            and check['expected_length'] == row['length'] and _positive(check['length'])
            and abs(check['length'] - row['length']) < 1.e-4, '重开刀具、工序或长度错配')
    row['reopened'] = True


def _other_events(ref, state, source):
    """NX calls blank roughing an original operation. It has no frame CSV line."""
    stock = [state['stock']] if 'stock' in state else []
    aux = state.get('auxiliary', [])
    prefix = ['SRC_STOCK'] if ref['whole'] else []
    require([ev['name'] for ev in stock] == prefix and state['original_operations'] == prefix + source
            and state['operations'] == prefix + source + [x['name'] for x in aux]
            and state['final_verification'] == ('cleanup' if aux else 'original')
            and all(x['name'].startswith('REST_') and not x.get('source') for x in aux)
            and not any(x.get('source') for x in stock), '额外开粗、原行或补加工顺序不符')
    return stock + aux


def _execution(out, ref, docs, hashes, hit):
    info, audit, state = docs['current'], docs['parameters'], docs['stages']
    plan, run = docs['plan'], docs['run']
    require(_selection(ref, plan, run) == hit and plan['analysis'] == docs['proposal']['analysis']
            and plan['workbench_binding'] == docs['proposal']['workbench_binding'], '生成计划换件或换行')
    require(info['part_name'] == audit['part'] == 'P4_TEST' and info['part_tag'] == plan['analysis']['part_tag']
            and all(d['production_release'] is False for d in (info, audit, state, state['csv_frame']))
            and info['mode'] == run['scope'] and info['parameter_summary'] == audit['summary']
            and all(run[k] == info[k] for k in ('operations', 'held', 'pending', 'unresolved',
                                                'scan', 'replay', 'warnings')), '当期工件或参数回执不一致')
    for name in ('stages', 'parameters', 'preflight', 'prepath'):
        key = name + '_sha256'
        require(info[key] == hashes[name] and (name not in ('preflight', 'prepath') or state[key] == hashes[name]),
                '工序摘要不符 ' + name)
    require(info['comparison_sha256'] == hashes['preflight_comparison'], '预检对照摘要不符')
    frame = state['csv_frame']
    require(not any(_bad(obj) for obj in (state, frame, info, plan)) and not state['rows']
            and frame['planned'] == len(out['rows']), '整组回退或工序数量不符')
    out['parameter_summary'] = audit['summary']
    out['verified_template_parameters'] = frame.get('verified_template_parameters')
    source = [row['name'] for row in out['rows']]
    events = _unique((e['name'], e) for e in frame['steps'])
    require(list(events) == [n for n in source if n in events], '工序顺序或来源异常')
    names = state['operations']
    others = _other_events(ref, state, source)
    require(names == info['operations'] and len(names) == len(set(names))
            and set(names) == set(info['labels']) and len(names) == len(set(info['labels'].values())),
            '原工序、额外开粗或补加工顺序不符')
    tools = _unique((t['source_id'], t) for t in state['tools'])
    _unique((t['name'], t) for t in tools.values())
    _unique((t['parameters']['TlNumberBuilder'], t) for t in tools.values())
    records = _unique((o['id'], o) for o in audit['operations'])
    require(list(records) == names and all(records[k]['label'] == info['labels'][k]
                                          and records[k]['record']['name'] == k for k in names),
            '原生参数工序错位或缺项')
    for ev in others:
        name = ev['name']
        out['other_operations'].append(dict(name=name, original_credit=0, tool=ev['tool'],
                                            parent=ev.get('derived_from'), length=ev.get('length')))
        require((name == 'SRC_STOCK' or (name.startswith('REST_') and ev['retained'] is True))
                and not _bad(ev) and _positive(ev['length']) and ev['tool'] in tools
                and records[name]['record']['tool_id'] == ev['tool']
                and records[name]['record']['tool'] == tools[ev['tool']]['name'], '非原行业务工序缺证 ' + name)
    if _bad(state.get('planar_recut', {})):
        out['issues'].append('补加工发生回退')
    for kind in ('preflight', 'prepath'):
        pre = docs[kind]
        require(pre['allowed'] is pre['simulation_only'] is True and pre['production_release'] is False
                and pre['errors'] == [], '预检或算前存在错误')
    expected = _unique((x['record']['name'], x['record']) for x in docs['preflight']['items'] if not x['conditional'])
    prepath = _unique((x['record']['name'], x['record']) for x in docs['prepath']['items'] if not x['conditional'])
    comparisons = _unique((x['id'], x) for x in docs['preflight_comparison']['items'])
    require(all([n for n in group if n in source] == source for group in (expected, prepath, comparisons)),
            '预检、算前或算后对照漏行或错位')
    prior = None
    for row, spec, stage in zip(out['rows'], ref['rows'], hit['stages'], strict=True):
        try:
            name = row['name']
            require(name in events, '原行漏挂 ' + name)
            event = events[name]
            row.update(actual_uid=event.get('tool'), observed_builder=event.get('builder'))
            tags = hit['dimensions']['seed_face_tags'] if spec['process_type'] == '503' else hit['face_tags']
            require(event['source'] == stage and event['feature'] == hit['feature_id']
                    and sorted(event['geom_tags']) == sorted(tags) and 'derived_from' not in event
                    and event['retained'] is True and not _bad(event), '挂接来源、特征面、派生或回退不符')
            if spec['process_type'] != '303':
                require(sorted(event['actual']['area']) == sorted(tags)
                        and event['actual']['part'] == [plan['analysis']['body_tag']], '实际加工体或区域不符')
            raw = _tool(row, spec, event, tools[event['tool']], records[name], prior, expected[name], prepath[name])
            _operation(row, spec, event, raw, records[name]['record'], prepath[name], comparisons[name])
        except ERRORS as exc:
            row['issues'].append('原行 ' + str(exc))
        prior = row['actual_uid'] if row['native'] else None
    return names, tools, events


def _inspect(out, ref, docs, hashes, batch):
    source, run = docs['input'], docs['run']
    _identity(ref, batch, source, docs['suite'], run)
    out.update(stage=run['stage'], complete=run['complete'], manifest=source['manifest'])
    if run.get('error'):
        out['issues'].append('试件报错 ' + str(run['error']).strip().splitlines()[-1][:280])
    hit = _selection(ref, docs['proposal'], run)
    out.update(feature=hit['feature_id'], lookup_context=docs['proposal']['process_lookup']['context'])
    for row in out['rows']:
        row['selected'] = True
    names, tools, events = _execution(out, ref, docs, hashes, hit)
    state, info = docs['stages'], docs['current']
    if 'result' in docs:
        out['ticket'] = docs['result']['id']
    try:
        checks = docs['current_full/checks']
        replay = info['replay']
        require(hashes['current_full/checks'] == replay['sha256'] and checks['expected'] == names
                and checks['scope'] == 'current_session_3d_replay'
                and checks['production_release'] is checks['reopened'] is False
                and set(checks['checks']) == set(names)
                and replay['passed'] == [n for n in names if checks['checks'][n]['verified'] is True]
                and replay['pending'] == [n for n in names if checks['checks'][n]['verified'] is False],
                '回放索引或摘要不符')
        motion = state.get(state.get('final_verification'), {}).get('motion', {}).get('operations', {})
        for row in out['rows']:
            if row['native']:
                try:
                    _replay(row, events[row['name']], tools[row['actual_uid']], docs['plan']['analysis']['body_tag'],
                            checks['checks'], replay, motion)
                    if row['gouge_holder'] != 'recorded':
                        row['issues'].append('刀柄、过切或运动待核')
                except ERRORS as exc:
                    row['issues'].append('回放 ' + str(exc))
    except ERRORS as exc:
        out['issues'].append('单刀回放 ' + str(exc))
    try:
        _material(out, docs, hit, names, out['issues'])
    except ERRORS as exc:
        out['issues'].append('最终扫描 ' + str(exc))
    try:
        _saved(docs, hashes, batch / 'output' / out['case'], names)
        out['saved_sha256'] = run['saved_sha256']
        for row in out['rows']:
            row['saved'] = row['native']
    except ERRORS as exc:
        out['issues'].append('保存 ' + str(exc))
        return
    if 'report' in docs:
        checks = _reopen(docs, hashes, names)
        for row in out['rows']:
            if row['saved']:
                try:
                    _reopen_row(row, docs, checks[row['name']])
                except ERRORS as exc:
                    row['issues'].append('重开 ' + str(exc))


def _read(batch, case, reopen):
    """Never follow a path supplied by a run, stage, mesh, or reopen report."""
    output = batch / 'output' / case
    docs, hashes = {}, {}

    def take(name, path):
        if path.is_file():
            raw = _bytes(path)
            docs[name], hashes[name] = _load(raw), sha256(raw).hexdigest()

    for name in ('input', 'suite', 'review'):
        take(name, batch / (name + '.json'))
    for path in (batch.parent.parent / 'software').glob('07-coupon-*/result.json'):
        raw = _bytes(path)
        result = _load(raw)
        if result.get('folder') == str(batch):
            require('result' not in docs and result['id'] == path.parent.name, '重复或错配的交还票')
            docs['result'], hashes['result'] = result, sha256(raw).hexdigest()
            for key in ('ticket', 'request'):
                take(key, path.parent / (key + '.json'))
    take('run', output / 'run.json')
    take('proposal', output / 'plan.json')
    folders = list((output / 'reports/Current').glob('XC_*'))
    require(len(folders) <= 1, '同批多个报告，禁止拼接')
    if folders:
        for name in ('plan', 'stages', 'current', 'parameters', 'coverage', 'preflight', 'preflight_comparison',
                     'prepath', 'current_full/checks', 'original/comparison', 'original/fine',
                     'cleanup/comparison', 'cleanup/fine'):
            take(name, folders[0] / (name + '.json'))
    if reopen is not None:
        require(reopen.name == 'report.json' and reopen.is_file(), '只接受已出具的重开 report.json')
        take('report', reopen)
    return docs, hashes


def attempt(ref, batch, reopen=None):
    out = _blank(ref)
    out.update(batch=batch.name)
    try:
        docs, hashes = _read(batch, out['case'], reopen)
        out['receipt_sha256'] = hashes
        _inspect(out, ref, docs, hashes, batch)
    except ERRORS as exc:
        out['issues'].append('回执待核 ' + str(exc))
    out['counts'] = _counts(out['rows'])
    out['state'] = ('review' if out['issues'] or any(row['issues'] for row in out['rows']) else
                    'pending_reopen' if reopen is None else 'reconciled')
    return out


def reconcile(refs, runs, reopen=None):
    require(reopen is None or len(refs) == 1, '重开须指定唯一试件')
    results = []
    for case, ref in refs.items():
        batches = sorted(runs.glob('*_' + case))
        if len(batches) == 1:
            result = attempt(ref, batches[0], reopen)
        else:
            result = _blank(ref)
            result.update(state='not_started', counts=_counts(result['rows']))
            if batches:
                result.update(state='review', attempts=[attempt(ref, b) for b in batches])
                result['issues'].append('同键多批，保留各次记录，禁止挑选或叠加')
            elif reopen:
                result.update(state='review')
                result['issues'].append('没有同件运行，禁止孤立重开计数')
        results.append(result)
    all_rows = [row for case in results for row in case['rows']]
    return dict(kit='B12', manifest=MANIFEST, journal_sha256=JOURNAL, package_sha256=PACKAGE,
                production_release=False, receipt_only=True, blocks=len(results),
                denominator=len(all_rows), counts=_counts(all_rows), cases=results)


def main(argv=None):
    parser = argparse.ArgumentParser(description='R9/B12 原行小回执对账，不发单、不调用 NX')
    parser.add_argument('--case', help='完整试件键，缺省核对三件')
    parser.add_argument('--reopen', type=Path, help='同件 NxIndexedNameReopen 的 report.json')
    args = parser.parse_args(argv)
    try:
        refs = contracts()
        if args.case:
            refs = {args.case: refs[args.case]}
        result = reconcile(refs, ROOT / 'runs', args.reopen.absolute() if args.reopen else None)
    except ERRORS as exc:
        print('原行核验失败 ' + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    if any(case['state'] == 'review' for case in result['cases']):
        return 2
    return 0 if all(case['state'] == 'reconciled' for case in result['cases']) else 1


if __name__ == '__main__':
    sys.exit(main())
