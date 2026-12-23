"""Read and preserve an explicit NX +Z setup in the existing complex executor.

The rectangular blank qualification is an execution boundary, not a part feature
classifier. No invisible fallback from existing NX geometry to an AutoBlock.
"""
import copy
import math

CONTRACT='xc.nx_setup.v1'
AXES=('NegativeX','PositiveX','NegativeY','PositiveY','NegativeZ','PositiveZ')

def require(ok,message):
    if not ok:raise ValueError(message)

def xyz(p):return [float(p.X),float(p.Y),float(p.Z)]

def tags(geometry):
    return sorted({int(o.Tag) for s in geometry.GeometryList.GetContents() if s for o in s.GetItems()})

def exact_bounds(body,uf,*,face=False):
    """UF exact extrema in ABS, even if the user has rotated the WCS."""
    identity=[1.,0.,0.,0.,1.,0.,0.,0.,1.]
    def aligned(dirs):
        return all(abs(a-b)<1.e-12 for a,b in zip([v for row in dirs for v in row],identity))
    minimum,dirs,span=uf.ModlGeneral.AskBoundingBoxExact(body.Tag,0)
    if not aligned(dirs):
        matrix=uf.Csys.CreateMatrix(identity)
        frame=uf.Csys.CreateTempCsys([0.,0.,0.],matrix)
        try:minimum,dirs,span=uf.ModlGeneral.AskBoundingBoxExact(body.Tag,frame)
        finally:uf.Obj.DeleteObject(frame)
    require(aligned(dirs) and all(math.isfinite(v) for v in minimum) and
            all(math.isfinite(v) and (v>=0 if face else v>0) for v in span),'NX 无法精确测量实体的绝对坐标包络')
    return list(minimum)+[a+b for a,b in zip(minimum,span)]


def verify_envelope(box,target):
    # Measurement noise only. Never use the modeling tolerance as extra stock.
    errors=[]
    for i in range(3):
        for j,gap in enumerate((box[i]-target[i],target[i+3]-box[i+3])):
            if not math.isfinite(gap) or gap>1.e-5:
                errors.append('%s%s 少 %.7g mm'%('XYZ'[i],'-+'[j],gap))
    require(not errors,'NX 毛坯未包容目标实体，'+'，'.join(errors)+'。请核对 WORKPIECE 毛坯和六向余量')


def visible_targets(part,nx,binding):
    excluded=excluded_bodies(binding)
    visible=[b for b in part.Bodies if not b.IsBlanked and part.Layers.GetState(b.Layer)!=nx.Layer.State.Hidden
             and int(b.Tag) not in excluded]
    if len(visible)!=1 or not visible[0].IsSolidBody or visible[0].IsOccurrence:return []
    target=(binding or {}).get('body')
    if target and int(visible[0].Tag)!=target['tag']:return []
    return visible


def selected_target(part,nx,binding):
    targets=visible_targets(part,nx,binding)
    require(len(targets)==1,'请显示 WORKPIECE 的目标实体，将包容块绑定到毛坯几何并隐藏无关实体或片体')
    return targets[0]


def body_record(body,uf,rectangular=False):
    bounds=exact_bounds(body,uf)
    faces=[]
    for f in body.GetFaces():
        data=uf.Modeling.AskFaceData(f.Tag)
        faces.append([int(f.Tag),int(data[0]),list(data[1]),list(data[2]),list(data[3]),float(data[4]),float(data[5]),int(data[6])])
    if rectangular:
        require(len(faces)==6,'绑定的毛坯目前须为完整的六面长方体；不能用包围盒替换任意实体毛坯')
        planes=set()
        # Check planar location against exact extrema. UF face boxes can be padded.
        tol=min(.001,max(1.e-5,uf.Modeling.AskDistanceToleranceOfPart(body.OwningPart.Tag)))
        coordinates=list(bounds)
        for _,typ,point,normal,box,_,_,_ in faces:
            require(typ==22,'实体毛坯须为平面长方体')
            axis=max(range(3),key=lambda i:abs(normal[i]))
            require(abs(abs(normal[axis])-1)<1e-8 and sum(abs(normal[i]) for i in range(3) if i!=axis)<1e-8,
                    '实体毛坯须与绝对 XYZ 对齐')
            side=min((0,1),key=lambda side:abs(point[axis]-bounds[axis+3*side]))
            k=axis+3*side
            require(abs(point[axis]-bounds[k])<=tol,'毛坯平面与精确包络不一致，偏差 %.7g mm'%abs(point[axis]-bounds[k]))
            # Use the conservative limit of the supporting plane and the solid.
            coordinates[k]=(min if side else max)(point[axis],bounds[k])
            planes.add((axis,side))
        bounds=coordinates
        require(len(planes)==6,'毛坯六个外平面不完整')
    return dict(tag=int(body.Tag),bounds=bounds,faces=sorted(faces))

