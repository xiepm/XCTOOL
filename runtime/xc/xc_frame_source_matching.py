"""Frame predicate/order transcription from the retained 1C9590 capture.

This recovers matching control flow, not the native geometric recognizer. Caller
dimensions remain explicitly independent measurements. System-table fallback,
unknown metrics and unread face attributes remain visible, never guessed.
"""
import copy
import math

POLICY = 'source_1c9590'
VERSION = '0.1.0'
EVIDENCE = {
    'rea': 'ev_52e26c43ab98a822d0aa7d37a29b13a86e2626a8a5dfe3bcab9fe6bee8f07f4f',
    'attribute_reader': 'ev_4c8366bcebac3a884e6dc4272fb5ba7ea6d7549a7cb3b3044b4cf58273a206e6',
    'complete_map': 'research/phase23_strategy/parent_frame_source_match.json',
    'predicate': 'research/phase23_strategy/frame_recognition_mode_1C94F0.c',
    'limitations': ['Historical capture may contain earlier runtime changes; not untouched vendor source.',
        'REA partial carrier has terminal-call truncations; full-map instruction evidence supplements it.',
        'Geometric scalar construction and system CSV fallback are not fully reconstructed here.'],
}
MATCH_POLICY = dict(identity=POLICY,
    ranges='upper > 0.01 and upper >= lower activates inclusive range; otherwise disabled',
    subtype='positive matching subtype suppresses subtype zero before face predicates',
    priority='first matching conditional per face; first ordinary block for remaining faces',
    ignored_in_this_consumer=['recognition mode', 'bottom radius'],
    dimensions='explicit independent caller metrics, not native recognizer equivalence')


def active(bounds):
    low, high = bounds
    return high > .01 and high >= low


def _state(checks):
    values = {c['status'] for c in checks}
    return 'no_match' if 'no_match' in values else 'unknown' if 'unknown' in values else 'match'


def _check(field, actual, expected, predicate):
    return dict(field=field, actual=actual, expected=expected,
        status='unknown' if actual is None else 'match' if predicate(actual) else 'no_match')


def _conditional(rec):
    # A half-filled selector is unresolved, never an ordinary fallback.
    return 1 <= rec['color'] <= 216 or bool(rec['attribute_title'] or rec['attribute_value'])


def _dimension_checks(feature, block):
    rec = block['recognition']; ranges = rec['ranges']
    checks = [_check('family', feature.get('family'), block['family'], lambda v:v == block['family'])]
    if block['subtype'] > 0:
        checks.append(_check('subtype', feature.get('subtype'), block['subtype'], lambda v:v == block['subtype']))
    enabled = any(active(ranges[k]) for k in ('length_mm','width_mm','depth_mm','inner_radius_mm'))
    enabled = enabled or active(rec['slope_range']) or _conditional(rec)
    checks.append(dict(field='recognition_enabled_1c94f0', status='match' if enabled else 'no_match'))
    # Also used by the alternative table filter, outside the full feature
    # parser. Sorting an unknown value (especially NaN) can repeat the known
    # side twice and turn an incomplete pair into a false dimension match.
    dims = {}
    for key in ('length_mm','width_mm','depth_mm'):
        value=feature.get(key)
        dims[key]=value if type(value) in (int,float) and math.isfinite(value) and value>=0 else None
    length, width = dims['length_mm'], dims['width_mm']
    if length is not None and width is not None:
        dims['length_mm'], dims['width_mm'] = max(length,width), min(length,width)
    elif active(ranges['length_mm']) or active(ranges['width_mm']):
        # Native compares a sorted pair. One missing component cannot establish it.
        dims['length_mm'] = dims['width_mm'] = None
    for key, value in dims.items():
        bounds = ranges[key]
        if not active(bounds):continue
        checks.append(_check(key,value,bounds,lambda v,b=bounds:b[0] <= v <= b[1]))
    if active(ranges['inner_radius_mm']):
        # +68 is the same S passed to 1D4210, NOT a generic CAD fillet radius.
        # 1B8070 assigns sentinels and bounded arc/inter-loop metrics to it.
        scalar=feature.get('source_feature_size_raw')
        if scalar is not None and (isinstance(scalar,bool) or not isinstance(scalar,(int,float)) or not math.isfinite(scalar)):
            raise ValueError('source_feature_size_raw must be finite or absent')
        bounds=ranges['inner_radius_mm']
        checks.append(_check('source_feature_size_raw',scalar,bounds,
            lambda v:v < .01 or bounds[0] <= v*.5 <= bounds[1]))
        checks[-1]['rule']='S < .01 skips comparison; otherwise inclusive S*.5; CAD inner_radius_mm is not substituted'
    if active(rec['slope_range']):
        # Do not silently reinterpret a degree value as the raw source scalar.
        value = feature.get('source_slope_raw')
        if value is not None and (isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value)):
            raise ValueError('source_slope_raw must be finite or absent')
        checks.append(_check('source_slope_raw',value,rec['slope_range'],
            lambda v:rec['slope_range'][0] <= v <= rec['slope_range'][1]))
    return checks


