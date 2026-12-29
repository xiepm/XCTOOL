"""Validation for channel side cuts. Never substitute the top-only IPW for the roughing IPW."""
import math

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
    require(.06<pair['allowance']<=.5 and pair['rough_id']!=pair['finish_id'], '余量或刀具身份未确认')
    if 'rear_finish' in pair or 'rear_finish_id' in pair:
        from WorkbenchChannel import _size
        name=pair['rear_finish']
        size={'D8-精':8.,'D10-精':10.}.get(name)
        back=job['cuts'][name]
        events=[e for e in state['auxiliary'] if e['name']=='SRC_BACK']
        require(size and back['name']==name and _size(back,size,pair['travel_mm'])
                and len(events)==1 and events[0]['retained'] is True
                and events[0]['tool']==pair['rear_finish_id']==back['selected_id']
                and tuple(events[0]['axis'])==tuple(job['rear'])
                and events[0]['guard_tag']==rear['guard_tag']
                and len(job['rear_faces'])==1 and list(events[0]['face_tags'])==list(job['rear_faces']),
                '长平面精刀、刀轴、支承或目标面变化')
        if audit is not None:
            matched=[r['record'] for r in audit['operations'] if r['id']=='SRC_BACK']
            require(len(matched)==1,'长平面实读记录不唯一')
            b=matched[0]
            require(b['tool_id']==back['selected_id'] and b['source_name']==name and b['d']==size
                    and b['kind']=='flat' and b['radius']==0 and b['builder']=='CavityMillingBuilder'
                    and b['ipw_check'] is True and b['collision_check'] is True
                    and 0<b['stepover']<=size*.4+1.e-7 and 0<b['stepdown']<=2.4+1.e-7
                    and all(abs(b[k])<1.e-7 for k in ('allowance','wall_stock','floor_stock')),
                    '长平面精刀或原生工艺与预览不一致')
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
        require(modes==[idx] and type(modes[0]) is int, 'NX 在制品模式不符')
        require(rec['tool_id']==ev['tool'] and rec['kind']=='flat' and rec['builder']=='CavityMillingBuilder'
                and rec['ipw_check'] is True and rec['collision_check'] is True and rec['d']==size
                and 0<rec['stepover']<=.4*size+1.e-7 and 0<rec['stepdown']<=.4*size+1.e-7
                and all(abs(rec[k]-target)<1.e-7 for k in ('allowance','wall_stock','floor_stock')),
                '刀具、切深、步距、粗精余量或原生检查状态变化')


def check_request(state, plan, audit):
    """Compare NX readback with the original request independently of preflight."""
    from WorkbenchChannel import end_drilling, positive
    job=state['multiside']
    pair=job['channel_pair']
    cfg=plan['config']
    require(all(positive(cfg[k]) for k in ('depth_per_cut','stepover','finish_allowance',
                                           'spindle_rpm','cut_feed','approach_feed','retract_feed'))
            and cfg['finish_allowance']==pair['allowance'], '原请求缺少有效的参数或余量不符')
    rows=[item for item in audit['operations'] if item['id'] in (ROUGH,FINISH)]
    require([item['id'] for item in rows]==[ROUGH,FINISH], '实读参数缺失或分刀顺序变化')
    if 'rear_finish' in pair:
        from WorkbenchChannel import face_cutter
        chosen=face_cutter(plan['analysis'],cfg['setup_binding']['blank'],job['rear'],
                           job['rear_faces'],cfg,list(job['cuts'].values()),pair['travel_mm'])
        require(chosen and chosen['selected_id']==pair['rear_finish_id'],'找平面几何或刀具已变化')
        back=[r for r in audit['operations'] if r['id']=='SRC_BACK']
        require(len(back)==1 and 0<back[0]['record']['depth']<=1.+1.e-5,'长平面毛坯深度不符')
        rows.extend(back)
    for item in rows:
        rec=item['record']
        cap=.4*rec['d']
        expected=dict(stepdown=min(cfg['depth_per_cut'],cap),stepover=min(cfg['stepover'],cap),
                      rpm=cfg['spindle_rpm'],feed=cfg['cut_feed'],approach_feed=cfg['approach_feed'],
                      engage_feed=cfg['approach_feed'],retract_feed=cfg['retract_feed'])
        require(all(positive(rec[k]) and abs(rec[k]-v)<1.e-6 for k,v in expected.items())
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
