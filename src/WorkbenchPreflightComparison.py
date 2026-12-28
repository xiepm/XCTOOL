"""Compare scheduled candidates with retained NX audit records, never release.

The planned list can precede setup grouping and tool sequencing. The join key is
the exact logical name, not position, translated label or the NX tool alias.
Agreement of records is not independent CLSF, geometry or machine verification.
"""

import math
import re


# WorkbenchNativeDrill.make maps the source cycle to a native template. Expose
# these substitutions for review without assuming equivalent cutting motion.
_DRILL_MAP = {'COUNTERBORING': 'DRILLING', 'BORING': 'BORING_REAMING',
              'COUNTERSINKING': 'SPOT_DRILLING'}
_TOOL_SIZE = {'d', 'fl', 'length', 'radius', 'flutes', 'point_angle'}
_NUMERIC = _TOOL_SIZE | {
    'rpm', 'feed', 'approach_feed', 'retract_feed', 'engage_feed', 'departure_feed',
    'step_feed', 'traverse_feed', 'depth', 'hole_diameter', 'stepdown', 'stepover', 'peck_mm',
    'allowance', 'wall_stock', 'floor_stock', 'tolerance', 'in_tolerance', 'out_tolerance',
    'helix_diameter', 'ramp_deg', 'rpm_max', 'feed_max', 'hardness_hb', 'hardness_hrc', 'stickout', 'reach',
    'tool_rpm_max', 'ramp_max', 'pitch', 'thread_starts',
}
_TEXT = {'subtype', 'kind', 'material', 'coolant', 'process_mode', 'axial_mode'}


def _number(v):
    return type(v) in (int, float) and abs(v) < 1.e100 and math.isfinite(v)


def _text(v):
    return isinstance(v, str) and bool(v.strip())


def _scalar(v):
    if v is None or isinstance(v, str) or _number(v):
        return v
    return str(v)


def _index(data, planned):
    field = 'items' if planned else 'operations'
    rows = data.get(field) if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError('缺少工序列表 ' + field)
    if data.get('production_release', False) is not False or data.get('simulation_only', True) is not True:
        raise ValueError('仅支持仿真复核记录')
    if 'summary' in data:
        count = data['summary'].get('count') if isinstance(data['summary'], dict) else None
        if type(count) is not int or count != len(rows):
            raise ValueError('工序条数与摘要不一致 ' + field)
    index = {}
    for i, item in enumerate(rows, 1):
        if not isinstance(item, dict) or not isinstance(item.get('record'), dict):
            raise ValueError('工序记录缺失 %s #%d' % (field, i))
        rec = item['record']
        key = rec.get('name') if planned else item.get('id')
        if not _text(key) or key in index:
            raise ValueError('工序标识缺失或重复 %s #%d' % (field, i))
        if not planned and (rec.get('name', key) != key or not _text(item.get('label', key))):
            raise ValueError('工序回读标识冲突 ' + key)
        if planned:
            flag = item.get('conditional', False)
            if type(flag) is not bool or rec.get('conditional', flag) is not flag:
                raise ValueError('条件工序标记不一致 ' + key)
        assessment = item.get('assessment')
        if not isinstance(assessment, dict) or assessment.get('production_release', False) is not False or any(
                not isinstance(assessment.get(k), list) or not all(map(_text, assessment[k]))
                for k in ('errors', 'review')):
            raise ValueError('工序检查记录不完整 ' + key)
        index[key] = (i, item)
    return index


def _changes(plan, actual):
    result = []

    def add(field, kind):
        result.append(dict(field=field, kind=kind, planned=_scalar(plan.get(field)),
                           actual=_scalar(actual.get(field))))

    # Source IDs carry the library/row or catalog identity. Native names like
    # SRC_AT007 need not equal catalog text. A missing ID is not a match.
    if not _text(plan.get('tool_id')) or not _text(actual.get('tool_id')):
        add('tool_id', 'unread')
    elif plan['tool_id'] != actual['tool_id']:
        add('tool_id', 'tool')
    for key, before in plan.items():
        if before is None or key in ('tool_id', 'tool', 'name', 'conditional', 'trial_rates'):
            continue
        after = actual.get(key)
        if key in _TEXT:
            if not _text(before) or not _text(after):
                add(key, 'unread')
            elif before != after:
                if key == 'subtype':
                    mapped = (_DRILL_MAP.get(before) == after
                              and actual.get('builder') == 'HoleDrillingBuilder')
                    add(key, 'mapped_subtype' if mapped else 'subtype')
                else:
                    add(key, 'tool' if key == 'kind' else 'context')
        elif key in _NUMERIC or type(before) in (float, int):
            if not _number(before) or not _number(after):
                add(key, 'unread')
            # Only absorb floating-point round trips such as degrees/radians.
            # These are not machining tolerances or a relaxation of hard limits.
            elif not (before == after if key in ('flutes', 'thread_starts') else
                      math.isclose(before, after, rel_tol=1.e-12, abs_tol=1.e-10)):
                add(key, 'numeric')
    return result


def _added(before, after):
    # Two versions used different wording for the same missing assembly rating.
    def key(text):
        return '刀具总成最高转速待核' if text == '实际刀具总成最高转速待核' else text

    seen = set(map(key, before))
    added = []
    for message in after:
        if key(message) not in seen:
            added.append(message)
            seen.add(key(message))
    return added


