"""Supplemental fixed-axis checks on a single ordered NX metric program.

Only retained flat cavity operations with a bound prepath record contribute
sweeps. A nominal cutter disk is not an IPW, a clearance certification, or
evidence that an operation removed material. Never pool different setups.
"""
import hashlib
import json
import math
import WorkbenchMeasure as measure
from collections import Counter

import WorkbenchIndexedEntry as indexed
from WorkbenchP4Motion import numbers, _geometry
from WorkbenchProcessLimits import MILL_ENTRY_MAX_DEG


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _finite(x):
    return type(x) in (float,int) and math.isfinite(x)


def bound_records(path, state, names, clsf_sha256):
    """Source the builder even before Regions.stamp attaches native_builder."""
    # P4.verify stamps the current stage before invoking motion.inspect. The
    # final stage may still identify the previous prefix during a live recut.
    phase=path.stem if path.stem in state else state.get('final_verification')
    _require(phase and state[phase]['clsf_sha256']==clsf_sha256, '整批刀位摘要不符')
    raw=(path.parent/'prepath.json').read_bytes()
    _require(hashlib.sha256(raw).hexdigest()==state['prepath_sha256'], '算前参数摘要不符')
    data=json.loads(raw)
    rows=[v['record'] for v in data['items']]
    _require(data['allowed'] is True and data['simulation_only'] is True
             and data['production_release'] is False and data['errors']==[]
             and state['production_release'] is False and names==state['operations']
             and [r['name'] for r in rows]==names, '算前状态或刀位顺序不符')
    return dict(zip(names,rows)),data.get('ncm_sha256',{})


def _blank(plan,bounds):
    """Use the actual blank, not the part AABB passed to the backing-plane check."""
    setup=plan['config']['setup_binding']
    body=setup['body']
    blank=setup['blank']
    box=blank['bounds']
    origin=setup['mcs_origin']
    _require(setup['contract']=='xc.nx_setup.v1' and plan['analysis']['units']=='mm'
             and body['tag']==plan['analysis']['body_tag']
             and body['bounds']==plan['analysis']['bounds']==list(bounds)
             and blank['kind']=='auto_block' and len(box)==len(bounds)==6 and len(origin)==3
             and all(map(_finite,(*box,*bounds,*origin))), '初始毛坯、部件或坐标未绑定')
    for i,k in enumerate('XYZ'):
        a,b=(blank['offsets'][s+k] for s in ('Negative','Positive'))
        _require(_finite(a) and _finite(b) and min(a,b)>=0 and bounds[i]<bounds[i+3]
                 and abs(bounds[i]-a-box[i])<=1.e-6 and abs(bounds[i+3]+b-box[i+3])<=1.e-6,
                 '初始毛坯边界与余量不一致')
    return box,origin


def _outside(frame,point,radius,box):
    tip,i,sign,radial=indexed._part_tip(frame,point)
    axial=sign*(tip[i]-box[i+3 if sign>0 else i])
    gap=math.hypot(*(max(0.,box[j]-tip[j],tip[j]-box[j+3]) for j in radial))
    return axial>indexed.AXIAL_MARGIN+1.e-10 or gap>radius+indexed.EDGE_MARGIN+1.e-10


def _covered(point,radius,prior):
    """An eroded prior capsule must contain the expanded tip, including its rim."""
    x,y,z=point
    for level,distance,r in reversed(prior):
        if (level<z-indexed.AXIAL_MARGIN and r>radius
                and distance(x,y)+radius+2*indexed.EDGE_MARGIN<r):
            return True
    # The existing multi-capsule subdivision is qualified only at these
    # radii. Unsupported diameters cannot contribute to its union.
    if radius not in (3.,4.,6.):
        return False
    return indexed.covers(x,y,z,(s for s in prior if s[2] in (3.,4.,6.)),radius)


def _ramp(p,q,arc,record,line,excess,*,in_stock=False):
    """Check a single descent. Never average a short steep link into a long ramp."""
    drop=p[2]-q[2]
    if arc:
        c,_,partial,times=arc
        sweep=partial+math.tau*(int(times or 1)-1)
        run=c[6]*sweep
        _require(c[6]>.00016, '螺旋半径低于刀位分辨率 '+line)
        # Independent rounding of two XY points, the center and radius.
        upper=(c[6]+.00005)*(sweep+2*math.asin(.00016/c[6]))
    else:
        run=math.dist(p[:2],q[:2])
        _require(run>math.sqrt(2)*.0001, '直线斜降横移低于刀位分辨率，直插待核 '+line)
        upper=run+math.sqrt(2)*.0001
    angle=math.degrees(math.atan2(drop,run))
    limit=record.get('ramp_max')
    if limit is not None:
        _require(_finite(limit) and 0<limit<=90 and angle<=limit,
                 '实测下降角 %.6g° 超过刀具上限或上限无效 '%angle+line)
    setting=record.get('ramp_deg')
    _require(_finite(setting) and 0<setting<90 and (limit is None or setting<=limit),
             '工序坡角缺失或超出刀具上限 '+line)
    driver=record.get('closed_helix_setting' if arc else 'closed_ramp_setting')
    _require(driver is None or measure.same(setting,driver,'deg'), '坡角设置与工序回读冲突 '+line)
    # Use the tighter slope inside the blank envelope, even when replaying
    # an older operation. Preserve settings and tool checks in clear air.
    bound=min(setting,MILL_ENTRY_MAX_DEG) if in_stock else setting
    # Shared Z endpoints cancel. Any contiguous chain of short line segments
    # has only two independent rounded end heights, not two per segment.
    excess=max(0.,excess+drop-upper*math.tan(math.radians(bound)))
    _require(excess<=.00010001,
             '实测%s下降超出本工序 %g° 限值，末段 %.6g° %s'%('螺旋' if arc else '直线',bound,angle,line))
    return angle,math.hypot(drop,run),excess


def _arc(text,p,q,d):
    _,sep,n=text.partition(',TIMES,')
    _require(not sep or n.isdecimal() and 0<int(n)<=10000, '圆弧圈数无效')
    arc=indexed.arc_data(text,p,q)
    c=arc[0]
    _require(len(c)==7 or len(c)==11 and abs(c[9]-d)<.0001 and c[10]==0., '圆弧刀具不符')
    return arc


def _tile_covered(x,y,hx,hy,segments):
    """Conservative rectangle proof. One eroded capsule must cover each whole tile."""
    stack=[(x,y,hx,hy,segments)]
    # A budget or unresolved sliver is not evidence of an opening.
    for _ in range(8192):
        if not stack:
            return True
        x,y,hx,hy,candidates=stack.pop()
        diagonal=math.hypot(hx,hy)
        near=[]
        for distance,r in candidates:
            d=distance(x,y)
            if d>=r+diagonal:
                continue
            if d+diagonal<r or all(distance(x+u,y+v)<r for u in (-hx,hx) for v in (-hy,hy)):
                break
            near.append((distance,r))
        else:
            if not near or max(hx,hy)<.004:
                return False
            if hx>=hy:
                stack.extend((x+dx,y,hx/2,hy,near) for dx in (-hx/2,hx/2))
            else:
                stack.extend((x,y+dy,hx,hy/2,near) for dy in (-hy/2,hy/2))
    return False


def _column(frame,point,radius,box,old,swept):
    """Bound an entire approach in ONE earlier orthogonal tool frame.

    Signed permutation only. Enclose the expanded flat disk and its travel to
    the original blank exterior in a box. Map that box back to the earlier
    MSYS. Every tile in its rectangle must have a deeper cut, with enough
    exposed flute to the blank top (checked by remember). Never mix frames.
    """
    tip,i,sign,_=indexed._part_tip(frame,point)
    _,j,_,_=indexed._part_tip(old,(0.,0.,0.))
    if i==j or frame[:3]!=old[:3] or radius not in (3.,4.,6.):
        return False
    spans=[[p-radius-indexed.EDGE_MARGIN,p+radius+indexed.EDGE_MARGIN] for p in tip]
    spans[i]=sorted((tip[i]-sign*indexed.AXIAL_MARGIN,box[i+3 if sign>0 else i]))
    center=[(a+b)/2-old[k] for k,(a,b) in enumerate(spans)]
    half=[(b-a)/2 for a,b in spans]
    basis=[]
    for k in range(3):
        unit=indexed._part_tip((0.,0.,0.)+tuple(old[3:]),[int(m==k) for m in range(3)])[0]
        basis.append(unit)
    x,y,z=[sum(a*b for a,b in zip(center,v)) for v in basis]
    hx,hy,hz=[sum(a*abs(b) for a,b in zip(half,v)) for v in basis]
    below=[(dist,r-indexed.EDGE_MARGIN) for level,dist,r in swept
           if r in (3.,4.,6.) and level<z-hz-indexed.AXIAL_MARGIN]
    return _tile_covered(x,y,hx,hy,below)


