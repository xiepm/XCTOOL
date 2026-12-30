"""NX 2412 planar non-cutting moves. Never infer active dimensions from legacy UF fields."""
import math
import WorkbenchMeasure as measure
from html import escape
from WorkbenchProcessLimits import MILL_ENTRY_MAX_DEG

# CAM_Typedefs.hxx, NcmPlanarBuilder and NcmPlanarEngRetBuilder.
SECTIONS = {
    'Root': 'CollisionCheck LimitEngRetToCutRegion InitialType FinalType InitialSafeDistanceBuilder '
            'FinalSafeDistanceBuilder TransferWithinLevelsType TransferWithinLevelsWith ApplySafetyToDirect '
            'TransferWithinLevelsSafeDistanceBuilder TransferWithinLevelsMaxFollowDistanceBuilder '
            'TransferWithinLevelsHeightBuilder TransferBetweenLevelsType TransferBetweenLevelsSafeDistanceBuilder '
            'OverlapDistanceBuilder PredrillPointsOutput PredrillPointsUseEffectDist PredrillPointsEffectDistBuilder',
    'ClearanceBuilder': 'ClearanceType SafeDistanceBuilder BoundingBoxClearance Radius PointObject AxisObject PlaneXform Body',
    'TransferBetweenRegionsBuilder': 'Type SafeDistanceBuilder ApplySafetyToDirect MaxToolAxisChange KinematicsBasedTransition'}
TITLES = {'EngageClosedAreaBuilder':'闭区进刀','EngageOpenAreaBuilder':'开区进刀',
          'EngageInitialClosedBuilder':'闭区首次进刀','EngageInitialOpenBuilder':'开区首次进刀',
          'RetractAreaBuilder':'区域退刀','RetractFinalBuilder':'最终退刀'}
for role in TITLES:
    SECTIONS[role]=('EngRetType HeightFrom LengthBuilder HeightBuilder RadiusBuilder DiameterBuilder '
        'ExtendBeforeArc ExtendAfterArc Vector ArcAngle SwingAngle RampAngle MinimumClearance MinClearanceBuilder '
        'StartAtArcCenter UseEffectDist EffectDistBuilder MinRampLengthBuilder UseMaxWidth MaxWidthBuilder '
        'Trim IgnoreBlankOnTrimSide HelicalRampAngleBuilder IfEngageDoesNotFit')
for role in ('From','Start','Return','Gohome'):
    SECTIONS['TransferAvoidance'+role+'Builder']='PointStatus ToolAxisStatus ToolAxisUsage Point ToolAxis'

PARAM_INTENT = {0:'mm',1:'%D',2:'function',3:'%FL',4:'%FL'}
MODES=('继承默认','同闭区','同进刀','螺旋','沿形状斜坡','往复斜坡','直线','圆弧','平行刀轴圆弧',
       '垂直刀轴圆弧','垂直部件圆弧','高速圆弧','指定点','下插或抬刀','沿矢量','直线到平面','矢量到平面','无')


def _number(v):
    if type(v) not in (int,float) or not math.isfinite(v):raise ValueError('无有效数值')
    return v


def _vec(v):
    return [_number(v.X),_number(v.Y),_number(v.Z)]


def _read(key,v):
    if v is None:return None
    if key in ('PointObject','Point'):return _vec(v.Coordinates)
    if key in ('AxisObject','ToolAxis','Vector'):return _vec(v.Vector)
    if key=='PlaneXform':return _vec(v.Origin)+_vec(v.Normal)
    if key=='Body':raise ValueError('安全体绑定待核')
    if type(v) is bool:return v
    if type(v) in (float,int):return _number(v)
    if hasattr(v,'Value'):
        item={'value':_number(v.Value)}
        if hasattr(v,'Intent'):
            i=int(str(v.Intent))
            item.update(intent=i,unit=PARAM_INTENT[i])
        if hasattr(v,'ValueIntent'):item['value_intent']=int(str(v.ValueIntent))
        if hasattr(v,'HasExpressionString') and v.HasExpressionString():
            expr=v.ExpressionString
            if not isinstance(expr,str):raise ValueError('表达式未读出')
            item['expression']=expr
        return item
    return int(str(v))


