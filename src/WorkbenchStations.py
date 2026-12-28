"""Allocate program groups by physical support, never by count of tool vectors."""
import math
import re
from itertools import groupby
import WorkbenchLabels as names

ID='XC_GROUP_ID'
SUPPORT='XC_STATION_SUPPORT'
Z=(0.,0.,1.)


def attribute(obj,key):
    try:return obj.GetStringUserAttribute(key,-1)
    except Exception:return ''


def identity(group):
    return attribute(group,ID) or group.Name


def direction(axis):
    if (not isinstance(axis,(list,tuple)) or len(axis)!=3 or
            any(type(x) not in (int,float) for x in axis)):
        raise ValueError('装夹支承方向必须为单位矢量')
    try:v=tuple(map(float,axis))
    except OverflowError as exc:raise ValueError('装夹支承方向溢出') from exc
    length=math.hypot(*v)
    if not math.isfinite(length) or abs(length-1.)>1.e-6:raise ValueError('装夹支承方向必须为单位矢量')
    return v


def stored(group):
    raw=attribute(group,SUPPORT)
    return direction([float(x) for x in raw.split(',')]) if raw else None


def _tag(group,nx,logical,axis=None):
    group.SetUserAttribute(ID,-1,logical,nx.Update.Option.Now)
    if axis is not None:
        group.SetUserAttribute(SUPPORT,-1,','.join(format(v,'.15g') for v in axis),nx.Update.Option.Now)


def _title(group,uf,title):
    if group.Name!=title:uf.Obj.SetName(group.Tag,title)
    if group.Name!=title:raise ValueError('NX 未保留装夹名称 '+title)


def start(ctx,nx):
    root=ctx['program']
    _tag(root,nx,root.Name)
    ctx['xc_program_root']=root
    ctx['program']=select(ctx,nx,Z)
    return ctx


def select(ctx,nx,support,expected=None):
    """Consult NX membership so a rolled-back operation cannot leave a stale reference."""
    root=ctx['xc_program_root']
    axis=direction(support)
    groups=list(root.GetMembers())
    last=stored(groups[-1]) if groups else None
    if groups and (last is None or attribute(groups[-1],ID)!=names.station('',len(groups),last).partition('（')[0]):
        raise ValueError('自动程序组出现来源不明的成员')
    same=last is not None and math.dist(axis,last)<1.e-6
    vacant=bool(groups and not same and not groups[-1].GetMembers())
    ordinal=len(groups)+(0 if same or vacant else 1)
    if expected is not None and (type(expected) is not int or ordinal!=expected):
        raise ValueError('实际装夹次数与计划不一致')
    if same:return groups[-1]
    # Re-visiting an earlier support after remounting is a new physical setup.
    key=names.station('',ordinal,axis).partition('（')[0]
    if vacant:
        # The initial slot may have no retained operations after a rollback.
        _tag(groups[-1],nx,key,axis)
        return groups[-1]
    group=ctx['setup'].CAMGroupCollection.CreateProgram(root,'mill_planar','PROGRAM',
            nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,key)
    _tag(group,nx,key,axis)
    return group


def layout(rows):
    result=[]
    seen=set()
    for tag,chunk in groupby(rows,key=lambda v:v[0]):
        if tag in seen:raise ValueError('装夹顺序不连续，无法保证原刀路次序')
        seen.add(tag)
        result.append((tag,[item[1] for item in chunk]))
    return result


def _legacy_title(title,occupied):
    """Keep the original single-level program tree and the physical OP ordinal."""
    base,sep,detail=title.partition('（')
    for n in range(1,100):
        candidate=base+('' if n==1 else '_%02d'%n)+sep+detail
        if n>1 and len(candidate.encode('utf8'))>31:
            candidate=base+('%02d'%n)+sep+detail
        if candidate.upper() not in occupied and len(candidate.encode('utf8'))<=31:
            occupied.add(candidate.upper())
            return candidate
    raise ValueError('无法分配唯一的装夹名称 '+title)


