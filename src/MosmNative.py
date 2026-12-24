"""Native Mosm ribbon handoff and bounded NX CAM readback. Never writes vendor files."""
import csv
import hashlib
import json
import math
import os
import re
import uuid
from pathlib import Path
from MosmCatalog import read_catalog, index_tools

BASE = 'MosmData/MsAutoCamMassed/SysSource/'
GROUP = BASE + 'CamFrame/ms_cam_frame_assemble_config.csv'
PROFILE = 'XCWB-V9吸盘'
V9 = 'FBSJ自动钻孔刀库_1'
POST = BASE + 'PostTreatment/Postprocessor/'
def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inventory(c, root):
    ref,raw=c._read(root,GROUP)
    data=list(csv.reader(raw.decode('gb18030').splitlines(),strict=True))
    require(any(r and r[0]=='version=1' for r in data),'组合表版本未适配')
    profiles=[r for r in data if r and r[0]==PROFILE]
    require(len(profiles)==1 and len(profiles[0])==9,'吸盘组合缺失或重复')
    g=profiles[0]
    require(g[8]==V9,'组合绑定的刀库发生变化')
    lib,raw=c._named(root,c.TOOL_FOLDER,V9,'.ms')
    require(raw[:4]==b'\x09\0\0\0','指定文件不是 V9 刀库')
    records=read_catalog(raw)
    require(records,'V9 刀库为空')
    tools=index_tools(records)
    hashes={GROUP:ref['sha256'],lib['relative_path']:lib['sha256']}
    lines=[PROFILE+' · V9 共 %d 条'%len(records),'组合已绑定 '+V9+' · 请在模圣窗口核对']
    for key,label,name,version,columns,at,folder in (
        ('shape','外形',g[1],6,33,6,'PartAutoCam'),('frame','框',g[3],6,33,6,'PartAutoCam'),
        ('hole','孔',g[5],4,22,5,'HoleAutoCam')):
        ref,raw=c._named(root,c.FOLDERS[key],name,'.csv')
        hashes[ref['relative_path']]=ref['sha256']
        table=[r for r in csv.reader(raw.decode('gb18030').splitlines(),strict=True) if r and any(r) and not r[0].startswith('#')]
        require(table and table[0][0]=='version='+str(version),label+'策略版本未适配')
        rows=[r for r in table if len(r)>=4 and r[1] and r[2] and r[3].isdigit() and not re.fullmatch(r'[+-]?[0-9.]+',r[1]) and not r[0].startswith('[') and len(r)>=columns]
        require(rows,label+'策略为空')
        names={r[at] for r in rows if r[at] and not r[at].startswith('{')}
        missing=sorted(n for n in names if len(tools.get(n,[]))!=1)
        lines.append('%s · %s · %d 行 · 规则选刀 %d 行'%(label,name,len(rows),sum(r[at].startswith('{') for r in rows)))
        if key=='shape':
            lines.extend('%s · %s · %s'%(r[0],r[at],'唯一同名' if len(tools.get(r[at],[]))==1 else '待核对') for r in rows)
        if missing:
            lines.append(label+' · 未唯一同名 '+ '、'.join(missing))
        for t in sorted({r[1] for r in rows}):
            ref,_=c._named(root,'Template/Cam/'+folder,t,'.prt')
            hashes[ref['relative_path']]=ref['sha256']
            lines.append(label+' · '+t+'.prt · '+ref['sha256'][:12])
    # The original and complex profiles share the same V9 library. Freeze both sets of resources
    # because the final choice is made in the vendor dialog; never claim this snapshot proves that choice.
    derived='XCWB-V9复杂吸盘'
    extra=[r for r in data if r and r[0]==derived]
    if extra:
        require(len(extra)==1 and len(extra[0])==9 and extra[0][8]=='XCWB_V9_Complex','复杂件组合绑定异常')
        ref,raw=c._named(root,c.TOOL_FOLDER,extra[0][8],'.ms')
        hashes[ref['relative_path']]=ref['sha256']
        derived_records=read_catalog(raw)
        # Exact duplicate records are the preserved source tools; the corrected tap has a distinct name.
        tools=index_tools(sorted(set(records+derived_records)))
        for key,at in [('shape',1),('frame',3),('hole',5)]:
            ref,_=c._named(root,c.FOLDERS[key],extra[0][at],'.csv')
            hashes[ref['relative_path']]=ref['sha256']
        lines.append('可选 '+derived+' · 显式螺纹属性 / 已选曲面颜色109；需在原生窗口核对实际组合')
    return dict(hashes=hashes,summary=lines,profile=PROFILE,available_profiles=[PROFILE]+([derived] if extra else []),actual_profile_verified=False,library=V9),tools


