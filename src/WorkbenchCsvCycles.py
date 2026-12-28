"""NX12 G81/G83 and planar chamfer from the original V1 CSV. Batch copies only."""
import math
import WorkbenchCsvDrills as drills
from pathlib import Path
from WorkbenchCsv import V1_NX12 as TABLE, V1_DRILLS as LIB
from WorkbenchCsvExterior import require
from WorkbenchCsvPilot import close,same

NATIVE='b54227467996cbb01e480e9f78fd4c4024c907a1182f159049b3f5523b987885'
KEYS=('696a3f8d4760ac04cca8784b3615e7e4c710e6a520f23e082d86097eaccc1904',
      '4ec1bc6e19d4c1b574f85520d87541f73e2f17078fadf827c437e3f2693fb78d',
      '3f31751686ed117a764c9f4b470cf690043c9ba7232f024b45ef7afdd08c8874')
PAIRS={TABLE:('铝-自动钻孔刀库',LIB,{518:(526,KEYS)})}
RECORDS={KEYS[0]:('ms_cam_hole2','G81','PointToPointBuilder','C6','39:19419','11'),
         KEYS[1]:('ms_cam_hole2','G83','PointToPointBuilder','{自动}','15:6752','12'),
         KEYS[2]:('ms_cam_hole2','平面倒角','PlanarMillingBuilder','C6','39:19419','18')}
NOTICE='已按 NX STEP1HOLE 和实体核对柱段、总深及 C0.3 孔口。旧表无选刀规则列，按绑定库唯一同径钻头和含钻尖总长试算。'

def candidate(p,item,ref):
    m=p['original_hole_matches'][item['feature_id']]
    require(ref['sha256']==TABLE and item['role']=='hole' and item['kind']=='countersunk_through_bore'
        and item['source']==ref and item['status']==m['status']=='unknown' and not item['threads']
        and m['source_identity_verified'] and m['source']['sha256']==TABLE and m['source']['path']==ref['path']
        and item['errors']==m['errors']==['UNRESOLVED_CONDITIONAL_CANDIDATES'],'只支持单段锥口通孔')
    c,=[c for c in m['candidates'] if c['status']!='rejected']
    require(c['source']['sha256']==TABLE and c['source']['path']==ref['path'] and c['source']['line']==518
        and c['status']=='unknown' and c['diagnostics']==['CONICAL_ENTRY_DEPTH_FILTER_UNQUALIFIED']
        and c['block_id']==TABLE+':518' and c['segment_line']==522 and c['row_lines']==[526,527,528]
        and c['tier']=='generic' and c['depth_filter_enabled'],'原表候选存在其他约束或条件不唯一')
    return c

def dimensions(d,*,group=False):
    s,=d['axial_segments']
    return (d['segments']==1 and d['family']==11 and not d['shoulder_face_tags']
        and d['seed_face_tags']==[s['face_tag']] and len(d['cone_face_tags'])==1
        and d.get('access_axis',[0.,0.,1.])==[0.,0.,1.] and close(s['diameter'],d['diameter_mm'])
        and (group or close(d['diameter_mm'],3.5)) and close(d['depth_mm'],s['depth'])
        and close(s['depth'],s['top_z']-s['bottom_z']) and (1.<=s['depth']<49.71 if group
             else 2.05<s['depth']+.3<=30.-1.75/math.tan(math.radians(59.))))

def net_block(plan):
    # Native copy tests can have no auto block. The panel creates one explicitly.
    blank=plan['config']['setup_binding']['blank']
    if not blank:return True
    axes={s+d for s in ('Negative','Positive') for d in 'XYZ'}
    return (blank.get('kind')=='auto_block' and blank.get('offsets')==dict.fromkeys(axes,0.)
            and len(blank.get('bounds',[]))==6 and math.dist(blank['bounds'],plan['analysis']['bounds'])<1.e-6)

from contextvars import ContextVar
_reopened_net=ContextVar('verified_net_stock',default=None)


def net_bodies(plan):
    """Ignore only NX-generated, hidden net-size Tooling Boxes bound to the active setup."""
    a=plan['analysis']
    bodies=a['bodies']
    binding=plan['config']['setup_binding']
    verified=_reopened_net.get()
    if verified is not None and verified[0] is plan:return [verified[1]]
    if len(bodies)==1 or not binding.get('blank') or not net_block(plan):return bodies
    if binding.get('body',{}).get('tag')!=a['body_tag']:return bodies
    import NXOpen as nx,NXOpen.UF,xc_setup_binding as sb
    part=nx.Session.GetSession().Parts.Work
    if not part or part.Tag!=a['part_tag'] or part.Tag!=binding['part_tag']:return bodies
    uf=nx.UF.UFSession.GetUFSession()
    actual={t.Tag:t for t in part.Bodies}
    original={t['tag'] for t in bodies}
    if not original<=set(actual):return bodies
    for rec in bodies:
        if rec['tag']!=a['body_tag'] and not (rec['blanked'] and rec['solid'] and actual[rec['tag']].IsBlanked):
            return bodies
    # NX can materialize more exact copies of the stock while building CAM
    # groups. The temporary verification plate is separate from all stock.
    extra=set(actual)-original
    x,y,z,X,Y,Z=a['bounds']
    for tag in set(actual)-{a['body_tag']}:
        b=actual[tag]
        kinds=[g.FeatureType for g in b.GetFeatures()]
        if tag in extra and b.Name=='XC_VIRTUAL_TEST_PLATE' and b.IsBlanked and kinds==['BLOCK']:
            if math.dist(sb.body_record(b,uf,True)['bounds'],[x-10,y-10,z-16,X+10,Y+10,z-6])<1.e-6:continue
        if not (kinds==['Tooling Box'] and b.IsSolidBody and
                math.dist(sb.body_record(b,uf,True)['bounds'],a['bounds'])<1.e-6):return bodies
    return [t for t in bodies if t['tag']==a['body_tag']]

