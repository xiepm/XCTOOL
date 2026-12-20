"""Bounded native executor for the qualified three-row vise shape strategy.

Fresh rectangular exterior topology, identity MCS, zero-offset automatic blank
and explicit direction blank distance are required. The source table is pinned
until additional selector/parameter combinations receive native evidence. This
does not implement the whole-part GUI or original failure/cancel semantics.
"""
import copy
import hashlib
import importlib
import json
import math
from pathlib import Path

import xc_shape_source_program as shape
import xc_frame_source_native as frame

SCHEMA='xc.shape_source.native_batch.v1'
ROOT=Path(__file__).resolve().parent
STRATEGY_SHA='077c87fa1c748896c9b0e4c0bdd4cad0765a02825d1f19ba78da50ae7eff175c'
TOOL_TEMPLATE_SHA='51031fd615542857f799d41f1dbc4be284083376a278538404b9a3784e63ffb7'
CAM_LIBRARY_SHA='8d83e0f99c7e16edcaa6c9028dcf7ad1b896c396eb00a835feef598d4e513cd8'
_NAMES=set(frame.SOURCE_MODULES)|{'xc_shape_source_program.py','xc_shape_curved_exterior.py','xc_2d_recognition.py',Path(__file__).name}
_LOADED={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in sorted(_NAMES)}


def _need(ok,message):
    if not ok:raise ValueError('SOURCE_SHAPE_'+message)


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
        allow_nan=False,separators=(',',':')).encode('utf8')).hexdigest()


def _number(value,label):
    _need(type(value) in (int,float) and math.isfinite(value),'INVALID_'+label)
    return float(value)


def _close(a,b):return len(a)==len(b) and all(abs(x-y)<=1e-7 for x,y in zip(a,b))


def qualify_rectangle(analysis):
    """Prove four planar rectangular outer walls and their actual top edges.

    A rectangular bounding box alone is insufficient. Every wall must contain
    exactly four linear edges, with the four expected corner pairs and complete
    top/bottom adjacency. The selected top and bottom may have internal holes.
    This is an executor admission rule, not the full original shape recognizer.
    """
    _need(analysis.get('units')=='mm' and analysis.get('geometry_supported') is True,'GEOMETRY_SCOPE')
    b=analysis['bounds'];_need(len(b)==6,'BOUNDS')
    b=[_number(x,'BOUND') for x in b]
    _need(all(b[i+3]-b[i]>1e-7 for i in range(3)),'DEGENERATE_BODY')
    body=analysis['body_tag'];faces=analysis['faces'];edges=analysis['edges']
    _need(len({f['tag'] for f in faces})==len(faces),'DUPLICATE_FACES')
    _need(len({e['tag'] for e in edges})==len(edges),'DUPLICATE_EDGES')
    em={e['tag']:e for e in edges};selected={};wall_edges=[];top_edges=[]
    for axis in range(3):
        for end in (0,1):
            value=b[axis+3*end];normal=[0.,0.,0.];normal[axis]=float(2*end-1)
            bounds=list(b);bounds[axis]=bounds[axis+3]=value
            candidates=[f for f in faces if f.get('uf_type')==22 and
                _close(f['normal'],normal) and _close(f['bounds'],bounds)]
            _need(len(candidates)==1,'EXTERIOR_PLANE_UNIQUE')
            selected[(axis,end)]=candidates[0]
    top=selected[(2,1)];bottom=selected[(2,0)]
    for axis in (0,1):
        other=1-axis
        for end in (0,1):
            wall=selected[(axis,end)];tags=wall['edge_tags']
            _need(len(tags)==4 and len(set(tags))==4,'WALL_NOT_FOUR_EDGES')
            corners=[]
            for u,z in ((0,0),(0,1),(1,1),(1,0)):
                p=[0.,0.,0.];p[axis]=b[axis+3*end];p[other]=b[other+3*u];p[2]=b[2+3*z];corners.append(p)
            expected=list(zip(corners,corners[1:]+corners[:1]));seen=set()
            for tag in tags:
                _need(tag in em,'MISSING_EDGE')
                edge=em[tag];verts=edge['vertices']
                _need(edge.get('body_tag')==body and edge.get('linear') is True and
                    edge.get('circular') is False and len(verts)==2,'WALL_CURVE_UNSUPPORTED')
                _need(len(edge['face_tags'])==2 and wall['tag'] in edge['face_tags'],'EDGE_ADJACENCY')
                indices=[i for i,(a,c) in enumerate(expected) if
                    (_close(verts[0],a) and _close(verts[1],c)) or
                    (_close(verts[1],a) and _close(verts[0],c))]
                _need(len(indices)==1 and indices[0] not in seen,'WALL_RECTANGLE_INCOMPLETE')
                seen.add(indices[0])
                if all(abs(p[2]-b[5])<=1e-7 for p in verts):
                    _need(top['tag'] in edge['face_tags'] and tag in top['edge_tags'],'TOP_ADJACENCY')
                    top_edges.append(tag)
                elif all(abs(p[2]-b[2])<=1e-7 for p in verts):
                    _need(bottom['tag'] in edge['face_tags'] and tag in bottom['edge_tags'],'BOTTOM_ADJACENCY')
            _need(seen=={0,1,2,3},'WALL_RECTANGLE_INCOMPLETE')
            wall_edges.extend(tags)
    _need(len(top_edges)==len(set(top_edges))==4 and len(set(wall_edges))==12,'EXTERIOR_TOPOLOGY')
    # Source92500 sample starts are retained; no arbitrary-edge enumeration order.
    xmin,ymin,zmin,xmax,ymax,zmax=b
    vertices=[[xmin,ymin,zmax],[xmin,ymax,zmax],[xmax,ymax,zmax],[xmax,ymin,zmax]]
    ordered=[]
    for a,c in zip(vertices,vertices[1:]+vertices[:1]):
        matches=[t for t in top_edges if
            (_close(em[t]['vertices'][0],a) and _close(em[t]['vertices'][1],c)) or
            (_close(em[t]['vertices'][1],a) and _close(em[t]['vertices'][0],c))]
        _need(len(matches)==1,'TOP_EDGE_ORDER');ordered.append(matches[0])
    return dict(body_tag=body,bounds=b,outer_plane_tags=[selected[k]['tag'] for k in sorted(selected)],
        top_edge_tags=ordered,vertices=vertices,
        qualification='axis-aligned six outer planes/four rectangular walls with actual edge adjacency',
        original_general_recognition_equivalence=False)



