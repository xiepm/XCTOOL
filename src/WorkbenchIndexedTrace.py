"""Bind an indexed bore decision before NX operations exist.

The initial feature lookup is immutable. A routed bore can use different
steps (or have no rows in that lookup). Record the separate geometric
decision before sequence(), then check it against the native targets.
"""
from copy import deepcopy
import hashlib
import json


def _check(ok, why):
    if not ok:
        raise ValueError('多面孔来源 · ' + why)


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':'))


def _digest(data):
    return hashlib.sha256(_json(data).encode('utf-8')).hexdigest()


def _tool(tool):
    # Local paths vary by installation. Identities include the content
    # digest, library index/offset or the manufacturer's catalog code.
    return {k: tool[k] for k in ('name', 'selected_id', 'sourcekind', 'dimensions_mm',
                                 'point_angle', 'sha256', 'library_sha256', 'catalog_code')
            if k in tool}


def prepare(plan, job):
    """Resolve from input geometry and resources only. Never accept an execution record."""
    import WorkbenchIndexed as indexed
    lookup = plan['process_lookup']
    features = {v['feature_id']: v for v in lookup['items']}
    _check(len(features) == len(lookup['items']), '输入特征重名')
    local = deepcopy(job)
    faces = {v['tag']: v for v in plan['analysis']['faces']}
    holes = indexed.hole_jobs(plan, local, faces)
    template = indexed.hole_template() if holes else None
    rows = []
    for i, (entry, first, steps) in enumerate(holes, 1):
        fid = entry['feature_id']
        src = features[fid]
        initial = [v.get('subtype') for v in src['stages']]
        decisions = []
        for j, (segment, sub, cutter, depth) in enumerate(steps, 1):
            stage = indexed.hole_stage(template, sub)
            if sub == 'HOLE_MILLING' and entry['kind'] == 'indexed_port':
                if local['port_routes'][fid]['seat_plan']['pattern'] == 'Spiral':
                    stage['title'] = '预孔内下刀 · 分层铣台肩'
            decisions.append(dict(name='SRC_DR_%03d_%d' % (i, j), index=j,
                                  stage=stage, tool=_tool(cutter),
                                  target=dict(segment, depth=depth, feature_drill=sub != 'HOLE_MILLING')))
        _check(decisions and src.get('level') != 'REF', fid + ' 缺少加工依据')
        rows.append(dict(feature_id=fid, kind=entry['kind'], face_tags=entry['face_tags'],
                         axis=first['axis'], dimensions_sha256=_digest(entry['dimensions']),
                         lookup_kind=src['kind'], lookup_subtypes=initial,
                         lookup_sha256=_digest(src), decisions=decisions))
    _check(len(rows) == len({r['feature_id'] for r in rows}), '重复的加工孔')
    return json.loads(_json(dict(source='indexed.hole_jobs/v1', strategy=job['strategy'],
                                  tool_library_sha256=lookup['tool_library']['sha256'],
                                  production_release=False, rows=rows)))


def validate(trace, state, pre):
    """Run before any toolpath, and again on the offline parameter receipt."""
    planned = {v['record']['name']: v['record'] for v in pre['items']}
    _check(len(planned) == len(pre['items']), '预检工序重名')
    _check(len(trace['rows']) == len(state['rows']), '候选孔数量不符')
    result = {}
    for source, row in zip(trace['rows'], state['rows']):
        key = source['feature_id']
        _check(all(_json(source[k]) == _json(row[k]) for k in ('feature_id', 'kind', 'face_tags', 'axis'))
               and row['rule'] == 'INDEXED_' + source['kind']
               and _digest(row['dimensions']) == source['dimensions_sha256'], key + ' 孔几何不符')
        _check(len(source['decisions']) == len(row['native']) == len(row['stages']), key + ' 工步数量不符')
        for decision, native, stage in zip(source['decisions'], row['native'], row['stages']):
            name = decision['name']
            _check(name in planned and name not in result and native['name'] == name and
                   _json(native['index']) == _json(decision['index']) and
                   _json(native['stage']) == _json(stage) == _json(decision['stage']), name + ' 原生工步来源不符')
            target, = native['targets']
            goal, tool, rec = decision['target'], decision['tool'], planned[name]
            _check(_json(_tool(target['tool'])) == _json(tool) and
                   target['feature_drill'] is goal['feature_drill'] and
                   _json({k: target['segment'][k] for k in goal}) == _json(goal),
                   name + ' 原生目标或选刀不符')
            _check(rec['subtype'] == stage['subtype'] and
                   rec['tool_id'] == tool['selected_id'] and
                   _json(rec['hole_diameter']) == _json(goal['diameter']) and
                   _json(rec['depth']) == _json(goal['depth']), name + ' 预检目标与工步不符')
            result[name] = key
    return result
