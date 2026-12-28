"""Original V6 603. Reconstruct only a uniquely proved pre-chamfer rectangle."""
from pathlib import Path
import math
from collections import Counter
from WorkbenchCsvExterior import require

EDGE='1ecd70daec8851dadd9c011b2fa828a7e2e15a3c9c67671949e48f980e9162fc'
LIB='671a5d82af5805e91871d9e845355f06f72c29216f4ceabfe86ebf397a2def2d'
AL='5f68456b2736bd422bbb526c0dd404e03a17f26bec5562f93490c62d4d8abde3'
COMPLEX='f2299bbae504728a040019995299ae9110f95552100da5399b978ff9dec6171f'
NAME='XC_EDGE_PREFORM'
GEOM='Geometry - '
# Each pin covers the original line, parameters, native builder, PRT and cutter.
PROFILES={
    # XCWB-V9复杂吸盘外形
    'a7abb65ea0c2f6e9288286699bbb83a63edd4564a1962f3ca2e2fa80fd6e9a64':(COMPLEX,(
        (':24:11086', 'eb7093e2a361153ab04486e409090d149ad384d687693f5d2ad6f02e915bbee3'),
        (':47:21679', 'bc82baa4674d2a49c321c45777ef1e4126beff68abbd944077ec4fe791286f31'),
        (':39:17995', 'fdabdf6909b52762ea85270965c2f4fe36772c6b1c61f810ef7986b25bb62200'),
        (':39:17995', 'ff30b9da653340c4dc4f12779f6f5e85cad8a491f448dd8f36baa31579492c8b'),
        (':6:2780', '9ad5b6c1afd9a00de708df71d12785817ee52db4c248e59324362314b8c45a2b'),
    )),
    # 钢件外形-磁台AB胶-分层
    'b0b7ad078710564941f45139cb131ac67e775a9d1a27d0a92e67fcf068dcdd24':(LIB,(
        (':24:11086', 'de4e45ce8160a25fe2f201b7c1af514631db98b3866e7e556bd89543eb474c38'),
        (':47:21679', '40c85e7802a6128b836548f723e6a896d3aa5cb1f5dcd91f16deab5debb94fcf'),
        (':37:17074', 'dbef5ed4bd548680b77e307b8815ffe2549a204f9c1d48262d92a6248a1acd56'),
        (':37:17074', '22da957c17965817d67b6f9ec05eea9b96b995f85681b189cb9759e7fc399844'),
    )),
    # 钢件外形-磁台AB胶-精板中光
    '8fcbc8a01e1c02bcb48747ed10215dfaa88d97b4428164f689527219be99313a':(LIB,(
        (':24:11086', '844eeffd762e7312f42522a86ea9262c13cf25accac6316ef79ea065cbdab4af'),
        (':47:21679', 'e8c12aa3b9c756ae8fe3e21bb4e155acd48cef0415d52ec31ed7c1b9f7525f5c'),
        (':37:17074', 'f629b44c7ee6a05ca871ce09040810299e36e755c82b39304eb5c6d58a4eed53'),
        (':37:17074', 'd667c2ebe3e61cd7e76ad66e3906ad1a54cbfc9d2a5eb3247174c378fb029973'),
    )),
    # 钢件虎钳-分层
    '3a104ef3ea643d5acca60af836bfa6f871e19d79157b8c0d68515ce818d2af6f':(LIB,(
        (':24:11086', '733014ccf0f6067a3ac5754f810489f5c91ab27fdba64df83f51462937b6183d'),
        (':47:21679', 'f7b3bf5d0056086e5b2314343cc755b882e642f409dc5f73b1f7c91641aa61cb'),
        (':37:17074', '69c7dbd2a28ba3b0c938ec8b3c55118dac6625c3bf066e1d442923cbe594be36'),
    )),
    # 铝件-IPW
    'f7e3bb2e3442cfadacdd2a77df8455902f39dbc922d035fda541b1b648b1ce38':(LIB,(
        (':24:11086', '2891d7fdd9e07ad0d1b1365f83c7222fb935efb36207ed6f537a75fba87dc64c'),
        (':28:12927', '4c324b2a0e854beac149aceecca89e1ad1cfaa1c055643d3bed19994fd63d8e4'),
        (':39:17995', '9edde0f5a0da39784da8d68feae0c8b31dea208b688dcc10a1f3b1e81c2b9bb0'),
        (':39:17995', '4ab092e77d4745eef40dd6d2c627aa8de6fdb3a000db8244901045bd2d495995'),
        (':24:11086', 'bcc99844574cf1e01675ddfc190ac2ccd49759e5463887cf5f600d2ba1171354'),
        (':47:21679', 'af62e6a7c47b45b3ff47695dc2691a2fe8286e2a023c6c5484c67561040ace71'),
        (':15:6906', '6a07fe13a6972686b07925c88e7c9bd897325292dc331b3d3f18034b54deead6'),
        (':6:2780', '71e0a5ff33bcfb0e4ec3deb92c3303a950b0c1bc6401b3d5974aaaa08765d154'),
        (':6:2780', 'e2bab2bcb1b98e483c1055c998e82a4a805892bdb08704fc07ce9f07e1944cf6'),
        (':39:17995', '2460a57dd959ecd078570cac1eb4b43973770d00e1dfcccb54a4344debfa2f35'),
        (':39:17995', '9a3b1f07bb62ece8975433e75132e803c06ac3e149ae30be37bed5a9c41fa8c0'),
    )),
    # 铝件反面-外形倒角
    '1ecd70daec8851dadd9c011b2fa828a7e2e15a3c9c67671949e48f980e9162fc':(LIB,(
        (':47:21679', '10421fa2dfd839879b3426a2451196014a17f1cd6effcc64722074d94c1c955f'),
    )),
    # 铝件外形-吸盘AB胶
    'df707bbbc9cb76f87a5b16686dbca6839d8f1c935d578c604d4b9f6ca6a7ff9d':(LIB,(
        (':24:11086', '6cc3b074e76515b17f65ccace37e61ef82d309e4a9306385ba9be0ee54f6440d'),
        (':47:21679', 'f07ddcf4c8709b12713e0f037595d49768fb024c39f607362077b724db05bd9c'),
        (':39:17995', '3a364c1ab6ccaa17b107f2e65e0b7f64ebc5087467f56ec331b3b84cb4addd3b'),
        (':39:17995', '68644eb4c95038ca136b781e6e679cfe3d73f6777169b601b6cdadb279457631'),
    )),
    # 铝件外形-吸盘AB胶水-D4清角
    'b29416830f79639228823ae709b46384e688f3417a5e2c7b799fa15e62f98c35':(LIB,(
        (':24:11086', '8692a19a12cc837c30fc78f5c0eec78e530f5371c0530df467435ffbbdd0a0c6'),
        (':28:12927', '56f4b21e63a33387b4b8c13c8504ecd089f52eabc7b5a9c664a52a5819d91f27'),
        (':47:21679', '8fe5b0f9fa35a3e9711ee3974803a4c2d6b00d896fd84e035a581dffec6d6b66'),
        (':39:17995', 'b9ac0692a9d6edfbf3ef0d14ff2051a017a0bad084b8f32889efec04e112b364'),
        (':39:17995', '6efa5d0366c1458257856917ee4f88ed2621c619ecc3a59233e4bdc59ef39056'),
    )),
    # 铝件外形-吸盘AB胶水-斜面
    'a0e36812c33d285ad500f265d1172559ca79b6f7b2c95249c74939a1eb19d927':(LIB,(
        (':24:11086', '20875b9bc97a34920eaed9907d68a649ba6ecc32bf61b5ebc6f8f7c34bdeacbf'),
        (':47:21679', 'bf7d01ba2b5d3c809b925dd31728c2374bf20813313e31575202b4ad496baa5f'),
        (':15:6906', '60d01ba70b9dc15a8027b9b850e649b12154cb76fba6ec212c400c3f58579c3e'),
        (':39:17995', '1462e8633c3a92701efa59dad9888dc47cfa7b96db7ebd44292a32e1f0731732'),
        (':39:17995', '859378d52303c29b6d6a7eadb3e5f65ae1fcb61def01c2b2f530078aba35d064'),
    )),
    # 铝件外形加工-斜面
    '20cd443dd8b87c0d0362ddf685a60484255d146d68033fb8f71b494205f6b64a':(AL,(
        (':0:24', 'da192e8f8c298c90da983d00f882352b32e1e99907984fa93ac651c681365db5'),
        (':136:61162', '5196da79d716ad4020ea9aff46edce1a32ce2ed6a9c3e663ee187e371b3534b2'),
        (':97:43653', '27ba3fa973b655fe9dad3a7fb63c9721798df5002f35c949fa183a229411136c'),
        (':134:60265', 'afe3ccb51675b6f919b05e6295e382fd6efd5ba36b4eb2ab0d9bcd51b80261fb'),
        (':134:60265', '50c5308a26d57507c091dbd489650db88821cdcb95c63a4e75a09b37bf37eea8'),
    )),
    # 铝件外形加工
    '81d3d52bf3101895c406bd361551673808c893417b7034be5ae15e719cea53ff':(AL,(
        (':0:24', '2ae22197a26cbcdefd7c411f82b037562cba4ae35ca2afe83790c7d5dd625218'),
        (':136:61162', '91a53c7025ffcb695e34932568bd60e652ad07c7e73945df23f39c24861159ac'),
        (':134:60265', '920c7db605a63763983be2c4ac8aa84feb9a7662c0173e6cacacc401f165b5a3'),
        (':134:60265', 'e6a7c88c0b4b7574b0f3a4178b956756f75ff6fb90b307e88cba88326a7a702d'),
    )),
    # 铝件虎钳-分层
    'cc20f5a1fff4f56cb122f2f7a48832137fd3d3e176c665ecccbe67d99f45153d':(LIB,(
        (':24:11086', '9ea5a77e39a0cbf5865fcd68170a30e4b299ce409c50a01df6b3663f1e70f696'),
        (':47:21679', 'f95f336592c13024f488fe0a8bb090a8bd5d13a70022dbbebca6477366eb3676'),
        (':37:17074', '82b0dd3c0934bc21f79c4ae7743fb7dc9b87d4e6bf7a062f7b6d105fe160e172'),
    )),
    # 铝件虎钳-动态分层
    '687941fe90fd8aee5a9e676d0e1661d4434a901f64ef0a15f3b262ae6572302f':(LIB,(
        (':24:11086', '6ba535371a5b0e62b743a5634883de7bb0b199e124f7f8f58d2f770a151737e6'),
        (':47:21679', '5be06d4fcfb30520471ae6efce287d71d998b41b16eb6e948340c3d46f68955c'),
        (':37:17074', '09cf0f7380d601d9b9236b2792e3b68a1a0bbd32005de212f8b07e1c166f1a63'),
    )),
    # 铝件虎钳-粗皮刀
    'e18b1626d6020e9837784ec80faab7d88c1b32ec174a50a6084799a14e59dc41':(LIB,(
        (':24:11086', '14207cb00c4ad7f95b80075c8db76fcad079c4cf86cdaec0ba5a458ec4d532da'),
        (':47:21679', '6c4c122c13ad7a72a2d77d61e512538bbad221a3ecc4834d90da2b62b4481536'),
        (':37:17074', '1b2028a922aa4008415ec644c359153a988f2aecfb57777923e8bb294209746e'),
    )),
}

