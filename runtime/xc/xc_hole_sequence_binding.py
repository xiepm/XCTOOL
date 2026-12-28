"""Pure full-row binding for the qualified D6/858 source entry sequence.

No NX import or file I/O. No core/auto-plan/cycle mutation. The frozen general
sequence coordinator supplies matching, material and source-field predicates;
the frozen entry adapter supplies the narrow executable planning contract.

plan(matched, *, analysis, graph, feature_id, scope, geometry_capture,
     source_bytes, source_path, library_bytes, library_path, bindings, templates,
     library_binding, material_context, reference_policy)
  bindings: exactly one {row_id, tool_id, reference} per original source row.
  templates: entry source_hole/source_tool/modern {path,sha256} manifest.
  scope: make_scope(analysis,graph,scope_id=...,part_path=...).

Plan success means a complete independent proposal, not native qualification.
Parent supplies fresh bytes/analysis/capture every replay, owns NX and the lease.
execute_atomic delegates ONLY to explicitly supplied parent hooks; offline tests
use doubles. Required hooks are specified in adapter_protocol().

Minimal parent wiring (all live handles remain in parent's transaction):
  create_tool: CreateTool(..., spec['auto_tool']['template/subtype'], ...), then
    entry.configure_tool(tx.entry_plan, spec['entry_index'], part=part, tool=tool).
  create_operation: Create(..., spec['template']['type/subtype'], ...); attach to
    one dedicated chain program group, actual method/workpiece and that tool.
  configure: entry.configure(tx.entry_plan, index, part=part, operation=op,
    tool=tool, face=current_face, clearance_plane=plane,
    fresh_operation_tags=tx.created_operation_tags).
  collect: entry.readback(...) after generation for each op, actual parent/tool
    tag receipts, actual chain-group member order, one fresh CLSF per op, and
    one native verification result for exactly the ordered three operations.
  finalize is called here; commit may release the Undo mark only afterward.
Register verified source/target template files BEFORE the Undo mark (old probes
showed registration inside Undo can leave invalid cached template handles).
Fresh request callback must read bytes/templates and recapture native geometry;
no callback or helper here establishes live freshness by itself.
"""
import copy
import hashlib
import json
import math
import re

import xc_feature_recognition as recognition
import xc_hole_entry_native as entry
import xc_hole_matching as matching
import xc_hole_sequence as sequence
from xc_hole_strategy import parse_hole_table, SOURCE_SHA256
from ms_tool_library_reader import parse_bytes

SCHEMA='xc.hole_sequence_binding.phase23.v1'
ROW_LINES=(866,867,868)
PROCESSES=(11,12,17)
STATE_CATEGORIES=('operations','tools','groups','features','planes')
TEMPLATE_SHA={
    'source_hole':'9778a7d6cf016e32447a08af707443636c9da5444286225bcb52ff54bed6bb00',
    'source_tool':'51031fd615542857f799d41f1dbc4be284083376a278538404b9a3784e63ffb7',
    'modern':'79c86085b3d20fdbb0949cfc672bbb832978602fa4c7b40ab04affd46c8d29e6'}


class BindingError(ValueError):
    def __init__(self,code,detail):
        self.code=code
        super().__init__(code+': '+detail)


class AtomicBindingError(BindingError):
    def __init__(self,report):
        self.report=report
        super().__init__('ATOMIC_SEQUENCE_FAILED',report['cause'])


def _require(condition,code,detail):
    if not condition:raise BindingError(code,detail)


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,
        allow_nan=False,separators=(',',':')).encode('ascii')).hexdigest()


def _text(value,label):
    _require(isinstance(value,str) and bool(value.strip()) and '\0' not in value,'INVALID_TEXT',label)
    return value


def _tag(value,label):
    _require(type(value) is int and value>0,'INVALID_IDENTITY',label)
    return value


def _same(actual,expected,label):
    _require(_digest(actual)==_digest(expected),'SCOPE_OR_INPUT_CHANGED',label)