def _station(job,axis,guard):
    """Only the native guard, station and support together identify a fixture."""
    rows=[v for v in job.get('fixtures',[]) if tuple(v['axis'])==tuple(axis) and v['guard_tag']==guard]
    if len(rows)!=1:
        return None
    item,=rows
    station=item.get('station')
    support=tuple(item.get('support',()))
    if (type(station) is int and station>0 and type(item['guard_tag']) is int
            and sorted(map(abs,support))==[0.,0.,1.]):
        return station,guard,support


def _axis_distance(x,y,p,q,arc,lo=0.,hi=1.):
    """Nearest centreline point within the finite flute's parameter interval."""
    if not arc:
        def at(t):
            return tuple(p[k]+t*(q[k]-p[k]) for k in (0,1))
        return indexed.distance(at(lo),at(hi))(x,y)
    c,start,sweep,times=arc
    total=sweep+math.tau*(int(times or 1)-1)
    first=start-c[5]*total*lo
    span=total*(hi-lo)
    theta=math.atan2(y-c[1],x-c[0])
    if (c[5]*(first-theta))%math.tau<=span:
        return abs(math.hypot(x-c[0],y-c[1])-c[6])
    return min(math.hypot(x-c[0]-c[6]*math.cos(t),y-c[1]-c[6]*math.sin(t))
               for t in (first,first-c[5]*span))


def _reach(frame,point,radius,box,old,record,moves):
    """Diagnostic only. A reached point cannot prove the whole approach disk.

    Test the finite nominal flute over earlier fed lines and directed arcs.
    Measure the largest radial reach independently of the deepest horizontal
    layer at that XY. No holder or material contact is inferred.
    """
    tip,i,_,_=indexed._part_tip(frame,point)
    _,j,sign,_=indexed._part_tip(old,(0.,0.,0.))
    if i==j or frame[:3]!=old[:3]:
        return None
    projected=[]
    for k in (0,1,2):
        unit=indexed._part_tip((0.,0.,0.)+tuple(old[3:]),[int(m==k) for m in range(3)])[0]
        projected.append(sum((v-o)*a for v,o,a in zip(tip,old[:3],unit)))
    x,y,z=projected
    best=None
    lowest=None
    for line,p,q,arc in moves:
        dz=q[2]-p[2]
        if dz:
            a,b=sorted(((z-record['fl']-p[2])/dz,(z-p[2])/dz))
            lo,hi=max(0.,a),min(1.,b)
            if lo>hi:
                continue
        elif p[2]<=z<=p[2]+record['fl']:
            lo,hi=0.,1.
        else:
            continue
        gap=record['d']/2-_axis_distance(x,y,p,q,arc,lo,hi)
        if best is None or gap>best[0]:
            best=(gap,line)
        if not dz and gap>indexed.EDGE_MARGIN and (lowest is None or p[2]<lowest):
            lowest=p[2]
    if best is None:
        return None
    # How far does even the deepest centre-reaching pass extend past the
    # clipped disk along its OWN axis? No reduced reserve or clearance credit.
    lower=sign*(box[j if sign>0 else j+3]-old[j])
    reserve=None if lowest is None else max(lower,z-radius-indexed.EDGE_MARGIN)-lowest
    return best[0],best[1],reserve


def _reach_notes(corner,points,box,sources):
    result=[]
    for line,point in points:
        readings=[]
        for old,record,moves in sources:
            found=_reach(corner.frame,point,corner.radius,box,old,record,moves)
            if found is None:
                continue
            overlap,prior_line,reserve=found
            text='%s %s，R−刀心距 %.6g mm'%(record['name'],prior_line,overlap)
            if reserve is not None:
                text+='，等高层对毛坯内刀底的轴向覆盖差 %.6g mm'%reserve
            readings.append(text)
        if readings:
            result.append(line+' 前序刃长范围内对终点中心的名义覆盖（不作全刀底净空依据）'+'、'.join(readings)+'。')
    return result


class _Shoulder:
    """Rectangular side wall and its straight common edge with a downward plane."""
    def __init__(self,analysis,job,step,frame,rec):
        import WorkbenchWeb as web
        axis=tuple(step['axis'])
        root,=[v for v in job['web']['roots'] if tuple(v['axis'])==axis]
        face,=[v for v in analysis['faces'] if v['tag']==root['tag']]
        _require(root in web.shoulders(analysis) and web.END.get(axis)==step['name']
                 and step['face_tags']==[face['tag']] and _station(job,axis,step['guard_tag'])
                 and all(_finite(rec.get(k)) and rec[k]==0 for k in ('allowance','wall_stock','floor_stock')),
                 '台肩根边、壁面、装夹或零留量未核实')
        ledge,=[v for v in analysis['faces'] if v['tag']==root['floor']]
        self.ledge=ledge['bounds']
        _require(len(self.ledge)==6 and all(map(_finite,self.ledge))
                 and all(self.ledge[k]<=self.ledge[k+3] for k in range(3))
                 and abs(self.ledge[2]-self.ledge[5])<web.EPS
                 and all(abs(v[2]-self.ledge[2])<web.EPS and
                         all(self.ledge[k]-web.EPS<=v[k]<=self.ledge[k+3]+web.EPS for k in (0,1))
                         for v in root['vertices']), '台肩底面与公共边不符')
        self.frame=frame
        self.axis=axis
        self.station=_station(job,axis,step['guard_tag'])
        self.radius=rec['d']/2
        self.feed=rec['feed']
        self.box=b=face['bounds']
        _,self.i,self.sign,_=indexed._part_tip(frame,(0.,0.,0.))
        i=self.i
        self.j=j=1-i
        _require(i in (0,1) and axis[i]==self.sign and all(map(_finite,b))
                 and abs(b[i]-b[i+3])<web.EPS and b[j]<b[j+3] and b[2]<b[5],
                 '台肩壁面坐标不符')
        # A plane bounding box alone says nothing about holes or trimmed corners.
        edges=[v for v in analysis['edges'] if face['tag'] in v['face_tags']]
        _require(len(edges)==len(face['edge_tags'])==4 and
                 {v['tag'] for v in edges}==set(face['edge_tags']) and root['edge'] in face['edge_tags'],
                 '台肩边界不完整')
        sides=set()
        for edge in edges:
            _require(edge['linear'] is True and edge['body_tag']==analysis['body_tag']
                     and len(edge['vertices'])==2, '台肩边界非同体直边')
            a,c=edge['vertices']
            for pt in (a,c):
                _require(len(pt)==3 and all(map(_finite,pt)) and abs(pt[i]-b[i])<web.EPS and
                         all(min(abs(pt[k]-b[k+t]) for t in (0,3))<web.EPS for k in (j,2)),
                         '台肩壁面角点未核实')
            side,=[(k,t) for k in (j,2) for t in (0,3)
                   if max(abs(p[k]-b[k+t]) for p in (a,c))<web.EPS]
            if edge['tag']==root['edge']:
                _require(side==(2,3), '台肩公共边未位于壁顶')
            sides.add(side)
        _require(len(sides)==4, '台肩壁面未闭合')
        self.intervals=[]
        self.contact=[]
        self.moves=[]
        self.connectors=set()
        self.first=None

    def drop(self,q,line):
        tip=indexed._part_tip(self.frame,q)[0]
        b=self.box
        gap=self.sign*(tip[self.i]-b[self.i])
        dist=math.hypot(*(max(0.,b[k]-tip[k],tip[k]-b[k+3]) for k in (self.j,2)))
        if gap<=indexed.AXIAL_MARGIN+1.e-10 and dist<=self.radius+indexed.EDGE_MARGIN+1.e-10:
            self.contact.append((line,q))
            return True
        return False

    def root_line(self,p,q,feed):
        # The cut evidence is restricted to actual straight root feeds.
        if not _finite(feed) or abs(feed-self.feed)>.000051:
            return None
        a,c=(indexed._part_tip(self.frame,v)[0] for v in (p,q))
        if all(abs(v[self.i]-self.box[self.i])<=.0001 and
               abs(v[2]+self.radius-self.box[5])<=.0001 for v in (a,c)):
            return a[self.j],c[self.j]
        return None

    def cut(self,p,q,feed):
        pair=self.root_line(p,q,feed)
        if pair:
            self.intervals.append(sorted(pair))

    def finish(self):
        end=self.box[self.j]
        for a,b in sorted(self.intervals):
            if a>end+1.e-9:
                break
            end=max(end,b)
        _require(end>=self.box[self.j+3]-1.e-9, '台肩公共根边缺连续全长相切进给，补角待核')


