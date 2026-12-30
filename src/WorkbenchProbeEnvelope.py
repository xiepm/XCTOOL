"""Read-only location aid for raw opposed IPW flags. Does not alter acceptance.

For each tip, find the closest nominal cutting cylinder in its own tool frame.
Clip lines and helices to the finite flute before computing radial clearance.
The cylinder includes the drill cone, rapid segments and rounded exports.
This is neither a signed stock distance nor a contact/collision certificate.
"""
import hashlib
import math
from pathlib import Path

import WorkbenchEntryAudit as entry
from WorkbenchP4Motion import numbers


def _gap(point, a, b, circle, radius, flute):
    x,y,z = point
    dz = b[2]-a[2]
    if dz:
        lo,hi = sorted(((z-flute-a[2])/dz,(z-a[2])/dz))
        lo,hi = max(lo,0.),min(hi,1.)
        if lo > hi:
            return None
    elif a[2] <= z <= a[2]+flute:
        lo,hi = 0.,1.
    else:
        return None
    return entry._axis_distance(x,y,a,b,circle,lo,hi)-radius


def _local(frame, point):
    # MSYS rows are the image of the local basis in part coordinates.
    entry.indexed._part_tip(frame,(0.,0.,0.))
    out = []
    for axis in ((1.,0.,0.),(0.,1.,0.),(0.,0.,1.)):
        direction = entry.indexed._part_tip([0.,0.,0.]+frame[3:],axis)[0]
        out.append(sum(v*(p-o) for v,p,o in zip(direction,point,frame[:3],strict=True)))
    return tuple(out)


def locate(folder, state, points):
    phase = state['final_verification']
    if phase!='cleanup' or state['multiside']['strategy']!='opposed':
        return None
    path = Path(folder)/'cleanup.cls'
    if path.stat().st_size>32_000_000 or not 0<len(points)<=96:
        return None
    raw = path.read_bytes()
    blocks = raw.decode('gb18030').split('TOOL PATH/')[1:]
    names = [x.partition(',')[0].strip() for x in blocks]
    records,_ = entry.bound_records(path,state,names,hashlib.sha256(raw).hexdigest())
    motion = state[phase]['motion']
    if motion['unresolved'] or len(points)*raw.count(b'GOTO/')>4_000_000:
        return None
    out = [None]*len(points)
    for key,block in zip(names,blocks):
        op = motion['operations'][key]
        d,fl = records[key]['d'],records[key]['fl']
        if (op['clear'] is not True or not entry._finite(d) or not entry._finite(fl)
                or min(d,fl)<=0 or records[key]['kind'] not in ('flat','drill','spot','micro')):
            return None
        lines = [s.strip() for s in block.splitlines() if s.strip()]
        ms, = [numbers(s[5:]) for s in lines if s.startswith('MSYS/')]
        tool, = [s.split('MILL,')[1].partition(',')[0] for s in lines if s.startswith('TLDATA/')]
        if (float(tool)!=d or lines[-1]!='END-OF-PATH' or op['points']!=block.count('GOTO/')
                or op['axis']!=entry.indexed._part_tip([0.,0.,0.]+ms[3:],(0.,0.,1.))[0]):
            return None
        local = [_local(ms,point) for point in points]
        a = arc = None
        for i,line in enumerate(lines,1):
            k,_,v = line.partition('/')
            if arc is not None and k!='GOTO':
                return None
            if k=='CIRCLE':
                arc = v
            elif k=='GOTO':
                pos = numbers(v)
                if not (len(pos)==3 and a is not None or pos[3:]==[0.,0.,1.]):
                    return None
                b = pos[:3]
                if a is not None:
                    circle = entry._arc(arc,a,b,d) if arc is not None else None
                    for n,point in enumerate(local):
                        gap = _gap(point,a,b,circle,d/2,fl)
                        if gap is not None and (out[n] is None or gap<out[n][0]):
                            out[n] = (gap,key,i)
                a,arc = b,None
            elif i!=1 and k not in ('MSYS','TLDATA','LOAD','PAINT','FEDRAT','RAPID',
                                   '$$ centerline data','END-OF-PATH'):
                return None
    return out
