"""Guided undercuts on the original CONTOUR_PROFILE operation, batch validation only.

An auxiliary sheet gives the drive height; its native check alone cannot qualify a part.
The caller must also validate the complete path against the actual finished solid.
"""
import math

def targets(row,fs,bounds,levels):
    if row['kind']=='dovetail_slot':
        sides=sorted([f for f in fs if f['bounds'][5]-f['bounds'][2]>.001],key=lambda x:x['bounds'][0])
        floor,=[f for f in fs if f['normal'][2]>.9999]
        box=floor['bounds']
        if (len(sides)!=2 or any(q['uf_type']!=22 or abs(q['bounds'][1]-bounds[1])>.001 or
            abs(q['bounds'][4]-bounds[4])>.001 for q in fs)):
            raise ValueError('requires a straight, open-ended dovetail along Y')
        base=row['undercut_tool']
        radius=base['dimensions_mm']['D']/2
        h=bounds[5]-box[2]
        slope=math.tan(math.radians(90.-base['taper']))
        if (h<=0 or h>15 or abs(h-base['dimensions_mm']['FL'])>.001 or radius-20*slope<=0 or
            radius-h*slope<=base['shank']/2 or not 2*radius<box[3]-box[0]<4*radius):
            raise ValueError('dovetail taper or reach')
        for j,wall in enumerate(sides):
            b=wall['bounds']
            if (abs(b[0 if j==0 else 3]-box[0 if j==0 else 3])>.001 or abs(b[2]-box[2])>.001
                 or abs(b[5]-bounds[5])>.001 or abs(b[3]-b[0]-h*slope)>.001 or
                 wall['normal'][2]>=0 or abs(wall['normal'][1])>.0001):
                raise ValueError('mismatched flank')
        t=dict(base,selected_id=base['selected_id']+':5P',name='SIM_FORM_5P',negative_taper=True,
               dimensions_mm=dict(base['dimensions_mm'],L=20.),stickout=18.,taper=base['taper']-90.)
        return [dict(guided=True,x=x,y0=bounds[1]-radius-16.,y1=bounds[4]+radius+16.,z=box[2],tool=t)
                for x in (box[0]+radius,box[3]-radius)]
    if row['kind']!='internal_radial_groove':raise ValueError('unsupported guide')
    t=row['tools'][0]
    if t['sourcekind']!='slot':raise ValueError('T tool required')
    d=t['dimensions_mm'];opening=row['dimensions']['inner_diameter_mm']/2
    cut=levels(row,fs,bounds,t)
    if len(cut)<2 or opening-d['D']/2<=1.5 or bounds[5]-cut[-1]['z']+2.>=t['stickout']:
        raise ValueError('entry or stickout')
    # The following PLANAR_PROFILE reaches full depth and profile. Leave .2 on the wall here.
    output=[]
    for level in cut:
        reach=level['radius']-opening-.2
        if reach<=0:raise ValueError('no wall stock')
        n=math.ceil(reach/min(3.,d['FL']))
        for i in range(1,n+1):
            output.append(dict(guided=True,x=level['cx'],y=level['cy'],z=level['z'],tool=t,
                radius=opening+reach*i/n-d['D']/2,entry_limit=opening-d['D']/2))
    return output

