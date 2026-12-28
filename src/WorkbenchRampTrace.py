"""Read-only trace of one NX positive-Z AxialDistance internal helix.

Use alongside WorkbenchBoreCheck, never instead of it. Coordinates in mm
(absolute after MSYS), feeds MMPM, angle measured from XY. Geometric
agreement is not evidence of stock contact, tool suitability or release.
"""
import math

# Four-decimal metric export. Compare representation error, not CAM tolerance.
_E = .00016


def _finite(x):
    return type(x) in (int, float) and math.isfinite(x) and abs(x) < 1.e100


def _positive(x):
    return _finite(x) and x > 0.


def measure(text, record, *, units=None, center=None, start_z=None, end_z=None, part_top=None):
    """Return JSON-compatible geometry, all descents, mismatch and review items.

    record is the readback operations[i]['record'] with active axial_mode,
    hole_diameter, d, wall_stock, stepdown, helix_diameter, ramp_deg, feed.
    No default pitch, cutter slope limit, coordinate units or stock contact.
    The caller is responsible for source, name, hashes and program binding.
    """
    from validation import verify_clsf as cl
    from WorkbenchProcessLimits import internal_helix

    errors, missing, review = [], [], []
    descents, measured = [], []
    out = dict(configuration_match=False, production_release=False, measured=measured,
               descents=descents, errors=errors, incomplete=missing, review=review,
               scope='NX positive-Z AxialDistance single internal helix, nominal centerline')
    if not isinstance(text, str) or not text.strip() or not isinstance(record, dict):
        missing.append('缺少单道 CLSF 或参数记录')
        return out
    try:
        parsed = cl.parse_clsf(text, units=units, tolerance=_E)
    except (ValueError, TypeError, OverflowError, ArithmeticError) as exc:
        missing.append('CLSF 无法解析 · '+str(exc))
        return out
    if parsed['diagnostics'] or len(parsed['sections']) != 1:
        out['diagnostics'] = parsed['diagnostics']
        missing.append('CLSF 未完整解析或不止一道工序')
        return out
    op, = parsed['sections']
    out['name'] = op['name']
    if not op['ended'] or not op['parse_complete'] or len(op['msys']) != 1:
        missing.append('工序不完整或缺唯一 MSYS')
        return out
    if op['msys'][0]['units'] != 'mm':
        missing.append('仅支持四位小数毫米导出')
        return out
    if not record.get('name'):
        missing.append('缺少工序名')
    elif record['name'] != op['name']:
        errors.append('CLSF 工序名与参数记录不符')
    if record.get('axial_mode') != 'AxialDistance':
        missing.append('未证明每圈下降量控制已生效')
    if not (isinstance(center, (list,tuple)) and len(center) in (2,3) and all(_finite(v) for v in center)):
        missing.append('缺孔中心坐标')
        center = None
    if not (_finite(start_z) and _finite(end_z) and start_z > end_z):
        missing.append('缺有效起止高度')
        start_z = end_z = None
    if not _finite(part_top):
        part_top = None
        missing.append('缺名义工件顶面，不能判定轴向接近段相对高度')
    cap = record.get('ramp_max')
    if cap is not None and (not _positive(cap) or cap > 90):
        errors.append('实刀允许坡角无效')
        cap = None
    if cap is None or cap == 90:
        review.append('无有效实刀允许坡角，不能由程序坡角判断刀具适用性')
        cap = None
    limit = record.get('feed_max')
    if limit is not None and not _positive(limit):
        errors.append('机床进给限值无效')
        limit = None
    req = ('hole_diameter','d','stepdown','helix_diameter','ramp_deg','feed')
    absent = [k for k in req if not _positive(record.get(k))]
    if not _finite(record.get('wall_stock')) or record['wall_stock'] < 0:
        absent.append('wall_stock')
    expected = None
    if absent:
        missing.append('缺有效参数 '+', '.join(absent))
    else:
        target = record['hole_diameter']-2*record['wall_stock']
        try:
            expected = internal_helix(target,record['d'],record['stepdown'])
        except ValueError as exc:
            errors.append(str(exc))
        if expected:
            out['expected'] = dict(expected, target_diameter=target, pitch_mm=record['stepdown'])
            for key in ('helix_diameter','ramp_deg'):
                if abs(expected[key]-record[key]) > 1.e-7:
                    errors.append(key+' 与有效孔径、刀径及单圈下降量不符')
            if cap and expected['ramp_deg'] > cap:
                errors.append('配置坡角超过记录中的实刀限值')
    if len(op['tools']) != 1 or not op['tools'][0].get('flat_cylinder'):
        missing.append('缺唯一平底刀具几何')
    elif _positive(record.get('d')) and abs(op['tools'][0]['diameter_mm']-record['d']) > _E:
        errors.append('CLSF 刀径与读回记录不符')
    # Reject implicit rapid continuation, an ambiguity across NX dialects.
    rapid_lines = set()
    pending_rapid = False
    for line,raw,_ in cl._logical_lines(text):
        key = raw.upper().partition('/')[0].strip()
        if key == 'RAPID':
            if pending_rapid:
                missing.append('重复快移指令 L%d'%line)
            pending_rapid = True
        elif key in ('GOTO','FROM','FEDRAT','CIRCLE'):
            if pending_rapid:
                if key == 'GOTO':
                    rapid_lines.add(line)
                else:
                    missing.append('快移后缺少明确直线终点 L%d'%line)
            pending_rapid = False
    if pending_rapid:
        missing.append('快移缺少终点')
    for index,m in enumerate(op['motions']):
        line = m['line']
        if m['kind']=='position':
            if index:
                missing.append('中途重置刀位 L%d'%line)
            elif part_top is not None and m['end_mm'][2] <= part_top:
                missing.append('首刀位未在名义工件顶面上方 L%d'%line)
            continue
        p,q = m['start_mm'],m['end_mm']
        if not m['fixed_plus_z'] or not m['geometry_complete'] or not m['tool']:
            missing.append('刀轴、刀具或轨迹不完整 L%d'%line)
            continue
        if m['mode']=='rapid' and line not in rapid_lines:
            missing.append('快移状态不明 L%d'%line)
        feed = m.get('feed') or {}
        if m['mode']=='feed' and (feed.get('unit')!='MMPM' or not _positive(feed.get('mm_per_minute'))):
            missing.append('进给单位或数值未证实 L%d'%line)
        dz = p[2]-q[2]
        if m['mode']=='rapid':
            if m['arc'] or (p[:2]!=q[:2] and part_top is not None and min(p[2],q[2])<=part_top):
                errors.append('圆弧快移或名义工件内横向快移未验证 L%d'%line)
            if dz<0 and center and part_top is not None and p[2]<=part_top and math.dist(p[:2],center[:2])>_E:
                missing.append('孔内快退偏离孔中心，退刀空间待核 L%d'%line)
        if limit and _positive(feed.get('mm_per_minute')) and feed['mm_per_minute']>limit:
            errors.append('实际进给超过机床限值 L%d'%line)
        if dz <= 0.:
            if m['kind']=='helix':
                errors.append('孔粗铣出现上升螺旋 L%d'%line)
            continue
        a = m['arc']
        run = a['radius']*abs(a['sweep']) if a else math.dist(p[:2],q[:2])
        vertical = run <= 1.e-10
        slope = math.degrees(math.atan2(dz,run))
        item = dict(line=line, mode=m['mode'], kind='axial' if vertical else 'helix' if a else 'linear',
                    start_mm=p,end_mm=q,drop_mm=dz,xy_mm=run,angle_deg=slope,
                    above_part_top=(q[2]>part_top if part_top is not None else None),
                    feed_mm_min=(m.get('feed') or {}).get('mm_per_minute'))
        descents.append(item)
        if m['mode']=='rapid':
            if not vertical or measured or item['above_part_top'] is False:
                errors.append('快移下降未保持在名义孔顶上方的轴向接近段 L%d'%line)
            if center and math.dist(p[:2],center[:2]) > _E:
                errors.append('快移下降偏离孔中心 L%d'%line)
            continue
        if vertical:
            errors.append('独立纯轴向进给下降，不能由螺旋坡角证明 L%d'%line)
            continue
        if cap and slope > cap:
            errors.append('实测下降角超过记录中的实刀限值 L%d'%line)
        if not a:
            errors.append('额外直线斜降 L%d'%line)
            if expected and slope > expected['ramp_deg']:
                errors.append('进入段坡角超过本工序设定 L%d'%line)
            continue
        turns = a['turns']
        pitch = dz/turns
        radius = a['radius']
        sample = dict(item,circle_line=m['circle_record']['line'],turns=turns,
                      times=a['times_declared'],direction='CCW' if a['sweep']>0 else 'CW',
                      center_xy=a['center'][:2],helix_diameter=2*radius,pitch_mm=pitch,
                      path_mm=math.hypot(run,dz))
        measured.append(sample)
        if center and math.dist(a['center'][:2],center[:2]) > _E:
            errors.append('实测螺旋偏离孔中心 L%d'%line)
        if start_z is not None and (abs(p[2]-start_z)>_E or abs(q[2]-end_z)>_E):
            errors.append('螺旋起止高度与配置不符 L%d'%line)
        if not expected:
            continue
        if _positive(item['feed_mm_min']) and abs(item['feed_mm_min']-record['feed'])>_E:
            errors.append('螺旋进给速度与有效读值不符 L%d'%line)
        if abs(2*radius-expected['helix_diameter']) > _E:
            errors.append('实测刀心轨道直径与有效孔径减刀径不符 L%d'%line)
        sample.update(pitch_delta_mm=pitch-record['stepdown'],angle_delta_deg=slope-expected['ramp_deg'])
        # A pitch must reproduce the TOTAL drop, not only an average per turn.
        # Allow two rounded Zs and angular roundoff of both XY endpoints.
        if radius <= _E:
            missing.append('轨迹半径低于坐标分辨能力')
            continue
        z_bound = .00010001 + record['stepdown']*math.asin(_E/radius)/math.pi
        mismatch = dz-turns*record['stepdown']
        sample.update(accumulated_drop_delta_mm=mismatch, rounding_bound_mm=z_bound)
        if abs(mismatch) > z_bound:
            errors.append(('进入段过陡，单圈下降量过大' if mismatch>0 else '单圈下降量不足')+' L%d'%line)
    # Some legacy exports include only the entry. Preserve the scope of
    # configuration_match and explicitly leave the absent exit unverified.
    if op['motions'] and part_top is not None and op['motions'][-1]['end_mm'][2] <= part_top:
        review.append('末刀位未见退至名义工件顶面上方，退刀净空待核')
    if not measured:
        missing.append('未找到下降螺旋')
    elif len(measured)!=1:
        errors.append('存在多段下降螺旋，不可用平均坡角替代逐段检查')
    out['configuration_match'] = not (errors or missing)
    return out


def csv_motion_main(argv=None):
    """Offline diagnostic CLI. Do not import batch readers during bore checks."""
    from WorkbenchCsvMotionTrace import main
    return main(argv)


if __name__ == '__main__':
    raise SystemExit(csv_motion_main())