def capture(builder):
    """Snapshot builder controls. Dormant settings are not a motion trace."""
    try:ncm=builder.NonCuttingBuilder
    except AttributeError:return None
    if type(ncm).__name__!='NcmPlanarBuilder':return None
    data={'via':'NcmPlanarBuilder','fields':{},'unread':[]}
    for name,props in SECTIONS.items():
        try:obj=ncm if name=='Root' else getattr(ncm,name)
        except Exception:
            data['unread'].append(name)
            continue
        if obj is None:
            data['fields'][name]=None
            continue
        for key in props.split():
            full=name+'.'+key
            try:data['fields'][full]=_read(key,getattr(obj,key))
            except Exception:data['unread'].append(full)
    _remember(data)
    return data


def render(data,diameter):
    if not data:return ''
    fields=data['fields']
    lines=[]
    for name,title in TITLES.items():
        def value(key):
            entry=fields.get(name+'.'+key)
            if entry is None:return '—'
            if isinstance(entry,dict):
                val=entry['value']
                unit=entry.get('unit','')
                text='%g %s'%(val,unit)
                if unit=='%D' and type(diameter) in (int,float) and diameter>0:
                    text+='（按刀径折算 %g mm）'%(diameter*val/100.)
                return text
            return str(entry)
        mode=fields.get(name+'.EngRetType')
        text=MODES[mode] if type(mode) is int and 0<=mode<len(MODES) else value('EngRetType')
        row=[text,value('MinRampLengthBuilder'),value('DiameterBuilder'),value('RampAngle'),value('HelicalRampAngleBuilder')]
        lines.append('<tr><td>'+title+'</td>'+''.join('<td>'+escape(v)+'</td>'for v in row)+'</tr>')
    warnings='待核字段 '+str(len(data['unread'])) if data['unread'] else '已读取所列字段'
    return ('<details><summary>进退刀与区域转移 · '+warnings+'</summary>'
        '<p>以下包括未启用的设置。%D 按刀径计，%FL 按刃长计。实际运动、接近位置和净空另核。</p>'
        '<table><tr><th>范围</th><th>方式</th><th>最小斜坡长度</th><th>螺旋直径</th><th>坡角 °</th><th>螺旋角 °</th></tr>'
        +''.join(lines)+'</table><p>其余控制、单位及未读字段见原始记录中的 ncm。</p></details>')


def digest(data):
    import hashlib,json
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,allow_nan=False,
                                     separators=(',',':')).encode('utf8')).hexdigest()


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


# During generation prepath.json stores only the canonical digest. Keep a
# bounded immutable copy of the very same builder data until motion.inspect.
# No operation names, NX objects or decisions are cached. A miss stays open.
_snapshots={}


def _remember(data):
    import json
    raw=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')
    if len(raw)<=65536:
        stamp=digest(data)
        _snapshots.pop(stamp,None)
        if len(_snapshots)>=16:
            _snapshots.pop(next(iter(_snapshots)))
        _snapshots[stamp]=raw


def bound_snapshot(key,stamps,readback=None):
    import json
    stamp=stamps.get(key)
    if not stamp:
        raise ValueError('缺算前 NCM 摘要')
    if readback is None:
        raw=_snapshots.get(stamp)
        data=json.loads(raw) if raw else None
    else:
        data=readback.get(key)
    if (not data or digest(data)!=stamp or data.get('via')!='NcmPlanarBuilder'
            or data.get('unread')!=[] or data['fields'].get('Root.CollisionCheck') is not True):
        raise ValueError('NCM 实读缺失、未读或摘要不符')
    return data


