"""Source1CDE20 exterior v4 rows -> exact named tools and1D9E20 children.

Pure matching/parameter preparation, never NX generation. All accepted rows
remain in order, including unsupported operations. This bounded unprotected
v4 reader is separate from1C3F50 frame recognition blocks and1C0B50 flat rows.
It does not assert complete original error handling, library precedence,
multi-part grouping, exterior geometry or whole-part execution equivalence.
"""
import copy
import hashlib
import json
from pathlib import Path
import re

import xc_part_process_config as config
import xc_frame_source_program as frame
import xc_ms_strategy as reader
import xc_source_child as child
import ms_tool_library_reader as library_reader

SCHEMA='xc.shape_source_program.v1'
ROOT=Path(__file__).resolve().parent
_MODULES=[__file__,config.__file__,frame.__file__,reader.__file__,child.__file__,library_reader.__file__]
_LOADED={Path(p).name:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in _MODULES}
_CLASSES={101:'NXOpen.CAM.FaceMilling',103:'NXOpen.CAM.PlanarMilling',602:'NXOpen.CAM.ZLevelMilling'}
EVIDENCE=dict(reader='1CDE20',marker_test='1CEC3E..1CEC52',width_gate='1CEC86..1CEC97',
    common_fields='1CED24..1CEF90',v4_fields='1CF542..1CF835 +1CFECB..1CFEED',
    row_append='1CFEFF ->211FD0',selected_library='1EC866/1EC887 ->owner+2F8 reload;1EC95E ->1D4210',
    limitation='selected caller inputs; per-piece assignment and empty-library fallback not established here')


