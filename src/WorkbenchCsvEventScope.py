"""Select one original operation from an already audited R8 batch.

The lane 10 controller owns collection and ticket auditing. This small-file
reader never calls NX, the launcher or its audit routine. Session tags and
CLSF line numbers are not native event UIDs.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
from typing import NamedTuple

import WorkbenchCsvRapidEvents as rapid
import WorkbenchCsvRowCounts as rows


def _need(ok, reason):
    if not ok:
        raise ValueError(reason)


class Block(NamedTuple):
    name: str
    label: str
    first: int
    last: int
    lines: tuple


def _blocks(text, names, labels, tools):
    """TOOL PATH and END-OF-PATH are both hard boundaries, including the first and last."""
    _need(len(set(names)) == len(names) == len(tools) and set(labels) == set(names)
          and len(set(labels.values())) == len(names), '工序或命名刀位映射歧义')
    blocks, start = {}, None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith('TOOL PATH/'):
            index = len(blocks)
            _need(start is None and index < len(names), '工序开头重复或缺少结束')
            key = names[index]
            _need(line == 'TOOL PATH/' + labels[key] + ',TOOL,' + tools[index]['tool'],
                  '命名刀位与工序或刀具不符')
            start = i
        _need(start is not None, '工序起止范围外存在指令')
        if line == 'END-OF-PATH':
            blocks[key] = Block(key, labels[key], start+1, i+1, tuple(lines[start:i+1]))
            start = None
    _need(start is None and list(blocks) == list(names), '工序未结束或缺失')
    return blocks


class Command(NamedTuple):
    previous: object
    line: int
    source: object
    word: object
    unit: object
    unit_source: object


class BoundEvent(NamedTuple):
    operation: str
    tool_uid: str
    batch_line: int
    command: Command
    start_goto: str
    end_goto: str
    raw: tuple
    programmed_status: str
    reference_status: str
    native_event_uid: object = None


def _reference(segment):
    # R8 saves optional role references separately from the programmed value.
    # Do not project a percent or a per-rev reference into mm/min.
    if len(segment.event) != 5:
        return 'not_recorded'
    unit, value = segment.event[3:]
    if unit != 'MMPM':
        return 'unit_unverified'
    if value is None or value <= 0 or not math.isfinite(value):
        return 'value_unverified'
    rate = segment.uf_rate
    if rate is None or rate == 'RAPID':
        return 'parameter_unverified'
    return 'matched' if abs(rate - value) <= .00005001 else 'parameter_conflict'


def _commands(lines):
    """Secondary unit check. No unit crosses a rapid or an operation boundary."""
    previous = source = word = unit = unit_source = None
    for line, text in enumerate(lines, 1):
        if text.startswith('TOOL PATH/') or text == 'END-OF-PATH':
            previous = source = word = unit = unit_source = None
        elif text == 'RAPID':
            source, word, unit, unit_source = line, text, None, None
        elif text.startswith('FEDRAT/'):
            source, word = line, text
            payload = text[7:].split(',')
            if len(payload) == 2:
                unit, unit_source = payload[0], line
            else:
                _need(len(payload) == 1, '进给单位行不明确')
        elif text.startswith('GOTO/'):
            yield Command(previous, line, source, word, unit, unit_source)
            previous = line
            if word == 'RAPID':
                source = word = None


@dataclass(frozen=True)
class OperationScope:
    standard: rapid.Review
    block: Block
    commands: tuple
    operation_tag: object
    tool_tag: object
    observed_counts: tuple
    missing_first_moves: tuple
    missing_window_starts: tuple

    @property
    def events(self):
        lines = self.block.lines
        return tuple(BoundEvent(self.block.name, self.standard.tool_id, s.batch_line, cmd,
                                lines[cmd.previous-1], lines[cmd.line-1], s.event,
                                s.status, _reference(s))
                     for cmd, s in zip(self.commands[1:], self.standard.segments) if s.event)

    @property
    def comparable_lines(self):
        # An explicit MOM MMPM value is local to its endpoint. Never
        # carry its unit into another point or a fresh FEDRAT chain.
        return tuple(s.line for cmd, s in zip(self.commands[1:], self.standard.segments)
                     if s.event_mm_min is not None and
                     (s.standard_mode == '未知' or (s.standard_mode == 'F' and cmd.unit == 'MMPM')))

    @property
    def state(self):
        return 'needs_review'

    @property
    def native_event_uids(self):
        # No event identity field is serialized by R8. Never mint one from order.
        return tuple(e.native_event_uid for e in self.events if e.native_event_uid is not None)

    @property
    def production_release(self):
        return False


_HELD = ('production_release', 'intervention', 'regenerate_requested', 'save_requested', 'post_requested')


def _capture(trace, directory, audited, receipt_sha256):
    """Check the returned audit value against the independently pinned receipt."""
    _need(directory is not None and isinstance(audited, dict) and rows._sha(receipt_sha256),
          '需要总控已审回执、目录及独立摘要')
    home = Path(directory).absolute()

    def read(name, pin):
        path = home/name
        _need(rows._sha(pin) and path.stat().st_nlink == 1, '观测摘要或文件链接不符')
        return json.loads(trace._small(path, pin), object_pairs_hook=rows._unique)

    receipt = read('receipt.json', receipt_sha256)
    _need(rows._equal(receipt, audited) and receipt['status'] == 'CAPTURED_REVIEW'
          and receipt['exited'] is True and type(receipt['rc']) is int and receipt['rc'] == 0
          and Path(receipt['ticket']['output']) == home, '非本次正常交回的观察回执')
    files = receipt['artifacts']
    job = read('launch.json', files['launch.json'])
    ob = read('observation.json', files['observation.json'])
    refs = job['refs']
    _need(all(rows._equal(item['ticket'], receipt['ticket']) for item in (job, ob))
          and receipt['ticket']['script'] == refs['launcher'] and rows._sha(refs['launcher'])
          and ob['status'] == 'RECORDED' and ob['closed'] is True and ob['copy_unchanged'] is True
          and all(doc.get(k) is False for doc in (receipt, ob, refs) for k in _HELD),
          '观察身份、关闭或试算边界冲突')
    builder = read('builder.json', files['builder.json'])
    _need(rows._equal(builder, receipt['builder']) and rows._equal(builder, ob['builder']),
          '末道构建器回执变化')
    return home, receipt, refs, ob


def _tags(initial, final, tools, names):
    _need(len(initial) == len(final) == len(names) == len(tools), '工序快照数量不符')
    by_uid, by_tag, op_tags, stations = {}, {}, set(), set()
    for before, after, tool, name in zip(initial, final, tools, names):
        tag, cutter, station = (before[k] for k in ('tag', 'tool_tag', 'station_tag'))
        _need(all(type(t) is int and t > 0 for t in (tag, cutter, station)) and tag not in op_tags
              and before['name'] == name and before['status'] in ('0', '1', '4', 'Complete', 'Approved', 'Repost')
              and (rows._equal(before, after) or (after['status'] in ('0', 'Complete')
                   and rows._equal(dict(before, status=after['status']), after)))
              and len(before['lengths']) == 2 and all(type(x) in (int, float) and math.isfinite(x)
                   and x > 0 for x in before['lengths']), '工序前后快照、标签或顺序冲突')
        uid = tool['tool_id']
        _need(by_uid.setdefault(uid, cutter) == cutter and by_tag.setdefault(cutter, uid) == uid,
              '刀库 UID 与会话刀具标签映射歧义')
        op_tags.add(tag)
        stations.add(station)
    _need(len(stations) == 1 and op_tags.isdisjoint(by_tag) and stations.isdisjoint(op_tags | set(by_tag)),
          '装夹、刀具与工序标签冲突')


def _placement(mom, named, observed, names):
    """Use R8 positions, additionally enforcing the R15 capture point."""
    marks = mom.markers(named, observed, names)
    last = ''
    for line in observed.splitlines():
        if line.startswith(mom.PREFIX):
            _need(last != 'RAPID' and not last.startswith(('FEDRAT/', 'CIRCLE/')), '运动标记晚于本步命令')
        else:
            last = line
    for group in marks.values():
        for event in group.values():
            _need(len(event) == (5 if event[0] in ('ENGAGE', 'FIRSTCUT') else 3), 'R8 角色参考格式不符')
    return marks


def _slice(trace, mom, capture, data, paths, meta_sha, original, named_raw):
    home, receipt, refs, ob = capture
    audit, info, stages = data
    names = info['operations']
    tools = [{k: v['record'][k] for k in ('tool', 'tool_id', 'd')} for v in audit['operations']]
    source = {p.name: sha256(trace._small(p)).hexdigest() for p in paths}
    for key, actual in (('source_hashes', source), ('operations', names), ('labels', info['labels']),
                        ('tools', tools), ('station', info['stations'][0]), ('program', info['program']),
                        ('summary_sha256', meta_sha), ('cls_sha256', original.named_sha256),
                        ('saved_sha256', original.saved_sha256), ('original_cls', stages['cleanup']['clsf_sha256'])):
        _need(rows._equal(refs[key], actual), '整批证据与观察不符 ' + key)
    for key, pin in source.items():
        trace._small(home/key, pin)
    _tags(ob['initial'], ob['final'], tools, names)
    last = ob['initial'][-1]
    _need(ob['builder']['name'] == names[-1] and rows._equal(ob['builder']['op'], last['tag']),
          '末道构建器身份不符')
    target = 'observed_' + original.saved_sha256 + '.cls'
    files = receipt['artifacts']
    _need(ob['files'] == {k: files[k] for k in ('before.cls', target, 'after.cls', 'builder.json')}
          and files['before.cls'] == files['after.cls'] == original.named_sha256, '命名刀位或观察摘要不符')
    encoding = info['label_encoding']
    for key in ('before.cls', target, 'after.cls'):
        _need((home/key).stat().st_nlink == 1, '独立导出存在硬链接')
    observed = trace._small(home/target, files[target]).decode(encoding)
    marks = _placement(mom, named_raw.decode(encoding), observed, names)
    _need(rows._equal(receipt['counts'], {k: len(v) for k, v in marks.items()})
          and marks[names[-1]], '整批事件计数或末道 R8 标记不符')
    name = original.original.name
    _need(marks[name] == {s.line: s.event for s in original.segments if s.event}, '分段与原读者事件定位不符')
    row = ob['initial'][names.index(name)]
    return row['tag'], row['tool_tag'], tuple((key, len(marks[key])) for key in names)


def inspect(folder, meta, *, tool_uid, operation, source_line, row_sha256, expected_sha256,
            summary_sha256, native_dir=None, audited_receipt=None, receipt_sha256=None):
    """No optional arguments gives a baseline. A capture needs all three pins."""
    import WorkbenchCsvMotionTrace as trace
    import WorkbenchMotionFeedEvents as mom

    folder = Path(folder).absolute()
    root, = (p for p in (folder/'output').glob('*/reports/Current/XC_*') if p.is_dir())
    def doc(path, *pin):
        return json.loads(trace._small(path, *pin), object_pairs_hook=rows._unique)
    summary = doc(Path(meta).absolute(), summary_sha256)
    paths = (root.parents[2]/'run.json', root/'current.json')
    plan, stages, audit, info = loaded = tuple(doc(root/(key+'.json'))
                                              for key in ('plan', 'stages', 'parameters', 'current'))
    counts = rows.check_trace(folder, summary, expected_sha256=expected_sha256, loaded=loaded)
    names = list(counts.operations)
    _need(len(info['stations']) == 1 and info['stations'][0]['operations'] == names, '非同一装夹工序表')
    tools = [op['record'] for op in audit['operations']]
    named = trace._small(root/'named.cls', info['named_cls_sha256'])
    blocks = _blocks(named.decode(info['label_encoding']), names, info['labels'], tools)
    _need(operation in blocks, '工序不在本批')
    block = blocks[operation]
    record = tools[names.index(operation)]
    selected = [tool for tool in stages['tools'] if tool['source_id'] == tool_uid]
    _need(len(selected) == 1 and selected[0]['name'] == record['tool']
          and selected[0]['source_metadata']['source_id'] == record['tool_id'] == tool_uid
          and tool_uid.split(':')[0] == plan['process_lookup']['tool_library']['sha256'], '刀库 UID 或来源不符')
    capture = None
    observed_sha = None
    if any(v is not None for v in (native_dir, audited_receipt, receipt_sha256)):
        capture = _capture(trace, native_dir, audited_receipt, receipt_sha256)
        _, receipt, refs, _ = capture
        _need(refs['evidence_sha256'] == expected_sha256 and refs['case'] == summary['case'],
              '独立事件批次不符')
        observed_sha = receipt['artifacts']['observed_' + refs['saved_sha256'] + '.cls']
    base = rapid.review(folder, meta, operation=operation, source_line=source_line, row_sha256=row_sha256,
                        expected_sha256=expected_sha256, summary_sha256=summary_sha256,
                        native_dir=native_dir, observed_sha256=observed_sha)
    commands = tuple(_commands(block.lines))
    _need(commands and commands[0].previous is None and len(commands) == len(base.segments)+1 and
          all(c.line == s.line and s.batch_line == block.first+c.line-1
              and (c.word == 'RAPID') == (s.standard_mode == 'RAPID') for c, s in zip(commands[1:], base.segments)),
          '工序首点、逐行终点或快移映射不符')
    op_tag = tool_tag = None
    observed = tuple((k, 0) for k in names)
    if capture:
        op_tag, tool_tag, observed = _slice(trace, mom, capture, (audit, info, stages), paths, summary_sha256,
                                            base, named)
    missing = tuple(s.line for s in base.segments if not s.event)
    heads = tuple(w.first for w in base.windows if w.first in missing)
    firsts = tuple(dict.fromkeys([base.segments[0].line] + [s.line for s in base.segments
                                                            if s.standard_mode == 'F'][:1]))
    return OperationScope(base, block, commands, op_tag, tool_tag, observed,
                          tuple(i for i in firsts if i in missing), heads)
