"""Read-only, metric checklist for the custom single-lip gun-drill envelope.

The caller appends SOURCES only for a nonempty review. Neither the catalogue
digest nor a matching NX builder establishes a physical assembly or a recipe.
"""
import math

import WorkbenchCatalogCutters as catalog


_SPEC = catalog.spec('CUSTOM_FLAT_D8')
_DIMS = _SPEC['dimensions_mm']
SOURCES = (
    _SPEC['source'],  # DME N-126: nearly flat, full-flat grind by arrangement
    'https://dmetool.com/technical-support-2/all-about-gundrilling/gundrilling-machines-and-more/',
    'https://www.dmetool.com/wp-content/uploads/2025/04/66feedsandspeeds2.pdf',
    'https://www.dmetool.com/wp-content/uploads/2024/12/Drill_Masters_Price-Book_2025.pdf#page=4',
    'https://www.botek.de/online-shop/einlippenbohrer/',
)


def _positive(value):
    # Same finite input bounds as WorkbenchProcessLimits. Reject bool, strings,
    # missing fields and extreme magnitudes before computing a ratio.
    return type(value) in (int, float) and 1.e-100 <= value <= 1.e100


def review(record) -> list[str]:
    """Return unresolved checks only, keyed like WorkbenchProcessLimits.assess."""
    if not isinstance(record, dict):
        return []
    identity = record.get('tool_id')
    if identity not in (_SPEC['selected_id'], _SPEC['catalog_code']):
        return []
    notes = ['定制单刃枪钻仅供试算，缺厂家实刀图和总成验收依据，禁止据此放行']
    if identity == _SPEC['catalog_code']:
        notes.append('仅有定制刀目录号，缺完整来源标识，须核对刀具版本')

    depth = record.get('depth')
    d = record.get('d')
    if _positive(depth):
        ratio = '（%.8gD）' % (depth/d) if _positive(d) else ''
        notes.append('全深按孔口至平底核对，工序深度 %.8g mm%s，不能扣除先导孔或台阶深度' % (depth, ratio))
        if d == _DIMS['D'] and depth > 40*d:
            notes.append('botek 702002134 标称 40D 仅 %g mm，低于该孔全深，不能替代' % (40*d))
        for field, label in (('reach', '有效钻深'), ('stickout', '悬伸')):
            value = record.get(field)
            if not _positive(value):
                notes.append('缺实物%s，无法确认到达平底及夹持净空' % label)
            elif value <= depth:
                notes.append('%s %.8g mm 未超过全深，需核对行程和夹持净空' % (label, value))
    else:
        notes.append('缺有效全深，须从孔口核定平底位置，再核对实物有效钻深及悬伸')

    # A numeric readback match means agreement with the model only. This
    # epsilon handles floating point conversion of the NX angle, not tolerance.
    model = (('d', _DIMS['D']), ('fl', _DIMS['FL']), ('length', _DIMS['L']),
             ('flutes', _SPEC['teeth']), ('point_angle', _SPEC['point_angle']))
    conflicts = [key for key, target in model if not _positive(record.get(key))
                 or not math.isclose(record[key], target, rel_tol=0., abs_tol=1.e-6)]
    if conflicts:
        notes.append('枪钻几何缺失或与定制包络不符，核对 ' + '、'.join(conflicts))
    notes.extend([
        '几何须核实 180° 全平底、中心残芯和钻实心能力。DME N-126 近似平底刃型需另核全平磨法',
        'FL 为刀头和刀管包络，总长与 FL 均不能证明有效钻深。核对驱动柄、夹持及无支撑长度',
        '导向须查导套或先导孔的实测直径间隙、圆柱深度、同轴度和底形，锥底须核对枪钻外角',
        '机床须验证低速导入、孔内转速切换、供液时序、退刀降速及长刀防甩支承',
        '冷却须核实主轴高压内冷的压力、流量、过滤和回屑通道，冷却开关不能证明供液能力',
        '按材料牌号、硬度、交叉孔加工顺序及刀厂工况复核每转进给，不能沿用普通钻削参数',
    ])
    return notes


