"""Measured cutters for original rows and their individually reviewed stock and rest passes."""
from copy import deepcopy
import hashlib
from pathlib import Path
from typing import NamedTuple

import WorkbenchActions as actions
import WorkbenchCurrent as current
import WorkbenchCsvFrame as frame
import WorkbenchCsvPocket as pocket
import WorkbenchHolders as holders
import WorkbenchProcess as process
import WorkbenchStrategy as strategy
import WorkbenchToolFit as fit
from WorkbenchCurrent import require


class Extra(NamedTuple):
    """One independently sourced operation. Never use a derived pass as another CSV line."""
    name: str
    uid: str
    feature: str
    rule: str
    parent: str
    origin: tuple
    tags: tuple
    values: dict

    @property
    def key(self):return ('aux',self.name)


def _tokens(screen):
    return {k for k in screen.operations if isinstance(k,tuple) and len(k)==2 and k[0]=='aux'}


def _rows(plan,screen):
    rows=frame.ordered(plan)
    cvs=[('CV_%02d_%02d'%(i,j),(row['feature_id'],s['csv_sha256'],s['line']))
         for i,row in enumerate(rows,1) for j,s in enumerate(row['stages'],1)]
    require([key for _,key in cvs]==[v.key for v in screen.tool_schedule],'原表工序与附加工序排程不一致')
    return dict(cvs)


def _checked_extra(step,checked,lib,material):
    """Demand the actual mounted asset and a condition card naming this role, including conditional work."""
    require(isinstance(checked,fit.RealToolFit) and checked.tool_audit is not None,
            'PENDING_EXTRA_TOOL 缺少附加工序实物或刀号回读 '+step.name)
    source=lib.read_source(step.uid)
    require(source['sourcekind']=='flat' and not fit._test_only(source),'附加工序禁止使用试算刀具')
    issues=checked.reasons(source,required_flute_mm=step.values['depth'])
    require(not issues,step.name+' 实刀待核 '+' / '.join(issues))
    require(checked.operation_readback is None,'附加工序必须独立回读，禁止借用原表工序回执')
    expected=dict(name=step.name,feature_id=step.feature,tool_id=step.uid,**step.values)
    if step.rule:expected['rule']=step.rule
    if step.parent:expected['after_finish' if step.rule=='REST_CORNER' else 'derived_from']=step.parent
    for record in (checked.operation,checked.conditions[step.uid][1]):
        require(fit._text(record.get('material'))==fit._text(material) and
                all(record.get(k)==v and (not fit._number(v) or fit._number(record[k]))
                    for k,v in expected.items()) and
                all(record.get(k)==expected.get(k) for k in ('rule','derived_from','after_finish')),
                '附加工序、父工序、来源或实际工况不符 '+step.name)
    return checked


def _stock_height(plan):
    import xc_setup_binding as binding
    cfg=plan['config']
    setup=cfg['setup_binding']
    blank=setup['blank']
    box=plan['analysis']['bounds']
    dims=binding.offsets(setup)
    require(blank['kind'] in ('auto_block','geometry') and setup['clearance'] and setup['body']['bounds']==box
            and all(fit._number(dims.get(k)) and dims[k]>=0 for k in binding.AXES)
            and dims['NegativeZ']==cfg['stock_bottom']==0 and dims['PositiveZ']==cfg['stock_top']
            and max(dims[k] for k in binding.AXES[:4])==cfg['stock_side']
            and max(cfg['stock_top'],cfg['stock_side'])>0,'毛坯外形或可加工方向未确认')
    for i,x in enumerate(box):
        offset=dims[binding.AXES[(i%3)*2+(i>=3)]]
        require(abs(blank['bounds'][i]-x- (offset if i>=3 else -offset))<1.e-6,'毛坯外形与工件不符')
    value=blank['bounds'][5]-box[2]
    require(fit._number(value) and value>0 and abs(plan['analysis']['size'][2]-(box[5]-box[2]))<1.e-6,
            '毛坯开粗高度待核')
    return value


def _corner_pass(plan,row,parent,sources,ordinal):
    import WorkbenchSlotCorner as corner
    trial=corner.select(plan,row,sources)
    if not trial:return None
    local=corner.parameters(plan['config'],trial)
    stage=row['stages'][-1]
    tool=trial['tool']
    require(tool['selected_id']!=parent.uid and parent.feature==row['feature_id'] and
            parent.name=='REST_FLOOR_%02d'%ordinal and trial['floor'] in parent.tags
            and len(set(trial['corners']))==2 and set(trial['corners'])<=set(parent.tags)-{trial['floor']},
            '清根必须有同一底面、两端角和独立刀具')
    values=dict(subtype='CAVITY_MILL',depth=row['dimensions']['depth_mm']+local['stock_top'],
                rpm=local['spindle_rpm'],feed=local['cut_feed'],approach_feed=local['approach_feed'],
                retract_feed=local['retract_feed'],stepdown=local['depth_per_cut'],stepover=local['stepover'],
                ramp_deg=1.,allowance=0.,row_sha256=stage['row_sha256'])
    return Extra('REST_CORNER_%02d'%ordinal,tool['selected_id'],parent.feature,'REST_CORNER',
                 parent.name,parent.origin,(trial['floor'],),values)


