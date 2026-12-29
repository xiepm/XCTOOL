"""Offline, read-only review of one metric NX operation. See docs/PARAMETER_SOURCES.md."""
import math
import WorkbenchMeasure as measure
import re

# Shop constraint for milling entry. A qualified smaller setting or a
# stricter assembly rating must not be raised to reach the normal target.
MILL_ENTRY_MAX_DEG = 2.

_RANGES = {
    'd': '刃径 D > 0 mm', 'radius': '刀尖半径 0 至 D/2 mm',
    'length': '总长 L > 0 mm', 'fl': '刃长 FL > 0 且 ≤ L mm',
    'flutes': '有效刃数为正整数', 'rpm': '转速 > 0 r/min，受主轴与刀具总成上限约束',
    'feed': '切削进给 > 0 mm/min，铣削核对每齿、钻削核对每转',
    'approach_feed': '进刀进给 > 0 mm/min，依赖进刀方式和材料接触',
    'retract_feed': '退刀进给 > 0 mm/min，需核对退刀路径',
    'stepdown': '轴向切深 ap > 0 mm，平刀不得超出可切刃长',
    'stepover': '横向步距 > 0 mm，实际切宽 ae 取决于前道余料',
    'allowance': '余量 mm，负值需设计依据，精加工按图纸复核',
    'tolerance': '刀路公差 > 0 mm，需在尺寸与表面误差预算内',
    'depth': '加工深度 > 0 mm，按有效长、毛坯和夹持复核',
    'ramp_deg': '铣削下刀目标 1–2°，受实刀更严上限约束。直插须另证',
    'pitch': '螺距 > 0 mm，攻丝每转进给等于导程',
    'helix_diameter': '刀心轨道直径 > 0 mm，非成孔直径',
    'vc_m_min': '名义圆周速度 m/min，按有效直径、材料及刀型',
    'fn_mm_rev': '每转进给 mm/rev，按刀具和材料',
    'fz_mm_tooth': '每齿进给 mm/齿，按有效刃数和啮合状态',
    'coolant': '核对供液方式、材料和内冷要求',
    'collision_check': '需启用并核对刀柄、夹具及机床结果',
}
_NS = ('08-00100-00020', '08-00200-01003', '08-00200-03060')
_OSG = ('8712500', '8706600')
_R100 = ('R1003.6', 'R1005.1')

# Only these normalized record fields are in mm/min. NX also retains rapid,
# inherited, per-revolution and percentage modes separately as <field>_raw.
_FEEDS = ('feed','approach_feed','engage_feed','step_feed','departure_feed','retract_feed','traverse_feed')
_LIMITS = ('rpm_max','tool_rpm_max','feed_max','ramp_max')
_STOCK = ('allowance','wall_stock','floor_stock')
_RAMP_SETTINGS = ('closed_helix_setting','closed_ramp_setting','open_ramp_setting')
_ZERO_ALLOWED = _STOCK+_RAMP_SETTINGS+('radius','ramp_deg','hardness_hrc','in_tolerance','out_tolerance')
_UNITS = {'units': ('mm',), 'interpretation_units': ('mm',)}
for _fields, _options in (
        (('length','d','fl','radius','stepover','stepdown','depth','depth_per_cut',
          'tool_diameter','tool_length','flute_length','finish_stepdown','surface_stepover',
          'surface_tolerance','finish_allowance','clearance','stock_top','stock_side',
          'stock_bottom','side_stock','top_offset','bottom_offset','level_step','distance',
          'pitch','tolerance','reach','stickout','helix_diameter')+_STOCK, ('mm',)),
        (('angle','ramp','ramp_max','point_angle'), ('deg','°')),
        (('rpm','spindle','spindle_rpm','rpm_max','tool_rpm_max'), ('rpm','r/min')),
        (_FEEDS+('cut_feed','feed_max'), ('mm/min','mmpm'))):
    _UNITS.update((key+'_unit',_options) for key in _fields)


def finite_number(value):
    # Test the bound before isfinite: converting an unbounded JSON integer to
    # a double can raise OverflowError. Booleans are never a measured value.
    return type(value) in (int, float) and abs(value) < 1.e100 and math.isfinite(value)


