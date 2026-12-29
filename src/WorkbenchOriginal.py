"""Bind P4 recipe stages to their exact registered source template. Batch qualification and transactional active-workpiece generation."""
from pathlib import Path
import hashlib,json,math,traceback,time
import WorkbenchP4 as p4

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def register(nx,rows):
    import xc_part_source_native as source
    s=nx.Session.GetSession()
    db=json.loads((Path(source.__file__).parent/'reports/xc534_native_templates.json').read_bytes())
    templates={}
    for row in rows:
        for stage in row['stages']:
            name=stage['template'];sub=stage['subtype']
            if name not in ('ms_cam_hole','ms_cam_frame'):raise ValueError('source outside catalogue')
            entry=db[name]
            entry['source']=str(Path(source.__file__).resolve().parent/entry['source'])
            if entry['sha256']!=stage['native_sha256'] or sub not in entry['subtypes']:raise ValueError('source mismatch')
            templates[name]=entry
    for key,item in templates.items():
        if sha(item['source'])!=item['sha256']:raise ValueError('changed native template '+key)
        if key not in s.CAMSession.GetTemplateTypes():s.CAMSession.AddTemplateType(item['source'])
    for row in rows:
        for stage in row['stages']:
            if stage['subtype']not in s.CAMSession.GetTemplateSubtypes(stage['template'],nx.CAM.CAMSession.ObjectSubtype.Operation):
                raise ValueError('not a native subtype '+stage['subtype'])
    return templates

def create(ctx,nx,row,t,a):
    cam=nx.CAM
    source=a['stage']
    op=ctx['setup'].CAMOperationCollection.Create(ctx['program'],ctx['drill_method']if source['template']=='ms_cam_hole' else ctx['method'],
         ctx['tools'][t['selected_id']],ctx['wp'],source['template'],source['subtype'],cam.OperationCollection.UseDefaultName.FalseValue,a['name'])
    ctx['setup'].SetTemplateStatus([op],False,False)
    for k,v in [('FEATURE',row['feature_id']),('RULE',row['rule']),('SOURCE',source['template']),('SUBTYPE',source['subtype']),
                ('HASH',source['native_sha256']),('STEP',str(a['index']))]:
        op.SetUserAttribute('XC_P4_'+k,-1,v,nx.Update.Option.Now)
    a['nx_type']=type(op).__name__
    return op

def faces(ctx,row):
    return [ctx['info'][tag]for tag in row['face_tags']]

def floor_face(ctx,row):
    ff=[q for q in faces(ctx,row)if q['uf_type']==22 and q['bounds'][5]-q['bounds'][2]<.0001 and q['normal'][2]>.99]
    return min(ff,key=lambda q:q['bounds'][5]) if ff else None

def feeds(b,c,cc,nx):
    b.FeedsBuilder.SpindleRpmToggle=1
    cc._core._value(b.FeedsBuilder,'SpindleRpmBuilder',c['spindle_rpm'])
    b.FeedsBuilder.FeedCutBuilder.Unit=nx.CAM.FeedRateUnit.PerMinute
    cc._core._value(b.FeedsBuilder,'FeedCutBuilder',c['cut_feed'])


def _rounded_slot_seed(row,stage,faces):
    """Choose the lower-right corner of a closed XY rounded rectangular slot.
    The first edge used to depend on NX session tag allocation. Never change
    the chosen template, motion direction, wall selection or offset.
    """
    if (row.get('kind')!='through_slot' or row.get('rule')!='XC-through_slot' or
        row.get('axis')!=[0.,0.,1.] or len(row.get('face_tags',()))!=8 or
        stage.get('subtype')!='PLANAR_PROFILE' or stage.get('template')!='ms_cam_frame'
        or stage.get('native_sha256')!='7879a0d9049da3efd1a699b0e517d930428320a9cf28f9bfefc9a1e7e18c38ce'):
        return
    tags=row['face_tags']
    cyl=[k for k in tags if faces[k]['uf_type']==16]
    walls=[k for k in tags if faces[k]['uf_type']==22]
    if len(cyl)!=4 or len(walls)!=4 or len(set(tags))!=8:return
    if any(abs(abs(faces[k]['direction'][2])-1)>1.e-10 or faces[k]['sense']!=-1 for k in cyl):return
    def mm(v):return round(v,5)
    if len({(mm(faces[k]['bounds'][2]),mm(faces[k]['bounds'][5]))for k in tags})!=1:return
    r=mm(faces[cyl[0]]['radius'])
    if not r>0 or any(mm(faces[k]['radius'])!=r for k in cyl):return
    centers={(mm(faces[k]['point'][0]),mm(faces[k]['point'][1])):k for k in cyl}
    xs=sorted(set(x for x,y in centers));ys=sorted(set(y for x,y in centers))
    if len(centers)!=4 or len(xs)!=2 or len(ys)!=2:return
    x,X=xs;y,Y=ys
    expected={(mm(x-r),y,mm(x-r),Y),(mm(X+r),y,mm(X+r),Y),
              (x,mm(y-r),X,mm(y-r)),(x,mm(Y+r),X,mm(Y+r))}
    def bounds(k):
        return tuple(mm(faces[k]['bounds'][i])for i in (0,1,3,4))
    if {bounds(k)for k in walls}!=expected:return
    for (a,b),k in centers.items():
        rim=(mm(a-r)if a==x else a,mm(b-r)if b==y else b,
             mm(a+r)if a==X else a,mm(b+r)if b==Y else b)
        if bounds(k)!=rim:return
    return centers[X,y]

def rails(b,ctx,row,uf,nx,z,a,ff=None):
    selected={};owners={}
    for tag in ([ff['tag']] if ff else row['face_tags']):
        for edge in ctx['faces'][tag].GetEdges():
            bb=uf.ModlGeneral.AskBoundingBox(edge.Tag)
            if abs(bb[2]-z)<.0001 and abs(bb[5]-z)<.0001:
                selected[edge.Tag]=edge;owners[edge.Tag]=tag
    if not selected:raise ValueError('no contour at '+str(z))
    def key(p):return tuple(round(v,5)for v in (p.X,p.Y,p.Z))
    if not ff:
        first=_rounded_slot_seed(row,a.get('stage',{}),ctx['info'])
        if first is not None and len(selected)==8 and len(set(owners.values()))==8:
            seed,=[k for k in selected if owners[k]==first]
            if all(len(edge.GetVertices())==2 for edge in selected.values()):
                selected={seed:selected[seed],**selected}
    a['boundary_edges']=[int(v) for v in selected]
    while selected:
        ends={}
        for e in selected.values():
            for v in e.GetVertices():ends.setdefault(key(v),[]).append(e)
        if max(map(len,ends.values()))>2:raise ValueError('branched boundary')
        start=next((v for v,ee in ends.items()if len(ee)==1),next(iter(ends)))
        point=start;edges=[]
        while True:
            edge=next((e for e in ends[point]if e.Tag in selected),None)
            if edge is None:break
            edges.append(selected.pop(edge.Tag))
            point=next((key(v) for v in edge.GetVertices()if key(v)!=point),point)
        bs=b.PartBoundary.CreateBoundarySetPlanarMill()
        bs.BoundaryType=nx.CAM.BoundarySet.BoundaryTypes.Closed if start==point else nx.CAM.BoundarySet.BoundaryTypes.Open
        bs.ToolSide=nx.CAM.BoundarySet.ToolSideTypes.InsideOrLeft if point==start else nx.CAM.BoundarySet.ToolSideTypes.OutsideOrRight
        if ff and point==start:
            boxes=[uf.ModlGeneral.AskBoundingBox(e.Tag)for e in edges]
            exterior=all(abs(fn(bb[j]for bb in boxes)-ff['bounds'][j])<.0001 for j,fn in [(0,min),(1,min),(3,max),(4,max)])
            bs.ToolSide=nx.CAM.BoundarySet.ToolSideTypes.InsideOrLeft if exterior else nx.CAM.BoundarySet.ToolSideTypes.OutsideOrRight
            a.setdefault('sides',[]).append(str(bs.ToolSide))
        bs.ToolPosition=nx.CAM.BoundarySet.ToolPositionTypes.Contact
        mat=nx.Matrix3x3();mat.Xx=mat.Yy=mat.Zz=1.
        bs.AppendCurves(edges,nx.Point3d(*start),mat)
        if row['kind']=='right_angle_v_slot':
            bs.ToolPosition=nx.CAM.BoundarySet.ToolPositionTypes.On
        elif point!=start:
            # Project the face normal onto the left normal of the oriented chain.
            edge=edges[0];last=next(key(v)for v in edge.GetVertices()if key(v)!=start)
            n=ctx['info'][owners[edge.Tag]]['normal']
            score=(last[0]-start[0])*n[1]-(last[1]-start[1])*n[0]
            if abs(score)<1.e-7:raise ValueError('ambiguous open cutting side')
            bs.ToolSide=nx.CAM.BoundarySet.ToolSideTypes.InsideOrLeft if score>0 else nx.CAM.BoundarySet.ToolSideTypes.OutsideOrRight
            a.setdefault('sides',[]).append(str(bs.ToolSide))
        b.PartBoundary.BoundaryList.Append(bs)

def neck_boundary(b,ctx,nx,row,uf,z,dia,a):
    """Close the two parallel neck edges at their common endpoints for pocket pre-clearing."""
    points=set()
    for tag in row['face_tags']:
        for edge in ctx['faces'][tag].GetEdges():
            bb=uf.ModlGeneral.AskBoundingBox(edge.Tag)
            if max(abs(bb[k]-z)for k in (2,5))>.0001:continue
            for v in edge.GetVertices():points.add((round(v.X,6),round(v.Y,6)))
    xs=sorted(set(p[0]for p in points));ys=sorted(set(p[1]for p in points))
    if not (len(points)==4 and len(xs)==len(ys)==2):raise ValueError('unbounded neck')
    if min(xs[1]-xs[0],ys[1]-ys[0])<dia+.01:raise ValueError('neck clearance')
    vs=[nx.Point3d(xs[i],ys[j],float(z)) for i,j in ((0,0),(1,0),(1,1),(0,1))]
    edges=[ctx['part'].Curves.CreateLine(vs[i],vs[(i+1)%4]) for i in range(4)]
    for edge in edges:edge.Blank()
    a['neck_mm']=[xs,ys,z]
    bs=b.PartBoundary.CreateBoundarySetPlanarMill()
    bs.BoundaryType=nx.CAM.BoundarySet.BoundaryTypes.Closed
    bs.ToolSide=nx.CAM.BoundarySet.ToolSideTypes.InsideOrLeft
    mat=nx.Matrix3x3();mat.Xx=mat.Yy=mat.Zz=1.
    bs.AppendCurves(edges,vs[0],mat)
    b.PartBoundary.BoundaryList.Append(bs)

def slot_levels(row,fs,box):
    t=row['undercut_tool']
    d=t['dimensions_mm'];fl=d['FL']
    if not all(math.isfinite(v) and v>0 for v in (d['D'],fl,t['shank'])):raise ValueError('invalid T tool')
    fixed=[f for f in fs if abs(f['normal'][0])>.9999]
    if len(fixed)!=4:raise ValueError('T slot needs two straight wall pairs')
    bottom=min(q['bounds'][2]for q in fixed)
    lower=sorted([q['bounds'] for q in fixed if abs(q['bounds'][2]-bottom)<.001])
    top=sorted([q['bounds']for q in fixed if q['bounds'][2]>bottom+.001])
    if len(lower)!=2 or len(top)!=2:raise ValueError('ambiguous T slot')
    if any(abs(z[1]-box[1])>.001 or abs(z[4]-box[4])>.001 for z in lower+top):raise ValueError('closed T slot ends')
    h=lower[0][5]-bottom
    if abs(h+bottom-lower[1][5])>.001 or fl>h or h<=0:raise ValueError('T tool cutting height')
    offsets=[lower[0][0]+d['D']/2,lower[1][0]-d['D']/2]
    if offsets[1]<offsets[0] or offsets[0]-t['shank']/2<=top[0][0] or offsets[1]+t['shank']/2>=top[1][0]:
        raise ValueError('T tool is outside neck clearance')
    if t.get('catalog_code'):
        if (max(top[0][0]-lower[0][0],lower[1][0]-top[1][0])>t['max_radial_mm']+1.e-6
                or box[5]-bottom>=t['stickout']):raise ValueError('T 刀切深或可达性不足')
    count=int(math.ceil(h/fl))
    zs=[bottom+(h-fl)*i/max(count-1,1) for i in range(count)]
    return [dict(slot=True,x=x[0],side=j,z=z,lo=box[1]-d['D']*1.25,hi=box[4]+d['D']*1.25,tool=t)
            for z in reversed(zs)for j,x in enumerate(lower)]

