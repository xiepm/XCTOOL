"""Offline checks for both ends of the explicit web lead trial.

A sufficient lateral exit keeps the full nominal disk beyond the initial
block. Point observations, colour codes and an aggregate volume change
are never extended to prove a new exit path. No mesh is loaded here.
"""
import hashlib
import json
import math
from typing import NamedTuple

import WorkbenchIndexedEntry as entry
import WorkbenchWeb as web


def require(ok,reason):
    if not ok:raise ValueError('台肩退出 · '+reason)


def positive(value):
    return type(value) in (float,int) and math.isfinite(value) and value>0


def _digest(s):
    return isinstance(s,str) and len(s)==64 and all(c in '0123456789abcdef' for c in s)


def _small(read,key,stamp):
    require(_digest(stamp),'未绑定 '+key)
    raw=read(key,stamp)
    require(len(raw)<=8*1024*1024 and hashlib.sha256(raw).hexdigest()==stamp,'摘要或大小不符 '+key)
    return json.loads(raw)


def _scan(read,prefix,point,samples):
    result=[]
    for file,key,offset in (('comparison.json','primary_sha256',.18),('fine.json','fine_sha256',.06)):
        data=_small(read,prefix+file,point[key])
        require(data['mesh_sha256']==point['mesh_sha256'] and data['triangles']==point['triangles']
                and data['offset_mm']==offset and data['face_count']==len(samples)
                and data['sample_count']==sum(map(len,samples.values()))
                and data['faces'].keys()==samples.keys()
                and data['missing']==data['boundary_or_nonmanifold_edges']==0,
                '毛坯网格、拓扑或测点与检查点不符 '+prefix+file)
        stock=set()
        for tag,row in data['faces'].items():
            ids=row['stock']
            count=len(samples[tag])
            require(count>0 and type(row['count']) is int and row['count']==count and row['missing']==[]
                    and isinstance(ids,list) and all(type(i) is int and 0<=i<count for i in ids)
                    and len(set(ids))==len(ids),'余料测点缺失、重复或越界 '+prefix+file+' 面 '+tag)
            stock.update((tag,i) for i in ids)
        require(data['stock']==len(stock),'余料总数不符 '+prefix+file)
        result.append(stock)
    return result


