"""Explicit per-cylinder tap chains in the existing XC automatic planner.

Session face tags are supplied only after a fresh native identity resolution.
The original tool record is preserved; its missing thread fields require an
explicit existing tap override. Other recognized holes retain their own method.
"""
import copy
import math
import xc_thread_persistence as persistence
import xc_pre_drill_solid as solid
import xc_hole_cycles as cycles
import xc_hole_tools as tools
import xc_tap_route as taps

def require(ok,message):
    if not ok:raise ValueError(message)

def number(v,label):
    require(type(v) in (int,float) and math.isfinite(v) and v>0,'Invalid '+label)
    return float(v)

def validate_config(c,operation=False):
    rows=c.get('hole_intents',[])
    require(type(rows) is list,'hole_intents must be a list')
    if not rows:return
    require(c['automatic'] and c['automatic_hole_method']=='mixed' and 'holes' in c['operations'],
            'Per-hole intent requires automatic mixed holes')
    require(c['tap'] is None and c['thread_mill'] is None and c['hole_strategy_profile'] is None and c.get('process_selection') is None,
            'Per-hole intent cannot silently replace a global thread/source profile')
    seen=set()
    for row in rows:
        require(type(row) is dict and set(row) in ({'face_tag','method','tap','pilot','tap_spindle_rpm'},{'face_tag','method','tap','pilot','tap_spindle_rpm','blind'}),'Incomplete per-hole intent')
        require(type(row['face_tag']) is int and row['face_tag']>0 and row['face_tag'] not in seen,'Duplicate or invalid thread face')
        seen.add(row['face_tag'])
        require(row['method']=='tap','Unqualified per-hole method')
        require(type(row['tap']) is dict,'Explicit tap intent required')
        pilot=row['pilot']
        require(type(pilot) is dict and set(pilot)=={'diameter_mm','spindle_rpm','feed_mm_min','peck_mm'},'Explicit pilot dimensions/feeds required')
        for k,v in pilot.items():number(v,'pilot '+k)
        number(row['tap_spindle_rpm'],'tap RPM')
        if 'blind' in row:
            require(type(row['blind']) is dict and set(row['blind'])=={'thread_length_mm','pilot_depth_mm','bottom_clearance_mm'},'Explicit blind thread depth and bottom clearance required')
            for k,v in row['blind'].items():number(v,'blind '+k)
        major=number(row['tap'].get('nominal_diameter_mm'),'thread diameter')
        minor=number(row['tap'].get('minor_diameter_mm'),'thread minor diameter')
        require(minor<=pilot['diameter_mm']<major,'Pilot must be between thread minor and major diameters')

def bind(rows,graph):
    by_face={}
    for f in graph['features']:
        if not f['id'].startswith('H_'):continue
        for tag in f['hole']['face_tags']:by_face.setdefault(tag,[]).append(f)
    result={}
    for row in rows:
        hits=by_face.get(row['face_tag'],[])
        require(len(hits)==1,'Thread face is missing, ambiguous or outside the selected body')
        feature=hits[0];h=feature['hole']
        require(len(h['segments'])==1,'Tap chain requires a complete single cylinder')
        if h['termination']=='blind':
            require('blind' in row,'Blind thread needs explicit thread length, full-diameter pilot depth and bottom clearance')
            require(len(h.get('bottom_face_tags',[]))==1,'Blind thread requires one verified flat bottom')
            blind_limits(row,h)
        else:
            require(h['termination']=='through' and 'blind' not in row,'Blind depth intent cannot be applied to a through hole')
        require(abs(h['segments'][0]['diameter']-row['tap']['nominal_diameter_mm'])<1e-6,'Thread intent differs from nominal model diameter')
        require(feature['id'] not in result,'Repeated thread hole')
        result[feature['id']]=copy.deepcopy(row)
    return result

