"""Source identities for D12 blind pilot, rough, finish and rim operations."""
from WorkbenchCsvExterior import require
from WorkbenchCsvPilot import same,close
import math
TABLES=('b694af540641432889f042e923a49047d098017bfa4dd45d03baa46620899150', '5bfae99e239e9554b54f68ef9b40c43e5aa0e487f21a4f5c03044b4e0bf94f38')
NATIVE='f5c3323af51c540de97eab5f64a558f99a5ef4fb32d8ef047aedc931c4e40a5a'
ROWS={508: ('2d04f069966352663026c42519387fe10af3259c8ff512ece31fdabc97ad4d4b',
       'G81',
       'PointToPointBuilder',
       '倒角刀D6',
       '11',
       '671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d:47:21679'),
 509: ('da7372d592f49831be3ff402985783f38482586dedc5c10820f8d4b35ef82d1a',
       'G83',
       'PointToPointBuilder',
       'Z10',
       '12',
       '671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d:147:67436'),
 510: ('84367dbfa43f7d894e9b66ca9b0cb72aad88db9d4fda491d621648f81dfb767e',
       '孔铣',
       'CylinderMillingBuilder',
       'D6-粗',
       '13',
       '671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d:26:12007'),
 511: ('687193574cdc15defd4a0274ffd0eb1d8e41e0ecf743f2d4c234693e9ffde655',
       '孔铣-精',
       'CylinderMillingBuilder',
       'D6-精',
       '13',
       '671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d:39:17995'),
 512: ('1f19671a4ba3341ed6afca1b5bd7f5f68c5734b3ef75d97696085bd5e2c16930',
       'PLANAR_CHAMFER',
       'PlanarMillingBuilder',
       '倒角刀D6',
       '18',
       '671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d:47:21679')}


# Native table identity, source row digest and the exact FBSJ tool record are
# independent. A shared tool name cannot authorize another library or table.
STEEL=('375fd5751c2f93b8bfc26bcf4661b42093ed3b2152128873e47bb1e6c65930c2', '7e8aa450daec4cf38ed9f28e71793cfbcc0379f5889265c3c48d29bc16795b6a')
ALUMINIUM=('5c4ac90cdb36583a77fb61fad86c520a2f2905568fd5ef3d0ada07657be36c43', 'd4b8cb91eff1ad26752f1ecc585f48ecf3f9327dfb011a2d30d13d6c40d56c6f')
STEEL_NATIVE='a22a5c0cec34ce72f2efd21d878a900aa65844a7ca34d95916f60a9994d51f22'
FBSJ='8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f'
STEEL_ROWS={
    508: ('5eea1165f0fdf45c0974a489e82127a13542ee084c733356fa78299ebceec918', 'G81', 'PointToPointBuilder', 'ZXZ3', '11', FBSJ+':20:9232'),
    509: ('0aa358353d1c15e8f8e071c5d11612a4c86f6f9dde59cd2451f5829b1b349fad', 'G83', 'PointToPointBuilder', 'ZT10', '12', FBSJ+':147:67441'),
    510: ('1a510ec28b3098f0472a5d2da6972a80c64e9d949c3b093322e867829fcacd27', '孔铣', 'CylinderMillingBuilder', 'D6', '13', FBSJ+':26:11997'),
    511: ('042ea34be766a0fe06845133d0c63e4d6e34c0f92f5c6ce8be26fa39d6850ff5', '孔铣-精', 'CylinderMillingBuilder', 'E6', '13', FBSJ+':39:17946'),
    512: ('a65ec2d5b448ad1f605f877021954af5037364b395a465f6ed0be85de82646a3', 'PLANAR_CHAMFER', 'PlanarMillingBuilder', 'DJ6', '18', FBSJ+':47:21606'),
}
STEEL_ROWS_DIFF={509: '1f8aa96ec5cfbff8a567ceda0e6282373135115b2f15a64ad788699566bc40ab',
 510: 'b3a6bff06b9a6ea6cabae5d0747d49174e5ba4e6dcfd0fb29301d8c5201aeeb9',
 511: '7dd26f2b6ca8ebfdbae7a7420344dfa4c4a4b0c55f23fea2d246ff5d35a98611',
 512: 'e998ce8de5de66b6591d0f5be9d0c6a7ccb6da515f4f5159456108395738867f'}