def _close(actual,expected,label):
    a=entry.number(actual,label);b=entry.number(expected,label)
    _require(math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-8),'READBACK_CONFLICT',label)


def _sealed(value):
    value['binding_sha256']=_digest(value)
    return value


def _entry_rows(native,rows):
    """The independent adapter must account for every physical source row."""
    steps=native.get('steps') if isinstance(native,dict) else None
    _require(isinstance(steps,list) and len(steps)==len(rows)==len(ROW_LINES),
             'INCOMPLETE_NATIVE_CHAIN','one entry step per original source row')
    for i,(step,row) in enumerate(zip(steps,rows)):
        _require(isinstance(step,dict) and 'derived_from' not in step,
                 'INVALID_ENTRY_STEP','original entry step required')
        _same(step.get('index'),i,'native entry order')
        _same(step.get('source_row'),row,'native entry source row')


def _check(prepared):
    _require(isinstance(prepared,dict) and prepared.get('schema')==SCHEMA,'INVALID_BINDING','schema')
    _same(prepared.get('binding_sha256'),_digest({k:v for k,v in prepared.items() if k!='binding_sha256'}),'binding digest')
    _require(prepared.get('ready') is True and len(prepared.get('specs',[]))==3,'BINDING_BLOCKED','no partial prefix execution')
    entry.assert_plan(prepared['entry_plan'])
    rows=[s['source_row'] for s in prepared['steps']]
    _entry_rows(prepared['entry_plan'],rows)
    ids=[row['id'] for row in rows]
    _same(prepared['source_row_ids'],ids,'prepared row identities')
    _same([s['source_row_id'] for s in prepared['specs']],ids,'spec source order')
    for i,(step,spec) in enumerate(zip(prepared['steps'],prepared['specs'])):
        _same([step['index'],step['row_id'],step['spec_id'],step['ready']],
              [i,ids[i],spec['id'],True],'source step binding')
        _same(spec['entry_index'],i,'adapter step index')
        _same(spec['depends_on'],[prepared['specs'][i-1]['id']] if i else [],'source row dependencies')


def make_scope(analysis,graph,*,scope_id,part_path):
    """Offline identity envelope, NOT an attestation of live NX freshness."""
    _text(scope_id,'scope_id');_text(part_path,'part_path')
    _require(analysis.get('units')=='mm','UNSUPPORTED_UNITS','millimetres required')
    for key in ('part_tag','body_tag'):_tag(analysis.get(key),key)
    # Compare the actual hole records to their current graph representation.
    # Full graph hash additionally binds unrelated features and graph metadata;
    # extended non-hole graph classifications remain owned by the parent.
    fresh=recognition.recognize(analysis)
    expected=[f for f in fresh['features'] if 'hole_index' in f]
    actual=[f for f in graph.get('features',[]) if 'hole_index' in f]
    _same(actual,expected,'fresh hole graph')
    for key in ('part_tag','body_tag','units'):_same(graph.get(key),analysis.get(key),'graph '+key)
    return dict(id=scope_id,part_path=part_path,part_tag=analysis['part_tag'],body_tag=analysis['body_tag'],
        analysis_sha256=_digest(analysis),graph_sha256=_digest(graph),freshness='caller must recapture from current NX')