def ring_boundary(b,ctx,nx,zone):
    import complex_cam as cc
    x,y,z,r=zone['cx'],zone['cy'],zone['z'],zone['radius']
    circle=ctx['part'].Curves.CreateArc(nx.Point3d(x,y,z),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.),r,0.,2*math.pi)
    circle.Blank()
    bs=b.PartBoundary.CreateBoundarySetPlanarMill()
    bs.BoundaryType=nx.CAM.BoundarySet.BoundaryTypes.Closed
    mat=nx.Matrix3x3();mat.Xx=mat.Yy=mat.Zz=1.
    bs.AppendCurves([circle],nx.Point3d(x+r,y,z),mat)
    bs.ToolSide=nx.CAM.BoundarySet.ToolSideTypes.OutsideOrRight if zone.get("external") else nx.CAM.BoundarySet.ToolSideTypes.InsideOrLeft
    bs.ToolPosition=nx.CAM.BoundarySet.ToolPositionTypes.Contact
    b.PartBoundary.BoundaryList.Append(bs)
def ring_entry(b,nx,zone):
    import complex_cam as cc
    r=zone['radius']
    for nm in ('EngageClosedAreaBuilder','EngageInitialClosedBuilder','EngageOpenAreaBuilder','EngageInitialOpenBuilder','RetractAreaBuilder','RetractFinalBuilder'):
        e=getattr(b.NonCuttingBuilder,nm)
        e.EngRetType=nx.CAM.NcmPlanarEngRetBuilder.EngRetTypes.Arc
        e.ArcAngle=90.
        e.StartAtArcCenter=True
        reach=18. if zone.get('external') else r-zone['tool']['dimensions_mm']['D']/2
        cc._core._length_value(e,'RadiusBuilder',reach,nx.CAM,True)
        e.UseEffectDist=False
        e.UseMaxWidth=False
        cc._core._length_value(e,'MinClearanceBuilder',0.,nx.CAM,True)
        e.SwingAngle=90.
        e.RampAngle=0.
        e.IgnoreBlankOnTrimSide=False
        cc._core._length_value(e,'LengthBuilder',reach,nx.CAM,True)
        cc._core._length_value(e,'HeightBuilder',0.,nx.CAM,True)

def side_profile(b,ctx,nx,zone):
    p=nx.Point3d(zone['x'],zone['lo'],zone['z'])
    end=nx.Point3d(zone['x'],zone['hi'],zone['z'])
    line=ctx['part'].Curves.CreateLine(p,end)
    line.Blank()
    bs=b.PartBoundary.CreateBoundarySetPlanarMill()
    bs.BoundaryType=nx.CAM.BoundarySet.BoundaryTypes.Open
    mat=nx.Matrix3x3();mat.Xx=mat.Yy=mat.Zz=1.
    bs.AppendCurves([line],p,mat)
    bs.ToolSide=nx.CAM.BoundarySet.ToolSideTypes.InsideOrLeft if zone['side']==1 else nx.CAM.BoundarySet.ToolSideTypes.OutsideOrRight
    bs.ToolPosition=nx.CAM.BoundarySet.ToolPositionTypes.Contact
    b.PartBoundary.BoundaryList.Append(bs)

def mill(ctx,nx,row,t,a):
    import complex_cam as cc
    sub=a['stage']['subtype']
    part=ctx['part'];cam=nx.CAM;uf=nx.UF.UFSession.GetUFSession()
    c=dict(ctx['cfg']);setup=ctx['setup'];oc=setup.CAMOperationCollection
    op=create(ctx,nx,row,t,a)
    tags=row['face_tags']
    selected=[ctx['faces'][k] for k in tags]
    fs=faces(ctx,row)
    axis=[0.,0.,1.]
    top=ctx['bounds'][5]+c['stock_top']
    def plane(z):return part.Planes.CreatePlane(nx.Point3d(0.,0.,z),nx.Vector3d(*axis),nx.SmartObject.UpdateOption.WithinModeling)
    direction=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(*axis),nx.SmartObject.UpdateOption.WithinModeling)
    dia=t['dimensions_mm']['D'];c['stepover']=min(c['stepover'],dia*.38)
    c['surface_stepover']=min(c['surface_stepover'],dia*.18)
    shallow=a['nx_type']=='SurfaceContour'
    planar=a['nx_type']=='PlanarMilling'
    mode='rough' if a['nx_type']=='CavityMilling'else 'steep_finish'
    spec=dict(kind=mode,stock=0.,stepdown=min(c['depth_per_cut'],dia*.38),auxiliary_geometry={},
              finish_region=dict(area_containment='all',overlap_angle_degrees=2.))
    if row['kind'] in ('tapered_through_bore','tapered_blind_bore') and ctx.get('dense_stock'):
        if sub=='CAVITY_ROUGH':spec['stock']=min(.12,c['finish_allowance'])
        elif sub in ('ZLEVEL_FINISH','FIXED_CONTOUR'):
            spec['stepdown']=min(spec['stepdown'],.15)
            c['tolerance']=min(c['tolerance'],.001)
            c['surface_stepover']=min(c['surface_stepover'],.16)
            c['finish_stepdown']=min(c['finish_stepdown'],.15)
    if row['kind']=='freeform_region' and ctx.get('dense_stock'):
        c['surface_stepover']=min(c['surface_stepover'],0.125)
        if sub=='CAVITY_ROUGH':spec['stock']=min(0.12,c['finish_allowance'])
        else:
            spec['stepdown']=min(spec['stepdown'],0.1)
            c['tolerance']=min(c['tolerance'],0.0005)
            c['finish_stepdown']=min(c['finish_stepdown'],0.1)
    ff=floor_face(ctx,row)
    if sub in ('ZLEVEL_ROUGH','ZLEVEL_FINISH','CONVEX_SIDE_FACE'):c['steep_angle']=5.
    with cc._core._builder(oc.CreateBuilder(op))as b:
        a['builder']=type(b).__name__
        if shallow:
            if sub=='CONTOUR_PROFILE' and row['kind'] in ('dovetail_slot','internal_radial_groove'):
                if ff is None:raise ValueError('contour requires a horizontal floor')
                walls=[ctx['faces'][f['tag']]for f in fs if abs(f['normal'][2])<.99]
                if not walls:raise ValueError('missing profile wall')
                b.DriveMethod=cam.SurfaceContourBuilder.DriveMethodTypes.ContourProfile
                cc._core._geometry_binding(b,'PartGeometry',[ctx['body']])
                cc._core._geometry(b,'CutAreaGeometry',[ctx['faces'][ff['tag']]],0.,c['surface_tolerance'])
                cc._core._geometry(b,'WallGeometry',walls,0.,c['surface_tolerance'])
                if b.ToolAxisFixed is None:b.ToolAxisVariable.ToolAxisType=cam.ToolAxisVariable.Types.Fixed
                else:
                    b.ToolAxisFixed.ToolAxisType=cam.ToolAxisFixed.Types.Fixed
                    b.ToolAxisFixed.Vector=direction
                b.DmCmBuilder.FollowWallBottom=True
                feeds(b,c,cc,nx)
            elif b.ToolAxisFixed is None:
                b.DriveMethod=cam.SurfaceContourBuilder.DriveMethodTypes.AreaMilling
                cc._core._geometry_binding(b,'PartGeometry',[ctx['body']])
                cc._core._geometry(b,'CutAreaGeometry',selected,0.,c['surface_tolerance'])
                b.ToolAxisVariable.ToolAxisType=cam.ToolAxisVariable.Types.Fixed
                feeds(b,c,cc,nx)
            else:cc._configure_shallow(b,spec,selected,ctx['body'],nx,c,direction,plane,[0.,0.,top+c['clearance']])
        elif planar:
            feeds(b,c,cc,nx)
            a['floor']=ff['bounds'][5] if ff else min(x['bounds'][2]for x in fs)
            neck=row['kind'] in ('t_slot','dovetail_slot') and sub=='PLANAR_MILL'
            v_entry=row['kind']=='right_angle_v_slot' and sub=='PLANAR_PROFILE'
            slot=a.get('side_profile')
            if slot:
                a['floor']=slot['z']
                if slot.get('ring'):ring_boundary(b,ctx,nx,slot)
                else:side_profile(b,ctx,nx,slot)
            elif v_entry:
                if len(fs)!=2 or t['sourcekind']!='ball':raise ValueError('V entry geometry')
                if any(abs(abs(q['normal'][2])-math.sqrt(.5))>.0001 for q in fs):raise ValueError('V slope mismatch')
                rails(b,ctx,row,uf,nx,a['floor'],a)
                # A pre-cut must also clear the inclined flanks during the lateral profile lead-in.
                lift=(math.sqrt(2.)+1.)*dia/2+.15
                if a['floor']+lift>=min(x['bounds'][5]for x in fs):raise ValueError('insufficient pre-cut depth')
                a['floor']+=lift
            elif neck:
                z=max(x['bounds'][5]for x in fs)
                neck_boundary(b,ctx,nx,row,uf,z,dia,a)
            elif ff:
                a['boundary_face']=ff['tag']
                rails(b,ctx,row,uf,nx,a['floor'],a,ff)
                if row['kind']=='single_island_floor' and len(a.get('sides',[]))<2:raise ValueError('missing island')
                if row['kind']=='multi_island_floor':
                    count=row['dimensions']['island_count']
                    left=str(cam.BoundarySet.ToolSideTypes.InsideOrLeft)
                    right=str(cam.BoundarySet.ToolSideTypes.OutsideOrRight)
                    if (ff['tag']!=row['dimensions']['seed_face_tags'][0] or
                        sorted(a['boundary_edges'])!=sorted(ff['edge_tags']) or
                        sorted(a.get('sides',[]))!=sorted([left]+count*[right]) or
                        dia>=row['dimensions']['opening_mm']):
                        raise ValueError('多岛加工边界、刀具或岛保护方向不符')
            else:rails(b,ctx,row,uf,nx,max(x['bounds'][5] for x in fs),a)
            b.ToolAxisFix.ToolAxisType=cam.ToolAxisFixed.Types.Fixed;b.ToolAxisFix.Vector=direction
            b.Geometry.AutoWallSelection=False
            b.Geometry.FloorPlane=plane(a['floor'])
            b.NonCuttingBuilder.ClearanceBuilder.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
            b.NonCuttingBuilder.ClearanceBuilder.PlaneXform=plane(top+c['clearance'])
            if ff and not slot:
                cc._template_floor_engage(b,nx,configure=True)
            cc._floor_levels(b,nx,c,configure=True)
            if sub!='PLANAR_FLOOR' and not slot:
                b.CutLevel.CutLevelType=cam.CutLevelPlanar.Types.Constant
                cc._core._length_value(b.CutLevel,'CommonDepth',spec['stepdown'],cam)
                cc._core._length_value(b.CutParameters,'BlankDistance',top-a['floor'],cam)
            b.CutParameters.FloorSameAsPartStock=False
            for key in ('PartStock','PartStockOffset','WallStock','FloorStock'):
                cc._core._length_value(b.CutParameters,key,0.,cam)
            b.BndStepover.StepoverType=cam.StepoverBuilder.StepoverTypes.Constant
            cc._core._length_value(b.BndStepover,'DistanceBuilder',c['stepover'],cam,True)
            b.CutPattern.CutPattern=cam.CutPatternBuilder.Types.Profile if slot or sub in ('FINISH_WALLS','PLANAR_PROFILE') else cam.CutPatternBuilder.Types.ZigZag
        elif a['nx_type']=='FaceMilling':
            if not ff:raise ValueError('missing planar top')
            cc._core._geometry_binding(b,'PartGeometry',[ctx['body']])
            area=[ctx['faces'][ff['tag']]]
            seeds=row['dimensions'].get('seed_face_tags',[])
            if sub=='FACE_TOP' and row['kind']=='boss_or_top_plane' and len(seeds)>=3 and tags==seeds:
                if not all(abs(f['bounds'][2]-ctx['bounds'][5])<1.e-6 and f['normal'][2]>.999999 for f in fs):
                    raise ValueError('同高岛顶的法向或标高不一致')
                area=selected
            cc._core._geometry(b,'CutAreaGeometry',area,0.,c['tolerance'])
            feeds(b,c,cc,nx)
        else:
            cc._configure_contour(b,spec,selected,ctx['body'],nx,c,direction,plane(top+c['clearance']),plane(top))
        if getattr(b,'CheckGeometry',None) is not None:
            cc._core._geometry_binding(b,'CheckGeometry',ctx['fixtures'])
            if getattr(b.CutParameters,'CheckStock',None):b.CutParameters.CheckStock.InheritanceStatus=False;b.CutParameters.CheckStock.Value=0.
        if planar and slot and slot.get('ring'):ring_entry(b,nx,slot)
        if planar:cc._planar_mill_ramps(b.NonCuttingBuilder,cam,configure=True)
        cc._core._commit(b)
    if planar:
        xf=uf.So.CreateXformDoubles(part.Tag,nx.UF.So.UpdateOption.DONT_UPDATE,[0.,0.,a['floor']],[1.,0.,0.],[0.,1.,0.],1.)
        uf.Param.SetTagValue(op.Tag,3007,xf)
        if uf.Param.AskTagValue(op.Tag,3007)!=xf:raise ValueError('floor identity')
        uf.Param.SetDoubleValue(op.Tag,264,0.);uf.Param.SetDoubleValue(op.Tag,265,0.)
    elif shallow:cc._shallow_native_controls(op,uf,True)
    elif a['nx_type']!='FaceMilling':cc._contour_transfer(op,spec,uf,True)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        if planar or a['nx_type']=='CavityMilling':
            cc._planar_mill_ramps(b.NonCuttingBuilder,cam)
        if planar:
            a['boundary_count']=b.PartBoundary.BoundaryList.Length
            if ff and not slot:
                cc._template_floor_engage(b,nx)
        else:a['cutarea']=cc._core._tags(b.CutAreaGeometry)
        if ctx.get('island_floors'):
            if planar and a['boundary_count']!=1+row['dimensions']['island_count']:
                raise ValueError('多岛工序提交后边界数量不一致')
            if not planar and sorted(a['cutarea'])!=sorted(tags):
                raise ValueError('同高岛顶或型腔区域提交后不一致')
    return op

