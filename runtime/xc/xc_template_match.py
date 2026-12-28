"""Bound template matching on fresh +Z topology, shared by preview and generate.

Rows are source candidates. Only explicit native adapter evidence earns credit.
"""
import copy
import math
from pathlib import Path

import xc_feature_recognition as geo
import xc_auto_strategy as strategies
import xc_frame_source_metrics as metrics
import xc_frame_source_matching as frames
import xc_hole_matching as holes
import xc_shape_source_program as shape


def base_wall_evidence(a):
    """Identify four outer planes next to a real rectangle, even when their
    upper edges are trimmed by a scallop. Not a projected-boundary approval.
    """
    if a.get('units')!='mm' or not a.get('edges') or not a.get('body_tag'):return {}
    b=a['bounds'];tol=1e-6
    def same(a,b):return len(a)==len(b) and math.dist(a,b)<tol
    faces={f['tag']:f for f in a['faces']}
    if len(faces)!=len(a['faces']):return {}
    base=[f for f in faces.values() if f['uf_type']==22 and same(f['normal'],[0,0,-1])
          and same(f['bounds'],b[:5]+[b[2]])]
    if len(base)!=1:return {}
    bottom=base[0];walls=[];edges=[]
    for axis in (0,1):
        side=1-axis
        for end in (0,1):
            lo=list(b[:3]);lo[axis]=b[axis+3*end]
            hi=lo.copy();hi[side]=b[side+3]
            matches=[e for e in a['edges'] if e['tag'] in bottom['edge_tags'] and
                     e.get('linear') and not e.get('circular') and e['body_tag']==a['body_tag']
                     and len(e['vertices'])==2 and any(same(v[0],lo) and same(v[1],hi)
                     for v in (e['vertices'],e['vertices'][::-1]))]
            if len(matches)!=1:return {}
            edge=matches[0];ids=edge['face_tags']
            if len(ids)!=2 or bottom['tag'] not in ids:return {}
            wall=faces.get(ids[1-ids.index(bottom['tag'])])
            normal=[0,0,0];normal[axis]=2*end-1
            if not wall or wall['uf_type']!=22 or not same(wall['normal'],normal) or edge['tag'] not in wall['edge_tags']:return {}
            box=wall['bounds']
            if not same(box[:3],lo) or not same(box[3:5],hi[:2]) or not b[2]+tol<box[5]<=b[5]+tol:return {}
            walls.append(wall['tag']);edges.append(edge['tag'])
    if len(set(walls))!=4 or len(set(edges))!=4:return {}
    return dict(base_wall_tags=sorted(walls),base_edge_tags=sorted(edges),base_face_tag=bottom['tag'],
                wall_scope='review only; bottom-adjacent walls, no projected boundary authorization')


def _slot_shape(loop):
    dims=geo._rounded_shape(loop)
    if dims:return dims
    ss=loop['segments']
    if len(ss)!=4 or loop['kind']!='polygon':return
    lengths=[math.dist(s['start'],s['end']) for s in ss]
    if any(abs(geo._dot(geo._tangent(s),geo._tangent(ss[(i+1)%4])))>1.e-7
           or abs(lengths[i]-lengths[(i+2)%4])>geo.TOL for i,s in enumerate(ss)):return
    return dict(kind='rectangular',width_mm=min(lengths),length_mm=max(lengths),corner_radius_mm=0.)


def through_slots(a):
    """Require opposed inner contours joined by exactly the same unbroken walls."""
    faces={f['tag']:f for f in a['faces']}
    edges={e['tag']:e for e in a['edges']}
    loops={}
    for f in faces.values():
        if f['uf_type']!=22 or abs(f['normal'][2])<.9999999 or len(f['edge_tags'])<5:continue
        boundary=geo.analyze_face_boundary(a,f['tag'],allow_bottom=True,rounded_nesting=True)
        if boundary['status']!='proven':continue
        for loop in boundary['loops'][1:]:
            dims=_slot_shape(loop)
            if not dims:continue
            adj=[next(t for t in edges[i]['face_tags'] if t!=f['tag']) for i in loop['edge_tags']]
            if len(set(adj))!=len(adj):continue
            loops.setdefault(tuple(sorted(adj)),[]).append((f,loop,dims))
    for tags,pair in loops.items():
        if len(pair)!=2:continue
        (top,t,d),(bottom,b,d2)=sorted(pair,key=lambda p:-p[0]['normal'][2])
        high=top['bounds'][2];low=bottom['bounds'][2]
        if high<=low+geo.TOL or bottom['normal'][2]>=0 or top['normal'][2]<=0:continue
        if d['kind']!=d2['kind'] or any(abs(d[k]-d2[k])>geo.TOL for k in ('length_mm','width_mm','corner_radius_mm')):continue
        def wall(tag):
            f=faces[tag];es=f['edge_tags']
            if (len(es)!=4 or abs(f['bounds'][2]-low)>geo.TOL or abs(f['bounds'][5]-high)>geo.TOL
                    or len(set(es)&set(t['edge_tags']))!=1 or len(set(es)&set(b['edge_tags']))!=1):return False
            if not ((f['uf_type']==22 and abs(f['normal'][2])<1.e-7) or
                    (f['uf_type']==16 and abs(f['direction'][2])>.9999999 and f['sense']==-1)):return False
            for i in set(es)-set(t['edge_tags'])-set(b['edge_tags']):
                e=edges.get(i)
                if not e or not e['linear'] or len(e['vertices'])!=2 or not set(e['face_tags'])<=set(tags):return False
                if not geo._adjacent(a,f,e,faces)[0]:return False
                v,w=e['vertices']
                if math.dist(v[:2],w[:2])>geo.TOL or abs(abs(v[2]-w[2])-(high-low))>geo.TOL:return False
            return True
        if not all(wall(tag) for tag in tags):continue
        cap=d['kind']=='capsule_slot'
        yield dict(id='T_'+str(tags[0]),kind='through_capsule_slot' if cap else 'through_slot',
                   family=14,subtype=int(cap),depth_mm=high-low,length_mm=d['length_mm'],width_mm=d['width_mm'],
                   inner_radius_mm=d['corner_radius_mm'],seed_face_tags=list(tags),side_face_tags=list(tags),
                   entry_face_tag=top['tag'],exit_face_tag=bottom['tag'],unresolved=[],
                   classification_source='paired internal loops and reciprocal full-height vertical walls')



