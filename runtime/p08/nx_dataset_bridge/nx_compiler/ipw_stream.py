"""Bounded-memory, bounded-output native IPW export and persistence fingerprint.

No decimation. The hash covers every ordered IEEE754 triangle coordinate, so
equal aggregate volume cannot conceal changed persisted mesh coordinates.
"""
from contextlib import nullcontext
import hashlib
import json
import math
from pathlib import Path
import struct


def scan(facets, max_triangles, max_bytes, output=None, max_vertices=256):
    for value in (max_triangles,max_bytes,max_vertices):
        if type(value) is not int or value<=0:raise ValueError('invalid_IPW_stream_budget')
    target=Path(output) if output is not None else None
    partial=target.with_suffix(target.suffix+'.partial') if target else None
    if target and target.exists():raise ValueError('IPW_output_already_exists')
    count=0; size=0; volume=0.; compensation=0.; fingerprint=hashlib.sha256()
    with (partial.open('x',encoding='utf-8',newline='\n',buffering=65536) if partial else nullcontext(None)) as stream:
        def emit(text):
            nonlocal size
            encoded=text.encode('utf-8');size+=len(encoded)
            if size>max_bytes:raise ValueError('IPW_stream_byte_budget_exceeded')
            if stream:stream.write(text)
        emit('{"units":"mm","source":"NX_native_toolpath_IPW","triangles":[')
        for vertices in facets:
            if not 3<=len(vertices)<=max_vertices:raise ValueError('invalid_IPW_stream_facet_size')
            if any(len(p)!=3 or any(type(v) not in (int,float) or not math.isfinite(v) for v in p) for p in vertices):
                raise ValueError('invalid_IPW_stream_coordinates')
            for i in range(1,len(vertices)-1):
                if count>=max_triangles:raise ValueError('IPW_stream_triangle_budget_exceeded')
                a,b,c=[list(map(float,p)) for p in (vertices[0],vertices[i],vertices[i+1])]
                emit((',' if count else '')+json.dumps([a,b,c],separators=(',',':'),allow_nan=False))
                fingerprint.update(struct.pack('!9d',*(a+b+c)))
                value=(a[0]*(b[1]*c[2]-b[2]*c[1])+a[1]*(b[2]*c[0]-b[0]*c[2])+a[2]*(b[0]*c[1]-b[1]*c[0]))/6.
                corrected=value-compensation;updated=volume+corrected
                compensation=(updated-volume)-corrected;volume=updated;count+=1
        if count==0:raise ValueError('native_IPW_stream_empty')
        emit(']}\n')
    if target:partial.rename(target)
    return dict(triangles=count,volume_mm3=abs(volume),triangle_sha256=fingerprint.hexdigest().upper(),
                serialized_bytes=size,hash_scope='ordered_native_triangle_coordinates_IEEE754_not_quality_acceptance')


def native(obj, profile, output=None, *, use_c_api=False):
    import NXOpen.UF
    session=NXOpen.UF.UFSession.GetUFSession()
    if use_c_api and session.Obj.AskTypeAndSubtype(obj.Tag)[0] != 139:
        raise ValueError('IPW_C_API_requires_native_faceted_model')
    uf=session.Facet
    budget=profile['resource_budget']
    if use_c_api:
        return scan(_c_api_facets(int(obj.Tag),budget['maximum_vertices_per_facet']),
                    profile['ipw']['max_polygons'],budget['maximum_accounted_bytes'],output,
                    budget['maximum_vertices_per_facet'])
    def facets():
        facet=uf.CycleFacets(obj.Tag,-1)
        while facet!=-1:
            count,vertices=uf.AskVerticesOfFacet(obj.Tag,facet)
            if not 3<=count<=budget['maximum_vertices_per_facet']:raise ValueError('IPW_native_facet_vertex_budget')
            if vertices and isinstance(vertices[0],(float,int)):
                vertices=[vertices[i:i+3] for i in range(0,count*3,3)]
            if len(vertices)!=count:raise ValueError('incomplete_IPW_stream_facet_vertices')
            yield vertices
            facet=uf.CycleFacets(obj.Tag,facet)
    return scan(facets(),profile['ipw']['max_polygons'],budget['maximum_accounted_bytes'],output,
                budget['maximum_vertices_per_facet'])


def _c_api_facets(tag, max_vertices):
    """Same UF139 getters as NXOpen.UF, in the already initialized NX process.

    Opt-in for large validation meshes. NX2412 uf_defs.h defines tag_t as
    unsigned int; uf_facet.h owns the signatures and caller-sized vertex buffer.
    Every UF return code and vertex count is checked before consuming memory.
    This does not generate, simplify or modify any geometry.
    """
    import ctypes
    if type(tag) is not int or not 0 < tag < 2**32:
        raise ValueError('invalid_IPW_C_API_tag')
    if type(max_vertices) is not int or not 3 <= max_vertices <= 4096:
        raise ValueError('invalid_IPW_C_API_vertex_budget')
    lib=ctypes.CDLL('libufun.dll')
    intp=ctypes.POINTER(ctypes.c_int)
    cycle=lib.UF_FACET_cycle_facets
    cycle.argtypes=[ctypes.c_uint,intp];cycle.restype=ctypes.c_int
    maximum=lib.UF_FACET_ask_max_facet_verts
    maximum.argtypes=[ctypes.c_uint,intp];maximum.restype=ctypes.c_int
    ask=lib.UF_FACET_ask_vertices_of_facet
    ask.argtypes=[ctypes.c_uint,ctypes.c_int,intp,ctypes.POINTER(ctypes.c_double)]
    ask.restype=ctypes.c_int
    def check(code):
        if code:raise ValueError('IPW_UF_C_API_error_'+str(code))
    capacity=ctypes.c_int()
    check(maximum(tag,ctypes.byref(capacity)))
    if not 3 <= capacity.value <= max_vertices:
        raise ValueError('IPW_native_facet_vertex_budget')
    buffer=(ctypes.c_double*(capacity.value*3))()
    count=ctypes.c_int();facet=ctypes.c_int(-1)
    while True:
        check(cycle(tag,ctypes.byref(facet)))
        if facet.value==-1:return
        check(ask(tag,facet.value,ctypes.byref(count),buffer))
        if not 3 <= count.value <= capacity.value:
            raise ValueError('invalid_IPW_C_API_returned_vertex_count')
        yield [list(buffer[i*3:i*3+3]) for i in range(count.value)]
