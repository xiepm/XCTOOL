"""Geometry-scoped, indexed prismatic work in the current NX workpiece."""
import math
import re
import WorkbenchMachine as machine
import WorkbenchCatalogCutters as catalog
import WorkbenchP4 as p4
import WorkbenchLabels as labels
import WorkbenchFloorPair as floor_pair
import WorkbenchRoughStock as stock_policy
import WorkbenchWeb as web
import WorkbenchChannel as channel_pair
from WorkbenchStations import direction

Z=machine.Z
BACK=machine.BACK
FLOORS={'rounded_rectangular_pocket','closed_pocket','open_pocket','rectangular_pocket'}
DRILLS={'through_bore','radial_through_bore','cone_bottom_bore'}
def require(test,text):
    if not test:raise ValueError(text)

def _ordered_supports(context,frames):
    """Minimize physical visits without moving a single stock-dependent step.

    A horizontal index can sometimes use either datum after an intervening
    side mount. Look ahead before returning to the first datum. Only reuse
    a support already opened by the original plan. Equal costs preserve it.
    """
    opened=[]
    paths={None:(0,0,())}
    for f in frames:
        axis,plate=f['axis'],f['support']
        if plate not in opened:opened.append(plate)
        choices=[plate]
        if plate in (Z,BACK) and axis!=plate and axis[2]==0.:
            choices.extend(k for k in opened if k!=plate and machine.reachable(context,axis,k))
        paths={p:min((count+(p!=last),changes+(p!=plate),route+(p,))
                     for last,(count,changes,route) in paths.items()) for p in choices}
    return min(paths.values())[2]


def placements(context,axes,separate=(),*,ordered=False,shared_back_axes=()):
    machine.settings(context)
    # JSON turns tuples into lists. Preserve forced remounts on reload, with
    # exactly the same axis identities and no new angular tolerance.
    try:
        axes=[direction(a) for a in axes]
        separate=[direction(a) for a in separate]
        back=[direction(a) for a in shared_back_axes]
    except (TypeError,ValueError):return
    if (type(ordered) is not bool or not axes or axes[0]!=Z or len(set(separate))!=len(separate) or
            not set(separate).issubset(axes) or any(v not in (*machine.SIDES,BACK) for v in separate)):return
    if back and (ordered or len(back)<2 or back!=sorted(set(back)) or
                 not set(back)<=set(axes).intersection(machine.SIDES) or set(back).intersection(separate) or
                 not all(machine.reachable(context,a,Z) and machine.reachable(context,a,BACK) for a in back)):return
    frames=[]
    supports=[]
    for v in axes:
        if any(math.dist(v,k['axis'])<machine.EPS for k in frames):return
        # A support contains no information about clocking around its own
        # normal. Never infer extra rotary freedom on a side remount.
        reuse=supports
        if ordered and frames:
            reuse=[frames[-1]['support'],*supports]
        plate=None if v in separate else next((k for k in reuse if machine.reachable(context,v,k)),None)
        if v in back:
            plate=BACK
            if plate not in supports:supports.append(plate)
        elif plate is None:
            # Only a cardinal side has a dedicated remount in this route.
            # A nearly axial vector is still a tilt, never a manual setup.
            plate=v if v in (Z,*machine.SIDES) else BACK
            if (plate in supports or
                    machine.approach(context,v,plate,manual=True).state!='reachable'):return
            supports.append(plate)
        frames.append(dict(axis=v,support=plate,station=supports.index(plate)+1))
    if ordered:
        # A stock-dependent recut cannot travel back in time to the first
        # use of a support. Returning to that support is a fresh setup.
        previous=None
        station=0
        for f,plate in zip(frames,_ordered_supports(context,frames)):
            f['support']=plate
            if f['support']!=previous:
                station+=1
                previous=f['support']
            f['station']=station
        return frames
    return sorted(frames,key=lambda k:k['station'])


def _visits(job):
    """Physical visits and tool orientations shared by preview and saved review.

    A change of support and an index can both be needed for one orientation.
    A support revisited after another setup starts a new physical visit.
    This structural check alone does not establish machine reach.
    """
    from WorkbenchAccess import axis_label
    from WorkbenchFixedReport import setup_label
    fixtures=job.get('fixtures')
    require(isinstance(fixtures,(list,tuple)) and fixtures and all(isinstance(f,dict) for f in fixtures),
            '缺少装夹支承记录')
    axes=job.get('axes') if job.get('strategy') or 'axes' in job else [f.get('axis') for f in fixtures]
    require(isinstance(axes,(list,tuple)) and len(axes)==len(fixtures),'缺少装夹方向')
    shared=job.get('shared_back_axes',[])
    require(isinstance(shared,list),'共用反面支承方向无效')
    back={direction(v) for v in shared}
    rows=[]
    captions=set()
    previous=None
    visit=0
    for raw,f in zip(axes,fixtures):
        axis=direction(raw)
        plate=direction(f.get('support'))
        require(direction(f.get('axis'))==axis and (rows or axis==plate==Z) and
                all(math.dist(axis,r[0])>=machine.EPS for r in rows),'装夹方向重复或顺序变化')
        # FixedReport groups consecutive directions by their six-digit label.
        # Do not let distinct vectors collapse to a single saved setup.
        label=setup_label(axis).replace('-0.000000','+0.000000')
        require(label not in captions,'不同刀轴的定轴名称在当前回读精度下重复，需核对方向')
        captions.add(label)
        require(plate in (Z,BACK,*machine.SIDES) and (plate not in machine.SIDES or axis==plate)
                and axis[2]*plate[2]>=0.,'无效装夹支承')
        machine.require_native_frame(axis)
        if previous!=plate:
            visit+=1
            action=('首装' if previous is None else '翻面重装' if plate==BACK else
                    '返回正面重新装夹' if plate==Z else '侧向另装')
            if axis!=plate:action+='后转位'
            previous=plate
        else:action='同支承转位'
        require(type(f.get('station')) is int and f['station']==visit,'装夹编号与支承次序不一致')
        angle=math.degrees(math.atan2(math.hypot(*axis[:2]),abs(axis[2]))) if axis!=plate else 0.
        title='第 %d 次装夹 · %s · 支承 %s · 刀轴 %s · 相对倾角 %.6g°'%(
            visit,action,axis_label(plate),axis_label(axis),angle)
        if axis in back:
            require(plate==BACK,'共用反面支承与计划不符')
            title+=' · 首装包络余隙不足，%d 个方向共用反面支承，孔口不变'%len(back)
        rows.append((axis,plate,visit,title))
    return rows


def station_caption(job,axis):
    """Describe the physical visit without assigning a new NX display name."""
    axis=direction(axis)
    caption=next((title for v,_,_,title in _visits(job) if v==axis),None)
    require(caption is not None,'预览刀轴未分配装夹')
    return caption


def verify_layout(context,job):
    """Replay the same support selection before NX creation and after JSON reload."""
    require(isinstance(job,dict) and 'axes' in job,'缺少装夹方向')
    visits=_visits(job)
    ordered='web' in job
    axes=job['axes']
    if ordered:
        try:axes=web.axes(job['web'])
        except (KeyError,TypeError,IndexError) as exc:raise ValueError('肩根工序方向缺失') from exc
    shared=job.get('shared_back_axes',())
    if 'shared_back_axes' in job:
        require(isinstance(shared,list) and shared and _independent_sides(job,axes),'共用反面支承需独立侧向通孔')
    expected=placements(context,axes,job.get('separate',()),ordered=ordered,shared_back_axes=shared)
    require(expected and len(expected)==len(visits),'装夹方案变化')
    for (axis,plate,visit,_),want in zip(visits,expected):
        require((axis,plate,visit)==(want['axis'],want['support'],want['station']),
                '装夹顺序、转位方向或支承与机床条件不符')
    if job.get('strategy')=='opposed':
        require([f['axis'] for f in expected]==[Z,BACK],'正反面加工缺少对应方向或次序变化')
    if channel_pair.active(job):
        side,rear=direction(job.get('side')),direction(job.get('rear'))
        separate={direction(v) for v in job.get('separate',())}
        order={f['axis']:f['station'] for f in expected}
        require(side in machine.SIDES and rear==tuple(-x for x in side) and {side,rear}<=separate
                and order[rear]<order[side],
                '圆底槽两面需分别另装')
    return expected


def _large_radial(item):
    return item['kind']=='radial_through_bore' and item['dimensions']['diameter_mm']>=16


def _check_hole_partition(job):
    """Keep each hole in its original route and order before assigning stage IDs."""
    expected={'holes':[],'large':[],'flat':[]}
    strategy=job.get('strategy')
    for item in job['items']:
        kind=item['kind']
        if strategy=='prismatic' and kind in DRILLS:
            group='large' if _large_radial(item) else 'holes'
        elif strategy=='channel' and kind not in ('filleted_slot','exterior_inclined_plane'):
            group='holes'
        elif strategy=='opposed' and kind in ('stepped_through_bore','countersunk_through_bore'):
            group='large'
        elif strategy=='opposed' and kind=='indexed_cone_bore':group='holes'
        elif strategy=='opposed' and kind=='back_blind_bore':group='flat'
        else:continue
        expected[group].append(item['feature_id'])
    for group,keys in expected.items():
        require(len(keys)==len(set(keys)) and keys==[v.get('feature_id') for v in job.get(group,())],
                '装夹计划孔组有遗漏、重复、错分或顺序变化')


def _entry_dimensions(item, dims=None):
    """Bind a witnessed front mouth, leaving P4 to recover XY from the NX face."""
    from WorkbenchAccess import finite, point3
    d=item.get('dimensions',{}) if dims is None else dims
    if 'entry_center_mm' not in d or 'access_axis' in d:return d
    layers=d.get('axial_segments')
    require(item.get('kind')=='through_bore' and isinstance(layers,list) and len(layers)==1
            and type(d.get('segments')) is int and d['segments']==1
            and not any(k in d for k in ('observed_axes','native_basis','end_center_mm'))
            and not any(d.get(k) for k in ('cone_face_tags','shoulder_face_tags','crossing_face_tags')),
            '缺少可独立复核的正面通孔入口方向')
    seg=layers[0]
    require(isinstance(seg,dict) and type(seg.get('face_tag')) is int and seg['face_tag']>0
            and [seg['face_tag']]==d.get('seed_face_tags')==item.get('face_tags')
            and all(finite(seg.get(k)) for k in ('top_z','bottom_z','depth','diameter'))
            and finite(d.get('depth_mm')) and finite(d.get('diameter_mm'))
            and seg['diameter']==d['diameter_mm']>0 and seg['depth']==d['depth_mm']>0
            and point3(d['entry_center_mm'])[2]==seg['top_z']>seg['bottom_z']
            and abs(seg['top_z']-seg['bottom_z']-seg['depth'])<1.e-6,
            '正面通孔入口与原始圆柱孔段不一致')
    return dict(d,access_axis=Z)


def _entry_signature(d):
    """Normalize only the representation, never reverse the selected mouth."""
    from WorkbenchAccess import point3
    if 'entry_center_mm' not in d:return None
    require(isinstance(d.get('observed_axes',()),(list,tuple)),'孔口观察方向无效')
    return (direction(d.get('access_axis')),point3(d['entry_center_mm']),d.get('depth_mm'),
            point3(d['end_center_mm']) if 'end_center_mm' in d else None,
            d.get('entry_face_tag'),d.get('exit_face_tag'),d.get('native_basis'),
            tuple(sorted(direction(v) for v in d.get('observed_axes',()))))


def _check_features(lookup,job):
    """Compare source feature IDs and declared entry axes, not display text."""
    if 'items' not in job and 'items' not in lookup:return
    require(isinstance(lookup.get('items'),list) and isinstance(job.get('items'),list),
            '多面装夹缺少原始或已分配的特征')
    source=[v for v in lookup['items'] if v.get('level')!='REF']
    keys=[v.get('feature_id') for v in source]
    require(keys and all(isinstance(k,str) and k for k in keys) and len(keys)==len(set(keys))
            and keys==[v.get('feature_id') for v in job['items']],'装夹计划的特征范围或顺序变化')
    _check_hole_partition(job)
    axes={direction(a) for a in job['axes']}
    for original,item in zip(source,job['items']):
        old=original['dimensions']
        new=item['dimensions']
        refined=job.get('strategy')=='opposed' and new.get('native_basis')=='full_ring_chain'
        if not refined:
            require(original.get('kind')==item.get('kind') and original.get('face_tags')==item.get('face_tags'),
                    '原特征类别或面集合变化')
        if 'access_axis' in old:
            require(direction(old['access_axis'])==direction(new.get('access_axis')),'特征入口方向变化')
        elif 'access_axis' in new:
            # Opposed stepped ports can acquire a +Z entrance from the full
            # ring chain. Recheck the route before accepting that refinement.
            require(refined and direction(new['access_axis'])==Z,'缺少原始特征入口方向')
        if not refined and ('entry_center_mm' in old or 'entry_center_mm' in new):
            require(_entry_signature(_entry_dimensions(original))==_entry_signature(_entry_dimensions(item)),
                    '原特征入口、出口或观察证据变化')
        if not refined and item['kind'] in DRILLS:
            require(old.get('axial_segments')==new.get('axial_segments'),'原圆柱孔段变化')
    by_id=dict(zip(keys,job['items']))
    for item in [*job.get('holes',()),*job.get('large',()),*job.get('flat',())]:
        ref=by_id.get(item.get('feature_id'))
        require(ref and ref['kind']==item['kind'] and ref.get('face_tags')==item.get('face_tags'),
                '孔加工与原特征不一致')
        dims=item['dimensions']
        require(_entry_signature(_entry_dimensions(item))==_entry_signature(_entry_dimensions(ref)),
                '孔组与原特征入口不一致')
        require(dims.get('axial_segments')==ref['dimensions'].get('axial_segments'),'孔组与原圆柱孔段不一致')
        if 'access_axis' in dims or 'access_axis' in ref['dimensions']:
            require(direction(dims.get('access_axis'))==direction(ref['dimensions'].get('access_axis')) in axes,
                    '孔加工入口缺少对应装夹方向')


def _check_mcs(plan,job,required):
    """Check the original setup contract before constructing any local frame."""
    import xc_setup_binding as binding
    from WorkbenchAccess import point3
    cfg=plan.get('config') or {}
    saved=cfg.get('setup_binding') or {}
    if not (required or 'contract' in saved or 'mcs_origin' in saved or 'mcs_origin' in cfg or 'origin' in job):
        return False
    binding.validate_request(saved)
    analysis=plan.get('analysis') or {}
    origin=point3(saved.get('mcs_origin'))
    body=saved.get('body')
    require(isinstance(body,dict) and saved['mcs_tag']>0 and saved['part_tag']==analysis.get('part_tag') and
            type(body.get('tag')) is int and body['tag']==analysis.get('body_tag') and
            body.get('bounds')==analysis.get('bounds') and
            type(saved['fixture_offset']) is int and type(cfg.get('fixture_offset')) is int and
            saved['fixture_offset']==cfg['fixture_offset'] and origin==point3(cfg.get('mcs_origin')),
            'MCS、工件或夹具偏置与原装夹绑定不一致')
    copies=[]
    if 'ui_config' in plan:copies.append(plan['ui_config'])
    if 'workbench_binding' in plan:copies.append((plan['workbench_binding'] or {}).get('setup'))
    for copy in copies:
        require(isinstance(copy,dict) and copy.get('setup_binding')==saved and
                type(copy.get('fixture_offset')) is int and copy['fixture_offset']==saved['fixture_offset'] and
                point3(copy.get('mcs_origin'))==origin,'界面、工作台与计划的 MCS 或装夹绑定不一致')
    if 'origin' in job or any('guard_tag' in f for f in job['fixtures']):
        require(point3(job.get('origin'))==origin,'保存的多面 MCS 原点已变化')
    return True


def _parametric_scan(scan,*,inclined):
    # xc_nx_features.inclined_queries serializes its sole pass as query.
    # The six main scans and older full-mode snapshots use modes.
    if 'query' in scan:
        if not inclined or 'modes' in scan:return False
        modes=[scan['query']]
    else:modes=scan['modes']
    return [m['status'] for m in modes if m.get('mode')=='Parametric']==['ok']


