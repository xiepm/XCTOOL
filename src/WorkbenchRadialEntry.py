"""Explicit settings for independent radial through-bores in a support program.

The one-degree shop trial is a planning ceiling, not tool qualification.
NX 2412 uses the swept helix diameter, not the centreline diameter, here.
"""
import hashlib
import math
from WorkbenchProcessLimits import internal_helix

# Limited to the existing support-bore trial and bracket_helix schema.
_BRACKET_MAX_DEG = 1.


def _limit(record):
    cap=record.get('ramp_max')
    if cap is not None and (type(cap) not in (float,int) or not 0.<cap<=90.):
        raise ValueError('支架大孔刀具组件允许坡角无效')
    return cap


def _validate(controls):
    for key in ('swept','pitch','layer','radial','helix_diameter','ramp_deg'):
        v=controls.get(key)
        if type(v) not in (float,int) or not 0.<v<math.inf:
            raise ValueError('支架大孔缺少有效驱动值 '+key)
    cutter=controls['swept']-controls['helix_diameter']
    calculated=internal_helix(controls['swept'],cutter,controls['pitch'])
    if not (0.<controls['helix_diameter']<cutter
            and controls['pitch']<=controls['layer']<=cutter/2+1.e-7
            and controls['radial']<=cutter/2+1.e-7
            and controls['ramp_deg']<=_BRACKET_MAX_DEG
            and math.isclose(calculated['ramp_deg'],controls['ramp_deg'],abs_tol=1.e-7,rel_tol=0.)):
        raise ValueError('支架大孔刀心直径、螺距、坡角或分层值不一致')


def trial(cfg, diameter, hole, fl):
    axial = cfg['depth_per_cut']
    radial = cfg['stepover']
    if not all(type(x) in (int, float) and 0 < x < 1.e6 for x in
               (diameter, hole, axial, radial, fl)):
        raise ValueError('孔铣直径、刃长或步距无效')
    swept = diameter * 1.65
    if not diameter < swept < min(2*diameter, hole):
        raise ValueError('螺旋切入无法覆盖中心或超出孔壁')
    # Limit a layer by the existing setting, not the hole length. The step
    # across stock differs from the helix pitch even on the same layer.
    layer = min(axial, fl, diameter*.5)
    radial = min(radial, diameter*.5)
    cap = math.pi*(swept-diameter)*math.tan(math.radians(_BRACKET_MAX_DEG))
    pitch = math.floor(min(layer,cap)*20.)/20.
    if pitch <= 0:
        raise ValueError('当前步距下无法安排螺旋切入')
    return dict(swept=swept, pitch=pitch, layer=layer, radial=radial,
                **internal_helix(swept, diameter, pitch))


def apply(b, nx, core, controls):
    _validate(controls)
    cam = nx.CAM
    cylinder=cam.CylinderMillingBuilder
    if (b.CutPattern!=cylinder.CutPatternTypes.HelicalAndSpiral
            or b.DiameterForHelix!=cylinder.DiameterForHelixTypes.Diameter
            or b.HelixDiameter.Intent!=cam.ParamValueIntent.PartUnits
            or not math.isclose(b.HelixDiameter.Value,controls['swept'],abs_tol=1.e-7,rel_tol=0.)):
        raise ValueError('设置螺距前未证实孔铣方式、扫掠直径及单位')
    b.DepthPerRevolution = cam.CylinderMillingBuilder.DepthPerRevolutionTypes.Distance
    core._length_value(b,'AxialDistance',controls['pitch'],cam,True)
    for step, key in ((b.RadialStepover,'radial'),(b.AxialStepover,'layer')):
        step.StepoverType = cam.StepoverBuilder.StepoverTypes.Constant
        core._length_value(step,'DistanceBuilder',controls[key],cam,True)