def _outer_rectangle(region):
    """Use actual ordered edges, not global XY bounds or the island passage.
    No deduction from unproven loops, clipped corners or nonrectangular floors.
    """
    boundary=region.get('boundary',{})
    loops=[s for s in boundary.get('loops',[]) if s.get('nesting_depth')==0]
    if boundary.get('status')!='proven' or len(loops)!=1:return
    loop=loops[0];edges=loop['segments']
    if len(edges)!=4 or any(e['kind']!='line' for e in edges):return
    if any(math.dist(a['end'],b['start'])>geo.TOL for a,b in zip(edges,edges[1:]+edges[:1])):return
    v=[[y-x for x,y in zip(e['start'],e['end'])] for e in edges]
    dims=[math.hypot(*vec) for vec in v]
    if any(not math.isfinite(x) or x<=geo.TOL for x in dims):return
    if any(math.hypot(*(x+y for x,y in zip(v[i],v[i+2])))>geo.TOL for i in (0,1)):return
    if abs(sum(x*y for x,y in zip(v[0],v[1])))>1.e-7*dims[0]*dims[1]:return
    if not math.isclose(abs(loop['area_mm2']),dims[0]*dims[1],rel_tol=1e-8,abs_tol=geo.TOL):return
    l,w=sorted(dims[:2],reverse=True)
    return dict(length_mm=l,width_mm=w,dimension_basis='ordered_outer_rectangle',
                outer_edge_tags=[e['edge_tag'] for e in edges])

def frame_features(a,g):
    regions={r['feature_id']:r for r in g['extensions']['horizontal_regions']}
    for f in g['features']:
        if not f['id'].startswith('F_') or f['kind']=='blind_bore_floor':continue
        region=regions.get(f['id'],{})
        k=region.get('independent_kind')
        if k=='rounded_open_pocket' and region['depth_mm']>geo.TOL:
            d=region['dimensions']
            yield dict(f,kind='open_pocket',family=13,subtype=3,width_mm=d['width_mm'],length_mm=d['length_mm'],
                       inner_radius_mm=d['corner_radius_mm'],depth_mm=region['depth_mm'],side_face_tags=region['side_face_tags'],
                       unresolved=[],classification_source=d['proof'])
            continue
        if k in ('rounded_rectangular_pocket','capsule_slot') and region['depth_mm']>geo.TOL:
            d=region['dimensions']
            high=[s['height_above_seed_mm'] for s in region['side_evidence']]
            if high and max(high)-min(high)<=geo.TOL and all(s['role']=='wall' for s in region['side_evidence']):
                yield dict(f,kind=k,family=12,subtype=int(k=='capsule_slot'),width_mm=d['width_mm'],
                           length_mm=d['length_mm'],inner_radius_mm=d['corner_radius_mm'],depth_mm=region['depth_mm'],
                           side_face_tags=region['side_face_tags'],unresolved=[],classification_source=d['proof'])
                continue
        if k in ('single_island_floor','multi_island_floor','closed_planar_region') and region.get('depth_mm',0)>geo.TOL:
            rect=_outer_rectangle(region)
            if rect:
                # A measured outline is not cutter clearance. Leave the
                # conservative width in the independent planning graph.
                f=dict(f,**rect)
        if k in ('single_island_floor','multi_island_floor'):
            # An island is protected material. Do not use its width as a
            # certified outer-pocket metric, nor claim a usable corner radius.
            yield dict(f,kind=k,family=12,subtype=0,side_face_tags=region['side_face_tags'],
                       island_count=region['island_count'],classification_source='inner island walls with enclosed seed floor')
        elif f.get('family') is not None:yield f
        elif k in ('closed_planar_region','concave_planar_region'):
            wall=[s for s in region['side_evidence'] if s['nesting_depth']==0]
            if wall and all(s['role']=='wall' for s in wall):
                yield dict(f,kind=k,family=12,subtype=0,side_face_tags=region['side_face_tags'],
                           depth_mm=region['depth_mm'],classification_source='closed outer walls, independent region')
    yield from through_slots(a)


