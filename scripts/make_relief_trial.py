"""NX batch journal. Only label a fresh copy of one of the two measured M8 samples.
Call run_journal.exe make_relief_trial.py -args original.prt new_XC_RELIEF_TEST.prt
"""
from pathlib import Path
import sys,hashlib,shutil

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def prepare(src,dest):
    import NXOpen as nx
    session=nx.Session.GetSession()
    if not session.IsBatch or session.Parts.Work is not None:raise ValueError('use a fresh NX batch session')
    if not (src.is_file() and src.suffix.lower()=='.prt' and dest.suffix.lower()=='.prt'
            and dest.stem.upper().endswith('_XC_RELIEF_TEST') and src.resolve()!=dest.resolve()):
        raise ValueError('expected source.prt and new_XC_RELIEF_TEST.prt')
    if digest(src) not in SAMPLES:raise ValueError('unverified M8 test part')
    with src.open('rb')as f,dest.open('xb')as g:shutil.copyfileobj(f,g)
    before=digest(src)
    if digest(dest)!=before:raise ValueError('copy mismatch')
    p,ls=session.Parts.OpenBaseDisplay(str(dest));ls.Dispose()
    try:
        if Path(p.FullPath).resolve()!=dest.resolve() or list(p.ComponentAssembly.RootComponent.GetChildren() if p.ComponentAssembly.RootComponent else []):
            raise ValueError('expected a single test part')
        p.SetUserAttribute('XC_M8_RELIEF_TEST',-1,'TRIAL_ONLY_V1',nx.Update.Option.Now)
        saved=p.Save(nx.BasePart.SaveComponents.FalseValue,nx.BasePart.CloseAfterSave.FalseValue)
        try:
            if saved.NumberUnsavedParts:raise ValueError('unsaved marker')
        finally:saved.Dispose()
    finally:
        p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    if digest(src)!=before:raise ValueError('source changed')

SAMPLES=('086663e31e357a71f02ab1196f4a57c98e0296e0c458f397d966c7e80b407dac', 'fd0c5f413af2848f2a8e1c22b00c874a1f38438da24c3f3342b8191b5c26ab0a')

if __name__=='__main__':
    if len(sys.argv)!=3:raise ValueError('provide an input and a new trial filename')
    prepare(*[Path(a).resolve() for a in sys.argv[1:]])