ALU_ROWS={
    508: ('f1bbe51e7723b04269f2316600baad17b8e15aadc082dbc8f37d43c296ffdeff', 'G81', 'PointToPointBuilder', 'DJ6', '11', FBSJ+':47:21606'),
    509: ('7508822de1054568f205c249c7b036dfd57979fd8a14cd31de6aca96d571b8b5', 'G83', 'PointToPointBuilder', 'ZT10', '12', FBSJ+':147:67441'),
    510: ('951cd303741d658c09671acde0344ecbdef94c6a13bd33d39b25a8908f60a5a1', '孔铣', 'CylinderMillingBuilder', 'D6', '13', FBSJ+':26:11997'),
    511: ('91ade61c3755d72597d5d72afec3148198e26e1e014e89ba4ba9832c3a1bd588', '孔铣-精', 'CylinderMillingBuilder', 'E6', '13', FBSJ+':39:17946'),
    512: ('85250e49ad55f6ac30d9824630a472ec34f314cc82186db2e4729956e01f75de', 'PLANAR_CHAMFER', 'PlanarMillingBuilder', 'DJ6', '18', FBSJ+':47:21606'),
}
ALU_ROWS_DIFF={512: 'c2cd4a954b66d375b622059760b03f87f8b3572b34918ee9b987869b6db8b912'}

def revised(rows,changes):
    return {line:(changes.get(line,spec[0]),)+spec[1:] for line,spec in rows.items()}

PROFILES={**{h:ROWS for h in TABLES},
    STEEL[0]:STEEL_ROWS, STEEL[1]:revised(STEEL_ROWS,STEEL_ROWS_DIFF),
    ALUMINIUM[0]:ALU_ROWS, ALUMINIUM[1]:revised(ALU_ROWS,ALU_ROWS_DIFF)}
TABLES=tuple(PROFILES)

def row(a):
    h=a.get('csv_sha256');n=a.get('line')
    return h in PROFILES and type(n)is int and n in PROFILES[h] and a.get('row_sha256')==PROFILES[h][n][0]

def uid(a):
    require(row(a),'精孔 D12 原表与行号不符')
    h=a['csv_sha256'];spec=PROFILES[h][a['line']]
    steel=h in STEEL
    require(a['nx_subtype'] and a['unique_tool'] and a['template']==('DK-45' if steel else 'DK-6061') and
            a['native_sha256']==(STEEL_NATIVE if steel else NATIVE) and
            tuple(a[k] for k in ('subtype','nx_builder','tool','process_type'))==spec[1:5],
            '精孔 D12 原行、原模板或指定刀具不符')
    return spec[-1]

def group(r):
    s=r.get('source')or{}
    return s.get('sha256') in TABLES and s.get('line')==500

NOTICE='已核对 NX 盲孔、C0.3 孔口与平底面。原表点钻、预钻、粗铣、精铣和倒角仅供副本验证。'