def verify_entrances(plan,items,*,opposed_ports=()):
    """Replay the existing geometric entrance selector on the frozen NX observations."""
    import WorkbenchAccess as access
    import xc_nx_classification as classification
    import xc_nx_regions as nr
    import xc_nx_bore_groups as groups
    axial='nx_axis_and_end_planes'
    planes=('radial_through_bore','back_blind_bore',*access.INCLINED)
    holes=[item for item in items if item['kind'] in
           (*planes,*access.TYPES,'indexed_stepped_bore','intersecting_cone_bore')]
    if not holes and not opposed_ports:return
    report=plan.get('nx_feature_recognition') or {}
    require(report.get('status')=='ok' and report.get('restored') is True and
            (plan.get('analysis') or {}).get('units')=='mm',
            '多面孔缺少已恢复的原始 NX 观察')
    source={}
    try:
        body=nr.Body(plan['analysis'])
        tags={t for v in holes for t in v['face_tags']}
        require(not any(t.get('face_tag') in tags for t in report.get('threads',())),
                '原始孔口存在螺纹，需复核加工路线')
        if opposed_ports:
            source_items={v['feature_id']:v for v in plan['process_lookup']['items'] if v.get('level')!='REF'}
            for port in opposed_ports:
                original=mouth_port(source_items[port['feature_id']],body.faces,body.edges,body.a['bounds'][5])
                require(original and original['kind']==port['kind'] and original['face_tags']==port['face_tags']
                        and original['dimensions']==port['dimensions'],'台阶孔入口或出口与原始同轴环不符')
        if any(v['kind'] in planes for v in holes):
            # The classifier appends supplement IDs, so give it a private inventory.
            found=[]
            classification._uncovered_bores(body,dict(report,face_inventory={'supplement_ids':[]}),
                                             found,{'hole':{}})
            for v in found:
                source[v['kind'],tuple(sorted(v['face_tags']))]=v['descriptor']
        if any(v['kind'] not in planes for v in holes):
            for tags,kind,d in groups.recognize(body,report):
                source[kind,tuple(sorted(tags))]=d
        for item in holes:
            tags=tuple(sorted(item['face_tags']))
            original=source.get((item['kind'],tags))
            dims=item['dimensions']
            require(original and _entry_signature(original)==_entry_signature(dims) and
                    original['seed_face_tags']==dims['seed_face_tags'] and
                    original['nx_envelope_mm']==dims['nx_envelope_mm'] and
                    original['diameter_mm']==dims['diameter_mm'],'孔口与原始面、扫描或选定方向不符')
            axis=direction(dims['access_axis'])
            access.bore_entry(item['kind'],dims,axis)
            if original.get('native_basis')!=axial:continue
            # A cylinder's own parameter direction is unsigned. ORIENTATION_D
            # is the inward drilling direction, opposite to the tool vector.
            inclined=item['kind'] in access.INCLINED
            scans=report.get('inclined_queries',()) if inclined else report['other_directions'].values()
            matched=[o['parameters']['values'] for s in scans if s.get('status')=='ok' and
                     s.get('restored') is True and direction(s.get('direction'))==axis
                     and _parametric_scan(s,inclined=inclined)
                     for g in s['features'] if tuple(sorted(g['face_tags']))==tags
                     for o in g['observations'] if o['mode']=='Parametric' and o['type'] in original['native_types']]
            require(len(matched)==1 and math.dist(direction([matched[0][k+'_ORIENTATION_D'] for k in 'XYZ']),
                    tuple(-x for x in axis))<machine.EPS,'NX 孔深方向与选定刀轴不符')
    except (TypeError,KeyError,IndexError,AttributeError,ArithmeticError) as exc:
        raise ValueError('原始孔口、端面或定轴扫描证据不完整') from exc


def verify_plan(plan,job,*,for_generation=False):
    """Check the selected machine, feature entries and route-specific setup order."""
    lookup=plan.get('process_lookup')
    require(isinstance(lookup,dict),'缺少多面装夹计划')
    expected=verify_layout(lookup.get('context'),job)
    _check_features(lookup,job)
    if for_generation and job.get('strategy')=='prismatic' and not job.get('web'):
        # A truncated saved job can retain the front and through-hole rows
        # while silently dropping the rear stock and both shoulder roots.
        require(not web_directions(plan),'腹板或肩根缺少独立加工方向，请刷新多面排程')
    if channel_pair.active(job):
        analysis=plan.get('analysis') or {}
        require(analysis.get('faces') and analysis.get('bounds'),'独立端孔缺少原始面或边界')
        faces={f['tag']:f for f in analysis['faces']}
        end=channel_pair.end_drilling(job,faces,analysis['bounds'])
        if end is not None:
            frames={f['axis']:f for f in expected}
            side=frames[direction(job['side'])]
            require(end in frames and frames[end]['support']==end and frames[end]['station']>side['station']
                    and end in {direction(v) for v in job['separate']},'端孔需在流道侧面精修后独立装夹')
    shared='shared_back_axes' in job
    if _check_mcs(plan,job,for_generation or shared) or 'nx_feature_recognition' in plan:
        require(not (plan.get('nx_feature_recognition') or {}).get('threads'),'多面孔螺纹条件变化')
        verify_entrances(plan,(v for group in ('holes','large','flat') for v in job.get(group,())),
                         opposed_ports=job['large'] if job.get('strategy')=='opposed' else ())
    if shared:
        # Rebuild the first-support obstruction and all candidate clearances
        # from the current catalog. Don't recurse into verification of fixtures.
        bare={k:v for k,v in job.items() if k not in ('fixtures','shared_back_axes')}
        holes=hole_jobs(plan,bare,{f['tag']:f for f in plan['analysis']['faces']})
        ctx=lookup['context']
        front=placements(ctx,job['axes'])
        blocked=_obstructed(front,holes,plan['analysis']['bounds'])
        back=_shared_back(plan,bare,front,holes,blocked)
        require(back==[direction(a) for a in job['shared_back_axes']] and
                blocked-set(back)=={direction(a) for a in job['separate']} and
                not _obstructed(expected,holes,plan['analysis']['bounds']),'共用反面支承或刀具余隙已变化')
    return expected


def component(r):
    return _component(r)


def web_directions(r):
    """Evidence-only fallback for a web rejected during station allocation.

    Keep the same face, shoulder, allowance and tool checks as the main
    route. Never generate a substitute job under a more permissive machine.
    """
    try:return _component(r,web_only=True) or ()
    except (KeyError,TypeError,ValueError,IndexError,OverflowError,OSError):return ()


def _component(r,*,web_only=False):
    a=r.get('analysis')or {}
    q=r.get('process_lookup')or {}
    m=(r.get('face_review')or {}).get('coverage')or {}
    c=r.get('config') or {}
    block=(c.get('setup_binding') or {}).get('blank')or {}
    report=r.get('nx_feature_recognition')or {}
    if ('machine' not in (q.get('context') or {}) or not m or
        (q.get('tool_library') or {}).get('sha256')!=catalog.V9 or r.get('queue_edit_base') or c.get('face_policy')
        or a.get('units')!='mm' or report.get('status')!='ok' or not report.get('restored') or report.get('threads')
        or block.get('kind')!='auto_block' or abs(block['offsets']['NegativeZ'])>.00001
        or not all(0<=v<=1.00001 for v in block['offsets'].values())
        or c.get('automatic_hole_method','mixed')!='mixed' or c.get('automatic_rough_family','mixed')!='mixed'):return
    items=[v for v in q['items'] if v['level']!='REF']
    if web_only and (not m.get('unassigned') or m.get('questions') or
                     any(v.get('kind') not in FLOORS|DRILLS for v in items)):return
    if m.get('questions') or any(v['kind']=='stepped_through_bore' for v in items):
        if not items or any(v.get('thread_data') for v in items):return
        ids={v['feature_id']for v in items}
        if ids!={x['id'] for x in m['records']}|set(m.get('questions',[])) or len(ids)!=len(items):return
        try:return opposed(r,items,m)
        except (KeyError,TypeError,ValueError,IndexError):return
    if (not items or any(v.get('thread_data') for v in items) or
        {v['feature_id']for v in items}!={x['id'] for x in m['records']} or len(items)!=len(m['records'])):return
    kinds={v['kind'] for v in items}
    if 'indexed_stepped_bore' in kinds and not m['unassigned']:
        return channel(r,items,{f['tag']:f for f in a['faces']})
    if kinds-FLOORS-DRILLS or 'radial_through_bore' not in kinds:return
    wall={f['tag']:f for f in a['faces']}
    holes=[]
    floors=[]
    large=[]
    for v in items:
        kind=v['kind'];dim=v['dimensions']
        if kind in FLOORS:
            if v['state']!='csv' or not v.get('stages') or not dim.get('seed_face_tags'):return
            if any(wall[f]['uf_type']!=22 or math.dist(wall[f]['normal'],Z)>1.e-6 for f in dim['seed_face_tags']):return
            floors.extend(dim['seed_face_tags'])
        elif kind in DRILLS:
            axis=tuple(dim.get('access_axis',Z))
            if kind=='radial_through_bore':
                if (dim.get('native_basis')!='nx_axis_and_end_planes' or axis[2]!=0 or len(v['face_tags'])!=1
                        or abs(dim['depth_mm']-dim['nx_envelope_mm'])>1.e-6):return
                if _large_radial(v):
                    large.append(v)
                    continue
            if dim['diameter_mm']<=0 or dim['diameter_mm']>10 or dim['depth_mm']<=0:return
            holes.append(v)
    if not holes:return
    side={tuple(v['dimensions']['access_axis'])for v in items if v['kind']=='radial_through_bore'}
    if not side or (large and len(side)>1) or (floors and (large or m['unassigned'])):return
    if m['unassigned']:
        # A web with an open shoulder and external corner breaks. Do not convert
        # concave cylinders, oblique holes or a freeform patch to outer stock.
        if not large or len(side)!=1:return
        for t in m['unassigned']:
            f=wall[t]
            if f['uf_type']==16 and f['sense']==1 and abs(f['direction'][2])<1.e-6:continue
            if f['uf_type']==22 and (abs(f['normal'][2])<1.e-6 or abs(f['normal'][2])>1-1.e-6):continue
            return
    elif not floors:return
    shell_groups={}
    for t in m['unassigned']:
        f=wall[t]
        if f['uf_type']==16:label='外凸圆弧'
        elif abs(f['normal'][2])>.999999:label='台肩底面'
        elif max(map(abs,f['normal']))<.999999:label='外缘斜面'
        elif abs(sum(x*y for x,y in zip(f['normal'],next(iter(side)))))>.999999:label='腹板面'
        else:label='外轮廓侧壁'
        shell_groups.setdefault(label,[]).append(t)
    axes=[Z]+sorted(side)
    job=dict(strategy='prismatic',items=items,holes=holes,large=large,floors=floors,
             shell=list(m['unassigned']),shell_groups=shell_groups)
    layout=web.plan(r,job,side)
    if layout:
        web.tools(layout,p4.mills(q['tool_library']))
        job['web']=layout
        axes=web.axes(layout)
    if web_only:return axes if layout else ()
    if floor_pair.eligible(job):
        _,job['bulk']=floor_pair.plan(r,job,p4.mills(q['tool_library']))
    return plan_stations(r,job,axes)


def mouth_port(v,faces,edges,top):
    """Trace closed coaxial rings from the stock face to a rear exit plane."""
    d=v['dimensions']
    segs=d['axial_segments']
    if len(segs)!=(1 if v['kind']=='countersunk_through_bore' else 2):return
    if len(set(d['seed_face_tags']))!=len(segs) or {s['face_tag']for s in segs}!=set(d['seed_face_tags']):return
    xy=faces[segs[0]['face_tag']]['point'][:2]
    def ends(tag,typ):
        f=faces[tag]
        if (f['uf_type']!=typ or f['sense']!=-1 or abs(f['direction'][2])<.999999
                or len(f['edge_tags'])!=2 or math.dist(xy,f['point'][:2])>1.e-5):return
        rings=[]
        for k in f['edge_tags']:
            e=edges[k];arc=e.get('arc_geometry')
            if (not arc or abs(abs(arc['sweep_radians'])-2*math.pi)>1.e-5 or abs(arc['axis'][2])<.999999
                    or math.dist(arc['center'][:2],xy)>1.e-5 or tag not in e['face_tags']
                    or len(set(e['face_tags']))!=2):return
            other,=set(e['face_tags'])-{tag}
            rings.append((arc['center'][2],2*arc['radius'],other))
        return sorted(rings,reverse=True)
    previous=None
    for j,s in enumerate(segs):
        t=s['face_tag']
        pair=ends(t,16)
        if not pair:return
        (z,diam,up),(end,bore,down)=pair
        if (max(abs(z-s['top_z']),abs(end-s['bottom_z']),abs(diam-bore),abs(diam-s['diameter']))>1.e-5
                or z<=end or diam<2.6 or diam>16):return
        if previous is None:
            cone=up
            rim=ends(cone,17)
            if not rim or abs(faces[cone]['radius2']-math.pi/4)>1.e-5:return
            (entry,outer,front),(neck,small,inner)=rim
            if (inner!=t or abs(neck-z)>1.e-5 or abs(small-diam)>1.e-5 or abs(entry-top)>1.e-5
                    or not 0<entry-z<=1.00001 or abs(outer-diam-2*(entry-z))>1.e-5
                    or faces[front]['uf_type']!=22 or math.dist(faces[front]['normal'],Z)>1.e-5):return
        elif (up!=previous or [up]!=d['shoulder_face_tags'] or faces[up]['uf_type']!=22 or
              len(faces[up]['edge_tags'])!=2 or math.dist(faces[up]['normal'],Z)>1.e-5
              or abs(z-prev_end)>1.e-5 or diam>=prev_diam):return
        previous,prev_end,prev_diam=down,end,diam
    if (faces[down]['uf_type']!=22 or math.dist(faces[down]['normal'],BACK)>1.e-5 or
            abs(faces[down]['point'][2]-end)>1.e-5 or abs(d['diameter_mm']-diam)>1.e-5):return
    if set(v['face_tags'])-{cone,*d['seed_face_tags'],*d['shoulder_face_tags']}:return
    return dict(v,kind='stepped_through_bore' if len(segs)==2 else v['kind'],
                label='带倒角台阶通孔' if len(segs)==2 else '带倒角通孔',
                face_tags=sorted(set(v['face_tags'])|{cone}),
                dimensions=dict(d,access_axis=list(Z),entry_center_mm=xy+[entry],exit_face_tag=down,
                                cone_face_tags=[cone],depth_mm=entry-end,native_basis='full_ring_chain'))

def opposed_partition(a,m,job):
    """Assign each face once after the full rings are proven. Keep raw evidence intact."""
    from WorkbenchFeatureMap import outer
    faces={f['tag']:f for f in a['faces']}
    primary=[t for item in job['items'] for t in item['face_tags']]
    require(len(faces)==len(a['faces'])==m['total_faces'] and
            all(item['face_tags'] for item in job['items']) and len(set(primary))==len(primary),
            '正反面特征缺少实体面或有重复归属')
    owned=set(primary)
    pending=set(m['unassigned'])
    proven={t for port in job['large'] if port['dimensions'].get('native_basis')=='full_ring_chain'
            for t in port['face_tags']}
    require(len(pending)==len(m['unassigned']) and (owned & pending)<=proven,'非孔口面归属冲突')
    pending-=owned
    refs={}
    for ref in m['references']:
        t=ref['tag']
        direction=outer(faces[t],a['bounds'])
        require(direction and ref['direction']==direction and t not in refs,'基准面方向或归属异常')
        refs[t]=direction
    require(not (refs.keys() & (owned|pending)) and (owned|pending|refs.keys())==set(faces),
            '正反面分区与外侧基准面未完整覆盖实体')
    job['references']=[dict(tag=t,direction=refs[t]) for t in sorted(refs)]
    job['shell']=sorted(pending)
    return pending


def sharp_floors(tags,faces,edges):
    """Bound the fillet left by a flat cutter in a planar corner made of two lines."""
    from collections import defaultdict
    import math
    sharp=[]
    for t in tags:
        legs=defaultdict(list)
        for eid in faces[t]['edge_tags']:
            e=edges[eid]
            if not e.get('linear') or len(e.get('vertices',[]))!=2:continue
            a,b=e['vertices'];l=math.dist(a,b)
            if l<.05:continue
            for p,q in ((a,b),(b,a)):
                legs[tuple(round(x,5) for x in p)].append(([(y-x)/l for x,y in zip(p,q)],l))
        for pair in legs.values():
            if len(pair)!=2:continue
            # Treat convex corners conservatively until cut-area geometry is verified.
            (a,la),(b,lb)=pair
            sine=math.dist(a,b)/2
            # For short strokes (both adjacent legs within three diameters)
            # allocate at most half the fine offset to the uncut corner.
            # r*(csc(theta/2)-1) is the cutter-radius setback on the bisector.
            # Do not apply a wider tolerance to long strokes or curved ends.
            budget=(.03 if max(la,lb)<=3*.2 else .06)-.005
            if sine<.1/(.1+budget):
                sharp.append(t)
                break
    return sorted(sharp)


