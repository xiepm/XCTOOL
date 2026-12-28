"""CSV identity checks and optional, operation-specific physical tool screening."""
from collections import Counter
import hashlib
import math
import re
from pathlib import Path
from typing import NamedTuple, Optional

import WorkbenchCsvTools as ct
import WorkbenchHolders as holders
import xc_auto_tools as mills
import xc_hole_tools as holes
from WorkbenchToolMeasures import evidence_issue

# Scope of the recovered tables. A positive match is only a record and family check.
HOLE={
    '11':('spot','chamfer','drill'), '12':('drill',), '13':('flat','bull_nose'),
    '14':('ream',), '15':('tap',), '16':('thread_mill',),
    '17':('chamfer','tip','spot'), '18':('chamfer','tip'), '19':('bore',)}
MILL=('flat','bull_nose','ball')
def families(role,process):
    if role=='hole':
        if process in HOLE:return HOLE[process]
        if process in ('20','21','22','23','26','29','30'):return MILL
    if role=='frame':
        if process=='501':return ('chamfer','tip')
        if process in ('201','202','203','205','301','302','303','503'):return MILL
    if role=='shape':
        if process=='603':return ('chamfer','tip')
        if process=='605':return ('ball','bull_nose')
        if process in ('101','103','105','106','108','601','602'):return MILL
    return ()


def _number(value):
    return type(value) in (int,float) and abs(value)<1.e100 and math.isfinite(value)


def _text(value):
    return value.strip().upper() if isinstance(value,str) else ''


def _test_only(row):
    return (row.get('inventory') or row.get('trial_rates') or row.get('simulation_only')
            or row.get('catalog_code') or _text(row.get('tool')).startswith(('VIRTUAL:','VENDOR:','CATALOG:'))
            or any(_text(row.get(k)).startswith(('XC_TEST_TOOL','XC_TEST_VENDOR')) for k in ('name','tool','source_name'))
            or 'XC_TEST_TOOL' in row or 'XC_TEST_VENDOR' in row)


def _metric(row):
    # WorkbenchProcess retains non-per-minute feeds as [value, NX unit].
    # Do not take a raw rapid, percentage or per-rev value for a measured feed.
    return (row.get('units','mm')=='mm' and row.get('feed_unit','mm/min')=='mm/min'
            and not any(k.endswith('feed_raw') and v is not None for k,v in row.items()))


_REGISTERS=('number','length_register','radius_register')


def _readback(audit,uid,number):
    """Accept full inspect rows, plus WorkbenchActions register snapshots for other tools."""
    occupied=set()
    tags=set()
    match=None
    for row in audit:
        current=row.get('selected_id')==uid
        if current and match is not None:return None,'AMBIGUOUS_MOUNTED_TOOL'
        if 'tool_tag' in row or 'tag' in row:
            tag=row.get('tool_tag',row.get('tag'))
            if (type(tag) is not int or tag<=0 or tag in tags
                    or type(row.get('tag',tag)) is not int or row.get('tag',tag)!=tag):
                return None,'TOOL_OBJECT_CONFLICT'
            tags.add(tag)
        if 'registers' in row and not current:
            values=tuple(row['registers'].get(k) for k in ('T','H','D'))
            if any(k in row and row[k]!=n for k,n in zip(_REGISTERS,values)):
                return None,'TOOL_REGISTER_CONFLICT'
        else:values=tuple(row.get(k) for k in _REGISTERS)
        if None in values:return None,'PENDING_TOOL_REGISTERS'
        if any(type(n) is not int or n<0 for n in values):return None,'INVALID_TOOL_REGISTERS'
        used=set(values)-{0}
        if used & occupied or (not current and number in used):return None,'TOOL_NUMBER_CONFLICT'
        occupied.update(used)
        if current:
            if values!=(number,)*3:return None,'TOOL_REGISTER_CONFLICT'
            match=row
    return (match,'') if match is not None else (None,'PENDING_TOOL_READBACK')


_SECTION_FIELDS=('lower_diameter_mm','length_mm','upper_diameter_mm','corner_radius_mm')


def _holder_profile(plan):
    return (plan['holder_offset_mm'],tuple(
        (tuple(s[k] for k in _SECTION_FIELDS),s['taper_degrees'],s['uf']['taper'])
        for s in plan['holder_sections']))


def _holder_matches(profile,observed):
    """Replay the section checks from WorkbenchToolAudit.inspect and xc_tool_assembly._read_sections."""
    offset,expected=profile
    if not isinstance(observed,dict):return False
    rows=observed.get('sections')
    def close(value,target):
        return _number(value) and math.isclose(value,target,rel_tol=0.,abs_tol=.0001)
    if (not close(observed.get('offset_mm'),offset)
            or not isinstance(rows,(list,tuple)) or len(rows)!=len(expected)):return False
    units=set()
    for i,(row,(dims,degrees,radians)) in enumerate(zip(rows,expected)):
        if (not isinstance(row,dict) or type(row.get('index')) is not int or row['index']!=i
                or any(not close(row.get(k),v) for k,v in zip(_SECTION_FIELDS,dims))
                or not _number(row.get('native_taper'))):return False
        compatible=[unit for unit,v in (('degrees',degrees),('radians',radians))
                    if math.isclose(row['native_taper'],v,rel_tol=1.e-7,abs_tol=1.e-8)]
        if not compatible or row.get('compatible_angle_units')!=compatible:return False
        if len(compatible)==1:units.add(compatible[0])
    return len(units)<=1 and observed.get('angle_unit')==next(iter(units),'undetermined_zero_or_tiny_taper')