def _distance(item,diameter):
    unit=item['unit']
    value=item['value']
    if (type(item['intent']) is not int or unit not in ('mm','%D') or PARAM_INTENT.get(item['intent'])!=unit
            or not _finite(value) or value<=0 or not _finite(diameter) or diameter<=0):
        raise ValueError('进刀距离或单位不符')
    return value if unit=='mm' else value*diameter/100.


def _rate(move,record,role):
    line,_,_,_,feed,source=move
    expected=record.get(role)
    if (not _finite(feed) or feed<=0 or not source or not _finite(expected) or expected<=0
            or role+'_raw' in record or abs(feed-expected)>.000051):
        raise ValueError(line+' 实际进给与 '+role+' 不符或未读')


def shoulder_entries(data,record,moves,*,spans=None):
    """Check measured approach groups, independent of display colours.

    Only the two observed shapes are qualified: axial approach into a helix,
    or approach plus a separate axial leg leading to an open area arc.
    Rates can coincide. The geometry is not proof of a non-cutting move.
    """
    fields=data['fields']
    opened='EngageOpenAreaBuilder.'
    closed='EngageClosedAreaBuilder.'
    def rate(move,role):
        _rate(move,record,role)
    def vertical(move):
        _,p,q,arc,_,_=move
        return not arc and p[:2]==q[:2] and p[2]>q[2]
    def contact_line(move):
        return move[0]+' Z%g→%g，%g mm/min（%s）'%(move[1][2],move[2][2],move[4],move[5])

    notes=[]
    i=0
    while i<len(moves):
        if not vertical(moves[i]):
            i+=1
            continue
        first=i
        while i<len(moves) and vertical(moves[i]):
            i+=1
        where=moves[first][0]
        if i==len(moves) or i-first>2:
            raise ValueError(where+' 轴降组缺后续入口或出现额外直降')
        rate(moves[first],'approach_feed')
        line,p,q,circle,_,_=moves[i]
        if circle and p[2]>q[2]:
            rate(moves[i],'engage_feed')
            if (i!=first+1 or fields[closed+'EngRetType']!=3 or type(fields[closed+'HeightFrom']) is not int
                    or fields[closed+'HeightFrom']!=1 or not _finite(record.get('stepdown')) or record['stepdown']<=0
                    or p[2]-q[2]>record['stepdown']+_distance(fields[closed+'HeightBuilder'],record['d'])+.00010001):
                raise ValueError(where+' 螺旋前轴降顺序或高度不符')
            if spans is not None:
                spans.append((first,None,i))
            notes.append(contact_line(moves[first])+' 后接下降螺旋 '+line)
            continue
        if (i!=first+2 or type(fields[opened+'EngRetType']) is not int or fields[opened+'EngRetType']!=7
                or type(fields[opened+'HeightFrom']) is not int or fields[opened+'HeightFrom']!=1
                or fields[opened+'StartAtArcCenter'] is not False):
            raise ValueError(where+' 未证实开区接近、轴降和圆弧的顺序或驱动')
        second=moves[first+1]
        rate(second,'engage_feed')
        height=_distance(fields[opened+'HeightBuilder'],record['d'])
        radius=_distance(fields[opened+'RadiusBuilder'],record['d'])
        angle=fields[opened+'ArcAngle']
        if abs(second[1][2]-second[2][2]-height)>.00010001:
            raise ValueError(second[0]+' 开区轴降与 NCM 高度不一致')
        rate(moves[i],'engage_feed')
        if not circle:
            if p[2]!=q[2] or p==q or i+1==len(moves) or not moves[i+1][3]:
                raise ValueError(line+' 开区等高引线或圆弧缺失')
            i+=1
            rate(moves[i],'engage_feed')
            c=moves[i][3][0]
            tangent=(c[5]*(q[1]-c[1]),-c[5]*(q[0]-c[0]))
            length=math.dist(p[:2],q[:2])
            if (length<=.00016 or radius<=.00016 or
                    math.dist([(q[k]-p[k])/length for k in (0,1)],
                              [t/radius for t in tangent])>.00016/length+.00032/radius):
                raise ValueError(line+' 开区引线与圆弧方向不相切')
        line,p,q,circle,_,_=moves[i]
        c,_,sweep,times=circle
        if (p[2]!=q[2] or times or not _finite(angle) or not 0.<angle<360. or radius<=.00016
                or abs(c[6]-radius)>.00005001
                or abs(sweep-math.radians(angle))>2*math.asin(.00016/radius)):
            raise ValueError(line+' 开区引弧与 NCM 半径、角度或层高不一致')
        if spans is not None:
            spans.append((first,first+2,i))
        notes.append(contact_line(moves[first])+' 接近，'+contact_line(second)+
                     ' 开区轴降，等高弧终点 '+line+'，R%g，%g°'%(radius,angle))
    if not notes:
        raise ValueError('没有可复核的台肩接近段')
    return notes


