"""Read-only NX observations made before a private coupon's temporary QC operation is undone.

Only the caller's existing native replay runs. The in-memory observations cannot be
loaded from disk, shared across work parts or reused to certify a physical fixture.
The report uses the existing xc.fixture_replay.v1 extension. The private
journal may also retain a detached copy of the original QC observations.
"""
import hashlib
import json
import math
from pathlib import Path
import re

import WorkbenchFixtureBinding as binding
import WorkbenchGouge as gouge
import WorkbenchInterference as model
import WorkbenchStations as stations
from WorkbenchFixtureBinding import require


_VIEWS=('ProgramOrder','MachineMethod','MachineTool','Geometry')
_STOCK=('PartStock','FloorStock','WallStock','CheckStock')
_FIXED='XC_VIRTUAL_TEST_PLATE'
_TEMP='XC_TEMP_DIRECTION_CHECK'


def _tag(obj):
    tag=obj.Tag
    require(type(tag) is int and tag>0,'INVALID_NATIVE_TAG')
    return tag


def _numeric(values,count,reason):
    result=tuple(values)
    require(len(result)==count and all(type(v) in (int,float) and math.isfinite(v) for v in result),reason)
    return result


def _native_body(part,body,nx):
    require(isinstance(body,nx.Body) and body.IsSolidBody is True,'NON_SOLID_SELECTION')
    require(getattr(body,'IsOccurrence',None) is False and _tag(body.OwningPart)==_tag(part),
            'ASSEMBLY_PLACEMENT_UNVERIFIED')
    return _tag(body)


def _part_space(part,nx):
    require(part.PartUnits==nx.BasePart.Units.Millimeters,'UNSUPPORTED_UNITS')
    assembly=getattr(part,'ComponentAssembly',None)
    require(hasattr(assembly,'RootComponent'),'ASSEMBLY_CONTEXT_UNKNOWN')
    root=assembly.RootComponent
    children=() if root is None else root.GetChildren()
    require(isinstance(children,(list,tuple)) and not children,'ASSEMBLY_PLACEMENT_UNVERIFIED')


def _vertex(p):
    return _numeric((p.X,p.Y,p.Z),3,'INVALID_GUARD_VERTEX')


def capture_guard(part,nx,body):
    """For a closed flat-faced solid every linear coordinate has extrema at vertices.

    Keep the larger native ABS box only after checking containment of every
    endpoint. A trimmed curved surface or edge is not bounded by its vertices.
    Do not infer that a six-faced solid, a name, or a box is a real clamp.
    """
    _part_space(part,nx)
    tag=_native_body(part,body,nx)
    faces=list(body.GetFaces())
    edges=list(body.GetEdges())
    face_ids={_tag(f) for f in faces}
    edge_ids={_tag(e) for e in edges}
    require(all(f.SolidFaceType==nx.Face.FaceType.Planar for f in faces)
            and all(e.SolidEdgeType==nx.Edge.EdgeType.Linear for e in edges),'CURVED_GUARD_UNVERIFIED')
    require(len(face_ids)==len(faces)>=4 and len(edge_ids)==len(edges)>=6,'INCOMPLETE_GUARD_TOPOLOGY')
    incidence={i:set() for i in edge_ids}
    for f in faces:
        used=[_tag(e) for e in f.GetEdges()]
        require(len(used)==len(set(used))>=3 and set(used)<=edge_ids,'INCOMPLETE_GUARD_TOPOLOGY')
        for i in used:
            incidence[i].add(_tag(f))
    vertices={}
    for e in edges:
        adjacent=[_tag(f) for f in e.GetFaces()]
        require(len(adjacent)==len(set(adjacent))==2 and set(adjacent)==incidence[_tag(e)],
                'OPEN_GUARD_TOPOLOGY')
        p,q=map(_vertex,e.GetVertices())
        require(p!=q,'INVALID_GUARD_VERTEX')
        vertices[_tag(e)]=tuple(sorted((p,q)))
    points=set(p for edge in vertices.values() for p in edge)
    require(len(points)>=4,'INCOMPLETE_GUARD_TOPOLOGY')
    box=_numeric(nx.UF.UFSession.GetUFSession().ModlGeneral.AskBoundingBox(tag),6,'INVALID_GUARD_BOX')
    require(all(box[i]<box[i+3] and all(box[i]<=p[i]<=box[i+3] for p in points) for i in range(3)),
            'GUARD_BOX_MISSES_VERTEX')
    kind=body.Name
    if kind in (_FIXED,_TEMP):
        require(body.IsBlanked is True and [f.FeatureType for f in body.GetFeatures()]==['BLOCK']
                and len(faces)==6 and len(edges)==12 and len(points)==8,'VIRTUAL_BLOCK_CHANGED')
    # Session-only comparison also detects a changed body inside an unchanged AABB.
    shape=model._digest([[i,vertices[i],sorted(incidence[i])] for i in sorted(vertices)])
    return dict(tag=tag,name=kind,bounds_mm=box,shape=shape)


