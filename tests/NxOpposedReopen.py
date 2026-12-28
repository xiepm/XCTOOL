"""Reopen an isolated PRT, remove the paths in memory and regenerate from NX parameters.

Run in a fresh NX batch session. Never resave the input or emit machine code.
"""
import hashlib
import json
from pathlib import Path
import sys
import traceback


def check_saved_names(info,all_ops,programs,reference,export_named,normalize,report):
    """Check the persisted display names and identity *before* changing the in-memory copy."""
    names=info['operations']
    observed=[o.Name for o in all_ops]
    review=report['label_review']=dict(saved_names=observed,ids={},verified=False,
                                       normalized_in_memory=[],named_clsf_present=reference.exists())
    if len(set(names))!=len(names) or len(set(observed))!=len(names) or len(observed)!=len(names):
        raise ValueError('重开工序数量或名称唯一性不符')
    if 'labels' not in info:
        # Old batches have no display-name map and no labelled CLSF. Never infer
        # the association from the order in which NX enumerates its operations.
        if reference.exists() or set(observed)!=set(names):
            raise ValueError('缺少双语工序映射或原始工序名变化')
        review.update(mode='legacy_logical',legacy_names_match=True)
        return
    labels=report['labels']=info['labels']
    review['mode']='bilingual'
    if (not isinstance(labels,dict) or set(labels)!=set(names) or
            not all(isinstance(v,str) and v.strip() for v in labels.values()) or
            set(labels.values())!=set(observed)):
        raise ValueError('双语工序映射缺失、重复或与重开工程不符')
    by_display={o.Name:o for o in all_ops}
    ops=[by_display[labels[n]] for n in names]
    for key,op in zip(names,ops):
        review['checking']=key
        identity=op.GetStringUserAttribute('XC_PROCESS_ID',-1)
        review['ids'][key]=identity
        if identity!=key:raise ValueError(key+' 的 XC_PROCESS_ID 与逻辑工序不符')
    review.pop('checking',None)
    prog=ops[0].GetParent(programs).GetParent()
    actual=review['saved_order']=[o.Name for g in prog.GetMembers() for o in g.GetMembers()]
    if actual!=[labels[n] for n in names]:
        raise ValueError('重开双语程序顺序变化')
    if reference.exists():
        expected=reference.read_bytes()
        if not expected:raise ValueError('双语刀位基准为空')
        review['source_sha256']=hashlib.sha256(expected).hexdigest()
        actual=export_named(ops).read_bytes()
        review['reopened_sha256']=hashlib.sha256(actual).hexdigest()
        review['named_clsf_equal']=actual==expected
        if not review['named_clsf_equal']:raise ValueError('重开后双语刀位原始字节变化')
    review['verified']=True
    # The remaining regeneration checks operate on the original logical IDs.
    # The caller opens a fresh batch part, closes without saving and rehashes it.
    for key,op in zip(names,ops):
        normalize(op,key)
        if op.Name!=key or op.GetStringUserAttribute('XC_PROCESS_ID',-1)!=key:
            raise ValueError(key+' 内存工序名还原或标识回读失败')
        review['normalized_in_memory'].append(key)


