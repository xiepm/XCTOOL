"""Side milling on proven through-width channel fillets."""
import math
import WorkbenchRoughStock as stock_policy
import WorkbenchCatalogCutters as catalog
import WorkbenchP4 as p4

EPS=1.e-5
SIDE=(0.,1.,0.)
TOP=(0.,0.,1.)
PASSES=('ROUGH_SIDE','FINISH_SIDE')


def require(condition,text):
    if not condition:raise ValueError(text)


def positive(value):
    return type(value) in (int,float) and math.isfinite(value) and value>0


def active(job):
    return job.get('strategy')=='channel' and 'channel_pair' in job


def end_drilling(job,faces,bounds):
    """Finish the entry plane before independent end drills. Keep galleries before cross bores."""
    if not active(job):return
    galleries={tuple(h['dimensions']['access_axis']) for h in job['holes']
               if h['kind']=='indexed_stepped_bore'}
    if len(galleries)!=1:return
    end=tuple(-v for v in next(iter(galleries)))
    if end not in ((1,0,0),(-1,0,0)):return
    holes=[h for h in job['holes'] if tuple(h['dimensions'].get('access_axis',()))==end]
    if not holes:return
    x=bounds[3 if end[0]>0 else 0]
    for h in holes:
        d=h['dimensions']
        f=faces.get(d.get('entry_face_tag')) or {}
        b=f.get('bounds') or ()
        if (h['kind']!='indexed_cone_bore' or d.get('crossing_face_tags')!=[] or
                f.get('uf_type')!=22 or tuple(f.get('normal',()))!=end or len(b)!=6 or
                not all(abs(b[i]-x)<EPS for i in (0,3))):return
    return end


def _size(tool,dia,travel):
    d=tool.get('dimensions_mm') or {}
    return (tool.get('sourcekind')=='flat' and tool.get('sha256')==catalog.V9
            and str(tool.get('selected_id','')).startswith(catalog.V9+':')
            and positive(d.get('D')) and abs(d['D']-dia)<EPS and d.get('R')==0.
            and positive(d.get('FL')) and positive(d.get('L')) and travel<=d['FL']<=d['L'])


