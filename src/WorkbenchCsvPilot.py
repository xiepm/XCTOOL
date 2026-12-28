"""Validate through-pilot solids for counterbores or second-setup edge breaks."""
import math
from WorkbenchRimRows import REAR
from WorkbenchCsvExterior import require

MARKER='XC_PREBORE_BLANK'
TABLES={'deecdc733da1976d37f36d5d9af4af48bdd2729a6e171ec87d8ba4199558526f': 20, 'bbda19d65ef112fb3694b00629e3ba1b4718135b4b3ff1fb4db39f4f8c91ddaa': 22}
LIB='8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f'
PAIRS={'bbda19d65ef112fb3694b00629e3ba1b4718135b4b3ff1fb4db39f4f8c91ddaa': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {192: (201,
                                                                             ('ffbbf61e00ab71dd74b74ce846354acaed076977abccf8fd8cdb9cf280341e45',
                                                                              '49a35575e66c72ec1572caece6a8da3640578351052d622b8cdf62e5b1b842df',
                                                                              'c3c746e8ba9a08d693b91db435b2d0e2889eea8cc88889040b6b5fc11ff0c385')),
                                                                       208: (217,
                                                                             ('ed0977fe0db09119fbe491c95e0e77b43c2fdd8a749d24e048abf1a3229e3b35',
                                                                              '4ebcf869469c6817aaf7a3da489db4db9b0d68c1bfdcc6d7148425bffee71410',
                                                                              '37d55dfabf95e03c0ff6ec376d6762c08e03c90ac83de58d0ac0cd62a29d0a4b'))}),
 'deecdc733da1976d37f36d5d9af4af48bdd2729a6e171ec87d8ba4199558526f': ('FBSJ自动钻孔刀库',
                                                                      '8501c29ee00e3eff9cd4ad89eb1b30e1776e5391ec63f821ffb3e4c690cfd72f',
                                                                      {192: (201,
                                                                             ('3201e7b6519e4ca4c056078d95deca1d33fb55f713494ef32bc9ab95e003fd71',
                                                                              '9f92bbb824f6505c3e935e9ec8ed97681ffed9e12d415a10c2f2617b4b7130d7',
                                                                              '4964434f468ab6c15ef940f1f9452fe17829d314f4be5e29685ec0718eec62b7')),
                                                                       208: (217,
                                                                             ('9e0c0c853c09fc3c1b40f89eba751ec70aa425565bb65b457e17024207b3d003',
                                                                              'b806504f3c34601cac9e636102914b18acd6c84e654fb86b8104087508dc27de',
                                                                              'ae0263fd05d321408d36d52d4406c3b26e7e08e8a5c5176c5501f63370dd2ba7'))})}
