"""Bounded independent NX2412 adapter for source D6 rows 866 -> 867 -> 868.

Import is offline. Public native calls require caller-owned fresh operations.
Original PRT UF850/reference equivalence remains unknown; SPOT_DRILLING is an
explicit independent mapping, not a recovered original template implementation.
"""
import copy
import hashlib
import json
import math
from pathlib import Path
import re

from ms_tool_library_reader import parse_bytes
from xc_hole_strategy import parse_hole_table, SOURCE_SHA256
from xc_hole_entry_contracts import legacy_target

SCHEMA = 'xc.hole_entry_native.phase23.v1'
LIB_SHA = '17a86fd4b0b3d41776cb42d11243fa521827ac19bb1f367bd8d2347e3390eca4'
POLICY = 'independent_plus_z_tip_distance'


class EntryNativeError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise EntryNativeError(message)


def number(value, name, positive=False):
    require(not isinstance(value, bool) and isinstance(value, (int, float)), name+' numeric required')
    require(math.isfinite(value) and (not positive or value > 0), name+' finite/range')
    return float(value)


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=True,
        separators=(',', ':'), allow_nan=False).encode('ascii')).hexdigest()


def _close(actual, expected, label, tol=1e-7):
    require(math.isclose(number(actual,label),number(expected,label),abs_tol=tol,rel_tol=1e-9), label+' mismatch: '+repr(actual)+' != '+repr(expected))


def assert_plan(plan):
    content={k:v for k,v in plan.items() if k!='plan_sha256'}
    require(plan.get('schema')==SCHEMA and plan.get('plan_sha256')==digest(content),'plan mutated/stale')


def qualify_geometry(geometry, *, fresh_analysis, hole_index):
    """Pure cross-check against caller's same-scope fresh native analysis.

    Uses the existing single-through contract AND proves both circular rims
    are inner boundary loops of outward top/bottom planes. A blind end disk
    (outer loop, or +Z floor normal) is rejected. This function does not attest
    when the caller captured analysis. Native owner/geometry are replayed again
    by configure/readback; parent must replay its full fresh analysis each plan.
    """
    from xc_hole_matching import feature_from_analysis
    from xc_feature_recognition import analyze_face_boundary
    g=copy.deepcopy(geometry);a=copy.deepcopy(fresh_analysis)
    feature=feature_from_analysis(a,hole_index)
    require(feature['family']==11,'fresh core contract must prove single through')
    require((a.get('part_tag'),a.get('body_tag'))==(g['part_tag'],g['body_tag']),'analysis owner differs')
    require(feature['segments'][0]['face_tag']==g['face_tag'],'analysis cylinder differs')
    h=a['holes'][hole_index-1];_close(h['depth'],g['depth_mm'],'fresh model depth')
    _close(feature['segments'][0]['diameter_mm'],g['diameter_mm'],'fresh model diameter')
    for x,y in zip(h['center'],g['center_mm']):_close(x,y,'fresh hole center')
    circles=g['circles'];require(len(circles)==2,'two rims required')
    proof=[]
    for c,faces,sign in ((circles[0],h['exit_face_tags'],-1),(circles[1],h['entry_face_tags'],1)):
        require(faces==[c['plane_tag']],'exact single plane adjacency required')
        plane=next(f for f in a['faces'] if f['tag']==c['plane_tag'])
        require(plane['uf_type']==22 and len(plane['normal'])==3,'actual planar rim normal')
        for v,w in zip(plane['normal'],[0,0,sign]):_close(v,w,'outward rim normal')
        _close(plane['point'][2],c['z_mm'],'rim plane Z')
        # analyze_face_boundary is a +Z 2D topology routine. Normalize only
        # this local copy's already-validated -Z normal; native geometry,
        # arc parameters, reciprocal adjacency and winding are unchanged.
        plane['normal']=[0.,0.,1.]
        boundary=analyze_face_boundary(a,c['plane_tag'])
        require(boundary['status']=='proven','rim region winding unknown')
        matches=[l for l in boundary['loops'] if c['edge_tag'] in l['edge_tags']]
        require(len(matches)==1 and matches[0]['kind']=='circle' and
            matches[0]['edge_tags']==[c['edge_tag']] and matches[0]['nesting_depth']==1,'rim is not an interior void loop')
        proof.append(dict(plane_tag=c['plane_tag'],edge_tag=c['edge_tag'],normal_sign=sign,boundary=boundary))
    base={k:v for k,v in g.items() if k not in ('through_proof','form')}
    g.update(form='single_cylinder_through',through_proof=dict(method='core_single_through_and_inner_rim_loops',
        geometry_sha256=digest(base),analysis_sha256=digest(fresh_analysis),feature=feature,rims=proof))
    return g


