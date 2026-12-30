"""Read-only metric process preflight. This module never releases a production job.

check() accepts resolved operations. plan() projects the indexed mill schedule
before NX creation, including candidate operations conditional on the first IPW.
Only the subsequent builder/CLSF readback can establish the actual settings.
"""
from collections import Counter
from copy import deepcopy
import math

import WorkbenchProcessLimits as limits


def _summary(items):
    return dict(count=len(items),conditional=sum(x['conditional'] for x in items),
                errors=sum(bool(x['assessment']['errors']) for x in items),
                review=sum(bool(x['assessment']['review']) and not x['assessment']['errors'] for x in items),
                references=sum(bool(x['assessment']['recommendation']) for x in items))


def candidate_check(part,r,job,chain=None,*,preview=None):
    import WorkbenchProcess as process
    import WorkbenchPreflightComparison as comparison
    caps={};notes=[]
    process._conditions(part,{'rpm_max':'XC_MAX_RPM','feed_max':'XC_MAX_FEED_MM_MIN',
                              'hardness_hb':'XC_HB','hardness_hrc':'XC_HRC'},caps,notes)
    pre=plan(r,job,chain,simulation=True,machine=caps,preview=preview)
    import WorkbenchMicroTrial as micro
    rows=[item['record'] for item in pre['items']]
    # An invalid declared limit must never be treated as an absent limit.
    if notes:
        pre['review'].extend(notes)
        pre['errors'].extend(notes)
        pre['allowed']=False
        return pre
    # A rate substitution cannot recover a missing candidate or a failed
    # expansion. Only recheck errors attributable to the projected records.
    if len(pre['errors'])!=sum(len(v['assessment']['errors']) for v in pre['items']):
        return pre
    proofs=[micro.adjust(row,r.get('config',{})) for row in rows]
    if (job.get('strategy')=='opposed' and job.get('marking_floors')
            and (((r.get('config') or {}).get('setup_binding') or {}).get('blank') or {}).get('kind')=='auto_block'):
        for row,proof in zip(rows,proofs):
            micro.split_air(row,r['config'],proof)
    if any(proofs):
        new=check(rows,simulation=True,machine=caps)
        for original,item,proof in zip(pre['items'],new['items'],proofs):
            if proof:
                item['micro_trial']=proof
                text=micro.description(proof)
                item['assessment']['review'].append(text)
                new['review'].append(item['record']['name']+' · '+text)
            # The first assessment already retained the tighter cap. Comparing
            # that value again can hide two conflicting declarations.
            assessment=item['assessment']
            for q in original['assessment']['errors']:
                if q.startswith('约束来源冲突') and q not in assessment['errors']:
                    assessment['errors'].append(q)
                    assessment['recommendation']=None
                    new['errors'].append(item['record']['name']+' · '+q)
        new['summary']=_summary(new['items'])
        new['review'].extend(q for q in pre['review'] if q.startswith('预览'))
        pre=new
    pre['review'].extend(notes)
    if pre['errors']:pre['allowed']=False
    comparison.bind_conditionals(pre,part)
    return pre


def _number(v):
    return limits.finite_number(v)


def _clean(v):
    if isinstance(v,float) and not math.isfinite(v):
        return str(v)
    if isinstance(v,(list,tuple)):
        return [_clean(x) for x in v]
    if isinstance(v,dict):
        return {k:_clean(x) for k,x in v.items()}
    return v


def _assess(row,material,machine):
    """Combine explicitly declared constraints without modifying any command."""
    errors=[]
    review=[]
    if material:
        previous=str(row.get('material') or '').strip().upper()
        if previous not in ('','UNKNOWN','未知',str(material).strip().upper()):
            errors.append('工序与工件材料不一致')
        else:
            row['material']=material
    declared=str(row.get('context_material') or '').strip().upper()
    if declared not in ('','UNKNOWN','未知',str(row.get('material') or '').strip().upper()):
        errors.append('工艺上下文与工件材料不一致')
    tool_id=row.get('tool_id')
    tools=machine.get('tools') or {}
    physical=tools.get(tool_id,{}) if isinstance(tool_id,str) and tool_id else {}
    for origin,source in (('机床',machine),('刀具总成',physical)):
        errors.extend(origin+' · '+issue for issue in limits.unit_errors(source))
    # Only committed NX snapshots carry a builder here. A table preview can
    # legitimately omit inherited rates until the before-path check.
    if row.get('builder'):
        required=['d','fl','length','flutes','rpm','feed']
        if row['builder'] in ('CavityMillingBuilder','ZLevelMillingBuilder'):
            required.append('stepdown')
        if row['builder']=='CavityMillingBuilder' and not row.get('stepover_mode'):
            required.append('stepover')
        for field in required:
            if row.get(field) is None:
                errors.append('算前缺少 NX 有效读数 '+field)
    for source,keys in [(machine,('rpm_max','feed_max','hardness_hrc','hardness_hb')),
                        (physical,('tool_rpm_max','ramp_max','stickout','reach'))]:
        for k in keys:
            v=source.get(k)
            if v is None:
                continue
            old=row.get(k)
            if old is not None and (old!=v or not _number(old) or not _number(v)):
                errors.append('约束来源冲突 '+k)
                if k in ('rpm_max','feed_max','tool_rpm_max','ramp_max') and _number(old) and _number(v):
                    v=min(old,v)
            row[k]=v
    a=limits.assess(row)
    if not tool_id or str(tool_id).startswith('virtual:') or physical.get('verified') is not True:
        review.append('未核实现场实刀、刀柄及装夹，目录几何仅供试算')
    if not row.get('tool'):
        review.append('未绑定刀具名称')
    for key,limit in [('rpm','tool_rpm_max'),('ramp_deg','ramp_max'),
                      ('engage_feed','feed_max'),('departure_feed','feed_max'),
                      ('step_feed','feed_max'),('traverse_feed','feed_max')]:
        cap=row.get(limit)
        if cap is None:
            continue
        value=row.get(key)
        if not _number(cap) or cap<=0 or (limit=='ramp_max' and cap>90):
            errors.append('无效的上限 '+limit)
        elif _number(value) and value>cap:
            errors.append('%s 超过已给定的 %s'%(key,limit))
    if not row.get('tool_rpm_max'):
        review.append('实际刀具总成最高转速待核')
    if row.get('trial_rates'):
        review.append('此工序采用仿真对照参数，不可用作生产设定')
    if row.get('conditional'):
        review.append('条件工序，是否执行取决于前道 IPW 余料')
    ref=a['recommendation']
    if ref:
        for field,value in [('rpm_max',ref['rpm']),('tool_rpm_max',ref['rpm']),
                            ('feed_max',max(ref['feed_mm_min']))]:
            cap=row.get(field)
            if _number(cap) and value>cap:
                review.append('厂商参考条件超出 '+field+'，不自动降速或换算')
                a['recommendation']=None
    a['errors']=list(dict.fromkeys(a['errors']+errors))
    a['review']=list(dict.fromkeys(a['review']+review))
    if a['errors']:
        a['recommendation']=None
    return a


