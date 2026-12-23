"""Independent review of exact CSV row coverage from archived NX receipts.
Only a verified source row in a clean run counts. No projection from a family,
feature match, identical row in another table, or substitute recipe.
"""
from pathlib import Path
import hashlib,json,csv,sys,html,zipfile
from collections import defaultdict,Counter

def read(p):return json.loads(p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(ok,why):
    if not ok:raise ValueError(why)

def verify(ds):
    c=read(ds/'current.json')
    steps=c['operations']
    clean=dict(stock=0,missing=0,boundary_or_nonmanifold_edges=0)
    check(steps and len(set(steps))==len(steps),'工序缺失或重名')
    from WorkbenchCurrent import finish_allowances
    remaining=dict(finish_allowances(read(ds/'stages.json')))
    # Older runs did not warn about template-inherited side and floor stock.
    permitted={name:[note] for name,note in remaining.items()}
    if remaining:
        permitted_old={name:[note.replace('原表末道保留','原表末道孔铣保留')]for name,note in remaining.items()}
    else:permitted_old={}
    check(c['warnings'] in ({},permitted,permitted_old) and c['held']==[] and c['pending']==[] and c['unresolved']==[],'警告或未核实工序')
    check(c['scan']==clean,'IPW 残料、疑似缺料或异常边')
    check(c['replay']['passed']==steps and c['replay']['pending']==[] and not c['replay']['transient'],'回放未通过或使用临时修复')
    check(sha(ds/'report.html')==c['report_sha256'],'报告变更')
    path=ds/'current_full/checks.json'
    check(sha(path)==c['replay']['sha256'],'回放记录变更')
    qc=read(path)
    check(qc['expected']==steps and set(qc['checks'])==set(steps),'回放范围不符')
    s=read(ds/'stages.json')
    check(s['operations']==steps,'工序顺序不符')
    end=s['final_verification']
    final=s[end]
    check(final['status']=='MESH_GENERATED' and final['clsf_sha256']==sha(ds/(end+'.cls')),'最终刀位文件不符')
    residual=final['residual']
    mesh=final['mesh']
    check(sha(ds/end/'final_ipw.json')==mesh['file_sha256']==residual['mesh_sha256'],'IPW 哈希不符')
    faces={str(q['tag'])for q in read(ds/'plan.json')['analysis']['faces']}
    check(faces and set(residual['faces'])==faces and all(q['count']>0 for q in residual['faces'].values())
        and all(residual[k]==0 for k in clean),'IPW 采样不完整')
    motion=final['motion']
    check(motion['unresolved']==[] and set(motion['operations'])==set(steps),'运动未核实')
    for name in steps:
        rc=qc['checks'][name]
        g=rc['gouge']
        check(rc['passed'] and rc['path_unchanged'] and g['completed'] and g['gouges']==g['holder_collisions']==0
            and motion['operations'][name]['clear'],'过切、刀柄或模拟底板未通过')
    keys=[]
    for step in s.get('csv_frame',{}).get('steps',[]):
        row=step['source']
        check(step['retained'] and step['name'] in steps and row['nx_subtype'] and row['unique_tool'],'原行未绑定')
        keys.append((row['csv_sha256'],row['line'],row['row_sha256']))
    return keys,steps,remaining

def evidence(base,archive,ui=()):
    results=defaultdict(list)
    paths=[]
    for folder in sorted(base.iterdir()):
        if folder.is_dir() and not folder.name.startswith(('user','nxuser')):
            paths.extend(sorted(folder.glob('*/run.json')))
    for ui_dir in ui:paths.append(ui_dir/'current.json')
    with archive.open('w',encoding='utf-8-sig',newline='')as f:
        writer=csv.writer(f)
        writer.writerow(['回执','试件','检查','原表行数','有刀路工序数','渠道'])
        for path in paths:
            p=path.parent
            interactive=path.name=='current.json'
            part=''
            link=path
            try:
                if interactive:
                    ds=p
                    part=read(path)['part_name']+'.prt'
                    saved=base/'ui'/part
                    reopened=read(saved.with_suffix('.reopen.json'))
                    check(reopened['verified'] and sha(saved)==reopened['sha256'] and
                        reopened['paths']==dict.fromkeys(read(path)['operations'],True),'界面试件重开结果不符')
                else:
                    n=read(path)
                    part=n['test']['part']
                    check(n['stage']=='verify' and 'error' not in n,n['error'].strip().splitlines()[-1][:170] if n.get('error') else '未验证')
                    prt=base/'nxread'/part
                    check(n['part_sha256']==sha(prt)==read(prt.with_suffix('.json'))['part_sha256'],'输入 PRT 已变更')
                    ds,=[f.parent for f in p.glob('reports/Current/*/current.json')]
                    actual=read(ds/'current.json')
                    check(all(n[k]==actual[k] for k in ('scan','held','operations','pending','unresolved','warnings','replay')),'回执不一致')
                link=ds/'report.html'
                keys,steps,allowances=verify(ds)
                for key in keys:results[key].append((part,link,bool(allowances)))
                msg='通过' if not allowances else '待精加工 · '+next(iter(allowances.values()))
            except (ValueError,KeyError,TypeError,IndexError,OSError) as e:
                msg=str(e);keys=[];steps=[]
            writer.writerow([link,part,msg,len(keys),len(steps),'界面' if interactive else 'NX 批处理'])
    return results

def write(base,ui,baseline):
    rows={}
    models={}
    parts=defaultdict(set)
    for folder in ['coupons','shape06models','drillModels']:
        p=base/folder
        if not p.exists():continue
        combined=read(p/'cases.json')
        if (p/'variants.json').is_file():combined+=read(p/'variants.json')
        for c in combined:
            model=c['model']
            step=p/model['step']
            native=base/'nxread'/step.with_suffix('.prt').name
            if step.name not in models:
                receipt=read(native.with_suffix('.json'))
                check(sha(step)==model['sha256']==receipt['step_sha256'] and sha(native)==receipt['part_sha256'],'模型回读不符 '+step.name)
                models[step.name]=step
            for op in c['operations']:
                key=c['table_sha256'],op['line'],op['sha256']
                if folder=='coupons':
                    check(key not in rows,'重复原行')
                    rows[key]=(c,op)
                check(key in rows and rows[key][0]['id']==c['id'],'试件无对应配置')
                parts[key].add(native.name)
    import FeatureCoupons as fc
    check(baseline.is_dir(),'核查须读取历史 NX 原始回执')
    old=fc.freeze(baseline)
    for c in fc.build_cases(set()):
        for op in c['operations']:
            key=c['table_sha256'],op['line'],op['sha256']
            if key in old:
                check(key not in rows, '基准行重复')
                rows[key]=(c,dict(op,pending=False))
            else:check(key in rows and rows[key][0]['id']==c['id'],'原始模板变更')
    check(len(rows)==5273 and sum(op['pending'] for c,op in rows.values())==5236,'基准不符')
    valid=evidence(base,base/'attempts.csv',ui)
    check(not set(valid)-set(rows),'执行行不在目录内')
    totals=defaultdict(Counter)
    names={}
    pending=set()
    with (base/'coverage.csv').open('w',encoding='utf-8-sig',newline='')as f:
        out=csv.writer(f)
        out.writerow(['模板','来源','模板 SHA256','块行','特征','条件','工序行','工序名称','刀具','行 SHA256','历史通过','本轮同试件复核','状态','候选试件','报告路径'])
        for key,(c,op) in rows.items():
            names[key[0]]=(c['role'],c['table'],c['origin'])
            count=totals[key[0]]
            count['total']+=1
            links=[link for name,link,stock in valid[key] if name in parts[key] and not stock]
            retained=[link for name,link,stock in valid[key] if name in parts[key] and stock]
            if retained and not links:count['stock']+=1
            if links:count['now']+=1
            if not op['pending']:count['old']+=1
            elif links:count['new']+=1
            else:
                count['pending']+=1
                pending.add(c['id'])
            out.writerow([c['table'],c['origin'],key[0],c['line'],c['geometry']['kind'],c['block'],op['line'],op['operation'],op['tool'],op['sha256'],
                          int(not op['pending']),int(bool(links)),('待精加工' if retained else '待验证') if op['pending'] and not links else '有回执',
                          ' / '.join(sorted(parts[key])),links[-1] if links else retained[-1] if retained else ''])
    (base/'remaining.json').write_text(json.dumps([t for t in read(base/'all_tables.json')if t['key'] in pending],ensure_ascii=False),'utf8')
    check(len(totals)==40,'模板数不符')
    allrows=sum(totals.values(),Counter())
    print(len(models),allrows,'covered',sum(t['pending']==0 for t in totals.values()),'remaining cases',len(pending))
    for role in ('shape','frame','hole'):
        print(role,sum((t for h,t in totals.items() if names[h][0]==role),Counter()))
    return totals,names,models,allrows

if __name__=='__main__':write(Path(sys.argv[1]),[Path(s)for s in [sys.argv[2],*sys.argv[4:]] if s!='-'],Path(sys.argv[3]))
