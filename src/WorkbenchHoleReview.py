"""Explain held original hole chains without changing the source winner or authorizing a cut."""
import math

MARK='原表暂缓 · '
OPTION='同表工艺 · '
RISK='孔段核对 · '
TAGS=(MARK,OPTION,RISK)

def require(value,why):
    if not value:raise ValueError(why)

def same(a,b):return abs(float(a)-float(b))<=1e-6

def entry(analysis,seg):
    """Prove a straight vertical cylinder reaches an upward plane at a full original circle."""
    tags={v['tag']:v for v in analysis['faces']}
    seed=seg['face_tag'];f=tags[seed]
    if not (f['uf_type']==16 and f['sense']==-1 and same(abs(f['direction'][2]),1.)
        and same(f['radius']*2,seg['diameter']) and same(f['bounds'][5],seg['top_z'])):return False
    candidates=[]
    for e in analysis.get('edges',()):
        if seed not in e['face_tags'] or not e.get('circular'):continue
        a=e.get('arc_geometry')
        if not a or not same(a['center'][2],seg['top_z']):continue
        candidates.append(e)
    if len(candidates)!=1:return False
    e=candidates[0];a=e['arc_geometry']
    other=[x for x in e['face_tags'] if x!=seed]
    if len(other)!=1:return False
    top=tags[other[0]]
    return (e['body_tag']==analysis['body_tag'] and e['tag']in f['edge_tags']and e['tag']in top['edge_tags']
            and same(abs(a['axis'][2]),1.) and same(a['sweep_radians'],math.tau) and same(a['radius'],f['radius'])
            and math.dist(a['center'][:2],f['point'][:2])<=1.e-6 and top['uf_type']==22 and same(top['normal'][2],1.)
            and same(top['bounds'][2],seg['top_z']) and same(top['bounds'][5],seg['top_z']))

def source_blocks(plan,item,ref,cache):
    import xc_hole_matching as hm,xc_hole_strategy as hole
    h=ref['sha256']
    key=item['feature_id']
    prior=plan['original_hole_matches'][key]
    idx=prior['feature']['source']['hole_index']
    feature=hm.feature_from_analysis(plan['analysis'],idx)
    fresh=hm.match_hole(feature,source_profile=dict(path=ref['path'],sha256=h,units='mm'),selection_policy='source_order')
    require(fresh['status']=='matched' and fresh['source_identity_verified'] and feature['id']==key
            and all(fresh[k]==prior[k] for k in ('feature_sha256','matching_block_ids','preferred_block_ids','original_winner_id'))
            and fresh['selected_block']['source']['line']==item['source']['line']
            and fresh['selected_block']['name']==item['name'],'孔段、条件或原表顺序变化')
    if h not in cache:
        data=hole.load_hole_table(ref['path'],interpretation_units='mm',expected_sha256=h)
        cache[h]=({b['id']:b for b in data['blocks']},{a['source']['line']:a for a in data['rows']})
    blocks,raw=cache[h]
    choices=[];selected=fresh['original_winner_id']
    for bid in fresh['preferred_block_ids']:
        b=blocks[bid]
        ops=[raw[j]for j in b['row_lines']]
        require(ops and all(a['block_id']==bid and a['source']['sha256']==h for a in ops),'候选工序缺行')
        if bid==selected:
            require(b==fresh['selected_block'] and len(ops)==len(item['stages']) and all(
                q['parameter_source']==a['fields'] and q['row_sha256']==a['source']['row_sha256'] and
                q['csv_sha256']==h and q['line']==a['source']['line'] and q['tool']==a['fields']['tool_name'] and
                q['subtype']==a['fields']['subtype'] for q,a in zip(item['stages'],ops)),'已绑定原表行或刀具不一致')
        choices.append((bid==selected,b,ops))
    require(sum(selected for selected,_,_ in choices)==1,'首选工艺块缺失')
    return feature,choices

def library(plan,cache):
    import WorkbenchCsvTools as tools
    ref=plan['process_lookup']['tool_library'];identity=ref['sha256']
    require(ref==plan['workbench_binding']['resources']['tool_library'],'与工作台已绑定刀库不一致')
    key=(identity,ref['path'])
    if key not in cache:cache[key]=tools.Library(ref)
    return cache[key]