def _frame_match(a,f,table):
    item=metrics.attach(f,a)
    if (f['kind'] in ('rounded_rectangular_pocket','capsule_slot','through_slot','through_capsule_slot')
            or (f['kind']=='open_pocket' and 'inner_radius_mm' in f and f.get('subtype')==3)):
        r=f['inner_radius_mm']
        item['source_feature_size_raw']=2*r if r else .01
        item['source_slope_raw']=0.
        item['source_metric_evidence'].update(status='analytic_candidate_only',S=item['source_feature_size_raw'],
                                              reason='tangent equal-radius loop or straight through rectangle')
    if table.get('source_version')==6:
        return strategies.match_feature(item,table,selection_policy=frames.POLICY)
    return strategies.match_feature(item,table)


def _row(r):
    f=r['fields']
    return dict(id=r['id'],line=r['source']['line'],name=f['name'],template=f['template'],subtype=f['subtype'],
                tool=f['tool_name'],process_type=f['process_type'],hole_segment=f.get('hole_segment'),row_sha256=r['source'].get('row_sha256'))


def _counterbore_preview(m,ref):
    # A source-specific depth convention can still be unresolved. Show a
    # candidate only if both the per-stage depth and the accumulated depth
    # pass every filter. Never modify the executable hole matcher or its rows.
    if m.get('status')!='unknown':return None
    f=m.get('feature',{})
    if f.get('family')!=13 or len(f.get('segments',[]))!=2:return None
    if f['source'].get('geometry_adapter')!='two-stage axial through counterbore with annular shoulder':return None
    viable=[c for c in m['candidates'] if c['status']!='rejected']
    if len(viable)!=1:return None
    c=viable[0]
    if (c['diagnostics']!=['MULTI_DEPTH_OR_SELECTOR_UNQUALIFIED'] or c['tier']!='generic' or
        not c['row_ids'] or any(s['status']!='matched' for s in c['segment_checks'])):return None
    table=holes.load_hole_table(ref['path'],expected_sha256=ref['sha256'],interpretation_units='mm')
    if table['version']!=4:return None
    block=next(b for b in table['blocks'] if b['id']==c['block_id'])
    limits=[];total=0.
    for s,observed,test in zip(block['segments'],f['segments'],c['segment_checks']):
        if observed['end_extension_present']:return None
        total+=observed['cylinder_depth_mm']
        if test['depth_filter_enabled'] and holes._outside(total,*s['depth_range']):return None
        limits.append(dict(line=s['line'],diameter_mm=observed['diameter_mm'],depth_mm=observed['cylinder_depth_mm'],
                           cumulative_mm=total,range_mm=s['depth_range']))
    return block,[r for r in table['rows'] if r['block_id']==block['id']],limits


def _shoulders(a,h):
    # Join only the intervening horizontal annulus of each adjacent pair.
    faces={f['tag']:f for f in a['faces']}
    out=[]
    for top,bottom in zip(h['segments'],h['segments'][1:]):
        if abs(top['bottom_z']-bottom['top_z'])>geo.TOL:return []
        adjacent=[f['tag'] for f in faces.values() if f['uf_type']==22 and len(f['edge_tags'])==2
                  and abs(f['direction'][2])>.999999 and abs(f['point'][2]-top['bottom_z'])<=geo.TOL
                  and all(set(f['edge_tags']) & set(faces[s['face_tag']]['edge_tags']) for s in (top,bottom))]
        if len(adjacent)!=1 or adjacent[0] in out:return []
        out.extend(adjacent)
    return out


def single_bore_rejection(analysis, index, feature):
    """Reject a bore fragment before either standalone table selection policy."""
    if feature['family'] == 11 and not feature['source'].get('conical_entry'):
        # Reconstruct the same measured input used by template evaluation. A
        # cylinder can have full trims but still be part of a larger bore.
        h = analysis['holes'][index-1]
        candidate = dict(id=feature['id'], kind='through_bore', hole=h, hole_index=index,
                         seed_face_tags=h['face_tags'], depth_mm=h['depth'],
                         width_mm=feature['segments'][0]['diameter_mm'])
        _, issues = _hole_inputs(analysis, dict(features=[candidate]))
        if issues:
            return dict(schema=holes.SCHEMA, ok=False, status='invalid', rows=[],
                        selected_block=None, candidates=[], native_verified=False,
                        freshness_verified=False, original_semantics_complete=False,
                        original_winner_id=None, evidence=copy.deepcopy(holes.EVIDENCE),
                        errors=[dict(code=issues[feature['id']], detail='Single through bore failed axial reconciliation')])
    return None