def _tangent(arc,straight,entering):
    """Check direction at the junction with a straight feed, not just its slope."""
    _,a,b,circle,_,_=arc
    c=circle[0]
    point=b if entering else a
    _,p,q,curve,_,_=straight
    length=math.dist(p[:2],q[:2])
    tangent=(c[5]*(point[1]-c[1]),-c[5]*(point[0]-c[0]))
    if (curve or p[2]!=q[2] or length<=.00016 or c[6]<=.00016
            or math.dist([(q[k]-p[k])/length for k in (0,1)],
                         [v/c[6] for v in tangent])>.00016/length+.00032/c[6]):
        raise ValueError(straight[0]+' 台肩切向衔接未核实')


def shoulder_plane(data,frame,axis,top,clearance):
    """Compare the active side plane to the setup, not the default +Z plane."""
    fields=data['fields']
    mode=fields['ClearanceBuilder.ClearanceType']
    plane=fields['ClearanceBuilder.PlaneXform']
    if (type(mode) is not int or mode!=3 or not isinstance(plane,(list,tuple))
            or len(plane)!=6 or not all(map(_finite,plane)) or tuple(plane[3:])!=tuple(axis)
            or not _finite(clearance) or clearance<=0):
        raise ValueError('未证实本装夹的定向平面或法向')
    height=sum(axis[j]*(plane[j]-frame[j]) for j in (0,1,2))
    if abs(height-top-clearance)>1.e-6:
        raise ValueError('生效安全面与本侧毛坯及设定净空不一致')
    return height


