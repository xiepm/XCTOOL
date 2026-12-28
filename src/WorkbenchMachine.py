"""Machine kinematics for fixed-axis workbench trials. No machine release."""
import math
from typing import NamedTuple
from WorkbenchStations import direction

LABELS={'3':'三轴','4A':'四轴 A（绕 X）','4B':'四轴 B（绕 Y）','4C':'四轴 C（绕 Z）','5':'五轴 3+2'}
Z=(0.,0.,1.)
BACK=(0.,0.,-1.)
SIDES=((1.,0.,0.),(-1.,0.,0.),(0.,1.,0.),(0.,-1.,0.))
EPS=1.e-6


class Approach(NamedTuple):
    """One tool vector on a specified virtual support, in part coordinates.

    State concerns this geometry and the operator's scope only. Tilt is an
    unsigned angle from the support normal, never an A/B/C command. Travel,
    clamp and swept-volume evidence do not follow from a machine label.
    """
    state: str
    action: str
    tilt_deg: float | None
    reason: str


def settings(ctx):
    if ctx is None:ctx={}
    if not isinstance(ctx,dict):raise ValueError('机床与装夹条件无效')
    model=ctx.get('machine','3')
    flip=ctx.get('allow_flip',False)
    if not isinstance(model,str) or model not in LABELS or type(flip) is not bool or (flip and 'machine' not in ctx):
        raise ValueError('机床轴数、回转轴或翻面设置无效，请重新选择')
    return model,flip


def title(ctx):
    m,flip=settings(ctx)
    if not ctx or 'machine' not in ctx:return '机床轴数待核'
    return LABELS[m]+(' · 可另装翻面' if flip else ' · 仅首装')


def approach(ctx,axis,plate=Z,*,manual=False):
    """Classify a fixed direction, without inventing a new fixture.

    Turning the part over about X reverses Y and Z. This preserves the
    permitted A/B planes. Only the indexed planner can explicitly request
    a separate cardinal side setup with its own local +Z and guard.
    """
    model,flip=settings(ctx)
    if not ctx or 'machine' not in ctx:
        return Approach('unknown','',None,'机床轴数和回转轴待核')
    try:
        axis=direction(axis)
        plate=direction(plate)
    except ValueError:
        return Approach('unknown','',None,'刀轴或支承方向缺失或无效')
    if plate!=Z and not flip:
        return Approach('unreachable','',None,'仅允许首装，禁止翻面或侧向另装')
    if plate not in (Z,BACK):
        if plate not in SIDES:
            return Approach('unknown','',None,'斜向支承与重装基准待核')
        if manual is not True or axis!=plate:
            return Approach('unreachable','',None,'侧向另装只支持沿新基准正向加工')
        return Approach('reachable','remount',0.,'侧向另装，需重建 MCS')
    if math.dist(axis,plate)<EPS:
        if any(axis[:2]):
            return Approach('unknown','',None,'微倾与支承正向在回读精度内无法区分')
        return Approach('reachable','direct' if plate==Z else 'flip',0.,
                        '首装直达' if plate==Z else '翻面直达，需重建 MCS')
    height=axis[2]*plate[2]
    tilt=math.degrees(math.atan2(math.hypot(*axis[:2]),height))
    if height<0.:
        return Approach('unreachable','',tilt,'刀轴指向当前支承背侧')
    if model=='3':
        return Approach('unreachable','',tilt,'三轴刀轴固定')
    if model=='4C':
        return Approach('unreachable','',tilt,'C 轴绕 Z 转位不能改变刀轴倾角')
    if model in ('4A','4B'):
        deviation=abs(axis[0 if model=='4A' else 1])
        if deviation>=EPS:
            return Approach('unreachable','',tilt,'刀轴超出'+('A 轴 YZ' if model=='4A' else 'B 轴 XZ')+' 转位平面')
        if deviation:
            return Approach('unknown','',tilt,'偏离回转平面的微小分量待核')
    return Approach('reachable','index',tilt,'同支承定轴转位')


def reachable(ctx,axis,plate=Z):
    return approach(ctx,axis,plate).state=='reachable'


def permitted(ctx,axis):
    return reachable(ctx,axis) or reachable(ctx,axis,BACK)


def reason(ctx,axis):
    front=approach(ctx,axis)
    if front.state=='unknown':return '方向待核 · '+front.reason
    if front.state=='reachable':return front.reason+' · 实际行程、转位和夹持待核'
    rear=approach(ctx,axis,BACK)
    if rear.state=='unknown':return '方向待核 · '+rear.reason
    if rear.state=='reachable':return '需翻面另装 · 实际行程与夹持待核'
    note='另装基准与夹持待核' if settings(ctx)[1] else '当前禁止翻面或侧向另装'
    return title(ctx)+' · '+front.reason+' · '+note


