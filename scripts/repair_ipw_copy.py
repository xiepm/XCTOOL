"""Repair small local IPW edge defects in a diagnostic derivative. No CAM release."""
from pathlib import Path
import sys,csv,os,argparse
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'src'))
if 'LOCALAPPDATA' in os.environ:
    sys.path.append(str(Path(os.environ['LOCALAPPDATA'])/'XCtoolWorkbench/verification/deps'))
import WorkbenchMeshRepair as local
from WorkbenchThreadMesh import export_ply
from WorkbenchP4Probe import native_vertices,inspect_vertices
from WorkbenchThreadTrial import sha,obj

def rebuild(source,samples,target):
    ipw=source/'final_ipw.json'
    controls=[obj(source/(name+'.json')) for name in ('comparison','fine')]
    digest=sha(ipw)
    if any(r['mesh_sha256']!=digest or r['boundary_or_nonmanifold_edges']<=0 for r in controls):
        raise ValueError('unaligned mesh controls')
    if ipw.stat().st_size>1_100_000_000:raise ValueError('mesh outside tested memory budget')
    target.mkdir(parents=True,exist_ok=False)
    raw=native_vertices(ipw).reshape(-1,3,3)
    mesh,edits=local.repair(raw)
    out=target/'diagnostic.ply'
    export_ply(mesh,out)
    log=[]
    for control in controls:
        test=inspect_vertices(mesh.reshape(-1,3),obj(samples),control['offset_mm'],sha(out),
                              method='offline derivative with local patches, NOT native acceptance')
        if (test['boundary_or_nonmanifold_edges']!=0 or test['faces']!=control['faces'] or
                test['sample_count']!=control['sample_count']):
            raise ValueError('sample differences or topology defects remain')
        log.append(f"offset {test['offset_mm']} mm, {test['sample_count']} probes unchanged, "
                   f"stock {test['stock']}, missing {test['missing']}, edges 0")
    if sha(ipw)!=digest:raise ValueError('source changed')
    with (target/'changes.csv').open('x',encoding='utf-8-sig',newline='')as f:
        writer=csv.writer(f)
        writer.writerow(['operation','first','second','span_or_displacement_mm'])
        writer.writerows(edits)
    (target/'review.txt').write_text('Diagnostic copy only. No CAM release.\n'+
        f"raw {digest}, {len(raw)} triangles, {controls[0]['boundary_or_nonmanifold_edges']} irregular edges\n"+
        f"copy {sha(out)}, {len(mesh)} triangles\n"+'\n'.join(log),'utf8')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ('source','samples','new_folder'):parser.add_argument(k,type=Path)
    args=parser.parse_args()
    rebuild(args.source,args.samples,args.new_folder)
