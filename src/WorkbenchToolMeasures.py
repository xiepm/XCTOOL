"""Versioned corrections for conflicting measured tool geometry. The vendor catalog stays read-only."""
from pathlib import Path
from collections import defaultdict
import csv,hashlib,io,math,re,struct,unicodedata
import WorkbenchCsvTools as ct

HEADER=('刀库','原库SHA256','原库序号','记录偏移','刀名','刀型','直径mm','校订字段','原值mm','实测值mm','实测依据')
MEASURE='measured::'
def require(ok,msg):
    if not ok:raise ValueError(msg)

def sha(raw):return hashlib.sha256(raw).hexdigest()

def evidence_issue(reference):
    """Veto explicit test/unknown markers. Free text alone never verifies a tool."""
    if not isinstance(reference,str):return '缺少依据'
    text=unicodedata.normalize('NFKC',reference).casefold()
    text=''.join(c for c in text if unicodedata.category(c)!='Cf')
    words=' '.join(re.findall(r'[^\W_]+',text))
    if words in ('','n a','none','null','unknown','tbd','未知','待核','未确认','无'):
        return '缺少依据'
    if (re.search(r'\b(?:virtual|simulat(?:ed|ion)|sim only|test fixture|test only|mock|no measurement|'
                  r'not measured|unverified|placeholder|xc test (?:tool|vendor))\b',words)
            or re.search('仿真|模拟|虚拟|未实测|未测量|未核实|占位|仅供测试',words.replace(' ',''))):
        return '仿真或未核实的依据'
    return ''

def form(lib,rec):
    """Only allow conflicting geometry. A changed drill diameter also changes the point length."""
    code=[x['value']for x in rec['integers_a']]
    f=rec['fields_by_memory_offset']
    d=f['1B0']['value'];r=f['1D0']['value']
    if code==[102,1,1] and r!=d/2:tag,field,kind='球半径','1D0','球刀'
    elif code==[103,1,1] and r==0.:tag,field,kind='圆角半径','1D0','圆鼻刀'
    elif code==[0,1,5] and f['248']['value']==45. and f['200']['value']>d/2:tag,field,kind='倒角长度','200','45°倒角刀'
    elif code==[0,2,0] and lib.ref['sha256']=='8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f':
        # Validated plain 120-degree drills. Neither a converted flat nor a spot tool qualifies.
        match=re.fullmatch(r'ZT([0-9]+(?:\.[0-9]+)?)',rec['name']['value'])
        if not match or abs(float(match[1])-d)<.00001:return None
        require(abs(f['230']['value']-120.)<1.e-8 and r==0. and
                abs(f['240']['value']-drill_point(d,f))<1.e-8,'原库钻尖角度或尖长不一致')
        tag,field,kind='钻径','1B0','麻花钻'
    else:return None
    idx=rec['index']
    original=lib.read_source('%s:%d:%d'%(lib.ref['sha256'],idx,rec['offset']))
    expected='SOURCE_CHAMFER_CROSSES_TOOL_CENTERLINE' if field=='200' else 'RADIUS_SHAPE_MISMATCH'
    require(original['reasons']==([] if kind=='麻花钻' else [expected]),'原记录存在其他问题，不能直接校订')
    cells=[lib.ref['name'],lib.ref['sha256'],str(idx+1),str(rec['offset']),original['name'],kind,str(d),tag,str(f[field]['value'])]
    return cells,field

def encode(rows):
    f=io.StringIO(newline='')
    out=csv.writer(f,lineterminator='\r\n');out.writerow(HEADER);out.writerows(rows)
    return f.getvalue().encode('utf-8-sig')

def decode(raw):
    table=csv.reader(io.StringIO(raw.decode('utf-8-sig'),newline=''),strict=True)
    require(tuple(next(table,()))==HEADER,'实测表表头不符')
    rows=[]
    for row in table:
        require(len(row)==len(HEADER),'实测表列数不符')
        if not row[-1].strip() and not row[-2].strip():continue
        require(row[-1].strip() and row[-2].strip(),'请同时填写实测值和实测依据')
        rows.append(row)
    require(rows,'尚无实测值，原库保持不变')
    return rows

def drill_point(d,fields):
    return d*.5/math.tan(math.radians(fields['230']['value']*.5))

def set_field(raw,rec,field,value):
    entry=rec['fields_by_memory_offset'][field]
    at=entry['offset']
    require(rec['offset']<=at and at+8<=rec['end_offset'] and raw[at:at+8]==struct.pack('<d',entry['value']),'字段定位与原始字节不符')
    raw[at:at+8]=struct.pack('<d',value)