def _face_checks(face, rec):
    if bool(rec['attribute_title']) != bool(rec['attribute_value']):
        return [dict(field='face.string_attribute',status='unknown',reason='incomplete_source_selector')]
    # This consumer tests color equality even for an attribute-only condition.
    color=face.get('color')
    checks = [_check('face.color',color if type(color) is int else None,rec['color'],lambda v:v == rec['color'])]
    if checks[0]['status'] == 'no_match':return checks
    attrs = face.get('attributes')
    actual = None
    if isinstance(attrs,dict) and face.get('attributes_complete') is True:
        value = attrs.get(rec['attribute_title'])
        if isinstance(value,str):actual = value
        else:actual = ''
    checks.append(_check('face.string_attribute',actual,
        [rec['attribute_title'],rec['attribute_value']],lambda v:v == rec['attribute_value']))
    return checks


def _faces(feature):
    tags = feature.get('seed_face_tags',[])
    if not tags or any(type(t) is not int or t <= 0 for t in tags) or len(tags)!=len(set(tags)):
        raise ValueError('Unique positive seed face tags required for source frame matching')
    explicit = feature.get('match_faces')
    if explicit is not None:
        if (not isinstance(explicit,list) or not all(isinstance(x,dict) for x in explicit)
                or any(type(x.get('face_tag')) is not int for x in explicit)
                or [x.get('face_tag') for x in explicit] != tags):
            raise ValueError('match_faces must correspond exactly to ordered seed_face_tags')
        return copy.deepcopy(explicit)
    if len(tags)==1:
        return [dict(face_tag=tags[0],color=feature.get('color'),attributes=feature.get('attributes'),
            attributes_complete=feature.get('attributes_complete',False))]
    return [dict(face_tag=t,color=None,attributes=None,attributes_complete=False) for t in tags]