def orient(ctx,nx,seg,a):
    """Keep the parent WORKPIECE for continuous IPW across local drilling orientations."""
    import complex_cam as cc
    axis=list(map(float,seg['axis']))
    reuse=seg.get('backing')
    if reuse and 'xc_program_root' in ctx:
        import WorkbenchStations as stations
        ctx=dict(ctx,program=stations.select(ctx,nx,reuse))
    if axis[2]>.999999:return ctx
    if reuse:
        frame=(tuple(reuse),tuple(axis))
        a['setup_axis']=axis
        if frame in ctx.get('index_frames',{}):return dict(ctx,wp=ctx['index_frames'][frame])
    u,v=p4.axes(axis)
    setup=ctx['setup'];g=setup.CAMGroupCollection;cam=nx.CAM;part=ctx['part']
    def make(parent,sub):
        node=g.CreateGeometry(parent,'mill_planar',sub,cam.NCGroupCollection.UseDefaultName.FalseValue,a['name']+'_'+sub)
        setup.SetTemplateStatus([node],False,False);return node
    mcs=make(ctx['wp'],'MCS')
    origin=seg.get('local_origin',[0.,0.,0.])
    cs=part.CoordinateSystems.CreateCoordinateSystem(nx.Point3d(*origin),nx.Vector3d(*u),nx.Vector3d(*v))
    high=sum(ctx['bounds'][j+(3 if t>0 else 0)]*t for j,t in enumerate(axis))+ctx['cfg']['stock_top']+ctx['cfg']['clearance']
    pl=part.Planes.CreatePlane(nx.Point3d(*(t*high for t in axis)),nx.Vector3d(*axis),nx.SmartObject.UpdateOption.AfterModeling)
    with cc._core._builder(g.CreateMillOrientGeomBuilder(mcs))as b:
        b.McsLocationMode=cam.OrientGeomBuilder.McsLocationModes.Specify
        b.Mcs,b.Rcs,b.LinkRcsToMcs=cs,cs,True
        b.SetCsysPurposeMode(cam.OrientGeomBuilder.CsysPurposeModes.Local)
        b.SetToolAxisMode(cam.OrientGeomBuilder.ToolAxisModes.PositiveZOfMcs)
        b.TransferClearanceBuilder.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
        b.TransferClearanceBuilder.PlaneXform=pl
        cc._core._commit(b)
    a['setup_axis']=axis
    if reuse:ctx.setdefault('index_frames',{})[frame]=mcs
    return dict(ctx,wp=mcs)

def inclined_segment(row,seg,sub):
    """Use the extreme axial span of an elliptical opening, measured along the hole axis."""
    dim=row['dimensions']
    x,y,z=seg['axis']
    if not (.001<z<.99999 and abs(x*x+y*y+z*z-1.)<1.e-6):raise ValueError('non-oblique opening')
    if sub not in ('SPOT_FACING','DRILLING'):raise ValueError('unsupported inclined cycle')
    lift=.5*seg['diameter']*math.hypot(x,y)/z
    through=row['kind']=='inclined_through_bore'
    full=seg['depth']+lift*(2 if through else 1)
    if abs(dim['nx_envelope_mm']-full)>.001:raise ValueError('axial extent mismatch')
    c=[v+lift*axis for v,axis in zip(seg['center'],seg['axis'])]
    depth=full if sub=='DRILLING' else 2*lift+min(1.,seg['depth']*.15)
    if depth>full+.001:raise ValueError('spot enters bottom')
    return dict(seg,center=c,depth=depth,projected_rim=True)

def inclined_rim(ctx,nx,row,seg,uf):
    """Associative CAM-only circular section normal to an elliptic bore. Keep the target solid intact."""
    part=ctx['part']
    dim=row['dimensions']
    axis=seg['axis']
    for key in ('entry_face_tag','exit_face_tag'):
        if not dim.get(key):continue
        face=ctx['info'][dim[key]]
        if face['uf_type']!=22 or abs(face['normal'][2])<.999999:raise ValueError('non-horizontal bore opening')
    cyl=ctx['info'][seg['face_tag']]
    if cyl['uf_type']!=16 or abs(sum(a*b for a,b in zip(cyl['direction'],axis)))<.99999:raise ValueError('bore axis mismatch')
    u,v=p4.axes(axis)
    center=nx.Point3d(*seg['center'])
    arc=part.Curves.CreateArc(center,nx.Vector3d(*u),nx.Vector3d(*v),seg['diameter']/2,0.,2*math.pi)
    bp=part.Features.CreateBoundedPlaneBuilder(None)
    try:
        rule=part.ScRuleFactory.CreateRuleCurveDumb([arc])
        bp.BoundingCurves.AddToSection([rule],arc,None,None,center,nx.Section.Mode.Create,False)
        feat=bp.CommitFeature()
    finally:bp.Destroy()
    sheet,=feat.GetBodies()
    if not sheet.IsSheetBody:raise ValueError('invalid datum sheet')
    sheet.SetName('XC_CAM_SECTION')
    sheet.SetUserAttribute('XC_P4_FEATURE',-1,row['feature_id'],nx.Update.Option.Now)
    edge,=sheet.GetEdges()
    if str(edge.SolidEdgeType)!='2':raise ValueError('noncircular setup rim')
    sheet.Blank();arc.Blank()
    return edge

def legacy(ctx,nx,row,t,a,seg):
    import complex_cam as cc,xc_hole_source_native as hole
    uf=nx.UF.UFSession.GetUFSession();part=ctx['part'];s=nx.Session.GetSession()
    if 'ptp'not in ctx:ctx['ptp']=hole.Legacy450(s)
    ptp=ctx['ptp'];oc=ctx['setup'].CAMOperationCollection;c=ctx['cfg']
    op=create(orient(ctx,nx,seg,a),nx,row,t,a)
    axis=list(map(float,seg['axis']));center=seg['center']
    edges=[e for e in ctx['faces'][seg.get('rim',seg['face_tag'])].GetEdges()if str(e.SolidEdgeType)=='2']
    def is_rim(e):
        bb=uf.ModlGeneral.AskBoundingBox(e.Tag)
        return max(abs((bb[i]+bb[i+3])/2-center[i]) for i in range(3))<.001
    edges=[e for e in edges if is_rim(e)]
    if seg.get('projected_rim'):
        edge=inclined_rim(ctx,nx,row,seg,uf)
        edges=[edge]
        a['rim_basis']='normal section of inclined bore'
    if len(edges)!=1:raise ValueError('nonunique rim '+str(len(edges)))
    def plane(z):return part.Planes.CreatePlane(nx.Point3d(*center[:2],float(z)),nx.Vector3d(*axis),nx.SmartObject.UpdateOption.WithinModeling)
    with cc._core._builder(oc.CreatePointToPointBuilder(op))as b:
        feeds(b,c,cc,nx)
        b.TopSurface.SurfaceOption=nx.CAM.DrillSurfaceBuilder.SurfaceType.Plane;b.TopSurface.Surface=plane(center[2])
        cc._core._commit(b)
    rec=ptp.read(int(op.Tag));a['cycle']=rec['ints'][13]
    rec['ints'][14]=1;rec['doubles'][18]=seg.get('countersink_diameter',seg['depth'])
    ptp.write(rec)
    ptp.bind_edges(op,edges,part,nx,uf)
    a['segment']=seg
    return op

LEGACY=('DRILLING','COUNTERBORING','BORING','SPOT_DRILLING','SPOT_FACING','COUNTERSINKING')

def envelope(d,depth,role,angle=None):
    reach=math.ceil(depth+2)
    name='TEST_'+role+'_'+('%g'%d).replace('.','p')+'_'+str(reach)
    return dict(name=name,source='reference geometry only',selected_id='virtual:'+name,
        dimensions_mm=dict(D=d,R=0.,FL=float(reach),L=float(max(75,reach+30))),shank=d,teeth=2,stickout=float(reach+4),
        sourcekind='drill' if angle else 'long',point_angle=angle,inventory='VIRTUAL_TEST',
        builder='CreateDrillStdToolBuilder' if angle else 'CreateMillToolBuilder')