def qualify_projected_exterior(analysis):
    """Suction-only +Z projection of an actual rectangular bottom perimeter.

    Upper outside walls may have straight orthogonal steps. This admits one
    simple planar face per outside wall and one highest planar top; it does not
    infer a rectangular exterior from a body bounding box alone. The generated
    zmax loop is explicitly projected, never reported as an actual top edge.
    Internal top features remain bound through the existing WORKPIECE body.
    """
    _need(analysis.get('units')=='mm' and analysis.get('geometry_supported') is True,'GEOMETRY_SCOPE')
    b=[_number(v,'BOUND') for v in analysis['bounds']]
    _need(len(b)==6 and all(b[i+3]>b[i]+1e-7 for i in range(3)),'BOUNDS')
    faces=analysis['faces'];edges=analysis['edges'];body=analysis['body_tag']
    fm={f['tag']:f for f in faces};em={e['tag']:e for e in edges}
    _need(len(fm)==len(faces) and len(em)==len(edges),'DUPLICATE_TOPOLOGY')
    zmin,zmax=b[2],b[5]
    bottoms=[f for f in faces if f['uf_type']==22 and _close(f['normal'],[0,0,-1]) and
             _close(f['bounds'],[b[0],b[1],zmin,b[3],b[4],zmin])]
    tops=[f for f in faces if f['uf_type']==22 and _close(f['normal'],[0,0,1]) and
          abs(f['bounds'][2]-zmax)<1e-7 and abs(f['bounds'][5]-zmax)<1e-7]
    _need(len(bottoms)==len(tops)==1,'PROJECTED_BASE_TOP_UNIQUE')
    bottom,top=bottoms[0],tops[0]
    verts=[[b[0],b[1],zmin],[b[0],b[4],zmin],[b[3],b[4],zmin],[b[3],b[1],zmin]]
    bottom_edges=[];walls={};wall_proof=[]
    for a,c in zip(verts,verts[1:]+verts[:1]):
        axis=0 if abs(a[0]-c[0])<1e-7 else 1;other=1-axis
        end=0 if abs(a[axis]-b[axis])<1e-7 else 1
        matches=[e for e in edges if ((_close(e['vertices'][0],a) and _close(e['vertices'][-1],c)) or
                (_close(e['vertices'][0],c) and _close(e['vertices'][-1],a)))]
        _need(len(matches)==1,'PROJECTED_BASE_EDGE_UNIQUE')
        edge=matches[0]
        _need(edge.get('body_tag')==body and edge.get('linear') is True and edge.get('circular') is False and
              len(edge['vertices'])==2 and len(edge['face_tags'])==2 and bottom['tag'] in edge['face_tags'] and
              edge['tag'] in bottom['edge_tags'],'PROJECTED_BASE_EDGE_ADJACENCY')
        adjacent=[t for t in edge['face_tags'] if t!=bottom['tag']]
        _need(len(adjacent)==1 and adjacent[0] in fm,'PROJECTED_WALL_MISSING')
        wall=fm[adjacent[0]];normal=[0.,0.,0.];normal[axis]=2*end-1
        _need(wall['uf_type']==22 and _close(wall['normal'],normal),'PROJECTED_WALL_NORMAL')
        tags=wall['edge_tags']
        _need(len(tags)>=4 and len(tags)==len(set(tags)) and edge['tag'] in tags,'PROJECTED_WALL_LOOP')
        points=[];degree={}
        for tag in tags:
            _need(tag in em,'PROJECTED_WALL_EDGE_MISSING')
            e=em[tag];ev=e['vertices']
            _need(e.get('body_tag')==body and e.get('linear') is True and e.get('circular') is False and len(ev)==2 and
                  len(e['face_tags'])==2 and wall['tag'] in e['face_tags'],'PROJECTED_WALL_EDGE_ADJACENCY')
            _need(all(t in fm and tag in fm[t]['edge_tags'] for t in e['face_tags']),'PROJECTED_WALL_RECIPROCAL_ADJACENCY')
            _need(all(abs(v[axis]-a[axis])<1e-7 and all(b[k]-1e-7<=v[k]<=b[k+3]+1e-7 for k in range(3)) for v in ev),'PROJECTED_WALL_BOUNDS')
            _need(sum(abs(ev[0][k]-ev[1][k])>1e-7 for k in range(3))==1,'PROJECTED_WALL_NONORTHOGONAL')
            for v in ev:
                key=tuple(round(x,7) for x in v);degree[key]=degree.get(key,0)+1
            points.extend(ev)
        _need(all(n==2 for n in degree.values()),'PROJECTED_WALL_OPEN_LOOP')
        # One connected edge loop excludes detached holes in the outer wall.
        links={}
        for tag in tags:
            a1,c1=[tuple(round(x,7) for x in v) for v in em[tag]['vertices']]
            links.setdefault(a1,set()).add(c1);links.setdefault(c1,set()).add(a1)
        seen=set();pending=[next(iter(links))]
        while pending:
            v=pending.pop()
            if v in seen:continue
            seen.add(v);pending.extend(links[v]-seen)
        _need(len(seen)==len(links),'PROJECTED_WALL_MULTIPLE_LOOPS')
        actual=[min(v[k] for v in points) for k in range(3)]+[max(v[k] for v in points) for k in range(3)]
        _need(_close(actual,wall['bounds']) and abs(actual[2]-zmin)<1e-7 and
              abs(actual[other]-b[other])<1e-7 and abs(actual[other+3]-b[other+3])<1e-7,'PROJECTED_WALL_EXTENTS')
        walls[(axis,end)]=wall;bottom_edges.append(edge['tag'])
        wall_proof.append(dict(face_tag=wall['tag'],edge_tags=sorted(tags),bounds=actual))
    _need(len({w['tag'] for w in walls.values()})==4,'PROJECTED_DISTINCT_WALLS')
    selected={**walls,(2,0):bottom,(2,1):top}
    return dict(body_tag=body,bounds=b,outer_plane_tags=[selected[k]['tag'] for k in sorted(selected)],
        bottom_edge_tags=bottom_edges,vertices=[[v[0],v[1],zmax] for v in verts],
        boundary_origin='actual bottom perimeter projected along ABS +Z to body top',
        wall_proof=sorted(wall_proof,key=lambda x:x['face_tag']),
        qualification='four actual rectangular base edges with reciprocal adjacency; four simple orthogonal planar outer walls; top projection',
        original_general_recognition_equivalence=False)


