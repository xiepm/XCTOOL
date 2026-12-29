"""Explicit planar open engagements on the two web roots, never a CLSF rewrite."""
import math
from typing import NamedTuple

import WorkbenchWeb as web
import WorkbenchIndexedEntry as entry
from WorkbenchRecut import valid

VECTOR='AlongVector'
ARC='Arc'
MODES=(VECTOR,ARC)


def require(ok,text):
    if not ok:raise ValueError('台肩侧进试算 · '+text)


def _roots(job):
    return [web.END[tuple(root['axis'])] for root in job['web']['roots']]


def _region(name,mode):
    return web.META[name]+' · 开区侧向引入试算 '+mode


def _stock(job):
    seen=set(job.get('initial_faces',()))
    web._require_side_stock(job,seen)
    require(all({r['tag'],r['floor']}<=seen for r in job['web']['roots']),
            '粗后双肩壁、公共底面余量不完整')


def _order(job):
    return [(k,a,t,tags) for a in web.axes(job['web']) for k,t,tags in web.passes(job['web'],a)]


def _prefix(job,events,guard):
    for (k,a,t,tags),ev in zip(_order(job),events):
        require(ev.get('name')==k and tuple(ev.get('axis',()))==a and ev.get('face_tags')==tags
                and ev.get('tool')==job['cuts'][t]['selected_id'] and ev.get('guard_tag')==guard
                and ev.get('retained') is True and ev.get('gouge') and valid(ev),
                '缺少同装夹前序刀路、加工面或检查证据 '+k)


class Request(NamedTuple):
    owner: object
    name: str
    axis: tuple
    tag: int
    guard: int
    cutter: str


class Trial:
    def __init__(self,mode):
        require(type(mode) is str and mode in MODES,'不支持的引入方式')
        self.mode=mode
        self.job=None
        self.events=[]

    def region(self,name):
        return _region(name,self.mode)

    @staticmethod
    def eligible(job):
        require(web._faced_stock(job) and all(tuple(f['support'])==web.Z
                and type(f['station']) is int and f['station']==1 for f in job['fixtures']),
                '要求贯通腹板、双肩和同一支承')
        layout=job['web']
        roots=layout['roots']
        side=tuple(layout['side_axis'])
        require(len(roots)==2 and side in web.END and tuple(layout['rear_axis'])==tuple(-v for v in side)
                and roots[0]['floor']==roots[1]['floor'] and roots[0]['tag']!=roots[1]['tag']
                and roots[0]['edge']!=roots[1]['edge'] and web.dot(roots[0]['axis'],roots[1]['axis'])==-1
                and all(tuple(v['axis']) in web.END and web.dot(v['axis'],side)==0 for v in roots),
                '根边、底面或端面轴不符')

    def observe(self,job,name,tool,row,ev):
        # Only live apply callbacks populate this sequence. The preview's
        # all-faces intermediate is never a material or path witness.
        self.eligible(job)
        if self.job is None:self.job=job
        expected=_order(job)
        i=len(self.events)
        require(self.job is job and i<len(expected) and expected[i][0]==name
                and tool==job['cuts'][expected[i][2]],'跨工件、重复调用或工序次序不符')
        if name in web.END.values():
            axis=tuple(row['axis'])
            j=web.axes(job['web']).index(axis)
            web.tools(job['web'],list(job['cuts'].values()))
            _stock(job)
            web._same_guard(job)
            guard=job['fixtures'][0]['guard_tag']
            require(all(f.get('guard_tag')==guard for f in job['fixtures'][:j+1]),'检查体已切换')
            _prefix(job,self.events,guard)
            row['_web_lead']=Request(self,name,axis,row['face_tags'][0],guard,tool['selected_id'])
            ev['region']=self.region(name)
        self.events.append(ev)


class Lead(NamedTuple):
    mode: str
    axis: tuple
    direction: tuple
    span: tuple
    block: tuple
    radius: float
    level: float
    root_z: float

    def length(self,gap):
        # Either sign of the native vector must cover the further end of
        # the block for any nominal cut point on the common root segment.
        a,b=self.span
        lo,hi=self.block
        return max(hi-a,b-lo)+self.radius+gap


