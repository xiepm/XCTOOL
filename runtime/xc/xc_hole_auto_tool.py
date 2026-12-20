"""Finite source143374 drill selection, resize and no-candidate default planning.

The source scans the1467B0 diameter-descending library. Library v6 loader
221EB6 copies1B0 to the legacy B0 diameter used by this branch. No implicit
flute-depth constraint is present. This module plans; it never creates tools.
"""
import math
import re
import struct
from pathlib import Path
import xc_part_process_config as config


def need(ok, code):
    if not ok:raise ValueError('SOURCE_AUTO_DRILL_'+code)


def number(value):
    need(type(value) in (int,float) and math.isfinite(value),'NONFINITE_NUMBER')
    return float(value)


def rule_bounds(text, *, keys=('D','H')):
    """1469E0 normal D/H tokens, restricted to unsigned finite decimals.

    Single values and two endpoints separated by / or - are admitted. Reversed
    endpoints sort ascending and later repeated keys replace earlier keys.
    Malformed tokens, expressions, signed/scientific numbers and range-file
    rules remain unqualified; this is not a permissive replacement parser.
    """
    need(isinstance(text,str),'RULE_PARSER_UNQUALIFIED')
    need(keys in (('D','H'),('D','R','H')),'RULE_KEYS_UNQUALIFIED')
    bounds={key:[-1.,-1.] for key in keys};tokens=[]
    if not text:return dict(bounds=bounds,tokens=tokens,scope='empty')
    num=r'(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,3})?'
    pattern=re.compile(r'\[(['+''.join(keys)+r']):('+num+r')(?:([/-])('+num+r'))?\]')
    pos=0
    while pos<len(text):
        m=pattern.match(text,pos);need(m is not None,'RULE_PARSER_UNQUALIFIED')
        a=float(m[2]);b=float(m[4]) if m[4] is not None else a
        bounds[m[1]]=sorted([a,b]);tokens.append(dict(raw=m[0],key=m[1],bounds=list(bounds[m[1]])))
        pos=m.end()
    return dict(bounds=bounds,tokens=tokens,scope='unsigned finite D/H decimal tokens')


