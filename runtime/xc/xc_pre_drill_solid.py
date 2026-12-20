"""Operation-local solid for pre-drill material in the existing XC +Z route.
The parent WORKPIECE and hole cycles keep the original solid. Only the selected
milling operations use this hidden, transaction-owned derivative.
"""
import math
import uuid
import xc_thread_persistence as store

ROLE='xc.pre_drill_solid/1.0'
MARK='XC_PRE_DRILL_SOLID_V1'
OWNER='XC_PRE_DRILL_OWNER_V1'
KINDS=('rough','steep_finish','shallow_finish')

def require(ok,message):
    if not ok:raise ValueError(message)

def finite(x):
    return type(x) in (float,int) and math.isfinite(x)

def same(a,b,tol=1.e-6):
    return len(a)==len(b) and all(finite(x) and finite(y) and abs(x-y)<=tol for x,y in zip(a,b))

def descriptors(spec,body,nx,uf):
    faces={int(f.Tag):f for f in body.GetFaces()}
    walls=spec['thread_wall_stock'];caps=spec['thread_blind_caps']
    blind={c['source_face_tag']:c for c in caps}
    owners={w['face_tag'] for w in walls}
    require(len(owners)==len(walls) and owners<=set(faces) and len(blind)==len(caps) and
            bool(blind) and set(blind)<=owners,'Incomplete or duplicate pre-drill wall ownership')
    seen=set();rows=[]
    for w in walls:
        wall=faces[w['face_tag']];cap=blind.get(w['face_tag'])
        major,minor=w['nominal_diameter_mm'],w['pilot_diameter_mm']
        require(all(finite(v) for v in (major,minor,w['stock_mm'])) and 0<minor<major
                and abs(major-minor-2*w['stock_mm'])<1.e-8,'Invalid pilot or radial stock')
        typ,pt,axis,box,r,_,sense=uf.Modeling.AskFaceData(wall.Tag)
        x,y=pt[:2];lo,hi=box[2],box[5]
        require(typ==16 and sense==-1 and abs(abs(axis[2])-1)<1.e-8 and abs(r*2-major)<1.e-7 and
                hi>lo and same(box,[x-r,y-r,lo,x+r,y+r,hi]),'Expected an internal axial cylinder')
        edges=list(wall.GetEdges())
        require(len(edges)==2 and all(e.SolidEdgeType==nx.Edge.EdgeType.Circular and
                abs(e.GetLength()-math.pi*major)<1.e-6 for e in edges),'Incomplete pre-drill cylinder')
        if cap:
            floor=cap['floor_face_tag']
            require(floor in faces and floor not in seen and floor not in owners,'Missing or duplicate blind floor')
            seen.add(floor)
            data=uf.Modeling.AskFaceData(floor)
            floor_edges=list(faces[floor].GetEdges())
            require(data[0]==22 and same(data[3],[x-r,y-r,lo,x+r,y+r,lo]) and
                    len(floor_edges)==1 and floor_edges[0].Tag in {e.Tag for e in edges} and
                    same([*cap['center_xy'],cap['diameter_mm'],cap['bottom_z'],cap['entry_z'],cap['depth_mm']],
                         [x,y,major,lo,hi,hi-lo]),'Blind guard does not match the native cylinder and floor')
        rows.append(dict(center_xy=[x,y],bottom_z=lo,entry_z=hi,nominal_mm=major,pilot_mm=minor,
                         termination='blind' if cap else 'through'))
    return sorted(rows,key=lambda v:(*v['center_xy'],v['bottom_z']))

def delta(rows):
    return sum(math.pi*(r['entry_z']-r['bottom_z'])*(r['nominal_mm']**2-
               (r['pilot_mm']**2 if r['termination']=='through' else 0.))/4 for r in rows)

def volume(body,uf):
    v=float(uf.Modeling.AskMassProps3d([body.Tag],1,1,4,1.,1,[.999]+[0.]*10)[0][1])*1.e9
    require(math.isfinite(v) and v>0,'Invalid solid volume')
    return v

