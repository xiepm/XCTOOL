"""Validation for channel side cuts. Never substitute the top-only IPW for the roughing IPW."""
import math
import WorkbenchMeasure as measure
import WorkbenchRoughStock as stock_policy

ROUGH = 'ROUGH_SIDE'
FINISH = 'FINISH_SIDE'


def require(ok, message):
    if not ok:
        raise ValueError('横向轮廓分刀 · '+message)


def _support(job, axis):
    matches = [f for f in job['fixtures'] if tuple(f['axis']) == axis]
    require(len(matches) == 1 and tuple(matches[0]['support']) == axis,
            '横向轮廓必须由独立的同向装夹支承')
    fixture = matches[0]
    require(type(fixture['station']) is int and fixture['station'] > 0
            and type(fixture.get('guard_tag')) is int and fixture['guard_tag'] > 0, '装夹缺少检查体')
    return fixture


def targets(job):
    items = [i for i in job['items'] if i['kind'] in ('filleted_slot','exterior_inclined_plane')]
    slots = [n for v in items if v['kind']=='filleted_slot' for n in v['dimensions']['seed_face_tags']]
    tags = [n for v in items for n in v['dimensions']['seed_face_tags']]
    require(slots and sorted(slots)==sorted(job['floors']) and len(tags)==len(set(tags)), '圆底槽或斜面归属不完整')
    return tags


def stock(state, scans):
    """Check original probe identities at both scales, before ordering any finish pass."""
    job = state['multiside']
    value = job['channel_pair']['allowance']
    rough = state['channel_rough']
    require(rough.get('status')=='MESH_GENERATED' and rough.get('motion',{}).get('unresolved')==[]
            and tuple(s['offset_mm'] for s in scans)==(.18,.06), '缺少粗铣后的双档在制品或刀位核对')
    require(0.06 < value and math.isfinite(value), '精修余量不足以用当前测点验证')
    groups = targets(job)
    observed = set()
    for scan in scans:
        require(scan['mesh_sha256']==rough['mesh']['file_sha256']
                and scan['missing']==scan['boundary_or_nonmanifold_edges']==0, '中间毛坯网格或疑似缺料异常')
        for tag in groups:
            record=scan['faces'][str(tag)]
            count=record['count']
            indexes=record['stock']
            require(type(count) is int and count>0 and not record['missing']
                    and len(indexes)==len(set(indexes))
                    and all(type(i) is int and 0<=i<count for i in indexes), '中间毛坯的面采样不符')
            if scan['offset_mm'] < value:
                require(len(indexes)==count, '粗后有目标测点未保留预期余量')
                observed.add(tag)
    require(observed==set(groups), '未能在每个槽底与斜面确认预留材料，停止精修')


def verify_reserve(state, read):
    """Bracket the stock left on through-width slot floors and side walls.

    Probe both sides of the commanded reserve, independent of the final
    part checks. Do not require stock on unrelated exterior faces.
    """
    import json
    from WorkbenchRecut import FINE
    job=state['multiside']
    value=job['channel_pair']['allowance']
    require(stock_policy.valid(value),'粗后留量无效')
    if value<1.:return
    rough=state['channel_rough']
    features=[v['dimensions'] for v in job['items'] if v['kind']=='filleted_slot']
    require(features and all(d.get('seed_face_tags') and d.get('side_face_tags') for d in features),
            '流道底面或侧壁缺少归属')
    tags={str(t) for d in features for k in ('seed_face_tags','side_face_tags') for t in d[k]}
    for name,offset in (('inner',value-FINE),('outer',value+FINE)):
        scan=json.loads(read('channel_rough/reserve_'+name+'.json',None))
        require(scan['mesh_sha256']==rough['mesh']['file_sha256'] and
                scan['boundary_or_nonmanifold_edges']==0 and scan['offset_mm']==offset,
                '留量测点未绑定同一粗加工毛坯或检测距离异常')
        for key in tags:
            row=scan['faces'][key]
            count=rough['residual']['faces'][key]['count']
            require(type(count) is int and count>0 and count==row['count'] and
                    row['stock']==(list(range(count)) if name=='inner' else []),
                    '圆底槽面 '+key+' 的实际粗后留量超出 %.3f ± %.3f mm 检测范围'%(value,FINE))


