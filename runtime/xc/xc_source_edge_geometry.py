"""Original 1B72F0/17B570/17C050 geometry queries, without CAM generation.

Uses the Parasolid already loaded by NX, never the vendor plugin. ABI fields
and enum values were read from NX2412's pskernel_net.dll with REA/PEReader.
This binds the candidate edge set, NOT SC_sort_wireframes_2 / SC_loop::ask_wireframes chain order,
the full feature recognizer, optional existing-chamfer faces or a CAM operation.
"""
import ctypes as C
import hashlib
import math
from pathlib import Path

VERSION='0.1.0-candidate-edge-set'
TOLERANCE_MM=.01
EXCLUDED_CONVEXITY={0x5C28:'smooth_ccv_c',0x5C2E:'concave_c'}
CONVEXITY_NAMES=dict(enumerate(('smooth_flat_c','smooth_cvx_c','smooth_ccv_c',
    'smooth_inf_c','smooth_var_c','knife_cvx_c','knife_ccv_c','convex_c','concave_c','variable_c'),0x5C26))
EVIDENCE=dict(source_descriptor='0x1B72F0',source_box='0x17B570',source_edge_gate='0x17C050',
    source_convexity='0x4FF650',source_chain='0x485410',
    metadata='research/phase23_strategy/nx_pk_descriptor_metadata.json',
    abi='research/phase23_strategy/nx_pk_descriptor_abi_rea.json',
    sdk_assembly_sha256='a76ae63406d54d2551764613ceef2bb5efcfb9c089e4750503a8b70ba24797ad')

Vec=C.c_double*3

class Axis2(C.Structure):
    _fields_=[('location',Vec),('axis',Vec),('ref_direction',Vec)]

class NaBox(C.Structure):
    _fields_=[('basis_set',Axis2),('box',C.c_double*6)]

class BoxOptions(C.Structure):
    _fields_=[('version',C.c_int),('have_axis2',C.c_ubyte),('axis2',Axis2)]

class ConvexityOptions(C.Structure):
    _fields_=[('version',C.c_int),('have_angular_tolerance',C.c_ubyte),('angular_tolerance',C.c_double)]

def _require(value,message):
    if not value:raise ValueError(message)

def _point(values):
    values=list(values)
    _require(len(values)==3 and all(type(v) in (int,float) and math.isfinite(v) for v in values),
        'Three finite coordinates required')
    return [float(v) for v in values]

def source_edge_predicate(convexity,vertices_local,upper_z):
    """Exact successful-query branch: reject two codes; both endpoints < .01."""
    _require(type(convexity) is int and convexity in CONVEXITY_NAMES,'Unknown PK convexity')
    _require(len(vertices_local)==2,'Two edge endpoints required')
    _require(type(upper_z) in (int,float) and math.isfinite(upper_z),'Invalid upper Z')
    points=[_point(v) for v in vertices_local]
    excluded=convexity in EXCLUDED_CONVEXITY
    deltas=[abs(v[2]-upper_z) for v in points]
    return dict(selected=not excluded and all(v<TOLERANCE_MM for v in deltas),
        convexity=convexity,convexity_name=CONVEXITY_NAMES[convexity],
        excluded_by_original_gate=excluded,endpoint_z_delta_mm=deltas,tolerance_mm=TOLERANCE_MM)

def _loaded_kernel():
    # No search/load of arbitrary DLLs: use the NX process's existing module.
    _require(C.sizeof(C.c_void_p)==8,'NX x64 required')
    _require(C.sizeof(Axis2)==72 and C.sizeof(NaBox)==120 and C.sizeof(BoxOptions)==80 and
        BoxOptions.axis2.offset==8 and C.sizeof(ConvexityOptions)==16 and
        ConvexityOptions.angular_tolerance.offset==8,'PK ABI layout mismatch')
    kernel=C.WinDLL('kernel32',use_last_error=True)
    kernel.GetModuleHandleW.argtypes=[C.c_wchar_p];kernel.GetModuleHandleW.restype=C.c_void_p
    kernel.GetModuleFileNameW.argtypes=[C.c_void_p,C.c_wchar_p,C.c_uint]
    kernel.GetModuleFileNameW.restype=C.c_uint
    handle=kernel.GetModuleHandleW('pskernel.dll')
    _require(handle,'NX has not loaded pskernel.dll')
    buffer=C.create_unicode_buffer(32768)
    count=kernel.GetModuleFileNameW(handle,buffer,len(buffer))
    _require(0<count<len(buffer),'Loaded PK module path unavailable')
    path=Path(buffer.value)
    import NXOpen
    root=Path(NXOpen.Session.GetSession().GetEnvironmentVariableValue('UGII_BASE_DIR'))
    _require(path.resolve()==(root/'NXBIN/pskernel.dll').resolve(),'PK module does not belong to active NX install')
    sdk=root/'NXBIN/managed/pskernel_net.dll'
    _require(hashlib.sha256(sdk.read_bytes()).hexdigest()==EVIDENCE['sdk_assembly_sha256'],
        'PK SDK metadata identity changed; recheck ABI before binding')
    api=C.CDLL(str(path),handle=handle)
    declarations={
        'PK_EDGE_ask_convexity':[C.c_int,C.POINTER(ConvexityOptions),C.POINTER(C.c_int)],
        'PK_TOPOL_find_nabox':[C.c_int,C.POINTER(C.c_int),C.POINTER(C.c_int),C.POINTER(BoxOptions),C.POINTER(NaBox)],
        'PK_MARK_create':[C.POINTER(C.c_int)],'PK_MARK_delete':[C.c_int]}
    for name,args in declarations.items():
        fn=getattr(api,name);fn.argtypes=args;fn.restype=C.c_int
    return api,str(path)

