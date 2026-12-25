"""Independent NX preview. Never undo a native feature search onto the live solid."""
from collections import Counter
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile


def signature(uf,body,part):
    import WorkbenchFaces as faces
    m=faces.measure(uf,body)
    tol=uf.Modeling.AskDistanceToleranceOfPart(part.Tag)
    if m['faults'] or not tol>0:raise ValueError('待预览实体或建模容差异常')
    return dict(faces=sorted(m['faces'].values()),edges=sorted(m['edges'].values()),
                bounds=m['bounds'],volume=m['volume'],area=m['area'],tol=max(.00001,min(.001,tol)))


def check(expected,actual):
    import math
    if (any(expected[k]!=actual[k] for k in ('faces','edges','tol')) or
        math.dist(expected['bounds'],actual['bounds'])>1.e-6 or
        not all(math.isclose(expected[k],actual[k],abs_tol=1.e-6,rel_tol=1.e-8) for k in ('volume','area'))):
        raise ValueError('预览副本与当前实体的拓扑、尺寸或容差不一致，已停止。请在自动编程中重新分析。')


def face_keys(uf,body):
    """Remap only unique unchanged faces, never reuse tags from the second session."""
    keys={}
    for face in body.GetFaces():
        t=int(face.Tag)
        typ,_,_,box,r,_,side=uf.Modeling.AskFaceData(t)
        values=[*box,r,len(face.GetEdges())]
        keys[t]=json.dumps([int(typ),int(side),*[round(x,7) or 0 for x in values]])
    return keys


def remap(result,keys):
    by_key={k:t for t,k in keys.items()}
    local=Counter(keys.values())
    other=result['keys']
    remote=Counter(other.values())
    rows=[]
    for line in result['lines']:
        token,_,label=line.partition('\t')
        ids=[]
        if token.startswith('faces:') and local==remote:
            items=[other[t] for t in token[6:].split(',')]
            if all(local[k]==1 for k in items):ids=[str(by_key[k]) for k in items]
        rows.append(('faces:'+','.join(ids) if ids else '')+'\t'+label)
    return rows


def preview(part,nx):
    import NXOpen.UF
    import WorkbenchFaces as faces
    from WorkbenchPaths import DATA,XC,nx_base
    runner=nx_base()/'NXBIN/run_journal.exe'
    if not runner.is_file():raise ValueError('找不到 NX 批处理程序，无法隔离预览')
    body,_=faces.target(part,nx)
    uf=nx.UF.UFSession.GetUFSession()
    original=signature(uf,body,part)
    DATA.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(prefix='geometry_',dir=DATA) as temp:
        folder=Path(temp)
        uf.Ps.ExportData([body.Tag],str(folder/'body.x_t'))
        (folder/'source.json').write_text(json.dumps(original),'utf8')
        dirs=folder/'journal_dirs.dat'
        dirs.write_text(XC.as_posix()+'\n','ascii')
        env={**os.environ,'UGII_CUSTOM_DIRECTORY_FILE':str(dirs)}
        for k in ('UGII_USER_DIR','PYTHONHOME','PYTHONPATH'):env.pop(k,None)
        try:
            rc=subprocess.run([str(runner),str(Path(__file__).resolve()),'-args',str(folder)],
                cwd=folder,env=env,timeout=420,creationflags=0x08000000,
                stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT).returncode
        except subprocess.TimeoutExpired as exc:raise ValueError('隔离识别超时，原件未更改') from exc
        path=folder/'preview.json'
        if not path.is_file():raise ValueError('NX 未完成隔离预览，请检查批处理许可。也可直接用自动编程分析当前工程。')
        result=json.loads(path.read_bytes())
        if rc or result.get('error'):raise ValueError('隔离预览失败 · '+result.get('error',str(rc)))
        current,_=faces.target(part,nx)
        if current.Tag!=body.Tag:raise ValueError('预览期间实体已变化')
        check(original,signature(uf,current,part))
        return remap(result,face_keys(uf,current) if result['keys'] else {})


def worker(folder):
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from WorkbenchPaths import XC
    sys.path.insert(0,str(XC))
    import NXOpen as nx,NXOpen.UF,NXOpen.CAM,NXOpen.Layer
    import WorkbenchLive as live,WorkbenchQuick as quick,WorkbenchFaces as faces
    s=nx.Session.GetSession()
    if not s.IsBatch or s.Parts.Work:raise ValueError('预览要求独立 NX 会话')
    part=s.Parts.NewDisplay(str(folder/'review.prt'),nx.Part.Units.Millimeters)
    uf=nx.UF.UFSession.GetUFSession()
    tags=uf.Ps.ImportData(str(folder/'body.x_t'))
    body,=[b for b in part.Bodies if b.Tag in tags and b.IsSolidBody]
    check(json.loads((folder/'source.json').read_bytes()),signature(uf,body,part))
    quick.start(part,nx,live)
    body,_,proof=faces.prepare_geometry(part,nx,preview=True)
    lines=live._recognition(part,proof)
    return dict(lines=lines,keys={} if proof['changed'] else face_keys(uf,body))


if __name__=='__main__':
    dest=Path(sys.argv[1]).resolve()
    try:result=worker(dest)
    except Exception as exc:result=dict(error=str(exc) or type(exc).__name__)
    (dest/'preview.json').write_text(json.dumps(result),'utf8')