def check_chain(state, audit=None):
    import WorkbenchCatalogCutters as catalog
    job = state['multiside']
    pair = job['channel_pair']
    order = state['operations']
    require(job['strategy']=='channel' and not job.get('web') and not job.get('bulk')
            and order and order[0]=='SRC_FRONT' and state['original_operations']==['SRC_FRONT']
            and len(set(order))==len(order) and 'SRC_SIDE' not in order and 'SRC_BACK' in order
            and ROUGH in order and FINISH in order, '需分别保留顶面和侧面加工组')
    i = order.index(ROUGH)
    require(order.index('SRC_BACK')<i and order[i+1:i+2]==[FINISH] and
            state['channel_rough_operations']==order[:i+1], '开粗、精修或中间毛坯的工序顺序不符')
    axis = tuple(job['side'])
    support = _support(job,axis)
    rear = _support(job,tuple(job['rear']))
    require(axis==(0,1,0) and tuple(job['rear'])==(0,-1,0)
            and support['station']>rear['station']>1 and support['guard_tag']!=rear['guard_tag'],
            '找平和侧铣需要独立装夹并按顺序执行')
    require(stock_policy.valid(pair['allowance']) and pair['allowance']>.06 and pair['rough_id']!=pair['finish_id'], '余量或刀具身份未确认')
    for role,operation,field,reach in [('rear_finish','SRC_BACK','rear_faces','travel_mm'),
                                       ('top_finish','SRC_FRONT','top','top_travel_mm')]:
        from WorkbenchChannel import _size, positive, TOP
        if role not in pair and role+'_id' not in pair and not (field=='top' and reach in pair):continue
        target_axis=TOP if field=='top' else tuple(job['rear'])
        frame=_support(job,target_axis)
        if field=='top':
            require(frame['station']==1 and frame['guard_tag'] not in (rear['guard_tag'],support['guard_tag']),
                    '顶面不是首装或与其他支承重复')
        name=pair.get(role)
        size={'D8-精':8.,'D10-精':10.}.get(name)
        tool=job['cuts'].get(name)
        events=[e for e in state['auxiliary'] if e['name']==operation]
        require(size and tool and tool['name']==name and positive(pair.get(reach)) and _size(tool,size,pair[reach])
                and len(events)==1 and events[0]['retained'] is True
                and events[0]['tool']==pair.get(role+'_id')==tool['selected_id']
                and tuple(events[0]['axis'])==target_axis
                and events[0]['guard_tag']==frame['guard_tag']
                and len(job[field])==1 and list(events[0]['face_tags'])==list(job[field]),
                '外平面精刀、刀轴、支承或目标面变化 '+operation)
        if audit is not None:
            matched=[r['record'] for r in audit['operations'] if r['id']==operation]
            require(len(matched)==1,'外平面实读记录不唯一 '+operation)
            b=matched[0]
            require(b['tool_id']==tool['selected_id'] and b['source_name']==name and measure.same(size,b['d'],'mm')
                    and b['kind']=='flat' and b['radius']==0 and b['builder']=='CavityMillingBuilder'
                    and b['ipw_check'] is True and b['collision_check'] is True
                    and 0<b['stepover']<=size*.4+1.e-7 and 0<b['stepdown']<=2.4+1.e-7
                    and all(abs(b[k])<1.e-7 for k in ('allowance','wall_stock','floor_stock')),
                    '外平面精刀或原生工艺与预览不一致 '+operation)
    selected = [row for row in state['auxiliary'] if row['name'] in (ROUGH,FINISH)]
    require([row['name'] for row in selected]==[ROUGH,FINISH], '分刀记录不全')
    if audit is not None:
        rows=[row for row in audit['operations'] if row['id'] in (ROUGH,FINISH)]
        require([row['id'] for row in rows]==[ROUGH,FINISH], '实读参数和工序顺序不符')
    for idx,ev in enumerate(selected):
        key = ('rough','finish')[idx]
        t = job['cuts'][pair[key]]
        target = pair['allowance'] if not idx else 0.
        dims=t['dimensions_mm']
        size=dims['D']
        require(t['sha256']==catalog.V9 and t['sourcekind']=='flat' and t['name']==pair[key]
                and t['selected_id']==ev['tool']==pair[key+'_id'] and ev['tool'].startswith(catalog.V9+':')
                and dims['R']==0. and 0<pair['travel_mm']<=dims['FL']<=dims['L']
                and 0<size/2+target<pair['min_radius_mm'], '刀具来源、可达深度或内圆角不符')
        require(tuple(ev['axis'])==axis and not ev['face_tags'] and ev['guard_tag']==support['guard_tag']
                and ev.get('retained') is True and ev.get('rough_allowance_mm',0.)==target,
                '分刀方向、保留工序、留量或支承发生变化')
        if audit is None:
            continue
        row=rows[idx]
        rec=row['record']
        modes=[v.get('value') for v in row['native'] if v['id']==351]
        if target>=1.:
            require([v.get('value') for v in row['native'] if v['id']==300]==[4]
                    and measure.same(stock_policy.channel_helix(target,size,rec['stepdown']),rec['ramp_deg'],'deg'),
                    '流道开粗走刀方式或螺旋角变化')
        require(modes==[idx] and type(modes[0]) is int, 'NX 在制品模式不符')
        require(rec['tool_id']==ev['tool'] and rec['kind']=='flat' and rec['builder']=='CavityMillingBuilder'
                and rec['ipw_check'] is True and rec['collision_check'] is True and measure.same(size,rec['d'],'mm')
                and 0<rec['d']/2+target<pair['min_radius_mm']
                and 0<rec['stepover']<=.4*size+1.e-7 and 0<rec['stepdown']<=.4*size+1.e-7
                and all(measure.same(target,rec[k],'mm') for k in ('allowance','wall_stock','floor_stock')),
                '刀具、切深、步距、粗精余量或原生检查状态变化')


