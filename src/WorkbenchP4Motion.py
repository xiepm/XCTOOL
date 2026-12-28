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

def bevel_links(lines, *, ramp_deg=None, ramp_max=None):
    """Check NX Z-level interpolation in local XYZ (linear CLSF colour 36).

    This checks the programmed chord, not actual contact or a cutter rating.
    An arc's chord is no longer than its projection and bounds slope above.
    """
    # Legacy opposed-bevel trial retained its own 1° chord ceiling. A
    # recorded transition setting or cutter limit can only tighten it.
    ceiling=1.
    if ramp_max is not None:
        if type(ramp_max) not in (float,int) or not 0.<ramp_max<=90.:
            raise ValueError('倒角刀具允许坡角无效')
        ceiling=min(ceiling,ramp_max)
    if ramp_deg is not None and (type(ramp_deg) not in (float,int) or not 0.<ramp_deg<90.
                                 or ramp_max is not None and ramp_deg>ramp_max):
        raise ValueError('倒角层间坡角无效或超过刀具上限')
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
            dz=last[2]-point[2]
            run=math.dist(last[:2],point[:2])
            slope=math.degrees(math.atan2(dz,run))
            if (slope>ceiling or ramp_deg is not None
                    and dz>(run+math.sqrt(2)*.0001)*math.tan(math.radians(ramp_deg))+.00010001):
                raise ValueError('倒角层间下降过陡 %.3f°'%slope)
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
    if not math.isfinite(loaded) or abs(dia-loaded)>.0001 or not (0<dia<seg['diameter']):raise ValueError('cutter diameter mismatch')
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
    last=arc=None
    rapid=False
    for i,line in enumerate(lines):
        if line=='RAPID':
            if rapid or arc:raise ValueError('ambiguous bore rapid')
            rapid=True
        if line.startswith('GOTO/'):
            pt=numbers(line[5:])
            if len(pt) not in (3,6) or len(pt)==6 and pt[3:]!=[0.,0.,1.]:
                raise ValueError('invalid compensated tool axis')
            if offset(pt)>r+.0002 or pt[2]<center[2]-seg['depth']-.0002:raise ValueError('compensated point outside bore')
            if i<start or i>end:leads[int(i>end)].append(pt)
            if arc:
                c,descending=arc
                if (i>=end or abs(c[2]-pt[2])>.00021
                        or any(abs(math.dist(q[:2],c[:2])-c[6])>.00021 for q in (last,pt))):
                    raise ValueError('compensated arc endpoints')
                if descending:
                    if last[2]<center[2]-.00021 or last[2]<=pt[2]:
                        raise ValueError('helix must start at or above the bore rim')
                elif last[2]!=pt[2]:
                    raise ValueError('extra axial change on a bore arc')
            elif last:
                if pt[2]<last[2] and (pt[2]<center[2] or i>=start):
                    raise ValueError('unverified plunge or linear descent in compensated bore')
                if rapid and min(last[2],pt[2])<=center[2] and last[:2]!=pt[:2]:
                    raise ValueError('lateral bore rapid below rim')
            last,arc,rapid=pt,None,False
        if not line.startswith('CIRCLE/'):continue
        if not start<i<end or arc or rapid or not last:raise ValueError('compensation arc sequence')
        data,sep,repeat=line[7:].partition(',TIMES,')
        if sep and not repeat.isdecimal():raise ValueError('helix repetition missing')
        c=numbers(data)
        if len(c) not in (7,11) or c[3:6]!=[0,0,-1] or c[6]<=0 or offset(c)+c[6]>r+.0002:raise ValueError('compensated arc outside bore')
        arc=c,bool(repeat)
        if repeat:
            if abs(c[6]-r)>.0001:spiral_finish(lines,start,end,center,r,seg['depth'])
            if int(repeat)<1 or offset(c)>.0001 or abs(c[2]-(center[2]-seg['depth']))>.0002:
                raise ValueError('helix target mismatch')
            helices+=1
    for line in leads:
        if len(line)<2 or any(math.dist(p[:2],line[0][:2])>.0001 for p in line):raise ValueError('nonaxial bore lead')
    if leads[0][-1][2]<center[2] or leads[1][-1][2]<center[2]:raise ValueError('short lead')
    if helices!=1 or rapid or arc:raise ValueError('helix count or incomplete motion')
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
    # Only an invariant, exactly axial path gives a bound from its GOTO
    # endpoints. Neither the virtual backing plane nor a drilling cycle
    # supplies a milling depth. Older receipts lack this optional evidence.
    # CSV template rows use the original, exact motion contract. They have
    # separate depth origins and are not part of the indexed block measurement.
    axial_endpoints=frame is None and not seg and not comp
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
            normal=world(c[3:6])
            if normal!=axis and normal!=[-v for v in axis]:axial_endpoints=False
            if not math.isfinite(c[6]) or c[6]<=0:raise ValueError('invalid arc radius')
            arc_radius=max(arc_radius,c[6])
        elif key=='SPINDL' and frame:
            continue
        elif key=='CUTCOM' and comp:
            continue
        elif key=='CYCLE':
            axial_endpoints=False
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
                if axis and axis!=nxt:axial_endpoints=False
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
    if axial_endpoints and sorted(map(abs,axis))==[0.,0.,1.] and math.isfinite(low):
        ev['clsf_tip_min_mm']=low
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