def _face_band(model,f,k,rectangular):
    """Conservative lower bound on contiguous width, using the actual exterior wire.

    Split the long axis at every vertex and bore extremum. Each strip must have
    exactly two outside crossings. Bound monotone sides by their worse endpoint
    and remove the full diameter of each intersecting bore, not just its chord.
    """
    box=f['bounds']
    x,y=sorted((j for j in range(3) if j!=k),key=lambda j:box[j]-box[j+3])
    width=box[y+3]-box[y]
    if 'edge_tags' not in f and 'edges' not in model:
        # Keep the established long-plane threshold for bounds-only descriptions.
        return width if not rectangular and box[x+3]-box[x]>=4*width else 0.
    tags=f.get('edge_tags') or ()
    edges=[e for e in model.get('edges') or () if f['tag'] in (e.get('face_tags') or ())]
    if (len(tags)<4 or len(edges)!=len(tags) or len(set(tags))!=len(tags)
            or {e.get('tag') for e in edges}!=set(tags)):return 0.
    def vector(p):
        return isinstance(p,(tuple,list)) and len(p)==3 and all(type(v) in (float,int) and math.isfinite(v) for v in p)
    cuts={box[x],box[x+3]}
    wires,holes,degree=[],[],{}
    for e in edges:
        pts=e.get('vertices') or ()
        if (len(set(e['face_tags']))!=2 or len(pts)!=2 or not all(vector(p) for p in pts)
                or any(abs(p[k]-box[k])>EPS or any(not box[j]-EPS<=p[j]<=box[j+3]+EPS
                                                  for j in (x,y)) for p in pts)):return 0.
        p,q=pts
        if e.get('circular') is True:
            arc=e.get('arc_geometry') or {}
            c,r,axis,sweep=(arc.get(j) for j in ('center','radius','axis','sweep_radians'))
            if (e.get('linear') or not vector(c) or not positive(r) or not vector(axis) or not positive(sweep)
                    or abs(c[k]-box[k])>EPS or abs(abs(axis[k])-1)>EPS
                    or math.hypot(axis[x],axis[y])>EPS or any(abs(math.dist(v,c)-r)>EPS for v in pts)):return 0.
            if abs(sweep-math.tau)<EPS:
                if (math.dist(p,q)>EPS or
                        not all(box[i]+r+EPS<c[i]<box[i+3]-r-EPS for i in (x,y))):return 0.
                holes.append((c[x]-r,c[x]+r,c[y]-r,c[y]+r))
                cuts.update((c[x]-r,c[x]+r))
                continue
            # Only axis-aligned quarter arcs have their extrema at the endpoints.
            if (rectangular or abs(sweep-math.pi/2)>EPS
                    or not ((abs(p[x]-c[x])<EPS and abs(q[y]-c[y])<EPS)
                            or (abs(q[x]-c[x])<EPS and abs(p[y]-c[y])<EPS))):return 0.
        elif e.get('linear') is not True:return 0.
        if math.dist(p,q)<=EPS:return 0.
        if rectangular and not any(abs(p[j]-box[b])<EPS and abs(q[j]-box[b])<EPS
                                   for j in (x,y) for b in (j,j+3)):return 0.
        for v in pts:
            key=(round(v[x],6),round(v[y],6))
            degree[key]=degree.get(key,0)+1
            cuts.add(v[x])
        wires.append((min(p[x],q[x]),max(p[x],q[x]),min(p[y],q[y]),max(p[y],q[y])))
    if len(wires)<4 or (rectangular and len(wires)!=4) or set(degree.values())!={2}:return 0.
    stops=sorted(cuts)
    for left,right in zip(stops,stops[1:]):
        if right-left<EPS:continue
        u=(left+right)/2
        band=sorted((lo,hi) for a,b,lo,hi in wires if a<u<b)
        if len(band)!=2:return 0.
        start,end=band[0][1],band[1][0]
        gap=0.
        for lo,hi in sorted((lo,hi) for a,b,lo,hi in holes if a<u<b):
            if lo<=start+EPS or hi>=end-EPS:return 0.
            gap=max(gap,lo-start)
            start=hi
        width=min(width,max(gap,end-start))
    return width


def face_cutter(model,blank,axis,tags,cfg,mills,travel,*,rectangular=False):
    """Select only for one supported outer plane. Never infer a pocket tool from its box."""
    if (len(tags)!=1 or len(axis)!=3 or sum(v!=0 for v in axis)!=1
            or max(map(abs,axis))!=1 or model.get('units')!='mm'
            or blank.get('kind')!='auto_block' or cfg.get('tool_assemblies')
            or cfg.get('finish_tool') or cfg.get('rough_tool')
            or cfg.get('automatic') is not True or not positive(travel)):return
    target=[f for f in model['faces'] if f['tag']==tags[0]]
    if len(target)!=1 or target[0].get('uf_type')!=22:return
    f=target[0]
    if tuple(f.get('normal',()))!=tuple(axis):return
    box,part,stock=(x.get('bounds') or () for x in (f,model,blank))
    if any(len(b)!=6 or not all(type(x) in (float,int) and math.isfinite(x) for x in b)
           for b in (box,part,stock)):return
    k=next(i for i,v in enumerate(axis) if v)
    edge=k+3 if axis[k]>0 else k
    if (any(part[i]>=part[i+3] for i in range(3)) or stock[k+3]-stock[k]>travel+EPS
            or any(abs(box[i]-part[edge])>EPS for i in (k,k+3))
            or any(stock[i]>part[i]+EPS or stock[i+3]<part[i+3]-EPS for i in range(3))):return
    spans=[]
    for i in range(3):
        if i==k:continue
        if any(abs(box[j]-part[j])>EPS for j in (i,i+3)):return
        spans.append(part[i+3]-part[i])
    ae,ap=cfg.get('stepover'),cfg.get('depth_per_cut')
    excess=axis[k]*(stock[edge]-part[edge])
    if not (positive(ae) and positive(ap) and EPS<excess<=min(ap,1.)+EPS and ap<=2.4):return
    width=min(spans)
    # Retain the configured feed, depth and step limits. Stop at D10 (4 mm step).
    # CAVITY_MILL may follow the boundary or traverse the face. Require a projected
    # saving in both patterns instead of imposing an unrelated length/width ratio.
    if width<16. or ae<=2.4:return
    band=_face_band(model,f,k,rectangular)
    def passes(d):
        step=min(ae,.4*d)
        return (math.ceil(width/(2*step)-1.e-9),math.ceil(width/step-1.e-9))
    base=passes(6)
    candidates=[]
    for dia in (8,10):
        count=passes(dia)
        if band<2*dia or any(new>=old for new,old in zip(count,base)):continue
        rows=[t for t in mills if t.get('name')=='D%d-精'%dia]
        if len(rows)!=1 or not _size(rows[0],dia,travel):continue
        if sum(t.get('selected_id')==rows[0]['selected_id'] for t in mills)!=1:continue
        candidates.append((count,dia,rows[0]))
    if candidates:return min(candidates)[2]


