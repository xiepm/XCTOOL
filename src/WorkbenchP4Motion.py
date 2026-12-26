"""Check native CLSF against each commanded segment and a virtual support plane per setup.
No interpolation across tool changes. This does not check clamps or a machine envelope.
"""
import math
from pathlib import Path

def dot(a,b):
    return sum(x*y for x,y in zip(a,b))

def numbers(text):
    a=list(map(float,text.split(',')))
    if not all(map(math.isfinite,a)):raise ValueError('CLSF non-finite coordinate')
    return a

def bevel_links(lines):
    """Check NX Z-level interpolation in local XYZ (linear CLSF colour 36).

    This checks the programmed chord, not actual contact or a cutter rating.
    An arc's chord is no longer than its projection and bounds slope above.
    """
    level=False
    last=None
    count=0
    maximum=0.
    for line in lines:
        if line.startswith('PAINT/COLOR,'):
            level=line.strip()=='PAINT/COLOR,36'
        if not line.startswith('GOTO/'):continue
        point=numbers(line[5:])[:3]
        if len(point)!=3:raise ValueError('缺少倒角刀位坐标')
        if level and last and point[2]<last[2]:
            slope=math.degrees(math.atan2(last[2]-point[2],math.dist(last[:2],point[:2])))
            if slope>1.:raise ValueError('倒角层间下降过陡 %.3f°'%slope)
            maximum=max(slope,maximum)
            count+=1
        last=point
    return dict(descending_chords=count,max_degrees=maximum if count else None)


def spiral_finish(lines,start,end,center,rad,depth):
    """NX helical entry plus spiral. Require an uninterrupted closed finish orbit
    of four quarter turns at the programmed radius and floor. No inferred arc direction.
    """
    z=center[2]-depth
    if not (0<rad and depth>0):raise ValueError('invalid spiral')
    target=[]
    for i in range(start+1,end):
        s=lines[i]
        if not s.startswith(('GOTO/','CIRCLE/')):continue
        if s.startswith('GOTO/'):
            target.append(('p',numbers(s[5:])))
        else:
            raw,_,repeat=s[7:].partition(',TIMES,')
            target.append(('h' if repeat else 'a',numbers(raw)))
    if sum(k=='h'for k,p in target)!=1:raise ValueError('spiral helix count')
    helix=next(i for i,(k,p) in enumerate(target) if k=='h')
    signs=[]
    orbit=[]
    for i,(kind,c) in enumerate(target):
        if kind=='p':continue
        if i==0 or i+1>=len(target) or target[i-1][0]!='p' or target[i+1][0]!='p':
            raise ValueError('arc endpoints missing')
        p=target[i-1][1];q=target[i+1][1]
        if (len(c)<7 or len(p)<3 or len(q)<3 or c[3:6]!=[0.,0.,-1.] or c[6]<=0 or
            math.dist(c[:2],center[:2])+c[6]>rad+.0002 or
            any(abs(math.dist(v[:2],c[:2])-c[6])>.00021 for v in (p,q))):
            raise ValueError('arc radius does not match endpoints')
        if kind=='h':
            # A final fractional turn (e.g. 4.45 mm descent at 1 mm pitch)
            # ends at a different azimuth. Both points must be on the same
            # centred cylinder, and the separate finish orbit must still close.
            if (p[2]<center[2]-.00021 or abs(q[2]-z)>.00021 or p[2]<=q[2]
                    or math.dist(c[:2],center[:2])>.00011 or c[6]>=rad):raise ValueError('invalid spiral entry')
        elif i>helix:
            if any(abs(v[2]-z)>.00021 for v in (p,q,c)):raise ValueError('spiral floor')
            if abs(c[6]-rad)>.00011 or math.dist(c[:2],center[:2])>.00011:continue
            if orbit and i!=orbit[-1][0]+2:raise ValueError('discontinuous finish')
            if abs(math.dist(p[:2],q[:2])-math.sqrt(2)*rad)>.00025:raise ValueError('not a quarter orbit')
            signs.append((p[0]-center[0])*(q[1]-center[1])>(p[1]-center[1])*(q[0]-center[0]))
            orbit.append((i,p,q))
    if len(orbit)!=4 or len(set(signs))!=1 or math.dist(orbit[0][1],orbit[-1][2])>.00021:
        raise ValueError('full finish not proven')