class StageTool(NamedTuple):
    """In-memory evidence for one original CSV operation, in optimized execution order."""
    key: tuple
    row_sha256: str
    native_sha256: str
    subtype: str
    process_type: str
    area_face_type: str
    tool_use: str
    origin_id: str
    selected_id: str
    asset_id: str
    manufacturer: str
    model: str
    holder: str
    holder_profile: tuple
    reference: str
    condition_reference: str
    rpm: float
    feed: float
    stepdown: float
    stepover: float
    stickout: float
    reach: float
    diameter: float
    number: int
    length_register: int
    radius_register: int
    reuse_of: Optional[tuple]


def verify_stage_readbacks(schedule,records):
    """Check actual operation and tool registers. Tags are local to ONE readback."""
    if not isinstance(records,(list,tuple)) or not schedule or len(records)!=len(schedule):
        raise ValueError('PENDING_STAGE_READBACK 缺少完整的逐道回读')
    tags=set()
    tools={}
    owners={}
    for use,row in zip(schedule,records):
        feature,digest,line=use.key
        if not isinstance(row,dict) or not row:
            raise ValueError('PENDING_STAGE_READBACK 第 %d 行缺少实物回读'%line)
        expected=dict(feature_id=feature,csv_sha256=digest,line=line,row_sha256=use.row_sha256,
                      subtype=use.subtype,selected_id=use.selected_id,holder=use.holder,
                      asset_id=use.asset_id,reference=use.reference)
        if (_test_only(row) or row.get('valid') is not True or type(row.get('line')) is not int
                or row.get('physical_tool_verified',True) is not True
                or row.get('assembly_reference',use.reference)!=use.reference
                or row.get('plan_sha256',use.holder)!=use.holder
                or row.get('origin_id',use.origin_id)!=use.origin_id
                or any(row.get(k)!=v for k,v in expected.items())
                or any(k in row and row[k]!=getattr(use,k) for k in
                       ('manufacturer','model','process_type','area_face_type','tool_use','condition_reference'))
                or any(k in row and row[k]!=use.selected_id for k in ('source_id','tool_id'))):
            raise ValueError('原表行、工序角色或实物装配回读不符 '+str(line))
        for key in ('diameter','stickout'):
            if row.get(key) is None:raise ValueError('PENDING_STAGE_READBACK '+key)
        if 'holder_readback' in row and not _holder_matches(use.holder_profile,row['holder_readback']):
            raise ValueError('工序刀柄轮廓回读冲突 '+str(line))
        # ToolIndex.resolve_native_tool can fall back to name and diameter.
        # A unique hit alone cannot establish the original source identity.
        native=row.get('library_match')
        if (type(row.get('library_matches')) is not int or row['library_matches']!=1
                or row.get('library_match_error') or not isinstance(native,dict)
                or native.get('basis')!='original_source_fields' or native.get('source_id')!=use.selected_id
                or native.get('physical_tool_verified',True) is not True or _test_only(native)
                or any(not _number(native.get(k)) or native[k]!=use.diameter for k in
                       ('source_diameter_mm','effective_diameter_mm'))):
            raise ValueError('工序刀具原库身份或尺寸回读待核 '+str(line))
        params=row.get('parameters',{})
        if not isinstance(params,dict) or not _metric(row) or not _metric(params):
            raise ValueError('工序单位或回读字段不符 '+str(line))
        for source in (row,params):
            for key,field in (('diameter','diameter'),('stickout','stickout'),('stickout_mm','stickout'),
                              ('reach','reach'),('reach_mm','reach'),('rpm','rpm'),('spindle_rpm','rpm'),
                              ('feed','feed'),('cut_feed','feed'),('stepdown','stepdown'),
                              ('depth_per_cut','stepdown'),('stepover','stepover')):
                if key in source and (not _number(source[key]) or source[key]!=getattr(use,field)):
                    raise ValueError('工序实测尺寸或工况冲突 '+key)
        expected_regs=dict(T=use.number,H=use.length_register,D=use.radius_register)
        for field,n in zip(_REGISTERS,expected_regs.values()):
            if field in row and (type(row[field]) is not int or row[field]!=n):
                raise ValueError('实刀刀号回读冲突 '+str(line))
        for field in ('registers','operation_registers'):
            regs=row.get(field)
            if (row.get('number_enabled') is not True or not isinstance(regs,dict)
                    or any(type(regs.get(k)) is not int or regs[k]!=n for k,n in expected_regs.items())):
                raise ValueError('工序与实刀 T/H/D 回读冲突 '+str(line))
        tag,tool_tag=row.get('tag'),row.get('tool_tag')
        if (any(type(t) is not int or t<=0 for t in (tag,tool_tag)) or tag in tags or tag==tool_tag
                or tool_tag in tags or tag in owners or tools.setdefault(use.selected_id,tool_tag)!=tool_tag
                or owners.setdefault(tool_tag,use.selected_id)!=use.selected_id):
            raise ValueError('工序或实刀对象重号、复用冲突 '+str(line))
        tags.add(tag)


