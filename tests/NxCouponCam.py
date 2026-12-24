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
        dest=out/test['key']
        if (dest/'run.json').exists():continue
        dest.mkdir(exist_ok=True)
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
            note,b=quick.prepare(p,nx,fresh,interactive=False)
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
            ctx.body=sb.selected_target(p,nx,ctx.setup_binding)
            log['stage']='plan'
            r=ctx.invoke('plan')
            (dest/'plan.json').write_text(json.dumps(r,ensure_ascii=False),'utf8')
            log.update(scope=current.scope(r),status=r.get('status'),stage='generate')
            info=current.generate(ctx,nx,dest,batch_directory=batch)
            log['stage']='verify'
            log['finish']=current.finish(ctx,nx)
            for k in ('operations','held','warnings','pending','scan','unresolved','replay'):
                log[k]=info[k]
            log['complete']=bool(info['operations'] and info['operations']==info['replay']['passed'] and
                 info['scan']==dict(stock=0,missing=0,boundary_or_nonmanifold_edges=0) and
                 info['warnings']=={} and all(info[k]==[] for k in ('held','pending','unresolved')))
        except Exception:log['error']=traceback.format_exc()
        finally:
            (dest/'run.json').write_text(json.dumps(log,ensure_ascii=False,default=str),'utf8')
            p.Close(nx.BasePart.CloseWholeTree.FalseValue,nx.BasePart.CloseModified.CloseModified,None)
if __name__=='__main__':run()
