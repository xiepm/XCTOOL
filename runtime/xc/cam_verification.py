"""Native NX2412 toolpath/gouge verification. Import has no NX side effects."""
import math

VERSION = "0.1.3"


def verify(part, operation_names, execute=False, *, finished_part_names=()):
    """Check explicit operations; execute=True requests NX's native gouge check.

    This checks cutter vs configured part/check geometry. No holder model,
    fixtures, stock removal completeness, machine or production NC is certified.
    Native checks update CAM verification state but do not regenerate toolpaths.
    """
    result = dict(ok=False, version=VERSION, action="verify", operations=[], errors=[],
                  native_gouge_check=False, counts_checked_no_gouges=False, review_required=False, holder_checked=False,
                  machine_simulation=False, material_removal_verified=False,
                  production_accepted=False)
    try:
        import NXOpen
        import NXOpen.CAM
        if type(execute) is not bool:
            raise ValueError("execute must be a JSON boolean")
        if not isinstance(operation_names, list) or not operation_names or any(
                not isinstance(name, str) or not name for name in operation_names):
            raise ValueError("Explicit nonempty operation_names required")
        if len(set(operation_names)) != len(operation_names):
            raise ValueError("Duplicate operation names")
        session = NXOpen.Session.GetSession()
        if part is None or part.Tag != session.Parts.Work.Tag:
            raise ValueError("Verification requires current work part")
        if part.PartUnits != NXOpen.BasePart.Units.Millimeters:
            raise ValueError("Verification currently requires millimetre parts")
        setup = part.CAMSetup
        matches = {name: [] for name in operation_names}
        for op in setup.CAMOperationCollection:
            if op.Name in matches:
                matches[op.Name].append(op)
        if any(len(items) != 1 for items in matches.values()):
            raise ValueError("Operation missing or name ambiguous")
        if (not isinstance(finished_part_names,(list,tuple)) or
            any(name not in operation_names for name in finished_part_names) or
            len(set(finished_part_names))!=len(finished_part_names)):
            raise ValueError("Explicit unique finished_part_names must identify requested operations")
        chosen = [matches[name][0] for name in operation_names]
        allowed_status = (NXOpen.CAM.CAMObject.Status.Complete,
                          NXOpen.CAM.CAMObject.Status.Repost,
                          NXOpen.CAM.CAMObject.Status.Approved)
        result["part_path"] = part.FullPath
        for op in chosen:
            length = float(op.GetToolpathLength())
            cutting = float(op.GetToolpathCuttingLength())
            status = op.GetStatus()
            path_exists = bool(op.AskPathExists())
            valid = (path_exists and math.isfinite(length) and length > 0 and
                     math.isfinite(cutting) and cutting > 0 and
                     status in allowed_status)
            result["operations"].append(dict(name=op.Name, tag=int(op.Tag),
                path_exists=path_exists, length_mm=length, cutting_length_mm=cutting,
                cam_status=str(status), native_path_valid=valid))
        if not all(row["native_path_valid"] for row in result["operations"]):
            raise ValueError("Missing, empty, invalid or stale toolpath")
        if not execute:
            result.update(ok=True, status="path_inspected")
            return result
        # Public five-argument SDK API; use actual parametric cutter, no
        # unmodeled holder claim, and each operation's own machining stock.
        # Unequal side/floor stocks cannot be represented by NX's single gouge
        # stock. Explicit names use finished-part geometry, with no parameter
        # edits or regeneration. This does not certify residual allowances.
        import xc_gouge_diagnostics as diagnostics
        result['stock_check_policy']={
            op.Name:('finished_part_zero_stock' if op.Name in finished_part_names else 'operation_stock') for op in chosen}
        result['nonuniform_allowances_verified']=False
        result["native_gouge_check"] = True
        for op,row in zip(chosen,result["operations"]):
            observed=diagnostics.check(setup,op,NXOpen,holder=False,
                                       user_stock=op.Name in finished_part_names,stock=0.)
            row.update(diagnostics=observed['diagnostics'],check_scope=observed['check_scope'],
                       check_completed=observed.get('completed',False))
            if observed.get('status')!='OBSERVED':
                raise RuntimeError(observed.get('error','Native check was not observed'))
            counts=(observed['completed'] and observed['native_status'] in ('1','Checked') and observed['gouges']==0)
            row.update(gouge_status=observed['native_status'],gouge_count=observed['gouges'],
                native_holder_collision_count=observed['holder_collisions'],reported_points=observed['points'],
                counts_checked_no_gouges=counts,
                gouge_check_passed=counts and observed['diagnostics']['status']=='OBSERVED_NO_DIAGNOSTIC',
                path_unchanged=float(op.GetToolpathLength())==row['length_mm'] and
                               float(op.GetToolpathCuttingLength())==row['cutting_length_mm'],
                path_exists_after=bool(op.AskPathExists()),cam_status_after=str(op.GetStatus()),
                native_path_valid_after=bool(op.AskPathExists()) and op.GetStatus() in allowed_status,
                path_unchanged_scope="length metrics only; not a bytewise path comparison")
        result['counts_checked_no_gouges']=all(row['counts_checked_no_gouges'] and row['path_unchanged']
                           and row['native_path_valid_after'] for row in result['operations'])
        result['ok']=result['counts_checked_no_gouges'] and all(row['gouge_check_passed'] for row in result['operations'])
        result['review_required']=result['counts_checked_no_gouges'] and not result['ok']
        result['status']=('native_gouge_passed' if result['ok'] else
                          'native_check_review_required' if result['review_required'] else 'native_check_failed')
    except Exception as exc:
        result["status"] = "failed"
        result["errors"].append(type(exc).__name__ + ": " + str(exc))
    return result


def can_retain_for_review(result):
    """Allow generated draft paths, never a verification or production pass."""
    rows=result.get('operations',[])
    return (result.get('status')=='native_check_review_required' and result.get('ok') is False
        and result.get('native_gouge_check') is True and result.get('review_required') is True
        and result.get('counts_checked_no_gouges') is True and bool(rows)
        and all(r.get('check_completed') is True and r.get('gouge_status') in ('1','Checked')
            and type(r.get('gouge_count')) is int and r['gouge_count']==0
            and r.get('counts_checked_no_gouges') is True and r.get('path_unchanged') is True
            and r.get('native_path_valid_after') is True
            and r.get('diagnostics',{}).get('execution_observed') is True
            and r['diagnostics'].get('status') in ('WARNINGS','OBSERVED_NO_DIAGNOSTIC')
            and 'NATIVE_DIALOG' not in r['diagnostics'].get('codes',[]) for r in rows)
        and any(r['diagnostics']['status']=='WARNINGS' for r in rows))
