"""Multi-directional prismatic milling trials on a continuous NX workpiece."""
import json,math
import WorkbenchP4 as p4
import WorkbenchCatalogCutters as catalog
import WorkbenchMachine as machine
import WorkbenchFloorPair as floor_pair
import WorkbenchWeb as web

Z,BACK=machine.Z,machine.BACK
MULTIVIEW_REST_MM=.025  # Simulation filter for 3D IPW, independent of finishing stock.
def require(ok,why):
    if not ok:raise ValueError(why)


def side_rest_chain(state,axis,order,guard_tag):
    """Only stock-linked cleanup after a proved front sweep on the same support."""
    job=state.get('multiside') or {}
    if (job.get('strategy')!='prismatic' or not order or order[-1]!='SRC_SIDE'
            or order.count('SRC_SIDE')!=1 or order.count('SRC_FRONT')!=1 or order[0]!='SRC_FRONT'
            or state.get('original_operations')!=['SRC_FRONT'] or 'REST_LANDS' in order
            or not set(job.get('initial_faces',())).intersection(job.get('shell',()))):
        return False
    a=tuple(axis)
    if len(a)!=3 or a[2]!=0 or sum(x*x for x in a)!=1:return False
    fixtures=job.get('fixtures',())
    if len(fixtures)!=2 or not guard_tag:return False
    for f,d in zip(fixtures,(Z,a)):
        if (tuple(f.get('axis',()))!=tuple(d) or tuple(f.get('support',()))!=tuple(Z)
                or f.get('guard_tag')!=guard_tag or f.get('station')!=1):
            return False
    side=[v for v in state.get('auxiliary',()) if v.get('name')=='SRC_SIDE']
    return (len(side)==1 and side[0].get('retained') is True
            and tuple(side[0].get('axis',()))==a and side[0].get('guard_tag')==guard_tag)


def setups(context,side):
    """First/bottom supports, and an optional independent side remount.

    A rotary index is possible only in the machine's working plane. It still
    requires a collision-free backing plate, checked in the NX replay.
    """
    model,flip=machine.settings(context)
    if not flip or tuple(side) not in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0)):return
    side=tuple(side)
    indexed=machine.reachable(context,side,BACK)
    return [dict(axis=Z,support=Z,station=1),dict(axis=BACK,support=BACK,station=2),
            dict(axis=side,support=BACK if indexed else side,station=2 if indexed else 3)]


def plan(r,rows=None):
    from xc_nx_regions import Body
    import xc_multiview
    lookup=r.get('process_lookup') or {}
    ref=lookup.get('tool_library') or {}
    context=lookup.get('context',{})
    if ref.get('sha256')!=catalog.V9 or not context.get('allow_flip') or r.get('queue_edit_base'):return
    review=(r.get('face_review') or {}).get('coverage') or {}
    if not review or review.get('questions') or review.get('unassigned'):return
    items=[v for v in lookup['items'] if v['level']=='P5']
    kinds={v['kind'] for v in items}
    if not {'mv_profile','mv_land','mv_boss','mv_bevel','mv_sink_blind'}<=kinds:return
    if kinds-{'mv_profile','mv_land','mv_boss','mv_bevel','mv_sink_blind','mv_notch','mv_open','mv_closed',
              'mv_slot','mv_rectangle','mv_transition','mv_boss_land','radial_through_bore'}:return
    required=[v for v in lookup['items'] if v['level']!='REF']
    if (any(v.get('thread_data') or v['level'] not in ('P4','P5') for v in required) or
            {v['feature_id'] for v in required}!={v['id'] for v in review['records']} or
            len(required)!=len(review['records'])):return
    direct=[v for v in required if v['level']=='P4']
    if (not any(v['kind']=='countersunk_through_bore' for v in direct) or
            any(v['kind'] not in ('countersunk_through_bore','radial_through_bore')for v in direct)):return
    if rows is not None and [v['feature_id']for v in rows]!=[v['feature_id']for v in direct]:return
    a=r['analysis']
    report=r['nx_feature_recognition']
    if a['units']!='mm' or report.get('status')!='ok' or not report.get('restored') or report.get('threads'):return
    box=r['config']['setup_binding']['blank']
    if box['kind']!='auto_block' or max(box['offsets'].values())>1.00001 or abs(box['offsets']['NegativeZ'])>.00001:return
    ob=Body(a)
    if ob.invalid:return
    shapes={(kind,frozenset(ts)):dict(d,native_basis='nx_multiview') for kind,ts,d in xc_multiview.candidates(ob,report)}
    bosses=[v for v in items if v['kind']=='mv_boss']
    sides={tuple(v['dimensions']['access_axis'])for v in bosses}
    if len(sides)!=1:return
    side,=sides
    fixtures=setups(context,side)
    if not fixtures:return
    for v in required:
        kind=v['kind'];d=v['dimensions'];tags=frozenset(v['face_tags'])
        if kind=='radial_through_bore':
            if (tuple(d['access_axis'])!=side or len(tags)!=1 or d.get('native_basis')!='nx_axis_and_end_planes'
                    or d['diameter_mm']<2 or d['diameter_mm']>4 or d['depth_mm']<=0):return
        elif kind=='countersunk_through_bore':
            if ('mv_sink_through',tags) not in shapes:return
        else:
            if d!=shapes.get((kind,tags)):return
            intended=side if kind=='mv_boss' else Z if kind=='mv_notch' else BACK
            if tuple(d['access_axis'])!=intended:return
            if kind=='mv_bevel' and abs(d['slope_deg']-45.)>.01:return
    def proj(p):
        return sum(x*y for x,y in zip(side,p))
    base=[t for t,f in ob.faces.items() if f['uf_type']==22 and math.dist(f['normal'],side)<1.e-6 and
          all(abs(proj(f['bounds'][:3])-proj(v['dimensions']['entry_center_mm'])+v['dimensions']['depth_mm'])<1.e-5 for v in bosses)]
    if len(base)!=1 or any(v['kind']=='radial_through_bore' and v['dimensions']['entry_face_tag']!=base[0]for v in required):return
    mills=p4.mills(ref)
    cuts={}
    for diam in (6,4,3,2):
        opt=[v for v in mills if v['sourcekind']=='flat' and v['name']=='D%d-精'%diam and
            abs(v['dimensions_mm']['D']-diam)<1.e-6 and v['dimensions_mm']['R']==0 and
            v['dimensions_mm']['L']>=v['dimensions_mm']['FL']>=a['size'][2]+1. and
            v['selected_id'].startswith(catalog.V9+':')]
        if len(opt)!=1:return
        cuts[opt[0]['name']]=opt[0]
    return dict(axes=[s['axis']for s in fixtures],fixtures=fixtures,items=items,base=base,cuts=cuts)