def groove_targets(row,fs,box,t):
    """One planar pass per axial station using an already bound T tool with radial entry."""
    d=t['dimensions_mm'];fl=d['FL']
    if not all(math.isfinite(v) and v>0 for v in (d['D'],fl,t['shank'])):raise ValueError('invalid groove tool')
    ring=row['kind']=='internal_radial_groove'
    walls=[q for q in fs if q['uf_type']==16]
    if not walls:raise ValueError('no circular wall')
    wall=min(walls,key=lambda q:q['bounds'][3]-q['bounds'][0])
    cyl=wall['bounds']
    cx,cy=(cyl[0]+cyl[3])/2,(cyl[1]+cyl[4])/2
    rad=(cyl[3]-cyl[0])/2
    if abs((cyl[4]-cyl[1])/2-rad)>.001:raise ValueError('not a full cylinder')
    if ring:
        if abs(row['dimensions']['outer_diameter_mm']-rad*2)>.001:raise ValueError('shaft diameter')
        access=row['dimensions']['inner_diameter_mm']/2
        if d['D']/2>=access or rad-d['D']/2+t['shank']/2>=access:raise ValueError('ring clearance')
    else:
        width=max(q['bounds'][3]for q in fs)-cyl[3]
        if (d['D']-t['shank'])/2<=width:raise ValueError('arbor clearance')
    height=cyl[5]-cyl[2]
    if height<fl or height<=0:raise ValueError('groove below flute width')
    count=math.ceil(height/fl)
    return [dict(ring=True,external=not ring,cx=cx,cy=cy,radius=rad,
                z=cyl[2]+(height-fl)*i/max(count-1,1),tool=t)for i in reversed(range(count))]

def verified_sink(row,segs,proofs):
    """A full round entrance and a single through segment, in the active setup."""
    if (row['kind']!='countersunk_through_bore' or row.get('thread') or len(segs)!=1 or
        [s['subtype'] for s in row['stages']]!=['DRILLING','COUNTERSINKING']):return
    d=proofs.get(frozenset(row['face_tags']))
    z=segs[0]
    if (d and d['access_axis']==[0,0,1] and list(z['axis'])==d['access_axis'] and
        [z['face_tag']]==d['seed_face_tags'] and math.dist(z['center'],d['entry_center_mm'])<1.e-6 and
        abs(d['diameter_mm']-z['diameter'])<1.e-6 and abs(d['depth_mm']-z['depth'])<1.e-6 and
        abs(d['point_angle_deg']-90.)<1.e-6):return d


def prepare(r,rows):
    import xc_hole_tools as ht
    import WorkbenchCatalogCutters as cat
    refs=r['process_lookup']['tool_library']
    catalog=ht.catalog(refs['path'])
    if catalog['sha256']!=refs['sha256']:raise ValueError('V9 drill SHA changed')
    mills=p4.mills(refs)
    preview=dict(info={f['tag']:f for f in r['analysis']['faces']})
    extra=[]
    import WorkbenchAccess as access
    indexed,_=access.resolve(r,refs,r['process_lookup'].get('context'))
    sinks={}
    if (refs.get('sha256')==cat.V9 and r['analysis'].get('edges') and r['analysis'].get('units')=='mm'
            and any(it['kind']=='countersunk_through_bore' for it in rows)):
        from xc_multiview import sink_groups
        from xc_nx_regions import Body
        sinks={frozenset(ts):d for k,ts,d in sink_groups(Body(r['analysis'])) if k=='mv_sink_through'}
    for i,row in enumerate(rows,1):
        segs=p4.cylinders(preview,row)
        row.update(segments=segs,native=[])
        modern=cat.route(refs,row,segs)
        sink=verified_sink(row,segs,sinks)
        axial=None if modern else cat.axial_pair(refs,row,segs,catalog,mills)
        if row['kind'] in access.TYPES:
            pick=indexed[row['feature_id']]
            if row['axis']!=pick['axis'] or [s['subtype']for s in row['stages']]!=access.CHAIN:
                raise ValueError('定轴方向或孔工序已变化')
            segs[0].update(center=pick['center'],axis=pick['axis'],backing=list(pick['plate']))
            axial=pick['tools']
        if row['kind']=='cone_bottom_bore':
            axial=cat.cone_pair(refs,row,segs,catalog,preview['info'])
            if refs.get('sha256')==cat.V9 and not axial and [s['subtype'] for s in row['stages']]==['SPOT_DRILLING','DRILLING']:
                raise ValueError('锥底孔与刀库中的钻尖角、刀径或刃长不匹配，已停止')
        if row['kind']=='t_slot' and refs.get('sha256')==cat.V9:
            row['undercut_tool']=cat.spec('899840')
        for j,stage in enumerate(row['stages'],1):
            sub=stage['subtype']
            a=dict(name='SRC_%03d_%02d'%(i,j),stage=stage,index=j,attempts=[],status='PENDING')
            row['native'].append(a)
            tools=row['tools'][:2]
            if sub in ('REST_MILLING','FINISH_WALLS','PLANAR_FLOOR','PLANAR_PROFILE','ZLEVEL_FINISH','CONVEX_SIDE_FACE'):tools=list(reversed(tools))
            if row['kind']=='tapered_through_bore' and sub=='HOLE_MILLING':
                d=row['dimensions'];dia=d['exit_diameter_mm'];height=d['depth_mm']
                tag,=d['seed_face_tags']
                q=preview['info'][tag]
                z=q['bounds'][5]
                candidates=[t for t in mills if t['sourcekind']=='flat' and t['dimensions_mm']['D']<dia-.01
                             and t['dimensions_mm']['FL']>=height+.01]
                if not (q['uf_type']==17 and d['entry_diameter_mm']>dia>0. and abs(z-q['bounds'][2]-height)<.001 and candidates):
                    a['planning_error']='no verified coaxial tapered pilot'
                    a['choices']=tools
                else:
                    a['passage']=dict(face_tag=tag,center=d['center_xy_mm']+[z],axis=[0.,0.,1.],depth=height,diameter=dia,taper_pilot=True)
                    a['choices']=sorted(candidates,key=lambda t:abs(t['dimensions_mm']['D']-.65*dia))[:2]
                    extra.append(dict(kind='tool',tools=a['choices']))
            elif row['kind']=='internal_radial_groove' and sub=='HOLE_MILLING':
                links=[z for z in rows if z.get('shared_groove') in row['face_tags']]
                if len(links)==1:
                    a['passage']=p4.cylinders(preview,links[0])[0]
                    a['choices']=links[0]['tools'][:1]
            elif row['kind'] in ('dovetail_slot','internal_radial_groove') and sub=='CONTOUR_PROFILE':
                import WorkbenchP4Profile as profile
                try:
                    a['targets']=profile.targets(row,faces(preview,row),r['analysis']['bounds'],groove_targets)
                    extra.append(dict(kind='tool',tools=[a['targets'][0]['tool']]))
                except (ValueError,KeyError) as exc:a['planning_error']=str(exc)
            elif row['kind']=='internal_radial_groove' and sub=='PLANAR_PROFILE':
                try:a['targets']=groove_targets(row,faces(preview,row),r['analysis']['bounds'],tools[0])
                except ValueError as exc:a['planning_error']=str(exc)
            elif row['kind']=='single_island_floor' and sub in ('PLANAR_PROFILE','PLANAR_FLOOR') and len([f for f in faces(preview,row)if f['uf_type']==16])==2:
                fs=faces(preview,row)
                small=min([f for f in fs if f['uf_type']==16],key=lambda f:f['bounds'][3]-f['bounds'][0])
                if small['bounds'][5]<r['analysis']['bounds'][5]-.001 and floor_face(preview,row):
                    tool=p4.special('internal_radial_groove')
                    extra.append(dict(kind='tool',tools=[tool]))
                    try:
                        z=groove_targets(row,fs,r['analysis']['bounds'],tool)
                        a['targets']=z[-1:] if sub=='PLANAR_FLOOR' else z
                    except ValueError as exc:a['planning_error']=str(exc)
                else:a['choices']=tools
            elif sub=='FINISH_WALLS' and row['kind']=='t_slot':
                try:a['targets']=slot_levels(row,faces(preview,row),r['analysis']['bounds'])
                except ValueError as exc:a['planning_error']=str(exc)
            elif sub in LEGACY and segs:
                # A source step may span several shoulders. One operation and readback per level.
                smallest=min(segs,key=lambda x:x['diameter'])
                if sub in ('COUNTERBORING','BORING'):
                    levels=[dict(z) for z in segs if z['diameter']>smallest['diameter']+.001]
                    if not levels:levels=[dict(segs[0])]
                else:levels=[dict(smallest)]
                for li,z in enumerate(levels):
                    if row['kind'] in ('inclined_blind_bore','inclined_through_bore'):
                        z=inclined_segment(row,z,sub)
                    d=z['diameter']
                    role=sub
                    h=z['depth']
                    if sub=='DRILLING' and row['kind']=='countersunk_through_bore':
                        z['rim']=row['dimensions']['cone_face_tags'][0]
                    if sub=='DRILLING' and len(segs)>1 and z['axis'][2]>.999:
                        h=z['depth']+(segs[0]['center'][2]-z['center'][2])
                        z.update(center=segs[0]['center'],rim=segs[0]['face_tag'],depth=h)
                    if sub=='SPOT_DRILLING':
                        z['depth']=min(1.,h*.2);d=min(4.,d)
                        t=envelope(d,5.,'SPOT',90.)
                    elif sub=='COUNTERSINKING':
                        cone=preview['info'][row['dimensions']['cone_face_tags'][0]]
                        height=cone['bounds'][5]-cone['bounds'][2]
                        diameter=cone['bounds'][3]-cone['bounds'][0]
                        angle=math.degrees(2*math.atan((diameter-d)/2/height))
                        z['countersink_diameter']=diameter
                        z['angle']=angle
                        z['depth']=height*diameter/(diameter-d)
                        z['rim']=cone['tag'];t=envelope(diameter+1.,z['depth']+2.,'CSK',angle)
                    else:
                        if sub=='COUNTERBORING' and any(k['subtype']=='BORING' for k in row['stages']):d-=.2
                        if sub=='SPOT_FACING' and not z.get('projected_rim'):z['depth']=min(1.,h*.15)
                        through='through'in row['kind'] and sub=='DRILLING'
                        actual=next((v for v in catalog['tools'] if v['family']=='drill' and not v.get('reasons') and abs(v['dimensions_mm']['D']-d)<.0001
                                     and v['dimensions_mm']['FL']>h+d and v['fields']['2B8']['value']==2),None)
                        if actual and through and not modern:
                            angle=actual['fields']['230']['value']
                            t=dict(actual,sourcekind='drill',point_angle=angle)
                            z['depth']+=d/2/math.tan(math.radians(angle/2))
                        else:
                            t=next((v for v in mills if v['sourcekind']=='flat' and abs(v['dimensions_mm']['D']-d)<.0001
                                and v['dimensions_mm']['FL']>=h+.01),None) or envelope(d,h,role)
                    if axial:t,z['depth']=axial[sub]
                    elif modern:t=cat.select(row,sub,z,t)
                    if sink and sub=='COUNTERSINKING':
                        if (abs(z['angle']-sink['point_angle_deg'])>1.e-5 or
                            abs(z['countersink_diameter']-sink['second_diameter_mm'])>1.e-5 or
                            abs(z['depth']-sink['second_diameter_mm']/2)>1.e-5):
                            raise ValueError('锥口直径、夹角或刀尖位置与六向复核不符')
                    use_sink=bool(sink and t.get('sourcekind')=='drill' and t.get('point_angle'))
                    a.setdefault('targets',[]).append(dict(segment=z,tool=t,feature_drill=bool(modern or axial or use_sink)))
                    extra.append(dict(kind='tool',tools=[t]))
            elif sub=='THREAD_MILLING':pass
            else:
                if sub=='CONTOUR_PROFILE' and 'undercut_tool'in row:tools=[row['undercut_tool']]
                a['choices']=tools
    return extra

