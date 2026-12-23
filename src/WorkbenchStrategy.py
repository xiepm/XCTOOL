"""Per-preview source screening, equivalence proofs and deterministic plan comparison."""
import math
import re
from pathlib import Path

def context(part,state):
    def read(label,attr,group,slot):
        values=state.get(group) or []
        recorded=values[slot].strip() if len(values)>slot else ''
        for name in ('XCWB_'+label,attr):
            try:value=part.GetStringUserAttribute(name,-1).strip()
            except Exception:continue
            if value:return value
        return recorded
    values=dict(material=read('材料','XC_MATERIAL','requirements',0),
                fixture=read('夹具标识','XC_FIXTURE','resources',2))
    note=read('装夹说明','XC_SETUP','resources',3)
    if note:values['fixture']=(values['fixture']+' '+note).strip()
    return {k:v for k,v in values.items() if v}

def material(value):
    if re.search(r'铝|\b(?:AL(?:UMIN[I]?UM)?[- ]?)?(?:6061|6063|7075|5052)\b|\bALUMIN[I]?UM\b',value,re.I):return '铝'
    if re.search(r'钢|\b(?:STEEL|S45C|P20|H13|SUS30[46]|40CR|SKD11)\b',value,re.I):return '钢'
    return ''

def defaults(ctx,standard):
    import WorkbenchMatch as m
    mat=material(ctx.get('material',''))
    fix=m.fixtures(ctx.get('fixture',''))
    if not ctx:return standard
    if ctx.get('material') and not mat:raise ValueError('未识别材料组，请核对加工要求和模板。')
    if ctx.get('fixture') and not fix:raise ValueError('未识别夹具，请填写实际装夹方式或指定匹配的工艺表。')
    if '钢' in ctx.get('material','') and '铝' in ctx.get('material',''):raise ValueError('材料组冲突')
    if mat=='钢':
        choices={
            frozenset():('钢件编程配置2-9','钢件',None),
            frozenset({'虎钳'}):('钢件编程配置2-9','钢件','钢件虎钳-分层'),
            frozenset({'磁台'}):('钢件编程配置-磁台2-9','钢件磁台',None),
            frozenset({'磁台','胶'}):('钢件编程配置-磁台2-9','钢件磁台','钢件外形-磁台AB胶-分层'),
            frozenset({'反面'}):('钢件编程配置2-9','钢件反面',None)}
    elif mat=='铝':
        choices={
            frozenset():('铝件编程配置2-9','铝材','铝件外形加工'),
            frozenset({'虎钳'}):('铝件编程配置2-9','铝材','铝件虎钳-分层'),
            frozenset({'吸盘'}):('铝件编程配置-吸盘2-9','铝材吸盘','外形加工-示范配置-吸盘'),
            frozenset({'吸盘','胶'}):('铝件编程配置-吸盘2-9','铝材吸盘','铝件外形-吸盘AB胶')}
    elif fix=={'吸盘'}:return standard
    else:choices={}
    if frozenset(fix) not in choices:raise ValueError('没有材料和装夹均相符的默认组合，请指定刀库与模板。')
    names=('FBSJ自动钻孔刀库',*choices[frozenset(fix)])
    return tuple((k,'installed::'+n)for k,n in zip(('tool_library','frame','hole','shape'),names)if n)

def expected_material(meta):
    import WorkbenchMatch as m
    if 'V9' in meta['name'] and '吸盘' in meta['name']:return '铝'
    return m.family(meta['name'])

def conflict(meta,ctx):
    import WorkbenchMatch as m
    mat=expected_material(meta)
    fix=m.fixtures(meta['name'])
    actual=m.fixtures(ctx.get('fixture',''))
    if mat and ctx.get('material') and (mat!=material(ctx['material']) or ('钢' in ctx['material'] and '铝' in ctx['material'])):return '材料组不同或未知'
    if fix and ctx.get('fixture') and (not fix<=actual or actual-fix-{'胶'}):return '装夹条件不一致'
    return ''

def fingerprint(lib,t):
    raw=lib.data['records'][t['index']]
    p=t['dimensions_mm']
    fields=t['fields']
    if (t['sourcekind']!='flat' or t['reasons'] or p['R']!=0
        or raw['child_count']['value'] or not (p['D']>0 and p['L']>=p['FL']>0)
        or fields['2B8']['value']<=0):raise ValueError('非独立平底刀或刃部数据不全')
    signature=[f['value'] for f in raw['integers_a']]
    geometry={k:fields[k]['value'] for k in ('1B0','1B8','1D0','268','2B0','2B8','248','250')}
    if not all(math.isfinite(v) for v in geometry.values()):raise ValueError('刀具尺寸无效')
    return dict(codes=signature,geometry=geometry,purpose=t['purpose'],units=t['interpretation_units'])

