"""Independent UI and batch observations of one immutable PRT. Test-copy replay only.

The direct UI and single-mode batch paths still compare every raw UF value.
A pair never authorizes a different saved part, tool, operation, mode or path.
"""
from pathlib import Path
import hashlib
import json
import math
import re
import WorkbenchNcm as ncm

# These are the only UF fields observed to have two representations in NX 2412.
# Never skip a field. Retain the exact pair and check both sides independently.
KEYS={
    216:('Engage Auto Arc Radius',16),219:('Engage Auto Ramp Angle',6),
    224:('Engage Auto Min Ramp Length',16),225:('Engage Auto Helical Diameter',6),
    240:('Engage Initial Type',3),241:('Engage Internal Type',3),244:('Engage Distance',16),
    250:('Retract Final Type',3),251:('Retract Internal Type',3),254:('Retract Distance',16),
    258:('Horizontal Clearance',16),259:('Vertical Clearance',16),304:('Region Transfer Method',3),
    1209:('Smart Engage Vector',9),1210:('Smart Retract Point',9),1212:('Smart Retract Vector',9)}
FIELDS={name+'.'+p for name,fields in ncm.SECTIONS.items() for p in fields.split()}


def require(ok,msg):
    if not ok:raise ValueError('跨模式核对 · '+msg)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def binding(prt,folder):
    return dict(prt=sha(prt),**{name:sha(folder/name) for name in
        ('current.json','parameters.json','plan.json','stages.json','named.cls','prepath.json')})


def fields(op):
    controls=op.get('ncm')
    if not controls:return None
    require(controls['via']=='NcmPlanarBuilder' and not controls['unread']
            and set(controls['fields'])==FIELDS,'非切削设置未读全 '+op['id'])
    return ncm.digest(controls)


def raw(op):
    result={}
    for v in op['native']:
        index=v['id']
        if index not in KEYS:continue
        label,kind=KEYS[index]
        require((v.get('name'),v.get('type'))==(label,kind) and str(index) not in result
                and type(v.get('inherited')) is bool and 'pending' not in v,'UF 字段类型或继承状态异常 '+str(index))
        x=v.get('value')
        require(type(x) in (int,float) and math.isfinite(x) and (kind not in (3,9) or type(x) is int),
                'UF 字段缺失 '+str(index))
        result[str(index)]=[v['inherited'],bool(x) if kind==9 else x]
    require(set(result)==set(map(str,KEYS)),'缺少非切削原始字段')
    return result


def view(audit):
    result={}
    for op in audit['operations']:
        digest=fields(op)
        if digest is None:continue
        require(op['id'] not in result and not op['assessment']['errors'],'工序重复或参数异常')
        result[op['id']]=dict(ncm_sha256=digest,raw=raw(op))
    require(result,'没有可独立核对的平面非切削设置')
    return result


def capture(part,nx,folder,prt):
    """Read only. No edits to the active part, setup, raw receipt or path."""
    import WorkbenchDatum as datum, WorkbenchProcess as process
    s=nx.Session.GetSession()
    require(part.Tag==s.Parts.Work.Tag==s.Parts.Display.Tag and Path(part.FullPath).resolve()==prt,
            '需要独立的显示及工作副本')
    refs=datum._read_recalculation(folder)
    ops={process.identity(op):op for op in part.CAMSetup.CAMOperationCollection}
    keys=refs['info']['operations']
    require(len(ops)==len(keys) and set(ops)==set(keys),'仅支持单一已记录程序')
    selection=[ops[key] for key in keys]
    if not s.IsBatch:
        # The saved GUI part must pass the original check, without any translation.
        audit=datum._check_recalculation(part,nx,selection,refs)
    else:
        audit=process.inspect(part,nx,selection,refs['state'],refs['plan'],refs['entries'],refs['info']['labels'])
        require(not audit['summary']['errors'],'只读批次有原生参数错误')
    return dict(version=1,production_release=False,mode='batch' if s.IsBatch else 'ui',
                inputs=binding(prt,folder),operations=view(audit))


def _unique(pairs):
    result=dict(pairs)
    require(len(result)==len(pairs),'记录含重复键')
    return result


def _validate(item):
    require(set(item)=={'ncm_sha256','raw'} and re.fullmatch('[0-9a-f]{64}',item['ncm_sha256'])
            and set(item['raw'])==set(map(str,KEYS)),'字段范围或摘要异常')
    for key,vals in item['raw'].items():
        kind=KEYS[int(key)][1]
        require(isinstance(vals,list) and len(vals)==2 and type(vals[0]) is bool,'继承状态异常')
        value=vals[1]
        require((type(value) is bool if kind==9 else type(value) is int if kind==3 else
                type(value) in (int,float) and math.isfinite(value)), 'UF 字段值异常 '+key)


def load(directory,part,refs):
    directory=Path(directory).resolve()
    path=Path(part.FullPath).resolve()
    inputs=binding(path,refs['folder'])
    records=[]
    for mode in ('ui','batch'):
        f=directory/(mode+'.json')
        require(f.resolve()==f and f.is_file(),'缺少独立记录 '+mode)
        obs=json.loads(f.read_bytes(),object_pairs_hook=_unique)
        require(set(obs)=={'mode','version','production_release','inputs','operations'}
                and type(obs['version']) is int and obs['mode']==mode and obs['version']==1
                and obs['production_release'] is False
                and obs['inputs']==inputs,'试件、回执或复查模式不一致 '+mode)
        records.append(obs['operations'])
    gui,batch=records
    require(gui and list(gui)==list(batch),'工序范围或顺序不同')
    audit=refs['audit']
    by_id={o['id']:o for o in audit['operations']}
    require(list(gui)==[k for k in by_id if k in gui],'界面记录顺序与原始回执不同')
    changes=[]
    for k,ui in gui.items():
        _validate(ui)
        _validate(batch[k])
        initial=by_id[k]
        require(ncm.digest(raw(initial))==ncm.digest(ui['raw']),'界面记录与原始记录不同 '+k)
        if 'ncm' in initial:require(fields(initial)==ui['ncm_sha256'],'原始非切削设置变化 '+k)
        alt=batch[k]
        require(ui['ncm_sha256']==alt['ncm_sha256'] and ui['raw'].keys()==alt['raw'].keys(),
                '进退刀、间隙或区域转移不一致 '+k)
        for i,(inherited,value) in ui['raw'].items():
            flag,other=alt['raw'][i]
            require(flag is inherited,'继承状态变化 '+k+' UF '+i)
            if value!=other:changes.append((k,int(i)))
    return dict(ui=gui,batch=batch,inputs=inputs,changes=changes)


def check(pair,actual,folder,part):
    require(pair['inputs']==binding(Path(part.FullPath),folder),'已验证输入文件改变')
    now=view(actual)
    require(list(now)==list(pair['batch']) and ncm.digest(now)==ncm.digest(pair['batch']),
            '与独立批次原始参数或有效构建器不符')


def reference(pair,op):
    """Use the previously measured batch values on just the proven paired fields."""
    key=op['id']
    if not pair or key not in pair['batch']:return op['native']
    stored=pair['batch'][key]['raw']
    return [dict(v,value=stored[str(v['id'])][1]) if (key,v['id']) in pair['changes'] else v
            for v in op['native']]