def require_native_frame(axis):
    """WorkbenchOriginal.orient reuses the primary MCS above this Z component."""
    axis=direction(axis)
    if axis[2]>.999999 and any(axis[:2]):
        raise ValueError('微倾方向会沿用首装 MCS，需另核局部刀轴')
    if math.dist(axis,BACK)<EPS and any(axis[:2]):
        raise ValueError('反面微倾与支承正向在 MCS 回读精度内无法区分')


def validate(ctx,axes):
    for axis in axes:
        if not permitted(ctx,axis):raise ValueError(reason(ctx,axis))
        require_native_frame(axis)


def _verify_mounts(ctx,job):
    """Map a unique planned tool direction to its physical visit and guard."""
    if not isinstance(job,dict):raise ValueError('装夹记录不完整')
    if 'strategy' in job:
        if job['strategy'] not in ('prismatic','channel','opposed'):raise ValueError('多面装夹策略无效')
        import WorkbenchIndexed as indexed
        fixtures=indexed.verify_layout(ctx,job)
    else:
        import WorkbenchMultiside as multi
        axes=job.get('axes')
        if not isinstance(axes,(list,tuple)) or len(axes)!=3:raise ValueError('多面装夹方向缺失')
        fixtures=multi.setups(ctx,direction(axes[-1]))
        if (not fixtures or not isinstance(job.get('fixtures'),(list,tuple)) or
                len(job['fixtures'])!=len(fixtures) or
                [direction(a) for a in axes]!=[v['axis'] for v in fixtures]):
            raise ValueError('装夹方案变化')
    guards={}
    mounts={}
    for i,(f,v) in enumerate(zip(job['fixtures'],fixtures)):
        if not isinstance(f,dict):raise ValueError('装夹记录缺失')
        tag=f.get('guard_tag')
        if (type(f.get('station')) is not int or f['station']!=v['station'] or
                direction(f.get('axis'))!=v['axis'] or direction(f.get('support'))!=v['support'] or
                type(tag) is not int or tag<=0 or guards.setdefault(v['station'],tag)!=tag):
            raise ValueError('工位与支承方向不符')
        mounts[v['axis']]=(i,v['support'],tag)
    if len(set(guards.values()))!=len(guards):raise ValueError('不同装夹共用支承标识')
    return mounts


def _verify_region_supports(ctx,job):
    """The region and bracket routes actually create independent side guards."""
    from WorkbenchRegions import support_for
    axes=job.get('axes') if isinstance(job,dict) else None
    if not isinstance(axes,(list,tuple)) or not axes or direction(axes[0])!=Z:
        raise ValueError('缺少区域首装方向')
    result={}
    for a in axes:
        axis=direction(a)
        require_native_frame(axis)
        if any(math.dist(axis,v)<EPS for v in result):raise ValueError('区域定轴重复或无法区分')
        plate=support_for(dict(context=ctx),axis)
        check=approach(ctx,axis,plate,manual=True)
        if check.state!='reachable':raise ValueError('区域装夹不符 · '+check.reason)
        result[axis]=(len(result),plate)
    return result


def axis_matches(planned,observed):
    """Rounding may not change which side of a Z support the cutter faces."""
    a,b=direction(planned),direction(observed)
    return math.dist(a,b)<EPS and (a[2]==b[2]==0. or (a[2]>0 and b[2]>0) or (a[2]<0 and b[2]<0))


def check_mount_motion(ev,rec,axis,plate):
    """Check retained geometry even if its independent replay is still pending."""
    name=ev['name']
    seg=ev.get('segment',{})
    if not isinstance(seg,dict) or not isinstance(rec,dict):
        raise ValueError('孔段或刀轴回读缺失 · '+name)
    if not axis_matches(axis,rec.get('axis')):
        raise ValueError('刀位与定轴方向不一致 · '+name)
    if 'setup_axis' in ev and direction(ev['setup_axis'])!=axis:
        raise ValueError('局部坐标与装夹方向不符 · '+name)
    if 'motion_readback' in ev or 'single_moves' in rec:
        read=ev.get('motion_readback')
        if (not isinstance(read,dict) or read.get('return_verified') is not True or
                read.get('source')!='NX SingleMoves' or read!=rec.get('single_moves') or
                seg.get('explicit_nx_drill') is not True or
                not axis_matches(axis,read.get('axis')) or not axis_matches(rec.get('axis'),read.get('axis'))):
            raise ValueError('单孔刀位与最终刀轴或退刀回读不符 · '+name)
    if 'segment' in ev and direction(seg.get('axis'))!=axis:
        raise ValueError('孔段与装夹方向不符 · '+name)
    # Retained drill segments are created on the actual support. Removing a
    # drill flag cannot turn a missing backing into a direct milling record.
    indexed=axis!=plate and 'segment' in ev
    if indexed and 'backing' not in seg:
        raise ValueError('转位孔缺少实际支承 · '+name)
    if 'backing' in seg and ('backing' not in rec or direction(seg['backing'])!=plate):
        raise ValueError('孔段支承缺少回读或与装夹计划不符 · '+name)
    if 'backing' in rec and direction(rec['backing'])!=plate:
        raise ValueError('回读支承与装夹计划不符 · '+name)
    if axis!=plate and 'segment' not in ev and 'backing' in rec:
        # A milling operation originally measured against its own axis
        # may not turn into a shared-guard observation by adding a label.
        if rec.get('refixture') is not (plate!=Z):
            raise ValueError('共用支承的铣削回读与重装标识不一致 · '+name)
    return indexed


