"""Generate independent feature coupons for the remaining 0.6.7 template rows.
Run with development Python (CadQuery). Never treats a solid as toolpath evidence.
"""
from pathlib import Path
import sys, math, json, hashlib, csv
from collections import defaultdict

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'runtime/xc')]
import WorkbenchMatch as wm
import WorkbenchCsv as cv
import xc_part_process_config as cfg

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def read(p):
    return json.loads(p.read_bytes())

def geometry_digest(geometry):
    """Full descriptor identity. Keep the original 16-digit STEP filename convention."""
    descriptor=json.dumps(geometry,sort_keys=True,ensure_ascii=False,allow_nan=False)
    return hashlib.sha256(descriptor.encode()).hexdigest()

def freeze(results):
    # Require native replay, not the historical type-only register.
    keys=set()
    if results.is_file():
        # Replay the frozen job selection on machines without the historical NX archives.
        # This index is for case generation only. CouponReport still requires original receipts.
        with results.open(encoding='utf-8-sig',newline='') as f:
            for row in csv.DictReader(f):
                if row['历史通过']=='1':
                    keys.add((row['模板 SHA256'],int(row['工序行']),row['行 SHA256']))
        if len(keys)!=37:raise ValueError('Invalid case selection')
        return keys
    for name,n in [('suite01',6),('cross03',2),('mix02',2),('rim05',1)]:
        files=list((results/name).rglob('stages.json'))
        if len(files)!=n:raise ValueError('Missing case reports '+name)
        for f in files:
            q=read(f)
            if name=='rim05':
                r=read(f.parent/'review/receipt.json')
                passed={k for k,v in r['checks'].items() if v['passed']}
                if not r['complete'] or not r['unchanged']:raise ValueError(f)
            else:
                r=read(f.with_name('current.json'))
                if any(r[k]for k in ('unresolved','held','pending','warnings')) or any(r['scan'].values()):raise ValueError(f)
                passed=set(r['replay']['passed'])
            if passed!=set(q['operations']):raise ValueError(f)
            for step in q['csv_frame']['steps']:
                a=step['source']
                if step['retained'] and step['name'] in passed:
                    keys.add((a['csv_sha256'],a['line'],a['row_sha256']))
    if len(keys)!=37:raise ValueError('Unexpected 0.6.7 baseline')
    return keys

def pick(pair,prefer):
    a,b=pair
    if a>0 and not b:return max(a+.5,prefer)
    if not (0<=a<=b and math.isfinite(b)):raise ValueError(pair)
    if not b:return prefer
    if a==b:return a
    if a<prefer<b:return prefer
    return round((a+b)*.5,5)