def stock(state,read):
    """Bind the two input checkpoints and final output using small receipts."""
    job=state['multiside']
    roots=job['web']['roots']
    order=state['operations']
    names=[web.END[tuple(r['axis'])] for r in roots]
    require(len(roots)==2 and order[-2:]==names and len(set(order))==len(order)
            and state['production_release'] is False and state['final_verification']=='cleanup',
            '双肩与连续工序不匹配')
    steps=state['stock_steps']
    samples=_small(read,'samples.json',steps['samples_sha256'])
    first=len(order)-2
    indices=[p['after'] for p in steps['checkpoints']]
    require(all(type(i) is int for i in indices) and indices==sorted(set(indices))
            and indices[-3:]==list(range(first,first+3)),'逐肩输入毛坯次序缺失或重复')
    points=steps['checkpoints'][-3:]
    final=state['cleanup']
    material=json.loads(read('cleanup/material.json',None))
    run=material['operations']
    require(material['status']=='MESH_GENERATED' and material['checkpoint_removed'] is True
            and material['cache_reset']['paths_unchanged'] is True and material['cache_reset']['status']=='CLEARED'
            and material['mesh']['file_sha256']==points[-1]['mesh_sha256']
            and 0<material['profile']['ipw']['chordal_tolerance_mm']<=.0008
            and [e['name'] for e in run]==order and len({e['tag'] for e in run})==len(run)
            and all(e['status']=='GENERATED' for e in run)
            and [(e['name'],e['tag']) for e in run[-2:]]==
                [(e['name'],e['gouge']['tag']) for e in state['auxiliary'][-2:]],
            '毛坯生成顺序、精度、缓存或工序身份不一致')
    require(final['operations']==len(order) and final['status']=='MESH_GENERATED'
            and not final.get('error') and final['mesh']['file_sha256']==points[-1]['mesh_sha256']
            and all(final['mesh'][k]==points[-1][k] for k in ('volume_mm3','triangles'))
            and all(_digest(p['mesh_sha256']) and type(p['triangles']) is int and p['triangles']>0
                    and positive(p['volume_mm3']) for p in points)
            and len({p['mesh_sha256'] for p in points})==3
            and points[0]['volume_mm3']>points[1]['volume_mm3']>points[2]['volume_mm3'],
            '逐肩材料摘要、去除量或最终网格不符')
    scans=[_scan(read,'cut_ipw/'+str(p['after'])+'/' if j<2 else 'cleanup/',p,samples)
           for j,p in enumerate(points)]
    # The same floor tag belongs to both roots. Distinguish its two sets
    # of adjacency samples by the exact geometric construction, never order.
    bands=[]
    for root in roots:
        ids=set()
        for tag,sample in web.probes([root]):
            indices=[i for i,v in enumerate(samples[str(tag)]) if v==sample]
            require(len(indices)==1,'根边邻近测点缺失或重复 '+str(root['edge']))
            ids.add((str(tag),indices[0]))
        require(len(ids)==6,'双面根边测点不足')
        bands.append(ids)
    require(not bands[0].intersection(bands[1]),'左右台肩共用测点混淆')
    changes=[]
    for level,series in zip((.18,.06),zip(*scans,strict=True),strict=True):
        require(not series[-1],'清根后仍有余料 '+str(level))
        for j,root in enumerate(roots):
            before,after=series[j:j+2]
            changed=before-after
            wall=str(root['tag'])
            floor=str(root['floor'])
            other=str(roots[1-j]['tag'])
            require(after<=before and bands[j]<=changed and not changed.intersection(bands[1-j])
                    and not any(tag==wall for tag,_ in after)
                    and not any(tag==other for tag,_ in changed)
                    and all(tag in (wall,floor) for tag,_ in changed),
                    names[j]+' '+str(level)+' 余料转移、根边覆盖或加工面归属不符')
            changes.append((names[j],level,len(changed)))
    return changes


def controls(state,read,rows):
    """The active NCM snapshot and feeds must belong to these same operations."""
    import WorkbenchNcm as ncm
    data=_small(read,'prepath.json',state['prepath_sha256'])
    names=state['operations']
    records=[v['record'] for v in data['items']]
    require(data['allowed'] is True and data['simulation_only'] is True and data['errors']==[]
            and data['production_release'] is False and [r['name'] for r in records]==names,
            '算前参数顺序或状态不一致')
    for name,record in zip(names[-2:],records[-2:],strict=True):
        row=rows[name]
        f=row['ncm']['fields']
        require(f['Root.TransferWithinLevelsWith']==0 and f['Root.ApplySafetyToDirect'] is False
                and f['Root.TransferBetweenLevelsType']==0,'转移类型或方向设置已变化 '+name)
        for target in ('From','Start','Return','Gohome'):
            prefix='TransferAvoidance'+target+'Builder.'
            require(all(type(f[prefix+k]) is int and f[prefix+k]==0 for k in
                        ('PointStatus','ToolAxisStatus','ToolAxisUsage')) and
                    f[prefix+'Point'] is None and f[prefix+'ToolAxis'] is None,
                    name+' 存在未核实的避让点或刀轴 '+target)
        require(data['ncm_sha256'][name]==ncm.digest(row['ncm']) and row['ncm']['unread']==[]
                and all(record[k]==row['record'][k] for k in
                        ('name','tool','tool_id','d','fl','radius','feed','engage_feed','approach_feed',
                         'retract_feed','departure_feed','step_feed','stepover','stepdown','rpm',
                         'allowance','wall_stock','floor_stock','collision_check','ipw_check')),
                '算前与保存的 NCM 或原生工况不一致 '+name)


