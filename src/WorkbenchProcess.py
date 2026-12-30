"""Native operation titles and read-only metric process evidence, independent of NX path validity."""
import hashlib
import json
import math
import re
from collections import Counter
from html import escape
from pathlib import Path

import WorkbenchLabels as labels
import WorkbenchNativeEvidence as evidence
import WorkbenchNcm as ncm

ID='XC_PROCESS_ID'
TRIAL='XC_TRIAL_ONLY'


def attr(obj,key):
    try:return obj.GetStringUserAttribute(key,-1)
    except Exception:return ''


def identity(op):
    return attr(op,ID) or op.Name


def check_post_markers(ops):
    """Presence alone blocks output, even for empty or non-string attributes."""
    for op in ops:
        try:
            marked=any(a.Title in (ID,TRIAL) for a in op.GetUserAttributes() if a is not None)
        except Exception as exc:
            raise ValueError('工序试算标记读取失败，禁止输出 NC。请核对 NX 工序属性。') from exc
        if marked:
            raise ValueError('含未放行的仿真工序，禁止输出 NC。请先进入工艺优化 → 复核工序参数')


def verify_trial(op,key):
    """Read both values directly. A display name is never trial identity."""
    try:
        logical=op.GetStringUserAttribute(ID,-1)
        trial=op.GetStringUserAttribute(TRIAL,-1)
    except Exception as exc:
        raise ValueError('工序标识或试算标记读取失败 '+key) from exc
    if logical!=key or trial!='REVIEW':
        raise ValueError('工序标识或试算标记回读不一致 '+key)


def _serial(en,zh,seq,key):
    suffix='_%02d'%seq
    limit=31-len((suffix+'（'+zh).encode('utf8'))
    if limit<1:raise ValueError('工序名超出 NX 长度限制 '+key)
    return en[:limit]+suffix+'（'+zh


def titles(names,entries,state,occupied=(),*,reserved=None):
    if len(names)!=len(set(names)):raise ValueError('工序键重复')
    base={k:labels.operation(k,entries.get(k,{}),state) for k in names}
    counts=Counter(x.upper() for x in base.values())
    used={n.strip().upper() for n in occupied}
    # Preserve the preview slots even when IPW removes a preceding candidate.
    # Reservations never add an omitted step to the actual operation vector.
    for key,title in (reserved or {}).items():
        if title.upper() in used:raise ValueError('条件工序候选名已占用 '+key)
        used.add(title.upper())
        prefix,_,zh=title.partition('（')
        suffix=re.fullmatch(r'(.+)_([0-9]{2,})',prefix)
        if suffix:
            # A retained non-conditional step of the same role was numbered too.
            counts[suffix[1]+'（'+zh]+=1
        if key not in base:continue
        role=base[key].upper()
        en,_,cn=role.partition('（')
        if title!=role and not (suffix and int(suffix[2])>0 and
                                 title==_serial(en,cn,int(suffix[2]),key)):
            raise ValueError('条件工序候选名与实际加工用途不符 '+key)
    last={}
    result={}
    for key,name in base.items():
        if reserved and key in reserved:
            result[key]=reserved[key]
            continue
        en,sep,zh=name.partition('（')
        if not sep or not zh.endswith('）'):raise ValueError('缺少工序双语名称 '+key)
        # UF OBJ preserves full-width punctuation. Keep English in NX's native case.
        en=en.upper()
        key_name=en+sep+zh
        candidate=key_name
        seq=last.get(key_name,0)
        # A repeated suffix must fit the 31-byte CAM name budget too.
        # Keep the Chinese role and the complete serial on large patterns.
        while candidate in used or (candidate==key_name and counts[key_name]>1):
            seq+=1
            candidate=_serial(en,zh,seq,key)
        last[key_name]=seq
        used.add(candidate)
        result[key]=candidate
    return result


def _value(o,path):
    try:
        for a in path.split('.'):o=getattr(o,a)
        if hasattr(o,'Value'):o=o.Value
        if isinstance(o,(float,int)) and math.isfinite(o):return o
    except Exception:pass
    return None


def _finite(v):
    if isinstance(v,float) and not math.isfinite(v):return str(v)
    if isinstance(v,(tuple,list)):return [_finite(x) for x in v]
    if isinstance(v,(bool,int,float,str)):return v
    return str(v)


def inventory(param,tag,cache):
    """uf_param.h enum. No attempts to dereference arbitrary pointers or opaque UDEs."""
    readers={0:'AskLogicalValue',3:'AskIntValue',6:'AskDoubleValue',9:'AskTagValue',
             10:'AskStrValue',11:'Ask2dValue',12:'Ask3dValue',13:'AskDoubleVla',14:'AskIntVla',15:'AskTagVla',
             16:'AskDoubleValue',17:'Ask2dValue',18:'Ask3dValue'}
    try:ids=param.AskRequiredParams(tag)[1]
    except Exception:return [],'NX 未返回参数清单'
    try:inherited=set(param.AskInheritedParams(tag)[1])
    except Exception:inherited=None
    items=[]
    for index in dict.fromkeys(ids):
        q={'id':index,'inherited':None if inherited is None else index in inherited}
        items.append(q)
        try:
            if index not in cache:
                a=param.AskParamAttributes(index)
                cache[index]=(a.Name,int(str(a.Type)))
            name,kind=cache[index]
            q.update(name=name,type=kind)
            if kind in readers:q['value']=_finite(getattr(param,readers[kind])(tag,index))
            else:q['pending']='复合或内部参数'
        except Exception:q['pending']='无法独立回读'
    return items,'' if items else 'NX 参数清单为空'


def _flat_drill_source(record,state,plan):
    """Do not infer a drill from the operation name when a flat mill is proven."""
    import WorkbenchCsvTools as tools
    try:
        uid=record['tool_id']
        library=plan['process_lookup']['tool_library']
        if not uid or library!=plan['workbench_binding']['resources']['tool_library']:return False
        saved,=[v for v in state['tools'] if v['source_id']==uid]
        evidence=saved['source_metadata']
        if (saved.get('catalog') or evidence['source_id']!=uid or saved['name']!=record['tool']
                or saved['source_name']!=record['source_name'] or record['radius']!=0.):return False
        tool=tools.Library(library).read_source(uid)
        if (tool['sourcekind']!='flat' or tool['reasons'] or tool['selected_id']!=uid
                or tool['name']!=record['source_name']):return False
        dims=tool['dimensions_mm']
        params=saved['parameters']
        return (record['d']==params['TlDiameterBuilder']==dims['D']>0.
                and record['fl']==params['TlFluteLnBuilder']==dims['FL']>0.
                and record['length']==params['TlHeightBuilder']==dims['L']>=dims['FL']
                and record['radius']==params['TlCor1RadBuilder']==dims['R']
                and record['flutes']==params['TlNumFlutesBuilder']==evidence['flute_count']
                    ==tool['fields']['2B8']['value']>0)
    except (ValueError,TypeError,KeyError,IndexError,OSError,AttributeError):
        return False


def _cylinder_stock(builder,record):
    # CylinderMillingBuilder uses CuttingParameters. The general milling
    # CutParameters.WallStock/FloorStock are not authoritative for this type.
    record.pop('wall_stock',None)
    record.pop('floor_stock',None)
    observed={}
    for key,field in (('wall_stock','PartStock'),('floor_stock','BottomStock')):
        value=_value(builder,'CuttingParameters.'+field)
        if value is None or isinstance(value,bool):raise ValueError('孔铣余量无法回读 '+field)
        observed[key]=value
    record.update(observed)


def _shoulder_spiral(b,nx,raw,state,r):
    """Only the indexed pilot adapter explicitly sets this Spiral layer limit."""
    routes=[v for v in state.get('multiside',{}).get('port_routes',{}).values()
            if v.get('shoulder_op')==r['name'] and v.get('seat_plan',{}).get('pattern')=='Spiral']
    if not routes:return False
    route,=routes
    limit=route['seat_plan']['layer_limit_mm']
    value=_value(b,'AxialDistance')
    if (r.get('tool_id')!=route['mill'] or b.CutPattern!=nx.CAM.CylinderMillingBuilder.CutPatternTypes.Spiral
            or b.AxialStepover.StepoverType!=nx.CAM.StepoverBuilder.StepoverTypes.Constant
            or b.DepthPerRevolution!=nx.CAM.CylinderMillingBuilder.DepthPerRevolutionTypes.RampAngle
            or any(type(raw.get(k)) is not int or raw[k]!=v for k,v in ((300,10),(7236,6),(7450,1)))
            or type(value) not in (float,int) or type(limit) not in (float,int) or not 0.<limit<math.inf
            or not math.isclose(value,limit,rel_tol=0.,abs_tol=1.e-6)):
        raise ValueError('台肩显式分层上限、前置钻孔路线或切削方式变化')
    r.update(stepdown=value,ramp_deg=_value(b,'RampAngle'),ramp_source='孔铣每转坡角设置')
    return True


