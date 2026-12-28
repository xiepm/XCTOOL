"""Generate unmodified Quick panel selections per source case, without bypassing binding checks."""
from collections import defaultdict
import csv,json,sys
from pathlib import Path

def selections(case):
    role=case['role']
    name=case['table']
    library=case['library']
    if role=='shape':
        tools={op['tool'] for op in case['operations']}
        if 'D10C' in tools:library='模圣零件自动编程示范刀库'
        elif 'DJ6_1' in tools:library='铝-自动钻孔刀库-2'
        elif name=='XCWB-V9复杂吸盘外形':library='XCWB_V9_Complex'
        else:library='FBSJ自动钻孔刀库_1'
    if library=='产品加工刀库':library='FBSJ自动钻孔刀库'
    if library in ('MSaaa','零件加工示范刀库'):library='模圣零件自动编程示范刀库'
    if library=='XCWB_V9_Complex':
        frame,hole='XCWB-V9复杂吸盘框','XCWB-V9复杂吸盘孔'
    elif library=='FBSJ自动钻孔刀库_1':
        frame,hole='XCWB-V9吸盘框','XCWB-V9吸盘孔'
    elif library=='模圣零件自动编程示范刀库':
        frame,hole='模圣零件编程示范配置','模圣零件-孔加工示范配置'
    elif library=='铝-自动钻孔刀库':
        frame,hole='铝件编程配置9-1','铝材反面'
    elif '钢件' in name:frame,hole='钢件编程配置2-9','钢件'
    else:frame,hole='铝件编程配置2-9','铝材'
    s=dict(tool_library='installed::'+library,frame='installed::'+frame,hole='installed::'+hole)
    if role=='shape':s['shape']='installed::'+name
    s[role]=name if case['origin']=='reference' else case['origin']+'::'+name
    if case['origin']=='reference' and library=='铝-自动钻孔刀库':s['tool_library']=library
    return list(s.items())

def coupon_job(c):
    job=dict(key=c['id'],part=Path(c['model']['step']).with_suffix('.prt').name,
             kind=c['geometry']['kind'],selection=selections(c),target=c['table_sha256'])
    if c['role']=='shape':
        job['blank']=dict(top=1. if '示范配置' in c['table'] else 0.,
                          side=0. if c['table']=='铝件反面-外形倒角' else 1.)
    return job

def suite(path):
    groups=defaultdict(list)
    matched=defaultdict(set)
    with (path/'match.csv').open(encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            if row['match']=='matched' and not row['observed'].startswith('ERROR'):
                matched[row['case']].add((row['digest'],int(row['block']),int(row['operation_line']),row['row_sha256']))
    for c in json.loads((path/'coupons/cases.json').read_bytes()):
        ops=c['operations']
        exact=all((c['table_sha256'],c['line'],op['line'],op['sha256']) in matched[c['id']] for op in ops)
        n=c['geometry']['kind']
        priority=(not exact,not all(a['pending']for a in ops),n not in ('盲腰槽','通孔'),len(ops),c['line'])
        groups[c['table_sha256']].append((priority,coupon_job(c)))
    groups=[sorted(g,key=lambda u:u[0]) for g in groups.values()]
    if len(groups)!=40:raise ValueError('incomplete tables')
    queue=[g[i][1] for i in range(max(map(len,groups))) for g in groups if i<len(g)]
    for name,jobs in [('tables',queue[:40]),('all_tables',queue)]:
        (path/(name+'.json')).write_text(json.dumps(jobs,ensure_ascii=False),'utf8')
if __name__=='__main__':
    if sys.argv[1:2]==['--queue']:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        import template_queue
        template_queue.main(['jobs',*sys.argv[2:]])
    else:suite(Path(sys.argv[1]))
