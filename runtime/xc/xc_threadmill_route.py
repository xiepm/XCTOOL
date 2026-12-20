"""Independent +Z nominal-cylinder thread milling with explicit thread intent.

Source tool type (0,2,10), pitch +2A8 and form +2F0 are recovered from BDA10.
UF1187=5 was observed as NX Metric in threadmill_probe03. No name parsing.
"""
import copy,hashlib,math
from pathlib import Path

VERSION='0.1.1-phase23'


def _number(value,label,positive=False):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or (positive and value<=0):
        raise ValueError('Invalid finite '+label)
    return float(value)


def _hole(hole,reach):
    _number(reach,'thread reach',True)
    if hole.get('termination')!='through' or len(hole.get('segments',[]))!=1:
        raise ValueError('Thread milling requires a single complete through cylinder')
    depth=_number(hole['depth'],'thread cylinder depth',True)
    diameter=_number(hole['segments'][0]['diameter'],'thread cylinder diameter',True)
    center=hole['center']
    if not isinstance(center,list) or len(center)!=3:raise ValueError('Thread centre must be XYZ')
    for x in center:_number(x,'thread centre')
    top=_number(hole['entry_z'],'thread entry');bottom=_number(hole['bottom_z'],'thread bottom')
    if abs(top-bottom-depth)>1.e-6 or abs(center[2]-top)>1.e-6:raise ValueError('Inconsistent thread cylinder extent')
    return diameter,depth


def request(value):
    keys={'major_diameter_mm','minor_diameter_mm','pitch_mm','hand','reference'}
    if not isinstance(value,dict) or set(value)!=keys:raise ValueError('Thread milling requires explicit major/minor/pitch/hand/reference')
    for k in ('major_diameter_mm','minor_diameter_mm','pitch_mm'):
        v=value[k]
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0:raise ValueError('Invalid '+k)
    if value['minor_diameter_mm']>=value['major_diameter_mm']:raise ValueError('Thread minor diameter must be below major diameter')
    if value['hand']!='right':raise ValueError('Only qualified right-hand thread milling is supported')
    if not isinstance(value['reference'],str) or not value['reference'].strip():raise ValueError('Thread geometry needs an explicit reference')
    return copy.deepcopy(value)


def fresh_tool(selected,*,for_assembly=False):
    # The original form may be bound to a standalone library tool. Metric
    # cutting intents, operation builders and binding still require UF1187=5.
    from ms_tool_library_reader import parse_bytes
    raw=Path(selected['source']).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=selected['sha256']:raise ValueError('Thread mill library changed')
    parsed=parse_bytes(raw,selected['source']);row=parsed['records'][selected['index']]
    if selected['id']!='%s:%d:%d'%(parsed['sha256'],row['index'],row['offset']):raise ValueError('Thread mill source identity changed')
    codes=[x['value'] for x in row['integers_a']];f=row['fields_by_memory_offset']
    form=f['2F0']['value']
    allowed=(0,5) if for_assembly and 'thread_intent' not in selected else (5,)
    if codes!=[0,2,10] or form not in allowed:raise ValueError('Unqualified thread mill source family/form')
    for k in ('1B0','1B8','268','2A8','2B0','2B8','2F0'):
        if selected['fields'][k]!=f[k]:raise ValueError('Thread mill source field changed: '+k)
    expected={k:f[v]['value'] for k,v in [('D','1B0'),('R','1D0'),('L','268'),('FL','2B0')]}
    if selected['dimensions_mm']!=expected:raise ValueError('Thread mill dimensions changed')
    if not 0<f['1B8']['value']<=expected['D'] or f['2A8']['value']<=0:raise ValueError('Invalid thread mill shank/pitch')
    return dict(form='Metric' if form==5 else 'Unified',native_form=form,pitch_mm=f['2A8']['value'])