def _sha(data):return hashlib.sha256(data).hexdigest()
def _digest(value):return _sha(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8'))
def _require(condition,message):
    if not condition:raise ValueError(message)
def _trim(token):
    #53890 trims SPACE, then LF, then TAB once each; not Unicode strip.
    return token.strip(b' ').strip(b'\n').strip(b'\t')


def parse_table(data,*,source_path,expected_sha256=None):
    """Source-order inventory, retaining all V6 fields including both cut levels."""
    import csv
    digest=_sha(data)
    _require(expected_sha256 is None or digest==expected_sha256,'SHAPE_SOURCE_CHANGED')
    if not any(line.split(b',',1)[0]==b'version=6' for line in data.splitlines()):
        return parse_v4(data,source_path=source_path,expected_sha256=digest)
    source=dict(path=str(Path(source_path).resolve()),sha256=digest)
    rows=[]; version=marker=header=False
    for n,raw in enumerate(data.splitlines(),1):
        line=raw.decode('gb18030'); cells=next(csv.reader([line],strict=True))
        if not any(c.strip() for c in cells):continue
        first=cells[0]
        if first=='#策略名称':
            _require(marker and not header and tuple([first[1:]]+cells[1:])==frame.V6_HEADERS,'SHAPE_V6_HEADER')
            header=True
        elif first.startswith('#'):continue
        elif first=='version=6':
            _require(not version and not any(cells[1:]),'SHAPE_V6_VERSION')
            version=True
        elif first=='[MSFRAME]':
            _require(version and not marker and not any(cells[1:]),'SHAPE_V6_MARKER')
            marker=True
        else:
            _require(header and len(cells)==33 and all(cells[:3]) and cells[3].isdigit(),'SHAPE_V6_ROW '+str(n))
            rows.append(dict(id=digest+':'+str(n),source=dict(source,line=n,row_sha256=_sha(raw)),
                             raw_line=line,cells=cells,fields=dict(zip(frame.V6_FIELDS,cells)),source_version=6))
    _require(rows,'SHAPE_V6_EMPTY')
    return dict(version=6,source_version=6,source=source,rows=rows,native_verified=False)


def parse_v4(data,*,source_path,expected_sha256=None):
    """Bounded ordinary CRLF/LF text admission; bytes preserve every empty cell.

    Unknown versions, protected input, multiline/quoted fields and long line
    chunk behavior are unsupported, not claims about original rejection.
    Valid short rows are skipped as1CDE20; extra columns remain recorded.
    The marker is skipped only when token count>=3. Header is documentary.
    """
    _require(type(data) is bytes and b'\0' not in data,'SHAPE_INVALID_TEXT_BYTES')
    digest=_sha(data)
    _require(expected_sha256 is None or digest==expected_sha256,'SHAPE_SOURCE_SHA_MISMATCH')
    lines=data.split(b'\n');version=None;rows=[];skipped=[]
    for number,raw in enumerate(lines,1):
        line=raw[:-1] if raw.endswith(b'\r') else raw
        _require(b'\r' not in line and len(line)<4998,'SHAPE_LINE_IO_OUTSIDE_SCOPE')
        _require(not any(c in line for c in (b'\v',b'\f')),'SHAPE_LINE_IO_OUTSIDE_SCOPE')
        normalized=_trim(line)
        if not normalized or normalized[:1] in (b'#',b'!',b'/',b'*'):
            continue
        cells=[_trim(x).decode('gb18030',errors='strict') for x in line.split(b',')]
        first=cells[0]
        if first.startswith('version='):
            _require(version is None and not rows and first=='version=4' and not any(cells[1:]),
                     'SHAPE_UNSUPPORTED_OR_DUPLICATE_VERSION')
            version=dict(value=4,line=number);continue
        if first.startswith(('authkey','connect','绑定刀库=')):
            raise ValueError('SHAPE_PROTECTED_OR_DECLARED_INPUT_OUTSIDE_SCOPE')
        _require(version is not None,'SHAPE_VERSION_REQUIRED')
        if len(cells)>=3 and first=='[MSFRAME]':
            skipped.append(dict(line=number,reason='source_marker',cell_count=len(cells)));continue
        if len(cells)<30:
            skipped.append(dict(line=number,reason='source_short_v4_row',cell_count=len(cells)));continue
        if not any(cells[:3]):
            skipped.append(dict(line=number,reason='source_first_three_empty',cell_count=len(cells)));continue
        _require(not any('"' in c for c in cells),'SHAPE_QUOTED_FIELDS_OUTSIDE_SCOPE')
        source=dict(path=str(Path(source_path).resolve()),sha256=digest,line=number,row_sha256=_sha(line))
        rows.append(dict(id=digest+':'+str(number),source=source,raw_line=line.decode('gb18030'),
                         cells=cells,fields=dict(zip(reader.FIELDS,cells[:30])),extra_cells=cells[30:]))
    _require(version is not None and rows,'SHAPE_EMPTY_V4_TABLE')
    return dict(source=dict(path=str(Path(source_path).resolve()),sha256=digest),version=version,
                rows=rows,skipped=skipped,reader=copy.deepcopy(EVIDENCE),source_units=None)


def plan(selection_contract):
    """Fresh selected shape table, raw fields, template and tool/child identities.

    ready_for_geometry_binding only attests these inputs. native_ready stays
    false until a geometry/field executor verifies its entire required scope.
    """
    for name,digest in _LOADED.items():
        _require(_sha((ROOT/name).read_bytes())==digest,'SHAPE_MODULE_CHANGED_RELOAD_REQUIRED:'+name)
    selected=config.for_plan(selection_contract,'shape')
    catalog=parse_v4(selected['strategy_bytes'],source_path=selected['strategy']['path'],
                     expected_sha256=selected['strategy']['sha256'])
    parsed=library_reader.parse_bytes(selected['tool_library_bytes'],selected['tool_library']['path'])
    _require(parsed['complete_structural_consumption'],'SHAPE_TOOL_LIBRARY_INCOMPLETE')
    sources=dict(request=dict(tool_library=selected['tool_library']),library=parsed,
                 library_raw_hex=selected['tool_library_bytes'].hex())
    inventory_raw=frame.INVENTORY.read_bytes();inventory=json.loads(inventory_raw)
    _require(inventory['ok'] and inventory['ownership_consistent'],'SHAPE_TEMPLATE_INVENTORY_INVALID')
    _require(_sha(reader.TEMPLATE.read_bytes())==reader.TEMPLATE_SHA256,'SHAPE_TEMPLATE_CHANGED')
    steps=[]
    for row in catalog['rows']:
        f=row['fields'];errors=[];raw_process=f['process_type']
        process=int(raw_process) if re.fullmatch(r'-?(0|[1-9][0-9]*)',raw_process) else None
        if process not in _CLASSES:errors.append('SHAPE_GENERATOR_UNSUPPORTED')
        tool=frame.named_tool(f['tool_name'],sources,0.)
        errors.extend(tool['errors']);chosen=tool['selected'];selection=None
        if chosen and process in _CLASSES:
            selection=child.resolve_frame_child(row,chosen['original_record'],policy=child.SOURCE_POLICY,
                source=dict(strategy=row['source'],tool_id=chosen['id'],record_sha256=chosen['record_sha256']))
            if not selection['ok'] or not selection['selection_ready']:errors.append('SHAPE_CHILD_NOT_SELECTED')
        matches=[r for r in inventory['operations'] if r['name']==f['subtype']]
        native_class=matches[0]['nx_type'] if len(matches)==1 and f['template']=='ms_cam_frame' else None
        if native_class is None or native_class!=_CLASSES.get(process):errors.append('SHAPE_TEMPLATE_CLASS_UNBOUND')
        steps.append(dict(id=row['id'],source_row=copy.deepcopy(row),raw_fields=copy.deepcopy(f),
            process_type=process,tool_selection=tool,child_resolution=selection,
            template=dict(name=f['template'],subtype=f['subtype'],nx_type=native_class,
                path=str(reader.TEMPLATE),sha256=reader.TEMPLATE_SHA256),
            errors=errors,ready_for_geometry_binding=not errors,native_ready=False))
    config.assert_current(selection_contract)
    result=dict(schema=SCHEMA,selection_contract=copy.deepcopy(selection_contract),catalog=catalog,
        source_modules=copy.deepcopy(_LOADED),template_inventory_sha256=_sha(inventory_raw),
        tool_library=copy.deepcopy(selected['tool_library']),
        original_library_precedence_verified=selected['original_library_precedence_verified'],
        library_resolution=copy.deepcopy(selected['library_resolution']),steps=steps,
        ready_for_geometry_binding=all(s['ready_for_geometry_binding'] for s in steps),
        native_ready=False,whole_part_complete=False,
        unresolved=['source shape/part geometry and grouping','101/602/103 parameter/geometry executors',
                    'per-piece library precedence and missing/same-name tool behavior','combined shape/frame/hole order'])
    result['sha256']=_digest(result);return result


def assert_current(result):
    saved=copy.deepcopy(result);seal=saved.pop('sha256',None)
    _require(seal==_digest(saved),'SHAPE_PLAN_MODIFIED')
    fresh=plan(result['selection_contract'])
    _require(fresh==result,'SHAPE_PLAN_STALE')
    return fresh