def _corner_transitions(plan,rows,steps):
    """A P4 transition is not an extra cutter only when the projected pair owns both inside arcs."""
    transitions=plan['process_lookup'].get('transitions',[])
    if not transitions:return
    faces={f['tag']:f for f in plan['analysis']['faces']}
    owners={}
    for item in steps:
        if item.rule!='REST_CORNER':continue
        row,=[r for r in rows if r['feature_id']==item.feature]
        tags=[t for t in row['dimensions']['side_face_tags'] if faces[t]['uf_type']==16]
        require(len(tags)==2 and not set(tags).intersection(owners),'清根圆角归属不唯一')
        for t in tags:owners[t]=(item.feature,row['dimensions']['inner_radius_mm'])
    require(len(transitions)==len(owners) and {t['face_tag'] for t in transitions}==owners.keys(),
            '原表区域含未核实的过渡面或清根归属不完整')
    for t in transitions:
        owner,radius=owners[t['face_tag']]
        require(t.get('parent_ids')==[owner] and t.get('rule')=='XC-concave_round' and t.get('level')=='P4'
                and t.get('trimmed') is False and t.get('execution_ready') is False
                and fit._number(t.get('size_mm')) and abs(t['size_mm']-radius)<1.e-6
                and [v['subtype'] for v in t['stages']]==['REST_MILLING','FIXED_CONTOUR'],
                '过渡面半径、来源或加工角色与已核实的槽端清根不符')


def _project(plan,screen,lib):
    """Use the same selectors as Original, Regions and SlotCorner. No name-based replacement."""
    import WorkbenchP4 as p4,WorkbenchRegions as regions
    import WorkbenchP4Batch as jobs
    cfg=plan['config']
    lookup=plan['process_lookup']
    rows=frame.ordered(plan)
    cvs=_rows(plan,screen)
    def cutter(tool):
        require(tool and tool.get('selected_id') and not fit._test_only(tool),'缺少独立的原库实刀')
        uid=tool['selected_id']
        raw=lib.read_source(uid)
        require(all(tool[k]==raw[k] for k in ('name','dimensions_mm','sourcekind','sha256'))
                and Path(tool['source']).resolve()==Path(raw['source']).resolve(),'额外刀具来源或规格已变化')
        return uid
    def finish(row,i,uid):
        name='REST_FLOOR_%02d'%i
        parent='CV_%02d_%02d'%(i,len(row['stages']))
        key=cvs[parent]
        last=row['stages'][-1]
        source=screen.operations[key].operation
        require(last['process_type']=='503' and source['tool_id']==uid,'底侧精修与末道原表刀不符')
        values={k:source[k] for k in ('subtype','rpm','feed','stepdown','stepover')}
        values.update(depth=row['dimensions']['depth_mm'],row_sha256=last['row_sha256'],wall_stock=0.,floor_stock=0.)
        return Extra(name,uid,row['feature_id'],'',parent,key,tuple(row['face_tags']),values)
    if not jobs.bound_frames(plan):
        require(isolated(plan),'附加工序未绑定完整独立型腔')
        candidates=frame.bound_finishes(plan,rows)
        for i,(row,spec) in enumerate(zip(rows,candidates,strict=True),1):
            item=finish(row,i,spec['tool'])
            require((spec['name'],spec['derived_from'],spec['feature'],tuple(spec['face_tags']))==
                    (item.name,item.parent,item.feature,item.tags),'独立精修来源冲突')
            yield item
        return
    require(not pocket.independent(plan) and not frame.pending(lookup)
            and not plan['analysis'].get('unclassified_surface_tags') and
            all(not r.get('thread_data') and r['kind'] in ('rounded_rectangular_pocket','open_pocket','capsule_slot')
                for r in rows),'整件仍有未核对的附加工序')
    depth=_stock_height(plan)
    job=regions.plan(plan)
    if job:
        require(not any(job.get(k) for k in ('slots','reliefs','surfaces','ball')) and
                list(map(tuple,job['axes']))==[(0.,0.,1.)],'区域加工仍有转位或未核对的用刀')
    def mill(name,tool,feature,rule,*,tags=(),mode='rough'):
        uid=cutter(tool)
        d=tool['dimensions_mm']['D']
        values=dict(subtype=p4.mill_template(mode)[1],depth=depth,rpm=cfg['spindle_rpm'],
                    feed=cfg['cut_feed'],approach_feed=cfg['approach_feed'],retract_feed=cfg['retract_feed'],
                    stepdown=min(cfg['depth_per_cut'],d*.4))
        if mode=='rough':
            allowance=min(.25,cfg['finish_allowance']) if name=='SRC_STOCK' and job else 0.
            values.update(stepover=min(cfg['stepover'],d*.4),ramp_deg=1.,allowance=allowance)
        return Extra(name,uid,feature,rule,'',(),tuple(tags),values)
    general=job['rough'] if job else p4.stock_tool(lookup['tool_library'],plan['analysis']['size'][2])
    yield mill('SRC_STOCK',general,'STOCK','XC-STOCK')
    if not job:
        require(not lookup.get('transitions'),'原表外过渡需独立工序证据')
        return
    if job['top']:yield mill('REST_TOP',job['finish'],'FACE','REST_TOP',tags=job['top'])
    if job['walls']:yield mill('REST_WALLS',job['finish'],'EXTERIOR','REST_WALL',tags=job['walls'],mode='steep_finish')
    corners=[]
    for i,row in enumerate(rows,1):
        stage=row['stages'][-1]
        f=stage['parameter_source']
        if stage['process_type']!='503' or all(float(f[k])==0. for k in ('side_stock','floor_stock')):continue
        uid=screen.operations[cvs['CV_%02d_%02d'%(i,len(row['stages']))]].operation['tool_id']
        source=lib.read_source(uid)
        parent=finish(row,i,uid)
        yield parent
        item=_corner_pass(plan,row,parent,{stage.get('equivalent',{}).get('target',stage['tool']):source},i)
        if item:
            corners.append(item)
            yield item
    _corner_transitions(plan,rows,corners)