def description(m,t,b,rows):
    family=b.get('family')
    notes=[]
    if m['role']=='hole':
        seg=b['segments']
        if not seg:
            # The two dimensionless M16 blocks duplicate the same-family operations.
            candidates=[q for q in t['blocks'] if q['name']==b['name'] and q['family']==family and q['segments']]
            src,=candidates
            def hashes(block):return [rows[n]['source']['row_sha256'] for n in block['row_lines']]
            if hashes(src)!=hashes(b):raise ValueError('ambiguous source')
            seg=src['segments']
            notes.append('缺孔段，试件尺寸来自同表相同工序 L%d，不自动视为命中'%src['source']['line'])
        sizes=[]
        for s in seg:
            dia=pick(s['diameter_range'],0)
            depth=pick(s['depth_range'],round(min(12.,max(2.,dia)),4))
            if s['attribute_value']=='M8x1.25_R_DEPTH15':depth=pick(s['depth_range'],20.)
            sizes.append(dict(d=dia,z=depth,color=s['color'],attribute=[s['attribute_title'],s['attribute_value']]))
        if any(u['d']<=l['d']for u,l in zip(sizes,sizes[1:])):notes.append('反肩或同径，需核实装夹及可达性')
        if any(i['color'] or i['attribute'][0] for i in sizes):notes.append('孔段有颜色或属性条件')
        if any(k in b['name']for k in ('螺纹','牙孔','攻牙')):notes.append('仅造底孔，需独立牙型及螺纹标注')
        kind={11:'通孔',12:'锥底盲孔',13:'复合孔',15:'平底盲孔'}[family]
        return dict(kind=kind,family=family,segments=sizes,notes=notes)
    if m['role']=='frame':
        u=b['subtype']
        rule=b['recognition']
        rg=rule['ranges']
        kind={(11,0):'凸台',(12,1):'盲腰槽',(12,0):'封闭槽',(13,0):'开放槽',(13,2):'斜壁',
              (13,3):'三壁槽',(13,4):'两壁槽',(13,5):'台阶',(14,0):'通槽',(14,1):'通腰槽'}[family,u]
        cap=family in (12,14) and u==1
        w=pick(rg['width_mm'],14.)
        lo,hi=rg['inner_radius_mm']
        if not cap and 2*lo>=w and rg['width_mm'][1]>2*lo:
            w=round((rg['width_mm'][1]+2*lo)/2,5)
        z=pick(rg['depth_mm'],round(min(10.,max(2.,w*.6)),5))
        r=w/2 if cap else min(pick([lo,hi],max(1.,min(w*.19,5.))),w*.46)
        if not cap and 0<lo<w/2 and r<lo:r=(lo+w/2)/2
        if family==13 and u in (2,4,5):r=0.
        if hi and not lo<=r<=hi:notes.append('原表 S 条件需核实')
        length=pick(rg['length_mm'],max(w*1.65,28.))
        if length<=w and rg['length_mm'][1]>w:length=round((w+rg['length_mm'][1])/2,5)
        if rule['color'] or rule['attribute_title']:notes.append('底面选择条件需回读')
        return dict(kind=kind,family=family,subtype=u,width=round(w,5),length=round(length,5),
                    radius=round(r,6),depth=z,color=rule['color'],notes=notes)
    fields=[r['fields'] for r in t['rows']]
    colors=[int(f['face_color'])for f in fields if f['process_type']=='605' and f['face_color']]
    if colors:notes.append('曲面颜色需在 NX 核实')
    return dict(kind='外形',bowl_radius=18.,notch_radius=4.,ipw_radius=3.5,chamfer=any(f['process_type']=='603'for f in fields),
        notch='D4清角' in m['name'],ipw='IPW' in m['name'],colors=colors,notes=notes)

def build_cases(old):
    db,inv=wm.catalog(cfg,{})
    if inv['skipped'] or len(db)!=40:raise ValueError(inv['skipped'])
    allkeys=set()
    result=[]
    for (role,h),(m,t) in db.items():
        rows=cv.validate_rows(m,t,wm.checked(m))
        for b in t.get('blocks') or [dict(name=m['name'],source=dict(line=min(rows)),row_lines=list(rows))]:
            chain=[]
            for n in b['row_lines']:
                key=(h,n,rows[n]['source']['row_sha256'])
                if key in allkeys:raise ValueError('duplicate operation')
                allkeys.add(key)
                chain.append(dict(line=n,sha256=key[-1],pending=key not in old,tool=rows[n]['fields']['tool_name'],
                                  operation=rows[n]['fields']['name'],native=list(cv.native_key(rows[n]))))
            if not any(s['pending']for s in chain):continue
            geo=description(m,t,b,rows)
            code=h[:12]+'_'+str(b['source']['line'])
            result.append(dict(id=code,table=m['name'],origin=m['origin'],role=role,library=m['library'],
                table_sha256=h,line=b['source']['line'],block=b['name'],operations=chain,geometry=geo))
    if len(allkeys)!=5273 or not old<=allkeys or len({q['id']for q in result})!=len(result):raise ValueError('coverage')
    return result

