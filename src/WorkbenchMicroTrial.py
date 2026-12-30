"""NS TOOL simulation schedules. Incomplete evidence never releases a job."""
import math
import WorkbenchProcessLimits as limits

MSE,MHR_SHORT,MHR_LONG=limits._NS


def positive(v):
    return type(v) in (int,float) and 0<v<1.e100 and math.isfinite(v)


def marking_step(name,tool,requested):
    """Bound simulation path spacing, not actual engagement. Half a diameter
    is a local trial for ordinary shallow floors, not a catalog cutting value.
    """
    import WorkbenchCatalogCutters as catalog
    if name not in ('REST_MARK','REST_SHARP'):
        raise ValueError('非字槽工序不可使用字槽步距')
    if requested is not None and not positive(requested):
        raise ValueError('字槽步距必须是有限正数')
    d=tool.get('dimensions_mm',{}).get('D')
    if not positive(d):raise ValueError('未核实字槽刀具直径')
    standard=(name=='REST_MARK' and tool.get('catalog_code')==MSE and
              all(tool.get(k)==v for k,v in catalog.spec(MSE).items()))
    limit=d*.5 if standard else min(.08,d*.4)
    return min(limit,requested) if requested is not None else limit


def point(row):
    import WorkbenchCatalogCutters as catalog
    if row.get('kind')!='micro':return
    key=str(row.get('tool_id','')).split(':')
    if len(key)!=3 or key[0]!='catalog' or key[1] not in limits._NS:return
    code=key[1]
    tool=catalog.spec(code)
    dims=tool['dimensions_mm']
    if (row['tool_id']!=tool['selected_id'] or row.get('tool')!=tool['name']
            or any(row.get(k)!=v for k,v in dict(d=dims['D'],fl=dims['FL'],length=dims['L'],
                   radius=dims['R'],flutes=tool['teeth']).items())):return
    if row.get('subtype') not in ('CAVITY_MILL','ZLEVEL_PROFILE_STEEP'):return
    if code==MSE and row['subtype']!='CAVITY_MILL':return
    material=str(row.get('material') or '').strip().upper()
    hypothetical=material in ('','UNKNOWN','未知')
    if hypothetical:
        if row.get('hardness_hrc') is not None or row.get('hardness_hb') is not None:return
        material='S50C'
    mode='SLOTTING' if code==MSE else 'MILLING'
    # Use one complete table row. The source material stays unchanged.
    target={k:row[k] for k in ('d','fl','length','radius','flutes','tool','tool_id','kind')}
    target.update(material=material,process_mode=mode)
    for k in ('depth','hardness_hrc','hardness_hb','heat_treatment'):
        if k in row:target[k]=row[k]
    assessment=limits.assess(target)
    ref=assessment['recommendation']
    if not ref or ref['code']!=code or ref['feed_mm_min'][0]!=ref['feed_mm_min'][1]:return
    return dict(hypothetical=hypothetical,reference_material=material,reference_mode=mode,
                reference=ref,sources=assessment['sources'],simulation_only=True,production_release=False)


def adjust(row,cfg):
    proof=point(row)
    if not proof:return
    if not positive(row.get('approach_feed')):return
    if row['subtype']=='CAVITY_MILL' and (
            not positive(row.get('stepover')) or row['stepover']>row['d']
            or not positive(row.get('ramp_deg'))):return
    ref=proof['reference']
    rpm=ref['rpm']
    feed=ref['feed_mm_min'][0]
    # Never increase requested spindle or contact feeds. Retain reference
    # chip load, and the incoming engagement ratio for trial purposes.
    limits_n=[row.get('rpm'),rpm]+[row[k] for k in ('rpm_max','tool_rpm_max') if row.get(k) is not None]
    limits_f=[row.get('feed'),feed]+[row[k] for k in ('feed_max',) if row.get(k) is not None]
    approach=cfg.get('approach_feed')
    if not all(positive(v) for v in limits_n+limits_f+[row.get('stepdown'),row.get('retract_feed'),approach]):return
    n=math.floor(min(min(limits_n),rpm*min(limits_f)/feed))
    if n<1:return
    f=feed*n/rpm
    ap=min(row['stepdown'],ref['ap_mm'])
    enter=min(approach,f,f*approach/row['feed'])
    leave=min(row['retract_feed'],f)
    request={k:row.get(k) for k in ('rpm','feed','approach_feed','retract_feed','stepdown','stepover')}
    request['engage_feed']=approach
    proof.update(request=request,reference_ratio=n/rpm,input_errors=limits.assess(row)['errors'])
    row.update(trial_rates=True,rpm=float(n),feed=f,approach_feed=enter,engage_feed=enter,
               step_feed=f,retract_feed=leave,departure_feed=leave,stepdown=ap)
    if row['subtype']=='CAVITY_MILL':row['ramp_deg']=1.
    return proof


