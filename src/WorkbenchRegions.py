"""Compile matched prismatic regions into editable NX operations in one workpiece."""
import json
import math

import WorkbenchP4 as p4
from WorkbenchCurrent import require, source_entries

Z=(0.,0.,1.)
POCKETS={'rounded_rectangular_pocket','capsule_slot','through_capsule_slot',
         'closed_pocket','open_pocket'}
BORES={'through_bore','stepped_through_bore','blind_bore','cone_bottom_bore'}
SIDES={'radial_through_bore','inclined_through_bore','step_region'}


def side_relief(item,faces,bounds,library):
    from WorkbenchBracket import select_mill
    shape=side_relief_shape(item,faces,bounds)
    if shape:
        t=select_mill(library,shape['depth']+1.,shape['height']*.85,True)
        return dict(shape,tool=t)


def side_relief_shape(item,faces,bounds):
    """A ledge occluded by a matching roof. Require a full-width rectangular opening."""
    if item['kind']!='open_pocket':return
    floor_tags=item['dimensions'].get('seed_face_tags',[])
    if len(floor_tags)!=1:return
    floor=faces[floor_tags[0]]
    if floor['uf_type']!=22 or floor['normal'][2]<.999999:return
    a=floor['bounds']
    def near(x,y):return abs(x-y)<1.e-5
    covers=[v for v in faces.values() if v['uf_type']==22 and v['normal'][2]<-.999999
            and v['bounds'][2]>a[2] and all(near(v['bounds'][i],a[i])for i in (0,1,3,4))]
    if len(covers)!=1:return
    cap,=covers
    height=cap['bounds'][2]-a[2]
    for i in range(2):
        j=1-i
        if not all(near(a[k],bounds[k])for k in (j,j+3)):continue
        for sign in (1,-1):
            edge=i+3 if sign>0 else i
            inside=a[i if sign>0 else i+3]
            if not near(a[edge],bounds[edge]):continue
            walls=[faces[t] for t in item['face_tags'] if faces[t]['uf_type']==22 and
                   faces[t]['normal'][i]*sign>.999999 and near(faces[t]['bounds'][i],inside)]
            if len(walls)!=1:continue
            back,=walls
            b=back['bounds']
            if not (near(b[2],a[2]) and near(b[5],a[2]+height) and
                    all(near(a[k],b[k])for k in (j,j+3))):continue
            if not all(set(f['edge_tags']) & set(back['edge_tags'])for f in (floor,cap)):continue
            if any(len(f['edge_tags'])!=4 for f in (floor,back,cap)):continue
            axis=tuple(sign if k==i else 0 for k in range(3))
            depth=abs(inside-a[edge])
            return dict(feature=item['feature_id'],axis=axis,depth=depth,height=height,
                        back=back['tag'],tags=[floor['tag'],cap['tag'],back['tag']])


def enclosed_side_pocket(item,faces,bounds,library):
    from WorkbenchBracket import select_mill
    shape=enclosed_side_shape(item,faces,bounds)
    if shape:
        t=select_mill(library,shape['depth']+1.,1.9*shape.pop('radius'),True)
        return dict(shape,tool=t)


def enclosed_side_shape(item,faces,bounds):
    from xc_multiview import enclosed_side_shape as prove
    return prove(item,faces,bounds)


def surface_groups(tags,faces):
    """Keep contiguous trimmed patches together and disjoint faces in separate operations."""
    todo=set(tags)
    while todo:
        seed=min(todo,key=lambda t:faces[t]['bounds'])
        todo.remove(seed)
        group=[seed]
        for t in group:
            adjacent={u for u in todo if set(faces[u]['edge_tags']).intersection(faces[t]['edge_tags'])}
            group.extend(sorted(adjacent,key=lambda u:faces[u]['bounds']))
            todo.difference_update(adjacent)
        yield group


def surface_mill(library,reach):
    choices=[t for t in p4.mills(library) if t['sourcekind']=='ball'
             and 0<t['dimensions_mm']['D']<=8. and reach<=t['dimensions_mm']['FL']<=t['dimensions_mm']['L']
             and abs(2*t['dimensions_mm']['R']-t['dimensions_mm']['D'])<1.e-6]
    require(choices,'当前刀库没有刃长足够的球刀')
    return max(choices,key=lambda t:t['dimensions_mm']['D'])


def slot_lands(r):
    """One or two upper lands separated from a full-width floor by verified walls."""
    items=r['process_lookup']['items']
    lands=[v for v in items if v['kind']=='boss_or_top_plane' and v['level']=='P5'
           and v['state']=='suggestion' and not v['stages'] and not v.get('thread_data')]
    grooves=[v for v in items if v['kind']=='open_pocket' and v['state']=='csv']
    if len(lands) not in (1,2) or len(grooves)!=1 or len(items)!=len(lands)+1:return set()
    faces={f['tag']:f for f in r['analysis']['faces']}
    if len(faces)!=6+2*len(lands) or any(f['uf_type']!=22 for f in faces.values()):return set()
    seeds=[v['dimensions'].get('seed_face_tags',[])for v in lands+grooves]
    if any(len(s)!=1 for s in seeds) or len({s[0]for s in seeds})!=len(seeds):return set()
    planes=[faces[s[0]]for s in seeds]
    if any(len(v['edge_tags'])!=4 or v['normal'][2]<.999999 for v in planes):return set()
    b=r['analysis']['bounds']
    floor=planes[-1]
    near=lambda x,y:abs(x-y)<1.e-5
    if not b[2]<floor['bounds'][2]<b[5] or any(not near(v['bounds'][2],b[5])for v in planes[:-1]):return set()
    for i in (0,1):
        j=1-i
        if not all(near(v['bounds'][h],b[h])for v in planes for h in (j,j+3)):continue
        sections=sorted(planes,key=lambda v:v['bounds'][i])
        if (not near(sections[0]['bounds'][i],b[i]) or not near(sections[-1]['bounds'][i+3],b[i+3])
                or any(not near(lo['bounds'][i+3],hi['bounds'][i]) for lo,hi in zip(sections,sections[1:]))
                or any(v['bounds'][i]>=v['bounds'][i+3] for v in sections)
                or (len(lands)==2 and sections[1]!=floor)):continue
        def adjacent(land,sign):
            return any(w['normal'][i]*sign>.999999 and len(w['edge_tags'])==4
                       and len(set(w['edge_tags'])&set(floor['edge_tags']))==1
                       and len(set(w['edge_tags'])&set(land['edge_tags']))==1
                       and w['tag'] in grooves[0]['face_tags'] for w in faces.values())
        if all(adjacent(v,1 if v['bounds'][i]<floor['bounds'][i] else -1) for v in planes[:-1]):
            return {v['feature_id'] for v in lands}
    return set()


def primary_bores(rows,plan):
    """Order contiguous, parallel through holes before native operation numbering."""
    from itertools import groupby
    from WorkbenchCsvFrame import order_features
    for kind,items in groupby(rows,key=lambda row:row['kind']):
        group=list(items)
        if kind=='through_bore' and len(group)>1:
            group=order_features(group,plan)
        yield from group


