"""Original DK-45 and DK-6061 G81/G83/chamfer sequences on plates, one tool selection per hole."""
import math,re
import WorkbenchCsvFinishRim as back
from WorkbenchCsvExterior import require
from WorkbenchCsvPilot import close,same
from WorkbenchDrillRows import TABLES,GROUPS,FIELDS,IDS
import WorkbenchRimRows as rim,WorkbenchAluminiumRows as al
import WorkbenchCsvReam as ream,WorkbenchCsvBlind as blind,WorkbenchCsvThreadPilot as prep
IDS={**IDS,**al.IDS,**ream.IDS}
IDS.update({(al.SPECIAL,name):al.SHIFTED.get(name,ident)
            for (lib,name),ident in list(IDS.items()) if lib==al.LIB})
TABLES={**TABLES,**rim.REAR,al.FRONT:19}
GROUPS={**GROUPS,**rim.GROUPS,**al.GROUPS}
FIELDS={**FIELDS,**rim.FIELDS,**al.FIELDS,**ream.FIELDS,**blind.FIELDS,**prep.FIELDS,**back.FIELDS}
GROUPS={h:{**entries,**ream.GROUPS.get(h,{}),**blind.GROUPS.get(h,{}),**prep.GROUPS.get(h,{}),**back.GROUPS.get(h,{})}for h,entries in GROUPS.items()}
RIM_NOTICE='反面倒角仅加工已贯通孔口，要求预钻实体毛坯逐孔同轴、同径。限副本验证。'
NOTICE='孔口 C0.3，NX 原生特征与柱段、通孔总深同时复核。按各孔独立选刀，包含钻尖和穿透量，限副本试算。'
# The first stage of a plate check is per opening. No operations are created
# until every opening has passed the complete plate and source-row checks.
def net_demo_top(p,bound,results):
    """Treat the net top as a datum only after the original through-hole route passes."""
    import WorkbenchCsvBores as bores
    cycles=bores.cycles
    if ('shape' in bound or bound.get('hole',{}).get('sha256')!=cycles.DEMO or
            len(results)!=2 or len(p.get('template_matches',[]))!=2):return results
    try:
        binding=p['workbench_binding'];cfg=p['config'];setup=cfg['setup_binding'];a=p['analysis']
        if (binding['resources']!=bound or cfg['automatic_sources']!=bound or binding.get('hole_intents')
            or bound['tool_library']['sha256']!=cycles.EXAMPLE or a['part_tag']!=setup['part_tag']
            or a['body_tag']!=setup['body']['tag'] or not setup['blank'] or not cycles.net_block(p)
            or any(type(v) not in (int,float) for v in setup['blank']['offsets'].values())
            or any(type(cfg[k]) not in (int,float) for k in ('stock_top','stock_side','stock_bottom'))):return results
        top,=[r for r in results if r['kind']=='top_region']
        hole,=[r for r in results if r['kind']=='through_bore']
        m,=[v for v in p['template_matches'] if v['feature_id']==top['feature_id']]
        h,=[v for v in p['template_matches'] if v['feature_id']==hole['feature_id']]
        if (m['role']!='frame' or m['kind']!='top_region' or m['source']!=bound['frame'] or m['rows']
            or m['status']!='unsupported' or top['level']!='P5' or top['state']!='suggestion'
            or top['source'] or top['stages'] or top['thread_data'] or len(m['face_tags'])!=1
            or not m['face_tags']==top['face_tags']==m['descriptor']['seed_face_tags']
            or m['descriptor']['side_face_tags'] or not close(m['descriptor']['level_z_mm'],a['bounds'][5])
            or h['role']!='hole' or h['kind']!='through_bore' or h['threads'] or h['errors']
            or h['descriptor']!=hole['dimensions'] or hole['source']['sha256']!=cycles.DEMO):return results
        ref=dict(top,kind='exterior',level='REF',state='reference',name='净尺寸顶面，仅作通孔原表基准')
        ref.pop('suggestions',None)
        proposed=[ref if r is top else r for r in results]
        query=dict(items=proposed,tool_library=bound['tool_library'])
        # Reuse the full six-plane, cylinder, STEP1HOLE, row and tool validation.
        # No reference or partial route survives a failed check.
        if bores.independent(dict(p,process_lookup=query)):return proposed
    except (KeyError,IndexError,TypeError,ValueError,AttributeError,ImportError):pass
    return results