def _sort_indices(diameters,ideal=None):
 a=list(range(len(diameters)))
 def less(x,y):return diameters[x]>diameters[y]
 def swap(x,y):a[x],a[y]=a[y],a[x]
 def med3(first,mid,last):
  if less(a[mid],a[first]):swap(mid,first)
  if less(a[last],a[mid]):
   swap(last,mid)
   if less(a[mid],a[first]):swap(mid,first)
 def median(first,mid,last):
  if last-first>40:
   step=(last-first+1)//8
   med3(first,first+step,first+2*step)
   med3(mid-step,mid,mid+step)
   med3(last-2*step,last-step,last)
   med3(first+step,mid,last-step)
  else:med3(first,mid,last)
 def partition(first,last):
  mid=first+(last-first)//2;median(first,mid,last-1)
  pfirst=mid;plast=mid+1
  while first<pfirst and not less(a[pfirst-1],a[pfirst]) and not less(a[pfirst],a[pfirst-1]):pfirst-=1
  while plast<last and not less(a[plast],a[pfirst]) and not less(a[pfirst],a[plast]):plast+=1
  right=plast;left=pfirst
  while True:
   while right<last:
    if less(a[pfirst],a[right]):right+=1
    elif less(a[right],a[pfirst]):break
    else:
     if plast!=right:swap(plast,right)
     plast+=1;right+=1
   while first<left:
    cand=left-1
    if less(a[cand],a[pfirst]):left-=1
    elif less(a[pfirst],a[cand]):break
    else:
     pfirst-=1
     if pfirst!=cand:swap(pfirst,cand)
     left-=1
   if left==first:
    if right==last:return pfirst,plast
    if plast!=right:swap(pfirst,plast)
    plast+=1;swap(pfirst,right);pfirst+=1;right+=1
   elif right==last:
    left-=1;pfirst-=1
    if left!=pfirst:swap(left,pfirst)
    plast-=1;swap(pfirst,plast)
   else:left-=1;swap(right,left);right+=1
 def adjust(first,hole,length,value):
  top=hole;second=hole*2+2
  while second<length:
   if less(a[first+second],a[first+second-1]):second-=1
   a[first+hole]=a[first+second];hole=second;second=hole*2+2
  if second==length:a[first+hole]=a[first+length-1];hole=length-1
  parent=(hole-1)//2
  while top<hole and less(a[first+parent],value):
   a[first+hole]=a[first+parent];hole=parent;parent=(hole-1)//2
  a[first+hole]=value
 def heapsort(first,last):
  n=last-first
  for hole in range(n//2-1,-1,-1):adjust(first,hole,n,a[first+hole])
  for n in range(n,1,-1):
   value=a[first+n-1];a[first+n-1]=a[first];adjust(first,0,n-1,value)
 def insertion(first,last):
  for j in range(first+1,last):
   value=a[j];k=j
   while k>first and less(value,a[k-1]):a[k]=a[k-1];k-=1
   a[k]=value
 def sorting(first,last,budget):
  while last-first>32:
   if budget<=0:heapsort(first,last);return
   lo,hi=partition(first,last);budget=budget//2+(budget//2)//2
   if lo-first<last-hi:sorting(first,lo,budget);first=hi
   else:sorting(hi,last,budget);last=lo
  insertion(first,last)
 sorting(0,len(a),len(a) if ideal is None else ideal)
 return a


def library_order(records):
    """1467B0 ->16DF60, including original equal-D partition/heap ordering.

    Sort the whole library before filtering. Finite keys and at most1024
    records are qualified; normal record copies preserve their full metadata.
    """
    need(len(records)<=1024,'LIBRARY_SIZE_UNQUALIFIED')
    ds=[number(r['fields_by_memory_offset']['1B0']['value']) for r in records]
    return [records[i] for i in _sort_indices(ds)]


def candidate(records, target, *, tool_use=101, flat=False, length_min=-1., length_max=-1.):
    """143374..1434DE after the original full-library sort.

    Ordinary drill angle excludes abs(angle-90)<=.01 and abs(angle-180)<=.01.
    Flat drill requires abs(angle-180)<.01 (strict). Length filter activates
    only for a positive upper bound; its endpoints are inclusive.
    """
    target=number(target);length_min=number(length_min);length_max=number(length_max)
    need(type(tool_use) is int and -(1<<31)<=tool_use<(1<<31),'INVALID_TOOL_USE')
    need(type(flat) is bool,'INVALID_FLAT_MODE')
    eligible=[];trace=[]
    for r in library_order(records):
        f=r['fields_by_memory_offset']
        d=number(f['1B0']['value']);angle=number(f['230']['value']);length=number(f['268']['value'])
        family=[v['value'] for v in r['integers_a']]
        use=r['integers_b'][0]['value'];reasons=[]
        if family!=[0,2,0] and not (family==[106,1,1] and r.get('legacy',{}).get('version')==1):reasons.append('family_28_2C_30')
        if tool_use>101 and use!=tool_use:reasons.append('use_A0')
        if length_max>0 and not length_min<=length<=length_max:reasons.append('length_268')
        if d>target:reasons.append('diameter_B0')
        if not (abs(angle-180)<.01 if flat else abs(angle-90)>.01 and abs(angle-180)>.01):
            reasons.append('angle_230')
        trace.append(dict(index=r['index'],diameter=d,rejected_by=reasons))
        if not reasons:eligible.append(r)
    return (eligible[0] if eligible else None),trace


def point_candidate(records, *, tool_use=101, diameter_min=-1., diameter_max=-1., length_min=-1., length_max=-1.):
    """14268E..142797 scans the sorted library backwards for0/2/4.

    Point drills use inclusive lower/exclusive upper diameter, default6..1000,
    and an optional inclusive length interval. Feature diameter is not read.
    """
    lo=number(diameter_min);hi=number(diameter_max)
    length_min=number(length_min);length_max=number(length_max)
    need(type(tool_use) is int and -(1<<31)<=tool_use<(1<<31),'INVALID_TOOL_USE')
    if not (lo>0 and hi>=lo):lo,hi=6.,1000.
    trace=[];selected=None
    for r in reversed(library_order(records)):
        f=r['fields_by_memory_offset'];d=number(f['1B0']['value']);length=number(f['268']['value']);reasons=[]
        if [v['value'] for v in r['integers_a']]!=[0,2,4]:reasons.append('family_28_2C_30')
        if tool_use>101 and r['integers_b'][0]['value']!=tool_use:reasons.append('use_A0')
        if not lo<=d<hi:reasons.append('diameter_lower_inclusive_upper_exclusive')
        if length_max>0 and not length_min<=length<=length_max:reasons.append('length_268')
        trace.append(dict(index=r['index'],diameter=d,rejected_by=reasons))
        if not reasons:selected=r;break
    return selected,trace


def select_point(row,records):
    f=row['fields'];need(int(f['process_type'])==11 and f['tool_name']=='{自动}','POINT_PROCESS_UNQUALIFIED')
    rule=rule_bounds(f['auto_tool_rule']);d=rule['bounds']['D'];h=rule['bounds']['H']
    rec,trace=point_candidate(records,tool_use=int(f['tool_use']),diameter_min=d[0],diameter_max=d[1],length_min=h[0],length_max=h[1])
    need(rec is not None,'NO_POINT_DRILL_CANDIDATE')
    return rec,dict(mode='14268E_reverse1467B0_sorted_library_point_drill',rule=rule,candidate_index=rec['index'],
        candidate_trace=trace,adaptation=None,feature_diameter_consumed=False,
        source_sites=['142683','1426F3','142711','14272E','142740','14274F','142755','142787'],
        diameter_upper_exclusive=True,auto_create_preferences_consumed=False,full_automatic_tool_semantics=False)


def chamfer_candidate(records, target, *, process, find_drill=True, find_mill=True,
                      tool_use=101, length_min=-1., length_max=-1.):
    """142B3E/142DED:17 reverse scan at >=D*1.4;18 forward at <=D*.8.

    Process17 takes family/angle/diameter from the reverse candidate but
    use_A0 and length268 from the forward ordinal. Preserve this source
    indexing, rather than silently substituting the candidate's fields.
    """
    need(process in (17,18),'CHAMFER_PROCESS_UNQUALIFIED')
    target=number(target);need(target>0,'NONPOSITIVE_TARGET')
    lo=number(length_min);hi=number(length_max)
    need(type(find_drill) is bool and type(find_mill) is bool,'CHAMFER_FLAGS_UNQUALIFIED')
    need(type(tool_use) is int and -(1<<31)<=tool_use<(1<<31),'INVALID_TOOL_USE')
    ordered=library_order(records);trace=[]
    scan=list(reversed(ordered)) if process==17 else ordered
    for ordinal,r in enumerate(scan):
        f=r['fields_by_memory_offset'];family=[v['value'] for v in r['integers_a']]
        d=number(f['1B0']['value']);drill=family==[0,2,0];mill=family==[0,1,5];reasons=[]
        if not ((find_drill and drill or find_mill and mill) if process==17 else mill):
            reasons.append('family_or_enabled_search')
        if drill:
            if abs(number(f['230']['value'])-90.)>=.01:reasons.append('drill_angle_90')
        elif mill:
            if abs(number(f['248']['value'])-45.)>=.01:reasons.append('mill_angle_45')
            if abs(d-number(f['200']['value'])*2.)>=.01:reasons.append('mill_diameter_twice_chamfer_length')
        filter_record=ordered[ordinal] if process==17 else r
        if tool_use>101 and filter_record['integers_b'][0]['value']!=tool_use:reasons.append('use_A0')
        if hi>0 and not lo<=number(filter_record['fields_by_memory_offset']['268']['value'])<=hi:reasons.append('length_268')
        if process==17 and d<target*1.4:reasons.append('diameter_below_target_times_1_4')
        if process==18 and d>target*.8:reasons.append('diameter_above_target_times_0_8')
        trace.append(dict(index=r['index'],diameter=d,filter_record_index=filter_record['index'],rejected_by=reasons))
        if not reasons:return r,trace
    return None,trace


def select_chamfer(row,hole,records,policy):
    f=row['fields'];process=int(f['process_type'])
    need(process in (17,18) and f['tool_name']=='{自动}','CHAMFER_PROCESS_UNQUALIFIED')
    segments=hole['segments'];multi=len(segments)==2 and hole.get('kind')=='stepped_through' and process==18
    need(len(segments)==1 or multi,'CHAMFER_MULTI_SEGMENT_UNQUALIFIED')
    segment=int(f['hole_segment']);need(segment in (0,1),'SEGMENT_UNQUALIFIED')
    ds=[number(s['diameter']) for s in segments]
    need(all(d>0 for d in ds) and (not multi or ds[0]>ds[1]),'NONPOSITIVE_TARGET')
    #1427C0/1427CB use the feature's minimum and maximum, respectively.
    #Original171 uses0 for18; other stepped segment selections await native proof.
    need(not multi or segment==0,'CHAMFER_STEPPED_SEGMENT_UNQUALIFIED')
    diameter=min(ds)
    rule=rule_bounds(f['auto_tool_rule']);lo,hi=rule['bounds']['D'];use_range=hi>0 and hi>=lo
    #1427EC/1427F2 assign min and max separately. Segment selection overrides
    #only the minimum, leaving the maximum consumed by process17 unchanged.
    lower=lo if use_range else diameter;upper=hi if use_range else max(ds)
    if segment>0:lower=ds[segment-1]
    need(lower>0 and abs(lower*1000-round(lower*1000))<=1e-10,'DIAMETER_FORMATTING_UNQUALIFIED')
    lower=float(format(lower,'.3f'));target=upper if process==17 else lower
    pref=policy.get('chamfer');need(isinstance(pref,dict),'CHAMFER_PREFERENCES_UNQUALIFIED')
    rec,trace=chamfer_candidate(records,target,process=process,find_drill=pref['find_drill']['effective'],
        find_mill=pref['find_mill']['effective'],tool_use=int(f['tool_use']),
        length_min=rule['bounds']['H'][0],length_max=rule['bounds']['H'][1])
    #142D85/142EF7 and143BA6 leave the automatic row when no record is found.
    #Source160/187 persist NONE operations; native compilation qualifies each
    #legacy17/planar18 geometry separately before allowing residual writes.
    return rec,dict(mode='142B3E_142DED_automatic_chamfer',rule=rule,candidate_index=rec['index'] if rec else None,
        no_candidate=rec is None,
        candidate_trace=trace,adaptation=None,process_type=process,feature_diameter=diameter,hole_segment=segment,
        target_diameter=target,diameter_boundary=target*(1.4 if process==17 else .8),
        scan_direction='reverse' if process==17 else 'forward',preferences=pref,
        preference_flags_consumed=process==17,forward_ordinal_use_length=process==17,
        source_sites=['1427D5','1427EC','1427F2','14284A','142B3E','142C81','142CF4','142D0E','142D85','142DED','142EF7'],
        implicit_flute_depth_filter=False,auto_create_preferences_consumed=False,full_automatic_tool_semantics=False)


def countersink_candidate(records,target,*,tool_use=101,length_min=-1.,length_max=-1.):
    """142F51..14309D reverse0/2/0 scan; not90deg and D>=target+.5.

    Like17, the source reads use and length from the forward ordinal while
    family, angle and diameter come from the reverse candidate.180deg is
    not excluded by this branch. There is no implicit flute-depth filter.
    """
    target=number(target);lo=number(length_min);hi=number(length_max)
    need(target>0,'NONPOSITIVE_TARGET')
    need(type(tool_use) is int and -(1<<31)<=tool_use<(1<<31),'INVALID_TOOL_USE')
    ordered=library_order(records);trace=[]
    for ordinal,r in enumerate(reversed(ordered)):
        f=r['fields_by_memory_offset'];other=ordered[ordinal];d=number(f['1B0']['value']);reasons=[]
        if [v['value'] for v in r['integers_a']]!=[0,2,0]:reasons.append('family_28_2C_30')
        if tool_use>101 and other['integers_b'][0]['value']!=tool_use:reasons.append('forward_use_A0')
        if hi>0 and not lo<=number(other['fields_by_memory_offset']['268']['value'])<=hi:reasons.append('forward_length_268')
        if abs(number(f['230']['value'])-90.)<=.01:reasons.append('angle_90_excluded')
        if d<target+.5:reasons.append('diameter_below_target_plus_0_5')
        trace.append(dict(index=r['index'],diameter=d,filter_record_index=other['index'],rejected_by=reasons))
        if not reasons:return r,trace
    return None,trace


def select_countersink(row,hole,records):
    f=row['fields'];need(int(f['process_type'])==27 and f['tool_name']=='{自动}','COUNTERSINK_PROCESS_UNQUALIFIED')
    need(len(hole['segments'])==1 and int(f['hole_segment']) in (0,1),'COUNTERSINK_SEGMENT_UNQUALIFIED')
    diameter=number(hole['segments'][0]['diameter']);rule=rule_bounds(f['auto_tool_rule']);lo,hi=rule['bounds']['D']
    target=hi if hi>0 and hi>=lo else diameter;cone=hole.get('conical_entry')
    if cone:target=number(cone['large_diameter'])
    rec,trace=countersink_candidate(records,target,tool_use=int(f['tool_use']),length_min=rule['bounds']['H'][0],length_max=rule['bounds']['H'][1])
    return rec,dict(mode='142F51_reverse1467B0_drill_countersink',rule=rule,candidate_index=rec['index'] if rec else None,candidate_trace=trace,no_candidate=rec is None,
        adaptation=None,feature_diameter=diameter,target_diameter=target,diameter_boundary=target+.5,
        actual_cone_overrides_rule=bool(cone),forward_ordinal_use_length=True,
        source_sites=['1427F2','142F51','142F6B','142F7D','142FF0','14300E','143025','143041','143057','14308D'],
        implicit_flute_depth_filter=False,auto_create_preferences_consumed=False,full_automatic_tool_semantics=False)


def mill_candidate(records, segment_diameter, *, tool_use=101, diameter_min=-1., diameter_max=-1.,
                   radius_min=-1., radius_max=-1., length_min=-1., length_max=-1.):
    """143195..14336F first eligible flat mill in full-library sorted order.

    Main type101/103 or exact0/1/1, optional D/R/H/use, then both angle
    fields<.01 and D<=segmentD*.8. Source does not take absolute angles.
    D bounds need positive lower; R bounds admit zero. Endpoints inclusive.
    """
    sd=number(segment_diameter);need(sd>0,'NONPOSITIVE_TARGET')
    dlo=number(diameter_min);dhi=number(diameter_max);rlo=number(radius_min);rhi=number(radius_max)
    hlo=number(length_min);hhi=number(length_max)
    need(type(tool_use) is int and -(1<<31)<=tool_use<(1<<31),'INVALID_TOOL_USE')
    trace=[]
    for r in library_order(records):
        f=r['fields_by_memory_offset'];d=number(f['1B0']['value']);radius=number(f['1D0']['value']);length=number(f['268']['value'])
        family=[v['value'] for v in r['integers_a']];reasons=[]
        if family[0] not in (101,103) and family!=[0,1,1]:reasons.append('family_28_2C_30')
        if tool_use>101 and r['integers_b'][0]['value']!=tool_use:reasons.append('use_A0')
        if dlo>0 and dhi>=dlo and not dlo<=d<=dhi:reasons.append('diameter_B0')
        if rlo>=0 and rhi>=rlo and not rlo<=radius<=rhi:reasons.append('radius_1D0')
        if hhi>0 and not hlo<=length<=hhi:reasons.append('length_268')
        segment_assignment_reached=not reasons
        if not number(f['250']['value'])<.01:reasons.append('angle_250')
        if not number(f['248']['value'])<.01:reasons.append('angle_248')
        if not d<=sd*.8:reasons.append('segment_diameter_times_0_8')
        trace.append(dict(index=r['index'],diameter=d,rejected_by=reasons,segment_assignment_reached=segment_assignment_reached))
        if not reasons:return r,trace
    return None,trace


def select_mill(row,hole,records):
    f=row['fields'];process=int(f['process_type'])
    need(process in (13,20,21,22,23) and f['tool_name']=='{自动}','MILL_PROCESS_UNQUALIFIED')
    segments=hole['segments'];multi=len(segments)==2 and hole.get('kind')=='stepped_through' and process in (13,20,21,23)
    need(len(segments)==1 or multi,'MILL_MULTI_SEGMENT_UNQUALIFIED')
    segment=int(f['hole_segment']);need(segment in ((0,1,2) if multi and process==21 else (0,1)),'MILL_SEGMENT_UNQUALIFIED')
    #143187's mask includes21; original234 selects the same upper-segment
    #bullnose for roughing and shoulder finishing. Other21 geometry is open.
    need(process!=21 or multi and segment in (1,2),'PLANAR21_SEGMENT_UNQUALIFIED')
    ds=[number(s['diameter']) for s in segments]
    need(all(d>0 for d in ds) and (not multi or ds[0]>ds[1]),'NONPOSITIVE_TARGET')
    #1432C7 replaces0 by1, then1432F9 reads that segment, not the feature min.
    diameter=ds[(segment or 1)-1]
    rule=rule_bounds(f['auto_tool_rule'],keys=('D','R','H'));d,r,h=[rule['bounds'][k] for k in ('D','R','H')]
    rec,trace=mill_candidate(records,diameter,tool_use=int(f['tool_use']),diameter_min=d[0],diameter_max=d[1],
        radius_min=r[0],radius_max=r[1],length_min=h[0],length_max=h[1])
    #1432C7 is reached only after family/use/D/R/H filters. Source252 keeps
    #segment0 when every candidate fails before that site; angle/ceiling
    #rejections occur later and can still leave segment1 without a tool.
    assignment=any(x['segment_assignment_reached'] for x in trace)
    runtime_segment=(segment or 1) if assignment else segment
    return rec,dict(mode='143195_first_eligible_after1467B0_flat_mill',rule=rule,candidate_index=rec['index'] if rec else None,candidate_trace=trace,
        no_candidate=rec is None,
        adaptation=None,feature_segment_diameter=diameter,diameter_ceiling=diameter*.8,
        original_hole_segment=segment,runtime_hole_segment=runtime_segment,
        segment_assignment_reached=assignment,segment_zero_to_one=segment==0 and runtime_segment==1,
        source_sites=['143187','143200','14324D','143278','1432A3','1432C0','1432C7','1432F9','143304','143310','143325','143365'],
        auto_create_preferences_consumed=False,implicit_flute_depth_filter=False,full_automatic_tool_semantics=False)


def bore_candidate(records,target,*,tool_use=101,length_min=-1.,length_max=-1.):
    """1430A2..14314F: forward diameter order, family0/2/5, inclusive D/H."""
    target=number(target);lo=number(length_min);hi=number(length_max)
    need(target>0,'NONPOSITIVE_TARGET')
    need(type(tool_use) is int and -(1<<31)<=tool_use<(1<<31),'INVALID_TOOL_USE')
    trace=[]
    for r in library_order(records):
        fields=r['fields_by_memory_offset'];family=[v['value'] for v in r['integers_a']]
        diameter=number(fields['1B0']['value']);length=number(fields['268']['value']);reasons=[]
        if family!=[0,2,5]:reasons.append('family_28_2C_30')
        if tool_use>101 and r['integers_b'][0]['value']!=tool_use:reasons.append('use_A0')
        if hi>0 and not lo<=length<=hi:reasons.append('length_268')
        if diameter>target:reasons.append('diameter_above_target')
        trace.append(dict(index=r['index'],diameter=diameter,rejected_by=reasons))
        if not reasons:return r,trace
    return None,trace


def select_bore(row,hole,records):
    f=row['fields'];need(int(f['process_type'])==19 and f['tool_name']=='{自动}','BORE_PROCESS_UNQUALIFIED')
    segments=hole['segments'];need(len(segments)==1,'BORE_MULTI_SEGMENT_UNQUALIFIED')
    segment=int(f['hole_segment']);need(segment in (0,1),'BORE_SEGMENT_UNQUALIFIED')
    diameter=number(segments[0]['diameter']);need(diameter>0,'NONPOSITIVE_TARGET')
    rule=rule_bounds(f['auto_tool_rule']);lo,hi=rule['bounds']['D']
    target=lo if segment==0 and hi>0 and hi>=lo else diameter
    need(target>0 and abs(target*1000-round(target*1000))<=1e-10,'DIAMETER_FORMATTING_UNQUALIFIED')
    target=float(format(target,'.3f'))
    rec,trace=bore_candidate(records,target,tool_use=int(f['tool_use']),
        length_min=rule['bounds']['H'][0],length_max=rule['bounds']['H'][1])
    return rec,dict(mode='1430A2_first_eligible_after1467B0_bore',rule=rule,candidate_index=rec['index'] if rec else None,
        no_candidate=rec is None,candidate_trace=trace,adaptation=None,
        feature_diameter=diameter,hole_segment=segment,target_diameter=target,
        source_sites=['1430A2','1430F0','143108','14311E','14313B','14297D'],
        auto_create_preferences_consumed=False,implicit_flute_depth_filter=False,full_automatic_tool_semantics=False)


def ream_candidate(records,target,*,tool_use=101,length_min=-1.,length_max=-1.):
    """1428AA..14297D: exact0/2/6 family, inclusive diameter and length."""
    target=number(target);lo=number(length_min);hi=number(length_max)
    need(target>0,'NONPOSITIVE_TARGET')
    need(type(tool_use) is int and -(1<<31)<=tool_use<(1<<31),'INVALID_TOOL_USE')
    trace=[]
    for r in library_order(records):
        fields=r['fields_by_memory_offset'];family=[v['value'] for v in r['integers_a']]
        diameter=number(fields['1B0']['value']);length=number(fields['268']['value']);reasons=[]
        if family!=[0,2,6]:reasons.append('family_28_2C_30')
        if tool_use>101 and r['integers_b'][0]['value']!=tool_use:reasons.append('use_A0')
        if hi>0 and not lo<=length<=hi:reasons.append('length_268')
        if diameter>target:reasons.append('diameter_above_target')
        trace.append(dict(index=r['index'],diameter=diameter,rejected_by=reasons))
        if not reasons:return r,trace
    return None,trace


def select_ream(row,hole,records):
    f=row['fields'];need(int(f['process_type'])==14 and f['tool_name']=='{自动}','REAM_PROCESS_UNQUALIFIED')
    segments=hole['segments'];need(len(segments)==1,'REAM_MULTI_SEGMENT_UNQUALIFIED')
    segment=int(f['hole_segment']);need(segment in (0,1),'REAM_SEGMENT_UNQUALIFIED')
    diameter=number(segments[0]['diameter']);need(diameter>0,'NONPOSITIVE_TARGET')
    rule=rule_bounds(f['auto_tool_rule']);lo,hi=rule['bounds']['D']
    target=lo if segment==0 and hi>0 and hi>=lo else diameter
    need(target>0 and abs(target*1000-round(target*1000))<=1e-10,'DIAMETER_FORMATTING_UNQUALIFIED')
    target=float(format(target,'.3f'))
    rec,trace=ream_candidate(records,target,tool_use=int(f['tool_use']),
        length_min=rule['bounds']['H'][0],length_max=rule['bounds']['H'][1])
    # Source205 retains an untooled operation; native compilation bounds geometry.
    return rec,dict(mode='1428AA_first_eligible_after1467B0_ream',rule=rule,candidate_index=rec['index'] if rec else None,
        no_candidate=rec is None,
        candidate_trace=trace,adaptation=None,feature_diameter=diameter,hole_segment=segment,target_diameter=target,
        source_sites=['1428AA','1428F3','14290B','142921','14293E','14297D'],
        auto_create_preferences_consumed=False,implicit_flute_depth_filter=False,full_automatic_tool_semantics=False)



def thread_mill_candidate(records,target,*,tool_use=101,length_min=-1.,length_max=-1.):
    """142A66..142B39: exact0/2/10 family, inclusive diameter and length."""
    target=number(target);lo=number(length_min);hi=number(length_max)
    need(target>0,'NONPOSITIVE_TARGET')
    need(type(tool_use) is int and -(1<<31)<=tool_use<(1<<31),'INVALID_TOOL_USE')
    trace=[]
    for r in library_order(records):
        fields=r['fields_by_memory_offset'];family=[v['value'] for v in r['integers_a']]
        diameter=number(fields['1B0']['value']);length=number(fields['268']['value']);reasons=[]
        if family!=[0,2,10]:reasons.append('family_28_2C_30')
        if tool_use>101 and r['integers_b'][0]['value']!=tool_use:reasons.append('use_A0')
        if hi>0 and not lo<=length<=hi:reasons.append('length_268')
        if diameter>target:reasons.append('diameter_above_target')
        trace.append(dict(index=r['index'],diameter=diameter,rejected_by=reasons))
        if not reasons:return r,trace
    return None,trace


def select_thread_mill(row,hole,records):
    f=row['fields'];need(int(f['process_type'])==16 and f['tool_name']=='{自动}','THREAD_MILL_PROCESS_UNQUALIFIED')
    segments=hole['segments'];need(len(segments)==1,'THREAD_MILL_MULTI_SEGMENT_UNQUALIFIED')
    segment=int(f['hole_segment']);need(segment in (0,1),'THREAD_MILL_SEGMENT_UNQUALIFIED')
    diameter=number(segments[0]['diameter']);need(diameter>0,'NONPOSITIVE_TARGET')
    rule=rule_bounds(f['auto_tool_rule']);lo,hi=rule['bounds']['D']
    target=lo if segment==0 and hi>0 and hi>=lo else diameter
    need(target>0 and abs(target*1000-round(target*1000))<=1e-10,'DIAMETER_FORMATTING_UNQUALIFIED')
    target=float(format(target,'.3f'))
    rec,trace=thread_mill_candidate(records,target,tool_use=int(f['tool_use']),
        length_min=rule['bounds']['H'][0],length_max=rule['bounds']['H'][1])
    # Source214 retains NONE; native compilation qualifies its residual geometry.
    return rec,dict(mode='142A66_first_eligible_after1467B0_thread_mill',rule=rule,candidate_index=rec['index'] if rec else None,
        no_candidate=rec is None,
        candidate_trace=trace,adaptation=None,feature_diameter=diameter,hole_segment=segment,target_diameter=target,
        source_sites=['142A66','142AB0','142AC6','142ADD','142AFB','14297D'],
        auto_create_preferences_consumed=False,implicit_flute_depth_filter=False,full_automatic_tool_semantics=False)


def tap_candidate(records,target,*,tool_use=101,length_min=-1.,length_max=-1.):
    """142989..142A61: first qualifying tap in1467B0 descending order."""
    target=number(target);lo=number(length_min);hi=number(length_max)
    need(target>0,'NONPOSITIVE_TARGET')
    need(type(tool_use) is int and -(1<<31)<=tool_use<(1<<31),'INVALID_TOOL_USE')
    trace=[]
    for r in library_order(records):
        fields=r['fields_by_memory_offset'];family=[v['value'] for v in r['integers_a']]
        diameter=number(fields['1B0']['value']);length=number(fields['268']['value']);reasons=[]
        if family[0]!=108 and family!=[0,2,8]:reasons.append('family_28_2C_30')
        if tool_use>101 and r['integers_b'][0]['value']!=tool_use:reasons.append('use_A0')
        if hi>0 and not lo<=length<=hi:reasons.append('length_268')
        if diameter>target:reasons.append('diameter_above_target')
        trace.append(dict(index=r['index'],diameter=diameter,rejected_by=reasons))
        if not reasons:return r,trace
    return None,trace


def select_tap(row,hole,records):
    f=row['fields'];need(int(f['process_type'])==15 and f['tool_name']=='{自动}','TAP_PROCESS_UNQUALIFIED')
    segments=hole['segments'];need(len(segments)==1,'TAP_MULTI_SEGMENT_UNQUALIFIED')
    segment=int(f['hole_segment']);need(segment in (0,1),'TAP_SEGMENT_UNQUALIFIED')
    diameter=number(segments[0]['diameter']);need(diameter>0,'NONPOSITIVE_TARGET')
    rule=rule_bounds(f['auto_tool_rule']);lo,hi=rule['bounds']['D']
    target=lo if segment==0 and hi>0 and hi>=lo else diameter
    need(target>0 and abs(target*1000-round(target*1000))<=1e-10,'DIAMETER_FORMATTING_UNQUALIFIED')
    target=float(format(target,'.3f'))
    rec,trace=tap_candidate(records,target,tool_use=int(f['tool_use']),
        length_min=rule['bounds']['H'][0],length_max=rule['bounds']['H'][1])
    # Source196 retains a NONE operation; the native compiler qualifies geometry.
    return rec,dict(mode='142989_first_eligible_after1467B0_tap',rule=rule,candidate_index=rec['index'] if rec else None,
        no_candidate=rec is None,
        candidate_trace=trace,adaptation=None,feature_diameter=diameter,hole_segment=segment,target_diameter=target,
        source_sites=['142989','1429D2','1429F0','142A06','142A23','142A61'],
        auto_create_preferences_consumed=False,implicit_flute_depth_filter=False,full_automatic_tool_semantics=False)


def parse_diameter_map(raw):
    """Bounded59CD0 ->5AC40 string/double map, in byte-key order.

    Admit unique plain GB18030 keys and complete finite decimal values only.
    Long/chunked lines, whitespace transformations, comments, repeated keys,
    embedded NUL, numeric suffixes and exceptional reads stay unqualified.
    """
    need(type(raw) is bytes and len(raw)<=65536,'DIAMETER_ZOOM_BYTES_UNQUALIFIED')
    entries=[];seen=set()
    for line,chunk in enumerate(raw.split(b'\n'),1):
        if chunk.endswith(b'\r'):chunk=chunk[:-1]
        if not chunk:continue
        need(len(chunk)<=4096 and chunk.count(b'=')==1 and b'\x00' not in chunk,
             'DIAMETER_ZOOM_LINE_UNQUALIFIED')
        key,value=chunk.split(b'=')
        try:text=key.decode('gb18030');numeric=value.decode('ascii')
        except UnicodeError:raise ValueError('SOURCE_AUTO_DRILL_DIAMETER_ZOOM_ENCODING_UNQUALIFIED')
        need(0<len(key)<=256 and key==key.strip() and text.isprintable() and
             not any(c.isspace() for c in text) and not text.startswith(('#','!','/','*',';')),
             'DIAMETER_ZOOM_KEY_UNQUALIFIED')
        need(key not in seen,'DIAMETER_ZOOM_DUPLICATE_UNQUALIFIED');seen.add(key)
        need(re.fullmatch(r'[+-]?(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,3})?',numeric) is not None,
             'DIAMETER_ZOOM_VALUE_UNQUALIFIED')
        entries.append(dict(key=text,key_hex=key.hex(),value=number(float(numeric)),raw_value=numeric,line=line))
    need(len(entries)<=256,'DIAMETER_ZOOM_COUNT_UNQUALIFIED')
    return sorted(entries,key=lambda r:bytes.fromhex(r['key_hex']))


def diameter_offset(name,policy):
    zoom=policy['diameter_zoom']
    if not zoom['exists']:return 0.,None
    need('entries' in zoom,'DIAMETER_ZOOM_PARSER_UNQUALIFIED')
    #1435E3 takes row+10 (process name), not the selected tool name.
    raw=name.encode('gb18030');need(len(raw)<(1<<31),'DIAMETER_ZOOM_NAME_UNQUALIFIED')
    for entry in zoom['entries']:
        if bytes.fromhex(entry['key_hex']) in raw:return number(entry['value']),entry
    return 0.,None


def preferences(selection_contract):
    root=config._root(selection_contract['request']['reference_root'])
    ref,raw=config._read(root,'Config/ms_hole_auto_cam.txt')
    entries=config._entries(raw)
    flag=config._field(entries,'MS_HOLE_IS_AUTO_DRILL_TOOL',1,boolean=True)
    resize={key:config._field(entries,field,default) for key,field,default in [
        ('angle','MS_HOLE_AUTO_DRILL_ANGLE','120'),
        ('prefix','MS_HOLE_DRILL_TOOL_PREFIX','Z'),('suffix','MS_HOLE_DRILL_TOOL_SUFFIX',''),
        ('flat_prefix','MS_HOLE_FLAT_DRILL_TOOL_PREFIX','PZ'),('flat_suffix','MS_HOLE_FLAT_DRILL_TOOL_SUFFIX','')]}
    zoom=root/'Config/ms_cam_hole_auto_drill_diam_zoom.txt'
    # Absence is also sealed by the caller's fresh plan comparison.
    if zoom.exists():
        zref,zraw=config._read(root,'Config/ms_cam_hole_auto_drill_diam_zoom.txt')
        zoom_ref=dict(exists=True,**zref)
        if flag['effective']:zoom_ref['entries']=parse_diameter_map(zraw)
    else:zoom_ref=dict(path=zoom.as_posix(),exists=False)
    chamfer={key:config._field(entries,name,1,boolean=True) for key,name in [
        ('find_drill','MS_HOLE_CHAMFER_IS_FIND_DRILL'),('find_mill','MS_HOLE_CHAMFER_IS_FIND_MILL')]}
    return dict(source=ref,auto_create=flag,diameter_zoom=zoom_ref,resize=resize,chamfer=chamfer,
                disk_selection_bound=True,live_owner_observed=False)


def resize_candidate(record,target,policy,flat):
    """14378C..143AF5 after adding the selected diameter offset.

    Source mutates its library candidate before copying. The12B826 row loop
    reloads the library before the next selection, so this planner emits an
    independent derived record for each row. Native execution must prove
    the new name absent before any creation. With no candidate,143A30 fills
    the local1BCF0/6CDE0 default record; it does not mutate the library.
    """
    need('resize' in policy,'RESIZE_PREFERENCES_UNQUALIFIED')
    # Bounded627D0 decimal-count branch and actual62780 SSE arithmetic.
    # Three-decimal inputs with a nonzero third digit take integer truncation
    # at x100, then binary32 division. Keep its binary32 result in tool geometry.
    need(0<target<=999.99 and abs(target*1000-round(target*1000))<=1e-10,
         'RESIZE_NUMERIC_FORMAT_UNQUALIFIED')
    requested_target=target
    truncated=round(target*1000)%10!=0
    if truncated:
        f32=lambda value:struct.unpack('<f',struct.pack('<f',value))[0]
        target=f32(f32(float(math.trunc(target*100)))/f32(100.))
        need(target>0,'RESIZE_TRUNCATED_NONPOSITIVE')
    prefs=policy['resize'];key='flat_' if flat else ''
    prefix=prefs[key+'prefix']['effective'];suffix=prefs[key+'suffix']['effective']
    need(isinstance(prefix,str) and isinstance(suffix,str) and
         re.fullmatch(r'[A-Za-z0-9_]{0,24}',prefix) is not None and
         re.fullmatch(r'[A-Za-z0-9_]{0,24}',suffix) is not None,'RESIZE_NAME_FORMAT_UNQUALIFIED')
    raw=prefs['angle']['effective']
    need(isinstance(raw,str) and re.fullmatch(r'(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,3})?',raw) is not None,
         'RESIZE_ANGLE_UNQUALIFIED')
    angle=180. if flat else float(raw);need(0<angle<=180,'RESIZE_ANGLE_UNQUALIFIED')
    name=prefix+format(target,'.3f').rstrip('0').rstrip('.')+suffix
    return dict(kind='143A30_no_library_candidate' if record is None else '1439AD_existing_library_resize',
        source_index=None if record is None else record['index'],
        source_name=None if record is None else record['name']['value'],name=name,diameter=target,angle_degrees=angle,
        requested_diameter=requested_target,binary32_truncation_62780=truncated,
        zero_integer_offsets=['0A4','0A8','0AC'],requires_native_name_absent=True,
        original_mutates_library_record=record is not None,source_sites=['143768','14378C','1437C7','143995']+
            (['1BCF0','6CDE0','143A30','143A4E','143A66','143AA0','143AB9','143AC1','143AD5','143BB1']
             if record is None else ['1439AD','1439CC','143A0C','143A15','143A20','143BB1']))


def select(row,hole,records,policy):
    """Bound the source branch to one analytic cylinder and finite D/H rules.

    With auto-create enabled, existing-candidate early return or a bounded
    resize or no-candidate default request is admitted. Current-NX reuse
    is authenticated separately by callers before native generation.
    """
    f=row['fields'];need(int(f['process_type'])==12,'PROCESS_UNQUALIFIED')
    marker=f['tool_name'];need(marker in ('{自动}','{自动平钻}'),'MARKER_UNQUALIFIED')
    rule=rule_bounds(f['auto_tool_rule'])
    segments=hole['segments'];multi=len(segments)==2 and hole.get('kind')=='stepped_through'
    need(len(segments)==1 or multi,'MULTI_SEGMENT_UNQUALIFIED')
    segment=int(f['hole_segment']);need(segment in ((0,1,2) if multi else (0,1)),'SEGMENT_UNQUALIFIED')
    ds=[number(s['diameter']) for s in segments]
    need(all(d>0 for d in ds) and (not multi or ds[0]>ds[1]),'NONPOSITIVE_TARGET')
    feature_diameter=ds[segment-1] if segment>0 else min(ds)
    lo,hi=rule['bounds']['D'];target=lo if hi>0 and hi>=lo else feature_diameter
    if int(f['hole_segment'])>0:target=feature_diameter
    need(target>0,'NONPOSITIVE_TARGET')
    #52200 formats three decimals before parsing. Already-three-decimal values
    # round-trip identically; other formatting/tie cases await a source proof.
    need(abs(target*1000-round(target*1000))<=1e-10,'DIAMETER_FORMATTING_UNQUALIFIED')
    target=float(format(target,'.3f'))
    rec,trace=candidate(records,target,tool_use=int(f['tool_use']),flat=marker=='{自动平钻}',
        length_min=rule['bounds']['H'][0],length_max=rule['bounds']['H'][1])
    need(rec is not None or policy['auto_create']['effective'],
         'NO_LIBRARY_CANDIDATE_WITH_AUTO_CREATE_DISABLED')
    if rec is not None and marker=='{自动}':
        # Do not silently substitute another record after original-priority selection.
        from xc_hole_tools import check_drill_label,spot_designation
        if spot_designation(rec.get('name',{}).get('value','')):
            raise ValueError('原模板优先命中了点孔刀 ZXZ，不能作为普通深钻刀具')
        check_drill_label(rec.get('name',{}).get('value',''),rec['fields_by_memory_offset']['1B0']['value'])
    adaptation=None;offset=0.;map_entry=None
    if policy['auto_create']['effective']:
        offset,map_entry=diameter_offset(f.get('name',''),policy)
        #14376D adds offset to the CANDIDATE diameter for the early return.
        #Only14378C adds offset to the target for the subsequent resize.
        if rec is None or abs(offset+rec['fields_by_memory_offset']['1B0']['value']-target)>=.01:
            adaptation=resize_candidate(rec,target+offset,policy,marker=='{自动平钻}')
    return rec,dict(mode='143374_first_eligible_after1467B0_diameter_desc',
        original_automatic_priority_verified=True,scope='finite single-cylinder or descending two-stage through D/H drill candidate',
        rule=rule,feature_diameter=feature_diameter,hole_segment=int(f['hole_segment']),
        target_diameter=target,candidate_index=None if rec is None else rec['index'],candidate_trace=trace,
        preferences=policy,auto_create_early_return=policy['auto_create']['effective'] and adaptation is None,
        adaptation=adaptation,diameter_offset=offset,diameter_map_entry=map_entry,
        source_sites=['221EB6','146790','16DF60','171CA0','174C20','174AA0','174B70',
            '143374','1433D0','143430','143477','1434CD','1434DE','143768'],
        implicit_flute_depth_filter=False,full_automatic_tool_semantics=False)