def capture(part,nx,mcs_tag):
    import NXOpen.UF, NXOpen.Layer
    uf=nx.UF.UFSession.GetUFSession();setup=part.CAMSetup
    groups=list(setup.CAMGroupCollection)
    candidates=[g for g in groups if int(g.Tag)==int(mcs_tag)]
    require(len(candidates)==1 and type(candidates[0]).__name__=='OrientGeometry','来源 MCS 已失效')
    mcs=candidates[0]
    b=setup.CAMGroupCollection.CreateMillOrientGeomBuilder(mcs)
    try:
        require(b.Mcs is not None,'来源 MCS 没有坐标系')
        r=b.Mcs.Orientation.Element
        matrix=[float(getattr(r,k)) for k in ('Xx','Xy','Xz','Yx','Yy','Yz','Zx','Zy','Zz')]
        require(all(abs(v-w)<1e-8 for v,w in zip(matrix,[1,0,0,0,1,0,0,0,1])), '当前 XCTOOL 支持绝对 +Z；不能静默替换旋转 MCS')
        out=dict(contract=CONTRACT,part_tag=int(part.Tag),mcs_tag=int(mcs.Tag),mcs_name=mcs.Name,
                 mcs_origin=xyz(b.Mcs.Origin),fixture_offset=int(b.FixtureOffsetBuilder.Value),
                 workpiece_tag=None,workpiece_name=None,body=None,blank=None,clearance=None)
        cb=b.TransferClearanceBuilder
        if cb.ClearanceType==nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane:
            plane=cb.PlaneXform;require(plane is not None,'来源安全平面未定义')
            normal=xyz(plane.Normal)
            require(abs(normal[0])+abs(normal[1])<1e-8 and abs(abs(normal[2])-1)<1e-8,'安全平面必须垂直于绝对 Z')
            out['clearance']=dict(origin=xyz(plane.Origin),normal=normal)
    finally:b.Destroy()
    def under(g):
        seen=set()
        while isinstance(g,nx.CAM.NCGroup) and int(g.Tag) not in seen:
            if g.Tag==mcs.Tag:return True
            seen.add(int(g.Tag));g=g.GetParent()
        return False
    workpieces=[]
    for g in groups:
        if type(g).__name__!='FeatureGeometry' or not under(g):continue
        b=setup.CAMGroupCollection.CreateMillGeomBuilder(g)
        try:
            part_tags=tags(b.PartGeometry)
            if part_tags:workpieces.append((g,part_tags))
        finally:b.Destroy()
    require(len(workpieces)<=1,'该 MCS 有多个工件，请先选用单一工件的 MCS')
    bodies={int(b.Tag):b for b in part.Bodies if b.IsSolidBody and not b.IsOccurrence}
    if workpieces:
        g,part_tags=workpieces[0]
        require(len(part_tags)==1 and part_tags[0] in bodies,'来源 WORKPIECE 须明确绑定一个目标实体')
        target=bodies[part_tags[0]]
        out.update(workpiece_tag=int(g.Tag),workpiece_name=g.Name,body=body_record(target,uf))
        b=setup.CAMGroupCollection.CreateMillGeomBuilder(g)
        try:
            blank=b.BlankGeometry;kind=blank.BlankDefinitionType
            if kind==nx.CAM.GeometryGroup.BlankDefinitionTypes.AutoBlock:
                offsets={k:float(getattr(blank,'AutoBlockOffset'+k)) for k in AXES}
                # Converting the committed top-centre MCS back to part space can
                # return -8.88e-16 mm for zero bottom stock. Keep real negatives blocked.
                offsets={k:(float(round(v)) if math.isfinite(v) and abs(v-round(v))<=1.e-12 else v)
                         for k,v in offsets.items()}
                require(all(math.isfinite(v) and v>=0 for v in offsets.values()),'不支持负的自动毛坯偏置 '+repr(offsets))
                box=list(out['body']['bounds'])
                for i in range(3):box[i]-=offsets[AXES[i*2]];box[i+3]+=offsets[AXES[i*2+1]]
                out['blank']=dict(kind='auto_block',offsets=offsets,bounds=box)
            elif kind==nx.CAM.GeometryGroup.BlankDefinitionTypes.FromGeometry:
                selected=tags(blank)
                if selected:
                    require(len(selected)==1 and selected[0] in bodies and selected[0]!=int(target.Tag), '毛坯须明确绑定一个独立实体')
                    record=body_record(bodies[selected[0]],uf,rectangular=True)
                    out['blank']=dict(kind='geometry',body=record,bounds=record['bounds'])
            else:raise ValueError('来源毛坯类型尚未适配；请使用自动块或星空长方体实体毛坯')
        finally:b.Destroy()
    else:
        visible=[b for b in bodies.values() if not b.IsBlanked and part.Layers.GetState(b.Layer)!=nx.Layer.State.Hidden]
        require(len(visible)==1,'请明确 WORKPIECE 的零件几何，或只显示一个目标实体')
        out['body']=body_record(visible[0],uf)
    if out['blank']:
        box=out['blank']['bounds'];target=out['body']['bounds']
        verify_envelope(box,target)
    return out