def ordered_bores(rows):
    """Stable 3+2 setup order for independent STEP imports, preserving other slots.

    NX can enumerate identical cylindrical faces in different orders. Number
    the inclined holes by a +Y to -Y sweep, then increasing X in the part
    frame. Rounding affects sort keys only, never machining geometry.
    """
    result=list(rows)
    slots=[i for i,v in enumerate(result) if v['kind']=='inclined_through_bore']
    if len(slots)<2:return result

    def key(row):
        d=row['dimensions']
        x,y,z=d['entry_center_mm']
        a,b,c=d['access_axis']
        values=(-y,x,-z,a,b,c,d['diameter_mm'],d['depth_mm'])
        require(all(math.isfinite(v) for v in values),'定轴孔的入口、轴向或尺寸无效')
        return tuple(round(v,9) for v in values)

    ranked=sorted((result[i] for i in slots),key=key)
    require(len(set(map(key,ranked)))==len(slots),'定轴孔的入口、轴向与尺寸重复')
    for i,row in zip(slots,ranked):result[i]=row
    return result


def regional_blind_mill(plan,item,faces):
    """One top-entry flat blind hole. Keep source checks in CSV resolve and append."""
    import WorkbenchCsvMilling as milling
    import WorkbenchCsv as csv
    import WorkbenchCsvTools as tools
    import WorkbenchMatch as match
    try:
        lookup=plan['process_lookup']
        source=item['source']
        bound=plan['workbench_binding']['resources']
        library=lookup['tool_library']
        if (item['kind']!='blind_bore' or item['level']!='P1' or
                source['sha256'] not in milling.HOLE_TABLES or not milling.eligible(item)
                or [s['process_type'] for s in item['stages']]!=['13','29','13']
                or any(source[k]!=bound['hole'][k] or library[k]!=bound['tool_library'][k]
                       for k in ('path','sha256')) or library['sha256']!=milling.LIBRARY):
            return False
        a=plan['analysis']
        d=item['dimensions']
        depth=milling.valid_geometry(item,faces)
        segment,=d['axial_segments']
        tag=segment['face_tag']
        hole,=[h for h in a['holes'] if h['face_tags']==[tag]]
        bottom,=hole['bottom_face_tags']
        entry,=hole['entry_face_tags']
        bore,floor,top=faces[tag],faces[bottom],faces[entry]
        x,y,z=hole['center']
        low=segment['bottom_z']
        radius=segment['diameter']*.5
        eps=1.e-6
        if (d['segments']!=1 or d.get('shoulder_face_tags') or d['seed_face_tags']!=[tag]
                or hole['through'] is not False or hole['kind']!='blind'
                or hole['termination']!='blind' or hole['exit_face_tags']
                or hole['segments']!=[segment] or set(item['face_tags'])!={tag,bottom}
                or any(set(other['face_tags']) & {tag,bottom} for other in lookup['items'] if other is not item)
                or bore['sense']!=-1 or not math.dist([abs(t)for t in bore['direction']],Z)<eps
                or not abs(bore['radius']-radius)<eps or len(bore['edge_tags'])!=2 or len(floor['edge_tags'])!=1
                or any(v['uf_type']!=22 or not math.dist(v['normal'],Z)<eps for v in (floor,top))
                or not a['bounds'][2]<low<z or not 0.<radius or
                not math.dist([segment['top_z'],hole['entry_z'],hole['bottom_z'],depth,hole['depth']],
                              [z,z,low,z-low,z-low])<eps or not abs(z-a['bounds'][5])<eps
                or not math.dist(bore['point'][:2],[x,y])<eps
                or not math.dist(bore['bounds'],[x-radius,y-radius,low,x+radius,y+radius,z])<eps
                or not math.dist(floor['bounds'],[x-radius,y-radius,low,x+radius,y+radius,low])<eps):
            return False
        # Require a full circular rim at each end, shared with the correct
        # plane. Equal diameter alone does not establish coaxiality.
        for plane,height in ((top,z),(floor,low)):
            edge_tag,=set(plane['edge_tags']).intersection(bore['edge_tags'])
            edge,=[e for e in a['edges'] if e['tag']==edge_tag]
            arc=edge['arc_geometry']
            if (edge['body_tag']!=a['body_tag'] or not edge['circular']
                    or sorted(edge['face_tags'])!=sorted([tag,plane['tag']])
                    or not math.dist(arc['center'],[x,y,height])<eps
                    or not abs(arc['radius']-radius)<eps or not abs(abs(arc['sweep_radians'])-math.tau)<eps
                    or not math.dist([abs(t)for t in arc['axis']],Z)<eps):
                return False
        table=match.source_table('hole',source)
        rows=csv.validate_rows(source,table,match.checked(source))
        templates=csv.native_map()
        for stage in item['stages']:
            row=rows[stage['line']]
            native=csv.native_key(row)
            if (stage['csv_sha256']!=source['sha256'] or row['source']['block_line']!=source['line']
                    or stage['row_sha256']!=row['source']['row_sha256'] or stage['parameter_source']!=row['fields']
                    or row['fields']['tool_name']!=stage['tool'] or row['fields']['process_type']!=stage['process_type']
                    or 'equivalent' in stage or not stage['unique_tool'] or not stage['nx_subtype']
                    or native!=(stage['template'],stage['subtype'])
                    or templates[native]['sha256']!=stage['native_sha256']
                    or templates[native]['builder']!=stage['nx_builder']):
                return False
        name,={stage['tool'] for stage in item['stages']}
        cutter=tools.Library(library).read(name)
        dims=cutter['dimensions_mm']
        stock=plan['config']['stock_top']
        return (cutter['sourcekind']=='flat' and not cutter['reasons'] and dims['R']==0.
                and 0.<dims['D']<2*radius and 0.<=stock and dims['FL']>=depth+stock)
    except (ValueError,TypeError,KeyError,IndexError,OSError,OverflowError):
        return False


def _front_indexes(r,axes,reliefs,faces):
    """Finish independent inclined bores before removing the first backing.

    Preserve original feature numbers and order within each group. A side
    pocket, shared bore, or unproven entrance keeps the stock order intact.
    This compares removal regions only. NX still checks the actual paths.
    """
    import WorkbenchIndexed as indexed
    import WorkbenchMachine as machine
    lookup=r['process_lookup']
    if reliefs or len(axes)<3 or 'machine' not in lookup.get('context',{}):return axes
    front=[a for a in axes if support_for(lookup,a)==Z]
    sides=[a for a in axes if a not in front]
    if not sides or front+sides==axes or any(a not in machine.SIDES for a in sides):return axes
    if any(not machine.reachable(lookup['context'],a) for a in front):return axes
    items=[v for v in lookup['items'] if v['kind'] in ('inclined_through_bore','radial_through_bore')]
    if not items or indexed.has_setup_links(r,lookup,*lookup['items']):return axes
    try:
        bounds=r['analysis']['bounds']
        indexed.verify_entrances(r,items)
        regions={a:[] for a in axes[1:]}
        for item in items:
            d=item['dimensions']
            a=machine.direction(d['access_axis'])
            if (item.get('thread_data') or d.get('crossing_face_tags') or d.get('bottom_face_tags') or
                    d.get('native_basis')!='nx_axis_and_end_planes' or d.get('native_types')!=['STEP1HOLE'] or
                    len(item['face_tags'])!=1 or d.get('seed_face_tags')!=item['face_tags']):return axes
            # Both mouths must be on original exterior planes. No relief,
            # step, or pocket has to open the path to the inclined bore.
            normal=Z if a in front else a
            index=next(i for i,x in enumerate(normal) if x)
            start,end=d['entry_center_mm'],d['end_center_mm']
            for t,p,n in ((d['entry_face_tag'],start,normal),
                          (d['exit_face_tag'],end,tuple(-x for x in normal))):
                if (tuple(faces[t]['normal'])!=n or
                        abs(p[index]-bounds[index+(3 if n[index]>0 else 0)])>1.e-5):return axes
            # Include the axial overhang of the two full elliptical rims.
            margin=.5*(d['diameter_mm']+d['nx_envelope_mm']-d['depth_mm'])
            if not math.isfinite(margin) or margin<=0.:return axes
            regions[a].append([(min(x,y)-margin,max(x,y)+margin) for x,y in zip(start,end,strict=True)])
        if not all(regions.values()):return axes
        for a in front[1:]:
            for b in sides:
                if axes.index(a)<axes.index(b):continue
                for u in regions[a]:
                    for v in regions[b]:
                        if not any(x[1]+1.e-5<y[0] or y[1]+1.e-5<x[0] for x,y in zip(u,v)):return axes
    except (ValueError,KeyError,IndexError,TypeError,AttributeError,ArithmeticError):
        return axes
    return front+sides


