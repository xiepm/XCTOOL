"""Refine the CAM mesh made in an empty batch copy for the V-slot pair and closed pocket walls.
The NX default parameters are restored before gouge checking. Keep the checked
mesh only when repeating the check after all paths have been generated.
Do not delete, replace or coarsen an existing customer preprocessing model.
"""
from contextlib import contextmanager

import hashlib,json,math,re
import WorkbenchPlanarFan as fan

def info(p):
    return {k:str(getattr(p,k))for k in dir(p)if not k.startswith('_') and not callable(getattr(p,k))}

_SOURCE='7879a0d9049da3efd1a699b0e517d930428320a9cf28f9bfefc9a1e7e18c38ce'

def wall(row,stage):
    return (row.get('kind')=='closed_pocket' and row.get('rule')=='XC-closed_pocket'
            and row.get('axis')==[0.,0.,1.] and stage['subtype']=='FINISH_WALLS'
            and stage.get('native_sha256')==_SOURCE and stage['template']=='ms_cam_frame'
            and [(a['stage']['template'],a['stage']['subtype'],a['stage'].get('native_sha256'))
                 for a in row.get('native',())]==[('ms_cam_frame',x,_SOURCE) for x in
                       ('CAVITY_ROUGH','REST_MILLING','FINISH_WALLS','PLANAR_FLOOR')])

def channel(row,stage):
    kinds={'t_slot':('PLANAR_MILL','CONTOUR_PROFILE','FINISH_WALLS'),
           'open_notch':('PLANAR_MILL','FINISH_WALLS','PLANAR_FLOOR')}
    kind=row.get('kind')
    if kind not in kinds or row.get('rule')!='XC-'+kind or row.get('axis')!=[0.,0.,1.]:return False
    if stage.get('template')!='ms_cam_frame' or stage.get('native_sha256')!=_SOURCE:return False
    allowed=kinds[kind][:1 if kind=='t_slot' else 2]
    return (stage.get('subtype')in allowed and
            [(a['stage']['template'],a['stage']['subtype'],a['stage'].get('native_sha256'))
              for a in row.get('native',())]==[('ms_cam_frame',x,_SOURCE)for x in kinds[kind]])

def channel_family(rows):
    tags={r.get('kind')for r in rows}
    return {'open_notch','t_slot','round_bottom_channel'}.issubset(tags)


def axial_set(rows):
    return {r.get('kind')for r in rows}=={'open_notch','open_slot_region','t_slot',
                'round_bottom_channel','partial_round_channel','boss_or_top_plane'}

def axial_match(row,stage):
    return channel(row,stage)or (row.get('kind')in ('open_notch','open_slot_region')and notch(row,stage))

def inclined_set(rows):
    kinds={row.get('kind')for row in rows}
    return (kinds=={'closed_pocket','radial_blind_bore','inclined_through_bore','inclined_blind_bore'}
            and all(0.<abs(r.get('axis',[0,0,0])[2])<1. for r in rows if r['kind'].startswith('inclined_')))

def inclined_match(row,stage):
    return (row.get('kind')=='closed_pocket' and len(row.get('native',()))==4
            and wall(row,row['native'][2]['stage'])
            and stage in [n['stage']for n in row['native'][2:]])

def split_set(rows):
    return {row.get('kind')for row in rows}=={'boss_or_top_plane','closed_pocket','stepped_through_bore',
        't_slot','open_slot_region','through_capsule_slot','side_through_notch','radial_blind_bore'}

def split_match(row,stage):
    if row.get('kind')=='t_slot':return channel(row,stage)
    if row.get('kind')=='closed_pocket':return profile(row,stage)
    return row.get('kind')in ('open_slot_region','through_capsule_slot','side_through_notch')and edge_match(row,stage)

def arc_family(rows):
    return {r.get('kind')for r in rows}=={'curved_through_slot','curved_blind_slot'}

def arc(row,stage):
    kind=row.get('kind')
    if kind=='exterior':
        # Only share the validated through + blind arc-slot body tessellation
        # for its explicit V4 planar exterior. Keep the CSV row identity.
        import WorkbenchCsvExterior as exterior
        return (row.get('feature_id')=='EXTERIOR' and stage.get('csv_sha256') in exterior.ROUTES and
                stage in row.get('stages',[]) and stage.get('process_type')=='103' and
                stage.get('native_sha256')==_SOURCE and stage.get('template')=='ms_cam_frame' and
                stage.get('subtype')=='2D层切')
    subtypes={'curved_through_slot':('PLANAR_MILL','PLANAR_PROFILE'),
              'curved_blind_slot':('PLANAR_MILL','PLANAR_PROFILE','PLANAR_FLOOR')}
    if kind not in subtypes or row.get('rule')!='XC-'+kind or row.get('axis')!=[0.,0.,1.]:return False
    return (stage['subtype']in subtypes[kind] and stage['template']=='ms_cam_frame'
            and stage.get('native_sha256')==_SOURCE and
            [(a['stage']['template'],a['stage']['subtype'],a['stage'].get('native_sha256'))
             for a in row.get('native',())]==[('ms_cam_frame',x,_SOURCE)for x in subtypes[kind]])


def profile_set(rows):
    return {'closed_pocket','right_angle_v_slot','dovetail_slot','inverted_dovetail_slot',
            'tapered_through_bore','tapered_blind_bore'}.issubset(r.get('kind')for r in rows)

def profile(row,stage):
    seq={'closed_pocket':('CAVITY_ROUGH','REST_MILLING','FINISH_WALLS','PLANAR_FLOOR'),
         'through_profile':('CAVITY_ROUGH','PLANAR_PROFILE'),
         'step_region':('FACEMILL_FLOOR','FINISH_WALLS','PLANAR_FLOOR'),
         'right_angle_v_slot':('PLANAR_PROFILE','CONTOUR_PROFILE'),
         'dovetail_slot':('PLANAR_MILL','CONTOUR_PROFILE'),
         'inverted_dovetail_slot':('PLANAR_MILL','CONTOUR_PROFILE')}
    k=row.get('kind')
    if k not in seq or row.get('rule')!='XC-'+k or row.get('axis')!=[0.,0.,1.]:return False
    use=seq[k][1:]if k in ('through_profile','step_region')else seq[k][-2:]if k=='closed_pocket'else seq[k][:1]if k=='dovetail_slot'else seq[k]
    return (stage['subtype']in use and stage['template']=='ms_cam_frame'and stage.get('native_sha256')==_SOURCE
            and [(v['stage']['template'],v['stage']['subtype'],v['stage'].get('native_sha256'))
                  for v in row.get('native',())]==[('ms_cam_frame',i,_SOURCE)for i in seq[k]])

_NOTCH_STAGES={
    'open_notch':('PLANAR_MILL','FINISH_WALLS','PLANAR_FLOOR'),
    'open_slot_region':('CAVITY_ROUGH','FINISH_WALLS','PLANAR_FLOOR'),
    'through_notch':('PLANAR_MILL','PLANAR_PROFILE'),
    'through_open_slot':('CAVITY_ROUGH','FINISH_WALLS'),
    'side_through_notch':('CAVITY_ROUGH','PLANAR_PROFILE'),
    'corner_through_notch':('PLANAR_MILL','PLANAR_PROFILE')}

def notch_set(rows):
    return {row.get('kind')for row in rows}==set(_NOTCH_STAGES)

def notch(row,stage):
    k=row.get('kind')
    # The frozen through-notch instance explicitly selects the corner recipe.
    rule='XC-corner_through_notch' if k=='through_notch'else 'XC-'+str(k)
    if k not in _NOTCH_STAGES or row.get('rule')!=rule or row.get('axis')!=[0.,0.,1.]:return False
    return (stage['subtype']in _NOTCH_STAGES[k] and stage['subtype']!='CAVITY_ROUGH'and
            stage['template']=='ms_cam_frame' and stage.get('native_sha256')==_SOURCE and
            [(v['stage']['template'],v['stage']['subtype'],v['stage'].get('native_sha256'))
                for v in row.get('native',())]==[('ms_cam_frame',x,_SOURCE)for x in _NOTCH_STAGES[k]])

_EDGE_STAGES={
    'open_slot_region':('CAVITY_ROUGH','FINISH_WALLS','PLANAR_FLOOR'),
    'through_capsule_slot':('PLANAR_MILL','PLANAR_PROFILE'),
    'through_open_slot':('CAVITY_ROUGH','FINISH_WALLS'),
    'through_profile':('CAVITY_ROUGH','PLANAR_PROFILE'),
    'closed_profile_pocket':('CAVITY_ROUGH','PLANAR_PROFILE','PLANAR_FLOOR'),
    'side_through_notch':('CAVITY_ROUGH','PLANAR_PROFILE')}

_MULTI_STAGES={'multi_island_floor':('CAVITY_ROUGH','FINISH_WALLS','PLANAR_FLOOR')}
_ISLAND_STAGES={'single_island_floor':('CAVITY_ROUGH','FINISH_WALLS','PLANAR_FLOOR'),
                'through_slot':('PLANAR_MILL','PLANAR_PROFILE')}

def island_set(rows):
    if [r.get('kind')for r in rows]==['boss_or_top_plane','multi_island_floor']:
        d=rows[1].get('dimensions',{})
        n=d.get('island_count',0)
        return (type(n) is int and n>=2 and d.get('opening_mm',0)>0 and len(rows[0].get('face_tags',[]))==1+n
                and len(rows[1].get('face_tags',[]))==5+n and rows[0].get('rule')=='XC-boss_or_top_plane-rim'
                and rows[0].get('axis')==[0.,0.,1.] and [a['stage']['subtype']for a in rows[0].get('native',[])]==['FACE_TOP'])
    return {row.get('kind')for row in rows}=={'boss_or_top_plane','single_island_floor',
            'through_slot','blind_bore','stepped_through_bore'}