def geometry(job,name,mode,cfg,faces,bounds,roots):
    Trial.eligible(job)
    layout=job['web']
    root,=[r for r in layout['roots'] if web.END[tuple(r['axis'])]==name]
    axis,direction=tuple(root['axis']),tuple(layout['rear_axis'])
    side=tuple(layout['side_axis'])
    wall,floor=faces[root['tag']],faces[root['floor']]
    tool=web.tools(layout,list(job['cuts'].values()))[0]
    d=tool['dimensions_mm']
    r=d['D']/2
    blank=cfg['setup_binding']['blank']
    box=blank['bounds']
    require(mode in MODES and blank['kind']=='auto_block' and root in roots
            and web.plane(wall)==axis and web.plane(floor)==web.BACK
            and all(len(v)==6 and all(type(x) in (int,float) and math.isfinite(x) for x in v)
                    and all(v[j]<v[j+3] for j in range(3)) for v in (bounds,box))
            and all(box[j]<=bounds[j] and box[j+3]>=bounds[j+3] for j in range(3)),
            '无原始根边、实体边界、平面或自动毛坯证据')
    p,q=root['vertices']
    a,b=sorted(web.dot(v,side) for v in (p,q))
    lo,hi=-web.extent(box,direction),web.extent(box,side)
    level=web.dot(p,axis)
    travel=web.extent(box,axis)-level
    require(0<r and b-a>2*r and lo<a<b<hi and math.isclose(b-a,math.dist(p,q),rel_tol=0,abs_tol=web.EPS)
            and abs(a+web.extent(bounds,direction))<web.EPS
            and abs(a+web.extent(wall['bounds'],direction))<web.EPS
            and abs(b-web.extent(wall['bounds'],side))<web.EPS
            and all(abs(web.dot(v,axis)-web.dot(wall['point'],axis))<web.EPS
                    and abs(v[2]-floor['point'][2])<web.EPS for v in (p,q))
            and abs(travel-layout['travel_mm'][2+_roots(job).index(name)])<web.EPS
            and 0<travel<=d['FL']<=d['L'] and math.isclose(hi-lo,layout['travel_mm'][1],
                                                           rel_tol=0,abs_tol=web.EPS),
            '侧向开放范围、刀具行程或根边投影不符')
    return Lead(mode,axis,direction,(a,b),(lo,hi),r,level,p[2])


def binding(ctx,row,tool,name,mode):
    req=row['_web_lead']
    active=web._root.get()
    require(type(req) is Request and active is not None and active is req.owner
            and not web._trial.get() and web._pattern.get() is None,'试算已退出或来源不符')
    job=active.job
    cfg=ctx['cfg']
    require(name==req.name==row['feature_id'] and web.END[req.axis]==name
            and len(active.events)==[k for k,*_ in _order(job)].index(name)+1
            and mode=='rough' and row['rule']=='MV_rough' and row['face_tags']==[req.tag]
            and tuple(row['axis'])==req.axis and row.get('index_links') is True and row.get('ipw_rest') is True
            and row.get('closed_helix_deg')==1. and row.get('allowance',0.)==0.
            and not set(row).intersection(('_web_pattern','local_links','rest_top','rest_min','micro_trial',
                                           'precision_wall','follow_ledge','flanks'))
            and ctx.get('oriented_guard') is True and [int(f.Tag) for f in ctx['fixtures']]==[req.guard]
            and tool==job['cuts']['D6-精'] and tool['selected_id']==req.cutter
            and all(type(cfg[k]) in (int,float) and math.isfinite(cfg[k]) and cfg[k]>0 for k in
                    ('spindle_rpm','cut_feed','approach_feed','retract_feed','depth_per_cut','stepover','tolerance'))
            and cfg['depth_per_cut']<=1. and cfg['stepover']<=4. and cfg['tolerance']<=.001
            and web._requested(cfg,job['web']['allowance'],job['web'].get('automatic_stock',False)),
            '刀具、进退刀参数、保留面或检查体改变')
    _stock(job)
    _prefix(job,active.events[:-1],req.guard)
    require([req.tag]==_order(job)[len(active.events)-1][3],'清根面已改变')
    return geometry(job,name,active.mode,cfg,ctx['info'],ctx['bounds'],ctx['shoulder_roots'])


def _direction(v):
    p=v.Vector
    return (p.X,p.Y,p.Z)


