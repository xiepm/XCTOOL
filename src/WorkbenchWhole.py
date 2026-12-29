"""Whole part trial. Re-use the native P4, CSV and planar rest executors on a single workpiece."""
from collections import Counter
from pathlib import Path
import copy,hashlib,json
import WorkbenchCsvFrame as frame,WorkbenchRecut as rest

MODE='整件自动编程（副本）'
PROFILE='whole_v1'

def eligible(plan):
    from WorkbenchP4Batch import bound_frames
    # Include stock removal even on parts whose only machining entries are
    # bound V9 pockets. A regions-only pass would skip the outer stock.
    import xc_nx_bore_groups as directional
    if any(it.get('dimensions',{}).get('native_basis') in (directional.BASIS,directional.SLOPE,'nx_multiview')
           for it in (plan.get('process_lookup') or {}).get('items',[])):return False
    if plan.get('face_review',{}).get('open_profiles'):return False
    if any(x.get('dimensions',{}).get('rim_face_tags') for x in (plan.get('process_lookup') or {}).get('items',[])):return False
    if bound_frames(plan):return True
    q=plan.get('process_lookup') or {}
    if any((r.get('kind'),r.get('level')) in {('planar_region','P5'),('boss_or_top_plane','P4')}
           for r in q.get('items',[])):
        from WorkbenchRegions import plan as region_plan
        if region_plan(plan):return True
    return bool(q.get('counts',{}).get('P4') and not q['counts'].get('P5')
        and any(r['kind'].endswith('bore') or r.get('thread_data') or r['kind'] in
        ('freeform_region','surface','channel_end_wall','inverted_dovetail_slot','dovetail_slot','t_slot','right_angle_v_slot')
        for r in q['items']))

def route(plan,*,real_selection=None):
    """Exclude ambiguous template stages only on a unique, measured straight bore.
    Keep the original selection and reasons separately for display and replay.
    """
    import WorkbenchMatch as match,xc_part_process_config as cfg
    import WorkbenchStrategy as strategy
    screen=strategy.execution_selection(real_selection)
    if screen is not None:
        if not isinstance(screen,strategy.RealSelection):raise ValueError('实刀核对输入无效')
        screen.verify_plan(plan)
    if not eligible(plan):raise ValueError('整件模式需要已匹配的孔、倒扣或曲面工艺，未决特征请先解决')
    q=plan['process_lookup']
    pending={v['feature_id']:v for v in frame.pending(q)}
    if not pending:return plan
    if screen is not None:
        # The only alternate route here substitutes P4 envelope drills and
        # thread mills. It cannot carry a verified original-table binding.
        raise ValueError('原表尚有待核工序，禁止改用整件试算刀具')
    out=copy.deepcopy(plan)
    other=match.search(cfg,plan,plan['workbench_binding']['resources'],q.get('context'),recipes=set(pending))
    options={v['feature_id']:v for v in other['items']}
    result=out['process_lookup']
    for i,v in enumerate(q['items']):
        if v['feature_id'] not in pending:continue
        alt=options[v['feature_id']]
        dims=v['dimensions'];stages=[s['subtype'] for s in v['stages']]
        bore=v['kind']=='through_bore' and not v['thread_data'] and stages==['G81','G83','DRILL_CHAMFER','G85']
        tap=v['kind']=='blind_bore' and len(v['thread_data'])==1 and stages==['G83','G84']
        if (not (bore or tap) or v['level']!='P1' or dims['segments']!=1 or dims.get('cone_face_tags')
                or dims.get('shoulder_face_tags') or alt['state']!='recipe' or alt['level']!='P4'
                or alt['setup']!='正面' or alt['source']['sha256']!=q['rules_sha256']
                or any(alt[k]!=v[k] for k in ('kind','face_tags','dimensions','thread_data'))
                or [s['subtype'] for s in alt['stages']]!=['SPOT_DRILLING','DRILLING']+(['THREAD_MILLING']if tap else [])):
            raise ValueError(v['name']+' 原表条件未验证，无法按整件工艺计算')
        alt['limits'].append('原表 '+v['name']+' 暂缓，采用标注底孔及螺纹铣试算' if tap else
                             '原表 '+v['name']+' 暂缓，只按模型直孔试算，不追加倒角、铰孔或推断公差')
        result['items'][i]=alt
    result['counts']={k:sum(t['level']==k for t in result['items']) for k in q['counts']}
    if frame.pending(result):raise ValueError('仍有未处理的原表工序')
    return out

