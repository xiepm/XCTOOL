"""Reconcile NX-generated region receipts with the 5,273-row frozen inventory.

From the repo root: python tests/IndexedCoverage.py output.csv run_dir [run_dir ...]
Each directory is the output of tests/NxCouponCam.py. No machine approval.
"""
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def read(path):
    return json.loads(path.read_bytes())


def accepted(path,ledger):
    import WorkbenchCurrent as wc
    run=read(path)
    if not run['complete']:return
    batch,=path.parent.glob('reports/Current/XC_*')
    state=read(batch/'stages.json')
    info=read(batch/'current.json')
    report=info.get('fixed_axis',{})
    if not report.get('simulation_clear') or report.get('production_release') is not False:return
    check=wc.summarize(state)
    names=run['operations']
    if (not names or names!=state['operations'] or names!=info['replay']['passed'] or
            len(names)!=len(set(names)) or check['pending'] or check['warnings'] or check['unresolved']!=[]
            or info['held'] or info['replay']['transient'] or info['replay']['pending']):return
    src=state['csv_frame']
    if len(src['steps'])!=src['planned'] or src.get('failures'):return
    stage=state['final_verification']
    raw=state[stage]
    mesh=raw['mesh']['file_sha256']
    if hashlib.sha256((batch/stage/'final_ipw.json').read_bytes()).hexdigest()!=mesh:return
    faces={str(f['tag']) for f in read(batch/'plan.json')['analysis']['faces']}
    for scan in (raw['residual'],read(batch/stage/'fine.json')):
        if (scan['mesh_sha256']!=mesh or set(scan['faces'])!=faces or
                any(scan[k] for k in ('stock','missing','boundary_or_nonmanifold_edges')) or
                any(not v['count']for v in scan['faces'].values())):return
    if not all(v['passed'] for v in state['passages']):return
    for ev in src['steps']:
        a=ev['source']
        key=a['csv_sha256'],int(a['line']),a['row_sha256']
        item=ledger[key]
        if not (run['test']['target']==key[0] and run['test']['key']==key[0][:12]+'_'+item['块行']):continue
        if not (ev['retained'] and ev['name'] in names and ev['length']>0 and ev['full']['passed']
                and ev['clsf_sha256']==ev['full']['source_sha256'] and ev['native_builder']==a['nx_builder']
                and ev['actual']['part'] and ev['writes'] and
                all(abs(ev['actual'][k]-v)<.00001 for k,v in ev['writes'].items())):continue
        yield key,[item['模板'],item['特征'],item['条件'],item['块行'],*key,item['状态'],ev['name'],
                   ev['native_builder'],ev['tool'],round(ev['length'],5),ev['clsf_sha256'],mesh,
                   run['test']['part'],run['part_sha256'],','.join(e['name']for e in state['auxiliary']
                    if e.get('derived_from')==ev['name']),hashlib.sha256((batch/'stages.json').read_bytes()).hexdigest()]


def export(target,folders):
    with (ROOT/'docs/xc068/operations.csv').open(encoding='utf-8-sig') as stream:
        ledger={(v['模板 SHA256'],int(v['工序行']),v['行 SHA256']):v for v in csv.DictReader(stream)}
    if len(ledger)!=5273 or len({key[0]for key in ledger})!=40:raise ValueError('source inventory changed')
    results={}
    for folder in folders:
        for path in sorted(folder.glob('*/run.json')):
            for key,data in accepted(path,ledger):
                results[key]=data
    with target.open('w',encoding='utf-8-sig',newline='')as stream:
        out=csv.writer(stream,lineterminator='\n')
        out.writerow(['table','feature','condition','block','csv_sha256','line','row_sha256','xc068','operation',
                      'nx_builder','tool_id','cut_mm','clsf_sha256','ipw_sha256','coupon','part_sha256',
                      'finish_operation','stages_sha256'])
        out.writerows(results[k]for k in sorted(results))
    print(len(results),'distinct source rows,',len({k[0] for k in results}),'tables,',
          sum(ledger[k]['状态']!='有回执'for k in results),'outside xc068')


if __name__=='__main__':
    export(Path(sys.argv[1]),list(map(Path,sys.argv[2:])))
