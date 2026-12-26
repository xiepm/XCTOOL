"""Bind the existing complete XC two-page UI to the current Workbench part."""
import copy
import json
from pathlib import Path
import MosmNative as m
import WorkbenchXctool as xc
import WorkbenchStrategy as strategy


def resources(c,state):
    xc.contract(c,state,True)
    selected=xc.selections(c,state)
    result={}
    for role in ('tool_library','frame','hole')+ (('shape',) if 'shape' in state.get('xc_selection',{}) else ()):
        folder,ext=(c.TOOL_FOLDER,'.ms') if role=='tool_library' else (c.FOLDERS[role],'.csv')
        item=xc.selected_item(c,state,role)
        result[role]=dict(path=item['path'],sha256=item['sha256'])
    return result


def setup_values(part,nx):
    """Read an explicit existing MCS. Never replace a rotated MCS with ABS Z."""
    try:setup=part.CAMSetup
    except nx.NXException:return {}
    if not setup or not setup.Tag:return {}
    import WorkbenchDatum as datum
    if not datum.frames(setup):
        m.require(not datum.attribute(part,nx),'原加工基准已删除，请重新建立 MCS 并切换加工基准。')
        return {}
    group=datum.resolve(part,nx,setup)
    builder=setup.CAMGroupCollection.CreateMillOrientGeomBuilder(group)
    try:
        cs=builder.Mcs;m.require(cs is not None,'选中 MCS 缺少坐标系')
        r=cs.Orientation.Element
        matrix=[r.Xx,r.Xy,r.Xz,r.Yx,r.Yy,r.Yz,r.Zx,r.Zy,r.Zz]
        m.require(all(abs(v-w)<1e-8 for v,w in zip(matrix,[1,0,0,0,1,0,0,0,1])),
                  '当前 XC 几何流程支持绝对 +Z；此 MCS 有旋转，不能静默改成绝对坐标')
        o=cs.Origin
        import xc_setup_binding
        binding=xc_setup_binding.capture(part,nx,int(group.Tag))
        return dict(mcs_origin=[o.X,o.Y,o.Z],fixture_offset=int(builder.FixtureOffsetBuilder.Value),setup_binding=binding)
    finally:builder.Destroy()


class BoundApi:
    def __init__(self,api,c,state,part,nx,bound,setup,thread_resolver=None):
        self.preparation=None
        self.api,self.c,self.state,self.part,self.nx=api,c,state,part,nx
        self.bound,self.setup=bound,setup
        self.conditions=strategy.context(part,state)
        self.holders=copy.deepcopy(state.get('xc_tool_assemblies',{}))
        self.planned_holders=None
        self.thread_resolver=thread_resolver or (lambda:[])
        self.threads=copy.deepcopy(self.thread_resolver())
    def __getattr__(self,key):return getattr(self.api,key)
    def invoke(self,action,text):
        m.require(strategy.context(self.part,self.state)==self.conditions,'机床、材料或装夹已变化，请重新匹配')
        m.require(resources(self.c,self.state)==self.bound,'工作台资源已变化，请重新打开自动编程')
        m.require(setup_values(self.part,self.nx)==self.setup,'加工坐标、毛坯或安全平面已变化，请重新打开自动编程')
        m.require(self.state.get('xc_tool_assemblies',{})==self.holders,'刀柄装配已变化，请重新打开自动编程')
        m.require(self.thread_resolver()==self.threads,'螺纹孔或参数已变化，请重新打开自动编程')
        if action=='plan':self.planned_holders=None
        request=json.loads(text)
        if action=='plan':self.p4_config=copy.deepcopy(request)
        request.update(automatic_sources=copy.deepcopy(self.bound),**copy.deepcopy(self.setup))
        if self.threads:
            m.require(request.get('automatic_hole_method','mixed')=='mixed','已绑定逐孔螺纹，请使用混合孔加工方式')
            request['hole_intents']=copy.deepcopy(self.threads)
        if self.holders and action=='execute':
            m.require(self.planned_holders is not None,'请先预览刀柄装配匹配')
            request['tool_assemblies']=copy.deepcopy(self.planned_holders)
        response=json.loads(self.api.invoke(action,json.dumps(request,ensure_ascii=False,allow_nan=False)))
        if self.holders and action=='plan' and response.get('ok') is True:
            import WorkbenchHolders as holders
            self.planned_holders=holders.requests_for_plan(self.holders,response)
            if self.planned_holders:
                request['tool_assemblies']=copy.deepcopy(self.planned_holders)
                response=json.loads(self.api.invoke(action,json.dumps(request,ensure_ascii=False,allow_nan=False)))
        if action=='plan' and response.get('ok') is not True:self.planned_holders=None
        response['workbench_binding']=dict(resources=self.bound,setup=self.setup,tool_assemblies=self.planned_holders or {},hole_intents=self.threads)
        if (action=='plan' and isinstance(response.get('template_matches'),list)
                and (response.get('template_matches') or response.get('status')=='template_review')):
            import WorkbenchMatch as match
            import WorkbenchFaceReview as face_review
            a=response.get('analysis',{})
            if a.get('faces') and a.get('edges') and response.get('nx_feature_recognition'):
                body,=[b for b in self.part.Bodies if b.Tag==a['body_tag']]
                response['face_review']=face_review.suggest(self.part,body,self.nx,a,self.preparation)
            import WorkbenchCsvPilot as pilot
            pilot.capture(self.part,self.nx,response)
            import WorkbenchCsvBlind as blind
            blind.capture(response)
            import WorkbenchCsvBoreMill as bm
            bm.capture(response)
            import WorkbenchRimBores
            WorkbenchRimBores.capture(response)
            if 'face_review' in response:
                face_review.classify(response)
                face_review.evaluate_surfaces(response,body,self.nx)
                import WorkbenchFeatureMap as fmap
                response['face_review']['coverage']=fmap.build(response)
            import WorkbenchIslands
            WorkbenchIslands.capture(response)
            lookup=response['process_lookup']=match.search(self.c,response,self.bound,self.conditions)
            if lookup.get('counts',{}).get('P4'):
                import WorkbenchP4 as p4
                try:p4.preview(response)
                except (OSError,ValueError,KeyError,TypeError,IndexError,ImportError) as exc:
                    lookup['checks'].append('P4 不可生成 '+str(exc))
                    self.p4_config=None
            if lookup.get('scope')=='process_lookup_only':
                import WorkbenchProcessChains as chains
                lookup['sequence_review']=chains.review(response)
        return json.dumps(response,ensure_ascii=False)


