"""P4 native template binding for XC. Use the installed XC CAM builders and selected library record IDs."""
import WorkbenchMeasure as measure
import copy, hashlib, json, math, traceback, time
from pathlib import Path

def mills(ref):
    import xc_auto_tools as tools
    raw=Path(ref['path']).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=ref['sha256']:raise ValueError('刀库内容已变化')
    parsed=tools.presets.parse_bytes(raw,ref['path'])
    result=[]
    for record in parsed['records']:
        if record['integers_a'][0]['value'] not in (101,102) and not tools._native_ball(record):continue
        # In the demo catalog a plunge cutter also reports type 101.
        # For shared P4 side cuts only use explicitly classified end mills.
        if ((ref['sha256']=='17a86fd4b0b3d41776cb42d11243fa521827ac19bb1f367bd8d2347e3390eca4'
                or Path(ref['path']).stem=='模圣零件自动编程示范刀库')
                and record['integers_a'][0]['value']==101
                and record['category_text']['value'] not in ('常用铣刀','2铣刀')):continue
        t=tools._record(record,parsed,raw,ref['path'],None,native_types=True)
        if t['reasons']:continue
        if t['sourcekind']=='flat' and tools.side_mill_issue(
                t['name'],t['dimensions_mm']['D'],record['category_text']['value']):continue
        result.append({**{k:t[k] for k in ('name','source','sha256','dimensions_mm','sourcekind')},'selected_id':t['id']})
    return result

# The separate XC stock pass is independent of each source CSV row's named tool.
# FBSJ v6 has a single D12 with a verified record; do not borrow any v9 tool.
FBSJ6='8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f'

def stock_tool(ref,height):
    if not math.isfinite(height) or height<=0:raise ValueError('毛坯开粗高度无效')
    pin=ref['sha256']==FBSJ6
    name='D12' if pin else 'D12-粗'
    candidates=[t for t in mills(ref) if t['name']==name]
    if len(candidates)!=1:return None
    t=candidates[0]
    if t['sha256']!=ref['sha256'] or not t['selected_id'].startswith(ref['sha256']+':'):
        raise ValueError('开粗刀来源与所选刀库不符')
    q=t['dimensions_mm']
    if pin and t['selected_id']!=FBSJ6+':23:10624':return None
    if (t['sourcekind']!='flat' or not all(math.isfinite(q[k])for k in ('D','R','L','FL'))
            or abs(q['D']-12.)>1.e-6 or abs(q['R'])>1.e-6 or not height<=q['FL']<=q['L']):
        return None
    return t

def size(tags,faces):
    bounds=[faces[t]['bounds'] for t in tags]
    return [max(b[i+3] for b in bounds)-min(b[i] for b in bounds) for i in range(3)]

def choices(it,faces,tools):
    d=it['dimensions'];kind=it['kind']
    span=size(it['face_tags'],faces)
    height=max(d.get('boss_height_mm',0.),d.get('depth_mm',0.),d.get('profile_span_z_mm',0.))
    height=height or min(span[2],50.)
    cap=min((x for x in span[:2] if x>1.e-4),default=12.)
    if 'opening_mm' in d:cap=min(cap,d['opening_mm'])
    if d.get('width_mm'):cap=min(cap,d['width_mm'])
    if d.get('inner_radius_mm'):cap=min(cap,2*d['inner_radius_mm'])
    if d.get('diameter_mm'):cap=min(cap,d['diameter_mm'])
    if d.get('entry_diameter_mm'):cap=min(cap,d['entry_diameter_mm'])
    if d.get('exit_diameter_mm',0)>0:cap=min(cap,d['exit_diameter_mm'])
    if d.get('radius_mm'):cap=min(cap,2*d['radius_mm'])
    if d.get('bottom_radius_mm'):cap=min(cap,2*d['bottom_radius_mm'])
    if 'outer_diameter_mm' in d and 'inner_diameter_mm' in d:cap=min(cap,(d['outer_diameter_mm']-d['inner_diameter_mm'])/2)
    if kind in ('t_slot','dovetail_slot'):
        boxes=[faces[k]['bounds']for k in it['face_tags']]
        top=max(b[5] for b in boxes)
        walls=[b for b in boxes if b[5]>top-.001 and b[2]<top-.001]
        if len(walls)==2:
            neck=max(max(b[i]for b in walls)-min(b[i+3]for b in walls)for i in (0,1))
            if neck>.001:cap=min(cap,neck)
    if kind in ('annular_groove','internal_radial_groove'):cap=d['width_mm']
    if kind in ('round_boss','circular_boss_top'):cap=max(8.,min(cap,20.))
    if kind in ('stepped_through_bore','stepped_blind_bore','reverse_stepped_bore'):
        height=max(s['depth'] for s in d['axial_segments']) if kind=='reverse_stepped_bore' else d['depth_mm']
    ball=it['tool_class']=='球刀' or kind in ('right_angle_v_slot','v_slot','inverted_dovetail_slot','countersunk_through_bore')
    family='ball' if ball else 'flat'
    limit=min(cap*.82,6. if ball else 12.)
    candidates=[t for t in tools if t['sourcekind']==family and t['dimensions_mm']['D']<=limit+.00001
                and t['dimensions_mm']['FL']>=height-.00001 and t['dimensions_mm']['L']>height]
    candidates.sort(key=lambda t:(-t['dimensions_mm']['D'],'精' not in t['name'],t['selected_id']))
    unique={}
    for item in candidates:unique.setdefault(item['dimensions_mm']['D'],item)
    return list(unique.values())

def special(kind):
    # NX metric library NXT0221_002 and two simulation-only dimensional envelopes.
    family,name,d,shank,fl,length,stick,teeth={
        'internal_radial_groove':('slot','NXT0221_002',34.7,14.3,3.,99.75,69.,6),
        't_slot':('slot','TEST_TS20',20.,6.,3.,60.,35.,3),
        'deep_entry':('long','TEST_L24',24.,24.,85.,120.,90.,4)
    }[kind]
    return dict(name=name,source='NX metric tool_database.dat' if name.startswith('NXT') else 'simulation geometry only',
            selected_id='virtual:'+name,dimensions_mm=dict(D=d,FL=fl,L=length,R=0.),sourcekind=family,
            shank=shank,teeth=teeth,stickout=stick,inventory='VIRTUAL_TEST',
            builder='CreateTToolBuilder' if family=='slot' else 'CreateMillToolBuilder')

def create_special(ctx,nx,t,number,plan):
    import complex_cam as cc,xc_assembly_binding as assembly
    setup=ctx['setup'];g=setup.CAMGroupCollection;name='P4_'+t['name']
    slot=t['sourcekind']=='slot'
    dovetail=t['sourcekind']=='dovetail'
    tool=g.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),'mill_contour','T_CUTTER' if slot else 'DOVETAIL_MILL' if dovetail and not t.get('negative_taper') else 'MILL',
                      nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([tool],False,False)
    d=t['dimensions_mm']
    fields=dict(TlDiameterBuilder=d['D'],TlHeightBuilder=d['L'],TlFluteLnBuilder=d['FL'],
                TlShankDiaBuilder=t['shank'],TlNumFlutesBuilder=t['teeth'],TlNumberBuilder=number,TlAdjRegBuilder=number)
    if slot:fields.update(TlLowCorRadBuilder=0.,TlUpCorRadBuilder=0.)
    else:fields['TlCor1RadBuilder']=float(d.get('R',0.))
    if dovetail:fields['TlTaperAngBuilder']=t['taper']
    factory=getattr(g,t['builder'])
    with cc._core._builder(factory(tool))as b:
        for k,v in fields.items():cc._core._value(b,k,v)
        cc._core._commit(b)
    with cc._core._builder(factory(tool))as b:
        for k,v in fields.items():
            if abs(float(getattr(b,k).Value)-v)>1.e-5:raise ValueError('cutter mismatch '+k)
    rb=assembly.apply(ctx['part'],setup,tool,t,plan,cc)
    tool.SetUserAttribute('XC_TEST_TOOL',-1,t['source'],nx.Update.Option.Now)
    ctx['tool_readback'].append(dict(name=name,source_id=t['selected_id'],parameters=fields,assembly=rb,inventory='virtual'))
    cc._finish_new_tool_registers(tool,number,nx.UF.UFSession.GetUFSession())
    ctx['tools'][t['selected_id']]=tool

def build(r):
    fs={f['tag']:f for f in r['analysis']['faces']}
    tools=mills(r['process_lookup']['tool_library'])
    import WorkbenchIslands
    WorkbenchIslands.validate(r)
    result=[]
    import WorkbenchAccess as access
    resolved,_=access.resolve(r,r['process_lookup']['tool_library'],r['process_lookup'].get('context'))
    for it in r['process_lookup']['items']:
        if it['level']!='P4':continue
        d=it['dimensions']
        if it['kind'] in access.TYPES:
            proof=resolved.get(it['feature_id'])
            if (not proof or it['thread_data'] or [t['name'] for t,h in proof['tools'].values()]!=it['tool_candidates']
                or it.get('indexing')!=access.binding(proof)
                or [t.get('subtype') for t in it['stages']]!=access.CHAIN):
                raise ValueError('定轴方向、刀具或装夹条件改变，请重新分析')
            candidates=[t for t,h in proof['tools'].values()]
        else:candidates=choices(it,fs,tools)
        # Leave room for the quarter-turn approach when the cutter would span
        # about half of a single bore. Keep original candidates if none reach.
        bore=d.get('diameter_mm',0.)
        if candidates and it['kind'] in ('through_bore','blind_bore') and candidates[0]['sourcekind']=='flat':
            diameter=candidates[0]['dimensions_mm']['D']
            if 1.89*diameter < bore < 2.45*diameter:
                candidates=[t for t in candidates if t['dimensions_mm']['D']<=.4*bore] or candidates
        if not candidates and it['kind'] in ('inclined_through_bore','radial_through_bore'):candidates=extended_drill(d)
        if len(candidates)>2:
            span_need=max(d.get('depth_mm',0.),size(it['face_tags'],fs)[2])
            wanted=max(span_need/(16. if it['kind']=='side_through_notch' else 12.),
                       2. if candidates[0]['sourcekind']=='ball' or it['kind'] in ('through_slot','side_through_notch') else 3.)
            if it['kind']=='multi_island_floor':
                # Simulation ranking for an exact 90-degree inside corner. A round mill
                # still leaves a fillet. Never treat this test as dimensional approval.
                wanted=max(1.,span_need/6.)
            pick=next((v for v in reversed(candidates[1:]) if v['dimensions_mm']['D']>=wanted-.001),candidates[1])
            candidates=[candidates[0],pick]+[v for v in candidates[1:] if v!=pick]
        row=dict(feature_id=it['feature_id'],kind=it['kind'],label=it['label'],face_tags=it['face_tags'],
                 rule=it['source']['rule'],stages=it['stages'],dimensions=d,setup=it['setup'],
                 axis=d.get('access_axis',[0.,0.,1.]),thread=it['thread_data'],limits=it['limits'],
                 tools=candidates[:5],status='PLANNED' if candidates else 'NO_TOOL')
        if row['kind'] in access.TYPES:row.update(axis=proof['axis'])
        if row['kind']=='countersunk_through_bore':
            row['cone_tools']=candidates[:1]
            row['tools']=choices(dict(it,tool_class='平刀',kind='through_bore'),fs,tools)[:2]
            row['status']='PLANNED' if row['tools'] else 'NO_TOOL'
        if row['kind']=='internal_radial_groove':
            row.update(tools=[special('internal_radial_groove')],status='PLANNED')
        if row['kind']=='t_slot':row['undercut_tool']=special('t_slot')
        if row['kind']=='dovetail_slot':
            boxes=[fs[tag]['bounds']for tag in row['face_tags']]
            sides=[b for b in boxes if b[5]-b[2]>.001]
            if len(sides)==2:
                width=min(size(row['face_tags'],fs)[:2])
                wall=min(sides[0][i+3]-sides[0][i]for i in range(2))
                height=sides[0][5]-sides[0][2]
                if 0<wall<height and 20.1<width<29 and width-2*wall>7. and height<16:
                    row['undercut_tool']=dict(special('t_slot'),name='SIM_DOVE',sourcekind='dovetail',
                        taper=90.-math.degrees(math.atan2(wall,height)),selected_id='virtual:TEST_DOVE',shank=6.,
                        builder='CreateMillToolBuilder',dimensions_mm=dict(D=20.,R=0.,FL=height,L=60.))
        result.append(row)
    for row in result:
        if row['kind']!='reverse_stepped_bore':continue
        seg=row['dimensions']['axial_segments']
        if len(seg)==3 and abs(seg[0]['diameter']-seg[-1]['diameter'])<.001 and seg[1]['diameter']>seg[0]['diameter'] and any(
            q['kind']=='internal_radial_groove' and seg[1]['face_tag']in q['face_tags'] for q in result):
            row['shared_groove']=seg[1]['face_tag']
            if seg[0]['diameter']>24. and 50.<row['dimensions']['depth_mm']<84.:
                row['tools']=[special('deep_entry')]
                row['status']='PLANNED'
    return result