def select(intent,hole,reach,source_path=None):
    import xc_hole_tools
    intent=request(intent)
    diameter,depth=_hole(hole,reach)
    if abs(diameter-intent['major_diameter_mm'])>1.e-6:raise ValueError('Nominal model cylinder must match explicit major diameter')
    data=xc_hole_tools.catalog(source_path);candidates=[]
    required=max(reach,depth+intent['pitch_mm'])
    for tool in data['tools']:
        if tool['family']!='thread_mill':continue
        reasons=list(tool['reasons']);d=tool['dimensions_mm']
        try:fresh_tool(tool)
        except ValueError as e:reasons.append(str(e))
        if abs(tool['fields']['2A8']['value']-intent['pitch_mm'])>1.e-8:reasons.append('PITCH_MISMATCH')
        if d['D']>=intent['minor_diameter_mm']-1.e-4:reasons.append('CUTTER_NOT_CLEAR_OF_MINOR_BORE')
        if d['FL']<required-1.e-7:reasons.append('FLUTE_BELOW_THREAD_PLUS_PITCH')
        candidates.append(dict(tool,reasons=reasons,eligible=not reasons))
    eligible=[x for x in candidates if x['eligible']]
    chosen=copy.deepcopy(min(eligible,key=lambda t:(-t['dimensions_mm']['D'],t['dimensions_mm']['L'],t['index']))) if eligible else None
    if chosen:chosen['thread_intent']=intent
    return dict(ok=chosen is not None,selected=chosen,selected_id=chosen['id'] if chosen else None,candidates=candidates,
        family='thread_mill',source=data['source'],sha256=data['sha256'],required_flute_mm=required,
        selection_policy='independent pitch match, minor-bore clearance, full thread+pitch flute reach; largest eligible cutter',
        nominal_model_cylinder=True,pre_drill_not_generated=True,original_priority_recovered=False,
        errors=[] if chosen else ['NO_ELIGIBLE_THREAD_MILL'])


def tool_profile(b,selected,nx,core,*,configure=False,for_assembly=False):
    proof=fresh_tool(selected,for_assembly=for_assembly)
    form=getattr(nx.CAM.DrillThreadMillToolBuilder.ToolFormTypeTypes,proof['form'])
    if configure:b.TlFormType=form
    core._assert_equal(b.TlFormType,form,'thread mill '+proof['form']+' profile')
    return proof


def plan(feature,c,index,reach):
    h=feature['hole'];decision=select(c['thread_mill'],h,reach,**({'source_path':c['automatic_sources']['tool_library']['path']} if c.get('automatic_sources') else {}))
    out=dict(handled=True,operations=[],unsupported=[],decision=decision)
    decision.update(feature_id=feature['id'],operation_kind='hole_thread_milling')
    if not decision['ok']:
        out['unsupported']=[dict(kind='holes',feature_id=feature['id'],code='NO_ELIGIBLE_THREAD_MILL',decision=decision)];return out
    t=copy.deepcopy(decision['selected']);d=t['dimensions_mm'];lc=copy.deepcopy(c)
    lc.update(automatic=False,ball_tool=None,rough_tool=None,strategy_profile=None,face_policy=None,tool_assemblies={},
        process_selection=None,hole_strategy_profile=None,
        tool_diameter=d['D'],tool_length=d['L'],flute_length=d['FL'],operations=['holes'],
        stepover=min(c['stepover'],d['D']*.4),depth_per_cut=min(c['depth_per_cut'],d['FL']))
    if c['stock_top']!=0:raise ValueError('Thread milling nominal cylinder requires zero top stock')
    out['operations']=[dict(name=c['name_prefix'][:15]+'_THREAD_%03d'%index,kind='hole_thread_milling',
        template='hole_making',subtype='THREAD_MILLING',face_tags=[h['segments'][0]['face_tag']],
        hole=dict(center=list(h['center']),diameter=h['segments'][0]['diameter'],depth=h['depth'],entry_z=h['entry_z'],bottom_z=h['bottom_z'],through=True),
        auto_tool=t,auto_config=lc,automatic_feature_id=feature['id'],
        parameter_policy='source thread mill geometry/profile/pitch; explicit nominal thread geometry and current S/F; full-form single-turn helix',
        pre_drill_not_generated=True,target_thread_form_verified=False)]
    return out