def additional(plan,screen,*,preview=False):
    """Freeze the dedicated operation cards alongside the original rows without serializing site data."""
    tokens=_tokens(screen)
    old=getattr(screen,'extra_snapshot',None)
    if not tokens and old is None:return ()
    import WorkbenchMatch as match
    ref=plan['workbench_binding']['resources']['tool_library']
    match.checked(ref)
    lib=screen.mapping.target().lib
    steps=tuple(_project(plan,screen,lib))
    require(steps and len(steps)==len(tokens) and tokens=={step.key for step in steps},
            '附加工序缺少独立证据或存在排程外装配')
    pairs=[(v.selected_id,screen.operations[v.key]) for v in screen.tool_schedule]
    for step in steps:
        checked=_checked_extra(step,screen.operations[step.key],lib,plan['process_lookup']['context']['material'])
        pairs.append((step.uid,checked))
    screen._consistent(pairs)
    snapshot=steps,{s.key:vars(screen.operations[s.key]) for s in steps}
    if preview and old is None:screen.extra_snapshot=deepcopy(snapshot)
    else:require(old==snapshot,'装配、工况或附加工序与预览不一致')
    return steps


def ordered_keys(screen,steps):
    keys=[v.key for v in screen.tool_schedule]
    return [s.key for s in steps if s.name=='SRC_STOCK']+keys+[s.key for s in steps if s.name!='SRC_STOCK']


def selected_tools(screen,steps):
    return {screen.operations[k].operation['tool_id']:screen.operations[k] for k in ordered_keys(screen,steps)}


def sequence(plan,screen,steps,names):
    """Identify every native operation including omitted conditionals. Never align by cutter names."""
    csv=_rows(plan,screen)
    extra={s.name:s for s in steps}
    require(len(names)==len(set(names)) and set(names)<=csv.keys()|extra.keys(),'工序重复或超出实装排程')
    expected=[s.name for s in steps if s.name=='SRC_STOCK']+list(csv)
    expected.extend(s.name for s in steps if s.name!='SRC_STOCK' and s.name in names)
    require(expected==names,'毛坯、原表和附加工序的数量或顺序不符')
    for index,name in enumerate(names):
        step=extra.get(name)
        if step and step.parent:
            require(step.parent in names[:index] and (step.rule!='REST_CORNER' or names[index-1]==step.parent),
                    '附加工序缺少已核实的父工序 '+name)
    return [(extra[n].key,extra[n]) if n in extra else (csv[n],None) for n in names]


def verify_result(plan,screen,steps,names,result,*,primary):
    import WorkbenchRecut as rest,WorkbenchRegions as regions
    sequence(plan,screen,steps,names)
    cvs=_rows(plan,screen)
    original=result['csv_frame']['steps']
    require(not result.get('rows') and not result.get('stock_error') and not result.get('repair')
            and not result.get('csv_pending') and not result.get('unavailable') and
            [v['name'] for v in original]==list(cvs),'原表有缺项或额外未核实工序')
    entries=([result['stock']] if result.get('stock') else [])+list(result.get('auxiliary',[]))
    require([e['name'] for e in entries]==[n for n in names if n not in cvs],'附加工序回执顺序或数量不符')
    by_name={v['name']:v for v in original+entries}
    for step in steps:
        if step.name not in by_name:
            require(step.name!='SRC_STOCK' and (primary or result.get('regions')),'原表派生工序未完成 '+step.name)
            continue
        ev=by_name[step.name]
        require(ev['tool']==step.uid and not ev.get('error') and not ev.get('rolled_back')
                and not fit._test_only(ev) and rest.valid(ev),'附加工序回执或刀具不符 '+step.name)
        if step.name=='SRC_STOCK':
            require(ev is result['stock'] and ev.get('retained',True) is True,'开粗没有保留')
            continue
        require(not primary and ev.get('retained') is True and 'source' not in ev
                and tuple(ev['axis'])==(0.,0.,1.) and ev['face_tags']
                and len(set(ev['face_tags']))==len(ev['face_tags'])
                and set(ev['face_tags'])<=set(step.tags),'附加工序区域、方向或来源不符')
        if step.parent:
            parent=by_name[step.parent]
            require(ev['feature']==step.feature==parent['feature'] and set(step.tags)==set(ev['face_tags']),
                    '补加工工序面集或归属变化')
            if step.rule=='REST_CORNER':
                require(ev['after_finish']==step.parent and parent['actual']['area']==list(step.tags)
                        and parent['actual']['auto_wall'] and not parent['actual']['walls_only']
                        and ev['center_feed']==step.values['feed'] and not ev.get('derived_from'),
                        '清根前序、底面或刀心进给变化')
            else:
                require(ev['derived_from']==step.parent and parent['tool']==ev['tool']
                        and not ev.get('after_finish') and regions.closes_allowance(result,parent),
                        '底侧精修复用刀、父工序或余量复核不符')
    return list(cvs)