def unit_errors(source):
    """Reject conflicting declarations before projecting a metric record.

    The existing wire format defines the units when no override is present.
    A raw NX feed mode is handled separately and never re-labelled mm/min.
    """
    issues=[]
    if source.get('source_units') is not None and source['source_units']!='mm':
        issues.append('单位不符 source_units，要求 mm')
    for key in source:
        normalized=key[:-1] if isinstance(key,str) and key.endswith('_units') and key not in _UNITS else key
        options=_UNITS.get(normalized)
        if options and (type(source[key]) is not str or source[key].strip().lower() not in options):
            issues.append('单位不符 '+key+'，要求 '+options[0])
    return issues


def _raw_feeds(record, errors, review):
    """Only non-cutting/auxiliary fields may retain an alternate NX mode."""
    for key in _FEEDS:
        field = key+'_raw'
        if field not in record:
            continue
        pair = record[field]
        if not isinstance(pair,(tuple,list)) or len(pair)!=2:
            errors.append(field+' 缺少进给值或单位')
            continue
        value, unit = pair
        if not finite_number(value) or value<0:
            errors.append(field+' 需要有限非负进给值')
        if record.get(key) is not None:
            errors.append(field+' 与每分钟进给重复声明，生效单位不明')
        if key=='feed':
            errors.append('切削进给单位未确认为 mm/min，禁止直接换算 feed_raw')
        elif unit not in ('2','3','4'):
            errors.append(field+' 原始进给单位缺失、未知或与每分钟模式冲突')
        elif unit in ('2','4') and value==0:
            review.append(field+' 保留零值，需核实继承和实际使用方式')


def _has_nonfinite(value):
    if isinstance(value,dict):
        value=value.values()
    elif not isinstance(value,(list,tuple)):
        return isinstance(value,float) and not math.isfinite(value)
    return any(_has_nonfinite(v) for v in value)

# Independent comparison envelope for known identities, even when the material
# is missing. Columns: spindle, feed (mm/min), axial depth (mm). These are
# reference points, NOT a compatible recipe made by taking per-column maxima.
_NS_ROWS = {
    _NS[0]: ((50000,40,.01), (50000,25,.01), (50000,30,.01), (47700,20,.01),
             (50000,35,.01), (50000,90,.30)),
    _NS[1]: ((40000,150,.005), (32000,120,.005), (40000,120,.004), (40000,150,.006)),
    _NS[2]: ((20000,60,.002), (16000,48,.002), (18000,40,.002), (22000,65,.002)),
}


def _ns_guard(code, nums, report):
    rows = _NS_ROWS[code]
    report['sources'].append(
        'https://www.ns-tool.com/en/download/pdf/CATALOG_Vol21_2408_1_EN.pdf#page=110'
        if code == _NS[0] else 'https://www.ns-tool.com/ja/topics/asset/pdf/longneck.pdf#page=14')
    rpm,feed,ap = map(max,zip(*rows))
    fz = max(f/(2*n) for n,f,_ in rows)
    failed = []
    for key, label, value, upper, unit in (
        ('fz_mm_tooth','fz',report['derived'].get('fz_mm_tooth'),fz,'mm/齿'),
        ('stepdown','ap',nums.get('stepdown'),ap,'mm'),
        ('rpm','S',nums.get('rpm'),rpm,'r/min'),
        ('feed','F',nums.get('feed'),feed,'mm/min')):
        report['ranges'][key] = '该型号已核各工况 %s 最高参考 %g %s，不能拼配'%(label,upper,unit)
        if value is not None and value > upper and not math.isclose(value,upper,rel_tol=1.e-9):
            failed.append('%s %g > %g %s'%(label,value,upper,unit))
    if failed:
        report['errors'].append('%s 超出已核对照，不可放行（%s）'%(code,'，'.join(failed)))
    report['review'].append('仅比较该规格已核表列，非刀具极限。需实测微刀跳动、悬伸及排屑')