def removal_plan(faces,job,mills,cfg,bounds):
    """Rank stock cutters by a pass-length proxy, not by the tool's name.

    This is a conservative shortlist for V9 opposed work, not a proof of
    accessibility. Workpiece checking and the actual intermediate IPW decide
    which areas need a further cut. X/Y spans only bound available width.
    """
    amounts=stock_policy.opposed(cfg,job)
    sx,sy,h=[bounds[i+3]-bounds[i] for i in range(3)]
    reach=h+cfg['stock_top']
    zones=[(max(sx,sy),min(sx,sy),cfg['stock_top'])]
    for tag in job['floors']+job['rear_faces']:
        box=faces[tag]['bounds']
        width,length=sorted(box[i+3]-box[i] for i in (0,1))
        depth=bounds[5]-box[2] if tag in job['floors'] else box[2]-bounds[2]
        if min(width,length,depth)>0:zones.append((length,width,depth))
    options=[]
    for reserve in amounts:
        # Don't increase stock on a shallow relief or on a top-only skim.
        if reserve>=1. and (len(zones)==1 or any(depth<=reserve+1.e-5 for _,_,depth in zones[1:])):
            continue
        for d in (6,8,10):
            picks=[t for t in mills if t['sourcekind']=='flat' and t['name']=='D%d-粗'%d
                   and t['selected_id'].startswith(catalog.V9+':')
                   and abs(t['dimensions_mm']['D']-d)<1.e-6 and t['dimensions_mm']['R']==0
                   and reach<=t['dimensions_mm']['FL']<=t['dimensions_mm']['L']]
            if len(picks)!=1:continue
            # Reserve an extra radial lead on closed floors. Avoid forcing a large
            # bulk cutter into a narrow feature simply to save passes on the top.
            if any(width<1.5*d+2*reserve for _,width,_ in zones[1:1+len(job['floors'])]):continue
            require(stock_policy.finite(cfg['stepover']),'开粗步距无效')
            step=min(cfg['stepover'],d*.5)
            require(step>0,'开粗步距无效')
            ap=cfg.get('depth_per_cut',d*.5)
            require(stock_policy.finite(ap) and ap>0,'开粗层深无效')
            ap=min(ap,d*.5)
            length=sum((l+d)*max(1,math.ceil((w-d)/step)+1)*math.ceil(depth/ap)
                       for l,w,depth in zones if depth>0)
            options.append((length,d,picks[0],ap))
        if options:break
    require(options,'没有符合开粗范围和刃长的刀具')
    distance,_,tool,ap=min(options,key=lambda v:(v[0],-v[1]))
    return tool,dict(rough=tool['name'],finish='D6-精',allowance=reserve,stepdown=ap,
                     estimates_mm={t['name']:round(cost,3) for cost,_,t,_ in options})


def simulation_rates(cutter,cfg):
    """Stationary NX timing comparison only. Preserve non-default feed sets."""
    keys=('spindle_rpm','cut_feed','approach_feed','retract_feed')
    if tuple(cfg.get(k) for k in keys)!=(3000.,600.,150.,600.):return {}
    # Reference envelope for this V9 flat-mill family. Do not propagate the
    # high-feed adaptive example to a cavity path or to a micro end mill.
    rpm_feed={'D10-粗':(8000.,2000.),'D6-精':(6000.,1000.),'D2-精':(9000.,1000.)}
    if cutter not in rpm_feed:return {}
    rpm,feed=rpm_feed[cutter]
    return dict(spindle_rpm=rpm,cut_feed=feed,approach_feed=feed/4,retract_feed=feed)


def opposed(r,items,m):
    """Bounded front/rear milling with conical blind drills and milled seats."""
    a=r['analysis']
    kinds={v['kind']for v in items}
    if not kinds.intersection({'stepped_unknown_bore','stepped_through_bore'}):return
    if 'mv_open' not in kinds:return
    if kinds-{'stepped_unknown_bore','stepped_through_bore','countersunk_through_bore','indexed_cone_bore','back_blind_bore',
              'mv_open','mv_slot','planar_region','single_island_floor','closed_profile_pocket'}-FLOORS:return
    if {i['feature_id']for i in items if i['kind']=='stepped_unknown_bore'}!=set(m.get('questions',[])):return
    faces={f['tag']:f for f in a['faces']}
    edges={e['tag']:e for e in a['edges']}
    z0,top=a['bounds'][2::3]
    if not 0<top-z0<=25:return
    ports=[];holes=[];marks=[];floors=[];rear=[];flat=[]
    for v in items:
        k=v['kind'];d=v['dimensions'];axis=tuple(d.get('access_axis',Z))
        if axis not in (Z,BACK):return
        if k in ('stepped_unknown_bore','stepped_through_bore','countersunk_through_bore'):
            port=mouth_port(v,faces,edges,top)
            if not port:return
            ports.append(port)
        elif k=='indexed_cone_bore':
            if not d.get('cone_face_tags') or d.get('crossing_face_tags') or not d.get('entry_center_mm'):return
            holes.append(v)
        elif k=='back_blind_bore':
            if axis!=BACK or not d.get('bottom_face_tags') or d['diameter_mm']<2.6 or d['depth_mm']>8.:return
            flat.append(v)
        else:
            seed,=d['seed_face_tags']
            f=faces[seed]
            if f['uf_type']!=22 or math.dist(f['normal'],axis)>1.e-5:return
            if axis==Z and 0<top-f['point'][2]<=.30001:
                # Restrict the micro cutter to shallow, enclosed features.
                # A top loop on a free edge or a deeper neighbour is not a glyph.
                if max(f['bounds'][j+3]-f['bounds'][j] for j in (0,1))>12:return
                if not f['edge_tags']:return
                for e in f['edge_tags']:
                    other,=set(edges[e]['face_tags'])-{seed}
                    side=faces[other]
                    if (side['uf_type'] not in (16,20,22) or abs(side['normal'][2])>1.e-5
                            or side['bounds'][2]<top-.30001 or side['bounds'][5]<top-1.e-5):return
                marks.append(v['feature_id'])
            elif k in FLOORS|{'mv_open','mv_slot'}:
                (floors if axis==Z else rear).append(seed)
            else:return
    if not floors or not rear or not holes:return
    if len({v['dimensions']['exit_face_tag']for v in ports} & set(rear))==0:return
    # Supplement disconnected back ledges from actual through exits and planar terraces.
    back_faces=sorted(t for t,f in faces.items() if f['uf_type']==22 and math.dist(f['normal'],BACK)<1.e-5
                      and z0+.001<f['point'][2]<top and len(f['edge_tags'])>2)
    replaced={v['feature_id']:v for v in ports}
    job=dict(strategy='opposed',items=[replaced.get(v['feature_id'],v) for v in items],holes=holes,
             large=ports,flat=flat,marks=marks,floors=floors,rear_faces=back_faces,shell=[],shell_groups={})
    engraving={t for v in items if v['feature_id'] in marks for t in v['dimensions']['seed_face_tags']}
    job['marking_floors']=sorted(engraving)
    job['sharp_marks']=sharp_floors(engraving,faces,edges)
    if any(top-faces[t]['bounds'][2]>.25 for t in job['sharp_marks']):return
    job['marking_faces']=sorted(engraving|{t for e in edges.values()if engraving.intersection(e['face_tags'])
                                         for t in e['face_tags'] if faces[t]['bounds'][2]>=top-.30001})
    job['bevels']=sorted(t for t,f in faces.items() if f['uf_type'] in (17,22)
                          and abs(f['normal'][2]-math.sqrt(.5))<1.e-5
                          and .001<f['bounds'][5]-f['bounds'][2]<=1.5)
    # A pocket chamfer ending against a transverse wall leaves an inside corner.
    # The cutter for open bevels cannot reach that intersection at full radius.
    job['inside_bevels']=[]
    for t in job['bevels']:
        f=faces[t]
        if f['uf_type']!=22 or top-f['bounds'][2]>5.9 or f['bounds'][5]>=top-.001:continue
        neighbours=[faces[u]for e in f['edge_tags']for u in edges[e]['face_tags']if u!=t]
        if any(v['tag'] in floors for v in neighbours) and any(
              v['uf_type']==22 and abs(v['normal'][2])<1.e-6 and
              abs(sum(x*y for x,y in zip(f['normal'],v['normal'])))<1.e-6 and
              v['bounds'][5]>f['bounds'][5]+.001 for v in neighbours):
            job['inside_bevels'].append(t)
    # Keep the raw recognition report. Account separately for the surfaces
    # that only become attributable after both directions have been reconciled.
    missing=opposed_partition(a,m,job)
    masks=[('浅凹区与字槽',set(job['marking_faces'])),
           ('入口及内轮廓斜面',set(job['bevels'])),
           ('反面台阶',set(back_faces))]
    for label,tags in masks:
        owned=missing & tags
        if owned:job['shell_groups'][label]=sorted(owned)
        missing-=owned
    for t in sorted(missing):
        f=faces[t]
        if f['uf_type'] not in (16,22) or abs(f['normal'][2])>1.e-6:return
        if f['uf_type']==16 and (abs(f['direction'][2])<.999999 or len(f['edge_tags'])<3):return
        job['shell_groups'].setdefault('直壁与外形',[]).append(t)
    tool,bulk=removal_plan(faces,job,p4.mills(r['process_lookup']['tool_library']),r['config'],a['bounds'])
    job['open_back']=open_terraces(a,job,cutter(p4.mills(r['process_lookup']['tool_library']),6)['dimensions_mm']['D'])
    job.update(bulk=bulk,trial_rates={k:v for k in (tool['name'],'D6-精','D2-精')
                                     if (v:=simulation_rates(k,r['config']))})
    return plan_stations(r,job,[Z,BACK])

def _obstructed(frames,holes,bounds):
    """Check all stages on their actual supports, including the proposed remount.

    An invalid envelope is missing evidence, never a reason to invent another
    setup. Only an indexed cardinal side can fall back to a dedicated guard.
    """
    import WorkbenchAccess as access
    supports={direction(f['axis']):direction(f['support']) for f in frames}
    sections={}
    blocked=set()
    for item,segment,stages in holes:
        axis=direction(segment['axis'])
        require(axis in supports and stages,'孔加工缺少装夹或工步')
        dims=item.get('dimensions',{})
        if 'access_axis' in dims:
            require(direction(dims['access_axis'])==axis,'孔口与工步方向不同')
        entry=_center(segment)
        if 'entry_center_mm' in dims:
            require(access.bore_entry(item.get('kind'),_entry_dimensions(item),axis)==entry,'工步使用了错误的孔口')
        support=supports[axis]
        for sg,sub,tool,depth in stages:
            require(direction(sg['axis'])==axis,'同孔工步方向不一致')
            require(_center(sg)==entry,'同孔工步的入口中心不一致')
            if 'backing' in sg:require(direction(sg['backing'])==support,'孔段支承不一致')
            # Circular milling is checked by its own path/seat validation.
            if sub=='HOLE_MILLING':
                require(axis==support,'缺少转位圆铣的支承余隙证据')
                continue
            key=tool['selected_id']
            size=tool['dimensions_mm']
            require(isinstance(key,str) and key and access.finite(size['L']) and
                    access.finite(size['FL']) and size['FL']<=size['L'],'刀具身份或长度待核')
            identity=(size['D'],size['FL'],size['L'],tool.get('stickout'),tool.get('shank'))
            if key not in sections:
                sections[key]=(identity,access.assembly(tool)['holder_sections'])
            previous,holder=sections[key]
            require(identity==previous,'同一刀具的尺寸或伸出量不一致')
            gap=access.projected_margin(axis,sg['center'],depth,size['D'],size['FL'],holder,bounds,
                                        support,shank=tool.get('shank'))
            if gap<=.001:
                require(axis!=support and axis in machine.SIDES,'当前装夹刀柄或刀具包络余隙不足')
                blocked.add(axis)
    return blocked


def has_setup_links(*rows):
    """An explicit precedence constraint always takes priority over grouping."""
    return any(part.get(key) for row in rows
               for part in (row,row.get('dimensions') or {},*(row.get('stages') or ()))
               if isinstance(part,dict) for key in ('depends_on','dependencies','predecessors'))


def _independent_sides(job,axes):
    """Only the plain prismatic route has no milling or stock link between sides."""
    if (not floor_pair.eligible(job) or 'web' in job or 'channel_pair' in job or not job.get('items') or
            not job.get('holes') or has_setup_links(job,*job['items'],*job['holes']) or
            any(v.get('kind') not in FLOORS|DRILLS or v.get('thread_data') for v in job['items'])):
        return False
    sides=set()
    for h in job['holes']:
        d=h['dimensions']
        a=direction(d.get('access_axis',Z))
        if a==Z and h['kind'] in ('through_bore','cone_bottom_bore'):continue
        if (a not in machine.SIDES or h['kind']!='radial_through_bore' or h.get('thread_data') or
                d.get('native_basis')!='nx_axis_and_end_planes' or d.get('native_types')!=['STEP1HOLE'] or
                d.get('crossing_face_tags') or d.get('bottom_face_tags') or
                len(h.get('face_tags',()))!=1 or d.get('seed_face_tags')!=h['face_tags'] or
                not d.get('entry_face_tag') or not d.get('exit_face_tag') or d['entry_face_tag']==d['exit_face_tag'] or
                not 0<d.get('diameter_mm',0)<=10 or not 0<d.get('depth_mm',0)==d.get('nx_envelope_mm')):
            return False
        sides.add(a)
    return len(sides)>=2 and {direction(v) for v in axes}==sides|{Z}


def _shared_back(r,job,front,holes,blocked):
    """Combine only complete side batches with a real saving in physical visits.

    The virtual plate test is per stage (including spot and shank). It does
    not reverse the entrance, change the work offset, or clear a real fixture.
    """
    ctx=r['process_lookup']['context']
    if (len(blocked)<2 or has_setup_links(r,r['process_lookup']) or
            not all(machine.reachable(ctx,a,BACK) for a in blocked) or
            not _independent_sides(job,[f['axis'] for f in front])):return []
    a=r['analysis']
    if not any(f.get('uf_type')==22 and tuple(f.get('normal',()))==Z and f.get('point') and
               abs(f['point'][2]-a['bounds'][5])<=machine.EPS for f in a['faces']):return []
    # verify_plan binds the completed candidate to both the current MCS and
    # the original NX observations, including during replay.
    require([v['feature_id'] for v,_,_ in holes]==[v['feature_id'] for v in job['holes']] and
            all([step[1] for step in chain]==list(_DRILL_CHAIN) for _,_,chain in holes),
            '共用支承的孔组或点钻、钻孔工步不完整')
    trial=[dict(f,support=BACK) if f['axis'] in blocked else f for f in front]
    possible=blocked-_obstructed(trial,holes,a['bounds'])
    return sorted(possible) if len(possible)>=2 else []


def _index_order(frames):
    """Minimize adjacent 180° reversals within each support (at most four axes).

    This is an angular proxy, not rotary travel or a machine-axis command.
    Keep the original order on ties and never move a frame between supports.
    """
    from itertools import groupby,permutations
    result=[]
    for _,group in groupby(frames,key=lambda f:f['station']):
        rows=list(group)
        if rows[0]['axis']==Z:result.append(rows.pop(0))
        def reversals(route):
            return sum(a['axis']==tuple(-x for x in b['axis']) for a,b in zip(route,route[1:]))
        result.extend(min(permutations(rows),key=reversals) if len(rows)>2 else rows)
    return result


def plan_stations(r,job,axes):
    ctx=r['process_lookup']['context']
    try:axes=[direction(a) for a in axes]
    except (TypeError,ValueError):return
    original=axes[:]
    linked=has_setup_links(r,r['process_lookup'],job,*job.get('items',()),*job.get('holes',()))
    wall={f['tag']:f for f in r['analysis']['faces']}
    separate=set()
    if channel_pair.active(job):
        separate.update((tuple(job['side']),tuple(job['rear'])))
        end=channel_pair.end_drilling(job,wall,r['analysis']['bounds'])
        if end is not None and end in axes:
            separate.add(end)
            # Only an independent station may move. Do not split the
            # primary longitudinal bores from their existing support.
            axes=[a for a in axes if a!=end]
            axes.insert(axes.index(direction(job['side']))+1,end)
    ordered=bool(job.get('web'))
    frames=placements(ctx,axes,separate,ordered=ordered)
    if not frames:return
    try:
        holes=hole_jobs(r,job,wall)
        blocked=_obstructed(frames,holes,r['analysis']['bounds'])
        shared=_shared_back(r,job,frames,holes,blocked)
        if blocked:
            separate.update(blocked-set(shared))
            frames=placements(ctx,axes,separate,ordered=ordered,shared_back_axes=shared)
            if not frames or _obstructed(frames,holes,r['analysis']['bounds']):return
        if linked and [f['axis'] for f in frames]!=original:return
        if not linked and _independent_sides(job,axes):frames=_index_order(frames)
    except (ValueError,KeyError,TypeError,IndexError,OverflowError,OSError):return
    candidate=dict(job,axes=[f['axis']for f in frames],fixtures=frames,separate=sorted(separate))
    if shared:candidate['shared_back_axes']=shared
    verify_plan(r,candidate)
    job.update(candidate)
    return job

def cutter(mills,d):
    matches=[v for v in mills if v['sourcekind']=='flat' and v['name']=='D%d-精'%d and
             abs(v['dimensions_mm']['D']-d)<1.e-6 and v['dimensions_mm']['R']==0 and
             v['selected_id'].startswith(catalog.V9+':')]
    require(len(matches)==1,'找不到唯一的 V9 平底刀 D%d'%d)
    return matches[0]

