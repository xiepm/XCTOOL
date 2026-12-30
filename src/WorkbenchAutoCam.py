"""Bind the existing complete XC two-page UI to the current Workbench part."""
import copy
from contextlib import nullcontext
import json
from pathlib import Path
import MosmNative as m
import WorkbenchXctool as xc
import WorkbenchStrategy as strategy
import WorkbenchLabels as labels
import WorkbenchStations as stations


def _current_status(info):
    """Keep the process review separate from the count of held features."""
    s=info.get('parameter_summary') or {}
    count=len(info['operations'])
    pending='参数未核清'
    if (count and s.get('count')==count and all(type(s.get(k)) is int
            and 0<=s[k]<=count for k in ('errors','review'))):
        pending='参数待核 %d 道'%s['review']
        if s['errors']:
            pending='参数拦截 %d 道 · '%s['errors']+pending
    parts=[pending,'未完成 %d 项'%len(info['held'])]
    fixed=info.get('fixed_axis') or {}
    if fixed.get('checks'):
        fine=fixed['checks'][-1]
        if fixed.get('simulation_clear') is True and not info['held'] and not s.get('errors'):
            parts.append('仿真通过')
        else:
            parts.append('仿真需复查')
        parts.append('原始余料/缺料 %d/%d'%(fine['stock'],fine['missing']))
        unresolved=(fixed.get('edge_review') or {}).get('unresolved')
        if unresolved:
            left=unresolved[-1]
            parts.append('复核未决 %d/%d'%(left['stock'],left['missing']))
        parts.append('虚拟刀 %d · 定制刀 %d'%(fixed['virtual'],fixed.get('custom',0)))
    else:
        parts.append('复核工序与装夹')
    return ' · '.join(['未放行']+parts)


def _generated_rows(folder,info,preview_titles):
    """Display committed NC order. Do not infer execution from the candidate list."""
    import hashlib
    import WorkbenchStations as stations

    def checked(name,field):
        raw=(folder/name).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=info[field]:
            raise ValueError('文件摘要不符 '+name)
        data=json.loads(raw)
        if data.get('production_release') is not False:
            raise ValueError('缺少试算标记 '+name)
        return data

    order=info['operations']
    if not stations.captions(info) or info.get('production_release') is not False:
        raise ValueError('缺少本批的装夹或试算信息')
    audit=checked('parameters.json','parameters_sha256')
    if (audit['summary']!=info['parameter_summary'] or audit['summary']['count']!=len(order)
            or [op['id'] for op in audit['operations']]!=order):
        raise ValueError('工序与回读参数顺序不符')
    by_id={op['id']:op for op in audit['operations']}
    skipped=[]
    if info.get('comparison_sha256') or info.get('preflight_comparison') is not None:
        check=checked('preflight_comparison.json','comparison_sha256')
        summary=check['summary']
        if summary!=info['preflight_comparison'] or summary['actual']!=len(order):
            raise ValueError('预检对照与实际工序不符')
        actual={};seen=set()
        for row in check['items']:
            key=row['id']
            if key in seen:raise ValueError('预检对照工序重复 '+key)
            seen.add(key)
            i=row['actual_index']
            if row['status']=='conditional_not_executed':
                if row['conditional'] is not True or i is not None or key in by_id:
                    raise ValueError('条件工序状态不符 '+key)
                skipped.append((key,row.get('label')))
            elif row['status']=='missing':
                if i is not None or key in by_id:raise ValueError('未生成项已在工序中 '+key)
            elif type(i) is not int or i in actual or not 1<=i<=len(order) or key!=order[i-1]:
                raise ValueError('预检对照中的实际顺序不符 '+key)
            else:actual[i]=key
        if len(actual)!=len(order) or len(skipped)!=summary['conditional_not_executed']:
            raise ValueError('预检对照工序数不符')
    rows=[]
    if info.get('program'):
        rows.append((info['program']['label'],'已生成 %d 道 · %d 次装夹 · 仅仿真'%(len(order),len(info['stations']))))
    for group in info['stations']:
        rows.append((group['label'],'本次装夹 · %d 道'%len(group['operations'])))
        chains={a['operations'][0]:a for a in group.get('chains',())}
        for key in group['operations']:
            if key in chains:rows.append((chains[key]['label'],'孔工艺链'))
            a=by_id[key]
            rec=a['record']
            if a['label']!=info['labels'][key] or rec['name']!=key:
                raise ValueError('工序名称与参数记录不符 '+key)
            review=a['assessment']
            title='参数拦截' if review['errors'] else '参数待核' if review['review'] else '仅仿真'
            reason=review['errors'] or review['review']
            tool=rec.get('tool') or '刀具待核'
            if rec.get('source_name') and rec['source_name']!=tool:
                tool=rec['source_name']+' / '+tool
            detail=' · '.join([title,tool,key]+reason[:1])
            native=labels.template_readback(a)
            detail+=' · '+(native or 'NX 工序模板回读待核')
            rows.append((a['label'],detail))
    if skipped:
        import WorkbenchPreflightComparison as comparison
        rows.append(('未执行的条件工序','%d 道 · 不计入已生成工序'%len(skipped)))
        # Older receipts kept just the ID. Fill only that gap from the preview
        # or a conservative key-based title if the dialog has been closed.
        chosen={k:v if v and v!=k else preview_titles.get(k) for k,v in skipped}
        used={v.upper() for v in info['labels'].values()}
        missing={k:{} for k,v in chosen.items() if not v}
        if missing:
            chosen.update(comparison.historical_titles(missing,used|{v for v in chosen.values() if v}))
        for key,label in chosen.items():
            if label.upper() in used:label+=' · 未执行 ['+key+']'
            used.add(label.upper())
            rows.append((label,'本次未执行 · '+key))
    return rows


def _render_generated(dialog,info):
    """A display problem after commit must never ask NX to apply the job again."""
    try:
        folder,bound=dialog.c.current_job
        if bound is not info:raise ValueError('当前工程回执已切换')
        data=_generated_rows(folder,info,getattr(dialog,'preview_titles',{}))
    except Exception as exc:
        data=[('生成后清单待核','请以 NX 工序导航器为准 · '+str(exc))]
    tree=dialog.blocks['treeOper']
    nodes=dialog.nodes['treeOper']
    tree.Redraw(False)
    try:
        for node in nodes:tree.DeleteNode(node)
        nodes.clear()
        for title,detail in data:dialog.row('treeOper',title,detail)
    finally:tree.Redraw(True)


def _csv_note(plan,stage,feature):
    return (labels.csv_origin(plan,stage,feature)+' · 原表第 %d 行'%stage['line']+
            ' · '+(labels.native_origin(stage) or '原生模板待核'))


def _csv_row(csv,checked,origin,a):
    row=checked[a['line']]
    src=row['source']
    if (a['csv_sha256']!=origin['sha256'] or a['row_sha256']!=src['row_sha256'] or
            (src.get('block_line') or src['line'])!=origin['line'] or
            a['parameter_source']!=row['fields'] or row['fields']['tool_name']!=a['tool'] or
            row['fields']['process_type']!=a['process_type'] or csv.native_key(row)!=(a['template'],a['subtype'])):
        raise ValueError('原表第 %d 行与预览不符'%a['line'])
    return row


def _csv_preview(part,plan):
    """Read the independent CSV schedule without registering templates or creating CAM objects."""
    import WorkbenchCsv as csv,WorkbenchCsvFrame as frame,WorkbenchCsvTools as tools
    import WorkbenchCsvBores as bores,WorkbenchCsvCycles as cycles,WorkbenchCsvPocket as pocket
    import WorkbenchMatch as match,WorkbenchRegionPlan as schedule,WorkbenchPreflight as conditions
    q=plan['process_lookup']
    if schedule.exterior_chain(plan):
        pre,entries=schedule.exterior_schedule(part,plan)
        axis=(0.,0.,1.)
        names=stations.PreviewNames(part)
        rows=conditions.candidate_rows({axis:entries},pre,names.occupied)[axis]
        return dict(preflight=pre,rows=rows,station=names.station(1,axis),program=names.program(),entries=entries,
                    drilling=False,exterior=True)
    drilling=bores.independent(plan)
    if not drilling and not pocket.independent(plan):return None
    frames=frame.ordered(plan)
    if not frames or len(frames)+1!=len(q['items']) or any(v['kind']=='exterior' for v in frames):
        raise ValueError('独立原表包含额外工序，无法核对预览')
    import WorkbenchBoreFinish as finish
    bore_finish=drilling and finish.scope(plan)
    if drilling:
        if not (bore_finish or schedule.three_step_drilling(frames) or schedule.bore_milling(plan)):return None
        bores.check_plate(plan,frames)
    else:pocket.validate_volume(plan,frames)
    role='hole' if drilling else 'frame'
    ref=plan['workbench_binding']['resources'][role]
    checked=csv.validate_rows(ref,match.source_table(role,ref),match.checked(ref))
    tool_ref=q['tool_library']
    library=tools.Library(tool_ref)
    sources={};segments={};entries=[]
    for i,item in enumerate(frames,1):
        origin=item['source']
        if origin['sha256']!=ref['sha256'] or Path(origin['path']).resolve()!=Path(ref['path']).resolve():
            raise ValueError('独立原表与选择不一致，请重新匹配')
        if drilling and not bore_finish:segments[item['feature_id']]=cycles.segment(plan,item)
        for j,a in enumerate(item['stages'],1):
            row=_csv_row(csv,checked,origin,a)
            if bore_finish:
                key=a['tool']
                uid=bores.uid(a)
                tool=library.read(key)
            elif drilling:
                key=uid=bores.uid(a)
                tool=cycles.source(row,a,item,library,tool_ref)
            else:
                key=schedule.key(a)
                uid=pocket.uid(a)
                tool=library.read(a['tool'])
            if tool['selected_id']!=uid or tool['reasons']:
                raise ValueError('独立原表刀具不符 '+a['tool'])
            sources[key]=tool
            entries.append(('CV_%02d_%02d'%(i,j),dict(source=a,feature_id=item['feature_id'])))
    if bore_finish:
        child=finish.spec(plan,frames)
        entries.append((child['name'],dict(child,feature_id=child['feature'])))
        pre=finish.schedule(part,plan,frames,sources)
    elif drilling:
        build=schedule.standalone_drilling if schedule.three_step_drilling(frames) else schedule.standalone_bore_milling
        pre=build(part,plan,frames,sources,segments)
    else:
        entries.extend((v['name'],dict(v,feature_id=v['feature'])) for v in frame.bound_finishes(plan,frames))
        pre=schedule.standalone_pockets(part,plan,frames,sources)
    if [k for k,_ in entries]!=[v['record']['name'] for v in pre['items']]:
        raise ValueError('独立原表预检与工序顺序不符')
    axis=(0.,0.,1.)
    names=stations.PreviewNames(part)
    rows=conditions.candidate_rows({axis:entries},pre,names.occupied)[axis]
    return dict(preflight=pre,rows=rows,station=names.station(1,axis),program=names.program(),entries=entries,drilling=drilling)


def _p4_trials(plan,rows,add):
    """Mirror WorkbenchP4.run's first attempts, not source-template steps."""
    import WorkbenchP4 as p4
    geometry=dict(info={f['tag']:f for f in plan['analysis']['faces']})
    for i,row in enumerate(rows,1):
        fid=row['feature_id']
        if not row['tools']:
            add(None,fid,'未匹配刀具，暂不生成')
            continue
        tool=row['tools'][0]
        segments=p4.cylinders(geometry,row)
        prefix='P4_%03d_'%i
        if segments:
            for j,segment in enumerate(segments,1):
                add(prefix+'H%02d'%j,fid,'孔段 %d · 面 %s'%(j,segment['face_tag']),tool=tool,mode='hole')
            if row.get('cone_tools'):
                add(prefix+'CONE',fid,'孔段全部通过后试算锥口',tool=row['cone_tools'][0],mode='shallow_finish')
        else:
            mode=('undercut' if row['kind']=='internal_radial_groove' else
                  'shallow_finish' if tool['sourcekind']=='ball' else 'rough')
            add(prefix+mode[:3].upper(),fid,'首选策略，失败后按试算结果另核',tool=tool,mode=mode)
            if row.get('undercut_tool'):
                add(prefix+'UNDT',fid,'主工序通过后试算',tool=row['undercut_tool'],mode='undercut')