_HOLE_SOURCE='a701e34f91ceadee5c9d093f4ed80b82a598579906cc12c07021fef7dfe92f19'
_MIXED_KINDS={'closed_pocket','open_slot_region','through_notch','through_open_slot',
              'through_slot','corner_through_notch','side_through_notch',
              'stepped_blind_bore','stepped_through_bore'}

def mixed_set(rows):
    return {row.get('kind')for row in rows}==_MIXED_KINDS

def bore_floor(row,stage):
    return (row.get('kind')=='stepped_blind_bore' and row.get('rule')=='XC-stepped_blind_bore'
            and row.get('axis')==[0.,0.,1.] and stage.get('template')=='ms_cam_hole'
            and stage.get('subtype')=='PLANAR_FLOOR' and stage.get('native_sha256')==_HOLE_SOURCE
            and [(v['stage']['template'],v['stage']['subtype'],v['stage'].get('native_sha256'))
                 for v in row.get('native',())]==[('ms_cam_hole',i,_HOLE_SOURCE)
                    for i in ('DRILLING','COUNTERBORING','PLANAR_FLOOR')])

def blend_set(rows):
    return [r.get('kind')for r in rows]==['boss_or_top_plane']*2+['v_slot']+['filleted_slot']*2+['filleted_open_slot']*2

def blend_match(row,stage):
    kinds={'v_slot':('ZLEVEL_ROUGH','CONTOUR_PROFILE'),
           'filleted_slot':('CAVITY_ROUGH','PLANAR_FLOOR','FIXED_CONTOUR'),
           'filleted_open_slot':('CAVITY_ROUGH','FINISH_WALLS','FIXED_CONTOUR')}
    k=row.get('kind')
    if k not in kinds or row.get('rule')!='XC-'+k or row.get('axis')!=[0.,0.,1.]:return False
    return (stage.get('template')=='ms_cam_frame' and stage.get('native_sha256')==_SOURCE
            and stage.get('subtype')==kinds[k][1] and [(v['stage']['template'],v['stage']['subtype'],v['stage'].get('native_sha256'))
             for v in row.get('native',())]==[('ms_cam_frame',x,_SOURCE)for x in kinds[k]])

def tilt_set(rows):
    kinds={r.get('kind')for r in rows}
    return (len(rows)==10 and kinds=={'boss_or_top_plane','closed_pocket','single_island_floor','stepped_through_bore',
            'back_blind_bore','radial_blind_bore','side_through_notch','radial_through_bore','inclined_through_bore'}
            and sum(r.get('kind')=='radial_blind_bore'for r in rows)==2)

def tilt_match(row,stage):
    kinds={'closed_pocket':('CAVITY_ROUGH','REST_MILLING','FINISH_WALLS','PLANAR_FLOOR'),
           'single_island_floor':('CAVITY_ROUGH','FINISH_WALLS','PLANAR_FLOOR'),
           'side_through_notch':('CAVITY_ROUGH','PLANAR_PROFILE')}
    kind=row.get('kind')
    if kind not in kinds or row.get('rule')!='XC-'+kind or row.get('axis')!=[0.,0.,1.]:return False
    return (stage.get('template')=='ms_cam_frame'and stage.get('native_sha256')==_SOURCE
            and stage.get('subtype')in kinds[kind]and stage.get('subtype')in ('FINISH_WALLS','PLANAR_FLOOR','PLANAR_PROFILE')
            and [(v['stage']['template'],v['stage']['subtype'],v['stage'].get('native_sha256'))
             for v in row.get('native',())]==[('ms_cam_frame',x,_SOURCE)for x in kinds[kind]])

def transition_set(rows):
    return (len(rows)==5 and {r.get('kind')for r in rows}==
            {'stepped_through_bore','blind_bore','right_angle_v_slot','filleted_slot','through_open_slot'})

def transition_match(row,stage):
    kinds={'right_angle_v_slot':('PLANAR_PROFILE','CONTOUR_PROFILE'),
           'filleted_slot':('CAVITY_ROUGH','PLANAR_FLOOR','FIXED_CONTOUR'),
           'through_open_slot':('CAVITY_ROUGH','FINISH_WALLS')}
    kind=row.get('kind')
    if kind not in kinds or row.get('rule')!='XC-'+kind or row.get('axis')!=[0.,0.,1.]:return False
    allowed=kinds[kind] if kind=='right_angle_v_slot'else kinds[kind][1:2]
    return (stage.get('template')=='ms_cam_frame'and stage.get('native_sha256')==_SOURCE
            and stage.get('subtype')in allowed and
            [(v['stage']['template'],v['stage']['subtype'],v['stage'].get('native_sha256'))
             for v in row.get('native',())]==[('ms_cam_frame',x,_SOURCE)for x in kinds[kind]])

def annular_set(rows):
    kinds={row.get('kind')for row in rows}
    return kinds=={'stepped_blind_bore','stepped_through_bore','circular_boss_top','single_island_floor',
                   'annular_groove','countersunk_through_bore','radial_blind_bore'}

def annular_match(row,stage):
    if row.get('kind')=='single_island_floor':return edge_match(row,stage)
    if row.get('kind')=='stepped_blind_bore':return bore_floor(row,stage)
    order=('PLANAR_MILL','PLANAR_PROFILE','PLANAR_FLOOR')
    return (row.get('kind')=='annular_groove'and row.get('rule')=='XC-annular_groove'
            and row.get('axis')==[0.,0.,1.]and stage.get('template')=='ms_cam_frame'
            and stage.get('native_sha256')==_SOURCE and stage.get('subtype')in order and
            [(v['stage']['template'],v['stage']['subtype'],v['stage'].get('native_sha256'))
                for v in row.get('native',())]==[('ms_cam_frame',i,_SOURCE)for i in order])

def bore_group(rows):
    kinds={row.get('kind')for row in rows}
    required={'stepped_blind_bore','stepped_through_bore','reverse_stepped_bore','blind_bore'}
    return (kinds in (required,required|{'through_bore'}) and
            sum(r.get('kind')=='stepped_blind_bore' for r in rows)==5 and
            all(len(r.get('native',()))>=3 and bore_match(r,r['native'][2]['stage'])
                for r in rows if r.get('kind')=='stepped_blind_bore'))

def bore_match(row,stage):
    items=row.get('native',())
    if len(items)==3:return bore_floor(row,stage)
    if len(items)!=4 or not bore_floor(dict(row,native=items[:3]),stage):return False
    end=items[-1]['stage']
    return (end['template'],end['subtype'],end.get('native_sha256'))==('ms_cam_hole','THREAD_MILLING',_HOLE_SOURCE)

def mixed_match(row,stage):
    if row.get('kind')not in _MIXED_KINDS:return False
    if row.get('kind')=='closed_pocket':return profile(row,stage)
    return bore_floor(row,stage)or notch(row,stage)or edge_match(row,stage)

def edge_set(rows):
    return {row.get('kind')for row in rows}==set(_EDGE_STAGES)

def edge_match(row,stage):
    k=row.get('kind')
    stages=_EDGE_STAGES if k in _EDGE_STAGES else _MULTI_STAGES if k in _MULTI_STAGES else _ISLAND_STAGES
    if k not in stages or row.get('rule')!='XC-'+k or row.get('axis')!=[0.,0.,1.]:return False
    return (stage['subtype']in stages[k] and stage['subtype']!='CAVITY_ROUGH'and
            stage['template']=='ms_cam_frame' and stage.get('native_sha256')==_SOURCE and
            [(v['stage']['template'],v['stage']['subtype'],v['stage'].get('native_sha256'))
                for v in row.get('native',())]==[('ms_cam_frame',x,_SOURCE)for x in stages[k]])

def policy(row,stage):
    return wall(row,stage) or vslot(row,stage) or channel(row,stage) or arc(row,stage)

def vslot(row,stage):
    return (row['kind']=='right_angle_v_slot' and row['rule']=='XC-right_angle_v_slot'
            and row['axis']==[0.,0.,1.]and stage['template']=='ms_cam_frame'
            and stage['subtype']=='PLANAR_PROFILE' and stage.get('native_sha256')==_SOURCE
            and [(a['stage']['template'],a['stage']['subtype'],a['stage'].get('native_sha256'))
                 for a in row.get('native',())]==[('ms_cam_frame',x,_SOURCE)
                                                for x in ('PLANAR_PROFILE','CONTOUR_PROFILE')])

def fingerprint(fac,tag,owner_map=None):
    """Check ordered facet owners, adjacency, vertices and normals, not just the count."""
    import ctypes as C,struct
    count=fac.AskNFacetsInModel(tag)
    if not 0<count<=145000 or fac.AskMaxFacetVerts(tag)!=3:raise ValueError('unqualified CAM mesh')
    core=C.CDLL('libufun.dll')
    U=C.c_uint;I=C.c_int;IP=C.POINTER(I);DP=C.POINTER(C.c_double)
    def api(name,args):
        f=getattr(core,'UF_FACET_'+name)
        f.argtypes=args
        f.restype=I
        return f
    cycle=api('cycle_facets',[U,IP])
    vertices=api('ask_vertices_of_facet',[U,I,IP,DP])
    normals=api('ask_normals_of_facet',[U,I,IP,DP])
    owner=api('ask_solid_face_of_facet',[U,I,C.POINTER(U)])
    adj=api('ask_adjacent_facet',[U,I,I,IP,IP])
    h=hashlib.sha256()
    fid=I(-1);nt=I();face=U();buf=(C.c_double*9)();a=I();b=I()
    for _ in range(count):
        if cycle(tag,C.byref(fid))or fid.value<0 or owner(tag,fid.value,C.byref(face)):raise ValueError('facet owner')
        h.update(struct.pack('<iI',fid.value,face.value if owner_map is None else owner_map[face.value]))
        for fn in (vertices,normals):
            if fn(tag,fid.value,C.byref(nt),buf)or nt.value!=3:raise ValueError('unexpected polygon')
            h.update(bytes(buf))
        for j in range(3):
            if adj(tag,fid.value,j,C.byref(a),C.byref(b)):raise ValueError('unreadable adjacency')
            h.update(struct.pack('<ii',a.value,b.value))
    if cycle(tag,C.byref(fid)) or fid.value!=-1:raise ValueError('incomplete facet coverage')
    return h.hexdigest()

