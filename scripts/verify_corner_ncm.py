"""B08 corner entry provenance. Read archived evidence and local headers only.

Geometry, configured feed inputs, observed motion names and actual parameter
ownership are different questions. No edit, generation or release path.
"""
import argparse
import ast
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re
import sys

if __name__=='__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

import verify_corner_scope as scope

v, b, need = scope.links, scope.b, scope.need
ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT/'kits/B08'
NX = Path('D:/Program Files/Siemens/NX2412')
MANIFEST = 'cf1f4e5c968cdd8a96d416d1c433bb8c13dab38353c8be5d77ee3dd24ef851a7'
SDK = 'b500910bbd0d55de82e76c6a366d82b9b1bd39d990893dead9ea6146f6e66070'
DEFS = ('CavityMillingBuilder PlanarOperationBuilder MillOperationBuilder FeedsBuilder '
        'InheritableFeedBuilder InheritableBuilder FeedsOptimizationData NcmPlanarBuilder '
        'NcmPlanarEngRetBuilder NcmSubopBuilder BaseBuilder NcmTransfer PathData '
        'PathLinearMotion PathCircularMotion uf_param.h uf_param_indices.h clsf.def clsf.tcl').split()
NCM = ('NcmPlanarBuilder','NcmPlanarEngRetBuilder','NcmSubopBuilder','BaseBuilder','NcmTransfer')
# Each enum is local to its declaring class. Identical integer values are not aliases.
FIELDS = {
    'Root.InitialType':('NcmPlanarBuilder','InitialTypes'),
    'Root.TransferWithinLevelsType':('NcmPlanarBuilder','TransferWithinLevelsTypes'),
    'Root.TransferWithinLevelsWith':('NcmPlanarBuilder','TransferWithinLevelsWiths'),
    'Root.TransferBetweenLevelsType':('NcmPlanarBuilder','TransferBetweenLevelsTypes'),
    'TransferBetweenRegionsBuilder.Type':('NcmTransfer','TransferTypes'),
    'EngageInitialOpenBuilder.EngRetType':('NcmPlanarEngRetBuilder','EngRetTypes'),
    'EngageOpenAreaBuilder.EngRetType':('NcmPlanarEngRetBuilder','EngRetTypes'),
    'EngageOpenAreaBuilder.HeightFrom':('NcmPlanarEngRetBuilder','MeasureHeightFrom'),
    'EngageClosedAreaBuilder.EngRetType':('NcmPlanarEngRetBuilder','EngRetTypes'),
}
LEVEL = 'Root.TransferBetweenLevelsSafeDistanceBuilder'
DISTANCES = ('Root.InitialSafeDistanceBuilder','Root.FinalSafeDistanceBuilder',
             'Root.TransferWithinLevelsSafeDistanceBuilder','TransferBetweenRegionsBuilder.SafeDistanceBuilder',
             'Root.TransferWithinLevelsHeightBuilder','EngageOpenAreaBuilder.HeightBuilder',LEVEL)
SHARED = '上游配置同时写入接近与切入'
BORROWED = '使用父节点参数或继承状态冲突'
NO_OWNER = '未证两槽均由本工序定义'
EXTRA = '接近类别还出现在其他动作'
PEERS = '多个段使用接近类别'
DANGER = '接近类别覆盖非完整盒外运动'
MISSING = '全工序仍有缺失或未核实的进给事件'
SAME = '接近与切入仍共享刀位指令'
NO_LINK = '层间安全距离无回读，不从其他距离补值'


def _bytes(path, expected=None):
    need(path.is_absolute() and path.resolve(strict=True)==path and path.is_file()
         and path.stat().st_nlink==1 and 0<path.stat().st_size<=1_000_000,
         '只读依赖缺失、链接或超限 '+path.name)
    data = path.read_bytes()
    need(len(data)<=1_000_000 and (expected is None or sha256(data).hexdigest()==expected),
         '只读依赖变化 '+path.name)
    return data


