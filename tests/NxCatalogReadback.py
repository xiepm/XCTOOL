"""Build and read back catalog entries one at a time, with undo between tools."""
import NXOpen as nx,NXOpen.CAM,NXOpen.Layer,NXOpen.UF
from pathlib import Path
import traceback,sys,json,hashlib

def run():
    root,source,out=map(Path,sys.argv[1:4])
    out.mkdir(exist_ok=True)
    sys.path[:0]=[str(root/'src'),str(root/'dist/v0523'),str(root/'runtime/xc')]
    import WorkbenchQuick as quick,WorkbenchLive as live,WorkbenchXctool as xc
    import WorkbenchCsvTools as ct,WorkbenchToolAudit as audit,WorkbenchCsvCycles as cycles
    import xc_part_process_config as cfg
    s=nx.Session.GetSession()
    if not s.IsBatch or s.Parts.Work:raise ValueError('requires clean NX')
    live.DATA=out/'settings'
    p,l=s.Parts.OpenBaseDisplay(str(source));l.Dispose()
    quick.start(p,nx,live)
    holder=cycles.holder()
    refs={t['sha256']:t for t in xc.choices(cfg,'tool_library')}
    for digest,ref in refs.items():
        lib=ct.Library(ref)
        for rec in lib.data['records']:
            i=rec['index']
            key='%s:%d:%d'%(digest,i,rec['offset'])
            path=out/('%s-%04d.json'%(digest,i))
            if path.exists():continue
            event=dict(id=key,library=ref['name'],name=rec['name']['value'],status='error')
            mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC catalog audit')
            try:
                row=lib.read_source(key)
                if row['reasons']:event.update(status='held',reasons=row['reasons'])
                else:
                    plan=audit.assembly_plan(row,holder)
                    result=audit.make(p,nx,row,'XC_%04d'%i,plan)
                    event.update(status='readback',result=result)
            except Exception:event['error']=traceback.format_exc()
            finally:
                s.UndoToMark(mark,None)
                s.DeleteUndoMark(mark,None)
            path.write_text(json.dumps(event,ensure_ascii=False,allow_nan=False),'utf8')
    p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
if __name__=='__main__':run()
