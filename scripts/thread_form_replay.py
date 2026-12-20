"""Run a thread profile comparison on a previously verified NX job. No NC output."""
from pathlib import Path
import os,sys,traceback,subprocess

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'src'),str(root/'dist/v0523'),str(root/'runtime/xc')]

def launch(job,model,target,review_copy=False,aligned_ends=False,relief=False):
    from WorkbenchThreadTrial import FORM_SHA256,sha
    if not (job/'review/thread_study/sources.csv').is_file() or (model is not None and sha(model)!=FORM_SHA256):
        raise ValueError('Need an existing P4 study and either catalog or the supported vendor DXF')
    target.mkdir(parents=True,exist_ok=False)
    cfg=target/'journal_dirs.dat'
    cfg.write_text((root/'runtime/xc').as_posix()+'\n','ascii')
    nxdir=Path(os.environ['UGII_BASE_DIR'])
    env={**os.environ,'UGII_BASE_DIR':str(nxdir),'UGII_CUSTOM_DIRECTORY_FILE':str(cfg)}
    for k in ('UGII_USER_DIR','PYTHONHOME','PYTHONPATH'):env.pop(k,None)
    with (target/'run.log').open('xb')as log:
        subprocess.run([str(nxdir/'NXBIN/run_journal.exe'),str(Path(__file__).resolve()),'-args','nx',str(job),str(model) if model else 'catalog',str(target),str(int(review_copy)),str(int(aligned_ends)),str(int(relief))],
                       cwd=target,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=0x08000000,check=True)
    if (target/'error.txt').exists():raise RuntimeError('See '+str(target/'error.txt'))
    from WorkbenchThreadTrial import analyze
    print(analyze(job,target,model))

if __name__=='__main__':
    if sys.argv[1:2]==['nx']:
        folder,model,target=[Path(a)for a in sys.argv[2:5]]
        try:
            import WorkbenchThreadTrial as study
            study.trial(folder,target,None if sys.argv[3]=='catalog' else model,review_copy=sys.argv[5]=='1',aligned_ends=sys.argv[6]=='1',relief=sys.argv[7]=='1')
        except Exception:
            (target/'error.txt').write_text(traceback.format_exc(),'utf8')
            raise
    else:
        import argparse
        parser=argparse.ArgumentParser(description=__doc__)
        parser.add_argument('job',type=Path)
        parser.add_argument('dxf',type=Path,help='catalog for the built-in 882132 dimensions or the matching vendor DXF')
        parser.add_argument('new_directory',type=Path)
        parser.add_argument('--review-copy',action='store_true',help='Save a marked NX review copy and verify its reopened toolpath')
        parser.add_argument('--aligned-ends',action='store_true',help='Diagnostic only, limited to the two clearance-audited sample designs')
        parser.add_argument('--test-relief',action='store_true',help='Cut a relief on a new isolated reference and CAM copy only')
        args=parser.parse_args()
        launch(args.job.resolve(),None if str(args.dxf)=='catalog' else args.dxf.resolve(),args.new_directory.resolve(),args.review_copy or args.test_relief,args.aligned_ends or args.test_relief,args.test_relief)
