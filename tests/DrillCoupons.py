"""Additional coupons with modelled entry chamfers for verified original drill sequences."""
from pathlib import Path
import json,sys,hashlib

# Route existing coupon files before importing any checkout-specific geometry
# or drilling code. The portable queue imports only its selected release.
if __name__ == '__main__' and sys.argv[1:2] == ['--archive']:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import template_archive
    raise SystemExit(template_archive.main(sys.argv[2:]))

if __name__ == '__main__' and sys.argv[1:2] == ['--history']:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import template_history
    raise SystemExit(template_history.main(sys.argv[2:]))

if __name__ == '__main__' and sys.argv[1:2] == ['--ledger']:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import template_ledger
    raise SystemExit(template_ledger.main(sys.argv[2:]))

if __name__ == '__main__' and sys.argv[1:2] == ['--portable']:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import template_portable
    raise SystemExit(template_portable.main(sys.argv[2:]))

import FeatureCoupons as fc
from CouponSuites import selections
import WorkbenchCsvDrills as dr
import WorkbenchCsvCycles as cycles
import WorkbenchAluminiumRows as al

def build(folder):
    folder.mkdir(exist_ok=False)
    cache={}
    result=[]
    jobs=[]
    for case in fc.read(folder.parent/'coupons/cases.json'):
        h,line=case['table_sha256'],case['line']
        geo=case['geometry']
        if not (line in dr.GROUPS.get(h,{}) and h not in dr.rim.REAR or h==cycles.TABLE and line==518):continue
        s,=geo['segments']
        geo['entry']=.3
        if dr.prep.sequence(h,line):
            s['attribute']=[dr.prep.TITLE,dr.prep.VALUE]
            geo['entry']=dr.prep.WIDTH[case['block']]
        elif dr.ream.sequence(h,line):
            s['attribute']=[dr.ream.TITLE,'REAM']
            # Use the actual reamer nominal, never the interval midpoint.
            expected=float(next(op['tool'].replace('铰刀','').lstrip('D') for op in case['operations'] if '铰刀' in op['tool']))
            low,high=dr.GROUPS[h][line][1]
            if not low<=expected<=high:raise ValueError(case['id'])
            s['d']=expected
        elif h==cycles.TABLE:s['d']=3.5
        else:
            a,b=dr.GROUPS[h][line][1]
            supported=[x for x in (2.,2.8,3.5,4.7,5.6,7.5) if a<=x<=b]
            if len(supported)!=1:raise ValueError(case['block'])
            s['d']=supported[0]
        if geo['family']==12:geo['included']=118. if dr.blind.LIBRARIES[h]==al.LIB else 120.
        sel=dict(selections(case))
        if h==al.FRONT or any(t['tool']=='DJ6_1' for t in case['operations']):sel['tool_library']='installed::铝-自动钻孔刀库-2'
        if h==al.FRONT and (s['d'] in (2.,4.7,5.6,7.5) or line==451):
            sel['tool_library']='dedicated::铝-自动钻孔刀库-2'
            if geo['family']==12:geo['included']=120.
        sel['shape']='installed::外形加工-示范配置-吸盘'
        s['z']=8.
        descriptor=json.dumps(geo,sort_keys=True,ensure_ascii=False)
        key=hashlib.sha256(descriptor.encode()).hexdigest()[:16]
        if key not in cache:cache[key]=fc.make_step((str(folder/('XC_'+key+'.step')),geo))
        case['model']=cache[key]
        result.append(case)
        jobs.append(dict(key=case['id'],part=case['model']['step'].replace('.step','.prt'),kind=geo['kind'],
                         selection=list(sel.items()),target=h,blank=dict(top=0.,side=0.)))
    (folder/'cases.json').write_text(json.dumps(result,ensure_ascii=False,indent=1),'utf8')
    (folder/'jobs.json').write_text(json.dumps(jobs,ensure_ascii=False),'utf8')
    print(len(result),len(cache),sum(len(c['operations']) for c in result))
if __name__=='__main__':build(Path(sys.argv[1]))
