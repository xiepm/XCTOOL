"""XCTOOL provider state and UI binding. Reuses the installed XC source executor."""
import math
import json,time
from pathlib import Path
import MosmNative as m
import WorkbenchLabels as labels
from MosmCatalog import read_catalog,index_tools

from WorkbenchPaths import XC, INSTALLED as INSTALLED_ROOT
SUPPLEMENT_ROOT=XC/'workbench/XCWB_supplements'

DEDICATED_ROOT=XC/'workbench/XCWB_dedicated'
PILOT_ROOT=XC/'workbench/XCWB_pilotpacks'
MEASURE_ROOT=XC/'workbench/XCWB_measurements'

ROLES={'tool_library':'刀库','shape':'外形模板','frame':'框模板','hole':'孔模板'}

def selections(c,state):
    defaults=c.resolve()['config']['settings']
    return {k:state.get('xc_selection',{}).get(k,{}).get('name',defaults[k]) for k in ROLES}

def selection_key(c,state,role):
    saved=state.get('xc_selection',{}).get(role,{})
    if 'selection_key' in saved:return saved['selection_key']
    if 'name' in saved:return saved['name']
    return selections(c,state)[role]


def item(c,role,key):
    m.require(role in ROLES,'未知资源类型')
    if key.startswith('dedicated::'):
        m.require(role=='tool_library','专用刀具版只用于刀库')
        import WorkbenchDedicatedPack as dedicated
        return dedicated.resolve(c,key)
    if key.startswith('pilotpack::'):
        m.require(role=='tool_library','补充底孔钻只用于刀库')
        import WorkbenchPilotPack as packs
        return packs.resolve(c,key)
    if key.startswith('measured::'):
        m.require(role=='tool_library','实测校订只支持刀库')
        import WorkbenchToolMeasures as measures
        return measures.resolve(c,key)
    installed=key.startswith('installed::')
    supplement=key.startswith('supplement::')
    m.require(not supplement or role in ('frame','hole'),'增补目录只支持框槽和孔模板')
    name=key.split('::',1)[1] if installed or supplement else key
    root=SUPPLEMENT_ROOT if supplement else INSTALLED_ROOT if installed else c.REFERENCE_ROOT
    folder,ext=(c.TOOL_FOLDER,'.ms') if role=='tool_library' else (c.FOLDERS[role],'.csv')
    ref,raw=c._named(root,folder,c._name(name),ext)
    out=dict(name=name,sha256=m.sha(raw),selection_key=key,
             origin='supplement' if supplement else 'installed' if installed else 'reference',path=ref['path'])
    if role=='tool_library':
        import ms_tool_library_reader as reader
        parsed=reader.parse_bytes(raw)
        out.update(version=parsed['version_word']['value'],record_count=parsed['record_count']['value'])
        m.require(out['record_count']>0,'刀库为空')
    else:
        version=c._csv_envelope(raw)['version']['value']
        m.require(version in c.SUPPORTED_ENVELOPES[role],'模板版本不受 XC 解析器支持')
        out['version']=version
        if supplement:
            declaration=c._csv_envelope(raw)['library_declaration']
            m.require(declaration and declaration.get('name'),'增补表缺少绑定刀库')
            out['required_tool_library']=declaration['name']
    return out


def choices(c,role):
    folder,ext=(c.TOOL_FOLDER,'.ms') if role=='tool_library' else (c.FOLDERS[role],'.csv')
    result=[]
    roots=[(INSTALLED_ROOT,'installed::'),(c.REFERENCE_ROOT,'')]
    if role in ('frame','hole'):
        roots.insert(0,(SUPPLEMENT_ROOT,'supplement::'))
    for root,prefix in roots:
        for p in sorted((root/folder).glob('*'+ext)):
            try:result.append(item(c,role,prefix+p.stem))
            except (ValueError,OSError,KeyError):continue
    if role=='tool_library':
        if DEDICATED_ROOT.is_dir():
            import WorkbenchDedicatedPack as dedicated
            try:result.append(item(c,role,dedicated.KEY))
            except (ValueError,OSError,KeyError):pass
        if PILOT_ROOT.is_dir():
            import WorkbenchPilotPack as packs
            for name in packs.PACKS:
                try:result.append(item(c,role,packs.PREFIX+name))
                except (ValueError,OSError,KeyError):continue
        for path in sorted(MEASURE_ROOT.glob('*/measurements.csv')):
            try:result.append(item(c,role,'measured::'+path.parent.name))
            except (ValueError,OSError,KeyError):continue
    return result


