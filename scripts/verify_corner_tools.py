"""Offline evidence audit for a saved +Z CSV open-pocket corner and its parents.

The console reads frozen data and prints gaps. It never requests an NX session,
uses the network, computes cutting recommendations or enables a tool path.
"""
import argparse
from collections import Counter
import csv
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    home = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(home/'src'), str(home/'runtime/xc')]

import verify_corner_clearance as b
import verify_corner_history as history
import ms_tool_library_reader as reader
import xc_auto_tools as auto
import xc_tool_assembly as assembly
from xc_frame_source_program import V6_FIELDS

need = b.require
finite = b.entry._finite
SYS = Path('MosmData/MsAutoCamMassed/SysSource')
SOURCE = Path('runtime/installed')/SYS
HOLDERS = SOURCE/'ToolManagement'
MAGAZINES = (HOLDERS/'ToolMagazineList',
             Path('runtime/xc/reference/MS_NXTOOLS')/SYS/'ToolManagement/ToolMagazineList')
MAX_BYTES = 2_000_000
# B08 xc_assembly_binding.readback and WorkbenchToolFit._holder_matches use
# the builder's explicit call-site tolerance. This is not a clearance margin.
HOLDER_MM = .0001


def _read(path, expected=None):
    need(path.is_absolute() and path.resolve() == path and path.is_file()
         and path.stat().st_size <= MAX_BYTES, '刀库文件缺失、链接或超限 '+path.name)
    with path.open('rb') as f:
        raw = f.read(MAX_BYTES+1)
    need(len(raw) <= MAX_BYTES and (expected is None or sha256(raw).hexdigest() == expected),
         '文件大小或摘要不符 '+path.name)
    return raw


def _kit(folder, docs):
    inputs, plan = docs['input'], docs['plan']
    kit = Path(inputs['argv'][3])
    need(kit.parent == folder.parent.parent/'kits' and kit.resolve() == kit
         and Path(inputs['argv'][6]) == folder/'output', '批次安装或输出目录不符')
    manifest = _read(kit/'payload.sha256', inputs['manifest'])
    installed = json.loads(_read(kit/'installation.json'))
    need(installed['Isolated'] is True and installed['Manifest'].lower() == inputs['manifest']
         and Path(installed['UserDir']) == kit/'nxuser', '安装回执与批次不符')
    files = {}
    for line in manifest.decode('utf-8-sig').splitlines():
        digest, name = line.split('  ', 1)
        path = Path(name)
        need(re.fullmatch('[a-f0-9]{64}', digest) and path not in files and not path.anchor
             and '..' not in path.parts and ':' not in name, '清单路径或摘要不唯一')
        files[path] = digest
    sources = plan['config']['automatic_sources']
    for key, parent, suffix in [('tool_library', MAGAZINES[0], '.ms'),
                                ('frame', SOURCE/'CamFrame/FrameTempls', '.csv')]:
        ref = sources[key]
        rel = Path(ref['path']).relative_to(kit)
        need(rel.parent == parent and rel.suffix == suffix and ref['sha256'] == files[rel]
             and plan['workbench_binding']['resources'][key] == ref, '计划和原库路径或摘要不符 '+key)
    need(plan['process_lookup']['tool_library'] == sources['tool_library']
         and plan['process_lookup']['units'] == 'mm', '查表刀库或单位不符')
    for filename in assembly.FILES.values():
        _read(kit/HOLDERS/filename, files[HOLDERS/filename])
    return kit, files


def _key(digest, row):
    return '%s:%d:%d' % (digest, row['index'], row['offset'])


def _shape(r):
    f = r['fields_by_memory_offset']
    return (r['integers_a'][0]['value'], *(f[k]['value'] for k in ('1B0','1D0','268','2B0','2B8')))


