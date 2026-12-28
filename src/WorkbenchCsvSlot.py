"""The two original V4 slot operations. Bind the selected .ms child and read every consumed value back."""
import math,hashlib
from pathlib import Path
from WorkbenchCsvExterior import require
import WorkbenchCsvChamfer as ch
TABLE='ca649a667f84c3ef7edf00c19214025832401247267f63902b3edf8e817a8845'
LIB='17a86fd4b0b3d41776cb42d11243fa521827ac19bb1f367bd8d2347e3390eca4'
NAME='模圣零件自动编程示范刀库'
PRT='7879a0d9049da3efd1a699b0e517d930428320a9cf28f9bfefc9a1e7e18c38ce'
BLOCKS={177:(3.2,4.3,3,':12:13677'),191:(4.5,8.2,4,':15:17101'),205:(8.2,12.2,6,':5:5714'),219:(12.2,20.2,10,':0:33')}
HASHES={185: '123da2af16b15fc7aa786a4375069dd2309780b865e4b9ccbffd233b8c208698', 186: '23b6f2bf1848e3b20088474c1021a9f1491430ad78afc254b871e45321fcc7be', 199: '81084805a92b7b7ebcc3d1c49eae1fe036f0409d400e70411447a3ccd4494279', 200: 'b428dd450d8ee1ef04b33e0233016d0925f3d54fc96eca6646225385e67eb2f2', 213: '02b41fde8b5789d61fab0610385f628ef29fc4f7944c6a22fad55868d4a9264a', 214: 'a4bbdcf0ddb341fe01d755678d12f24266596bf0899ef484e4671967a9b43f1e', 227: '694a6cb7791a0234869ceb8c84c03e2173ee062fb2adb8b01cba1873bda80ae0', 228: 'be2f3536b75da6e3a3b1dca4d2235a1271176d19594e576db20a4dd36d785296'}
def uid(a):
    line=a['line']
    k,i=next((k,line-k-8)for k in BLOCKS if line-k in (8,9))
    _,_,D,serial=BLOCKS[k]
    require(a['csv_sha256']==TABLE and a['row_sha256']==HASHES[line] and a['tool']=='D%dC'%D and
        a['template']=='ms_cam_frame' and a['native_sha256']==PRT and a['nx_subtype'] and a['unique_tool']
        and a['process_type']=='303' and a['nx_builder']=='ZLevelMillingBuilder'
        and a['subtype']==('等高螺旋','等高层切顺铣')[i],'通腰槽需原表指定的两道等高工序')
    return LIB+serial

def notice():
    return '原表声明 MSaaa，单件使用已绑定主刀库 '+NAME+'，逐行读取开粗与光侧参数'

def selected(ref):
    return ref.get('sha256')==LIB and Path(ref['path']).name==NAME+'.ms'

def eligible(q,r):
    try:
        src=r.get('source')or{}
        if not (src.get('sha256')==TABLE and r.get('kind')=='through_capsule_slot' and
            r['level'] in ('P1','P2') and r['state']=='csv' and r['base_status']=='matched' and
            not r['thread_data'] and selected(q['tool_library']) and notice() in r['limits']):return False
        k=src['line'];low,high,D,_=BLOCKS[k]
        d=r['dimensions'];w=d['width_mm']
        return (len(r['stages'])==2 and all(a['line']==k+8+i and uid(a) for i,a in enumerate(r['stages']))
            and d['family']==14 and d['subtype']==1 and 0<d['depth_mm']<=10.000001 and low<=w<=high
            and D+.2<w and w<=2*D and abs(d['inner_radius_mm']*2-w)<1.e-6 and d['length_mm']>w
            and len(r['face_tags'])==len(set(r['face_tags']))==4
            and set(r['face_tags'])==set(d['side_face_tags'])==set(d['seed_face_tags']))
    except (KeyError,TypeError,ValueError,StopIteration):return False