def _extent(frame,move):
    """Part-coordinate box bounding a directed line, arc, or full helix.

    The two local transverse axes are signed permutations. Arc endpoints
    may have been rounded separately, so include both the reported and
    radius-reconstructed endpoints in addition to every crossed extremum.
    """
    _,p,q,arc,_,_=move
    points=[p,q]
    if arc:
        c,a,sweep,times=arc
        total=sweep+math.tau*(int(times or 1)-1)
        angles=[a,a-c[5]*sweep]
        for theta in (0.,math.pi/2,math.pi,3*math.pi/2):
            if (c[5]*(a-theta))%math.tau<=total+1.e-12:
                angles.append(theta)
        points.extend((c[0]+c[6]*math.cos(t),c[1]+c[6]*math.sin(t),p[2]) for t in angles)
    tips=[indexed._part_tip(frame,v)[0] for v in points]
    return [fn(axis) for fn in (min,max) for axis in zip(*tips)]


def _disk_gap(path,box,j,radius):
    """Lower bound on rim clearance in the plane transverse to the tool."""
    return math.hypot(*(max(0.,box[k]-path[k+3],path[k]-box[k+3]) for k in (j,2)))-radius


def _limits(corner,box):
    """Open side alternatives along the root direction, in local coordinates."""
    j=corner.j
    index,=[i for i in (0,1) if corner.frame[3+3*j+i]]
    direction=corner.frame[3+3*j+index]
    lo,hi=sorted(direction*(box[j+k]-corner.frame[j]) for k in (0,3))
    reserve=corner.radius+indexed.EDGE_MARGIN
    return 'UV'[index],lo-reserve,hi+reserve


def _mount(corner,plan,state,tool):
    """Bind the actual fixture to one operation and its finite backing plate."""
    from WorkbenchP4Recheck import backing_box
    job=state['multiside']
    rows=job['fixtures']
    station,guard,support=corner.station
    seen=set()
    groups={}
    for item in rows:
        axis=tuple(item['axis'])
        match=_station(job,axis,item['guard_tag'])
        _require(axis not in seen and match and match[1]>0 and
                 all(map(_finite,(*axis,*match[2]))) and len(axis)==3
                 and sorted(map(abs,axis))==[0.,0.,1.] and
                 groups.setdefault(match[0],match[1:])==match[1:], '同工位支承、刀轴或底板混用')
        seen.add(axis)
    # Multiside writes job.origin only *after* the initial cleanup motion
    # check. The setup binding already exists at generation time.
    origin=plan['config']['setup_binding']['mcs_origin']
    _require(len(groups)==len({v[0] for v in groups.values()}) and
             [list(f['axis']) for f in rows]==[list(v) for v in job['axes']]
             and math.dist(corner.frame[:3],origin)<.00011
             and (job.get('origin')==list(origin) or 'origin' not in job and not state.get('final_verification'))
             and sum(a*b for a,b in zip(corner.axis,support,strict=True))>=0,
             '工位顺序、原点、支承或防护实体不一致')
    bounds=plan['analysis']['bounds']
    lo,size=backing_box(bounds,support)
    hi=[v+d for v,d in zip(lo,size)]
    j=next(k for k,v in enumerate(support) if v)
    sign=support[j]
    datum=hi[j] if sign>0 else lo[j]
    offset=state['fixture']['gap_mm']
    _require(state['fixture']['model']=='virtual_test_plate' and _finite(offset)
             and abs(sign*(bounds[j if sign>0 else j+3]-datum)-offset)<1.e-6,
             '支承与原生底板间隔不一致')
    assembly=tool['assembly']
    sections=assembly['holder']['sections']
    shank=assembly['straight_shank_diameter_mm']
    _require(assembly['native_verified'] is True and assembly['builder_readback_matches'] is True
             and sections and 'shank' in assembly and assembly['shank'] is None and _finite(shank)
             and shank==tool['parameters']['TlShankDiaBuilder']>0,
             '台肩刀具总成或直柄未证实')
    radii=[]
    length=tool['parameters']['TlFluteLnBuilder']
    for item in sections:
        a,b,h=(item[k] for k in ('lower_diameter_mm','upper_diameter_mm','length_mm'))
        _require(all(_finite(x) and x>0 for x in (a,b,h)), '台肩刀柄分段尺寸无效')
        radii.append((length,max(a,b)/2))
        length+=h

    def margins(path):
        # Lower bounds even on directed arcs. The side of the plate is
        # finite, so a holder section entirely beyond it also has a gap.
        height=sign*(path[j if sign>0 else j+3]-datum)
        if corner.i==j:
            return height,height,height+radii[0][0]
        i=corner.i
        beyond=path[i]-hi[i] if corner.sign>0 else lo[i]-path[i+3]
        edge=max(beyond,height-max(corner.radius,shank/2))
        holder=min(max(beyond+reach,height-radius) for reach,radius in radii)
        return height,edge,holder
    return station,guard,margins


def _connections(corner,record,box,controls,spans,context,paths):
    """Review all setup transfers, short links and both sides of every lift."""
    import WorkbenchNcm as ncm
    plan,state,tool=context
    station,guard,margins=_mount(corner,plan,state,tool)
    moves=corner.moves
    notes=[]
    issues=[]
    i,sign=corner.i,corner.sign
    top=sign*(box[i+3 if sign>0 else i]-corner.frame[i])
    tol=record['tolerance']
    _require(all(_finite(v) and v>0 for v in (record['in_tolerance'],record['out_tolerance'],tol))
             and max(record['in_tolerance'],record['out_tolerance'])<=tol, '工序内外公差缺失或超限')
    plane=None
    if controls is not None:
        try:
            cfg=plan['config']
            # P4 creates the plane from the part plus the larger configured
            # top/side offset. Also verify the actual auto-block separately.
            side,above=cfg['stock_side'],cfg['stock_top']
            _require(_finite(side) and _finite(above) and min(side,above)>=0, '安全面毛坯偏移不符')
            bounds=plan['analysis']['bounds']
            nominal=sign*(bounds[i+3 if sign>0 else i]-corner.frame[i])+max(side,above)
            plane=ncm.shoulder_plane(controls,corner.frame,corner.axis,nominal,cfg['clearance'])
            _require(plane>top+indexed.AXIAL_MARGIN and plane>=top+cfg['clearance']-1.e-6,
                     '定向安全面未满足实际毛坯净空')
        except (KeyError,TypeError,ValueError) as exc:
            issues.append('定向安全面待核 '+str(exc))
    start,point,rapid=corner.first
    if not rapid:
        issues.append(start+' 起始定位类型待核')
    def on_plane(p):
        # CLSF has four place metric coordinates. Never enlarge that
        # allowance when a looser machining tolerance is programmed.
        return plane is None or abs(p[2]-plane)<=min(.00005,tol)+1.e-10
    if not on_plane(point) or not on_plane(moves[-1][2]):
        issues.append(start+' 或 '+moves[-1][0]+' 起止刀位偏离本装夹安全面')
    for first,_,_ in spans:
        if not on_plane(moves[first][1]):
            issues.append(moves[first][0]+' 接近前未回安全面')
    minimum=[math.inf]*3
    shortest=(math.inf,'','')
    at=[]
    for k,(move,path) in enumerate(zip(moves,paths,strict=True)):
        line,p,q,arc,feed,_=move
        margin=margins(path)
        minimum=[min(a,b) for a,b in zip(minimum,margin)]
        if min(margin[1:])<=max(.001,tol):
            issues.append(line+' 刀具或刀柄外缘到底板净空待核')
        if not arc:
            distance=math.dist(p,q)
            shortest=min(shortest,(distance,moves[k-1][0] if k else start,line))
            if distance<=math.sqrt(3)*.0001:
                issues.append(line+' 连接过短，方向或移动量低于刀位分辨率')
        if not feed and (not on_plane(p) or not on_plane(q)):
            issues.append(line+' 快移跨越本装夹安全面')
        if not arc and p[:2]==q[:2] and p[2]<q[2]:
            # Two consecutive raises must return to the active plane
            # before the first lateral leg, even for a very short link.
            if k+1==len(moves) or moves[k+1][2][:2]!=q[:2] or moves[k+1][3]:
                if not on_plane(q):
                    issues.append(line+' 抬刀后转移前未回安全面')
            if k and p[2]<=top+indexed.AXIAL_MARGIN and moves[k-1][1][:2]!=p[:2]:
                at.append('%s→%s→%s'%(moves[k-1][0],line,moves[k+1][0] if k+1<len(moves) else '末端'))
        if line in corner.connectors:
            try:
                ncm._rate(move,record,'step_feed')
            except ValueError as exc:
                issues.append(str(exc))
            notes.append('%s 连接标记，端点距 %.6g mm'%(line,math.dist(p,q)))
    notes.append('工位 %d 底板 %d，全路径 %d 段，刀心、刀具和刀柄至支承的名义下界 %.6g、%.6g、%.6g mm'%(
                 station,guard,len(moves),*minimum))
    if math.isfinite(shortest[0]):
        notes.append('最短直线 %s→%s，%.7g mm'%(shortest[1],shortest[2],shortest[0]))
    if plane is not None:
        notes.append('定向安全面 W%.6g'%plane)
    if at:
        notes.append('首次抬刀前后 '+'、'.join(at))
    return notes,issues