def drill(db,d,depth,angle=None):
    picks=[]
    for t in db['tools']:
        if t['family']!='drill' or t['reasons'] or t['sha256']!=db['sha256']:continue
        if abs(t['dimensions_mm']['D']-d)>1.e-6 or t['fields']['2B8']['value']!=2:continue
        a=t['fields']['230']['value']
        # CAD often carries a rounded apex height. Compare linear error at
        # full diameter, not the rounded angle. Never deepen the CAD tip.
        if angle and (abs(a-angle)>.1 or abs(.5*d*(1/math.tan(math.radians(a/2))-1/math.tan(math.radians(angle/2))))>.003):continue
        if a not in (118.,120.,140.):continue
        tip=d*.5/math.tan(math.radians(a*.5))
        if depth+tip+.2<t['dimensions_mm']['FL']:picks.append((t['index'],t,tip,a))
    if picks:
        _,t,tip,a=min(picks,key=lambda v:v[0])
        return dict(t,sourcekind='drill',point_angle=a),tip
    if angle and db['sha256']==catalog.V9:return drill(catalog.supplement_drills(),d,depth,angle)
    if not angle and abs(d-5)<1.e-6 and 32<depth<74:
        return catalog.spec('8712500'),2.5/math.tan(math.radians(70))
    if not angle and abs(d-6)<1.e-6 and 34<depth<115:
        return catalog.spec('8706600'),3/math.tan(math.radians(70))
    raise ValueError('未匹配合适刃长与顶角的钻头 Ø%g 深 %g'%(d,depth))

def channel(r,items,wall):
    """Parallel blind galleries milled before their transverse openings."""
    types={v['kind']for v in items}
    if not {'indexed_stepped_bore','interrupted_through_bore'}<=types:return
    if types-{'indexed_stepped_bore','interrupted_through_bore','indexed_cone_bore',
              'intersecting_cone_bore','cone_bottom_bore','filleted_slot','exterior_inclined_plane'}:return
    axes=[Z]
    through=set()
    longitudinal=set()
    holes=[]
    floors=[]
    for v in items:
        k=v['kind'];d=v['dimensions']
        a=tuple(d.get('access_axis',Z))
        if k=='exterior_inclined_plane':
            if d.get('native_basis')!='uf_exterior_incline' or abs(a[1])>1.e-7:return
            continue
        if k=='filleted_slot':
            if d.get('native_basis')!='horizontal_bottom_cylinder' or d['bottom_radius_mm']<3:return
            floors.extend(d['seed_face_tags'])
            continue
        if k!='cone_bottom_bore':
            if d.get('native_basis')!='nx_directional_bore' or max(map(abs,a))!=1:return
            if abs(d['depth_mm']-d['nx_envelope_mm'])>1.e-5:return
        if k=='indexed_stepped_bore':
            if (abs(a[0])!=1 or not d.get('crossing_face_tags') or len(d.get('bottom_face_tags',[]))!=1 or
                len(d.get('cone_face_tags',[]))!=1 or abs(d['second_diameter_mm']-8)>.0001 or
                abs(d['diameter_mm']-8.8)>.0001 or not 16<d['shoulder_depth_mm']<30 or
                not d['second_start_mm']+4<d['depth_mm']<380):return
            longitudinal.add(a)
        if k=='interrupted_through_bore':
            if a!=(0,1,0) or d['entry_face_tag']==d['exit_face_tag']:return
            through.add(a)
        holes.append(v)
    if not floors or not through or len(longitudinal)!=1:return
    side=next(iter(through))
    axes.extend(sorted(longitudinal))
    axes.extend(sorted({tuple(v['dimensions'].get('access_axis',Z)) for v in holes}-{*axes,BACK,side}))
    rear=tuple(-x for x in side)
    top=[tag for tag,f in wall.items() if f['uf_type']==22 and math.dist(f['normal'],Z)<.00001
         and abs(f['bounds'][2]-r['analysis']['bounds'][5])<.00001]
    rear_faces=[tag for tag,f in wall.items() if f['uf_type']==22 and math.dist(f['normal'],rear)<.00001
                and abs(f['bounds'][1]-r['analysis']['bounds'][1])<.00001]
    if not top or len(rear_faces)!=1 or rear in axes:return
    axes.extend([rear,side])
    if any(direction(v['dimensions'].get('access_axis',Z))==BACK for v in holes):axes.append(BACK)
    job=dict(strategy='channel',items=items,holes=holes,large=[],floors=floors,shell=[],side=side,top=top,rear=rear,rear_faces=rear_faces,
             custom='Ø8 平底单刃深孔钻为定制包络，导向、冷却、刀杆与转速待实物核对')
    pair=channel_pair.plan(r,job)
    if pair:job['channel_pair']=pair
    return plan_stations(r,job,axes)

def gallery(d,faces,db,spot):
    a=d['access_axis'];o=d['entry_center_mm']
    length=d['depth_mm']
    def end(tag):
        box=faces[tag]['bounds']
        return sorted((o[0]-box[i])*a[0] for i in (0,3))
    shoulders=[t for t in d['seed_face_tags'] if abs(faces[t]['radius']*2-d['diameter_mm'])<.0001]
    first,=shoulders
    main=min(set(d['seed_face_tags'])-set(shoulders),key=lambda t:end(t)[0])
    edge=d['shoulder_depth_mm']
    start=d['second_start_mm']
    cone,=d['cone_face_tags']
    bottom,=d['bottom_face_tags']
    require(math.dist(end(first),(0,edge))<.0001 and abs(end(main)[0]-start)<.0001
            and math.dist(end(cone),(edge,start))<.0001 and math.dist(end(bottom),(length,length))<.0001
            and math.dist(faces[bottom]['normal'],a)<.0001 and abs(start-edge-.4/math.tan(math.radians(59)))<.0001,
            '台阶或平底孔段不连续')
    def seg(tag,dia,h):
        return dict(face_tag=tag,center=o,axis=a,diameter=dia,depth=h)
    pilot,tip=drill(db,8.,12.)
    return [(seg(first,8.8,edge),'SPOT_DRILLING',spot,1.),
            (seg(first,8.,12.),'DRILLING',pilot,12.+tip),
            # NX measures a same-diameter continuation from the pilot
            # cylinder end. Keep the independent CLSF target at the mouth.
            (dict(seg(first,8.,length),pilot_cylinder_mm=12.),'DRILLING',catalog.spec('CUSTOM_FLAT_D8'),length),
            (seg(first,8.8,edge),'COUNTERBORING',catalog.spec('A0028_8'),edge+4.4/math.tan(math.radians(59)))]

def seat_plan(pilot,shoulder,tip,mill,depth_per_cut,tolerance):
    """Compare the physical cutter envelope with the straight predrilled bore.

    Spiral is a horizontal, layered cut. A steep entry on solid stock is
    forbidden. The pilot tip itself contributes no usable cylindrical depth.
    """
    d=mill['dimensions_mm']
    tool=d['D']
    inner=pilot['diameter']
    outer=shoulder['diameter']
    require(all(math.isfinite(v) and v>0 for v in
                (inner,outer,tool,d['L'],d['FL'],tip,pilot['depth'],shoulder['depth'],depth_per_cut,tolerance))
            and inner<outer and mill['sourcekind']=='flat' and d['R']==0
            and tool<outer and shoulder['depth']<d['FL']<=d['L'],
            '台肩尺寸、刀尖或平刀刃长不适用')
    require(tuple(pilot['axis'])==tuple(shoulder['axis'])==Z and
            len(shoulder['center'])==len(pilot['center'])==3 and
            math.dist(pilot['center'],shoulder['center'])<1.e-6 and
            pilot['depth']-tip>shoulder['depth']+tolerance,'底孔不同轴或有效圆柱深度未越过台肩')
    gap=(inner-tool)/2
    overlap=inner/2-max(0.,outer/2-tool)
    # Keep the original helix where the cutter spans the pilot or the annulus
    # cannot be certified by the final orbit. This guard is geometric, not a
    # measured runout or a manufacturer's load limit.
    guard=max(2*tolerance,.05*tool)+1.e-9
    pattern='HelicalAndSpiral' if outer>tool*1.89 else 'Helical'
    if gap>guard and overlap>guard and pattern=='HelicalAndSpiral':
        pattern='Spiral'
    return dict(pattern=pattern,tool_diameter_mm=tool,radial_gap_mm=gap,
                layer_limit_mm=min(depth_per_cut,tool*.5) if pattern=='Spiral' else tool*.5)


def open_terraces(analysis,job,diameter):
    """Only propose raster finishing on back ledges with an exterior straight run.

    A bounding box by itself says nothing about an open edge. Require an actual
    incident edge of at least one tool diameter on an outside supporting plane.
    The native IPW and cutter checks still decide the result.
    """
    ledges=job.get('rear_faces',[])
    if not ledges or not math.isfinite(diameter) or diameter<=0:return False
    faces={f['tag']:f for f in analysis['faces']}
    edges={e['tag']:e for e in analysis.get('edges',())}
    bounds=analysis['bounds']
    def valid(box):
        return (len(box)==6 and all(math.isfinite(x) for x in box)
                and all(box[i]<=box[i+3] for i in range(3)))
    if not valid(bounds):return False
    for tag in ledges:
        face=faces.get(tag)
        if (not face or face['uf_type']!=22 or not valid(face['bounds']) or
            not math.dist(face['normal'],BACK)<=1.e-5
            or min(face['bounds'][i+3]-face['bounds'][i] for i in (0,1))<diameter):return False
        for key in face['edge_tags']:
            edge=edges.get(key,{})
            v=edge.get('vertices',())
            if not (edge.get('linear') and tag in edge.get('face_tags',()) and len(v)==2 and
                    all(len(p)==3 and all(math.isfinite(x) for x in p) for p in v) and
                    all(box[i]-1.e-5<=p[i]<=box[i+3]+1.e-5
                        for box in (bounds,face['bounds']) for p in v for i in range(3)) and
                    math.dist(*v)>=diameter and all(abs(p[2]-face['point'][2])<1.e-5 for p in v)):continue
            if any(all(abs(p[i%3]-bounds[i])<1.e-5 for p in v) for i in (0,1,3,4)):break
        else:return False
    return True


def port_route(v,db,mills,stock,depth_per_cut=1.,tolerance=.01):
    """Resolve a complete front drill and any annular shoulder as a pair."""
    import xc_hole_tools as ht
    d=v['dimensions']
    diam=d['diameter_mm']
    require(d.get('native_basis')=='full_ring_chain' and tuple(d['access_axis'])==Z and
            not v.get('thread_data') and 0<diam,'保留铣孔路径')
    layers=d['axial_segments']
    require(len(layers) in (1,2) and abs(layers[-1]['diameter']-diam)<1.e-6 and
            set(v['face_tags'])==set(d['seed_face_tags']+d['cone_face_tags']+d['shoulder_face_tags']),
            '孔口、孔壁或台肩不完整')
    depth=d['depth_mm']
    try:
        tool,tip=drill(db,diam,depth+stock)
        ht.check_drill_label(tool['name'],diam)
    except ValueError:
        tool,tip=catalog.port_drill(diam,depth+stock)
    size=tool['dimensions_mm']
    require(tool['sourcekind']=='drill' and not tool['selected_id'].startswith('virtual:') and
            (tool.get('catalog_code') or tool.get('sha256')==catalog.V9) and
            abs(size['D']-diam)<1.e-6 and 0<tip and depth+stock+tip+.2<size['FL']<=size['L'],
            '底孔钻头规格或刃长不符')
    center=d['entry_center_mm']
    def segment(layer,depth):
        return dict(axis=list(Z),center=list(center),diameter=layer['diameter'],
                    face_tag=layer['face_tag'],depth=depth)
    # NX uses the feature origin at the outer cone rim. The drill's tip,
    # not the cutting corner, is the explicit linear-motion control point.
    pilot=segment(layers[-1],depth+tip+.15)
    route=dict(tool=tool['selected_id'],name=tool['name'],tip_mm=tip,pilot=pilot)
    steps=[(pilot,'DRILLING',tool,pilot['depth'])]
    if len(layers)==2:
        upper=layers[0]
        reach=center[2]-upper['bottom_z']
        require(reach>0 and reach<depth and upper['diameter']>diam,'台肩深度异常')
        # Keep radial space for a circular lead. The IPW check still covers
        # the whole annulus and its transition to the drilled cylinder.
        choice=next((t for t in mills if t['dimensions_mm']['D']<=.65*upper['diameter'] and
                    reach+stock<t['dimensions_mm']['FL']),None)
        require(choice is not None,'台肩无合适铣刀')
        shoulder=segment(upper,reach)
        route.update(shoulder=shoulder,mill=choice['selected_id'],mill_name=choice['name'],
                     seat_plan=seat_plan(pilot,shoulder,tip,choice,depth_per_cut,tolerance))
        steps.append((shoulder,'HOLE_MILLING',choice,reach))
    return route,steps


def hole_jobs(r,job,faces):
    import xc_hole_tools as ht
    if 'fixtures' in job:
        verify_plan(r,job)
    db=ht.catalog(r['process_lookup']['tool_library']['path'])
    require(db['sha256']==catalog.V9,'刀库已改动')
    result=[]
    spot=catalog.spec('9007230060000')
    for v in job['holes']:
        d=v['dimensions'];kind=v['kind']
        if kind=='indexed_stepped_bore':
            steps=gallery(d,faces,db,spot)
            result.append((v,steps[0][0],steps))
            continue
        seg,=p4.cylinders(dict(info=faces),v)
        h=seg['depth'];diam=seg['diameter']
        angle=None
        if kind=='cone_bottom_bore':
            tag,=d['cone_face_tags']
            cone=faces[tag]
            height=cone['bounds'][5]-cone['bounds'][2]
            require(height>0 and abs(cone['bounds'][5]-seg['center'][2]+h)<1.e-5,'锥底连续性待核')
            angle=math.degrees(2*cone['radius2'])
            require(abs(height-diam*.5/math.tan(math.radians(angle*.5)))<.003,'锥面高度超差')
        elif kind in ('indexed_cone_bore','intersecting_cone_bore'):
            angle=d['point_angle_deg']
            h=d['cylinder_length_mm']
            height=d['depth_mm']-h
            require(abs(height-diam*.5/math.tan(math.radians(angle*.5)))<.0001,'锥高不符')
        tool,tip=drill(db,diam,h,angle)
        if angle:
            seg['cone_height_error_mm']=tip-height
        end=h+min(tip,height) if angle else h+tip+.15
        # Try a verified longer tool only if the V9 assembly cannot
        # index without a holder/plate overlap at the final drill depth.
        axis=tuple(seg['axis'])
        if kind=='radial_through_bore' and machine.reachable(r['process_lookup']['context'],axis,Z):
            import WorkbenchAccess as access
            def margin(t,z):
                values=t['dimensions_mm']
                return access.margin(axis,seg['center'],z,diam,values['FL'],
                    access.assembly(t)['holder_sections'],r['analysis']['bounds'],Z)
            if margin(tool,end)<=.001:
                for code in ('8712500','8706600'):
                    option=catalog.spec(code)
                    if abs(option['dimensions_mm']['D']-diam)>1.e-6:continue
                    reach=h+diam*.5/math.tan(math.radians(.5*option['point_angle']))+.15
                    if reach+.2<option['dimensions_mm']['FL'] and h<=diam*(15 if code=='8712500' else 20) and margin(option,reach)>.001:
                        tool,end=option,reach
                        break
        result.append((v,seg,[(seg,'SPOT_DRILLING',spot,min(1.,.35*diam)),(seg,'DRILLING',tool,end)]))
    if job['strategy']=='opposed':
        mills=p4.mills(r['process_lookup']['tool_library'])
        tools=[cutter(mills,d) for d in (6,2)]
        stock=max(r['config']['stock_top'],r['config']['stock_side'])
        routes={}
        fallback={}
        for v in job['large']:
            key=v['feature_id']
            try:route,steps=port_route(v,db,tools,stock,r['config'].get('depth_per_cut',1.),r['config'].get('tolerance',.01))
            except ValueError as exc:
                fallback[key]=str(exc)
                continue
            routes[key]=route
            # The single passage proof for this feature remains in job.ports
            # with its local exit plane. Do not add an unbounded duplicate.
            result.append((dict(v,kind='indexed_port'),route['pilot'],steps))
        require(job.get('port_routes',routes)==routes,'通孔刀具或加工深度已变更，请重新分析')
        job.update(port_routes=routes,port_fallback=fallback)
    return result

def opposed_features(part,body,job,nx):
    """Commit only the complete blind / through features proved during the model scan.
    NX 2412 can reference a deleted preview candidate when CreateFeatures is
    called repeatedly on the same bore. Point and drill share one CAM feature.
    """
    targets={frozenset(v['face_tags']):'STEP1POCKET' for v in job['holes']+job['flat']}
    routes=job.get('port_routes',{})
    for v in job.get('large',[]):
        if v['feature_id'] in routes:
            targets[frozenset(v['face_tags'])]='STEP%dHOLE'%len(v['dimensions']['axial_segments'])
    if not targets or len(targets)!=len(job['holes'])+len(job['flat'])+len(routes):
        raise ValueError('孔特征重复或缺失')
    return _commit_bores(part,body,nx,targets,(Z,BACK))