def blind_limits(row,h,drill=None):
    """Depths measured positively from the real hole entry, never from stock top."""
    b=row['blind']
    thread=number(b['thread_length_mm'],'blind effective thread length')
    pilot=number(b['pilot_depth_mm'],'blind full-diameter pilot depth')
    gap=number(b['bottom_clearance_mm'],'blind bottom clearance')
    lead=number(row['tap'].get('lead_length_mm'),'tap lead')
    require(thread+lead+gap<=pilot+1.e-9,'Blind tap tip plus clearance exceeds full-diameter pilot depth')
    require(pilot+gap<=h['depth']+1.e-9,'Blind pilot depth plus clearance exceeds model depth')
    r=dict(model_depth_mm=h['depth'],thread_length_mm=thread,pilot_depth_mm=pilot,
           tap_tip_depth_mm=thread+lead,bottom_clearance_mm=gap)
    if drill is not None:
        tip=cycles.tip_extension(drill)
        require(pilot+tip+gap<=h['depth']+1.e-9,'Blind drill tip plus clearance exceeds model bottom')
        r.update(drill_tip_length_mm=tip,drill_tip_depth_mm=pilot+tip)
    return r


def plan(feature,row,c,index,reach):
    h=feature['hole'];pilot=row['pilot'];source=c.get('automatic_sources',{}).get('tool_library',{}).get('path')
    effective=copy.deepcopy(c);effective.update(hole_intents=[],automatic_hole_method='tap',tap=row['tap'],spindle_rpm=row['tap_spindle_rpm'])
    tap_feature=copy.deepcopy(feature)
    if 'blind' in row:
        # Reuse source tap selection only. Native geometry remains the blind face;
        # explicit depths below replace the through planning defaults before execution.
        tap_feature['hole']['termination']='through'
    tap=cycles.plan(tap_feature,effective,index+1,reach)
    require(tap['handled'] and len(tap['operations'])==1 and not tap['unsupported'],'Tap chain did not resolve one complete native tap')
    chosen=tools.select('drill',pilot['diameter_mm'],max(reach,h['depth']),source_path=source)
    require(chosen['ok'],'No exact pilot drill in the confirmed library')
    selected=copy.deepcopy(chosen['selected']);d=selected['dimensions_mm']
    lc=copy.deepcopy(c)
    lc.update(automatic=False,hole_intents=[],tap=None,tool_assemblies={},hole_strategy_profile=None,process_selection=None,
        operations=['holes'],automatic_hole_method='drill',tool_diameter=d['D'],tool_length=d['L'],flute_length=d['FL'],
        stepover=min(c['stepover'],d['D']*.4),depth_per_cut=pilot['peck_mm'],
        spindle_rpm=pilot['spindle_rpm'],cut_feed=pilot['feed_mm_min'])
    first=dict(name=c['name_prefix'][:16]+'_PILOT_%03d'%index,kind='hole_drilling',template='hole_making',subtype='DRILLING',
        face_tags=[row['face_tag']],automatic_feature_id=feature['id'],auto_tool=selected,auto_config=lc,
        hole=dict(center=list(h['center']),diameter=h['segments'][0]['diameter'],depth=h['depth'],
            entry_z=h['entry_z'],bottom_z=h['bottom_z'],through=True),
        cycle_type='Drill,Deep',cycle_max_step_mm=pilot['peck_mm'],
        cycle_policy='explicit pilot before the tap on the same nominal model cylinder',
        parameter_policy='confirmed source drill geometry and explicit pilot speeds/feeds')
    operations=[first]+tap['operations']
    if 'blind' in row:
        limits=blind_limits(row,h,selected)
        for op,depth in zip(operations,(limits['pilot_depth_mm'],limits['thread_length_mm'])):
            op['hole'].update(depth=depth,bottom_z=h['entry_z']-depth,through=False)
            op['blind_depth']=copy.deepcopy(limits)
            op['cycle_policy']='explicit bounded blind thread chain; native predefined tip depth, no implicit breakthrough'
    chain=dict(face_tag=row['face_tag'],request_sha256=persistence.request_digest(row),nominal_diameter_mm=h['segments'][0]['diameter'],pilot_diameter_mm=pilot['diameter_mm'],
        pitch_mm=row['tap']['pitch_mm'],reference=row['tap']['reference'],order=[o['name'] for o in operations],
        physical_thread_fit_verified=False)
    for i,o in enumerate(operations):
        o['thread_chain']=dict(copy.deepcopy(chain),stage='pilot' if i==0 else 'tap')
        o['auto_config']['hole_intents']=[]
    return dict(operations=operations,decisions=[chosen,tap['decision']],chain=chain)