def derive(c,rows):
    import WorkbenchXctool as xc
    require(rows and all(len(r)==len(HEADER) for r in rows),'实测记录缺失')
    require(not any(evidence_issue(r[-1]) for r in rows),'仿真表或缺少依据的记录不能作为实测刀库')
    name=rows[0][0]
    require(all(r[0]==name for r in rows),'每个校订版本只对应一份原库')
    ref=xc.item(c,'tool_library','installed::'+name)
    require(ref['version'] in (6,9),'实测校订仅限已验证的 V6 和 V9 记录')
    lib=ct.Library(ref);records=lib.data['records']
    raw=bytearray(lib.raw);changed=set()
    for row in rows:
        require(row[2].isascii() and row[2].isdigit(),'原库序号无效')
        idx=int(row[2])-1
        require(0<=idx<len(records) and idx not in changed,'原库序号越界或重复')
        changed.add(idx);rec=records[idx]
        spec=form(lib,rec)
        require(spec and row[:9]==spec[0],name+' #'+row[2]+' 原库已变化或原始字段不符')
        require(row[-1].strip(),'缺少实测依据')
        require(re.fullmatch(r'\d+(?:\.\d+)?',row[-2].strip()),'实测值应为十进制毫米数')
        value=float(row[-2]);d=float(row[6])
        require(math.isfinite(value) and value>0 and math.isfinite(d) and d>0,'实测值不符合尺寸要求')
        if row[5]=='球刀':require(value==d/2,'球半径必须与原直径一致')
        if row[5]=='圆鼻刀':require(value<d/2,'圆角半径必须小于刀具半径')
        if row[5]=='45°倒角刀':
            require(value<=min(d/2,rec['fields_by_memory_offset']['2B0']['value']),'倒角长度超出半径或刃长')
        if row[5]=='麻花钻':
            require(value==float(row[4][2:]),'实测钻径仍与刀名冲突，请核实刀具身份')
            f=rec['fields_by_memory_offset']
            tip=drill_point(value,f)
            require(0.<tip<f['2B0']['value']<=f['268']['value'],'钻尖长度或刃长不符')
            set_field(raw,rec,'240',tip)
        set_field(raw,rec,spec[1],value)
    require(sha(raw)!=ref['sha256'],'未发生任何修正')
    return name,bytes(raw),changed

def paths(c,digest):
    import WorkbenchXctool as xc
    require(re.fullmatch('[a-f0-9]{64}',digest),'实测表摘要格式无效')
    root=xc.MEASURE_ROOT/digest
    c._no_links(root,c.ROOT)
    return root,root/'measurements.csv'

def checked(c,root,name,raw,changed):
    # A second pass through the exact automatic-programming reader, including native parameters.
    path=root/c.TOOL_FOLDER/(c._name(name)+'.ms')
    c._no_links(path,c.ROOT)
    lib=ct.Library(dict(path=str(path),sha256=sha(raw),name=name))
    for i in sorted(changed):
        rec=lib.data['records'][i]
        tool=lib.read_source('%s:%d:%d'%(lib.ref['sha256'],i,rec['offset']))
        require(not tool['reasons'],'校订后仍有几何冲突')
        if tool.get('family')=='drill':
            import xc_hole_tools as holes
            d=tool['dimensions_mm']['D']
            holes.check_drill_label(tool['name'],d)
            require(abs(tool['fields']['240']['value']-drill_point(d,tool['fields']))<1.e-8,
                    '钻尖长度回读与实测钻径不符')
    return dict(name=name,sha256=sha(raw),path=str(path),version=lib.data['version_word']['value'],
                record_count=len(lib.data['records']),origin='measured',selection_key=MEASURE+root.name)

def publish(c,rows):
    """Called only by explicit import. Publish the record of measurements last."""
    import WorkbenchXctool as xc
    source=encode(rows)
    require(decode(source)==rows,'校订表记录不完整')
    name,raw,changed=derive(c,rows)
    root,manifest=paths(c,sha(source))
    target=root/c.TOOL_FOLDER/(c._name(name)+'.ms')
    c._no_links(target,c.ROOT);c._no_links(manifest,c.ROOT)
    target.parent.mkdir(parents=True,exist_ok=True)
    xc.publish_snapshot_file(target,raw)
    item=checked(c,root,name,raw,changed)
    xc.publish_snapshot_file(manifest,source)
    return item

def resolve(c,key):
    require(key.startswith(MEASURE),'实测刀库键无效')
    digest=key[len(MEASURE):]
    root,manifest=paths(c,digest);c._no_links(manifest,c.ROOT)
    data=manifest.read_bytes()
    require(sha(data)==digest,'实测依据已发生变化')
    try:rows=decode(data)
    except csv.Error as e:raise ValueError('实测表格式无效')from e
    name,raw,changed=derive(c,rows)
    return checked(c,root,name,raw,changed)

def import_table(c,data,*,write=False):
    groups=defaultdict(list)
    for row in decode(data):
        require(not evidence_issue(row[-1]),'仿真样本或缺少依据的记录不能导入为实测刀具')
        # Spreadsheet editors may serialize 1.0 as 1. Keep the exact value check in derive().
        for i in (6,8):row[i]=str(float(row[i]))
        groups[row[0]].append(row)
    for rows in groups.values():derive(c,rows)
    if not write:return {k:len(v)for k,v in groups.items()}
    return [publish(c,rows) for rows in groups.values()]