def rear_top(p,m):
    # Without a shape table NX returns the already-finished top as a planar
    # reference. Require one full top face on this specific rear plate.
    if m.get('kind')!='top_region' or m.get('rows') or m.get('status')!='unsupported':return False
    b=p.get('workbench_binding',{}).get('resources',{})
    if 'shape'in b or b.get('hole',{}).get('sha256')!=rim.STEEL:return False
    a=p['analysis'];box=a['bounds']
    up=[f for f in a['faces'] if f['uf_type']==22 and (f.get('normal')or [0,0,0])[2]>.99999]
    return (len(up)==1 and m['face_tags']==[up[0]['tag']]==m['descriptor'].get('seed_face_tags')
            and same(up[0]['bounds'],[box[0],box[1],box[5],*box[3:]]))

def plate_scope(p):
    # The existing multi-feature workflows retain their own region assignments.
    if blind.scope(p):return True
    openings=0
    for m in p['template_matches']:
        if m['kind']=='countersunk_through_bore' and m['role']=='hole':openings+=1
        elif m['kind']=='exterior' or rear_top(p,m):continue
        elif m['kind']=='surface' and m['status']=='no_match' and not m['face_tags'] and not m['rows']:continue
        else:return False
    return 1<=openings<=12 and len(p['analysis']['faces'])==6+openings*2

import WorkbenchCsvBoreMill as bm

def group(r):
    if bm.enabled(r):return True
    h=(r.get('source')or{}).get('sha256')
    if blind.active(r):return True
    return h in TABLES and r['kind']=='countersunk_through_bore' and r['source'].get('line') in GROUPS[h]

def row(a):
    if bm.row(a):return a['process_type']!='13'
    return a.get('csv_sha256') in TABLES and a.get('row_sha256') in FIELDS

def common(a):
    import WorkbenchCsvBores as bo
    h=a['csv_sha256'];v=FIELDS[a['row_sha256']]
    parts=blind.NATIVE if blind.row(a) else rim.NATIVE if h in rim.REAR or h==al.FRONT else bo.PARTS
    require(a['nx_subtype'] and a['nx_builder']==('PlanarMillingBuilder' if ream.planar(a) else 'PointToPointBuilder') and
        a['native_sha256']==parts[v[0]] and
        (a['template'],a['subtype'],a['tool'],a['process_type'])==v,'原始钻孔模板、工序或刀具变化')
    if 'cycle_library_sha256'in a:
        require(h in (al.FRONT,al.BACK) and a['cycle_library_sha256'] in (al.LIB,al.SPECIAL),'替代主刀库绑定不符')
        return a['cycle_library_sha256']
    return bo.PAIRS[h][1]

def half_angle(a):
    lib=common(a)
    if lib==al.SPECIAL:
        key=(a.get('drill_candidate')or{}).get('source_id') if a['tool']=='{自动}' else uid(a)
        require(isinstance(key,str) and key.startswith(lib+':'),'专用刀具版钻头标识不符')
        return math.radians(59.) if key in al.OLD_DRILL_IDS else math.pi/3
    return math.radians(59.) if lib==al.LIB or prep.alloy(a) else math.pi/3

def exact(a):
    if not row(a) or a['tool']!='{自动}':return False
    lib=common(a)
    c=a.get('drill_candidate')or{}
    m=re.fullmatch(r'(?:ZT|Z)(\d+(?:\.\d+)?)',c.get('name',''))
    return bool(((m and close(float(m[1]),c['diameter_mm'])) or prep.alloy(a)) and
        c['mode']=='143374_first_eligible_after1467B0_diameter_desc' and not c['below_segment_depth']
        and re.fullmatch(lib+r':\d+:\d+',c['source_id']) and c['reach_verified'] is False
        and c['segment_depth_mm']+.3+1.5+c['diameter_mm']*.5/math.tan(half_angle(a))<=c['flute_mm'])

