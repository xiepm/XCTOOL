"""Snapshot auxiliary XC CAM geometry, never a machining-quality acceptance."""
import math
from WorkbenchProcess import identity

ROLE='XC_BLIND_CAP_ROLE'
OWNER='XC_BLIND_CAP_OPERATION'
BUILDERS={'CavityMilling':'CreateCavityMillingBuilder',
          'ZLevelMilling':'CreateZlevelMillingBuilder',
          'SurfaceContour':'CreateSurfaceContourBuilder'}

def _attribute(obj,title):
    # Missing optional XC markers are normal; unreadable existing markers are not.
    if not any(a is not None and a.Title==title for a in obj.GetUserAttributes()):return None
    return obj.GetStringUserAttribute(title,-1)

def _point(p):return [float(p.X),float(p.Y),float(p.Z)]

def _finite(values):
    if any(not math.isfinite(float(v)) for v in values):raise ValueError('辅助几何含非有限坐标')
    return list(values)

def _curve(obj,uf):
    kind=type(obj).__name__
    if kind=='Line':return dict(tag=int(obj.Tag),kind=kind,start=_finite(_point(obj.StartPoint)),end=_finite(_point(obj.EndPoint)))
    if kind=='Edge':
        a,b=obj.GetVertices()
        faces=[uf.Modeling.AskFaceData(f.Tag) for f in obj.GetFaces()]
        return dict(tag=int(obj.Tag),kind=kind,edge_type=str(obj.SolidEdgeType),
                    vertices=[_point(a),_point(b)],length=float(obj.GetLength()),
                    adjacent_faces=[dict(type=int(f[0]),point=list(f[1]),normal=list(f[2]),bounds=list(f[3]),radius=float(f[4])) for f in faces],
                    scope='native_edge_length_vertices_and_adjacent_faces_not_exact_spline_hash')
    if kind=='Arc':
        return dict(tag=int(obj.Tag),kind=kind,center=_finite(_point(obj.CenterPoint)),
                    radius=float(obj.Radius),start_angle=float(obj.StartAngle),end_angle=float(obj.EndAngle),
                    matrix=_finite(uf.Csys.AskMatrixValues(uf.Curve.AskArcData(obj.Tag).MatrixTag)))
    raise ValueError('XCTOOL 边界快照尚不支持 '+kind+'；请复核原生边界，旧材料与 NC 不能继续沿用')

def _cap(body,uf):
    faces=[]
    for face in body.GetFaces():
        raw=uf.Modeling.AskFaceData(face.Tag)
        edges=[]
        for edge in face.GetEdges():
            a,b=edge.GetVertices()
            edges.append(dict(tag=int(edge.Tag),kind=str(edge.SolidEdgeType),
                              length=float(edge.GetLength()),vertices=[_point(a),_point(b)]))
        faces.append(dict(tag=int(face.Tag),type=int(raw[0]),point=_finite(raw[1]),normal=_finite(raw[2]),
                          bounds=_finite(raw[3]),radius=float(raw[4]),radius2=float(raw[5]),sense=int(raw[6]),
                          edges=sorted(edges,key=lambda x:x['tag'])))
    return dict(tag=int(body.Tag),role=_attribute(body,ROLE),operation=_attribute(body,OWNER),
                solid=bool(body.IsSolidBody),faces=sorted(faces,key=lambda x:x['tag']))

def _sets(op,setup):
    factory=BUILDERS.get(type(op).__name__)
    if not factory:raise ValueError('孔口封盖所属工序类型已变化：'+op.Name)
    b=getattr(setup.CAMOperationCollection,factory)(op)
    try:
        return [dict(items=sorted(int(o.Tag) for o in s.GetItems()),custom_stock=bool(s.CustomStock),
                     initial_stock=float(s.InitialStock),final_stock=float(s.FinalStock),
                     custom_offset=bool(s.CustomPartOffset),offset=float(s.PartOffset))
                for s in b.PartGeometry.GeometryList.GetContents() if s]
    finally:b.Destroy()