def drills(r,rows,job):
    """Bind each physical segment, including the true apex of a blind hole."""
    import xc_multiview,xc_hole_tools
    from xc_nx_regions import Body
    schedule=[]
    holes={frozenset(t):d for k,t,d in xc_multiview.sink_groups(Body(r['analysis'])) if k=='mv_sink_blind'}
    ref=r['process_lookup']['tool_library']
    db=xc_hole_tools.catalog(ref['path'])
    require(db['sha256']==catalog.V9,'钻头库版本不符')
    spot=catalog.spec('9007230060000')
    sink=catalog.spec('9055010083000')
    for row in rows:
        for a in row['native']:
            target,=a['targets']
            seg=target['segment']
            sub=a['stage']['subtype']
            if sub=='COUNTERSINKING':
                require(target['feature_drill'] and sink['minimum_bore_mm']<seg['diameter']<seg['countersink_diameter']<sink['dimensions_mm']['D']
                        and abs(seg['angle']-90)<1.e-6,'锥口范围不符')
                target['tool']=sink
            elif sub=='SPOT_DRILLING':
                target['tool']=spot
                seg['depth']=min(1.,seg['diameter']*.35)
            elif sub=='DRILLING':
                seg['depth']+=.15
            else:raise ValueError('未知孔工序')
            target['feature_drill']=True
    prototype=next(row['stages']for row in rows if row['kind']=='countersunk_through_bore')
    for v in job['items']:
        kind=v['kind']
        if kind not in ('mv_sink_blind','radial_through_bore'):continue
        axis=tuple(v['dimensions']['access_axis'])
        d=v['dimensions']
        bore,=d['seed_face_tags']
        diam=d['diameter_mm']
        h=d['depth_mm']
        if kind=='mv_sink_blind':
            shape=holes[frozenset(v['face_tags'])]
            require(all(d.get(k)==v for k,v in shape.items()),'盲孔尺寸或归属不符')
            tip=h-d['shoulder_depth_mm']-d['cylinder_length_mm']
            require(tip>0,'盲孔锥底深度无效')
            angle=math.degrees(2*math.atan(diam/(2*tip)))
            drill,=catalog._tip_drills(catalog.supplement_drills(),diam,h,angle)
            drill=dict(drill,sourcekind='drill',point_angle=drill['fields']['230']['value'])
            throat=d['second_diameter_mm']
            require(abs(d['point_angle_deg']-90)<1.e-5 and sink['minimum_bore_mm']<diam<throat<sink['dimensions_mm']['D']
                    and axis==BACK,'反面锥口不符')
            steps=[('DRILLING',drill,h),('COUNTERSINKING',sink,throat/2)]
        else:
            # The P5 side is allowed only as a new, independent clamping.
            require(job['fixtures'][-1]['station']==3 and axis==job['axes'][-1],'需另装的横孔方向不符')
            through=dict(kind='through_bore',stages=[dict(subtype=k)for k in ('SPOT_DRILLING','DRILLING')])
            pair=catalog.axial_pair(ref,through,[dict(diameter=diam,depth=h,axis=Z)],db,[])
            require(pair,'未找到横孔等径钻头')
            drill,depth=pair['DRILLING']
            steps=[('SPOT_DRILLING',spot,min(1.,diam*.35)),('DRILLING',drill,depth+.15)]
        row=dict(feature_id=v['feature_id'],kind=kind,axis=axis,face_tags=v['face_tags'],rule='MV_'+kind,
                 native=[],dimensions=d,segments=p4.cylinders({},v),stages=[],tools=[])
        rows.append(row)
        for i,(sub,tool,depth) in enumerate(steps,1):
            seg=dict(face_tag=bore,center=d['entry_center_mm'],axis=axis,depth=depth,diameter=diam)
            if sub=='COUNTERSINKING':seg.update(countersink_diameter=throat,angle=90.)
            stage=dict(prototype[0],subtype=sub,title={'DRILLING':'钻孔','SPOT_DRILLING':'定心','COUNTERSINKING':'锪孔'}[sub])
            row['stages'].append(stage)
            row['native'].append(dict(stage=stage,index=i,name='SRC_MV_%02d_%d'%(len(rows),i),attempts=[],
                         targets=[dict(tool=tool,segment=seg,feature_drill=True)]))
    for row in rows:
        for a in row['native']:
            item,=a['targets']
            t=item['tool']
            seg=item['segment']
            require(not t['selected_id'].startswith('virtual:') and 0<seg['depth']<t['dimensions_mm']['FL'],'孔刀来源或刃长未核实')
            require(tuple(seg['axis']) in job['axes'],'没有对应装夹的钻孔方向')
            schedule.append((row,a,t,seg))
    return sorted(schedule,key=lambda x:(x[1]['index'],x[2]['selected_id'],x[3]['center']))



REGIONS={
    **{k:(v,set()) for k,v in web.META.items()},
    'SRC_FRONT':('正面外轮廓、缺口与开粗',{'mv_profile','mv_notch'}),
    'SRC_BACK':('反面分层开粗、型腔与带岛轮廓',{'mv_profile','mv_rectangle','mv_open','mv_closed','mv_land','mv_boss_land','mv_slot','mv_transition'}),
    'REST_LANDS':('台阶、槽根与过渡壁补加工',{'mv_land','mv_slot','mv_transition'}),
    'REST_BEVEL':('等高精修倒角带',{'mv_bevel'}),
    'REST_CORNER':('内斜面交角精修',set()),
    'REST_SHARP':('浅凹锐角',set()),
    'SRC_SIDE':('侧面台阶与凸台清根',{'mv_boss','mv_profile'}),
    'REST_BOSS':('凸台侧壁与锥口精修',{'mv_boss'})
}


