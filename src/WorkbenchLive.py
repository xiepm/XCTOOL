"""NX Session.Execute entry point. All NX operations run on the calling UI thread."""
from pathlib import Path
import hashlib
import json
import os
import sys
import traceback

_here=str(Path(__file__).resolve().parent)
if _here not in sys.path:sys.path.insert(0,_here)
from WorkbenchPaths import XC, INSTALLED as MS, DATA
EXPIRED = '168f28ff10f803f07541fb53e38fc30d8dbf412199c702db7dbc9c653e9b9cd6'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def row(text, token=''):
    return str(token) + '\t' + ' '.join(str(text).split())


VISE = '外形加工-示范配置-虎钳'
VISE_SUFFIX = ' | 虎钳'


def resources(c, choice='', snapshot=False):
    """Only selected vendor data is staged. XC requires its own contained, immutable inputs."""
    files = {}
    def read(rel):
        data = c._read(MS, rel)[1]
        files[rel] = data
        return data
    parsed = c.parse_config(read(c.CONFIG_FILE), read(c.PREFERENCES_FILE))
    settings = parsed['settings']
    selected = {key: settings[key] for key in (*c.FOLDERS, 'tool_library')}
    if choice.endswith(VISE_SUFFIX):
        selected['shape'] = VISE
        choice = choice[:-len(VISE_SUFFIX)]
    if choice:
        selected['tool_library'] = c._name(choice)
    def named(folder, name, suffix):
        ref, data = c._named(MS, folder, name, suffix)
        files[ref['relative_path']] = data
        return data
    for key, folder in c.FOLDERS.items():
        named(folder, selected[key], '.csv')
    raw = named(c.TOOL_FOLDER, selected['tool_library'], '.ms')
    version = int.from_bytes(raw[:4], 'little')
    lines = [row('模圣 · ' + label + '  ' + selected[k]) for k, label in
             [('shape','外形'), ('frame','框'), ('hole','孔'), ('tool_library','刀库')]]
    from MosmCatalog import read_catalog
    records = read_catalog(raw)
    opt = parsed['preferences']['optimization_model']
    lines += [row('当前配置 ' + settings['tool_library'] + (' · 已手动另选' if choice else '')),
              row('刀库 V%d · %d 条 · %s' % (version,len(records),'请用模圣原版编程' if version != 6 else 'XC 可读取')),
              row('模圣优化模型选项 · ' + ('开' if opt['effective'] else '关') +
                  ('（配置值）' if opt['present'] else '（读取器默认值）') + ' · 未执行优化')]
    if not snapshot:
        return lines, raw, selected, None
    if version != 6:
        raise ValueError('模圣所选刀库为 V%d，XC 只支持 V6。请在输入准备中选择兼容库。' % version)
    import ms_tool_library_reader as reader
    reader.parse_bytes(raw)
    read('Config/ms_hole_auto_cam.txt')
    for folder in c.FOLDERS.values():
        rel = next(r for r in files if r.startswith(folder + '/'))
        dec = c._csv_envelope(files[rel])['library_declaration']
        if dec:
            try:
                named(c.TOOL_FOLDER, dec['name'], '.ms')
            except c.ConfigError as e:
                if e.code != 'FILE_MISSING':
                    raise
    key = digest(json.dumps({k:digest(v) for k,v in files.items()},sort_keys=True).encode())
    root = XC / 'workbench' / 'XCWB_resources' / key
    for rel, data in files.items():
        path = root / rel
        c._no_links(path, XC)
        path.parent.mkdir(exist_ok=True, parents=True)
        if not path.exists():
            with path.open('xb') as f:
                f.write(data)
        if path.read_bytes() != data or c._read(MS, rel)[1] != data:
            raise ValueError('模圣资源发生变化，请刷新后重试。')
    contract = c.resolve(reference_root=root, selections=selected)
    if not contract['ok']:
        raise ValueError(str([d['errors'] for d in contract['domains'].values() if not d['ok']]))
    return lines, raw, selected, contract


