"""Read-only, session-local reconciliation of geometry, retained paths and IPW probes.

A link shows which operation was assigned to a region. Neither this assignment
nor a sampled offset is proof of contact, geometry conformance or production release.
"""
from collections import Counter, defaultdict
from math import isclose, isfinite, tau
import re

SCHEMA = 'xc.coverage/1'


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _ids(values, *, names=False):
    values = list(values)
    valid = all(type(v) is str and v for v in values) if names else all(type(v) is int and v > 0 for v in values)
    _require(valid and len(set(values)) == len(values), '标识无效或重复')
    return set(values)


def _geometry(plan, info):
    analysis = plan['analysis']
    review = plan['face_review']
    coverage = review['coverage']
    faces = _ids(f['tag'] for f in analysis['faces'])
    _require(faces and coverage['total_faces'] == len(faces), '优化后面清单不一致')
    _ids([analysis['part_tag']])
    _ids([analysis['body_tag']])
    _require(analysis['part_tag'] == info['part_tag'] and analysis['body_tag'] == review['body_tag']
             and info.get('body_tag', analysis['body_tag']) == analysis['body_tag'],
             '当前工件或优化后实体与回执不一致')
    if 'source_body_face_order' in analysis:
        source = analysis['source_body_face_order']
        _require(source['part_tag'] == analysis['part_tag'] and source['body_tag'] == analysis['body_tag']
                 and _ids(source['face_tags']) == faces, 'UF 面清单与当前分析实体不一致')
    preparation = review.get('preparation')
    if preparation:
        _require(preparation['body_tag'] == analysis['body_tag'] and preparation['after'] == len(faces)
                 and _ids(preparation['face_tags']) == faces, '优化面回执与分析版本不一致')
    original = coverage['records']
    _ids((row['id'] for row in original), names=True)
    first = {row['id']: (row['kind'], _ids(row['face_tags'])) for row in original}
    if plan.get('template_matches'):
        from xc_feature_coverage import compound_hole, segment_issues
        compound = [it for it in plan['template_matches'] if it.get('feature_id') in first and compound_hole(it)]
        if compound:
            _require(not segment_issues(analysis, compound, plan.get('nx_feature_recognition') or {})
                     and all(first[it['feature_id']] == (it['kind'], _ids(it['face_tags'])) for it in compound),
                     '已存复合孔分区与当前孔段或面清单不一致')
    refs = _ids(v['tag'] for v in coverage['references'])
    initial = set().union(*(tags for _, tags in first.values()))
    if 'shared' in coverage:
        multiplicity = Counter(t for _, tags in first.values() for t in tags)
        _require(_ids(coverage['shared']) == {t for t, n in multiplicity.items() if n > 1},
                 '初识共享面与实际归属不一致')
    unassigned = _ids(coverage['unassigned'])
    _require(coverage['feature_faces'] == len(initial) and not refs & initial
             and initial | refs | unassigned == faces and unassigned == faces - refs - initial,
             '初识面、基准面和未归属面未能对账')
    return faces, first, refs, unassigned


def _review_evidence(plan, initial_gaps, issues):
    """Check the geometry review independently of material probes and path links."""
    review = plan['face_review']
    prep = review.get('preparation') or {}
    if 'face_trace' in plan:
        import WorkbenchFaceTrace
        changes, revived = WorkbenchFaceTrace.details(plan['face_trace'], prep, plan['analysis'])
        for label, removed, added, changed, neighbours in changes:
            if removed or added or changed or neighbours:
                issues.append('%s · 不再出现 %d 面，新增 %d 面，同号面型或邻边变化 %d 面，同边邻面变化 %d 面，对应关系待核'
                              % (label, len(removed), len(added), len(changed), len(neighbours)))
        if revived:
            issues.append('优化后消失又出现的面号不能沿用原归属 · ' + '、'.join(map(str,revived)))
    elif prep.get('changed'):
        issues.append('缺优化前面号，仅能核对优化后分区')
    elif not prep and review.get('schema') == 'xc.face_review/1':
        issues.append('缺优化准备记录，优化前后面号待核')
    if review.get('schema') == 'xc.face_review/1':
        from xc_multiview import missing_views
        missing = missing_views(plan.get('nx_feature_recognition') or {})
        if missing:
            issues.append('NX 方向查询缺失或未核实 · ' + '、'.join(missing))
    if 'surfaces' in review:
        from WorkbenchFaceTrace import complete_sample_axes
        ids = [t for group in review['surfaces'] for t in group['face_tags']]
        if _ids(ids) != initial_gaps:
            issues.append('方向采样清单与初识未归属面不一致，保留初识面号')
        unknown = {t for group in review['surfaces'] if not complete_sample_axes(group.get('axis'))
                   for t in group['face_tags']}
        if unknown:
            issues.append('初识未归属面中有 %d 面的遮挡采样待核' % len(unknown))
    elif initial_gaps and review.get('schema') == 'xc.face_review/1':
        issues.append('初识未归属面缺方向采样记录，遮挡待核')


def _regions(first, faces, refs, job, lookup):
    # Later interpretation may add regions. It cannot silently drop an initial one.
    groups = dict(first)
    additional = set()
    # Only an explicit, same-face lookup decision can classify a net top as a datum.
    for item in lookup.get('items', []):
        key = item['feature_id']
        if (key in first and first[key][0] == 'top_region' and item.get('level') == 'REF'
                and item.get('state') == 'reference' and item.get('kind') == 'exterior'
                and item.get('stages') == [] and not item.get('source')
                and len(item['face_tags']) == 1 and _ids(item['face_tags']) == first[key][1]):
            refs.update(groups.pop(key)[1])
    if job:
        _ids((row['feature_id'] for row in job['items']), names=True)
        for row in job['items']:
            key = row['feature_id']
            tags = _ids(row['face_tags'])
            _require(key not in first or first[key][1] <= tags, '合并后特征丢失初识面')
            groups[key] = row['kind'], tags
        for label, values in job.get('shell_groups', {}).items():
            key = 'SHELL_' + label
            _require(key not in groups, '补充分区标识重复')
            tags = _ids(values)
            groups[key] = 'shell', tags
            additional.update(tags)
        _require(additional == _ids(job.get('shell', [])), '补充分区与外形面清单不一致')
    for kind, tags in groups.values():
        _require(type(kind) is str and kind and tags and tags <= faces - refs, '分区面无效、越界或与基准面冲突')
    return groups


