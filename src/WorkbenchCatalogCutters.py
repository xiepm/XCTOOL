"""Dimensioned commercial cutters accompanying the qualified V9 library.

These are manufacturer catalogue definitions, never an assertion of shop inventory.
The counterbore model bounds the 118 degree pilot by a cylinder inside a prior bore.
"""
from copy import deepcopy
import hashlib,json,math

V9='f2299bbae504728a040019995299ae9110f95552100da5399b978ff9dec6171f'
PREFIX='XC_CATALOG_'
MMC='https://data.mmc-carbide.com/7217/0065/3618/zh-13.pdf#page=154'


def require(flag,message):
    if not flag:raise ValueError(message)


def spec(code):
    if code=='899840':
        # Manufacturer decimal dimensions, not the rounded fractional labels.
        a=dict(name='HARVEY_899840',source='https://www.harveytool.com/products/tool-details-899840',
               sourcekind='slot',builder='CreateTToolBuilder',subtype='T_CUTTER',
               dimensions_mm=dict(D=19.05,FL=2.3622,L=78.5622,R=0.),shank=6.35,teeth=10,
               max_radial_mm=6.096,stickout=35.)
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
    a['selected_id']='catalog:'+code+':'+hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest()
    return a


CODES=('899840','VAPDSCBD1780','VAPDSCBD1800','VAPDSCBD1980','VAPDSCBD2000','9007230040000')


def stacked(segs):
    if len(segs)!=2:return False
    a,b=segs
    return (all(list(x['axis'])==[0.,0.,1.] for x in segs)
            and any(abs(a['diameter']-top)<1.e-6 and abs(b['diameter']-base)<1.e-6 and b['depth']>tip
                    for top,base,tip in [(18.,10.,1.6),(20.,12.,1.8)])
            and 0<a['depth']<=18.
            and math.dist([*a['center'][:2],a['center'][2]-a['depth']],b['center'])<1e-5)


def route(ref,row,segs):
    if ref.get('sha256')!=V9:return False
    stages=[st['subtype'] for st in row['stages']]
    if row['kind']=='stepped_through_bore':
        return stages==['DRILLING','COUNTERBORING','BORING'] and stacked(segs)
    if row['kind']=='through_bore':
        return (stages==['SPOT_DRILLING','DRILLING'] and len(segs)==1 and list(segs[0]['axis'])==[0,0,1]
                and abs(segs[0]['diameter']-8.)<1.e-6 and 5.<=segs[0]['depth']<=24.)
    return (row['kind']=='radial_blind_bore' and stages==['SPOT_DRILLING','DRILLING']
            and len(segs)==1 and abs(segs[0]['diameter']-8.)<1e-6 and segs[0]['depth']>=5.
            and tuple(segs[0]['axis']) in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0)))


def select(row,sub,segment,cutting):
    if sub=='SPOT_DRILLING':
        require(abs(segment['depth']-1.)<1e-6,'点钻深度未核实')
        return spec('9007230040000')
    if sub in ('COUNTERBORING','BORING'):
        require(stacked(row['segments']),'沉孔导向段必须在已贯通的底孔内')
        pair=('VAPDSCBD1780','VAPDSCBD1800') if row['segments'][0]['diameter']<19 else ('VAPDSCBD1980','VAPDSCBD2000')
        t=spec(pair[int(sub=='BORING')])
        segment['shoulder_depth']=segment['depth']
        segment['depth']+=t['projection_mm']
        return t
    require(sub=='DRILLING' and cutting['selected_id'].startswith(V9+':')
            and cutting['sourcekind']=='flat' and abs(cutting['dimensions_mm']['D']-segment['diameter'])<1.e-6
            and cutting['dimensions_mm']['FL']>=segment['depth'],'底孔要求对应的 V9 等径平底刀及足够刃长')
    return cutting


def fields(t):
    d=t['dimensions_mm']
    values=dict(TlDiameterBuilder=d['D'],TlHeightBuilder=d['L'],TlShankDiaBuilder=t['shank'],
                TlFluteLnBuilder=d['FL'],TlNumFlutesBuilder=t['teeth'])
    if t['subtype']=='T_CUTTER':
        values.update(TlLowCorRadBuilder=0.,TlUpCorRadBuilder=0.)
    elif t['subtype']=='COUNTER_BORE':
        values.update(TlPilotDiaBuilder=t['pilot_mm'],TlPilotLengthBuilder=t['projection_mm'])
    else:values.update(TlPointAngBuilder=t['point_angle'])
    return values


def verify(tool,t):
    require(t==spec(t['catalog_code']) and tool.Name==PREFIX+t['name'],'厂家刀具标识不符')
    require(tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)==t['selected_id'],'厂家刀具来源不符')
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
                      'mill_contour' if t['sourcekind']=='slot' else 'hole_making',t['subtype'],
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
