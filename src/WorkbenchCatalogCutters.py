"""Dimensioned commercial cutters accompanying the qualified V9 library.

These are manufacturer catalogue definitions, never an assertion of shop inventory.
The counterbore model bounds the 118 degree pilot by a cylinder inside a prior bore.
"""
from copy import deepcopy
import hashlib,json,math
from pathlib import Path

V9='f2299bbae504728a040019995299ae9110f95552100da5399b978ff9dec6171f'
PREFIX='XC_CATALOG_'
MMC='https://data.mmc-carbide.com/7217/0065/3618/zh-13.pdf#page=154'


def require(flag,message):
    if not flag:raise ValueError(message)


def _positive(v):
    return type(v) in (int,float) and 0<v<1.e100


def _source_attributes(tool,identity):
    require(tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)==identity,'刀具来源不符')
    if hasattr(tool,'GetUserAttributes'):
        titles=[item.Title for item in tool.GetUserAttributes() if item]
        require(titles.count('XC_TOOL_SOURCE_ID')==1 and not {'XC_TEST_TOOL','XC_TEST_VENDOR'}.intersection(titles),
                '刀具来源重复或含仿真标记')


# Dormer Pramet, Solid Carbide Drills 2023, R100 (two-flute, 120 deg).
R100='https://api.dormerpramet.com/medias/SOLID-CARBIDE-DRILLS-2023-EN.pdf?context=bWFzdGVyfHJvb3R8NDIxOTgzMXxhcHBsaWNhdGlvbi9wZGZ8YURjNEwyZzNNQzg0T1RrMU1qY3pNekV3TWpNNEwxTlBURWxFSUVOQlVrSkpSRVVnUkZKSlRFeFRJREl3TWpNZ1JVNHVjR1JtfGNmZDU2NWMyMzI2MGI0ZWEzOWMxOTVjNTQyN2FlOGM4MDgwMDcwZWE3YzlkYTQ3OTg3MmE4MzA5NGYxOGVjY2Q#page=42'
PORT_DRILLS={'R1003.6':(3.6,39.,70.),'R1005.1':(5.1,52.,86.)}


def port_drill(diameter,depth):
    """Simulation geometry only. The flute test cannot establish usable drilling depth."""
    require(_positive(diameter) and _positive(depth),'无效底孔直径或深度')
    for code,(d,fl,_) in PORT_DRILLS.items():
        if abs(diameter-d)<1.e-6:
            t=spec(code)
            tip=d*.5/math.tan(math.radians(t['point_angle']*.5))
            require(depth+tip+.2<fl,'通孔钻头刃长不足')
            return t,tip
    raise ValueError('没有匹配的补充通孔钻头')