def _bore_rim_tags(ev, groups, refs, plan, item):
    """The D12 planar rim selects the lower cone ring, projected onto the top."""
    import WorkbenchCsvBoreMill as bm
    from WorkbenchCsvFrame import require_guard
    try:
        key = item['feature_id']
        feature, origin, base = bm.prove(plan, int(key[2:]))
        entry = feature['source']['conical_entry']
        rim, wall = origin['rim'], origin['face_tag']
        source = ev['source']
        nominal = ev['nominal_rim']
        require_guard(ev)
        if (bm.valid(item) and ev['feature'] == feature['id'] == key
                and feature == plan['original_hole_matches'][key]['feature']
                and groups[key] == ('blind_bore', {rim, wall, base})
                and entry['top_face_tag'] in refs and entry['face_tag'] == rim
                and ev['full']['part_tags'] == [plan['analysis']['body_tag']]
                and source == item['stages'][-1] and source['line'] == 512
                and source['nx_builder'] == ev['builder'] == 'PlanarMillingBuilder'
                and bm.uid(source) == ev['tool'] and not ev['raw_diagnostics']
                and 'segment' not in ev and ev['cycle_origin'] == origin
                and _ids(ev['geom_tags']) == {entry['small_edge_tag']}
                and bm.same(nominal['center'], origin['center'])
                and bm.close(nominal['radius_mm'], origin['diameter'] / 2)):
            # The upper ring touches a datum. It does not make that plane
            # part of the material-removal region.
            return {rim, wall}
    except (KeyError, ValueError, IndexError, TypeError, AttributeError, ArithmeticError, ImportError):
        pass
    return set()


def _csv_tags(ev, groups, refs, analysis):
    """A hole cycle can select the circular entrance edge rather than a face."""
    tags = _ids(ev.get('geom_tags', []))
    key = ev.get('feature')
    if key not in groups or tags <= groups[key][1]:
        return tags
    segment = (ev.get('segment') or {}).get('face_tag')
    if len(tags) != 1 or segment not in groups[key][1]:
        return set()
    edges = [e for e in analysis.get('edges', []) if e['tag'] in tags]
    if len(edges) != 1 or not edges[0].get('circular') or edges[0]['body_tag'] != analysis['body_tag']:
        return set()
    adjacent = _ids(edges[0]['face_tags'])
    owned = adjacent & groups[key][1]
    if len(adjacent) != 2 or len(owned) != 1 or not adjacent <= owned | refs:
        return set()
    sweep = (edges[0].get('arc_geometry') or {}).get('sweep_radians', 0)
    faces = {f['tag']: f for f in analysis['faces']}
    if (not isclose(sweep, tau, abs_tol=1.e-6) or faces[segment]['uf_type'] != 16
            or any(not tags <= set(faces[t]['edge_tags']) for t in adjacent)):
        return set()
    # A chamfered entry selects the rim above the cylinder. Require the
    # cone to be adjacent to that exact cylinder rather than any hole.
    rim, = owned
    if rim != segment:
        joint = set(faces[rim]['edge_tags']) & set(faces[segment]['edge_tags'])
        if faces[rim]['uf_type'] != 17 or len(joint) != 1 or not any(
                e['tag'] in joint and e['body_tag'] == analysis['body_tag']
                and e['circular'] and set(e['face_tags']) == {rim, segment}
                for e in analysis['edges']):
            return set()
    return owned | {segment}