def qualify_polygon_exterior(analysis):
    """Suction +Z projection of native planar-wall polygon loops, including concavity.

    This is boundary admission for the existing executor. It neither classifies
    machining features nor infers a polygon from a bounding box.
    """
    _need(analysis.get('units')=='mm' and analysis.get('geometry_supported') is True,'POLYGON_GEOMETRY_SCOPE')
    bounds=[_number(v,'BOUND') for v in analysis['bounds']]
    _need(len(bounds)==6 and all(bounds[k+3]>bounds[k]+1.e-7 for k in range(3)),'POLYGON_BOUNDS')
    body=analysis['body_tag'];faces=analysis['faces'];edges=analysis['edges']
    fm={f['tag']:f for f in faces};em={e['tag']:e for e in edges}
    _need(len(fm)==len(faces) and len(em)==len(edges),'POLYGON_DUPLICATE_TOPOLOGY')
    zmin,zmax=bounds[2],bounds[5]
    bottoms=[f for f in faces if f['uf_type']==22 and _close(f['normal'],[0,0,-1]) and
             abs(f['bounds'][2]-zmin)<1.e-7 and abs(f['bounds'][5]-zmin)<1.e-7]
    tops=[f for f in faces if f['uf_type']==22 and _close(f['normal'],[0,0,1]) and
          abs(f['bounds'][2]-zmax)<1.e-7 and abs(f['bounds'][5]-zmax)<1.e-7]
    _need(len(bottoms)==len(tops)==1,'POLYGON_BASE_TOP_UNIQUE')
    bottom,top=bottoms[0],tops[0]
    def key(v):return tuple(round(float(x),7) for x in v)
    def cross(a,b):return a[0]*b[1]-a[1]*b[0]
    def sub(a,b):return [a[i]-b[i] for i in range(2)]
    def on(p,a,b):
        d=sub(b,a);q=sub(p,a)
        return abs(cross(d,q))<=1.e-6 and min(a[0],b[0])-1.e-7<=p[0]<=max(a[0],b[0])+1.e-7 and min(a[1],b[1])-1.e-7<=p[1]<=max(a[1],b[1])+1.e-7
    def intersects(a,b,c,d):
        ab=sub(b,a);cd=sub(d,c)
        v=[cross(ab,sub(c,a)),cross(ab,sub(d,a)),cross(cd,sub(a,c)),cross(cd,sub(b,c))]
        return v[0]*v[1]<-1.e-12 and v[2]*v[3]<-1.e-12 or any((on(c,a,b),on(d,a,b),on(a,c,d),on(b,c,d)))
    links={};pairs={};curved=[]
    for tag in bottom['edge_tags']:
        _need(tag in em,'POLYGON_BASE_EDGE_MISSING')
        e=em[tag];v=e['vertices']
        _need(e.get('body_tag')==body and len(v)==2 and len(e['face_tags'])==2 and bottom['tag'] in e['face_tags'] and
              all(t in fm and tag in fm[t]['edge_tags'] for t in e['face_tags']) and
              all(abs(p[2]-zmin)<1.e-7 for p in v),'POLYGON_BASE_EDGE_ADJACENCY')
        if not e.get('linear'):
            _need(e.get('circular') is True,'POLYGON_BASE_CURVE_UNSUPPORTED')
            curved.append(e);continue
        _need(e.get('circular') is False and key(v[0])!=key(v[1]),'POLYGON_DEGENERATE_EDGE')
        a,b=map(key,v);pair=tuple(sorted((a,b)))
        _need(pair not in pairs,'POLYGON_DUPLICATE_EDGE')
        pairs[pair]=tag;links.setdefault(a,set()).add(b);links.setdefault(b,set()).add(a)
    _need(len(links)>=3 and all(len(v)==2 for v in links.values()),'POLYGON_OPEN_OR_BRANCH_LOOP')
    pending=set(links);loops=[]
    while pending:
        first=min(pending);chain=[first];previous=None;current=first
        while True:
            choices=sorted(links[current]-({previous} if previous is not None else set()))
            _need(bool(choices),'POLYGON_OPEN_LOOP')
            nxt=choices[0]
            if nxt==first:break
            _need(nxt not in chain and len(chain)<len(links),'POLYGON_REPEAT_VERTEX')
            chain.append(nxt);previous,current=current,nxt
        _need(len(chain)>=3,'POLYGON_SHORT_LOOP')
        pending.difference_update(chain)
        pairs_xy=list(zip(chain,chain[1:]+chain[:1]))
        for i,(a,b) in enumerate(pairs_xy):
            for j,(c,d) in enumerate(pairs_xy):
                if j<=i or j==i+1 or (i==0 and j==len(chain)-1):continue
                _need(not intersects(a,b,c,d),'POLYGON_SELF_INTERSECTION')
        area=sum(cross(a,b) for a,b in pairs_xy)/2.
        _need(abs(area)>1.e-6,'POLYGON_ZERO_AREA')
        loops.append((abs(area),chain,area))
    loops.sort(key=lambda r:(-r[0],r[1]))
    outer=loops[0][1]
    if loops[0][2]>0:outer=[outer[0]]+list(reversed(outer[1:]))
    def inside(p):
        flag=False
        for a,b in zip(outer,outer[1:]+outer[:1]):
            if on(p,a,b):return True
            if (a[1]>p[1])!=(b[1]>p[1]) and p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0]:flag=not flag
        return flag
    def segment_inside(a,b):
        if not inside(a) or not inside(b):return False
        cuts=[0.,1.];ab=sub(b,a)
        for c,d in zip(outer,outer[1:]+outer[:1]):
            cd=sub(d,c);den=cross(ab,cd)
            if abs(den)>1.e-12:
                t=cross(sub(c,a),cd)/den;u=cross(sub(c,a),ab)/den
                if -1.e-8<=t<=1+1.e-8 and -1.e-8<=u<=1+1.e-8:cuts.append(max(0.,min(1.,t)))
        cuts=sorted(set(cuts))
        return all(inside([a[k]+(b[k]-a[k])*(x+y)/2 for k in range(2)]) for x,y in zip(cuts,cuts[1:]))
    def box_inside(bb):
        pts=[[bb[0],bb[1]],[bb[0],bb[4]],[bb[3],bb[4]],[bb[3],bb[1]]]
        return all(segment_inside(a,b) for a,b in zip(pts,pts[1:]+pts[:1]))
    _need(_close([min(v[0] for v in outer),min(v[1] for v in outer),zmin,max(v[0] for v in outer),max(v[1] for v in outer),zmin],
                 [bounds[0],bounds[1],zmin,bounds[3],bounds[4],zmin]),'POLYGON_BASE_EXTENTS')
    proofs=[];outer_walls=[];base_tags=[]
    rings=[outer]
    for _,chain,area in loops[1:]:
        _need(all(inside(v) for v in chain) and all(segment_inside(a,b) for a,b in zip(chain,chain[1:]+chain[:1])),'POLYGON_DISJOINT_BASE')
        rings.append(chain if area>0 else [chain[0]]+list(reversed(chain[1:])))
    for ri,ring in enumerate(rings):
        for a,b in zip(ring,ring[1:]+ring[:1]):
            tag=pairs[tuple(sorted((a,b)))];e=em[tag]
            wall=fm[next(t for t in e['face_tags'] if t!=bottom['tag'])]
            dx,dy=b[0]-a[0],b[1]-a[1];length=math.hypot(dx,dy);normal=[-dy/length,dx/length,0.]
            _need(wall['uf_type']==22 and _close(wall['normal'],normal),'POLYGON_WALL_NORMAL')
            tags=wall['edge_tags'];degree={};wl={};points=[]
            _need(len(tags)>=4 and len(tags)==len(set(tags)),'POLYGON_WALL_LOOP')
            for wt in tags:
                _need(wt in em,'POLYGON_WALL_EDGE_MISSING')
                edge=em[wt];ev=edge['vertices']
                _need(edge.get('body_tag')==body and edge.get('linear') is True and edge.get('circular') is False and len(ev)==2 and
                    len(edge['face_tags'])==2 and wall['tag'] in edge['face_tags'] and
                    all(t in fm and wt in fm[t]['edge_tags'] for t in edge['face_tags']),'POLYGON_WALL_EDGE_ADJACENCY')
                for v in ev:
                    along=((v[0]-a[0])*dx+(v[1]-a[1])*dy)/length
                    _need(abs((v[0]-a[0])*normal[0]+(v[1]-a[1])*normal[1])<1.e-6 and
                        -1.e-7<=along<=length+1.e-7 and zmin-1.e-7<=v[2]<=zmax+1.e-7,'POLYGON_WALL_OVERHANG')
                aa,bb=map(key,ev)
                _need(aa!=bb,'POLYGON_ZERO_WALL_EDGE')
                wl.setdefault(aa,set()).add(bb);wl.setdefault(bb,set()).add(aa)
                for v in (aa,bb):degree[v]=degree.get(v,0)+1
                points.extend(ev)
            _need(all(n==2 for n in degree.values()),'POLYGON_WALL_OPEN_LOOP')
            seen=set();todo=[next(iter(wl))]
            while todo:
                v=todo.pop()
                if v in seen:continue
                seen.add(v);todo.extend(wl[v]-seen)
            _need(len(seen)==len(wl),'POLYGON_WALL_MULTIPLE_LOOPS')
            actual=[min(v[k] for v in points) for k in range(3)]+[max(v[k] for v in points) for k in range(3)]
            _need(_close(actual,wall['bounds']),'POLYGON_WALL_EXTENTS')
            if ri==0:
                outer_walls.append(wall['tag']);base_tags.append(tag)
                proofs.append(dict(face_tag=wall['tag'],edge_tags=sorted(tags),bounds=actual,normal=normal))
    _need(len(set(outer_walls))==len(outer),'POLYGON_DISTINCT_WALLS')
    for face in faces:
        if face['uf_type']==22:
            n=face['normal']
            _need(abs(n[2])<1.e-7 or abs(abs(n[2])-1)<1.e-7,'POLYGON_INCLINED_PLANE')
            for tag in face['edge_tags']:
                _need(tag in em,'POLYGON_FACE_EDGE_MISSING')
                e=em[tag]
                if e['linear']:_need(segment_inside(*e['vertices']),'POLYGON_EDGE_OUTSIDE')
                else:
                    _need(all(t in fm for t in e['face_tags']),'POLYGON_UNSUPPORTED_CURVE')
                    adjacent=[fm[t] for t in e['face_tags'] if fm[t]['uf_type']!=22]
                    _need(len(adjacent)==1 and box_inside(adjacent[0]['bounds']),'POLYGON_CURVE_OUTSIDE')
        else:
            _need(box_inside(face['bounds']),'POLYGON_CURVED_FACE_OUTSIDE')
    return dict(body_tag=body,bounds=bounds,outer_plane_tags=outer_walls+[bottom['tag'],top['tag']],
        bottom_edge_tags=base_tags,vertices=[[v[0],v[1],zmax] for v in outer],
        boundary_origin='actual simple polygon bottom perimeter projected along ABS +Z to body top',
        wall_proof=proofs,internal_linear_loops=len(rings)-1,internal_circular_edges=len(curved),
        signed_area_xy=-loops[0][0],qualification='native closed polygon, outward adjacent vertical planar walls, contained remaining geometry; concave perimeter retained',
        original_general_recognition_equivalence=False)