def libraries(c):
    from MosmCatalog import read_catalog
    rows, pairs = [], []
    for path in sorted((MS / c.TOOL_FOLDER).glob('*.ms')):
        try:
            data = c._named(MS, c.TOOL_FOLDER, path.stem, '.ms')[1]
            lib = read_catalog(data)
        except (ValueError, OSError, c.ConfigError):
            continue
        version = int.from_bytes(data[:4],'little')
        rows.append(row('%s · V%d · %d 条' % (path.stem,version,len(lib)),path.stem))
        if version != 6:
            continue
        # Show an explicit alternative only if the installed adapter accepts its bytes and tools.
        try:
            import xc_shape_source_native as shape
            import xc_shape_source_program as program
            pair = path.stem + VISE_SUFFIX
            contract = resources(c,pair,True)[3]
            if contract['domains']['shape']['strategy']['sha256'] == shape.STRATEGY_SHA and program.plan(contract)['ready_for_geometry_binding']:
                pairs.append(row('虎钳外形 + %s · %d 条' % (path.stem,len(lib)),pair))
        except (ValueError, OSError, c.ConfigError):
            continue
    return rows + pairs


def get_setup(session, part):
    if part is not None and session.IsCamSessionInitialized():
        try:
            return part.CAMSetup
        except Exception:
            return None


def enter_cam(session,part):
    """An already loaded PRT can still be in Gateway with no CAM session."""
    if part is None:raise ValueError('请先打开并保存本地 PRT 零件')
    try:
        if not session.IsBatch and session.ApplicationName!='UG_APP_MANUFACTURING':
            session.ApplicationSwitchImmediate('UG_APP_MANUFACTURING')
        if not session.IsCamSessionInitialized():session.CreateCamSession()
    except Exception as exc:
        raise ValueError('进入加工未完成，请在 NX 完成加工初始化，再重试。'+str(exc)) from exc
    if not session.Parts.Work or session.Parts.Work.Tag!=part.Tag:
        raise ValueError('切换加工时工作部件发生变化，请重新选择零件')
    setup=get_setup(session,part)
    if not setup or not setup.Tag:
        raise ValueError('请完成 NX 的加工环境设置，建立 MCS 和 WORKPIECE 后重试')
    return setup


def prepare(session, part, c, choice):
    lines = []
    if part is None:
        lines.append(row('请在 NX 打开部件，或点击功能区的“打开”。'))
    else:
        solids = [b for b in part.Bodies if b.IsSolidBody]
        lines += [row('当前工作部件  ' + str(part.Leaf)),
                  row('实体 %d  ·  面 %d  ·  %s' % (len(solids),sum(len(b.GetFaces()) for b in solids),('毫米' if part.PartUnits == sys.modules['NXOpen'].BasePart.Units.Millimeters else '英寸')))]
        p = part.WCS.CoordinateSystem.Origin
        lines.append(row('WCS 原点  %.4g / %.4g / %.4g' % (p.X,p.Y,p.Z)))
        setup = get_setup(session, part)
        if setup:
            groups = list(setup.CAMGroupCollection)
            mcs = [g.Name for g in groups if type(g).__name__ == 'OrientGeometry']
            lines += [row('MCS  ' + ('、'.join(mcs) or '未找到')),
                      row('NX 工序 %d  ·  刀具 %d' % (len(list(setup.CAMOperationCollection)),
                            sum(isinstance(g,sys.modules['NXOpen'].CAM.Tool) for g in groups)))]
        else:
            lines.append(row('未检测到 CAM 设置，请先进入加工并初始化。'))
    try:
        lines.append(row('以下为配置文件默认值；本批以原生窗口实际选择为准'))
        lines += resources(c, choice)[0]
        dll = MS / 'Startup/libmsstartup_x64.dll'
        if digest(dll.read_bytes()) == EXPIRED:
            lines.append(row('模圣启动签名提示 · 原版命令以实际运行结果为准'))
    except Exception as e:
        lines.append(row('模圣资源未就绪 · ' + str(e)))
    return lines


def recognition(part):
    import NXOpen as nx
    import WorkbenchGeometryPreview as isolate
    if part is None:raise ValueError('请先打开零件')
    return isolate.preview(part,nx)