def _side_review(corner,record,box,controls,spans,context,*,straight=None):
    """Keep wall-contact motion separate from programmed cutting at the root.

    A whole box outside the original stock proves a side lead. This review
    never extrapolates the IPW of a stationary drop to an arc or withdrawal.
    """
    import WorkbenchNcm as ncm
    moves=corner.moves
    b,i,j,sign,r=corner.box,corner.i,corner.j,corner.sign,corner.radius
    axis,lo,hi=_limits(corner,box)
    level=sign*(b[i]-corner.frame[i])
    top=sign*(box[i+3 if sign>0 else i]-corner.frame[i])
    notes=['壁面 W%g，D%g，侧向整刀底在初始毛坯外的充分条件 %s<%g 或 %s>%g'%(
           level,2*r,axis,lo,axis,hi)]
    issues=[]
    material=[]
    leads=set()
    tails=set()
    lifts=set()
    extensions=set()
    if straight is not None:
        extensions,lifts=straight
        notes.append('整刀底在初始毛坯外轴降与抬刀，根边直线切入与切出已核实 %d 组'%len(lifts))
    elif controls is not None:
        for _,start,last in spans:
            if start is not None:
                leads.update(range(start,last+1))
        try:
            exits=ncm.shoulder_exits(controls,record,moves,spans)
            for arc,up in exits:
                tails.update(range(arc,up))
                lifts.add(up)
                if moves[up+1][2][2]<=top+indexed.AXIAL_MARGIN+1.e-10:
                    issues.append(moves[up+1][0]+' 离开后未高于毛坯净空面')
            notes.append('退弧与两段抬刀已核对进给和生效设置 %d 组'%len(exits))
        except (ValueError,KeyError,TypeError,ArithmeticError,IndexError) as exc:
            issues.append('退刀设置待核 '+str(exc))
    paths=[_extent(corner.frame,move) for move in moves]
    try:
        detail,problems=_connections(corner,record,box,controls,spans,context,paths)
        notes.extend(detail)
        issues.extend(problems)
    except (ValueError,KeyError,TypeError,ArithmeticError,IndexError,AttributeError) as exc:
        issues.append('台肩全路径与装夹待核 '+str(exc))
    uncertain=[]
    passes=[]
    for k,(move,path) in enumerate(zip(moves,paths,strict=True)):
        line,p,q,arc,feed,source=move
        gap=min(p[2],q[2])-level
        rim=_disk_gap(path,b,j,r)
        stock=_disk_gap(path,box,j,r)
        if rim<=indexed.EDGE_MARGIN+1.e-10 and gap< -1.e-9:
            issues.append(line+' 刀底越过目标壁面')
        # Check the side of the tool against the adjoining downward plane.
        # Its projected box is conservative for a trimmed ledge.
        floor=corner.ledge
        if (min(p[2],q[2])<=sign*(floor[i+3 if sign>0 else i]-corner.frame[i])+1.e-10
                and path[j+3]+r>=floor[j] and path[j]-r<=floor[j+3]
                and path[5]+r>floor[2]+1.e-9 and path[2]-r<=floor[5]):
            issues.append(line+' 刀具外缘超出台肩底面，刮碰待核')
        if stock<=indexed.EDGE_MARGIN+1.e-10 and min(p[2],q[2])+record['fl']<=top+indexed.AXIAL_MARGIN+1.e-10:
            issues.append(line+' 刃长无法覆盖至初始毛坯顶面')
        if gap>indexed.AXIAL_MARGIN+1.e-10:
            continue
        vertical=not arc and p[:2]==q[:2]
        dropping=vertical and p[2]>q[2]
        lifting=vertical and p[2]<q[2]
        role=('轴降' if dropping else '抬刀' if lifting else '开区引入' if k in leads
              else '退弧或引出' if k in tails else None)
        if not role:
            # A feed value does not identify a cut. Only a straight root
            # feed already demonstrated by the geometry is unambiguous on
            # the target wall. Other low links need separate attribution.
            if rim<=indexed.EDGE_MARGIN+1.e-10 and p[2]==q[2]:
                # These two end pieces stay outside the full-length root
                # span and never swing beyond the ledge. The
                # separate NCM/feed proof includes both axial endpoints.
                if k in extensions:
                    continue
                pair=corner.root_line(p,q,feed) if not arc and line not in corner.connectors else None
                if not pair or abs(pair[1]-pair[0])<=.00016:
                    uncertain.append(line)
                else:
                    lo=max(min(pair),b[j])
                    hi=min(max(pair),b[j+3])
                    if hi>lo:
                        passes.append((lo,hi,line))
            if line in corner.connectors and rim<=indexed.EDGE_MARGIN+1.e-10:
                issues.append(line+' 短连接触及目标壁面净空带')
            continue
        if dropping or lifting:
            tip=indexed._part_tip(corner.frame,q if dropping else p)[0]
            speed='%g mm/min'%feed if feed else '快移'
            notes.append('%s %s 零件刀心 [%g,%g,%g]，轴向距壁 %.6g mm，%s（%s），壁面投影刀缘间隔 %.6g mm'%(
                         line,role,*tip,gap,speed,source or '无进给',rim))
        if rim<=indexed.EDGE_MARGIN+1.e-10:
            issues.append(line+' '+role+' 触及目标壁面净空带')
        elif _disk_gap(path,floor,j,r)<=indexed.EDGE_MARGIN+1.e-10:
            issues.append(line+' '+role+' 触及相邻底面净空带')
        elif not dropping and stock<=indexed.EDGE_MARGIN+1.e-10:
            material.append((line+' '+role,path))
        if lifting and controls is not None and k not in lifts:
            issues.append(line+' 低位抬刀未匹配退刀组')
    if uncertain:
        issues.append('等高贴壁段缺独立切削或连接依据，共 %d 段，%s'%(
                      len(uncertain),'、'.join(uncertain[:6])))
    end=-math.inf
    for lo,hi,line in sorted(passes):
        if lo<end-1.e-9:
            issues.append(line+' 台肩根边重复覆盖或折返，切削依据待核')
            break
        end=hi
    return '。'.join(notes)+'。',issues,material


def _through_swept(frame,q,radius,box,prior):
    """Only a full-depth D8 swept footprint can corroborate an empty D6 column."""
    tip,i,sign,_=indexed._part_tip(frame,q)
    if i!=2 or sign!=1 or radius!=3. or abs(tip[2]-box[2])>1.e-8:
        return False
    # Bounding square is stronger than the expanded disk. Use only already
    # verified sweeps that reach the original bottom with full flute exposure.
    h=radius+indexed.EDGE_MARGIN
    capsules=[(distance,r-indexed.EDGE_MARGIN) for level,distance,r in prior
              if r==4. and level+frame[2]<=box[2] and distance(*q[:2])<r+h*1.415]
    return bool(capsules) and _tile_covered(*q[:2],h,h,capsules)


