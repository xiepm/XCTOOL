"""Source frame programs: fresh match -> every original row -> named identities.

Pure planning never enters NX. Source binding, known parameter consumers and
native execution capability are separate results; unsupported rows are retained.
The selected main library is explicit, not inferred from the CSV declaration.
"""
import copy
import csv
import hashlib
import json
import math
import struct
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from pathlib import Path

import xc_auto_strategy as strategies
import xc_auto_tools as tools
import xc_frame_source_matching as matching
import xc_frame_source_metrics as metrics
import xc_ms_strategy as reader
import xc_strategy_fields as fields
import xc_frame_source_fields as source_fields
import xc_source_child as source_child
from ms_tool_library_reader import parse_bytes

PROFILE = 'ms_frame_source_1c9590_v1'
SCHEMA = 'xc.frame_source_program.v1'
ROOT = Path(__file__).resolve().parent
V6_FIELDS = reader.FIELDS[:20] + ('cut_level_top_type','cut_level_top_offset',
    'cut_level_bottom_type','cut_level_bottom_offset') + reader.FIELDS[21:]
V6_HEADERS = reader.HEADERS[:20] + ('切削层顶部类型','切削层顶部偏置',
    '切削层底部类型','切削层底部偏置') + reader.HEADERS[21:]
INVENTORY = ROOT/'reports/ms_frame_template_native_20261126.json'
ANALYSIS_IDENTITY_CONTRACT = dict(schema='xc.frame_source.analysis_identity.v2',
    field='native_volume_mm3', quantum_mm3='0.000001', rounding='ROUND_HALF_EVEN',
    signed_zero_paths=['faces/*/uv_bounds/*','planes/*/uv_bounds/*'],
    scope='volume measurement bins and floating UV-bound signed zero only; every other analysis field remains exact')


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
        allow_nan=False,separators=(',',':')).encode()).hexdigest()


def _analysis_identity(analysis):
    """Fixed decimal bins, not pairwise epsilon equality or machining tolerance.

    Keep the original measurement in analysis; normalize only its hash input.
    A fixed quantum makes identity transitive across repeated fresh plans.
    """
    value=copy.deepcopy(analysis)
    key=ANALYSIS_IDENTITY_CONTRACT['field']
    if key in value:
        _number(value[key],key,True)
        measurement=Decimal(str(value[key]))
        with localcontext() as context:
            context.prec=max(28,len(measurement.as_tuple().digits)+max(0,measurement.adjusted())+8)
            value[key]=format(measurement.quantize(Decimal(ANALYSIS_IDENTITY_CONTRACT['quantum_mm3']),
                rounding=ROUND_HALF_EVEN),'f')
    # NX2412's first and later queries can report -0.0 then +0.0 for
    # identical face UV bounds (case29, no part modification). Keep raw
    # observations; normalize only these coordinate zeros in the hash input.
    for collection in ('faces','planes'):
        for face in value.get(collection,[]):
            if 'uv_bounds' in face:
                face['uv_bounds']=[0.0 if type(v) is float and v==0. else v for v in face['uv_bounds']]
    return dict(contract=copy.deepcopy(ANALYSIS_IDENTITY_CONTRACT),analysis=value)


def analysis_digest(analysis):
    return digest(_analysis_identity(analysis))


def analysis_evidence(analysis):
    identity=_analysis_identity(analysis);key=ANALYSIS_IDENTITY_CONTRACT['field']
    return dict(contract=identity['contract'],raw_analysis_sha256=digest(analysis),
        analysis_sha256=digest(identity),measurement_present=key in analysis,
        raw_native_volume_mm3=analysis.get(key),
        canonical_native_volume_mm3_decimal=identity['analysis'].get(key))


def _require(value, message):
    if not value: raise ValueError(message)


def _number(value,label,positive=False):
    _require(not isinstance(value,bool) and isinstance(value,(int,float)) and
        math.isfinite(value) and (not positive or value>0),'Invalid finite '+label)
    return float(value)


def source_feature_precedes(left,right):
    """Finite BBAF00 fields, before the original feature-tree insertion.

    This tolerance comparator is not a lexicographic key and can be
    nontransitive. Do not substitute Python key sorting or round the Z values.
    """
    lz=_number(left['upper_z'],'source first-descriptor upper Z')
    rz=_number(right['upper_z'],'source first-descriptor upper Z')
    ll=_number(left['length'],'source group length',True)
    lw=_number(left['width'],'source group width',True)
    rl=_number(right['length'],'source group length',True)
    rw=_number(right['width'],'source group width',True)
    return lz>rz if abs(lz-rz)>.01 else lw+ll>rw+rl


