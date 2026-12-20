"""Native NXHOLECHAMFER / Drill,Csink adapter for an actual modeled cone.

Qualified NX2412 metric COUNTER_SINK defaults are rechecked on every new tool.
Original source angle is converted by the recovered 180-2*a relation. No plain
cylindrical hole is silently assigned an invented chamfer size or thread intent.
"""
import copy,hashlib,json,math
from pathlib import Path
import xc_chamfer_cam as cone
import xc_hole_tools as tools
import xc_native_features

TEMPLATE=(Path(__import__('os').environ.get('UGII_BASE_DIR',''))/'MACH/resource/template_part/metric/hole_making.prt')
TEMPLATE_SHA='79c86085b3d20fdbb0949cfc672bbb832978602fa4c7b40ab04affd46c8d29e6'
ROOT=Path(__file__).resolve().parent

def sources():
    if hashlib.sha256(TEMPLATE.read_bytes()).hexdigest()!=TEMPLATE_SHA:raise ValueError('Qualified metric hole template changed')
    return {k:hashlib.sha256((ROOT/(k+'.py')).read_bytes()).hexdigest()
        for k in ('xc_countersink_route','xc_chamfer_cam','xc_native_features','xc_hole_tools')}

def recognize(a,tag):
    return cone.recognize(a,tag,capture_id='current-native-body',source_hashes=sources())

def physical(feature):
    return {k:v for k,v in feature.items() if k not in ('sha256','scope')}

def plan_all(a,c):
    result=dict(operations=[],unsupported=[],decisions=[],features=[])
    if c['hole_strategy_profile'] is not None:raise ValueError('Original process17 sequence mapping must be explicit; numeric-only profile cannot silently substitute it')
    candidates=[f for f in a['faces'] if f['uf_type']==16 and f['sense']==-1]
    rows=tools.catalog(c['automatic_sources']['tool_library']['path'] if c.get('automatic_sources') else None)['tools']
    for f in candidates:
        try:
            feature=recognize(a,f['tag']);valid=[];excluded=[]
            for row in rows:
                if row['family']!='countersink':continue
                try:
                    matched=cone.match_source(feature,row['id'],source_bytes=Path(row['source']).read_bytes(),source_path=row['source'])
                    d=matched['dimensions_mm'];slope=math.tan(math.radians(matched['included_angle_deg']/2))
                    immersion=feature['target_diameter_mm']/2/slope
                    if row['reasons'] or immersion>d['FL'] or d['D']/2/slope>d['L']:
                        raise ValueError('Insufficient original conical tool dimensions')
                    target=feature['entry_plane_z_mm']-immersion
                    if target<feature['cylinder_bottom_z_mm']+.01:raise ValueError('Cone tool tip would cross bore bottom')
                    valid.append((row,matched,immersion,target))
                except ValueError as exc:excluded.append(dict(id=row['id'],reason=str(exc)))
            if not valid:raise ValueError('No eligible countersink: '+str(excluded))
            row,matched,immersion,target=min(valid,key=lambda x:(x[0]['dimensions_mm']['D'],x[0]['dimensions_mm']['L'],x[0]['index']))
            selected=copy.deepcopy(row);selected['countersink_included_angle_deg']=matched['included_angle_deg']
            selected['qualified_template_sha256']=TEMPLATE_SHA
            lc=copy.deepcopy(c);d=selected['dimensions_mm']
            lc.update(automatic=False,face_policy=None,tap=None,tool_assemblies={},ball_tool=None,rough_tool=None,strategy_profile=None,
                operations=['holes'],tool_diameter=d['D'],tool_length=d['L'],flute_length=d['FL'],
                stepover=min(c['stepover'],d['D']*.4),depth_per_cut=min(c['depth_per_cut'],d['FL']))
            name=c['name_prefix'][:16]+'_CSINK_%03d'%(len(result['operations'])+1)
            spec=dict(name=name,kind='hole_drilling',template='hole_making',subtype='COUNTERSINKING',
                face_tags=[f['tag']],auto_tool=selected,auto_config=lc,automatic_feature_id='CSINK_'+str(f['tag']),
                hole=dict(center=feature['center_xy_mm']+[feature['entry_plane_z_mm']],diameter=feature['bore_diameter_mm'],
                    depth=immersion,entry_z=feature['entry_plane_z_mm'],bottom_z=target,through=False),
                countersink_feature=feature,source_conical_tool=matched,cycle_type='Drill,Csink',cycle_max_step_mm=None,
                target_tip_z=target,qualified_default_tip_diameter_mm=0.,native_tip_profile_pending=True,
                source_process17_equivalent=False,parameter_policy='actual modeled cone; recovered source cutter; explicit current S/F')
            result['operations'].append(spec);result['features'].append(feature)
            result['decisions'].append(dict(ok=True,family='countersink',selected_id=selected['id'],selected=selected,
                operation_kind='hole_drilling',feature_id=spec['automatic_feature_id'],excluded=excluded,
                selection_policy='smallest source countersink fitting exact actual cone angle, diameter and depth'))
        except ValueError as exc:
            result['unsupported'].append(dict(kind='holes',face_tags=[f['tag']],code='UNQUALIFIED_COUNTERSINK',reason=str(exc)))
    if not candidates:result['unsupported'].append(dict(kind='holes',code='NO_ACTUAL_CONE_CYLINDER',face_tags=[]))
    return result