def validate_volume(p,rows):
    q=p['process_lookup'];a=p['analysis'];cfg=p['config']
    bound=p['workbench_binding']['resources']
    row,=rows
    require(len(q['items'])==2 and eligible(q,row) and q['tool_library']==bound['tool_library'] and
        bound['frame']['sha256']==TABLE and row['source']['path']==bound['frame']['path']
        and a['units']=='mm' and cfg['mcs_origin']==cfg['setup_binding']['mcs_origin']==[0.,0.,0.]
        and all(cfg[k]==0. for k in ('stock_side','stock_bottom','stock_top')),'通腰槽只支持独立的净尺寸验证件')
    match,=[m for m in p['template_matches']if m['feature_id']==row['feature_id']]
    require(match['source']==bound['frame'] and match['status']=='matched' and match['block_line']==row['source']['line']
        and set(match['face_tags'])==set(row['face_tags']) and
        [(t['line'],t['row_sha256'])for t in match['rows']]==[(t['line'],t['row_sha256'])for t in row['stages']],
        '通腰槽未命中原表')
    top,=[t for t in q['items']if t['kind']=='exterior' and t['state']=='reference' and not t['stages']]
    fs={f['tag']:f for f in a['faces']};d=row['dimensions'];x,y,z,X,Y,Z=a['bounds']
    entry=fs[d['entry_face_tag']];exit_face=fs[d['exit_face_tag']]
    require(top['face_tags']==[entry['tag']] and len(a['faces'])==len(fs)==10 and abs(Z-z-d['depth_mm'])<1.e-6,
        '通腰槽顶底面或板厚不符')
    rest=[v for k,v in fs.items()if k not in row['face_tags']]
    for i in range(3):
        for sign in (-1.,1.):
            v=[0.,0.,0.];v[i]=sign
            f,=[f for f in rest if f['uf_type']==22 and math.dist(f['normal'],v)<1.e-6]
            box=list(a['bounds']);box[i if sign>0 else i+3]=box[i+3 if sign>0 else i]
            require(math.dist(f['bounds'],box)<1.e-6 and len(set(f['edge_tags']))==(8 if i==2 else 4)
                and (i!=2 or f is (entry if sign>0 else exit_face)),'板件外表面不符')
    tags=row['face_tags'];slot=[fs[t]for t in tags]
    left,right=sorted([f for f in slot if f['uf_type']==16],key=lambda t:t['bounds'][0])
    u,v=left['point'][:2];end,right_y=right['point'][:2];rad=d['inner_radius_mm']
    require(abs(v-right_y)<1.e-6 and end>u and abs(end-u+2*rad-d['length_mm'])<1.e-6 and
        min(u-x,X-end,v-y,Y-v)>rad,'通腰槽必须完整、沿 X 向')
    for f in slot:
        e=set(f['edge_tags'])
        require(len(e)==4 and all(len(e.intersection(t['edge_tags']))==1 for t in (entry,exit_face)),
            '通腰槽未贯通')
    for arc,X0,side in [(left,u,-1),(right,end,1)]:
        require(arc['sense']==-1 and abs(arc['radius']-rad)<1.e-6 and abs(abs(arc['direction'][2])-1)<1.e-6
            and abs(arc['uv_bounds'][1]-arc['uv_bounds'][0]-math.pi)<1.e-6 and
            math.dist(arc['bounds'],[min(X0,X0+side*rad),v-rad,z,max(X0,X0+side*rad),v+rad,Z])<1.e-6,
            '通腰槽端部半圆不符')
    for side in (-1,1):
        f,=[f for f in slot if f['uf_type']==22 and abs(f['normal'][1]+side)<1.e-6]
        require(math.dist(f['bounds'],[u,v+side*rad,z,end,v+side*rad,Z])<1.e-6 and
            all(len(set(f['edge_tags']).intersection(t['edge_tags']))==1 for t in (left,right)),
            '通腰槽直壁不连续')
    return True

