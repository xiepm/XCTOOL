"""Opt-in, byte-preserving V6 workbench catalogs. Never edit a vendor library."""
import hashlib,math,struct
from pathlib import Path
import MosmNative as m
import WorkbenchCsvTools as ct

PREFIX='pilotpack::'
DONOR=('FBSJ自动钻孔刀库','8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f')
# The original one-based numbers, names and millimetre diameters are independently checked.
DRILLS={64:('ZT1.6',1.6),69:('ZT2.1',2.1),133:('ZT8.5',8.5),151:('ZT10.3',10.3),174:('ZT14',14.)}
PACKS={
    '孔加工示范刀库':('b35f7ee49b02191abbe3aa8ce6409d94ad08c024e841a707ef0c154ae5f4122d',(64,69)),
    '零件加工示范刀库':('bbc1e28a4638e91db9d9d144a3bd679dd43b2f0dbfad0211250b4b69824881f1',(64,69)),
    '铝-自动钻孔刀库':('597dc9242e7da194cc10382c2b99fc0e733ff660c04b9d34d7c45a8eacf99d11',(69,133,151,174))}
def sha(raw):return hashlib.sha256(raw).hexdigest()

def text(name):
    return '补充底孔钻 · '+DONOR[0]+' · '+' / '.join(DRILLS[i][0]for i in PACKS[name][1])

def checked(c,name,digest):
    import WorkbenchXctool as xc
    ref=xc.item(c,'tool_library','installed::'+name)
    m.require(ref['sha256']==digest and ref['version']==6,'原库版本变化，停用补充刀库 '+name)
    lib=ct.Library(ref)
    m.require(lib.data['complete_structural_consumption'] and lib.data['record_count']['offset']==4
        and lib.data['records'][-1]['end_offset']==len(lib.raw),'原库记录范围不符')
    return lib

def block(lib,r):return lib.raw[r['offset']:r['end_offset']]

def derive(c,name):
    import ms_tool_library_reader as reader
    digest,ids=PACKS[name]
    base=checked(c,name,digest);donor=checked(c,*DONOR)
    before=base.data['records'];pieces=[];entries=[]
    headers={r['prefix']['value']for r in before};names={n.casefold() for n in base.named}
    for n in ids:
        label,d=DRILLS[n];r=donor.data['records'][n-1]
        m.require(r['name']['value']==label and label.casefold()not in names and r['prefix']['value']not in headers
            and not r['children'],'补充钻头名称或标识冲突')
        key='%s:%d:%d'%(DONOR[1],r['index'],r['offset'])
        tool=donor.read_source(key);fields=tool['fields']
        m.require(tool['family']=='drill' and tool['codes']==[0,2,0] and not tool['reasons']
            and tool['dimensions_mm']==dict(D=d,R=0.,FL=35.,L=50.) and abs(fields['230']['value']-120.)<1.e-6
            and abs(fields['240']['value']-d*.5/math.tan(math.pi/3))<=.00051,
            '原钻头记录字段核对失败 '+label)
        names.add(label.casefold());headers.add(r['prefix']['value'])
        piece=block(donor,r);pieces.append(piece)
        entries.append(dict(source=key,record_sha256=sha(piece),entry=len(before)+len(pieces),tool=label,diameter_mm=d))
    raw=base.raw[:4]+struct.pack('<i',len(before)+len(ids))+base.raw[8:]+b''.join(pieces)
    parsed=reader.parse_bytes(raw);after=parsed['records']
    m.require(len(after)==len(before)+len(ids) and parsed['complete_structural_consumption']
        and all(r==after[i]for i,r in enumerate(before)),'原刀具记录内容或顺序发生变化')
    for a,piece,r in zip(entries,pieces,after[len(before):],strict=True):
        m.require(raw[r['offset']:r['end_offset']]==piece,'新增记录校验失败')
        a.update(selected_id='%s:%d:%d'%(sha(raw),r['index'],r['offset']))
    return raw,entries

def resolve(c,key):
    import WorkbenchXctool as xc
    name=key[len(PREFIX):]
    m.require(key.startswith(PREFIX) and name in PACKS,'补充刀库标识未登记')
    raw,entries=derive(c,name)
    target=xc.PILOT_ROOT/sha(raw)/(name+'.ms')
    m.require(target.is_file() and not target.is_symlink() and target.read_bytes()==raw,'补充刀库丢失或与原始来源不符')
    base=xc.item(c,'tool_library','installed::'+name)
    return dict(name=name,path=str(target),sha256=sha(raw),version=6,record_count=base['record_count']+len(entries),
                origin='pilotpack',selection_key=key)

def publish(c,name):
    import WorkbenchXctool as xc
    raw,entries=derive(c,name)
    target=xc.PILOT_ROOT/sha(raw)/(name+'.ms')
    target.parent.mkdir(parents=True,exist_ok=True)
    xc.publish_snapshot_file(target,raw)
    return resolve(c,PREFIX+name),entries