def solid(g):
    import cadquery as cq
    def box(x,y,z):return cq.Workplane('XY').box(x,y,z,centered=(True,True,False))
    def cutter(w,l,z,r,cap=False):
        if cap:return cq.Workplane('XY').slot2D(l,w).extrude(z)
        q=box(l,w,z)
        return q.edges('|Z').fillet(r) if r else q
    k=g['kind']
    if 'segments' in g:
        seg=g['segments'];D=max(s['d']for s in seg)
        if min(min(s['d'],s['z'])for s in seg)<=0:raise ValueError(seg)
        point=seg[-1]['d']/2/math.tan(math.radians(g.get("included",118.)/2.)) if g['family']==12 else 0.
        depth=sum(s['z']for s in seg)
        top=depth+(max(4.,D/3)+point if g['family']in (12,15) else 0)
        body=box(D+36,D+28,top)
        z=top
        for i,s in enumerate(seg):
            r=s['d']/2
            z-=s['z']
            body=body.cut(cq.Workplane('XY').circle(r).extrude(s['z']).translate((0,0,z)))
        if g.get('entry'):
            body=body.faces('>Z').edges('%Circle').chamfer(g['entry'])
        if point:
            tip=cq.Solid.makeCone(r,0.,point,cq.Vector(0,0,z),cq.Vector(0,0,-1))
            body=body.cut(tip)
        return body
    if k=='外形':
        body=box(144,100,18)
        if g['notch']:body=body.cut(box(44,36,20).edges('|Z').fillet(g['notch_radius']).translate((55,40,-1)))
        if g['chamfer']:body=body.faces('>Z').edges().chamfer(.2)
        if g['ipw']:body=body.cut(cutter(28,52,8,g['ipw_radius']).translate((-24,19,11)))
        for i,col in enumerate(g['colors']):
            body=body.cut(cq.Workplane('XY').sphere(g['bowl_radius']).translate(((i-1)*40,-20,32)))
        return body
    z,w,l,r=(g[h]for h in ('depth','width','length','radius'))
    cap='腰'in k
    h=z if g['family']==14 else z+6
    if k=='凸台':return box(l+28,w+28,6).union(box(l,w,z).translate((0,0,6)))
    if k in ('台阶','斜壁'):
        x0=w+16
        pts=[(x0-w,6),(x0+1,6),(x0+1,h+1),(x0-w+(z*.2 if k=='斜壁'else 0),h+1)]
        return box(2*x0,l,h).cut(cq.Workplane('XZ').polyline(pts).close().extrude(l,both=True))
    if k=='两壁槽':
        return box(w+32,l,h).cut(box(w,l+2,z+1).translate((0,0,6)))
    if k in ('开放槽','三壁槽'):
        return box(l+24,w+32,h).cut(cutter(w,l+r+2,z+1,r).translate((12+(r+2)/2,0,6)))
    return box(l+28,w+32,h).cut(cutter(w,l,z+2,r,cap).translate((0,0,h-z)))

def make_step(job):
    import cadquery as cq
    name,g=job
    p=Path(name)
    q=solid(g)
    a=q.val()
    if not a.isValid() or len(q.solids().vals())!=1 or a.Volume()<=0:raise ValueError(str(g))
    cq.exporters.export(q,str(p))
    b=cq.importers.importStep(str(p))
    if (not b.val().isValid() or len(b.solids().vals())!=1 or len(b.faces().vals())!=len(q.faces().vals())
        or abs(b.val().Volume()-a.Volume())>max(1.e-5,a.Volume()*1.e-7)):raise ValueError('STEP roundtrip '+name)
    return dict(step=p.name,sha256=digest(p),volume_mm3=round(a.Volume(),7),faces=len(b.faces().vals()))

def generate(folder,old,workers=4):
    from concurrent.futures import ProcessPoolExecutor
    folder.mkdir(parents=True,exist_ok=False)
    items=build_cases(old)
    unique=defaultdict(list)
    for case in items:
        key=geometry_digest(case['geometry'])[:16]
        if key in unique and unique[key][0]['geometry']!=case['geometry']:
            raise ValueError('Conflicting STEP filename '+key)
        unique[key].append(case)
    print('cases',len(items),'distinct',len(unique),flush=True)
    def write():
        (folder/'cases.json').write_text(json.dumps(items,ensure_ascii=False,indent=1),'utf8')
    write()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        work={key:pool.submit(make_step,(str(folder/('XC_'+key+'.step')),group[0]['geometry']))for key,group in unique.items()}
        for key,task in work.items():
            try:info=task.result()
            except Exception as e:print(key,str(e)[:250],flush=True);continue
            for case in unique[key]:case.update(model=info)
    write()
    missing=[c['id']for c in items if not c.get('model')]
    if missing:raise ValueError(missing[:10])
    print('STEP readback OK',sum(int(s['pending'])for c in items for s in c['operations']),flush=True)

if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('Usage: FeatureCoupons.py prior-results new-folder')
    generate(Path(sys.argv[2]),freeze(Path(sys.argv[1])))
