"""Plan end milling for opposed inner shoulders from existing NX face adjacency."""
import WorkbenchMeasure as measure
import math
import json
from contextlib import contextmanager
from contextvars import ContextVar
from typing import NamedTuple
from WorkbenchMachine import Z, BACK, reachable
import WorkbenchCatalogCutters as catalog
import WorkbenchRoughStock as stock_policy

EPS=1.e-6
META={'SRC_TOP':'顶面找平','WEB_BACK':'背面找平','ROUGH_SIDE':'侧面开粗','FINISH_SIDE':'侧面精修',
      'SRC_REST_LEFT':'左肩清根','SRC_REST_RIGHT':'右肩清根','ROOT_YMIN':'负Y肩清根','ROOT_YMAX':'正Y肩清根'}
END={(-1,0,0):'SRC_REST_LEFT',(1,0,0):'SRC_REST_RIGHT',(0,-1,0):'ROOT_YMIN',(0,1,0):'ROOT_YMAX'}


def require(ok,text):
    if not ok:raise ValueError(text)


def dot(a,b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def plane(f):
    if f['uf_type']!=22:return None
    n=f['normal']
    axis=tuple(round(k) for k in n)
    if dot(axis,axis)==1 and math.dist(axis,n)<EPS:return axis


def extent(box,n):
    return max(dot(n,box[k:k+3]) for k in (0,3))


def shoulders(analysis):
    """Wall ends at a downward ledge extending past its outward normal.
    Qualify the actual trimmed faces in NX before sampling."""
    faces={v['tag']:v for v in analysis['faces']}
    for edge in analysis.get('edges',()):
        if not edge.get('linear') or len(edge['face_tags'])!=2 or len(edge['vertices'])!=2:continue
        floor,wall=(faces[t] for t in edge['face_tags'])
        if plane(wall)==BACK:floor,wall=wall,floor
        n=plane(wall)
        if plane(floor)!=BACK or n not in END:continue
        v,w=edge['vertices']
        if any(not math.isfinite(x) for p in (v,w) for x in p):continue
        if abs(v[2]-w[2])>EPS or abs(dot(v,n)-dot(w,n))>EPS or math.dist(v,w)<.5:continue
        if abs(v[2]-wall['bounds'][5])>EPS or v[2]-wall['bounds'][2]<=.2:continue
        if extent(floor['bounds'],n)-dot(n,v)<=.2:continue
        yield dict(axis=list(n),tag=wall['tag'],floor=floor['tag'],edge=edge['tag'],vertices=[v,w])


def axes(web):
    return [Z,tuple(web['rear_axis']),tuple(web['side_axis'])]+[tuple(v['axis']) for v in web['roots']]


def rough_tool(r,job,layout,faces):
    """Screen a wider *roughing* tool only. Keep the already selected finish path.

    This is a bounded trial on the V9, two-shoulder, open-web route. A full
    cylinder and the opposing wall span must leave room for the cutter centre
    to move one diameter either side after allowance. This is a geometric
    filter, not a feed recommendation or a fixture clearance certificate.
    """
    fallback='D6-粗'
    cfg=r['config'];lookup=r.get('process_lookup') or {}
    ap,ae=cfg.get('depth_per_cut'),cfg.get('stepover')
    if ((lookup.get('tool_library') or {}).get('sha256')!=catalog.V9 or cfg.get('rough_tool')
            or not all(type(x) in (float,int) and math.isfinite(x) and x>0 for x in (ap,ae))
            or ap>1. or not 2.4<ae<=4. or len(job['large'])!=1):
        return fallback
    bore=job['large'][0]
    d=bore.get('dimensions',{})
    if (bore.get('kind')!='radial_through_bore' or bore not in lookup.get('items',())
            or len(bore.get('face_tags',()))!=1 or d.get('native_basis')!='nx_axis_and_end_planes'
            or list(d.get('access_axis',()))!=layout['side_axis'] or bore.get('thread_data')):
        return fallback
    face=faces.get(bore['face_tags'][0],{})
    if face.get('uf_type')!=16 or face.get('sense')!=-1:return fallback
    diam,depth=d.get('diameter_mm'),d.get('depth_mm')
    if not all(type(x) in (float,int) and math.isfinite(x) and x>0
               for x in (diam,depth,d.get('nx_envelope_mm'),face.get('radius'))):
        return fallback
    uv=face.get('uv_bounds',())
    if not (len(uv)==4 and abs(uv[1]-uv[0]-math.tau)<EPS
            and abs(diam-2*face['radius'])<EPS and abs(depth-d['nx_envelope_mm'])<EPS
            and abs(abs(dot(face['direction'],layout['side_axis']))-1.)<EPS):
        return fallback
    a,b=layout['roots']
    width=dot(b['axis'],b['vertices'][0])-dot(b['axis'],a['vertices'][0])
    span=min(diam,width)-2*layout['allowance']
    # Limit the trial to explicitly supported V9 sizes.
    for size in WIDE_SIZES:
        if span>=3*size and min(layout['travel_mm'][2:])>=size:
            return 'D%d-粗'%size
    return fallback


WIDE_SIZES=(12,)
ROUGH='ROUGH_SIDE'
FINISH='FINISH_SIDE'
# NX 2412 UGOPEN/uf_param_indices.h, UF_PARAM_CUT_METHOD (300).
# These are UF values, not the ordinal of a CutPatternBuilder enum.
PERIPHERY='FollowPeriphery'
PART='FollowPart'
PATTERN_UF={PERIPHERY:4,PART:7}


def stock_label(layout):
    amount=layout['allowance']
    note=' · 薄余量受限，需核对通孔、双肩及精修能力' if amount<1. else ''
    return ('留 %.3g mm'%amount)+note


def _requested(cfg,amount,automatic):
    """Distinguish an automatic upgrade from an explicit or archived value."""
    if not stock_policy.valid(amount):return False
    if automatic:
        return (cfg.get('automatic') is True and cfg.get('finish_allowance')==.2
                and amount>=1. and stock_policy.choices(cfg)[0]==amount)
    return (amount==cfg.get('finish_allowance')
            and (amount<1. or stock_policy.choices(cfg)[0]==amount))


def _reserve_fits(r,job,layout,faces):
    """An enlarged offset requires a through web, adequate roots and a common support."""
    cfg=r['config']
    if (layout['rough_tool'] not in {'D%d-粗'%d for d in WIDE_SIZES}
            or cfg['setup_binding']['blank'].get('kind')!='auto_block'
            or not _through_web(job,layout)):
        return False
    ctx=r['process_lookup'].get('context')
    if ctx and not all(reachable(ctx,axis,Z) for axis in axes(layout)[:3]):return False
    if job.get('fixtures') and not _faced_stock(dict(job,web=layout)):return False
    # Do not consume an entire ledge or wall at the common shoulder. Proof
    # of the trimmed root and its remaining material is still required in NX.
    for root in layout['roots']:
        wall,floor=faces[root['tag']],faces[root['floor']]
        n=root['axis']
        p=root['vertices'][0]
        if min(p[2]-wall['bounds'][2],extent(floor['bounds'],n)-dot(n,p))<=layout['allowance']+EPS:
            return False
    return True


def plan(r,job,side):
    if not job.get('shell') or not job.get('large') or len(side)!=1 or job.get('floors'):return
    a=r['analysis']
    n=next(iter(side))
    if n not in END:return
    back=tuple(-d for d in n)
    faces={v['tag']:v for v in a['faces']}
    # A root normal to the spindle is already swept by the side finish pass.
    roots=sorted((v for v in shoulders(a) if dot(v['axis'],n)==0),key=lambda k:k['axis'])
    if (len(roots)!=2 or roots[0]['floor']!=roots[1]['floor']
            or any(v['tag'] not in job['shell'] or v['floor'] not in job['shell'] for v in roots)
            or dot(roots[0]['axis'],roots[1]['axis'])!=-1 or dot(roots[0]['axis'],n)!=0):return
    top=[k for k,f in faces.items() if plane(f)==Z and abs(f['bounds'][5]-a['bounds'][5])<EPS]
    rear=[k for k,f in faces.items() if plane(f)==back]
    if len(top)!=1 or len(rear)!=1:return
    bevels=job['shell_groups'].get('外缘斜面',[])
    if any(abs(faces[t]['bounds'][5]-a['bounds'][5])>EPS for t in bevels):return
    stock=r['config']['setup_binding']['blank']['bounds']
    if abs(dot(back,faces[rear[0]]['point'])-extent(a['bounds'],back))>EPS:return
    if extent(stock,back)<=extent(a['bounds'],back)+EPS:return
    cfg=r['config']
    allowance=cfg['finish_allowance']
    require(stock_policy.valid(allowance),'腹板开粗余量应为 1–2 mm，薄余量为 0.05–0.5 mm')
    travel=[stock[5]-faces[roots[0]['floor']]['bounds'][2],extent(stock,n)+extent(stock,back)]
    for root in roots:
        u=root['axis']
        travel.append(extent(stock,u)-dot(u,root['vertices'][0]))
    require(all(math.isfinite(q) and q>0 for q in travel),'肩根投影尺寸异常')
    layout=dict(roots=roots,top=top+bevels,rear=rear,side_axis=list(n),rear_axis=list(back),
                allowance=allowance,travel_mm=travel)
    for amount in stock_policy.choices(cfg):
        layout['allowance']=amount
        layout['rough_tool']=rough_tool(r,job,layout,faces)
        if amount<1.:return layout
        if _reserve_fits(r,job,layout,faces):
            if amount!=allowance:layout['automatic_stock']=True
            return layout
    raise ValueError('腹板留量不满足 V9 宽粗刀、通孔净径、双肩开口或同装夹条件')


def matches(layout,saved):
    """Legacy jobs always used D6. Keep their exact geometric comparison."""
    if not layout or not saved:return False
    # A prior automatic job used the original 0.2 mm request. It may be
    # replayed with exactly its old cutter and geometry, never regenerated
    # as a new larger offset without a fresh preview.
    if (layout.get('automatic_stock') is True and 'automatic_stock' not in saved
            and saved.get('allowance')==.2):
        layout={**layout,'allowance':.2}
        del layout['automatic_stock']
    if layout['allowance']>=1. and 'rough_tool' not in saved:return False
    if 'rough_tool' in saved:return layout==saved
    return {k:v for k,v in layout.items() if k!='rough_tool'}==saved


def tools(web,mills):
    result=[]
    rough=web.get('rough_tool','D6-粗')
    eligible={'D6-精':6.,'D6-粗':6.,**{'D%d-粗'%d:d for d in WIDE_SIZES}}
    require(rough in eligible and rough!='D6-精','腹板开粗刀型不在试算范围')
    for key in ('D6-精',rough):
        choices=[t for t in mills if t['name']==key]
        require(len(choices)==1,'需要唯一的 V9 平底刀 '+key)
        tool=choices[0];dims=tool['dimensions_mm']
        require(tool['sourcekind']=='flat' and tool['sha256']==catalog.V9
                and tool['selected_id'].startswith(catalog.V9+':')
                and abs(dims['D']-eligible[key])<EPS and dims['R']==0
                and max(web['travel_mm'])<=dims['FL']<=dims['L']
                and all(math.isfinite(dims[k]) for k in ('FL','L')),'腹板刀型、刃长或刀库异常 '+key)
        result.append(tool)
    require(result[0]['selected_id']!=result[1]['selected_id'],'腹板开粗、精修不能共用刀具记录')
    return result


class SideCut(NamedTuple):
    name: str
    cutter: str
    allowance: float
    input_after: str | None
    pattern: str | None = None

    @property
    def region(self):
        if self.pattern:
            return META[self.name]+' · 初始毛坯走刀试算 '+self.pattern
        if self.input_after:
            return META[self.name]+' · 接续'+META[self.input_after]+'后的三维在制品'
        return META[self.name]


def _through_web(job,layout):
    """Geometry shared by the pre-station planner and the live IPW trial."""
    if (job.get('strategy')!='prismatic' or job.get('bulk')
            or layout.get('rough_tool') not in {'D%d-粗'%d for d in WIDE_SIZES}
            or len(job.get('large',()))!=1):
        return False
    from WorkbenchRecut import FINE
    bore=job['large'][0]
    dims=bore.get('dimensions') or {}
    axis=layout['side_axis']
    start=dims.get('entry_center_mm') or ()
    end=dims.get('end_center_mm') or ()
    depth=dims.get('depth_mm')
    if (not stock_policy.valid(layout['allowance']) or not FINE<layout['allowance']
            or bore.get('kind')!='radial_through_bore'
            or dims.get('native_basis')!='nx_axis_and_end_planes'
            or dims.get('access_axis')!=axis or len(bore.get('face_tags',()))!=1
            or dims.get('entry_face_tag') not in (job.get('shell_groups') or {}).get('腹板面',())
            or [dims.get('exit_face_tag')]!=layout['rear']
            or dims['entry_face_tag']==dims['exit_face_tag'] or len(start)!=3 or len(end)!=3
            or not all(type(v) in (int,float) and math.isfinite(v) for v in (*start,*end,depth))
            or depth<=0 or math.dist(end,[x-depth*u for x,u in zip(start,axis,strict=True)])>EPS):
        return False
    # Both shoulders must span the same two axial planes as the through bore.
    limits=(dot(axis,end),dot(axis,start))
    if not all(math.dist(limits,sorted(dot(axis,p) for p in root['vertices']))<=EPS
               for root in layout['roots']):return False
    if layout['allowance']>=1.:
        a,b=layout['roots']
        width=dot(b['axis'],b['vertices'][0])-dot(b['axis'],a['vertices'][0])
        diam=dims.get('diameter_mm')
        if (bore.get('thread_data') or not stock_policy.finite(diam)
                or min(diam,width)-2*layout['allowance']<3*WIDE_SIZES[0]
                or min(layout['travel_mm'][2:])<WIDE_SIZES[0]):
            return False
    return True


def _faced_stock(job):
    """Require the true prior 3D IPW for a faced trial. No projected replacement."""
    layout=job['web']
    if not _through_web(job,layout):return False
    frames=job.get('fixtures') or []
    return (len(frames)==5 and [tuple(f['axis']) for f in frames]==axes(layout)
            and all(type(f.get('station')) is int and f['station']==1 and
                    tuple(f.get('support') or ())==Z for f in frames[:3]))


def _pair(layout,faced=False,pattern=None):
    return (SideCut(ROUGH,layout.get('rough_tool','D6-粗'),layout['allowance'],
                    'WEB_BACK' if faced else None,pattern),
            SideCut(FINISH,'D6-精',0.,ROUGH))


_trial=ContextVar('web_faced_stock_trial',default=False)
_pattern=ContextVar('web_rough_pattern_trial',default=None)
_root=ContextVar('web_root_entry_trial',default=None)


@contextmanager
def root_entry_trial(mode='AlongVector'):
    """One web job, unchanged rougher and finish, native open entries on both roots."""
    import WorkbenchWebLead as lead
    require(not _trial.get() and _pattern.get() is None and _root.get() is None,
            '清根引入试算不能叠加其他模式')
    token=_root.set(lead.Trial(mode))
    try:
        yield
    finally:
        _root.reset(token)


def root_region(name):
    """Candidate description for the controller's existing preview."""
    trial=_root.get()
    if trial is not None and name in END.values():return trial.region(name)
    return META[name]


@contextmanager
def faced_stock_trial():
    """Scope a comparison to one preview + generation, never to a saved recipe.

    Trimming the connecting band can split both shoulders on every lower
    level. Extra clearance returns and helices can cost more than that band.
    Keep the continuous rougher by default, including on wide through webs.
    """
    require(_pattern.get() is None and _root.get() is None,'走刀模式试算不能同时改变开粗毛坯')
    token=_trial.set(True)
    try:
        yield
    finally:
        _trial.reset(token)


@contextmanager
def pattern_trial(pattern):
    """One synchronous web preview + generation. Neither branch changes stock."""
    require(type(pattern) is str and pattern in PATTERN_UF,'不支持的腹板开粗走刀模式')
    require(not _trial.get() and _pattern.get() is None and _root.get() is None,
            '走刀试算需独立运行，不能混用毛坯或多种模式')
    token=_pattern.set(pattern)
    try:
        yield
    finally:
        _pattern.reset(token)


def side_cuts(job):
    """The candidate and the binder share the same mandatory pair and stock sources."""
    if job['web']['allowance']>=1.:
        require(_faced_stock(job),'腹板大余量需要同装夹双肩、通孔和独立宽粗刀')
    pattern=_pattern.get()
    if pattern:
        require(_faced_stock(job) and not _trial.get(),'走刀试算需要同装夹双肩、贯通大孔与已验证宽粗刀')
    return _pair(job['web'],_trial.get() and _faced_stock(job),pattern)


def passes(web,axis):
    if axis==Z:
        yield 'SRC_TOP','D6-精',web['top']
    elif axis==tuple(web['rear_axis']):
        yield 'WEB_BACK','D6-精',web['rear']
    elif axis==tuple(web['side_axis']):
        for cut in _pair(web):
            yield cut.name,cut.cutter,[]
    else:
        target,=[v for v in web['roots'] if tuple(v['axis'])==axis]
        yield END[axis],'D6-精',[target['tag']]


def _side_binding(job):
    pair=side_cuts(job)
    # Preflight has no native guards. Compare the actual bindings as soon
    # as they exist, without writing them to the preview or the job.
    guards=tuple(f.get('guard_tag') for f in job.get('fixtures',())[:3])
    cuts=job.get('cuts') or {}
    ids=tuple((cuts.get(c.cutter) or {}).get('selected_id') for c in pair)
    return pair,guards,ids,_faced_stock(job),job['web'].get('automatic_stock')


def run(job,axis,mill,intermediate):
    # Do this before the first native operation. Waiting for check_chain
    # would run an entire pair again on a duplicated side visit.
    expected=axes(job['web'])
    if _root.get() is not None:_root.get().eligible(job)
    if 'fixtures' in job:
        require([tuple(f['axis']) for f in job['fixtures']]==expected
                and len(set(expected))==len(expected),'腹板装夹方向重复、缺失或顺序变化')
    if 'axes' in job:
        require([tuple(v) for v in job['axes']]==expected,'腹板加工访问重复或与计划不符')
    if axis!=tuple(job['web']['side_axis']):
        for name,tool,tags in passes(job['web'],axis):
            mill(name,tool,tags=tags)
        return
    binding=_side_binding(job)
    (rough,finish),_,_,eligible,_=binding
    mill(rough.name,rough.cutter,tags=[])
    seen=intermediate()
    require(binding==_side_binding(job),'粗铣后装夹、刀具或粗精加工计划发生变化')
    require(all(v['tag'] in seen or v['floor'] in seen for v in job['web']['roots']),
            '粗铣后的在制品未证实双肩余量，已停止清根')
    if eligible:_require_side_stock(job,seen)
    job['initial_faces']=sorted(seen)
    mill(finish.name,finish.cutter,tags=[])


def _require_side_stock(job,seen):
    # The candidate walk supplies all faces. Only the live intermediate()
    # and replay return faces from the two actual rough-stock scans.
    bore=job['large'][0]
    wanted={bore['dimensions']['entry_face_tag'],*bore['face_tags']}
    if job['web']['allowance']>=1.:
        for root in job['web']['roots']:
            wanted.update((root['tag'],root['floor']))
    require(wanted.issubset(seen),'粗铣后未能确认腹板和大通孔的精修余量')


def _same_guard(job):
    tags=[f.get('guard_tag') for f in job['fixtures'][:3]]
    require(all(type(tag) is int and tag>0 for tag in tags) and len(set(tags))==1,
            '腹板粗精加工需要同一装夹和同一检查体')


class PatternBinding(NamedTuple):
    """Private hand-off on the transient P4 milling row, never a stored selection."""
    cut: SideCut
    axis: tuple
    guard: int
    tool_id: str
    automatic_stock: bool = False


def apply(job,name,tool,row,ev):
    web=job['web']
    axis=tuple(row['axis'])
    expected=[(t,f) for k,t,f in passes(web,axis) if k==name]
    require('_web_pattern' not in row and '_web_lead' not in row and expected==[(tool['name'],row['face_tags'])],
            '侧面及肩根加工面、方向或刀具变化')
    row.update(index_links=True)
    ev['region']=META[name]
    if name in (ROUGH,FINISH):
        rough,finish=side_cuts(job)
        cut=rough if name==ROUGH else finish
        if _faced_stock(job):
            _same_guard(job)
            tools(web,list(job['cuts'].values()))
            require(tool==job['cuts'][cut.cutter],'腹板刀具与预检绑定不符')
            if name==FINISH:_require_side_stock(job,set(job.get('initial_faces',())))
            require(not row.get('rest_min') and not row.get('local_links') and 'rest_top' not in row
                    and (not row.get('ipw_rest') or cut.input_after),
                    '腹板毛坯、转移或最小厚度与试算不符')
            ev['region']=cut.region
        if name==ROUGH:
            row['allowance']=ev['rough_allowance_mm']=cut.allowance
            if cut.pattern:
                row['_web_pattern']=PatternBinding(cut,axis,job['fixtures'][2]['guard_tag'],tool['selected_id'],
                                                   web.get('automatic_stock',False))
        if cut.input_after:row['ipw_rest']=True
    elif name in END.values():row['ipw_rest']=True
    if _root.get() is not None:_root.get().observe(job,name,tool,row,ev)


def pattern_binding(ctx,row,tool,name,mode):
    """Reject any attempt to use the web-only pattern for another P4 route."""
    token=row['_web_pattern']
    cfg=ctx.get('cfg') or {}
    positive=('depth_per_cut','stepover','spindle_rpm','cut_feed','approach_feed','retract_feed')
    require(type(token) is PatternBinding and token.cut.pattern in PATTERN_UF
            and token.cut.pattern==_pattern.get() and not _trial.get()
            and name==token.cut.name==row.get('feature_id')==ROUGH and token.cut.input_after is None
            and mode=='rough' and row.get('rule')=='MV_rough' and row.get('index_links') is True
            and row.get('face_tags')==[] and tuple(row['axis'])==token.axis and token.axis in END
            and row.get('allowance')==token.cut.allowance and ctx.get('oriented_guard') is True
            and [int(g.Tag) for g in ctx['fixtures']]==[token.guard]
            and tool['selected_id']==token.tool_id and tool['name']==token.cut.cutter
            and tool['sha256']==catalog.V9 and tool['sourcekind']=='flat'
            and tool['dimensions_mm']['D'] in WIDE_SIZES and tool['dimensions_mm']['R']==0.
            and all(type(cfg.get(k)) in (float,int) and math.isfinite(cfg[k]) and cfg[k]>0 for k in positive)
            and cfg['depth_per_cut']<=1. and 2.4<cfg['stepover']<=4.
            and _requested(cfg,token.cut.allowance,token.automatic_stock)
            and (cfg.get('setup_binding',{}).get('blank') or {}).get('kind')=='auto_block'
            and not any(k in row for k in ('ipw_rest','local_links','rest_min','rest_top',
                'micro_trial','precision_wall','follow_ledge','closed_helix_deg')),
            '腹板走刀试算与当前工序、检查体、刀具或毛坯不匹配')
    return token.cut.pattern


def pattern_values(pattern):
    # Keep constant stepover, depth-first order, clearance transfers, full
    # starting block, engagement minimization, and constant global stepdown.
    return {300:PATTERN_UF[pattern],270:1,303:2,304:1,351:0,352:1,5403:0}


def _check_pattern_record(row,pattern,finish):
    rec=row['record']
    values=pattern_values(PERIPHERY if finish else pattern)
    if finish:values[351]=1
    def one(key):
        got=[x.get('value') for x in row['native'] if x['id']==key]
        require(len(got)==1,'腹板走刀参数缺失或重复 UF'+str(key))
        return got[0]
    for key,target in values.items():
        actual=one(key)
        require(type(actual) is int and actual==target,'腹板走刀模式或保护参数不符 UF'+str(key))
    for key,target in ((264,rec['floor_stock']),(265,rec['allowance']),(272,rec['stepover']),(355,0.)):
        actual=one(key)
        require(type(actual) in (int,float) and actual==target,'腹板走刀数值不符 UF'+str(key))
    tol=rec.get('tolerance')
    require(type(tol) in (int,float) and 0<tol<=.001 and rec.get('in_tolerance')==tol==rec.get('out_tolerance')
            and one(109)==[tol,tol] and rec.get('closed_helix_setting')==rec.get('closed_ramp_setting')==1.,
            '腹板走刀试算公差或进刀设置不符')
    fields=row['ncm']['fields']
    for key in ('Root.TransferWithinLevelsSafeDistanceBuilder','TransferBetweenRegionsBuilder.SafeDistanceBuilder'):
        gap=fields.get(key) or {}
        require(gap.get('unit')=='mm' and gap.get('value')==3.,'腹板走刀试算转移距离不符')


def probes(roots):
    # The UV grid alone can miss the entire cutter-radius band along a root.
    for v in roots:
        n=v['axis']
        for key,normal,direction in [('tag',n,BACK),('floor',BACK,n)]:
            for t in (.15,.5,.85):
                p=[(1-t)*x+t*y+.2*d for x,y,d in zip(*v['vertices'],direction,strict=True)]
                yield v[key],[*p,*normal]


def sample(roots,points,uf,body,offsets):
    for tag,row in probes(roots):
        p,n=row[:3],row[3:]
        require(uf.Modeling.AskPointContainment(p,tag)==1 and
                all(uf.Modeling.AskPointContainment([x+h*y for x,y in zip(p,n)],body)==(1 if h<0 else 2)
                    for dist in offsets for h in (-dist,dist)),
                '肩根测点不能区分原始实体内外，检查修剪面 '+str(tag))
        points[str(tag)].append(row)


def links(label,order):
    names={'台肩底面':{'ROUGH_SIDE','FINISH_SIDE',*END.values()},
           '外轮廓侧壁':{'ROUGH_SIDE','FINISH_SIDE',*END.values()},
           '外缘斜面':{'SRC_TOP'},'腹板面':{'ROUGH_SIDE','FINISH_SIDE'},'外凸圆弧':{'ROUGH_SIDE','FINISH_SIDE'}}
    return [n for n in order if n in names[label]]


def evidence(job,after,linked,confirmed):
    import WorkbenchP4 as p4
    def report(label,steps,faces):
        linked[label]=steps
        confirmed[label]=all(not v['stock'] and not v['missing'] and not v['unsampled']
                             for v in (p4.counts(dict(face_tags=faces),scan) for scan in after))
    for v in job['web']['roots']:
        report('SHOULDER_'+str(v['edge']),['ROUGH_SIDE','FINISH_SIDE',END[tuple(v['axis'])]],[v['tag'],v['floor']])
    for key,step in [('top','SRC_TOP'),('rear','WEB_BACK')]:
        report('WEB_'+key.upper(),[step],job['web'][key])


def _check_stock_chain(state,events):
    """Require the original prefix and physical support, never just an IPW flag."""
    from WorkbenchRecut import valid
    job=state['multiside']
    _same_guard(job)
    order=state['operations']
    prefix=state['original_operations']
    stock=state.get('original') or {}
    motion=stock.get('motion') or {}
    require(order[0]=='SRC_TOP' and prefix[-2:]==['WEB_BACK',ROUGH]
            and stock.get('status')=='MESH_GENERATED' and stock.get('operations')==len(prefix)
            and motion.get('unresolved')==[] and list(motion.get('operations',{}))==prefix,
            '腹板开粗前缺少连续的找平刀路或粗后在制品')
    for name in ('SRC_TOP','WEB_BACK',ROUGH):
        row=events[name]
        path=motion['operations'][name]
        require(valid(row) and path.get('clear') is True and tuple(path['axis'])==tuple(row['axis']),
                '腹板在制品前序刀路或原生检查不符 '+name)
    _require_side_stock(job,set(job['initial_faces']))


def check_chain(state,audit=None):
    job=state['multiside'];web=job['web']
    order=state['operations']
    require(ROUGH in order,'腹板开粗工序缺失')
    rough=order.index(ROUGH)
    require(job['strategy']=='prismatic' and not job.get('bulk')
            and state['original_operations']==order[:rough+1] and order[rough+1:rough+2]==[FINISH]
            and len(set(order))==len(order),'腹板开粗与光刀的分界不符')
    path={tuple(v['axis']):v for v in job['fixtures']}
    require(len(path)==len(job['fixtures'])==5 and list(path)==axes(web),
            '腹板必须先找平、开粗和精修，再按在制品清根，请重新生成装夹计划')
    expected=[(a,k,t,f) for a in path for k,t,f in passes(web,a)]
    require([x[1] for x in expected]==[x['name'] for x in state['auxiliary']]==[n for n in order if n in META],
            '肩根、腹板工序顺序或相应刀具缺失')
    tools(web,list(job['cuts'].values()))
    events={ev['name']:ev for ev in state['auxiliary']}
    saved=audit is not None or state.get('final_verification')=='cleanup'
    # Reopening a file must never consult a pending generation trial.
    pair=_pair(web) if saved else side_cuts(job)
    regions=[events[c.name].get('region') for c in pair]
    plain=[META[c.name] for c in pair]
    eligible=_faced_stock(job)
    require(stock_policy.valid(web['allowance']) and (web['allowance']<1. or eligible)
            and ('automatic_stock' not in web or web['automatic_stock'] is True and web['allowance']==1.),
            '腹板开粗留量、孔径或同装夹条件不符')
    faced=bool(pair[0].input_after)
    pattern=pair[0].pattern
    if saved:
        pattern=next((key for key in PATTERN_UF
                      if regions==[c.region for c in _pair(web,False,key)]),None)
    rows={}
    if audit is not None:
        require([v['id'] for v in audit['operations']]==order,'腹板实读工序缺失、重复或顺序不符')
        rows={v['id']:v for v in audit['operations']}
        # Replay the recorded native mode. Neither a translated caption nor
        # upgrading the planner can grant an old job a different input IPW.
        modes=[v.get('value') for v in rows[ROUGH]['native'] if v['id']==351]
        faced=modes==[1]
    elif saved:
        # Coverage has no native audit. Match only a known description.
        # Replay separately requires native 351 for every operation below.
        faced=regions==[c.region for c in _pair(web,True)]
    roots=[END[tuple(v['axis'])] for v in web['roots']]
    marked=any(events[k].get('region') not in (None,META[k]) for k in roots)
    if marked or (not saved and _root.get() is not None):
        import WorkbenchWebLead as lead
        require(eligible and not faced and not pattern,'清根引入与粗精工况冲突')
        lead.check_chain(state,events,rows,None if saved else _root.get())
    if eligible and not (web['allowance']<1. and saved and not faced and regions==plain):
        require(not (faced and pattern) and regions==[c.region for c in _pair(web,faced,pattern)],
                '腹板毛坯模式与粗精加工的在制品来源不符')
        _check_stock_chain(state,events)
    else:
        require(not faced and (regions==plain or (not eligible and regions==[None,None])),
                '腹板毛坯模式与装夹或工序不符')
    for (axis,name,tool,tags),ev in zip(expected,state['auxiliary'],strict=True):
        target=web['allowance'] if name==ROUGH else 0.
        require(tuple(ev['axis'])==axis and ev['face_tags']==tags and ev.get('retained') is True
                and ev['tool']==job['cuts'][tool]['selected_id']
                and ev['guard_tag']==path[axis]['guard_tag'] and ev.get('rough_allowance_mm',0.)==target,
                '肩根加工范围、刀具、余量或支承变化 '+name)
        if audit is not None:
            e=rows[name];rec=e['record']
            import WorkbenchP4 as p4
            p4.check_indexed_links(e)
            if name in (ROUGH,FINISH):
                if pattern:_check_pattern_record(e,pattern,name==FINISH)
                else:
                    # A legacy receipt cannot be used to hide a FollowPart trial.
                    methods=[v.get('value') for v in e['native'] if v['id']==300]
                    require(not methods or (methods==[PATTERN_UF[PERIPHERY]] and type(methods[0]) is int),
                            '腹板试算标记与原生走刀模式不符')
            if name in END.values() and not marked:
                fields=e.get('ncm',{}).get('fields',{})
                if fields.get('EngageOpenAreaBuilder.EngRetType')==6:
                    import WorkbenchShoulderProfile as profile
                    profile.check_record(e,state)
                else:
                    require(fields.get('EngageOpenAreaBuilder.EngRetType',7)==7 and
                            (fields.get('EngageOpenAreaBuilder.ExtendAfterArc') or {}).get('value',0.)==0.,
                            '未声明的清根侧进模式')
            values=[v.get('value') for v in e['native'] if v['id']==351]
            value=int(name==FINISH or name in END.values() or name==ROUGH and faced)
            require(values==[value] and type(values[0]) is int,'腹板毛坯模式不符 '+name)
            require(rec['tool_id']==ev['tool'] and rec['kind']=='flat' and rec['builder']=='CavityMillingBuilder'
                    and rec['ipw_check'] is True and rec['collision_check'] is True
                    and all(measure.same(target,rec[k],'mm') for k in ('allowance','wall_stock','floor_stock')),
                    '腹板铣削参数或原生检查状态异常 '+name)
    return faced


def check_request(job,original,audit):
    """Cross-check the pair against the original inputs, including the D6 clamps."""
    cfg=original['config']
    def positive(v):
        return type(v) in (float,int) and math.isfinite(v) and v>0
    require(all(positive(cfg.get(k)) for k in ('depth_per_cut','stepover','spindle_rpm',
                'cut_feed','approach_feed','retract_feed','finish_allowance'))
            and _requested(cfg,job['web']['allowance'],job['web'].get('automatic_stock',False)),
            '腹板请求参数或精修留量不符')
    records=[v for v in audit['operations'] if v['id'] in (ROUGH,FINISH)]
    require([v['id'] for v in records]==[ROUGH,FINISH],'腹板粗精实读顺序不符')
    for cut,row in zip(_pair(job['web']),records,strict=True):
        tool=job['cuts'][cut.cutter]
        dims=tool['dimensions_mm']
        limit=.4*dims['D']
        rec=row['record']
        expected=dict(d=dims['D'],fl=dims['FL'],length=dims['L'],rpm=cfg['spindle_rpm'],
                      feed=cfg['cut_feed'],step_feed=cfg['cut_feed'],
                      approach_feed=cfg['approach_feed'],engage_feed=cfg['approach_feed'],
                      retract_feed=cfg['retract_feed'],departure_feed=cfg['retract_feed'],
                      stepdown=min(limit,cfg['depth_per_cut']),stepover=min(limit,cfg['stepover']))
        if job['web']['allowance']>=1.:
            require(all(stock_policy.finite(rec.get(k)) and measure.same(cut.allowance,rec[k],'mm')
                        for k in ('allowance','wall_stock','floor_stock')),
                    '腹板侧壁或底面余量回读异常 '+cut.name)
        thresholds=[v.get('value') for v in row['native'] if v['id']==355]
        require(rec.get('tool_id')==tool['selected_id'] and rec.get('radius')==0.
                and positive(rec.get('depth')) and rec['depth']<=job['web']['travel_mm'][1]+.0001
                and all(positive(rec.get(k)) and measure.field(k,v,rec[k]) for k,v in expected.items())
                and thresholds==[0.] and type(thresholds[0]) in (float,int),
                '腹板刀径、层深、步距、转速、进给、行程或在制品最小厚度不符 '+cut.name)


def replay(state,read,audit,*,benchmark=False):
    faced=check_chain(state,audit)
    job=state['multiside']
    original=json.loads(read('plan.json',None))
    expected=plan(original,job,{tuple(v['dimensions']['access_axis']) for v in job['large']})
    require(matches(expected,job['web']),'腹板加工的原始几何、肩根轴、开粗刀或余量发生变化')
    if faced or (_faced_stock(job) and
                 any(v['name']==FINISH and v.get('region')!=META[FINISH] for v in state['auxiliary'])):
        check_request(job,original,audit)
    data=json.loads(read('samples.json',state['stock_steps']['samples_sha256'] if benchmark else None))
    for tag,row in probes(expected['roots']):
        require(row in data[str(tag)],'缺少肩根邻接测点 '+str(tag))
    seen=set()
    for name,offset in (('comparison.json',.18),('fine.json',.06)):
        scan=json.loads(read('original/'+name,None))
        require(scan['offset_mm']==offset and scan['mesh_sha256']==state['original']['mesh']['file_sha256']
                and scan['missing']==scan['boundary_or_nonmanifold_edges']==0
                and all(len(data[k])==v['count'] for k,v in scan['faces'].items()),
                '腹板粗加工中间毛坯或测点记录不一致')
        seen.update(int(k) for k,v in scan['faces'].items() if v['stock'])
    require(sorted(seen)==job['initial_faces'],'腹板粗加工余量归属变化')
    if any(v['name'] in END.values() and v.get('region') not in (None,META[v['name']])
           for v in state['auxiliary']):
        import WorkbenchWebLead as lead
        lead.replay(state,read,audit,original)
    if benchmark:
        import WorkbenchWebMotion as motion
        return motion.benchmark(state,read,audit,original,data)