def cone_limit(analysis,seg,cone,drill,tip):
    """Axial contact limit for two full coaxial cones, measured from the cylinder entry."""
    seed=seg['face_tag'];end=cone['face_tag'];edge=cone['junction_edge_tag']
    face,=[f for f in analysis['faces'] if f['tag']==end]
    wall,=[f for f in analysis['faces'] if f['tag']==seed]
    e,=[v for v in analysis['edges'] if v['tag']==edge]
    arc=e['arc_geometry']
    r=seg['diameter']/2;depth=cone['depth'];z=seg['bottom_z'];x,y=wall['point'][:2]
    require(0.<drill*.5<=r and 0.<depth and tip>0. and 0.<seg['depth'] and
        same(seg['top_z']-z,seg['depth']) and same(cone['junction_z'],z) and
        math.dist(cone['apex'],[x,y,z-depth])<1e-6 and
        face['uf_type']==17 and face['sense']==-1 and face['edge_tags']==[edge] and
        same(abs(face['direction'][2]),1.) and same(face['radius2'],math.atan2(r,depth)) and
        same(face['uv_bounds'][1]-face['uv_bounds'][0],math.tau) and
        same(2.*math.degrees(face['radius2']),cone['included_angle_degrees']) and
        math.dist(face['bounds'],[x-r,y-r,z-depth,x+r,y+r,z])<1e-6 and
        wall['uf_type']==16 and wall['sense']==-1 and same(abs(wall['direction'][2]),1.) and
        same(wall['radius'],r) and same(wall['bounds'][2],z) and same(wall['bounds'][5],seg['top_z'])
        and edge in wall['edge_tags'] and e['circular'] and e['body_tag']==analysis['body_tag']
        and sorted(e['face_tags'])==sorted([end,seed]) and same(arc['radius'],r)
        and same(arc['sweep_radians'],math.tau) and same(abs(arc['axis'][2]),1.)
        and math.dist(arc['center'],[x,y,z])<1e-6,'孔底锥面、圆边或轴线不一致')
    # The radial gap is linear. The two extrema are the apex and drill shoulder.
    shoulder=tip+depth*(1.-drill*.5/r)
    return seg['depth']+min(depth,shoulder)

def drill_note(plan,it,stage,seg,cache):
    lib=library(plan,cache)
    pick=stage.get('drill_candidate')
    tool=lib.read_source(pick['source_id']) if pick else lib.read(stage['tool'])
    dim=tool['dimensions_mm'];dia,fl=dim['D'],dim['FL'];f=tool['fields']
    angle=f['230']['value']
    require(tool['family']=='drill' and 0.<fl<=dim['L'] and 0.<angle<180. and 0.<dia<=seg['diameter']+1.e-6,'钻头规格不符')
    if pick:
        require(pick['name']==tool['name'] and same(dia,pick['diameter_mm']) and same(fl,pick['flute_mm'])
                and same(seg['depth'],pick['segment_depth_mm']),'候选与原库记录不一致')
    tip=dia*.5/math.tan(math.radians(angle/2))
    require(abs(tip-f['240']['value'])<=.00051,'钻尖长度与原库记录不符')
    a=stage['parameter_source']
    if it['kind']=='through_bore' and a['depth_type']=='14' and same(float(a['top_offset']),0.):
        extra=float(a['bottom_offset'])
        require(0<=extra<math.inf,'穿出量不明')
        travel=seg['depth']+extra+tip
        if fl<travel:
            return '第 %d 行 %s 孔深 %g + 穿出 %g + 钻尖 %.3f = %.3f mm，刃长 %g mm，差 %.3f mm，禁止生成'%(
                stage['line'],tool['name'],seg['depth'],extra,tip,travel,fl,travel-fl)
    if it['kind']=='cone_bottom_bore':
        cone=plan['original_hole_matches'][it['feature_id']]['feature']['source']['conical_bottom']
        require(cone['face_tag'] in it['dimensions']['cone_face_tags'] and same(seg['bottom_z'],cone['junction_z']),'锥底关联不一致')
        limit=cone_limit(plan['analysis'],seg,cone,dia,tip)
        note='孔底锥角 %.3f°、锥深 %g mm，%s 钻尖 %g°、长 %.3f mm，原底余量 %g mm'%(
            cone['included_angle_degrees'],cone['depth'],tool['name'],angle,tip,float(a['floor_stock']))
        if (not pick and a['depth_type']=='11' and a['start_type']=='11' and
                same(a['top_offset'],0.) and float(a['floor_stock'])<0 and entry(plan['analysis'],seg)):
            target=limit-float(a['floor_stock'])
            note+='。第 %d 行钻尖从孔口到锥面接触时为 %.3f mm，按负余量推算为 %.3f mm，超出 %.3f mm，禁止生成'%(
                stage['line'],limit,target,target-limit)
        return note
    return ''