def check_request(state, plan, audit):
    """Compare NX readback with the original request independently of preflight."""
    from WorkbenchChannel import end_drilling, positive
    job=state['multiside']
    pair=job['channel_pair']
    cfg=plan['config']
    require(all(positive(cfg[k]) for k in ('depth_per_cut','stepover','finish_allowance',
                                           'spindle_rpm','cut_feed','approach_feed','retract_feed'))
            and stock_policy.channel(cfg,pair['min_radius_mm'],
                    [job['cuts'][pair['rough']]['dimensions_mm']['D']])[0]==pair['allowance'], '原请求缺少有效的参数或余量不符')
    rows=[item for item in audit['operations'] if item['id'] in (ROUGH,FINISH)]
    require([item['id'] for item in rows]==[ROUGH,FINISH], '实读参数缺失或分刀顺序变化')
    for role,operation in [('rear_finish','SRC_BACK'),('top_finish','SRC_FRONT')]:
        if role not in pair:continue
        from WorkbenchChannel import face_cutter, top_cutter
        blank=cfg['setup_binding']['blank']
        mills=list(job['cuts'].values())
        if operation=='SRC_FRONT':
            require(abs(pair['top_travel_mm']-(blank['bounds'][5]-blank['bounds'][2]))<1.e-5,
                    '顶面方向毛坯尺寸变化')
            chosen=top_cutter(plan['analysis'],blank,job['top'],cfg,mills)
        else:
            chosen=face_cutter(plan['analysis'],blank,job['rear'],job['rear_faces'],cfg,mills,pair['travel_mm'])
        require(chosen and chosen['selected_id']==pair[role+'_id'],'找平面几何或刀具已变化 '+operation)
        facing=[r for r in audit['operations'] if r['id']==operation]
        require(len(facing)==1 and 0<facing[0]['record']['depth']<=1.+1.e-5,'外平面毛坯深度不符 '+operation)
        rows.extend(facing)
    for item in rows:
        rec=item['record']
        cap=.4*rec['d']
        expected=dict(stepdown=min(cfg['depth_per_cut'],cap),stepover=min(cfg['stepover'],cap),
                      rpm=cfg['spindle_rpm'],feed=cfg['cut_feed'],approach_feed=cfg['approach_feed'],
                      engage_feed=cfg['approach_feed'],retract_feed=cfg['retract_feed'])
        require(all(positive(rec[k]) and measure.field(k,v,rec[k]) for k,v in expected.items())
                and positive(rec['depth']) and rec['depth']<=pair['travel_mm']+1.e-4,
                '实读层深、步距、进给、转速或轴向行程与请求不符 '+item['id'])
    faces={f['tag']:f for f in plan['analysis']['faces']}
    end=end_drilling(job,faces,plan['analysis']['bounds'])
    if end:
        side=_support(job,tuple(job['side']))
        station=_support(job,end)
        order=state['operations']
        end_ids={h['feature_id'] for h in job['holes'] if tuple(h['dimensions'].get('access_axis',()))==end}
        found=set()
        for row in state['rows']:
            if row['feature_id'] not in end_ids:continue
            attempts=[ev for step in row['native'] for ev in step['attempts'] if ev.get('retained') is True]
            require(attempts and all(order.index(ev['name'])>order.index(FINISH) and
                    tuple(ev['axis'])==end and ev['guard_tag']==station['guard_tag'] for ev in attempts),
                    '独立端孔必须在端面精修后按对应支承加工')
            found.add(row['feature_id'])
        require(station['station']>side['station'] and station['guard_tag']!=side['guard_tag']
                and found==end_ids,'独立端孔装夹顺序或孔组不符')