def plan(r):
    """Restrict to known executable chains. Keep protected or ambiguous features on review."""
    lookup=r.get('process_lookup') or {}
    items=lookup.get('items',[])
    c=r.get('config',{})
    a=r.get('analysis',{})
    blank=(c.get('setup_binding') or {}).get('blank',{})
    if (a.get('units')!='mm' or not items or c.get('face_policy') or
            c.get('automatic_hole_method')!='mixed' or c.get('automatic_rough_family')!='mixed'
            or blank is None or blank.get('kind')!='auto_block' or r.get('face_review',{}).get('open_profiles')):
        return
    faces={f['tag']:f for f in a['faces']}
    surfaces=[t for t,f in faces.items() if f['uf_type'] in (20,43) and f['normal'][2]>.05 and
              t in a.get('unclassified_surface_tags',[])]
    if not surfaces and not any(v['kind'] in POCKETS|{'planar_region','inclined_through_bore'} for v in items):return
    for t in surfaces:
        samples=faces[t].get('normal_samples') or []
        if not samples or any(not s.get('trimmed_membership_verified') or s['normal'][2]<=.05 for s in samples):return
    reliefs=[]
    upper=slot_lands(r)
    axes=[Z]
    for v in ordered_bores(items):
        k=v['kind']
        if v.get('thread_data') or v['dimensions'].get('rim_face_tags'):return
        if v['level']=='REF' and k=='exterior':continue
        if k=='boss_or_top_plane' and (v['level']=='P4' or v.get('feature_id') in upper):
            # An open terrace may share its upper plane and walls with the exterior.
            # Only consume this row if the entire patch has an explicit owner below.
            continue
        if k=='freeform_region' and v['level']=='P4' and v['face_tags'] and set(v['face_tags'])<=set(surfaces):
            continue
        if k=='planar_region' and v['level']=='P5':
            slot=enclosed_side_pocket(v,faces,a['bounds'],lookup['tool_library'])
            if not slot or any(set(w['tags']) & set(slot['tags']) for w in reliefs):return
            reliefs.append(slot)
            if slot['axis'] not in axes:axes.append(slot['axis'])
            continue
        if k in POCKETS and v['state']=='csv' and v['stages'] and all(
                e.get('process_type') in ('503','301') for e in v['stages']):
            relief=side_relief(v,faces,a['bounds'],lookup['tool_library'])
            if relief:
                reliefs.append(relief)
                if relief['axis'] not in axes:axes.append(relief['axis'])
            continue
        if k=='blind_bore' and v.get('state')=='csv':
            if not regional_blind_mill(r,v,faces):return
            continue
        if v['level']!='P4' or k not in BORES|SIDES:return
        if k in ('radial_through_bore','inclined_through_bore'):
            axis=tuple(v['dimensions']['access_axis'])
            if k=='inclined_through_bore':
                from WorkbenchOriginal import inclined_segment
                inclined_segment(v,p4.cylinders({},v)[0],'DRILLING')
            elif axis not in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0)):return
            if not any(math.dist(axis,w)<1.e-8 for w in axes):axes.append(axis)
    bounds=a['bounds']
    walls=[]
    directions=set()
    for face in a['faces']:
        if face['uf_type']!=22:continue
        for i in (0,1):
            n=face['normal'][i]
            if abs(n)>.999999 and abs(face['bounds'][i]-bounds[i+(3 if n>0 else 0)])<.0001:
                walls.append(face['tag'])
                directions.add((i,n>0))
    if len(directions)!=4:return
    from WorkbenchBracket import select_mill
    library=lookup['tool_library']
    height=blank['bounds'][5]-bounds[2]
    cap=min(20.,min(a['size'][:2])*.45)
    rough=select_mill(library,height,cap,False)
    finish=select_mill(library,height,rough['dimensions_mm']['D'],True)
    top=[f['tag']for f in a['faces'] if f['uf_type']==22 and f['normal'][2]>.999999
         and abs(f['bounds'][5]-bounds[5])<.0001]
    if not top:return
    base={v['dimensions'].get('base_face_tag') for v in items if v['kind']=='exterior'}
    if not base or base=={None}:
        # The planar FBM exterior has no base_face_tag. Only accept a unique
        # horizontal back spanning both planar extents at the lower limit.
        base={t for t,f in faces.items() if f['uf_type']==22 and f['normal'][2]<-.999999
              and abs(f['bounds'][5]-bounds[2])<1.e-5
              and all(abs(f['bounds'][i]-bounds[i])<1.e-5 for i in range(5))}
        if len(base)!=1:return
    owners=set(walls+top).union(*(v['face_tags'] for v in items if v['kind'] in POCKETS))
    for item in items:
        if item['kind']!='boss_or_top_plane':continue
        seeds=item['dimensions'].get('seed_face_tags',[])
        if not seeds or not set(seeds)<=set(top) or not set(item['face_tags'])<=owners:return
        if not any(v['kind']=='open_pocket' for v in items):return
    known=set(walls+top+surfaces+[t for v in reliefs for t in v['tags']]).union(t for v in items for t in v.get('face_tags',[]))
    if not known.union(base)=={f['tag'] for f in a['faces']}:return
    slots=[]
    for item in items:
        if item['kind']!='through_capsule_slot':continue
        ends=[f for f in a['faces'] if f['tag'] in item['face_tags'] and f['uf_type']==16]
        d=item['dimensions']
        width=d['width_mm']
        if len(ends)!=2 or any(abs(f['radius']*2-width)>.0001 or abs(f['direction'][2])<.99999 for f in ends):return
        start,end=[f['point']for f in ends]
        if abs(math.dist(start[:2],end[:2])+width-d['length_mm'])>.0001:return
        slots.append(dict(feature_id=item['feature_id'],axis=Z,center=start,end_center=end,diameter=width))
    import WorkbenchMachine as machine
    ctx=r['process_lookup'].get('context',{})
    if 'machine' in ctx and not all(machine.permitted(ctx,u) and
            machine.approach(ctx,u,support_for(lookup,u),manual=True).state=='reachable' for u in axes):return
    axes=_front_indexes(r,axes,reliefs,faces)
    return dict(axes=axes,walls=walls,top=top,rough=rough,finish=finish,slots=slots,
                reliefs=reliefs,surfaces=surfaces,ball=surface_mill(library,height) if surfaces else None)


