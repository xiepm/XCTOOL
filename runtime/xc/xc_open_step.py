"""Member-by-member native planar boundary for a full-width open front step.
The proof is intentionally restricted to one vertical wall and three free edges.
"""
import math
import xc_thread_persistence as store

MARK = "XC_OPEN_STEP_V1"
ROLE = "xc.open_step/1.0"
EPS = 1.e-6


def same(a, b):
    return len(a)==len(b) and all(math.isfinite(x) and abs(x-y)<=EPS for x,y in zip(a,b))


def endpoints(points):
    return sorted([[round(float(x),6) for x in p] for p in points])


def classify(analysis, spec, selected):
    """Return None to preserve standard closed boundaries for all other floors."""
    if spec.get("kind")!="floor_finish" or len(spec.get("face_tags",[]))!=1:
        return
    if not analysis.get("edges") or not analysis.get("bounds"):
        return
    faces={f["tag"]:f for f in analysis["faces"]}
    tag=spec["face_tags"][0]
    f=faces.get(tag)
    if not f or f.get("uf_type")!=22 or not same(f.get("normal",[]),[0,0,1]):
        return
    if len(f.get("edge_tags",[]))!=4 or len(set(f["edge_tags"]))!=4:
        return
    xmin,ymin,zmin,xmax,ymax,zmax=analysis["bounds"]
    _,_,z,_,wall,_=f["bounds"]
    dims=selected.get("dimensions_mm",{})
    diameter=dims.get("D",0.)
    if not (diameter>0 and dims.get("R")==0 and dims.get("FL",0.)>=zmax-z and
            wall+EPS<ymax and zmin+EPS<z<zmax-EPS and
            xmax-xmin>wall-ymin>diameter+2*spec["tolerance_mm"] and
            0<spec["effective_stepover_mm"]<diameter and
            same(f["bounds"],[xmin,ymin,z,xmax,wall,z])):
        return
    # A vertical projection of any other material above the open shelf is a veto.
    if any(q["bounds"][5]>z+EPS and q["bounds"][1]<wall-EPS and
           q["bounds"][4]>ymin+EPS and q["bounds"][0]<xmax-EPS and q["bounds"][3]>xmin+EPS
           for q in faces.values()):
        return
    a,b,c,d=[xmin,ymin,z],[xmax,ymin,z],[xmax,wall,z],[xmin,wall,z]
    roles=[(a,b,[0,-1,0],"On"),(b,c,[1,0,0],"On"),
           (d,c,[0,-1,0],"Contact"),(a,d,[-1,0,0],"On")]
    edges={e["tag"]:e for e in analysis["edges"]}
    members=[]
    for start,end,normal,position in roles:
        points=endpoints([start,end])
        matches=[edges[t] for t in f["edge_tags"] if t in edges and edges[t].get("linear")
                 and endpoints(edges[t]["vertices"])==points]
        if len(matches)!=1:return
        edge=matches[0]
        if edge.get("body_tag")!=analysis["body_tag"] or len(edge["face_tags"])!=2 or tag not in edge["face_tags"]:
            return
        adjacent=[faces.get(t) for t in edge["face_tags"] if t!=tag]
        if len(adjacent)!=1 or not adjacent[0]:return
        neighbor=adjacent[0]
        if neighbor.get("uf_type")!=22 or not same(neighbor.get("normal",[]),normal):return
        bounds=neighbor["bounds"]
        if position=="Contact":
            if not same(bounds,[xmin,wall,z,xmax,wall,zmax]):return
        elif not bounds[2]<z-EPS or (start==a and end==b and abs(bounds[5]-z)>EPS):
            return
        members.append(dict(vertices=points,position=position))
    return dict(schema=ROLE,members=members,coverage_verified=False)


def inspect(builder, proof, cam, configure=False):
    if proof.get("schema")!=ROLE or sorted(m["position"] for m in proof["members"])!=["Contact","On","On","On"]:
        raise ValueError("开放台阶的边界记录已改变")
    for boundary in (builder.PartBoundary,builder.BlankBoundary):
        sets=[bs for bs in boundary.BoundaryList.GetContents() if bs]
        if len(sets)!=1 or sets[0].ToolPosition!=cam.BoundarySet.ToolPositionTypes.Contact:
            raise ValueError("开放台阶需要唯一的相切边界")
        members=list(sets[0].BoundaryMemberList.GetContents())
        pending=list(proof["members"])
        for member in members:
            edge=member.Geometry if member else None
            if edge is None or not hasattr(edge,"GetVertices") or member.CustomOffset or member.CustomStock:
                raise ValueError("台阶边界成员、局部偏置或余量已变化")
            vertices=endpoints([(p.X,p.Y,p.Z) for p in edge.GetVertices()])
            match=next((m for m in pending if m["vertices"]==vertices),None)
            if not match:raise ValueError("台阶实际边与原工件不一致")
            pending.remove(match)
            enum=getattr(cam.BoundarySet.ToolPositionTypes,match["position"])
            position=int(getattr(enum,"value",enum))
            if configure:member.ToolPosition=position
            if int(member.ToolPosition)!=position:
                raise ValueError("台阶刀位已变化，请检查三条开放边和立壁后重新编程")
        if pending:raise ValueError("台阶边界缺少成员")
    return proof


def check_part(part, ops, nx):
    result={}
    for op in ops:
        proof=store.read(op,MARK)
        if proof is None:continue
        builder=part.CAMSetup.CAMOperationCollection.CreatePlanarMillingBuilder(op)
        try:result[int(op.Tag)]=inspect(builder,proof,nx.CAM)
        finally:builder.Destroy()
    return result
