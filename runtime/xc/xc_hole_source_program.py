"""Complete matched hole rows and captured named-tool/child precedence.

Pure planning after caller-supplied analysis. Qualified near-diameter through holes
are clustered before matching; xc_hole_source_order schedules matched rows.
Does not execute NX. Automatic drills use the bounded original143374 candidate rule;
bounded resizing records can bind a caller-supplied current-NX plain drill
snapshot. The native executor must recapture it before any mutation. Named tool search
follows1423C0 first equal record after1467B0 diameter-descending sort. Equal
diameter duplicate-name ties remain unqualified; file order is not precedence.
"""
import copy
import hashlib
import json
import math
from pathlib import Path

import xc_part_process_config as config
import xc_hole_sequence_native as adapter
import xc_hole_sequence as sequence
import xc_frame_source_program as frame
import xc_source_child as child
import ms_tool_library_reader as library_reader
import xc_hole_auto_tool as auto_tool

ROOT=Path(__file__).resolve().parent
SCHEMA='xc.hole_source_program.v1'
CALLERS={11:('12D990','12DD61'),12:('12E890','12EAC4'),13:('12FF60','1300CA'),14:('1310D0','131300'),15:('132760','132990'),16:('133E40','13406E'),
         17:('134DF0','134F80'),18:('136220','1363A3'),19:('138440','138670'),20:('139AD0','139CFB'),21:('13AC30','13AD93'),22:('13B9F0','13BB62'),23:('13C8F0','13CA40'),27:('1375E0','137745')}
_NAMES=set(adapter.SOURCE_MODULES)|set(__import__('xc_frame_source_native').SOURCE_MODULES)|{Path(__file__).name,'xc_hole_auto_tool.py'}
_LOADED={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in sorted(_NAMES)}


def _need(ok,message):
    if not ok:raise ValueError('SOURCE_HOLE_'+message)


def _digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        allow_nan=False,separators=(',',':')).encode('utf8')).hexdigest()