def _uf_coordinate(x):
    """Encode a target readback in mm for UF's multiplication by 0.001.
    A saved coordinate may not survive a second scaling of its displayed value.
    Only an immediate neighbour with the exact requested readback is eligible.
    """
    if not math.isfinite(x):raise ValueError('nonfinite coordinate')
    for y in (x,math.nextafter(x,-math.inf),math.nextafter(x,math.inf)):
        if y*.001*1000.==x:return y
    raise ValueError('unrepresentable UF vertex coordinate')

def prepare(setup,part,body,nx,t):
    from WorkbenchCurrent import allowed
    if not __debug__ or not allowed(nx,part) or (not nx.Session.GetSession().IsBatch and not t.get('transient')):
        raise RuntimeError('only reversible new-part inspection is allowed in a live session')
    uf=nx.UF.UFSession.GetUFSession()
    fac=uf.Facet
    tol=t['tolerance_mm'];width=t['width_mm']
    angle=t.get('angle_rad',.4)
    maximum=t.get('curve_limit_mm')
    old=fac.AskDefaultParameters()
    t['prior']=info(old)
    if old.SpecifyMaxFacetSize and old.MaxFacetSize<width:raise ValueError('existing width tighter')
    if old.SpecifySurfaceTolerance and (old.SurfaceDistTolerance<tol or old.SurfaceAngularTolerance<.4):raise ValueError('existing surface tolerance tighter')
    if old.SpecifyCurveTolerance and (old.CurveDistTolerance<tol*.6 or old.CurveAngularTolerance<.4):raise ValueError('existing curve tolerance tighter')
    existing=list(fac.AskModelsOfSolid(body.Tag)[1])
    t['existing']=[(k,uf.Obj.AskTypeAndSubtype(k))for k in existing]
    t['prior_mesh']=[]
    for k,tp in t['existing']:
        if tp[1]==3:continue
        prior=fac.AskModelParameters(k)
        t['prior_mesh'].append(dict(model=int(k),type=tp,count=fac.AskNFacetsInModel(k),params=info(prior)))
        if tp[1]!=0 or not (fac.AskSolidOfModel(k)==body.Tag and fac.IsModelUpToDate(k)):
            raise ValueError('unexpected CAM preprocessing')
        if (prior.SpecifyMaxFacetSize and prior.MaxFacetSize<width) or (prior.SpecifyViewDirection and
            (list(prior.SilhViewDirection)!=[0.,0.,1.] or prior.SilhChordTolerance<tol*.5)):
            raise ValueError('existing width or silhouette constraint')
        if prior.SpecifySurfaceTolerance and (prior.SurfaceDistTolerance<tol or prior.SurfaceAngularTolerance<.4):
            raise ValueError('existing CAM mesh is finer')
        if prior.SpecifyCurveTolerance and (prior.CurveDistTolerance<tol*.6 or prior.CurveAngularTolerance<.4):
            raise ValueError('existing CAM curve is finer')
    prior_info,=t['prior_mesh']
    key=prior_info['model']
    if tuple(prior_info['type'])!=(139,0):raise ValueError('unknown CAM mesh type')
    if not prior.SpecifySurfaceTolerance or not prior.SpecifyCurveTolerance or not prior.StoreFaceTags:
        raise ValueError('existing model tolerances unspecified')
    if (prior.SpecifyMaxFacetSize or prior.SurfaceAngularTolerance!=.4 or prior.CurveAngularTolerance!=.4 or
        not prior.SpecifyViewDirection or prior.SpecifyParameters or prior.NumberStorageType!=1):
        raise ValueError('preset or nonstandard model')
    t['input_mesh']=fingerprint(fac,key)
    v=fac.AskDefaultParameters()
    v.SpecifyMaxFacetSize=True
    v.MaxFacetSize=width
    try:
        fac.SetDefaultParameters(v)
        assert info(fac.AskDefaultParameters())==info(v),'NX default mesh settings readback changed'
        direction=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
        build=setup.CreatePreprocessGeometryBuilder()
        try:
            build.TriangleTolerance=tol
            build.FixedVector=direction
            if maximum is None:build.Create(body,tol,direction)
            else:build.CreateWithAngleTolerance(body,tol,angle,direction)
            build.Commit()
        finally:build.Destroy()
    finally:
        fac.SetDefaultParameters(old)
        assert info(fac.AskDefaultParameters())==t['prior']
    current=[k for k in fac.AskModelsOfSolid(body.Tag)[1]if uf.Obj.AskTypeAndSubtype(k)[1]==0]
    if maximum is not None:
        if current!=[key]:raise ValueError('mesh not owned by this run')
        ref=fac.AskModelParameters(key)
        if min(old.CurveMaxLength,prior.CurveMaxLength,ref.CurveMaxLength)<maximum:
            raise ValueError('curve length already tighter')
        ref.CurveMaxLength=maximum
        fac.UpdateModel(key,ref)
        observed=fac.AskModelParameters(key)
        if abs(observed.CurveMaxLength-maximum)>1.e-10:raise ValueError('curve length not applied')
    t['current']=[(k,fac.AskNFacetsInModel(k),info(fac.AskModelParameters(k)))for k in current]
    tag,=current
    a=fac.AskModelParameters(tag)
    t['params']=info(a)
    if tag!=key:raise ValueError('unexpected CAM mesh ownership')
    if a.SurfaceDistTolerance>prior.SurfaceDistTolerance or a.CurveDistTolerance>prior.CurveDistTolerance or a.SilhChordTolerance>prior.SilhChordTolerance:
        raise ValueError('CAM tolerance would increase')
    assert a.SpecifySurfaceTolerance and a.SurfaceDistTolerance<=t['operation_tolerance_mm'] and abs(a.SurfaceDistTolerance-tol)<1.e-12
    assert a.SpecifyCurveTolerance and a.CurveDistTolerance<=a.SurfaceDistTolerance and a.NumberStorageType==1
    assert a.SpecifyViewDirection and list(a.SilhViewDirection)==[0.,0.,1.] and a.SilhChordTolerance<=a.SurfaceDistTolerance/2
    assert a.SpecifyMaxFacetSize and abs(a.MaxFacetSize-width)<1.e-10 and a.StoreFaceTags
    assert a.SurfaceAngularTolerance<=angle and a.CurveAngularTolerance<=angle
    assert fac.IsModelUpToDate(tag) and fac.AskSolidOfModel(tag)==body.Tag
    t['n']=fac.AskNFacetsInModel(tag)
    dense=t.get('dense_chords')is True
    edge_grid=t.get('edge_grid')is True
    budget=145000 if dense and edge_grid else 50000 if dense else 25000
    if not 0<t['n']<=budget:raise ValueError('outside qualified size')
    import ctypes as C
    ufcore=C.CDLL('libufun.dll')
    cycle=ufcore.UF_FACET_cycle_facets
    cycle.argtypes=[C.c_uint,C.POINTER(C.c_int)];cycle.restype=C.c_int
    verts=ufcore.UF_FACET_ask_vertices_of_facet
    verts.argtypes=[C.c_uint,C.c_int,C.POINTER(C.c_int),C.POINTER(C.c_double)];verts.restype=C.c_int
    owner=ufcore.UF_FACET_ask_solid_face_of_facet
    owner.argtypes=[C.c_uint,C.c_int,C.POINTER(C.c_uint)];owner.restype=C.c_int
    assert fac.AskMaxFacetVerts(tag)==3
    faces={int(o.Tag):int(uf.Modeling.AskFaceData(o.Tag)[0])for o in body.GetFaces()}
    vertices=(C.c_double*9)()
    fid=C.c_int(-1);nt=C.c_int();face=C.c_uint()
    geometries=[]
    for _ in range(t['n']):
        assert cycle(tag,C.byref(fid))==0 and fid.value!=-1
        assert owner(tag,fid.value,C.byref(face))==0 and face.value in faces
        assert verts(tag,fid.value,C.byref(nt),vertices)==0 and nt.value==3
        geometries.append([fid.value,face.value,faces[face.value],*vertices])
    assert cycle(tag,C.byref(fid))==0 and fid.value==-1
    assert len(set(q[0]for q in geometries))==t['n']

    if len(geometries)>budget:raise ValueError('mesh budget exceeded')
    planes=None
    if t.get('analytic_interior'):
        planes={}
        for ft,kind in faces.items():
            if kind==22:
                data=uf.Modeling.AskFaceData(ft)
                planes[ft]=(tuple(data[1]),tuple(data[2]))
    rim=None
    if t.get('end_chord'):
        model={}
        for ft,kind in faces.items():
            if kind in (16,22):
                face_data=uf.Modeling.AskFaceData(ft)
                model[ft]=(tuple(face_data[1]),tuple(face_data[2]),float(face_data[4]))
            elif kind==17 and t.get('conic'):
                cone=uf.Modeling.AskFaceData(ft)
                model[ft]=(tuple(cone[1]),tuple(cone[2]),float(cone[4]),float(cone[5]))
        rim=(model,a.SurfaceDistTolerance,a.CurveDistTolerance)
    table,t['proposal']=fan.optimize(geometries,width,plane_data=planes,rim_data=rim,dense=dense,edge_grid=edge_grid,aligned_caps=t.get('aligned_caps')is True,mixed_pockets=t.get('mixed_pockets')is True,axial=t.get('axial_strips')is True,split_seams=t.get('split_seams')is True,oblique=t.get('oblique')is True,bore_strips=t.get('bore_strips')is True,chamfer=t.get('chamfer')is True,tilted_caps=t.get('tilted_caps')is True,crossing=t.get('crossing')is True)
    if len(t['proposal']['changes'])>(384 if t.get('mixed_pockets')is True else 320 if dense else 128):raise ValueError('too many subdivisions')
    if t['proposal']['remaining'] or not t['proposal']['changes']:
        raise ValueError('all-corner validation incomplete or no change')
    def call(name,signature):
        fn=getattr(ufcore,'UF_FACET_'+name)
        fn.argtypes=signature;fn.restype=C.c_int
        return fn
    I=C.c_int;P=C.POINTER(I);U=C.c_uint;D=C.c_double;V=C.POINTER(D)
    normal=call('ask_normals_of_facet',[U,I,P,V])
    point=call('set_vertex_of_facet',[U,I,I,V])
    done=call('model_edits_done',[U])
    adj=call('ask_adjacent_facet',[U,I,I,P,P])
    def topology():
        edges={};normals={}
        for fid in table:
            assert normal(tag,fid,C.byref(nt),vertices)==0 and nt.value==3
            normals[fid]=tuple(vertices)
            for ix in range(3):
                a=I();b=I()
                assert not adj(tag,fid,ix,C.byref(a),C.byref(b))
                assert a.value in table and b.value in range(3)
                edges[fid,ix]=(a.value,b.value)
        for v,w in edges.items():assert edges[w]==v
        return edges,normals
    graph,normals=topology()
    if rim:
        cyl_faces={}
        for g in geometries:
            if g[2]in (16,17):cyl_faces.setdefault(g[1],[]).append(g)
        if t.get('crossing'):
            if not (t.get('axial_strips')and t.get('oblique')and t['angle_rad']==.048876 and
                    a.CurveAngularTolerance==a.SurfaceAngularTolerance==t['angle_rad']):
                raise ValueError('unexpected cylinder intersection settings')
            by_point={c['old']:c for c in t['proposal']['changes'] if c.get('crossing')}
            if len(by_point)!=209:raise ValueError('incomplete crossing certificate')
            observed={p:set()for p in by_point}
            for ft,facets in cyl_faces.items():
                for fid,owner_tag,kind,*coords in facets:
                    for ix in (0,3,6):
                        old_point=tuple(coords[ix:ix+3])
                        change=by_point.get(old_point)
                        if not change:continue
                        if kind!=16 or ft not in change['owners']:raise ValueError('unexpected crossing owner')
                        observed[old_point].add(ft)
                        ctr,axis,r=model[ft];q=change['new']
                        nn=normals[fid][ix:ix+3]
                        if abs(math.hypot(*nn)-1.)>=1.e-7:raise ValueError('invalid crossing normal')
                        ray=tuple(0. if z else x-y for x,y,z in zip(q,ctr,axis))
                        cos=abs(sum(x*y for x,y in zip(nn,ray)))/(math.hypot(*nn)*math.hypot(*ray))
                        err=math.acos(min(1.,cos))
                        if not err<=.01:raise ValueError('crossing normal error '+str(err))
                        change['normal_error_rad']=max(err,change.get('normal_error_rad',0.))
            if any(observed[p]!=set(c['owners']) for p,c in by_point.items()):raise ValueError('incomplete crossing normals')
        for change in t['proposal']['changes']:
            if 'chord_sag_mm'not in change and 'generator_axis'not in change:continue
            ft=change.get('generator_face',change['owners'][0])
            ctr=model[ft][0];p=change['new']
            axis=change.get('radial_axis',change.get('generator_axis',2))
            if 'inclined_axis'in change:
                direction=tuple(change['inclined_axis'])
                if not (t.get('oblique')and change.get('oblique') and t.get('axial_strips')
                        and tuple(model[ft][1])==direction and model[ft][2]==change['radius_mm']
                        and abs(math.hypot(*direction)-1.)<1.e-13):
                    raise ValueError('unverified oblique strip axis')
                w=tuple(x-y for x,y in zip(p,ctr))
                depth=sum(x*y for x,y in zip(w,direction))
                vector=tuple(x-depth*y for x,y in zip(w,direction))
                rho=math.hypot(*vector)
                if not 0.<model[ft][2]-rho<a.CurveDistTolerance:raise ValueError('point outside rim tolerance')
                radial=tuple(x/rho for x in vector)
            elif axis!=2 and not t.get('axial_strips'):raise ValueError('unexpected nonvertical strip')
            if 'inclined_axis'not in change:
                if abs(abs(model[ft][1][axis])-1.)>1.e-14:raise ValueError('unverified strip axis')
                u,v=(axis+1)%3,(axis+2)%3
                radius=math.hypot(p[u]-ctr[u],p[v]-ctr[v])
                radial=[(p[i]-ctr[i])/radius for i in (u,v)]
            angles=[]
            for fid,owner_tag,kind,*xyz in cyl_faces[ft]:
                for ix in [0,3,6]:
                    if tuple(xyz[ix:ix+3])!=change['old']:continue
                    nx0,ny0,nz0=normals[fid][ix:ix+3]
                    if not abs(math.hypot(nx0,ny0,nz0)-1.)<1e-7:raise ValueError('bad cylinder normal')
                    slope=change.get('slope',0.)
                    nn=nx0,ny0,nz0
                    if 'inclined_axis'in change:
                        dot=abs(sum(x*y for x,y in zip(nn,radial)))/math.hypot(*nn)
                    else:
                        dot=abs(nn[u]*radial[0]+nn[v]*radial[1]-nn[axis]*slope)/math.sqrt(1.+slope*slope)
                    angles.append(math.acos(min(1.,dot)))
            if not angles or max(angles)>min(.01,a.SurfaceAngularTolerance,a.CurveAngularTolerance):
                raise ValueError('unverified original cylinder normals')
            change['normal_error_rad']=max(angles)
    for change in t['proposal']['changes']:
        encoded=tuple(map(_uf_coordinate,change['new'])) if rim else change['new']
        rv=point(tag,change['fid'],change['local'],(D*3)(*encoded))
        assert not rv,rv
    assert done(tag)==0
    assert fac.IsModelUpToDate(tag) and fac.AskSolidOfModel(tag)==body.Tag
    assert fac.AskNFacetsInModel(tag)==len(table)
    assert topology()==(graph,normals)
    assert info(fac.AskModelParameters(tag))==t['params']
    for fid,ft,kind,*xyz in geometries:
        assert owner(tag,fid,C.byref(face))==0 and face.value==ft
        assert verts(tag,fid,C.byref(nt),vertices)==0 and nt.value==3
        actual_pts=[tuple(vertices[ix:ix+3])for ix in [0,3,6]]
        if actual_pts!=table[fid]:
            t['mismatch']=[fid,table[fid],actual_pts];raise RuntimeError('readback changed')
    for (f,j),(b,jx)in graph.items():
        assert table[f][j]==table[b][(jx+1)%3]and table[f][(j+1)%3]==table[b][jx]

    t['readback']=True
    return tag