def _solid_bindings(part,ops,nx,uf):
    """Validate native source, geometry membership and the stored group of owners."""
    import xc_pre_drill_solid as guard
    registry={}
    for body in part.Bodies:
        proof=guard.store.read(body,guard.MARK)
        if proof is None:continue
        key=proof['id']
        if key in registry:raise ValueError('孔加工保护实体身份重复')
        registry[key]=(body,proof)
    found={key:[] for key in registry}
    result={}
    for op in ops:
        key=_attribute(op,guard.OWNER)
        if key is None:continue
        if key not in registry:raise ValueError('找不到当前工序的孔加工保护实体')
        body,proof=registry[key]
        sets=_sets(op,part.CAMSetup)
        if len(sets)!=1 or sets[0]['items']!=[int(body.Tag)] or sets[0]['custom_stock'] or sets[0]['custom_offset']:
            raise ValueError('孔加工保护实体绑定或余量已改变，请重新编程')
        group=op.GetParent(nx.CAM.CAMSetup.View.Geometry)
        builder=part.CAMSetup.CAMGroupCollection.CreateMillGeomBuilder(group)
        try:
            items=[item for gs in builder.PartGeometry.GeometryList.GetContents() if gs for item in gs.GetItems()]
            if len(items)!=1 or not isinstance(items[0],nx.Body) or not items[0].IsSolidBody:
                raise ValueError('孔加工保护实体缺少原工件')
            source=items[0]
        finally:builder.Destroy()
        guard.validate_binding(op,body,source,proof,uf)
        found[key].append(identity(op))
        result[int(op.Tag)]=dict(id=key,target_tag=int(body.Tag),source_tag=int(source.Tag),
            geometry_hash=proof['geometry_hash'],source_hash=proof['source_hash'],part_sets=sets)
    for key,(_,proof) in registry.items():
        if sorted(found[key])!=sorted(proof['operations']):raise ValueError('孔加工保护工序缺失或重复，请重新核对')
    return result

def step_bindings(part,ops,nx):
    if not any(a and a.Title=='XC_OPEN_STEP_V1' for op in ops for a in op.GetUserAttributes()):return {}
    import xc_open_step
    return xc_open_step.check_part(part,ops,nx)

def check_guards(part,ops,nx,uf,*,positions=None):
    # Old jobs have neither record. Do not load the XC adapter for unrelated CAM.
    # Step positions are local to each member and are not part of the UF edge coordinates.
    steps=step_bindings(part,ops,nx)
    if positions is not None:positions.update(steps)
    active=any(a and a.Title=='XC_PRE_DRILL_SOLID_V1' for b in part.Bodies for a in b.GetUserAttributes())
    return _solid_bindings(part,ops,nx,uf) if active or any(_attribute(o,'XC_PRE_DRILL_OWNER_V1') is not None for o in ops) else {}

def collect(part,ops,nx,uf):
    """Changes conservatively invalidate old evidence, including removed membership.

    Covers owned entry caps, pre-drill solids and primitive exterior boundaries.
    It neither hashes arbitrary free-form surfaces nor certifies regenerated paths.
    """
    caps=[_cap(body,uf) for body in part.Bodies if _attribute(body,ROLE) is not None]
    owners={c['operation'] for c in caps}
    records=[]
    positions={}
    guarded=check_guards(part,ops,nx,uf,positions=positions)
    for op in ops:
        record=dict(tag=int(op.Tag),name=identity(op))
        if int(op.Tag) in positions:record['open_step']=positions[int(op.Tag)]
        if int(op.Tag) in guarded:record['pre_drill_solid']=guarded[int(op.Tag)]
        if identity(op) in owners:record['cap_part_sets']=_sets(op,part.CAMSetup)
        tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        source=_attribute(tool,'XC_TOOL_SOURCE_ID') if tool else None
        if source and type(op).__name__ in ('FaceMilling','PlanarMilling'):
            boundaries=[]
            for name in (('BLANK',) if type(op).__name__=='FaceMilling' else ('PART','BLANK')):
                gt=getattr(nx.UF.Cam.GeomType,name)
                count,tags=uf.Cambnd.AskBoundaries(op.Tag,gt)
                if count!=len(tags):raise ValueError('原生边界数量不一致')
                for tag in tags:
                    n,items=uf.Cambnd.AskBoundaryItems(tag)
                    if n!=len(items):raise ValueError('原生边界成员数量不一致')
                    data=uf.Cambnd.AskBoundaryData(tag)
                    boundaries.append(dict(geometry=name,material_side=str(data.MaterialSide),
                        plane_type=str(data.PlaneType),ignore_holes=bool(data.IgnoreHoles),
                        ignore_islands=bool(data.IgnoreIslands),ignore_chamfers=bool(data.IgnoreChamfers),
                        members=[_curve(nx.TaggedObjectManager.GetTaggedObject(uf.Cambnd.AskItemEntity(i)),uf) for i in items]))
            record['boundaries']=boundaries
        if len(record)>2:records.append(record)
    return dict(schema='xcwb.auxiliary_geometry/1.0',caps=sorted(caps,key=lambda x:x['tag']),operations=records)