def catalog(c,root):
    lines=['模圣模板库 · 只读清单']
    for key,label in [('shape','外形'),('frame','框'),('hole','孔')]:
        for path in sorted((root/c.FOLDERS[key]).glob('*.csv')):
            lines.append(label+' · '+path.stem)
    for folder in ('PartAutoCam','HoleAutoCam'):
        for path in sorted((root/'Template/Cam'/folder).glob('*.prt')):
            lines.append(folder+' · '+path.name)
    return lines



def posts(c,root):
    ret=[]
    nxroot=Path(os.environ.get('UGII_CAM_POST_DIR') or Path(os.environ['UGII_BASE_DIR'])/'MACH/resource/postprocessor')
    for base,folder,env,scope in [(nxroot,'','UGII_CAM_POST_DIR','原版菜单'),(root,POST,'MS_CAM_POST_DIR','附加库')]:
        try:_,raw=c._read(base,folder+'template_post.dat')
        except (OSError,c.ConfigError):continue
        for cells in csv.reader(raw.decode('gb18030').splitlines(),strict=True):
            if not cells or cells[0].startswith(('#','*','!')):continue
            if len(cells)!=3:continue
            name,tcl,definition=cells
            files=[]
            for source,ext in ((tcl,'.tcl'),(definition,'.def')):
                prefix='$'+'{'+env+'}'
                filename=source.removeprefix(prefix)
                if source!=prefix+filename or not re.fullmatch(r'[\w.-]+',filename) or not filename.endswith(ext):
                    files.append(None)
                    continue
                try:
                    ref,_=c._read(base,folder+filename)
                    files.append(ref)
                except c.ConfigError:
                    files.append(None)
            ok=all(files) and '线切割' not in name
            key=sha(json.dumps([name,files],sort_keys=True).encode()) if ok else ''
            ret.append((key,scope+' · '+name,files))
    local=Path(__file__).resolve().parents[1]/'build/post_v4'
    if not local.exists():local=Path(__file__).resolve().parents[2]/'build/post_v4'
    if (local/'manifest.json').is_file():
        manifest=json.loads((local/'manifest.json').read_text(encoding='utf8'))
        require(all(Path(d['path']).is_file() and sha(Path(d['path']).read_bytes())==d['sha256'] for d in manifest['dependencies']),'测试后处理的原版来源已变化')
        files=[]
        for ext in ('.tcl','.def'):
            p=local/('XCWB_FANUC_T_LINEAR_TEST'+ext)
            files.append(dict(path=str(p),sha256=sha(p.read_bytes()),relative_path=p.name))
        key=sha(json.dumps([manifest,files],sort_keys=True).encode())
        ret.append((key,manifest['name'],files))
    existing=local.parent/'existing_posts/manifest.json'
    if existing.is_file():
        for item in json.loads(existing.read_text(encoding='utf8'))['entries']:
            files=item['files']+item['dependencies']
            try:verify_post_sources(files);key=sha(json.dumps([item['name'],files],sort_keys=True).encode())
            except ValueError:key=''
            ret.append((key,item['name'],files))
    return ret


def write_json(path,data):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    tmp.replace(path)