def geometry(p,item,*,group=False):
    if group and item['kind']==drills.blind.KIND:return drills.blind.geometry(p,item)
    dia=item['descriptor']['diameter_mm'];radius=dia/2.
    count=sum(m['role']=='hole' for m in p['template_matches']) if group else 1
    a=p['analysis'];d=item['descriptor'];cfg=p['config']
    x,y,z,X,Y,Z=a['bounds'];fs={f['tag']:f for f in a['faces']}
    body,=[t for t in a['bodies']if t['solid'] and not t['blanked']]
    rear=group and p['workbench_binding']['resources']['hole']['sha256']in drills.rim.REAR
    if rear:require(sum(t['solid'] and t['blanked'] for t in a['bodies'])==1,'需要隐藏的反面预钻通孔毛坯')
    mixed=group and drills.ream.mixed(p,item)
    require(len(fs)==len(a['faces']) and (mixed or len(fs)==6+count*2) and (len(a['bodies'])==2 if rear else len(net_bodies(p))==1)
        and a['units']=='mm' and dimensions(d,group=group)
        and net_block(p) and cfg['mcs_origin']==cfg['setup_binding']['mcs_origin']==[0.,0.,0.]
        and cfg['stock_bottom']==0. and all(0.<=cfg[k]<=(1. if mixed else 0.) for k in ('stock_top','stock_side')),'要求规则孔板、净尺寸毛坯和唯一同径刀具')
    c=fs[d['seed_face_tags'][0]];k=fs[d['cone_face_tags'][0]]
    src=p['original_hole_matches'][item['feature_id']]['feature']['source']
    e=src['conical_entry'];q=d['axial_segments'][0]
    bevel=drills.prep.width(p,item) if group else .3
    u,v,top=e['large_center'];b=Z-bevel
    require(src['body_tag']==body['tag'] and len(item['face_tags'])==2 and set(item['face_tags'])=={c['tag'],k['tag']}
        and e['face_tag']==k['tag'] and close(top,Z) and same(e['small_center'],[u,v,b])
        and same([e['large_diameter'],e['small_diameter'],e['depth']],[dia+2.*bevel,dia,bevel])
        and min(u-x,v-y,X-u,Y-v)>radius+bevel and same([q['top_z'],q['bottom_z']],[b,z]),
        '需要完整通孔和 C%g 孔口，禁止以打点擅自扩大直孔'%bevel)
    nx,=[o['parameters'] for g in item['nx_features'] if set(g['face_tags'])=={c['tag'],k['tag']}
        for o in g['observations'] if o['mode']=='Parametric' and o['type']=='STEP1HOLE']
    vals=nx['values']
    require(not nx['errors'] and same([vals['DEPTH'],vals['DIAMETER_1']],[Z-z,dia])
        and same([vals[t+'_POSITION'] for t in 'XYZ'],[u,v,Z])
        and same([vals[t+'_ORIENTATION_D'] for t in 'XYZ'],[0.,0.,-1.]),'NX 原生孔方向、直径或深度不符')
    for f,kind,r,lo,hi in ((k,17,radius+bevel,b,Z),(c,16,radius,z,b)):
        require(f['uf_type']==kind and f['sense']==-1 and len(set(f['edge_tags']))==2
            and close(abs(f['direction'][2]),1.) and close(f['uv_bounds'][1]-f['uv_bounds'][0],math.tau)
            and same(f['point'][:2],[u,v]) and same(f['bounds'],[u-r,v-r,lo,u+r,v+r,hi]),'孔面不完整')
    require(close(k['radius2'],math.pi/4) and close(c['radius'],radius)
        and set(k['edge_tags'])=={e['large_edge_tag'],e['small_edge_tag']}
        and set(k['edge_tags'])&set(c['edge_tags'])=={e['small_edge_tag']},'锥角或连接边不符')
    if mixed:
        drills.ream.mixed_rims(fs,e,c,k,z,Z)
        return dict(face_tag=c['tag'],rim=k['tag'],center=[u,v,Z],axis=[0.,0.,1.],diameter=dia,depth=Z-z)
    for axis in range(3):
        for sign in (-1,1):
            normal=[0.,0.,0.];normal[axis]=sign
            box=list(a['bounds']);box[axis if sign>0 else axis+3]=box[axis+3 if sign>0 else axis]
            f,=[f for f in fs.values() if f['uf_type']==22 and same(f['normal'],normal)]
            edges=set(f['edge_tags'])
            require(same(f['bounds'],box) and len(edges)==(4+count if axis==2 else 4),'外表面不符')
            if axis==2 and sign>0:
                require(e['top_face_tag']==f['tag'] and edges&set(k['edge_tags'])=={e['large_edge_tag']},'入口不在顶面')
            if axis==2 and sign<0:require(len(edges&set(c['edge_tags']))==1,'底孔未贯穿')
    return dict(face_tag=c['tag'],rim=k['tag'],center=[u,v,Z],axis=[0.,0.,1.],diameter=dia,depth=Z-z)

def choose(p,item,ref,table):
    import xc_template_match as tm
    cand=candidate(p,item,ref)
    seg=geometry(p,item)
    block,=[x for x in table['blocks']if x['id']==cand['block_id']]
    cond,=block['segments'];lo,hi=cond['depth_range']
    rows=[tm._row(row)for row in table['rows']if row['block_id']==block['id']]
    require(block['name']==cand['name'] and block['family']==11 and cond['line']==522
        and cond['diameter_range'][0]<=seg['diameter']<=cond['diameter_range'][1]
        and lo<=item['descriptor']['depth_mm']<seg['depth']<=hi
        and not (cond['color'] or cond['attribute_title'] or cond['attribute_value'])
        and tuple(r['row_sha256']for r in rows)==KEYS and [r['line']for r in rows]==cand['row_lines']
        and all(r['hole_segment']=='0' for r in rows),'原表深度、识别条件或工序不符')
    return cand['name'],518,rows

def exact(a):
    t=a.get('drill_candidate')or{}
    if a['csv_sha256']==DEMO:
        return (a['line']==852 and a['row_sha256']==PLAIN[1] and t.get('source_id')==EXAMPLE+':58:42818'
            and t.get('mode')=='143374_first_eligible_after1467B0_diameter_desc' and t['name']=='DR3.5'
            and not t['below_segment_depth'] and close(t['diameter_mm'],3.5) and t['flute_mm']==20.
            and 2.<t['segment_depth_mm']<=20.-1.75/math.tan(math.radians(59.)))
    return (a['csv_sha256']==TABLE and a['line']==527 and a['row_sha256']==KEYS[1]
        and t.get('source_id')==LIB+':15:6752' and t.get('mode')=='xc_v1_unique_exact_diameter'
        and t['name']=='ZT3.5' and not t['below_segment_depth'] and t['flute_mm']==30.
        and close(t['diameter_mm'],3.5) and t['segment_depth_mm']+.3+1.75/math.tan(math.radians(59.))<=30.)

def eligible(r):
    import WorkbenchCsvBores as bores
    return (r['kind']=='countersunk_through_bore' and r['source']['line']==518 and r['level']=='P1'
        and r['state']=='csv' and r['base_status']=='unknown' and not r['thread_data'] and NOTICE in r['limits']
        and dimensions(r['dimensions']) and len(r['stages'])==3 and exact(r['stages'][1])
        and all(a['line']==526+i and a['row_sha256']==KEYS[i] and a['csv_sha256']==TABLE
            and bores.uid(a)for i,a in enumerate(r['stages'])))