def tool_fields(selected):
    sources()
    angle=180.-2*selected['fields']['250']['value']
    if abs(angle-selected['countersink_included_angle_deg'])>1.e-8:raise ValueError('Countersink source angle changed')
    return dict(TlIncludedAngBuilder=angle,TlShankDiaBuilder=0.,**{k:0. for k in cone.PROFILE_FIELDS})

def profile_check(builder,core):
    values={k:float(getattr(builder,k).Value) for k in cone.PROFILE_FIELDS}
    core._assert_numbers(list(values.values()),[0.]*len(values),'qualified straight conical template profile')
    return values

def fresh(part,body,spec,core):
    ar=core.analyze(part)
    if not ar['ok']:raise core.Unsupported('Cannot recapture countersink geometry: '+str(ar['errors']))
    a=ar['analysis'];xc_native_features.enrich(body,a)
    actual=recognize(a,spec['face_tags'][0])
    if physical(actual)!=physical(spec['countersink_feature']):raise core.Unsupported('Actual cone changed since planning')
    selected=spec['auto_tool']
    matched=cone.match_source(actual,selected['id'],source_bytes=Path(selected['source']).read_bytes(),source_path=selected['source'])
    if matched['dimensions_mm']!=selected['dimensions_mm']:raise core.Unsupported('Original conical tool dimensions changed')
    return a,actual

def configure(b,spec,part,body,tool,nx,core):
    a,feature=fresh(part,body,spec,core)
    factory=part.CAMSetup.CAMGroupCollection.CreateDrillCtskToolBuilder
    with core._core._builder(factory(tool)) as tb:profile=profile_check(tb,core)
    selected=spec['auto_tool']
    request=dict(analysis=a,cylinder_face_tag=spec['face_tags'][0],capture_id='current-native-body',source_hashes=sources(),
        source_id=selected['id'],source_bytes=Path(selected['source']).read_bytes(),source_path=selected['source'],
        native_profile=dict(source_id=selected['id'],capture_id='current-native-body',part_tag=int(part.Tag),tool_tag=int(tool.Tag),
            template_path=str(TEMPLATE),template_sha256=TEMPLATE_SHA,readback_ref='current actual DrillCtskToolBuilder',
            angle_unit='degrees',angle_unit_evidence='reports/phase23/native_countersink_probe.json:120-degree committed builder',
            drive_point='SYS_CL_TIP',tip_plane_offset_mm=0.,tip_plane_evidence='qualified zero tip/pilot dimensions and native CSINK diameter/angle',fields=profile))
    qualified=cone.plan(**request)
    core._assert_numbers([qualified['target']['tip_z_abs_mm']],[spec['target_tip_z']],'actual cutter physical tip target')
    spec['countersink_native_profile']=qualified;spec['native_tip_profile_pending']=False
    b.GetFeatureGeometry().UseModelDepth=False
    # Default CSINK cycle takes its target from the real NXHOLECHAMFER feature.
    # Its CsinkDiameter getter stays zero in this mode; never replace that with
    # guessed BottomOffset/FEDTO semantics.
    core._assert_numbers([b.CycleTable.CsinkDiameter],[0.],'model-derived countersink diameter mode')

