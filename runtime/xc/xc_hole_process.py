"""Recovered hole-table predicates and numeric fields on explicitly chosen routes."""
import copy,hashlib
from pathlib import Path
import xc_hole_matching as matching
import xc_hole_strategy as strategy
from ms_tool_library_reader import parse_bytes


def match(analysis,index,profile):
    if profile is None:return None
    if profile!='ms_hole_demo_v1':raise ValueError('Unknown explicit hole strategy profile')
    f=matching.feature_from_analysis(analysis,index)
    from xc_template_match import single_bore_rejection
    rejection = single_bore_rejection(analysis, index, f)
    if rejection is not None:
        return rejection
    return matching.match_hole(f,source_profile={'path':str(strategy.SOURCE),'sha256':strategy.SOURCE_SHA256,'units':'mm'})


def apply(specs,matched):
    if matched is None:return
    for spec in specs:
        record=spec['original_hole_strategy']=dict(match=copy.deepcopy(matched),applied=False,
            scope='numeric fields for requested operations; does not implicitly execute other source rows')
        if not matched['ok']:raise ValueError('Requested original hole profile did not match uniquely: '+matched['status'])
        family=spec['auto_tool'].get('family')
        p=12 if family=='drill' else 14 if family=='ream' else 13 if spec['kind']=='holes' else None
        rows=[r for r in matched['rows'] if r['fields']['process_type']==str(p)]
        if len(rows)!=1:raise ValueError('Requested hole route has no unique original process row')
        row=rows[0];tool=spec['auto_tool'];f=row['fields']
        if f['tool_name'] not in ('{自动}',tool['name']):
            raise ValueError('Original strategy names a different tool: '+f['tool_name'])
        raw=Path(tool['source']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=tool['sha256']:raise ValueError('Tool library changed during source process lookup')
        parsed=parse_bytes(raw,tool['source'])
        source=next(r for r in parsed['records'] if r['offset']==tool['offset'])
        label=strategy.AUTO_CHILD_NAMES[p] if f['tool_parameters']=='{自动}' else f['tool_parameters']
        children=[x for x in source['children'] if x['label']['value']==label]
        if len(children)>1:raise ValueError('Ambiguous named source tool process')
        child=children[0] if children else None
        resolved=strategy.resolve_hole_fields(row,child=child,requested_fields=['spindle_rpm','cut_feed','depth_per_cut'])
        record.update(row_id=row['id'],source=row['source'],fields=copy.deepcopy(f),resolved=resolved,
            source_child=child,not_executed_source_rows=[r['id'] for r in matched['rows'] if r['id']!=row['id']],
            unapplied_fields={k:v for k,v in f.items() if k not in ('spindle_rpm','cut_feed','depth_per_cut')},
            native_adapter='qualified modern HoleDrilling or existing HoleMilling; original PointToPoint class not substituted invisibly')
        if not resolved['ok']:raise ValueError('Hole process fields unresolved: '+str(resolved['errors']))
        for key,item in resolved['fields'].items():
            if item['action']=='write':
                value=item['value']
                if key=='depth_per_cut' and value>tool['dimensions_mm']['FL']:raise ValueError('Source hole depth step exceeds flute')
                spec['auto_config'][key]=value
                if key=='depth_per_cut' and family=='drill':spec['cycle_max_step_mm']=value
        record.update(applied=True,native_verified=False)
