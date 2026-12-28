"""Opt-in, read-only audit of a reopened, isolated 503 trial before regeneration.

The host owns the NX session, private copy, verified standard CLSF export and
builder lifetime. No opening/saving parts, modifying CAM, regenerating paths,
publishing approvals or importing NXOpen here.
"""
from dataclasses import dataclass,field
from hashlib import sha256
import json
import math
from pathlib import Path

import WorkbenchFloorDiagnostics as floor


REOPENED='reopened_before_regeneration'


@dataclass(frozen=True)
class Trial:
    """Trusted receipt digests supplied independently of the reopened part."""
    folder: Path
    review_sha256: str
    run_sha256: str
    current_sha256: str
    plan_sha256: str
    operations: tuple[str,...]


@dataclass(frozen=True)
class Reading:
    source: floor.FloorEvidence
    pattern: str
    cut_depths: str
    depth_setting_mm: float
    percent_tool_flat: float
    feed_modes: tuple
    rpm: float
    parent_name: str
    registers: tuple[int,int,int]

    @property
    def depth_scope(self):
        # CAM_VolumeBased25DMillingOperationBuilder.hxx defines CutDepthsType
        # for Profile. Agreement with UF7390 alone does not activate this slot.
        return 'profile_setting' if self.pattern=='Profile' else 'stored_only'

    @property
    def pending(self):
        inherited=tuple(issue for issue in self.source.pending if issue!='BUILDER_CUT_DEPTHS')
        return inherited+('ACTUAL_AP','ACTUAL_AE')


@dataclass(frozen=True)
class Review:
    trial: Trial
    saved_sha256: str
    named_cls_sha256: str
    readings: tuple[Reading,...]
    phase: str=field(init=False,default=REOPENED)
    production_release: bool=field(init=False,default=False)
    simulation_only: bool=field(init=False,default=True)
    status: str=field(init=False,default='needs_review')

    def lines(self):
        """Log only the complete observation. Never write the host's files directly."""
        yield (f'503 {self.phase} {self.status} simulation_only=True production_release=False '
               f'PRT={self.saved_sha256} CLSF={self.named_cls_sha256}')
        for r in self.readings:
            s=r.source
            yield (f'{s.name} {s.feature} CSV={s.table_sha256} line={s.line} row={s.row_sha256} '
                   f'template={s.template_sha256} tool={s.tool_id} parent={r.parent_name} T/H/D={r.registers}')
            yield (f'CutPattern={r.pattern} CutDepths={r.cut_depths} scope={r.depth_scope} '
                   f'DepthPerCut={r.depth_setting_mm:g} mm PercentToolFlat={r.percent_tool_flat:g}% '
                   f'SpindleRpm={r.rpm:g} ap=待核 ae=待核')
            yield ' '.join(f'Feed{floor.FEEDS[k][0]}={value:g} {unit}' for k,unit,value in r.feed_modes)
            yield '待核 '+' '.join(r.pending)


@dataclass(frozen=True)
class _Source:
    operations: tuple[str,...]
    labels: tuple[str,...]
    saved: Path
    part_sha256: str
    cls_sha256: str
    rows: tuple[floor.FloorEvidence,...]
    cutters: tuple


def _require(condition,message):
    if not condition:raise ValueError(message)


def _receipt(path,digest,limit=65536):
    return json.loads(floor._small(path,digest,limit),object_pairs_hook=floor._keys,
                      parse_constant=floor._reject)


def _part_hash(path):
    _require(path.suffix.lower()=='.prt' and path.is_file() and not path.is_symlink(),'需要已保存 PRT')
    h=sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(65536),b''):h.update(block)
    return h.hexdigest()