def tools(state,rows,blocks):
    """Verify modal LOAD inheritance, including its adjustment register."""
    active=None
    for name,block in zip(state['operations'][-2:],blocks[-2:],strict=True):
        rec=rows[name]['record']
        matches=[t for t in state['tools'] if t['name']==rec['tool'] and t['source_id']==rec['tool_id']]
        require(len(matches)==1,'刀具与实读源不唯一 '+name)
        t=matches[0]
        p=t['parameters']
        assembly=t['assembly']
        require(p['TlDiameterBuilder']==rec['d'] and p['TlFluteLnBuilder']==rec['fl']
                and p['TlHeightBuilder']==rec['length'] and p['TlCor1RadBuilder']==rec['radius']==0.
                and p['TlShankDiaBuilder']==assembly['straight_shank_diameter_mm']==rec['d']
                and assembly['native_verified'] is True and assembly['builder_readback_matches'] is True
                and assembly['shank'] is None and assembly['holder']['sections']
                and all(positive(v[k]) for v in assembly['holder']['sections'] for k in
                        ('length_mm','lower_diameter_mm','upper_diameter_mm')),
                '刀具、直柄或刀柄回读不符 '+name)
        number,reg=p['TlNumberBuilder'],p['TlAdjRegBuilder']
        require(all(type(x) is int and x>0 for x in (number,reg)),'刀号或调整寄存器无效 '+name)
        lines=block.splitlines()
        load=[s for s in lines if s.partition('/')[0]=='LOAD']
        first=next((i for i,s in enumerate(lines) if s.startswith('GOTO/')),0)
        expected=(rec['tool'],rec['tool_id'],number,reg)
        require((load==['LOAD/TOOL,%d,ADJUST,%d'%(number,reg)] and load[0] in lines[:first])
                or (not load and active==expected),'无本工序换刀或相邻同刀继承证据 '+name)
        active=expected


class Move(NamedTuple):
    line:int
    p:tuple
    q:tuple
    arc:object
    rate:float
    source:int
    link:bool


def _visits(lines,rec):
    require(sum(l.startswith('MSYS/') for l in lines)==sum(l.startswith('TLDATA/') for l in lines)==1,
            '坐标系或刀具声明重复、缺失')
    visits=[]
    pt=arc=rate=source=None
    metric=rapid=end=link=False
    for i,raw in enumerate(lines,2):
        key,_,v=raw.partition('/')
        where='L'+str(i)+' '
        require(not end or not raw,where+'结束后仍有刀位')
        require(arc is None or key=='GOTO',where+'圆弧终点被跳过')
        if key=='RAPID':
            require(not rapid,where+'重复快移')
            rapid=True
            rate=source=None
        elif key=='FEDRAT':
            if v.startswith('MMPM,'):metric=True
            require(metric and not rapid,where+'进给单位或快移状态异常')
            rate,=entry.numbers(v.removeprefix('MMPM,'))
            require(positive(rate),where+'无有效进给')
            source=i
        elif key=='CIRCLE':
            require(pt and not rapid and rate,where+'圆弧没有进给起点')
            arc=v
        elif key=='GOTO':
            q=entry.numbers(v)
            require(len(q)==3 or q[3:]==[0.,0.,1.],where+'刀轴异常')
            q=tuple(q[:3])
            if rapid:
                visits.append((i,q,[]))
                rapid=False
            else:
                require(pt and visits and rate and source,where+'刀位缺首个定位或实际进给')
                try:shape=entry.arc_data(arc,pt,q) if arc is not None else None
                except (TypeError,ValueError,IndexError) as exc:
                    raise ValueError(where+'圆弧不连续 '+str(exc)) from exc
                visits[-1][2].append(Move(i,pt,q,shape,rate,source,link))
            pt,arc=q,None
        elif key=='PAINT':
            if v.startswith('COLOR,'):link=v.split(',')[1]=='36'
        elif key=='TLDATA':
            require(v.startswith('MILL,') and entry.numbers(v[5:])[:2]==[rec['d'],0.],
                    where+'平底刀尺寸与回读不符')
        elif key=='END-OF-PATH':
            end=True
        elif key not in ('MSYS','LOAD','$$ centerline data',''):
            raise ValueError(where+'未知移动 '+key)
    require(end and visits and arc is None and not rapid,'末端轨迹、定位或结束标记缺失')
    return visits