def configure(plan,part,nx,core,builder,limits,*,read=False):
    """Only the open entry changes. No rapid, feed, pattern or check-body edit."""
    cam=nx.CAM
    n=builder.NonCuttingBuilder
    e=n.EngageOpenAreaBuilder
    enums=cam.NcmPlanarEngRetBuilder
    types=enums.EngRetTypes
    minimum=enums.MinClearanceTypes
    gap=max(limits)
    length=plan.length(gap)
    require(limits==(3.,3.) and n.CollisionCheck and not n.LimitEngRetToCutRegion
            and n.EngageInitialOpenBuilder.EngRetType==types.SameAsDefault
            and n.RetractAreaBuilder.EngRetType==types.SameAsEngage
            and n.RetractFinalBuilder.EngRetType==types.SameAsDefault
            and e.IfEngageDoesNotFit==enums.IfEngageDoesNotFitTypes.Skip
            and not e.IgnoreBlankOnTrimSide and e.RampAngle==0.
            and e.MinClearanceBuilder.Intent==cam.ParamValueIntent.ToolDep
            and e.MinClearanceBuilder.Value==50. and e.HeightBuilder.Value==gap
            and e.HeightBuilder.Intent==cam.ParamValueIntent.PartUnits,
            '原开区净空、进退刀继承、保护或单位异常')
    key='LengthBuilder' if plan.mode==VECTOR else 'ExtendAfterArc'
    if not read:
        require(e.EngRetType==types.Arc and e.MinimumClearance==minimum.ExtendAndTrim
                and e.ExtendAfterArc.Value==0. and e.ExtendBeforeArc.Value==0.,
                '原生开区模板已变化')
        if plan.mode==VECTOR:
            e.EngRetType=types.AlongVector
            e.Vector=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(*map(float,plan.direction)),
                                                      nx.SmartObject.UpdateOption.WithinModeling)
        e.MinimumClearance=minimum.ExtendOnly
        core._length_value(e,key,length,cam,True)
        return
    require(e.EngRetType==getattr(types,plan.mode) and e.MinimumClearance==minimum.ExtendOnly,
            '开区进刀类型或只延伸模式未保存')
    if plan.mode==VECTOR:
        require(e.Vector is not None and _direction(e.Vector)==plan.direction,'开区引入矢量未保存')
    else:
        require(e.ArcAngle==90. and e.RadiusBuilder.Value==50. and
                e.RadiusBuilder.Intent==cam.ParamValueIntent.ToolDep and not e.StartAtArcCenter,
                '开区圆弧发生变化')
    core._length_readback(e,key,length,cam,True)


def check_chain(state,events,rows,trial):
    job=state['multiside']
    Trial.eligible(job)
    roots=_roots(job)
    choices=[m for m in MODES if all(events[k]['region']==_region(k,m) for k in roots)]
    require(len(choices)==1 and (trial is None or (trial.mode==choices[0] and trial.job is job)),
            '两肩未使用同一试算或回执标记不符')
    _stock(job)
    web._check_stock_chain(state,events)
    _prefix(job,list(events.values()),job['fixtures'][0]['guard_tag'])
    require(state['operations'][-2:]==roots,'两肩之前缺少完整精修或工序尾部变化')
    if rows:
        for k in roots:
            web._check_pattern_record(rows[k],web.PERIPHERY,True)
            f=rows[k]['ncm']['fields']
            require(f.get('EngageOpenAreaBuilder.EngRetType')==(14 if choices[0]==VECTOR else 7),
                    '原生侧进类型与工序标记不一致 '+k)
    return choices[0]