def inspect(ops,cam,uf,index):
    result=[];mcs_cache={}
    for op in ops:
        tool=op.GetParent(cam.CAMSetup.View.MachineTool)
        name=str(tool.Name) if isinstance(tool,cam.Tool) else ''
        diam=None
        if name:
            try: diam=float(uf.Param.AskDoubleValue(tool.Tag,1000))
            except Exception: pass
        matches=(index.resolve_native_tool(tool,diam,uf) if name and hasattr(index,'resolve_native_tool') else
                 index.resolve_tool(name,diam) if hasattr(index,'resolve_tool') else index.get(name,[]))
        params={}
        if name:
            for field,number in [('T',1038),('H',1040),('D',1041)]:
                try:params[field]=int(uf.Param.AskIntValue(tool.Tag,number))
                except Exception:params[field]=None
        record=dict(operation_registers={k:int(uf.Param.AskIntValue(op.Tag,v)) for k,v in [('T',1038),('H',1040),('D',1041)]},number_enabled=bool(uf.Param.AskIntValue(op.Tag,1159)),registers=params,tool_tag=int(tool.Tag) if name else None,tag=int(op.Tag),name=op.Name,tool=name,diameter=diam,library_matches=len(matches),
            v9_diameter=matches[0][1] if len(matches)==1 else None,kind=type(op).__name__,valid=False)
        if name and hasattr(index,'native_matches'):
            record['library_match']=index.native_matches.get(int(tool.Tag),{})
            record['library_match_error']=index.native_match_errors.get(int(tool.Tag),'')
        geom=op.GetParent(cam.CAMSetup.View.Geometry);seen=set()
        while geom is not None and int(geom.Tag) not in seen:
            seen.add(int(geom.Tag))
            if type(geom).__name__=='OrientGeometry':
                key=int(geom.Tag)
                if key not in mcs_cache:
                    b=op.OwningPart.CAMSetup.CAMGroupCollection.CreateMillOrientGeomBuilder(geom)
                    try:mcs_cache[key]=dict(name=geom.Name,fixture_offset=int(b.FixtureOffsetBuilder.Value))
                    finally:b.Destroy()
                record['mcs']=mcs_cache[key];break
            if not hasattr(geom,'GetParent'):break
            geom=geom.GetParent()
        record['parameters']={}
        for field,number in [('spindle_rpm',4005),('floor_stock',264),('part_stock',265)]:
            try:record['parameters'][field]=float(uf.Param.AskDoubleValue(op.Tag,number))
            except Exception:pass
        tap_match=re.fullmatch(r'M[0-9.]+X([0-9.]+)-XCWB',name.upper())
        if tap_match:
            builder=op.OwningPart.CAMSetup.CAMOperationCollection.CreatePointToPointBuilder(op)
            try:
                fb=builder.FeedsBuilder.FeedCutBuilder;pitch=float(tap_match[1]);rpm=record['parameters'].get('spindle_rpm',0)
                record['tapping']=dict(pitch=pitch,feed=fb.Value,unit=str(fb.Unit),expected_per_minute=rpm*pitch,
                  verified=str(fb.Unit)==str(cam.FeedRateUnit.PerMinute) and rpm>0 and abs(fb.Value-rpm*pitch)<1e-6,
                  operation_builder=type(builder).__name__)
            finally:builder.Destroy()
            tb=op.OwningPart.CAMSetup.CAMGroupCollection.CreateDrillTapToolBuilder(tool)
            try:
                t=record['tapping'];t['tool_builder']=type(tb).__name__
                t['tool_pitch']=float(tb.TlPitchBuilder.Value) if isinstance(tb,cam.DrillTapToolBuilder) else None
                t['native_semantics_verified']=isinstance(tb,cam.DrillTapToolBuilder) and t['operation_builder']=='HoleDrillingBuilder' and abs(t['tool_pitch']-t['pitch'])<1e-6
            finally:tb.Destroy()
        if name:
            try:record['tool_pitch']=float(uf.Param.AskDoubleValue(tool.Tag,1185))
            except Exception:pass
        try:
            record.update(status=str(op.GetStatus()).split(".")[-1],exists=bool(op.AskPathExists()))
            if record['exists']:
                record.update(length=float(op.GetToolpathLength()),cutting=float(op.GetToolpathCuttingLength()),
                              minutes=float(op.GetToolpathTime()))
                record['valid']=record['status'] in ('0','1','4','Complete','Repost','Approved') and all(math.isfinite(record[k]) and record[k]>0 for k in ('length','cutting'))
        except Exception as exc:record['error']=str(exc)
        result.append(record)
    return result