def channel_targets(job):
    """A single declared entry direction and one exact typed face set per physical bore."""
    kinds={'cone_bottom_bore':'STEP1POCKET','indexed_cone_bore':'STEP1POCKET',
           'intersecting_cone_bore':'STEP1POCKET','indexed_stepped_bore':'STEP2POCKET',
           'interrupted_through_bore':'STEP1HOLE'}
    seen=set()
    groups={}
    for hole in job['holes']:
        dims=hole['dimensions']
        kind=hole['kind']
        typ=kinds.get(kind)
        axis=tuple(dims.get('access_axis',Z))
        key=frozenset(hole['face_tags'])
        require(typ and (kind=='cone_bottom_bore' or set(dims.get('native_types',[]))=={typ}),
                '流道孔的原生类型未唯一确定')
        require(len(axis)==3 and math.dist(axis,(0,0,0))==1 and axis in [tuple(a) for a in job['axes']],
                '流道孔入口与装夹方向不一致')
        require(key and len(key)==len(hole['face_tags']) and not seen.intersection(key) and
                dims.get('seed_face_tags') and set(dims['seed_face_tags'])<=key,'流道孔面重复或不完整')
        seen.update(key)
        groups.setdefault(axis,{})[key]=typ
    require(groups,'未找到可绑定的流道孔')
    return groups


def channel_features(part,body,job,nx):
    result={}
    for axis,targets in channel_targets(job).items():
        result.update(_commit_bores(part,body,nx,targets,(axis,)))
    return result


def _commit_bores(part,body,nx,targets,axes):
    faces={f.Tag:f for f in body.GetFaces()}
    before={f.Tag for f in part.CAMFeatures}
    matched={}
    rb=nx.CAM.FeatureRecognitionBuilder
    b=part.CAMSetup.CreateFeatureRecognitionBuilder(nx.CAM.CAMObject.Null)
    try:
        b.RecognitionType=rb.RecognitionEnum.Parametric
        b.GeometrySearchType=rb.GeometrySearch.Selected
        b.SetSearchGeometry([faces[t] for t in sorted(set().union(*targets))])
        b.AssignColor=False
        b.MapFeatures=False
        b.IgnoreExistingFeatures=True
        b.IgnoreWarnings=False
        b.SetMachiningAccessDirection([part.Directions.CreateDirection(
            nx.Point3d(0.,0.,0.),nx.Vector3d(*map(float,axis)),nx.SmartObject.UpdateOption.WithinModeling)
            for axis in axes],.01)
        b.SetFeatureTypes(sorted(set(targets.values())))
        for feat in b.FindFeatures():
            key=frozenset(f.Tag for f in feat.GetFaces())
            if str(feat.Type)!=targets.get(key) or key in matched:
                raise ValueError('孔壁与底面未唯一匹配 '+str((axes,feat.Type,sorted(key))))
            matched[key]=feat
        if set(matched)!=set(targets):
            raise ValueError('孔特征不足 %d/%d，未生成刀路'%(len(matched),len(targets)))
        b.Commit()
    finally:b.Destroy()
    created={f.Tag for f in matched.values()}
    if len(created)!=len(targets) or before&created or {f.Tag for f in part.CAMFeatures}!=before|created:
        raise ValueError('孔特征提交回读不一致')
    return {t:f for tags,f in matched.items() for t in tags}


def hole_template():
    """Resolve the packaged source for preview as well as native generation."""
    import xc_part_source_native as source
    from pathlib import Path
    import hashlib,json
    root=Path(source.__file__).resolve().parent
    ref=json.loads((root/'reports/xc534_native_templates.json').read_bytes())['ms_cam_hole']
    target=(root/ref['source']).resolve()
    require(root in target.parents and target.name.lower()=='ms_cam_hole.prt' and
            hashlib.sha256(target.read_bytes()).hexdigest()==ref['sha256'],'孔工序母版与目录摘要不一致')
    return ref


_HOLE_TITLES={'SPOT_DRILLING':'定心','DRILLING':'钻孔','COUNTERBORING':'扩孔至台肩','HOLE_MILLING':'螺旋铣台肩'}
_DRILL_CHAIN=('SPOT_DRILLING','DRILLING')
_GALLERY_CHAIN=(*_DRILL_CHAIN,'DRILLING','COUNTERBORING')


def hole_stage(ref,sub):
    require(sub in ref['subtypes'],'孔工序母版不含当前子类型 '+sub)
    title=_HOLE_TITLES[sub]
    return dict(template='ms_cam_hole',title=title,subtype=sub,native_sha256=ref['sha256'],nx_subtype=True)


def _drill_role(sub):
    return dict(stage=dict(subtype=sub,title=_HOLE_TITLES[sub]))


def _center(segment):
    from WorkbenchAccess import finite
    center=segment.get('center')
    require(isinstance(center,(list,tuple)) and len(center)==3 and all(finite(v) for v in center),
            '缺少孔口位置，不能核对同向孔序')
    return tuple(center)


def _ordered_holes(schedule):
    """Match the stable native order, including tool changes within one stage."""
    def key(cut):
        _,step,tool,segment=cut
        name=tool.get('selected_id')
        require(isinstance(name,str) and name.strip(),'孔工步缺少刀具身份')
        return step['index'],name,_center(segment)
    return sorted(schedule,key=key)


def _port_records(job):
    """One passage record for each milled or pilot-drilled large bore."""
    return [dict(feature_id=v['feature_id'],axis=v['dimensions']['access_axis'],center=v['dimensions']['entry_center_mm'],
                 diameter=v['dimensions']['diameter_mm'],exit_mm=v['dimensions']['depth_mm']+.15)for v in job['large']]


def sequence(r,job,state,nx):
    import WorkbenchOriginal as original
    context=r['process_lookup'].get('context',{})
    frames=None
    if 'machine' in context or 'fixtures' in job or 'axes' in job:
        frames=verify_plan(r,job,for_generation=True)
    ref=r['process_lookup']['tool_library']
    mills=p4.mills(ref)
    if job.get('web'):
        side={tuple(v['dimensions']['access_axis']) for v in job['large']}
        require(web.plan(r,job,side)==job['web'],'肩根几何或加工范围已变化，请重新预览')
        cuts=web.tools(job['web'],mills)
    elif channel_pair.active(job):
        cuts=channel_pair.verified_tools(r,job,mills)
    else:
        cuts=[cutter(mills,d) for d in ((6,) if job['strategy']=='channel' else (6,2))]
    if job.get('bevels'):cuts.append(cutter(mills,1))
    if set(job.get('marking_floors',()))-set(job.get('sharp_marks',())):cuts.append(catalog.spec('08-00100-00020'))
    if job.get('sharp_marks'):cuts.append(catalog.spec('08-00200-01003'))
    if job.get('inside_bevels'):cuts.append(catalog.spec('08-00200-03060'))
    if job.get('strategy')=='opposed':
        rough,bulk=removal_plan({f['tag']:f for f in r['analysis']['faces']},job,mills,r['config'],r['analysis']['bounds'])
        require(bulk==job['bulk'] and rough['selected_id']!=cuts[0]['selected_id'],'粗精刀或余量变化，需重新预览')
        require(open_terraces(r['analysis'],job,cuts[0]['dimensions_mm']['D'])==job.get('open_back',False),
                '反面台阶边界变化，请重新预览')
        cuts.append(rough)
    elif floor_pair.active(job):
        rough,bulk=floor_pair.plan(r,job,mills)
        require(job['bulk']==bulk and cuts[0]['name']==bulk['finish'],'正面粗精分刀参数变化，请重新预览')
        cuts.append(rough)
    job['cuts']={t['name']:t for t in cuts}
    faces={f['tag']:f for f in r['analysis']['faces']}
    schedule=[]
    template=None
    holes=hole_jobs(r,job,faces)
    if frames:
        require(not _obstructed(frames,holes,r['analysis']['bounds']),'转位刀具或支承余隙变化，请重新预览')
    for i,(v,seg,steps) in enumerate(holes,1):
        axis=tuple(seg['axis'])
        row=dict(feature_id=v['feature_id'],kind=v['kind'],axis=axis,face_tags=v['face_tags'],
                 rule='INDEXED_'+v['kind'],native=[],dimensions=v['dimensions'],segments=[seg],stages=[],tools=[])
        state['rows'].append(row)
        for j,(sg,sub,t,depth)in enumerate(steps,1):
            require(not t['selected_id'].startswith('virtual:') and 0<depth<t['dimensions_mm']['FL'],'钻削刀具或刃长不适用')
            if template is None:template=hole_template()
            stage=hole_stage(template,sub)
            a=dict(name='SRC_DR_%03d_%d'%(i,j),stage=stage,index=j,attempts=[])
            row['stages'].append(stage)
            row['native'].append(a)
            target=dict(sg,depth=depth,feature_drill=sub!='HOLE_MILLING')
            if sub=='HOLE_MILLING':row['segments'].append(sg)
            a['targets']=[dict(tool=t,segment=dict(target),feature_drill=target['feature_drill'])]
            if row['kind']=='indexed_port':
                route=job['port_routes'][row['feature_id']]
                route['drill_op' if sub=='DRILLING' else 'shoulder_op']=a['name']
                if sub=='HOLE_MILLING' and route['seat_plan']['pattern']=='Spiral':
                    stage['title']='预孔内下刀 · 分层铣台肩'
            schedule.append((row,a,t,target))
    schedule=_ordered_holes(schedule)
    state['catalog']=original.register(nx,state['rows'])
    job['ports']=_port_records(job)
    return schedule

def early_drilling(job):
    # Keep the same hole chains and the pilot before the shoulder. Only move
    # drilling where both full roughing and a separate finish are guaranteed.
    return bool(job.get('strategy')=='opposed' and job.get('bulk')
                and job.get('large') and job.get('rear_faces'))


def regions(job,axis,mill,intermediate,cut_ports=None,after_finish=None,*,cut_bores=None):
    # Preflight dispatches tuples even when the route was decoded from JSON.
    # Compare the same unit vectors used to create the physical fixtures.
    axis=direction(axis)
    if 'axes' in job:
        require(sum(direction(a)==axis for a in job['axes'])==1,'加工方向缺失或分配到多个工位')
    if job.get('web'):
        return web.run(job,axis,mill,intermediate)
    if job.get('strategy')=='opposed':
        require(axis in (Z,BACK),'正反面工艺不能代用其他方向')
        if axis==Z:
            mill('SRC_FRONT',job['bulk']['rough'])
            seen=intermediate()
            job['initial_faces']=sorted(seen)
            if not seen:raise ValueError('首装未发现预期余量，需核查毛坯和测点')
            if job.get('port_routes'):
                require(cut_ports is not None,'通孔工序缺失')
                cut_ports()
            if early_drilling(job) and cut_bores:cut_bores()
            mill('FINISH_FRONT','D6-精')
            # Unrouted ports still need all of their shoulder and wall faces.
            active=set(job['floors'])
            for port in job['large']:
                if port['feature_id'] in job.get('port_routes',{}):continue
                if seen.intersection(port['face_tags']):active.update(port['face_tags'])
            active.update(job['shell_groups'].get('直壁与外形',[]))
            mill('REST_LANDS','D2-精',tags=sorted(active))
            if seen.intersection(job['bevels']):mill('REST_BEVEL','D1-精','steep_finish',job['bevels'])
            corners=sorted(seen.intersection(job.get('inside_bevels',[])))
            if corners:mill('REST_CORNER','NS_MHR230_D03','steep_finish',corners)
            sharp=set(job.get('sharp_marks',[]))
            standard=set(job['marking_floors'])-sharp
            if seen.intersection(standard):mill('REST_MARK','NS_MSE230_D02',tags=sorted(standard))
            if seen.intersection(sharp):mill('REST_SHARP','NS_MHR230_D01',tags=sorted(sharp))
        else:
            mill('SRC_BACK',job['bulk']['rough'])
            if early_drilling(job) and cut_bores:cut_bores()
            mill('FINISH_BACK','D6-精')
            for i,v in enumerate(job['flat'],1):
                mill('REST_FLAT_%02d'%i,'D2-精','bore',v['face_tags'],v)
        return
    if axis==Z and floor_pair.active(job):
        require(floor_pair.eligible(job) and after_finish is not None,'型腔分刀缺少精修后采样')
        mill('SRC_FRONT',job['bulk']['rough'])
        seen=intermediate()
        job['initial_faces']=sorted(seen)
        require(seen,'正面开粗后未检出预留材料，需核对刀位或采样')
        mill('FINISH_FRONT',job['bulk']['finish'])
        targets=floor_pair.targets(job,after_finish())
        if targets:mill('REST_LANDS','D2-精',tags=targets)
        return
    if axis==Z:
        mill('SRC_FRONT',channel_pair.top_tool(job),tags=job.get('top',()))
        seen=intermediate()
        job['initial_faces']=sorted(seen)
        targets=[t for v in job['items'] if v['kind']in FLOORS and seen.intersection(v['face_tags'])
                 for t in v['dimensions']['seed_face_tags']]
        if targets:mill('REST_LANDS','D2-精',tags=targets)
    elif 'rear' in job and direction(job['rear'])==axis:
        mill('SRC_BACK',channel_pair.rear_tool(job),tags=job['rear_faces'])
    elif 'side' in job and direction(job['side'])==axis:
        if channel_pair.active(job):
            pair=job['channel_pair']
            mill('ROUGH_SIDE',pair['rough'])
            intermediate()
            mill('FINISH_SIDE',pair['finish'])
            return
        # Avoid cutting a rounded floor as stair steps along its radius.
        # Traverse parallel to the cylindrical generators on the second pass.
        mill('SRC_SIDE','D6-精')
    elif job['large'] or job['shell']:
        mill('SRC_SIDE','D6-精')
        if set(job['shell']).intersection(job['initial_faces']):
            mill('REST_LANDS','D2-精')

CHANNEL_REGIONS={'SRC_FRONT':'顶面找平','SRC_SIDE':'横向轮廓、圆底槽及斜面','SRC_BACK':'横孔出口面找平',
                 'ROUGH_SIDE':'侧面开粗','FINISH_SIDE':'侧面精修'}