def _bounds(move,project):
    """Oriented circular envelope, including interior extrema and rounded endpoints."""
    points=[move.p,move.q]
    if move.arc:
        c,start,sweep,times=move.arc
        angles=[start,start-c[5]*sweep]
        for theta in (0.,math.pi/2,math.pi,3*math.pi/2):
            if times or (c[5]*(start-theta))%math.tau<=sweep+1.e-12:angles.append(theta)
        points.extend((c[0]+c[6]*math.cos(t),c[1]+c[6]*math.sin(t),move.p[2]) for t in angles)
    values=list(map(project,points))
    return tuple((min(v),max(v)) for v in zip(*values))


def _clearance(interval,domain,r):
    return max(domain[0]-interval[1],interval[0]-domain[1])-r


def _tangent(arc,line,after):
    if line.arc or line.p[2]!=line.q[2]:return False
    point=arc.q if after else arc.p
    c=arc.arc[0]
    d=math.dist(line.p,line.q)
    if min(d,c[6])<=.00016:return False
    tangent=(c[5]*(point[1]-c[1]),-c[5]*(point[0]-c[0]))
    return math.dist([(line.q[k]-line.p[k])/d for k in (0,1)],
                     [v/c[6] for v in tangent])<=.00016/d+.00032/c[6]


def _mm(item,d):
    intent=item['intent']
    require(type(intent) is int and intent in (0,1) and item['unit']==('mm','%D')[intent]
            and positive(item['value']),'退刀长度或单位异常')
    return item['value'] if intent==0 else item['value']*d/100.