def conflicts(records):
    owners={k:{} for k in ('T','H','D')};issues=[]
    for rec in records:
        if rec.get('tapping'):
            if not rec['tapping']['verified']:issues.append('攻牙进给与螺距/转速不符 · '+rec['name'])
            if not rec['tapping'].get('native_semantics_verified',False):issues.append('攻牙必须使用原生丝锥/攻牙工序并核对刀具螺距 · '+rec['name'])
        if rec.get('operation_registers',rec.get('registers'))!=rec.get('registers') or not rec.get('number_enabled',True):issues.append('工序与刀具刀号/补偿不一致 · '+rec['name'])
        for k in owners:
            n=rec.get('registers',{}).get(k)
            if n is None or n<0 or (not n and k in ('T','H')):
                issues.append('缺'+k+'号 · '+rec['name']);continue
            if n==0:continue
            owned=owners[k].setdefault(n,rec)
            if owned['tool_tag']!=rec['tool_tag']:issues.append('%s%d 重号 · %s / %s'%(k,n,owned['tool'],rec['tool']))
    return list(dict.fromkeys(issues))


def report(records,library_label='V9'):
    return [('本批 %d 道 · 有效刀路 %d · '+library_label+' 刀库匹配 %d')%(len(records),sum(r['valid'] for r in records),
        sum(r['library_matches']==1 for r in records))]+conflicts(records)+[
        '%s · %s · %s · %s'%(r['name'],r['tool'] or '未指定',
            ('有效 %.2f mm'%r['length']) if r['valid'] else '待复核 / 需重算',
            ('配套孔加工刀库 · 实物待核' if r.get('library_match',{}).get('basis')=='supplement_drill' else '厂家目录尺寸匹配 · 实物待核' if r.get('library_match',{}).get('basis')=='manufacturer_catalog' else library_label+' 原库＋螺纹参数' if r.get('library_match',{}).get('basis')=='original_source_plus_explicit_thread_intent' else library_label+' 原库尺寸匹配' if r.get('library_match') else library_label+' 同名同径') if r['library_matches']==1 and r['diameter'] is not None and
            abs(r['diameter']-r['v9_diameter'])<1e-6 else '刀具待核对') for r in records]


def verify_post_sources(files):
    require(files and all(files),'后处理器不完整')
    for item in files:
        path=Path(item['path'])
        require(path.is_file() and sha(path.read_bytes())==item['sha256'],'后处理文件已变化，请重新选择：'+str(path))

def post_output_name(files):
    stem=re.sub(r'[^A-Za-z0-9_.-]+','_',Path(files[0]['path']).stem).strip('._') or 'post'
    return 'POSTED_'+stem[:80]+'.nc'

def observed_tool_number_limit(warning_files):
    """Exact native post diagnostics only; not a claim about the physical machine."""
    bounds=set();evidence=[]
    pattern=rb"(?m)^Tool number to be output \(([0-9]+)\) exceeds limits of \(([0-9]+)/([0-9]+)\)\r?$"
    for filename in warning_files:
        path=Path(filename);data=path.read_bytes()
        matches=re.findall(pattern,data)
        valid=[(int(lo),int(hi)) for n,lo,hi in matches
               if 1<=int(lo)<=int(hi)<=999 and not int(lo)<=int(n)<=int(hi)]
        if valid:
            bounds.update(valid)
            evidence.append(dict(path=str(path),sha256=sha(data)))
    if len(bounds)!=1:return None
    lo,hi=next(iter(bounds))
    return dict(minimum=lo,maximum=hi,origin='native_post_warning',
                machine_capacity_verified=False,evidence=evidence)