def qualify_automatic_exterior(analysis,strategy_sha):
    try:return qualify_rectangle(analysis)
    except ValueError as exc:
        # Preserve every other strict-path error. Only the separately tested
        # suction table may use the explicitly projected boundary extension.
        if str(exc)!='SOURCE_SHAPE_EXTERIOR_PLANE_UNIQUE' or strategy_sha!=SUCTION_SHA:raise
    try:return qualify_projected_exterior(analysis)
    except ValueError as exc:
        if str(exc)!='SOURCE_SHAPE_PROJECTED_BASE_EDGE_UNIQUE':raise
    try:return qualify_polygon_exterior(analysis)
    except ValueError as exc:
        if str(exc)!='SOURCE_SHAPE_POLYGON_OPEN_OR_BRANCH_LOOP':raise
    import xc_shape_curved_exterior
    return xc_shape_curved_exterior.qualify(analysis)

def compile_batch(shape_plan,context_plan,*,blank_distance,name_prefix,existing_snapshot=None):
    shape.assert_current(shape_plan)
    for n,h in _LOADED.items():_need(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h,'MODULE_CHANGED_RELOAD:'+n)
    _need(shape_plan['ready_for_geometry_binding'],'MATCHING_NOT_READY')
    _need(shape_plan['catalog']['source']['sha256']==STRATEGY_SHA,'STRATEGY_NOT_QUALIFIED')
    _need([s['process_type'] for s in shape_plan['steps']]==[101,602,103],'ALL_ROWS_REQUIRED')
    _need(isinstance(name_prefix,str) and bool(name_prefix) and name_prefix.isascii() and
        all(c.isalnum() or c=='_' for c in name_prefix) and len(name_prefix)<=40,'NAME_PREFIX')
    distance=_number(blank_distance,'DIRECTION_BLANK_DISTANCE');_need(distance>=0,'NEGATIVE_BLANK_DISTANCE')
    frame._assert_contract(context_plan)
    _need(context_plan['process_config']==shape_plan['selection_contract'],'CONFIGURATION_CONFLICT')
    rectangle=qualify_rectangle(context_plan['analysis'])
    tools={};operations=[]
    for index,step in enumerate(shape_plan['steps'],1):
        selected=step['tool_selection']['selected'];name=selected['name'];dims=selected['dimensions_mm']
        _need([x['value'] for x in selected['original_record']['integers_a']]==[101,1,1],'TOOL_KIND')
        _need(dims['D']>0 and dims['L']>0 and dims['FL']>0 and dims['R']==0,'TOOL_DIMENSIONS')
        writes=selected['integer_metadata']['writes']
        _need([w['parameter'] for w in writes]==[1017,1038,1040,1041] and
            all(type(w['value']) is int and w['value']>0 for w in writes),'TOOL_METADATA')
        _need(name not in tools or tools[name]==selected,'INCONSISTENT_TOOL');tools[name]=copy.deepcopy(selected)
        f=step['raw_fields'];kind=step['process_type']
        params={264:float(f['floor_stock'])}
        if kind==101:params.update({266:distance,336:float(f['depth_per_cut']),273:float(f['stepover'])})
        elif kind==602:params.update({265:float(f['side_stock']),342:float(f['depth_per_cut'])})
        else:params.update({265:float(f['side_stock']),312:float(f['depth_per_cut']),273:float(f['stepover'])})
        operations.append(dict(name=name_prefix+'_SH%03d'%index,process_type=kind,
            step=copy.deepcopy(step),doubles={str(k):v for k,v in params.items()},
            integers={'346':0} if kind==602 else {},spindle=float(f['spindle_rpm']),feed=float(f['cut_feed'])))
    import xc_part_source_native as coordinator
    tools=coordinator.bind_library_tools(tools,existing_snapshot,part_tag=context_plan['analysis']['part_tag'],
        source='1D9E20:1DA150 919F0 ->1DA155 tag;1DA15A skips creation;existing cutter bound')
    out=dict(schema=SCHEMA,shape_plan_sha256=shape_plan['sha256'],context_sha256=context_plan['frame_source_contract_sha256'],
        part_tag=context_plan['analysis']['part_tag'],rectangle=rectangle,tools=tools,operations=operations,
        blank_distance=distance,name_prefix=name_prefix,source_modules=copy.deepcopy(_LOADED),
        context_source='C051D0 doubleBlankDist->direction+300;BCF0F0 root payload->row+8;1ED555->reader+228->UF266',
        whole_part_complete=False,source_failure_semantics_verified=False)
    if existing_snapshot is not None:out['existing_tools']=copy.deepcopy(existing_snapshot)
    out['sha256']=_digest(out);return out