def _thread_candidate(plan,row):
    """Mirror the geometric admission checks at the start of Original.thread.

    NX feature binding and toolpath checks still belong to the generation pass.
    """
    import math
    try:
        intent,=row['thread']
        tag=intent['face_tag']
        face,=[f for f in plan['analysis']['faces'] if f['tag']==tag]
        depth=intent['thread_depth_mm']
        external=row['kind']=='circular_boss_top' and intent['pilot_mm']==0.
        if external:
            x,y,z,X,Y,Z=face['bounds']
            if not (face['uf_type']==16 and abs(face['direction'][2])>=.99999
                    and abs((X-x)-(Y-y))<=.001 and intent['minor_mm']<X-x<=intent['major_mm']
                    and 0.<depth<=15.):return
            length,top=Z-z,Z
        else:
            segment,=[v for v in row['segments'] if v['face_tag']==tag]
            if not (abs(intent['pilot_mm']-segment['diameter'])<=.001 and abs(depth-15.)<=.001
                    and segment['axis'][2]>=.99999):return
            length,top=segment['depth'],segment['center'][2]
        if (intent['hand']=='right' and abs(intent['major_mm']-8.)<=.001
                and abs(intent['pitch_mm']-1.25)<=.001 and intent['angle_deg']==60.
                and all(math.isfinite(v) for v in (length,top,plan['analysis']['bounds'][5]))
                and length>depth+1.25 and plan['analysis']['bounds'][5]-top+depth+2<=45.):
            return 'TEST_TM125_EXT' if external else 'TEST_TM125'
    except (ValueError,KeyError,TypeError,IndexError):return


def _p4_primary(plan,rows,add,*,whole=False,mixed=False):
    """Project WorkbenchOriginal._generate_primary on a detached plan."""
    import WorkbenchAccess as access,WorkbenchOriginal as source,WorkbenchRegions as regions
    from WorkbenchFixedReport import setup_label
    import WorkbenchMachine as machine
    indexed=any(row['kind'] in access.TYPES for row in rows)
    if indexed:
        # _generate_checked orders the drill setups before assigning SRC keys.
        q=plan['process_lookup']
        selected,errors=access.resolve(plan,q['tool_library'],q.get('context'))
        def rank(row):
            if row['kind'] not in access.TYPES:return (0,)
            if row['feature_id'] not in selected:
                raise ValueError(row['feature_id']+' · '+errors.get(row['feature_id'],'未能确定定轴支承'))
            option=selected[row['feature_id']]
            if mixed:
                if (tuple(row['axis'])!=tuple(option['axis']) or
                        not machine.reachable(q.get('context'),option['axis'],option['plate'])):
                    raise ValueError(row['feature_id']+' · 转位方向或支承与机床设置不符')
                if tuple(option['plate'])!=access.Z:
                    # orient() switches a local context only. CSV would be reattached
                    # to the first group after the back station, violating Stations.layout.
                    raise ValueError('转位需翻面，后续原表仍归首装，装夹顺序不连续，需分开排程')
            return (1 if option['plate']==access.Z else 2,tuple(option['axis']),tuple(option['center']))
        rows.sort(key=rank)
    source.prepare(plan,rows)
    chains=access.schedule(rows) if indexed else regions.primary_chains(rows,False)
    held=set()
    deferred=[]
    for row,chain in chains:
        fid=row['feature_id']
        for step in chain:
            stage=step['stage']
            sub=stage['subtype']
            targets=step.get('targets',[{}])
            if step.get('planning_error') or not targets:
                add(None,fid,step.get('planning_error') or '无加工目标')
                held.add(fid)
                continue
            for j,target in enumerate(targets,1):
                tools=[target['tool']] if target else step.get('choices',[])
                if ((not target and sub in source.LEGACY) or (not tools and sub!='THREAD_MILLING')
                        or (sub=='HOLE_MILLING' and not row['segments'] and not step.get('passage'))
                        or (target.get('feature_drill') and fid in held)):
                    add(None,fid,labels.stage_title(stage)+' · 前序、加工目标或刀具待核')
                    held.add(fid)
                    continue
                key=step['name']+('_%02d'%j if len(targets)>1 else '')
                segment=target.get('segment') or {}
                axis=segment.get('axis',row['axis'])
                if mixed and row['kind'] in access.TYPES:
                    pick=selected[fid]
                    if (not target.get('feature_drill') or tuple(axis)!=tuple(pick['axis'])
                            or tuple(segment.get('backing',()))!=tuple(pick['plate'])):
                        raise ValueError(fid+' · 转位孔工序与支承不一致')
                origin=labels.drill_preview(stage) if target.get('feature_drill') else labels.native_origin(stage)
                text=setup_label(axis)+' · '+(origin or '原生模板待核')
                if sub=='THREAD_MILLING':
                    cutter=_thread_candidate(plan,row)
                    if not cutter or fid in held:
                        add(None,fid,'铣牙前序、标注、底孔或刀具可达性待核')
                        continue
                    text+=' · 虚拟铣牙刀 '+cutter
                    if whole:
                        # _generate_primary(thread_phase=True) runs after the IPW recut.
                        deferred.append((key,fid,text,stage))
                        continue
                add(key,fid,text,stage=stage,tool=tools[0] if tools else None,
                    support=segment.get('backing',access.Z))
    return deferred


def _mixed_prefix(plan,frames,add,*,batch):
    """Handle the only prefix that WorkbenchOriginal emits instead of SRC_STOCK."""
    import WorkbenchCsvExterior as exterior,WorkbenchCsvChamfer as chamfer
    outer=[r for r in frames if r['kind']=='exterior']
    if not outer:return 0
    if len(outer)!=1 or outer[0] is not frames[0]:
        raise ValueError('外形必须是唯一且排在首位的原表区域')
    item=outer[0]
    q=plan['process_lookup']
    if chamfer.eligible(q,item):raise ValueError('倒角原表仅支持独立验证，不能混入 P4 工序')
    if not exterior.eligible(q,item):raise ValueError('外形原表行序、刀具或模板不符合前置加工条件')
    if not batch:
        raise ValueError('前置外形仅支持独立副本，请切换到整件副本，或在立即计算模式按住 Shift 验证原模板')
    specs=exterior.staged(plan,item)
    if set(item['face_tags'])!=set(specs[0]['shape_template']['rectangle']['outer_plane_tags']):
        raise ValueError('外形原表与工件外壁不一致')
    for i,(spec,a) in enumerate(zip(specs,item['stages'],strict=True),1):
        tool=dict(name=spec['shape_template']['mapping']['selected_name'])
        add('CV_01_%02d'%i,item['feature_id'],_csv_note(plan,a,item['feature_id']),source=a,tool=tool)
    return 1


def _mixed_ream(plan,frames,*,mode,batch):
    """Original permits one explicitly marked ream in a whole-part P4_TEST copy."""
    import WorkbenchCsvCycles as cycles
    dk=cycles.drills
    special=[r for r in frames if r['source']['sha256'] in cycles.PAIRS or dk.group(r)]
    mixed=[r for r in frames if dk.ream.mixed_row(r)]
    if not special and not mixed:return None
    if len(special)==len(frames):
        raise ValueError('孔循环原表要求独立孔板，不能与 P4 铣削工序合排')
    if len(mixed)!=1 or special!=mixed:
        raise ValueError('混合孔循环仅限一组已标注的铰孔，其余循环须单独验证')
    if mode!='整件' or not batch:
        raise ValueError('混合铰孔只支持整件自动编程副本，不能在当前工程或平面副本执行')
    row,=mixed
    observed,=[v for v in plan['template_matches'] if v['feature_id']==row['feature_id']]
    ref=plan['workbench_binding']['resources']['hole']
    candidate=dk.candidate(plan,observed,ref)
    if (not dk.ream.mixed(plan,observed) or candidate['source']['line']!=435 or
            candidate['row_lines']!=[s['line'] for s in row['stages']] or
            row['source']['sha256']!=ref['sha256'] or row['source']['path']!=ref['path'] or
            row['dimensions']!=observed['descriptor'] or row['face_tags']!=observed['face_tags'] or
            plan['process_lookup']['tool_library']['sha256']!=dk.ream.LIBRARIES[ref['sha256']]):
        raise ValueError('混合铰孔的标注、孔段、原表或整套刀库不一致')
    return row,cycles.segment(plan,row)


def _mixed_csv(plan,frames,add,*,offset=0,ream=None):
    """Read the appended source chains without opening an NX CAM session."""
    import WorkbenchCsv as csv,WorkbenchCsvTools as tools,WorkbenchMatch as match
    import WorkbenchRegionPlan as schedule
    lookup=plan['process_lookup']
    ref=lookup['tool_library']
    resources=plan['workbench_binding']['resources']
    if ref!=resources['tool_library']:raise ValueError('混合工序刀库与选择不符')
    library=tools.Library(ref)
    native=csv.native_map()
    checked={}
    mapping=None
    for i,item in enumerate(frames[offset:],offset+1):
        fid=item['feature_id']
        origin=item['source']
        digest=origin['sha256']
        # P3 transfers can use a table other than the initially selected one.
        candidates=[m for m in lookup['inventory']['sources'] if m['sha256']==digest
                    and Path(m['path']).resolve()==Path(origin['path']).resolve()]
        if len(candidates)!=1:raise ValueError('混合工序原表来源不唯一 '+fid)
        meta=candidates[0]
        role=meta['role']
        if digest not in checked:
            checked[digest]=csv.validate_rows(meta,match.source_table(role,meta),match.checked(meta))
        transfer=bool(meta['library'] and meta['library']!=Path(ref['path']).stem)
        if transfer and mapping is None:
            import xc_part_process_config as cfg
            mapping=strategy.CutterMap(cfg,ref)
        for j,a in enumerate(item['stages'],1):
            row=_csv_row(csv,checked[digest],origin,a)
            template=native[a['template'],a['subtype']]
            if template['sha256']!=a['native_sha256'] or template['builder']!=a['nx_builder']:
                raise ValueError('混合工序原生模板不符 '+fid)
            if ream and item is ream[0]:
                import WorkbenchCsvCycles as cycles
                tool=cycles.source(row,a,item,library,ref)
                target=cycles.target(ream[1],a)
                if (role!='hole' or tool['selected_id']!=cycles.drills.uid(a) or
                        not tool['dimensions_mm']['FL']>=(target or {'depth':1.3})['depth']):
                    raise ValueError('混合铰孔刀具或刃长不符 '+fid+' '+a['tool'])
            else:tool=library.read(a.get('equivalent',{}).get('target_name',a['tool']))
            if (tool['reasons'] or (not transfer and 'equivalent' in a) or
                    (transfer and (role!='frame' or not a.get('equivalent') or
                     tool['selected_id']!=schedule.key(a) or
                     a['equivalent']!=mapping.bind(meta,a['tool'],item['dimensions'])))):
                raise ValueError('混合工序刀具不符 '+fid+' '+a['tool'])
            add('CV_%02d_%02d'%(i,j),fid,_csv_note(plan,a,fid),tool=tool,source=a)