def _inherited_bore(b,nx,raw,rows,state,plan,r):
    """Bind a CSV bore to the current NX driver, including a prior local floor."""
    steps=(state.get('csv_frame') or {}).get('steps',[])
    matches=[ev for ev in steps if ev.get('name')==r['name']]
    extra=[ev for ev in state.get('auxiliary',[]) if ev.get('name')==r['name']
           and ev.get('derived_from') and 'inherited' in ev]
    if extra:
        from WorkbenchBoreFinish import _source
        parent=_source(state)
        child,=extra
        if (matches or child.get('source',parent['source'])!=parent['source'] or
                child['derived_from']!=parent['name'] or child['parent_clsf_sha256']!=parent['clsf_sha256'] or
                any(child[k]!=parent[k] for k in ('builder','feature','tool','segment','geom_tags',
                                                 'depth_control','prior','inherited'))):
            raise ValueError('孔壁精修与原表末道不符')
        matches=[dict(child,source=parent['source'])]
    if not any('inherited' in ev for ev in matches):return False
    import WorkbenchCsvBores as bores
    import WorkbenchCsvMilling as milling
    from WorkbenchVariableRead import cylinder_axis
    ev,=matches
    source=ev['source']
    if (source['process_type']!='13' or source['nx_builder']!=r['builder'] or
            source['subtype']!=r['subtype'] or ev['tool']!=r['tool_id']):
        raise ValueError('孔铣工序或刀具来源不一致')
    axial,=[p['effective'] for p in rows if p['id']==7247]
    mode,ap=cylinder_axis(b,nx,raw,axial)
    actual,faces=milling.readback(b,nx,ev)
    if (not faces or len(set(faces))!=len(ev['hole']['tags']) or
            not all(type(raw.get(k)) in (int,float) and
                    math.isclose(raw[k],actual[field],rel_tol=0.,abs_tol=1.e-6)
                    for k,field in ((265,'side_stock'),(264,'floor_stock'),
                                    (7222,'top_offset'),(7224,'bottom_offset')))):
        raise ValueError('孔铣区域、偏置或余量未核实')
    bores.verify_depth(plan,ev)
    if mode=='LevelCount':
        ordered=[v['name'] for v in steps]
        if (len(set(ordered))!=len(ordered) or not ev.get('entry_from_rough') or
                type(actual.get('level_count')) is not int or actual['level_count']!=1 or
                not math.isclose(ev['hole']['depth'],ap,rel_tol=0.,abs_tol=1.e-6)):
            raise ValueError('清底单层局部深度不符')
        if ev['retained']:
            bores.verify_preceding(ev,{v['name']:v for v in steps},ordered)
        else:
            # The CSV feature commits all its operations together. While the
            # floor is being checked, roughing has an independent replay and
            # levels, but neither operation is marked retained yet.
            if ev['retained'] is not False or len(steps)<2 or steps[-1] is not ev:
                raise ValueError('清底前序尚无完整回放')
            previous=steps[-2]
            item,=[it for it in plan['process_lookup']['items'] if it['feature_id']==ev['feature']]
            trial=dict(ev)
            depth=bores.local_depth(item,trial,[previous])
            if (trial['entry_from_rough']!=ev['entry_from_rough'] or
                    not math.isclose(ap,depth,rel_tol=0.,abs_tol=1.e-6) or
                    not math.isclose(ev['floor_origin'][2],min(previous['levels_mm']),rel_tol=0.,abs_tol=.0003)):
                raise ValueError('清底局部深度与前序粗铣不符')
    elif not math.isclose(ap,actual['depth_per_cut'],rel_tol=0.,abs_tol=1.e-6):
        raise ValueError('孔铣切深驱动与原表回读不符')
    # Retain full feature depth for reach checks. A nominal layer limit, a
    # local finish pass and a helix pitch must never stand in for that depth.
    r.update(axial_mode=mode,stepdown=ap,depth=ev['segment']['depth'],
             hole_diameter=ev['segment']['diameter'])
    return True