def _hole_inputs(a,g):
    """Reconcile graph indices and the current body before matching any hole.

    The normal identify path has the analysis here, before FBM adds its
    observations. Carry the measured entrance in the existing descriptor so
    the historical two-argument resolver can compare it after linking.
    """
    from xc_feature_coverage import axial_diagnostics
    from xc_multiview import REJECT
    pairs=[];issues={};indices={}
    for f in g['features']:
        if 'hole_index' not in f:continue
        h=f['hole'];key=f['id']
        reverse=h.get('top_down_diameters_nonincreasing') is False
        kind='reverse_stepped_bore' if reverse else f['kind']
        try:shoulder=_shoulders(a,h) if len(h['segments'])>1 else []
        except REJECT:
            if len(h['segments'])<2:raise
            shoulder=[]
            issues[key]='AXIAL_BODY_INCOMPLETE'
        d=dict(diameter_mm=f['width_mm'],depth_mm=f['depth_mm'],segments=len(h['segments']),
               axial_segments=copy.deepcopy(h['segments']),shoulder_face_tags=shoulder,
               seed_face_tags=f['seed_face_tags'],cone_face_tags=[])
        it=dict(role='hole',feature_id=key,kind=kind,descriptor=d,
                face_tags=f['seed_face_tags']+h.get('bottom_face_tags',[])+shoulder)
        pairs.append((f,it))
        index=f['hole_index']
        if type(index) is not int or not 1<=index<=len(a.get('holes',[])):
            issues[key]='AXIAL_MAPPING_CONFLICT'
            continue
        source=a['holes'][index-1]
        if index in indices:
            issues[indices[index]]=issues[key]='AXIAL_DUPLICATE_MAPPING'
            continue
        indices[index]=key
        # A conical end is classified by the existing topology adapter, not
        # by the raw cylinder inventory. Recreate that projection from this
        # body before comparing the graph. Never trust a supplied cone flag.
        if source.get('kind')=='unknown' and h.get('kind') in ('through','blind'):
            try:
                projected=holes.normalized_hole(a,index)
                field,label=('conical_entry','countersunk_through_bore') if h['kind']=='through' else ('conical_bottom','cone_bottom_bore')
                cone=projected.get(field)
                if (not cone or projected!=h or f['kind']!=h['kind']+'_bore'
                        or key!='H_%03d'%index or f['seed_face_tags']!=source['face_tags']
                        or f['width_mm']!=projected['segments'][0]['diameter'] or f['depth_mm']!=projected['depth']
                        or any(type(t) is not int for t in f['seed_face_tags'])
                        or source.get('crossing_face_tags') or source.get('conical_entry') or source.get('conical_bottom')):
                    raise ValueError('unbound cone')
                # Also verify the wall, both interfaces, and their identity.
                proof=holes.feature_from_analysis(a,index)
                if proof['id']!=key or proof['source'].get(field)!=cone:
                    raise ValueError('unbound cylinder')
                it['kind']=kind=label
                source=projected
            except REJECT:
                issues[key]='AXIAL_MAPPING_CONFLICT'
                continue
        if (source['face_tags']!=h['face_tags'] or h['face_tags']!=f['seed_face_tags']
                or 'kind' in source and (source['kind']!=h.get('kind') or f['kind']!='%s_bore'%source['kind'])):
            issues[key]='AXIAL_MAPPING_CONFLICT'
            continue
        # A fresh graph owns a copy of its indexed hole. Equal diameters do
        # not allow two user selections to exchange their topology or axis.
        if len(source.get('segments',[]))==1:
            if any(h.get(k)!=source.get(k) for k in (
                    'segments','termination','through','center','depth','entry_z','bottom_z',
                    'entry_face_tags','exit_face_tags','bottom_face_tags','top_down_diameters_nonincreasing')):
                issues[key]='AXIAL_MAPPING_CONFLICT'
                continue
            if kind=='through_bore':d['entry_center_mm']=copy.deepcopy(h.get('center'))
        if kind=='stepped_through_bore':
            if any(source.get(k)!=h.get(k) for k in ('entry_face_tags','exit_face_tags')):
                issues[key]='AXIAL_MAPPING_CONFLICT'
                continue
            if not {'center','entry_z','bottom_z','depth','through','termination',
                    'top_down_diameters_nonincreasing'}<=source.keys():
                issues[key]='AXIAL_BODY_INCOMPLETE'
            else:d['entry_center_mm']=copy.deepcopy(h.get('center'))
    for key,issue in axial_diagnostics([it for _,it in pairs],a).items():
        if issue=='AXIAL_DUPLICATE_MAPPING' or issues.get(key) not in ('AXIAL_MAPPING_CONFLICT','AXIAL_DUPLICATE_MAPPING'):
            issues[key]=issue
    return pairs,issues