def extended_drill(d):
    info={6:(8698600,110.,160.,15),8:(8717800,344.,394.,40)}
    if d.get('diameter_mm') not in info:return []
    dia=d['diameter_mm']
    edp,fl,total,length=info[dia]
    if dia*length<d['depth_mm']+dia:return []
    return [dict(name='OSG_'+str(edp),source='https://osgtool.com/%s/'%edp,selected_id='vendor:'+str(edp),
                 dimensions_mm=dict(D=dia,FL=fl,L=total,R=0.),sourcekind='drill',family='drill',
                 point_angle=140.,coolant_through=True,inventory='VIRTUAL_VENDOR',builder='CreateDrillStdToolBuilder')]

def library_drill(t):
    if t['selected_id'].startswith('virtual:') or not t.get('sha256'):return False
    import xc_hole_tools as holes
    source=[v for v in holes.catalog(t['source'])['tools'] if v['selected_id']==t['selected_id']]
    if (len(source)!=1 or source[0]['family']!='drill' or source[0]['reasons'] or
        any(source[0][k]!=t[k] for k in ('name','sha256','dimensions_mm','codes','fields')) or
        t['point_angle']!=source[0]['fields']['230']['value']):
        raise ValueError('钻头与来源刀库记录不符，停止绑定')
    holes.check_drill_label(t['name'],t['dimensions_mm']['D'])
    return True


def create_drill(ctx,nx,t,number,plan):
    import complex_cam as cc,xc_assembly_binding as assembly
    setup=ctx['setup'];g=setup.CAMGroupCollection;name='P4_'+t['name']
    tool=g.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),'hole_making','STD_DRILL',
                      nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([tool],False,False)
    d=t['dimensions_mm']
    fields=dict(TlDiameterBuilder=d['D'],TlHeightBuilder=d['L'],TlFluteLnBuilder=d['FL'],
                TlShankDiaBuilder=d['D'],TlNumFlutesBuilder=t.get('fields',{}).get('2B8',{}).get('value',2),TlPointAngBuilder=t['point_angle'],
                TlNumberBuilder=number,TlAdjRegBuilder=number)
    with cc._core._builder(g.CreateDrillStdToolBuilder(tool)) as b:
        for k,v in fields.items():cc._core._value(b,k,v)
        cc._core._commit(b)
    with cc._core._builder(g.CreateDrillStdToolBuilder(tool)) as b:
        for k,v in fields.items():
            if abs(float(getattr(b,k).Value)-v)>1.e-5:raise ValueError('drill mismatch '+k)
    rb=assembly.apply(ctx['part'],setup,tool,t,plan,cc)
    linked=library_drill(t)
    if linked:
        tool.SetUserAttribute('XC_TOOL_SOURCE_ID',-1,t['selected_id'],nx.Update.Option.Now)
        if tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)!=t['selected_id']:
            raise ValueError('刀库来源写入失败')
    else:
        tool.SetUserAttribute('XC_TEST_VENDOR',-1,t['source'],nx.Update.Option.Now)
    ctx['tool_readback'].append(dict(name=name,source_id=t['selected_id'],parameters=fields,assembly=rb,
        inventory='LIBRARY_NOT_MEASURED' if linked else 'virtual'))
    cc._finish_new_tool_registers(tool,number,nx.UF.UFSession.GetUFSession())
    ctx['tools'][t['selected_id']]=tool

def axes(z):
    a=[1.,0.,0.] if abs(z[0])<.85 else [0.,1.,0.]
    dot=sum(x*y for x,y in zip(a,z));u=[x-dot*y for x,y in zip(a,z)]
    length=math.sqrt(sum(x*x for x in u));u=[x/length for x in u]
    v=[z[(j+1)%3]*u[(j+2)%3]-z[(j+2)%3]*u[(j+1)%3] for j in range(3)]
    return u,v

def cylinders(ctx,row):
    d=row['dimensions']
    seg=d.get('axial_segments',[])
    if d.get('access_axis') and len(seg)<=1:
        return [dict(face_tag=d['seed_face_tags'][0],center=d['entry_center_mm'],depth=d['depth_mm'],
                     diameter=d['diameter_mm'],axis=d['access_axis'])]
    if not seg:return []
    if row['kind']=='countersunk_through_bore':
        s=seg[0]
        z=max(ctx['info'][k]['bounds'][5]for k in d['cone_face_tags'])
        return [dict(face_tag=s['face_tag'],center=ctx['info'][s['face_tag']]['point'][:2]+[z],depth=z-s['bottom_z'],
             cylinder_depth=s['depth'],diameter=s['diameter'],axis=[0.,0.,1.])]
    if row.get('shared_groove'):
        s=seg[0]
        return [dict(face_tag=s['face_tag'],center=ctx['info'][s['face_tag']]['point'][:2]+[s['top_z']],
                    depth=d['depth_mm'],diameter=s['diameter'],axis=[0.,0.,1.])]
    smallest=min(range(len(seg)),key=lambda i:seg[i]['diameter'])
    result=[]
    for j,s in enumerate(seg):
        reverse=j>smallest and row['kind']=='reverse_stepped_bore'
        xyz=ctx['info'][s['face_tag']]['point'][:2]+[s['bottom_z' if reverse else 'top_z']]
        result.append(dict(face_tag=s['face_tag'],center=xyz,depth=s['depth'],diameter=s['diameter'],
                           axis=[0.,0.,-1. if reverse else 1.]))
    return result

