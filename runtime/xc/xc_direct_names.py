"""Connect interactive NX journals to this installation's naming boundary."""
from contextlib import contextmanager
from pathlib import Path
import sys


@contextmanager
def workbench(runtime=None):
    """Source checkouts and installed copies put the Workbench in different folders."""
    local = Path(__file__).resolve().parent
    if runtime is not None and local != Path(runtime).resolve():
        raise ValueError('XCTOOL 运行目录已变化，请重启 NX 后再试。')
    root = local.parents[1]
    folder = root / 'src'
    if not (folder / 'WorkbenchProcess.py').is_file():
        folder = root / 'dist/v0523'
    previous = sys.path[:]
    try:
        sys.path.insert(0, str(folder))
        import WorkbenchLabels as labels
        import WorkbenchLive as live
        import WorkbenchProcess as process
        for module in (labels, live, process):
            if Path(module.__file__).resolve().parent != folder:
                raise ValueError('XCTOOL 命名组件来自其他安装，请重启 NX 后再试。')
        yield labels, live, process
    finally:
        sys.path[:] = previous


def _snapshot(part, nx, process):
    session = nx.Session.GetSession()
    if not part or not session.Parts.Work or session.Parts.Work.Tag != part.Tag:
        raise ValueError('工作部件发生变化，请重新打开自动编程。')
    if not session.IsCamSessionInitialized():
        session.CreateCamSession()
    try:
        setup = part.CAMSetup
    except nx.NXException:
        # Some new parts throw here instead of returning a null object. Only
        # UF's explicit NULL_TAG can distinguish this from a failed read.
        import NXOpen.UF
        if int(nx.UF.UFSession.GetUFSession().Setup.AskSetup()) != 0:
            raise
        setup = None
    if setup is None or int(setup.Tag) == 0:
        return {}, set()
    return process.snapshot_ids(part)


def generate(part, nx, callback, runtime=None):
    """Post-process only the new, proven scope of one interactive API call."""
    with workbench(runtime) as (_, live, process):
        before = _snapshot(part, nx, process)
        try:
            result = callback()
            if not isinstance(result, dict):
                raise ValueError('自动编程未返回有效工序回执')
            work = nx.Session.GetSession().Parts.Work
            if not work or work.Tag != part.Tag:
                raise ValueError('执行期间工作部件发生变化，禁止自动命名，请复核原工程。')
        except Exception as exc:
            live.record_name_failure(part, None, lambda task: process.legacy_exception(part, nx, before, task, exc))
            raise
        process.finish_legacy(part, nx, before, result, Path(__file__).resolve().parent / 'reports')
        if result.get('xc_display_error'):
            live.record_name_failure(part, None, lambda task: process.remember_legacy_error(task, part, before, result))
        return result