def _through_gap(folder,state,step,frame,q,radius,box,prior,clsf_sha256):
    """No axial floor here. Require a native closed IPW AND a prior complete sweep."""
    from WorkbenchCutWitness import _triangles
    from WorkbenchRecut import require_recut_input
    if not _through_swept(frame,q,radius,box,prior):
        return None
    old=state['auxiliary'][0]
    stage=state['original']
    root=folder/'original'
    event=json.loads((root/'material.json').read_bytes())
    op,=event['operations']
    source=(folder/'original.cls').read_bytes()
    full=(folder/'cleanup.cls').read_bytes()
    scans=[json.loads((root/file).read_bytes()) for file in ('comparison.json','fine.json')]
    scan=scans[0]
    mesh=stage['mesh']
    plan=json.loads((folder/'plan.json').read_bytes())
    first=stage['motion']['operations']['SRC_FRONT']
    _require(event['mesh']==mesh and event['part_tag']==plan['analysis']['part_tag']
             and first['clear'] is True and first['plate_clearance_mm']>indexed.AXIAL_MARGIN
             and [v['offset_mm'] for v in scans]==[.18,.06]
             and type(scan['sample_count']) is int and scan['sample_count']==scans[1]['sample_count']>0
             and all(type(v[k]) is int and v[k]==0 for v in scans
                     for k in ('missing','boundary_or_nonmanifold_edges')),
             '切穿复核缺绑定工件、支承或双档材料依据')
    _require(state['original_operations']==['SRC_FRONT'] and stage['operations']==1
             and old['name']==op['name']=='SRC_FRONT' and op['tag']==old['gouge']['tag']
             and op['status']=='GENERATED' and old['retained'] is True
             and tuple(step['axis'])==tuple(old['axis'])==(0,0,1) and step['guard_tag']==old['guard_tag']>0
             and state['fixture']['gap_mm']>indexed.AXIAL_MARGIN
             and hashlib.sha256(full).hexdigest()==clsf_sha256 and full.startswith(source)
             and hashlib.sha256(source).hexdigest()==stage['clsf_sha256']
             and source.rstrip().endswith(b'END-OF-PATH') and source.count(b'TOOL PATH/')==1
             and event['status']==stage['status']=='MESH_GENERATED' and event['checkpoint_removed'] is True
             and 0<event['profile']['ipw']['chordal_tolerance_mm']<=.0008
             and stage['residual']==scan and mesh['file_sha256']==scans[1]['mesh_sha256']==scan['mesh_sha256']
             and 0<mesh['triangles']==scan['triangles']==scans[1]['triangles']<=3000000,
             '首轮切穿证据不符')
    require_recut_input(stage,[old],scans,'首轮材料或刀路检查异常')
    x,y,_=indexed._part_tip(frame,q)[0]
    gap=math.inf
    for tri in _triangles(root/'final_ipw.json',scan):
        _require(len(tri)==3 and all(len(v)==3 and all(map(_finite,v)) for v in tri),'首轮材料三角片不完整')
        a,b,c=zip(*tri)
        _require(all(box[i]-.003<=min(col)<=max(col)<=box[i+3]+.003 for i,col in enumerate((a,b,c))),
                 '首轮材料超出本次毛坯范围')
        gap=min(gap,math.hypot(max(0.,min(a)-x,x-max(a)),max(0.,min(b)-y,y-max(b)))-radius)
    return gap if math.isfinite(gap) and gap>indexed.EDGE_MARGIN+.003 else None


def _trace(lines,frame,record,box,prior,*,corner=None,earlier=(),web_entry=False,tracked=None,through=None):
    """Publish no sweeps from a failed or unresolved operation."""
    d,fl=record['d'],record['fl']
    radius=d/2
    _,i,sign,_=indexed._part_tip(frame,(0.,0.,0.))
    top=sign*(box[i+3 if sign>0 else i]-frame[i])
    allowed=[record[k] for k in ('approach_feed','engage_feed','feed','step_feed',
                                 'retract_feed','departure_feed','traverse_feed')
             if _finite(record.get(k)) and record[k]>0 and k+'_raw' not in record]
    counts=Counter()
    pending=[]
    minutes=peak=excess=0.
    swept=list(prior)
    p=feed=arc=feed_line=None
    rapid=metric=fed_move=connector=False

    def approach(q,line):
        if corner and corner.drop(q,line):
            counts['wall']+=1
        elif _outside(frame,q,radius,box):
            counts['outside']+=1
        elif _covered(q,radius,swept):
            counts['prior']+=1
        elif through and through(q,line):
            counts['input']+=1
        elif corner and any(_column(frame,q,radius,box,old,rows) for old,rows in earlier):
            counts['column']+=1
        else:
            counts['unknown']+=1
            pending.append((line,q))

    def remember(a,b):
        # Bound the whole column to the original top by the observed flute.
        if a[2]+fl>top+indexed.AXIAL_MARGIN:
            swept.append((a[2],indexed.distance(a,b),radius))

    _require(lines and lines[-1]=='END-OF-PATH' and lines.count('END-OF-PATH')==1, '缺完整工序终点')
    for number,raw in enumerate(lines,2):
        key,_,v=raw.partition('/')
        line='L%d'%number
        if key=='PAINT':
            if v.startswith('COLOR,'):
                # An observed step label can raise a question, never grant
                # cutting credit or exempt unlabelled links.
                connector=v=='COLOR,36'
            continue
        _require(arc is None or key=='GOTO', '圆弧终点中断 '+line)
        _require(not rapid or key=='GOTO', '快移终点中断 '+line)
        if key=='RAPID':
            _require(raw=='RAPID','快移指令不完整 '+line)
            rapid=True
            feed=None
        elif key=='FEDRAT':
            tokens=v.split(',')
            if tokens[:-1]==['MMPM']:
                metric=True
            _require(metric and tokens[:-1] in ([],['MMPM']), '进给单位未证实 '+line)
            feed=float(tokens[-1])
            feed_line=line
            _require(math.isfinite(feed) and feed>0 and any(abs(feed-f)<.000051 for f in allowed),
                     '进给不在本工序回读值内 '+line)
            if record.get('feed_max') is not None:
                _require(_finite(record['feed_max']) and feed<=record['feed_max'], '超过机床进给限值 '+line)
        elif key=='CIRCLE':
            _require(p and feed, '圆弧起点或进给不明 '+line)
            arc=v
        elif key=='GOTO':
            point=numbers(v)
            _require((len(point)==3 and p is not None or point[3:]==[0.,0.,1.])
                     and (rapid or feed), '刀轴、快移或进给未证实 '+line)
            q=point[:3]
            if p is None:
                _require(_outside(frame,q,radius,box), '首刀位净空待核 '+line)
                if corner:
                    corner.first=(line,q,rapid)
            else:
                circle=_arc(arc,p,q,d) if arc is not None else None
                vertical=not circle and p[:2]==q[:2]
                drop=p[2]-q[2]
                if record.get('kind')=='micro' and feed and feed>max(
                        record['engage_feed'],record['departure_feed'],record['feed'],record['step_feed'])+.000051:
                    # Never grant cutting credit from PAINT/COLOR. XY travel must be
                    # above raw stock. The low end of each Z move must be clear over
                    # the *entire* cutter disk, using only earlier verified paths.
                    lower=q if drop>0 else p
                    _require(not circle and (lower[2]>top+indexed.AXIAL_MARGIN or
                             (vertical and _covered(lower,radius,prior))),
                             '微刀高速连接缺少完整刀底净空 '+line)
                if corner:
                    corner.moves.append((line,p,q,circle,feed,feed_line if feed else None))
                    if connector:
                        corner.connectors.add(line)
                if feed and (circle or p!=q):
                    fed_move=True
                    if tracked is not None:
                        tracked.append((line,p,q,circle))
                if vertical or drop<=0 or rapid:
                    excess=0.
                if web_entry and drop>0 and not rapid:
                    roles=('approach_feed','engage_feed') if vertical else ('engage_feed',)
                    _require(any(_finite(record.get(k)) and k+'_raw' not in record
                                 and abs(feed-record[k])<.000051 for k in roles),
                             '接近或切入进给与生效值不符 '+line)
                if rapid and not vertical:
                    _require(min(p[2],q[2])>top+indexed.AXIAL_MARGIN, '低位横向或斜向快移未验证 '+line)
                elif drop>0 and vertical:
                    approach(q,line)
                elif drop>0:
                    angle,length,excess=_ramp(p,q,circle,record,line,excess,
                                              in_stock=q[2]<=top+indexed.AXIAL_MARGIN)
                    counts['helix' if circle else 'linear']+=1
                    peak=max(peak,angle)
                    minutes+=length/feed
                elif drop==0 and feed and not vertical:
                    if not circle:
                        if corner:
                            corner.cut(p,q,feed)
                        remember(p,q)
                    else:
                        # No chord through the interior of an uncut circle.
                        c,a,sweep,_=circle
                        count=math.ceil(sweep/(math.pi/12))
                        for j in range(1,count):
                            t=a-c[5]*sweep*j/count
                            tip=(c[0]+c[6]*math.cos(t),c[1]+c[6]*math.sin(t),q[2])
                            remember(tip,tip)
            p,arc,rapid=q,None,False
        elif key not in ('MSYS','TLDATA','LOAD','$$ centerline data','END-OF-PATH',''):
            raise ValueError('进退刀含未支持指令 '+key)
    _require(fed_move, '未核实非空进给运动')
    _require(p and _outside(frame,p,radius,box) and not rapid and arc is None, '退刀终点净空待核')
    if corner:
        corner.finish()
    if not pending and not counts['wall']:
        prior.extend(swept[len(prior):])
    return counts,peak,minutes,pending