def execute_batch(part,shape_plan,context_plan,batch,*,program_group,workpiece_group,frame_template,tool_template,record,prior_context=None):
    """Create all three qualified operations. Records residuals; never saves."""
    import NXOpen as nx
    import NXOpen.CAM
    import NXOpen.UF
    import xc_part_source_native as coordinator
    core=importlib.import_module('complex_cam');session=nx.Session.GetSession();uf=nx.UF.UFSession.GetUFSession()
    _need(callable(record),'EVENT_RECORDER')
    _need(session.Parts.Work==part and part.PartUnits==nx.BasePart.Units.Millimeters,'WORK_PART')
    _need(compile_batch(shape_plan,context_plan,blank_distance=batch['blank_distance'],name_prefix=batch['name_prefix'],existing_snapshot=batch.get('existing_tools'))==batch,'BATCH_CHANGED')
    fresh=core.plan(part,context_plan['config'])
    _need(fresh['frame_source_contract']==context_plan['frame_source_contract'],'FRESH_PLAN_CHANGED')
    _need(qualify_rectangle(fresh['analysis'])==batch['rectangle'] and int(part.Tag)==batch['part_tag'],'GEOMETRY_CHANGED')
    setup=part.CAMSetup;body=nx.TaggedObjectManager.GetTaggedObject(batch['rectangle']['body_tag'])
    _need(all(g.OwningPart==part for g in (program_group,workpiece_group)),'CONTEXT_OWNER')
    binding=frame._group_mcs_binding(part,workpiece_group.GetParent(),nx,uf,core)
    children=list(workpiece_group.GetMembers())
    if prior_context is None:
        _need(not list(program_group.GetMembers()) and all(type(g).__name__=='OrientGeometry' and
            g.OwningPart==part and not list(g.GetMembers()) for g in children),'CONTEXT_NOT_EMPTY')
    previous=coordinator.validate_prior(part,program_group,workpiece_group,nx,prior_context)
    bt,offsets=uf.Cam.AskAutoBlank(workpiece_group.Tag)
    blank_readback=frame.validate_zero_auto_blank(bt,offsets)
    _,items=uf.Camgeom.AskItems(workpiece_group.Tag,nx.UF.Cam.GeomType.PART)
    _need([int(t) for item in items for t in uf.Camgeom.AskCollectorItems(item)[1]]==[int(body.Tag)],'CONTEXT_PART')
    import xc_hole_source_native as holes
    reused=holes.validate_tool_names(part,batch['tools'])
    _need(not any(o.Name in [s['name'] for s in batch['operations']] for o in setup.CAMOperationCollection),'NAME_COLLISION')
    paths=[Path(frame_template),Path(tool_template)]
    for p,h in zip(paths,[shape.reader.TEMPLATE_SHA256,TOOL_TEMPLATE_SHA]):
        _need(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==h,'TEMPLATE_BYTES')
    coordinator.check_templates(session,paths)
    dll=Path(session.GetEnvironmentVariableValue('UGII_BASE_DIR'))/'NXBIN/libufun_cam.dll'
    _need(hashlib.sha256(dll.read_bytes()).hexdigest()==CAM_LIBRARY_SHA,'CAM_LIBRARY')
    out=dict(schema='xc.shape_source.execution.v1',ok=False,batch_sha256=batch['sha256'],events=[],
        created_tools=[],reused_tools=[],created_operations=[],source_failure_semantics_verified=False,whole_part_complete=False)
    def event(kind,**data):
        out['events'].append(dict(kind=kind,**data));record(copy.deepcopy(out))
    event('preflight',mcs=binding,geometry=batch['rectangle'],auto_blank=blank_readback)
    try:
        session.SetUndoMark(nx.Session.MarkVisibility.Visible,'XC source shape matching batch')
        coordinator.register_templates(session,paths)
        native_tools={}
        for name,selected in batch['tools'].items():
            if name in reused:
                native_tools[name]=nx.TaggedObjectManager.GetTaggedObject(reused[name]['tag'])
                out['reused_tools'].append(copy.deepcopy(reused[name]));event('tool_reused_unchanged',name=name)
                continue
            tool=setup.CAMGroupCollection.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),paths[1].stem,'MILL',nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
            native_tools[name]=tool;out['created_tools'].append(dict(name=name,tag=int(tool.Tag)));event('tool_created',name=name)
            event('tool_definition_attributes',name=name,receipt=coordinator.write_new_tool_classification(tool,selected,nx,stage='definition'))
            for i,k in [(1000,'D'),(1001,'L'),(1002,'FL')]:uf.Param.SetDoubleValue(tool.Tag,i,selected['dimensions_mm'][k])
            for w in selected['integer_metadata']['writes']:uf.Param.SetIntValue(tool.Tag,w['parameter'],w['value'])
            event('tool_record_attributes',name=name,receipt=coordinator.write_new_tool_classification(tool,selected,nx,stage='record'))
            event('tool_holder',name=name,receipt=coordinator.materialize_tool_holder(tool,selected,nx,uf))
            setup.SetTemplateStatus([tool],False,False)
            dims={str(i):uf.Param.AskDoubleValue(tool.Tag,i) for i in [1000,1001,1002,1005]}
            ints={str(i):uf.Param.AskIntValue(tool.Tag,i) for i in [1017,1038,1040,1041]}
            _need(all(dims[str(i)]==selected['dimensions_mm'][k] for i,k in [(1000,'D'),(1001,'L'),(1002,'FL'),(1005,'R')]),'TOOL_DIMENSION_READBACK')
            _need(all(ints[str(w['parameter'])]==w['value'] for w in selected['integer_metadata']['writes']),'TOOL_METADATA_READBACK')
            event('tool_bound',name=name,dimensions=dims,integers=ints)
        for spec in batch['operations']:
            step=spec['step'];kind=spec['process_type']
            op=nx.TaggedObjectManager.GetTaggedObject(uf.Oper.Create(paths[0].stem,step['template']['subtype']))
            out['created_operations'].append(dict(name=spec['name'],tag=int(op.Tag)));event('operation_created')
            _need(op.OwningPart==part and 'NXOpen.CAM.'+type(op).__name__==step['template']['nx_type'],'OPERATION_TYPE')
            op.SetName(spec['name'])
            for parent in (program_group,workpiece_group,native_tools[step['raw_fields']['tool_name']]):uf.Ncgroup.AcceptMember(parent.Tag,op.Tag)
            setup.SetTemplateStatus([op],False,False)
            factory={101:'CreateFaceMillingBuilder',602:'CreateZlevelMillingBuilder',103:'CreatePlanarMillingBuilder'}[kind]
            builder=getattr(setup.CAMOperationCollection,factory)(op)
            try:
                builder.FeedsBuilder.SpindleRpmToggle=1;builder.FeedsBuilder.SpindleRpmBuilder.Value=spec['spindle']
                builder.FeedsBuilder.FeedCutBuilder.Unit=nx.CAM.FeedRateUnit.PerMinute
                builder.FeedsBuilder.FeedCutBuilder.Value=spec['feed'];builder.Commit()
            finally:builder.Destroy()
            for k,v in spec['integers'].items():uf.Param.SetIntValue(op.Tag,int(k),v)
            for k,v in spec['doubles'].items():uf.Param.SetDoubleValue(op.Tag,int(k),v)
            if kind in (101,103):
                gt=nx.UF.Cam.GeomType.BLANK if kind==101 else nx.UF.Cam.GeomType.PART
                _need(uf.Cambnd.AskBoundaries(op.Tag,gt)[0]==0,'TEMPLATE_BOUNDARY')
                pts=copy.deepcopy(batch['rectangle']['vertices'])
                if kind==103:pts=pts[1:]+pts[:1]
                lines=[part.Curves.CreateLine(nx.Point3d(*a),nx.Point3d(*b)) for a,b in zip(pts,pts[1:]+pts[:1])]
                event('boundary_curves_created',name=op.Name,tags=[int(c.Tag) for c in lines])
                member=dict(has_stock=0,stock=0.,has_tolerances=0,tolerances=[.01,.01],has_feedrate=0,feedrate_unit=1,feedrate_value=33.,has_blank_distance=0,blank_distance=0.,has_tool_position=0,tool_position=2)
                recipe=dict(geometry_type=1 if kind==101 else 0,curve_tags=[int(c.Tag) for c in lines],boundary_data=dict(boundary_type=0,plane_type=1,origin=[0.,0.,0.],matrix=[1.,0.,0.,0.,1.,0.,0.,0.,1.],material_side=1,ignore_holes=0,ignore_islands=0,ignore_chamfers=0,app_data=None),member_app_data=[copy.deepcopy(member) for c in lines])
                frame._append_group_boundary(op,recipe,nx,uf,session)
                _need(uf.Cambnd.AskBoundaries(op.Tag,gt)[0]==1,'BOUNDARY_READBACK')
                if kind==103:
                    point=[0.,0.,batch['rectangle']['bounds'][2]]
                    xf=uf.So.CreateXformDoubles(part.Tag,nx.UF.So.UpdateOption.DONT_UPDATE,point,[1.,0.,0.],[0.,1.,0.],1.)
                    uf.Param.SetTagValue(op.Tag,3007,xf)
                    _need(list(uf.So.AskPointOfXform(uf.Param.AskTagValue(op.Tag,3007)))==point,'FLOOR_READBACK')
                event('geometry_bound',name=op.Name,recipe=recipe)
            else:_need(uf.Camgeom.AskItems(op.Tag,nx.UF.Cam.GeomType.CUT_AREA)[0]==0,'TEMPLATE_CUT_AREA')
            actual={k:uf.Param.AskDoubleValue(op.Tag,int(k)) for k in spec['doubles']}
            _need(actual==spec['doubles'],'PARAMETER_READBACK')
            _need(uf.Param.AskDoubleValue(op.Tag,4005)==spec['spindle'],'SPINDLE_READBACK')
            event('fields_bound',name=op.Name,values=actual)
            setup.GenerateToolPath([op]);_need(op.AskPathExists() and op.GetToolpathLength()>0,'NO_PATH')
            event('generated',name=op.Name,length=op.GetToolpathLength(),cutting=op.GetToolpathCuttingLength(),time=op.GetToolpathTime())
        _need([int(o.Tag) for o in program_group.GetMembers()]==[x['tag'] for x in previous['data']['operations']]+[x['tag'] for x in out['created_operations']],'PROGRAM_ORDER')
        out['ok']=True;event('complete_within_scope')
    except Exception as exc:
        import traceback
        out['error']=dict(type=type(exc).__name__,message=str(exc),traceback=traceback.format_exc());event('failed_with_residuals')
    return out