def nominal_bore(lines,seg,tool,modal_load=None):
    """Only qualify the NX centreline for virtual IPW. No controller register is assumed available."""
    if not seg or not seg.get('helical_bore') or '$$ centerline data' not in lines:
        raise ValueError('unbound compensation')
    seq=[x for x in lines if x.startswith('CUTCOM/')]
    if seq!=['CUTCOM/LEFT','CUTCOM/OFF']:
        n=tool['parameters'].get('TlNumberBuilder')
        loads=[x for x in lines if x.startswith('LOAD/')]
        if not (type(n)is int and n>0 and n==tool['parameters'].get('TlAdjRegBuilder')
                and seq==['CUTCOM/LEFT,%d'%n,'CUTCOM/OFF']
                and (loads or modal_load)==['LOAD/TOOL,%d,ADJUST,%d'%(n,n)]
                and (not loads or lines.index(loads[0])<lines.index(seq[0]))):
            raise ValueError('unsupported compensation sequence')
    start,end=lines.index(seq[0]),lines.index('CUTCOM/OFF')
    dia=tool['parameters']['TlDiameterBuilder']
    loaded,=[float(s.split(',')[1])for s in lines if s.startswith('TLDATA/MILL,')]
    if abs(dia-loaded)>.0001 or not (0<dia<seg['diameter']):raise ValueError('cutter diameter mismatch')
    center=seg['center']
    if list(seg['axis'])!=[0.,0.,1.]:raise ValueError('unsupported compensation axis')
    ms,=[numbers(s[5:]) for s in lines if s.startswith('MSYS/')]
    if len(ms)!=9 or ms[3:]!=[1,0,0,0,1,0] or not all(map(math.isfinite,ms)):
        raise ValueError('unsupported compensated frame')
    # CL points and arc centres are expressed in MSYS. The bore comes from
    # part coordinates. The axis check above intentionally excludes rotations.
    center=[v-o for v,o in zip(center,ms[:3])]
    r=(seg['diameter']-dia)/2
    def offset(p):return math.hypot(p[0]-center[0],p[1]-center[1])
    helices=0
    leads=[[],[]]
    for i,line in enumerate(lines):
        if line.startswith('GOTO/'):
            pt=numbers(line[5:])
            if offset(pt)>r+.0002 or pt[2]<center[2]-seg['depth']-.0002:raise ValueError('compensated point outside bore')
            if i<start or i>end:leads[int(i>end)].append(pt)
        if not line.startswith('CIRCLE/'):continue
        if not start<i<end:raise ValueError('compensation arc sequence')
        data,_,repeat=line[7:].partition(',TIMES,')
        c=numbers(data)
        if len(c)<7 or c[3:6]!=[0,0,-1] or c[6]<=0 or offset(c)+c[6]>r+.0002:raise ValueError('compensated arc outside bore')
        if repeat:
            if abs(c[6]-r)>.0001:spiral_finish(lines,start,end,center,r,seg['depth'])
            if int(repeat)<1 or offset(c)>.0001 or abs(c[2]-(center[2]-seg['depth']))>.0002:
                raise ValueError('helix target mismatch')
            helices+=1
    for line in leads:
        if len(line)<2 or any(math.dist(p[:2],line[0][:2])>.0001 for p in line):raise ValueError('nonaxial bore lead')
    if leads[0][-1][2]<center[2] or leads[1][-1][2]<center[2]:raise ValueError('short lead')
    if helices!=1:raise ValueError('helix count')
    return dict(nominal_centerline=True,controller_compensation_verified=False,virtual_wear_mm=0.)