def stage_tools(rows,operations):
    """Called after full row/condition validation. A shared UID still needs a card for each role."""
    uses=[]
    prior={}
    attached=[]
    for item in rows:
        for stage in item['stages']:
            key=item['feature_id'],stage['csv_sha256'],stage['line']
            fit=operations[key]
            uid=fit.operation['tool_id']
            physical=fit.machine['tools'][uid]
            audit,issue=_readback(fit.tool_audit,uid,physical['number'])
            if issue:raise ValueError(issue)
            observed=fit.operation_readback
            if observed is not None and (not isinstance(observed,dict) or any(
                    k in audit and (type(audit[k]) is not int or audit[k]!=observed.get('tool_tag'))
                    for k in ('tag','tool_tag'))):
                raise ValueError('实刀与工序回读对象不符 '+str(key[2]))
            f=stage['parameter_source']
            origin=stage.get('equivalent',{}).get('source',uid)
            reference,card=fit.conditions[uid]
            expected=dict(feature_id=key[0],csv_sha256=key[1],line=key[2],row_sha256=stage['row_sha256'],
                          subtype=stage['subtype'],process_type=f['process_type'],area_face_type=f['area_face_type'],
                          tool_use=f['tool_use'],origin_id=origin,condition_reference=reference)
            for source in (fit.operation,card):
                if any(k in source and (type(source[k]) is not type(v) or source[k]!=v)
                       for k,v in expected.items()):
                    raise ValueError('工序与工况来源行或刀具用途不符 '+str(key[2]))
            # The tool_parameters string can be identical for roughing and finishing.
            # The checked original row and exact mapped target decide reuse.
            uses.append(StageTool(key=key,row_sha256=stage['row_sha256'],native_sha256=stage['native_sha256'],
                subtype=stage['subtype'],
                process_type=f['process_type'],area_face_type=f['area_face_type'],tool_use=f['tool_use'],
                origin_id=origin,selected_id=uid,asset_id=physical['asset_id'],
                manufacturer=physical['manufacturer'],model=physical['model'],holder=audit['holder'],
                holder_profile=_holder_profile(fit.assemblies[uid]['plan']),
                reference=physical['reference'],condition_reference=reference,rpm=card['rpm'],feed=card['feed'],
                stepdown=card['stepdown'],stepover=card['stepover'],stickout=physical['stickout'],
                reach=physical['reach'],diameter=audit['diameter'],number=audit['number'],
                length_register=audit['length_register'],radius_register=audit['radius_register'],
                reuse_of=prior.get(uid)))
            prior[uid]=key
            attached.append(observed)
    if any(row is not None for row in attached):verify_stage_readbacks(uses,attached)
    return tuple(uses)


def measured_mounts(rows,selected):
    """Join current measured mounts to reviewed assets. No values are copied from the plan."""
    if not isinstance(rows,(list,tuple)) or not rows or not selected:
        raise ValueError('PENDING_SITE_MOUNTS 缺少现场实物装配回读')
    actual={}
    for row in rows:
        if not isinstance(row,dict) or row.get('verified') is not True or _test_only(row):
            raise ValueError('PENDING_SITE_MOUNTS 试算或未确认的装配不能作现场回读')
        uid=row.get('selected_id')
        if not isinstance(uid,str) or uid not in selected or uid in actual:
            raise ValueError('现场刀具来源不符或不唯一')
        fit=selected[uid]
        physical=fit.machine['tools'][uid]
        plan=holders.validate_binding(fit.assemblies[uid])
        audit,issue=_readback(fit.tool_audit,uid,physical['number'])
        if issue:raise ValueError(issue)
        if (any(row.get(k)!=physical[k] for k in ('manufacturer','model','asset_id','reference'))
                or row.get('holder')!=plan['plan_sha256']
                or row.get('physical_tool_verified',True) is not True
                or any(k in row and row[k]!=uid for k in ('tool_id','source_id'))
                or row.get('assembly_reference',physical['reference'])!=physical['reference']
                or row.get('plan_sha256',row['holder'])!=row['holder']):
            raise ValueError('现场实物、型号或装配身份不符')
        for k,value in (('stickout',physical['stickout']),('reach',physical['reach']),
                        ('diameter',audit['diameter']),('flute',physical['fl'])):
            if not _number(row.get(k)) or row[k]!=value:
                raise ValueError('现场实测尺寸缺失或冲突 '+k)
        if any(k in row and (not _number(row[k]) or row[k]!=physical[key])
               for k,key in (('stickout_mm','stickout'),('reach_mm','reach'),('fl','fl'))):
            raise ValueError('现场悬伸、可达长度或刃长不符')
        if ('holder_readback' in row and not _holder_matches(_holder_profile(plan),row['holder_readback'])):
            raise ValueError('现场刀柄轮廓冲突')
        if (row.get('number_enabled',True) is not True or
                any(type(row.get(k)) is not int or row[k]!=audit[k] for k in _REGISTERS)):
            raise ValueError('现场 T/H/D 缺失或冲突')
        for field in ('registers','operation_registers'):
            if field in row and (not isinstance(row[field],dict) or any(
                    type(row[field].get(k)) is not int or row[field][k]!=audit[f]
                    for k,f in zip(('T','H','D'),_REGISTERS))):
                raise ValueError('现场 T/H/D 回读冲突')
        actual[uid]=row
    if (actual.keys()!=selected.keys() or len({r['asset_id'] for r in rows})!=len(rows)
            or len({r['number'] for r in rows})!=len(rows)):
        raise ValueError('现场实物回读缺刀、复用冲突或重号')
    return actual