def native_source(op,step,screen,*,before_region_stamp=False):
    """Read tags written by existing P4.bind and CsvFrame.configure builders."""
    def read(k):return process.attr(op,k)
    require(process.identity(op)==step.name,'附加工序标识不符')
    if step.rule:
        require(read('XC_P4_FEATURE')==step.feature and read('XC_P4_RULE')==step.rule,
                '开粗或清根工序来源不符 '+step.name)
    else:
        use,=[u for u in screen.tool_schedule if u.key==step.origin]
        # Regions.stamp writes the parent name only after the final IPW verification.
        parent=read('XC_FINISH_PARENT')
        require((parent==step.parent or (before_region_stamp and not parent)) and
                all(read('XC_PARENT_'+k)==v for k,v in dict(TABLE=use.key[1],FEATURE=step.feature,
                    LINE=str(use.key[2]),HASH=use.row_sha256,TEMPLATE=use.native_sha256,TOOL=step.uid).items()),
                '派生精修缺少原表父行或来源变化 '+step.name)


def check_conditions(record,checked,name,step=None):
    op=checked.operation
    require(record.get('tool_id')==op['tool_id'] and record.get('subtype')==op['subtype']
            and fit._metric(record) and not fit._test_only(record),'刀具、单位或子类型不符 '+name)
    for k in ('rpm','feed','stepdown','stepover'):
        require(fit._number(record.get(k)) and record[k]==op[k],'实刀工况回读不符 '+name+' '+k)
    if step is not None:
        for k in ('approach_feed','retract_feed','allowance','wall_stock','floor_stock'):
            if k in step.values:
                require(fit._number(record.get(k)) and record[k]==step.values[k],
                        '附加工序有效参数与工况不符 '+name+' '+k)
        if step.rule=='REST_CORNER':
            require(record.get('builder')=='CavityMillingBuilder' and record.get('ipw_check') is True
                    and record.get('collision_check') is True
                    and all(fit._number(record.get(k)) and record[k]==0 for k in ('wall_stock','floor_stock')),
                    '清根在制品、干涉检查或实际余量未核实')


def reference_tool(api,op,previous):
    """A 303 source operation points to the actual preceding cutter, even after tags change."""
    import complex_cam as cc
    view=api.nx.CAM.CAMSetup.View.MachineTool
    with cc._core._builder(api.part.CAMSetup.CAMOperationCollection.CreateBuilder(op)) as builder:
        require(builder.ReferenceTool.Tag==previous.GetParent(view).Tag,'清角参考刀与原表前道父刀不一致')


def verify_reserved(api,selected,mounts,tools,used,library,reopened):
    """Conditional cutters are real assemblies even when no toolpath needed them."""
    import WorkbenchToolAudit as audit
    for uid in selected.keys()-used.keys():
        group,=[g for g in api.part.CAMSetup.CAMGroupCollection
                if getattr(g,'Name',None)==tools[uid]['name'] and holders.source_id(g)==uid]
        site=mounts[uid]
        checked=selected[uid]
        api.review._check_assembly(api,uid,checked)
        plan=checked.assemblies[uid]['plan']
        source=library.read_source(uid)
        rec=audit.inspect(api.part,api.nx,group,source,site['number'],plan)
        require((reopened or int(group.Tag)==tools[uid]['tag']) and int(group.Tag) not in used.values()
                and not checked.reasons(source) and rec['selected_id']==uid
                and rec['holder']==site['holder'] and rec['holder_readback']==tools[uid]['assembly']['holder']
                and fit._holder_matches(fit._holder_profile(plan),rec['holder_readback'])
                and rec['flute']==site['flute'] and rec['diameter']==site['diameter']
                and all(type(rec[k]) is int and rec[k]==site['number'] for k in fit._REGISTERS),
                '备选清根刀或刀柄回读失败')


def isolated(plan):
    """Only the existing full-volume proof can exclude a separate stock pass."""
    import xc_setup_binding as setup
    binding=plan['config'].get('setup_binding',{})
    blank=binding.get('blank') or {}
    if blank.get('kind')!='auto_block' or not binding.get('clearance'):return False
    offsets=setup.offsets(binding)
    if not offsets or any(not fit._number(offsets.get(k)) or offsets[k]!=0 for k in setup.AXES):return False
    lookup=plan['process_lookup']
    rows=frame.selection(lookup)
    return bool(pocket.independent(plan) and rows and len(rows)+1==len(lookup['items'])
                and not lookup.get('transitions') and not frame.pending(lookup)
                and not plan['analysis'].get('unclassified_surface_tags')
                and all(r['kind']=='rounded_rectangular_pocket' and not r.get('thread_data')
                        and all(s['process_type'] in ('301','303','503') for s in r['stages']) for r in rows))