def fingerprint(body,uf):
    # Tag-independent geometry witnesses, including a 3x3 UV grid for splines.
    # This is an edit detector, not a global machining tolerance.
    def q(x):
        require(finite(x),'Nonfinite pre-drill geometry')
        v=round(x,6)
        return v if v else 0.
    records=[]
    for f in body.GetFaces():
        typ,point,direction,bounds,r,r2,sense=uf.Modeling.AskFaceData(f.Tag)
        row=[int(typ),[q(x) for x in bounds],q(r),q(r2),int(sense),
             sorted([str(e.SolidEdgeType),q(e.GetLength())] for e in f.GetEdges())]
        if typ==43:
            u0,u1,v0,v1=uf.Modeling.AskFaceUvMinmax(f.Tag)
            row.append([[q(x) for x in uf.Modeling.AskFaceProps(f.Tag,[u0+(u1-u0)*u,v0+(v1-v0)*v])[0]]
                        for u in (.2,.5,.8) for v in (.2,.5,.8)])
        records.append(row)
    return store.digest(dict(faces=sorted(records),volume=round(volume(body,uf),4)))

def verify_shape(body,guard,rows,uf,nx):
    require(guard.Tag!=body.Tag and guard.IsSolidBody and guard.IsBlanked and not guard.IsOccurrence
            and guard.OwningPart.Tag==body.OwningPart.Tag,'Invalid pre-drill target or owner')
    faces=list(guard.GetFaces())
    require(len(faces)==len(body.GetFaces())-2*sum(r['termination']=='blind' for r in rows),
            'Unexpected topology in pre-drill solid')
    extra=volume(guard,uf)-volume(body,uf)
    require(abs(extra-delta(rows))<=max(1.e-4,delta(rows)*1.e-7),'Pre-drill retained volume mismatch')
    for row in rows:
        x,y=row['center_xy'];lo=row['bottom_z'];hi=row['entry_z'];z=(lo+hi)*.5
        blind=row['termination']=='blind';pr=row['pilot_mm']/2;mr=row['nominal_mm']/2
        require(uf.Modeling.AskPointContainment([x,y,z],guard.Tag)==(1 if blind else 2),
                'Pre-drill center is not protected as planned')
        require(all(uf.Modeling.AskPointContainment([x+dx*(pr+mr)*.5,y+dy*(pr+mr)*.5,z],guard.Tag)==1
                    for dx,dy in ((1,0),(-1,0),(0,1),(0,-1))),'Thread stock ring is not retained')
        if not blind:
            hits=[]
            for face in faces:
                d=uf.Modeling.AskFaceData(face.Tag)
                if d[0]==16 and d[6]==-1 and same(d[3],[x-pr,y-pr,lo,x+pr,y+pr,hi]) and abs(d[4]-pr)<1.e-7:
                    hits.append(face)
            require(len(hits)==1 and len(hits[0].GetEdges())==2 and
                    all(e.SolidEdgeType==nx.Edge.EdgeType.Circular and abs(e.GetLength()-2*math.pi*pr)<1.e-6
                        for e in hits[0].GetEdges()),'Missing full pilot cylinder on pre-drill solid')
    return extra

def create(specs,body,nx,uf):
    chosen=[s for s in specs if s.get('thread_stock_strategy')==ROLE]
    if not chosen:return None
    import NXOpen.Features,NXOpen.GeometricUtilities
    names=[s['name'] for s in chosen]
    require(len(set(names))==len(names) and all(s['kind']=='shallow_finish' for s in chosen),'Invalid pre-drill owners')
    rows=descriptors(chosen[0],body,nx,uf)
    require(all(descriptors(s,body,nx,uf)==rows for s in chosen[1:]),'Pre-drill geometry differs between operations')
    p=body.OwningPart;original=fingerprint(body,uf)
    b=p.Features.CreateExtractFaceBuilder(nx.Features.Feature.Null)
    try:
        b.Associative=False;b.Type=nx.Features.ExtractFaceBuilder.ExtractType.Body
        b.ExtractBodyCollector.ReplaceRules([p.ScRuleFactory.CreateRuleBodyDumb([body],False)],False)
        copies=b.CommitFeature().GetBodies()
        require(len(copies)==1 and copies[0].Tag!=body.Tag and copies[0].IsSolidBody,'Expected one independent solid')
        guard=copies[0]
    finally:b.Destroy()
    for row in rows:
        changes=[('Unite',row['nominal_mm'])]
        if row['termination']=='through':changes.append(('Subtract',row['pilot_mm']))
        for kind,d in changes:
            b=p.Features.CreateCylinderBuilder(nx.Features.Feature.Null)
            try:
                b.Origin=nx.Point3d(*map(float,[*row['center_xy'],row['bottom_z']]))
                b.Direction=nx.Vector3d(0.,0.,1.)
                b.Diameter.RightHandSide=format(d,'.15g')
                b.Height.RightHandSide=format(row['entry_z']-row['bottom_z'],'.15g')
                b.BooleanOption.Type=getattr(nx.GeometricUtilities.BooleanOperation.BooleanType,kind)
                b.BooleanOption.SetTargetBodies([guard])
                changed=b.CommitFeature().GetBodies()
                require(len(changed)==1 and changed[0].Tag!=body.Tag,'Unexpected pre-drill Boolean result')
                guard=changed[0]
            finally:b.Destroy()
    guard.Blank();guard.SetName(chosen[0]['name']+'_PRE_DRILL')
    verify_shape(body,guard,rows,uf,nx)
    require(fingerprint(body,uf)==original,'Source geometry changed while creating the pre-drill target')
    record=dict(schema=ROLE,id=uuid.uuid4().hex,operations=names,source_hash=original,
                geometry_hash=fingerprint(guard,uf),holes=rows)
    store.write(guard,MARK,record,nx)
    return guard

