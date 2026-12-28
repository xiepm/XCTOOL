"""046 topology -> constrained source-library tools -> native operation plan.

Source families/templates and feed consumers are evidenced; geometric metrics,
maximum diameter bounds and regional refinement are explicit independent policy.
No vendor executable, license entry point or user-supplied analysis is consumed.
"""
import copy
import math
import hashlib
from pathlib import Path
import xc_feature_recognition as features
import xc_auto_tools as tools
import xc_open_step as open_step
import xc_auto_strategy as strategies
import xc_template_match as template_match
import xc_nx_features as fbm
import xc_nx_regions as regions
import xc_feature_coverage as feature_coverage
import xc_nx_classification as nx_classification
import xc_tool_process as process
import xc_hole_intents as hole_intents
import xc_hole_cycles as cycles
import xc_native_features as native_features
import xc_island_boundaries as islands
import xc_assembly_binding as assembly
import xc_hole_process as hole_process
import xc_protection_binding as protection
import xc_countersink_route as countersink
import xc_feature_decomposition as decomposition
import xc_decomposition_binding as decomposition_binding
import xc_rectangular_islands as rectangles
import xc_hole_sequence_native as sequence
import xc_threadmill_route as threadmill
import xc_frame_source_native as source_frame
from ms_tool_library_reader import parse_bytes

VERSION='0.4.7-phase23'