def feature_clusters(analysis):
    """Bounded11A560/119F90 first-representative grouping before row matching.

    Up to32 full axial through cylinders within .01 of the first member's
    diameter share one feature. Different bounds/axes and other segment cases
    remain rejected. The first member after1173B0 supplies matching dimensions.
    Equal keys preserve the UF face enumeration before1173B0 insertion order.
    Identical descending two-stage through counterbores may share a group;
    every segment must have equal dimensions, bounds, axis and selectors.
    Upper diameters differing by more than .01 always split features before
    the remaining segment comparisons (source327,11AC2F/119FD1).
    With the same upper segment, lower diameters differing by more than .01
    split features. Near dimensions or other differences within a possible
    upper-diameter group remain unqualified.
    Identical complete conical blind cylinders share one family12 feature as
    observed in source317; near-D/depth and unequal cone tips remain unqualified.
    """
    holes=analysis['holes'];_need(len(holes)<=32,'AUTOMATIC_TREE_COUNT_UNQUALIFIED')
    omissions=adapter.matching.source_omitted_expansions(analysis)
    omitted={p['hole_index'] for p in omissions}
    records=[]
    for index in range(1,len(holes)+1):
        if index in omitted:continue
        f=adapter.matching.feature_from_analysis(analysis,index);s=f['segments'][0]
        records.append(dict(hole_index=index,diameter=s['diameter_mm'],family=f['family'],face_tag=s['face_tag']))
    multi=[r for r in records if r['family']==13]
    if len(multi)>1:
        faces_by_tag={f['tag']:f for f in analysis['faces']}
        def signature(record):
            h=holes[record['hole_index']-1]
            return [dict(diameter=s['diameter'],top=s['top_z'],bottom=s['bottom_z'],
                         **{k:faces_by_tag[s['face_tag']].get(k) for k in ('direction','color','attributes','attributes_complete')})
                    for s in h['segments']]
        signatures=[signature(r) for r in multi]
        for i,a in enumerate(signatures):
            for b in signatures[i+1:]:
                #11AC2F compares segments in order.119FD1 rejects the first
                #segment as soon as its diameter delta exceeds .01, so such
                #features need not share their shoulder depths or lower bore.
                #Source327 keeps M3(D7/3.5) and M8(D14.5/9) separate.
                if abs(a[0]['diameter']-b[0]['diameter'])>.01:continue
                aa,bb=copy.deepcopy(a),copy.deepcopy(b)
                x=aa[1].pop('diameter');y=bb[1].pop('diameter')
                _need(aa==bb and (x==y or abs(x-y)>.01),'MULTISEG_GROUPING_UNQUALIFIED')
    _need(len({r['face_tag'] for r in records})==len(records),'AUTOMATIC_TREE_EQUAL_DIAMETER_DUPLICATE_FACE')
    origin=None
    if len({r['diameter'] for r in records})!=len(records) or any(
        a['family']==b['family'] and abs(a['diameter']-b['diameter'])<=.01
        for i,a in enumerate(records) for b in records[i+1:]):
        origin=analysis.get('source_body_face_order')
        _need(isinstance(origin,dict) and origin.get('api')=='UF_MODL_ask_body_faces' and
              origin.get('part_tag')==analysis.get('part_tag') and origin.get('body_tag')==analysis.get('body_tag'),
              'AUTOMATIC_TREE_EQUAL_DIAMETER_UF_FACE_ORDER_REQUIRED')
        tags=origin.get('face_tags');faces=[f['tag'] for f in analysis['faces']]
        _need(type(tags) is list and all(type(t) is int and t>0 for t in tags) and
              len(tags)==len(set(tags))==len(faces) and set(tags)==set(faces),'AUTOMATIC_TREE_UF_FACE_ORDER_MEMBERSHIP')
        positions={t:i for i,t in enumerate(tags)};records.sort(key=lambda r:positions[r['face_tag']])
    records.sort(key=lambda r:r['diameter'])
    faces={f['tag']:f for f in analysis['faces']};groups=[]
    for record in records:
        group=None
        for candidate in groups:
            if candidate['family']!=record['family'] or abs(candidate['diameter']-record['diameter'])>.01:continue
            a=holes[candidate['representative_hole_index']-1];b=holes[record['hole_index']-1]
            fa=faces[candidate['face_tags'][0]];fb=faces[record['face_tag']]
            if (candidate['family']==11 and candidate['diameter']==record['diameter']==5. and
                    a['entry_z']==b['entry_z'] and a['bottom_z']==b['bottom_z'] and
                    fa['direction']==fb['direction'] and {fa.get('color'),fb.get('color')}=={108,186} and
                    fa.get('attributes_complete') is True and fb.get('attributes_complete') is True and
                    fa.get('attributes')==fb.get('attributes')=={}):
                #Source363 keeps the color108 M6 and color186 ordinary D5
                #as separate visible features before their rows are consumed.
                #This bounded observation does not locate color partitioning
                #inside119F90, or qualify other color/attribute combinations.
                continue
            if candidate['family']==13 and a['segments'][1]['diameter']!=b['segments'][1]['diameter']:
                #11AC10 compares both segments; equal upper diameter cannot
                #hide a lower-segment diameter difference beyond tolerance.
                continue
            if (candidate['family']==15 and candidate['diameter']==record['diameter'] and
                    a['entry_z']==b['entry_z'] and fa['direction']==fb['direction'] and
                    all(fa.get(k)==fb.get(k) for k in ('color','attributes','attributes_complete')) and
                    abs(a['bottom_z']-b['bottom_z'])>.01):
                # Same entry and full planar caps: unequal endpoint planes split
                # before CSV matching (119F90; original depth case82). Near-depth
                # tolerance cases remain unqualified, not silently rounded.
                continue
            group=candidate;break
        if group is None:
            groups.append(dict(representative_hole_index=record['hole_index'],members=[record['hole_index']],
                face_tags=[record['face_tag']],family=record['family'],diameter=record['diameter']));continue
        a=holes[group['representative_hole_index']-1];b=holes[record['hole_index']-1]
        if group['family']==12:
            # Source317 groups three complete conical blind cylinders before
            # matching538. Keep the raw unknown recognition snapshot unchanged.
            #119F90 compares kind,D,cylinder length and transformed endpoint;
            #only equal, fully qualified cone geometry is admitted here.
            na=adapter.matching.normalized_hole(analysis,group['representative_hole_index'])
            nb=adapter.matching.normalized_hole(analysis,record['hole_index'])
            ca,cb=na.get('conical_bottom'),nb.get('conical_bottom')
            _need(bool(ca) and bool(cb) and group['diameter']==record['diameter'] and
                  all(ca[k]==cb[k] for k in ('depth','junction_z','included_angle_degrees')) and
                  ca['apex'][2]==cb['apex'][2] and ca['face_tag']!=cb['face_tag'],
                  'CONICAL_GROUPING_UNQUALIFIED')
        else:
            _need(a['kind']!='unknown' and b['kind']!='unknown','CONICAL_GROUPING_UNQUALIFIED')
        fa=faces[group['face_tags'][0]];fb=faces[record['face_tag']]
        _need(group['family'] in (11,12,13,15) and
              a['entry_z']==b['entry_z'] and a['bottom_z']==b['bottom_z'] and
              fa['direction']==fb['direction'] and
              all(fa.get(k)==fb.get(k) for k in ('color','attributes','attributes_complete')),
              'AUTOMATIC_TREE_EQUAL_DIAMETER_SAME_FAMILY_GROUPING_UNQUALIFIED')
        group['members'].append(record['hole_index']);group['face_tags'].append(record['face_tag'])
    return dict(groups=groups,equal_diameter_input_origin=copy.deepcopy(origin),source_omissions=omissions,
        source='183310 UF order;1173B0 single-segment D order;11AB4A first group/119F90 predicate/11ACCD append',
        scope='1..32 holes; descending two-stage through counterbores with upper D differences>.01 split before remaining segments; identical geometry shares one group; same upper/lower bounds/axes/selectors with lower D differences>.01 split, near-D multi unqualified; single through or flatblind groups within .01 of first D and common bounds/axis/selectors; identical-D common-top flatblind bottom differences>.01 split, near-depth unqualified; complete conical blind family12 with identical D/depth/planes/tip/axis/selectors shares one group, near dimensions unqualified')