def _record(plan,row,cfg,tool):
    ncm=row['ncm']
    f=ncm['fields']
    rec=row['record']
    d=tool['dimensions_mm']
    dims=dict(d=d['D'],fl=d['FL'],length=d['L'],radius=0.,stepdown=min(.4*d['D'],cfg['depth_per_cut']),
              stepover=min(.4*d['D'],cfg['stepover']),rpm=cfg['spindle_rpm'],feed=cfg['cut_feed'],
              step_feed=cfg['cut_feed'],engage_feed=cfg['approach_feed'],approach_feed=cfg['approach_feed'],
              departure_feed=cfg['retract_feed'],retract_feed=cfg['retract_feed'],floor_stock=0.,
              wall_stock=0.,allowance=0.)
    require(rec['tool_id']==tool['selected_id'] and all(rec[k]==v for k,v in dims.items())
            and rec['builder']=='CavityMillingBuilder' and rec['ipw_check'] is True
            and rec['collision_check'] is True,'开区刀具、步距、切深、余量或进给变化')
    e='EngageOpenAreaBuilder.'
    require(ncm['via']=='NcmPlanarBuilder' and ncm['unread']==[] and f['Root.CollisionCheck'] is True
            and f['Root.LimitEngRetToCutRegion'] is False
            and f['EngageInitialOpenBuilder.EngRetType']==0 and f['RetractAreaBuilder.EngRetType']==2
            and f['RetractFinalBuilder.EngRetType']==0 and f[e+'IfEngageDoesNotFit']==1
            and f[e+'MinimumClearance']==2 and f[e+'IgnoreBlankOnTrimSide'] is False
            and f[e+'RampAngle']==0. and f[e+'EngRetType']==(14 if plan.mode==VECTOR else 7),
            '开区引入、退刀继承、只延伸或保护回读异常')
    def dimension(key,unit,value):
        item=f[e+key]
        require(item['unit']==unit and item['intent']==(0 if unit=='mm' else 1)
                and item['value']==value,'开区长度或单位回读异常 '+key)
    dimension('MinClearanceBuilder','%D',50.)
    dimension('HeightBuilder','mm',3.)
    if plan.mode==VECTOR:
        require(tuple(f[e+'Vector'])==plan.direction,'开区矢量不符')
        dimension('LengthBuilder','mm',plan.length(3.))
    else:
        require(f[e+'ArcAngle']==90. and f[e+'StartAtArcCenter'] is False,'开区圆弧异常')
        dimension('RadiusBuilder','%D',50.)
        dimension('ExtendAfterArc','mm',plan.length(3.))


def trace(plan,lines,rec,origin):
    """Extra trial constraints, independent of the mandatory motion and IPW checks.

    For an orthogonal root, coordinates are along the through web, global
    height and outward wall normal. Only straight cutting feeds count toward
    the common edge. No arcs, diagonals, approach or departure credit.
    """
    frame,=[entry.numbers(v[5:]) for v in lines if v.startswith('MSYS/')]
    lo,hi=plan.block
    a,b=plan.span
    tol=rec['tolerance']
    require(rec['d']==2*plan.radius and 0<tol<=.001 and math.dist(frame[:3],origin)<.00011,
            '刀具、原点或公差异常')
    def position(p):
        q,axis,sign,_=entry._part_tip(frame,p)
        require(plan.axis[axis]==sign,'根边刀轴不一致')
        return -web.dot(plan.direction,q),q[2],web.dot(plan.axis,q)
    def outside(x):
        return max(lo-x,x-hi)>plan.radius+entry.EDGE_MARGIN
    pt=rate=None
    rapid=arc=initial=pending=turned=False
    metric=False
    starts=[]
    covered=[]
    for i,line in enumerate(lines,2):
        key,_,body=line.partition('/')
        require(not arc or key=='GOTO','圆弧缺终点')
        if key=='RAPID':
            require(not rapid and not pending and not initial,'前一侧进未完成')
            rapid=True
            rate=None
        elif key=='FEDRAT':
            if body.startswith('MMPM,'):metric=True
            rate,=entry.numbers(body.removeprefix('MMPM,'))
            require(metric and not rapid and rate>0,'进给未知')
        elif key=='CIRCLE':
            require(pt is not None and not rapid,'缺弧起点')
            arc=body
        elif key=='GOTO':
            point=entry.numbers(body)
            require(len(point)==3 or point[3:]==[0.,0.,1.],'刀轴改变')
            q=position(point[:3])
            if rapid:
                pt,rapid,initial=q,False,True
                continue
            require(pt is not None and rate is not None,'进刀起点或进给未知')
            if q[2]<pt[2]:
                require((initial or pending) and not arc and q[:2]==pt[:2] and rate==rec['approach_feed']
                        and outside(q[0]),'直降未完全退至毛坯端面外 L'+str(i))
                if initial:
                    starts.append((i,q))
                    turned=False
                initial,pending=False,True
            elif pending:
                require(q[2]==pt[2] and rate==rec['engage_feed'],'直降后未同层引入')
                if arc:
                    circle=entry.numbers(arc.partition(',TIMES,')[0])
                    centre=position(circle[:3])[0]
                    require(plan.mode==ARC and outside(q[0]) and outside(centre)
                            and max(lo-centre,centre-hi)>plan.radius+circle[6]+entry.EDGE_MARGIN,
                            '侧进前圆弧未处于外侧')
                    turned=True
                else:
                    require(q[1]==pt[1] and (q[0]-pt[0])*(a+b-2*pt[0])>0,'侧进与根边方向不符')
                    require(plan.mode==VECTOR or turned,'缺少所选的开区圆弧')
                    pending=outside(q[0])
            elif (not arc and rate==rec['feed'] and pt[2]==q[2] and pt[1]==q[1]
                  and abs(q[2]-plan.level)<=tol and abs(q[1]+plan.radius-plan.root_z)<=tol):
                covered.append(sorted((pt[0],q[0])))
            require(not initial,'未从外侧直降')
            pt,arc=q,False
        elif key not in ('TLDATA','MSYS','PAINT','LOAD','$$ centerline data','END-OF-PATH',''):
            raise ValueError('台肩侧进试算 · 不支持的刀位 '+key)
    require(starts and not (pending or rapid or arc or initial),'侧进不完整')
    # The nominal endpoints themselves must be included. Never fill a gap
    # between separate feeds by projecting an arc or a nearby depth.
    end=a
    for start,stop in sorted(covered):
        if start<=end:end=max(end,stop)
    require(end>=b,'全长共用根边未由切削直线覆盖')
    return starts