def all_regions(folder,rows,plan):
    """Tessellation is a property of the entire body, including regions deferred from this run."""
    source=folder/'full_plan.json'
    if not source.exists():return rows
    import WorkbenchPlanar as region
    full=json.loads(source.read_bytes())
    request=json.loads((folder/'request.json').read_bytes())
    if request.get('profile')=='whole_v1':
        import WorkbenchWhole as piece
        if (full['analysis']!=plan['analysis'] or piece.fingerprint(plan)!=request['whole_sha256'] or
                piece.route(full)['process_lookup']['items']!=plan['process_lookup']['items']):
            raise ValueError('整件范围与原始计划不一致')
        # Use the original topology family when a bore moves from a held CSV to an XC recipe.
        mapped={r['feature_id']:r for r in rows}
        return [mapped[t['feature_id']]for t in full['process_lookup']['items']if t['level']=='P4']
    if (request.get('profile')!=region.PROFILE or region.project(full)['process_lookup']['items']!=plan['process_lookup']['items']
        or full['analysis']!=plan['analysis'] or region.fingerprint(plan)!=request['planar_sha256']):
        raise ValueError('平面范围与整件几何的来源不一致')
    mapped={r['feature_id']:r for r in rows}
    items=[r for r in full['process_lookup']['items']if r['level']=='P4']
    if set(mapped)!={r['feature_id']for r in plan['process_lookup']['items']if r['level']=='P4'}:
        raise ValueError('平面工序与所选区域不一致')
    return [mapped.get(t['feature_id'],t)for t in items]

def record_at_start(ctx,nx,rows):
    """Never use or modify a pre-existing CAM mesh in a customer's part."""
    if not __debug__:return
    entire=ctx.get('part_families',rows)
    if not nx.Session.GetSession().IsBatch:
        from WorkbenchCurrent import allowed
        if (not allowed(nx,ctx['part']) or not split_set(entire)
                or list(ctx['setup'].CAMOperationCollection)):return
        # A pre-existing facet model belongs to the customer. Inspect only
        # a new cache created by this transaction. Ignore display facets.
        uf=nx.UF.UFSession.GetUFSession()
        if any(uf.Obj.AskTypeAndSubtype(k)[1]!=3
               for k in uf.Facet.AskModelsOfSolid(ctx['body'].Tag)[1]):return
        ctx['live_split_check']=True
    ctx['channel_family']=channel_family(entire)
    ctx['axial_set']=axial_set(entire)
    ctx['split_set']=split_set(entire)
    ctx['bore_group']=bore_group(entire)
    ctx['annular_set']=annular_set(entire)
    ctx['transition_set']=transition_set(entire)
    ctx['tilt_set']=tilt_set(entire)
    ctx['blend_set']=blend_set(entire)
    ctx['inclined_set']=inclined_set(entire)
    ctx['arc_family']=arc_family(entire)
    ctx['profile_set']=profile_set(entire)
    ctx['notch_set']=notch_set(entire)
    ctx['edge_set']=edge_set(entire) or island_set(entire)
    ctx['mixed_set']=mixed_set(entire)
    eligible=[r for r in rows if any((ctx['blend_set']and blend_match(r,a['stage']))or(ctx['tilt_set']and tilt_match(r,a['stage']))or(ctx['transition_set']and transition_match(r,a['stage']))or(ctx['annular_set']and annular_match(r,a['stage']))or(ctx['bore_group']and bore_match(r,a['stage']))or(ctx['inclined_set']and inclined_match(r,a['stage']))or(ctx['split_set']and split_match(r,a['stage']))or(ctx['axial_set'] and axial_match(r,a['stage']))or(ctx['mixed_set']and mixed_match(r,a['stage']))or(ctx['edge_set']and edge_match(r,a['stage']))or(ctx['notch_set'] and notch(r,a['stage']))or(policy(r,a['stage']) or (ctx['profile_set'] and profile(r,a['stage'])))and
               (ctx['channel_family']or not channel(r,a['stage'])) and (ctx['arc_family'] or not arc(r,a['stage']))for a in r['native'])]
    if not eligible:return
    ctx['fan_eligible']=eligible
    ctx['inclined_bores']=any(r.get('kind') in ('inclined_through_bore','inclined_blind_bore')
                              and 0.<abs(r['axis'][2])<1. for r in rows)
    uf=nx.UF.UFSession.GetUFSession()
    ctx['fan_prior_models']=[int(k)for k in uf.Facet.AskModelsOfSolid(ctx['body'].Tag)[1]
                            if uf.Obj.AskTypeAndSubtype(k)[1]!=3]