def readback(b,spec,body,nx,c,clearance_origin,core):
    a,feature=fresh(body.OwningPart,body,spec,core)
    rows=[x for x in b.GetFeatureGeometry().GeometryList.GetContents() if x]
    core._assert_equal(len(rows),1,'single native countersink feature editor')
    actual=rows[0].GetFeature()
    members={int(f.Tag):str(actual.GetMachiningArea(f)) for f in body.GetFaces() if actual.GetMachiningArea(f)}
    expected={feature['cylinder_face_tag']:'FACES_CYLINDER_1',feature['cone_face_tag']:'FACES_TOP_CHAMFER'}
    core._assert_equal(members,expected,'actual countersink cone and cylinder membership')
    attrs={k:float(actual.GetAttributeDoubleValue(k)) for k in ('CSINK_DIAMETER','Diameter_1','TIP_ANGLE')}
    core._assert_numbers(list(attrs.values()),[feature['target_diameter_mm'],0.,feature['included_angle_deg']],'native model countersink dimensions')
    for k in attrs:core._assert_equal(actual.IsAttributeOverridden(k),False,'native cone attribute must derive from model')
    core._assert_equal(b.GetToolDrivePoint(),'SYS_CL_TIP','countersink physical tip')
    core._assert_equal(b.CycleTable.CycleType,'Drill,Csink','standard countersink cycle')
    core._assert_equal(b.CycleTable.MotionOutput,nx.CAM.Cycle.MotionOutputTypes.MachineCycle,'countersink machine cycle')
    core._assert_numbers([b.CycleTable.CsinkDiameter],[0.],'model-derived cycle diameter mode')
    for key,value in [('SpindleRpmBuilder',c['spindle_rpm']),('FeedCutBuilder',c['cut_feed']),
                      ('FeedApproachBuilder',c['approach_feed']),('FeedRetractBuilder',c['retract_feed'])]:
        item=getattr(b.FeedsBuilder,key);core._assert_numbers([item.Value],[value],'countersink '+key)
        if key!='SpindleRpmBuilder':core._assert_equal(item.Unit,nx.CAM.FeedRateUnit.PerMinute,'countersink feed units')
    for key,value in [('TopOffset',c['stock_top']),('BottomOffset',0.)]:
        item=getattr(b.CuttingParameters,key);core._assert_equal(item.OffsetType,nx.CAM.VerticalPosition.OffsetTypes.Distance,'countersink offset type')
        core._assert_numbers([item.Distance],[value],'countersink offset')
    nc=b.NonCuttingBuilder;plane=nc.TransferClearance.PlaneXform
    core._assert_equal(nc.TransferClearance.ClearanceType,nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane,'countersink clearance mode')
    core._assert_numbers(core._xyz(plane.Origin)+core._xyz(plane.Normal),list(clearance_origin)+[0.,0.,1.],'countersink clearance')
    core._assert_equal(nc.TransferBetweenRegions.Type,nx.CAM.NcmTransfer.TransferTypes.Clearance,'countersink transfer')
    if not b.CollisionCheck or not nc.CollisionCheck:raise core.Unsupported('Countersink collision controls disabled')
    return dict(feature_members=members,attributes=attrs,cycle_type=b.CycleTable.CycleType,actual_model_derived=True,
        diameter=feature['target_diameter_mm'],tip_z_abs_mm=spec['target_tip_z'],cycle_parameters_verified=True,clsf_cycle_verified=False)

def verify_cycle_text(text,spec,core):
    lines=[s.strip() for s in text.splitlines() if s.strip()]
    cycles=[s for s in lines if s.startswith('CYCLE/') and s!='CYCLE/OFF']
    if len(cycles)!=1 or not cycles[0].startswith('CYCLE/DRILL,CSINK,'):raise core.Unsupported('Expected one native CSINK cycle')
    cells=cycles[0].split(',');values={}
    feature=spec['countersink_feature']
    for key,target in [('CSKDIA',feature['target_diameter_mm']),('TLANGL',feature['included_angle_deg']),
                      ('CLEAR',spec['auto_config']['stock_top']),('MMPM',spec['auto_config']['cut_feed'])]:
        if cells.count(key)!=1:raise core.Unsupported('Missing or duplicate CSINK '+key)
        value=float(cells[cells.index(key)+1]);values[key]=value
        if not math.isfinite(value) or abs(value-target)>.00011:raise core.Unsupported('CSINK target mismatch '+key)
    if cells.count('FEDTO') or cells.count('MMPR'):raise core.Unsupported('Unexpected countersink depth/feed semantics')
    matrices=[s for s in lines if s.startswith('MSYS/')]
    if len(matrices)!=1:raise core.Unsupported('Unique CSINK MCS required')
    matrix=[float(x) for x in matrices[0][5:].split(',')]
    if len(matrix)!=9 or not all(math.isfinite(x) for x in matrix):raise core.Unsupported('Invalid CSINK MCS')
    core._assert_numbers(matrix[3:],[1.,0.,0.,0.,1.,0.],'CSINK MCS axes')
    if lines.count('CYCLE/OFF')!=1:raise core.Unsupported('Unique CSINK end required')
    active=lines[lines.index(cycles[0])+1:lines.index('CYCLE/OFF')]
    moves=[s for s in active if s.startswith('GOTO/')]
    if len(moves)!=1 or any(not s.startswith(('GOTO/','PAINT/','$$')) for s in active):raise core.Unsupported('Unqualified CSINK positioning')
    point=[float(x) for x in moves[0][5:].split(',')]
    expected=[spec['hole']['center'][i]-matrix[i] for i in range(3)]
    if len(point)!=3 or not all(math.isfinite(x) for x in point) or any(abs(x-y)>.00011 for x,y in zip(point,expected)):
        raise core.Unsupported('CSINK position differs from actual mouth')
    tip_z=feature['entry_plane_z_mm']-values['CSKDIA']/2/math.tan(math.radians(values['TLANGL']/2))
    core._assert_numbers([tip_z],[spec['target_tip_z']],'CSINK physical tip target')
    return dict(ok=True,command=cycles[0],values=values,tip_z_abs_mm=tip_z,cycle_position=point,
        hole_position_verified=True,production_nc=False,source_process17_equivalent=False)