def prove(p,idx):
    from xc_frame_source_program import analysis_digest
    nr=p['nx_feature_recognition'];a=p['analysis'];h=a['holes'][idx-1]
    require(a['units']=='mm' and h['kind']==h['termination']=='unknown' and h['through']is False
        and nr['status']=='ok' and nr['restored'] and not nr['threads'] and nr['direction']==[0,0,1]
        and not h['entry_face_tags'] and not h['exit_face_tags'],'平底精孔需独立正向孔段')
    q,=h['segments'];base,=h['bottom_face_tags']
    fs={f['tag']:f for f in a['faces']};es={e['tag']:e for e in a['edges']}
    tag=q['face_tag'];c=fs[tag];floor=fs[base]
    x,y,z,X,Y,Z=a['bounds'];u,v,b=h['center'];j=q['bottom_z']
    require(len(fs)==len(a['faces']) and len(es)==len(a['edges']) and 8.-1.e-6<=Z-j<=20.+1.e-6 and
        0<idx<=len(a['holes']) and h['face_tags']==[tag] and z<j<b<Z and min(u-x,v-y,X-u,Y-v)>6.3 and
        same([q['diameter'],b,q['top_z'],h['entry_z'],h['bottom_z'],h['depth'],q['depth']],
            [12.,Z-.3,b,b,j,b-j,b-j]),'要求 D12、C0.3、总深 8 至 20 mm 与正底厚')
    upper,lower=sorted([es[k]for k in c['edge_tags']],key=lambda e:-e['arc_geometry']['center'][2])
    rim,=set(upper['face_tags'])-{tag};cone=fs[rim]
    k,=set(cone['edge_tags'])-{upper['tag']};lip=es[k]
    key,=set(lip['face_tags'])-{rim};top=fs[key]
    require(top['uf_type']==22 and same(top['normal'],[0.,0.,1.]) and close(top['point'][2],Z)
        and floor['uf_type']==22 and same(floor['normal'],[0.,0.,1.]) and floor['edge_tags']==[lower['tag']]
        and same(floor['bounds'],[u-6,v-6,j,u+6,v+6,j]) and not floor['attributes'] and floor['attributes_complete']
        and close(cone['radius2'],math.pi/4) and close(cone['normal'][2],math.sin(math.pi/4))
        and close(cone['radius'],6.3-Z+cone['point'][2]) and close(c['radius'],6.),'入口角度或平底面不符')
    for f,typ,rad,lo,hi in ((cone,17,6.3,b,Z),(c,16,6.,j,b)):
        require(f['uf_type']==typ and f['sense']==-1 and same(f['point'][:2],[u,v]) and
            close(abs(f['direction'][2]),1.) and close(f['uv_bounds'][1]-f['uv_bounds'][0],math.tau)
            and same(f['bounds'],[u-rad,v-rad,lo,u+rad,v+rad,hi]) and len(f['edge_tags'])==2
            and not f['attributes'] and f['attributes_complete'],'入口或孔壁有裁剪、方向错误或附加条件')
    for e,between,w,r in ((lip,[key,rim],Z,6.3),(upper,[rim,tag],b,6.),(lower,[base,tag],j,6.)):
        arc=e['arc_geometry'];s,t=e['vertices']
        require(e['circular'] and e['body_tag']==a['body_tag'] and sorted(e['face_tags'])==sorted(between)
            and all(e['tag']in fs[k]['edge_tags'] for k in between)
            and same(arc['center'],[u,v,w]) and close(arc['radius'],r) and close(abs(arc['axis'][2]),1.)
            and close(arc['sweep_radians'],math.tau) and same(s,t) and close(s[2],w)
            and close(math.hypot(s[0]-u,s[1]-v),r),'孔口或孔底边界无完整圆周证据')
    g,=[f for f in nr['features']if sorted(f['face_tags'])==sorted([tag,rim,base])]
    obs,=[o for o in g['observations']if o['mode']=='Parametric']
    nv=obs['parameters']['values']
    require(obs['type']=='STEP1POCKET' and not obs['parameters']['errors'] and
        same([nv['DEPTH'],nv['DEPTH_1'],nv['DIAMETER_1']],[Z-j,Z-j,12.]) and
        same([nv[t+'_POSITION']for t in 'XYZ'],[u,v,Z]) and
        same([nv[t+'_ORIENTATION_D']for t in 'XYZ'],[0.,0.,-1.]),'NX 与 UF 的孔位或深度不符')
    entry=dict(face_tag=rim,large_edge_tag=k,small_edge_tag=upper['tag'],large_diameter=12.6,small_diameter=12.,
        depth=Z-b,large_center=lip['arc_geometry']['center'],small_center=[u,v,b],top_face_tag=key,
        source='NX STEP1POCKET + UF rim and floor',depth_filter_qualified=False)
    feat=dict(id='H_%03d'%idx,family=15,units='mm',source=dict(analysis_sha256=analysis_digest(a),part_tag=a['part_tag'],
        body_tag=a['body_tag'],hole_index=idx,geometry_adapter='NX STEP1POCKET flat bottom with rim',conical_entry=entry),
        segments=[dict(face_tag=tag,diameter_mm=q['diameter'],cylinder_depth_mm=q['depth'],end_extension_present=False,
            end_extension_mm=0.,color=c['color'],attributes=c['attributes'],attributes_complete=c['attributes_complete'])])
    return feat,dict(face_tag=tag,rim=rim,center=[u,v,Z],depth=Z-j,diameter=12.,axis=[0.,0.,1.]),base