def eligibility(ctx,nx,row,ev,op,*,resume=False):
    if not __debug__ or (ctx.get('fan_prior_models')!=[] and not resume):return
    if not nx.Session.GetSession().IsBatch:
        from WorkbenchCurrent import allowed
        if (resume or not ctx.get('live_split_check') or not allowed(nx,ctx['part'])
                or not split_match(row,ev['stage'])):return
    is_inclined=ctx.get('inclined_set')and inclined_match(row,ev['stage'])
    is_blend=ctx.get('blend_set')and blend_match(row,ev['stage'])
    is_tilt=ctx.get('tilt_set')and tilt_match(row,ev['stage'])
    is_transition=ctx.get('transition_set')and transition_match(row,ev['stage'])
    is_annular=ctx.get('annular_set')and annular_match(row,ev['stage'])
    is_bore=ctx.get('bore_group')and bore_match(row,ev['stage'])
    is_split=ctx.get('split_set')and split_match(row,ev['stage'])
    is_mixed=ctx.get('mixed_set')and mixed_match(row,ev['stage'])
    is_edge=ctx.get('edge_set')and edge_match(row,ev['stage'])
    is_notch=ctx.get('notch_set')and notch(row,ev['stage'])
    is_profile=ctx.get('profile_set')and profile(row,ev['stage'])
    is_arc=arc(row,ev['stage'])
    if is_arc and not ctx.get('arc_family'):return
    is_axial=ctx.get('axial_set')and axial_match(row,ev['stage'])
    is_channel=channel(row,ev['stage'])
    if is_channel and not is_split and not is_notch and not ctx.get('channel_family'):return
    if any(other is not row and any(e.get('planar_trial') and e.get('retained') and
                not((is_blend and blend_match(other,a['stage']))or(is_tilt and tilt_match(other,a['stage']))or(is_transition and transition_match(other,a['stage']))or(is_annular and annular_match(other,a['stage']))or(is_bore and bore_match(other,a['stage']))or(is_split and split_match(other,a['stage']))or(is_axial and axial_match(other,a['stage']))or(is_mixed and mixed_match(other,a['stage']))or(is_edge and edge_match(other,a['stage']))or(is_notch and notch(other,a['stage']))or(is_channel and channel(other,a['stage']))or(is_arc and arc(other,a['stage']))or(is_profile and profile(other,a['stage'])))
                for a in other['native']for e in a['attempts'])for other in ctx.get('fan_eligible',())):return
    first=(is_blend or is_tilt or (is_transition and ev['stage']['subtype']!='CONTOUR_PROFILE') or is_annular or is_bore or is_inclined or is_split or is_axial or is_mixed or is_edge or is_notch or is_profile or policy(row,ev['stage'])) and type(op).__name__=='PlanarMilling'
    follow=(ev['stage']['subtype']=='CONTOUR_PROFILE' and type(op).__name__=='SurfaceContour'
            and (is_profile or vslot(row,row['native'][0]['stage'])) and ev['stage']==row['native'][1]['stage']
            and any(e.get('retained')and e.get('planar_trial') for e in row['native'][0]['attempts']))
    if not ((first or follow or (is_blend and type(op).__name__=='SurfaceContour' and ev['stage']['subtype']=='CONTOUR_PROFILE'))
            and ctx['part'].PartUnits==nx.BasePart.Units.Millimeters):
        return
    setup=ctx['setup']
    b=setup.CAMOperationCollection.CreateBuilder(op)
    try:
        tol=b.CutParameters.Tolerances
        distances=(float(tol.Value0),float(tol.Value1),float(ctx['cfg']['tolerance']))
        if not all(math.isfinite(d) and d>0 for d in distances):return
        desired=min(distances)
    finally:b.Destroy()
    limit=.0009963 if is_blend else .0008587 if is_tilt else .0009963 if is_transition else .0048694 if is_annular else .0049912 if is_bore else .0049963 if is_inclined else .0009963 if is_split else .0009991 if is_axial else .0009874 if is_mixed else .0009991 if is_edge else .0009861 if is_notch else .0009827 if is_profile else .00485203 if is_arc else .0096826 if wall(row,ev['stage'])else .0092
    if math.isfinite(desired) and limit<=desired<=.01:return desired

def floor_mesh(ctx,nx,desired):
    """Use the same NX machining tolerance the first floor check establishes.

    A transient inspection restores the initial workpiece facets. When the
    floor has a tighter machining tolerance, restore to its own unconditioned
    NX facets so the following cavity roughs still see the intended geometry.
    """
    if ctx.get('fan_prior_models')!=[] or not nx.Session.GetSession().IsBatch:
        raise ValueError('expected fresh NX batch CAM model')
    uf=nx.UF.UFSession.GetUFSession()
    fac=uf.Facet
    body=ctx['body']
    def current():
        tags=[k for k in fac.AskModelsOfSolid(body.Tag)[1]if uf.Obj.AskTypeAndSubtype(k)[1]==0]
        k,=tags
        if (tuple(uf.Obj.AskTypeAndSubtype(k))!=(139,0) or not fac.IsModelUpToDate(k)
                or fac.AskSolidOfModel(k)!=body.Tag):
            raise ValueError('floor check needs its own current NX CAM facets')
        return k,info(fac.AskModelParameters(k))
    tag,initial=current()
    if float(initial['SurfaceDistTolerance'])<=desired:return
    evidence=dict(before=initial,input_mesh=fingerprint(fac,tag))
    if desired!=.005 or float(initial['SurfaceDistTolerance'])!=.01 or any(
        initial[k]!=v for k,v in dict(SpecifyMaxFacetSize='False',SpecifySurfaceTolerance='True',
          SpecifyCurveTolerance='True',CurveDistTolerance='0.006',SilhChordTolerance='0.005',
          SilhViewDirection='[0.0, 0.0, 1.0]',SpecifyViewDirection='True',
          SurfaceAngularTolerance='0.4',CurveAngularTolerance='0.4',CurveMaxLength='1000000.0').items()):
        raise ValueError('unexpected CAM settings for floor')
    direction=ctx['part'].Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
    build=ctx['setup'].CreatePreprocessGeometryBuilder()
    try:
        build.TriangleTolerance=desired
        build.FixedVector=direction
        build.Create(body,desired,direction)
        build.Commit()
    finally:build.Destroy()
    after,params=current()
    expected=dict(initial,SurfaceDistTolerance=str(desired),CurveDistTolerance=str(desired*.6),SilhChordTolerance=str(desired*.5))
    if tag!=after or params!=expected:raise ValueError('floor CAM mesh readback changed')
    if '_job_floor_facets'in ctx:raise ValueError('multiple floor caches')
    ctx['_job_floor_facets']=(ctx['part'],body,tag)
    evidence.update(after=params,floor_mesh=fingerprint(fac,tag),facets=fac.AskNFacetsInModel(tag))
    return evidence

def owned_mesh(body,tag,plan,nx):
    """Identify derived CAM geometry across a batch save. Tag names can change."""
    uf=nx.UF.UFSession.GetUFSession()
    fac=uf.Facet
    if not nx.Session.GetSession().IsBatch or tuple(uf.Obj.AskTypeAndSubtype(tag))!=(139,0):
        raise ValueError('unexpected derived model')
    models=[k for k in fac.AskModelsOfSolid(body.Tag)[1]if uf.Obj.AskTypeAndSubtype(k)[1]!=3]
    if models!=[tag]or fac.AskSolidOfModel(tag)!=body.Tag or not fac.IsModelUpToDate(tag):
        raise ValueError('ambiguous derived model')
    owner={}
    rows=plan['analysis']['faces']
    for face in body.GetFaces():
        ft,point,axis,bounds,radius,second,sense=uf.Modeling.AskFaceData(face.Tag)
        a,=[f for f in rows if f['uf_type']==ft and math.dist(bounds,f['bounds'])<=1.e-10]
        if not (a['sense']==sense and math.dist(point,a['point'])<=1.e-10 and math.dist(axis,a['direction'])<=1.e-10):
            raise ValueError('derived face mismatch')
        if ft in (16,17)and not abs(radius-a['radius'])<1.e-10:raise ValueError('radius changed')
        if ft==17 and not abs(second-a['radius2'])<1.e-10:raise ValueError('taper changed')
        owner[int(face.Tag)]=int(a['tag'])
    if not owner or len(owner)!=len(rows) or len(set(owner.values()))!=len(rows):raise ValueError('face ownership ambiguous')
    params=info(fac.AskModelParameters(tag))
    if not .0009991<=float(params['SurfaceDistTolerance'])<=.005:raise ValueError('unqualified derived tolerance')
    return dict(mapped_sha256=fingerprint(fac,tag,owner),faces=len(rows),n=fac.AskNFacetsInModel(tag),params=params)

