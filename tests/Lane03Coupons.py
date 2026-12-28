"""P2 geometry coupons and a read-only NX journal for the controller.

The Python/OCCT stage owns the independent construction and reference points.
The NX stage runs in a separate clean batch session and needs no OCCT imports.
Nothing here creates CAM operations, edits an existing part or checks a tool.
"""
from pathlib import Path
import hashlib
import json
import math
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ('src','runtime/xc','runtime/p08')]
EXAMPLES = ROOT / 'examples' / 'regions'
SOURCES = {
    'vault': '504958e5a9ba972d360b6a13d97f1cf65faf6ebb8ce7781ea91cfa1e54c98afa',
    'rail': '23c57db4cd5b4f28a80b49c36875a8720fc20b1ed501f425729b19d96ede5a59',
    'lock': '584602156b655db57c1e8bac46215279a98d2ba381c44f5b780559c2c57ebd39',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    require(0 < path.stat().st_size < 2*1024*1024, 'Unexpected coupon size')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_stamps():
    return {name:digest(ROOT/name) for name in (
        'tests/Lane03Coupons.py', 'src/WorkbenchFaceReview.py', 'runtime/xc/xc_multiview.py',
        'runtime/xc/complex_cam.py', 'runtime/xc/xc_setup_binding.py')}


def shape_map(solid, kind):
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.TopExp import TopExp
    result = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(solid, kind, result)
    return result


def step_solid(path):
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopoDS import TopoDS
    from OCP.BRepCheck import BRepCheck_Analyzer
    reader = STEPControl_Reader()
    require(reader.ReadFile(str(path)) == IFSelect_RetDone, 'STEP read failed')
    require(reader.TransferRoots() == 1, 'Expected one STEP root')
    solids = shape_map(reader.OneShape(), TopAbs_SOLID)
    require(solids.Extent() == 1, 'Expected one solid')
    body = TopoDS.Solid_s(solids.FindKey(1))
    require(BRepCheck_Analyzer(body).IsValid(), 'Invalid solid')
    return body


def occt_bounds(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    return list(box.Get())


def occt_snapshot(solid):
    """Local enumeration only. These integers are not NX tags or persistent face IDs."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopoDS import TopoDS
    edges = shape_map(solid, TopAbs_EDGE)
    mapping = shape_map(solid, TopAbs_FACE)
    faces = []
    for tag in range(1, mapping.Extent()+1):
        face = TopoDS.Face_s(mapping.FindKey(tag))
        local = shape_map(face, TopAbs_EDGE)
        edge_tags = sorted(edges.FindIndex(local.FindKey(j)) for j in range(1, local.Extent()+1))
        require(edge_tags and edge_tags[0] > 0, 'Unknown OCCT edge')
        surf = BRepAdaptor_Surface(face)
        sense = -1 if face.Orientation() == TopAbs_REVERSED else 1
        rec = dict(tag=tag, bounds=occt_bounds(face), edge_tags=edge_tags, sense=sense)
        if surf.GetType() == GeomAbs_Plane:
            normal = surf.Plane().Axis().Direction().Coord()
            rec.update(uf_type=22, normal=[sense*n for n in normal])
        elif surf.GetType() == GeomAbs_Cylinder:
            cyl = surf.Cylinder()
            rec.update(uf_type=16, direction=list(cyl.Axis().Direction().Coord()), radius=cyl.Radius())
        else:
            rec.update(uf_type=None)
        faces.append(rec)
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid, props)
    return dict(source='OCCT', units='mm', bounds=occt_bounds(solid),
                volume=props.Mass(), faces=faces)


# The dimensions in this file define test solids in millimetres. They are
# independent of tool selection and of the search results under test.
CASES = ('vault', 'rail', 'lock', 'single', 'single90', 'single180', 'single270',
         'roof', 'twin', 'broken', 'sealed', 'screen', 'screen90', 'screen180', 'screen270')


def rotate(v, turns):
    x, y, z = v
    for _ in range(turns):
        x, y = -y, x
    return [x, y, z]


def rotated_box(box, turns):
    a, b = rotate(box[:3], turns), rotate(box[3:], turns)
    return [f(x, y) for f in (min, max) for x, y in zip(a, b)]


def area(w, h, r):
    return w*h - (4-math.pi)*r*r


def reference(name):
    """Fixed construction oracle. Never derive an expected result from a detector."""
    require(name in CASES, 'Unknown case')
    turns = next((q for q in range(1, 4) if name.endswith(str(q*90))), 0)
    mode = name.rstrip('0123456789')
    holes = []
    material = []
    if mode == 'vault':
        # VALIDATION.md, VAULT. The side recess is separated from the top pocket.
        blank = [-60, -36, -7, 81, 26, 29]
        holes = [[-42, -2, 0, 60, 26, 18, 7]]
        volume = 141*62*36 - 2*math.pi*4**2*36 - area(67,34,7)*7 - area(102,18,7)*28
        material = [([0,5,17],2), ([0,5,20],1), ([0,5,23],2), ([-47,-21,10],2)]
    elif mode == 'rail':
        blank = [-33, -23, 0, 33, 23, 18]
        volume = (66*46*18 - 4*math.pi*2.1**2*18 - math.pi*3**2*66
                  - area(26,26,4)*8 - (10*29-(4-math.pi)*4**2/2)*6)
        material = [([-32,0,5],2), ([0,0,5],2), ([32,0,5],2),
                    ([-12,0,9],1), ([-12,0,11],2), ([14,20,14],2)]
    elif mode == 'lock':
        blank = [28, -43, -5, 168, 9, 29]
        volume = 140*52*34 - 2*math.pi*4**2*34 - 140*38*15 - area(64,26,6)*7
        material = [([29,0,10],2), ([167,0,10],2), ([90,-30,10],1), ([90,0,20],1)]
    else:
        blank = [0, 0, 0, 100, 50, 40]
        centers = [33.875,66.125] if mode=='twin' else [50]
        low = 21.75 if mode=='roof' else 11
        end = 49.75 if mode=='sealed' else 50
        holes = [[c-16,26,low,c+16,end,low+18,4] for c in centers]
        volume = 100*50*40 - len(holes)*area(32,18,4)*(end-26)
        if mode=='twin':material = [([49.8,38,20],2), ([50,38,20],1), ([50.2,38,20],2)]
        if mode=='roof':material = [([50,38,39.5],2), ([50,38,39.875],1), ([50,38,40.1],2)]
        if mode=='sealed':material = [([50,49.5,20],2), ([50,49.875,20],1)]
        if mode=='broken':
            # Cut a 4 mm window through the roof and the entire front rim.
            volume -= 4*24*11
            material = [([50,38,35],2), ([53,38,35],1)]
        if mode=='screen':
            # A 0.25 mm bridge lies entirely between two original unit samples.
            volume += 4*.25*18
            material = [([50,44,20],2), ([50,44.375,20],1), ([50,45,20],2),
                        ([42,44.375,20],2), ([58,44.375,20],2)]
    positive = mode not in ('broken','screen','sealed')
    paths = []
    for x,y,z,X,Y,Z,r in holes:
        for fraction in (.25,.5,.75):
            start = [x+(X-x)*fraction, y, (z+Z)/2]
            hidden = mode=='sealed' or (mode=='screen' and fraction==.5)
            paths.append([rotate(start,turns),hidden])
            for off,expected in ((-.1,1),(0,3),(.1,2)):
                material.append(([start[0], y+off, start[2]],expected))
    return dict(name=name, turns=turns, mode=mode, blank=rotated_box(blank,turns),
                volume=volume, cavities=holes, expected=holes if positive else [],
                axis=rotate([0,1,0],turns), paths=paths,
                material=[[rotate(pt,turns),state] for pt,state in material])


def synthetic(case):
    """OCCT solids with true fillets and Booleans. No fabricated face inventory."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt, gp_Dir, gp_Ax1, gp_Trsf
    require(case['mode'] not in SOURCES, 'Repository examples must be read from STEP')

    def box(x,y,z,X,Y,Z):
        return BRepPrimAPI_MakeBox(gp_Pnt(x,y,z), gp_Pnt(X,Y,Z)).Shape()

    result = box(0,0,0,100,50,40)
    for x,y,z,X,Y,Z,r in case['cavities']:
        cutter = box(x,y,z,X,Y if Y<50 else Y+1,Z)
        edges = shape_map(cutter, TopAbs_EDGE)
        tool = BRepFilletAPI_MakeFillet(cutter)
        for index in range(1,edges.Extent()+1):
            edge = TopoDS.Edge_s(edges.FindKey(index))
            b = occt_bounds(edge)
            if b[4]-b[1] > 1:
                tool.Add(r,edge)
        tool.Build()
        require(tool.IsDone(), 'Failed to make the coupon corner fillets')
        result = BRepAlgoAPI_Cut(result,tool.Shape()).Shape()
    if case['mode']=='broken':
        result = BRepAlgoAPI_Cut(result,box(48,26,25,52,51,41)).Shape()
    if case['mode']=='screen':
        result = BRepAlgoAPI_Fuse(result,box(48,44.25,10,52,44.5,30)).Shape()
    if case['turns']:
        transform = gp_Trsf()
        transform.SetRotation(gp_Ax1(gp_Pnt(0,0,0),gp_Dir(0,0,1)), case['turns']*math.pi/2)
        result = BRepBuilderAPI_Transform(result,transform,True).Shape()
    return result


def prepare_step(case, path):
    require(not path.exists(), 'Refusing to replace a STEP file')
    mode = case['mode']
    if mode in SOURCES:
        source = EXAMPLES/(mode.upper()+'.step')
        require(digest(source)==SOURCES[mode], 'Example content changed')
        with path.open('xb') as f:
            f.write(source.read_bytes())
    else:
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
        from OCP.IFSelect import IFSelect_RetDone
        writer = STEPControl_Writer()
        require(writer.Transfer(synthetic(case),STEPControl_AsIs)==IFSelect_RetDone, 'Transfer error')
        require(writer.Write(str(path))==IFSelect_RetDone, 'STEP write error')
    return digest(path)


def occt_contains(solid):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_OUT, TopAbs_ON
    from OCP.gp import gp_Pnt
    classifier = BRepClass3d_SolidClassifier(solid)
    states = {TopAbs_IN:1, TopAbs_OUT:2, TopAbs_ON:3}

    def contains(point):
        classifier.Perform(gp_Pnt(*point),1.e-7)
        return states.get(classifier.State())
    return contains


def expected_faces(pocket, turns):
    """The nine construction patches, independent of face order, tags and edges."""
    x,y,z,X,Y,Z,r = pocket
    planes = [
        ([x,y,z,X,y,Z], [0,1,0]), ([x+r,y,z,X-r,Y,z], [0,0,1]),
        ([x+r,y,Z,X-r,Y,Z], [0,0,-1]), ([x,y,z+r,x,Y,Z-r], [1,0,0]),
        ([X,y,z+r,X,Y,Z-r], [-1,0,0]),
    ]
    for bounds,normal in planes:
        yield rotated_box(bounds,turns), rotate(normal,turns)
    for u in (x,X-r):
        for v in (z,Z-r):
            yield rotated_box([u,y,v,u+r,Y,v+r],turns), None


def close(values, target):
    return len(values)==len(target) and all(
        type(a) in (int,float) and math.isfinite(a) and abs(a-b)<=1.e-5 for a,b in zip(values,target))


def verify_geometry(case, snapshot):
    """Check all upward seeds without telling the detector which back face to use."""
    from xc_multiview import enclosed_side_shape
    require(snapshot['units']=='mm' and close(snapshot['bounds'],case['blank']), 'Unexpected body bounds')
    require(math.isclose(snapshot['volume'],case['volume'],abs_tol=1.e-4,rel_tol=1.e-7), 'Volume mismatch')
    faces = {f['tag']:f for f in snapshot['faces']}
    require(len(faces)==len(snapshot['faces']) and faces and all(type(t) is int and t>0 for t in faces),
            'Incomplete or repeated faces')
    for f in faces.values():
        require(f['edge_tags'] and len(set(f['edge_tags']))==len(f['edge_tags'])
                and all(type(t) is int and t>0 for t in f['edge_tags']), 'Invalid edge list')
    found = []
    for t,face in faces.items():
        if face['uf_type']!=22 or not close(face['normal'],[0,0,1]):
            continue
        seed = dict(feature_id=str(t),face_tags=[t],dimensions=dict(seed_face_tags=[t]))
        result = enclosed_side_shape(seed,faces,snapshot['bounds'])
        if result:
            found.append(result)
    require(len(found)==len(case['expected']), 'Unexpected number of intact side recesses')
    owned = set()
    for cavity in case['expected']:
        expected = []
        for bounds,normal in expected_faces(cavity,case['turns']):
            ids = [t for t,f in faces.items() if close(f['bounds'],bounds) and
                   ((normal and f['uf_type']==22 and close(f['normal'],normal)) or
                    (not normal and f['uf_type']==16 and f.get('sense')==-1
                     and close([f['radius']],[cavity[6]]) and close(
                         list(map(abs,f['direction'])),list(map(abs,case['axis'])))))]
            require(len(ids)==1,'Missing or ambiguous construction patch')
            expected.append(ids[0])
        matches = [s for s in found if s['back']==expected[0]]
        require(len(matches)==1 and len(set(expected))==9 and not owned.intersection(expected),
                'Back or wall identity mismatch')
        owned.update(expected)
        actual = matches[0]
        require(actual['tags']==sorted(expected) and actual['feature']==str(expected[1])
                and close(actual['axis'],case['axis'])
                and close([actual['depth'],actual['height'],actual['radius']],
                          [cavity[4]-cavity[1],cavity[5]-cavity[2],cavity[6]]), 'Incorrect recess mapping')
    return found


def compare_inventory(reference_snapshot, actual):
    """Require a unique geometry match, never compare tags across kernels."""
    remaining = list(actual['faces'])
    for face in reference_snapshot['faces']:
        matches = [f for f in remaining if f['uf_type']==face['uf_type']
                   and close(f['bounds'],face['bounds'])]
        require(len(matches)==1, 'Split, missing or ambiguous surface in readback')
        other, = matches
        remaining.remove(other)
        if face['uf_type']==16:
            require(close([face['radius']],[other['radius']]) and
                    close(list(map(abs,face['direction'])),list(map(abs,other['direction']))),
                    'Cylinder radius or axis changed')
        elif face['uf_type']==22:
            require(close(face['normal'],other['normal']), 'Plane normal changed')
    require(not remaining, 'Unexpected extra surfaces')


def measure(case, snapshot, contains):
    """Record raw point states, including all queries made by the real sampler."""
    import WorkbenchFaceReview as review
    calls = []

    def query(pt):
        state = contains(pt)
        require(type(state) is int and state in (1,2,3), 'Missing point evidence')
        calls.append([list(pt),state])
        return state

    for pt,expected in case['material']:
        require(query(pt)==expected, 'Material witness mismatch at '+str(pt))
    index = next(i for i,x in enumerate(case['axis']) if x)
    sign = case['axis'][index]
    limit = snapshot['bounds'][index+(3 if sign>0 else 0)]
    sections = review._plane_sections(snapshot)[index]
    rays = []
    for pt,expected in case['paths']:
        result = review._ray(pt,sign,limit,query,index,sections=sections)
        require(result is expected, 'Directional sample mismatch at '+str(pt))
        rays.append(result)
    return dict(calls=calls,rays=rays)


def replay(case, snapshot, evidence):
    recorded = iter(evidence['calls'])

    def read(pt):
        rec = next(recorded,None)
        require(rec is not None and close(rec[0],pt),'Missing or displaced query')
        return rec[1]

    repeated = measure(case,snapshot,read)
    require(next(recorded,None) is None and repeated==evidence, 'Probe replay mismatch')


def read_json(path):
    require(0 < path.stat().st_size < 2*1024*1024, 'Unexpected receipt size')
    return json.loads(path.read_bytes())


def write_json(path, data):
    raw = json.dumps(data,ensure_ascii=False,allow_nan=False,sort_keys=True)
    with path.open('x',encoding='utf-8') as out:
        out.write(raw+'\n')


def prepare(folder, names):
    require(names and len(set(names))==len(names) and set(names)<=set(CASES), 'Invalid case selection')
    folder.mkdir(exist_ok=False)
    cases = []
    for name in names:
        case = reference(name)
        path = folder/(name+'.step')
        sha = prepare_step(case,path)
        solid = step_solid(path)
        snap = occt_snapshot(solid)
        matches = verify_geometry(case,snap)
        evidence = measure(case,snap,occt_contains(solid))
        replay(case,snap,evidence)
        oracle = folder/(name+'.occt.json')
        write_json(oracle,dict(snapshot=snap,evidence=evidence,found=matches))
        cases.append(dict(case=case,sha256=sha,reference_sha256=digest(oracle)))
    write_json(folder/'manifest.json',dict(code=code_stamps(),cases=cases))


def jobs(folder, requested=CASES):
    data = read_json(folder/'manifest.json')
    names = [row['case']['name'] for row in data['cases']]
    require(names and names==list(requested) and len(set(names))==len(names) and set(names)<=set(CASES),
            'Missing, unexpected or repeated case')
    require(data['code']==code_stamps(), 'Code changed after staging')
    for row in data['cases']:
        name = row['case']['name']
        case = reference(name)
        path = folder/(name+'.step')
        require(row['case']==case and digest(path)==row['sha256'], 'Stale construction or STEP')
        require(digest(path.with_suffix('.occt.json'))==row['reference_sha256'], 'Stale OCCT snapshot')
        if name in SOURCES:
            require(row['sha256']==SOURCES[name], 'Reference STEP changed')
        yield case,path,row['sha256']


def nx_snapshot(part,nx):
    """Called only by the controller in NX. Reuse the normal work-part analyzer."""
    import complex_cam
    from xc_setup_binding import exact_bounds
    answer = complex_cam.analyze(part)
    require(answer.get('ok') is True, str(answer.get('errors','NX analysis failed')))
    a = answer['analysis']
    body, = [b for b in part.Bodies if b.IsSolidBody]
    require(int(body.Tag)==a['body_tag'] and int(part.Tag)==a['part_tag'], 'Wrong work body')
    uf = nx.UF.UFSession.GetUFSession()
    faces = {int(f.Tag):f for f in body.GetFaces()}
    rows = []
    for f in a['faces']:
        row = {k:f[k] for k in ('tag','uf_type','normal','radius','direction','sense','edge_tags')}
        row['bounds'] = exact_bounds(faces[f['tag']],uf,face=True)
        rows.append(row)
    snap = dict(source='NX',units=a['units'],release=a['nx_release'],part_tag=a['part_tag'],
                body_tag=a['body_tag'],order=a['source_body_face_order'],faces=rows,
                bounds=exact_bounds(body,uf),volume=a['native_volume_mm3'])
    return snap,lambda pt:uf.Modeling.AskPointContainment([float(x) for x in pt],body.Tag)


def native(folder, requested=CASES):
    """run_journal only. Create and close our own temporary, unsaved work parts."""
    import NXOpen as nx
    import NXOpen.UF, NXOpen.Layer, NXOpen.Features, NXOpen.CAM
    session = nx.Session.GetSession()
    require(session.IsBatch and session.Parts.Work is None, 'Use a clean NX batch session')
    for case,path,sha in jobs(folder,requested):
        receipt = path.with_suffix('.nx.json')
        scratch = path.with_suffix('.prt')
        require(not scratch.exists() and not receipt.exists() and session.Parts.Work is None,
                'Fresh staging directory and empty work session required')
        part = session.Parts.NewDisplay(str(scratch),nx.Part.Units.Millimeters)
        try:
            importer = session.DexManager.CreateStep242Importer()
            try:
                importer.ImportTo = nx.Step242Importer.ImportToOption.WorkPart
                importer.SetMode(nx.BaseImporter.Mode.NativeFileSystem)
                importer.InputFile = str(path)
                importer.OutputFile = ''
                importer.ProcessHoldFlag = True
                importer.SewSurfaces = True
                importer.ObjectTypes.Solids = True
                importer.ObjectTypes.Surfaces = True
                importer.ObjectTypes.Curves = False
                importer.Commit()
            finally:
                importer.Destroy()
            snap,query = nx_snapshot(part,nx)
            result = dict(name=case['name'],sha256=sha,snapshot=snap,
                          manifest_sha256=digest(folder/'manifest.json'))
            try:
                result['found'] = verify_geometry(case,snap)
                result['evidence'] = measure(case,snap,query)
            except Exception as exc:
                result['error'] = str(exc)
                write_json(receipt,result)
                raise
            write_json(receipt,result)
        finally:
            part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)


def verify(folder, requested=CASES):
    """Check every listed NX receipt. OCCT-only output can never satisfy this step."""
    summary = []
    for case,path,sha in jobs(folder,requested):
        report = read_json(path.with_suffix('.nx.json'))
        require('error' not in report and report['name']==case['name'] and report['sha256']==sha,
                'Incomplete or mismatched NX receipt')
        snap = report['snapshot']
        require(snap['source']=='NX' and re.search(r'(?<!\d)2412(?!\d)',snap['release']),
                'Expected NX 2412 readback')
        require(report['manifest_sha256']==digest(folder/'manifest.json'), 'Wrong batch')
        order = snap['order']
        require(order['api']=='UF_MODL_ask_body_faces'
                and all(type(snap[k]) is int and snap[k]>0 and snap[k]==order[k] for k in ('part_tag','body_tag'))
                and sorted(order['face_tags'])==sorted(f['tag'] for f in snap['faces']), 'Wrong UF inventory')
        compare_inventory(read_json(path.with_suffix('.occt.json'))['snapshot'],snap)
        matches = verify_geometry(case,snap)
        require(json.loads(json.dumps(matches))==report['found'], 'Recognition replay mismatch')
        replay(case,snap,report['evidence'])
        summary.append((case['name'],len(matches),report['evidence']['rays']))
    print('NX geometry and sampled-point checks only',summary)


def check_ownership(matches, records, views, unassigned):
    """Match an intact control pocket to its actual plan owner and native view."""
    owners = []
    for match in matches:
        tags = set(match['tags'])
        rows = [r for r in records if not tags.isdisjoint(r['face_tags'])]
        require(len(rows)==1 and tags.isdisjoint(unassigned), 'Pocket split, shared or unassigned')
        row, = rows
        axis = next(('+' if s>0 else '-')+'XYZ'[i] for i,s in enumerate(match['axis']) if s)
        require(row['face_tags']==sorted(tags) and row['direction']==axis, 'Wrong pocket region or axis')
        observed = set()
        for key,role,faces,sources in views:
            if key==row['id'] and role in ('exact','fragment') and any(v==axis for v,_ in sources):
                observed.update(faces)
        # The lower wall may be the original +Z seed. Added walls and the
        # back must be evidenced by the actual lateral query in this plan.
        require(tags-{int(match['feature'])}<=observed<=tags, 'Missing lateral observation')
        owners.append(row['id'])
    require(owners and len(owners)==len(set(owners)), 'Missing or repeated pocket owner')
    return owners


def check_plan(folder,name,path):
    """Optional independent check of a controller-provided XCTOOL plan, in original ABS."""
    import WorkbenchFeatureMap as fmap
    from xc_multiview import missing_views
    case = reference(name)
    require(case['expected'] and path.name=='plan.json', 'Use a positive control plan')
    data = read_json(folder/'manifest.json')
    staged = [r['case']['name'] for r in data['cases']]
    require(name in {c['name'] for c,_,_ in jobs(folder,staged)}, 'Control not staged')
    plan = read_json(path)
    a = plan['analysis']
    require(not missing_views(plan['nx_feature_recognition']), 'Incomplete direction queries')
    order = a['source_body_face_order']
    require(a['body_tag']==order['body_tag'] and a['part_tag']==order['part_tag']
            and sorted(order['face_tags'])==sorted(f['tag'] for f in a['faces']), 'Stale UF face list')
    compare_inventory(read_json(folder/(name+'.occt.json'))['snapshot'],a)
    matches = verify_geometry(case,dict(a,volume=a['native_volume_mm3']))
    coverage = fmap.build(plan)
    original = plan['face_review']['coverage']
    views,_ = fmap.review_sources(plan,coverage)
    ids = check_ownership(matches,coverage['records'],views,coverage['unassigned'])
    require(ids==check_ownership(matches,original['records'],views,original['unassigned']),
            'Original and replayed feature ownership disagree')
    print('Plan geometry and lateral evidence only',name,digest(path),ids)


def main(args):
    require(len(args)>=2,'Use prepare, native, verify or plan and a staging directory')
    mode,folder = args[0],Path(args[1]).resolve()
    if mode=='prepare':
        prepare(folder,args[2:] or list(CASES))
    elif mode=='native':
        native(folder,args[2:] or CASES)
    elif mode=='verify':
        verify(folder,args[2:] or CASES)
    elif mode=='plan' and len(args)==4:
        check_plan(folder,args[2],Path(args[3]))
    else:
        raise ValueError('Invalid mode or arguments')


if __name__=='__main__':
    main(sys.argv[1:])
