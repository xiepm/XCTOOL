"""Typed NX 2412 views. Keep the opaque UF value marked pending."""
import math
from WorkbenchProcessLimits import finite_number, unit_errors
from WorkbenchVariableRead import _STEPS, check_inactive, inactive_view, step_evidence

NOTES={
    5:'显示刀轨，不能作为切削运动证据',
    6:'显示刀具，不能代替装夹或干涉检查',
    7:'显示图案，不能由显示比例推算尺寸',
    146:'刀轨锁定时间，未锁定时不适用',
    2034:'通道清单，另核多通道同步',
    8100:'核对几何角色与特征加工区域、模型深度',
    1690:'核对径向或边界步距模式和可变分次表',
    7247:'孔铣轴向分次，螺旋下刀另查每转驱动方式',
    7465:'钻孔循环可变分层，另查啄钻深度'}
_DISPLAY={5:('PathDisplayType','PathNormalType','SuppressPathDisplayFlag','FeedDisplayFlag','ArrowDisplayFlag'),
          6:('ToolDisplayType','ToolDisplayFrequency','PercentOfTool'),
          7:('PatternDisplayType','PatternDisplayFrequency','PatternXOffset','PatternYOffset','PatternZOffset')}
_DISPLAY_MORE={5:('ReplaySpeed','LineNumberDisplayFlag','PercentOfTool'),7:('PatternFile',)}
_REASONS={'inactive':'不适用（已核实停用）','read_failed':'读取失败','missing_evidence':'缺原始依据',
          'blocked':'分次表拦截'}


def _display_field(display,name):
    v=getattr(display,name)
    if name.endswith('Type'):
        v=int(str(v))
    if name.endswith('Flag'):
        valid=type(v) is bool
    elif name=='PatternFile':
        valid=type(v) is str
    elif name=='ReplaySpeed':
        valid=type(v) is int and 1<=v<=10
    elif name=='PercentOfTool':
        valid=finite_number(v) and 1<=v<=100
    else:
        valid=finite_number(v)
    if not valid:raise ValueError(name)
    return v


def _view(key,setup,op,b):
    if key in _DISPLAY:
        display=b.PathDisplayOptions
        fields={}
        # CAM_OperationDisplayOptionsBuilder.hxx. These are viewer settings.
        # They neither encode the raw UF flags nor describe actual cutting feeds.
        missing=[]
        for name in _DISPLAY[key]+_DISPLAY_MORE.get(key,()):
            try:
                fields[name]=_display_field(display,name)
            except Exception:
                missing.append(name)
        message='仅回读显示设置，原始结构仍未解码'
        if missing:message='读取失败 · '+'、'.join(missing)+' · 显示结构仍待核'
        return dict(via='PathDisplayOptions',status='partial' if fields else 'unresolved',
                    fields=fields,message=message)
    if key==146:
        locked=setup.IsToolPathLocked(op)
        if type(locked) is not bool:raise ValueError('未读到刀轨锁定状态')
        return dict(via='IsToolPathLocked',status='partial' if locked else 'inactive',fields=dict(locked=locked),
                    message='已锁定，时间待核' if locked else '当前未锁定，锁定日期不适用')
    if key==2034:
        channel=b.ChannelName
        if type(channel) is not str:raise ValueError('未读到当前通道')
        # UF_PARAM_MCT_ALL_CHANNEL_IDS is a VLA of strings, not a scalar.
        # Preserve order and distinguish a typed empty array from no evidence.
        try:
            raw=op.GetStringArrayValue('All Channel IDS')
            if not isinstance(raw,(list,tuple)) or not all(type(v) is str for v in raw):
                raise ValueError('通道数组类型不符')
            ids=list(raw)
            message='GetStringArrayValue 回读 %d 项，不能据此判定机床通道数量或同步状态'%len(ids)
        except Exception:
            ids=None
            message='读取失败 · GetStringArrayValue 未取得有效通道数组'
        return dict(via='ChannelName',status='partial',fields=dict(channel=channel),
                    channel_ids=ids,message=message)
    raise ValueError('未适配的原生字段')