def spec(code):
    if code=='08-00100-00020':
        # NS TOOL MSE230. Bound the tapered transition by the full shank.
        a=dict(name='NS_MSE230_D02',source='https://www.ns-tool.com/en/download/pdf/CATALOG_Vol21_2408_1_EN.pdf#page=109',
               sourcekind='micro',builder='CreateMillToolBuilder',subtype='MILL',
               dimensions_mm=dict(D=.2,FL=.4,L=45.,R=0.),shank=4.,teeth=2,stickout=20.,
               neck_deg=9.,transition_model='full_shank_envelope')
    elif code=='08-00200-01003':
        a=dict(name='NS_MHR230_D01',source='https://www.ns-tool.com.cn/Data/ns-tool/upload/file/20241122/MHR230.pdf#page=1',
               sourcekind='micro',builder='CreateMillToolBuilder',subtype='MILL',
               dimensions_mm=dict(D=.1,FL=.15,L=45.,R=0.),shank=4.,teeth=2,stickout=20.,
               reach_mm=.3,neck_diameter_mm=.085,neck_deg=12.,transition_model='relieved_neck_full_shank')
    elif code=='08-00200-03060':
        # NS TOOL MHR230. Distinguish the 0.4 mm cutting flute from 6 mm reach.
        a=dict(name='NS_MHR230_D03',source='https://www.ns-tool.com.cn/Data/ns-tool/upload/file/20241122/MHR230.pdf#page=1',
               sourcekind='micro',builder='CreateMillToolBuilder',subtype='MILL',
               dimensions_mm=dict(D=.3,FL=.4,L=45.,R=0.),shank=4.,teeth=2,stickout=20.,
               reach_mm=6.,neck_diameter_mm=.28,neck_deg=12.,transition_model='relieved_neck_full_shank')
    elif code in PORT_DRILLS:
        d,fl,length=PORT_DRILLS[code]
        a=dict(name='DORMER_'+code,source=R100,sourcekind='drill',family='drill',
               builder='CreateDrillStdToolBuilder',subtype='STD_DRILL',
               dimensions_mm=dict(D=d,FL=fl,L=length,R=0.),point_angle=120.,shank=d,teeth=2,stickout=fl+5.)
    elif code=='899840':
        # Manufacturer decimal dimensions, not the rounded fractional labels.
        a=dict(name='HARVEY_899840',source='https://www.harveytool.com/products/tool-details-899840',
               sourcekind='slot',builder='CreateTToolBuilder',subtype='T_CUTTER',
               dimensions_mm=dict(D=19.05,FL=2.3622,L=78.5622,R=0.),shank=6.35,teeth=10,
               max_radial_mm=6.096,stickout=35.)
    elif code=='A0028_8':
        a=dict(name='DORMER_A002_D8_8',source='https://www.mscdirect.co.uk/dormer-pramet-8-8mm-hss-tin-tipped-jobber-drill-a002-hss-00100a',
               sourcekind='drill',family='drill',builder='CreateDrillStdToolBuilder',subtype='STD_DRILL',
               dimensions_mm=dict(D=8.8,FL=81.,L=125.,R=0.),point_angle=118.,shank=8.8,teeth=2,stickout=86.)
    elif code=='CUSTOM_FLAT_D8':
        # A requested envelope, not a stock SKU. The source documents the
        # nose geometry only. FL models head + tube, not a 400 mm cutting edge.
        a=dict(name='CUSTOM_D8_FLAT_GUN',source='https://dmetool.com/technical-support-2/all-about-gundrilling/nose-geometries-chip-breakers/',
               sourcekind='drill',family='drill',builder='CreateDrillStdToolBuilder',subtype='STD_DRILL',
               dimensions_mm=dict(D=8.,FL=400.,L=450.,R=0.),point_angle=180.,shank=8.,teeth=1,stickout=405.)
    elif code=='8712500':
        a=dict(name='OSG_ADO15D_D5',source='https://www.osg.co.jp/en/media_dl/flier/file/n_116.pdf#page=28',
               sourcekind='drill',family='drill',builder='CreateDrillStdToolBuilder',subtype='STD_DRILL',
               dimensions_mm=dict(D=5.,FL=90.,L=140.,R=0.),point_angle=140.,shank=6.,teeth=2,stickout=95.)
    elif code=='8706600':
        a=dict(name='OSG_ADO20D_D6',source='https://osgcanada.com/8706600/',
               sourcekind='drill',family='drill',builder='CreateDrillStdToolBuilder',subtype='STD_DRILL',
               dimensions_mm=dict(D=6.,FL=140.,L=190.,R=0.),point_angle=140.,shank=6.,teeth=2,stickout=145.)
    elif code=='9055010083000':
        # DIN 335 90-degree countersink. NX STD_DRILL is referenced to the
        # theoretical point. The truncated 2 mm tip stays in the prior hole.
        # FL describes the virtual apex to major diameter, not extra flute.
        a=dict(name='GUHRING_5501_D8_3',source='https://guhring.com/media/tools/5501.pdf?version=040523040456',
               sourcekind='drill',family='drill',builder='CreateDrillStdToolBuilder',subtype='STD_DRILL',
               dimensions_mm=dict(D=8.3,FL=4.15,L=51.,R=0.),point_angle=90.,shank=6.,teeth=3,
               physical_length_mm=50.,minimum_bore_mm=2.,tip_projection_mm=1.,stickout=21.)
    elif code=='9007230060000':
        a=dict(name='GUHRING_723_D6',source='https://guhring.com/media/catalogs/42xmaso5tyr.pdf#page=6',
               sourcekind='drill',family='drill',builder='CreateDrillStdToolBuilder',subtype='STD_DRILL',
               dimensions_mm=dict(D=6.,FL=16.,L=66.,R=0.),point_angle=90.,shank=6.,teeth=2,stickout=22.)
    elif code=='9007230040000':
        a=dict(name='GUHRING_723_D4',source='https://guhring.com/ProductsServices/SizeDetails?EDP=9007230040000',
               sourcekind='drill',family='drill',builder='CreateDrillStdToolBuilder',subtype='STD_DRILL',
               dimensions_mm=dict(D=4.,FL=12.,L=55.,R=0.),point_angle=90.,shank=4.,teeth=2,stickout=20.)
    elif code in ('VAPDSCBD1780','VAPDSCBD1800','VAPDSCBD1980','VAPDSCBD2000'):
        extended=code in ('VAPDSCBD1980','VAPDSCBD2000')
        projection=1.8 if code=='VAPDSCBD2000' else 1.6
        a=dict(name='MMC_'+code,source=MMC,sourcekind='long',subtype='COUNTER_BORE',
               builder='CreateDrillCounterboreToolBuilder',pilot_mm=7.5 if extended else 6.5,projection_mm=projection,
               pilot_included_deg=118.,face_deg=180.,pilot_model='conservative_cylindrical_envelope',
               dimensions_mm=dict(D=int(code[-4:])/100.,FL=67. if extended else 63.,L=(137. if extended else 133.)+projection,R=0.),
               shank=20.,teeth=2,stickout=86.)
    else:raise ValueError('未知补充刀具 '+str(code))
    a.update(catalog_code=code,inventory='CATALOG_NOT_MEASURED',library_sha256=V9)
    if code.startswith('CUSTOM_'):a.update(inventory='CUSTOM_UNVERIFIED')
    a['selected_id']='catalog:'+code+':'+hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest()
    return a