def source_small_group_order(records):
    """BD67A0's <=32 branch -> BD9A70 insertion, normal finite records only.

    Preserve the first-element shortcut as well as equal-key input order.
    Larger ranges use different native partition/heap helpers, not yet bound.
    """
    _require(isinstance(records,list) and len(records)<=32,'Source ordering above 32 groups is not bound')
    for record in records:source_feature_precedes(record,record)
    ordered=list(records)
    for index in range(1,len(ordered)):
        value=ordered[index]
        if source_feature_precedes(value,ordered[0]):
            ordered[1:index+1]=ordered[:index];ordered[0]=value
        else:
            position=index
            while position>0 and source_feature_precedes(value,ordered[position-1]):
                ordered[position]=ordered[position-1];position-=1
            ordered[position]=value
    return ordered


def qualify_empty_features(analysis):
    """Source263 skips frames on a rectangular body containing axial throughs.

    Prove the entire exterior and account for every remaining face. An empty
    feature list by itself must never hide an unrecognized pocket or surface.
    """
    import xc_shape_source_native as shape_native
    fresh=metrics.geometry.recognize_extended(analysis)
    _require(not any(f.get('family') is not None and not f['id'].startswith('H_')
                     for f in fresh['features']),'Fresh frame features cannot be omitted')
    shape_native.qualify_rectangle(analysis)
    import xc_hole_matching as matching
    omissions=matching.source_omitted_expansions(analysis)
    omitted={p['hole_index'] for p in omissions}
    holes=analysis['holes'];tags=[p['face_tag'] for p in omissions]
    shoulders=[p['shoulder_face_tag'] for p in omissions]
    conical_bottoms=[];flat_bottoms=[]
    _require(bool(holes),'Empty frame qualification requires observed axial throughs')
    for index,hole in enumerate(holes,1):
        if index in omitted:continue
        normalized=matching.normalized_hole(analysis,index)
        if normalized.get('conical_bottom'):
            matching.feature_from_analysis(analysis,index)
            tags.append(normalized['segments'][0]['face_tag'])
            conical_bottoms.append(normalized['conical_bottom']['face_tag']);continue
        if hole['kind']=='through' and len(hole['segments'])==1:
            tags.append(hole['segments'][0]['face_tag']);continue
        # Source356 has no frame operations for nine axial flat-bottom holes.
        # Account for each complete cylinder and its single planar disk; an
        # unrecognized pocket or additional face must still fail this guard.
        if hole['kind']=='blind' and len(hole['segments'])==1:
            matching.feature_from_analysis(analysis,index)
            segment=hole['segments'][0];caps=hole['bottom_face_tags']
            _require(len(caps)==1,'Empty frame flat floor topology')
            floor=next(f for f in analysis['faces'] if f['tag']==caps[0])
            cylinder=next(f for f in analysis['faces'] if f['tag']==segment['face_tag'])
            _require(floor['uf_type']==22 and len(floor['edge_tags'])==1 and
                set(floor['edge_tags'])<=set(cylinder['edge_tags']) and
                all(abs(floor['bounds'][i]-segment['bottom_z'])<1e-7 for i in (2,5)) and
                all(abs(floor['normal'][i]-[0.,0.,1.][i])<1e-7 for i in range(3)),
                'Empty frame flat floor topology')
            tags.append(segment['face_tag']);flat_bottoms.append(floor['tag']);continue
        # Original295 has only an exterior and one two-stage through hole.
        # Account for its annular shoulder explicitly; no arbitrary extra face.
        import xc_hole_matching as matching
        _require(hole['kind']=='stepped_through' and len(hole['segments'])==2,'Empty frame hole topology unqualified')
        matching.feature_from_analysis(analysis,index)
        upper,lower=hole['segments'];z=upper['bottom_z']
        _require(abs(z-lower['top_z'])<1e-7,'Empty frame shoulder height')
        fs=[next(f for f in analysis['faces'] if f['tag']==s['face_tag']) for s in (upper,lower)]
        candidates=[f for f in analysis['faces'] if f['uf_type']==22 and
            all(abs(f['bounds'][i]-z)<1e-7 for i in (2,5)) and len(f['edge_tags'])==2 and
            all(len(set(f['edge_tags'])&set(c['edge_tags']))==1 for c in fs) and
            all(abs(f['normal'][i]-[0.,0.,1.][i])<1e-7 for i in range(3))]
        _require(len(candidates)==1,'Empty frame shoulder topology unqualified')
        shoulders.append(candidates[0]['tag']);tags.extend(s['face_tag'] for s in (upper,lower))
    _require(len(set(tags+shoulders+conical_bottoms+flat_bottoms))==len(tags+shoulders+conical_bottoms+flat_bottoms) and len(analysis['faces'])==6+len(tags)+len(shoulders)+len(conical_bottoms)+len(flat_bottoms) and
             all(next(f for f in analysis['faces'] if f['tag']==t)['uf_type']==16 for t in tags),
             'Empty frame topology has unaccounted faces')
    return dict(qualified=True,policy='fresh complete rectangular exterior plus axial through cylinders',
        source='original263/295/302/312/356 no frame operations',annular_shoulder_tags=shoulders,conical_bottom_tags=conical_bottoms,flat_bottom_tags=flat_bottoms,source_omissions=omissions,input_feature_ids=[],ordered_feature_ids=[],keys=[],
        source_classifier_equivalent=False,native_execution_ready=False)