def preview(job,axis):
    axis=direction(axis)
    caption=station_caption(job,axis) if 'fixtures' in job else None
    if job.get('strategy')=='opposed':require(axis in (Z,BACK),'正反面工艺不能代用其他方向')
    def region(key):return labels.operation(key,{},None)
    if job.get('web'):
        sources={cut.name:cut.input_after for cut in web.side_cuts(job)}
        for key,tool,_ in web.passes(job['web'],axis):
            desc=' · '+web.stock_label(job['web']) if key=='ROUGH_SIDE' else ' · 按在制品清根' if key in web.END.values() else ''
            if key in web.END.values():
                trial=web.root_region(key)
                if trial!=web.META[key]:desc+=' · '+trial
            if key in sources:
                prior=sources[key]
                desc+=(' · 接续'+web.META[prior]+'后的三维在制品') if prior else ' · 以初始毛坯计算'
            yield region(key),tool+desc
    if axis==Z and floor_pair.active(job):
        b=job['bulk']
        yield region('SRC_FRONT'),'%s %s %.3g mm → %s %s → 按精修后余量决定是否用 D2 清根'%(b['rough'],stock_policy.label(b['allowance']),b['allowance'],region('FINISH_FRONT'),b['finish'])
    elif axis==Z and job['strategy']!='opposed' and not job.get('web'):
        choice=channel_pair.top_tool(job)
        detail='V9 D6 精铣刀' if choice=='D6-精' else choice+' · 顶面单独选刀，须核对线速及夹具'
        yield region('SRC_TOP' if job.get('top') or job['strategy']=='channel' else 'SRC_FRONT'),detail
    if 'rear' in job and direction(job['rear'])==axis:
        choice=channel_pair.rear_tool(job)
        detail=' · 外平面单独选刀，须核对线速及夹具' if choice!='D6-精' else ''
        yield labels.operation('SRC_BACK',{'region':'背面找平'},None),choice+' · 横孔出口面'+detail
    if 'side' in job and direction(job['side'])==axis:
        if channel_pair.active(job):
            pair=job['channel_pair']
            yield region('ROUGH_SIDE'),'%s · 圆底槽与端部斜面 · %s %.3g mm'%(pair['rough'],stock_policy.label(pair['allowance']),pair['allowance'])
            yield region('FINISH_SIDE'),pair['finish']+' · 依据开粗后在制品精修'
        else:yield labels.operation('SRC_SIDE',{'region':'横向轮廓、圆底槽及斜面'},None),'圆底槽与端部斜面 · D6'
    if axis==Z and job.get('floors') and job['strategy']=='prismatic':
        yield region('REST_LANDS'),'根据 IPW 清根 · 复核型腔底面 · D2'
    if job['strategy']=='opposed':
        if axis==Z:
            bulk=job['bulk']
            yield region('SRC_FRONT'),'正面型腔与台肩 · %s %s %.3g mm → 钻孔与台肩 → %s %s → %s（按余量）'%(bulk['rough'],stock_policy.label(bulk['allowance']),bulk['allowance'],region('FINISH_FRONT'),bulk['finish'],region('REST_LANDS'))
            if job['trial_rates']:
                yield '工时试算 · 禁止直接上机','V9 参考转速与进给，材料、实刀和夹具待核'
                for key,v in job['trial_rates'].items():
                    yield key+' · 试算','S%g · 切削 F%g · 切入 F%g'%(v['spindle_rpm'],v['cut_feed'],v['approach_feed'])
            for port in job['large']:
                d=port['dimensions']
                route=job.get('port_routes',{}).get(port['feature_id'])
                if route:
                    yield labels.subtype('DRILLING')+' · '+port['feature_id'],'通孔 · %s · Ø%g · 钻尖深 %g mm'%(route['name'],d['diameter_mm'],route['pilot']['depth'])
                    if 'shoulder' in route:
                        shoulder=route['shoulder']
                        if not route.get('seat_plan'):
                            # Previous receipts do not establish the entry angle.
                            yield 'MillSeat（铣台肩） · '+port['feature_id'],'%s · Ø%g · 深 %g mm · 进刀方式待核对'%(route['mill_name'],shoulder['diameter'],shoulder['depth'])
                        elif route['seat_plan']['pattern']=='Spiral':
                            yield labels.subtype('分层铣台肩')+' · '+port['feature_id'],'%s · Ø%g · 深 %g mm · 预孔内下刀，单侧净空 %g mm'%(route['mill_name'],shoulder['diameter'],shoulder['depth'],route['seat_plan']['radial_gap_mm'])
                        else:
                            yield labels.subtype('螺旋铣台肩')+' · '+port['feature_id'],'%s · Ø%g · 深 %g mm · 1°'%(route['mill_name'],shoulder['diameter'],shoulder['depth'])
                    continue
                yield labels.subtype('HOLE_MILLING')+' · '+port['feature_id'],'通孔 · '+' → '.join('Ø%g'%s['diameter'] for s in d['axial_segments'])+' · 深 %g'%d['depth_mm']
            if job.get('inside_bevels'):yield region('REST_CORNER'),'内斜面交角 · 核对侧壁及可达深度 · Ø0.3 长颈刀'
            if job['bevels']:yield region('REST_BEVEL')+' × %d'%len(job['bevels']),'斜面和锥口，按初次余量等高精修'
            if job['marks']:
                fine=len(job.get('sharp_marks',[]))
                if len(job['marks'])>fine:yield region('REST_MARK')+' × %d'%(len(job['marks'])-fine),'浅凹区 / 疑似刻字 · Ø0.2 目录刀试铣 · 需复核字形和实刀'
                if fine:yield region('REST_SHARP')+' × %d'%fine,'锐角浅槽 · Ø0.1 长颈刀试铣 · 检查可达深度与主轴条件'
        else:
            yield region('SRC_BACK'),'翻面台阶 · 反向找正 · %s 开粗 → %s %s 光底壁 · 沿用首面材料状态'%(job['bulk']['rough'],region('FINISH_BACK'),job['bulk']['finish'])
            if job.get('open_back'):yield 'OpenStep（开放台阶精修）','按前序在制品往复铣 · 核查边界与切削方向'
            if job['flat']:yield region('REST_FLAT')+' × %d'%len(job['flat']),'反面平底盲孔 · D2 螺旋铣孔，按原底面控深'
    elif axis!=Z and not job.get('web') and (job['large'] or job['shell']):
        yield 'SideMill（侧向加工）','开粗与铣通大孔 · D6，按余量用 D2 清根'
    from collections import Counter
    kinds=Counter((v['label'],round(v['dimensions']['diameter_mm'],4),v['kind']) for v in job['holes']
                  if tuple(v['dimensions'].get('access_axis',Z))==axis)
    for (label,d,k),n in kinds.items():
        gallery=k=='indexed_stepped_bore'
        chain=_GALLERY_CHAIN if gallery else _DRILL_CHAIN
        path=' → '.join(labels.operation('',_drill_role(sub),None).upper() for sub in chain)
        detail='第 2 步导向，第 3 步平底深钻' if gallery else '钻穿' if 'through' in k else '钻至锥底'
        yield '%s × %d'%(label,n),'Ø%g · %s · %s'%(d,path,detail)
    if caption:yield '装夹与转位',caption+' · 行程、转位扫掠和实夹待核'

def links(job,item,names):
    if job['strategy']=='opposed':
        if item['feature_id'] in job['marks']:
            name='REST_SHARP' if job.get('sharp_marks') and set(item['face_tags']).intersection(job['sharp_marks']) else 'REST_MARK'
            return [name] if name in names else []
        if item in job['holes']:return []
        if item in job['flat']:
            name='REST_FLAT_%02d'%(job['flat'].index(item)+1)
            return [name] if name in names else []
        if tuple(item['dimensions'].get('access_axis',Z))==BACK:return [n for n in ('SRC_BACK','FINISH_BACK') if n in names]
        passes=['SRC_FRONT','FINISH_FRONT','REST_LANDS']
        if item in job['large']:
            if item['feature_id'] in job.get('port_routes',{}):passes.remove('REST_LANDS')
            passes.append('REST_BEVEL')
            if item['dimensions']['exit_face_tag'] in job['rear_faces']:passes.extend(('SRC_BACK','FINISH_BACK'))
        return [n for n in passes if n in names]
    if item['kind'] in ('filleted_slot','exterior_inclined_plane'):
        candidates=channel_pair.PASSES if channel_pair.active(job) else ('SRC_SIDE',)
        return [k for k in names if k in candidates]
    if item['kind']in FLOORS:
        return [k for k in ('SRC_FRONT','FINISH_FRONT','REST_LANDS') if k in names]
    if item in job['large']:return ['ROUGH_SIDE','FINISH_SIDE'] if job.get('web') else ['SRC_SIDE']
    return []

def supplemental_links(label,names):
    group={'浅凹区与字槽':['REST_MARK','REST_SHARP'],'入口及内轮廓斜面':['REST_BEVEL'],
           '通孔及台肩':['SRC_FRONT','REST_LANDS','SRC_BACK'],'反面台阶':['SRC_BACK'],
           '直壁与外形':['SRC_FRONT','REST_LANDS','SRC_BACK']}
    sides=group[label]
    return [n for n in names if n in sides or n.startswith('FINISH_') and n.replace('FINISH_','SRC_') in sides]


def opposed_checks(job,state,after,links,confirmed):
    """Check the final partition, including datum faces which are not separate cuts."""
    from WorkbenchCurrent import source_entries
    from WorkbenchAccess import finite
    groups={v['feature_id']:v['face_tags'] for v in job['items']}
    shell=[t for tags in job['shell_groups'].values() for t in tags]
    require(sorted(shell)==job['shell'],'补充分区与外形面不符')
    groups.update({'SHELL_'+k:v for k,v in job['shell_groups'].items()})
    require(set(groups)==set(links)==set(confirmed),'正反面工序关联不完整')
    tags=[t for group in groups.values() for t in group]+[r['tag'] for r in job['references']]
    require(len(tags)==len(set(tags)) and len(after)==2 and
            all(set(scan['faces'])==set(map(str,tags)) for scan in after),'正反面双档采样分区不完整')
    entries=[e for e in source_entries(state) if e.get('retained')]
    retained={e['name']:e for e in entries}
    order=state['operations']
    require(set(order)==set(retained) and len(order)==len(retained)==len(entries),'保留工序与分区记录不符')
    for key,route in job.get('port_routes',{}).items():
        final=state.get(state.get('final_verification'))
        report=final.get('motion') if isinstance(final,dict) else None
        motion=report.get('operations') if isinstance(report,dict) else None
        drilling=route['drill_op']
        required=[(drilling,route['pilot'],route['tool'])]
        if 'shoulder' in route:
            required.append((route['shoulder_op'],route['shoulder'],route['mill']))
        require([n for n in order if n in {e[0] for e in required}]==[e[0] for e in required],
                '底孔或台肩缺少工序，或先后顺序异常')
        for name,seg,tool in required:
            ev=retained[name]
            path=motion.get(name) if isinstance(motion,dict) else None
            require(isinstance(path,dict),name+' · 底孔或台肩缺少最终刀位回读')
            # A failed motion inspector returns only {clear: false, error: ...}.
            # Preserve that diagnostic before dereferencing proof-only fields.
            require(not path.get('error'),name+' · 刀位复核失败 · '+str(path.get('error')))
            fields=['axis_match','within_flute','reach_mm','clear']
            if name==drilling:fields.append('ptp_match')
            elif 'seat_plan' in route:fields.append('seat_motion')
            missing=[k for k in fields if k not in path]
            require(not missing,name+' · 最终刀位回读缺少 '+', '.join(missing))
            require(name in links[key] and ev.get('tool')==tool and isinstance(ev.get('segment'),dict) and
                    ev['segment'].get('face_tag')==seg['face_tag'] and seg['face_tag'] in groups[key] and
                    path['clear'] is True and path['axis_match'] is True and path['within_flute'] is True and
                    finite(path['reach_mm']) and abs(path['reach_mm']-seg['depth'])<.001 and
                    (path['ptp_match'] is True if name==drilling else
                     ev.get('native_area')=='FACES_CYLINDER_1' and finite(ev.get('ramp_degrees'))
                     and abs(ev['ramp_degrees']-1.)<1.e-6),
                    '底孔或台肩刀具、面归属及实际下刀深度不符 '+name)
            if name!=drilling and 'seat_plan' in route:
                proof=path['seat_motion']
                pattern=route['seat_plan']['pattern']
                require(isinstance(proof,dict) and proof.get('pattern')==pattern
                        and type(proof.get('layers')) is int and type(proof.get('closed_orbits')) is int
                        and proof['layers']==proof['closed_orbits']>0 and finite(proof.get('depth_mm'))
                        and abs(proof['depth_mm']-seg['depth'])<.001,'台肩缺少完整分层刀位 '+name)
                if pattern=='Spiral':
                    require(proof.get('annulus_by_orbit') is True and proof.get('angles_deg')==[]
                            and finite(ev.get('prebore_mm')) and abs(ev['prebore_mm']-route['pilot']['diameter'])<1.e-6,
                            '分层台肩没有已验证的预孔和完整底圈 '+name)
    if 'bulk' in job:
        for side in ('FRONT','BACK'):
            rough='SRC_'+side
            finish='FINISH_'+side
            require(rough in retained and finish in retained and order.index(rough)<order.index(finish)
                    and retained[rough]['tool']!=retained[finish]['tool']
                    and retained[rough]['rough_allowance_mm']==job['bulk']['allowance']>0
                    and retained[finish].get('rough_allowance_mm',0.)==0,
                    '缺少独立粗精刀、留量或先后顺序错误')
        for route in job['port_routes'].values():
            pilot=route['drill_op']
            require(pilot in retained and retained[pilot]['tool']==route['tool'],'底孔缺少对应钻头')
            if 'shoulder' in route:
                finish=route['shoulder_op']
                require(finish in retained and order.index(pilot)<order.index(finish)
                        and retained[finish]['tool']==route['mill']
                        and abs(retained[finish]['ramp_degrees']-1.)<1.e-6,'台肩与前置钻孔不一致')
    # Restrict local finishes to the recorded cut area. Slot walls are
    # controlled by their adjacent engraving floors, not separate operations.
    for key,owned in groups.items():
        names=set(links[key])
        require(names<=retained.keys(),'分区引用未保留工序')
        for name in tuple(names):
            if name.startswith('REST_FLAT_') and set(retained[name]['face_tags'])!=set(owned):
                names.discard(name)
            if name=='REST_LANDS' and retained[name]['face_tags'] and not set(owned).intersection(retained[name]['face_tags']):
                names.discard(name)
        for name in ('REST_CORNER','REST_BEVEL'):
            area=retained.get(name,{}).get('face_tags',[])
            if set(owned).intersection(area):names.add(name)
            else:names.discard(name)
        if key=='SHELL_浅凹区与字槽' or names.intersection(('REST_MARK','REST_SHARP')):
            seeds=set(job['marking_floors'])
            if key!='SHELL_浅凹区与字槽':seeds.intersection_update(owned)
            made=set()
            for name in names.intersection(('REST_MARK','REST_SHARP')):
                made.update(retained[name]['face_tags'])
            if not seeds or not seeds<=made:names.difference_update(('REST_MARK','REST_SHARP'))
        links[key]=[n for n in order if n in names]
    checks=[]
    for ref in job['references']:
        key='REF_'+str(ref['tag'])
        require(key not in confirmed,'基准面与特征标识冲突')
        pair=[p4.counts(dict(face_tags=[ref['tag']]),scan) for scan in after]
        confirmed[key]=all(v['samples']>0 and not (v['stock'] or v['missing'] or v['unsampled']) for v in pair)
        checks.append(dict(ref,checks=pair,clear=confirmed[key]))
    job['reference_checks']=checks


def _retained_schedule(job,planned,rows):
    """Recover the same indexed sequence from targets, independent of the saved order."""
    import WorkbenchAccess as access
    schedule=[]
    for i,(item,row) in enumerate(zip(planned,rows),1):
        dims=item['dimensions']
        entry=None
        if 'entry_center_mm' in dims:
            bound=_entry_dimensions(item)
            stored=row.get('dimensions') or {}
            require(('access_axis' in stored)==('access_axis' in dims) and
                    _entry_signature(bound)==_entry_signature(_entry_dimensions(item,stored)),
                    '孔工步的入口记录已变化')
            entry=access.bore_entry(item['kind'],bound,row['axis'])
        if 'origin' in job or 'segments' in row:
            segments=row.get('segments')
            require(isinstance(segments,list) and segments and all(isinstance(s,dict) and
                    direction(s.get('axis'))==direction(row['axis']) for s in segments),'孔段刀轴与装夹不一致')
            if entry is None or 'access_axis' not in dims:
                # Front axial features store the entrance plane on the source
                # cylinder. Its parameter direction may point either way.
                layers=dims.get('axial_segments')
                require(isinstance(layers,list) and len(layers)==1 and direction(row['axis'])==Z and
                        layers==(row.get('dimensions') or {}).get('axial_segments') and
                        layers[0]['face_tag']==segments[0].get('face_tag') and
                        _center(segments[0])[2]==layers[0]['top_z']>layers[0]['bottom_z'],'正面孔柱入口不一致')
                if entry is None:entry=_center(segments[0])
            require(all(_center(s)==entry for s in segments),'孔段与计划孔口位置不符')
        port=job.get('port_routes',{}).get(item['feature_id'])
        kind='indexed_port' if port else item['kind']
        if port:chain=('DRILLING','HOLE_MILLING') if 'shoulder' in port else ('DRILLING',)
        else:chain=_GALLERY_CHAIN if kind=='indexed_stepped_bore' else _DRILL_CHAIN
        native=row['native']
        require(row.get('kind')==kind and row.get('status')=='PATH' and len(native)==len(chain) and
                row.get('stages')==[s.get('stage') for s in native],'孔工步数量、类型或阶段不符')
        for j,(step,sub) in enumerate(zip(native,chain),1):
            name='SRC_DR_%03d_%d'%(i,j)
            ev=next(e for e in step['attempts'] if e.get('retained') is True)
            target=step['targets'][0]
            stage=step.get('stage')
            title=_HOLE_TITLES[sub]
            if sub=='HOLE_MILLING' and port.get('seat_plan',{}).get('pattern')=='Spiral':
                title='预孔内下刀 · 分层铣台肩'
            require(step.get('status')=='CHECKED' and step.get('name')==name and
                    all(type(v.get('index')) is int and v['index']==j for v in (ev,step)) and
                    isinstance(stage,dict) and stage==ev.get('stage') and stage.get('subtype')==sub and
                    stage.get('title')==title and target.get('feature_drill') is (sub!='HOLE_MILLING'),
                    '孔工步名称、阶段或次序不符 '+name)
            tool=target.get('tool')
            require(isinstance(tool,dict) and tool.get('selected_id')==ev.get('tool') and
                    _center(target['segment'])==_center(ev['segment']),'孔工步刀具或孔口位置不符 '+name)
            if entry is not None:
                require(_center(ev['segment'])==entry,'实际工步与原始孔口不一致 '+name)
            if 'origin' in job and target.get('feature_drill'):
                require(ev['segment'].get('explicit_nx_drill') is True,'缺少单孔刀位记录 '+name)
            if ev['segment'].get('explicit_nx_drill'):
                read=ev.get('motion_readback') or {}
                depth=ev['segment'].get('depth')
                require(access.finite(depth) and depth>0 and access.finite(read.get('feedto')) and
                        read['feedto']==-depth and target['segment'].get('depth')==depth,
                        '单孔刀位缺少对应进刀深度 '+name)
            schedule.append((row,step,tool,target['segment']))
    return _ordered_holes(schedule)