def legacy_preview(r,job,occupied=(),*,part=None,with_preflight=False):
    """Project the legacy multiview route without registering NX templates.

    job['items'] deliberately contains only P5 regions for material accounting.
    Rebuild P4 rows first, then let drills append P5 holes and sort the actual
    tools and centers. Only after grouping by cutting direction can we number
    the operations in program order. Two directions may share one support.
    """
    from copy import deepcopy
    import WorkbenchOriginal as original,WorkbenchProcess as process
    import WorkbenchLabels as labels,WorkbenchPreflight as conditions
    require(not job.get('strategy'),'请使用定轴方案的工序预览')
    axes=conditions.frame_keys(job['axes'],job['fixtures'])
    require(len(axes)==3 and axes[:2]==[Z,BACK] and axes[2] in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0)),
            '多面工位不符')
    plan_copy=deepcopy(r)
    lookup=plan_copy['process_lookup']
    rows=p4.build(plan_copy)
    require([v['feature_id'] for v in rows]==[v['feature_id'] for v in lookup['items'] if v['level']=='P4'],
            '多面孔工序与匹配清单不符')
    context=lookup.get('context',{})
    if 'machine' in context:machine.validate(context,[row['axis'] for row in rows])
    original.prepare(plan_copy,rows)
    chain=drills(plan_copy,rows,job)
    levels={v['feature_id']:v['level'] for v in lookup['items'] if v['level']!='REF'}
    groups={}
    entries={}
    for axis in axes:
        group=groups[axis]=[]
        for key,cutter in _legacy_mills(axis):
            entries[key]=dict(region=REGIONS[key][0])
            note='按余量决定 · ' if key in ('REST_LANDS','REST_BEVEL') else ''
            if key in ('SRC_BACK','REST_LANDS'):
                note+='前序 3D IPW · 最小材料厚度 %g mm · '%MULTIVIEW_REST_MM
            origin=labels.mill_preview(_legacy_mode(key))
            group.append((key,note+' · '.join([key,job['cuts'][cutter]['name'],REGIONS[key][0],origin])))
        for row,stage,tool,seg in chain:
            if tuple(seg['axis'])!=axis:continue
            key=stage['name']
            fid=row['feature_id']
            entries[key]=dict(stage=stage['stage'])
            detail=[key,tool['name'],levels[fid]+' · '+fid]
            detail.append(labels.drill_preview(stage['stage'],source=levels[fid]=='P4'))
            group.append((key,' · '.join(detail)))
    order=[key for group in groups.values() for key,_ in group]
    expected=[a['name'] for row in rows for a in row['native']]
    require(len(expected)==len(chain) and all(key in entries for key in expected),'多面孔工序缺少对应工位')
    titles=process.titles(order,entries,{},occupied)
    expanded={axis:[(titles[key],text) for key,text in group] for axis,group in groups.items()}
    if not with_preflight:return titles,expanded
    pre=legacy_preflight(part,plan_copy,job,rows,chain)
    require(order==[v['record']['name'] for v in pre['items']],'多面预览与生成前预检顺序不一致')
    return titles,expanded,pre


def _legacy_mills(axis):
    if axis==Z:return (('SRC_FRONT','D6-精'),)
    if axis==BACK:return (('SRC_BACK','D6-精'),('REST_LANDS','D2-精'),('REST_BEVEL','D3-精'))
    return (('SRC_SIDE','D4-精'),('REST_BOSS','D2-精'))


def _legacy_mode(key):
    return 'steep_finish' if key in ('REST_BEVEL','REST_BOSS') else 'rough'


def legacy_preflight(part,r,job,rows,chain):
    """Derive the three-view candidates before any CAM objects are created.

    The native template's inherited feeds/tolerances are not predictions. Only
    project values explicitly set by P4.bind and NativeDrill.make. bind_guard
    reads the effective values independently before GenerateToolPath.
    """
    import WorkbenchPreflight as pf,WorkbenchProcess as process,WorkbenchRegionPlan as schedule
    require(not job.get('strategy'),'多面预检入口与加工方案不符')
    process.check_config(r)
    cfg=r['config']
    require(all(k in cfg for k in ('spindle_rpm','cut_feed','approach_feed','retract_feed',
                                  'depth_per_cut','stepover','tolerance')),'缺少多面加工参数')
    axes=pf.frame_keys(job['axes'],job['fixtures'])
    lookup=r['process_lookup']
    frames=setups(lookup['context'],axes[-1]) if len(axes)==3 else None
    require(frames and all(axis==want['axis'] and tuple(frame['support'])==want['support']
                           and frame['station']==want['station']
                           for axis,frame,want in zip(axes,job['fixtures'],frames)),'多面预检装夹与机床不一致')
    # The first rows come from p4.build. drills appends only the unresolved
    # blind and radial holes; a dropped stage cannot become a shorter chain.
    features=[v for v in lookup['items'] if v['level']=='P4']
    features.extend(v for v in lookup['items'] if v['level']=='P5' and
                    v['kind'] in ('mv_sink_blind','radial_through_bore'))
    require(features and [v['feature_id'] for v in features]==[v['feature_id'] for v in rows]
            and len({v['feature_id'] for v in rows})==len(rows),'多面孔特征与刀具排程不符')
    expected={}
    for feature,row in zip(features,rows):
        kind=feature['kind']
        direction={'countersunk_through_bore':Z,'mv_sink_blind':BACK,'radial_through_bore':axes[-1]}
        subs=['SPOT_DRILLING','DRILLING'] if kind=='radial_through_bore' else ['DRILLING','COUNTERSINKING']
        require(kind in direction and row['kind']==kind and tuple(row['axis'])==direction[kind]
                and [v['stage']['subtype'] for v in row['native']]==subs,'多面孔工艺链或加工方向不符')
        for step in row['native']:
            require(step['name'] not in expected,'多面预检孔工序键重复')
            expected[step['name']]=(row['feature_id'],step['stage']['subtype'],direction[kind])
    cache={}
    records=[]
    for axis in axes:
        for key,cutter in _legacy_mills(axis):
            tool=job['cuts'][cutter]
            require(tool['name']==cutter and tool['sourcekind']=='flat','多面铣刀来源不符 '+key)
            mode=_legacy_mode(key)
            entry=pf._mill(key,tool,mode,job,cfg,None,cache)
            # complex_cam._feeds and _configure_contour bind all six values.
            entry.update(engage_feed=cfg['approach_feed'],departure_feed=cfg['retract_feed'],
                         step_feed=cfg['cut_feed'],wall_stock=0.,floor_stock=0.,
                         in_tolerance=entry['tolerance'],out_tolerance=entry['tolerance'])
            records.append(entry)
        for row,step,tool,seg in chain:
            if tuple(seg['axis'])!=axis:continue
            key=step['name']
            sub=step['stage']['subtype']
            require(expected.pop(key,None)==(row['feature_id'],sub,axis),
                    '多面孔工序缺失、重复或装夹错误 '+key)
            entry=pf._base(key,sub,tool,cfg,cache)
            require(entry['kind']=='drill','多面孔刀具类型不符 '+key)
            # NativeDrill uses SPOT_DRILLING for the COUNTERSINKING source
            # stage. Preserve the source subtype for the mapping audit.
            if sub in ('SPOT_DRILLING','COUNTERSINKING'):entry['kind']='spot'
            entry.update(depth=seg['depth'],hole_diameter=seg['diameter'],engage_feed=cfg['approach_feed'])
            require(all(pf._number(entry[k]) and entry[k]>0 for k in ('depth','hole_diameter','point_angle')),
                    '多面孔径、刀尖角或深度缺失 '+key)
            records.append(entry)
    require(not expected and len(chain)==2*len(rows),'多面孔工序未完整分配至装夹')
    for rec in records:
        require(rec.get('tool') and isinstance(rec.get('tool_id'),str) and rec['tool_id'].strip()
                and not rec['tool_id'].startswith('virtual:')
                and all(pf._number(rec.get(k)) and rec[k]>0 for k in ('d','fl','length','flutes')),
                '多面刀具标识、刃数或尺寸缺失 '+rec['name'])
    return schedule._assess_candidates(part,r,records)