# Existing whole-part automatic route: selected exterior rows share its tool
# creation, Undo transaction, geometry recapture, gouge check and persistence.
SUCTION_SHA='c831e09bd14053c777a0ccce9aa88328c92c6a840f139ec443d21af9aa9e0d0d'
QUALIFIED_STRATEGIES={STRATEGY_SHA:[101,602,103],SUCTION_SHA:[101,103,103]}
AUTOMATIC_KIND='shape_template'
def automatic_plan(bound,analysis,config):
    """Explicitly confirmed shape resource; all rows or a visible rejection.

    Cross-catalog D10C/F mapping is independent policy for these two pinned
    templates. It never edits/renames the source library or claims original
    missing-name fallback equivalence. Candidate numeric fields are decisive.
    """
    import xc_auto_tools as auto, xc_template_routes as templates
    from ms_tool_library_reader import parse_bytes
    ref=bound['shape'];raw=Path(ref['path']).read_bytes()
    _need(hashlib.sha256(raw).hexdigest()==ref['sha256'],'CONFIRMED_TEMPLATE_CHANGED')
    _need(ref['sha256'] in QUALIFIED_STRATEGIES,'STRATEGY_NOT_QUALIFIED')
    catalog=shape.parse_v4(raw,source_path=ref['path'],expected_sha256=ref['sha256'])
    _need([int(r['fields']['process_type']) for r in catalog['rows']]==QUALIFIED_STRATEGIES[ref['sha256']],'ALL_ROWS_REQUIRED')
    rectangle=qualify_automatic_exterior(analysis,ref['sha256'])
    lib=bound['tool_library'];data=Path(lib['path']).read_bytes()
    _need(hashlib.sha256(data).hexdigest()==lib['sha256'],'CONFIRMED_LIBRARY_CHANGED')
    parsed=parse_bytes(data,lib['path'])
    reach=analysis['size'][2]+config['stock_top']
    specs=[]
    for i,row in enumerate(catalog['rows'],1):
        f=row['fields'];kind=int(f['process_type']);requested=f['tool_name']
        _need(requested in ('D10C','D10F'),'TOOL_REQUIREMENT_NOT_QUALIFIED')
        # These exact pinned tables name the flat D10 rough/finish roles.
        candidates=[]
        for record in parsed['records']:
            selected=auto._record(record,parsed,data,lib['path'],None)
            d=selected['dimensions_mm']
            if (not selected['reasons'] and selected['type_code']==101 and
                d['D']==10. and d['R']==0. and d['FL']>=reach):
                candidates.append((record,selected))
        exact=[pair for pair in candidates if pair[1]['name']==requested]
        preferred='D10-精' if requested=='D10F' else 'D10-粗'
        preferred_rows=[pair for pair in candidates if pair[1]['name']==preferred]
        _need(bool(candidates),'NO_ELIGIBLE_D10_FLAT_TOOL:'+requested)
        _need(len(exact)<=1 and len(preferred_rows)<=1,'AMBIGUOUS_TOOL_NAME:'+requested)
        record,selected=(exact or preferred_rows or candidates)[0]
        selected.update(selected_id=selected['id'],source_id=selected['id'])
        mapping=dict(requested_name=requested,selected_name=selected['name'],
            selected_id=selected['id'],required_flute_mm=reach,
            candidates=[v['id'] for r,v in candidates],
            policy='exact qualified name, then explicit rough/finish catalog name, then numeric-equivalent library order',
            numeric_requirement=dict(type_code=101,D=10.,R=0.),
            original_missing_name_behavior_equivalent=False)
        mapped=copy.deepcopy(row);mapped['fields']['tool_name']=selected['name']
        resolved=shape.child.resolve_frame_child(mapped,record,policy=shape.child.SOURCE_POLICY,
            source=dict(strategy=row['source'],tool_id=selected['id'],mapping=mapping))
        child=resolved['selected'] if resolved['selection_ready'] else None
        fields={};provenance={}
        for key in ('spindle_rpm','cut_feed','depth_per_cut','stepover','side_stock','floor_stock'):
            val=float(f[key]);_need(math.isfinite(val),'NONFINITE_PARAMETER:'+key)
            source='template_literal'
            if key=='stepover' and val==-200:
                if child is not None:
                    import struct
                    val=struct.unpack('<8d3i',bytes.fromhex(child['numeric_raw_hex']))[3]
                    source='selected_tool_process_percent'
                else:
                    val=100.*config['stepover']/selected['dimensions_mm']['D']
                    source='visible_request_stepover_mm_no_library_process'
            _need(key in ('side_stock','floor_stock') or val>0,'PARAMETER_NOT_POSITIVE:'+key)
            if key=='stepover':_need(0<val<=100,'STEP_PERCENT_RANGE')
            fields[key]=val
            provenance[key]=dict(raw=f[key],applied=val,source=source,
                child_offset=child['numeric_offset']+24 if source=='selected_tool_process_percent' else None)
        _need(config['stock_top']>fields['floor_stock'] if kind==101 else True,'TOP_STOCK_MUST_EXCEED_FACE_ALLOWANCE')
        params={264:fields['floor_stock']}
        if kind==101:params.update({266:config['stock_top'],336:fields['depth_per_cut'],273:fields['stepover']})
        elif kind==602:params.update({265:fields['side_stock'],342:fields['depth_per_cut']})
        else:params.update({265:fields['side_stock'],312:fields['depth_per_cut'],273:fields['stepover']})
        lc=copy.deepcopy(config);lc.update(spindle_rpm=fields['spindle_rpm'],cut_feed=fields['cut_feed'])
        specs.append(dict(kind=AUTOMATIC_KIND,name=config['name_prefix']+'_SH%03d'%i,
            face_tags=[rectangle['outer_plane_tags'][-1]],template=templates.TYPE,
            subtype=f['subtype'],expected_nx_type=shape._CLASSES[kind].split('.')[-1],
            template_source=templates.evidence(),auto_tool=selected,auto_config=lc,
            automatic_feature_id='EXTERIOR',shape_template=dict(row=row,process_type=kind,
                rectangle=rectangle,mapping=mapping,child_resolution=resolved,
                parameters=provenance,doubles={str(k):v for k,v in params.items()},
                integers={'346':0} if kind==602 else {},spindle=fields['spindle_rpm'],feed=fields['cut_feed']),
            parameter_policy='pinned exterior template; explicit numeric-equivalent selected-library tool mapping',
            assembly_risk='fixture not modeled; suction template does not prove clamping clearance'))
    return specs