def validate_sources(binding):
    if binding is None:return None
    if not isinstance(binding,dict) or set(binding) not in ({'tool_library','frame','hole'},{'tool_library','frame','hole','shape'}):
        raise ValueError('automatic_sources requires tool_library, frame and hole')
    for role,ref in binding.items():
        if not isinstance(ref,dict) or set(ref)!={'path','sha256'}:
            raise ValueError('Source reference requires path and sha256: '+role)
        raw=Path(ref['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=ref['sha256']:
            raise ValueError('Confirmed source changed: '+role)
        if role=='tool_library':parse_bytes(raw,ref['path'])
    return binding


def _select(kind,maximum,reach,minimum=0.,source_path=None):
    return tools.select(kind,dict(d_min_mm=minimum,d_max_mm=maximum,
        r_min_mm=0.,r_max_mm=maximum/2,h_min_mm=reach,h_max_mm=1000.),reach,**({'source_path':source_path} if source_path else {}))


def _select_rough(maximum,reach,minimum=0.,family='mixed',source_path=None):
    """Independent roughing policy: largest eligible D; bull-nose on a D tie.

    Each family retains its own complete source/shape/reach diagnostics. A
    user-constrained family never relaxes to another family on failure.
    This is a roughing tool choice, not a claim of sharp-corner cleanup.
    """
    families=('bull_nose','flat') if family=='mixed' else (family,)
    if any(k not in ('flat','bull_nose') for k in families):
        raise ValueError('Invalid automatic rough family')
    choices=[_select(k,maximum,reach,minimum,**({'source_path':source_path} if source_path else {})) for k in families]
    eligible=[(i,r) for i,r in enumerate(choices) if r['ok']]
    chosen=max(eligible,key=lambda v:(v[1]['selected']['dimensions_mm']['D'],-v[0]))[1] if eligible else choices[0]
    result=copy.deepcopy(chosen)
    result['family_policy']=dict(requested=family,
        rule='largest eligible diameter across allowed families; bull_nose wins equal diameter for roughing only',
        original_algorithm_equivalent=False,
        alternatives=[dict(family=k,ok=r['ok'],status=r['status'],selected_id=r.get('selected_id'),
            selected=r.get('selected'),eligible_count=r.get('eligible_count'),candidates=r.get('candidates'),
            errors=r.get('errors')) for k,r in zip(families,choices)])
    return result


def _channel_finish(a,items,c):
    """Admit only a single through semicylinder for an explicit area finish.

    Do not grant a match to a template, or presume that stock was roughed.
    NX SLOT_ROUND is checked against both end arcs, rails and native volume.
    """
    if list(c.get('operations',[]))!=['shallow_finish'] or 'shape' in (c.get('automatic_sources') or {}):return None
    if len(a.get('faces',[]))!=8 or a.get('holes') or c.get('hole_intents') or c.get('face_policy'):return None
    slots=[t for t in items if t['kind']=='round_bottom_channel']
    if len(slots)!=1 or any(t['kind'] not in ('round_bottom_channel','top_region') or t.get('rows') or t.get('block') for t in items):return None
    it=slots[0];desc=it['descriptor']
    if (it['role']!='frame' or it['status']!='unsupported' or it.get('execution_ready') or
        desc.get('native_basis')!='horizontal_bottom_cylinder' or desc.get('native_types')!=['SLOT_ROUND']):return None
    surfaces=[f for f in a['faces'] if f['uf_type']!=22]
    if len(surfaces)!=1:return None
    f=surfaces[0];tag=f['tag'];eps=1.e-6
    if (f['uf_type']!=16 or f['sense']!=-1 or it['face_tags']!=[tag] or
        desc.get('side_face_tags')!=[tag] or len(f['edge_tags'])!=4):return None
    i=max(range(3),key=lambda k:abs(f['direction'][k]))
    if i==2 or abs(abs(f['direction'][i])-1.)>1.e-10:return None
    j=1-i;b=a['bounds'];z=b[5];r=f['radius'];mid=f['point'][j]
    if not (r>eps and z-r>b[2]+eps and b[j]+eps<mid-r<mid+r<b[j+3]-eps):return None
    expected=list(b);expected[j]=mid-r;expected[j+3]=mid+r;expected[2]=z-r
    if not math.dist(f['bounds'],expected)<eps or not abs(f['point'][2]-z)<eps:return None
    if any(not abs(desc.get(k,0.)-r)<eps for k in ('depth_mm','bottom_radius_mm')):return None
    ends=[b[i],b[i+3]];sides=[mid-r,mid+r]
    def point(u,v):
        return [u,v,z] if i==0 else [v,u,z]
    edges=[e for e in a['edges'] if tag in e['face_tags']]
    if len(edges)!=4 or set(e['tag'] for e in edges)!=set(f['edge_tags']):return None
    def spans(e,p,q):
        return len(e['vertices'])==2 and all(any(math.dist(v,x)<eps for v in e['vertices']) for x in (p,q))
    for u in ends:
        arcs=[e for e in edges if e['circular'] and spans(e,point(u,sides[0]),point(u,sides[1]))]
        if len(arcs)!=1 or not arcs[0].get('arc_geometry'):return None
        g=arcs[0]['arc_geometry']
        if not (math.dist(g['center'],point(u,mid))<eps and abs(g['radius']-r)<eps and abs(abs(g['axis'][i])-1.)<1.e-10):return None
    for v in sides:
        if not any(e['linear'] and spans(e,point(ends[0],v),point(ends[1],v)) for e in edges):return None
    volume=math.prod(a['size'])-.5*math.pi*r*r*(ends[1]-ends[0])
    if not math.isclose(a.get('native_volume_mm3',-1.),volume,rel_tol=1.e-8,abs_tol=1.e-6):return None
    return dict(kind='round_bottom_channel',tool_family='ball',area_containment='all',
        overlap_angle_degrees=min(5.,c['steep_angle'],90.-c['steep_angle']),face_tag=tag,
        radius_mm=r,through_axis='XY'[i],stock_preparation_verified=False,
        policy='independent +Z single surface finish only, two full-width end arcs and two top rails; no source row or roughing')


def _prefer_matching_mill(decision,config,kind):
    # Independent automatic selection resolves the cutting envelope first.
    # A marked assembly can disambiguate records, never widen that envelope.
    requests=config.get('tool_assemblies',{})
    mode='rough' if kind=='rough' else 'finish'
    preferred={k:v['prefer_matching_mill'] for k,v in requests.items()
               if v.get('prefer_matching_mill') in (mode,mode+'_diameter')}
    if not preferred or not decision.get('ok'):return decision
    ref=(config.get('automatic_sources') or {}).get('tool_library')
    winner=decision['selected']
    if not ref or winner['sha256']!=ref['sha256']:raise ValueError('同规格选刀需要已确认的原刀库')
    found=[row for row in decision['candidates'] if row['id'] in preferred
           and row['sourcekind']==winner['sourcekind'] and row['dimensions_mm']['D']==winner['dimensions_mm']['D']
           and (preferred[row['id']]==mode+'_diameter' or row['dimensions_mm']==winner['dimensions_mm'])]
    if not found:return decision
    if len(found)>1:raise ValueError('同规格铣刀只能指定一条记录')
    item,=found;key=item['id']
    if not item['eligible']:raise ValueError('当前铣削条件不允许指定的刀具')
    resolved=tools.select(winner['sourcekind'],decision['bounds_mm'],decision['required_flute_mm'],
                          source_path=ref['path'],source_id=key)
    if (not resolved['ok'] or resolved['selected_id']!=key or resolved['selected']['sha256']!=ref['sha256']
            or resolved['selected']['dimensions_mm']!=item['dimensions_mm']):
        raise ValueError('指定铣刀不符合当前刀型、尺寸、刃长或来源')
    if 'family_policy' in decision:resolved['family_policy']=copy.deepcopy(decision['family_policy'])
    resolved['tie_policy']='explicit assembly for same source family, D, R, L and FL'
    if preferred[key]==mode+'_diameter':
        resolved['tie_policy']='explicit original record for same family and D, fresh bounds and reach'
        original=winner['dimensions_mm'];current=item['dimensions_mm']
        delta=' / '.join('%s %g → %g'%(k,original[k],current[k]) for k in ('R','L','FL') if current[k]!=original[k])
        resolved['tie_policy_note']='同径指定 #%d %s，原选 #%d %s，%s'%(item['index']+1,item['name'],
            winner['index']+1,winner['name'],delta or '规格相同')
    return resolved


def _local_config(c,selected,kind,index):
    d=selected['dimensions_mm']
    lc=copy.deepcopy(c)
    lc.update(automatic=False,strategy_profile=None,ball_tool=None,rough_tool=None,face_policy=None,tap=None,tool_assemblies={},
        hole_strategy_profile=None,
        name_prefix=c['name_prefix'][:16]+'_A%03d'%index,operations=[kind],
        tool_diameter=d['D'],tool_length=d['L'],flute_length=d['FL'],
        stepover=min(c['stepover'],d['D']*.4),surface_stepover=min(c['surface_stepover'],d['D']*.2),
        depth_per_cut=min(c['depth_per_cut'],d['FL']),finish_stepdown=min(c['finish_stepdown'],d['FL']))
    if kind in ('steep_finish','shallow_finish') and (selected['type_code']==102 or selected.get('radius_basis')=='UF_MILL_BALL_DIAMETER'):
        # This is a visible maximum-step policy, not a surface tolerance certificate.
        lc['surface_stepover']=min(lc['surface_stepover'],d['D']*.05)
        lc['finish_stepdown']=min(lc['finish_stepdown'],d['D']*.05)
    if kind=='rough' and selected['type_code']==103:
        lc['rough_tool']=dict(tool_diameter=d['D'],tool_length=d['L'],flute_length=d['FL'],corner_radius=d['R'])
    lc.pop('hole_intents',None)
    lc.pop('process_selection',None)  # local manual plan does not select a source domain
    lc.pop('thread_mill',None)
    if lc['automatic_hole_method']=='thread_mill':lc['automatic_hole_method']='mixed'
    return lc


def _feed(candidate,selected):
    raw=Path(selected['source']).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=selected['sha256']:raise ValueError('Selected library changed')
    parsed=parse_bytes(raw,selected['source'])
    record=next(r for r in parsed['records'] if r['offset']==selected['offset'])
    label=candidate['fields']['tool_parameters']
    children=[v for v in record['children'] if v['label']['value']==label]
    if len(children)!=1:raise ValueError('Selected tool has no unique named process: '+label)
    values,provenance,decoded=process.resolve_feed_fields(candidate['fields'],children[0])
    return dict(values=values,provenance=provenance,decoded=decoded,label=label,child=copy.deepcopy(children[0]),
                tool_source_id=selected['id'],child_offset=children[0]['offset'])


def identify(part,body,a,graph,bound,catalog,out):
    """Shared native query and topology reconciliation, before any operation selection."""
    supplements={role for role in ('frame','hole')
                 if Path(bound[role]['path']).stem.startswith('XC增补-') or
                 'XCWB_supplements' in Path(bound[role]['path']).parts}
    items,matches,hole_matches=template_match.evaluate(a,graph,bound,catalog)
    out['template_matches']=items
    pairs=[]
    if hasattr(part,'CAMFeatures'):
        import xc_trimmed_profile as trim
        topo=regions.Body(a)
        pairs=trim.groups(topo)
        # For prismatic profiles with overlapping countersink/slot arrays
        # retain every direction but avoid repeated general-purpose searches.
        if trim.can_scope(topo,pairs):
            recognition=fbm.scan(part,body,prismatic=True)
        else:recognition=fbm.scan(part,body)
        recognition['threads']=fbm.symbolic_threads(part,body)
        missing=fbm.missing_model_faces(part,body,recognition)
        if missing:recognition['model_supplement']=missing
        for group in recognition['features']:
            native_types={o['type'] for o in group['observations'] if o['mode']=='Parametric'}
            if native_types.intersection({'BOSS_ROUND_STRAIGHT','BOSS_ROUND_STRAIGHT_THREAD'}):
                fbm.attach_round_boss(group,items,a)
            if 'GROOVE_AX_CIRCULAR_RECT' not in native_types:continue
            tags=group['face_tags']
            floors=[f['tag'] for f in a['faces'] if f['tag'] in tags and f['uf_type']==22]
            # A native groove is not a hole and cannot authorize drilling.
            items[:]=[it for it in items if not (it['role']=='frame' and it['kind']=='single_island_floor'
                      and set(it['face_tags'])==set(tags))]
            items.append(dict(role='frame',feature_id='R_'+str(min(tags)),kind='annular_groove',
                face_tags=tags,descriptor=dict(seed_face_tags=floors),source=bound['frame'],
                status='unsupported',block=None,rows=[],execution_ready=False))
        for it in items:
            if it['role']=='hole':
                it['threads']=[r for r in recognition['threads'] if r.get('face_tag') in it['face_tags']]
        template_match.native_arc_slots(recognition,a,bound,items)
        template_match.native_profile_slots(recognition,a,bound,items,matches)
        out['nx_feature_recognition']=fbm.link(recognition,items)
        template_match.resolve_native_holes(items,bound['hole'])
        fbm.native_evidence(recognition,items,a)
        regions.reconcile(recognition,a,items,bound,catalog,matches,template_match)
        if recognition.get('status')=='ok' and 'face_inventory' in recognition:
            fbm.inclined_queries(part,body,recognition,a)
            nx_classification.supplement(a,graph,recognition,items,bound)
            if 'frame' in supplements:
                nx_classification.preview_supplements(a,recognition,items,catalog,matches,template_match)
    recovered=regions.recover_planes(a,graph,items,bound,out.get('nx_feature_recognition',{}))
    if pairs and recognition.get('status')=='ok' and 'face_inventory' in recognition:
        trim.supplement(topo,pairs,items,recognition,bound,nx_classification._insert)
    if hasattr(part,'CAMFeatures') and recognition.get('status')=='ok' and 'face_inventory' in recognition:
        import xc_multiview
        xc_multiview.supplement(topo,recognition,items,bound,nx_classification._insert)
        recovered=[key for key in recovered if any(i['feature_id']==key and
                   i['kind'] in ('top_region','planar_region') for i in items)]
    for it in items:
        if (it.get('block') or '').startswith('XC补-'):
            supplements.add(it['role'])
            it['execution_ready']=False
            if it['role']=='frame':
                if it['kind']=='through_slot':
                    it['descriptor'].setdefault('native_basis','paired_full_height_rims')
                elif it['kind']=='open_pocket':
                    it['descriptor'].setdefault('native_basis','three_straight_wall_edges')
            # A literal length/width/depth row can be an exact CSV match
            # on a confirmed three-wall floor. Keep the matcher's own
            # result, never promote a partial or uncertain candidate.
            straight=False
            if it['block']=='XC补-直壁三边槽' and it['kind']=='open_pocket':
                observed=next((f for f in graph['features'] if f['id']==it['feature_id']),None)
                if observed and not observed.get('unresolved'):
                    sides=[s['role'] for s in observed.get('edge_evidence',[])]
                    straight=(sorted(sides)==['rim_below','wall_above','wall_above','wall_above']
                              and observed.get('family')==13 and observed.get('subtype')==3)
            if it['status']=='matched' and not straight:it['status']='dimension_candidate'
    return items,matches,hole_matches,supplements,recovered


def plan(part,config,core):
    out=core._reply('plan',operations=[],unsupported=[],hole_plan=[],floor_coverage=[],scope_complete=False)
    try:
        c=core._config(config);out['config']=c
        out['process_config']=sequence.resolve_config(c)
        out['hole_sequences']=[]
        channel=None
        bound=validate_sources(c.get('automatic_sources'))
        selected_sources=sequence.sources(out['process_config'],bound) if out['process_config'] is not None or bound else None
        ar=core._analyze_config(part,c);a=out['analysis']=ar['analysis']
        if not ar['ok']:
            out['errors'].extend(ar['errors']);return out
        body=next(b for b in part.Bodies if int(b.Tag)==a['body_tag'])
        native_features.enrich(body,a)
        graph=features.recognize_extended(a);out['automatic_features']=graph
        thread_bindings=hole_intents.bind(c.get('hole_intents',[]),graph)
        out['thread_chains']=[]
        thread_owned_faces=hole_intents.blind_owned_faces(graph,thread_bindings)
        out['blind_thread_face_ownership']=sorted(thread_owned_faces)
        out['blind_thread_exclusions']=[]
        if c.get('frame_strategy_profile')==source_frame.PROFILE:
            return source_frame.plan(part,c,a,graph,core)
        details=out['feature_decomposition']=decomposition.decompose(a,graph)
        decomposition_limits=decomposition_binding.diameter_limits(details)
        out['decomposition_diameter_limits']=copy.deepcopy(list(decomposition_limits.values()))
        floor_passages=decomposition_binding.floor_passage_limits(details)
        out['floor_passage_limits']=copy.deepcopy(list(floor_passages.values()))
        catalog=strategies.load_frame_catalog(interpretation_units='mm',**({'path':bound['frame']['path'],'expected_sha256':bound['frame']['sha256']} if bound else {}))
        if bound:
            items,matches,hole_matches,supplements,recovered=identify(part,body,a,graph,bound,catalog,out)
            out['template_inventory']=template_match.qualify(items,bound)
            out['template_inventory']['frame_regions']=template_match.frame_regions(items,graph)
            out['original_hole_matches']=hole_matches
            out['automatic_strategy_matches']=matches
            # Keep source rows reviewable even when the requested operation
            # class has no geometric adapter. Never turn these into defaults.
            from xc_shape_source_native import QUALIFIED_STRATEGIES
            from xc_hole_strategy import load_hole_table
            ht=load_hole_table(bound['hole']['path'],expected_sha256=bound['hole']['sha256'],interpretation_units='mm')
            review=[]
            if recovered:
                review.append('已补识别 %d 组闭合水平面，请核对装夹及工艺候选'%len(recovered))
            if not any(it.get('face_tags') for it in items):
                review.append('所选原表没有匹配到加工面，请查看边界诊断、模板筛选条件和加工方向')
            if supplements:
                review.append('XC 增补表仅供工艺预览，请核对装夹、选面、刀具和各段深度，未生成刀路')
            native=out.get('nx_feature_recognition',{})
            if native.get('status')=='ok' and 'face_inventory' in native:
                out['feature_coverage']=feature_coverage.build(a,items,native,catalog,ht,template_match)
                layer=out['feature_coverage']
                nx_classification.refine(a,items,native,layer,template_match)
                if layer['geometry_review']['gaps_detected']:
                    review.append('几何识别仍有未归属项，需核对实体、方向和面组')
                if native['face_inventory']['transition_only']:
                    review.append('含未绑定原工序的独立过渡面，需核对加工范围')
            if native.get('status')=='ok' and 'feature_coverage' in out:
                channel=_channel_finish(a,items,c)
            if not channel and any(it.get('descriptor',{}).get('native_basis') and it['kind'] not in ('top_region','planar_region') for it in items):
                review.append('NX 补充特征须单独核对模板及加工方向')
            if any(it.get('descriptor',{}).get('profile_types') for it in items):
                review.append('含异形截面槽，已排除冲突的普通槽底匹配，需单独核对工艺')
            if any(it['kind'] in ('curved_through_slot','curved_blind_slot') for it in items):
                review.append('弧形腰槽须核对曲线边界，未套用直槽工艺')
            if any(h.get('top_down_diameters_nonincreasing') is False for h in a['holes']):
                review.append('含反面台肩，已合并为同一个孔，需分装夹核对')
            if any(x.get('code')=='BLIND_FLOOR_INNER_BOUNDARY' for x in a.get('excluded_cylinders',[])):
                review.append('环槽或含内环底面已排除钻孔，需核对加工区域')
            if bound.get('shape') and bound['shape']['sha256'] not in QUALIFIED_STRATEGIES:
                review.append('外形工序需绑定原生加工区域')
            if catalog.get('source_version')==6 and any(k in c['operations'] for k in ('rough','floor_finish','steep_finish')):
                review.append('V6 框槽原工序待验证')
            if ht['version']!=3 and a['holes'] and 'holes' in c['operations']:
                review.append('所选孔工艺需校验完整序列')
            if review:
                out.update(ok=False,status='template_review',geometry_supported=True,
                           errors=[dict(type='TemplateReview',message='，'.join(review))])
                return out
        else:
            matches={f['id']:strategies.match_feature(f,catalog) for f in graph['features'] if f.get('family') is not None}
        out['automatic_strategy_matches']=matches
        out['automatic_tool_decisions']=[]
        out['automatic_strategy_applications']=[]
        out['geometry_supported']=True;out['uncovered_features']=copy.deepcopy(a['uncovered_features'])
        out['mcs']=dict(origin=c.get('mcs_origin') or [a['bounds'][0],a['bounds'][1],a['bounds'][5]],
                        x_axis=[1.,0.,0.],y_axis=[0.,1.,0.],tool_axis=[0.,0.,1.])
        reach=a['size'][2]+c['stock_top'];eps=2*c['tolerance']+1.e-6
        fs={f['seed_face_tags'][0]:f for f in graph['features'] if f['id'].startswith('F_')}
        fmap={f['tag']:f for f in a['faces']}
        island_proofs={};rectangle_proofs={}
        for region in graph['extensions']['horizontal_regions']:
            proof=islands.plan(region,a,core)
            if proof:island_proofs[region['seed_face_tags'][0]]=proof
            loops=region.get('boundary',{}).get('loops',[])
            if len(loops)>1 and all(l.get('kind')=='polygon' and len(l.get('edge_tags',[]))==4 for l in loops):
                try:
                    rp=rectangles.plan(region,a,core)
                    rectangle_proofs[region['seed_face_tags'][0]]=rp
                except rectangles.Unsupported as exc:
                    out.setdefault('rectangular_island_diagnostics',[]).append(dict(face_tags=region['seed_face_tags'],reason=str(exc)))
        hole_specs=[];groups={k:[] for k in c['operations']};counter=0

        def build(kind,feature,maximum,minimum=0.,analysis=None,route=None,*,tool_family=None,cut_face_tags=None,finish_region=None):
            nonlocal counter
            counter+=1
            identity=feature['id'] if feature else 'BODY'
            shape=tool_family or ('ball' if kind=='shallow_finish' else 'flat')
            decomposition_evidence=[]
            if kind in ('rough','steep_finish','floor_finish'):
                _,decomposition_evidence=decomposition_binding.bound(maximum,decomposition_limits,feature)
                if decomposition_evidence:
                    maximum=min([maximum]+[p['width_mm']-eps for p in decomposition_evidence])
            if kind=='floor_finish' and feature:
                # Opposing vertical walls alone can overestimate a floor that
                # also has sloped walls. Every floor must pass its own XY span.
                maximum=min(maximum,min(feature['xy_span_mm'])-eps)
            floor_passage=next((floor_passages[t] for t in (feature or {}).get('seed_face_tags',[]) if t in floor_passages),None) if kind=='floor_finish' else None
            if floor_passage is not None:maximum=min(maximum,floor_passage['width_mm']-eps)
            island=next((island_proofs.get(t) for t in (feature or {}).get('seed_face_tags',[]) if t in island_proofs),None)
            if island is not None:maximum=min(maximum,island['channel_diameter_bound_mm']-eps)
            rectangle=next((rectangle_proofs[t] for t in (feature or {}).get('seed_face_tags',[]) if t in rectangle_proofs),None)
            if rectangle is not None:maximum=min(maximum,rectangle['channel_diameter_bound_mm']-eps)
            entry_space=None
            if kind=='floor_finish' and feature and feature['kind']=='circular_boss_top':
                # Qualified helical entry uses 10% tool minimum ramp. Reserve
                # that diameter inside the circular cutter-centre orbit. This
                # is an independent selection bound, not an inferred MS rule.
                maximum=min(maximum,(feature['width_mm']-eps)/1.1)
                entry_space=dict(policy='orbit_diameter_above_10_percent_tool_plus_tolerance',
                    floor_diameter_mm=feature['width_mm'],max_tool_diameter_mm=maximum,
                    native_probe='reports/disk_D11_step_0.5_v046_probe.json; reports/disk_D10.0_step4_v046_probe.json',
                    original_policy=False)
            source_kwargs=({'source_path':bound['tool_library']['path']} if bound else
                           {'source_path':selected_sources['library_path']} if selected_sources and kind=='holes' else {})
            decision=(_select_rough(maximum,reach,minimum,c['automatic_rough_family'],**source_kwargs)
                      if kind=='rough' else _select(shape,maximum,reach,minimum,**source_kwargs))
            if kind in ('rough','steep_finish','floor_finish','shallow_finish') and not route:
                decision=_prefer_matching_mill(decision,c,kind)
                if decision.get('tie_policy_note'):out['warnings'].append(decision.pop('tie_policy_note'))
            if finish_region:decision['finish_region']=copy.deepcopy(finish_region)
            if entry_space:decision['circular_disk_entry_space']=entry_space
            decision.update(feature_id=identity,operation_kind=kind,bound_policy='independent conservative native geometry and whole-body flute reach')
            if decomposition_evidence:decision['compound_floor_width_constraints']=decomposition_evidence
            if floor_passage is not None:decision['floor_passage_constraint']=copy.deepcopy(floor_passage)
            out['automatic_tool_decisions'].append(decision)
            if not decision['ok']:
                out['unsupported'].append(dict(kind=kind,feature_id=identity,code='NO_ELIGIBLE_LIBRARY_TOOL',
                    bounds=decision.get('bounds_mm'),required_flute_mm=reach,errors=decision['errors']))
                return []
            selected=copy.deepcopy(decision['selected']);selected['selected_id']=decision['selected_id']
            lc=_local_config(c,selected,kind,counter)
            if (finish_region or {}).get('area_containment')=='all':
                limit=lc['surface_stepover']*math.sin(math.radians(c['steep_angle']))
                lc['finish_stepdown']=min(lc['finish_stepdown'],limit)
                finish_region=copy.deepcopy(finish_region)
                finish_region['vertical_step_policy']=dict(
                    rule='min(requested and tool bound, surface_stepover * sin(steep_angle))',
                    stepdown_mm=lc['finish_stepdown'],surface_spacing_bound_is_local_planar=True,
                    whole_surface_tolerance_certified=False)
                decision['finish_region']=copy.deepcopy(finish_region)
            route_evidence=None
            if route:
                route_evidence=dict(feature_id=identity,candidate_id=route['id'],source=route['source'],
                    original_subtype=route['subtype'],original_tool=route['fields']['tool_name'],
                    selected_tool=selected['name'],selection='unique conservative feature block + constrained automatic library tool',
                    original_semantics_complete=False,applied=False,unapplied_fields=dict(route['fields']))
                try:
                    inherited=_feed(route,selected)
                    lc.update(inherited['values']);route_evidence['feed_process']=inherited
                    route_evidence['unapplied_fields']={k:v for k,v in route['fields'].items()
                        if k not in ('template','subtype','spindle_rpm','cut_feed','tool_parameters')}
                except (ValueError,KeyError,StopIteration) as exc:
                    route_evidence['feed_diagnostic']=str(exc)
                out['automatic_strategy_applications'].append(route_evidence)
            sub=core._plan_manual(part,lc,_analysis=analysis or a)
            out['unsupported'].extend(sub['unsupported']);out['warnings'].extend(sub['warnings'])
            if not sub['ok']:
                out['unsupported'].append(dict(kind=kind,feature_id=identity,code='NATIVE_ROUTE_PLAN_REJECTED',errors=sub['errors']))
                return []
            for spec in sub['operations']:
                spec.update(auto_config=copy.deepcopy(lc),auto_tool=copy.deepcopy(selected),automatic_feature_id=identity,
                    parameter_policy='source tool D/R/L/FL; current numeric inputs bounded to selected tool; matched source S/F only when named child resolved')
                if kind in ('steep_finish','shallow_finish') and (selected['type_code']==102 or selected.get('radius_basis')=='UF_MILL_BALL_DIAMETER'):
                    spec['finishing_step_policy']=dict(source='independent automatic ball finishing',
                        requested_surface_stepover_mm=c['surface_stepover'],
                        requested_finish_stepdown_mm=c['finish_stepdown'],
                        tool_diameter_fraction=.05,
                        actual_surface_stepover_mm=lc['surface_stepover'],
                        actual_finish_stepdown_mm=lc['finish_stepdown'],
                        surface_tolerance_certified=False)
                if cut_face_tags is not None:
                    wanted=set(cut_face_tags)
                    if not wanted or not wanted.issubset(set(spec['face_tags'])):
                        raise ValueError('Finishing region is not a subset of the fresh native cut area')
                    spec['face_tags']=[tag for tag in spec['face_tags'] if tag in wanted]
                    spec['finish_region']=copy.deepcopy(finish_region)
                if decomposition_evidence:spec['compound_floor_width_constraints']=copy.deepcopy(decomposition_evidence)
                if floor_passage is not None:spec['floor_passage_constraint']=copy.deepcopy(floor_passage)
                if kind=='floor_finish' and island is None and rectangle is None:
                    step=open_step.classify(a,spec,selected)
                    if step:spec['open_step']=step
                if kind=='floor_finish' and island is not None:spec['multiple_circular_islands']=copy.deepcopy(island)
                if kind=='floor_finish' and rectangle is not None:
                    rectangles.assert_diameter(rectangle,selected['dimensions_mm']['D'],c['tolerance'])
                    spec['rectangular_islands']=copy.deepcopy(rectangle)
                if route:
                    if kind not in ('rough','steep_finish') or feature['kind'] not in ('closed_pocket','open_pocket'):
                        raise ValueError('Unqualified automatic original-template region')
                    walls=feature['side_face_tags']
                    if feature['kind']=='open_pocket':
                        walls=[e['adjacent_face'] for e in feature['edge_evidence'] if e['role']=='wall_above']
                        if len(walls)!=1 or feature['subtype']!=5:raise ValueError('Open step needs one wall')
                    tags=walls+(feature['seed_face_tags'] if kind=='rough' else [])
                    spec.update(template=core._templates.TYPE,subtype=route['subtype'],
                        face_tags=sorted(set(tags)),template_source=core._templates.evidence(),
                        automatic_strategy=copy.deepcopy(route_evidence))
                    route_evidence['applied']=True;spec['automatic_strategy']['applied']=True
                    if kind=='rough' and route_evidence.get('feed_process'):
                        spec['source_fields_pending']=dict(row_id=route['id'],raw_fields=copy.deepcopy(route['fields']),
                            child=copy.deepcopy(route_evidence['feed_process']['child']),
                            source=dict(strategy=route['source'],library_sha256=selected['sha256'],
                                tool_id=selected['id'],child_offset=route_evidence['feed_process']['child_offset']))
            return sub['operations']

        # Holes are planned first so shoulders can refer to this exact request's
        # lower+upper StepRun, but execution remains in canonical core order.
        if 'holes' in groups:
            feature_rows=graph['features']
            if c['hole_strategy_profile']==sequence.PROFILE:
                full=sequence.plan_all(part,a,graph,c,out['process_config'])
                out['hole_sequences']=full['sequences'];out['original_hole_matches']=full['matches']
                out['automatic_tool_decisions'].extend(full['decisions']);hole_specs.extend(full['specs'])
                if not full['ready']:
                    out['unsupported'].append(dict(kind='holes',code='UNSUPPORTED_FULL_SOURCE_CHAIN',
                        reason='Every matched row is required; no numeric-only or milling fallback'))
                feature_rows=[]
            if c['automatic_hole_method']=='countersink':
                cs=countersink.plan_all(a,c);hole_specs.extend(cs['operations'])
                out['unsupported'].extend(cs['unsupported']);out['automatic_tool_decisions'].extend(cs['decisions'])
                out['countersink_features']=cs['features'];feature_rows=[]
            # The numeric and milling paths must not rescue a fragment rejected
            # by the original table. Reconcile before selecting any tool.
            singles=[f for f in feature_rows if f.get('kind')=='through_bore' and 'hole_index' in f]
            _, axial_issues=template_match._hole_inputs(a,dict(features=singles))
            for feature in feature_rows:
                if not feature['id'].startswith('H_'):continue
                if feature['id'] in axial_issues:
                    out['unsupported'].append(dict(kind='holes',feature_id=feature['id'],
                        code=axial_issues[feature['id']]))
                    continue
                if feature['id'] in thread_bindings:
                    chain=hole_intents.plan(feature,thread_bindings[feature['id']],c,len(hole_specs)+1,reach)
                    hole_specs.extend(chain['operations']);out['automatic_tool_decisions'].extend(chain['decisions'])
                    out['thread_chains'].append(chain['chain'])
                    continue
                if c['automatic_hole_method']=='thread_mill':
                    threaded=threadmill.plan(feature,c,len(hole_specs)+1,reach)
                    out['automatic_tool_decisions'].append(threaded['decision'])
                    hole_specs.extend(threaded['operations']);out['unsupported'].extend(threaded['unsupported'])
                    continue
                matched=((sequence.match(a,feature['hole_index'],selected_sources) if selected_sources else
                          hole_process.match(a,feature['hole_index'],c['hole_strategy_profile']))
                         if c['hole_strategy_profile'] is not None else None)
                if matched is not None:out.setdefault('original_hole_matches',{})[feature['id']]=matched
                cycle=sequence.numeric_cycle(feature,c,len(hole_specs)+1,reach,out['process_config'])
                if cycle['decision'] is not None:out['automatic_tool_decisions'].append(cycle['decision'])
                if cycle['handled']:
                    hole_process.apply(cycle['operations'],matched)
                    hole_specs.extend(cycle['operations']);out['unsupported'].extend(cycle['unsupported'])
                    continue
                h=feature['hole'];lower=min(s['diameter'] for s in h['segments'])
                minimum=lower/2+eps
                if len(h['segments'])==2:
                    minimum=max(minimum,(max(s['diameter'] for s in h['segments'])-lower)/2+eps)
                ha=copy.deepcopy(a);ha['holes']=[h];ha['excluded_cylinders']=[]
                new_specs=build('holes',feature,lower-eps,minimum,analysis=ha)
                hole_process.apply(new_specs,matched)
                hole_specs.extend(new_specs)
            groups['holes']=hole_specs;out['hole_plan']=copy.deepcopy(a['holes'])
            for excluded in a['excluded_cylinders']:
                if c['automatic_hole_method']!='countersink' and excluded['code'] not in ('EXTERNAL_CYLINDER_OR_BOSS','OPEN_CYLINDRICAL_SURFACE'):
                    out['unsupported'].append(dict(kind='holes',**excluded))
        widths=[f['width_mm'] for f in graph['features'] if f['kind'] in ('closed_pocket','open_pocket')]
        for region in graph['extensions']['horizontal_regions']:
            if region['independent_kind']=='sloped_wall_region' and all(
                    s.get('upward_section_change')=='widens' for s in region['side_evidence']):
                face=fmap[region['seed_face_tags'][0]]
                widths.append(min(face['bounds'][j+3]-face['bounds'][j] for j in (0,1)))
        curved=[2*f['radius'] for f in a['faces'] if f['uf_type'] in (16,18)
                and f['sense']==-1 and f['radius']>0
                and not any(f['tag'] in h['face_tags'] for h in a['holes'])]
        global_max=min(widths+curved+[p['channel_diameter_bound_mm'] for p in island_proofs.values()]+[p['channel_diameter_bound_mm'] for p in rectangle_proofs.values()]+[min(a['size'][:2])])-eps
        # Native B-spline faces need one complete-face area pass when both
        # finishing stages are requested. A separate empty SteepOnly operation
        # must not abort an otherwise machinable shallow freeform part.
        full_surface_tags=({f['tag'] for f in a['faces'] if f['uf_type']==43}
                           if {'steep_finish','shallow_finish'}.issubset(groups) else set())
        for kind in ('rough','steep_finish','shallow_finish'):
            if kind not in groups:continue
            maximum=global_max
            if kind=='shallow_finish':
                if not core._shallow_candidates(a['faces'],c['steep_angle']):continue
                maximum=global_max
            if kind=='steep_finish':
                # Fresh native face classes choose a tool family, not feature labels.
                hole_faces={tag for h in a['holes'] for tag in h['face_tags']}
                curved_faces={tag for tag in core._shallow_candidates(a['faces'],c['steep_angle'])
                              if fmap[tag]['uf_type']!=22 and tag not in hole_faces and tag not in full_surface_tags}
                steep_faces={f['tag'] for f in a['faces'] if
                             f['uf_type']!=22 or abs(f['normal'][2])<=math.cos(math.radians(c['steep_angle']))}
                owned_holes=set(hole_faces) if bound and 'holes' in groups else set()
                owned_holes.update(t for f in graph['features'] if f['id'] in thread_bindings for t in f['hole']['face_tags'])
                out['hole_wall_exclusions']=sorted(steep_faces & owned_holes)
                wall_faces=steep_faces-curved_faces-full_surface_tags-thread_owned_faces-owned_holes
                wall_max=min([maximum]+[p['width_mm']-eps for p in floor_passages.values()])
                if wall_faces:
                    groups[kind].extend(build(kind,None,wall_max,cut_face_tags=wall_faces,
                        finish_region=dict(kind='walls',tool_family='flat',
                            passage_constraints=copy.deepcopy(list(floor_passages.values())),
                            policy='fresh steep wall faces; admitted floor passages also constrain wall access')))
                if curved_faces:
                    groups[kind].extend(build(kind,None,maximum,tool_family='ball',cut_face_tags=curved_faces,
                        finish_region=dict(kind='curved_surfaces',tool_family='ball',
                            policy='ball Z-level finish on the curved subset; native steep containment retained')))
            elif kind=='shallow_finish' and channel:
                groups[kind].extend(build(kind,None,min(maximum,2*channel['radius_mm']-eps),
                    tool_family='ball',cut_face_tags=[channel['face_tag']],finish_region=channel))
            elif kind=='shallow_finish' and full_surface_tags:
                groups[kind].extend(build(kind,None,maximum,cut_face_tags=full_surface_tags,
                    finish_region=dict(kind='bspline_complete_faces',tool_family='ball',
                        area_containment='all',overlap_angle_degrees=min(5.,c['steep_angle'],90.-c['steep_angle']),policy='native +Z AREA_MILL over complete B-spline cut faces; no sampled-angle omission; accessibility/coverage not certified')))
                remaining=set(core._shallow_candidates(a['faces'],c['steep_angle']))-full_surface_tags
                if remaining:
                    groups[kind].extend(build(kind,None,maximum,cut_face_tags=remaining,
                        finish_region=dict(kind='remaining_shallow_faces',tool_family='ball',area_containment='nonsteep')))
            else:
                groups[kind].extend(build(kind,None,maximum))
            # Regional refinement follows the conservative body pass. It really
            # binds original matched templates to the pocket's fresh native faces.
            # Unresolved source entry/trim/offset rules are NOT claimed reproduced.
            if kind in ('rough','steep_finish') and c['template_profile']=='ms_frame_v1':
                for f in graph['features']:
                    step=bool(bound and f['kind']=='open_pocket' and f.get('subtype')==5 and
                              len(f.get('edge_evidence',[]))==4 and
                              sorted(e['role'] for e in f['edge_evidence'])==['rim_below']*3+['wall_above'])
                    if (not step and f['kind']!='closed_pocket') or f['unresolved']:continue
                    match=matches.get(f['id'],{})
                    rows=[r for r in match.get('candidates',[]) if r['selected'] and r['kind']==kind]
                    if len(rows)!=1:continue
                    row=rows[0]
                    expected='CavityMilling' if kind=='rough' else 'ZLevelMilling'
                    if row.get('expected_nx_type') not in (expected,'NXOpen.CAM.'+expected):continue
                    groups[kind].extend(build(kind,f,f['width_mm']-eps,route=row))
        if bound and 'steep_finish' in groups:
            # Let qualified regional Z-level operations own their walls. Keep the
            # full-body rough pass, and retain every unclaimed finishing face.
            steep=groups['steep_finish']
            owned={t for op in steep if op.get('automatic_strategy',{}).get('applied') for t in op['face_tags']}
            out['regional_wall_exclusions']=[]
            for op in list(steep):
                if op.get('finish_region',{}).get('kind')!='walls':continue
                removed=owned.intersection(op['face_tags'])
                if not removed:continue
                out['regional_wall_exclusions'].extend(sorted(removed))
                op['face_tags']=[t for t in op['face_tags'] if t not in removed]
                if not op['face_tags']:steep.remove(op)
        if 'floor_finish' in groups:
            for tag in a['horizontal_face_tags']:
                if tag in thread_owned_faces:
                    out['blind_thread_exclusions'].append(dict(face_tag=tag,owner='explicit_blind_thread_chain',policy='omit generic floor milling to retain pilot stock and blind bottom clearance'))
                    continue
                face=fmap[tag];f=fs[tag]
                shoulder=core._floor_annular_shoulder(face,a['holes'],fmap)
                if shoulder is not None:
                    upper=[s for s in hole_specs if s.get('stage_order')==2 and s.get('segment_count')==2]
                    coverage=None
                    for spec in upper:
                        pair=[s for s in hole_specs if s.get('plan_id')==spec['plan_id']]
                        coverage=core._shoulder_cleanup_plan(face,shoulder,a,dict(ops=pair),spec['auto_config'])
                        if coverage is not None:break
                    if coverage is None:out['unsupported'].append(dict(kind='floor_finish',face_tags=[tag],code='ANNULAR_SHOULDER_BOUNDARY_UNVALIDATED'))
                    else:out['floor_coverage'].append(coverage)
                    continue
                minimum=f['width_mm']/2 if f['kind']=='circular_boss_top' else 0.
                fa=copy.deepcopy(a);fa['horizontal_face_tags']=[tag]
                groups['floor_finish'].extend(build('floor_finish',f,f['width_mm']-eps,minimum,analysis=fa))
        out['operations']=[s for kind in c['operations'] for s in groups[kind]]
        if (c['hole_strategy_profile']==sequence.PROFILE or c['automatic_hole_method']=='thread_mill') and out['unsupported']:
            out.update(ok=False,status='unsupported_full_source_chain',operations=[],scope_complete=False)
            if c['automatic_hole_method']=='thread_mill':out['status']='unsupported_thread_milling'
            return out
        if bound and 'shape' in bound:
            import xc_shape_source_native as exterior
            if c['face_policy'] is not None:raise ValueError('外形模板与面保护组合尚未验证，请分开规划')
            out['operations']=exterior.automatic_plan(bound,a,c)+out['operations']
        hole_intents.attach_stock(out,thread_bindings)
        assembly.attach_plan(out,c)
        if c['face_policy'] is not None:
            for spec in out['operations']:
                spec['auto_config']['tolerance']=c['face_policy']['tolerance_mm']
            out['face_protection']=protection.plan(a,graph,out['operations'],c['face_policy'])
        out['warnings']=list(dict.fromkeys(out['warnings']+[
            'Independent fixed +Z automatic planner; no tool-holder accessibility or full material coverage certificate.',
            'Original matching is conservative and incomplete. Regional matched passes supplement a body pass; unresolved rules are disclosed.',
            'Largest eligible tool is not a guarantee of corner cleanup. No arbitrary freeform/direction or assembly support.']))
        out.update(ok=True,status='planned_with_unsupported' if out['unsupported'] else 'planned',scope_complete=not out['unsupported'])
    except Exception as exc:core._core._failure(out,exc)
    return out
