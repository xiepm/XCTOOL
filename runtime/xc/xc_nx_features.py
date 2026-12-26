"""Read-only NX CAM recognition for a selected metric work body.
Every face is validated while the transient builder is alive. CAMFeature tags
are never reused after rollback. Returned face tags are current-session only.
"""
MODES=('Parametric','Legacy','Generic','Identify')


AXES={'+Z':(0,0,1),'-Z':(0,0,-1),'+X':(1,0,0),'-X':(-1,0,0),'+Y':(0,1,0),'-Y':(0,-1,0)}


def native_parameters(feature,nx):
    """Copy values before builder destruction. No NX wrappers or transient tags escape."""
    import math
    result=dict(values={},errors=[])
    try:
        choices=nx.CAM.CAMAttribute.ValueType
        for attr in feature.Attributes:
            name=str(attr.Name)
            if not (name in ('X_POSITION','Y_POSITION','Z_POSITION','ANGLE','DEPTH','WIDTH','LENGTH',
                    'RADIUS','BOTTOM_RADIUS','DIAMETER','THREAD_MAJOR_DIAMETER','THREAD_MINOR_DIAMETER',
                    'THREAD_PITCH','THREAD_LENGTH','THREAD_ANGLE','X_ORIENTATION_D','Y_ORIENTATION_D',
                    'Z_ORIENTATION_D','X_ORIENTATION_L','Y_ORIENTATION_L','Z_ORIENTATION_L')
                    or name.rpartition('_')[0] in ('DIAMETER','DEPTH','WIDTH','LENGTH','RADIUS','ANGLE')
                    and name.rpartition('_')[2].isdigit()):continue
            try:
                key=next(k for k in ('Integer','Double','String','Bool','Point3','Vector3')
                         if getattr(choices,k,None)==attr.Type)
                v=getattr(attr,'Get'+key+'Value')()
                if key in ('Point3','Vector3'):v=[float(v.X),float(v.Y),float(v.Z)]
                if not all(math.isfinite(x) for x in (v if isinstance(v,list) else [v]) if isinstance(x,float)):
                    raise ValueError('non-finite number')
                if name in result['values']:raise ValueError('duplicate attribute')
                result['values'][name]=v
            except (nx.NXException,RuntimeError,ValueError,TypeError,AttributeError,StopIteration) as exc:
                result['values'].pop(name,None)
                result['errors'].append(name+': '+str(exc))
    except (nx.NXException,RuntimeError,ValueError,TypeError,AttributeError) as exc:
        result['errors'].append(str(exc))
    return result


def recognize(part,body,axis='+Z',*,only_types=None):
    import math
    if isinstance(axis,tuple) and len(axis)==3 and only_types and all(isinstance(x,(int,float)) and math.isfinite(x) for x in axis) and abs(math.hypot(*axis)-1)<1e-8:
        vector=axis
    elif isinstance(axis,str) and axis in AXES:vector=AXES[axis]
    else:raise ValueError('需要有效的 NX 识别方向')
    import NXOpen as nx
    import NXOpen.CAM
    s=nx.Session.GetSession()
    if int(body.OwningPart.Tag)!=int(part.Tag) or int(part.Tag)!=int(s.Parts.Work.Tag):
        raise ValueError('NX 识别需要当前工作部件中的目标实体')
    setup=part.CAMSetup
    result=dict(status='unavailable',registered=[],types=[],model_types=[],modes=[],features=[],
                direction=list(vector),manual_included=False)
    if not setup or not hasattr(setup,'CreateFeatureRecognitionBuilder'):return result
    allowed={int(f.Tag) for f in body.GetFaces()}
    def state():
        return (sorted(int(f.Tag) for f in part.CAMFeatures),sorted(int(o.Tag) for o in setup.CAMOperationCollection),
                sorted(int(f.Tag) for f in body.GetFaces()))
    before=state()
    rb=nx.CAM.FeatureRecognitionBuilder
    seen={}
    mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC 读取加工特征')
    try:
        direction=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(*map(float,vector)),
                                                nx.SmartObject.UpdateOption.WithinModeling)
        for mode in (('Parametric',) if only_types is not None else MODES):
            run=dict(mode=mode,status='pending',found=0,requested=[])
            result['modes'].append(run)
            try:
                b=setup.CreateFeatureRecognitionBuilder(nx.CAM.CAMObject.Null)
                try:
                    b.RecognitionType=getattr(rb.RecognitionEnum,mode)
                    b.GeometrySearchType=rb.GeometrySearch.Selected
                    b.SetSearchGeometry([body])
                    b.AssignColor=False
                    b.MapFeatures=False
                    b.IgnoreExistingFeatures=True
                    b.IgnoreWarnings=False
                    registered=list(b.GetRegisteredFeatureTypes())
                    model=list(b.GetModelingFeatureTypes())
                    if mode=='Parametric':result['registered']=registered
                    result['types']=list(dict.fromkeys(result['types']+registered))
                    result['model_types']=list(dict.fromkeys(result['model_types']+model))
                    types=list(dict.fromkeys(model if mode=='Identify' else registered))
                    if only_types is not None:
                        types=[t for t in types if t in only_types]
                    run['requested']=types
                    if not types:
                        run['status']='no_types'
                        continue
                    b.SetMachiningAccessDirection([direction],0.01)
                    b.SetFeatureTypes(types)
                    for f in b.FindFeatures():
                        tags=tuple(sorted({int(face.Tag) for face in f.GetFaces()}))
                        run['found']+=1
                        if not tags or not set(tags)<=allowed:
                            run.setdefault('rejected',[]).append(dict(type=str(f.Type),faces=list(tags)))
                            continue
                        if tags not in seen:
                            seen[tags]=dict(face_tags=list(tags),observations=[])
                        obs=dict(mode=mode,type=str(f.Type),display=str(f.TypeDisplayName))
                        if mode=='Parametric':obs['parameters']=native_parameters(f,nx)
                        seen[tags]['observations'].append(obs)
                    run['status']='ok' if not run.get('rejected') else 'review'
                finally:b.Destroy()
            except (nx.NXException,RuntimeError,ValueError,AttributeError) as e:
                run.update(status='error',error=str(e),error_code=getattr(e,'ErrorCode',None))
    finally:
        s.UndoToMark(mark,None)
        s.DeleteUndoMark(mark,None)
        if state()!=before:raise ValueError('NX 识别后 CAM 或实体面集合变化，停止规划')
    result['features']=list(seen.values())
    result['status']='ok' if all(m['status'] in ('ok','no_types') for m in result['modes']) else 'review'
    result['restored']=True
    return result