def feature_order_preview(analysis,features,*,require_geometry=False):
    """Bind the recovered order only to fresh simple +Z rectangular pockets.

    No global source classification/grouping equivalence is asserted. Unknown
    geometry retains caller order with an explicit unqualified result.
    """
    if not features:return qualify_empty_features(analysis)
    proof=dict(policy='BC4B80/BBAF00/BD67A0/BD9A70',qualified=False,
        input_feature_ids=[f['id'] for f in features],
        ordered_feature_ids=[f['id'] for f in features],keys=[],
        source_classifier_equivalent=False,native_execution_ready=False,
        scope='at most 32 independent single-seed axis-aligned closed rectangular +Z pockets')
    if len(features)==1 and not require_geometry:
        proof.update(qualified=True,reason='single feature; no relative ordering');return proof
    if len(features)>32:
        proof['reason']='source partition/heap branch above 32 groups not bound';return proof
    faces={f['tag']:f for f in analysis['faces']}
    try:
        fresh={f['id']:f for f in metrics.geometry.recognize(analysis)['features']}
        for feature in features:
            native=fresh.get(feature['id'])
            _require(native is not None,'fresh feature missing')
            identity=('kind','family','subtype','seed_face_tags','side_face_tags','length_mm','width_mm','depth_mm','floor_z')
            _require(all(feature.get(k)==native.get(k) for k in identity),'feature differs from fresh geometry')
            _require(native['kind']=='closed_pocket' and native['family']==12 and native['subtype']==0
                and not native['unresolved'] and len(native['seed_face_tags'])==1
                and len(native['side_face_tags'])==4 and len(native['edge_evidence'])==4
                and all(e['role']=='wall_above' for e in native['edge_evidence']),
                'source order geometry is outside the bounded adapter')
            walls=[faces[t] for t in native['side_face_tags']]
            floor=faces[native['seed_face_tags'][0]]
            _require(metrics.geometry._rectangle(floor,{e['tag']:e for e in analysis.get('edges',[])}),
                'axis-aligned four-edge rectangle required')
            _require(all(w['uf_type']==22 and abs(w['normal'][2])<1.e-7 for w in walls),
                'vertical planar wall required')
            top=max(_number(w['bounds'][5],'wall upper Z') for w in walls)
            _require(all(abs(w['bounds'][2]-native['floor_z'])<1.e-7
                and abs(w['bounds'][5]-top)<1.e-7 for w in walls),'unequal wall bounds')
            _require(abs(top-native['floor_z']-native['depth_mm'])<1.e-7,'depth differs from current walls')
            proof['keys'].append(dict(feature_id=feature['id'],upper_z=top,
                length=_number(native['length_mm'],'group length',True),
                width=_number(native['width_mm'],'group width',True),
                seed_face_tag=floor['tag'],side_face_tags=list(native['side_face_tags'])))
        proof['ordered_feature_ids']=[r['feature_id'] for r in source_small_group_order(proof['keys'])]
        proof.update(qualified=True,reason='bounded fresh geometric fields and recovered <=32 insertion order')
    except (ValueError,KeyError,TypeError) as exc:
        proof['reason']=str(exc)
    return proof


def _read(ref):
    _require(isinstance(ref,dict) and set(ref)=={'path','sha256'},'Source requires path/sha256')
    raw=Path(ref['path']).read_bytes()
    _require(hashlib.sha256(raw).hexdigest()==ref['sha256'],'Source bytes changed: '+str(ref['path']))
    return raw


def validate_request(request):
    _require(isinstance(request,dict) and set(request)=={'strategy','tool_library','selection_reference'},
        'frame_source requires strategy, tool_library, selection_reference')
    _require(isinstance(request['selection_reference'],str) and request['selection_reference'].strip(),
        'Explicit main-library selection reference required')
    result=copy.deepcopy(request)
    for key in ('strategy','tool_library'):
        ref=result[key]
        _require(isinstance(ref,dict) and set(ref)=={'path','sha256'},'Source requires path/sha256')
        _require(isinstance(ref['path'],str) and Path(ref['path']).is_absolute(),'Absolute source path required')
        sha=ref['sha256']
        _require(isinstance(sha,str) and len(sha)==64 and all(c in '0123456789abcdef' for c in sha),'Invalid source SHA256')
        ref['path']=str(Path(ref['path']).resolve())
    return result