def description(proof):
    ref=proof['reference']
    return ('未知材料，假设 ' if proof['hypothetical'] else '对照 ')+proof['reference_material']+(
        ' 开槽' if proof['reference_mode']=='SLOTTING' else ' 长颈铣')+(
        ' · %s · 等比试算 %.2f%% · 未核实装夹与排屑，禁止上机'%(ref['code'],100*proof['reference_ratio']))


def _check_local(row,mode,cfg):
    """Check the effective trial against explicit, possibly tighter local limits."""
    material=str(cfg.get('material') or '').strip().upper()
    if material not in ('','UNKNOWN','未知') and material!=str(row.get('material') or '').strip().upper():
        raise ValueError('微刀试算材料已变化，请重新预检')
    for key in ('hardness_hb','hardness_hrc'):
        if cfg.get(key) is not None and cfg[key]!=row.get(key):
            raise ValueError('微刀试算材料硬度已变化 '+key)
    # WorkbenchMultiside replaces global depths and stepovers by local
    # template requests. Compare with the selected cut, not the global inputs.
    caps={'rpm_max':('rpm',),'tool_rpm_max':('rpm',),
          'feed_max':('feed','approach_feed','engage_feed','step_feed','departure_feed','retract_feed'),
          'depth_per_cut':('stepdown',)}
    if mode=='rough':
        caps.update(stepover=('stepover',),ramp_max=('ramp_deg',))
    for key,fields in caps.items():
        limit=cfg.get(key)
        if limit is None:continue
        if not positive(limit) or (key=='ramp_max' and limit>90):
            raise ValueError('微刀执行参数上限无效 '+key)
        if any(not positive(row.get(k)) or row[k]>limit for k in fields):
            raise ValueError('微刀试算不满足当前执行约束 '+key)


def bind(pre,name,tool,mode,cfg):
    import WorkbenchCatalogCutters as catalog
    if tool.get('sourcekind')!='micro':return
    if (pre.get('allowed') is not True or pre.get('errors')!=[]
            or pre.get('simulation_only') is not True or pre.get('production_release') is not False):
        raise ValueError('微刀预检状态不符 '+name)
    code=tool.get('catalog_code')
    if code not in limits._NS or any(tool.get(k)!=v for k,v in catalog.spec(code).items()):
        raise ValueError('目录刀具或装夹尺寸已变化 '+name)
    hits=[v for v in pre['items'] if v['record']['name']==name]
    if len(hits)!=1:raise ValueError('微刀预检身份不唯一 '+name)
    hit,=hits
    r=hit['record']
    proof=hit.get('micro_trial')
    if (hit['assessment']['errors'] or not proof or r['tool_id']!=tool['selected_id']
            or not proof.get('simulation_only') or proof.get('production_release') is not False
            or r['subtype']!={'rough':'CAVITY_MILL','steep_finish':'ZLEVEL_PROFILE_STEEP'}.get(mode)):
        raise ValueError('缺少匹配的微刀试算工况，保留原工程 '+name)
    request=proof['request']
    settings={'spindle_rpm':'rpm','cut_feed':'feed','retract_feed':'retract_feed','approach_feed':'engage_feed'}
    if (r.get('conditional') is not True or hit.get('conditional') is not True or r.get('trial_rates') is not True
            or any(cfg.get(k)!=request.get(v) for k,v in settings.items())
            or r.get('stepover')!=request.get('stepover')
            or r.get('ramp_deg')!=(1. if mode=='rough' else None)):
        raise ValueError('微刀试算输入已变化 '+name)
    source=dict(r,**request)
    recovered=adjust(source,cfg)
    if 'air_transfer_mm_min' in proof:split_air(source,cfg,recovered)
    fields=('rpm','feed','approach_feed','engage_feed','departure_feed','retract_feed','step_feed','stepdown')
    if recovered!=proof or any(source[k]!=r[k] for k in fields):
        raise ValueError('微刀参数与预检记录变化 '+name)
    _check_local(r,mode,cfg)
    result=dict(spindle_rpm=r['rpm'],cut_feed=r['feed'],approach_feed=r['engage_feed'],
                retract_feed=r['departure_feed'],depth_per_cut=r['stepdown'])
    if 'air_transfer_mm_min' in proof:result['air_transfer_mm_min']=proof['air_transfer_mm_min']
    if mode=='rough':
        if name in ('REST_MARK','REST_SHARP') and r['stepover']>marking_step(name,tool,None):
            raise ValueError('微刀步距超过预检模板上限 '+name)
        result['stepover']=r['stepover']
    return result