def _recognition(part,proof):
    import complex_cam as core
    import xc_feature_recognition as xr
    import NXOpen as nx
    import xc_native_features as native
    import WorkbenchAutoCam as auto
    if part is None:raise ValueError('请先打开零件')
    binding=None
    if get_setup(nx.Session.GetSession(),part):
        binding=auto.setup_values(part,nx).get('setup_binding')
    result = core.analyze(part,setup_binding=binding)
    if not result['ok']:
        raise ValueError(str(result['errors']))
    a = result['analysis']
    body = next(b for b in part.Bodies if int(b.Tag)==a['body_tag'])
    native.enrich(body,a)
    graph=xr.recognize_extended(a)
    import WorkbenchFaceReview as review, WorkbenchFeatureMap as fmap
    import xc_auto_plan as planner,xc_part_process_config as cfg,WorkbenchQuick as quick
    from xc_hole_strategy import load_hole_table
    # The geometry button has no job selection. Use the portable reference
    # catalogs transiently, never confirm a user's tools or create operations.
    bound=auto.resources(cfg,quick.proposal(cfg,dict(events=[])))
    catalog=planner.strategies.load_frame_catalog(interpretation_units='mm',
        path=bound['frame']['path'],expected_sha256=bound['frame']['sha256'])
    preview=dict(analysis=a)
    found,*_=planner.identify(part,body,a,graph,bound,catalog,preview)
    scan=preview.get('nx_feature_recognition',{})
    if scan.get('status')=='ok' and 'face_inventory' in scan:
        ht=load_hole_table(bound['hole']['path'],expected_sha256=bound['hole']['sha256'],interpretation_units='mm')
        layer=preview['feature_coverage']=planner.feature_coverage.build(a,found,scan,catalog,ht,planner.template_match)
        planner.nx_classification.refine(a,found,scan,layer,planner.template_match)
    detail=preview['face_review']=review.suggest(part,body,nx,a,proof)
    review.classify(preview)
    review.evaluate_surfaces(preview,body,nx)
    detail['coverage']=fmap.build(preview)
    features=graph['features']
    regions={i['feature_id']:i for i in graph['extensions']['horizontal_regions']}
    labels = {'closed_pocket':'封闭型腔','open_pocket':'开放型腔','blind_bore_floor':'盲孔底面',
              'horizontal_region':'水平区域','cylindrical_hole':'圆柱孔','curved_surface_region':'曲面区域',
              'boss_or_top_plane':'凸台或顶面','platform_with_islands':'带岛平台','circular_boss_top':'圆形凸台顶面'}
    lines=[row(title+' · '+value) for title,value in review.summary(detail)]
    if proof['changed']:
        lines.append(row('已在独立副本中优化。原件未改动。请用自动编程在优化后匹配，临时面不能回选。'))
    if detail['coverage']['records']:
        for item in detail['coverage']['records']:
            token='' if proof['changed'] else 'faces:'+','.join(map(str,item['face_tags']))
            lines.append(row('%s · %s · %s · %s'%(item['id'],item['label'],item['direction'],item['description']),token))
        for ref in detail['coverage']['references']:
            token='' if proof['changed'] else 'faces:'+str(ref['tag'])
            lines.append(row('外形参考 · %s · 包围尺寸 %g × %g mm'%(ref['direction'],*ref['span_mm']),token))
        if not detail['coverage']['native_review'] and not detail['coverage']['unassigned']:return lines
    lines.append(row('以下为正面原始候选，仅供复核，不叠加计数 · %d 项'%len(features)))
    labels.update(rounded_rectangular_pocket='圆角矩形型腔',capsule_slot='腰型槽',closed_planar_region='闭合平面',
                  single_island_floor='单岛型腔',multi_island_floor='多岛型腔',concave_planar_region='凹形平面')
    for f in features:
        region=regions.get(f['id'],{})
        kind=region.get('independent_kind')
        if kind not in labels:kind=f['kind']
        tags=f.get('seed_face_tags') or f.get('face_tags') or []
        note=' · 边界待核对' if region and region['boundary']['status']!='proven' else ''
        if proof['changed']:
            lines.append(row('%s · %s · %d 面%s'%(f['id'],labels.get(kind,kind),len(tags),note)))
            continue
        lines.append(row('%s · %s · 深度 %s mm · 面 %s%s' %
                         (f['id'],labels.get(kind,kind),f.get('depth_mm','未知'),tags,note), 'faces:'+','.join(map(str,tags))))
    return lines


