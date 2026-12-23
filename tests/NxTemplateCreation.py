"""NX 2412 batch journal. Verify operation creation only in an unsaved scratch copy."""
import sys
import csv
import json
import hashlib
import shutil
from pathlib import Path
import NXOpen as nx
import NXOpen.CAM
import NXOpen.UF

def verify(root,folder):
    sys.path[:0]=[str(root/'dist/v0523'),str(root/'src'),str(root/'runtime/xc')]
    import WorkbenchMatch as match
    import WorkbenchCsv as cv
    import xc_part_process_config as cfg
    s=nx.Session.GetSession()
    if not s.IsBatch or s.Parts.Work:raise ValueError('Requires a clean run_journal process')
    folder.mkdir(exist_ok=False)
    source=root/'examples/XC067_REAR.prt'
    before=hashlib.sha256(source.read_bytes()).hexdigest()
    target=folder/'TYPE_TEST.prt'
    shutil.copyfile(source,target)
    db=cv.native_map()
    registry=json.loads((root/'runtime/xc/reports/xc534_native_templates.json').read_bytes())
    tables,inventory=match.catalog(cfg,{})
    if inventory['skipped'] or len(tables)!=40 or inventory['rows']!=5273:raise ValueError('Template inventory differs')
    p,status=s.Parts.OpenBaseDisplay(str(target))
    status.Dispose()
    if not s.IsCamSessionInitialized():s.CreateCamSession()
    cs=s.CAMSession
    setup=p.CAMSetup
    oc=setup.CAMOperationCollection
    if list(oc):raise ValueError('Expected an empty part')
    for name,entry in registry.items():
        path=root/'runtime/xc'/entry['source']
        if cv.digest(path.read_bytes())!=entry['sha256']:raise ValueError('Template changed')
        if name not in cs.GetTemplateTypes():cs.AddTemplateType(str(path))
    registered={k:set(cs.GetTemplateSubtypes(k,nx.CAM.CAMSession.ObjectSubtype.Operation))for k in registry}
    count=passed=0
    with (folder/'operations.csv').open('w',newline='',encoding='utf-8-sig') as file:
        out=csv.writer(file)
        out.writerow(['类别','工艺表','来源','表SHA256','行','行SHA256','工序','刀名','原模板','原子类型','NX模板','NX子类型','构造器','结果'])
        for meta,table in tables.values():
            rows=cv.validate_rows(meta,table,match.checked(meta))
            mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC validation')
            try:
                parents=[setup.GetRoot(getattr(nx.CAM.CAMSetup.View,k))for k in ('ProgramOrder','MachineMethod','MachineTool','Geometry')]
                for line,row in rows.items():
                    count+=1
                    f=row['fields']
                    k,sub=cv.native_key(row)
                    expected=db[k,sub]['builder']
                    try:
                        if sub not in registered[k] or db[k,sub]['sha256']!=registry[k]['sha256']:raise ValueError('Not registered')
                        op=oc.Create(*parents,k,sub,nx.CAM.OperationCollection.UseDefaultName.FalseValue,'XCROW_%05d'%count)
                        factory='Create'+expected.replace('ZLevel','Zlevel').replace('25D','25d')
                        b=getattr(oc,factory)(op)
                        try:
                            if type(b).__name__!=expected or op.Name!='XCROW_%05d'%count:raise ValueError('Readback mismatch')
                        finally:b.Destroy()
                        result='PASS'
                        passed+=1
                    except Exception as exc:result='ERROR '+str(exc)[:180]
                    out.writerow([meta['role'],meta['name'],meta['origin'],meta['sha256'],line,row['source']['row_sha256'],
                                   f['name'],f['tool_name'],f['template'],f['subtype'],k,sub,expected,result])
                file.flush()
            finally:
                s.UndoToMark(mark,None)
                s.DeleteUndoMark(mark,None)
            if list(oc):raise ValueError('Rollback did not restore empty setup')
    p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    if cv.digest(source.read_bytes())!=before:raise ValueError('Source changed')
    if passed!=count or count!=inventory['rows']:raise ValueError('Operation creation failures')
    (folder/'complete.txt').write_text(f'NX builders verified {passed}/{count}. No geometry or toolpaths generated.',encoding='utf8')

if __name__=='__main__':
    verify(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