def fingerprint(plan):
    faces={f['tag']:[f['uf_type'],*[round(x,5) for x in f['bounds']]]for f in plan['analysis']['faces']}
    entries=[]
    for v in plan['process_lookup']['items']:
        steps=[(t['subtype'],t.get('row_sha256'),t.get('native_sha256'),t.get('tool'))+((json.dumps(t['equivalent'],sort_keys=True),)if 'equivalent'in t else ())for t in v['stages']]
        threads=[(faces[t['face_tag']],*[t[k]for k in ('major_mm','minor_mm','pilot_mm','pitch_mm','thread_depth_mm','angle_deg','hand')])for t in v['thread_data']]
        entries.append([v['kind'],v['level'],v['name'],sorted(faces[k]for k in v['face_tags']),steps,sorted(threads)])
    data=[sorted(faces.values()),sorted(entries)]
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def clean(result,plan):
    csv=result.get('csv_frame',{})
    steps=[a for r in result['rows']for a in r['native']if a['stage']['subtype']!='THREAD_MILLING']
    entries=[t for st in steps for t in st['attempts']if t.get('retained')]
    csv_steps=csv.get('steps',[])
    all_ops=[result['stock']] if result.get('stock') else []
    all_ops+=entries+csv_steps
    return bool(result.get('stock') and not result.get('stock_error') and not result.get('csv_pending')
        and len(steps)==sum(t['subtype']!='THREAD_MILLING' for r in rest.groups(plan)if r['level']=='P4'for t in r['stages'])
        and all(a['status']=='CHECKED' and sum(bool(t.get('retained'))for t in a['attempts'])==len(a.get('targets',[{}]))>0 for a in steps)
        and len(csv_steps)==csv.get('planned',0)==sum(len(r['stages'])for r in rest.groups(plan)if r['state']=='csv')
        and all(t.get('retained')for t in csv_steps) and not csv.get('failures')
        and result['original'].get('motion',{}).get('unresolved')==[]
        and Counter(result['operations'])==Counter(t['name']for t in all_ops)
        and all(rest.valid(e)for e in all_ops))

def precheck(scan,tags):
    # Provisional IPW can drive a trial on a disposable copy only. Reopened meshes gate acceptance.
    return bool(scan and scan['missing']==0 and tags and all(scan['faces'].get(t,{}).get('count')for t in tags))

def surface_tools(plan):
    import WorkbenchP4 as p4
    result={}
    kinds={r['kind'] for r in rest.groups(plan)}
    if kinds & {'right_angle_v_slot','inclined_wall_slot'}:
        result['cone']=dict(p4.special('t_slot'),name='XC_TAPER_REST',sourcekind='dovetail',
                taper=15.,negative_taper=True,selected_id='virtual:XC_TAPER_REST',shank=10.,
                builder='CreateMillToolBuilder',dimensions_mm=dict(D=.3,R=0.,FL=16.,L=26.),stickout=22.)
    if 'right_angle_v_slot'in kinds:
        result['vee']=dict(result['cone'],name='XC_V_REST',selected_id='virtual:XC_V_REST',taper=42.,
            dimensions_mm=dict(D=.4,R=0.,FL=13.,L=20.),shank=20.,stickout=17.)
    if 'channel_end_wall'in kinds:
        result['end']=dict(p4.special('deep_entry'),name='XC_END_REST',selected_id='virtual:XC_END_REST',
            dimensions_mm=dict(D=10.,R=0.,FL=76.,L=115.),shank=10.,stickout=86.)
    if kinds & {'tapered_blind_bore','tapered_through_bore','inverted_dovetail_slot','surface','channel_end_wall','freeform_region'}:
        for t in p4.mills(plan['process_lookup']['tool_library']):
            if t['name']=='D1-精' and t['sourcekind']=='flat' and t['dimensions_mm']['D']==1.:result[1.]=t
            if t['name']=='D2-精' and t['sourcekind']=='flat' and t['dimensions_mm']['D']==2.:result[2.]=t
            if t['name']=='R1' and t['sourcekind']=='ball' and t['dimensions_mm']['R']==1.:result['ball']=t
    return result