def review(plan,lines,rec,origin,ncm,box,clearance):
    """Return every identified hold, including low links before a bad lift.

    Only verified open-area visits with one planar departure then two
    upward legs are in scope. Do not infer a cut from matching feed values.
    """
    require(ncm.get('via')=='NcmPlanarBuilder' and ncm.get('unread')==[],'原生进退刀有未读字段')
    fields=ncm['fields']
    plane=fields['ClearanceBuilder.PlaneXform']
    frame,=[entry.numbers(l[5:]) for l in lines if l.startswith('MSYS/')]
    axis=plan.axis
    r=plan.radius
    side=tuple(-v for v in plan.direction)
    require(len(box)==6 and all(math.isfinite(x) for x in box) and positive(clearance)
            and all(box[i]<box[i+3] for i in range(3)) and axis in web.END and side in web.END
            and web.dot(axis,side)==0 and plan.block==(-web.extent(box,plan.direction),web.extent(box,side))
            and math.dist(frame[:3],origin)<.00011 and positive(r) and rec['d']==2*r
            and rec['kind']=='flat' and rec['radius']==0. and rec['ipw_check'] is True
            and rec['collision_check'] is True and positive(rec['tolerance']) and rec['tolerance']<=.001
            and all(rec[k]==0. for k in ('allowance','floor_stock','wall_stock')),
            '轴、原点、毛坯、检查、刀具或留量不符')
    def project(pt):
        p,i,sign,_=entry._part_tip(frame,pt)
        require(axis[i]==sign,'实际刀轴与台肩外法向不同')
        return web.dot(p,side),p[2],web.dot(p,axis)
    top=web.extent(box,axis)
    safe=top+clearance
    require(fields['Root.CollisionCheck'] is True and
            all(type(fields[k]) is int and fields[k]==v for k,v in (
                ('Root.InitialType',0),('Root.FinalType',0),('RetractFinalBuilder.EngRetType',0),
                ('Root.TransferWithinLevelsType',3),('TransferBetweenRegionsBuilder.Type',0),
                ('ClearanceBuilder.ClearanceType',3)))
            and len(plane)==6 and all(math.isfinite(v) for v in plane) and tuple(plane[3:])==axis
            and abs(web.dot(plane[:3],axis)-safe)<=1.e-6 and safe>top+entry.AXIAL_MARGIN,
            '实际定向安全面、法向、转移或碰撞保护不符')
    inherited=fields['RetractAreaBuilder.EngRetType']
    require(type(inherited) is int and inherited in (2,7),'未绑定的区域退刀类型')
    prefix='EngageOpenAreaBuilder.' if inherited==2 else 'RetractAreaBuilder.'
    arc_mode=plan.mode=='Arc'
    expected=7 if arc_mode else 14
    require(plan.mode in ('Arc','AlongVector') and type(fields[prefix+'EngRetType']) is int
            and fields[prefix+'EngRetType']==expected and fields['EngageOpenAreaBuilder.EngRetType']==expected
            and fields[prefix+'HeightFrom']==1,'有效退刀方式或高度基准不符')
    height=_mm(fields[prefix+'HeightBuilder'],rec['d'])
    if arc_mode:
        radius=_mm(fields[prefix+'RadiusBuilder'],rec['d'])
        require(fields[prefix+'StartAtArcCenter'] is False and fields[prefix+'ArcAngle']==90.
                and radius==r,'有效退弧半径、角度或起点不符')
    else:
        require(tuple(fields[prefix+'Vector'])==plan.direction,'有效退出矢量不符')
        distance=_mm(fields[prefix+'LengthBuilder'],rec['d'])
    issues=[]
    covered=[]
    edge=entry.EDGE_MARGIN+1.e-10
    near=min(.00005,rec['tolerance'])+1.e-10

    def flag(line,reason):
        issues.append('L'+str(line)+' '+reason)

    def rate(m,role):
        if not positive(rec.get(role)) or role+'_raw' in rec or m.rate!=rec[role]:
            flag(m.line,'进给来源 L%d 的 %g 与 %s 不符'%(m.source,m.rate,role))

    def outer(m,role):
        uv,h,w=_bounds(m,project)
        wall=_clearance(uv,plan.span,r)
        gap=_clearance(uv,plan.block,r)
        if wall<=edge and w[0]<=plan.level+entry.AXIAL_MARGIN+1.e-10:
            flag(m.line,role+'触及目标壁面净空带')
        if gap<=edge:
            # Moving the end point cannot prove the low exit or an arc
            # interior. No point-only IPW result is consumed by this test.
            flag(m.line,role+'未整段退出初始毛坯，沿根边轴的有符号余距 %.8g mm，不能借用单点 IPW'%gap)
        if h[1]+r>plan.root_z+1.e-9 and gap<=edge:
            flag(m.line,role+'刀缘与相邻底面待核')
        return -1 if uv[1]<plan.block[0] else 1 if uv[0]>plan.block[1] else 0

    for start,position,moves in _visits(lines,rec):
        if abs(project(position)[2]-safe)>near:flag(start,'定位不在本轴安全面')
        if not moves:
            flag(start,'定位后无进刀与退出')
            continue
        for m in moves:
            if m.link:rate(m,'step_feed')
            if not m.arc and math.dist(m.p,m.q)<=math.sqrt(3)*.0001:
                flag(m.line,'移动过短，不能判定方向')
            if m.arc and m.arc[3]:flag(m.line,'带圈数圆弧未核实')
            if m.arc and m.p[2]!=m.q[2]:flag(m.line,'非等高弧段')
        # Start at the FIRST positive axial movement. A second lift group,
        # extra lateral motion or rapid separator cannot mask an earlier one.
        up=next((k for k,m in enumerate(moves) if m.q[2]>m.p[2]),len(moves))
        if up==len(moves):
            flag(moves[-1].line,'定位结束前没有可识别的抬刀')
            continue
        lift=moves[up]
        end=project(moves[-1].q)
        if len(moves)!=up+2:flag(lift.line,'必须连续两段抬刀并直接回到安全面')
        for k,m in enumerate(moves[up:]):
            role='首次抬刀' if k==0 else '离开' if k==1 else '抬刀后多余移动'
            if m.arc or m.p[:2]!=m.q[:2] or m.p[2]>=m.q[2] or k>1:
                flag(m.line,role+'并非连续正向轴升')
            outer(m,role)
            rate(m,'retract_feed' if k==0 else 'departure_feed')
        if abs(lift.q[2]-lift.p[2]-height)>.00010001:flag(lift.line,'首段抬刀高度与生效 NCM 不符')
        if abs(end[2]-safe)>near:flag(moves[-1].line,'离开后未回到当前定向安全面')
        if up<4:
            flag(lift.line,'没有完整侧进、切削与退出')
            continue
        for i,m in enumerate(moves[:2]):
            if m.arc or m.p[:2]!=m.q[:2] or m.p[2]<=m.q[2]:flag(m.line,'接近与切入须为两段连续直降')
            rate(m,'approach_feed' if i==0 else 'engage_feed')
            outer(m,'轴降')
        engage='EngageOpenAreaBuilder.'
        if abs(moves[1].p[2]-moves[1].q[2]-_mm(fields[engage+'HeightBuilder'],rec['d']))>.00010001:
            flag(moves[1].line,'开区轴降高度与 NCM 不符')
        first=2
        if arc_mode:
            if not moves[first].arc:first+=1
            if first>=up or not moves[first].arc:
                flag(moves[2].line,'开区引弧缺失，无法继承退出设置')
                continue
            if first+1>=up or not _tangent(moves[first],moves[first+1],True):
                flag(moves[first].line,'引弧与后续直线方向不相切')
            if first==3 and not _tangent(moves[first],moves[2],False):
                flag(moves[2].line,'引线与引弧方向不相切')
            c,_,sweep,times=moves[first].arc
            if (times or abs(c[6]-_mm(fields[engage+'RadiusBuilder'],rec['d']))>.00005001
                    or abs(sweep-math.radians(fields[engage+'ArcAngle']))>2*math.asin(.00016/r)):
                flag(moves[first].line,'引弧半径或扫向与 NCM 不符')
            for m in moves[2:first+1]:outer(m,'开区引入')
            for m in moves[2:first+1]:rate(m,'engage_feed')
            first+=1
        # Never borrow a cutting stroke or the chord of the lead arc to
        # account for a truncated open-area extension. The nominal length
        # has already been tied to the geometry in lead._record.
        label='弧后引入线' if arc_mode else '矢量引入线'
        lead_line=None
        if first>=up or moves[first].rate!=rec['engage_feed'] or rec['engage_feed']==rec['feed']:
            flag(moves[first].line,label+'缺少单独的切入进给证据')
        else:
            lead_line=moves[first]
            first+=1
            rate(lead_line,'engage_feed')
            p,q=project(lead_line.p),project(lead_line.q)
            if (lead_line.arc or lead_line.link or p[1:]!=q[1:]
                    or (q[0]-p[0])*(sum(plan.span)-2*p[0])<=0):
                flag(lead_line.line,label+'偏离根边、折返或未保持同一层直线')
            item=fields[engage+('ExtendAfterArc' if arc_mode else 'LengthBuilder')]
            if (item['unit']!='mm' or type(item['intent']) is not int or item['intent']!=0
                    or not positive(item['value']) or abs(abs(q[0]-p[0])-item['value'])>.00010001):
                flag(lead_line.line,label+'沿根边的实际投影长度与生效的毫米请求不符')
            if first<up and moves[first].rate==rec['engage_feed']:
                flag(moves[first].line,label+'存在多段或跳过了切削分界')
        tail=up-1
        if arc_mode:
            arcs=[k for k in range(first,up) if moves[k].arc]
            if not arcs:
                flag(lift.line,'没有退弧，不能从最后一段切削直接抬刀')
                continue
            tail=arcs[-1]
            if up-tail>2:
                for m in moves[tail+2:up]:flag(m.line,'退弧到起升之间有多余连接')
            for k in arcs[:-1]:
                # Cannot distinguish a second retreat from an unlabelled
                # link or a cutting arc. Do not silently skip that prefix.
                flag(moves[k].line,'有额外弧段，不能把多段退弧当成单段')
                outer(moves[k],'未归属弧')
            arc=moves[tail]
            c,_,sweep,times=arc.arc
            if times or abs(c[6]-radius)>.00005001 or abs(sweep-math.pi/2)>2*math.asin(.00016/radius):
                flag(arc.line,'退弧半径、扫向或转角不符')
            if tail<=first or not _tangent(arc,moves[tail-1],False):
                flag(arc.line,'退弧未沿最后一段切削的正切方向离开')
            if tail+1<up and not _tangent(arc,moves[tail+1],True):
                flag(moves[tail+1].line,'引出线与退弧方向不相切')
        else:
            m=moves[tail]
            if m.arc or abs(math.dist(m.p,m.q)-distance)>.00010001:
                flag(m.line,'退出矢量的投影长度或类型不符')
        if tail<=first:flag(lift.line,'未证实实际切削后侧向离开')
        at=project(lift.p)[0]
        sign=-1 if at<plan.block[0]-r-edge else 1 if at>plan.block[1]+r+edge else 0
        if not sign:flag(lift.line,'首次抬刀前未能确认退出端，不能推定方向')
        if sign and lead_line and sign*(project(lead_line.q)[0]-project(lead_line.p)[0])<=0:
            flag(lead_line.line,label+'与实际退出端不一致')
        for k,m in enumerate(moves[tail:up]):
            p,q=project(m.p),project(m.q)
            role='退弧' if m.arc else '侧向引出'
            rate(m,'retract_feed')
            side_of_exit=outer(m,role)
            if sign and side_of_exit!=sign:flag(m.line,role+'与抬刀不在毛坯同一外侧')
            if m.link or m.p[2]!=m.q[2] or (not m.arc and arc_mode and k!=1):
                flag(m.line,role+'存在额外连接或层高变化')
            if not arc_mode and p[1]!=q[1]:flag(m.line,'退出方向偏离根边轴')
            if sign*(q[0]-p[0])< -1.e-10:flag(m.line,role+'折返毛坯')
        for m in moves[first:tail]:
            rate(m,'feed')
            p,q=project(m.p),project(m.q)
            if m.p[2]!=m.q[2]:flag(m.line,'切削层间出现未归属轴向移动')
            if m.arc and not arc_mode:flag(m.line,'矢量退出前存在未归属弧')
            if min(p[2],q[2])>plan.level+entry.AXIAL_MARGIN+1.e-10:continue
            if (m.arc or m.link or abs(p[2]-plan.level)>rec['tolerance']
                    or abs(p[1]+r-plan.root_z)>rec['tolerance'] or p[1]!=q[1]):
                flag(m.line,'低位移动不是已核实的根边切削直线')
                continue
            if sign and sign*(q[0]-p[0])<=0:flag(m.line,'切削方向与离开端不符或发生折返')
            lo,hi=sorted((p[0],q[0]))
            lo,hi=max(lo,plan.span[0]),min(hi,plan.span[1])
            if hi>lo:covered.append((lo,hi,m.line))
    end=plan.span[0]
    for lo,hi,line in sorted(covered):
        if lo<end-1.e-9:flag(line,'根边发生重复切削')
        if lo>end:flag(line,'根边切削缺段')
        end=max(end,hi)
    if end<plan.span[1]:issues.append('实际切削不覆盖整条根边')
    return issues


