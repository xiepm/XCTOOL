"""Run a thread profile comparison on a previously verified NX job. No NC output."""
from pathlib import Path
import os,sys,traceback,subprocess

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'src'),'D:/XC_NXTOOLS']

def launch(job,model,target):
    from WorkbenchThreadTrial import FORM_SHA256,sha
    if not (job/'review/thread_study/sources.csv').is_file() or sha(model)!=FORM_SHA256:
        raise ValueError('Need an existing P4 study and the supported vendor DXF')
    target.mkdir(parents=True,exist_ok=False)
    cfg=target/'journal_dirs.dat'
    cfg.write_text('D:/XC_NXTOOLS\n','ascii')
    nxdir=Path(os.environ.get('UGII_BASE_DIR','D:/Program Files/Siemens/NX2412'))
    env={**os.environ,'UGII_BASE_DIR':str(nxdir),'UGII_CUSTOM_DIRECTORY_FILE':str(cfg)}
    for k in ('UGII_USER_DIR','PYTHONHOME','PYTHONPATH'):env.pop(k,None)
    with (target/'run.log').open('xb')as log:
        subprocess.run([str(nxdir/'NXBIN/run_journal.exe'),str(Path(__file__).resolve()),'-args','nx',str(job),str(model),str(target)],
                       cwd=target,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=0x08000000,check=True)
    if (target/'error.txt').exists():raise RuntimeError('See '+str(target/'error.txt'))
    sys.path.append(str(Path(os.environ['LOCALAPPDATA'])/'XCtoolWorkbench/verification/deps'))
    from WorkbenchThreadTrial import analyze
    print(analyze(job,target,model))

if __name__=='__main__':
    if sys.argv[1:2]==['nx']:
        folder,model,target=[Path(a)for a in sys.argv[2:]]
        try:
            import WorkbenchThreadTrial as study
            study.trial(folder,target,model)
        except Exception:
            (target/'error.txt').write_text(traceback.format_exc(),'utf8')
            raise
    else:
        import argparse
        parser=argparse.ArgumentParser(description=__doc__)
        for name in ('job','dxf','new_directory'):parser.add_argument(name,type=Path)
        args=parser.parse_args()
        launch(args.job.resolve(),args.dxf.resolve(),args.new_directory.resolve())
