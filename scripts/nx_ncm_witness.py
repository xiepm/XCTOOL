"""NX 2412 read-only journal. Run once in an empty UI and once in run_journal.

Arguments: INSTALL SAVED_TRIAL.prt RECEIPTS NEW_WITNESS_FOLDER
The two sessions use distinct private copies. No save, post or production approval.
"""
import json
import shutil
import sys
from pathlib import Path


def capture_copy(root,prt,folder,out):
    root,prt,folder,out=(Path(p).resolve() for p in (root,prt,folder,out))
    paths=[root/'dist'/'v0523',root/'runtime'/'xc',root/'runtime'/'p08']
    if prt.suffix.lower()!='.prt' or not prt.is_file() or not (paths[0]/'WorkbenchNcmPair.py').is_file():
        raise ValueError('需要完整安装、已保存的试件和原始批次')
    previous=list(sys.path)
    try:
        sys.path[:0]=list(map(str,paths))
        import NXOpen as nx,NXOpen.CAM,NXOpen.UF,NXOpen.Layer
        import WorkbenchPaths,WorkbenchNcmPair as obs
        import WorkbenchDatum,WorkbenchProcess,WorkbenchNcm
        require=obs.require
        require(WorkbenchPaths.ROOT.resolve()==root and all(
            Path(m.__file__).resolve().parent==paths[0] for m in
            (obs,WorkbenchDatum,WorkbenchProcess,WorkbenchNcm)),'NX 模块来源与指定安装不一致')
        s=nx.Session.GetSession()
        require(s.Parts.Display is None and s.Parts.Work is None,'请在空白 NX 首页运行')
        mode='batch' if s.IsBatch else 'ui'
        record=out/(mode+'.json')
        require(not record.exists(),'同模式记录已存在')
        frozen=obs.binding(prt,folder)
        copy=out/mode/prt.name
        copy.parent.mkdir(parents=True,exist_ok=False)
        shutil.copyfile(prt,copy)
        require(obs.sha(copy)==frozen['prt'],'副本内容不一致')
        part,status=s.Parts.OpenBaseDisplay(str(copy))
        try:
            status.Dispose()
            require(Path(part.FullPath).resolve()==copy and part.PartUnits==nx.BasePart.Units.Millimeters,
                    '工作副本或单位不符合要求')
            if not s.IsCamSessionInitialized():s.CreateCamSession()
            receipt=obs.capture(part,nx,folder,copy)
        finally:
            part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
        require(receipt['inputs']==frozen==obs.binding(prt,folder)==obs.binding(copy,folder)
                and receipt['mode']==mode,'输入、回执或副本已改变')
        with record.open('xb') as f:
            f.write(json.dumps(receipt,ensure_ascii=False,allow_nan=False,indent=1).encode('utf8'))
        return record
    finally:
        sys.path[:]=previous


if __name__=='__main__':
    if len(sys.argv)!=5:raise ValueError('INSTALL SAVED_TRIAL.prt RECEIPTS NEW_WITNESS_FOLDER')
    capture_copy(*sys.argv[1:])