# Extra observations from the retained operations only. Keep the ordinary
# preflight checklist unchanged. A witnessed return to clearance says nothing
# about spindle sequencing, coolant delivery or physical tool suitability.
_PREFIX = '枪钻联核 · '
_INVALID = (KeyError, IndexError, AttributeError, TypeError, ValueError, OverflowError)


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _index(audit, state, path):
    import WorkbenchNativeDrill as native
    return native.clsf_index(audit, state, path.read_bytes())


def _retained(row):
    for event in row['native']:
        for step in event['attempts']:
            if step.get('retained') is True:
                _check(event['name'] == step['name'] and event['status'] == 'CHECKED',
                       '保留工序绑定不一致')
                yield step


def _matches(a, b):
    return _positive(a) and _positive(b) and abs(a-b) < 1.e-6


def _drill(index, row, step):
    """Use the same NX SingleMoves checker as the geometric motion audit."""
    import WorkbenchNativeDrill as native
    key = step['name']
    pos, record, block = index[key]
    seg = step['segment']
    dims = row['dimensions']
    _check(record['name'] == key and step['tool'] == record['tool_id'] and
           step['native_builder'] == record['builder'] == 'HoleDrillingBuilder' and
           step['stage']['subtype'] == record['subtype'] == 'DRILLING' and
           seg['face_tag'] in row['face_tags'] and
           math.dist(seg['center'], dims['entry_center_mm']) < 1.e-6 and
           math.dist(seg['axis'], dims['access_axis']) < 1.e-6 and
           seg['explicit_nx_drill'] is True and _matches(record['depth'], seg['depth']) and
           _matches(record['d'], seg['diameter']) and
           block.splitlines()[0] == key+',TOOL,'+record['tool'] and block.rstrip().endswith('END-OF-PATH'),
           '刀具、孔段或工序绑定不一致 '+key)
    data, = [line.split(',') for line in block.splitlines() if line.startswith('TLDATA/')]
    _check(len(data) == 7 and data[:2] == ['TLDATA/DRILL', 'MILL'] and
           all(_positive(record[k]) and abs(float(data[i])-record[k]) < .00006 for i, k in
               ((2, 'd'), (4, 'length'), (5, 'point_angle'), (6, 'fl'))), '钻头刀位与参数回读不一致 '+key)
    native.linear_check(block, seg)
    return pos, record, block


def _pilot(row, gun, index):
    pilot, = [v for v in _retained(row) if v['name'] != gun['name']
              and v['stage']['subtype'] == 'DRILLING']
    pos, rec, _ = _drill(index, row, pilot)
    _check(pos < index[gun['name']][0], '先导孔未排在枪钻前')
    seg = gun['segment']
    bore = pilot['segment']
    angle = rec['point_angle']
    _check(_positive(angle) and angle <= 180 and _matches(bore['diameter'], seg['diameter']) and
           math.dist(bore['axis'], seg['axis']) < 1.e-6 and
           math.dist(bore['center'], seg['center']) < 1.e-6, '先导孔直径、孔口、轴向或钻尖角不符')
    # Cylinder length excludes the cone. This is not a reduction of gun-drill reach.
    cylinder = bore['depth'] - rec['d'] / (2*math.tan(math.radians(angle/2)))
    _check(_matches(cylinder, seg['pilot_cylinder_mm']) and bore['depth'] < seg['depth'],
           '先导孔有效圆柱深度不符')
    return ('先导孔 %s · 同轴 Ø%g · 圆柱 %.4g mm · %g°%s。等名义直径未证实导向间隙%s' %
            (pilot['name'], rec['d'], cylinder, angle, '锥底' if angle < 180 else '平底',
             '，锥底与枪钻外角配合待核' if angle < 180 else ''))