def program(session, part, cam, *, group_paths=None):
    """Optionally collect display paths during the same Program Order traversal."""
    setup = get_setup(session, part)
    if not setup:
        raise ValueError('请先在 NX 加工中打开含 CAM 设置的部件。')
    order = cam.CAMSetup.View.ProgramOrder
    root = setup.GetRoot(order)
    def walk(group, path=()):
        if group_paths is not None:
            tag = int(group.Tag)
            if tag in group_paths:
                raise ValueError('程序组重复或循环，请重新读取')
            # Skip the NX root for descendants. Do not infer a setup from
            # prefixes or rewrite manual names, even for nested hole chains.
            name = group.Name or '未分组'
            if group is not root:
                path = path + (name,)
            group_paths[tag] = ' / '.join(path) or name
        members = list(group.GetMembers())
        for i, obj in enumerate(members):
            if isinstance(obj,cam.Operation):
                yield group, members, i, obj
            elif isinstance(obj,cam.NCGroup):
                yield from walk(obj, path)
    return setup, list(walk(root))


def token(part, group, members, op):
    state = (int(part.Tag), int(group.Tag), [(int(x.Tag),str(x.Name)) for x in members], int(op.Tag))
    return digest(repr(state).encode())


def move(session, part, nx, selected, direction):
    cam = nx.CAM
    setup, entries = program(session, part, cam)
    found = [(g,m,i,o) for g,m,i,o in entries if token(part,g,m,o)==selected]
    if len(found)!=1:
        raise ValueError('部件或工序顺序已变化，请重新读取并选择。')
    group, members, i, op = found[0]
    j = i + direction
    if not 0 <= j < len(members) or not isinstance(members[j],cam.Operation):
        raise ValueError('仅允许与同组相邻工序交换，不能越过程序组。')
    expected = [int(o.Tag) for o in members]
    expected[i],expected[j] = expected[j],expected[i]
    mark = session.SetUndoMark(nx.Session.MarkVisibility.Visible, 'XCtool reorder')
    try:
        paste = cam.CAMSetup.Paste.Before if direction<0 else cam.CAMSetup.Paste.After
        setup.MoveObjects(cam.CAMSetup.View.ProgramOrder,[op],members[j],paste)
        if [int(o.Tag) for o in group.GetMembers()] != expected:
            raise ValueError('NX 回读顺序与目标不一致。')
    except Exception:
        session.UndoToMark(mark,None)
        raise


def operations(session, part, cam, c, choice):
    _, entries = program(session, part, cam)
    lines, names = [], None
    try:
        from MosmCatalog import read_catalog, index_tools, describe
        if choice:
            _,raw,selected,_=resources(c,choice)
            names=index_tools(read_catalog(raw))
            lines.append(row('模圣刀库 · '+selected['tool_library']+' · 按名称对照'))
        else:
            import MosmNative
            _,names=MosmNative.inventory(c,MS)
            lines.append(row('V9 原库与已审计派生库 · 按唯一名称对照'))
    except Exception as e:
        lines.append(row('模圣刀库无法核对 · ' + str(e)))
    for g, members, i, op in entries:
        tool = op.GetParent(cam.CAMSetup.View.MachineTool)
        name = str(tool.Name) if isinstance(tool,cam.Tool) else ''
        match = '' if names is None or not name else ' · ' + describe(names,name)
        try:
            length = op.GetToolpathLength()
            state = {'0':'已输出','1':'待后处理','2':'需重算','4':'已批准','Complete':'已输出','Repost':'待后处理','Regen':'需重算','Approved':'已批准'}.get(str(op.GetStatus()).split('.')[-1],'状态未知')
            path = ('%.2f / %.2f min · %s' % (length,op.GetToolpathTime(),state)) if op.AskPathExists() and length>0 else '无有效刀路'
        except Exception:
            path = '长度未读到'
        lines.append(row('%s / %s · %s%s · %s' % (g.Name,op.Name,name or '未指定刀具',match,path),
                         token(part,g,members,op)))
    return [row('NX 程序顺序 · %d 道工序 · 长度按部件单位' % len(entries))] + lines