def _call(fn,*args):
    error=int(fn(*args))
    if error:raise RuntimeError('%s returned PK error %s'%(fn.__name__,error))

def _world_corner(box,index):
    # Original 17B570: normalize scaled ref and axis, cross(axis,ref),
    # then 17AC10 maps lower/upper local box limits to absolute coordinates.
    x=_point(box.basis_set.ref_direction);z=_point(box.basis_set.axis)
    def unit(v):
        n=math.sqrt(sum(t*t for t in v));_require(n>1e-12,'Invalid PK box basis')
        return [t/n for t in v]
    x,z=unit(x),unit(z)
    y=unit([z[1]*x[2]-z[2]*x[1],z[2]*x[0]-z[0]*x[2],z[0]*x[1]-z[1]*x[0]])
    p=_point(box.basis_set.location);v=_point(box.box[index:index+3])
    return [(p[i]+sum(v[j]*axis[i] for j,axis in enumerate((x,y,z))))*1000. for i in range(3)]

def capture_descriptor_edges(part,body,side_face_tags):
    """Fresh ABS+Z descriptor+108 candidates, current part only; never CAM/paths.

    Caller must supply actual descriptor side faces. This does not infer which
    faces the original recognizer would choose. Missing PK data is rejected,
    instead of interpreting the original wrapper's zero/error fallback as proof.
    """
    import NXOpen as nx
    import NXOpen.UF
    session=nx.Session.GetSession();uf=nx.UF.UFSession.GetUFSession()
    _require(session.Parts.Work==part and body.OwningPart==part and not body.IsOccurrence,'Current native owner required')
    _require(part.PartUnits==nx.BasePart.Units.Millimeters,'Source millimetre scope required')
    _require(isinstance(side_face_tags,list) and side_face_tags and all(type(t) is int and t>0 for t in side_face_tags)
        and len(set(side_face_tags))==len(side_face_tags),'Distinct side-face tags required')
    faces={int(f.Tag):f for f in body.GetFaces()}
    _require(all(t in faces for t in side_face_tags),'Side face outside current body')
    edges={int(e.Tag):e for t in side_face_tags for e in faces[t].GetEdges()}
    _require(0<len(edges)<=2000,'Unsupported descriptor edge count')
    api,path=_loaded_kernel()
    def ps(tag):
        value=int(uf.Ps.AskPsTagOfObject(tag))
        _require(0<value<2**31,'No valid current Parasolid tag')
        return value
    ids=[ps(faces[t].Tag) for t in sorted(side_face_tags)]
    options=BoxOptions(1,1,Axis2(Vec(0.,0.,0.),Vec(0.,0.,1.),Vec(1.,0.,0.)))
    box=NaBox()
    _call(api.PK_TOPOL_find_nabox,len(ids),(C.c_int*len(ids))(*ids),None,C.byref(options),C.byref(box))
    lower,upper=_world_corner(box,0),_world_corner(box,3)
    _require(all(math.isfinite(v) for v in lower+upper) and all(a<=b+1e-7 for a,b in zip(lower,upper)),
        'Invalid ABS-aligned PK bounding box')
    rows=[]
    for tag in sorted(edges):
        edge=edges[tag]
        _require(edge.OwningPart==part and edge.GetBody()==body and not edge.IsOccurrence,'Stale edge owner')
        vertices=[_point([p.X,p.Y,p.Z]) for p in edge.GetVertices()]
        mark=C.c_int();_call(api.PK_MARK_create,C.byref(mark))
        _require(mark.value>0,'Missing PK mark')
        value=C.c_int(0x5C26)
        try:
            opts=ConvexityOptions(1,1,math.radians(.5))
            _call(api.PK_EDGE_ask_convexity,ps(edge.Tag),C.byref(opts),C.byref(value))
        finally:
            _call(api.PK_MARK_delete,mark.value)
        rows.append(dict(source_edge_predicate(value.value,vertices,upper[2]),tag=tag,
            vertices_absolute_mm=vertices,face_tags=sorted(int(f.Tag) for f in edge.GetFaces())))
    return dict(schema='xc.source501.edge_candidates.v1',version=VERSION,
        part_tag=int(part.Tag),body_tag=int(body.Tag),side_face_tags=sorted(side_face_tags),
        frame=dict(origin=[0.,0.,0.],matrix=[1.,0.,0.,0.,1.,0.,0.,0.,1.]),
        bbox=dict(lower_world_mm=lower,upper_world_mm=upper,api='PK_TOPOL_find_nabox',
            raw_basis=dict(location=list(box.basis_set.location),axis=list(box.basis_set.axis),
                ref_direction=list(box.basis_set.ref_direction)),raw_limits=list(box.box)),
        edges=rows,candidate_edge_tags=[r['tag'] for r in rows if r['selected']],
        chain_order_verified=False,source_side_faces_equivalent=False,
        remaining=['Original descriptor side-face provenance','SC_sort_wireframes_2 / SC_loop::ask_wireframes ordered chain binding',
            'Existing chamfer face/depth overrides','Native CAM executor'],
        evidence=dict(EVIDENCE,loaded_pk_path=path),cam_created=False,simulation_called=False)
