"""Resume a prepared indexed setup in a Save As copy. No path import or posting.

The donor is a complete, verified multi-setup trial. Its one detached final
program group keeps its own native feature, tool, guard and method parents.
A different design, an arbitrary CAM import or an unproven stock is rejected.
"""
from pathlib import Path
import json
import math
import tempfile

import WorkbenchLedger as ledger
import WorkbenchStations as stations
import WorkbenchDatum as datum
from WorkbenchDatum import require


def _scope(refs, records):
    info, state = refs['info'], refs['state']
    groups = info['stations']
    names = info['operations']
    require(info.get('production_release') is False and state.get('production_release') is False
            and info.get('mode') == '多面参数化' and len(groups) >= 2
            and names == [n for g in groups for n in g['operations']] == state['operations']
            and all(g['operations'] and not g.get('chains') for g in groups)
            and len(set(names)) == len(names) and len(set(g['id'] for g in groups)) == len(groups),
            '需完整的多面工序和不同支承的末站')
    require(not info['warnings'] and not info['held'] and not info['pending']
            and info['replay']['passed'] == names and ledger._valid_scans(info,state)
            and {s['offset_mm'] for s in info['fixed_axis']['checks']} == {.06,.18},
            '换向前必须先通过原始双档材料、回放和进退刀复核')
    tail = groups[-1]
    boundary = len(names)-len(tail['operations'])
    require(math.dist(stations.direction(groups[-2]['support']),stations.direction(tail['support']))>1.e-6,
            '相同支承无需换向追加')
    previous, incoming = set(names[:boundary]),set(names[boundary:])
    require(not previous.intersection(incoming) and previous and incoming,'两站工序交叉')
    identities = {}
    for row in records:
        require(set(row['operations']) <= set(names),'账本工序不在当前计划')
        identity = row.get('identity')
        if not identity:continue
        chain = set(row['operations'])
        if identity in identities and identities[identity] != chain:
            raise ValueError('重复孔链须重新规划 '+row['feature_id'])
        require(not (chain & previous and chain & incoming),'不可跨站重复追加同一孔链')
        identities[identity] = chain
    mounts = state['multiside']['fixtures']
    visits = info['station_review']
    require(len(mounts)==len(visits)>1 and [n for v in visits for n in v['operations']]==names
            and {v['station'] for v in visits}==set(range(1,len(groups)+1)),'装夹顺序不完整')
    for visit,mount in zip(visits,mounts):
        slot=groups[visit['station']-1]
        require(all(visit[k]==mount[k] for k in ('station','support','axis','guard_tag'))
                and slot['support']==visit['support'] and visit['operations']
                and set(visit['operations'])<=set(slot['operations'])
                and type(visit['replayed']) is int and visit['replayed']==len(visit['operations'])
                and all(refs['entries'][n]['guard_tag']==visit['guard_tag']
                        and refs['entries'][n]['axis']==visit['axis'] for n in visit['operations']),
                '未核实刀轴和装夹支承')
    return boundary


def _catalog(part,nx,root,task):
    import WorkbenchStrategy as strategy
    pointer=ledger._pointer(part)
    require(pointer and part.FullPath,'缺少换向来源')
    _,key,digest=pointer.split(':')
    base=(Path(root)/'reports'/'Current').resolve()
    folder=base/key
    require(folder.resolve()==folder,'跨工程批次目录重定向')
    sealed=ledger._file(folder,'ledger.json',digest)
    payload,info,context=ledger._receipt(folder,None)
    require(ledger._bytes(payload)==sealed and payload['previous'] is None,
            '换向来源与原始账本不一致')
    refs=datum._read_recalculation(folder)
    require(refs['info']==info and not refs['csv'] and not strategy.rear(task),'不支持此工艺路线')
    actual=strategy.context(part,task)
    require(context and context==ledger._context_stamp(actual) and actual.get('allow_flip') is True,
            '先在工作台选择与原批次一致的机床、翻面许可、材料和夹具')
    require(payload['stock_sha256'] and payload['geometry'],'缺少同一实体和自动块毛坯依据')
    refs['split']=_scope(refs,payload['records'])
    return refs


def _locate(part,nx,refs):
    """Only accept an intact prefix and the exact outstanding group at root."""
    import WorkbenchProcess as process
    info=refs['info']
    batch=datum.output(part.CAMSetup,nx)
    require(batch and batch[0].Name==info['program']['label'],'当前程序组来源不符')
    master=batch[0]
    main=list(master.GetMembers())
    groups=info['stations']
    require([stations.identity(g) for g in main]==[s['id'] for s in groups[:-1]],
            '只有完整前序和独立末站可以换向追加')
    root=part.CAMSetup.GetRoot(nx.CAM.CAMSetup.View.ProgramOrder)
    extra=[g for g in root.GetMembers() if stations.identity(g)==groups[-1]['id']]
    require(len(extra)==1 and master.GetParent().Tag==root.Tag,'末站须单独位于 NC_PROGRAM 下')
    tail=extra[0]
    owned=[]
    for actual,target in zip(main+[tail],groups):
        ops=list(actual.GetMembers())
        require(actual.Name==target['label'] and stations.attribute(actual,stations.ID)==target['id']
                and stations.stored(actual)==stations.direction(target['support'])
                and [process.identity(o) for o in ops]==target['operations']
                and [o.Name for o in ops]==[info['labels'][n] for n in target['operations']],
                '装夹、支承或工序身份已变化')
        owned.extend(ops)
    require(len(owned)==len(set(o.Tag for o in owned))
            and set(o.Tag for o in owned)==set(o.Tag for o in part.CAMSetup.CAMOperationCollection),
            '仅支持同一套完整的原生参数化工序')
    return master,tail,owned