def built_tools(rows,mounts):
    """Check all new cutter receipts against independently measured mounts, once per source."""
    if not mounts or not isinstance(rows,(list,tuple)) or not rows:
        raise ValueError('缺少逐刀实际装配或原生建刀回读')
    result={}
    for row in rows:
        uid=row.get('source_id')
        if (uid not in mounts or uid in result or _test_only(row) or type(row.get('tag')) is not int
                or row['tag']<=0 or row.get('physical_tool_verified',True) is not True):
            raise ValueError('生成刀具重复、未核或存在试算刀具')
        mount=mounts[uid]
        assembly=row.get('assembly') or {}
        if (assembly.get('ok') is not True or assembly.get('native_verified') is not True
                or assembly.get('builder_readback_matches') is not True
                or assembly.get('plan_sha256')!=mount['holder']
                or not assembly.get('holder') or any(k in row and row[k]!=mount[k]
                        for k in ('asset_id','manufacturer','model','reference','stickout','reach'))):
            raise ValueError('原生建刀与现场装配回读不符')
        result[uid]=row
    if result.keys()!=mounts.keys() or len({v['tag'] for v in rows})!=len(rows):
        raise ValueError('原生建刀缺失或刀具对象串用')
    return result


class RealToolFit:
    """One resolved metric operation, never a production release.

    machine is the existing preflight input, assemblies is xc_tool_assemblies.
    conditions maps each exact target ID to (reference, metric operation) from
    a checked shop card or product table. Compare a single row as supplied.
    No lookup by name/diameter, material substitution, scaling or interpolation.
    """
    def __init__(self,operation,*,machine=None,assemblies=None,conditions=None,tool_audit=None,
                 operation_readback=None):
        self.operation=operation
        self.machine={} if machine is None else machine
        self.assemblies={} if assemblies is None else assemblies
        self.conditions={} if conditions is None else conditions
        # Optional for catalogue screening. The real selection chain requires the
        # complete T/H/D occupancy and readbacks from WorkbenchToolAudit.inspect.
        self.tool_audit=tool_audit
        self.operation_readback=operation_readback

    def reasons(self,tool,*,required_flute_mm=0.,flat_use=None):
        """PENDING means not established. Both pending and conflicts exclude the candidate."""
        try:
            return self._check(tool,required_flute_mm,flat_use)
        except holders.SourceConflict:
            return ['PHYSICAL_SOURCE_CONFLICT']
        except (KeyError,TypeError,IndexError,AttributeError,ValueError,OverflowError,OSError) as ex:
            return ['INVALID_TOOL_EVIDENCE: '+str(ex)[:100]]

    def _check(self,t,required,flat_use):
        import WorkbenchPreflight as preflight
        uid=t['id']
        if (_test_only(t) or t.get('reasons') or t.get('selected_id',uid)!=uid or
                not re.fullmatch('[0-9a-f]{64}',t['sha256']) or
                uid!='%s:%d:%d'%(t['sha256'],t['index'],t['offset']) or
                t.get('interpretation_units')!='mm'):
            return ['INVALID_SOURCE_TOOL']
        op=self.operation
        if not isinstance(op,dict) or not op:return ['PENDING_OPERATION']
        if _test_only(op) or 'depth_basis' in op:return ['TRIAL_OR_TRAVEL_ONLY']
        if not _metric(op):return ['PENDING_METRIC_FEED']
        if (op.get('tool_id') not in (None,uid) or
                (op.get('source_name') or op.get('tool')) not in (None,t['name'])):
            return ['OPERATION_TOOL_CONFLICT']
        kind=holders.cutter_type(t)
        if kind=='drill' and holes.spot_designation(t['name']):kind='spot'
        if kind not in (*MILL,'drill','spot'):return ['PENDING_SPECIAL_TOOL_PROCESS']
        if not op.get('kind'):return ['PENDING_TOOL_FAMILY']
        if op.get('kind')!=kind:return ['OPERATION_FAMILY_CONFLICT']
        mode=_text(op.get('process_mode'))
        sub=_text(op.get('subtype'))
        drill=kind in ('drill','spot')
        if not mode or not sub:return ['PENDING_PROCESS_MODE']
        if drill:
            modes=('SPOT','SPOT_DRILLING') if kind=='spot' else ('DRILL','DRILLING','DEEP_DRILLING','G83')
            if mode not in modes or sub not in modes:return ['DRILL_USE_CONFLICT']
            if 'G83' in (mode,sub) and op.get('peck_mm') is None:return ['PENDING_PECK_DEPTH']
        else:
            modes={'face':('FACE','FACE_MILLING'),'plunge':('PLUNGE','PLUNGE_MILLING'),
                   None:('SLOT','SLOTTING','SLOT_MILLING','SIDE','SIDE_MILLING','HOLE_MILLING',
                         'CAVITY_MILL','ZLEVEL_PROFILE_STEEP','FLOOR_FINISH','SHALLOW_FINISH')}
            if (mode not in modes[flat_use] or any(v in sub for v in ('DRILL','TAP','THREAD','REAM','BORE'))
                    or re.fullmatch(r'G(?:7[34]|8[1-9])',sub)
                    or any(sub in group and mode not in group for group in (
                        modes['face'],modes['plunge'],('SLOT','SLOTTING','SLOT_MILLING'),('SIDE','SIDE_MILLING')))
                    or any(t['fields'][k]['value']!=0. for k in ('248','250'))):
                return ['MILL_USE_CONFLICT']
            if kind=='flat' and not flat_use and mills.side_mill_issue(t['name'],t['dimensions_mm']['D']):
                return ['SPECIAL_CUTTER_USE_CONFLICT']
        dim=t['dimensions_mm']
        values=dict(d=dim['D'],fl=dim['FL'],length=dim['L'],radius=dim['R'],
                    flutes=t['fields']['2B8']['value'])
        if drill:
            values['point_angle']=t['fields']['230']['value']
            if kind=='drill':
                holes.check_drill_label(t['name'].removesuffix('合金钻'),dim['D'])
                if op.get('hole_diameter') is None:return ['PENDING_HOLE_DIAMETER']
                if not _number(op['hole_diameter']) or abs(op['hole_diameter']-dim['D'])>1.e-6:
                    return ['DRILL_DIAMETER_CONFLICT']
        for key,value in values.items():
            if op.get(key) is not None and (not _number(op[key]) or op[key]!=value):
                return ['OPERATION_GEOMETRY_CONFLICT: '+key]
        if op.get('depth') is None:return ['PENDING_CUT_DEPTH']
        if not _number(op['depth']) or op['depth']<=0 or not _number(required) or required<0:
            return ['INVALID_CUT_DEPTH']
        travel=max(op['depth'],required)
        if travel>dim['FL']:return ['FLUTE_LENGTH_BELOW_REQUIRED']
        physical=self.machine.get('tools',{}).get(uid)
        if not physical or physical.get('verified') is not True:return ['PENDING_PHYSICAL_TOOL']
        if _test_only(physical) or physical.get('tool_id',uid)!=uid:return ['PHYSICAL_TOOL_CONFLICT']
        if 'fl' in physical and physical['fl'] is None:return ['PENDING_PHYSICAL_FLUTE']
        if any(k in physical and (not _number(physical[k]) or physical[k]!=v) for k,v in values.items()):
            return ['PHYSICAL_GEOMETRY_CONFLICT']
        for key in ('stickout','reach','tool_rpm_max'):
            if physical.get(key) is None:return ['PENDING_'+key.upper()]
            if not _number(physical[key]) or physical[key]<=0:return ['INVALID_'+key.upper()]
        stick=physical['stickout']
        if not dim['FL']<=stick<dim['L']:return ['STICKOUT_OUTSIDE_CLAMPING_RANGE']
        if not travel<=physical['reach']<=stick:return ['INSUFFICIENT_OR_CONFLICTING_REACH']
        if not drill and op.get('ramp_deg') and physical.get('ramp_max') is None:
            return ['PENDING_RAMP_LIMIT']
        if any(self.machine.get(k) is None for k in ('rpm_max','feed_max')):
            return ['PENDING_MACHINE_LIMITS']
        record=dict(op,tool_id=uid,tool=t['name'],**values)
        result=preflight.check(record,machine=self.machine)
        if result['errors']:return ['PREFLIGHT: '+msg for msg in result['errors']]
        record=result['items'][0]['record']
        bound=self.assemblies.get(uid)
        if not bound or evidence_issue(bound.get('reference')):return ['PENDING_HOLDER_EVIDENCE']
        source=bound['tool']['source']
        if (_test_only(bound) or bound.get('schema')!='xcwb.holder_binding/1.0'
                or source['sha256']!=t['sha256'] or Path(source['path']).resolve()!=Path(t['source']).resolve()
                or bound['tool']!=holders.holder_tool(source,dict(t,selected_id=uid))
                or bound['request']['stickout_mm']!=stick):
            return ['HOLDER_BINDING_CONFLICT']
        plan=holders.validate_binding(bound)
        if not plan['holder_sections'] or 'gripper' not in plan['selected']:
            return ['PENDING_HOLDER_PROFILE']
        issues=self._condition(uid,record,values,drill)
        if issues:return issues
        if self.tool_audit is not None or any(k in physical for k in ('asset_id','model','number')):
            return self._mounted(t,physical,bound,values)
        return []

    def _mounted(self,t,physical,bound,values):
        """Link a measured asset and a single product card to its exact loaded cutter.

        An NX register is mutable. Neither a matching T number nor the catalogue
        designation identifies the asset. This path mirrors the standalone audit
        contract where T, H and D must coincide, without assigning new numbers.
        """
        uid=t['id']
        point=self.conditions[uid][1]
        import WorkbenchStrategy as strategy,WorkbenchXctool as xc,xc_part_process_config as cfg
        source=bound['tool']['source']
        key=source.get('selection_key')
        refs=[xc.item(cfg,'tool_library',key)] if key else xc.choices(cfg,'tool_library')
        if not any(strategy._same_source(source,r) for r in refs):return ['PHYSICAL_SOURCE_CONFLICT']
        if any(k in row and row[k]!=uid for row in (physical,point,self.operation)
               for k in ('source_id','selected_id')):
            return ['PHYSICAL_SOURCE_CONFLICT']
        for key in ('manufacturer','model','asset_id','reference'):
            value=physical.get(key)
            if evidence_issue(value):return ['PENDING_PHYSICAL_'+key.upper()]
            if key in ('manufacturer','model') and evidence_issue(point.get(key)):
                return ['PENDING_CONDITION_'+key.upper()]
            if key=='reference':
                if value!=bound['reference']:return ['PHYSICAL_ASSEMBLY_CONFLICT']
            elif any(key in row and row[key]!=value for row in (point,self.operation)):
                return ['PHYSICAL_IDENTITY_CONFLICT: '+key]
        if (any(_text(physical[k]) in (_text(t['name']),_text(uid)) for k in ('asset_id','model'))
                or _text(physical['asset_id'])==_text(physical['model'])):
            return ['PENDING_INDEPENDENT_TOOL_IDENTITY']
        if physical.get('fl') is None:return ['PENDING_PHYSICAL_FLUTE']
        for other,item in self.machine['tools'].items():
            if other==uid:continue
            if item.get('asset_id')==physical['asset_id']:return ['PHYSICAL_ASSET_CONFLICT']
            if physical.get('number') is not None and item.get('number')==physical['number']:
                return ['TOOL_NUMBER_CONFLICT']
        if not isinstance(self.tool_audit,(list,tuple)) or not self.tool_audit:
            return ['PENDING_TOOL_AUDIT']
        number=physical.get('number')
        if number is None:return ['PENDING_TOOL_NUMBER']
        if type(number) is not int or number<=0:return ['INVALID_TOOL_NUMBER']
        match,error=_readback(self.tool_audit,uid,number)
        if error:return [error]
        for source in (physical,self.operation,point,match):
            if source.get('physical_tool_verified',True) is not True:return ['PENDING_PHYSICAL_TOOL']
            if ('holder_readback' in source and not _holder_matches(
                    _holder_profile(bound['plan']),source['holder_readback'])):
                return ['HOLDER_READBACK_CONFLICT']
            for field,key in (('stickout','stickout'),('stickout_mm','stickout'),
                              ('reach','reach'),('reach_mm','reach')):
                if field not in source:continue
                if source[field] is None:return ['PENDING_'+key.upper()]
                if not _number(source[field]) or source[field]!=physical[key]:
                    return ['MEASURED_ASSEMBLY_CONFLICT: '+field]
            if (source.get('assembly_reference',bound['reference'])!=bound['reference']
                    or source.get('plan_sha256',bound['plan']['plan_sha256'])!=bound['plan']['plan_sha256']):
                return ['PHYSICAL_ASSEMBLY_CONFLICT']
            if (source.get('number_enabled',True) is not True or
                    any(k in source and (type(source[k]) is not int or source[k]!=number) for k in _REGISTERS)):
                return ['TOOL_REGISTER_CONFLICT']
            for field in ('registers','operation_registers'):
                if field in source and any(type(source[field].get(k)) is not int or source[field][k]!=number
                                           for k in ('T','H','D')):
                    return ['TOOL_REGISTER_CONFLICT']
        if (_test_only(match) or match.get('holder')!=bound['plan']['plan_sha256']
                or match.get('reference',bound['reference'])!=bound['reference']
                or match.get('source_id',uid)!=uid or match.get('tool_id',uid)!=uid
                or any(k in match and match[k]!=physical[k] for k in ('manufacturer','model','asset_id'))):
            return ['TOOL_READBACK_CONFLICT']
        for field,key in (('flute','fl'),('diameter','d'),('radius','radius'),('length','length'),('flutes','flutes')):
            if match.get(field) is None:return ['PENDING_READBACK_'+field.upper()]
            if not _number(match[field]) or match[field]!=values[key]:return ['TOOL_READBACK_CONFLICT: '+field]
        return []

    def _condition(self,uid,record,values,drill):
        import WorkbenchPreflight as preflight
        item=self.conditions.get(uid)
        if not item:return ['PENDING_CUTTING_CONDITION']
        reference,point=item
        if evidence_issue(reference) or _test_only(point) or 'depth_basis' in point:return ['PENDING_CONDITION_SOURCE']
        if not _metric(point):return ['PENDING_METRIC_FEED']
        if (point.get('tool_id')!=uid or point.get('kind')!=record['kind']
                or (point.get('source_name') or point.get('tool')) not in (None,record['tool'])):
            return ['CONDITION_TOOL_CONFLICT']
        for key in ('material','coolant','process_mode','subtype','heat_treatment'):
            left,right=_text(record.get(key)),_text(point.get(key))
            if key=='heat_treatment' and not left and not right:continue
            if not left or not right or evidence_issue(left) or evidence_issue(right):
                return ['PENDING_'+key.upper()]
            if left!=right:return ['CONDITION_CONFLICT: '+key]
        if _text(record['coolant'])=='OFF':return ['PENDING_COOLANT']
        scales=('hardness_hb','hardness_hrc')
        hardness=[k for k in scales if record.get(k) is not None]
        if not hardness:return ['PENDING_HARDNESS']
        if len(hardness)!=1 or hardness!=[k for k in scales if point.get(k) is not None]:
            return ['HARDNESS_SCALE_CONFLICT']
        keys=[*values,*hardness,'stickout','depth','rpm','feed']
        if not drill:keys.extend(('stepdown','stepover','ramp_deg'))
        for k in ('peck_mm','approach_feed','engage_feed','retract_feed','step_feed','departure_feed','traverse_feed'):
            if point.get(k) is not None or record.get(k) is not None:keys.append(k)
        for key in keys:
            a,b=record.get(key),point.get(key)
            if a is None or b is None:return ['PENDING_CONDITION: '+key]
            if not _number(a) or not _number(b) or a!=b:return ['CONDITION_CONFLICT: '+key]
        # Explicit limits or context on the source card must not disappear
        # simply because the requested nominal values match.
        errors=preflight.check(dict(point,name=record['name']),machine=self.machine)['errors']
        if errors:return ['CONDITION_CONFLICT: '+s for s in errors]
        return []

    def references(self,uid):
        bound=self.assemblies[uid]
        ref='工况 %s，装配 %s #%s'%(self.conditions[uid][0],bound['reference'],bound['plan']['plan_sha256'])
        if self.tool_audit is not None:
            item=self.machine['tools'][uid]
            ref+='，%s %s，实物 %s，T/H/D %d'%(item['manufacturer'],item['model'],item['asset_id'],item['number'])
        return ref