def verify(root,prt,batch,out):
    sys.path[:0]=[str(root/k) for k in ('src','dist/v0523','runtime/xc')]
    import NXOpen as nx, NXOpen.UF, NXOpen.Layer, NXOpen.CAM
    import WorkbenchRegions as regions
    import WorkbenchCurrent as wc
    import WorkbenchMaterial as material
    import WorkbenchP4 as p4
    import WorkbenchRecut as rest
    import WorkbenchPassages as passages
    from WorkbenchP4Recheck import sha
    from WorkbenchCurrent import require
    from WorkbenchCsvFrame import verify_reopen
    import WorkbenchGouge as gouge
    report=dict(passed=False,production_release=False,scope='NX parameter regeneration')
    def flush():
        (out/'regenerated.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    s=nx.Session.GetSession()
    require(s.IsBatch and not s.Parts.Work,'RUN_IN_EMPTY_NX_BATCH_ONLY')
    state=json.loads((batch/'stages.json').read_bytes())
    info=json.loads((batch/'current.json').read_bytes())
    plan=json.loads((batch/'plan.json').read_bytes())
    trials={}
    if state.get('preflight_sha256'):
        pre=batch/'preflight.json'
        require(sha(pre)==state['preflight_sha256']==info['preflight_sha256'] and
                sha(batch/'preflight_comparison.json')==info['comparison_sha256'],'预检或工艺对比已变化')
        trials={v['record']['name']:v['record'] for v in json.loads(pre.read_bytes())['items'] if v.get('micro_trial')}
    src=state[state['final_verification']]
    require(state.get('multiside',{}).get('strategy')=='opposed','Expected an opposed-face run')
    digest=report['saved_sha256']=sha(prt)
    names=info['operations']
    entries={v['name']:v for v in wc.source_entries(state)}
    report.update(source_sha256=sha(batch/'stages.json'),operations=names,checks={})
    require(('multiside' in state or 'regions' in state) and names and set(names)==set(entries) and names==state['operations'],
            '批次绑定不符')
    part,ls=s.Parts.OpenBaseDisplay(str(prt))
    ls.Dispose()
    try:
        if not s.IsCamSessionInitialized():s.CreateCamSession()
        setup=part.CAMSetup
        programs=nx.CAM.CAMSetup.View.ProgramOrder
        machines=nx.CAM.CAMSetup.View.MachineTool
        all_ops=list(setup.CAMOperationCollection)
        import WorkbenchStations as stations
        if 'stations' in info:
            require(info['stations'],'装夹映射为空')
            stations.confirm(part,nx,all_ops,info)
            report['saved_stations']=[g['label'] for g in info['stations']]
        def export_named(ordered):
            target=out/'reopened_named.cls'
            require(not target.exists(),'双语刀位复核输出已存在')
            setup.OutputClsf(ordered,'CLSF_STANDARD',str(target),nx.CAM.CAMSetup.OutputUnits.Metric)
            return target
        def normalize(op,logical):
            nx.UF.UFSession.GetUFSession().Obj.SetName(op.Tag,logical)
        check_saved_names(info,all_ops,programs,batch/'named.cls',export_named,normalize,report)
        flush()
        indexed={o.Name:o for o in all_ops}
        require(set(indexed)==set(names) and len(names)==len(all_ops),'工序清单不符')
        ops=[indexed[n] for n in names]
        prog=ops[0].GetParent(programs).GetParent()
        report['stations']=[stations.identity(g) for g in prog.GetMembers()]
        require(report['stations']==['OP10_FRONT','OP20_BACK'],'装夹组变化')
        order=report['order']=[o.Name for g in prog.GetMembers() for o in g.GetMembers()]
        report['frames']={op.Name:op.GetParent(nx.CAM.CAMSetup.View.Geometry).Name for op in ops}
        flush()
        require(order==names,'程序顺序变化')
        body,=[k for k in part.Bodies if k.IsSolidBody and not k.IsBlanked]
        require(len(body.GetFaces())==len(plan['analysis']['faces']),'面数变化')
        def export(label):
            cls=out/(label+'.cls')
            setup.OutputClsf(ops,'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
            return sha(cls)
        report['reopened_clsf']=export('reopened')
        require(report['reopened_clsf']==src['clsf_sha256'],'重开刀位变化')
        for op in ops:
            ev=entries[op.Name]
            tool=op.GetParent(machines)
            uid=tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)
            if uid.startswith('catalog:'):
                import WorkbenchCatalogCutters as catalog
                spec=next(item['catalog']for item in state['tools'] if item['source_id']==uid)
                catalog.verify(tool,spec)
            row=report['checks'][op.Name]=dict(tool=uid,length=op.GetToolpathCuttingLength())
            require(material.valid_path(op) and uid==ev['tool'] and not uid.startswith('virtual:')
                    and abs(row['length']-ev['length'])<.0001,op.Name+' 原刀路或刀库变化')
            builder=setup.CAMOperationCollection.CreateBuilder(op)
            try:
                row['builder']=type(builder).__name__
                require(row['builder']==op.GetStringUserAttribute('XC_PARAMETRIC_BUILDER',-1)
                        ==ev['native_builder'],op.Name+' 构建器绑定变化')
                import complex_cam as cc
                if op.Name in trials:
                    import WorkbenchMicroTrial as micro
                    r=trials[op.Name]
                    require(uid==r['tool_id'],'微刀与预检不符')
                    cfg=dict(spindle_rpm=r['rpm'],cut_feed=r['feed'],approach_feed=r['approach_feed'],
                             retract_feed=r['retract_feed'],depth_per_cut=r['stepdown'],stepover=r['stepover'])
                    micro.verify(builder,nx.CAM,cc,cfg,'rough' if r['subtype']=='CAVITY_MILL' else 'steep_finish')
                    row['micro_verified']=True
                if op.Name.startswith('REST_FLAT_') or ev.get('ramp_degrees'):
                    require(builder.DepthPerRevolution==nx.CAM.CylinderMillingBuilder.DepthPerRevolutionTypes.RampAngle
                            and abs(builder.RampAngle.Value-1.)<1.e-6,op.Name+' 螺旋切入角变化')
                if ev.get('prebore_mm') is not None:
                    require(builder.CutPattern==nx.CAM.CylinderMillingBuilder.CutPatternTypes.Spiral
                            and abs(builder.StartDiameter.Value-ev['prebore_mm'])<1.e-6
                            and str(builder.BlankDiameter)==ev['blank_mode']
                            and (builder.BlankDiameter==nx.CAM.CylinderMillingBuilder.BlankDiameterTypes.Diameter
                                 or (ev['blank_mode']=='2' and abs(builder.HelixDiameter.Value-ev['prebore_mm'])<1.e-6))
                            and builder.CollisionCheck and builder.NonCuttingBuilder.CollisionCheck,
                            op.Name+' 台肩预孔直径、碰撞检查或分层铣模式改变')
                if op.Name=='FINISH_BACK' and state['multiside'].get('open_back'):
                    require(builder.CutPattern.CutPattern==nx.CAM.CutPatternBuilder.Types.FollowPart,
                            '反面沿零件轮廓精修未保留')
                if op.Name=='REST_BEVEL':
                    params=nx.UF.UFSession.GetUFSession().Param
                    require(params.AskIntValue(op.Tag,350)==3 and abs(params.AskDoubleValue(op.Tag,384)-.75)<1.e-6,
                            '倒角层间连接模式或斜坡角已变更')
                    cc._core._length_readback(builder.NonCuttingBuilder.EngageOpenAreaBuilder,'MinClearanceBuilder',1.,nx.CAM,True)
                if op.Name in ('SRC_FRONT','FINISH_FRONT','REST_LANDS','REST_MARK','REST_SHARP','SRC_BACK','FINISH_BACK'):
                    e=builder.NonCuttingBuilder.EngageClosedAreaBuilder
                    require(e.HeightFrom==nx.CAM.NcmPlanarEngRetBuilder.MeasureHeightFrom.PreviousLevel,'进刀参考层变化')
                    require(abs(e.HelicalRampAngleBuilder.Value-1.)<1.e-6,'封闭区螺旋进刀角变化')
                    require(builder.CutParameters.CutOrder==nx.CAM.CutParametersCutOrderTypes.DepthFirst,'切削次序变化')
                    dia=next(t for t in state['tools'] if t['source_id']==uid)['parameters']['TlDiameterBuilder']
                    cc._core._length_readback(e,'HeightBuilder',min(.45,dia*.13),nx.CAM,True)
                    for value in (builder.CutParameters.WallStock.Value,builder.CutParameters.FloorStock.Value):
                        require(abs(value-ev.get('rough_allowance_mm',0.))<1.e-6,op.Name+' 余量变化')
                    if ev.get('simulation_only'):
                        rates=ev['simulation_only']
                        for k,field in [('cut_feed','FeedCutBuilder'),('spindle_rpm','SpindleRpmBuilder'),('approach_feed','FeedEngageBuilder')]:
                            require(abs(getattr(builder.FeedsBuilder,field).Value-rates[k])<1.e-6,op.Name+' 转速进给变化')
                if op.Name in ('REST_LANDS','REST_MARK','REST_SHARP','SRC_BACK','FINISH_FRONT','FINISH_BACK'):
                    require(str(builder.CutParameters.IpwType)=='2' and builder.CutParameters.CheckIpwCollisions,op.Name+' IPW绑定变化')
                if op.Name in ('SRC_FRONT','REST_LANDS','REST_BEVEL','REST_CORNER','REST_MARK','REST_SHARP','SRC_BACK','FINISH_FRONT','FINISH_BACK'):
                    n=builder.NonCuttingBuilder
                    require(n.CollisionCheck and n.InitialType==nx.CAM.NcmPlanarBuilder.InitialTypes.Clearance and n.FinalType==nx.CAM.NcmPlanarBuilder.FinalTypes.Clearance and n.TransferBetweenRegionsBuilder.Type==nx.CAM.NcmTransfer.TransferTypes.LowestSafeZ,op.Name+' 连接设置变化')
                if ev.get('derived_from'):
                    require(op.GetStringUserAttribute('XC_FINISH_PARENT',-1)==ev['derived_from'] and
                            abs(builder.CutParameters.WallStock.Value)<1.e-7 and
                            abs(builder.CutParameters.FloorStock.Value)<1.e-7 and
                            abs(builder.ZDepthOffset.Value-ev['actual']['bottom_offset'])<1.e-7,op.Name+' 精修留量')
            finally:builder.Destroy()
            if 'source' in ev:
                row['template_verified']=verify_reopen(op,tool,nx,plan,ev)
                require(row['template_verified'],op.Name+' 原表绑定变化')
        flush()
        stale=[o for o in part.FacetedBodies if o.Name in ('XCWB_FINAL_IPW_original','XCWB_FINAL_IPW_cleanup')]
        if stale:
            mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'isolated IPW reset')
            for o in stale:s.UpdateManager.AddToDeleteList(o)
            require(s.UpdateManager.DoUpdate(mark)==0,'update error')
        import copy
        _,preferences=material._runtime()
        setup.Delete3dWorkpieces(ops)
        setup.DeleteToolPath(ops)
        report['deleted']=[o.Name for o in ops if not o.AskPathExists()]
        require(report['deleted']==names,'清除原路径失败')
        for op in ops:
            setup.GenerateToolPath([op])
            row=report['checks'][op.Name]
            row.update(name=op.Name,regenerated_length=op.GetToolpathCuttingLength(),valid=material.valid_path(op))
            require(row['valid'],op.Name+' 重算失败')
            row['gouge']=gouge.checked_operation(setup,op,nx,holder=True,legacy_user_stock=False)
            row['verified']=rest.valid(dict(row,length=row['regenerated_length']))
            if op.Name=='SRC_FRONT':
                # Recreate the intermediate stock used to drive each subsequent
                # rest pass. Never reuse a faceted body or saved 3D workpiece.
                profile=copy.deepcopy(material.PROFILE)
                profile['ipw'].update(needle_count=2400,chordal_tolerance_mm=.0008,model_refinement=False)
                with preferences(dict(execution=dict(numerical_profile=profile))):
                    setup.Delete3dWorkpieces([op])
                    op.GenerateIpw(True,True)
            flush()
        report['regenerated_sha256']=export('regenerated')
        report['clsf_equal']=report['regenerated_sha256']==src['clsf_sha256']
        report['regenerated_ok']=all(v['verified'] for v in report['checks'].values())
        flush()
        # Remap using surface type and containment of interior witnesses, never persisted tags alone.
        orig=json.loads((batch/'samples.json').read_bytes())
        uf=nx.UF.UFSession.GetUFSession().Modeling
        pool={int(f.Tag):uf.AskFaceData(f.Tag)for f in body.GetFaces()}
        mapped={};new_samples={}
        for f in plan['analysis']['faces']:
            key=str(f['tag'])
            witnesses=orig[key]
            require(witnesses,'测点为空')
            test=[witnesses[0],witnesses[len(witnesses)//2],witnesses[-1]]
            candidates=[]
            for k,data in pool.items():
                if f['uf_type']!=data[0]:continue
                if not all(all(data[3][i]-.0002<=q[i]<=data[3][i+3]+.0002 for i in range(3))for q in test):continue
                if not all(uf.AskPointContainment(q[:3],k)==1 for q in test):continue
                candidates.append(k)
            require(len(candidates)==1,'面测点映射不唯一 '+str((key,candidates)))
            target,=candidates
            require(str(target) not in new_samples,'面重复使用')
            mapped[key]=int(target);new_samples[str(target)]=witnesses
        report['face_mapping']=mapped
        flush()
        (out/'samples.json').write_text(json.dumps(new_samples),'utf8')
        ctx=dict(part=part,body=body,setup=setup,bounds=plan['analysis']['bounds'],
                 faces={f.Tag:f for f in body.GetFaces()},planar_probe=True)
        p4.verify(ctx,ops,nx,out,'cleanup',state)
        proof=report['regenerated']=state['cleanup']
        report.update(clsf_equal=proof.get('clsf_sha256')==src['clsf_sha256'],
                      ipw_equal=proof.get('mesh',{}).get('file_sha256')==src['mesh']['file_sha256'])
        flush()
        require(all(e['verified'] for e in report['checks'].values()),'重算后过切或干涉诊断')
        require(not proof.get('motion',{}).get('unresolved',['missing']),'重算刀位检查未通过')
        if state.get('passages'):
            report['passages']=passages.verify(out,'cleanup',state)
        report['dual']=[{k:x[k]for k in ('stock','missing','boundary_or_nonmanifold_edges')} for x in (proof['residual'],json.loads((out/'cleanup/fine.json').read_bytes()))]
        flush()
        import WorkbenchProbeReview as verify_edges
        original_edge=state['multiside'].get('edge_review',{})
        ctx['info']={mapped[str(i['tag'])]:i for i in plan['analysis']['faces']}
        ctx['target_edges']=plan['analysis']['edges']
        both=regions.scans(out,state,'cleanup',ctx)
        derived,measurement=verify_edges.review(ctx,nx,out,'cleanup',both,[mapped[str(k)]for k in state['multiside'].get('oblique_review',[])])
        report['edge_review']=measurement
        flush()
        require(verify_edges.validated(out,'cleanup',measurement,both),'重算边界复核失败')
        require(measurement['raw']==original_edge['raw'] and measurement['unresolved']==original_edge['unresolved'],'重算材料计数变化')
        require(info['fixed_axis']['simulation_clear'] and info['fixed_axis']['edge_validated'],'初次检查未通过')
        for scan in derived:
            require(not any(scan[k]for k in ('stock','missing','boundary_or_nonmanifold_edges')),'重算材料复核失败')
        if state.get('passages'):
            require(all(h['passed']for h in report['passages']),'重算后通孔未贯通')
        require(report['clsf_equal'] and report['ipw_equal'],'重算后刀位或 IPW 有变化')
        require(not info['warnings'] and not info['held'] and not info['pending'] and info['unresolved']==[]
                and info['replay']['passed']==names and not info['replay']['transient'],'生成时仍有未处理项')
        report['passed']=True
    except Exception:
        report['error']=traceback.format_exc()
    finally:
        part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        report['unchanged']=sha(prt)==digest
        if not report['unchanged']:report['passed']=False
        flush()


if __name__=='__main__':
    paths=list(map(Path,sys.argv[1:]))
    paths[-1].mkdir(exist_ok=False,parents=True)
    try:verify(*paths)
    except Exception:(paths[-1]/'exception.txt').write_text(traceback.format_exc(),'utf8')