def _libraries(kit, files, source, ids):
    """Read each small resource, parse byte-identical copies only once."""
    digest = source['sha256']
    path = Path(source['path'])
    selected = reader.parse_bytes(_read(path, digest), str(path))
    rows = {_key(digest, r): r for r in selected['records'] if _key(digest, r) in ids}
    need(set(rows) == ids and selected['complete_structural_consumption'] is True
         and selected['version_word']['value'] == 9, '原始 V9 刀具索引或偏移无匹配')
    aliases = {uid: [] for uid in ids}
    shapes = Counter()
    seen, count = set(), 0
    for rel, h in files.items():
        if rel.parent not in MAGAZINES or rel.suffix != '.ms':
            continue
        raw = _read(kit/rel, h)
        count += 1
        if h in seen:
            continue
        seen.add(h)
        lib = selected if h == digest else reader.parse_bytes(raw, str(kit/rel))
        need(lib['complete_structural_consumption'] is True, '旁库解析不完整 '+rel.name)
        for r in lib['records']:
            for uid, target in rows.items():
                if _key(h, r) == uid:
                    continue
                if r['name']['value'] == target['name']['value']:
                    aliases[uid].append((rel.name, _key(h, r)))
                if _shape(r) == _shape(target):
                    shapes[uid] += 1
    return rows, dict(files=count, unique=len(seen), aliases=aliases, shapes=shapes,
                      records=len(selected['records']), internal=selected['library_name']['value'])


def nx_reference(directory):
    """Optional local NX ASCII index, informational only. No lookup by register number."""
    root = Path(directory).absolute()
    tool = _read(root/'tool/metric/tool_database.dat')
    mat = _read(root/'feeds_speeds/ascii/tool_materials.dat')
    material = {}
    for line in mat.decode('latin-1').splitlines():
        if line.startswith(('DATA|', '#DATA|')):
            prefix, code, name, _ = line.split('|', 3)
            need(code not in material, '刀材参考代码重复')
            material[code] = (name, prefix)
    columns, index = [], []
    for line in tool.decode('latin-1').splitlines():
        if line.startswith('FORMAT '):
            columns = line.split()[1:]
        elif line.startswith('DATA '):
            cells = [v.strip() for v in line.split('|')[1:]]
            row = dict(zip(columns, cells))
            if (row.get('T'), row.get('ST')) == ('02', '1'):
                need(len(columns) == len(cells), 'NX 公制立铣刀字段不完整')
                # Exclude RAMPANGLE and all cutting data even for like-sized cutters.
                index.append((row['LIBRF'], row['DESCR'], *(float(row[k]) for k in
                              ('DIA', 'COR1', 'HEI', 'FLEN', 'FN'))))
    need(index and material, 'NX 参考目录不完整')
    return dict(material=material, mills=index, tool_sha=sha256(tool).hexdigest(),
                material_sha=sha256(mat).hexdigest())


