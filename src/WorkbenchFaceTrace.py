"""Session-local topology snapshots. Shared tags are not persistent CAD identities."""

VERSION = 'xc.face_trace/1'
_TAG = {'type': 'integer', 'minimum': 1}
_SNAPSHOT = {
    'type': 'array', 'minItems': 1, 'uniqueItems': True,
    'items': {
        'type': 'object', 'additionalProperties': False,
        'required': ['tag', 'uf_type', 'edge_tags'],
        'properties': {
            'tag': _TAG, 'uf_type': {'type': 'integer'},
            'edge_tags': {'type': 'array', 'items': _TAG, 'uniqueItems': True},
        },
    },
}
# Independent optional attachment on plan.json. Neither the hashed analysis nor
# the closed xc.face_review/1 and xc.coverage/1 contracts acquire new keys.
SCHEMA = {
    '$schema': 'https://json-schema.org/draft/2020-12/schema',
    'type': 'object', 'additionalProperties': False,
    'required': ['schema', 'scope', 'part_tag', 'body_tag', 'before', 'optimized'],
    'properties': {
        'schema': {'const': VERSION}, 'scope': {'const': 'NX_session'},
        'part_tag': _TAG, 'body_tag': _TAG, 'before': _SNAPSHOT, 'optimized': _SNAPSHOT,
    },
}


def snapshot(faces, kinds):
    """Copy primitive tags before Commit can invalidate the old NX objects."""
    return sorted((dict(tag=int(f.Tag), uf_type=kinds[int(f.Tag)],
                        edge_tags=sorted({int(e.Tag) for e in f.GetEdges()}))
                   for f in faces), key=lambda row: row['tag'])


def _tags(values):
    if (not isinstance(values, list) or any(type(t) is not int or t <= 0 for t in values)
            or len(set(values)) != len(values)):
        raise ValueError('优化追溯的面或边标识无效')
    return set(values)


def _index(rows):
    tags = _tags([row['tag'] for row in rows])
    if not tags or any(type(row['uf_type']) is not int for row in rows):
        raise ValueError('优化追溯缺面型或面清单')
    return {row['tag']: (row['uf_type'], _tags(row['edge_tags'])) for row in rows}


def _incidence(snapshot):
    result = {}
    for tag, (_, edges) in snapshot.items():
        for edge in edges:
            result.setdefault(edge, set()).add(tag)
    return result


def details(trace, preparation, analysis):
    """Compare tag inventories only. Never pair unmatched faces by order or proximity."""
    if (trace['schema'] != VERSION or trace['scope'] != 'NX_session'
            or any(type(trace[k]) is not int or trace[k] <= 0 or type(analysis[k]) is not int
                   for k in ('part_tag', 'body_tag'))
            or type(preparation['body_tag']) is not int
            or trace['part_tag'] != analysis['part_tag']
            or trace['body_tag'] != analysis['body_tag'] or trace['body_tag'] != preparation['body_tag']):
        raise ValueError('优化追溯与当前部件或实体不一致')
    before, optimized = _index(trace['before']), _index(trace['optimized'])
    current = _index(analysis['faces'])
    if 'source_body_face_order' in analysis:
        source = analysis['source_body_face_order']
        if (any(type(source[k]) is not int or source[k] != trace[k] for k in ('part_tag','body_tag'))
                or _tags(source['face_tags']) != current.keys()):
            raise ValueError('优化追溯与原生实体面清单不一致')
    if (any(type(preparation[k]) is not int for k in ('before', 'after'))
            or len(before) != preparation['before'] or len(optimized) != preparation['after']
            or current.keys() != _tags(preparation['face_tags'])
            or len(current) != preparation['after'] or type(preparation['changed']) is not bool
            or (not preparation['changed'] and not before == optimized == current)):
        raise ValueError('优化追溯与优化前后面清单不一致')
    # Quick placement may have transformed the body after Optimize Face.
    # Publish both changes independently; the final analysis owns all bindings.
    changes = []
    for label, old, new in (('优化前 → 优化后', before, optimized),
                            ('优化后 → 本次分析', optimized, current)):
        common = old.keys() & new.keys()
        changed = {t for t in common if old[t] != new[t]}
        # An edge tag can survive while the face on its other side changes.
        # Keep this disjoint from the existing type/edge-list delta.
        old_owners, new_owners = _incidence(old), _incidence(new)
        neighbours = {t for t in common - changed if any(
            old_owners[e] != new_owners[e] for e in old[t][1])}
        changes.append((label, sorted(old.keys() - new.keys()), sorted(new.keys() - old.keys()),
                        sorted(changed), sorted(neighbours)))
    revived = (before.keys() - optimized.keys()) & current.keys()
    return changes, sorted(revived)


def compare(trace, preparation, analysis):
    """Original four-column projection for existing report consumers."""
    changes, _ = details(trace, preparation, analysis)
    return [row[:4] for row in changes]


def complete_sample_axes(label):
    """Audit the existing descriptive field. A legacy Z summary covers no side axes."""
    if not isinstance(label, str):
        return False
    names = []
    for part in label.split(' · '):
        axes, _, state = part.partition(' ')
        if state not in ('未见遮挡', '部分遮挡', '有遮挡'):
            return False
        names.extend(axes.split('/'))
    return len(names) == 6 and set(names) == {'+X', '-X', '+Y', '-Y', '+Z', '-Z'}