class MountedContext:
    """Use a single current-part undo scope. Never enter P4's trial holder factory."""
    def __init__(self,api):
        self.api=api
        self.reader=api.mount_reader
        self.screen=api.review.screen
        self.created=None
        self.paths=[]

    def check(self,part,nx,plan):
        api=self.api
        require(part is api.part and nx is api.nx and self.screen is not None
                and self.screen is api.review.screen is strategy.execution_selection()
                and callable(self.reader) and api.mount_reader is self.reader,
                '实刀原表仅限已核对的当前部件和现场回读通道')
        current._same_part(api)
        api._unchanged()
        self.screen.verify_plan(plan)
        steps=additional(plan,self.screen)
        whole=any(item.name=='SRC_STOCK' for item in steps)
        require(whole or (isolated(plan) and bool(frame.bound_finishes(plan,frame.ordered(plan)))==bool(steps)),
                '毛坯开粗、清根或其他工序缺少实刀证明')
        if any(u.process_type=='303' for u in self.screen.tool_schedule):
            require(nx.Session.GetSession().IsBatch,'原表清角仅可在已核对的独立批处理副本运行')
        for uid,checked in selected_tools(self.screen,steps).items():
            api.review._check_assembly(api,uid,checked)
        return steps

    def begin(self,part,nx,plan,*,csv_frames,planar_only,whole):
        import complex_cam as cc
        self.steps=self.check(part,nx,plan)
        self.whole=any(item.name=='SRC_STOCK' for item in self.steps)
        require(csv_frames and whole==self.whole and planar_only!=whole,
                '整件或非原表加工缺少逐道实物装配，不得转用试算刀具')
        self.plan=plan
        self.selected=selected_tools(self.screen,self.steps)
        self.before=process.snapshot_ids(part)
        self.live=self.api.review._occupancy(self.api,self.selected)
        self.tags={t['tag'] for t in self.live}
        self.protected=current._protected_mounts(self.api,self.tags,set(self.selected))
        slots={n for t in self.live for n in t['registers'].values()}
        self.context_number=cc._next_tool_number(slots)
        self.numbers={uid:cc._next_tool_number(slots) for uid in self.selected}
        self.mounts=current._site_snapshot(self.api,self.selected)
        require(all(self.mounts[key]['number']==n for key,n in self.numbers.items()),
                '原表上下文占号后，原生拟分配 T/H/D 与现场实物不符')

    def original(self,part,nx,plan,rows,*,csv_frames,planar_only,whole):
        require(plan is self.plan and csv_frames and planar_only!=whole and whole==self.whole and not rows,
                '额外毛坯或非原表工序缺少独立实刀证据')
        require(self.check(part,nx,plan)==self.steps,'附加工序在生成中发生变化')

    def _measure(self):
        require(self.reader is self.api.mount_reader and
                current._site_snapshot(self.api,self.selected)==self.mounts,'实物装配在生成期间发生变化')

    def _inventory(self):
        api=self.api
        fresh=actions.tool_snapshot(api.part.CAMSetup,api.nx)
        require([r for r in fresh if r['tag'] in self.tags]==self.live and
                current._protected_mounts(api,self.tags,set(self.selected))==self.protected,
                '原有刀号、刀具来源或绑定刀柄已变化')
        if self.created is None:
            require(fresh==self.live and process.snapshot_ids(api.part)==self.before,'原工程在建刀前已变化')
            return
        context=current._unused_context_tool(api,self.created,self.live,fresh,self.before[1],
                                             number=self.context_number)
        rows=fit.built_tools(self.created['automatic_tool_readback'],self.mounts)
        assigned=self.created['automatic_tool_number_allocation']['assigned']
        require(len(assigned)==len(rows) and len(fresh)==len(self.live)+len(rows)+1,'存在缺刀或额外刀具')
        for uid,allocation in zip(self.selected,assigned):
            receipt=rows[uid]
            tag=receipt['tag']
            new,=[r for r in fresh if r['tag']==tag]
            n=self.numbers[uid]
            require(tag not in self.before[1] and tag!=context and new['name']==receipt['name']
                    and allocation==dict(name=new['name'],number=n,source_id=uid)
                    and type(allocation['number']) is int and new['registers']==dict(T=n,H=n,D=n)
                    and all(type(v) is int for v in new['registers'].values()),'建刀范围或实际 T/H/D 与现场不符')

    def create(self,part,nx,plan,frames,sources):
        """Use complex_cam's native creation and register allocation with exact source assemblies."""
        import complex_cam as cc,WorkbenchToolAudit as audit,WorkbenchStations as stations
        self.check(part,nx,plan)
        require(plan is self.plan and self.created is None and frames==frame.ordered(plan),'原表建刀排程不一致')
        catalog=self.screen.mapping.target().lib
        specs=[]
        for i,row in enumerate(frames,1):
            for j,stage in enumerate(row['stages'],1):
                use=self.screen.tool_schedule[len(specs)]
                key=stage.get('equivalent',{}).get('target',stage['tool'])
                tool=sources[key]
                uid=use.selected_id
                require(tool==catalog.read_source(uid) and tool['selected_id']==uid and tool['sourcekind']=='flat'
                        and not fit._test_only(tool) and not tool.get('reasons'),'原表刀具与实际来源不符')
                assembly=holders.validate_binding(self.selected[uid].assemblies[uid])
                require(use.holder==assembly['plan_sha256'] and assembly['request']['stickout_mm']==use.stickout,
                        '建刀前刀柄或悬伸不符')
                specs.append(dict(kind='frame',name='CV_%02d_%02d'%(i,j),auto_tool=tool,
                                  tool_assembly=deepcopy(assembly)))
        require({t['selected_id'] for t in sources.values()}=={u.selected_id for u in self.screen.tool_schedule}
                and len(specs)==len(self.screen.tool_schedule),'原表实刀有缺失或额外用刀')
        general=None
        for step in self.steps:
            tool=catalog.read_source(step.uid)
            assembly=holders.validate_binding(self.screen.operations[step.key].assemblies[step.uid])
            spec=dict(kind='rough',name=step.name,auto_tool=tool,tool_assembly=deepcopy(assembly))
            if step.name=='SRC_STOCK':
                specs.insert(0,spec)
                general=tool
            else:specs.append(spec)
        require(list(dict.fromkeys(s['auto_tool']['selected_id'] for s in specs))==list(self.selected),
                '实刀创建次序与占号审核不符')
        cfg=deepcopy(plan['config'])
        require(not cfg.get('tool_assemblies') and not cfg.get('rough_tool') and cfg.get('automatic') is True,
                '原表装配冲突或存在额外粗加工')
        cfg['name_prefix']='SRC'
        job=dict(config=cfg,analysis=plan['analysis'],created=[],operations=specs,mcs=dict(origin=cfg['mcs_origin']))
        self._measure()
        self._inventory()
        setup,body,program,method,_,wp,_=cc._create_context(part,nx,job)
        tools=cc._create_auto_tools(part,setup,nx,cfg,job)
        self.created=job
        require(tools.keys()==self.selected.keys(),'实刀建刀结果不完整')
        self._inventory()
        self._measure()
        built=fit.built_tools(job['automatic_tool_readback'],self.mounts)
        for uid,tool in tools.items():
            expected=self.selected[uid].assemblies[uid]['plan']
            record=audit.inspect(part,nx,tool,catalog.read_source(uid),self.numbers[uid],expected)
            require(holders.source_id(tool)==record['selected_id']==uid and built[uid]['tag']==int(tool.Tag)
                    and record['holder']==expected['plan_sha256']
                    and record['holder_readback']==built[uid]['assembly']['holder']
                    and fit._holder_matches(fit._holder_profile(expected),record['holder_readback'])
                    and record['flute']==self.mounts[uid]['flute'] and record['diameter']==self.mounts[uid]['diameter']
                    and all(type(record.get(k)) is int and record[k]==self.numbers[uid] for k in fit._REGISTERS),
                    '切削前原生刀具、装配或补偿回读失败')
        ctx=dict(part=part,setup=setup,stock_tool=general,body=body,program=program,method=method,wp=wp,tools=tools,
                 cfg=cfg,faces={f.Tag:f for f in body.GetFaces()},bounds=plan['analysis']['bounds'],
                 tool_readback=job['automatic_tool_readback'],info={f['tag']:f for f in plan['analysis']['faces']},
                 island_floors=[])
        self.ctx=stations.start(ctx,nx)
        return self.ctx

    def bind_paths(self,ctx,result):
        """Layer checks on the existing committed-builder guard without replacing it."""
        if not self.steps:return
        require(ctx is self.ctx and not self.paths,'当前工序上下文不一致')
        prior=ctx.get('before_path')
        by_name={s.name:s for s in self.steps}
        cvs=_rows(self.plan,self.screen)
        def guard(op):
            if prior:prior(op)
            self._inventory()
            self._measure()
            name=process.identity(op)
            step=by_name.get(name)
            if step:native_source(op,step,self.screen,before_region_stamp=bool(result.get('regions')))
            require(name in cvs or step is not None,'未核实附加工序 '+name)
            key=step.key if step else cvs[name]
            checked=self.screen.operations[key]
            uid=checked.operation['tool_id']
            nx=self.api.nx
            tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
            require(tool.Tag==ctx['tools'][uid].Tag and holders.source_id(tool)==uid,
                    '刀路计算前父刀或来源改变 '+name)
            read=process.snapshot(self.api.part,nx,op,nx.UF.UFSession.GetUFSession(),{},
                                  result,self.plan,{})['record']
            check_conditions(read,checked,name,step)
            if step:
                built=fit.built_tools(self.created['automatic_tool_readback'],self.mounts)
                verify_reserved(self.api,{uid:checked},self.mounts,built,{},self.screen.mapping.target().lib,False)
            require(name not in self.paths,'附加工序重复计算 '+name)
            self.paths.append(name)
        ctx['before_path']=guard

    def regional(self,part,nx,plan,folder,result,job,rows,sources):
        """The shared regional executor must explicitly accept a measured context factory."""
        import inspect,WorkbenchRegions as regions,WorkbenchSlotCorner as corner
        require(self.whole and not result['rows'] and not result.get('csv_pending')
                and rows==frame.ordered(plan) and job==regions.plan(plan)
                and 'mounted' in inspect.signature(regions.execute).parameters,
                '区域执行器尚未接入实刀装配或排程有变化，禁止调用试算上下文')
        state,ops=regions.execute(part,nx,plan,folder,result,job,rows,sources,mounted=self)
        require(state is result and state.get('regions')==job and state.get('prepath_sha256') and
                state.get('preflight_sha256') and self.paths==state['operations'],
                '区域预检或逐道实刀核验未完成')
        before=regions.scans(folder,state,'original',self.ctx)
        after=regions.scans(folder,state,state['final_verification'],self.ctx)
        require(len(before)==len(after)==2 and all(type(s[k]) is int and s[k]==0
                for s in before+after for k in ('missing','boundary_or_nonmanifold_edges'))
                and all(type(s['stock']) is int and s['stock']==0 for s in after),
                '原表或清根双档材料复查未通过')
        touched={int(k) for scan in before for k,v in scan['faces'].items() if v['stock']}
        needed=[]
        if touched.intersection(job['top']):needed.append('REST_TOP')
        if touched.intersection(job['walls']):needed.append('REST_WALLS')
        final={ev['feature']:ev for ev in state['csv_frame']['steps']}
        for i,row in enumerate(rows,1):
            parent=final[row['feature_id']]
            if parent['source']['process_type']!='503':continue
            actual=parent['actual']
            if max(actual['side_stock'],actual['floor_stock'])<=1.e-6:continue
            needed.append('REST_FLOOR_%02d'%i)
            candidate=corner.select(plan,row,sources)
            if candidate and touched.intersection(candidate['corners']):
                name='REST_CORNER_%02d'%i
                needed.append(name)
                event,=[v for v in result['auxiliary'] if v['name']==name]
                require(event['corner_tags']==candidate['corners'] and event['radius_mm']==candidate['radius']
                        and event['tool']==candidate['tool']['selected_id'],'槽端清根余料归属或刀具不符')
        require(needed==[e['name'] for e in result['auxiliary']],'附加工序与双档余料和原表留量不一致')
        self._measure()
        self._inventory()
        self.api.verify_generated(plan,ops,state)
        return state,ops

    def check_primary(self,result,ops,folder):
        """Reject conditional rest passes before the recut executor can request an unreviewed tool."""
        import WorkbenchRecut as rest
        self._inventory()
        self._measure()
        import WorkbenchWhole as whole
        require(not result.get('rows') and bool(result.get('stock'))==self.whole and not result.get('stock_error')
                and not result.get('auxiliary') and not result.get('csv_pending')
                and len(ops)==len(self.screen.tool_schedule)+int(self.whole),'存在未核实的非原表工序')
        self.api.verify_generated(self.plan,ops,result,primary=True)
        original=result['original']
        raw=original.get('residual')
        require(original.get('status')=='MESH_GENERATED' and not original.get('error')
                and (whole.clean if self.whole else rest.clean)(result,self.plan)
                and rest.permitted(raw,rest.scope(self.plan)),
                '原表残料或原生复查待核，禁止自动补刀')
        for scan in (raw,rest.fine(folder,'original',raw)):
            require(rest.permitted(scan,rest.scope(self.plan))
                    and all(type(scan.get(k)) is int and scan[k]==0
                            for k in ('stock','missing','boundary_or_nonmanifold_edges'))
                    and not rest.stock(scan,rest.scope(self.plan)),'存在待补加工区域，缺少独立清根工序实物证明')

    def finish(self,ops,result,info):
        self.check(self.api.part,self.api.nx,self.plan)
        self._inventory()
        self._measure()
        if self.steps:require(self.paths==result['operations'],'生成的刀路与逐道实刀核验记录不符')
        require(result['planar_recut']['status']=='clear' and not result.get('repair')
                and not info['held'] and not info['pending'] and not info['warnings']
                and info['replay']['passed']==result['operations'] and not info['replay']['pending']
                and not info['replay']['transient'],'实刀原表未通过整组加工与回放检查')
        self.api.verify_generated(self.plan,ops,result)

    def rolled_back(self):
        current._same_part(self.api)
        require(process.snapshot_ids(self.api.part)==self.before
                and actions.tool_snapshot(self.api.part.CAMSetup,self.api.nx)==self.live
                and current._protected_mounts(self.api,self.tags,set(self.selected))==self.protected,
                '回退后工序、刀具、装配或刀号未恢复')