def _shoulder_review(key,corner,rec,box,lines,stamps,readback,context):
    import WorkbenchNcm as ncm
    notes=[]
    issues=[]
    spans=[]
    controls=None
    straight=None
    try:
        controls=ncm.bound_snapshot(key,stamps or {},readback)
        f=controls['fields']
        notes.append('%s NCM 开区、区域退刀、最终退刀模式 %s/%s/%s。'%(
                     key,f['EngageOpenAreaBuilder.EngRetType'],f['RetractAreaBuilder.EngRetType'],
                     f['RetractFinalBuilder.EngRetType']))
        ncm.verify_closed_helix(controls,rec,lines)
        if f['EngageOpenAreaBuilder.EngRetType']==6:
            import WorkbenchShoulderProfile as profile
            spans,extensions,lifts=profile.straight(controls,rec,corner,box)
            straight=extensions,lifts
        else:
            groups=ncm.shoulder_entries(controls,rec,corner.moves,spans=spans)
            notes.append(key+' 按刀位分段，进给值及 NCM 形态不能证明空行程。'+'。'.join(groups)+'。')
    except (KeyError,TypeError,IndexError,ArithmeticError,ValueError,AttributeError) as exc:
        # A mismatched shape must not hide an independently bound clearance plane.
        spans=[]
        issues.append('台肩进退刀回读待核 '+str(exc))
    length=rec.get('length')
    mill,=[numbers(s[12:]) for s in lines if s.startswith('TLDATA/MILL,')]
    if (not _finite(length) or length!=context[2]['parameters'].get('TlHeightBuilder')
            or length<rec['fl'] or abs(mill[2]-length)>.00005001):
        issues.append('台肩刀长、刃长与刀位不一致')
    description,problems,material=_side_review(corner,rec,box,controls,spans,context,straight=straight)
    notes.append(key+' '+description)
    issues.extend(problems)
    return notes,issues,material


def shoulder_preview(plan,state,step,frame,record,*,block=None,stamps=None,ncm_readback=None):
    """Programming aid, never a replacement for inspecting the bound whole batch.

    With no block return the strict open-side limits. Otherwise check a
    proposed single CLSF block without granting any IPW or earlier cuts.
    The block starts with the operation name just after 'TOOL PATH/'.
    """
    key=step['name']
    box,origin=_blank(plan,plan['analysis']['bounds'])
    tool,=[t for t in state['tools'] if t['source_id']==step['tool']]
    params=tool['parameters']
    _require(state['production_release'] is False and record['name']==key
             and record['builder']=='CavityMillingBuilder' and record['kind']=='flat'
             and record['tool_id']==step['tool'] and record['tool']==tool['name']
             and record['radius']==params['TlCor1RadBuilder']==0
             and _finite(record['d']) and record['d']==params['TlDiameterBuilder']>0
             and _finite(record['fl']) and record['fl']==params['TlFluteLnBuilder']>0
             and record['ipw_check'] is True and record['collision_check'] is True
             and len(frame)==9 and all(map(_finite,frame)) and math.dist(frame[:3],origin)<.00011,
             '台肩候选刀具、工序、检查或坐标未核实')
    corner=_Shoulder(plan['analysis'],state['multiside'],step,frame,record)
    limits=_limits(corner,box)
    if block is None:
        return limits
    head,*lines=block.splitlines()
    mill,=[s for s in lines if s.startswith('TLDATA/')]
    shape=numbers(mill[12:])
    first=next((i for i,t in enumerate(lines) if t.startswith('GOTO/')),len(lines))
    loads=[t for t in lines if t.partition('/')[0]=='LOAD']
    if loads:
        t,h=params['TlNumberBuilder'],params['TlAdjRegBuilder']
        _require(type(t) is int and t>0 and type(h) is int and h>0
                 and loads==['LOAD/TOOL,%d,ADJUST,%d'%(t,h)] and loads[0] in lines[:first],
                 '台肩候选刀号或调整寄存器不符')
    _require(head==key+',TOOL,'+record['tool'] and mill.startswith('TLDATA/MILL,')
             and mill in lines[:first] and any(s.startswith('MSYS/') for s in lines[:first])
             and len(shape)==5 and shape[0]==record['d'] and shape[1]==0 and shape[2]>=record['fl']
             and shape[3:]==[0.,0.] and [numbers(s[5:]) for s in lines if s.startswith('MSYS/')]==[list(frame)],
             '台肩候选刀位与工序、刀具或坐标不符')
    _,_,_,pending=_trace(lines,frame,record,box,[],corner=corner,web_entry=True)
    notes,issues,material=_shoulder_review(key,corner,record,box,lines,stamps,ncm_readback,
                                           (plan,state,tool))
    if not loads:
        notes.append('未显式换刀，继承刀号与调整寄存器需在整批核实。')
    issues.extend(line+' 轴降缺输入毛坯依据' for line,_ in pending)
    issues.extend(label+' 缺全段材料净空依据' for label,_ in material)
    return '候选几何预检，未使用前序扫掠、IPW 或原生验收。'+' '.join(notes),tuple(issues)


def _round_walls(analysis,tags,frame):
    """Project only complete inner NX cylinders bound to this operation.

    A trimmed fillet, a diameter inferred from the cutter path, or a nearby
    hole with no operation face binding is not the intended pocket wall.
    """
    if not tags:return []
    faces={f['tag']:f for f in analysis['faces']}
    edges={e['tag']:e for e in analysis['edges']}
    origin=frame[:3]
    u,v=frame[3:6],frame[6:]
    w=tuple(u[(k+1)%3]*v[(k+2)%3]-u[(k+2)%3]*v[(k+1)%3] for k in range(3))
    # Inverse of indexed._part_tip: MSYS stores rows of the orthogonal
    # machine-to-part transform; its columns are the axes in part space.
    u,v,w=zip(u,v,w,strict=True)
    def local(point):
        delta=[x-y for x,y in zip(point,origin,strict=True)]
        return [sum(x*y for x,y in zip(delta,row,strict=True)) for row in (u,v,w)]
    def axial(axis):
        return min(math.dist(axis,w),math.dist(axis,[-x for x in w]))<1.e-7
    result=[]
    selected=set(tags)
    for tag,f in faces.items():
        if (f['uf_type']!=16 or f.get('sense')!=-1 or len(f.get('edge_tags',()))!=2
                or not _finite(f['radius']) or f['radius']<=0 or not axial(f['direction'])):continue
        loops=[edges[t] for t in f['edge_tags']]
        # A circular floor may be the only explicit CutAreaGeometry item.
        if tag not in selected and not any(
                t in selected and faces[t]['uf_type']==22 and faces[t]['edge_tags']==[e['tag']]
                and math.dist(faces[t]['normal'],w)<1.e-7 for e in loops for t in e['face_tags']):
            continue
        centers=[]
        for e in loops:
            arc=e.get('arc_geometry') or {}
            if (not e.get('circular') or tag not in e['face_tags'] or len(e['face_tags'])!=2
                    or e['body_tag']!=analysis['body_tag'] or not arc
                    or not axial(arc['axis']) or not abs(abs(arc['sweep_radians'])-math.tau)<1.e-7
                    or not abs(arc['radius']-f['radius'])<1.e-7):break
            centers.append(local(arc['center']))
        if len(centers)!=2 or not math.dist(centers[0][:2],centers[1][:2])<1.e-7:continue
        low,high=sorted(c[2] for c in centers)
        if not high-low>1.e-7 or not all(_finite(x) for c in centers for x in c):continue
        result.append(dict(tag=tag,center=centers[0][:2],radius=f['radius'],low=low,high=high))
    return result