def local_cleanup(ctx,nx,record,ops,folder,flush):
    """Secondary IPW pass on isolated regions. Never credit a repair as a template step."""
    import WorkbenchHolders as hh, xc_tool_assembly as assembly,complex_cam as cc
    base=record[record['final_verification']]
    scan=base.get('residual')
    import WorkbenchP4Thread as tm
    if not tm.eligible_loss(base) or (not scan['stock'] and not any(r['kind']=='filleted_open_slot' for r in record['rows'])) or base.get('motion',{}).get('unresolved',['unknown']):return
    s=nx.Session.GetSession()
    info=ctx['info']
    jobs=[]
    used=set()
    def micro(d,r,fl,stickout):
        family='ball' if r else 'flat'
        name='SIM_FIN_'+str(int(round(d*10)))+family.upper()
        return dict(shank=d,dimensions_mm=dict(D=d,R=r,L=105. if d>=10 else 45.,FL=fl),
                    source='virtual finish only',selected_id='virtual:'+name,teeth=2,builder='CreateMillToolBuilder',
                    name=name,inventory='virtual',sourcekind=family,stickout=stickout)
    for row in record['rows']+record['stock_targets']:
        for tag in row['face_tags']:
            if tag in used or not scan['faces'][str(tag)]['stock']:continue
            used.add(tag)
            q=info[tag];n=q['normal'];kind=row['kind']
            if q['uf_type']!=22:continue
            axis=[0.,0.,1.];mode='rough' if n[2]>.999 else 'steep_finish';step=.05
            if kind=='partial_round_channel' and n[1]<-.999:
                tool=micro(10.,0.,66.,70.);mode='rough';axis=[0.,-1.,0.]
            elif kind=='v_slot':
                tool=micro(1.,0.,18.,22.);step=.2
            elif kind in ('right_angle_v_slot','inclined_wall_slot','open_pocket'):
                tool=micro(.6,0.,18.,22.)
            elif kind=='channel_end_wall':
                tool=micro(.6,.3,18.,22.);step=.025
            else:continue
            jobs.append((dict(row,face_tags=[tag],axis=axis),tool,mode,step,None))
    for row in record['rows']:
        if row['kind']=='dovetail_slot' and 'undercut_tool' in row and p4.counts(row,scan)['stock']:
            boxes=[info[k]['bounds'] for k in row['face_tags']]
            if not all(abs(b[1]-ctx['bounds'][1])<.001 and abs(b[4]-ctx['bounds'][4])<.001 for b in boxes):continue
            low=min(b[2]for b in boxes)
            for j,x in enumerate((min(b[0]for b in boxes),max(b[3]for b in boxes))):
                zone=dict(x=x,side=j,lo=ctx['bounds'][1]-26.,hi=ctx['bounds'][4]+26.,z=float(low))
                jobs.append((row,row['undercut_tool'],'FINISH_WALLS',.05,zone))
        if row['kind']=='internal_radial_groove':
            t=row['tools'][0]
            if t['sourcekind']!='slot':continue
            box=ctx['bounds'];d=t['dimensions_mm']
            for tag,q in info.items():
                if q['uf_type']!=16 or not scan['faces'][str(tag)]['stock']:continue
                b=q['bounds']
                if abs(b[2]-box[2])>.001 or not all(abs(b[i]+b[i+3]-box[i]-box[i+3])<.001 for i in (0,1)):continue
                if abs((b[3]-b[0])-(b[4]-b[1]))>.001 or b[3]-b[0]<=row['dimensions']['outer_diameter_mm']:continue
                if not any(v['uf_type']==22 and v['normal'][2]<-.999 and abs(v['bounds'][2]-b[5])<.001 and
                           all(abs(v['bounds'][i]-box[i])<.001 for i in (0,1,3,4)) for v in info.values()):continue
                if box[3]-b[3]>=(d['D']-t['shank'])/2:continue
                aux=dict(row,kind='external_shoulder',face_tags=[tag],feature_id='IPW_'+str(tag),rule='XC-IPW-SHOULDER')
                try:zones=groove_targets(aux,[q],box,t)
                except ValueError:continue
                for zone in zones:jobs.append((aux,t,'PLANAR_PROFILE',.05,zone))
    precise=None
    if any(r['kind']=='filleted_open_slot' for r in record['rows']):
        p4.verify(ctx,ops,nx,folder,'refine_before',record)
        check=record['refine_before']
        precise=check.get('residual')
        if not precise or precise['missing'] or check.get('motion',{}).get('unresolved',['unknown']):return
        for row in record['rows']:
            if row['kind']!='filleted_open_slot':continue
            for tag in row['face_tags']:
                f=info[tag]
                if not precise['faces'][str(tag)]['stock'] or f['uf_type']!=22 or abs(f['normal'][2])>.001:continue
                if ctx['bounds'][5]-f['bounds'][2]>18.:continue
                jobs.append((dict(row,face_tags=[tag],axis=[0.,0.,1.]),micro(.6,.3,18.,22.),'steep_finish',.025,None))
    if not jobs:return
    previous=len(ops);initial=len(record['tools'])
    attempts=record.setdefault('repair',[])
    first=len(attempts)
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC local rest verification')
    holder=next(x for x in hh.combinations()if x['label']=='BT40-28-L73')
    uf=nx.UF.UFSession.GetUFSession()
    setup=ctx['setup']
    for i,(row,t,mode,step,zone) in enumerate(jobs):
        name='IPW_FIN_%03d'%(i+1)
        ev=dict(name=name,mode=mode,feature_id=row['feature_id'],tool=t['name'],tags=row['face_tags'])
        attempts.append(ev)
        flag=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC IPW candidate')
        before=len(record['tools'])
        try:
            if t['selected_id']not in ctx['tools']:
                if zone:raise ValueError('missing form tool')
                selected=assembly.prepare_assembly(tool_dimensions_mm=t['dimensions_mm'],directory=str(hh.SOURCE),
                          stickout_mm=t['stickout'],holder_offset_mm=0.,**holder['selection'])
                p4.create_special(ctx,nx,t,cc._next_tool_number(cc._reserved_tool_numbers(setup,nx,uf)),selected)
            cfg=dict(ctx['cfg'],steep_angle=20.,finish_stepdown=step,surface_stepover=.16,tolerance=.002,surface_tolerance=.002)
            if zone:
                stage=next(x for x in row['stages']if x['template']=='ms_cam_frame')
                ev.update(stage=dict(stage,subtype=mode,title='IPW 独立补加工'),index=0,side_profile=zone)
                op=mill(dict(ctx,cfg=cfg),nx,row,t,ev)
            else:op=p4.bind(dict(ctx,cfg=cfg),nx,row,t,name,mode)
            ev.update(p4.checked_path(ctx,nx,op))
            if not p4.positive(ev) or ev['gouge']['diagnostics']['codes']:raise ValueError('IPW finish diagnostic')
            ops.append(op)
        except Exception as ex:
            ev['error']=str(ex)
            s.UndoToMark(flag,None)
            if len(record['tools'])>before:
                ctx['tools'].pop(t['selected_id'],None)
                del record['tools'][before:]
        finally:s.DeleteUndoMark(flag,None)
        flush()
    keep=False
    if len(ops)>previous:
        p4.verify(ctx,ops,nx,folder,'cleanup',record)
        check=record['cleanup']
        after=check.get('residual')
        keep=bool(after and tm.no_new_loss(base,check) and (after['stock']<scan['stock'] or (precise and precise['stock']>0 and after['stock']==scan['stock'])) and not check.get('motion',{}).get('unresolved',['unknown'])
            and after['faces'].keys()==scan['faces'].keys() and all(set(x['stock'])<=set(scan['faces'][k]['stock']) and x['count']==scan['faces'][k]['count'] for k,x in after['faces'].items()))
    if keep and precise:
        p4.verify(ctx,ops,nx,folder,'refine_after',record)
        check=record['refine_after']
        refined=check.get('residual')
        keep=bool(refined and not refined['missing'] and not check.get('motion',{}).get('unresolved',['unknown'])
                  and check.get('clsf_sha256')==record['cleanup'].get('clsf_sha256')
                  and refined['faces'].keys()==precise['faces'].keys()
                  and all(set(v['stock'])<=set(precise['faces'][k]['stock']) and v['count']==precise['faces'][k]['count'] for k,v in refined['faces'].items())
                  and (refined['stock']<precise['stock'] or after['stock']<scan['stock']))
    if keep:
        record['operations']=[op.Name for op in ops]
        record['retained_repair_count']=record.get('retained_repair_count',0)+len(ops)-previous
        record['final_verification']='cleanup'
    else:
        s.UndoToMark(mark,None)
        del ops[previous:]
        del record['tools'][initial:]
    for e in attempts[first:]:e['retained']=keep and not e.get('error')
    s.DeleteUndoMark(mark,None)

def _generate_primary(part,nx,ctx,folder,result,ops,flush,*,regions_only=False,thread_phase=None):
    import WorkbenchGouge as gouge, WorkbenchMaterial as mat
    s=nx.Session.GetSession()
    rows=result['rows']
    general=ctx['stock_tool']
    if thread_phase is True:pass
    elif ctx.get('exterior_specs'):
        if not ops or not all(e.get('retained') for e in result['csv_frame']['steps']):
            raise ValueError('原表外形未完整生成，已停止，未替换为通用开粗')
    elif regions_only:pass  # No unrestricted stock removal on a planar subset.
    elif general and general['selected_id'] in ctx['tools']:
        mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'Stock before stages')
        try:
            stock=p4.bind(ctx,nx,dict(feature_id='STOCK',rule='XC-STOCK',face_tags=[],axis=[0.,0.,1.]),general,'SRC_STOCK','rough')
            result['stock']=p4.checked_path(ctx,nx,stock)
            result['stock']['tool']=general['selected_id']
            if not p4.positive(result['stock']):raise ValueError('stock check')
            ops.append(stock);result['operations'].append(stock.Name)
        except Exception as ex:
            s.UndoToMark(mark,None)
            result['stock_error']=str(ex)
        finally:s.DeleteUndoMark(mark,None)
    else:result['stock_error']='选定刀库内未找到唯一、刃长合适的开粗刀'
    flush()
    from WorkbenchRegions import primary_chains
    import WorkbenchAccess as access
    chains=(access.schedule(rows) if any(v['kind'] in access.TYPES for v in rows)
            else primary_chains(rows,ctx.get('region_schedule',False)))
    for row,chain in chains:
        for a in chain:
            sub=a['stage']['subtype']
            if thread_phase is not None and (sub=='THREAD_MILLING')!=thread_phase:continue
            targets=a.get('targets',[{}])
            accepted=[]
            for serial,target in enumerate(targets):
                choices=[target['tool']] if target else a.get('choices',[None])
                for ti,t in enumerate(choices):
                    name=a['name']+('_%02d'%(serial+1) if len(targets)>1 else '')
                    ev=dict(name=name,index=a['index'],stage=a['stage'],tool=t['selected_id'] if t else 'virtual:TEST_TM125')
                    a['attempts'].append(ev)
                    saved_tools=len(ctx['tool_readback'])
                    saved_frames=dict(ctx.get('index_frames',{}))
                    flag=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC stage')
                    try:
                        if a.get('planning_error'):raise ValueError(a['planning_error'])
                        if target.get('guided'):
                            import WorkbenchP4Profile as profile
                            ev['guide']=target
                            op=profile.make(ctx,nx,row,t,ev)
                        elif target.get('slot') or target.get('ring'):
                            ev['side_profile']=target
                            op=mill(ctx,nx,row,t,ev)
                        elif target.get('feature_drill'):
                            import WorkbenchNativeDrill as native_drill
                            if any(previous['status']!='CHECKED' for previous in row['native'][:a['index']-1]):
                                raise ValueError('前序点钻、底孔或粗沉孔未核实，不能继续')
                            seg=target['segment']
                            if seg.get('backing'):
                                ev['guard_tag']=int(ctx['supports'][tuple(seg['backing'])].Tag)
                            op=native_drill.make(ctx,nx,row,t,ev,seg)
                        elif target:op=legacy(ctx,nx,row,t,ev,target['segment'])
                        elif sub in LEGACY:raise ValueError('no qualified bore')
                        elif sub=='THREAD_MILLING':
                            external=row['kind']=='circular_boss_top'
                            key='tm_ext' if external else 'tm'
                            if key not in ctx:ctx[key]=cutter(ctx,nx,external)
                            op=thread(ctx,nx,row,name,ctx[key],ev)
                        elif sub=='HOLE_MILLING':
                            if not row['segments'] and not a.get('passage'):raise ValueError('no cylinder in tapered or grooved feature')
                            seg=a.get('passage') or min(row['segments'],key=lambda x:x['diameter'])
                            op=p4.bind_hole(ctx,nx,row,t,name,seg,source_op=create(ctx,nx,row,t,ev))
                            ev['segment']=seg
                        else:op=mill(ctx,nx,row,t,ev)
                        p4.calculate(ctx,op)
                        ev['length']=op.GetToolpathCuttingLength()
                        if ev['length']<=.0001 or not mat.valid_path(op):raise ValueError('zero or invalid path')
                        cls=folder/(name+'_'+str(ti)+'.cls')
                        ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
                        ev['clsf_sha256']=sha(cls)
                        if target.get('feature_drill'):
                            ev['motion_readback']=native_drill.linear_check(cls.read_text('gb18030'),ev['segment'])
                        import WorkbenchPlanarCheck as planar
                        with planar.prepared(ctx,nx,row,ev,op,folder,transient=True):
                            if ctx.get('solid_kits') and int(nx.UF.UFSession.GetUFSession().Oper.AskOperType(op.Tag))==450:
                                import WorkbenchP4Solid as solid
                                ev['gouge']=solid.check(ctx,nx,folder,ev,op)
                            else:
                                ev['gouge']=gouge.checked_operation(ctx['setup'],op,nx,holder=True,legacy_user_stock=False)
                        if not p4.positive(ev):raise ValueError('gouge, interference or incomplete check')
                        if target.get('guided'):
                            import WorkbenchP4Recheck as qc
                            ev['guide_verified']=profile.validate(target,cls)
                            ev['full_part']=qc.check_import(part,nx,op,ctx['body'],ctx['fixtures'],folder/'full_part')
                            if not ev['full_part']['passed'] or ev['full_part']['source_sha256']!=ev['clsf_sha256']:
                                raise ValueError('finished part check failed for guide operation')
                        accepted.append(op);ops.append(op);result['operations'].append(name)
                        ev['retained']=True
                        break
                    except Exception as exc:
                        ev.update(error=str(exc),trace=traceback.format_exc()[-620:])
                        s.UndoToMark(flag,None)
                        if 'index_frames' in ctx:ctx['index_frames']=saved_frames
                        len_tools_before_undo=len(ctx['tool_readback'])
                        del ctx['tool_readback'][saved_tools:]
                        if sub=='THREAD_MILLING' and saved_tools<len_tools_before_undo:
                            ctx.pop(key,None)
                            ctx['tools'].pop(ev['tool'],None)
                    finally:s.DeleteUndoMark(flag,None)
            a['status']='INCOMPLETE' if len(accepted)!=len(targets) else ('WARNINGS' if any(e['gouge']['diagnostics']['codes'] for e in a['attempts']if e.get('retained')) else 'CHECKED')
            flush()