def bind_hole(ctx,nx,row,tool,name,seg,source_op=None):
    import complex_cam as cc,xc_hole_cycles as cycle
    part=ctx['part'];setup=ctx['setup'];c=dict(ctx['cfg']);cam=nx.CAM
    axis=[float(v) for v in seg['axis']];u,v=axes(axis)
    top=sum(axis[i]*ctx['bounds'][i+3 if axis[i]>=0 else i] for i in range(3))+max(c['stock_top'],c['stock_side'])
    origin=nx.Point3d(*[float(z) for z in seg['center']])
    plane=part.Planes.CreatePlane(nx.Point3d(*[z*(top+c['clearance']) for z in axis]),nx.Vector3d(*axis),nx.SmartObject.UpdateOption.WithinModeling)
    drill=tool['sourcekind']=='drill';sub='DRILLING' if drill else 'HOLE_MILLING'
    oc=setup.CAMOperationCollection
    op=source_op if source_op is not None else oc.Create(ctx['program'],ctx['drill_method'] if drill else ctx['method'],ctx['tools'][tool['selected_id']],ctx['wp'],
                 'hole_making',sub,cam.OperationCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([op],False,False)
    spec=dict(hole=dict(center=seg['center'],diameter=seg['diameter'],depth=seg['depth']),auto_tool=tool,
              cycle_type='Drill,Deep',cycle_max_step_mm=c['depth_per_cut'])
    face=ctx['faces'][seg['face_tag']]
    if (source_op is not None and not drill and row['kind']=='through_bore' and
            face.Tag in ctx.get('region_bores',{})):
        feature=ctx['region_bores'][face.Tag]
        if (face.GetBody().Tag!=ctx['body'].Tag or str(feature.Type)!='STEP1HOLE' or
                [f.Tag for f in feature.GetFaces()]!=[face.Tag]):
            raise ValueError('主装夹通孔特征已变化，禁止切换备用刀')
        spec['bound_bore']=feature
    if ctx.get('target_edges') and not drill and source_op is None:
        if ctx['info'][face.Tag]['uf_type']!=16 or face.GetBody().Tag!=ctx['body'].Tag:
            raise ValueError('反面铣孔需要当前实体的已核实孔壁')
        spec['bound_bore']=ctx['bound_bores'][face.Tag]
    if (ctx.get('region_schedule') and not drill and source_op is None and
            row['kind']=='inclined_through_bore' and len(row['segments'])==1):
        if int(face.OwningPart.Tag)!=int(part.Tag) or face.GetBody().Tag!=ctx['body'].Tag:
            raise ValueError('定轴孔柱面不属于当前加工实体')
        feature=ctx['indexed_features'][face.Tag]
        if str(feature.Type)!='STEP1HOLE' or [f.Tag for f in feature.GetFaces()]!=[face.Tag]:
            raise ValueError('定轴孔与原始特征不符')
        spec['indexed_cylinder']=True
    radial=None
    if ctx.get('radial_trial'):
        import WorkbenchRadialEntry as controlled
        if (source_op is not None or drill or row['kind']!='radial_through_bore' or
                row.get('thread_data') or seg.get('projected_rim') or
                seg['diameter']<=tool['dimensions_mm']['D']*1.89):
            raise ValueError('不符合独立大通孔分层铣削条件')
        feature=ctx['bound_bores'][face.Tag]
        if (face.GetBody().Tag!=ctx['body'].Tag or str(feature.Type)!='STEP1HOLE'
                or [f.Tag for f in feature.GetFaces()]!=[face.Tag]):
            raise ValueError('支架大孔的加工特征未绑定至唯一孔壁')
        spec['bound_bore']=feature
        radial=controlled.trial(c,tool['dimensions_mm']['D'],seg['diameter'],tool['dimensions_mm']['FL'])
    factory=oc.CreateHoleDrillingBuilder if drill else oc.CreateBuilder
    with cc._core._builder(factory(op)) as b:
        if drill:cycle.configure(b,spec,face,part,nx,c,plane,op,{op.Tag},cc)
        else:cc._core._configure_hole(b,spec,face,part,nx,c,plane,op,{op.Tag})
        if source_op is not None and seg.get('taper_pilot'):
            b.GetFeatureGeometry().UseModelDepth=False
        if not drill and row['kind'] in ('indexed_port','back_blind_bore'):
            # NX retains a percentage on some cylinder templates. Bind an
            # explicit radial distance before switching the pilot/seat mode.
            step=b.RadialStepover
            step.StepoverType=cam.StepoverBuilder.StepoverTypes.Constant
            cutter=tool['dimensions_mm']['D']
            distance=min(c['stepover'],cutter*.3)
            if row['kind']=='indexed_port' and cutter<seg['diameter']<=1.89*cutter:
                # A helical shoulder has a single full-size orbit. A smaller
                # step splits the native path into concentric helices.
                distance=(seg['diameter']-cutter)/2
                if distance>min(c['stepover'],cutter*.5)+1.e-7:
                    raise ValueError('单轨台肩超出径向步距上限 '+name)
            cc._core._length_value(step,'DistanceBuilder',distance,cam,True)
        if not drill and name.startswith('REST_FLAT_'):
            b.DepthPerRevolution=cam.CylinderMillingBuilder.DepthPerRevolutionTypes.RampAngle
            cc._core._value(b,'RampAngle',1.)
        if not drill and seg.get('projected_rim'):
            b.CutPattern=cam.CylinderMillingBuilder.CutPatternTypes.Circular
        elif not drill and seg['diameter']>tool['dimensions_mm']['D']*1.89:
            b.CutPattern=cam.CylinderMillingBuilder.CutPatternTypes.HelicalAndSpiral
            b.DiameterForHelix=cam.CylinderMillingBuilder.DiameterForHelixTypes.Diameter
            b.HelixDiameter.Intent=cam.ParamValueIntent.PartUnits
            cc._core._value(b,'HelixDiameter',tool['dimensions_mm']['D']*1.65)
            if radial:controlled.apply(b,nx,cc._core,radial)
        fg=b.GetFeatureGeometry()
        feature=fg.GeometryList.GetContents()[0].GetFeature()
        feature.SetCoordinateSystem(origin,nx.Vector3d(*u),nx.Vector3d(*v))
        proof=None
        if (source_op is None and not drill and ctx.get('target_edges') and
                row['kind'] in ('indexed_port','back_blind_bore') and tool.get('sourcekind')=='flat'):
            import WorkbenchFeedDrive as drive
            proof=drive.nominal(ctx,nx,b,op,tool['selected_id'],indexed='port')
        cc._core._commit(b)
    with cc._core._builder(factory(op)) as b:
        fg=b.GetFeatureGeometry()
        fs=fg.GeometryList.GetContents()
        if len(fs)!=1:raise ValueError('hole feature count')
        feature=fs[0].GetFeature()
        area=str(feature.GetMachiningArea(face))
        if not area:raise ValueError('孔段加工区域缺失')
        if source_op is not None and seg.get('taper_pilot'):
            hs,=b.Geometry.HoleBossGeom.HoleList.GetContents()
            hs.Diameter=seg['diameter']
            hs.Depth=seg['depth']
            cc._core._commit(b)
        elif row['kind']=='inclined_blind_bore':
            adjust=float(b.Geometry.HoleBossGeom.HoleList.GetContents()[0].Depth)-seg['depth']
            if abs(adjust-row['dimensions']['nx_envelope_mm']+seg['depth'])>.001:
                raise ValueError('斜孔包络与 NX 不一致')
            fg.UseModelDepth=False
            b.Geometry.HoleBossGeom.HoleList.GetContents()[0].Depth=seg['depth']
            b.CuttingParameters.TopOffset.Distance=c['stock_top']+adjust
            seg['entry_adjustment']=adjust
            cc._core._commit(b)
        elif len(row['dimensions'].get('axial_segments',[]))>1:
            fg.SetMachiningArea(area)
            cc._core._commit(b)
    with cc._core._builder(factory(op)) as b:
        hs=b.Geometry.HoleBossGeom.HoleList.GetContents()[0]
        if proof is not None:
            drive.verify_nominal(b,nx,ctx['tools'][tool['selected_id']],op,proof)
        if radial:controlled.read(b,nx,radial)
        if not drill and name.startswith('REST_FLAT_') and (not abs(b.RampAngle.Value-1.)<1.e-6 or
                b.DepthPerRevolution!=cam.CylinderMillingBuilder.DepthPerRevolutionTypes.RampAngle):
            raise ValueError('平底孔螺旋切入角未生效')
        f=hs.GetMachiningFeature()
        native_faces=[a.Tag for a in f.GetFaces()]
        if face.Tag not in native_faces:raise ValueError('孔组面回读失败')
        if 'indexed_cylinder' in spec and native_faces!=[face.Tag]:
            raise ValueError('定轴孔必须只关联当前圆柱面')
        seg.update(native_depth=float(hs.Depth),native_diameter=float(hs.Diameter),area=area,cs=cc._core._cs_record(f.CoordinateSystem))
        if seg.get('taper_pilot') and abs(hs.Depth-seg['depth'])>.001:raise ValueError('pilot depth mismatch')
        if abs(hs.Diameter-seg['diameter'])>.001:raise ValueError('孔径回读不符')
        if abs(hs.Depth-seg['depth'])>.01 and abs(axis[2])>.9999 and len(row['dimensions'].get('axial_segments',[]))==1:
            raise ValueError('深度回读不符')
    op.SetUserAttribute('XC_P4_FEATURE',-1,row['feature_id'],nx.Update.Option.Now)
    op.SetUserAttribute('XC_P4_RULE',-1,row['rule'],nx.Update.Option.Now)
    return op

def context(part,nx,r,rows,prefix):
    import complex_cam as cc
    cfg=copy.deepcopy(r['config'])
    cfg['name_prefix']=prefix
    if any(q['kind'] in ('through_capsule_slot','side_through_notch') for q in rows):cfg['rough_tolerance']=.001
    ops=[dict(kind='rough',name='%s_%03d'%(prefix,i),auto_tool=t)
         for i,t in enumerate({tool['selected_id']:tool for item in rows for tool in (item['tools'][:2]+item.get('cone_tools',[])+([item['undercut_tool']] if 'undercut_tool'in item else []))}.values())]
    general=stock_tool(r['process_lookup']['tool_library'],r['analysis']['size'][2])
    if general and not any(o['auto_tool']['selected_id']==general['selected_id']for o in ops):
        ops.append(dict(kind='rough',name=prefix+'_STOCK',auto_tool=general))
    result=dict(config=cfg,analysis=r['analysis'],created=[],operations=ops,mcs=dict(origin=cfg.get('mcs_origin') or [0.,0.,0.]))
    import WorkbenchHolders as hh,xc_tool_assembly as assembly
    holder=next(x for x in hh.combinations() if x['label']=='BT40-28-L73')
    for node in ops:
        d=node['auto_tool']['dimensions_mm']
        node['tool_assembly']=assembly.prepare_assembly(tool_dimensions_mm=d,directory=str(hh.SOURCE),
                stickout_mm=node['auto_tool'].get('stickout',d['FL']+min(5.,d['L']-d['FL'])),holder_offset_mm=0.,**holder['selection'])
    external=[o for o in ops if o['auto_tool']['sourcekind'] in ('drill','slot','long','dovetail','micro')]
    result['operations']=[o for o in ops if o not in external]
    setup,body,program,method,tool,wp,old=cc._create_context(part,nx,result)
    tools=cc._create_auto_tools(part,setup,nx,cfg,result)
    ctx=dict(part=part,setup=setup,stock_tool=general,body=body,program=program,method=method,wp=wp,tools=tools,
                cfg=cfg,faces={f.Tag:f for f in body.GetFaces()},bounds=r['analysis']['bounds'],
                tool_readback=result.get('automatic_tool_readback',[]),info={f['tag']:f for f in r['analysis']['faces']})
    ctx['island_floors']=[(r['dimensions']['seed_face_tags'][0],r['dimensions']['opening_mm']) for r in rows if r['kind']=='multi_island_floor']
    ctx['drill_method']=setup.CAMGroupCollection.CreateMethod(setup.GetRoot(nx.CAM.CAMSetup.View.MachineMethod),
             'hole_making','DRILL_METHOD',nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,prefix+'_DRILL_METHOD')
    setup.SetTemplateStatus([ctx['drill_method']],False,False)
    for spec in external:
        used=cc._reserved_tool_numbers(setup,nx,nx.UF.UFSession.GetUFSession())
        creator=create_drill if spec['auto_tool']['sourcekind']=='drill' else create_special
        if spec['auto_tool'].get('catalog_code'):
            from WorkbenchCatalogCutters import create as creator
        session=nx.Session.GetSession()
        flag=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC special cutter')
        try:creator(ctx,nx,spec['auto_tool'],cc._next_tool_number(used),spec['tool_assembly'])
        except Exception as ex:
            session.UndoToMark(flag,None)
            ctx.setdefault('unavailable',{})[spec['auto_tool']['selected_id']]=str(ex)
        finally:session.DeleteUndoMark(flag,None)
    import WorkbenchStations as stations
    return stations.start(ctx,nx)

def check_indexed_links(row):
    """Check the saved NX 2412 evidence for new indexed rough and finish passes."""
    fields=row.get('ncm',{}).get('fields',{})
    expected={'Root.InitialType':0,'Root.FinalType':0,'Root.TransferWithinLevelsType':3,
              'TransferBetweenRegionsBuilder.Type':0}
    modes=[v.get('value') for v in row['native'] if v['id']==304]
    if (fields.get('Root.CollisionCheck') is not True or modes!=[1] or type(modes[0]) is not int
            or any(type(fields.get(k)) is not int or fields[k]!=v for k,v in expected.items())):
        raise ValueError('首末、层内、区域间安全平面或碰撞检查记录已变化 '+row['id'])


def _indexed_links(b,cam,rest,expected=None):
    """Keep first/last clearance, existing transfer distances and cutting data.
    Retain the clearance plane between passes and regions."""
    n=b.NonCuttingBuilder
    region=n.TransferBetweenRegionsBuilder
    limits=(n.TransferWithinLevelsSafeDistanceBuilder.Value,region.SafeDistanceBuilder.Value)
    if (not n.CollisionCheck or n.InitialType!=cam.NcmPlanarBuilder.InitialTypes.Clearance
            or n.FinalType!=cam.NcmPlanarBuilder.FinalTypes.Clearance
            or not all(math.isfinite(x) and x>0 for x in limits)):
        raise ValueError('原始首末安全平面、转移距离或碰撞检查未确认')
    # NX 2412 can persist a LowestSafeZ request as DirectPreviousPlaneBackup.
    # A between-region change also overrides the within-level selector.
    within=cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance
    between=cam.NcmTransfer.TransferTypes.Clearance
    order=cam.CutParametersCutOrderTypes.DepthFirst
    if expected is None:
        n.TransferWithinLevelsType=within
        region.Type=between
        n.CollisionCheck=True
        if rest:b.CutParameters.CutOrder=order
    elif (limits!=expected or n.TransferWithinLevelsType!=within or region.Type!=between
          or (rest and b.CutParameters.CutOrder!=order)):
        raise ValueError('定轴区域转移方式、安全距离或清根顺序回读不一致')
    return limits


def mill_template(mode):
    """NX library identifiers shared by candidate presentation and native creation."""
    return 'mill_contour',{'undercut':'ZLEVEL_UNDERCUT','rough':'CAVITY_MILL',
                           'steep_finish':'ZLEVEL_PROFILE_STEEP','shallow_finish':'AREA_MILL'}[mode]


def _read_web_pattern(b,cam,cc,uf,op,pattern,c,spec,limits,*,root=False):
    """Explicit web candidates only. Root rest cuts require a 3D IPW."""
    import WorkbenchWeb as web
    cp=b.CutParameters
    levels=b.CutLevel
    fixed=cam.StepoverBuilder.StepoverTypes.Constant
    if (b.CutPattern.CutPattern!=getattr(cam.CutPatternBuilder.Types,pattern)
            or not cp.CheckIpwCollisions or not cp.MinimizeNumberOfEngages
            or cp.CutOrder!=cam.CutParametersCutOrderTypes.DepthFirst
            or cp.FloorSameAsPartStock or cp.MinMaterialThickness.Value!=0.
            or limits!=(3.,3.) or not 0<c['tolerance']<=.001
            or cp.Tolerances.Value0!=c['tolerance'] or cp.Tolerances.Value1!=c['tolerance']
            or b.BndStepover.StepoverType!=fixed or levels.GlobalDepthPerCut.StepoverType!=fixed
            or levels.RangeType!=cam.CutLevel.RangeTypes.Automatic
            or levels.CutLevelType!=cam.CutLevel.Types.Constant or levels.TopOffCriticalDepths):
        raise ValueError('腹板走刀、转移、余量或分层回读异常')
    expected_values=web.pattern_values(pattern)
    if root:expected_values[351]=1
    for key,expected in expected_values.items():
        actual=uf.Param.AskIntValue(op.Tag,key)
        if type(actual) is not int or actual!=expected:
            raise ValueError('腹板走刀模式或保护参数回读不符 UF'+str(key))
    if uf.Param.AskDoubleValue(op.Tag,355)!=0.:
        raise ValueError('腹板最小材料厚度回读异常')
    for key in ('PartStock','WallStock','FloorStock'):
        cc._core._length_readback(cp,key,spec['stock'],cam)
    cc._core._length_readback(b.BndStepover,'DistanceBuilder',c['stepover'],cam,True)
    cc._core._length_readback(levels.GlobalDepthPerCut,'DistanceBuilder',spec['stepdown'],cam,True)
    fb=b.FeedsBuilder
    if fb.SpindleRpmToggle!=1 or fb.SpindleRpmBuilder.Value!=c['spindle_rpm']:
        raise ValueError('腹板走刀试算转速不符')
    for key,value in cc._feeds(c).items():
        current=getattr(fb,key)
        if current.Unit!=cam.FeedRateUnit.PerMinute or current.Value!=value:
            raise ValueError('腹板走刀试算进给不符 '+key)


def _entry_height(ctx,row,dia):
    if not row.get('micro_trial'):
        return min(.45,dia*.13)
    # Reserve the complete engraving depth, axial guard and an extra 10 µm
    # above the finished plane. _trace must still prove each approach.
    import WorkbenchIndexedEntry as entry
    tags=row.get('face_tags')
    if tags and tuple(row.get('axis',()))==(0,0,1):
        floors=[ctx['info'][k] for k in tags]
        depth=ctx['bounds'][5]-min(v['bounds'][2] for v in floors)
        if (0<depth<=.24 and all(v['uf_type']==22 and abs(v['bounds'][5]-v['bounds'][2])<1.e-6
                                  for v in floors)):
            return max(.36,math.ceil((depth+entry.AXIAL_MARGIN+.01)*100-1.e-8)/100)
    return .40


def bind(ctx,nx,row,tool,name,mode):
    import complex_cam as cc
    web_pattern=None
    watch=None
    if '_web_pattern' in row:
        import WorkbenchWeb as web
        web_pattern=web.pattern_binding(ctx,row,tool,name,mode)
    web_lead=None
    if '_web_lead' in row:
        import WorkbenchWeb as web
        import WorkbenchWebLead as lead
        web_lead=lead.binding(ctx,row,tool,name,mode)
    part=ctx['part'];setup=ctx['setup'];c=dict(ctx['cfg'])
    cam=nx.CAM;uf=nx.UF.UFSession.GetUFSession()
    oc=setup.CAMOperationCollection
    family,sub=mill_template(mode)
    op=oc.Create(ctx['program'],ctx['method'],ctx['tools'][tool['selected_id']],ctx['wp'],
                 family,sub,cam.OperationCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([op],False,False)
    tags=row['face_tags']
    selected=[ctx['faces'][t] for t in tags]
    axis=[float(v) for v in row['axis']]
    bounds=ctx['bounds']
    top=sum(axis[i]*bounds[i+3 if axis[i]>=0 else i] for i in range(3))+max(c['stock_top'],c['stock_side'])
    def plane(z):
        return part.Planes.CreatePlane(nx.Point3d(*(v*z for v in axis)),nx.Vector3d(*axis),nx.SmartObject.UpdateOption.WithinModeling)
    direction=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(*axis),nx.SmartObject.UpdateOption.WithinModeling)
    dia=tool['dimensions_mm']['D']
    if row.get('precision_wall'):
        c.update(tolerance=.001,depth_per_cut=.15 if tool['selected_id']=='virtual:XC_V_REST' else .035 if row.get('flanks') else .055,surface_stepover=.15,steep_angle=30.,finish_stepdown=.06)
    if ctx.get('dense_stock') and mode=='shallow_finish' and len(tags)==1 and ctx['info'][tags[0]]['uf_type']==16:
        c.update(tolerance=.001,surface_stepover=.16)
    if tool['selected_id']=='virtual:XC_END_REST':
        c.update(tolerance=.001,depth_per_cut=.8,stepover=2.5)
    if row.get('precision_wall') and all(ctx['info'][tag]['uf_type']==17 for tag in tags):
        c.update(tolerance=.001,depth_per_cut=.15 if tool['sourcekind']=='ball' else .10,finish_stepdown=.10)
    if mode=='rough' and 'rough_tolerance' in c:c['tolerance']=min(c['tolerance'],c['rough_tolerance'])
    opposed=row.get('local_links') and mode=='rough'
    bulk=opposed and name in ('SRC_FRONT','SRC_BACK','REST_LANDS','FINISH_FRONT','FINISH_BACK')
    axial_limit=(.75 if name=='REST_LANDS' else .68) if bulk else .4
    if row.get('micro_trial') and mode=='rough' and name in ('REST_MARK','REST_SHARP'):
        import WorkbenchMicroTrial as micro
        if c['stepover']!=micro.marking_step(name,tool,c['stepover']):
            raise ValueError('微刀步距超过模板上限 '+name)
    else:
        c['stepover']=min(c['stepover'],dia*(.5 if bulk else .4))
    c['surface_stepover']=min(c['surface_stepover'],dia*.2)
    spec=dict(kind=mode,stock=row.get('allowance',0.),stepdown=min(c['depth_per_cut'],dia*axial_limit),auxiliary_geometry={},
              finish_region=dict(area_containment='all',overlap_angle_degrees=2.))
    if mode=='rough' and row.get('feature_id')=='STOCK' and 'wall_allowance' in ctx:
        spec.update(stock=ctx['wall_allowance'])
    factory=oc.CreateZlevelUndercutBuilder if mode=='undercut' else cc._operation_factory(oc,mode)
    with cc._core._builder(factory(op)) as b:
        if mode=='undercut':
            b.CutParameters.AllowUndercutting=True
            b.CutLevel.RangeType=cam.CutLevel.RangeTypes.Automatic
            b.CutLevel.CutLevelType=cam.CutLevel.Types.Constant
            b.CutLevel.GlobalDepthPerCut.StepoverType=cam.StepoverBuilder.StepoverTypes.Constant
            cc._core._length_value(b.CutLevel.GlobalDepthPerCut,'DistanceBuilder',1.,cam,True)
            b.FeedsBuilder.SpindleRpmToggle=1
            cc._core._value(b.FeedsBuilder,'SpindleRpmBuilder',c['spindle_rpm'])
            for key,value in cc._feeds(c).items():
                getattr(b.FeedsBuilder,key).Unit=cam.FeedRateUnit.PerMinute
                cc._core._value(b.FeedsBuilder,key,value)
            if hasattr(b,'CutAreaGeometry'):cc._core._geometry(b,'CutAreaGeometry',selected,0.,c['tolerance'])
            else:row['undercut_scope']='whole workpiece, verify envelope separately'
        elif mode=='shallow_finish':
            cc._configure_shallow(b,spec,selected,ctx['body'],nx,c,direction,plane,[0.,0.,top+c['clearance']])
        else:
            cc._configure_contour(b,spec,selected,ctx['body'],nx,c,direction,plane(top+c['clearance']),plane(top))
        if row.get('local_links') and mode=='rough':
            b.CutParameters.MinimizeNumberOfEngages=True
            b.CutParameters.CutOrder=cam.CutParametersCutOrderTypes.DepthFirst
            if row.get('follow_ledge'):
                if not row.get('ipw_rest') or name!='FINISH_BACK':raise ValueError('仅在已开粗的反面开放台阶使用沿零件轮廓精修')
                b.CutPattern.CutPattern=cam.CutPatternBuilder.Types.FollowPart
        if row.get('ipw_rest'):
            b.CutParameters.IpwType=cam.CutParametersIpwTypes.ThreeDimension
            b.CutParameters.CheckIpwCollisions=True
            b.CutParameters.MinimizeNumberOfEngages=True
            if row.get('rest_min'):cc._core._value(b.CutParameters,'MinMaterialThickness',row['rest_min'])
        if row.get('local_links') and not row.get('micro_trial'):
            cc._core._value(b.FeedsBuilder,'FeedApproachBuilder',max(c['approach_feed'],c['cut_feed']))
        if mode=='steep_finish' and tool['sourcekind']=='slot':b.CutParameters.AllowUndercutting=True
        check=fixture(ctx,nx,axis) if mode!='undercut' else []
        if check:
            cc._core._geometry_binding(b,'CheckGeometry',check)
            b.CutParameters.CheckStock.InheritanceStatus=False;b.CutParameters.CheckStock.Value=0.
        # Give each local transfer a verified feed. NX may emit a descent
        # following one RAPID endpoint without restating its motion mode.
        transfer_rates={}
        paired=opposed and name in ('SRC_FRONT','SRC_BACK','FINISH_FRONT','FINISH_BACK')
        if paired or (opposed and name in ('REST_LANDS','REST_MARK','REST_SHARP')):
            transfer_rates={'FeedTraversalBuilder':c['retract_feed'],'FeedReturnBuilder':c['approach_feed'],
                            'FeedRapidBuilder':c['retract_feed']}
            if row.get('micro_trial'):
                # Only non-cutting transfers. FeedEngage, FeedDeparture, FeedCut,
                # FeedStepover and the cutter's contact limits are not changed.
                if 'air_transfer_mm_min' in c:
                    air=c['air_transfer_mm_min']
                    # NX also uses retract speed on the low lead-out arc.
                    transfer_rates['FeedApproachBuilder']=air
            b.FeedsBuilder.FeedRapidOutput.InheritanceStatus=False
            b.FeedsBuilder.FeedRapidOutput.Value=cam.FeedRapidOutputMode.G1
            for key,value in transfer_rates.items():
                getattr(b.FeedsBuilder,key).Unit=cam.FeedRateUnit.PerMinute
                cc._core._value(b.FeedsBuilder,key,value)
        proof=None
        if mode in ('rough','steep_finish') and tool.get('sourcekind')=='flat':
            import WorkbenchFeedDrive as drive
            proof=drive.nominal(ctx,nx,b,op,tool['selected_id'])
        elif row.get('micro_trial') and tool.get('sourcekind')=='micro':
            import WorkbenchFeedDrive as drive
            proof=drive.nominal(ctx,nx,b,op,tool['selected_id'],indexed='micro')
        cc._core._commit(b)
    if 'rest_top' in row:
        # The Automatic range ignores SetTopGeometry on these tapered walls.
        # Initialize the native level data before selecting a user-defined Z range.
        with cc._core._builder(factory(op)) as b:
            levels=b.CutLevel
            if not levels.InitializeData():raise ValueError('锥孔补加工切削层初始化失败')
            levels.RangeType=cam.CutLevel.RangeTypes.UserDefined
            levels.TopZc=row['rest_top']
            if abs(levels.TopZc-row['rest_top'])>.0001:raise ValueError('锥孔补加工切削上限未生效')
            cc._core._commit(b)
    if mode=='shallow_finish':cc._shallow_native_controls(op,uf,True)
    elif mode!='undercut':cc._contour_transfer(op,spec,uf,True)
    if mode=='rough' and ctx.get('region_schedule'):
        row=dict(row,closed_helix_deg=1.)
    if 'closed_helix_deg' in row and not opposed:
        if mode!='rough' or row['closed_helix_deg']!=1.:raise ValueError('区域螺旋角设置不符')
        if row.get('channel_rough'):
            import WorkbenchRoughStock as reserve
            if (name!='ROUGH_SIDE' or not row.get('index_links') or row.get('ipw_rest')
                    or web_pattern is not None or web_lead is not None or spec['stock']!=row['allowance']):
                raise ValueError('流道开粗螺旋与工序不符')
            row=dict(row,closed_helix_deg=reserve.channel_helix(spec['stock'],dia,c['depth_per_cut']))
        with cc._core._builder(factory(op)) as b:
            cc._core._value(b.NonCuttingBuilder.EngageClosedAreaBuilder,'HelicalRampAngleBuilder',row['closed_helix_deg'])
            cc._core._commit(b)
    if row.get('index_links'):
        if mode!='rough' or row.get('local_links') or not check or not ctx.get('oriented_guard'):
            raise ValueError('局部转移需要按刀轴绑定的型腔铣检查体')
        with cc._core._builder(factory(op)) as b:
            limits=_indexed_links(b,cam,row.get('ipw_rest'))
            if web_pattern is not None:
                patterns=cam.CutPatternBuilder.Types
                if b.CutPattern.CutPattern!=patterns.FollowPeriphery:
                    raise ValueError('腹板试算初始模板不是沿周边走刀')
                b.CutPattern.CutPattern=getattr(patterns,web_pattern)
            import WorkbenchIndexedEntry as entry
            entry.apply(b,cam,cc._core,name)
            shoulder_extension=None
            if name in entry.WEB[-2:]+entry.WEB_Y[-2:] and web_lead is None:
                import WorkbenchShoulderProfile as shoulder
                shoulder_extension=shoulder.extension(ctx,row,tool,name)
                shoulder.configure(b,cam,cc._core,shoulder_extension)
            if web_lead is not None:
                import WorkbenchWebObserve as observe
                watch=observe.begin(row['_web_lead'],web_lead,part,op,nx,limits)
                if watch:watch.sample('before_write',b)
                try:lead.configure(web_lead,part,nx,cc._core,b,limits)
                except Exception:
                    if watch:watch.emit('write_raised')
                    raise
            if watch:
                watch.sample('after_write',b)
                watch.commit(cc._core,b)
            else:cc._core._commit(b)
        if watch:watch.emit('destroy_returned')
    if row.get('local_links'):
        with cc._core._builder(factory(op)) as b:
            nc=b.NonCuttingBuilder
            nc.TransferWithinLevelsType=(cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance
                    if transfer_rates else cam.NcmPlanarBuilder.TransferWithinLevelsTypes.LowestSafeZ)
            tr=nc.TransferBetweenRegionsBuilder
            tr.Type=(cam.NcmTransfer.TransferTypes.Clearance if transfer_rates
                     else cam.NcmTransfer.TransferTypes.LowestSafeZ)
            nc.CollisionCheck=True
            if name=='REST_BEVEL' and mode=='steep_finish':
                # The cutter disk, not just the centre, must clear the prior pass.
                lead=nc.EngageOpenAreaBuilder
                if lead.MinimumClearance!=cam.NcmPlanarEngRetBuilder.MinClearanceTypes.ExtendAndTrim:
                    raise ValueError('倒角进刀延伸策略待核')
                cc._core._length_value(lead,'MinClearanceBuilder',dia,cam,True)
            if opposed:
                engage=nc.EngageClosedAreaBuilder
                # On an open shoulder the default open arc feeds vertically all
                # the way to the finished floor. Use the qualified closed ramp.
                if name=='REST_LANDS':
                    nc.EngageOpenAreaBuilder.EngRetType=cam.NcmPlanarEngRetBuilder.EngRetTypes.SameAsClosed
                cc._core._value(engage,'HelicalRampAngleBuilder',1.)
                if paired:
                    cc._core._length_value(engage,'DiameterBuilder',dia*.75,cam,True)
                engage.HeightFrom=cam.NcmPlanarEngRetBuilder.MeasureHeightFrom.PreviousLevel
                cc._core._length_value(engage,'HeightBuilder',_entry_height(ctx,row,dia),cam,True)
            for x,k in [(nc,'TransferWithinLevelsSafeDistanceBuilder'),(tr,'SafeDistanceBuilder')]:
                cc._core._length_value(x,k,1.,cam,True)
            cc._core._commit(b)
    if row.get('local_links') and mode=='steep_finish':
        # Z-level links are separate from the closed-area helix. Stagger the
        # ramp on the part to retain a complete finish at each contour level.
        transition=3 if name=='REST_BEVEL' else 2
        uf.Param.SetIntValue(op.Tag,350,transition)
        if name=='REST_BEVEL':
            uf.Param.SetDoubleValue(op.Tag,384,.75)
            if not measure.same(.75,uf.Param.AskDoubleValue(op.Tag,384),'deg'):
                raise ValueError('倒角层间斜坡角回读不符')
        if uf.Param.AskIntValue(op.Tag,350)!=transition:raise ValueError('斜面层间连接回读不一致')
    with cc._core._builder(factory(op)) as b:
        if watch:watch.sample('rebuilt_first',b)
        if proof is not None:
            drive.verify_nominal(b,nx,ctx['tools'][tool['selected_id']],op,proof)
        if 'closed_helix_deg' in row:
            if not measure.same(row['closed_helix_deg'],b.NonCuttingBuilder.EngageClosedAreaBuilder.HelicalRampAngleBuilder.Value,'deg'):
                raise ValueError('区域螺旋角回读不符 '+name)
        if row.get('micro_trial'):
            import WorkbenchMicroTrial as micro
            micro.verify(b,cam,cc,c,mode)
        if row.get('index_links'):
            _indexed_links(b,cam,row.get('ipw_rest'),limits)
            entry.apply(b,cam,cc._core,name,read=True,angle=row.get('closed_helix_deg',1.))
            if shoulder_extension is not None:
                shoulder.configure(b,cam,cc._core,shoulder_extension,read=True)
            if web_pattern is not None:
                _read_web_pattern(b,cam,cc,uf,op,web_pattern,c,spec,limits)
            if web_lead is not None:
                _read_web_pattern(b,cam,cc,uf,op,web.PERIPHERY,c,spec,limits,root=True)
                if watch:watch.sample('before_readback',b)
                lead.configure(web_lead,part,nx,cc._core,b,limits,read=True)
                if watch:watch.emit('readback_ok')
            if uf.Param.AskIntValue(op.Tag,304)!=1:raise ValueError('转移高度模式未保存')
            for v in (b.CutParameters.WallStock.Value,b.CutParameters.FloorStock.Value):
                if not abs(v-spec['stock'])<1.e-6:raise ValueError('定轴铣削余量回读不符')
        if row.get('local_links'):
            nc=b.NonCuttingBuilder
            if name=='REST_BEVEL' and mode=='steep_finish':
                cc._core._length_readback(nc.EngageOpenAreaBuilder,'MinClearanceBuilder',dia,cam,True)
            if opposed:
                for v in (b.CutParameters.WallStock.Value,b.CutParameters.FloorStock.Value):
                    if not abs(v-spec['stock'])<1.e-6:raise ValueError('粗精加工余量回读不符')
                for k,v in (('SpindleRpmBuilder',c['spindle_rpm']),('FeedCutBuilder',c['cut_feed']),
                            ('FeedEngageBuilder',c['approach_feed'])):
                    if not abs(getattr(b.FeedsBuilder,k).Value-v)<1.e-6:raise ValueError('转速或进给回读不符 '+k)
                engage=nc.EngageClosedAreaBuilder
                if (b.CutParameters.CutOrder!=cam.CutParametersCutOrderTypes.DepthFirst
                        or not abs(engage.HelicalRampAngleBuilder.Value-1.)<1.e-6):
                    raise ValueError('封闭区域切削顺序或螺旋进刀角异常')
                if (name=='REST_LANDS' and nc.EngageOpenAreaBuilder.EngRetType
                        !=cam.NcmPlanarEngRetBuilder.EngRetTypes.SameAsClosed):
                    raise ValueError('清根开区未继承闭区缓降方式')
                if engage.HeightFrom!=cam.NcmPlanarEngRetBuilder.MeasureHeightFrom.PreviousLevel:
                    raise ValueError('封闭区域进刀参考层异常')
                if paired:
                    cc._core._length_readback(engage,'DiameterBuilder',dia*.75,cam,True)
                cc._core._length_readback(engage,'HeightBuilder',_entry_height(ctx,row,dia),cam,True)
            if transfer_rates and (b.FeedsBuilder.FeedRapidOutput.InheritanceStatus
                                   or b.FeedsBuilder.FeedRapidOutput.Value!=cam.FeedRapidOutputMode.G1):
                raise ValueError('安全平面转移插补设置未生效 '+name)
            for key,value in transfer_rates.items():
                item=getattr(b.FeedsBuilder,key)
                if item.Unit!=cam.FeedRateUnit.PerMinute or not abs(float(item.Value)-value)<1.e-7:
                    raise ValueError('区域转移进给回读不一致 '+name+' '+key)
            if (not nc.CollisionCheck or nc.InitialType!=cam.NcmPlanarBuilder.InitialTypes.Clearance
                    or nc.FinalType!=cam.NcmPlanarBuilder.FinalTypes.Clearance
                    or nc.TransferBetweenRegionsBuilder.Type!=(cam.NcmTransfer.TransferTypes.Clearance
                         if transfer_rates else cam.NcmTransfer.TransferTypes.LowestSafeZ)
                    or transfer_rates and nc.TransferWithinLevelsType!=cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance):
                raise ValueError('连接安全距离或首末安全平面未生效')
        if row.get('follow_ledge') and b.CutPattern.CutPattern!=cam.CutPatternBuilder.Types.FollowPart:
            raise ValueError('开放台阶沿零件轮廓精修未生效')
        if row.get('ipw_rest') and (str(b.CutParameters.IpwType)!='2' or not b.CutParameters.CheckIpwCollisions):
            raise ValueError('前序在制品或碰撞检查未生效')
        if (row.get('ipw_rest') and row.get('rest_min') and
                not abs(b.CutParameters.MinMaterialThickness.Value-row['rest_min']) < 1.e-8):
            raise ValueError('前序在制品最小厚度回读不一致 '+name)
        if check and set(cc._core._tags(b.CheckGeometry))!=set(v.Tag for v in check):
            raise ValueError('检查体回读不一致')
        actual=cc._core._tags(b.CutAreaGeometry) if hasattr(b,'CutAreaGeometry') else []
        if mode=='undercut' and not actual:tags=[]
        if set(actual)!=set(tags):raise ValueError('native face binding differs '+str(actual))
    op.SetUserAttribute('XC_P4_FEATURE',-1,row['feature_id'],nx.Update.Option.Now)
    op.SetUserAttribute('XC_P4_RULE',-1,row['rule'],nx.Update.Option.Now)
    return op

def virtual_base(part,nx,b):
    # Test fixture only, a single backing plate with lift clearance, separate from the stock.
    block=part.Features.CreateBlockFeatureBuilder(nx.Features.Feature.Null)
    try:
        block.Type=nx.Features.BlockFeatureBuilder.Types.OriginAndEdgeLengths
        block.SetOriginAndLengths(nx.Point3d(b[0]-10.,b[1]-10.,b[2]-16.),str(b[3]-b[0]+20.),str(b[4]-b[1]+20.),'10')
        block.SetBooleanOperationAndTarget(nx.Features.Feature.BooleanType.Create,nx.Body.Null)
        feat=block.CommitFeature()
        feat.SetName('XC_VIRTUAL_TEST_PLATE')
        solid=list(feat.GetBodies())[0]
        solid.SetName('XC_VIRTUAL_TEST_PLATE')
        solid.Blank()
        return solid
    finally:block.Destroy()

def fixture(ctx,nx,axis):
    if axis[2]<0 and not ctx.get('oriented_guard'):return []
    return ctx['fixtures']

def probe_offset(ctx):
    # The coarse probe must not jump across a narrow intersection on a
    # long part. Use the same .18/.06 pair as the standard planar check.
    if ctx.get('planar_probe'):return .18
    b=ctx['bounds']
    return max(.18,max(b[i+3]-b[i]for i in range(3))*1.4/800)

def sample(part,nx,ctx):
    uf=nx.UF.UFSession.GetUFSession()
    points={}
    scale=probe_offset(ctx)
    for tag,face in ctx['faces'].items():
        u0,u1,v0,v1=uf.Modeling.AskFaceUvMinmax(tag)
        uv=15
        pts=[]
        for i in range(uv):
            for j in range(uv):
                try:
                    props=uf.Modeling.AskFaceProps(tag,[u0+(u1-u0)*(i+.5)/uv,v0+(v1-v0)*(j+.5)/uv])
                    point=props[0]
                    if uf.Modeling.AskPointContainment(point,tag)!=1:continue
                    norm=props[5]
                    if uf.Modeling.AskPointContainment([x+scale*y for x,y in zip(point,norm)],ctx['body'].Tag)!=2:continue
                    if uf.Modeling.AskPointContainment([x-scale*y for x,y in zip(point,norm)],ctx['body'].Tag)!=1:continue
                    if ctx.get('planar_probe'):
                        from WorkbenchRecut import FINE
                        try:
                            ok=(uf.Modeling.AskPointContainment([x+FINE*y for x,y in zip(point,norm)],ctx['body'].Tag)==2
                                and uf.Modeling.AskPointContainment([x-FINE*y for x,y in zip(point,norm)],ctx['body'].Tag)==1)
                        except nx.NXException as exc:
                            if ctx.get('rim_probe'):raise ValueError('预钻孔口细档测点未能复核 '+str(tag)) from exc
                            raise
                        if not ok:
                            if ctx.get('rim_probe'):raise ValueError('预钻孔口细档测点不能区分实体内外 '+str(tag))
                            continue
                    pts.append([*point,*norm])
                except nx.NXException:continue
        if not pts and ctx.get('marking_faces') and tag in ctx['marking_faces']:
            # A sub-tolerance sliver on a character may point across the next
            # stroke. Check oblique directions against the ORIGINAL solid at
            # both IPW offsets. Keep the marking on explicit review.
            from WorkbenchRecut import FINE
            for witness in ctx['info'][tag].get('normal_samples',[]):
                if not witness.get('trimmed_membership_verified'):continue
                point=witness['point']
                if uf.Modeling.AskPointContainment(point,tag)!=1:continue
                x,y,z=witness['normal']
                if abs(z)>1.e-6:continue
                for deg in (0,15,-15,30,-30,45,-45,60,-60,75,-75):
                    angle=math.radians(deg)
                    co,si=math.cos(angle),math.sin(angle)
                    vec=[co*x-si*y,si*x+co*y,z]
                    if all(uf.Modeling.AskPointContainment([a+b*h for a,b in zip(point,vec)],ctx['body'].Tag)==
                           (2 if h>0 else 1) for offset in (.01,FINE,scale) for h in (offset,-offset)):
                        pts.append([*point,*vec])
                        ctx.setdefault('oblique_tags',set()).add(tag)
                        break
        points[str(tag)]=pts
    for tag,gap in ctx.get('island_floors',[]):
        import WorkbenchIslands
        b=ctx['info'][tag]['bounds']
        for x,y,z in WorkbenchIslands.probes(b,gap):
            if (uf.Modeling.AskPointContainment([x,y,z],tag)!=1 or
                uf.Modeling.AskPointContainment([x,y,z+scale],ctx['body'].Tag)!=2 or
                uf.Modeling.AskPointContainment([x,y,z-scale],ctx['body'].Tag)!=1):
                raise ValueError('内角测点不在型腔底面或无法区分材料内外')
            points[str(tag)].append([x,y,z,0.,0.,1.])
    if ctx.get('shoulder_roots'):
        from WorkbenchRecut import FINE
        import WorkbenchWeb as web
        web.sample(ctx['shoulder_roots'],points,uf,ctx['body'].Tag,(scale,FINE))
    return points

def verify(ctx,ops,nx,folder,stage,state):
    import WorkbenchMaterial as mat
    setup=ctx['setup'];part=ctx['part'];s=nx.Session.GetSession()
    dest=folder/stage
    result=state[stage]=dict()
    if not ops:
        result['status']='NO_OPERATIONS'
        return
    try:
        cls=folder/(stage+'.cls')
        setup.OutputClsf(ops,'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
        raw=cls.read_bytes()
        result.update(clsf_sha256=hashlib.sha256(raw).hexdigest(),goto=raw.count(b'GOTO/'))
        import WorkbenchP4Motion as motion
        proof=motion.inspect(cls,state,ctx['bounds'])
        if list(proof['operations'])!=[op.Name for op in ops]:raise ValueError('导出刀位顺序缺失')
        result['motion']=proof
    except Exception as e:result['clsf_error']=str(e)
    try:
        profile=copy.deepcopy(mat.PROFILE)
        if stage in ('uniform_before','uniform_after'):
            profile['ipw'].update(needle_count=3200,chordal_tolerance_mm=.0008,model_refinement=False)
        elif stage in ('refine_before','refine_after'):
            profile['ipw'].update(needle_count=2400,chordal_tolerance_mm=.001,model_refinement=True)
        elif ctx.get('planar_probe') and stage in ('refine_2800','refine_3200','refine_3600','refine_4000'):
            profile['ipw'].update(needle_count=int(stage.split('_')[1]),chordal_tolerance_mm=.0008,model_refinement=True)
        elif state.get('multiside',{}).get('strategy')=='opposed' and stage=='cleanup':
            # Native triangulation for opposed sleeves. Keep the tessellation
            # tolerance below 1 micron and reject any open seam before review.
            profile['ipw'].update(needle_count=5200,chordal_tolerance_mm=.0004,model_refinement=False)
        elif state.get('multiside'):
            profile=mat.multiside_initial_profile()
            if stage=='cleanup':profile['ipw']['needle_count']=4000
        elif state.get('regions',{}).get('reliefs'):
            profile=mat.relief_profile()
        elif len(state.get('regions',{}).get('surfaces',[]))>1:
            profile['ipw'].update(needle_count=4000,chordal_tolerance_mm=.0008,model_refinement=False)
        elif state.get('regions') and state.get('profile'):
            profile['ipw'].update(needle_count=1600,chordal_tolerance_mm=.002,model_refinement=False)
        elif ctx.get('dense_stock'):
            profile['ipw'].update(needle_count=4000,chordal_tolerance_mm=.0008,model_refinement=False)
        elif state.get('regions',{}).get('slots'):
            # Through-slot lips can be closer to a trimmed top-face probe than
            # a coarse stock facet. Resolve both replays at the same precision.
            # Keep every original probe and both offset thresholds unchanged.
            profile['ipw'].update(needle_count=3200,chordal_tolerance_mm=.0008,model_refinement=False)
        else:profile=mat.exterior_initial_profile()
        if ctx.get('large_conical_ipw') and stage.startswith('refine_'):
            profile['resource_budget']['maximum_accounted_bytes']=1450000000
            profile['ipw']['max_polygons']=8000000
        ipw=mat.run(part,setup,ops,nx,s,dest,profile=profile)
        result.update(status=ipw['status'],error=ipw.get('error'),mesh=ipw.get('mesh'),operations=len(ipw['operations']))
        if ipw['status']!='MESH_GENERATED':return
        pts=folder/'samples.json'
        if not pts.exists():pts.write_text(json.dumps(sample(part,nx,ctx)),'utf8')
        result['sampled']=len(json.loads(pts.read_bytes()))
        if stage=='channel_rough':
            allowance=state['multiside']['channel_pair']['allowance']
            if allowance>=1.:
                ctx=dict(ctx,channel_reserve=allowance)
        inspect_stock(folder,ctx,stage,result)
        if any(v.get('helix') for v in result.get('motion',{}).get('operations',{}).values()):
            import WorkbenchP4Thread as tm
            result['thread_zones']=tm.classify(json.loads(pts.read_bytes()),result['residual'],result['motion'])
    except Exception as ex:result.update(error=str(ex),trace=traceback.format_exc()[-1200:])

def inspect_stock(folder,ctx,stage,result):
    import os,subprocess
    from WorkbenchPaths import PYTHON as exe
    if not exe.is_file():raise RuntimeError('缺少 VTK 分析环境')
    b=ctx['bounds']
    scale=probe_offset(ctx)
    mesh=folder/stage/'final_ipw.json'
    worker=Path(__file__).with_name('WorkbenchP4Probe.py')
    if not worker.is_file():raise FileNotFoundError('缺少材料去除采样脚本 '+str(worker))
    flags=['fine'] if ctx.get('planar_probe') else []
    if stage=='channel_rough' and 'channel_reserve' in ctx:
        if not flags:raise ValueError('流道留量验证需要双档检查')
        flags.extend(['reserve',str(ctx['channel_reserve'])])
    completed=subprocess.run([str(exe),str(worker),str(mesh),str(folder/'samples.json'),str(scale)]+flags,
        cwd=folder,env={**os.environ,'PYTHONHOME':'','PYTHONPATH':'','OMP_NUM_THREADS':'2','VTK_SMP_MAX_THREADS':'2'},
        creationflags=0x08000000,capture_output=True,timeout=180)
    if completed.returncode:raise RuntimeError(completed.stderr.decode('utf8','replace')[-800:])
    summary=json.loads(mesh.with_name('comparison.json').read_bytes())
    if summary['mesh_sha256']!=result['mesh']['file_sha256']:raise ValueError('IPW 哈希异常')
    result['residual']=summary
    if ctx.get('rim_probe'):
        import WorkbenchP4Audit as audit
        audit.rim_scan(folder,stage,summary,json.loads((folder/'samples.json').read_bytes()))

def counts(row,scan):
    keys={str(t) for t in row['face_tags']}
    evidence=[scan['faces'][t] for t in keys]
    return dict(stock=sum(len(q['stock']) for q in evidence),missing=sum(len(q['missing']) for q in evidence),
                samples=sum(q['count'] for q in evidence),unsampled=sum(not q['count'] for q in evidence))

def calculate(ctx,op):
    if ctx.get('before_path'):ctx['before_path'](op)
    ctx['setup'].GenerateToolPath([op])


def checked_path(ctx,nx,op):
    import WorkbenchMaterial as mat,WorkbenchGouge as gouge
    calculate(ctx,op)
    if not mat.valid_path(op):raise ValueError('NX 未生成有效运动')
    check=gouge.checked_operation(ctx['setup'],op,nx,holder=True,legacy_user_stock=False)
    return dict(name=op.Name,length=op.GetToolpathCuttingLength(),gouge=check)

def positive(ev):
    check=ev['gouge']
    return check.get('completed') and check.get('native_status') in ('1','Checked') and not (check.get('gouges') or check.get('holder_collisions'))

def extra_regions(plan):
    """Uncut stock on original-template regions. This is a stock correction, not replay of that CSV."""
    faces={f['tag']:f for f in plan['analysis']['faces']}
    tools=mills(plan['process_lookup']['tool_library'])
    result=[]
    for it in plan['process_lookup']['items']:
        if it['level'] not in ('P1','P2','P3'):continue
        kind=it['kind']
        if kind=='through_slot':
            from WorkbenchCsvFrame import narrow_slot
            if not narrow_slot(it):continue
        if kind not in ('open_pocket','capsule_slot','rounded_rectangular_pocket','through_capsule_slot','through_slot','blind_bore',
                        'through_bore','cone_bottom_bore','surface'):continue
        ball=kind=='surface'
        options=choices(dict(it,tool_class='球刀' if ball else '平刀'),faces,tools)
        if not options:continue
        bore=kind.endswith('bore')
        choice=options[0] if bore else next((t for t in options if t['dimensions_mm']['D']<=(2. if kind in ('through_capsule_slot','through_slot') else 3.)),options[0])
        cone=[]
        if kind=='cone_bottom_bore' and it['dimensions'].get('cone_face_tags'):
            cone=choices(dict(it,tool_class='球刀'),faces,tools)[-1:]
        result.append(dict(kind=kind,cone_tools=cone,feature_id=it['feature_id'],face_tags=it['face_tags'],source=it['source'],
                    axis=[0.,0.,1.],dimensions=it['dimensions'],rule='REST_'+it['level'],tools=[choice]))
    # Review-only perimeter records carry face ownership, not cutting
    # ownership. Preserve independently proven, untrimmed P4 edge passes.
    review={i['feature_id']:set(i['face_tags']) for i in plan['process_lookup']['items']
            if i['level']=='P5' and i['kind'] in ('mv_profile','mv_transition')
            and i['dimensions'].get('native_basis')=='nx_multiview'
            and not i.get('stages') and not i.get('execution_ready')}
    for e in plan['process_lookup'].get('transitions',[]):
        if e.get('level')!='P4' or e.get('trimmed'):continue
        if e.get('parent_ids') and (e['rule']!='XC-convex_round' or
                any(e['face_tag'] not in review.get(k,()) for k in e['parent_ids'])):continue
        tag=e['face_tag']
        if tag not in faces or e['rule'] not in ('XC-chamfer','XC-convex_round'):continue
        # Free transitions with a measured residual and no competing region only.
        balls=[t for t in tools if t['sourcekind']=='ball' and t['dimensions_mm']['D']<=min(4.,2*e['size_mm'])
               and t['dimensions_mm']['FL']>=size([tag],faces)[2]]
        if not balls:continue
        result.append(dict(kind='transition',face_tags=[tag],feature_id='EDGE_'+str(tag),source=e,axis=[0.,0.,1.],
           dimensions={},rule=e['rule'],tools=[max(balls,key=lambda t:t['dimensions_mm']['D'])]))
    return result

def stock_repair(ctx,nx,scan,state,ops,attempts):
    s=nx.Session.GetSession()
    for idx,row in enumerate(state['stock_targets']):
        row['before']=counts(row,scan)
        ev=row['before']
        if not ev['stock'] or ev['missing'] or ev['unsampled']:continue
        if row.get('isolated_witness')=='not_reproduced':
            row['repair_excluded']='孤立测点在加密复核未复现，保留原始记录，待整件重验'
            continue
        seg=cylinders(ctx,row)
        if len(seg)>1:continue
        t=row['tools'][0]
        mode='hole' if seg else ('shallow_finish' if t['sourcekind']=='ball' else 'rough')
        name='P4_EXTRA_%03d'%(idx+1)
        a=dict(feature_id=row['feature_id'],name=name,tool=t['name'],mode=mode,source=row['source'])
        attempts.append(a)
        mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC residual on CSV region')
        try:
            if seg:
                row['segments']=seg
                op=bind_hole(ctx,nx,row,t,name,seg[0])
            elif (mode=='shallow_finish' and (ctx.get('exterior_specs') or [{}])[0].get('surface') in row['face_tags']
                    and row['feature_id'] in ('S_28','S_32')):
                # Bound only the supplemental ball-mill pass; keep every source parameter unchanged.
                config=dict(ctx['cfg'],surface_stepover=min(.25,ctx['cfg']['surface_stepover']))
                op=bind(dict(ctx,cfg=config),nx,row,t,name,mode)
            else:op=bind(ctx,nx,row,t,name,mode)
            a.update(checked_path(ctx,nx,op))
            if not positive(a):raise ValueError('原表区域补加工未通过')
        except Exception as ex:
            a.update(error=str(ex),trace=traceback.format_exc()[-300:])
            s.UndoToMark(mark,None)
        else:ops.append(op)
        finally:s.DeleteUndoMark(mark,None)
        if row.get('cone_tools') and not a.get('error'):
            t=row['cone_tools'][0];name='P4_TIP_%03d'%(idx+1)
            a=dict(feature_id=row['feature_id'],name=name,tool=t['name'],mode='shallow_finish',source=row['source'])
            attempts.append(a)
            mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC cone floor')
            try:
                sub=dict(row,face_tags=row['dimensions']['cone_face_tags'])
                op=bind(ctx,nx,sub,t,name,'shallow_finish')
                a.update(checked_path(ctx,nx,op))
                if not positive(a):raise ValueError('锥底检查未通过')
            except Exception as ex:
                a['error']=str(ex);s.UndoToMark(mark,None)
            else:ops.append(op)
            finally:s.DeleteUndoMark(mark,None)

def recover_segments(ctx,nx,state,row,scan,ops,attempts,i):
    """Re-evaluate IPW in the common workpiece. Keep a separate record for each affected level."""
    if row['kind'] not in ('reverse_stepped_bore','radial_blind_bore','inclined_through_bore','inclined_blind_bore'):
        return
    s=nx.Session.GetSession()
    tool=row['tools'][0]
    for j,seg in enumerate(row['segments']):
        reading=scan['faces'].get(str(seg['face_tag']))
        if not reading or not reading['stock'] or reading['missing']:continue
        name='P4_SEG_%03d_%02d'%(i+1,j+1)
        mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC residual on hole segment')
        ev=dict(name=name,feature_id=row['feature_id'],mode='hole',segment=seg,tool=tool['name'])
        attempts.append(ev)
        try:
            op=bind_hole(ctx,nx,row,tool,name,seg)
            ev.update(checked_path(ctx,nx,op))
            if not positive(ev) or ev['gouge']['diagnostics']['codes']:raise ValueError('segment verification failed')
            ops.append(op)
        except Exception as ex:
            ev['error']=str(ex)
            s.UndoToMark(mark,None)
        finally:s.DeleteUndoMark(mark,None)

def recover(ctx,nx,folder,state,ops,flush):
    scan=state['before'].get('residual')
    if not scan:return
    s=nx.Session.GetSession()
    attempts=state['repair']=[]
    first=len(ops)
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC residual pass')
    for i,row in enumerate(state['rows']):
        row['before']=counts(row,scan)
        stats=row['before']
        if not stats['stock']:continue
        if state.get('version') in ('v542','v543','v544') and row.get('segments') and not stats['missing'] and not stats['unsampled']:
            recover_segments(ctx,nx,state,row,scan,ops,attempts,i)
            continue
        if row.get('kind')=='multi_island_floor':
            row['repair_excluded']='矩形内角与圆刀干涉，需确认允许的圆角、清角工艺或图样变更'
            continue
        if row.get('status')!='PATH' or row.get('segments') or row['thread'] or row['setup']!='正面' or row['kind']=='inverted_dovetail_slot':
            row['repair_excluded']='需分段、刀具或装夹专用工艺'
            continue
        if stats['missing'] or stats['unsampled']:
            row['repair_excluded']='检测到材料缺失或采样缺口'
            continue
        if len(row['tools'])<2:continue
        t=next((t for t in row['tools'][1:] if t['dimensions_mm']['D']<row['tools'][0]['dimensions_mm']['D']),None)
        if not t:continue
        mode='shallow_finish' if t['sourcekind']=='ball' else 'rough'
        name='P4_REST_%03d'%(i+1)
        att=dict(feature_id=row['feature_id'],name=name,tool=t['name'],mode=mode)
        attempts.append(att)
        flag=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC recovery candidate')
        try:
            op=bind(ctx,nx,row,t,name,mode)
            att.update(checked_path(ctx,nx,op))
            if not positive(att):raise ValueError('补加工原生检查未通过')
        except Exception as ex:
            att['error']=str(ex)
            s.UndoToMark(flag,None)
        else:
            ops.append(op)
        s.DeleteUndoMark(flag,None)
        flush()
    stock_repair(ctx,nx,scan,state,ops,attempts)
    accepted=False
    if len(ops)>first:
        verify(ctx,ops,nx,folder,'after',state)
        after=state['after'].get('residual')
        if after:
            import WorkbenchP4Thread as tm
            accepted=(after['stock']<scan['stock'] and after['missing']<=scan['missing']
                and (not scan['missing'] or tm.no_new_loss(state['before'],state['after']))
                and not state['after'].get('motion',{'unresolved':['missing']})['unresolved']
                and all(not (set(v['missing'])-set(scan['faces'][k]['missing']))for k,v in after['faces'].items()))
            for row in state['rows']+state['stock_targets']:
                row['after']=counts(row,after)
                if row['after']['missing']>row['before']['missing']:accepted=False
        if accepted:state['operations']=[op.Name for op in ops]
        else:
            s.UndoToMark(mark,None)
            del ops[first:]
    s.DeleteUndoMark(mark,None)
    state['retained_repair_count']=len(ops)-first
    state['final_verification']='after' if accepted else 'before'


def run(part,nx,r,folder,limit=None):
    import WorkbenchMaterial as mat,WorkbenchGouge as gouge
    s=nx.Session.GetSession()
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    if not s.IsBatch:raise ValueError('P4 验证只在独立副本运行')
    if list(part.CAMSetup.CAMOperationCollection):raise ValueError('P4 副本需空工序')
    if any(t.get('indexing') for t in r['process_lookup']['items']):
        raise ValueError('多方向定轴试算需使用原模板工序和支承复查，请选择当前工程生成')
    rows=build(r)
    import WorkbenchMachine as machine
    ctx=r['process_lookup'].get('context',{})
    if 'machine' in ctx:machine.validate(ctx,[row['axis'] for row in rows])
    if limit:rows=rows[:limit]
    state=dict(rows=rows,production_release=False,operations=[],status='GENERATING')
    def flush():
        p=folder/'native.json'
        tmp=p.with_suffix('.tmp')
        tmp.write_text(json.dumps(state,ensure_ascii=False,indent=1,allow_nan=False),'utf8')
        for retry in range(16):
            try:
                tmp.replace(p)
                break
            except PermissionError:
                if retry==15:raise
                time.sleep(.12)
    flush()
    state['stock_targets']=extra_regions(r)
    ctx=context(part,nx,r,rows+state['stock_targets'],'P4')
    ctx['fixtures']=[virtual_base(part,nx,ctx['bounds'])]
    state['fixture']=dict(model='virtual_test_plate',tags=[t.Tag for t in ctx['fixtures']],gap_mm=6.)
    state['tools']=ctx['tool_readback']
    if ctx.get('unavailable'):state['unavailable']=ctx['unavailable']
    ops=[]
    # Whole stock opening pass before per-instance finishing, inside the same native workpiece.
    general=ctx['stock_tool']
    if general and general['selected_id'] in ctx['tools']:
        mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'P4 global stock')
        try:
            node=dict(feature_id='STOCK',rule='XC-STOCK',face_tags=[],axis=[0.,0.,1.])
            op=bind(ctx,nx,node,general,'P4_STOCK','rough')
            state['stock']=checked_path(ctx,nx,op)
            if not positive(state['stock']):raise ValueError('开粗检查未通过')
        except Exception as e:
            state['stock_error']=str(e)
            s.UndoToMark(mark,None)
        else:
            ops.append(op);state['operations'].append(op.Name)
        s.DeleteUndoMark(mark,None)
    else:state['stock_error']='选定刀库内未找到唯一、刃长合适的开粗刀'
    for i,row in enumerate(rows):
        row['attempts']=[]
        if not row['tools']:continue
        if row['tools'][0]['selected_id'] in ctx.get('unavailable',{}):
            row.update(status='NO_TOOL',error=ctx['unavailable'][row['tools'][0]['selected_id']])
            continue
        segs=cylinders(ctx,row)
        if segs:
            row['segments']=segs
            passes=0
            for j,seg in enumerate(segs):
                name='P4_%03d_H%02d'%(i+1,j+1)
                t=row['tools'][0]
                a=dict(name=name,mode='hole',tool=t['name'])
                row['attempts'].append(a)
                mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'P4 bore')
                try:
                    op=bind_hole(ctx,nx,row,t,name,seg)
                    ctx['setup'].GenerateToolPath([op])
                    a.update(status=str(op.GetStatus()),exists=op.AskPathExists(),length=op.GetToolpathCuttingLength())
                    if not mat.valid_path(op):raise ValueError('empty hole path')
                    a['gouge']=gouge.checked_operation(ctx['setup'],op,nx,holder=True,legacy_user_stock=False)
                    if not positive(a):raise ValueError('native interference or unverified')
                except Exception as ex:
                    a.update(error=str(ex),trace=traceback.format_exc()[-780:])
                    s.UndoToMark(mark,None);s.DeleteUndoMark(mark,None)
                    break
                else:
                    s.DeleteUndoMark(mark,None)
                    ops.append(op);state['operations'].append(name);passes+=1
            row.update(status='PATH' if passes==len(segs) else 'PARTIAL' if passes else 'FAILED')
            if row['status']=='PATH' and row.get('cone_tools'):
                t=row['cone_tools'][0]
                name='P4_%03d_CONE'%(i+1)
                a=dict(name=name,mode='shallow_finish',tool=t['name'])
                row['attempts'].append(a)
                mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'P4 cone')
                try:
                    sub=dict(row,face_tags=row['dimensions']['cone_face_tags'])
                    op=bind(ctx,nx,sub,t,name,'shallow_finish')
                    a.update(checked_path(ctx,nx,op))
                    if not positive(a):raise ValueError('锥口检查未通过')
                except Exception as ex:
                    row['status']='PARTIAL'
                    a['error']=str(ex)
                    s.UndoToMark(mark,None)
                else:
                    ops.append(op);state['operations'].append(name)
                finally:s.DeleteUndoMark(mark,None)
            flush()
            continue
        modes=['rough','steep_finish','shallow_finish']
        if row['tools'][0]['sourcekind']=='ball':modes=['shallow_finish','rough']
        if row['kind']=='internal_radial_groove':modes=['undercut','steep_finish']
        for mode in modes:
            tick=time.monotonic()
            mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'P4 trial')
            name='P4_%03d_%s'%(i+1,mode[:3].upper())
            t=row['tools'][0]
            attempt=dict(name=name,mode=mode,tool=t['name'])
            row['attempts'].append(attempt)
            flush()
            try:
                op=bind(ctx,nx,row,t,name,mode)
                ctx['setup'].GenerateToolPath([op])
                attempt.update(status=str(op.GetStatus()),exists=op.AskPathExists(),length=op.GetToolpathCuttingLength())
                if not mat.valid_path(op):raise ValueError('empty or invalid native path')
                check=gouge.checked_operation(ctx['setup'],op,nx,holder=True,legacy_user_stock=False)
                attempt['gouge']=check
                if not positive(attempt):raise ValueError('native interference or unverified')
            except Exception as e:
                attempt.update(error=str(e),trace=traceback.format_exc()[-820:])
                s.UndoToMark(mark,None);s.DeleteUndoMark(mark,None)
                row['status']='FAILED'
            else:
                s.DeleteUndoMark(mark,None)
                ops.append(op);state['operations'].append(name)
                row.update(status='PATH',operation=name)
                break
            finally:
                attempt['seconds']=time.monotonic()-tick
                flush()
        if row.get('undercut_tool')and row['status']=='PATH':
            for mode in ['undercut','steep_finish']:
                name='P4_%03d_%s'%(i+1,mode[:3].upper()+'T')
                flag=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'P4 slot')
                tool=row['undercut_tool']
                attempt=dict(name=name,mode=mode,tool=tool['name'])
                row['attempts'].append(attempt)
                try:
                    op=bind(ctx,nx,row,tool,name,mode)
                    attempt.update(checked_path(ctx,nx,op))
                    if not positive(attempt):raise ValueError('T-slot interference')
                except Exception as exc:
                    attempt.update(error=str(exc),trace=traceback.format_exc()[-440:])
                    s.UndoToMark(flag,None)
                else:
                    ops.append(op);state['operations'].append(name);row['undercut_operation']=name
                    break
                finally:s.DeleteUndoMark(flag,None)
    state['status']='VERIFYING';flush()
    verify(ctx,ops,nx,folder,'before',state)
    flush()
    recover(ctx,nx,folder,state,ops,flush)
    if state.get('final_verification'):
        import WorkbenchP4Tap
        WorkbenchP4Tap.apply(ctx,nx,folder,state,ops,flush)
    state['status']='GENERATED'
    flush()
    return state,ops