def _outward_report(key,step,analysis,frame,box,rec,lines,counts,stamps,readback):
    """Run only after a successful hard motion check. Never return clearance credit."""
    import WorkbenchNcm as ncm
    try:
        controls=ncm.bound_snapshot(key,stamps or {},readback)
        walls=_round_walls(analysis,step.get('face_tags',()),frame)
        import WorkbenchOutward as outward
        regions=outward.bind(analysis,step.get('face_tags',()),frame)
        # Zero helices alone cannot distinguish open entry from an
        # unverified plunge, a ramp, a prior sweep, or an interrupted trace.
        lateral=False
        if not any(counts[k] for k in ('helix','linear','unknown','prior','wall','column','input')):
            previous=None
            for text in lines:
                if not text.startswith('GOTO/'):continue
                q=numbers(text[5:])[:3]
                if previous and q[2]<previous[2]:
                    point,axis,sign,radial=indexed._part_tip(frame,q)
                    if sign*(point[axis]-box[axis+3 if sign>0 else axis])<=indexed.AXIAL_MARGIN:
                        gap=math.hypot(*(max(0.,box[i]-point[i],point[i]-box[i+3]) for i in radial))
                        if gap<=rec['d']/2+indexed.EDGE_MARGIN:
                            lateral=False
                            break
                        lateral=True
                previous=q
        return ncm.verify_closed_outward(controls,rec,lines,walls=walls,regions=regions,open_only=lateral)
    except (KeyError,IndexError,TypeError,ValueError,ArithmeticError,AttributeError) as exc:
        return ncm.outward_review('闭区几何或原生驱动待核 · '+str(exc))


def _flat_cutting_end(folder,plan,state,step,rec,tool,shape):
    """A micro end mill can have a flat tip. Never infer its reach from TLDATA."""
    spec=tool.get('catalog') or {}
    key=step['name']
    _require(isinstance(spec,dict),'目录微刀依据格式异常')
    if key not in ('REST_MARK','REST_SHARP') and rec['kind']!='micro' and spec.get('sourcekind')!='micro':
        return rec['kind']=='flat'
    import WorkbenchCatalogCutters as catalog,WorkbenchMicroTrial as micro
    code={'REST_MARK':micro.MSE,'REST_SHARP':micro.MHR_SHORT}.get(key)
    _require(code and rec['kind']=='micro' and rec['subtype']=='CAVITY_MILL'
             and spec==catalog.spec(code) and tool['inventory']==spec['inventory']=='CATALOG_NOT_MEASURED'
             and spec['selected_id']==tool['source_id']==rec['tool_id']==step['tool']
             and rec['source_name']==spec['name'] and rec['tool']==catalog.PREFIX+spec['name']
             and state['production_release'] is False, '目录微刀与原试算身份不符')
    params=tool['parameters']
    expected=catalog.fields(spec)
    assembly=tool['assembly']
    _require(set(params)==set(expected)|{'TlNumberBuilder','TlAdjRegBuilder'}
             and all(_finite(params[k]) and params[k]==v for k,v in expected.items())
             and rec['flutes']==spec['teeth'] and shape[2]==rec['length']==expected['TlHeightBuilder']
             and assembly['ok'] is True and assembly['native_verified'] is True
             and assembly['builder_readback_matches'] is True and assembly['shank_extent_complete'] is True
             and assembly['straight_shank_diameter_mm']==spec['shank']
             and assembly['selected_tool_id']==rec['tool_id'], '微刀刃部、颈部或装配回读不符')
    try:
        raw=(folder/'preflight.json').read_bytes()
    except OSError as exc:
        raise ValueError('微刀试算缺少原预检') from exc
    _require(hashlib.sha256(raw).hexdigest()==state['preflight_sha256'],'微刀试算预检摘要不符')
    rates=micro.bind(json.loads(raw),key,spec,'rough',plan['config'])
    _require(rates and rates==step['simulation_only']
             and rec['rpm']==rates['spindle_rpm'] and rec['stepover']==rates['stepover']
             and rec['stepdown']==rates['depth_per_cut'] and rec['ramp_deg']==1.
             and rec['engage_feed']==rates['approach_feed']
             and rec['approach_feed']==rates.get('air_transfer_mm_min',rates['approach_feed'])
             and rec['feed']==rec['step_feed']==rates['cut_feed']
             and rec['departure_feed']==rates['retract_feed']
             and rec['retract_feed']==rates['retract_feed'],
             '微刀试算进给、步距或切深不符')
    return True