def attributes(spec):
    i=request(spec['auto_tool']['thread_intent'])
    return dict(ThreadMajorDiameter=i['major_diameter_mm'],ThreadMinorDiameter=i['minor_diameter_mm'],ThreadPitch=i['pitch_mm'],ThreadLength=spec['hole']['depth'])


def configure(b,spec,face,part,nx,c,clearance,operation,fresh_tags,core):
    fresh_tool(spec['auto_tool']);h=spec['hole']
    if int(face.Tag)!=spec['face_tags'][0] or int(face.OwningPart.Tag)!=int(part.Tag):raise core.Unsupported('Thread mill face owner changed')
    fg=b.GetFeatureGeometry();fg.InitializeData(False)
    spec['hole_defaults_reset']=core._core._clear_owned_hole_defaults(b,nx,part,operation,fresh_tags,fg)
    ftype=str(operation.GetInProcessFeatureType())
    if ftype!='NXHOLETHREAD':raise core.Unsupported('Unexpected thread milling feature type')
    fs=list(fg.CreateFeatures([face],ftype));rows=fg.GeometryList.GetContents()
    if len(fs)!=1 or len(rows)!=1 or int(rows[0].GetFeature().Tag)!=int(fs[0].Tag):raise core.Unsupported('Thread milling feature attachment mismatch')
    f=rows[0].GetFeature();f.SetCoordinateSystem(nx.Point3d(*h['center']),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
    for k,v in attributes(spec).items():f.OverrideAttributeValue(k,float(v))
    fg.UseModelDepth=False
    for name in ('TopOffset','BottomOffset'):
        v=getattr(b.CuttingParameters,name);v.OffsetType=nx.CAM.VerticalPosition.OffsetTypes.Distance;v.Distance=0.
    feeds=b.FeedsBuilder;feeds.SpindleRpmToggle=1;core._core._value(feeds,'SpindleRpmBuilder',c['spindle_rpm'])
    for k,v in [('FeedCutBuilder',c['cut_feed']),('FeedEngageBuilder',c['approach_feed']),('FeedApproachBuilder',c['approach_feed']),('FeedRetractBuilder',c['retract_feed'])]:
        getattr(feeds,k).Unit=nx.CAM.FeedRateUnit.PerMinute;core._core._value(feeds,k,v)
    nc=b.NonCuttingBuilder;nc.TransferClearance.ClearanceType=nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane;nc.TransferClearance.PlaneXform=clearance
    nc.InitialType=nx.CAM.NcmHoleMachining.InitialTypes.Clearance;nc.FinalType=nx.CAM.NcmHoleMachining.FinalTypes.Clearance
    nc.TransferBetweenRegions.Type=nx.CAM.NcmTransfer.TransferTypes.Clearance
    b.CollisionCheck=True;nc.CollisionCheck=True;b.MotionOutput=nx.CAM.ThreadMillingBuilder.MotionOutputTypes.SingleMoves;b.SpringPasses=0


def readback(b,spec,body,nx,c,clearance_origin,core):
    fresh_tool(spec['auto_tool']);fg=b.GetFeatureGeometry();fs=fg.GeometryList.GetContents();hb=b.Geometry.HoleBossGeom;rows=hb.ThreadedHoleList.GetContents()
    core._assert_equal(len(fs),1,'thread mill feature count');core._assert_equal(len(rows),1,'threaded hole count')
    f=fs[0].GetFeature();row=rows[0];face=next(x for x in body.GetFaces() if int(x.Tag)==spec['face_tags'][0])
    tags=sorted(int(x.Tag) for x in row.GetMachiningFeature().GetFaces())
    if tags!=[int(face.Tag)] or not f.GetMachiningArea(face):raise core.Unsupported('Thread mill machining face differs from single cylinder')
    vals=attributes(spec)
    for k,v in vals.items():
        core._assert_equal(f.IsAttributeOverridden(k),True,'explicit thread '+k);core._assert_numbers([f.GetAttributeDoubleValue(k)],[v],'thread '+k)
    core._assert_numbers([row.MajorDiameter,row.MinorDiameter,row.Depth,hb.Pitch],
        [vals['ThreadMajorDiameter'],vals['ThreadMinorDiameter'],vals['ThreadLength'],vals['ThreadPitch']],'thread milling native geometry')
    core._assert_equal(hb.Rotation,nx.CAM.HoleBossGeom.RotationTypes.RightHand,'thread hand')
    core._assert_equal(row.DepthLimit,nx.CAM.HoleBossSet.DepthLimitTypes.Through,'thread through limit')
    cs=core._core._cs_record(row.GetMachiningFeature().CoordinateSystem);core._assert_numbers(cs['origin'],spec['hole']['center'],'thread centre')
    core._assert_numbers(cs['matrix'],[1.,0.,0.,0.,1.,0.,0.,0.,1.],'thread axes')
    core._assert_equal(fg.UseModelDepth,False,'explicit thread depth');core._assert_equal(b.SpringPasses,0,'thread spring passes')
    core._assert_equal(b.MotionOutput,nx.CAM.ThreadMillingBuilder.MotionOutputTypes.SingleMoves,'thread single moves')
    feeds={}
    core._assert_equal(int(b.FeedsBuilder.SpindleRpmToggle),1,'thread spindle RPM enabled')
    for k,v in [('SpindleRpmBuilder',c['spindle_rpm']),('FeedCutBuilder',c['cut_feed']),('FeedEngageBuilder',c['approach_feed']),('FeedApproachBuilder',c['approach_feed']),('FeedRetractBuilder',c['retract_feed'])]:
        item=getattr(b.FeedsBuilder,k);feeds[k]=float(item.Value);core._assert_numbers([item.Value],[v],'thread '+k)
        if k!='SpindleRpmBuilder':core._assert_equal(item.Unit,nx.CAM.FeedRateUnit.PerMinute,'thread feed unit')
    for name in ('TopOffset','BottomOffset'):
        v=getattr(b.CuttingParameters,name);core._assert_equal(v.OffsetType,nx.CAM.VerticalPosition.OffsetTypes.Distance,'thread offset mode');core._assert_numbers([v.Distance],[0.],'thread offset')
    nc=b.NonCuttingBuilder;cl=nc.TransferClearance
    core._assert_equal(cl.ClearanceType,nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane,'thread clearance mode')
    core._assert_numbers(core._xyz(cl.PlaneXform.Origin)+core._xyz(cl.PlaneXform.Normal),list(clearance_origin)+[0.,0.,1.],'thread clearance')
    core._assert_equal(nc.InitialType,nx.CAM.NcmHoleMachining.InitialTypes.Clearance,'thread initial clearance')
    core._assert_equal(nc.FinalType,nx.CAM.NcmHoleMachining.FinalTypes.Clearance,'thread final clearance')
    core._assert_equal(nc.TransferBetweenRegions.Type,nx.CAM.NcmTransfer.TransferTypes.Clearance,'thread regional clearance')
    if not b.CollisionCheck or not nc.CollisionCheck:raise core.Unsupported('Thread collision check disabled')
    return dict(attributes=vals,face_tags=tags,coordinate_system=cs,feeds=feeds,clearance=clearance_origin,
        motion='SingleMoves',spring_passes=0,source_profile=fresh_tool(spec['auto_tool']),clsf_helix_verified=False,pre_drill_not_generated=True)


def verify_text(text,spec,*,operation_name=None,tool_name=None):
    """Strict qualified output dialect; proves helix pitch/orbit, not thread fit."""
    def fail(why):raise ValueError('Thread CLSF: '+why)
    def nums(line):
        try:r=[float(x) for x in line.split('/',1)[1].split(',')]
        except Exception:fail('malformed numeric record')
        if not all(math.isfinite(x) for x in r):fail('nonfinite record')
        return r
    lines=[x.strip() for x in text.splitlines() if x.strip()]
    allowed=('TOOL PATH/','TLDATA/','MSYS/','$$','PAINT/','LOAD/','FEDRAT/','GOTO/','CIRCLE/')
    if any(x not in ('RAPID','END-OF-PATH') and not x.startswith(allowed) for x in lines):fail('unqualified command')
    for prefix in ('TOOL PATH/','TLDATA/','MSYS/','END-OF-PATH'):
        if len([x for x in lines if x.startswith(prefix)])!=1:fail('nonunique '+prefix)
    if lines[-1]!='END-OF-PATH':fail('path is not terminated')
    header=lines[0][10:].split(',') if lines[0].startswith('TOOL PATH/') else []
    if len(header)!=3 or header[1]!='TOOL' or not header[0] or not header[2]:fail('invalid operation/tool header')
    if operation_name is not None and header[0]!=operation_name:fail('wrong exported operation')
    if tool_name is not None and header[2]!=tool_name:fail('wrong exported tool')
    ms=nums(next(x for x in lines if x.startswith('MSYS/')))
    if len(ms)!=9 or any(abs(a-b)>1.e-7 for a,b in zip(ms[3:],[1,0,0,0,1,0])):fail('unqualified axes')
    t=spec['auto_tool'];d=t['dimensions_mm'];intent=request(t['thread_intent']);h=spec['hole']
    for key in ('D','L','FL'):_number(d[key],'tool '+key,True)
    for value in h['center']:_number(value,'CLSF thread centre')
    for key in ('entry_z','bottom_z'):_number(h[key],'CLSF '+key)
    for key in ('cut_feed','clearance'):_number(spec['auto_config'][key],key,True)
    td=next(x for x in lines if x.startswith('TLDATA/'))
    if not td.startswith('TLDATA/TCUTTER,'):fail('tool is not a thread cutter')
    tv=nums('V/'+td.split(',',1)[1]);want=[d['D'],0.,0.,d['L'],d['FL'],t['fields']['1B8']['value']]
    if len(tv)!=6 or any(abs(a-b)>.00011 for a,b in zip(tv,want)):fail('source tool geometry mismatch')
    center=[h['center'][0]-ms[0],h['center'][1]-ms[1]];r=(intent['major_diameter_mm']-d['D'])/2
    prev=None;pending=None;helices=[];feed=None;points=[];moves=[];circle_count=0;mode=None
    for line in lines:
        if line=='RAPID':feed=None;mode='rapid'
        elif line.startswith('FEDRAT/'):
            cells=line[7:].split(',')
            if len(cells) not in (1,2) or (len(cells)==2 and cells[0]!='MMPM'):fail('feed is not per minute')
            try:feed=float(cells[-1])
            except Exception:fail('bad feed')
            if not math.isfinite(feed) or feed<=0:fail('invalid feed')
            mode='feed'
        elif line.startswith('CIRCLE/'):
            if pending is not None or prev is None:fail('orphan circle')
            pending=nums(line);circle_count+=1
            if len(pending)!=11 or abs(pending[3])+abs(pending[4])>1.e-7 or abs(abs(pending[5])-1)>1.e-7 or pending[6]<=0:fail('unsupported circle')
            if any(abs(x-y)>.00011 for x,y in zip(pending[7:],[.02,.5,d['D'],0.])):fail('unqualified trailing circle fields')
            if math.hypot(pending[0]-center[0],pending[1]-center[1])+pending[6]>r+.0003:fail('arc outside nominal bore')
        elif line.startswith('GOTO/'):
            point=nums(line)
            if len(point) not in (3,6):fail('malformed point')
            if len(point)==6 and any(abs(a-b)>1.e-7 for a,b in zip(point[3:],[0,0,1])):fail('tool axis changed')
            if math.hypot(point[0]-center[0],point[1]-center[1])>r+.0003:fail('point outside nominal bore')
            if point[2]+ms[2]<h['bottom_z']-intent['pitch_mm']-.0003:fail('excess bottom travel')
            moves.append(dict(mode=mode,feed=feed,arc=pending is not None))
            if pending is not None:
                if mode!='feed' or feed is None:fail('non-feed cutting arc')
                if abs(pending[2]-point[2])>.0003 or pending[5]!=-1:fail('circle endpoint plane/direction')
                for end in (prev,point):
                    if abs(math.hypot(end[0]-pending[0],end[1]-pending[1])-pending[6])>.0003:fail('circle endpoint radius')
                if math.hypot(pending[0]-center[0],pending[1]-center[1])<.0003:
                    if abs(pending[6]-r)>.0003 or pending[5]!=-1:fail('helix orbit or direction')
                    if math.hypot(point[0]-prev[0],point[1]-prev[1])>.0003 or abs(point[2]-prev[2]-intent['pitch_mm'])>.0003:fail('full-turn pitch')
                    if abs(prev[2]+ms[2]-h['bottom_z'])>.0003:fail('helix depth')
                    if feed is None or abs(feed-spec['auto_config']['cut_feed'])>.00011:fail('helix feed')
                    helices.append(dict(radius_mm=r,pitch_mm=point[2]-prev[2],start=prev[:3],end=point[:3],feed_mm_min=feed))
                pending=None
            prev=point;points.append(point)
    if pending or len(helices)!=1 or circle_count!=3 or len(points)!=8:fail('qualified single-turn path missing')
    expected_arcs=[False,False,False,True,True,True,False,False]
    for index,(move,arc) in enumerate(zip(moves,expected_arcs)):
        expected_mode='rapid' if index in (0,7) else 'feed'
        if move['mode']!=expected_mode or move['arc']!=arc:fail('unqualified motion sequence')
        expected_feed=spec['auto_config'].get('approach_feed') if index in (1,2,3) else spec['auto_config']['cut_feed']
        if expected_mode=='feed' and expected_feed is not None and abs(move['feed']-expected_feed)>.00011:fail('approach/cut feed mismatch')
    clearance=h['entry_z']+spec['auto_config']['clearance']
    for point in (points[0],points[-1]):
        if math.hypot(point[0]-center[0],point[1]-center[1])>.0003 or abs(point[2]+ms[2]-clearance)>.0003:fail('start/end clearance')
    return dict(ok=True,helices=helices,nominal_bore_containment=True,thread_fit_verified=False,pre_drill_not_generated=True,production_nc=False)


def verify_clsf(part,op,spec,core):
    import cam_export
    receipt=cam_export.export_clsf(part,[op.Name]);spec['thread_clsf_export']=receipt
    if not receipt['ok']:raise core.Unsupported('Thread CLSF export failed')
    raw=Path(receipt['path']).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=receipt['sha256']:raise core.Unsupported('Thread CLSF changed')
    import NXOpen as nx
    if str(op.Name)!=spec['name']:raise core.Unsupported('Thread operation name changed')
    tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
    core._read_auto_tool_binding(op,tool,spec,nx,core._core._nx()[2])
    for key in ('approach_feed','cut_feed','clearance'):_number(spec['auto_config'][key],key,True)
    fresh_tool(spec['auto_tool'])
    result=verify_text(raw.decode('utf-8-sig'),spec,operation_name=str(op.Name),tool_name=str(tool.Name))
    result.update(clsf_sha256=receipt['sha256'],part_path=part.FullPath,operation_name=op.Name)
    spec['thread_clsf_verification']=result
    return result
