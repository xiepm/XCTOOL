"""Fresh NX journal. Read saved fixed-axis CAM and regenerate IPW without resaving."""
import sys
import json
import hashlib
import traceback
from pathlib import Path


def reopen(root,prt,source,out):
    import NXOpen as nx, NXOpen.CAM, NXOpen.UF
    sys.path[:0]=[str(root/'src'),str(root/'dist'/'v0523'),str(root/'runtime'/'xc')]
    import WorkbenchP4 as p4, WorkbenchMaterial as mat, WorkbenchGouge as gg
    import WorkbenchRecut as rest, WorkbenchP4Recheck as qc
    from WorkbenchCurrent import source_entries
    from WorkbenchBracket import require
    session=nx.Session.GetSession()
    require(session.IsBatch and not session.Parts.Work,'独立 NX 会话必需')
    state=json.loads((source/'stages.json').read_bytes())
    previous=json.loads((source/'current.json').read_bytes())
    initial=qc.sha(prt)
    part,status=session.Parts.OpenBaseDisplay(str(prt));status.Dispose()
    report=dict(saved_sha256=initial,production_release=False,passed=False)
    try:
        if not session.IsCamSessionInitialized():session.CreateCamSession()
        setup=part.CAMSetup
        indexed={op.Name:op for op in setup.CAMOperationCollection}
        names=previous['operations']
        require(len(indexed)==len(names)==len(list(setup.CAMOperationCollection)) and set(indexed)==set(names),'工序数量或名称变化')
        ops=[indexed[n] for n in names]
        cam=nx.CAM.CAMSetup.View
        group=ops[0].GetParent(cam.ProgramOrder)
        report['order']=[m.Name for m in group.GetMembers()]
        report['valid_paths']=[op.Name for op in ops if mat.valid_path(op)]
        require(report['order']==names and report['valid_paths']==names,'工序顺序变化或刀路无效')
        design,=[k for k in part.Bodies if k.IsSolidBody and not k.IsBlanked]
        report['face_count']=len(design.GetFaces())
        report['checks']={}
        expected={e['name']:e for e in source_entries(state)}
        report['tools']={}
        report['import_groups']=[g.Name for g in setup.CAMGroupCollection if g.Name.startswith('SRC_') and g.Name.endswith('_IN')]
        require(not report['import_groups'],'有残留的临时程序组')
        for op in ops:
            item=expected[op.Name]
            tool=op.GetParent(cam.MachineTool)
            source_id=tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)
            require(source_id==item['tool'] and op.GetStringUserAttribute('XC_SOURCE',-1)=='XCTOOL fixed-axis CLSF',
                    '重开后刀库或刀轨来源变化')
            report['tools'][tool.Name]=source_id
            v=dict(name=op.Name,length=op.GetToolpathCuttingLength(),gouge=gg.checked_operation(setup,op,nx,holder=True,legacy_user_stock=False))
            report['checks'][op.Name]=v
            require(rest.valid(v) and abs(v['length']-item['length'])<.0001,'检查未通过 '+op.Name)
        ctx=dict(part=part,body=design,setup=setup,bounds=state['profile']['bounds'],
                 faces={q.Tag:q for q in design.GetFaces()},planar_probe=True)
        p4.verify(ctx,ops,nx,out,'reopened',state)
        pre=state[state['final_verification']]
        proof=state['reopened']
        report.update(verification=proof,clsf_equal=proof.get('clsf_sha256')==pre['clsf_sha256'],
                      ipw_equal=proof.get('mesh',{}).get('file_sha256')==pre['mesh']['file_sha256'])
        require(report['clsf_equal'] and report['ipw_equal'],'重开前后刀位或 IPW 不一致')
        require(proof.get('motion',{}).get('unresolved')==[],'重开运动检查未通过')
        for name in ('comparison','fine'):
            scan=json.loads((out/'reopened'/(name+'.json')).read_bytes())
            require(scan['mesh_sha256']==proof['mesh']['file_sha256'] and scan['face_count']==report['face_count']
                and all(f['count']>0 for f in scan['faces'].values())
                and not any(scan[k]for k in ('stock','missing','boundary_or_nonmanifold_edges')),'重开材料复查未通过')
        import WorkbenchPassages
        report['passages']=WorkbenchPassages.verify(out,'reopened',state)
        require(all(v['passed'] for v in report['passages']),'通孔出口存在残料')
        report['passed']=True
    except Exception:
        report['error']=traceback.format_exc()
    finally:
        part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        report['unchanged']=qc.sha(prt)==initial
        if not report['unchanged']:report['passed']=False
        (out/'reopen.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')


if __name__=='__main__':
    paths=list(map(Path,sys.argv[1:]))
    paths[-1].mkdir(exist_ok=False,parents=True)
    try:reopen(*paths)
    except Exception: (paths[-1]/'exception.txt').write_text(traceback.format_exc(),'utf8')