def verify(builder,cam,cc,cfg,mode):
    feeds=builder.FeedsBuilder
    def same(value,expected,key):
        if not math.isclose(value,expected,abs_tol=1.e-7,rel_tol=1.e-8):
            raise ValueError('微刀参数回读不符 '+key)
    if not feeds.SpindleRpmToggle:raise ValueError('微刀主轴未启用')
    same(feeds.SpindleRpmBuilder.Value,cfg['spindle_rpm'],'rpm')
    expected=cc._feeds(cfg)
    if 'air_transfer_mm_min' in cfg:
        expected.update(FeedApproachBuilder=cfg['air_transfer_mm_min'])
    for k,v in expected.items():
        field=getattr(feeds,k)
        if field.Unit!=cam.FeedRateUnit.PerMinute:raise ValueError('微刀进给单位不符 '+k)
        same(field.Value,v,k)
    d=builder.CutLevel.GlobalDepthPerCut
    if d.StepoverType!=cam.StepoverBuilder.StepoverTypes.Constant:raise ValueError('微刀切深模式变化')
    cc._core._length_readback(d,'DistanceBuilder',cfg['depth_per_cut'],cam,True)
    cc._core._length_readback(builder,'DepthPerCut',cfg['depth_per_cut'],cam)
    if mode=='rough':
        if builder.BndStepover.StepoverType!=cam.StepoverBuilder.StepoverTypes.Constant:
            raise ValueError('微刀步距模式变化')
        cc._core._length_readback(builder.BndStepover,'DistanceBuilder',cfg['stepover'],cam,True)



# NX 2412 standard CLSF display conventions observed in this workbench.
# They describe programmed motion, never cutter engagement.
_PAINT={31:'profile',36:'cross',42:'engage',37:'depart',211:'transfer'}


def _top_links(motions):
    """Classify level motion between vertical lift and descent for timing only.

    A color does not establish clearance. Require the highest observed Z,
    the +Z frame, and three complete consecutive straight segments.
    """
    top=max((m['end_mm'][2] for m in motions if m.get('end_mm')),default=None)
    for i in range(1,len(motions)-1):
        a,b,c=motions[i-1:i+2]
        p=b.get('start_mm')
        q=b.get('end_mm')
        if not (p and q and p[2]==q[2]==top and p[:2]!=q[:2]):
            continue
        if not all(m.get('fixed_plus_z') and m.get('geometry_complete')
                   and not m.get('arc') and m.get('start_mm') for m in (a,b,c)):
            continue
        if (a['end_mm']==p and c['start_mm']==q
                and a['start_mm'][:2]==p[:2] and c['end_mm'][:2]==q[:2]
                and max(a['start_mm'][2],c['end_mm'][2])<top):
            yield b['line']