def _v6_catalog(raw,path):
    """Literal 33-column v6 schema; no v4 conversion or dropped extra fields."""
    sha=hashlib.sha256(raw).hexdigest();lines=raw.decode('gb18030').splitlines()
    raw_lines=raw.splitlines();block=None;version=False;header=False
    out=dict(schema=strategies.SCHEMA,version=strategies.VERSION,source_version=6,domain='frame',
        source=dict(path=path,sha256=sha,encoding='gb18030'),source_units=None,
        interpretation_units='mm',blocks=[],rows=[],bound_tool_library=None,
        match_policy=copy.deepcopy(matching.MATCH_POLICY),native_verified=False)
    for n,line in enumerate(lines,1):
        if not line.strip():continue
        cells=next(csv.reader([line],strict=True))
        if cells[0].startswith('#'):
            if cells[0]=='#'+V6_HEADERS[0]:
                _require(tuple([cells[0][1:]]+cells[1:])==V6_HEADERS,'Unknown v6 strategy header')
                header=True
            continue
        if cells[0]=='version=6':
            _require(not version and all(not x for x in cells[1:]),'Invalid v6 version record')
            version=True;continue
        _require(version,'Expected v6 version before data')
        if cells[0].startswith('绑定刀库='):
            _require(block is None and all(not x for x in cells[1:]),'Invalid library declaration')
            out['bound_tool_library']=dict(raw=cells[0].split('=',1)[1],line=n);continue
        if cells[0]=='[MSFRAME]':
            _require(len(cells)>=3 and all(not x for x in cells[3:]),'Invalid v6 block')
            if block:_require(block.get('recognition') is not None and block['row_lines'],'Incomplete frame block')
            family,subtype=map(int,cells[2].split('|'))
            block=dict(id=sha+':'+str(n),source=dict(out['source'],line=n),name=cells[1],
                family=family,subtype=subtype,recognition=None,row_lines=[])
            out['blocks'].append(block);header=False;continue
        _require(block is not None,'Frame row without block')
        if block['recognition'] is None:
            _require(len(cells)>=16 and all(not x for x in cells[16:]),'Invalid v6 recognition record')
            nums=[float(x) for x in cells[:14]]
            _require(all(math.isfinite(x) for x in nums),'Nonfinite recognition')
            _require(nums[0]==int(nums[0]) and nums[13]==int(nums[13]),'Invalid mode/color')
            block['recognition']=dict(line=n,cells=cells[:16],mode=int(nums[0]),
                ranges={k:nums[1+2*i:3+2*i] for i,k in enumerate(strategies.DIMENSIONS)},
                slope_range=nums[11:13],color=int(nums[13]),attribute_title=cells[14],attribute_value=cells[15])
            continue
        _require(header and len(cells)==33,'v6 requires the exact 33 columns')
        row=dict(id=sha+':%d:%d'%(block['source']['line'],n),block_id=block['id'],
            source=dict(out['source'],line=n,block_line=block['source']['line'],
                row_sha256=hashlib.sha256(raw_lines[n-1]).hexdigest()),
            cells=cells,raw_line=line,fields=dict(zip(V6_FIELDS,cells)),source_version=6)
        out['rows'].append(row);block['row_lines'].append(n)
    _require(version and out['rows'] and block['row_lines'],'Empty/incomplete v6 source')
    return out


def load_sources(request):
    """Only loader reads files. Main library choice is explicit and SHA-bound."""
    request=validate_request(request);raw=_read(request['strategy']);library_raw=_read(request['tool_library'])
    path=request['strategy']['path']
    version=next(c[0] for c in csv.reader(raw.decode('gb18030').splitlines()) if c and c[0].startswith('version='))
    if version=='version=4':
        catalog=strategies.load_frame_catalog(path,interpretation_units='mm',
            expected_sha256=request['strategy']['sha256'],selection_policy=matching.POLICY)
        catalog['source_version']=4
    elif version=='version=6':catalog=_v6_catalog(raw,path)
    else:raise ValueError('Unsupported original frame table version: '+version)
    library=parse_bytes(library_raw,request['tool_library']['path'])
    _require(library['complete_structural_consumption'],'Incomplete original library parse')
    # The inventory is historical native evidence; each future operation must
    # still verify its own exact class, owner, template hash and parameters.
    inventory_raw=INVENTORY.read_bytes();inventory=json.loads(inventory_raw)
    _require(inventory['ok'] and inventory['ownership_consistent'],'Invalid retained template inventory')
    original=reader.TEMPLATE.read_bytes()
    _require(hashlib.sha256(original).hexdigest()==reader.TEMPLATE_SHA256,'Original frame template changed')
    return dict(request=request,catalog=catalog,library=library,library_raw_hex=library_raw.hex(),
        template=dict(path=str(reader.TEMPLATE),sha256=reader.TEMPLATE_SHA256,
            inventory_path=str(INVENTORY),inventory_sha256=hashlib.sha256(inventory_raw).hexdigest(),
            operations=[dict(name=r['name'],nx_type=r['nx_type']) for r in inventory['operations']]),
        source_selection=dict(policy='explicit caller-selected main library; declaration retained, no implicit fallback',
            declaration=copy.deepcopy(catalog['bound_tool_library']),reference=request['selection_reference']))