def shoulder_exits(data,record,moves,spans):
    """Pair each verified engage with one observed arc and two axial lifts.

    Return indices, not a new evidence record. The open-area radius is
    effective for same-as-engage only on a demonstrated open-area entry.
    """
    fields=data['fields']
    exit_mode=fields['RetractAreaBuilder.EngRetType']
    if (type(exit_mode) is not int or exit_mode not in (2,7)
            or any(type(fields[k]) is not int or fields[k]!=0
                   for k in ('RetractFinalBuilder.EngRetType','Root.FinalType'))):
        raise ValueError('台肩区域或最终退刀方式待核')
    result=[]
    for n,(first,lead,last) in enumerate(spans):
        stop=spans[n+1][0] if n+1<len(spans) else len(moves)
        up=next((k for k in range(last+1,stop) if moves[k][2][2]>moves[k][1][2]),stop)
        if (up<last+3 or up+2>stop or any(x[4] is not None for x in moves[up+2:stop])
                or any(x[3] or x[1][:2]!=x[2][:2] or x[1][2]>=x[2][2] for x in moves[up:up+2])):
            raise ValueError(moves[first][0]+' 台肩未找到成组的切削、退弧、抬刀与离开')
        arc=up-1 if moves[up-1][3] else up-2
        if arc<=last+1 or not moves[arc][3]:
            raise ValueError(moves[up][0]+' 抬刀前无可识别的退弧')
        for k in range(last+1,up):
            if moves[k][1][2]!=moves[k][2][2]:
                raise ValueError(moves[k][0]+' 切入至退刀之间层高变化待核')
            _rate(moves[k],record,'feed' if k<arc else 'retract_feed')
        _rate(moves[up],record,'retract_feed')
        _rate(moves[up+1],record,'departure_feed')
        if lead is not None:
            _tangent(moves[last],moves[last+1],True)
        _tangent(moves[arc],moves[arc-1],False)
        if arc==up-2:
            _tangent(moves[arc],moves[arc+1],True)
        if exit_mode==2 and lead is None:
            raise ValueError(moves[arc][0]+' 闭区螺旋后退弧的继承依据待核')
        key='EngageOpenAreaBuilder.' if exit_mode==2 else 'RetractAreaBuilder.'
        radius=_distance(fields[key+'RadiusBuilder'],record['d'])
        height=_distance(fields[key+'HeightBuilder'],record['d'])
        angle=fields[key+'ArcAngle']
        c,_,sweep,times=moves[arc][3]
        if (type(fields[key+'HeightFrom']) is not int or fields[key+'HeightFrom']!=1
                or fields[key+'StartAtArcCenter'] is not False or times or radius<=.00016
                or not _finite(angle) or not 0.<angle<360.
                or abs(c[6]-radius)>.00005001
                or abs(sweep-math.radians(angle))>2*math.asin(.00016/radius)
                or abs(moves[up][2][2]-moves[up][1][2]-height)>.00010001):
            raise ValueError(moves[arc][0]+' 退弧、抬刀高度与生效的 NCM 不符')
        result.append((arc,up))
    if not result or spans[0][0]!=0 or result[-1][1]+2!=len(moves):
        raise ValueError('退刀组以外存在未识别的起止运动')
    return result


def verify_closed_helix(data,record,lines):
    """Supplement the indexed geometry check for a single active helix driver.

    A closed-area setting need not be used on an open entry. Only count
    descending arcs. Never infer a helix from a stored builder diameter.
    """
    from WorkbenchP4Motion import numbers
    f=data['fields']
    key='EngageClosedAreaBuilder.'
    mode=f[key+'EngRetType']
    initial=('EngageInitialClosedBuilder','EngageInitialOpenBuilder')
    opened=f['EngageOpenAreaBuilder.EngRetType']
    if (type(mode) is not int or mode!=3 or type(opened) is not int
            or not 0<=opened<len(MODES) or opened==3
            or any(type(f[k+'.EngRetType']) is not int or f[k+'.EngRetType']!=0 for k in initial)):
        raise ValueError('无法唯一绑定闭区螺旋驱动')
    item=f[key+'DiameterBuilder']
    value=item['value']
    angle=f[key+'HelicalRampAngleBuilder']['value']
    if (not _finite(angle) or angle<=0. or not measure.at_most(MILL_ENTRY_MAX_DEG,angle,'deg')
            or not measure.same(record['closed_helix_setting'],angle,'deg')
            or not measure.same(record['ramp_deg'],angle,'deg') or not _finite(value) or value<=0
            or type(item['intent']) is not int or item['unit'] not in ('mm','%D')
            or PARAM_INTENT.get(item['intent'])!=item['unit']
            or not _finite(record['d']) or record['d']<=0):
        raise ValueError('闭区螺旋角或刀心轨道直径单位不符')
    diameter=value if item['unit']=='mm' else value*record['d']/100.
    count=0
    z=radius=None
    for line in lines:
        if line.startswith('CIRCLE/'):
            if radius is not None or z is None:
                raise ValueError('螺旋刀位缺起点或终点')
            radius=numbers(line[7:].partition(',TIMES,')[0])[6]
        elif line.startswith('GOTO/'):
            end=numbers(line[5:])[2]
            if radius is not None and end<z:
                if abs(2*radius-diameter)>.00010001:
                    raise ValueError('下降弧与原生刀心轨道直径不符')
                count+=1
            z,radius=end,None
    if radius is not None:
        raise ValueError('螺旋刀位缺终点')
    return count