def _preview_setup(part):
    """Read the current setup without creating a CAM session or group."""
    try:
        setup=part.CAMSetup if part is not None else None
    except Exception as exc:
        # A new NX part can throw when no CAMSetup exists. AskSetup applies
        # only to the active work part. Never turn another read error into an
        # apparently unused name or create a CAM session just for a preview.
        import sys
        nx=sys.modules.get('NXOpen')
        if nx is None or not isinstance(exc,nx.NXException):
            raise
        import NXOpen.UF
        work=nx.Session.GetSession().Parts.Work
        if work is None or work.Tag!=part.Tag or int(nx.UF.UFSession.GetUFSession().Setup.AskSetup())!=0:
            raise
        setup=None
    return setup if setup is not None and getattr(setup,'Tag',None)!=0 else None


class PreviewNames:
    """Project the publisher's names from a read-only snapshot of the existing tree."""
    def __init__(self,part,*,chains=False):
        setup=_preview_setup(part)
        self.operations=tuple(o.Name for o in setup.CAMOperationCollection) if setup is not None else ()
        self.groups={g.Name.strip().upper() for g in setup.CAMGroupCollection} if setup is not None else set()
        # The chains flag is retained for old callers. All routes need the
        # same display namespace, even when no chain nodes are generated.

    @property
    def occupied(self):
        return self.groups.union(name.strip().upper() for name in self.operations)

    def station(self,ordinal,support=None):
        # No mutable counter. A second view of the same indexed setup must
        # return the same label. Only a remount changes the physical ordinal.
        return _legacy_title(names.station('',ordinal,support),self.occupied)

    def program(self):
        return _legacy_title('XC_PROGRAM（加工程序）',self.occupied)

    def legacy_operations(self,operations):
        import WorkbenchProcess as process
        keys=[op['name'] for op in operations]
        if any(not isinstance(key,str) or not key.strip() for key in keys):
            raise ValueError('计划工序缺少原始标识')
        return process.titles(keys,dict(zip(keys,operations)),{},self.occupied)

    def chain_sections(self,sections,operations):
        occupied=self.occupied.union(name.upper() for name in operations).union(operations.values())
        return {key:(_legacy_title('CHAIN_%02d（孔工艺链）'%i,occupied),sections[key][1])
                for i,key in enumerate((key for key in operations if key in sections),1)}


def legacy_preview(part,*,chains=False):
    return PreviewNames(part,chains=chains).station(1)


def has_chains(receipt):
    """Only the legacy generator emits these subgroups. Never infer a setup from a chain."""
    return isinstance(receipt,dict) and (bool(receipt.get('hole_sequence_verification')) or
            any(isinstance(c,dict) and c.get('kind') in ('hole_sequence_program','hole_entry_sequence')
                for c in receipt.get('created') or ()))


def chain_layout(part,nx,protected,receipt,new):
    """Read the legacy tree without moving its direct operations or sequence children."""
    view=nx.CAM.CAMSetup.View.ProgramOrder
    root=part.CAMSetup.GetRoot(view)
    created={int(c['tag']):c for c in receipt['created']}
    programs=[t for t,c in created.items() if c['kind']=='PROGRAM']
    children={t for t,c in created.items() if c['kind']=='hole_sequence_program'}
    if (len(created)!=len(receipt['created']) or len(programs)!=1 or not children or
            (children|set(programs))&(set(protected)|{root.Tag})):
        raise ValueError('孔工艺链缺少独立的新程序组')
    program=next((g for g in root.GetMembers() if g.Tag==programs[0]),None)
    if (not program or program.GetParent().Tag!=root.Tag or program.Name!=created[program.Tag]['name']
            or stored(program) is not None):
        raise ValueError('孔工艺链的顶层程序与创建记录不符')
    verified={v['source_binding_sha256']:v for v in receipt['hole_sequence_verification']}
    if len(verified)!=len(receipt['hole_sequence_verification']) or len(verified)!=len(children):
        raise ValueError('孔工艺链验证数量不符')
    specs=receipt['operations']
    ordered=[]
    chains=[]
    for item in program.GetMembers():
        if item.Tag in new:
            if (item.GetParent(view).Tag!=program.Tag or created[item.Tag]['kind']=='hole_entry_sequence'
                    or created[item.Tag]['kind']!=specs[len(ordered)]['kind']):
                raise ValueError('工序不属于当前顶层程序')
            ordered.append(item)
            continue
        if (item.Tag not in children or item.Name!=created[item.Tag]['name'] or
                item.GetParent().Tag!=program.Tag or stored(item) is not None):
            raise ValueError('孔工艺链子组归属不明')
        children.remove(item.Tag)
        steps=list(item.GetMembers())
        rows=specs[len(ordered):len(ordered)+3]
        if len(steps)!=3 or len(rows)!=3:raise ValueError('孔工艺链不完整')
        digest=rows[0]['hole_sequence_id']
        proof=verified.pop(digest,{})
        if (not re.fullmatch('[a-f0-9]{64}',digest) or item.Name!='XC_CHAIN_'+digest[:16].upper()
                or proof.get('ok') is not True or proof.get('program_order')!=[o.Name for o in steps]
                or len(proof.get('created',()))!=3):
            raise ValueError('孔工艺链绑定或顺序不符')
        # This adapter only accepts the sealed 11/12/17 source sequence.
        # A different process code would misname a shared SPOT_DRILLING step.
        for i,(op,row,actual) in enumerate(zip(steps,rows,proof['created'])):
            code=(11,12,17)[i]
            if (op.Tag not in new or op.GetParent(view).Tag!=item.Tag or
                    created[op.Tag]['kind']!='hole_entry_sequence' or row['kind']!='hole_entry_sequence' or
                    row['source_fields']['raw_fields']['process_type'] not in (code,str(code)) or
                    row['entry_index']!=i or row['hole_sequence_id']!=digest or
                    row['entry_parent_tags']['program_tag']!=item.Tag or
                    actual['parents']['program_tag']!=item.Tag or actual['operation_tag']!=op.Tag or
                    actual['operation_name']!=op.Name or actual['spec_id']!=row['id']):
                raise ValueError('孔工艺链工序与验证记录不符')
        ordered.extend(steps)
        chains.append((item,[op.Name for op in steps]))
    if (children or verified or len(ordered)!=len(new) or {o.Tag for o in ordered}!=new or
            len({o.Name for o in ordered})!=len(ordered) or [o.Name for o in ordered]!=[r['name'] for r in specs]
            or any(created[o.Tag]['name']!=o.Name for o in ordered)):
        raise ValueError('加工程序与生成工序顺序不符')
    return program,ordered,chains