def inspect(folder,state,bounds,blocks,checks,cavity,clsf_sha256,records,*,input_ipw=True,
            ncm_stamps=None,ncm_readback=None,project_shoulders=False):
    """Attach findings to P4's existing scope/error/unresolved contract."""
    names=[b.partition(',TOOL,')[0] for b in blocks]
    import WorkbenchNcm as ncm
    for key in cavity.intersection(checks):
        checks[key].update(ncm.outward_review('整批或本工序刀位复核未完成'))
    steps=[v for v in state['auxiliary'] if v['name'] in cavity and v.get('retained') is True]
    notes=['定轴型腔名义刀底复核。斜降用时按编程进给估算，未核实实际材料接触、刀柄或机床。']
    try:
        _require([v['name'] for v in steps]==[n for n in names if n in cavity]
                 and len(steps)==len(cavity), '保留工序与整批刀位缺失或顺序不符')
        plan=json.loads((folder/'plan.json').read_bytes())
        box,origin=_blank(plan,bounds)
        job=state.get('multiside') or {}
    except (KeyError,IndexError,TypeError,ValueError,OSError,ArithmeticError) as exc:
        for key in cavity.intersection(checks):
            if checks[key].get('clear') is True:
                checks[key].update(clear=False,error='进退刀依据待核 '+str(exc))
        return ' '+notes[0]+'依据不完整。'

    from WorkbenchRecut import valid
    prior={}
    stations={}
    by_station={}
    seen={}
    modal=None
    for step in steps:
        key=step['name']
        check=checks[key]
        if check.get('clear') is not True:
            continue
        try:
            index=names.index(key)
            head,*lines=blocks[index].splitlines()
            tool,=[t for t in state['tools'] if t['source_id']==step['tool']]
            rec=records[key]
            d=rec['d']
            params=tool['parameters']
            guard=step['guard_tag']
            frame,=[tuple(numbers(s[5:])) for s in lines if s.startswith('MSYS/')]
            mill,=[s for s in lines if s.startswith('TLDATA/')]
            _require(mill.startswith('TLDATA/MILL,'), '刀具类型不符')
            shape=numbers(mill[12:])
            g=step['gouge']
            _require(valid(step) and _finite(step['length']) and g['name']==key
                     and type(g['tag']) is int and g['tag']>0
                     and g['completed'] is True and g['gouges']==g['holder_collisions']==0
                     and g['diagnostics']['execution_observed'] is True
                     and g['check_scope']['holder_requested'] is True, '工序原生检查待核')
            _require(step['axis'] is not None and tuple(check['axis'])==tuple(step['axis'])
                     and type(guard) is int and guard>0 and math.dist(frame[:3],origin)<.00011
                     and rec['name']==key
                     and rec['builder']=='CavityMillingBuilder' and _flat_cutting_end(folder,plan,state,step,rec,tool,shape)
                     and ('native_builder' not in step or step['native_builder']==rec['builder'])
                     and rec['tool_id'] and rec['tool_id']==step['tool'] and rec['tool']==tool['name']
                     and rec.get('collision_check') is True and rec.get('ipw_check') is True
                     and head==key+',TOOL,'+rec['tool']
                     and _finite(d) and d==params['TlDiameterBuilder']>0
                     and _finite(rec['fl']) and rec['fl']==params['TlFluteLnBuilder']>0
                     and rec['radius']==params['TlCor1RadBuilder']==0.
                     and len(shape)==5 and abs(shape[0]-d)<.0001 and shape[1]==0.
                     and shape[2]>=rec['fl'] and shape[3:]==[0.,0.],
                     '工序、刀具、刀轴或坐标回读不符')
            # An omitted LOAD is only unambiguous after the same cutter in
            # the adjacent block. This does not transfer stock or clearance.
            t,h=params['TlNumberBuilder'],params['TlAdjRegBuilder']
            _require(type(t) is int and t>0 and type(h) is int and h>0, '刀号或调整寄存器未核实')
            loads=[s for s in lines if s.partition('/')[0]=='LOAD']
            first=next((i for i,s in enumerate(lines) if s.startswith('GOTO/')),len(lines))
            _require(mill in lines[:first] and any(s.startswith('MSYS/') for s in lines[:first]) and
                     (loads==['LOAD/TOOL,%d,ADJUST,%d'%(t,h)] and loads[0] in lines[:first]
                      or not loads and modal==(index-1,step['tool'],mill,t,h)), '换刀指令与刀具回读不符')
            modal=(index,step['tool'],mill,t,h)
            if rec.get('ramp_max') is None:
                notes.append(key+' 实刀允许坡角待核。')
            setup=(frame,guard)
            digest=hashlib.sha256()
            for event in _geometry(lines):
                digest.update(repr(event).encode('ascii'))
            path=(setup,rec['tool_id'],digest.digest())
            if path in seen:
                raise ValueError('与前序 '+seen[path]+' 整段轨迹相同，重复补加工待核')
            seen[path]=key
            corner=station=None
            earlier=[]
            if job.get('web'):
                import WorkbenchWeb as web
                station=_station(job,step['axis'],guard)
                stations[setup]=station
                if (key in web.END.values() or any(v['tag'] in step.get('face_tags',[])
                                                   for v in job['web']['roots'])):
                    corner=_Shoulder(plan['analysis'],job,step,frame,rec)
                    earlier=[(s[0],rows) for s,rows in prior.items()
                             if station and stations[s]==station and s!=setup and rows]
            tracked=[] if station and not corner and len(lines)<=12000 else None
            sweeps=prior.setdefault(setup,[])
            before=len(sweeps)
            def through(q,line):
                if not (input_ipw and key=='FINISH_FRONT' and job.get('strategy')=='opposed'
                        and checks.get('SRC_FRONT',{}).get('clear') is True):
                    return False
                try:
                    gap=_through_gap(folder,state,step,frame,q,d/2,box,sweeps,clsf_sha256)
                except (OSError,KeyError,TypeError,IndexError,ValueError,ArithmeticError) as exc:
                    notes.append(key+' '+line+' 切穿证据未通过 '+str(exc))
                    return False
                if gap is None:
                    return False
                notes.append('%s %s 前序切穿扫掠及原生整列投影复核，径向净空下界 %.5f mm。'%(key,line,gap))
                return True
            counts,peak,minutes,pending=_trace(lines,frame,rec,box,sweeps,corner=corner,
                                                earlier=earlier,web_entry=bool(job.get('web')),
                                                tracked=tracked,through=through)
            issues=[]
            material=[]
            if corner:
                notes.append('%s 台肩公共根边有全长相切直线进给，同装夹正交前序覆盖完整下降柱 %d 段。'%(
                             key,counts['column']))
                notes.extend(_reach_notes(corner,corner.contact+pending,box,by_station.get(station,())))
                detail,issues,material=_shoulder_review(key,corner,rec,box,lines,ncm_stamps,ncm_readback,
                                                        (plan,state,tool))
                notes.extend(detail)
                if issues or material:
                    del sweeps[before:]
            if project_shoulders is True and corner:
                import WorkbenchCutWitness as witness
                try:
                    notes.append(witness.project_shoulder(folder,state,step,frame,corner.moves,
                                                          d/2,box,clsf_sha256))
                except (KeyError,IndexError,TypeError,ArithmeticError,OSError,ValueError) as exc:
                    notes.append(key+' 工序前缀投影未完成，待核 '+str(exc)+'。')
                    if not pending and not corner.contact:
                        raise ValueError('工序前缀投影未完成，待核') from exc
            elif input_ipw and (pending or material) and state.get('stock_steps'):
                import WorkbenchCutWitness as witness
                try:
                    extra={'paths':[path for _,path in material]} if material else {}
                    gaps=witness.approach_gaps(folder,state,step,frame,[v for _,v in pending],
                                               d/2,box,clsf_sha256,**extra)
                    _require(len(gaps)==len(pending)+len(material)
                             and all(type(g) in (int,float) for g in gaps), '输入毛坯投影数量或格式不符')
                    remaining=[]
                    for pair,gap in zip(pending,gaps[:len(pending)],strict=True):
                        if math.isfinite(gap) and gap>indexed.AXIAL_MARGIN+1.e-10:
                            counts['input']+=1
                        else:
                            remaining.append(pair)
                    for (label,_),gap in zip(material,gaps[len(pending):],strict=True):
                        if math.isfinite(gap) and gap>indexed.AXIAL_MARGIN+1.e-10:
                            notes.append('%s %s 全段输入毛坯轴向间隙下界 %.6f mm。'%(
                                key,label,math.floor(gap*1.e6)/1.e6))
                        else:
                            issues.append(label+' 全段输入毛坯净空待核')
                    material=[]
                    pending=remaining
                    counts['unknown']=len(pending)
                    notes.append('%s 输入毛坯投影可区分 %d 段。'%(key,counts['input']))
                except (KeyError,IndexError,TypeError,ValueError,OSError,ArithmeticError) as exc:
                    notes.append('%s 输入毛坯待核 %s。'%(key,exc))
            issues.extend(label+' 缺全段材料净空依据' for label,_ in material)
            readback_issue='。'.join(issues)
            if issues:
                notes.append(key+' '+readback_issue+'。')
            if corner and corner.contact:
                # Even a contradictory IPW cannot grant a clearance across
                # the part boundary. Keep such drops first in diagnostics.
                pending=corner.contact+pending
                counts['unknown']=len(pending)
                notes.append(key+' 直降触及目标壁面净空带，'+
                             '、'.join(line+' '+str(pt) for line,pt in corner.contact[:3])+'。')
            notes.append('%s 螺旋 %d 段，直线斜降 %d 段，最大名义角 %.6g°，约 %.6g min。'
                         '轴降在毛坯外 %d 段，前序扫掠 %d 段，待核 %d 段。'%(
                             key,counts['helix'],counts['linear'],peak,minutes,
                             counts['outside'],counts['prior'],counts['unknown']))
            if pending:
                where='、'.join(line+' '+str(q) for line,q in pending[:3])
                notes.append(key+' 直降刀底净空待核 '+where+'。')
                reason=('首处触及目标壁面净空带' if counts['wall'] else '前序扫掠或输入毛坯未证实')
                raise ValueError('直降刀底净空待核，'+reason+' '+where+('。'+readback_issue if readback_issue else ''))
            if readback_issue:
                raise ValueError(readback_issue)
            if tracked and not counts['input']:
                by_station.setdefault(station,[]).append((frame,rec,tracked))
        except (KeyError,IndexError,TypeError,ValueError,ArithmeticError) as exc:
            check.update(clear=False,error='进退刀复核 '+key+' '+str(exc))
            check.update(ncm.outward_review('原进退刀检查未通过 · '+str(exc)))
        else:
            check.update(_outward_report(key,step,plan['analysis'],frame,box,rec,lines,counts,
                                          ncm_stamps,ncm_readback))
        outcome=check['closed_outward']
        caption={'unknown':'待核','proven':'已证实','not_applicable':'不适用'}[outcome['status']]
        notes.append('%s 闭区由内向外%s · %s。'%(key,caption,outcome['reason']))
    return ' '+' '.join(notes)