def refresh_relief_paths(ctx,ops,nx,folder,state):
    """Rebuild the full indexed chain with the final supports and IPW profile active."""
    import WorkbenchMaterial as mat
    import WorkbenchGouge as gouge
    import WorkbenchRecut as rest
    from WorkbenchP4Recheck import sha
    setup=ctx['setup']
    names=[op.Name for op in ops]
    entries={e['name']:e for e in source_entries(state)}
    require(names==state['operations'] and len(names)==len(entries) and set(names)==set(entries)
            and sorted(int(o.Tag)for o in ops)==sorted(int(o.Tag)for o in setup.CAMOperationCollection),
            '侧向加工重算前工序集合不符')
    def export(name):
        file=folder/(name+'.cls')
        setup.OutputClsf(ops,'CLSF_STANDARD',str(file),nx.CAM.CAMSetup.OutputUnits.Metric)
        return sha(file)
    prior=export('relief_initial')
    with mat.relief_preferences():
        setup.Delete3dWorkpieces(ops)
        setup.DeleteToolPath(ops)
        require(all(not o.AskPathExists() for o in ops),'侧向工序原刀路未清空')
        if ctx.get('before_path'):
            for op in ops:ctx['before_path'](op)
        setup.GenerateToolPath(ops)
        for op in ops:
            ev=entries[op.Name]
            require(mat.valid_path(op) and abs(op.GetToolpathCuttingLength()-ev['length'])<.0001,
                    op.Name+' 侧向重算后长度不符')
            checked=gouge.checked_operation(setup,op,nx,holder=True,legacy_user_stock=False)
            require(rest.valid(dict(ev,gouge=checked)),op.Name+' 侧向重算后干涉检查未通过')
            ev.update(length=op.GetToolpathCuttingLength(),gouge=checked)
        require(prior==export('relief_rebuilt'),'侧向重算后刀位变化')


def execute(part,nx,r,folder,state,job,frames,sources,*,mounted=None):
    # Bind before the first toolpath. NX may otherwise cache an upstream IPW
    # made at the previous user's resolution before the final replay starts.
    if job.get('reliefs'):
        require(mounted is None,'实装排程尚未核实转位夹持')
        import WorkbenchMaterial as mat
        with mat.relief_preferences():
            return _execute(part,nx,r,folder,state,job,frames,sources)
    return _execute(part,nx,r,folder,state,job,frames,sources,**({'mounted':mounted} if mounted is not None else {}))


def unique_bores(features,tags):
    matched={}
    for feature in features:
        faces=list(feature.GetFaces())
        require(str(feature.Type)=='STEP1HOLE' and len(faces)==1 and faces[0].Tag in tags
                and faces[0].Tag not in matched,'定轴孔需唯一关联所选圆柱面')
        matched[faces[0].Tag]=feature
    require(set(matched)==set(tags),'定轴孔加工特征不完整')
    return matched


def primary_milling_bore(row):
    return (row['kind']=='through_bore' and len(row.get('segments',()))==1 and
            any(a['stage']['subtype']=='HOLE_MILLING' for a in row.get('native',())))


def indexed_features(part,body_tag,rows,nx):
    """Limit parametric recognition to the current single-cylinder bores and their axes."""
    targets={}
    directions=[]
    for row in rows:
        if row['kind']!='inclined_through_bore' and not primary_milling_bore(row):continue
        seg,=row['segments']
        tag=seg['face_tag']
        require(tag not in targets,'定轴孔面重复')
        targets[tag]=seg
        axis=seg['axis']
        if not any(math.dist(axis,d)<1.e-8 for d in directions):directions.append(axis)
    if not targets:return {}
    body,=[v for v in part.Bodies if v.Tag==body_tag]
    faces=[v for v in body.GetFaces() if v.Tag in targets]
    require(len(faces)==len(targets),'定轴孔面与当前实体不一致')
    before={v.Tag for v in part.CAMFeatures}
    rb=nx.CAM.FeatureRecognitionBuilder
    b=part.CAMSetup.CreateFeatureRecognitionBuilder(nx.CAM.CAMObject.Null)
    try:
        b.RecognitionType=rb.RecognitionEnum.Parametric
        b.GeometrySearchType=rb.GeometrySearch.Selected
        b.SetSearchGeometry(faces)
        b.AssignColor=False
        b.MapFeatures=False
        b.IgnoreExistingFeatures=True
        b.IgnoreWarnings=False
        b.SetMachiningAccessDirection([
            part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(*map(float,v)),
                                            nx.SmartObject.UpdateOption.WithinModeling) for v in directions],.01)
        b.SetFeatureTypes(['STEP1HOLE'])
        matched=unique_bores(b.FindFeatures(),targets)
        b.Commit()
    finally:b.Destroy()
    created={v.Tag for v in matched.values()}
    require(len(created)==len(targets) and before.isdisjoint(created)
            and {v.Tag for v in part.CAMFeatures}==before|created,'定轴孔创建后加工特征集合变化')
    return matched


def allocate(r,rows,job,frames,sources):
    """Resolve all regional cutters once, before opening any NX CAM builder."""
    import WorkbenchOriginal as original
    from WorkbenchBracket import select_mill
    selected=r['process_lookup']['tool_library']
    # Surface recipes are executed once per connected group below.
    primary=tuple(v for v in rows if v['kind'] not in SIDES|{'freeform_region','boss_or_top_plane'})
    if not frames:primary=tuple(primary_bores(primary,r))
    side=ordered_bores(v for v in rows if v['kind'] in SIDES)
    extra=original.prepare(r,primary)
    deferred={v['feature'] for v in job['reliefs']}
    frames=[v for v in frames if v['feature_id'] not in deferred]
    pool=[job['rough'],job['finish']]+list(sources.values())+[v['tool'] for v in job['reliefs']]
    if job['ball']:pool.append(job['ball'])
    import WorkbenchSlotCorner as corner
    for frame in frames:
        trial=corner.select(r,frame,sources)
        if trial:pool.append(trial['tool'])
    for row in side:
        d=row['dimensions']
        row.update(segments=p4.cylinders({},row),native=[])
        if row['kind'] in ('radial_through_bore','inclined_through_bore'):
            if row['kind']=='inclined_through_bore':
                row['segments']=[original.inclined_segment(row,row['segments'][0],'DRILLING')]
            cap=d['diameter_mm']*.75
            reach=row['segments'][0]['depth'] if row['kind']=='inclined_through_bore' else d['depth_mm']
            cutter=select_mill(selected,reach+1.,cap,True)
            require(cutter['dimensions_mm']['D']>.5*d['diameter_mm'],'侧孔没有可全径清料的铣刀')
        else:
            cutter=select_mill(selected,d['depth_mm']+1.,12.,True)
        row['tools']=[cutter]
        pool.append(cutter)
    return primary,side,extra,frames,pool


