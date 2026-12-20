"""Run a thread profile comparison on a previously verified NX job. No NC output."""
from pathlib import Path
import os,sys,traceback,subprocess

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'src'),str(root/'dist/v0523'),str(root/'runtime/xc')]

def launch(job,model,target,review_copy=False,aligned_ends=False):
    from WorkbenchThreadTrial import FORM_SHA256,sha
    if not (job/'review/thread_study/sources.csv').is_file() or sha(model)!=FORM_SHA256:
        raise ValueError('Need an existing P4 study and the supported vendor DXF')
    target.mkdir(parents=True,exist_ok=False)
    cfg=target/'journal_dirs.dat'
    cfg.write_text((root/'runtime/xc').as_posix()+'\n','ascii')
    nxdir=Path(os.environ['UGII_BASE_DIR'])
    env={**os.environ,'UGII_BASE_DIR':str(nxdir),'UGII_CUSTOM_DIRECTORY_FILE':str(cfg)}
    for k in ('UGII_USER_DIR','PYTHONHOME','PYTHONPATH'):env.pop(k,None)
    with (target/'run.log').open('xb')as log:
        subprocess.run([str(nxdir/'NXBIN/run_journal.exe'),str(Path(__file__).resolve()),'-args','nx',str(job),str(model),str(target),str(int(review_copy)),str(int(aligned_ends))],
                       cwd=target,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=0x08000000,check=True)
    if (target/'error.txt').exists():raise RuntimeError('See '+str(target/'error.txt'))
    sys.path.append(str(Path(os.environ['LOCALAPPDATA'])/'XCtoolWorkbench/verification/deps'))
    from WorkbenchThreadTrial import analyze
    print(analyze(job,target,model))

if __name__=='__main__':
    if sys.argv[1:2]==['nx']:
        folder,model,target=[Path(a)for a in sys.argv[2:5]]
        try:
            import WorkbenchThreadTrial as study
            study.trial(folder,target,model,review_copy=sys.argv[5]=='1',aligned_ends=sys.argv[6]=='1')
        except Exception:
            (target/'error.txt').write_text(traceback.format_exc(),'utf8')
            raise
    else:
        import argparse
        parser=argparse.ArgumentParser(description=__doc__)
        for name in ('job','dxf','new_directory'):parser.add_argument(name,type=Path)
        parser.add_argument('--review-copy',action='store_true',help='Save a marked NX review copy and verify its reopened toolpath')
        parser.add_argument('--aligned-ends',action='store_true',help='Diagnostic only, limited to the two clearance-audited sample designs')
        args=parser.parse_args()
        launch(args.job.resolve(),args.dxf.resolve(),args.new_directory.resolve(),args.review_copy,args.aligned_ends)