def feed_keys(source):
    """Only accept named Builder=c["key"] entries in the actual _feeds return."""
    funcs = [f for f in ast.parse(source).body if isinstance(f,ast.FunctionDef) and f.name=='_feeds']
    need(len(funcs)==1 and len(funcs[0].body)==1 and isinstance(funcs[0].body[0],ast.Return),
         '没有唯一的直接进给映射')
    expr = funcs[0].body[0].value
    need(isinstance(expr,ast.Call) and isinstance(expr.func,ast.Name) and expr.func.id=='dict'
         and not expr.args,'进给字典不是显式映射')
    result = {}
    for item in expr.keywords:
        node = item.value
        need(item.arg and item.arg not in result and isinstance(node,ast.Subscript)
             and isinstance(node.value,ast.Name) and node.value.id=='c'
             and isinstance(node.slice,ast.Constant) and isinstance(node.slice.value,str)
             and node.slice.value.strip(),'进给配置缺项、重复或有动态运算')
        result[item.arg]=node.slice.value
    need({'FeedEngageBuilder','FeedApproachBuilder','FeedCutBuilder'}<=result.keys(),'缺工序进给槽')
    return result


def frozen_sources(req):
    """No code in the archived kit is imported or executed."""
    need(req['manifest']==MANIFEST and Path(req['argv'][3])==KIT,'批次不是冻结 B08')
    manifest = dict(reversed(line.split('  ',1)) for line in
                    _bytes(KIT/'payload.sha256',MANIFEST).decode('utf8').splitlines())
    # R14 reuses this local helper. Bind its source to the actual frozen writer.
    import WorkbenchSlotCorner
    _bytes(Path(WorkbenchSlotCorner.__file__).absolute(),manifest['src/WorkbenchSlotCorner.py'])
    names = ('src/WorkbenchSlotCorner.py','src/WorkbenchP4.py','src/WorkbenchFeedDrive.py',
             'runtime/xc/complex_cam.py','runtime/xc/auto_cam.py')
    for name in names:
        target = KIT/'dist/v0523'/Path(name).name if name.startswith('src/') else KIT/name
        raw = _bytes(target,manifest[name])
        if name.endswith('/complex_cam.py'):
            mapping=feed_keys(raw.decode('utf-8-sig'))
    return mapping


def clean(text):
    return re.sub(r'/\*.*?\*/|//[^\n]*',' ',text,flags=re.S)


def decode_enum(text, name, value):
    """Parse only the uncomplicated unscoped enums used in the checked headers."""
    blocks = re.findall(r'\benum\s+'+re.escape(name)+r'\s*\{([^{}]+)\}',clean(text))
    need(type(value) is int and len(blocks)==1,'枚举定义或读值不唯一 '+name)
    seq, index = {}, 0
    for stmt in blocks[0].strip().rstrip(',').split(','):
        m = re.fullmatch(re.escape(name)+r'(\w+)(?:\s*=\s*(\d+))?',stmt.strip())
        need(m,'不支持的枚举表达式 '+name)
        if m[2] is not None:
            index = int(m[2])
        need(index not in seq and m[1] not in seq.values(),'枚举成员重复 '+name)
        seq[index]=m[1]
        index+=1
    need(value in seq,'枚举值未定义 '+name)
    return seq[value]


def _member(text,name):
    return bool(re.search(r'\bpublic:\s+[^;{}\n]*\b'+re.escape(name)+r'\s*\(',clean(text)))


def template_profile(tcl,definition,observer):
    """Inspect the pinned Tcl call sites as text. Do not run the template.

    The two circular calls are a conditional conflict, not observed MOM data.
    A plain decoding of the feed address is not an event-role observation.
    """
    def calls(name,*ordered):
        bodies = re.findall(r'(?ms)^proc\s+'+name+r'\s+\{\}\s*\{(.*?)^\}',tcl)
        need(len(bodies)==1,'无法定位标准模板函数 '+name)
        body = re.sub(r'(?m)^\s*#.*$','',bodies[0])
        tail=body
        for part in ordered:
            need(part in tail,'标准模板分支变化 '+name)
            tail=tail.split(part,1)[1]
        return len(re.findall(r'(?m)^\s*FEDRAT_output\s*$',body))
    circular=calls('MOM_circular_move','if {$mom_motion_type != "RAPID"}',
                   'FEDRAT_output','MOM_do_template circle','GOTO_output')
    endpoint=calls('GOTO_output','if {$output_goto == 1}','if {$mom_motion_type == "FROM"}',
                   'FEDRAT_output','MOM_do_template goto')
    linear=calls('MOM_linear_move','GOTO_output')
    rapid=calls('MOM_rapid_move','GOTO_output')
    calls('FEDRAT_output','mom_programmed_feed_rate == 0','MOM_do_template rapid',
          'MOM_do_template CHK_feed CREATE','MOM_force once FeedMode Feed','MOM_do_template feed')
    need(re.search(r'(?s)rename FEDRAT_output XC10_original_fedrat\s+proc FEDRAT_output \{\} \{'
                   r'.*?MOM_output_literal \[join \$xc10_fields " "\]\s+XC10_original_fedrat',observer),
         'R8 标记位置未证')
    need(re.search(r'BLOCK_TEMPLATE CHK_feed\s*\{\s*FeedMode\[\$mom_feed_rate_mode\]\\opt\s+'
                   r'Feed\[\$mom_programmed_feed_rate\]\\opt\s*\}',definition)
         and re.search(r'BLOCK_TEMPLATE feed\s*\{\s*Feedrate\[\$FEDRAT_string\]\\opt\s*\}',definition)
         and re.search(r'(?m)^FORMAT\s+Real\s+"%-\.4f"',definition),'进给模板或精度不符')
    for word in ('Feed','FeedMode','Feedrate'):
        need(re.search(r'ADDRESS\s+'+word+r'\s*\{[^{}]*\bFORCE\s+off\s*\}',definition),
             '标准进给地址不再是可选输出 '+word)
    return dict(linear_calls=linear+endpoint,rapid_calls=rapid+endpoint,
                arc_calls=circular+endpoint,endpoint_calls=endpoint)