def evaluate(a,g,refs,table):
    items=[];matches={};hm={}
    def add(role,ident,kind,tags,status,block,rows,**extra):
        source=copy.deepcopy(refs[role]) if role=='hole' else refs[role]
        items.append(dict(role=role,feature_id=ident,kind=kind,face_tags=sorted(set(tags)),status=status,
                          block=block,rows=[_row(r) for r in rows],source=source,**extra))
    for f in frame_features(a,g):
        m=matches[f['id']]=_frame_match(a,f,table)
        b=next((b for b in m['blocks'] if b['id']==m['selected_block_id']),{})
        add('frame',f['id'],f['kind'],f['seed_face_tags']+f['side_face_tags'],m['status'],b.get('name'),
            [r for r in m['candidates'] if r['selected']],block_line=b.get('source',{}).get('line'),
            descriptor={k:f[k] for k in ('family','subtype','island_count','length_mm','width_mm','depth_mm','inner_radius_mm','seed_face_tags','side_face_tags','entry_face_tag','exit_face_tag','dimension_basis','outer_edge_tags') if k in f})
    pairs,issues=_hole_inputs(a,g)
    for f,it in pairs:
        d=it['descriptor'];kind=it['kind'];cones=d['cone_face_tags']
        try:
            if f['id'] in issues:raise ValueError(issues[f['id']])
            if kind=='reverse_stepped_bore':raise ValueError('REVERSE_SHOULDER_REQUIRES_SEPARATE_SETUP')
            feat=holes.feature_from_analysis(a,f['hole_index'])
            for key,label in [('conical_entry','countersunk_through_bore'),('conical_bottom','cone_bottom_bore')]:
                if key in feat['source']:
                    cones.append(feat['source'][key]['face_tag'])
                    kind=label
            m=holes.match_hole(feat,source_profile=dict(refs['hole'],units='mm'),selection_policy='source_order')
        except (ValueError,holes.HoleMatchingError) as ex:
            m=dict(status='unsupported',ok=False,errors=[str(ex)],rows=[])
        hm[f['id']]=m
        block=m.get('selected_block') or {}
        rows=m['rows'];status=m['status'];evidence={}
        preview=_counterbore_preview(m,refs['hole']) if d['shoulder_face_tags'] else None
        if preview:
            block,rows,limits=preview
            evidence=dict(segment_filters=limits,execution_ready=False)
            status='dimension_candidate'
        if f['id'] in issues:evidence['execution_ready']=False
        add('hole',f['id'],kind,it['face_tags']+cones,
            status,block.get('name'),rows,block_line=block.get('source',{}).get('line'),
            descriptor=dict(d,family=block.get('family') or (m.get('feature') or {}).get('family')),
            errors=m.get('errors',[]),**evidence)
    if 'shape' in refs:
        path=refs['shape']['path']
        sh=shape.parse_table(Path(path).read_bytes(),source_path=path,expected_sha256=refs['shape']['sha256'])
        reserved={t for h in a['holes'] for t in h['face_tags']+h.get('bottom_face_tags',[])}
        reserved.update(t for item in items for t in item['face_tags'])
        outer=[]
        for row in sh['rows']:
            fields=row['fields']
            color=fields['face_color'];attr=fields['face_attribute']
            if fields['process_type']!='605' and not (color or attr):
                outer.append(row);continue
            eligible=[f for f in a['faces'] if f['tag'] not in reserved and
                      (fields['process_type']!='605' or f['uf_type']!=22)]
            tags=[f['tag'] for f in eligible if color.isdigit() and f.get('color')==int(color)]
            status='unknown' if attr or not color.isdigit() else 'matched' if tags else 'no_match'
            add('shape','S_'+str(row['source']['line']),'surface' if fields['process_type']=='605' else 'face_selector',
                tags,status,fields['name'],[row] if status=='matched' else [],selector=dict(color=color,attribute=attr))
        if outer:
            top=[f['tag'] for f in a['faces'] if geo._horizontal(f) and abs(f['bounds'][2]-a['bounds'][5])<=geo.TOL
                 and f['tag'] not in reserved]
            add('shape','EXTERIOR','exterior',top,'selected',Path(path).stem,outer,
                top_face_tags=top,descriptor=dict(seed_face_tags=top,region='top reference only; exterior walls require separate qualification',**base_wall_evidence(a)))
    return items,matches,hm

INVENTORY_SHA='8add963de4f1f75428203a08b74d24a97d2216f4de9d9753b9eb4f5031b15734'


