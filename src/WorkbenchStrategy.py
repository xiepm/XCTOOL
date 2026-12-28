"""Per-preview source screening, equivalence proofs and deterministic plan comparison."""
from contextvars import ContextVar
from contextlib import contextmanager
from copy import deepcopy
import hashlib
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
    if 'xc_machine' in state:
        import WorkbenchMachine as machine
        values.update(machine=state['xc_machine'],allow_flip=state.get('xc_allow_flip',False))
        machine.settings(values)
    note=read('装夹说明','XC_SETUP','resources',3)
    if note:values['fixture']=(values['fixture']+' '+note).strip()
    return {k:v for k,v in values.items() if v or k=='allow_flip'}

def material(value):
    if re.search(r'铝|\b(?:AL(?:UMIN[I]?UM)?[- ]?)?(?:6061|6063|7075|5052)\b|\bALUMIN[I]?UM\b',value,re.I):return '铝'
    if re.search(r'钢|\b(?:STEEL|S45C|P20|H13|SUS30[46]|40CR|SKD11)\b',value,re.I):return '钢'
    return ''

def defaults(ctx,standard):
    import WorkbenchMatch as m
    mat=material(ctx.get('material',''))
    fix=m.fixtures(ctx.get('fixture',''))
    if not ctx.get('fixture') and not ctx.get('material'):return standard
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

def _positive(value):
    return type(value) in (float,int) and 0<value<1.e100 and math.isfinite(value)


def _clearance(dim,d):
    if (not _positive(d.get('depth_mm')) or d['depth_mm']>dim['FL']
            or any(not _positive(d[k]) or dim['D']>=d[k] for k in ('opening_mm','width_mm') if k in d)):
        raise ValueError('刃长或开口宽度不满足')


def _same_source(selected,ref):
    return (Path(selected['path']).resolve()==Path(ref['path']).resolve()
            and selected['sha256']==ref['sha256']
            and all(selected[k]==ref[k] for k in ('name','origin','selection_key','record_count','version')
                    if k in selected))


def fingerprint(lib,t):
    raw=lib.data['records'][t['index']]
    p=t['dimensions_mm']
    fields=t['fields']
    if (t['sourcekind']!='flat' or t['reasons'] or p['R']!=0
        or raw['child_count']['value'] or not all(_positive(p[k]) for k in ('D','L','FL'))
        or p['L']<p['FL'] or not _positive(fields['2B8']['value'])):
        raise ValueError('非独立平底刀或刃部数据不全')
    signature=[f['value'] for f in raw['integers_a']]
    geometry={k:fields[k]['value'] for k in ('1B0','1B8','1D0','268','2B0','2B8','248','250')}
    if not all(math.isfinite(v) for v in geometry.values()):raise ValueError('刀具尺寸无效')
    return dict(codes=signature,geometry=geometry,purpose=t['purpose'],units=t['interpretation_units'])

def _role(lib,t):
    """Only the two documented FBSJ layouts share these position-coded rough/finish aliases."""
    import WorkbenchCsvFrame as frame,WorkbenchCsvPocket as pk
    h=lib.ref['sha256']
    i=t['index']
    if h==frame.FBSJ6 or h in {pk.TABLES[k] for k in frame.V9}:
        d='%g'%t['dimensions_mm']['D']
        if t.get('sourcekind')=='flat' and 21<=i<=43:
            rough=i<34
            expected=(('D' if rough else 'E')+d if h==frame.FBSJ6 else 'D'+d+('-粗' if rough else '-精'))
            if t['name']==expected:return ('FBSJ',i,rough,d)
    return ('literal',t['name'])

