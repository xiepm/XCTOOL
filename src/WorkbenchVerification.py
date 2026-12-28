"""NX native checks. Observation results never imply fixture or machine certification."""
import time, sys
from pathlib import Path

BRIDGE=Path(__file__).resolve().parent/'optional_bridge'
def verdict(rows, *, require_holder=False):
    """Summarize the native counters only. Full holder receipts also need scope and a log."""
    if not rows:return 'NOT_RUN'
    if any(x.get('status')=='ERROR' for x in rows):return 'ERROR'
    counters=('gouges','holder_collisions')
    if any(x.get('native_status') in ('3','Gouges') or x.get('points') or x.get('holder_points')
           or any(type(x.get(k)) is int and x[k]>0 for k in counters) for x in rows):return 'ISSUES'
    if any(x.get('completed') is not True or x.get('native_status') not in ('1','Checked')
           or x.get('status','OBSERVED')!='OBSERVED' or x.get('error') or x.get('path_unchanged',True) is not True
           or any(type(x.get(k)) is not int or x[k]!=0 for k in counters) for x in rows):return 'INCOMPLETE'
    for row in rows:
        diagnostic=row.get('diagnostics')
        if (not isinstance(diagnostic,dict) or diagnostic.get('status')!='OBSERVED_NO_DIAGNOSTIC'
                or diagnostic.get('codes',[])!=[] or diagnostic.get('execution_observed',True) is not True):
            return 'REVIEW_REQUIRED'
        if require_holder or 'check_scope' in row or 'status' in row:
            from xc_assembly_binding import holder_observed
            if not holder_observed(row):return 'REVIEW_REQUIRED'
    return 'CHECKED_NO_GOUGES'

def run(part,setup,ops,nx,*,fixture_checks=None):
    from WorkbenchInterference import envelope_status, transitions
    ops=list(ops)
    rows=[]
    result=dict(schema='xcwb.native_verification/1.0',time=time.time(),part=str(part.FullPath),
        gouge=dict(status='NOT_RUN',operations=rows),material_removal=dict(status='NOT_RUN'),
        machine_collision=dict(status='NOT_RUN'),production_release=False)
    for op in ops:
        row=dict(name=op.Name,tag=int(op.Tag));rows.append(row)
        try:
            import WorkbenchGouge
            row.update(WorkbenchGouge.review_operation(setup,op,nx,fixture_checks=fixture_checks))
        except Exception as exc:row.update(status='ERROR',error=str(exc))
    result['gouge']['status']=verdict(rows,require_holder=True)
    result['fixture_envelope_status']=envelope_status(rows)
    result['fixture_transitions']=transitions(rows)
    policies=[r.get('stock_policy',{}) for r in rows]
    automatic=sum(x.get('mode')=='operation_stock' for x in policies)
    explicit=sum(x.get('mode')=='finished_part_zero_stock' for x in policies)
    result['gouge']['protected_stock_mm']=0.0 if rows and explicit==len(rows) else None
    result['gouge']['stock_modes']=dict(operation_stock=automatic,finished_part_zero_stock=explicit,
                                      unobserved=len(rows)-automatic-explicit)
    result['gouge']['nonuniform_allowances_verified']=False
    result['gouge']['holder_check_requested']=any(
        isinstance(r.get('check_scope'),dict) and r['check_scope'].get('holder_requested') is True for r in rows)
    result['gouge']['holder_coverage']='UNKNOWN'
    try:
        if not (BRIDGE/'nx_remote_ops.py').is_file():
            result['machine_collision']=dict(status='BLOCKED',blockers=['machine_model_and_setup_not_verified'])
            return result
        if str(BRIDGE) not in sys.path:sys.path.append(str(BRIDGE))
        import nx_remote_ops as bridge
        ready=bridge._machine_simulation_readiness(dict(operation_names=[o.Name for o in ops],
            required_axes=['X','Y','Z'],require_axis_limits=True,require_tool_geometry=True,
            require_shank_geometry=True,require_holder_geometry=True,require_fixture_geometry=True))
        result['readiness']=ready
        blockers=ready.get('blockers')
        if not isinstance(blockers,list) or (not blockers and ready.get('ready') is not True):
            blockers=['machine_model_and_setup_not_verified']
        result['machine_collision']=dict(status='BLOCKED' if blockers else 'NOT_RUN',blockers=blockers)
        if 'tool_holder_geometry_missing' in blockers:
            result['gouge']['holder_coverage']='MISSING_GEOMETRY'
        elif not blockers and ready.get('ready') is True and rows:
            result['gouge']['holder_coverage']='DEFINED_GEOMETRY_ONLY'
    except Exception as exc:
        result['machine_collision']=dict(status='ERROR',error=str(exc))
        result['gouge']['holder_coverage']='UNKNOWN'
    return result