def blind_owned_faces(graph,bindings):
    """Explicit per-hole ownership excludes generic cap/wall finishing."""
    result=set()
    for f in graph['features']:
        row=bindings.get(f['id'])
        if row and 'blind' in row:
            h=f['hole']
            require(h['termination']=='blind' and len(h['bottom_face_tags'])==1,'Blind machining ownership geometry changed')
            result.update(h['face_tags']);result.update(h['bottom_face_tags'])
    return result


def attach_stock(out,bindings):
    rows=[dict(face_tag=r['face_tag'],stock_mm=(r['tap']['nominal_diameter_mm']-r['pilot']['diameter_mm'])/2,
               nominal_diameter_mm=r['tap']['nominal_diameter_mm'],pilot_diameter_mm=r['pilot']['diameter_mm']) for r in bindings.values()]
    if not rows:return
    guards=[]
    for row in bindings.values():
        if 'blind' not in row:continue
        matches=[f['hole'] for f in out['automatic_features']['features'] if f['id'].startswith('H_') and row['face_tag'] in f['hole']['face_tags']]
        require(len(matches)==1 and len(matches[0]['bottom_face_tags'])==1,'Missing blind floor protection')
        h=matches[0]
        guards.append(dict(source_face_tag=row['face_tag'],floor_face_tag=h['bottom_face_tags'][0],
            center_xy=list(h['center'][:2]),entry_z=h['entry_z'],bottom_z=h['bottom_z'],
            diameter_mm=row['tap']['nominal_diameter_mm'],depth_mm=h['depth'],
            policy='operation-local entry cap preserves blind cavity material before its explicit drill/tap chain'))
    # AREA_MILL's trimmed checker cannot reliably combine an entry sheet
    # and per-face overrides. Keep the old partition for non-surface plans.
    physical=bool(guards and any(o['kind']=='shallow_finish' for o in out['operations']))
    for op in out['operations']:
        if op['kind'] in solid.KINDS:
            op['thread_wall_stock']=copy.deepcopy(rows)
            if guards:op['thread_blind_caps']=copy.deepcopy(guards)
            if physical and op['kind']=='shallow_finish':
                op['thread_stock_strategy']=solid.ROLE
                for cap in op['thread_blind_caps']:
                    cap['policy']='blind cylinder filled on the pre-drill target, source CAD untouched'
    if physical:
        out['thread_wall_stock_policy']='AREA_MILL uses a hidden pre-drill solid. Rough and Z-level retain original face stock and entry caps. Hole cycles use source faces.'
        return
    out['thread_wall_stock_policy']='wall final stock plus operation-local blind entry caps in part geometry; native readback and material validation required'


