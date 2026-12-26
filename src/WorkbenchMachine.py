"""Machine kinematics for fixed-axis workbench trials. No machine release."""
import math

LABELS={'3':'三轴','4A':'四轴 A（绕 X）','4B':'四轴 B（绕 Y）','4C':'四轴 C（绕 Z）','5':'五轴 3+2'}
Z=(0.,0.,1.)
BACK=(0.,0.,-1.)


def settings(ctx):
    ctx=ctx or {}
    model=ctx.get('machine','3')
    flip=ctx.get('allow_flip',False)
    if not isinstance(model,str) or model not in LABELS or type(flip) is not bool or (flip and 'machine' not in ctx):
        raise ValueError('机床轴数、回转轴或翻面设置无效，请重新选择')
    return model,flip


def title(ctx):
    m,flip=settings(ctx)
    return LABELS[m]+(' · 可另装翻面' if flip else ' · 仅首装')


def reachable(ctx,axis,plate=Z):
    """Vertical spindle. A 180 degree manual flip around X reverses Y,Z.
    The allowed rotary planes are invariant to this change of sign.
    Angles assume unrestricted travel, not a physical kinematics check.
    """
    model,flip=settings(ctx)
    plate=tuple(plate)
    if plate!=Z and (not flip or plate!=BACK):return False
    if (not isinstance(axis,(list,tuple)) or len(axis)!=3 or
        not all(type(x) in (int,float) and math.isfinite(x) for x in axis)
        or abs(math.hypot(*axis)-1.)>1.e-6):return False
    if math.dist(axis,plate)<1.e-6:return True
    if axis[2]*plate[2]<-1.e-6:return False
    if model=='5':return True
    if model in ('4A','4B'):return abs(axis[0 if model=='4A' else 1])<1.e-6
    return False


def permitted(ctx,axis):
    return reachable(ctx,axis) or reachable(ctx,axis,BACK)


def reason(ctx,axis):
    if isinstance(axis,(tuple,list)) and tuple(axis)==BACK and not settings(ctx)[1]:
        return '底面需重新装夹，请单独翻面或开启翻面试算'
    return title(ctx)+'无法沿该方向加工，需另装并重建加工坐标系'


def validate(ctx,axes):
    for axis in axes:
        if not permitted(ctx,axis):raise ValueError(reason(ctx,axis))


def verify_result(ctx,result,ops):
    # Require NX path evidence for every generated operation, including stock
    # removal, rest passes and specialized whole-part branches.
    block=result.get(result.get('final_verification','original'),{})
    records=block.get('motion',{}).get('operations',{})
    manual={}
    if result.get('multiside'):
        import WorkbenchMultiside as multi
        from WorkbenchCurrent import source_entries
        job=result['multiside']
        if job.get('strategy'):
            import WorkbenchIndexed as indexed
            fixtures=indexed.placements(ctx,job['axes'],job.get('separate',()))
        else:fixtures=multi.setups(ctx,job['axes'][-1])
        if not fixtures or len(job['fixtures'])!=len(fixtures):raise ValueError('装夹方案变化')
        by_name={e['name']:e for e in source_entries(result)}
        for f,v in zip(job['fixtures'],fixtures):
            if any(f[k]!=v[k] for k in v) or not f.get('guard_tag'):raise ValueError('工位与支承方向不符')
        for op in ops:
            ev=by_name[op.Name]
            f,=[s for s in job['fixtures']if s['axis']==ev['axis'] and s['guard_tag']==ev['guard_tag']]
            if math.dist(records[op.Name]['axis'],f['axis'])>1.e-6:raise ValueError('刀位与定轴方向不一致')
            if tuple(f['support']) not in (Z,BACK):manual[op.Name]=f['support']
    for op in ops:
        rec=records.get(op.Name,{})
        axis=rec.get('axis')
        if 'backing' in rec and not reachable(ctx,axis,rec['backing']):
            raise ValueError('回读刀轴和装夹方向不一致 · '+op.Name)
        if not axis:raise ValueError('缺少刀轴回读，不能确认机床可达性 · '+op.Name)
        if op.Name in manual:
            if math.dist(axis,manual[op.Name])>1.e-6:raise ValueError('侧向另装轴不一致')
            validate(ctx,[Z])  # A separate physical remount has its own local +Z.
        else:validate(ctx,[axis])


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
            get('labelSourceStatus').Label='按当前 +Z 及理想转位试算，实际行程、夹具干涉和定位精度待核。'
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
            self.info.Label=({'3':'固定 +Z。正反面加工请将装夹范围改为允许翻面与侧向另装试算。','4A':'刀轴可在 YZ 平面内转位，X 向孔需另装。',
                '4B':'刀轴可在 XZ 平面内转位，Y 向孔需另装。','4C':'绕 Z 只能转位，不能倾斜刀轴加工侧面。',
                '5':'按定轴方向分组，不生成五轴联动。'}[opt['machine']] if opt else
                '请选择回转轴，按当前加工坐标系判断。' if four else '请选择机床，再规划零点、装夹和刀路。')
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