def uid(a):
    if bm.row(a):return bm.uid(a)
    lib=common(a)
    require(a['unique_tool'],'原工序尚未绑定刀具')
    if a['tool']=='{自动}':
        require(exact(a),'钻头名称与直径、库或长度不一致')
        return a['drill_candidate']['source_id']
    require((lib,a['tool'])in IDS,'所选刀库缺少原表指定刀具 '+a['tool'])
    return lib+':'+IDS[lib,a['tool']]

def eligible(r):
    if bm.enabled(r):return bm.valid(r)
    import WorkbenchCsvCycles as cycles
    h=r['source']['sha256'];line=r['source']['line']
    name,(lo,hi),keys=GROUPS[h][line]
    d=r['dimensions'];dia=d['diameter_mm']
    pointed=blind.active(r)
    rear=h in rim.REAR and not pointed
    pilot=prep.sequence(h,line)
    if pointed!=(line in blind.GROUPS[h]):return False
    if not (r['name']==name and r['level']=='P1' and r['state']=='csv' and not r['thread_data']
            and r['base_status']=='unknown' and (prep.NOTICE if pilot else blind.NOTICE if pointed else RIM_NOTICE if rear else NOTICE) in r['limits'] and len(r['stages'])==len(keys)
            and lo<=dia<=hi and (blind.dimensions(d) if pointed else cycles.dimensions(d,group=True))
            and all(a['line']==line+8+j and a['csv_sha256']==h and a['row_sha256']==keys[j]
                    and uid(a) for j,a in enumerate(r['stages']))):return False
    if any('cycle_library_sha256'in a for a in r['stages']):
        lib=common(r['stages'][0])
        if lib not in (al.LIB,al.SPECIAL) or al.notice({'sha256':lib}) not in r['limits']:return False
        if not all(a.get('cycle_library_sha256')==lib for a in r['stages']):return False
    if ream.sequence(h,line):return ream.eligible(r)
    if rear:
        a,=r['stages'];width=float(a['parameter_source']['side_stock'])
        if rim.contour(a):
            return (close(width,-.3) and close(float(a['parameter_source']['bottom_offset']),2.3)
                    and d['depth_mm']>2. and dia>6. and not r['thread_data'])
        finish_rim=back.sequence(h,line)
        if finish_rim and not back.eligible(r):return False
        expected=back.width(name) if finish_rim else .3
        return (close(width,expected) and a['process_type']=='17' and a['tool']in ('DJ6','DJ6_1','DJ10')
            and dia*.5+width<= (3. if a['tool']in ('DJ6','DJ6_1')else 5.)
            and dia*.5+width<d['depth_mm']+expected)
    start,deep,finish=r['stages'];pick=deep['drill_candidate']
    depth=float(start['parameter_source']['specified_depth'])
    width=float(finish['parameter_source']['side_stock'])
    opening=dia*.5+width
    bevel=prep.WIDTH[name] if pilot else .3
    if prep.alloy(deep) and (not pilot or prep.ALLOY_NOTE not in r['limits']):return False
    if pilot and not (opening<d['depth_mm']+bevel and
            d['depth_mm']+bevel+1.5+dia*.5/math.tan(half_angle(deep))<=pick['flute_mm']):return False
    return (close(pick['diameter_mm'],dia) and close(pick['segment_depth_mm'],d['depth_mm'])
        and close(width,bevel) and 0<depth<=opening and depth<d['depth_mm']+bevel
        and opening<=(3. if finish['tool']in ('DJ6','DJ6_1','倒角刀D6')else 5.))