def alternate_drill(plan,it,row,seg,cache):
    import WorkbenchCsv as csv
    lib=library(plan,cache)
    fields=row['fields'];line=row['source']['line']
    pick=csv.sized_drill(row,it['dimensions'],lib.ref,lib.raw)
    stage=dict(tool=fields['tool_name'],parameter_source=fields,line=line,drill_candidate=pick)
    note=drill_note(plan,it,stage,seg,cache)
    detail='备选第 %d 行自动选刀 %s（原库索引 %s，刃长 %g mm），仅供核对，未执行'%(
        line,pick['name'],pick['source_id'].split(':')[1],pick['flute_mm'])
    return detail+('。'+note if note else '')

def sharp_bore_option(plan,it,feature,seg):
    """Offer a whole-set replan, never substitute part of a chain or modify current choices."""
    import WorkbenchCsvMilling as mill, WorkbenchCsvTools as ct, WorkbenchXctool as xc
    import xc_hole_matching as hm,xc_part_process_config as cfg
    from pathlib import Path
    import hashlib
    binding=plan['workbench_binding'];refs=binding['resources']
    if (it['kind']!='blind_bore' or it.get('thread_data') or binding.get('hole_intents') or
        plan.get('thread_chains') or not same(seg['diameter'],12.) or not same(seg['depth'],15.) or
        not entry(plan['analysis'],seg) or len(it['face_tags'])!=2 or
        it['source']['sha256']!='5bfae99e239e9554b54f68ef9b40c43e5aa0e487f21a4f5c03044b4e0bf94f38' or
        it['source']['line']!=500 or plan['process_lookup'].get('context') or
        refs['shape']['sha256']!='c831e09bd14053c777a0ccce9aa88328c92c6a840f139ec443d21af9aa9e0d0d' or
        refs['frame']['sha256']!='2c249308bae165221c5e9b6b7e50a5caf3c0941029f9d5f851c218f9520888a7'):return ''
    orig,=feature['segments']
    if not orig.get('attributes_complete') or orig['attributes'] or orig['end_extension_present']:return ''
    a=plan['analysis'];faces={f['tag']:f for f in a['faces']}
    wall=faces[seg['face_tag']]
    floor,=[faces[t]for t in it['face_tags'] if t!=wall['tag']]
    x,y=wall['point'][:2];z=seg['bottom_z']
    if not (a['units']=='mm' and len(wall['edge_tags'])==2 and floor['uf_type']==22 and
          len(floor['edge_tags'])==1 and same(floor['normal'][2],1.) and
          math.dist(floor['bounds'],[x-6,y-6,z,x+6,y+6,z])<1.e-6 and
          same(wall['bounds'][2],z) and same(seg['top_z'],a['bounds'][5]) and
          [plan['config'][k]for k in ('stock_side','stock_bottom','stock_top')]==[1.,0.,1.]):return ''
    edge,=[e for e in a['edges'] if e['tag']==floor['edge_tags'][0]]
    arc=edge['arc_geometry']
    if not (edge['body_tag']==a['body_tag'] and edge['tag']in wall['edge_tags'] and edge['circular'] and
            set(edge['face_tags'])==set(it['face_tags']) and same(arc['radius'],6.) and
            same(arc['sweep_radians'],math.tau) and math.dist(arc['center'],[x,y,z])<1.e-6):return ''
    catalog=plan['process_lookup']['inventory']['sources']
    def resource(role,digest):
        t,=[v for v in catalog if v['role']==role and v['sha256']==digest]
        require(t['library']=='XCWB_V9_Complex' and hashlib.sha256(Path(t['path']).read_bytes()).hexdigest()==digest,
                '备选工艺资源变化')
        return t
    frame=resource('frame','84d1ff0fc91cfc02aa23e634501edfe87ad5b91c6f232a7fe18d45efd3e4ff2a')
    hole=resource('hole',mill.HOLE)
    fresh=hm.match_hole(feature,source_profile=dict(path=hole['path'],sha256=mill.HOLE,units='mm'),selection_policy='source_order')
    require(fresh['status']=='matched' and fresh['source_identity_verified'] and fresh['selected_block']['source']['line']==27 and
            [(r['source']['line'],r['fields']['process_type'],r['fields']['tool_name']) for r in fresh['rows']]==
            [(32,'13','D6-粗'),(33,'29','D6-粗'),(34,'13','D6-粗')],'备选孔表无对应三步工艺')
    ref=xc.item(cfg,'tool_library','installed::XCWB_V9_Complex')
    tool=ct.Library(ref).read('D6-粗')
    require(ref['sha256']==mill.LIBRARY and tool['selected_id']==mill.LIBRARY+':26:12007' and
        same(tool['dimensions_mm']['D'],6.) and tool['dimensions_mm']['FL']>=seg['depth'],'备选刀库不符')
    return RISK+'尖边备选 · 核对 6061 与吸盘条件后，可选 XCWB_V9_Complex、%s、%s，保留吸盘外形表，重新自动匹配。粗铣 → 清底 → 精铣，无倒角。尚未切换，需整件复验。'%(frame['name'],hole['name'])