def _frame(setup,geometry,nx,raw):
    """Read the nearest CAM orientation node, never the display WCS.

    In the supported signed-permutation case MSYS stores the first two rows
    of the local-to-ABS matrix. NX orientation gives its three axis vectors.
    Require the exact emitted origin and every matrix entry. Never round an
    oblique frame to a cardinal axis or apply the transform to ABS boxes.
    """
    import WorkbenchDatum as datum
    group=geometry
    path=[]
    while group is not None:
        tag=_tag(group)
        require(tag not in path,'CYCLIC_GEOMETRY_PARENTS')
        path.append(tag)
        if type(group).__name__=='OrientGeometry':
            break
        group=group.GetParent()
    require(group is not None,'MISSING_NATIVE_MCS')
    live=datum.describe(setup,group,nx)
    origin=_numeric(live['origin'],3,'INVALID_MCS_ORIGIN')
    basis=_numeric(live['basis'],9,'INVALID_MCS_AXES')
    lines=[line[5:] for line in raw.decode('gb18030').splitlines() if line.startswith('MSYS/')]
    require(len(lines)==1,'AMBIGUOUS_SOURCE_MSYS')
    matrix=model._coordinates(lines[0].split(','))
    u,v=matrix[3:6],matrix[6:]
    require(len(matrix)==9 and sorted(map(abs,u))==sorted(map(abs,v))==[0,0,1]
            and not any(x*y for x,y in zip(u,v)),'UNSUPPORTED_FRAME')
    w=[u[i-2]*v[i-1]-u[i-1]*v[i-2] for i in range(3)]
    axes=[d for col in zip(u,v,w) for d in col]
    require(matrix[:3]==list(map(model._mm,origin)) and axes==list(map(model._mm,basis)),
            'MCS_MSYS_MISMATCH')
    return (tuple(path),origin,basis,live['offset'],live['main'])


def _parents(op,nx):
    view=nx.CAM.CAMSetup.View
    return tuple(op.GetParent(getattr(view,k)) for k in _VIEWS)


def _identity(parents):
    return tuple((p.Name,_tag(p)) for p in parents)


def _original(part,nx,op,raw):
    require(_tag(op.OwningPart)==_tag(part) and op.AskPathExists(),'ORIGINAL_OPERATION_CHANGED')
    parents=_parents(op,nx)
    return dict(name=op.Name,tag=_tag(op),parents=_identity(parents),
                program_id=stations.attribute(parents[0],stations.ID),
                support=stations.attribute(parents[0],stations.SUPPORT),
                frame=_frame(part.CAMSetup,parents[3],nx,raw))


def _selection(geometry):
    """Keep each committed member. A set of Tags alone would hide duplicate selections."""
    members=[]
    for group in geometry.GeometryList.GetContents():
        if not group:
            continue
        require(group.CustomStock is False and group.CustomPartOffset is False,'CUSTOM_GEOMETRY_OFFSETS')
        members.extend(group.GetItems())
    tags=[_tag(obj) for obj in members]
    require(tags and len(set(tags))==len(tags),'AMBIGUOUS_CHECK_SELECTION')
    return sorted(members,key=_tag)


def _read_check(part,nx,body,check):
    """Read the actual imported QC builder. Do not substitute source selections."""
    builder=part.CAMSetup.CAMOperationCollection.CreateBuilder(check)
    try:
        work=_selection(builder.PartGeometry)
        guards=_selection(builder.CheckGeometry)
        require([_native_body(part,x,nx) for x in work]==[_tag(body)],'CHECK_WORKPIECE_CHANGED')
        require(all(_native_body(part,g,nx)!=_tag(body) for g in guards),'CHECK_BODY_ALIAS')
        stock={key:getattr(builder.CutParameters,key).Value for key in _STOCK}
        require(all(type(x) in (int,float) and x==0 for x in stock.values()),'NONZERO_CHECK_ALLOWANCE')
        return guards,stock
    finally:
        builder.Destroy()


