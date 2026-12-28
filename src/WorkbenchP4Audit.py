"""Reopen, trace, and independently verify original P4 operations. Never save the verification session."""
from pathlib import Path
import json,traceback
import WorkbenchP4Recheck as qc
from WorkbenchP4Recheck import sha

def readback(nx,folder,path,record,dest):
    s=nx.Session.GetSession()
    if not s.IsBatch or s.Parts.Work is not None:raise ValueError('batch verification on closed test copy only')
    import WorkbenchMaterial as mat
    expected=record['operations']
    if not expected or len(expected)!=len(set(expected)):raise ValueError('missing or duplicate operations')
    owner={e['name']:row for row in record['rows'] for st in row['native'] for e in st['attempts'] if e.get('retained')}
    # Repairs can also use a source subtype. They are not source stages, and have their own provenance.
    for item in record.get('repair',[]):
        if 'stage' not in item or item.get('name') not in expected or item.get('error'):continue
        if (item['name'] in owner or item['index']!=0 or not item['feature_id'].startswith('IPW_')
                or item['stage']['subtype']!='PLANAR_PROFILE' or not item.get('retained')):
            raise ValueError('ambiguous supplemental shoulder profile')
        owner[item['name']]=dict(feature_id=item['feature_id'],rule='XC-IPW-SHOULDER')
    entries=[record.get('stock',{})]+[a for row in record['rows']for st in row['native']for a in st['attempts']if a.get('retained')]
    csv={e['name']:e for e in record.get('csv_frame',{}).get('steps',[]) if e.get('retained')}
    entries.extend(csv.values())
    if record.get('planar_recut'):plan=json.loads((folder/'plan.json').read_bytes())
    if csv:
        import WorkbenchCsvFrame as frame
        plan=json.loads((folder/'plan.json').read_bytes())
        for e in csv.values():
            if 'inherited'in e:
                import WorkbenchCsvBores as bores
                bores.verify_preceding(e,csv,expected)
    if record.get('final_verification') in ('after','cleanup'):entries.extend(record.get('repair',[]))
    evidence={a['name']:a for a in entries if a.get('name')in expected and not a.get('error')}
    cls=folder/(record.get('final_verification','original')+'.cls')
    tools={k.split(',')[0]:k.splitlines()[0].split(',TOOL,')[1]for k in cls.read_text('gb18030').split('TOOL PATH/')[1:]}
    digest=sha(path)
    part,st=s.Parts.OpenBaseDisplay(str(path));st.Dispose()
    try:
        if not s.IsCamSessionInitialized():s.CreateCamSession()
        setup=part.CAMSetup
        actual={op.Name:op for op in setup.CAMOperationCollection}
        import WorkbenchPlanarCheck as planar
        planar.require_status(record,actual)
        results=[]
        numbers={}
        for name in expected:
            row=dict(name=name,valid=False);results.append(row)
            try:
                op=actual[name]
                tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
                tag=op.GetStringAttribute('XC_CSV_FEATURE' if name in csv else 'XC_P4_FEATURE')
                lib=next(t for t in record['tools'] if t['name'].upper()==tool.Name.upper())
                if 'solid_tool' in evidence[name]:
                    import WorkbenchP4Solid as solid
                    solid.verify_reopen(op,nx,folder,evidence[name],lib)
                fields=lib['parameters']
                factory='CreateMillToolBuilder'
                if 'TlPointAngBuilder'in fields:factory='CreateDrillStdToolBuilder'
                if 'TlPilotDiaBuilder' in fields:factory='CreateDrillCounterboreToolBuilder'
                if lib.get('catalog'):
                    import WorkbenchCatalogCutters as catalog
                    catalog.verify(tool,lib['catalog'])
                if lib.get('spot_drill'):factory='CreateDrillSpotdrillToolBuilder'
                if 'TlLowCorRadBuilder'in fields:factory='CreateTToolBuilder'
                if 'TlPitchBuilder'in fields:factory='CreateDrillTapToolBuilder' if 'TlIncludedAngBuilder'in fields else 'CreateDrillThreadMillToolBuilder'
                b=getattr(setup.CAMGroupCollection,factory)(tool)
                try:
                    matched=all(abs(getattr(b,k).Value-v)<1.e-5 for k,v in fields.items())
                    number=int(b.TlNumberBuilder.Value)
                finally:b.Destroy()
                if number in numbers and numbers[number]!=tool.Name:raise ValueError('刀号冲突')
                numbers[number]=tool.Name
                target=evidence[name]['length']
                row.update(tool=tool.Name,number=number,feature=tag,tool_matches=matched and tool.Name.upper()==tools[name].upper(),
                           length=op.GetToolpathCuttingLength(),expected_length=target,path=mat.valid_path(op))
                row['valid']=row['path'] and row['tool_matches'] and abs(row['length']-target)<1.e-4 and bool(tag)
                if record.get('planar_recut') and evidence[name] in record.get('repair',[]):
                    import WorkbenchRecut as recut
                    row['valid']=row['valid'] and recut.verify_reopen(nx,op,tool,evidence[name],plan)
                if name==record.get('stock',{}).get('name'):
                    import WorkbenchP4 as p4
                    original=json.loads((folder/'plan.json').read_bytes())
                    ref=original['process_lookup']['tool_library']
                    selected=p4.stock_tool(ref,original['analysis']['size'][2])
                    if not selected or not (tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)==lib['source_id']==selected['selected_id']):
                        raise ValueError('开粗刀来源与原选刀库不一致')
                if 'notch_ipw' in record and name=='IPW_NOTCH_D10':
                    import WorkbenchCsvIsland as island
                    row['notch_repair_verified']=island.verify_reopen(op,nx,plan,record,folder)
                    row['valid']=row['valid'] and row['notch_repair_verified']
                if name in csv:
                    row['csv_source_verified']=frame.verify_reopen(op,tool,nx,plan,csv[name])
                    row['valid']=row['valid'] and row['csv_source_verified']
                if 'stage'in evidence[name]:
                    ev=evidence[name]
                    row['source_verified']=all(op.GetStringAttribute('XC_P4_'+key)==val for key,val in [
                        ('SOURCE',ev['stage']['template']),('HASH',ev['stage']['native_sha256']),
                        ('SUBTYPE',ev['stage']['subtype']),('STEP',str(ev['index']))])
                    row['source_verified']=(row['source_verified'] and tag==owner[name]['feature_id']
                       and op.GetStringAttribute('XC_P4_RULE')==owner[name]['rule'] and type(op).__name__==ev['nx_type'])
                    row['valid']=row['valid'] and row['source_verified']
            except Exception as exc:row.update(valid=False,error=str(exc),trace=traceback.format_exc()[-440:])
        result=dict(sha256=digest,count=len(actual),expected=len(expected),checks=results,
                    persisted=all(q['valid'] for q in results) and set(actual)==set(expected) and bool(results),
                    native_sha256=sha(folder/'stages.json'),production_release=False)
    finally:part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    if sha(path)!=digest:raise ValueError('saved copy modified by readback')
    (dest/'reopen.json').write_text(json.dumps(result,ensure_ascii=False,indent=1),'utf8')
    return result