def sdk():
    files = {}
    for key in DEFS:
        path = (NX/'UGOPEN/NXOpen'/('CAM_'+key+'.hxx') if '.' not in key else
                NX/('UGOPEN' if key.endswith('.h') else 'MACH/resource/tool_path')/key)
        files[key] = _bytes(path)
    need(b.ncm.digest({k:sha256(x).hexdigest() for k,x in files.items()})==SDK,'本机 SDK 或 CLS 模板变化')
    # ASCII identifiers only. Do not interpret non-ASCII comments.
    texts = {k:x.decode('latin1') for k,x in files.items()}
    for name,parent in (('CavityMillingBuilder','PlanarOperationBuilder'),
                        ('PlanarOperationBuilder','MillOperationBuilder'),
                        ('NcmPlanarBuilder','NcmSubopBuilder'),('NcmSubopBuilder','BaseBuilder'),
                        ('PathCircularMotion','PathLinearMotion')):
        need(re.search(r'\b'+name+r'\s*:\s*public\s+NXOpen::CAM::'+parent+r'\b',clean(texts[name])),
             '构建器继承链变化 '+name)
    for key,methods in {
        'PlanarOperationBuilder':('NonCuttingBuilder',),'MillOperationBuilder':('FeedsBuilder',),
        'FeedsBuilder':('FeedApproachBuilder','FeedEngageBuilder','OptimizeFeedRateWhenGenerating'),
        'FeedsOptimizationData':('OptimizeNonCuttingFeedRate',),
        'InheritableFeedBuilder':('Value','Unit'),'InheritableBuilder':('InheritanceStatus',),
        'PathLinearMotion':('MotionType','GetFeedrate','IsCustomFeedrate')
    }.items():
        need(all(_member(texts[key],method) for method in methods),'缺 SDK 只读接口 '+key)
    for k in NCM:
        need(not re.search(r'\bpublic:\s+[^;{}\n]*[Ff]eed\w*\s*\(',clean(texts[k])),
             '检测到需重新审核的 NCM 进给接口 '+k)
    for key,idx in [('FEED_APPROACH',13),('FEED_ENGAGE',11),('TRANSFER_METHOD',304),
                    ('ENGAGE_FEED_PERCENT',4006),('APPROACH_FEED_PERCENT',4016),
                    ('FEED_MAX_APPROACH_LEN_FLAG',2708)]:
        need(re.findall(r'(?m)^#define\s+UF_PARAM_'+key+r'\s+(\d+)\b',texts['uf_param_indices.h'])
             ==[str(idx)],'UF 索引不符 '+key)
    need(all('UF_PARAM_'+key in texts['uf_param.h'] for key in ('ask_param_definer','is_inherited'))
         and all('CamPathMotionType'+key in texts['PathData'] for key in ('Approach','Engage')),
         '缺原生类别或参数归属接口')
    return texts