def _require_metric(op,nx):
    try:
        units=op.OwningPart.PartUnits
        if units is not None and type(units) not in (bool,float) and units==nx.BasePart.Units.Millimeters:
            return
    except Exception as exc:
        raise ValueError('无法回读 NX 零件单位') from exc
    raise ValueError('零件单位未确认为毫米，禁止按 mm 和 mm/min 解释原生参数')


def collect(rows,setup,op,b,nx):
    values={p['id']:p.get('value') for p in rows}
    # A live snapshot can contain cutting rates without a variable table.
    # Stop before resolve_feeds labels NX PerMinute as mm/min.
    if op is not None and not values:
        raise ValueError('NX 原生参数清单为空，无法核实生效单位和参数')
    rates=17 in values or 4005 in values
    if op is not None and rates:
        _require_metric(op,nx)
    for p in rows:
        k=p['id']
        if k not in NOTES or 'pending' not in p:continue
        try:
            if k in _STEPS:
                if p.get('type')!=22:raise ValueError('分次表类型变化')
                if op is not None and not rates:_require_metric(op,nx)
                v=step_evidence(k,nx,b,values,live=op is not None)
            elif k==8100:
                if p.get('type')!=20 or p.get('name')!='Geometry Roles':
                    raise ValueError('几何角色类型或名称变化')
                import WorkbenchRoleRead
                v=WorkbenchRoleRead.read(op,b,nx)
            else:
                if k in _DISPLAY and p.get('type')!=4:raise ValueError('显示参数类型变化')
                if k==146 and p.get('type')!=8:raise ValueError('锁定时间类型变化')
                if k==2034 and (p.get('type')!=20 or p.get('name')!='All Channel IDS'):
                    raise ValueError('设备通道参数类型或名称变化')
                v=_view(k,setup,op,b)
        except ValueError as exc:
            v=dict(via='NXOpen',status='unresolved',message='缺依据或冲突 · '+str(exc)[:100])
        except Exception:
            v=dict(via='NXOpen',status='unresolved',message='读取失败 · 无法核实生效状态')
        p['effective']=v


def pending_reason(p,values=None):
    """Disjoint accounting of raw pending items, separate from typed status.

    An opaque type is not evidence of a failed call. Old receipts did not
    record every attempted getter. Never infer failure from a missing key.
    """
    if 'pending' not in p:return None
    key=p['id']
    e=p.get('effective') or {}
    if (p['pending']=='无法独立回读' or e.get('message','').startswith('读取失败 · ')
            or (key==2034 and 'channel_ids' in e and e['channel_ids'] is None)):
        return 'read_failed'
    if e.get('status')=='blocked' and key in _STEPS:return 'blocked'
    if e.get('status')=='inactive' and 'value' not in p:
        if (key==146 and p.get('type')==8 and e.get('via')=='IsToolPathLocked'
                and e.get('fields',{}).get('locked') is False):
            return 'inactive'
        if (key in _STEPS and p.get('type')==22 and inactive_view(key,e)
                and (values is None or check_inactive(key,e,values))):
            return 'inactive'
    return 'missing_evidence'


def pending_counts(items):
    """Count each pending row once, including inherited values and unknown IDs."""
    result=dict.fromkeys(_REASONS,0)
    for item in items:
        values={p['id']:p.get('value') for p in item['native']}
        for p in item['native']:
            reason=pending_reason(p,values)
            if reason:result[reason]+=1
    return result


