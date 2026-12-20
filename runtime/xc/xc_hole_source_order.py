"""Captured hole scheduling predicates and frontier order, without native calls.

Explicit source_hole_order remains available. Without it, the qualified single
body axial-cylinder subset uses the original BC6150/AA8760 tree ordering.
"""
import copy
import math
import hashlib
from pathlib import Path
import xc_hole_source_program as source
import xc_auto_strategy as strategies

ROOT=Path(__file__).parent
SUPPORTED=(11,12,13,14,15,16,17,18,19,20,21,22,23,27)
NUMBERS=('top_offset','specified_depth','bottom_offset','spindle_rpm','cut_feed','depth_per_cut','side_stock','floor_stock')
STRINGS=('tool_name','tool_parameters','template','subtype')
_LOADED={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in ('xc_hole_source_order.py','xc_hole_source_program.py','xc_auto_strategy.py')}

def need(ok,message):
    if not ok:raise ValueError('SOURCE_HOLE_ORDER_'+message)

def values(fields):
    f=copy.deepcopy(fields)
    for k in NUMBERS:
        need(not isinstance(f[k],bool),'INVALID_NUMBER:'+k)
        f[k]=float(f[k]);need(math.isfinite(f[k]),'NONFINITE:'+k)
    for k in ('process_type','hole_segment','start_type','depth_type'):
        v=float(f[k]);need(math.isfinite(v) and v==int(v),'INVALID_INTEGER:'+k);f[k]=int(v)
    for k in STRINGS:need(isinstance(f[k],str),'INVALID_STRING:'+k)
    need(f['process_type'] in SUPPORTED,'PROCESS_UNQUALIFIED')
    return f

def equivalent(left,right):
    """146420 finite subset, before143D00 child/feed setup; <=.01 boundary."""
    a,b=values(left),values(right)
    if a['process_type']!=b['process_type'] or a['hole_segment']!=b['hole_segment']:return False
    if any(a[k]!=b[k] for k in STRINGS+('spindle_rpm','cut_feed')):return False
    p=a['process_type'];keys={11:('specified_depth',),12:('top_offset','depth_per_cut','floor_stock'),
      13:('top_offset','bottom_offset','depth_per_cut','side_stock','floor_stock'),
      14:('floor_stock',),15:('floor_stock',),16:('top_offset','bottom_offset','depth_per_cut','side_stock'),17:('side_stock',),18:('bottom_offset','side_stock'),19:('floor_stock',),20:('side_stock','floor_stock'),21:('side_stock','floor_stock'),
      22:('top_offset','depth_per_cut','side_stock','floor_stock'),23:('depth_per_cut','side_stock','floor_stock'),27:()}[p]
    #1465F0 mask selects14/15/18/19, then1465FA excludes18. Bore19 shares
    #the depth-type and floor-stock branch; its depth-per-cut is not compared.
    if p in (12,14,15,19) and a['depth_type']!=b['depth_type']:return False
    if any(abs(a[k]-b[k])>.01 for k in keys):return False
    if a['depth_type'] in (12,13) and abs(a['specified_depth']-b['specified_depth'])>.01:return False
    return True

def point_compatible(left,right,*,left_628,right_628):
    """12AF00 point prepass differs from146420: strict<.01, no child label."""
    a,b=values(left),values(right)
    need(a['process_type']==b['process_type']==11,'POINT_REQUIRED')
    need(type(left_628) is int and type(right_628) is int,'POINT_STATE_REQUIRED')
    return (all(a[k]==b[k] for k in ('template','subtype','tool_name','start_type')) and
      all(abs(a[k]-b[k])<.01 for k in ('specified_depth','spindle_rpm','cut_feed')) and left_628==right_628)

def automatic_tree_order(analysis):
    """BC6150/AA8760 ascending feature+70 after11A560 source grouping."""
    need(0<len(analysis['holes'])<=32,'AUTOMATIC_TREE_COUNT_UNQUALIFIED')
    clusters=source.feature_clusters(analysis)
    records=[dict(hole_index=g['representative_hole_index'],maximum_segment_diameter=g['diameter'],
        family=g['family'],face_tag=g['face_tags'][0],geometry_hole_indices=copy.deepcopy(g['members'])) for g in clusters['groups']]
    return dict(order=[r['hole_index'] for r in records],records=records,
        source='183310 UF face order;1173B0 ascending;11A560 grouping;BC6150/16DDC0/AA8760 max ascending',
        equal_diameter_input_origin=clusters['equal_diameter_input_origin'],feature_clusters=clusters,
        qualified_scope=clusters['scope'],
        fresh_NX_geometry_attested=False)