def tool_integer_metadata(record,raw):
    """v6 loader fields -> BDA10 shared integer tail; no number allocation.

    2216F0's record base is rbp+80. Reads at rbp+124/128/12C are
    record+A4/A8/AC, the second through fourth integers_b entries.
    Preserve each signed value independently, including zero/negative values;
    this decoder does not attest that a future NX setter will accept them.
    """
    _require(isinstance(raw,bytes),'Raw tool-library bytes required')
    _require(len(record['integers_b'])==5,'Invalid v6 tool integer block')
    source=[(1017,'2B8',record['fields_by_memory_offset']['2B8']),
            (1038,'0A4',record['integers_b'][1]),
            (1040,'0A8',record['integers_b'][2]),
            (1041,'0AC',record['integers_b'][3])]
    writes=[]
    for parameter,memory,field in source:
        offset=field['offset'];value=field['value']
        _require(type(offset) is int and record['offset']<=offset and
                 offset+4<=record['end_offset']<=len(raw),'Tool integer offset outside record')
        _require(type(value) is int and -(2**31)<=value<2**31 and
                 struct.unpack_from('<i',raw,offset)[0]==value,'Tool integer differs from source bytes')
        writes.append(dict(parameter=parameter,value=value,kind='uf_int',
            memory_offset=memory,file_offset=offset,raw_hex=raw[offset:offset+4].hex()))
    return dict(schema='xc.source_tool.integer_metadata.v1',writes=writes,
        source_loader='2216F0',source_writer='BDA10 shared tail BE9B3..BEA11',
        number_policy='exact library fields; existing-name reuse and allocation not decided here',
        native_verified=False)


def named_tool(name,sources,required_flute_mm):
    """Exact raw name only; source identity retained even for unsupported shapes."""
    reach=_number(required_flute_mm,'flute reach')
    _require(reach>=0,'Flute reach cannot be negative')
    parsed=sources['library'];raw=bytes.fromhex(sources['library_raw_hex'])
    matches=[r for r in parsed['records'] if r['name']['value']==name]
    out=dict(requested_name=name,ok=False,selected=None,matching_ids=[
        '%s:%d:%d'%(parsed['sha256'],r['index'],r['offset']) for r in matches],errors=[])
    if not name or '{' in name:
        out['errors'].append('SOURCE_AUTO_TOOL_BOUNDS_NOT_BOUND');return out
    if len(matches)!=1:
        out['errors'].append('NAMED_TOOL_MISSING' if not matches else 'DUPLICATE_NAME_PRIORITY_UNKNOWN');return out
    record=matches[0]
    selected=tools._record(record,parsed,raw,sources['request']['tool_library']['path'],None)
    selected.update(selected_id=selected['id'],source_id=selected['id'],
        record_sha256=hashlib.sha256(raw[record['offset']:record['end_offset']]).hexdigest(),
        original_record=copy.deepcopy(record),selection='exact source name; never largest-D substitution')
    selected['integer_metadata']=tool_integer_metadata(record,raw)
    out['selected']=selected
    for label,value in selected['dimensions_mm'].items():
        if value is None:out['errors'].append('NONFINITE_'+label)
    d=selected['dimensions_mm']
    if not out['errors'] and (min(d['D'],d['FL'],d['L'])<=0 or d['L']<d['FL'] or d['FL']<reach):
        out['errors'].append('INVALID_OR_INSUFFICIENT_TOOL_REACH')
    out['ok']=not out['errors'];return out


def load_selected_sources(selection_contract):
    """Bind the selected frame and main library to the existing source matcher.

    The configuration contract remains part of replay, including config/prefs,
    explicit choices and unconsumed declarations. A ready selection is not a
    ready native program: every original row still passes the existing gates.
    """
    import xc_part_process_config as config
    bundle=config.for_plan(selection_contract,'frame')
    request={key:{field:bundle[key][field] for field in ('path','sha256')}
             for key in ('strategy','tool_library')}
    request['selection_reference']='part_process_config:'+bundle['contract_id']
    sources=load_sources(request)
    config.assert_current(selection_contract)
    sources['selection_contract']=copy.deepcopy(selection_contract)
    merge_ref,merge_raw=config._read(config._root(selection_contract['request']['reference_root']),
                                     'Config/ms_hole_auto_cam.txt')
    sources['frame_merge']=dict(source=merge_ref,**parse_frame_merge_setting(merge_raw))
    return sources


def parse_frame_merge_setting(raw):
    """128530: default 1, integer !=0; strict file admission, no UI state claim."""
    import xc_part_process_config as config
    field=config._field(config._entries(raw),'MS_HOLE_IS_FRAME_MERGE_TOOL',1,boolean=True)
    return dict(policy='128530 owner+4F8/+36 fresh configuration read',field=field,
        enabled=field['effective'],disk_selection_bound=True,live_owner_observed=False,
        limitation='Apply then Cancel can leave a live owner different from disk; native execution must bind that state')