def _assembly(tool, rec, kit):
    a, p = tool['assembly'], tool['parameters']
    source = a['source_records']
    req = source['request']
    dims = dict(D=rec['d'], FL=rec['fl'], L=rec['length'])
    need(a['ok'] is a['builder_readback_matches'] is a['native_verified'] is True
         and a['native_tool_tag'] == tool['tag'] and a['selected_tool_id'] == rec['tool_id']
         and req['tool_dimensions_mm'] == dims and a['shank_extent_complete'] is True
         and a['shank'] is None and source['shank_source_sha256'] is None
         and a['straight_shank_diameter_mm'] == p['TlShankDiaBuilder']
         and source['records'] == {'gripper': req['gripper_id']}
         and req['holder_offset_mm'] == a['holder']['offset_mm']
         and all(req[k] is None for k in ('extension_id', 'extension_length_mm', 'hilt_id',
                                          'shank_sections', 'shank_start_mm')), '刀具与装配不符')
    result = assembly.prepare_assembly(directory=kit/HOLDERS, **req)
    expected = result['holder_sections']
    observed = a['holder']['sections']
    need(result['plan_sha256'] == a['plan_sha256'] and len(expected) == len(observed) > 0
         and a['holder']['angle_unit'] == 'degrees', '装配摘要或截面数不符')
    deltas, units = [], set()
    for i, (section, profile) in enumerate(zip(observed, expected)):
        fields = ('lower_diameter_mm','length_mm','upper_diameter_mm','corner_radius_mm')
        need(type(section['index']) is int and section['index'] == i and all(finite(section[k])
             and abs(section[k]-profile[k]) <= HOLDER_MM for k in fields)
             and finite(section['native_taper']), '刀柄第 %d 段与原库不符' % i)
        deltas.extend((abs(section[k]-profile[k]),i,k) for k in fields)
        compatible = [u for u,v in (('degrees',profile['taper_degrees']),('radians',profile['uf']['taper']))
                      if math.isclose(section['native_taper'],v,rel_tol=1.e-7,abs_tol=1.e-8)]
        need(compatible and compatible == section['compatible_angle_units'], '刀柄锥角或单位不符')
        if len(compatible) == 1:
            units.add(compatible[0])
    need(units == {a['holder']['angle_unit']}, '刀柄角度单位混用')
    return dict(holder=result['selected']['gripper']['name'], sections=len(expected),
                stickout=req['stickout_mm'], holder_offset=req['holder_offset_mm'],
                stickout_ratio=req['stickout_mm']/rec['d'], plan=a['plan_sha256'],
                default_projection=req['stickout_mm'] == min(dims['L'],dims['FL']+5.),
                largest_delta=max(deltas), persistence=a['persistence_verified'])


def _chain(plan, stages, corner):
    floor, = (e for e in stages['auxiliary'] if e['name'] == corner['after_finish'])
    feature = corner['feature']
    table, = (t for t in plan['process_lookup']['items'] if t['feature_id'] == feature)
    csv_steps = [s for s in stages['csv_frame']['steps'] if s['feature'] == feature and s['retained']]
    need(csv_steps and csv_steps[-1]['name'] == floor['derived_from']
         and table['stages'] == [s['source'] for s in csv_steps]
         and floor['tool'] == csv_steps[-1]['tool'] and floor['feature'] == feature
         and table['kind'] == 'open_pocket', '开放槽、父刀或原表工序不符')
    auto_src = plan['config']['automatic_sources']
    ref = auto_src['frame']
    lines = _read(Path(ref['path']), ref['sha256']).splitlines()
    need(all(table['source'][k] == v for k,v in ref.items())
         and plan['automatic_strategy_matches'][feature]['selected_block_id']
         == '%s:%d' % (ref['sha256'],table['source']['line']), '实际工艺块不符')
    mills = b.corner.p4.mills(auto_src['tool_library'])
    lookup = {}
    for s in csv_steps:
        src = s['source']
        line = src['line']
        need(type(line) is int and 1 <= line <= len(lines), '原表行号越界')
        raw = lines[line-1]
        cells, = csv.reader([raw.decode('gb18030')], strict=True)
        need(sha256(raw).hexdigest() == src['row_sha256'] and ref['sha256'] == src['csv_sha256']
             and len(cells) == len(V6_FIELDS) and dict(zip(V6_FIELDS,cells)) == src['parameter_source']
             and src['parameter_source']['template'] == src['template']
             and src['parameter_source']['tool_name'] == src['tool']
             and src['unique_tool'] is True, 'CSV 刀具行或参数不符 '+s['name'])
        selected, = (m for m in mills if m['name'] == src['tool'])
        need(selected['selected_id'] == s['tool'], '换用同名或非原库刀具 '+s['name'])
        lookup[src['tool']] = selected
    replay = b.corner.select(plan, table, lookup)
    need(replay and replay['tool']['selected_id'] == corner['tool']
         and replay['radius'] == corner['radius_mm'] and replay['floor'] in corner['face_tags']
         and set(replay['corners']) == set(corner['corner_tags']), '清角选刀或目标面未复现')
    return [*csv_steps, floor, corner], {m['selected_id']:m for m in [*lookup.values(),replay['tool']]}


