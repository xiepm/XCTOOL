"""Whole-part sequential NX IPW, using the existing P08 mesh reader.

No quality or machine-collision acceptance follows from a material mesh.
The temporary non-cutting checkpoint is always removed from the CAM program.
"""
import copy
import hashlib
import json
import shutil
import sys
import time
import traceback
from pathlib import Path

PROFILE = dict(ipw=dict(needle_count=1500, chordal_tolerance_mm=.001,
                       model_refinement=True, max_polygons=3000000),
               resource_budget=dict(maximum_vertices_per_facet=256,
                                    maximum_accounted_bytes=900000000))


def relief_profile():
    """Uniform native model for indexed reliefs, independent of session defaults."""
    p = copy.deepcopy(PROFILE)
    p['ipw'].update(needle_count=1500, chordal_tolerance_mm=.0005, model_refinement=False)
    return p


def relief_preferences():
    _, preferences = _runtime()
    return preferences(dict(execution=dict(numerical_profile=relief_profile())))


def _runtime():
    from WorkbenchPaths import P08
    candidates = [P08]
    root = next((p for p in candidates if (p/'nx_dataset_bridge/nx_compiler/ipw_stream.py').is_file()), None)
    if root is None:
        raise RuntimeError('P08 IPW reader is not installed')
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from nx_dataset_bridge.nx_compiler.ipw_stream import native
    from nx_dataset_bridge.phase3_runtime import ipw_preferences
    return native, ipw_preferences


def valid_path(op):
    return (op.AskPathExists() and str(op.GetStatus()).split('.')[-1] in
            ('0', '1', '4', 'Complete', 'Repost', 'Approved') and
            op.GetToolpathCuttingLength() > 0)