CODES=tuple(PORT_DRILLS)+('08-00100-00020','08-00200-03060','08-00200-01003','8712500','A0028_8','8706600','899840','VAPDSCBD1780','VAPDSCBD1800','VAPDSCBD1980','VAPDSCBD2000','9007230040000','9055010083000','9007230060000')


def stacked(segs):
    if len(segs)!=2:return False
    a,b=segs
    return (all(list(x['axis'])==[0.,0.,1.] and _positive(x['depth']) for x in segs)
            and any(abs(a['diameter']-top)<1.e-6 and abs(b['diameter']-base)<1.e-6 and b['depth']>tip
                    for top,base,tip in [(18.,10.,1.6),(20.,12.,1.8)])
            and 0<a['depth']<=18.
            and math.dist([*a['center'][:2],a['center'][2]-a['depth']],b['center'])<1e-5)


SUPPLEMENT_DRILLS='b35f7ee49b02191abbe3aa8ce6409d94ad08c024e841a707ef0c154ae5f4122d'


def supplement_drills():
    from WorkbenchPaths import INSTALLED
    import xc_part_process_config as cfg,xc_hole_tools as ht
    result=ht.catalog(str(INSTALLED/cfg.TOOL_FOLDER/'孔加工示范刀库.ms'))
    require(result['sha256']==SUPPLEMENT_DRILLS,'配套孔加工刀库校验失败')
    return result


def verify_supplement(tool,identity,diameter):
    _source_attributes(tool,identity)
    source=supplement_drills()
    rows=[t for t in source['tools'] if t['selected_id']==identity]
    require(len(rows)==1 and tool.Name=='P4_'+rows[0]['name'],'补充钻头身份不符')
    t=rows[0]
    d=t['dimensions_mm'];angle=t['fields']['230']['value']
    require(diameter is not None and angle in (118.,120.) and
            _tip_drills(source,diameter,1.,angle)==[t],'补充钻头规格不符')
    b=tool.OwningPart.CAMSetup.CAMGroupCollection.CreateDrillStdToolBuilder(tool)
    try:
        values=dict(TlDiameterBuilder=d['D'],TlHeightBuilder=d['L'],TlFluteLnBuilder=d['FL'],
                    TlShankDiaBuilder=d['D'],TlNumFlutesBuilder=t['fields']['2B8']['value'],TlPointAngBuilder=angle)
        for k,v in values.items():
            actual=float(getattr(b,k).Value)
            require(math.isfinite(actual) and abs(actual-v)<1.e-6,'补充钻头参数已变化 '+k)
    finally:b.Destroy()
    return t