def lines(result):
    g=result['gouge'];rows=g['operations']
    labels={'CHECKED_NO_GOUGES':'已检查，未发现过切','REVIEW_REQUIRED':'原生检查有警告或覆盖未确认','ISSUES':'发现问题','ERROR':'执行出错','INCOMPLETE':'未全部完成','NOT_RUN':'未运行'}
    out=['NX 原生过切：'+labels[g['status']]+' · %d 道'%len(rows)]
    if g.get('stock_modes'):
        counts=g['stock_modes']
        out.append('按工序余量检查 %d 道 · 按成品零余量检查 %d 道'%(counts['operation_stock'],counts['finished_part_zero_stock']))
        mixed=[r['name'] for r in rows if r.get('stock_policy',{}).get('reason')=='unequal_stock']
        if mixed:out.append('侧壁与底面余量不同，仅检查成品过切，分项留量待复核 · '+'、'.join(mixed))
    for r in rows:
        if (r.get('gouges') or r.get('holder_collisions') or r.get('points') or r.get('holder_points')
                or r.get('status') in ('ERROR','SKIPPED_INVALID_PATH')
                or any(type(r.get(k)) is not int for k in ('gouges','holder_collisions'))):
            out.append('%s · 过切 %s / 刀柄干涉 %s%s'%(r['name'],r.get('gouges','未知'),r.get('holder_collisions','未知'),' · '+r['error'] if r.get('error') else ''))
    diagnostic_labels={
        'GEOMETRY_CREATION_WARNING':'检查几何与工序设置存在警告',
        'FEATURE_BOX_FAILED':'检查几何包围盒生成失败',
        'DEGENERATE_TRIANGLES':'检查网格含退化面',
        'MODULE_NOT_LOADED':'检查模块未加载',
        'NATIVE_DIALOG':'出现确认弹窗，本次完成情况需核对',
        'NATIVE_DIAGNOSTIC':'原生检查报告警告或错误',
        'EXECUTION_NOT_OBSERVED':'未观察到本次检查完成',
        'INCOMPLETE_LOG_INTERVAL':'未获得本次完整检查日志'}
    for r in rows:
        diagnostic=r.get('diagnostics') if isinstance(r.get('diagnostics'),dict) else {}
        if r.get('path_unchanged') is False:
            out.append(r['name']+' · 检查前后的刀路状态或长度不一致，需重新核对')
        if (r.get('points') and r.get('gouges')==0) or (r.get('holder_points') and r.get('holder_collisions')==0):
            out.append(r['name']+' · 原生检查返回的问题点与零计数矛盾')
        if diagnostic.get('status')!='OBSERVED_NO_DIAGNOSTIC' and r.get('status')=='OBSERVED':
            codes=diagnostic.get('codes') or []
            if len(codes)>1:codes=[code for code in codes if code!='NATIVE_DIAGNOSTIC']
            out.append(r['name']+' · '+('；'.join(diagnostic_labels.get(code,code) for code in codes) or '未获得本次完整日志'))
    holder=g.get('holder_coverage')
    if not g.get('holder_check_requested'):out.append('刀柄检查未请求或请求记录缺失')
    out.append({'MISSING_GEOMETRY':'缺少刀柄几何，零计数不作为通过',
                'DEFINED_GEOMETRY_ONLY':'刀柄检查仅覆盖已定义几何，装夹实测未核验'}.get(holder,
                '刀柄几何覆盖待核，零计数不作为通过'))
    from WorkbenchInterference import summary
    out.extend(summary(rows))
    out+=['材料去除：使用“运行材料去除”按钮，结果单独记录；本次检查不执行残料分析',
          '整机碰撞：'+('缺少机床/轴限/夹具等数据，未运行' if result['machine_collision']['status']=='BLOCKED' else '未运行；须单独执行机床仿真')]
    return out
