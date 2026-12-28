"""Read-only, single +Z, auto-block CSV milling diagnostics for saved batches.

The parser reports exported commands. PAINT is a role hint used for comparisons,
never a feed or proof of clearance. Unverified swept space is not a collision
finding. This module is not called by a runtime acceptance or release gate.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import sys

import WorkbenchEntryAudit as entry
import WorkbenchIndexedEntry as indexed
import WorkbenchNcm as ncm
from WorkbenchP4Motion import numbers

require = entry._require
IDENTITY = [0., 0., 0., 1., 0., 0., 0., 1., 0.]
# The role is inferred from this exporter only. In particular a C36 chord
# cannot establish which builder parameter or postprocessor drove that chord.
FEEDS = {11: 'engage', 12: 'retract', 13: 'approach', 14: 'departure',
         16: 'traverse', 19: 'step'}
LABELS = {5: '刀路显示', 6: '刀具显示', 7: '图案显示', 146: '锁定时间',
          1690: '可变步距表', 2034: '通道清单'}


_SKIP = object()


def _small(path, digest=_SKIP):
    require(path.suffix.lower() in ('.json', '.cls') and path.resolve() == path
            and path.is_file() and path.stat().st_size <= 2_000_000, '小回执缺失、链接或超限 ' + path.name)
    with path.open('rb') as stream:
        raw = stream.read(2_000_001)
    require(len(raw) <= 2_000_000 and (digest is _SKIP or hashlib.sha256(raw).hexdigest() == digest),
            '文件长度或摘要不符 ' + path.name)
    return raw


def _rate(pair, base):
    if isinstance(pair, list) and len(pair) == 2 and entry._finite(pair[0]):
        value, unit = pair
        if unit == 'mm/min' and value > 0:
            return value
        if unit == '切削进给百分比' and value > 0:
            return base * value / 100.
        if unit == '快速定位' and value == 0:
            return 'RAPID'
    return None


def _rates(row):
    rec = row['record']
    native = {v['id']: v for v in row['native']}
    require(len(native) == len(row['native']) and native[17]['value'] == [rec['feed'], 'mm/min']
            and native[4005]['value'] == rec['rpm']
            and all(entry._finite(rec[k]) and rec[k] > 0 for k in ('rpm', 'feed')), 'UF17/4005 与名义值不符')
    rates = {17: rec['feed'], 18: _rate(native.get(18, {}).get('value'), rec['feed'])}
    for key, role in FEEDS.items():
        value = rec.get(role + '_feed')
        raw = rec.get(role + '_feed_raw')
        pair = native.get(key, {}).get('value')
        same = False
        if raw is None and entry._finite(value):
            same = pair == [value, 'mm/min']
        elif value is None and isinstance(raw, list) and len(raw) == 2:
            units = {'4': '切削进给百分比', '3': '快速定位'}
            same = raw[1] in units and pair == [raw[0], units[raw[1]]]
        rates[key] = _rate(pair, rec['feed']) if same else None
    return rates


def _pending(rows, summary, params):
    counts = Counter()
    for row in rows:
        for v in row['native']:
            if 'pending' in v:
                effective = v.get('effective') or {}
                status = effective.get('status', 'unknown')
                counts[v['id'], status, effective.get('mode', '')] += 1
    inactive = sum(v for (_, status, _), v in counts.items() if status == 'inactive')
    require(summary == params['summary'] and summary['count'] == len(rows)
            and summary['native'] == sum(len(row['native']) for row in rows)
            and summary['unread'] == sum(counts.values()) == sum(params['pending'].values())
            and inactive == params['pending']['inactive'], '未读项分母、来源或停用数不符')
    return counts


def _blocks(text, names, labels, named):
    require(text.startswith('TOOL PATH/') and len(set(names)) == len(names), '刀位首行或重复工序')
    blocks = text.split('TOOL PATH/')[1:]
    require([b.partition(',')[0] for b in blocks] == names, '刀位工序顺序不符')
    relabelled = ''.join('TOOL PATH/' + labels[k] + b[len(k):] for k, b in zip(names, blocks))
    require(len({labels[k] for k in names}) == len(names) and relabelled == named, '改名后刀位内容不符')
    return blocks


def _tool_binding(block, rec, tool, previous):
    params = tool['parameters']
    require(tool['source_id'] == rec['tool_id'] and tool['name'] == rec['tool']
            and params['TlDiameterBuilder'] == rec['d'] and params['TlHeightBuilder'] == rec['length']
            and params['TlFluteLnBuilder'] == rec['fl'] and params['TlCor1RadBuilder'] == rec['radius']
            and params['TlNumFlutesBuilder'] == rec['flutes'], '刀具来源、刀径或有效刃长不符')
    number, adjust = params['TlNumberBuilder'], params['TlAdjRegBuilder']
    require(all(type(i) is int and i > 0 for i in (number, adjust)), '刀号或补偿号无效')
    loads = [s for s in block.splitlines() if s.startswith('LOAD/')]
    require(loads == ['LOAD/TOOL,%d,ADJUST,%d' % (number, adjust)]
            or not loads and rec['tool_id'] == previous, '换刀缺指令或 LOAD 不符')
    for s in block.splitlines():
        if s.startswith(('CUTCOM/LEFT,', 'CUTCOM/RIGHT,')):
            require(s.split(',')[1] == str(adjust), 'CUTCOM 补偿号不符')


def _single_export(root, step, rec, tool, block):
    """The aggregate may omit LOAD only for an unchanged tool, checked by _tool_binding."""
    name = step['name']
    require(re.fullmatch('[A-Za-z0-9_-]+', name), '工序名不允许作为文件名')
    solo = _small(root / (name + '.cls'), step['clsf_sha256']).decode('gb18030')
    _tool_binding(solo, rec, tool, None)
    lines = solo.splitlines()
    require(next(i for i, x in enumerate(lines) if x.startswith('LOAD/'))
            < next(i for i, x in enumerate(lines) if x.startswith('GOTO/')), '单道刀位换刀顺序不符')
    if not any(x.startswith('LOAD/') for x in block.splitlines()):
        lines = [x for x in lines if not x.startswith('LOAD/')]
    require(lines == ('TOOL PATH/' + block).splitlines(), name + ' 单道与整批刀位不符')


def _compare_spindles(names, blocks, summary):
    statements, missing = {}, []
    for key, block in zip(names, blocks):
        codes = [s for s in block.splitlines() if s.startswith('SPINDL/')]
        if not codes:
            missing.append(key)
        else:
            require(len(set(codes)) == 1, key + ' 存在不同主轴指令')
            statements[key] = dict(command=codes[0], count=len(codes))
    require(missing == summary['missing_spindle'] and statements == summary['spindle_statements'],
            '参数汇总与导出主轴指令不符')


def _corner_source(cfg, step, row):
    # Use the writer's existing local policy verbatim. This verifies provenance,
    # not the suitability of the stock, cutter or selected center feed.
    import WorkbenchSlotCorner as corner
    rec = row['record']
    require(all(entry._finite(x) and x > 0 for x in (
        step['radius_mm'], step['center_feed'], rec['d'], cfg['cut_feed'], cfg['approach_feed'],
        cfg['retract_feed'], cfg['spindle_rpm'])), '清根配置或半径缺失')
    trial = dict(tool={'dimensions_mm': {'D': rec['d']}}, radius=step['radius_mm'])
    local = corner.parameters(cfg, trial)
    rates = _rates(row)
    require(rec['rpm'] == cfg['spindle_rpm'] and rec['feed'] == step['center_feed'] == local['cut_feed']
            and rec['approach_feed'] == rec['engage_feed'] == local['approach_feed']
            and rec['retract_feed'] == rec['departure_feed'] == cfg['retract_feed']
            and rec['step_feed'] == local['cut_feed'] and rec['stepover'] == local['stepover']
            and rec['stepdown'] == local['depth_per_cut']
            and rates[13] == rates[11] == local['approach_feed']
            and rates[17] == rates[18] == rates[19] == local['cut_feed']
            and rates[12] == rates[14] == cfg['retract_feed'], '清根局部配置与逐项 UF 回读不符')
    return ('清根继 %s  全局 F%g R%g D%g → 刀心 F%g 进入 F%g 退出 F%g'
            % (step['after_finish'], cfg['cut_feed'], step['radius_mm'], rec['d'],
               local['cut_feed'], local['approach_feed'], cfg['retract_feed']))


def _feed_origin(step, rec):
    src = step['source']
    label = '%s CSV#%s' % (src['process_type'], src['line'])
    action = step.get('consumer', {}).get('fields', {}).get('cut_feed', {}).get('action')
    if action == 'preserve':
        require('cut_feed' not in step['writes'] and step['prior']['cut_feed'] == rec['feed'],
                'CSV 标记保留，但切削进给已变化')
        label += ' 保留原切削进给'
    return label


def _batch(folder, meta):
    folder, meta = Path(folder).absolute(), Path(meta).absolute()
    params = json.loads(_small(meta))
    review = json.loads(_small(folder / 'review.json'))
    invalid = params.get('state') == 'invalid'
    case = Path(review['receipt']).parent.name if invalid else params['case']
    runpath = folder / 'output' / case / 'run.json'
    require(re.fullmatch('[A-Za-z0-9_-]+', case) and Path(review['receipt']) == runpath
            and review['rc'] == 0 and review['saved_verified'] is True and review['input_unchanged'] is True
            and review['production_release'] is False and params['production_release'] is False
            and params['simulation_only'] is True, '输入、目录或保存状态不符')
    run = json.loads(_small(runpath))
    root, = (d for d in (runpath.parent / 'reports' / 'Current').glob('XC_*') if d.is_dir())
    info = json.loads(_small(root / 'current.json'))
    st = json.loads(_small(root / 'stages.json', info['stages_sha256']))
    data = json.loads(_small(root / 'parameters.json', info['parameters_sha256']))
    # A failed audit may have no case or hashes. It is never promoted. Obtain
    # input identity from the run and show the independently observed digest.
    plan_raw = _small(root / 'plan.json', params.get('plan_sha256', _SKIP) if invalid else params['plan_sha256'])
    plan = json.loads(plan_raw)
    if invalid:
        source = json.loads(_small(folder / 'input.json'))
        require(source['part_sha256'] == run['part_sha256'] and run['test']['key'] == case
                and params.get('case', case) == case and params.get('input_part_sha256', run['part_sha256'])
                == run['part_sha256'] and plan['workbench_binding']['resources']['frame']['sha256']
                == run['test']['target'], '失败汇总所在批次输入或模板不符')
    else:
        require(params['input_part_sha256'] == run['part_sha256'], '输入件摘要不符')
    require(run['complete'] is True and info['parameter_summary'] == data['summary']
            and data['production_release'] is False and info['production_release'] is False
            and info['prepath_sha256'] == st['prepath_sha256'] and st['final_verification'] == 'cleanup',
            '批次、输入或算前状态不符')
    box, origin = entry._blank(plan, plan['analysis']['bounds'])
    require(origin == run['origin'] and run['blank'] == plan['config']['setup_binding']['blank'],
            '自动块毛坯或坐标原点不符')
    stock = [st['stock']] if 'stock' in st else []
    originals = stock + st['csv_frame']['steps']
    steps = originals + st['auxiliary']
    rows, names = data['operations'], st['operations']
    require(names and names == review['operations'] == run['operations'] == info['operations']
            == [step['name'] for step in steps] == [r['id'] for r in rows]
            and st['original_operations'] == [s['name'] for s in originals], '批次工序绑定不符')
    if not invalid:
        pairs = params['fixed_rpm_milling']
        require(names == [p['name'] for p in pairs], '参数汇总工序顺序不符')
        from WorkbenchCsvTraceBinding import bind_parameters
        bind_parameters(folder, meta, params, plan, st, data, info)
        for pair, row in zip(pairs, rows):
            rec = row['record']
            require(pair['diameter_mm'] == rec['d'] and pair['rpm'] == rec['rpm']
                    and pair['feed_mm_min'] == rec['feed'], row['id'] + ' 参数汇总与读回不符')
    pending = _pending(rows, data['summary'], params)
    stamp = st['cleanup']['clsf_sha256']
    raw = _small(root / 'cleanup.cls', stamp)
    _small(root / 'before_labels.cls', stamp)
    named = _small(root / 'named.cls', info['named_cls_sha256'])
    blocks = _blocks(raw.decode('gb18030'), names, info['labels'], named.decode(info['label_encoding']))
    original = _small(root / 'original.cls', st['original']['clsf_sha256'])
    require(original.decode('gb18030') == ''.join('TOOL PATH/'+b for b in blocks[:len(originals)]),
            '原工序刀位被补加工改动')
    if not invalid or 'standard_clsf' in params:
        _compare_spindles(names, blocks, params['standard_clsf'])
    _small(root / 'prepath.json', st['prepath_sha256'])
    before, stamps = entry.bound_records(root / 'cleanup.cls', st, names, stamp)
    sources = {}
    tools = {t['name']: t for t in st['tools']}
    cleanup = st['cleanup']
    motion = cleanup['motion']['operations']
    require(len(tools) == len(st['tools']) and set(motion) == set(names)
            and cleanup['operations'] == len(names) and cleanup['goto'] == raw.count(b'GOTO/'),
            '刀具表、工序或批次点数不符')
    previous = None
    if any(s.get('after_finish') or 'center_feed' in s or s['name'].startswith('REST_CORNER_')
           for s in st['auxiliary']):
        import WorkbenchSlotCorner as corner
        corner.replay(st, data)
    for row, step, block in zip(rows, steps, blocks):
        name, rec = row['id'], row['record']
        _tool_binding(block, rec, tools[rec['tool']], previous)
        previous = rec['tool_id']
        actual = step.get('actual')
        if actual is not None:
            require(actual['spindle_rpm'] == rec['rpm'] and actual['cut_feed'] == rec['feed']
                    and actual['side_stock'] == rec['wall_stock'] and actual['floor_stock'] == rec['floor_stock'],
                    name + ' 进给、转速或留量不符')
        require(motion[name]['axis'] == [0., 0., 1.] and motion[name]['refixture'] is False
                and step.get('axis', motion[name]['axis']) == motion[name]['axis']
                and motion[name]['points'] == block.count('GOTO/'), name + ' 刀轴、装夹或点数不符')
        require(all(rec[k] == v for k, v in before[name].items()) and rec['name'] == name
                and row['label'] == info['labels'][name] and (step in stock or step['retained'] is True)
                and step['tool'] == rec['tool_id'] and step.get('builder', step.get('native_builder')) == rec['builder']
                and step.get('native_builder', rec['builder']) == rec['builder']
                and rec['kind'] == 'flat' and rec['radius'] == 0.
                and all(entry._finite(rec[k]) and rec[k] > 0 for k in ('d', 'fl', 'length'))
                and rec['fl'] <= rec['length'], name + ' 算前、刀具或进给不符')
        ncm.bound_snapshot(name, stamps, {name: row['ncm']})
        solo = 'clsf_sha256' in step or 'full' in step
        if solo:
            require(step['full']['passed'] is True, '单道未完成 ' + name)
            _single_export(root, step, rec, tools[rec['tool']], block)
        else:
            require(stock and (step in stock or step in st['auxiliary']) and step.get('native_builder')
                    and rec['depth_basis']['clsf_sha256'] == stamp
                    and rec['depth_basis']['axis'] == motion[name]['axis'], '缺独立刀位和整批深度绑定 ' + name)
        if step in stock:
            label = '毛坯开粗'
        elif name in st['original_operations']:
            require(solo and actual is not None, 'CSV 工序缺单道读回')
            label = _feed_origin(step, rec)
        elif 'derived_from' in step:
            parent = step['derived_from']
            require(parent in st['original_operations'] and parent in sources and actual is not None
                    and before[parent]['tool_id'] == rec['tool_id'], '精修母工序或刀具不符')
            label = '派生自 ' + parent + ' ' + sources[parent]
        elif 'center_feed' in step:
            require(re.fullmatch('REST_CORNER_[0-9]+', name), '缺清根母工序绑定')
            label = _corner_source(plan['config'], step, row)
        else:
            require(name in ('REST_TOP', 'REST_WALLS') and stock, '未知补加工来源 ' + name)
            label = step['region']
        sources[name] = label + ('' if solo else '（仅整批）')
    context = dict(params, case=case, _origin=origin, _plan_digest=hashlib.sha256(plan_raw).hexdigest(),
                   _saved=run['saved_sha256'], _named=info['named_cls_sha256'], _encoding=info['label_encoding'])
    return context, stamp, box, pending, [(r, b, sources[r['id']]) for r, b in zip(rows, blocks)]


OUTSIDE, SWEPT, IPW = '毛坯外', '前扫掠', '需材料'
XY_EPS = math.sqrt(2.) * .0001


class History:
    """Positive-Z nominal sweeps. A later cut can never clear an earlier move.

    C31 flat passes only. Repeated XY lines retain their deepest eligible level.
    A full expanded moving disk must fit one eroded capsule or a tiled rectangle
    covered by their union. No credit from tool-compensated lines or unsupported
    arcs. A proof is entirely geometric, not an IPW read or a machine simulation.
    """
    def __init__(self, box, origin=(0., 0., 0.)):
        self.origin = tuple(origin)
        self.box = [v-self.origin[i % 3] for i, v in enumerate(box)]
        self.paths = {}

    def add(self, p, q, rec, line):
        r = rec['d'] / 2
        if (p[2] != q[2] or math.dist(p[:2], q[:2]) <= XY_EPS
                or r <= indexed.EDGE_MARGIN or rec['kind'] != 'flat' or rec['radius'] != 0
                or not self.box[2] <= p[2] < self.box[5]
                or self.box[5] - p[2] + indexed.AXIAL_MARGIN >= rec['fl']):
            return
        key = (r, *sorted((tuple(p[:2]), tuple(q[:2]))))
        if key in self.paths and self.paths[key][0] <= p[2]:
            return
        # Bound retained line support. Omitted paths can only lose a proof.
        if key in self.paths or len(self.paths) < 2048:
            self.paths[key] = (p[2], indexed.distance(p, q), '%s/L%d' % (rec['name'], line))

    def check(self, p, q, r, arc=None, compensated=False):
        if compensated:
            return IPW, ''
        z = min(p[2], q[2])
        if z > self.box[5] + indexed.AXIAL_MARGIN + 1.e-10:
            return OUTSIDE, ''
        if arc:
            c = arc[0]
            x, y = c[:2]
            hx = hy = c[6] + .0003
        else:
            x, y = ((u + v) / 2 for u, v in zip(p[:2], q[:2]))
            hx, hy = (abs(u - v) / 2 for u, v in zip(p[:2], q[:2]))
        gap = math.hypot(*(max(0., self.box[i]-u-h, u-h-self.box[i+3])
                           for i, (u, h) in enumerate(((x, hx), (y, hy)))))
        outer = r + indexed.EDGE_MARGIN
        if gap > outer + 1.e-10:
            return OUTSIDE, ''
        near, sources = [], []
        diag = math.hypot(hx + outer, hy + outer)
        for (radius, _, _), (depth, distance, line) in self.paths.items():
            inner = radius - indexed.EDGE_MARGIN
            if depth >= z - indexed.AXIAL_MARGIN - 1.e-10 or distance(x, y) >= diag + inner:
                continue
            if (not arc and max(distance(*p[:2]), distance(*q[:2])) + outer < inner):
                return SWEPT, line
            near.append((distance, inner))
            sources.append(line)
        # The center and four outer corners are necessary for this rectangle
        # proof. Reject unsupported tiles early on the many short Z-level links.
        hx, hy = hx + outer, hy + outer
        if not all(any(d(x+dx, y+dy) < rad for d, rad in near)
                   for dx, dy in ((0, 0), (-hx, -hy), (-hx, hy), (hx, -hy), (hx, hy))):
            return IPW, ''
        if entry._tile_covered(x, y, hx, hy, near):
            return SWEPT, ','.join(sources)
        return IPW, ''


    def axial_tail(self, p, q, radius):
        """Bracket an unproven axial tail. The displayed length is rounded up.
        No inference about material contact or the physical onset of a cut.
        """
        if self.check(p, p, radius)[0] == IPW:
            return ''
        # The rectangle and XY candidates are unchanged, only depth varies.
        covered, unknown = p[2], q[2]
        for _ in range(20):
            z = (covered + unknown) / 2.
            if self.check(p, (*p[:2], z), radius)[0] == IPW:
                unknown = z
            else:
                covered = z
        area, lines = self.check(p, (*p[:2], covered), radius)
        return '未证末段上界%.4fmm，前段%s %s' % (
            math.ceil((covered-q[2])*10000)/10000, area, lines)


@dataclass
class Move:
    line: int
    start_line: int
    start: tuple
    end: tuple
    color: int
    kind: str
    xy: float
    angle: float
    mode: str
    feed: object
    source: int
    role: int
    expected: object
    area: str
    proof: str
    note: str
    first_candidate: bool = False
    first_feed: object = None
    event: str = ''

    @property
    def direction(self):
        return '降' if self.end[2] < self.start[2] else '升' if self.end[2] > self.start[2] else '平'

    @property
    def difference(self):
        if self.mode == '未知' or self.expected is None:
            return '待核'
        if self.first_candidate and self.first_feed != self.expected:
            # An equal exported rate cannot identify which of two builder
            # settings was active. Do not clear the segment from that match.
            if self.first_feed is None or self.first_feed == self.mode or (
                    self.mode == 'F' and entry._finite(self.first_feed)
                    and abs(self.feed-self.first_feed) <= .00005001):
                return '待核'
            if self.mode == 'F' and entry._finite(self.expected) and abs(self.feed-self.expected) <= .00005001:
                return '待核'
        if self.mode == 'RAPID' or self.expected == 'RAPID':
            return '' if self.mode == self.expected else '差异'
        return '差异' if abs(self.feed - self.expected) > .00005001 else ''

    @property
    def length(self):
        return math.hypot(self.xy, self.end[2] - self.start[2])

    def detail(self):
        rate = {'RAPID': 'RAPID', '未知': '模态待核(前值%s)' % self.feed,
                'F': 'F%s' % self.feed}[self.mode]
        ref = 'UF%s=%s' % (self.role, self.expected) if self.role else '运动归属待核'
        if self.first_candidate:
            ref += ' 首个C31候选 UF18=%s' % self.first_feed
        return ('L%d→L%d  C%s %s%s  %s→%s  XY=%.6g  角=%.6f°  %s@L%d %s %s %s %s %s %s'
                % (self.start_line, self.line, self.color, self.kind, self.direction,
                   self.start, self.end, self.xy, self.angle, rate, self.source,
                   ref, self.difference, self.area, self.proof, self.note, self.event)).rstrip()


def _role(color, dz):
    if color == 211:
        # UF_PATH motion 8 (DEPARTURE) is lathe-only in NX 2412.
        # A rising C211 in a mill does not prove an active UF14.
        return 13 if dz < 0 else None if dz > 0 else 16
    return {186: 16, 42: 11, 31: 17, 36: 19, 37: 12}.get(color)


def _feed(payload, metric):
    if payload.startswith('MMPM,'):
        payload = payload[5:]
    else:
        require(metric, '进给缺明确 MMPM 单位')
    value, = numbers(payload)
    require(value > 0, '进给须为正数')
    return value


def _trace(block, rec, rates, history, fields):
    lines = block.splitlines()
    name = rec['name']
    require(lines[0] == name + ',TOOL,' + rec['tool'] and lines[1].startswith('TLDATA/MILL,')
            and numbers(lines[1].split(',', 1)[1]) == [rec['d'], 0., rec['length'], 0., 0.]
            and lines[2].startswith('MSYS/') and numbers(lines[2][5:]) == list(history.origin)+IDENTITY[3:]
            and lines[-1] == 'END-OF-PATH', name + ' 刀具、装夹或结尾不符')
    plane = fields['ClearanceBuilder.PlaneXform']
    require(len(plane) == 6 and plane[3:] == [0., 0., 1.] and all(map(entry._finite, plane))
            and plane[2] - history.origin[2] > history.box[5] + indexed.AXIAL_MARGIN, name + ' 正 Z 净空平面待核')
    moves, spindle = [], []
    prev = color = circle = feed = rapid = None
    metric = current = comp = False
    prev_line = source = 0
    exit_from = None
    excess = 0.
    for i, s in enumerate(lines[3:-1], 4):
        at = ' %s L%d' % (name, i)
        require(not circle or s.startswith('GOTO/'), '圆弧无对应刀位' + at)
        if s.startswith('PAINT/COLOR,'):
            color = int(s.split(',', 1)[1])
        elif s == 'RAPID':
            require(rapid is None, '连续快移无终点' + at)
            rapid, current = i, False
        elif s.startswith('FEDRAT/'):
            require(rapid is None, '快移终点前改进给' + at)
            feed = _feed(s[7:], metric)
            metric = current = True
            source = i
        elif s.startswith('SPINDL/RPM,'):
            require(s.endswith(',CLW') and numbers(s[11:-4]) == [rec['rpm']], '主轴转速不符' + at)
            spindle.append(i)
        elif s.startswith('CIRCLE/'):
            require(prev is not None and rapid is None, '缺圆弧起点或快移圆弧' + at)
            circle = s[7:]
        elif s.startswith('CUTCOM/'):
            require((comp and s == 'CUTCOM/OFF') or
                    (not comp and re.fullmatch('CUTCOM/(LEFT|RIGHT),[1-9][0-9]*,XYPLAN', s)),
                    '刀补启停不符' + at)
            comp = not comp
        elif s.startswith('GOTO/'):
            coords = numbers(s[5:])
            require(len(coords) in (3, 6) and (len(coords) == 3 or coords[3:] == [0., 0., 1.])
                    and color is not None, '刀轴、坐标或颜色缺失' + at)
            q = tuple(coords[:3])
            if prev is None:
                require(len(coords) == 6 and rapid and not comp and q[2] >= plane[2] - history.origin[2] - .00005,
                        '首点无刀轴、快移或不在净空平面' + at)
                prev, prev_line, rapid = q, i, None
                continue
            p = prev
            arc = entry._arc(circle, p, q, rec['d']) if circle else None
            if arc:
                c, _, sweep, times = arc
                xy = c[6] * (sweep + math.tau * (int(times or 1)-1))
                kind = '螺旋' if p[2] != q[2] else '圆弧'
            else:
                xy = math.dist(p[:2], q[:2])
                kind = '轴向' if not xy else '近轴' if xy <= XY_EPS else '直线'
            dz = q[2] - p[2]
            angle = math.degrees(math.atan2(abs(dz), xy))
            role = _role(color, dz)
            mode = 'RAPID' if rapid else 'F' if current else '未知'
            flags = []
            if mode == '未知':
                flags.append('缺重新发出的进给')
            if comp:
                flags.append('CUTCOM')
            if not xy and not dz:
                flags.append('重复点')
            if dz < 0 and kind in ('轴向', '近轴'):
                flags.append('快降' if rapid else '直插待核')
            # Only compare the exported along-shape slope when that specific
            # closed-area mode is present. Never apply it to C36 transfers.
            if (color == 42 and dz < 0 and not arc and not rapid
                    and fields['EngageClosedAreaBuilder.EngRetType'] == 4):
                try:
                    _, _, excess = entry._ramp(p, q, arc, dict(rec, ramp_deg=fields[
                        'EngageClosedAreaBuilder.RampAngle']), at, excess)
                except ValueError as exc:
                    flags.append(str(exc))
                    excess = 0.
            else:
                excess = 0.
            if color == 31 and mode == 'F' and dz == 0 and not comp:
                area, proof = '切削待核', ''
            else:
                area, proof = history.check(p, q, rec['d']/2, arc, comp)
            if area == IPW and dz < 0 and not xy and not comp:
                tail = history.axial_tail(p, q, rec['d']/2)
                if tail:
                    flags.append(tail)
            if exit_from is not None and not xy and dz > 0 and not comp:
                if area == IPW:
                    flags.append('原位抬刀自L%d，径向余量待核' % exit_from)
            else:
                exit_from = None
            move = Move(i, prev_line, p, q, color, kind, xy, angle, mode, None if rapid else feed,
                        rapid or source, role, rates.get(role), area, proof, ' '.join(flags))
            if color == 31 and moves and moves[-1].color == 42:
                move.first_candidate = True
                move.first_feed = rates.get(18)
            moves.append(move)
            if (color == 31 and mode == 'F' and not move.difference and not arc and not comp
                    and rec.get('ipw_check') is True and rec.get('collision_check') is True):
                history.add(p, q, rec, i)
                if not dz and xy > XY_EPS:
                    exit_from = i
            prev, prev_line, circle, rapid = q, i, None, None
        elif s.startswith('LOAD/TOOL,'):
            require(prev is None, '工序中途换刀' + at)
        else:
            require(s in ('$$ centerline data', 'PAINT/PATH', 'PAINT/TOOL,NOMORE')
                    or s.startswith('PAINT/SPEED,'), '未支持刀位命令' + at)
    require(moves and not comp and not circle and not rapid, name + ' 刀位、刀补或快移不完整')
    return moves, spindle


def _describe(key):
    return str(key) + ('/' + ncm.MODES[key] if type(key) is int and 0 <= key < len(ncm.MODES)
                       else '/待核')


def _layer_runs(moves):
    runs = []
    previous = False
    for m in moves:
        if m.color == 36 and m.direction == '降':
            if not previous:
                runs.append([])
            runs[-1].append(m)
            previous = True
        else:
            previous = False
    return runs


def _events(moves, rates, events):
    from WorkbenchMotionFeedEvents import compare
    require(set(events) <= {m.line for m in moves}, 'MOM 对应首点或非运动行')
    for m in moves:
        if m.line in events:
            m.event = compare(m, events[m.line], rates)


def _groups(moves):
    """Report the first C31 after an entry as a candidate, not a native FirstCut."""
    counts = Counter()
    for m in moves:
        if m.color == 42 or m.first_candidate:
            label = '切入候选' if m.color == 42 else '首个C31候选'
            rate = str(m.feed) if m.mode == 'F' else m.mode
            counts[label, rate, m.event or '缺原生运动类型'] += 1
        elif m.event:
            counts['其他MOM', '', m.event] += 1
    return counts


def _summary(row, src, moves, spindle, origin_z=0.):
    name, rec = row['id'], row['record']
    f = row['ncm']['fields']
    print('[%s] %s %s D%g 壁/底=%s/%s mm GOTO=%d 首点L%d(无上游段) 末点L%d Z=%g 净空面=%g'
          % (name, src, rec['subtype'], rec['d'], rec.get('wall_stock'), rec.get('floor_stock'),
             len(moves)+1, moves[0].start_line, moves[-1].line, moves[-1].end[2], f['ClearanceBuilder.PlaneXform'][2]-origin_z))
    print('  NCM 闭/开/退 %s  层间模式=%s  净空模式=%s  转速=%g  SPINDL=%s  名义进给=%g  UF11=%s'
          % (' '.join(_describe(f[key+'Builder.EngRetType']) for key in
                       ('EngageClosedArea', 'EngageOpenArea', 'RetractArea')),
             f['Root.TransferBetweenLevelsType'], f.get('ClearanceBuilder.ClearanceType'), rec['rpm'],
             ('%d@L%d' % (len(spindle), spindle[0])) if spindle else '未重发待核',
             rec['feed'], _rates(row)[11]))
    feed_fields = {v['id']: v['value'] for v in row['native'] if v['id'] in (10, 11, 18) and 'value' in v}
    print('  ' + '  '.join('UF%d=%s' % item for item in sorted(feed_fields.items()))
          + '  RAPID 未给定机床速度')
    print('  UF11/17/18 继承 %s  首刀 UF18 折算 %s'
          % ({t['id']: t.get('inherited') for t in row['native'] if t['id'] in (11, 17, 18)}, _rates(row)[18]))
    for (label, rate, note), count in _groups(moves).items():
        print('  %s %s ×%d %s' % (label, rate, count, note))
    if row.get('unresolved'):
        print('  原回执待核 ' + ' '.join(row['unresolved']))
    if f['EngageClosedAreaBuilder.EngRetType'] == 4:
        print('  闭区沿形状斜坡设置 %s° 只对照 C42 斜降' % f['EngageClosedAreaBuilder.RampAngle'])
    if moves[-1].end[2] < f['ClearanceBuilder.PlaneXform'][2]-origin_z - .00005:
        print('  差异 末点未回净空平面')
    links = _layer_runs(moves)
    if links:
        drops = [run[0].start[2]-run[-1].end[2] for run in links]
        print('  C36 连续下降 %d 组，每组 %s 弦，降 %.5f…%.5fmm，含需材料段 %d 组'
              % (len(links), sorted({len(run) for run in links}), min(drops), max(drops),
                 sum(any(m.area == IPW for m in run) for run in links)))
    groups = {}
    for m in moves:
        key = m.color, m.direction, m.kind, m.mode, m.feed, m.role, m.expected, m.difference, m.area
        groups.setdefault(key, []).append(m)
    for (color, direction, kind, mode, feed, role, exp, diff, area), rows in groups.items():
        peak = max(rows, key=lambda x: x.angle)
        speed = mode + (str(feed) if mode == 'F' else '')
        ref = 'UF%s=%s' % (role, exp) if role else '运动归属待核'
        print('  C%d %s%s %s %s %s %s n=%d L%d…%d 角=%.5f…%.5f°@L%d 长=%.4fmm'
              % (color, kind, direction, area, speed, ref, diff, len(rows), rows[0].line,
                 rows[-1].line, min(m.angle for m in rows), peak.angle, peak.line, sum(m.length for m in rows)))
    notes = Counter('原位抬刀径向余量待核' if m.note.startswith('原位抬刀自') else m.note
                    for m in moves if m.note)
    if notes:
        print('  标记 ' + ' '.join('%s×%d' % item for item in notes.items()))


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读 CSV 刀位审查，返回 1 待核，2 输入无效。无生产放行。')
    parser.add_argument('folder', type=Path, help='包含 review.json 的单次运行目录')
    parser.add_argument('params', type=Path, help='该批次的只读参数汇总 JSON')
    parser.add_argument('--operation', action='append', help='只显示指定工序，可重复。仍按完整前序计算')
    parser.add_argument('--native-dir', type=Path, help='选读私有观察器重开前后和 MOM 事件刀位')
    parser.add_argument('--segments', choices=('summary', 'exposure', 'all'), default='summary',
                        help='exposure 含所有非等高切削、快移、连接及待核段')
    parser.add_argument('--lines', nargs=2, type=int, metavar=('FROM', 'TO'),
                        help='按工序内 GOTO 终点行号显示明细，含两端')
    opts = parser.parse_args(argv)
    try:
        params, stamp, box, pending, inputs = _batch(opts.folder, opts.params)
        require(not opts.lines or 0 < opts.lines[0] <= opts.lines[1], '行号范围无效')
        wanted = set(opts.operation or (r['id'] for r, _, _ in inputs))
        require(wanted <= {r['id'] for r, _, _ in inputs}, '未找到指定工序')
        print('只读待核 %s cleanup.cls SHA256=%s 毛坯=%s' % (params['case'], stamp, box))
        print('整批未读 %d / %d  ' % (sum(pending.values()), params['summary']['native'])
              + ' '.join('UF%d %s %s %s×%d' % (key, LABELS.get(key, '其他'), status, mode, count)
                         for (key, status, mode), count in sorted(pending.items())))
        print('参数汇总所缺条件 %s' % params.get('missing_conditions'))
        print('有单道导出时逐行对照，只有整批的工序单列。未收到新 FEDRAT 的跨快移段不推断速度。')
        print('UF5/6/7 为显示设置，2034 部分回读不证明通道同步。146/1690 依原回执标记，停用仍计入未读。')
        print('C 为颜色提示，UF 为对照值。角度相对 XY。行号从各 TOOL PATH 算起，前扫掠仅指名义几何覆盖。')
        history = History(box, params.get('_origin', (0., 0., 0.)))
        print('以下为 MSYS 局部坐标，绝对原点 %s' % (history.origin,))
        if params.get('state') == 'invalid':
            print('INVALID  原参数汇总缺完整绑定，保留失败  %s  本次 plan SHA256=%s'
                  % (params.get('reason', '未知'), params['_plan_digest']))
        observations = {}
        if opts.native_dir:
            from WorkbenchMotionFeedEvents import recorded
            observations = recorded(opts.native_dir, _small, params['_named'], params['_encoding'],
                                    [row['id'] for row, _, _ in inputs], params['_saved'])
        for row, block, src in inputs:
            rates = _rates(row)
            moves, spindle = _trace(block, row['record'], rates, history, row['ncm']['fields'])
            if observations:
                _events(moves, rates, observations[row['id']])
            if row['id'] not in wanted:
                continue
            _summary(row, src, moves, spindle, history.origin[2])
            for m in moves:
                if opts.lines:
                    show = opts.lines[0] <= m.line <= opts.lines[1]
                else:
                    show = opts.segments == 'all' or (opts.segments == 'exposure' and (
                        m.direction != '平' or m.color != 31 or m.difference or m.note
                        or m.first_candidate or '冲突' in m.event or '待核' in m.event))
                if show:
                    print('    ' + m.detail())
        print(('INVALID' if params.get('state') == 'invalid' else 'REVIEW')
              + '  未验证逐步 IPW、刀具极限、刀补执行、夹持及机床运动，不放行。')
        return 2 if params.get('state') == 'invalid' else 1
    except (OSError, ValueError, ArithmeticError, AttributeError, TypeError, KeyError, IndexError, StopIteration) as exc:
        print('INVALID  批次无效，勿依据部分结果判定  ' + str(exc), file=sys.stderr)
        return 2