def same_bundled_asset(saved,current):
    # Only the installation root may move. A matching filename is insufficient.
    if current.get('origin') not in ('installed','supplement','reference'):return False
    for key in ('origin','selection_key','name','sha256'):
        if not current.get(key) or saved.get(key)!=current[key]:return False
    try:
        from WorkbenchPaths import ROOT
        rel=Path(current['path']).resolve().relative_to(ROOT.resolve())
        if rel.parts[0]!='runtime':return False
        old=Path(saved['path'])
        if not old.is_absolute() or old.parts[-len(rel.parts):]!=rel.parts:return False
        line=current['sha256']+'  '+rel.as_posix()
        return line in (ROOT/'payload.sha256').read_text('utf8').splitlines()
    except (IndexError,OSError,KeyError,ValueError,TypeError):return False


def selected_item(c,state,role):
    current=item(c,role,selection_key(c,state,role))
    saved=state.get('xc_selection',{}).get(role)
    if saved:
        m.require(current['sha256']==saved['sha256'],ROLES[role]+'已变化，请重新确认：'+saved['name'])
        if 'path' in saved and current['path']!=saved['path']:
            m.require(same_bundled_asset(saved,current),ROLES[role]+'来源已变化，请重新确认')
    return current


def publish_snapshot_file(target,data):
    # Two independent NX sessions may stage the same resource at the same instant.
    # Publish complete bytes atomically, never replace a different existing file.
    import os,tempfile,time
    if not target.exists():
        fd,name=tempfile.mkstemp(prefix='.xc-',suffix='.part',dir=target.parent)
        try:
            with os.fdopen(fd,'wb') as out:
                out.write(data)
            try:
                if os.name=='nt':
                    os.rename(name,target)  # Windows refuses to overwrite an existing destination
                else:os.link(name,target)
            except FileExistsError:
                pass
            except PermissionError:
                if os.name!='nt' or not target.is_file():raise
        finally:
            Path(name).unlink(missing_ok=True)
    # NTFS may deny a reader during another publisher's final MoveFile.
    for i in range(8):
        try:
            actual=target.read_bytes()
            break
        except PermissionError:
            if i==7 or os.name!='nt':raise
            time.sleep(.004*(i+1))
    m.require(actual==data,'XC 资源快照不一致，请检查：'+str(target))

def staged_root(c,state,domains):
    # Mixed reference/installed choices become immutable byte-identical XC inputs.
    # Recheck original files on every call, including before plan and execution.
    items={role:selected_item(c,state,role) for role in ('tool_library',*domains)}
    for entry in items.values():
        if entry['origin']=='supplement':
            expected=entry['required_tool_library']
            actual=items['tool_library']
            m.require(actual['origin'] in ('installed','measured') and actual['version']==9 and actual['name']==expected,
                      entry['name']+' 需先确认本机 V9 刀库 '+expected+'，请核对框表和孔表')
    if all(v['origin']=='reference' for v in items.values()):return c.REFERENCE_ROOT
    files={}
    for rel in (c.CONFIG_FILE,c.PREFERENCES_FILE,'Config/ms_hole_auto_cam.txt',
                'Config/ms_cam_merge_oper.txt'):
        try:files[rel]=c._read(c.REFERENCE_ROOT,rel)[1]
        except c.ConfigError as exc:
            if rel in (c.CONFIG_FILE,c.PREFERENCES_FILE) or exc.code!='FILE_MISSING':raise
    for role,current in items.items():
        folder,ext=(c.TOOL_FOLDER,'.ms') if role=='tool_library' else (c.FOLDERS[role],'.csv')
        raw=Path(current['path']).read_bytes()
        m.require(m.sha(raw)==current['sha256'],'资源在读取时变化，请重新确认')
        files[folder+'/'+current['name']+ext]=raw
        if role!='tool_library':
            declaration=c._csv_envelope(raw)['library_declaration']
            if declaration and declaration['name'].casefold()!=items['tool_library']['name'].casefold():
                origin=INSTALLED_ROOT if current['origin']=='installed' else c.REFERENCE_ROOT
                try:
                    ref,data=c._named(origin,c.TOOL_FOLDER,declaration['name'],'.ms')
                    relative=ref['relative_path']
                    m.require(relative not in files or files[relative]==data,'模板声明刀库同名但来源不同，请核对')
                    files[relative]=data
                except c.ConfigError as exc:
                    if exc.code!='FILE_MISSING':raise
    digest=m.sha(json.dumps({k:m.sha(v) for k,v in files.items()},sort_keys=True).encode())
    root=c.ROOT/'workbench/XCWB_xctool_resources'/digest
    for rel,data in files.items():
        target=root/rel;c._no_links(target,c.ROOT)
        target.parent.mkdir(parents=True,exist_ok=True)
        publish_snapshot_file(target,data)
    for role,current in items.items():
        m.require(selected_item(c,state,role)==current,'资源在绑定时变化，请重新确认')
    return root