def adapt_selected(selected,decision):
    """Keep raw library provenance separate from1439AD runtime changes."""
    change=decision.get('adaptation')
    if change is None:return selected
    _need(change['kind']=='1439AD_existing_library_resize','ADAPTATION_UNQUALIFIED')
    out=copy.deepcopy(selected);base=out['original_record']
    _need(base['index']==change['source_index'] and base['name']['value']==change['source_name'],
          'ADAPTATION_SOURCE_MISMATCH')
    effective=copy.deepcopy(base);effective['name']['value']=change['name']
    effective['fields_by_memory_offset']['1B0']['value']=change['diameter']
    effective['fields_by_memory_offset']['230']['value']=change['angle_degrees']
    for i in (1,2,3):effective['integers_b'][i]['value']=0
    out.update(name=change['name'],effective_record=effective,runtime_adaptation=copy.deepcopy(change))
    out['source_name_field']=out['name_field'];out['name_field']=dict(value=change['name'],origin='1439AD')
    out['dimensions_mm']['D']=change['diameter']
    out['source_fields']=copy.deepcopy(out['fields'])
    out['fields']['1B0']=dict(value=change['diameter'],origin='1439D2',source_field=out['source_fields']['1B0'])
    for w in out['integer_metadata']['writes']:
        if w['memory_offset'] in change['zero_integer_offsets']:
            source=copy.deepcopy(w);w.clear();w.update(parameter=source['parameter'],value=0,kind='uf_int',
                memory_offset=source['memory_offset'],source_field=source,origin='143A15/143A20')
    out['integer_metadata']['number_policy']='143A15/143A20 reset three numbers; other library integer fields retained'
    out['id']=out['source_id']+':derived:'+_digest(change)
    return out


def default_selected(decision,library_sha256):
    """143A30 local runtime record, never represented as bytes from the library.

    1BCF0 owns empty strings/vectors;6CDE0 zeros geometry.143A30 sets
    D, angle, length200, flute150, flute count2 and family(0,2,0).
    Only consumed scalar fields are projected; object ownership is not modeled.
    """
    change=decision['adaptation']
    _need(change['kind']=='143A30_no_library_candidate' and decision['candidate_index'] is None,
          'DEFAULT_SOURCE_MISMATCH')
    def field(value,site):return dict(value=value,origin=site)
    values={k:0. for k in frame.tools.FIELD_KEYS}
    values.update({'1B0':change['diameter'],'268':200.,'2B0':150.,'230':change['angle_degrees'],'2B8':2})
    sites={'1B0':'143A4E','268':'143A66/1260F40','2B0':'143AB9/1260ED8',
           '230':'143A8D/143AA0','2B8':'143AC1'}
    fields={k:field(v,sites.get(k,'6CDE0')) for k,v in values.items()}
    runtime=dict(name=field(change['name'],'143A43'),fields_by_memory_offset=fields,
                 integers_a=[field(v,'143ACB/143AD5') for v in (0,2,0)],
                 integers_b=[field(0,'6CDE0/143AE0/143AEB') for _ in range(5)],children=[])
    writes=[dict(parameter=parameter,value=value,kind='uf_int',memory_offset=offset,origin=site)
            for parameter,value,offset,site in [(1017,2,'2B8','143AC1'),(1038,0,'0A4','143AE0'),
                                               (1040,0,'0A8','143AE0'),(1041,0,'0AC','143AEB')]]
    ident='runtime143A30:'+_digest(change)
    return dict(id=ident,source_id=ident,name=change['name'],runtime_record=runtime,
        runtime_adaptation=copy.deepcopy(change),record_origin='1BCF0/6CDE0/143A30 local default',
        no_encoded_library_record=True,rejected_library_sha256=library_sha256,
        name_field=copy.deepcopy(runtime['name']),fields=copy.deepcopy(fields),
        dimensions_mm={k:values[v] for k,v in frame.tools.DIMENSIONS.items()},
        source_units=None,interpretation_units='mm',type_code=0,
        integer_metadata=dict(schema='xc.source_tool.integer_metadata.v1',writes=writes,
          source_writer='BDA10 shared tail BE9B3..BEA11',number_policy='143A30 runtime defaults; no allocation',native_verified=False))


def qualify_resize_dependencies(holes,source_hole_order=None):
    steps=[s for h in holes for s in h['steps']]
    resized=[s for s in steps if s['tool_decision'].get('adaptation')]
    if not resized:return
    # 12B7F0..12B885 reloads before EVERY row, including named tools:
    # 1467F9/7EF20 destroys the old468 records;14691D/2216F0 reads the
    # selected file, then14696A sorts. A candidate mutation cannot carry into
    # the next row under the caller's sealed, unchanged library contract.
    # All row choices precede12B8A5 grouping and the generator dispatch.
    # Identical automatic derived records may therefore share a new name;
    # the generator first creates its operation via12CCC0, then the
    # representative143D00 call finds/creates and binds its native tool.
    # Distinct records or named-row references to a derived name stay blocked.
    automatic=[s for s in steps if '{自动' in s['source_row']['fields']['tool_name']]
    _need(all(s['tool_decision'].get('mode')=='143374_first_eligible_after1467B0_diameter_desc' or
              s['process_type']==11 and s['tool_decision'].get('mode')=='14268E_reverse1467B0_sorted_library_point_drill' and
              s['tool_decision'].get('adaptation') is None or
              s['process_type'] in (13,20,21,22,23) and s['tool_decision'].get('mode')=='143195_first_eligible_after1467B0_flat_mill' and
              s['tool_decision'].get('adaptation') is None or
              s['process_type']==15 and s['tool_decision'].get('mode')=='142989_first_eligible_after1467B0_tap' and
              s['tool_decision'].get('adaptation') is None or
              s['process_type'] in (17,18) and s['tool_decision'].get('mode')=='142B3E_142DED_automatic_chamfer' and
              s['tool_decision'].get('adaptation') is None for s in automatic),
          'RESIZE_AUTOMATIC_DECISION_UNQUALIFIED')
    if len(automatic)>1:
        _need(type(source_hole_order) is list and len(source_hole_order)==len(holes) and
              sorted(source_hole_order)==sorted(h['hole_index'] for h in holes),
              'RESIZE_SOURCE_ORDER_UNQUALIFIED')
    for step in resized:
        changed=step['tool_decision']['adaptation']
        _need(all(s is step or (s['source_row']['fields']['tool_name']!=changed['name'] and
                  ((s.get('selected_tool') or {}).get('name')!=changed['name'] or
                   ('{自动' in s['source_row']['fields']['tool_name'] and
                    s['tool_decision'].get('adaptation')==changed and
                    s.get('selected_tool')==step['selected_tool']))) for s in steps),
              'RESIZE_EXISTING_NX_NAME_DEPENDENCY_UNQUALIFIED')


