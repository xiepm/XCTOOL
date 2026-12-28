"""Opt-in observation of the B10 planar Arc setter and its fresh-builder guard.

The controller passes its existing single-use ticket verifier *inside* the
already active web trial. Only the controller's captured stdout is used.
No changes to the stage files, the part, the motion or the trial recipe.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import math
from pathlib import Path
import re

import WorkbenchWeb as web
import WorkbenchWebLead as lead


PREFIX='XC09_ARC_OBSERVE '
FIELD='ExtendAfterArc'
STEPS=('before_write','after_write','after_validate','commit_returned','destroy_returned',
       'rebuilt_first','before_readback','readback_ok')
READS=(STEPS[0],STEPS[1],STEPS[2],STEPS[5],STEPS[6])
_scope=ContextVar('web_arc_observation',default=None)


def require(ok,reason):
    if not ok:raise ValueError('台肩开区观察 · '+reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def raw(path):
    path=Path(path)
    require(path.is_file() and path.resolve()==path and path.stat().st_size<=2_000_000,
            '不是绑定的独立小回执 '+path.name)
    return path.read_bytes()


def unique(items):
    row=dict(items)
    require(len(row)==len(items),'重复字段')
    return row


def load(path):
    return json.loads(raw(path),object_pairs_hook=unique)


def binding(pins,home):
    """Cross-check the controller's already validated offer and immutable input."""
    args=pins['argv']
    work=Path(args[5]).parent
    test=pins['test']
    target=work/'output'/test['key']/'P4_TEST.prt'
    offer=load(home/'output/lane09_claim.json')
    require(home.parent==work.parent.parent/'software' and work.parent.name=='runs'
            and re.fullmatch(r'09-batch-[0-9a-f]{12}',home.name)
            and pins['production_release'] is False and pins['entry_mode']==test['web_root_entry']==lead.ARC
            and set(test)=={'key','part','setup','web_root_entry'}
            and test['setup']==dict(machine='5',allow_flip=True) and test['setup']['allow_flip'] is True
            and len(args)==10 and args[7:]==['0','1','save-review-copy']
            and Path(args[6])==work/'output' and offer['argv']==args and Path(offer['target'])==target
            and offer['source']==pins['part_sha256'] and offer['script']==pins['script']
            and offer['manifest']==pins['manifest'] and offer['coupon']==pins['coupon_sha256']
            and load(work/'input.json')==pins and load(work/'suite.json')==[test],
            '单件授权、试算模式、来源或私有副本不一致')
    stamp=digest(raw(work/'input.json'))
    require(load(work/'lane09_start.json')==dict(mode=lead.ARC,input_sha256=stamp,
            suite_sha256=digest(raw(work/'suite.json')),production_release=False),'本次启动摘要不符')
    return dict(ticket=home.name,input_sha256=stamp),target


@contextmanager
def capture(pins,ticket,check_ticket):
    """Called only by the reviewed, scheduled entry, never by plan or preview."""
    owner=web._root.get()
    require(_scope.get() is None and type(owner) is lead.Trial and owner.mode==lead.ARC
            and owner.job is None and not owner.events and not web._trial.get() and web._pattern.get() is None,
            '需要单次新开区圆弧试算')
    home=Path(check_ticket(ticket,pins))
    require(home.name==ticket and re.fullmatch(r'09-batch-[0-9a-f]{12}',ticket),'非本次调度')
    common,target=binding(pins,home)
    require(not target.exists() and pins['modules'].get('WorkbenchWebObserve')==digest(raw(Path(__file__).resolve())),
            '必须在试件打开前显式启用本版观察')
    token=_scope.set((owner,common,target))
    try:yield
    finally:_scope.reset(token)


def begin(request,plan,part,op,nx,limits):
    """Return None without native property access outside the authorized context."""
    scope=_scope.get()
    if scope is None:return None
    owner,common,target=scope
    require(owner is web._root.get() is request.owner and owner.mode==plan.mode==lead.ARC
            and owner.events and owner.events[-1]['name']==request.name==web.END[plan.axis]
            and tuple(request.axis)==plan.axis and limits==(3.,3.)
            and Path(part.FullPath).resolve()==target and not target.is_symlink()
            and nx.Session.GetSession().IsBatch is True,'工序、试件或试算作用域错位')
    return _Watch(dict(common,name=request.name,expected_mm=plan.length(max(limits)),
                       operation=int(op.Tag),part=int(part.Tag)),nx,part,op)


def _number(value):
    if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('非有限数值')
    return value


def _enum(value):
    # NX 2412 enum objects expose their underlying number through str().
    return int(str(value))