def confirm(c,state,role,name):
    chosen=item(c,role,name)
    state.setdefault('xc_selection',{})[role]=dict(chosen,confirmed_at=time.time())
    state.pop('number_plan',None)
    state.pop('post_binding',None)
    state['events'].append(dict(action_id='xc_resource_apply',actual_provider='XCTOOL',
        role=role,resource=chosen,lifecycle_state='CONFIRMED',time=time.time()))
    return chosen

def contract(c,state,required=False,source_mode=False):
    saved=state.get('xc_selection',{})
    if required:m.require('tool_library' in saved,'请先选择 XCTOOL 刀库并点“确认使用”')
    for role in saved:selected_item(c,state,role)
    domains=('shape','frame','hole') if source_mode else ('frame','hole')
    selected=selections(c,state)
    result=c.resolve(reference_root=staged_root(c,state,domains),domains=domains,
                     selections={k:selected[k] for k in ('tool_library',*domains)})
    if required:
        import xc_shape_source_native as shape
        if source_mode:m.require(result['domains']['shape']['strategy']['sha256']==shape.STRATEGY_SHA,'XCTOOL 当前仅验证虎钳外形模板；请在工序模板中明确选择“外形加工-示范配置-虎钳”，实际装夹也须对应。')
        errors=result.get('errors',[])+[e for d in result['domains'].values() for e in d.get('errors',[])]
        m.require(result['ok'],'刀库与工艺未匹配：'+json.dumps(errors,ensure_ascii=False))
    return result

