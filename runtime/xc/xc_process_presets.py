"""Read the shipped, declared 19-column cutting preset format; no binary execution."""
import csv
import hashlib
import math
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / 'reference/MS_NXTOOLS/Config/ms_cams_oper_params_config.txt'

def load_presets():
    raw = SOURCE.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    result = []
    for number, line in enumerate(raw.decode('gb18030').splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        cells = [x.strip() for x in next(csv.reader([line]))]
        if len(cells) != 19:
            raise ValueError('切削配置第%d行不是19列' % number)
        result.append(dict(name=cells[0], cells=cells, path=str(SOURCE), line=number, sha256=digest))
    return result

def values_for(preset, diameter):
    """Apply only feed/rpm/depth/step, explicitly not tool names or strategy IDs."""
    row = preset['cells']
    values = {}
    for index, key in ((4, 'doubleCutFeed'), (5, 'doubleSpindleRpm'), (11, 'doubleDepthPerCut')):
        if row[index].lower() != 'null':
            value = float(row[index])
            if not math.isfinite(value) or value <= 0:
                raise ValueError('预置数值必须为正有限数')
            values[key] = value
    if row[13].lower() != 'null':
        step = float(row[13])
        if row[12] == '2':
            step = float(diameter) * step / 100.0
        elif row[12] != '1':
            raise ValueError('未知步进类型')
        if not math.isfinite(step) or not 0 < step <= diameter:
            raise ValueError('步距必须在刀径范围内')
        values['doubleStepover'] = step
    return values