class _Watch:
    def __init__(self,identity,nx,part,op):
        self.identity=identity
        self.nx=nx
        self.part=part
        self.op=op
        self.seq=0

    def emit(self,stage,**data):
        self.seq+=1
        try:
            line=dict(self.identity,seq=self.seq,stage=stage,**data)
            print(PREFIX+json.dumps(line,ensure_ascii=True,allow_nan=False,separators=(',',':')),flush=True)
        except Exception:
            # A closed stream must never replace an original NX exception.
            # Missing sequence numbers or missing observations are inconclusive.
            return

    def sample(self,stage,b):
        """Read the target first. No setters or expression APIs in this path."""
        data={}
        try:
            n=b.NonCuttingBuilder
            e=n.EngageOpenAreaBuilder
            field=e.ExtendAfterArc
            data['value']=_number(field.Value)
            data['intent']=_enum(field.Intent)
            data['inherited']=field.InheritanceStatus
            data['field']=FIELD
            data['native_type']=type(field).__name__
            data['mode']=_enum(e.EngRetType)
            data['minimum']=_enum(e.MinimumClearance)
            data['initial']=_enum(n.EngageInitialOpenBuilder.EngRetType)
            data['retract']=_enum(n.RetractAreaBuilder.EngRetType)
            data['arc_angle']=_number(e.ArcAngle)
            data['start_at_center']=e.StartAtArcCenter
            unit=self.part.PartUnits
            data['part_units_raw']=str(unit)
            data['part_mm']=unit==self.nx.BasePart.Units.Millimeters
            data['builder_tag']=int(b.Tag)
            data['open_tag']=int(e.Tag)
            data['field_tag']=int(field.Tag)
            data['edited_tag']=int(b.GetObject().Tag)
            data['part_tag']=int(self.op.OwningPart.Tag)
            data['op_name']=self.op.Name
            data['op_tag']=int(self.op.Tag)
        except Exception as exc:
            data['unread']=type(exc).__name__
        self.emit(stage,**data)

    def commit(self,core,b):
        """Exactly one Validate/Commit pair as in auto_cam._commit, with a read between.

        Do not read the committed object through this builder again. Its
        destruction remains owned by auto_cam._builder's original finally.
        """
        try:ok=b.Validate()
        except Exception:
            self.emit('validate_raised')
            raise
        if not ok:
            self.emit('validate_false')
            raise core.Unsupported(type(b).__name__+'.Validate() returned false')
        self.sample('after_validate',b)
        try:b.Commit()
        except Exception:
            self.emit('commit_raised')
            raise
        self.emit('commit_returned')


def _cause(error):
    """Keep the initial native exception separate from rollback and journal errors."""
    import ast
    lines=[s for s in error.splitlines() if s and not s[0].isspace()]
    first=next((s for s in lines if not s.startswith(('Traceback ','The above exception','During handling'))),'')
    match=re.fullmatch(r'(?:[\w.]+\.)?Unsupported: Length parameter ExtendAfterArc: actual=(\{.{1,750}\}) '
                       r'expected_mm=([0-9]+(?:\.[0-9]+)?) intent=PartUnits',first)
    cause=dict(primary=first,rollback=lines[-1] if lines else '',readback=None)
    if match:
        try:
            actual=ast.literal_eval(match[1])
            if (type(actual) is dict and all(type(v) in (str,float,int,bool,type(None)) for v in actual.values())
                    and type(actual.get('value')) in (int,float)):
                cause['readback']=dict(expected_mm=_number(float(match[2])),actual=actual)
        except (SyntaxError,ValueError,RecursionError):pass
    return cause


def _positive(v):
    return type(v) is int and v>0