def qualify(items,refs):
    """Bind named tools and operation templates. Preserve rules for review."""
    import hashlib,json
    from ms_tool_library_reader import parse_bytes
    def sha(data):return hashlib.sha256(data).hexdigest()
    index=Path(__file__).resolve().parent/'reports'/'xc534_native_templates.json'
    raw=index.read_bytes()
    if sha(raw)!=INVENTORY_SHA:raise ValueError('NX 工序目录已变化，需要重新核对')
    inventory=json.loads(raw)
    for v in inventory.values():v['source']=str(index.parent.parent/v['source'])
    tools=refs['tool_library'];data=Path(tools['path']).read_bytes()
    if sha(data)!=tools['sha256']:raise ValueError('确认刀库已变化')
    names={}
    for r in parse_bytes(data,tools['path'])['records']:
        names.setdefault(r['name']['value'],[]).append((r['index'],r['offset']))
    used={}
    for it in items:
        for r in it['rows']:
            template=r['template']
            if template not in used:
                info=inventory.get(template)
                p=Path(info['source']) if info else None
                used[template]=info if p and p.is_file() and sha(p.read_bytes())==info['sha256'] else None
            info=used[template]
            r['nx_subtype_verified']=bool(info and r['subtype'] in info['subtypes'])
            r['native_template_sha256']=info['sha256'] if info else None
            candidates=names.get(r['tool'],[])
            r['tool_status']=('rule' if not r['tool'] or r['tool'].startswith('{') else
                              'missing' if not candidates else 'ambiguous' if len(candidates)>1 else 'named')
            if r['tool_status']=='named':
                r['tool_id']='%s:%s:%s'%(tools['sha256'],*candidates[0])
    return dict(source_inventory_sha256=INVENTORY_SHA,library_sha256=tools['sha256'],
                templates={k:dict(path=v['source'],sha256=v['sha256']) if v else None for k,v in used.items()},
                row_count=sum(len(it['rows']) for it in items),
                named_tools=sum(r['tool_status']=='named' for it in items for r in it['rows']),
                verified_subtypes=sum(r['nx_subtype_verified'] for it in items for r in it['rows']),
                native_generated=False)

def attach_execution(receipt):
    """Correlate only explicit source identifiers. A path is not an exact recipe."""
    bindings={}
    for item in receipt.get('template_matches',[]):
        for row in item['rows']:
            row['operations']=[]
            bindings[(item['feature_id'],row['id'])]=row
    paths={p['name']:p for p in receipt.get('native_verification',{}).get('operations',[])}
    for op in receipt.get('operations',[]):
        regional=op.get('automatic_strategy') or {}
        source=((op.get('shape_template') or {}).get('row') or {}).get('id')
        if regional.get('applied'):source=regional.get('candidate_id')
        row=bindings.get((op.get('automatic_feature_id'),source))
        if row is None or row['subtype']!=op.get('subtype'):continue
        p=paths.get(op['name'],{})
        generated=bool(receipt.get('generation_committed') and not receipt.get('rolled_back') and
                       p.get('native_path_valid') and p.get('cutting_length_mm',0)>0)
        row['operations'].append(dict(name=op['name'],actual_tool=(op.get('auto_tool') or {}).get('name'),
              native_path=generated,gouge_passed=bool(generated and p.get('gouge_check_passed')),
              exact_parameters_verified=False))
    inv=receipt['template_inventory']
    inv['rows_bound']=sum(bool(r['operations']) for r in bindings.values())
    inv['rows_with_path']=sum(any(o['native_path'] for o in r['operations']) for r in bindings.values())