def check(records,*,simulation=True,material=None,machine=None,before_path=None):
    """Review a collection of WorkbenchProcessLimits records, without rate substitution.

    machine may declare rpm_max and feed_max. tools[exact tool_id] may add
    verified, stickout, reach, tool_rpm_max and ramp_max for a measured assembly.
    before_path binds the current snapshot to name, planned record, plan and
    state, plus an optional not-yet-appended event. Omit for uncommitted previews.
    allowed means permission for a simulation only. It never authorizes NC.
    """
    errors=[]
    review=[]
    items=[]
    if machine is None:
        machine={}
    if not isinstance(machine,dict) or not isinstance(machine.get('tools',{}),dict):
        raise ValueError('机床约束需要字典和按刀具标识索引的 tools')
    if not all(isinstance(t,dict) for t in machine.get('tools',{}).values()):
        raise ValueError('刀具总成约束需要字典')
    if isinstance(records,dict):
        records=[records]
    seen=set()
    for i,source in enumerate(records,1):
        if not isinstance(source,dict):
            raise ValueError('预检工序记录应为对象')
        row=deepcopy(source)
        title=str(row.get('name') or '#%d'%i)
        a=_assess(row,material,machine)
        key=title.strip().casefold()
        if not isinstance(row.get('name'),str) or not row['name'].strip() or key in seen:
            a['errors'].append('工序编号缺失或重复，无法追溯到唯一工序')
            a['recommendation']=None
        seen.add(key)
        errors.extend(title+' · '+m for m in a['errors'])
        review.extend(title+' · '+m for m in a['review'])
        items.append(dict(record=_clean(row),conditional=row.get('conditional') is True,assessment=a))
    if not items:
        errors.append('预检工序清单为空，无法继续计算刀路')
        review.append('请检查加工区域、刀具与模板匹配结果')
    if before_path is not None:
        _apply_bound_check(items,before_path,errors,review)
    if simulation is not True:
        errors.append('预检仅供试算，生产须另行核实实刀、机床、材料、刀路与放行证据')
    return dict(allowed=simulation is True and not errors,simulation_only=True,production_release=False,
                errors=errors,review=review,items=items,summary=_summary(items))


def _require_bound(ok, reason):
    if not ok:
        raise ValueError(reason)


def _bound_number(actual, expected, field):
    # Only absorb round trips between NX doubles and the saved metric record.
    _require_bound(_number(actual) and _number(expected)
                   and math.isclose(actual,expected,rel_tol=1.e-12,abs_tol=1.e-10),
                   field+' 缺失、非有限或与驱动值不符')


def _bound_units(data):
    _require_bound(isinstance(data,dict),'参数来源缺失')
    errors=limits.unit_errors(data)
    _require_bound(not errors,'、'.join(errors))


_FEED_IDS={17:'feed',11:'engage_feed',12:'retract_feed',13:'approach_feed',
           14:'departure_feed',16:'traverse_feed',19:'step_feed'}


def bound_feeds(row,witnesses):
    """Match scalar rates and unconverted auxiliary feed modes to their UF rows."""
    from WorkbenchProcess import _UNITS
    for key,field in _FEED_IDS.items():
        witness=witnesses[key]
        pair=witness.get('value')
        _require_bound(witness.get('via')=='FeedsBuilder' and 'pending' not in witness
                       and isinstance(pair,(tuple,list)) and len(pair)==2,'进给未读全 UF'+str(key))
        if field+'_raw' in row:
            rate,unit=row[field+'_raw']
            _require_bound(key!=17 and row.get(field) is None and unit in ('2','3','4'),
                           '进给原始模式不明 '+field)
        else:
            rate,unit=row[field],'1'
        _require_bound(pair[1]==_UNITS[unit],'进给单位冲突 UF'+str(key))
        _bound_number(pair[0],rate,'进给 UF'+str(key))


def _table_number(fields,key):
    # CSV fields are text. Do not accept JSON true, None, NaN or an infinity.
    raw=fields[key]
    _require_bound(type(raw) is str and raw.strip(),key+' 原表字段缺失或类型错误')
    value=float(raw)
    _require_bound(_number(value),key+' 原表字段非有限')
    return value


def _table_command(fields,key,inherit,writes,prior,actual,derived):
    value=_table_number(fields,key)
    if derived and key in ('side_stock','floor_stock'):
        value=0.  # WorkbenchRegionPlan._table, retained cleanup contract.
    if value==inherit:
        _require_bound(key not in writes,key+' 继承字段有额外写入')
        value=prior[key]
        _require_bound(value!=inherit,key+' 继承未解析为实际值')
    else:
        _bound_number(writes.get(key),value,'原表写入 '+key)
    _bound_number(actual[key],value,'提交回读 '+key)
    return value