def _catalog(record, report):
    """Catalogue IDs are immutable. Never infer a grade from tool diameter."""
    try:
        import WorkbenchCatalogCutters as cat
    except ImportError:
        report['review'].append('缺少离线目录，未启用产品匹配')
        return None
    identity = str(record.get('tool_id') or '').strip()
    name = str(record.get('tool') or '').strip()
    code = identity.split(':')[1] if identity.startswith('catalog:') else identity
    if code not in cat.CODES and code!='CUSTOM_FLAT_D8':
        if identity:
            if identity.startswith('catalog:'):
                report['review'].append('目录编号未登记，未套用推荐值')
            return None
        if not name:
            return None
        code = next((c for c in cat.CODES if name.removeprefix(cat.PREFIX) == cat.spec(c)['name']), None)
    if not code:
        return None
    tool = cat.spec(code)
    if identity and identity not in (code, tool['selected_id']):
        report['errors'].append('目录刀具标识与版本摘要不一致')
        return None
    if name.startswith(cat.PREFIX) and name != cat.PREFIX + tool['name']:
        report['errors'].append('目录刀具名称与编号冲突')
        return None
    report['sources'].append(tool['source'])
    return tool


def _geometry(nums, tool, errors):
    """An incompatible machining cycle must not hide a tool identity mismatch."""
    dims = tool['dimensions_mm']
    expected = dict(d=dims['D'], fl=dims['FL'], length=dims['L'], flutes=tool['teeth'],
                    radius=dims.get('R'), point_angle=tool.get('point_angle'))
    for key, value in expected.items():
        if value is not None and key in nums and not measure.field(key,value,nums[key]):
            errors.append('实读刀具 %s 与目录 %s 不符'%(key,tool['catalog_code']))