def _geometry(analysis,feature,scope,capture,hole_index):
    _require(set(capture)=={'scope_id','capture_ref','part_path','part_tag','body_tag','face_tag','axis','form',
        'closed_circles','diameter_mm','depth_mm','center_mm','circles'},'CAPTURE_SCHEMA','raw frozen entry capture required; no preapproved proof')
    for key,value in (('scope_id',scope['id']),('part_path',scope['part_path']),('part_tag',scope['part_tag']),
        ('body_tag',scope['body_tag']),('face_tag',feature['segments'][0]['face_tag'])):
        _same(capture.get(key),value,'capture '+key)
    _text(capture.get('capture_ref'),'capture_ref')
    _same(capture.get('axis'),[0,0,1],'capture axis')
    _require(capture.get('form')=='cylinder_rims_unclassified' and capture.get('closed_circles') is True,'CAPTURE_SCHEMA','unclassified complete cylinder capture')
    hole=analysis['holes'][hole_index-1]
    _same(capture['center_mm'],hole['center'],'capture center')
    faces={f['tag']:f for f in analysis['faces']}
    cylinder=faces[capture['face_tag']]
    for circle in capture['circles']:
        plane=faces[circle['plane_tag']]
        _same(circle.get('plane_edge_tags'),sorted(plane['edge_tags']),'rim complete boundary inventory')
        _same(sorted(set(plane['edge_tags'])&set(cylinder['edge_tags'])),[circle['edge_tag']],'unique cylinder/rim edge')
        _same(circle.get('center_mm'),capture['center_mm'][:2]+[circle['z_mm']],'coaxial rim')
    return entry.qualify_geometry(capture,fresh_analysis=analysis,hole_index=hole_index)


def _field_contract(row,native_step,tool,selection):
    p=int(row['fields']['process_type'])
    child,audit=sequence._child(row,tool,selection)
    if p in (11,12):
        resolved=sequence.resolve_source_fields(row,child)
        for key,expected in (('spindle_rpm',native_step['spindle_rpm']),('cut_feed',native_step['feed_mm_min'])):
            field=resolved['fields'][key]
            _require(field['action']=='write' and field['value']==expected,'SOURCE_FIELD_CONFLICT',key)
        depth=resolved['fields']['depth_per_cut']
        _require(depth['action']=='preserve','UNQUALIFIED_DEPTH_WRITE','qualified source cutdepth0 must preserve')
    else:
        # General sequence intentionally has no process17 shared-stock resolver.
        # The frozen entry plan has already called legacy_target on the exact
        # row fields; side stock is a literal radial target, never inherited.
        resolved=dict(source_resolver='xc_hole_entry_contracts.legacy_target',
            target=copy.deepcopy(native_step['source_target']),
            fields={key:dict(raw=row['fields'][key],action='write',value=native_step[name],
                origin=dict(kind='strategy_literal',row_id=row['id']))
                for key,name in (('spindle_rpm','spindle_rpm'),('cut_feed','feed_mm_min'))},
            floor_stock=dict(raw=row['fields']['floor_stock'],action='not_generalized'),
            depth_per_cut=dict(raw=row['fields']['depth_per_cut'],action='preserve',value=None))
    return dict(resolved=resolved,child_selection=audit,
        raw_fields=copy.deepcopy(row['fields']),field_sources=copy.deepcopy(row['field_sources']),
        target=copy.deepcopy(native_step['source_target']),
        reference_policy=entry.POLICY,original_uf850=None,original_semantics_complete=False)