def read(b, nx, controls, raw=None):
    _validate(controls)
    cam = nx.CAM
    cylinder = cam.CylinderMillingBuilder
    if (b.CutPattern != cylinder.CutPatternTypes.HelicalAndSpiral or
            b.DiameterForHelix != cylinder.DiameterForHelixTypes.Diameter or
            b.DepthPerRevolution != cylinder.DepthPerRevolutionTypes.Distance or
            any(s.StepoverType != cam.StepoverBuilder.StepoverTypes.Constant
                for s in (b.RadialStepover,b.AxialStepover))):
        raise ValueError('孔铣螺旋、径向或分层模式与计划不符')
    def close(x,y):
        return type(x) in (int,float) and math.isclose(x, y, abs_tol=1.e-7, rel_tol=0.)
    for obj, key, index in ((b.HelixDiameter,'swept',7453), (b.AxialDistance,'pitch',7451),
                            (b.RadialStepover.DistanceBuilder,'radial',272),
                            (b.AxialStepover.DistanceBuilder,'layer',7245)):
        if (obj.Intent != cam.ParamValueIntent.PartUnits or not close(obj.Value,controls[key])
                or (raw is not None and not close(raw.get(index),controls[key]))):
            raise ValueError('孔铣驱动值和单位未核实 '+key)


def snapshot(b, nx, raw, rows, state, plan, record):
    """Confirm active constant modes before using the layer/step settings."""
    if not state.get('profile') or not record['name'].startswith('SRC_BORE_R'):
        return False
    candidates = [ev for row in state['rows'] if row['kind']=='radial_through_bore'
                  for stage in row['native'] for ev in stage['attempts']
                  if ev['name']==record['name']]
    if len(candidates)!=1:
        raise ValueError('未找到唯一的横向铣孔计划')
    ev = candidates[0]
    segment = ev['segment']
    if (record.get('kind')!='flat' or ev['tool']!=record['tool_id']
            or tuple(segment['axis'])!=(0,1,0) or record.get('subtype')!='HOLE_MILLING'
            or any(type(raw.get(k)) is not int or raw[k]!=v
                   for k,v in ((270,1),(300,15),(7236,6),(7450,0),(7452,0)))):
        raise ValueError('支架孔铣刀具、切削方向或分层驱动方式与计划不符')
    steps = {row['id']:row.get('effective',{}) for row in rows if row['id'] in (1690,7247)}
    if len([r for r in rows if r['id'] in (1690,7247)])!=2 or set(steps)!={1690,7247} or any(s.get('status')!='inactive' or s.get('mode')!='Constant'
                                     for s in steps.values()):
        raise ValueError('支架大孔的可变分次表未核实')
    q = trial(plan['config'],record['d'],segment['diameter'],record['fl'])
    read(b,nx,q,raw)
    limit=_limit(record)
    if limit is not None and q['ramp_deg']>limit:
        raise ValueError('支架大孔螺旋坡角超过刀具组件允许上限')
    record.update(stepdown=q['layer'],stepover=q['radial'],helix_diameter=q['helix_diameter'],
                  ramp_deg=q['ramp_deg'],ramp_source='孔铣螺旋入口 · 刀心直径与每转下降量')
    return True


def _check_moves(lines,rec,segment):
    """Apply cutter limits to every split helix, not only the layer average."""
    from WorkbenchP4Motion import numbers
    from WorkbenchBracketHelix import _angle, _frame
    frame,=[numbers(s[5:]) for s in lines if s.startswith('MSYS/')]
    center=_frame(frame,segment)[:2]
    cap=_limit(rec)
    if cap is not None and rec['ramp_deg']>cap:
        raise ValueError('支架大孔配置坡角超过刀具上限')
    rates=[rec[k] for k in ('feed','approach_feed','engage_feed','step_feed','departure_feed','retract_feed')
           if type(rec.get(k)) in (float,int) and 0.<rec[k]<math.inf and k+'_raw' not in rec]
    previous=feed=arc=None
    metric=rapid=False
    for i,line in enumerate(lines,1):
        if line=='RAPID':
            rapid=True
        elif line.startswith('FEDRAT/'):
            tokens=line[7:].split(',')
            if tokens[:-1]==['MMPM']:
                metric=True
            feed=float(tokens[-1])
            limit=rec.get('feed_max')
            if (not metric or tokens[:-1] not in ([],['MMPM'])
                    or not any(abs(feed-v)<.000051 for v in rates)
                    or limit is not None and not (type(limit) in (float,int) and feed<=limit<math.inf)):
                raise ValueError('支架大孔刀位进给或单位与实读值不符 L%d'%i)
        elif line.startswith('CIRCLE/'):
            body,_,repeat=line[7:].partition(',TIMES,')
            arc=numbers(body),int(repeat or 1)
        elif line.startswith('GOTO/'):
            point=numbers(line[5:])[:3]
            if previous and arc and point[2]<previous[2]:
                c,count=arc
                turns=count-1+_angle(previous,point,center)/math.tau
                angle=math.degrees(math.atan2(previous[2]-point[2],math.tau*turns*c[6]))
                if (rapid or feed is None or not 0.<angle<=_BRACKET_MAX_DEG+.0001
                        or cap is not None and angle>cap):
                    raise ValueError('支架大孔分段实测下降角或进给异常 L%d'%i)
            previous,arc,rapid=point,None,False