def _drill_source(catalog):
    """Recheck even an empty candidate set before considering the secondary source."""
    import xc_hole_tools as ht
    require(catalog.get('sha256') in (V9,SUPPLEMENT_DRILLS) and catalog.get('source'),
            '缺少已核对的钻头库来源')
    fresh=ht.catalog(catalog['source'])
    require(fresh==catalog,'钻头库内容、标识或记录已变化')
    return fresh['tools']


def _tip_drills(catalog,d,h,angle):
    import xc_hole_tools as ht
    def consistent(t):
        try:ht.check_drill_label(t['name'].removesuffix('合金钻'),t['dimensions_mm']['D'])
        except ValueError:return False
        return not ht.spot_designation(t['name'])
    if not all(_positive(v) for v in (d,h,angle)) or angle>=180:return []
    return [t for t in _drill_source(catalog) if t['family']=='drill' and not t['reasons']
            and t['sha256']==catalog['sha256'] and abs(t['dimensions_mm']['D']-d)<1.e-6
            and h+1.<=t['dimensions_mm']['FL']<=t['dimensions_mm']['L']
            and t['fields']['2B8']['value'] in (2,4)
            and abs(t['fields']['230']['value']-angle)<1.e-6
            and t['fields']['1B8']['value'] in (0.,t['dimensions_mm']['D']) and consistent(t)]


def cone_pair(ref,row,segs,catalog,faces):
    if (ref.get('sha256')!=V9 or catalog['sha256']!=V9 or len(segs)!=1
            or row['kind']!='cone_bottom_bore'
            or [s['subtype'] for s in row['stages']]!=['SPOT_DRILLING','DRILLING']):return None
    seg=segs[0]
    tags=row['dimensions'].get('cone_face_tags',[])
    if len(tags)!=1 or list(seg['axis'])!=[0,0,1]:return None
    cone=faces[tags[0]]
    d=seg['diameter'];h=seg['depth']
    if not _positive(d) or not _positive(h) or not _positive(cone['radius2']):return None
    if ref.get('path') and Path(ref['path']).resolve()!=Path(catalog['source']).resolve():return None
    angle=math.degrees(2*cone['radius2'])
    if (cone['uf_type']!=17 or cone['sense']!=-1 or min(abs(angle-118.),abs(angle-120.))>1.e-6 or h<1.
            or not math.dist(cone['point'][:2],seg['center'][:2])<=1.e-6):return None
    tip=d/2/math.tan(math.radians(angle/2))
    if not abs(seg['center'][2]-h-tip-(cone['point'][2]-cone['radius']/math.tan(cone['radius2'])))<=1.e-6:return None
    choices=_tip_drills(catalog,d,h+tip,angle)
    if not choices:
        # A library mismatch cannot change the tip geometry. Permit a secondary
        # source only for a complete unthreaded +Z cylinder with one closed tip.
        wall=faces.get(seg.get('face_tag'),{})
        if (row.get('thread_data') or row.get('thread') or wall.get('uf_type')!=16 or wall['sense']!=-1
                or len(wall['edge_tags'])!=2 or len(cone.get('edge_tags',[]))!=1
                or not set(cone['edge_tags'])<=set(wall['edge_tags'])
                or any(not f.get('attributes_complete') or f.get('attributes')
                       or abs(f['uv_bounds'][1]-f['uv_bounds'][0]-math.tau)>1.e-6
                       or abs(abs(f['direction'][2])-1.)>1.e-6 for f in (wall,cone))):return None
        try:choices=_tip_drills(supplement_drills(),d,h+tip,angle)
        except (OSError,ValueError):return None
    if len(choices)!=1:return None
    drill=choices[0]
    return {'SPOT_DRILLING':(spec('9007230040000'),min(1.,.2*h,.4*d)),
            'DRILLING':(dict(drill,sourcekind='drill',point_angle=drill['fields']['230']['value']),h+tip)}