def publish_chains(part,nx,uf,ops,protected,receipt,mapping):
    program,ordered,chains=chain_layout(part,nx,protected,receipt,{o.Tag for o in ops})
    if [o.Tag for o in ordered]!=[o.Tag for o in ops]:raise ValueError('孔工艺链次序变化')
    fresh={program.Tag}|{g.Tag for g,_ in chains}
    occupied={g.Name.strip().upper() for g in part.CAMSetup.CAMGroupCollection if g.Tag not in fresh}
    occupied.update(o.Name.strip().upper() for o in part.CAMSetup.CAMOperationCollection)
    occupied.update(mapping.values())
    def title(group,base):
        row=dict(id=group.Name,label=_legacy_title(base,occupied))
        _tag(group,nx,row['id'])
        _title(group,uf,row['label'])
        return row
    station=title(program,names.station('',1))
    station.update(ordinal=1,support=None,operations=[o.Name for o in ops],chains=[
        dict(title(child,'CHAIN_%02d（孔工艺链）'%i),operations=keys)
        for i,(child,keys) in enumerate(chains,1)])
    return dict(program=None,stations=[station])


def operation_reservations(setup,prior_operations,protected):
    """Read protected group names in the current session. Never persist NX tags."""
    used={name.strip().upper() for name in prior_operations}
    if protected:
        used.update(g.Name.strip().upper() for g in setup.CAMGroupCollection if g.Tag in protected)
    return used