def check_plate(p,rows):
    r,=rows
    item,=[t for t in p['template_matches'] if t['feature_id']==r['feature_id']]
    ref=p['workbench_binding']['resources']['hole']
    c=candidate(p,item,ref)
    require(eligible(r) and r['name']==c['name'] and r['dimensions']==item['descriptor']
        and r['face_tags']==item['face_tags'] and r['source']==dict(ref,line=518),'锥口孔表绑定变化')
    return bool(geometry(p,item))

def source(row,a,r,library,ref):
    import WorkbenchCsv as cv
    if a['tool']!='{自动}':
        t=library.read(a['tool'])
        return drills.source(a,t) if drills.group(r) else t
    t=cv.sized_drill(row,r['dimensions'],ref,library.raw)
    if drills.group(r):
        require(drills.exact(a) and t==a['drill_candidate'],'同径钻头重新选刀不一致')
        return drills.source(a,library.read_source(t['source_id']))
    require(exact(a) and t==a['drill_candidate'],'自动钻头与预览不同')
    return library.read_source(t['source_id'])

DEMO='247809abf39c920d96fe4c0baeb7c708bcc330606ea79af328b99ea31c542cc2'
EXAMPLE='bbc1e28a4638e91db9d9d144a3bd679dd43b2f0dbfad0211250b4b69824881f1'
HOLE9='9778a7d6cf016e32447a08af707443636c9da5444286225bcb52ff54bed6bb00'
PLAIN=('131b764241fa20240f8c3f321f1ccbce2749b565a2ad713782d7077971452f79',
       '7c4eb9694029835e4dc273ea826239be341a0b024973a8cc9de926829372f545',
       '0f808b4e78daf0e7dea52f34ed4868734b60b78c47738d777cda0d8542e72209')
PAIRS[DEMO]=('零件加工示范刀库',EXAMPLE,{843:(851,PLAIN)})
RECORDS.update({PLAIN[0]:('ms_cam_hole9','点孔','PointToPointBuilder','ZXZ','73:49614','11'),
                PLAIN[1]:('ms_cam_hole9','深钻孔','PointToPointBuilder','{自动}','58:42818','12'),
                PLAIN[2]:('ms_cam_hole9','孔口倒角','PointToPointBuilder','D10-90','48:38275','17')})
WARNING='ZXZ 为原示范库 D0.1 记录，按原尺寸在副本中收紧点孔公差至 0.001 mm。实物未核实，不用于生产。'

def demo(r):
    import WorkbenchCsvBores as bores
    d=r['dimensions']
    return (r['source']['line']==843 and r['kind']=='through_bore' and r['level']=='P1'
        and r['state']=='csv' and r['base_status']=='matched' and not r['thread_data']
        and WARNING in r['limits'] and len(r['face_tags'])==1 and d['family']==11 and d['segments']==1
        and not d['shoulder_face_tags'] and not d['cone_face_tags'] and close(d['diameter_mm'],3.5)
        and d.get('access_axis',[0.,0.,1.])==[0.,0.,1.] and 2.<d['depth_mm']<=20.-1.75/math.tan(math.radians(59.))
        and len(r['stages'])==3 and exact(r['stages'][1])
        and all(a['line']==851+i and a['row_sha256']==PLAIN[i] and a['csv_sha256']==DEMO
            and bores.uid(a)for i,a in enumerate(r['stages'])))

def plain(p,rows):
    r,=rows
    f,=[t for t in p['analysis']['faces'] if t['tag'] in r['face_tags']]
    m,=[m for m in p['template_matches']if m['feature_id']==r['feature_id']]
    nx,=[o['parameters']for g in m['nx_features'] if g['face_tags']==r['face_tags']
         for o in g['observations'] if o['type']=='STEP1HOLE' and o['mode']=='Parametric']
    values=nx['values']
    u,v=f['point'][:2];Z=p['analysis']['bounds'][5];depth=r['dimensions']['depth_mm']
    require(not nx['errors'] and demo(r) and len(net_bodies(p))==1 and net_block(p)
        and same([values['DEPTH'],values['DIAMETER_1']],[depth,3.5])
        and same([values[k+'_POSITION']for k in 'XYZ'],[u,v,Z])
        and same([values[k+'_ORIENTATION_D']for k in 'XYZ'],[0.,0.,-1.]),'单段孔板与 NX 通孔参数不符')
    return dict(face_tag=f['tag'],center=[u,v,Z],diameter=3.5,depth=depth,axis=[0.,0.,1.])

def segment(p,r):
    import WorkbenchCsvBoreMill as bm
    if bm.enabled(r):return bm.rim_geometry(p,r)
    if r['source']['sha256']==DEMO:return plain(p,[r])
    item,=[m for m in p['template_matches']if m['feature_id']==r['feature_id']]
    return geometry(p,item,group=drills.group(r))

def precise(a,seg):
    h=a['csv_sha256'];line=a['line']
    if h==DEMO and line==851 and a['row_sha256']==PLAIN[0]:return True
    if a['process_type']!='17' or not close(seg['diameter'],5.) or a['tool']not in ('DJ6','DJ6_1','倒角刀D6'):return False
    # The same chamfer row text occurs in multiple tables. Bind the actual step
    # in either the front reaming sequence or the pre-bored rear rim sequence.
    for groups in (drills.ream.GROUPS,drills.back.GROUPS):
        for b,(_,_,keys) in groups.get(h,{}).items():
            j=line-b-8
            if 0<=j<len(keys) and keys[j]==a['row_sha256']:return True
    return False

def fine(op,*,apply=False):
    """UF_PARAM_TOL_IN_OUT. Tighten only this source point operation in the disposable part."""
    import ctypes as ct
    api=ct.CDLL('libufun_cam.dll')
    pair=ct.c_double*2
    get=api.UF_PARAM_ask_2d_value
    setval=api.UF_PARAM_set_2d_value
    get.argtypes=setval.argtypes=(ct.c_uint,ct.c_int,ct.POINTER(ct.c_double))
    get.restype=setval.restype=ct.c_int
    buf=pair()
    require(get(op.Tag,109,buf)==0,'无法读取原打点公差')
    prior=list(buf)
    if apply:
        require(same(prior,[.03,.03]) and setval(op.Tag,109,pair(.001,.001))==0
            and get(op.Tag,109,buf)==0,'原孔公差的来源或写入不符 '+str(prior))
    require(same(list(buf),[.001,.001]),'原孔公差未保持')
    return dict(original=prior,applied=list(buf))

def holder():
    import WorkbenchHolders as hh
    return next(q for q in hh.combinations() if q['label']=='BT40-28-L73')['selection']