def _p4_preview(part,receipt,*,trial,mode='匹配工序',batch=False):
    """Only the retained-operation receipt can assign final names after rollback."""
    import WorkbenchMachine as machine,WorkbenchP4 as p4,WorkbenchProcess as process
    plan=copy.deepcopy(receipt)
    lookup=plan['process_lookup']
    frames=[]
    held=[]
    if not trial:
        import WorkbenchCsvFrame as frame,WorkbenchAccess as access
        held=frame.pending(lookup)
        if held and not all(record.get('lines') and record.get('reasons') for record in held):return {},None
        if frame.selection(lookup):
            frames=frame.ordered(plan)
            if any(tuple(r['dimensions'].get('access_axis',machine.Z))!=machine.Z for r in frames):
                raise ValueError('混合原表仅绑定正面支承，换向区域需另排装夹')
        elif held or (mode!='匹配工序' and not (mode=='整件' and any(
                it.get('level')=='P4' and any(a.get('subtype')=='THREAD_MILLING' for a in it.get('stages',()))
                for it in lookup['items']))):return {},None
    elif any(it.get('indexing') for it in lookup['items']):
        return {},[('P4 副本不支持多方向定轴','请改用当前工程生成，核对支承与转位方案。')]
    rows=p4.build(plan)
    selected=[it['feature_id'] for it in lookup['items'] if it['level']=='P4']
    if not selected or len(set(selected))!=len(selected) or [r['feature_id'] for r in rows]!=selected:
        raise ValueError('P4 工序与选中特征不一致')
    context=lookup.get('context',{})
    if 'machine' in context:machine.validate(context,[r['axis'] for r in rows])
    if frames:
        indexed={r['feature_id'] for r in rows if r['kind'] in access.TYPES}
        if (any(tuple(r['axis'])!=machine.Z and r['feature_id'] not in indexed for r in rows) or
                any(it.get('indexing') and it.get('feature_id') not in indexed for it in lookup['items'])):
            raise ValueError('侧向工序缺少已核对的转位支承，不能与正面原表合排')
        rows=frame.order_features(rows,plan)
    entries={}
    pending=[]

    def add(key,feature,note,*,tool=None,support=machine.Z,**entry):
        if key:
            if key in entries:raise ValueError('P4 候选工序标识重复 '+key)
            entries[key]=entry
        mode=entry.get('mode')
        native=''
        if mode=='hole':
            kind=(tool or {}).get('sourcekind')
            if kind:
                native=labels.hole_origin(dict(template='hole_making',
                    subtype='DRILLING' if kind=='drill' else 'HOLE_MILLING'),preview=True)
        elif mode:native=labels.mill_preview(mode)
        detail=' · '.join(s for s in (key,feature,tool and tool['name'],note,native) if s)
        pending.append((key,stations.direction(support),detail))

    prefix=_mixed_prefix(plan,frames,add,batch=batch) if frames else 0
    ream=_mixed_ream(plan,frames,mode=mode,batch=batch) if frames else None
    stock=None if prefix or mode=='平面' else p4.stock_tool(lookup['tool_library'],plan['analysis']['size'][2])
    if stock:add('P4_STOCK' if trial else 'SRC_STOCK','毛坯','开粗检查通过才保留',tool=stock,mode='rough')
    deferred=[]
    if trial:_p4_trials(plan,rows,add)
    else:deferred=_p4_primary(plan,rows,add,whole=mode=='整件',mixed=bool(frames))
    if frames:
        if any(axis!=machine.Z for key,axis,_ in pending if key):
            raise ValueError('混合工序支承不连续，无法合并装夹预览')
        if prefix<len(frames):_mixed_csv(plan,frames,add,offset=prefix,ream=ream)
    if deferred:
        if any(axis!=machine.Z for key,axis,_ in pending if key):
            raise ValueError('翻面后不能将延后铣牙重新挂回首装，请分开排程')
        for key,fid,note,stage in deferred:
            add(key,fid,'整件补加工后 · '+note,stage=stage)
    names=stations.PreviewNames(part)
    titles=process.titles(list(entries),entries,{},names.occupied)
    output=[]
    if titles:
        scope='P4 验证副本' if trial else ('独立副本' if batch else '当前工程')+' · '+mode+(' · 混合原表' if frames else '')
        output.append((names.program(),scope+' · 首轮候选，最终名称以保留工序回执为准'))
    else:output.append(('尚无首轮候选','请核对特征、刀具与工序条件。'))
    last=None
    ordinal=0
    for key,support,detail in pending:
        if key and support!=last:
            last=support
            ordinal+=1
            output.append((names.station(ordinal,support),'模拟支承 · 替代策略与补加工按实际保留结果另核'))
        if deferred and key==deferred[0][0]:
            output.append(('按余量决定','整件补加工须待 NX 在制品检查后确定，不预先编号'))
        output.append((titles[key] if key else '待核特征',detail))
    for record in held:
        output.append(('待核原表 · '+record['feature_id'],'未排入工序 · 原表行 '+
                       '、'.join(map(str,record['lines']))+' · '+'；'.join(record['reasons'])))
    if trial:output.append(('范围说明','仅普通 P4 验证副本。按住 Shift 启动原模板验证时，另按原表排程。'))
    return titles,output


def _preview_route(receipt,mode=None,*,real_selection=None):
    """Use the same scope as Current.generate, including explicit copy modes."""
    import WorkbenchCurrent as current,WorkbenchPlanar as planar,WorkbenchWhole as whole
    if mode is None:mode=current.scope(receipt)
    if real_selection is not None:
        real_selection.verify_plan(receipt)
        if mode=='整件':return mode,whole.route(receipt,real_selection=real_selection)
        if mode=='平面' and current.scope(receipt)=='平面':
            from WorkbenchMountedContext import isolated
            if isolated(receipt):
                projected=planar.project(receipt)
                real_selection.verify_plan(projected)
                return mode,projected
        if mode in ('平面','多面参数化'):raise ValueError('此排程尚未绑定原表实刀')
    if mode=='整件':return mode,whole.route(receipt)
    if mode=='平面':return mode,planar.project(receipt)
    return mode,receipt


def resources(c,state):
    xc.contract(c,state,True)
    selected=xc.selections(c,state)
    result={}
    for role in ('tool_library','frame','hole')+ (('shape',) if 'shape' in state.get('xc_selection',{}) else ()):
        folder,ext=(c.TOOL_FOLDER,'.ms') if role=='tool_library' else (c.FOLDERS[role],'.csv')
        item=xc.selected_item(c,state,role)
        result[role]=dict(path=item['path'],sha256=item['sha256'])
    return result


def setup_values(part,nx):
    """Read an explicit existing MCS. Never replace a rotated MCS with ABS Z."""
    try:setup=part.CAMSetup
    except nx.NXException:return {}
    if not setup or not setup.Tag:return {}
    import WorkbenchDatum as datum
    if not datum.frames(setup):
        m.require(not datum.attribute(part,nx),'原加工基准已删除，请重新建立 MCS 并切换加工基准。')
        return {}
    group=datum.resolve(part,nx,setup)
    builder=setup.CAMGroupCollection.CreateMillOrientGeomBuilder(group)
    try:
        cs=builder.Mcs;m.require(cs is not None,'选中 MCS 缺少坐标系')
        r=cs.Orientation.Element
        matrix=[r.Xx,r.Xy,r.Xz,r.Yx,r.Yy,r.Yz,r.Zx,r.Zy,r.Zz]
        m.require(all(abs(v-w)<1e-8 for v,w in zip(matrix,[1,0,0,0,1,0,0,0,1])),
                  '当前 XC 几何流程支持绝对 +Z；此 MCS 有旋转，不能静默改成绝对坐标')
        o=cs.Origin
        import xc_setup_binding
        binding=xc_setup_binding.capture(part,nx,int(group.Tag))
        return dict(mcs_origin=[o.X,o.Y,o.Z],fixture_offset=int(builder.FixtureOffsetBuilder.Value),setup_binding=binding)
    finally:builder.Destroy()


def _signature(data):
    return m.sha(json.dumps(data,ensure_ascii=False,sort_keys=True,allow_nan=False).encode('utf8'))


def _live_registers(entry):
    import WorkbenchActions as actions
    return actions.tool_snapshot(entry.part.CAMSetup,entry.nx)


class _PhysicalTools:
    """Transient inputs only. Never serialize the evidence into an XC request or a task."""
    def __init__(self,operations,fit):
        from WorkbenchToolFit import RealToolFit
        if operations is not None and (not isinstance(operations,dict) or fit is not None):
            raise ValueError('原表逐行实刀和独立自动工序须分别核对')
        if fit is not None and (not isinstance(fit,RealToolFit) or fit.tool_audit is None):
            raise ValueError('自动选刀需要实物、工况及完整刀号回读')
        self.operations,self.fit=operations,fit
        self.reset()

    def reset(self):
        self.screen=None
        self.preview=None
        self.inputs=None
        self.envelope=None
        self.context_number=None
        self.first=None
        self.evidence=copy.deepcopy(vars(self.fit)) if self.fit is not None else None

    def scope(self,entry):
        if self.fit is None:return nullcontext()
        m.require(vars(self.fit)==self.evidence,'实物证据在选刀期间已变化，请重新匹配')
        # api_entry may reload same-path modules. Use the actual runtime
        # instance that will perform both the family comparison and re-pick.
        backend=entry.api._local_module('complex_cam')
        return backend._automatic.tools.real_operation(self.fit,envelope=self.envelope)

    def _check_assembly(self,entry,uid,fit):
        m.require(uid in entry.holders and entry.holders[uid]==fit.assemblies.get(uid),
                  '实物装配与工作台确认的刀柄不符，请重新核对')

    @staticmethod
    def _occupancy(entry,selected):
        """The audit describes intended mounts plus existing, non-batch tools."""
        live=_live_registers(entry)
        audit=next(iter(selected.values())).tool_audit
        expected=[r for r in audit if r.get('selected_id') not in selected]
        def occupied(row):
            if 'registers' in row:
                values=tuple(row['registers'][k] for k in ('T','H','D'))
            else:values=tuple(row[k] for k in ('number','length_register','radius_register'))
            return row['name'],values
        m.require(sorted(map(occupied,live))==sorted(map(occupied,expected)),
                  '现场占号刀具与刀号回读不一致，请重新核对')
        return live

    def _automatic(self,entry,reply,*,first=False):
        import WorkbenchCsvTools as ct
        fit=self.fit
        op=fit.operation
        uid=op.get('tool_id')
        m.require(uid,'自动生成前需要已确认的实刀标识')
        self._check_assembly(entry,uid,fit)
        m.require(reply.get('ok') is True and reply.get('scope_complete') is True and not reply.get('unsupported')
                  and len(reply.get('operations',()))==len(reply.get('automatic_tool_decisions',()))==1,
                  '实刀自动模式需要单道完整的独立粗铣工序')
        spec,=reply['operations']
        decision,=reply['automatic_tool_decisions']
        tool=spec['auto_tool']
        library=entry.bound['tool_library']
        original=ct.Library(library).read_source(uid)
        m.require(decision.get('ok') is True and uid==decision['selected_id']==tool['selected_id']
                  and decision['operation_kind']==spec['kind']=='rough' and not spec.get('automatic_strategy')
                  and decision['feature_id']==spec['automatic_feature_id']
                  and spec['subtype']==op['subtype']=='CAVITY_MILL'
                  and dict(decision['selected'],selected_id=uid)==tool
                  and Path(tool['source']).resolve()==Path(library['path']).resolve()
                  and (spec.get('tool_assembly') is None if first else
                       spec.get('tool_assembly')==fit.assemblies[uid]['plan'])
                  and entry.conditions.get('material','').strip().upper()==op['material'].strip().upper(),
                  '粗铣操作、材料、装配或实刀身份不一致')
        runtime=entry.api._local_module('complex_cam')
        runtime._automatic.tools.native_mill_metadata(tool)
        issues=fit.reasons(original,required_flute_mm=decision['required_flute_mm'])
        m.require(not issues,'实刀工况待核 '+' / '.join(issues))
        cfg=spec['auto_config']
        for field,key in (('spindle_rpm','rpm'),('cut_feed','feed'),('depth_per_cut','stepdown'),
                          ('stepover','stepover'),('approach_feed','approach_feed'),
                          ('retract_feed','retract_feed'),('tolerance','tolerance'),('finish_allowance','allowance')):
            m.require(type(cfg.get(field)) in (float,int) and cfg[field]==op.get(key),
                      '自动铣削工况与实刀核对不一致 '+field)
        m.require(spec['stepdown']==op['stepdown'] and spec['stock']==op['allowance'],
                  '粗铣切深或余量与实刀核对不一致')
        live=self._occupancy(entry,{uid:fit})
        occupied={n for r in live for n in r['registers'].values()}
        # complex_cam._create_context always creates the unused MILL group
        # before _create_auto_tools reserves the actual cutter's T/H/D.
        context_number=runtime._next_tool_number(occupied)
        if first:self.context_number=context_number
        m.require(self.context_number==context_number and not reply.get('config',{}).get('rough_tool'),
                  '上下文占号变化或存在额外粗铣刀')
        m.require(runtime._next_tool_number(occupied)==fit.machine['tools'][uid]['number'],
                  '原生拟分配刀号与已核实刀号不一致，禁止替换')
        envelope=(decision['bounds_mm'],decision['required_flute_mm'])
        if first:self.envelope=copy.deepcopy(envelope)
        return _signature((reply['analysis'],{k:v for k,v in spec.items() if k!='tool_assembly'},envelope,live))

    def confirm(self,entry,request,reply):
        if self.fit is not None:
            m.require(vars(self.fit)==self.evidence,'自动选刀期间的实物证据已变化')
            checked=self._automatic(entry,reply)
            m.require(self.first==checked,'装配复选与首次实刀选刀不一致，请重新匹配')
            self.preview=checked
            self.inputs=copy.deepcopy(request)
            return
        m.require(self.screen is not None,'缺少整组原表实刀预览')
        self.screen.verify_plan(reply,preview=True)
        from WorkbenchMountedContext import additional
        additional(reply,self.screen,preview=True)
        self.preview=self._route_signature(entry,reply)

    def _route_signature(self,entry,reply):
        selected={}
        schedule=self.screen.tool_schedule
        for use in schedule:
            fit=self.operations.get(use.key)
            m.require(fit is not None and fit.operation.get('tool_id')==use.selected_id,'缺少本行已核对实刀')
            self._check_assembly(entry,use.selected_id,fit)
            selected[use.selected_id]=fit
        from WorkbenchMountedContext import additional
        extras=additional(reply,self.screen)
        for step in extras:
            checked=self.operations[step.key]
            self._check_assembly(entry,step.uid,checked)
            selected[step.uid]=checked
        m.require(selected,'原表实刀排程为空')
        live=self._occupancy(entry,selected)
        return _signature((schedule,extras,live,[reply.get(k) for k in ('analysis','config','workbench_binding',
                                                         'template_matches','process_lookup')]))

    def before_current(self,entry,plan):
        m.require(self.screen is not None and self.preview is not None,'请先取得完整原表实刀预览')
        entry._unchanged()
        m.require(self._route_signature(entry,plan)==self.preview,'生成方案、工件或刀具已变化，请重新匹配')
        return self.screen.execution(plan)

    def before_execute(self,entry,request):
        m.require(self.fit is not None and self.preview is not None,
                  '原表实刀须使用已核对的原表排程，禁止改走通用生成')
        m.require(self.inputs==request and self.evidence==vars(self.fit),'自动选刀输入或实刀证据已变化，请重新匹配')
        with self.scope(entry):
            fresh=json.loads(entry.api.invoke('plan',json.dumps(request,ensure_ascii=False,allow_nan=False)))
        entry._unchanged()
        m.require(self._automatic(entry,fresh)==self.preview and self.evidence==vars(self.fit),
                  '生成前复选与实刀预览不符，请重新匹配')