def make_context(c,state,nx):
    import xc_part_autocam_ui as entry
    api=entry._load_api()
    ui=api._local_module('xc_part_autocam_ui')
    part=nx.Session.GetSession().Parts.Work
    import WorkbenchP4Batch as jobs
    saved=None
    try:
        if not part.IsModified and Path(part.FullPath).is_file():saved=(part.FullPath,jobs.digest(part.FullPath))
    except (OSError,AttributeError):pass
    api._local_module('xc_setup_binding')
    bound=resources(c,state);setup=setup_values(part,nx)
    import WorkbenchThreads as threads
    resolver=lambda:threads.resolved(part,nx,bound['tool_library'])
    state['xc_threads']=threads.load(part)
    context=ui.Context(nx,BoundApi(api,c,state,part,nx,bound,setup,resolver))
    context.p4_saved=saved
    if strategy.rear(state):
        for key in ui.XY_STOCK+('doubleBlankStockZ1','doubleBlankStockZ2'):context.values[key]=0.
    context.automatic=True
    context.automatic_sources=copy.deepcopy(bound)
    binding=setup.get('setup_binding');context.setup_binding=copy.deepcopy(binding)
    if binding:
        import xc_setup_binding as sb
        offsets=sb.offsets(binding)
        if offsets:
            for block,axis in zip(ui.XY_STOCK+('doubleBlankStockZ1','doubleBlankStockZ2'),('PositiveX','NegativeX','PositiveY','NegativeY','NegativeZ','PositiveZ')):
                context.values[block]=offsets[axis]
        actual=sb.apply_config(dict(stock_top=context.values['doubleBlankStockZ2']),binding)
        if binding['clearance']:context.values['doubleClearance']=actual['clearance']
    return ui,context


def review_lines(receipt,library,file):
    inventory=receipt.get('template_inventory',{})
    need=[i for i in receipt.get('template_matches',[]) if i['status'] not in ('selected','matched')]
    native=receipt.get('nx_feature_recognition',{})
    reason='，'.join(e.get('message','') for e in receipt.get('errors',[]))
    lookup=receipt.get('process_lookup')
    if lookup:
        import WorkbenchMatch as match
        import WorkbenchCsv as csv_binding,WorkbenchCsvFrame as frame
        inv=lookup['inventory']
        seq=lookup.get('sequence_review')
        held=[p for p in (seq or {}).get('paths',[]) if any(w.startswith('原表暂缓 · ')for w in p.get('issues',[]))]
        return ['XCTOOL 五级匹配 · '+library+' · 未生成刀路',
                *__import__('xc_part_autocam_ui').plan_diagnostics(receipt)[1:4],
                *(['诊断摘要 · '+str(file.with_suffix('.txt'))] if file.with_suffix('.txt').is_file() else []),
                '已检索 %d 份表，去重 %d 份，读取异常 %d 份'%(inv['files'],inv['unique'],len(inv['skipped'])),
                match.summary(lookup),'P1 专用 / P2 通用 / P3 跨库 / P4 XC 工艺 / P5 建议',
                *(['工艺链 %d 组，含 %d 处关联过渡面，无步骤 %d 组。优化准则见特征列表。'%(
                    len(seq['paths'])-seq['references'],seq['linked'],seq['without_steps'])] if seq else []),
                *(['原表孔加工暂缓 %d 组、%d 步。特征列表可查看完整候选和原因。'%(
                    len(held),sum(len(p['steps'])for p in held))]if held else []),
                *[p['feature_id']+' · '+w.split(' · ',1)[-1] for p in held for w in p['issues']
                  if w.startswith('孔段核对 · ') and any(s in w for s in ('禁止生成','未见入口倒角','未见圆柱面铰孔标注','尖边备选'))][:6],
                csv_binding.summary(inv),*[a['feature_id']+' · 暂缓原表 '+msg for a in frame.pending(lookup)
                    for msg in a['reasons']][:5],*[item['feature_id']+' · '+msg for item in lookup['items']
                    for msg in item.get('limits',[]) if '刃长' in msg or '未验证原生工序' in msg][:6],
                '工艺及刀具候选尚未验证刀路。','匹配明细 · '+str(file)]
    return ['XCTOOL 原模板预览 · %s · 未生成刀路'%library,
            '原表候选 %d 行，NX 同名操作 %d 行，刀库唯一同名 %d 行'%(
                inventory.get('row_count',0),inventory.get('verified_subtypes',0),inventory.get('named_tools',0)),
            'NX +Z 识别 %d 组，另查 %d 个方向。待核对特征 %d 项。'%(
                len(native.get('features',[])),len(native.get('other_directions',{})),len(need)),
            '待核对工艺 · '+reason]+['  '+i['feature_id']+' · '+(i.get('block') or i['kind'])+' · '+str(len(i['rows']))+' 行' for i in need]+['匹配明细 · '+str(file)]