def outward_review(reason, *, status='unknown', layers=None):
    """Advisory only. Absence of a descent is not proof of outward cutting."""
    rows=layers or []
    return dict(outward_proven=True if status=='proven' else False if rows else None,
                closed_outward=dict(status=status,reason=reason,layers=rows))


# NX metric CLSF stores coordinates to four decimal places. This bound is
# for comparing two rounded points, not a stock allowance or gouge limit.
_XY_ERROR=.00016


def _radial_extrema(origin,p,q,arc):
    """Distances in traversal order, including extrema *inside* the move."""
    a=math.dist(origin,p[:2])
    b=math.dist(origin,q[:2])
    if not arc:
        u,v=q[0]-p[0],q[1]-p[1]
        if not u and not v:return [a,b]
        t=((origin[0]-p[0])*u+(origin[1]-p[1])*v)/(u*u+v*v)
        if 0.<t<1.:
            return [a,math.dist(origin,(p[0]+u*t,p[1]+v*t)),b]
        return [a,b]
    c,start,sweep,times=arc
    distance=math.dist(origin,c[:2])
    if distance<=_XY_ERROR:
        return [a,c[6],b]
    direction=math.atan2(c[1]-origin[1],c[0]-origin[0])
    span=sweep+math.tau*(int(times or 1)-1)
    extremes=[]
    for angle,r in ((direction,distance+c[6]),(direction+math.pi,abs(distance-c[6]))):
        first=(c[5]*(start-angle))%math.tau
        # Two revolutions already contain every reversal. Never expand a
        # large TIMES count into thousands of duplicate points.
        for u in (first,first+math.tau):
            if 0.<u<span:extremes.append((u,r))
    return [a,*(r for _,r in sorted(extremes)),b]


def _outward_layer(line,origin,radius,z,moves,walls,record,regions=()):
    """Require a complete final turn at the bound wall of each layer."""
    row=dict(line=line,center_xy_mm=list(origin),level_mm=z,first_radius_mm=radius,
             last_radius_mm=radius,wall_tag=None,limit_mm=None,terminal_turn=False,
             monotone=True,proven=False)
    peak=radius
    turn=0.
    sense=None
    end_radius=None
    for p,q,arc in moves:
        for r in _radial_extrema(origin,p,q,arc):
            if r<peak-_XY_ERROR:row['monotone']=False
            peak=max(peak,r)
        row['last_radius_mm']=math.dist(origin,q[:2])
        if arc and math.dist(origin,arc[0][:2])<=_XY_ERROR:
            c,_,sweep,times=arc
            if c[5]!=sense or end_radius is None or abs(c[6]-end_radius)>_XY_ERROR:
                turn=0.
                sense,end_radius=c[5],c[6]
            turn+=sweep+math.tau*(int(times or 1)-1)
        else:
            turn=0.
            end_radius=None
    row['terminal_turn']=turn>=math.tau-1.e-8
    cut_radius=record['d']/2.
    stock=record.get('wall_stock')
    targets=[w for w in walls if math.dist(w['center'],origin)<=_XY_ERROR
             and w['low']-_XY_ERROR<=z<=w['high']+_XY_ERROR]
    if len(targets)!=1 or not _finite(stock) or stock<0:
        row['reason']='缺少唯一对应的完整圆壁、有效层高或侧壁余量'
        if not targets and regions and _finite(stock) and stock>=0:
            import WorkbenchOutward as outward
            return outward.inspect(row,regions,moves,record)
    else:
        wall,=targets
        limit=wall['radius']-stock-cut_radius
        row.update(wall_tag=wall['tag'],limit_mm=limit)
        if not row['monotone']:
            row['reason']='层内出现向心回切'
        elif not row['terminal_turn'] or not end_radius>radius+_XY_ERROR:
            row['reason']='末圈未完整闭合或半径未增大'
        elif (peak+math.dist(origin,wall['center'])>limit+_XY_ERROR
                or not measure.same(limit,end_radius,'mm')
                or abs(limit-row['last_radius_mm'])>_XY_ERROR):
            row['reason']='刀心扫掠半径或末圈与扣除刀半径、侧壁余量的目标不符'
        else:
            row.update(proven=True,reason='圆壁匹配，层内向外扩展至完整末圈')
    return row


