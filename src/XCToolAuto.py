"""NX MenuScript entry for the standalone XCTOOL automatic programming command."""
from pathlib import Path
import sys


def main():
    import NXOpen as nx
    saved=sys.path[:]
    try:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import WorkbenchLive as live
        result=live.run('v4.create','XCTOOL')
        lines=[line.split('\t',1)[-1] for line in result.splitlines() if not line.startswith('@')]
        error=any('未完成' in line for line in lines)
        mode=nx.NXMessageBox.DialogType
        nx.UI.GetUI().NXMessageBox.Show('XCTOOL 自动编程',mode.Warning if error else mode.Information,
                                      '\n'.join(lines[:13]) or '请在工作台查看联动结果')
    finally:sys.path[:]=saved


if __name__=='__main__':main()