def _check_cut_order(state,planned):
    """Replay the route on a private job using its saved branch decisions only.

    The stock witnesses remain the responsibility of the existing material
    checks. In particular, a missing conditional pass cannot prove clear stock.
    """
    job=dict(state['multiside'])
    holes={}
    for row,step,_,segment in _retained_schedule(job,planned,state['rows']):
        key=direction(segment['axis']),row['kind']=='indexed_port'
        holes.setdefault(key,[]).append(step['name'])
    if floor_pair.active(job):floor_pair.check_chain(state)
    expected=[]
    milling=[]
    def intermediate():
        require(isinstance(job.get('initial_faces'),list),'缺少初次加工后的余量归属')
        return set(job['initial_faces'])
    def mill(name,*args,**kwargs):
        expected.append(name)
        milling.append((name,axis))
    for f in job['fixtures']:
        axis=direction(f['axis'])
        start=len(expected)
        if axis==Z and floor_pair.active(job):
            # check_chain validated the optional post-finish REST_LANDS branch.
            for ev in state['auxiliary']:mill(ev['name'])
        else:
            regions(job,axis,mill,intermediate,lambda:expected.extend(holes.pop((axis,True),())),
                    cut_bores=lambda:expected.extend(holes.pop((axis,False),())))
        expected.extend(holes.pop((axis,False),()))
        require(len(expected)>start,'存在未分配加工工序的刀轴')
    require(not holes and expected==state.get('operations') and len(set(expected))==len(expected),
            '装夹内铣削和多孔工步顺序与计划不一致')
    require(milling==[(e['name'],direction(e.get('axis'))) for e in state['auxiliary']],
            '区域铣削次序或工位方向不符')


def check_hole_frames(state):
    """Keep each indexed drill on its own planned row, target and retained axis."""
    job=state['multiside']
    mounts={direction(f['axis']):direction(f['support']) for f in job['fixtures']}
    planned=list(job.get('holes',()))
    if 'ports' in job or (job.get('large') and 'origin' in job):
        ports=job.get('ports')
        expected=_port_records(job)
        require(isinstance(ports,list) and len(ports)==len(expected),'大孔贯通记录缺失或重复')
        for p,w in zip(ports,expected):
            require(isinstance(p,dict) and p.get('feature_id')==w['feature_id'] and
                    direction(p.get('axis'))==direction(w['axis']) and _center(p)==_center(w) and
                    p.get('diameter')==w['diameter'] and p.get('exit_mm')==w['exit_mm'],
                    '大孔贯通记录与实际孔口方向或位置不一致')
    if job.get('strategy')=='opposed':
        planned.extend(v for v in job['large'] if v['feature_id'] in job.get('port_routes',{}))
    if 'items' in job:
        _check_hole_partition(job)
        require([v['feature_id'] for v in planned]==[r.get('feature_id') for r in state['rows']],
                '计划孔与实际工步范围或次序不一致')
        for item,row in zip(planned,state['rows']):
            require(item.get('face_tags')==row.get('face_tags'),'计划孔与工步面集合不一致')
            if 'access_axis' in item['dimensions']:
                require(direction(item['dimensions']['access_axis'])==direction(row.get('axis')),
                        '计划孔与工步刀轴不一致')
    for row in state['rows']:
        axis=direction(row.get('axis'))
        require(axis in mounts and row.get('native'),'孔工步未分配装夹')
        dims=row.get('dimensions') or {}
        if 'access_axis' in dims:
            require(direction(dims['access_axis'])==axis,'孔口与装夹方向不符')
        for step in row['native']:
            retained=[e for e in step.get('attempts',()) if e.get('retained') is True]
            targets=step.get('targets')
            require(len(retained)==1 and isinstance(targets,list) and len(targets)==1,
                    '孔工步缺少唯一的目标或回读')
            ev=retained[0]
            require(ev.get('name')==step.get('name') and direction(ev.get('axis'))==axis,
                    '孔工步与实际刀轴不符')
            if targets[0].get('feature_drill') is True:
                require(direction(ev.get('setup_axis'))==axis,'孔工步局部刀轴不符')
            for record in (targets[0],ev):
                seg=record.get('segment')
                require(isinstance(seg,dict) and direction(seg.get('axis'))==axis,'孔工步目标或孔段方向不符')
                if 'backing' in seg:
                    require(direction(seg['backing'])==mounts[axis],'孔工步目标支承不符')
            require(targets[0]['segment'].get('face_tag')==ev['segment'].get('face_tag'),'孔段目标面与回读不符')
    if 'items' in job:
        _check_cut_order(state,planned)
    elif any(key.startswith('SRC_DR_') for key in state.get('operations',())):
        raise ValueError('多面孔工步缺少原始分区计划')


def _channel_roles(info):
    """Only check the published channel roles available in a group-only receipt.

    A single physical setup can contain several tool axes. Do not sort holes
    across that boundary or infer an axis from the support or the operation ID.
    """
    entries={}
    bores={}
    regions_seen=[]
    for group in info['stations']:
        for key in group['operations']:
            if key in CHANNEL_REGIONS:
                regions_seen.append(key)
                entries[key]=dict(region=CHANNEL_REGIONS[key])
                continue
            match=re.fullmatch(r'SRC_DR_([0-9]+)_([0-9]+)',key)
            require(match and len(key)<=31,'流道工序缺少原始工步标识')
            index,stage=map(int,match.groups())
            owner,steps=bores.setdefault(index,(group['ordinal'],[]))
            require(index>0 and key=='SRC_DR_%03d_%d'%(index,stage) and
                    owner==group['ordinal'] and stage==len(steps)+1,'同孔工步换装、重复、遗漏或次序变化')
            steps.append(key)
    require(regions_seen in (['SRC_FRONT','SRC_BACK','SRC_SIDE'],
                             ['SRC_FRONT','SRC_BACK','ROUGH_SIDE','FINISH_SIDE']) and
            bores and set(bores)==set(range(1,len(bores)+1)),'流道铣削或孔序不完整')
    for _,steps in bores.values():
        chain=_GALLERY_CHAIN if len(steps)==len(_GALLERY_CHAIN) else _DRILL_CHAIN
        require(len(steps)==len(chain),'流道孔工步数量不完整')
        for key,sub in zip(steps,chain):
            entries[key]=_drill_role(sub)
    return entries


def _check_published_operations(info,entries):
    from collections import Counter
    from WorkbenchProcess import _serial
    names=info['operations']
    require(set(entries)==set(names),'双语名称与原工序范围不符')
    roles={k:labels.operation(k,entries[k],{}).upper() for k in names}
    counts=Counter(roles.values())
    last={}
    for key,role in roles.items():
        title=info['labels'][key]
        require(len(title.encode('utf8'))<=31,'工序名称超出 NX 长度限制 '+key)
        if title==role and counts[role]==1:continue
        # Earlier occupied names or a skipped conditional operation can leave
        # gaps. Never renumber the saved titles as if the tree were empty.
        suffix=re.search(r'_([0-9]{2,})$',title.partition('（')[0])
        number=int(suffix[1]) if suffix else 0
        en,_,cn=role.partition('（')
        require(number>last.get(role,0) and _serial(en,cn,number,key)==title,
                '工序英文、中文用途或同类序号与加工顺序不符 '+key)
        last[role]=number


def program_axes(info,*,strategy=None,entries=None):
    """Match the logical station and published title, allowing NX name collisions."""
    import WorkbenchStations as stations

    def published(title,actual):
        # Use the publisher's UTF-8 length and suffix rules, including the
        # compact form. The occupied names before saving may be unavailable.
        occupied=set()
        for _ in range(99):
            if stations._legacy_title(title,occupied)==actual:return True
        return False

    program=info.get('program')
    require(isinstance(program,dict) and program.get('id')=='SRC_PROGRAM' and
            published('XC_PROGRAM（加工程序）',program.get('label')),'加工程序标识与回读不一致')
    axes=stations._trace(info)
    previous=None
    for ordinal,group in enumerate(info['stations'],1):
        plate=direction(group.get('support'))
        require((previous is not None or plate==Z) and plate!=previous and plate in (Z,BACK,*machine.SIDES),
                '首装支承缺失或连续重复装夹')
        previous=plate
        title=labels.station('',ordinal,plate)
        require(group.get('id')==title.partition('（')[0] and published(title,group.get('label')),
                '装夹标识、名称或支承方向不符')
    if entries is None and strategy=='channel':entries=_channel_roles(info)
    if entries is not None:_check_published_operations(info,entries)
    return axes


def _check_saved_stations(context,current,groups,entries):
    from WorkbenchFixedReport import setup_label
    require(context and 'machine' in context,'保存回读缺少机床条件')
    require(isinstance(current,dict) and current.get('fixed_axis') and current.get('station_review'),
            '保存回读缺少定轴记录或装夹复核')
    try:axes=program_axes(current,entries=entries)
    except (AttributeError,KeyError,TypeError,IndexError) as exc:
        raise ValueError('保存回读缺少工序或装夹记录') from exc
    saved=current['station_review']
    require(len(saved)==len(groups) and len(current['stations'])==groups[-1]['station'],
            '保存回读的装夹次数或方向数变化')
    for row,want in zip(saved,groups):
        # NX tags are compared only within the archived measurement, never
        # to live tags assigned to objects after opening the saved part.
        plate=direction(want['support'])
        axis=direction(want['axis'])
        group=current['stations'][want['station']-1]
        require(direction(group['support'])==direction(row['support'])==plate and
                direction(row['axis'])==axis and row['operations']==want['operations'] and
                all(type(row.get(k)) is int and row[k]==want[k]
                    for k in ('station','guard_tag','replayed','changes')) and
                not isinstance(row.get('minutes'),bool) and 'minutes' in row and row['minutes']==want['minutes'],
                '装夹、工序或复查回读与工步不一致')
        label=setup_label(axis,context['machine']).replace('-0.000000','+0.000000')
        require(all(axes[n].replace('-0.000000','+0.000000')==label for n in want['operations']),
                '定轴回读与机床型号不一致')


def check_local_frame(origin,axis,msys):
    """CLSF stores the first two rows of the local-to-part rotation.

    WorkbenchOriginal.orient builds X and Y with p4.axes. Comparing only the
    Z column would accept an in-plane reversal with an unchanged tool axis.
    """
    from WorkbenchAccess import point3
    axis=direction(axis)
    machine.require_native_frame(axis)
    require(isinstance(msys,(tuple,list)) and len(msys)==9 and
            math.dist(point3(msys[:3]),point3(origin))<.0002,'CLSF 的 MCS 原点变化')
    a,b=direction(msys[3:6]),direction(msys[6:9])
    require(abs(sum(u*v for u,v in zip(a,b)))<machine.EPS,'CLSF 的 MCS 不正交')
    c=direction([a[(i+1)%3]*b[(i+2)%3]-a[(i+2)%3]*b[(i+1)%3] for i in range(3)])
    require(machine.axis_matches(axis,(a[2],b[2],c[2])),'CLSF 的 MCS 刀轴或支承方向不一致')
    x,y=p4.axes(axis)
    for observed,want in zip(zip(a,b,c),(x,y,axis)):
        require(math.dist(observed,want)<machine.EPS,'CLSF 的 MCS 局部基向量与装夹不一致')


def verify_clsf_frames(state,raw,*,collect=()):
    """Check original indexed CLSF headers in order, without decoding any IPW."""
    import hashlib
    import io
    from WorkbenchAccess import point3
    from WorkbenchCurrent import source_entries
    final=state[state['final_verification']]
    require(isinstance(raw,bytes) and hashlib.sha256(raw).hexdigest()==final.get('clsf_sha256'),
            '原始多面刀位摘要不一致')
    job=state['multiside']
    keys=state['operations']
    entries=source_entries(state)
    by_name={e['name']:e for e in entries}
    require(keys and len(entries)==len(by_name)==len(keys)==len(set(keys)) and set(by_name)==set(keys),
            'CLSF 对应的原工步范围不完整')
    _visits(job)
    mounts={direction(f['axis']):f for f in job['fixtures']}
    pos=0
    key=None
    frame=point=False
    stream=io.BytesIO(raw)
    captured={}
    for raw_line in stream:
        line=raw_line.strip()
        if line.startswith(b'TOOL PATH/'):
            require(key is None and pos<len(keys) and
                    line[10:].startswith(keys[pos].encode('ascii')+b',TOOL,'),'CLSF 工序次序不一致')
            key=keys[pos]
            start=stream.tell()-len(raw_line)
            ev=by_name[key]
            axis=direction(ev.get('axis'))
            f=mounts.get(axis)
            require(f and type(ev.get('guard_tag')) is int and type(f.get('guard_tag')) is int and
                    ev['guard_tag']==f['guard_tag']>0,
                    'CLSF 工位支承不符 '+key)
            machine.check_mount_motion(ev,final['motion']['operations'][key],axis,direction(f['support']))
            frame=point=False
        elif line.startswith(b'MSYS/'):
            require(key is not None and not frame,'CLSF 缺少工序或重复 MCS')
            check_local_frame(job.get('origin'),axis,[float(v) for v in line[5:].split(b',')])
            frame=True
        elif line.startswith(b'GOTO/'):
            values=line[5:].split(b',')
            require(key is not None and frame and (len(values)==6 or point and len(values)==3),
                    'CLSF 局部刀轴或 MCS 缺失')
            point3([float(v) for v in values[:3]])
            if len(values)==6:
                require(math.dist(direction([float(v) for v in values[3:]]),Z)<machine.EPS,
                        'CLSF 刀轴偏离局部 MCS 正向 '+key)
            point=True
        elif line==b'END-OF-PATH':
            require(key is not None and frame and point,'CLSF 缺少完整 MCS 或刀位')
            if key in collect:captured[key]=raw[start:stream.tell()]
            pos+=1
            key=None
    require(pos==len(keys) and key is None,'CLSF 未完整覆盖全部装夹工序')
    if collect:return captured


def _mill_projection(record, axis, plate, bounds, name):
    """Separate the old spindle-normal plane from an explicit shared backing."""
    from WorkbenchAccess import finite
    from WorkbenchP4Recheck import backing_box
    if axis not in machine.SIDES or plate not in (Z, BACK):
        return 'unknown'
    attached = 'backing' in record
    if not attached and 'support_projection_mm' not in record:
        return 'unknown'
    normal = plate if attached else axis
    lo, size = backing_box(bounds, normal)
    i = next(i for i, x in enumerate(normal) if x)
    expected = lo[i]+size[i] if normal[i] > 0 else -lo[i]
    value = record.get('support_projection_mm')
    require((not attached or direction(record['backing']) == plate)
            and finite(value) and abs(value-expected) < machine.EPS
            and record.get('refixture') is (normal != Z),
            '共用支承投影与加工轴或装夹关系混用 '+name)
    if not attached and 'clsf_tip_min_mm' in record:
        tip, gap = record['clsf_tip_min_mm'], record.get('plate_clearance_mm')
        require(finite(tip) and finite(gap) and abs(tip-expected-gap) < machine.EPS,
                '刀轴投影与原刀尖记录不符 '+name)
    return 'backing' if attached else 'tool_axis_only'


def _shared_tool(state, event, measured):
    """Only a bound flat cutting section. Length alone never proves stickout."""
    from WorkbenchAccess import finite
    tools = [t for t in state['tools'] if t['source_id'] == event['tool']]
    require(len(tools) == 1 and tools[0]['tag'] == measured[0], '共用支承刀具身份不一致')
    tool = tools[0]
    cuts = [t for t in state['multiside']['cuts'].values() if t['selected_id'] == event['tool']]
    require(len(cuts) == 1 and cuts[0]['sourcekind'] == 'flat', '缺少唯一平底刀记录')
    data = cuts[0]['dimensions_mm']
    p = tool['parameters']
    for key, field in (('D','TlDiameterBuilder'), ('FL','TlFluteLnBuilder'),
                       ('L','TlHeightBuilder'), ('R','TlCor1RadBuilder')):
        require(finite(data[key]) and finite(p[field]) and abs(data[key]-p[field]) < machine.EPS,
                '刀具有效尺寸与原生回读不一致 '+key)
    asm = tool['assembly']
    require(data['D'] > 0. and 0. < data['FL'] <= data['L'] and data['R'] == p['TlCor1RadBuilder'] == 0.
            and asm['native_verified'] is True and asm['builder_readback_matches'] is True,
            '未验证的刀具或有效刃长')
    return tool, data