def create_automatic(part,setup,program,method,tool,wp,spec,nx,uf,core,clearance_origin):
    """Materialize a prepared exterior row in the existing atomic executor."""
    import NXOpen.CAM
    data=spec['shape_template'];kind=data['process_type']
    op=setup.CAMOperationCollection.Create(program,method,tool,wp,spec['template'],spec['subtype'],
        nx.CAM.OperationCollection.UseDefaultName.FalseValue,spec['name'])
    _need(type(op).__name__==spec['expected_nx_type'],'AUTOMATIC_OPERATION_TYPE')
    setup.SetTemplateStatus([op],False,False)
    factory={101:'CreateFaceMillingBuilder',602:'CreateZlevelMillingBuilder',103:'CreatePlanarMillingBuilder'}[kind]
    b=getattr(setup.CAMOperationCollection,factory)(op)
    try:
        b.FeedsBuilder.SpindleRpmToggle=1;b.FeedsBuilder.SpindleRpmBuilder.Value=data['spindle']
        b.FeedsBuilder.FeedCutBuilder.Unit=nx.CAM.FeedRateUnit.PerMinute
        b.FeedsBuilder.FeedCutBuilder.Value=data['feed']
        for key,value in core._feeds(spec['auto_config']).items():
            getattr(b.FeedsBuilder,key).Unit=nx.CAM.FeedRateUnit.PerMinute
            core._core._value(b.FeedsBuilder,key,value)
        plane=part.Planes.CreatePlane(nx.Point3d(*clearance_origin),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
        nc=b.NonCuttingBuilder
        nc.ClearanceBuilder.ClearanceType=nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane
        nc.ClearanceBuilder.PlaneXform=plane
        nc.InitialType=nx.CAM.NcmPlanarBuilder.InitialTypes.Clearance
        nc.FinalType=nx.CAM.NcmPlanarBuilder.FinalTypes.Clearance
        nc.TransferWithinLevelsType=nx.CAM.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance
        if kind==602:nc.TransferBetweenRegionsBuilder.Type=nx.CAM.NcmTransfer.TransferTypes.Clearance
        else:nc.TransferBetweenLevelsType=nx.CAM.NcmPlanarBuilder.TransferBetweenLevelsTypes.Clearance
        data['clearance_origin']=list(clearance_origin)
        b.Commit()
    finally:b.Destroy()
    for k,v in data['integers'].items():uf.Param.SetIntValue(op.Tag,int(k),v)
    for k,v in data['doubles'].items():uf.Param.SetDoubleValue(op.Tag,int(k),v)
    if kind in (101,103):
        gt=nx.UF.Cam.GeomType.BLANK if kind==101 else nx.UF.Cam.GeomType.PART
        _need(uf.Cambnd.AskBoundaries(op.Tag,gt)[0]==0,'TEMPLATE_BOUNDARY')
        import xc_shape_curved_exterior as curved
        lines=curved.create(part,curved.ordered(data,kind),nx)
        member=dict(has_stock=0,stock=0.,has_tolerances=0,tolerances=[.01,.01],has_feedrate=0,feedrate_unit=1,
            feedrate_value=33.,has_blank_distance=0,blank_distance=0.,has_tool_position=0,tool_position=2)
        recipe=dict(geometry_type=1 if kind==101 else 0,curve_tags=[int(c.Tag) for c in lines],
            boundary_data=dict(boundary_type=0,plane_type=1,origin=[0.,0.,0.],
                matrix=[1.,0.,0.,0.,1.,0.,0.,0.,1.],material_side=1,
                ignore_holes=0,ignore_islands=0,ignore_chamfers=0,app_data=None),
            member_app_data=[copy.deepcopy(member) for c in lines])
        frame._append_group_boundary(op,recipe,nx,uf,nx.Session.GetSession())
        data['native_boundary']=recipe
        if kind==103:
            point=[0.,0.,data['rectangle']['bounds'][2]]
            xf=uf.So.CreateXformDoubles(part.Tag,nx.UF.So.UpdateOption.DONT_UPDATE,point,[1.,0.,0.],[0.,1.,0.],1.)
            uf.Param.SetTagValue(op.Tag,3007,xf)
    data['committed_readback']=read_automatic(op,spec,setup,nx,uf)
    return op


def read_boundary_members(op,data,kind,nx,uf):
    """Check every persisted boundary member against the admitted native perimeter."""
    gt=nx.UF.Cam.GeomType.BLANK if kind==101 else nx.UF.Cam.GeomType.PART
    count,boundaries=uf.Cambnd.AskBoundaries(op.Tag,gt)
    _need(count==len(boundaries)==1,'AUTOMATIC_BOUNDARY_READBACK')
    n,items=uf.Cambnd.AskBoundaryItems(boundaries[0])
    import xc_shape_curved_exterior as curved
    rows=curved.ordered(data,kind)
    _need(n==len(items)==len(rows),'AUTOMATIC_BOUNDARY_MEMBER_COUNT')
    actual=[]
    for item,row in zip(items,rows):
        curve=nx.TaggedObjectManager.GetTaggedObject(uf.Cambnd.AskItemEntity(item))
        actual.append(curved.read(curve,row,uf))
    native=uf.Cambnd.AskBoundaryData(boundaries[0])
    _need(int(str(native.MaterialSide))==1 and int(str(native.PlaneType))==1 and
          not native.IgnoreHoles and not native.IgnoreIslands and not native.IgnoreChamfers,'AUTOMATIC_BOUNDARY_POLICY')
    return dict(member_count=n,members=actual,material_side=int(str(native.MaterialSide)),plane_type=int(str(native.PlaneType)))


def read_automatic(op,spec,setup,nx,uf):
    """Same committed fields checked both before and after path generation."""
    data=spec['shape_template'];kind=data['process_type']
    actual={k:uf.Param.AskDoubleValue(op.Tag,int(k)) for k in data['doubles']}
    _need(actual==data['doubles'],'AUTOMATIC_PARAMETER_READBACK')
    ints={k:uf.Param.AskIntValue(op.Tag,int(k)) for k in data['integers']}
    _need(ints==data['integers'],'AUTOMATIC_INTEGER_READBACK')
    factory={101:'CreateFaceMillingBuilder',602:'CreateZlevelMillingBuilder',103:'CreatePlanarMillingBuilder'}[kind]
    b=getattr(setup.CAMOperationCollection,factory)(op)
    try:
        feeds=dict(spindle=float(b.FeedsBuilder.SpindleRpmBuilder.Value),feed=float(b.FeedsBuilder.FeedCutBuilder.Value))
        nc=b.NonCuttingBuilder
        _need(nc.ClearanceBuilder.ClearanceType==nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane,'CLEARANCE_MODE')
        origin=nc.ClearanceBuilder.PlaneXform.Origin
        _need(_close([origin.X,origin.Y,origin.Z],data['clearance_origin']),'CLEARANCE_ORIGIN')
        _need(nc.InitialType==nx.CAM.NcmPlanarBuilder.InitialTypes.Clearance and
              nc.FinalType==nx.CAM.NcmPlanarBuilder.FinalTypes.Clearance,'INITIAL_FINAL_CLEARANCE')
    finally:b.Destroy()
    _need(feeds==dict(spindle=data['spindle'],feed=data['feed']),'AUTOMATIC_FEED_READBACK')
    out=dict(doubles=actual,integers=ints,feeds=feeds)
    if kind in (101,103):
        gt=nx.UF.Cam.GeomType.BLANK if kind==101 else nx.UF.Cam.GeomType.PART
        out['boundary_count']=uf.Cambnd.AskBoundaries(op.Tag,gt)[0]
        _need(out['boundary_count']==1,'AUTOMATIC_BOUNDARY_READBACK')
        out['boundary_members']=read_boundary_members(op,data,kind,nx,uf)
        out['stepover_mode']=uf.Param.AskIntValue(op.Tag,270)
        _need(out['stepover_mode'] in (3,4),'AUTOMATIC_PERCENT_STEP_MODE')
        if kind==103:
            out['floor_origin']=list(uf.So.AskPointOfXform(uf.Param.AskTagValue(op.Tag,3007)))
            _need(out['floor_origin']==[0.,0.,data['rectangle']['bounds'][2]],'AUTOMATIC_FLOOR_READBACK')
    return out