def rear_tool(job):
    return (job.get('channel_pair') or {}).get('rear_finish','D6-精')


def top_tool(job):
    return (job.get('channel_pair') or {}).get('top_finish','D6-精') if active(job) else 'D6-精'


def top_cutter(model,blank,tags,cfg,mills):
    """Only promote the first facing cut with a single verified rectangular outer wire."""
    if len(tags)!=1 or len(blank.get('bounds') or ())!=6:return
    stock=blank['bounds']
    if not all(type(n) in (int,float) for n in stock):return
    return face_cutter(model,blank,TOP,tags,cfg,mills,stock[5]-stock[2],rectangular=True)


def plan(r,job,mills=None):
    """Never promote sketches or nominal slot text to a verified tool pair."""
    if job.get('strategy')!='channel' or tuple(job['side'])!=SIDE:return
    ref=r['process_lookup'].get('tool_library') or {}
    model=r['analysis']
    cfg=r['config']
    blank=(cfg.get('setup_binding') or {}).get('blank') or {}
    slots=[item for item in job['items'] if item['kind']=='filleted_slot']
    if (not slots or model.get('units')!='mm' or ref.get('sha256')!=catalog.V9 or not ref.get('path')
            or blank.get('kind')!='auto_block' or not blank.get('bounds') or not model.get('bounds')):return
    stock,part=blank['bounds'],model['bounds']
    require(all(len(box)==6 and all(type(n) in (float,int) and math.isfinite(n) for n in box)
                and all(box[i]<box[i+3] for i in range(3)) for box in (stock,part))
            and all(stock[i]<=part[i]+EPS and stock[i+3]>=part[i+3]-EPS for i in range(3)),
            '流道毛坯尺寸无效或不能包容工件')
    travel=stock[4]-stock[1]
    faces={f['tag']:f for f in model['faces']}
    radii=[]
    for item in slots:
        dims=item['dimensions']
        sides=dims.get('side_face_tags')
        if not sides or any(t not in faces for t in sides):return
        arcs=[faces[t] for t in sides if faces[t]['uf_type']==16]
        if not arcs:return
        radius=dims.get('bottom_radius_mm')
        require(dims.get('native_basis')=='horizontal_bottom_cylinder' and positive(radius)
                and set(sides)<=set(item['face_tags']) and len(arcs)==2
                and len({f['tag'] for f in arcs})==2,'流道圆角归属不完整')
        for f in arcs:
            axis=f.get('direction') or []
            b=f.get('bounds') or []
            require(f.get('sense')==-1 and positive(f.get('radius')) and abs(f['radius']-radius)<EPS
                    and len(axis)==3 and min(math.dist(axis,SIDE),math.dist(axis,(0.,-1.,0.)))<EPS
                    and len(b)==6 and abs(b[1]-part[1])<EPS and abs(b[4]-part[4])<EPS,
                    '流道槽底半径、凹向或贯通范围不符')
            radii.append(f['radius'])
    reserve=cfg.get('finish_allowance')
    require(stock_policy.valid(reserve) and reserve>.06,'流道开粗留量须为 1–2 mm，薄余量须大于 0.06 且不超过 0.5 mm')
    require(not cfg.get('rough_tool') and all(positive(cfg.get(k)) for k in
            ('spindle_rpm','cut_feed','approach_feed','retract_feed','stepover','depth_per_cut')),
            '需核对自动粗刀、转速、进给、步距及切深')
    if mills is None:mills=p4.mills(ref)
    def tool(name,d):
        matches=[t for t in mills if t['name']==name]
        if len(matches)==1 and _size(matches[0],d,travel):return matches[0]
    finish=tool('D6-精',6)
    radius=min(radii)
    require(finish and radius>3.+EPS,'流道精修刀、槽底半径或有效刃长未核实')
    cutters={d:tool('D%d-粗'%d,d) for d in (8,6)}
    sizes=[d for d,rough in cutters.items() if rough and rough['selected_id']!=finish['selected_id']]
    reserve,dia=stock_policy.channel(cfg,radius,sizes)
    rough=cutters[dia]
    pair=dict(rough=rough['name'],finish=finish['name'],allowance=reserve,
                rough_id=rough['selected_id'],finish_id=finish['selected_id'],
                travel_mm=travel,min_radius_mm=radius)
    facing=face_cutter(model,blank,job.get('rear',()),job.get('rear_faces',()),cfg,mills,travel)
    if facing:
        pair.update(rear_finish=facing['name'],rear_finish_id=facing['selected_id'])
    top=top_cutter(model,blank,job.get('top',()),cfg,mills)
    if top:
        pair.update(top_finish=top['name'],top_finish_id=top['selected_id'],
                    top_travel_mm=stock[5]-stock[2])
    return pair


