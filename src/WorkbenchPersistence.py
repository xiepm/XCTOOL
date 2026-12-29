"""NX save/load status and read-only checks for the current part's published names."""
import hashlib
import json
from pathlib import Path
import re


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def validation_link(folder, operations):
    """The input copy exists before any CAM operation has been retained."""
    copy=Path(folder)/'P4_TEST.prt'
    if operations and copy.is_file() and not copy.is_symlink() and copy.stat().st_size:
        return '<a href="P4_TEST.prt">原始验证副本</a>'
    return '未保留工序或缺少验证副本，请查看验证记录'


def _same_part(part,target):
    return bool(part is not None and part.FullPath and Path(part.FullPath).resolve()==Path(target).resolve())


def _active(session,part):
    return (session.Parts.Work is not None and session.Parts.Display is not None and
            session.Parts.Work.Tag==session.Parts.Display.Tag==part.Tag)


def _count(status,field,stage):
    try:return getattr(status,field)
    except Exception as exc:raise ValueError(stage+'状态读取失败 · '+str(exc)) from exc


def _dispose(status,stage):
    try:status.Dispose()
    except Exception as exc:raise ValueError(stage+'状态释放失败，结果待核 · '+str(exc)) from exc


def check_load(session,part,status,target,kind):
    """An NX load may return a usable object and report an incomplete load."""
    if status is None:raise ValueError(kind+'未返回 NX 载入状态')
    try:
        count=_count(status,'NumberUnloadedParts',kind+'载入')
        if type(count) is not int or count!=0:
            raise ValueError(kind+'未完整载入，未载入部件数 '+str(count))
        if not _same_part(part,target) or not _active(session,part) or part.IsFullyLoaded is not True:
            raise ValueError(kind+'未完整载入或当前工作部件与指定副本不符')
    finally:_dispose(status,kind+'载入')


def save(part,nx,target,kind,*,session=None,private=False):
    """Check the status before releasing it. This does not certify a reopen."""
    def current():
        if not _same_part(part,target):return False
        if private:return _active(session,part)
        # An assembly can have a different display part. Save only its work part.
        if session is None:return True
        work=session.Parts.Work
        return _same_part(work,target) and work.Tag==part.Tag
    if not current():raise ValueError(kind+'保存前部件已变化，未保存')
    original_path=part.FullPath
    file=Path(target)
    # Worker copies have their own mandatory input digest. A clean interactive
    # part may legitimately save the same bytes again.
    previous=digest(file) if not private and part.IsModified is True and file.is_file() else None
    try:status=part.Save(nx.BasePart.SaveComponents.FalseValue,nx.BasePart.CloseAfterSave.FalseValue)
    except Exception as exc:raise ValueError(kind+'保存未确认 · '+str(exc)) from exc
    if status is None:raise ValueError(kind+'未读到 NX 保存结果，请核对工程')
    try:
        count=_count(status,'NumberUnsavedParts',kind+'保存')
        if type(count) is not int or count!=0:
            raise ValueError(kind+'没有保存成功，未保存部件数 '+str(count)+'，请核对工程')
        if part.IsModified is not False or part.FullPath!=original_path or not current():
            raise ValueError(kind+'保存后仍有修改或部件已变化，保存未确认')
    finally:_dispose(status,kind+'保存')
    if not file.is_file() or not file.stat().st_size:
        raise ValueError(kind+'保存文件缺失或为空，保存未确认')
    revision=digest(file)
    if previous==revision:raise ValueError(kind+'修改前后文件未变化，写入待核，请在 NX 另存后重开检查')
    return revision


def published_here(entry):
    """An attempted or rolled-back legacy execution may have no current operations."""
    if not isinstance(entry,dict) or entry.get('attempted') is not True:return False
    if entry.get('mode')=='current_part':return True
    result=entry.get('result')
    return bool(entry.get('mode')!='p4_batch' and isinstance(result,dict) and
                result.get('xc_display_directory') and not result.get('xc_display_error') and
                not result.get('rolled_back') and result.get('generation_committed') is not False)


def published(state):
    """Return the most recent current-part publication, ignoring previews and private jobs."""
    def history():
        yield state.get('xc_last_execution')
        for event in reversed(state.get('events',())):
            if event.get('action_id')=='create' and event.get('actual_provider')=='XCTOOL':
                yield event.get('result')
    for entry in history():
        if not isinstance(entry,dict) or entry.get('mode')=='p4_batch':continue
        if entry.get('mode')=='current_part' and entry.get('attempted') is True:return entry
        result=entry.get('result')
        if isinstance(result,dict) and result.get('xc_display_directory'):return entry
    return None


def _names(entry,root):
    reports=(Path(root)/'reports').resolve()
    folder=Path(entry['directory']).resolve()
    if entry.get('mode')=='current_part':
        path=folder/'current.json'
        if (folder.parent!=reports/'Current' or not folder.name.startswith('XC_') or
                Path(entry['receipt']).resolve()!=path):
            raise ValueError('当前工程回执目录不符')
    else:
        shown=Path(entry['result']['xc_display_directory']).resolve()
        if ((folder!=reports and folder.parent!=reports) or shown.parent!=folder or
                not shown.name.startswith('Labels_')):
            raise ValueError('原模板命名回执目录不符')
        path=shown/'names.json'
    if path.resolve()!=path or not path.is_file():raise ValueError('命名回执缺失或路径变化')
    info=json.loads(path.read_bytes())
    if entry.get('mode')=='current_part' and info!=entry['result']:
        raise ValueError('当前工程回执与任务记录不一致')
    return info