def publish(part,nx,uf,ops,protected=(),*,new_labels=()):
    """Only name program groups entirely owned by the current batch."""
    view=nx.CAM.CAMSetup.View.ProgramOrder
    parents={op.Tag:op.GetParent(view) for op in ops}
    lookup={g.Tag:g for g in parents.values()}
    ordered=layout([(parents[o.Tag].Tag,o.Name) for o in ops])
    if not ordered:raise ValueError('装夹下无工序')
    by_name={op.Name:op.Tag for op in ops}
    if len(by_name)!=len(ops) or len(parents)!=len(ops):raise ValueError('工序名或对象重复')
    root_view=part.CAMSetup.GetRoot(view)
    root=None
    cases=[]
    for tag,keys in ordered:
        g=lookup[tag]
        if tag in protected:raise ValueError('不能重命名既有装夹')
        if tag==root_view.Tag:raise ValueError('不能重命名 NX 根节点')
        if [o.Tag for o in g.GetMembers()]!=[by_name[k] for k in keys]:
            raise ValueError('程序组存在非本批工序或顺序变化 '+g.Name)
        parent=g.GetParent()
        if root is None:root=parent
        if parent.Tag!=root.Tag:raise ValueError('装夹来自不同程序组')
        axis=stored(g)
        if parent.Tag!=root_view.Tag and attribute(parent,ID) and (axis is None or
                attribute(g,ID)!=names.station('',len(cases)+1,axis).partition('（')[0]):
            raise ValueError('自动装夹支承或序号不一致')
        cases.append((g,keys,axis))
    program=None
    occupied=operation_reservations(part.CAMSetup,new_labels,protected)
    occupied.update(o.Name.strip().upper() for o in part.CAMSetup.CAMOperationCollection)
    if root.Tag==root_view.Tag:
        tags=[t for t,_ in ordered]
        if [g.Tag for g in root.GetMembers() if g.Tag in lookup]!=tags:
            raise ValueError('装夹顺序与顶层程序不符')
        occupied.update(g.Name.strip().upper() for g in root.GetMembers() if g.Tag not in lookup)
    else:
        if root.Tag in protected:raise ValueError('不能重命名既有程序组')
        if root.Tag not in {g.Tag for g in root_view.GetMembers()}:raise ValueError('加工程序不在顶层')
        if [g.Tag for g in root.GetMembers()]!=[t for t,_ in ordered]:
            raise ValueError('程序组与装夹顺序不符，保留原有工程')
        logical=identity(root)
        _tag(root,nx,logical)
        occupied.update(g.Name.strip().upper() for g in root_view.GetMembers() if g.Tag!=root.Tag)
        title=_legacy_title('XC_PROGRAM（加工程序）',occupied)
        _title(root,uf,title)
        program=dict(id=logical,label=title)
    groups=[]
    for i,(g,keys,axis) in enumerate(cases,1):
        key=identity(g)
        title=names.station(key,i,axis)
        title=_legacy_title(title,occupied)
        _tag(g,nx,key,axis)
        _title(g,uf,title)
        groups.append(dict(id=key,ordinal=i,label=title,support=axis,operations=keys))
    return dict(program=program,stations=groups)