def _numeric(value):
    # Includes vector and VLA components. The UF inventory serializes
    # non-finite doubles as strings; text UF parameters are handled separately.
    if isinstance(value,(list,tuple)):
        return all(_numeric(item) for item in value)
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _native_error(p,process):
    # resolve_feeds runs AFTER collect. Use its exact map, including the
    # first/last cut and crossover that are absent from the seven scalar rates.
    key=p['id']
    value=p.get('value')
    if key in process._FEEDS:
        if ('pending' in p or p.get('via')!='FeedsBuilder' or not isinstance(value,(tuple,list))
                or len(value)!=2 or not finite_number(value[0]) or value[0]<0):
            return '进给未读全或数值无效'
        rate,unit=value
        if unit not in process._UNITS.values() or unit==process._UNITS['0']:
            return '进给单位未知'
        if key==17 and (rate<=0 or unit!='mm/min'):
            return '切削进给须为正值且单位为 mm/min'
    elif key in (1000,1001,1002,1017,4005):
        if not finite_number(value) or value<=0 or (key==1017 and type(value) is not int):
            return '刀具尺寸、刃数或转速未读全或无效'
    elif key==4013 and (type(value) is not int or value!=1):
        return '未核实主轴转速启用状态'
    elif key==109:
        if (not isinstance(value,(tuple,list)) or len(value)!=2
                or not all(finite_number(v) and v>=0 for v in value) or max(value)<=0):
            return '内外公差未读全或无效'
    elif key in (4003,4004,5765,42,7425,7426):
        if not finite_number(value):
            return '原生数值缺失或非有限'
    elif p.get('type') in (6,11,12,13,16,17,18) and 'value' in p and not _numeric(value):
        return '原生数值非有限或类型不符'


def fixed_rpm_evidence(rows,record,*,micro_catalog=None):
    """Separate active RPM and mm/min from stored nominal values, using receipts only.

    NX 2412 UGOPEN/uf_param_indices.h: spindle_mode_rpm=0, RPM_TOG=1.
    This narrow calculation mirrors the straight-mill geometry and inactive
    circular feed compensation checks of WorkbenchFeedDrive._rpm_capture.
    It does not infer a spindle word, actual chip thickness or a machine speed.
    """
    if micro_catalog is not None:
        import WorkbenchCatalogCutters as catalog
        t=micro_catalog
        if (record.get('kind')!='micro' or record.get('builder') not in ('CavityMillingBuilder','ZLevelMillingBuilder')
                or t.get('sourcekind')!='micro' or t!=catalog.spec(t['catalog_code'])
                or record.get('source_name')!=t['name'] or record.get('tool_id')!=t['selected_id']
                or record.get('flutes')!=t['teeth'] or
                any(record.get(field)!=t['dimensions_mm'][key] for field,key in
                    (('d','D'),('length','L'),('fl','FL'),('radius','R')))):
            raise ValueError('缺少原始微刀型号、几何或工步依据')
    elif record.get('builder') not in ('CavityMillingBuilder','ZLevelMillingBuilder',
            'VolumeBased25DMillingOperationBuilder','CylinderMillingBuilder') or record.get('kind')!='flat':
        raise ValueError('缺少直刃平底铣刀与受支持构建器证据')
    issues=unit_errors(record)
    if issues or 'feed_raw' in record:
        raise ValueError('固定转速复算单位冲突 · '+('、'.join(issues) or 'feed_raw'))
    if not finite_number(record.get('radius')) or record['radius']!=0:
        raise ValueError('未核实直刃平刀刀尖半径')
    raw={}
    for p in rows:
        key=p['id']
        if type(key) is not int or key in raw:
            raise ValueError('原生标识缺失或重复')
        raw[key]=p

    def value(key):
        item=raw.get(key,{})
        if 'pending' in item or 'value' not in item:
            raise ValueError('名义参数核对缺少 UF'+str(key))
        return item['value']

    def same(a,b):
        return finite_number(a) and finite_number(b) and math.isclose(a,b,rel_tol=1.e-12,abs_tol=1.e-10)

    for key,expected in ((4008,0),(4013,1),(201,0)):
        v=value(key)
        if type(v) is not int or v!=expected:
            raise ValueError('固定转速、主轴启用或圆弧进给补偿模式未核实 UF'+str(key))
    for key in (1003,1004,1005,1008):
        v=value(key)
        if not finite_number(v) or v!=0:
            raise ValueError('刀具锥度或圆角不适用于直刃平刀名义复算 UF'+str(key))
    feed=value(17)
    if (not isinstance(feed,(list,tuple)) or len(feed)!=2 or feed[1]!='mm/min'
            or raw[17].get('via')!='FeedsBuilder'):
        raise ValueError('UF17 未核实每分钟进给')
    rpm,d,z=value(4005),value(1000),value(1017)
    if type(z) is not int or type(record.get('flutes')) is not int:
        raise ValueError('UF1017 有效刃数类型异常')
    for field,v in (('rpm',rpm),('d',d),('flutes',z),('feed',feed[0])):
        if not same(v,record.get(field)) or v<=0:
            raise ValueError('固定转速驱动依据缺失或不符 '+field)
    for key in (4003,4004):
        if not finite_number(value(key)) or value(key)<=0:
            raise ValueError('储存值缺失或无效 UF'+str(key))
    vc=math.pi*d*rpm/1000.
    fz=feed[0]/rpm/z
    if not all(finite_number(v) and v>0 for v in (vc,fz)):
        raise ValueError('名义复算结果异常')
    return dict(name=record['name'],rpm=rpm,feed_mm_min=feed[0],diameter_mm=d,flutes=z,
                stored_vc=value(4003),calculated_vc=vc,speed_matches=same(value(4003),vc),
                stored_fz=value(4004),calculated_fz=fz,feed_matches=same(value(4004),fz))