def require_titles(info):
    if info.get('production_release') is not False or not info.get('stations') or not info.get('operations'):
        raise ValueError('缺少本批装夹、工序或试算标记')
    groups=list(info['stations'])
    if info.get('program'):groups.append(info['program'])
    groups.extend(c for g in info['stations'] for c in g.get('chains',()))
    titles=[g['label'] for g in groups]+[info['labels'][name] for name in info['operations']]
    for title in titles:
        en,sep,zh=title.partition('（')
        if (not sep or not en.isascii() or not re.search('[A-Za-z]',en) or
                not zh.endswith('）') or not re.search('[\u4e00-\u9fff]',zh)):
            raise ValueError('双语名称不完整 '+title)


def display_info(folder):
    """Read only known files in this display copy, never a path from evidence.txt."""
    dest=Path(folder)/'display'
    evidence=dest/'evidence.txt'
    if ((dest.parent/'display_error.txt').exists() or (dest.parent/'error.txt').exists() or evidence.resolve()!=evidence or
            not evidence.is_file() or not (dest/'names.json').is_file()):
        raise ValueError('缺少独立展示副本的重开命名回执，请核对原验证记录')
    lines=evidence.read_text('utf8').splitlines()
    def check(name,expected=None):
        path=dest/name
        prefix='display/'+name+'  '
        values=[s[len(prefix):] for s in lines if s.startswith(prefix)]
        if (path.resolve()!=path or not path.is_file() or values!=[digest(path)] or
                (expected is not None and values!=[expected])):
            raise ValueError('展示副本重开记录与文件不符 '+name)
    check('names.json')
    info=json.loads((dest/'names.json').read_bytes())
    if info.get('part_name')!='XC_VIEW.prt':raise ValueError('展示副本文件名不符')
    check('XC_VIEW.prt')
    check('named.cls',info['named_cls_sha256'])
    check('reopened.cls',info['named_cls_sha256'])
    check('parameters.json',info['parameters_sha256'])
    require_titles(info)
    return info


def names_notice(part,nx,state,live,*,just_saved=False):
    """Compare this open tree only. Do not change the part, task or generated report."""
    try:
        for event in reversed(state.get('events',())):
            if (event.get('implementation_ref')=='WorkbenchProcess.finish_legacy' and
                    event.get('lifecycle_state')=='UNVERIFIED'):
                raise ValueError(event['result']['xc_display_error'])
        entry=published(state)
        display=None
        if part.FullPath and Path(part.FullPath).name.lower() in ('xc_view.prt','p4_test.prt'):
            path=Path(part.FullPath).resolve()
            base=(Path(live.XC)/'reports'/'P4').resolve()
            folder=path.parent.parent if path.name.lower()=='xc_view.prt' else path.parent
            if folder.parent==base and folder.name.startswith('P4_'):
                if path==folder/'P4_TEST.prt':
                    return '原工艺验证副本保留内部标识 · 请在进度页查找双语展示副本，未放行'
                if path==folder/'display'/'XC_VIEW.prt':display=folder
        if display is None and entry is None:return ''
        import WorkbenchStations as stations
        import WorkbenchProcess as process
        if part.IsFullyLoaded is not True:raise ValueError('当前部件未完整载入')
        if display is not None:
            import WorkbenchP4Batch as batch
            info=display_info(display)
            if part.IsModified is not False:raise ValueError('展示副本仍有修改')
            ops=batch._display_order(part,nx,info['operations'],info['labels'])
        else:
            info=_names(entry,live.XC)
            if entry.get('mode')=='current_part' and info.get('part_name')!=str(part.Leaf):
                raise ValueError('当前零件与命名回执不符')
            require_titles(info)
            labels=set(info['labels'].values())
            ops=[op for op in part.CAMSetup.CAMOperationCollection
                 if op.Name in labels or process.attr(op,process.ID) in info['labels']]
        keys=set(info['operations'])
        stations.confirm(part,nx,ops,info)
        for key in info.get('incomplete_operations',()):
            if key not in keys:raise ValueError('未完成工序与命名记录不一致')
        summary='本批 %d 次装夹、%d 道工序的双语名称与归属一致'%(len(info['stations']),len(keys))
        if info.get('scope_incomplete') or info.get('held'):summary+=' · 仍有工序或范围未完成'
        if just_saved:return summary+' · 保存后尚未重开，未放行'
        if display is not None:return summary+' · 展示副本与独立重开记录一致，未放行'
        saved=state.get('saved_part_sha256')
        if not saved:return summary+' · 无工作台保存摘要，磁盘版本待核，未放行'
        if part.IsModified is not False or not part.FullPath or digest(part.FullPath)!=saved:
            raise ValueError('当前部件仍有修改或与工作台上次保存的文件不一致')
        return summary+' · 文件摘要与工作台上次保存一致，未放行'
    except Exception as exc:
        return '本批工序和装夹名称待核 · '+str(exc)+' · 请核对工序导航器，未放行'