def _reference(record, nums, tool, report):
    """Product-specific reference points only. Never set a machine control."""
    code = tool['catalog_code']
    review = report['review']
    if code in _NS_ROWS:
        _ns_guard(code,nums,report)
    if 'depth_basis' in record:
        review.append('仅有毛坯到刀位的行程，尚不能按实际切削深度匹配目录条件')
        return
    mat = str(record.get('material') or '').strip().upper()
    group = {'铝合金':'ALUMINUM ALLOY', 'ALUMINIUM ALLOY':'ALUMINUM ALLOY',
             '铜':'COPPER', '纯铜':'COPPER'}.get(mat, mat)
    dims = tool['dimensions_mm']
    if code not in _NS + _OSG + _R100:
        review.append('目录仅确认名义几何，缺该型号的工况表')
        return
    if not all(k in nums for k in ('d','fl','length','flutes')):
        review.append('刀具尺寸或刃数未读全，暂不匹配厂商条件')
        return
    d = nums['d']
    depth = nums.get('depth')
    hrc=nums.get('hardness_hrc')
    if hrc is not None and nums.get('hardness_hb') is not None:
        review.append('硬度同时给出 HB 与 HRC，需核实工件状态')
        return
    if code in _OSG + _R100:
        reach = d * (4 if code in _R100 else 15 if code == '8712500' else 20)
        report['ranges']['depth'] = '目录有效孔深 ≤ %g mm，另核对钻尖及出孔余程'%reach
        if depth and depth > reach:
            review.append('深度超过目录有效孔深，核对钻尖基准及全径圆柱段')
        if code in _R100:
            review.append('R100 的 Ø3.6/5.1 不在进给表直径列，未插值')
            return
        report['sources'].append('https://www.osg.co.jp/media_dl/flier/file/e_10.pdf#page=124')
        review.append('ADO 长钻需先导孔、内冷过滤及低速入孔，另核对退刀降速')
        if str(record.get('coolant')).upper() not in ('INTERNAL_WATER_SOLUBLE','内冷水溶性','INTERNAL_MQL'):
            review.append('未确认水溶性内冷或适用的内供 MQL')
            return
        if mat == 'SCM440' and 28 <= nums.get('hardness_hrc',-1) <= 34:
            rpm, lo, hi = (3800,.12,.18) if code=='8712500' else (3100,.14,.2)
        elif mat in ('S35C','S50C') and 0 < nums.get('hardness_hb',0) <= 210:
            rpm, lo, hi = (5800,.10,.20) if code=='8712500' else (4800,.12,.24)
        else:
            review.append('ADO 需 S35C/S50C ≤210 HB 或 SCM440 28–34 HRC 的材料凭据')
            return
        return dict(code=code, rpm=rpm, fn_mm_rev=[lo,hi], feed_mm_min=[rpm*lo,rpm*hi])
    alloy = bool(re.fullmatch(r'(SCM|SKD|SUS)[0-9]{0,3}',mat))
    metal = group in ('ALUMINUM ALLOY','COPPER')
    if depth and any(nums[k]<depth for k in ('reach','stickout') if k in nums):
        review.append('当前伸出或可达深度不足，不能匹配微刀条件')
        return
    if code == _NS[0]:
        mode = str(record.get('process_mode') or record.get('subtype') or '').upper()
        if mode in ('SLOT','SLOTTING','SLOT_MILLING'):
            if mat!='S50C' and not (alloy or metal):
                return
            rpm, feed, ap, ae = 50000, (35 if metal else 25 if alloy else 40), .01, .2
        elif mode in ('SIDE','SIDE_MILLING') and group=='ALUMINUM ALLOY':
            rpm, feed, ap, ae = 50000, 90, .3, .04
        else:
            review.append('MSE230 Ø0.2 仅按明确开槽或铝合金侧铣工况匹配')
            return
        if hrc is not None or mat=='SKD61':
            # Vol.21 D-035 lists hardened SKD61 separately. Neither a grade
            # alone nor a hardness reading proves the heat treatment.
            if (mat!='SKD61' or str(record.get('heat_treatment','')).upper() not in ('HARDENED','淬硬')
                    or hrc is None or not 0<hrc<=52):
                review.append('需确认淬硬 SKD61、HRC 及开槽条件，不能套用普通合金钢列')
                return
            rpm,feed,ap,ae=47700,20,.01,.2
        if depth and depth>dims['FL']:
            review.append('槽深超过该微刀刃长，需证明颈部间隙')
            return
    else:
        if hrc is not None or mat=='SKD61':
            review.append('硬度或热处理状态需单独核实，不能借用常规长颈铣条件')
            return
        effective = tool['reach_mm']
        report['ranges']['depth'] = '目录有效长 %g mm，另需颈部及夹持间隙'%effective
        if depth and depth>effective:
            review.append('加工深度超过颈部有效长，复核邻面与过渡锥')
            return
        if effective/d >= 5:
            review.append('长颈刀建议先用短颈刀加工导槽')
        review.append('MHR230 为切深参考表，需核对斜坡进刀、往复走刀和实际切宽')
        if mat!='S50C' and not (metal or alloy):
            return
        if code == _NS[1]:
            rpm, feed, ap = (40000,150,.006 if metal else .005)
        else:
            rpm, feed, ap = (22000,65,.002) if metal else (20000,60,.002)
        if alloy:
            rpm, feed = rpm*.8, feed*.8
        ae = None
    return dict(code=code, rpm=rpm, feed_mm_min=[feed,feed], fz_mm_tooth=feed/rpm/2,
                ap_mm=ap, ae_mm=ae)



def internal_helix(target_diameter, cutter_diameter, axial_pitch):
    """Active cylindrical interpolation only. Radius is measured at the cutter center."""
    if not all(type(v) in (int,float) and 0 < v < 1.e100 for v in
               (target_diameter,cutter_diameter,axial_pitch)):
        raise ValueError('螺旋铣孔需要有效的目标直径、刀径和每转下降量')
    diameter=target_diameter-cutter_diameter
    if diameter<=0:
        raise ValueError('螺旋铣孔的刀心轨道直径必须大于零')
    slope=math.degrees(math.atan2(axial_pitch, math.pi*diameter))
    if not 0<slope<90:
        raise ValueError('螺旋铣孔的刀心轨道坡角异常')
    return dict(helix_diameter=diameter,ramp_deg=slope,
                ramp_source='孔壁螺旋 · 按刀心轨道与每转下降量计算')