def plan(*, source_bytes, source_path, library_bytes, library_path, row_ids,
         tool_ids, library_binding, geometry, templates, reference_policy):
    """Pure plan, exact known source block and explicit source tool identities.

    Geometry comes from capture_geometry (fresh +Z, single full D6 through face).
    templates records actual source_hole/source_tool/modern paths and SHA256.
    Caller supplies the source-library alias binding explicitly.
    """
    require(reference_policy==POLICY,'explicit independent reference policy required')
    table=parse_hole_table(source_bytes,source_path=source_path,interpretation_units='mm',expected_sha256=SOURCE_SHA256)
    lib=parse_bytes(library_bytes,library_path)
    require(lib['sha256']==LIB_SHA,'unqualified library revision')
    require(library_binding.get('source_label')==table['bound_tool_library']['raw'] and
            library_binding.get('library_sha256')==LIB_SHA and library_binding.get('reference'),'explicit library binding required')
    rows=[r for r in table['rows'] if r['source']['block_line']==858]
    require(row_ids==[r['id'] for r in rows] and len(rows)==3,'full original ordered block required')
    records=[next(r for r in lib['records'] if r['index']==i) for i in (64,96,198)]
    ids=['%s:%d:%d'%(LIB_SHA,r['index'],r['offset']) for r in records]
    require(tool_ids==ids,'explicit ZXZ/Z6/MILL_5 record identities required')
    require(geometry.get('axis')==[0,0,1] and geometry.get('form')=='single_cylinder_through' and
            geometry.get('closed_circles') is True,'unqualified geometry')
    proof=geometry.get('through_proof',{})
    require(proof.get('method')=='core_single_through_and_inner_rim_loops' and
        proof.get('geometry_sha256')==digest({k:v for k,v in geometry.items() if k not in ('through_proof','form')}),
        'fresh through topology cross-check required; two circles alone are insufficient')
    for k in ('scope_id','part_path','capture_ref'):require(bool(geometry.get(k)), 'geometry '+k)
    for k in ('part_tag','face_tag','body_tag'):require(number(geometry.get(k),k,True)==int(geometry[k]),'invalid tag')
    _close(geometry.get('diameter_mm'),6.,'qualified D6')
    depth=number(geometry.get('depth_mm'),'model depth',True)
    center=geometry.get('center_mm');require(isinstance(center,list) and len(center)==3,'center xyz')
    for x in center:number(x,'center')
    require(depth>3,'entry targets must fit inside model thickness')
    for key in ('source_hole','source_tool','modern'):
        t=templates.get(key,{})
        require(t.get('path') and re.fullmatch('[0-9a-f]{64}',t.get('sha256','')),'template provenance '+key)
    steps=[]
    for i,(row,rec) in enumerate(zip(rows,records)):
        fields=rec['fields_by_memory_offset'];v=lambda k:float(fields[k]['value'])
        dims=dict(D=v('1B0'),R=v('1D0'),L=v('268'),FL=v('2B0'))
        angle=180-2*v('250') if i==2 else v('230')
        require(all(math.isfinite(x) for x in dims.values()) and 0<dims['FL']<=dims['L'],'tool geometry')
        f=row['fields'];source_target=None
        if i!=1:
            # cycle4 below selects an explicit source FORMULA for the independent
            # adapter; it is NOT a fabricated original PRT UF850 readback.
            source_target=legacy_target(int(f['process_type']),cycle_type=4,
                specified_depth_mm=float(f['specified_depth']),side_stock_mm=float(f['side_stock']),
                cylinder_diameter_mm=geometry['diameter_mm'])
            tip_depth=source_target['value_mm']
            _close(tip_depth,2. if i==0 else 3.,'pinned probe numeric baseline')
        else:tip_depth=depth+dims['D']/2/math.tan(math.radians(angle/2))
        require(tip_depth<=dims['FL'],'flute reach exceeded')
        codes=[x['value'] for x in rec['integers_a']]
        require(codes==([0,1,1] if i==2 else [0,2,0]),'unqualified cutter family')
        rpm=float(f['spindle_rpm']);feed=float(f['cut_feed'])
        step=dict(index=i,source_row=copy.deepcopy(row),source_tool=dict(id=ids[i],
            record=copy.deepcopy(rec),record_sha256=hashlib.sha256(library_bytes[rec['offset']:rec['end_offset']]).hexdigest(),
            dimensions=dims,codes=codes,included_angle_deg=angle),
            modern_template='hole_making',modern_subtype='DRILLING' if i==1 else 'SPOT_DRILLING',
            feature_type='NXHOLE' if i==1 else 'NXHOLECENTER',cycle_type='Drill,Deep' if i==1 else 'Drill',
            spindle_rpm=rpm,feed_mm_min=feed,axial_tip_depth_mm=tip_depth,
            expected_tip_z_mm=center[2]-tip_depth,use_model_depth=i==1,
            source_cutdepth=0.,peck_policy='retain_fresh_modern_template_baseline',
            source_target=source_target,source_formula_cycle_context='independent chosen formula; original UF850 unknown',
            original_equivalence_verified=False)
        steps.append(step)
    result=dict(schema=SCHEMA,reference_policy=reference_policy,source=table['source'],
        library=dict(path=library_path,sha256=LIB_SHA),library_binding=copy.deepcopy(library_binding),
        geometry=copy.deepcopy(geometry),templates=copy.deepcopy(templates),steps=steps,
        original_equivalence_verified=False,original_uf850=None,
        diagnostics=['UF850 public original PRT query invalid index: unknown',
            'Independent SPOT_DRILLING PredefinedDepth; original reference modes not asserted',
            'Row868 depth3 / D6 / 90deg adds ZERO positive chamfer width',
            'Row867 source cutdepth0 preserves modern template baseline; not original peck equivalence'])
    result['plan_sha256']=digest(result)
    return result


