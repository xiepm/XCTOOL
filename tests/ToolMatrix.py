"""Write all directed cross-library decisions. A unique candidate is not clearance to cut."""
import csv,json,sys
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'runtime/xc')]
import WorkbenchStrategy as strategy, WorkbenchXctool as xc, WorkbenchCsvTools as ct
import xc_part_process_config as cfg

def matrix(out,receipts):
    libs={r['sha256']:r for r in xc.choices(cfg,'tool_library')}
    index={h:strategy.Equivalents(ct.Library(r))for h,r in libs.items()}
    native={}
    for path in receipts.glob('*.json'):
        entry=json.loads(path.read_bytes())
        key=entry['id']
        native[key]=entry['status']=='readback' and entry['result']['selected_id']==key
    total=Counter()
    with (out/'equivalents.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['library','source','tool','destination','destination_sha256','target','target_name','signature','result','both_nx_readbacks'])
        for a,src in index.items():
            for rec in src.lib.data['records']:
                key='%s:%d:%d'%(a,rec['index'],rec['offset'])
                for b,dst in index.items():
                    if a==b:continue
                    result='unique'
                    identity=name=''
                    try:
                        identity=dst.resolve(src,key)
                        name=dst.lib.data['records'][int(identity.split(':')[1])]['name']['value']
                    except ValueError as exc:result=str(exc)
                    both=bool(native.get(key) and native.get(identity))
                    total[a,b,result,both]+=1
                    writer.writerow([libs[a]['name'],key,rec['name']['value'],libs[b]['name'],b,identity,name,
                                     src.keys.get(key,''),result,int(both)])
    if len(libs)!=17 or len(set(k[:2] for k in total))!=272 or sum(total.values())!=1972*16:
        raise ValueError('unexpected source count')
    counts=Counter()
    for (a,b,reason,both),n in total.items():counts[reason,both]+=n
    print(counts)
    print('directional pairs with unique tools',len({k[:2]for k in total if k[2]=='unique'}))
if __name__=='__main__':matrix(*map(Path,sys.argv[1:]))