def matches(feature,ref):
    import xc_hole_matching as hm
    m=hm.match_hole(feature,source_profile=dict(ref,units='mm'),selection_policy='source_order')
    require(ref['sha256'] in TABLES and m['feature']==feature and m['source_identity_verified'] and
        m['status']=='unknown' and m['errors']==['UNRESOLVED_CONDITIONAL_CANDIDATES'],'条件核对失败')
    c,=[c for c in m['candidates']if c['status']!='rejected']
    require(c['diagnostics']==['CONICAL_ENTRY_DEPTH_FILTER_UNQUALIFIED'] and c['depth_filter_enabled']
        and c['tier']=='generic' and c['status']=='unknown' and c['source']['line']==500 and
        c['source']['path']==ref['path'] and c['block_id']==ref['sha256']+':500' and c['segment_line']==504
        and c['name']=='精孔D12盲铣' and c['row_lines']==list(ROWS),'未能确认唯一 D12 平底工艺')
    return m

def capture(p):
    ref=p['workbench_binding']['resources'].get('hole')
    if not ref or ref['sha256'] not in TABLES or p['workbench_binding'].get('hole_intents'):return
    items=[(i,m)for i,m in enumerate(p['template_matches']) if m['role']=='hole']
    if not (1<=len(items)<=12 and all(m['kind']=='unknown_bore' for _,m in items)
        and len(items)==len(p['analysis']['holes']) and len(p['analysis']['faces'])==6+3*len(items)):return
    try:
        cv=p['feature_coverage'];rev=cv['geometry_review']
        updates={};rims=[];selected=set()
        for i,m in items:
            key=m['feature_id'];idx=int(key[2:])
            feature,seg,b=prove(p,idx)
            tag=seg['face_tag'];rim=seg['rim'];rims.append(rim)
            d=m['descriptor'];q,=d['axial_segments']
            require(m['source']==ref and m['status']=='unsupported' and not m['threads'] and not m['rows']
                and feature['id']==key and sorted(m['face_tags'])==sorted([tag,b]) and not selected.intersection([tag,b,rim])
                and d['seed_face_tags']==[tag] and not d['cone_face_tags'] and not d['shoulder_face_tags']
                and q==p['analysis']['holes'][idx-1]['segments'][0]
                and same([d['diameter_mm'],d['depth_mm']],[12.,q['depth']]),'孔归属或孔段尺寸不一致')
            selected.update([tag,b,rim])
            match=matches(feature,ref)
            item=dict(m,kind='blind_bore',face_tags=sorted([tag,b,rim]),status=match['status'],errors=match['errors'],
                descriptor=dict(d,family=15,cone_face_tags=[rim]))
            updates[key]=(i,item,match)
        require(len(updates)==len(items) and set(rev['unresolved_ids'])==set(updates)
            and rev['unresolved_groups']==rev['physical_records']-rev['classified_records']==len(items)
            and sorted(rev['remaining_faces'])==sorted(rims) and not rev['other_setup_faces'] and not rev['inclined_failures']
            and all(not selected.intersection(m['face_tags']) for m in p['template_matches'] if m['role']!='hole')
            and sorted(i['feature_id'] for i in cv['items']if i['feature_id']in updates)==sorted(updates),'还有未归属面')
    except (KeyError,IndexError,TypeError,ValueError,ArithmeticError,OSError):return
    for k,(i,item,match)in updates.items():
        p['template_matches'][i]=item
        p['original_hole_matches'][k]=match
    for it in cv['items']:
        if it['feature_id']in updates:
            it.update(entity='countersunk_hole',reason='conditional',note='平底盲孔带入口倒角，待查原表和预钻深度',
                nx_types=['STEP1POCKET','COUNTER_SUNK_HOLE'])
    rev.update(unresolved_ids=[],unresolved_groups=0,remaining_faces=[],classified_records=rev['physical_records'],gaps_detected=False)

def enabled(it):
    return group(it) and it.get('kind')=='blind_bore' and NOTICE in it.get('limits',[])