def _d12_step(op,state,plan,key):
    """Resolve the same source row before calculation, after it and after a rename."""
    steps=(state.get('csv_frame') or {}).get('steps',[])
    if not steps:return None
    import WorkbenchCsvBoreMill as bm
    matches=[v for v in steps if v.get('name')==key]
    table=attr(op,'XC_CSV_TABLE')
    line=attr(op,'XC_CSV_LINE')
    if (table not in bm.PROFILES or line not in {str(i) for i in bm.PROFILES[table]}) and not any(
            (v.get('source') or {}).get('line') in bm.PROFILES.get((v.get('source') or {}).get('csv_sha256'),{})
            for v in matches):return None
    if len(matches)!=1:raise ValueError('D12 工序来源缺失或重复 '+key)
    ev,=matches
    a=ev['source']
    uid=bm.uid(a)
    frames=[v for v in plan['process_lookup']['items'] if v['feature_id']==ev['feature']]
    if (len(frames)!=1 or not bm.valid(frames[0]) or a not in frames[0]['stages'] or
            uid!=ev['tool'] or ev.get('derived_from') or 'equivalent' in a or
            any(attr(op,'XC_CSV_'+k)!=v for k,v in (
                ('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
                ('TEMPLATE',a['native_sha256']),('FEATURE',ev['feature']),('TOOL',uid)))):
        raise ValueError('D12 原表、加工特征或刀具来源不符 '+key)
    dims=frames[0]['dimensions']
    cylinder,=dims['axial_segments']
    bore=ev['segment'] if a['process_type']=='13' else ev['cycle_origin']
    if (bore['face_tag']!=cylinder['face_tag'] or [bore['rim']]!=dims['cone_face_tags'] or
            not bm.same(bore['axis'],[0.,0.,1.]) or
            not bm.same([bore['diameter'],bore['center'][2]-bore['depth']],
                        [cylinder['diameter'],cylinder['bottom_z']])):
        raise ValueError('D12 孔口、孔轴或孔深与特征不符 '+key)
    return ev


def _d12_tool(uf,tool,state,ev,r):
    """The same 45-degree mill can spot and chamfer. Neither role implies a drill point."""
    import WorkbenchCsvBoreMill as bm
    a=ev['source']
    uid=bm.uid(a)
    saved,=[v for v in state['tools'] if v['source_id']==uid]
    proof=saved['tool_check']
    line=a['line']
    cone=line==512 or (line==508 and a['csv_sha256'] not in bm.STEEL)
    types=(1,5) if cone else {508:(2,4),509:(2,0),510:(1,1),511:(1,1)}[line]
    if (not uid==ev['tool']==r['tool_id']==proof['selected_id'] or saved['name']!=r['tool'] or
            tuple(uf.Cutter.AskTypeAndSubtype(tool.Tag))!=types or tuple(proof['codes'])!=types or
            not all(math.isclose(r[k],proof[name],rel_tol=0.,abs_tol=1.e-6) for k,name in (
                ('d','diameter'),('fl','flute'),('length','length'),('radius','radius'),('flutes','flutes')))):
        raise ValueError('D12 刀具标识、刀型或尺寸已变化')
    if cone:
        angle=math.degrees(uf.Param.AskDoubleValue(tool.Tag,1003))
        width=uf.Param.AskDoubleValue(tool.Tag,7357)
        if (not saved.get('chamfer_45') or saved['parameters']['TlTaperAngBuilder']!=45. or
                not abs(angle-45.)<1.e-6 or not abs(width-3.)<1.e-6 or
                (r['d'],r['length'],r['fl'],r['radius'])!=(6.,75.,3.,0.)):
            raise ValueError('D12 孔口锥刀角度或尺寸不符')
        r.pop('point_angle',None)
        r.update(taper_angle_deg=angle,chamfer_width_mm=width)
    elif line in (508,509):
        if not abs(r['point_angle']-(90. if line==508 else 120.))<1.e-6:
            raise ValueError('D12 钻尖角度不符')
    r['kind']={'11':'spot','12':'drill','13':'flat','18':'chamfer'}[a['process_type']]


def _d12_milling(b,nx,ev,r):
    """Exclude the dormant stepover/pitch field from the effective stepdown."""
    import WorkbenchCsvMilling as milling
    mode={510:'AxialDistance',511:'AxialStepover'}[ev['source']['line']]
    if ev.get('depth_control')!=mode or 'inherited' in ev:
        raise ValueError('D12 原表孔铣轴向控制不符')
    # The normal CSV reopening check reads the active control on the live
    # builder, comparing cut pattern, programmed distances and hole geometry.
    actual,faces=milling.readback(b,nx,ev)
    segment=ev['segment']
    expected=(segment['diameter']-2.*actual['side_stock'],segment['depth']-actual['floor_stock'])
    # New NX sessions can reassign face tags. The source and current hole must
    # both cover three faces. Compare the effective diameter and depth as well.
    if (len(set(faces))!=3 or len(faces)!=3 or
            any(not math.isclose(v,live,rel_tol=0.,abs_tol=1.e-5) or
                not math.isclose(v,saved,rel_tol=0.,abs_tol=1.e-5)
                for v,live,saved in zip(expected,(ev['hole']['diameter'],ev['hole']['depth']),
                                        (ev['effective']['target_diameter'],ev['effective']['target_depth'])))):
        raise ValueError('D12 孔壁、孔底或有效尺寸不符')
    r.update(stepdown=actual['depth_per_cut'],wall_stock=actual['side_stock'],
             floor_stock=actual['floor_stock'],axial_mode=mode)
    if mode=='AxialDistance':
        from WorkbenchProcessLimits import internal_helix
        r.update(internal_helix(expected[0],r['d'],r['stepdown']))


def _d12_cycle(op,nx,ev,r,cache):
    """Re-read the committed cycle only after closing the inspection builder."""
    import WorkbenchCsvCycles as cycles
    a=ev['source']
    origin=ev['cycle_origin']
    t=cycles.target(origin,a)
    ptp=None
    if t is not None:
        import xc_hole_source_native as hole
        if 'd12_ptp' not in cache:cache['d12_ptp']=hole.Legacy450(nx.Session.GetSession())
        ptp=cache['d12_ptp']
    actual=cycles.readback(op,nx,ev,t or origin,ptp)
    if actual!=ev['actual'] or t!=ev.get('segment'):
        raise ValueError('D12 原孔循环参数或孔段不符')
    r.pop('stepdown',None)
    r.pop('axial_step',None)
    r['hole_diameter']=origin['diameter']
    if t is None:
        # The floor is a plane offset from the nominal rim, not a drill depth
        # or the negative depth_per_cut sentinel stored by the template.
        uf=nx.UF.UFSession.GetUFSession()
        point=uf.So.AskPointOfXform(uf.Param.AskTagValue(op.Tag,3007))
        if not cycles.same(point,[*origin['center'][:2],actual['floor']]):
            raise ValueError('D12 倒角底部平面与指定孔口不符')
        r.update(depth=origin['center'][2]-point[2],wall_stock=actual['side_stock'],
                 floor_stock=actual['floor_stock'])
    else:
        r['depth']=t['depth']
        if a['process_type']=='12':r['peck_mm']=actual['peck']


def _counterbore_tool(uf,tool,state,r):
    """UF 1016 is a raw zero for the verified pilot builder, not a drill-tip angle."""
    import WorkbenchCatalogCutters as catalog
    from WorkbenchRegions import counterbore_target
    spec,seg,step=counterbore_target(state,r['name'])
    saved,=[t for t in state['tools'] if t['source_id']==r['tool_id']]
    d=spec['dimensions_mm']
    if (tuple(uf.Cutter.AskTypeAndSubtype(tool.Tag))!=(2,7) or spec!=saved['catalog']
            or spec['selected_id']!=r['tool_id'] or r['tool']!=saved['name']
            or spec['subtype']!='COUNTER_BORE' or spec['builder']!='CreateDrillCounterboreToolBuilder'
            or not all(saved['parameters'][k]==v for k,v in catalog.fields(spec).items())
            or not saved['assembly']['builder_readback_matches']
            or r['d']!=d['D'] or r['radius']!=d['R'] or r['length']!=d['L'] or r['fl']!=d['FL']
            or r['flutes']!=spec['teeth'] or r['point_angle']!=0.):
        raise ValueError('沉孔刀类型、原始角度或实读尺寸不符')
    catalog.verify(tool,spec)
    return spec,seg,step['stage']['subtype']


def _counterbore_parameters(r,confirmed,b):
    spec,seg,stage=confirmed
    expected={'COUNTERBORING':'DRILLING','BORING':'BORING_REAMING'}[stage]
    if (r['builder']!='HoleDrillingBuilder' or r['subtype']!=expected
            or b.GetToolDrivePoint()!='SYS_CL_TIP' or not abs(b.HoleDepth.Value-seg['depth'])<1.e-6):
        raise ValueError('沉孔原生工序或切削深度不符')
    # Keep catalog angles distinct from the UF value. Do not assign a fictitious
    # conical tip or compute tip length from the full cutter diameter.
    r.update(uf_point_angle_deg=r.pop('point_angle'),catalog_face_deg=spec['face_deg'],
             catalog_pilot_deg=spec['pilot_included_deg'],pilot_diameter_mm=spec['pilot_mm'],
             pilot_projection_mm=spec['projection_mm'])



def _read_tool(uf,tool,state):
    uid=attr(tool,'XC_TOOL_SOURCE_ID')
    evidence=next((x for x in state.get('tools',[]) if uid and x.get('source_id')==uid),{})
    cat=evidence.get('catalog') or {}
    r=dict(tool=tool.Name,tool_id=uid,source_name=evidence.get('source_name') or cat.get('name') or '',
           kind=cat.get('sourcekind') or '')
    for key,index in [('d',1000),('length',1001),('fl',1002),('radius',1005),('point_angle',1016),
                      ('flutes',1017)]:
        try:
            v=(uf.Param.AskIntValue if key=='flutes' else uf.Param.AskDoubleValue)(tool.Tag,index)
            if math.isfinite(v):r[key]=math.degrees(v) if key=='point_angle' else v
        except Exception:pass
    # A full-radius end mill must agree with both the UF tool and the
    # original, ID-bound builder. A small corner radius is not a ball nose.
    dims=evidence.get('parameters') or {}
    if (not r['kind'] and r.get('d',0)>0 and r.get('radius',0)>0 and
            abs(r['d']-2*r['radius'])<1.e-7 and
            dims.get('TlDiameterBuilder')==r['d'] and dims.get('TlCor1RadBuilder')==r['radius']):
        r['kind']='ball'
    return r



_FEEDS={9:'SideCut',10:'Rapid',11:'Engage',12:'Retract',13:'Approach',14:'Departure',
        15:'Return',16:'Traversal',17:'Cut',18:'FirstCut',19:'Stepover',7474:'LastCut',7480:'Crossover'}
_UNITS={'0':'未指定','1':'mm/min','2':'mm/rev','3':'快速定位','4':'切削进给百分比'}
_FIELDS={
    109:'内外公差分别对照图纸与后续留量。任一项缺失均需复核',
    37:'边界公差独立于刀路公差，核对裁剪边界与相邻保护面',
    4003:'储存的切削速度，需与有效直径及实际主轴指令交叉核对',
    4004:'储存的每齿进给，核对 F/(n×有效刃数) 及实际啮合',
    4005:'主轴启用时为正值，不得超过刀具组件及机床各自上限',
    219:'自动进刀备选坡角，需核对启用方式及刀具允许角度',
    6125:'继承螺旋参数与当前区域构建器可能不同，按实际路径核对',
    5765:'正值要求排查刀柄干涉。零值不能证明已完成检查',
    5600:'核对所选刀具、刀柄、型号、伸出量和实际刀位'}
_CATEGORIES=tuple((re.compile(p,re.I),s) for p,s in [
    ('toler|chord|scallop|precision|deviat','按尺寸、表面与误差预算核对，不可用毛坯精度代替'),
    ('collision|gouge|clearance|check|safe|fixture','按夹具、刀柄和毛坯实形核对最小间隙及回放'),
    ('stepover|step over|depth|increment|cut level|pass count','区分距离、百分数和层数，对照刃长、啮合及材料'),
    ('engage|entry|retract|ramp|helix|depart|non.?cut|transfer|traverse|rapid|return','核实起落点、进退刀形式、坡角与障碍物净空'),
    ('feed|speed|spindle|rpm|pitch|chip','核实单位、转速、每转或每齿负载及刀厂工况'),
    ('stock|allowance|offset|compens','核对方向、补偿和余量，负值须有图纸依据'),
    ('coolant|lubric|peck|cycle|dwell|revers','核实供液、清屑、孔深与循环指令'),
    ('tool|cutter|holder|flute|shank|neck','核对实物尺寸、有效长、转速限值和夹持条件'),
    ('geometry|boundary|axis|vector|plane|corner|radius|angle','核对加工坐标、几何边界、邻面和刀具可达性'),
    ('display|color|date|description|template|channel|name','显示或标识字段，核对关联，不赋切削范围')
])


def describe(p):
    key=p['id']
    if key in evidence.NOTES:return evidence.NOTES[key]
    if key in _FEEDS:return '启用时核实进给单位、切削接触和设备限制，快速定位须在已证实的净空内'
    if key in _FIELDS:return _FIELDS[key]
    for pat,note in _CATEGORIES:
        if pat.search(p.get('name') or ''):return note
    if p.get('type') in (0,3,9,15):return '开关、枚举或引用，按 NX 当前工序核对状态和引用'
    return '无独立数值边界，需按工序模式和刀具资料复核'


def resolve_feeds(f,rows,r):
    for p in rows:
        key=p['id']
        if key==5600 and r.get('tool') and 'pending' in p:
            p.update(value=r['tool'],via='MachineTool')
            p.pop('pending')
        if key not in _FEEDS or 'pending' not in p:continue
        try:
            field=getattr(f,'Feed'+_FEEDS[key]+'Builder')
            value=_value(field,'Value')
            unit=str(field.Unit)
            if value is None or unit not in _UNITS:continue
            p.update(value=[value,_UNITS[unit]],via='FeedsBuilder')
            p.pop('pending')
        except Exception:continue


def crosscheck(row,a):
    r=row['record']
    if r.get('builder')=='CylinderMillingBuilder':
        if r.get('axial_mode')=='LevelCount':
            a['ranges']['stepdown']='清底单层局部深度 mm，核对粗铣终点、孔底余量及 NX 孔深'
        elif r.get('axial_mode')=='AxialStepover':
            a['ranges']['stepdown']='圆周分层距离上限 mm，实际切削深度须结合孔深和刀路复核'
        elif r.get('axial_mode')=='AxialDistance' and 'helix_diameter' not in r:
            a['ranges']['stepdown']='螺旋每转下降量 mm，实际螺旋直径及坡角待核'
            a['review'].append('不能用孔径或末圈直径代替螺旋刀心轨道直径，需核对实际坡角和刀具限制')
    if 'profile_depth_mode' in r:
        mode='按深度斜坡' if r['profile_depth_mode']==1 else '分层'
        a['ranges'].update(stepdown=mode+' · DepthPerCut 与 UF336 一致，单位 mm',
                           stepover_percent='平底直径百分比 · PercentToolFlatBuilder 与 UF273 一致',
                           profile_depth_mode='轮廓深度模式 · CutDepths 与 UF7390 一致',
                           stepover='平底直径 × 步距百分比，单位 mm')
        a['review'].append('轮廓工序采用'+mode+'，步距为平底直径的 %g%%。名义设置需结合实际刀轨与余料核对切深和切宽'%r['stepover_percent'])
    if 'uf_point_angle_deg' in r:
        a['review'].append('沉孔刀 UF1016 原值 0°，目录平肩与导头夹角分开复核。导头采用圆柱包络，实刀及切削条件待核，禁止直接上机')
    if r.get('builder')=='HoleDrillingBuilder' and r.get('subtype')=='DRILLING' and r.get('kind')=='flat':
        a['review'].append('平底铣刀用于钻孔，中心出刃和轴向下插能力未验证，禁止直接上机')
    values={p['id']:p.get('value') for p in row['native']}
    evidence.check(row['native'],a)
    ncm.check(row.get('ncm'),r,a)
    for p in row['native']:p['condition']=describe(p)
    for key,title in [(4003,'vc_m_min'),(4004,'fz_mm_tooth')]:
        raw=values.get(key)
        val=a['derived'].get(title)
        if raw and val and not math.isclose(raw,val,rel_tol=1.e-4,abs_tol=1.e-7):
            a['review'].append('%s 储存值 %.6g 与转速进给推算 %.6g 不同，核对驱动方式'%(title,raw,val))
    if values.get(5765,0)>0:a['errors'].append('NX 报告刀柄碰撞，须排查干涉')
    for key in (42,7425,7426):
        if values.get(key,0)<0:a['review'].append('负间隙设置，请核对生效模式 '+str(key))
    for k in ('in_tolerance','out_tolerance'):
        if r.get(k,0)>0 and any(0<r.get(side,0)<=r[k] for side in ('wall_stock','floor_stock')):
            a['review'].append('刀路公差达到壁面或底面保留余量，复核留量')
            break



def _conditions(obj,specs,rec,warnings):
    """Only explicit NX user properties with units. Do not infer reach from overall length."""
    for key,marker in specs.items():
        raw=attr(obj,marker)
        if not raw:continue
        if key in ('process_mode','coolant'):
            rec[key]=raw.strip().upper()
            continue
        try:
            value=float(raw)
            if not math.isfinite(value):raise ValueError
            rec[key]=value
        except (ValueError,OverflowError):
            warnings.append('属性需为有限数值 '+marker)


def check_limits(rec,a):
    for k in ('engage_feed','step_feed','departure_feed','traverse_feed'):
        v=rec.get(k)
        if v is not None and rec.get('feed_max',0)>0 and v>rec['feed_max']:
            a['errors'].append(k+' 超出机床进给上限')
    if rec.get('tool_rpm_max',0)>0 and rec.get('rpm',0)>rec['tool_rpm_max']:
        a['errors'].append('超过实际刀具总成转速上限')
    if rec.get('tool_rpm_max',0)<=0:a['review'].append('刀具总成最高转速待核')
    if rec.get('ramp_max',0)>0 and rec.get('ramp_deg',0)>rec['ramp_max']:
        a['errors'].append('坡角设置超过当前刀具允许角度')
    for k in ('ramp_max','tool_rpm_max'):
        if k in rec and (rec[k]<=0 or (k=='ramp_max' and rec[k]>90)):
            a['errors'].append('刀具限制值无效 '+k)


def prior_cylinder_record(previous):
    """Reconstruct only the two missing NX 2412 HOLE_MILLING stock settings.

    The original UF inventory and typed live builder are independent witnesses.
    A partial modern record or an ambiguous legacy value is not recoverable.
    """
    old=previous['record']
    if old.get('builder')!='CylinderMillingBuilder' or old.get('subtype')!='HOLE_MILLING':return old
    if 'wall_stock' in old and 'floor_stock' in old:return old
    problem='原孔铣余量证据不完整或冲突 '+str(previous.get('id',''))
    if 'wall_stock' in old or 'floor_stock' in old:raise ValueError(problem)
    required={106:('Template Subtype',10),265:('Stock Part',16),264:('Stock Floor',16)}
    raw={}
    for p in previous['native']:
        i=p['id']
        if i not in required:continue
        if (i in raw or (p.get('name'),p.get('type'))!=required[i] or
                p.get('inherited') is not False or 'pending' in p):raise ValueError(problem)
        raw[i]=p.get('value')
    allowance=old.get('allowance')
    if (raw.get(106)!=old['subtype'] or
            not all(type(v) in (float,int) and math.isfinite(v) for v in (raw.get(264),raw.get(265),allowance))
            or raw[265]!=allowance):raise ValueError(problem)
    return dict(old,wall_stock=raw[265],floor_stock=raw[264])


def prior_profile_record(previous,current):
    """Reconstruct ONLY a legacy profile's added settings from its archived UF values.

    The caller still compares every recorded field, original native payload and CLSF.
    A partial modern record or insufficient legacy evidence must fail comparison.
    """
    old=previous['record']
    if ('profile_depth_mode' not in current or old.get('builder')!='VolumeBased25DMillingOperationBuilder'
            or old.get('kind')!='flat' or old.get('stepover_mode')!='3'
            or any(k in old for k in ('stepdown','stepover','stepover_percent','profile_depth_mode'))):
        return old
    raw={f['id']:f.get('value') for f in previous['native']}
    if (raw.get(300)!=5 or raw.get(270)!=4 or raw.get(7390) not in (0,1)
            or not all(raw.get(i)==0 for i in (1003,1004,1005,1008))
            or raw.get(1000)!=old.get('d') or old.get('radius')!=0
            or not all(type(raw.get(i)) in (float,int) and math.isfinite(raw[i]) and raw[i]>0
                       for i in (1000,273,336))):return old
    return dict(old,stepdown=raw[336],stepover=raw[1000]*raw[273]/100.,
                stepover_percent=raw[273],profile_depth_mode=raw[7390])


def snapshot(part,nx,op,uf,cache,state,plan,entry):
    key=identity(op)
    d12=_d12_step(op,state,plan,key)
    r={'name':key,'material':((plan.get('process_lookup') or {}).get('context') or {}).get('material') or ''}
    warnings=[]
    _conditions(part,{'rpm_max':'XC_MAX_RPM','feed_max':'XC_MAX_FEED_MM_MIN','hardness_hrc':'XC_HRC',
                      'hardness_hb':'XC_HB'},r,warnings)
    _conditions(op,{'coolant':'XC_COOLANT','process_mode':'XC_CUT_MODE','thread_starts':'XC_THREAD_STARTS'},r,warnings)
    rows,issue=inventory(uf.Param,op.Tag,cache)
    if issue:warnings.append(issue)
    try:
        tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        r.update(_read_tool(uf,tool,state))
        _conditions(tool,{'stickout':'XC_STICKOUT_MM','reach':'XC_REACH_MM','tool_rpm_max':'XC_ASSEMBLY_MAX_RPM',
                          'ramp_max':'XC_MAX_RAMP_DEG'},r,warnings)
    except Exception:warnings.append('未读到实际刀具')
    b=None
    controls=None
    try:
        counter=None
        if state.get('regions') and str(r.get('tool_id','')).startswith('catalog:VAPDSCBD'):
            counter=_counterbore_tool(uf,tool,state,r)
        b=part.CAMSetup.CAMOperationCollection.CreateBuilder(op)
        controls=ncm.capture(b)
        evidence.collect(rows,part.CAMSetup,op,b,nx)
        raw={x['id']:x.get('value') for x in rows}
        if isinstance(raw.get(109),list) and len(raw[109])==2 and all(isinstance(v,(int,float)) for v in raw[109]):
            r['in_tolerance'],r['out_tolerance']=raw[109]
            r['tolerance']=max(raw[109])
        r['builder']=type(b).__name__
        r['subtype']=raw.get(106) or (entry['stage'].get('subtype') if isinstance(entry.get('stage'),dict) else None) or entry.get('subtype') or r['builder']
        if d12:
            a=d12['source']
            if raw.get(106)!=a['subtype'] or not r['builder']==a['nx_builder']==d12['builder']:
                raise ValueError('D12 实际构建器或工序子类型不符')
            _d12_tool(uf,tool,state,d12,r)
        if counter:_counterbore_parameters(r,counter,b)
        if r['builder']=='EdgeChamferBuilder' and state.get('csv_frame'):
            # A cone with zero corner radius is not a flat end mill. Require both
            # the real cutter geometry and the pinned operation identity.
            import WorkbenchCsvChamfer as ch
            edge,=[v for v in state['csv_frame']['steps'] if v['name']==key]
            stage=edge['source']
            if (stage['process_type']!='603' or stage['subtype']!=r['subtype'] or
                    stage['nx_builder']!=r['builder'] or ch.uid(stage)!=edge['tool'] or edge['tool']!=r['tool_id']
                    or any(abs(raw[k]-v)>1.e-7 or not math.isfinite(raw[k]) for k,v in ((1003,math.pi/4),(7357,3.)))
                    or (r['d'],r['length'],r['fl'],r['radius'])!=(6.,75.,3.,0.)):
                raise ValueError('倒角刀与原表绑定不一致')
            r['kind']='chamfer'
        if r['builder']=='PointToPointBuilder' and r.get('tool_id'):
            # G81/G83 alone do not identify a tool. Check this operation's
            # exact source and cutter before describing its role in the cycle.
            match=[s for s in state.get('csv_frame',{}).get('steps',[]) if
                   isinstance(s,dict) and s.get('name')==key and s.get('tool')==r['tool_id'] and
                   isinstance(s.get('source'),dict) and s['source'].get('subtype')==r['subtype'] and
                   s['source'].get('nx_builder')==r['builder']]
            if len(match)==1:
                role={'11':'spot','12':'drill','17':'chamfer'}.get(match[0]['source'].get('process_type'))
                if role:r['kind']=role
        if 'SPOT' in r['subtype'].upper():r['kind']='spot'
        if (not r.get('kind') and r['builder']=='HoleDrillingBuilder' and r['subtype']=='DRILLING'
                and _flat_drill_source(r,state,plan)):
            r['kind']='flat'
        if not r.get('kind'):
            name=str(r['subtype']).lower()+' '+r['builder'].lower()
            r['kind']=next((v for k,v in [('spot','spot'),('thread','thread'),('tap','tap'),('ream','ream'),
                ('drill','drill'),('holemaking','drill')] if k in name), 'flat' if r.get('radius')==0 else 'mill')
        f=b.FeedsBuilder
        resolve_feeds(f,rows,r)
        if _value(f,'SpindleRpmToggle'):
            r['rpm']=_value(f,'SpindleRpmBuilder')
        else:warnings.append('主轴转速未独立启用')
        for k,what in [('feed','Cut'),('approach_feed','Approach'),('engage_feed','Engage'),('retract_feed','Retract'),
                       ('departure_feed','Departure'),('traverse_feed','Traversal'),('step_feed','Stepover')]:
            try:
                field=getattr(f,'Feed'+what+'Builder')
                v=_value(field,'Value')
                unit=str(field.Unit)
                if unit==str(nx.CAM.FeedRateUnit.PerMinute):r[k]=v
                else:
                    r[k+'_raw']=[v,unit]
                    if k=='feed':warnings.append('切削进给单位非每分钟，禁止直接换算')
            except Exception:pass
        for k,path in [('stepdown','CutLevel.GlobalDepthPerCut'),('stepover','BndStepover'),('axial_step','AxialStepover')]:
            try:
                field=b
                for a in path.split('.'):field=getattr(field,a)
                if field.StepoverType==nx.CAM.StepoverBuilder.StepoverTypes.Constant:
                    r[k]=_value(field,'DistanceBuilder')
                else:r[k+'_mode']=str(field.StepoverType)
            except Exception:pass
        if r['builder']=='VolumeBased25DMillingOperationBuilder':
            import WorkbenchCsvFrame as frame
            r.update(frame.profile_steps(b,nx,raw,r))
        for k,path in [('collision_check','NonCuttingBuilder.CollisionCheck'),('ipw_check','CutParameters.CheckIpwCollisions'),
                ('allowance','CutParameters.PartStock'),('floor_stock','CutParameters.FloorStock'),
                ('wall_stock','CutParameters.WallStock'),('closed_helix_setting','NonCuttingBuilder.EngageClosedAreaBuilder.HelicalRampAngleBuilder'),
                ('closed_ramp_setting','NonCuttingBuilder.EngageClosedAreaBuilder.RampAngle'),
                ('open_ramp_setting','NonCuttingBuilder.EngageOpenAreaBuilder.RampAngle')]:
            v=_value(b,path)
            if v is not None:r[k]=v
        if r['subtype']=='HOLE_MILLING' or r['builder']=='CylinderMillingBuilder':
            if r['builder']=='CylinderMillingBuilder':_cylinder_stock(b,r)
            # A spiral may retain both an unused pitch and a dormant step.
            r.pop('axial_step',None)
            r.pop('stepdown',None)
            import WorkbenchRadialEntry as radial
            if d12:
                _d12_milling(b,nx,d12,r)
            elif radial.snapshot(b,nx,raw,rows,state,plan,r):
                pass
            elif _inherited_bore(b,nx,raw,rows,state,plan,r) or _shoulder_spiral(b,nx,raw,state,r):
                pass
            elif (b.CutPattern in (nx.CAM.CylinderMillingBuilder.CutPatternTypes.Helical,
                                   nx.CAM.CylinderMillingBuilder.CutPatternTypes.HelicalAndSpiral)
                  and b.DepthPerRevolution==nx.CAM.CylinderMillingBuilder.DepthPerRevolutionTypes.RampAngle):
                r['ramp_deg']=_value(b,'RampAngle')
                r['ramp_source']='孔铣每转坡角设置'
            else:
                warnings.append('孔铣轴向控制或前序材料未核实，不按保留的每转下降值计算切深')
        elif 'ZLEVEL' in r['subtype'].upper():
            if raw.get(350)==3 and raw.get(384) is not None:
                r['ramp_deg']=raw[384]
                r['ramp_source']='等高层间斜坡设置'
            if r.get('closed_helix_setting',0)>1 or r.get('closed_ramp_setting',0)>1:
                warnings.append('闭区进刀保留大角度备选设置，先核对实际进刀方式及切入轨迹')
        segment=(d12 or entry).get('segment') or {}
        if isinstance(segment,dict):
            for k,source in [('depth','depth'),('hole_diameter','diameter'),('pitch','pitch')]:
                if isinstance(segment.get(source),(int,float)):r[k]=segment[source]
        if 'CAVITY' in r['subtype'].upper() or r['builder']=='PlanarMillingBuilder':
            # An inactive NX field can retain a different template value.
            # Bind the selected driver rather than inferring it from equality.
            mode=(controls or {}).get('fields',{}).get('EngageClosedAreaBuilder.EngRetType')
            driver={3:'closed_helix_setting',4:'closed_ramp_setting',5:'closed_ramp_setting'}.get(mode)
            if driver and r.get(driver) is not None:
                r['ramp_deg']=r[driver]
                r['ramp_source']='封闭区进刀设置 · '+ncm.MODES[mode]
            elif mode is None and r.get('closed_helix_setting') and r.get('closed_helix_setting')==r.get('closed_ramp_setting'):
                r['ramp_deg']=r['closed_helix_setting']
                r['ramp_source']='闭区备选坡角一致，实际方式待核'
    except Exception as ex:
        if d12:raise ValueError('D12 工序回读不完整 '+key+' '+str(ex)) from ex
        warnings.append('构建器回读不完整 '+str(ex)[:120])
    finally:
        if b is not None:b.Destroy()
    if d12 and d12['source']['process_type']!='13':
        _d12_cycle(op,nx,d12,r,cache)
    item=dict(record=r,native=rows,unresolved=warnings)
    if controls is not None:item['ncm']=controls
    return item


def verify_headers(before,after,mapping):
    pat=rb'(?m)^TOOL PATH/([^,\r\n]+),TOOL,'
    ids=[v.decode('ascii') for v in re.findall(pat,before)]
    if not ids or len(ids)!=len(mapping) or set(ids)!=set(mapping):
        raise ValueError('刀位文件与工序键不一致')
    for enc in ('utf8','gb18030'):
        try:
            normalized=re.sub(pat,lambda m:b'TOOL PATH/'+mapping[m[1].decode('ascii')].encode(enc)+b',TOOL,',before)
            if normalized==after:return enc
        except UnicodeError:pass
    raise ValueError('双语命名后刀位或工序顺序变化')


def rename(part,nx,ops,uf,folder,mapping):
    from WorkbenchMaterial import valid_path
    for op in ops:
        key=op.Name
        op.SetUserAttribute(ID,-1,key,nx.Update.Option.Now)
        op.SetUserAttribute(TRIAL,-1,'REVIEW',nx.Update.Option.Now)
        uf.Obj.SetName(op.Tag,mapping[key])
        verify_trial(op,key)
        if op.Name!=mapping[key] or not valid_path(op):
            raise ValueError('双语命名后工序或刀路状态不一致 '+key)
    out=folder/'named.cls'
    part.CAMSetup.OutputClsf(ops,'CLSF_STANDARD',str(out),nx.CAM.CAMSetup.OutputUnits.Metric)
    return out.read_bytes()


def check_config(plan):
    cfg=plan.get('config') or {}
    for key in ('spindle_rpm','cut_feed','approach_feed','retract_feed','depth_per_cut','stepover','tolerance'):
        if key not in cfg:continue
        value=cfg[key]
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<=0:
            raise ValueError('工艺输入必须为有限正数 '+key)


def _mill_travel(r,entry,state,plan):
    """Measure nominal axial travel from an initial block, once the path exists.

    The coordinate minimum comes from the same operation's fixed-axis CLSF.
    A stock or part thickness, fixture clearance, or the UF342 layer setting
    alone cannot substitute for this measurement. No migration of old paths.
    """
    if ('depth' in r or r.get('kind')!='flat' or r.get('radius')!=0 or
            r.get('builder') not in ('CavityMillingBuilder','ZLevelMillingBuilder',
                                     'VolumeBased25DMillingOperationBuilder')):
        return
    def scalar(x):
        return type(x) in (int,float) and abs(x)<1.e100
    try:
        key=r['name']
        proof=state[state['final_verification']]
        motion=proof['motion']
        ev=motion['operations'][key]
        low=ev['clsf_tip_min_mm']
        axis=ev['axis']
        if (state['production_release'] is not False or proof['status']!='MESH_GENERATED'
                or not re.fullmatch('[a-f0-9]{64}',proof['clsf_sha256'])
                or proof['operations']!=len(state['operations'])
                or set(motion['operations'])!=set(state['operations'])
                or motion['unresolved']!=[] or ev['clear'] is not True or ev['points']<2
                or not scalar(low) or not all(map(scalar,axis)) or sorted(map(abs,axis))!=[0,0,1]
                or ev.get('backing') or ev.get('nominal_centerline') or entry.get('segment')
                or entry['name']!=key or entry['native_builder']!=r['builder']
                or entry.get('retained',True) is not True or not r['tool_id'] or entry['tool']!=r['tool_id']):
            return
        if 'axis' in entry:
            if list(entry['axis'])!=axis:return
        elif [list(v) for v in state['regions']['axes']]!=[axis]:
            return
        tool,=[t for t in state['tools'] if t['source_id']==r['tool_id']]
        if tool['name']!=r['tool'] or tool['parameters']['TlDiameterBuilder']!=r['d']:return
        setup=plan['config']['setup_binding']
        stock=setup['blank']
        analysis=plan['analysis']
        body=analysis['bounds']
        box=stock['bounds']
        if (analysis['units']!='mm' or setup['contract']!='xc.nx_setup.v1' or stock['kind']!='auto_block'
                or analysis['body_tag']!=setup['body']['tag'] or setup['body']['bounds']!=body
                or len(box)!=6 or len(body)!=6 or not all(map(scalar,(*box,*body)))):
            return
        for i,k in enumerate('XYZ'):
            a,b=(stock['offsets'][side+k] for side in ('Negative','Positive'))
            if (not scalar(a) or not scalar(b) or min(a,b)<0 or not body[i]<body[i+3]
                    or abs(body[i]-a-box[i])>1.e-6 or abs(body[i+3]+b-box[i+3])>1.e-6):
                return
        i=next(j for j,x in enumerate(axis) if x)
        top=box[i+3] if axis[i]>0 else -box[i]
        support=body[i] if axis[i]>0 else -body[i+3]
        gap=state['fixture']['gap_mm']
        plane=ev['support_projection_mm']
        clear=ev['plate_clearance_mm']
        if (not all(map(scalar,(gap,plane,clear))) or gap<0 or clear<=0
                or abs(plane-(support-gap))>1.e-6 or abs(low-(plane+clear))>1.e-6 or top<=low):
            return
    except (KeyError,IndexError,TypeError,ValueError,StopIteration):
        return
    r.update(depth=top-low,depth_basis=dict(source='initial_block_clsf',axis=axis,
        stock_top_mm=top,clsf_tip_min_mm=low,clsf_sha256=proof['clsf_sha256']))


def inspect(part,nx,ops,state,plan,entries,mapping):
    import NXOpen.UF
    import WorkbenchProcessLimits as limits
    uf=NXOpen.UF.UFSession.GetUFSession()
    cache={}
    items=[]
    for op in ops:
        key=identity(op)
        row=snapshot(part,nx,op,uf,cache,state,plan,entries.get(key,{}))
        rec=row['record']
        _mill_travel(rec,entries.get(key,{}),state,plan)
        assessment=limits.assess(rec)
        crosscheck(row,assessment)
        check_limits(rec,assessment)
        for k in ('wall_stock','floor_stock'):
            if rec.get(k,0)<0:assessment['review'].append('负余量需核实图纸和补偿 '+k)
        for k in ('engage_feed','departure_feed','step_feed','traverse_feed'):
            if k in rec and rec[k]<=0:assessment['review'].append('需核实进给继承和生效方式 '+k)
        if rec.get('ipw_check') is False:assessment['review'].append('检查在制品碰撞选项未开启')
        if rec.get('ramp_deg') and rec['ramp_deg']>1:assessment['review'].append('坡角设置超过车间复核值 1°，核实刀厂条件及实际切入')
        if rec.get('open_ramp_setting',0)>1:assessment['review'].append('开放区坡角设置超过车间复核值 1°，确认生效方式和刀厂限制')
        if rec.get('in_tolerance',0)<0 or rec.get('out_tolerance',0)<0:assessment['review'].append('刀路内外公差需分别复核')
        if not rec.get('tool_id'):assessment['review'].append('未绑定刀具来源，不能确认真实规格')
        assessment['review'].extend(row['unresolved'])
        if any('pending' in p for p in row['native']):
            assessment['review'].append('部分复合参数需在 NX 工序中复核')
        row.update(id=key,label=mapping[key],assessment=assessment)
        items.append(row)
    if not items:raise ValueError('没有可复核的工序')
    summary=dict(count=len(items),errors=sum(bool(q['assessment']['errors']) for q in items),
        review=sum(bool(q['assessment']['review']) and not q['assessment']['errors'] for q in items),
        references=sum(bool(q['assessment']['recommendation']) for q in items),
        native=sum(len(q['native']) for q in items),unread=sum('pending' in a for q in items for a in q['native']))
    return dict(version=1,production_release=False,part=str(part.Leaf),operations=items,summary=summary)


def _html(v):
    if v is None:return '—'
    return escape(format(v,'.6g') if isinstance(v,float) else str(v))


def headline(s):
    return '工艺参数 · %d 道拦截 · %d 道待核 · 仅仿真，禁止上机'%(s['errors'],s['review'])


def micro_time(info):
    steps=(info.get('fixed_axis') or {}).get('steps',[])
    if not steps or any(type(v.get('nx_minutes')) not in (float,int) or not math.isfinite(v['nx_minutes'])
                        or v['nx_minutes']<=0 for v in steps):
        return '微刀试算工时未读全，不能据此排产。'
    micro={q['name']:q['nx_minutes'] for q in steps if q['name'] in ('REST_CORNER','REST_MARK','REST_SHARP')}
    if (not micro or len(micro)!=len(info.get('micro_trials',()))
            or len({q['name'] for q in steps})!=len(steps)):return '微刀工时归属待核。'
    total=math.fsum(q['nx_minutes'] for q in steps)
    small=math.fsum(micro.values())
    return 'NX 试算 · 微刀 %.2f 分钟（%.2f%%），其他工序 %.2f 分钟，合计 %.2f 小时。'%(small,100*small/total,total-small,total/60.)


def note(info):
    s=info.get('parameter_summary')
    if not s:return ''
    pre=info.get('preflight')
    link=('<p><a href="preflight.json">生成前预检</a>　%d 道候选 · %d 道拦截 · %d 道待核</p>'%(
        pre['count'],pre['errors'],pre['review'])) if pre else ''
    if info.get('prepath_sha256'):
        link+='<p><a href="prepath.json">刀路计算前的有效参数</a>　已逐道核对算前算后读数，包含继承的转速和切削进给。仍需核实材料、机床和实刀。</p>'
    delta=info.get('preflight_comparison')
    if delta:
        link+=('<p><a href="preflight_comparison.json">计划与 NX 回读</a>　已对应 %d 道 · 条件未执行 %d 道 · '
               '必做缺失 %d 道 · 刀具变化 %d 道 · 数值变化 %d 道 · 未读全 %d 道 · 类型映射 %d 道</p>'%tuple(
                delta[k] for k in ('matched','conditional_not_executed','missing','tool_changes',
                                   'numeric_changes','unread','mapped_subtypes')))
    if info.get('micro_trials'):
        link+='<section class="err"><b>微刀工况试算 · 禁止上机</b><p>'+escape(micro_time(info))+'</p>'+''.join(
                '<p>'+escape(s)+'</p>' for s in info['micro_trials'])+'</section>'
    return (link+'<section class="err"><b>'+headline(s)+'</b><p>匹配厂商工况 %d / %d 道。'%(
        s['references'],s['count'])+'<a href="parameters.html">查看逐道实读值、范围与依据</a></p></section>')


def render(audit):
    stats=evidence.totals(audit['operations'])
    s=audit['summary']
    rows=[]
    for i,row in enumerate(audit['operations'],1):
        r=row['record']
        a=row['assessment']
        d=a['derived']
        problems=a['errors']+a['review']
        if r.get('builder')=='CylinderMillingBuilder' and d.get('fz_mm_tooth'):
            problems.append('每齿值由每分钟进给、转速与刀具刃数推算。铣孔需另核刀心与孔壁进给基准、圆弧补偿和实际啮合。')
        inputs=''.join('<tr><td>'+_html(k)+'</td><td>'+_html(v)+'</td><td>'+_html(a['ranges'].get(k))+'</td></tr>'
                       for k,v in {**dict.fromkeys(a['ranges']),**r,**d}.items())
        native=''.join('<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'%(
            p['id'],_html(p.get('name')),_html(p.get('value',p.get('pending')))+('<br>'+_html(evidence.describe(p)) if p.get('effective') else ''),
            {True:'继承',False:'本级',None:'待核'}[p['inherited']],_html(p['condition'])) for p in row['native'])
        sources=' '.join('<a href="'+_html(url)+'" target="_blank" rel="noreferrer">依据 %d</a>'%j
                         for j,url in enumerate(a['sources'],1) if url.startswith('https://'))
        status='拦截' if a['errors'] else '待核' if problems else '仅仿真'
        line=[row['label'],status,r.get('source_name') or r.get('tool'),r.get('d'),r.get('rpm'),r.get('feed'),
              d.get('fz_mm_tooth'),d.get('fn_mm_rev'),d.get('vc_m_min'),
              r.get('depth') if r.get('depth_basis') else None,r.get('stepdown'),r.get('stepover'),r.get('ramp_deg')]
        rows.append('<tbody class="'+('danger' if a['errors'] else 'review')+'"><tr>'+
            ''.join('<td>'+_html(v)+'</td>' for v in line)+'</tr><tr><td colspan=13><details'+
            (' open' if a['errors'] else '')+'><summary>'+_html(row['id'])+'　'+
            _html(problems[0] if problems else '展开逐项复核')+'</summary><ul>'+
            ''.join('<li>'+_html(p)+'</li>' for p in problems)+'</ul>'+sources+
            '<details><summary>输入、计算与核对条件</summary><table><tr><th>参数</th><th>值</th><th>核对条件</th></tr>'+
            inputs+'</table></details>'+ncm.render(row.get('ncm'),r.get('d'))+'<details><summary>NX 原始参数 %d 项，含非生效项和继承项</summary>'%len(row['native'])+
            '<table><tr><th>编号</th><th>NX 字段</th><th>原始值 / 待核原因</th><th>来源</th><th>适用时核查</th></tr>'+native+
            '</table></details></details></td></tr></tbody>')
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>XCTOOL · 工序参数复核</title><style>body{{color:#14364a;background:#edf3f6;font:15px/1.55 'Microsoft YaHei',sans-serif;margin:2%}}
header{{background:#103d61;color:white;padding:14px 22px}}h1{{font-size:22px}}table{{width:100%;border-collapse:collapse;background:white}}
td,th{{text-align:left;border-bottom:1px solid #dae4eb;padding:8px;overflow-wrap:anywhere}}th{{background:#e2edf3}}
tbody.danger>tr:first-child{{background:#ffded7;color:#852409}}tbody.review>tr:first-child{{background:#fff4d6}}
summary{{cursor:pointer;font-weight:bold}}details{{padding:6px}}a{{color:#106597}}section{{overflow:auto}}</style>
<header>{_html(audit['part'])}　·　XCTOOL<h1>{headline(s)}</h1>共 {s['count']} 道　匹配厂家工况 {s['references']} 道　
NX 参数 {s['native']} 项　未完整解码 {s['unread']} 项<br>其中未启用 {stats['inactive']} · 部分回读 {stats['partial']} · 状态未知 {stats['unresolved']} · 分次表拦截 {stats['blocked']}</header>
<p>红色为越界或证据冲突，黄色为条件待核。展开每道工序可查来源。— 表示缺失或不适用。
原始参数使用 NX 存储单位，可能包含未启用设置。下表按毫米、分钟、度换算。步距不等于瞬时切宽，设定坡角不代表实际每段轨迹。
只读快照不代表刀柄夹具、机床行程、排屑及断刀风险已验证。更改后请重新复核。<a href="parameters.json">原始记录</a></p>
<section><table><thead><tr><th>工序</th><th>状态</th><th>刀具</th><th>Ø mm</th><th>转速 rpm</th><th>进给 mm/min</th>
<th>名义 mm/齿</th><th>mm/转</th><th>m/min</th><th>初始毛坯至最深刀位 mm</th><th>每层或每转下降 mm</th><th>步距 mm</th><th>坡角设置 °</th></tr></thead>
{''.join(rows)}</table></section></html>"""


def persist(folder,audit):
    (folder/'parameters.json').write_text(json.dumps(audit,ensure_ascii=False,allow_nan=False),'utf8')
    (folder/'parameters.html').write_text(render(audit),'utf8')


def snapshot_ids(part):
    setup=part.CAMSetup
    return ({int(o.Tag):o.Name for o in setup.CAMOperationCollection},
            {int(g.Tag) for g in setup.CAMGroupCollection})


def legacy_order(part,nx,before,response,source):
    """Use actual program order and require independent creation evidence."""
    old,protected=before
    setup=part.CAMSetup
    current={int(o.Tag):o for o in setup.CAMOperationCollection}
    if any(k not in current or current[k].Name!=name for k,name in old.items()):
        raise ValueError('既有工程工序已变化，保留原名')
    new=set(current)-set(old)
    if not new:raise ValueError('未找到本批新增工序')
    import WorkbenchStations as stations
    if not source and stations.has_chains(response):
        return stations.chain_layout(part,nx,protected,response,new)[1]
    parents={int(current[k].GetParent(nx.CAM.CAMSetup.View.ProgramOrder).Tag) for k in new}
    if len(parents)!=1 or parents&protected:raise ValueError('本批工序没有独立的新程序组')
    parent=current[next(iter(new))].GetParent(nx.CAM.CAMSetup.View.ProgramOrder)
    # A legal name_prefix such as XC_CHAIN creates XC_CHAIN_PROGRAM. Only
    # the 16-hex digest form denotes an unverified hole-chain child.
    if re.fullmatch(r'XC_CHAIN_[0-9A-F]{16}',parent.Name.upper()):
        raise ValueError('缺少孔工艺链的程序组创建回执')
    if parent.GetParent().Tag!=setup.GetRoot(nx.CAM.CAMSetup.View.ProgramOrder).Tag:
        raise ValueError('普通程序必须位于顶层，嵌套工艺链需要创建回执')
    ops=list(parent.GetMembers())
    if len(ops)!=len(new) or {int(o.Tag) for o in ops}!=new:
        raise ValueError('程序组范围与新增工序不符')
    if len({o.Name for o in ops})!=len(ops):
        raise ValueError('新增工序重名，无法确认身份')
    if source:
        if int(response['program_tag'])!=int(parent.Tag):raise ValueError('源模板程序组不一致')
        plan=response.get('rebound_plan') or response.get('prepared_plan') or {}
        if plan.get('operation_names')!=[o.Name for o in ops]:raise ValueError('源模板工序顺序不一致')
    else:
        created={int(c['tag']):c['name'] for c in response['created']}
        if len(created)!=len(response['created']) or any(created.get(int(o.Tag))!=o.Name for o in ops):
            raise ValueError('原生工序与生成记录不符')
    return ops


def _legacy_entries(response,source):
    """Read the executed plan, never the earlier match preview or a deleted cone."""
    if not source:
        return {s['name']:dict(s) for s in response.get('operations',[]) if isinstance(s,dict) and s.get('name')}
    plan=response.get('rebound_plan') or response['prepared_plan']
    entries={}
    skipped=[]
    for batch,member in (('shape_batch','operations'),('frame_batch','groups'),('hole_batch','operations')):
        for item in plan[batch][member]:
            key=item['name']
            if key in entries or key in skipped:raise ValueError('源模板工序记录重复 '+key)
            if batch=='hole_batch' and item.get('source_geometry_rejected'):
                skipped.append(key)
                continue
            entries[key]=dict(item)
    if list(entries)!=plan['operation_names']:raise ValueError('源模板工序明细与执行顺序不一致')
    if skipped!=[r['name'] for r in response.get('skipped_geometry_operations',[])]:
        raise ValueError('源模板略过的工序与回执不一致')
    return entries


def _legacy_pending(ops,response):
    """Only an explicit no-path record for this exact NX object may lack a path."""
    rows=response.get('incomplete_operations',[])
    pending={r['name']:int(r['tag']) for r in rows}
    complete=not pending
    if len(pending)!=len(rows) or response.get('toolpaths_complete') is not complete:
        raise ValueError('源模板未生成刀路的记录不一致')
    if pending.keys()-{o.Name for o in ops}:raise ValueError('未生成刀路的工序不属于本批')
    for op in ops:
        if op.Name in pending and (pending[op.Name]!=int(op.Tag) or op.AskPathExists() or op.GetToolpathLength()!=0):
            raise ValueError('未生成刀路的工序状态不一致 '+op.Name)
    return pending


def _legacy_partial_names(part,nx,uf,ops,entries,folder,info,before,pending):
    """Name retained placeholders without exporting them or claiming a full audit."""
    import WorkbenchStations as stations
    reserved=stations.operation_reservations(part.CAMSetup,before[0].values(),before[1])
    mapping=titles(info['operations'],entries,{},reserved)
    ready=[o for o in ops if o.Name not in pending]
    paths={o.Name:mapping[o.Name] for o in ready}
    info.update(labels=mapping,cls_comparison_operations=list(paths),incomplete_operations=list(pending))
    original=folder/'before_labels.cls'
    if ready:
        part.CAMSetup.OutputClsf(ready,'CLSF_STANDARD',str(original),nx.CAM.CAMSetup.OutputUnits.Metric)
    info.update(stations.publish(part,nx,uf,ops,before[1],new_labels=mapping.values()))
    for op in ops:
        key=op.Name
        if key not in pending:continue
        op.SetUserAttribute(ID,-1,key,nx.Update.Option.Now)
        op.SetUserAttribute(TRIAL,-1,'REVIEW',nx.Update.Option.Now)
        uf.Obj.SetName(op.Tag,mapping[key])
        if (op.Name!=mapping[key] or identity(op)!=key or attr(op,TRIAL)!='REVIEW' or
                op.AskPathExists() or op.GetToolpathLength()!=0):
            raise ValueError('命名后未生成刀路的工序状态变化 '+key)
    if ready:
        out=rename(part,nx,ready,uf,folder,paths)
        info.update(label_encoding=verify_headers(original.read_bytes(),out,paths),
                    named_cls_sha256=hashlib.sha256(out).hexdigest())
    stations.confirm(part,nx,ops,info)


def _legacy_failure(part,nx,before,response,reason,source,committed):
    """After undoing a failed rename, protect only independently identified additions."""
    msg='工序命名未完成，请核对本批工程及刀路，不要重复生成。'+str(reason)
    ops=[]
    if committed:
        try:
            # Obtain fresh NX handles after undo. Neither an XC prefix nor a
            # difference in tags alone is evidence of a generated operation.
            ops=legacy_order(part,nx,before,response,source)
        except Exception:pass
    protected=0
    for op in ops:
        try:
            if not attr(op,TRIAL):op.SetUserAttribute(TRIAL,-1,'REVIEW',nx.Update.Option.Now)
            if attr(op,TRIAL)=='REVIEW':protected+=1
        except Exception:pass
    if ops and protected==len(ops):
        msg+=' 已将本批新增的 %d 道工序标记为待核，禁止输出 NC。'%protected
    else:
        msg+=' 未能确认全部新增工序的待核标记。禁止输出 NC，请核对后撤销到生成前。'
    response.update(xc_display_error=msg,xc_display_review_required=True,review_required=True)
    try:nx.UI.GetUI().NXMessageBox.Show('XCTOOL',nx.NXMessageBox.DialogType.Warning,msg)
    except Exception:pass


def legacy_result(response,*keys):
    """Retain the post-commit outcome even if the generator itself reported success."""
    return {k:response.get(k) for k in (*keys,'xc_display_error','xc_display_review_required','xc_display_directory')
            if k in response or k in keys}


def remember_legacy_error(state,part,before,response):
    """A task-level interlock is also needed when object identity or writes failed."""
    if not response.get('xc_display_error'):return
    import os,time
    state.pop('post_binding',None)
    try:session_identity=[os.getpid(),int(part.Tag)]
    except Exception:session_identity=None
    state.setdefault('events',[]).append(dict(action_id='audit_parameters',requested_provider='XCTOOL',actual_provider='XCTOOL',
        implementation_ref='WorkbenchProcess.finish_legacy',time=time.time(),lifecycle_state='UNVERIFIED',
        before=dict(session_identity=session_identity,operations=sorted([tag,key] for tag,key in before[0].items()),
                    groups=sorted(before[1])),result=legacy_result(response,'status','review_required')))


def legacy_exception(part,nx,before,state,exc):
    """An exception is not creation evidence. Flag only a changed or unreadable scope."""
    try:
        if snapshot_ids(part)==before:return
    except Exception:pass
    result=dict(status='failed_state_unknown')
    _legacy_failure(part,nx,before,result,exc,False,False)
    remember_legacy_error(state,part,before,result)


def finish_legacy(part,nx,before,response,directory,source=False):
    """Run after the original transaction. Never retry a committed generator."""
    if response.get('xc_display') or response.get('xc_display_error'):return
    uncommitted=response.get('rolled_back') or response.get('generation_committed') is False
    partial=(not source and response.get('status')=='partial_unsupported' and
             response.get('generation_committed') is True and response.get('scope_complete') is False)
    if uncommitted or (not partial and (response.get('ok') is not True or
                        (not source and response.get('status') not in ('generated','generated_review_required')))):
        try:unchanged=snapshot_ids(part)==before
        except Exception:unchanged=False
        if not unchanged:_legacy_failure(part,nx,before,response,'生成结果或提交状态不明确。',source,False)
        return
    mark=None
    try:
        from tempfile import mkdtemp
        import NXOpen.UF
        session=nx.Session.GetSession()
        uf=NXOpen.UF.UFSession.GetUFSession()
        ops=legacy_order(part,nx,before,response,source)
        keys={op.Name for op in ops}
        if any(identity(o) in keys for o in part.CAMSetup.CAMOperationCollection if int(o.Tag) in before[0]):
            raise ValueError('工序标识与既有工程重复，保留原名')
        entries=_legacy_entries(response,source)
        pending=_legacy_pending(ops,response) if source else {}
        if not source and (response.get('incomplete_operations') or response.get('skipped_geometry_operations')):
            raise ValueError('无法确认旧工序的保留范围')
        for op in ops:
            entry=entries.setdefault(op.Name,{})
            if not entry.get('subtype'):
                try:entry['subtype']=uf.Param.AskStrValue(op.Tag,106)
                except Exception:pass
        directory=Path(directory)
        directory.mkdir(parents=True,exist_ok=True)
        folder=Path(mkdtemp(prefix='Labels_',dir=directory))
        skipped=[r['name'] for r in response.get('skipped_geometry_operations',[])]
        info=dict(operations=[o.Name for o in ops],production_release=False,review_required=True,
                  skipped_geometry_operations=skipped,scope_incomplete=bool(skipped or pending or partial))
        mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XCTOOL 工序与装夹命名')
        if pending:
            _legacy_partial_names(part,nx,uf,ops,entries,folder,info,before,pending)
        else:
            attach(part,nx,ops,{},response,entries,folder,info,before[0].values(),before[1])
        if any(attr(o,TRIAL)!='REVIEW' for o in ops):
            raise ValueError('未保留工序待核标记')
        (folder/'names.json').write_text(json.dumps(info,ensure_ascii=False,indent=2),'utf8')
        session.DeleteUndoMark(mark,None)
        mark=None
        response['xc_display']=info
        response['xc_display_directory']=str(folder)
    except Exception as exc:
        msg=str(exc)
        if mark is not None:
            try:
                session.UndoToMark(mark,None)
                session.DeleteUndoMark(mark,None)
            except Exception as undo:msg+=' 命名回退异常 '+str(undo)
        _legacy_failure(part,nx,before,response,msg,source,True)


def _verified_schedule(folder,state):
    raw=(folder/'preflight.json').read_bytes()
    digest=hashlib.sha256(raw).hexdigest()
    if state.get('preflight_sha256')!=digest:raise ValueError('生成前预检文件摘要不符')
    pre=json.loads(raw)
    if (pre['summary']!=state['preflight'] or not pre['allowed'] or not pre['simulation_only'] or
            pre['production_release'] is not False or pre['errors']):
        raise ValueError('生成前预检记录已改变或仍有冲突')
    return pre,digest


def scheduled_titles(folder,state,names,entries,occupied=()):
    """Name a new batch only. Reopening uses the saved map, including old serials."""
    reserved={}
    if state.get('preflight'):
        import WorkbenchPreflightComparison as comparison
        pre,_=_verified_schedule(folder,state)
        reserved=comparison.reservations(pre)
    return titles(names,entries,state,occupied,reserved=reserved)


def compare_schedule(folder,state,audit,info):
    import WorkbenchPreflightComparison as comparison
    import WorkbenchMicroTrial as micro
    pre,digest=_verified_schedule(folder,state)
    assigned={item['record']['name']:item for item in pre['items'] if item.get('micro_trial')}
    # Retain the original overload, the complete comparison row and the
    # programmed values side by side. No erasure of an unresolved condition.
    changed=[]
    for row in audit['operations']:
        item=assigned.get(row['id'])
        if not item:continue
        proof=item['micro_trial']
        rec=row['record']
        old=proof['request']
        desc=micro.description(proof)
        text='原请求 S%g F%g ap %g → 试算 S%g F%g ap %g。'%(old['rpm'],old['feed'],old['stepdown'],
            rec['rpm'],rec['feed'],rec['stepdown'])+desc
        row['assessment']['review'][:0]=[text]+['原请求 · '+err for err in proof['input_errors']]
        changed.append(row['label']+' · '+text)
    # Compare the final review, including the original request and trial
    # warnings as they appear in parameters.json. Offline verification must
    # reconstruct this exact delta without deleting or ignoring any messages.
    check=comparison.compare(pre,audit)
    result=check['summary']
    filename=folder/'preflight_comparison.json'
    filename.write_text(json.dumps(check,ensure_ascii=False,allow_nan=False,indent=1),'utf8')
    info.update(preflight_comparison=result,micro_trials=changed,
                preflight_sha256=digest,
                comparison_sha256=hashlib.sha256(filename.read_bytes()).hexdigest())
    # Conditional rows absent after the first IPW are reported, not counted as executed.
    blocked=('missing','extra','tool_changes','numeric_changes','subtype_changes','actual_errors')
    if any(result[k] for k in blocked):
        msg='、'.join(k+' '+str(result[k]) for k in blocked if result[k])
        raise ValueError('生成与预检核对失败 '+msg+'，见 '+str(filename))
    for item in check['items']:
        if item['id'] in assigned and item['status']=='matched' and any(
                d['kind']=='unread' and d['field'] in ('rpm','feed','stepdown','engage_feed','stepover')
                for d in item['differences']):
            raise ValueError('微刀关键参数未读出 '+item['id'])


def _publish_readback(folder,state,plan,entries,before,audit,info):
    """Publish one final snapshot after all toolpath-derived reviews."""
    import WorkbenchGunReview as gun
    gun.annotate(audit,state,before)
    if state.get("profile"):
        import WorkbenchRadialEntry as radial
        radial.trace(state,plan,audit,entries,before.read_bytes())
    if state.get('preflight'):compare_schedule(folder,state,audit,info)
    # A postpath warning can turn a previously clear operation into a review.
    # The name-only legacy callback supplies an unversioned count, not a
    # parameter receipt. Do not manufacture a review for that callback.
    if 'version' in audit or state.get('preflight') or any('assessment' in row for row in audit['operations']):
        audit['summary']['review']=sum(bool(row['assessment']['review']) and
            not row['assessment']['errors'] for row in audit['operations'])
    persist(folder,audit)


def attach(part,nx,ops,state,plan,entries,folder,info,occupied=(),protected=()):
    import NXOpen.UF
    uf=NXOpen.UF.UFSession.GetUFSession()
    import WorkbenchStations as stations
    reserved=stations.operation_reservations(part.CAMSetup,occupied,protected)
    mapping=scheduled_titles(folder,state,info['operations'],entries,reserved)
    audit=inspect(part,nx,ops,state,plan,entries,mapping)
    if state.get('prepath_sha256'):
        import WorkbenchRegionPlan as schedule
        info['prepath_sha256']=schedule.compare_bound(folder,state,audit)
    # Before/after the name change, check the identical operation vector, including all links.
    before=folder/'before_labels.cls'
    part.CAMSetup.OutputClsf(ops,'CLSF_STANDARD',str(before),nx.CAM.CAMSetup.OutputUnits.Metric)
    axial={row['record']['depth_basis']['clsf_sha256'] for row in audit['operations'] if 'depth_basis' in row['record']}
    if axial and axial!={hashlib.sha256(before.read_bytes()).hexdigest()}:
        raise ValueError('测量轴向行程后刀位已变化，需重新核对')
    import WorkbenchNativeDrill as native_drill
    native_drill.verify_feeds(state,audit,before.read_bytes(),plan=plan)
    _publish_readback(folder,state,plan,entries,before,audit,info)
    if stations.has_chains(plan):
        info.update(stations.publish_chains(part,nx,uf,ops,protected,plan,mapping))
    else:
        info.update(stations.publish(part,nx,uf,ops,protected,new_labels=mapping.values()))
    if state.get('preflight'):info['preflight']=state['preflight']
    out=rename(part,nx,ops,uf,folder,mapping)
    encoding=verify_headers(before.read_bytes(),out,mapping)
    info.update(labels=mapping,parameter_summary=audit['summary'],label_encoding=encoding,
               named_cls_sha256=hashlib.sha256(out).hexdigest(),
               parameters_sha256=hashlib.sha256((folder/'parameters.json').read_bytes()).hexdigest())
    stations.confirm(part,nx,ops,info)


def _live_program(setup,nx):
    """Read Program Order by tag. The operation collection is not a schedule."""
    all_ops=list(setup.CAMOperationCollection)
    if not all_ops:raise ValueError('当前工程没有加工工序')
    by_tag={int(op.Tag):op for op in all_ops}
    if len(by_tag)!=len(all_ops):raise ValueError('NX 工序集合存在重复对象')
    view=nx.CAM.CAMSetup.View.ProgramOrder
    ordered=[]
    seen=set()

    def walk(group,path):
        tag=int(group.Tag)
        if tag in seen:raise ValueError('NX 程序树存在重复或循环程序组')
        seen.add(tag)
        path=path+(group.Name or '未命名组',)
        for member in group.GetMembers():
            tag=int(member.Tag)
            if tag in by_tag:
                if tag in seen:raise ValueError('同一工序在程序树中出现多次 '+member.Name)
                seen.add(tag)
                ordered.append((by_tag[tag],' › '.join(path)))
            elif isinstance(member,nx.CAM.NCGroup):
                walk(member,path)
            elif isinstance(member,nx.CAM.Operation):
                raise ValueError('程序树与 NX 工序集合不一致 '+member.Name)

    walk(setup.GetRoot(view),())
    # Keep unassigned operations in a separate tail, never infer their setup
    # or machining order from a shared cutter, name prefix or tool axis.
    for tag,op in by_tag.items():
        if tag in seen:continue
        try:
            parent=op.GetParent(view)
            owner=(parent.Name or '未命名组') if parent and parent.Tag else '未分配'
        except Exception:
            owner='未分配或上级组未读出'
        ordered.append((op,'程序树外 · '+owner+' · 顺序未定'))
    return ordered


def _live_label(name):
    """Preserve bilingual names and avoid guessing what a hand-named operation does."""
    if re.fullmatch(r'[A-Za-z][A-Za-z0-9_ ./+\-]*（[^（）\r\n]*[㐀-鿿][^（）\r\n]*）',name):
        return name
    clean=name.translate(str.maketrans('（）\r\n','()  '))
    return 'NX（原名 '+clean+'）'


def live(part,nx,state,root):
    import WorkbenchStrategy as strategy
    from tempfile import mkdtemp
    if part.PartUnits!=nx.BasePart.Units.Millimeters:raise ValueError('当前仅支持毫米制加工工程，未换算英制')
    program=_live_program(part.CAMSetup,nx)
    ops=[op for op,_ in program]
    if len({identity(op) for op in ops})!=len(ops):raise ValueError('有重复工序标识，请核对复制工序')
    plan={'process_lookup':{'context':strategy.context(part,state)}}
    mapping={identity(op):_live_label(op.Name) for op in ops}
    audit=inspect(part,nx,ops,{},plan,{},mapping)
    if [row['id'] for row in audit['operations']]!=list(mapping):
        raise ValueError('工序复核结果与程序顺序不一致')
    parent=Path(root)/'reports'/'Parameters'
    parent.mkdir(parents=True,exist_ok=True)
    folder=Path(mkdtemp(prefix='NX_',dir=parent))
    # The machine-readable audit retains the logical ID and bilingual label.
    # Only the live HTML view adds the exact displayed name and its group path.
    rows=[dict(row,label=op.Name+' · '+path) for row,(op,path) in zip(audit['operations'],program)]
    (folder/'parameters.json').write_text(json.dumps(audit,ensure_ascii=False,allow_nan=False),'utf8')
    (folder/'parameters.html').write_text(render(dict(audit,operations=rows)),'utf8')
    return folder/'parameters.html',headline(audit['summary'])