def load_fields(bound,a,depth,tag):
    import xc_frame_source_program as v4
    src=v4.load_sources(dict(strategy=bound['frame'],tool_library=bound['tool_library'],selection_reference='XCtool single-part bound frame'))
    c,=[r for r in src['catalog']['rows'] if r['source']['line']==a['line']]
    require(c['fields']==a['parameter_source'] and c['source']['row_sha256']==a['row_sha256'],'未匹配原工艺行')
    tool=v4.named_tool(a['tool'],src,depth+2.)['selected']
    require(tool and tool['id']==uid(a) and not tool['reasons'],'刀具与原工艺不符')
    evidence=dict(strategy=c['source'],library_sha256=tool['sha256'],tool_id=tool['id'],record_sha256=tool['record_sha256'])
    child=v4.source_child.resolve_frame_child(c,tool['original_record'],policy=v4.source_child.SOURCE_POLICY,source=evidence)
    require(child['ok'] and child['selection_ready'] and child['effective_label']==c['fields']['tool_parameters'],'未命中命名刀具参数')
    # Preflight uses the pinned template identity. During generation make()
    # checks the actual NX class and resolves the child again with its tag.
    mode_source=(dict(tag=tag) if tag is not None else
                 dict(expected_builder=a['nx_builder'],template_sha256=a['native_sha256'],phase='candidate'))
    sol=v4.source_fields.resolve(c['fields'],child['selected'],process_type=303,native_mode=dict(operation_type=0x107,
        source=mode_source),source=evidence,tool_dimensions=tool['dimensions_mm'])
    require(sol['ok'] and sol['fields']['stepover']['action']=='preserve','未匹配原工序参数')
    vals={v['field']:v['value']for v in sol['writes']}
    require(set(vals)=={'depth_per_cut','cut_feed','spindle_rpm','floor_stock','side_stock'} and
        float(c['fields']['bottom_offset'])==2.,'未匹配完整刀具参数或底部偏置')
    return dict(values=vals,label=child['effective_label'],child_sha256=child['payload_sha256'],record_sha256=tool['record_sha256'])

def read(b,op,nx):
    uf=nx.UF.UFSession.GetUFSession();lev=b.CutLevel;fb=b.FeedsBuilder
    return dict(spindle_rpm=fb.SpindleRpmBuilder.Value,cut_feed=fb.FeedCutBuilder.Value,
        spindle_enabled=bool(fb.SpindleRpmToggle),per_minute=fb.FeedCutBuilder.Unit==nx.CAM.FeedRateUnit.PerMinute,
        side_stock=uf.Param.AskDoubleValue(op.Tag,265),floor_stock=uf.Param.AskDoubleValue(op.Tag,264),
        depth_per_cut=uf.Param.AskDoubleValue(op.Tag,342),distance=lev.GlobalDepthPerCut.DistanceBuilder.Value,
        mode=str(lev.GlobalDepthPerCut.StepoverType),range_type=str(uf.Param.AskIntValue(op.Tag,5400)),
        change=b.ToolChangeSetting.ZoffsetToggle,zoffset=b.ToolChangeSetting.Zoffset.Value,
        ipw=str(b.CutParameters.IpwType),check_ipw=b.CutParameters.CheckIpwCollisions)

def validate(ev):
    a=ev['source'];v=ev['actual'];f=ev['consumer'];w=ev['writes']
    require(uid(a)==ev['tool'] and ev['builder']==a['nx_builder'] and len(set(ev['geom_tags']))==4
        and f['label']==a['parameter_source']['tool_parameters'] and w==dict(f['values'],bottom_offset=2.),
        '原表、命名刀具参数或几何记录不符')
    require(v['per_minute'] and v['spindle_enabled'] and not v['change'] and v['zoffset']==0.
        and abs(v['distance']-v['depth_per_cut'])<1.e-6 and v['range_type']=='1'
        and all(abs(v[k]-x)<1.e-6 for k,x in f['values'].items()),'原始刀具参数未正确应用')
    if ev.get('retained'):
        from WorkbenchCsvFrame import require_guard
        require_guard(ev)

