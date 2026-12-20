"""Read a metric single-tooth half profile for independent NX verification.
Never infer a cutting edge from a catalogue cylinder or a thread designation.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib,math

@dataclass(frozen=True)
class SingleForm:
    source_sha256:str
    points:tuple
    @property
    def tip(self):
        return self.points[2]
    @property
    def edge(self):
        return self.points[1:-3]
    @property
    def center_height(self):
        return (self.edge[1][1]+self.edge[-2][1])*.5
    @property
    def identity(self):
        if self==RELIEF_FORM:return (RELIEF_OP,RELIEF_TOOL)
        if self==PLAIN_FORM:return (RELIEF_OP,'XC_V60_D4_FLAT016')
        if self==CATALOG_FORM:return ('VERIFY_882132','TEST_882132')
        raise ValueError('unrecognized tool profile')
    @property
    def reach(self):
        return self.points[-3][1]-self.center_height
    def sections(self):
        # The NX section builder uses a line's length and angle from the radial direction.
        for (x,y),(u,v) in zip(self.points,self.points[1:]):
            yield (math.hypot(u-x,v-y),math.degrees(math.atan2(v-y,u-x)),0.,0.)
    def setup(self,depth,pilot,external):
        if not math.isfinite(depth) or not 0<depth<=self.reach:
            raise ValueError('insufficient neck reach')
        if external:
            if pilot!=0:raise ValueError('external thread with pilot')
        elif not math.isfinite(pilot) or pilot<=2*self.tip[0]:
            raise ValueError('cutter does not clear the pilot')
        return self.center_height

# Nominal metric dimensions measured from the 882132 manufacturer drawing.
# The digest identifies the source drawing, not a locally installed physical tool.
CATALOG_SHA256='0e656d9e7dabec0c89e1f55dc08eb50e5ddd526c5721df92a8c0289241e7fee4'
CATALOG_FORM=SingleForm(CATALOG_SHA256,(
    (0.,0.), (1.8,0.), (3.,.692820323), (1.8,1.3856406461),
    (1.8,19.3856406461), (3.,20.5856406461), (3.,50.)))

# A virtual, truncated 60-degree tooth. No supplier or inventory claim.
# Its two end points define the entire cylindrical land swept by the cutter.
FLAT_WIDTH = .160
RELIEF_TOOL = 'XC_V60_FLAT016'
RELIEF_OP = 'XC_THREAD_FLAT016'
def _flat_form():
    h=1.2/math.sqrt(3.)
    pts=((0.,0.), (1.8,0.), (3.,h), (3.,h+FLAT_WIDTH),
         (1.8,2*h+FLAT_WIDTH), (1.8,19.3856406461), (3.,20.5856406461), (3.,50.))
    import struct
    digest=hashlib.sha256(b'XC virtual cutter mm v1'+b''.join(struct.pack('<dd',*p) for p in pts)).hexdigest()
    return SingleForm(digest,pts)

RELIEF_FORM=_flat_form()

def _plain_form():
    # Virtual tool, 4 mm cutter, 2.30 mm relieved neck, 4 mm shank.
    import struct
    height=.85/math.sqrt(3.)
    pts=((0.,0.),(1.15,0.),(2.,height),(2.,height+FLAT_WIDTH),
         (1.15,2*height+FLAT_WIDTH),(1.15,18.5),(2.,19.35),(2.,50.))
    digest=hashlib.sha256(b'XC virtual cutter mm v1'+b''.join(struct.pack('<dd',*p) for p in pts)).hexdigest()
    return SingleForm(digest,pts)

PLAIN_FORM=_plain_form()

def trial_form(model, relief):
    if relief:
        if model is not None:raise ValueError('relief trial requires the virtual flat tool, not a DXF')
        return RELIEF_FORM
    form=read_form(model)
    if form.source_sha256!=CATALOG_SHA256:raise ValueError('unrecognized tool profile')
    return form

def read_form(path):
    if path is None:return CATALOG_FORM
    data=Path(path).read_bytes()
    if len(data)>1024*1024:raise ValueError('oversize DXF')
    lines=data.decode('ascii').splitlines()
    if len(lines)%2:raise ValueError('incomplete DXF')
    pairs=list(zip(map(int,lines[::2]),(v.strip()for v in lines[1::2])))
    units=[pairs[i+1]for i,p in enumerate(pairs[:-1])if p==(9,'$INSUNITS')]
    if units!=[(70,'4')] or pairs.count((2,'ENTITIES'))!=1 or pairs[-1]!=(0,'EOF'):
        raise ValueError('one millimetre DXF required')
    start=pairs.index((2,'ENTITIES'))+1
    end=pairs.index((0,'ENDSEC'),start)
    edges=[]
    while start<end:
        if pairs[start]!=(0,'LINE'):raise ValueError('only straight sections supported')
        stop=next(i for i in range(start+1,end+1) if pairs[i][0]==0)
        fields=pairs[start+1:stop]
        def scalar(code,default=None):
            values=[float(v) for k,v in fields if k==code]
            if not values and default is not None:return default
            if len(values)!=1 or not math.isfinite(values[0]):raise ValueError('bad DXF value')
            return values[0]
        if any(scalar(k,0)!=0 for k in (30,31,39,210,220)) or scalar(230,1)!=1:
            raise ValueError('not in the tool plane')
        edges.append(tuple((round(scalar(10+i),10),round(scalar(20+i),10)) for i in (0,1)))
        start=stop
    points=[(0.,0.)]
    while edges:
        found=[e for e in edges if points[-1] in e]
        if len(found)!=1:raise ValueError('disconnected or ambiguous tool outline')
        a,b=found[0];edges.remove((a,b))
        points.append(b if a==points[-1] else a)
    if len(points)!=8:raise ValueError('single V tooth, neck, transition and shank required')
    _,(r,y),(R,z),(n,h),(s,l),(d,f),(D,L),(x,t)=points
    if not (0<r==n==s<R and d==D>r and y==x==0 and 0<z<h<l<f<L==t
            and abs(z*2-h)<1e-7 and abs(math.atan2(z,R-r)-math.pi/6)<1e-7):
        raise ValueError('expected a symmetric 60 degree single tooth')
    return SingleForm(hashlib.sha256(data).hexdigest(),tuple(points[:-1]))

def external_clearance(points,center,angle,z0,advance,dz,n):
    """Offset the outer helix locally to keep protected material clear of the V.
    Arguments use cutting-tip heights. Validate again on the rounded returned path.
    """
    if n<1 or center<=3.:raise ValueError('invalid external pass')
    shifts=[0.]*(n+1)
    # Maximise interference along each linear segment with an affine V flank.
    # Both |z| sides are convex distance functions. Their unconstrained
    # minimiser follows from the derivative of |p + t*v| + sqrt(3)*|z|.
    slope=math.sqrt(3.)
    for px,py,pz in points:
        if abs(math.hypot(px,py)-center)>3.001:continue
        start=(pz-z0)/dz
        span=.692821/abs(dz)
        first=max(0,math.floor(start-span))
        last=min(n,math.ceil(start+span))
        for i in range(first,last):
            a=angle+i*advance
            x,y=center*math.cos(a),center*math.sin(a)
            dx,dy=center*math.cos(a+advance)-x,center*math.sin(a+advance)-y
            x-=px;y-=py
            if abs(x)>3.25 or abs(y)>3.25:continue
            ll=dx*dx+dy*dy
            d=z0+i*dz-pz
            tmin=-(dx*x+dy*y)/ll
            den=ll-3*dz*dz
            if den<=0:raise ValueError('steep local approach')
            offset=abs((x*dy-y*dx)/ll)*slope*abs(dz)/math.sqrt(den)
            t=max(0.,min(1.,max(tmin-offset,min(-d/dz,tmin+offset))))
            penetration=3.00025-math.hypot(x+t*dx,y+t*dy)-slope*abs(d+t*dz)
            if penetration<=0:continue
            if penetration>.009:raise ValueError('large interference near terminal face')
            # Both vertices move radially outward. Feather the neighbouring
            # moves, then independently verify against the exact returned CLS.
            shift=penetration*1.35
            for j in range(max(0,i-4),min(n+1,i+6)):
                u=max(i-j,j-i-1,0)/5.
                shifts[j]=max(shifts[j],shift*(1+math.cos(u*math.pi))*.5)
    return shifts

def linear_motion(text, cutter=CATALOG_FORM):
    """Read a single NX verification path. Only absolute, fixed-axis linear moves."""
    if not text.startswith('TOOL PATH/%s,TOOL,%s\n'%cutter.identity):
        raise ValueError('unrelated tool path')
    active=None
    path=[]
    ended=False
    msys=0
    for line in text.splitlines()[1:]:
        code,_,payload=line.partition('/')
        if ended:raise ValueError('extra path content')
        if code=='MSYS':
            if path or list(map(float,payload.split(',')))!=[0.,0.,0.,1.,0.,0.,0.,1.,0.]:
                raise ValueError('local frame unsupported')
            msys+=1
        elif code=='RAPID':active=False
        elif code=='FEDRAT':
            rate=float(payload.removeprefix('MMPM,'))
            if not math.isfinite(rate) or rate<=0:raise ValueError('invalid feed')
            active=True
        elif code=='SPINDL':
            rpm=payload.split(',')
            if path or rpm[0]!='RPM' or len(rpm)!=3 or float(rpm[1])!=3000. or rpm[-1].strip()!='CLW':
                raise ValueError('unexpected spindle setting')
        elif code=='GOTO':
            xyz=list(map(float,payload.split(',')))
            if (msys!=1 or active is None or not all(map(math.isfinite,xyz)) or
                len(xyz) not in (3,6) or (len(xyz)==6 and xyz[3:]!=[0.,0.,1.])):
                raise ValueError('invalid or tilted move')
            path.append((*xyz[:3],active))
        elif code=='END-OF-PATH':ended=True
        elif code not in ('TLDATA','PAINT','LOAD','$$ centerline data'):
            raise ValueError('unsupported motion or command: '+code)
    if msys!=1 or not ended or len(path)<2 or not any(a[3]for a in path[1:]):
        raise ValueError('incomplete path')
    return path

def swept_at(form,path,xyz):
    """Exact segment minima for a rotating single tooth, at one witness.

    In each affine half of the V, squared radial distance minus local cutter
    radius squared is quadratic in path fraction. Endpoints alone can miss a
    cut. Check clipped endpoints and the stationary point when convex.
    This only evaluates contact of the cutting zone, never holder clearance.
    """
    import numpy as np
    p=np.asarray(path,dtype=float)
    q=np.asarray(xyz,dtype=float)
    if (p.ndim!=2 or p.shape[1]!=4 or len(p)<2 or q.shape!=(3,) or
        not np.all(np.isfinite(p)) or not np.all(np.isfinite(q)) or
        not np.isin(p[:,3],[0,1]).all()):
        raise ValueError('invalid path or witness')
    low=np.minimum(p[:-1,:3],p[1:,:3])
    high=np.maximum(p[:-1,:3],p[1:,:3])
    reach=np.array([form.tip[0],form.tip[0],form.edge[-1][1]])
    mask=((q>=low-reach)&(q<=high+reach)).all(axis=1)
    d=q-p[:-1,:3][mask];v=p[1:,:3][mask]-p[:-1,:3][mask]
    feed=p[1:,3][mask].astype(bool)
    hit=np.zeros(len(d),dtype=bool)
    for (r0,z0),(r1,z1) in zip(form.edge,form.edge[1:]):
        dz=v[:,2]
        denom=np.where(dz==0,1.,dz)
        a=(d[:,2]-z0)/denom
        b=(d[:,2]-z1)/denom
        lo=np.where(dz==0,0.,np.maximum(0.,np.minimum(a,b)))
        hi=np.where(dz==0,1.,np.minimum(1.,np.maximum(a,b)))
        possible=(hi>=lo)&((dz!=0)|((d[:,2]>=z0)&(d[:,2]<=z1)))
        slope=(r1-r0)/(z1-z0)
        radius=r0+slope*(d[:,2]-z0)
        dr=slope*dz
        A=v[:,0]**2+v[:,1]**2-dr**2
        half_B=radius*dr-d[:,0]*v[:,0]-d[:,1]*v[:,1]
        critical=np.clip(-half_B/np.where(A>0,A,1.),lo,hi)
        for t in [lo,hi,critical]:
            diff=(d[:,0]-t*v[:,0])**2+(d[:,1]-t*v[:,1])**2-(radius-dr*t)**2
            hit|=possible&(diff<=0.)
    return bool((hit&feed).any()),bool((hit&~feed).any())

def control_grid(h):
    """Independent witness rings through the nominal thread, including both ends."""
    depth=float(h['depth_mm'])
    top=float(h['center'][2])
    if (not math.isfinite(top) or not math.isfinite(depth) or
            not 10.0<depth<=18.0 or h['hand']!='right' or not h['nominal_helix_verified'] or
            any(abs(p['pitch_mm']-1.25)>.0002 for p in h['passes']) or len(h['passes'])!=5):
        raise ValueError('unsupported witness grid')
    angles=[(j+.311)*math.tau/24 for j in range(24)]
    dz=1.25/32
    # Two pitch lengths at both ends plus the same six central pitches
    # used in the independent NX radius measurements.
    low=[top-depth+(j+.5)*dz for j in range(64)]
    middle=[top-(depth-7.5)/2-(j+.5)*dz for j in range(192)]
    high=[top-(j+.5)*dz for j in range(64)]
    return angles,low+middle+high

def point_state(code,radius,mid,external):
    if code not in (1,2,3) or not all(map(math.isfinite,(radius,mid))):
        raise ValueError('invalid section result')
    if code==3 or abs(radius-mid)<1.e-9:return 'boundary'
    predicted_solid=radius>mid if external else radius<mid
    if predicted_solid==(code==1):return 'match'
    return 'residual' if predicted_solid else 'missing'