def _inherited_bore(row,event,base,raw):
    """Replay the existing WorkbenchCsvBores inheritance contract from saved data."""
    fields=base['source']['parameter_source']
    prior,kept,actual=event['prior'],event['inherited'],event['actual']
    _bound_units(kept)
    _require_bound(not event.get('writes') and fields['start_type']=='13'
                   and fields['depth_type'] in ('11','14'),'孔铣继承路线不符')
    for key,code in (('spindle_rpm',-1),('cut_feed',-1),('depth_per_cut',-2),
                     ('side_stock',-200),('floor_stock',-200)):
        _require_bound(_table_number(fields,key)==code,'未核实的孔铣原表写入 '+key)
    for key,initial,field in (('spindle_rpm','spindle','rpm'),('cut_feed','feed','feed'),
                              ('side_stock','side_stock','wall_stock'),('floor_stock','floor_stock','floor_stock')):
        _bound_number(kept[key],prior[initial],'孔铣继承 '+key)
        expected=kept[key]
        if base is not event and key=='side_stock':
            _require_bound(event['derived_from']==base['name'] and event['depth_control']=='AxialStepover'
                           and event['parent_clsf_sha256']==base['clsf_sha256'],'孔侧精修父工序不符')
            _bound_number(expected,base['actual'][key],'孔侧精修继承留量')
            expected=0.
        _bound_number(actual[key],expected,'孔铣提交 '+key)
        _bound_number(row[field],expected,'孔铣有效值 '+field)
    for key,uf in (('top_offset',7222),('bottom_offset',7224),('side_stock',265),('floor_stock',264)):
        _bound_number(raw[uf],actual[key],'孔铣 UF'+str(uf))
        if key.endswith('_offset'):
            _bound_number(actual[key],_table_number(fields,key),'孔铣偏置 '+key)
    mode=event['depth_control']
    if mode=='LevelCount':
        _require_bound(row['axial_mode']==mode and prior['step_type']=='5' and prior['cut_pattern']=='0'
                       and all(type(n) is int and n==1 for n in (
                           prior['level_count'],kept['level_count'],actual['level_count'],raw[7235])),
                       '孔底清底层数或前道依据缺失')
        _bound_number(row['stepdown'],event['hole']['depth'],'清底局部深度')
    else:
        axial={'HelicalAndSpiral':('AxialDistance','pitch',7451),
               'AxialDistance':('AxialDistance','pitch',7451),
               'AxialStepover':('AxialStepover','axial_step',7245)}
        _require_bound(mode in axial and row['axial_mode']==axial[mode][0] and prior['step_type']=='1'
                       and {'1':'AxialDistance','2':'HelicalAndSpiral','3':'AxialStepover'}.get(
                           prior['cut_pattern'])==mode,'孔铣切深模式未核实')
        _,key,uf=axial[mode]
        if uf==7451:
            _require_bound(prior['axial_mode']=='0' and type(raw[7450]) is int and raw[7450]==0,
                           '孔铣每转下降距离驱动未核实')
        for value in (kept['depth_per_cut'],actual['depth_per_cut'],row['stepdown'],raw[uf]):
            _bound_number(value,prior[key],'孔铣层深与轴向驱动')


def _bore_witness(event,steps,view,context):
    """A whole CSV chain is marked retained only after all its passes succeed."""
    pattern={'0':'Spiral','1':'Helical','2':'HelicalAndSpiral','3':'Circular'}[event['prior']['cut_pattern']]
    floor=event['depth_control']=='LevelCount'
    _require_bound(view['fields']['CutPattern']==pattern and view['mode']==('Number' if floor else 'Constant'),
                   '孔铣分层回读与原始切削模式不符')
    if not floor:
        return
    origin=event['entry_from_rough']
    rough,=[e for e in steps if e['name']==origin['operation']]
    if rough['retained'] is False:
        from WorkbenchCsvFrame import require_guard
        from WorkbenchRecut import valid
        state=context['state']
        group=state['csv_frame']
        target,=[q for q in context['plan']['process_lookup']['items'] if q['feature_id']==event['feature']]
        _require_bound(context.get('event') is event and event.get('retained') is False
                       and len(steps)==2 and steps[0] is rough and steps[1] is event
                       and group['planned']==3 and not group.get('failures')
                       and target['stages'][:2]==[rough['source'],event['source']]
                       and state['operations']==[] and not state.get('auxiliary')
                       and rough['source']['subtype']=='孔粗' and event['source']['subtype']=='孔底'
                       and rough['source']['csv_sha256']==event['source']['csv_sha256']
                       and rough['source']['native_sha256']==event['source']['native_sha256']
                       and rough['raw_diagnostics']==[] and rough['gouge']['diagnostics']['status']=='OBSERVED_NO_DIAGNOSTIC'
                       and rough['full']['source']==rough['name'] and rough['full']['production_release'] is False
                       and rough['full']['passed'] is True
                       and rough['full']['matched'] is True and valid(rough),
                       '孔底清底前未证明同批开粗已完成检查')
        require_guard(rough)
    else:
        _require_bound(rough['retained'] is True,'开粗状态未核实')
    _require_bound(rough['name']!=event['name'] and not any(
                       ev.get('error') or ev.get('rolled_back') for ev in (rough,event))
                   and rough['feature']==event['feature'] and rough['segment']==event['segment']
                   and rough['geom_tags']==event['geom_tags'] and rough['source']['line']==origin['line']
                   and rough['clsf_sha256'] and rough['clsf_sha256']==origin['hash'],
                   '孔底清底未绑定同孔已留存的开粗刀位')
    _bound_number(origin['starting_depth'],rough['effective']['target_depth'],'清底起始深度')
    _bound_number(event['hole']['depth'],rough['actual']['floor_stock'],'清底局部深度与前道留量')


def table_role(source):
    if source['process_type']=='13' and source['nx_builder']=='CylinderMillingBuilder':
        return 'hole'
    return 'frame'