def examine(rows,common,name,part,expected,*,failure=None):
    """Diagnose one operation. A missing phase must not be crossed by interpolation."""
    pending=[]
    report=dict(name=name,records=rows,pending=pending,window=None,field_active=None,active_motion=None)
    stages=STEPS[:-1] if failure else STEPS
    if [v.get('stage') for v in rows]!=list(stages):
        pending.append('阶段缺失、重复、异常中止或次序变化')
    if not rows:return report
    tag=rows[0].get('operation')
    by_stage={}
    for i,row in enumerate(rows,1):
        step=row.get('stage')
        if (not _positive(row.get('seq')) or row['seq']!=i or not _positive(tag)
                or not _positive(row.get('operation')) or not _positive(row.get('part'))
                or row.get('operation')!=tag or row.get('name')!=name or row.get('part')!=part
                or row.get('expected_mm')!=expected or not _positive(part)
                or any(row.get(k)!=v for k,v in common.items())):
            pending.append(str(step)+' 运行来源、工序或请求不一致')
        if step not in READS:continue
        mode=row.get('mode')
        mode_selected=None if type(mode) is not int or mode in (0,1,2) else mode==7
        by_stage[step]=row
        report.setdefault('selected_by_mode',{})[step]=mode_selected
        if ('unread' in row or row.get('field')!=FIELD or row.get('native_type')!='InheritableToolDepBuilder'
                or not all(_positive(row.get(k)) for k in ('edited_tag','op_tag','part_tag'))
                or row.get('op_name')!=name or row.get('part_tag')!=part
                or row.get('edited_tag')!=tag or row.get('op_tag')!=tag):
            pending.append(step+' 对象、被编辑工序或字段类型未绑定')
        if (not all(type(row.get(k)) is int for k in ('minimum','initial','retract'))
                or mode_selected is not True or row.get('minimum')!=(1 if step=='before_write' else 2)
                or row.get('initial')!=0 or row.get('retract')!=2 or row.get('arc_angle')!=90.
                or row.get('start_at_center') is not False):
            pending.append(step+' 非指定开区圆弧或关联设置变化')
        if (type(row.get('intent')) is not int or row['intent']!=0 or row.get('part_mm') is not True
                or not row.get('part_units_raw') or row.get('inherited') is not False):
            pending.append(step+' 继承或单位待核')
        if type(row.get('value')) not in (float,int) or not math.isfinite(row['value']):
            pending.append(step+' 缺少有限原始值')
    if pending:return report
    if len({v['part_units_raw'] for v in by_stage.values()})!=1:pending.append('原始部件单位前后不一致')
    for key in ('builder_tag','open_tag','field_tag'):
        for group in (READS[:3],READS[3:]):
            tags=[by_stage[s].get(key) for s in group]
            if not all(_positive(v) and v==tags[0] for v in tags):pending.append(key+' 在同一构造器中未稳定绑定')
    if by_stage['before_write']['value']!=0. or by_stage['after_write']['value']!=expected:
        pending.append('初值或写后即时值不符')
    series=[(s,by_stage[s]['value']) for s in READS[1:]]
    if failure:
        actual=failure['actual']
        if (failure['expected_mm']!=expected or actual.get('required_units')!='mm' or actual.get('intent')!='0'
                or actual.get('inherited') is not False or actual.get('native_type')!='InheritableToolDepBuilder'
                or actual.get('value')==expected):
            pending.append('原生拒绝未证实同一毫米请求与显式长度异常')
        series.append(('native_guard',actual.get('value')))
    if pending:return report
    # Bound the first observed change. Neither marker reads a post-Commit builder.
    for (start,a),(stop,b) in zip(series,series[1:]):
        if a!=b:
            report['window']=[start,stop]
            pending.append('观察值在 '+start+' 与 '+stop+' 之间首次变化，尚不能认定原因')
            break
    return report