def _retry_parametric(part,body,axis,result):
    """NX may fail a mixed rule list with code 68. Require complete coverage on retry."""
    modes=result.get('modes',[])
    if not (result.get('restored') and modes and modes[0].get('error_code')==68 and
            modes[0]['mode']=='Parametric' and len(modes[0]['requested'])>1):return result
    requested=modes[0]['requested']
    parts=[requested]
    retries=[]
    collected=[]
    while parts:
        group=parts.pop()
        if len(group)==1:return result
        for batch in (group[:len(group)//2],group[len(group)//2:]):
            sub=recognize(part,body,axis,only_types=set(batch))
            run=sub['modes'][0]
            if not sub.get('restored') or set(run['requested'])!=set(batch):return result
            if run.get('error_code')==68:
                parts.append(batch)
            elif run['status']=='ok':
                retries.append(run)
                collected.extend(sub['features'])
            else:return result
    if sorted(t for retry in retries for t in retry['requested'])!=sorted(requested):return result
    merged={}
    for feature in result['features']+collected:
        key=tuple(sorted(feature['face_tags']))
        item=merged.setdefault(key,dict(feature,observations=[]))
        for obs in feature['observations']:
            if obs not in item['observations']:item['observations'].append(obs)
    result['features']=list(merged.values())
    modes[0]=dict(mode='Parametric',requested=requested,status='ok',first_failure=modes[0],retry_groups=retries,
                  found=sum(t['found'] for t in retries))
    if all(t['status'] in ('ok','no_types') for t in modes):result['status']='ok'
    return result


def scan(part,body,*,prismatic=False):
    options={}
    if prismatic:
        options['only_types']={'STEP1HOLE','STEP2HOLE','STEP1POCKET','STEP2POCKET','HOLE_ROUND_INTERRUPTED_STRAIGHT'}
    primary=_retry_parametric(part,body,'+Z',recognize(part,body,**options))
    if primary['status']=='unavailable':return primary
    # Side and underside findings cannot authorize a +Z operation.
    # Keep raw detections, including repeated matches across orientations.
    other=primary['other_directions']={}
    for axis in AXES:
        if axis=='+Z':continue
        r=_retry_parametric(part,body,axis,recognize(part,body,axis,**options))
        other[axis]={k:r[k] for k in ('direction','modes','status','features','restored')}
        if r['status']!='ok':primary['status']='review'
    if prismatic:return dict(primary,additional_queries=[])
    return alternative_types(part,body,primary)


def link(report,items):
    # Many distinct type names and modeling names can refer to one face set.
    # Keep all provenance. A partial overlap never authorizes a second operation.
    for feat in report['features']:
        tags=set(feat['face_tags'])
        exact=[it for it in items if tags==set(it['face_tags'])]
        subset=[it for it in items if tags<set(it['face_tags']) and
                set(it.get('descriptor',{}).get('seed_face_tags',[]))<=tags]
        overlap=[it['feature_id'] for it in items if tags.intersection(it['face_tags'])]
        chosen=exact or subset
        feat['overlaps']=overlap
        if len(chosen)==1:
            item=chosen[0]
            feat.update(link='exact' if exact else 'contained',feature_id=item['feature_id'])
            item.setdefault('nx_features',[]).append(dict(face_tags=feat['face_tags'],observations=feat['observations']))
        else:
            feat['link']='conflict' if overlap else 'unassigned'
    return report


def symbolic_threads(part,body):
    import NXOpen.Features
    nx=NXOpen
    allowed={int(f.Tag) for f in body.GetFaces()}
    records=[]
    for f in part.Features:
        if f.FeatureType!='SYMBOLIC_THREAD' or f.Suppressed:continue
        try:
            b=part.Features.CreateThreadBuilder(f)
            try:
                tag=int(b.CylindricalFace.Value.Tag)
                if tag not in allowed:continue
                hand=nx.Features.ThreadBuilder.Handedness
                direction='right' if b.ThreadHandedness==hand.RightHand else 'left' if b.ThreadHandedness==hand.LeftHand else 'unknown'
                records.append(dict(face_tag=tag,feature_tag=int(f.Tag),major_mm=b.MajorDiameterExp.Value,
                    minor_mm=b.MinorDiameterExp.Value,pitch_mm=b.PitchExp.Value,pilot_mm=b.TapDrillDiameterExp.Value,
                    thread_depth_mm=b.ThreadLength.Value,angle_deg=b.AngleExp.Value,hand=direction))
            finally:b.Destroy()
        except (nx.NXException,AttributeError,ValueError) as e:
            records.append(dict(feature_tag=int(f.Tag),error=str(e)))
    return records


def missing_model_faces(part,body,report):
    """Keep modeling history separate from CAM hits, including absorbed names.
    A face outside the work body or a duplicate name is never usable evidence.
    """
    import NXOpen
    found={o['type'] for probe in [report,*report.get('other_directions',{}).values()]
           for g in probe['features'] for o in g['observations'] if o['mode']=='Identify'}
    missing=set(report['model_types'])-found
    if not missing:return []
    allowed={int(f.Tag) for f in body.GetFaces()}
    threads={t['feature_tag']:t['face_tag'] for t in report.get('threads',[]) if t.get('face_tag')}
    by_name={}
    for ft in part.Features:
        # NX returns uppercase CAM labels even for mixed-case history names.
        # Compare the complete name and reject collisions, even for an exact match.
        label=(ft.Name or '').upper().replace('.', '_')
        if label in missing and not ft.Suppressed:by_name.setdefault(label,[]).append(ft)
    rows=[]
    for name in sorted(missing):
        candidates=by_name.get(name,[])
        row=dict(name=name,status='not_found' if not candidates else 'ambiguous',face_tags=[])
        rows.append(row)
        if len(candidates)!=1:continue
        ft=candidates[0]
        row.update(feature_tag=int(ft.Tag),feature_type=str(ft.FeatureType),model_source_name=ft.Name)
        try:
            if int(ft.Tag) in threads:
                tags={threads[int(ft.Tag)]}
                source='symbolic_thread'
            else:
                tags={int(f.Tag) for f in ft.GetFaces()}
                source='feature_faces'
            if tags and tags<=allowed:row.update(status=source,face_tags=sorted(tags))
            else:row['status']='no_current_faces' if not tags else 'different_body'
        except (NXOpen.NXException,RuntimeError,AttributeError,ValueError) as e:
            row.update(status='unavailable',error=str(e))
    return rows


def attach_round_boss(group,items,analysis):
    # A boss top may share its wall with the enclosing floor or groove.
    # Keep the top as the seed and require the same exterior cylinder.
    tags=set(group['face_tags'])
    by_tag={f['tag']:f for f in analysis['faces']}
    candidates=[i for i in items if i['kind']=='circular_boss_top' and
                set(i['descriptor']['seed_face_tags'])<tags]
    if len(candidates)!=1 or len(tags)!=2:return
    item=candidates[0];d=item['descriptor']
    top=by_tag[d['seed_face_tags'][0]]
    wall=by_tag[next(iter(tags-{top['tag']}))]
    if not (wall['uf_type']==16 and wall['sense']==1 and abs(wall['direction'][2])>.999999 and
            abs(2*wall['radius']-d['width_mm'])<1.e-5 and
            abs(top['point'][2]-wall['bounds'][5])<1.e-5 and
            set(wall['edge_tags']) & set(top['edge_tags'])):return
    item['face_tags']=sorted(tags)
    d.update(side_face_tags=[wall['tag']],boss_height_mm=wall['bounds'][5]-wall['bounds'][2])

# NX suppresses alternate labels on shared faces when families compete.
# Focused passes are read-only; they never feed the machining queue.
ALTERNATIVES=(
    ('general',('POCKET_CLOSED','POCKET_OPEN','HOLE_FREE_SHAPED_STRAIGHT','SURFACE_PLANAR_ROUND')),
    ('profile',('POCKET_FREE_SHAPED_STRAIGHT',)),
    ('wire',('WEDM_OBROUND_STRAIGHT','WEDM_ROUND_STRAIGHT')),
)
def alternative_types(part,body,primary):
    runs=[]
    for axis,scan_result in [('+Z',primary),*primary.get('other_directions',{}).items()]:
        present={o['type'] for g in scan_result['features'] for o in g['observations'] if o['mode']=='Parametric'}
        groups=list(ALTERNATIVES) if axis=='+Z' else []
        if any(t.startswith('TURNING_GROOVE_') for t in present):
            groups.append(('turning',('TURNING_GROOVE_FACE','TURNING_GROOVE_ID','TURNING_GROOVE_OD')))
        for label,keys in groups:
            query=(set(keys)&set(primary['types']))-present
            if not query:continue
            result=recognize(part,body,axis,only_types=query)
            run=result['modes'][0]
            record=dict(axis=axis,group=label,status=result['status'],restored=result['restored'],
                        query=run,features=result['features'])
            if result['status']!='ok':primary['status']='review'
            for f in record['features']:
                f['coincident']=any(g['face_tags']==f['face_tags'] for g in scan_result['features'])
            runs.append(record)
    primary['additional_queries']=runs
    return primary


def native_evidence(report,items,a):
    """Bind unique type/region observations without creating duplicate operations."""
    faces={f['tag']:f for f in a['faces']}
    groups={}
    def add(axis,features,provenance):
        for group in features:
            tags=tuple(sorted(group['face_tags']))
            if not tags or not set(tags)<=faces.keys():raise ValueError('原生特征面集已经失效')
            key=(axis,tags)
            for obs in group['observations']:
                if obs['mode']=='Identify':continue
                if key not in groups:
                    boxes=[faces[t]['bounds'] for t in tags]
                    lo=[min(bb[i] for bb in boxes) for i in range(3)]
                    hi=[max(bb[i] for bb in boxes) for i in range(3,6)]
                    ids=[it['feature_id'] for it in items if set(it['face_tags'])==set(tags)]
                    kind=group.get('link','unassigned')
                    if axis!='+Z':ids=[];kind='other_setup'
                    elif len(ids)==1:kind='exact'
                    elif len(ids)>1:kind='conflict'
                    elif kind=='contained':ids=[group['feature_id']]
                    groups[key]=dict(axis=axis,face_tags=list(tags),types=[],sources=[],link=kind,
                                     feature_ids=ids,bounds_mm=lo+hi)
                g=groups[key]
                if obs['type'] not in g['types']:g['types'].append(obs['type'])
                if provenance not in g['sources']:g['sources'].append(provenance)
    add('+Z',report['features'],'all')
    for axis,obj in report.get('other_directions',{}).items():add(axis,obj['features'],'all')
    for run in report.get('additional_queries',[]):add(run['axis'],run['features'],run['group'])
    report['regions']=list(groups.values())
    return report

def inclined_queries(part,body,report,analysis):
    """Ask NX for the actual axes of closed inclined cylinders, in addition
    to the six main directions. No setup, WCS or operation is created."""
    import math
    scans=[]
    by_orientation={}
    for f in analysis['faces']:
        if f['uf_type']!=16 or f['sense']!=-1 or len(f['edge_tags'])!=2:continue
        if abs(abs(f['uv_bounds'][1]-f['uv_bounds'][0])-math.tau)>1e-6:continue
        v=f['direction']
        if max(map(abs,v))>=1.-1e-10:continue
        # Query each direction at most once. The physical axis is checked
        # again against the actual wall and the two entry/exit planes.
        for sign in (1,-1):
            axis=tuple(x*sign for x in v)
            by_orientation.setdefault(tuple(round(x,8) for x in axis),axis)
    for vector in by_orientation.values():
        keys={key for key in report['types'] if key.startswith(('STEP','HOLE_','POCKET_ROUND'))}
        if not keys:continue
        run=recognize(part,body,vector,only_types=keys)
        scans.append(dict(direction=run['direction'],status=run['status'],restored=run['restored'],
                          query=run['modes'][0],features=run['features']))
    report['inclined_queries']=scans