def run(part,nx,r,folder,*,csv_frames=False,planar_only=False,whole=False):
    s=nx.Session.GetSession()
    if not s.IsBatch:raise RuntimeError('Batch qualification only')
    return _generate(part,nx,r,folder,csv_frames=csv_frames,planar_only=planar_only,whole=whole)


def _generate(part,nx,r,folder,*,csv_frames,planar_only,whole,mounted=None,bore_diagnostic=None):
    import WorkbenchMachine as machine
    ctx=r['process_lookup'].get('context',{})
    result,ops=_generate_checked(part,nx,r,folder,csv_frames=csv_frames,planar_only=planar_only,whole=whole,
                                 **({'mounted':mounted} if mounted is not None else {}),
                                 **({'bore_diagnostic':bore_diagnostic} if bore_diagnostic is not None else {}))
    if 'machine' in ctx:machine.verify_result(ctx,result,ops)
    return result,ops


def _check_frame_failures(result):
    """Report the failing feature before the downstream missing-prepath check."""
    failures=(result.get('csv_frame') or {}).get('failures')
    if not failures:return
    if not isinstance(failures,dict):
        raise ValueError('原表工序未完整生成，不保留局部刀路')
    feature,trace=next(iter(failures.items()))
    label=' '.join(str(feature).split())[:48] or '未知特征'
    last=trace.strip().splitlines()[-1] if isinstance(trace,str) and trace.strip() else ''
    for prefix in ('WorkbenchBoreFeedProof.ParameterIssue: ', 'ParameterIssue: '):
        if last.startswith(prefix+'孔铣名义值试算 · '):
            reason='孔铣原生参数未通过核对，请查看 stages.json'
            try:
                info=json.loads(last.partition(' · ')[2])
                if type(info) is dict and all(type(info.get(k)) is str for k in ('operation','source','code')):
                    msg={'duplicate_enumeration':'参数索引重复','non_integer_index':'参数索引类型异常',
                         'conflicting_readback':'参数回读冲突','duplicate_readback':'参数重复回读',
                         'invalid_count_or_buffer':'返回数量与缓冲区不符','uf_type_conflict':'原生参数类型不符',
                         'driver_conflict':'驱动参数变化','write_conflict':'试算回读不符',
                         'nominal_conflict':'名义值不符'}.get(info['code'],'原生参数核对失败')
                    reason=f"{info['operation'][:40]} · {info['source'][:48]} · {msg}，详见 stages.json"
            except (ValueError, RecursionError):
                pass
            last=reason
            break
    if last.startswith(('ValueError: ', 'RuntimeError: ', 'NXException: ')):
        last=last.partition(': ')[2]
    reason=' '.join(last.split())[:200] or '请查看工序失败记录'
    raise ValueError(f'原表工序 {label} 失败 · {reason}（共 {len(failures)} 项失败，本批不保留）')