def resolved(state,detail,replay):
    """Release a reviewed group only against an independently replayed, sampled result."""
    from WorkbenchCurrent import source_entries
    job=state['multiside']
    if (detail['warnings'] or detail['unresolved']!=[] or detail['pending'] or replay['pending']
            or replay['transient'] or replay['passed']!=state['operations']
            or not state['passages'] or not all(v['passed'] for v in state['passages'])
            or state['planar_recut']['status']!='clear'):return set()
    entries={e['name']:e for e in source_entries(state)}
    if set(entries)!=set(state['operations']):return set()
    motion=state[state['final_verification']]['motion']['operations']
    checked=set()
    for item in job['items']:
        fid=item['feature_id']
        names=job['links'].get(fid,[])
        if not names or not job['confirmed'].get(fid):continue
        if all(n in entries and entries[n].get('retained') and entries[n].get('native_builder')
               and not entries[n]['tool'].startswith('virtual:') and motion[n]['clear']
               and math.dist(entries[n]['axis'],motion[n]['axis'])<1.e-6
               and any(entries[n]['guard_tag']==p['guard_tag'] and tuple(entries[n]['axis'])==tuple(p['axis'])
                       for p in job['fixtures']) for n in names):
            checked.add(fid)
    return checked


def assess(folder,state,ctx,before,nx=None):
    import WorkbenchPassages as passages,WorkbenchRegions as regions
    phase=state['final_verification']
    job=state['multiside']
    after=regions.scans(folder,state,phase,ctx)
    if job.get('strategy')=='opposed':
        import WorkbenchProbeReview as review
        after,job['edge_review']=review.review(ctx,nx,folder,phase,after,job.get('oblique_review',[]))
    state['passages']=passages.verify(folder,phase,state)
    links={}
    confirmed={}
    for item in job['items']:
        fid=item['feature_id']
        names=[n for n in state['operations'] if n in REGIONS and item['kind'] in REGIONS[n][1]]
        if job.get('strategy'):
            import WorkbenchIndexed as indexed
            names=indexed.links(job,item,state['operations'])
            if floor_pair.active(job) and 'REST_LANDS' in names:
                rest,=[e for e in state['auxiliary'] if e['name']=='REST_LANDS']
                if not set(rest['face_tags']).intersection(item['face_tags']):names.remove('REST_LANDS')
        for row in state['rows']:
            if row['feature_id']==fid and row['status']=='PATH':
                names.extend(e['name'] for a in row['native']for e in a['attempts'] if e.get('retained'))
        links[fid]=names
        confirmed[fid]=all(not v['stock'] and not v['missing'] and not v['unsampled']
                           for v in (p4.counts(item,scan)for scan in after))
    job.update(links=links,confirmed=confirmed)
    if job.get('shell'):
        names=[n for n in state['operations'] if n in ('SRC_FRONT','SRC_SIDE','REST_LANDS')]
        for label,tags in job['shell_groups'].items():
            key='SHELL_'+label
            if job.get('web'):links[key]=web.links(label,state['operations'])
            elif job.get('strategy')=='opposed':links[key]=indexed.supplemental_links(label,state['operations'])
            else:links[key]=names
            confirmed[key]=all(not v['stock'] and not v['missing'] and not v['unsampled']
                               for v in (p4.counts(dict(face_tags=tags),scan) for scan in after))
    if job.get('web'):web.evidence(job,after,links,confirmed)
    if job.get('strategy')=='opposed':indexed.opposed_checks(job,state,after,links,confirmed)
    issues=[]
    if job.get('strategy')=='opposed' and not job['edge_review'].get('edge_probe',{}).get('passed'):
        issues.append('实体边界与网格距离待核')
    if any(v['stock'] for v in after):issues.append('仍有余量')
    if any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in after):issues.append('材料或网格需复核')
    if not all(v['passed'] for v in state['passages']):issues.append('通孔待复核')
    if not all(confirmed.values()) or not all(links.values()):issues.append('分区未完整覆盖')
    if job.get('oblique_review') and not job.get('edge_review',{}).get('oblique_ok'):issues.append('微小字壁改用斜向测点，需复核')
    if state[phase].get('motion',{}).get('unresolved')!=[]:issues.append('刀位待复核')
    state['retained_repair_count']=sum(n.startswith('REST_') or n in web.END.values() for n in state['operations'])
    clear_text='双档复核后无未决点' if job.get('edge_review',{}).get('confirmed') else '双档未检出残料'
    state['planar_recut']=dict(version=1,status='review' if issues else 'clear',reason='、'.join(issues) or clear_text,
                              initial=[v['stock'] for v in before],final=[v['stock'] for v in after])


def verify_origins(text,names,origin):
    blocks=text.split('TOOL PATH/')[1:]
    require([b.split(',',1)[0] for b in blocks]==names,'刀位工序清单不符')
    for b in blocks:
        frames=[list(map(float,l[5:].split(',')))for l in b.splitlines() if l.startswith('MSYS/')]
        require(len(frames)==1 and len(frames[0])==9 and math.dist(frames[0][:3],origin)<.0002,
                '刀路加工原点变化 '+b.split(',',1)[0])