def counterbore_target(state,name):
    """Only a cylindrical pilot wholly inside a checked, coaxial through cut."""
    import WorkbenchCatalogCutters as catalog
    import WorkbenchRecut as rest
    row,=[v for v in state['rows'] if v['kind']=='stepped_through_bore'
          and any(step['name']==name for step in v['native'])]
    first,rough,finish=row['native']
    require([s['stage']['subtype'] for s in row['native']]==['DRILLING','COUNTERBORING','BORING']
            and catalog.stacked(row['segments']),'沉孔工序或同轴孔段不符')
    upper,lower=row['segments']
    step,=[s for s in (rough,finish) if s['name']==name]
    target,=step['targets']
    seg=target['segment']
    expected=dict(upper)
    spec=catalog.select(row,step['stage']['subtype'],expected,None)
    # Mitsubishi VAPDSCB, M183–M184. Include the complete approach-to-tip
    # interval even though only the lower portion is inside the blank.
    dims=spec['dimensions_mm']
    usable=min(dims['FL']-2*dims['D'],3*dims['D'])
    require(target['feature_drill'] and target['tool']==spec and seg['explicit_nx_drill']
            and all(seg[k]==v for k,v in expected.items())
            and lower['diameter']>spec['pilot_mm'] and lower['depth']>spec['projection_mm']
            and 0.<seg['approach_mm']<=usable-seg['depth'],'沉孔切削范围或导向段不符')
    for prev in row['native'][:row['native'].index(step)]:
        event,=[e for e in prev['attempts'] if e.get('retained')]
        prior,=prev['targets']
        cut=event['segment']
        move=event['motion_readback']
        require(prev['status']=='CHECKED' and rest.valid(event) and event['name'] in state['operations']
                and event['name']==prev['name'] and event['tool']==prior['tool']['selected_id']
                and cut==prior['segment'] and cut['explicit_nx_drill'] and cut['axis']==upper['axis']==move['axis']
                and cut['center']==upper['center'] and move['source']=='NX SingleMoves'
                and move['return_verified'] and abs(move['feedto']+cut['depth'])<1.e-6,'沉孔前序未实测')
        if prev is first:
            pilot=prior['tool']
            require(cut['face_tag']==lower['face_tag'] and cut['rim']==upper['face_tag']
                    and abs(cut['depth']-upper['depth']-lower['depth'])<1.e-6
                    and pilot['sourcekind']=='flat' and pilot['sha256']==catalog.V9
                    and pilot['dimensions_mm']['D']==cut['diameter']==lower['diameter'],'沉孔底孔未贯通')
    return spec,seg,step


def check_counterbore_paths(folder,state):
    """Verify NX actually exported the catalog shoulder, also on the rough pass."""
    import hashlib
    import WorkbenchCatalogCutters as catalog
    import WorkbenchNativeDrill as native
    for row in state['rows']:
        for stage in row.get('native',[]):
            if not any((t.get('tool') or {}).get('subtype')=='COUNTER_BORE' for t in stage.get('targets',[])):continue
            spec,seg,step=counterbore_target(state,stage['name'])
            attempt,=step['attempts']
            raw=(folder/(step['name']+'_0.cls')).read_bytes()
            text=raw.decode('gb18030')
            header,=[v for v in text.splitlines() if v.startswith('TOOL PATH/')]
            data,=[v for v in text.splitlines() if v.startswith('TLDATA/')]
            d=spec['dimensions_mm']
            require(attempt.get('retained') and attempt['tool']==spec['selected_id']
                    and hashlib.sha256(raw).hexdigest()==attempt['clsf_sha256']
                    and header=='TOOL PATH/'+step['name']+',TOOL,'+catalog.PREFIX+spec['name']
                    and data.startswith('TLDATA/DRILL,MILL,') and list(map(float,data.split(',')[2:]))==
                        [d['D'],d['R'],d['L'],spec['face_deg'],d['L']]
                    and native.linear_check(text,seg)==attempt['motion_readback'],'沉孔刀肩角、尺寸或实测行程不符')



