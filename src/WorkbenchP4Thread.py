"""Read back the nominal helix. Symbolic CAD threads have no measurable tooth surface."""
import math

EPS=.0002  # CLSF rounds positions to 0.0001 mm

def values(items):
    result=list(map(float,items))
    if not all(map(math.isfinite,result)):raise ValueError('non-finite thread data')
    return result

def verify(lines,zone,actual,tool):
    intent=zone['intent'];outer=zone['external']
    cx,cy,top=zone['center']
    h=intent['thread_depth_mm'];bottom=top-h
    pitch=intent['pitch_mm']
    minimum,maximum=intent['minor_mm'],intent['major_mm']
    if (zone['axis']!=[0.,0.,1.] or intent['hand']!='right' or intent['angle_deg']!=60 or
        not (0<minimum<maximum and 0<pitch<h) or not actual['right'] or actual['hand']!=actual['right'] or
        not abs(actual['pitch']-pitch)<1.e-5):raise ValueError('thread axis, geometry or hand')
    if outer:
        lo,hi=minimum/2,zone['boss_diameter_mm']/2
        if not lo<hi<=maximum/2 or intent['pilot_mm']!=0:raise ValueError('external thread dimensions')
    else:
        lo,hi=intent['pilot_mm']/2,maximum/2
        if not minimum/2<=lo<hi:raise ValueError('pilot annulus')
    params=tool['parameters']
    dia=params['TlDiameterBuilder']
    if not abs(params['TlPitchBuilder']-pitch)<1.e-5 or not 0<dia or params['TlFluteLnBuilder']<h:
        raise ValueError('thread tool')
    if not outer and dia>=lo*2:raise ValueError('tool too large for pilot')
    start=arc=None
    data=msys=0
    direction=1 if outer else -1
    passes=[]
    rapid=False
    for line in lines:
        cmd,_,rest=line.partition('/')
        parts=rest.split(',')
        if cmd=='MSYS':
            msys+=1
            if values(parts)!=[0.,0.,0.,1.,0.,0.,0.,1.,0.]:raise ValueError('unexpected thread MCS')
        elif cmd=='TLDATA':
            data+=1
            if parts[0]!='TCUTTER' or not abs(values(parts[1:])[0]-dia)<=EPS:raise ValueError('thread mill diameter')
        elif cmd=='CIRCLE':
            if arc or not start:raise ValueError('unpaired thread circle')
            arc=parts
        elif cmd=='RAPID':rapid=True
        elif cmd=='FEDRAT':rapid=False
        elif cmd=='GOTO':
            point=values(parts)
            if len(point) not in (3,6) or (len(point)==6 and point[3:]!=[0.,0.,1.]):raise ValueError('thread tool axis')
            if point[2]<bottom-EPS:raise ValueError('cut below thread')
            if arc is not None:
                if rapid:raise ValueError('rapid circular motion')
                if 'TIMES' in arc:
                    if len(arc)!=13 or arc[11]!='TIMES':raise ValueError('unsupported winding')
                    x,y,z,i,j,k,r,_,_,diameter,_=values(arc[:11])
                    if (math.dist([x,y],[cx,cy])>EPS or [i,j,k]!=[0.,0.,direction] or r<=0 or
                        abs(diameter-dia)>EPS or abs(z-point[2])>EPS or
                        any(abs(math.hypot(p[0]-cx,p[1]-cy)-r)>EPS for p in (start,point))):
                        raise ValueError('off-axis thread pass')
                    if abs(start[2]-(top if outer else bottom))>EPS or abs(point[2]-(bottom if outer else top))>EPS:
                        raise ValueError('incorrect thread endpoints')
                    a,b=[math.atan2(p[1]-cy,p[0]-cx) for p in (start,point)]
                    fraction=(-k*(b-a))%math.tau/math.tau
                    turns=int(arc[12])-1+(1. if math.dist(start[:2],point[:2])<EPS else fraction)
                    if turns<=0 or abs(turns*pitch-h)>EPS:raise ValueError('helix differs from annotated pitch')
                    edge=r-direction*dia/2
                    if not lo-EPS<=edge<=hi+EPS:raise ValueError('thread pass out of envelope')
                    if passes and (passes[-1]['radius_mm']-r)*direction<=0:raise ValueError('unexpected radial progression')
                    passes.append(dict(turns=turns,pitch_mm=h/turns,radius_mm=r,limit_mm=edge))
                elif len(arc)!=11 or abs(values(arc)[2]-point[2])>EPS or abs(point[2]-start[2])>EPS:
                    raise ValueError('unexpected helical lead')
                arc=None
            start=point
        elif cmd not in ('PAINT','LOAD','END-OF-PATH','SPINDL','COOLNT') and not line.startswith('$$') and line.strip():
            raise ValueError('unexpected thread command '+cmd[:50])
    if (data!=1 or msys!=1 or arc or not passes or
            abs(passes[-1]['limit_mm']-(lo if outer else hi))>EPS):
        raise ValueError('incomplete helix or wrong final diameter')
    return dict(passes=passes,lower_radius_mm=lo,upper_radius_mm=hi,center=zone['center'],
                depth_mm=h,face_tag=intent['face_tag'],external=outer,hand=intent['hand'],
                nominal_helix_verified=True,thread_form_verified=False)

def classify(samples,scan,motion):
    """Keep every index, with exactly one verified owner or an unresolved result."""
    zones={k:v['helix'] for k,v in motion['operations'].items()
           if k not in motion['unresolved'] and v.get('helix',{}).get('nominal_helix_verified')}
    inside=[];outside=[]
    if scan['faces'].keys()!=samples.keys():raise ValueError('sample key mismatch')
    for key,face in scan['faces'].items():
        if face['count']!=len(samples[key]):raise ValueError('thread sampling mismatch')
        for j in face['missing']:
            pt=samples[key][j]
            x,y,z=[a-b*scan['offset_mm'] for a,b in zip(pt,pt[3:])]
            owners=[]
            for name,zone in zones.items():
                cx,cy,cz=zone['center']
                rad=math.hypot(x-cx,y-cy)
                if (-1.e-6<=cz-z<=zone['depth_mm']+1.e-6 and
                    zone['lower_radius_mm']-1.e-6<=rad<=zone['upper_radius_mm']+1.e-6):
                    owners.append(name)
            (inside if len(owners)==1 else outside).append([key,j,owners])
    if len(inside)+len(outside)!=scan['missing']:raise ValueError('missing witness count mismatch')
    return dict(within_symbolic_thread=inside,unexplained=outside,verified_helices=list(zones),
                thread_form_verified=False,scope='Nominal helical paths and cylindrical envelope only. No tooth metrology.')

def no_new_loss(previous,current):
    """No raw missing witness may be introduced even in a symbolic thread zone."""
    before,after=previous['residual'],current['residual']
    return (before['offset_mm']==after['offset_mm'] and before['faces'].keys()==after['faces'].keys() and
            all(v['count']==before['faces'][k]['count'] and set(v['missing'])<=set(before['faces'][k]['missing'])
                for k,v in after['faces'].items()) and eligible_loss(previous) and eligible_loss(current))

def eligible_loss(result):
    scan=result.get('residual')
    if not scan:return False
    if not scan['missing']:return True
    # Only for additional stock trials. This never changes pass/fail or the raw stock comparison.
    proof=result.get('thread_zones',{})
    return bool(proof and proof.get('verified_helices') and not proof.get('unexplained',True) and
                len(proof['within_symbolic_thread'])==scan['missing'] and not result['motion']['unresolved'])