def motion_split(text,*,units=None,nx_minutes=None):
    """Integrate one complete +Z NX CLSF section between known positions.

    Assert the export's coordinate units when it lacks UNITS. The shared
    parser handles IPM/MMPM, arcs, integer TIMES and helical axial travel.
    Neither PAINT/SPEED nor the difference from NX time is a rapid rate.
    Unsupported geometry, feed units or modal ambiguity raise ValueError.
    """
    from validation import verify_clsf as cl
    if nx_minutes is not None and not positive(nx_minutes):
        raise ValueError('NX 工时无效')
    parsed=cl.parse_clsf(text,units=units)
    if parsed['diagnostics'] or len(parsed['sections'])!=1:
        errors=parsed['diagnostics']
        raise ValueError('CLSF 轨迹或单位不明 · '+(errors[0]['code'] if errors else '需单道工序'))
    section,=parsed['sections']
    top_links=set(_top_links(section['motions']))
    motions=iter(section['motions'])
    metrics={kind:dict(count=0,length_mm=0.,minutes=None if kind=='rapid' else 0.)
             for kind in (*_PAINT.values(),'rapid','unknown')}
    category='unknown'
    color=None
    rapid=False
    for number,raw,_ in cl._logical_lines(text):
        key,_,body=raw.upper().partition('/')
        key=key.strip()
        if key=='PAINT':
            fields=[v.strip() for v in body.split(',')]
            if fields[0]=='COLOR':
                color=int(fields[1]) if len(fields)==2 else None
                category=_PAINT.get(color,'unknown')
        elif key=='RAPID':
            rapid=True
        elif key=='FEDRAT':
            rapid=False
        elif key in ('GOTO','FROM'):
            motion=next(motions)
            if motion['line']!=number:
                raise ValueError('CLSF 刀位与标记不一致')
            if motion['kind']=='position':
                if motion is not section['motions'][0]:
                    raise ValueError('中途重置刀位，连接段待核')
                rapid=False
                continue
            length=motion['length_mm']
            if motion['mode']=='rapid':
                # A run without a second RAPID or renewed FEDRAT is ambiguous
                # between modal and single-move dialects. Never guess.
                if not rapid:
                    raise ValueError('快移后缺少明确的进给或快移标记')
                group=metrics['rapid']
            else:
                rate=(motion.get('feed') or {}).get('mm_per_minute')
                if motion['mode']!='feed' or not positive(rate):
                    raise ValueError('进给缺失或每转进给无法折算为每分钟进给')
                group=metrics['transfer' if color==186 and number in top_links else category]
                group['minutes']+=length/rate
            group['length_mm']+=length
            group['count']+=1
            rapid=False
    if rapid or not any(v['length_mm'] for v in metrics.values()):
        raise ValueError('缺少完整的有效刀位段')
    if not all(math.isfinite(v['length_mm']) and math.isfinite(v['minutes'] or 0.) for v in metrics.values()):
        raise ValueError('刀位长度或工时超出数值范围')
    feed=math.fsum(v['minutes'] for k,v in metrics.items() if k!='rapid')
    return dict(name=section['name'],nx_minutes=nx_minutes,feed_minutes=feed,
                unallocated_minutes=None if nx_minutes is None else nx_minutes-feed,
                segments=metrics)


def _micro_sections(folder,state,units):
    import hashlib
    import re
    from pathlib import Path
    phase=state['final_verification']
    if phase not in ('cleanup','original') or state.get('production_release') is not False:
        raise ValueError('缺少已知的仿真阶段')
    result=state[phase]
    raw=(Path(folder)/(phase+'.cls')).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=result['clsf_sha256']:
        raise ValueError('CLSF 摘要与最终仿真回执不一致')
    text=raw.decode('gb18030')
    names=state['operations']
    minutes=state['index_measurement']['minutes']
    starts=list(re.finditer(r'(?mi)^[ \t]*TOOL PATH/([^,\r\n]+)(?:,TOOL,([^\r\n]+))?[ \t]*\r?$',text))
    if (not names or len(set(names))!=len(names) or names!=[m[1].strip() for m in starts]
            or len(names)!=len(minutes) or not all(positive(v) for v in minutes)
            or result['operations']!=len(names)):
        raise ValueError('NX 工时、工序名称或刀位顺序不一致')
    if units not in ('mm','inch'):
        raise ValueError('必须指明导出坐标单位')
    declared={'mm':('MM','MILLIMETER','MILLIMETERS'),'inch':('INCH','INCHES')}[units]
    for record in re.findall(r'(?mi)^[ \t]*UNITS/([^\r\n]+)',text):
        if record.strip().upper() not in declared:
            raise ValueError('CLSF 文件内外单位不一致')
    tools={t['source_id']:t for t in state['tools'] if (t.get('catalog') or {}).get('sourcekind')=='micro'}
    chosen={}
    for ev in state['auxiliary']:
        name=ev['name']
        if ev.get('tool') not in tools and name not in ('REST_MARK','REST_SHARP','REST_CORNER'):
            continue
        if name in chosen or name not in names or ev.get('retained') is not True or ev.get('tool') not in tools:
            raise ValueError('微刀工序未保留、重复或无刀具证据')
        chosen[name]=tools[ev['tool']]['name']
    if not chosen or not set(names).intersection(('REST_MARK','REST_SHARP','REST_CORNER'))<=chosen.keys():
        raise ValueError('没有完整的微刀工序记录')
    rows=[]
    for i,head in enumerate(starts):
        name=names[i]
        if name not in chosen:continue
        if head[2] is None or head[2].strip()!=chosen[name]:
            raise ValueError('微刀与 CLSF 刀具名称不一致')
        end=starts[i+1].start() if i+1<len(starts) else len(text)
        row=motion_split(text[head.start():end],units=units,nx_minutes=minutes[i])
        points=sum(v['count'] for v in row['segments'].values())+1
        if row['name']!=name or result['motion']['operations'][name]['points']!=points:
            raise ValueError('微刀工序身份或刀位数变化')
        rows.append(row)
    return rows,math.fsum(minutes)