def compatible_rows(left,right):
    """1D8630 for finite decoded CSV rows and exact named-tool strings.

    Current 186F0 continuation resolves to msvcr120.memcmp. The four byte
    strings are compared before numbers; this is not equality of every field.
    Auto-tool rewriting, source row preparation and native group ownership
    must still be qualified by the caller. Nonfinite CSV numbers are outside
    the admitted product parser and are rejected here rather than normalized.
    """
    if int(left['process_type'])!=int(right['process_type']):return False
    for key in ('tool_name','tool_parameters','template','subtype'):
        if left[key].encode('gb18030')!=right[key].encode('gb18030'):return False
    for key in ('spindle_rpm','cut_feed'):
        a=_number(float(left[key]),key);b=_number(float(right[key]),key)
        if a!=b:return False
    for key in ('depth_per_cut','side_stock','floor_stock'):
        a=_number(float(left[key]),key);b=_number(float(right[key]),key)
        if abs(a-b)>.01:return False
    return True


def grouping_preview(steps,frontiers,*,merge_enabled):
    """Preserve frontier order; merge into the first compatible representative.

    This previews row membership only. It never unions geometry, creates CAM,
    infers owner+52E, or repairs the recognizer's ordering to fit an example.
    The representative row and ordered member identities stay explicit.
    """
    _require(type(merge_enabled) is bool,'Explicit merge option required')
    by_id={s['id']:s for s in steps};_require(len(by_id)==len(steps),'Duplicate step identity')
    batches=[];seen=[]
    for frontier in frontiers:
        groups=[]
        for entry in frontier:
            step=by_id[entry['item']['step_id']];seen.append(step['id'])
            _require(entry['item']['group_key']==step['raw_fields']['tool_name'],'Frontier tool key changed')
            group=next((g for g in groups if merge_enabled and compatible_rows(
                step['raw_fields'],by_id[g['representative_step_id']]['raw_fields'])),None)
            if group is None:
                group=dict(representative_step_id=step['id'],member_step_ids=[],feature_ids=[],row_ids=[])
                groups.append(group)
            group['member_step_ids'].append(step['id'])
            group['feature_ids'].append(step['geometry_scope']['feature_id'])
            group['row_ids'].append(step['row_id'])
        batches.append(groups)
    _require(len(seen)==len(steps) and set(seen)==set(by_id),'Incomplete or repeated frontier rows')
    return dict(schema='xc.frame_source.grouping_preview.v1',merge_enabled=merge_enabled,
        batches=batches,operation_group_count=sum(len(g) for g in batches),
        native_execution_ready=False,source_feature_order_verified=False,
        owner_merge_flag_bound=False,geometry_union_verified=False,
        scope='finite literal rows; named tools; conditional on supplied feature order and merge option')