def verify_folder(folder,mode):
    """Optional post-generation replay for a controller-owned isolated coupon."""
    import re
    from pathlib import Path
    import WorkbenchWebLead as lead
    folder=Path(folder).resolve()
    small={'current.json','stages.json','prepath.json','parameters.json','samples.json','cleanup/material.json',
           'original.cls','before_labels.cls','plan.json'}
    def read(name,digest):
        require(name in small or re.fullmatch(r'(?:original|cleanup|cut_ipw/[0-9]+)/(?:fine|comparison)\.json',name),
                '不支持读取该文件')
        path=folder/name
        require(path.resolve()==path and path.is_file() and path.stat().st_size<=8*1024*1024,
                '文件缺失或超出离线预算 '+name)
        raw=path.read_bytes()
        require(digest is None or hashlib.sha256(raw).hexdigest()==digest,'文件摘要不符 '+name)
        return raw
    info=json.loads(read('current.json',None))
    require(mode in lead.MODES and info['production_release'] is False and info['status']=='review'
            and not any(info[k] for k in ('held','pending','warnings','unresolved')),
            '未取得完整独立试算回执')
    state=_small(read,'stages.json',info['stages_sha256'])
    audit=_small(read,'parameters.json',info['parameters_sha256'])
    require(info['prepath_sha256']==state['prepath_sha256'] and info['operations']==state['operations']
            and all(ev['region']==lead._region(ev['name'],mode) for ev in state['auxiliary'][-2:]),
            '试算作用域未命中或原生参数与工序不一致')
    web.replay(state,read,audit)
    return tuple(state['operations'][-2:])