def motion_audit(folder,state,*,units='mm'):
    """Reconcile retained micro-tool paths. Diagnostics only, never a release gate."""
    try:
        rows,total=_micro_sections(folder,state,units)
        issues=[]
        for row in rows:
            if row['segments']['unknown']['count']:
                issues.append(row['name']+' 存在未分类进给段')
            # Only timing reconciliation uses the scalar readback tolerance.
            # Preserve the signed delta and both original durations in the report.
            from WorkbenchMeasure import RELATIVE
            if row['unallocated_minutes'] < -RELATIVE*row['nx_minutes']:
                issues.append(row['name']+' 进给积分大于 NX 工时，差额待核')
        micro=math.fsum(row['nx_minutes'] for row in rows)
        feed=math.fsum(row['feed_minutes'] for row in rows)
        summary=('微刀 %d 道 · NX 预计 %.3f 分钟 · 编程进给积分 %.3f 分钟 · 未分摊 %.3f 分钟'
                 '（含快移，未独立计时） · 刀位分类不证明实切' % (len(rows),micro,feed,micro-feed))
        if issues:summary+=' · 分类或差额待核'
        return dict(available=True,summary=summary,issues=issues,operations=rows,nx_minutes=total,
                    micro_minutes=micro,other_minutes=total-micro,production_release=False)
    except (KeyError,TypeError,IndexError,ValueError,ArithmeticError,ImportError,OSError,AttributeError,StopIteration) as exc:
        reason=str(exc) if isinstance(exc,ValueError) and not isinstance(exc,UnicodeError) else '缺少可核实的轨迹、工时或单位'
        return dict(available=False,summary='微刀工时待核 · '+reason,issues=[reason],
                    operations=[],production_release=False)


def air_transfer(cfg):
    """Programmed G1 travel between non-contact endpoints, in mm/min."""
    values=[cfg['approach_feed'],cfg['retract_feed'],cfg['cut_feed']]
    if cfg.get('feed_max') is not None:values.append(cfg['feed_max'])
    if not all(positive(v) for v in values):
        raise ValueError('微刀转移的进给上限不明确')
    return min(values)


def split_air(row,cfg,proof):
    """Only the non-cutting G1 approach of the shallow engraving pair.

    NX uses FeedRetractBuilder on the lead-out arc at cutting depth. Keep
    that entire arc and lift at the catalog-adjusted contact speed.

    Preserve the catalog-adjusted rates for actual engagement, departure,
    step and cut. The full CLSF trace must separately prove every faster move.
    """
    if not proof or row['name'] not in ('REST_MARK','REST_SHARP'):
        return
    if (row['subtype']!='CAVITY_MILL' or row['kind']!='micro'
            or proof['reference']['code']!={'REST_MARK':MSE,'REST_SHARP':MHR_SHORT}[row['name']]
            or proof.get('production_release') is not False or proof.get('simulation_only') is not True):
        raise ValueError('只有已绑定的字槽试算才可使用分速')
    rate=air_transfer(cfg)
    if row.get('feed_max') is not None:
        if not positive(row['feed_max']):raise ValueError('缺机床进给上限')
        rate=min(rate,row['feed_max'])
    # Keep a unique modal value, distinguishable in a 4-decimal metric CLSF.
    if rate<=max(row[k] for k in ('feed','engage_feed','departure_feed','step_feed'))+.001:
        return
    row.update(approach_feed=rate)
    proof.update(air_transfer_mm_min=rate)
