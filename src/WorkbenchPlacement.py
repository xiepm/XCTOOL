"""Offer an explicit rigid placement before stock and MCS selection on a fresh part."""
import math
from collections import Counter
from WorkbenchFaces import require
import WorkbenchMachine as machine

Z=(0,0,1)


def _principal(axis):
    """Only exact cardinal directions have a signed-permutation placement."""
    try:axis=machine.direction(axis)
    except ValueError:return None
    if axis in (Z,machine.BACK,*machine.SIDES):return tuple(map(int,axis))


def hint(a):
    from xc_trimmed_profile import Body,groups,array_axis
    body=Body(a)
    pairs=groups(body)
    proposed=array_axis(pairs)
    if proposed is not None:
        axis=_principal(proposed)
        if not axis:return
        return tuple(axis),'%d 个锥口在同一侧'%len(pairs),False
    # Parallel full through holes can also suggest a new principal direction.
    # Ignore all partial cylinders, blends and slant holes.
    from xc_trimmed_profile import straight_port
    counts=Counter()
    for t,f in body.faces.items():
        u=_principal(f.get('direction'))
        if not u:continue
        if not straight_port(body,t):continue
        counts[next(j for j,v in enumerate(u) if v)]+=1
    # A narrow flange may have many plain ports. Prefer a verified bank
    # of directional countersinks on the broad face, including a current
    # +Z recommendation. Keep the opposite side available for the pockets.
    from xc_multiview import sink_groups
    ports=Counter(_principal(d.get('access_axis')) for kind,_,d in sink_groups(body) if kind=='mv_sink_through')
    if None in ports:return
    if ports and a.get('bounds'):
        dims=[a['bounds'][i+3]-a['bounds'][i] for i in range(3)]
        best=[axis for axis,n in ports.items() if n>=2 and n==max(ports.values()) and
              dims[max(range(3),key=lambda i:abs(axis[i]))]==min(dims)]
        if len(best)==1:
            axis=best[0]
            side=tuple(tuple(int(i==j) for i in range(3)) for j in sorted(counts)
                       if not axis[j] and counts[j]>=2 and j!=2)
            return axis,'%d 个完整锥口在宽面，其他方向另核装夹'%ports[axis],True,side
    if len(counts)==1 and not counts.get(2) and sum(counts.values())>=2:
        j=next(iter(counts))
        return tuple(int(i==j) for i in range(3)),'%d 个平行通孔'%counts[j],True


def initial_setup(setup,nx,prior):
    import WorkbenchDatum as datum
    frames=datum.frames(setup)
    roots=[g for g in frames if g.Tag==prior['mcs_tag']]
    if len(roots)!=1:return False
    if len(frames)==1:return True
    # NX mill_planar supplies one local frame underneath its main frame.
    root=roots[0]
    if len(frames)!=2 or root.Name!='MCS_MAIN':return False
    local=next(g for g in frames if g.Tag!=root.Tag)
    if local.Name!='MCS_LOCAL' or not datum.under(local,root):return False
    desc=datum.describe(setup,local,nx)
    return not desc['main'] and datum.standard(desc) and math.dist(desc['origin'],prior['mcs_origin'])<1.e-8


def proposal(part,nx,body,prior):
    import WorkbenchThreads as threads,WorkbenchDatum as datum
    if not prior or prior.get('blank') or prior.get('clearance') or prior.get('workpiece_tag'):return
    if (not initial_setup(part.CAMSetup,nx,prior) or math.dist(prior['mcs_origin'],[0,0,0])>1.e-8 or datum.attribute(part,nx) or
        len(list(part.Bodies))!=1 or list(part.CAMSetup.CAMOperationCollection) or
        len(list(part.CAMFeatures)) or threads.load(part)['bindings']):return
    import complex_cam as core,xc_native_features as native
    reading=core.analyze(part,setup_binding=prior)
    if not reading['ok']:return
    a=reading['analysis']
    native.enrich(body,a)
    return hint(a)