def audit(nx,folder,path,dest):
    import WorkbenchMaterial as mat
    s=nx.Session.GetSession()
    dest.mkdir(parents=True,exist_ok=False)
    rec=json.loads((folder/'stages.json').read_bytes())
    digest=sha(path)
    orig=readback(nx,folder,path,rec,dest)
    if not orig['persisted'] or digest!=orig['sha256'] or orig['native_sha256']!=sha(folder/'stages.json'):
        raise ValueError('saved operation or tool readback failed')
    part,ls=s.Parts.OpenBaseDisplay(str(path));ls.Dispose()
    out=dict(original=folder.parent.name,sha256=digest,native_sha256=orig['native_sha256'],code=qc.sha(qc.__file__),audit_code=sha(__file__),checks={},complete=False,production_release=False)
    def flush():
        p=dest/'receipt.json'
        q=p.with_suffix('.tmp')
        q.write_text(json.dumps(out,ensure_ascii=False,indent=1),encoding='utf8')
        q.replace(p)
    try:
        if not s.IsCamSessionInitialized():s.CreateCamSession()
        setup=part.CAMSetup
        oc=setup.CAMOperationCollection
        objects={op.Name:op for op in oc}
        uf=nx.UF.UFSession.GetUFSession()
        plan=json.loads((folder/'plan.json').read_bytes())
        ref=plan['config']['setup_binding']['body']['bounds']
        bodies=[b for b in part.Bodies if b.IsSolidBody]
        out['bodies']=[(b.Name,len(b.GetFaces()),list(uf.ModlGeneral.AskBoundingBox(b.Tag)),b.IsBlanked) for b in bodies]
        exterior=[objects[e['name']] for e in rec.get('csv_frame',{}).get('steps',[]) if e.get('retained') and e['feature']=='EXTERIOR']
        if exterior:
            import WorkbenchCsvFrame as frame
            body=frame.work_body(nx,exterior[0],part,plan)
            if any(frame.work_body(nx,o,part,plan).Tag!=body.Tag for o in exterior[1:]):
                raise ValueError('外形工序的工件引用不同')
        else:
            body,=[b for b,(_,count,box,_) in zip(bodies,out['bodies']) if count==len(plan['analysis']['faces']) and max(abs(x-y)for x,y in zip(box,ref))<.001]
        plate,=[b for b in part.Bodies if b.IsSolidBody and b.Name=='XC_VIRTUAL_TEST_PLATE']
        entries=[rec.get('stock',{})]+[a for row in rec['rows']for st in row['native']for a in st['attempts']if a.get('retained')]
        entries.extend([a for a in rec.get('repair',[]) if a.get('name') in objects and not a.get('error')])
        entries.extend(e for e in rec.get('csv_frame',{}).get('steps',[]) if e.get('retained'))
        whole=(folder/'request.json').is_file() and json.loads((folder/'request.json').read_bytes()).get('profile')=='whole_v1'
        targets={a['name']:a for a in entries if a.get('name')in objects and (whole or a['gouge']['diagnostics']['codes'] or a['gouge'].get('surface_context')
                 or (rec.get('notch_faceting') and a.get('retained')) or a.get('guide') or a.get('solid_tool') or (rec.get('planar_recut') and a in rec.get('repair',[])) or a.get('full') or a.get('planar_fan') or a.get('planar_trial'))}
        out['expected']=list(targets)
        if set(objects)!=set(rec['operations']):raise ValueError('unexpected reopened CAM operations')
        if set(objects)!={a.get('name')for a in entries if a.get('name')}:raise ValueError('missing operation evidence')
        for k,a in targets.items():
            op=objects[k]
            if not mat.valid_path(op):raise ValueError('invalid path '+k)
            if a.get('planar_trial'):
                import WorkbenchPlanarCheck as planar
                planar.verify_repeat(folder,a)
            if a.get('planar_fan'):
                import WorkbenchPlanarCheck as planar
                planar.verify_evidence(folder,a)
            seg=a.get('segment')
            guards=[plate] if not seg or seg['axis'][2]>.999999 else None
            proof=qc.check_import(part,nx,op,body,guards,dest,seg)
            if guards is None and len(proof.get('guard_tags',[]))!=1:
                proof['passed']=False
            if any(b.Name=='XC_TEMP_DIRECTION_CHECK' for b in part.Bodies):
                raise ValueError('directional check fixture survived rollback')
            proof['original_codes']=a['gouge']['diagnostics']['codes']
            proof['original_clsf']=a.get('clsf_sha256')
            if proof['original_clsf'] and proof['original_clsf']!=proof.get('source_sha256'):proof['passed']=False;proof['identity_error']=True
            out['checks'][k]=proof
            flush()
        if set(objects)!={op.Name for op in oc}:raise ValueError('verification operation survived rollback')
        ops=[objects[k]for k in rec['operations']]
        cls=dest/'reopened.cls'
        setup.OutputClsf(ops,'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
        out['clsf']=qc.sha(cls)
        if out['clsf']!=qc.sha(folder/(rec['final_verification']+'.cls')) or out['clsf']!=rec[rec['final_verification']]['clsf_sha256']:
            raise ValueError('original CLSF changed on reopen or rollback')
        try:
            import WorkbenchSpindle
            WorkbenchSpindle.check(nx,setup,ops,rec,cls,dest)
        except Exception:
            (dest/'spindle_error.txt').write_text(traceback.format_exc(),'utf8')
            # Keep material checks independent of speed export, but never allow a changed source path.
            verify=dest/'after_spindle_error.cls'
            setup.OutputClsf(ops,'CLSF_STANDARD',str(verify),nx.CAM.CAMSetup.OutputUnits.Metric)
            if sha(verify)!=out['clsf']:raise ValueError('主轴核对后标准刀位与原始记录不一致')
        out['complete']=True
    except Exception:out['error']=traceback.format_exc()
    finally:
        part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        out['unchanged']=qc.sha(path)==digest
        flush()
    if not out['unchanged']:raise ValueError('NX recheck changed test PRT')
    return out

def _verified_entry(name,item):
    g=item.get('gouge',{})
    return bool(item.get('source')==name and item.get('passed') and item.get('matched') and
        g.get('completed') and g.get('native_status') in ('1','Checked') and
        g.get('gouges')==g.get('holder_collisions')==0 and g['diagnostics']['execution_observed']
        and not g['diagnostics']['codes'] and g['check_scope']['holder_requested'] and
        g['check_scope']['parametric_tool'] and item['part_tags'] and
        item.get('guard_tags') and not set(item['guard_tags']).intersection(item['part_tags']) and
        (not item.get('original_clsf') or item['original_clsf']==item['source_sha256']))

def verified(out):
    if (not out.get('complete') or not out.get('unchanged') or 'error' in out or
        set(out.get('checks',{}))!=set(out.get('expected',[]))):return False
    return all(_verified_entry(k,v)for k,v in out['checks'].items())

def diagnostic_thread_replay(folder,out):
    # Permission for additional diagnostic IPW in batch only. This never satisfies verified().
    try:
        if (not out.get('complete') or not out.get('unchanged') or 'error'in out or
            json.loads((folder/'request.json').read_bytes()).get('profile')!='whole_v1' or
            out['native_sha256']!=sha(folder/'stages.json') or out['sha256']!=sha(folder/'P4_TEST.prt')):return False
        rec=json.loads((folder/'stages.json').read_bytes())
        state=rec[rec['final_verification']]
        if (set(out['checks'])!=set(out['expected']) or set(out['expected'])!=set(rec['operations']) or
            state['motion']['unresolved'] or state['clsf_sha256']!=out['clsf']):return False
        conflicts=[]
        for name,v in out['checks'].items():
            if _verified_entry(name,v):continue
            g=v['gouge'];helix=state['motion']['operations'][name].get('helix')
            if not (helix and helix['nominal_helix_verified'] and v['source']==name and v['matched']
                and v['source_sha256']==v['original_clsf'] and v['part_tags'] and g['completed']
                and g['native_status'] in ('3','Gouged') and g['gouges']>0 and g['holder_collisions']==0
                and g['diagnostics']['execution_observed'] and not g['diagnostics']['codes']
                and g['check_scope']['holder_requested'] and g['check_scope']['parametric_tool']):return False
            conflicts.append(name)
        return bool(conflicts)
    except (OSError,KeyError,ValueError,TypeError,AttributeError):return False

def probe_delta(base, repeated, points):
    """Only compare the very same signed probes. Count additions and recoveries separately."""
    if not points or repeated['offset_mm']!=base['offset_mm'] or not base['offset_mm']>0:
        raise ValueError('复查测点或偏移量不一致')
    def index(scan):
        if set(scan['faces'])!=set(points) or scan['face_count']!=len(points):
            raise ValueError('复查面集合发生变化')
        if scan['sample_count']!=sum(len(v)for v in points.values()):
            raise ValueError('复查采样点数不一致')
        result={'stock':set(),'missing':set()}
        for tag,entry in scan['faces'].items():
            size=len(points[tag])
            if not size or entry['count']!=size:
                raise ValueError('空白面或采样点数不符')
            for key in result:
                for i in entry[key]:
                    if type(i)!=int or not 0<=i<size or (tag,i)in result[key]:
                        raise ValueError('重复或无效的采样下标')
                    result[key].add((tag,i))
        if any(len(ids)!=scan[key] for key,ids in result.items()):
            raise ValueError('复查差异总数与逐点索引不符')
        return result
    before,after=index(base),index(repeated)
    return {key:(len(after[key]-before[key]),len(before[key]-after[key])) for key in before}


def rim_scan(folder,stage,base,points):
    """Read both signed outputs. The finer pass may not replace the coarser pass."""
    import WorkbenchRecut as recut
    dest=folder/stage
    if (base['offset_mm']!=.18 or sha(dest/'final_ipw.json')!=base['mesh_sha256'] or
            json.loads((dest/'comparison.json').read_bytes())!=base):
        raise ValueError('预钻孔口原始网格、偏移或扫描记录变化')
    second=recut.fine(folder,stage,base)
    for scan in (base,second):
        if (scan['quality_pass'] is not False or type(scan['boundary_or_nonmanifold_edges'])!=int or
                scan['boundary_or_nonmanifold_edges']<0 or scan['triangles']!=base['triangles'] or
                scan['method']!=base['method']):
            raise ValueError('预钻孔口两档网格或采样方式不符')
        probe_delta(scan,scan,points)
    return second


def rim_note(base,second,points):
    diff=probe_delta(base,second,points)
    note='细档 %.2f mm，原始及复查残料 %d/%d 点、疑似缺料 %d/%d 点、异常边 %d/%d 条。'%(
        base['offset_mm'],base['stock'],second['stock'],base['missing'],second['missing'],
        base['boundary_or_nonmanifold_edges'],second['boundary_or_nonmanifold_edges'])
    if any(pair!=(0,0) for pair in diff.values()):
        note+='细档残料新增 %d 点、减少 %d 点，疑似缺料新增 %d 点、减少 %d 点。'%(*diff['stock'],*diff['missing'])
    return note


def repeat_material(nx, folder, path, receipt):
    """Repeat the entire saved sequence in a new open, retaining raw meshes and original probes."""
    import shutil
    import WorkbenchP4 as p4,WorkbenchMaterial as mat
    session=nx.Session.GetSession()
    if not session.IsBatch or session.Parts.Work is not None or not (verified(receipt) or diagnostic_thread_replay(folder,receipt)):
        raise ValueError('副本尚未完成重开和刀位一致性复查')
    recfile=folder/'stages.json'
    if sha(path)!=receipt['sha256'] or sha(recfile)!=receipt['native_sha256']:
        raise ValueError('重开后的零件或工序记录已变化')
    rec=json.loads(recfile.read_bytes())
    primary=rec[rec['final_verification']]
    if not primary.get('residual'):
        raise ValueError('首次材料去除未生成可复查的测点。'+str(primary.get('error') or primary.get('status',''))[:160])
    scan=primary['residual']
    if primary['clsf_sha256']!=receipt['clsf'] or primary['motion']['unresolved']:
        raise ValueError('原始刀位不一致或有未核实运动')
    samplefile=folder/'samples.json'
    samplehash=sha(samplefile)
    plan=json.loads((folder/'plan.json').read_bytes())
    if len(plan['analysis']['faces'])!=scan['face_count']:
        raise ValueError('零件与测点记录面数不符')
    out=folder/'review'/'sampling'
    out.mkdir()
    shutil.copyfile(samplefile,out/'samples.json')
    probes=json.loads((out/'samples.json').read_bytes())
    probe_delta(scan,scan,probes)
    import WorkbenchCsvPilot as pilot
    rear=not rec.get('planar_recut') and not rec['rows'] and pilot.rim_probes(plan)
    if rear:
        if rec['final_verification']!='original' or set(probes)!={str(face['tag']) for face in plan['analysis']['faces']}:
            raise ValueError('预钻孔口需要原始工序和全部成品面测点')
        fine_initial=rim_scan(folder,'original',scan,probes)
    p,ls=session.Parts.OpenBaseDisplay(str(path))
    ls.Dispose()
    try:
        if not session.IsCamSessionInitialized():session.CreateCamSession()
        setup=p.CAMSetup
        byname={op.Name:op for op in setup.CAMOperationCollection}
        if set(byname)!=set(rec['operations']) or len(byname)!=len(rec['operations']):
            raise ValueError('复查工序集合不一致')
        ops=[byname[k] for k in rec['operations']]
        if not all(mat.valid_path(op)for op in ops):raise ValueError('重开刀路无效')
        context=dict(part=p,setup=setup,bounds=plan['analysis']['bounds'],planar_probe=bool(rec.get('planar_recut') or rear),rim_probe=rear)
        # Keep the original tolerances and all samples. Only increase the raw
        # export budget for whole jobs whose conical walls use dense Z levels.
        req=folder/'request.json'
        context['large_conical_ipw']=bool(req.is_file() and json.loads(req.read_bytes()).get('profile')=='whole_v1'
            and any(v.get('kind') in ('tapered_through_bore','tapered_blind_bore')for v in rec['rows']))
        messages=[]
        sequence=[('uniform_after','加密采样'),('refine_after','模型细化复查')]
        if rec.get('planar_recut'):
            import WorkbenchRecut as recut
            sequence.extend((k,'原生细化 '+k.split('_')[1]) for k in recut.DENSE[1:])
        for stage,label in sequence:
            state=dict(rec)
            p4.verify(context,ops,nx,out,stage,state)
            result=state[stage]
            if result.get('error') or result.get('clsf_error') or result.get('status')!='MESH_GENERATED':
                raise ValueError(result.get('error') or result.get('clsf_error') or '材料去除复查未完成')
            native=json.loads((out/stage/'material.json').read_bytes())
            post=out/(stage+'_end.cls')
            setup.OutputClsf(ops,'CLSF_STANDARD',str(post),nx.CAM.CAMSetup.OutputUnits.Metric)
            if not (result['clsf_sha256']==receipt['clsf']==sha(post)==sha(out/(stage+'.cls'))
                    and sha(out/'samples.json')==samplehash==sha(samplefile)
                    and native['preferences']['restored'] and native['cache_reset']['paths_unchanged']
                    and native['checkpoint_removed'] and not result['motion']['unresolved']
                    and [v['name']for v in native['operations']]==rec['operations']):
                raise ValueError('材料去除后的刀位、工序、测点或 NX 设置不一致')
            alt=result['residual']
            delta=probe_delta(scan,alt,probes)
            messages.append('%s残料 %d 点、疑似缺料 %d 点、网格异常边 %d 条。'%(label,alt['stock'],alt['missing'],alt['boundary_or_nonmanifold_edges']))
            if rear:
                fine_repeat=rim_scan(out,stage,alt,probes)
                messages.append(rim_note(fine_initial,fine_repeat,probes))
                if (any(v['stock'] or v['missing'] or v['boundary_or_nonmanifold_edges']
                        for v in (scan,alt,fine_initial,fine_repeat))):
                    messages.append('孔口偏差未清，保留两档原始结果待核。')
            if rec.get('planar_recut') and stage!='uniform_after':
                if (not recut.exact_split(alt) or alt['missing'] or
                    any(pair!=(0,0)for pair in delta.values())):break
            if any(pair!=(0,0)for pair in delta.values()):
                messages.append('相对常规采样，残料新增 %d 点、减少 %d 点，疑似缺料新增 %d 点、减少 %d 点。保留差异待核验。'%(*delta['stock'],*delta['missing']))
            elif not rec.get('planar_recut') and not (scan['boundary_or_nonmanifold_edges'] or alt['boundary_or_nonmanifold_edges']):
                break
    finally:
        p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    if sha(path)!=receipt['sha256'] or sha(recfile)!=receipt['native_sha256']:
        raise ValueError('材料去除复查后文件不一致')
    return ''.join(messages)