def frame_centerline(lines,tool,src,bounds=None,modal_load=None,archived=False):
    """Accept nominal CAM points solely for a bound CSV operation and verified zero-stock 3D replay."""
    import WorkbenchCsvCycles as cycles
    if src['source'].get('csv_sha256') in cycles.PAIRS or cycles.drills.row(src['source']):return cycles.path(lines,tool,src,bounds)
    from WorkbenchCsvMilling import checked_origin
    _,_,z0=checked_origin(lines,src)
    full=src['full']
    outer=src['source']['process_type'] in ('101','103','602','603','106','108','105')
    if src['source']['process_type'] in ('603','106','108','105'):
        import WorkbenchCsvChamfer as chamfer
        from WorkbenchCsvFrame import require_guard
        require_guard(src)
        a=src['source']
        if (src.get('feature')!='EXTERIOR' or src['tool']!=chamfer.uid(a)):
            raise ValueError('edge source mismatch')
        if a['process_type']=='603':
            chamfer.confirm_feeds(src)
            if src['actual']['Chamfer Size']!=.2 or src['actual']['Chamfer Z-Offset']!=1.5:
                raise ValueError('edge size mismatch')
        elif a['process_type']=='105':
            import WorkbenchCsvNotch as notch
            notch.validate(src)
        elif a['process_type']=='108':
            import WorkbenchCsvAdaptive as adaptive
            adaptive.validate(src)
        else:
            import WorkbenchCsvWalls as walls
            walls.validate(src)
        if not bounds:raise ValueError('outer stock datum missing')
        minimum=min(z0+numbers(line[5:])[2] for line in lines if line.startswith('GOTO/'))
        if a['process_type']=='108':expected=bounds[2]
        elif a['process_type']=='105':expected=bounds[2]+src['writes']['cut_level_bottom_offset']
        else:expected=bounds[5]-src['actual']['Chamfer Z-Offset'] if a['process_type']=='603' else bounds[2]-src['actual']['bottom_offset']
        if abs(minimum-expected)>.00011:raise ValueError('actual outer level differs from selected parameters')
    elif outer:
        import WorkbenchCsvExterior as ext
        from WorkbenchCsvFrame import require_guard
        a=src['source']
        expected=ext.ROUTES.get(a.get('csv_sha256'))
        if (src.get('feature')!='EXTERIOR' or not expected or a.get('native_sha256')!=ext.NATIVE or
                a['line'] not in (26,27,28) or expected[a['line']-26]!=a['process_type'] or
                not src['tool'].startswith(ext.DEMO+':') or src['actual']!=ext.measured(src['prior'])):
            raise ValueError('exterior source or tool mismatch')
        require_guard(src)
    import WorkbenchCsvIpw as ipw
    mixed=(src['source'].get('csv_sha256')==ipw.HASH and src.get('feature')=='EXTERIOR'
           and src['source']['process_type'] in ('601','605'))
    if mixed:
        from WorkbenchCsvFrame import require_guard
        require_guard(src)
        ipw.validate(src)
        outer=True
    if src['source']['process_type']=='303':
        import WorkbenchCsvPocket as pocket
        if src['source']['csv_sha256']==pocket.slot.TABLE:
            pocket.slot.validate(src)
            zs=[z0+numbers(x[5:])[2]for x in lines if x.startswith('GOTO/')]
            if not zs or abs(min(zs)-bounds[2]+src['writes']['bottom_offset'])>.001:
                raise ValueError('原通腰槽底部偏置与刀路不符')
        else:pocket.validate(src)
    if (not src.get('retained') or not full['passed'] or not full['matched'] or
        not full['source_sha256'] or full['source_sha256']!=src['clsf_sha256'] or
        src['tool']!=tool['source_id'] or (not outer and src['source']['process_type'] not in ('301','303','503','13','29','605'))):
        raise ValueError('CSV centerline lacks source evidence')
    if not mixed and src.get('feature')=='EXTERIOR' and src['source']['process_type']=='605':
        import WorkbenchCsvSlope as slope
        from WorkbenchCsvFrame import require_guard
        require_guard(src)
        slope.validate(src)
    if src['source']['process_type']=='13':
        import WorkbenchCsvMilling as milling
        if milling.validate_path(lines,src,tool)!=src.get('levels_mm'):raise ValueError('hole levels changed')
    if lines.count('$$ centerline data')!=1:raise ValueError('CSV requires centerline data')
    m,=[numbers(x[5:])for x in lines if x.startswith('MSYS/')]
    if len(m)!=9:raise ValueError('unverified frame')
    data,=[numbers(x[12:])for x in lines if x.startswith('TLDATA/MILL,')]
    if len(data)!=5 or any(abs(t-u)>.0001 for t,u in zip(data,[tool['parameters'][k] for k in
                   ('TlDiameterBuilder','TlCor1RadBuilder','TlHeightBuilder')]+[0.,0.])):
        raise ValueError('unverified mill')
    import WorkbenchCsvBoreMill as bm
    import WorkbenchCsvMilling as csv_mill
    register=bm.register(lines,src,tool) if bm.row(src['source']) else csv_mill.finish_register(lines,src,tool,modal_load,archived)
    active=False
    count=pts=0
    for line in lines:
        if line.startswith('SPINDL/'):
            unit,speed,rotation=line[7:].split(',')
            if unit!='RPM' or rotation!='CLW' or not 0<float(speed)==src['actual']['spindle_rpm']:
                raise ValueError('unverified spindle')
        elif line.startswith('CUTCOM/'):
            if line=='CUTCOM/LEFT,%d,XYPLAN'%register and not active:
                active=True
                pts=0
            elif line=='CUTCOM/OFF' and active and pts>=1:
                active=False
                count+=1
            else:raise ValueError('unsupported XY compensation')
        elif line.startswith('GOTO/'):
            coords=numbers(line[5:])
            if len(coords)==6 and coords[3:]!=[0.,0.,1.]:raise ValueError('unverified axis')
            if active:pts+=1
        elif active and line in ('RAPID','END-OF-PATH'):raise ValueError('unclosed compensated path')
        elif line.startswith('CYCLE/'):raise ValueError('unexpected frame cycle')
    if active:raise ValueError('compensation not canceled')
    return dict(nominal_centerline=True,controller_compensation_verified=False,virtual_wear_mm=0.,sequences=count) if count else {}