def _error(exc,default):
    return str(exc) if isinstance(exc,ValueError) and re.fullmatch('[A-Z_]+',str(exc)) else default


class Capture:
    """One newly generated private coupon. Start just before replay_current creates current_full."""
    def __init__(self,part,nx,body,ops,folder,*,private_copy):
        self.part,self.nx,self.body=part,nx,body
        self.ops=tuple(ops)
        self.folder=Path(folder).resolve(strict=True)
        self.copy=Path(private_copy).resolve(strict=True)
        self._rows={}
        self._closed=False
        self._sealed=False
        self._report_digest=None
        self._token=None

    def _context(self):
        session=self.nx.Session.GetSession()
        require(session.IsBatch and _tag(session.Parts.Work)==_tag(self.part)==_tag(session.Parts.Display)
                and self.copy.is_file() and self.copy.name=='P4_TEST.prt'
                and self.copy.parent in (self.folder,*self.folder.parents)
                and Path(self.part.FullPath).resolve(strict=True)==self.copy,'PRIVATE_COUPON_REQUIRED')

    def _assembly(self):
        _part_space(self.part,self.nx)
        _native_body(self.part,self.body,self.nx)

    def __enter__(self):
        from WorkbenchCurrent import source_entries
        require(not self._closed and self._token is None and gouge._fixture_capture.get() is None,
                'CAPTURE_ALREADY_USED')
        self._context()
        require(not (self.folder/'current_full').exists() and not (self.folder/'current.json').exists(),
                'FRESH_REPLAY_REQUIRED')
        raw=(self.folder/'stages.json').read_bytes()
        self._stage_digest=hashlib.sha256(raw).hexdigest()
        self._stage=json.loads(raw)
        self._entries=source_entries(self._stage)
        self._order=tuple((op.Name,_tag(op)) for op in self.ops)
        self._by_name={op.Name:op for op in self.ops}
        require(self.ops and self._stage['production_release'] is False and len(self._by_name)==len(self.ops)
                and len({t for _,t in self._order})==len(self.ops)
                and self._stage['operations']==list(self._by_name),'CAPTURE_ORDER_CHANGED')
        self._bodies={_tag(b) for b in self.part.Bodies}
        require(_tag(self.body) in self._bodies,'MISSING_COUPON_BODY')
        self._token=gouge._fixture_capture.set(self)
        return self

    def __exit__(self,*exc):
        gouge._fixture_capture.reset(self._token)
        self._token=None
        self._closed=True
        self._rows.clear()

    def _capture(self,setup,op,check,observed):
        self._context()
        self._assembly()
        part,nx=self.part,self.nx
        require(_tag(setup)==_tag(part.CAMSetup) and _tag(check.OwningPart)==_tag(part)
                and check.Name==observed['name'] and _tag(check)==observed['tag']
                and check.AskPathExists() and _tag(check)!=_tag(op),'QC_NATIVE_IDENTITY_CHANGED')
        key=op.Name
        require(re.fullmatch('[A-Za-z0-9_.-]+',key) and key not in ('.','..'),'INVALID_SOURCE_NAME')
        path=self.folder/'current_full'/(key+'_source.cls')
        require(path.is_file() and not path.is_symlink(),'MISSING_EXPORT')
        raw=path.read_bytes()
        original=_original(part,nx,op,raw)
        qc=_identity(_parents(check,nx))
        require(qc[2:]==original['parents'][2:],'QC_TOOL_OR_GEOMETRY_CHANGED')
        parents=[a+b for a,b in zip(original['parents'],qc)]
        guards,allowances=_read_check(part,nx,self.body,check)
        selections=[_tag(g) for g in guards]
        bodies={_tag(b):b for b in part.Bodies}
        require(set(selections)<=bodies.keys() and _tag(self.body) in bodies,'MISSING_LIVE_GUARD_OR_PART')
        readings=[capture_guard(part,nx,g) for g in guards]
        virtual=(self._stage.get('fixture') or {}).get('model')=='virtual_test_plate'
        require(all((r['name'] in (_FIXED,_TEMP))==virtual for r in readings),'GUARD_ROLE_CONFLICT')
        for r in readings:
            if r['tag'] not in self._bodies:
                require(r['name']==_TEMP,'UNBOUND_TRANSIENT_GUARD')
        reference=binding.plate_reference(bodies,selections)
        if reference:
            require([t for t,b in bodies.items() if b.Name==_FIXED]==selections,'AMBIGUOUS_REFERENCE_PLATE')
        entry,=[e for e in self._entries if e['name']==key]
        require(entry['gouge']['tag']==original['tag'],'SOURCE_OPERATION_CHANGED')
        for axis in (entry.get('axis'),entry.get('setup_axis'),(entry.get('segment') or {}).get('axis')):
            if axis is not None:
                require(stations.direction(axis)==original['frame'][2][6:],'STAGE_MCS_AXIS_CHANGED')
        tool,=[t for t in self._stage['tools'] if t['source_id']==entry['tool'] and t['name']==qc[2][0]]
        native,_=binding.stage_parent(self._stage,entry,dict(parent_readback=parents,
            parents=[p[0] for p in parents],guard_tags=selections),tool,self._entries)
        require(gouge.live_stage_match(part,_parents(op,nx)[2],native),'STAGE_ASSEMBLY_NOT_BOUND')
        return dict(original=original,parents=parents,readings=readings,plate_reference=reference,
                    source=hashlib.sha256(raw).hexdigest(),assembly=model._digest(native),
                    allowances=allowances,qc=model._digest(observed))

    def observe(self,setup,check,nx,observed):
        """Called after the existing native check returns and before the caller undoes it."""
        key=None
        try:
            require(nx is self.nx and not self._sealed and gouge._fixture_capture.get() is self,
                    'CAPTURE_CONTEXT_CHANGED')
            if not check.Name.startswith('QC_'):
                return
            key=check.Name[3:]
            require(key in self._by_name and key not in self._rows,'AMBIGUOUS_QC_CAPTURE')
            self._rows[key]=self._capture(setup,self._by_name[key],check,observed)
        except Exception as exc:
            # Never relabel the original native verdict or retry a native check.
            if key in self._by_name:
                self._rows[key]=_error(exc,'QC_CAPTURE_UNAVAILABLE')

    def seal(self,folder,nx,ops,digest):
        self._context()
        require(not self._sealed and gouge._fixture_capture.get() is self and nx is self.nx
                and folder.resolve(strict=True)==self.folder and digest==self._stage_digest
                and tuple((op.Name,_tag(op)) for op in ops)==self._order
                and all(_tag(op.OwningPart)==_tag(self.part) for op in ops),'STALE_PRIVATE_CAPTURE')
        self._sealed=True

    def assess(self,op,bound,requirement):
        """Bind the just-observed transient geometry to the independent after export."""
        require(self._sealed and gouge._fixture_capture.get() is self,'STALE_PRIVATE_CAPTURE')
        self._assembly()
        key=op.Name
        record=self._rows.get(key,'QC_CAPTURE_MISSING')
        if isinstance(record,str):
            raise ValueError(record)
        replay=bound['replay']
        part,nx=self.part,self.nx
        require(record['original']==_original(part,nx,op,bound['clsf_bytes']),'SOURCE_CONTEXT_CHANGED')
        require(replay['source_sha256']==record['source'] and type(replay['import_code']) is int
                and replay['import_code']==0
                and model._digest(replay['gouge'])==record['qc']
                and model._digest(replay['parent_readback'])==model._digest(record['parents'])
                and replay['parents']==[p[0] for p in record['parents']]
                and model._digest(replay['allowances'])==model._digest(record['allowances'])
                and replay['part_tags']==[_tag(self.body)]
                and replay['guard_tags']==[g['tag'] for g in record['readings']],'QC_RECEIPT_CHANGED')
        tool=bound['tool']
        require(record['assembly']==model._digest(tool) and gouge.live_stage_match(part,_parents(op,nx)[2],tool),
                'STAGE_ASSEMBLY_NOT_BOUND')
        bodies={_tag(b):b for b in part.Bodies}
        require(bodies.keys()==self._bodies,'BODY_INVENTORY_CHANGED')
        for g in record['readings']:
            if g['tag'] in bodies:
                require(g==capture_guard(part,nx,bodies[g['tag']]),'GUARD_CHANGED_AFTER_REPLAY')
            else:
                # Only the virtual per-cycle direction check may have disappeared
                # with the QC undo mark. A deleted persistent body is never reused.
                cycle=replay.get('cycle') or {}
                segment=bound.get('segment') or {}
                require(g['name']==_TEMP and not bound['entry'].get('guard_tag')
                        and tuple(cycle['axis'])==tuple(segment['axis'])==record['original']['frame'][2][6:],
                        'UNBOUND_TRANSIENT_GUARD')
        evidence=dict(bound,**requirement,live_stage_readback=True,plate_reference=record['plate_reference'],
                      guard_bounds={g['tag']:list(g['bounds_mm']) for g in record['readings']})
        return model.assess(key,evidence,tool_name=tool['name'],tool_tag=tool['tag'],
                            geometry_tag=bound['parent_binding']['geometry_tag'])

    def record(self,report):
        require(self._sealed and self._report_digest is None,'DUPLICATE_CAPTURE_REPORT')
        self._report_digest=model._digest(report)