def generate_current(context,nx,root,**kwargs):
    """Preserve the same native checks for interactive and mounted jobs."""
    import WorkbenchCurrent as current
    entry=context.api
    review=entry.review if isinstance(entry,BoundApi) else None
    with review.before_current(entry,context.plan) if review is not None else nullcontext():
        if review is not None and review.screen is not None and entry.mount_reader is not None:
            m.require(not kwargs,'现场实刀不得进入隔离试算任务')
            return current.generate_mounted(context,nx,root)
        return current.generate(context,nx,root,**kwargs)


def _run_plan(planner,nx,root,state):
    """Only an accepted, disposed plan can start current-part generation."""
    context=planner.c
    dialog=planner.dialog
    block=nx.BlockStyler.BlockDialog
    context.current_requested=False
    try:
        # The plan can be refreshed in this dialog. Decide by API capability,
        # without trying to classify unpopulated feature rows before Initialize.
        if (not context.frame_strategy_profile and getattr(context.api,'p4_config',None) is not None
                and not strategy.rear(state)):
            # Edit mode removes Apply. Independent jobs retain their own launch buttons.
            answer=dialog.LaunchInDialogMode(block.DialogMode.Edit)
        else:
            answer=dialog.Launch()
    finally:
        dialog.Dispose()
    requested=context.current_requested
    context.current_requested=False
    if answer==block.DialogResponse.Ok and requested and not context.executed:
        generate_current(context,nx,root)


def restore_viewport(part,nx,lines):
    """Enable rotation on this displayed CAM work view only, never a global UI lock."""
    try:
        session=nx.Session.GetSession()
        if session.IsBatch:return
        if session.Parts.Work.Tag!=part.Tag or session.Parts.Display.Tag!=part.Tag:
            lines.append('显示部件已切换，未刷新原视图。')
            return
        view=part.ModelingViews.WorkView
        if view.LockRotations:
            view.LockRotations=False
            if view.LockRotations:raise RuntimeError('NX 仍锁定旋转，请检查视图设置')
            lines.append('已恢复当前视图旋转，按住鼠标中键拖动。')
        view.UpdateDisplay()
    except Exception as exc:
        # A display failure after commit must never trigger regeneration or rollback.
        lines.append('已生成刀路，视图刷新未完成 · '+str(exc))


class BoundApi:
    def __init__(self,api,c,state,part,nx,bound,setup,thread_resolver=None,*,real_operations=None,real_fit=None,
                 mount_reader=None):
        self.preparation=None
        self.api,self.c,self.state,self.part,self.nx=api,c,state,part,nx
        self.bound,self.setup=bound,setup
        self.conditions=strategy.context(part,state)
        self.holders=copy.deepcopy(state.get('xc_tool_assemblies',{}))
        self.planned_holders=None
        self.thread_resolver=thread_resolver or (lambda:[])
        self.threads=copy.deepcopy(self.thread_resolver())
        self.review=(_PhysicalTools(real_operations,real_fit)
                     if real_operations is not None or real_fit is not None else None)
        m.require(mount_reader is None or (self.review is not None and callable(mount_reader)),
                  '现场实物回读须与明确的实刀证据一起提供')
        self.mount_reader=mount_reader
        self.mounted_batch=None
        self.ledger_root=self.ledger_book=None
    def _ledger_plan(self,response):
        """Only a fresh interactive preview may consult the current part's book."""
        import WorkbenchLedger as ledger
        self.ledger_book=None
        a=response.get('analysis') or {}
        if (self.ledger_root is None or self.review is not None or not a.get('faces') or
                not a.get('edges') or response.get('queue_edit_base')):return nullcontext()
        s=self.nx.Session.GetSession()
        if (s.IsBatch or s.Parts.Work.Tag!=self.part.Tag or s.Parts.Display.Tag!=self.part.Tag
                or a.get('part_tag')!=int(self.part.Tag)):return nullcontext()
        book=ledger.load(self.part,self.ledger_root,analysis=a,nx=self.nx)
        if book.status=='empty':return nullcontext()
        self.ledger_book=book
        return ledger.scope(book)
    def pin_saved(self):
        from WorkbenchMountedContext import pin_saved
        return pin_saved(self)
    def verify_reopened(self,saved):
        from WorkbenchMountedContext import verify_reopened
        return verify_reopened(self,saved)
    def __getattr__(self,key):return getattr(self.api,key)
    def verify_generated(self,plan,ops,receipt,*,primary=False):
        """Read existing original-table CAM objects without entering the trial-holder generator."""
        import WorkbenchCurrent as current,WorkbenchCsvFrame as frame,WorkbenchProcess as process
        m.require(self.review is not None and self.review.screen is not None and self.review.preview is not None,
                  '请先完成逐道实刀预览')
        report=receipt.get('csv_frame') or {}
        rows=report.get('steps') or []
        expected=[(r['feature_id'],stage) for r in frame.ordered(plan) for stage in r['stages']]
        uses=self.review.screen.tool_schedule
        names=[process.identity(op) for op in ops]
        from WorkbenchMountedContext import additional,verify_result
        extras=additional(plan,self.review.screen)
        csv_names=verify_result(plan,self.review.screen,extras,names,receipt,primary=primary) if extras else names
        m.require(receipt.get('production_release') is False and not receipt.get('rolled_back')
                  and report.get('production_release') is False and not report.get('failures')
                  and type(report.get('planned')) is int and report['planned']==len(rows)==len(expected)==len(uses)
                  and len(set(names))==len(names) and len(csv_names)==len(rows) and receipt.get('operations')==names,
                  '生成回执与实际原表工序不一致')
        for row,(feature,stage),use,name in zip(rows,expected,uses,csv_names):
            m.require(row.get('retained') is True and not row.get('rolled_back')
                      and row.get('name')==name and row.get('source')==stage
                      and row.get('feature')==feature and row.get('tool')==use.selected_id,
                      '生成回执中存在缺失、回退或串用的原表工序')
        current.verify_mounted(self,plan,ops,receipt.get('tools'))
    def _unchanged(self):
        m.require(strategy.context(self.part,self.state)==self.conditions,'机床、材料或装夹已变化，请重新匹配')
        m.require(resources(self.c,self.state)==self.bound,'工作台资源已变化，请重新打开自动编程')
        m.require(setup_values(self.part,self.nx)==self.setup,'加工坐标、毛坯或安全平面已变化，请重新打开自动编程')
        m.require(self.state.get('xc_tool_assemblies',{})==self.holders,'刀柄装配已变化，请重新打开自动编程')
        m.require(self.thread_resolver()==self.threads,'螺纹孔或参数已变化，请重新打开自动编程')
    def invoke(self,action,text):
        review=self.review
        if review is not None and action=='plan':
            review.reset()
            self.mounted_batch=None
            self.p4_config=None
            self.planned_holders=None
        self._unchanged()
        if action=='plan':self.planned_holders=self.ledger_book=None
        request=json.loads(text)
        if review is not None:
            m.require(action in ('plan','execute','analyze','defaults') and not request.get('tool_assemblies'),
                      '实刀模式不允许外部替换装配或单独建刀')
            if action in ('plan','execute'):
                m.require(request.get('automatic') is True,'实刀检查仅接入当前自动编程入口')
                if review.fit is not None:
                    m.require(request.get('operations')==['rough'],'独立实刀模式仅接受单道粗铣')
        if action=='plan':self.p4_config=copy.deepcopy(request)
        request.update(automatic_sources=copy.deepcopy(self.bound),**copy.deepcopy(self.setup))
        if self.threads:
            m.require(request.get('automatic_hole_method','mixed')=='mixed','已绑定逐孔螺纹，请使用混合孔加工方式')
            request['hole_intents']=copy.deepcopy(self.threads)
        if self.holders and action=='execute':
            m.require(self.planned_holders is not None,'请先预览刀柄装配匹配')
            request['tool_assemblies']=copy.deepcopy(self.planned_holders)
        if action=='execute':
            import WorkbenchProcess as process
            if review is not None:review.before_execute(self,request)
            before=process.snapshot_ids(self.part)
        owner=getattr(self.api,'_workbench_names',None) if action=='execute' else None
        if owner is not None:token=owner.set(True)
        def dispatch():
            with review.scope(self) if review is not None else nullcontext():
                result=json.loads(self.api.invoke(action,json.dumps(request,ensure_ascii=False,allow_nan=False)))
            if not isinstance(result,dict):raise ValueError('自动编程未返回有效工序回执')
            return result
        try:
            if action=='execute' and review is not None:
                import WorkbenchCurrent as current
                response=current.execute_mounted(self,before,dispatch)
            else:response=dispatch()
        except Exception as exc:
            if action=='execute' and review is not None:review.reset()
            if action=='execute':process.legacy_exception(self.part,self.nx,before,self.state,exc)
            raise
        finally:
            if owner is not None:owner.reset(token)
        if action=='execute':
            process.finish_legacy(self.part,self.nx,before,response,Path(getattr(self.api,'ROOT','.'))/'reports')
            process.remember_legacy_error(self.state,self.part,before,response)
        if (self.holders and action=='plan' and response.get('ok') is True
                and (review is None or review.fit is not None)):
            import WorkbenchHolders as holders
            if review is not None:review.first=review._automatic(self,response,first=True)
            self.planned_holders=holders.requests_for_plan(self.holders,response)
            if self.planned_holders:
                request['tool_assemblies']=copy.deepcopy(self.planned_holders)
                with review.scope(self) if review is not None else nullcontext():
                    response=json.loads(self.api.invoke(action,json.dumps(request,ensure_ascii=False,allow_nan=False)))
        if action=='plan' and response.get('ok') is not True:self.planned_holders=None
        response['workbench_binding']=dict(resources=self.bound,setup=self.setup,tool_assemblies=self.planned_holders or {},hole_intents=self.threads)
        if (action=='plan' and (review is None or review.fit is None) and isinstance(response.get('template_matches'),list)
                and (response.get('template_matches') or response.get('status')=='template_review')):
            import WorkbenchMatch as match
            import WorkbenchFaceReview as face_review
            a=response.get('analysis',{})
            if a.get('faces') and a.get('edges') and response.get('nx_feature_recognition'):
                body,=[b for b in self.part.Bodies if b.Tag==a['body_tag']]
                response['face_review']=face_review.suggest(self.part,body,self.nx,a,self.preparation)
            import WorkbenchCsvPilot as pilot
            pilot.capture(self.part,self.nx,response)
            import WorkbenchCsvBlind as blind
            blind.capture(response)
            import WorkbenchCsvBoreMill as bm
            bm.capture(response)
            import WorkbenchRimBores
            WorkbenchRimBores.capture(response)
            if 'face_review' in response:
                face_review.classify(response)
                face_review.evaluate_surfaces(response,body,self.nx)
                import WorkbenchFeatureMap as fmap
                response['face_review']['coverage']=fmap.build(response)
            import WorkbenchIslands
            WorkbenchIslands.capture(response)
            with self._ledger_plan(response):
                if review is None:
                    lookup=response['process_lookup']=match.search(self.c,response,self.bound,self.conditions)
                else:
                    review.screen=strategy.RealSelection(self.c,self.bound['tool_library'],review.operations)
                    lookup=response['process_lookup']=review.screen.search(response,self.bound,self.conditions)
                if lookup.get('counts',{}).get('P4'):
                    import WorkbenchP4 as p4
                    try:p4.preview(response)
                    except (OSError,ValueError,KeyError,TypeError,IndexError,ImportError) as exc:
                        lookup['checks'].append('P4 不可生成 '+str(exc))
                        self.p4_config=None
                if lookup.get('scope')=='process_lookup_only':
                    import WorkbenchProcessChains as chains
                    lookup['sequence_review']=chains.review(response)
        if review is not None and action=='plan':
            self._unchanged()
            review.confirm(self,request,response)
        return json.dumps(response,ensure_ascii=False)


