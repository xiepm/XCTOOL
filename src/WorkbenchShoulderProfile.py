"""Run one open wall profile at each depth on the opposed web shoulders.

The setting only asks NX for a candidate. The independent CLSF verifier must
still prove both open ends, the whole edge feed and all supporting stock.
"""
import math

import WorkbenchMeasure as measure

# This is the plan-view swing away from the ledge. The tool axis remains
# fixed during each cut. Separate vertical feed legs stay outside the blank.
SWING=1.


def extension(ctx,row,tool,name):
    import WorkbenchWeb as web
    axis=tuple(row['axis'])
    roots=[v for v in ctx['shoulder_roots'] if tuple(v['axis'])==axis]
    if (len(roots)!=1 or web.END.get(axis)!=name or row['face_tags']!=[roots[0]['tag']]
            or not row.get('ipw_rest') or row.get('allowance',0.)!=0.
            or tool['sourcekind']!='flat' or tool['dimensions_mm']['D']!=6.
            or tool['dimensions_mm']['R']!=0.):
        raise ValueError('未核实单一直根边、D6 平底精刀或在制品')
    blank=ctx['cfg']['setup_binding']['blank']
    box=blank['bounds']
    i=1 if axis[0] else 0
    a,b=sorted(v[i] for v in roots[0]['vertices'])
    if not (blank['kind']=='auto_block' and box[i]<a<b<box[i+3] and b-a>6.
            and all(math.isfinite(v) for v in box)):
        raise ValueError('台肩开放根边的刀具跨度或毛坯边界不符')
    # Go past the further blank edge with a full tool diameter to spare.
    return max(a-box[i],box[i+3]-b)+tool['dimensions_mm']['D']


def configure(builder,cam,core,distance,*,read=False):
    cp=builder.CutParameters
    pattern=builder.CutPattern
    types=cam.CutPatternBuilder.Types
    n=builder.NonCuttingBuilder
    lead=n.EngageOpenAreaBuilder
    enums=cam.NcmPlanarEngRetBuilder
    if (not n.CollisionCheck or n.LimitEngRetToCutRegion
            or n.RetractAreaBuilder.EngRetType!=enums.EngRetTypes.SameAsEngage
            or n.EngageInitialOpenBuilder.EngRetType!=enums.EngRetTypes.SameAsDefault
            or n.RetractFinalBuilder.EngRetType!=enums.EngRetTypes.SameAsDefault
            or lead.IgnoreBlankOnTrimSide):
        raise ValueError('清根开放侧检查、转移或继承设置不符')
    if not read:
        if pattern.CutPattern!=types.FollowPeriphery or lead.EngRetType!=enums.EngRetTypes.Arc:
            raise ValueError('台肩默认刀轨模式已改变')
        pattern.CutPattern=types.Profile
        core._length_value(cp,'CutAreaExtensionDistance',0.,cam,True)
        lead.EngRetType=enums.EngRetTypes.Linear
        lead.MinimumClearance=enums.MinClearanceTypes.ExtendOnly
        lead.SwingAngle=SWING
        lead.RampAngle=0.
        core._length_value(lead,'LengthBuilder',distance,cam,True)
        return
    if (pattern.CutPattern!=types.Profile or not cp.CheckIpwCollisions
            or cp.IpwType!=cam.CutParametersIpwTypes.ThreeDimension
            or lead.EngRetType!=enums.EngRetTypes.Linear
            or lead.MinimumClearance!=enums.MinClearanceTypes.ExtendOnly
            or not measure.same(SWING,lead.SwingAngle,'deg') or lead.RampAngle!=0.):
        raise ValueError('清根轮廓、直引线或在制品检查未保留')
    core._length_readback(cp,'CutAreaExtensionDistance',0.,cam,True)
    core._length_readback(lead,'LengthBuilder',distance,cam,True)


def _require(ok,text):
    if not ok:
        raise ValueError('台肩直线侧进 · '+text)


def _setting(controls,d,distance):
    import WorkbenchNcm as ncm
    f=controls['fields']
    start='EngageOpenAreaBuilder.'
    for key,value in [('Root.InitialType',0),('Root.FinalType',0),('Root.TransferWithinLevelsType',3),
                      ('TransferBetweenRegionsBuilder.Type',0),('EngageInitialOpenBuilder.EngRetType',0),
                      ('RetractAreaBuilder.EngRetType',2),('RetractFinalBuilder.EngRetType',0),
                      (start+'EngRetType',6),(start+'HeightFrom',1),(start+'MinimumClearance',2)]:
        _require(type(f[key]) is int and f[key]==value,'原生模式不符 '+key)
    _require(f['Root.CollisionCheck'] is True and f['Root.LimitEngRetToCutRegion'] is False
             and f[start+'IgnoreBlankOnTrimSide'] is False and not controls['unread']
             and measure.same(SWING,f[start+'SwingAngle'],'deg')
             and ncm._finite(f[start+'RampAngle']) and f[start+'RampAngle']==0.,
             '原生方向、角度或碰撞检查不符')
    for k,v in [('LengthBuilder',distance),('HeightBuilder',3.)]:
        item=f[start+k]
        _require(item['unit']=='mm' and abs(ncm._distance(item,d)-v)<1.e-7,'长度或单位不符 '+k)
    return 3.