def catalog_key(lib,t):
    """Canonical cutter plus cutting-data identity. T/H/D registers are reassigned and read back by NX."""
    import json
    rec=lib.data['records'][t['index']]
    dim=t['dimensions_mm']
    if t.get('reasons') or t.get('interpretation_units')!='mm':raise ValueError('原刀字段不完整')
    if (not all(_positive(dim[k]) for k in ('D','L','FL')) or dim['L']<dim['FL']
            or not _positive(rec['fields_by_memory_offset']['2B8']['value'])):
        raise ValueError('刀径、刃数或刃长无效')
    if len(lib.named[t['name']])!=1:raise ValueError('刀具名称不唯一')
    if any(rec.get(k,{}).get('count',{}).get('value') for k in ('auxiliary_a','auxiliary_b')):
        raise ValueError('附加参数待核')
    children=[(s['code']['value'],s['label']['value'],s['numeric_raw_hex']) for s in rec['children']]
    if len(children)!=rec['child_count']['value']:raise ValueError('子工艺缺失')
    spec=dict(role=_role(lib,t),family=t.get('family'),kind=t.get('sourcekind'),purpose=t.get('purpose'),
              dims=dim,codes=[e['value'] for e in rec['integers_a']],
              text=[e['value']for e in rec.get('strings_a',[]) + rec.get('strings_b',[])],
              category=rec.get('category_text',{}).get('value'),params=children,
              fields={k:v['value'] for k,v in rec['fields_by_memory_offset'].items()})
    return hashlib.sha256(json.dumps(spec,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

class Equivalents:
    """Catalog lookup only. Cutting eligibility additionally requires a bound stage, region and assembly."""
    def __init__(self,lib):
        self.lib=lib
        self.keys={}
        self.errors={}
        self.ids={}
        for rec in lib.data['records']:
            key='%s:%d:%d'%(lib.ref['sha256'],rec['index'],rec['offset'])
            try:
                t=lib._read(rec,browse=True)
                signature=catalog_key(lib,t)
            except (ValueError,TypeError,KeyError,IndexError) as exc:
                self.errors[key]=str(exc)
                continue
            self.keys[key]=signature
            self.ids.setdefault(signature,[]).append(key)

    def resolve(self,source,key):
        if self.lib.ref['sha256']==source.lib.ref['sha256']:raise ValueError('相同刀库')
        if key not in source.keys:raise ValueError(source.errors.get(key,'无此原刀'))
        targets=self.ids.get(source.keys[key],[])
        if len(targets)!=1:raise ValueError('多个候选' if targets else '无相同刀型、用途及参数')
        return targets[0]

def prove(origin,target,name,donor):
    src=origin.lib.read(name)
    selected=target.resolve(origin,src['selected_id'])
    t=target.lib.read_source(selected)
    sig=catalog_key(origin.lib,src)
    if sig!=catalog_key(target.lib,t):raise ValueError('源刀与目标刀不等效')
    return dict(source=src['selected_id'],target=t['selected_id'],name=name,target_name=t['name'],
                donor=donor,spec=sig,dimensions=dict(t['dimensions_mm']))

def check_pair(proof,source,name,*,target=None):
    import WorkbenchXctool as xc,xc_part_process_config as cfg
    try:
        if (proof.get('source')!=source or proof.get('name')!=name
                or not all(type(v) in (int,float) for v in proof['dimensions'].values())):return False
        if target is None:
            # Historical receipts bind file content only. Never infer a physical
            # source from such a receipt; the physical path supplies its own ref.
            target=next(r for r in xc.choices(cfg,'tool_library')
                        if r['sha256']==proof['target'].split(':')[0])
        mapping=CutterMap(cfg,target)
        return proof==mapping.transfer(proof['donor'],name,source.split(':')[0])
    except (KeyError,OSError,TypeError,ValueError,IndexError,AttributeError,StopIteration):
        return False

class CutterMap:
    def __init__(self,cfg,ref):
        self.cfg=cfg
        self.ref=dict(ref)
        self.libs={}
        self.index=None
        self.matches={}
    def library(self,name,digest=None,*,selected=None):
        import WorkbenchCsvTools as ct,WorkbenchXctool as xc
        if self.index is None:
            self.index={}
            for r in xc.choices(self.cfg,'tool_library'):
                self.index.setdefault(r['name'],{}).setdefault(r['sha256'],[]).append(r)
        sources=self.index.get(name,{})
        if digest is None:
            if len(sources)!=1:raise ValueError('声明刀库不唯一或缺失')
            digest=next(iter(sources))
        if digest not in sources:raise ValueError('声明刀库哈希不符')
        refs=sources[digest]
        if selected is not None:
            refs=[r for r in refs if _same_source(selected,r)]
            if len(refs)!=1:raise ValueError('所选刀库路径、来源或版本不符')
        ref=refs[0]
        path=Path(ref['path'])
        if path not in self.libs:self.libs[path]=Equivalents(ct.Library(ref))
        elif hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('刀库内容已变化')
        return self.libs[path]
    def target(self):
        return self.library(Path(self.ref['path']).stem,self.ref['sha256'],selected=self.ref)
    def _pair(self,donor,name,digest):
        target=self.target()
        origin=self.library(donor,digest)
        key=(origin.lib.path,name,target.lib.path)
        if key not in self.matches:
            self.matches[key]=prove(origin,target,name,donor)
        return deepcopy(self.matches[key]),origin,target
    def transfer(self,donor,name,digest=None):
        return self._pair(donor,name,digest)[0]
    def bind(self,meta,name,d):
        import WorkbenchCsvPocket as pk
        import WorkbenchCsvFrame as frame
        if meta['role']!='frame' or meta['sha256'] not in frame.V9|frame.FRAME6:
            raise ValueError('此原表需专用刀具核验')
        proof,origin,target=self._pair(meta['library'],name,pk.TABLES[meta['sha256']])
        # Native frame stage builder consumes only verified independent flat mills.
        for key,lib in (('source',origin.lib),('target',target.lib)):
            fingerprint(lib,lib.read_source(proof[key]))
        _clearance(proof['dimensions'],d)
        return proof


# WorkbenchMatch calls choose() both during the initial search and when a
# deferred whole-pocket chain becomes available. Keep the same evidence for
# both calls, outside the serializable process_lookup and the simulation path.
_physical_search=ContextVar('xc_physical_search',default=None)
_physical_execution=ContextVar('xc_physical_execution',default=None)


def execution_selection(explicit=None):
    active=_physical_execution.get()
    if active is not None and explicit is not None and active is not explicit:
        raise ValueError('生成期间不能切换实刀证据')
    return active if active is not None else explicit


class RealSelection:
    """Screen full CSV alternatives and recheck the final result before use.

    operations maps (feature_id, CSV sha256, original line) to RealToolFit.
    Each fit carries the same complete mounted-tool audit. No result can
    authorize NC, other tool families or an unverified fallback recipe.
    """
    def __init__(self,cfg,ref,operations):
        self.mapping=CutterMap(cfg,ref)
        self.operations=operations
        self.tables={}
        self._frozen=None
        self._schedule=None
        self._tools=()

    def _table(self,source):
        import WorkbenchCsv as csv,WorkbenchMatch as match,WorkbenchCsvPocket as pk
        digest=source['sha256']
        if digest not in pk.TABLES:raise ValueError('此工艺表的实物逐刀核对待完成')
        path=Path(source['path'])
        raw=match.checked(source)
        if digest not in self.tables:
            import WorkbenchXctool as xc
            if not any(_same_source(source,r) for r in xc.choices(self.mapping.cfg,'frame')):
                raise ValueError('工艺表来源不符')
            table=match.source_table('frame',source)
            meta=dict(role='frame',name=path.stem,path=str(path),sha256=digest,
                      library=table['bound_tool_library']['raw'])
            self.tables[digest]=meta,csv.validate_rows(meta,table,raw)
        meta,rows=self.tables[digest]
        if Path(meta['path']).resolve()!=path.resolve():raise ValueError('原工艺表路径不符')
        return meta,rows

    def program(self,item,ctx):
        import WorkbenchCsv as csv,WorkbenchCsvPocket as pk,WorkbenchCsvFrame as frame
        from WorkbenchToolFit import Index,RealToolFit,stage_tools
        if item['state']!='csv' or not item['stages'] or item['level'] not in ('P1','P2','P3'):
            raise ValueError('未找到完整的实刀工序，禁止使用候选包络刀')
        source=item['source']
        meta,rows=self._table(source)
        digest=source['sha256']
        if (not ctx.get('material') or conflict(meta,ctx)
                or [s['line'] for s in item['stages']]!=[n for n,r in rows.items()
                    if r['source'].get('block_line')==source['line']]):
            raise ValueError('工件材料、装夹或原表工序序列不符')
        d=item['dimensions']
        if not _positive(d.get('depth_mm')):raise ValueError('切深待核')
        target=Index.from_catalog(self.mapping.target())
        transfer=digest in frame.FRAME6|frame.V9 and meta['library']!=target.lib.ref['name']
        if item.get('transfer_required',False) is not transfer:raise ValueError('跨库标记不符')
        donor=None
        if transfer:
            donor=Index.from_catalog(self.mapping.library(meta['library'],pk.TABLES[digest]))
        elif (pk.TABLES[digest]!=target.lib.ref['sha256'] or
              (meta['library']!=target.lib.ref['name'] and not pk.selected_main(target.lib.ref,digest))):
            raise ValueError('原表声明刀库与实际绑定不符')
        native=csv.native_map()
        results=[]
        for stage in item['stages']:
            line=stage['line']
            row=rows[line]
            f=row['fields']
            key=csv.native_key(row)
            if (type(line) is not int or stage['csv_sha256']!=digest or stage['row_sha256']!=row['source']['row_sha256']
                    or stage['parameter_source']!=f or stage['tool']!=f['tool_name']
                    or stage['process_type']!=f['process_type'] or (stage['template'],stage['subtype'])!=key
                    or stage['unique_tool'] is not True or stage['nx_subtype'] is not True
                    or stage['nx_builder']!=native[key]['builder']
                    or stage['native_sha256']!=native[key]['sha256']):
                raise ValueError('原表行、刀具或模板不符 '+str(line))
            fit=self.operations.get((item['feature_id'],digest,line))
            if not isinstance(fit,RealToolFit) or fit.tool_audit is None:
                raise ValueError('缺少本工序的实刀、工况或刀号回读 '+str(line))
            proof=stage.get('equivalent')
            if (transfer and proof!=self.mapping.bind(meta,stage['tool'],d)) or (not transfer and proof is not None):
                raise ValueError('跨库证据缺失或与原表不符 '+str(line))
            tool=target.lib.read(proof['target_name'] if transfer else stage['tool'])
            uid=tool['selected_id']
            if not transfer:_clearance(tool['dimensions_mm'],d)
            op=fit.operation
            if (op.get('tool_id')!=uid or op.get('depth')!=d['depth_mm']
                    or op.get('material','').strip().upper()!=ctx['material'].strip().upper()
                    or (not transfer and digest not in frame.FRAME6|frame.V9 and uid!=pk.uid(stage))):
                raise ValueError('目标刀具、材料或加工深度不符 '+str(line))
            if (float(f['stepover'])!=-1. or float(f['bottom_offset']) not in (0.,-200.)):
                raise ValueError('原表步距或底部偏移需专项核对 '+str(line))
            status,note=target.check('frame',f,real_fit=fit,donor=donor,equivalent=proof)
            if status!='named':raise ValueError('第 %d 行 %s'%(line,note))
            results.append((uid,fit))
        stage_tools([item],self.operations)
        return results

    @staticmethod
    def _consistent(results):
        if not results:raise ValueError('没有已核对的实刀工序')
        audit=results[0][1].tool_audit
        owners={}
        mounts={}
        stock=set()
        limits=set()
        for uid,fit in results:
            physical=fit.machine['tools'][uid]
            asset=physical['asset_id']
            identity=(physical,fit.assemblies[uid])
            stock.add(tuple(fit.operation.get(k) for k in ('hardness_hb','hardness_hrc','heat_treatment')))
            limits.add(tuple(fit.machine.get(k) for k in ('rpm_max','feed_max')))
            if (fit.tool_audit!=audit or owners.setdefault(asset,uid)!=uid
                    or mounts.setdefault(uid,identity)!=identity):
                raise ValueError('跨工序实物、装配或刀号回读不一致')
        if len(stock)>1 or len(limits)>1:raise ValueError('跨工序硬度、热处理或机床上限不一致')

    def _library(self,ref):
        if not _same_source(ref,self.mapping.target().lib.ref):
            raise ValueError('实刀核对与所选刀库不一致')

    def _stage_evidence(self,rows):
        """Preserve each full row and fit across geometric reordering, including optional audit fields."""
        result={}
        from WorkbenchToolFit import RealToolFit
        for item in rows:
            for stage in item['stages']:
                key=item['feature_id'],stage['csv_sha256'],stage['line']
                fit=self.operations.get(key)
                if key in result or not isinstance(fit,RealToolFit):
                    raise ValueError('实刀排程有重复行或缺失逐道实物证据')
                result[key]=(stage,vars(fit))
        return result

    def verify(self,lookup):
        """Re-read source bytes and all evidence after ranking and before execution."""
        import WorkbenchCsvFrame as frame
        self._library(lookup['tool_library'])
        if lookup['units']!='mm':raise ValueError('需要公制工序')
        rows=[item for item in lookup['items'] if item['state']!='reference' or item['stages']]
        if not rows or list(map(id,frame.selection(lookup)))!=list(map(id,rows)):
            reasons=[p['reason'] for r in rows for p in r.get('ranked_plans',[]) if not p['eligible']]
            raise ValueError('无完整实刀方案，禁止回退到试算工序 '+' / '.join(reasons[:3]))
        results=[pair for item in rows for pair in self.program(item,lookup['context'])]
        self._consistent(results)
        snapshot=dict(context=lookup['context'],
                      regions=[(r['feature_id'],r['source'],r['dimensions'],r['face_tags']) for r in rows],
                      evidence=self._stage_evidence(rows))
        if self._frozen is not None and self._frozen!=snapshot:raise ValueError('实刀或工况已变化，请重新匹配')
        self._frozen=deepcopy(snapshot)

    def search(self,plan,bound,context):
        import WorkbenchMatch as match
        if _physical_search.get() is not None or execution_selection() is not None:
            raise ValueError('不能在实刀选刀中更换检查条件')
        if plan.get('workbench_binding',{}).get('resources',bound)!=bound:
            raise ValueError('实刀核对与工件绑定资源不一致')
        self._library(bound['tool_library'])
        token=_physical_search.set(self)
        try:
            lookup=match.search(self.mapping.cfg,plan,bound,context)
            self.verify(lookup)
            return lookup
        finally:
            _physical_search.reset(token)

    @staticmethod
    def _order(rows):
        return [(r['feature_id'],r['source']['sha256'],r['source']['line'],tuple(r['face_tags']),
                 tuple((s['line'],s['row_sha256'],s.get('equivalent',{}).get('target',s['tool']))
                       for s in r['stages'])) for r in rows]

    @property
    def tool_schedule(self):
        """Validated per-operation evidence, never passed in place of a native readback."""
        return self._tools

    def verify_readbacks(self,plan,records):
        """Replay a complete, ordered set of operation and cutter readbacks for one session."""
        from WorkbenchToolFit import verify_stage_readbacks
        self.verify_plan(plan)
        verify_stage_readbacks(self.tool_schedule,records)

    def _unique_alternate(self,item,analysis):
        """Source order alone cannot disambiguate a physical alternate for a rounded floor."""
        if item['level']!='P3' or item['kind'] not in ('rounded_rectangular_pocket','capsule_slot'):return
        import WorkbenchMatch as match,xc_template_match as templates
        source=item['source']
        table=match.source_table('frame',source)
        feature=dict(item['dimensions'],id=item['feature_id'],kind=item['kind'])
        result=templates._frame_match(analysis,feature,table)
        chosen=[b for b in result['blocks'] if b['source']['line']==source['line']]
        if (len(chosen)!=1 or result['status']!='matched' or result['selected_block_id']!=chosen[0]['id']):
            raise ValueError('备选原表与当前框槽识别结果不符')
        # Strict catalogs already reject overlapping or unknown matches.
        # The V6 source-order policy can still report a match in that case.
        if table.get('source_version')!=6:return
        if not result.get('face_matches'):raise ValueError('备选原表缺少逐面证据')
        for face in result['face_matches']:
            tier=[v for v in face['evaluations'] if v['conditional']==chosen[0]['conditional']
                  and v['status']!='no_match']
            if len(tier)!=1 or tier[0]['status']!='match' or tier[0]['block_id']!=chosen[0]['id']:
                raise ValueError('备选原表存在多个适用块或未决条件，实刀用途待核')

    def verify_plan(self,plan,*,preview=False):
        """Freeze the actual optimized order separately from the CSV lookup order."""
        import WorkbenchCsvFrame as frame
        from WorkbenchToolFit import stage_tools
        if self._frozen is None or (not preview and self._schedule is None):
            raise ValueError('尚无已核对的实刀预览')
        q=plan['process_lookup']
        self._library(plan['workbench_binding']['resources']['tool_library'])
        self.verify(q)
        ordered=frame.ordered(plan)
        selected=frame.selection(q)
        if (not ordered or sorted(map(id,ordered))!=sorted(map(id,selected))
                or len({r['feature_id'] for r in ordered})!=len(ordered)):
            raise ValueError('实刀排程缺行、重复或更换了工序')
        current=self._order(ordered)
        for item in ordered:self._unique_alternate(item,plan['analysis'])
        tools=stage_tools(ordered,self.operations)
        if self._schedule is not None and (self._schedule!=current or self._tools!=tools):
            raise ValueError('实刀排程已变化，请重新匹配')
        self._schedule=current
        self._tools=tools

    @contextmanager
    def execution(self,plan):
        if _physical_execution.get() is not None:raise ValueError('已有实刀生成任务')
        self.verify_plan(plan)
        token=_physical_execution.set(self)
        try:
            yield
        finally:
            _physical_execution.reset(token)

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
    screening=_physical_search.get() or execution_selection()
    for item,meta,ready,reason in options:
        if ready and screening is not None:
            try:
                results=screening.program(item,ctx)
                screening._consistent(results)
                reason='实刀候选待原生验证 · '+' / '.join(fit.references(uid) for uid,fit in results)
            except (KeyError,OSError,TypeError,ValueError,IndexError,AttributeError,OverflowError) as exc:
                ready=False
                reason='实刀待核 · '+str(exc)[:140]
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
    chosen=next((v for _,v,n in ranked if n['eligible'] or (screening is None and v['level']!='P3')),None)
    for _,v,note in ranked:note['selected']=v is chosen
    return chosen,[n for _,v,n in ranked]

def _table_title(plan):
    import WorkbenchLabels as labels
    return labels.resource(plan['table'], plan.get('sha256'))


def report(lookup):
    for r in lookup.get('items',[]):
        plans=r.get('ranked_plans',[])
        if len(plans)<2 and not any(n['score']['transfers'] for n in plans):continue
        for n in plans:
            v=n['score']
            yield ('选用' if n['selected'] else '候选' if n['eligible'] else '待核')+' · '+r['label'],(
                '%s / %s L%d · %d 步 · 换刀 %d · 等效 %d · %s'%(_table_title(n),n['block'],n['line'],
                len(n['lines']),v['changes'],v['transfers'],n['reason']))

def rear(state):
    return state.get('xc_selection',{}).get('hole',{}).get('name')=='钢件反面'

def optimize_chains(rows,faces):
    """Reorder only disjoint vertical, flat-bottom chains with a fixed entry and exit."""
    ordered=_optimize_chains(rows,faces)
    review=execution_selection()
    if review is not None:
        if (review._order(ordered)!=review._schedule
                or review._stage_evidence(ordered)!=review._frozen['evidence']):
            raise ValueError('生成时的原表排程与实刀预览不一致')
    return ordered


def _optimize_chains(rows,faces):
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
            text=[r['label']+' · '+str(r['feature_id']),status,_table_title(v)+' / '+v['block']+' L'+str(v['line']),
                  tools,'有' if s['finish'] else '未标注','继承或未知' if stock is None else '%g'%stock,
                  str(s['min_passes']),str(s['changes']),v['reason']]
            rows.append('<tr>'+''.join('<td>'+escape(k)+'</td>'for k in text)+'</tr>')
    if not rows:return ''
    return ('<section><b>特征与工艺方案</b><p>先核对材料、装夹、尺寸及刀具。保留合格的指定表。'
            '表中换刀按预览顺序估算，层数为下限。精加工标识与末道余量用于排序，精度和残料需另行核验。</p>'
            '<div style="overflow:auto"><table><tr><th>特征</th><th>状态</th><th>来源</th><th>刀具</th>'
            '<th>精加工</th><th>余量 mm</th><th>最少层次</th><th>换刀</th><th>核对结果</th></tr>'
            +''.join(rows)+'</table></div></section>')