def make_context(c,state,nx,*,real_operations=None,real_fit=None,mount_reader=None):
    import xc_part_autocam_ui as entry
    api=entry._load_api()
    ui=api._local_module('xc_part_autocam_ui')
    part=nx.Session.GetSession().Parts.Work
    import WorkbenchP4Batch as jobs
    saved=None
    try:
        if not part.IsModified and Path(part.FullPath).is_file():saved=(part.FullPath,jobs.digest(part.FullPath))
    except (OSError,AttributeError):pass
    api._local_module('xc_setup_binding')
    bound=resources(c,state);setup=setup_values(part,nx)
    import WorkbenchThreads as threads
    resolver=lambda:threads.resolved(part,nx,bound['tool_library'])
    state['xc_threads']=threads.load(part)
    context=ui.Context(nx,BoundApi(api,c,state,part,nx,bound,setup,resolver,
                                   real_operations=real_operations,real_fit=real_fit,mount_reader=mount_reader))
    context.p4_saved=saved
    if strategy.rear(state):
        for key in ui.XY_STOCK+('doubleBlankStockZ1','doubleBlankStockZ2'):context.values[key]=0.
    context.automatic=True
    context.automatic_sources=copy.deepcopy(bound)
    binding=setup.get('setup_binding');context.setup_binding=copy.deepcopy(binding)
    if binding:
        import xc_setup_binding as sb
        offsets=sb.offsets(binding)
        if offsets:
            for block,axis in zip(ui.XY_STOCK+('doubleBlankStockZ1','doubleBlankStockZ2'),('PositiveX','NegativeX','PositiveY','NegativeY','NegativeZ','PositiveZ')):
                context.values[block]=offsets[axis]
        actual=sb.apply_config(dict(stock_top=context.values['doubleBlankStockZ2']),binding)
        if binding['clearance']:context.values['doubleClearance']=actual['clearance']
    return ui,context


def _legacy_lines(receipt,library,file):
    status={'generated':'已生成','generated_review_required':'刀路已生成，原生检查有警告，待复核',
        'partial_unsupported':'仅生成支持范围，仍有未覆盖项','generated_with_unsupported':'仅生成支持范围，仍有未覆盖项',
        'failed_state_unknown':'工程状态未确认，请先检查新增工序，不要重复生成',
        'failed':'生成失败，请查看回执'}.get(receipt.get('status'),'生成状态待核，请查看回执')
    error=receipt.get('xc_display_error')
    return ([error] if error else [])+['XCTOOL 自动编程　'+status,'已使用确认刀库　'+library,'回执　'+str(file),
           '请核对下方新增工序与有效刀路，未支持项保留在回执中。']


def review_lines(receipt,library,file):
    inventory=receipt.get('template_inventory',{})
    need=[i for i in receipt.get('template_matches',[]) if i['status'] not in ('selected','matched')]
    native=receipt.get('nx_feature_recognition',{})
    reason='，'.join(e.get('message','') for e in receipt.get('errors',[]))
    lookup=receipt.get('process_lookup')
    if lookup:
        import WorkbenchMatch as match
        import WorkbenchCsv as csv_binding,WorkbenchCsvFrame as frame
        inv=lookup['inventory']
        seq=lookup.get('sequence_review')
        held=[p for p in (seq or {}).get('paths',[]) if any(w.startswith('原表暂缓 · ')for w in p.get('issues',[]))]
        return ['XCTOOL 五级匹配 · '+library+' · 未生成刀路',
                *__import__('xc_part_autocam_ui').plan_diagnostics(receipt)[1:4],
                *(['诊断摘要 · '+str(file.with_suffix('.txt'))] if file.with_suffix('.txt').is_file() else []),
                '已检索 %d 份表，去重 %d 份，读取异常 %d 份'%(inv['files'],inv['unique'],len(inv['skipped'])),
                match.summary(lookup),'P1 专用 / P2 通用 / P3 跨库 / P4 XC 工艺 / P5 建议',
                *(['工艺链 %d 组，含 %d 处关联过渡面，无步骤 %d 组。优化准则见特征列表。'%(
                    len(seq['paths'])-seq['references'],seq['linked'],seq['without_steps'])] if seq else []),
                *(['原表孔加工暂缓 %d 组、%d 步。特征列表可查看完整候选和原因。'%(
                    len(held),sum(len(p['steps'])for p in held))]if held else []),
                *[p['feature_id']+' · '+w.split(' · ',1)[-1] for p in held for w in p['issues']
                  if w.startswith('孔段核对 · ') and any(s in w for s in ('禁止生成','未见入口倒角','未见圆柱面铰孔标注','尖边备选'))][:6],
                csv_binding.summary(inv),*[a['feature_id']+' · 暂缓原表 '+msg for a in frame.pending(lookup)
                    for msg in a['reasons']][:5],*[item['feature_id']+' · '+msg for item in lookup['items']
                    for msg in item.get('limits',[]) if '刃长' in msg or '未验证原生工序' in msg][:6],
                '工艺及刀具候选尚未验证刀路。','匹配明细 · '+str(file)]
    return ['XCTOOL 原模板预览 · %s · 未生成刀路'%library,
            '原表候选 %d 行，NX 同名操作 %d 行，刀库唯一同名 %d 行'%(
                inventory.get('row_count',0),inventory.get('verified_subtypes',0),inventory.get('named_tools',0)),
            'NX +Z 识别 %d 组，另查 %d 个方向。待核对特征 %d 项。'%(
                len(native.get('features',[])),len(native.get('other_directions',{})),len(need)),
            '待核对工艺 · '+reason]+['  '+i['feature_id']+' · '+(i.get('block') or i['kind'])+' · '+str(len(i['rows']))+' 行' for i in need]+['匹配明细 · '+str(file)]


def run(c,state,live,nx,*,quick=None,review=None,real_operations=None,real_fit=None,mount_reader=None):
    evidence=({} if real_operations is None and real_fit is None and mount_reader is None else
              dict(real_operations=real_operations,real_fit=real_fit,mount_reader=mount_reader))
    if review is not None:
        return _dialog(c,state,live,nx,quick,review,**evidence)
    # Parameter dialogs and re-entry must go through the same preflight even
    # when the MCS/blank was supplied by a different command.
    import WorkbenchFaces as faces
    session=nx.Session.GetSession()
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XCTOOL 识别准备')
    previous=state.get('xc_last_execution')
    try:
        _,_,proof=faces.prepare_geometry(session.Parts.Work,nx)
        return _dialog(c,state,live,nx,quick,proof,**evidence)
    finally:
        result=state.get('xc_last_execution')
        if result is previous or not (result or {}).get('attempted'):
            faces.rollback(session,mark)
        else:session.DeleteUndoMark(mark,None)