def make(ctx,nx,row,t,a):
    import WorkbenchOriginal as orig,complex_cam as cc
    cam=nx.CAM
    op=orig.create(ctx,nx,row,t,a)
    part=ctx['part'];c=ctx['cfg'];oc=ctx['setup'].CAMOperationCollection
    uf=nx.UF.UFSession.GetUFSession()
    guide=a['guide'];x,z=guide['x'],guide['z']
    curves=[]
    if 'radius' not in guide:
        start=nx.Point3d(x,guide['y0'],z)
        end=nx.Point3d(x,guide['y1'],z)
        curves.append(part.Curves.CreateLine(start,end))
    else:
        y=guide['y'];r=guide['radius']
        center=nx.Point3d(x,y,z)
        u=nx.Vector3d(1.,0.,0.)
        v=nx.Vector3d(0.,1.,0.)
        start=nx.Point3d(x+1.,y,z)
        pt=nx.Point3d(x+r,y,z)
        curves.append(part.Curves.CreateLine(start,pt))
        curves.append(part.Curves.CreateArc(center,u,v,r,0.,math.pi))
        # An open drive chain keeps the plunge and lift in the pilot, never at the groove OD.
        curves.append(part.Curves.CreateArc(center,u,v,r,math.pi,2*math.pi-.024))
        curves.append(part.Curves.CreateLine(nx.Point3d(x+r*math.cos(.024),y-r*math.sin(.024),z),nx.Point3d(x+1.,y-.25,z)))
    section=part.Sections.CreateSection(.001,.001,.5)
    rule=part.ScRuleFactory.CreateRuleCurveDumb(curves)
    section.AddToSection([rule],curves[0],None,None,start,nx.Section.Mode.Create,False)
    for item in curves:item.Blank()
    pnt=nx.Point3d(x,guide.get('y',(ctx['bounds'][1]+ctx['bounds'][4])/2),z)
    extent=max(guide.get('radius',0.)+30.,(ctx['bounds'][4]-ctx['bounds'][1])*.5+70.)
    circ=part.Curves.CreateArc(pnt,nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.),extent,0.,2*math.pi)
    bp=part.Features.CreateBoundedPlaneBuilder(None)
    try:
        rule=part.ScRuleFactory.CreateRuleCurveDumb([circ])
        bp.BoundingCurves.AddToSection([rule],circ,None,None,pnt,nx.Section.Mode.Create,False)
        sheet,=bp.CommitFeature().GetBodies()
    finally:bp.Destroy()
    sheet.SetName('XC_GUIDE_'+op.Name)
    sheet.Blank();circ.Blank()
    with cc._core._builder(oc.CreateBuilder(op)) as b:
        b.DriveMethod=cam.SurfaceContourBuilder.DriveMethodTypes.Curve
        if set(cc._core._tags(b.PartGeometry))!={ctx['body'].Tag}:raise ValueError('unexpected part geometry')
        gs0,=b.PartGeometry.GeometryList.GetContents()
        gs0.Selection.Clear()
        cc._core._geometry_binding(b,'PartGeometry',[sheet])
        dm=b.DmcurveBuilder
        item=dm.CreateDpmcvDriveCurve(section)
        dm.DpmcvDriveCurves.Append(item)
        dm.DpmcvStepType=cam.DmCurveBuilder.DpmcvStepTypes.Tolerance
        cc._core._value(dm,'DpmcvStepTolBuilder',.001)
        direction=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
        if b.ToolAxisFixed is None:b.ToolAxisVariable.ToolAxisType=cam.ToolAxisVariable.Types.Fixed
        else:
            b.ToolAxisFixed.ToolAxisType=cam.ToolAxisFixed.Types.Fixed
            b.ToolAxisFixed.Vector=direction
        b.ProjectionVector.DpmProjType=cam.ProjVecCiBuilder.DpmProjTypes.ProjVecToolAxis
        orig.feeds(b,c,cc,nx)
        cc._core._length_value(b.CutParameters,'PartStock',0.,cam)
        nc=b.NonCuttingBuilder
        nc.CollisionCheck=True
        top=ctx['bounds'][5]+c['stock_top']+c['clearance']
        field=nc.TransferCommonClearanceBuilder
        field.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
        field.PlaneXform=part.Planes.CreatePlane(nx.Point3d(0.,0.,top),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
        for k in ('EngageOpenAreaBuilder','EngageInitialBuilder','RetractOpenAreaBuilder','RetractFinalBuilder'):
            getattr(nc,k).EngRetType=cam.NcmScEngRetBuilder.EngRetTypes.PlungeLift
        cg=b.CheckGeometry;gs=cg.CreateGeometrySet();gs.Selection.Add(ctx['fixtures']);cg.GeometryList.Append(gs)
        cc._core._commit(b)
    cc._shallow_native_controls(op,uf,True)
    with cc._core._builder(oc.CreateBuilder(op)) as b:
        if set(cc._core._tags(b.PartGeometry))!={sheet.Tag} or b.DmcurveBuilder.DpmcvDriveCurves.Length!=1:
            raise ValueError('CAM guide readback')
    return op

def validate(guide,path):
    text=path.read_text('gb18030')
    xyz=[list(map(float,l[5:].split(',')))[:3]for l in text.splitlines()if l.startswith('GOTO/')]
    if not xyz or not all(math.isfinite(x) for p in xyz for x in p):raise ValueError('empty guide')
    if any(abs(p[2]-guide['z'])>.0002 for p in xyz[1:-1]) or min(xyz[0][2],xyz[-1][2])<=guide['z']:
        raise ValueError('unexpected guided height')
    if any(math.dist(a[:2],b[:2])>.0002 for a,b in ((xyz[0],xyz[1]),(xyz[-2],xyz[-1]))):
        raise ValueError('non axial transfer')
    if 'radius' in guide:
        radii=[math.hypot(x-guide['x'],y-guide['y'])for x,y,z in xyz]
        if max(radii[:2]+radii[-2:])>=guide['entry_limit'] or len(xyz)<7 or any(abs(r-guide['radius'])>.0002 for r in radii[2:-2]):
            raise ValueError('unsafe radial entry or profile')
        arcs=[list(map(float,l[7:].split(',')))for l in text.splitlines()if l.startswith('CIRCLE/')]
        if len(arcs)!=len(radii[2:-2])-1 or any(math.dist(arc[:3],[guide['x'],guide['y'],guide['z']])>.0002 or
           abs(arc[6]-guide['radius'])>.0002 or arc[3:6]!=[0.,0.,-1.]for arc in arcs):raise ValueError('missing circular coverage')
        angles=[math.atan2(p[1]-guide['y'],p[0]-guide['x'])for p in xyz[2:-2]]
        sweep=sum((b-a)%(2*math.pi) for a,b in zip(angles,angles[1:]))
        if abs(sweep-(2*math.pi-.024))>.0002:raise ValueError('partial arc')
    else:
        if len(xyz)!=4 or any(abs(p[0]-guide['x'])>.0002 for p in xyz) or any(abs(a-b)>.0002 for a,b in
            zip(sorted(p[1]for p in xyz[1:3]),[guide['y0'],guide['y1']])):raise ValueError('dovetail flank mismatch')
    return True