def capture_floor(ctx,nx,record,plan):
    token=ctx.get('_job_floor_facets')
    if token is None:return
    part,body,tag=token
    if (not __debug__ or not nx.Session.GetSession().IsBatch or ctx.get('fan_prior_models')!=[] or
            ctx['part'] is not part or ctx['body'] is not body or nx.Session.GetSession().Parts.Work.Tag!=part.Tag
            or not ctx.get('axial_set')):
        raise ValueError('unexpected batch workspace for derived model')
    steps=[e for row in record['rows']for st in row['native']for e in st['attempts'] if 'floor_preprocess'in e]
    if len(steps)!=1 or not steps[0].get('retained')or not steps[0].get('planar_trial'):
        raise ValueError('incomplete ownership evidence')
    record['floor_cache']=dict(prior_models_at_start=[],before_save=owned_mesh(body,tag,plan,nx),
                                 source_operation=steps[0]['name'])

def verify_owner(ctx,nx,record,plan):
    cache=record.get('floor_cache')
    found=ctx.get('fan_prior_models')
    if not cache:
        if found!=[]:raise ValueError('unexpected persisted mesh')
        return
    if (not ctx.get('axial_set')or not isinstance(found,list)or len(found)!=1 or cache['prior_models_at_start']!=[]
        or 'on_reopen'in cache):
        raise ValueError('unexpected reopened floor mesh')
    (origin,e),=[(r,e)for r in record['rows']for st in r['native']for e in st['attempts']if 'floor_preprocess'in e]
    if (not origin.get('axis')==[0.,0.,1.]or not axial_match(origin,e['stage'])or
            e['stage']['subtype']!='PLANAR_FLOOR'or not e.get('retained')or e['name']!=cache['source_operation']):
        raise ValueError('missing source floor operation')
    actual=owned_mesh(ctx['body'],found[0],plan,nx)
    if actual!=cache['before_save']:raise ValueError('reopened floor geometry differs')
    cache['on_reopen']=actual
    ctx['reopened_floor']=cache

def _mesh_count(note,op_type):
    # In the mixed ream job NX includes the inherited six-face guard in
    # planar checks too. Bind the count to that specific, verified geometry.
    guard=note.get('inherited_plate_facets',0)
    if guard and not (guard==12 and note.get('chamfer') and note.get('angle_rad')==.022768
                      and note['n']==66640):
        raise ValueError('unverified fixture scope')
    return note['n']+(12 if op_type=='SurfaceContour' else guard)

def _inherited_plate(ctx,nx,op):
    import complex_cam as cc
    wp=op.GetParent(nx.CAM.CAMSetup.View.Geometry)
    with cc._core._builder(ctx['setup'].CAMGroupCollection.CreateMillGeomBuilder(wp)) as b:
        tag,=cc._core._tags(b.CheckGeometry)
    plate,=[v for v in ctx['part'].Bodies if v.Tag==tag and v.IsSolidBody and v.Name=='XC_VIRTUAL_TEST_PLATE']
    faces=list(plate.GetFaces())
    if len(faces)!=6 or any(f.SolidFaceType!=nx.Face.FaceType.Planar or len(f.GetEdges())!=4 for f in faces):
        raise ValueError('fixture is not a rectangular plate')
    return sum(len(f.GetEdges())-2 for f in faces)