def valid(r):
    try:
        d=r['dimensions'];seg,=d['axial_segments']
        return (enabled(r) and r['base_status']=='unknown' and r['state']=='csv' and r['level']=='P1'
            and r['name']=='精孔D12盲铣' and not r['thread_data'] and len(set(r['face_tags']))==len(r['face_tags'])==3
            and d['family']==15 and d['segments']==1 and not d['shoulder_face_tags'] and len(d['cone_face_tags'])==1
            and d['seed_face_tags']==[seg['face_tag']] and set(d['seed_face_tags']+d['cone_face_tags'])<set(r['face_tags'])
            and same([seg['diameter'],d['diameter_mm'],seg['depth'],seg['top_z']-seg['bottom_z']],
                [12.,12.,d['depth_mm'],d['depth_mm']])and 7.7-1.e-6<=seg['depth']<=19.7+1.e-6
            and len(r['stages'])==5 and all(a['line']==508+j and a['csv_sha256']==r['source']['sha256']
                and uid(a)for j,a in enumerate(r['stages'])))
    except (KeyError,IndexError,TypeError,ValueError):return False

def choose(p,m,ref,table):
    import xc_template_match as tm
    key=m['feature_id']
    feature,seg,b=prove(p,int(key[2:]))
    match=matches(feature,ref)
    require(p['original_hole_matches'][key]==match and key==feature['id'] and m['source']==ref
        and m['status']=='unknown' and not m['threads'] and m['face_tags']==sorted([seg['face_tag'],seg['rim'],b]),
        '原表或孔段已变化')
    bid=ref['sha256']+':500'
    block,=[t for t in table['blocks']if t['id']==bid]
    condition,=block['segments']
    require(block['source']['line']==500 and condition['line']==504,'孔段条件来源异常')
    rows=[tm._row(a)for a in table['rows']if a['block_id']==bid]
    require(block['name']=='精孔D12盲铣' and block['row_lines']==list(ROWS) and
        [a['row_sha256']for a in rows]==[v[0]for v in PROFILES[ref['sha256']].values()],'D12 工艺块不完整')
    return rows

def rim_geometry(p,r):
    ref=p['workbench_binding']['resources']['hole']
    key=r['feature_id'];idx=int(key[2:])
    feat,seg,b=prove(p,idx)
    m,=[i for i in p['template_matches']if i['feature_id']==key]
    require(valid(r) and r['source']==dict(ref,line=500) and key==feat['id'] and m['source']==ref
        and p['original_hole_matches'][key]==matches(feat,ref) and not m['threads'] and
        r['face_tags']==m['face_tags']==sorted([seg['face_tag'],seg['rim'],b]) and
        r['dimensions']==m['descriptor'] and r['dimensions']['cone_face_tags']==[seg['rim']]
        and r['dimensions']['axial_segments']==p['analysis']['holes'][idx-1]['segments'],'精孔与工件不符')
    return seg

def plate(p,rows):
    import WorkbenchCsvBores as bo
    ref=p['workbench_binding']['resources']
    a=p['analysis'];x,y,z,X,Y,Z=a['bounds']
    require(len(rows)==len(a['holes']) and len(a['faces'])==6+3*len(rows)
        and bo.selected(ref['tool_library'],ref['hole']['sha256']) and not p['workbench_binding'].get('hole_intents')
        and len({r['feature_id']for r in rows})==len(rows),'孔板或刀库不符')
    points=[];used=set()
    for r in rows:
        seg=rim_geometry(p,r)
        require(not used.intersection(r['face_tags']) and all(math.dist(j,seg['center'])>12.6 for j in points),'孔口相交')
        points.append(seg['center']);used.update(r['face_tags'])
    for axis in range(3):
        for sign in (-1,1):
            normal=[0.,0.,0.];normal[axis]=sign
            box=list(a['bounds']);box[axis if sign>0 else axis+3]=box[axis+3 if sign>0 else axis]
            face,=[f for f in a['faces']if f['tag'] not in used and f['uf_type']==22 and same(f['normal'],normal)]
            require(same(face['bounds'],box) and len(face['edge_tags'])==4+(len(rows) if axis==2 and sign==1 else 0),
                '孔板外表面不符')
    return True

