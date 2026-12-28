"""Scoped vendor profile library binding. Original profiles restored after modal handoff.

Mosm's combo callback overrides its default library. Only the final library field is
overridden while the Workbench-owned native dialog runs. A process lock and durable
rollback receipt prevent concurrent Workbench writers and recover interrupted runs.
"""
import base64,csv,json,msvcrt,os,uuid
from contextlib import contextmanager
from pathlib import Path
import MosmNative as m

def rows(data):
    result=[];versions=[]
    for line in data.splitlines(keepends=True):
        body=line.rstrip(b'\r\n'); ending=line[len(body):]
        cells=next(csv.reader([body.decode('gb18030')],strict=True),[])
        if cells and cells[0].startswith('version='):versions.append(cells[0])
        if not cells or not cells[0] or cells[0].startswith(('#','version=','columns=')):continue
        m.require(len(cells)==9,'模圣工艺组合表列数不兼容，未修改')
        # Locate the eighth delimiter outside quoted fields, preserving all prior bytes.
        quoted=False;delimiters=[]
        for i,char in enumerate(body):
            if char==34:quoted=not quoted
            elif char==44 and not quoted:delimiters.append(i)
        m.require(len(delimiters)==8,'模圣工艺组合表格式不兼容，未修改')
        result.append((cells[0],line,body[:delimiters[-1]+1],ending,cells[8]))
    m.require(versions==['version=1'] and result,'模圣工艺组合表版本或内容不兼容')
    m.require(len({r[0] for r in result})==len(result),'模圣工艺组合存在重名，未修改')
    return result

def bind_bytes(data,name):
    m.require(name and not any(c in name for c in '\r\n,"'),'刀库名称包含不支持的分隔符')
    indexed=rows(data)
    replacements={r[1]:r[2]+name.encode('gb18030')+r[3] for r in indexed}
    out=b''.join(replacements.get(line,line) for line in data.splitlines(keepends=True))
    checked=rows(out)
    m.require([(r[0],r[2],r[3]) for r in indexed]==[(r[0],r[2],r[3]) for r in checked]
              and all(r[4]==name for r in checked),'工艺组合刀库绑定校验失败')
    return out,len(indexed)

def replace(path,data):
    temp=path.with_name(path.name+'.xcwb-'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('wb') as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()

def paths(live):
    return (live.MS/m.GROUP,live.MS/'Config/xcwb_library_binding.pending.json',
            live.MS/'Config/xcwb_library_binding.lock')

def recover(live):
    path,pending,_=paths(live)
    if not pending.exists():return
    record=json.loads(pending.read_text(encoding='utf8'))
    original=base64.b64decode(record['original'],validate=True)
    m.require(m.sha(original)==record['original_sha256'],'刀库绑定恢复记录损坏')
    actual=path.read_bytes()
    m.require(m.sha(actual) in (record['original_sha256'],record['bound_sha256']),
              '工艺组合表在联动期间被外部修改，已保留修改；请检查 '+str(pending))
    if actual!=original:replace(path,original)
    pending.unlink()

@contextmanager
def guard(live):
    _,_,lock=paths(live)
    with lock.open('a+b') as f:
        f.seek(0,2)
        if not f.tell():f.write(b'0');f.flush()
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise ValueError('另一窗口正在使用已确认刀库，请先关闭其模圣自动编程窗口')
        try:
            recover(live)
            yield
        finally:
            f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)

@contextmanager
def native_scope(live,state,*,validate=None):
    item=state.get('confirmed_library')
    if not item:
        yield
        return
    with guard(live):
        # Validate the confirmed bytes under the same lock, before replacing
        # the profile table. A name alone can now point at a different library.
        if validate is not None:validate(item)
        path,pending,_=paths(live)
        original=path.read_bytes()
        bound,count=bind_bytes(original,item['name'])
        receipt=dict(library=item['name'],pid=os.getpid(),profile_count=count,
                     original_sha256=m.sha(original),bound_sha256=m.sha(bound),
                     original=base64.b64encode(original).decode('ascii'))
        replace(pending,json.dumps(receipt,ensure_ascii=False,indent=2).encode('utf8'))
        try:
            m.require(path.read_bytes()==original,'工艺组合表被其他窗口修改，请重试')
            replace(path,bound)
            state['events'].append(dict(action_id='library_native_binding',actual_provider='MOSHENG',
                library=item['name'],profile_count=count,original_sha256=receipt['original_sha256'],
                bound_sha256=receipt['bound_sha256'],lifecycle_state='BOUND'))
            yield
        finally:
            recover(live)
            state['events'].append(dict(action_id='library_native_binding',actual_provider='MOSHENG',
                                       library=item['name'],lifecycle_state='RESTORED'))
