"""Offline flat/ball/bull-nose adapter for the shipped v6 demonstration library.

RVA BBFB0: type101/102/103 => UF1000->1B0, UF1001->268, UF1002->2B0;
type102/103 also read UF1005 (lower corner radius) into 1D0.
NX2412 uf_param_indices.h:1000 diameter,1001 tool height,1002 flute tooth span.
Type101 requires R=0, type102 R=D/2, and type103 strictly 0<R<D/2.
See research/tool_library_v3/README.md for the reused static evidence chain.
File units are not encoded by this reader. UI action explicitly interprets as mm.
"""
import math
from pathlib import Path
from ms_tool_library_reader import parse_bytes

SOURCE=Path(__file__).resolve().parent/'reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/模圣零件自动编程示范刀库.ms'

def load_tools(kind='flat', source_path=None):
    """Return eligible tools in library order, with sourcekind outside values.

    values retains exactly the three existing UI dimensions for every kind.
    Bull-nose tools additionally expose top-level corner_radius from 1D0;
    callers must route that radius explicitly, outside the legacy values map.
    Radius must match the requested form exactly; inconsistent records are
    omitted, never repaired from their names or converted to another type.
    source_units=None remains unknown; interpretation_units='mm' is explicit.
    """
    if kind not in ('flat','ball','bull_nose'):
        raise ValueError("kind must be 'flat', 'ball' or 'bull_nose'")
    type_code={'flat':101,'ball':102,'bull_nose':103}[kind]
    path=Path(source_path or SOURCE)
    parsed=parse_bytes(path.read_bytes(),str(path))
    tools=[]
    for record in parsed['records']:
        if record['integers_a'][0]['value']!=type_code:
            continue
        f=record['fields_by_memory_offset']
        d,length,flute,radius=[f[k]['value'] for k in ('1B0','268','2B0','1D0')]
        if not all(math.isfinite(x) for x in (d,length,flute,radius)):
            continue
        if min(d,flute)<=0 or length<flute:
            continue
        if kind=='bull_nose':
            if not 0<radius<d/2:
                continue
        elif radius!=(0 if kind=='flat' else d/2):
            continue
        tool=dict(name=record['name']['value'],index=record['index'],
            label='%03d | %s | D%g L%g FL%g'%(record['index']+1,record['name']['value'],d,length,flute),
            values={'doubleToolDiameter':d,'doubleToolLength':length,'doubleFluteLength':flute},
            source=str(path),sha256=parsed['sha256'],offset=record['offset'],
            fields={k:f[k] for k in ('1B0','268','2B0','1D0')},
            source_units=None,interpretation_units='mm',type_code=type_code,sourcekind=kind)
        if kind=='bull_nose':
            tool['corner_radius']=radius
            tool['label']='%03d | %s | D%g R%g L%g FL%g'%(record['index']+1,record['name']['value'],d,radius,length,flute)
        tools.append(tool)
    return tools

def values_for(tool,current_values):
    """Copy the legacy three dimensions; bull-nose radius is routed separately."""
    values=dict(tool['values'])
    if max(current_values['doubleStepover'],current_values['doubleSurfaceStepover'])>values['doubleToolDiameter']:
        raise ValueError('当前步距超过所选刀径，请先减小步距')
    if max(current_values['doubleDepthPerCut'],current_values['doubleFinishStepdown'])>values['doubleFluteLength']:
        raise ValueError('当前切深超过所选刃长，请先减小切深')
    return values