def axial_pair(ref,row,segs,catalog,mills):
    """P4 only. Keep the confirmed library, verify cylindrical length separately from drill tip depth."""
    if (ref.get('sha256')!=V9 or catalog['sha256']!=V9 or len(segs)!=1
            or row['kind'] not in ('through_bore','blind_bore')
            or [s['subtype'] for s in row['stages']]!=['SPOT_DRILLING','DRILLING']):return None
    s=segs[0]
    d,h=s['diameter'],s['depth']
    if list(s['axis'])!=[0,0,1] or not (_positive(d) and _positive(h) and 1.<=d<=16 and h>=1.):return None
    drill=None
    if row['kind']=='through_bore':
        if ref.get('path') and Path(ref['path']).resolve()!=Path(catalog['source']).resolve():return None
        candidates=[t for t in _drill_source(catalog) if t['family']=='drill' and t['sha256']==V9
                    and not t['reasons'] and t['name']=='Z%g'%d and abs(t['dimensions_mm']['D']-d)<1.e-6
                    and t['dimensions_mm']['FL']>h+d and t['fields']['2B8']['value']==2
                    and t['fields']['230']['value'] in (118.,120.) and t['fields']['1B8']['value'] in (0.,d)]
        if not candidates:return None
        # Even equal names must agree in every source cutting field. Bind by ID, never by label.
        drill=min(candidates,key=lambda t:t['index'])
        def geometry(t):return t['codes'],t['dimensions_mm'],{k:p['value'] for k,p in t['fields'].items()}
        if not all(geometry(t)==geometry(drill) for t in candidates):return None
        angle=drill['fields']['230']['value']
        tip=d/2/math.tan(math.radians(angle/2))
        if tip>=5. or tip+h>=drill['dimensions_mm']['FL']:return None
        drill=dict(drill,sourcekind='drill',point_angle=angle)
    else:
        # A conical tool cannot finish a flat blind floor.
        choices=[t for t in mills if t['sourcekind']=='flat' and t['name']=='D%g-粗'%d and
                 t['selected_id'].startswith(V9+':') and abs(t['dimensions_mm']['D']-d)<1.e-6
                 and t['dimensions_mm']['FL']>=h+1.]
        if len(choices)!=1:return None
        drill=choices[0]
        if ref.get('path') and Path(ref['path']).resolve()!=Path(drill['source']).resolve():return None
        _flat_pilot(drill,d,h+1.)
        tip=0.
    return {'SPOT_DRILLING':(spec('9007230040000'),min(1.,.2*h,.4*d)),
            'DRILLING':(drill,h+tip)}

def route(ref,row,segs):
    if ref.get('sha256')!=V9:return False
    stages=[st['subtype'] for st in row['stages']]
    if row['kind']=='stepped_through_bore':
        return stages==['DRILLING','COUNTERBORING','BORING'] and stacked(segs)
    if row['kind']=='through_bore':
        return (stages==['SPOT_DRILLING','DRILLING'] and len(segs)==1 and list(segs[0]['axis'])==[0,0,1]
                and abs(segs[0]['diameter']-8.)<1.e-6 and 5.<=segs[0]['depth']<=24.)
    return (row['kind']=='radial_blind_bore' and stages==['SPOT_DRILLING','DRILLING']
            and len(segs)==1 and abs(segs[0]['diameter']-8.)<1e-6 and _positive(segs[0]['depth']) and segs[0]['depth']>=5.
            and tuple(segs[0]['axis']) in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0)))


def _flat_pilot(cutting,diameter,depth):
    import xc_auto_tools as mills
    require(_positive(diameter) and _positive(depth) and cutting and cutting.get('sha256')==V9
            and cutting.get('source') and cutting.get('name') and isinstance(cutting.get('dimensions_mm'),dict)
            and cutting.get('selected_id','').startswith(V9+':') and cutting.get('sourcekind')=='flat'
            and abs(cutting['dimensions_mm']['D']-diameter)<1.e-6 and cutting['dimensions_mm']['FL']>=depth
            and not mills.side_mill_issue(cutting['name'],diameter),
            '底孔要求对应的 V9 等径平底刀及足够刃长')
    mills.native_mill_metadata(cutting)
    for key in ('stickout','reach'):
        if key in cutting:
            require(_positive(cutting[key]) and depth<=cutting[key]<cutting['dimensions_mm']['L'],
                    '底孔刀具悬伸或可达长度不符')
    if 'stickout' in cutting:
        require(max(cutting.get('reach',depth),cutting['dimensions_mm']['FL'])<=cutting['stickout'],
                '底孔刀悬伸与刃长或可达长度冲突')
    return cutting