def verify_closed_outward(data,record,lines,*,walls=(),open_only=False,regions=()):
    """Report ordered closed-helix landings; never infer a wall from entry diameter.

    walls and regions are operation-bound NX circles and extruded floors in this CLSF frame.
    open_only is supplied only after the independent stock and motion check.
    """
    layers=[]
    try:
        from WorkbenchIndexedEntry import arc_data
        from WorkbenchP4Motion import numbers
        if not lines or lines[-1]!='END-OF-PATH' or lines.count('END-OF-PATH')!=1:
            raise ValueError('刀位工序终点不完整')
        count=verify_closed_helix(data,record,lines)
        if not count:
            if open_only and not walls and not regions:
                return outward_review('本工序仅见开放区引入，未使用闭区螺旋',status='not_applicable')
            return outward_review('未证实闭区螺旋，也缺少仅从开放侧进入的证据')
        landing=p=arc=None
        moves=[]
        feed=rapid=False
        for number,text in enumerate(lines,2):
            key,_,v=text.partition('/')
            if key=='PAINT':continue
            if key=='RAPID':
                rapid,feed=True,False
            elif key=='FEDRAT':
                feed=float(v.split(',')[-1])
                if not _finite(feed) or feed<=0:raise ValueError('进给无效')
            elif key=='CIRCLE':
                if not p or not feed or rapid or arc:raise ValueError('圆弧前序不完整')
                arc=v
            elif key=='GOTO':
                point=numbers(v)
                if not (len(point)==3 or point[3:]==[0.,0.,1.]) or not (rapid or feed):
                    raise ValueError('未核实刀轴或进给 L%d'%number)
                q=point[:3]
                circle=arc_data(arc,p,q) if arc else None
                if landing and (rapid or p[2]!=q[2]):
                    # Consecutive pieces of one descending helix share a
                    # landing. Do not stitch arcs across a retract/transfer.
                    continued=(not moves and circle and p[2]>q[2]
                               and math.dist(landing[1],circle[0][:2])<=_XY_ERROR
                               and abs(landing[2]-circle[0][6])<=_XY_ERROR)
                    if not continued:
                        layers.append(_outward_layer(*landing,moves,walls,record,regions))
                    landing=None
                    moves=[]
                if circle and p[2]>q[2]:
                    c=circle[0]
                    landing=('L%d'%number,c[:2],c[6],q[2])
                elif p and q[2]<p[2] and p[:2]!=q[:2] and not rapid:
                    raise ValueError('存在未绑定的直线斜降 L%d'%number)
                elif landing and (circle or p!=q):
                    moves.append((p,q,circle))
                elif (regions and p and p[2]==q[2] and (circle or p!=q)
                      and any(v['low']-_XY_ERROR<=q[2]<=v['high']+_XY_ERROR for v in regions)):
                    raise ValueError('非圆闭区层内存在未绑定的同高运动 L%d'%number)
                p,arc,rapid=q,None,False
            elif key not in ('MSYS','TLDATA','LOAD','$$ centerline data','END-OF-PATH',''):
                raise ValueError('外展复核未支持的刀位指令 '+key)
        if landing:layers.append(_outward_layer(*landing,moves,walls,record,regions))
        if not layers:raise ValueError('没有可核对的闭区切削层')
    except (KeyError,IndexError,TypeError,ValueError,ArithmeticError,AttributeError) as exc:
        return outward_review('闭区外展证据不完整 · '+str(exc),layers=layers)
    missed=next((v for v in layers if not v['proven']),None)
    if missed:return outward_review(missed['line']+' '+missed['reason'],layers=layers)
    return outward_review('已按刀心轨迹核对 %d 层外展，不代表实际材料去除'%len(layers),
                          status='proven',layers=layers)


