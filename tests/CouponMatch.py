"""Replay the adapter against real NX coupon readbacks; a match is not a toolpath."""
import hashlib, json, sys, csv
from pathlib import Path
from collections import Counter

def sha(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            value.update(block)
    return value.hexdigest()

def results_for(case, items, strict=False):
    selected=[item for item in items if item['face_tags'] and
              (case['role']=='shape' or item.get('block_line')==case['line'])]
    if strict:
        # Never stitch two features, repeated rows, or reordered operations into one job.
        exact=[item for item in selected if item['status']=='matched']
        if exact and case['role']!='shape':
            expected=[(op['line'],op['sha256'],op['operation'],op['tool']) for op in case['operations']]
            actual=[(r['line'],r['row_sha256'],r['name'],r['tool']) for r in exact[0]['rows']]
            if len(selected)!=1 or not exact[0].get('feature_id') or actual!=expected:
                raise ValueError('Ambiguous or incomplete coupon chain '+case['id'])
        rows=[(r['line'],r['row_sha256']) for item in selected for r in item['rows']]
        if len(rows)!=len(set(rows)):
            raise ValueError('Repeated coupon row '+case['id'])
    return {(op['line'],op['row_sha256']):item['status'] for item in selected for op in item['rows']}

def replay(folder, readback, dest, *, strict=False):
    import WorkbenchMatch as match, xc_part_process_config as cfg
    import xc_template_match as tm
    db = match.catalog(cfg,{})[0]
    defaults={r:m for (r,h),(m,t) in db.items() if 'XC增补-V9复杂吸盘' in m['name']}
    cache={}
    def evaluate(case):
        key=(case['role'], case['table_sha256'])
        selected = db[key][0]
        refs = {**defaults, case['role']:selected}
        model = case['model']
        step = folder/model['step']
        raw = readback/step.with_suffix('.json').name
        if strict and raw.with_suffix('.error').exists():
            raise ValueError('Unresolved NX import error '+step.name)
        saved = json.loads(raw.read_bytes())
        if not sha(step)==saved['step_sha256']==model['sha256'] or sha(raw.with_suffix('.prt'))!=saved['part_sha256']:
            raise ValueError('Source changed '+step.name)
        k = (key,model['sha256'],saved['part_sha256'],sha(raw))
        if k not in cache:
            f = db['frame',refs['frame']['sha256']][1]
            graph=tm.geo.recognize_extended(saved['analysis'])
            data=tm.evaluate(saved['analysis'],graph,refs,f)[0]
            cache[k]=[q for q in data if q['role']==case['role'] and q['source']['sha256']==key[1]]
        return cache[k]
    totals=Counter()
    with dest.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['case','table','digest','block','feature','step','operation_line','row_sha256','pending','tool','operation','match','observed'])
        for case in json.loads((folder/'cases.json').read_bytes()):
            try:
                items=evaluate(case)
                results=results_for(case,items,strict)
                observed=' / '.join(str((item['kind'],item.get('block_line'),item['status'])) for item in items)
            except Exception as exc:
                results={}
                observed='ERROR '+repr(exc)
            for op in case['operations']:
                status=results.get((op['line'],op['sha256']),'unmatched')
                writer.writerow([case['id'],case['table'],case['table_sha256'],case['line'],case['geometry']['kind'],
                    case['model']['step'],op['line'],op['sha256'],int(op['pending']),op['tool'],op['operation'],status,observed])
                totals[case['role'],status]+=1
    print(totals)
if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]
    if sys.argv[1:2]==['--exterior']:
        sys.path.insert(0,str(root/'scripts'))
        import template_exterior
        raise SystemExit(template_exterior.main(sys.argv[2:]))
    sys.path[:0]=[str(root/'src'),str(root/'runtime/xc')]
    replay(*map(Path,sys.argv[1:]))