def _binding(rec, tool, raw, chosen, kit):
    p = tool['parameters']
    meta = auto.native_mill_metadata(chosen)
    label = raw['strings_a'][1]['value']
    need(chosen['selected_id'] == tool['source_id'] == rec['tool_id']
         and raw['name']['value'] == chosen['name'] == rec['source_name'] == tool['source_name']
         and chosen['sourcekind'] == rec['kind'] == 'flat' and rec['radius'] == 0
         and _shape(raw) == (101,rec['d'],rec['radius'],rec['length'],rec['fl'],rec['flutes'])
         and meta == tool['source_metadata'] and meta['flute_count'] == rec['flutes']
         and meta['shank_diameter_mm'] == p['TlShankDiaBuilder']
         and type(rec['flutes']) is int and rec['flutes'] > 0
         and all(finite(rec[k]) and rec[k] > 0 for k in ('length','fl','d')), '刀具原文、族或刀柄映射不符')
    assembly_info = _assembly(tool, rec, kit)
    f = raw['fields_by_memory_offset']
    return dict(id=rec['tool_id'], name=rec['source_name'], kind=rec['kind'], index=raw['index'],
                record_offset=raw['offset'], label=label, geometry=_shape(raw)[1:],
                number=p['TlNumberBuilder'], adjust=p['TlAdjRegBuilder'], tag=tool['tag'],
                shank=f['1B8']['value'], shank_model=meta['shank_diameter_mm'],
                shank_policy=meta['shank_policy'], field318=f['318']['value'], **assembly_info)


def _tag(native, key):
    # UF_PARAM_TYPE_TAG (uf_param.h). An inherited object tag is not a material name.
    row = native.get(key)
    if row is None or row.get('value') in (None,0):
        return None
    need(row['type'] == 9 and type(row['value']) is int and row['value'] > 0
         and type(row['inherited']) is bool, 'UF%d 材料引用类型或值不符' % key)
    return row['value'], row['inherited']


def _operation(step, row, plan, block):
    rec = row['record']
    native = {n['id']:n for n in row['native']}
    b.trace._rates(row)
    if 'after_finish' in step:
        label = b.trace._corner_source(plan['config'], step, row)
    else:
        source = step.get('source')
        label = ('CSV#%d %s' % (source['line'],source['template']) if source
                 else '派生自 '+step['derived_from'])
        for key, field in [('spindle_rpm','rpm'), ('cut_feed','feed')]:
            written = key in step['writes']
            v = step['writes' if written else 'prior'][key]
            need(v == step['actual'][key] == rec[field], step['name']+' 工序写入或继承不符 '+key)
            if source:
                value = float(source['parameter_source'][key])
                need((value == -1 and not written) or (value > 0 and written and value == v),
                     step['name']+' CSV 转速或进给来源不符')
            label += ' '+field+('写入' if written else '保留')
    fields, assessment = row['ncm']['fields'], row['assessment']
    fz = assessment['derived'].get('fz_mm_tooth')
    need(assessment['production_release'] is False and finite(fz)
         and math.isclose(fz,rec['feed']/rec['rpm']/rec['flutes'],rel_tol=1.e-9,abs_tol=1.e-9),
         '回执名义每齿进给不符 '+step['name'])
    missing = tuple(k for k in ('material','heat_treatment','coolant','process_mode')
                    if not _known(rec.get(k)))
    if not any(finite(rec.get(k)) for k in ('hardness_hrc','hardness_hb')):
        missing += ('hardness',)
    return dict(id=row['id'], uid=step['tool'], label=label, rpm=rec['rpm'], feed=rec['feed'],
                nominal_fz=fz, missing=missing, recommendation=assessment['recommendation'] is not None,
                material=rec.get('material'), part_tag=_tag(native,4000), tool_tag=_tag(native,4001),
                cls_spindle=any(line.startswith('SPINDL/') for line in block.splitlines()),
                open_mode=fields.get('EngageOpenAreaBuilder.EngRetType'),
                open_angle=rec.get('open_ramp_setting'), closed_helix=rec.get('closed_helix_setting'),
                uf_auto_angle=native.get(219,{}).get('value'), stepdown=rec.get('stepdown'),
                stepover=rec.get('stepover'), depth_basis=rec.get('depth_basis',{}).get('source'))