class Index:
    """Resolve each distinct name once against one file. Never mix catalogue versions."""
    def __init__(self,ref,*,catalog=None):
        if catalog is not None and catalog.lib.ref!=ref:raise ValueError('刀库索引来源不符')
        self.lib=ct.Library(dict(ref)) if catalog is None else catalog.lib
        self.cache={}
        self.results={}
        self._equivalents=catalog

    @classmethod
    def from_catalog(cls,catalog):
        """Share the already parsed, hash-checked snapshot with a CutterMap."""
        return cls(catalog.lib.ref,catalog=catalog)

    def resolve(self,name):
        if name not in self.cache:
            self.cache[name]=self.lib._read(self.lib.named[name][0],browse=True)
        return self.cache[name]

    def check(self,role,f,*,real_fit=None,donor=None,equivalent=None):
        """Keep the cheap CSV cache separate from per-operation and cross-library evidence.

        For a transfer pass the original CSV fields, donor Index and the original
        CutterMap proof. Never reuse the donor's holder or cutting conditions.
        """
        if real_fit is not None or donor is not None or equivalent is not None:
            try:
                name=f['tool_name']
                if donor is not None or equivalent is not None:
                    if not isinstance(donor,Index) or not isinstance(equivalent,dict):
                        return ('invalid','缺少原刀库或完整等效刀证据')
                    if donor.check(role,f)[0]!='named':
                        return ('invalid','原表刀型或用途不符')
                    proof=self.transfer(donor,name)
                    if proof!=equivalent or not all(_number(x) for x in equivalent['dimensions'].values()):
                        return ('invalid','原刀与目标刀的等效证据不符')
                    name=proof['target_name']
                status,note=self.check(role,dict(f,tool_name=name))
                if status!='named':return (status,note) if status!='auto' else ('unknown','尚未绑定实刀')
                if real_fit is None:return ('unknown','等效记录已核，实刀、刀柄和工况待核')
                if not isinstance(real_fit,RealToolFit):return ('invalid','实刀核对输入无效')
                self._unchanged()
                t=self.lib.read(name)
                if f.get('subtype') and f['subtype']!=real_fit.operation.get('subtype'):
                    return ('invalid','原表与待核工序类型不符')
                # Positive frame S/F are literal. Never read a sentinel, a
                # percent stepover or a tapping feed as an ordinary mm value.
                if role=='frame':
                    for field,key in (('spindle_rpm','rpm'),('cut_feed','feed'),('depth_per_cut','stepdown')):
                        if field not in f:continue
                        value=float(f[field])
                        if (isinstance(f[field],bool) or not math.isfinite(value)
                                or (value!=(-2. if field=='depth_per_cut' else -1.)
                                    and (value<=0 or value!=real_fit.operation.get(key)))):
                            return ('invalid','原表与待核工况不符 '+field)
                issues=real_fit.reasons(t)
                if issues:
                    return ('unknown' if all(s.startswith('PENDING_') for s in issues) else 'invalid',' / '.join(issues))
                return ('named','实刀候选仍需原生及现场验证 · '+real_fit.references(t['id']))
            except (KeyError,ValueError,TypeError,IndexError,AttributeError,OSError,OverflowError) as ex:
                return ('invalid','实刀或等效证据无效 '+str(ex)[:80])
        key=(role,f['process_type'],f['tool_name'])
        if key not in self.results:self.results[key]=self._check(*key)
        return self.results[key]

    def _unchanged(self):
        if hashlib.sha256(Path(self.lib.path).read_bytes()).hexdigest()!=self.lib.ref['sha256']:
            raise ValueError('原刀库内容已变化')

    def transfer(self,donor,name):
        """Replay the existing full-field proof for any two indexed catalogues."""
        import WorkbenchStrategy as strategy
        for index in (donor,self):
            index._unchanged()
            if index._equivalents is None:index._equivalents=strategy.Equivalents(index.lib)
        return strategy.prove(donor._equivalents,self._equivalents,name,donor.lib.ref['name'])

    def _check(self,role,process,name):
        if name.startswith('{自动'):return ('auto','按特征选刀')
        records=self.lib.named.get(name,())
        if not records:
            aliases=[k for k in self.lib.named if k.casefold()==name.casefold()]
            if len(aliases)==1 and len(self.lib.named[aliases[0]])==1:
                return ('case','仅大小写相近 '+aliases[0]+'，未代用')
            return ('missing','当前库缺刀')
        if len(records)!=1:
            ids=' / '.join('#%d'%(r['index']+1) for r in records[:3])
            return ('duplicate','同名记录不唯一 '+ids)
        try:t=self.resolve(name)
        except (ValueError,TypeError,KeyError,IndexError) as ex:return ('invalid','原库数据待核对 '+str(ex)[:58])
        kind=holders.cutter_type(t)
        allowed=families(role,process)
        if not allowed:return ('unknown','尚未验证此工序的刀型')
        if kind not in allowed:
            return ('family','需要'+'/'.join(holders.LABELS[k] for k in allowed)+'，原库为'+holders.LABELS.get(kind,'未知'))
        if kind=='tap' and set(t['reasons'])<=set(('TAP_NOMINAL_DIAMETER_NOT_ESTABLISHED','MISSING_THREAD_PITCH')):
            return ('intent','丝锥需指定螺纹参数')
        if t['reasons']:return ('invalid','原刀具几何待核对')
        if kind=='thread_mill':return ('intent','螺纹铣刀需核对牙型和螺距')
        if kind=='drill':
            try:holes.check_drill_label(t['name'],t['dimensions_mm']['D'])
            except ValueError:return ('invalid','钻头刀名与库内直径冲突')
            spot=holes.spot_designation(name)
            if process=='11':
                if not (spot and t['codes']==[0,2,0] and t['fields']['230']['value']==90.):
                    return ('role','原表点孔刀用途未确认')
            elif spot:return ('role','点孔刀不能用于普通深钻')
        if kind=='flat':
            category=records[0]['category_text']['value']
            reason=mills.side_mill_issue(name,t['dimensions_mm']['D'],category)
            if reason:
                # The hole demo explicitly requests PD16 / PD25 in cylinder milling.
                # Other operations must not inherit this named exception.
                if (role=='hole' and process=='13' and name in ('PD16','PD25')
                    and reason=='FACE_CUTTER_ONLY' and category=='1面刀' and
                    t['dimensions_mm']['D']==float(name[2:])):
                    return ('named','原表指名面刀，仍需核对下刀空间')
                return ('role','专用刀或刀名与用途不符')
        return ('named','刀名与刀型相符')

    def counts(self,role,rows):
        return Counter(self.check(role,r['fields'])[0]for r in rows)