# Each column encodes one use, index and offset in the three pinned libraries.
def identity(lib,name):
    import WorkbenchCsvFrame as frame,WorkbenchCsvPocket as pk
    if lib==frame.FBSJ6:
        entries={'D10':('rough10',':24:11082'),'E6':('finish6',':39:17946'),'E10':('finish10',':37:17031')}
    elif lib in {pk.TABLES[h] for h in frame.V9}:
        entries={'D10-粗':('rough10',':24:11086'),'D6-精':('finish6',':39:17995'),'D10-精':('finish10',':37:17074')}
    else:raise ValueError('刀库不在已核实的等效范围')
    for key,(use,offset) in entries.items():
        if key==name or use==name:return use,key,lib+offset
    raise ValueError('原刀用途未核实')

def check_pair(proof,source,name):
    a,b=source[:64],proof['target'][:64]
    use,source_name,origin=identity(a,name)
    _,target_name,target=identity(b,use)
    return (a!=b and proof['source']==source==origin and proof['target']==target
            and proof['name']==source_name==name and proof['target_name']==target_name)

class CutterMap:
    def __init__(self,cfg,ref):
        self.cfg=cfg
        self.ref=ref
        self.libs={}
        self.index=None
        self.matches={}
    def library(self,name):
        import WorkbenchCsvTools as ct,WorkbenchXctool as xc
        if name not in self.libs:
            if self.index is None:
                self.index={}
                for r in xc.choices(self.cfg,'tool_library'):
                    self.index.setdefault(r['name'],{})[r['sha256']]=r
            sources=self.index.get(name,{})
            if len(sources)!=1:raise ValueError('声明刀库不唯一或缺失')
            self.libs[name]=ct.Library(next(iter(sources.values())))
        return self.libs[name]
    def bind(self,meta,name,d):
        import WorkbenchCsvFrame as frame
        import WorkbenchCsvPocket as pk
        if (meta['role']!='frame' or meta['sha256'] not in frame.V9|frame.FRAME6
            or self.ref['sha256'] not in {pk.TABLES[h]for h in frame.V9|frame.FRAME6}):
            raise ValueError('此原表需专用刀具核验')
        pair=meta['library'],name
        if pair not in self.matches:
            origin=self.library(meta['library'])
            src=origin.read(name)
            spec=fingerprint(origin,src)
            target=self.library(Path(self.ref['path']).stem)
            if target.ref['sha256']!=self.ref['sha256']:raise ValueError('目标库身份不符')
            use,_,source_id=identity(pk.TABLES[meta['sha256']],name)
            _,target_name,target_id=identity(self.ref['sha256'],use)
            t=target.read(target_name)
            if src['selected_id']!=source_id or t['selected_id']!=target_id:raise ValueError('刀具索引或偏移不符')
            if fingerprint(target,t)!=spec:raise ValueError('刀型、刀刃参数或用途不同')
            self.matches[pair]=dict(source=src['selected_id'],target=t['selected_id'],name=name,target_name=target_name,
                                    donor=meta['library'],spec=spec,dimensions=t['dimensions_mm'])
        proof=self.matches[pair]
        dim=proof['dimensions']
        if not 0<d['depth_mm']<=dim['FL'] or any(dim['D']>=d[k] for k in ('opening_mm','width_mm') if k in d):
            raise ValueError('刃长或开口宽度不满足')
        return proof

def metrics(candidate,meta,ctx,previous=None):
    """Transparent proxies. Inherited NX parameters remain unknown, never assumed zero."""
    import WorkbenchMatch as m
    s=candidate['stages']
    d=candidate['dimensions']
    names=[v.get('equivalent',{}).get('target_name',v['tool']) for v in s]
    changes=sum(a!=b for a,b in zip(names,names[1:]))+int(bool(previous and previous!=names[0]))
    cuts=0
    finish=False
    stock={}
    for op in s:
        p=op.get('parameter_source',{})
        try:step=float(p.get('depth_per_cut',''))
        except (ValueError,TypeError):step=0
        cuts+=math.ceil(d['depth_mm']/step) if step>0 and d.get('depth_mm') else 1
        if '精' in op['title']:finish=True
        for key in ('side_stock','floor_stock'):
            try:value=float(p[key])
            except (ValueError,TypeError,KeyError):continue
            stock[key]=value if math.isfinite(value) and value>=0 else None
    remain=max(stock.values()) if len(stock)==2 and None not in stock.values() else None
    fit=int(bool(ctx.get('material') and material(ctx['material'])==expected_material(meta) and expected_material(meta)))
    setup=len(m.fixtures(meta['name']) & m.fixtures(ctx.get('fixture','')))
    return dict(material_fit=fit,fixture_fit=setup,finish=finish,final_allowance_mm=remain,
                min_passes=cuts,changes=changes,transfers=sum('equivalent' in op for op in s))