def _axial_travel(record,nums):
    """A fixed-axis stock projection can never establish tool contact."""
    basis=record['depth_basis']
    try:
        axis=basis['axis']
        top,low=basis['stock_top_mm'],basis['clsf_tip_min_mm']
        return (basis['source']=='initial_block_clsf' and
                record['kind']=='flat' and record['builder'] in
                ('CavityMillingBuilder','ZLevelMillingBuilder','VolumeBased25DMillingOperationBuilder')
                and nums['radius']==0 and re.fullmatch('[a-f0-9]{64}',basis['clsf_sha256'])
                and all(type(x) in (int,float) and abs(x)<1.e100 for x in (*axis,top,low))
                and sorted(map(abs,axis))==[0,0,1] and top>low and abs(top-low-nums['depth'])<1.e-8)
    except (KeyError,TypeError,ValueError):
        return False


def assess(record):
    """Read-only metric checks. Unknown evidence stays visible even on a matched row."""
    errors, review, derived, ranges = [], [], {}, dict(_RANGES)
    sources = ['https://cdn.sandvik.coromant.com/files/sitecollectiondocuments/services/metal-cutting-e-learning/formulas-and-definitions/formulas-and-deinitions-for-milling-metric-enu.pdf#page=1']
    report = dict(errors=errors, review=review, derived=derived, sources=sources,
                  ranges=ranges, recommendation=None, production_release=False)
    if not isinstance(record,dict):
        errors.append('参数记录必须是对象')
        return report
    kind = str(record.get('kind') or '').strip().lower()
    sub = str(record.get('subtype') or '').strip().upper()
    # In particular, TAPER and TAPERED are not tapping cycles.
    tap = kind=='tap' or sub in ('G84','攻丝','攻牙') or bool(re.search(r'(?:^|[_ -])TAP(?:PING)?(?:$|[_ -])',sub))
    thread = tap or kind in ('thread','thread_mill') or 'THREAD' in sub
    drill = kind in ('drill','spot','ream','reamer') or 'DRILL' in sub or tap
    keys = ('d fl length radius flutes rpm stepdown stepover '
            'allowance tolerance ramp_deg pitch depth helix_diameter stickout reach hole_diameter '
            'point_angle thread_starts hardness_hrc hardness_hb peck_mm taper_angle_deg chamfer_width_mm').split()
    keys.extend(('wall_stock','floor_stock','in_tolerance','out_tolerance','stepover_percent','axial_step'))
    keys.extend(_RAMP_SETTINGS)
    keys.extend(_FEEDS)
    keys.extend(_LIMITS)
    wrong_units=unit_errors(record)
    errors.extend(wrong_units)
    _raw_feeds(record,errors,review)
    for field,value in record.items():
        if field not in keys and _has_nonfinite(value):
            errors.append('参数 %s 含非有限读数'%field)
    nums = {}
    for k in keys:
        value = record.get(k)
        if value is None:
            continue
        if (not finite_number(value)
                or (value<0 and k not in _STOCK)
                or (value==0 and k not in _ZERO_ALLOWED)
                or (value!=0 and abs(value)<1.e-100)
                or (k in _RAMP_SETTINGS+('ramp_max',) and value>90)
                or (k=='stepover_percent' and value>100)
                or (k in ('flutes','thread_starts') and int(value)!=value)):
            errors.append('无效的上限 '+k if k in _LIMITS else '参数 %s 非法，%s'%(k,ranges.get(k,'需有效正值')))
        else:
            nums[k] = float(value)
    required = 'd fl length flutes rpm feed depth'.split()
    if not drill:
        required.extend(('stepdown','stepover','tolerance','allowance'))
    if thread:
        required.append('pitch')
    missing = [k for k in required if record.get(k) is None]
    if 'depth' in missing and kind=='flat' and not drill and (
            record.get('builder') in ('CavityMillingBuilder','ZLevelMillingBuilder','VolumeBased25DMillingOperationBuilder')
            or sub in ('CAVITY_MILL','ZLEVEL_PROFILE_STEEP')):
        review.append('总轴向行程待核，需初始毛坯与最深刀位证据。每层切深单独核对')
        missing.remove('depth')
    if missing:
        review.append('未提供参数 '+'、'.join(missing))
    if 'profile_depth_mode' in record or 'stepover_percent' in record:
        mode=record.get('profile_depth_mode')
        if (type(mode) is not int or mode not in (0,1) or record.get('stepover_mode')!='3'
                or not nums.get('stepover_percent') or not nums.get('stepdown')
                or kind!='flat' or nums.get('radius')!=0 or not nums.get('d') or not nums.get('stepover')
                or not math.isclose(nums['stepover'],nums['d']*nums['stepover_percent']/100.,
                                    rel_tol=1.e-9,abs_tol=1.e-8)):
            errors.append('轮廓步距与平底直径、百分比或深度模式不符')
    if 'in_tolerance' in nums and 'out_tolerance' in nums and 'tolerance' in nums:
        if max(nums['in_tolerance'],nums['out_tolerance'])!=nums['tolerance']:
            errors.append('刀路公差与内外公差读数不一致')
    travel='depth_basis' in record
    if travel:
        if drill or thread or not _axial_travel(record,nums):
            errors.append('轴向行程与毛坯、刀轴或刀位证据不一致')
        else:
            ranges['depth']='沿刀轴从初始毛坯顶面到最深刀位的距离，含空行程，单位 mm'
            ranges['depth_basis']='刀轴方向、绝对坐标投影及生成时的完整 CLSF 摘要'
            ranges['depth_d']='总轴向行程与刀径之比，实际切削接触待核'
            review.append('总轴向行程 %g mm 含空行程，需结合在制品复核实际切深、切削接触和刀柄间隙'%nums['depth'])
    if not record.get('material') or str(record['material']).lower() in ('unknown','未知'):
        review.append('缺工件材料牌号，不能仅凭刀径确定切削参数')
    if not record.get('coolant') or str(record.get('coolant')).upper() in ('OFF','UNKNOWN','NONE'):
        review.append('冷却与排屑条件未确认')
    if record.get('collision_check') is not True:
        review.append('碰撞检查未启用或结果未知，需复核刀柄与夹具')
    d,fl,length,depth,rpm,feed,ap,ae = (nums.get(k) for k in
        ('d','fl','length','depth','rpm','feed','stepdown','stepover'))
    if rpm and feed:
        derived['fn_mm_rev'] = feed/rpm
        if nums.get('flutes') and not drill:
            derived['fz_mm_tooth'] = feed/rpm/nums['flutes']
    if d:
        if rpm:
            derived['vc_m_min'] = math.pi*d*rpm/1000
        for key,v in [('depth_d',depth),('ap_d',ap),('ae_d',ae),('fl_d',fl),('stickout_d',nums.get('stickout'))]:
            if v:
                derived[key] = v/d
        if nums.get('radius',0)>d/2+1.e-8:
            errors.append('刀尖半径大于刀具半径')
        if not drill and ae and ae>d:
            review.append('步距大于刀径，检查是否为非切削连接或有漏切')
        # NX cylinder readback can differ from the nominal drill by a few ulps.
        # Absolute mm only, independent of tool size and machining tolerance.
        if nums.get('hole_diameter') and not tap and d-nums['hole_diameter']>1.e-10 and kind!='spot':
            review.append('刃径大于孔径，核对锥口、导向段和实际加工段')
    if record.get('peck_mm') is not None:
        ranges['peck_mm']='每次啄钻的增量 > 0 mm，按钻型、排屑和冷却核实'
        sources.append('https://www.haascnc.com/content/dam/haascnc/en/service/reference/programming-workbooks/mill---programming-workbook.pdf#page=83')
        peck=nums.get('peck_mm')
        if not drill or tap:errors.append('当前工序不能按啄钻步距解释')
        if peck and depth and peck>=depth:review.append('啄钻增量达到行程，实际可能只有一次切入')
        if peck and fl and peck>fl:review.append('啄钻增量超过刃长，需核实可切长度和排屑')
        if peck and d:derived['peck_d']=peck/d
    if 'taper_angle_deg' in nums:
        ranges['taper_angle_deg']='孔口锥刀半角，单位 °，仅限已核实的锥形刃'
        if nums['taper_angle_deg']>=90:errors.append('锥刀半角应小于 90°')
        if 'chamfer_width_mm' not in nums:review.append('缺少可用的锥形刃宽')
    angle = nums.get('point_angle')
    if angle and angle>180:
        errors.append('钻尖角不能大于 180°')
    elif angle and drill and d:
        derived['ideal_tip_mm'] = 0. if angle==180 else d*.5/math.tan(math.radians(angle*.5))
    if fl and length and fl>length:
        errors.append('刃长超过总长')
    if ap and fl and not drill and ap>fl:
        errors.append('单层轴向切深超出有效刃长')
    reach,stickout = nums.get('reach'),nums.get('stickout')
    if reach and length and reach>length:
        errors.append('刀具可达长度 reach 超过刀具总长 length')
    if reach and stickout and reach>stickout:
        review.append('可达长度超过实际悬伸，需确认夹持、工件让位和测量基准')
    if fl and stickout and fl>stickout:
        review.append('刃长超过实际悬伸，需核实夹持段是否接触切削刃')
    # A per-pass axial engagement is not the full feature depth or a drill
    # peck cycle. Restrict these comparisons to explicitly identified mills.
    if ap and not drill and kind in ('flat','ball','mill','micro'):
        for k in ('length','reach','stickout'):
            if k in nums and ap>nums[k]:
                errors.append('单层轴向切深超过已声明的 '+k+' (mm)')
    if depth and fl and depth>fl:
        review.append('总轴向行程超过刃长，需核对侧向让位、颈部和夹持间隙，碰撞待核' if travel else
                      '深度超过刃长，需证明分层、颈部和容屑间隙')
    if depth and length and depth>=length:
        review.append('总轴向行程达到刀具总长，需复核实际接触区与装夹可达性' if travel else
                      '深度达到总长，需复核深度基准和可达性')
    if nums.get('stickout') and length and nums['stickout']>=length:
        errors.append('伸出量达到总长，未保留夹持段')
    if not nums.get('stickout'):
        review.append('实际悬伸与夹持长度未验证')
    if depth and any(nums.get(k,depth)<depth for k in ('reach','stickout')):
        review.append('总轴向行程超出有效长或伸出量，需分段核实实际啮合' if travel else
                      '加工深度超出有效长或伸出量，需分段核实')
    if any(nums.get(field,0)<0 for field in _STOCK):
        review.append('负余量需要明确设计依据和过切检查')
    if 0<nums.get('allowance',0)<=nums.get('tolerance',0):
        review.append('刀路公差达到保留余量，核对误差预算')
    for k,limit in [('rpm','rpm_max'),('rpm','tool_rpm_max'),('ramp_deg','ramp_max')]+[(f,'feed_max') for f in _FEEDS]:
        if k in nums and limit in nums and nums[k]>nums[limit]:
            errors.append('%s 超过已给定的 %s'%(k,limit))
    if 'feed_max' in nums:
        raw=[f for f in _FEEDS if record.get(f+'_raw') is not None and f not in nums]
        if raw:
            review.append('非每分钟进给或未换算，未与 feed_max 直接比较 '+'、'.join(raw))
    if 'ramp_max' in nums and 'ramp_deg' not in nums and not drill:
        review.append('缺少有效进刀坡角，不能用备选进刀设置核对 ramp_max')
    if not nums.get('rpm_max') or not nums.get('feed_max'):
        review.append('未提供完整机床转速及进给上限')
    ramp = nums.get('ramp_deg')
    if ramp is not None:
        # Axial drilling and the lead of a thread do not describe a milling
        # entry. Dormant NCM values are kept in separate *_setting fields.
        if not (drill or thread) and ramp < 90 and not measure.at_most(MILL_ENTRY_MAX_DEG,ramp,'deg'):
            errors.append('铣削下刀坡角超出车间上限 %g°'%MILL_ENTRY_MAX_DEG)
        if ramp>90:
            errors.append('进刀角超出 0–90°')
        elif ramp==90:
            if not drill:
                review.append('轴向直插需确认中心刃或预孔净空')
        elif ramp and nums.get('helix_diameter'):
            derived['helix_pitch_mm'] = math.pi*nums['helix_diameter']*math.tan(math.radians(ramp))
            review.append('需按实刀核对螺旋孔径窗口、坡角和单圈下降')
            if record.get('axial_mode')=='AxialDistance':
                sources.append('https://www.sandvik.coromant.com/en-us/knowledge/milling/milling-holes-cavities-pockets/ramping')
                ranges['stepdown']='螺旋每转下降量 mm，不得超出刀具适用条件下的轴向切深上限'
                if not ap or not math.isclose(derived['helix_pitch_mm'],ap,abs_tol=1.e-6,rel_tol=1.e-6):
                    errors.append('螺旋轨道坡角与每转下降量不一致')
                if not nums.get('ramp_max'):review.append('缺少这把刀的允许坡角，螺旋参数仅作试算')
    elif not drill:
        review.append('需从实际刀路确认进刀方式和材料接触')
    if tap and nums.get('pitch') and rpm:
        sources.append('https://www.haascnc.com/content/dam/haascnc/videos/bonus-content/ep25-tap-programming/Haas_G84_Tapping.pdf#page=1')
        expected = nums['pitch']*rpm*nums.get('thread_starts',1)
        derived['tap_feed_mm_min'] = expected
        if 'thread_starts' not in nums:
            review.append('未确认头数，攻丝同步值仅按单头对照')
        if feed and not math.isclose(feed,expected,rel_tol=1.e-6,abs_tol=.0001):
            (errors if 'thread_starts' in nums else review).append('攻丝进给与转速乘导程不符')
    if thread:
        review.append('核对螺纹旋向、底孔、有效牙深、牙型及退刀间隙')
    if drill and not tap:
        review.append('核对孔口、全径深度、钻尖和背面出孔间隙')
    tool = _catalog(record, report)
    if tool:
        _geometry(nums,tool,errors)
        code = tool['catalog_code']
        if code=='CUSTOM_FLAT_D8':
            import WorkbenchGunReview as gun
            notes=gun.review(record)
            review.extend(notes)
            if notes:sources.extend(url for url in gun.SOURCES if url not in sources)
        elif code in _NS and (drill or thread or kind not in ('micro','flat','mill')):
            review.append('刀具与铣削工况不匹配')
        elif code in _OSG + _R100 and (not drill or thread or kind=='spot' or 'SPOT' in sub):
            review.append('钻削参数不适用于当前工序')
        else:
            ref = _reference(record, nums, tool, report)
            if ref and not errors:
                # The reference is a complete table entry, not a command.
                # Don't flag a safe actual spindle setting or clip the table.
                for cap,value in [('rpm_max',ref['rpm']),('tool_rpm_max',ref['rpm']),
                                  ('feed_max',max(ref['feed_mm_min']))]:
                    if cap in nums and value>nums[cap]:
                        review.append('厂商参考条件超出 '+cap+'，不自动降速或换算')
                        ref=None
            if ref and not errors:
                report['recommendation'] = ref
                ranges['rpm'] = '厂商参考 %g r/min'%ref['rpm']
                ranges['feed'] = '对应参考转速 %g–%g mm/min'%tuple(ref['feed_mm_min'])
                if ref.get('fn_mm_rev'):
                    ranges['fn_mm_rev'] = '%g–%g mm/rev'%tuple(ref['fn_mm_rev'])
                if ref.get('fz_mm_tooth'):
                    ranges['fz_mm_tooth'] = '参考 %g mm/齿'%ref['fz_mm_tooth']
                for key,field in [('stepdown','ap_mm'),('stepover','ae_mm')]:
                    if ref.get(field):
                        ranges[key] = '厂商参考 %g mm'%ref[field]
                        if nums.get(key,0)>ref[field]+1.e-8:
                            review.append(key+' 超过参考值，复核实际啮合')
                if rpm and feed:
                    lo,hi=ref['feed_mm_min']
                    if not lo-1.e-7<=feed/rpm*ref['rpm']<=hi+1.e-7:
                        review.append('实际每转进给偏离匹配的厂商条件')
                    if rpm!=ref['rpm']:
                        review.append('转速与目录参考点不同，复核切削速度和刚性')
                review.append('厂商起始条件仍需按实际装夹、刀具跳动与试切复核')
    if not report['recommendation']:
        review.append('未取得适用的型号、材料与工况组合，不推定通用转速或进给')
    if wrong_units:
        derived.clear()
    return report