class Batch(NamedTuple):
    part_tag: int
    resources: dict
    conditions: dict
    names: tuple
    plan: dict
    tools: list
    site: dict
    screen: object
    evidence: dict
    preview: str
    inventory: tuple


class Saved(NamedTuple):
    path: Path
    sha256: str
    batch: Batch
    fingerprint: str


def _inventory(api):
    """Use names, source IDs and T/H/D for the full part. Never compare cross-session tags."""
    setup=api.part.CAMSetup
    tools=actions.tool_snapshot(setup,api.nx)
    groups={int(g.Tag):g for g in setup.CAMGroupCollection}
    def identity(tool):
        return tool.Name,process.attr(tool,'XC_TOOL_SOURCE_ID')
    cutters=sorted((identity(groups[t['tag']]),tuple(t['registers'][k] for k in ('T','H','D'))) for t in tools)
    ops=sorted((process.identity(op),identity(op.GetParent(api.nx.CAM.CAMSetup.View.MachineTool)))
               for op in setup.CAMOperationCollection)
    return cutters,ops


def capture(api,plan,ops,tools,site):
    """Hold the checked inputs in memory only, independently of UI response dictionaries."""
    names=tuple(process.identity(op) for op in ops)
    require(names and len(set(names))==len(names),'实刀保存前工序身份重复')
    screen=api.review.screen
    if screen is None:
        evidence={api.review.fit.operation['tool_id']:deepcopy(vars(api.review.fit))}
        # The standalone operation has no CSV keys. Do not retain unrelated geometry or reports.
        plan={k:plan[k] for k in ('config','analysis') if k in plan}
    else:
        steps=additional(plan,screen)
        evidence={k:deepcopy(vars(screen.operations[k])) for k in ordered_keys(screen,steps)}
    return Batch(int(api.part.Tag),deepcopy(api.bound),deepcopy(api.conditions),names,deepcopy(plan),
                 deepcopy(tools),deepcopy(site),screen,evidence,api.review.preview,_inventory(api))


