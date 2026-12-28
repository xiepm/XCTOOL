"""Read-only evidence for saved metric 503 milling trials, with no runtime registration.

The CSV, committed builder, UF parameters and exported centreline have distinct
meanings. None of them supplies a measured mounted tool or material engagement.
Only the two flat-tool, percent-driven modes below are in scope.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import math
from pathlib import Path
import re


BUILDER='VolumeBased25DMillingOperationBuilder'
# NX 2412 CAM_CutPatternBuilder.hxx enum text as serialized by CsvFrame.
# The corresponding UF_PARAM_CUT_METHOD values are a different enumeration.
PATTERNS={'2':('FollowPeriphery',4),'7':('Profile',5)}
DEPTHS=('Levels','RampByDepth','RampByAngle')
FEEDS={10:('Rapid',None),11:('Engage','engage_feed'),12:('Retract','retract_feed'),13:('Approach','approach_feed'),
       14:('Departure','departure_feed'),16:('Traversal','traverse_feed'),17:('Cut','feed'),
       18:('FirstCut',None),19:('Stepover','step_feed')}
UNITS={'1':('PerMinute','mm/min'),'2':('PerRevolution','mm/rev'),
       '3':('Rapid','快速定位'),'4':('CutPercent','切削进给百分比')}


@dataclass(frozen=True)
class Feed:
    key: int
    role: str
    value: float
    unit: str
    inherited: bool


@dataclass(frozen=True)
class FloorEvidence:
    name: str
    line: int
    row_sha256: str
    tool_id: str
    feature: str
    table_sha256: str
    template_sha256: str
    parent_name: str
    registers: tuple[int,int,int]
    rpm: float
    pattern: str
    uf_depth_code: int
    depth_source: str
    depth_setting_mm: float
    percent_tool_flat: float
    inactive_distance_mm: float
    feeds: tuple[Feed,...]
    stored_percentages: tuple[tuple[int,float],...]
    horizontal_z_mm: tuple[Decimal,...]
    # Profile settings are shown only if the existing prepath already binds them.
    profile_settings_mm: tuple[float,float] | None
    # Diagnostics are deliberately not tool cards, CAM snapshots or release decisions.
    @property
    def pending(self):
        missing=['SITE_MOUNT','MATERIAL_ENGAGEMENT','MOTION_FEED_ROLES']
        if self.pattern=='FollowPeriphery':
            missing.extend(('BUILDER_CUT_DEPTHS','EFFECTIVE_STEPDOWN','EFFECTIVE_STEPOVER'))
        if any(f.unit!='PerMinute' for f in self.feeds):missing.append('NON_SCALAR_FEED_MODES')
        return tuple(missing)


def _need(ok,why):
    if not ok:raise ValueError(why)


def _number(x):
    return type(x) in (float,int) and math.isfinite(x)


def _same(a,b,field):
    _need(_number(a) and _number(b) and math.isclose(a,b,rel_tol=1.e-12,abs_tol=1.e-10),field)


def _native(rows):
    values={}
    for witness in rows:
        key=witness['id']
        _need(type(key) is int and key not in values,'UF 标识重复或类型错误')
        values[key]=witness
    return values


def _value(raw,key,kind):
    item=raw.get(key,{})
    value=item.get('value')
    _need(item.get('type')==kind and 'pending' not in item and value is not None,'UF'+str(key)+' 读数缺失')
    if kind==3:_need(type(value) is int,'UF'+str(key)+' 枚举值无效')
    if kind in (6,16):_need(_number(value),'UF'+str(key)+' 数值无效')
    return value


def _feeds(record,raw):
    for key,(role,field) in FEEDS.items():
        pair=_value(raw,key,4)
        item=raw[key]
        _need(item.get('via')=='FeedsBuilder' and type(item.get('inherited')) is bool and
              type(pair) is list and len(pair)==2 and _number(pair[0]) and pair[0]>=0,'进给依据不完整')
        unit=next((code for code,(_,text) in UNITS.items() if pair[1]==text),None)
        _need(unit is not None and (key!=17 or unit=='1' and pair[0]>0),'进给单位待核')
        if field:
            if unit=='1':
                _need(field+'_raw' not in record,'进给标量与原始模式冲突')
                _same(record.get(field),pair[0],'进给标量不符')
            else:
                saved=record.get(field+'_raw')
                _need(field not in record and type(saved) is list and len(saved)==2 and
                      saved[1]==unit,'进给模式冲突')
                _same(saved[0],pair[0],'原始进给值不符')
        # Rapid and CutPercent are modes. Do not derive per-minute rates here.
        yield Feed(key,role,pair[0],UNITS[unit][0],item['inherited'])


def _command(stage,key,inherit):
    fields=stage['source']['parameter_source']
    _need(type(fields[key]) is str and bool(fields[key].strip()),'原行参数缺失')
    value=float(fields[key])
    if value==inherit:
        _need(key not in stage['writes'],'继承参数被改写 '+key)
        value=stage['prior'][key]
    else:
        _same(stage['writes'].get(key),value,'原行写入不符 '+key)
    _same(stage['actual'][key],value,'生效设置不符 '+key)
    return value


def _settings(stage,record,raw):
    actual=stage['actual']
    source=stage['source']
    pattern=actual.get('pattern')
    _need(pattern in PATTERNS and stage['prior'].get('pattern')==pattern and
          _value(raw,300,3)==PATTERNS[pattern][1],'切削模式不一致')
    _need(record.get('stepover_mode')=='3' and _value(raw,270,3)==4 and
          float(source['parameter_source']['stepover'])==-1. and 'stepover' not in stage['writes'],
          '步距驱动不是已核对的原表继承模式')
    variable=raw.get(1690,{})
    mode=variable.get('effective',{})
    passes=_value(raw,275,14)
    _need(variable.get('type')==22 and 'pending' in variable and 'value' not in variable and
          mode.get('via')=='BndStepover' and mode.get('status')=='inactive' and
          mode.get('mode')=='PercentToolFlat' and type(mode.get('driver')) is int and
          mode['driver']==4 and not mode.get('entries') and passes==[6,[0]*6] and
          type(passes[0]) is int and all(type(n) is int for n in passes[1]),'可变步距状态不明')
    pct=_value(raw,273,6)
    _same(pct,mode['fields']['PercentToolFlat'],'百分比步距不一致')
    _need(0<pct<=100,'百分比步距超出此诊断范围')
    inactive=_value(raw,272,16)
    _same(inactive,actual.get('inactive_distance_mm'),'未启用的距离读数不符')
    _same(inactive,stage['prior'].get('inactive_distance_mm'),'缺少模板原始距离')
    _need('stepover' in stage['prior'] and stage['prior']['stepover'] is None,'旧母版未分离失效距离')
    depth=_command(stage,'depth_per_cut',-2.)
    _same(_value(raw,336,16),depth,'UF336 每刀深度设置不符')
    # 7390 is the observed NX 2412 parameter, not a published UF constant.
    code=_value(raw,7390,3)
    _need(raw[7390].get('name')=='Cut Depths Type' and code in (0,1) and depth>0,
          '角度斜坡、零深度或未知切深模式')
    if pattern=='2':
        _need(code==0 and 'stepover' in actual and actual['stepover'] is None and
              all(k not in record for k in ('stepdown','stepover','stepover_percent','profile_depth_mode')) and
              all(k not in actual for k in ('stepover_percent','profile_depth_mode')),
              '跟随周边不能借用轮廓切深或步距')
        profile=None
    else:
        for data in (record,actual):
            _need(type(data.get('profile_depth_mode')) is int and data['profile_depth_mode']==code,
                  '轮廓切深模式不符')
            _same(data.get('stepover_percent'),pct,'轮廓百分比不符')
            _same(data.get('stepover'),record['d']*pct/100.,'轮廓步距不符')
        _same(record.get('stepdown'),depth,'轮廓切深不符')
        profile=(record['stepdown'],record['stepover'])
    return PATTERNS[pattern][0],code,depth,pct,inactive,profile


def read_builder(builder,nx):
    """Optional one-shot supplement. Caller owns an already-open read-only builder.

    No NX imports, builder creation, commit, toolpath requests, save or setters.
    Call in the same operation scope as the UF snapshot. Do not fill old receipts.
    """
    _need(type(builder).__name__==BUILDER,'构建器不符')
    op=builder.GetObject()
    tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
    origin=tuple(op.GetStringUserAttribute(key,-1) for key in
                 ('XC_PROCESS_ID','XC_CSV_LINE','XC_CSV_HASH','XC_CSV_TOOL',
                  'XC_CSV_FEATURE','XC_CSV_TABLE','XC_CSV_TEMPLATE'))
    _need(all(origin) and tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)==origin[3],
          '补采父刀或原表标识不符')
    param=nx.UF.UFSession.GetUFSession().Param
    def integer(tag,key):
        value=param.AskIntValue(tag,key)
        _need(type(value) is int,'补采 UF 枚举无效 '+str(key))
        return value
    regs=tuple(integer(tool.Tag,k) for k in (1038,1040,1041))
    _need(regs==tuple(integer(op.Tag,k) for k in (1038,1040,1041)) and min(regs)>0,'补采工序与父刀 T/H/D 不符')
    def label(value,enum,names):
        found=[key for key in names if value==getattr(enum,key)]
        _need(type(value) not in (bool,float) and len(found)==1,'未知构建器模式')
        return found[0]
    cam=nx.CAM
    pattern=label(builder.CutPattern.CutPattern,cam.CutPatternBuilder.Types,('FollowPeriphery','Profile'))
    depth=label(builder.CutDepths,cam.VolumeBased25DMillingOperationBuilder.CutDepthsType,DEPTHS)
    step=builder.BndStepover
    _need(step.StepoverType==cam.StepoverBuilder.StepoverTypes.PercentToolFlat,'非百分比步距模式')
    value=builder.DepthPerCut.Value
    pct=step.PercentToolFlatBuilder.Value
    _need(_number(pct) and 0<pct<=100 and depth!='RampByAngle' and _number(value) and value>0,
          '深度或步距读数待核')
    _need((pattern,integer(op.Tag,300)) in PATTERNS.values() and integer(op.Tag,270)==4 and
          integer(op.Tag,7390)==DEPTHS.index(depth),'补采 NX 与 UF 模式不符')
    _same(param.AskDoubleValue(op.Tag,336),value,'补采 UF336 不符')
    _same(param.AskDoubleValue(op.Tag,273),pct,'补采 UF273 不符')
    readings=[]
    for key,(role,_) in FEEDS.items():
        feed=getattr(builder.FeedsBuilder,'Feed'+role+'Builder')
        unit=label(feed.Unit,cam.FeedRateUnit,[v[0] for v in UNITS.values()])
        number=feed.Value
        _need(_number(number) and number>=0 and (key!=17 or unit=='PerMinute' and number>0),'进给读数待核')
        readings.append((key,unit,number))
    return origin,tool.Name,regs,pattern,depth,value,pct,tuple(readings)


def compare_builder(evidence,readback):
    """Check active control settings only. This does not establish cut engagement."""
    origin,parent,regs,pattern,mode,depth,pct,feeds=readback
    _need(origin==(evidence.name,str(evidence.line),evidence.row_sha256,evidence.tool_id,
                   evidence.feature,evidence.table_sha256,evidence.template_sha256),'补采原行不符')
    _need(parent==evidence.parent_name and regs==evidence.registers,'补采父刀或寄存器不符')
    _need(evidence.pattern==pattern and DEPTHS[evidence.uf_depth_code]==mode,'补采模式与回执不符')
    _same(depth,evidence.depth_setting_mm,'补采切深设置不符')
    _same(pct,evidence.percent_tool_flat,'补采步距设置不符')
    for feed,(key,unit,value) in zip(evidence.feeds,feeds,strict=True):
        _need(feed.key==key and feed.unit==unit,'补采进给模式不符')
        _same(feed.value,value,'补采进给数值不符')


def _small(path,digest,limit):
    _need(path.is_file() and path.stat().st_size<=limit,'文件缺失或超过小回执限制 '+path.name)
    with path.open('rb') as handle:
        raw=handle.read(limit+1)
    _need(len(raw)<=limit and sha256(raw).hexdigest()==digest,'文件摘要不符 '+path.name)
    return raw


def _keys(pairs):
    obj={}
    for key,value in pairs:
        _need(key not in obj,'回执键重复 '+key)
        obj[key]=value
    return obj


def _reject(value):
    raise ValueError('非有限回执数值 '+value)


def _horizontal_z(data,stage,record,tool):
    """Observe horizontal linear centreline segments. Ignore paint as a role classifier.

    This narrow reader accepts only a metric, +Z, single-tool CLSF with no
    compensation or arcs. Never infer chip engagement, first cut or stepovers.
    """
    lines=data.decode('ascii').splitlines()
    header='TOOL PATH/'+stage['name']+',TOOL,'+record['tool']
    p=tool['parameters']
    load='LOAD/TOOL,%d,ADJUST,%d'%(p['TlNumberBuilder'],p['TlAdjRegBuilder'])
    _need(lines and lines[0]==header and lines[-1]=='END-OF-PATH' and lines.count(load)==1,
          '刀位标识或刀号不符')
    def numbers(line):
        try:values=tuple(Decimal(v) for v in line.split('/',1)[1].split(','))
        except InvalidOperation as exc:raise ValueError('刀位数值格式不符') from exc
        _need(all(v.is_finite() for v in values),'刀位数值无效')
        return values
    _need(lines[1].startswith('TLDATA/MILL,') and lines[2].startswith('MSYS/'),'刀位缺少铣刀或坐标系')
    dims=numbers(lines[1].replace('MILL,',''))
    _need(len(dims)==5 and dims[3:]==(0,0),'刀位刀具类型不符')
    for x,key in zip(dims[:3],('d','radius','length'),strict=True):
        _same(float(x),record[key],'刀位刀具尺寸不符')
    origin=tuple(Decimal(str(v)) for v in stage['mcs_origin'])
    _need(len(origin)==3 and numbers(lines[2])==origin+(1,0,0,0,1,0),'刀位坐标系非单一正 Z')
    prior=None
    levels=[]
    loaded=rapid=fed=False
    count=0
    for line in lines[3:-1]:
        if line==load:
            _need(not loaded and prior is None,'重复装刀')
            loaded=True
        elif line=='RAPID':
            _need(loaded and not rapid,'快移顺序不符')
            rapid=True
        elif line.startswith('FEDRAT/MMPM,'):
            _need(loaded and not rapid,'进给顺序不符')
            rate,=numbers(line.replace('MMPM,',''))
            _same(float(rate),record['feed'],'刀位进给与单一每分钟设置不符')
            fed=True
        elif line.startswith('GOTO/'):
            point=numbers(line)
            _need(loaded and (fed or rapid) and len(point) in (3,6) and
                  (len(point)==3 or point[3:]==(0,0,1)),'无进给依据或非正 Z 刀位')
            if (not rapid and prior and point[2]==prior[2] and point[:2]!=prior[:2]
                    and (not levels or levels[-1]!=point[2])):
                levels.append(point[2])
            prior=point
            count+=1
            rapid=False
        elif line!='$$ centerline data' and not line.startswith('PAINT/'):
            raise ValueError('存在未支持的刀位命令')
    _need(not rapid and levels and count==stage['full']['motions'],'刀位数量或末段不符')
    return tuple(levels)


def _tool_record(stage,record,tools,lib,raw):
    uid=stage['tool']
    _need(uid==record['tool_id'] and not uid.startswith(('virtual:','catalog:')),'试算来源或刀具不符')
    spec=lib.read_source(uid)
    matches=[t for t in tools if t['source_id']==uid or t['name']==record['tool']]
    _need(len(matches)==1,'未唯一绑定刀具来源')
    tool=matches[0]
    _need(tool['name']==record['tool']==_value(raw,5600,21) and raw[5600].get('via')=='MachineTool'
          and tool['source_id']==spec['selected_id']==uid and not spec.get('reasons')
          and tool['source_name']==record['source_name']==spec['name']==stage['source']['tool']
          and spec['sourcekind']==record['kind']=='flat','刀具来源或类型不符')
    params=tool['parameters']
    for field,dim,param,key in (('d','D','TlDiameterBuilder',1000),('length','L','TlHeightBuilder',1001),
            ('fl','FL','TlFluteLnBuilder',1002),('radius','R','TlCor1RadBuilder',1005)):
        for value in (params[param],spec['dimensions_mm'][dim],_value(raw,key,16)):
            _same(value,record[field],'刀具尺寸不一致 '+field)
    _need(record['d']>0 and record['radius']==0 and
          all(_value(raw,key,kind)==0 for key,kind in ((1003,6),(1004,6),(1008,16))),
          '非直刃平刀')
    for param,key in (('TlNumberBuilder',1038),('TlAdjRegBuilder',1040),('TlNumFlutesBuilder',1017)):
        _need(type(params[param]) is int and params[param]==_value(raw,key,3)>0,'刀号、调整号或刃数不符')
    _need(type(record['flutes']) is int and
          spec['fields']['2B8']['value']==record['flutes']==params['TlNumFlutesBuilder'],'刃数来源不符')
    return tool


def _diagnose(stage,before,after,tools,lib,root):
    name=stage['name']
    source=stage['source']
    record=after['record']
    # A blank material may be absent from prepath. Nothing else may disappear or change.
    def normalized(row):
        return json.dumps({k:v for k,v in row.items() if not (k=='material' and v=='')},
                          allow_nan=False,sort_keys=True)
    _need(record['name']==name==after['id']==before['name'] and normalized(record)==normalized(before)
          and after['unresolved']==[],'算前与生成后参数或工序不一致')
    _need(stage['retained'] is True and not stage.get('rolled_back') and not stage.get('error') and
          source['nx_builder']==stage['builder']==stage['native_builder']==record['builder']==BUILDER
          and record['subtype']==source['subtype'] and source['process_type']=='503' and
          source['parameter_source']['area_face_type']=='3','非已保留 503 底面工序')
    raw=_native(after['native'])
    tool=_tool_record(stage,record,tools,lib,raw)
    _need(_value(raw,4013,3)==1 and _value(raw,4008,3)==0 and _value(raw,4005,6)>0,'未启用固定转速')
    _same(_value(raw,4005,6),record['rpm'],'主轴读数冲突')
    for value,key,inherit in (('rpm','spindle_rpm',-1.),('feed','cut_feed',-1.),
                              ('wall_stock','side_stock',-200.),('floor_stock','floor_stock',-200.)):
        _same(_command(stage,key,inherit),record[value],'原行设置不符 '+key)
    pattern,code,depth,pct,inactive,profile=_settings(stage,record,raw)
    feeds=tuple(_feeds(record,raw))
    # Scalar percentage parameters are separate records. They cannot replace
    # the effective Feed*Builder value/unit pairs or prove a motion role.
    stored=tuple((k,_value(raw,k,6)) for k in (4006,4007,4016,4017,4018,4020) if k in raw)
    regs=tuple(_value(raw,k,3) for k in (1038,1040,1041))
    _need(min(regs)>0,'未核实试算工序 T/H/D')
    levels=()
    if pattern=='FollowPeriphery':
        full=stage['full']
        _need(full['source']==name and full['source_sha256']==stage['clsf_sha256']
              and full['production_release'] is False and full['parents'][2]==record['tool']
              and full['matched'] is True,'单道刀位来源冲突')
        levels=_horizontal_z(_small(root/(name+'.cls'),stage['clsf_sha256'],131072),stage,record,tool)
    return FloorEvidence(name,source['line'],source['row_sha256'],stage['tool'],stage['feature'],
                         source['csv_sha256'],source['native_sha256'],record['tool'],regs,record['rpm'],pattern,code,
                         'written' if 'depth_per_cut' in stage['writes'] else 'inherited',
                         depth,pct,inactive,feeds,stored,levels,profile)


def inspect_trial(folder,current_sha256,plan_sha256,names):
    """Diagnose explicitly selected original rows in one caller-pinned trial.

    No report discovery, NX import, evidence mutation or production entry.
    Refuse incomplete, mixed and legacy snapshots instead of supplying defaults.
    """
    import WorkbenchCsv as csv
    import WorkbenchCsvTools as catalog
    import WorkbenchMatch as match
    root=Path(folder)
    names=tuple(names)
    _need(names and len(names)==len(set(names)) and all(re.fullmatch(r'CV_[0-9]+_[0-9]+',n) for n in names),
          '需明确无重复的原表工序')
    def read(name,digest,cap):
        return json.loads(_small(root/(name+'.json'),digest,cap),object_pairs_hook=_keys,parse_constant=_reject)
    try:
        current=read('current',current_sha256,65536)
        plan=read('plan',plan_sha256,524288)
        stages=read('stages',current['stages_sha256'],262144)
        pre=read('prepath',current['prepath_sha256'],131072)
        params=read('parameters',current['parameters_sha256'],1048576)
        frame=stages['csv_frame']
        _need(all(q['production_release'] is False for q in (current,stages,frame,params,pre)) and
              current['status']=='review' and pre['simulation_only'] is True and pre['allowed'] is True
              and pre['errors']==[] and not frame.get('failures') and not stages.get('rolled_back')
              and stages['prepath_sha256']==current['prepath_sha256'],'需一致、完整且隔离的试算回执')
        all_names=current['operations']
        _need(len(all_names)==len(set(all_names)) and all_names==stages['operations']==
              [r['record']['name'] for r in pre['items']]==[q['id'] for q in params['operations']] and
              set(names)<=set(all_names) and frame['planned']==len(frame['steps']),'工序集合或顺序不符')
        lookup=plan['process_lookup']
        refs=plan['workbench_binding']['resources']
        _need(current['part_tag']==plan['analysis']['part_tag'] and
              lookup['units']==plan['analysis']['units']=='mm' and lookup['tool_library']==refs['tool_library']
              and refs==plan['config']['automatic_sources'],'工件、单位或资源已变化')
        ref=refs['frame']
        path=Path(ref['path'])
        _need(path.suffix.lower()=='.csv' and Path(refs['tool_library']['path']).suffix.lower()=='.ms',
              '需原表及原刀库')
        data=_small(path,ref['sha256'],2097152)
        _small(Path(refs['tool_library']['path']),refs['tool_library']['sha256'],2097152)
        rows=csv.validate_rows(dict(ref,name=path.stem),match.source_table('frame',ref),data)
        db=csv.native_map()
        lib=catalog.Library(refs['tool_library'])
        evidence=[]
        for name in names:
            event,=[e for e in frame['steps'] if e['name']==name]
            item,=[r for r in lookup['items'] if r['feature_id']==event['feature']]
            src=event['source']
            line=src['line']
            original=rows[line]
            key=csv.native_key(original)
            expected=db[key]
            _need(item['state']=='csv' and item['source']['sha256']==src['csv_sha256']==ref['sha256']
                  and item['source']['path']==ref['path'] and original['source']['block_line']==item['source']['line']
                  and type(line) is int and item['base_lines'].count(line)==1
                  and [q for q in item['stages'] if q['line']==line]==[src]
                  and original['source']['row_sha256']==src['row_sha256']
                  and original['fields']==src['parameter_source'] and original['fields']['tool_name']==src['tool']
                  and src['nx_subtype'] is True and src['unique_tool'] is True
                  and key==(src['template'],src['subtype']) and expected['builder']==src['nx_builder']
                  and expected['sha256']==src['native_sha256'],'原表或母版不符 '+name)
            _need(event['mcs_origin']==plan['config']['mcs_origin'] and event['actual']['part']==[plan['analysis']['body_tag']]
                  and event['actual']['area']==event['geom_tags']==item['dimensions']['seed_face_tags']
                  and len(event['geom_tags'])==1 and event['actual']['auto_wall'] is True
                  and event['actual']['walls_only'] is False,'底面或装夹不符 '+name)
            i=all_names.index(name)
            evidence.append(_diagnose(event,pre['items'][i]['record'],params['operations'][i],
                                      stages['tools'],lib,root))
        return tuple(evidence)
    except (AttributeError,IndexError,KeyError,TypeError,OverflowError) as exc:
        raise ValueError('缺少完整的工序、母版或独立读数 '+str(exc)) from exc


def main(argv=None):
    import argparse
    parser=argparse.ArgumentParser(description='只读核对 503 工序设置和刀位，仅供试算，不放行生产')
    parser.add_argument('folder',type=Path)
    parser.add_argument('--current-sha256',required=True)
    parser.add_argument('--plan-sha256',required=True)
    parser.add_argument('operations',nargs='+')
    args=parser.parse_args(argv)
    try:
        evidence=inspect_trial(args.folder,args.current_sha256,args.plan_sha256,args.operations)
    except (OSError,ValueError) as exc:
        parser.error(str(exc))
    print('仅供试算，实物装配、逐段进给和材料切除量均未放行')
    for e in evidence:
        print(f'{e.name} 行 {e.line}  {e.pattern}  {e.parent_name}  T/H/D {e.registers}  {e.tool_id}')
        print(f'  UF7390={e.uf_depth_code}  每刀深度设置 {e.depth_setting_mm:g} mm ({e.depth_source})'
              f'  百分比步距 {e.percent_tool_flat:g}%  非活动距离 {e.inactive_distance_mm:g} mm')
        if e.horizontal_z_mm:
            print('  水平直线刀位 Z (mm)  '+', '.join(map(str,e.horizontal_z_mm)))
        print(f'  {e.rpm:g} rpm  '+'  '.join(f'{f.role} {f.value:g} {f.unit}' for f in e.feeds))
        print('  原生独立百分比存储  '+'  '.join(f'UF{k}={v:g}' for k,v in e.stored_percentages))
        print('  Rapid 字段值不代表机床快移速度，百分比项未换算')
        print('  待核  '+'  '.join(e.pending))
    # Same convention as the read-only motion audit. Evidence still needs
    # review (1). argparse.error above reports invalid inputs (2).
    return 1


if __name__=='__main__':
    import sys
    root=Path(__file__).resolve().parents[1]
    sys.path[:0]=[str(root/p) for p in ('runtime/xc','runtime/p08','runtime/xc/validation')]
    raise SystemExit(main())