def plan(matched,*,analysis,graph,feature_id,scope,geometry_capture,source_bytes,source_path,
         library_bytes,library_path,bindings,templates,library_binding,material_context,reference_policy):
    """No I/O. Returns all source rows, but specs=[] on ANY unsupported/conflict."""
    out=dict(schema=SCHEMA,ready=False,status='blocked',steps=[],specs=[],errors=[],
        native_verified=False,original_semantics_complete=False,
        atomic_unit='all source rows for one explicitly selected graph hole; parent wraps whole-job transaction')
    try:
        # Parse before validating a supplied match so no source rows disappear
        # from diagnostics when its selected block is identifiable but stale.
        table=parse_hole_table(source_bytes,source_path=source_path,interpretation_units='mm')
        selected=(matched.get('selected_block') or {}).get('id') if isinstance(matched,dict) else None
        rows=[r for r in table['rows'] if r['block_id']==selected]
        out['steps']=[dict(index=i,row_id=r['id'],source_row=copy.deepcopy(r),ready=False,errors=[])
                      for i,r in enumerate(rows)]
        verified_table,rows,feature,d,depth=sequence._matched(matched,source_bytes,source_path)
        out['source_row_ids']=[r['id'] for r in rows]
        _same(scope,make_scope(analysis,graph,scope_id=scope['id'],part_path=scope['part_path']),'fresh scope')
        hits=[f for f in graph['features'] if f['id']==feature_id]
        _require(len(hits)==1 and 'hole_index' in hits[0],'GRAPH_FEATURE_CONFLICT','one explicit hole feature')
        hole_index=hits[0]['hole_index']
        fresh_feature=matching.feature_from_analysis(analysis,hole_index)
        _same(feature,fresh_feature,'matched feature must be fresh graph feature')
        _same(feature_id,feature['id'],'feature id')
        material=sequence._material(material_context,verified_table)
        out.update(scope=copy.deepcopy(scope),feature_id=feature_id,material=material,source=table['source'])
        known=(table['source']['sha256']==SOURCE_SHA256 and matched['selected_block']['source']['line']==858
               and tuple(r['source']['line'] for r in rows)==ROW_LINES
               and tuple(int(r['fields']['process_type']) for r in rows)==PROCESSES)
        if not known:
            for step in out['steps']:
                step['errors'].append(dict(code='UNSUPPORTED_FULL_SOURCE_CHAIN',process_type=step['source_row']['fields']['process_type'],
                    detail='This binding implements only pinned block858 rows866/867/868; no dropped rows or general-cycle fallback'))
            raise BindingError('UNSUPPORTED_FULL_SOURCE_CHAIN','no executable subset')
        _require(isinstance(bindings,list) and all(isinstance(b,dict) for b in bindings),'INVALID_BINDINGS','row bindings list')
        ids=[b.get('row_id') for b in bindings]
        _require(len(ids)==len(set(ids))==3 and set(ids)==set(out['source_row_ids']),'BINDING_COVERAGE_CONFLICT','exact full-row tool bindings')
        for b in bindings:
            _require(set(b)=={'row_id','tool_id','reference'},'UNKNOWN_BINDING_FIELDS','no ignored tool override/child/material fields')
            _text(b['reference'],'tool selection provenance')
        by_id={b['row_id']:b for b in bindings}
        _require(set(templates)==set(TEMPLATE_SHA),'TEMPLATE_MANIFEST_CONFLICT','three exact template roles')
        for role,sha in TEMPLATE_SHA.items():
            _require(set(templates[role])=={'path','sha256'} and templates[role]['sha256']==sha,
                'TEMPLATE_MANIFEST_CONFLICT','qualified original/XC copy or modern baseline changed: '+role)
            _text(templates[role]['path'],'template path')
        qualified=_geometry(analysis,feature,scope,geometry_capture,hole_index)
        lib=parse_bytes(library_bytes,library_path)
        # Keep the original coordinator's geometry/material/tool validation.
        h=analysis['holes'][hole_index-1]
        seq_geo=dict(feature_id=feature_id,**{k:feature['source'][k] for k in ('analysis_sha256','part_tag','body_tag')},
            face_tag=feature['segments'][0]['face_tag'],axis=[0.,0.,1.],center=h['center'],entry_z=h['entry_z'],bottom_z=h['bottom_z'],
            diameter_mm=d,depth_mm=depth,termination='through',required_flute_mm=depth)
        sequence._geometry(seq_geo,feature,d,depth)
        native=entry.plan(source_bytes=source_bytes,source_path=source_path,library_bytes=library_bytes,library_path=library_path,
            row_ids=out['source_row_ids'],tool_ids=[by_id[r['id']]['tool_id'] for r in rows],library_binding=library_binding,
            geometry=qualified,templates=templates,reference_policy=reference_policy)
        _entry_rows(native,rows)
        specs=[]
        for i,(row,ns) in enumerate(zip(rows,native['steps'])):
            selection=by_id[row['id']]
            tool=sequence._tool(selection,row,lib,library_bytes,library_path,seq_geo)
            _same(tool['source_id'],ns['source_tool']['id'],'source tool identity')
            _same(tool['record_sha256'],ns['source_tool']['record_sha256'],'tool raw record')
            fields=_field_contract(row,ns,tool,selection)
            record=tool['original_record'];mill=i==2
            name='XC_ENTRY_%s_%s_%d'%(_digest(scope)[:8],feature_id,row['source']['line'])
            _require(re.fullmatch('[A-Za-z0-9_]+',name) is not None,'INVALID_OPERATION_NAME','feature id')
            spec=dict(kind='hole_entry_sequence',adapter='xc_hole_entry_native',entry_index=i,
                id=_digest([scope,feature_id,row['id'],tool['source_id']]),name=name,source_row_id=row['id'],
                depends_on=[specs[-1]['id']] if specs else [],automatic_feature_id=feature_id,
                scope=copy.deepcopy(scope),face_tags=[qualified['face_tag']],
                template=dict(type='hole_making',subtype=ns['modern_subtype'],cycle_type=ns['cycle_type'],
                    source_template=row['fields']['template'],source_subtype=row['fields']['subtype'],
                    manifest=copy.deepcopy(templates),route='independent_modern'),
                auto_tool=dict(id=tool['source_id'],source_id=tool['source_id'],effective_id=tool['source_id'],
                    name=tool['name'],source=library_path,sha256=lib['sha256'],index=record['index'],offset=record['offset'],
                    record_sha256=tool['record_sha256'],original_record=copy.deepcopy(record),dimensions_mm=tool['dimensions_mm'],
                    codes=tool['codes'],family='mill5' if mill else 'drill',
                    template='xc_ms_base_v1',subtype='MILL' if mill else 'DRILLING_TOOL',
                    builder='CreateMillToolBuilder' if mill else 'CreateDrillStdToolBuilder',
                    native_profile_readback_required=True,selection_reference=selection['reference']),
                operation_config=dict(spindle=ns['spindle_rpm'],feed=ns['feed_mm_min'],
                    axis=[0,0,1],center_mm=qualified['center_mm'],use_model_depth=ns['use_model_depth'],
                    axial_tip_depth_mm=ns['axial_tip_depth_mm'],expected_tip_z_mm=ns['expected_tip_z_mm'],
                    cutdepth_action='preserve_own_template',cycle_max_step_mm=None,
                    source_cutdepth=float(row['fields']['depth_per_cut']),
                    top_offset_mm=float(row['fields']['top_offset']),bottom_offset_mm=float(row['fields']['bottom_offset']),
                    motion_output='MachineCycle',drive_point='SYS_CL_TIP'),
                source_fields=fields,original_equivalence_verified=False)
            specs.append(spec);out['steps'][i].update(ready=True,spec_id=spec['id'],tool_source_id=tool['source_id'],source_fields=fields)
        out.update(ready=True,status='independent_full_chain_ready',specs=specs,entry_plan=native,
            bindings=copy.deepcopy(bindings),library_binding=copy.deepcopy(library_binding),
            geometry_capture=copy.deepcopy(geometry_capture),reference_policy=reference_policy,
            source_request_digest=_digest(dict(matched=matched,analysis=analysis,graph=graph,feature_id=feature_id,scope=scope,
                geometry_capture=geometry_capture,source_sha256=table['source']['sha256'],source_path=source_path,
                library_sha256=lib['sha256'],library_path=library_path,bindings=bindings,templates=templates,
                library_binding=library_binding,material_context=material_context,reference_policy=reference_policy)),
            diagnostics=copy.deepcopy(native['diagnostics']),parent_protocol=adapter_protocol())
    except (ValueError,TypeError,KeyError,IndexError,StopIteration,OverflowError) as exc:
        out['errors'].append(dict(code=getattr(exc,'code','INVALID_BINDING'),detail=str(exc)))
        out['specs']=[]
    return _sealed(out)


