"""XC planar 1.0. Reuse the Workbench plan and NX executor. Preserve the full shape for checking."""
import csv,hashlib,json,math
from pathlib import Path

MODE='平面自动编程（副本）'
PROFILE='planar_v1'
KINDS=frozenset(('boss_or_top_plane','closed_pocket','open_pocket','step_region','single_island_floor','multi_island_floor',
    'rounded_rectangular_pocket','through_slot','open_slot_region','through_open_slot','through_profile',
    'capsule_slot','through_capsule_slot','round_boss','circular_boss_top','open_notch','side_through_notch',
    'corner_through_notch','through_notch','closed_profile_pocket','curved_through_slot','curved_blind_slot'))
def reason(r,faces,ready):
    if r['state']=='reference':return '基准'
    if r['kind'] not in KINDS or r.get('thread_data'):return '转专项工艺'
    if r['level']=='P4':
        if r.get('setup')!='正面' or r['state']!='recipe':return '需另行装夹'
    elif id(r)not in ready:return '原表未具备逐行执行条件'
    d=r['dimensions']
    if d.get('access_axis',[0,0,1])!=[0,0,1] or not r['face_tags'] or not r['stages']:return '方向或工序待核对'
    for t in r['face_tags']:
        f=faces[t]
        if f['uf_type']==16 and abs(abs(f['direction'][2])-1.)<1e-6:continue
        if f['uf_type']==22 and (abs(f['normal'][2])<1e-6 or abs(f['normal'][2]-1.)<1e-6):continue
        return '非正向平底或直壁'
    return ''

def split(plan):
    import WorkbenchCsvFrame as frame
    q=plan['process_lookup']
    faces={x['tag']:x for x in plan['analysis']['faces']}
    ready={id(r) for r in frame.selection(q)}
    return [(r,reason(r,faces,ready))for r in q['items']]

def project(plan):
    import WorkbenchCsvFrame as frame,WorkbenchP4Batch as batch
    if plan['analysis']['units']!='mm' or plan['config'].get('mcs_origin')!=[0.,0.,0.]:
        raise ValueError('平面首版仅支持毫米和绝对原点的正向加工')
    entries=split(plan)
    chosen=[r for r,n in entries if not n or n=='基准']
    if not any(not n for r,n in entries):raise ValueError('没有可用的正面平底或直壁工序')
    q=dict(plan['process_lookup'],items=chosen,transitions=[])
    q.pop('sequence_review',None)
    q['counts']={k:sum(t['level']==k for t in chosen)for k in q['counts']}
    scoped=dict(plan,process_lookup=q)
    if frame.pending(q):raise ValueError('原表筛选后不完整，请单独核对')
    if not q['counts']['P4'] and not batch.standalone(scoped):
        raise ValueError('此组合没有独立平面工艺，先核对模板及其它特征')
    return scoped

def preview(plan):
    try:
        project(plan)
        entries=split(plan)
        return (sum(not n for r,n in entries),sum(len(r['stages'])for r,n in entries if not n),
                sum(bool(n) and n!='基准'for r,n in entries))
    except (TypeError,IndexError,ValueError,KeyError,AttributeError):return None

def message(counts):
    return '平面 %d 组 · 计划 %d 步 · 另列 %d 组。自动复查并按需补加工，保留完整零件作检查。'%counts

def write_list(folder,full):
    import WorkbenchLabels as labels
    with (folder/'planar.csv').open('x',encoding='utf-8-sig',newline='')as file:
        w=csv.writer(file);w.writerow(['特征','名称','类别','范围','级别','工艺','工序','NX面标识','原工艺名','原工序类型'])
        for r,n in split(full):
            w.writerow([r['feature_id'],r['label'],r['kind'],n or '计划内',r['level'],labels.template(r['name']),
                ' → '.join(labels.stage_title(a) for a in r['stages']),' '.join(map(str,r['face_tags'])),
                r['name'],' → '.join(a['subtype']for a in r['stages'])])
    (folder/'full_plan.json').write_text(json.dumps(full,ensure_ascii=False,allow_nan=False),'utf8')

def fingerprint(scoped):
    import WorkbenchP4Batch as jobs
    data=jobs.signature(scoped)
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest()