def plan(prepared,analysis,*,source_hole_order=None,merge_enabled):
    for n,h in _LOADED.items():need(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h,'MODULE_CHANGED_RELOAD:'+n)
    source.assert_current(prepared,analysis)
    need(prepared.get('execution_ready',prepared['matching_ready']),'MATCHING_NOT_READY')
    need(type(merge_enabled) is bool,'EXPLICIT_MERGE_REQUIRED')
    tree=automatic_tree_order(analysis) if source_hole_order is None else None
    if tree is not None:source_hole_order=tree['order']
    holes=prepared['holes'];need(type(source_hole_order) is list and all(type(i) is int for i in source_hole_order),'EXPLICIT_SOURCE_ORDER_REQUIRED')
    need(len(source_hole_order)==len(holes) and sorted(source_hole_order)==sorted(h['hole_index'] for h in holes),'SOURCE_ORDER_NOT_COMPLETE')
    lookup={h['hole_index']:h for h in holes};queues=[];points=[];byid={}
    for index in source_hole_order:
        h=lookup[index];queue=[];found=False
        for step in h['steps']:
            raw=values(step['source_row']['fields']);fields=values(source.effective_row_fields(step))
            fields['tool_name']=step['selected_tool']['name'] if step['selected_tool'] else raw['tool_name']
            item=dict(id=str(index)+':'+step['id'],hole_index=index,row_id=step['id'],fields=fields,raw_fields=raw,
              group_key=fields['tool_name'],process_type=fields['process_type'])
            need(item['id'] not in byid,'DUPLICATE_ROW');byid[item['id']]=item;queue.append(item)
            if item['process_type']==11:
                need(not found,'MULTIPLE_POINT_ROWS_UNQUALIFIED');found=True;points.append(item)
        queues.append(queue)
    # The original point map is ordered by representative row address. A single
    # compatible cluster avoids inventing allocation-address order between clusters.
    if points:
        for point in points[1:]:
            need(point_compatible(points[0]['raw_fields'],point['raw_fields'],left_628=0,right_628=0),'MULTIPLE_POINT_CLUSTERS_ADDRESS_ORDER_UNQUALIFIED')
    point_groups=[] if not points else [dict(representative=points[0]['id'],members=[x['id'] for x in points],process_type=11,
      raw_628=dict(value=0,origin='73BD0 zero default;1228C0 source CSV rows unedited'),stage='12AF00 independent of merge flag')]
    frontiers=strategies.group_frontiers(queues);ordinary=[]
    for frontier in frontiers:
        batch=[]
        for wrapped in frontier:
            item=wrapped['item']
            if item['process_type']==11:continue # dispatched only in the prior point pass
            group=next((g for g in batch if merge_enabled and equivalent(item['fields'],byid[g['representative']]['fields'])),None)
            if group is None:
                group=dict(representative=item['id'],members=[],process_type=item['process_type'],stage='12B660 after144FE0');batch.append(group)
            group['members'].append(item['id'])
        ordinary.extend(batch)
    groups=point_groups+ordinary
    need(sorted(x for g in groups for x in g['members'])==sorted(byid),'LOST_OR_DUPLICATE_ROW')
    result=dict(schema='xc.hole_source_order.v2',matching_sha256=prepared['sha256'],source_modules=copy.deepcopy(_LOADED),
      source_hole_order=copy.deepcopy(source_hole_order),source_hole_order_inferred=tree is not None,tree_order=tree,merge_enabled=merge_enabled,
      rows=list(byid.values()),frontiers=frontiers,groups=groups,group_count=len(groups),
      matching_rows=len(byid),native_ready=False,whole_part_complete=False,
      unresolved=['same-family near/equal-D grouping; automatic order outside bounded axial single-cylinder subset','multiple point clusters and original pointer ordering',
                  'native hole group geometry and complete generators','other direction groups and unsupported processes'])
    result['sha256']=source._digest(result);return result

def assert_current(result,prepared,analysis):
    saved=copy.deepcopy(result);seal=saved.pop('sha256',None);need(seal==source._digest(saved),'PLAN_MODIFIED')
    fresh=plan(prepared,analysis,source_hole_order=None if result['tree_order'] is not None else result['source_hole_order'],merge_enabled=result['merge_enabled'])
    need(fresh==result,'PLAN_STALE');return fresh