def assert_current(prepared,**fresh_request):
    """Reparse/rematch/requalify all inputs; never trust a cached ready flag."""
    _check(prepared)
    current=plan(**fresh_request)
    _require(current['ready'],'FRESH_REPLAY_BLOCKED',str(current['errors']))
    _same(current,prepared,'full sequence fresh replay')
    return current


def adapter_protocol():
    return dict(version=1,no_internal_NX_calls=True,
        hooks={
            'snapshot()':'JSON {part_tag,categories:{operations,tools,groups,features,planes},protected_state}; full prior native state',
            'begin(prepared)':'one parent Undo mark; opaque transaction; no mutation before mark',
            'create_tool(spec,transaction)':'create owned source-template tool; entry.configure_tool/readback BEFORE creating operation; record resources under mark',
            'create_operation(spec,tool,transaction)':'fresh operation in dedicated chain program group, explicit method/workpiece/tool; return handle',
            'configure(prepared,spec,tool,operation,transaction)':'delegate entry.configure; required exact fresh-operation set; no generic holecycles fallback',
            'generate(operations,transaction)':'all three configured operations; generation failure raises',
            'collect(prepared,handles,transaction)':'fresh receipt kwargs for finalize: context,created,readbacks,clsf_texts,native_verification,program_order',
            'commit(transaction,receipt)':'retain results only after full finalize and fresh replay; do not save/close parts here',
            'rollback(transaction)':'Undo whole mark including tools/groups/features/planes; never return a successful prefix'},
        hooks_are_parent_supplied_not_native_evidence=True,
        fresh_request='callback returns newly read bytes, actual current analysis/graph/capture, stable transaction scope id',
        rollback_requires_all_categories=list(STATE_CATEGORIES),
        deferred=['parent actual atomic-failure native test','save/reopen','holder/fixture safety','original full algorithm equivalence'])