def table_values(row,event,base,raw):
    """Verify an existing CSV frame event against a committed snapshot.

    raw is an in-memory UF id -> value map. This function does not invoke a
    builder, resolve a file path, or substitute any command for an unknown.
    """
    source=base['source']
    fields=source['parameter_source']
    prior,writes,actual=event['prior'],event.get('writes',{}),event['actual']
    for data in (source,fields,prior,writes,actual,row):
        _bound_units(data)
    derived=event is not base
    _require_bound(event['tool']==base['tool']==row['tool_id'] and event['feature']==base['feature'],
                   '原表区域或刀具不符')
    _require_bound(event['name']==row['name'] and fields['subtype']==source['subtype']==row['subtype']
                   and fields['tool_name']==source['tool']==row['source_name'],'原表工序或刀名不符')
    _require_bound(event['builder']==source['nx_builder']==row['builder']
                   and event.get('native_builder',row['builder'])==row['builder'],'原表构建器不符')
    kind=fields['process_type']
    builders={'13':'CylinderMillingBuilder','301':'CavityMillingBuilder','303':'ZLevelMillingBuilder',
              '503':'VolumeBased25DMillingOperationBuilder'}
    _require_bound(kind==source['process_type'] and builders.get(kind)==row['builder'],
                   '原表工步类型未核实')
    if kind=='13':
        _inherited_bore(row,event,base,raw)
        return
    _require_bound('writes' in event,'缺少原表写入记录')
    if derived:
        _require_bound(kind=='503' and event['derived_from']==base['name'],'原表派生关系不符')
    for key,field,inherit in (('spindle_rpm','rpm',-1),('cut_feed','feed',-1),
                              ('side_stock','wall_stock',-200),('floor_stock','floor_stock',-200)):
        expected=_table_command(fields,key,inherit,writes,prior,actual,derived)
        _bound_number(row.get(field),expected,'算前 '+field)
    _require_bound(_table_number(fields,'stepover')==-1 and 'stepover' not in writes,
                   '原表步距非已核实继承模式')
    depth=_table_command(fields,'depth_per_cut',-2,writes,prior,actual,derived)
    if kind=='301':
        # The preserved template depth_per_cut can be zero. LevelStep, not
        # that inactive distance, is the committed cavity depth witness.
        _require_bound(fields['area_face_type']=='0' and actual['level_type']==prior['level_type']
                       and actual['step_type']==prior['step_type']==row['stepover_mode'],
                       '型腔切深或步距模式不符')
        _bound_number(actual['level_step'],prior['level_step'],'继承层深')
        _bound_number(actual['level_step'],row['stepdown'],'型腔层深')
        for key in ('top_offset','bottom_offset'):
            _require_bound(_table_number(fields,key)==0 and key not in writes,'型腔偏置来源不符 '+key)
        if 'side_stock' in writes:
            _bound_number(writes['part_stock'],writes['side_stock'],'型腔零件留量写入')
            _bound_number(actual['part_stock'],writes['part_stock'],'型腔零件留量')
    elif kind=='303':
        _bound_number(depth,row['stepdown'],'Z 层切深')
        _bound_number(actual['distance'],depth,'Z 层距离')
        _require_bound(actual['mode']==prior['mode'] and raw[270]==7,'Z 层切深驱动不符')
        _require_bound(actual['ref']==writes['ref'] and actual['change'] is writes['change'],
                       'Z 层参考刀或变更模式不符')
    else:
        for key in ('top_offset','bottom_offset'):
            target=_table_number(fields,key)
            if key=='bottom_offset' and derived and event.get('blocked_slot'):
                # WorkbenchCsvFrame.configure records the exit repair separately.
                _require_bound(event['blocked_slot']['feature_id']==event['feature']
                               and event['blocked_slot']['passed'] is False,'通槽出口依据缺失')
                target=.20
            _bound_number(writes.get(key),target,'原表偏置 '+key)
            _bound_number(actual[key],target,'算前偏置 '+key)
        _bound_number(raw[336],depth,'UF336 分层深度设置')
        _require_bound(type(raw[300]) is int and raw[270]==4,'轮廓驱动缺失')
        if raw[300]==5:
            _require_bound(type(raw[7390]) is int and raw[7390] in (0,1)
                           and type(actual['profile_depth_mode']) is int
                           and type(row['profile_depth_mode']) is int
                           and raw[7390]==actual['profile_depth_mode']==row['profile_depth_mode'],
                           'UF7390 轮廓深度模式不符')
            _bound_number(row['stepdown'],depth,'轮廓切深')
            _bound_number(actual['stepover_percent'],raw[273],'UF273 步距百分比')
            _bound_number(row['stepover_percent'],raw[273],'步距百分比')
            _bound_number(actual['stepover'],row['stepover'],'轮廓步距')
            _require_bound(row['kind']=='flat' and row['radius']==0,'未核实平底直径')
            _bound_number(row['stepover'],row['d']*raw[273]/100.,'平底直径百分比步距')
        else:
            # Only a documented non-profile floor pass may omit profile fields.
            _require_bound(raw[300]==4 and fields['area_face_type']=='3' and actual['pattern']==prior['pattern']=='2'
                           and actual['stepover'] is None and _number(actual['inactive_distance_mm'])
                           and all(k not in row for k in ('stepover','stepdown','profile_depth_mode','stepover_percent')),
                           '非轮廓底面步距或切深依据不完整')
    if kind in ('301','303'):
        _require_bound(type(raw[5403]) is int and raw[5403]==0,'UF5403 切深驱动未核实')
        _bound_number(raw[342],row['stepdown'],'UF342 层深')


