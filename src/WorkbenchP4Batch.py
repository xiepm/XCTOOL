"""Launch a separate NX journal on an immutable saved input. Never save the active part."""
from pathlib import Path
import sys,json,os,hashlib,subprocess,traceback,tempfile,html

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def signature(plan):
    lookup=plan['process_lookup']
    faces={f['tag']:[f['uf_type'],*[round(v,5) for v in f['bounds']]] for f in plan['analysis']['faces']}
    rows=[]
    for entry in lookup['items']:
        if entry['level']!='P4':continue
        threads=sorted([t['major_mm'],t['pitch_mm'],t['thread_depth_mm'],t['hand']] for t in entry['thread_data'])
        rows.append([entry['kind'],entry['source']['rule'],sorted(faces[k] for k in entry['face_tags']),threads])
    signature=dict(rules=lookup['rules_sha256'],resources=plan['workbench_binding']['resources'],rows=sorted(rows),
                setup=[plan['config'].get(k)for k in ('mcs_origin','fixture_offset','stock_side','stock_top','stock_bottom','clearance')])

    if lookup.get('context'):signature['conditions']=lookup['context']
    approvals=[item['indexing'] for item in lookup['items'] if item.get('indexing')]
    if approvals:
        keys=sorted((p['plate'],p['axis'],[round(x,6)for x in p['entry_mm']],round(p['min_gap_mm'],6),p['tool_ids'])
                    for p in approvals)
        signature['index_sha256']=hashlib.sha256(json.dumps(keys,allow_nan=False).encode()).hexdigest()
    binding=plan['config'].get('setup_binding') or {}
    if binding.get('blank'):
        import xc_setup_binding as sb
        signature['setup'].append([binding['blank']['kind'],[round(sb.offsets(binding)[k],7) for k in sb.AXES]])
    import WorkbenchCsvFrame as frame
    csv=[]
    for item in frame.selection(lookup):
        if not set(item['face_tags'])<=faces.keys():
            raise ValueError('原表对应的加工面不完整，请重新识别特征后再匹配模板')
        stages=[[a['csv_sha256'],a['line'],a['row_sha256'],a['native_sha256'],a['subtype'],a['tool']]+([a['equivalent']] if 'equivalent'in a else []) for a in item['stages']]
        csv.append([item['kind'],item['level'],sorted(faces[t]for t in item['face_tags']),stages])
    if not rows and not standalone(plan):raise ValueError('没有 P4 工艺或可独立验证的外形、框槽、孔加工原表')
    pending=frame.pending(lookup)
    if pending:
        source={it['feature_id']:it for it in lookup['items'] if it.get('state')=='csv'}
        def identity(it):
            r=source[it['feature_id']]
            shape=sorted(faces[t] for t in r['face_tags'])
            threads=sorted([t['major_mm'],t['pitch_mm'],t['thread_depth_mm'],t['hand']] for t in r.get('thread_data',[]))
            return [it['kind'],it['csv_sha256'],it['lines'],it['reasons'],shape,threads]
        left=sorted(map(identity,pending))
        signature['pending_sha256']=hashlib.sha256(json.dumps(left,ensure_ascii=False).encode()).hexdigest()
    import WorkbenchCsvBores as bores
    if not rows and bores.independent(plan):
        signature['only_holes']=True
        drilling=bores.sequence(lookup)
        if drilling and all(bores.cycles.drills.blind.active(x)for x in drilling):
            signature['blind_count']=len(drilling)
        elif (signature['resources']['hole']['sha256'] in bores.pilot.TABLES or
                any(x['source']['sha256']in bores.pilot.REAR and bores.cycles.drills.group(x)
                    for x in bores.sequence(lookup))):
            signature['prebore']=plan['workbench_binding']['prebore']
        if (signature['resources']['hole']['sha256'] in bores.cycles.PAIRS
                or any(bores.cycles.drills.group(x)for x in bores.sequence(lookup))):
            groups=frame.ordered(plan)
            signature['cycle_tools']=[bores.uid(a)for item in groups for a in item['stages']]
            # Count apertures by the confirmed table block, independently of the
            # serialized tool list. A truncated four-stage group can look like
            # a valid three-stage group when the last tool is omitted.
            ream_count=sum(bores.cycles.drills.ream.sequence(r['source']['sha256'],r['source']['line'])
                           for r in groups)
            if ream_count:signature['ream_count']=ream_count
            if any(bores.cycles.drills.bm.enabled(r)for r in groups):
                signature['bore_mill_count']=len(groups)
    if csv:signature['frame_sha256']=hashlib.sha256(json.dumps(sorted(csv),ensure_ascii=False).encode()).hexdigest()
    return signature


def bound_frames(plan):
    """Allow a frame-only program with an NX-bound blank and complete V9 or pinned FBSJ V6 selection."""
    import WorkbenchCsvFrame as frame,WorkbenchPlanar as planes
    try:
        q=plan['process_lookup']
        a=plan['analysis']
        binding=plan['config']['setup_binding']
        table=plan['workbench_binding']['resources']['frame']['sha256']
        if (a['units']!='mm' or a['unclassified_surface_tags'] or table not in frame.V9|frame.FRAME6
            or not binding['blank'] or not binding['clearance'] or binding['part_tag']!=a['part_tag']
            or binding['body']['tag']!=a['body_tag'] or binding['mcs_origin']!=plan['config']['mcs_origin']):
            return False
        rows=frame.selection(q)
        if len(rows)==1 and len(q['items']) in (2,3) and rows[0]['kind']=='open_pocket':
            from WorkbenchRegions import slot_lands,plan as region_plan
            if slot_lands(plan):
                row=rows[0]
                return bool(row['level'] in ('P1','P2') and row['source']['sha256']==table
                            and not frame.pending(q) and region_plan(plan))
        return bool(rows and len(rows)+1==len(q['items'])
            and sum(r['kind']=='exterior' and r['state']=='reference' for r in q['items'])==1
            and all(reason in ('','基准') for r,reason in planes.split(plan))
            and all(r['kind'] in ('open_pocket','rounded_rectangular_pocket','capsule_slot','through_capsule_slot')
                    and ((r['level'] in ('P1','P2') and r['source']['sha256']==table)
                         or (r['level']=='P3' and r['source']['sha256'] in frame.V9|frame.FRAME6))
                    and all(s['process_type'] in ('301','503') for s in r['stages']) for r in rows))
    except (KeyError,TypeError,AttributeError,IndexError,ValueError):
        return False