class ToolIndex(dict):
    def __init__(self,*args,source_records=None,library_path=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.source_records=source_records or {}
        self.library_path=library_path
        self.native_matches={}
        self.native_match_errors={}
    def resolve_native_tool(self,tool,diameter,uf):
        self.native_matches.pop(int(tool.Tag),None)
        self.native_match_errors.pop(int(tool.Tag),None)
        try:identity=tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)
        except Exception:return self.resolve_tool(str(tool.Name),diameter)
        if identity.startswith('catalog:'):
            import WorkbenchCatalogCutters as cat
            try:
                code=identity.split(':')[1]
                t=cat.spec(code)
                cat.require(self.library_path and m.sha(Path(self.library_path).read_bytes())==cat.V9,
                            '厂家补充刀具须与对应 V9 刀库一起使用')
                cat.verify(tool,t)
                nominal=t['dimensions_mm']['D']
                cat.require(diameter is not None and abs(diameter-nominal)<1.e-6,'厂家刀径不符')
                self.native_matches[int(tool.Tag)]=dict(basis='manufacturer_catalog',source_id=identity,
                    source_diameter_mm=nominal,effective_diameter_mm=nominal,manufacturer_url=t['source'],
                    physical_tool_verified=False)
                return [(t['name'],nominal,0,0)]
            except Exception as exc:
                self.native_match_errors[int(tool.Tag)]=str(exc)
                return []
        found=self.source_records.get(identity)
        if not found:
            import WorkbenchCatalogCutters as cat
            if identity.startswith(cat.SUPPLEMENT_DRILLS+':'):
                try:
                    m.require(self.library_path and m.sha(Path(self.library_path).read_bytes())==cat.V9,
                              '配套钻头须与对应 V9 刀库一起使用')
                    t=cat.verify_supplement(tool,identity,diameter)
                    nominal=t['dimensions_mm']['D']
                    self.native_matches[int(tool.Tag)]=dict(basis='supplement_drill',source_id=identity,
                        source_diameter_mm=nominal,effective_diameter_mm=nominal,physical_tool_verified=False)
                    return [(t['name'],nominal,0,0)]
                except Exception as exc:
                    self.native_match_errors[int(tool.Tag)]=str(exc)
                    return []
            try:return self.resolve_tap(tool,identity)
            except Exception as exc:
                self.native_match_errors[int(tool.Tag)]=str(exc)
                return []
        record,fields=found
        try:
            actual={key:float(uf.Param.AskDoubleValue(tool.Tag,key)) for key in fields}
            if any(not math.isfinite(actual[key]) or abs(actual[key]-value)>1e-6 for key,value in fields.items()):return []
        except Exception:return []
        self.native_matches[int(tool.Tag)]=dict(basis='original_source_fields',source_id=identity,source_diameter_mm=record[1],effective_diameter_mm=record[1])
        return [record]
    def resolve_tap(self,tool,identity):
        import xc_thread_persistence as persistence
        import xc_tap_route
        import xc_hole_tools
        packet=persistence.read(tool,persistence.TOOL_INTENT)
        m.require(packet and packet.get('schema')=='xc.tap_tool/1.0','丝锥缺少已确认的原库及补充参数记录')
        original=self.source_records.get(packet['source_id'])
        m.require(original is not None and self.library_path,'丝锥原记录不在当前确认刀库')
        request=packet['thread_intent']
        selected=xc_tap_route.select(request,dict(segments=[dict(diameter=request['nominal_diameter_mm'])]),
                                     packet['required_flute_mm']-request['lead_length_mm'],source_path=self.library_path)['selected']
        m.require(selected['selected_id']==identity==packet['selected_id'],'丝锥来源或补充参数身份不一致')
        b=getattr(tool.OwningPart.CAMSetup.CAMGroupCollection,selected['builder'])(tool)
        try:
            expected=xc_hole_tools.fields_for(selected,b.TlNumberBuilder.Value)
            for key,value in expected.items():
                if key in ('TlNumberBuilder','TlAdjRegBuilder'):continue
                actual=float(getattr(b,key).Value)
                m.require(math.isfinite(actual) and abs(actual-value)<1e-6,'丝锥原生参数已变化：'+key)
        finally:b.Destroy()
        record=original[0];effective=(record[0],selected['dimensions_mm']['D'],record[2],record[3])
        self.native_matches[int(tool.Tag)]=dict(basis='original_source_plus_explicit_thread_intent',
            source_id=packet['source_id'],effective_id=identity,source_diameter_mm=record[1],
            effective_diameter_mm=effective[1],thread_intent=request,physical_thread_fit_verified=False)
        return [effective]
    def resolve_tool(self,name,diameter):
        # Some V6 libraries contain a same-name 0.1-mm rule placeholder.
        # Use the actual NX cutter diameter; equal-diameter duplicates remain ambiguous.
        return [r for r in self.get(name,[]) if diameter is not None and abs(r[1]-diameter)<1e-6]


def inventory(c,state):
    bound=contract(c,state,True)
    selected=selections(c,state)
    raw=Path(selected_item(c,state,'tool_library')['path']).read_bytes()
    from ms_tool_library_reader import parse_bytes
    parsed=parse_bytes(raw);records=read_catalog(raw);identities={}
    for record,source in zip(records,parsed['records']):
        f=source['fields_by_memory_offset']
        fields={1000:f['1B0']['value'],1001:f['268']['value'],1002:f['2B0']['value']}
        if source['integers_a'][0]['value'] in (101,102,103):fields[1005]=f['1D0']['value']
        key='%s:%d:%d'%(parsed['sha256'],source['index'],source['offset'])
        identities[key]=(record,fields)
    return dict(provider='XCTOOL',contract_id=bound['contract_id'],selection=selected,
                summary=summary(c,state)),ToolIndex(index_tools(records),source_records=identities,library_path=selected_item(c,state,'tool_library')['path'])

