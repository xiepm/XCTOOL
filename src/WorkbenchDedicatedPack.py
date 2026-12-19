"""Opt-in V6 alternative catalog. Only full records of existing, hashed tools are used."""
import MosmNative as m
import WorkbenchPilotPack as catalogs
import re

NAME='铝-自动钻孔刀库-2'
KEY='dedicated::'+NAME
LABEL='专用刀具版'
SOURCE='5f68456b2736bd422bbb526c0dd404e03a17f26bec5562f93490c62d4d8abde3'
TARGET='48f80fb301606ecf7896b531d8e6e303387122fe4404d025dd2de6ebbd417266'
# These are one-based entries. The actual alternative catalog has its own content ID.
KEEP={53,71,75,123,177,148,149,150,151,152,153,192}
def text():
    return (LABEL+' · '+catalogs.DONOR[0]+' 的 117 条独立刀具记录。105 把钻头、2 把点钻、1 把铰刀、1 把圆角刀、8 把丝锥。'
        'ZT5.4 为 Ø5.4，D17R0.8 为 R0.8。保留 12 条用途冲突待核。丝锥需明确螺纹。')

def identity(lib,r):
    return '%s:%d:%d'%(lib.ref['sha256'],r['index'],r['offset'])

def family(label):
    if re.fullmatch(r'ZT\d+(?:\.\d+)?',label):return 'drill'
    if label in ('ZXZ2','ZXZ3'):return 'spot'
    if label=='D10铰刀':return 'ream'
    if label=='D17R0.8':return 'bull'
    if re.fullmatch(r'M\d+X\d+(?:\.\d+)?',label):return 'tap'

def derive(c):
    import ms_tool_library_reader as reader
    base=catalogs.checked(c,NAME,SOURCE)
    donor=catalogs.checked(c,*catalogs.DONOR)
    src=base.data['records']
    m.require(len(src)==len(base.named)==192 and len(donor.data['records'])==195,'专用刀具版来源数量冲突')
    pieces=[base.raw[:src[0]['offset']]]
    taken={r['prefix']['value']for r in src}
    changed=[]
    for i,r in enumerate(src,1):
        name=r['name']['value']
        kind=family(name)
        if i in KEEP or not kind or r['integers_a'][0]['value']!=101:
            pieces.append(catalogs.block(base,r))
            continue
        matches=donor.named.get(name,[])
        m.require(len(matches)==1,'来源同名刀不唯一 '+name)
        other=matches[0]
        old=base.read_source(identity(base,r))
        tool=donor.read_source(identity(donor,other))
        d=tool['dimensions_mm']
        codes=[field['value'] for field in other['integers_a']]
        expected={'drill':[0,2,0],'spot':[0,2,4],'ream':[0,2,6],'bull':[103,1,1],'tap':[0,2,8]}
        m.require(codes==expected[kind] and not r['children'] and not other['children']
            and other['prefix']['value'] not in taken,'来源刀型、标识或子记录不符 '+name)
        taken.add(other['prefix']['value'])
        target=old['dimensions_mm']
        m.require(all(d[k]==target[k]for k in ('FL','L')) and d['FL']>0 and d['L']>=d['FL']
            and old['fields']['2B8']['value']==tool['fields']['2B8']['value'],'来源刃长、刀长或刃数不符 '+name)
        if kind=='tap':
            m.require(tool['family']=='tap' and target['D']==float(name[1:].split('X')[0]) and 0<d['D']<target['D']
                and set(tool['reasons'])=={'MISSING_THREAD_PITCH','TAP_NOMINAL_DIAMETER_NOT_ESTABLISHED'},'丝锥需要独立螺纹参数 '+name)
        else:
            expected_d=5.4 if name=='ZT5.4' else target['D']
            m.require(not tool['reasons'] and d['D']==expected_d and d['R']==(.8 if kind=='bull' else 0.),
                '来源刀具几何不符 '+name)
            if kind=='drill':m.require(float(name[2:])==d['D'],'钻头标注与直径冲突 '+name)
        piece=catalogs.block(donor,other)
        pieces.append(piece)
        changed.append(dict(entry=i,tool=name,kind=kind,original=identity(base,r),source=identity(donor,other),
            record_sha256=catalogs.sha(piece),original_mm=target,alternative_mm=d))
    raw=b''.join(pieces)
    m.require(len(changed)==117 and catalogs.sha(raw)==TARGET,'专用刀具版内容不符')
    parsed=reader.parse_bytes(raw)
    m.require(parsed['complete_structural_consumption'] and len(parsed['records'])==len(src),'专用刀具版读取不完整')
    for old,new,block in zip(src,parsed['records'],pieces[1:]):
        m.require(old['name']['value']==new['name']['value'] and old['index']==new['index']
            and raw[new['offset']:new['end_offset']]==block,'刀具名、顺序或记录变化')
    for q in changed:
        r=parsed['records'][q['entry']-1]
        q['selected_id']='%s:%d:%d'%(TARGET,r['index'],r['offset'])
    return raw,changed

def path():
    import WorkbenchXctool as xc
    return xc.DEDICATED_ROOT/TARGET/(NAME+'.ms')

def resolve(c,key):
    m.require(key==KEY,'专用刀具版未登记')
    dest=path()
    m.require(dest.is_file() and not dest.is_symlink(),'专用刀具版文件缺失')
    # Recheck all three pinned byte streams each time. Rebuilding every tool
    # during a UI read would repeatedly scan the same 192 records.
    import WorkbenchXctool as xc
    for name,digest in ((NAME,SOURCE),catalogs.DONOR):
        _,raw=c._named(xc.INSTALLED_ROOT,c.TOOL_FOLDER,name,'.ms')
        m.require(catalogs.sha(raw)==digest,'专用刀具版来源已变化 '+name)
    m.require(catalogs.sha(dest.read_bytes())==TARGET,'专用刀具版文件与来源不符')
    return dict(name=NAME,path=str(dest),sha256=TARGET,version=6,record_count=192,origin='dedicated',selection_key=key)

def publish(c):
    import WorkbenchXctool as xc
    raw,changes=derive(c)
    dest=path()
    dest.parent.mkdir(parents=True,exist_ok=True)
    xc.publish_snapshot_file(dest,raw)
    return resolve(c,KEY),changes