def surface_jobs(ctx,plan,scans,tools):
    need={int(t)for scan in scans for t,i in rest.stock(scan,rest.scope(plan))}
    for v in rest.groups(plan):
        tags=v['face_tags']
        if not need.intersection(tags):continue
        k=v['kind']
        if k in ('right_angle_v_slot','inclined_wall_slot'):
            if len(tags)==2 and all(ctx['info'][t]['uf_type']==22 for t in tags):
                yield [v['feature_id']],tags,tools.get('vee' if k=='right_angle_v_slot' else 'cone'),'precision'
        elif k=='channel_end_wall':
            if len(tags)!=1:raise ValueError('通道端壁不唯一')
            f=ctx['info'][tags[0]];b=f['bounds'];box=ctx['bounds']
            adj=[ctx['info'][t]for t in v['dimensions']['adjacent_face_tags']if ctx['info'][t]['uf_type']==16]
            if len(adj)!=1:raise ValueError('通道曲面归属未确定')
            arc,=adj
            if (f['uf_type']!=22 or f['normal'][1]>-.999999 or abs(arc['direction'][1])<.999999
                or abs(arc['bounds'][1]-box[1])>.001 or abs(arc['bounds'][4]-b[1])>.001
                or abs(b[5]-box[5])>.001 or not 7.<arc['radius'] or b[1]-box[1]+plan['config']['stock_side']>76.):
                raise ValueError('未确认通道侧向开口和长度')
            yield [v['feature_id']],tags,tools.get('end'),'lateral'
        elif k in ('tapered_blind_bore','tapered_through_bore','inverted_dovetail_slot'):
            sides=[t for t in tags if abs(ctx['info'][t]['normal'][2])<.9999]
            if sides:yield [v['feature_id']],sides,tools.get('ball' if k=='tapered_through_bore' else 2.),'precision'
        elif k in ('surface','freeform_region'):
            yield [v['feature_id']],tags,tools.get('ball'),'shallow_finish'

def direction(plan,key):
    import math
    row,=[r for r in rest.groups(plan)if r['feature_id']==key]
    if row['kind'] not in ('right_angle_v_slot','inclined_wall_slot'):return [0.,0.,1.]
    a,b=[f['normal'] for f in plan['analysis']['faces']if f['tag'] in row['face_tags']]
    u=[x+y for x,y in zip(a,b)]
    n=math.sqrt(sum(x*x for x in u))
    if n<.60 or u[2]/n<.90:raise ValueError('槽壁夹角或方向超出锥刀范围')
    return [x/n for x in u]

def digest(p):
    h=hashlib.sha256()
    with p.open('rb')as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()

def load(p):return json.loads(p.read_bytes())

