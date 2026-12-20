"""Exact full circular islands inside a proven rectangular planar floor."""
import math


def plan(region,analysis,core):
    if region['independent_kind']!='multi_island_floor' or region['boundary']['status']!='proven':return None
    loops=region['boundary']['loops'];outer=loops[0]
    if outer['kind']!='polygon' or len(outer['segments'])!=4 or any(s['kind']!='line' for s in outer['segments']):return None
    fm={f['tag']:f for f in analysis['faces']};floor=fm[region['seed_face_tags'][0]]
    if not core._horizontal(floor):return None
    # The complete boundary proof establishes nonintersecting nested loops.
    # Require an axis-aligned rectangle before using its side distances.
    box=floor['bounds'];expected={(round(x,4),round(y,4)) for x in (box[0],box[3]) for y in (box[1],box[4])}
    if {tuple(round(v,4) for v in s['start']) for s in outer['segments']}!=expected:return None
    proofs=[]
    for loop in loops[1:]:
        if loop['kind']!='circle' or len(loop['segments'])!=1:return None
        tag=loop['segments'][0]['adjacent_face_tag']
        proof=core._floor_convex_island(floor,[fm[tag]])
        if proof is None or loop['edge_tags']!=[proof['edge_tag']]:return None
        proofs.append(proof)
    if len(proofs)<2:return None
    gaps=[]
    for i,p in enumerate(proofs):
        x,y=p['center_xy'];r=p['radius']
        gaps.extend([x-r-box[0],box[3]-x-r,y-r-box[1],box[4]-y-r])
        for q in proofs[i+1:]:gaps.append(math.dist(p['center_xy'],q['center_xy'])-r-q['radius'])
    if min(gaps)<=core.TOL:return None
    return dict(floor_face_tag=floor['tag'],outer_edge_tags=outer['edge_tags'],islands=proofs,
        channel_diameter_bound_mm=min(gaps),all_floor_edge_tags=floor['edge_tags'],
        policy='minimum exact circle-circle and circle-rectangle gap; cutter projection only',
        holder_accessibility_verified=False)


def verify(b,spec,face,nx,uf,core,configure=False):
    proof=spec['multiple_circular_islands'];part=face.OwningPart;cam=nx.CAM
    core._assert_equal(int(face.Tag),proof['floor_face_tag'],'multi-island floor')
    core._assert_equal(int(part.Tag),spec['floor_owner_part_tag'],'multi-island owner')
    core._assert_equal(int(face.GetBody().Tag),spec['part_body_tag'],'multi-island body')
    edges={int(e.Tag):e for e in face.GetEdges()}
    core._assert_equal(sorted(edges),sorted(proof['all_floor_edge_tags']),'multi-island complete edges')
    def record(f):
        typ,p,d,box,r,_,sense=uf.Modeling.AskFaceData(f.Tag)
        uv=list(uf.Modeling.AskFaceUvMinmax(f.Tag))
        normal=list(uf.Modeling.AskFaceProps(f.Tag,[(uv[0]+uv[1])/2,(uv[2]+uv[3])/2])[5])
        return dict(tag=int(f.Tag),uf_type=int(typ),point=list(p),direction=list(d),bounds=list(box),radius=float(r),
            sense=int(sense),uv_bounds=uv,normal=normal,edge_tags=sorted(int(e.Tag) for e in f.GetEdges()))
    floor=record(face)
    for p in proof['islands']:
        edge=edges[p['edge_tag']];adj={int(f.Tag):f for f in edge.GetFaces()}
        core._assert_equal(sorted(adj),sorted([int(face.Tag),p['cylinder_face_tag']]),'island exact adjacency')
        cylinder=adj[p['cylinder_face_tag']]
        core._assert_equal(int(cylinder.GetBody().Tag),spec['part_body_tag'],'island cylinder body')
        actual=core._floor_convex_island(floor,[record(cylinder)])
        if actual is None:raise core.Unsupported('Circular island geometry changed')
        for key in ('center_xy','cylinder_bounds','expected_edge_bounds'):
            core._assert_numbers(actual[key],p[key],'fresh multi island '+key)
        core._assert_numbers([actual['radius'],actual['floor_z']],[p['radius'],p['floor_z']],'fresh island radius/Z')
        core._assert_equal(edge.SolidEdgeType,nx.Edge.EdgeType.Circular,'island circular edge')
        vs=edge.GetVertices();core._assert_numbers(core._xyz(vs[0]),core._xyz(vs[1]),'island closed edge')
        core._assert_numbers(list(uf.ModlGeneral.AskBoundingBox(edge.Tag)),p['expected_edge_bounds'],'island full rim')
    expected=[sorted(proof['outer_edge_tags'])]+[[p['edge_tag']] for p in proof['islands']]
    report=[]
    for key in ('PartBoundary','BlankBoundary'):
        boundary=getattr(b,key);core._floor_boundary_readback(boundary,spec,cam,capture=True)
        items=[x for x in boundary.BoundaryList.GetContents() if x]
        rows={tuple(sorted(int(m.Geometry.Tag) for m in x.BoundaryMemberList.GetContents())):x for x in items}
        core._assert_equal(sorted(rows),sorted(tuple(x) for x in expected),'multi island exact boundary loops')
        core._assert_equal(len(items),len(expected),'multi island unique boundary loops')
        core._assert_equal(rows[tuple(expected[0])].ToolSide,cam.BoundarySet.ToolSideTypes.InsideOrLeft,'outer side unchanged')
        for tags in expected[1:]:
            item=rows[tuple(tags)];before=item.ToolSide
            if key=='PartBoundary' and configure:item.ToolSide=cam.BoundarySet.ToolSideTypes.OutsideOrRight
            core._assert_equal(item.ToolSide,cam.BoundarySet.ToolSideTypes.OutsideOrRight,'exact island exclusion side')
            report.append(dict(boundary=key,edge_tags=tags,side_before=str(before),side_after=str(item.ToolSide)))
    return dict(native_topology_verified=True,boundaries=report,scope='exact independent circular islands and complete rectangular outer rim',coverage_verified=False)