def _generate_checked(part,nx,r,folder,*,csv_frames,planar_only,whole,mounted=None,bore_diagnostic=None):
    import WorkbenchMachine as machine
    conditions=r['process_lookup'].get('context',{})
    import WorkbenchGouge as gouge, WorkbenchMaterial as mat
    from WorkbenchCurrent import allowed
    s=nx.Session.GetSession()
    if bore_diagnostic is not None:
        if not (s.IsBatch is True and mounted is None and csv_frames and not whole
                and type(bore_diagnostic) is dict and set(bore_diagnostic)=={'args'}):
            raise ValueError('需要原表孔铣诊断的独立批次')
    if not allowed(nx,part,folder):raise RuntimeError('当前工作部件或任务目录不匹配')
    import WorkbenchStrategy as strategy
    if mounted is not None:
        import WorkbenchMountedContext as context
        if not isinstance(mounted,context.MountedContext):raise ValueError('缺少当前实刀装配上下文')
        if not csv_frames or whole==planar_only:raise ValueError('附加工序未核实独立实刀')
    elif strategy.execution_selection() is not None:
        raise ValueError('实刀排程禁止调用试算刀柄')
    if not (planar_only or whole or csv_frames):
        import WorkbenchIndexed as indexed,WorkbenchMultiside as multi
        job=indexed.component(r)
        if job:
            result=dict(rows=[],operations=[],production_release=False,version='v543')
            return multi.execute(part,nx,r,folder,result,job)
    rows=p4.build(r)
    if mounted is not None:
        mounted.original(part,nx,r,rows,csv_frames=csv_frames,planar_only=planar_only,whole=whole)
    if 'machine' in conditions:machine.validate(conditions,[row['axis'] for row in rows])
    result=dict(rows=rows,operations=[],production_release=False,version='v543')
    result['catalog']=register(nx,rows)
    if csv_frames:
        import WorkbenchCsvFrame as frame
        frame_rows,sources=frame.resolve(r,nx)
        pending=frame.pending(r['process_lookup'])
        if pending:result['csv_pending']=pending
        if frame_rows:rows=result['rows']=frame.order_features(rows,r)
    import WorkbenchCsvCycles as cycles
    cycle=csv_frames and bool(frame_rows) and all(q['source']['sha256'] in cycles.PAIRS or cycles.drills.group(q)for q in frame_rows)
    mixed=[r0 for r0 in frame_rows if cycles.drills.ream.mixed_row(r0)] if csv_frames and not cycle else []
    if mixed and (not whole or len(mixed)!=1):raise ValueError('混合孔表仅用于整件单孔复查')
    cycle_sources={cycles.drills.uid(a) for r0 in mixed for a in r0['stages']}
    if whole and (not csv_frames or frame_rows):
        import WorkbenchRegions as regions
        schedule=regions.plan(r)
        if schedule:
            if 'machine' in conditions:machine.validate(conditions,schedule['axes'])
            if mounted is not None:
                return mounted.regional(part,nx,r,folder,result,schedule,frame_rows,sources)
            return regions.execute(part,nx,r,folder,result,schedule,frame_rows if csv_frames else [],sources if csv_frames else {})
    import WorkbenchAccess as access
    if any(v['kind'] in access.TYPES for v in rows):
        # Finish top operations before any indexed entry. Never return to a prior support.
        selected,_=access.resolve(r,r['process_lookup']['tool_library'],r['process_lookup'].get('context'))
        def rank(v):
            opt=selected.get(v['feature_id']) if v['kind'] in access.TYPES else None
            if opt:return (1 if opt['plate']==access.Z else 2,tuple(opt['axis']),tuple(opt['center']))
            return (0,)
        rows.sort(key=rank)
    extra=prepare(r,rows)
    if mounted is not None and extra:raise ValueError('原表外附加用刀缺少实测装配')
    if not (csv_frames or whole or planar_only):
        import WorkbenchMultiside as multi
        job=multi.plan(r,rows)
        if job:return multi.execute(part,nx,r,folder,result,job)
    if whole and not csv_frames:
        import WorkbenchBracket as bracket
        profile=bracket.profile(r)
        if profile:
            if 'machine' in conditions:machine.validate(conditions,[bracket.Y,bracket.X,bracket.NX])
            return bracket.run(part,nx,r,folder,rows,result,profile)
    result['stock_targets']=p4.extra_regions(r)
    if csv_frames:
        if not cycle:
            extra=extra+[dict(kind='tool',tools=[t]) for t in sources.values() if not t.get('chamfer') and t['selected_id'] not in cycle_sources]
        else:
            # One optional residual region per aperture; never borrow a
            # neighbouring hole or admit a replacement source operation.
            allowed={q['feature_id']:q for q in frame_rows}
            seen=set()
            if rows or extra or len(allowed)!=len(frame_rows):
                raise ValueError('孔循环原表要求独立单件，不混用其他工艺')
            for t in result['stock_targets']:
                origin=allowed.get(t['feature_id'])
                if (not origin or t['feature_id']in seen or t['face_tags']!=origin['face_tags']
                        or t['rule']!='REST_P1' or origin['level']!='P1'
                        or t['kind']!=origin['kind'] or t['source']!=origin['source']
                        or t['dimensions']!=origin['dimensions']):
                    raise ValueError('补加工候选与孔表来源、区域或几何不符')
                seen.add(t['feature_id'])
        info={q['tag']:q for q in r['analysis']['faces']}
        matched={it['feature_id']:it for it in frame_rows}
        order={it['feature_id']:i for i,it in enumerate(frame_rows)}
        if frame_rows:
            result['stock_targets']=frame.order_features(result['stock_targets'],r)
            result['stock_targets'].sort(key=lambda it:order.get(it['feature_id'],len(order)))
        for region in result['stock_targets']:
            it=matched.get(region['feature_id'])
            if it:
                region['face_tags'],region['exterior_tags']=frame.zone(it,info)
        import WorkbenchCsvSlope as slope,WorkbenchCsvIpw as ipw
        if (len(frame_rows)==1 and frame_rows[0]['kind']=='exterior' and
                (slope.COLORS.get(frame_rows[0]['source']['sha256'])==6 or frame_rows[0]['source']['sha256']==ipw.HASH)):
            result['stock_targets'].append(slope.target(r,frame_rows[0]))
        result['version']='v544'
    import WorkbenchCsvNotch as notch
    actual=notch.current(part,nx,r) if csv_frames and len(frame_rows)==1 and frame_rows[0]['source']['sha256']==notch.HASH else r
    if planar_only or whole:
        import WorkbenchRecut as recut
        rest_tools=recut.catalog(r)
        if whole:
            import WorkbenchWhole as piece
            rest_tools.update(piece.surface_tools(r))
        extra.extend(dict(kind='tool',tools=[t])for t in rest_tools.values())
    if mounted is None:
        ctx=p4.context(part,nx,actual,rows+extra+result['stock_targets'],'SRC')
    else:
        if cycle or mixed or (folder/'solid_tools').is_dir():
            raise ValueError('实装原表含非原表用刀或独立试算资源')
        for target in result['stock_targets']:
            item=matched.get(target['feature_id'])
            if (not item or target.get('rule')!='REST_'+item['level'] or target['source']!=item['source']
                    or target['dimensions']!=item['dimensions']):
                raise ValueError('补加工候选与原表区域不符')
        # REST candidates are conditional. No repair tool may be created in advance.
        ctx=mounted.create(part,nx,actual,frame_rows,sources)
    import WorkbenchCsvPilot as pilot
    bound_pilot=False
    if csv_frames and any(not cycles.drills.blind.active(q) and (q['source']['sha256'] in pilot.TABLES or
            (q['source']['sha256']in pilot.REAR and cycles.drills.group(q))) for q in frame_rows):
        pilot.check_plate(r,frame_rows)
        pilot.bind(ctx,nx,r)
        bound_pilot=True
    import WorkbenchPlanarCheck as planar
    if (folder/'solid_tools').is_dir():
        import WorkbenchP4Solid as solid
        solid.prepare(ctx,nx,folder,rows,LEGACY)
    if planar_only or whole:
        ctx['part_families']=planar.all_regions(folder,rows,r)
        ctx['planar_probe']=True
    if whole:ctx['dense_stock']=any(t['kind'] in ('freeform_region','surface','channel_end_wall','right_angle_v_slot','inclined_wall_slot','tapered_through_bore','tapered_blind_bore')for t in r['process_lookup']['items'])
    planar.record_at_start(ctx,nx,rows)
    ctx['fixtures']=[p4.virtual_base(part,nx,ctx['bounds'])]
    import WorkbenchAccess as access
    if any(v['kind'] in access.TYPES for v in rows):
        from WorkbenchP4Recheck import direction_guard
        ctx['supports']={access.Z:ctx['fixtures'][0]}
        if any(q.get('backing')==list(access.BACK) for row in rows for q in row.get('segments',[])):
            ctx['supports'][access.BACK]=direction_guard(part,nx,ctx['body'],access.BACK)
    if cycle:cycles.prepare(ctx,nx,r,frame_rows,sources,folder)
    if mixed:cycles.prepare(ctx,nx,r,mixed,{k:v for k,v in sources.items() if k in cycle_sources},folder)
    result.update(fixture=dict(model='virtual_test_plate',gap_mm=6.),tools=ctx['tool_readback'],unavailable=ctx.get('unavailable',{}))
    def flush():
        dest=folder/'stages.json'
        tmp=dest.with_suffix('.tmp')
        tmp.write_text(json.dumps(result,ensure_ascii=False),'utf8');tmp.replace(dest)
    ops=[]
    extra=bool(result['stock_targets'] or (csv_frames and frame_rows))
    outer=[r0 for r0 in frame_rows if r0['kind']=='exterior'] if csv_frames else []
    if outer:
        import WorkbenchCsvExterior as exterior
        if len(outer)!=1 or outer[0] is not frame_rows[0]:raise ValueError('外形区域数量或顺序不符')
        import WorkbenchCsvChamfer as chamfer
        if chamfer.eligible(r['process_lookup'],outer[0]):
            if rows or len(frame_rows)!=1:raise ValueError('仅允许独立验证 603 原表')
            edge,=[a for a in outer[0]['stages'] if a['process_type']=='603']
            chamfer.attach(ctx,nx,sources[edge['tool']],edge)
            ctx['exterior_specs']=[chamfer.checked(r,r['workbench_binding']['resources'],outer[0])]
            import WorkbenchRegionPlan as schedule
            if schedule.exterior_chain(r):
                candidate,_=schedule.exterior_schedule(part,r,sources)
                schedule.seal(candidate,folder,result)
                schedule.bind_guard(ctx,nx,r,result,folder,candidate)
        else:ctx['exterior_specs']=exterior.staged(r,outer[0])
    with gouge.notch_mesh(nx,part,rows,extra=extra) as mesh:
        if mounted is not None and whole:mounted.bind_paths(ctx,result)
        if outer:
            frame.append(ctx,nx,outer,sources,folder,result,ops,flush,planned=sum(len(i['stages']) for i in frame_rows))
        import WorkbenchCsvPocket as pocket
        import WorkbenchCsvBores as bores
        import WorkbenchBoreFinish as finish
        holes=csv_frames and bores.independent(r)
        bore_finish=holes and finish.scope(r)
        isolated=holes or (csv_frames and pocket.independent(r))
        if bore_diagnostic is not None and not (isolated and bore_finish):
            raise ValueError('试算未绑定独立原表孔精修')
        if isolated:
            if rows or outer or len(frame_rows)+1!=len(r['process_lookup']['items']):raise ValueError('原表试件含额外工序')
            import WorkbenchRegionPlan as schedule
            pre=None
            if holes:
                bores.check_plate(r,frame_rows)
                if bound_pilot and pilot.rim_probes(r):
                    ctx['planar_probe']=ctx['rim_probe']=True
                if bore_finish:
                    pre=finish.schedule(part,r,frame_rows,sources)
                    ctx['planar_probe']=True
                elif cycle and schedule.three_step_drilling(frame_rows):
                    pre=schedule.standalone_drilling(part,r,frame_rows,sources,ctx['cycle_segments'])
                    ctx['planar_probe']=True
                elif any(cycles.drills.bm.enabled(item) for item in frame_rows):
                    if not cycle or not schedule.bore_milling(r):raise ValueError('平底盲孔原表预检证据不足')
                    pre=schedule.standalone_bore_milling(part,r,frame_rows,sources,ctx['cycle_segments'])
                    ctx['planar_probe']=True
            else:
                pocket.validate_volume(r,frame_rows)
                pre=schedule.standalone_pockets(part,r,frame_rows,sources)
            if pre is not None:
                schedule.seal(pre,folder,result)
                schedule.bind_guard(ctx,nx,r,result,folder,pre)
                if mounted is not None:mounted.bind_paths(ctx,result)
            ctx['slot_resources']=r['workbench_binding']['resources']
            if bore_diagnostic is not None:
                if pre is None or 'trial' in bore_diagnostic:
                    raise ValueError('孔铣试算预检不符或已启动')
                bore_diagnostic['trial']=finish.begin_feed_trial(ctx,nx,folder,r,pre,**bore_diagnostic['args'])
        else:_generate_primary(part,nx,ctx,folder,result,ops,flush,regions_only=planar_only,thread_phase=False if whole else None)
        if mounted is not None and whole and (not result.get('stock') or result.get('stock_error')):
            raise ValueError('实刀毛坯开粗失败，停止原表工序 '+str(result.get('stock_error') or ''))
    if mesh is not None:
        result['notch_faceting']=mesh
        flush()
    if csv_frames:frame.append(ctx,nx,frame_rows[len(outer):],sources,folder,result,ops,flush,offset=len(outer))
    if isolated:_check_frame_failures(result)
    if outer and result.get('preflight_sha256') and not result.get('prepath_sha256'):
        raise ValueError('外形原表缺少刀路计算前参数，不保留本批')
    if isolated and pre is not None and not result.get('prepath_sha256'):
        raise ValueError('原表刀路缺少计算前参数核验，不保留本批')
    if isolated and (not ops or len(ops)!=result['csv_frame']['planned'] or result['csv_frame'].get('failures')):
        raise ValueError('原表工序未完整生成，不保留局部刀路')
    p4.verify(ctx,ops,nx,folder,'original',result)
    if mounted is not None:mounted.check_primary(result,ops,folder)
    # Keep the exact-source report independent of every subsequent stock pass.
    result['final_verification']='original'
    result['original_operations']=list(result['operations'])
    proof=result['original']
    scan=proof.get('residual')
    for row in rows:
        row['status']='PATH' if all(a['status'] in ('WARNINGS','CHECKED') for a in row['native']) else 'INCOMPLETE'
    import WorkbenchP4Thread as tm
    if bore_finish:
        finish.finish(ctx,nx,folder,result,ops,r,flush)
    elif whole or planar_only:recut.recut(ctx,nx,folder,result,ops,r,rest_tools,flush,whole=whole)
    if whole and any(a['stage']['subtype']=='THREAD_MILLING'for row in rows for a in row['native']):
        _generate_primary(part,nx,ctx,folder,result,ops,flush,thread_phase=True)
        for row in rows:
            row['status']='PATH' if all(a['status'] in ('WARNINGS','CHECKED')for a in row['native']) else 'INCOMPLETE'
        p4.verify(ctx,ops,nx,folder,'cleanup',result)
        result['final_verification']='cleanup'
    if not (planar_only or whole) and scan and scan['stock'] and tm.eligible_loss(proof) and not proof.get('motion',{}).get('unresolved',['unknown']):
        if csv_frames and frame_rows:frame.isolated(ctx,nx,folder,result,ops)
        result['before']=proof
        p4.recover(ctx,nx,folder,result,ops,flush)
        if result['final_verification']=='before':result['final_verification']='original'
        del result['before']
    if not (planar_only or whole or bore_finish):local_cleanup(ctx,nx,result,ops,folder,flush)
    if not (planar_only or whole) and csv_frames and len(frame_rows)==1 and frame_rows[0]['source']['sha256']==notch.HASH:
        import WorkbenchCsvIsland as island
        island.recover(ctx,nx,folder,result,ops,r,flush)
    elif 'uniform_before' in result:
        p4.verify(ctx,ops,nx,folder,'uniform_after',result)
        frame.follow_up(result)
    if ctx.get('supports'):result['index_measurement']=access.measured(ops,result,nx)
    planar.capture_floor(ctx,nx,result,r)
    if any(e.get('planar_trial')and e.get('retained')for r in rows for a in r['native']for e in a['attempts']):
        result['status']='PENDING_MESH_REPEAT'
    else:result['status']='REVIEW'
    flush()
    return result,ops

def cutter(ctx,nx,external=False):
    import complex_cam as cc,WorkbenchHolders as hh,xc_tool_assembly as assembly,xc_assembly_binding as ab
    setup=ctx['setup']
    used=cc._reserved_tool_numbers(setup,nx,nx.UF.UFSession.GetUFSession())
    number=cc._next_tool_number(used)
    g=setup.CAMGroupCollection
    dims=dict(D=5.6,R=0.,L=65.,FL=16.25) if external else dict(D=4.5,R=0.,L=65.,FL=20.)
    holder=next(x for x in hh.combinations() if x['label']=='BT40-28-L73')
    plan=assembly.prepare_assembly(tool_dimensions_mm=dims,directory=str(hh.SOURCE),
              stickout_mm=45.,holder_offset_mm=0.,**holder['selection'])
    name='P4_SIM_TM125_EXT' if external else 'P4_SIM_TM125'
    t=g.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),'hole_making','THREAD_MILL',
                      nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([t],False,False)
    values=dict(TlDiameterBuilder=dims['D'],TlHeightBuilder=dims['L'],TlFluteLnBuilder=dims['FL'],
              TlShankDiaBuilder=4. if external else 2.8,TlNumFlutesBuilder=3,TlPitchBuilder=1.25,TlNumberBuilder=number,TlAdjRegBuilder=number)
    with cc._core._builder(g.CreateDrillThreadMillToolBuilder(t)) as b:
        b.TlFormType=nx.CAM.DrillThreadMillToolBuilder.ToolFormTypeTypes.Metric
        for k,v in values.items():cc._core._value(b,k,v)
        cc._core._commit(b)
    with cc._core._builder(g.CreateDrillThreadMillToolBuilder(t)) as b:
        for k,v in values.items():
            if abs(getattr(b,k).Value-v)>.00001:raise ValueError('螺纹刀回读异常 '+k)
    readback=ab.apply(ctx['part'],setup,t,{'builder':'CreateDrillThreadMillToolBuilder'},plan,cc)
    cc._finish_new_tool_registers(t,number,nx.UF.UFSession.GetUFSession())
    t.SetUserAttribute('XC_TEST_TOOL',-1,'M8 SIM ONLY',nx.Update.Option.Now)
    ctx['tool_readback'].append(dict(name=name,parameters=values,source_id='virtual:TEST_TM125_EXT' if external else 'virtual:TEST_TM125',inventory='virtual',assembly=readback))
    return t