def _stamp(batch):
    import WorkbenchAutoCam as auto
    return auto._signature((batch.part_tag,batch.resources,batch.conditions,batch.names,batch.plan,
                            batch.tools,batch.site,batch.preview,batch.inventory,
                            [(k,v) for k,v in batch.evidence.items()]))


def _saved_part(api):
    current._same_part(api)
    api._unchanged()
    path=Path(api.part.FullPath).resolve()
    require(not api.part.IsModified and path.is_file() and path.suffix.lower()=='.prt',
            '需已保存且未再修改的同一部件')
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return path,h.hexdigest()


def _source_files(plan):
    """Check the files independently of loaded NX templates and the library cached at preview."""
    import json,WorkbenchMatch as match,xc_part_process_config as cfg
    base=Path(cfg.__file__).parent
    registry=json.loads((base/'reports/xc534_native_templates.json').read_bytes())
    match.checked(plan['workbench_binding']['resources']['tool_library'])
    hashes={}
    for row in frame.ordered(plan):
        match.checked(row['source'])
        for stage in row['stages']:
            path=base/registry[stage['template']]['source']
            if path not in hashes:
                h=hashlib.sha256()
                with path.open('rb') as reader:
                    for data in iter(lambda:reader.read(1024*1024),b''):h.update(data)
                hashes[path]=h.hexdigest()
            require(hashes[path]==stage['native_sha256'],'保存或重开时原表工序模板来源变化')