def rotation(axis):
    """Right-handed absolute basis, preserving the original X where possible."""
    z=_principal(axis)
    require(z,'当前摆正支持正交主方向，斜轴请另核加工基准')
    x=(1,0,0) if not z[0] else (0,1,0)
    y=tuple(z[(i+1)%3]*x[(i+2)%3]-z[(i+2)%3]*x[(i+1)%3] for i in range(3))
    return x,y,z


def name(axis):
    rotation(axis)
    j=next(i for i,x in enumerate(axis) if x)
    return ('+' if axis[j]>0 else '-')+'XYZ'[j]


def place(part,nx,body,prior,axis):
    import NXOpen.UF
    import WorkbenchFaces as faces
    uf=nx.UF.UFSession.GetUFSession()
    basis=rotation(axis)
    require(not prior['blank'] and not prior['workpiece_tag'] and not prior['clearance']
            and not list(part.CAMSetup.CAMOperationCollection),'已有工件、毛坯、基准或工序，不允许摆正')
    before=faces.measure(uf,body)
    matrix=[float(x) for row in basis for x in (*row,0)]+[0.,0.,0.,1.]
    uf.Modl.TransformEntities(1,[body.Tag],matrix)
    current,binding=faces.target(part,nx)
    require(current.Tag==body.Tag and binding['mcs_tag']==prior['mcs_tag'],'摆正后目标或基准已变化')
    after=faces.measure(uf,current)
    expected=[]
    for side in (0,1):
        for row in basis:
            i=next(j for j,x in enumerate(row) if x)
            expected.append(row[i]*before['bounds'][i+3*(side if row[i]>0 else 1-side)])
    require(not after['faults'] and math.dist(after['bounds'],expected)<1.e-5 and
            all(Counter(before[k].values())==Counter(after[k].values()) for k in ('faces','edges')) and
            all(math.isclose(before[k],after[k],rel_tol=1.e-6,abs_tol=1.e-5) for k in ('area','volume')),
            '摆正后外形、实体或几何量核对失败，已停止')
    return current,binding


class Pick(machine.Selector):
    DIALOG='XCPlacement.dlx'

    def __init__(self,nx,axis,reason,*,two_sided=True,ports=()):
        self.ports=ports
        self.axes=tuple(dict.fromkeys([axis]+([tuple(-v for v in axis)] if two_sided else [])+list(ports)+[Z]))
        self.reason=reason
        super().__init__(nx)

    def initialize(self):
        try:
            get=self.dialog.TopBlock.FindBlock
            get('groupSelection').Label='毛坯和零点之前 · 首装摆正'
            self.mode=get('enumPlacement')
            self.mode.Label='朝上方向'
            self.values=['推荐 · 原 '+name(self.axes[0])+' 朝上']
            for axis in self.axes[1:]:
                prefix='通孔方向 · 原 ' if axis in self.ports else '反向 · 原 '
                self.values.append('保持原 +Z' if axis==Z else prefix+name(axis)+' 朝上')
            self.mode.SetEnumMembers(self.values)
            self.mode.ValueAsString=self.values[0]
            get('labelSourceScope').Label=self.reason+'。选择后按主轴 +Z 建立毛坯和零点。'
            self.info=get('labelSourceStatus')
            self.busy=False
            self.update(None)
        except Exception as exc:self.error=exc

    def shown(self):
        # A remembered enum index belongs to the previous body. Always start
        # with this body's recommendation. The operator may then override it.
        if self.error:return
        self.busy=True
        try:self.mode.ValueAsString=self.values[0]
        except Exception as exc:self.error=exc
        finally:self.busy=False
        self.update(None)

    def update(self,block):
        if self.busy or self.error:return 0
        try:
            self.info.Label=('保持原 +Z，未朝上的特征需另核装夹。' if self.choice()==Z else
                '确定后将原 '+name(self.choice())+' 旋至 +Z。取消编程会撤销，不自动保存。')
        except Exception as exc:self.error=exc
        return 0

    def choice(self):
        return self.axes[self.values.index(self.mode.ValueAsString)]


def choose(nx,option):
    import NXOpen.BlockStyler
    axis,reason,two_sided=option[:3]
    return Pick(nx,axis,reason,two_sided=two_sided,ports=option[3] if len(option)>3 else ()).run()