def _three_stage_preview(item,ref,body=None,report=None,*,issues=None):
    """V4 table preview from a confirmed three-stage axial instance.
    Geometry and row intents only. Never pass these to the legacy two-stage executor.
    """
    from xc_feature_coverage import (axial_diagnostics,clear_three_stage_preview,hold_axial_preview,
                                     recorded_axial_issue,three_stage_candidates,three_stage_evidence)
    if issues is None:
        clear_three_stage_preview(item)
        issues=axial_diagnostics([item],body,report)
    issue=issues.get(item.get('feature_id'))
    if issue:
        hold_axial_preview(item,issue)
        return
    if item['kind'] in ('unknown_bore','stepped_unknown_bore'):
        if (item.get('rows') or item.get('execution_ready')
                or item.get('status') in ('matched','selected','dimension_candidate')):
            hold_axial_preview(item,'AXIAL_END_CONFLICT')
        return
    if item['kind']=='reverse_stepped_bore':
        hold_axial_preview(item,'REVERSE_SHOULDER_REQUIRES_SEPARATE_SETUP')
        return
    # A local observation cannot repair a lost graph index or prove
    # ownership uniqueness. Those need a fresh evaluate pass.
    prior=recorded_axial_issue(item)
    if prior and (body is None or prior in ('AXIAL_MAPPING_CONFLICT','AXIAL_DUPLICATE_MAPPING')):
        hold_axial_preview(item,prior)
        return
    triple=item['kind']=='stepped_through_bore' and item['descriptor'].get('segments')==3
    if triple or item.get('rows'):
        source=item.get('source')
        if (not isinstance(source,dict) or not isinstance(ref,dict)
                or any(not ref.get(k) or source.get(k)!=ref[k] for k in ('path','sha256'))):
            hold_axial_preview(item,'HOLE_SOURCE_RESELECT_REQUIRED')
            return
    if not triple:return
    if not three_stage_evidence(item):
        if not item.get('threads'):hold_axial_preview(item,'AXIAL_OBSERVATION_CONFLICT')
        return
    d=item['descriptor']
    ss=d['axial_segments']
    pending=['AXIAL_BODY_PENDING'] if body is None else []
    item['execution_ready']=False
    table=holes.load_hole_table(ref['path'],expected_sha256=ref['sha256'],interpretation_units='mm')
    candidates=list(three_stage_candidates(ss,table,holes))
    if not candidates:return
    if pending and pending[0] not in item.get('errors',[]):item['errors']=[*item.get('errors',[]),*pending]
    item['dimension_options']=[dict(name=b['name'],line=b['source']['line'],filters=k,depth_and_selectors_resolved=v) for b,k,v in candidates]
    if len(candidates)!=1 or not candidates[0][2]:
        item.update(status='unknown',errors=['MULTIPLE_BLOCKS_OR_AMBIGUOUS_DEPTH']+pending)
        return
    b,e,_=candidates[0];rows=[r for r in table['rows'] if r['block_id']==b['id']]
    if not rows or any(r['fields']['hole_segment'] not in ('0','1','2','3') for r in rows):return
    item.update(status='dimension_candidate',block=b['name'],block_line=b['source']['line'],
                rows=[_row(r) for r in rows],segment_filters=e,errors=['THREE_STAGE_SOURCE_EXECUTION_PENDING']+pending)
    d['family']=13

def resolve_native_holes(items,ref,body=None,report=None):
    """Optional current Body (or analysis) and original FBM scan for standalone callers."""
    from xc_feature_coverage import axial_diagnostics,clear_three_stage_preview
    for it in items:
        if it.get('role')=='hole':clear_three_stage_preview(it)
    issues=axial_diagnostics(items,body,report)
    for it in items:
        if it['role']!='hole':continue
        _three_stage_preview(it,ref,body,report,issues=issues)
        if not it.get('rows'):continue
        ss=it['descriptor'].get('axial_segments',[])
        for r in it['rows']:
            seg=r.get('hole_segment')
            if seg and seg.isdigit() and int(seg)>0 and int(seg)<=len(ss):
                r['segment_face_tag']=ss[int(seg)-1]['face_tag']
        if it.get('threads') and not any(r['process_type']=='15' for r in it['rows']):
            it['thread_coverage']='pilot_only'
            it['execution_ready']=False
        if any(r['process_type']=='15' for r in it['rows']) and not it.get('threads'):
            it['thread_coverage']='no_symbolic_thread'
            it['execution_ready']=False

def native_arc_slots(recognition,a,refs,items):
    """Concentric slot dimensions from current analytic faces and the NX class."""
    types={'HOLE_OBROUND_CURVED_STRAIGHT':'curved_through_slot',
           'POCKET_OBROUND_CURVED_STRAIGHT':'curved_blind_slot'}
    faces={f['tag']:f for f in a['faces']}
    for g in recognition['features']:
        labels={o['type'] for o in g['observations'] if o['mode']=='Parametric' and o['type'] in types}
        if len(labels)!=1 or any(s['face_tags']==g['face_tags'] for s in items):continue
        typ=next(iter(labels));walls=[faces[t] for t in g['face_tags'] if faces[t]['uf_type']==16]
        floors=[t for t in g['face_tags'] if geo._horizontal(faces[t])]
        if len(walls)!=4 or len(floors)!=int(types[typ]=='curved_blind_slot'):continue
        if len(g['face_tags'])!=4+len(floors):continue
        if any(abs(abs(f['direction'][2])-1)>1.e-7 for f in walls):continue
        inner=[f for f in walls if f['sense']==1]
        if len(inner)!=1:continue
        inner=inner[0];center=inner['point'][:2]
        outer=[f for f in walls if f['sense']==-1 and math.dist(f['point'][:2],center)<=geo.TOL]
        if len(outer)!=1:continue
        outer=outer[0]
        width=outer['radius']-inner['radius'];radius=(inner['radius']+outer['radius'])/2
        sweep=abs(outer['uv_bounds'][1]-outer['uv_bounds'][0])
        if width<=geo.TOL or abs(sweep-abs(inner['uv_bounds'][1]-inner['uv_bounds'][0]))>1.e-6:continue
        if any(abs(f['bounds'][i]-inner['bounds'][i])>geo.TOL for f in walls for i in (2,5)):continue
        caps=[f for f in walls if f not in (inner,outer)]
        if any(abs(2*f['radius']-width)>geo.TOL or abs(math.dist(center,f['point'][:2])-radius)>geo.TOL
               or abs(abs(f['uv_bounds'][1]-f['uv_bounds'][0])-math.pi)>1.e-6 for f in caps):continue
        items.append(dict(role='frame',kind=types[typ],feature_id='ARC_'+str(outer['tag']),source=refs['frame'],
                          face_tags=g['face_tags'],status='unsupported',rows=[],block=None,execution_ready=False,
                          errors=['CURVED_SLOT_REQUIRES_CURVED_BOUNDARY'],
                          descriptor=dict(seed_face_tags=floors or g['face_tags'],side_face_tags=[f['tag'] for f in walls],
                              width_mm=width,depth_mm=inner['bounds'][5]-inner['bounds'][2],center_radius_mm=radius,
                              center_arc_length_mm=radius*sweep,sweep_radians=sweep)))