def summary(c,state):
    selected=selections(c,state)
    lines=['XCTOOL · V1/V3/V6/V9 刀库 / 单实体 / 六向识别，常规 +Z 与已核定轴支架。未验证的模板只供预览']
    lines += [ROLES[k]+'：'+labels.resource(v,state.get('xc_selection',{}).get(k,{}).get('sha256'))+('（已确认）' if k in state.get('xc_selection',{}) else '（XC 默认）') for k,v in selected.items()]
    saved=state.get('xc_selection',{}).get('tool_library',{})
    if saved.get('origin')=='dedicated':
        import WorkbenchDedicatedPack as dedicated
        lines.append(dedicated.text()+' · 原库未修改')
    if saved.get('origin')=='pilotpack':
        import WorkbenchPilotPack as packs
        lines.append(packs.text(saved['name'])+' · 原库未修改')
    if saved.get('origin')=='measured':lines.append('实测校订 '+saved['selection_key'][10:18]+' · 原库未修改')
    if any(x.get('origin')=='supplement' for x in state.get('xc_selection',{}).values()):
        lines.append('增补表仅作匹配预览，请逐项复核装夹、原模板工序和刀具。')
    return lines

def status_row(c,live,state):
    try:
        name=selections(c,state)['tool_library']
        contract(c,state)
        chosen=selected_item(c,state,'tool_library')
        origin='专用刀具版' if chosen['origin']=='dedicated' else '补充底孔钻' if chosen['origin']=='pilotpack' else '实测校订 '+chosen['selection_key'][10:18] if chosen['origin']=='measured' else '本机刀库' if chosen['origin']=='installed' else 'XC 参考库'
        text='当前刀库：'+labels.resource(name,chosen['sha256'])+'（XCTOOL · V%d · %s · %s）'%(chosen['version'],origin,'已确认' if 'tool_library' in state.get('xc_selection',{}) else '待确认')
    except Exception as exc:text='XCTOOL 资源待确认：'+str(exc)
    return live.row(text,'@tool_library')

def checked_planner(planner):
    def plan(part,selected,**kwargs):
        try:result=planner(part,selected,**kwargs)
        except KeyError as exc:
            raise ValueError('工艺模板没有覆盖当前几何分组，请核对框模板与零件范围：'+str(exc)) from exc
        for op in result.get('shape_batch',{}).get('operations',[]):
            if op.get('process_type')==101:
                stock=float(op['doubles']['264'])
                m.require(kwargs['blank_distance']>stock,
                    '方向毛坯距离必须大于顶面保留余量 %g mm；请填写实际顶面加工余量后重新匹配。'%stock)
        return result
    return plan


def source_dialog(c,state,live,nx):
    import WorkbenchThreads as threads,WorkbenchProcess as process
    m.require(not threads.load(nx.Session.GetSession().Parts.Work)['bindings'],'已设置逐孔螺纹，请使用 XCTOOL 自动编程；源模板入口尚未消费逐孔参数')
    import xc_part_source_ui as ui
    bound=contract(c,state,True,source_mode=True)
    selected=selections(c,state)
    class BoundDialog(ui.Dialog):
        def initialize(self):
            super().initialize()
            if self.ready:
                self.control.reference_root=Path(bound['request']['reference_root'])
                self.control.planner=checked_planner(self.control.planner)
                live.bind_source_names(self,nx,state)
                for role,key in ui.BLOCKS.items():
                    # Only the caption is translated. NX restores ValueAsString
                    # after Apply and the source controller compares the raw key.
                    self.blocks[key].Label=ui.ROLES[role]+' · '+labels.resource(selected[role],state.get('xc_selection',{}).get(role,{}).get('sha256'))
                    self.blocks[key].SetEnumMembers([selected[role]])
                    self.blocks[key].ValueAsString=selected[role]
                    self.blocks[key].Enable=False
                self.initial_values['selections']=selected.copy()
                self.blocks['labelStatus'].Label='已绑定工作台刀库与模板；选择 MCS，点击自动匹配，再确认生成。'
        def render(self,rows):
            return super().render(live.source_dialog_rows(self,rows))
        def error(self,exc):
            super().error(exc)
            if 'labelStatus' in self.blocks:self.blocks['labelStatus'].Label=str(exc)
        def apply(self):
            try:
                if not self.control.attempted:
                    c.assert_current(bound)
                    m.require(self.read()['selections']==selected,'工作台资源绑定已变化，请重新打开')
                return super().apply()
            except Exception as exc:
                self.error(exc)
                return 1
    dialog=BoundDialog(nx)
    dialog.run()
    result=dialog.control.result or {}
    state['xc_last_execution']=dict(directory=str(dialog.directory),attempted=dialog.control.attempted,
        result=process.legacy_result(result,'ok','toolpaths_complete','review_required'),
        error=result.get('xc_display_error') or dialog.last_error,contract_id=bound['contract_id'])
    if dialog.last_error and not dialog.control.attempted:
        raise ValueError(dialog.last_error)
    return live.receipt_rows(ui,dialog)