def report(folder,full,result,receipt,shown=None):
    """Summarize retained operations and stock on the saved full-body sample grid."""
    import html,WorkbenchP4Audit as audit,WorkbenchLabels as labels,WorkbenchStations as stations
    directory,display=stations.review_names(shown,result['operations'])
    def esc(t):return html.escape(str(t))
    matched={r['feature_id']:[e for stage in r['native'] for e in stage['attempts']if e.get('retained')]
             for r in result['rows']}
    for e in result.get('csv_frame',{}).get('steps',[]):
        if e.get('retained'):matched.setdefault(e['feature'],[]).append(e)
    import WorkbenchRecut as recut
    for action in result.get('repair',[]):
        if action.get('retained'):
            for key in action['owners']:matched.setdefault(key,[]).append(action)
    note_recut=recut.summary(folder,result,receipt)
    path=folder/'review/sampling/uniform_after/comparison.json'
    good=bool(receipt and audit.verified(receipt) and not list((folder/'review').glob('*error.txt')))
    q=json.loads(path.read_bytes()) if good and path.exists() else {}
    tools={e['source_id']:e.get('source_name',e['name'])for e in result['tools']}
    sections=[];seen=set()
    for row,note in split(full):
        group=row['feature_id']
        kept=matched.get(group,[])
        tags={str(t)for t in row['face_tags']}
        if not note:seen.update(tags)
        summary=' · '.join(('补加工 ' if 'owners'in e else '')+esc(display.get(e['name'],e['name']))+' '+esc(tools.get(e['tool'],e['tool'])) for e in kept)
        if not note and not kept:summary='未生成'
        cells=[esc(row['label'])+'<small>'+esc(group)+'</small>',esc(note or '平面组'),esc(labels.template(row['name']))+
               '<small>'+esc(' → '.join(labels.stage_title(a) for a in row['stages']))+'</small>',summary or '—']
        for key in ('stock','missing'):
            cells.append(str(sum(len(q['faces'][t][key])for t in tags)) if q and tags and all(q['faces'].get(t,{}).get('count') for t in tags) else '未核实')
        sections.append('<tr>'+''.join('<td>'+c+'</td>'for c in cells)+'</tr>')
    header='保存重开及独立复查完成' if good else '需复核原生诊断及重开记录'
    detail='材料采样尚未完成'
    if q:
        detail='整件 %d 个测点，偏移 %.4g mm，残料 %d 点，疑似缺料 %d 点，异常网格边 %d 条。'%(
            q['sample_count'],q['offset_mm'],q['stock'],q['missing'],q['boundary_or_nonmanifold_edges'])
        if all(q['faces'].get(t,{}).get('count')for t in seen):
            detail+=' 计划内关联面去重后，残料 %d 点，疑似缺料 %d 点。'%tuple(
                sum(len(q['faces'][t][k]) for t in seen) for k in ('stock','missing'))
    detail=note_recut+' '+detail
    document="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>XCTOOL 平面自动编程</title><style>body{font:15px/1.7 "Microsoft YaHei",sans-serif;color:#193751;margin:4%;background:#f6f9fc}small{display:block;color:#536e83}
table{border-collapse:collapse;background:white;width:100%}th,td{text-align:left;border-bottom:1px solid #ccdbe8;padding:12px}th{background:#134060;color:white}
h1{font-size:26px}a{color:#055f93}b{color:#9e5000}</style>
<small>XCtool / PLANAR 1.1</small><h1>平面工序与未加工区域</h1>"""
    document+='<p>'+esc(header)+' · 保留 '+str(len(result['operations']))+' 道工序 · <b>仿真副本，未放行</b></p>'
    document+='<p>'+esc(detail)+'</p><p>关联面包含共用外壁。分组计数可能重叠，共用补加工按 REST 编号只计一次。未选区域保留在整件检查中。测试刀柄和虚拟底板无法代表实际装夹。</p>'
    from WorkbenchPersistence import validation_link
    raw_link=validation_link(folder,result['operations'])
    document+='<p><a href="status.html">验证记录</a>　<a href="planar.csv">平面范围清单</a>　'+raw_link+'</p>'+directory
    document+='<table><tr><th>特征</th><th>范围</th><th>计划工艺</th><th>已保留工序和刀具</th><th>残料</th><th>疑似缺料</th></tr>'+''.join(sections)+'</table></html>'
    (folder/'planar_report.html').write_text(document,'utf8')
    return detail