def straight(controls,rec,corner,box):
    """Verify full straight passes including the measured approach and exit.

    Every pass goes from outside the block to outside the opposite edge.
    At the final depth each end piece must be outside the nominal root
    span and the whole approach and exit must stay below the ledge.
    Never apply this check to a closed contour, a link or a different lead.
    """
    import WorkbenchNcm as ncm
    import WorkbenchIndexedEntry as entry
    moves=corner.moves
    b,i,j=corner.box,corner.i,corner.j
    d=rec['d']
    r=d/2
    feed=rec['feed']
    distance=max(b[j]-box[j],box[j+3]-b[j+3])+d
    _require(d==6. and rec['kind']=='flat' and rec['radius']==0. and rec['ipw_check'] is True
             and ncm._finite(rec['tolerance']) and 0.<rec['tolerance']<=.001
             and rec['collision_check'] is True and rec['builder']=='CavityMillingBuilder'
             and rec['name'] in entry.WEB[-2:]+entry.WEB_Y[-2:] and 0<rec['stepdown']<=1.
             and min(b[j]-box[j],box[j+3]-b[j+3])>0 and b[j+3]-b[j]>d,
             '工步、刀具或毛坯不匹配')
    height=_setting(controls,d,distance)
    def local(pt):
        p,axis,sign,_=entry._part_tip(corner.frame,pt)
        _require(axis==i and sign==corner.sign,'刀轴变化')
        return p[j],p[2]+r-b[5],sign*(p[i]-b[i])
    def outside(u):
        return max(u-box[j+3],box[j]-u)>r+entry.EDGE_MARGIN+.0001
    def require_role(move,role):
        ncm._rate(move,rec,role)
        _require(not move[3] and move[0] not in corner.connectors,move[0]+' 非切向直线')
    _require(moves and not corner.contact and not corner.connectors,'含贴壁下探或连接')
    groups=[]
    lifts=set()
    extensions=set()
    idx=0
    prev=None
    while idx<len(moves):
        first=idx
        _require(first+7<=len(moves),'进退刀组不完整')
        group=moves[first:first+7]
        for move,role in zip(group,('approach_feed','engage_feed','engage_feed','feed',
                                   'retract_feed','retract_feed','departure_feed'),strict=True):
            require_role(move,role)
        for k in (0,1,5,6):
            line,p,q=group[k][:3]
            _require(p[:2]==q[:2] and (p[2]>q[2] if k<2 else p[2]<q[2]) and outside(local(q)[0]),
                     line+' 轴向刀底不在毛坯外或方向不符')
            if k in (1,5):
                _require(abs(abs(p[2]-q[2])-height)<.00010001,line+' 实际抬降与高度不符')
        pts=[local(group[2][1])]+[local(move[2]) for move in group[2:5]]
        level=pts[0][2]
        _require(all(h<=1.e-9 and abs(z-level)<1.e-8 for _,h,z in pts)
                 and abs(pts[1][1])<.000051 and abs(pts[2][1])<.000051
                 and level>=-1.e-9 and (prev is None or .00016<prev-level<=rec['stepdown']+.00010001),
                 '切向、分层深度或壁面超限')
        prev=level
        u,v,w,x=[p[0] for p in pts]
        forward=(u<v<w<x and v<=b[j] and w>=b[j+3])
        reverse=(u>v>w>x and v>=b[j+3] and w<=b[j])
        for end,start in ((pts[0],pts[1]),(pts[3],pts[2])):
            du=abs(end[0]-start[0])
            dv=start[1]-end[1]
            # NX offsets the contact corner by a tool radius. Its tangent
            # rotates by asin(extension / R) before adding the requested swing.
            # The non-rolled end stays on the horizontal ledge.
            edge=corner.ledge[j if end[0]<start[0] else j+3]
            extra=max(0.,abs(end[0]-edge)-du)
            _require(0<=extra<=2*rec['tolerance']+.000051,'引线起点越过允许的轮廓边缘')
            expect=math.radians(SWING)-math.asin(extra/r)
            _require(dv>0. and abs(math.hypot(du,dv)-distance)<=.00016
                     and abs(math.atan2(dv,du)-expect)<=math.asin(.00016/r)+math.asin(.00016/distance),
                     '引线角度、长度或回转方向不符')
        _require((forward or reverse) and rec['engage_feed']<=feed
                 and rec['retract_feed']<=feed,'切向余伸、工序进给或完整根边未证实')
        # Side extensions may only run up to (or away from) the edge.
        # The entire true span must be covered at the cutting feed itself.
        extensions.update((first+2,first+4))
        groups.append((first,None,first+2));lifts.add(first+5)
        idx+=7
        if idx==len(moves): break
        line,p,q,arc,rate,_=moves[idx]
        _require(not arc and rate is None and p[2]==q[2] and idx+1<len(moves),
                 line+' 未回定向安全面或存在多余连接')
        idx+=1
    _require(prev is not None and abs(prev)<.000051,'未加工至目标壁面')
    return groups,extensions,lifts


def check_record(row,state):
    """Recheck the committed UF driver, the non-cutting controls and the full batch."""
    rec=row['record']
    d=rec['d']
    mode=row['ncm']
    stamp=state[state['final_verification']]['motion']['operations'][rec['name']]
    for key,expected in {300:5,270:1,303:2,304:1,351:1,352:1,5403:0,395:0.,355:0.}.items():
        found=[v.get('value') for v in row['native'] if v['id']==key]
        _require(found==[expected] and type(found[0]) in (int,float),'轮廓参数回读不符 UF'+str(key))
    length=mode['fields']['EngageOpenAreaBuilder.LengthBuilder']['value']
    _require(d==6. and stamp['clear'] is True and type(length) in (float,int) and length>d,
             '台肩轮廓刀具、延伸或路径复核不完整')
    _setting(mode,d,length)