def _crossings(rows, row, gun, index):
    tags = row['dimensions']['crossing_face_tags']
    _check(isinstance(tags, list) and all(type(t) is int and t > 0 for t in tags)
           and len(tags) == len(set(tags)), '交叉面标识无效')
    if not tags:
        return '无交叉面记录，仍须核实毛坯已有孔'
    # A single branch may own several split faces. Count it just once, and
    # never treat a spot-only or a deleted drilling attempt as an open branch.
    owners = set()
    for tag in tags:
        indices = [i for i, candidate in enumerate(rows) if tag in candidate['face_tags']]
        _check(len(indices) == 1 and rows[indices[0]] is not row, '交叉面未唯一归属')
        owners.add(indices[0])
    first = []
    for i in sorted(owners):
        drills = [step for step in _retained(rows[i]) if step['stage']['subtype'] == 'DRILLING']
        _check(drills, '交叉孔缺保留的钻削工序')
        for step in drills:
            pos, _, _ = _drill(index, rows[i], step)
            if pos < index[gun['name']][0]:
                first.append(step['name'])
    if first:
        return '交叉孔先于枪钻 '+', '.join(first)+'，须核实断续切削和导向风险'
    return '%d 张交叉面对应 %d 个支孔，钻削均排在枪钻后，交口毛刺及清屑待核' % (len(tags), len(owners))


def _rates(block, record):
    """Only numeric MMPM or its modal continuation within this operation."""
    import WorkbenchNativeDrill as native
    feeds = native.single_rates(block.splitlines(), record)
    _check(_positive(record['rpm']), '无有效主轴回读')
    return ('刀位切入 / 切削 / 返回 %g / %g / %g mm/min，按回读 %g r/min 折算 %.6g mm/rev。'
            '仅为试算读数，缺实刀工况依据' % (*feeds, record['rpm'], feeds[1]/record['rpm']))


def _control(item):
    def value(key):
        params = item.get('native')
        if not isinstance(params, list):
            return None
        found = [p.get('value') for p in params if isinstance(p, dict) and p.get('id') == key]
        return found[0] if len(found) == 1 else None

    coolant, toggle = value(1183), value(7469)
    status = '开启' if coolant is True else '未开启' if coolant is False else '未读全'
    spindle = '关闭' if type(toggle) is int and toggle == 0 else '待核'
    return 'NX 刀具内冷 #1183 %s，退刀主轴开关 #7469 %s。未证实实际供液和退刀转速' % (status, spindle)


def _observations(item, state, index):
    rows = state['rows']
    matches = [(row, step) for row in rows for step in _retained(row) if step['name'] == item['id']]
    _check(len(matches) == 1, '缺少唯一保留的枪钻工序')
    row, step = matches[0]
    _, record, block = _drill(index, row, step)
    _check(_matches(row['dimensions']['depth_mm'], record['depth']) and
           _matches(row['dimensions']['second_diameter_mm'], record['d']) and
           row['dimensions']['bottom_face_tags'], '平底孔全深或直径绑定不一致')
    yield '刀位已返回原净空。五点直进直退未分出先导孔内的启停、供液和退刀降速段'
    absent = [word for word in ('SPINDL', 'COOLNT') if not any(
        line.startswith(word+'/') for line in block.splitlines())]
    if absent:
        yield '本工序刀位缺少 '+ '、'.join(absent)+' 指令，未验证机床时序'
    for label, check, args in (
            ('先导孔', _pilot, (row, step, index)),
            ('交叉孔', _crossings, (rows, row, step, index)),
            ('进给', _rates, (block, record))):
        try:
            yield check(*args)
        except _INVALID as exc:
            yield label+'证据不完整 · '+str(exc)[:100]


def annotate(audit, state, path):
    """Append review strings only, with no changes to geometry or approval."""
    targets = [item for item in audit['operations']
               if item['record'].get('tool_id') == _SPEC['selected_id']]
    if not targets:
        return
    try:
        index = _index(audit, state, path)
    except _INVALID + (OSError,) as exc:
        index = None
        missing = '缺本批刀位，先导、交叉、进给和返回均待核 · '+str(exc)[:100]
    for item in targets:
        notes = [_control(item)]
        if index is None:
            notes.append(missing)
        else:
            try:
                notes.extend(_observations(item, state, index))
            except _INVALID as exc:
                notes.append('孔位、进给或返回证据不完整 · '+str(exc)[:100])
        review = item['assessment']['review']
        review[:] = [s for s in review if not s.startswith(_PREFIX)]
        review.extend(_PREFIX + note for note in notes)