def verify_result(ctx,result,ops):
    verify_motions(ctx,result,[op.Name for op in ops])


def verify_motions(ctx,result,names):
    # Require NX path evidence for every generated operation, including stock
    # removal, rest passes and specialized whole-part branches.
    block=result.get(result.get('final_verification','original'),{})
    records=block.get('motion',{}).get('operations',{})
    if (not names or len(set(names))!=len(names) or not isinstance(records,dict)
            or set(names)!=set(records) or ('operations' in result and result['operations']!=names)):
        raise ValueError('工序名称、顺序或刀轴回读范围不一致')
    mounts=_verify_mounts(ctx,result['multiside']) if 'multiside' in result else {}
    regions=_verify_region_supports(ctx,result['regions']) if 'regions' in result else {}
    by_name={}
    if mounts or regions or result.get('rows'):
        from WorkbenchCurrent import source_entries
        if not isinstance(result.get('rows'),list):raise ValueError('工步记录缺失')
        entries=source_entries(result)
        by_name={e['name']:e for e in entries}
        if len(by_name)!=len(entries) or (mounts and set(names)!=set(by_name)):
            raise ValueError('装夹绑定的工序缺失或重复')
    previous=-1
    coverage=set()
    region_guards={}
    for name in names:
        rec=records[name]
        if not isinstance(rec,dict):raise ValueError('刀轴回读缺失 · '+name)
        actual=direction(rec.get('axis'))
        if 'axis_match' in rec and rec['axis_match'] is not True:raise ValueError('刀轴匹配未证实 · '+name)
        ev=by_name.get(name,{})
        seg=ev.get('segment') or {}
        if not isinstance(seg,dict):raise ValueError('孔段记录无效 · '+name)
        plate=None
        if mounts:
            axis=direction(ev.get('axis'))
            if axis not in mounts:raise ValueError('工序方向未分配装夹 · '+name)
            pos,plate,tag=mounts[axis]
            if pos<previous or type(ev.get('guard_tag')) is not int or ev['guard_tag']!=tag:
                raise ValueError('工序顺序或装夹标识不一致 · '+name)
            previous=pos
            coverage.add(axis)
            check_mount_motion(ev,rec,axis,plate)
        elif regions:
            axis=direction(ev.get('axis',seg.get('axis',Z)))
            if axis not in regions:raise ValueError('工序方向不在区域装夹计划中 · '+name)
            pos,plate=regions[axis]
            if pos<previous:raise ValueError('区域转位或返装顺序不符 · '+name)
            previous=pos
            # Region milling deliberately reuses its first virtual plate
            # on return. The same guard cannot represent a different support.
            if 'guard_tag' in ev:
                tag=ev['guard_tag']
                if type(tag) is not int or tag<=0 or region_guards.setdefault(tag,plate)!=plate:
                    raise ValueError('区域装夹混用了不同方向的底板 · '+name)
        if not mounts:
            if plate is not None and not axis_matches(axis,actual):
                raise ValueError('刀位与定轴方向不一致 · '+name)
            for source,key in ((ev,'setup_axis'),(seg,'axis')):
                if key in source and math.dist(actual,direction(source[key]))>=EPS:
                    raise ValueError('局部坐标或孔段与回读刀轴不符 · '+name)
            if 'backing' in seg:
                support=direction(seg['backing'])
                if 'backing' not in rec or (plate is not None and support!=plate):
                    raise ValueError('孔段支承缺少回读或与装夹计划不符 · '+name)
                plate=support
        if 'backing' in rec:
            support=direction(rec['backing'])
            if (plate is not None and support!=plate) or not reachable(ctx,actual,support):
                raise ValueError('回读刀轴和装夹方向不一致 · '+name)
        if plate in SIDES:
            if math.dist(actual,plate)>=EPS:raise ValueError('侧向另装轴不一致 · '+name)
        elif plate is not None:
            if not reachable(ctx,actual,plate):raise ValueError('刀轴超出计划支承范围 · '+name)
        elif not permitted(ctx,actual):raise ValueError(reason(ctx,actual))
    if mounts and result['multiside'].get('strategy'):
        if coverage!=set(mounts):raise ValueError('计划刀轴缺少实际工序')
        import WorkbenchIndexed as indexed
        indexed.check_hole_frames(result)
    if regions:
        import WorkbenchAccess as access
        access.check_inclined_rows(result['rows'],records)


