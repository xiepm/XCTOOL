"""Opt-in MOM evidence on a private saved copy. Offline import never loads NX.

Do not use GetPath/SavePath, post, edit or regenerate operations. A private
process-local CLSF handler adds a comment immediately before FEDRAT_output.
Every other line must still match the named CLSF before and after inspection.
"""
import hashlib
import math
import os
from pathlib import Path
import re


PREFIX = '$$ XCFEED '
# NX 2412 CAM_PathData.hxx distinguishes Engage, Cut and FirstCut.
# These are literal MOM names, never ordinal indices from UF_PATH or PAINT.
# No "DEPARTURE" -> UF14 rule for milling. uf_path.h restricts that UF
# motion type to lathe. Unknown event spellings remain unknown.
ROLES = {'ENGAGE': 11, 'RETRACT': 12, 'APPROACH': 13, 'TRAVERSAL': 16,
         'CUT': 17, 'FIRSTCUT': 18, 'STEPOVER': 19}


def _require(ok, why):
    if not ok:
        raise ValueError(why)


def _mark(text):
    match = re.fullmatch(r'\$\$ XCFEED ([A-Z0-9_]+) ([A-Za-z0-9_]+) ([^ ]+)'
                         r'(?: ([A-Za-z0-9_/%.-]+) ([^ ]+))?', text)
    _require(match, 'MOM 标记损坏')
    role, unit, value, ref_unit, ref_value = match.groups()
    value = None if value == 'NA' else float(value)
    _require(value is None or math.isfinite(value), 'MOM 非有限进给')
    if ref_unit is not None:
        ref_value = None if ref_value == 'NA' else float(ref_value)
        _require(ref_value is None or math.isfinite(ref_value), 'MOM 非有限参考进给')
        return role, unit, value, ref_unit, ref_value
    return role, unit, value


def markers(standard, observed, names):
    """Exact operation order, all non-marker lines, and one event per target."""
    clean = standard.splitlines()
    index = ordinal = local = 0
    event = None
    result = {key: {} for key in names}
    for text in observed.splitlines():
        if text.startswith(PREFIX):
            _require(ordinal and event is None, 'MOM 重复或无工序')
            event = _mark(text)
            continue
        _require(index < len(clean) and text == clean[index], '观测改变原刀位或顺序')
        index += 1
        local += 1
        if text.startswith('TOOL PATH/'):
            _require(not event and ordinal < len(names), 'MOM 数量或工序边界不符')
            ordinal += 1
            local = 1
        elif event:
            if text.startswith('GOTO/'):
                result[names[ordinal-1]][local] = event
                event = None
            else:
                _require(text.startswith(('FEDRAT/', 'CIRCLE/')) or text == 'RAPID',
                         'MOM 标记未对应下一刀位')
    _require(not event and ordinal == len(names) and index == len(clean)
             and any(result.values()), 'MOM 空、截断或有未消费标记')
    return result


def recorded(root, small, expected, encoding, names, part_hash):
    """A missing, changed or reordered private export cannot establish event roles."""
    root = Path(root).absolute()
    _require(re.fullmatch('[0-9a-f]{64}', part_hash), '保存件摘要无效')
    before = small(root/'before.cls', expected)
    small(root/'after.cls', expected)
    evidence = small(root/('observed_' + part_hash + '.cls'))
    return markers(before.decode(encoding), evidence.decode(encoding), names)


def compare(move, event, rates):
    """Report a numeric disagreement, without inferring how NX derived it."""
    role, unit, value = event[:3]
    key = ROLES.get(role)
    prefix = 'MOM=%s %s %s' % (role, unit, value)
    if len(event) == 5:
        prefix += ' 角色参考=%s %s' % event[3:]
    if not key or unit != 'MMPM' or value is None or value <= 0:
        return prefix + ' 类型或单位待核'
    ref = rates.get(key)
    prefix += ' UF%d=%s' % (key, ref)
    notes = []
    if move.mode == '未知':
        notes.append('标准跨快移未重发')
    elif move.mode != 'F' or abs(move.feed-value) > .00005001:
        notes.append('MOM与标准进给冲突')
    if ref is None:
        notes.append('参数待核')
    elif ref == 'RAPID' or abs(value-ref) > .00005001:
        notes.append('MOM与回读数值冲突，驱动待核')
    else:
        notes.append('MOM与回读同值')
    return prefix + ' ' + ' '.join(notes)


def _sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _handler(tool_path):
    # The installed Tcl remains unchanged. Only the named private format
    # uses this wrapper. It observes the feed selected by the MOM runtime.
    base = tool_path.as_posix()
    _require(not any(c in base for c in '{},\r\n'), '资源路径不受支持')
    return ('source {' + base + '/clsf.tcl}\n' +
            r"""rename FEDRAT_output XC10_original_fedrat
proc FEDRAT_output {} {
    set xc10_fields [list {$$} XCFEED]
    set fields {mom_motion_type mom_feed_rate_mode mom_programmed_feed_rate}
    if {[info exists ::mom_motion_type]} {
        switch -- $::mom_motion_type {
            ENGAGE { lappend fields mom_feed_engage_unit mom_feed_engage_value }
            FIRSTCUT { lappend fields mom_feed_first_cut_unit mom_feed_first_cut_value }
        }
    }
    foreach name $fields {
        if {[info exists ::$name] && [set ::$name] ne ""} {
            lappend xc10_fields [set ::$name]
        } else {
            lappend xc10_fields NA
        }
    }
    MOM_output_literal [join $xc10_fields " "]
    XC10_original_fedrat
}
""")


