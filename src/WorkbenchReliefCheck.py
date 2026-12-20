"""All paths in the final trial, reopened against the matching detailed CAD and test fixture."""
import WorkbenchThreadPlain as mode
from pathlib import Path
import json
from WorkbenchThreadForm import RELIEF_OP


def recheck(folder):
    import NXOpen as nx
    import NXOpen.CAM
    import NXOpen.UF
    import NXOpen.Features
    import WorkbenchP4Recheck as qc
    import WorkbenchP4Audit as audit
    import WorkbenchThreadTrial as trial
    import WorkbenchThreadRelief as rel
    import complex_cam as cc
    s = nx.Session.GetSession()
    dest = folder / 'final_check'
    path = mode.cam(folder)
    digest = trial.sha(path)
    job = folder.parents[2]
    if not __debug__ or not s.IsBatch or s.Parts.Work is not None:
        raise ValueError('empty NX batch session required')
    if digest != (folder / 'review_copy.sha256').read_text('ascii').split()[0]:
        raise ValueError('trial assembly changed')
    rec = trial.obj(job / 'stages.json')
    names = rec['operations'][:-1] + [RELIEF_OP]
    segments = {a['name']:a.get('segment') for row in rec['rows'] for st in row['native']
                for a in st['attempts'] if a.get('retained')}
    segments.update({a['name']:a.get('segment') for a in rec.get('repair',[]) if a.get('retained')})
    dest.mkdir()
    if trial.sha(folder / 'reopened.cls') != (folder / 'review_copy.sha256').read_text('ascii').split()[2]:
        raise ValueError('changed replacement path')
    if not all(trial.clean_check(trial.obj(folder/name)) for name in ('native_check.json','reopened_check.json')):
        raise ValueError('unverified replacement')
    receipt = dict(native_sha256=trial.sha(job/'stages.json'), code=qc.sha(qc.__file__),
                   audit_code=qc.sha(__file__), sha256=digest, expected=names, checks={}, complete=False, production_release=False)
    part, ls = s.Parts.OpenBaseDisplay(str(path))
    ls.Dispose()
    try:
        if not s.IsCamSessionInitialized():
            s.CreateCamSession()
        cam = part.CAMSetup
        ops = {a.Name:a for a in cam.CAMOperationCollection}
        fixture, = [b for b in part.Bodies if b.Name == 'XC_VIRTUAL_TEST_PLATE' and b.IsSolidBody]
        master = ops[names[-1]].GetParent(nx.CAM.CAMSetup.View.Geometry)
        with cc._core._builder(cam.CAMGroupCollection.CreateMillGeomBuilder(master)) as cfg:
            ref, = cc._core._tags(cfg.PartGeometry)
            if cc._core._tags(cfg.CheckGeometry) != [fixture.Tag]:
                raise ValueError('missing test plate')
        design, = [b for b in part.Bodies if b.Tag == ref and b.IsSolidBody]
        order = ops[names[-1]].GetParent(nx.CAM.CAMSetup.View.ProgramOrder)
        if set(ops)!=set(names) or [o.Name for o in order.GetMembers()] != names:
            raise ValueError('unexpected program order')
        for name in names:
            op = ops[name]
            if op.GetParent(nx.CAM.CAMSetup.View.Geometry).Tag != master.Tag:
                raise ValueError('separate workpiece')
            seg = segments.get(name)
            guards = [fixture] if not seg or seg['axis'][2] > .999999 else None
            proof = qc.check_import(part, nx, op, design, guards, dest, seg, form_tool=(name == RELIEF_OP))
            if name==RELIEF_OP and proof.get('source_sha256') != trial.sha(folder/'reopened.cls'):
                raise ValueError('wrong replacement commands')
            if any(b.Name == 'XC_TEMP_DIRECTION_CHECK' for b in part.Bodies):
                raise ValueError('unreverted fixture')
            receipt['checks'][name] = proof
            (dest / 'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False), 'utf8')
            print(name, proof['passed'], proof.get('error','')[-140:], flush=True)
        if {a.Name for a in cam.CAMOperationCollection} != set(names):
            raise ValueError('temporary operations remain')
        cls = dest / 'returned.cls'
        cam.OutputClsf([ops[n] for n in names], 'CLSF_STANDARD', str(cls), nx.CAM.CAMSetup.OutputUnits.Metric)
        if rel.command_blocks(cls) != rel.command_blocks(folder/'prior_reopened.cls')+rel.command_blocks(folder/'reopened.cls'):
            raise ValueError('commands changed after inspection')
        receipt.update(complete=True, clsf=trial.sha(cls))
    finally:
        part.Close(nx.BasePart.CloseWholeTree.FalseValue, nx.BasePart.CloseModified.CloseModified, None)
        receipt['unchanged'] = trial.sha(path)==digest
        (dest / 'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False), 'utf8')
    if not audit.verified(receipt):
        raise ValueError('final assembly inspection failed')

def status(job):
    """Check the complete trial while retaining the original control receipt."""
    import math
    import WorkbenchP4Audit as audit
    import WorkbenchThreadTrial as tr
    from WorkbenchThreadRelief import command_blocks, corrected
    f = job/'review/thread_study/form'
    mesh = f/'ipw_repair'
    final = f/'final_check'
    req = tr.obj(job/'request.json')
    record = tr.obj(job/'stages.json')
    evidence = tr.obj(f/'relief_evidence.json')
    operations = record['operations']
    names = operations[:-1]+[RELIEF_OP]
    receipt = tr.obj(final/'receipt.json')
    plain=mode.plain(f)
    opt=f.parent/('plain.opt-in' if plain else 'relief.opt-in')
    if plain and ((f.parent/'relief.opt-in').exists() or not mode.confirmed(job)
            or tr.sha(mode.design(f))!=tr.sha(f.parent/'THREAD_DESIGN.prt')
            or tr.sha(f/'control_grid.csv')!=tr.sha(f/'unmodified_grid.csv')):
        raise ValueError('无槽设计与原始详细螺纹不一致')
    if not (req['profile']=='whole_v1' and Path(req['source']).stem.upper().endswith('_XC_RELIEF_TEST')!=plain
            and tr.sha(Path(req['source']))==req['sha256']==opt.read_text('ascii')
            and tr.sha(job/'stages.json')==receipt['native_sha256']
            and receipt['production_release'] is False and evidence['production_release'] is False
            and receipt['sha256']==evidence['part_sha256']==tr.sha(mode.cam(f))
            and evidence['design_sha256']==tr.sha(mode.design(f))
            and evidence['clsf_sha256']==tr.sha(f/'reopened.cls')==receipt['checks'][names[-1]]['source_sha256']
            and evidence['advanced_sha256']==tr.sha(f/'assembly.cls')
            and receipt['clsf']==tr.sha(final/'returned.cls')
            and command_blocks(final/'returned.cls')==command_blocks(f/'prior.cls')+command_blocks(f/'reopened.cls')
            and evidence['upstream']==operations[:-1] and evidence['replaced']==operations[-1]
            and receipt['expected']==names and len(names)==evidence['verified_operations']==len(receipt['checks'])
            and audit.verified(receipt)):
        raise ValueError('铣牙副本、设计、重开刀位或逐道检查不一致')
    path = evidence['path']
    grid, land = path['control_grid'], path['land']
    h=record['cleanup']['motion']['operations'][operations[-1]]['helix']
    raw = tr.sha(f/'ipw/final_ipw.json')
    material = tr.obj(f/'ipw/material.json')
    if not (raw==material['mesh']['file_sha256'] and material['status']=='MESH_GENERATED'
            and material['cache_reset']['paths_unchanged'] and material['checkpoint_removed']
            and material['preferences']['restored'] and [r['name'] for r in material['operations']]==names
            and all(r['status']=='GENERATED' for r in material['operations'])):
        raise ValueError('最终工件的 NX 材料去除记录不完整')
    sweep=tr.sha(f/'independent_256_100/triangles.npy')
    count=sum(map(len,tr.obj(job/'samples.json').values()))
    edges=evidence['NX_comparison']['irregular']
    derivative=None
    if edges or evidence.get('repair_sha256'):
        derivative=tr.obj(mesh/'audit.json')
        # VTK's feature edge count can differ from exact triangle incidence.
        # Bind the two counts to their individual scans of the same raw mesh.
        original=mesh/'audit.json'
        if tr.sha(original)!=evidence['repair_sha256']:
            raise ValueError('网格复核记录发生变化')
        if not (derivative['raw_sha256']==raw and derivative['raw_edges']>0
                and derivative['topology_edges']==0 and derivative['within_sample_limit'] is True
                and derivative['production_release'] is False
                and all(0<=derivative[k]<.060 for k in ('probe_before_mm','probe_after_mm'))
                and tr.sha(mesh/'IPW_REPAIRED.ply')==derivative['file_sha256']):
            raise ValueError('补片形状或原始网格不一致')
        rows=(mesh/'roundtrip.txt').read_text('ascii').splitlines()
        if (len(rows)!=6 or rows[1].split()[2:]!=['open','edges','0'] or
            int(rows[1].split()[1])!=material['mesh']['triangles']-derivative['removed']+derivative['added']
            or rows[3:]!=['part '+tr.sha(mesh/'XC_IPW_REPAIRED_REVIEW.prt'),
                          'ply '+derivative['file_sha256'],'audit '+tr.sha(mesh/'audit.json')]):
            raise ValueError('NX 重开小平面体未通过')
    for key in ('comparison','fine'):
        primary=tr.obj(f/('ipw/'+key+'.json'))
        if corrected(job,f,primary,key)!=evidence['NX_'+key]:
            raise ValueError('整件测点变化')
        checks=[(evidence['NX_'+key],raw,edges),(evidence['reconstruction_'+key],sweep,0)]
        if derivative:
            checks.append((derivative[key],derivative['file_sha256'],0))
        expected=tr.obj(job/('review/sampling/uniform_after/'+key+'.json'))['offset_mm']
        if not all(q['points']==count and q['offset']==expected and q['mesh_sha256']==digest
                   and q['irregular']==bad and q['residual']==q['missing']==q['boundary']==[]
                   for q,digest,bad in checks):
            raise ValueError('全件双尺度测点或网格拓扑未核实')
    if not edges and derivative is None:
        from WorkbenchThreadRaw import validate
        validate(job,f,receipt,evidence)
    if not (path['surfaces']==24*(80+int(h['depth_mm']*16))+48*80 and path['over_limit']==0
            and grid['count']==7680 and not grid['differences'] and grid['unresolved']==0
            and land['count']==(14208 if h['external'] else 8640) and land['unresolved']==land['unmeasured']==0
            and path['radial_limit_mm']==0.060 and path['bisection_mm']==1.2/2048
            and all(math.isfinite(v) and abs(v)<.060 for v in
                    (path['stock_mm'],path['loss_mm'],land['measured_max_mm']))
            and evidence['witnesses']==tr.obj(job/'review/sampling/uniform_after/comparison.json')['missing']
            and evidence['witnesses']>0 and evidence['witness_errors']==evidence['ipw_conflicts']==0):
        if plain:
            raise ValueError('原件牙型复查未通过。径向超限 %d 点，中径差异 %d 点。见无槽牙尾明细。'%(
                path['over_limit'],len(grid['differences'])))
        raise ValueError('牙型、槽区或原疑点的交叉检查未通过')
    return len(names), count, edges if edges else (derivative or {}).get('raw_edges',0)

def finish(job):
    """Last batch steps on the disposable CAM assembly only."""
    import WorkbenchReliefFacet as facet
    f=job/'review/thread_study/form'
    recheck(f)
    mesh=f/'ipw_repair'
    if (mesh/'audit.json').is_file():
        facet.main(mesh)
    if mode.plain(f):
        # Keep a complete machine-readable receipt for an unreachable end.
        try:return summary(job)
        except ValueError as exc:return '无槽原件待复核 · '+str(exc)
    return summary(job)


def summary(job):
    operations, count, edges=status(job)
    plain=mode.plain(job/'review/thread_study/form')
    text=('无槽' if plain else '带槽')+'试验副本重开后 %d/%d 道通过，%d 个整件测点两档复查通过。'%(operations,operations,count)
    if edges:
        text+='NX 修复网格重开坐标一致，异常边 0。原始 IPW 仍有 %d 条异常边，整件待复核。'%edges
    else:
        text+='两档 NX 原始 IPW 异常边与退化面均为 0。仅适用于本次试验设计。'
    return text