def _exterior(plan, state, first, faces, refs):
    """Split a bound outside profile into disjoint ownership sets. Keep every original feature."""
    if not state.get('csv_frame'):
        return None
    import WorkbenchCsvChamfer as ch
    import WorkbenchCsvNotch as notch
    import WorkbenchCsvSlope as slope
    import WorkbenchCsvIsland as island
    import WorkbenchCsvFrame as frame
    from WorkbenchRegionPlan import exterior_chain
    lookup = plan.get('process_lookup') or {}
    items = lookup.get('items', [])
    if (len(items) != 1 or items[0].get('kind') != 'exterior'
            or not exterior_chain(plan)):
        return None
    item, = items
    analysis = plan['analysis']
    bound = plan['workbench_binding']['resources']
    table = item['source']['sha256']
    _require(table == bound['shape']['sha256'] and ch.eligible(bound, item), '外形原表与刀库不一致')
    if table == notch.HASH:
        spec = notch.model(analysis)
        expected = 'mv_notch', set(spec['walls'][2:5])
    elif table in slope.COLORS:
        spec = slope.model(plan, bound)
        expected = 'surface', {spec['surface']}
    else:
        spec = ch.edges(analysis)
        expected = None
    wall = _ids(spec['walls'])
    bevel = _ids(spec['slopes'])
    target = bevel if table == ch.EDGE else wall | bevel | ({spec['surface']} if 'surface' in spec else set())
    _require(_ids(item['face_tags']) == target and target <= faces and
             (not first or len(first) == 1 and next(iter(first.values())) == expected),
             '初识面与外形工序的面清单不一致')
    groups = dict(first)
    if expected and not groups:
        groups['EXTERIOR_DETAIL'] = expected
    if table != ch.EDGE:
        groups['SHELL_WALL'] = 'shell', wall - (expected[1] if expected else set())
    groups['SHELL_CHAMFER'] = 'shell', bevel
    _require(set().union(*(v[1] for v in groups.values())) == target and
             sum(len(v[1]) for v in groups.values()) == len(target), '外形分区不唯一')
    stages = item['stages']
    steps = [v for v in state['csv_frame']['steps'] if v.get('retained') is True]
    _require(len(steps) == len(stages) and [v['name'] for v in steps] == state['operations'][:len(steps)],
             '外形原表未完整执行或顺序改变')
    assignment = {}
    def link(ev, intended):
        frame.require_guard(ev)
        digest = ev['clsf_sha256']
        _require(type(digest) is str and len(digest) == 64 and all(c in '0123456789abcdef' for c in digest)
                 and ev['full']['part_tags'] == [analysis['body_tag']]
                 and _ids(ev['full']['guard_tags']) == _ids(steps[0]['full']['guard_tags']),
                 '工序回放刀位、加工实体或检查体不符')
        matched = [key for key, (_, tags) in groups.items() if tags and tags <= intended]
        _require(matched and set().union(*(groups[k][1] for k in matched)) == intended,
                 '切削范围未精确覆盖指定分区')
        assignment[ev['name']] = matched
    for ev, stage in zip(steps, stages):
        code = stage['process_type']
        tags = bevel if code == '603' else {spec['surface']} if code == '605' else wall
        _require(ev['feature'] == 'EXTERIOR' and ev['source'] == stage and ev['tool'] == ch.uid(stage)
                 and ev['builder'] == stage['nx_builder'] and _ids(ev['geom_tags']) == tags,
                 '外形工序来源、刀具或选面发生变化')
        # Z-level cleanup uses the complete part to compute a local rest region.
        link(ev, set(spec['walls'][2:5]) if code == '105' else tags)
    repairs = [v for v in state.get('repair', []) if v.get('retained') is True]
    if table == notch.HASH and repairs:
        repair, = repairs
        sweep = state['notch_ipw']
        _require(repair['feature_id'] == island.FEATURE and repair['source'] == island.RULE and
                 repair['name'] == island.OP and repair['tool'] == ch.uid(stages[0]) and
                 repair.get('builder') == 'CavityMillingBuilder' and
                 state['operations'][-1] == island.OP and sweep['retained'] is True and
                 state['final_verification'] == 'after', '缺口补铣来源不明')
        for key, label in (('initial','original'), ('repeat','uniform_before'), ('after','after'), ('fine','uniform_after')):
            stamp = state[label]
            island.accepted(stamp)
            _require(sweep[key]['mesh'] == stamp['mesh']['file_sha256'] == stamp['residual']['mesh_sha256'],
                     '缺口补加工引用的网格不同')
        both = set(map(tuple, sweep['initial']['hits'])) & set(map(tuple, sweep['repeat']['hits']))
        _require(len({k for i,j,k in both}) >= 2 and not any(
            sweep[k]['hits'] or sweep[k]['ambiguous'] for k in ('after','fine')), '缺口余料交叉核对不完整')
        link(repair, expected[1])
    _require(list(assignment) == state['operations'], '存在未核对的外形附加工序')
    # Update only the local reference set after every assignment has been checked.
    refs.difference_update(target)
    return groups, assignment, repairs


def _direct_multiview_hole(key, kind, tags, names, plan, state, info, job):
    """The original multiview job manifests only P5 regions. Its P4 holes
    have a separate two-step manifest in the lookup and the drill rows.
    Reconcile both with the retained operations; never infer confirmation.
    """
    from WorkbenchMultiside import setups, Z
    from WorkbenchStations import direction

    side = kind == 'radial_through_bore'
    if (not side and kind != 'countersunk_through_bore') or len(names) != 2:
        return False
    if ('strategy' in job or key in job['links'] or key in job['confirmed'] or not job['items']
            or any(v['level'] != 'P5' or v['feature_id'] == key for v in job['items'])
            or any(names.intersection(v) for v in job['links'].values())):
        return False
    lookup = plan['process_lookup']
    item, = (v for v in lookup['items'] if v['feature_id'] == key)
    row, = (v for v in state['rows'] if v['feature_id'] == key)
    stages = item['stages']
    expected = ['SPOT_DRILLING', 'DRILLING'] if side else ['DRILLING', 'COUNTERSINKING']
    dims = item['dimensions']
    if (item['level'] != 'P4' or item['state'] != 'recipe' or item['thread_data'] or row['thread']
            or row['status'] != 'PATH' or row['dimensions'] != dims or row['stages'] != stages
            or any(v['kind'] != kind or _ids(v['face_tags']) != tags for v in (item, row))
            or [v['subtype'] for v in stages] != expected or len(row['native']) != len(stages)):
        return False
    wall, = dims['seed_face_tags']
    if 'bound_bores' in job:
        # The submitted CAM feature owns the complete face set. The FBM
        # editor created by each drilling operation is a separate NX object.
        bound = {int(t): i for t, i in job['bound_bores'].items()}
        ident = bound.get(wall)
        if (len(bound) != len(job['bound_bores']) or type(ident) is not int or ident <= 0
                or {t for t, i in bound.items() if i == ident} != tags):
            return False
    rim = None
    if not side:
        rim, = dims['cone_face_tags']
    axis = direction(dims['access_axis']) if side else Z
    bore, = row['segments']
    if (tags != _ids([wall] if side else [wall, rim]) or bore['face_tag'] != wall
            or direction(bore['axis']) != axis or direction(row['axis']) != axis):
        return False

    # Indexed P4 side holes share the back support. A manual side remount
    # belongs to the P5 manifest and cannot be recovered by this branch.
    layout = setups(lookup['context'], direction(job['axes'][-1]))
    if (not layout or len(job['fixtures']) != len(layout)
            or [direction(a) for a in job['axes']] != [v['axis'] for v in layout]):
        return False
    guards = {}
    for fixture, placement in zip(job['fixtures'], layout):
        guard = fixture['guard_tag']
        if (direction(fixture['axis']) != placement['axis'] or direction(fixture['support']) != placement['support']
                or type(fixture['station']) is not int or fixture['station'] != placement['station']
                or type(guard) is not int or guard <= 0 or guards.setdefault(fixture['station'], guard) != guard):
            return False
    if len(set(guards.values())) != len(guards):
        return False
    station = 2 if side else 1
    placement = layout[-1 if side else 0]
    support = placement['support']
    if placement['axis'] != axis or placement['station'] != station:
        return False
    ordered = [n for n in state['operations'] if n in names]
    group, = (v for v in info['stations'] if names.intersection(v['operations']))
    if (type(group['ordinal']) is not int or group['ordinal'] != station or direction(group['support']) != support
            or [n for n in group['operations'] if n in names] != ordered):
        return False
    motion = state[state['final_verification']]['motion']['operations']
    for i, (op, stage, name) in enumerate(zip(row['native'], stages, ordered), 1):
        ev, = (v for v in op['attempts'] if v.get('retained') is True)
        seg, native, read = ev['segment'], ev['native_feature'], motion[name]
        moves = read['single_moves']
        drill = stage['subtype'] == 'DRILLING'
        if (op['status'] != 'CHECKED' or any(v['index'] != i or v['name'] != name or v['stage'] != stage
                                           for v in (op, ev))
                or type(ev['guard_tag']) is not int or ev['guard_tag'] != guards[station]
                or ev['native_builder'] != 'HoleDrillingBuilder'
                or ev['adapter'] != ('hole_making/DRILLING' if drill else 'hole_making/SPOT_DRILLING')
                or native['type'] != ('NXHOLE' if drill else 'NXHOLECENTER')
                or native['face_tag'] != wall or seg['face_tag'] != wall or seg.get('rim') != rim
                or direction(ev['setup_axis']) != axis or any(direction(v['axis']) != axis for v in (ev, seg, read))
                or any(direction(v.get('backing', axis)) != support for v in (seg, read))
                or ev['motion_readback'] != moves or direction(moves['axis']) != axis
                or moves['source'] != 'NX SingleMoves' or moves['return_verified'] is not True
                or any(read[k] is not True for k in ('axis_match', 'reached', 'clear', 'within_flute', 'ptp_match'))):
            return False
    return True