def _verify_bound(row,context):
    """Check only the current operation. Earlier rows were checked on their own snapshots."""
    import WorkbenchPreflightComparison as comparison
    from WorkbenchVariableRead import check_inactive
    name=context['name']
    plan,state,planned,read=(context[key] for key in ('plan','state','planned','snapshot'))
    _require_bound(name==row['name']==planned['name'] and row==_clean(read['record']),'工序身份或快照不一致')
    _require_bound(row.get('builder') and row.get('subtype') and row.get('tool')
                   and row.get('tool_id') and row['tool_id']==planned['tool_id'],'算前刀具或构建器身份缺失')
    # Planned segment geometry is verified separately by the bore/CLSF contract.
    source={k:v for k,v in planned.items() if k not in ('depth','hole_diameter','pitch')}
    for change in comparison._changes(source,row):
        _require_bound(change['kind']=='mapped_subtype','与排程不一致 '+change['field'])
    config,lookup=plan['config'],plan['process_lookup']
    for data in (plan['analysis'],config,plan.get('ui_config',{}),lookup,lookup.get('context',{}),planned,row):
        _bound_units(data)
    _require_bound(plan['analysis']['units']==lookup['units']=='mm','缺少工件或工艺毫米声明')
    _require_bound(state.get('production_release') is False,'阶段未声明仅供试算')
    raw={}
    witnesses={}
    for witness in read['native']:
        key=witness['id']
        _require_bound(type(key) is int and key not in raw,'原生标识非法或重复')
        raw[key]=witness.get('value')
        witnesses[key]=witness
    _require_bound(witnesses[5600].get('via')=='MachineTool' and raw[5600]==row['tool'],
                   'UF5600 原生刀具不符')
    _require_bound(type(raw[4013]) is int and raw[4013]==1 and type(raw[4008]) is int and raw[4008]==0,
                   '原生主轴启用值或驱动模式未核实')
    _require_bound(all('pending' not in witnesses[k] for k in (17,4005,4008,4013,5600)),
                   '主轴、切削进给或刀具读数未决')
    _bound_number(raw[4005],row['rpm'],'UF4005')
    bound_feeds(row,witnesses)
    _require_bound(isinstance(raw[109],(tuple,list)) and len(raw[109])==2,'UF109 公差未读全')
    for value,field in zip(raw[109],('in_tolerance','out_tolerance')):
        _bound_number(value,row[field],'UF109 '+field)
    steps=state.get('csv_frame',{}).get('steps',[])
    candidates=[v for v in [*steps,*state.get('auxiliary',[])] if v.get('name')==name]
    event=context.get('event')
    if event is not None:
        _require_bound(event['name']==name and (not candidates or candidates==[event]),'当前工序事件冲突')
    else:
        _require_bound(len(candidates)<=1,'算前工序事件重复')
        event=candidates[0] if candidates else {}
    if not ('source' in event or 'derived_from' in event):
        table_candidate=any(s.get('subtype')==row['subtype'] and s.get('process_type') in ('13','301','303','503')
                            for obj in lookup.get('items',()) for s in obj.get('stages',()))
        _require_bound(not name.startswith('CV_') and not table_candidate and
                       not any(v.get('source',{}).get('subtype')==row['subtype'] for v in steps),
                       '原表工序缺少算前事件')
        return
    base=event
    if 'derived_from' in event:
        parent=[v for v in steps if v.get('name')==event['derived_from']]
        _require_bound(len(parent)==1 and parent[0].get('retained') is True,'派生工序未唯一绑定已留存父工序')
        base=parent[0]
    src=base['source']
    resources=plan['workbench_binding']['resources']
    role=table_role(src)
    for resource in (resources[role],resources['tool_library']):
        _bound_units(resource)
    _require_bound(resources==config['automatic_sources'] and resources['tool_library']==lookup['tool_library'],
                   '原表或刀具资源不符')
    _require_bound(resources[role]['sha256']==src['csv_sha256'] and src['nx_subtype'] is True
                   and src['unique_tool'] is True and type(src['line']) is int and src['line']>0,
                   '原表摘要、行号或选刀未核实')
    for digest in (src['csv_sha256'],src['row_sha256'],src['native_sha256'],resources['tool_library']['sha256']):
        _require_bound(isinstance(digest,str) and len(digest)==64 and all(c in '0123456789abcdef' for c in digest),
                       '原表或模板摘要不完整')
    features=[f for f in lookup['items'] if f['feature_id']==base['feature']]
    _require_bound(len(features)==1 and src['line'] in features[0]['base_lines']
                   and features[0]['stages'].count(src)==1,'原表行未唯一绑定特征')
    origin=config['mcs_origin']
    _require_bound(len(origin)==3 and all(map(_number,origin)) and
                   (base.get('mcs_origin')==origin or ('mcs_origin' not in base and not any(origin))),
                   '工序坐标原点不符')
    tools=[t for t in state['tools'] if t['name']==row['tool']]
    _require_bound(len(tools)==1 and tools[0]['source_id']==row['tool_id']
                   and tools[0]['source_name']==planned['tool']==row['source_name']
                   and row['tool_id'].startswith(resources['tool_library']['sha256']+':'),
                   '原表刀库、选刀与工序不符')
    params=tools[0]['parameters']
    _bound_units(params)
    for key,field,uf in (('TlDiameterBuilder','d',1000),('TlFluteLnBuilder','fl',1002),
                         ('TlHeightBuilder','length',1001),('TlNumFlutesBuilder','flutes',1017)):
        _bound_number(params[key],row[field],'刀具 '+field)
        _bound_number(raw[uf],row[field],'UF'+str(uf))
    for key,uf in (('TlNumberBuilder',1038),('TlAdjRegBuilder',1040)):
        _require_bound(type(raw[uf]) is int and type(params[key]) is int and raw[uf]==params[key]>0,
                       '刀号或调整寄存器不符')
    step=witnesses.get(1690,{})
    _require_bound('pending' in step and check_inactive(1690,step.get('effective') or {},raw),'UF1690 驱动或分次依据不符')
    if role=='hole':
        axial=witnesses.get(7247,{})
        _require_bound('pending' in axial and check_inactive(7247,axial.get('effective') or {},raw),
                       'UF7247 孔铣分次依据不符')
        _require_bound('source' not in event or event['source']==src,'孔铣精修与父工序原表冲突')
        _bore_witness(event,steps,axial['effective'],context)
    table_values(row,event,base,raw)