def _dialog(c,state,live,nx,quick,review,**evidence):
    import NXOpen.BlockStyler
    import NXOpen.UF
    ui,context=make_context(c,state,nx,**evidence)
    tools_review=context.api.review if isinstance(context.api,BoundApi) else None
    if isinstance(context.api,BoundApi) and tools_review is None:context.api.ledger_root=ui.ROOT
    context.api.preparation=review
    selected_files=xc.selections(c,state)
    resources_ui={k:labels.resource(selected_files[k],ref.get('sha256'))
                  for k,ref in context.automatic_sources.items() if k in selected_files}
    library=resources_ui['tool_library']
    class BoundControls:
        display_names=labels
        def process_controls(self):
            super().process_controls()
            if 'groupProcessSelection' in self.blocks:
                self.blocks['groupProcessSelection'].Show=False
        def setup_controls(self):
            if state.get('xc_threads',{}).get('bindings'):
                for key in ('enumUserHoleTemplName','enumAutomaticHoleMethod'):
                    if key in self.blocks:
                        self.blocks[key].Enable=False
                        self.blocks[key].Label='混合孔加工（继承工作台逐孔螺纹）'
                if 'enumAutomaticHoleProcess' in self.blocks:self.blocks['enumAutomaticHoleProcess'].Enable=False
            binding=context.setup_binding or {}
            if binding.get('blank'):
                if 'group3A' in self.blocks:self.blocks['group3A'].Label='毛坯（继承 NX 的六向实际余量）'
                if 'selectionPart' in self.blocks:self.blocks['selectionPart'].LabelString='选择目标零件（已区分绑定毛坯）'
                if 'enumBlankType' in self.blocks:
                    label='NX 实体毛坯（沿用 WORKPIECE 绑定）' if binding['blank']['kind']=='geometry' else 'NX 自动块（沿用六向偏置）'
                    self.blocks['enumBlankType'].SetEnumMembers([label])
                    self.blocks['enumBlankType'].ValueAsString=label
                for key in ui.XY_STOCK+('doubleBlankStockZ1','doubleBlankStockZ2'):
                    if key in self.blocks:self.blocks[key].Enable=False
                if 'doubleBlankStockZ1' in self.blocks:self.blocks['doubleBlankStockZ1'].Label='NX Z− 底余量（留待翻面）'
            if binding.get('clearance') and 'doubleClearance' in self.blocks:
                self.blocks['doubleClearance'].Enable=False
                self.blocks['doubleClearance'].Label='NX 安全平面距毛坯顶 (mm)'
        def compact(self):
            for key in ('group7','groupFaceProtection','groupTapIntent','groupThreadMillIntent'):
                if key in self.blocks:self.blocks[key].Expanded=False
    class Select(BoundControls,ui.SelectDialog):
        def tool_mode_controls(self):
            super().tool_mode_controls()
            self.blocks['enumToolmagazineNames'].Enable=False
            self.blocks['enumToolmagazineNames'].Label='工作台刀库：'+library
            if 'buttonProcessSelection' in self.blocks:self.blocks['buttonProcessSelection'].Enable=False
        def shown(self):
            super().shown()
            self.compact()
            self.setup_controls()
            if not self.error:
                # Use a real native selection; this is a visible editable suggestion.
                import NXOpen.Layer
                import xc_setup_binding as sb
                bodies=sb.visible_targets(self.c.part,nx,context.setup_binding)
                if len(bodies)==1:self.blocks['selectionPart'].SetSelectedObjects(bodies)
    import WorkbenchPlanar as region, WorkbenchWhole as piece
    import WorkbenchCurrent as current
    class Plan(BoundControls,ui.PlanDialog):
        def current_mode(self):
            return bool(getattr(self,'_planar_ready',False) and
                        self.blocks['enumGenerateType'].ValueAsString==current.MODE)
        def check_current(self):
            if not self.c.plan or not self.p4_active():raise ValueError('请先刷新分析与计划')
            if self.blocks['enumOperTemplName'].ValueAsString!=self.template_choice():
                raise ValueError('加工模板已变化，请重新匹配')
            self.read_automatic_options()
            self.read_advanced()
            check=self.c.advanced_config(ui.config_from_values(self.c.values,self.c.prefix,self.c.setup_binding))
            check.update(ui.automatic_options(self.c.automatic_rough_family,self.c.automatic_hole_method,self.c.hole_strategy_profile))
            if any(self.c.config.get(k)!=v for k,v in check.items()):
                raise ValueError('加工选项已变化，请刷新分析与计划')
        def require_ok(self):
            # Ignore stale Apply/update events from a previous generation mode.
            self.blocks['labelInfo'].Label='请点底部“确定”，窗口关闭后生成当前工程刀路。'
            return 1
        def ok(self):
            self.c.current_requested=False
            if getattr(self,'csv_batch_only',False):return self.apply()
            if self.current_mode() and not self.c.executed:
                if getattr(self.c,'p4_job',None):return 0
                if not self.enable_ok():return 1
                try:self.check_current()
                except Exception as exc:
                    self.report(exc)
                    return 1
                # Execute after NX releases its modal dialog and selection lock.
                self.c.current_requested=True
                return 0
            return self.apply()

        def planar_mode(self):
            return bool(getattr(self,'_planar_ready',False) and
                        self.blocks['enumGenerateType'].ValueAsString==region.MODE)

        def whole_mode(self):
            return bool(getattr(self,'_planar_ready',False) and
                        self.blocks['enumGenerateType'].ValueAsString==piece.MODE)

        def enable_ok(self):
            if getattr(self.c,'p4_job',None) or getattr(self.c,'current_job',None):return not self.busy
            if getattr(self,'preview_error',None):return False
            if getattr(self,'csv_batch_only',False):
                ready=self.exterior_only() if getattr(self,'csv_exterior',False) else self.bore_only()
                return bool(not self.busy and ready and self.p4_active())
            if strategy.rear(state):return bool(not self.busy and self.bore_only() and self.p4_active())
            if self.current_mode():return bool(not self.busy and self.c.plan and self.p4_active())
            if self.whole_mode():
                return bool(not self.busy and not self.c.executed and piece.eligible(self.c.plan or {}))
            if self.planar_mode():
                return bool(not self.busy and not self.c.executed and self.c.plan and region.preview(self.c.plan))
            return super().enable_ok()

        def apply(self):
            if getattr(self.c,'p4_job',None):return 0
            if getattr(self,'preview_error',None):return 1
            if getattr(self,'csv_batch_only',False):return self.clear_pending() if self.enable_ok() else 1
            if self.current_mode():return self.require_ok()
            if strategy.rear(state):return self.clear_pending() if self.enable_ok() else 1
            if self.planar_mode() or self.whole_mode():return self.clear_pending()
            return super().apply()

        def update(self,block):
            if getattr(self,'_planar_ready',False) and block==self.blocks['enumGenerateType']:
                if not self.syncing:
                    if self.c.plan and not self.c.executed:self.populate(self.c.plan)
                    self.refresh_queue_control()
                    if not (getattr(self,'preview_error',None) or getattr(self,'csv_batch_only',False) or
                            self.current_mode() or self.planar_mode() or self.whole_mode()):
                        self.blocks['label3'].Label='已切回原有方式。原表及 P4 试验使用单独副本。'
                        self.blocks['labelInfo'].Label='操作范围恢复为完整分析。请先核对特征及工序列表。'
                return 0
            return super().update(block)

        def planar_controls(self):
            count=region.preview(self.c.plan or {})
            self._planar_ready=False
            whole=piece.eligible(self.c.plan or {})
            if not self.p4_active():return
            gen=self.blocks['enumGenerateType']
            self.syncing=True
            try:
                gen.Show=True
                gen.Enable=True
                modes=[current.MODE]+([piece.MODE] if whole else [])+([region.MODE] if count else [])+[ui.GENERATE_MODES[0]]
                # Source PTP chains require a new P4_TEST.prt in an isolated NX batch.
                if strategy.rear(state):modes=[ui.GENERATE_MODES[0]]
                if getattr(self,'csv_batch_only',False):
                    modes=['独立副本 · 外形原表' if getattr(self,'csv_exterior',False) else '独立副本 · 孔加工原表']
                gen.SetEnumMembers(modes)
                gen.SetEnumSensitivity([1]*len(modes))
                gen.ValueAsString=modes[0]
                self._planar_ready=True
            finally:self.syncing=False
            self.refresh_queue_control()

        def launch_planar(self):
            if self.busy or self.c.executed or getattr(self.c,'p4_job',None):return 1
            try:
                m.require(tools_review is None,'独立副本无法继承本次实刀回读，禁止转为试算刀具')
                import WorkbenchP4Batch as jobs,os
                whole=self.whole_mode()
                ready=piece.eligible if whole else region.preview
                if not self.p4_active() or not ready(self.c.plan or {}):
                    raise ValueError('可执行工艺已变化，请刷新分析与计划')
                folder=jobs.launch(self.c,state,ui.ROOT,original=True,whole=True) if whole else jobs.launch(self.c,state,ui.ROOT,original=True,planar=True)
                self.c.p4_whole=whole
                self.c.p4_job=folder
                self.c.p4_original=True
                self.c.p4_planar=not whole
                self.refresh_queue_control()
                self.blocks['labelInfo'].Label=('整件' if whole else '平面')+'试算已启动，可关闭窗口。进度见 '+str(folder/'status.html')
                try:os.startfile(str(folder/'status.html'))
                except OSError:pass
                return 0
            except Exception as exc:
                self.report(exc)
                return 1


        def _show_preflight(self,pre):
            summary=pre['summary']
            self.row('treeOper','生成前预检','候选 %d 道 · 拦截 %d · 待核 %d · 条件工序 %d · 仅仿真'%(
                summary['count'],summary['errors'],summary['review'],summary['conditional']))
            if not pre['allowed']:
                self.preview_error='预检未通过 · '+('；'.join(pre['errors'][:3]) or '请核对输入条件')
                self.row('treeOper','预检未通过',self.preview_error)

        def _show_sources(self):
            # A file in the search scope is not necessarily the selected process.
            for key,label in [('shape','外形'),('frame','框槽'),('hole','孔')]:
                if key in resources_ui:self.row('treeFeat','检索范围 · '+label,resources_ui[key])

        def _populate(self,receipt):
            import WorkbenchLedger as ledger
            api=getattr(self.c,'api',None)
            book=api.ledger_book if isinstance(api,BoundApi) and not self.c.executed else None
            if book is not None and (self.c.plan is not receipt or receipt.get('queue_edit_base')):book=None
            with ledger.scope(book) if book is not None else nullcontext():
                result=self._populate_plan(receipt)
                if book is not None:self.row('treeFeat','历史工序核对',book.summary)
                return result
        def _populate_plan(self,receipt):
            import WorkbenchAccess as access
            if self.c.executed and getattr(self.c,'current_job',None):
                _render_generated(self,self.c.current_job[1])
                return
            self.preview_titles={}
            import WorkbenchBracket as bracket
            import WorkbenchRegions as regions
            self.bracket=self.regions=self.multiside=self.region_summary=None
            self.preview_error=None
            self.csv_batch_only=False
            self.csv_exterior=False
            csv=None
            ordinary=None
            if (receipt.get('process_lookup') and receipt.get('analysis') and
                    receipt.get('config',{}).get('setup_binding') and not receipt.get('queue_edit_base')):
                import WorkbenchMultiside as multi,WorkbenchIndexed as ix
                if not getattr(self.c,'frame_strategy_profile',None):
                    mode=None
                    if getattr(self,'_planar_ready',False) and not self.current_mode():
                        mode='整件' if self.whole_mode() else '平面' if self.planar_mode() else '原表'
                    try:
                        if tools_review is None:mode,routed=_preview_route(receipt,mode)
                        else:mode,routed=_preview_route(receipt,mode,real_selection=tools_review.screen)
                        if mode=='多面参数化':self.multiside=ix.component(routed)
                        elif mode=='整件':
                            self.regions=regions.plan(routed)
                            if self.regions:receipt=routed
                        elif mode:csv=_csv_preview(getattr(self.c,'part',None),routed)
                        if mode=='匹配工序' and not csv:
                            import WorkbenchCsvFrame as frame
                            if not frame.selection(routed['process_lookup']):self.multiside=multi.plan(receipt)
                        if (mode in ('原表','匹配工序','平面','整件')
                                and not (csv or self.multiside or self.regions or self.c.executed)
                                and not receipt.get('operations') and routed['process_lookup'].get('counts',{}).get('P4')
                                and self.p4_active()):
                            self.preview_titles,ordinary=_p4_preview(getattr(self.c,'part',None),routed,
                                trial=mode=='原表',mode=mode,batch=self.whole_mode() or self.planar_mode())
                    except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
                        # Never substitute a different schedule after a binding failure.
                        self.preview_error='请刷新分析与计划 · '+str(exc)
                    if not (self.preview_error or self.multiside or self.regions or csv or ordinary):
                        if mode=='整件':
                            self.bracket=bracket.profile(routed)
                            if self.bracket:receipt=routed
                else:self.bracket=bracket.profile(receipt)
            if self.multiside and (not getattr(self,'_planar_ready',False) or self.current_mode()):
                from WorkbenchFixedReport import setup_label
                for key,nodes in self.nodes.items():
                    for node in nodes:self.blocks[key].DeleteNode(node)
                    nodes.clear()
                job=self.multiside
                part=getattr(self.c,'part',None)
                names=stations.PreviewNames(part)
                self.row('treeOper',names.program(),'加工程序预览')
                import WorkbenchPreflight as conditions
                if job.get('strategy'):
                    preview={}
                    pre=conditions.candidate_check(part,receipt,job,preview=preview)
                    expanded=conditions.candidate_rows(preview,pre,names.occupied) if pre['items'] else {}
                    by_id={entry[0]:row[0] for group,items in preview.items()
                           for entry,row in zip(items,expanded.get(group,()))}
                    self.preview_titles=by_id
                    self._show_preflight(pre)
                    for item in pre['items']:
                        faults=item['assessment']['errors']
                        if item.get('micro_trial'):
                            import WorkbenchMicroTrial as micro
                            rec=item['record']
                            self.row('treeOper',by_id[rec['name']],
                                rec['name']+' · 仅仿真 · S%g F%g ap %g mm · %s'%(rec['rpm'],rec['feed'],rec['stepdown'],
                                                                  micro.description(item['micro_trial'])))
                            self.row('treeOper','微刀耗时提示','每走 100 mm 切削约 %.1f 分钟，未计进退刀和连接。'%(100./rec['feed']))
                        if faults:
                            rec=item['record']
                            self.row('treeOper',by_id[rec['name']],rec['name']+' · 禁止上机 · '+faults[0])
                else:
                    try:
                        self.preview_titles,expanded,pre=multi.legacy_preview(
                            receipt,job,names.occupied,part=part,with_preflight=True)
                        self._show_preflight(pre)
                    except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
                        self.preview_error='请刷新多面分析与计划 · '+str(exc)
                        self.row('treeOper','未能核对预览',self.preview_error)
                        expanded={}
                self.row('treeFeat',receipt['analysis']['part_name'],'多面加工 · 优化后 %d 面 · 毫米'%len(receipt['analysis']['faces']))
                self.row('treeFeat','刀具',library+' · 配套孔加工库与厂家目录，实物待核')
                self._show_sources()
                self.row('treeFeat','加工范围','共用毛坯 · 原始待核项按分区生成，回放后逐面复核')
                for title,line in access.setup_lines(receipt,job):self.row('treeFeat',title,line)
                if job.get('strategy'):
                    self.row('treeFeat','工艺来源','特征分区与 NX 工序模板适配，未逐行照搬原表')
                    for label,tags in job.get('shell_groups',{}).items():
                        self.row('treeFeat',label,'关联 %d 面 · 外形与清根后按面复核'%len(tags))
                    if job.get('custom'):self.row('treeFeat','定制试算',job['custom'])
                for pos,frame in enumerate(job['fixtures']):
                    axis=setup_label(frame['axis'])
                    indexed=frame['axis']!=frame['support']
                    method='转位，沿用本装夹支承' if indexed else ('首装' if frame['station']==1 else '另装，重新对刀找正')
                    self.row('treeOper',names.station(frame['station'],frame['support']),axis+' · '+method)
                    for label,text in conditions.frame_rows(expanded,pos,frame['axis']):self.row('treeOper',label,text)
                    if job.get('strategy'):
                        for label,text in ix.preview(job,frame['axis']):self.row('treeOper','说明 · '+label,text)
                # The legacy job keeps only P5 regions for the final IPW check.
                # The feature tree also needs the original P4 hole rows.
                features=receipt['process_lookup']['items']
                if job.get('strategy'):features=job.get('items',features)
                for item in features:
                    if item['level']=='REF':continue
                    label=item['label']
                    if job.get('strategy')=='opposed':
                        if item['feature_id'] in job['marks']:label='浅凹区 · 需复核'
                    try:axis=access.feature_direction(receipt,item)
                    except (KeyError,ValueError,TypeError,IndexError,OverflowError):axis=None
                    self.row('treeFeat',label,item['feature_id']+' · '+(setup_label(axis) if axis else '方向待核'))
                return
            if self.regions:
                for key,nodes in self.nodes.items():
                    for node in nodes:self.blocks[key].DeleteNode(node)
                    nodes.clear()
                a=receipt['analysis']
                self.row('treeFeat',a['part_name'],'NX 参数化工序 · %d 个面 · 毫米'%len(a['faces']))
                self.row('treeFeat','实体尺寸',' × '.join('%g'%v for v in a['size']))
                self.row('treeFeat','刀具库',library)
                self._show_sources()
                if receipt.get('face_review'):
                    import WorkbenchFaceReview
                    for title,line in WorkbenchFaceReview.summary(receipt['face_review']):
                        self.row('treeFeat',title,line)
                import WorkbenchRegionPlan as schedule
                import WorkbenchPreflight as conditions
                part=getattr(self.c,'part',None)
                pre,groups=schedule.preview(part,receipt,self.regions)
                self.region_summary=regions.summary(receipt,self.regions,pre)
                names=stations.PreviewNames(part)
                self.row('treeOper',names.program(),'加工程序预览')
                expanded=conditions.candidate_rows(groups,pre,names.occupied)
                for group,items in groups.items():
                    for index,(key,entry) in enumerate(items):
                        if key.startswith('CV_') and entry.get('source'):
                            title,detail=expanded[group][index]
                            expanded[group][index]=(title,detail+' · '+_csv_note(receipt,entry['source'],entry.get('feature_id')))
                self.preview_titles={entry[0]:row[0] for group,items in groups.items()
                                     for entry,row in zip(items,expanded[group],strict=True)}
                counts=pre['summary']
                self.row('treeOper','生成前预检','候选 %d 道 · 条件工序 %d · 待核 %d · 仅仿真'%(
                    counts['count'],counts['conditional'],counts['review']))
                if not pre['allowed']:
                    self.row('treeOper','预检未通过','；'.join(pre['errors'][:3]))
                for key,desc in regions.preview(receipt,self.regions,expanded,names=names):
                    self.row('treeOper',key,desc)
                for item in receipt['process_lookup']['items']:
                    if item['level']=='REF':continue
                    d=item['dimensions']
                    slot=next((s for s in self.regions['reliefs'] if s['feature']==item['feature_id']),None)
                    if item['kind']=='boss_or_top_plane':
                        self.row('treeFeat',item['feature_id']+' · 顶面','并入台阶或开口槽的顶面、外壁精修')
                    elif slot:
                        title='侧向封闭轮廓倒扣' if len(slot['tags'])==9 else '侧向开口倒扣'
                        self.row('treeFeat',item['feature_id']+' · '+title,
                                 '侧向区域铣 · 深 %g mm · 高 %g mm'%(slot['depth'],slot['height']))
                    else:
                        self.row('treeFeat',item['feature_id']+' · '+item['label'],
                                 '%s · %s · 深 %g mm'%(item['level'],item['name'],d.get('depth_mm',0)))
                return
            if self.bracket:
                for key,nodes in self.nodes.items():
                    for node in nodes:self.blocks[key].DeleteNode(node)
                    nodes.clear()
                a=receipt['analysis']
                self.row('treeFeat',a['part_name'],'支架原生参数化 · %d 个面 · 毫米'%len(a['faces']))
                self.row('treeFeat','实体尺寸',' × '.join('%g'%v for v in a['size']))
                self.row('treeFeat','毛坯',' × '.join('%g'%(self.bracket['blank'][i+3]-self.bracket['blank'][i]) for i in range(3)))
                self.row('treeFeat','工艺来源',library+' · 自动选刀与 P4 补充工艺')
                self._show_sources()
                names=stations.PreviewNames(getattr(self.c,'part',None))
                self.row('treeOper',names.program(),'加工程序预览')
                try:
                    pre={}
                    self.preview_titles,rows=bracket.detailed_preview(
                        receipt,self.bracket,names,part=getattr(self.c,'part',None),preflight=pre)
                    self._show_preflight(pre)
                except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
                    self.preview_error='请刷新支架分析与计划 · '+str(exc)
                    self.row('treeOper','未能核对预览',self.preview_error)
                    rows=[]
                for title,detail in rows:self.row('treeOper',title,detail)
                for item in receipt['process_lookup']['items']:
                    if item['level']=='REF':continue
                    d=item['dimensions']
                    self.row('treeFeat',item['feature_id']+' · '+item['label'],
                             '直径 %g · 深 %g mm'%(d['diameter_mm'],d['depth_mm']))
                if receipt.get('face_review'):
                    import WorkbenchFaceReview
                    for title,line in WorkbenchFaceReview.summary(receipt['face_review']):
                        self.row('treeFeat',title,line)
                return
            super()._populate(receipt)
            for title,line in access.setup_lines(receipt):self.row('treeFeat',title,line)
            if csv or ordinary or self.preview_error:
                for node in self.nodes['treeOper']:self.blocks['treeOper'].DeleteNode(node)
                self.nodes['treeOper'].clear()
                if self.preview_error:
                    self.row('treeOper','未能核对预览',self.preview_error)
                    return
            if ordinary:
                for title,detail in ordinary:self.row('treeOper',title,detail)
                for item in receipt['process_lookup']['items']:
                    if item['level']!='REF' and item.get('stages'):
                        self.row('treeFeat','工艺参考 · '+item['feature_id'],
                                 ' → '.join(labels.stage_title(step) for step in item['stages']))
            elif csv:
                self.csv_exterior=csv.get('exterior',False)
                self.csv_batch_only=csv['drilling'] or self.csv_exterior
                pre=csv['preflight']
                counts=pre['summary']
                self.row('treeOper',csv['station'],csv['program']+' · +Z · 模拟装夹 · '+('仅独立副本' if self.csv_batch_only else '独立框槽工艺'))
                self.row('treeOper','生成前预检','候选 %d 道 · 条件工序 %d · 待核 %d · 仅仿真'%(
                    counts['count'],counts['conditional'],counts['review']))
                if not pre['allowed']:
                    self.preview_error='预检未通过 · '+('；'.join(pre['errors'][:3]) or '请核对输入条件')
                    self.row('treeOper','预检未通过',self.preview_error)
                for (key,entry),(title,detail) in zip(csv['entries'],csv['rows'],strict=True):
                    self.preview_titles[key]=title
                    parent=entry.get('derived_from')
                    a=entry.get('source')
                    if parent:
                        detail+=' · 派生自 '+self.preview_titles.get(parent,'父工序待核')+' ['+parent+']'
                    elif a:
                        detail+=' · '+_csv_note(routed,a,entry.get('feature_id'))
                    else:detail+=' · 工序来源待核'
                    self.row('treeOper',title,detail)
            import WorkbenchRimBores
            if not receipt.get('face_review'):
                for note in WorkbenchRimBores.notes(receipt):self.row('treeFeat','加工范围',note)
            if quick:
                self.row('treeFeat','准备',quick+' · '+context.setup_binding['mcs_name'])
                self.row('treeFeat','刀库',library)
                self._show_sources()
            lookup=receipt.get('process_lookup') or {}
            ctx=lookup.get('context') or {}
            self.row('treeFeat','匹配条件',ctx.get('material','材料未指定')+' · '+ctx.get('fixture','装夹按所选模板'))
            for tag,message in strategy.report(lookup):self.row('treeFeat',tag,message)
            summary=ui.plan_diagnostics(receipt)
            for line in summary[:5]:
                self.row('treeFeat','识别与工艺',line)
            for line in summary[5:]:
                if line.startswith(('边界未证实','面组待核对','独立过渡面','未归属面','已绑定毛坯')):
                    self.row('treeFeat','几何核对',line)
            counts=region.preview(receipt)
            if counts:
                self.row('treeFeat','平面自动编程',region.message(counts))
                for r,n in region.split(receipt):
                    if n!='基准':
                        self.row('treeFeat',('平面候选' if not n else '平面范围外')+' · '+r['label'],
                            r['feature_id']+' · '+(n or ' → '.join(labels.stage_title(a) for a in r['stages'])))
            review=(receipt.get('process_lookup') or {}).get('sequence_review')
            if review:
                import WorkbenchProcessChains as chains
                # Only the copy handed to the read-only list uses translated titles.
                shown=dict(review,paths=[dict(path,steps=[dict(step,title=labels.stage_title(step))
                                for step in path['steps']]) for path in review['paths']])
                for title,detail in chains.display(shown):self.row('treeFeat',title,detail)

        def exterior_only(self):
            import WorkbenchP4Batch as jobs
            return jobs.standalone(self.c.plan or {})
        def bore_only(self):
            import WorkbenchCsvBores as bores
            return bores.independent(self.c.plan or {})
        def pocket_only(self):
            import WorkbenchCsvPocket as pocket
            return pocket.independent(self.c.plan or {})
        def p4_active(self):
            plan=self.c.plan or {}
            return bool(not self.c.frame_strategy_profile and (plan.get('process_lookup',{}).get('counts',{}).get('P4') or self.exterior_only())
                        and getattr(self.c.api,'p4_config',None) is not None)
        def refresh_queue_control(self):
            super().refresh_queue_control()
            self.blocks['buttonOperAll'].Show=not self.current_mode()
            if getattr(self,'preview_error',None):
                self.blocks['buttonOperAll'].Enable=False
                self.blocks['labelInfo'].Label=self.preview_error
                return
            if getattr(self,'csv_batch_only',False):
                button=self.blocks['buttonOperAll']
                button.Show=True
                outside=getattr(self,'csv_exterior',False)
                button.Label='生成外形副本' if outside else '生成孔加工副本'
                button.Enable=bool(not self.c.executed and not getattr(self.c,'p4_job',None) and self.enable_ok())
                button.BalloonTooltipText=('按外形原表在独立副本试算，核对每道工序及按余量决定的补加工。'
                                           if outside else '按预览顺序在独立 NX 副本中生成孔工序，逐道核对钻孔、粗精铣或孔口倒角。原件保持不变。')
                if not getattr(self.c,'p4_job',None):
                    self.blocks['labelInfo'].Label='独立副本 · 请先另存已设置毛坯和零点的无工序零件。'
                    self.blocks['label3'].Label='点确定启动副本，完成后请核对刀具和模拟装夹。'
                return
            if self.current_mode():
                button=self.blocks['buttonOperAll']
                button.Enable=False
                if not self.c.executed:
                    self.blocks['labelInfo'].Label='当前工程 · '+current.scope(self.c.plan or {})+' · 保留原打开部件。'
                    self.blocks['label3'].Label='请复核刀具与模拟装夹。当前工程不自动保存，可下拉选择副本。'
                    if quick:
                        origin=tuple(context.setup_binding['mcs_origin'])
                        self.blocks['labelInfo'].Label='当前工程 · '+current.scope(self.c.plan or {})+' · '+library+(' · 零点 (%g, %g, %g)'%origin)
                        box=context.setup_binding['blank']['bounds']
                        self.blocks['label3'].Label=('毛坯 %g × %g × %g mm · 安全距离 %g mm · 模拟装夹，确认后生成。'%(
                            *(box[i+3]-box[i] for i in range(3)),context.config['clearance']))
                    import WorkbenchRimBores
                    notes=WorkbenchRimBores.notes(self.c.plan or {})
                    if notes:self.blocks['label3'].Label=notes[0]
                    import xc_nx_bore_groups as directional
                    other=directional.pending((self.c.plan or {}).get('process_lookup',{}))
                    review=(self.c.plan or {}).get('face_review',{})
                    if getattr(self,'regions',None):
                        self.blocks['labelInfo'].Label='当前工程 · NX 参数化 · 零点 (%g, %g, %g)'%tuple(self.c.plan['config']['mcs_origin'])
                        self.blocks['label3'].Label='确定后生成原生工序，按在制品与末道留量精修。模拟装夹，完成后请另存。'
                    elif getattr(self,'bracket',None):
                        self.blocks['labelInfo'].Label='当前工程 · 支架原生参数化 · 零点 (%g, %g, %g)'%tuple(0. if abs(v)<1.e-9 else v for v in self.c.plan['config']['mcs_origin'])
                        self.blocks['label3'].Label='确定后创建可编辑工序，按余量补加工并复核。模拟装夹，请另存。'
                    elif review.get('open_profiles'):
                        self.blocks['label3'].Label='仅生成已匹配工序 · 开口圆弧按轮廓复核，孔口倒角与侧孔另加工。'
                    if other:self.blocks['label3'].Label='仅生成已匹配工序 · 另有 %d 项换向或相交特征待核，详见特征表。'%len(other)
                    import WorkbenchAccess as access
                    review_rows=access.preview((self.c.plan or {}).get('process_lookup'))
                    if review_rows:
                        if review_rows[0][0]=='模拟装夹 · 特征覆盖':
                            self.blocks['label3'].Label='模拟装夹 · '+review_rows[0][1]
                        else:
                            self.blocks['labelInfo'].Label=review_rows[0][1]+' · '+self.blocks['labelInfo'].Label
                    import WorkbenchFeatureMap as fmap
                    coverage=review.get('coverage')
                    if getattr(self,'multiside',None) and self.multiside.get('strategy'):
                        job=self.multiside
                        self.blocks['labelInfo'].Label='当前工程 · %d 次装夹 · %d 个方向 · %d 项分区适配'%(job['fixtures'][-1]['station'],len(job['axes']),len(job['items']))
                        self.blocks['label3'].Label=job.get('custom') or '确认生成 NX 参数化工序，按在制品补加工。模拟装夹，完成后请另存。'
                    elif getattr(self,'regions',None) and getattr(self,'region_summary',None):
                        # A geometric access screen precedes the resolved index/fixture plan.
                        # Do not replace that plan with the earlier, partial direction count.
                        self.blocks['label3'].Label=self.region_summary
                    elif (coverage and not self.c.plan['process_lookup'].get('context',{}).get('allow_flip')
                          and any(tuple(v.get('dimensions',{}).get('access_axis') or ())==(0,0,-1)
                                  for v in self.c.plan['process_lookup']['items'])):
                        self.blocks['label3'].Label='识别到反面特征，本次仅首装。需要双面工序时请返回机床选择，允许翻面与侧向另装试算。'
                    elif fmap.breakdown(coverage):
                        counts=self.c.plan['process_lookup']['counts']
                        self.blocks['label3'].Label='整件识别 %d 项 · 未归属 %d 面 · 待核 %d 项 · 仅生成已匹配工序'%(
                            len(coverage['records']),len(coverage['unassigned']),counts['P5'])
                        if getattr(self,'multiside',None):
                            self.blocks['label3'].Label='多面试算 · %d 次装夹，3 个方向 · %d 项回放后核实'%(self.multiside['fixtures'][-1]['station'],len(coverage['records']))
                        elif not self.c.plan['process_lookup'].get('context',{}).get('allow_flip') and any(v['kind']=='mv_profile'for v in coverage['records']):
                            self.blocks['label3'].Label='仅首装 · 其余 %d 项待核。可重新选择允许翻面与另装，采用宽面摆正。'%counts['P5']
                    label=self.blocks['labelInfo']
                    label.Label='点底部“确定”关闭后生成 · '+label.Label
                return
            if self.whole_mode():
                button=self.blocks['buttonOperAll']
                button.Show=True
                button.Label='整件自动编程'
                button.Enable=bool(self.p4_active() and self.enable_ok() and not getattr(self.c,'p4_job',None))
                button.BalloonTooltipText='在独立副本中联动平面、孔、螺纹、倒扣与曲面。按残料补加工后保存、重开复查。'
                self.blocks['labelInfo'].Label='整件副本 · 保留原图。虚拟刀具、夹具仅用于验证。螺纹需单独复核牙型。'
                self.blocks['label3'].Label='选中刀库 '+library+' · 暂缓的直孔、攻丝原表按模型试算，替代项见报告。'
                return
            if self.planar_mode():
                count=region.preview(self.c.plan or {})
                button=self.blocks['buttonOperAll']
                button.Show=True
                button.Label='平面自动编程'
                button.Enable=bool(count and self.p4_active() and not self.busy and not self.c.executed and not getattr(self.c,'p4_job',None))
                button.BalloonTooltipText='正向平面试算后自动复查、按需补加工。排除孔、自由曲面及侧向装夹。'
                self.blocks['labelInfo'].Label=region.message(count) if count else '暂无可执行的平面分组，请重新匹配'
                self.blocks['label3'].Label='选中刀库 '+library+' · 点击“平面自动编程”创建副本。下方保留全件分析供核对。'
                return
            if not self.p4_active():return
            button=self.blocks['buttonOperAll']
            button.Show=True
            button.Label='验证孔加工原表' if self.bore_only() else '验证框槽原表' if self.pocket_only() else '验证外形原表' if self.exterior_only() else '生成 P4 验证副本'
            if self.bore_only():
                import WorkbenchCsvBores as bores
                h=self.c.plan['workbench_binding']['resources']['hole']['sha256']
                button.BalloonTooltipText=(bores.notice()+'。' if h==bores.OVERRIDE else '')+'在独立副本中按所选孔表及刀库逐行验证，使用测试刀柄和虚拟底板。'
            elif self.pocket_only():
                import WorkbenchCsvPocket as pocket
                bound=self.c.plan['workbench_binding']['resources']
                button.BalloonTooltipText=(pocket.library_notice(bound['frame']['sha256'])+'。' if pocket.selected_main(bound['tool_library'],bound['frame']['sha256']) else '')+'独立副本按当前刀库及型腔模板逐行验证。使用测试刀柄和虚拟底板，不放行。'
            elif self.exterior_only():button.BalloonTooltipText='在独立 NX 副本验证选中的外形原工序。使用测试刀柄和虚拟底板，不放行。'
            else:button.BalloonTooltipText='单击验证补充工艺。按住 Shift 单击，按原表验证 V4 外形、已接入的框槽、孔和曲面。仅独立副本，使用测试刀柄和虚拟底板。'
            button.Enable=not self.busy and not self.c.executed and not getattr(self.c,'p4_job',None)
        def populate(self,receipt):
            prior=getattr(self,'csv_batch_only',False)
            # A refresh can switch between an isolated hole chain and an
            # ordinary part. Do not treat the old batch selector as a user
            # request to switch an ordinary part to legacy template mode.
            if prior:self._planar_ready=False
            super().populate(receipt)
            if prior or (getattr(self,'_planar_ready',False) and self.csv_batch_only):self.planar_controls()
            self.refresh_queue_control()
        def clear_pending(self):
            if getattr(self,'preview_error',None):return 1
            if getattr(self,'csv_batch_only',False) and not self.enable_ok():return 1
            if not getattr(self,'csv_batch_only',False):
                if self.current_mode():return self.require_ok()
                if self.planar_mode() or self.whole_mode():return self.launch_planar()
            if strategy.rear(state) and not (self.bore_only() and self.p4_active()):return 1
            if not self.p4_active():return super().clear_pending()
            if self.busy or self.c.executed or getattr(self.c,'p4_job',None):return 1
            try:
                m.require(tools_review is None,'独立副本无法继承本次实刀回读，禁止转为试算刀具')
                import WorkbenchP4Batch as jobs
                import ctypes
                if getattr(self,'csv_batch_only',False):self.check_current()
                original=getattr(self,'csv_batch_only',False) or self.exterior_only() or bool(ctypes.windll.user32.GetKeyState(0x10)&0x8000)
                folder=jobs.launch(self.c,state,ui.ROOT,original=original)
                self.c.p4_job=folder
                self.c.p4_original=original
                self.refresh_queue_control()
                self.blocks['labelInfo'].Label='独立 NX 已启动，可关闭窗口。进度见 '+str(folder/'status.html')
                import os
                try:os.startfile(str(folder/'status.html'))
                except OSError:pass
                return 0
            except Exception as exc:
                self.report(exc)
                return 1
        def automatic_controls(self):
            super().automatic_controls()
            self.blocks['enumOperTemplName'].SetEnumMembers([ui.AUTO_MODE])
            self.blocks['enumOperTemplName'].ValueAsString=ui.AUTO_MODE
            self.blocks['enumOperTemplName'].Enable=False
            if 'buttonProcessSelection' in self.blocks:self.blocks['buttonProcessSelection'].Enable=False
        def shown(self):
            super().shown()
            self.setup_controls()
            if not self.error:self.refresh_queue_control()
            if not self.error and self.p4_active():
                self.blocks['label3'].Label='刀库 '+library+(' · 单击“验证孔加工原表”，在副本核对孔工序与刀具。' if self.bore_only() else ' · 单击“验证框槽原表”，在副本按所选工艺试算型腔。' if self.pocket_only() else ' · 单击“验证外形原表”，在副本试算所选外形原表。' if self.exterior_only() else ' · 单击验证 P4。按住 Shift 单击，试算原模板及已接入的 V4 外形、V6 四壁与倒角、V6/V9 框槽、V9 直孔及指定颜色曲面。仅验证副本。')
            elif not self.error and (self.c.plan or {}).get('status')=='template_review':
                self.blocks['label3'].Label='刀库 '+library+' · 五级检索结果见特征及工序列表，取消返回。' if context.plan.get('process_lookup') else '刀库 '+library+' · 仅匹配预览'
            elif not self.error:self.blocks['label3'].Label='刀库：'+library+'；'+('含外形模板：'+resources_ui['shape'] if 'shape' in context.automatic_sources else '外形模板未启用')+'；'+('继承 NX 毛坯 / 安全平面' if (context.setup_binding or {}).get('blank') else '检查毛坯参数')+'；刀柄绑定 '+str(len(state.get('xc_tool_assemblies',{})))+' 把；螺纹孔 '+str(len(state.get('xc_threads',{}).get('bindings',[])))+' 个。应用或确定才生成。'
            if not self.error:
                self.planar_controls()
                if self.current_mode():self.refresh_queue_control()
    if quick:
        import xc_setup_binding as sb
        context.body=sb.selected_target(context.part,nx,context.setup_binding)
        context.invoke('plan')
        response=nx.BlockStyler.BlockDialog.DialogResponse.Ok
        error=None
    else:
        selector=Select(context);response=selector.run();error=selector.error
    if response==nx.BlockStyler.BlockDialog.DialogResponse.Ok and context.plan is not None:
        planner=Plan(context)
        _run_plan(planner,nx,ui.ROOT,state)
        error=planner.error
    if getattr(context,'current_job',None):
        folder,info=context.current_job
        import WorkbenchThreads as threads
        threads.invalidate(state)
        rows=current.finish(context,nx)
        state['xc_last_execution']=dict(mode='current_part',attempted=True,directory=str(folder),
            receipt=str(folder/'current.json'),result=info,resources=copy.deepcopy(context.automatic_sources))
        restore_viewport(context.part,nx,rows)
        return rows
    receipt=context.result or {}
    import WorkbenchProcess as process
    file=ui.ROOT/'reports'/(context.prefix+('_execute.json' if context.executed else '_plan.json'))
    state['xc_last_execution']=dict(mode='geometry_automatic',attempted=context.executed,
        directory=str(file.parent),receipt=str(file),result=process.legacy_result(receipt,'ok','status','scope_complete',
            'rolled_back','generation_committed','review_required'),
        error=receipt.get('xc_display_error') or error,resources=copy.deepcopy(context.automatic_sources))
    if getattr(context,'p4_job',None):
        job=context.p4_job
        original=getattr(context,'p4_original',False)
        state['xc_last_execution'].update(mode='p4_batch',attempted=True,directory=str(job),receipt=str(job/('stages.json' if original else 'native.json')))
        if getattr(context,'p4_whole',False):
            return ['整件副本计算中，包含原表、补加工与重开复查。请检查原表暂缓项和验证结果。','进度与结果 · '+str(job/'status.html')]
        if getattr(context,'p4_planar',False):
            return ['正在生成平面副本并自动复查、补加工。孔、曲面、侧向加工另列。','进度与结果 · '+str(job/'status.html')]
        return ['独立 NX 正在验证原模板，当前零件保持不变。' if original else '独立 NX 正在验证 P4 补充工艺，当前零件保持不变。','进度与结果 · '+str(job/'status.html')]
    if error and not context.executed:raise ValueError(error)
    if not context.executed and receipt.get('status')=='template_review':
        return review_lines(receipt,library,file)
    if not context.executed:
        return ['XCTOOL 自动编程已关闭，未生成新工序；原工程保持。']
    return _legacy_lines(receipt,library,file)