def tool(a,t):
    d=t['dimensions_mm'];n=a['line']
    spot=a['csv_sha256'] in STEEL and n==508
    require(not t['reasons'] and t['name']==a['tool'] and t['selected_id']==uid(a) and same([d[k]for k in ('D','L','FL','R')],
        [3.,50.,35.,0.]if spot else [10.,50.,35.,0.]if n==509 else [6.,75.,50.,0.]if n in (510,511)else [6.,75.,3.,0.]),'刀具尺寸或身份不符')
    if spot:
        require(t['uf_codes']==[2,4] and close(t['point_length'],1.5),'钢件中心钻刀型或钻尖长度不符')
    elif n==509:
        require(t['family']=='drill' and t['codes']==[0,2,0] and close(t['fields']['230']['value'],120.)
            and abs(t['fields']['240']['value']-5/math.sqrt(3))<=.00051,'钻尖形状不符')
    elif n in (510,511):require(t['sourcekind']=='flat','孔铣需原表平刀')
    else:require(t['chamfer']['ok'],'点钻及孔口刀具不符')
    return t

def pilot(raw,a):
    f=a['parameter_source'];start=float(f['top_offset']);stock=float(f['floor_stock'])
    step,feed=(1.5,100.) if a['csv_sha256'] in STEEL else (3.,150.)
    require(uid(a) and a['line']==509 and f['depth_type']=='11' and start==stock==.5 and
        float(f['bottom_offset'])==1. and float(f['depth_per_cut'])==step and float(f['cut_feed'])==feed,'预钻起点、盲孔余量、进给或步距变化')
    x,y,z=raw['center']
    # NX G83 FEDTO starts at the offset plane. The deepest tip stays floor_stock above the floor.
    return dict(raw,center=[x,y,z+start],depth=raw['depth']+start-stock,peck_mm=step,feed_mm_min=feed,
        inherited_deep=False,ptp='DRILLING')

def steel_finish(lines,ev):
    """DK-45 uses a nominal centreline. Prove the swept wall on every feed level."""
    x,y,z=ev['segment']['center'];levels=ev['levels_mm']
    require(levels and ev['source']['csv_sha256'] in STEEL and ev['source']['line']==511
        and close(ev['actual']['cut_feed'],500.) and close(ev['effective']['target_diameter'],12.)
        and not any(l.startswith('CUTCOM/') for l in lines),'钢件原模板精铣不使用控制器刀补')
    feed=None;prev=None;arc=None;seen=[];turns=[]
    def center(q):return math.hypot(q[0]-x,q[1]-y)<.00015
    for line in lines:
        if line=='RAPID':feed=None
        elif line.startswith('FEDRAT/'):
            rate=line[7:].split(',')
            require(len(rate)==1 or len(rate)==2 and rate[0]=='MMPM','精铣进给单位不符')
            feed=float(rate[-1])
            require(feed in (500.,10000.),'钢件孔壁或层间进给不符')
        elif line.startswith('CIRCLE/'):
            require(arc is None and prev is not None and feed==500.,'圆弧没有匹配切削进给')
            arc=list(map(float,line[7:].split(',')))
            require(len(arc)==11 and all(math.isfinite(a)for a in arc) and
                arc[3:6]==[0.,0.,-1.] and 0.<arc[6]<=3. and close(prev[2],arc[2]),
                '精铣圆弧所在平面或半径异常')
        elif line.startswith('GOTO/'):
            pt=list(map(float,line[5:].split(',')))[:3]
            require(len(pt)==3 and all(math.isfinite(a)for a in pt),'钢件精铣刀位不完整')
            if feed!=500.:
                require(arc is None and center(pt) and (prev is None or center(prev)),
                    '非切削移动必须沿已粗铣的孔轴')
            else:
                require(prev is not None and close(prev[2],pt[2]) and pt[2]in levels,'精铣进给超出层面')
            if arc is not None:
                require(feed==500. and all(abs(math.dist(q,arc[:3])-arc[6])<.00016 for q in (prev,pt)),
                    '圆弧端点与孔位不符')
                if close(arc[6],3.):
                    require(center(arc),'钢件精铣圆心改变')
                    a,b=[math.atan2(q[1]-y,q[0]-x) for q in (prev,pt)]
                    delta=(b-a)%math.tau
                    require(.01<delta<math.pi,'孔壁圆弧方向或跨角异常')
                    if not seen or pt[2]!=seen[-1]:
                        seen.append(pt[2]);turns.append(0.)
                    turns[-1]+=delta
                arc=None
            prev=pt
    require(arc is None and seen==levels and all(math.tau<=t<math.tau+math.pi for t in turns),
            '钢件孔壁未在每个指定深度铣满一圈')
    return 0

