"""NX MenuScript entry for the standalone XCTOOL automatic programming command."""
from pathlib import Path
import sys


def _notify(nx,lines):
    """Finish a successful ribbon command without starting another modal loop."""
    if not lines:lines=['未完成 · 未收到自动编程结果，请检查当前工程。']
    warnings=[line for line in lines if any(word in line for word in
              ('未完成','未通过','失败','警告','工程状态未确认','未生成刀路','未生成新工序'))]
    try:
        log=nx.Session.GetSession().LogFile
        for line in lines:log.WriteLine('XCTOOL · '+line)
    except Exception:
        pass
    if warnings:
        # A diagnostic can be much later than the summary or the first 13 rows.
        message=list(dict.fromkeys([lines[0],*warnings,*lines[:13]]))
        nx.UI.GetUI().NXMessageBox.Show('XCTOOL 自动编程',nx.NXMessageBox.DialogType.Warning,
                                      '\n'.join(message))
        return
    text=lines[0]+' · 仅供仿真，禁止上机 · 详见本批检查报告'
    try:
        nx.UF.UFSession.GetUFSession().Ui.SetStatus(text)
    except Exception:
        # Keep the status fallback nonmodal. Never replay a successful command.
        try:
            output=nx.Session.GetSession().ListingWindow
            output.Open()
            output.WriteLine(text)
        except Exception:
            pass


def main():
    import NXOpen as nx
    import NXOpen.UF
    saved=sys.path[:]
    try:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import WorkbenchLive as live
        result=live.run('v4.create','XCTOOL')
        lines=[line.split('\t',1)[-1] for line in result.splitlines() if not line.startswith('@')]
        _notify(nx,lines)
    finally:sys.path[:]=saved


if __name__=='__main__':main()
