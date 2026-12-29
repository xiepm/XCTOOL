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

# Each snapshot is local to the selected operation, immediately outside the
# GougeCheck log interval. A selected body is not proof the solver processed it.
_COVERAGE_REASONS={
    'HOLDER_NOT_REQUESTED':'未请求刀柄检查',
    'HOLDER_CHECK_UNOBSERVED':'本次刀柄检查执行证据不足',
    'TOOL_PARENT_UNREADABLE':'无法确认父刀',
    'TOOL_PARENT_CHANGED':'检查前后父刀改变',
    'HOLDER_GEOMETRY_MISSING':'刀柄截面为空',
    'HOLDER_GEOMETRY_UNREADABLE':'刀柄几何未完整读回',
    'HOLDER_GEOMETRY_CHANGED':'检查前后刀柄几何改变',
    'NO_DIRECT_CHECK_GEOMETRY':'工序未提供检查体接口，需另核独立回放',
    'CHECK_GEOMETRY_MISSING':'工序未直接选择夹具检查体',
    'CHECK_GEOMETRY_UNREADABLE':'无法核实工序检查体',
    'CHECK_GEOMETRY_CHANGED':'检查前后工件或检查体选择改变',
    'PARENT_CHECK_ONLY':'仅在几何父组读到检查体，工序使用情况未核实',
    'PARENT_REFERENCE_ONLY':'几何父组仅有虚拟参考支承',
    'PARENT_CHECK_CHANGED':'检查前后几何父组或其检查体改变',
    'REFERENCE_ONLY':'检查体仅有虚拟参考支承',
    'PHYSICAL_FIXTURE_UNVERIFIED':'已选检查体与实物夹具的对应关系未核实',
    'ENVELOPE_BINDING_MISMATCH':'检查对象与包络回执不一致',
}
_REFERENCE_NAMES=('XC_VIRTUAL_TEST_PLATE','XC_TEMP_DIRECTION_CHECK','XC_LANE05_ARC_CONTROL')


def _holder_profile(builder,capture):
    holder=builder.HolderSectionBuilder
    n=holder.NumberOfSections
    if type(n) is not int or n<0:
        return None
    if not n:
        return ()
    offset=holder.TlHolderOffsetBuilder
    value,=capture._numeric([offset.Value],1,'INVALID_OFFSET')
    if offset.InheritanceStatus is not False or value<0:
        return None
    sections=[]
    for i in range(n):
        dims=capture._numeric(holder.GetAllParameters(holder.GetSection(i)),5,'INVALID_SECTION')
        lower,length,_,upper,radius=dims
        if min(lower,length,upper)<=0 or radius<0:
            return None
        sections.append(dims)
    return (value,tuple(sections)) if n==holder.NumberOfSections else None


def _check_selection(builder,part,nx,capture):
    # Only direct selection, including hidden solids. Empty and unreadable
    # are distinct. Never substitute all work-part bodies or an inherited list.
    guards={}
    geometry=builder.CheckGeometry
    if geometry is None:
        return False  # Some planar builders expose only a boundary.
    for group in geometry.GeometryList.GetContents():
        if group.CustomStock is not False or group.CustomPartOffset is not False:
            return None
        for body in group.GetItems():
            tag=capture._native_body(part,body,nx)
            if tag in guards:
                return None
            guards[tag]=body.Name
    if not guards:
        return ()
    work=tuple(capture._native_body(part,obj,nx) for obj in capture._selection(builder.PartGeometry))
    if guards.keys().isdisjoint(work):
        return work,tuple(sorted(guards.items()))


def _read_selection(builder,part,nx,capture):
    try:
        return _check_selection(builder,part,nx,capture)
    finally:
        builder.Destroy()


_NO_SNAPSHOT=(None,)*5


def _snapshot(part,setup,op,nx,op_tag):
    try:
        import WorkbenchFixtureCapture as capture
        tag=capture._tag
        if (tag(part.CAMSetup)!=tag(setup) or tag(op.OwningPart)!=tag(part)
                or tag(op)!=op_tag or not op.AskPathExists()):
            return _NO_SNAPSHOT
    except Exception:
        return _NO_SNAPSHOT
    tool_tag=profile=selection=None
    try:
        tool=op.GetParent(nx.CAM.CAMSetup.View.MachineTool)
        if isinstance(tool,nx.CAM.Tool) and tag(tool.OwningPart)==tag(part):
            tool_tag=tag(tool)
            builder=setup.CAMGroupCollection.CreateNcgroupBuilder(tool)
            try:
                profile=_holder_profile(builder,capture)
            finally:
                builder.Destroy()
    except Exception:
        profile=None
    try:
        selection=_read_selection(setup.CAMOperationCollection.CreateBuilder(op),part,nx,capture)
    except Exception:
        selection=None
    # A drilling group can carry checks of its own. This is neither the
    # operation list nor the separate QC replay used by some planar paths.
    parent_tag=parent_checks=None
    try:
        parent=op.GetParent(nx.CAM.CAMSetup.View.Geometry)
        if tag(parent.OwningPart)==tag(part):
            parent_tag=tag(parent)
            if not selection:
                builder=setup.CAMGroupCollection.CreateNcgroupBuilder(parent)
                parent_checks=_read_selection(builder,part,nx,capture)
                if parent_checks is False:
                    parent_checks=None
    except Exception:
        parent_checks=None
    return tool_tag,profile,selection,parent_tag,parent_checks