def verdict(folder,plan,record,receipt):
    import WorkbenchP4Audit as audit,WorkbenchSpindle as spindle
    def check(ok,reason):
        if not ok:raise ValueError(reason)
    try:
        req=load(folder/'request.json')
        review=folder/'review'
        check(req['profile']==PROFILE and req['mode']=='original_templates' and
              req['whole_sha256']==fingerprint(plan)==fingerprint(route(load(folder/'full_plan.json'))) and
              json.loads(json.dumps(plan,allow_nan=False))==load(folder/'plan.json') and digest(Path(req['source']))==req['sha256'],'零件或整件计划变化')
        from WorkbenchCsvReam import SLOTS_NOMINAL,sample_finish,mixed_row
        if req['whole_sha256']==SLOTS_NOMINAL:
            import WorkbenchP4Batch as batch
            if (folder/'sharp_input.json').exists():
                sharp=load(folder/'sharp_input.json')
                check(sample_finish(Path(req['source']),sharp) and batch.signature(sharp)==req['signature'],'孔口副本来源不符')
            else:
                check(batch.signature(load(folder/'full_plan.json'))==req['signature'],'缺失孔口修改前的锐边件记录')
            row,=[r for r in plan['process_lookup']['items']if mixed_row(r)]
            steps=[e for e in record['csv_frame']['steps'] if e['feature']==row['feature_id']]
            check([e['source'] for e in steps]==row['stages'] and all(e['retained'] for e in steps)
                  and [e['source']['line'] for e in steps]==[443,444,445,446],'孔口及精铰原工序未完整执行')
        # Keep the original control receipt unchanged. Only a marked, independently
        # rebuilt trial has its own final part, operation list and native IPWs.
        plain=(review/'thread_study/plain.opt-in').is_file()
        marked=plain or (review/'thread_study/relief.opt-in').is_file()
        check(receipt and json.loads(json.dumps(receipt,allow_nan=False))==load(review/'receipt.json')
              and set(receipt['checks'])==set(record['operations']),'缺少原工艺的独立复查')
        if marked:
            control=record['operations']
            check(audit.verified(receipt) or audit.diagnostic_thread_replay(folder,receipt),'原工艺存在其他未解决的警告')
            check(all(audit._verified_entry(n,receipt['checks'][n])for n in control[:-1]),
                  '铣牙以外的原工序未通过检查')
        else:
            check(audit.verified(receipt),'存在未通过的全件过切、刀柄或夹具检查')
        check(digest(folder/'P4_TEST.prt')==receipt['sha256'] and digest(folder/'stages.json')==receipt['native_sha256']
              and load(folder/'stages.json')==json.loads(json.dumps(record,allow_nan=False)),'工件或工序记录变化')
        check(not list(review.rglob('*error.txt')),'复查存在错误记录')
        reopened=load(review/'reopen.json')
        check(reopened['persisted'] and reopened['count']==len(record['operations'])==len(reopened['checks'])
              and all(x['valid'] and x['tool_matches'] and x['path']for x in reopened['checks']),'重开后的刀具或刀路不一致')
        check('未核实' not in spindle.summary(review,receipt,record),'主轴或刀号未核实')
        info=record['planar_recut']
        check(info['status'] in ('clear','retained'),info['reason'])
        kept=[a for a in record.get('repair',[]) if a.get('retained')]
        check(all(rest.valid(a)for a in kept) and len(kept)==record.get('retained_repair_count',0)
            and (info['status']=='retained')==bool(kept),'补加工记录不一致')
        check(clean(dict(record,operations=record['original_operations']),plan),'原表或补充工艺未完整执行')
        base=review/'sampling';active=record['final_verification']
        check(digest(folder/(active+'.cls'))==digest(review/'reopened.cls')==receipt['clsf']
              and record[active]['motion']['unresolved']==[],'重开刀位不一致')
        probes=load(folder/'samples.json')
        check(digest(folder/'samples.json')==digest(base/'samples.json') and set(probes)==
             {str(f['tag'])for f in plan['analysis']['faces']} and all(probes.values()),'面或测点覆盖不完整')
        if marked:
            import WorkbenchReliefCheck as final
            f=review/'thread_study/form'
            threads=[t for v in rest.groups(plan) for t in v['thread_data']]
            check(len(threads)==1 and active=='cleanup' and
                  [n for n,r in record[active]['motion']['operations'].items()if r.get('helix')]==[control[-1]]
                  and control[:-1]==record['original_operations']+[a['name']for a in kept],
                  '铣牙试验仅支持一处已核实的末道螺纹，前序加工必须完整')
            count,points,edges=final.status(folder)
            check(not edges and not (f/'ipw_repair').exists() and count==len(control)
                  and points==sum(map(len,probes.values())),'原始材料去除或刀路复查未通过')
            return True,('无槽' if plain else '带槽')+'整件试验副本在当前测点和虚拟装夹下复查通过'
        check(not any(v['thread_data']for v in rest.groups(plan)),'螺纹牙型独立验收尚未通过')
        check(record['operations']==record['original_operations']+[a['name']for a in kept],'保留工序或顺序不一致')
        last=rest.final_mesh(base)
        for home,stage in [(folder,active)]+[(base,k)for k in ('uniform_after',)+rest.DENSE[:rest.DENSE.index(last)+1]]:
            path=home/stage;primary=load(path/'comparison.json')
            if home==base:check(digest(base/(stage+'_end.cls'))==receipt['clsf'],'复查后刀位变化')
            native=load(path/'material.json')
            check(digest(home/(stage+'.cls'))==receipt['clsf'] and digest(path/'final_ipw.json')==primary['mesh_sha256']==native['mesh']['file_sha256']
                  and native['cache_reset']['paths_unchanged'] and native['checkpoint_removed'] and native['preferences']['restored']
                  and [op['name']for op in native['operations']]==record['operations'] and
                  all(op['status']=='GENERATED' for op in native['operations']),'材料去除证据不完整')
            for index,scan in enumerate([primary,rest.fine(home,stage,primary)]):
                check((scan['boundary_or_nonmanifold_edges']==0 or (home==base and stage not in ('uniform_after',last) and rest.exact_split(scan)))
                     and scan['offset_mm']==info['before'][index]['offset_mm'] and scan['sample_count']==sum(map(len,probes.values()))
                     and scan['stock']==scan['missing']==0 and scan['faces'].keys()==probes.keys() and
                     all(f['count']==len(probes[t]) and not f['stock'] and not f['missing']for t,f in scan['faces'].items()),
                     stage+' 整件复查存在残料、疑似缺料或网格异常')
        return True,'整件副本在当前测点和虚拟装夹下复查通过'
    except Exception as exc:return False,'整件待复核 · '+str(exc)[:170]