@contextmanager
def prepared(ctx,nx,row,ev,op,folder,*,transient=False):
    resume=bool(not transient and ctx.get('reopened_floor') and ctx.get('axial_set')and axial_match(row,ev['stage']))
    desired=eligibility(ctx,nx,row,ev,op,resume=resume)
    if not nx.Session.GetSession().IsBatch:
        from WorkbenchCurrent import allowed
        if not transient or not allowed(nx,ctx['part'],folder):desired=None
    if desired is None:
        yield None
        return
    s=nx.Session.GetSession()
    setup=ctx['setup'];body=ctx['body'];part=ctx['part']
    fac=nx.UF.UFSession.GetUFSession().Facet
    models=lambda:sorted(fac.AskModelsOfSolid(body.Tag)[1])
    old=info(fac.AskDefaultParameters())
    def states():
        return {int(k):(fac.AskNFacetsInModel(k),info(fac.AskModelParameters(k)))for k in models()if nx.UF.UFSession.GetUFSession().Obj.AskTypeAndSubtype(k)[1]==0}
    if (transient and ctx.get('axial_set') and axial_match(row,ev['stage'])
            and ev['stage']['subtype']=='PLANAR_FLOOR'):
        change=floor_mesh(ctx,nx,desired)
        if change:ev['floor_preprocess']=change
    baseline=states()
    revert=True
    before=models()
    t=dict(transient=transient,operation=op.Name,operation_tolerance_mm=desired,width_mm=10.25,tolerance_mm=.0092,readback=False)
    if wall(row,ev['stage']):
        t.update(width_mm=10.1304,tolerance_mm=.0096826,angle_rad=.0789,curve_limit_mm=22.33)
        if ctx.get('inclined_bores'):
            t.update(width_mm=5.7019,tolerance_mm=.0076165,angle_rad=.13048,
                     curve_limit_mm=7.813,analytic_interior=True)
    if channel(row,ev['stage']):
        t.update(width_mm=14.15,tolerance_mm=.00805,angle_rad=.4,curve_limit_mm=14.,end_chord=True)
    if arc(row,ev['stage']):
        t.update(width_mm=8.571866000000002,tolerance_mm=.00485203,angle_rad=.4,curve_limit_mm=11.143426,end_chord=True)
    if ctx.get('profile_set')and profile(row,ev['stage']):
        t.update(tolerance_mm=.0009827,width_mm=2.704811000000001,angle_rad=.02315546027029467,curve_limit_mm=3.86788,
                 end_chord=True,conic=True,dense_chords=True,edge_grid=True)
    if ctx.get('notch_set')and notch(row,ev['stage']):
        t.update(tolerance_mm=.0009861,width_mm=5.91,angle_rad=.0201,curve_limit_mm=10.2243,end_chord=True,dense_chords=True)
    if ctx.get('edge_set')and edge_match(row,ev['stage']):
        t.update(tolerance_mm=.0009991,width_mm=3.033347,angle_rad=.024384,curve_limit_mm=4.337686,
                 end_chord=True,dense_chords=True,edge_grid=True)
        if row['kind'] in _ISLAND_STAGES or row['kind'] in _MULTI_STAGES:
            t.update(width_mm=2.749605,angle_rad=.02435,curve_limit_mm=3.931935,aligned_caps=True)
            if ctx.get('cycle_segments') or ctx.get('mixed_finish'):
                t['inherited_plate_facets']=_inherited_plate(ctx,nx,op)
                t.update(angle_rad=.022768,axial_strips=True,split_seams=True,analytic_interior=True,conic=True,chamfer=True)
    if ctx.get('mixed_set')and mixed_match(row,ev['stage']):
        t.update(tolerance_mm=.0009874,width_mm=3.125118,angle_rad=.02387,curve_limit_mm=4.468919,mixed_pockets=True,
                 end_chord=True,dense_chords=True,edge_grid=True)
    if ctx.get('axial_set')and axial_match(row,ev['stage']):
        t.update(tolerance_mm=.0009991,width_mm=4.282038,angle_rad=.0213626,curve_limit_mm=6.037674,
                 end_chord=True,dense_chords=True,edge_grid=True,axial_strips=True)
    if ctx.get('split_set') and split_match(row,ev['stage']):
        t.update(tolerance_mm=.0009963,width_mm=4.277056000000002,angle_rad=.024369,curve_limit_mm=4.773328,
                 end_chord=True,dense_chords=True,edge_grid=True,axial_strips=True,aligned_caps=True,split_seams=True)
    if ctx.get('inclined_set') and inclined_match(row,ev['stage']):
        t.update(tolerance_mm=0.0049963,width_mm=3.7183529,angle_rad=0.114777,curve_limit_mm=7.733424,
                 end_chord=True,dense_chords=True,edge_grid=True,axial_strips=True,analytic_interior=True,oblique=True)
    if ctx.get('bore_group') and bore_match(row,ev['stage']):
        t.update(tolerance_mm=.0049912,width_mm=4.436516000000001,angle_rad=.074821,curve_limit_mm=5.67874,
                 end_chord=True,dense_chords=True,edge_grid=True,axial_strips=True,aligned_caps=True,
                 split_seams=True,bore_strips=True)
    if ctx.get('annular_set') and annular_match(row,ev['stage']):
        t.update(tolerance_mm=.0048694,width_mm=5.505854,angle_rad=.074902,curve_limit_mm=8.142696,
                 end_chord=True,dense_chords=True,edge_grid=True,axial_strips=True,aligned_caps=True,
                 split_seams=True,analytic_interior=True,conic=True,chamfer=True)
    if ctx.get('transition_set') and transition_match(row,ev['stage']):
        t.update(tolerance_mm=.0009963,width_mm=2.836369,angle_rad=.049877,curve_limit_mm=3.970917,
                 end_chord=True,dense_chords=True,edge_grid=True,axial_strips=True,analytic_interior=True,oblique=True)
    if ctx.get('tilt_set') and tilt_match(row,ev['stage']):
        t.update(tolerance_mm=.0008587,width_mm=3.548157,angle_rad=.028333,curve_limit_mm=5.021192,
                 end_chord=True,dense_chords=True,edge_grid=True,axial_strips=True,analytic_interior=True,oblique=True,tilted_caps=True)
    if ctx.get('blend_set') and blend_match(row,ev['stage']):
        t.update(tolerance_mm=.0009963,width_mm=2.306331,angle_rad=.048876,curve_limit_mm=3.228863,
                 end_chord=True,dense_chords=True,edge_grid=True,axial_strips=True,analytic_interior=True,oblique=True,crossing=True)
    t['prior_models_at_start']=ctx['reopened_floor']['prior_models_at_start'] if resume else ctx['fan_prior_models']
    stem=op.Name+('_trial' if transient else '_fan')
    dest=folder/(stem+'.json')
    number=0
    while dest.exists():
        number+=1
        dest=folder/(stem+'_'+str(number)+'.json')
    def save():
        dest.write_text(json.dumps(t,ensure_ascii=False,indent=1,allow_nan=False),'utf8')
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'Condition batch CAM mesh for original planar operation')
    try:
        try:
            exterior_first=(ctx.get('exterior_specs') and ctx.get('arc_family') and
                arc(row,ev['stage']) and not baseline and
                all(nx.UF.UFSession.GetUFSession().Obj.AskTypeAndSubtype(k)[1]==3 for k in before))
            if transient and (exterior_first or (t.get('bore_strips') and before==[] and not baseline)):
                if desired not in ((.005,.01) if exterior_first else (.005,)):raise ValueError('unexpected initial mesh tolerance')
                direction=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
                builder=setup.CreatePreprocessGeometryBuilder()
                try:
                    builder.TriangleTolerance=desired
                    builder.FixedVector=direction
                    builder.Create(body,desired,direction)
                    builder.Commit()
                finally:builder.Destroy()
                if len(states())!=1:raise ValueError('missing NX initial floor facets')
            check_models=models() if transient and exterior_first else before
            tag=prepare(setup,part,body,nx,t)
        except Exception as error:
            t['not_applied']=type(error).__name__+': '+str(error)[:320]
            save()
        else:
            t['checked_mesh']=fingerprint(fac,tag)
            save()
            try:
                yield t
                g=ev['gouge']
                t['codes']=g['diagnostics']['codes']
                t['counts']=[int(a)for a in re.findall(r'(\d+) (?:total number of triangles|degenerated triangles)',g['diagnostics']['raw_text'])]
                t['same_mesh_count']=len(t['counts'])==2 and t['counts'][0]==_mesh_count(t,type(op).__name__)
                assert fac.IsModelUpToDate(tag) and fac.AskSolidOfModel(tag)==body.Tag
                assert fac.AskNFacetsInModel(tag)==t['n']
                assert t['checked_mesh']==fingerprint(fac,tag)
                if models()!=check_models:raise RuntimeError('unexpected cache ownership')
                t['cache']='undo_before_generation' if transient else 'retained_checked_batch_mesh'
                revert=transient
            finally:save()
    finally:
        if revert:s.UndoToMark(mark,None)
        s.DeleteUndoMark(mark,None)
        t['defaults_restored']=info(fac.AskDefaultParameters())==old
        if revert:
            t['cache_restored']=models()==before and states()==baseline
            if 'input_mesh'in t and baseline:
                t['cache_restored']=t['cache_restored'] and fingerprint(fac,next(iter(baseline)))==t['input_mesh']
        save()
        if not t['defaults_restored'] or (revert and not t['cache_restored']):
            raise RuntimeError('mesh restoration failed')
    if not t['readback']:
        yield None
        return
    import WorkbenchMaterial as mat
    path=dest.with_suffix('.cls')
    setup.OutputClsf([op],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
    t['export_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    t['path_valid']=bool(mat.valid_path(op))
    t['same_clsf']=t['export_sha256']==ev['clsf_sha256']
    result=op.GougeCheckResults
    try:
        t['after_restore']=dict(status=str(result.GougeCheckStatus),gouges=int(result.NumberGouges),
                              holder_collisions=int(result.NumberHolderCollisions))
    finally:result.Dispose()
    t['status_persisted']=t['after_restore']==dict(status=g['native_status'],gouges=g['gouges'],holder_collisions=g['holder_collisions'])
    t['clsf_sha256']=ev['clsf_sha256']
    save()
    if not transient and not t['status_persisted']:raise RuntimeError('lost native check status')
    if not (g['gouges'] or g['holder_collisions']) and not (t['path_valid'] and t['same_clsf']):
        raise RuntimeError('path changed during mesh verification')
    if transient and not t['same_mesh_count']:raise ValueError('unexpected triangle count')
    ev['planar_trial' if transient else 'planar_fan']=dict(readback=True,defaults_restored=True,evidence=dest.name,
        sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),same_mesh_count=t['same_mesh_count'])

def require_status(record,operations):
    """Read only. Verify native results on both sides of save and reopen."""
    entries=[e for row in record['rows']for st in row['native']for e in st['attempts'] if e.get('retained')]
    entries.extend(e for e in record.get('csv_frame',{}).get('steps',[]) if e.get('retained') and e.get('planar_trial'))
    if not any(e.get('planar_fan') or e.get('planar_trial')for e in entries):return
    if not any(e.get('planar_fan')for e in entries):raise ValueError('未完成保存后的原工序复查')
    for entry in entries:
        name=entry['name']
        expected=entry['gouge']
        data=operations[name].GougeCheckResults
        try:
            current=(str(data.GougeCheckStatus),int(data.NumberGouges),int(data.NumberHolderCollisions))
        finally:data.Dispose()
        if current!=(expected['native_status'],expected['gouges'],expected['holder_collisions']):
            raise ValueError('原工序的检查状态已改变 '+name)

def verify_evidence(folder,a,*,trial=False):
    """Link the retained path, primary log and mesh readback before 3D replay."""
    mesh=a['planar_trial' if trial else 'planar_fan']
    k=a['name']
    csv_planar=(a.get('feature')=='EXTERIOR' and a.get('source',{}).get('process_type')=='103'
                and a.get('nx_type')=='PlanarMilling' and a.get('source',{}).get('native_sha256')==_SOURCE)
    if not re.fullmatch(r'CV_01_0[23]' if csv_planar else r'SRC_[0-9_]+',k) or not re.fullmatch(re.escape(k)+('_trial' if trial else '_fan')+r'(?:_[1-9][0-9]*)?\.json',mesh['evidence']):
        raise ValueError('网格回执名不匹配')
    path=folder/mesh['evidence']
    buf=path.read_bytes()
    if (hashlib.sha256(buf).hexdigest()!=mesh['sha256'] or
            hashlib.sha256(path.with_suffix('.cls').read_bytes()).hexdigest()!=a['clsf_sha256']):
        raise ValueError('平面网格或刀位已改变')
    note=json.loads(buf)
    g=a['gouge']
    counts=[int(n)for n in re.findall(r'(\d+) (?:total number of triangles|degenerated triangles)',g['diagnostics']['raw_text'])]
    expected_cache='undo_before_generation' if trial else 'retained_checked_batch_mesh'
    if trial:
        if note.get('cache_restored') is not True:raise ValueError('未恢复刀路生成的原始网格')
    elif (note.get('status_persisted') is not True or
          note['after_restore']!=dict(status=g['native_status'],gouges=g['gouges'],holder_collisions=g['holder_collisions'])):
        raise ValueError('未保留检查状态')
    if (not all(mesh.get(key) is True for key in ('readback','defaults_restored','same_mesh_count')) or
        not all(note.get(key) is True for key in ('readback','defaults_restored','same_mesh_count','path_valid','same_clsf')) or
        note.get('transient') is not trial or note['prior_models_at_start']!=[] or note['cache']!=expected_cache or
        note['operation']!=k or note['export_sha256']!=a['clsf_sha256'] or note['clsf_sha256']!=a['clsf_sha256'] or
        note['proposal']['remaining'] or not note['proposal']['changes'] or len(counts)!=2 or _mesh_count(note,a.get('nx_type'))!=counts[0] or
        note['counts']!=counts or note['codes']!=g['diagnostics']['codes']):
        raise ValueError('平面网格或原工序回读未核实')
    return note

def compare_checks(previous,current):
    def counts(g):
        return re.findall(r'(\d+) (?:total number of triangles|degenerated triangles)',g['diagnostics']['raw_text'])
    return (current['completed'] and current['diagnostics']['execution_observed'] and
            current['diagnostics']['codes']==previous['diagnostics']['codes'] and
            counts(current)==counts(previous) and len(counts(current))==2 and
            all(current[k]==previous[k]for k in ('native_status','gouges','holder_collisions','check_scope','stock_policy')))

def verify_repeat(folder,entry):
    verify_evidence(folder,entry,trial=True)
    key=entry['name']
    data=(folder/'mesh_repeat'/'checks.json').read_bytes()
    if (hashlib.sha256(data).hexdigest()!=entry['planar_trial']['repeat_sha256'] or
            not compare_checks(entry['gouge'],json.loads(data)[key])):
        raise ValueError('复查记录不一致 '+key)
    for phase in ('before','after'):
        if hashlib.sha256((folder/'mesh_repeat'/(key+'_'+phase+'.cls')).read_bytes()).hexdigest()!=entry['clsf_sha256']:
            raise ValueError('复查刀位不一致 '+key)


def _same_recipe_counts(a,ev1,b,ev2):
    # SurfaceContour also includes the 12 triangles of the virtual plate
    # in these checked copies. Verify each native scope and both logs exactly.
    def checked(note,ev):
        cls=ev.get('nx_type')
        if cls not in ('PlanarMilling','SurfaceContour'):return False
        count=_mesh_count(note,cls)
        return (note['counts']==[count,0]and note.get('same_mesh_count')is True
                and note['codes']==[]and note['n']>0)
    return a['n']==b['n']and checked(a,ev1) and checked(b,ev2)

def persist(nx,folder,path,record,plan):
    """Recheck originally scoped paths with generation finished. Never rerun TPG.
    A fresh open prevents the diagnostic mesh from changing later operations.
    """
    jobs=[(r,e) for r in record['rows']for a in r['native']for e in a['attempts']
          if e.get('retained') and e.get('planar_trial')]
    for e in record.get('csv_frame',{}).get('steps',[]):
        if not e.get('retained') or not e.get('planar_trial'):continue
        item,=[r for r in plan['process_lookup']['items'] if r['feature_id']==e['feature']]
        if not jobs or not arc_family(record['rows']) or not arc(item,e['source']) or e.get('nx_type')!='PlanarMilling':
            raise ValueError('未验证的外形网格或工序类型')
        # Only append to an existing P4 group. Nested repeat evidence stays on the CSV step.
        jobs.append((item,dict(e,stage=e['source'])))
    if not jobs:return
    import WorkbenchGouge as gx,WorkbenchMaterial as mat
    from pathlib import Path
    s=nx.Session.GetSession()
    uf=nx.UF.UFSession.GetUFSession()
    if (not __debug__ or not s.IsBatch or s.Parts.Work is not None or
            path.resolve()!=(folder/'P4_TEST.prt').resolve() or path.is_symlink()):
        raise RuntimeError('only the closed batch copy may be checked')
    entire=all_regions(folder,record['rows'],plan)
    shared=channel_family(entire)and all(channel(r,e['stage'])for r,e in jobs)
    shared=shared or (arc_family(entire) and all(arc(r,e['stage'])for r,e in jobs))
    shared=shared or (profile_set(entire)and all(profile(r,e['stage'])for r,e in jobs))
    shared=shared or (notch_set(entire)and all(notch(r,e['stage'])for r,e in jobs))
    shared=shared or ((edge_set(entire)or island_set(entire))and all(edge_match(r,e['stage'])for r,e in jobs))
    shared=shared or (mixed_set(entire)and all(mixed_match(r,e['stage'])for r,e in jobs))
    shared=shared or (inclined_set(entire)and all(inclined_match(r,e['stage'])for r,e in jobs))
    shared=shared or (blend_set(entire)and all(blend_match(r,e['stage'])for r,e in jobs))
    shared=shared or (tilt_set(entire)and all(tilt_match(r,e['stage'])for r,e in jobs))
    shared=shared or (transition_set(entire)and all(transition_match(r,e['stage'])for r,e in jobs))
    shared=shared or (annular_set(entire)and all(annular_match(r,e['stage'])for r,e in jobs))
    shared=shared or (bore_group(entire)and all(bore_match(r,e['stage'])for r,e in jobs))
    shared=shared or (split_set(entire)and all(split_match(r,e['stage'])for r,e in jobs))
    shared=shared or (axial_set(entire)and all(axial_match(r,e['stage'])for r,e in jobs))
    if not shared and len({r['feature_id']for r,e in jobs})!=1:raise ValueError('unexpected mesh group')
    for row,entry in jobs:verify_evidence(folder,entry,trial=True)
    proof=folder/'mesh_repeat'
    proof.mkdir()
    def save():
        (proof/'checks.json').write_text(json.dumps(results,indent=1,ensure_ascii=False,allow_nan=False),'utf8')
    results={}
    part,st=s.Parts.OpenBaseDisplay(str(path));st.Dispose()
    try:
        if Path(part.FullPath).resolve()!=path.resolve():raise ValueError('unexpected part')
        if not s.IsCamSessionInitialized():s.CreateCamSession()
        setup=part.CAMSetup
        ops={o.Name:o for o in setup.CAMOperationCollection}
        if set(ops)!=set(record['operations']):raise ValueError('operation mismatch')
        bounds=plan['config']['setup_binding']['body']['bounds']
        body,=[b for b in part.Bodies if b.IsSolidBody and len(b.GetFaces())==len(plan['analysis']['faces']) and
               max(abs(x-y)for x,y in zip(uf.ModlGeneral.AskBoundingBox(b.Tag),bounds))<.001]
        ctx=dict(body=body,part=part,setup=setup,cfg=plan['config'])
        ctx['part_families']=entire
        from WorkbenchCsvReam import mixed_row
        ctx['mixed_finish']=any(mixed_row(item) for item in plan['process_lookup']['items'])
        record_at_start(ctx,nx,record['rows'])
        verify_owner(ctx,nx,record,plan)
        lead,first=jobs[0]
        if not ((ctx.get('blend_set')and blend_match(lead,first['stage']))or(ctx.get('tilt_set')and tilt_match(lead,first['stage']))or(ctx.get('transition_set')and transition_match(lead,first['stage']))or(ctx.get('annular_set')and annular_match(lead,first['stage']))or(ctx.get('bore_group')and bore_match(lead,first['stage']))or(ctx.get('inclined_set')and inclined_match(lead,first['stage']))or(ctx.get('split_set')and split_match(lead,first['stage']))or(ctx.get('axial_set')and axial_match(lead,first['stage']))or(ctx.get('mixed_set')and mixed_match(lead,first['stage']))or(ctx.get('edge_set')and edge_match(lead,first['stage']))or(ctx.get('notch_set')and notch(lead,first['stage']))or policy(lead,first['stage'])or(ctx.get('profile_set')and profile(lead,first['stage']))):raise ValueError('unqualified checked path')
        initial=verify_evidence(folder,first,trial=True)
        tol=float(initial['prior_mesh'][0]['params']['SurfaceDistTolerance'])
        minimum=.0009963 if ctx.get('blend_set')and blend_match(lead,first['stage'])else .0008587 if ctx.get('tilt_set')and tilt_match(lead,first['stage'])else .0009963 if ctx.get('transition_set')and transition_match(lead,first['stage'])else .0048694 if ctx.get('annular_set')and annular_match(lead,first['stage'])else .0049912 if ctx.get('bore_group')and bore_match(lead,first['stage'])else .0049963 if ctx.get('inclined_set')and inclined_match(lead,first['stage'])else .0009963 if ctx.get('split_set')and split_match(lead,first['stage'])else .0009991 if ctx.get('axial_set')and axial_match(lead,first['stage'])else .0009874 if ctx.get('mixed_set')and mixed_match(lead,first['stage'])else .0009991 if ctx.get('edge_set')and edge_match(lead,first['stage'])else .0009861 if ctx.get('notch_set')and notch(lead,first['stage'])else .0009827 if ctx.get('profile_set')and profile(lead,first['stage'])else .00485203 if arc(lead,first['stage'])else .0092
        if not math.isfinite(tol) or not minimum<=tol<=.01:raise ValueError('prior mesh tolerance')
        if not ctx.get('reopened_floor'):
            direction=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
            b=setup.CreatePreprocessGeometryBuilder()
            try:
                b.TriangleTolerance=tol
                b.FixedVector=direction
                b.Create(body,tol,direction)
                b.Commit()
            finally:b.Destroy()
        def export(op,e,key):
            dest=proof/(op.Name+'_'+key+'.cls')
            setup.OutputClsf([op],'CLSF_STANDARD',str(dest),nx.CAM.CAMSetup.OutputUnits.Metric)
            if not mat.valid_path(op) or hashlib.sha256(dest.read_bytes()).hexdigest()!=e['clsf_sha256']:
                raise ValueError('recheck path changed '+op.Name)
        def check(e):
            op=ops[e['name']]
            export(op,e,'before')
            g=gx.checked_operation(setup,op,nx,holder=True,legacy_user_stock=False)
            results[op.Name]=g
            save()
            previous=e['gouge']
            if not compare_checks(previous,g):
                raise ValueError('复查的原生结果不同 '+op.Name)
            export(op,e,'after')
            return g
        entry=dict(first)
        with prepared(ctx,nx,lead,entry,ops[first['name']],folder) as state:
            if not state:raise ValueError('mesh could not be reconstructed')
            entry['gouge']=check(first)
        first['planar_fan']=entry['planar_fan']
        verify_evidence(folder,first)
        for r,e in jobs[1:]:
            if shared:
                candidate=verify_evidence(folder,e,trial=True)
                if initial.get('crossing')!=candidate.get('crossing')or initial.get('tilted_caps')!=candidate.get('tilted_caps')or initial.get('chamfer')!=candidate.get('chamfer')or initial.get('bore_strips')!=candidate.get('bore_strips')or initial.get('oblique')!=candidate.get('oblique')or initial.get('split_seams')!=candidate.get('split_seams')or initial.get('axial_strips')!=candidate.get('axial_strips')or initial.get('mixed_pockets')!=candidate.get('mixed_pockets')or initial.get('aligned_caps')!=candidate.get('aligned_caps')or initial.get('edge_grid')!=candidate.get('edge_grid')or initial.get('dense_chords')!=candidate.get('dense_chords')or initial.get('conic')!=candidate.get('conic') or initial.get('end_chord')!=candidate.get('end_chord'):raise ValueError('mismatched edge policy')
                if not _same_recipe_counts(initial,first,candidate,e):
                    raise ValueError('unexpected native scope for shared mesh')
                for key in ('tolerance_mm','width_mm','angle_rad','curve_limit_mm','params','n'):
                    if initial[key]!=candidate[key]:raise ValueError('mismatched planar check recipe '+key)
                if candidate['checked_mesh']!=initial['checked_mesh']:raise ValueError('different transient meshes')
            elif e['stage']['subtype']!='CONTOUR_PROFILE':raise ValueError('unexpected profile')
            check(e)
            if fingerprint(uf.Facet,state['current'][0][0])!=state['checked_mesh']:raise ValueError('mesh changed')
        repeat=hashlib.sha256((proof/'checks.json').read_bytes()).hexdigest()
        for _,entry in jobs:
            entry['planar_trial']['repeat_sha256']=repeat
            verify_repeat(folder,entry)
        require_status(record,ops)
        saved=part.Save(nx.BasePart.SaveComponents.FalseValue,nx.BasePart.CloseAfterSave.FalseValue)
        try:
            if saved.NumberUnsavedParts:raise ValueError('检查状态保存失败')
        finally:saved.Dispose()
        record['status']='REVIEW'
        out=folder/'stages.json'
        tmp=out.with_suffix('.tmp')
        tmp.write_text(json.dumps(record,ensure_ascii=False),'utf8')
        tmp.replace(out)
    finally:
        part.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