def _paths(state, info, groups, refs, job, issues, plan, exterior=None, checks=None):
    analysis = plan['analysis']
    order = state['operations']
    active = _ids(order, names=True)
    _require(order == info['operations'], '计划工序与当前工程顺序不符')
    replay = info['replay']
    passed = _ids(replay['passed'], names=True)
    _require(passed <= active, '回放中出现本批以外工序')
    pending = set(replay['pending']) | set(replay['transient'])
    retained = {}
    direct = defaultdict(set)
    reference_links = defaultdict(set)
    inconsistent = set()

    def record(ev, key=None, tags=None, *, stock=False):
        if not stock and ev.get('retained') is not True:
            return
        name = ev['name']
        length = ev.get('length')
        if name not in active or type(length) not in (float, int) or not isfinite(length) or length <= 0:
            issues.append('工序未保留或无正刀路长度 · ' + str(name))
            return
        _require(name not in retained, '同一道工序有多条保留记录')
        retained[name] = ev
        if name not in passed or name in pending:
            return
        if exterior and name in exterior[1]:
            for owner in exterior[1][name]:
                direct[owner].add(name)
            return
        if key is not None:
            if key in groups and tags and tags <= groups[key][1]:
                direct[key].add(name)
            else:
                issues.append('工序与分区面不一致 · ' + name)
                inconsistent.add(name)
        elif tags:
            # Some freeform operations have no feature key. Exact and unique
            # face-set equality is sufficient for linkage. Partial overlaps
            # are warnings only and never establish a link here.
            matched = [k for k, (_, group) in groups.items() if tags == group]
            if len(matched) == 1:
                direct[matched[0]].add(name)
            for tag in tags & refs:
                reference_links[tag].add(name)

    for row in state.get('rows', []):
        if row.get('status') == 'PATH':
            for op in row['native']:
                for ev in op['attempts']:
                    record(ev, row['feature_id'], _ids(row['face_tags']))
    for ev in state.get('auxiliary', []):
        record(ev, ev.get('feature'), _ids(ev.get('face_tags', [])))
    bores = {}
    if state.get('csv_frame'):
        import WorkbenchCsvBoreMill as bm
        for item in (plan.get('process_lookup') or {}).get('items', []):
            if item.get('kind') == 'blind_bore' and bm.group(item):
                _require(item['feature_id'] not in bores, '重复的盲孔原表归属')
                bores[item['feature_id']] = item
    for ev in state.get('csv_frame', {}).get('steps', []):
        if ev.get('retained') is True:
            key = ev.get('feature')
            if key in bores and ('nominal_rim' in ev or ev.get('builder') == 'PlanarMillingBuilder'
                                or (ev.get('source') or {}).get('line') == 512):
                tags = _bore_rim_tags(ev, groups, refs, plan, bores[key])
            else:
                tags = _csv_tags(ev, groups, refs, analysis)
            record(ev, key, tags)
    if exterior:
        for ev in exterior[2]:
            record(ev)
    if state.get('stock'):
        record(state['stock'], stock=True)
    usable = (set(retained) & passed) - pending - inconsistent
    if active - usable:
        issues.append('缺保留记录或独立回放未通过 %d 道' % len(active - usable))
    links = job.get('links', {})
    cross = set()
    for row in checks or ():
        if not set(row['operations']) <= usable or row['key'] in info['held']:
            issues.append('附加复查缺完整工序 · ' + row['label'])
            row['confirmed'] = False
        cross.add(row['key'])
    if set(links) - groups.keys() - cross:
        issues.append('存在未知分区的工序关联')
    rows = []
    for key, (kind, tags) in groups.items():
        # For indexed strategies the operation manifest is authoritative.
        # A partial set of retained steps does not establish the entire link.
        names = _ids(links.get(key, []), names=True) if job else direct[key]
        if job and key not in links and direct[key] and direct[key] <= usable:
            try:
                if _direct_multiview_hole(key, kind, tags, direct[key], plan, state, info, job):
                    names = direct[key]
            except (KeyError, ValueError, TypeError, AttributeError, IndexError):
                # Incomplete secondary manifest: keep this region unlinked.
                # The mismatch below is reported without dropping other regions.
                pass
        complete = bool(names) and names <= usable and key not in info['held']
        if key in bores:
            # Four retained steps cannot stand in for a missing/invalid rim.
            actual = [retained[n].get('source') for n in order if n in names and n in usable]
            complete = complete and len(actual) == 5 and actual == bores[key]['stages']
        if exterior:
            required = {name for name, keys in exterior[1].items() if key in keys}
            complete = complete and names == required and 'EXTERIOR' not in info['held']
        confirmed = job.get('confirmed', {}).get(key)
        _require(confirmed is None or type(confirmed) is bool, '区域复核值无效')
        if job and not direct[key] <= names:
            issues.append('直接工序与分区关联不一致 · ' + key)
            complete = False
        rows.append(dict(feature_id=key, kind=kind, face_tags=sorted(tags),
                         operations=[n for n in order if n in names and n in usable],
                         linked=complete, region_confirmed=confirmed))
    return rows, reference_links, sorted(active - usable)


