"""NX 2412 journal. Export the checked derivative to a separate, review-only PRT."""
from pathlib import Path
import ctypes as C
import hashlib
import json
import struct
import math
import sys


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_mesh(folder):
    path = folder / 'IPW_REPAIRED.ply'
    audit = json.loads((folder / 'audit.json').read_bytes())
    if (audit['production_release'] is not False or audit['topology_edges'] != 0
            or audit['within_sample_limit'] is not True or digest(path) != audit['file_sha256']):
        raise ValueError('unverified repair')
    for key in ('comparison', 'fine'):
        row = audit[key]
        if (row['mesh_sha256'] != audit['file_sha256'] or row['points'] <= 0
                or row['missing'] or row['boundary'] or row['residual'] or row['irregular']):
            raise ValueError('incomplete mesh control')
    with path.open('rb') as stream:
        head = [stream.readline(300).rstrip() for _ in range(10)]
        nv = int(head[3].split()[-1])
        nf = int(head[7].split()[-1])
        if (not 3 <= nv <= 12000000 or not 4 <= nf <= 8000000 or
                head != [b'ply', b'format binary_little_endian 1.0', head[2], b'element vertex %d'%nv,
                         b'property double x', b'property double y', b'property double z',
                         b'element face %d'%nf, b'property list uchar int vertex_indices', b'end_header']):
            raise ValueError('unsupported mesh')
        points = stream.read(24 * nv)
        indices = stream.read(13 * nf)
        if len(points) != 24 * nv or len(indices) != 13 * nf or stream.read(1):
            raise ValueError('truncated or trailing mesh data')
    if not all(math.isfinite(x) for p in struct.iter_unpack('<ddd', points) for x in p):
        raise ValueError('nonfinite point')
    return points, indices, audit


def check(code):
    if code:
        raise ValueError('UF_FACET returned ' + str(code))


def add(lib, tag, points, indices):
    vertex = C.c_double * 9
    facet = C.c_int()
    adj = (C.c_int * 3)(-1, -1, -1)
    put = lib.UF_FACET_add_facet_to_model
    cap = len(points)//24
    computed = hashlib.sha256()
    for i, (n, a, b, c) in enumerate(struct.iter_unpack('<Biii', indices)):
        if n != 3 or min(a,b,c)<0 or max(a,b,c)>=cap or a==b or a==c or b==c:
            raise ValueError('bad triangle')
        xyz = points[24*a:24*a+24]+points[24*b:24*b+24]+points[24*c:24*c+24]
        computed.update(xyz)
        check(put(tag, 3, vertex.from_buffer_copy(xyz), None, adj, C.byref(facet)))
        if i % 500000 == 0:
            print('created', i, facet.value, flush=True)
    print('rebuild adjacency',flush=True)
    check(lib.UF_FACET_rebuild_adjacencies(tag))
    check(lib.UF_FACET_model_edits_done(tag))
    return computed.hexdigest()


def verify(lib, tag, count, expected):
    maximum = C.c_int()
    check(lib.UF_FACET_ask_max_facet_verts(tag, C.byref(maximum)))
    if not 3 <= maximum.value <= 256:
        raise ValueError('facet size outside supported range')
    fid, size, other, back = C.c_int(-1), C.c_int(), C.c_int(), C.c_int()
    buf = (C.c_double * (3*maximum.value))()
    cycle = lib.UF_FACET_cycle_facets
    vertices = lib.UF_FACET_ask_vertices_of_facet
    adjacent = lib.UF_FACET_ask_adjacent_facet
    computed = hashlib.sha256()
    n = bad = 0
    while True:
        check(cycle(tag, C.byref(fid)))
        if fid.value == -1:
            break
        check(vertices(tag, fid, C.byref(size), buf))
        if size.value != 3 or n>=count:
            raise ValueError('facet format or count changed')
        computed.update(C.string_at(buf, 72))
        for edge in range(3):
            check(adjacent(tag, fid, edge, C.byref(other), C.byref(back)))
            if other.value < 0 or other.value == fid.value or not 0 <= back.value <= 2:
                bad += 1
        n += 1
    print('reopened', n, 'open edges',bad,computed.hexdigest(),expected,flush=True)
    if n != count or bad or computed.hexdigest() != expected:
        raise ValueError('reopened topology or coordinates changed')


def main(folder):
    import NXOpen as nx
    import NXOpen.Facet
    s = nx.Session.GetSession()
    target = folder / 'XC_IPW_REPAIRED_REVIEW.prt'
    receipt = folder / 'roundtrip.txt'
    if not s.IsBatch or s.Parts.Work is not None or target.exists() or receipt.exists():
        raise ValueError('requires empty NX batch session and new output')
    points, indices, audit = read_mesh(folder)
    count = len(indices)//13
    lib = C.CDLL('libufun.dll')
    p = s.Parts.NewDisplay(str(target), nx.Part.Units.Millimeters)
    name = 'XC_REPAIRED_IPW_REVIEW_ONLY'
    try:
        tag = C.c_uint()
        check(lib.UF_FACET_create_model(C.c_uint(p.Tag), C.byref(tag)))
        expected = add(lib, tag, points, indices)
        del points, indices
        body, = [b for b in p.FacetedBodies if b.Tag == tag.value]
        body.SetName(name)
        p.ModelingViews.WorkView.Fit()
        p.SetUserAttribute('XC_REVIEW_ONLY', -1, 'REPAIRED FACET MODEL - NOT RAW IPW', nx.Update.Option.Now)
        saved=p.Save(nx.BasePart.SaveComponents.FalseValue,nx.BasePart.CloseAfterSave.FalseValue)
        try:
            if saved.NumberUnsavedParts:
                raise ValueError('unable to save facet part')
        finally:
            saved.Dispose()
    finally:
        p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    p, load = s.Parts.OpenBaseDisplay(str(target))
    load.Dispose()
    try:
        body, = list(p.FacetedBodies)
        if body.Name != name:
            raise ValueError('unexpected body')
        verify(lib, C.c_uint(body.Tag), count, expected)
    finally:
        p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
    with receipt.open('x',encoding='ascii') as out:
        print('NX 2412 repaired IPW review only. No production release.',file=out)
        print('triangles',count,'open edges',0,file=out)
        print('coordinates',expected,file=out)
        print('part', digest(target), file=out)
        print('ply',audit['file_sha256'],file=out)
        print('audit',digest(folder/'audit.json'),file=out)


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