def selected_summary(c,state):
    """Short UI receipt for the current three templates. Keep the original selection on failure."""
    import WorkbenchXctool as xc
    import WorkbenchMatch as mt
    import WorkbenchCsv as binding
    errors=(ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError)
    try:
        ref=xc.selected_item(c,state,'tool_library')
        index=Index(ref)
    except errors as ex:return ['无法核对刀库 '+str(ex)[:70]]
    lines=['按当前刀库核对原表。仅检查刀名、刀型和用途，刀长及加工条件另验。']
    for role in ('shape','frame','hole'):
        label=xc.ROLES[role]
        try:
            table_ref=xc.selected_item(c,state,role)
            table=mt.source_table(role,table_ref)
            rows=list(binding.validate_rows(table_ref,table,mt.checked(table_ref)).values())
            counts=index.counts(role,rows)
            invalid=len(rows)-sum(counts[key]for key in ('named','auto','intent'))
            lines.append('%s · %s · 指名相符 %d/%d · 自动 %d · 螺纹待核 %d · 其他待核 %d'%(
                label,table_ref['name'],counts['named'],len(rows),counts['auto'],counts['intent'],invalid))
            if invalid:
                samples=[]
                for r in rows:
                    status,note=index.check(role,r['fields'])
                    if status not in ('named','auto','intent'):
                        msg=r['fields']['tool_name']+' '+note
                        if msg not in samples:samples.append(msg)
                    if len(samples)==2:break
                lines.append(label+'待核示例 · '+' / '.join(samples))
        except errors as ex:lines.append(label+'未核对 · '+str(ex)[:70])
    try:
        if xc.selected_item(c,state,'tool_library')!=ref:return ['核对期间刀库已变化，请重新选择']
    except errors as ex:return ['刀库未核对 · '+str(ex)[:70]]
    return lines