def _overlap(state, info, rows, faces):
    """Intersect retained operation footprints *within this session*.

    Explicit local face sets take precedence over wider manifest assignments.
    A manifest entry without a local selection is region-level evidence only.
    Keep unverified selections visible but never credit them as machining.
    """
    order = state['operations']
    active = set(order)
    by_face = defaultdict(lambda: defaultdict(set))
    by_name = defaultdict(list)
    by_tag = defaultdict(set)
    for row in rows:
        for tag in row['face_tags']:
            by_tag[tag].add(row['feature_id'])
        for name in row['operations']:
            by_name[name].append(row)
    explicit = set()

    def observe(ev, tags, owner=None):
        name = ev.get('name')
        if ev.get('retained') is not True or name not in active:
            return
        for tag in set(tags) & faces:
            explicit.add(name)
            ids = {r['feature_id'] for r in by_name[name] if tag in r['face_tags']}
            if owner:
                ids.add(owner)
            by_face[tag][name].update(ids or by_tag[tag] or {'未归属'})

    for item in state.get('rows', ()):
        for native in item.get('native', ()):
            for ev in native.get('attempts', ()):
                observe(ev, ev.get('face_tags') or item.get('face_tags') or (), item.get('feature_id'))
    for ev in state.get('auxiliary', ()):
        observe(ev, ev.get('face_tags') or (), ev.get('feature'))
    for name, assigned in by_name.items():
        if name not in explicit:
            for row in assigned:
                for tag in row['face_tags']:
                    by_face[tag][name].add(row['feature_id'])

    # Group identical intersections by their operation / feature incidence.
    # Two logical regions pointing at a single path are not two cuts.
    groups = defaultdict(list)
    for tag, owners in sorted(by_face.items()):
        if len(owners) >= 2:
            incidence = tuple((n, tuple(sorted(owners[n]))) for n in order if n in owners)
            groups[incidence].append(tag)
    mounts = {}
    bundled = info.get('stations') or []
    if bundled:
        # Early multiview receipts only recorded station ordinals. Preserve
        # missing assignment evidence as unknown; never invent a program ID
        # or use the display ordinal to attach a missing P4/P5 link.
        legacy = not info.get('program') and all('id' not in g for g in bundled)
        assigned = [n for g in bundled for n in g['operations']]
        if legacy:
            selected = _ids(assigned, names=True)
            _require(assigned == [n for n in order if n in selected]
                     and all(type(g.get('ordinal')) is int and g['ordinal'] == i
                             for i, g in enumerate(bundled, 1)), '旧装夹序号或已归属工序顺序不一致')
        else:
            _require(assigned == order, '重叠复核的装夹与工序顺序不一致')
            _ids((g['id'] for g in bundled), names=True)
        for g in bundled:
            station = '旧装夹序号 %d' % g['ordinal'] if legacy else g['id']
            support = g.get('support')
            if support is not None:
                _require(len(support) == 3 and all(type(x) in (float, int) and isfinite(x) for x in support)
                         and abs(sum(x*x for x in support)-1.) < 3.e-6, '重叠复核的支承方向无效')
            for n in g['operations']:
                mounts[n] = (station, tuple(support) if support is not None else None)
    overlaps = []
    for incidence, tags in groups.items():
        names = [n for n, ids in incidence]
        stations = [mounts.get(n, (None, None)) for n in names]
        if any(station is None for station, _ in stations):
            relation = 'unknown'
        elif len(set(stations)) == 1:
            relation = 'same_station'
        elif any(vec is None for _, vec in stations):
            relation = 'unknown'
        elif len({vec for _, vec in stations}) == 1:
            relation = 'same_support'
        else:
            relation = 'cross_support'
        overlaps.append(dict(scope=relation, face_tags=tags, operations=names,
                             feature_ids=sorted({x for _, ids in incidence for x in ids}),
                             assignments=[dict(operation=n, feature_ids=list(ids), station=station,
                                               support=list(vec) if vec is not None else None,
                                               source='selection' if n in explicit else 'region')
                                          for (n, ids), (station, vec) in zip(incidence, stations)]))
    return overlaps