def _apply_bound_check(items,context,errors,review):
    item=None
    try:
        name=context['name']
        matches=[v for v in items if v['record'].get('name')==name]
        _require_bound(len(matches)==1,'未唯一绑定当前工序')
        item=matches[0]
        _verify_bound(item['record'],context)
        row=item['record']
        if row.get('kind')=='flat' and row.get('builder') in (
                'CavityMillingBuilder','ZLevelMillingBuilder',
                'VolumeBased25DMillingOperationBuilder','CylinderMillingBuilder'):
            import WorkbenchNativeEvidence as evidence
            proof=evidence.fixed_rpm_evidence(context['snapshot']['native'],row)
            for note in evidence.nominal_review(proof):
                item['assessment']['recommendation']=None
                item['assessment']['review'].append(note)
                review.append(name+' · '+note)
    except (KeyError,TypeError,ValueError,IndexError,AttributeError,ArithmeticError) as exc:
        # Input here consists solely of receipt dictionaries and scalar values.
        message='算前来源核对失败 · '+str(exc)[:160]
        if item:
            item['assessment']['errors'].append(message)
            item['assessment']['recommendation']=None
            message=str(item['record'].get('name'))+' · '+message
        errors.append(message)


def _tool_fields(tool,cache):
    issues=limits.unit_errors(tool)
    if issues:
        raise ValueError('刀具 · '+'，'.join(issues))
    dims=tool.get('dimensions_mm',{})
    teeth=tool.get('teeth',tool.get('fields',{}).get('2B8',{}).get('value'))
    key=tool.get('selected_id')
    if teeth is None and key and tool.get('sourcekind') in ('flat','ball') and tool.get('sha256'):
        # The V9 mill plan does not carry flute count. Read that precise row
        # through the installed parser, or leave it unknown on any mismatch.
        if key not in cache:
            try:
                from xc_auto_tools import native_mill_metadata
                cache[key]=native_mill_metadata(tool)['flute_count']
            except (ImportError,KeyError,ValueError,TypeError,OSError):
                cache[key]=None
        teeth=cache[key]
    # Nominal catalog stickout must not masquerade as a measured assembly.
    return dict(tool=tool.get('name'),tool_id=key,kind=tool.get('sourcekind'),
                d=dims.get('D'),radius=dims.get('R'),fl=dims.get('FL'),length=dims.get('L'),
                flutes=teeth,point_angle=tool.get('point_angle'))


def _base(name,sub,tool,cfg,cache):
    return dict(name=name,subtype=sub,rpm=cfg.get('spindle_rpm'),feed=cfg.get('cut_feed'),
                approach_feed=cfg.get('approach_feed'),retract_feed=cfg.get('retract_feed'),
                **_tool_fields(tool,cache))


def _mill(name,tool,mode,job,cfg,feature,cache):
    """Mirror the indexed strategy's requested values, including P4 diameter clamps."""
    opposed=job.get('strategy')=='opposed'
    # bind_hole returns before the comparison milling rates are applied.
    rates=(job.get('trial_rates') or {}).get(tool.get('name')) if opposed and mode!='bore' else None
    c=dict(cfg,**(rates or {}))
    sub={'rough':'CAVITY_MILL','steep_finish':'ZLEVEL_PROFILE_STEEP','bore':'HOLE_MILLING'}
    row=_base(name,sub.get(mode,mode),tool,c,cache)
    row['conditional']=(name in ('REST_MARK','REST_SHARP','REST_CORNER','REST_BEVEL')
                        or (not opposed and name=='REST_LANDS'))
    if rates:
        row['trial_rates']=True
    if mode=='bore':
        dims=(feature or {}).get('dimensions',{})
        row.update(hole_diameter=dims.get('diameter_mm'),depth=dims.get('depth_mm'),ramp_deg=1.)
        return row
    bulk=opposed and name in ('SRC_FRONT','SRC_BACK','REST_LANDS','FINISH_FRONT','FINISH_BACK')
    ap,ae=c.get('depth_per_cut'),c.get('stepover')
    row.update(tolerance=.001,allowance=0.)
    if name in ('ROUGH_SIDE','FINISH_SIDE') and job.get('strategy')=='channel':
        import WorkbenchChannel as channel
        channel.check_tool(job['channel_pair'],name,tool)
        if name=='ROUGH_SIDE':row['allowance']=job['channel_pair']['allowance']
    elif name=='ROUGH_SIDE':row['allowance']=job['web']['allowance']
    if job.get('strategy')=='prismatic' and 'bulk' in job and name=='SRC_FRONT':
        ap=job['bulk']['stepdown']
        row['allowance']=job['bulk']['allowance']
    if opposed and name in ('SRC_FRONT','SRC_BACK'):
        ap=job['bulk']['stepdown']
        row['allowance']=job['bulk']['allowance']
    if opposed and name.startswith('FINISH_'):
        ap=4.
    if opposed and name=='REST_LANDS':
        ap=1.5
    if name in ('REST_MARK','REST_SHARP'):
        import WorkbenchMicroTrial as micro
        ap=.08
        ae=micro.marking_step(name,tool,ae)
    if mode=='steep_finish':
        ap=(.04 if opposed else .016) if name=='REST_BEVEL' else .025
        ae=None
        if opposed and name=='REST_BEVEL':
            row['ramp_deg']=.75
    if opposed:
        if _number(row['feed']) and _number(row['approach_feed']):
            row['approach_feed']=max(row['feed'],row['approach_feed'])
    if mode=='rough':
        row['ramp_deg']=1.
    d=row['d']
    if _number(d) and d>0:
        ratio=(.75 if name=='REST_LANDS' else .68) if bulk else .4
        if _number(ap):
            ap=min(ap,d*ratio)
        if _number(ae) and name not in ('REST_MARK','REST_SHARP'):
            ae=min(ae,d*(.5 if bulk else .4))
    if name=='ROUGH_SIDE' and job.get('channel_pair'):
        from WorkbenchRoughStock import channel_helix
        row['ramp_deg']=channel_helix(row['allowance'],d,ap)
    row.update(stepdown=ap,stepover=ae)
    return row