def readback(docs, name, headers, mapping):
    """Join the prepath NCM digest to the native receipt before decoding any setting."""
    from WorkbenchSlotCorner import parameters
    pre = docs['prepath']
    row, = (x for x in docs['parameters']['operations'] if x['id']==name)
    early, = (x['record'] for x in pre['items'] if x['record']['name']==name)
    aux, = (x for x in docs['stages']['auxiliary'] if x['name']==name)
    rec, ncm = row['record'], row['ncm']
    need(pre['allowed'] is True and pre['simulation_only'] is True and pre['production_release'] is False
         and pre['errors']==[] and rec['name']==name and row['unresolved']==[]
         and all(early[k]==rec[k] for k in ('builder','tool_id','d','rpm','feed','engage_feed','approach_feed'))
         and rec['builder']==aux['native_builder']=='CavityMillingBuilder'
         and aux['retained'] is True and rec['tool_id']==aux['tool'],'算前与实际身份或参数不符')
    need(ncm['via']=='NcmPlanarBuilder' and ncm['unread']==[]
         and b.ncm.digest(ncm)==pre['ncm_sha256'][name], 'NCM 来源或摘要不符')
    fields = ncm['fields']
    need(not any('feed' in k.lower() for k in fields),'发现额外 NCM 进给字段')
    decoded = {key:decode_enum(headers[header],enum,fields[key]) for key,(header,enum) in FIELDS.items()}
    distances = {k:b.ncm._distance(fields[k],rec['d']) if fields[k] is not None else None
                 for k in DISTANCES}
    native = {n['id']:n for n in row['native']}
    need(len(native)==len(row['native']) and all(type(k) is int for k in native),'UF 索引重复或无效')
    # A similarly named UF flag appears in the header, but is not a
    # demonstrated cavity-mill control. Do not infer a default in its absence.
    need(2708 not in native,'检测到新的 UF2708 接近长度标志，需独立核对适用范围')
    raw = {}
    for k,kind in ((201,3),(304,3),(259,16),(4006,6),(4016,6),(7200,3),(7207,3),(19800,3)):
        item = native[k]
        value = item['value']
        need(item['type']==kind and type(item['inherited']) is bool and
             (type(value) is int if kind==3 else v.finite(value)),'缺有效 UF 回读 '+str(k))
        raw[k]=value
    need(raw[304]==1 and raw[201]==0,'区域转移或圆弧补偿模式已变')
    cfg = docs['plan']['config']
    trial = dict(tool={'dimensions_mm':{'D':rec['d']}},radius=aux['radius_mm'])
    local = parameters(cfg,trial)
    slots = (11,12,13,14,17,18,19)
    roots = {slot:mapping['Feed'+v.SLOTS[slot]+'Builder'] for slot in slots}
    recorded = {11:'engage_feed',12:'retract_feed',13:'approach_feed',14:'departure_feed',
                17:'feed',18:'feed',19:'step_feed'}
    rates = {}
    for slot,source in roots.items():
        item = native[slot]
        value = local[source]
        need(type(item['inherited']) is bool and item['via']=='FeedsBuilder' and item['type']==4
             and v.finite(value) and value>0 and item['value']==[value,'mm/min'] and
             value==rec[recorded[slot]],
             '上游与 UF 槽或记录不符 '+str(slot))
        rates[slot]=value
    need(rates[17]==aux['center_feed'],'刀心进给与派生记录不符')
    return dict(name=name,decoded=decoded,distances=distances,ncm_sha256=pre['ncm_sha256'][name],
                raw=raw,inherited={k:native[k]['inherited'] for k in roots},keys=roots,rates=rates,
                diameter=rec['d'],radius=aux['radius_mm'],cut=cfg['cut_feed'],approach=cfg['approach_feed'])


def ownership(d, record, builder, audited):
    """Owner tags are comparable only inside the same verified session."""
    for k in (11,13):
        inherited = record['inherited'].get(k)
        need(type(inherited) is bool and d['settings']['inherited'].get(k) is inherited,
             'UF 继承状态缺失或矛盾')
        if inherited:
            return BORROWED
    if audited is not True or not builder or builder.get('name')!=d['name']:
        return NO_OWNER
    for k in (11,13):
        slot = builder.get(str(k),{})
        if slot.get('inherited') is True or slot.get('builder_inherited') is True:
            return BORROWED
        if not scope._owner(builder,k,d):
            return NO_OWNER
    return None