def bind(builder,op,spec,body,guard,nx):
    require(spec.get('thread_stock_strategy')==ROLE and guard is not None,'Missing pre-drill solid')
    record=store.read(guard,MARK)
    require(record['schema']==ROLE and op.Name in record['operations'] and op.Name==spec['name'],'Wrong pre-drill owner')
    g=builder.PartGeometry;sets=[s for s in g.GeometryList.GetContents() if s]
    require(len(sets)==1 and [int(o.Tag) for o in sets[0].GetItems()]==[int(body.Tag)],
            'Expected one inherited workpiece, found '+repr([[int(o.Tag) for o in gs.GetItems()] for gs in sets]))
    # Replace the existing selection, never delete an inherited geometry set.
    gs=sets[0];gs.Selection.Clear();gs.Selection.Add([guard])
    gs.CustomStock=False;gs.CustomPartOffset=False
    op.SetUserAttribute(OWNER,-1,record['id'],nx.Update.Option.Now)

def read(builder,spec,body):
    import NXOpen as nx,NXOpen.UF
    uf=nx.UF.UFSession.GetUFSession()
    sets=[s for s in builder.PartGeometry.GeometryList.GetContents() if s]
    require(len(sets)==1 and not sets[0].CustomStock and not sets[0].CustomPartOffset,
            'Pre-drill solid requires a single unmodified geometry set')
    items=list(sets[0].GetItems())
    require(len(items)==1 and isinstance(items[0],nx.Body),'Missing or mixed pre-drill solid geometry')
    guard=items[0];record=store.read(guard,MARK)
    require(record and record['schema']==ROLE and spec['name'] in record['operations'],'Invalid pre-drill solid ownership')
    rows=descriptors(spec,body,nx,uf)
    require(rows==record['holes'] and fingerprint(body,uf)==record['source_hash'] and
            fingerprint(guard,uf)==record['geometry_hash'],'Pre-drill geometry changed')
    extra=verify_shape(body,guard,rows,uf,nx)
    return dict(geometry_representation=ROLE,source_body_tag=int(body.Tag),target_body_tag=int(guard.Tag),
                guard_id=record['id'],operations=record['operations'],holes=rows,
                added_volume_mm3=extra,expected_volume_mm3=delta(rows),native_geometry_verified=True,
                source_geometry_unchanged=True,material_retention_verified=False)

def validate_binding(op,guard,source,record,uf):
    require(record['schema']==ROLE and op.Name in record['operations'] and
            op.GetStringUserAttribute(OWNER,-1)==record['id'],'孔加工保护实体与工序关联已变化')
    require(guard.IsBlanked and guard.IsSolidBody and not guard.IsOccurrence and guard.Tag!=source.Tag and
            guard.OwningPart.Tag==source.OwningPart.Tag and fingerprint(guard,uf)==record['geometry_hash']
            and fingerprint(source,uf)==record['source_hash'],'孔加工保护实体或原零件已改变，请重新编程')