def _execute(part,nx,r,folder,state,job,frames,sources,*,mounted=None):
    import WorkbenchOriginal as original
    import WorkbenchCsvFrame as csv
    import WorkbenchRecut as rest
    import WorkbenchP4Recheck as qc
    selected=r['process_lookup']['tool_library']
    import WorkbenchRegionPlan as schedule
    allocation=allocate(r,state['rows'],job,frames,sources)
    primary,side,extra,frames,pool=allocation
    # Keep the first setup independent of later planned features in the shared ledger.
    state['rows']=list(primary)
    pre,_=schedule.project(part,r,job,allocation,sources)
    schedule.seal(pre,folder,state)
    state['stock_targets']=[]
    # Bind simple primary milling cylinders once. A first CreateFeatures(face)
    # can fail after preview rollback and should never cause a silent tool swap.
    primary_mills=[v for v in primary if primary_milling_bore(v)]
    bound=indexed_features(part,r['analysis']['body_tag'],list(side)+primary_mills,nx)
    if mounted is None:
        ctx=p4.context(part,nx,r,list(primary)+extra+[dict(kind='tool',tools=[t])for t in pool],'SRC')
    else:
        from WorkbenchMountedContext import MountedContext
        require(isinstance(mounted,MountedContext) and not primary and not side and not extra
                and not job.get('reliefs'),'区域实装仅限无附加转位的独立原表排程')
        ctx=mounted.create(part,nx,r,frames,sources)
    schedule.bind_guard(ctx,nx,r,state,folder,pre)
    if mounted is not None:
        mounted.bind_paths(ctx,state)
    ctx.update(region_schedule=True,region_bores=bound,closed_side=any(len(slot['tags'])==9 for slot in job['reliefs']),
               side_openings=[d['axis'] for d in job['reliefs']],stock_tool=job['rough'],wall_allowance=min(.25,float(r['config']['finish_allowance'])),
               planar_probe=True,fixtures=[p4.virtual_base(part,nx,ctx['bounds'])])
    state.update(fixture=dict(model='virtual_test_plate',gap_mm=6.),tools=ctx['tool_readback'],
                 unavailable=ctx.get('unavailable',{}),regions=job,auxiliary=[])
    ops=[]
    def flush():
        (folder/'stages.json').write_text(json.dumps(state,ensure_ascii=False),'utf8')
    def keep(op,ev):
        if ev.get('derived_from') and not ev.get('rest_mode'):
            ev.update(csv._frame_path(ctx,nx,op,ev,p4.checked_path),retained=True)
        else:
            ev.update(p4.checked_path(ctx,nx,op),retained=True)
        ops.append(op)
        state['operations'].append(op.Name)
        state['auxiliary'].append(ev)
        flush()
    original._generate_primary(part,nx,ctx,folder,state,ops,flush,thread_phase=False)
    require('stock' in state and not state.get('stock_error'),'整体开粗失败 '+str(state.get('stock_error')))
    for v in primary:
        v['status']='PATH' if all(t['status']=='CHECKED'for t in v['native']) else 'INCOMPLETE'
    if all(v['status']=='PATH' for v in primary):check_counterbore_paths(folder,state)
    csv.append(ctx,nx,frames,sources,folder,state,ops,flush)
    state['rows'].extend(side)
    for i,row in enumerate(side,1):
        if row['kind']!='step_region':continue
        tool=row['tools'][0]
        name='SRC_TERRACE_%02d'%i
        op=p4.bind(ctx,nx,row,tool,name,'rough')
        keep(op,dict(tool=tool['selected_id'],feature=row['feature_id'],axis=Z,region='台阶底面及侧壁'))
        row['status']='PATH'
    state['original_operations']=list(state['operations'])
    p4.verify(ctx,ops,nx,folder,'original',state)
    state['final_verification']='original'
    flush()
    before=scans(folder,state,'original',ctx)
    require(all(not v['missing'] and not v['boundary_or_nonmanifold_edges'] for v in before)
            and state['original'].get('motion',{}).get('unresolved')==[],
            '原工序材料或刀位异常，停止补加工')
    require(all(rest.valid(e)for e in source_entries(state))
            and not state.get('csv_frame',{}).get('failures')
            and all(v['status']=='PATH' for v in primary),'原工序有未完成项或检查诊断，停止补加工')
    import WorkbenchPassages
    blocked={}
    if job['slots']:
        interim=dict(rows=[],regions=job,original=state['original'])
        job['initial_slots']=WorkbenchPassages.verify(folder,'original',interim)
        blocked={v['feature_id']:v for v in job['initial_slots'] if not v['passed']}
        flush()
    seen={int(k)for s in before for k,f in s['faces'].items() if f['stock']}
    touched=seen.intersection(job['walls'])
    count=len(ops)
    if seen.intersection(job['top']):
        t=job['finish']
        op=p4.bind(ctx,nx,dict(axis=Z,feature_id='FACE',rule='REST_TOP',face_tags=job['top']),
                   t,'REST_TOP','rough')
        keep(op,dict(tool=t['selected_id'],axis=Z,face_tags=job['top'],region='顶面余量精修'))
    if touched:
        t=job['finish']
        op=p4.bind(ctx,nx,dict(axis=Z,feature_id='EXTERIOR',rule='REST_WALL',face_tags=sorted(touched)),
                   t,'REST_WALLS','steep_finish')
        keep(op,dict(tool=t['selected_id'],axis=Z,face_tags=sorted(touched),region='外壁余量精修'))
    frames_by_id={r0['feature_id']:r0 for r0 in frames}
    last={ev['feature']:ev for ev in state.get('csv_frame',{}).get('steps',[]) if ev.get('retained')}
    for i,source in enumerate(last.values(),1):
        actual=source['actual']
        plugged=blocked.get(source['feature'])
        if source['source']['process_type']!='503' or (not plugged and max(actual['side_stock'],actual['floor_stock'])<=1.e-6):continue
        row=frames_by_id[source['feature']]
        ev=dict(name='REST_FLOOR_%02d'%i,axis=Z,feature=source['feature'],tool=source['tool'],
                derived_from=source['name'],region='底侧零余量精修',face_tags=row['face_tags'])
        if row['kind']=='through_capsule_slot' and not plugged:
            prior,=[s for s in job['initial_slots'] if s['feature_id']==row['feature_id'] and s['passed']]
            ev.update(open_slot=prior,region='贯通腰槽侧壁精修')
        if plugged:
            tool,=[item for item in state['tools'] if item['source_id']==ev['tool']]
            width=row['dimensions']['width_mm']
            dims=tool['parameters']
            if dims['TlDiameterBuilder']<=width/2:
                # A wall pass that only reaches the centreline can leave a membrane.
                # Extend the wider, previously validated slot operation first.
                earlier=[q for q in state['csv_frame']['steps'] if q.get('retained') and
                         q['feature']==source['feature'] and q['source']['process_type']=='503'
                         and set(q['actual']['walls'])==set(row['face_tags']) and q['name']!=source['name']]
                options=[]
                for q in earlier:
                    prior,=[x['parameters'] for x in state['tools'] if x['source_id']==q['tool']]
                    if (width/2<prior['TlDiameterBuilder']<width and
                            row['dimensions']['depth_mm']+.2+ctx['cfg']['stock_top']<prior['TlFluteLnBuilder']):
                        options.append(q)
                require(len(options)==1 and state['fixture']['gap_mm']>.2,'缺少可贯通槽底的唯一前序刀具')
                previous,=options
                pre=dict(ev,name='REST_OPEN_%02d'%i,blocked_slot=plugged,derived_from=previous['name'],tool=previous['tool'],
                         region='通腰槽中心余料')
                clear=csv.configure(ctx,nx,row,previous['source'],pre)
                param=nx.UF.UFSession.GetUFSession().Param
                param.SetIntValue(clear.Tag,230,0)
                require(param.AskIntValue(clear.Tag,230)==0,'开槽刀补回读失败')
                keep(clear,pre)
                require(rest.valid(pre),'槽底开通检查异常')
            require(0.<dims['TlDiameterBuilder']<width and
                    row['dimensions']['depth_mm']+.2+ctx['cfg']['stock_top']<dims['TlFluteLnBuilder']
                    and state['fixture']['gap_mm']>.2,'通槽刀径、刃长或退出空间不足')
            ev.update(name='REST_SLOT_%02d'%i,blocked_slot=plugged,region='通腰槽出口补加工')
        # On parts with an open or enclosed side relief, a second profile on the same
        # rounded walls can change the final IPW at a tangency on regeneration.
        # Retain the source pass. Cut the remaining floor and walls as a native
        # zero-stock cavity with the same tool and the exact same floor.
        if (any(len(slot['tags']) in (3,9) for slot in job['reliefs'])
                and row['kind']=='rounded_rectangular_pocket' and actual['area']):
            import complex_cam as cc
            cutter,=[v for v in p4.mills(selected) if v['selected_id']==ev['tool']]
            require(len(actual['area'])==1 and set(actual['area'])==set(row['dimensions']['seed_face_tags'])
                    and actual['auto_wall'] and not actual['walls_only'] and actual['bottom_offset']==0.
                    and len(set(row['face_tags']))==9 and set(actual['area'])<=set(row['face_tags']),'无法确认型腔底侧范围')
            zone=dict(feature_id=row['feature_id'],face_tags=list(actual['area']),axis=Z,rule='REST_CAVITY')
            op=p4.bind(dict(ctx,rough_tolerance=.001),nx,zone,cutter,ev['name'],'rough')
            op.SetUserAttribute('XC_FINISH_PARENT',-1,source['name'],nx.Update.Option.Now)
            with cc._core._builder(ctx['setup'].CAMOperationCollection.CreateBuilder(op))as b:
                cp=b.CutParameters
                ev['actual']=dict(part=cc._core._tags(b.PartGeometry),area=cc._core._tags(b.CutAreaGeometry),
                       part_stock=cp.PartStock.Value,side_stock=cp.WallStock.Value,floor_stock=cp.FloorStock.Value,
                       below=b.CutLevel.DistanceBelow.Value)
                require(set(cc._core._tags(b.CheckGeometry))=={g.Tag for g in ctx['fixtures']}
                        and cavity_matches(actual,ev['actual'],ev['face_tags']),'型腔补加工目标或余量回读不符')
            ev.update(rest_mode='CAVITY_MILL',region='型腔底侧零余量补加工')
            keep(op,ev)
            continue
        op=csv.configure(ctx,nx,row,source['source'],ev)
        params=nx.UF.UFSession.GetUFSession().Param
        # UF_PARAM_CUTCOM_TYPE, UF_PARAM_cutcom_type_none. Use the nominal CAM centreline.
        params.SetIntValue(op.Tag,230,0)
        require(params.AskIntValue(op.Tag,230)==0,'精修刀补回读失败')
        keep(op,ev)
        import WorkbenchSlotCorner as corner
        trial=corner.select(r,row,sources)
        if trial:
            pair=corner.bind(ctx,nx,row,trial,ev,before,i)
            if pair:
                keep(*pair)
                require(rest.valid(pair[1]),'槽端清根刀路或干涉检查未通过')
    groups=surface_groups(job['surfaces'],ctx['info']) if job['surfaces'] else ()
    for i,tags in enumerate(groups,1):
        t=job['ball']
        zone=dict(axis=Z,feature_id='SURFACE',rule='REST_SURFACE',face_tags=tags)
        config=dict(ctx['cfg'],surface_stepover=.32,finish_stepdown=.15,surface_tolerance=.001)
        op=p4.bind(dict(ctx,cfg=config),nx,zone,t,'REST_SURFACE' if i==1 else 'REST_SURFACE_%02d'%i,'shallow_finish')
        keep(op,dict(tool=t['selected_id'],axis=Z,face_tags=zone['face_tags'],region='曲面球刀精修'))
    state['retained_repair_count']=len(ops)-count
    for axis in job['axes'][1:]:
        local=original.orient(ctx,nx,dict(axis=axis,local_origin=ctx['cfg']['mcs_origin']),dict(name='REGION_'+str(len(ops))))
        # Positive tilt, not a remount. The workpiece retains the first plate.
        common=support_for(r['process_lookup'],axis)==Z
        guard=ctx['fixtures'][0] if common else qc.direction_guard(part,nx,ctx['body'],axis)
        import WorkbenchStations as stations
        local=dict(local,fixtures=[guard],indexed_features=bound,
                   program=stations.select(ctx,nx,Z if common else axis))
        for idx,slot in enumerate(job['reliefs'],1):
            if slot['axis']!=axis:continue
            t=slot['tool']
            zone=dict(feature_id=slot['feature'],rule='INDEXED_RELIEF',axis=axis,face_tags=[slot['back']])
            op=p4.bind(local,nx,zone,t,'SRC_RELIEF_%02d'%idx,'rough')
            keep(op,dict(tool=t['selected_id'],axis=axis,guard_tag=int(guard.Tag),face_tags=slot['tags'],
                         region='倒扣侧向开槽',feature=slot['feature']))
        for i,row in enumerate(side,1):
            if math.dist(row['axis'],axis)>1.e-8:continue
            seg,=row['segments']
            t=row['tools'][0]
            name='SRC_RADIAL_%02d'%i
            op=p4.bind_hole(local,nx,row,t,name,seg)
            if common:
                require(seg.get('projected_rim') and row['kind']=='inclined_through_bore','倾斜孔与首装底板不匹配')
                seg=dict(seg,backing=list(Z))
            ev=dict(name=name,segment=seg,tool=t['selected_id'],axis=axis,guard_tag=int(guard.Tag),region='定轴铣通孔')
            ev.update(p4.checked_path(ctx,nx,op),retained=True)
            ops.append(op)
            state['operations'].append(op.Name)
            stage=dict(subtype='HOLE_MILLING',title='定轴铣通孔',template='hole_making',nx_subtype=True)
            ev.update(stage=stage,index=1)
            row.update(status='PATH',native=[dict(name=name,index=1,stage=stage,attempts=[ev],status='CHECKED')])
            flush()
    require(all(v.get('status')=='PATH' for v in state['rows']),'仍有未完成的装夹工序')
    if len(ops)>count:
        if job['reliefs']:refresh_relief_paths(ctx,ops,nx,folder,state)
        p4.verify(ctx,ops,nx,folder,'cleanup',state)
        state['final_verification']='cleanup'
        flush()
    after=scans(folder,state,state['final_verification'],ctx)
    state['passages']=WorkbenchPassages.verify(folder,state['final_verification'],state) if job['slots'] or any(
        'through' in v['kind']for v in state['rows']) else []
    issues=[]
    if any(v['stock'] for v in after):issues.append('仍有余量')
    if any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in after):issues.append('材料或网格需复查')
    if not all(v['passed'] for v in state['passages']):issues.append('出口阻塞')
    if state[state['final_verification']].get('motion',{}).get('unresolved')!=[]:issues.append('刀位需复核')
    state['planar_recut']=dict(version=1,status='review' if issues else 'clear',reason='、'.join(issues) or '双档未检出残料',
                              initial=[v['stock'] for v in before],final=[v['stock']for v in after])
    stamp(ctx,nx,state,ops)
    state['status']='REVIEW'
    flush()
    return state,ops