def record_name_failure(part,state,callback):
    if state is not None:
        callback(state)
        return
    # A directly executed journal has no open v4 task object.
    import WorkbenchActions as actions
    from types import SimpleNamespace
    path=actions.task_path(SimpleNamespace(DATA=DATA),part)
    task=actions.load_task(path)
    callback(task)
    actions.m.write_json(path,task)


def bind_source_names(dialog,nx,state=None):
    """Cover the original and the resource-bound dialogs without changing the request."""
    if not dialog.ready or getattr(dialog,'xc_labels_bound',False):return
    generator=dialog.control.generator
    def generate(part,*args,**kwargs):
        import WorkbenchProcess as process
        before=process.snapshot_ids(part)
        try:
            result=generator(part,*args,**kwargs)
            if not isinstance(result,dict):raise ValueError('源模板未返回有效工序回执')
        except Exception as exc:
            record_name_failure(part,state,lambda task:process.legacy_exception(part,nx,before,task,exc))
            raise
        process.finish_legacy(part,nx,before,result,dialog.directory,source=True)
        if result.get('xc_display_error'):
            record_name_failure(part,state,lambda task:process.remember_legacy_error(task,part,before,result))
        return result
    dialog.control.generator=generate
    dialog.xc_labels_bound=True


def source_preview(plan,rows,part=None):
    import WorkbenchLabels as labels, WorkbenchProcess as process, WorkbenchStations as stations
    if not rows:return []
    ops=[op for batch,key in [('shape_batch','operations'),('frame_batch','groups'),('hole_batch','operations')]
             for op in plan[batch][key]]
    if len(rows)!=len(ops):raise ValueError('模板工序预览与原表行数不符')
    preview=stations.PreviewNames(part)
    entries={op['name']:op for op in ops}
    names=[op['name'] for op in ops if not op.get('source_geometry_rejected')]
    titles=process.titles(names,entries,{},preview.occupied)
    result=[(preview.station(1),'当前装夹 · 依所选 MCS 核对零点与方向')]
    for op,(raw,detail) in zip(ops,rows):
        key=op['name']
        if detail.partition('；')[0]!=key:raise ValueError('模板工序预览顺序已改变 '+key)
        label=('略过 · '+labels.operation(key,op,{})) if op.get('source_geometry_rejected') else titles[key]
        result.append((label,raw+' · '+detail))
    return result


def source_dialog_rows(dialog,rows):
    """Preview mutable choices, then show only the names committed by this dialog."""
    if not rows:return []
    if not dialog.control.attempted:
        return source_preview(dialog.display_plan,rows,dialog.part)
    # NX restores the dialog after Apply. Re-running the preview would now
    # count our own groups and operations as occupied by other batches.
    result=dialog.control.result or {}
    display=result.get('xc_display')
    if not display or result.get('xc_display_error'):
        return [('命名待核',title+' · '+text) for title,text in rows]
    remaining={text.partition('；')[0]:title+' · '+text for title,text in rows}
    actual=[]
    if display.get('program'):
        actual.append((display['program']['label'],'加工程序 · 仅仿真复核'))
    for group in display['stations']:
        actual.append((group['label'],'已生成 · %d 道 · 仅仿真复核'%len(group['operations'])))
        for key in group['operations']:
            actual.append((display['labels'][key],remaining.pop(key,key)))
    actual.extend(('预览项未保留',text) for text in remaining.values())
    return actual