def _existing(api,batch):
    """Resolve current operations independently in program order, never by stored object tags."""
    require(_inventory(api)==batch.inventory,'保存前后刀具、补偿或工序范围变化')
    by_name={}
    for op in api.part.CAMSetup.CAMOperationCollection:
        name=process.identity(op)
        if name not in batch.names:continue
        require(name not in by_name and op.AskPathExists(),'保存后工序重名或缺少刀路')
        by_name[name]=op
    require(len(by_name)==len(batch.names),'保存后工序不完整')
    ops=[by_name[key] for key in batch.names]
    view=api.nx.CAM.CAMSetup.View.ProgramOrder
    parent=ops[0].GetParent(view)
    require(all(o.GetParent(view).Tag==parent.Tag for o in ops)
            and [int(v.Tag) for v in parent.GetMembers()]==[int(o.Tag) for o in ops],
            '保存后程序组或工序顺序变化')
    return ops


def pin_saved(api):
    """Call after the host has saved. This function never saves, closes or changes a part."""
    batch=api.mounted_batch
    require(isinstance(batch,Batch) and int(api.part.Tag)==batch.part_tag and api.review is not None
            and api.review.preview==batch.preview,'没有本次生成的已核实刀记录')
    path,digest=_saved_part(api)
    if batch.screen is not None:_source_files(batch.plan)
    current.verify_mounted(api,batch.plan,_existing(api,batch),batch.tools,before_mounts=batch.site)
    require((path,digest)==_saved_part(api),'保存版本在回读中变化')
    return Saved(path,digest,batch,_stamp(batch))


def verify_reopened(api,saved):
    """Compare a fresh loaded part, its native CAM tree and independent site readings."""
    require(isinstance(saved,Saved) and isinstance(saved.batch,Batch) and api.review is not None
            and saved.fingerprint==_stamp(saved.batch),'缺少原生成与保存核对记录')
    prior=saved.batch
    require(_saved_part(api)==(saved.path,saved.sha256) and int(api.part.Tag)!=prior.part_tag
            and api.bound==prior.resources and api.conditions==prior.conditions,
            '未确认重开同一保存版本或资源条件有变化')
    if prior.screen is None:
        item=api.review.fit
        require(item is not None and prior.evidence=={item.operation['tool_id']:vars(item)},
                '重开后独立装配或工况变化')
    else:
        fits=api.review.operations
        require(isinstance(fits,dict) and _tokens(api.review)==_tokens(prior.screen)
                and all(isinstance(fits.get(k),fit.RealToolFit)
                and vars(fits[k])==v for k,v in prior.evidence.items()),'重开后逐道实物证据变化')
        prior.screen.verify_plan(prior.plan)
        _source_files(prior.plan)
        additional(prior.plan,prior.screen)
    ops=_existing(api,prior)
    current.verify_mounted(api,prior.plan,ops,prior.tools,before_mounts=prior.site,reopened=prior)
    require(_saved_part(api)==(saved.path,saved.sha256) and _stamp(prior)==saved.fingerprint,
            '重开核对期间保存版本或实物证据变化')
    return dict(status='review',operations=list(prior.names),production_release=False)