@dataclass(frozen=True)
class ProductSheet:
    """Reviewed primary-source facts, supplied in memory only. No numerical cutting data."""
    manufacturer: str
    model: str
    grade: str
    geometry: tuple  # D, R, overall length, flute length, teeth
    shank_mm: float
    reference: str
    family: str
    linear_ramp: bool | None = None
    helical_ramp: bool | None = None
    end_cutting: bool | None = None
    center_cutting: bool | None = None
    straight_plunge: bool | None = None


ABILITIES = ('linear_ramp','helical_ramp','end_cutting','center_cutting','straight_plunge')


def _known(value):
    return (isinstance(value,str) and value.strip() == value
            and value.upper() not in ('','UNKNOWN','N/A','NONE','TBD','未知','待核','-'))


def _trial_only(asset):
    # Frozen WorkbenchToolFit._test_only excludes catalog and trial rows from real tools.
    return (any(asset.get(k) for k in ('inventory','trial_rates','simulation_only','catalog_code'))
            or str(asset.get('tool','')).strip().upper().startswith(('VIRTUAL:','VENDOR:','CATALOG:'))
            or any(str(asset.get(k,'')).strip().upper().startswith(('XC_TEST_TOOL','XC_TEST_VENDOR'))
                   for k in ('tool','name','source_name'))
            or 'XC_TEST_TOOL' in asset or 'XC_TEST_VENDOR' in asset)


def compare_model(tool, physical=None, sheet=None):
    """Conservative join for independent, already reviewed evidence. No inferred permissions."""
    pending = dict.fromkeys(ABILITIES,'待核')
    reasons = []
    if physical is None:
        reasons.append('缺绑定实物和订货号')
    elif (physical.get('verified') is not True or physical.get('tool_id') != tool['id']
          or any(physical[k] != tool['id'] for k in ('source_id','selected_id') if k in physical)
          or type(physical.get('number')) is not int or physical['number'] != tool['number']
          or _trial_only(physical) or physical.get('units','mm') != 'mm'
          or physical.get('source_name',tool['name']) != tool['name']):
        reasons.append('实物与入选记录或刀号未绑定')
    elif (not all(_known(physical.get(k)) for k in ('manufacturer','model','grade','asset_id','reference'))
          or physical['grade'].casefold() == tool['field318'].casefold()
          or len({s.casefold() for s in (physical['asset_id'],physical['model'],tool['name'],
                                          tool['id'],tool['field318'])}) != 5):
        reasons.append('厂牌、订货号、材质牌号或独立资产标识不足')
    else:
        observed = tuple(physical.get(k) for k in ('d','radius','length','fl','flutes'))
        if (not all(finite(n) for n in observed) or type(observed[-1]) is not int
                or observed != tool['geometry'] or not finite(physical.get('stickout'))
                or physical['stickout'] != tool['stickout'] or physical['stickout'] >= observed[2]
                or not finite(physical.get('shank')) or physical['shank'] != tool['shank_model']):
            reasons.append('实测尺寸、柄径或伸出与模型不符')
    if sheet is None:
        reasons.append('缺精确型号厂家页')
    elif not reasons:
        if (not _known(sheet.reference) or sheet.reference == physical['reference']
                or any(getattr(sheet,k) != physical[k] for k in ('manufacturer','model','grade'))
                or sheet.family != tool['kind'] or sheet.geometry != tool['geometry']
                or not all(finite(n) for n in sheet.geometry) or type(sheet.geometry[-1]) is not int
                or not finite(sheet.shank_mm) or sheet.shank_mm != physical['shank']):
            reasons.append('厂家资料与实物型号、牌号、族或尺寸不符')
        elif any(getattr(sheet,k) is not None and type(getattr(sheet,k)) is not bool for k in ABILITIES):
            reasons.append('厂家能力字段不明确')
        elif ((sheet.straight_plunge is True and (sheet.center_cutting is False or sheet.end_cutting is False))
              or (sheet.center_cutting is True and sheet.end_cutting is False)):
            reasons.append('直插、过中心与底刃证据冲突')
    if not reasons:
        for k in ABILITIES:
            value = getattr(sheet,k)
            if value is not None:
                pending[k] = '厂家列明' if value else '厂家不支持'
        if sheet.straight_plunge is True and (sheet.center_cutting is not True or sheet.end_cutting is not True):
            pending['straight_plunge'] = '待核'
    return dict(issues=reasons, capabilities=pending, angle_limit=None, enabled=False)