def overlap_html(audit, info):
    """A shared assignment is never a swept-volume verdict or a deletion request."""
    from html import escape
    overlaps = audit.get('overlap_regions')
    if overlaps is None:
        return ''
    if not overlaps:
        return '<p>本批记录中未见同面多道工序。未记录选面的刀路仍需复核。</p>'
    captions = dict(unknown='支承待核', same_station='同次装夹',
                    same_support='同向支承、不同装夹', cross_support='不同支承')
    labels = info.get('labels', {})
    cells = []
    for item in overlaps:
        rows = []
        for a in item['assignments']:
            name = a['operation']
            role = '选面' if a['source'] == 'selection' else '区域关联'
            rows.append('%s · %s · %s（%s）' % (escape(a['station'] or '装夹待核'),
                        escape('、'.join(a['feature_ids'])), escape(labels.get(name, name)), role))
        cells.append('<tr><td>%s</td><td>%s</td><td>%s</td></tr>' %
                     (captions[item['scope']], '、'.join(str(int(t)) for t in item['face_tags']), '<br>'.join(rows)))
    return ('<details class="review" style="background:#fff4c4;color:#694300;padding:10px">'
            '<summary>同面工序待核 · %d 组交集，所有工序已保留</summary>'
            '<p>同一面涉及多道工序，可能是粗精分工、分层清根或两侧孔口处理。'
            '请结合在制品和实际刀位复核。区域关联仅表示分工，不能证明重复切削。</p>'
            '<table><tr><th>装夹关系</th><th>本批面标记</th><th>装夹 · 特征 · 工序及依据</th></tr>%s</table>'
            '</details>') % (len(overlaps), ''.join(cells))


def multiside_links(plan, state, info):
    """Use the same ownership, retention and replay checks for the feature table.

    This projection reads no offset data. A region declaration or the name
    of an operation in the current part alone cannot establish the link.
    """
    try:
        faces, first, refs, gaps = _geometry(plan, info)
        _review_evidence(plan, gaps, [])
        job = state['multiside']
        groups = _regions(first, faces, refs, job, plan.get('process_lookup') or {})
        rows, _, _ = _paths(state, info, groups, refs, job, [], plan)
        return {r['feature_id']: r['operations'] for r in rows if r['linked']}
    except (KeyError, ValueError, IndexError, TypeError, AttributeError, ArithmeticError):
        return None


def _probes(state, faces, issues):
    # The per-face data in stages.json is the primary raw offset. A second
    # aggregate count is not per-face evidence and cannot overwrite raw hits.
    stage = state.get(state.get('final_verification'), {})
    raw = stage.get('residual') or {}
    mesh = stage.get('mesh', {}).get('file_sha256')
    if not raw:
        issues.append('无主档逐面采样回执')
        return set(), set()
    _require(isinstance(mesh, str) and re.fullmatch('[0-9a-f]{64}', mesh) and raw['mesh_sha256'] == mesh,
             '原始探测与最终 IPW 网格不一致')
    return _per_face(raw, faces, issues)


def _per_face(raw, faces, issues):
    samples = set()
    seen = set()
    flagged = set()
    count = stock = missing = 0
    for key, data in raw['faces'].items():
        tag = int(key)
        _require(str(tag) == str(key) and tag in faces and tag not in seen, '采样面不属于当前实体或重复')
        seen.add(tag)
        n = data['count']
        _require(type(n) is int and n >= 0, '逐面采样数量无效')
        for values in (data['stock'], data['missing']):
            _require(len(values) == len(set(values)) and all(type(i) is int and 0 <= i < n for i in values),
                     '偏差点索引越界或重复')
        count += n
        stock += len(data['stock'])
        missing += len(data['missing'])
        if n:
            samples.add(tag)
        if data['stock'] or data['missing']:
            flagged.add(tag)
    _require((raw['face_count'], raw['sample_count'], raw['stock'], raw['missing']) ==
             (len(raw['faces']), count, stock, missing), '逐面探测与汇总数不符')
    if raw['boundary_or_nonmanifold_edges']:
        issues.append('原始网格存在异常边')
    return samples, flagged


def _final_offsets(folder, state, faces):
    """Surface probes must come from a single final native workpiece."""
    import hashlib
    import json
    from pathlib import Path
    from WorkbenchP4 import probe_offset
    from WorkbenchRecut import fine

    phase = state['final_verification']
    _require(phase in ('original', 'cleanup'), '多面加工缺最终实体阶段')
    stage = state[phase]
    root = Path(folder) / phase
    primary = stage['residual']
    mesh = stage['mesh']['file_sha256']
    with (root / 'final_ipw.json').open('rb') as stream:
        _require(hashlib.file_digest(stream, 'sha256').hexdigest() == mesh, '最终网格文件已变化')
    def load(name):
        return json.loads((root / name).read_bytes())

    _require(load('comparison.json') == primary and primary['offset_mm'] == probe_offset({'planar_probe': True}),
             '多面加工主档未对应最终采样')
    secondary = fine(Path(folder), phase, primary)
    clean = set(faces)
    for scan in (primary, secondary):
        alerts = []
        sampled, flagged = _per_face(scan, faces, alerts)
        _require(not alerts and type(scan['triangles']) is int
                 and scan['triangles'] == stage['mesh']['triangles'] > 0 and scan['mesh_sha256'] == mesh,
                 '双档材料网格不一致或存在异常边')
        clean.intersection_update(sampled - flagged)
    return primary, secondary, clean


