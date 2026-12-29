"""Side milling on proven through-width channel fillets."""
import math
import WorkbenchCatalogCutters as catalog
import WorkbenchP4 as p4

EPS=1.e-5
SIDE=(0.,1.,0.)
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


def face_cutter(model,blank,axis,tags,cfg,mills,travel):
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
    if (any(abs(box[i]-part[edge])>EPS for i in (k,k+3))
            or any(stock[i]>part[i]+EPS or stock[i+3]<part[i+3]-EPS for i in range(3))):return
    spans=[]
    for i in range(3):
        if i==k:continue
        if any(abs(box[j]-part[j])>EPS for j in (i,i+3)):return
        spans.append(part[i+3]-part[i])
    ae,ap=cfg.get('stepover'),cfg.get('depth_per_cut')
    excess=axis[k]*(stock[edge]-part[edge])
    if not (positive(ae) and positive(ap) and EPS<excess<=min(ap,1.)+EPS and ap<=2.4):return
    width,length=sorted(spans)
    # Retain the configured feed, depth and step limits. Stop at D10 (4 mm step).
    # Require room for two diameters and a real pass-count saving on a long cut.
    if width<16. or length<4*width or ae<=2.4:return
    def passes(d):return math.ceil(width/min(ae,.4*d)-1.e-9)
    candidates=[]
    for dia in (8,10):
        if width<2*dia or passes(dia)>=passes(6):continue
        rows=[t for t in mills if t.get('name')=='D%d-精'%dia]
        if len(rows)!=1 or not _size(rows[0],dia,travel):continue
        if sum(t.get('selected_id')==rows[0]['selected_id'] for t in mills)!=1:continue
        candidates.append((passes(dia),dia,rows[0]))
    if candidates:return min(candidates)[2]


def rear_tool(job):
    return (job.get('channel_pair') or {}).get('rear_finish','D6-精')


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
    require(positive(reserve) and .06<reserve<=.5,'流道侧面开粗余量须大于 0.06 且不超过 0.5 mm')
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
    for dia in (8,6):
        if dia/2+reserve+EPS>=radius:continue
        rough=tool('D%d-粗'%dia,dia)
        if rough and rough['selected_id']!=finish['selected_id']:
            pair=dict(rough=rough['name'],finish=finish['name'],allowance=reserve,
                        rough_id=rough['selected_id'],finish_id=finish['selected_id'],
                        travel_mm=travel,min_radius_mm=radius)
            facing=face_cutter(model,blank,job.get('rear',()),job.get('rear_faces',()),cfg,mills,travel)
            if facing:
                pair.update(rear_finish=facing['name'],rear_finish_id=facing['selected_id'])
            return pair
    raise ValueError('没有满足圆角、留量和行程的独立 V9 流道粗刀')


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
    return [next(t for t in mills if t['name']==pair[k]) for k in keys]


def check_tool(pair,name,tool):
    role='rough' if name=='ROUGH_SIDE' else 'finish'
    key=pair[role]
    dia={'D8-粗':8,'D6-粗':6,'D6-精':6}.get(key)
    require(name in PASSES and pair['finish']=='D6-精' and pair['rough'] in ('D8-粗','D6-粗')
            and pair['rough_id']!=pair['finish_id'] and tool['name']==key
            and tool['selected_id']==pair[role+'_id'] and positive(pair['travel_mm'])
            and _size(tool,dia,pair['travel_mm'])
            and positive(pair['allowance']) and .06<pair['allowance']<=.5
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
    else:
        row['ipw_rest']=True