def coverage(d, record, marks, *, builder=None, audited=False):
    """Separate the configuration input, per-operation feed class and CLS command.

    A positive role comparison alone cannot identify a motion-specific driver.
    Scan the entire operation, including departures, not only the down moves.
    """
    need(d['name']==record['name'] and all(v.finite(record['rates'][i])
         and record['rates'][i]==d['settings']['rates'][i] for i in (11,13,17)),
         '工序或进给对照不一致')
    result = scope.evaluate(d,marks,audited=audited,builder=builder)
    reasons = []
    keys = record['keys']
    need(all(type(keys[k]) is str and keys[k].strip() for k in (11,13,17)),'配置来源空缺')
    shared_keys = tuple(k for k in keys if k!=13 and keys[k]==keys[13])
    if 11 in shared_keys:
        reasons.append(SHARED)
    if any(k!=11 for k in shared_keys):
        reasons.append('接近配置还写入其他动作槽')
    issue = ownership(d,record,builder,audited)
    if issue:
        reasons.append(issue)
    if record['distances'][LEVEL] is None:
        reasons.append(NO_LINK)
    if audited is not True or not builder or builder.get('optimize')!='False':
        reasons.append('重开时优化开关未证关闭')
    else:
        reasons.append('仅有重开优化开关，生成时实际驱动待核')
    if record['raw'][7200]!=0 or record['raw'][19800]!=0:
        reasons.append('存在非零优化状态，需复核实际作用')
    if record['raw'][4006]!=0 or record['raw'][4016]!=0:
        reasons.append('存在百分比进给参考，实际驱动待核')
    if result['complete']!=result['groups']:
        reasons.append('接近与切入类别未逐组证实')
    by_line = {r['line']:r for r in result['items']}
    approach, extra, risk, missing = [], [], [], []
    for seg in d['segments']:
        if seg.feed is None:
            continue
        line=seg.leg.line
        mark=marks.get(line)
        # Count all raw APPROACH labels as potential peers, even on conflicts.
        if mark and mark.event[0]=='APPROACH':
            approach.append(line)
            if seg.role!=v.IN[0]:
                extra.append(line)
            if not seg.guarded.whole:
                risk.append(line)
        if line in by_line:
            known = by_line[line]['state']==by_line[line]['expected']
        else:
            known = mark and v._event(mark.event,seg.feed,seg.slots) in scope.mom.ROLES
        if not known:
            missing.append(line)
    if extra:
        reasons.append(EXTRA)
    if len(approach)>1:
        reasons.append(PEERS)
    if risk:
        reasons.append(DANGER)
    if missing:
        reasons.append(MISSING)
    # Never infer a current-level height or the active parameter from a length match.
    groups = []
    for pack in d['groups']:
        a,z,arc = pack['entry']
        ids = tuple(x.leg.line for x in (a,z,arc))
        observed = tuple(by_line[k]['marker'][0] if by_line[k]['marker'] else None for k in ids)
        same = len(by_line[ids[0]]['window'])>1
        matches = tuple(k for k,value in record['distances'].items()
                        if value is not None and abs(value-z.leg.length)<=b.CL_ERROR)
        groups.append(dict(number=pack['group'],lines=ids,sources=(a.source,z.source,arc.source),
                           outer=by_line[ids[0]]['zone'],events=observed,shared=same,
                           same_level=pack['same_level'],matching_lengths=matches,
                           boundary_z=a.leg.q[2],guard_gap=a.leg.q[2]-result['guard']))
    if any(g['shared'] for g in groups):
        reasons.append(SAME)
    # Even a one-element event set is not an authorized custom-feed observation.
    reasons.extend(('缺独立事件标识、实际驱动及自定义进给状态','缺整刀、装夹、接触与单段隔离验证'))
    return dict(name=d['name'],digest=d['digest'],record=record,groups=groups,complete=result['complete'],
                markers=result['direct'],missing=tuple(missing),approach=tuple(approach),
                shared_keys=shared_keys,guard=result['guard'],
                conditional_exposure=tuple(g['number'] for g in groups if g['outer']!=scope.OUTSIDE),
                other_actions=tuple(extra),risk=tuple(risk),audited=audited,reasons=tuple(reasons),
                allowed=False,edits=(),production_release=False)