def tilted_clearance(tip_min,radius,axis,tool,bounds,gap):
    # A point on any axial helix is within two radii of the lower
    # endpoint in projection. Use the entire plane even beyond the plate.
    p=tool['parameters']
    flute=p['TlFluteLnBuilder']
    diameter=max(p['TlDiameterBuilder'],p['TlShankDiaBuilder'])
    sections=tool['assembly']['holder']['sections']
    if not (sections and 0<axis[2]<1 and 0<flute and 0<diameter and radius>=0
            and math.isfinite(tip_min+radius+diameter+flute)):raise ValueError('invalid tilted cutter')
    top=bounds[2]-gap
    sin=math.hypot(*axis[:2])
    height=tip_min-top-2*radius*sin-.001
    cutting=height-.5*diameter*sin
    holder=math.inf
    for s in sections:
        dims=[s[k]for k in ('lower_diameter_mm','upper_diameter_mm','length_mm')]
        if not all(math.isfinite(a) and a>0 for a in dims):raise ValueError('invalid holder section')
        holder=min(holder,height+flute*axis[2]-.5*max(dims[:2])*sin)
        flute+=dims[2]
    return dict(plate_clearance_mm=min(cutting,holder),holder_clearance_lower_bound_mm=holder,
                backing=[0.,0.,1.],support_projection_mm=top,refixture=False,clear=min(cutting,holder)>.001)