def export(setup,ops,cam,folder,post=None):
    dest=folder/uuid.uuid4().hex[:12]
    dest.mkdir(exist_ok=False)
    if post is None:
        path=dest/'validation.clsf'
        setup.OutputClsf(ops,'CLSF_STANDARD',str(path),cam.CAMSetup.OutputUnits.Metric)
        data=path.read_bytes()
        sections=re.split(rb'(?mi)^\s*TOOL PATH/',data)[1:]
        moves=[len(re.findall(rb'(?mi)^\s*GOTO/',sec)) for sec in sections]
        require(len(moves)==len(ops) and min(moves)>0,'CLSF 运动段不全，检查 '+str(path))
        return dict(kind='CLSF',path=str(path),sha256=sha(data),motions=moves,production_release=False)
    key,name,files=post
    require(key and all(files),'后处理器不完整')
    verify_post_sources(files)
    path=dest/post_output_name(files)
    try:
        setup.PostprocessWithPostprocessor(ops,files[0]['path'],files[1]['path'],str(path),
        cam.CAMSetup.OutputUnits.Metric,cam.CAMSetup.PostprocessSettingsOutputWarning.Yes,
        cam.CAMSetup.PostprocessSettingsReviewTool.Off)
    except Exception:
        if path.exists():path.rename(path.with_suffix('.nc.incomplete'))
        raise
    try:verify_post_sources(files)
    except Exception:
        path.rename(path.with_suffix('.nc.incomplete'))
        raise
    raw=path.read_bytes()
    # Preserve every byte emitted by the chosen post, including its OEM comments.
    depth=0;bad_encoding=False
    for byte in raw:
        if byte==40:depth+=1
        if byte>=128 and not depth:bad_encoding=True
        if byte==41:depth-=1
        require(depth>=0,'NC 注释括号不平衡')
    require(depth==0,'NC 注释未关闭')
    raw_file=None
    data=raw
    motion=len(re.findall(rb'(?mi)^(?:N\d+\s*)?G0?[0123](?!\d)[^\r\n]*[XYZ][-+.\d]',data))
    if not motion or not re.search(rb'(?mi)^\s*(?:N\d+\s*)?M(?:30|0?2)\b',data):
        path.rename(path.with_suffix('.nc.incomplete'))
        raise ValueError('NC 运动或结束标志未确认，已隔离 '+str(dest))
    warnings=[str(f) for f in dest.glob('*warning*') if f.stat().st_size]
    changes=len(re.findall(rb'(?i)(?<![A-Z])M0?6(?![0-9])',data))
    tools=[int(o.GetParent(cam.CAMSetup.View.MachineTool).Tag) for o in ops]
    expected=sum(x!=y for x,y in zip(tools,tools[1:]))
    import NXOpen.UF
    uf=__import__('NXOpen.UF',fromlist=['UFSession']).UFSession.GetUFSession()
    programmed=[int(uf.Param.AskIntValue(o.GetParent(cam.CAMSetup.View.MachineTool).Tag,1038)) for o in ops]
    compressed=lambda values:[v for i,v in enumerate(values) if i==0 or v!=values[i-1]]
    executable=re.sub(rb'\([^)]*\)',b'',data,flags=re.S)
    actual=[];pending_t=None;faults=[]
    for line in executable.splitlines():
        found=re.search(rb'(?<![A-Z])T(\d+)',line)
        if found:pending_t=int(found[1])
        if re.search(rb'(?<![A-Z])M0?6(?!\d)',line):actual.append(pending_t)
    if compressed(actual)!=compressed(programmed):faults.append('NC换刀号与NX刀号序列不一致')
    if bad_encoding:faults.append('可执行NC含非ASCII字节')
    if re.search(rb'(?m)^[^\r\n]*G53[^\r\n]*[XY][-+.0-9]',executable):faults.append('检测到G53下的XY移动，请核对MCS工件坐标号')
    if changes<expected:faults.append('换刀次数不足')
    if faults:
        flagged=path.with_suffix('.nc.blocked')
        path.rename(flagged)
        path=flagged
    return dict(kind='NC',post=name,sources=files,output_scope='selected_existing_postprocessor',original_output_preserved=True,path=str(path),sha256=sha(data),motions=motion,
        warning_files=warnings,tool_number_limit=observed_tool_number_limit(warnings),tool_transitions=expected,m6_count=changes,blocked=bool(faults),issues=faults,expected_tool_sequence=compressed(programmed),actual_tool_sequence=compressed(actual),raw_path=str(raw_file) if raw_file else None,raw_sha256=sha(raw),comment_encoding_normalized=raw_file is not None,
        production_release=False)