def named_record(records,name):
    """146790/16DF60 sort by D descending, then142550 first exact name.

    Unique maximum diameter among a name's matches gives the same winner
    independently of unstable equal-D ordering of unrelated records. No family
    or reach filter is applied. The caller handles a missing-name NX fallback.
    """
    _need(isinstance(name,str) and name and '{自动' not in name,'NAMED_REFERENCE_REQUIRED')
    def diameter(r):return r['fields_by_memory_offset']['1B0']['value']
    _need(all(type(diameter(r)) in (int,float) and math.isfinite(diameter(r)) for r in records),'NONFINITE_LIBRARY_DIAMETER')
    matches=sorted([r for r in records if r['name']['value']==name],key=diameter,reverse=True)
    _need(len(matches)<2 or diameter(matches[0])!=diameter(matches[1]),'DUPLICATE_NAME_DIAMETER_TIE_UNQUALIFIED')
    return (matches[0] if matches else None),[r['index'] for r in matches]


def resolve_child(row,record):
    """143D00 after1423C0 tool-record copy; actual copied tool name is bound.

    Existing captured C5810/C5A50 primitives retain normalized child labels and
    prior output semantics. The source143D00 uses row+4A8 as input/output label.
    No-child does not itself invalidate literal fields or template-preserve.
    """
    f=row['fields'];process=int(f['process_type']);_need(process in CALLERS,'CALLER_UNPROVEN')
    parameters=child._bytes(f['tool_parameters']);name=child._bytes(record['name']['value'])
    work=child._prepare(record['children']);output=child._state(None,parameters);trace=[]
    if not name or name.lower()==b'none':
        trace.append(dict(event='tool_disabled_return',stage='143D00'))
    elif parameters and child._MARKER not in parameters:
        child._run(work,parameters,0,True,output,trace,'143E9E:explicit')
    else:
        output.update(label='',label_raw_hex='')
        label=child._PROCESS_LABELS.get(process,'').encode('gb18030')
        trace.append(dict(event='process_label_73D00',stage='143EC1',process_type=process,label=label.decode('gb18030')))
        if label:child._run(work,label,0,False,output,trace,'143F12:process')
        if not output['label_raw_hex']:
            child._run(work,child._bytes(f['name']),0,True,output,trace,'143F71:strategy_name')
    if name and name.lower()!=b'none' and not output['label_raw_hex'] and work:
        child._copy_child(work[0],output,trace,'143FC4:final','empty_output_final_first_child')
    return dict(selected=copy.deepcopy(output['original_child']),runtime_output=output,trace=trace,
        effective_children=[dict(index=c['index'],label=c['label_raw'].decode('gb18030')) for c in work],
        caller=dict(entry=CALLERS[process][0],setup_call=CALLERS[process][1]),
        source_setup=dict(range=['143D00','144238'],sha256='e46d4e8a54afe4b82af15c947cbfda890b119bb2b57e608158f06194e9aa7b97'),
        native_verified=False)