def bind_shoulder(local,nx,row,tool,ev,seg,route):
    """Cut only the annular seat from its cone rim to the measured flat."""
    import complex_cam as cc
    require(row['kind']=='indexed_port' and ev['index']==2 and
            row['native'][0].get('status')=='CHECKED','台肩缺少前置钻孔')
    upper=row['dimensions']['axial_segments'][0]
    require(upper['face_tag']==seg['face_tag'] and
            abs(seg['center'][2]-seg['depth']-upper['bottom_z'])<1.e-5,'台肩底面或孔壁变化')
    import WorkbenchIndexed as indexed
    first,=row['native'][0]['attempts']
    read=first['motion_readback']
    pilot=route['pilot']
    require(first['retained'] and first['name']==route['drill_op'] and first['tool']==route['tool']
            and route['mill']==tool['selected_id'] and route['shoulder_op']==ev['name']
            and all(first['segment'][k]==v for k,v in pilot.items())
            and all(seg[k]==v for k,v in route['shoulder'].items())
            and read['return_verified'] and tuple(read['axis'])==Z and abs(read['feedto']+pilot['depth'])<.001,
            '底孔实测位置、深度、退刀或刀具与预览不符')
    cfg=local['cfg']
    seat=indexed.seat_plan(pilot,seg,route['tip_mm'],tool,cfg['depth_per_cut'],cfg['tolerance'])
    require(seat==route['seat_plan'],'台肩进刀条件发生变化')
    op=p4.bind_hole(local,nx,row,tool,ev['name'],seg)
    factory=local['setup'].CAMOperationCollection.CreateBuilder
    mode=nx.CAM.CylinderMillingBuilder.DepthPerRevolutionTypes.RampAngle
    patterns=nx.CAM.CylinderMillingBuilder.CutPatternTypes
    # In NX 2412 switching to planar Spiral in this commit would discard
    # the safe helix fallback and leave the template's 15 degree value.
    with cc._core._builder(factory(op)) as b:
        b.DepthPerRevolution=mode
        cc._core._value(b,'RampAngle',1.)
        cc._core._commit(b)
    if seat['pattern']=='Spiral':
        with cc._core._builder(factory(op)) as b:
            require(b.DepthPerRevolution==mode and abs(b.RampAngle.Value-1.)<1.e-6,
                    '台肩预设螺旋切入角未生效')
            b.BlankDiameter=nx.CAM.CylinderMillingBuilder.BlankDiameterTypes.Diameter
            b.StartDiameter.Intent=nx.CAM.ParamValueIntent.PartUnits
            cc._core._value(b,'StartDiameter',pilot['diameter'])
            b.CutPattern=patterns.Spiral
            cc._core._value(b,'AxialDistance',seat['layer_limit_mm'])
            cc._core._commit(b)
    with cc._core._builder(factory(op)) as b:
        hs,=b.Geometry.HoleBossGeom.HoleList.GetContents()
        face=local['faces'][seg['face_tag']]
        feature,=b.GetFeatureGeometry().GeometryList.GetContents()
        # NX 2412 normalizes UseModelDepth to False on a selected STEP2HOLE
        # segment. Check the committed area and explicit depth, then the CLSF.
        require(b.CutPattern==getattr(patterns,seat['pattern']),'台肩切削模式变化')
        if seat['pattern']=='Spiral':
            # NX 2412 returns an undocumented 2 after committing Spiral on
            # STEP2HOLE. Do not interpret it as a diameter. Both stored sizes,
            # the preceding drill and the emitted path must agree independently.
            direct=b.BlankDiameter==nx.CAM.CylinderMillingBuilder.BlankDiameterTypes.Diameter
            observed=str(b.BlankDiameter)=='2' and abs(b.HelixDiameter.Value-pilot['diameter'])<1.e-6
            require((direct or observed) and abs(b.StartDiameter.Value-pilot['diameter'])<1.e-6 and b.CollisionCheck
                    and b.NonCuttingBuilder.CollisionCheck,'台肩预孔直径或碰撞检查未生效')
            ev.update(prebore_mm=b.StartDiameter.Value,blank_mode=str(b.BlankDiameter))
        require(b.DepthPerRevolution==mode and abs(b.RampAngle.Value-1.)<1.e-6,
                '台肩切入模式或角度异常 %s / %g'%(b.DepthPerRevolution,b.RampAngle.Value))
        require(face.Tag in [f.Tag for f in hs.GetMachiningFeature().GetFaces()],'台肩面绑定异常')
        require(abs(hs.Depth-seg['depth'])<.001 and abs(hs.Diameter-seg['diameter'])<.001,
                '台肩深度或孔径回读异常 %g / %g'%(hs.Depth,hs.Diameter))
        area=str(feature.GetFeature().GetMachiningArea(face))
        require(area==seg['area']=='FACES_CYLINDER_1','台肩区域异常 '+area)
        ev.update(ramp_degrees=b.RampAngle.Value,use_model_depth=bool(b.GetFeatureGeometry().UseModelDepth),
                  native_area=seg['area'],segment=seg,
                  nx_type=type(op).__name__,adapter='hole_making/HOLE_MILLING')
    for k,v in [('SOURCE',ev['stage']['template']),('SUBTYPE','HOLE_MILLING'),
                ('HASH',ev['stage']['native_sha256']),('STEP',str(ev['index'])),('ADAPTER',ev['adapter'])]:
        op.SetUserAttribute('XC_P4_'+k,-1,v,nx.Update.Option.Now)
    return op


def through_segments(chain):
    targets={}
    for row,_,_,seg in chain:
        if row['kind'] not in ('through_bore','radial_through_bore'):continue
        key=seg['face_tag']
        require(list(row['face_tags'])==[key],'通孔需对应唯一圆柱面')
        first=targets.setdefault(key,(row['feature_id'],seg))
        require(first[0]==row['feature_id'] and math.dist(first[1]['axis'],seg['axis'])<1.e-6,
                '同一孔壁的加工方向或特征不一致')
    return [dict(kind='inclined_through_bore',segments=[s]) for _,s in targets.values()]


def region_faces(items, info, kinds, *, seeds=False, types=None):
    """Keep each selected region together. NX face tags depend on prior parts."""
    def key(tag):
        face=info[tag]
        bounds=face['bounds']
        require(len(bounds)==6 and all(math.isfinite(v) for v in bounds),'补加工区域范围无效')
        return tuple(round(v,7) for v in bounds)+(face['uf_type'],)
    groups=[]
    for item in items:
        if item['kind'] not in kinds:continue
        tags=item['dimensions']['seed_face_tags'] if seeds else item['face_tags']
        tags=sorted((t for t in tags if types is None or info[t]['uf_type'] in types),key=key)
        if tags:groups.append(tags)
    return list(dict.fromkeys(t for group in sorted(groups,key=lambda g:tuple(map(key,g))) for t in group))