def configure_stock(b,spec,body):
    rows=spec.get('thread_wall_stock',[])
    if not rows:return
    faces={int(f.Tag):f for f in body.GetFaces()}
    special={r['face_tag'] for r in rows}
    require(len(special)==len(rows) and special<=set(faces),'Invalid thread stock face partition')
    g=b.PartGeometry
    sets=[s for s in g.GeometryList.GetContents() if s]
    require(len(sets)==1 and [int(o.Tag) for o in sets[0].GetItems()]==[int(body.Tag)],
            'Expected one real-body geometry set before thread stock partition')
    # NX forbids overlapping body + face selections in separate geometry sets.
    # Partition the actual body faces; parent WORKPIECE still owns the real body.
    ordinary=sets[0]
    ordinary.Selection.Clear()
    ordinary.Selection.Add([f for tag,f in faces.items() if tag not in special])
    ordinary.CustomPartOffset=False
    for row in rows:
        s=g.CreateGeometrySet()
        s.Selection.Add([faces[row['face_tag']]])
        s.CustomPartOffset=False;s.CustomStock=True;s.InitialStock=0.;s.FinalStock=row['stock_mm']
        g.GeometryList.Append(s)

    configure_caps(b,spec,body)

CAP_ROLE='xc_blind_entry_cap_v1'

def cap_descriptor(row):
    require(set(row)=={'source_face_tag','floor_face_tag','center_xy','entry_z','bottom_z','diameter_mm','depth_mm','policy'},'Invalid blind guard contract')
    xy=row['center_xy'];d=number(row['diameter_mm'],'guard diameter');depth=number(row['depth_mm'],'guard depth')
    require(type(xy) is list and len(xy)==2 and all(type(v) in (int,float) and math.isfinite(v) for v in [*xy,row['entry_z'],row['bottom_z']]),'Invalid blind guard location')
    require(abs(row['entry_z']-row['bottom_z']-depth)<1.e-8,'Blind guard depth differs from planes')
    return dict(origin=[*xy,row['bottom_z']],diameter=d,height=depth,
                bounds=[xy[0]-d/2,xy[1]-d/2,row['bottom_z'],xy[0]+d/2,xy[1]+d/2,row['entry_z']])

def inspect_cap(cap,row,body,operation_name,nx,uf):
    expected=cap_descriptor(row)
    require(not cap.IsSolidBody and cap.IsBlanked and not cap.IsOccurrence,'Blind cap must be hidden local sheet')
    require(int(cap.OwningPart.Tag)==int(body.OwningPart.Tag) and int(cap.Tag)!=int(body.Tag),'Invalid blind cap owner')
    require(cap.GetStringUserAttribute('XC_BLIND_CAP_ROLE',-1)==CAP_ROLE and
            cap.GetStringUserAttribute('XC_BLIND_CAP_OPERATION',-1)==operation_name,'Blind cap operation ownership changed')
    source={int(f.Tag):f for f in body.GetFaces()}
    require(row['source_face_tag'] in source and row['floor_face_tag'] in source,'Blind cap source faces changed')
    fd=uf.Modeling.AskFaceData(source[row['source_face_tag']].Tag)
    require(fd[0]==16 and abs(fd[4]*2-expected['diameter'])<1.e-8 and fd[6]==-1,'Blind cap source cylinder changed')
    require(all(abs(a-b)<1.e-7 for a,b in zip(fd[3],expected['bounds'])),'Blind cap source extent changed')
    floor=uf.Modeling.AskFaceData(source[row['floor_face_tag']].Tag)
    floor_bounds=list(expected['bounds']);floor_bounds[5]=row['bottom_z']
    require(floor[0]==22 and all(abs(a-b)<1.e-7 for a,b in zip(floor[3],floor_bounds)),'Blind cap source floor changed')
    faces=list(cap.GetFaces())
    require(len(faces)==1,'Blind cap is not a single analytic disk')
    disk=uf.Modeling.AskFaceData(faces[0].Tag)
    cap_bounds=list(expected['bounds']);cap_bounds[2]=row['entry_z']
    require(disk[0]==22 and all(abs(a-b)<1.e-7 for a,b in zip(disk[3],cap_bounds)),'Blind cap entry disk changed')
    edges=list(faces[0].GetEdges())
    require(len(edges)==1 and edges[0].SolidEdgeType==nx.Edge.EdgeType.Circular and
            abs(edges[0].GetLength()-math.pi*expected['diameter'])<1.e-6,'Blind cap is not the complete source circle')
    return dict(tag=int(cap.Tag),role=CAP_ROLE,operation=operation_name,expected=expected,
                cap_bounds=cap_bounds,geometry='operation_local_part_sheet',hidden=True,
                source_face_tag=row['source_face_tag'],native_geometry_verified=True)