def diagnostic_replay(replay_current,part,nx,body,ops,result,folder,old_bodies,*,private_copy,
                      connection_output=None,observations=None):
    """One opt-in call from the private diagnostic journal, with or without the R5 save hook.

    Returns the original summary and a separate v1 extension. Never modify the
    signed native proof or append an extension to an existing checks.json.
    """
    with Capture(part,nx,body,ops,folder,private_copy=private_copy) as capture:
        summary=replay_current(part,nx,body,ops,result,folder,old_bodies)
        raw=(capture.folder/'current_full'/'checks.json').read_bytes()
        require(hashlib.sha256(raw).hexdigest()==summary['sha256'],'QC_FILE_CHANGED')
        proof=json.loads(raw)
        if 'fixture_replay' in proof:
            report=proof['fixture_replay']
        else:
            report=gouge.fixture_replay(folder,proof,nx=nx,ops=ops)
        require(capture._report_digest==model._digest(report)
                and hashlib.sha256((capture.folder/'stages.json').read_bytes()).hexdigest()==capture._stage_digest,
                'UNBOUND_CAPTURE_REPORT')
        binding.check_extension(report,proof,capture._stage_digest)
        if observations is not None:
            # Preserve raw transient selections even where the toolpath was
            # unsupported. No live NX object or mutable capture state escapes.
            from copy import deepcopy
            observations(deepcopy({key:capture._rows.get(key,'QC_CAPTURE_MISSING')
                                   for key,_ in capture._order}))
        if connection_output is not None:
            import WorkbenchFixtureLinks
            WorkbenchFixtureLinks.collect(capture,proof,report,connection_output)
        return summary,report