def uid(a):
    import hashlib,json
    h=a['csv_sha256'];i=a['line']
    lib,pins=PROFILES[h]
    lines=(26,27,28,29,35) if lib==COMPLEX else range(26,26+len(pins))
    require(type(i)==int and i in lines,'原表行超出范围')
    key,expected=pins[lines.index(i)]
    values=[h,i,a['row_sha256'],a['template'],a['subtype'],a['native_sha256'],a['nx_builder'],
            a['tool'],a['process_type'],a['parameter_source']]
    actual=hashlib.sha256(json.dumps(values,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    require(actual==expected and a.get('unique_tool') and a.get('nx_subtype'),'外形原工序、刀具或参数变化')
    return lib+key

def eligible(q,r):
    src=r.get('source') or {}
    profile=PROFILES.get(src.get('sha256'))
    if not profile:return False
    lib,pins=profile
    stages=r.get('stages') or []
    if not (r.get('kind')=='exterior' and r.get('feature_id')=='EXTERIOR' and
            src.get('line')==26 and q['tool_library']['sha256']==lib and
            r.get('state')=='csv' and r.get('level')=='P1' and len(stages)==len(pins)):return False
    try:
        return all(a.get('csv_sha256')==src['sha256'] and a.get('line')==(35 if lib==COMPLEX and j==4 else 26+j) and uid(a)==lib+pins[j][0]
                   for j,a in enumerate(stages))
    except (KeyError,TypeError,ValueError):return False

def feeds(b,nx):
    fb=b.FeedsBuilder
    require(fb.SpindleRpmToggle and fb.FeedCutBuilder.Unit==nx.CAM.FeedRateUnit.PerMinute,'单位、主轴设置不符')
    return dict(spindle_rpm=fb.SpindleRpmBuilder.Value,cut_feed=fb.FeedCutBuilder.Value)

def set_feeds(b,nx,a,writes):
    fb=b.FeedsBuilder
    for k,field in [('spindle_rpm',fb.SpindleRpmBuilder),('cut_feed',fb.FeedCutBuilder)]:
        v=float(a['parameter_source'][k])
        if v==-1:continue
        require(v>0.,'无效的原表主轴或进给值')
        if k=='spindle_rpm':fb.SpindleRpmToggle=1
        else:field.Unit=nx.CAM.FeedRateUnit.PerMinute
        field.Value=writes[k]=v

def confirm_feeds(ev):
    a=ev['source']
    for k in ('spindle_rpm','cut_feed'):
        v=float(a['parameter_source'][k])
        if v==-1:
            require(k not in ev['writes'],'不得覆盖默认值')
            v=ev['prior'][k]
        else:require(ev['writes'].get(k)==v,'原工序参数未写入')
        require(v>0 and abs(ev['actual'][k]-v)<1.e-6,'主轴或进给回读不符')

def edges(analysis,width=.2):
    faces=analysis['faces'];lo=analysis['bounds'][:3];hi=analysis['bounds'][3:]
    require(analysis['units']=='mm' and len(faces)==len({f['tag'] for f in faces})==10
        and all(f['uf_type']==22 and len(set(f['edge_tags']))==len(f['edge_tags'])==4 for f in faces)
        and all(math.isfinite(b-a) and b-a>2*width for a,b in zip(lo,hi,strict=True)),
        '仅适用四条上棱均已建模 0.2 mm × 45° 倒角的矩形件')
    index=Counter(e for f in faces for e in f['edge_tags'])
    require(len(index)==20 and set(index.values())=={2},'倒角邻接不是封闭实体')
    def match(n,bounds):
        options=[f for f in faces if math.dist(n,f['normal'])<1.e-6 and math.dist(f['bounds'],bounds)<1.e-6]
        require(len(options)==1,'倒角角度、宽度或外形尺寸不符')
        return options[0]
    foot=match([0,0,-1],lo+hi[:2]+[lo[2]])
    top=match([0,0,1],[lo[0]+width,lo[1]+width,hi[2],hi[0]-width,hi[1]-width,hi[2]])
    walls=[];slopes=[]
    def shares(a,b):return len(set(a['edge_tags']) & set(b['edge_tags']))==1
    for i in (0,1):
        for sign in (-1,1):
            normal=[0.,0.,0.];normal[i]=float(sign)
            bounds=lo+hi
            bounds[i]=bounds[i+3]=lo[i] if sign<0 else hi[i]
            bounds[5]-=width
            wall=match(normal,bounds)
            bounds[2]=hi[2]-width;bounds[5]=hi[2]
            bounds[i+(3 if sign<0 else 0)]-=sign*width
            normal[i]=sign*math.sqrt(.5);normal[2]=math.sqrt(.5)
            bevel=match(normal,bounds)
            require(shares(wall,foot) and shares(wall,bevel) and shares(bevel,top),'倒角上下边不连续')
            walls.append(wall);slopes.append(bevel)
    for family in (walls,slopes):
        for i,f in enumerate(family):
            require(all(shares(f,g)==(i//2!=j//2) for j,g in enumerate(family) if j!=i),'四边未连续相交')
    return dict(top=top['tag'],floor=foot['tag'],walls=[f['tag']for f in walls],slopes=[f['tag']for f in slopes])

def checked(plan,bound,r):
    import WorkbenchCsvTools as ct
    import hashlib
    require(eligible(bound,r),'需要完整原表及对应刀库')
    ref=bound['shape'];h=r['source']['sha256']
    require(ref['sha256']==h and r['source']['path']==ref['path'] and
            hashlib.sha256(Path(ref['path']).read_bytes()).hexdigest()==h,'倒角原表变更')
    cfg=plan['config'];setup=cfg['setup_binding']
    require(setup['mcs_origin']==cfg['mcs_origin']==[0.,0.,0.] and
        cfg['stock_top']==cfg['stock_bottom']==0. and cfg['stock_side']==(0. if h==EDGE else 1.) and
        setup['body']['tag']==plan['analysis']['body_tag'] and setup['body']['bounds']==plan['analysis']['bounds'],
        '需 +Z、原点基准、顶底无余量、四周各 1 mm（仅反面倒角时四周 0）')
    import WorkbenchCsvNotch as notch
    import WorkbenchCsvSlope as slope
    d=r['dimensions']
    import WorkbenchCsvIpw as ipw
    if h==ipw.HASH:
        model=ipw.model(plan,bound,r)
        require(set(d['base_wall_tags'])==set(model['walls']) and d['base_face_tag']==model['floor'],'外壁与底面不符')
    elif h==notch.HASH:
        model=notch.model(plan['analysis'])
        require(d.get('seed_face_tags')==[model['top']],'缺口上平面变化')
    else:
        if h in slope.COLORS:
            model=slope.model(plan,bound)
            joined=slope.join(plan,bound)
            require(d['surface_face_tags']==[model['surface']] and
                [(q['line'],q['row_sha256']) for q in joined['rows']]==[(q['line'],q['row_sha256']) for q in r['stages']],
                '曲面原表或加工区域不符')
        else:model=edges(plan['analysis'])
        require(d.get('seed_face_tags')==[model['top']] and set(d['base_wall_tags'])==set(model['walls']) and
                d['base_face_tag']==model['floor'],'上平面或四周侧壁不符')
    library=ct.Library(bound['tool_library'])
    for a in r['stages']:
        t=library.read(a['tool'])
        edge=a['process_type']=='603'
        ok=t.get('chamfer',{}).get('ok') if edge else t.get('sourcekind')=='flat'
        reach=1.5 if edge else plan['analysis']['size'][2]+max(0.,-float(a['parameter_source']['bottom_offset']))
        if a['process_type']=='605':ok=slope.tool(a,t) if h!=ipw.HASH or a['line']==32 else t.get('sourcekind')=='ball'
        require(t['selected_id']==uid(a) and ok and not t['reasons'] and t['dimensions_mm']['FL']>=reach,
                '原刀具身份、刀尖参数或有效刃长未通过')
    model['target']=model['slopes'] if h==EDGE else model['walls']+model['slopes']
    if 'surfaces'in model:model['target']+=model['pocket']+model['surfaces']
    elif 'surface'in model:model['target'].append(model['surface'])
    return model

def assembly_plan(tool):
    import WorkbenchHolders as hh,xc_tool_assembly as assembly
    holder=next(q for q in hh.combinations()if q['label']=='BT40-28-L73')
    return assembly.prepare_assembly(tool_dimensions_mm=tool['dimensions_mm'],directory=str(hh.SOURCE),
                stickout_mm=30.,holder_offset_mm=0.,**holder['selection'])

def attach(ctx,nx,row,a):
    import WorkbenchCsvTools as ct,xc_assembly_binding as bind,complex_cam as cc
    p=ctx['part'];setup=ctx['setup']
    key=uid(a)
    require(nx.Session.GetSession().IsBatch and a['process_type']=='603' and row['selected_id']==key and key not in ctx['tools'],'倒角刀绑定异常')
    tool,num=ct.create_tool(p,nx,row,'SRC')
    ap=assembly_plan(row)
    rec=bind.apply(p,setup,tool,row,ap,cc)
    ct.confirm(p,nx,tool,row,num)
    params=dict(TlDiameterBuilder=6.,TlHeightBuilder=75.,TlFluteLnBuilder=3.,TlCor1RadBuilder=0.,
                TlNumberBuilder=num,TlAdjRegBuilder=num)
    with cc._core._builder(setup.CAMGroupCollection.CreateMillToolBuilder(tool))as b:
        for k,v in params.items():
            require(abs(getattr(b,k).Value-v)<1.e-6,'倒角刀参数不符 '+k)
    ctx['tools'][key]=tool
    ctx['tool_readback'].append(dict(source_id=key,name=tool.Name,assembly=rec,parameters=params))

def preform(p,nx,bounds):
    require(not any(b.Name==NAME for b in p.Bodies),'倒角前参考体名称冲突')
    block=p.Features.CreateBlockFeatureBuilder(nx.Features.Feature.Null)
    try:
        block.Type=nx.Features.BlockFeatureBuilder.Types.OriginAndEdgeLengths
        block.SetOriginAndLengths(nx.Point3d(*bounds[:3]),*[str(bounds[i+3]-bounds[i])for i in range(3)])
        block.SetOrientation(nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
        block.SetBooleanOperationAndTarget(nx.Features.Feature.BooleanType.Create,nx.Body.Null)
        feature=block.CommitFeature()
        feature.SetName(NAME)
        body,=feature.GetBodies()
        body.SetName(NAME)
    finally:block.Destroy()
    body.Blank()
    return body

def read(b,body,prior,fixture,nx,bounds):
    import complex_cam as cc
    def tags(k):
        return set(cc._core._tags(b.GetCustomizableItemBuilder(GEOM+k)))
    require(body.Tag not in (fixture.Tag,prior.Tag) and fixture.Tag!=prior.Tag and prior.Name==NAME and
        prior.IsBlanked and (len(prior.GetFaces()),len(body.GetFaces()))in ((6,10),(6,11),(9,16),(6,22)) and
        math.dist(nx.UF.UFSession.GetUFSession().ModlGeneral.AskBoundingBox(prior.Tag),bounds)<.000001,
        '参考体与成品不可混用')
    require(tags('Part')=={body.Tag,prior.Tag} and tags('Check')=={fixture.Tag} and
        tags('Cut Area')=={prior.Tag},'倒角几何或夹具引用不符')
    v={k:b.GetCustomizableItemBuilder(k).Value for k in
        ('Chamfer Size','Chamfer Z-Offset','Check Tool and Holder','Part Stock','Check Stock')}
    require(v=={'Chamfer Size':.2,'Chamfer Z-Offset':1.5,'Check Tool and Holder':1,'Part Stock':0.,'Check Stock':0.},
        '原生倒角量或检查范围变化')
    v.update(feeds(b,nx))
    return v

def make(ctx,nx,item,a,ev):
    import complex_cam as cc,WorkbenchCsvMilling as mill
    setup=ctx['setup'];p=ctx['part'];oc=setup.CAMOperationCollection;tool=ctx['tools'][ev['tool']]
    require(nx.Session.GetSession().IsBatch and a['process_type']=='603' and ev['tool']==uid(a),'倒角批处理范围不符')
    prior=preform(p,nx,ctx['bounds'])
    if 'center'in ctx['exterior_specs'][0]:
        import WorkbenchCsvNotch as notch
        notch.cut_blank(p,nx,prior,ctx['exterior_specs'][0],ctx['bounds'])
    fixture,=ctx['fixtures']
    op=oc.Create(ctx['program'],ctx['method'],tool,ctx['wp'],a['template'],a['subtype'],
        nx.CAM.OperationCollection.UseDefaultName.FalseValue,ev['name'])
    setup.SetTemplateStatus([op],False,False)
    for k,v in [('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
                ('TEMPLATE',a['native_sha256']),('FEATURE',item['feature_id']),('TOOL',ev['tool'])]:
        op.SetUserAttribute('XC_CSV_'+k,-1,v,nx.Update.Option.Now)
    with cc._core._builder(oc.CreateBuilder(op)) as b:
        require(type(b).__name__==a['nx_builder'],'非原生边倒角工序')
        ev.update(prior=feeds(b,nx),writes={})
        set_feeds(b,nx,a,ev['writes'])
        mill.inherit_registers(b)
        for k,component in [('Part',prior),('Check',fixture),('Cut Area',prior)]:
            g=b.GetCustomizableItemBuilder(GEOM+k)
            gs=g.CreateGeometrySet();gs.Selection.Add([component]);g.GeometryList.Append(gs)
        cc._core._commit(b)
    with cc._core._builder(oc.CreateBuilder(op)) as b:
        mill.check_registers(b,tool,nx)
        ev['actual']=read(b,ctx['body'],prior,fixture,nx,ctx['bounds'])
    confirm_feeds(ev)
    ev.update(builder=a['nx_builder'],geom_tags=ctx['exterior_specs'][0]['slopes'])
    return op

def generate(ctx,nx,op,ev):
    import WorkbenchGouge as gx,WorkbenchMaterial as mat
    require(uid(ev['source'])==ev['tool'] and ev['builder']=='EdgeChamferBuilder','无倒角几何')
    import WorkbenchP4 as p4
    setup=ctx['setup'];p4.calculate(ctx,op)
    require(mat.valid_path(op),'未生成有效边倒角')
    check=gx.check(setup,op,nx,holder=True,user_stock=False,stock=0.)
    ev.update(length=op.GetToolpathCuttingLength(),gouge=check)

def verify(b,tool,nx,plan,ev,fixture,body):
    import complex_cam as cc,WorkbenchCsvTools as ct,xc_assembly_binding as bind
    p=nx.Session.GetSession().Parts.Work
    r,=[r for r in plan['process_lookup']['items'] if r['kind']=='exterior']
    bound=plan['workbench_binding']['resources']
    model=checked(plan,bound,r)
    key=uid(ev['source'])
    confirm_feeds(ev)
    row=ct.Library(bound['tool_library']).read(ev['source']['tool'])
    require(key==ev['tool']==row['selected_id'] and ev['source'] in r['stages'] and
            ev['geom_tags']==model['slopes'],'倒角记录不符')
    ct.confirm(p,nx,tool,row,nx.UF.UFSession.GetUFSession().Param.AskIntValue(tool.Tag,1038))
    back=bind.readback(p.CAMSetup,tool,dict(auto_tool=row,tool_assembly=assembly_plan(row)),cc)
    require(back['native_verified'] and back['builder_readback_matches'],'倒角刀柄重开不符')
    prior,=[q for q in p.Bodies if q.IsSolidBody and q.Name==NAME]
    if 'center'in model:
        import WorkbenchCsvNotch as notch
        notch.check_blank(prior,nx,model,plan['analysis']['bounds'])
    return read(b,body,prior,fixture,nx,plan['analysis']['bounds'])==ev['actual']

def profile_stock(plan,record,folder):
    """Measure both sides of each axis on the actual reopened NX IPW, including the narrow bottom land."""
    import hashlib,json
    from WorkbenchCsvExterior import spans
    r,=plan['process_lookup']['items']
    checked(plan,plan['workbench_binding']['resources'],r)
    steps=record['csv_frame']['steps']
    require(not record['rows'] and [e['name']for e in steps]==record['operations'] and
        all(e['retained'] and e['source']==a for e,a in zip(steps,r['stages'],strict=True)),
        '外形回执不完整')
    folder=Path(folder);root=folder/'review'/'sampling'/'uniform_after'
    raw=(root/'final_ipw.json').read_bytes()
    scan=json.loads((root/'comparison.json').read_bytes())
    require(hashlib.sha256(raw).hexdigest()==scan['mesh_sha256'] and scan['face_count']==10 and
            scan['boundary_or_nonmanifold_edges']==0,'外形复查网格变化或不封闭')
    mesh=json.loads(raw)
    require(mesh['units']=='mm' and mesh['source']=='NX_native_toolpath_IPW','网格来源不符')
    x0,y0,z0,x1,y1,z1=plan['analysis']['bounds']
    tri=mesh['triangles']
    ratios=(.21,.493,.753)
    xs=[x0+t*(x1-x0) for t in ratios]
    ys=[y0+t*(y1-y0) for t in ratios]
    require(min(x1-x0,y1-y0,z1-z0)>2.,'工件过小，截面未验证')
    levels=[.05,.15,.25,.35,.55,.95,(z1-z0)*.5]+[z1-z0-d for d in (.35,.201,.15,.1,.05,.01)]
    def section(h):
        inset=max(0.,h-(z1-z0-.2))
        delta=[]
        for axis,values,lower,upper in ((0,ys,x0,x1),(1,xs,y0,y1)):
            for u in values:
                a,b=spans(tri,axis,u,z0+h)
                delta.extend([lower+inset-a,b-upper+inset])
        return delta
    def mm(x):return '%.4f'%(0. if abs(x)<.00005 else x)
    def summary(values):
        lo,hi=mm(min(values)),mm(max(values))
        return (lo if lo==hi else lo+' 至 '+hi)+' mm'
    sections=[section(h)for h in levels]
    top=[spans(tri,2,x,y)[1]-z1 for x in xs for y in ys]
    detail=['NX 原生 IPW，距底高度及 X− X+（3 组）、Y− Y+（3 组）与目标的带符号距离，单位 mm。',
        '正值有留料，负值需复核缺料。每边测线位置为全长的 21%、49.3%、75.3%。',scan['mesh_sha256']]
    detail+=['顶面  '+', '.join(map(mm,top))]
    detail+=[mm(h)+'  '+', '.join(map(mm,row)) for h,row in zip(levels,sections,strict=True)]
    (folder/'review'/'exterior_stock.txt').write_text('\n'.join(detail)+'\n','utf8')
    return ('重开后 IPW 截面偏差，正值为留料，负值需核对缺料。'
            '距底 0.05 至 0.15 mm 的侧面 %s，其他侧面 %s，上棱倒角 %s，顶面 %s。'
            '共 13 层横截面及 9 条顶面测线，未作整件尺寸放行。'%(
            summary(sections[0]+sections[1]),summary(sum(sections[2:9],[])),summary(sum(sections[9:],[])),summary(top)))