def _trace(info):
    """Reconcile physical supports and per-operation axes. Never count axes as mounts."""
    from WorkbenchFixedReport import setup_label
    groups=info['stations']
    keys=info['operations']
    if (not groups or not keys or len(set(keys))!=len(keys) or set(info['labels'])!=set(keys)
            or [k for g in groups for k in g['operations']]!=keys):
        raise ValueError('装夹未完整覆盖工序')
    names=list(info['labels'].values())+[g.get('label') for g in groups]
    if info.get('program'):names.append(info['program'].get('label'))
    for g in groups:
        if 'chains' not in g:continue
        if (not g['chains'] or len(groups)!=1 or info.get('program') is not None or g.get('support') is not None):
            raise ValueError('孔工艺链的装夹结构不符')
        ids={g['id']}
        end=0
        for i,chain in enumerate(g['chains'],1):
            rows=chain['operations']
            if (not re.fullmatch('XC_CHAIN_[A-F0-9]{16}',chain['id']) or chain['id'] in ids or
                    not re.fullmatch(r'CHAIN_%02d(?:_[0-9]{2})?（孔工艺链）'%i,chain['label']) or
                    len(rows)!=3 or rows[0] not in keys[end:]):
                raise ValueError('孔工艺链标识、成员或次序不符')
            end=keys.index(rows[0],end)+3
            if keys[end-3:end]!=rows:raise ValueError('孔工艺链工序不连续')
            names.append(chain.get('label'))
            ids.add(chain['id'])
    if (any(not isinstance(n,str) or not n.strip() for n in names) or
            len({n.strip().casefold() for n in names})!=len(names)):
        raise ValueError('程序、装夹或工序名称缺失或重复')
    owner={}
    for i,g in enumerate(groups,1):
        # Older display-only receipts lacked both program and station ordinals.
        ordinal=g.get('ordinal',i if 'program' not in info else None)
        if type(ordinal) is not int or ordinal!=i or not g['operations']:raise ValueError('装夹序号或工序为空')
        support=direction(g['support']) if g.get('support') is not None else None
        if (info.get('station_review') or info.get('fixed_axis')) and support is None:
            raise ValueError('装夹支承方向缺失')
        for k in g['operations']:owner[k]=(i,support)
    axes={}
    if info.get('fixed_axis'):
        report=info['fixed_axis']
        steps=report['steps']
        if [s['name'] for s in steps]!=keys:raise ValueError('定轴工序顺序与装夹不一致')
        axes={s['name']:s['axis'] for s in steps}
        if [a for a,_ in groupby(axes.values())]!=report['setups']:
            raise ValueError('定轴方向顺序变化')
    def record_axis(n,axis):
        # Use the same precision as the fixed-axis report. NX may round a
        # component to the other signed zero when writing a six-digit label.
        label=axes.setdefault(n,setup_label(axis))
        expected=setup_label(axis,label.partition(' ')[0])
        if label.replace('-0.000000','+0.000000')!=expected.replace('-0.000000','+0.000000'):
            raise ValueError('转位刀轴与定轴记录不一致 '+n)
    if 'station_review' in info:
        rows=info['station_review']
        if [n for r in rows for n in r['operations']]!=keys:raise ValueError('装夹复核未按顺序覆盖工序')
        guards={}
        for r in rows:
            i=r['station']
            if type(i) is not int or not r['operations']:raise ValueError('装夹复核的工位无效')
            tag=r['guard_tag']
            if type(tag) is not int or tag<=0 or guards.setdefault(i,tag)!=tag:raise ValueError('同工位支承不一致')
            support=direction(r['support'])
            axis=direction(r['axis'])
            for n in r['operations']:
                station,plate=owner[n]
                if i!=station or plate is None or math.dist(plate,support)>1.e-6:
                    raise ValueError('装夹复核的支承或工序归属变化 '+n)
                record_axis(n,axis)
        if len(set(guards.values()))!=len(guards):raise ValueError('不同装夹共用支承标识')
    elif info.get('index_review'):
        # Legacy hole-index reviews cover only the retained hole operations.
        # Do not infer a missing orientation for stock or rest-milling passes.
        seen=set()
        for r in info['index_review']:
            plate,axis=direction(r['plate']),direction(r['axis'])
            for n in r['operations']:
                if n not in owner or n in seen:raise ValueError('转位工序重复或缺失 '+n)
                seen.add(n)
                support=owner[n][1]
                if support is not None and math.dist(support,plate)>1.e-6:
                    raise ValueError('转位支承与程序组不一致 '+n)
                record_axis(n,axis)
    return axes