def prepare(ctx,nx,p,rows,sources,folder):
    import WorkbenchToolAudit as audit,WorkbenchCsvTools as ct,WorkbenchP4Solid as solid
    import complex_cam as cc,xc_hole_source_native as hole,xc_assembly_binding as bind
    part=ctx['part'];setup=ctx['setup'];s=nx.Session.GetSession()
    require(s.IsBatch and Path(part.FullPath).resolve()==folder.resolve()/'P4_TEST.prt'
        and part.PartUnits==nx.BasePart.Units.Millimeters and not list(setup.CAMOperationCollection),
        '仅限独立 NX 毫米副本')
    ctx['cycle_segments']={r['feature_id']:segment(p,r) for r in rows}
    ctx['ptp']=hole.Legacy450(s)
    ctx.setdefault('solid_kits',{})
    with cc._core._builder(setup.CAMGroupCollection.CreateMillGeomBuilder(ctx['wp'])) as g:
        cc._core._geometry_binding(g,'CheckGeometry',ctx['fixtures'])
        cc._core._commit(g)
    # NX solid tool export resets undo marks. Finish all exports before entering the CSV transaction.
    for i,t in enumerate(sources.values()):
        ident=t['selected_id']
        require(ident not in ctx['tools'] and not t['reasons'],'刀具来源重复或待复核')
        tool,number=ct.create_tool(part,nx,t,'CY_%02d'%(i+1))
        ap=audit.assembly_plan(t,holder())
        assembly=bind.apply(part,setup,tool,t,ap,cc)
        actual=audit.inspect(part,nx,tool,t,number,ap)
        ctx['tools'][ident]=tool
        params=dict(audit.tool_fields(t,number),TlNumberBuilder=number,TlAdjRegBuilder=number)
        meta=dict(name=tool.Name,source_id=ident,parameters=params,assembly=assembly,tool_check=actual)
        if 'chamfer' in t:
            require(ident==LIB+':39:19419' or any(ident==lib+':'+key and name!='ZXZ3'
                for (lib,name),key in drills.IDS.items()),'未核实的倒角刀')
            dim=t['dimensions_mm']
            params.update(TlDiameterBuilder=dim['D'],TlFluteLnBuilder=dim['FL'],TlHeightBuilder=dim['L'],TlCor1RadBuilder=0.,
                TlShankDiaBuilder=0.,TlTaperAngBuilder=45.,TlNumFlutesBuilder=t['fields']['2B8']['value'])
            meta['chamfer_45']=True
        if t.get('uf_codes')==[2,4]:meta['spot_drill']=True
        if t.get('family')=='ream':meta['reamer']=True
        ctx['tool_readback'].append(meta)
        # Only point cycles require NX solid-cutter export. D12 wall passes
        # retain the original milling tool and undergo a separate 3D replay.
        mill_pass=any(drills.bm.enabled(r) and any(a['process_type']=='13' and
            ident==drills.bm.uid(a) for a in r['stages'])for r in rows)
        if not mill_pass:ctx['solid_kits'][ident]=solid.materialize(ctx,nx,solid.paths(folder,nx),ident,meta)
        require(part==s.Parts.Work,'工具组件导出后工作部件变化')

    if any(drills.bm.enabled(r) for r in rows):
        # Implicit face recognition can reuse a temporary feature destroyed by
        # the planning undo. Commit one feature per proven rim, wall and bottom.
        from WorkbenchIndexed import _commit_bores
        require(drills.bm.plate(p,rows),'铣孔特征区域验证失败')
        targets={frozenset(r['face_tags']):'STEP1POCKET' for r in rows}
        ctx['bore_features']=_commit_bores(part,ctx['body'],nx,targets,((0.,0.,1.),))

def template_cycle(a):
    if a['process_type']=='14':return 9
    if a['process_type']=='12':return 6
    if a['process_type']=='17' and a['csv_sha256'] in (drills.al.FRONT,drills.al.BACK):
        require(a['template']=='ms_cam_hole' and a['subtype']=='DRILL_CHAMFER'
            and drills.row(a),'反面倒角原始循环来源不符')
        return 5
    return 4

def applied_cycle(a):
    # Source 17 controls axial depth D/2 + side offset (134DF0). Cycle 5
    # interprets it as CSKDIA for process 27, even on the legacy DJ10 mill.
    return 4 if template_cycle(a)==5 else template_cycle(a)

def adapt_cycle(a):
    h=a['csv_sha256'];line=a['line']
    require(template_cycle(a)==5 and a['tool']in ('DJ10','DJ6_1') and drills.uid(a)
        and any(0<=line-k-8<len(keys) and a['row_sha256']==keys[line-k-8]for k,(_,_,keys)in drills.GROUPS[h].items()),
        '旧版锥口倒角原行、刀具或类型不符')
    return dict(original=5,applied=4,mode='process_17_axial_depth',native_default_retained=False)