def replay(state,read,audit,original):
    import WorkbenchWebExit as exits
    job=state['multiside']
    names=state['operations']
    evidence=state['cleanup']
    rows={v['id']:v for v in audit['operations']}
    events={v['name']:v for v in state['auxiliary']}
    mode=check_chain(state,events,rows,None)
    require(state['production_release'] is False and state['final_verification']=='cleanup'
            and evidence['status']=='MESH_GENERATED' and evidence['motion']['unresolved']==[],
            '材料或独立进退刀复核未完成')
    raw=read('before_labels.cls',evidence['clsf_sha256'])
    prefix=read('original.cls',state['original']['clsf_sha256'])
    data=raw.decode('gb18030').split('TOOL PATH/')
    require(not data[0] and raw.startswith(prefix+b'TOOL PATH/')
            and [v.partition(',TOOL,')[0] for v in data[1:]]==names,'刀位前缀或工序顺序改变')
    points=state['stock_steps']['checkpoints']
    require([v['after'] for v in points]==sorted(set(v['after'] for v in points)),
            '前序毛坯索引缺失或重复')
    checkpoints={v['after']:v for v in points}
    for stage in ('original','cleanup'):
        m=state[stage]['mesh']
        point=checkpoints[state[stage]['operations']]
        require(point['mesh_sha256']==m['file_sha256'] and point['volume_mm3']==m['volume_mm3']
                and point['triangles']==m['triangles'],'中间或最终检查点与网格不符')
    cfg=original['config']
    geo=original['analysis']
    faces={v['tag']:v for v in geo['faces']}
    require(list(job['origin'])==list(cfg['setup_binding']['mcs_origin']),'原始工件坐标系不符')
    exits.controls(state,read,rows)
    exits.tools(state,rows,data)
    exits.stock(state,read)
    holds=[]
    for root,name in zip(job['web']['roots'],_roots(job),strict=True):
        index=names.index(name)
        before,after=checkpoints[index],checkpoints[index+1]
        require(before['triangles']>0 and after['triangles']>0 and
                before['volume_mm3']>after['volume_mm3']>0 and
                before['mesh_sha256']!=after['mesh_sha256'] and
                all(len(v['mesh_sha256'])==64 for v in (before,after)) and
                evidence['motion']['operations'][name]['clear'] is True,'未证实逐肩材料去除或进退刀净空')
        link='SHOULDER_'+str(root['edge'])
        require(job['links'][link]==[web.ROUGH,web.FINISH,name] and job['confirmed'][link] is True,
                '台肩与精修覆盖不符')
        plan=geometry(job,name,mode,cfg,faces,geo['bounds'],list(web.shoulders(geo)))
        _record(plan,rows[name],cfg,job['cuts']['D6-精'])
        rec=rows[name]['record']
        header,*lines=data[index+1].splitlines()
        require(header==name+',TOOL,'+rec['tool'],'刀位与刀具不一致')
        box=cfg['setup_binding']['blank']['bounds']
        try:
            issues=exits.review(plan,lines,rec,job['origin'],rows[name]['ncm'],box,cfg['clearance'])
            holds.extend(name+' '+issue for issue in issues)
            entry.block(lines,{},box,events[name],job['origin'],rec)
            trace(plan,lines,rec,job['origin'])
        except (ValueError,TypeError,KeyError,IndexError,ArithmeticError) as exc:
            holds.append(name+' '+str(exc))
    require(not holds,'。'.join(holds))
