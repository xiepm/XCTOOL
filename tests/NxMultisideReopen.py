"""Reopen an isolated PRT, remove the paths in memory and regenerate from NX parameters.

Run in a fresh NX batch session. Never resave the input or emit machine code.
"""
import json
from pathlib import Path
import sys
import traceback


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
    src=state[state['final_verification']]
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
        indexed={o.Name:o for o in all_ops}
        require(set(indexed)==set(names) and len(names)==len(all_ops),'工序清单不符')
        ops=[indexed[n] for n in names]
        order=report['order']=[o.Name for o in ops[0].GetParent(programs).GetMembers()]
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
            row=report['checks'][op.Name]=dict(tool=uid,length=op.GetToolpathCuttingLength())
            require(material.valid_path(op) and uid==ev['tool'] and not uid.startswith('virtual:')
                    and abs(row['length']-ev['length'])<.0001,op.Name+' 原刀路或刀库变化')
            builder=setup.CAMOperationCollection.CreateBuilder(op)
            try:
                row['builder']=type(builder).__name__
                require(row['builder']==op.GetStringUserAttribute('XC_PARAMETRIC_BUILDER',-1)
                        ==ev['native_builder'],op.Name+' 构建器绑定变化')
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
        print('stale',len(stale),flush=True)
        if stale:
            mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'isolated IPW reset')
            for o in stale:s.UpdateManager.AddToDeleteList(o)
            require(s.UpdateManager.DoUpdate(mark)==0,'update error')
        s.CAMSession.PathDisplay.SetIpwResolution(nx.CAM.PathDisplay.IpwResolutionType.Fine)
        _,preferences=material._runtime()
        with preferences(dict(execution=dict(numerical_profile=material.PROFILE))):
            setup.Delete3dWorkpieces(ops)
            setup.DeleteToolPath(ops)
            report['deleted']=[o.Name for o in ops if not o.AskPathExists()]
            require(report['deleted']==names,'清除原路径失败')
            setup.GenerateToolPath(ops)
            for op in ops:
                row=report['checks'][op.Name]
                row.update(name=op.Name,regenerated_length=op.GetToolpathCuttingLength(),valid=material.valid_path(op))
                require(row['valid'],op.Name+' 重算失败')
                row['gouge']=gouge.checked_operation(setup,op,nx,holder=True,legacy_user_stock=False)
                row['verified']=rest.valid(dict(row,length=row['regenerated_length']))
                flush()
        ctx=dict(part=part,body=body,setup=setup,bounds=plan['analysis']['bounds'],
                 faces={f.Tag:f for f in body.GetFaces()},planar_probe=True)
        p4.verify(ctx,ops,nx,out,'cleanup',state)
        proof=report['regenerated']=state['cleanup']
        report.update(clsf_equal=proof.get('clsf_sha256')==src['clsf_sha256'],
                      ipw_equal=proof.get('mesh',{}).get('file_sha256')==src['mesh']['file_sha256'])
        flush()
        require(all(e['verified'] for e in report['checks'].values()),'重算后过切或干涉诊断')
        require(not proof.get('motion',{}).get('unresolved',['missing']),'重算刀位检查未通过')
        for scan in regions.scans(out,state,'cleanup',ctx):
            require(not any(scan[k]for k in ('stock','missing','boundary_or_nonmanifold_edges')),'重算材料复核失败')
        if state.get('passages'):
            report['passages']=passages.verify(out,'cleanup',state)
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