def scans(folder,state,stage,ctx):
    data=state[stage]
    require(data.get('residual') and data.get('mesh'),
            '整件材料检查失败 '+stage+' · '+str(data.get('error') or data.get('status')))
    both=[data['residual'],json.loads((folder/stage/'fine.json').read_bytes())]
    for v in both:
        require(v['mesh_sha256']==data['mesh']['file_sha256'] and v['face_count']==len(ctx['faces']) and
                set(v['faces'])==set(map(str,ctx['faces'])) and all(f['count']for f in v['faces'].values()),
                '整件材料采样不完整')
    return both


def cavity_matches(before,after,tags):
    return bool(before['area'] and before['auto_wall'] and not before['walls_only']
                and before['bottom_offset']==0. and before['part'] and before['part']==after['part']
                and before['area']==after['area'] and len(after['area'])==1
                and len(set(tags))==9 and set(after['area'])<=set(tags)
                and all(abs(after[k])<1.e-7 for k in ('part_stock','side_stock','floor_stock','below')))


def closes_allowance(state,source):
    """A source row retains its own values. Require a later validated, same-area finish."""
    import WorkbenchRecut as rest
    if not source.get('retained'):return False
    if not state.get('regions'):
        if source.get('source',{}).get('process_type')=='13':
            from WorkbenchBoreFinish import closes
            return closes(state,source)
        from WorkbenchCsvFrame import closes_bound_pocket
        if not closes_bound_pocket(state,source):return False
    phase=state.get('final_verification')
    data=state.get(phase,{})
    names=state.get('operations',[])
    verified=data.get('motion',{})
    if (phase!='cleanup' or state.get('planar_recut',{}).get('status')!='clear'
            or verified.get('unresolved')!=[] or state.get('planar_recut',{}).get('final')!=[0,0]
            or source['name'] not in names or not rest.valid(source)):return False
    candidates=[op for op in state.get('auxiliary',[]) if op.get('derived_from')==source['name']]
    if len(candidates)!=1:return False
    ev=candidates[0]
    if (not ev.get('retained') or not rest.valid(ev) or ev['name'] not in names
            or names.index(ev['name'])<=names.index(source['name'])
            or not verified['operations'].get(ev['name'],{}).get('clear')
            or ev['feature']!=source['feature'] or ev['tool']!=source['tool']):return False
    before=source['actual']
    after=ev['actual']
    if ev.get('rest_mode')=='CAVITY_MILL':
        return bool(ev.get('native_builder')=='CavityMillingBuilder'
                    and source.get('source',{}).get('process_type')=='503'
                    and cavity_matches(before,after,ev['face_tags']))
    if (not before['part'] or after['walls_only'] or not all(before[k]==after[k] for k in
            ('area','part','walls','auto_wall','walls_only')) or
            any(not abs(after[k])<1.e-7 for k in ('side_stock','floor_stock'))):return False
    if before['area'] and after['auto_wall']:return abs(after['bottom_offset'])<1.e-7
    if ev.get('blind_slot'):
        blind=ev['blind_slot']
        return bool(not before['area'] and not after['auto_wall'] and len(after['walls'])==4
                    and set(after['walls'])==set(blind['walls']) and blind['floor'] not in after['walls']
                    and set(after['walls']+[blind['floor']])==set(ev['face_tags'])
                    and before['bottom_offset']==after['bottom_offset']==0.)
    # A through slot has explicit walls and no floor face. The exit extension
    # is a depth, not residual stock. Require the blocked and final projections.
    prior=ev.get('blocked_slot') or ev.get('open_slot',{})
    final=[q for q in state.get('passages',[]) if q['feature_id']==ev['feature']]
    slots=[s for s in state['regions'].get('slots',[]) if s['feature_id']==ev['feature']]
    return bool(not before['area'] and not after['auto_wall'] and len(after['walls'])==4
                and set(after['walls'])==set(ev['face_tags'])
                and prior.get('feature_id')==ev['feature']
                and ((ev.get('blocked_slot') and prior.get('passed') is False and abs(after['bottom_offset']-.2)<1.e-7)
                     or (ev.get('open_slot') and prior.get('passed') is True and before['bottom_offset']==after['bottom_offset']==0.))
                and len(slots)==len(final)==1 and final[0]['passed']
                and final[0]['diameter_mm']==slots[0]['diameter']==prior['diameter_mm']
                and final[0]['clear_diameter_mm']>=slots[0]['diameter']-.12)