def register(lines,ev,tool):
    """Validate actual NX load and compensation against the reopened catalog assembly."""
    a=ev['source'];t=tool['tool_check'];params=tool['parameters']
    n=t['number']
    require(uid(a)==ev['tool']==t['selected_id']==tool['source_id'] and type(n)is int and n>0 and
        n==t['length_register']==t['radius_register']==params['TlNumberBuilder']==params['TlAdjRegBuilder'] and
        [l for l in lines if l.startswith('LOAD/')]==['LOAD/TOOL,%d,ADJUST,%d'%(n,n)],'T/H/D 或原刀具记录不符')
    comp=[l for l in lines if l.startswith('CUTCOM/')]
    if a['line']==511:
        if a['csv_sha256'] in STEEL:return steel_finish(lines,ev)
        require(len(ev['levels_mm'])>0 and comp==['CUTCOM/LEFT,%d,XYPLAN'%n,'CUTCOM/OFF']*len(ev['levels_mm']),
            '孔精铣各层刀补寄存器或开闭次序不符')
        levels=[];active=False
        for line in lines:
            if line.startswith('CUTCOM/LEFT'):active=True;arcs=set();feed=False
            elif line=='CUTCOM/OFF':
                require(active and len(arcs)==1 and feed,'孔壁圆弧或进给未绑定刀补')
                levels.append(arcs.pop());active=False
            elif active and line.startswith('FEDRAT/'):
                require(close(float(line.split('/')[-1].split(',')[-1]),500.),'原精铣进给不符')
                feed=True
            elif active and line.startswith('CIRCLE/'):
                xyz=list(map(float,line[7:].split(',')))
                if close(xyz[6],3.):arcs.add(xyz[2])
        require(levels==ev['levels_mm'],'孔壁进给层及刀补不符')
        return n
    rough_feed=1000. if a['csv_sha256'] in STEEL else 2000.
    require(not comp and a['line']==510 and [l for l in lines if l.startswith('FEDRAT/')]==['FEDRAT/MMPM,%.4f'%rough_feed]
        and [int(l.split(',TIMES,')[1])for l in lines if ',TIMES,'in l]==
        [math.ceil((ev['segment']['depth']+.3)/.5-1.e-7)],'粗铣螺旋层数、进给或补偿变化')
    return 0

def order(blocks,events):
    """A five-row original feature stays contiguous, even across tool changes."""
    from WorkbenchCsvFrame import require_guard
    selected=[e for e in events.values()if row(e['source'])]
    if not selected:return
    names=[b.splitlines()[0].partition(',TOOL,')[0]for b in blocks]
    require(len(events)==len(names)==len(selected) and names==list(events)
        and len(selected)%5==0 and len({t['source']['csv_sha256'] for t in selected})==1,
        '原表孔铣顺序、刀位数量或来源不符')
    keys=set()
    for i in range(0,len(selected),5):
        group=selected[i:i+5]
        key=group[0]['feature'];origin=group[0]['cycle_origin']
        require(key not in keys and [e['source']['line']for e in group]==list(ROWS),
            '同一孔的点钻、预钻、粗精铣或倒角缺行、重复或换序')
        keys.add(key)
        for e in group:
            a=e['source'];require_guard(e)
            require(e['tool']==uid(a) and e['feature']==key and not e['raw_diagnostics'] and
                (e['segment']if a['process_type']=='13'else e['cycle_origin'])==origin,
                '工序刀具、孔位或诊断记录不符')
        spot,pilot_step,rough,finish,rim=group
        require(pilot_step['segment']==pilot(origin,pilot_step['source']) and
            close(rough['effective']['target_diameter'],11.8)and close(finish['effective']['target_diameter'],12.)and
            all(close(t['effective']['target_depth'],origin['depth'])for t in (rough,finish))and
            close(rim['actual']['floor'],origin['center'][2]-2.),'孔底、预钻、粗精余量或倒角改变')