def _preview_holes(r,job,faces):
    import WorkbenchIndexed as indexed
    template=None
    for i,(v,_,steps) in enumerate(indexed.hole_jobs(r,job,faces),1):
        for j,(seg,sub,tool,depth) in enumerate(steps,1):
            if template is None:template=indexed.hole_template()
            ev=dict(name='SRC_DR_%03d_%d'%(i,j),stage=indexed.hole_stage(template,sub))
            yield v,ev,tool,dict(seg,depth=depth)


def _vector(value):
    if (not isinstance(value,(tuple,list)) or len(value)!=3 or not all(_number(v) for v in value)
            or abs(math.hypot(*value)-1.)>1.e-6):
        raise ValueError('装夹方向必须为有效的单位矢量')
    return tuple(value)


def frame_keys(axes,fixtures=None):
    """One transient key per ordered frame, independent of physical station count.

    Keep legacy vector keys for unique axes. A repeated vector must identify
    its visit, even if another frame in between uses the same support.
    """
    vectors=[_vector(v) for v in axes]
    if fixtures is not None:
        if not isinstance(fixtures,(list,tuple)) or len(fixtures)!=len(vectors):
            raise ValueError('装夹计划与刀轴数量不一致')
        last=None
        station=0
        for axis,fixture in zip(vectors,fixtures):
            if not isinstance(fixture,dict) or _vector(fixture.get('axis'))!=axis:
                raise ValueError('装夹计划与刀轴顺序不一致')
            support=_vector(fixture.get('support'))
            # Match WorkbenchStations.select, including accumulated roundoff
            # against the first support in this consecutive run.
            if last is None or math.dist(last,support)>=1.e-6:
                station+=1
                last=support
            if type(fixture.get('station')) is not int or fixture['station']!=station:
                raise ValueError('原装夹编号与连续支承顺序不一致')
    counts=Counter(vectors)
    return [(i,v) if counts[v]>1 else v for i,v in enumerate(vectors)]


def frame_rows(expanded,pos,axis):
    """Read precisely the requested visit. Never reuse an earlier visit's rows."""
    if not expanded:return ()
    v=_vector(axis)
    keys=list(expanded)
    if type(pos) is not int or not 0<=pos<len(keys) or keys[pos] not in (v,(pos,v)):
        raise ValueError('装夹次序或刀轴与预览不一致')
    return expanded[keys[pos]]


def candidate_rows(preview,pre,occupied=()):
    """Expand every provisional step in NC order, retaining original operation IDs."""
    import WorkbenchProcess as process
    import WorkbenchLabels as captions
    items={v['record']['name']:v for v in pre['items']}
    if not items or len(items)!=len(pre['items']):raise ValueError('预览工序缺失或重名')
    names=[row[0] for group in preview.values() for row in group]
    if len(names)!=len(items) or set(items)!=set(names):raise ValueError('候选工序与装夹清单不一致')
    entries={key:entry for group in preview.values() for key,entry in group}
    labels=process.titles(names,entries,{},occupied)
    result={}
    for frame,group in preview.items():
        result[frame]=[]
        for key,entry in group:
            item=items[key]
            r=item['record']
            desc=[key,r.get('tool') or '刀具待核']
            if item['conditional']:desc.insert(0,'按余量决定')
            if not r.get('rpm') or not r.get('feed'):desc.append('继承参数，算刀前回读')
            else:desc.append('S%g F%g'%(r['rpm'],r['feed']))
            if r.get('peck_mm') is not None:desc.append('啄深 %g mm'%r['peck_mm'])
            if r.get('stepdown') is not None:
                prefix={'AxialDistance':'每圈下降 %g mm','AxialStepover':'层距上限 %g mm'}.get(r.get('axial_mode'),'ap %g')
                desc.append(prefix%r['stepdown'])
            if r.get('stepover') is not None:desc.append('ae %g'%r['stepover'])
            if entry.get('mill_mode') and r.get('allowance') is not None:
                desc.append('留量 %g mm'%r['allowance'])
            if r.get('ramp_deg') is not None:desc.append('螺旋角 %g°'%r['ramp_deg'])
            if entry.get('feature_id'):desc.append(entry['feature_id'])
            if entry.get('mill_mode')=='bore':
                desc.append(captions.hole_origin(dict(template='hole_making',subtype='HOLE_MILLING'),preview=True))
            elif entry.get('mill_mode'):
                desc.append(captions.mill_preview(entry['mill_mode'],r.get('subtype')))
            if entry.get('stage'):
                source=(captions.drill_preview(entry['stage']) if entry.get('hole_adapter')
                        else captions.hole_origin(entry['stage'],preview=True))
                if source:desc.append(source)
            result[frame].append((labels[key],' · '.join(desc)))
    return result


def _ordered_holes(chain,axis,ports,job):
    def sort_key(step):
        _,ev,tool,seg=step
        return int(ev['name'].rsplit('_',1)[-1]),tool['selected_id'],seg['center']
    for source,ev,tool,seg in sorted(chain,key=sort_key):
        if tuple(seg['axis'])!=axis or (source['kind']=='indexed_port')!=ports:continue
        stage=dict(ev['stage'])
        sub=stage['subtype']
        stage['title']={'SPOT_DRILLING':'定心','DRILLING':'钻孔','COUNTERBORING':'扩孔至台肩',
                        'HOLE_MILLING':'螺旋铣台肩'}.get(sub,sub)
        route=job.get('port_routes',{}).get(source['feature_id'],{})
        if sub=='HOLE_MILLING' and route.get('seat_plan',{}).get('pattern')=='Spiral':
            stage['title']='预孔内下刀 · 分层铣台肩'
        yield ev['name'],dict(stage=stage,feature_id=source['feature_id'],hole_adapter=True)