def capture_geometry(part, face, *, scope_id, capture_ref):
    """Fresh native BRep capture; no core analyzer import, no inferred names."""
    import NXOpen as nx, NXOpen.UF
    require(part.Tag==nx.Session.GetSession().Parts.Work.Tag,'work owner mismatch')
    require(part.PartUnits==nx.BasePart.Units.Millimeters,'millimetres required')
    require(face.OwningPart.Tag==part.Tag,'face owner mismatch')
    uf=nx.UF.UFSession.GetUFSession();d=uf.Modeling.AskFaceData(face.Tag)
    require(d[0]==16 and d[6]==-1 and abs(abs(d[2][2])-1)<1e-9 and abs(d[2][0])+abs(d[2][1])<1e-9,'inward Z cylinder required')
    box=list(d[3]);radius=d[4];edges=list(face.GetEdges());require(len(edges)==2,'two complete circle boundaries required')
    circles=[]
    for edge in edges:
        arc=uf.Curve.AskArcData(edge.Tag)
        matrix=uf.Csys.AskMatrixValues(arc.MatrixTag)
        ec=[sum(arc.ArcCenter[j]*matrix[j*3+i] for j in range(3)) for i in range(3)]
        _close(arc.EndAngle-arc.StartAngle,2*math.pi,'closed circle')
        _close(arc.Radius,radius,'circle radius');_close(abs(matrix[8]),1.,'horizontal circle')
        _close(ec[0],d[1][0],'coaxial circle X');_close(ec[1],d[1][1],'coaxial circle Y')
        adjacent=[f for f in edge.GetFaces() if f.Tag!=face.Tag]
        require(len(adjacent)==1,'one rim adjacent face')
        pd=uf.Modeling.AskFaceData(adjacent[0].Tag)
        require(pd[0]==22 and abs(abs(pd[2][2])-1)<1e-9,'planar horizontal rim required')
        _close(ec[2],pd[1][2],'rim plane height')
        circles.append(dict(edge_tag=int(edge.Tag),z_mm=ec[2],center_mm=ec,plane_tag=int(adjacent[0].Tag),
            plane_edge_tags=sorted(int(e.Tag) for e in adjacent[0].GetEdges())))
    circles.sort(key=lambda e:e['z_mm'])
    _close(circles[0]['z_mm'],box[2],'bottom rim');_close(circles[1]['z_mm'],box[5],'top rim')
    return dict(scope_id=scope_id,capture_ref=capture_ref,part_path=part.FullPath,part_tag=int(part.Tag),
        body_tag=int(face.GetBody().Tag),face_tag=int(face.Tag),axis=[0,0,1],form='cylinder_rims_unclassified',
        closed_circles=True,diameter_mm=2*radius,depth_mm=box[5]-box[2],
        center_mm=[d[1][0],d[1][1],box[5]],circles=circles)