def run(c,state,live,nx,*,quick=None,review=None):
    if review is not None:
        return _dialog(c,state,live,nx,quick,review)
    # Parameter dialogs and re-entry must go through the same preflight even
    # when the MCS/blank was supplied by a different command.
    import WorkbenchFaces as faces
    session=nx.Session.GetSession()
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XCTOOL 识别准备')
    previous=state.get('xc_last_execution')
    try:
        _,_,proof=faces.prepare_geometry(session.Parts.Work,nx)
        return _dialog(c,state,live,nx,quick,proof)
    finally:
        result=state.get('xc_last_execution')
        if result is previous or not (result or {}).get('attempted'):
            faces.rollback(session,mark)
        else:session.DeleteUndoMark(mark,None)


def _dialog(c,state,live,nx,quick,review):
    import NXOpen.BlockStyler
    import NXOpen.UF
    ui,context=make_context(c,state,nx)
    context.api.preparation=review
    library=xc.selections(c,state)['tool_library']
    class BoundControls:
        def process_controls(self):
            super().process_controls()
            if 'groupProcessSelection' in self.blocks:
                self.blocks['groupProcessSelection'].Show=False
        def setup_controls(self):
            if state.get('xc_threads',{}).get('bindings'):
                for key in ('enumUserHoleTemplName','enumAutomaticHoleMethod'):
                    if key in self.blocks:
                        self.blocks[key].Enable=False
                        self.blocks[key].Label='混合孔加工（继承工作台逐孔螺纹）'
                if 'enumAutomaticHoleProcess' in self.blocks:self.blocks['enumAutomaticHoleProcess'].Enable=False
            binding=context.setup_binding or {}
            if binding.get('blank'):
                if 'group3A' in self.blocks:self.blocks['group3A'].Label='毛坯（继承 NX 的六向实际余量）'
                if 'selectionPart' in self.blocks:self.blocks['selectionPart'].LabelString='选择目标零件（已区分绑定毛坯）'
                if 'enumBlankType' in self.blocks:
                    label='NX 实体毛坯（沿用 WORKPIECE 绑定）' if binding['blank']['kind']=='geometry' else 'NX 自动块（沿用六向偏置）'
                    self.blocks['enumBlankType'].SetEnumMembers([label])
                    self.blocks['enumBlankType'].ValueAsString=label
                for key in ui.XY_STOCK+('doubleBlankStockZ1','doubleBlankStockZ2'):
                    if key in self.blocks:self.blocks[key].Enable=False
                if 'doubleBlankStockZ1' in self.blocks:self.blocks['doubleBlankStockZ1'].Label='NX Z− 底余量（留待翻面）'
            if binding.get('clearance') and 'doubleClearance' in self.blocks:
                self.blocks['doubleClearance'].Enable=False
                self.blocks['doubleClearance'].Label='NX 安全平面距毛坯顶 (mm)'
        def compact(self):
            for key in ('group7','groupFaceProtection','groupTapIntent','groupThreadMillIntent'):
                if key in self.blocks:self.blocks[key].Expanded=False
    class Select(BoundControls,ui.SelectDialog):
        def tool_mode_controls(self):
            super().tool_mode_controls()
            self.blocks['enumToolmagazineNames'].Enable=False
            self.blocks['enumToolmagazineNames'].Label='工作台刀库：'+library
            if 'buttonProcessSelection' in self.blocks:self.blocks['buttonProcessSelection'].Enable=False
        def shown(self):
            super().shown()
            self.compact()
            self.setup_controls()
            if not self.error:
                # Use a real native selection; this is a visible editable suggestion.
                import NXOpen.Layer
                import xc_setup_binding as sb
                bodies=sb.visible_targets(self.c.part,nx,context.setup_binding)
                if len(bodies)==1:self.blocks['selectionPart'].SetSelectedObjects(bodies)
    import WorkbenchPlanar as region, WorkbenchWhole as piece
    import WorkbenchCurrent as current
    class Plan(BoundControls,ui.PlanDialog):
        def current_mode(self):
            return bool(getattr(self,'_planar_ready',False) and
                        self.blocks['enumGenerateType'].ValueAsString==current.MODE)
        def check_current(self):
            if not self.c.plan or not self.p4_active():raise ValueError('请先刷新分析与计划')
            if self.blocks['enumOperTemplName'].ValueAsString!=self.template_choice():
                raise ValueError('加工模板已变化，请重新匹配')
            self.read_automatic_options()
            self.read_advanced()
            check=self.c.advanced_config(ui.config_from_values(self.c.values,self.c.prefix,self.c.setup_binding))
            check.update(ui.automatic_options(self.c.automatic_rough_family,self.c.automatic_hole_method,self.c.hole_strategy_profile))
            if any(self.c.config.get(k)!=v for k,v in check.items()):
                raise ValueError('加工选项已变化，请刷新分析与计划')
        def make_current(self):
            if self.c.executed:return 0
            if self.busy or not self.current_mode() or getattr(self.c,'p4_job',None):return 1
            try:
                self.busy=True
                self.check_current()
                self.blocks['buttonOperAll'].Enable=False
                self.blocks['labelInfo'].Label='正在当前工程生成，请等待 NX 完成。'
                info=current.generate(self.c,nx,ui.ROOT)
                self.blocks['enumGenerateType'].Enable=False
                self.blocks['labelInfo'].Label='已生成 %d 道工序，请点确定关闭并查看工序导航器。'%len(info['operations'])
                self.blocks['label3'].Label='请复核全部工序及虚拟装夹。未自动保存，未放行。'
                fixed=info.get('fixed_axis')
                if fixed and fixed.get('checks'):
                    fine=fixed['checks'][-1]
                    measured='原始余料/缺料 %d/%d'%(fine['stock'],fine['missing'])
                    review=fixed.get('edge_review') or {}
                    if review.get('unresolved'):
                        left=review['unresolved'][-1]
                        measured+=' · 复核未决 %d/%d'%(left['stock'],left['missing'])
                    self.blocks['label3'].Label='%s · 待核 %d · %s · 虚拟 %d · 定制 %d · 未放行'%(
                        '仿真通过' if fixed['simulation_clear'] else '需复查',len(info['held']),measured,fixed['virtual'],fixed.get('custom',0))
                return 0
            except Exception as exc:
                self.report(exc)
                return 1
            finally:
                self.busy=False
                if not self.c.executed:self.refresh_queue_control()
        def ok(self):
            if self.current_mode() and not self.c.executed:
                if not self.enable_ok():return 1
                try:self.check_current()
                except Exception as exc:
                    self.report(exc)
                    return 1
                # Execute after NX releases its modal dialog and selection lock.
                self.c.current_requested=True
                return 0
            return self.apply()

        def planar_mode(self):
            return bool(getattr(self,'_planar_ready',False) and
                        self.blocks['enumGenerateType'].ValueAsString==region.MODE)

        def whole_mode(self):
            return bool(getattr(self,'_planar_ready',False) and
                        self.blocks['enumGenerateType'].ValueAsString==piece.MODE)

        def enable_ok(self):
            if getattr(self.c,'p4_job',None) or getattr(self.c,'current_job',None):return not self.busy
            if strategy.rear(state):return bool(not self.busy and self.bore_only() and self.p4_active())
            if self.current_mode():return bool(not self.busy and self.c.plan and self.p4_active())
            if self.whole_mode():
                return bool(not self.busy and not self.c.executed and piece.eligible(self.c.plan or {}))
            if self.planar_mode():
                return bool(not self.busy and not self.c.executed and self.c.plan and region.preview(self.c.plan))
            return super().enable_ok()

        def apply(self):
            if getattr(self.c,'p4_job',None):return 0
            if self.current_mode():return self.make_current()
            if strategy.rear(state):return self.clear_pending() if self.enable_ok() else 1
            if self.planar_mode() or self.whole_mode():return self.clear_pending()
            return super().apply()

        def update(self,block):
            if getattr(self,'_planar_ready',False) and block==self.blocks['enumGenerateType']:
                if not self.syncing:
                    if getattr(self,'multiside',None):self._populate(self.c.plan)
                    self.refresh_queue_control()
                    if not self.current_mode() and not self.planar_mode() and not self.whole_mode():
                        self.blocks['label3'].Label='已切回原有方式。原表及 P4 试验使用单独副本。'
                        self.blocks['labelInfo'].Label='操作范围恢复为完整分析。请先核对特征及工序列表。'
                return 0
            return super().update(block)

        def planar_controls(self):
            count=region.preview(self.c.plan or {})
            self._planar_ready=False
            whole=piece.eligible(self.c.plan or {})
            if not self.p4_active():return
            gen=self.blocks['enumGenerateType']
            self.syncing=True
            try:
                gen.Show=True
                gen.Enable=True
                modes=[current.MODE]+([piece.MODE] if whole else [])+([region.MODE] if count else [])+[ui.GENERATE_MODES[0]]
                if strategy.rear(state):modes=[ui.GENERATE_MODES[0]]
                gen.SetEnumMembers(modes)
                gen.SetEnumSensitivity([1]*len(modes))
                gen.ValueAsString=modes[0]
                self._planar_ready=True
            finally:self.syncing=False
            self.refresh_queue_control()

        def launch_planar(self):
            if self.busy or self.c.executed or getattr(self.c,'p4_job',None):return 1
            try:
                import WorkbenchP4Batch as jobs,os
                whole=self.whole_mode()
                ready=piece.eligible if whole else region.preview
                if not self.p4_active() or not ready(self.c.plan or {}):
                    raise ValueError('可执行工艺已变化，请刷新分析与计划')
                folder=jobs.launch(self.c,state,ui.ROOT,original=True,whole=True) if whole else jobs.launch(self.c,state,ui.ROOT,original=True,planar=True)
                self.c.p4_whole=whole
                self.c.p4_job=folder
                self.c.p4_original=True
                self.c.p4_planar=not whole
                self.refresh_queue_control()
                self.blocks['labelInfo'].Label=('整件' if whole else '平面')+'试算已启动，可关闭窗口。进度见 '+str(folder/'status.html')
                try:os.startfile(str(folder/'status.html'))
                except OSError:pass
                return 0
            except Exception as exc:
                self.report(exc)
                return 1


        def _populate(self,receipt):
            import WorkbenchBracket as bracket
            import WorkbenchRegions as regions
            self.bracket=self.regions=self.multiside=None
            if (receipt.get('process_lookup') and receipt.get('analysis') and
                    receipt.get('config',{}).get('setup_binding') and not receipt.get('queue_edit_base')):
                import WorkbenchMultiside as multi,WorkbenchIndexed as ix
                if not getattr(self.c,'frame_strategy_profile',None):
                    self.multiside=ix.component(receipt)
                if not self.multiside:self.bracket=bracket.profile(receipt)
                if not self.bracket and not self.multiside and not getattr(self.c,'frame_strategy_profile',None):
                    self.regions=regions.plan(receipt)
                if not self.multiside and not self.bracket and not self.regions and not getattr(self.c,'frame_strategy_profile',None):
                    import WorkbenchMultiside as multi
                    self.multiside=multi.plan(receipt)
            if self.multiside and (not getattr(self,'_planar_ready',False) or self.current_mode()):
                from WorkbenchFixedReport import setup_label
                for key,nodes in self.nodes.items():
                    for node in nodes:self.blocks[key].DeleteNode(node)
                    nodes.clear()
                job=self.multiside
                self.row('treeFeat',receipt['analysis']['part_name'],'多面加工 · 优化后 %d 面 · 毫米'%len(receipt['analysis']['faces']))
                self.row('treeFeat','刀具',library+' · 配套孔加工库与厂家目录，实物待核')
                self.row('treeFeat','加工范围','共用毛坯 · 原始待核项按分区生成，回放后逐面复核')
                if job.get('strategy'):
                    self.row('treeFeat','工艺来源','特征分区与 NX 工序模板适配，未逐行照搬原表')
                    for label,tags in job.get('shell_groups',{}).items():
                        self.row('treeFeat',label,'关联 %d 面 · 外形与清根后按面复核'%len(tags))
                    if job.get('custom'):self.row('treeFeat','定制试算',job['custom'])
                for frame in job['fixtures']:
                    axis=setup_label(frame['axis'])
                    indexed=frame['axis']!=frame['support']
                    method='转位，沿用本装夹支承' if indexed else ('首装' if frame['station']==1 else '另装，重新对刀找正')
                    self.row('treeOper','装夹 %d · %s'%(frame['station'],axis),method)
                    if job.get('strategy'):
                        for label,text in ix.preview(job,frame['axis']):self.row('treeOper',label,text)
                        continue
                    for key,(label,kinds) in multi.REGIONS.items():
                        if ((frame['axis']==multi.Z and key=='SRC_FRONT') or
                            (frame['axis']==multi.BACK and key in ('SRC_BACK','REST_LANDS','REST_BEVEL')) or
                            (frame['axis']==job['axes'][-1] and key in ('SRC_SIDE','REST_BOSS'))):
                            self.row('treeOper',label,'按 IPW 余量补加工' if key in ('REST_LANDS','REST_BEVEL') else 'NX 原生参数化')
                    self.row('treeOper',axis+' 制孔','侧孔定心、钻穿' if frame['axis']==job['axes'][-1] else
                             '钻孔至锥底、锪口' if frame['axis']==multi.BACK else '钻通、锪口')
                for item in job.get('items',receipt['process_lookup']['items']):
                    if item['level']=='REF':continue
                    label=item['label']
                    if job.get('strategy')=='opposed':
                        if item['feature_id'] in job['marks']:label='浅凹区 · 需复核'
                    self.row('treeFeat',label,item['feature_id']+' · '+setup_label(item['dimensions'].get('access_axis',multi.Z)))
                return
            if self.regions:
                for key,nodes in self.nodes.items():
                    for node in nodes:self.blocks[key].DeleteNode(node)
                    nodes.clear()
                a=receipt['analysis']
                self.row('treeFeat',a['part_name'],'NX 参数化工序 · %d 个面 · 毫米'%len(a['faces']))
                self.row('treeFeat','实体尺寸',' × '.join('%g'%v for v in a['size']))
                self.row('treeFeat','刀具库',library)
                if receipt.get('face_review'):
                    import WorkbenchFaceReview
                    for title,line in WorkbenchFaceReview.summary(receipt['face_review']):
                        self.row('treeFeat',title,line)
                for key,desc in regions.preview(receipt,self.regions):
                    self.row('treeOper',key,desc)
                for item in receipt['process_lookup']['items']:
                    if item['level']=='REF':continue
                    d=item['dimensions']
                    slot=next((s for s in self.regions['reliefs'] if s['feature']==item['feature_id']),None)
                    if item['kind']=='boss_or_top_plane':
                        self.row('treeFeat',item['feature_id']+' · 顶面','并入台阶或开口槽的顶面、外壁精修')
                    elif slot:
                        title='侧向封闭轮廓倒扣' if len(slot['tags'])==9 else '侧向开口倒扣'
                        self.row('treeFeat',item['feature_id']+' · '+title,
                                 '侧向区域铣 · 深 %g mm · 高 %g mm'%(slot['depth'],slot['height']))
                    else:
                        self.row('treeFeat',item['feature_id']+' · '+item['label'],
                                 '%s · %s · 深 %g mm'%(item['level'],item['name'],d.get('depth_mm',0)))
                return
            if self.bracket:
                for key,nodes in self.nodes.items():
                    for node in nodes:self.blocks[key].DeleteNode(node)
                    nodes.clear()
                a=receipt['analysis']
                self.row('treeFeat',a['part_name'],'支架原生参数化 · %d 个面 · 毫米'%len(a['faces']))
                self.row('treeFeat','实体尺寸',' × '.join('%g'%v for v in a['size']))
                self.row('treeFeat','毛坯',' × '.join('%g'%(self.bracket['blank'][i+3]-self.bracket['blank'][i]) for i in range(3)))
                self.row('treeFeat','工艺来源',library+' · 自动选刀与 P4 补充工艺')
                for k,v in bracket.preview(receipt,self.bracket):self.row('treeOper',k,v)
                for item in receipt['process_lookup']['items']:
                    if item['level']=='REF':continue
                    d=item['dimensions']
                    self.row('treeFeat',item['feature_id']+' · '+item['label'],
                             '直径 %g · 深 %g mm'%(d['diameter_mm'],d['depth_mm']))
                if receipt.get('face_review'):
                    import WorkbenchFaceReview
                    for title,line in WorkbenchFaceReview.summary(receipt['face_review']):
                        self.row('treeFeat',title,line)
                return
            super()._populate(receipt)
            import WorkbenchRimBores
            if not receipt.get('face_review'):
                for note in WorkbenchRimBores.notes(receipt):self.row('treeFeat','加工范围',note)
            if quick:
                self.row('treeFeat','准备',quick+' · '+context.setup_binding['mcs_name'])
                selected=xc.selections(c,state)
                for key,label in [('tool_library','刀库'),('shape','外形'),('frame','框槽'),('hole','孔')]:
                    if key in context.automatic_sources:self.row('treeFeat',label,selected[key])
            lookup=receipt.get('process_lookup') or {}
            ctx=lookup.get('context') or {}
            self.row('treeFeat','匹配条件',ctx.get('material','材料未指定')+' · '+ctx.get('fixture','装夹按所选模板'))
            for tag,message in strategy.report(lookup):self.row('treeFeat',tag,message)
            summary=ui.plan_diagnostics(receipt)
            for line in summary[:5]:
                self.row('treeFeat','识别与工艺',line)
            for line in summary[5:]:
                if line.startswith(('边界未证实','面组待核对','独立过渡面','未归属面','已绑定毛坯')):
                    self.row('treeFeat','几何核对',line)
            counts=region.preview(receipt)
            if counts:
                self.row('treeFeat','平面自动编程',region.message(counts))
                for r,n in region.split(receipt):
                    if n!='基准':
                        self.row('treeFeat',('平面候选' if not n else '平面范围外')+' · '+r['label'],
                            r['feature_id']+' · '+(n or ' → '.join(a['subtype']for a in r['stages'])))
            review=(receipt.get('process_lookup') or {}).get('sequence_review')
            if review:
                import WorkbenchProcessChains as chains
                for title,detail in chains.display(review):self.row('treeFeat',title,detail)

        def exterior_only(self):
            import WorkbenchP4Batch as jobs
            return jobs.standalone(self.c.plan or {})
        def bore_only(self):
            import WorkbenchCsvBores as bores
            return bores.independent(self.c.plan or {})
        def pocket_only(self):
            import WorkbenchCsvPocket as pocket
            return pocket.independent(self.c.plan or {})
        def p4_active(self):
            plan=self.c.plan or {}
            return bool(not self.c.frame_strategy_profile and (plan.get('process_lookup',{}).get('counts',{}).get('P4') or self.exterior_only())
                        and getattr(self.c.api,'p4_config',None) is not None)
        def refresh_queue_control(self):
            super().refresh_queue_control()
            if self.current_mode():
                button=self.blocks['buttonOperAll']
                button.Show=True
                button.Label='生成到当前工程'
                button.Enable=self.enable_ok() and not self.c.executed
                button.BalloonTooltipText='直接生成当前范围的 NX 工序和刀路。保留当前零件，完成后请复查。'
                if not self.c.executed:
                    self.blocks['labelInfo'].Label='当前工程 · '+current.scope(self.c.plan or {})+' · 点确定生成，保留原打开部件。'
                    self.blocks['label3'].Label='请复核刀具与模拟装夹。当前工程不自动保存，可下拉选择副本。'
                    if quick:
                        origin=tuple(context.setup_binding['mcs_origin'])
                        self.blocks['labelInfo'].Label='当前工程 · '+current.scope(self.c.plan or {})+' · '+library+(' · 零点 (%g, %g, %g)'%origin)
                        box=context.setup_binding['blank']['bounds']
                        self.blocks['label3'].Label=('毛坯 %g × %g × %g mm · 安全距离 %g mm · 模拟装夹，确认后生成。'%(
                            *(box[i+3]-box[i] for i in range(3)),context.config['clearance']))
                    import WorkbenchRimBores
                    notes=WorkbenchRimBores.notes(self.c.plan or {})
                    if notes:self.blocks['label3'].Label='确认后生成到当前工程 · '+notes[0]
                    import xc_nx_bore_groups as directional
                    other=directional.pending((self.c.plan or {}).get('process_lookup',{}))
                    review=(self.c.plan or {}).get('face_review',{})
                    if getattr(self,'regions',None):
                        self.blocks['labelInfo'].Label='当前工程 · NX 参数化 · 零点 (%g, %g, %g)'%tuple(self.c.plan['config']['mcs_origin'])
                        self.blocks['label3'].Label='确定后生成原生工序，按在制品与末道留量精修。模拟装夹，完成后请另存。'
                    elif getattr(self,'bracket',None):
                        self.blocks['labelInfo'].Label='当前工程 · 支架原生参数化 · 零点 (%g, %g, %g)'%tuple(0. if abs(v)<1.e-9 else v for v in self.c.plan['config']['mcs_origin'])
                        self.blocks['label3'].Label='确定后创建可编辑工序，按余量补加工并复核。模拟装夹，请另存。'
                    elif review.get('open_profiles'):
                        self.blocks['label3'].Label='仅生成已匹配工序 · 开口圆弧按轮廓复核，孔口倒角与侧孔另加工。'
                    if other:self.blocks['label3'].Label='仅生成已匹配工序 · 另有 %d 项换向或相交特征待核，详见特征表。'%len(other)
                    import WorkbenchAccess as access
                    review_rows=access.preview((self.c.plan or {}).get('process_lookup'))
                    if review_rows:
                        if review_rows[0][0]=='模拟装夹 · 特征覆盖':
                            self.blocks['label3'].Label='模拟装夹 · '+review_rows[0][1]
                        else:
                            self.blocks['labelInfo'].Label=review_rows[0][1]+' · '+self.blocks['labelInfo'].Label
                    import WorkbenchFeatureMap as fmap
                    coverage=review.get('coverage')
                    if getattr(self,'multiside',None) and self.multiside.get('strategy'):
                        job=self.multiside
                        self.blocks['labelInfo'].Label='当前工程 · %d 次装夹 · %d 个方向 · %d 项分区适配'%(job['fixtures'][-1]['station'],len(job['axes']),len(job['items']))
                        self.blocks['label3'].Label=job.get('custom') or '确认生成 NX 参数化工序，按在制品补加工。模拟装夹，完成后请另存。'
                    elif (coverage and not self.c.plan['process_lookup'].get('context',{}).get('allow_flip')
                          and any(tuple(v.get('dimensions',{}).get('access_axis') or ())==(0,0,-1)
                                  for v in self.c.plan['process_lookup']['items'])):
                        self.blocks['label3'].Label='识别到反面特征，本次仅首装。需要双面工序时请返回机床选择，允许翻面与侧向另装试算。'
                    elif fmap.breakdown(coverage):
                        counts=self.c.plan['process_lookup']['counts']
                        self.blocks['label3'].Label='整件识别 %d 项 · 未归属 %d 面 · 待核 %d 项 · 仅生成已匹配工序'%(
                            len(coverage['records']),len(coverage['unassigned']),counts['P5'])
                        if getattr(self,'multiside',None):
                            self.blocks['label3'].Label='多面试算 · %d 次装夹，3 个方向 · %d 项回放后核实'%(self.multiside['fixtures'][-1]['station'],len(coverage['records']))
                        elif not self.c.plan['process_lookup'].get('context',{}).get('allow_flip') and any(v['kind']=='mv_profile'for v in coverage['records']):
                            self.blocks['label3'].Label='仅首装 · 其余 %d 项待核。可重新选择允许翻面与另装，采用宽面摆正。'%counts['P5']
                return
            if self.whole_mode():
                button=self.blocks['buttonOperAll']
                button.Show=True
                button.Label='整件自动编程'
                button.Enable=bool(self.p4_active() and self.enable_ok() and not getattr(self.c,'p4_job',None))
                button.BalloonTooltipText='在独立副本中联动平面、孔、螺纹、倒扣与曲面。按残料补加工后保存、重开复查。'
                self.blocks['labelInfo'].Label='整件副本 · 保留原图。虚拟刀具、夹具仅用于验证。螺纹需单独复核牙型。'
                self.blocks['label3'].Label='选中刀库 '+library+' · 暂缓的直孔、攻丝原表按模型试算，替代项见报告。'
                return
            if self.planar_mode():
                count=region.preview(self.c.plan or {})
                button=self.blocks['buttonOperAll']
                button.Show=True
                button.Label='平面自动编程'
                button.Enable=bool(count and self.p4_active() and not self.busy and not self.c.executed and not getattr(self.c,'p4_job',None))
                button.BalloonTooltipText='正向平面试算后自动复查、按需补加工。排除孔、自由曲面及侧向装夹。'
                self.blocks['labelInfo'].Label=region.message(count) if count else '暂无可执行的平面分组，请重新匹配'
                self.blocks['label3'].Label='选中刀库 '+library+' · 点击“平面自动编程”创建副本。下方保留全件分析供核对。'
                return
            if not self.p4_active():return
            button=self.blocks['buttonOperAll']
            button.Show=True
            button.Label='验证孔加工原表' if self.bore_only() else '验证框槽原表' if self.pocket_only() else '验证外形原表' if self.exterior_only() else '生成 P4 验证副本'
            if self.bore_only():
                import WorkbenchCsvBores as bores
                h=self.c.plan['workbench_binding']['resources']['hole']['sha256']
                button.BalloonTooltipText=(bores.notice()+'。' if h==bores.OVERRIDE else '')+'在独立副本中按所选孔表及刀库逐行验证，使用测试刀柄和虚拟底板。'
            elif self.pocket_only():
                import WorkbenchCsvPocket as pocket
                bound=self.c.plan['workbench_binding']['resources']
                button.BalloonTooltipText=(pocket.library_notice(bound['frame']['sha256'])+'。' if pocket.selected_main(bound['tool_library'],bound['frame']['sha256']) else '')+'独立副本按当前刀库及型腔模板逐行验证。使用测试刀柄和虚拟底板，不放行。'
            elif self.exterior_only():button.BalloonTooltipText='在独立 NX 副本验证选中的外形原工序。使用测试刀柄和虚拟底板，不放行。'
            else:button.BalloonTooltipText='单击验证补充工艺。按住 Shift 单击，按原表验证 V4 外形、已接入的框槽、孔和曲面。仅独立副本，使用测试刀柄和虚拟底板。'
            button.Enable=not self.busy and not self.c.executed and not getattr(self.c,'p4_job',None)
        def populate(self,receipt):
            super().populate(receipt)
            self.refresh_queue_control()
        def clear_pending(self):
            if self.current_mode():return self.make_current()
            if self.planar_mode() or self.whole_mode():return self.launch_planar()
            if strategy.rear(state) and not (self.bore_only() and self.p4_active()):return 1
            if not self.p4_active():return super().clear_pending()
            if self.busy or self.c.executed or getattr(self.c,'p4_job',None):return 1
            try:
                import WorkbenchP4Batch as jobs
                import ctypes
                original=self.exterior_only() or bool(ctypes.windll.user32.GetKeyState(0x10)&0x8000)
                folder=jobs.launch(self.c,state,ui.ROOT,original=original)
                self.c.p4_job=folder
                self.c.p4_original=original
                self.refresh_queue_control()
                self.blocks['labelInfo'].Label='独立 NX 已启动，可关闭窗口。进度见 '+str(folder/'status.html')
                import os
                try:os.startfile(str(folder/'status.html'))
                except OSError:pass
                return 0
            except Exception as exc:
                self.report(exc)
                return 1
        def automatic_controls(self):
            super().automatic_controls()
            self.blocks['enumOperTemplName'].SetEnumMembers([ui.AUTO_MODE])
            self.blocks['enumOperTemplName'].ValueAsString=ui.AUTO_MODE
            self.blocks['enumOperTemplName'].Enable=False
            if 'buttonProcessSelection' in self.blocks:self.blocks['buttonProcessSelection'].Enable=False
        def shown(self):
            super().shown()
            self.setup_controls()
            if not self.error:self.refresh_queue_control()
            if not self.error and self.p4_active():
                self.blocks['label3'].Label='刀库 '+library+(' · 单击“验证孔加工原表”，在副本核对孔工序与刀具。' if self.bore_only() else ' · 单击“验证框槽原表”，在副本按所选工艺试算型腔。' if self.pocket_only() else ' · 单击“验证外形原表”，在副本试算所选外形原表。' if self.exterior_only() else ' · 单击验证 P4。按住 Shift 单击，试算原模板及已接入的 V4 外形、V6 四壁与倒角、V6/V9 框槽、V9 直孔及指定颜色曲面。仅验证副本。')
            elif not self.error and (self.c.plan or {}).get('status')=='template_review':
                self.blocks['label3'].Label='刀库 '+library+' · 五级检索结果见特征及工序列表，取消返回。' if context.plan.get('process_lookup') else '刀库 '+library+' · 仅匹配预览'
            elif not self.error:self.blocks['label3'].Label='刀库：'+library+'；'+('含外形模板：'+xc.selections(c,state)['shape'] if 'shape' in context.automatic_sources else '外形模板未启用')+'；'+('继承 NX 毛坯 / 安全平面' if (context.setup_binding or {}).get('blank') else '检查毛坯参数')+'；刀柄绑定 '+str(len(state.get('xc_tool_assemblies',{})))+' 把；螺纹孔 '+str(len(state.get('xc_threads',{}).get('bindings',[])))+' 个。应用或确定才生成。'
            if not self.error:
                self.planar_controls()
                if self.current_mode():self.refresh_queue_control()
    if quick:
        import xc_setup_binding as sb
        context.body=sb.selected_target(context.part,nx,context.setup_binding)
        context.invoke('plan')
        response=nx.BlockStyler.BlockDialog.DialogResponse.Ok
        error=None
    else:
        selector=Select(context);response=selector.run();error=selector.error
    if response==nx.BlockStyler.BlockDialog.DialogResponse.Ok and context.plan is not None:
        planner=Plan(context);answer=planner.run();error=planner.error
        if (answer==nx.BlockStyler.BlockDialog.DialogResponse.Ok and getattr(context,'current_requested',False)
                and not context.executed):
            current.generate(context,nx,ui.ROOT)
    if getattr(context,'current_job',None):
        folder,info=context.current_job
        import WorkbenchThreads as threads
        threads.invalidate(state)
        rows=current.finish(context,nx)
        state['xc_last_execution']=dict(mode='current_part',attempted=True,directory=str(folder),
            receipt=str(folder/'current.json'),result=info,resources=copy.deepcopy(context.automatic_sources))
        return rows
    receipt=context.result or {}
    file=ui.ROOT/'reports'/(context.prefix+('_execute.json' if context.executed else '_plan.json'))
    state['xc_last_execution']=dict(mode='geometry_automatic',attempted=context.executed,
        directory=str(file.parent),receipt=str(file),result={k:receipt.get(k) for k in ('ok','status','scope_complete','rolled_back','generation_committed','review_required')},
        error=error,resources=copy.deepcopy(context.automatic_sources))
    if getattr(context,'p4_job',None):
        job=context.p4_job
        original=getattr(context,'p4_original',False)
        state['xc_last_execution'].update(mode='p4_batch',attempted=True,directory=str(job),receipt=str(job/('stages.json' if original else 'native.json')))
        if getattr(context,'p4_whole',False):
            return ['整件副本计算中，包含原表、补加工与重开复查。请检查原表暂缓项和验证结果。','进度与结果 · '+str(job/'status.html')]
        if getattr(context,'p4_planar',False):
            return ['正在生成平面副本并自动复查、补加工。孔、曲面、侧向加工另列。','进度与结果 · '+str(job/'status.html')]
        return ['独立 NX 正在验证原模板，当前零件保持不变。' if original else '独立 NX 正在验证 P4 补充工艺，当前零件保持不变。','进度与结果 · '+str(job/'status.html')]
    if error and not context.executed:raise ValueError(error)
    if not context.executed and receipt.get('status')=='template_review':
        return review_lines(receipt,library,file)
    if not context.executed:
        return ['XCTOOL 自动编程已关闭，未生成新工序；原工程保持。']
    status={'generated':'已生成','generated_review_required':'刀路已生成；原生检查有警告，待复核','generated_with_unsupported':'已生成支持范围；仍有未覆盖项','failed':'失败，请查看回执'}.get(receipt.get('status'),str(receipt.get('status')))
    return ['XCTOOL 自动编程：'+status,
            '已使用确认刀库：'+library,'回执：'+str(file),
            '请核对下方新增工序与有效刀路；未支持项保留在回执中。']