def candidate(p,item,ref):
    m=p['original_hole_matches'][item['feature_id']];h=ref['sha256']
    require(h in TABLES and item['role']=='hole' and item['kind']in ('countersunk_through_bore',blind.KIND)
        and item['source']==ref and item['status']==m['status']=='unknown' and not item['threads']
        and m['source_identity_verified'] and m['source']['sha256']==h and m['source']['path']==ref['path']
        and item['errors']==m['errors']==['UNRESOLVED_CONDITIONAL_CANDIDATES'],'孔特征、螺纹意图或原表状态异常')
    candidates=[c for c in m['candidates']if c['status']!='rejected']
    if h in back.GROUPS and ream.requested(p,item):
        candidates=back.pick(p,item,h,candidates)
    elif prep.requested(p,item):
        prep.verify(p,item,ref)
        candidates=[c for c in candidates if prep.sequence(h,c['source']['line'])]
        require(candidates,'没有相符的螺纹底孔原工序')
    elif ream.requested(p,item):
        ream.verify(p,item,ref)
        candidates=[c for c in candidates if ream.sequence(h,c['source']['line'])]
        require(candidates,'已标注铰孔，当前孔径或孔表没有核实过的完整铰孔工序')
    else:require(not any(ream.sequence(h,c['source']['line'])for c in candidates) or len(candidates)>1,
        '原表要求铰孔，需要在圆柱面指定 XC_HOLE_FINISH=REAM')
    if (len(candidates)>1 and h==rim.STEEL and
            any(c['source']['line'] in rim.CONTOURS for c in candidates) and
            any(c['source']['line'] not in rim.CONTOURS for c in candidates)):
        raise ValueError('普通孔与专用孔同时命中。仅图纸明确普通孔且只做背面倒角时，在孔圆柱面设置 XC_HOLE_FINISH=PLAIN_RIM_ONLY，专用孔按图纸另核')
    require(len(candidates)==1,'需要唯一工艺块，当前候选为 '+('、'.join(c['name']for c in candidates)or'无'))
    c=candidates[0];line=c['source']['line']
    require(not back.sequence(h,line) or ream.requested(p,item),
        '精孔或螺纹底孔的反面倒角要求标注 XC_HOLE_FINISH=REAMED_RIM_ONLY 或 THREAD_PILOT_ONLY')
    require(not prep.sequence(h,line) or prep.requested(p,item),
        '此条件仅加工螺纹底孔，要求圆柱面 XC_HOLE_FINISH=THREAD_PILOT_ONLY')
    require(line in GROUPS[h] and c['source']['sha256']==h and c['source']['path']==ref['path']
        and c['name']==GROUPS[h][line][0] and c['tier']=='generic' and c['status']=='unknown'
        and c['diagnostics']==['CONICAL_ENTRY_DEPTH_FILTER_UNQUALIFIED'] and c['depth_filter_enabled']
        and c['block_id']==h+':'+str(line) and c['segment_line']==line+4
        and c['row_lines']==list(range(line+8,line+8+len(GROUPS[h][line][2]))),'只支持已核实的完整通孔块')
    return c

def choose(p,item,ref,table):
    import xc_template_match as tm,WorkbenchCsvCycles as cycles
    c=candidate(p,item,ref)
    line=c['source']['line']
    name,rng,keys=GROUPS[ref['sha256']][line]
    seg=cycles.geometry(p,item,group=True)
    if any(FIELDS[k][2]=='DJ6_1'for k in keys):
        require(al.selected(p['workbench_binding']['resources']['tool_library'],ref['sha256']),
            '原表指定 DJ6_1，当前主刀库无此刀。可整库确认铝-自动钻孔刀库-2后重新匹配')
    if ref['sha256'] in rim.REAR and item['kind']!=blind.KIND:check_pilot(p,seg)
    block,=[b for b in table['blocks']if b['id']==c['block_id']]
    cond,=block['segments']
    rows=[tm._row(q)for q in table['rows']if q['block_id']==block['id']]
    color=150 if (ream.sequence(ref['sha256'],line) and close(seg['diameter'],5.)) or (
        back.sequence(ref['sha256'],line) and name=='精孔D5.0穿') else 0
    require(block['family']==(12 if item['kind']==blind.KIND else 11) and block['name']==name and cond['color']==color and not (cond['attribute_title'] or cond['attribute_value'])
        and tuple(cond['diameter_range'])==rng and rng[0]<=seg['diameter']<=rng[1]
        and cond['depth_range'][0]<=item['descriptor']['depth_mm']<seg['depth']<=cond['depth_range'][1]
        and [r['line']for r in rows]==c['row_lines'] and tuple(r['row_sha256']for r in rows)==keys
        and all(r['hole_segment']=='0' for r in rows),'未通过直径、深度或原表行复核')
    return name,line,rows