def bind_conditionals(pre, part, entries=None):
    """Capture the preview's role and suffix while the region evidence exists."""
    if not any(v['conditional'] for v in pre['items']):
        return
    import WorkbenchProcess as process
    import WorkbenchStations as stations
    # Offline parameter-only parts need not expose a CAM setup. Never suppress
    # a read exception from a real NX part or assume an occupied name is free.
    try:
        occupied = stations.PreviewNames(part).occupied
    except AttributeError:
        if 'CAMSetup' in dir(part):
            raise
        occupied = ()
    names = [v['record']['name'] for v in pre['items']]
    if entries is None:
        entries = {v['record']['name']: v['record'] for v in pre['items']}
    elif list(entries) != names:
        raise ValueError('条件工序与候选工序顺序不一致')
    titles = process.titles(names, entries, {}, occupied)
    for item in pre['items']:
        if item['conditional']:
            item['candidate_label'] = titles[item['record']['name']]


def historical_titles(records, occupied):
    """Older receipts have no saved candidate label or proof of the region."""
    import WorkbenchProcess as process
    # REST_FLOOR covers both through-slot walls and pocket bottom + sides.
    # Keep its stable trace but do not call it a bottom-only pass.
    aliases = {k: k + '_UNBOUND' if re.fullmatch(r'REST_FLOOR_\d+', k) else k for k in records}
    entries = {k: records[k] for k, alias in aliases.items() if k == alias}
    projected = process.titles(list(aliases.values()), entries, {}, occupied)
    return {k: projected[alias] for k, alias in aliases.items()}


def _booked_titles(plans):
    booked = set()
    for key, (_, item) in plans.items():
        if 'candidate_label' not in item:
            continue
        label = item['candidate_label']
        if (not item.get('conditional') or not _text(label) or
                not re.fullmatch(r'[A-Z][A-Z0-9_]*（[^（）]+）', label) or
                len(label.encode('utf8')) > 31 or label.upper() in booked):
            raise ValueError('条件候选双语名无效或重复 ' + key)
        booked.add(label.upper())
    return booked


def reservations(preflight):
    """Read complete candidate names for new publication; legacy schedules had none."""
    if not any('candidate_label' in item for item in preflight['items']):
        return {}
    plans = _index(preflight, True)
    _booked_titles(plans)
    reserved = {}
    for key, (_, item) in plans.items():
        if item.get('conditional'):
            if 'candidate_label' not in item:
                raise ValueError('条件候选名称缺失 ' + key)
            reserved[key] = item['candidate_label']
    return reserved


def _pending_titles(plans, results):
    pending = [key for key in plans if key not in results]
    booked = _booked_titles(plans)
    used = {item.get('label', key).strip().upper() for key, (_, item) in results.items()}
    fallback = {k: plans[k][1]['record'] for k in pending if 'candidate_label' not in plans[k][1]}
    titles = historical_titles(fallback, used | booked) if fallback else {}
    for key in pending:
        label = plans[key][1].get('candidate_label')
        if label:
            # Historical batches can have reused this title after an IPW skip.
            # Their saved operation names must remain authoritative on replay.
            titles[key] = label if label.upper() not in used else label + ' · 未执行 [' + key + ']'
    return titles


def compare(preflight, audit):
    """Return per-operation deltas. Missing optional rows do not prove IPW need."""
    plans = _index(preflight, True)
    results = _index(audit, False)
    pending = _pending_titles(plans, results)
    items = []
    for name in dict.fromkeys([*plans, *results]):
        pi, p = plans.get(name, (None, {}))
        ai, a = results.get(name, (None, {}))
        conditional = p.get('conditional', False)
        if pi is None:
            status = 'extra'
        elif ai is None:
            status = 'conditional_not_executed' if conditional else 'missing'
        else:
            status = 'matched'
        before, after = p.get('record', {}), a.get('record', {})
        old, current = p.get('assessment', {}), a.get('assessment', {})
        differences = _changes(before, after) if status == 'matched' else []
        actual_only = {k: _scalar(v) for k, v in after.items()
                       if k in _NUMERIC and v is not None and before.get(k) is None}
        items.append(dict(id=name, label=a.get('label') or pending.get(name, name), status=status,
                          planned_index=pi, actual_index=ai, conditional=conditional,
                          differences=differences, actual_only=actual_only,
                          new_errors=_added(old.get('errors', []), current.get('errors', [])),
                          new_review=_added(old.get('review', []), current.get('review', []))))

    def affected(kind):
        return sum(any(d['kind'] == kind for d in item['differences']) for item in items)

    actual = [a['assessment'] for _, a in results.values()]
    counts = {status: sum(i['status'] == status for i in items)
              for status in ('matched', 'missing', 'extra', 'conditional_not_executed')}
    summary = dict(planned=len(plans), actual=len(results), **counts,
                   tool_changes=sum(any(d['kind'] == 'tool' or (
                       d['kind'] == 'numeric' and d['field'] in _TOOL_SIZE)
                       for d in item['differences']) for item in items),
                   numeric_changes=affected('numeric'), unread=affected('unread'),
                   subtype_changes=affected('subtype'), mapped_subtypes=affected('mapped_subtype'),
                   context_changes=affected('context'),
                   new_errors=sum(bool(i['new_errors']) for i in items),
                   new_review=sum(bool(i['new_review']) for i in items),
                   actual_errors=sum(bool(x['errors']) for x in actual),
                   actual_review=sum(bool(x['review']) and not x['errors'] for x in actual))
    return dict(version=1, simulation_only=True, production_release=False, summary=summary,
                items=items)
