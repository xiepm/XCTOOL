"""Session-independent ledger of *verified trial operations*, never a machining release.

The part holds only a relative batch identifier and a digest. No NX face Tag is
ever a persistent key. Replaying the bound source and matching the live program
are mandatory before excluding a candidate from an incremental preview.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import tempfile


ATTRIBUTE = 'XC_PROCESSED_LEDGER'
SCHEMA = 'xc.processed_ledger/1'
_BATCH = r'XC_[A-Za-z0-9_-]{1,48}'
_HASH = r'[a-f0-9]{64}'
_ACTIVE = ContextVar('xc_incremental_ledger', default=None)
_UNSET = object()
_THROUGH = frozenset(('interrupted_through_bore', 'through_bore', 'radial_through_bore'))
_DRILLED = _THROUGH | {'indexed_cone_bore', 'cone_bottom_bore'}
_FILES = {'coverage.json': 'coverage_sha256', 'stages.json': 'stages_sha256',
          'parameters.json': 'parameters_sha256', 'named.cls': 'named_cls_sha256',
          'report.html': 'report_sha256'}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _bytes(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf8')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _number(v):
    _require(type(v) in (int, float) and math.isfinite(v), '几何量缺失或非有限数')
    # Comparison precision only. Do not round NX machining parameters.
    return round(float(v), 7) or 0.


def _vector(v, size=3):
    _require(isinstance(v, (tuple, list)) and len(v) == size, '缺少几何矢量')
    return [_number(x) for x in v]


def _axis(v):
    xyz = _vector(v)
    _require(abs(math.hypot(*xyz)-1.) < 1.e-6, '刀轴或孔口方向不确定')
    return xyz


def _positive(value):
    x = _number(value)
    _require(x > 0, '直径、深度或体积无效')
    return x


def key(feature_id, kind, center, entry_axis, tool_axis, diameter, depth, face_kind):
    """Exact directed feature identity in part coordinates, never screen/WCS coordinates."""
    _require(all(isinstance(x, str) and x for x in (feature_id, kind)) and face_kind,
             '特征、面型或几何依据不完整')
    # Imported NX/GEO names contain transient face Tags. Keep the original
    # value for display only; derive the stable portion from geometry.
    owner = ('geometric' if re.fullmatch(r'(?:GEO|NX)(?:_[0-9]+)+', feature_id) else feature_id)
    fields = [owner, kind, _vector(center), _axis(entry_axis), _axis(tool_axis),
              _positive(diameter), _positive(depth), face_kind]
    return _sha(_bytes(fields))


def _shape(analysis):
    """Stable sorted shape and topology signatures; Tags join only this snapshot."""
    _require(analysis['units'] == 'mm', '账本仅支持毫米几何')
    faces = analysis['faces']
    edges = analysis['edges']
    _require(faces and edges, '缺少实体面或边界')
    primitives = {}
    for face in faces:
        tag = face['tag']
        _require(type(tag) is int and tag > 0 and tag not in primitives, '面索引重复或无效')
        primitives[tag] = _sha(_bytes([face['uf_type'], _vector(face['bounds'], 6),
                                       _vector(face['direction']), _number(face['radius']),
                                       _number(face['radius2']), face['sense']]))
    adjacency = {t: [] for t in primitives}
    for edge in edges:
        joined = edge['face_tags']
        _require(joined and all(t in primitives for t in joined), '边界邻面不完整')
        arc = edge.get('arc_geometry')
        curve = ([_vector(arc['center']), _positive(arc['radius']),
                  _number(arc['sweep_radians'])] if arc else None)
        stamp = _sha(_bytes([edge['kind'], sorted(_vector(v) for v in edge['vertices']),
                             sorted(primitives[t] for t in joined), curve]))
        for t in joined:
            adjacency[t].append(stamp)
    signatures = {t: _sha(_bytes([p, sorted(adjacency[t])])) for t, p in primitives.items()}
    geometry = dict(bounds=_vector(analysis['bounds'], 6), face_count=len(faces),
                    volume_mm3=_positive(analysis['native_volume_mm3']),
                    shape_sha256=_sha(_bytes(sorted(signatures.values()))))
    return geometry, signatures


def _region(signatures, tags):
    _require(tags and len(set(tags)) == len(tags), '特征面区不完整')
    return _sha(_bytes(sorted(signatures[t] for t in tags)))


def _stock(plan):
    """Only a declared common blank and datum can be compared across passes."""
    setup = plan.get('config', {}).get('setup_binding') or {}
    blank = setup.get('blank') or {}
    if blank.get('kind') != 'auto_block' or not setup.get('mcs_origin') or not blank.get('bounds'):
        return None
    limits = _vector(blank['bounds'], 6)
    _require(all(limits[i] < limits[i+3] for i in range(3)), '毛坯范围无效')
    return _sha(_bytes([limits, _vector(setup['mcs_origin']), setup.get('fixture_offset')]))


def _context_stamp(context):
    """Require an explicit machine and flip decision. Never infer old defaults.

    Strategy.context omits unnamed material and fixture. Bind every supplied
    field, including their presence, without collapsing different setups.
    """
    if not isinstance(context, dict) or 'machine' not in context or 'allow_flip' not in context:
        return None
    try:
        from WorkbenchMachine import settings
        settings(context)
        for field in ('material', 'fixture'):
            if field in context and not (isinstance(context[field], str) and context[field].strip()):
                return None
        return _sha(_bytes(context))
    except (TypeError, ValueError, ArithmeticError):
        return None


def _plan_context(plan):
    lookup = plan.get('process_lookup')
    return _context_stamp(lookup.get('context')) if isinstance(lookup, dict) else None


def _valid_scans(info, state):
    scans = (info.get('fixed_axis') or {}).get('checks') or ()
    return (len(scans) == 2 and len({s.get('offset_mm') for s in scans}) == 2
            and all(type(s.get('sample_count')) is int and s['sample_count'] > 0
                    and type(s.get('face_count')) is int and s['face_count'] > 0
                    and _positive(s['offset_mm']) and all(type(s.get(k)) is int and s[k] == 0
                        for k in ('stock', 'missing', 'boundary_or_nonmanifold_edges')) for s in scans)
            and state[state['final_verification']]['motion'].get('unresolved') == []
            and info.get('unresolved') == [])


def _rows(info, state, coverage, signatures, checks):
    axes = state[state['final_verification']]['motion']['operations']
    by_feature = {}
    for row in state['rows']:
        by_feature.setdefault(row['feature_id'], []).append(row)
    mounts = {n: g for g in info['stations'] for n in g['operations']}
    conflicts = {f for x in coverage.get('overlap_regions', ())
                 if x['scope'] != 'same_station' or len(x['feature_ids']) > 1
                 for f in x['feature_ids']}
    passed = set(info['replay']['passed']) - set(info['replay']['pending']) - set(info['replay']['transient'])
    scans = (_valid_scans(info, state)
             and all(s['face_count'] == len(signatures) for s in info['fixed_axis']['checks'])
             and not coverage.get('unsampled_face_tags')
             and 'overlap_regions' in coverage)
    records = []
    for item in coverage['regions']:
        fid, kind, names = item['feature_id'], item['kind'], item['operations']
        signature = _region(signatures, item['face_tags'])
        stations = list(dict.fromkeys(mounts[n]['id'] for n in names))
        record = dict(feature_id=fid, kind=kind, face_sha256=signature, operations=names, stations=stations,
                      linked=item['linked'], region_confirmed=item['region_confirmed'], confirmed=False)
        records.append(record)
        matches = by_feature.get(fid, ())
        if len(matches) != 1 or not names:
            continue
        row = matches[0]
        segments = row.get('segments') or []
        if len(segments) != 1 or row.get('status') != 'PATH' or not row.get('axis'):
            continue
        try:
            segment = segments[0]
            tool_axis = _axis(row['axis'])
            entry = _axis(segment['axis'])
            center = _vector(segment['center'])
            dia, depth = _positive(segment['diameter']), _positive(segment['depth'])
            identity = key(fid, kind, center, entry, tool_axis, dia, depth, signature)
            evs = [e for phase in row['native'] for e in phase['attempts'] if e.get('retained') is True]
            record.update(identity=identity, center=center, entry_axis=entry, tool_axis=tool_axis,
                          diameter=dia, depth=depth)
            # Only the complete, existing two-stage drilling chain is eligible
            # for incremental suppression. Preserve additional rims, tapped,
            # stepped, cross-feature, rest and finishing operations.
            if (kind not in _DRILLED or row.get('kind', kind) != kind
                    or fid.startswith('SHELL_')
                    or len(stations) != 1 or mounts[names[0]].get('support') is None
                    or item['linked'] is not True or item['region_confirmed'] is not True
                    or fid in conflicts or fid in info['held'] or not scans or entry != tool_axis
                    or set(row['face_tags']) != set(item['face_tags']) or not set(names) <= passed
                    or [e['name'] for e in evs] != names
                    or [e['stage']['subtype'] for e in evs] != ['SPOT_DRILLING', 'DRILLING']):
                continue
            if kind in _THROUGH:
                passage, = [x for x in info['fixed_axis']['passages'] if x['feature_id'] == fid]
                _require(passage['passed'] is True and _positive(passage['diameter_mm']) == dia,
                         '贯穿孔缺少同一孔径的通孔验证')
            for event in evs:
                name = event['name']
                motion = axes[name]
                proof = checks[name]
                _require(event['tool'] and not event['tool'].startswith('virtual:')
                         and _axis(event['axis']) == _axis(motion['axis']) == tool_axis
                         and motion['clear'] is True and motion['reached'] is True
                         and motion['within_flute'] is True and motion['axis_match'] is True
                         and proof['source'] == name and proof['verified'] is True
                         and proof['path_unchanged'] is True and proof['passed'] is True
                         and proof['guard_tags'] == [event['guard_tag']], '未证实原工序与支承')
            record.update(confirmed=True, tools=[e['tool'] for e in evs])
        except (KeyError, ValueError, IndexError, TypeError, AttributeError, ArithmeticError):
            # Incomplete geometry/evidence does not suppress an operation.
            continue
    return records


def _file(folder, name, expected=None):
    path = folder / name
    _require(path.is_file() and path.resolve() == path, '账本文件缺失或已重定向 · ' + name)
    raw = path.read_bytes()
    _require(raw and (expected is None or _sha(raw) == expected), '账本文件与摘要不符 · ' + name)
    return raw


def _receipt(folder, previous):
    raw = _file(folder, 'current.json')
    info = json.loads(raw)
    hashes = dict(current_sha256=_sha(raw))
    for name, field in _FILES.items():
        _require(re.fullmatch(_HASH, info[field]), '缺少回执摘要 · ' + name)
        hashes[field] = info[field]
    data = {name: _file(folder, name, hashes[field]) for name, field in _FILES.items()}
    plan_raw = _file(folder, 'plan.json')
    hashes.update(plan_sha256=_sha(plan_raw), checks_sha256=info['replay']['sha256'])
    replay = json.loads(_file(folder, 'current_full/checks.json', hashes['checks_sha256']))
    plan = json.loads(plan_raw)
    state, coverage, params = (json.loads(data[s+'.json']) for s in ('stages', 'coverage', 'parameters'))
    names = info['operations']
    _require(all(x['production_release'] is False for x in (coverage, info, state, params, replay))
             and info['status'] == 'review' and state['status'] == 'REVIEW'
             and coverage['available'] is True and coverage['schema'] == 'xc.coverage/1'
             and coverage['summary'] == info['coverage_summary']
             and coverage['part_tag'] == info['part_tag'] == plan['analysis']['part_tag']
             and coverage['body_tag'] == plan['analysis']['body_tag'], '工件与仿真回执不符')
    _require(names and len(names) == len(set(names)) and set(names) == set(info['labels'])
             and names == state['operations'] == [r['id'] for r in params['operations']]
             and set(names) == set(replay['checks'])
             and names == [n for g in info['stations'] for n in g['operations']]
             and len(set(g['id'] for g in info['stations'])) == len(info['stations'])
             and all(r['label'] == info['labels'][r['id']] for r in params['operations']),
             '工序、装夹组或参数清单不一致')
    geometry, signatures = _shape(plan['analysis'])
    if 'overlap_regions' in coverage:
        from WorkbenchCoverage import _overlap
        _require(_overlap(state, info, coverage['regions'], set(signatures)) == coverage['overlap_regions'],
                 '同面工序与实际装夹交集不一致')
    records = _rows(info, state, coverage, signatures, replay['checks'])
    stock = _stock(plan)
    payload = dict(schema=SCHEMA, production_release=False, batch=folder.name, previous=previous,
                   geometry=geometry, hashes=hashes, stock_sha256=stock,
                   program=(info.get('program') or {}).get('id'),
                   operations=names, records=records)
    # The existing plan_sha256 already binds the exact context. Recompute the
    # in-memory key without changing the serialized ledger or old part pointers.
    return payload, info, _plan_context(plan)

@dataclass(frozen=True)
class Book:
    status: str
    records: tuple = ()
    reasons: tuple = ()
    geometry: object = None
    batches: tuple = ()
    operations: tuple = ()
    verified: bool = False
    stock_sha256: object = None
    context_sha256: object = None
    supports: tuple = ()

    @property
    def summary(self):
        if self.status == 'empty':
            return '当前工程尚无跨批账本'
        text = '跨批账本 · %d 批，%d 道工序，%d 项区域' % (
            len(self.batches), len(self.operations), len(self.records))
        if self.reasons:
            return text + ' · 待核 · ' + ' / '.join(self.reasons)
        if not self.context_sha256:
            return text + ' · 机床或装夹上下文缺失或不一致，保留全部候选'
        return text + ' · 仅供试算，不代表实际加工'

    def hit(self, identity):
        if not self.verified or self.status != 'ready' or not self.context_sha256 or not identity:
            return False
        rows = [r for r in self.records if r.get('identity') == identity]
        return (len(rows) == 1 and rows[0]['confirmed'] is True
                and sum(v['face_sha256'] == rows[0]['face_sha256'] for v in self.records) == 1)

    def overlap(self, opts):
        """Return unique proven matches from feature_id -> iterable of exact keys."""
        results = {}
        for fid, values in opts.items():
            matches = [i for i in values if self.hit(i)]
            if matches:
                results[fid] = matches
        return results


def _pointer(part):
    attrs = [a for a in part.GetUserAttributes() if a is not None and a.Title == ATTRIBUTE]
    if not attrs:
        return None
    _require(len(attrs) == 1, '重复账本属性')
    value = part.GetStringUserAttribute(ATTRIBUTE, -1)
    _require(re.fullmatch('1:' + _BATCH + ':' + _HASH, value), '账本属性格式不符')
    return value


def _live(part, nx, info, expected, verify_paths):
    import WorkbenchStations as stations
    from WorkbenchMaterial import valid_path
    ops = list(part.CAMSetup.CAMOperationCollection)
    wanted = set(info['labels'].values())
    selected = [op for op in ops if op.Name in wanted]
    stations.confirm(part, nx, selected, info)
    _require(all(valid_path(op) for op in selected), '原工序刀路已失效')
    if verify_paths:
        # Same export and comparison as Datum._check_recalculation. Do not
        # regenerate any operation or alter the saved program.
        by_name = {op.Name: op for op in selected}
        ordered = [by_name[info['labels'][k]] for k in info['operations']]
        with tempfile.TemporaryDirectory(prefix='XC_ledger_') as temp:
            path = Path(temp)/'verify.cls'
            part.CAMSetup.OutputClsf(ordered, 'CLSF_STANDARD', str(path), nx.CAM.CAMSetup.OutputUnits.Metric)
            _require(_sha(path.read_bytes()) == expected, '现场刀位已变化')


def load(part, root=None, *, analysis=None, nx=None, verify_paths=True):
    """Follow only the pointer in this part. Missing/stale files mean review, never a hit."""
    try:
        pointer = _pointer(part)
        if pointer is None:
            setup = getattr(part, 'CAMSetup', None)
            for op in getattr(setup, 'CAMOperationCollection', ()):
                if any(a.Title == 'XC_PROCESS_ID' for a in op.GetUserAttributes() if a is not None):
                    return Book('review', reasons=('原工程含 XC 工序但无绑定账本，保留全部历史刀路',))
            return Book('empty')
        if root is None:
            import WorkbenchLive
            root = WorkbenchLive.XC
        if nx is None:
            import NXOpen as nx
        base = (Path(root)/'reports'/'Current').resolve()
        records, batches, operations, supports = [], [], [], []
        if analysis is not None:
            _require(analysis['part_tag'] == int(part.Tag), '当前几何分析与工作部件不一致')
        geometry = _shape(analysis)[0] if analysis is not None else None
        stock = context = None
        while pointer:
            _require(re.fullmatch('1:' + _BATCH + ':' + _HASH, pointer), '历史账本引用不符')
            _, batch, digest = pointer.split(':')
            folder = base / batch
            _require(batch not in batches and folder.resolve() == folder, '账本路径重复或重定向')
            raw = _file(folder, 'ledger.json', digest)
            previous = json.loads(raw)['previous']
            payload, info, saved_context = _receipt(folder, previous)
            _require(_bytes(payload) == raw, '账本与来源回执不一致')
            if geometry is None:
                geometry = payload['geometry']
            _require(geometry == payload['geometry'], '工件体积、面型或边界已变化')
            if not batches:
                stock = payload['stock_sha256']
                context = saved_context
            elif saved_context != context:
                # Historical mixed batches can be read, never used to skip work.
                context = None
            _require(stock == payload['stock_sha256'], '跨批毛坯或基准已变化')
            _require(not set(operations).intersection(payload['operations']), '历史批次工序重名')
            _live(part, nx, info, payload['hashes']['named_cls_sha256'], verify_paths)
            supports.extend((n, g.get('support')) for g in info['stations'] for n in g['operations'])
            records.extend(payload['records'])
            operations.extend(payload['operations'])
            batches.append(batch)
            pointer = previous
        verified = analysis is not None and verify_paths is True
        return Book('ready' if verified else 'review', tuple(records),
                    () if verified else ('尚未复核现场实体与刀位，禁止据此排除工序',),
                    geometry, tuple(batches), tuple(operations), verified, stock,
                    context, tuple(supports))
    except Exception as exc:
        return Book('review', reasons=(str(exc)[:180] or '账本读取失败',))


def current_review(part, nx):
    """Read a fresh model and exact named CLSF for the existing-program dialog."""
    summary = load(part, nx=nx, verify_paths=False)
    if not summary.batches:
        return summary
    try:
        import xc_part_autocam_ui as entry
        import WorkbenchAutoCam as auto
        api = entry._load_api()
        api._local_module('xc_setup_binding')
        binding = auto.setup_values(part, nx)['setup_binding']
        analysis = api._local_module('complex_cam').analyze(part, setup_binding=binding)['analysis']
        _require(analysis.get('part_tag') == int(part.Tag), '当前实体分析未绑定到同一工程')
        _require(summary.stock_sha256 and _stock({'config':{'setup_binding':binding}}) == summary.stock_sha256,
                 '现场毛坯或加工基准已改变，禁止跨批排除')
        # Use the same native join and arc evaluator as xc_auto_plan. The
        # base analysis contains faces only. Never borrow edges from the donor.
        target, = (b for b in part.Bodies if int(b.Tag) == analysis['body_tag'])
        _require(int(target.OwningPart.Tag) == int(part.Tag) and target.IsSolidBody,
                 '现场目标实体归属不一致')
        api._local_module('xc_native_features').enrich(target,analysis)
        book = load(part, nx=nx, analysis=analysis)
        if not book.verified:
            return book
        _require(book.batches == summary.batches, '复核时账本发生变化')
        return book
    except Exception as exc:
        return Book('review', reasons=(str(exc)[:160] or '当前实体或工序回执待核',))


def save(part, nx, folder):
    """Call inside the current NX undo mark, after current.json is complete.

    Do not save the PRT or replace a report. If a receipt is not usable,
    preserve the old head. An attribute write failure belongs to NX rollback.
    """
    folder = Path(folder).resolve()
    try:
        _require(re.fullmatch(_BATCH, folder.name) and folder.parent.name == 'Current'
                 and folder.parent.parent.name == 'reports', '账本批次目录无效')
        previous = _pointer(part)
        payload, info, context = _receipt(folder, previous)
        _require(info['part_tag'] == int(part.Tag), '本批次未绑定当前工件')
        prior = Book('empty')
        if previous:
            prior = load(part, folder.parents[2], analysis=json.loads(
                _file(folder, 'plan.json', payload['hashes']['plan_sha256']))['analysis'], nx=nx)
            _require(prior.status == 'ready', prior.summary)
            _require(prior.stock_sha256 and prior.stock_sha256 == payload['stock_sha256'],
                     '追加账本毛坯或基准与历史不符')
            _require(context and context == prior.context_sha256,
                     '追加账本缺少一致的机床、翻面、材料或夹具条件')
            _require(not set(prior.operations).intersection(payload['operations']), '前后批次工序重名')
        _live(part, nx, info, payload['hashes']['named_cls_sha256'], False)
        raw = _bytes(payload)
        pointer = '1:' + folder.name + ':' + _sha(raw)
        with (folder/'ledger.json').open('xb') as out:
            out.write(raw)
        _file(folder, 'ledger.json', _sha(raw))
        _require(_pointer(part) == previous, '现场账本已变化')
    except Exception as exc:
        return Book('review', reasons=(str(exc)[:180] or '账本固化失败',))
    part.SetUserAttribute(ATTRIBUTE, -1, pointer, nx.Update.Option.Now)
    _require(_pointer(part) == pointer, 'NX 账本写入后回读不一致')
    # Only load(..., analysis=...) can authorize filtering on a subsequent batch.
    return Book('ready', tuple(payload['records']) + prior.records, (), payload['geometry'],
                (folder.name,) + prior.batches, tuple(payload['operations']) + prior.operations,
                stock_sha256=payload['stock_sha256'], context_sha256=context)


@contextmanager
def scope(book):
    """Explicit incremental planning only. Ordinary generation and replay are isolated."""
    token = _ACTIVE.set(book)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def active():
    return _ACTIVE.get()


def hit(identity):
    book = active()
    return book is not None and book.hit(identity)


def overlap(opts):
    book = active()
    return {} if book is None else book.overlap(opts)


def candidates(book, plan, opts, *, conditions=_UNSET):
    """Filter whole alternative sets only for the same proved drilling chain.

    No face Tag comparison across batches. Changing direction alone cannot
    remove finishing, threaded, edge or multi-segment work. Return new objects.
    """
    remaining, skipped = dict(opts), {}
    if not opts or not book or not book.verified or book.status != 'ready':
        return remaining, skipped
    try:
        # Match.search resolves the first options before process_lookup exists.
        # If both sources exist they must agree, even for repeat previews.
        stamp = _plan_context(plan) if conditions is _UNSET else _context_stamp(conditions)
        if not stamp or stamp != book.context_sha256:
            return remaining, skipped
        if 'process_lookup' in plan and _plan_context(plan) != stamp:
            return remaining, skipped
        supports = dict(book.supports)
        geometry, signatures = _shape(plan['analysis'])
        if geometry != book.geometry or not book.stock_sha256 or _stock(plan) != book.stock_sha256:
            return remaining, skipped
        requests = {i['feature_id']: i for i in plan['template_matches']}
        if len(requests) != len(plan['template_matches']):
            return remaining, skipped
    except (KeyError, IndexError, ValueError, TypeError, AttributeError, ArithmeticError):
        return remaining, skipped
    for fid, choices in opts.items():
        try:
            item = requests[fid]
            if item.get('threads') or item.get('rows') or not choices:
                continue
            signature = _region(signatures, item['face_tags'])
            d = item['descriptor']
            if item['kind'] not in _DRILLED:
                continue
            for option in choices:
                axis, center = _axis(option['axis']), _vector(option['center'])
                if _number(option['gap']) <= .001:
                    continue
                identity = key(fid, item['kind'], center, axis, axis,
                               d['diameter_mm'], d['depth_mm'], signature)
                if not book.hit(identity):
                    continue
                row, = [r for r in book.records if r.get('identity') == identity]
                plate = _axis(option['plate'])
                if any(_axis(supports[n]) != plate for n in row['operations']):
                    continue
                tools = option['tools']
                order = ('SPOT_DRILLING', 'DRILLING')
                if set(tools) != set(order) or [tools[k][0]['selected_id'] for k in order] != row['tools']:
                    continue
                # Each options list represents alternative entrances for a
                # single drilling task, not additional mouth finishing steps.
                skipped[fid] = '上批已生成并复核同一孔工序，已排除本次重复候选 · ' + '、'.join(row['operations'])
                del remaining[fid]
                break
        except (KeyError, IndexError, ValueError, TypeError, AttributeError, ArithmeticError):
            continue
    return remaining, skipped