def _step(candidate,sources,scope,reach):
    f=candidate['fields'];errors=[]
    # A top chamfer does not require a full-body cutting flute. Its backend
    # must prove its own axial cut engagement from the source target/profile.
    tool=named_tool(f['tool_name'],sources,reach if int(f['process_type']) in (301,303) else 0.)
    errors.extend(tool['errors']);selected=tool['selected'];child=None;child_resolution=None;child_source=None
    source_row=next(r for r in sources['catalog']['rows'] if r['id']==candidate['id'])
    _require(source_row['fields']==f and source_row['source']==candidate['source'],'Original source row changed')
    if selected:
        child_source=dict(strategy=copy.deepcopy(source_row['source']),library_sha256=selected['sha256'],
            tool_id=selected['id'],record_sha256=selected['record_sha256'],
            resolver=dict(module='xc_source_child',policy=source_child.SOURCE_POLICY,
                sha256=hashlib.sha256(Path(source_child.__file__).read_bytes()).hexdigest()))
        child_resolution=source_child.resolve_frame_child(source_row,selected['original_record'],
            policy=source_child.SOURCE_POLICY,source=child_source)
        # ok means semantic replay completed; a preserved nonempty output may
        # still contain no copied child. Only this invocation's copy is usable.
        if child_resolution['ok'] and child_resolution['selection_ready']:
            child=copy.deepcopy(child_resolution['selected'])
        else:
            errors.append('SOURCE_CHILD_SELECTION_NOT_READY')
            errors.extend(e['code'] for e in child_resolution['errors'])
    template_matches=[r for r in sources['template']['operations'] if r['name']==f['subtype']]
    template=dict(source_file=f['template'],subtype=f['subtype'],nx_type=None,
        source=copy.deepcopy(sources['template']))
    if f['template']=='ms_cam_frame' and len(template_matches)==1:template['nx_type']=template_matches[0]['nx_type']
    else:errors.append('SOURCE_TEMPLATE_NOT_BOUND')
    step=dict(id=scope['feature_id']+':'+candidate['id'],row_id=candidate['id'],
        block_id=candidate['block_id'],source=copy.deepcopy(candidate['source']),
        raw_cells=list(candidate['raw_cells']),raw_fields=copy.deepcopy(f),
        source_row=copy.deepcopy(source_row),child_source=child_source,child_resolution=child_resolution,
        geometry_scope=copy.deepcopy(scope),tool_selection=tool,tool=selected,child=child,
        template=template,kind=candidate['kind'],process_type=int(f['process_type']),
        child_candidates=copy.deepcopy(selected['original_record']['children']) if selected else [],
        field_consumer=None,errors=errors,ready=False,native_verified=False,
        original_semantics_complete=False)
    if child:
        step['child_sha256']=hashlib.sha256(bytes.fromhex(child['numeric_raw_hex'])).hexdigest()
        _require(step['child_sha256']==child_resolution['payload_sha256'],'Copied source child payload changed')
        step['child_selection']=dict(policy=source_child.SOURCE_POLICY,
            selected_index=child_resolution['selected_index'],selected_offset=child['offset'],
            effective_label=child_resolution['effective_label'],result_sha256=child_resolution['result_sha256'])
    # Parameter contracts are per consumer, never inferred from a shared label.
    if (step['process_type'],template['nx_type']) in ((301,'NXOpen.CAM.CavityMilling'),(303,'NXOpen.CAM.ZLevelMilling')):
        step['field_consumer']=dict(status='requires_fresh_native_context',operation_type=0x104 if step['process_type']==301 else 0x107,
            resolver='xc_frame_source_fields.resolve',consumer_rva='0x206AE0',
            required='fresh UF270 for 301; 303 preserves template stepover (enable byte zero)')
    else:errors.append('PROCESS_%s_NATIVE_CONSUMER_NOT_BOUND'%f['process_type'])
    if f['reference_tool']:
        step['reference_tool']=named_tool(f['reference_tool'],sources,reach)
        errors.append('SOURCE_REFERENCE_TOOL_CONSUMER_NOT_BOUND')
    if selected and selected['reasons']:
        errors.append('TOOL_PROFILE_NATIVE_ADAPTER_REQUIRED')
    if selected and selected['type_code']==102:errors.append('BALL_CAVITY_ROUTE_UNQUALIFIED')
    # This exact bounded geometry adapter has prior regional Cavity evidence;
    # other selector values remain raw source fields, never silently ignored.
    admitted=dict(face_color='',face_attribute='',auto_tool_rule='',reference_tool='',
        cutting_parameters='',non_cutting_parameters='',method_type='1',area_face_type='1',
        floor_face_type='1',protection_face_type='0',boundary_type='1',trim_boundary_type='0',
        check_body_type='0',cut_level_type='0',entry_point_type='1',top_offset='0',bottom_offset='0')
    differing={k:f.get(k) for k,v in admitted.items() if f.get(k)!=v}
    if differing:errors.append('SOURCE_GEOMETRY_OR_TEMPLATE_PARAMETERS_NOT_BOUND')
    step['unbound_selector_fields']=differing
    if scope['feature_kind']!='closed_pocket' or len(scope['seed_face_tags'])!=1 or not scope['side_face_tags']:
        errors.append('REGIONAL_SOURCE_GEOMETRY_NOT_QUALIFIED')
    if scope['source_metrics'].get('status')!='qualified_source_branch':
        errors.append('REGIONAL_SOURCE_METRICS_NOT_QUALIFIED')
    if child and selected and step['field_consumer']:
        context=dict(operation_type=step['field_consumer']['operation_type'],stepover_type=None,
            source=dict(stage='offline template-class intent; UF270 has not been read'))
        step['field_preview']=source_fields.resolve(f,child,process_type=step['process_type'],
            native_mode=context,source=dict(strategy=step['source'],tool_id=selected['id'],child_sha256=step['child_sha256']),
            tool_dimensions=selected['dimensions_mm'])
    step['ready']=not errors
    return step