def legacy_bore_targets(r,job,rows,chain):
    """Recover complete Parametric face sets, never wrappers from the rolled-back scan."""
    from xc_nx_features import AXES
    require(not job.get('strategy') and rows,'多面预绑定缺少独立孔排程')
    report=r['nx_feature_recognition']
    groups={tuple(axis):{} for axis in job['axes']}
    scans={Z:report}
    scans.update((AXES[k],v) for k,v in report['other_directions'].items() if k in AXES and AXES[k]!=Z)
    rules={'countersunk_through_bore':(Z,'STEP1HOLE',2),
           'mv_sink_blind':(BACK,'STEP1POCKET',3),
           'radial_through_bore':(tuple(job['axes'][-1]),'STEP1HOLE',1)}
    faces={f['tag']:f['uf_type'] for f in r['analysis']['faces']}
    source={v['feature_id']:v for v in r['process_lookup']['items']
            if v['level']!='REF' and v['kind'] in rules}
    seen=set()
    pending={}
    for row in rows:
        uid=row['feature_id']
        feature=source.pop(uid,None)
        require(feature and feature['kind']==row['kind'],'多面孔特征缺少唯一来源 '+uid)
        axis,typ,count=rules[row['kind']]
        tags=frozenset(row['face_tags'])
        seed,=row['dimensions']['seed_face_tags']
        require(tuple(row['axis'])==axis and axis in groups and len(tags)==count==len(row['face_tags'])
                and tags==frozenset(feature['face_tags']) and len(feature['face_tags'])==count
                and tuple(feature['dimensions']['seed_face_tags'])==(seed,) and seed in tags
                and all(faces.get(tag)==(16 if tag==seed else 17) for tag in tags)
                and seen.isdisjoint(tags),'多面孔壁、锥面或加工轴归属不符 '+uid)
        scan=scans.get(axis)
        require(scan and scan['status']=='ok' and scan['restored'] is True
                and tuple(scan['direction'])==axis
                and [m['status'] for m in scan['modes'] if m['mode']=='Parametric']==['ok'],
                '多面孔缺少同方向的 NX 参数化识别证据 '+uid)
        types=[obs['type'] for f in scan['features'] if len(f['face_tags'])==count
               and frozenset(f['face_tags'])==tags for obs in f['observations'] if obs['mode']=='Parametric']
        require(types==[typ],'多面孔完整面集未唯一匹配 NX '+typ+' '+uid)
        groups[axis][tags]=typ
        seen.update(tags)
        for step in row['native']:
            require(step['name'] not in pending,'多面孔绑定工序键重复')
            pending[step['name']]=(uid,axis,seed)
    for row,step,_,seg in chain:
        require(pending.pop(step['name'],None)==(row['feature_id'],tuple(seg['axis']),seg['face_tag']),
                '多面工序与预绑定孔壁不符 '+step['name'])
    require(not source and not pending,'多面孔预绑定排程不完整')
    return {axis:targets for axis,targets in groups.items() if targets}


def legacy_bore_features(part,body,nx,r,groups):
    """Commit once per access direction, then reacquire every live CAM feature."""
    import WorkbenchIndexed as indexed
    require(part.Tag==r['analysis']['part_tag']==body.OwningPart.Tag and body.Tag==r['analysis']['body_tag'],
            '多面孔目标实体或工作部件已变化')
    before={f.Tag for f in part.CAMFeatures}
    expected={}
    for axis,targets in groups.items():
        matched=indexed._commit_bores(part,body,nx,targets,(axis,))
        require(set(matched)==set().union(*targets),'多面孔预绑定面集不完整')
        for tags,typ in targets.items():
            ident,={matched[tag].Tag for tag in tags}
            require(ident and ident not in expected and ident not in before,'多面孔加工特征重复')
            expected[ident]=(tags,typ)
    live={f.Tag:f for f in part.CAMFeatures}
    require(expected and set(live)==before|set(expected),'多面孔提交后加工特征集合变化')
    bound={}
    for ident,(tags,typ) in expected.items():
        f=live[ident]
        actual=list(f.GetFaces())
        require(str(f.Type)==typ and len(actual)==len(tags) and {a.Tag for a in actual}==tags
                and all(a.GetBody().Tag==body.Tag for a in actual),'多面孔提交后类型或归属面变化')
        bound.update(dict.fromkeys(tags,f))
    return bound


