"""Fresh-operation adapter for the recovered frame parameter consumer."""
import hashlib
from pathlib import Path
import xc_strategy_fields
import xc_auto_strategy


def prepare(spec,op,nx,uf,core):
    pending=spec.get('source_fields_pending')
    if pending is None:return
    if spec['kind']!='rough' or type(op).__name__!='CavityMilling':
        raise core.Unsupported('Recovered 0x104 field consumer requires native CavityMilling')
    catalog=xc_auto_strategy.load_frame_catalog(interpretation_units='mm')
    rows=[r for r in catalog['rows'] if r['id']==pending['row_id']]
    if len(rows)!=1 or rows[0]['fields']!=pending['raw_fields']:
        raise core.Unsupported('Source strategy row changed after plan')
    mode=int(uf.Param.AskIntValue(op.Tag,270))
    resolved=xc_strategy_fields.resolve_frame_fields(pending['raw_fields'],pending['child'],
        native_mode=dict(operation_type=0x104,stepover_type=mode,
            source=dict(operation_tag=int(op.Tag),native_class=type(op).__name__,template=spec['template'],subtype=spec['subtype'])),
        source=pending['source'],tool_dimensions=spec['auto_tool']['dimensions_mm'])
    spec['resolved_strategy_fields']=resolved
    if not resolved['ok']:raise core.Unsupported('Original process fields unresolved: '+str(resolved['errors']))
    c=spec['auto_config']
    for w in resolved['writes']:
        key=w['field'];v=w['value']
        if key in ('spindle_rpm','cut_feed','depth_per_cut'):c[key]=v
        if key=='depth_per_cut':
            if v>c['flute_length']:raise core.Unsupported('Source cut depth exceeds flute length')
            spec['stepdown']=v
        if key=='side_stock':spec['source_side_stock']=v
        if key=='floor_stock':spec['source_floor_stock']=v
        if key=='stepover':spec['source_native_stepover']=w
    core._config(c)
    resolved.update(source_identity_verified=True,native_verified=False,
        inheritance_policy='explicit local builder values; original data-source enum is not reproduced')


def step_configure(b,spec,nx,core):
    w=spec.get('source_native_stepover')
    if w is None:return False
    mode=w['mode_value'];value=w['value'];cam=nx.CAM
    types={1:cam.StepoverBuilder.StepoverTypes.Constant,2:cam.StepoverBuilder.StepoverTypes.Scallop,
           4:cam.StepoverBuilder.StepoverTypes.PercentToolFlat}
    b.BndStepover.StepoverType=types[mode]
    field={1:'DistanceBuilder',2:'ScallopBuilder',4:'PercentToolFlatBuilder'}[mode]
    if mode==1:core._core._length_value(b.BndStepover,field,value,cam,True)
    else:core._core._value(b.BndStepover,field,value)
    return True


def step_readback(b,spec,nx,core):
    w=spec['source_native_stepover'];mode=w['mode_value']
    types={1:nx.CAM.StepoverBuilder.StepoverTypes.Constant,2:nx.CAM.StepoverBuilder.StepoverTypes.Scallop,
           4:nx.CAM.StepoverBuilder.StepoverTypes.PercentToolFlat}
    core._assert_equal(b.BndStepover.StepoverType,types[mode],'recovered original step mode')
    field={1:'DistanceBuilder',2:'ScallopBuilder',4:'PercentToolFlatBuilder'}[mode]
    item=getattr(b.BndStepover,field)
    core._assert_numbers([float(item.Value)],[w['value']],'recovered original '+field)
    core._assert_equal(bool(item.InheritanceStatus),False,'recovered step local value')
    return dict(value=float(item.Value),unit=w['unit'],uf_mode=mode,parameter=w['parameter'],
        source=w['source'],effective_mm=None,converted_to_distance=False)