def _fields(row,selected_child):
    process=int(row['fields']['process_type'])
    if process==18 and selected_child is None and row['source']['line']==1172:
        # Source295: shipped two-stage chamfer has no child. C66A0 admits0;
        # C6950 requires>0, so its0 feed leaves the template600 untouched.
        f=row['fields'];_need(f['template']=='ms_cam_hole' and f['subtype']=='PLANAR_CHAMFER' and
            f['tool_name']=='D10-90' and [float(f[k]) for k in ('spindle_rpm','cut_feed','depth_per_cut','side_stock','floor_stock')]==[0.,0.,-2.,2.,-2.],
            'MULTISTAGE_CHAMFER_EMPTY_CHILD_SCOPE')
        fields={k:dict(raw=f[k],raw_number=float(f[k]),action='preserve' if k in ('cut_feed','depth_per_cut') else 'write',
            value=None if k in ('cut_feed','depth_per_cut') else float(f[k]),
            origin=dict(kind='initialized_empty_child') if k=='spindle_rpm' else dict(kind='strategy_literal'))
            for k in ('spindle_rpm','cut_feed','depth_per_cut','side_stock','floor_stock')}
        #136FB8..136FC7 converts the resolved side stock to -abs before9E620.
        #Source295 reads UF265=-2 from the shipped literal+2;299 exposed
        #the missing transform through a4mm cutter-path radius difference.
        fields['side_stock'].update(value=-abs(float(f['side_stock'])),rule='136FB8..136FC7 negative absolute')
        return dict(fields=fields,consumer_rva='136220',setup='143D00',mask=[1,1,0],native_ready=False,
            scope='shipped1172 empty child; RPM0 written/C66A0, feed0 skipped/C6950, depth disabled, side stock negative absolute')
    if process==16:
        #133E40 mask101, observed shipped row103 with an empty child record.
        f=row['fields'];_need(selected_child is None and float(f['spindle_rpm'])==0. and float(f['cut_feed'])==2. and
            all(float(f[k])==0. for k in ('depth_per_cut','side_stock','floor_stock')),'THREAD_FIELDS_SCOPE')
        fields={k:dict(raw=f[k],raw_number=float(f[k]),action='preserve' if k in ('floor_stock','depth_per_cut') else 'write',
            value=None if k in ('floor_stock','depth_per_cut') else float(f[k]),
            origin=dict(kind='initialized_empty_child') if k=='spindle_rpm' else dict(kind='strategy_literal'))
            for k in ('spindle_rpm','cut_feed','depth_per_cut','side_stock','floor_stock')}
        return dict(fields=fields,consumer_rva='133E40',setup='143D00',flags_call='1340EF',mask=[1,0,1],native_ready=False,
            scope='source210 empty child, spindle0/feed2 and zero stock/depth fields')
    if process in (11,12,13,14,15,18,19):return sequence.resolve_source_fields(row,selected_child)
    if process==17:return dict(status='specialized_geometry_consumer',source='134DF0; legacy entry adapter',native_ready=False)
    if process==27:
        f=row['fields']
        _need(float(f['spindle_rpm'])>0 and float(f['cut_feed'])>0 and float(f['depth_per_cut'])==0.,'COUNTERSINK_FIELDS_SCOPE')
        return dict(status='specialized_geometry_consumer',source='1375E0/137D30; legacy cycle5 and actual cone large diameter',
            mask=[0,0,1],depth_per_cut='literal zero preserves template',side_stock='not consumed',floor_stock='not consumed',native_ready=False)
    _need(process in (20,21,22,23),'FIELD_CONSUMER_UNPROVEN')
    #13BB67 mask01,01,01 ->1479F0;143D00 resolves feeds separately.
    slots=dict(spindle_rpm=0x28,cut_feed=0x30,depth_per_cut=0x48,side_stock=0x50,floor_stock=0x58)
    fields={}
    for key,offset in slots.items():
        raw=row['fields'][key];x=sequence._num(raw,key)
        field=fields[key]=dict(raw=raw,raw_number=x,action='preserve',value=None,origin=None)
        if process in (20,21) and key=='depth_per_cut':
            field['rule']=('139D1B' if process==20 else '13ADB6')+' mask110 preserves template depth';continue
        feed=key in ('spindle_rpm','cut_feed')
        if feed and x<=-.999 or key=='depth_per_cut' and abs(x+2)<=.01 or key.endswith('stock') and x<=-188:
            field['rule']='original_sentinel_preserves';continue
        inherit=feed and x<=0 or key=='depth_per_cut' and x<0 or key.endswith('stock') and x < -88
        value,origin=sequence._child_value(selected_child,offset) if inherit else (x,dict(kind='strategy_literal'))
        if key=='depth_per_cut' and value<=0:
            _need(not inherit,'INVALID_INHERITED_DEPTH');continue
        _need(not feed or value>0,'INVALID_FEED')
        field.update(action='write',value=value,origin=origin,rule='child' if inherit else 'literal')
    return dict(fields=fields,consumer_rva={20:'139AD0',21:'13AC30',22:'13B9F0',23:'13C8F0'}[process],setup='143D00',flags_call={20:'139D1B',21:'13ADB6',22:'13BB85',23:'13CA60'}[process],mask=[1,1,0] if process in (20,21) else [1,1,1],
        native_ready=False,unresolved=['Planar native writer and hole geometry binding'])


def effective_row_fields(step):
    """Keep CSV provenance while applying the observed1432C7 runtime segment."""
    fields=copy.deepcopy(step['source_row']['fields']);decision=step['tool_decision']
    if decision.get('mode')=='143195_first_eligible_after1467B0_flat_mill':
        assignment=decision.get('segment_assignment_reached',True)
        _need(step['process_type'] in (13,20,21,22,23) and int(fields['hole_segment'])==decision['original_hole_segment'] and
              decision['original_hole_segment'] in ((0,1,2) if step['process_type']==21 else (0,1)) and type(assignment) is bool and
              decision['runtime_hole_segment']==((decision['original_hole_segment'] or 1) if assignment else decision['original_hole_segment']),'MILL_RUNTIME_SEGMENT')
        fields['hole_segment']=str(decision['runtime_hole_segment'])
    return fields


def automatic_names(prepared):
    return sorted({s['tool_decision']['adaptation']['name'] for h in prepared['holes']
                   for s in h['steps'] if s['tool_decision'].get('adaptation')})


def existing_names(prepared):
    """Names read by matching or by the later143D00 execution binding.

    Library hits retain matching records and children. Existing native cutters
    may still be bound later without replacing those library records.
    Qualified library consumers retain their original matching record.
    """
    return sorted(set(automatic_names(prepared))|{s['tool_decision']['existing_NX_fallback_name']
        for h in prepared['holes'] for s in h['steps']
        if s['tool_decision'].get('existing_NX_fallback_name')}|{
        s['selected_tool']['name'] for h in prepared['holes'] for s in h['steps']
        if s['process_type'] in (11,12,13,14,15,16,17,18,19,20,21,22,23,27) and s.get('selected_tool') and
        not s['tool_decision'].get('adaptation')}|{
        s['source_row']['fields']['tool_name'] for h in prepared['holes'] for s in h['steps']
        if s['tool_decision'].get('no_candidate')})