def make(ctx,nx,item,a,ev):
    import complex_cam as cc,WorkbenchCsvMilling as mill,WorkbenchCsvPocket as pocket
    setup=ctx['setup'];oc=setup.CAMOperationCollection;cam=nx.CAM
    tool=ctx['tools'][ev['tool']];body=ctx['body'];fixture,=ctx['fixtures']
    require(nx.Session.GetSession().IsBatch and uid(a)==ev['tool'],'通腰槽仅允许已绑定刀库及 NX 副本')
    tags=item['face_tags']
    op=oc.Create(ctx['program'],ctx['method'],tool,ctx['wp'],a['template'],a['subtype'],
        cam.OperationCollection.UseDefaultName.FalseValue,ev['name'])
    setup.SetTemplateStatus([op],False,False)
    for k,v in [('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
                ('TEMPLATE',a['native_sha256']),('FEATURE',item['feature_id']),('TOOL',ev['tool'])]:
        op.SetUserAttribute('XC_CSV_'+k,-1,v,nx.Update.Option.Now)
    depth=item['dimensions']['depth_mm']
    require(type(op).__name__=='ZLevelMilling','需要原表等高操作')
    sol=ev['consumer']=load_fields(ctx['slot_resources'],a,depth,op.Tag)
    w=ev['writes']=dict(sol['values'],bottom_offset=float(a['parameter_source']['bottom_offset']))
    with cc._core._builder(oc.CreateBuilder(op))as b:
        require(type(b).__name__==a['nx_builder'],'通腰槽原生类型变化')
        ev.update(prior=read(b,op,nx),geom_tags=tags,builder=type(b).__name__)
        mill.inherit_registers(b)
        cc._core._geometry_binding(b,'PartGeometry',[body])
        cc._core._geometry(b,'CutAreaGeometry',[ctx['faces'][tag]for tag in tags],0.,ctx['cfg']['tolerance'])
        g=b.CheckGeometry;gs=g.CreateGeometrySet();gs.Selection.Add([fixture]);g.GeometryList.Append(gs)
        require(ev['prior']['zoffset']==0.,'存在非零 Z 偏移')
        b.ToolChangeSetting.ZoffsetToggle=False
        cp=b.CutParameters
        cp.FloorSameAsPartStock=False
        for key in ('PartStock','WallStock','FloorStock'):
            cc._core._length_value(cp,key,w['floor_stock' if key=='FloorStock' else 'side_stock'],cam)
        b.FeedsBuilder.SpindleRpmToggle=1
        b.FeedsBuilder.FeedCutBuilder.Unit=cam.FeedRateUnit.PerMinute
        cc._core._value(b.FeedsBuilder,'SpindleRpmBuilder',w['spindle_rpm'])
        cc._core._value(b.FeedsBuilder,'FeedCutBuilder',w['cut_feed'])
        lev=b.CutLevel
        require(lev.InitializeData(),'无法初始化切削层')
        lev.RangeType=cam.CutLevel.RangeTypes.UserDefined
        lev.TopZc=ctx['bounds'][5]
        require(lev.InitializeData(),'未初始化切削范围')
        lev.SetRangeDepth(0,depth+w['bottom_offset'],cam.CutLevel.MeasureTypes.TopLevel)
        lev.CutLevelType=cam.CutLevel.Types.Constant
        lev.GlobalDepthPerCut.StepoverType=cam.StepoverBuilder.StepoverTypes.Constant
        cc._core._length_value(lev.GlobalDepthPerCut,'DistanceBuilder',w['depth_per_cut'],cam,True)
        lev.ApplyGlobalDepthPerCut()
        cc._core._commit(b)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        mill.check_registers(b,tool,nx)
        pocket.geometry(b,body,fixture,tags,cc)
        ev['actual']=read(b,op,nx)
        validate(ev)
    return op

def verify(b,op,nx,p,ev,body,fixture,mapped):
    import complex_cam as cc,WorkbenchCsvPocket as pocket
    r,=[r for r in p['process_lookup']['items']if r['feature_id']==ev['feature']]
    validate_volume(p,[r]);validate(ev)
    pocket.confirm_main(p)
    a=ev['source']
    require(a in r['stages'] and ev['geom_tags']==r['face_tags'],'通腰槽原表或选面变化')
    pocket.geometry(b,body,fixture,[mapped(t)for t in r['face_tags']],cc)
    return (read(b,op,nx)==ev['actual'] and ev['consumer']==load_fields(p['workbench_binding']['resources'],
        a,r['dimensions']['depth_mm'],op.Tag))