def _current_sources(plan):
    assert_plan(plan)
    for info in [plan['source'],plan['library']]+list(plan['templates'].values()):
        require(hashlib.sha256(Path(info['path']).read_bytes()).hexdigest()==info['sha256'],'source changed: '+info['path'])


def _value(b,k,v):
    q=getattr(b,k)
    if hasattr(q,'InheritanceStatus'):q.InheritanceStatus=False
    q.Value=v


def _tool_builder(setup,tool,index):
    return getattr(setup.CAMGroupCollection,'CreateMillToolBuilder' if index==2 else 'CreateDrillStdToolBuilder')(tool)


def configure_tool(plan,index,*,part,tool):
    _current_sources(plan);step=plan['steps'][index];require(tool.OwningPart.Tag==part.Tag,'tool owner')
    b=_tool_builder(part.CAMSetup,tool,index);d=step['source_tool']['dimensions']
    try:
        for k,v in dict(TlDiameterBuilder=d['D'],TlHeightBuilder=d['L'],TlFluteLnBuilder=d['FL']).items():_value(b,k,v)
        if index==2:
            for k,v in dict(TlCor1RadBuilder=0.,TlTaperAngBuilder=0.,TlTipAngBuilder=45.).items():_value(b,k,v)
        else:_value(b,'TlPointAngBuilder',step['source_tool']['included_angle_deg'])
        b.Commit()
    finally:b.Destroy()
    return read_tool(plan,index,part=part,tool=tool)


def read_tool(plan,index,*,part,tool):
    import NXOpen.UF
    assert_plan(plan);uf=NXOpen.UF.UFSession.GetUFSession();b=_tool_builder(part.CAMSetup,tool,index)
    try:
        keys=['TlDiameterBuilder','TlHeightBuilder','TlFluteLnBuilder','TlCor1RadBuilder','TlTaperAngBuilder']
        keys+=['TlTipAngBuilder','TlCor2RadBuilder','TlXcenCor1Builder','TlYcenCor1Builder','TlXcenCor2Builder','TlYcenCor2Builder'] if index==2 else ['TlPointAngBuilder','TlTipDiameterBuilder','TlTipLengthBuilder','TlPilotDiaBuilder','TlPilotLengthBuilder']
        vals={k:float(getattr(b,k).Value) for k in keys}
        ids=[1000,1001,1002,1003,1004,1005] if index==2 else [1000,1001,1002,1016]
        result=dict(tag=int(tool.Tag),name=tool.Name,source_id=plan['steps'][index]['source_tool']['id'],
            uf_type=list(uf.Cutter.AskTypeAndSubtype(tool.Tag)),uf_values={str(k):uf.Param.AskDoubleValue(tool.Tag,k) for k in ids},profile=vals)
        require(result['uf_type']==([1,1] if index==2 else [2,0]),'tool UF family mismatch')
        d=plan['steps'][index]['source_tool']['dimensions']
        for k,v in zip(('1000','1001','1002'),(d['D'],d['L'],d['FL'])):_close(result['uf_values'][k],v,'UF'+k)
        _close(result['uf_values']['1004' if index==2 else '1016'],math.radians(45. if index==2 else plan['steps'][index]['source_tool']['included_angle_deg']),'UF angle radians')
        for k,v in vals.items():
            if k not in ('TlDiameterBuilder','TlHeightBuilder','TlFluteLnBuilder','TlTipAngBuilder','TlPointAngBuilder'):_close(v,0.,'unknown/nonzero profile '+k)
        return result
    finally:b.Destroy()


