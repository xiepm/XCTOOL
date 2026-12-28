"""Exercise the same Quick/Current calls as the panel in an isolated NX batch session."""
import NXOpen as nx, NXOpen.CAM, NXOpen.Layer, NXOpen.UF, sys, json, traceback, hashlib
from pathlib import Path
def configure_blank(part,binding,job):
    """Fixture-specific test only. Apply the declared datum and stock in NX and re-read."""
    import WorkbenchSetup as setup,xc_setup_binding as sb
    session=nx.Session.GetSession()
    if not session.IsBatch or list(part.CAMSetup.CAMOperationCollection):raise ValueError('not a new coupon')
    mark=session.SetUndoMark(nx.Session.MarkVisibility.Invisible,'XC coupon datum')
    g,b=setup.group(part.CAMSetup,binding['mcs_name'])
    try:
        if g.Tag!=binding['mcs_tag']:raise ValueError('wrong MCS')
        cs=part.CoordinateSystems.CreateCoordinateSystem(nx.Point3d(0.,0.,0.),nx.Vector3d(1.,0.,0.),nx.Vector3d(0.,1.,0.))
        b.McsLocationMode=nx.CAM.OrientGeomBuilder.McsLocationModes.Specify
        b.Mcs=cs
        b.Commit()
    finally:b.Destroy()
    groups=part.CAMSetup.CAMGroupCollection
    wp,=[q for q in groups if q.Tag==binding['workpiece_tag']]
    b=groups.CreateMillGeomBuilder(wp)
    try:
        expected=dict.fromkeys(sb.AXES,job['side'])
        expected.update(PositiveZ=job['top'],NegativeZ=0.)
        for axis,value in expected.items():setattr(b.BlankGeometry,'AutoBlockOffset'+axis,float(value))
        b.Commit()
    finally:b.Destroy()
    if session.UpdateManager.DoUpdate(mark):raise ValueError('blank update')
    result=sb.capture(part,nx,g.Tag)
    if result['mcs_origin']!=[0.,0.,0.] or result['blank']['offsets']!=expected:raise ValueError('blank readback '+repr((result['mcs_origin'],result['blank'],expected)))
    return result

def plan_with_preparation(ctx,body,proof):
    """Use the geometry proof sent by Quick to the interactive plan callback."""
    tags=sorted(int(f.Tag) for f in body.GetFaces())
    if (not tags or len(set(tags))!=len(tags) or proof.get('body_tag')!=body.Tag
            or proof.get('face_tags')!=tags or proof.get('after')!=len(tags)):
        raise ValueError('Coupon optimized body or face inventory changed before planning')
    ctx.body=body
    ctx.api.preparation=proof
    plan=ctx.invoke('plan')
    # Old kits have counts and tags only. A trace supplied by a new kit
    # cannot disappear between its preparation and its face analysis.
    if 'face_trace' in proof and 'face_review' in plan and plan.get('face_trace')!=proof['face_trace']:
        raise ValueError('Preparation snapshot missing or changed in the coupon plan')
    return plan

def claim_trial(root,test):
    """Claim one disposable case. The parent may have staged a private PTP catalog."""
    key=test['key']
    if not isinstance(key,str) or not key.strip() or key in ('.','..') or any(c in key for c in '/\\:'):
        raise ValueError('Expected a single case directory name')
    dest=root/key
    if dest.resolve().parent!=root.resolve() or dest.is_symlink():
        raise ValueError('Trial output escaped its parent')
    if (dest/'run.json').exists():
        raise FileExistsError('Existing trial receipt, select a fresh output: '+str(dest))
    if not test.get('isolated'):
        dest.mkdir(exist_ok=False)
    elif not (dest/'reports'/'Current'/'XC_batch'/'solid_tools'/'metric'/'tool_database.dat').is_file():
        raise ValueError('Missing staged private tool database')
    # Never re-use an interrupted directory or let a second worker open this copy.
    (dest/'.trial_started').touch(exist_ok=False)
    return dest

def bore_options(sess, suite, test, out, batch, log):
    if 'bore_feed' not in test:
        return {}
    import re
    import WorkbenchBoreFinish as bf
    spec = test['bore_feed']
    if (not sess.IsBatch or batch is not None or suite != [test] or type(spec) is not dict
            or spec.get('mode') not in ('probe', 'sync') or type(spec.get('line')) is not int
            or spec['line'] <= 0 or not re.fullmatch('[0-9a-f]{64}', test['target'])
            or test['key'] != test['target'][:12] + '_' + str(spec['line'])):
        raise ValueError('仅支持独立、绑定原表的单件孔铣试算')
    fields = {'mode', 'line'}
    if spec['mode'] == 'sync':
        fields.update(('probe_batch', 'probe_sha256'))
    if fields != set(spec):
        raise ValueError('孔铣试算字段不匹配')
    here = out.resolve().parent
    request = json.loads(bf._trial_file(here / 'input.json')[0])
    if (request['part_sha256'] != log['part_sha256'] or
            request['argv'][7:] != ['0', '1', 'save-review-copy'] or
            json.loads(bf._trial_file(here / 'suite.json')[0]) != suite):
        raise ValueError('输入件、试算副本或清单不符')
    args = dict(mode=spec['mode'], selection=(test['target'], spec['line']), request=request)
    if spec['mode'] == 'sync':
        name = spec['probe_batch']
        if not re.fullmatch('[A-Za-z0-9_-]+', name) or not re.fullmatch('[0-9a-f]{64}', spec['probe_sha256']):
            raise ValueError('对照批次或封存摘要无效')
        prev = here.parent / name
        if prev.resolve() != prev or prev == here:
            raise ValueError('对照必须来自另一独立批次')
        base = prev / 'output' / test['key'] / 'reports' / 'Current'
        sealed, = base.glob('XC_*/bore_feed/sealed.json')
        if sealed.resolve() != sealed:
            raise ValueError('对照目录不符')
        args.update(control=json.loads(bf._trial_file(sealed)[0]), expected_sha256=spec['probe_sha256'])
    return dict(bore_diagnostic=dict(args=args))


