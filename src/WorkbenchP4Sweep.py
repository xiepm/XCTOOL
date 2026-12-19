"""Conservative separation of a point from an axial cylindrical cutter in a metric NX CLSF.
The certificate concerns a mathematical tool sweep only. It never releases the IPW or cutter assembly.
"""
import math,hashlib
from pathlib import Path

def sweep(cls,point,*,frames=None):
    if len(point)!=3 or not all(map(math.isfinite,point)):raise ValueError('target')
    raw=Path(cls).read_bytes()
    records=[]
    def values(text):
        a=list(map(float,text.split(',')))
        if not all(map(math.isfinite,a)):raise ValueError('non-finite CL')
        return a
    qx,qy,qz=point
    previous_tool=None
    for block in raw.decode('gb18030').split('TOOL PATH/')[1:]:
        lines=block.splitlines()
        name=lines[0].split(',')[0]
        reviewed=False
        if frames and name in frames:
            import WorkbenchP4Motion as motion
            src,tool=frames[name]
            source='TOOL PATH/'+block
            if hashlib.sha256(source.encode('gb18030')).hexdigest()!=src['clsf_sha256']:
                # NX elides a redundant tool load when two adjacent operations use
                # the same cutter. Reconstitute that exact line and require the
                # single-operation byte hash, including its tool and adjust numbers.
                if previous_tool!=tool['name'] or lines[0].split(',TOOL,')[-1]!=previous_tool or any(x.startswith('LOAD/')for x in lines):
                    raise ValueError('frame tool change')
                m=tool['parameters']
                load='LOAD/TOOL,%d,ADJUST,%d'%(m['TlNumberBuilder'],m['TlAdjRegBuilder'])
                restored=source.replace('PAINT/SPEED,10\r\n','PAINT/SPEED,10\r\n'+load+'\r\n',1)
                if hashlib.sha256(restored.encode('gb18030')).hexdigest()!=src['clsf_sha256']:raise ValueError('frame block hash')
            motion.frame_centerline(lines[1:],tool,src)
            reviewed=True
        previous_tool=lines[0].split(',TOOL,')[-1]
        if lines[-1]!='END-OF-PATH':raise ValueError('truncated CLSF')
        radius=last=arc=None
        frame=axis=False
        def local(p):return [p[0],p[2],-p[1]] if axis==[0,-1,0] else p[:3]
        minimum=float('inf')
        count=0
        def record(clear):
            nonlocal minimum,count
            minimum=min(minimum,clear)
            count+=1
        for line in lines[1:]:
            k,_,v=line.partition('/')
            if k=='TLDATA':
                shape,_,v=v.partition(',')
                if shape not in ('MILL','TCUTTER'):raise ValueError('shape')
                dims=values(v)
                if shape=='TCUTTER' and (len(dims)!=6 or dims[-1]>dims[0]):raise ValueError('T-shank')
                radius=dims[0]*.5
                if radius<=0:raise ValueError('radius')
            elif k=='MSYS':
                if values(v)!=[0,0,0,1,0,0,0,1,0]:raise ValueError('frame')
                frame=True
            elif k=='CIRCLE':
                if not last or arc:raise ValueError('arc order')
                arc=values(v.partition(',TIMES,')[0])
                if len(arc)<7 or local(arc[3:6])[:2]!=[0,0] or abs(local(arc[3:6])[2])!=1 or arc[6]<=0:raise ValueError('arc axis')
                arc=local(arc)+arc[3:]
            elif k=='GOTO':
                p=values(v)
                if len(p)==6:
                    if p[3:] not in ([0,0,1],[0,-1,0]) or (axis and p[3:]!=axis):raise ValueError('varying or unsupported axis')
                    axis=p[3:]
                if not (len(p) in (3,6) and radius and frame and axis):raise ValueError('unsupported path')
                qx,qy,qz=local(point)
                p=local(p)
                if last is None:last=p
                ax,ay,az=last[:3];x,y,z=p[:3]
                if arc:
                    cx,cy,cz,_,_,_,r=arc[:7]
                    err=max(abs(math.hypot(X-cx,Y-cy)-r)for X,Y in ((x,y),(ax,ay)))
                    if err>.001:raise ValueError('arc radius mismatch')
                    radial=abs(math.hypot(qx-cx,qy-cy)-r)-err
                    # Whole-circle bound includes every possible angular interval and full repeats.
                    vertical=min(az,z,cz)-qz
                    arc=None
                else:
                    dx=x-ax;dy=y-ay
                    t=min(1.,max(0.,((qx-ax)*dx+(qy-ay)*dy)/(dx*dx+dy*dy or 1.)))
                    radial=math.hypot(qx-ax-t*dx,qy-ay-t*dy)
                    vertical=min(az,z)-qz
                record(max(radial-radius,vertical))
                last=p
            elif reviewed and k in ('CUTCOM','SPINDL'):continue
            elif k not in ('PAINT','LOAD','FEDRAT','RAPID','$$ centerline data','END-OF-PATH',''):raise ValueError(k)
        if arc or not count:raise ValueError('empty or incomplete')
        records.append(dict(name=name,count=count,lower_mm=minimum))
    if not records:raise ValueError('no motion')
    return dict(point=point,clsf_sha256=hashlib.sha256(raw).hexdigest(),minimum_mm=min(t['lower_mm']for t in records),operations=records)