def match(feature, catalog, *, schema, version, row_intent):
    if catalog.get('domain') != 'frame' or feature.get('domain','frame') != 'frame':
        raise ValueError('source_1c9590 applies only to frame catalogs/features')
    faces = _faces(feature)
    out = dict(schema=schema,version=version,feature_id=feature['id'],status='no_match',
        selected_block_id=None,blocks=[],candidates=[],partitions=[],face_matches=[],diagnostics=[],
        match_policy=copy.deepcopy(MATCH_POLICY),source=copy.deepcopy(catalog['source']),
        evidence=copy.deepcopy(EVIDENCE),native_verified=False,original_semantics_complete=False)
    originals = {b['id']:b for b in catalog['blocks']}
    if len(originals)!=len(catalog['blocks']):raise ValueError('Duplicate frame block identity')
    lines={key:[] for key in originals}
    for row in catalog['rows']:
        if row['block_id'] not in lines:raise ValueError('Unknown frame block identity')
        lines[row['block_id']].append(row['source']['line'])
    for b in catalog['blocks']:
        checks = _dimension_checks(feature,b)
        actual=lines[b['id']]
        if (not actual or actual!=b.get('row_lines') or any(type(n)!=int or n<1 for n in actual)
                or actual!=sorted(set(actual))):
            checks.append(dict(field='strategy_rows',status='unknown',actual=actual,expected=b.get('row_lines')))
            out['diagnostics'].append(dict(code='SOURCE_FRAME_ROWS_UNRESOLVED',block_id=b['id']))
        out['blocks'].append(dict(id=b['id'],name=b['name'],source=copy.deepcopy(b['source']),
            status=_state(checks),conditions=checks,subtype=b['subtype'],conditional=_conditional(b['recognition'])))
    positive = any(b['status']=='match' and b['subtype']>0 for b in out['blocks'])
    maybe_positive = any(b['status']=='unknown' and b['subtype']>0 for b in out['blocks'])
    for b in out['blocks']:
        if positive and b['subtype']==0:
            b.update(status='no_match',suppressed_by_specific_subtype=True)
    eligible = [b for b in out['blocks'] if b['status']!='no_match']
    for face in faces:
        evaluations=[]
        for b in eligible:
            checks=copy.deepcopy(b['conditions'])
            if b['conditional']:checks.extend(_face_checks(face,originals[b['id']]['recognition']))
            evaluations.append(dict(block_id=b['id'],conditional=b['conditional'],status=_state(checks),conditions=checks))
        chosen=None; blocked=[]
        if maybe_positive and not positive:
            blocked=[b['id'] for b in eligible if b['subtype']>0 and b['status']=='unknown']
        else:
            # Conditional rows are evaluated in order even when a plain row precedes them.
            for e in evaluations:
                if not e['conditional']:continue
                if e['status']=='unknown':blocked.append(e['block_id'])
                elif e['status']=='match':chosen=e['block_id'];break
            if chosen is None and not blocked:
                for e in evaluations:
                    if e['conditional']:continue
                    if e['status']=='unknown':blocked.append(e['block_id']);break
                    if e['status']=='match':chosen=e['block_id'];break
        status='unknown' if blocked else 'matched' if chosen else 'fallback_required'
        if blocked:chosen=None
        out['face_matches'].append(dict(face_tag=face['face_tag'],status=status,
            selected_block_id=chosen,blocking_unknown_block_ids=blocked,evaluations=evaluations))
        if chosen:
            partition=next((p for p in out['partitions'] if p['block_id']==chosen),None)
            if partition is None:
                partition=dict(block_id=chosen,face_tags=[],row_lines=list(originals[chosen]['row_lines']))
                out['partitions'].append(partition)
            partition['face_tags'].append(face['face_tag'])
    states={f['status'] for f in out['face_matches']}
    if 'unknown' in states:out['status']='unknown'
    elif 'fallback_required' in states:out['status']='fallback_required'
    elif len(out['partitions'])==1:
        out.update(status='matched',selected_block_id=out['partitions'][0]['block_id'])
    else:out['status']='partitioned'
    if out['status']=='fallback_required':
        out['diagnostics'].append(dict(code='SOURCE_SYSTEM_FRAME_FALLBACK_NOT_BOUND',
            face_tags=[x['face_tag'] for x in out['face_matches'] if x['status']=='fallback_required']))
    if out['status']=='partitioned':
        out['diagnostics'].append(dict(code='SOURCE_FACE_PARTITIONS_REQUIRE_NATIVE_BINDING'))
    by_id={b['id']:b for b in out['blocks']}
    for row in catalog['rows']:
        b=by_id[row['block_id']]
        if b['status']=='no_match':continue
        kind,expected,diags=row_intent(row,'frame')
        out['candidates'].append(dict(id=row['id'],feature_id=feature['id'],feature=copy.deepcopy(feature),
            block_id=b['id'],source=copy.deepcopy(row['source']),fields=copy.deepcopy(row['fields']),
            raw_cells=list(row['cells']),domain='frame',kind=kind,match_status=b['status'],
            selected=b['id']==out['selected_block_id'],template=row['fields']['template'],subtype=row['fields']['subtype'],
            expected_nx_type=expected,diagnostics=diags,match_conditions=copy.deepcopy(b['conditions']),
            bound_tool_library=copy.deepcopy(catalog.get('bound_tool_library')),
            native_verified=False,original_semantics_complete=False))
    return out