def inspect(folder,summary,ticket=None):
    d = v.inspect(folder,summary)
    current,docs = b._read(folder,summary)
    need(d['digest']==docs['stages']['cleanup']['clsf_sha256'],'刀位来源变化')
    mapping = frozen_sources(docs['input'])
    headers = sdk()
    observer = _bytes(Path(scope.mom.__file__).absolute(),
                      'ac15376da6c37398da2b49793e32f2e03ea1eb5487686b68397de7940a30fbb5')
    profile = template_profile(headers['clsf.tcl'],headers['clsf.def'],observer.decode('utf-8-sig'))
    record = readback(docs,d['name'],headers,mapping)
    # The anchor point has no known previous point. It cannot fill any segment.
    raw = b.trace._small(current/'cleanup.cls',d['digest']).decode('gb18030')
    anchor = next(i for i,line in enumerate(raw.splitlines()[d['shift']:],1) if line.startswith('GOTO/'))
    need(anchor < d['segments'][0].leg.line,'首点与首段次序异常')
    marks, builder = {},None
    if ticket:
        # Only a completed and returned R15 receipt. No staging or journal here.
        from Lane10OpenFeed import audit, BATCH, SUMMARY
        need(Path(folder).absolute()==BATCH and Path(summary).absolute()==SUMMARY,'R15 回执与输入不符')
        receipt = audit(ticket)
        marks = scope.read_markers(d,folder,summary,receipt['ticket']['output'],receipt['artifacts'])
        builder = receipt['builder']
    report = coverage(d,record,marks,builder=builder,audited=bool(ticket))
    report['observer'] = dict(profile,arcs=sum(bool(s.leg.arc) for s in d['segments']),
                              entry_arcs=len(d['groups']),anchor=anchor,first_segment=d['segments'][0].leg.line)
    return report


def display(report,number=None):
    rec = report['record']
    groups = report['groups']
    need(number is None or 1<=number<=len(groups),'组号越界')
    print(report['name'],report['digest'],'已核 R15 回收' if report['audited'] else '无 R15 回收')
    print('配置切削 F%g、接近 F%g，R%g、D%g，刀心 F%g' %
          (rec['cut'],rec['approach'],rec['radius'],rec['diameter'],rec['rates'][17]))
    for k in (13,11):
        print('UF%d %s ← %s，F%g mm/min，归档继承位 %s' %
              (k,v.SLOTS[k],rec['keys'][k],rec['rates'][k],rec['inherited'][k]))
    print('同一接近配置写入的其他 UF 槽',report['shared_keys'])
    print('NCM 算前与回读',rec['ncm_sha256'])
    for key,value in rec['decoded'].items():
        print(key,value)
    print('几何距离 mm',rec['distances'])
    print('UF 原值',rec['raw'],'UF2708 未见，适用范围未证')
    print('组数',len(groups),'同层接续',sum(g['same_level'] for g in groups),
          '外下降指令同时控制其他段',sum(g['shared'] for g in groups))
    print('外下降分布',dict(Counter(g['outer'] for g in groups)))
    print('若所有外下降共用接近类别，会影响以下非完整盒外组',report['conditional_exposure'])
    observer=report['observer']
    print('标准 Tcl 静态分支，非实测。线段、快移和非快移弧含端点的调用数',
          observer['linear_calls'],observer['rapid_calls'],observer['arc_calls'])
    if observer['arc_calls']>1:
        print('R8 预警，%d 个弧端点可能收到双标记。首点 L%d 若有标记也缺上游。' %
              (observer['arcs'],observer['anchor']))
    print('进入事件标记 %d/%d，三步假设符合 %d 组，全工序缺证或冲突进给段 %d' %
          (report['markers'],len(groups)*3,report['complete'],len(report['missing'])))
    for g in groups:
        if number and number!=g['number']:
            continue
        print('组%02d 行%s 指令源%s 类别%s %s' %
              (g['number'],g['lines'],g['sources'],g['events'],g['outer']))
        if number:
            print('轴降起点 Z%.6f，保护面 Z%.6f，差值 %.6f mm' %
                  (g['boundary_z'],report['guard'],g['guard_gap']))
            print('与轴降同长度的几何设置，未定实际驱动',g['matching_lengths'])
    if report['approach']:
        print('接近类别原始行',report['approach'],'其他动作',report['other_actions'],'非完整盒外',report['risk'])
    else:
        print('未见可定位的接近标记，实际作用范围待核')
    print('拒绝变更','，'.join(report['reasons']))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder')
    p.add_argument('summary')
    p.add_argument('--ticket',help='可选，只核对已正常交还的 R15 观察回执')
    p.add_argument('--group',type=int)
    args=p.parse_args(argv)
    try:
        display(inspect(args.folder,args.summary,args.ticket),args.group)
        return 1
    except (OSError,TypeError,ValueError,KeyError,ArithmeticError,IndexError,AttributeError,
            SyntaxError,ImportError,StopIteration) as error:
        print('拒绝，来源、SDK 或回读异常',str(error),file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
    sys.exit(main())
