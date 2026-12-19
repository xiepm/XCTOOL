"""Check named CSV tools in the confirmed file. No stock, reach or cutting approval."""
from collections import Counter

import WorkbenchCsvTools as ct
import WorkbenchHolders as holders
import xc_auto_tools as mills
import xc_hole_tools as holes

# Scope of the recovered tables. A positive match is only a record and family check.
HOLE={
    '11':('spot','chamfer','drill'), '12':('drill',), '13':('flat','bull_nose'),
    '14':('ream',), '15':('tap',), '16':('thread_mill',),
    '17':('chamfer','tip','spot'), '18':('chamfer','tip'), '19':('bore',)}
MILL=('flat','bull_nose','ball')
def families(role,process):
    if role=='hole':
        if process in HOLE:return HOLE[process]
        if process in ('20','21','22','23','26','29','30'):return MILL
    if role=='frame':
        if process=='501':return ('chamfer','tip')
        if process in ('201','202','203','205','301','302','303','503'):return MILL
    if role=='shape':
        if process=='603':return ('chamfer','tip')
        if process=='605':return ('ball','bull_nose')
        if process in ('101','103','105','106','108','601','602'):return MILL
    return ()

class Index:
    """Resolve each distinct name once against one file. Never mix catalogue versions."""
    def __init__(self,ref):
        self.lib=ct.Library(ref)
        self.cache={}
        self.results={}

    def resolve(self,name):
        if name not in self.cache:
            self.cache[name]=self.lib._read(self.lib.named[name][0],browse=True)
        return self.cache[name]

    def check(self,role,f):
        key=(role,f['process_type'],f['tool_name'])
        if key not in self.results:self.results[key]=self._check(*key)
        return self.results[key]

    def _check(self,role,process,name):
        if name.startswith('{自动'):return ('auto','按特征选刀')
        records=self.lib.named.get(name,())
        if not records:
            aliases=[k for k in self.lib.named if k.casefold()==name.casefold()]
            if len(aliases)==1 and len(self.lib.named[aliases[0]])==1:
                return ('case','仅大小写相近 '+aliases[0]+'，未代用')
            return ('missing','当前库缺刀')
        if len(records)!=1:
            ids=' / '.join('#%d'%(r['index']+1) for r in records[:3])
            return ('duplicate','同名记录不唯一 '+ids)
        try:t=self.resolve(name)
        except (ValueError,TypeError,KeyError,IndexError) as ex:return ('invalid','原库数据待核对 '+str(ex)[:58])
        kind=holders.cutter_type(t)
        allowed=families(role,process)
        if not allowed:return ('unknown','尚未验证此工序的刀型')
        if kind not in allowed:
            return ('family','需要'+'/'.join(holders.LABELS[k] for k in allowed)+'，原库为'+holders.LABELS.get(kind,'未知'))
        if kind=='tap' and set(t['reasons'])<=set(('TAP_NOMINAL_DIAMETER_NOT_ESTABLISHED','MISSING_THREAD_PITCH')):
            return ('intent','丝锥需指定螺纹参数')
        if t['reasons']:return ('invalid','原刀具几何待核对')
        if kind=='thread_mill':return ('intent','螺纹铣刀需核对牙型和螺距')
        if kind=='drill':
            try:holes.check_drill_label(t['name'],t['dimensions_mm']['D'])
            except ValueError:return ('invalid','钻头刀名与库内直径冲突')
            spot=holes.spot_designation(name)
            if process=='11':
                if not (spot and t['codes']==[0,2,0] and t['fields']['230']['value']==90.):
                    return ('role','原表点孔刀用途未确认')
            elif spot:return ('role','点孔刀不能用于普通深钻')
        if kind=='flat':
            category=records[0]['category_text']['value']
            reason=mills.side_mill_issue(name,t['dimensions_mm']['D'],category)
            if reason:
                # The hole demo explicitly requests PD16 / PD25 in cylinder milling.
                # Other operations must not inherit this named exception.
                if (role=='hole' and process=='13' and name in ('PD16','PD25')
                    and reason=='FACE_CUTTER_ONLY' and category=='1面刀' and
                    t['dimensions_mm']['D']==float(name[2:])):
                    return ('named','原表指名面刀，仍需核对下刀空间')
                return ('role','专用刀或刀名与用途不符')
        return ('named','刀名与刀型相符')

    def counts(self,role,rows):
        return Counter(self.check(role,r['fields'])[0]for r in rows)


def selected_summary(c,state):
    """Short UI receipt for the current three templates. Keep the original selection on failure."""
    import WorkbenchXctool as xc
    import WorkbenchMatch as mt
    import WorkbenchCsv as binding
    errors=(ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError)
    try:
        ref=xc.selected_item(c,state,'tool_library')
        index=Index(ref)
    except errors as ex:return ['无法核对刀库 '+str(ex)[:70]]
    lines=['按当前刀库核对原表。仅检查刀名、刀型和用途，刀长及加工条件另验。']
    for role in ('shape','frame','hole'):
        label=xc.ROLES[role]
        try:
            table_ref=xc.selected_item(c,state,role)
            table=mt.source_table(role,table_ref)
            rows=list(binding.validate_rows(table_ref,table,mt.checked(table_ref)).values())
            counts=index.counts(role,rows)
            invalid=len(rows)-sum(counts[key]for key in ('named','auto','intent'))
            lines.append('%s · %s · 指名相符 %d/%d · 自动 %d · 螺纹待核 %d · 其他待核 %d'%(
                label,table_ref['name'],counts['named'],len(rows),counts['auto'],counts['intent'],invalid))
            if invalid:
                samples=[]
                for r in rows:
                    status,note=index.check(role,r['fields'])
                    if status not in ('named','auto','intent'):
                        msg=r['fields']['tool_name']+' '+note
                        if msg not in samples:samples.append(msg)
                    if len(samples)==2:break
                lines.append(label+'待核示例 · '+' / '.join(samples))
        except errors as ex:lines.append(label+'未核对 · '+str(ex)[:70])
    try:
        if xc.selected_item(c,state,'tool_library')!=ref:return ['核对期间刀库已变化，请重新选择']
    except errors as ex:return ['刀库未核对 · '+str(ex)[:70]]
    return lines