def trace(state,plan,audit,entries,original,*,replay=False):
    """Only the witnessed motion establishes helix turns and actual layer drops."""
    import WorkbenchBracketHelix as helix
    if not state.get('profile'):
        return
    keys={k for k in state['operations'] if k.startswith('SRC_BORE_R')}
    if not keys:
        return
    text=original.decode('gb18030')
    blocks=[b.splitlines() for b in text.split('TOOL PATH/')[1:]]
    order=[b[0].partition(',TOOL,')[0] for b in blocks]
    if (order!=state['operations'] or len(order)!=len(set(order))
            or [row['id'] for row in audit['operations']]!=order
            or state.get('production_release') is not False or audit.get('production_release') is not False
            or hashlib.sha256(original).hexdigest()!=state[state['final_verification']]['clsf_sha256']):
        raise ValueError('支架大孔整批刀位、回读顺序或来源不一致')
    matched=set()
    for row,lines in zip(audit['operations'],blocks,strict=True):
        key=row['id']
        if key not in keys:
            continue
        seg=entries[key]['segment']
        rec=row['record']
        q=trial(plan['config'],rec['d'],seg['diameter'],rec['fl'])
        if (rec.get('name')!=key or rec.get('builder')!='CylinderMillingBuilder'
                or rec.get('kind')!='flat' or rec.get('subtype')!='HOLE_MILLING'
                or entries[key].get('retained') is not True or lines[0]!=key+',TOOL,'+rec['tool']
                or any(type(rec.get(k)) not in (int,float) or not math.isclose(rec[k],q[s],abs_tol=1.e-7,rel_tol=0.)
                for k,s in (('stepdown','layer'),('stepover','radial'),
                            ('helix_diameter','helix_diameter'),('ramp_deg','ramp_deg')))
                or rec['tool_id']!=entries[key]['tool']):
            raise ValueError('支架大孔切削参数与回执不一致')
        evidence=helix.verify(text,key,seg,rec['d'],
                              q['helix_diameter']/2,q['pitch'],q['layer'])
        _check_moves(lines,rec,seg)
        cap=_limit(rec)
        if evidence['max_ramp_deg']>_BRACKET_MAX_DEG+.0001 or cap is not None and evidence['max_ramp_deg']>cap:
            raise ValueError('支架孔铣实际下刀角超过本次试算或刀具上限')
        if replay:
            if evidence!=row.get('bracket_helix'):
                raise ValueError('螺旋下降或分层证据已变更')
        else:
            row['bracket_helix']=evidence
            row['assessment']['review'].append(
                '刀位复核 %d 层 · 最大分层 %.4g mm · 最大每转下降 %.4g mm · 最大坡角 %.4g°。'
                '径向步距为设置值，实际接触、排屑和刀具能力待核。'%(
                evidence['layers'],evidence['max_layer_mm'],evidence['max_pitch_mm'],evidence['max_ramp_deg']))
        matched.add(key)
    if keys!=matched:raise ValueError('大孔螺旋刀位证据不完整')