def inspect(folder, summary, operation=None, nx_library=None, *, reviewed_assets=None, reviewed_sheets=None):
    """Optional in-memory joins keyed by selected UID, never by order, alias or diameter."""
    folder = Path(folder).absolute()
    root, docs = b._read(folder,summary)
    blocks, checks = b._clsf(root,docs)
    kit, files = _kit(folder,docs)
    plan, st = docs['plan'], docs['stages']
    event, = (e for e in st['auxiliary'] if e.get('after_finish')
              and re.fullmatch(r'REST_CORNER_\d+',e['name']) and (not operation or e['name'] == operation))
    chain, chosen = _chain(plan,st,event)
    need(len({e['name'] for e in chain}) == len(chain)
         and [e['name'] for e in chain] == sorted((e['name'] for e in chain),key=st['operations'].index),
         '同槽工序重复或顺序不符')
    source = plan['process_lookup']['tool_library']
    library, stats = _libraries(kit, files, source, set(chosen))
    nx = nx_reference(nx_library) if nx_library else None
    rows = docs['parameters']['operations']
    before = docs['prepath']
    box, origin = b.entry._blank(plan,plan['analysis']['bounds'])
    need([s['record']['name'] for s in before['items']] == st['operations'], '算前工序不符')
    tools, ops = {}, []
    assets = reviewed_assets or {}
    asset_ids = [assets[uid].get('asset_id') for uid in chosen if uid in assets]
    known = [value.casefold() for value in asset_ids if _known(value)]
    need(len(set(known)) == len(known), '多条入选记录借用同一实物身份')
    for step in chain:
        name, uid = step['name'], step['tool']
        i = st['operations'].index(name)
        row, block = rows[i], blocks[name]
        rec = row['record']
        t, = (v for v in st['tools'] if v['name'] == rec['tool'])
        need(step['retained'] is True and name == rec['name'] and rec['tool_id'] == uid
             and all(rec[k] == v for k,v in before['items'][i]['record'].items())
             and block.splitlines()[0] == name+',TOOL,'+t['name']
             and [s for s in block.splitlines() if s.startswith('TLDATA/')] == [
                 'TLDATA/MILL,%.4f,%.4f,%.4f,0.0000,0.0000' % (rec['d'],rec['radius'],rec['length'])],
             '刀具名称、刀位或算前回读不符 '+name)
        previous = rows[i-1]['record']['tool_id'] if i else None
        if step is event:
            b._replay(root,checks,name,block)
            b.trace._tool_binding(block,rec,t,previous)
            b.ncm.bound_snapshot(name,before['ncm_sha256'],{name:row['ncm']})
        else:
            # CSV solo replay can re-emit LOAD and uses the initial export as "before".
            history._prior(root,docs,blocks,checks,i+1,box,origin,previous)
        if uid not in tools:
            tool = _binding(rec,t,library[uid],chosen[uid],kit)
            tool['review'] = compare_model(tool, assets.get(uid),
                                           (reviewed_sheets or {}).get(uid))
            if nx:
                tool['material_hint'] = nx['material'].get(tool['field318'])
                tool['same_diameter'] = [r for r in nx['mills'] if r[2] == rec['d']]
                tool['same_geometry'] = [r[0] for r in nx['mills'] if r[2:] == tool['geometry']]
            tools[uid] = tool
        need(rec['source_name'] == tools[uid]['name'] and t['tag'] == tools[uid]['tag'],
             '同一入选刀跨道不一致 '+name)
        ops.append(_operation(step,row,plan,block))
    need(all(len({t[k] for t in tools.values()}) == len(tools) for k in ('tag','number')),
         '不同刀具复用相同 tag 或刀号')
    return dict(case=docs['run']['test']['key'], manifest=docs['input']['manifest'],
                feature=event['feature'], corner=event['name'], library=source, stats=stats, nx=nx,
                operations=ops, tools=tools, enabled=False, production_release=False)


