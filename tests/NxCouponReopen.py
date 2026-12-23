"""Read back saved CAM operation paths in a clean, non-writing NX session."""
from pathlib import Path
import json,hashlib,sys
import NXOpen as nx, NXOpen.CAM

def run():
    s=nx.Session.GetSession()
    if not s.IsBatch or s.Parts.Work:raise ValueError('Requires a fresh batch NX')
    root=Path(sys.argv[1])
    for d in sys.argv[2:]:
        folder=Path(d)
        q=json.loads((folder/'current.json').read_bytes())
        name=q['part_name']
        file=root/(name+'.prt')
        before=hashlib.sha256(file.read_bytes()).hexdigest()
        part,status=s.Parts.OpenBaseDisplay(str(file));status.Dispose()
        try:
            if not s.IsCamSessionInitialized():s.CreateCamSession()
            ops=list(part.CAMSetup.CAMOperationCollection)
            paths={t.Name:t.AskPathExists() for t in ops}
            good=bool(ops) and len(paths)==len(ops)==len(q['operations']) and set(paths)==set(q['operations']) and all(paths.values())
        finally:part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        if hashlib.sha256(file.read_bytes()).hexdigest()!=before:raise ValueError('File changed')
        data=dict(part=name,sha256=before,paths=paths,verified=good,scope='saved-path-existence',production_release=False)
        file.with_suffix('.reopen.json').write_text(json.dumps(data,ensure_ascii=False,indent=1),'utf8')
        if not good:raise ValueError('Path readback failed '+name)

if __name__=='__main__':run()