def plan(r,job,chain=None,*,simulation=True,material=None,machine=None,preview=None):
    """Inspect indexed candidates before NX creation, without claiming actual IPW hits.

    Supply chain from WorkbenchIndexed.sequence for the final preflight.
    With chain=None the preview uses a private job copy and the existing planners.
    """
    import WorkbenchIndexed as indexed
    import WorkbenchCatalogCutters as catalog
    job=deepcopy(job)
    # JSON receipts store the side/rear tuples as lists.
    for key in ('side','rear'):
        if isinstance(job.get(key),list):
            job[key]=tuple(job[key])
    cfg=r.get('config') or {}
    context=(r.get('process_lookup') or {}).get('context') or {}
    context_material=context.get('material')
    caps={k:cfg[k] for k in ('rpm_max','feed_max','tool_rpm_max','ramp_max',
                             'hardness_hrc','hardness_hb') if k in cfg}
    if str(cfg.get('material') or '').strip().upper() not in ('','UNKNOWN','未知'):
        caps['material']=cfg['material']
        if context_material:
            caps['context_material']=context_material
    elif context_material:
        caps['material']=context_material
    faces={f['tag']:f for f in (r.get('analysis') or {}).get('faces',())}
    notes=[]
    failures=[]
    for origin,source in (('排程',job),('工件',r.get('analysis') or {}),('工艺',r.get('process_lookup') or {}),
                          ('配置',cfg),('工艺上下文',context)):
        failures.extend(origin+' · '+issue for issue in limits.unit_errors(source))
    # Projected overrides and min/max clamps must never mask a bad request.
    for key in ('spindle_rpm','cut_feed','approach_feed','retract_feed','depth_per_cut','stepover','tolerance'):
        value=cfg.get(key)
        if value is not None and (not _number(value) or value<=0):
            failures.append('工艺输入必须为有限正数 '+key)
    records=[]
    cache={}
    cuts=job.get('cuts') or {}
    if chain is None:
        chain=[]
        if job.get('holes') or job.get('large'):
            try:
                chain=list(_preview_holes(r,job,faces))
            except (ValueError,KeyError,OSError,ImportError,TypeError):
                failures.append('预览未能绑定全部钻孔候选，需在排程后重新预检')
    if preview is not None or job.get('strategy'):chain=list(chain)
    for source,ev,tool,seg in chain:
        sub=ev['stage']['subtype']
        row=_base(ev['name'],sub,tool,cfg,cache)
        row.update(depth=seg.get('depth'),hole_diameter=seg.get('diameter'))
        if sub=='SPOT_DRILLING':
            row['kind']='spot'
        if sub=='HOLE_MILLING':
            route=job.get('port_routes',{}).get(source.get('feature_id'),{})
            seat=route.get('seat_plan',{})
            if seat.get('pattern')=='Spiral':
                row['stepdown']=seat['layer_limit_mm']
            elif seat:
                row['ramp_deg']=1.
        records.append(row)
    if job.get('strategy'):
        if job['strategy']=='channel' and 'channel_pair' in job:
            import WorkbenchChannel as channel
            chosen=channel.verified_tools(r,job,indexed.p4.mills(r['process_lookup']['tool_library']))
            if cuts and any(cuts.get(t['name'])!=t for t in chosen):
                raise ValueError('流道粗精铣刀与刀库来源不一致')
            cuts={t['name']:t for t in chosen}
        if not cuts:
            ref=(r.get('process_lookup') or {}).get('tool_library')
            if ref:
                try:
                    mills=indexed.p4.mills(ref)
                    for t in mills:
                        cuts[t['name']]=t
                except (ValueError,KeyError,OSError,ImportError,TypeError):
                    failures.append('预览未能绑定铣刀库，未推定规格')
            for code in ('08-00100-00020','08-00200-01003','08-00200-03060'):
                t=catalog.spec(code)
                cuts[t['name']]=t
        # Expand all conditional branches on the private copy. They are
        # candidate checks only, never evidence of residual stock or removal.
        tags=set(faces)
        for key in ('bevels','inside_bevels','marking_floors','sharp_marks','floors','shell'):
            tags.update(job.get(key,()))
        for v in job.get('large',()):
            tags.update(v.get('face_tags',()))
        def mill(name,cutter,mode='rough',tags=(),feature=None):
            t=cuts.get(cutter) or dict(name=cutter)
            records.append(_mill(name,t,mode,job,cfg,feature,cache))
            if preview is not None:
                desc=indexed.CHANNEL_REGIONS[name] if job['strategy']=='channel' else ''
                group.append((name,dict(region=desc,mill_mode=mode)))
        axes=job.get('axes') or ([indexed.Z,indexed.BACK] if job.get('strategy')=='opposed' else [])
        if not axes:
            notes.append('预览缺少装夹轴，区域铣削工序待核')
        keys=frame_keys(axes,job.get('fixtures'))
        # Runtime dispatches each drill segment by its axis alone. Refuse an
        # ambiguous owner instead of duplicating a cut at every matching visit.
        visits=Counter(map(tuple,axes))
        if any('axis' in seg and visits[_vector(seg['axis'])]!=1 for _,_,_,seg in chain):
            raise ValueError('钻孔工序无法唯一对应装夹方向')
        groups={key:[] for key in keys}
        for key,axis in zip(keys,axes):
            group=groups[key]
            if tuple(axis)==indexed.Z and job['strategy']=='opposed' and not tags:
                failures.append('首装缺少几何证据，正面工序待核')
                continue
            axis=tuple(axis)
            def ports():
                if preview is not None:group.extend(_ordered_holes(chain,axis,True,job))
            def bores():
                if preview is not None:group.extend(_ordered_holes(chain,axis,False,job))
            if indexed.early_drilling(job):
                indexed.regions(job,axis,mill,lambda:tags,ports,lambda:tags,cut_bores=bores)
            else:
                indexed.regions(job,axis,mill,lambda:tags,ports,lambda:tags)
                bores()
        if len(records)!=len({row['name'] for row in records}):
            raise ValueError('定轴候选工序编号重复，无法区分重装夹工序')
        if preview is not None:
            preview.clear()
            preview.update(groups)
    else:
        notes.append('当前路径仅复核显式排程，未提供的区域铣削参数待核')
    for row in records:
        row.update(caps)
    report=check(records,simulation=simulation,material=material,machine=machine)
    report['review'].extend(notes)
    if failures:
        report['errors'].extend(failures)
        report['allowed']=False
    return report