class Selector:
    DIALOG='XCMachine.dlx'
    MACHINES=('请选择机床轴数','三轴 · 固定刀轴','四轴 · 单回转轴定轴','五轴 · 3+2 定轴')
    ROTARY=('请选择回转轴','A 轴 · 绕 X','B 轴 · 绕 Y','C 轴 · 绕 Z')
    SETUPS=('仅当前装夹','允许翻面与侧向另装试算')

    def __init__(self,nx):
        from WorkbenchPaths import XC
        self.ok=nx.BlockStyler.BlockDialog.DialogResponse.Ok
        self.result=self.error=None
        self.busy=True
        self.dialog=nx.UI.GetUI().CreateDialog(str(XC/'Application/dlxs'/self.DIALOG))
        for name,callback in [('Initialize',self.initialize),('DialogShown',self.shown),('Update',self.update),
                              ('EnableOKButton',self.enable),('Apply',self.accept),('Ok',self.accept)]:
            getattr(self.dialog,'Add'+name+'Handler')(callback)

    def initialize(self):
        try:
            get=self.dialog.TopBlock.FindBlock
            get('groupSelection').Label='机床与装夹范围'
            self.info=get('labelSourceScope')
            get('labelSourceStatus').Label='按当前 +Z 及理想转位试算，实际行程、回转角限、夹具干涉和定位精度待核。'
            self.mode,self.rotary,self.scope=[get('enumSource'+k) for k in ('Mode','Tool','Hole')]
            for b,label,vals in [(self.mode,'机床类型',self.MACHINES),(self.rotary,'回转轴',self.ROTARY),
                                 (self.scope,'装夹范围',self.SETUPS)]:
                b.Label=label
                b.SetEnumMembers(list(vals))
                b.ValueAsString=vals[0]
            self.busy=False
            self.update(None)
        except Exception as e:self.error=e

    def shown(self):
        # NX restores dialog memory after Initialize. Synchronize the labels
        # and the rotary controls with what the operator actually sees.
        self.update(None)

    def choice(self):
        m=self.MACHINES.index(self.mode.ValueAsString)
        if not m:return None
        if m==2:
            a=self.ROTARY.index(self.rotary.ValueAsString)
            if not a:return None
            key='4'+'ABC'[a-1]
        else:key='3' if m==1 else '5'
        return dict(machine=key,allow_flip=bool(self.SETUPS.index(self.scope.ValueAsString)))

    def update(self,block):
        if self.busy or self.error:return 0
        self.busy=True
        try:
            four=self.mode.ValueAsString==self.MACHINES[2]
            self.rotary.Show=four
            opt=self.choice()
            if opt:
                scope={'3':'沿支承正向加工，刀轴固定。','4A':'刀轴限 YZ 平面，X 向需另装。',
                       '4B':'刀轴限 XZ 平面，Y 向需另装。','4C':'绕 Z 转位，不能倾斜刀轴。',
                       '5':'同支承可定轴倾斜，按 3+2 试算。'}[opt['machine']]
                self.info.Label=scope+('可试算翻面和正交侧装。' if opt['allow_flip'] else '禁止翻面和侧装。')
            else:
                self.info.Label='请选择回转轴，按当前加工坐标系判断。' if four else '请选择机床，再规划零点、装夹和刀路。'
        except Exception as exc:self.error=exc
        finally:self.busy=False
        return 0

    def enable(self):
        return not self.error and not self.busy and bool(self.choice())

    def accept(self):
        if not self.enable():return 1
        self.result=self.choice()
        return 0

    def run(self):
        try:
            response=self.dialog.Launch()
            if self.error:raise self.error
            return self.result if response==self.ok else None
        finally:self.dialog.Dispose()


def select(nx,state):
    import NXOpen.BlockStyler
    choice=Selector(nx).run()
    if not choice:return False
    state['xc_machine'],state['xc_allow_flip']=settings(choice)
    return True
