"""One clean NX process and private metric DB per PTP case. No registry changes."""
import json,os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import WorkbenchP4Solid as solid

def run(base,jobs,name,nx_dir,custom,first,stride):
    cases=json.loads(jobs.read_bytes())
    out=base/name
    user=base/('user_'+name+'_'+str(first))
    user.mkdir(exist_ok=True)
    journal=Path(__file__).resolve().with_name('NxCouponCam.py')
    for job in cases[first::stride]:
        dest=out/job['key']
        if dest.exists():raise FileExistsError('Use a fresh output for isolated drilling: '+str(dest))
        folder=dest/'reports'/'Current'/'XC_batch'
        folder.mkdir(parents=True,exist_ok=False)
        env=dict(os.environ,UGII_BASE_DIR=str(nx_dir),UGII_USER_DIR=str(user),
                 UGII_CUSTOM_DIRECTORY_FILE=str(custom))
        solid.prepare_env(folder,nx_dir,env)
        source=dest/'job.json'
        source.write_text(json.dumps([dict(job,isolated=True)],ensure_ascii=False),'utf8')
        cmd=[nx_dir/'NXBIN/run_journal.exe',journal,'-args',ROOT,base/'nxread',source,out,'0','1']
        with (dest/'nx.log').open('wb')as fd:
            proc=subprocess.run(cmd,env=env,cwd=dest,stdout=fd,stderr=subprocess.STDOUT,timeout=480)
        if proc.returncode or not (dest/'run.json').is_file():raise RuntimeError(str(dest/'nx.log'))
        info=json.loads((dest/'run.json').read_bytes())
        print(job['key'],info['stage'],info['complete'],flush=True)
if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],Path(sys.argv[4]),Path(sys.argv[5]),
        int(sys.argv[6]),int(sys.argv[7]))