def review(plan,it,cache):
    src=it['source'];stages=it['stages']
    out=[MARK+'%s（%d 步，未执行）'%(it['name'],len(stages))]
    out.extend(m for m in it.get('limits',[]) if any(k in m for k in ('螺距','牙深','钻尖长','平底孔','丝锥')))
    ref=plan.get('workbench_binding',{}).get('resources',{}).get('hole')
    if not ref or ref['sha256']!=src.get('sha256')or it['kind']not in ('through_bore','blind_bore','cone_bottom_bore'):
        return out
    try:
        feature,options=source_blocks(plan,it,ref,cache)
        seg,=it['dimensions']['axial_segments']
        original,=feature['segments']
        require(original['face_tag']==seg['face_tag'] and same(original['diameter_mm'],seg['diameter'])
            and same(original['cylinder_depth_mm'],seg['depth']) and same(seg['top_z']-seg['bottom_z'],seg['depth']),'孔段尺寸不一致')
        if len(options)>1:
            out.append(RISK+'%d 个同级候选，原表按行序优先。各套工序互斥，不自动叠加或替换'%len(options))
        chamfers=[];alternates=[]
        for winner,block,ops in options:
            seq=[a['fields']['subtype'] for a in ops]
            lines=block['row_lines']
            out.append(OPTION+'%s %s（第 %d–%d 行）%s'%('首选'if winner else '备选',block['name'],lines[0],lines[-1],' → '.join(seq)))
            for a in ops:
                f=a['fields']
                if not winner and f['subtype']=='G83' and f['tool_name']=='{自动}':
                    alternates.append(a)
                if f['subtype']in('DRILL_CHAMFER','PLANAR_CHAMFER') and float(f['side_stock']):
                    chamfers.append('第 %d 行 C%g'%(a['source']['line'],abs(float(f['side_stock']))))
        if any(a['subtype']=='G85'for a in stages) and original.get('attributes',{}).get('XC_HOLE_FINISH')!='REAM':
            out.append(RISK+'未见圆柱面铰孔标注，不能仅按孔径决定是否铰孔')
        if chamfers:
            reason=('完整圆边直接连接孔壁和上平面，模型未见入口倒角'if entry(plan['analysis'],seg)else '入口倒角几何仍须核实')
            out.append(RISK+reason+'。'+ '、'.join(chamfers))
        for stage in stages:
            if stage['subtype']=='G83':
                note=drill_note(plan,it,stage,seg,cache)
                if note:out.append(RISK+note)
        for row in alternates:out.append(RISK+alternate_drill(plan,it,row,seg,cache))
        if chamfers and it['kind']=='blind_bore':
            option=sharp_bore_option(plan,it,feature,seg)
            if option:out.append(option)
    except (KeyError,ValueError,IndexError,TypeError,OverflowError,OSError,RuntimeError,AttributeError) as ex:
        out.append(RISK+'候选复核未完成，保留暂缓。'+str(ex)[:105])
    return out
