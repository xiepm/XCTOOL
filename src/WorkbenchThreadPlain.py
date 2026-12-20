"""No-relief M8 run-out, bound to the two audited NX thread profiles only."""
import math
from pathlib import Path
from WorkbenchThreadForm import FLAT_WIDTH,PLAIN_FORM,RELIEF_FORM


def plain(folder):
    return (folder.parent/'plain.opt-in').is_file()

def cutter(folder):
    if not plain(folder):return RELIEF_FORM
    import json
    data=json.loads((folder.parents[2]/'stages.json').read_bytes())
    h=data['cleanup']['motion']['operations'][data['operations'][-1]]['helix']
    return RELIEF_FORM if h['external'] else PLAIN_FORM

def cam(folder):
    return folder/('XC_WHOLE_PLAIN.prt' if plain(folder) else 'XC_WHOLE_RELIEF.prt')

def design(folder):
    return folder/('PLAIN_DESIGN.prt' if plain(folder) else 'RELIEF_DESIGN.prt')

def confirmed(job):
    from WorkbenchWhole import load,fingerprint
    # Include face bounds, thread parameters, tool/template identities and stage order.
    return fingerprint(load(job/'full_plan.json')) in {
        '7e6692e926c08ec88608a441db22d9d94226598e6fc670d3eb6df9c761d3c40f',
        '433835234e4a404398879cc14336dc312f5e0c52d3e5c4fae0a22e0901cd3238'}

def plain_passes(zone,folder,count=None):
    """Synchronised run-in or run-out at the closed thread end. No annular pass."""
    from WorkbenchThreadRelief import reference_offsets
    outer=zone['external']
    R=(RELIEF_FORM if outer else PLAIN_FORM).tip[0]
    sense=-1 if outer else 1
    top=zone['center'][2]
    bottom=top-zone['depth_mm']
    pitch=1.25
    count=count or (640 if outer else 256)
    center=zone['passes'][-1]['limit_mm']-sense*(R+.001)
    adjust=reference_offsets(folder,zone,center,count,R)
    # A sharp end face in NX lies across the helix, at the first full flank.
    # Remain clear of this face even at full cutting radius.
    blank=zone['upper_radius_mm'] if outer else zone['lower_radius_mm']
    # Measured last half-profile spans 0.51355 mm at the terminal plane.
    lo=bottom+.5136
    lead=pitch/math.tau
    hi=top+.875
    n=math.ceil(count*(hi-lo)/pitch)
    for stage,k in [(q,0) for q in zone['passes']]+[(zone['passes'][-1],k) for k in (-1,1)]:
        d=stage['limit_mm']-sense*R-sense*.001
        path=[]
        for j in range(n+1):
            z=lo+(hi-lo)*((n-j if outer else j)/n)
            angle=math.pi+math.tau*(z-top)/pitch
            delta=adjust(z,k)-k*FLAT_WIDTH*.5 if k else 0.
            if k and not 0.<k*delta<FLAT_WIDTH:raise ValueError('non-overlapping flank')
            # The cutter may approach the first thread sector only so far as
            # its outer cylinder is tangent to the terminal material.
            a=max(0.,(z-lo)/lead-.006)
            radius=d
            if a<math.asin(R/blank):
                limit=blank*math.cos(a)-sense*math.sqrt(max(0.,R*R-(blank*math.sin(a))**2))
                amount=sense*(limit-d)-.003
                # C1 transition into the nominal helix; never exceed the limit.
                radius+=sense*(min(0.,amount) if abs(amount)>=.05 else -(amount-.05)**2/.20)
            path.append((angle,radius,z+delta))
        yield path

def report(folder,h):
    """Always keep and count the discrepancy with the abrupt NX reference."""
    import numpy as np
    rows=np.loadtxt(folder/'deviation.csv',delimiter=',',skiprows=1)
    depth=h['depth_mm']
    pitch=1.25
    base=h['center'][2]-depth
    if not np.isfinite(rows).all():raise ValueError('invalid sweep')
    # An end band is reported separately, never removed from whole-part totals.
    dz=rows[:,1]-base
    end=(dz>=0.) & (dz<pitch)
    below=dz<0.
    data=['无槽螺纹 · 原始 NX 详细牙型对照。未加退刀槽，未修改原件。',
          'M8×1.25 右旋，标注牙深 %.3f mm。末一螺距与其余区段分别统计，标注深度不代表有效全牙长。'%depth]
    for caption,mask in [('牙尾以下',below),('末一螺距',end),('其余牙段',~(end|below))]:
        v=rows[mask,4]
        if not len(v):raise ValueError('missing cross sections')
        data.append('%s %d 点，径向最大余量 %.5f mm，最大少料 %.5f mm。按 0.06 mm 含测量不确定度，超限 %d 点。'%(
            caption,len(v),max(0.,-min(v)),max(0.,max(v)),sum(abs(v)+1.2/2048>=.060)))
    if np.any(np.abs(rows[:,4])+1.2/2048>=.060):
        data.append('与原件理论截断牙型仍有差异。未通过原件整件验收，不得用于生产。')
    (folder/'plain.txt').write_text('\n'.join(data),'utf8')
    return ' '.join(data)