def inspect_block(lines,tool,bounds,seg,gap,frame=None,modal_load=None,archived=False):
    if frame and 'cycle_origin' in frame:seg=frame.get('segment')
    comp=frame_centerline(lines,tool,frame,bounds,modal_load,archived) if frame else nominal_bore(lines,seg,tool,modal_load) if any(k.startswith('CUTCOM/')for k in lines) else {}
    position=None
    axis=None
    cycle=None
    feeds=[]
    legacy=False
    tap_matches=False
    low=tip_min=float('inf')
    arc_radius=0.
    count=0
    origin=None
    for line in lines:
        key,_,value=line.partition('/')
        if key=='MSYS':
            m=numbers(value)
            if len(m)!=9 or origin is not None:raise ValueError('unsupported MSYS')
            origin=m[:3]
            u,v=m[3:6],m[6:9]
            if abs(dot(u,u)-1.)>1.e-6 or abs(dot(v,v)-1.)>1.e-6 or abs(dot(u,v))>1.e-6:
                raise ValueError('non-orthogonal MSYS')
            w=[u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3] for i in range(3)]
            def world(x):return [dot(row,x) for row in (u,v,w)]
        elif key=='CIRCLE':
            value,_,repeat=value.partition(',TIMES,')
            if repeat and int(repeat)<1:raise ValueError('invalid repetition')
            c=numbers(value)
            if not axis or len(c)<7 or abs(abs(dot(world(c[3:6]),axis))-1.)>2.e-5:
                raise ValueError('non-axial arc requires full sweep')
            if not math.isfinite(c[6]) or c[6]<=0:raise ValueError('invalid arc radius')
            arc_radius=max(arc_radius,c[6])
        elif key=='SPINDL' and frame:
            continue
        elif key=='CUTCOM' and comp:
            continue
        elif key=='CYCLE':
            if value=='OFF':cycle=None
            else:
                fields=value.split(',')
                if cycle is not None:raise ValueError('nested cycle')
                if fields[:2]==['DRILL','CSINK']:
                    if not seg or seg.get('ptp')!='COUNTERSINKING':raise ValueError('unbound countersink')
                    dia=float(fields[fields.index('CSKDIA')+1]);angle=float(fields[fields.index('TLANGL')+1])
                    if not (0.<angle<180. and abs(angle-seg['angle'])<.001 and abs(dia-seg['countersink_diameter'])<.001):
                        raise ValueError('countersink target mismatch')
                    cycle=-dia/2/math.tan(math.radians(angle/2))
                    legacy=True
                    continue
                if fields[0]=='TAP':
                    if not seg or 'thread_pitch'not in seg:raise ValueError('unbound tap')
                    pitch=float(fields[fields.index('MMPR')+1])
                    tap_matches=abs(pitch-seg['thread_pitch'])<.00001
                elif fields[:2]!=['DRILL','DEEP']:
                    if not seg or not seg.get('ptp') or fields[0] not in ('DRILL','BORE'):
                        raise ValueError('unsupported cycle')
                    if fields[:2] not in (['BORE','CLEAR'],['DRILL','CLEAR'],['DRILL','DWELL']):
                        raise ValueError('unknown point-to-point cycle')
                    if (fields[0]=='BORE')!=(seg['ptp'] in ('BORING','REAMING')):
                        raise ValueError('unexpected cycle for original stage')
                    legacy=True
                if fields[:2]==['DRILL','DEEP'] and frame and seg and seg.get('ptp')=='DRILLING':
                    import WorkbenchCsvBoreMill as bm
                    a=frame['source']
                    if bm.row(a) and a['line']==509:
                        if bm.pilot(frame['cycle_origin'],a)!=seg:raise ValueError('盲孔循环起点或深度改变')
                        legacy=True
                cycle=float(fields[fields.index('FEDTO')+1])
                if not math.isfinite(cycle) or cycle>=0:raise ValueError('invalid drill endpoint')
        elif key=='GOTO':
            p=numbers(value)
            if len(p) not in (3,6) or origin is None:raise ValueError('GOTO missing frame')
            if len(p)==6:
                nxt=world(p[3:])
                if abs(dot(nxt,nxt)-1.)>.00001 or (axis and dot(nxt,axis)<.999999):raise ValueError('rotating axis')
                axis=nxt
            if not axis:raise ValueError('unknown tool axis')
            position=[v+o for v,o in zip(world(p[:3]),origin)]
            if cycle is not None:feeds.append((position,cycle))
            low=min(low,dot(position,axis)+(cycle or 0.))
            tip_min=min(tip_min,position[2])
            count+=1
        elif key not in ('PAINT','LOAD','FEDRAT','TLDATA','$$ centerline data','END-OF-PATH','RAPID',''):
            raise ValueError('unsupported command '+key)
    if not count or cycle is not None:raise ValueError('incomplete CLSF')
    # Each isolated orientation is independently re-fixtured on the opposite side.
    datum=sum(k*bounds[i+(3 if k<0 else 0)] for i,k in enumerate(axis))-gap
    gap_min=low-datum
    asm=tool['assembly']
    if not (asm['native_verified'] and asm['holder']['sections'] and asm['builder_readback_matches']):
        raise ValueError('unverified assembly')
    # Lower bound on holder clearance. Concentric sections do not project below
    # their attachment along this fixed tool axis, even during circular moves.
    flute=tool['parameters']['TlFluteLnBuilder']
    ev=dict(axis=axis,points=count,plate_clearance_mm=gap_min,holder_clearance_lower_bound_mm=gap_min+flute,
            support_projection_mm=datum,refixture=axis[2]<.999999,clear=gap_min>.001)
    if seg and seg.get('backing') and seg.get('helical_bore'):
        if (not seg.get('projected_rim') or tuple(seg['backing'])!=(0,0,1) or
                abs(gap-6.)>1.e-6 or feeds):raise ValueError('invalid oblique mill support')
        ev.update(tilted_clearance(tip_min,arc_radius,axis,tool,bounds,gap))
    elif seg and seg.get('backing'):
        import WorkbenchAccess as access
        support=tuple(seg['backing'])
        if not seg.get('explicit_nx_drill') or abs(gap-6.)>1.e-6:
            raise ValueError('unexpected support on motion')
        distance=access.margin(seg['axis'],seg['center'],seg['depth'],tool['parameters']['TlDiameterBuilder'],
            flute,asm['holder']['sections'],bounds,support)
        ev.update(plate_clearance_mm=distance,holder_clearance_lower_bound_mm=distance,backing=list(support),
                  support_projection_mm=bounds[2 if support==access.Z else 5]*support[2]-gap,
                  refixture=support!=access.Z,clear=distance>.001)
    ev.update(comp)
    if seg:
        depth=dot(seg['center'],axis)-low
        expected=seg['depth']
        ev.update(reach_mm=depth,target_mm=expected,axis_match=dot(seg['axis'],axis)>.999999,
                  reached=depth>=expected-.01,within_flute=depth<=flute+.01,
                  overtravel_mm=max(0.,depth-expected))
        if seg.get('explicit_nx_drill'):
            import WorkbenchNativeDrill as native
            verified=native.linear_check('\n'.join(lines),seg)
            ev['single_moves']=verified
            ev['ptp_match']=bool(verified['return_verified'] and not feeds and ev['axis_match'] and
                                 ev['within_flute'] and abs(depth-expected)<.001)
            if not ev['ptp_match']:ev['clear']=False
        elif seg.get('ptp'):
            ev['ptp_match']=bool(legacy and len(feeds)==1 and ev['axis_match'] and ev['within_flute']
                and all(abs(c-v)<.001 for c,v in zip(seg['center'],feeds[0][0]))
                and abs(feeds[0][1]+expected)<.001 and abs(depth-expected)<.001)
            if not ev['ptp_match']:ev['clear']=False
        if 'thread_pitch'in seg:
            ev['tap_matches']=tap_matches and ev['axis_match'] and ev['within_flute'] and abs(depth-expected)<.001 and all(
                abs(seg['center'][i]-position[i])<.001 for i in (0,1))
            if not ev['tap_matches']:ev['clear']=False
    return ev