def run():
    root,folder=map(Path,sys.argv[1:3])
    sys.path[:0]=[str(root/'src'),str(root/'dist/v0523'),str(root/'runtime/xc')]
    import WorkbenchLive as live,WorkbenchActions as act,WorkbenchAutoCam as auto
    import xc_part_process_config as cfg,WorkbenchCurrent as current,WorkbenchQuick as quick
    import xc_setup_binding as sb,WorkbenchXctool as xc
    sess=nx.Session.GetSession()
    if not sess.IsBatch or sess.Parts.Work:raise ValueError('Requires clean batch NX')
    suite=json.loads(Path(sys.argv[3]).read_bytes())
    out=Path(sys.argv[4]);out.mkdir(exist_ok=True,parents=True)
    for test in suite[int(sys.argv[5])::int(sys.argv[6])]:
        dest=claim_trial(out,test)
        live.DATA=dest/'settings'
        path=folder/test['part']
        data=json.loads(path.with_suffix('.json').read_bytes())
        if hashlib.sha256(path.read_bytes()).hexdigest()!=data['part_sha256']:raise ValueError(path)
        # Preserve every imported coupon, including in the isolated legacy PTP tests.
        batch=dest/'reports'/'Current'/'XC_batch' if test.get('isolated') else None
        copy=(batch or dest)/'P4_TEST.prt'
        content=path.read_bytes()
        if copy.exists() and copy.read_bytes()!=content:raise ValueError('stale batch copy')
        if not copy.exists():copy.write_bytes(content)
        p,l=sess.Parts.OpenBaseDisplay(str(copy));l.Dispose()
        log=dict(test=test,part_sha256=data['part_sha256'],stage='prepare',complete=False)
        try:
            setup,fresh=quick.start(p,nx,live)
            proof={}
            note,b=quick.prepare(p,nx,fresh,interactive=False,review=proof)
            if 'blank' in test:b=configure_blank(p,b,test['blank'])
            log.update(prepared=note,blank=b['blank'],origin=b['mcs_origin'],stage='proposal')
            state=act.load_task(act.task_path(live,p))
            for role,name in test.get('selection',[]):xc.confirm(cfg,state,role,name)
            conditions=dict(test.get('setup',{}))
            if 'machine' in conditions:
                import WorkbenchMachine as machine
                state['xc_machine'],state['xc_allow_flip']=machine.settings(conditions)
            state=quick.proposal(cfg,state,conditions)
            ui,ctx=auto.make_context(cfg,state,nx)
            body=sb.selected_target(p,nx,ctx.setup_binding)
            log['stage']='plan'
            r=plan_with_preparation(ctx,body,proof)
            (dest/'plan.json').write_text(json.dumps(r,ensure_ascii=False),'utf8')
            log.update(scope=current.scope(r),status=r.get('status'),stage='generate')
            options=bore_options(sess,suite,test,out,batch,log)
            info=current.generate(ctx,nx,dest,batch_directory=batch,**options)
            log['stage']='verify'
            log['finish']=current.finish(ctx,nx)
            for k in ('operations','held','warnings','pending','scan','unresolved','replay'):
                log[k]=info[k]
            log['complete']=bool(info['operations'] and info['operations']==info['replay']['passed'] and
                 info['scan']==dict(stock=0,missing=0,boundary_or_nonmanifold_edges=0) and
                 info['warnings']=={} and all(info[k]==[] for k in ('held','pending','unresolved')))
            if log['complete'] and sys.argv[7:]==['save-review-copy']:
                # Only the fresh, private test copy above may be saved.
                if copy.resolve()==path.resolve() or Path(p.FullPath).resolve()!=copy.resolve():
                    raise ValueError('unexpected work part')
                p.SetUserAttribute('XC_DIAGNOSTIC_ONLY',-1,'REVIEW - NOT RELEASED',nx.Update.Option.Now)
                sts=p.Save(nx.BasePart.SaveComponents.FalseValue,nx.BasePart.CloseAfterSave.FalseValue)
                try:
                    if sts.NumberUnsavedParts:raise RuntimeError('NX unsaved parts')
                finally:sts.Dispose()
                log['saved_path']=str(copy)
                log['saved_sha256']=hashlib.sha256(copy.read_bytes()).hexdigest()
        except Exception:
            log['complete']=False
            log['error']=traceback.format_exc()
        finally:
            (dest/'run.json').write_text(json.dumps(log,ensure_ascii=False,default=str),'utf8')
            p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
if __name__=='__main__':run()