def _shared_lines(block, origin, axis, tool, data, plate, count):
    """Bounded fixed-axis CLS dialect. Report incomplete coverage as such."""
    from WorkbenchAccess import finite, line_minimum, point3
    def values(text):
        result = [float(x) for x in text.split(',')]
        require(all(finite(x) for x in result), '刀位数据无效')
        return result

    lines = block.decode('gb18030').splitlines()
    require(lines[0].endswith(',TOOL,'+tool['name']) and lines[-1] == 'END-OF-PATH',
            '共用支承工序刀具不一致')
    frame = prev = mode = None
    tool_seen = curve = load_seen = feed_units = False
    n = curves = 0
    minima = {}
    counts = dict(feed=0, rapid=0)
    review = dict(feed=[], rapid=[])
    for line in lines[1:-1]:
        require(not curve or line.startswith('GOTO/'), '缺失圆弧终点')
        if line.startswith(('$$', 'PAINT/')):
            continue
        if line.startswith('TLDATA/MILL,'):
            v = values(line[len('TLDATA/MILL,'):])
            require(not n and not tool_seen and len(v) == 5 and v[1] == 0. and v[3:] == [0.,0.]
                    and abs(v[0]-data['D']) < .0002 and abs(v[2]-data['L']) < .0002,
                    '标准刀位刃径、圆角或刀长不一致')
            tool_seen = True
        elif line.startswith('LOAD/TOOL,'):
            p = tool['parameters']
            require(not n and not load_seen and line == 'LOAD/TOOL,%s,ADJUST,%s'%(p['TlNumberBuilder'],p['TlAdjRegBuilder']),
                    '刀号或补偿号不一致')
            load_seen = True
        elif line.startswith('MSYS/'):
            msys = values(line[5:])
            check_local_frame(origin, axis, msys)
            u, v = msys[3:6], msys[6:]
            require(frame is None and not n and all(x in (-1.,0.,1.) for x in u+v),
                    '共用支承直线预检需要正交定轴')
            w = [u[i-2]*v[i-1]-u[i-1]*v[i-2] for i in range(3)]
            frame = (u, v, w)
        elif line == 'RAPID':
            mode = 'rapid'
        elif line.startswith('FEDRAT/'):
            feed_units = feed_units or line.startswith('FEDRAT/MMPM,')
            feed = line[7:].removeprefix('MMPM,')
            require(feed_units and finite(float(feed)) and float(feed) > 0., '标准刀位进给无效')
            mode = 'feed'
        elif line.startswith('CIRCLE/'):
            require(n and mode == 'feed', '缺少圆弧起点或进给')
            curve = True
        elif line.startswith('GOTO/'):
            v = values(line[5:])
            require(frame and mode and tool_seen and load_seen and (len(v) == 3 and n or tuple(v[3:]) == Z),
                    '局部刀轴、坐标或刀具未核实')
            point = point3([msys[j]+sum(x*y for x,y in zip(row,v[:3])) for j,row in enumerate(frame)])
            n += 1
            if curve:
                curves += 1
                curve = False
            elif prev is not None:
                counts[mode] += 1
                w = line_minimum(prev, point, axis, plate, 0., data['FL'], data['D']*.5)
                if w['distance_mm'] <= .001:
                    review[mode].append(n)
                if mode not in minima or w['distance_mm'] < minima[mode]['distance_mm']:
                    minima[mode] = dict(start_goto=n-1, end_goto=n, **w)
            prev = point
        else:
            raise ValueError('共用支承预检不支持该刀位指令 '+line[:24])
    require(n == count and n > 1 and not curve, '共用支承刀位不完整')
    return dict(line_minima=minima, line_counts=counts, curves_pending=curves, review_end_gotos=review)


def shared_support_precheck(plan, state, checks, clsf, *, observed=None):
    """Read-only, same-session side milling check. No physical clearance verdict.

    An observed item binds the original CheckGeometry solid (WorkbenchGeometry
    face snapshot) to the operation, parents and exact program. An imported
    check tag, a UF geometry parameter or a nominal backing alone cannot do so.
    """
    try:
        return _shared_support_precheck(plan, state, checks, clsf, observed)
    except (KeyError, TypeError, AttributeError, IndexError, ArithmeticError) as exc:
        raise ValueError('共用支承实参或检查几何不完整') from exc


def _shared_support_precheck(plan, state, checks, clsf, observed):
    import WorkbenchAccess as access
    from WorkbenchP4Recheck import backing_box
    job = state['multiside']
    analysis = plan['analysis']
    require(analysis['units'] == 'mm', '共用支承预检仅支持毫米')
    _check_mcs(plan, job, True)
    verify_layout(plan['process_lookup']['context'], job)
    observations = {} if observed is None else observed
    require(isinstance(observations, dict), '检查实体实参无效')
    blocks = verify_clsf_frames(state, clsf, collect=observations)
    final = state[state['final_verification']]
    motion = final['motion']['operations']
    measured = access.measurements(state)
    mounts = {direction(f['axis']):f for f in job['fixtures']}
    results, guards = {}, {}
    for f in job['fixtures']:
        tag = f['guard_tag']
        binding = (f['station'], direction(f['support']))
        require(type(tag) is int and tag > 0 and guards.setdefault(binding, tag) == tag,
                '同次装夹的检查体变化')
    require(len(set(guards.values())) == len(guards), '跨装夹借用了检查体')
    for ev in state['auxiliary']:
        name = ev['name']
        axis = direction(ev['axis'])
        mount = mounts[axis]
        support = direction(mount['support'])
        if axis == support or 'segment' in ev:
            continue
        tag = mount['guard_tag']
        proof = checks[name]
        if proof.get('verified') is True:
            require(proof.get('guard_tags') == [tag] and proof.get('part_tags') == [analysis['body_tag']],
                    '复查记录与装夹检查体或工件不一致 '+name)
        rec = motion[name]
        source = _mill_projection(rec, axis, support, analysis['bounds'], name)
        result = results[name] = dict(status='unknown', projection_source=source,
                    axis=axis, support=support, guard_tag=tag, actual_guard_bounds='unknown',
                    shank='unknown', holder='unknown', stickout='unknown', physical_clearance='unknown',
                    controller_rapid='unknown', swept_coverage='unknown', production_release=False)
        obs = observations.get(name)
        if obs is None or obs.get('guard') is None:
            result['reason'] = '缺少原工序检查实体边界'
            continue
        if (axis not in machine.SIDES or support not in (Z,BACK)
                or ev.get('native_builder') != 'CavityMillingBuilder'):
            result['reason'] = '非正交侧向平底铣，需核验独立扫掠'
            continue
        slot, geom, _ = measured[name]
        require(all(type(obs[k]) is int and obs[k] > 0 for k in
                    ('station','operation_tag','part_tag','tool_tag','geometry_tag'))
                and proof.get('source') == name and proof['verified'] is True and proof['matched'] is True
                and proof['passed'] is True and proof['import_code'] == 0 and proof['cycle'] is None
                and proof['path_unchanged'] is True and proof['guard_tags'] == [tag] == obs['guard_tags']
                and proof['part_tags'] == [analysis['body_tag']] == obs['part_tags']
                and ev['guard_tag'] == tag and ev['retained'] is True and obs['name'] == name
                and obs['part_tag'] == analysis['part_tag'] and obs['operation_tag'] == ev['gouge']['tag']
                and obs['station'] == mount['station'] and obs['tool_tag'] == slot and obs['geometry_tag'] == geom
                and obs['basis'] == 'work_part_absolute' and obs['units'] == 'mm'
                and obs['clsf_sha256'] == final['clsf_sha256'] and direction(obs['support']) == support
                and direction(obs['axis']) == axis, '检查几何、来源或装夹关系不符 '+name)
        for i, parent in ((2,slot),(3,geom)):
            require(proof['parent_readback'][i] == [proof['parents'][i], parent]*2,
                    '检查工序与原刀具或几何父组不符 '+name)
        require(all(access.finite(v) and v == 0. for v in
                    (proof['allowances']['CheckStock'],obs['check_stock_mm'])),
                '未覆盖的检查体余量 '+name)
        box = access.checked_plate(obs['guard'], tag)
        fixture = state['fixture']
        lo, size = backing_box(analysis['bounds'], support)
        expected = tuple(lo), tuple(x+y for x,y in zip(lo,size))
        require(fixture['model'] == 'virtual_test_plate' and access.finite(fixture['gap_mm'])
                and abs(fixture['gap_mm']-6.) < machine.EPS and
                all(math.dist(a,b) < machine.EPS for a,b in zip(box, expected)),
                '实测检查几何位置或尺寸与装夹约定不符 '+name)
        tool, data = _shared_tool(state, ev, measured[name])
        require(proof['parents'][2] == tool['name'], '工序刀具名称不符 '+name)
        require(rec['points'] == proof['motions'], '检查刀位数量不一致 '+name)
        if not any(line.startswith(b'LOAD/TOOL,') for line in blocks[name].splitlines()):
            result['reason'] = '总程序此工序未显式换刀，需另核单道刀号及补偿号'
            continue
        result.update(actual_guard_bounds=box, reason='仅检查原生直线的有效刃部，非切削部件与扫掠待核')
        result.update(_shared_lines(blocks[name], job['origin'], axis, tool, data, box, rec['points']))
        for mode, witness in result['line_minima'].items():
            distance = witness['distance_mm']
            # Preserve WorkbenchP4Motion's strict > .001 mm test. This is a
            # review stop for the measured NX check geometry, not a collision verdict.
            if result['review_end_gotos'][mode]:
                result.update(status='review', reason='共用检查体刃部直线净距需复核 %s %s GOTO %d–%d'%(
                    name,mode,witness['start_goto'],witness['end_goto']))
            if source == 'backing' and 'plate_clearance_mm' in rec:
                require(access.finite(rec['plate_clearance_mm']) and
                        rec['plate_clearance_mm'] <= distance+machine.EPS,
                        '回读的支承间距超过实测检查体直线最小值 '+name)
    require(set(observations) <= set(results), '存在未归属的共用支承检查体记录')
    return results


def _check_saved_geometry(plan,state,current,entries):
    """Rebuild front cylinder mouths and virtual plate projections from the source part."""
    from WorkbenchAccess import finite
    from WorkbenchP4Recheck import backing_box
    job=state['multiside']
    analysis=plan['analysis']
    bounds=analysis['bounds']
    fixture=state.get('fixture')
    require(isinstance(fixture,dict) and fixture.get('model')=='virtual_test_plate' and
            finite(fixture.get('gap_mm')) and isinstance(bounds,(list,tuple)) and
            len(bounds)==6 and all(finite(v) for v in bounds),'缺少虚拟支承或工件范围')
    if current is not None:
        require(current.get('fixture')==fixture and current.get('part_tag')==analysis['part_tag'],
                '保存时的工件或支承与原装夹不符')
    faces={f['tag']:f for f in analysis['faces']}
    require(len(faces)==len(analysis['faces']),'工件存在重复面标识')
    for item,row in zip(job.get('holes',()),state['rows']):
        if item['kind'] not in ('through_bore','cone_bottom_bore'):continue
        source,=p4.cylinders(dict(info=faces),item)
        segment=row['segments'][0]
        require(source['face_tag']==segment.get('face_tag') and
                _center(source)==_center(segment) and direction(source['axis'])==direction(row['axis']),
                '正面孔口与原工件圆柱不一致')
    moves=state[state['final_verification']]['motion']['operations']
    supports={direction(f['axis']):direction(f['support']) for f in job['fixtures']}
    for row in entries:
        axis=direction(row['axis'])
        plate=supports[axis]
        record=moves[row['name']]
        # A nominal side-mill plane cannot witness clearance to the shared support.
        if axis!=plate and 'segment' not in row:
            _mill_projection(record,axis,plate,bounds,row['name'])
        if axis!=plate and 'backing' not in record:continue
        lo,size=backing_box(bounds,plate)
        j=next(i for i,x in enumerate(plate) if x)
        projected=lo[j]+size[j] if plate[j]>0 else -lo[j]
        gap=bounds[j if plate[j]>0 else j+3]*plate[j]-projected
        require(abs(fixture['gap_mm']-gap)<machine.EPS and
                finite(record.get('support_projection_mm')) and
                abs(record['support_projection_mm']-projected)<machine.EPS and
                record.get('refixture') is (plate!=Z),'刀位支承投影或重装标志不符 '+row['name'])


def station_report(state,checks,*,plan=None,current=None,clsf=None,observed=None):
    """Rebuild the UI rows. With saved inputs also reconcile plan and program tree."""
    from WorkbenchCurrent import source_entries
    import WorkbenchAccess as access
    job=state['multiside']
    names=state['operations']
    context=None
    if plan is not None:
        verify_plan(plan,job)
        context=plan['process_lookup']['context']
        machine.verify_motions(context,state,names)
    elif job.get('strategy'):
        check_hole_frames(state)
    support_results={}
    if observed is not None:
        require(plan is not None and clsf is not None,'共用支承预检缺少原始计划或刀位')
        support_results=shared_support_precheck(plan,state,checks,clsf,observed=observed)
        for evidence in support_results.values():
            require(evidence['status']!='review',evidence['reason'])
    elif clsf is not None:verify_clsf_frames(state,clsf)
    actual=access.measurements(state)
    rows=source_entries(state)
    if plan is not None and job.get('strategy') and 'origin' in job:
        _check_saved_geometry(plan,state,current,rows)
    entries={e['name']:e for e in rows}
    raw=state[state['final_verification']]['motion']['operations']
    require(names and len(entries)==len(rows) and set(entries)==set(names)==set(raw)==set(checks),
            '装夹工序与回读范围不一致')
    fixtures=job['fixtures']
    visits=_visits(job)
    groups=[];order=[];guards={}
    lines=['<section><b>原生工序分组与支承复核</b>']
    if clsf is None:lines.append('<p>原始 CLSF 的局部坐标系与刀轴待核。</p>')
    if plan is None:lines.append('<p>原装夹绑定、入口与支承投影待核。</p>')
    if job.get('bulk'):
        bulk=job['bulk']
        if bulk.get('estimates_mm'):
            lines.append('<p>毛坯粗铣候选行程估算（毫米，仅用于筛选）　%s</p>'%
                         '　'.join('%s %.1f'%(k,v) for k,v in bulk['estimates_mm'].items()))
        lines.append('<p>%s 粗铣留 %.3g mm，%s 分开精修，按在制品清根。螺旋切入目标 1°，需核对实际刀具允许的坡角及每圈降深。</p>'%
                     (bulk['rough'],bulk['allowance'],bulk['finish']))
        if job.get('trial_rates'):
            lines.append('<p>V9 工时估算专用参数，材料、刀具和机床未确认，禁止直接用于生产。</p>')
        stages={'开粗':('SRC_FRONT','SRC_BACK'),'底壁精修':('FINISH_FRONT','FINISH_BACK'),
                '清根':('REST_LANDS',),'倒角与交角':('REST_BEVEL','REST_CORNER'),
                '浅槽与疑似刻字':('REST_MARK','REST_SHARP')}
        used=set()
        for title,group in stages.items():
            used.update(group)
            values=[actual[n][2] for n in names if n in group]
            if values and all(values):lines.append('<p>%s　%.2f 分钟</p>'%(title,sum(values)))
        values=[actual[n][2] for n in names if n not in used]
        if values and all(values):lines.append('<p>定心、孔和台肩　%.2f 分钟</p>'%sum(values))
    local_frames=set()
    for f,(axis,plate,visit,title) in zip(fixtures,visits):
        ops=[n for n in names if direction(entries[n]['axis'])==axis]
        require(ops and len({actual[n][1] for n in ops})==1,'局部坐标系不一致')
        frame=actual[ops[0]][1]
        require(frame not in local_frames,'不同刀轴共用局部坐标系')
        local_frames.add(frame)
        order.extend(ops)
        tag=f['guard_tag']
        require(type(tag) is int and tag>0 and guards.setdefault(visit,tag)==tag,'同工位底板不一致')
        ok=0
        gaps=[]
        for n in ops:
            ev=entries[n]
            motion=raw[n]
            require(type(ev.get('guard_tag')) is int and ev['guard_tag']==tag,'工位绑定异常')
            indexed=machine.check_mount_motion(ev,motion,axis,plate)
            if checks[n].get('verified') is True:
                tags=checks[n].get('guard_tags')
                require(tags==[tag] and type(tags[0]) is int and
                        access.motion_matches(motion,axis,plate,indexed=indexed),'独立复查与实际装夹不一致 '+n)
                ok+=1
                # The shared milling tool-axis scalar cannot certify a
                # holder gap, even if a backing label is added later.
                gap=motion.get('holder_clearance_lower_bound_mm')
                if (axis==plate or indexed) and gap is not None:gaps.append(gap)
        times=[actual[n][2]for n in ops]
        changes=sum(actual[u][0]!=actual[v][0]for u,v in zip(ops,ops[1:]))
        groups.append(dict(**f,operations=ops,replayed=ok,minutes=sum(times)if all(times)else None,changes=changes))
        spacing=('刀柄至模拟支承净距下界 %.6g mm'%min(gaps) if len(gaps)==len(ops) else
                 '刀柄至该支承净距待核（有记录 %d / %d 道）'%(len(gaps),len(ops)))
        if axis!=plate:
            mills=[n for n in ops if 'segment' not in entries[n]]
            if mills:
                measured=sum(bool(support_results.get(n,{}).get('line_minima')) for n in mills)
                spacing+=' · 共用支承铣削，刀轴投影不作净距。检查体刃部直线记录 %d / %d 道，连续扫掠待核'%(measured,len(mills))
        lines.append('<p>%s · 底板 %d · '
                     '复查 %d / %d 道 · 组内换刀 %d 次 · %s</p>'%(
            title,tag,ok,len(ops),changes,spacing))
    require(order==names and len(set(guards.values()))==len(guards),'程序顺序或装夹组不一致')
    if current is not None:
        _check_saved_stations(context,current,groups,entries if 'items' in job else None)
    lines.append('<p>几何与 NX 原生模板组合试算，未逐行执行原表。倾角为刀轴相对支承的夹角。'
                 '直线行程、回转轴限位与扫掠、实际夹紧、刀柄与夹具干涉、重装定位精度均待核。</p></section>')
    return groups,''.join(lines)
