"""301/303 source consumers; actual native operation context remains explicit."""
import copy
import math
import xc_strategy_fields as pocket

EVIDENCE_303 = dict(caller_rva='0x1E0CA0',consumer_rva='0x206AE0',writer_rva='0x9E620',
    capture='research/phase23_strategy/frame_program_recovery/frame303_round01.json',
    pseudocode='research/phase23_strategy/frame_program_recovery/frame_side_303_1E0CA0.c',
    enable_bytes=[1,1,1,0],operation_type=0x107,
    limitation='retained historical capture, not untouched original; no native execution attested')


def resolve(raw_fields,child,*,process_type,native_mode,source,tool_dimensions):
    if process_type==301:
        return pocket.resolve_frame_fields(raw_fields,child,native_mode=native_mode,
            source=source,tool_dimensions=tool_dimensions)
    if process_type!=303:raise ValueError('Unbound frame parameter consumer')
    out=dict(schema='xc.frame_source_fields.303.v1',ok=False,status='blocked',source=copy.deepcopy(source),
        native_mode=copy.deepcopy(native_mode),fields={},writes=[],errors=[],evidence=copy.deepcopy(EVIDENCE_303),
        native_verified=False,original_semantics_complete=False,
        unresolved=['UF3018 conditional wall-stock side effect','original NX data-source enum',
            'cut-level C6510 auxiliary-config side effects','remaining source geometry/template selectors'])
    try:
        pocket._source(source,'source')
        if (not isinstance(native_mode,dict) or type(native_mode.get('operation_type')) is not int or
                native_mode['operation_type']!=0x107):raise ValueError('303 requires actual ZLevel type 0x107')
        pocket._source(native_mode.get('source'),'native_mode.source')
        if not isinstance(raw_fields,dict) or any(k not in raw_fields for k in pocket.FIELDS):
            raise ValueError('All six raw source fields required')
        d=pocket._number(tool_dimensions['D'],'D');r=pocket._number(tool_dimensions['R'],'R')
        if d<=0 or not 0<=r<=d/2:raise ValueError('Invalid tool dimensions')
        proposed=[]
        for key in pocket.FIELDS:
            x=pocket._number(raw_fields[key],key)
            field=out['fields'][key]=dict(raw=raw_fields[key],action='preserve',value=None,
                source_operation_write=False,origin=None)
            if key=='stepover':
                field.update(rule='303 caller flags[3]=0; 9E620 step writer excludes 0x107',consumer_enabled=False)
                continue
            offset=None
            if key in ('spindle_rpm','cut_feed'):
                field['rule']='1D9E20 raw > -0.999; nonpositive selects named child'
                if x<=-.999:continue
                if x<=0:offset=pocket.CHILD_OFFSETS[key]
            elif key=='depth_per_cut':
                field['rule']='abs(raw+2)>0.01; negative selects child+48; positive write gate'
                if abs(x+2)<=.01:continue
                if x<0:offset=0x48
            else:
                field['rule']='raw > -188; raw < -88 selects named stock child'
                if x<=-188:continue
                if x < -88:offset=pocket.CHILD_OFFSETS[key]
            value,origin=(x,dict(kind='strategy_literal')) if offset is None else pocket._child_value(child,offset)
            field.update(value=value,origin=origin)
            if key=='depth_per_cut' and value<=0:
                if offset is not None:raise ValueError('Consumed depth child must be positive')
                continue
            if (key in ('spindle_rpm','cut_feed') and value<=0) or (key in ('side_stock','floor_stock') and value<0):
                raise ValueError('Adapter rejects nonphysical consumed '+key)
            write=dict(field=key,value=value,source=origin)
            if key in ('spindle_rpm','cut_feed'):
                write.update(kind='builder_value',unit='rpm' if key=='spindle_rpm' else 'mm/min',
                    target='FeedsBuilder.'+('SpindleRpmBuilder.Value' if key=='spindle_rpm' else 'FeedCutBuilder.Value'))
            else:
                write.update(kind='uf_double',unit='mm',parameter={'depth_per_cut':342,'side_stock':265,'floor_stock':264}[key])
                if key=='depth_per_cut':write['nx_data_source']='source saves/restores 990C0/99100; enum unresolved'
                if key=='floor_stock':write['preceding_writer_effect']=dict(kind='uf_int',parameter=346,value=0)
            field.update(action='write',source_operation_write=True,unit=write['unit']);proposed.append(write)
        out.update(ok=True,status='resolved' if proposed else 'preserve',writes=proposed)
    except (ValueError,KeyError,TypeError,OverflowError) as exc:
        out['errors'].append(dict(code='UNRESOLVED_OR_UNSAFE_FIELD',message=str(exc)))
    return out