def direct_source_dialog(base,nx,roles,blocks):
    """Journal / original XC command. Never translate the enum's binding keys."""
    import WorkbenchLabels as labels
    class NamedSource(base):
        def captions(self):
            if not self.ready:return
            previous=self.syncing
            self.syncing=True
            try:
                for role,key in blocks.items():
                    block=self.blocks[key]
                    text=roles[role]+' · '+labels.template(block.ValueAsString)
                    if block.Label!=text:block.Label=text
            finally:self.syncing=previous
        def initialize(self):
            super().initialize()
            bind_source_names(self,nx)
            self.captions()
        def shown(self):
            super().shown()
            self.captions()
        def update(self,block):
            result=super().update(block)
            if self.ready and not self.syncing:self.captions()
            return result
        def completed_controls(self):
            super().completed_controls()
            self.captions()
        def render(self,rows):
            return super().render(source_dialog_rows(self,rows))
    return NamedSource


def auto_dialog(nx, part, c, choice):
    import xc_part_source_ui as ui,WorkbenchLabels as labels
    if choice:
        _, _, selected, contract = resources(c,choice,True)
        root = Path(contract['request']['reference_root'])
    class LiveDialog(ui.Dialog):
        def initialize(self):
            super().initialize()
            bind_source_names(self,nx)
            if self.ready and choice:
                self.control.reference_root = root
                for k, key in ui.BLOCKS.items():
                    self.blocks[key].Label=ui.ROLES[k]+' · '+labels.template(selected[k])
                    self.blocks[key].SetEnumMembers([selected[k]])
                    self.blocks[key].ValueAsString = selected[k]
                self.initial_values['selections'] = selected.copy()
        def render(self,rows):
            return super().render(source_dialog_rows(self,rows))
        def apply(self):
            if not choice:return super().apply()
            try:
                changed = not self.control.attempted and resources(c,choice,True)[3]['contract_id'] != contract['contract_id']
            except Exception as e:
                self.error(e)
                return 1
            if changed:
                self.control.invalidate()
                self.blocks['labelStatus'].Label = '模圣配置已变化，请关闭并重新打开。'
                return 1
            return super().apply()
    dialog = (LiveDialog if choice else direct_source_dialog(ui.Dialog,nx,ui.ROLES,ui.BLOCKS))(nx)
    dialog.run()
    if dialog.last_error:
        raise ValueError(dialog.last_error)
    return receipt_rows(ui, dialog)


def receipt_rows(ui, dialog):
    if not dialog.control.attempted:
        return [row('未请求生成 · 已关闭匹配窗口')]
    result = dialog.control.result or {}
    rows = [row(ui.result_status(result)),row('回执 · ' + str(dialog.directory))]
    if result.get('xc_display_error') and row(result['xc_display_error'])!=rows[0]:
        rows.insert(0,row(result['xc_display_error']))
    display=result.get('xc_display') or {}
    if display.get('program'):
        rows.append(row(display['program']['label']+' · 加工程序'))
    for fixture in display.get('stations',[]):
        rows.append(row('%s · %d 道工序'%(fixture['label'],len(fixture['operations']))))
        for op in fixture['operations']:
            rows.append(row(display['labels'][op]+' · '+op))
    for stage,detail in result.get('stages',{}).items():
        err = detail.get('error') or {}
        rows.append(row('%s · %s · 创建 %d 道工序' % (stage,
            '完成' if detail.get('ok') else err.get('message','未完成'),len(detail.get('created_operations',[])))))
    if not result.get('ok'):
        rows.append(row('可能保留部分对象，先检查当前工序，不要直接重复生成。'))
        rows.append(row((result.get('error') or {}).get('message','未返回成功状态')))
    return rows


