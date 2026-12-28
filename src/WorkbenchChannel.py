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
            return dict(rough=rough['name'],finish=finish['name'],allowance=reserve,
                        rough_id=rough['selected_id'],finish_id=finish['selected_id'],
                        travel_mm=travel,min_radius_mm=radius)
    raise ValueError('没有满足圆角、留量和行程的独立 V9 流道粗刀')


def verified_tools(r,job,mills):
    pair=job['channel_pair']
    require(pair and plan(r,job,mills)==pair,'流道粗精刀、槽底半径、行程或余量已变化')
    for key in ('side','rear'):
        axis=tuple(job[key])
        frames=[v for v in job['fixtures'] if tuple(v['axis'])==axis]
        require(len(frames)==1 and tuple(frames[0]['support'])==axis,
                '流道侧面及背面需按刀轴独立支承')
    return [next(t for t in mills if t['name']==pair[k]) for k in ('finish','rough')]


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