def finalize(prepared,*,context,created,readbacks,clsf_texts,native_verification,program_order):
    """Pure parent receipt checks, then frozen entry CLSF/native-gouge gate."""
    _check(prepared);scope=prepared['scope'];specs=prepared['specs']
    for k in ('part_tag','body_tag'):_same(context[k],scope[k],'context '+k)
    _same(context['face_tag'],prepared['entry_plan']['geometry']['face_tag'],'context face')
    for k in ('program_tag','method_tag','geometry_tag'):_tag(context[k],k)
    _require(len(created)==len(readbacks)==3,'INCOMPLETE_NATIVE_CHAIN','all source steps required')
    _require(len(clsf_texts)==3,'INCOMPLETE_NATIVE_CHAIN','three unique per-op exports required')
    _same(program_order,[s['name'] for s in specs],'actual program order')
    op_tags=[];tool_tags=[]
    for i,(s,c,r) in enumerate(zip(specs,created,readbacks)):
        for key,value in (('spec_id',s['id']),('scope_id',scope['id']),('part_tag',scope['part_tag']),
            ('body_tag',scope['body_tag']),('face_tag',context['face_tag']),('operation_name',s['name']),
            ('tool_source_id',s['auto_tool']['source_id'])):_same(c[key],value,'created '+key)
        op_tags.append(_tag(c['operation_tag'],'operation_tag'));tool_tags.append(_tag(c['tool_tag'],'tool_tag'))
        _same(c['parents'],{k:context[k] for k in ('program_tag','method_tag','geometry_tag')}|{'tool_tag':c['tool_tag']},'native parent tags')
        for key,value in (('operation_tag',c['operation_tag']),('index',i),('name',s['name']),
                          ('plan_sha256',prepared['entry_plan']['plan_sha256'])):_same(r[key],value,'entry readback '+key)
        _same(r['tool']['tag'],c['tool_tag'],'entry native tool tag')
        _same(r['tool']['source_id'],s['auto_tool']['source_id'],'entry native tool source')
        _same(r['tool']['uf_type'],[1,1] if i==2 else [2,0],'actual cutter UF family')
        dim=s['auto_tool']['dimensions_mm'];uv=r['tool']['uf_values'];profile=r['tool']['profile']
        for key,expected in (('1000',dim['D']),('1001',dim['L']),('1002',dim['FL'])):_close(uv[key],expected,'tool UF'+key)
        ns=prepared['entry_plan']['steps'][i]
        angle=ns['source_tool']['included_angle_deg']
        angle_key='1004' if i==2 else '1016'
        _close(uv[angle_key],math.radians((180-angle)/2 if i==2 else angle),'tool UF radians')
        zeros=['TlCor1RadBuilder','TlTaperAngBuilder']+(['TlCor2RadBuilder','TlXcenCor1Builder','TlYcenCor1Builder','TlXcenCor2Builder','TlYcenCor2Builder']
            if i==2 else ['TlTipDiameterBuilder','TlTipLengthBuilder','TlPilotDiaBuilder','TlPilotLengthBuilder'])
        for key in zeros:_close(profile[key],0.,'unqualified tool profile '+key)
        lines=clsf_texts[i].replace('\r','').splitlines()
        _require(bool(lines) and lines[0]=='TOOL PATH/'+s['name']+',TOOL,'+r['tool']['name'],
            'EXPORT_TOOL_CONFLICT','exact exported operation/tool association')
        td=[line for line in lines if line.startswith('TLDATA/')]
        _require(len(td)==1,'EXPORT_TOOL_CONFLICT','unique exported tool profile')
        tokens=td[0][7:].split(',');prefix=['MILL'] if i==2 else ['DRILL','MILL']
        _same(tokens[:len(prefix)],prefix,'exported tool family')
        values=[float(x) for x in tokens[len(prefix):]]
        expected=[dim['D'],0.,dim['L'],0.,(180-angle)/2] if i==2 else [dim['D'],0.,dim['L'],angle,dim['FL']]
        _require(len(values)==len(expected),'EXPORT_TOOL_CONFLICT','tool profile shape')
        for a,b in zip(values,expected):_close(a,b,'exported tool profile')
        _same(r['feature_type'],prepared['entry_plan']['steps'][i]['feature_type'],'native feature class')
        _same(r['cycle'],s['template']['cycle_type'],'native cycle')
        _require(r['motion']=='0' and r['feed_unit']=='1','READBACK_CONFLICT','qualified MachineCycle / mm-per-minute enums')
        for key in ('spindle','feed'):_close(r[key],s['operation_config'][key],'source '+key)
        _require(r['drive']=='SYS_CL_TIP' and r['offset']=='0','READBACK_CONFLICT','sharp tip drive')
        _same(r['model_depth'],s['operation_config']['use_model_depth'],'native model depth')
        for key in ('top','bottom'):_close(r[key],0.,'native '+key)
        if i!=1:
            _require(r['predefined']['status'] is True and r['predefined']['type']=='0','READBACK_CONFLICT','explicit millimetre depth')
            _close(r['predefined']['value'],s['operation_config']['axial_tip_depth_mm'],'native tip target')
        else:
            _require(r['predefined']['status'] is False,'READBACK_CONFLICT','drill model depth')
            _same(r['peck'],dict(type='0',distance=0.),'qualified source0 template baseline')
            _close(r['native_hole_depth_mm'],s['operation_config']['axial_tip_depth_mm'],'native drill tip extension')
    _require(len(set(op_tags))==len(set(tool_tags))==3,'NATIVE_BINDING_CONFLICT','three distinct operations and independently created tools')
    checks=native_verification.get('operations',[])
    _require(len(checks)==3,'INCOMPLETE_VERIFICATION','three native results')
    for check in checks:
        _require(check.get('path_unchanged') is True and check.get('native_path_valid_after') is True,
            'NATIVE_PATH_CHANGED','path must remain valid after verification')
    receipt=entry.finalize(prepared['entry_plan'],readbacks=readbacks,clsf_texts=clsf_texts,native_verification=native_verification)
    _same([s['source_row_id'] for s in receipt['stages']],prepared['source_row_ids'],'receipt source order')
    _same([s['name'] for s in receipt['stages']],program_order,'receipt operation order')
    return dict(ok=True,binding_sha256=prepared['binding_sha256'],entry=receipt,
        created=copy.deepcopy(created),program_order=copy.deepcopy(program_order),
        source_row_ids=copy.deepcopy(prepared['source_row_ids']),original_equivalence_verified=False,
        native_evidence_supplied_by_parent=True,save_reopen_verified=False)