def run(part, setup, ops, nx, session, folder, *, profile=None):
    """Requires exact whole-part ordered operations; does not save the user's PRT."""
    profile = copy.deepcopy(PROFILE if profile is None else profile)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    receipt = folder/'material.json'
    r = dict(schema='xcwb.material_removal/1.0', status='RUNNING',
             part=str(part.FullPath), part_tag=int(part.Tag),
             operations=[], profile=profile,
             mesh=None, checkpoint_removed=False, production_release=False,
             cache_reset=dict(status='NOT_RUN',api='NXOpen.CAM.CAMSetup.Delete3dWorkpieces',paths_unchanged=False),
             residual_assessment='NOT_RUN', holder_collision='NOT_RUN',
             machine_collision='NOT_RUN', part_saved=False)
    checkpoint = None

    def flush():
        tmp = receipt.with_suffix('.tmp')
        tmp.write_text(json.dumps(r, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        tmp.replace(receipt)

    try:
        tags = [int(o.Tag) for o in ops]
        current = {int(o.Tag) for o in setup.CAMOperationCollection}
        if not tags or len(set(tags)) != len(tags) or set(tags) != current:
            raise ValueError('材料去除要求接入当前完整工序；不能忽略其他上游加工')
        if not all(valid_path(o) for o in ops):
            raise ValueError('存在无效刀路，请先更新刀路并读取工序')
        native, preferences = _runtime()
        flush()
        with preferences(dict(execution=dict(numerical_profile=profile))) as used:
            r['preferences'] = used
            def path_signature():
                return [(int(o.Tag),str(o.GetStatus()),bool(o.AskPathExists()),
                         float(o.GetToolpathLength()),float(o.GetToolpathCuttingLength())) for o in ops]
            before=path_signature()
            # GenerateIpw's two booleans mean collision/holder checks, not force.
            # Discard derived IPWs only AFTER the requested precision is active.
            setup.Delete3dWorkpieces(ops)
            unchanged=before==path_signature()
            r['cache_reset'].update(status='CLEARED',paths_unchanged=unchanged)
            flush()
            if not unchanged:
                raise RuntimeError('清理旧 IPW 后刀路状态或长度变化，已停止材料去除')
            last = ops[-1]
            view = nx.CAM.CAMSetup.View
            checkpoint = setup.CAMOperationCollection.Create(
                last.GetParent(view.ProgramOrder), last.GetParent(view.MachineMethod),
                last.GetParent(view.MachineTool), last.GetParent(view.Geometry),
                'hole_making', 'MILL_CONTROL', nx.CAM.OperationCollection.UseDefaultName.FalseValue,
                'XCWB_IPW_' + folder.name[:12])
            setup.SetTemplateStatus([checkpoint], False, False)
            checkpoint.SetUserAttribute('XCWB_ROLE', -1, 'non_cutting_ipw_checkpoint', nx.Update.Option.Now)
            for op in ops:
                started = time.time()
                row = dict(name=op.Name, tag=int(op.Tag), status='RUNNING')
                r['operations'].append(row)
                flush()
                can, why = op.CanGenerateIpw()
                if not can and why == nx.CAM.Operation.GenerateIpwStatus.NoPath:
                    from WorkbenchCurrent import require_parametric
                    require_parametric([op],nx)
                    setup.GenerateToolPath([op])
                    if not valid_path(op):
                        raise RuntimeError('上游 IPW 后重算未生成有效刀路：' + op.Name)
                    import WorkbenchGouge
                    checked=WorkbenchGouge.checked_operation(setup,op,nx,holder=False,legacy_user_stock=False)
                    row['regenerated_gouge']=checked
                    # IPW is a diagnostic mesh, never a quality pass. Keep native
                    # warnings in its receipt; canceled/unobserved checks cannot
                    # authorize continuation using stale zero counters.
                    if (checked.get('status')!='OBSERVED' or not checked.get('completed') or
                        checked.get('native_status') not in ('1','Checked') or checked.get('gouges')):
                        raise RuntimeError('重算后过切检查未完成或发现问题：'+op.Name)
                    row['regenerated_gouge_coverage']=checked['diagnostics']['status']
                    can, why = op.CanGenerateIpw()
                    row['regenerated_after_upstream_ipw'] = True
                if not can:
                    raise RuntimeError('无法生成材料去除：' + op.Name + ' / ' + str(why))
                op.GenerateIpw(True, True)
                row.update(status='GENERATED', seconds=round(time.time()-started, 3))
                flush()
            r['status'] = 'READING_MESH'
            flush()
            body = checkpoint.GetInputIpw()
            if body is None or int(body.Tag) == 0:
                raise RuntimeError('未取得最终 IPW')
            mesh_path = folder/'final_ipw.json'
            mesh = native(body, profile, mesh_path, use_c_api=True)
            body.SetName('XCWB_FINAL_IPW_' + folder.name[:12])
            body.Blank()
            with mesh_path.open('rb') as stream:
                file_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
            mesh.update(path=str(mesh_path), file_sha256=file_sha,
                        native_name=body.Name, native_tag=int(body.Tag))
            r['mesh'] = mesh
            r['status'] = 'MESH_GENERATED'
    except Exception as exc:
        r.update(status='FAILED', error=str(exc), traceback=traceback.format_exc())
    finally:
        if checkpoint is not None:
            try:
                mark = session.SetUndoMark(nx.Session.MarkVisibility.Invisible, 'Remove temporary IPW checkpoint')
                session.UpdateManager.AddToDeleteList(checkpoint)
                errors = session.UpdateManager.DoUpdate(mark)
                if errors:
                    raise RuntimeError('NX update errors: ' + str(errors))
                r['checkpoint_removed'] = True
            except Exception as exc:
                r.update(status='FAILED', cleanup_error=str(exc))
        else:
            r['checkpoint_removed'] = True
        if r['status']=='MESH_GENERATED':
            if {int(o.Tag) for o in setup.CAMOperationCollection} != set(tags) or not all(valid_path(o) for o in ops):
                r.update(status='FAILED', error='材料去除后工序集合或有效刀路发生异常变化')
            elif not any(int(b.Tag)==r['mesh']['native_tag'] for b in part.FacetedBodies):
                r.update(status='FAILED', error='清理临时工序后最终 IPW 丢失')
        r['receipt_path'] = str(receipt)
        flush()
    return r


def lines(result):
    if result['status'] != 'MESH_GENERATED':
        return ['材料去除未完成：' + result.get('error', result.get('cleanup_error', result['status'])),
                '回执：' + result['receipt_path']]
    mesh = result['mesh']
    notes=(['网格显示未完成：'+result['display_error']] if result.get('display_error') else [])
    return notes+['已完成 %d 道顺序材料去除 · %d 个三角面' % (len(result['operations']), mesh['triangles']),
            '最终 IPW：' + mesh['native_name'],
            '材料网格已生成；残料判定、刀柄/夹具和整机碰撞未运行',
            '工程尚未保存，请点“保存”保留原生 IPW',
            '回执：' + result['receipt_path']]


def display(part, result, nx, restore=False):
    """Toggle only this work part's visibility, retaining the prior state."""
    objects=list(part.Bodies)+list(part.FacetedBodies)
    by_tag={int(b.Tag):b for b in objects}
    if restore:
        before=result.get('display_before')
        if before is None:
            raise ValueError('尚未切换材料显示，无需恢复')
        for key,blanked in before.items():
            body=by_tag.get(int(key))
            if body is not None:
                body.Blank() if blanked else body.Unblank()
        mesh=by_tag.get(result['mesh']['native_tag'])
        if mesh is not None:mesh.Blank()
        return
    if result.get('status')!='MESH_GENERATED':
        raise ValueError('材料去除未完成，不能显示成功网格')
    mesh=by_tag.get(result['mesh']['native_tag'])
    if mesh is None or mesh.Name!=result['mesh']['native_name']:
        raise ValueError('本会话最终 IPW 已变化，请重新生成')
    if result.get('display_before') is None:
        result['display_before']={str(int(b.Tag)):bool(b.IsBlanked) for b in objects}
    for body in objects:body.Blank()
    mesh.Color=129
    mesh.Unblank()
    part.ModelingViews.WorkView.Fit()


def _digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def association_snapshot(snapshot):
    """Ignore only Complete/Repost/Approved: posting changes status, not material."""
    result=copy.deepcopy(snapshot)
    for row in result.get('operations',[]):
        if row.get('valid') and str(row.get('status')).split('.')[-1] in ('0','1','4','Complete','Repost','Approved'):
            row['status']='VALID_PATH'
    return result


def package_evidence(binding,provider,current_snapshot,part,folder):
    """Attach exact recorded mesh bytes; a snapshot match is not quality acceptance."""
    result=dict(status='NOT_AVAILABLE',association='NOT_CHECKED',
                production_release=False,residual_assessment='NOT_RUN',
                holder_collision='NOT_RUN',machine_collision='NOT_RUN')
    if not binding:return result
    if (binding.get('provider')!=provider or
        association_snapshot(binding.get('snapshot',{}))!=association_snapshot(current_snapshot)):
        return dict(result,status='STALE',reason='工程、工序或刀具已变化，请重新运行材料去除')
    evidence=binding.get('result') or {}
    copied_target=None
    try:
        if evidence.get('status')!='MESH_GENERATED' or not evidence.get('checkpoint_removed'):
            raise ValueError('材料去除记录未完成')
        receipt=Path(evidence['receipt_path'])
        if _digest(receipt)!=binding.get('receipt_sha256'):
            raise ValueError('材料去除回执已变化')
        recorded=json.loads(receipt.read_text(encoding='utf-8'))
        if recorded!=evidence:raise ValueError('任务中的材料去除结果与回执不一致')
        mesh=evidence['mesh']
        if not any(int(b.Tag)==mesh['native_tag'] and b.Name==mesh['native_name'] for b in part.FacetedBodies):
            raise ValueError('本会话命名 IPW 对象已变化，请重新运行材料去除')
        source=Path(mesh['path'])
        if _digest(source)!=mesh['file_sha256']:raise ValueError('材料网格文件已变化')
        target=Path(folder)/'final_ipw.json'
        if target.exists():raise ValueError('资料包材料文件已存在')
        copied_target=target
        shutil.copyfile(source,target)
        if _digest(target)!=mesh['file_sha256']:raise ValueError('资料包网格复制校验失败')
        return dict(result,status='RECORDED_MESH_ATTACHED',association='MATCHED_WORKBENCH_SNAPSHOT',
                    limitation='快照匹配与网格文件完整性，不代表全模型质量或碰撞验收',
                    evidence=evidence,packaged_mesh=target.name)
    except Exception as exc:
        if copied_target is not None and copied_target.exists():copied_target.unlink()
        return dict(result,status='INVALID_EVIDENCE',reason=str(exc))