def confirm(part,nx,ops,info):
    """Check identity and order after naming or reopening."""
    if 'stations' not in info:return
    _trace(info)
    groups=info['stations']
    view=nx.CAM.CAMSetup.View.ProgramOrder
    index={op.Name:op for op in ops}
    if (set(index)!=set(info['labels'].values()) or len(index)!=len(ops) or
            any(attribute(index[v],'XC_PROCESS_ID')!=k for k,v in info['labels'].items())):
        raise ValueError('工序名或工序标识回读不一致')
    if info.get('production_release') is False:
        from WorkbenchProcess import verify_trial
        for key,label in info['labels'].items():verify_trial(index[label],key)
    owned={op.Tag for op in ops}
    visible=set(index)
    actual=[]
    for group in groups:
        expected=[index[info['labels'][k]] for k in group['operations']]
        if 'chains' in group:
            # Replace a verified run with its real child *in this list only*.
            # The CAM tree is never rearranged to suit the naming receipt.
            parents_by_tag={}
            for chain in reversed(group['chains']):
                pos=group['operations'].index(chain['operations'][0])
                run=expected[pos:pos+3]
                child=run[0].GetParent(view)
                if (child.Name!=chain['label'] or attribute(child,ID)!=chain['id'] or stored(child) is not None
                        or [m.Tag for m in child.GetMembers()]!=[o.Tag for o in run]
                        or any(o.GetParent(view).Tag!=child.Tag for o in run)):
                    raise ValueError('孔工艺链名称、归属或顺序已改变')
                owned.add(child.Tag)
                visible.add(child.Name)
                parents_by_tag[child.Tag]=child.GetParent()
                expected[pos:pos+3]=[child]
            parents=[parents_by_tag[m.Tag] if m.Tag in parents_by_tag else m.GetParent(view) for m in expected]
            g=parents[0]
            if any(p.Tag!=g.Tag for p in parents) or g.GetParent().Tag!=part.CAMSetup.GetRoot(view).Tag:
                raise ValueError('孔工艺链上级程序已改变')
        else:g=expected[0].GetParent(view)
        if (g.Name!=group['label'] or identity(g)!=group['id'] or
                [op.Tag for op in g.GetMembers()]!=[op.Tag for op in expected]):
            raise ValueError('装夹名、工序归属或顺序已改变 '+group['label'])
        axis=stored(g)
        if (axis is None)!=(group.get('support') is None) or (axis is not None and math.dist(axis,group['support'])>1.e-6):
            raise ValueError('装夹支承方向变化')
        owned.add(g.Tag)
        visible.add(g.Name)
        actual.append(g)
    if not info.get('program'):
        tags=[g.Tag for g in actual]
        if [g.Tag for g in part.CAMSetup.GetRoot(view).GetMembers() if g.Tag in tags]!=tags:
            raise ValueError('顶层装夹顺序变化')
    else:
        parent=actual[0].GetParent()
        if (parent.Name!=info['program']['label'] or identity(parent)!=info['program']['id'] or
                parent.Tag not in {n.Tag for n in part.CAMSetup.GetRoot(view).GetMembers()} or
                [n.Tag for n in parent.GetMembers()]!=[g.Tag for g in actual]):
            raise ValueError('加工程序或装夹顺序已经变化')
        owned.add(parent.Tag)
        visible.add(parent.Name)
    # A user can create new objects after publication. Re-read tags and
    # names on this open part before accepting a reopen or recalculation.
    used={n.strip().upper() for n in visible}
    catalog=getattr(part.CAMSetup,'CAMGroupCollection',None)
    if catalog is None:
        # As with P4 display reservations, a flat view is sufficient only
        # when every group belongs to this batch and has no subgroups.
        if (info.get('program') or any(g.get('chains') for g in groups)
                or {g.Tag for g in part.CAMSetup.GetRoot(view).GetMembers()}!={g.Tag for g in actual}):
            raise ValueError('无法核对既有组名称')
        catalog=()
    for collection in (part.CAMSetup.CAMOperationCollection,catalog):
        for obj in collection:
            if obj.Name.strip().upper() in used and obj.Tag not in owned:
                raise ValueError('既有工序或程序组名称冲突 '+obj.Name)


def captions(info):
    """Pair receipt keys with their verified station without changing their order."""
    if not info or not info.get('stations'):return {}
    _trace(info)
    parents={k:c['label']+' / ' for g in info['stations'] for c in g.get('chains',()) for k in c['operations']}
    return {key:g['label']+' / '+parents.get(key,'')+info['labels'][key]+' ['+key+']'
            for g in info['stations'] for key in g['operations']}


def review_names(info,keys):
    """Only a display copy that survived save/reopen can label the validated trial."""
    if not info:
        return ('<p>双语展示副本未核对，以下保留验证原名。装夹和工序以原始记录为准。</p>',{})
    if info.get('operations')!=list(keys):
        raise ValueError('展示副本与验证工序不一致')
    labels=captions(info)
    if not labels:
        raise ValueError('缺少展示副本装夹记录')
    return ('<p><a href="display/XC_VIEW.prt">打开双语副本</a>　'
            '<a href="display/evidence.txt">名称与原标识对照</a>　'
            '<a href="display/parameters.html">逐道参数</a></p>'+html(info),labels)


def html(info):
    from html import escape
    from WorkbenchFixedReport import setup_label
    if 'stations' not in info:return ''
    axes=_trace(info)
    title=(info.get('program') or {}).get('label','加工程序')
    blocks=['<section><b>'+escape(title)+'</b>　·　%d 次装夹'%len(info['stations'])]
    for g in info['stations']:
        plate=setup_label(g['support']).removeprefix('3+2 ') if g.get('support') is not None else '未记录'
        blocks.append('<details open><summary>%s　·　支承 %s　·　%d 道</summary><ol>'%(
            escape(g['label']),escape(plate),len(g['operations'])))
        parents={k:c['label']+' / ' for c in g.get('chains',()) for k in c['operations']}
        for n in g['operations']:
            line=parents.get(n,'')+info['labels'][n]+('　·　刀轴 '+axes[n] if n in axes else '')
            blocks.append('<li>'+escape(line)+'</li>')
        blocks.append('</ol></details>')
    return ''.join(blocks)+'</section>'