def _geometry(lines):
    """Canonical fixed-axis path. Never discard a changed axis, level or arc."""
    # Normalise signed zero as well as decimal spelling for the cross-op digest.
    def coords(values):
        return [x or 0. for x in numbers(values)]
    axis=None
    for line in lines:
        if line.startswith('GOTO/'):
            point=coords(line[5:])
            if len(point)==6:
                axis=tuple(point[3:])
            elif len(point)!=3:
                raise ValueError('补加工刀位不完整')
            yield ('GOTO',*point[:3],axis)
        elif line.startswith('CIRCLE/'):
            values,sep,repeat=line[7:].partition(',TIMES,')
            if sep and (not repeat.isdecimal() or int(repeat)<1):
                raise ValueError('补加工圆弧圈数无效')
            yield ('CIRCLE',*coords(values),int(repeat) if sep else 1)


def repeated_rest_path(lines):
    """Find complete repeated copies, including approach and retract, in linear time."""
    path=list(_geometry(lines))
    n=len(path)
    if n<6:
        return False
    borders=[0]*n
    for i in range(1,n):
        j=borders[i-1]
        while j and path[i]!=path[j]:
            j=borders[j-1]
        if path[i]==path[j]:
            borders[i]=j+1
    period=n-borders[-1]
    if period==n or n%period:
        return False
    # Preserve the original long double-copy guard. Short repeated level
    # contours alone can be deliberate finish or spring passes.
    if n>=24 and (n//period)%2==0:
        return True
    heights=[v[3] for v in path[:period] if v[0]=='GOTO']
    return len(heights)>=3 and min(heights)<min(heights[0],heights[-1])


def seat_motion(lines,route,*,ramp_deg=None,ramp_max=None):
    """Bounded NX 2412 flat-end seat proof. MSYS may translate but not rotate.
    The caller must also bind the actual preceding SingleMoves drill and cutter.
    """
    eps=.00021  # Four-place CLSF coordinates, not a stock allowance.
    plan=route['seat_plan']
    style=plan['pattern']
    spiral=style=='Spiral'
    # The historical indexed seat fixture had a single declared trial value.
    # New generated helices supply the retained builder's actual driver.
    if not spiral:
        if ramp_deg is None:
            ramp_deg=1.
        if (type(ramp_deg) not in (float,int) or not 0.<ramp_deg<90.
                or ramp_max is not None and (type(ramp_max) not in (float,int) or not ramp_deg<=ramp_max<=90.)):
            raise ValueError('台肩螺旋设置或刀具坡角上限无效')
    pilot,seat=route['pilot'],route['shoulder']
    d=plan['tool_diameter_mm']
    gap=(pilot['diameter']-d)/2
    r=(seat['diameter']-d)/2
    limit=plan['layer_limit_mm']
    if not (style in ('Helical','HelicalAndSpiral','Spiral') and
            all(math.isfinite(v) for v in (d,limit,seat['depth'],seat['diameter'],
                                            pilot['depth'],pilot['diameter'],route['tip_mm'])) and
            list(pilot['axis'])==list(seat['axis'])==[0,0,1] and
            len(seat['center'])==3 and math.dist(pilot['center'],seat['center'])<1.e-6 and
            0<d<seat['diameter'] and 0<pilot['diameter']<seat['diameter'] and
            0<route['tip_mm']<pilot['depth'] and
            0<seat['depth']+eps<pilot['depth']-route['tip_mm'] and
            abs(plan['radial_gap_mm']-gap)<1.e-6 and
            (not spiral or (gap>eps and 0<limit<=d/2+1.e-6))):
        raise ValueError('台肩与前置钻孔几何不符')
    # One closed orbit sweeps [max(0,r-d/2), r+d/2]. Wider seats require
    # an expanding path and the separately verified IPW, not a guessed overlap.
    covered=r-d/2<=pilot['diameter']/2+1.e-6
    if not covered and style!='HelicalAndSpiral':
        raise ValueError('台肩底圈无法覆盖预钻孔外的环带')
    ms,=[numbers(l[5:]) for l in lines if l.startswith('MSYS/')]
    mill,=[l for l in lines if l.startswith('TLDATA/')]
    if (ms[3:]!=[1.,0.,0.,0.,1.,0.] or not mill.startswith('TLDATA/MILL,') or
            '$$ centerline data' not in lines):
        raise ValueError('台肩仅支持 +Z 刀心轨迹')
    dims=numbers(mill.split(',',1)[1])
    if len(dims)!=5 or abs(dims[0]-d)>.0001 or dims[1]!=0. or dims[2]<=seat['depth']:
        raise ValueError('台肩平底刀规格不符')
    x,y,top=[a-b for a,b in zip(seat['center'],ms)]
    if top>eps:raise ValueError('台肩入口高于预期毛坯平面')
    floor=top-seat['depth']
    def dist(p):return math.hypot(p[0]-x,p[1]-y)
    last=arc=None
    moves=[]
    rapid=False
    for line in lines:
        if line=='RAPID':
            rapid=True
        elif line.startswith('CIRCLE/'):
            if last is None or arc or rapid:raise ValueError('台肩圆弧起点异常')
            body,_,repeat=line[7:].partition(',TIMES,')
            c=numbers(body)
            if (len(c)!=11 or c[3:6]!=[0.,0.,-1.] or c[6]<=eps or
                    dist(c)+c[6]>r+eps or abs(c[9]-d)>.0001 or c[10]!=0.):
                raise ValueError('台肩圆弧超界或法向异常')
            arc=(c,int(repeat) if repeat else None)
        elif line.startswith('GOTO/'):
            q=numbers(line[5:])
            if (len(q) not in (3,6) or (len(q)==6 or last is None) and q[3:]!=[0.,0.,1.]
                    or dist(q)>r+eps or q[2]<floor-eps):
                raise ValueError('台肩刀位越界')
            if last is not None:
                moves.append((last,q,arc))
            last=q
            rapid=False
            arc=None
        elif not line.startswith(('MSYS/','TLDATA/','LOAD/','FEDRAT/','PAINT/','$$ centerline data',
                                  'TOOL PATH/','END-OF-PATH')) and line.strip():
            raise ValueError('台肩含不支持的刀位指令')
    if (rapid or arc or not moves or moves[-1][2] or dist(last)>eps or dist(moves[0][0])>eps or
            min(last[2],moves[0][0][2])<=max(top,0.) or abs(last[2]-moves[0][0][2])>eps):
        raise ValueError('台肩进退刀不完整')
    levels=[]
    pitches=[]
    angles=[]
    orbit=[]
    complete=0
    expanding=False
    for i,(p,q,arc) in enumerate(moves[:-1]):
        dz=p[2]-q[2]
        if not arc:
            if dist(p)>eps or dist(q)>eps or dz<=0:
                raise ValueError('台肩直线进刀偏离预钻孔')
            if not spiral:
                if i or abs(q[2])>eps:raise ValueError('台肩切入平面不符')
                continue
            # The first plunge includes travel above the stock plane at CL Z0.
            step=(max(0.,top) if not levels else levels[-1])-q[2]
            if not (0<step<=limit+eps and max(dist(p),dist(q))+eps<gap):
                raise ValueError('台肩层深超限或直降刀盘超出底孔')
        else:
            c,n=arc
            if (abs(c[2]-q[2])>eps or
                    any(abs(math.dist(t[:2],c[:2])-c[6])>eps for t in (p,q))):
                raise ValueError('台肩圆弧与端点不符')
            if n is None:
                if abs(dz)>1.e-7:raise ValueError('台肩含未验证的斜降弧')
                if not levels:continue
                if dist(c)>eps or abs(c[6]-r)>eps:
                    if 0<len(orbit)<4:raise ValueError('台肩底圈不连续')
                    if not orbit:expanding=True
                    continue
                # In NX CLSF the -Z normal on these XY arcs denotes CCW.
                if (abs(math.dist(p[:2],q[:2])-math.sqrt(2)*r)>.0003 or
                        (p[0]-x)*(q[1]-y)<=(p[1]-y)*(q[0]-x) or
                        (orbit and math.dist(p[:3],orbit[-1][1][:3])>eps)):
                    raise ValueError('台肩底圈方向或弧段错误')
                orbit.append((p,q))
                if len(orbit)==4 and math.dist(orbit[0][0][:3],q[:3])<=eps:complete+=1
                if len(orbit)>4:raise ValueError('台肩底圈重复')
                continue
            if (spiral or n<1 or dz<=0 or dist(c)>eps or
                    (style=='Helical' and abs(c[6]-r)>eps) or
                    (style=='HelicalAndSpiral' and c[6]>=r-eps)):
                raise ValueError('台肩螺旋轨道不符')
            # TIMES includes the terminal fractional revolution. Identical
            # endpoints represent a complete final revolution.
            a=math.atan2(p[1]-c[1],p[0]-c[0])
            b=math.atan2(q[1]-c[1],q[0]-c[0])
            turns=n-1+((b-a)%(2*math.pi)/(2*math.pi) if p[:2]!=q[:2] else 1.)
            if turns<=0:raise ValueError('台肩螺旋圈数异常')
            pitch=dz/turns
            angle=math.degrees(math.atan2(pitch,2*math.pi*c[6]))
            if abs(angle-ramp_deg)>.001 or (ramp_max is not None and angle>ramp_max):
                raise ValueError('台肩实际螺旋坡角不符')
            pitches.append(pitch)
            angles.append(angle)
        if complete!=len(levels) or (levels and style=='HelicalAndSpiral' and not expanding):
            raise ValueError('台肩上一层未闭合或缺少外展')
        levels.append(q[2])
        orbit=[]
        expanding=False
    if (not levels or complete!=len(levels) or abs(levels[-1]-floor)>eps or
            dist(moves[-1][0])>eps or (style=='HelicalAndSpiral' and not expanding)):
        raise ValueError('台肩层数、底面或终圈异常')
    return dict(pattern=style,layers=len(levels),closed_orbits=complete,radial_gap_mm=gap,
                annulus_by_orbit=covered,requires_ipw=True,depth_mm=top-levels[-1],
                pitch_mm=pitches,angles_deg=angles)


def _check_seat_pair(route,checks,segments,drills,mill):
    name=route['drill_op']
    proof=checks[name]
    bit,header=drills[name]
    pilot=route['pilot']
    d=pilot['diameter']
    if not header.startswith('TLDATA/DRILL,MILL,'):raise ValueError('台肩底孔无钻头')
    actual=numbers(header.split(',',2)[2])
    if not (proof.get('ptp_match') and proof['clear'] and
            proof['reach_mm']-route['tip_mm']>route['shoulder']['depth']+.00021 and
            len(actual)==5 and abs(actual[0]-d)<.0001 and 0<actual[3]<180 and
            abs(d/2/math.tan(math.radians(actual[3]/2))-route['tip_mm'])<.00021 and
            bit['source_id']==route['tool'] and mill['source_id']==route['mill'] and
            abs(bit['parameters']['TlDiameterBuilder']-d)<.0001 and
            abs(mill['parameters']['TlDiameterBuilder']-route['seat_plan']['tool_diameter_mm'])<.0001 and
            all(segments[op][k]==seg[k] for op,seg in ((name,pilot),(route['shoulder_op'],route['shoulder']))
                for k in ('axis','center','diameter','depth','face_tag'))):
        raise ValueError('台肩前置钻孔、刀具或几何回读异常')


def inspect(path,state,bounds,*,input_ipw=True,ncm_readback=None,project_shoulders=False):
    import hashlib
    raw=Path(path).read_bytes()
    clsf_sha256=hashlib.sha256(raw).hexdigest()
    blocks=raw.decode('gb18030').split('TOOL PATH/')[1:]
    # During generation there is no completed motion proof. Archived records
    # can only describe the exact saved CLSF, never a changed/new operation.
    proof=state.get('original') or {}
    archive={}
    if (state.get('final_verification')=='original' and state.get('production_release') is False
        and proof.get('clsf_sha256')==clsf_sha256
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
    aux=[v for v in state.get('auxiliary',[]) if v.get('retained') is True and v['name'] not in csv]
    aux_names={v['name'] for v in aux}
    cavity={v['name'] for v in aux if v.get('native_builder')=='CavityMillingBuilder'}
    scoped=bool(state.get('multiside') or state.get('profile'))
    records={}
    binding_error=None
    if scoped and (aux or state.get('prepath_sha256')):
        import WorkbenchEntryAudit as entry
        try:
            names=[b.partition(',TOOL,')[0] for b in blocks]
            records,ncm_stamps=entry.bound_records(Path(path),state,names,clsf_sha256)
            # During generation the native stamp follows the IPW. At that
            # point prepath.json is the already committed builder readback.
            cavity.update(n for n in aux_names if records[n]['builder']=='CavityMillingBuilder')
        except (OSError,KeyError,ValueError,TypeError,IndexError,ArithmeticError) as exc:
            binding_error='进退刀算前依据待核 '+str(exc)
    checks={}
    drills={}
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
            if binding_error and name in aux_names:
                raise ValueError(binding_error)
            opposed=(state.get('multiside',{}).get('strategy')=='opposed'
                     and name in ('SRC_FRONT','FINISH_FRONT','REST_LANDS','REST_MARK','REST_SHARP','SRC_BACK','FINISH_BACK'))
            if (name in cavity or opposed) and repeated_rest_path(lines):
                raise ValueError('整段刀路重复输出，需重新计算 '+name)
            checks[name]=inspect_block(lines,library[tool.upper()],bounds,segments.get(name),state['fixture']['gap_mm'],csv.get(name),load,archived)
            seats=[r for r in state.get('multiside',{}).get('port_routes',{}).values()
                   if r.get('shoulder_op') and 'seat_plan' in r]
            if (any(r.get('drill_op')==name for r in seats) and checks[name].get('ptp_match')
                    and segments[name].get('explicit_nx_drill')):
                header,=[l for l in lines if l.startswith('TLDATA/')]
                drills[name]=(library[tool.upper()],header)
            routes=[r for r in seats if r['shoulder_op']==name]
            if routes:
                route,=routes
                _check_seat_pair(route,checks,segments,drills,library[tool.upper()])
                angle=None
                if route['seat_plan']['pattern']!='Spiral':
                    retained,=[v for row in state['rows'] for step in row['native'] for v in step['attempts']
                               if v.get('retained') and v.get('name')==name]
                    angle=retained.get('ramp_degrees')
                    rec=records.get(name,{})
                    if (binding_error or angle is None or rec.get('ramp_deg')!=angle
                            or rec.get('tool_id')!=route['mill'] or rec.get('tool')!=tool):
                        raise ValueError('台肩缺对应原生螺旋坡角或算前刀具回读')
                checks[name]['seat_motion']=seat_motion(lines,route,ramp_deg=angle,
                    ramp_max=records.get(name,{}).get('ramp_max'))
            if name=='REST_BEVEL' and state.get('multiside',{}).get('bulk'):
                rec=records.get(name,{})
                if (binding_error or rec.get('ramp_deg') is None or rec.get('tool')!=tool
                        or rec.get('builder')!='ZLevelMillingBuilder'
                        or rec.get('tool_id')!=library[tool.upper()]['source_id']):
                    raise ValueError('倒角层间缺对应工序坡角或刀具回读')
                checks[name]['level_links']=bevel_links(lines,ramp_deg=rec['ramp_deg'],ramp_max=rec.get('ramp_max'))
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
    scope='Virtual backing plane per fixed axis, stock AABB, between operations disconnected. No machine model.'
    if scoped and cavity and not binding_error:
        scope+=entry.inspect(Path(path).parent,state,bounds,blocks,checks,cavity,clsf_sha256,records,
                             input_ipw=input_ipw,ncm_stamps=ncm_stamps,ncm_readback=ncm_readback,
                             project_shoulders=project_shoulders)
    return dict(operations=checks,unresolved=[k for k,a in checks.items()if not a['clear'] or not a.get('axis_match',True)
                    or not a.get('reached',True) or not a.get('within_flute',True)],
                scope=scope)