def _source(trial):
    import WorkbenchMountedContext as mounted
    import WorkbenchCsvTools as catalog
    _require(type(trial) is Trial and type(trial.operations) is tuple and trial.operations,
             '需冻结原表工序清单')
    folder=trial.folder.resolve(strict=True)
    _require(folder.parent.name=='Current' and folder.parents[1].name=='reports',
             '需原批次 Current 回执')
    piece=folder.parents[2]
    review=_receipt(piece.parents[1]/'review.json',trial.review_sha256)
    run_path=piece/'run.json'
    run=_receipt(run_path,trial.run_sha256)
    current=_receipt(folder/'current.json',trial.current_sha256)
    plan=_receipt(folder/'plan.json',trial.plan_sha256,524288)
    floor._small(piece/'plan.json',trial.plan_sha256,524288)
    _require(Path(review['receipt']).resolve(strict=True)==run_path and
             type(review['rc']) is int and review['rc']==0 and review['saved_verified'] is True and
             review['input_unchanged'] is True and review['production_release'] is False and
             review['stage']==run['stage']=='verify' and run['complete'] is True and
             run['test']['key']==piece.name and run['scope']==current['mode'] and
             run['test']['target']==plan['workbench_binding']['resources']['frame']['sha256'] and
             run['origin']==plan['config']['mcs_origin'],'保存回执或原表来源不一致')
    operations=current['operations']
    labels=current['labels']
    _require(operations==review['operations']==run['operations']==current['replay']['passed'] and
             current['replay']==run['replay'] and not current['replay']['pending'] and
             not current['replay']['transient'] and set(labels)==set(operations) and
             all(type(v) is str and v.strip() for v in labels.values()) and
             len(set(labels.values()))==len(operations) and
             tuple(n for n in operations if n in trial.operations)==trial.operations,
             '重开目标次序、标签或原验证范围不一致')
    saved=Path(run['saved_path'])
    _require(saved.is_absolute() and saved.resolve(strict=True).parent==piece and
             _part_hash(saved)==run['saved_sha256'],'已保存的源试件不符')
    floor._small(folder/'named.cls',current['named_cls_sha256'],524288)
    rows=floor.inspect_trial(folder,trial.current_sha256,trial.plan_sha256,trial.operations)
    # Reuse the same source and template byte checks as a mounted reopen.
    # The trial has no site snapshot and cannot enter mounted.verify_reopened.
    mounted._source_files(plan)
    lib=catalog.Library(plan['workbench_binding']['resources']['tool_library'])
    cutters=[]
    for row in rows:
        raw=lib.read_source(row.tool_id)
        dimensions=raw['dimensions_mm']
        cutters.append((dimensions['D'],dimensions['L'],dimensions['FL'],dimensions['R'],
                        raw['fields']['2B8']['value']))
    return _Source(tuple(operations),tuple(labels[n] for n in operations),saved,
                   run['saved_sha256'],current['named_cls_sha256'],rows,tuple(cutters))


def _same(actual,expected,field):
    _require(type(actual) in (int,float) and math.isfinite(actual) and
             math.isclose(actual,expected,rel_tol=1.e-12,abs_tol=1.e-10),'重开读数不符 '+field)


def _uid(obj):
    tag=obj.Tag
    _require(type(tag) not in (bool,float,str) and int(tag)>0,'无效原生对象标识')
    return int(tag)


def _attr(obj,key):
    return obj.GetStringUserAttribute(key,-1)


def _check_parent(op,nx,part,row,dimensions):
    parent=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
    _require(_uid(op.OwningPart)==_uid(part)==_uid(parent.OwningPart) and
             _attr(op,'XC_PARAMETRIC_BUILDER')==floor.BUILDER and
             _attr(parent,'XC_TOOL_SOURCE_ID')==row.tool_id and parent.Name==row.parent_name,
             '重开工序或父刀来源不符')
    fields={'TABLE':row.table_sha256,'TEMPLATE':row.template_sha256,'FEATURE':row.feature,
            'LINE':str(row.line),'HASH':row.row_sha256,'TOOL':row.tool_id}
    _require(all(_attr(op,'XC_CSV_'+key)==value for key,value in fields.items()),
             '重开原表行或母版身份不符')
    uf=nx.UF.UFSession.GetUFSession().Param
    def integer(tag,key):
        v=uf.AskIntValue(tag,key)
        _require(type(v) is int,'UF 整数类型不符 '+str(key))
        return v
    for obj in (op,parent):
        _require(tuple(integer(obj.Tag,k) for k in (1038,1040,1041))==row.registers,
                 '重开父刀和工序 T/H/D 不一致')
    for key,expected in zip((1000,1001,1002,1005),dimensions[:4],strict=True):
        _same(uf.AskDoubleValue(parent.Tag,key),expected,'UF'+str(key))
    _require(integer(parent.Tag,1017)==dimensions[4],'重开刀具刃数不符')
    for key in (1003,1004,1008):_same(uf.AskDoubleValue(parent.Tag,key),0.,'UF'+str(key))
    _require(integer(op.Tag,4013)==1 and integer(op.Tag,4008)==0,'主轴模式未核实')
    _same(uf.AskDoubleValue(op.Tag,4005),row.rpm,'UF4005')
    _same(uf.AskDoubleValue(op.Tag,272),row.inactive_distance_mm,'UF272 非活动距离')
    return _uid(parent)


def _check_session(part,nx,copy):
    session=nx.Session.GetSession()
    _require(session.IsBatch is True and _uid(session.Parts.Work)==_uid(part)==_uid(session.Parts.Display)
             and part.IsModified is False and part.PartUnits==nx.BasePart.Units.Millimeters
             and copy.resolve(strict=True)==Path(part.FullPath).resolve(strict=True),
             '仅允许未修改的公制批处理副本')