def create(ctx,nx,seg,a,ev):
    import complex_cam as cc
    p=ctx['part'];cam=nx.CAM;uf=nx.UF.UFSession.GetUFSession();setup=p.CAMSetup;oc=setup.CAMOperationCollection
    f=a['parameter_source'];kind=int(a['process_type']);ptp=ctx['ptp']
    op=oc.Create(ctx['program'],ctx['drill_method'],ctx['tools'][ev['tool']],ctx['wp'],a['template'],a['subtype'],
                 cam.OperationCollection.UseDefaultName.FalseValue,ev['name'])
    setup.SetTemplateStatus([op],False,False)
    if uf.Oper.AskOperType(op.Tag)!=450:raise ValueError('wrong type')
    center=seg['center']
    edges=[e for e in ctx['faces'][seg.get('rim',seg['face_tag'])].GetEdges() if str(e.SolidEdgeType)=='2']
    def rim(e):
        bb=uf.ModlGeneral.AskBoundingBox(e.Tag)
        return max(abs((bb[i]+bb[i+3])/2-center[i]) for i in range(3))<.0001
    edge,=[e for e in edges if rim(e)]
    with cc._core._builder(oc.CreatePointToPointBuilder(op))as b:
        ev['original_feeds']=[b.FeedsBuilder.SpindleRpmBuilder.Value,b.FeedsBuilder.FeedCutBuilder.Value]
    for name,k in [('SpindleRpmBuilder','spindle_rpm'),('FeedCutBuilder','cut_feed')]:
        if float(f[k])<=0:continue
        with cc._core._builder(setup.CreateFeedsBuilder([op]))as feeds:
            fb=feeds.FeedsBuilder
            fb.SpindleRpmToggle=1
            fb.FeedCutBuilder.Unit=cam.FeedRateUnit.PerMinute
            cc._core._value(fb,name,float(f[k]))
            fb.RecalculateData(cam.FeedsBuilder.RecalculateBasedOn.SpindleSpeed)
            cc._core._commit(feeds)
    with cc._core._builder(oc.CreatePointToPointBuilder(op))as b:
        b.FeedsBuilder.SpindleRpmToggle=1
        if float(f['cut_feed'])>0:b.FeedsBuilder.FeedCutBuilder.Unit=cam.FeedRateUnit.PerMinute
        for k,name in [('spindle_rpm','SpindleRpmBuilder'),('cut_feed','FeedCutBuilder')]:
            if float(f[k])>0:cc._core._value(b.FeedsBuilder,name,float(f[k]))
        if kind in (12,14):
            top=float(center[2])+float(f['top_offset'])
            plane=p.Planes.CreatePlane(nx.Point3d(*center[:2],top),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
            b.TopSurface.SurfaceOption=cam.DrillSurfaceBuilder.SurfaceType.Plane
            b.TopSurface.Surface=plane
            for suffix,k in [('thru_hole','bottom_offset'),('blind_hole','floor_stock')]:
                if ptp.offsets[suffix](int(b.Tag),float(f[k]))!=0:raise ValueError('depth offset')
        proof=None
        if kind==12 and a['subtype']=='G83':
            import WorkbenchFeedDrive as drive
            proof=drive.nominal(ctx,nx,b,op,ev['tool'],drill=True)
        cc._core._commit(b)
    ev['clearance']=dict(parent=uf.Param.AskTagValue(ctx['wp'].Tag,1200),original=uf.Param.AskTagValue(op.Tag,1200))
    uf.Param.InheritValue(op.Tag,1200)
    ev['clearance']['applied']=uf.Param.AskTagValue(op.Tag,1200)
    rec=ptp.read(int(op.Tag))
    ev['prior']=dict(cycle=rec['ints'][13],depth_type=rec['ints'][14],depth=rec['doubles'][18],cut_feed=rec['doubles'][13])
    ev['prior'].update(peck=rec['doubles'][33],peck_mode=rec['ints'][30])
    if rec['ints'][13]!=template_cycle(a):raise ValueError('template cycle')
    if template_cycle(a)==5:
        ev['rear_cycle_adjustment']=adapt_cycle(a)
        rec['ints'][13]=applied_cycle(a)
    if kind in (11,17):
        rec['ints'][14]=1
        rec['doubles'][18]=seg['diameter']/2+abs(float(f['side_stock'])) if kind==17 else float(f['specified_depth'])
    if kind==12 and float(f['depth_per_cut'])>0:
        rec['ints'][30]=1;rec['doubles'][33]=float(f['depth_per_cut'])
    ptp.write(rec);ptp.bind_edges(op,[edge],p,nx,uf)
    if proof is not None:
        with cc._core._builder(oc.CreatePointToPointBuilder(op))as b:
            drive.verify_nominal(b,nx,ctx['tools'][ev['tool']],op,proof)
    ev['geom_tags']=[edge.Tag]
    return op

def nominal_rim(p,nx,op,seg):
    # The curve is recorded before applying the bilingual display name.
    # Later comparisons must use the same immutable operation identifier.
    from WorkbenchProcess import identity
    tag='XC_CSV_NOMINAL_RIM'
    owner=identity(op)
    found=[c for c in p.Curves if isinstance(c,nx.Arc) and
        c.HasUserAttribute(tag,nx.NXObject.AttributeType.String,-1) and c.GetStringUserAttribute(tag,-1)==owner]
    require(len(found)==1,'名义孔口边界不唯一')
    c,=found
    center=[c.CenterPoint.X,c.CenterPoint.Y,c.CenterPoint.Z]
    u,v,w=seg['center'];r=seg['diameter']*.5
    uf=nx.UF.UFSession.GetUFSession()
    require(c.IsBlanked and same(center,seg['center']) and close(c.Radius,r) and
        close(c.EndAngle-c.StartAngle,math.tau) and same(uf.ModlGeneral.AskBoundingBox(c.Tag),
        [u-r,v-r,w,u+r,v+r,w]),'名义孔口圆与孔壁直径、孔中心或顶面不符')
    return dict(center=center,radius_mm=c.Radius)

def chamfer(ctx,nx,seg,a,ev):
    import complex_cam as cc,xc_hole_source_native as hole
    p=ctx['part'];cam=nx.CAM;uf=nx.UF.UFSession.GetUFSession();setup=p.CAMSetup;oc=setup.CAMOperationCollection
    f=a['parameter_source'];center=seg['center']
    op=oc.Create(ctx['program'],ctx['method'],ctx['tools'][ev['tool']],ctx['wp'],a['template'],a['subtype'],
                 cam.OperationCollection.UseDefaultName.FalseValue,ev['name'])
    setup.SetTemplateStatus([op],False,False)
    with cc._core._builder(oc.CreatePlanarMillingBuilder(op))as b:
        b.FeedsBuilder.SpindleRpmToggle=1
        b.FeedsBuilder.FeedCutBuilder.Unit=cam.FeedRateUnit.PerMinute
        for k,name in [('spindle_rpm','SpindleRpmBuilder'),('cut_feed','FeedCutBuilder')]:cc._core._value(b.FeedsBuilder,name,float(f[k]))
        nc=b.NonCuttingBuilder
        plane=p.Planes.CreatePlane(nx.Point3d(*center[:2],ctx['bounds'][5]+ctx['cfg']['stock_top']+ctx['cfg']['clearance']),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
        nc.ClearanceBuilder.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
        nc.ClearanceBuilder.PlaneXform=plane
        nc.InitialType=cam.NcmPlanarBuilder.InitialTypes.Clearance
        nc.FinalType=cam.NcmPlanarBuilder.FinalTypes.Clearance
        cc._core._commit(b)
    def rim(e):
        bb=uf.ModlGeneral.AskBoundingBox(e.Tag)
        # The inner ring defines the nominal diameter. The boundary below
        # projects that ring onto the top face for the signed stock.
        if drills.ream.planar(a):
            return (abs((bb[3]-bb[0])-seg['diameter'])<.0001
                and abs((bb[4]-bb[1])-seg['diameter'])<.0001
                and max(abs((bb[i]+bb[i+3])/2-center[i])for i in (0,1))<.0001
                and abs((bb[2]+bb[5])/2-center[2]+.3)<.0001)
        return max(abs((bb[i]+bb[i+3])/2-center[i]) for i in range(3))<.0001
    edge,=[e for e in ctx['faces'][seg.get('rim',seg['face_tag'])].GetEdges() if str(e.SolidEdgeType)=='2' and rim(e)]
    for i,key in [(264,'floor_stock'),(265,'side_stock')]:uf.Param.SetDoubleValue(op.Tag,i,float(f[key]))
    member=dict(has_stock=0,stock=0.,has_tolerances=0,tolerances=[.01,.01],has_feedrate=0,feedrate_unit=1,feedrate_value=33.,has_blank_distance=0,blank_distance=0.,has_tool_position=0,tool_position=2)
    boundary=edge
    if drills.ream.planar(a):
        # Both existing edges lie on the finished 45-degree flank. Use the
        # sharp bore reference, not either end of the sloped surface.
        boundary=p.Curves.CreateArc(nx.Point3d(*center),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.),
            seg['diameter']*.5,0.,2.*math.pi)
        boundary.SetUserAttribute('XC_CSV_NOMINAL_RIM',-1,op.Name,nx.Update.Option.Now)
        boundary.Blank()
        ev['nominal_rim']=nominal_rim(p,nx,op,seg)
    recipe=dict(geometry_type=0,curve_tags=[boundary.Tag],boundary_data=dict(boundary_type=0,plane_type=1,origin=[0.]*3,matrix=[0.]*9,material_side=2,ignore_holes=0,ignore_islands=0,ignore_chamfers=0,app_data=None),member_app_data=[member])
    hole.frame._append_group_boundary(op,recipe,nx,uf,nx.Session.GetSession())
    ev['geom_tags']=[edge.Tag]
    z=center[2]-abs(float(f['bottom_offset']))
    x=uf.So.CreateXformDoubles(p.Tag,nx.UF.So.UpdateOption.DONT_UPDATE,[center[0],center[1],z],[1.,0.,0.],[0.,1.,0.],1.)
    uf.Param.SetTagValue(op.Tag,3007,x)
    require(uf.Param.AskTagValue(op.Tag,3007)==x,'倒角底部平面绑定失败')
    ev['actual']=dict(floor=z,side_stock=uf.Param.AskDoubleValue(op.Tag,265),floor_stock=uf.Param.AskDoubleValue(op.Tag,264))
    return op


def readback(op,nx,ev,seg,ptp):
    import complex_cam as cc
    cam=nx.CAM;uf=nx.UF.UFSession.GetUFSession()
    a=ev['source'];f=a['parameter_source'];kind=int(a['process_type'])
    part=nx.Session.GetSession().Parts.Work
    factory=getattr(part.CAMSetup.CAMOperationCollection,'Create'+a['nx_builder'])
    with cc._core._builder(factory(op))as b:
        fb=b.FeedsBuilder
        data=dict(spindle_rpm=fb.SpindleRpmBuilder.Value,feed=fb.FeedCutBuilder.Value,
            units=str(fb.FeedCutBuilder.Unit),toggle=int(fb.SpindleRpmToggle))
    speed=float(f['spindle_rpm']);rate=float(f['cut_feed'])
    if a['csv_sha256']==TABLE and a['line']==526 and a['row_sha256']==KEYS[0]:
        require(speed==rate==0. and same(ev['original_feeds'],[1800.,120.]),'G81 原模板转速或进给变化')
        speed,rate=ev['original_feeds']
    require(data['toggle']==1 and data['units']==str(cam.FeedRateUnit.PerMinute) and
        same([data['spindle_rpm'],data['feed']],[speed,rate]),'转速、进给或单位不符')
    if kind==18:
        require(uf.Param.AskTagValue(op.Tag,3007)!=0,'缺少倒角底部平面')
        data.update(floor=seg['center'][2]-float(f['bottom_offset']),
            side_stock=uf.Param.AskDoubleValue(op.Tag,265),floor_stock=uf.Param.AskDoubleValue(op.Tag,264))
        require(same([data['side_stock'],data['floor_stock']],[-.3 if drills.ream.planar(a) else .3,0.]),'倒角侧壁或底部余量不符')
    else:
        require(uf.Oper.AskOperType(op.Tag)==450,'原孔工序类型不符')
        rec=ptp.read(int(op.Tag))
        data.update(cycle=rec['ints'][13],depth_type=rec['ints'][14],depth=rec['doubles'][18],
            cut_feed=rec['doubles'][13],peck=rec['doubles'][33],peck_mode=rec['ints'][30])
        deep=kind in (12,14)
        # Only the G83 deep-drill operation reads depth_per_cut. Other rows
        # can carry the same UI value even for a single axial feed.
        step=float(f['depth_per_cut']) if kind==12 else 0.
        mode=1 if step>0 else 0
        if kind==14:
            step=ev['prior']['peck'];mode=ev['prior']['peck_mode']
            require(float(f['depth_per_cut'])==0. and a['subtype']=='G85','原表铰孔循环与步距不符')
        if template_cycle(a)==5:
            require(ev.get('rear_cycle_adjustment')==adapt_cycle(a),'原沉头循环的参数调整记录缺失')
        else:require('rear_cycle_adjustment'not in ev,'不适用的倒角循环调整')
        require(ev['prior']['cycle']==template_cycle(a) and data['cycle']==applied_cycle(a)
            and data['depth_type']==int(not deep) and close(data['cut_feed'],rate)
            and close(data['depth'],0. if deep else seg['depth'])
            and close(data['peck'],step) and data['peck_mode']==mode,'原孔深度、循环或步距异常 '+str(data))
        if precise(a,seg):
            require(ev['precision']==dict(original=[.03,.03],applied=[.001,.001]),'缺少公差记录')
            fine(op)
    return data

def target(raw,a):
    f=a['parameter_source'];kind=int(a['process_type'])
    if kind==18:return None
    if drills.bm.row(a) and kind==12:return drills.bm.pilot(raw,a)
    t=dict(raw)
    if kind==11:t.update(depth=float(f['specified_depth']),ptp='DRILLING')
    if kind==17:t.update(depth=raw['diameter']*.5+abs(float(f['side_stock'])),ptp='DRILLING')
    if kind==14:
        t.update(depth=raw['depth']+float(f['bottom_offset']),ptp='REAMING')
    if kind==12:
        angle=math.degrees(drills.half_angle(a)) if drills.row(a) else 59.
        drill_diameter=raw['diameter']
        if a['tool']!='{自动}' and a['row_sha256'] in drills.ream.FIELDS:
            drill_diameter=drills.ream.DIM[drills.common(a),a['tool']][0]
            require(close(drill_diameter+.2,raw['diameter']),'预钻和铰孔直径不符')
        if drills.blind.row(a):
            require(float(f['floor_stock'])==float(f['bottom_offset'])==0.,'锥底盲孔余量不符')
        t.update(depth=raw['depth']+float(f['bottom_offset'])+drill_diameter*.5/math.tan(math.radians(angle)),
            peck_mm=float(f['depth_per_cut']),feed_mm_min=float(f['cut_feed']),inherited_deep=(a['csv_sha256']==DEMO and a['line']==852 and a['row_sha256']==PLAIN[1]))
    return t

def make(ctx,nx,r,a,ev):
    seg=ctx['cycle_segments'][r['feature_id']]
    op=(chamfer if a['process_type']=='18' else create)(ctx,nx,seg,a,ev)
    if precise(a,seg):ev['precision']=fine(op,apply=True)
    ev['cycle_origin']=seg
    t=target(seg,a)
    if t:ev['segment']=t
    ev['nx_type']=type(op).__name__
    ev['builder']=a['nx_builder']
    ev['actual']=readback(op,nx,ev,t or seg,ctx['ptp'])
    for k,v in [('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
                ('TEMPLATE',a['native_sha256']),('FEATURE',ev['feature']),('TOOL',ev['tool'])]:
        op.SetUserAttribute('XC_CSV_'+k,-1,v,nx.Update.Option.Now)
    return op

def generate(ctx,nx,op,ev,folder):
    import WorkbenchP4Solid as solid,WorkbenchP4Recheck as qc,WorkbenchMaterial as mat,WorkbenchGouge as gx
    setup=ctx['setup']
    import WorkbenchP4 as p4
    p4.calculate(ctx,op)
    require(mat.valid_path(op),'孔循环无有效刀路')
    path=folder/(op.Name+'.cls')
    setup.OutputClsf([op],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
    ev.update(clsf_sha256=qc.sha(path),length=op.GetToolpathCuttingLength())
    if 'segment' in ev:
        ev['gouge']=solid.check(ctx,nx,folder,ev,op)
        if ev['source']['tool']=='ZXZ3':
            import json
            kit=json.loads((folder/'solid_tools'/(ev['solid_tool']['reference']+'.json')).read_bytes())
            tip=kit['pieces'][0]['box']
            require(kit['db_class']=='SPOT_DRILL' and kit['before']['fields']['TlFluteLnBuilder']==35.
                and abs(tip[3]-tip[0]-35.)<1.e-7,'点钻切削体长度错误')
            ev['spot_envelope']=dict(uf_flute_mm=35.,solid_flute_mm=tip[3]-tip[0],clsf_tail_mm=50.)
    else:ev['gouge']=gx.checked_operation(setup,op,nx,holder=True,legacy_user_stock=False)
    require(readback(op,nx,ev,ev.get('segment')or ev['cycle_origin'],ctx['ptp'])==ev['actual'],'生成后孔循环参数改变')

def path(lines,tool,ev,bounds):
    from WorkbenchCsvFrame import require_guard
    from WorkbenchP4Motion import numbers
    import WorkbenchP4Recheck as qc,WorkbenchCsvBores as bores
    require_guard(ev)
    a=ev['source'];f=a['parameter_source']
    require(ev['retained'] and ev['tool']==bores.uid(a)==tool['source_id']
        and target(ev['cycle_origin'],a)==ev.get('segment') and lines.count('$$ centerline data')==1,
        '原孔工序、刀具或深度数据丢失')
    ms,=[numbers(x[5:]) for x in lines if x.startswith('MSYS/')]
    require(ms==[0,0,0,1,0,0,0,1,0] and all(not x.startswith('CUTCOM/')for x in lines),'孔加工坐标系或补偿不符')
    p=tool['parameters']
    td,=[x for x in lines if x.startswith('TLDATA/')]
    if tool.get('reamer'):
        require(a['process_type']=='14' and a['subtype']=='G85'
            and p['TlTipLengthBuilder']==p['TlTaperAngBuilder']==0.,'铰刀型式与原表不符')
        want='TLDATA/DRILL,MILL,'
        fields=[p['TlDiameterBuilder'],0.,p['TlHeightBuilder'],180.,p['TlFluteLnBuilder']]
    elif 'TlPointAngBuilder'in p:
        want='TLDATA/DRILL,MILL,'
        length=p['TlFluteLnBuilder']
        if tool.get('spot_drill'):
            # The SPOT_DRILL standard CLSF reports overall length in both slots.
            # Keep the original 35 mm cutting portion for reach and material checks.
            require(ev.get('spot_envelope')==dict(uf_flute_mm=35.,solid_flute_mm=35.,clsf_tail_mm=50.)
                and length==35. and p['TlHeightBuilder']==50. and a['tool']=='ZXZ3','点钻实体刃长未验证')
            length=50.
        fields=[p['TlDiameterBuilder'],0.,p['TlHeightBuilder'],p['TlPointAngBuilder'],length]
    else:
        want='TLDATA/MILL,'
        fields=[p['TlDiameterBuilder'],0.,p['TlHeightBuilder'],0.,p.get('TlTipAngBuilder',0.)]
    require(td.startswith(want) and math.dist(numbers(td[len(want):]),fields)<.0001,'刀位刀型或刃长不符')
    if 'segment' in ev:
        t=ev['segment']
        _,cycle=qc.cycle_motion('\n'.join(lines),t)
        expected={526:'DRILL,CLEAR',527:'DRILL,DEEP,STEP',851:'DRILL,CLEAR',852:'DRILL,DEEP,CLEAR',853:'DRILL,DWELL,CLEAR'}
        require(cycle and cycle['source'].startswith('CYCLE/'+({4:'DRILL,CLEAR',6:'DRILL,DEEP,STEP',9:'BORE,CLEAR'}[applied_cycle(a)] if drills.row(a) else expected[a['line']])+',') and cycle==ev['full']['cycle'] and close(cycle['rate'],ev['actual']['feed'])
            and t['depth']<=p['TlFluteLnBuilder'] and 'solid_tool' in ev,'刀位循环进给、刀尖或装配异常')
    else:
        ten=drills.ream.planar(a)
        twelve=ten and drills.bm.row(a)
        require((ten or (a['csv_sha256']==TABLE and a['line']==528 and a['row_sha256']==KEYS[2]))
            and not any(x.startswith('CYCLE/') for x in lines),'错误的平面倒角')
        radius=4.3 if ten else .45
        if drills.rim.contour(a):
            # 90 degree DJ6. The nominal contour lies C0.3 outside the pre-bore.
            diameter=ev['cycle_origin']['diameter']
            lo,hi=drills.rim.CONTOURS[a['line']-8][1]
            require(lo<=diameter<=hi and close(float(f['bottom_offset']),2.3)
                    and close(float(f['side_stock']),-.3),'反面孔口尺寸不符')
            radius=diameter*.5+.3-2.3
        elif ten:
            require(close(ev['cycle_origin']['diameter'],12. if twelve else 10.) and close(float(f['bottom_offset']),2. if twelve else 1.)
                and close(float(f['side_stock']),-.3),'精孔原始倒角要求不符')
        u,v,z=ev['cycle_origin']['center']
        arcs=[numbers(x[7:]) for x in lines if x.startswith('CIRCLE/')]
        orbit=[c for c in arcs if math.dist(c[:2],[u,v])<.0001]
        levels=[numbers(x[5:])[2]for x in lines if x.startswith('GOTO/')]
        require(len(orbit)>=3 and all(math.dist(c[:7],[u,v,ev['actual']['floor'],0.,0.,-1.,radius])<.00015 for c in orbit)
            and abs(min(levels)-z+float(f['bottom_offset']))<.00015
            and [float(x.split(',')[1])for x in lines if x.startswith('FEDRAT/MMPM,')]==[ev['actual']['feed']],
            '原平面倒角刀位、半径、深度或进给改变')
    return {}

def hide_new_net_boxes(plan,part,nx,existing):
    """Before saving the isolated worker copy, hide only verified NX auxiliary blanks."""
    if not plan['config']['setup_binding'].get('blank') or not net_block(plan):return
    import xc_setup_binding as sb
    uf=nx.UF.UFSession.GetUFSession()
    for b in part.Bodies:
        if int(b.Tag) in existing or b.IsBlanked:continue
        if [f.FeatureType for f in b.GetFeatures()]!=['Tooling Box']:continue
        require(b.IsSolidBody and math.dist(sb.body_record(b,uf,True)['bounds'],plan['analysis']['bounds'])<1.e-6,
                '副本中新增包容体与净料不符，未隐藏或保存')
        b.Blank()
        require(b.IsBlanked,'无法隐藏新增净料包容体')


def replay_net_plan(plan,part,body,fixture,nx):
    """Reopen: never use saved NX object tags as live pointers to stock."""
    a=plan['analysis']
    binding=plan['config']['setup_binding']
    if len(a['bodies'])==1 or not binding.get('blank') or not net_block(plan):return None
    import xc_setup_binding as sb
    uf=nx.UF.UFSession.GetUFSession()
    originals=a['bodies']
    target,=[t for t in originals if t['tag']==a['body_tag']]
    require(binding['part_tag']==a['part_tag'] and binding['body']['tag']==target['tag']
            and target['solid'] and not target['blanked'] and len({v['tag'] for v in originals})==len(originals)
            and all(t['solid'] and t['blanked'] for t in originals if t!=target),'原目标或净坯绑定异常')
    bounds=a['bounds']
    x,y,z,X,Y,Z=bounds
    require(body.Tag!=fixture.Tag and body.IsSolidBody and not body.IsBlanked
            and math.dist(sb.exact_bounds(body,uf),bounds)<1.e-6,'重开后目标实体不符')
    boxes=0
    for b in part.Bodies:
        if b.Tag==body.Tag:continue
        kinds=[g.FeatureType for g in b.GetFeatures()]
        if b.Tag==fixture.Tag:
            require(b.IsSolidBody and b.Name=='XC_VIRTUAL_TEST_PLATE' and b.IsBlanked and kinds==['BLOCK']
                    and math.dist(sb.body_record(b,uf,True)['bounds'],[x-10,y-10,z-16,X+10,Y+10,z-6])<1.e-6,
                    '重开后检查体与模拟底板不符')
            continue
        require(b.IsSolidBody and b.IsBlanked and kinds==['Tooling Box'] and
                math.dist(sb.body_record(b,uf,True)['bounds'],bounds)<1.e-6,'重开后存在未知实体或非净尺寸包容体')
        boxes+=1
    require(boxes>=len(originals)-1,'重开后原净尺寸包容体不完整')
    # Reuse the original feature/edge identities only for checking original
    # plan consistency. The actual CAM groups are bound below to live tags.
    return (plan,target)


def verify(op,tool,nx,plan,ev,body,fixture):
    # Keep the original analysis byte-for-byte intact for signed cone/edge
    # evidence. Only the view of net blank bodies is local to this check.
    token=_reopened_net.set(replay_net_plan(plan,op.OwningPart,body,fixture,nx))
    try:return _verify_bound(op,tool,nx,plan,ev,body,fixture)
    finally:_reopened_net.reset(token)


def _verify_bound(op,tool,nx,plan,ev,body,fixture):
    import complex_cam as cc,WorkbenchCsvTools as ct,WorkbenchToolAudit as audit
    import WorkbenchCsvBores as bores,xc_hole_source_native as hole
    rows=bores.sequence(plan['process_lookup'])
    if not rows:
        candidates=[m for m in plan['template_matches'] if m['feature_id']==ev['feature']]
        item,=candidates
        require(drills.ream.mixed(plan,item),'混合件铰孔绑定变化')
        c=drills.candidate(plan,item,plan['workbench_binding']['resources']['hole'])
        rows=[row for row in plan['process_lookup']['items'] if drills.ream.mixed_row(row)
              and row['source']['line']==c['source']['line'] and row['dimensions']==item['descriptor']
              and row['face_tags']==item['face_tags']]
        require(len(rows)==1 and bores.confirm(plan),'混合孔模板绑定已变更')
    else:require(bores.independent(plan) and bores.confirm(plan),'孔模板绑定已变更')
    r,=[x for x in rows if x['feature_id']==ev['feature']]
    a,=[a for a in r['stages'] if a['line']==ev['source']['line']]
    raw=segment(plan,r)
    selected,=ev['geom_tags']
    info={v['tag']:v for v in plan['analysis']['faces']}
    top,=[v for v in info.values()if v['uf_type']==22 and v['normal'][2]>.999999 and close(v['bounds'][5],raw['center'][2])]
    base_ring=info[raw['face_tag']] if drills.ream.planar(a) else top
    require(selected in set(base_ring['edge_tags'])&set(info[raw.get('rim',raw['face_tag'])]['edge_tags'])
        and a['nx_builder']==ev['builder'],'孔口边或原生构建器变化')
    require(a==ev['source'] and bores.uid(a)==ev['tool'] and raw==ev['cycle_origin']
        and target(raw,a)==ev.get('segment') and ev['feature']==r['feature_id'],'原始行、加工深度或选刀已变更')
    part=op.OwningPart;setup=part.CAMSetup
    if drills.ream.planar(a):
        require(nominal_rim(part,nx,op,raw)==ev.get('nominal_rim'),'保存后名义孔口圆发生变化')
    wp=op.GetParent(nx.CAM.CAMSetup.View.Geometry)
    with cc._core._builder(setup.CAMGroupCollection.CreateMillGeomBuilder(wp))as g:
        require(cc._core._tags(g.PartGeometry)==[body.Tag] and cc._core._tags(g.CheckGeometry)==[fixture.Tag],
            '保存的零件或检查体不符')
    lib=ct.Library(plan['process_lookup']['tool_library'])
    t=lib.read_source(ev['tool'])
    num=nx.UF.UFSession.GetUFSession().Param.AskIntValue(tool.Tag,1038)
    audit.inspect(part,nx,tool,t,num,audit.assembly_plan(t,holder()))
    actual=readback(op,nx,ev,ev.get('segment')or raw,hole.Legacy450(nx.Session.GetSession()))
    require(actual==ev['actual'] and type(op).__name__==ev['nx_type'],'保存重开后参数或类型发生变化')
    return True