def _snapshot(adapter,scope):
    state=adapter.snapshot();_same(state['part_tag'],scope['part_tag'],'snapshot owner')
    _require(isinstance(state.get('categories'),dict) and set(state['categories'])==set(STATE_CATEGORIES),
        'INCOMPLETE_ROLLBACK_SNAPSHOT','operations/tools/groups/features/planes all required')
    _require(all(isinstance(v,(list,dict)) for v in state['categories'].values()),
        'INCOMPLETE_ROLLBACK_SNAPSHOT','real inventories required, not success flags')
    _require('protected_state' in state,'INCOMPLETE_ROLLBACK_SNAPSHOT','unrelated state must be included')
    _digest(state)
    return copy.deepcopy(state)


def execute_atomic(prepared,*,fresh_request,adapter):
    """Parent hook orchestrator, no native imports. Offline doubles are NOT NX.

    All hooks are required. Callback/verification errors including interruption
    roll back the whole chain and compare full native inventory, never a prefix.
    Parent may wrap this chain in a wider whole-job transaction.
    """
    _check(prepared)
    _require(callable(fresh_request),'FRESH_REPLAY_REQUIRED','callback required')
    for name in ('snapshot','begin','create_tool','create_operation','configure','generate','collect','commit','rollback'):
        _require(callable(getattr(adapter,name,None)),'ADAPTER_HOOK_REQUIRED',name)
    assert_current(prepared,**fresh_request())
    before=_snapshot(adapter,prepared['scope']);transaction=None;started=False;stage='begin'
    try:
        transaction=adapter.begin(copy.deepcopy(prepared));started=True;handles=[]
        for spec in prepared['specs']:
            s=copy.deepcopy(spec);stage='create_tool:'+s['source_row_id']
            tool=adapter.create_tool(s,transaction)
            stage='create_operation:'+s['source_row_id'];op=adapter.create_operation(s,tool,transaction)
            stage='configure:'+s['source_row_id'];adapter.configure(copy.deepcopy(prepared),s,tool,op,transaction)
            handles.append(dict(spec_id=s['id'],tool=tool,operation=op))
        stage='fresh_before_generate';assert_current(prepared,**fresh_request())
        stage='generate';adapter.generate([h['operation'] for h in handles],transaction)
        stage='collect';evidence=adapter.collect(copy.deepcopy(prepared),handles,transaction)
        stage='finalize';receipt=finalize(prepared,**evidence)
        stage='fresh_before_commit';assert_current(prepared,**fresh_request())
        stage='commit';adapter.commit(transaction,copy.deepcopy(receipt))
        return dict(ok=True,committed=True,receipt=receipt,
            execution_backend='parent supplied hooks; no independent native attestation')
    except BaseException as exc:
        report=dict(ok=False,committed=False,stage=stage,cause=type(exc).__name__+': '+str(exc),
            rollback_attempted=started,rollback_call_succeeded=False,rollback_verified=False,errors=[])
        if started:
            try:adapter.rollback(transaction);report['rollback_call_succeeded']=True
            except BaseException as rollback_error:report['errors'].append('rollback: '+repr(rollback_error))
        try:
            after=_snapshot(adapter,prepared['scope']);report['rollback_verified']=before==after
            report['before_sha256']=_digest(before);report['after_sha256']=_digest(after)
        except BaseException as check_error:report['errors'].append('snapshot: '+repr(check_error))
        raise AtomicBindingError(report) from exc