def _owned(plan,index,part,op,tool,face):
    import NXOpen as nx
    _current_sources(plan)
    require(part.Tag==nx.Session.GetSession().Parts.Work.Tag,'work owner mismatch')
    require(all(x.OwningPart.Tag==part.Tag for x in (op,tool,face)),'native owner mismatch')
    require(op.GetParent(nx.CAM.CAMSetup.View.MachineTool).Tag==tool.Tag,'wrong tool parent')
    expected=plan['geometry']
    actual=capture_geometry(part,face,scope_id=expected['scope_id'],capture_ref=expected['capture_ref'])
    strip=lambda x:{k:v for k,v in x.items() if k not in ('through_proof','form')}
    require(strip(actual)==strip(expected),'fresh geometry differs; replan required')
    require(expected.get('through_proof',{}).get('geometry_sha256')==digest(strip(actual)),
        'fresh through cross-check required before native configuration')
    require(op.GetInProcessFeatureType()==plan['steps'][index]['feature_type'],'wrong native operation feature type')


def configure(plan,index,*,part,operation,tool,face,clearance_plane,fresh_operation_tags):
    """Configure+commit one fresh operation; caller owns create/Undo/order/save."""
    import NXOpen as nx, NXOpen.CAM
    _owned(plan,index,part,operation,tool,face)
    require(operation.Tag in fresh_operation_tags,'fresh owned operation required')
    require(clearance_plane.OwningPart.Tag==part.Tag,'clearance plane owner')
    read_tool(plan,index,part=part,tool=tool)
    step=plan['steps'][index];b=part.CAMSetup.CAMOperationCollection.CreateHoleDrillingBuilder(operation)
    try:
        fg=b.GetFeatureGeometry();fg.InitializeData(False);fg.GeometryList.Clear(nx.ObjectList.DeleteOption.Delete)
        fs=list(fg.CreateFeatures([face],operation.GetInProcessFeatureType()));require(len(fs)==1,'one actual feature required')
        fg.UseModelDepth=step['use_model_depth'];sets=list(fg.GeometryList.GetContents());require(len(sets)==1,'unique feature editor required')
        sets[0].GetFeature().SetCoordinateSystem(nx.Point3d(*plan['geometry']['center_mm']),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
        b.SetToolDrivePoint('SYS_CL_TIP');b.ControlPointOffset=nx.CAM.HoleDrillingBuilder.ControlPointOffsetType.NotSet
        if index!=1:
            b.HoleDepthType=nx.CAM.HoleDrillingBuilder.HoleDepthTypes.Rule
            _value(b,'HoleDepth',step['axial_tip_depth_mm'])
            b.PredefinedDepth.Status=True;b.PredefinedDepth.Type=nx.CAM.DimensionRule.Types.Value;b.PredefinedDepth.Value=step['axial_tip_depth_mm']
        else:b.PredefinedDepth.Status=False
        for key in ('TopOffset','BottomOffset'):
            q=getattr(b.CuttingParameters,key);q.OffsetType=nx.CAM.VerticalPosition.OffsetTypes.Distance;q.Distance=0.
        _value(b.CuttingParameters,'BottomStock',0.)
        feeds=b.FeedsBuilder;feeds.SpindleRpmToggle=1;_value(feeds,'SpindleRpmBuilder',step['spindle_rpm'])
        for key in ('FeedCutBuilder','FeedApproachBuilder','FeedEngageBuilder','FeedRetractBuilder'):
            getattr(feeds,key).Unit=nx.CAM.FeedRateUnit.PerMinute;_value(feeds,key,step['feed_mm_min'])
        nc=b.NonCuttingBuilder;nc.TransferClearance.ClearanceType=nx.CAM.NcmClearanceBuilder.ClearanceTypes.Plane;nc.TransferClearance.PlaneXform=clearance_plane
        nc.InitialType=nx.CAM.NcmHoleMachining.InitialTypes.Clearance;nc.FinalType=nx.CAM.NcmHoleMachining.FinalTypes.Clearance
        nc.TransferBetweenRegions.Type=nx.CAM.NcmTransfer.TransferTypes.Clearance;b.CollisionCheck=True;nc.CollisionCheck=True
        b.CycleTable.CycleType=step['cycle_type'];b.CycleTable.MotionOutput=nx.CAM.Cycle.MotionOutputTypes.MachineCycle
        baseline=dict(type=str(b.CycleTable.AxialStepover.StepoverType),distance=b.CycleTable.AxialStepover.DistanceBuilder.Value)
        b.Commit()
    finally:b.Destroy()
    receipt=readback(plan,index,part=part,operation=operation,tool=tool,face=face)
    require(receipt['peck']==baseline,'source cutdepth0 baseline changed on commit')
    receipt['peck_before_commit']=baseline
    return receipt


def readback(plan,index,*,part,operation,tool,face):
    import NXOpen as nx, NXOpen.CAM
    _owned(plan,index,part,operation,tool,face);step=plan['steps'][index]
    t=read_tool(plan,index,part=part,tool=tool);b=part.CAMSetup.CAMOperationCollection.CreateHoleDrillingBuilder(operation)
    try:
        fg=b.GetFeatureGeometry();sets=list(fg.GeometryList.GetContents());require(len(sets)==1,'unique feature editor')
        area=str(sets[0].GetFeature().GetMachiningArea(face));require(bool(area),'actual face association')
        r=dict(plan_sha256=plan['plan_sha256'],index=index,operation_tag=int(operation.Tag),name=operation.Name,tool=t,
            feature_type=operation.GetInProcessFeatureType(),feature_tag=int(sets[0].GetFeature().Tag),area=area,
            drive=b.GetToolDrivePoint(),offset=str(b.ControlPointOffset),model_depth=fg.UseModelDepth,
            cycle=b.CycleTable.CycleType,motion=str(b.CycleTable.MotionOutput),
            predefined=dict(status=b.PredefinedDepth.Status,type=str(b.PredefinedDepth.Type),value=b.PredefinedDepth.Value),
            spindle=b.FeedsBuilder.SpindleRpmBuilder.Value,feed=b.FeedsBuilder.FeedCutBuilder.Value,
            feed_unit=str(b.FeedsBuilder.FeedCutBuilder.Unit),top=b.CuttingParameters.TopOffset.Distance,bottom=b.CuttingParameters.BottomOffset.Distance,
            peck=dict(type=str(b.CycleTable.AxialStepover.StepoverType),distance=b.CycleTable.AxialStepover.DistanceBuilder.Value))
        require(r['cycle']==step['cycle_type'] and b.CycleTable.MotionOutput==nx.CAM.Cycle.MotionOutputTypes.MachineCycle,'cycle/motion mismatch')
        require(r['model_depth']==step['use_model_depth'] and r['drive']=='SYS_CL_TIP' and r['offset']=='0','depth/drive mismatch')
        require(b.FeedsBuilder.FeedCutBuilder.Unit==nx.CAM.FeedRateUnit.PerMinute,'feed units')
        for k,v in (('spindle',step['spindle_rpm']),('feed',step['feed_mm_min']),('top',0.),('bottom',0.)):_close(r[k],v,k)
        if index!=1:
            require(r['predefined']['status'] and b.PredefinedDepth.Type==nx.CAM.DimensionRule.Types.Value,'explicit mm predefined depth')
            _close(r['predefined']['value'],step['axial_tip_depth_mm'],'tip depth')
        else:
            require(not r['predefined']['status'],'drill must use model depth')
            hs=list(b.Geometry.HoleBossGeom.HoleList.GetContents());require(len(hs)==1,'one drill hole')
            r['native_hole_depth_mm']=hs[0].Depth
            _close(hs[0].Depth,step['axial_tip_depth_mm'],'native drill depth including point extension')
        return r
    finally:b.Destroy()


def finalize(plan, *, readbacks, clsf_texts, native_verification):
    """Pure strict three-op receipt gate; caller exports each exact op freshly."""
    assert_plan(plan);require(len(readbacks)==len(clsf_texts)==3,'complete three stages required')
    require([r['index'] for r in readbacks]==[0,1,2],'source order required')
    require(len({r['operation_tag'] for r in readbacks})==3,'unique operations required')
    require(native_verification.get('ok') is True and native_verification.get('native_gouge_check') is True,'native gouge required')
    checks=native_verification.get('operations',[])
    require([c['name'] for c in checks]==[r['name'] for r in readbacks],'exact native verification order required')
    results=[]
    for i,(rb,text,check) in enumerate(zip(readbacks,clsf_texts,checks)):
        step=plan['steps'][i]
        require(rb['plan_sha256']==plan['plan_sha256'] and rb['tool']['source_id']==step['source_tool']['id'],'receipt identity mismatch')
        require(check.get('tag')==rb['operation_tag'] and check.get('native_path_valid') is True and check.get('gouge_check_passed') is True and check.get('gouge_count')==0,'native path/gouge failed')
        require(number(check.get('length_mm'),'path length',True)>0 and number(check.get('cutting_length_mm'),'cut length',True)>0,'empty path')
        lines=text.replace('\r','').splitlines()
        require(sum(x.startswith('TOOL PATH/') for x in lines)==1 and lines[0].startswith('TOOL PATH/'+rb['name']+','),'unique per-op export')
        ms=[x for x in lines if x.startswith('MSYS/')];require(len(ms)==1,'one explicit MCS')
        m=[float(v) for v in ms[0][5:].split(',')];require(len(m)==9,'MCS shape')
        for a,e in zip(m[3:],[1,0,0,0,1,0]):_close(a,e,'qualified +Z MCS')
        cyc=[x for x in lines if x.startswith('CYCLE/') and x!='CYCLE/OFF'];require(len(cyc)==1,'one explicit cycle required')
        tokens=cyc[0][6:].split(',');require(tokens[0]=='DRILL' and ('DEEP' in tokens)==(i==1),'CLSF cycle mismatch')
        def value(key):
            require(tokens.count(key)==1,'unique '+key+' required');return float(tokens[tokens.index(key)+1])
        fed=value('FEDTO');_close(fed,-step['axial_tip_depth_mm'],'CLSF FEDTO',tol=5.1e-5)
        _close(value('MMPM'),step['feed_mm_min'],'CLSF feed',tol=5.1e-5)
        pos=[x for x in lines if x.startswith('GOTO/')];require(len(pos)==2,'bounded clearance plus one cycle location required')
        end=[float(v) for v in pos[1][5:].split(',')]
        for a,e in zip(end,[plan['geometry']['center_mm'][j]-m[j] for j in range(3)]):_close(a,e,'cycle location',tol=5.1e-5)
        require(len(end)==3,'cycle location dimensions')
        if i==1:
            # Fresh modern DRILLING baseline is type0/distance0 in the actual
            # qualification. Source cutdepth0 leaves it alone: NX emits DEEP
            # without STEP. This is not evidence of a positive peck cycle.
            require(rb['peck']==dict(type='0',distance=0.),'unqualified peck baseline')
            require('STEP' not in tokens,'unexpected STEP for zero baseline')
        results.append(dict(source_row_id=step['source_row']['id'],name=rb['name'],fedto_mm=fed,
            absolute_tip_z_mm=m[2]+end[2]+fed,clsf_sha256=hashlib.sha256(text.encode('utf-8')).hexdigest()))
    return dict(ok=True,plan_sha256=plan['plan_sha256'],stages=results,native_sequence_verified=True,
        original_equivalence_verified=False,positive_peck_verified=False,
        material_removal_verified=False,production_accepted=False)