def plan(analysis,features,*,sources,required_flute_mm,profile=PROFILE):
    """All rows or no executable steps; metrics.attach precedes every match.

    `ready` only admits the bounded known native adapter, not complete original
    semantics. Multi-face partitions and unbound dispatch branches are explicit.
    Unknown rows never disappear, including when only rough was requested by UI.
    """
    _require(profile==PROFILE,'Explicit source frame profile required')
    _require(analysis.get('units')=='mm','Metric fresh analysis required')
    reach=_number(required_flute_mm,'flute reach',True)
    _require(isinstance(features,list),'Ordered frame feature list required')
    _require(len({f['id'] for f in features})==len(features),'Duplicate feature identity')
    out=dict(schema=SCHEMA,profile=profile,ready=False,status='blocked',source_bound=False,
        request=copy.deepcopy(sources['request']),source_selection=copy.deepcopy(sources['source_selection']),
        template_source=copy.deepcopy(sources['template']),analysis_sha256=analysis_digest(analysis),
        analysis_identity_contract=copy.deepcopy(ANALYSIS_IDENTITY_CONTRACT),
        input_features=copy.deepcopy(features),required_flute_mm=reach,matches=[],steps=[],frontiers=[],
        executable_steps=[],errors=[],native_verified=False,original_semantics_complete=False)
    if 'selection_contract' in sources:
        out['selection_contract']=copy.deepcopy(sources['selection_contract'])
        out['frame_merge_setting']=copy.deepcopy(sources['frame_merge'])
    order=feature_order_preview(analysis,features);out['source_feature_order']=order
    by_id={f['id']:f for f in features}
    ordered_features=[by_id[i] for i in order['ordered_feature_ids']]
    if not order['qualified']:out['errors'].append(dict(code='SOURCE_FEATURE_ORDER_NOT_BOUND',reason=order['reason']))
    by_tag={f['tag']:f for f in analysis['faces']};queues=[]
    for feature in ordered_features:
        _require(all(t in by_tag for t in feature['seed_face_tags']),'Feature seed missing from current face inventory')
        attached=metrics.attach(feature,analysis)
        match=strategies.match_feature(attached,sources['catalog'],selection_policy=matching.POLICY)
        out['matches'].append(match)
        if match['status']!='matched':out['errors'].append(dict(feature_id=feature['id'],code='SOURCE_MATCH_'+match['status'].upper()))
        # Partition rows remain reviewable even though no mixed-face native
        # binding is authorized. Do not collapse to selected_block_id.
        queue=[]
        for partition in match['partitions']:
            rows=[r for r in match['candidates'] if r['block_id']==partition['block_id']]
            _require([r['source']['line'] for r in rows]==partition['row_lines'],'Original row order changed')
            scope=dict(feature_id=feature['id'],feature_kind=feature['kind'],part_tag=analysis['part_tag'],
                body_tag=analysis['body_tag'],analysis_sha256=out['analysis_sha256'],
                seed_face_tags=list(partition['face_tags']),side_face_tags=list(feature.get('side_face_tags',[])),
                source_metrics=copy.deepcopy(attached['source_metric_evidence']))
            for row in rows:
                step=_step(row,sources,scope,reach);step['order']=len(out['steps'])
                out['steps'].append(step)
                queue.append(dict(group_key=row['fields']['tool_name'],step_id=step['id'],row_id=step['row_id']))
                for code in step['errors']:out['errors'].append(dict(feature_id=feature['id'],row_id=step['row_id'],code=code))
        queues.append(queue)
    out['frontiers']=strategies.group_frontiers(queues)
    out['source_bound']=(bool(out['steps']) or not features) and all(s['tool'] is not None and s['template']['nx_type'] for s in out['steps'])
    if out['source_bound']:
        out['source_grouping_preview']=grouping_preview(out['steps'],out['frontiers'],
            merge_enabled=sources.get('frame_merge',{}).get('enabled',True))
        out['source_grouping_preview']['bounded_source_feature_order_applied']=order['qualified']
        out['source_grouping_preview']['disk_merge_setting_bound']='frame_merge' in sources
    if len(features)>1:out['errors'].append(dict(code='MULTI_FEATURE_NATIVE_FRONTIER_NOT_BOUND'))
    out['ready']=bool(out['steps']) and not out['errors']
    if out['ready']:
        out.update(status='ready_for_native_context',executable_steps=copy.deepcopy(out['steps']))
    elif not features:
        out.update(status='empty_source_features')
    out['program_sha256']=digest(out)
    return out


def assert_sealed(program):
    value=copy.deepcopy(program);expected=value.pop('program_sha256')
    _require(digest(value)==expected,'Source frame program changed')


def replay(program,analysis,features):
    """Fresh source file reads and exact geometry/metrics/ordered-row replay."""
    assert_sealed(program)
    sources=(load_selected_sources(program['selection_contract']) if 'selection_contract' in program
             else load_sources(program['request']))
    current=plan(analysis,features,sources=sources,
        required_flute_mm=program['required_flute_mm'],profile=program['profile'])
    _require(current==program,'Source frame rows/tools/metrics/scope changed')
    return dict(ok=True,program_sha256=current['program_sha256'],source_and_geometry_replayed=True)


def resolve_fields(step,*,native_mode):
    """Native context is required; 303 does not acquire 301 stepover semantics."""
    _require((step['process_type'],step['template']['nx_type']) in
        ((301,'NXOpen.CAM.CavityMilling'),(303,'NXOpen.CAM.ZLevelMilling')),'Unbound source field consumer')
    _require(step['tool'] is not None and step['child'] is not None,'Source tool/child required')
    _require(step['raw_fields']==step['source_row']['fields'],'Original source fields changed')
    receipt=source_child.assert_current(step['child_resolution'],row=step['source_row'],
        tool_record=step['tool']['original_record'],policy=source_child.SOURCE_POLICY,source=step['child_source'])
    _require(receipt['ok'] and receipt['selection_ready'] and receipt['selected']==step['child'] and
        receipt['payload_sha256']==step['child_sha256'],'Unqualified source child output')
    return source_fields.resolve(step['raw_fields'],step['child'],process_type=step['process_type'],native_mode=native_mode,
        source=dict(strategy=step['source'],library_sha256=step['tool']['sha256'],
            tool_id=step['tool']['id'],child_sha256=step['child_sha256']),
        tool_dimensions=step['tool']['dimensions_mm'])