def configure_caps(b,spec,body):
    rows=spec.get('thread_blind_caps',[])
    if not rows:return
    import NXOpen as nx,NXOpen.Features,NXOpen.UF
    p=body.OwningPart;uf=nx.UF.UFSession.GetUFSession()
    source={int(f.Tag):f for f in body.GetFaces()}
    for row in rows:
        value=cap_descriptor(row)
        require(row['floor_face_tag'] in source,'Blind cap source floor missing')
        cb=p.Features.CreateExtractFaceBuilder(nx.Features.Feature.Null)
        try:
            cb.Associative=False;cb.ObjectToExtract.Add(source[row['floor_face_tag']])
            feat=cb.CommitFeature();feat.SetName(spec['name']+'_BLIND_CAP')
            cap=feat.GetBodies()[0]
        finally:cb.Destroy()
        require(not cap.IsSolidBody and len(cap.GetFaces())==1,'Expected extracted sheet')
        uf.Modl.TransformEntities(1,[cap.Tag],[1.,0.,0.,0.,0.,1.,0.,0.,0.,0.,1.,value['height'],0.,0.,0.,1.])
        cap.Blank()
        cap.SetUserAttribute('XC_BLIND_CAP_ROLE',-1,CAP_ROLE,nx.Update.Option.Now)
        cap.SetUserAttribute('XC_BLIND_CAP_OPERATION',-1,spec['name'],nx.Update.Option.Now)
        inspect_cap(cap,row,body,spec['name'],nx,uf)
        gs=b.PartGeometry.CreateGeometrySet();gs.Selection.Add([cap])
        gs.CustomStock=False;gs.CustomPartOffset=False;b.PartGeometry.GeometryList.Append(gs)

def read_caps(b,spec,body):
    rows=spec.get('thread_blind_caps',[])
    if not rows:return []
    import NXOpen as nx,NXOpen.UF
    uf=nx.UF.UFSession.GetUFSession()
    objects=[]
    for gs in b.PartGeometry.GeometryList.GetContents():
        for obj in gs.GetItems():
            if isinstance(obj,nx.Body) and int(obj.Tag)!=int(body.Tag):
                require(not gs.CustomStock and not gs.CustomPartOffset,'Unexpected cap geometry override')
                objects.append(obj)
    require(len(objects)==len(rows),'Blind cap count changed')
    found=[]
    for row in rows:
        matches=[]
        for obj in objects:
            try:matches.append(inspect_cap(obj,row,body,spec['name'],nx,uf))
            except ValueError:pass
        require(len(matches)==1,'Blind cap missing, ambiguous or changed')
        found.append(matches[0])
    require(len({r['tag'] for r in found})==len(objects),'Repeated blind cap')
    return found