def select(row,sub,segment,cutting):
    if sub=='SPOT_DRILLING':
        require(_positive(segment['depth']) and abs(segment['depth']-1.)<1e-6,'点钻深度未核实')
        return spec('9007230040000')
    if sub in ('COUNTERBORING','BORING'):
        require(stacked(row['segments']),'沉孔导向段必须在已贯通的底孔内')
        pair=('VAPDSCBD1780','VAPDSCBD1800') if row['segments'][0]['diameter']<19 else ('VAPDSCBD1980','VAPDSCBD2000')
        t=spec(pair[int(sub=='BORING')])
        require(all(segment.get(key)==row['segments'][0][key] for key in ('diameter','axis','center','depth'))
                and _positive(segment['depth']) and segment['depth']+t['projection_mm']<=t['dimensions_mm']['FL'],
                '沉孔直径、孔段或导头伸入深度与原工序不符')
        segment['shoulder_depth']=segment['depth']
        segment['depth']+=t['projection_mm']
        return t
    require(sub=='DRILLING','未核实的孔加工刀具用途')
    return _flat_pilot(cutting,segment['diameter'],segment['depth'])


def fields(t):
    d=t['dimensions_mm']
    values=dict(TlDiameterBuilder=d['D'],TlHeightBuilder=d['L'],TlShankDiaBuilder=t['shank'],
                TlFluteLnBuilder=d['FL'],TlNumFlutesBuilder=t['teeth'])
    if t['subtype']=='MILL':
        values.update(TlCor1RadBuilder=0.)
        if t.get('neck_diameter_mm'):
            values.update(ReliefDiameterBuilder=t['neck_diameter_mm'],ReliefLengthBuilder=t['reach_mm']-d['FL'])
    elif t['subtype']=='T_CUTTER':
        values.update(TlLowCorRadBuilder=0.,TlUpCorRadBuilder=0.)
    elif t['subtype']=='COUNTER_BORE':
        values.update(TlPilotDiaBuilder=t['pilot_mm'],TlPilotLengthBuilder=t['projection_mm'])
    else:values.update(TlPointAngBuilder=t['point_angle'])
    return values


def verify(tool,t):
    require(t==spec(t['catalog_code']) and tool.Name==PREFIX+t['name'],'厂家刀具标识不符')
    _source_attributes(tool,t['selected_id'])
    for key,field in [('XC_CATALOG_CODE','catalog_code'),('XC_CATALOG_URL','source'),('XC_CATALOG_STATUS','inventory')]:
        require(tool.GetStringUserAttribute(key,-1)==t[field],'厂家目录属性不符 '+key)
    b=getattr(tool.OwningPart.CAMSetup.CAMGroupCollection,t['builder'])(tool)
    try:
        for k,v in fields(t).items():
            actual=float(getattr(b,k).Value)
            require(math.isfinite(actual) and abs(actual-v)<1.e-6,'厂家刀具尺寸变化 '+tool.Name+' '+k)
    finally:b.Destroy()


def create(ctx,nx,t,number,plan):
    import complex_cam as cc,xc_assembly_binding as assembly
    require(spec(t['catalog_code'])==t,'厂家目录记录已变化')
    setup=ctx['setup'];g=setup.CAMGroupCollection
    name=PREFIX+t['name']
    tool=g.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),
                      'mill_planar' if t['sourcekind']=='micro' else 'mill_contour' if t['sourcekind']=='slot' else 'hole_making',t['subtype'],
                      nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([tool],False,False)
    values=dict(fields(t),TlNumberBuilder=number,TlAdjRegBuilder=number)
    with cc._core._builder(getattr(g,t['builder'])(tool)) as b:
        for k,v in values.items():cc._core._value(b,k,v)
        cc._core._commit(b)
    rb=assembly.apply(ctx['part'],setup,tool,t,plan,cc)
    cc._finish_new_tool_registers(tool,number,nx.UF.UFSession.GetUFSession())
    for k,v in [('XC_TOOL_SOURCE_ID',t['selected_id']),('XC_CATALOG_CODE',t['catalog_code']),
                ('XC_CATALOG_URL',t['source']),('XC_CATALOG_STATUS',t['inventory'])]:
        tool.SetUserAttribute(k,-1,v,nx.Update.Option.Now)
    verify(tool,t)
    ctx['tool_readback'].append(dict(name=name,source_id=t['selected_id'],parameters=values,
        assembly=rb,inventory=t['inventory'],catalog=deepcopy(t)))
    ctx['tools'][t['selected_id']]=tool