def bind_existing_library_tool(selected,snapshot,process):
    """143D00 sets the native tag; library dimensions/metadata/children remain.

    Qualification reuses the proven plain-tool reader, but its projection must
    not replace the selected library record (unlike1425E3/143995 BBFB0).
    """
    _need('original_record' in selected and process in (11,12,13,14,15,16,17,18,19,20,21,22,23,27),'LIBRARY_BINDING_SCOPE')
    import xc_part_source_native as coordinator
    return coordinator.bind_existing_library_tool(selected,snapshot['tools'][selected['name']],
        source='143FCE validity ->14400F 919F0 ->144014 native tag ->1440E1 accept_member')


def existing_selected(snapshot,name,decision,process):
    """Consumed BBFB0 bounded-tool projection, not an encoded library record.

    CECE0 type2/subtype0 -> main0/type2/subtype0. BCDD2..BCE81 and
    BD2F3 read the UF values. Flat UF1/1 with exactzero1003/1004/1005 and
    nonCOUNTERSINKING_TOOL subtype maps to101/1/1 atCF1A2;BC10F/BD2B9
    read D/L/FL. The observed0/2/0 and101/1/1 MS classification follows
    CECE0 CED85..CEFD6 before the UF fallback. Existing D40-L35 holders
    remain native and untouched;6CDE0 leaves child438 empty.
    This pure projection authenticates no NX state; the native caller does.
    """
    item=snapshot['tools'][name];d=item['doubles'];ints=item['integers']
    drill=process==12;mill=process in (13,22) and not decision.get('adaptation')
    _need((drill or mill) and item['name']==name and item['family']==([2,0] if drill else [1,1]) and
          type(item['tag']) is int and item['tag']>0,'EXISTING_TOOL_SCOPE')
    import xc_part_source_native as coordinator
    coordinator.qualify_existing_fallback_classification(item,[0,2,0] if drill else [101,1,1])
    indices=(1000,1001,1002,1005,1016,1034,1035,1049,1053) if drill else (1000,1001,1002,1003,1004,1005,1034,1035,1049)
    unavailable=item.get('unavailable_doubles',{})
    _need(unavailable=={} or (mill and unavailable=={'1035':1345036}),'EXISTING_TOOL_READ_ERROR_UNQUALIFIED')
    _need(set(d)=={str(i) for i in indices}-set(unavailable) and
          all(type(v) in (float,int) and math.isfinite(v) for v in d.values()) and
          all(d[str(i)]>0 for i in (1000,1001,1002)),'EXISTING_TOOL_DIMENSIONS')
    _need(0<d['1016']<math.pi if drill else
          (item['subtype']!='COUNTERSINKING_TOOL' and all(d[str(i)]==0 for i in (1003,1004,1005))),
          'EXISTING_TOOL_DIMENSIONS_CLASSIFICATION')
    _need(set(ints)=={'1017','1038','1040','1041'} and all(type(v) is int for v in ints.values()),
          'EXISTING_TOOL_INTEGERS')
    values={k:0. for k in frame.tools.FIELD_KEYS}
    values.update({k:0. for k in ('230','240','258','2C8')})
    mapped={k:d[str(i)] for k,i in [('1B0',1000),('268',1001),('2B0',1002),('2C0',1034),('2C8',1035),('2E8',1049)] if str(i) in d}
    if drill:mapped.update({'240':d['1053'],'258':d['1005'],'230':d['1016']*57.29577951308235})
    mapped['2B8']=ints['1017'];values.update(mapped)
    fields={k:dict(value=v,origin='BBFB0 UF readback' if k in mapped else '6CDE0') for k,v in values.items()}
    family=(0,2,0) if drill else (101,1,1)
    runtime=dict(name=dict(value=name,origin='UF_OBJ_ask_name'),fields_by_memory_offset=fields,
        integers_a=[dict(value=v,origin='CECE0') for v in family],
        integers_b=[dict(value=v,origin='BBFB0') for v in (0,ints['1038'],ints['1040'],ints['1041'],0)],children=[])
    ident='nativeBBFB0:'+_digest(item)
    out=dict(id=ident,source_id=ident,name=name,runtime_record=runtime,native_reuse=copy.deepcopy(item),
        record_origin=('143995' if decision.get('adaptation') else '1425E3')+' ->919F0 existing name ->143B9F BBFB0',no_encoded_library_record=True,
        name_field=copy.deepcopy(runtime['name']),fields=copy.deepcopy(fields),
        dimensions_mm={k:values[v] for k,v in frame.tools.DIMENSIONS.items()},
        source_units=None,interpretation_units='mm',type_code=family[0],
        integer_metadata=dict(schema='xc.source_tool.integer_metadata.v1',
          writes=[dict(parameter=i,value=ints[str(i)],kind='uf_int',memory_offset=o,origin='BBFB0')
                  for i,o in [(1017,'2B8'),(1038,'0A4'),(1040,'0A8'),(1041,'0AC')]],
          number_policy='read existing values; no writes or allocation',native_verified=False))
    if decision.get('adaptation'):
        proposal=copy.deepcopy(decision['adaptation'])
        proposal.update(applied=False,requires_native_name_absent=False,original_mutates_library_record=False,
                        branch='existing name BBFB0; resize/default proposal not consumed')
        out['runtime_adaptation']=proposal
    return out