def repeated_rest_path(lines):
    """Detect a complete second copy, including entry and exit, in a fixed-axis IPW pass."""
    motion=[','.join(s.split(',')[:3]) if s.startswith('GOTO/') else s
            for s in lines if s.startswith(('GOTO/','CIRCLE/'))]
    n=len(motion)
    return n>=24 and n%2==0 and motion[:n//2]==motion[n//2:]


def inspect(path,state,bounds):
    import hashlib
    raw=Path(path).read_bytes()
    blocks=raw.decode('gb18030').split('TOOL PATH/')[1:]
    # During generation there is no completed motion proof. Archived records
    # can only describe the exact saved CLSF, never a changed/new operation.
    proof=state.get('original') or {}
    archive={}
    if (state.get('final_verification')=='original' and state.get('production_release') is False
        and proof.get('clsf_sha256')==hashlib.sha256(raw).hexdigest()
        and proof.get('motion',{}).get('unresolved')==[]):
        archive=proof['motion']['operations']
    library={}
    for t in state['tools']:
        key=t['name'].upper()
        if key in library:raise ValueError('ambiguous CLSF tool name '+key)
        library[key]=t
    segments={'P4_%03d_H%02d'%(i+1,j+1):s for i,row in enumerate(state['rows'])for j,s in enumerate(row.get('segments',[]))}
    segments.update({'P4_EXTRA_%03d'%(i+1):row['segments'][0]for i,row in enumerate(state.get('stock_targets',[]))if row.get('segments')})
    segments.update({q['name']:q['segment']for q in state.get('thread_trials',[])if q.get('segment')})
    segments.update({e['name']:dict(e['segment'],ptp=a['stage']['subtype'])
                     for row in state['rows'] for a in row.get('native',[]) for e in a.get('attempts',[])
                     if e.get('retained') and e.get('segment') and
                     (a.get('targets') or e['segment'].get('explicit_nx_drill'))})
    segments.update({e['name']:dict(e['segment'],helical_bore=True)
                     for row in state['rows'] for a in row.get('native',[]) for e in a.get('attempts',[])
                     if e.get('retained') and e.get('segment') and a['stage']['subtype']=='HOLE_MILLING'})
    segments.update({e['name']:e['segment']for e in state.get('repair',[]) if e.get('segment')and not e.get('error')})
    threads={e['name']:e for row in state['rows'] for a in row.get('native',[]) for e in a.get('attempts',[])
             if e.get('retained') and a['stage']['subtype']=='THREAD_MILLING'}
    csv={e['name']:e for e in state.get('csv_frame',{}).get('steps',[]) if e.get('retained')}
    import WorkbenchCsvBoreMill as bm
    bm.order(blocks,csv)
    checks={}
    previous=None
    saved_load=[]
    modal_load=[]
    for block in blocks:
        head,*lines=block.splitlines()
        name,_,tool=head.partition(',TOOL,')
        # NX omits LOAD in consecutive operations with the same tool. Carry the
        # actual command only within an uninterrupted series on the same feature.
        pair=(tool.upper(),csv[name]['feature']) if name in csv and csv[name].get('feature') else None
        # A series of interpolated holes on the same NX cutter can share one
        # LOAD. Require identical tool data and coordinate system, and discard
        # the register on a broken sequence, failed check or intervening path.
        if name not in csv and segments.get(name,{}).get('helical_bore'):
            header=tuple(x for x in lines if x.startswith(('MSYS/','TLDATA/')))
            if len(header)==2:pair=(tool.upper(),('bore',header))
        loads=[x for x in lines if x.startswith('LOAD/')]
        if loads or not pair or not previous or pair[0]!=previous[0]:saved_load=loads
        if loads or pair!=previous or not pair:modal_load=loads
        previous=pair
        if name in checks:raise ValueError('repeated operation '+name)
        try:
            if name in csv and 'inherited' in csv[name]:
                import WorkbenchCsvBores as bores
                bores.verify_preceding(csv[name],csv,list(checks)+[name])
            old=archive.get(name,{})
            archived=(old.get('clear') is True and old.get('nominal_centerline') is True and
                      old.get('controller_compensation_verified') is False and old.get('virtual_wear_mm')==0. and
                      old.get('sequences',0)>0 and old.get('sequences')==lines.count('CUTCOM/OFF'))
            # Historical D0 centreline only. Reconstruct T/H across adjacent hole blocks
            # exclusively on a byte-identical saved program with a prior motion proof.
            archived_hole=(archived and name in csv and csv[name]['source'].get('process_type')=='13'
                           and 'CUTCOM/LEFT,0,XYPLAN'in lines)
            load=saved_load if archived_hole else modal_load
            if (state.get('multiside',{}).get('strategy')=='opposed'
                    and name in ('SRC_FRONT','FINISH_FRONT','REST_LANDS','REST_MARK','REST_SHARP','SRC_BACK','FINISH_BACK')
                    and repeated_rest_path(lines)):
                raise ValueError('整段刀路重复输出，需重新计算 '+name)
            checks[name]=inspect_block(lines,library[tool.upper()],bounds,segments.get(name),state['fixture']['gap_mm'],csv.get(name),load,archived)
            if name=='REST_BEVEL' and state.get('multiside',{}).get('bulk'):
                checks[name]['level_links']=bevel_links(lines)
            if pair and name not in csv and (not checks[name]['clear']
                    or not checks[name].get('nominal_centerline') or not checks[name].get('within_flute',True)
                    or not checks[name].get('axis_match',True) or not checks[name].get('reached',True)):
                modal_load=[];saved_load=[]
            if name in threads:
                import WorkbenchP4Thread as tm
                e=threads[name]
                checks[name]['helix']=tm.verify(lines,e['thread_path'],e['actual_thread'],library[tool.upper()])
        except Exception as exc:
            checks[name]=dict(error=str(exc),clear=False)
            modal_load=[];saved_load=[]
    return dict(operations=checks,unresolved=[k for k,a in checks.items()if not a['clear'] or not a.get('axis_match',True)
                    or not a.get('reached',True) or not a.get('within_flute',True)],
                scope='Virtual backing plane per fixed axis, stock AABB, between operations disconnected. No machine model.')