def execute(part,nx,r,folder,state,job):
    import WorkbenchOriginal as original,WorkbenchNativeDrill as native,WorkbenchP4Recheck as qc
    rows=state['rows']
    import WorkbenchIndexed as indexed
    routed=bool(job.get('strategy'))
    chain=indexed.sequence(r,job,state,nx) if routed else drills(r,rows,job)
    if routed:
        import WorkbenchPreflight as conditions
        pre=conditions.candidate_check(part,r,job,chain)
        (folder/'preflight.json').write_text(json.dumps(pre,ensure_ascii=False,allow_nan=False),'utf8')
        require(pre['allowed'] and pre['simulation_only'] and not pre['production_release'],'工艺预检拒绝生成 '+'；'.join(pre['errors'][:3]))
        import hashlib
        state['preflight_sha256']=hashlib.sha256((folder/'preflight.json').read_bytes()).hexdigest()
        state['preflight']=pre['summary']
    else:
        import WorkbenchRegionPlan as schedule
        pre=legacy_preflight(part,r,job,rows,chain)
        schedule.seal(pre,folder,state)
        targets=legacy_bore_targets(r,job,rows,chain)
    tools=list(job['cuts'].values())+[v[2] for v in chain]
    ctx=p4.context(part,nx,r,[dict(kind='tool',tools=[v])for v in tools],'SRC')
    require(not ctx.get('unavailable'),'刀具创建失败 '+str(ctx.get('unavailable')))
    ctx.update(fixtures=[p4.virtual_base(part,nx,ctx['bounds'])],planar_probe=True,marking_faces=job.get('marking_faces',[]))
    import WorkbenchRegions as regions,WorkbenchRecut as rest
    if job.get('strategy')=='opposed':
        ctx['target_edges']=r['analysis']['edges']
        ctx['bound_bores']=indexed.opposed_features(part,ctx['body'],job,nx)
    elif job.get('strategy')=='channel':
        ctx['bound_bores']=indexed.channel_features(part,ctx['body'],job,nx)
        require(all(seg['face_tag'] in ctx['bound_bores'] for _,_,_,seg in chain),
                '流道钻孔刀路未能绑定已提交的孔特征')
    elif job.get('strategy')=='prismatic':
        # Rebind each through cylinder once after preview rollback. Re-use its
        # CAM feature for spotting and drilling, including rotary positions.
        if job.get('shell'):
            ctx['shoulder_roots']=list(web.shoulders(r['analysis']))
        selected=through_segments(chain)
        ctx['bound_bores']=regions.indexed_features(part,ctx['body'].Tag,selected,nx)
    elif not routed:
        # Repeated CreateFeatures([face]) can consult a deleted FBM object
        # when NX 2412 switches parts. Do not fall back to another face scan.
        ctx['bound_bores']=legacy_bore_features(part,ctx['body'],nx,r,targets)
    if ctx.get('bound_bores'):
        job['bound_bores']={k:int(f.Tag) for k,f in ctx['bound_bores'].items()}
    import WorkbenchRegionPlan as schedule
    schedule.bind_guard(ctx,nx,r,state,folder,pre)
    state.update(tools=ctx['tool_readback'],fixture=dict(model='virtual_test_plate',gap_mm=6.),auxiliary=[],
                 stock_targets=[],multiside=job)
    from WorkbenchCurrent import source_entries
    ops=[]
    def flush():
        (folder/'stages.json').write_text(json.dumps(state,ensure_ascii=False),'utf8')
    def keep(op,ev,t):
        ev.update(tool=t['selected_id'],guard_tag=int(guard.Tag),axis=axis)
        flush()
        ev.update(p4.checked_path(ctx,nx,op),retained=True)
        ops.append(op)
        state['operations'].append(op.Name)
        flush()
    def cut_holes(ports):
        for row,a,t,seg in chain:
            if tuple(seg['axis'])!=axis or (row['kind']=='indexed_port')!=ports:continue
            state['attempting']=a['name']
            flush()
            ev=dict(name=a['name'],stage=a['stage'],index=a['index'])
            if axis!=support:seg.update(backing=list(support))
            shoulder=a['stage']['subtype']=='HOLE_MILLING'
            if shoulder:
                op=bind_shoulder(local,nx,row,t,ev,seg,job['port_routes'][row['feature_id']])
            else:
                if not routed:
                    require(seg['face_tag'] in local.get('bound_bores',{}),'多面钻孔缺少已提交孔特征')
                op=native.make(local,nx,row,t,ev,seg,prepared_axis=axis)
            a['attempts'].append(ev)
            keep(op,ev,t)
            cls=folder/(op.Name+'_0.cls')
            ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
            ev['clsf_sha256']=qc.sha(cls)
            if not shoulder:ev['motion_readback']=native.linear_check(cls.read_text('gb18030'),ev['segment'])
            a['status']='CHECKED'
            if a['index']==len(row['native']):row['status']='PATH'
            flush()
    def mill(name,cutter,mode='rough',tags=(),feature=None):
        state['attempting']=name
        flush()
        tool=job['cuts'][cutter]
        row=dict(feature_id=name,axis=axis,rule='MV_'+mode,face_tags=list(tags))
        if mode=='bore':
            seg,=p4.cylinders(local,feature)
            row.update(feature,segments=[seg])
            ev=dict(name=name,face_tags=list(tags),region='反面平底孔',segment=seg,feature_id=row['feature_id'])
            state['auxiliary'].append(ev)
            keep(p4.bind_hole(local,nx,row,tool,name,seg),ev,tool)
            return
        ev=dict(name=name,face_tags=list(tags),region='浅凹区' if name=='REST_MARK' else '光刀' if name.startswith('FINISH_') else REGIONS[name][0])
        if job.get('strategy')=='channel':
            ev['region']=indexed.CHANNEL_REGIONS[name]
        state['auxiliary'].append(ev)
        if job.get('strategy')=='opposed':
            ev['region']={'FINISH_FRONT':'正面底壁精修','FINISH_BACK':'反面底壁精修','SRC_FRONT':'正面开粗、型腔和轮廓','REST_LANDS':'正面局部余量清根',
                          'SRC_BACK':'反面台阶和出口','REST_BEVEL':'入口和异形内轮廓倒角精修','REST_MARK':'浅凹区及字槽试铣','REST_SHARP':'锐角浅槽分区微铣','REST_CORNER':'内斜面与直壁交角局部清根'}[name]
            if name=='REST_LANDS' and job.get('port_routes'):
                ev['region']='正面型腔和外形清根' if not job['port_fallback'] else '正面清根与剩余孔铣削'
        origin=local
        if floor_pair.active(job):
            floor_pair.apply(job,name,tool,row,ev)
            if not tags:row['index_links']=True
        if job.get('web'):web.apply(job,name,tool,row,ev)
        if 'channel_pair' in job and name in ('ROUGH_SIDE','FINISH_SIDE'):
            import WorkbenchChannel as channel
            channel.apply(job,name,tool,row,ev)
        if job.get('strategy')=='opposed':
            row['local_links']=True
            if name.startswith('FINISH_'):
                row.update(ipw_rest=True,rest_min=.015)
                if name=='FINISH_BACK' and job.get('open_back'):
                    row['follow_ledge']=True
                    ev['region']='反面开放台阶 · 沿零件轮廓精修'
                origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=4.0))
            if name in ('SRC_FRONT','SRC_BACK'):
                row.update(allowance=job['bulk']['allowance'])
                ev.update(rough_allowance_mm=row['allowance'])
            if name in ('REST_LANDS','REST_MARK','REST_SHARP','SRC_BACK'):row['ipw_rest']=True
            if name in ('REST_LANDS','SRC_BACK'):row['rest_min']=.025
            if name=='REST_LANDS':origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=1.5))
            if name in ('SRC_FRONT','SRC_BACK'):
                origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=job['bulk']['stepdown']))
        if name in ('REST_MARK','REST_SHARP'):
            import WorkbenchMicroTrial as micro
            spacing=micro.marking_step(name,tool,local['cfg'].get('stepover'))
            origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=.08,stepover=spacing))
        if mode=='steep_finish':
            origin=dict(local,cfg=dict(local['cfg'],depth_per_cut=.04 if name=='REST_BEVEL' and job.get('strategy')=='opposed' else .016 if name=='REST_BEVEL' else .025,steep_angle=30.))
        if mode=='rough':row['closed_helix_deg']=1.
        if not routed and mode=='rough' and name in ('SRC_BACK','REST_LANDS'):
            require(axis==BACK and support==BACK and state['operations'][:1]==['SRC_FRONT']
                    and job['fixtures'][1]['guard_tag']==int(guard.Tag)
                    and job['fixtures'][0]['guard_tag']!=int(guard.Tag),'反面在制品缺原装夹或加工方向')
            if name=='REST_LANDS':
                require(tags and state['original_operations']==state['operations'] and state['operations'][-1]=='SRC_BACK'
                        and state['original']['status']=='MESH_GENERATED','反面清根缺少同序中间毛坯')
            row.update(ipw_rest=True,rest_min=MULTIVIEW_REST_MM)
        if (routed and name=='REST_LANDS' and mode=='rough' and not tags
                and tool.get('sourcekind')=='flat' and side_rest_chain(state,axis,state['operations'],int(guard.Tag))):
            row['ipw_rest']=True
        if job.get('strategy')=='opposed':
            rates=job['trial_rates'].get(cutter)
            if rates:
                require(indexed.simulation_rates(cutter,origin['cfg'])==rates,'预览进给与生成参数不符')
                origin=dict(origin,cfg=dict(origin['cfg'],**rates))
                ev.update(simulation_only=rates)
        if tool.get('sourcekind')=='micro':
            import WorkbenchMicroTrial as micro
            rates=micro.bind(pre,name,tool,mode,origin['cfg'])
            row['micro_trial']=True
            ev.update(simulation_only=rates)
            origin=dict(origin,cfg=dict(origin['cfg'],**rates))
        keep(p4.bind(origin,nx,row,tool,name,mode),ev,tool)
    guards={(1,Z):ctx['fixtures'][0]}
    for fixture in job['fixtures']:
        axis=fixture['axis']
        support=fixture['support']
        mount=(fixture['station'],support)
        if mount not in guards:guards[mount]=qc.direction_guard(part,nx,ctx['body'],support)
        guard=guards[mount]
        fixture['guard_tag']=int(guard.Tag)
        local=original.orient(ctx,nx,dict(axis=axis,local_origin=ctx['cfg']['mcs_origin']),dict(name='MV_'+str(len(ops))))
        local=dict(local,fixtures=[guard],oriented_guard=True,cfg=dict(ctx['cfg'],rough_tolerance=.001,tolerance=.001,finish_stepdown=.035))
        import WorkbenchStations as stations
        local['program']=stations.select(ctx,nx,support,fixture.get('station'))
        if routed:
            def intermediate():
                nonlocal before
                if 'channel_pair' in job and tuple(axis)==tuple(job['side']):
                    import WorkbenchChannelProof as proof
                    require(before and state['operations'][-1]=='ROUGH_SIDE'
                            and 'channel_rough' not in state,'流道件前序找平或横向开粗结果不符')
                    state['channel_rough_operations']=list(state['operations'])
                    state['attempting']='channel_rough'
                    flush()
                    p4.verify(ctx,ops,nx,folder,'channel_rough',state)
                    flush()
                    both=regions.scans(folder,state,'channel_rough',ctx)
                    proof.stock(state,both)
                    require(all(rest.valid(e) for e in source_entries(state)), '流道侧面开粗前缀存在未核工序')
                    return {int(t)for v in both for t,x in v['faces'].items()if x['stock']}
                state['original_operations']=list(state['operations'])
                state['attempting']='original'
                flush()
                p4.verify(ctx,ops,nx,folder,'original',state)
                flush()
                if ctx.get('oblique_tags'):job['oblique_review']=sorted(ctx['oblique_tags'])
                before=regions.scans(folder,state,'original',ctx)
                require(not any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in before)
                        and state['original'].get('motion',{}).get('unresolved')==[]
                        and all(rest.valid(e) for e in source_entries(state)),'首轮材料或刀路检查异常')
                return {int(t)for v in before for t,x in v['faces'].items()if x['stock']}
            def after_finish():
                require(floor_pair.active(job) and state['operations']==['SRC_FRONT','FINISH_FRONT'],
                        '精修后采样的工序范围不符')
                state['attempting']='floor_finish'
                flush()
                p4.verify(ctx,ops,nx,folder,'floor_finish',state)
                flush()
                both=regions.scans(folder,state,'floor_finish',ctx)
                require(not any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in both)
                        and state['floor_finish'].get('motion',{}).get('unresolved')==[]
                        and all(rest.valid(e) for e in source_entries(state)),'精修后材料或刀路异常，已停止补加工')
                return {int(t)for v in both for t,x in v['faces'].items()if x['stock']}
            indexed.regions(job,axis,mill,intermediate,lambda:cut_holes(True),after_finish)
        elif axis==Z:
            mill('SRC_FRONT','D6-精')
        elif axis==BACK:
            mill('SRC_BACK','D6-精')
            state['original_operations']=list(state['operations'])
            state['attempting']='original'
            flush()
            p4.verify(ctx,ops,nx,folder,'original',state)
            flush()
            before=regions.scans(folder,state,'original',ctx)
            require(not any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in before)
                    and state['original'].get('motion',{}).get('unresolved')==[]
                    and all(rest.valid(e) for e in source_entries(state)),'初次材料检查或刀路诊断异常，已停止补加工')
            seen={int(t)for v in before for t,x in v['faces'].items()if x['stock']}
            floors=region_faces(job['items'],ctx['info'],('mv_land','mv_slot'),seeds=True)
            if any(seen.intersection(v['face_tags'])for v in job['items'] if v['kind'] in REGIONS['REST_LANDS'][1]):
                mill('REST_LANDS','D2-精',tags=floors)
            bevel=region_faces(job['items'],ctx['info'],('mv_bevel',))
            if seen.intersection(bevel):mill('REST_BEVEL','D3-精','steep_finish',bevel)
        else:
            mill('SRC_SIDE','D4-精',tags=job['base'])
            bosses=region_faces(job['items'],ctx['info'],('mv_boss',),types=(16,17))
            mill('REST_BOSS','D2-精','steep_finish',bosses)
        cut_holes(False)
    if not routed:
        retained=set(state['operations'])
        order=[v['record']['name'] for v in pre['items']
               if not v['conditional'] or v['record']['name'] in retained]
        require(state.get('prepath_sha256') and order==state['operations'],'多面算前参数或工序顺序不完整')
    if floor_pair.active(job):floor_pair.check_chain(state)
    if job.get('web'):web.check_chain(state)
    if 'channel_pair' in job:
        import WorkbenchChannelProof as proof
        proof.check_chain(state)
    state['attempting']='ipw'
    flush()
    p4.verify(ctx,ops,nx,folder,'cleanup',state)
    state['final_verification']='cleanup'
    flush()
    job['origin']=list(ctx['cfg']['mcs_origin'])
    verify_origins((folder/'cleanup.cls').read_text('gb18030'),state['operations'],job['origin'])
    assess(folder,state,ctx,before,nx)
    regions.stamp(ctx,nx,state,ops)
    if job.get('web'):
        import WorkbenchCutWitness as witness
        witness.collect(folder,state,ops)
    import WorkbenchAccess as access
    state['index_measurement']=access.measured(ops,state,nx)
    state.pop('attempting',None)
    state['status']='REVIEW'
    flush()
    return state,ops