def _context(work,dest,report,ticket):
    pins=load(work/'input.json')
    gate=load(work/'review.json')
    diag=load(work/'lane09_result.json')
    run=load(dest/'run.json')
    test=run['test']
    require(Path(gate['receipt'])==dest/'run.json' and run['stage']==gate['stage']
            and gate['input_unchanged'] is diag['input_unchanged'] is True
            and gate['production_release'] is diag['production_release'] is False
            and run['part_sha256']==pins['part_sha256'] and pins['test']==test
            and test['key']==dest.name and test['web_root_entry']==diag['mode']==lead.ARC
            and diag['input_sha256']==digest(raw(work/'input.json'))
            and diag['suite_sha256']==digest(raw(work/'suite.json')),'批次来源或试算模式不一致')
    if diag.get('partial_files'):
        require(diag['partial_files']['run.json']==report['run_sha256'],'失败回执摘要变化')
    else:
        require(diag['run_sha256']==report['run_sha256']
                and gate['lane09_sha256']==digest(raw(work/'lane09_result.json')),'保存回执摘要变化')
    report.update(outer_error=gate.get('diagnostic_error') or gate.get('error'),
                  scope_closed=diag.get('scope_closed'),saved_verified=gate['saved_verified'],events=diag['events'])
    if not ticket:
        report['pending'].append('未指定单号，仅显示原工序异常')
        return
    require(re.fullmatch(r'09-batch-[0-9a-f]{12}',ticket),'单号格式不符')
    home=work.parent.parent/'software'/ticket
    common,target=binding(pins,home)
    dispatch=load(home/'output/lane09_dispatch.json')
    req=load(home/'request.json')
    require(req['id']==dispatch['ticket']==ticket and req['lane']=='09' and req['production_release'] is False
            and req['mode']=='batch' and req['software']=='NX2412' and req['target']==str(target)
            and dispatch['rc']==gate['rc'] and dispatch['saved_verified'] is gate['saved_verified']
            and Path(dispatch['review'])==work/'review.json','单次调度不符')
    source=raw(home/'output/nx.log')
    report['log_sha256']=digest(source)
    records=[json.loads(line[len(PREFIX):],object_pairs_hook=unique) for line in source.splitlines()
             if line.startswith(PREFIX.encode('ascii'))]
    report['records']=records
    if not records:
        report['pending'].append('本批没有阶段读数，不能推断丢失发生在哪一步')
        return
    stamp=pins['modules']['WorkbenchWebObserve']
    require(re.fullmatch(r'[a-f0-9]{64}',stamp) and
            source.count(('XC09_MODULE WorkbenchWebObserve '+stamp).encode('ascii'))==1,
            '未核实本次观察模块')
    require(diag['scope_closed'] is True and diag['close']=='coupon_closed','试算尚未清理或工程关闭未确认')
    batch,=(dest/'reports/Current').glob('*/stages.json')
    state=load(batch)
    plan=load(batch.parent/'plan.json')
    if diag.get('partial_files'):
        for path in (batch,batch.parent/'plan.json'):
            key=path.relative_to(dest).as_posix()
            require(digest(raw(path))==diag['partial_files'][key],'现场证据摘要变化 '+key)
    geo=plan['analysis']
    job=state['multiside']
    faces={v['tag']:v for v in geo['faces']}
    roots=lead._roots(job)
    entered=[v[0] for v in diag['events'] if v[0] in roots]
    require(entered and entered==roots[:len(entered)] and all(type(row) is dict for row in records)
            and all(v[1]==lead._region(v[0],lead.ARC) for v in diag['events'] if v[0] in roots)
            and [row['name'] for k,row in enumerate(records) if not k or records[k-1]['name']!=row['name']]==entered,
            '阶段分组与实际双肩回调不符')
    failed=report['cause']['readback']
    if failed:
        require(state.get('attempting')==entered[-1] and gate['saved_verified'] is False
                and run['complete'] is False and diag['diagnostic_complete'] is False,
                '原生拒绝与尝试中的根边或保存状态不一致')
    for name in entered:
        g=lead.geometry(job,name,lead.ARC,plan['config'],faces,geo['bounds'],list(web.shoulders(geo)))
        rows=[v for v in records if v['name']==name]
        report['operations'][name]=examine(rows,common,name,geo['part_tag'],g.length(3.),
                                           failure=failed if name==entered[-1] else None)


def diagnose(path,ticket=None):
    """Read run.json first. An outer error or missing side record must not hide it."""
    p=Path(path).absolute()
    if p.name=='run.json':dest=p.parent
    else:
        work=p.parent if p.name=='review.json' else p
        receipt,=(work/'output').glob('*/run.json')
        dest=receipt.parent
    path=dest/'run.json'
    run=load(path)
    error=run.get('error') or ''
    report=dict(status='REVIEW',production_release=False,run_sha256=digest(raw(path)),
                stage=run.get('stage'),run_error=error,cause=_cause(error),operations={},pending=[])
    if error or run.get('complete') is not True:report['pending'].append('原生生成未完成')
    try:_context(dest.parent.parent,dest,report,ticket)
    except (OSError,KeyError,ValueError,TypeError,AttributeError,IndexError,ArithmeticError) as exc:
        report['pending'].append('同批诊断证据未完整绑定 '+str(exc))
    return report


def main(argv=None):
    import argparse
    import sys
    cli=argparse.ArgumentParser(description='只读查看双肩 Arc 提交前后原始值，永不放行。')
    cli.add_argument('path',type=Path)
    cli.add_argument('--ticket')
    cli.add_argument('--json',action='store_true')
    args=cli.parse_args(argv)
    try:
        report=diagnose(args.path,args.ticket)
        if args.json:print(json.dumps(report,ensure_ascii=False,allow_nan=False))
        else:
            print('REVIEW',report['stage'],report['run_sha256'])
            print('原生异常',report['cause']['primary'] or '未取得')
            print('回退末行',report['cause']['rollback'] or '未取得')
            print('外层记录',(report.get('outer_error') or '未取得').strip().splitlines()[-1])
            for name,op in report['operations'].items():
                print(name,'首个变化区间',op['window'],'字段是否实际参与运动待核')
                for row in op['records']:
                    if row['stage'] in READS:
                        print(row['stage'],'值',row.get('value'),'Intent',row.get('intent'),
                              '继承',row.get('inherited'),'开区模式',row.get('mode'),
                              '最小净空模式',row.get('minimum'),'被编辑工序',row.get('edited_tag'))
                    else:print(row['stage'])
                for note in op['pending']:print(note)
            for note in report['pending']:print(note)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        print('无法读取原始运行回执 '+str(exc),file=sys.stderr)
        return 2
    return 1


if __name__=='__main__':
    raise SystemExit(main())