def display(data):
    stats = data['stats']
    print('%s %s %s  离线追溯，待核，禁止启用' % (data['case'],data['feature'],data['corner']))
    print('清单',data['manifest'],'\n原刀库',data['library']['path'],data['library']['sha256'])
    print('库内标题 %s，共 %d 条。核对 %d 份文件，%d 份不同内容' %
          (stats['internal'],stats['records'],stats['files'],stats['unique']))
    if data['nx']:
        print('NX 公制刀库及刀材参考摘要', data['nx']['tool_sha'],data['nx']['material_sha'])
    for uid, t in data['tools'].items():
        print('\n%s %s  T%d/ADJUST%d  %s' % (t['name'],t['label'],t['number'],t['adjust'],uid))
        print('D%g R%g 长%g 刃长%g 齿数%d' % t['geometry'],'原柄径 %g，模型 %g' %
              (t['shank'],t['shank_model']), t['shank_policy'])
        print('装配 %s %d段，伸出请求 %g mm (%gD)，偏置 %g，重开核实 %s' %
              (t['holder'],t['sections'],t['stickout'],t['stickout_ratio'],t['holder_offset'],t['persistence']), t['plan'])
        print('最大尺寸差 %.9g mm，截面索引 %d，%s' % t['largest_delta'])
        print('其他同名记录',stats['aliases'][uid],'其他同族同尺寸记录数',stats['shapes'][uid])
        print('字段318',t['field318'],'本机刀材线索',t.get('material_hint'),'未证明实物材质')
        if data['nx']:
            print('NX 公制同径 (编号,说明,D,R,长,刃长,刃数)',t['same_diameter'],
                  '同几何',t['same_geometry'],'均不跨库代入')
        print('型号', '，'.join(t['review']['issues']) or '仅比对所供资料，未核实适用工况')
        print('  '.join('%s %s' % (k,v) for k,v in t['review']['capabilities'].items()))
    for op in data['operations']:
        print('\n%s  %s  UF4005 S%g UF17 F%g  CLS主轴命令 %s' %
              (op['id'],op['label'],op['rpm'],op['feed'],op['cls_spindle']))
        print('工件材料',op['material'] or '未填','UF4000/4001 (tag,继承)',op['part_tag'],op['tool_tag'])
        print('名义 fz %g mm/齿' % op['nominal_fz'],'回执有推荐值',op['recommendation'],'工况缺项',op['missing'])
        print('开区模式/坡角、闭区螺旋角、UF219',op['open_mode'],op['open_angle'],op['closed_helix'],
              op['uf_auto_angle'],'层深/步距设置',op['stepdown'],op['stepover'])
    print('\n模板名与材料 tag 不证明材质。伸出、刀具能力、工况和切入接触待核。')
    print('设置角不代表实走坡角或厂家上限。仅核对证据，不生成刀路。')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch')
    parser.add_argument('summary')
    parser.add_argument('--operation')
    parser.add_argument('--nx-library',help='可选，只读本机 MACH/resource/library 下两份 ASCII 参考表')
    opts = parser.parse_args(argv)
    try:
        display(inspect(opts.batch,opts.summary,opts.operation,opts.nx_library))
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, StopIteration,
            ArithmeticError, csv.Error) as exc:
        print('证据缺失或冲突，停止核对',str(exc),file=sys.stderr)
        return 2
    return 1  # Tool identity / suitability pending. No success or enable path.


if __name__ == '__main__':
    sys.exit(main())
