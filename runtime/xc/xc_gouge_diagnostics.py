"""Shared XC/Workbench capture of this invocation's native diagnostics; old zero counters cannot prove completion."""
import hashlib,re,uuid
from pathlib import Path

PATTERNS=(
 ('GEOMETRY_CREATION_WARNING',r'CreationData has warnings'),
 ('FEATURE_BOX_FAILED',r'Feature box creation failed'),
 ('DEGENERATE_TRIANGLES',r'[1-9][0-9]* degenerated triangles'),
 ('MODULE_NOT_LOADED',r'\+\+\+ .* is not loaded'),
 ('NATIVE_DIALOG',r'MESSAGE_BOX displayed|&MACRO MESSAGE_BOX'),
 ('NATIVE_DIAGNOSTIC',r'\bwarnings?\b|\berrors?\b|\bfailed\b|\bexception\b'),
)

def parse(raw,begin,end,name):
    text=raw.decode('utf-8',errors='replace')
    if text.count(begin)!=1 or text.count(end)!=1 or text.index(end)<text.index(begin):
        return dict(status='UNOBSERVED',codes=['INCOMPLETE_LOG_INTERVAL'],messages=[],
                    execution_observed=False,log_sha256=hashlib.sha256(raw).hexdigest())
    section=text.split(begin,1)[1].split(end,1)[0]
    messages=[];codes=[]
    for line in section.splitlines():
        found=[code for code,pattern in PATTERNS if re.search(pattern,line,re.I)]
        if found:
            messages.append(line)
            codes.extend(found)
    observed=('Operation '+name+' gouge check timings') in section
    if not observed:codes.append('EXECUTION_NOT_OBSERVED')
    return dict(status='UNOBSERVED' if not observed else 'WARNINGS' if codes else 'OBSERVED_NO_DIAGNOSTIC',
                codes=list(dict.fromkeys(codes)),messages=messages,execution_observed=observed,
                raw_text=section,log_sha256=hashlib.sha256(raw).hexdigest())

def surface_context(builder):
    # NX exposes Edge Chamfer as SurfaceContour but the actual builder has
    # its own edge geometry and no SurfaceContour tool-axis selector.
    if type(builder).__name__=='EdgeChamferBuilder':return 'edge_chamfer'
    if type(builder).__name__!='SurfaceContourBuilder':
        raise ValueError('unexpected NX surface builder')
    axis=builder.ToolAxisFixed or builder.ToolAxisVariable
    if axis is None or axis.ToolAxisType is None:raise ValueError('missing NX surface tool axis')
    return str(axis.ToolAxisType)


def check(setup,op,nx,*,holder=True,user_stock=True,stock=0.):
    session=nx.Session.GetSession();log=session.LogFile;path=Path(log.FileName)
    start=path.stat().st_size;key=uuid.uuid4().hex
    begin='XCWB_GOUGE_BEGIN '+key;end='XCWB_GOUGE_END '+key
    log.WriteLine(begin);error=None
    try:
        # Keep the source operation's tool axis loaded throughout the native
        # check. The log covers construction and cleanup. Workbench wrappers
        # already open this context, and are not CAMSetup instances.
        if type(op).__name__=='SurfaceContour' and isinstance(setup,nx.CAM.CAMSetup):
            builder=setup.CAMOperationCollection.CreateBuilder(op)
            try:
                surface_context(builder)
                setup.GougeCheck([op],holder,True,user_stock,stock)
            finally:builder.Destroy()
        else:setup.GougeCheck([op],holder,True,user_stock,stock)
    except Exception as exc:error=type(exc).__name__+': '+str(exc)
    finally:log.WriteLine(end)
    with path.open('rb') as f:f.seek(start);raw=f.read()
    diagnostics=parse(raw,begin,end,str(op.Name))
    diagnostics.update(log_path=str(path),start_offset=start,end_offset=start+len(raw),begin_marker=begin,end_marker=end)
    row=dict(name=str(op.Name),tag=int(op.Tag),diagnostics=diagnostics,
             check_scope=dict(holder_requested=holder,parametric_tool=True,user_stock=user_stock,stock_mm=stock))
    if error:return dict(row,status='ERROR',completed=False,error=error)
    g=op.GougeCheckResults
    try:
        row.update(status='OBSERVED',completed=bool(op.GougeCheckStatus) and diagnostics['execution_observed'] and 'NATIVE_DIALOG' not in diagnostics['codes'],
                   native_status=str(g.GougeCheckStatus),gouges=int(g.NumberGouges),
                   holder_collisions=int(g.NumberHolderCollisions),
                   points=[[p.X,p.Y,p.Z] for p in g.GetGougePoints() if p is not None],
                   holder_points=[[p.X,p.Y,p.Z] for p in g.GetHolderCollisionPoints() if p is not None])
    finally:g.Dispose()
    return row