def validate_request(binding):
    require(isinstance(binding,dict) and binding.get('contract')==CONTRACT,'setup_binding 合同无效')
    require(set(binding)=={'contract','part_tag','mcs_tag','mcs_name','mcs_origin','fixture_offset','workpiece_tag','workpiece_name','body','blank','clearance'},'setup_binding 字段不完整或含未知项')
    require(type(binding['part_tag']) is int and type(binding['mcs_tag']) is int,'setup_binding 来源标识无效')
    return binding

def validate_current(part,nx,binding):
    validate_request(binding)
    require(capture(part,nx,binding['mcs_tag'])==binding,'NX 的零件、毛坯、MCS 或安全平面已变化，请重新打开自动编程')
    return binding

def apply_config(config,binding):
    validate_request(binding);c=copy.deepcopy(config)
    c.update(mcs_origin=binding['mcs_origin'],fixture_offset=binding['fixture_offset'],setup_binding=copy.deepcopy(binding))
    if binding['blank']:
        box=binding['blank']['bounds'];target=binding['body']['bounds']
        c.update(stock_side=max(target[0]-box[0],box[3]-target[3],target[1]-box[1],box[4]-target[4],0.),
                 stock_top=max(0.,box[5]-target[5]),stock_bottom=max(0.,target[2]-box[2]))
    if binding['clearance']:
        top=binding['body']['bounds'][5]+c.get('stock_top',1.)
        distance=binding['clearance']['origin'][2]-top
        require(distance>.01,'NX 安全平面须高于实际毛坯顶面至少 0.01 mm')
        c['clearance']=distance
    return c

def excluded_bodies(binding):
    blank=(binding or {}).get('blank')
    return {blank['body']['tag']} if blank and blank['kind']=='geometry' else set()

def offsets(binding):
    blank=(binding or {}).get('blank')
    if not blank:return None
    if blank['kind']=='auto_block':return copy.deepcopy(blank['offsets'])
    box=blank['bounds'];target=binding['body']['bounds']
    return {AXES[2*i+j]:max(0.,(target[i]-box[i]) if j==0 else (box[i+3]-target[i+3])) for i in range(3) for j in range(2)}