def standalone(plan):
    import WorkbenchCsvExterior as exterior,WorkbenchCsvFrame as frame
    q=plan.get('process_lookup') or {}
    if not q.get('items') or any(t.get('level')=='P4' for t in q['items']):return False
    import WorkbenchCsvPocket as pocket
    import WorkbenchCsvBores as bores
    if pocket.independent(plan) or bores.independent(plan) or bound_frames(plan):return True
    rows=frame.selection(q)
    import WorkbenchCsvChamfer as chamfer
    if len(rows)==len(q['items'])==1 and chamfer.eligible(q,rows[0]) and len(plan['analysis']['faces']) in (10,11,16,22):return True
    return (len(rows)==1 and exterior.eligible(q,rows[0]) and len(plan['analysis']['faces'])==6
            and all(t is rows[0] or t['state']=='reference' for t in q['items']))

def _row_order(plan):
    """Identify P4 instances across an NX reopen without using transient tags.
    The existing job signature separately binds resources, setup and CSV inputs.
    """
    faces={f['tag']:f for f in plan['analysis']['faces']}
    def coord(v):
        x=round(float(v),6)
        return x if x else 0.
    def face(tag):
        f=faces[tag]
        return [f['uf_type'],*[coord(x)for k in ('bounds','point','direction')for x in f[k]]]
    result=[]
    for item in plan['process_lookup']['items']:
        if item['level']!='P4':continue
        ident=[item['kind'],item['source']['rule'],item['setup'],
               [coord(x) for x in item['dimensions'].get('access_axis',[0.,0.,1.])],
               sorted(face(t)for t in item['face_tags']),item['stages'],
               sorted([t['major_mm'],t['pitch_mm'],t['thread_depth_mm'],t['hand']] for t in item['thread_data'])]
        buf=json.dumps(ident,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
        result.append(hashlib.sha256(buf).hexdigest())
    if not result or len(set(result))!=len(result):
        raise ValueError('P4 工艺实例为空或存在无法区分的加工区域')
    return result

def bind_order(plan,order):
    """Bind whole current records to the preview's P4 slots. Preserve all
    non-P4 positions, fresh associations, and every step within each template.
    """
    current=_row_order(plan)
    if not isinstance(order,list)or sorted(current)!=sorted(order):
        raise ValueError('副本加工面、方向、工序或模板与工艺预览不一致')
    if order==current:return plan
    source=plan['process_lookup']
    members=(e for e in source['items']if e['level']=='P4')
    by=dict(zip(current,members,strict=True))
    seq=iter(order)
    items=[by[next(seq)] if e['level']=='P4'else e for e in source['items']]
    bound=dict(plan,process_lookup=dict(source,items=items))
    if _row_order(bound)!=order or signature(bound)!=signature(plan):
        raise ValueError('绑定工艺顺序后校验不一致')
    return bound

def _display_entries(record,original):
    """Only retained operations may own a displayed process and its parameters."""
    if original:
        from WorkbenchCurrent import source_entries
        candidates=source_entries(record)
    else:
        candidates=[record.get('stock') or {}]
        candidates.extend(q for row in record['rows'] for q in row['attempts'])
        candidates.extend(record.get('repair',[]))
        candidates.extend(record.get('thread_trials',[]))
    expected=set(record['operations'])
    entries={}
    for item in candidates:
        name=item.get('name')
        if name not in expected or item.get('error'):continue
        if name in entries:raise ValueError('工序记录重复 '+name)
        entries[name]=item
    if not expected or len(expected)!=len(record['operations']) or set(entries)!=expected:
        raise ValueError('验证记录与保留工序不一致')
    return entries


def _display_order(part,nx,expected,labels=None):
    import WorkbenchProcess as process
    from WorkbenchMaterial import valid_path
    setup=part.CAMSetup
    def walk(group):
        for member in group.GetMembers():
            if isinstance(member,nx.CAM.Operation):yield member
            elif isinstance(member,nx.CAM.NCGroup):yield from walk(member)
    ops=list(walk(setup.GetRoot(nx.CAM.CAMSetup.View.ProgramOrder)))
    tags=[int(op.Tag) for op in ops]
    if (len(tags)!=len(set(tags)) or sorted(tags)!=sorted(int(o.Tag) for o in setup.CAMOperationCollection)
            or [process.identity(op) for op in ops]!=expected):
        raise ValueError('展示副本的工序集合或程序顺序与验证记录不一致')
    for key,op in zip(expected,ops):
        if not valid_path(op):raise ValueError('展示副本刀路无效 '+key)
        if labels is None:
            if op.Name!=key or process.attr(op,process.ID):raise ValueError('原工序标识异常 '+key)
        elif (op.Name!=labels[key] or process.attr(op,process.ID)!=key or
                process.attr(op,process.TRIAL)!='REVIEW'):
            raise ValueError('展示副本的名称或试算属性未保留 '+key)
    return ops


def _display_reservations(part,nx,ops):
    """Reserve names outside the retained P4 program using this open part only.

    The source had no operations, but may already have nested empty groups.
    Its saved creation tags cannot identify the new program in another session.
    """
    setup=part.CAMSetup
    view=nx.CAM.CAMSetup.View.ProgramOrder
    top={g.Tag for g in setup.GetRoot(view).GetMembers()}
    parents=[op.GetParent(view) for op in ops]
    stations={g.Tag for g in parents}
    if not stations:raise ValueError('展示副本没有装夹工序')
    owned=stations.copy()
    if not stations<=top:
        programs={g.GetParent().Tag for g in parents}
        if stations&top or len(programs)!=1 or not programs<=top:
            raise ValueError('展示副本的装夹不属于同一顶层程序')
        owned.update(programs)
    groups=getattr(setup,'CAMGroupCollection',None)
    if groups is None:
        # A flat program-only view has no other group names to reserve.
        if stations==top:return {}
        raise ValueError('无法核对展示副本中的既有组')
    return {g.Tag:g.Name.strip().upper() for g in groups if g.Tag not in owned}


def _open_copy(nx,s,path,kind):
    import WorkbenchPersistence as persistence
    if s.IsBatch is not True or s.Parts.Work is not None or s.Parts.Display is not None:
        raise ValueError('仅允许独立空白批处理会话')
    part,load=s.Parts.OpenBaseDisplay(str(path))
    try:
        persistence.check_load(s,part,load,path,kind)
    except Exception:
        if part is not None and part.FullPath and Path(part.FullPath).resolve()==path.resolve():
            part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        raise
    return part


def _save_generated(nx,s,part,target,input_sha256):
    """No audit or second open can convert a failed worker save into a success."""
    import WorkbenchPersistence as persistence
    if s.IsBatch is not True:raise ValueError('仅允许在独立批处理内保存验证副本')
    try:
        revision=persistence.save(part,nx,target,'工艺验证副本',session=s,private=True)
        if revision==input_sha256:
            raise ValueError('工艺验证副本与无工序输入相同，保存未确认')
    except Exception:
        if part.FullPath and Path(part.FullPath).resolve()==target.resolve():
            part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        raise


def _save_display(nx,folder,plan,receipt,hashes):
    """Open only a private clone. Never save or rename the validated PRT."""
    import WorkbenchProcess as process,WorkbenchPersistence as persistence
    s=nx.Session.GetSession()
    if not s.IsBatch or s.Parts.Work is not None:raise ValueError('仅允许独立空白批处理会话')
    original=receipt is not None
    target=folder/'P4_TEST.prt'
    record_path=folder/('stages.json' if original else 'native.json')
    if original:
        saved_receipt=json.loads((folder/'review'/'receipt.json').read_bytes())
        if (hashes[target]!=receipt['sha256'] or hashes[record_path]!=receipt['native_sha256'] or
                any(saved_receipt.get(k)!=receipt.get(k) for k in ('sha256','native_sha256','clsf','complete','production_release'))):
            raise ValueError('验证副本、复查回执或原工艺记录已变化')
    record=json.loads(record_path.read_bytes())
    entries=_display_entries(record,original)
    names=record['operations']
    stage=record.get('final_verification','original' if original else 'before')
    if stage not in ('original','before','after','cleanup','threaded'):raise ValueError('未知刀位阶段')
    cls=folder/(stage+'.cls')
    hashes[cls]=digest(cls)
    if hashes[cls]!=record[stage]['clsf_sha256'] or (original and receipt.get('clsf',hashes[cls])!=hashes[cls]):
        raise ValueError('验证刀位文件与原始摘要不一致')
    dest=folder/'display'
    dest.mkdir()
    if record.get('preflight'):
        pre=folder/'preflight.json'
        hashes[pre]=digest(pre)
        if pre.resolve()!=folder.resolve()/'preflight.json' or hashes[pre]!=record.get('preflight_sha256'):
            raise ValueError('预检文件与原验证文件不一致')
        (dest/'preflight.json').write_bytes(pre.read_bytes())
    if record.get('prepath_sha256'):
        effective=folder/'prepath.json'
        hashes[effective]=digest(effective)
        if effective.resolve()!=folder.resolve()/'prepath.json' or hashes[effective]!=record['prepath_sha256']:
            raise ValueError('刀路计算前有效参数记录不一致')
        (dest/'prepath.json').write_bytes(effective.read_bytes())
    view=dest/'XC_VIEW.prt'
    with view.open('xb') as out:out.write(target.read_bytes())
    if digest(view)!=hashes[target]:raise ValueError('复制后的零件摘要不一致')
    info=dict(operations=names,part_name=view.name,production_release=False,status='review')
    for reopen in (False,True):
        part=_open_copy(nx,s,view,'双语展示副本重开' if reopen else '双语展示副本')
        try:
            if not s.IsCamSessionInitialized():s.CreateCamSession()
            ops=_display_order(part,nx,names,info.get('labels'))
            reserved=_display_reservations(part,nx,ops)
            if not reopen:
                options={'protected':set(reserved)} if reserved else {}
                process.attach(part,nx,ops,record,plan,entries,dest,info,**options)
                if digest(dest/'before_labels.cls')!=hashes[cls]:
                    raise ValueError('展示副本刀位与原验证文件不一致')
                _display_order(part,nx,names,info['labels'])
                persistence.require_titles(info)
                view_hash=persistence.save(part,nx,view,'双语展示副本',session=s,private=True)
            else:
                import WorkbenchStations as stations
                stations.confirm(part,nx,ops,info)
                published=[info.get('program'),*info['stations']]
                if any(g and g['label'].strip().upper() in reserved.values() for g in published):
                    raise ValueError('重开后展示副本与既有程序组或装夹名称冲突')
                after=dest/'reopened.cls'
                part.CAMSetup.OutputClsf(ops,'CLSF_STANDARD',str(after),nx.CAM.CAMSetup.OutputUnits.Metric)
                if digest(after)!=info['named_cls_sha256'] or digest(dest/'named.cls')!=info['named_cls_sha256']:
                    raise ValueError('双语展示副本保存重开后刀位变化')
        finally:
            if part.FullPath and Path(part.FullPath).resolve()==view.resolve():
                part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        if not reopen:
            if persistence.digest(view)!=view_hash:raise ValueError('关闭展示副本后保存文件已变化')
            if view_hash==hashes[target]:raise ValueError('双语展示副本仍是原始文件，保存未确认')
    if digest(view)!=view_hash or digest(dest/'parameters.json')!=info['parameters_sha256']:
        raise ValueError('展示副本或参数记录已变化')
    summary=process.headline(info['parameter_summary'])
    import WorkbenchLabels as captions
    native_used=captions.verified_templates(dest,info,record)
    # Reuse the existing names.json record for opening this display copy in a
    # different session. It must never replace the raw operation identifiers.
    names_file=dest/'names.json'
    with names_file.open('x',encoding='utf8') as f:json.dump(info,f,ensure_ascii=False,indent=2)
    lines=['仅供仿真复核，禁止上机。原验证结果及未通过项保持不变。',summary,
           'SHA-256',*[p.relative_to(folder).as_posix()+'  '+h for p,h in hashes.items()],
           'display/XC_VIEW.prt  '+view_hash,'display/named.cls  '+info['named_cls_sha256'],
           'display/reopened.cls  '+info['named_cls_sha256'],'display/names.json  '+digest(names_file),
           'display/parameters.json  '+info['parameters_sha256'],
           '原程序组或装夹标识\t展示名称\t所属工序',
           *(g['id']+'\t'+g['label']+'\t'+', '.join(g.get('operations',[]))
             for g in [info.get('program'),*info.get('stations',[])] if g),
           '原工序标识\t展示名称',
           *(key+'\t'+info['labels'][key] for key in names)]
    if native_used:
        lines.extend(['原工序标识\tNX 工序模板回读',*(key+'\t'+native_used[key] for key in names if key in native_used)])
    return '\n'.join(lines)+'\n',info


def display_copy(nx,folder,plan,receipt=None):
    """An optional presentation failure must not promote or invalidate a trial."""
    files=[folder/'P4_TEST.prt',folder/('stages.json' if receipt is not None else 'native.json')]
    if receipt is not None:files.append(folder/'review'/'receipt.json')
    hashes={}
    try:
        hashes={p:digest(p) for p in files}
        evidence,info=_save_display(nx,folder,plan,receipt,hashes)
        (folder/'display'/'evidence.txt').write_text(evidence,'utf8')
        return info
    except Exception:
        (folder/'display_error.txt').write_text(traceback.format_exc(),'utf8')
    finally:
        if any(digest(p)!=h for p,h in hashes.items()):raise ValueError('制作展示副本期间原验证文件已变化')


def _display_links(folder):
    if (folder/'display_error.txt').is_file():
        lines=(folder/'display_error.txt').read_text('utf8',errors='replace').splitlines()
        detail=html.escape(lines[-1][:240]) if lines else '请查看失败记录'
        return ('<p><a href="display_error.txt">双语展示副本未完成，查看失败记录</a> · '+detail+
                '。请以原工艺验证记录为准。</p>')
    dest=folder/'display'
    if not dest.exists():return ''
    try:
        import WorkbenchPersistence as persistence
        info=persistence.display_info(folder)
        if not (dest/'parameters.html').is_file():raise ValueError('参数页面缺失')
        import WorkbenchProcess as process
        summary=process.headline(info['parameter_summary'])
    except Exception as exc:
        return '<p>双语展示副本待核 · '+html.escape(str(exc))+'。请以原工艺验证记录为准。</p>'
    return ('<section style="padding:12px;background:#fff0d8"><b>双语展示副本 · 原验证结论不变</b>'
            '<br>'+html.escape(summary)+'<br><a href="display/XC_VIEW.prt">打开 XC_VIEW.prt</a> · '
            '<a href="display/parameters.html">逐道参数与核对依据</a> · '
            '<a href="display/evidence.txt">名称对照与文件摘要</a><br>NX 打开路径：'
            +html.escape(str(dest/'XC_VIEW.prt'))+'</section>')


def status(folder,title,msg,active=False,*,retained=True):
    if not retained:
        title='未保留工序 · 未保存工艺副本，未放行'
        msg='P4_TEST.prt 仅为无工序的输入副本。'+msg
    page=folder/'status.html'
    links=''.join('<p><a href="'+file.relative_to(folder).as_posix()+'">'+html.escape(label)+'</a></p>' for file,label in
                  [(folder/'review/thread_study/form/XC_WHOLE_PLAIN.prt','无槽整件副本 · 仅供复核'),
                   (folder/'review/thread_study/form/plain.txt','无槽牙尾与理论截面偏差'),
                   (folder/'whole_report.html','打开整件报告 · 全部测点与逐道回放'),(folder/'planar_report.html','打开平面报告 · 分组查看刀具与残料'),(folder/'planar.csv','平面加工与暂缓清单'),(folder/'full_plan.json','完整识别结果'),(folder/'review/thread_study/form/XC_WHOLE_RELIEF.prt','打开带退刀槽的整件铣牙试验副本 · 禁止生产'),
                   (folder/'review/thread_study/form/RELIEF_DESIGN.prt','查看退刀槽设计实体'),
                   (folder/'review/thread_study/form/relief.txt','铣牙试验核对摘要'),
                   (folder/'review/thread_study/form/final_check/receipt.json','铣牙副本全部工序的独立重开检查'),
                   (folder/'review/thread_study/form/ipw_repair/XC_IPW_REPAIRED_REVIEW.prt','NX 修复小平面体副本 · 禁止生产'),
                   (folder/'review/thread_study/form/ipw_repair/roundtrip.txt','小平面体重开与坐标比对'),
                   (folder/'review/thread_study/form/raw_validation.json','两档原始 IPW 检查与试验刀具截面'),
                   (folder/'review/thread_study/form/ipw_repair/summary.txt','网格修复副本复查'),
                   (folder/'review/thread_study/form/ipw_repair/audit.json','网格修复偏差与证据'),
                   (folder/'review/thread_study/form/ipw_repair/IPW_REPAIRED.ply','修复网格副本 · 保留 NX 原始结果'),
                   (folder/'review/thread_study/form/relief_evidence.json','铣牙整件复核明细'),
                   (folder/'review/thread_study/form/deviation.csv','牙型和牙尾径向偏差'),
                   (folder/'P4_TEST.prt','原工艺验证副本'),(folder/'review/exterior_stock.txt','外形截面留料'),(folder/'review/spindle.json','主轴与刀位核对记录'),(folder/'review/spindle_error.txt','主轴核对失败记录'),(folder/'review/advanced.cls','NX 高级刀位文件'),(folder/'review/sampling/uniform_after/comparison.json','重开后加密采样明细'),(folder/'review/sampling/refine_after/comparison.json','模型细化采样明细'),(folder/'review/sampling_error.txt','二次材料去除复查失败记录'),(folder/'review/thread_study_error.txt','详细螺纹复核失败记录'),(folder/'review/thread_study/points.csv','螺纹疑似缺料逐点对照'),
                   (folder/'review/thread_study/form_error.txt','附加刀具试验未完成'),
                   (folder/'review/thread_study/form/analysis.txt','单牙刀副本复核摘要（不放行）'),
                   (folder/'review/thread_study/form/native_check.json','成形刀 NX 过切和刀柄检查'),
                   (folder/'review/thread_study/form/reopened_check.json','重开后成形刀过切和刀柄复查'),
                   (folder/'review/thread_study/form/terminal_access.csv','牙尾残料逐点可达性'),
                   (folder/'review/thread_study/form/terminal_contact.csv','牙尾保留区域受切明细'),
                   (folder/'review/thread_study/form/section_summary.txt','中段、两端和牙尾保护检查'),
                   (folder/'review/thread_study/form/witness.csv','成形刀与原始疑点逐点对照'),
                   (folder/'review/thread_study/form/section_check.csv','螺纹两端及中段对照'),
                   (folder/'review/thread_study/form/ipw/comparison.json','单牙刀 NX 原生网格检查'),
                   (folder/'review/thread_study/form/independent_256_100/summary.txt','独立重建检查（仅供对照）'),
                   (folder/'review/thread_study/sources.csv','螺纹复核文件与摘要'),(folder/'review/thread_study/THREAD_DESIGN.prt','详细螺纹参考件（无加工工序）'),(folder/'stages.json','原模板逐步回执'),(folder/'review/reopen.json','保存重开与刀具检查'),(folder/'review/receipt.json','整件复查与原始诊断'),(folder/'native.json','逐项刀路和质量检查'),(folder/'alternate.json','非参数刀具复查'),(folder/'error.txt','失败详情')]if not active and file.is_file() and (file.parent.name!='thread_study' or ((file.parent/'sources.csv').is_file() and not (folder/'review/thread_study_error.txt').exists())) and (file.suffix!='.prt' or title.startswith(('P4 验证结束','平面试算结束','整件试算结束'))))
    body=('<!doctype html><meta charset="utf-8">'+('<meta http-equiv="refresh" content="8">' if active else '')+
         '<title>XC · P4</title><body style="font:17px/1.8 Microsoft YaHei;margin:6%;color:#15395a">'
         '<h1>'+html.escape(title)+'</h1>'+
         (_display_links(folder) if not active and title.startswith(('P4 验证结束','平面试算结束','整件试算结束','原表验证结束')) else '')+
         '<p>'+html.escape(msg)+'</p>'+links+
         '<p>普通验证仅试算 P4。原模板模式另试算符合条件的 V4 虎钳或吸盘外形、V6 四壁与倒角、V6/V9 框槽、V9 直孔、NX12 锥口及示范库 D3.5 通孔循环和指定颜色曲面。测试刀柄、分方向虚拟底板与采样结果不用于生产放行。原件未修改。</p>')
    temp=folder/'status.tmp'
    temp.write_text(body,'utf8')
    import time
    for retry in range(12):
        try:temp.replace(page);break
        except PermissionError:
            if retry==11:raise
            time.sleep(.12)

def require_trial_tools(*sources):
    """A copy worker cannot reconstruct site evidence or carry a physical assembly."""
    fields=('xc_tool_assemblies','tool_assemblies','tool_assembly','planned_holders')
    for source in sources:
        if source is None:continue
        if not isinstance(source,dict):raise ValueError('刀具绑定信息格式不符')
        for item in (source,source.get('workbench_binding',{}),source.get('config',{}),
                     *(source.get('operations') or ())):
            if isinstance(item,dict) and (any(item.get(k) for k in fields) or any(
                    item.get(k) is not None for k in ('real_operations','real_fit','mount_reader'))):
                raise ValueError('当前验证只支持独立测试刀柄，保留已有刀柄绑定，不会代换。')


def request(folder,part_path,plan,choices,config,*,original=False,planar=False,whole=False):
    require_trial_tools(plan,config)
    part=Path(part_path)
    if not part.is_file() or part.suffix.lower()!='.prt':raise ValueError('请先保存本地 NX 零件')
    data=dict(source=str(part.resolve()),sha256=digest(part),signature=signature(plan),choices=choices,
              config={k:v for k,v in config.items()if k not in ('setup_binding','automatic_sources','hole_intents')})
    if data['config'].get('face_policy') or data['config'].get('tap'):
        raise ValueError('含单独保护或攻丝设置，无法跨副本复用面标识')
    if not original and not data['signature']['rows']:raise ValueError('独立验证须启用原模板模式')
    if original:
        data['mode']='original_templates'
        if data['signature']['rows']:data['p4_order']=_row_order(plan)
    if whole:
        import WorkbenchWhole as piece
        if not original or planar:raise ValueError('整件模式需要独立的原模板副本')
        data['profile']=piece.PROFILE
        from WorkbenchCsvReam import sample_finish,SLOTS_NOMINAL
        data['whole_sha256']=SLOTS_NOMINAL if sample_finish(part,plan) else piece.fingerprint(piece.route(plan))
    if planar:
        import WorkbenchPlanar as region
        if not original:raise ValueError('平面模式需要按原模板执行')
        data['profile']=region.PROFILE
        data['planar_sha256']=region.fingerprint(region.project(plan))
    path=folder/'request.json'
    with path.open('x',encoding='utf8') as f:json.dump(data,f,ensure_ascii=False,allow_nan=False)
    status(folder,'正在启动 NX 副本验证',part.name,True)
    return path

def start(path,nx_dir):
    data=json.loads(Path(path).read_bytes())
    require_trial_tools(data,data.get('config'))
    runner=Path(nx_dir)/'NXBIN/run_journal.exe'
    if not runner.is_file():raise ValueError('无法定位 NX 批处理程序')
    folder=path.parent
    dirs=folder/'journal_dirs.dat'
    from WorkbenchPaths import XC
    dirs.write_text(XC.as_posix()+'\n','ascii')
    env={**os.environ,'UGII_BASE_DIR':str(nx_dir),'UGII_CUSTOM_DIRECTORY_FILE':str(dirs)}
    for k in ('UGII_USER_DIR','PYTHONHOME','PYTHONPATH'):env.pop(k,None)
    if data.get('mode')=='original_templates':
        import WorkbenchP4Solid as solid
        solid.prepare_env(folder,nx_dir,env)
    with (folder/'journal.log').open('wb') as log:
        return subprocess.Popen([str(runner),str(Path(__file__).resolve()),'-args',str(path)],
              stdout=log,stderr=subprocess.STDOUT,env=env,cwd=folder,creationflags=0x08000000)

def launch(context,state,root,*,original=False,planar=False,whole=False):
    # NX FBM preview itself dirties an otherwise clean part. Capture the saved
    # revision before showing the modal selector and verify it again in the child.
    api=context.api
    if api.holders or getattr(api,'planned_holders',None) or getattr(api,'review',None) is not None:
        raise ValueError('当前验证只支持独立测试刀柄，保留已有刀柄绑定，不会代换。')
    require_trial_tools(state,getattr(api,'state',None),context.plan,api.p4_config)
    snapshot=getattr(context,'p4_saved',None)
    if not snapshot:raise ValueError('请先保存零件，再重新打开自动编程。验证只读取已保存的副本。')
    if snapshot!=(context.part.FullPath,digest(context.part.FullPath)):
        raise ValueError('预览期间文件已变化，请重新打开自动编程')
    if list(context.part.CAMSetup.CAMOperationCollection):raise ValueError('为保护已有刀路，请使用无工序的零件副本进行 P4 验证。')
    root=Path(root)/'reports'/'P4'
    root.mkdir(parents=True,exist_ok=True)
    path=Path(tempfile.mkdtemp(prefix='P4_',dir=root))
    import WorkbenchXctool as xc
    choices={k:xc.selection_key(context.api.c,state,k)for k in context.api.bound}
    args=path,context.part.FullPath,context.plan,choices,context.api.p4_config
    job=request(*args,original=True,whole=True) if whole else request(*args,original=True,planar=True) if planar else request(*args,original=True) if original else request(*args)
    start(job,os.environ.get('UGII_BASE_DIR',''))
    return path

def edge_note(folder):
    messages=[]
    for stage,label in [('uniform_after','加密'),('refine_after','细化')]:
        path=folder/'review'/'sampling'/stage/'comparison.json'
        if not path.is_file():continue
        scan=json.loads(path.read_bytes())
        report=scan.get('exact_subdivision')
        if not report:continue
        if (report.get('verified') is True and report.get('probes_unchanged') is True
            and report.get('remaining_edges')==0 and report.get('raw_edges')==scan['boundary_or_nonmanifold_edges']
            and report.get('splits') and report.get('triangles_before')==scan['triangles']
            and digest(path.with_name('final_ipw.json'))==scan['mesh_sha256']):
            messages.append('%s网格有 %d 处共线分段。仅在复核副本拆分长边后异常边为 0，所有测点判定一致。'%(label,len(report['splits'])))
        else:messages.append(label+'网格仍有异常，需复核原始边及采样结果。')
    return ''.join(messages)

def worker(job):
    data=json.loads(job.read_bytes())
    require_trial_tools(data,data['config'])
    import NXOpen as nx,NXOpen.CAM,NXOpen.UF,NXOpen.Features,NXOpen.Layer
    folder=job.parent
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from WorkbenchPaths import XC
    sys.path.insert(1,str(XC))
    import xc_setup_binding as sb
    import WorkbenchAutoCam as auto,WorkbenchXctool as xc,xc_part_process_config as cfg,WorkbenchP4 as p4
    s=nx.Session.GetSession()
    if not s.IsBatch or s.Parts.Work is not None:raise ValueError('只能在独立的 NX 批处理会话中验证')
    source=Path(data['source']);target=folder/'P4_TEST.prt'
    buf=source.read_bytes()
    if hashlib.sha256(buf).hexdigest()!=data['sha256']:raise ValueError('源文件已变化')
    with target.open('xb') as f:f.write(buf)
    p=_open_copy(nx,s,target,'工艺验证副本')
    if not s.IsCamSessionInitialized():s.CreateCamSession()
    if Path(p.FullPath).resolve()!=target.resolve() or list(p.CAMSetup.CAMOperationCollection):raise ValueError('不是空白验证副本')
    state=dict(events=[],preferred_provider='XCTOOL')
    conditions=data['signature'].get('conditions',{})
    if 'machine' in conditions:
        import WorkbenchMachine as machine
        state['xc_machine'],state['xc_allow_flip']=machine.settings(conditions)
    for key,v in data['choices'].items():xc.confirm(cfg,state,key,v)
    _,ctx=auto.make_context(cfg,state,nx)
    ctx.body=sb.selected_target(p,nx,ctx.setup_binding)
    ctx.check_body(ctx.body)
    status(folder,'正在核对零件和工艺',source.name,True)
    config=data['config']
    config['name_prefix']=ctx.prefix
    plan=json.loads(ctx.api.invoke('plan',json.dumps(config)))
    if not plan.get('process_lookup'):raise ValueError('副本未能重新匹配 '+str(plan.get('errors',[]))[:240])
    actual=signature(plan)
    if actual['setup']!=data['signature'].get('setup'):
        raise ValueError('磁盘副本的毛坯、零点或安全平面与预览不一致。请另存已设置的无工序零件，再重新预览。')
    if actual!=data['signature']:raise ValueError('副本几何、装夹条件或工艺库与预览不一致，请重新核对')
    if not data['signature']['rows'] and (data.get('mode')!='original_templates' or not standalone(plan)):
        raise ValueError('独立外形、框槽或孔加工原表验证条件不符')
    if 'p4_order' in data:
        if data.get('mode')!='original_templates':raise ValueError('工艺顺序只能绑定原模板')
        bound=bind_order(plan,data['p4_order'])
        if bound is not plan:
            with (folder/'plan_recognized.json').open('x',encoding='utf8')as raw:
                json.dump(plan,raw,ensure_ascii=False,allow_nan=False)
        plan=bound
    import WorkbenchWhole as piece
    whole=data.get('profile')==piece.PROFILE
    planar=None if whole else data.get('profile')
    if whole:
        if data.get('mode')!='original_templates' or 'planar_sha256'in data:raise ValueError('整件执行范围冲突')
        from WorkbenchCsvReam import sample_finish,apply_sample_finish,SLOTS_NOMINAL,SLOTS_NOTE
        if data['whole_sha256']==SLOTS_NOMINAL and sample_finish(source,plan):
            status(folder,'准备独立的孔口和铰孔名义尺寸副本',SLOTS_NOTE,True)
            (folder/'sharp_input.json').write_text(json.dumps(plan,ensure_ascii=False),'utf8')
            apply_sample_finish(nx,p,plan,folder)
            _,ctx=auto.make_context(cfg,state,nx)
            ctx.body=sb.selected_target(p,nx,ctx.setup_binding)
            ctx.check_body(ctx.body)
            plan=json.loads(ctx.api.invoke('plan',json.dumps(config)))
            if not plan.get('process_lookup') or piece.fingerprint(plan)!=SLOTS_NOMINAL:
                raise ValueError('SLOTS 孔口几何或四道工艺未通过独立重识别')
        full=plan
        plan=piece.route(full)
        if piece.fingerprint(plan)!=data.get('whole_sha256'):raise ValueError('整件特征或工艺发生变化')
        (folder/'full_plan.json').write_text(json.dumps(full,ensure_ascii=False),'utf8')
    elif 'whole_sha256'in data:raise ValueError('整件配置缺失')
    if planar is not None or 'planar_sha256' in data:
        import WorkbenchPlanar as region
        if planar!=region.PROFILE or data.get('mode')!='original_templates':raise ValueError('不支持的平面配置')
        full=plan
        plan=region.project(full)
        if region.fingerprint(plan)!=data['planar_sha256']:raise ValueError('前后两次的平面区域或工艺发生变化')
        region.write_list(folder,full)
    (folder/'plan.json').write_text(json.dumps(plan,ensure_ascii=False),'utf8')
    status(folder,'正在生成平面刀路并按残料自动补加工' if planar else '正在生成整件刀路并自动补加工' if whole else '正在生成并检查刀路',source.name,True)
    if data.get('mode')=='original_templates':
        import WorkbenchOriginal as source_steps
        existing_bodies={int(b.Tag) for b in p.Bodies}
        if whole:
            result,ops=source_steps.run(p,nx,plan,folder,csv_frames='frame_sha256' in signature(plan),whole=True)
        elif planar:
            result,ops=source_steps.run(p,nx,plan,folder,csv_frames='frame_sha256' in signature(plan),planar_only=True)
        else:
            result,ops=source_steps.run(p,nx,plan,folder,csv_frames=any(k in data['signature']for k in ('frame_sha256','pending_sha256')))
        from WorkbenchCurrent import verify_hole_chain
        reasons=verify_hole_chain(folder,result,plan)
        if reasons:raise ValueError('独立孔加工复核未通过 · '+' / '.join(reasons))
        if digest(source)!=data['sha256']:raise ValueError('源文件版本变化，已停止验证')
        if ops:
            if not result.get('rows') and result.get('csv_frame') and actual.get('only_holes'):
                import WorkbenchCsvCycles as cycles
                cycles.hide_new_net_boxes(plan,p,nx,existing_bodies)
            _save_generated(nx,s,p,target,data['sha256'])
        p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        receipt=None
        if ops:
            import WorkbenchPlanarCheck as checks
            checks.persist(nx,folder,target,result,plan)
            import WorkbenchP4Audit as audit
            status(folder,'正在重开副本，核对刀具并复查原生诊断',source.name,True)
            receipt=audit.audit(nx,folder,target,folder/'review')
            if digest(source)!=data['sha256']:raise ValueError('复查后原件版本变化，当前副本已过期')
        replay='未完成重开后的材料去除复查。'
        if receipt is not None and (audit.verified(receipt) or (whole and audit.diagnostic_thread_replay(folder,receipt))):
            status(folder,'正在重开并加密复查残料和缺料',source.name,True)
            try:
                replay=audit.repeat_material(nx,folder,target,receipt)+edge_note(folder)
                import WorkbenchThreadReview
                if whole and source.stem.upper().endswith('_XC_RELIEF_TEST'):
                    status(folder,'正在生成独立试验的牙型并重开检查两档原始 IPW',source.name,True)
                replay+=WorkbenchThreadReview.review(nx,folder,receipt,result)
                if standalone(plan) and len(plan['analysis']['faces'])==6:
                    import WorkbenchCsvExterior as exterior
                    replay+=exterior.plate_stock(plan,result,folder)
                elif standalone(plan) and len(plan['analysis']['faces'])==10 and all(
                        f['uf_type']==22 for f in plan['analysis']['faces']):
                    import WorkbenchCsvChamfer as chamfer
                    replay+=chamfer.profile_stock(plan,result,folder)
                elif standalone(plan) and len(plan['analysis']['faces'])==16 and any(
                        r['kind']=='exterior' and r['state']=='csv' for r in plan['process_lookup']['items']):
                    import WorkbenchCsvIsland as island
                    replay+=island.signed(plan,result,folder)
            except Exception as error:
                (folder/'review'/'sampling_error.txt').write_text(traceback.format_exc(),'utf8')
                replay='加密复查未完成，保留原始结果。'+str(error)[:220]
            if digest(source)!=data['sha256'] or digest(target)!=receipt['sha256']:
                raise ValueError('材料去除复查后原件或验证副本有变化')
        speed='主轴转速未核实。'
        if receipt is not None:
            import WorkbenchSpindle
            speed=WorkbenchSpindle.summary(folder/'review',receipt,result)
        import WorkbenchCsvExterior as exterior
        replay=exterior.stock_note(plan,result)+replay
        shown=display_copy(nx,folder,plan,receipt) if receipt is not None else None
        if whole:
            detail=piece.report(folder,plan,result,receipt,shown)
            status(folder,'整件试算结束 · 未放行',detail+speed+replay,retained=bool(ops))
            return
        if planar:
            detail=region.report(folder,full,result,receipt,shown)
            status(folder,'平面试算结束 · 未放行',region.message(region.preview(full))+detail+' 实际保留 %d 道。'%len(ops)+
                 '仅核对计划内工序，整件残料可能含未编程区域。'+source_steps.summary(result,receipt)+speed+replay,retained=bool(ops))
            return
        status(folder,'原表验证结束 · 未放行' if not result['rows'] else 'P4 验证结束 · 原模板未放行',source_steps.summary(result,receipt)+speed+replay,retained=bool(ops))
        return
    if data.get('mode') is not None:raise ValueError('未知验证模式')
    result,ops=p4.run(p,nx,plan,folder)
    if not ops:raise ValueError('没有可保留的刀路，详见逐项回执')
    _save_generated(nx,s,p,target,data['sha256'])
    import WorkbenchP4Alternate
    checks=[result.get('stock',{})]+[a for row in result['rows'] for a in row['attempts']]+result.get('repair',[])+result.get('thread_trials',[])
    flagged={a['name']for a in checks if a.get('name') in result['operations'] and not a.get('error')
            and a.get('gouge',{}).get('diagnostics',{}).get('codes')}
    alternate=[]
    for operation in ops:
        if operation.Name not in flagged:continue
        try:alternate.append(WorkbenchP4Alternate.verify(p.CAMSetup,operation,nx))
        except Exception as ex:alternate.append(dict(name=operation.Name,error=str(ex),completed=False))
    if alternate:(folder/'alternate.json').write_text(json.dumps(alternate,ensure_ascii=False,indent=1),'utf8')
    if digest(source)!=data['sha256']:raise ValueError('运行期间原件已经变化，当前副本已过期')
    p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    final=result.get(result.get('final_verification','before'),{})
    scan=final.get('residual',{})
    evidence=[result.get('stock',{})]+[a for row in result['rows'] for a in row['attempts']]+result.get('repair',[])+result.get('thread_trials',[])
    warnings=sum(1 for a in evidence if a.get('name') in result['operations'] and not a.get('error')
                 and a.get('gouge',{}).get('diagnostics',{}).get('codes'))
    detail=' · 原生检查有警告 %d 道 · 刀位复核异常 %s · 符号螺纹范围内差异 %d 点，牙型未验证'%(
        warnings,len(final['motion']['unresolved'])if 'motion'in final else '未验证',
        len(result.get('thread_zones',{}).get('within_symbolic_thread',[])))
    if result.get('stock_error'):detail+=' · 整件开粗未完成，'+str(result['stock_error'])[:120]
    if result.get('thread_error'):detail+=' · '+result['thread_error']
    display_copy(nx,folder,plan)
    status(folder,'P4 验证结束，未放行',source.name+' · 有刀路 %d / %d 项 · 保留 %d 道工序 · 补加工 %d 道 · 残料采样 %s · 缺料采样 %s'%(
        sum(row['status']=='PATH'for row in result['rows']),len(result['rows']),len(ops),result.get('retained_repair_count',0),
        scan.get('stock','未验证'),scan.get('missing','未验证'))+detail)

if __name__=='__main__':
    job=Path(sys.argv[1]).resolve()
    if job.name!='request.json':raise ValueError('bad job')
    try:worker(job)
    except Exception as exc:
        (job.parent/'error.txt').write_text(traceback.format_exc(),'utf8')
        status(job.parent,'验证中断',str(exc))
        raise