RECORDS={'3201e7b6519e4ca4c056078d95deca1d33fb55f713494ef32bc9ab95e003fd71': ('DK-6061', '孔粗D6', 'CylinderMillingBuilder', 'D6', '26:11997', '13'),
 '37d55dfabf95e03c0ff6ec376d6762c08e03c90ac83de58d0ac0cd62a29d0a4b': ('DK-6061', '孔侧', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 '4964434f468ab6c15ef940f1f9452fe17829d314f4be5e29685ec0718eec62b7': ('DK-6061', '孔侧E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 '49a35575e66c72ec1572caece6a8da3640578351052d622b8cdf62e5b1b842df': ('DK-6061', '孔底E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 '4ebcf869469c6817aaf7a3da489db4db9b0d68c1bfdcc6d7148425bffee71410': ('DK-6061', '孔底', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 '9e0c0c853c09fc3c1b40f89eba751ec70aa425565bb65b457e17024207b3d003': ('DK-6061', '孔粗', 'CylinderMillingBuilder', 'D10', '24:11082', '13'),
 '9f92bbb824f6505c3e935e9ec8ed97681ffed9e12d415a10c2f2617b4b7130d7': ('DK-6061', '孔底E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 'ae0263fd05d321408d36d52d4406c3b26e7e08e8a5c5176c5501f63370dd2ba7': ('DK-6061', '孔侧', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 'b806504f3c34601cac9e636102914b18acd6c84e654fb86b8104087508dc27de': ('DK-6061', '孔底', 'CylinderMillingBuilder', 'E10', '37:17031', '13'),
 'c3c746e8ba9a08d693b91db435b2d0e2889eea8cc88889040b6b5fc11ff0c385': ('DK-6061', '孔侧E6', 'CylinderMillingBuilder', 'E6', '39:17946', '13'),
 'ed0977fe0db09119fbe491c95e0e77b43c2fdd8a749d24e048abf1a3229e3b35': ('DK-6061', '孔粗', 'CylinderMillingBuilder', 'D10', '24:11082', '13'),
 'ffbbf61e00ab71dd74b74ce846354acaed076977abccf8fd8cdb9cf280341e45': ('DK-6061', '孔粗D6', 'CylinderMillingBuilder', 'D6', '26:11997', '13')}

def close(x,y):return abs(x-y)<1.e-6
def same(v,w):return math.dist(v,w)<1.e-6

def _vector(values,size):
    try:
        return len(values)==size and all(not isinstance(x,bool) and math.isfinite(x) for x in values)
    except (TypeError,ValueError,OverflowError):
        return False


def _millimeters(part,nx):
    actual=getattr(part,'PartUnits',None)
    units=getattr(getattr(nx,'BasePart',None),'Units',None)
    require(actual is not None and not isinstance(actual,bool)
            and actual==getattr(units,'Millimeters',None),'预钻部件单位未确认是毫米')


def _plan_units(plan):
    require((plan.get('analysis') or {}).get('units')=='mm','预钻计划单位未确认是毫米')


class _ExactUF:
    """Check each UF response before the shared ABS adapter compares directions."""
    def __init__(self,uf):
        self._uf=uf
        self.ModlGeneral=self

    def __getattr__(self,name):
        return getattr(self._uf,name)

    def AskBoundingBoxExact(self,tag,frame):
        minimum,axes,extent=self._uf.ModlGeneral.AskBoundingBoxExact(tag,frame)
        require(_vector(minimum,3) and _vector(extent,3) and axes is not None and len(axes)==3
                and all(_vector(row,3) for row in axes),'精确包络的原点、三维基或尺寸缺失')
        return minimum,axes,extent


def measured_bounds(obj,uf,*,face_data=None,observe=None):
    """Use the setup's ABS measurement. Observers never supply geometry."""
    import xc_setup_binding as sb
    try:
        checked=_ExactUF(uf)
        box=sb.exact_bounds(obj,checked,face=True) if face_data is not None else sb.exact_bounds(obj,checked)
    except Exception as exc:
        if observe is not None:observe(obj,face_data,None,exc)
        raise
    if observe is not None:observe(obj,face_data,tuple(box),None)
    return box


def _tag(value):
    require(not isinstance(value,bool) and int(value)==value and value>0,'预钻几何标识异常')
    return int(value)


def _owner(obj):
    require(obj.IsOccurrence is False,'预钻实体子对象不能是装配实例')
    return [_tag(obj.OwningPart.Tag),_tag(obj.GetBody().Tag),False]


def _arc_frame(matrix,local):
    require(_vector(matrix,9) and _vector(local,3),'孔口圆弧基或圆心不完整')
    a,b,c=matrix[:3],matrix[3:6],matrix[6:]
    cross=[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
    require(all(close(math.hypot(*axis),1.) for axis in (a,b,c))
            and all(close(sum(x*y for x,y in zip(p,q)),0.) for p,q in ((a,b),(a,c),(b,c)))
            and same(cross,c),'孔口圆弧坐标基非右手正交单位基')
    return [sum(local[j]*matrix[j*3+i] for j in range(3)) for i in range(3)]


def _edge_record(edge,uf,nx):
    kind=edge.SolidEdgeType
    owner=_owner(edge)
    neighbors=list(edge.GetFaces())
    require(all(_owner(f)==owner for f in neighbors),'孔壁边与相邻面分属不同实体')
    row=dict(tag=_tag(edge.Tag),owner=owner,length=float(edge.GetLength()),
             linear=kind==nx.Edge.EdgeType.Linear,circular=kind==nx.Edge.EdgeType.Circular,
             vertices=[[p.X,p.Y,p.Z] for p in edge.GetVertices()],
             adjacent=[_tag(f.Tag) for f in neighbors])
    if row['circular']:
        arc=uf.Curve.AskArcData(edge.Tag)
        matrix=list(uf.Csys.AskMatrixValues(arc.MatrixTag))
        local=list(arc.ArcCenter)
        center=_arc_frame(matrix,local)
        row.update(center=center,matrix=matrix,local_center=local,axis=matrix[6:],radius=float(arc.Radius),
                   sweep=float(arc.EndAngle-arc.StartAngle))
    return row


def _surface_sample(uf,tag,u,v):
    data=uf.Modeling.AskFaceProps(tag,[u,v])
    return dict(uv=[u,v],point=list(data[0]),normal=list(data[5]))


def topology(stock,nx,uf,fs,native,observe=None):
    """Retain raw periodic-face evidence, including partial reads before a rejection."""
    edge_lists={tag:list(f.GetEdges()) for tag,f in fs.items()}
    edges={tag:{_tag(e.Tag) for e in objects} for tag,objects in edge_lists.items()}
    wall_tags=[k for k,d in native.items() if d[0]==16]
    probe=dict(body=_tag(stock.Tag),part=_tag(stock.OwningPart.Tag),walls={},planes={},errors=[])
    try:
        _millimeters(stock.OwningPart,nx)
        probe['units']='mm'
        count=uf.Modeling.AskBodyConsistency(stock.Tag)[0]
        require(type(count) is int and count>=0,'实体一致性故障数缺失')
        probe['faults']=count
        probe['body_edges']=sorted(_tag(e.Tag) for e in stock.GetEdges())
    except Exception as exc:
        probe['errors'].append('body '+str(exc))
    for tag,f in fs.items():
        if tag not in wall_tags and native[tag][0]!=22:continue
        record={}
        (probe['walls'] if tag in wall_tags else probe['planes'])[str(tag)]=record
        try:
            u,U,v,V=record['uv']=list(uf.Modeling.AskFaceUvMinmax(tag))
            require(_vector(record['uv'],4) and u<U and v<V,'预钻面 UV 范围缺失或退化')
            record['owner']=_owner(f)
            if native[tag][0]==22:
                record['surface']=_surface_sample(uf,tag,(u+U)/2.,(v+V)/2.)
            elif len(edges[tag]) in (2,3):
                record['edges']=[]
                for edge in edge_lists[tag]:
                    record['edges'].append(_edge_record(edge,uf,nx))
                record['limits']=[[_surface_sample(uf,tag,w,h) for h in (v,(v+V)/2.,V)] for w in (u,U)]
                record['opposite']=_surface_sample(uf,tag,(u+U)/2.,(v+V)/2.)
        except Exception as exc:
            probe['errors'].append('face %s: %s'%(tag,exc))
    if observe is not None and hasattr(observe,'topology'):observe.topology(probe)
    require(not probe['errors'],'预钻实体拓扑量测失败 '+str(probe['errors'])[:200])
    require(all(len(edge_lists[k])==len(edges[k]) for k in edges),'预钻毛坯边标识重复')
    return edges,probe


def plane_normal(data,record,owner):
    """Use the independent planar surface normal in ABS when replaying a full probe."""
    raw,sense=data[2],data[-1]
    oriented=[v*sense for v in raw]
    require(sense in (-1,1),'毛坯平面方向缺失')
    if record is None:return oriented
    surface=record['surface']
    uv=record['uv']
    normal=surface['normal']
    require(record['owner']==owner and _vector(surface['point'],3) and _vector(uv,4)
            and uv[0]<uv[1] and uv[2]<uv[3] and same(surface['uv'],[(uv[0]+uv[1])/2.,(uv[2]+uv[3])/2.])
            and (same(normal,oriented) or same(normal,raw)),'毛坯平面归属或原生法向冲突')
    return normal


def _periodic_wall(record,lo,hi,center,r):
    """Both limits of the same full U period must trace the measured generator."""
    u,U,v,V=record['uv']
    require(all(map(math.isfinite,(u,U,v,V))) and v<V and close(U-u,math.tau),'孔壁 UV 非完整周期')
    limits=record['limits']
    require(len(limits)==2 and all(len(s)==3 for s in limits),'孔壁 UV 证据不全')
    mid=[(x+y)/2. for x,y in zip(lo,hi)]
    ends=[lo,mid,hi] if same(limits[0][0]['point'],lo) else [hi,mid,lo]
    radial=[(x-y)/r for x,y in zip(mid[:2],center)]+[0.]
    n=limits[0][0]['normal']
    require(same(n,radial) or same(n,[-a for a in radial]),'孔壁接缝法向不符')
    for w,side in zip((u,U),limits):
        for h,point,sample in zip((v,(v+V)/2.,V),ends,side):
            require(same(sample['uv'],[w,h]) and same(sample['point'],point)
                    and same(sample['normal'],n),'孔壁 UV 两侧未闭合到同一条母线')
    opposite=record['opposite']
    require(same(opposite['uv'],[(u+U)/2.,(v+V)/2.])
            and same(opposite['point'],[2.*center[0]-mid[0],2.*center[1]-mid[1],mid[2]])
            and same(opposite['normal'],[-a for a in n]),'孔壁半周期反点不符')


def verify_seam(tag,record,edges,rims,owner,center,r,z,Z):
    """Prove one periodic seam, two whole circles and no material side neighbour."""
    require(len(edges[tag])==3,'接缝孔壁边数异常')
    return verify_wall(tag,record,edges,rims,owner,center,r,z,Z)


def verify_wall(tag,record,edges,rims,owner,center,r,z,Z):
    """Prove both rims independently, including walls without a topological seam."""
    count=len(edges[tag])
    require(record['owner']==owner and count in (2,3) and len(record['edges'])==count,
            '预钻孔壁归属或边数异常')
    by_tag={e['tag']:e for e in record['edges']}
    require(set(by_tag)==edges[tag] and len(rims)==2 and set(rims)<=edges[tag]
            and len({cap for cap,_ in rims.values()})==2 and all(cap!=tag for cap,_ in rims.values())
            and {level for _,level in rims.values()}=={z,Z} and z<Z and r>0.,'缺少独立上下孔口')
    extras=edges[tag]-set(rims)
    seam=next(iter(extras),None)
    for k,e in by_tag.items():
        peers={f for f,group in edges.items() if k in group}
        expected={tag} if k==seam else {tag,rims[k][0]}
        require(e['owner']==owner and peers==set(e['adjacent'])==expected and len(e['adjacent'])<=2,
                '孔壁接缝、开口存在额外相邻面或不属于当前实体')
    if seam is not None:
        line=by_tag[seam]
        require(line['linear'] is True and line['circular'] is False and len(line['vertices'])==2
                and close(line['length'],Z-z),'接缝不是贯通直线')
        endpoints=line['vertices']
    else:
        # The arbitrary start vertices of two closed circles need not share
        # an angle. Use the actual UV limit for the axial generator instead.
        limits=record['limits']
        require(len(limits)==2 and all(len(side)==3 for side in limits),'两边孔的周期量测缺失')
        endpoints=[limits[0][i]['point'] for i in (0,2)]
    require(all(_vector(v,3) for v in endpoints),'孔壁母线端点缺失')
    lo,hi=sorted(endpoints,key=lambda point:point[2])
    require(close(lo[2],z) and close(hi[2],Z) and same(lo[:2],hi[:2])
            and close(math.dist(lo[:2],center),r) and close(math.dist(hi[:2],center),r)
            and close(math.dist(lo,hi),Z-z if seam is None else line['length']),'端点偏离同一圆柱母线')
    for k,(_,level) in rims.items():
        ring=by_tag[k]
        point=lo if level==z else hi
        require(ring['circular'] is True and ring['linear'] is False,'预钻孔口不是圆边')
        axis=ring['axis']
        vertices=ring['vertices']
        measured=_arc_frame(ring['matrix'],ring['local_center'])
        require(close(ring['length'],math.tau*r)
                and close(ring['sweep'],math.tau) and close(ring['radius'],r)
                and same(measured,ring['center']) and same(ring['matrix'][6:],axis)
                and same(ring['center'],center+[level]) and same([axis[0],axis[1],abs(axis[2])],[0.,0.,1.])
                and len(vertices)==2 and all(_vector(v,3) and close(v[2],level)
                    and close(math.dist(v[:2],center),r) for v in vertices)
                and same(*vertices) and (seam is None or all(same(v,point) for v in vertices)),
                '预钻孔口非独立同轴整圆或未连接母线')
    _periodic_wall(record,lo,hi,center,r)
    return seam


def blank(part,nx,bounds,*,observe=None):
    import NXOpen.UF
    _millimeters(part,nx)
    stock,=[b for b in part.Bodies if b.IsSolidBody and b.IsOccurrence is False and b.Name==MARKER]
    require(stock.IsBlanked and stock.OwningPart.Tag==part.Tag,'缺少隐藏的独立底孔毛坯')
    uf=nx.UF.UFSession.GetUFSession()
    actual=measured_bounds(stock,uf,observe=observe)
    require(same(actual,bounds),'毛坯外尺寸不符')
    x,y,z,X,Y,Z=bounds
    faces=list(stock.GetFaces())
    fs={_tag(f.Tag):f for f in faces}
    require(len(fs)==len(faces),'预钻毛坯面标识重复')
    native={}
    for tag,face in fs.items():
        data=list(uf.Modeling.AskFaceData(tag))
        require(len(data)==7 and data[0] in (16,22) and _vector(data[1],3)
                and _vector(data[2],3),'预钻面类型、轴线或位置缺失')
        # AskFaceData retains the measured surface, axis, radius and sense.
        # Its padded box is never a substitute for exact face extrema.
        data[3]=measured_bounds(face,uf,face_data=tuple(data),observe=observe)
        native[tag]=data
    axes=[k for k,t in native.items() if t[0]==16]
    require(1<=len(axes)<=12 and len(fs)==6+len(axes),'预钻毛坯要求六个外平面和完整圆柱通孔')
    edges,probe=topology(stock,nx,uf,fs,native,observe)
    owner=[_tag(part.Tag),_tag(stock.Tag),False]
    require(probe['faults']==0 and probe['body_edges']==sorted(set.union(*edges.values())),
            '预钻毛坯实体或边集合不完整')
    pilots=[]
    for tag in axes:
        _,pt,w,box,r,_,sense=native[tag]
        u,v=pt[:2]
        a,b,_,_=probe['walls'][str(tag)]['uv']
        require(r>0. and sense==-1 and min(u-x,v-y,X-u,Y-v)>r and same([w[0],w[1],abs(w[2])],[0.,0.,1.])
            and same(box,[u-r,v-r,z,u+r,v+r,Z]) and close(b-a,2*math.pi)
            and len(edges[tag]) in (2,3),'毛坯底孔轴线、开口或直径异常，面 %s'%tag)
        require(all(math.dist(q['center_xy'],[u,v])>r+q['diameter']/2 for q in pilots),'预钻孔相交')
        pilots.append(dict(center_xy=[float(u),float(v)],diameter=2.*r))
    pilots.sort(key=lambda q:tuple(round(v,7) for v in q['center_xy']))
    ends={k:{} for k in axes}
    normals={k:plane_normal(d,probe['planes'][str(k)],owner)
             for k,d in native.items() if d[0]==22}
    if all(len(edges[k])==2 for k in axes):
        # Retain the original oriented-plane check on seam-free stock.
        require(all(same(normal,plane_normal(native[k],None,owner)) for k,normal in normals.items()),
                '两边孔毛坯平面方向与独立量测冲突')
    for axis in range(3):
        for sign in (-1,1):
            normal=[0.,0.,0.];normal[axis]=sign
            target=list(bounds);target[axis if sign>0 else axis+3]=target[axis+3 if sign>0 else axis]
            candidates=[k for k,d in native.items() if d[0]==22 and same(d[3],target)
                        and same(normals[k],normal)
                        and close(probe['planes'][str(k)]['surface']['point'][axis],target[axis])]
            require(len(candidates)==1,'毛坯 %s 外平面不唯一或包络异常，候选 %s'%(normal,candidates))
            tag,=candidates
            require(len(edges[tag])==(4+len(axes) if axis==2 else 4) and
                   all(len(edges[tag]&edges[hole])==(1 if axis==2 else 0)for hole in axes),
                   '底孔未贯通或侧面异常')
            if axis==2:
                for hole in axes:
                    edge,=edges[tag]&edges[hole]
                    ends[hole][edge]=(tag,z if sign<0 else Z)
    require(all(len(rims)==2 for rims in ends.values()) and
            len({edge for rims in ends.values() for edge in rims})==2*len(axes),'底孔上下开口未独立绑定')
    for tag in axes:
        data=native[tag]
        verify_wall(tag,probe['walls'][str(tag)],edges,ends[tag],owner,list(data[1][:2]),data[4],z,Z)
    return stock,dict(name=MARKER,bounds=list(bounds),**(pilots[0]if len(pilots)==1 else dict(holes=pilots)))

def openings(data):
    return data['holes'] if 'holes'in data else [dict(center_xy=data['center_xy'],diameter=data['diameter'])]

def same_pilots(a,b):
    left=openings(a);right=openings(b)
    return (a['name']==b['name']==MARKER and same(a['bounds'],b['bounds']) and len(left)==len(right)
        and all(same(x['center_xy'],y['center_xy']) and close(x['diameter'],y['diameter']) for x,y in zip(left,right)))


def capture(part,nx,p):
    # A failed refresh must not leave an earlier successful capture usable.
    p['workbench_binding'].pop('prebore',None)
    ref=p['workbench_binding']['resources']['hole']
    if ref['sha256'] not in REAR:return
    bodies=p['analysis']['bodies']
    if not any(t['solid'] and t['blanked']for t in bodies):return
    try:
        _plan_units(p)
        stock,meta=blank(part,nx,p['analysis']['bounds'])
        require(len(bodies)==2 and len({t['tag'] for t in bodies})==2 and all(t['solid'] for t in bodies)
            and [t['tag'] for t in bodies if t['blanked']]==[stock.Tag]
            and not p['config']['setup_binding']['blank'],'要求独立二次装夹毛坯且不覆盖已有 NX 毛坯')
        p['workbench_binding']['prebore']=meta
    except (ValueError,KeyError,TypeError,IndexError):return

def bind(ctx,nx,p):
    _plan_units(p)
    import complex_cam as cc
    setup=ctx['setup'];stock,data=blank(ctx['part'],nx,ctx['bounds'])
    require(data==p['workbench_binding']['prebore'] and same(ctx['bounds'],p['analysis']['bounds'])
            and ctx['body'].Tag!=stock.Tag,'预钻底孔毛坯已变更')
    with cc._core._builder(setup.CAMGroupCollection.CreateMillGeomBuilder(ctx['wp']))as b:
        require(set(cc._core._tags(b.PartGeometry))=={ctx['body'].Tag} and
            b.BlankGeometry.BlankDefinitionType==nx.CAM.GeometryGroup.BlankDefinitionTypes.AutoBlock,
            '源零件几何或自动毛坯状态变化')
        b.BlankGeometry.BlankDefinitionType=nx.CAM.GeometryGroup.BlankDefinitionTypes.FromGeometry
        cc._core._geometry_binding(b,'BlankGeometry',[stock])
        cc._core._commit(b)
    check(ctx['part'],nx,ctx['wp'],ctx['body'],p)

def check(part,nx,wp,target,p):
    _plan_units(p)
    import complex_cam as cc
    stock,data=blank(part,nx,p['analysis']['bounds'])
    expect=p['workbench_binding']['prebore']
    require(same_pilots(data,expect) and target.Tag!=stock.Tag,'底孔实体或毛坯位置变化')
    with cc._core._builder(part.CAMSetup.CAMGroupCollection.CreateMillGeomBuilder(wp))as b:
        require(cc._core._tags(b.PartGeometry)==[target.Tag] and cc._core._tags(b.BlankGeometry)==[stock.Tag]
            and b.BlankGeometry.BlankDefinitionType==nx.CAM.GeometryGroup.BlankDefinitionTypes.FromGeometry,
            '必须绑定带预钻底孔的实体毛坯')
    return True


def candidate(p,item,ref):
    # Retain the original matcher result. Resolve only the multi-depth ambiguity
    # when BOTH interpretations agree and the exact original block is unique.
    key=item['feature_id'];h=ref['sha256']
    m=p['original_hole_matches'][key]
    require(item['kind']=='stepped_through_bore' and item['role']=='hole' and item['source']==ref and
        m['source_identity_verified'] and m['source']['sha256']==h and m['source']['path']==ref['path']
        and m['feature']['source']['geometry_adapter']=='two-stage axial through counterbore with annular shoulder'
        and m['status']=='unknown' and item['status'] in ('unknown','dimension_candidate') and
        m['errors']==item['errors']==['UNRESOLVED_CONDITIONAL_CANDIDATES'] and not item['threads']
        and any(set(g['face_tags'])==set(item['face_tags']) and any(o['mode']=='Parametric' and
            o['type']=='STEP2HOLE' for o in g['observations']) for g in item['nx_features']),'未确认 NX 两段通孔')
    c,=[q for q in m['candidates'] if q['status']!='rejected']
    line=c['source']['line'];start,keys=PAIRS[h][2][line]
    require(c['status']=='unknown' and c['diagnostics']==['MULTI_DEPTH_OR_SELECTOR_UNQUALIFIED'] and
        c['block_id']==h+':'+str(line) and c['source']['sha256']==h and
        c['row_lines']==list(range(start,start+len(keys))) and c['tier']=='generic' and
        len(c['segment_checks'])==2 and all(g['status']=='matched' and not g['diagnostics']
        and g['depth_filter_enabled'] and g['segment_line']==line+4+i and not g.get('end_extension_present')
        and g['block_id']==c['block_id'] and g['predicates']==dict(color_enabled=False,attribute_enabled=False,
            color=0,attribute_title='',attribute_value='') for i,g in enumerate(c['segment_checks'])),
        '孔段识别条件或候选不唯一')
    return c

def dimensions(d,line):
    upper,lower=d['axial_segments']
    ranges={192:((11.9,19.),(2.49,7.)),208:((19.01,40.),(4.,11.9))}[line]
    return (d['family']==13 and d['segments']==2 and not d['cone_face_tags'] and
        d.get('access_axis',[0.,0.,1.])==[0.,0.,1.] and d['seed_face_tags']==[upper['face_tag'],lower['face_tag']]
        and len(d['shoulder_face_tags'])==1 and upper['diameter']>lower['diameter'] and
        close(d['diameter_mm'],lower['diameter']) and close(d['depth_mm'],upper['depth']+lower['depth']) and
        1.<=upper['depth']<=30. and 1.<=lower['depth']<=d['depth_mm']<=100. and
        all(lo<=q['diameter']<=hi for q,(lo,hi)in zip((upper,lower),ranges)))

def choose(p,item,ref,table):
    import xc_template_match as tm
    c=candidate(p,item,ref)
    b,=[b for b in table['blocks'] if b['id']==c['block_id']]
    rows=[tm._row(a) for a in table['rows'] if a['block_id']==b['id']]
    line=b['source']['line'];d=item['descriptor']
    require(dimensions(d,line) and b['family']==13 and len(b['segments'])==2 and
        all(not cond['color'] and not cond['attribute_title'] and not cond['attribute_value'] and
            cond['diameter_range'][0]<=seg['diameter']<=cond['diameter_range'][1] and
            cond['depth_range'][0]<=seg['depth']<=cond['depth_range'][1] and
            cond['depth_range'][0]<=d['axial_segments'][0]['top_z']-seg['bottom_z']<=cond['depth_range'][1]
            for seg,cond in zip(d['axial_segments'],b['segments'])) and b['name']==c['name'] and
        [q['line'] for q in rows]==c['row_lines'] and all(q['hole_segment']=='1' for q in rows)
        and tuple(q['row_sha256'] for q in rows)==PAIRS[ref['sha256']][2][line][1],'原表行号、段号或深度不符')
    return b['name'],line,rows

def eligible(r):
    import WorkbenchCsvBores as bores
    h=r['source']['sha256'];line=r['source']['line'];start,keys=PAIRS[h][2][line]
    return (r['kind']=='stepped_through_bore' and r['base_status'] in ('dimension_candidate','unknown')
        and r['level']=='P1' and r['state']=='csv' and not r['thread_data'] and bores.notice() in r['limits']
        and dimensions(r['dimensions'],line) and len(set(r['face_tags']))==len(r['face_tags'])==3
        and len(r['stages'])==len(keys) and all(a['line']==start+j and a['csv_sha256']==h and
        a['row_sha256']==keys[j] and a['parameter_source']['hole_segment']=='1' and bores.uid(a)
        for j,a in enumerate(r['stages'])))

def geometry(p,r):
    bind=p['workbench_binding']
    expect=bind.get('prebore')
    require(expect and expect['name']==MARKER,'需要隐藏的预钻毛坯 '+MARKER)
    a=p['analysis'];d=r['dimensions']
    u,v=expect['center_xy'];x,y,z,X,Y,Z=a['bounds']
    require(a['bounds']==expect['bounds'] and len(a['bodies'])==2 and
        sum(t['solid'] and t['blanked'] for t in a['bodies'])==1 and not p['config']['setup_binding']['blank']
        and close(d['depth_mm'],Z-z) and close(expect['diameter'],d['diameter_mm']),'预钻底孔尺寸与成品下段不一致')
    fs={f['tag']:f for f in a['faces']}
    used=set(r['face_tags'])
    require(len(fs)==len(a['faces'])==9 and len(used)==3 and used==set(d['seed_face_tags']+d['shoulder_face_tags']),
        '仅支持独立单孔板件')
    top,=[m['face_tags'][0]for m in p['template_matches']if m['kind']=='exterior']
    extremities={}
    for axis in range(3):
        for sign in (-1,1):
            normal=[0.,0.,0.];normal[axis]=sign
            box=list(a['bounds']);box[axis if sign>0 else axis+3]=box[axis+3 if sign>0 else axis]
            f,=[f for k,f in fs.items() if k not in used and f['uf_type']==22 and same(f['normal'],normal)]
            require(same(f['bounds'],box) and len(set(f['edge_tags']))==(5 if axis==2 else 4),'外表面异常')
            if axis==2:extremities[sign]=f
    high,low=d['axial_segments'];h=high['bottom_z'];R=high['diameter']/2
    shoulder=fs[d['shoulder_face_tags'][0]]
    annulus=set(shoulder['edge_tags'])
    require(top==extremities[1]['tag'] and z<h<Z and min(u-x,v-y,X-u,Y-v)>R and
        shoulder['uf_type']==22 and same(shoulder['normal'],[0.,0.,1.]) and len(annulus)==2 and
        same(shoulder['bounds'],[u-R,v-R,h,u+R,v+R,h]),'环形肩面不符')
    rings=set()
    for s,t,end,sign in ((high,Z,h,1),(low,h,z,-1)):
        f=fs[s['face_tag']];rad=s['diameter']/2.;edges=set(f['edge_tags'])
        require(f['uf_type']==16 and f['sense']==-1 and same(f['point'][:2],[u,v]) and
            close(abs(f['direction'][2]),1.) and close(f['uv_bounds'][1]-f['uv_bounds'][0],2*math.pi)
            and close(f['radius'],rad) and same(f['bounds'],[u-rad,v-rad,end,u+rad,v+rad,t]) and
            same([s['top_z'],s['bottom_z'],s['depth']],[t,end,t-end]) and len(edges)==2 and
            len(edges&set(extremities[sign]['edge_tags']))==len(edges&annulus)==1,'孔口、轴线或肩面边界不符')
        rings.update(edges&annulus)
    require(rings==annulus,'肩面未连通两段孔')
    return True

def rim_probes(plan):
    """Extra checks for the isolated, already pre-bored rear rim route only."""
    bind=plan.get('workbench_binding') or {}
    if (bind.get('prebore') or {}).get('name')!=MARKER:return False
    table=bind['resources']['hole']['sha256']
    if table not in REAR:return False
    items=plan['process_lookup']['items']
    holes=[r for r in items if r['kind']=='countersunk_through_bore']
    if not holes or len(items)!=len(holes)+1:return False
    import WorkbenchCsvBores as bores
    return (all(r.get('state')=='csv' and (r.get('source')or{}).get('sha256')==table for r in holes)
            and bores.independent(plan))


def check_plate(p,rows):
    import WorkbenchCsvDrills as drills
    if any(drills.group(r) for r in rows):return drills.check_plate(p,rows)
    r,=rows
    item,=[t for t in p['template_matches']if t['feature_id']==r['feature_id']]
    ref=p['workbench_binding']['resources']['hole']
    c=candidate(p,item,ref)
    require(eligible(r) and item['descriptor']==r['dimensions'] and r['base_status']==item['status'] and
        item['face_tags']==r['face_tags'] and r['source']==dict(ref,line=c['source']['line']) and
        r['name']==c['name'],'两段孔原始识别证据变化')
    return geometry(p,r)