def validate_diagnostic(folder,report_path,*,run,captured_sha256):
    """Offline only. Anchor a detached extension to the independently retained batch log."""
    folder=Path(folder)
    raw=Path(report_path).read_bytes()
    require(hashlib.sha256(raw).hexdigest()==captured_sha256,'DETACHED_CAPTURE_CHANGED')
    report=json.loads(raw)
    receipt=json.loads(Path(run).read_bytes())
    info=json.loads((folder/'current.json').read_bytes())
    stage=(folder/'stages.json').read_bytes()
    checks=(folder/'current_full'/'checks.json').read_bytes()
    require(receipt['complete'] is True and not receipt.get('error') and info['production_release'] is False
            and report['scope']=='CURRENT_SESSION' and receipt['operations']==info['operations']==report['expected']
            and receipt['replay']==info['replay'] and info['fixture']==json.loads(stage)['fixture']
            and info['stages_sha256']==report['stages_sha256']==hashlib.sha256(stage).hexdigest()
            and info['replay']['sha256']==hashlib.sha256(checks).hexdigest(),'DETACHED_RECEIPT_CHANGED')
    proof=json.loads(checks)
    gouge.validate_fixture_replay(report,folder=folder,proof=proof)
    for row in report['operations']:
        support=row['support']
        if 'direction' not in support:
            continue
        groups=[g for g in info.get('stations',[]) if row['name'] in g['operations']]
        require(len(groups)==1 and groups[0]['id']==row['source']['program_id']
                and tuple(support['direction'])==stations.direction(groups[0]['support'])
                and support['ordinal'] in (None,groups[0]['ordinal']),'SAVED_SUPPORT_CHANGED')
    return True