def _hole_evidence(folder, state, faces, rows, *, flange=False):
    """Surface offsets cannot detect a membrane across a through hole.
    Require the matching triangle projection on the same axial interval.
    """
    from pathlib import Path
    import json
    from WorkbenchPassages import hole_spec
    from WorkbenchRecut import FINE
    primary, _, clean = _final_offsets(folder, state, faces)
    mesh = primary['mesh_sha256']
    root = Path(folder) / state['final_verification']
    def load(name):
        return json.loads((root / name).read_bytes())
    request = load('passages.json')
    reply = load('passage_results.json')
    keys = [v['feature_id'] for v in request['holes']]
    _ids(keys, names=True)
    _require(reply['mesh_sha256'] == mesh and request['margin_mm'] == FINE
             and reply['holes'] == state['passages'] and keys == [v['feature_id'] for v in reply['holes']],
             '逐孔贯通记录与最终网格、检测范围或孔序不一致')
    answers = {}
    for row in rows:
        key = row['feature_id']
        source, = (v for v in state['rows'] if v['feature_id'] == key)
        if flange and row['kind'] == 'cone_bottom_bore':
            # The cone must survive on both offsets. It is not a through hole.
            tags = set(row['face_tags'])
            _require(len(tags) == 2 and tags == set(source['dimensions']['cone_face_tags']
                                                   + source['dimensions']['seed_face_tags'])
                     and key not in keys, '盲孔缺底锥或被误列入贯通孔')
            answers[key] = tags <= clean
            continue
        spec = hole_spec(source, not flange)
        index = keys.index(key)
        hit = reply['holes'][index]
        diameter = spec['diameter']
        clear = hit['clear_diameter_mm']
        _require(spec == request['holes'][index] and hit['diameter_mm'] == diameter
                 and len(spec['axis']) == len(spec['center']) == 3
                 and all(isfinite(x) for x in spec['center'])
                 and hit['radial_margin_mm'] == FINE and type(hit['passed']) is bool
                 and type(clear) in (float, int) and isfinite(clear) and clear >= 0
                 and isfinite(diameter) and diameter > 2*FINE and hit['passed'] == (clear/2 >= diameter/2-FINE),
                 '孔段或净孔径判据不一致 · ' + key)
        answers[key] = hit['passed'] and set(row['face_tags']) <= clean
    return answers


def _flange_links(folder, state, info, faces, rows, pending, issues):
    import WorkbenchCutWitness as witness
    shell = [r for r in rows if r['kind'] == 'shell']
    # One sidewall can have a nominal owner and a later recut. An explicit
    # recut tag alone does not account for the rest of that wall.
    declared = {r['feature_id']: set(r['operations']) for r in shell}
    for row in shell:
        row.update(linked=False, operations=[], region_confirmed=None)
    errors = (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError)
    holes = [r for r in rows if r['kind'] != 'shell' and r['linked']]
    try:
        answers = _hole_evidence(folder, state, faces, holes, flange=True)
        for row in holes:
            row['region_confirmed'] = answers[row['feature_id']]
    except errors:
        issues.append('孔区双档或贯通证据不完整')
    try:
        _require(folder is not None and not pending and not info['held']
                 and not info.get('warnings'), '存在待核工序')
        scans, selected = witness.read(folder, state, faces, _per_face)
    except errors as exc:
        detail = str(exc) if isinstance(exc, ValueError) else '缺少有效回执'
        issues.append('逐道毛坯变化待核 · ' + detail)
        return
    for row in shell:
        try:
            tag, = row['face_tags']
            removed = witness.transitions(tag, scans, selected, state['operations'])
            names = [step['operation'] for step in removed]
            _require(declared[row['feature_id']] <= set(names), '显式关联与实测去料不一致')
            row.update(operations=names, linked=True, region_confirmed=True, cut_samples=removed)
        except errors as exc:
            issues.append(row['feature_id'] + ' · ' + (str(exc) if isinstance(exc, ValueError) else '去料待核'))


def _web_checks(plan, state, groups, refs, scans):
    """Support and root checks overlap previously counted faces by design."""
    import WorkbenchWeb as web
    job = state['multiside']
    side = {tuple(v['dimensions']['access_axis']) for v in job['items']
            if v['kind'] == 'radial_through_bore'}
    layout = web.plan(plan, job, side)
    _require(web.matches(layout, job['web']), '腹板或肩根与优化后的工件不符')
    web.check_chain(state)
    links, confirmed = {}, {}
    web.evidence(job, scans, links, confirmed)
    result = []
    def append(key, title, tags):
        _require(key not in groups and links[key] == job['links'][key]
                 and job['confirmed'][key] is confirmed[key], '复查范围或结果变化 · ' + key)
        result.append(dict(key=key, label=title, face_tags=sorted(_ids(tags)),
                           operations=links[key], confirmed=confirmed[key]))
    for root in layout['roots']:
        tag, floor = root['tag'], root['floor']
        _require(tag in groups['SHELL_外轮廓侧壁'][1] and floor in groups['SHELL_台肩底面'][1],
                 '肩根未归入侧壁与台肩')
        name = web.END[tuple(root['axis'])]
        append('SHOULDER_' + str(root['edge']), name + '（' + web.META[name] + '复查）', [tag, floor])
    _require(set(layout['rear']) <= refs and layout['top'][0] in refs
             and set(layout['top'][1:]) == set(job['shell_groups'].get('外缘斜面', [])),
             '顶面或背面未对应基准面')
    append('WEB_TOP', 'TOP_CHECK（顶面复查）', layout['top'])
    append('WEB_REAR', 'REAR_CHECK（背面复查）', layout['rear'])
    _require(len({r['key'] for r in result}) == len(result), '复查标识冲突')
    return result


def _web_offsets(folder, state, faces, rows, issues):
    """Supplement assigned steps with per-face observations. A roughing pass
    leaving allowance may change volume without crossing either probe offset.
    """
    import WorkbenchCutWitness as witness
    try:
        scans, indices = witness.read(folder, state, faces, _per_face)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError, OSError):
        issues.append('腹板逐道毛坯记录不完整，保留原工序关联')
        return
    for row in rows:
        if row['kind'] != 'shell' or not row['linked'] or row['region_confirmed'] is not True:
            continue
        try:
            removed = []
            for tag in row['face_tags']:
                for v in witness.transitions(tag, scans, indices, state['operations']):
                    _require(v['operation'] in row['operations'], '采样变化出现在未关联工序')
                    removed.append(dict(v, tag=tag))
            row['cut_samples'] = removed
        except ValueError as exc:
            issues.append(row['feature_id'] + ' · ' + str(exc))


def _legacy_report(folder, info):
    """Only reproduce a pre-overlap report bound to the original receipt.

    Datum replays compare the entire historical payload. New reports and
    tampered files must never silently opt out of the intersection check.
    """
    import hashlib
    import json
    from pathlib import Path
    if folder is None or not info.get('coverage_sha256'):
        return False
    try:
        raw = (Path(folder)/'coverage.json').read_bytes()
        return (hashlib.sha256(raw).hexdigest() == info['coverage_sha256']
                and 'overlap_regions' not in json.loads(raw))
    except (ValueError, OSError):
        return False


