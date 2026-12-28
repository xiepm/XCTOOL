"""Create an offline index and shareable coupon kit after running CouponReport.py."""
from pathlib import Path
from collections import Counter, defaultdict
from html import escape
import csv, json, sys, zipfile

def read(base,name):
    with (base/name).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))

def bundle(base, rows):
    out=base/'XCTOOL-068-Coupons.zip'
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as z:
        steps=set()
        for folder in ['coupons','shape06models','drillModels']:
            for p in sorted((base/folder).glob('*')):
                if p.suffix.lower()=='.step':
                    if p.stem in steps:raise ValueError('Duplicate step')
                    steps.add(p.stem)
                elif p.name not in ('cases.json','variants.json'):continue
                z.write(p,p.relative_to(base).as_posix())
        for stem in sorted(steps):
            for ext in ['prt','json']:
                p=base/'nxread'/(stem+'.'+ext)
                z.write(p,p.relative_to(base).as_posix())
        for rev in sorted((base/'ui').glob('*.reopen.json')):
            for p in [rev,rev.with_name(rev.name.replace('.reopen.json','.prt'))]:
                z.write(p,p.relative_to(base).as_posix())
        for filename in ['all_tables.json','dRepro/jobs.json','equivalents.csv','operations.csv']:
            z.write(base/filename,filename)
        if any(p[:-4] not in steps for row in rows for p in row['候选试件'].split(' / ') if p):
            raise ValueError('Missing model')
        z.writestr('README.txt','''XCTOOL 0.6.8 研发试件 · NX 2412
先读 operations.csv。历史通过的 37 行来自早期独立回执，没有在此包重复生成。
同几何的多条工序、不同装夹或刀库可以共享一件试件。候选试件不代表已经匹配或通过。
coupons 内有首批几何与原表块的对应关系。shape06models 和 drillModels 内为外形、钻孔修订试件。
nxread 内为导入后的未加工 PRT 和几何回读。请在副本中测试。all_tables.json 为首批选表输入。
dRepro/jobs.json 是钻孔批次最终选表输入，按 key 覆盖首批对应任务。equivalents.csv 是跨库检索记录。
ui 内是两件 NX 界面生成并保存的 PRT，已复查重开时的刀路。切勿作为试切程序使用。
仅用于软件回归。碰撞检查使用模拟底板和参考刀柄，未核验实际装夹和机床运动。
''')
    with zipfile.ZipFile(out) as z:
        if z.testzip():raise ValueError('Bad CRC')
    return len(steps)

def link(path,caption):
    return '<a href="'+escape(path)+'">'+escape(caption)+'</a>'