def check(data,record,assessment,*,lines=None,walls=(),open_only=False):
    if record.get('builder')=='CavityMillingBuilder':
        result=(outward_review('待绑定实际刀位，单凭进刀参数不能确认层内外展')
                if lines is None else verify_closed_outward(data,record,lines,walls=walls,open_only=open_only))
        assessment.update(result)
        if result['closed_outward']['status']=='unknown':
            assessment['review'].append('闭区由内向外待核 · '+result['closed_outward']['reason'])
    if not data:
        if record.get('builder') in ('CavityMillingBuilder','ZLevelMillingBuilder'):
            assessment['review'].append('缺少平面进退刀实读值，不能根据备用角度确认切入')
        return
    fields=data['fields']
    cap=record.get('ramp_max')
    if cap is not None and not (_finite(cap) and 0 < cap <= 90):
        assessment['errors'].append('刀具组件允许坡角无效')
        cap=None
    if data['unread']:
        assessment['review'].append('非切削移动存在未读设置，需逐项核实')
    if fields.get('Root.CollisionCheck') is False:
        assessment['review'].append('进退刀碰撞检查选项未开启')
    for key in ('EngageClosedAreaBuilder','EngageOpenAreaBuilder','EngageInitialClosedBuilder','EngageInitialOpenBuilder'):
        mode=fields.get(key+'.EngRetType')
        title=TITLES[key]
        if type(mode) is not int or not 0 <= mode < len(MODES):
            assessment['review'].append(title+'方式未读出或不支持')
            continue
        if mode==13:
            assessment['review'].append(title+'采用轴向下插，需核对预孔、前序扫掠或实际中心刃能力')
        if mode not in (3,4,5):
            continue  # Inactive values cannot qualify, or disqualify, this move.
        if mode==3:
            item=fields.get(key+'.HelicalRampAngleBuilder')
            angle=item.get('value') if isinstance(item,dict) else None
            dia=fields.get(key+'.DiameterBuilder')
            if (not isinstance(dia,dict) or dia.get('unit') not in ('mm','%D')
                    or not _finite(dia.get('value')) or dia['value']<=0
                    or (dia.get('unit')=='%D' and 'd' in record
                        and (not _finite(record['d']) or record['d']<=0))):
                assessment['errors'].append(title+'螺旋直径或驱动单位无法核实')
            elif dia['unit']=='%D' and 'd' not in record:
                assessment['review'].append(title+'未读到刀径，无法折算螺旋直径')
        else:
            angle=fields.get(key+'.RampAngle')
        if not _finite(angle) or not 0<angle<90:
            assessment['errors'].append(title+'坡角缺失或无效')
        elif cap is not None and angle>cap:
            assessment['errors'].append(title+'坡角超过刀具组件允许上限')
        elif not measure.at_most(MILL_ENTRY_MAX_DEG,angle,'deg'):
            assessment['errors'].append(title+'坡角超出车间上限 %g°'%MILL_ENTRY_MAX_DEG)
        elif cap is None:
            assessment['review'].append(title+'缺少刀具组件允许坡角')
    for key,v in fields.items():
        if key.endswith('SafeDistanceBuilder') and v is not None:
            if not isinstance(v,dict) or not _finite(v.get('value')):
                assessment['review'].append('安全距离未核实 '+key)
            elif v['value']<0:
                assessment['errors'].append('负安全距离，需核实 '+key)
