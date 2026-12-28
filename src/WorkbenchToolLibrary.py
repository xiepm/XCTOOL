"""Confirmed per-part Mosm library choice; vendor catalog bytes are read-only."""
import os,re,time,uuid
from pathlib import Path
import MosmNative as m
import WorkbenchLibraryBinding as binding
from MosmCatalog import read_catalog

def inspect(c,root,name):
    name=c._name(name)
    m.require(name and not name.startswith('@'),'请选择一个有效刀库')
    ref,raw=c._named(root,c.TOOL_FOLDER,name,'.ms')
    records=read_catalog(raw)
    m.require(records,'刀库为空，不能确认使用')
    return dict(name=name,sha256=m.sha(raw),version=int.from_bytes(raw[:4],'little'),record_count=len(records))

SELECT_KEY="MS_PART_CAM_AUTO_SELECT_DAOKU_NAME"

def current(c,root):
    raw=c._read(root,c.CONFIG_FILE)[1]
    entries=c._entries(raw)
    name=entries.get(SELECT_KEY,{}).get('raw') or c.parse_config(raw,c._read(root,c.PREFERENCES_FILE)[1])['settings']['tool_library']
    return name,raw

def choices(c,root):
    result=[]
    for file in sorted((root/c.TOOL_FOLDER).glob('*.ms')):
        try: result.append(inspect(c,root,file.stem))
        except (ValueError,OSError): continue
    return result

def write_selection(c,root,data,name):
    # Preserve encoding, unknown options, whitespace and even vendor CRCRLF endings.
    c._name(name)
    output=data
    keys=(c.NAME_KEYS['tool_library'],SELECT_KEY)
    for name_key in keys:
        key=name_key.encode('ascii')
        pattern=rb'(?m)^([ \t]*'+re.escape(key)+rb'[ \t]*=[ \t]*)([^\r\n]*)(\r*\n|$)'
        output,count=re.subn(pattern,lambda x:x[1]+name.encode('gb18030')+x[3],output)
        if count==0:
            output=output+(b'\r\n' if output and not output.endswith(b'\n') else b'')+key+b' = '+name.encode('gb18030')+b'\r\n'
        m.require(count<=1,'自动编程配置包含重复刀库键，请先处理')
    before=c._entries(data);after=c._entries(output)
    m.require(all(after[k]['raw']==name for k in keys),'刀库配置写入校验失败')
    # Compare every other key byte-for-byte; line numbers may shift if a key was absent.
    other=lambda entries:{k:v['raw_line'] for k,v in entries.items() if k not in keys}
    m.require(other(before)==other(after),'检测到无关配置变化')
    return output

def apply_config(c,live,name):
    previous,data=current(c,live.MS)
    output=write_selection(c,live.MS,data,name)
    path=live.MS/c.CONFIG_FILE
    if output!=data:
        backups=live.DATA/'LibraryConfigBackups';backups.mkdir(parents=True,exist_ok=True)
        backup=backups/(m.sha(data)+'.txt')
        if not backup.exists():backup.write_bytes(data)
        temp=path.with_name(path.name+'.xcwb-'+uuid.uuid4().hex+'.tmp')
        try:
            temp.write_bytes(output)
            m.require(path.read_bytes()==data,'模圣配置被其他窗口修改，请刷新后重试')
            os.replace(temp,path)
        finally:
            if temp.exists():temp.unlink()
    applied,actual=current(c,live.MS)
    m.require(applied==name and actual==output,'模圣配置未保持所选刀库，请关闭其他配置窗口后重试')
    return dict(previous=previous,current=applied,config_sha256=m.sha(actual))

def confirm(c,live,state,name):
    with binding.guard(live):
        item=inspect(c,live.MS,name)
        result=apply_config(c,live,item['name'])
    state['confirmed_library']=dict(item,confirmed_at=time.time())
    state['events'].append(dict(action_id='library_apply',actual_provider='MOSHENG',
        lifecycle_state='CONFIRMED',library=dict(state['confirmed_library']),result=result,time=time.time()))
    return item

def _confirmed(c,live,item):
    actual=inspect(c,live.MS,item['name'])
    m.require(all(item.get(k)==value for k,value in actual.items()),
              '已确认刀库内容已修改，请重新选择刀库并点“确认使用”')

def ensure_for_create(c,live,state):
    item=state.get('confirmed_library')
    if not item:return None # Existing users retain the native selection until explicitly confirmed.
    with binding.guard(live):
        _confirmed(c,live,item)
        result=apply_config(c,live,item['name'])
    state['events'].append(dict(action_id='library_for_create',actual_provider='MOSHENG',
        lifecycle_state='CONFIRMED',library=dict(item),result=result,time=time.time()))
    return item

def status(c,live,state):
    native,_=current(c,live.MS)
    item=state.get('confirmed_library')
    if not item:return '当前刀库：'+(native or '未设置')+'（模圣配置，未确认）'
    try: actual=inspect(c,live.MS,item['name'])
    except (ValueError,OSError):return '当前刀库：'+item['name']+'（不可用，请重新选择）'
    if any(item.get(k)!=v for k,v in actual.items()):return '当前刀库：'+item['name']+'（内容已变，请重新确认）'
    if native!=item['name']:return '当前刀库：'+item['name']+'（已确认，启动时同步；模圣当前 '+native+'）'
    return '当前刀库：'+item['name']+'（已确认）'

def status_row(c,live,state):
    try: value=status(c,live,state)
    except Exception as exc:value='当前刀库：读取失败 · '+str(exc)
    return live.row(value,'@tool_library')


@binding.contextmanager
def native_scope(live,state):
    import xc_part_process_config as c
    with binding.native_scope(live,state,validate=lambda item:_confirmed(c,live,item)):
        item=state.get("confirmed_library")
        if item:apply_config(c,live,item["name"])
        yield
        if item:_confirmed(c,live,item)