def detached(part,nx):
    """Read-only hint. Every input is checked again on confirmation."""
    if not ledger._pointer(part):return False
    program=part.CAMSetup.GetRoot(nx.CAM.CAMSetup.View.ProgramOrder)
    return any(stations.attribute(g,stations.ID).startswith('OP')
               for g in program.GetMembers() if stations.attribute(g,stations.ID))


def preview(part,nx,root,task):
    refs=_catalog(part,nx,root,task)
    _locate(part,nx,refs)
    return refs['info']['stations'][-1]['label'],refs['split'],refs['info']['stages_sha256']


def _prefix(setup,nx,ops):
    with tempfile.TemporaryDirectory(prefix='XC_before_') as d:
        cls=Path(d)/'before.cls'
        setup.OutputClsf(ops,'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
        return cls.read_bytes()


def _rebuild(setup,selected,refs):
    """Recreate stock with holder checks from real, unchanged upstream paths."""
    import WorkbenchMaterial as material
    split=refs['split']
    boundary=refs['checkpoint']
    require(boundary,'没有可复用的在制品精度依据')
    points=boundary if isinstance(boundary[0],tuple) else (boundary,)
    require(all(type(i) is int and 0<i<=split for i,_ in points),'后续工序另有独立的毛坯依赖')
    profile=points[-1][1]
    _,preferences=material._runtime()
    with preferences(dict(execution=dict(numerical_profile=profile))) as used:
        material.require_ipw_preferences(used,profile,restored=False)
        setup.Delete3dWorkpieces(selected)
        for i,op in enumerate(selected):
            if i>=split:setup.GenerateToolPath([op])
            require(material.valid_path(op),'换向前后刀路失效 '+op.Name)
            can,reason=op.CanGenerateIpw()
            require(can,'前序在制品不能继承 '+op.Name+' '+str(reason))
            op.GenerateIpw(True,True)
            require(material.valid_path(op),'在制品更新后刀路无效 '+op.Name)
    material.require_ipw_preferences(used,profile,restored=True)


def append(part,nx,root,task,approved):
    """Attach one prepared station, replay its stock, restore on any difference."""
    refs=_catalog(part,nx,root,task)
    info=refs['info']
    label=info['stations'][-1]['label']
    split=refs['split']
    require((label,split,info['stages_sha256'])==approved,'确认后装夹计划已变化')
    master,extra,ops=_locate(part,nx,refs)
    session=nx.Session.GetSession()
    setup=part.CAMSetup
    require(session.Parts.Work.Tag==part.Tag==session.Parts.Display.Tag,'当前部件变化')
    prefix=_prefix(setup,nx,ops[:split])
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XCTOOL 换向追加 '+label)
    try:
        setup.MoveObjects(nx.CAM.CAMSetup.View.ProgramOrder,[extra],master,nx.CAM.CAMSetup.Paste.Inside)
        _,_,_,bound,selected,snapshot,before=datum._bound_recalculation(part,nx,handoff=task)
        require(bound['info']==info and refs['folder']==bound['folder'],'现场账本切换')
        require([o.Tag for o in selected]==[o.Tag for o in ops],'换向后工序顺序不一致')
        datum._check_recalculation(part,nx,selected,bound)
        book=ledger.current_review(part,nx)
        require(book.verified and book.batches==(refs['folder'].name,),
                '工件、刀位与原始账本无法绑定 · '+' / '.join(getattr(book,'reasons',())))
        _rebuild(setup,selected,refs)
        require(session.Parts.Work.Tag==part.Tag==session.Parts.Display.Tag and snapshot()[1]==before
                and prefix==_prefix(setup,nx,selected[:split]),'前序刀位或工序关联已改变')
        datum._check_recalculation(part,nx,selected,bound)
        require(_catalog(part,nx,root,task)['info']==info,'重算期间批次数据发生改变')
    except Exception as exc:
        session.UndoToMark(mark,None)
        session.DeleteUndoMark(mark,None)
        _locate(part,nx,refs)
        require(prefix==_prefix(setup,nx,ops[:split]),'换向回退未核实，勿保存或加工')
        raise ValueError('换向追加已回退 · '+str(exc)) from exc
    return label,len(ops)-split