def validate_existing_snapshot(snapshot,part_tag):
    if snapshot is None:return
    saved=copy.deepcopy(snapshot);seal=saved.pop('sha256',None)
    _need(seal==_digest(saved) and snapshot['schema'] in ('xc.existing_automatic_drills.v1','xc.existing_tools.v2'),
          'EXISTING_SNAPSHOT_MODIFIED')
    _need(snapshot['part_tag']==part_tag and snapshot['names']==sorted(set(snapshot['names'])) and
          set(snapshot['tools'])<=set(snapshot['names']) and all(t['part_tag']==part_tag for t in snapshot['tools'].values()),
          'EXISTING_SNAPSHOT_OWNER')


def plan(analysis,selection_contract,*,existing_snapshot=None):
    for n,h in _LOADED.items():_need(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h,'MODULE_CHANGED_RELOAD:'+n)
    data=adapter.sources(selection_contract)
    library=library_reader.parse_bytes(data['library_bytes'],data['library_path'])
    _need(library['complete_structural_consumption'],'INCOMPLETE_TOOL_LIBRARY')
    automatic_preferences=auto_tool.preferences(selection_contract)
    validate_existing_snapshot(existing_snapshot,analysis['part_tag'])
    clusters=feature_clusters(analysis);holes=[]
    # Preserve analysis-index lookup order in this mapping; source tree order
    # is explicit infeature_clusters and is consumed by the scheduler.
    for cluster in sorted(clusters['groups'],key=lambda g:g['representative_hole_index']):
        index=cluster['representative_hole_index'];hole=adapter.matching.normalized_hole(analysis,index)
        matched=adapter.match(analysis,index,data);steps=[]
        if matched['ok']:
            for row in matched['rows']:
                f=row['fields'];process=int(f['process_type']);errors=[];record=None;decision={};named_existing=False
                if process not in CALLERS:errors.append('CALLER_UNPROVEN')
                if f['tool_name']=='{自动}' and process==11:
                    try:record,decision=auto_tool.select_point(row,library['records'])
                    except ValueError as exc:errors.append(str(exc))
                elif f['tool_name'] in ('{自动}','{自动平钻}') and process==12:
                    try:record,decision=auto_tool.select(row,hole,library['records'],automatic_preferences)
                    except ValueError as exc:errors.append(str(exc))
                elif f['tool_name']=='{自动}' and process in (13,20,21,22,23):
                    try:record,decision=auto_tool.select_mill(row,hole,library['records'])
                    except ValueError as exc:errors.append(str(exc))
                elif f['tool_name']=='{自动}' and process==14:
                    try:record,decision=auto_tool.select_ream(row,hole,library['records'])
                    except ValueError as exc:errors.append(str(exc))
                elif f['tool_name']=='{自动}' and process==15:
                    try:record,decision=auto_tool.select_tap(row,hole,library['records'])
                    except ValueError as exc:errors.append(str(exc))
                elif f['tool_name']=='{自动}' and process==16:
                    try:record,decision=auto_tool.select_thread_mill(row,hole,library['records'])
                    except ValueError as exc:errors.append(str(exc))
                elif f['tool_name']=='{自动}' and process in (17,18):
                    try:record,decision=auto_tool.select_chamfer(row,hole,library['records'],automatic_preferences)
                    except ValueError as exc:errors.append(str(exc))
                elif f['tool_name']=='{自动}' and process==19:
                    try:record,decision=auto_tool.select_bore(row,hole,library['records'])
                    except ValueError as exc:errors.append(str(exc))
                elif f['tool_name']=='{自动}' and process==27:
                    try:record,decision=auto_tool.select_countersink(row,hole,library['records'])
                    except ValueError as exc:errors.append(str(exc))
                elif '{自动' not in f['tool_name'] and f['tool_name']:
                    try:record,candidates=named_record(library['records'],f['tool_name'])
                    except ValueError as exc:candidates=[];errors.append(str(exc))
                    decision=dict(mode='1467B0_diameter_desc_then1423C0_first_exact_name',matching_indices=candidates,
                        source_sites=['14695F','14696A','146790','142550','14255F','14259A','143BAB','143BB1'],
                        existing_NX_fallback_implemented=process in (12,13,22),
                        existing_NX_fallback_scope='process12 drill or13/22 flat mill; empty or exact observed MS0/2/0 or101/1/1 classification; qualified existing D40-L35 holder preserved')
                    if record is None and not errors:
                        if process in (12,13,22):
                            decision.update(existing_NX_fallback_name=f['tool_name'],
                                fallback_source_sites=['142544','142598','1425AB','1425E3','143B96','143B9F'])
                            named_existing=existing_snapshot is not None and f['tool_name'] in existing_snapshot['tools']
                            if not named_existing:errors.append('NAMED_TOOL_MISSING_EXISTING_NX_NOT_FOUND' if existing_snapshot is not None else 'NAMED_TOOL_MISSING_EXISTING_NX_FALLBACK_UNBOUND')
                        else:errors.append('NAMED_TOOL_MISSING_EXISTING_NX_FALLBACK_UNBOUND')
                else:errors.append('AUTOMATIC_TOOL_PROCESS_UNSUPPORTED')
                selected=resolution=fields=None
                missing=decision.get('no_candidate',False)
                if missing:
                    _need(process in (13,14,15,16,17,18,19,20,21,22,23,27) and record is None and f['tool_name']=='{自动}','NO_CANDIDATE_SCOPE')
                    #No library record is copied;143D00 clears the child label,
                    #fails native lookup and returns before spindle/feed writes.
                    resolution=resolve_child(row,dict(name=dict(value=f['tool_name']),children=[]))
                    fields=_fields(row,None)
                    fields['feed_policy']='preserve_template_143D00_invalid_tool_return'
                    for key in ('spindle_rpm','cut_feed'):
                        if key in fields.get('fields',{}):
                            fields['fields'][key].update(action='preserve',value=None,origin=None,rule='143D00_invalid_tool_return')
                    if existing_snapshot is not None and f['tool_name'] in existing_snapshot['tools']:
                        errors.append('NO_CANDIDATE_NAMED_COLLISION_UNQUALIFIED')
                if record is not None or decision.get('adaptation',{}) or named_existing:
                    if named_existing:
                        selected=existing_selected(existing_snapshot,f['tool_name'],decision,process)
                        decision['existing_NX_reused']=True
                    elif record is None:
                        selected=default_selected(decision,library['sha256'])
                    else:
                        selected=frame.tools._record(record,library,data['library_bytes'],data['library_path'],None)
                        selected.update(source_id=selected['id'],original_record=copy.deepcopy(record),
                            record_sha256=hashlib.sha256(data['library_bytes'][record['offset']:record['end_offset']]).hexdigest(),
                            integer_metadata=frame.tool_integer_metadata(record,data['library_bytes']))
                        selected=adapt_selected(selected,decision)
                    change=decision.get('adaptation')
                    if change and existing_snapshot is not None and change['name'] in existing_snapshot['tools']:
                        selected=existing_selected(existing_snapshot,change['name'],decision,process)
                        decision['existing_NX_reused']=True
                        decision['adaptation_applied']=False
                    elif (not change and record is not None and process in (11,12,13,14,15,16,17,18,19,20,21,22,23,27) and
                          existing_snapshot is not None and selected['name'] in existing_snapshot['tools']):
                        selected=bind_existing_library_tool(selected,existing_snapshot,process)
                        decision['existing_NX_execution_reuse']=True
                    if process in CALLERS:
                        resolution=resolve_child(row,selected.get('effective_record') or selected.get('runtime_record') or record)
                        try:fields=_fields(row,resolution['selected'])
                        except (ValueError,TypeError,KeyError) as exc:errors.append('FIELD_UNRESOLVED:'+str(exc))
                steps.append(dict(id=row['id'],source_row=copy.deepcopy(row),process_type=process,
                    selected_tool=selected,tool_decision=decision,child_resolution=resolution,
                    source_fields=fields,errors=errors,matching_ready=not errors and not missing,
                    execution_ready=not errors,warnings=['NO_CAVITY_MILL_CANDIDATE_NO_TOOLPATH' if process==23 else 'NO_FACE_MILL_CANDIDATE_NO_TOOLPATH' if process==20 else 'NO_BORE_CANDIDATE_NO_TOOLPATH' if process==19 else 'NO_CYLINDER_MILL_CANDIDATE_NO_TOOLPATH' if process==13 else 'NO_PLANAR_MILL_CANDIDATE_NO_TOOLPATH' if process in (21,22) else 'NO_COUNTERSINK_CANDIDATE_NO_TOOLPATH' if process==27 else 'NO_CHAMFER_CANDIDATE_NO_TOOLPATH'] if missing else [],native_ready=False))
        holes.append(dict(hole_index=index,geometry_hole_indices=copy.deepcopy(cluster['members']),match=matched,steps=steps,
            matching_ready=matched['ok'] and bool(steps) and all(s['matching_ready'] for s in steps),
            execution_ready=matched['ok'] and bool(steps) and all(s['execution_ready'] for s in steps)))
    qualify_resize_dependencies(holes,[g['representative_hole_index'] for g in clusters['groups']])
    if existing_snapshot is not None:
        _need(existing_snapshot['names']==existing_names(dict(holes=holes)),'EXISTING_SNAPSHOT_NAMES')
    config.assert_current(selection_contract)
    out=dict(schema=SCHEMA,analysis_sha256=frame.analysis_digest(analysis),selection_contract=copy.deepcopy(selection_contract),
        source_modules=copy.deepcopy(_LOADED),tool_library_sha256=library['sha256'],automatic_preferences=automatic_preferences,holes=holes,feature_clusters=clusters,
        matched_row_count=sum(len(h['steps']) for h in holes),matching_ready=bool(holes) and all(h['matching_ready'] for h in holes),
        execution_ready=bool(holes) and all(h['execution_ready'] for h in holes),
        native_ready=False,whole_part_complete=False,
        unresolved=['automatic tools outside qualified finite D/H, map and bounded ordinary-drill reuse; named-tool ties and other rule syntax','same-family clusters, multisegment and multidirection hole tree scope',
                    'complete native13/22/18 and whole-part executor','existing-NX fallback outside process12 plain drills and13/22 flat endmills; full failure semantics'])
    if existing_snapshot is not None:out['existing_automatic_drills']=copy.deepcopy(existing_snapshot)
    out['sha256']=_digest(out);return out


def assert_current(prepared,analysis):
    saved=copy.deepcopy(prepared);seal=saved.pop('sha256',None);_need(seal==_digest(saved),'PLAN_MODIFIED')
    fresh=plan(analysis,prepared['selection_contract'],existing_snapshot=prepared.get('existing_automatic_drills'))
    _need(fresh==prepared,'PLAN_STALE');return fresh