def report(folder,plan,record,receipt,shown=None):
    import html,WorkbenchLabels as labels,WorkbenchStations as stations
    directory,display=stations.review_names(shown,record['operations'])
    esc=lambda v:html.escape(str(v))
    ok,title=verdict(folder,plan,record,receipt)
    pending=frame.pending(load(folder/'full_plan.json')['process_lookup'])
    review=folder/'review'
    checks=(receipt or {}).get('checks',{})
    ops=record['operations']
    kept=[x for x in record.get('repair',[])if x.get('retained')]
    detail='保留 %d 道，其中补加工 %d 道。重开独立检查 %d / %d 道通过。'%(len(ops),len(kept),sum(bool(x.get('passed'))for x in checks.values()),len(ops))
    from WorkbenchCsvReam import SLOTS_NOMINAL,SLOTS_NOTE
    if fingerprint(plan)==SLOTS_NOMINAL:detail+=SLOTS_NOTE
    trial=review/'thread_study/form'
    trial_status=''
    import WorkbenchThreadPlain as mode
    plain=mode.plain(trial)
    if plain or (trial.parent/'relief.opt-in').is_file():
        try:
            import WorkbenchReliefCheck
            trial_status=WorkbenchReliefCheck.summary(folder)
        except Exception as exc:
            trial_status=('无槽原件待复核。' if plain else '带槽试验复核未完成。')+str(exc)[:140]
        if not ok:title+=(' · 无槽原件' if plain else ' · 原工艺与退刀槽试验分列')
        detail=trial_status+' 原工艺记录 · '+detail
    body=['<!doctype html><meta charset="utf-8"><title>XC 整件复查</title><style>body{max-width:1050px;margin:42px auto;font:16px/1.7 Microsoft YaHei;color:#173553}table{border-collapse:collapse;width:100%}th,td{padding:7px;border-bottom:1px solid #cedaea;text-align:left}th{background:#eef6fb}b{color:#a53d00}small{font-size:14px}</style>',
          '<small>XC 工作台　/　NX 2412　/　整件试算</small><h1>'+esc(title)+'</h1>',esc(detail),
          '<p>仅限单个模型、测试刀具与虚拟装夹。本报告未验证真实刀具、机床运动或生产放行条件。</p>']
    body.append(directory)
    if trial_status:
        body.append('<h2>无槽单牙刀与原始牙型</h2>' if plain else '<h2>退刀槽与单牙刀试验</h2>')
        note='试验未完成，查看详细记录。'
        if (trial/'relief.txt').exists() and (trial/'relief_evidence.json').exists():
            note=(trial/'relief.txt').read_text('utf8')
        if mode.cam(trial).is_file() and (trial/'review_copy.sha256').is_file():
            body.append('<a href="review/thread_study/form/'+mode.cam(trial).name+'">下载整件铣牙试验副本</a>')
        body.append('<p>'+esc(note).replace('\n','<br>')+'</p>')
        if (trial/'ipw_repair/roundtrip.txt').is_file():
            body.append('<p><a href="review/thread_study/form/ipw_repair/XC_IPW_REPAIRED_REVIEW.prt">查看修复的 NX 小平面体</a> · <a href="review/thread_study/form/final_check/receipt.json">铣牙副本逐道复查</a></p>')
        if (trial/'final_check/receipt.json').exists():
            body.append('<p><a href="review/thread_study/form/final_check/receipt.json">试验件重开后各工序检查</a> · <a href="review/thread_study/form/raw_validation.json">原始 IPW 与刀具明细</a></p>')
            body.append('<h2>整件试验的工序检查</h2><table><tr><th>工序</th><th>刀具</th><th>检查</th><th>过切</th><th>刀柄碰撞</th></tr>')
            items=load(trial/'final_check/receipt.json')
            for name in items['expected']:
                row=items['checks'].get(name,{})
                g=row.get('gouge',{})
                cells=[name,row.get('parents',['']*4)[2],'通过' if row.get('passed') else '待核',g.get('gouges','—'),g.get('holder_collisions','—')]
                body.append('<tr>'+''.join('<td>'+esc(t)+'</td>' for t in cells)+'</tr>')
            body.append('</table>')
        body.append('<h2>原工艺保留记录（替换铣牙前）</h2>')
        detail+=(' 无槽铣牙 · ' if plain else ' 退刀槽试验 · ')+note
    if pending:
        body.append('<h2>原表暂缓与替代</h2>')
        for v in pending:
            alt,=[x for x in rest.groups(plan)if x['feature_id']==v['feature_id']]
            body.append('<p><b>'+esc(v['feature_id'])+' · '+esc(alt['limits'][-1])+'</b><br>'+esc(' / '.join(v['reasons']))+'</p>')
    body.append('<h2>全部面的材料去除</h2><table><tr><th>阶段</th><th>偏移 mm</th><th>测点</th><th>残料</th><th>疑似缺料</th><th>异常边</th></tr>')
    stages={'original':'铣牙前原工艺' if any(v['thread_data']for v in rest.groups(plan))else '原工艺',
            'after':'补加工'+('（已撤销）' if not kept else ''),'cleanup':'铣牙后','uniform_after':'重开加密','refine_after':'重开细化'}
    for name in [*stages,*rest.DENSE[1:]]:
        d=(folder if name in ('original','after','cleanup')else review/'sampling')/name
        for key in ['comparison','fine']:
            f=d/(key+'.json')
            if f.exists():
                x=load(f)
                body.append('<tr><td>'+esc(stages.get(name,name))+'</td><td>%.4g</td><td>%d</td><td>%d</td><td>%d</td><td>%d</td></tr>'%tuple(x[k]for k in ('offset_mm','sample_count','stock','missing','boundary_or_nonmanifold_edges')))
    body.append('</table><p>各行使用相同测点。原始疑似缺料包含符号螺纹与圆柱毛坯的差异，须复核牙型。缺少复查记录的阶段不计通过。</p>')
    body.append('<h2>工艺与来源</h2><table><tr><th>区域</th><th>工艺</th><th>来源</th><th>计划步骤</th></tr>')
    for v in rest.groups(plan):
        body.append('<tr><td>'+esc(v['feature_id'])+'</td><td>'+esc(labels.template(v['name']))+'</td><td>'+esc(v['level'])+'</td><td>'+esc(' → '.join(labels.stage_title(t) for t in v['stages']))+'</td></tr>')
    body.append('</table><h2>保存重开与全件回放</h2><table><tr><th>工序</th><th>刀具</th><th>回放</th><th>过切</th><th>刀柄碰撞</th></tr>')
    tools={v['name']:v.get('tool')for v in load(review/'reopen.json')['checks']} if (review/'reopen.json').exists()else {}
    for name in ops:
        c=checks.get(name,{});g=c.get('gouge',{})
        body.append('<tr>'+''.join('<td>'+esc(t)+'</td>' for t in [display.get(name,name),tools.get(name,'待核'),'通过' if c.get('passed')else '待核',g.get('gouges','—'),g.get('holder_collisions','—')])+'</tr>')
    from WorkbenchPersistence import validation_link
    raw_link=validation_link(folder,ops)
    body.append('</table><p><a href="status.html">返回副本和原始记录</a>　'+raw_link+'</p>')
    (folder/'whole_report.html').write_text(''.join(body),'utf8')
    return title+'。'+detail