def dispatch(action, choice, selected):
    import NXOpen as nx
    import NXOpen.CAM, NXOpen.BlockStyler
    import xc_part_process_config as c
    session = nx.Session.GetSession()
    part = session.Parts.Work
    if action.startswith('v4.'):
        import WorkbenchActions
        return WorkbenchActions.dispatch(action[3:],choice,selected,sys.modules[__name__],c,nx,session,part)
    if action in ('vacuum','catalog','begin','existing','batch','generate','posts','post','clsf','folder','receipt'):
        import MosmNative
        from types import SimpleNamespace
        return MosmNative.dispatch(action,selected,SimpleNamespace(MS=MS,DATA=DATA,row=row,program=program),c,nx,session,part)
    if action=='prepare':
        return prepare(session,part,c,choice)
    if action=='libraries':
        return libraries(c)
    if action in ('ms_tools','ms_check','match','compare','ms_audit'):
        from MosmCatalog import read_catalog
        import MosmPreview as preview
        _, raw, current, _ = resources(c,choice)
        if action=='ms_tools':
            records = read_catalog(raw)
            return [row('模圣 · %s · %d 条 · 直径为原始值' % (current['tool_library'],len(records)))] + [
                row('%s · Ø%g · 类型 %d · 用途项 %d' % r) for r in records]
        if action in ('match','compare','ms_audit') and part is None:
            raise ValueError('请先打开 NX 工作部件。')
        if action=='compare':
            note, ranked = preview.preview(c,MS,current,raw,part,compare=True)
            suffix = VISE_SUFFIX if choice.endswith(VISE_SUFFIX) else ''
            return [row('按唯一同名刀具种数排序 · 不代表工艺可用'),row(note)] + [
                row(label,name+suffix) for _,name,label in ranked]
        if action=='ms_audit':
            import NXOpen.UF
            lines = preview.audit(program(session,part,nx.CAM)[1],nx.CAM,nx.UF.UFSession.GetUFSession(),
                raw,current['tool_library'],part.PartUnits == nx.BasePart.Units.Millimeters)
        else:
            lines = preview.preview(c,MS,current,raw,part if action=='match' else None)
        return [row(s) for s in lines]
    if part is None:
        raise ValueError('请先打开 NX 工作部件。')
    if action in ('templates','tools','verify'):
        import xc_command_ui
        reply = json.loads(xc_command_ui.main(action))
        if not reply.get('ok'):
            raise ValueError(reply.get('error') or reply.get('status'))
        return [row(reply.get('last_action_status') or 'XC 窗口已关闭，未提交操作。')]
    if action=='recognize':
        return recognition(part)
    if action in ('xc_preview','xc_match'):
        import xc_part_source_ui as ui
        contract = resources(c,choice,True)[3] if action=='xc_preview' else c.resolve()
        plan = ui.native.matching_preview(part,contract,blank_distance=0.,name_prefix='XCWB')
        return [row('预览 %d 道 · 缺刀 %d · 限制 %d · 方向距离 0 mm' %
                (plan['operation_count'],len(plan['missing_tool_operations']),len(plan['generation_gaps'])))] + [
                row('%s · %s' % pair) for pair in source_preview(plan,ui.plan_rows(plan),part)]
    if action in ('auto','ms_auto'):
        if not get_setup(session,part):
            raise ValueError('请先进入加工，建立 CAM 设置和 MCS。')
        if action=='ms_auto' and not choice:
            choice = resources(c,'')[2]['tool_library']
        return auto_dialog(nx,part,c,choice if action=='ms_auto' else '')
    if action in ('up','down','operations'):
        if action!='operations':
            move(session,part,nx,selected,-1 if action=='up' else 1)
        return operations(session,part,nx.CAM,c,choice)
    raise ValueError('未知工作台命令')


def run(action, choice='', selected=''):
    paths = sys.path[:]
    sys.path[:0] = [str(Path(__file__).resolve().parent),str(XC)]
    prior=[]
    try:
        import WorkbenchActions
        prior=WorkbenchActions.before_command(action,sys.modules[__name__])
        rows = dispatch(action,choice,selected)+prior
        result = '\n'.join(rows) or row('没有可用记录。')
    except Exception as e:
        detail = {
            'SOURCE_SHAPE_STRATEGY_NOT_QUALIFIED':'当前外形模板未通过 XC 适配。实际为虎钳装夹时，可在输入准备选择明确标为“虎钳外形”的组合。',
            'SOURCE_SHAPE_MATCHING_NOT_READY':'外形模板与刀库不匹配，请核对装夹和所选刀库。',
        }.get(str(e),str(e))
        result = '\n'.join([row('未完成 · ' + detail)]+prior)
        DATA.mkdir(parents=True,exist_ok=True)
        with (DATA/'live-errors.log').open('a',encoding='utf8') as f:
            traceback.print_exc(file=f)
    finally:
        sys.path[:] = paths
    return result