def thread(ctx,nx,row,name,tool,ev):
    import complex_cam as cc
    if len(row['thread'])!=1:raise ValueError('missing or ambiguous thread intent')
    intent,=row['thread']
    face=ctx['faces'][intent['face_tag']]
    depth=intent['thread_depth_mm']
    boss=row['kind']=='circular_boss_top' and intent['pilot_mm']==0.
    if boss:
        f=ctx['info'][face.Tag];box=f['bounds'];dia=box[3]-box[0]
        if (f['uf_type']!=16 or abs(f['direction'][2])<.99999 or abs(dia-(box[4]-box[1]))>.001
                or not intent['minor_mm']<dia<=intent['major_mm'] or not 0.<depth<=15.):
            raise ValueError('external thread geometry')
        seg=dict(center=[(box[0]+box[3])/2,(box[1]+box[4])/2,box[5]],axis=[0.,0.,1.],depth=box[5]-box[2])
    else:
        seg,=[a for a in row['segments'] if a['face_tag']==face.Tag]
        if abs(intent['pilot_mm']-seg['diameter'])>.001 or abs(depth-15.)>.001:raise ValueError('pilot mismatch')
    if (intent['hand']!='right' or abs(intent['major_mm']-8)>.001 or abs(intent['pitch_mm']-1.25)>.001
            or intent['angle_deg']!=60. or seg['depth']<=depth+1.25 or seg['axis'][2]<.99999
            or ctx['bounds'][5]-seg['center'][2]+depth+2>45):
        raise ValueError('unsupported thread or reach')
    setup=ctx['setup'];part=ctx['part'];oc=setup.CAMOperationCollection;c=ctx['cfg']
    ev['tool']='virtual:TEST_TM125_EXT' if boss else 'virtual:TEST_TM125'
    ctx['tools'][ev['tool']]=tool
    op=create(ctx,nx,row,dict(selected_id=ev['tool']),ev)
    plane=part.Planes.CreatePlane(nx.Point3d(0.,0.,ctx['bounds'][5]+c['stock_top']+c['clearance']),
                                 nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
    if boss:
        with cc._core._builder(oc.CreateThreadMillingBuilder(op))as b:
            b.Geometry.HoleBossGeom.HoleBossGeomType=nx.CAM.HoleBossGeom.HoleBossTypes.ThreadedBoss
            cc._core._commit(b)
    attrs=dict(ThreadMajorDiameter=intent['major_mm'],ThreadMinorDiameter=intent['minor_mm'],
               ThreadPitch=intent['pitch_mm'],ThreadLength=depth)
    with cc._core._builder(oc.CreateThreadMillingBuilder(op))as b:
        fg=b.GetFeatureGeometry();fg.InitializeData(False)
        cc._core._clear_owned_hole_defaults(b,nx,part,op,{op.Tag},fg)
        features=list(fg.CreateFeatures([face],str(op.GetInProcessFeatureType())))
        if len(features)!=1:raise ValueError('thread recognition')
        f=fg.GeometryList.GetContents()[0].GetFeature()
        f.SetCoordinateSystem(nx.Point3d(*seg['center']),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
        area=str(f.GetMachiningArea(face))
        if area and len(row['segments'])>1:
            fg.SetMachiningArea(area)
            f=fg.GeometryList.GetContents()[0].GetFeature()
            f.SetCoordinateSystem(nx.Point3d(*seg['center']),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
        ev['thread_area']=area
        for k,v in attrs.items():f.OverrideAttributeValue(k,float(v))
        if boss:
            f.OverrideAttributeValue('ThreadRightHanded',True)
        fg.UseModelDepth=False
        for k in ('TopOffset','BottomOffset'):
            builder=getattr(b.CuttingParameters,k)
            builder.OffsetType=nx.CAM.VerticalPosition.OffsetTypes.Distance;builder.Distance=0.
        b.FeedsBuilder.SpindleRpmToggle=1
        cc._core._value(b.FeedsBuilder,'SpindleRpmBuilder',c['spindle_rpm'])
        for k,v in [('FeedCutBuilder',c['cut_feed']),('FeedEngageBuilder',c['approach_feed']),('FeedApproachBuilder',c['approach_feed']),('FeedRetractBuilder',c['retract_feed'])]:
            getattr(b.FeedsBuilder,k).Unit=nx.CAM.FeedRateUnit.PerMinute;cc._core._value(b.FeedsBuilder,k,v)
        nc=b.NonCuttingBuilder
        nc.TransferClearance.ClearanceType=nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane
        nc.TransferClearance.PlaneXform=plane
        nc.InitialType=nx.CAM.NcmHoleMachining.InitialTypes.Clearance;nc.FinalType=nx.CAM.NcmHoleMachining.FinalTypes.Clearance
        nc.TransferBetweenRegions.Type=nx.CAM.NcmTransfer.TransferTypes.Clearance
        b.CollisionCheck=True;nc.CollisionCheck=True;b.MotionOutput=nx.CAM.ThreadMillingBuilder.MotionOutputTypes.SingleMoves
        b.SpringPasses=0
        cc._core._commit(b)
    with cc._core._builder(oc.CreateThreadMillingBuilder(op))as b:
        f=b.GetFeatureGeometry().GeometryList.GetContents()[0].GetFeature()
        hg=b.Geometry.HoleBossGeom
        h=nx.CAM.HoleBossGeom
        hg.FormAndPitch=h.FormPitchTypes.Specify
        hg.SetForm(h.FormTypes.Metric,'')
        hg.Pitch=float(intent['pitch_mm'])
        hg.Rotation=h.RotationTypes.RightHand
        if not boss:
            hole,=hg.ThreadedHoleList.GetContents()
            hole.MajorDiameter=float(intent['major_mm'])
            hole.MinorDiameter=float(intent['minor_mm'])
            hole.Length=float(depth)
            hole.TapDrillSize=float(intent['pilot_mm'])
        b.CuttingParameters.PartStock.Value=0.
        # A helical lead below the symbolic thread terminus cuts into the unthreaded pilot.
        nc=b.NonCuttingBuilder
        for move in (nc.Engage,nc.InitialEngage,nc.Retract,nc.FinalRetract):
            move.EngRetType=nx.CAM.NcmHoleMachiningEngRet.EngRetTypes.Circular
            if not boss:move.StartFromCenter=True
        cc._core._commit(b)
    with cc._core._builder(oc.CreateThreadMillingBuilder(op)) as b:
        f=b.GetFeatureGeometry().GeometryList.GetContents()[0].GetFeature()
        hg=b.Geometry.HoleBossGeom
        ev['actual_thread']=dict(pitch=hg.Pitch,hand=str(hg.Rotation),right=str(nx.CAM.HoleBossGeom.RotationTypes.RightHand),form=str(hg.FormAndPitch))
        if abs(hg.Pitch-intent['pitch_mm'])>.00001 or str(hg.Rotation)!=str(nx.CAM.HoleBossGeom.RotationTypes.RightHand):
            raise ValueError('thread pitch or hand changed')
        ev['thread_path']=dict(center=seg['center'],axis=seg['axis'],external=boss,intent=intent)
        if boss:ev['thread_path']['boss_diameter_mm']=dia
        targets=(hg.ThreadedBossList if boss else hg.ThreadedHoleList).GetContents()
        if len(targets)!=1:raise ValueError('thread feature list mismatch')
        mach=targets[0].GetMachiningFeature()
        if face.Tag not in {x.Tag for x in mach.GetFaces()}:raise ValueError('thread face mismatch')
        if any(abs(f.GetAttributeDoubleValue(k)-v)>.00001 for k,v in attrs.items()):raise ValueError('thread attribute mismatch')
    op.SetUserAttribute('XC_P4_FEATURE',-1,row['feature_id'],nx.Update.Option.Now)
    op.SetUserAttribute('XC_P4_RULE',-1,row['rule'],nx.Update.Option.Now)
    return op

def summary(record,receipt=None):
    steps=[a for row in record['rows']for a in row['native']]
    warning=sum(a['status']=='WARNINGS' for a in steps)
    done=warning+sum(a['status']=='CHECKED' for a in steps)
    job=record.get(record.get('final_verification','original'),{});scan=job.get('residual',{})
    unresolved=job.get('motion',{}).get('unresolved')
    comp=sum(v.get('controller_compensation_verified') is False for v in job.get('motion',{}).get('operations',{}).values())
    more=''
    if any(r.get('kind')=='multi_island_floor' for r in record['rows']):
        more+='多岛型腔另查四角。圆刀无法形成理论尖角，须核对允许内圆角或安排清角，不能据此放行。'
    if record.get('stock_error'):more+='整件开粗未完成，'+str(record['stock_error'])[:120]+'。'
    if record.get('csv_frame'):
        csv=record['csv_frame']
        more+='CSV 原表进入试算的工序已生成 %d / %d 道，其中 %d 道有原生诊断。特殊参数、机床输出和装夹仍待核验。'%(
            sum(e.get('retained',False) for e in csv['steps']),csv['planned'],sum(bool(e.get('raw_diagnostics'))for e in csv['steps']))
    pending=record.get('csv_pending',[])
    if pending:
        more+='另有 %d 个特征的 %d 步原表工序未执行。'%(len(pending),sum(len(r['lines'])for r in pending))
        more+='。'.join(r['feature_id']+' '+msg for r in pending[:6] for msg in r['reasons'])+'。'
    if scan.get('boundary_or_nonmanifold_edges'):
        more+='原始 IPW 网格有 %d 条异常边，需复核。'%scan['boundary_or_nonmanifold_edges']
    if receipt is not None:
        import WorkbenchP4Audit as audit
        checks=receipt['checks']
        if audit.verified(receipt):
            more+='副本重开和刀位一致性已核对，整件三维复查 %d 道通过，原始诊断保留。'%len(checks)
        else:
            more+='副本重开或整件复查未通过，详见 review/receipt.json。'
    if job.get('thread_zones'):
        zone=job['thread_zones']
        more+='已核对 %d 道螺旋，差异中 %d 点位于标注螺纹范围，另有 %d 点未解释。未验证实际牙型。'%(
            len(zone['verified_helices']),len(zone['within_symbolic_thread']),len(zone['unexplained']))
    intro=('P4 原模板 %d 步，完整生成刀路 %d 步，其中有原生诊断 %d 步，未完成 %d 步。'%(
        len(steps),done,warning,len(steps)-done)) if steps else ('仅验证框槽原表。' if any(e['source']['process_type'] in ('301','303','503') for e in record.get('csv_frame',{}).get('steps',[])) else '仅验证孔加工原表。' if any(e['source']['process_type'] in ('11','12','13','17','18','29') for e in record.get('csv_frame',{}).get('steps',[])) else '仅验证外形原表。')
    return intro+('保留 %d 道工序，含补加工 %d 道。残料采样 %s 点，疑似缺料 %s 点，刀位未核实 %s 道。'
            '多段孔可拆为多道工序。含刀补 %d 道，按零磨损核对刀心轨迹，未验证机床刀补。使用测试刀具及虚拟装夹，仅供验证。')%(
          len(record['operations']),record.get('retained_repair_count',0),
          scan.get('stock','未检查'),scan.get('missing','未检查'),len(unresolved) if unresolved is not None else '未知',comp)+more