def choose(options,ctx,previous=None):
    # Preserve explicit table priority. Rank only whole programs, never mix their rows.
    ranked=[]
    for item,meta,ready,reason in options:
        m=metrics(item,meta,ctx,previous)
        rest=m['final_allowance_mm']
        key=(not ready,item['level']=='P3',-m['material_fit'],-m['fixture_fit'],not m['finish'],
             rest is None,rest or 0,m['changes'],m['min_passes'],m['transfers'],meta['name'],item['source']['line'])
        note=dict(table=meta['name'],sha256=meta['sha256'],block=item['name'],line=item['source']['line'],
                  level=item['level'],tools=[s['tool']for s in item['stages']],lines=[s['line']for s in item['stages']],
                  equivalents=[s['equivalent']for s in item['stages']if 'equivalent'in s],
                  score=m,eligible=ready,reason=reason)
        ranked.append((key,item,note))
    ranked.sort(key=lambda r:r[0])
    chosen=next((v for _,v,n in ranked if n['eligible'] or v['level']!='P3'),None)
    for _,v,note in ranked:note['selected']=v is chosen
    return chosen,[n for _,v,n in ranked]

def report(lookup):
    for r in lookup.get('items',[]):
        plans=r.get('ranked_plans',[])
        if len(plans)<2 and not any(n['score']['transfers'] for n in plans):continue
        for n in plans:
            v=n['score']
            yield ('选用' if n['selected'] else '候选' if n['eligible'] else '待核')+' · '+r['label'],(
                '%s / %s L%d · %d 步 · 换刀 %d · 等效 %d · %s'%(n['table'],n['block'],n['line'],
                len(n['lines']),v['changes'],v['transfers'],n['reason']))

def rear(state):
    return state.get('xc_selection',{}).get('hole',{}).get('name')=='钢件反面'

def optimize_chains(rows,faces):
    """Reorder only disjoint vertical, flat-bottom chains with a fixed entry and exit."""
    import itertools
    from WorkbenchCsvFrame import V9,FRAME6
    if not 4<=len(rows)<=8 or len({r['level'] for r in rows})!=1:return rows
    rectangles=[]
    for r in rows:
        if (r['source']['sha256'] not in V9|FRAME6 or r.get('thread_data')
                or r['kind'] not in ('rounded_rectangular_pocket','capsule_slot')
                or len(r['dimensions'].get('seed_face_tags',[]))!=1 or not r['face_tags']
                or r['dimensions'].get('access_axis',[0,0,1])!=[0,0,1]
                or any(op.get('process_type')not in ('301','503') or not op.get('unique_tool')for op in r['stages'])):
            return rows
        seed=faces[r['dimensions']['seed_face_tags'][0]]
        if seed['uf_type']!=22 or seed['normal'][2]<.99999:return rows
        group=[faces[k]['bounds']for k in r['face_tags']]
        rectangles.append([min(b[i]for b in group)for i in (0,1)]+[max(b[i]for b in group)for i in (3,4)])
    for a,b in itertools.combinations(rectangles,2):
        if not any(a[k+2]+1.e-5<b[k] or b[k+2]+1.e-5<a[k]for k in (0,1)):return rows
    xy=[((a+c)/2,(b+d)/2)for a,b,c,d in rectangles]
    tools=[[op.get('equivalent',{}).get('target_name',op['tool'])for op in r['stages']]for r in rows]
    def score(indices):
        pairs=list(zip(indices,indices[1:]))
        return (sum(tools[a][-1]!=tools[b][0]for a,b in pairs),
                round(sum(math.dist(xy[a],xy[b])for a,b in pairs),6))
    order=tuple(range(len(rows)))
    initial=score(order)
    best=order
    for middle in itertools.permutations(order[1:-1]):
        candidate=(order[0],*middle,order[-1])
        cost=score(candidate)
        if cost[1]<=initial[1] and cost<score(best):best=candidate
    return [rows[i] for i in best]

def html(lookup):
    from html import escape
    rows=[]
    for r in lookup.get('items',[]):
        for v in r.get('ranked_plans',[]):
            s=v['score']
            target={e['name']:e['target_name'] for e in v['equivalents']}
            tools=' → '.join(t if t not in target else t+'（等效 '+target[t]+'）' for t in v['tools'])
            status='选用' if v['selected'] else '候选' if v['eligible'] else '待核'
            stock=s['final_allowance_mm']
            text=[r['label']+' · '+str(r['feature_id']),status,v['table']+' / '+v['block']+' L'+str(v['line']),
                  tools,'有' if s['finish'] else '未标注','继承或未知' if stock is None else '%g'%stock,
                  str(s['min_passes']),str(s['changes']),v['reason']]
            rows.append('<tr>'+''.join('<td>'+escape(k)+'</td>'for k in text)+'</tr>')
    if not rows:return ''
    return ('<section><b>特征与工艺方案</b><p>先核对材料、装夹、尺寸及刀具。保留合格的指定表。'
            '表中换刀按预览顺序估算，层数为下限。精加工标识与末道余量用于排序，精度和残料需另行核验。</p>'
            '<div style="overflow:auto"><table><tr><th>特征</th><th>状态</th><th>来源</th><th>刀具</th>'
            '<th>精加工</th><th>余量 mm</th><th>最少层次</th><th>换刀</th><th>核对结果</th></tr>'
            +''.join(rows)+'</table></div></section>')