def _check_identity(part,nx,source,copy,before):
    import WorkbenchP4Batch as jobs
    _check_session(part,nx,copy)
    _require(copy.is_absolute() and before.is_absolute() and copy.parent==before.parent and
             not copy.samefile(source.saved) and not copy.is_symlink() and copy.stat().st_nlink==1 and
             before.name=='before.cls' and not before.is_symlink() and before.stat().st_nlink==1 and
             not (copy.parent/'after.cls').exists() and not (copy.parent/('observed_'+source.part_sha256+'.cls')).exists(),
             '需要独立重开副本和观察前导出')
    _require(_part_hash(copy)==source.part_sha256,'私有副本保存摘要不符')
    floor._small(before,source.cls_sha256,524288)
    # Re-read the live program tree. Never use creation-session tags or names
    # alone to identify an operation after reopening the part.
    ops=jobs._display_order(part,nx,list(source.operations),dict(zip(source.operations,source.labels,strict=True)))
    by_name=dict(zip(source.operations,ops,strict=True))
    parents=tuple(_check_parent(by_name[row.name],nx,part,row,dims)
                  for row,dims in zip(source.rows,source.cutters,strict=True))
    for i,row in enumerate(source.rows):
        for j in range(i):
            _require((parents[i]==parents[j])==(row.tool_id==source.rows[j].tool_id),
                     '同一刀具来源与父刀对象不一致')
    return (_uid(part),tuple(map(_uid,ops)),parents),by_name


class ReopenedReview:
    """Borrow builders from the existing, verified before-CLSF callback.

    One attempt only. An exception, duplicate or partial sequence invalidates
    the entire observation. The caller remains responsible for Destroy().
    """
    def __init__(self,part,nx,trial,*,private_part,before_cls,phase):
        _require(phase==REOPENED,'仅接受重开后、再生成前的快照')
        self._part=part
        self._nx=nx
        self._trial=trial
        self._copy=Path(private_part)
        self._before=Path(before_cls)
        self._source=_source(trial)
        self._stamp,self._by_name=self._identity()
        self._read=[]
        self._closed=False

    def _identity(self):
        return _check_identity(self._part,self._nx,self._source,self._copy,self._before)

    def observe(self,name,builder):
        _require(not self._closed,'再审已结束或失效')
        self._closed=True
        _check_session(self._part,self._nx,self._copy)
        index=len(self._read)
        _require(index<len(self._source.rows) and self._source.rows[index].name==name,
                 '重开原表工序重复、缺失或顺序错误')
        row=self._source.rows[index]
        op=builder.GetObject()
        _require(type(builder).__name__==floor.BUILDER and _uid(op)==_uid(self._by_name[name])
                 and _attr(op,'XC_PROCESS_ID')==name,'不是当前原表 503 构建器')
        _require(_check_parent(op,self._nx,self._part,row,self._source.cutters[index])==self._stamp[2][index],
                 '观察期间父刀已更换')
        # Do not reuse a 503 percent setting for an adaptive cavity or AdaptiveZig.
        mode=builder.CutPattern.CutPattern
        kinds=self._nx.CAM.CutPatternBuilder.Types
        _require(mode in (kinds.Profile,kinds.FollowPeriphery),'自适应或其他路径不在 503 再审范围')
        readback=floor.read_builder(builder,self._nx)
        floor.compare_builder(row,readback)
        _,parent,regs,pattern,depth,value,pct,feeds=readback
        rpm=builder.FeedsBuilder.SpindleRpmBuilder.Value
        toggle=builder.FeedsBuilder.SpindleRpmToggle
        drive=builder.FeedsBuilder.SpindleModeBuilder.Value
        _require(type(toggle) is int and toggle==1 and type(drive) is int and drive==0,'主轴未启用固定转速')
        _same(rpm,row.rpm,'SpindleRpmBuilder')
        _check_session(self._part,self._nx,self._copy)
        _require(_uid(builder.GetObject())==_uid(op) and
                 _uid(op.GetParent(self._nx.CAM.CAMSetup.View.MachineTool))==self._stamp[2][index],
                 '观察期间构建器目标或父刀改变')
        self._read.append(Reading(row,pattern,depth,value,pct,feeds,rpm,parent,regs))
        self._closed=False

    def finish(self):
        _require(not self._closed,'再审已结束或失效')
        self._closed=True
        _require(len(self._read)==len(self._source.rows),'缺少逐道重开读数')
        _require(_source(self._trial)==self._source and self._identity()[0]==self._stamp,
                 '观察期间来源、部件、程序顺序或父刀已改变')
        return Review(self._trial,self._source.part_sha256,self._source.cls_sha256,tuple(self._read))


def review_reopened(part,nx,trial,*,private_part,before_cls,phase):
    """Standalone callback for a host without an existing builder loop."""
    audit=ReopenedReview(part,nx,trial,private_part=private_part,before_cls=before_cls,phase=phase)
    collection=part.CAMSetup.CAMOperationCollection
    for name in trial.operations:
        builder=collection.CreateBuilder(audit._by_name[name])
        try:audit.observe(name,builder)
        finally:builder.Destroy()
    return audit.finish()