def make(base):
    rows=read(base,'coverage.csv')
    attempts=read(base,'attempts.csv')
    tools=read(base,'equivalents.csv')
    with (base/'operations.csv').open('w',encoding='utf-8-sig',newline='') as f:
        fields=[key for key in rows[0] if key!='报告路径']
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore',lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    n=bundle(base,rows)
    parts=defaultdict(list)
    labels={'frame':'框槽','shape':'外形','hole':'孔加工'}
    types={item['table_sha256']:labels[item['role']] for item in json.loads((base/'coupons/cases.json').read_bytes())}
    for r in rows:parts[r['模板 SHA256']].append(r)
    now=sum(int(r['本轮同试件复核'])for r in rows)
    old=sum(int(r['历史通过'])for r in rows)
    verified=sum(r['状态']=='有回执' for r in rows)
    stock=sum(r['状态']=='待精加工' for r in rows)
    if len(parts)!=40 or len(rows)!=5273 or old!=37 or now+old!=verified:raise ValueError('Coverage mismatch')
    bytable=[]
    count=0
    for h,items in parts.items():
        done=[row for row in items if row['状态']=='有回执']
        pending=len(items)-len(done)
        count+=int(not pending)
        held=sum(row['状态']=='待精加工' for row in items)
        example=next((r['报告路径']for r in done if r['报告路径']),None)
        proof=link(Path(example).as_uri(),'原生报告') if example else '—'
        title=escape(items[0]['模板'])
        tr=f'<tr data-pending="{pending}"><td>{types[h]}</td><td>{title}<small> · {h[:8]}</small></td><td>{len(items)}</td><td>{len(done)}</td><td>{held}</td><td>{pending}</td><td><progress max="{len(items)}" value="{len(done)}"></progress></td><td>{proof}</td></tr>'
        bytable.append((types[h],title,tr))
    clicks=[]
    for a in attempts:
        if a['渠道']!='界面':continue
        name=a['试件']
        label={'XC_0d6f7e1bb533f43c.prt':'盲腰槽','XC_9039c18755092dca.prt':'平底盲孔'}.get(name,name)
        clicks.append(f"""<p><b>{escape(label)}</b>　刀路 {a['有刀路工序数']} 道，原表 {a['原表行数']} 行　
        {link(Path(a['回执']).as_uri(),'检查报告')}　{link('ui/'+name,'保存的 PRT')}　{link('ui/'+name[:-4]+'.reopen.json','重开记录')}</p>""")
    matched=[r for r in tools if r['result']=='unique' and r['both_nx_readbacks']=='1']
    directions=lambda seq: len({(r['source'].split(':')[0],r['destination_sha256']) for r in seq})
    data=f"""<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>XCTOOL 0.6.8　NX 逐行核查</title>
<style>
body{{max-width:1100px;margin:auto;padding:32px 4%;font:15px/1.65 'Microsoft YaHei',sans-serif;background:#f3f6f8;color:#17384e}}
h1,h2{{margin:0 0 12px}}h2{{font-size:19px}}p{{margin:7px 0}}small{{color:#597280}}
a{{color:#006696;text-underline-offset:4px}}nav{{display:flex;gap:24px;flex-wrap:wrap;margin:16px 0}}
aside{{border-left:4px solid #c57604;padding:8px 16px;background:#fff1d7;color:#703900}}
section{{padding:18px 22px;margin:16px 0;background:white;border-radius:10px;overflow:auto}}
header{{background:#103750;color:white;border-radius:12px;padding:22px 26px}}
.grid{{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));color:#bdd6e6}}
.grid b{{display:block;font-size:27px;color:white}}
table{{border-collapse:collapse;width:100%;font-size:14px;white-space:nowrap}}
th,td{{padding:9px 11px;border-bottom:1px solid #dee8ee;text-align:right}}
th{{color:#4a6575;background:#f1f5f7}}td:nth-child(-n+2),th:nth-child(-n+2){{text-align:left}}
tr:hover{{background:#e9f7fc}}progress{{width:100px;accent-color:#06796b}}
input{{margin:0 8px 12px 0;padding:8px;border-radius:4px;border:1px solid #a9b9c1}}
</style><header>NX 2412.1700　 /　 XCTOOL 0.6.8 开发版
<h1>工艺表逐行核查</h1><div class="grid">
<div>原表行均有回执<b>{count} / 40 表</b></div><div>合计有回执<b>{verified:,} / 5,273 行</b></div>
<div>本轮新增<b>{now:,} 行</b></div><div>仍待验证<b>{len(rows)-verified:,} 行</b></div><div>不同试件<b>{n} 件</b></div></div></header>
<nav><a href="coverage.csv">工序与报告明细</a><a href="attempts.csv">全部尝试及失败原因</a><a href="equivalents.csv">跨库检索记录</a><a href="XCTOOL-068-Coupons.zip">下载 STEP 与 PRT 试件包</a></nav>
<aside>尚未通过整库验收。待验证行中有 {stock} 行对应的工艺末道仍留有余量，即使 IPW 采样为零，也需单独复核精加工。其余 {len(rows)-verified-stock:,} 行尚无完整通过证据。</aside>
<section><h2>在 NX 界面点击自动编程</h2>{''.join(clicks)}
<p>平底盲孔使用通用策略，未计入原表执行数。其余 {len(attempts)-len(clicks):,} 条为 NX 批处理尝试，包含失败与复测。部分钻孔循环依赖独立会话。重开记录只核对刀路是否保留。</p></section>
<section><h2>逐表结果</h2><p>旧版 {old} 行与本轮 {now} 行按模板哈希、原行号及行哈希去重。表中“留量”已包括在“待验证”内。每份原生报告展示一个通过样本。</p>
<input type="search" id="query" placeholder="搜索模板、类别或哈希" aria-label="搜索工艺表"><label><input type="checkbox" id="pending">仅看待验证的表</label>
<table><thead><tr><th>类别</th><th>模板</th><th>总行</th><th>有回执</th><th>留量</th><th>待验证</th><th>进度</th><th>样例</th></tr></thead><tbody>
{''.join(t for _,_,t in sorted(bytable))}</tbody></table></section>
<section><h2>刀具、残料与碰撞检查范围</h2>
<p>遍历 {directions(tools)} 个跨库方向共 {len(tools):,} 条组合，{directions(matched)} 个方向存在唯一等效刀，共 {len(matched):,} 条。双端刀具已在 NX 回读，仍需核实实际装夹与用途。</p>
<p>检查试件对应关系、原表执行顺序、刀路回放、NX 过切与刀柄检查、模拟底板间隙及 IPW 全面采样。没有执行机床运动仿真，不作上机放行。不同工艺共用几何试件。未执行、缺证据、只生成模型或只匹配候选的工序均不计通过。</p></section>
<script>
const q=document.querySelector('#query'),p=document.querySelector('#pending');
function filterRows(){{for(const row of document.querySelectorAll('tbody tr')) row.hidden=!row.textContent.toLowerCase().includes(q.value.toLowerCase().trim())||(p.checked&&row.dataset.pending==='0')}}
q.oninput=p.onchange=filterRows;
</script></html>"""
    (base/'index.html').write_text(data,'utf8')
    print(n,verified,now,old,stock,count,len(attempts),len(matched))
if __name__=='__main__':
    if sys.argv[1:2]==['--serial']:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        import template_serial
        template_serial.main(sys.argv[2:])
    elif sys.argv[1:2]==['--migration']:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        import template_migration
        template_migration.main(sys.argv[2:])
    elif sys.argv[1:2]==['--retest']:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        import template_retest
        template_retest.main(sys.argv[2:])
    elif sys.argv[1:2]==['--r9-receipts']:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        import template_r9_receipts
        raise SystemExit(template_r9_receipts.main(sys.argv[2:]))
    elif sys.argv[1:2]==['--r9-reopen-preflight']:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        import template_r9_reopen
        raise SystemExit(template_r9_reopen.main(sys.argv[2:]))
    else:make(Path(sys.argv[1]))