def nominal_review(proof):
    """Return an explicit review for each mismatch, without changing the original data."""
    for key,quantity,match,unit in ((4003,'vc','speed_matches','m/min'),(4004,'fz','feed_matches','mm/齿')):
        if not proof[match]:
            yield ('UF%d 储存 %s %s，名义复算 %s %s。固定转速 UF4005 为 %s r/min，'
                   '切削进给 UF17 为 %s mm/min，储存值差异待核'%(
                       key,proof['stored_'+quantity],unit,proof['calculated_'+quantity],unit,
                       proof['rpm'],proof['feed_mm_min']))


def check(rows,assessment):
    import WorkbenchProcess as process
    groups={k:[] for k in _REASONS}
    errors=assessment['errors']
    values={p['id']:p.get('value') for p in rows}
    seen=set()
    for p in rows:
        key=p['id']
        if key in seen:errors.append('原生参数重复 · UF %d'%key)
        seen.add(key)
        reason=pending_reason(p,values)
        if key in _STEPS and reason!='inactive':
            e=p.get('effective') or {}
            msg=('分次表与原始驱动值或分次次数冲突' if e.get('status')=='inactive'
                 else e.get('message','分次表生效状态未知'))
            errors.append('UF %d · %s'%(key,msg))
        if reason:groups[reason].append(str(key))
        issue=_native_error(p,process)
        if issue:
            errors.append('UF %d · %s'%(key,issue))
            if key in (4003,4004,5765,42,7425,7426) and 'value' in p and not finite_number(p['value']):
                # The caller immediately uses these raw operands in arithmetic.
                # Reject a serialized non-number without rewriting the witness.
                if 'recommendation' in assessment:assessment['recommendation']=None
                raise ValueError(errors[-1])
        elif key==5765 and p['value']>0 and 'recommendation' in assessment:
            # crosscheck reports this collision immediately after this call.
            assessment['recommendation']=None
    for reason,ids in groups.items():
        if ids and reason!='blocked':
            assessment.setdefault('review',[]).append('原生参数%s · UF %s'%(_REASONS[reason],'、'.join(ids)))
    if errors and 'recommendation' in assessment:assessment['recommendation']=None


def describe(p):
    e=p.get('effective')
    if not e:return ''
    data=[_REASONS.get(pending_reason(p),''),e['via'],e.get('mode',''),e['message']]
    if e.get('fields'):data.extend('%s=%s'%v for v in e['fields'].items())
    if e.get('channel_ids') is not None:data.append('设备通道列表 '+repr(e['channel_ids']))
    if e.get('entries'):
        data.extend('分次 %d / 值 %g / 意图 %d'%(v['passes'],v['value'],v['intent']) for v in e['entries'])
    return ' · '.join(s for s in data if s)


def totals(items):
    rows=[p for row in items for p in row['native'] if 'pending' in p]
    counts={'inactive':0,'partial':0,'unresolved':0,'blocked':0}
    for p in rows:counts[p.get('effective',{}).get('status','unresolved')]+=1
    return counts