def _coverage(row,before,after):
    tool,profile,selection,parent,parent_checks=before
    new_tool,new_profile,new_selection,new_parent,new_checks=after
    scope=row.get('check_scope')
    observed=False
    if row.get('path_unchanged') is True:
        from xc_assembly_binding import holder_observed
        observed=holder_observed(row)
    reasons=[]
    if isinstance(scope,dict) and scope.get('holder_requested') is False:
        reasons.append('HOLDER_NOT_REQUESTED')
    elif not observed:
        reasons.append('HOLDER_CHECK_UNOBSERVED')
    count=tags=None
    if tool is None or new_tool is None:
        reasons.append('TOOL_PARENT_UNREADABLE')
        tool=None
    elif tool!=new_tool:
        reasons.append('TOOL_PARENT_CHANGED')
        tool=None
    elif profile is None or new_profile is None:
        reasons.append('HOLDER_GEOMETRY_UNREADABLE')
    elif profile!=new_profile:
        reasons.append('HOLDER_GEOMETRY_CHANGED')
    elif not profile:
        count=0
        reasons.append('HOLDER_GEOMETRY_MISSING')
    else:
        count=len(profile[1])
    parent_tags=None
    if parent!=new_parent:
        reasons.append('CHECK_GEOMETRY_UNREADABLE' if None in (parent,new_parent) else 'PARENT_CHECK_CHANGED')
        parent=None
    elif selection is None or new_selection is None:
        reasons.append('CHECK_GEOMETRY_UNREADABLE')
    elif selection!=new_selection:
        reasons.append('CHECK_GEOMETRY_CHANGED')
    elif selection is False:
        reasons.append('NO_DIRECT_CHECK_GEOMETRY')
    elif not selection:
        tags=[]
        reasons.append('CHECK_GEOMETRY_MISSING')
    else:
        _,guards=selection
        tags=[tag for tag,name in guards]
        reasons.append('REFERENCE_ONLY' if all(name in _REFERENCE_NAMES for tag,name in guards)
                       else 'PHYSICAL_FIXTURE_UNVERIFIED')
    if parent is not None and parent_checks is not None and new_checks is not None:
        if parent_checks!=new_checks:
            reasons.append('PARENT_CHECK_CHANGED')
        elif parent_checks:
            parent_tags=[tag for tag,name in parent_checks[1]]
            reasons.append('PARENT_REFERENCE_ONLY' if all(name in _REFERENCE_NAMES for tag,name in parent_checks[1])
                           else 'PARENT_CHECK_ONLY')
        else:
            parent_tags=[]
    finding=row.get('fixture_envelope') or {}
    try:
        if ((tool and finding.get('tool_tag',tool)!=tool)
                or (parent and finding.get('geometry_tag',parent)!=parent)
                or (tags and 'guards' in finding and tags!=sorted(g['tag'] for g in finding['guards']))
                or (tags and 'part_tags' in finding and list(selection[0])!=sorted(finding['part_tags']))):
            reasons.append('ENVELOPE_BINDING_MISMATCH')
    except (AttributeError,KeyError,TypeError,ValueError):
        reasons.append('ENVELOPE_BINDING_MISMATCH')
    return dict(status='REVIEW_REQUIRED',holder_check_observed=observed,tool_tag=tool,
                holder_sections=count,check_body_tags=tags,geometry_parent_tag=parent,
                parent_check_body_tags=parent_tags,review_reasons=reasons)


def run(part,setup,ops,nx,*,fixture_checks=None):
    from WorkbenchInterference import envelope_status, transitions
    ops=list(ops)
    rows=[]
    result=dict(schema='xcwb.native_verification/1.0',time=time.time(),part=str(part.FullPath),
        gouge=dict(status='NOT_RUN',operations=rows),material_removal=dict(status='NOT_RUN'),
        machine_collision=dict(status='NOT_RUN'),production_release=False)
    for op in ops:
        row=dict(name=op.Name,tag=int(op.Tag));rows.append(row)
        before=_snapshot(part,setup,op,nx,row['tag'])
        try:
            import WorkbenchGouge
            row.update(WorkbenchGouge.review_operation(setup,op,nx,fixture_checks=fixture_checks))
        except Exception as exc:row.update(status='ERROR',error=str(exc))
        after=_snapshot(part,setup,op,nx,row['tag']) if row.get('status')=='OBSERVED' else _NO_SNAPSHOT
        row['geometry_coverage']=_coverage(row,before,after)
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
    missing=any(r['geometry_coverage']['holder_sections']==0 for r in rows)
    result['gouge']['holder_coverage']='MISSING_GEOMETRY' if missing else 'UNKNOWN'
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
        elif not missing and not blockers and ready.get('ready') is True and rows:
            # Preserve bridge-only readiness without a native setup. In a live
            # setup it cannot fill a missing or unstable tool readback.
            if setup is None or all(r['geometry_coverage']['holder_sections'] for r in rows):
                result['gouge']['holder_coverage']='DEFINED_GEOMETRY_ONLY'
    except Exception as exc:
        result['machine_collision']=dict(status='ERROR',error=str(exc))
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
    for row in rows:
        coverage=row.get('geometry_coverage') or {}
        reasons=coverage.get('review_reasons')
        if reasons:
            count=coverage.get('holder_sections')
            detail=' · 刀柄回读 %d 段'%count if count else ''
            out.append('%s [Tag %s]%s · 待核 · %s'%(row['name'],row['tag'],detail,
                '，'.join(_COVERAGE_REASONS.get(code,code) for code in reasons)))
    from WorkbenchInterference import summary
    out.extend(summary(rows))
    out+=['材料去除：使用“运行材料去除”按钮，结果单独记录；本次检查不执行残料分析',
          '整机碰撞：'+('缺少机床/轴限/夹具等数据，未运行' if result['machine_collision']['status']=='BLOCKED' else '未运行；须单独执行机床仿真')]
    return out