def preview(plan):
    lookup=plan['process_lookup']
    choices={q['feature_id']:q for q in build(plan)}
    for entry in lookup['items']:
        if entry['level']!='P4':continue
        row=choices[entry['feature_id']]
        names=[t['name']+('（虚拟验证）' if t.get('inventory') else '')for t in row['tools']]
        if row['kind'] in ('indexed_cone_bore','interrupted_through_bore'):
            names=[t['name']for t in row['tools']]
        if row['kind']=='cone_bottom_bore':
            import WorkbenchCatalogCutters as cat,xc_hole_tools as ht
            ref=lookup['tool_library']
            if ref.get('sha256')==cat.V9:
                fs={f['tag']:f for f in plan['analysis']['faces']}
                pair=cat.cone_pair(ref,row,cylinders(dict(info=fs),row),ht.catalog(ref['path']),fs)
                if pair:names=[t['name'] for t,h in pair.values()]
        entry['tool_candidates']=names
        if names:
            entry['limits']=[s for s in entry['limits'] if s!='未绑定'+entry['tool_class']]
            entry['limits'].append('直孔段按整厚加工，孔口倒角另验' if entry['dimensions'].get('rim_face_tags') else '仅用于 NX 试算，成形与到达深度另验')
        if row.get('undercut_tool'):entry['limits'].append('下槽另用模拟 T 刀')
        if row.get('thread'):entry['limits'].append('底孔先行，M8×1.25 可试算虚拟攻丝，未验证牙型')
        if row.get('cone_tools'):entry['limits'].append('锥口另用 '+row['cone_tools'][0]['name'])
    lookup['checks'].append('P4 已按几何与刃长初筛，虚拟刀具不计入 V9 库存')