def _resources(root, create=False):
    source = (Path(os.environ['UGII_BASE_DIR'])/'MACH'/'resource'/'tool_path').resolve(strict=True)
    private = root/'tool_path'
    _require(root.is_dir() and root.resolve() == root and root.name.startswith('XC10_')
             and (root/'part.prt').is_file() and (root/'part.prt').resolve() == root/'part.prt'
             and (root/'part.prt').stat().st_nlink == 1, '仅使用新建 XC10_ 私有目录及独立副本')
    handler = private/'xc10_observe.tcl'
    control = private/'template_clsf.dat'
    base = source.as_posix()
    files = {handler: _handler(source), control:
             'CLSF_STANDARD,'+base+'/clsf.tcl,'+base+'/clsf.def\n'
             'XC10_OBSERVE,'+handler.as_posix()+','+base+'/clsf.def\n'}
    if create:
        private.mkdir()
        for path, text in files.items():
            with path.open('x', encoding='ascii', newline='\n') as f:
                f.write(text)
    for path, text in files.items():
        _require(path.resolve() == path and path.read_bytes() == text.encode('ascii'), '私有观察器不符')
    return private


def _capture():
    """Single, controller-dispatched NX batch only, never reached by offline verification."""
    import json
    root = Path(os.environ['XC10_PRIVATE']).absolute()
    private = _resources(root)
    _require(Path(os.environ['UGII_CAM_TOOL_PATH_DIR']).resolve() == private, '未隔离 CLSF 资源')
    run = json.loads((root/'run.json').read_bytes())
    info = json.loads((root/'current.json').read_bytes())
    path = root/'part.prt'
    key = _sha(path)
    _require(key == run['saved_sha256'] and run['complete'] is True
             and run['operations'] == info['operations'] and info['production_release'] is False
             and path.resolve() != Path(run['saved_path']).resolve(), '私有副本或保存回执不符')
    target = root/('observed_' + key + '.cls')
    before, after = root/'before.cls', root/'after.cls'
    for name in (before, after, target, root/'builder.txt'):
        _require(not name.exists() and not name.is_symlink(), '输出已存在')
    import NXOpen as nx
    import NXOpen.CAM
    import NXOpen.UF
    session = nx.Session.GetSession()
    _require(not session.Parts.Work and not session.Parts.Display, '要求独立空白批处理')
    part, status = session.Parts.OpenBaseDisplay(str(path))
    try:
        _require(status.NumberUnloadedParts == 0, '副本未完全载入')
    finally:
        status.Dispose()
    _require(Path(part.FullPath).resolve() == path and part.PartUnits == nx.BasePart.Units.Millimeters,
             '副本身份或单位不符')
    if not session.IsCamSessionInitialized():
        session.CreateCamSession()
    setup = part.CAMSetup
    ops = list(setup.CAMOperationCollection)
    labels = [info['labels'][k] for k in run['operations']]
    _require(len(ops) == len(labels) == len(set(labels)) and {op.Name for op in ops} == set(labels)
             and all(op.AskPathExists() for op in ops), '保存工序、名称或刀位不符')
    by_name = {op.Name: op for op in ops}
    ops = [by_name[label] for label in labels]
    def emit(fmt, output):
        setup.OutputClsf(ops, fmt, str(output), nx.CAM.CAMSetup.OutputUnits.Metric)
    emit('CLSF_STANDARD', before)
    _require(_sha(before) == info['named_cls_sha256'], '重开刀位变化')
    with (root/'builder.txt').open('x', encoding='utf8') as log:
        for name, op in zip(run['operations'], ops):
            builder = setup.CAMOperationCollection.CreateBuilder(op)
            try:
                feeds = builder.FeedsBuilder
                print(name, 'OptimizeFeedRateWhenGenerating', feeds.OptimizeFeedRateWhenGenerating, file=log)
                # Read the actual parameter owner. An inheritance bit alone
                # cannot locate the active parent or diagnose a template rate.
                uf = nx.UF.UFSession.GetUFSession()
                for index in (11, 17, 18, 4006, 4007):
                    try:
                        owner = uf.Param.AskParamDefiner(op.Tag, index)
                        print(name, 'UF', index, 'owner', owner, uf.Obj.AskName(owner),
                              'inherited', uf.Param.IsInherited(op.Tag, index), file=log)
                    except Exception as error:
                        print(name, 'UF', index, 'owner unavailable', str(error), file=log)
                try:
                    opt = feeds.FeedsOptimizationData
                    print(name, 'OptimizationMethod', opt.OptimizationMethod, 'NonCutting',
                          opt.OptimizeNonCuttingFeedRate, file=log)
                except Exception as error:
                    print(name, 'Optimization details unavailable', str(error), file=log)
                for key_name in ('Engage', 'Cut', 'FirstCut', 'Approach', 'Retract', 'Stepover'):
                    setting = getattr(feeds, 'Feed'+key_name+'Builder')
                    print(name, key_name, setting.Value, str(setting.Unit),
                          'inherited', setting.InheritanceStatus, file=log)
            finally:
                builder.Destroy()
    emit('XC10_OBSERVE', target)
    emit('CLSF_STANDARD', after)
    _require(_sha(before) == _sha(after) and _sha(path) == key, '复核改变输入或导出')
    marks = markers(before.read_text(info['label_encoding']), target.read_text(info['label_encoding']),
                    run['operations'])
    print('REVIEW', key, {name: len(values) for name, values in marks.items()})


if __name__ == '__main__':
    # --prepare is only for the controller's private staging directory.
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == '--prepare':
        _resources(Path(sys.argv[2]).absolute(), create=True)
    else:
        _capture()