def dispatch(action,selected,live,c,nx,session,part,context=None):
    row=live.row
    root=live.MS
    provider=(context or {}).get('provider','MOSHENG')
    label='V9' if provider=='MOSHENG' else 'XCTOOL'
    if action=='posts':
        return [row('选择现成后处理 · 原样输出本批 NC；机床适配单独记录')]+[
            row(name+' · '+(Path(files[0]['path']).stem if key else '文件不全或非铣削'),key)
            for key,name,files in posts(c,root)]
    if action=='catalog':return list(map(row,catalog(c,root)))
    profile,index=(context['inventory']() if context else inventory(c,root))
    if action=='vacuum':return list(map(row,profile['summary']))
    require(part is not None and part.PartUnits==nx.BasePart.Units.Millimeters,'请打开毫米加工部件')
    import NXOpen.UF
    uf=nx.UF.UFSession.GetUFSession()
    setup,entries=live.program(session,part,nx.CAM)
    identity=[os.getpid(),int(part.Tag),str(part.FullPath),int(setup.Tag)]
    runs=live.DATA/('XctoolRuns' if provider=='XCTOOL' else 'MosmRuns')
    runs.mkdir(parents=True,exist_ok=True)
    pointer=runs/(sha(repr(identity).encode())+'.txt')
    if action in ('begin','existing'):
        batch=uuid.uuid4().hex[:16]
        folder=runs/batch
        folder.mkdir()
        state=dict(identity=identity,provider=provider,profile=profile,previous=[int(o.Tag) for o in setup.CAMOperationCollection],
            outputs=[],production_release=False)
        if action=='existing':
            records=inspect([e[-1] for e in entries],nx.CAM,uf,index)
            require(records and len(records)==len(state['previous']),'本工程没有完整的工序列表')
            matched=all(r['library_matches']==1 and r['diameter'] is not None and abs(r['diameter']-r['v9_diameter'])<1e-6 for r in records)
            if any(r.get('library_match',{}).get('basis')=='supplement_drill' for r in records):
                state['simulation_only']='已核对配套钻头规格，实物与装夹待核 · 禁止输出 NC'
            if not matched:
                require(provider=='XCTOOL','有未匹配 '+label+' 名称或直径的刀具，拒绝整件接入')
                import WorkbenchDatum as datum
                state['simulation_only']=datum.simulation_scope(part,nx,[e[-1] for e in entries],records)
            state.update(previous=[],existing_tags=[r['tag'] for r in records],records=records)
        write_json(folder/'receipt.json',state)
        pointer.write_text(batch,encoding='ascii')
        if action=='existing':
            warning=[row(state['simulation_only'])] if state.get('simulation_only') else []
            return warning+list(map(row,report(records,label)))+[row(str(folder))]
        if provider=='XCTOOL':return [row('已记录 XCTOOL 编程起点 · 原有 %d 道工序'%len(state['previous'])),row(str(folder))]
        return [row('已记录原有 %d 道工序 · 请在顶部点模圣自动编程'%len(state['previous'])),
            row('组合 '+PROFILE+' · 最后选 '+V9),row(str(folder))]
    require(pointer.is_file(),'请先在特征匹配中记录编程前状态')
    batch=pointer.read_text(encoding='ascii')
    require(re.fullmatch('[0-9a-f]{16}',batch),'批次标识异常')
    folder=runs/batch
    receipt=folder/'receipt.json'
    state=json.loads(receipt.read_text(encoding='utf8'))
    require(state['identity']==identity,'工作部件已变化')
    if action=='post' and state.get('simulation_only'):raise ValueError(state['simulation_only'])
    if action=='folder':
        os.startfile(str(folder))
        return [row(str(folder))]
    if action=='receipt':
        return [row(str(folder))]+[row('历史 NC 输出 · '+o['path']) for o in state['outputs']]+list(map(row,report(state.get('records',[]),label)))
    require(profile==state['profile'],'所选资源发生变化，本次记录失效，请重新接入并复核')
    old=set(state['previous'])
    current={int(o.Tag) for o in setup.CAMOperationCollection}
    if 'existing_tags' in state:require(set(state['existing_tags'])==current,'接入后工序集合已变，请重新接入')
    require(old.issubset(current),'原有工序已被移除，批次失效')
    ops=[o for _,_,_,o in entries if int(o.Tag) not in old]
    require(ops and len(ops)==len(current-old),'未找到完整的本批工序，请先运行所选来源的自动编程')
    snap=inspect(ops,nx.CAM,uf,index)
    if action!='batch':
        require(state.get('records')==snap,'请先读取新增工序并复核清单，工序或刀路有变化')
    if action=='generate':
        from WorkbenchCurrent import require_parametric
        require_parametric(ops,nx)
        setup.GenerateToolPath(ops)
        snap=inspect(ops,nx.CAM,uf,index)
        for op,record in zip(ops,snap):
            if record['valid']:session.CAMSession.PathDisplay.ShowToolPath(op)
    state['records']=snap
    write_json(receipt,state)
    if action in ('material','material_restore'):
        import WorkbenchMaterial as material
        if action=='material':
            require(not old,'材料去除需接入完整工程；请先用“接入已存工程”核对全部工序')
            require(all(r['valid'] for r in snap),'本工程存在无效刀路，请先更新并读取工序')
            output=material.run(part,setup,ops,nx,session,folder/'material'/uuid.uuid4().hex[:16])
            state.setdefault('material_runs',[]).append(output)
            state['records']=inspect(ops,nx.CAM,uf,index)
            if output['status']=='MESH_GENERATED':
                try:material.display(part,output,nx)
                except Exception as exc:output['display_error']=str(exc)
                write_json(Path(output['receipt_path']),output)
            write_json(receipt,state)
            return list(map(row,material.lines(output)))
        require(state.get('material_runs'),'尚无本会话材料显示可恢复')
        material.display(part,state['material_runs'][-1],nx,restore=True)
        return [row('已恢复材料去除前的几何显示')]
    if action in ('post','clsf'):
        require(all(r['valid'] for r in snap),'本批存在空刀路或需重算工序，停止输出')
        post=None
        if action=='post':
            require(not any(r.get('library_match',{}).get('basis')=='supplement_drill' for r in snap),
                    '含配套孔加工刀库钻头，实物与装夹待核，停止输出 NC。')
            require(not any(r.get('library_match',{}).get('basis')=='manufacturer_catalog' for r in snap),
                    '含未实测的厂家目录刀具，停止输出 NC。')
            post=next((p for p in posts(c,root) if p[0] and p[0]==selected),None)
            require(post,'请重新选择有效后处理器')
        if post:
            require(all(r.get('mcs',{}).get('fixture_offset',0)>0 for r in snap),'加工 MCS 尚未设置工件坐标号，可能输出 G53；请在设置加工零点中确认夹具偏置，再重算和读取工序。')
            require(all(r['library_matches']==1 and r['diameter'] is not None and abs(r['diameter']-r['v9_diameter'])<1e-6 for r in snap),'有未核实的 '+label+' 刀具，停止输出')
            faults=conflicts(snap)
            require(not faults,'请在刀号分配中核对后重算 · '+'、'.join(faults))
        out=export(setup,ops,nx.CAM,folder,post)
        state['outputs'].append(out)
        after=inspect(ops,nx.CAM,uf,index)
        # NX changes Repost to Complete on export. No other changes may enter the snapshot.
        if all(dict(x,status=y['status'])==y and y['valid'] for x,y in zip(snap,after)):
            state['records']=after
        write_json(receipt,state)
        lines=[row('已按所选后处理输出 · '+out['path']),row('SHA256 '+out['sha256']),row('实际机床适配未核验')]
        if out.get('warning_files'):
            lines.insert(0,row('有后处理警告，禁止上机 · '+out['warning_files'][0]))
        if out.get('blocked'):
            lines.insert(0,row('已隔离 · '+'；'.join(out.get('issues',[]))))
        return lines
    warning=[row(state['simulation_only'])] if state.get('simulation_only') else []
    return warning+list(map(row,report(snap,label)))+[row(str(folder))]