def operations(live,c,state,nx,session,part):
    import NXOpen.UF
    group_paths={}
    _,entries=live.program(session,part,nx.CAM,group_paths=group_paths)
    # Reading operations remains possible before resource confirmation.
    idx={}
    try:_,idx=inventory(c,state)
    except ValueError:pass
    records=m.inspect([e[-1] for e in entries],nx.CAM,nx.UF.UFSession.GetUFSession(),idx)
    return _playback_rows(live,part,entries,records,group_paths)


def _playback_rows(live,part,entries,records,group_paths=None):
    """Display the actual program group, NX name and stable XC ID without retargeting selection."""
    import WorkbenchProcess as process
    if len(entries)!=len(records):raise ValueError('工序数量已变化，请重新读取')
    result=[live.row('XCTOOL / NX 工序 · %d 道'%len(entries))]
    for (group,members,_,op),r in zip(entries,records):
        if int(op.Tag)!=r['tag'] or op.Name!=r['name']:
            raise ValueError('工序顺序或名称已变化，请重新读取')
        path=(group.Name or '未分组') if group_paths is None else group_paths.get(int(group.Tag))
        if not path:raise ValueError('工序所属程序组已变化，请重新读取')
        fields=[path,r['name']]
        source=process.attr(op,process.ID)
        if source and source!=r['name']:fields.append(source)
        fields.extend([r['tool'] or '未指定刀具','有效刀路 %.2f mm'%r['length'] if r['valid'] else '需重算或核查'])
        result.append(live.row(' · '.join(fields),live.token(part,group,members,op)))
    return result

def native_operation(action,selected,state,live,nx,session,part):
    import NXOpen.UF
    import WorkbenchActions as a
    _,entries=live.program(session,part,nx.CAM)
    ops=[e[-1] for e in entries]
    uf=nx.UF.UFSession.GetUFSession()
    _,tags=uf.UiOnt.AskSelectedNodes()
    chosen=[op for g,members,_,op in entries if live.token(part,g,members,op)==selected]
    if not chosen:chosen=[o for o in ops if o.Tag in (tags or [])]
    m.require(chosen,'请先在工序列表或 NX 工序导航器选中要操作的工序')
    if action=='edit':m.require(len(chosen)==1,'修改参数时请只选择一道工序')
    ui=nx.UI.GetUI()
    uf.UiOnt.SwitchView(uf.UiOnt.TreeMode.ORDER)
    ui.SelectionManager.ClearGlobalSelectionList()
    ui.SelectionManager.RequestSelections(chosen)
    _,actual=uf.UiOnt.AskSelectedNodes()
    m.require(set(actual or [])=={o.Tag for o in chosen},'NX 工序选择未成功，请重新选择')
    menu={'edit':'UG_CAM_ONT_EDIT','replay':'UG_CAM_ONT_TP_REPLAY','native_post':'UG_CAM_ONT_OUT_MACHINE_DATA'}[action]
    button=ui.MenuBarManager.GetButtonFromName(menu)
    m.require(button is not None and str(button.ButtonAvailability)=='0' and str(button.ButtonSensitivity)=='0','NX 命令当前不可用：'+menu)
    state['pending']=dict(action_id=action,requested_provider='XCTOOL',actual_provider='NX',
        implementation_ref=menu,before=a.snapshot(part,nx,live),time=time.time(),lifecycle_state='WAITING_FOR_USER')
    m.write_json(a.task_path(live,part),state)
    try:m.require(ui.DialogTester.InvokeMenuButtonAction(button),'NX 未接受命令')
    except Exception as exc:
        state['pending'].update(lifecycle_state='FAILED',error=str(exc))
        state['events'].append(state['pending']);state['pending']=None
        raise
    return a.finish_native_call(state,nx,part,live)



def auto_dialog(c,state,live,nx):
    import WorkbenchAutoCam
    import WorkbenchMachine as machine
    if not machine.select(nx,state):return ['已取消选择机床，未生成加工工序。']
    return WorkbenchAutoCam.run(c,state,live,nx)
