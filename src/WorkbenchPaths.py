"""Installation-relative paths shared by NX interactive, batch and external probes."""
from pathlib import Path
import os

def installation(file):
    for root in Path(file).resolve().parents:
        if (root/'runtime/xc/xc_part_process_config.py').is_file():
            return root
    raise RuntimeError('XCTOOL 运行模块不完整，请从完整安装包重新安装。')

ROOT=installation(__file__)
XC=ROOT/'runtime/xc'
INSTALLED=ROOT/'runtime/installed'
P08=ROOT/'runtime/p08'
PYTHON=ROOT/'runtime/python/python.exe'
DATA=Path(os.environ['LOCALAPPDATA'])/'XCtoolPortable'
def nx_base():
    value=os.environ.get('UGII_BASE_DIR')
    if not value:raise RuntimeError('NX 安装路径未知，请从 NX 运行。')
    return Path(value)