def stamp(ctx,nx,state,ops):
    specs={e['name']:e for e in source_entries(state)}
    for op in ops:
        t=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        spec=specs[op.Name]
        uid=t.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)
        require(uid==spec['tool'] and not uid.startswith('virtual:'),'刀库来源缺失 '+op.Name)
        with_builder=ctx['setup'].CAMOperationCollection.CreateBuilder(op)
        try:
            spec['native_builder']=type(with_builder).__name__
        finally:with_builder.Destroy()
        op.SetUserAttribute('XC_PARAMETRIC_BUILDER',-1,spec['native_builder'],nx.Update.Option.Now)
        if spec.get('derived_from'):
            op.SetUserAttribute('XC_FINISH_PARENT',-1,spec['derived_from'],nx.Update.Option.Now)


def support_for(lookup,axis):
    return Z if 0.<axis[2]<.999999 and 'machine' in lookup.get('context',{}) else tuple(axis)


def placements(lookup,job):
    """A return to a previous support after a different mounting is a new setup."""
    last=None
    opened=0
    for axis in job['axes']:
        plate=support_for(lookup,axis)
        changed=last is None or math.dist(last,plate)>=1.e-6
        if changed:
            opened+=1
            last=plate
        yield opened,plate,axis,changed


def summary(r,job,pre):
    layout=list(placements(r['process_lookup'],job))
    counts=pre['summary']
    issue=' · 预检拦截' if not pre['allowed'] else ''
    return '模拟装夹 %d 次 · %d 个方向 · 候选 %d 道（含按余量决定 %d 道） · 仅仿真%s'%(
        layout[-1][0],len(layout),counts['count'],counts['conditional'],issue)


def preview(r,job,expanded=None,*,names=None):
    from WorkbenchFixedReport import setup_label as axis_name
    import WorkbenchLabels as labels
    model=r['process_lookup'].get('context',{}).get('machine')
    def setup_label(t):return axis_name(t,model)
    items=ordered_bores(r['process_lookup']['items'])
    indexed={slot['feature']:slot for slot in job['reliefs']}
    rows=[v for v in items if v['state']=='csv' and v['feature_id'] not in indexed]
    # Mirror the region generator's guard reuse. Indexing on the first
    # backing plate changes the tool direction without adding a mounting.
    for pos,(opened,plate,axis,changed) in enumerate(placements(r['process_lookup'],job)):
        if changed:
            station=names.station(opened,plate) if names is not None else labels.station('',opened,plate)
            yield station,setup_label(axis)+' · 模拟支承'
        else:
            yield 'Index（定轴转位）',setup_label(axis)+' · 沿用本装夹支承'
        if expanded:
            import WorkbenchPreflight as pf
            yield from pf.frame_rows(expanded,pos,axis)
    yield 'AreaMill（区域加工）',job['rough']['name']+' 开粗，'+job['finish']['name']+' 按材料复查精修外壁和顶面'
    yield '工艺来源','原表 %d 组 %d 道 · 其余按 P4 补充规则规划'%(len(rows),sum(len(i['stages'])for i in rows))
    if job['surfaces']:
        yield 'Surface（自由曲面区域铣）','%d 个面 · %s 球刀 · 陡峭与平缓区域精修'%(len(job['surfaces']),job['ball']['name'])
    for item in items:
        if item['level']=='REF':continue
        if item['kind']=='freeform_region' and set(item['face_tags'])<=set(job['surfaces']):continue
        if item['kind']=='boss_or_top_plane':
            yield 'FaceTop（顶面） · '+item['feature_id'],'结合整体开粗和顶面、外壁余量精修'
            continue
        if item['feature_id'] in indexed:
            slot=indexed[item['feature_id']]
            yield labels.subtype('UNDERCUT')+' · '+item['feature_id'],'%s 侧向型腔铣 · 深 %g mm · %s，替代上方槽工艺'%(
                setup_label(slot['axis']),slot['depth'],slot['tool']['name'])
            continue
        seq=' → '.join(labels.stage_title(step) for step in item['stages'])
        if item['kind'] in ('radial_through_bore','inclined_through_bore'):
            seq=setup_label(item['dimensions']['access_axis'])+(' · MillBore（斜孔分层圆铣）' if item['kind']=='inclined_through_bore' else ' · HelixBore（侧孔螺旋铣通）')
        elif item['kind']=='step_region':
            seq='Cavity（型腔铣） · 按底面及侧壁创建，替代分步平面加工'
        yield item['label']+' · '+item['level'],seq
    yield 'RestMill（补加工与复核）','保留原表参数，追加底侧精修 · 原生检查 · 双档全表面采样 · 通孔净径'


def primary_chains(rows,enabled):
    """Batch only independent, parallel hole chains with identical ordered stages."""
    if not enabled:
        return [(row,row['native']) for row in rows]
    groups={}
    for row in rows:
        key=(row['kind'],tuple(row['axis']),tuple(stage['stage']['subtype']for stage in row['native']))
        groups.setdefault(key,[]).append(row)
    schedule=[]
    for (_,axis,chain),group in groups.items():
        if axis!=Z or len(group)<2:
            schedule.extend((row,row['native'])for row in group)
            continue
        for i in range(len(chain)):
            def priority(row):
                s=row['native'][i]
                targets=s.get('targets') or []
                return tuple(t['tool']['selected_id'] for t in targets if t.get('tool'))
            schedule.extend((row,[row['native'][i]])for row in sorted(group,key=priority))
    return schedule