def _audit(plan, state, info, folder=None):
    faces, first, refs, initial_gaps = _geometry(plan, info)
    issues = []
    _review_evidence(plan, initial_gaps, issues)
    job = state.get('multiside') or {}
    exterior = None if job else _exterior(plan, state, first, faces, refs)
    groups = exterior[0] if exterior else _regions(first, faces, refs, job, plan.get('process_lookup') or {})
    flange = None
    if not exterior and not job and 'stock_steps' in state:
        import WorkbenchCutWitness as witness
        try:
            flange = witness.flange_regions(plan, state, groups, refs, initial_gaps)
            groups.update(flange)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError):
            issues.append('外形轮廓与当前实体或孔区不符，保留未归属面')
    checks = []
    if job.get('web'):
        try:
            checks = _web_checks(plan, state, groups, refs, _final_offsets(folder, state, faces)[:2])
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError, OSError):
            issues.append('肩根、顶面或背面复查与几何、刀路或双档材料不符')
    rows, aux, pending = _paths(state, info, groups, refs, job, issues, plan, exterior, checks)
    if any(not r['confirmed'] for r in checks):
        issues.append('存在未通过的附加区域复查')
    elif checks and not pending and 'stock_steps' in state:
        _web_offsets(folder, state, faces, rows, issues)
    sampled, flagged = _probes(state, faces, issues)
    if flange:
        _flange_links(folder, state, info, faces, rows, pending, issues)
    if folder is not None and job and 'strategy' not in job:
        # A P5 region missing evidence must never be promoted by a P4 scan.
        direct = [r for r in rows if r['linked'] and r['region_confirmed'] is None
                  and r['feature_id'] not in job.get('links', {})
                  and r['kind'] in ('countersunk_through_bore', 'radial_through_bore')]
        if direct:
            try:
                answers = _hole_evidence(folder, state, faces, direct)
            except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError):
                issues.append('逐孔双档材料或贯通记录不完整，保留待核')
            else:
                for row in direct:
                    row['region_confirmed'] = answers[row['feature_id']]
    owned = Counter(tag for _, tags in groups.values() for tag in tags)
    shared = {t for t, n in owned.items() if n > 1}
    missing = faces - refs - owned.keys()
    incomplete = [row for row in rows if not row['linked']]
    unlinked = {t for row in incomplete for t in row['face_tags']}
    if missing:
        issues.append('分区后仍有 %d 面未归属' % len(missing))
    if incomplete:
        issues.append('无完整工序关联 %d 项' % len(incomplete))
    if shared:
        issues.append('分区共享 %d 面，按面去重' % len(shared))
    if sampled != faces:
        issues.append('主档未采样 %d 面' % len(faces - sampled))
        for row in rows:
            if row['region_confirmed'] is True and not set(row['face_tags']) <= sampled:
                # region_confirmed records the manifest's separate declaration.
                # Neither that declaration nor linked fills a missing probe.
                issues.append('区域标记已确认但缺逐面主档采样，材料结果待核 · ' + row['feature_id'])
    if (job or flange) and any(r['region_confirmed'] is not True for r in rows):
        issues.append('部分区域缺双档确认或仍待核')
    counts = dict(total_faces=len(faces), initial_features=len(first), initial_unassigned=len(initial_gaps),
                  features=sum(r['kind'] != 'shell' for r in rows),
                  shell_groups=sum(r['kind'] == 'shell' for r in rows),
                  linked_regions=len(rows)-len(incomplete), region_faces=len(owned),
                  reference_faces=len(refs), unassigned_faces=len(missing),
                  unlinked_faces=len(unlinked), sampled_faces=len(sampled), raw_flagged_faces=len(flagged))
    summary = ('几何 %d 项 + 补充分区 %d 组 · 工序关联 %d/%d 项 · 分区 %d 面、基准 %d 面、未归属 %d 面'
               ' · 主档采样 %d/%d 面，原始偏差涉及 %d 面 · 关联不证明实际切除' % (
                   counts['features'], counts['shell_groups'], counts['linked_regions'], len(rows),
                   len(owned), len(refs), len(missing), len(sampled), len(faces), len(flagged)))
    if issues:
        summary += ' · 追溯待核 %d 项' % len(issues)
    extra = {}
    if not _legacy_report(folder, info):
        overlaps = _overlap(state, info, rows, faces)
        if overlaps or info.get('stations'):
            extra['overlap_regions'] = overlaps
        if overlaps:
            summary += ' · 同面工序待核 %d 组（均保留）' % len(overlaps)
    return dict(schema=SCHEMA, available=True, summary=summary, production_release=False, **extra,
                **({'cross_checks': checks} if checks else {}),
                part_tag=plan['analysis']['part_tag'], body_tag=plan['analysis']['body_tag'],
                counts=counts, regions=rows, initial_unassigned_face_tags=sorted(initial_gaps),
                reference_face_tags=sorted(refs), shared_face_tags=sorted(shared),
                reference_links=[dict(tag=t, operations=sorted(aux[t])) for t in sorted(aux)],
                unassigned_face_tags=sorted(missing), unlinked_face_tags=sorted(unlinked),
                sampled_face_tags=sorted(sampled), unsampled_face_tags=sorted(faces - sampled),
                raw_flagged_face_tags=sorted(flagged), unverified_operations=pending, issues=issues)


def audit(plan, state, info, *, folder=None):
    """Return a JSON-ready report only. Never mutate the plan, review or release status."""
    try:
        return _audit(plan, state, info, folder)
    except (KeyError, ValueError, IndexError, TypeError, AttributeError, ArithmeticError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else '回执字段缺失或格式不符'
        return dict(schema=SCHEMA, available=False, production_release=False,
                    summary='面与工序追溯待核 · ' + reason, issues=[reason])