def check_pilot(p,seg):
    from WorkbenchCsvPilot import openings,MARKER
    data=p['workbench_binding'].get('prebore')or{}
    count=sum(m['role']=='hole'for m in p['template_matches'])
    require(data.get('name')==MARKER and same(data['bounds'],p['analysis']['bounds'])
        and len(openings(data))==count,'反面倒角要求提供逐孔对应的独立预钻实体毛坯')
    require(sum(same(q['center_xy'],seg['center'][:2]) and close(q['diameter'],seg['diameter'])
        for q in openings(data))==1,'预钻毛坯底孔与成品孔段不同轴或不同径')

def check_plate(p,rows):
    if any(bm.enabled(t)for t in rows):return bm.plate(p,rows)
    import WorkbenchCsvCycles as cycles
    import WorkbenchCsvBores as bo
    source=p['workbench_binding']['resources']['hole']
    lib=p['process_lookup']['tool_library']
    require(plate_scope(p) and (bo.selected(lib,source['sha256']) or al.selected(lib,source['sha256']))
        and all(common(a)==lib['sha256'] for r in rows for a in r['stages']),'孔表与刀库配对不符')
    matches=[x for x in p['template_matches']if not (x['kind']=='surface' and x['status']=='no_match'
        and x['face_tags']==[] and x['rows']==[])]
    require(len(rows)==len(matches)-1 and sum(x['kind']=='exterior' or rear_top(p,x) for x in matches)==1 and len({r['feature_id']for r in rows})==len(rows)
        and all(group(r)for r in rows),'孔板含待核对区域')
    pointed=all(blind.active(r)for r in rows)
    require(pointed or not any(blind.active(r)for r in rows),'不同终止类型需分别核对')
    faces=set();circles=[]
    for r in rows:
        m,=[x for x in p['template_matches']if x['feature_id']==r['feature_id']]
        c=candidate(p,m,source)
        require(eligible(r) and r['name']==c['name'] and r['source']==dict(source,line=c['source']['line'])
            and r['dimensions']==m['descriptor'] and r['face_tags']==m['face_tags']
            and not faces.intersection(r['face_tags']),'加工区域不唯一或原表状态变化')
        if pointed:blind.check_tip(p,r)
        faces.update(r['face_tags'])
        seg=cycles.geometry(p,m,group=True)
        if source['sha256'] in rim.REAR and not pointed:check_pilot(p,seg)
        center=seg['center'];radius=seg['diameter']/2+prep.width(p,m)
        require(all(math.dist(center,q)>radius+v for q,v in circles),'孔口或倒角相交')
        circles.append((center,radius))
    require(len(faces)==(3 if pointed else 2)*len(rows),'孔壁和锥面数量不完整')
    return True

def source(a,selected):
    if bm.row(a):return bm.tool(a,selected)
    require(not selected['reasons'] and selected['selected_id']==uid(a),'刀具记录或几何与孔不一致')
    if a['process_type']in ('12','14') and a['tool']!='{自动}':return ream.check_source(a,selected)
    if a['process_type']=='12':
        dim=selected['dimensions_mm'];params=selected['fields']
        d=a['drill_candidate']['diameter_mm'];tip=.5*d/math.tan(half_angle(a))
        require(selected['codes']==[0,2,0] and selected['family']=='drill' and close(d,dim['D'])
            and selected['name']==a['drill_candidate']['name'] and close(params['230']['value'],2.*math.degrees(half_angle(a)))
            and abs(params['240']['value']-tip)<=.00051 and close(dim['FL'],a['drill_candidate']['flute_mm'])
            and dim['FL']<=dim['L'] and not dim['R'],'原表钻头直径、刀型或钻尖长度不符')
    return selected