def verified_tools(r,job,mills):
    pair=job['channel_pair']
    require(pair and plan(r,job,mills)==pair,'流道粗精刀、槽底半径、行程或余量已变化')
    for key in ('side','rear'):
        axis=tuple(job[key])
        frames=[v for v in job['fixtures'] if tuple(v['axis'])==axis]
        require(len(frames)==1 and tuple(frames[0]['support'])==axis,
                '流道侧面及背面需按刀轴独立支承')
    keys=['finish','rough']
    if 'rear_finish' in pair:keys.append('rear_finish')
    if 'top_finish' in pair:
        frames=[v for v in job['fixtures'] if tuple(v['axis'])==TOP]
        require(len(frames)==1 and tuple(frames[0]['support'])==TOP and frames[0]['station']==1,
                '顶面光刀需在首装同向支承下执行')
        if pair['top_finish']!=pair.get('rear_finish'):keys.append('top_finish')
    return [next(t for t in mills if t['name']==pair[k]) for k in keys]


def check_tool(pair,name,tool):
    role='rough' if name=='ROUGH_SIDE' else 'finish'
    key=pair[role]
    dia={'D8-粗':8,'D6-粗':6,'D6-精':6}.get(key)
    require(name in PASSES and pair['finish']=='D6-精' and pair['rough'] in ('D8-粗','D6-粗')
            and pair['rough_id']!=pair['finish_id'] and tool['name']==key
            and tool['selected_id']==pair[role+'_id'] and positive(pair['travel_mm'])
            and _size(tool,dia,pair['travel_mm'])
            and stock_policy.valid(pair['allowance']) and pair['allowance']>.06
            and positive(pair['min_radius_mm'])
            and dia/2+(pair['allowance'] if role=='rough' else 0.)+EPS<pair['min_radius_mm'],
            '流道粗精刀或余量与预览不符 '+name)


def apply(job,name,tool,row,ev):
    if name not in PASSES:return
    require(active(job) and tuple(row['axis'])==tuple(job['side'])==SIDE and not row.get('face_tags'),
            '流道侧向刀轴或加工范围不符')
    pair=job['channel_pair']
    check_tool(pair,name,tool)
    row['index_links']=True
    if name=='ROUGH_SIDE':
        row['allowance']=ev['rough_allowance_mm']=pair['allowance']
        row['channel_rough']=True
    else:
        row['ipw_rest']=True