PROFILE_SLOTS={
    'SLOT_T_SHAPED':'t_slot','SLOT_90_DEGREE':'right_angle_v_slot','SLOT_V_SHAPED':'v_slot',
    'SLOT_DOVE_TAIL':'dovetail_slot','SLOT_UPSIDE_DOWN_DOVE_TAIL':'inverted_dovetail_slot',
}


def native_profile_slots(report,a,refs,items,matches):
    """Preserve independent NX profile evidence. A rectangular partial floor
    inside a T-slot is not a second open pocket. Never enable a generic pass.
    """
    pool={f['tag']:f for f in a['faces']}
    for g in report['features']:
        types=sorted({o['type'] for o in g['observations'] if o['mode']=='Parametric'
                      and o['type'] in PROFILE_SLOTS})
        if not types:continue
        tags=set(g['face_tags'])
        if not tags or not tags<=pool.keys():raise ValueError('槽截面原生面集失效')
        faces=[pool[t] for t in sorted(tags)]
        floors=[f['tag'] for f in faces if f['uf_type']==22 and f['normal'][2]>1.-geo.TOL]
        zlow=min(f['bounds'][2] for f in faces);zhigh=max(f['bounds'][5] for f in faces)
        suppressed=[]
        for it in list(items):
            if it['role']!='frame' or it['kind'] in PROFILE_SLOTS.values():continue
            seeds=it.get('descriptor',{}).get('seed_face_tags',[])
            if not (tags.intersection(seeds) or set(it['face_tags'])==tags):continue
            suppressed.append(dict(feature_id=it['feature_id'],block=it.get('block'),
                                    lines=[r['line'] for r in it['rows']]))
            matches.pop(it['feature_id'],None)
            items.remove(it)
        kind=PROFILE_SLOTS[types[0]] if len(types)==1 else 'profile_slot_conflict'
        items.append(dict(role='frame',feature_id='PROFILE_'+'_'.join(map(str,sorted(tags))),
                          kind=kind,status='unsupported' if len(types)==1 else 'ambiguous',
                          face_tags=sorted(tags),source=refs['frame'],block=None,rows=[],execution_ready=False,
                          descriptor=dict(seed_face_tags=floors,profile_types=types,
                                          profile_span_z_mm=zhigh-zlow,excluded_floor_matches=suppressed)))


def frame_regions(items,graph):
    """First roughing passes can share a cut area only when the source row,
    explicit tool and complete geometry agree. Never infer merge permission.
    503 finishing operations retain one selected floor per instance.
    """
    features={f['id']:f for f in graph['features']}
    batches=[];shared={}
    for it in items:
        f=features.get(it['feature_id'])
        if it['role']!='frame' or not f or it['status']!='matched':continue
        desc=it['descriptor'];seed=desc.get('seed_face_tags',[])
        if len(seed)!=1:continue
        if it['kind']=='open_pocket' and desc.get('subtype')==5:
            walls=[e['adjacent_face'] for e in f.get('edge_evidence',[]) if e['role']=='wall_above']
            if len(walls)!=1:continue
        elif it['kind'] in ('closed_pocket','rounded_rectangular_pocket'):
            walls=desc.get('side_face_tags',[])
            if not walls:continue
        else:continue
        for index,row in enumerate(it['rows']):
            code=row['process_type']
            if code not in ('301','503') or not row.get('nx_subtype_verified') or not row.get('tool_id'):continue
            faces=sorted(set(seed+walls if code=='301' else seed))
            if not set(faces)<=set(it['face_tags']):continue
            group=None
            key=(it['source']['sha256'],row['row_sha256'],row['native_template_sha256'],row['tool_id'])
            mergeable=(index==0 and code=='301' and all(key))
            if mergeable and key in shared:
                candidate=shared[key]
                if not set(candidate['face_tags']) & set(faces):group=candidate
            if group is None:
                group=dict(name=row['name'],process_type=code,tool=row['tool'],face_tags=[],members=[],
                           execution_ready=False)
                batches.append(group)
                if mergeable:shared[key]=group
            group['members'].append(dict(feature_id=it['feature_id'],line=row['line'],source_id=row['id'],face_tags=faces))
            group['face_tags']=sorted(set(group['face_tags']+faces))
    return batches