def read_stock(b,spec,body,core):
    if 'thread_stock_strategy' in spec:
        require(spec['thread_stock_strategy']==solid.ROLE,'Unknown thread geometry strategy')
        return solid.read(b,spec,body)
    rows=spec.get('thread_wall_stock',[])
    if not rows:
        core._assert_equal(core._core._tags(b.PartGeometry),[int(body.Tag)],'part real body')
        return dict(faces=[],geometry_representation='real_body',material_retention_verified=False)
    sets=[s for s in b.PartGeometry.GeometryList.GetContents() if s]
    caps=read_caps(b,spec,body);cap_tags={r['tag'] for r in caps}
    selected=[int(o.Tag) for s in sets for o in s.GetItems() if int(o.Tag) not in cap_tags]
    expected=sorted(int(f.Tag) for f in body.GetFaces())
    core._assert_equal(sorted(selected),expected,'complete disjoint real-body face partition')
    special={r['face_tag'] for r in rows}
    for row in rows:
        hits=[s for s in sets if row['face_tag'] in [int(o.Tag) for o in s.GetItems()]]
        require(len(hits)==1 and hits[0].CustomStock,'Native thread stock face/override was not persisted: '+repr([dict(tags=[int(o.Tag) for o in s.GetItems()],custom_offset=s.CustomPartOffset,offset=s.PartOffset,custom_stock=s.CustomStock,initial_stock=s.InitialStock,final_stock=s.FinalStock) for s in sets]))
        require(not hits[0].CustomPartOffset,'Unexpected part offset on protected thread face')
        core._assert_numbers([hits[0].FinalStock,hits[0].InitialStock],[row['stock_mm'],0.],'thread face stock')
    for s in sets:
        tags={int(o.Tag) for o in s.GetItems()}
        if tags & special:require(tags<=special,'Protected and ordinary part faces were merged')
        if not tags & special:
            require(not s.CustomPartOffset and not s.CustomStock,'Unexpected offset on ordinary part faces')
    return dict(faces=copy.deepcopy(rows),blind_caps=caps,geometry_representation='disjoint_real_body_faces_with_entry_caps' if caps else 'disjoint_real_body_faces',
                target_body_tag=int(body.Tag),native_face_stock_readback=True,material_retention_verified=False)


def finalize(result,ordered_names):
    """Certify this transaction's pilot/tap paths, never physical thread quality."""
    specs=result['operations'];by={s['name']:s for s in specs}
    paths={r['name']:r for r in result['readback']}
    require(len(by)==len(specs) and [s['name'] for s in specs]==ordered_names,
            'Thread chain operation identity/order changed')
    import cam_verification
    verified=result['native_verification']
    review=cam_verification.can_retain_for_review(verified)
    require(review or (verified.get('ok') is True and verified.get('native_gouge_check') is True),
            'Thread chain native verification did not finish')
    proof=[]
    for chain in result.get('thread_chains',[]):
        names=chain['order']
        require(len(names)==2 and all(n in by for n in names),'Pilot/tap chain is incomplete')
        indexes=[ordered_names.index(n) for n in names]
        require(indexes[1]==indexes[0]+1,'Pilot must immediately precede its tap')
        for name,stage in zip(names,('pilot','tap')):
            s=by[name];path=paths[name]
            require(s['thread_chain']['stage']==stage and s['thread_chain']['face_tag']==chain['face_tag'],
                    'Thread chain selected face/stage changed')
            require(path['path_exists'] and path['cutting_length_mm']>0 and path['native_parameters_valid'],
                    'Thread chain has an invalid native path')
            require(s.get('cycle_clsf_verification',{}).get('ok') is True,'Thread chain cycle output was not verified')
        tap=by[names[1]]
        tap['thread_native_readback'].update(pre_drill_not_generated=False,
                                            generated_pilot_operation=names[0])
        proof.append(dict(face_tag=chain['face_tag'],order=list(names),native_paths_verified=True,
            pilot_diameter_mm=chain['pilot_diameter_mm'],nominal_diameter_mm=chain['nominal_diameter_mm'],
            pitch_mm=chain['pitch_mm'],material_retention_verified=False,physical_thread_fit_verified=False))
    return dict(chains=proof,native_gouge_verified=not review,review_required=review,
                scope='same transaction ordered native pilot and tap paths/CLSF',
                production_release=False)

def persist_operation(op,spec,body,nx):
    chain=spec.get('thread_chain')
    if not chain:return
    face=next(f for f in body.GetFaces() if int(f.Tag)==chain['face_tag'])
    ident=persistence.face_id(face,nx)
    persistence.write(op,persistence.OP_CHAIN,dict(schema='xc.thread_chain/1.0',
        face_id=ident,request_sha256=chain['request_sha256'],stage=chain['stage'],order=chain['order']),nx)
