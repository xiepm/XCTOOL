"""Offline transfer guard for retained, independent CSV bores on a bound NX setup.

Call verify(folder, state, plan) alongside the existing row, tool, milling/cycle
and replay checks. Only original single-operation CLSF and the corresponding
standard programs are read. A ValueError leaves the result pending. No NX, IPW,
machine cycle, controller compensation or physical clearance is certified here.
"""
import hashlib
import math
from pathlib import Path
import re

import WorkbenchCsvBores as bores
import WorkbenchCsvFrame as frame
import WorkbenchCsvMilling as milling
import WorkbenchDatum as datum
import WorkbenchP4Audit as audit
import WorkbenchP4Recheck as qc
import xc_setup_binding as setup


# Existing four-place metric CLSF rounding, independent of modelling tolerance.
_CL = .000051
_Z = (0., 0., 1.)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value):
    _require(type(value) in (float, int) and math.isfinite(value), '非有限或非数值的坐标')
    return float(value)


def _vec(values, size=3):
    _require(isinstance(values, (list, tuple)) and len(values)==size, '坐标维数不符')
    return tuple(_number(v) for v in values)


def _fields(text):
    values = text.split(',')
    _require(all(re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)', v) for v in values),
             '无效的标准刀位数字')
    return tuple(_number(float(v)) for v in values)


def _dot(a, b):
    return sum(x*y for x,y in zip(a,b))


def _diff(a, b):
    return tuple(x-y for x,y in zip(a,b))


def _along(a, b, axis):
    delta = _diff(a,b)
    height = _dot(delta,axis)
    return height, math.dist(delta,tuple(height*x for x in axis))


def _binding(plan):
    cfg = plan['config']
    analysis = plan['analysis']
    bound = setup.validate_request(cfg['setup_binding'])
    body = bound['body']
    blank = bound['blank']
    tags = (bound['part_tag'],bound['mcs_tag'],bound['workpiece_tag'],body['tag'])
    _require(analysis['units']=='mm' and all(type(x) is int and x>0 for x in tags)
             and len(set(tags))==4 and bound['mcs_name'] and bound['workpiece_name']
             and bound['part_tag']==analysis['part_tag'] and body['tag']==analysis['body_tag']
             and _vec(body['bounds'],6)==_vec(analysis['bounds'],6)
             and all(a<b for a,b in zip(body['bounds'][:3],body['bounds'][3:])),
             '工件、装夹、实体或公制包络不符')
    _require(all(plan['workbench_binding']['setup'][k]==cfg[k] for k in
                 ('setup_binding','fixture_offset','mcs_origin'))
             and type(cfg['fixture_offset']) is type(bound['fixture_offset']) is int
             and cfg['fixture_offset']==bound['fixture_offset']
             and _vec(cfg['mcs_origin'])==_vec(bound['mcs_origin']), '装夹或加工原点与计划不一致')
    # Require a measured blank. A missing AutoBlock cannot stand in for a
    # separately bound pre-bore or an unmeasured stock body.
    _require(blank and blank['kind']=='auto_block' and set(blank['offsets'])==set(setup.AXES)
             and all(_number(v)==0. for v in blank['offsets'].values())
             and _vec(blank['bounds'],6)==_vec(body['bounds'],6)
             and all(_number(cfg[k])==0. for k in ('stock_top','stock_bottom','stock_side')),
             '本次退刀复核要求已绑定的净尺寸自动毛坯')
    clearance = bound['clearance']
    _require(clearance, '缺少来源安全平面')
    anchor = _vec(clearance['origin'])
    normal = _vec(clearance['normal'])
    # xc.nx_setup.v1 captures only absolute +Z, with either plane normal sign.
    _require(abs(normal[0])+abs(normal[1])<1.e-8 and abs(abs(normal[2])-1.)<1.e-8
             and abs(setup.apply_config({},bound)['clearance']-_number(cfg['clearance']))<1.e-8,
             '安全平面方向或净空与毛坯不符')
    faces = {v[0]:v for v in body['faces']}
    measured = {v['tag']:v for v in analysis['faces']}
    _require(faces and len(faces)==len(body['faces']) and len(measured)==len(analysis['faces'])
             and set(faces)==set(measured), '装夹实体与分析面集合不符')
    return bound, anchor, normal, faces, measured


def _mouth(seg, faces, measured, top, cycle):
    # Both inventories belong to the original session. Never look up a saved
    # numeric tag in a freshly reopened part. Only cylinder and rim records are
    # compared here, not planar UF boxes with normal-direction padding.
    keys = ('tag','uf_type','point','direction','bounds','radius','radius2','sense')
    center = _vec(seg['center'])
    _require(_vec(seg['axis'])==_Z and abs(center[2]-top)<1.e-6 and ('rim' in seg)==cycle,
             '当前装夹未绑定该刀轴或孔口')
    for field,kind in ([('face_tag',16),('rim',17)] if cycle else [('face_tag',16)]):
        tag = seg[field]
        face = measured[tag]
        _require(type(tag) is int and face['uf_type']==kind
                 and datum._same_values(faces[tag],[face[k] for k in keys])
                 and math.dist(_vec(face['point'])[:2],center[:2])<1.e-6
                 and min(math.dist(_vec(face['direction']),d) for d in (_Z,(0.,0.,-1.)))<1.e-8,
                 '原装夹、柱面或孔口与分析记录不符')
    cylinder = measured[seg['face_tag']]
    rim = measured[seg['rim']] if cycle else cylinder
    _require(abs(_number(rim['bounds'][5])-top)<1.e-6
             and abs(2.*_number(cylinder['radius'])-_number(seg['diameter']))<1.e-6
             and (not cycle or abs(rim['bounds'][2]-cylinder['bounds'][5])<1.e-6),
             '孔口顶面、柱段或直径不符')
    return center


def _coordinates(msys, bound, ev):
    values = _fields(msys[5:])
    _require(len(values)==9, '缺少完整的 MSYS')
    offset,u,v = values[:3],values[3:6],values[6:]
    w = tuple(u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3] for i in range(3))
    origin = _vec(bound['mcs_origin'])
    _require(_vec(ev.get('mcs_origin',(0.,0.,0.)))==origin, '工序局部原点与装夹不一致')
    # Same row convention as P4Motion.inspect_block. A transformed centre alone
    # is insufficient: v1 does not bind a rotated MCS.
    milling.checked_origin([msys],dict(mcs_origin=origin))

    def world(vector, *, point=False):
        rotated = tuple(_dot(row,vector) for row in (u,v,w))
        return tuple(x+y for x,y in zip(offset,rotated)) if point else rotated

    return world


def _header(lines, ev, tool):
    p = tool['parameters']
    expected = 'TOOL PATH/'+ev['name']+',TOOL,'+tool['name']
    _require(lines and lines[0]==expected and ev['tool']==tool['source_id']
             and type(p['TlNumberBuilder']) is type(p['TlAdjRegBuilder']) is int
             and p['TlNumberBuilder']>0, '工序或刀具不符')
    data = qc.canonical('\n'.join(lines))
    _require(data[1].startswith('TLDATA/') and data[2].startswith('MSYS/')
             and data[3]=='LOAD/TOOL,%d,ADJUST,%d'%(p['TlNumberBuilder'],p['TlAdjRegBuilder']),
             '单刀刀型、局部坐标系或刀号不符')
    prefix, = [k for k in ('TLDATA/MILL,','TLDATA/DRILL,MILL,') if data[1].startswith(k)]
    values = _fields(data[1][len(prefix):])
    _require(len(values)==5 and values[0]>0 and abs(values[0]-_number(p['TlDiameterBuilder']))<_CL,
             '实际刀径与刀位不符')
    return data[2], data[4:-1]


def _cycle(cmds, lines, ev, world, mouth, axis):
    origin = ev['cycle_origin']
    segment = ev['segment']
    _require(len(cmds)==7 and cmds[2].startswith('CYCLE/') and cmds[3].startswith('GOTO/')
             and cmds[4]=='CYCLE/OFF' and segment==bores.cycles.target(origin,ev['source'])
             and _vec(origin['center'])==mouth and _vec(origin['axis'])==axis,
             '循环边界、目标或原始入口不符')
    expanded,cycle = qc.cycle_motion('\n'.join(lines),segment)
    _require(cycle and cycle==ev['full']['cycle'] and _vec(cycle['axis'])==axis
             and math.dist(world(_vec(cycle['entry']),point=True),mouth)<=.0002
             and abs(_number(cycle['feedto'])+_number(segment['depth']))<.00015
             and abs(_number(cycle['rate'])-_number(ev['actual']['feed']))<.000051,
             '循环入口、刀尖深度、进给或原回放不符')
    # CLEAR is relative to the mouth. It is not the transfer plane. The
    # original AUTO return is checked by cycle_motion; no controller timing
    # or deep-drill intermediate timing is reconstructed.
    entry = world(_vec(cycle['entry']),point=True)
    return entry[2]+cycle['feedto'],sum(v.startswith('GOTO/') for v in expanded.splitlines())


def _mill(cmds, points, ev, tool, previous, world, mouth, axis, top):
    _require(len(points)>=4 and cmds[2]=='RAPID' and cmds[3].startswith('GOTO/')
             and cmds[-3].startswith('GOTO/') and cmds.count('RAPID')==3,
             '进退刀之间有额外快速移动或缺少接近段')
    # No hidden modal rapid, unmatched arc or active compensation on retract.
    feed = arc = comp = False
    for line in cmds[4:-2]:
        if line.startswith('GOTO/'):
            _require(feed, '快速接近后缺少进给指令')
            arc = False
            continue
        _require(not arc, '圆弧缺少终点')
        if line.startswith('CIRCLE/'):
            values,sep,times = line[7:].partition(',TIMES,')
            c = _fields(values)
            _require(feed and len(c)==11 and c[6]>0 and (not sep or times.isdecimal() and int(times)>0)
                     and world(c[3:6]) in (axis,tuple(-x for x in axis)), '圆弧轴向或边界不符')
            arc = True
        elif line.startswith('FEDRAT/'):
            rate = line[7:]
            speed, = _fields(rate[5:] if rate.startswith('MMPM,') else rate)
            _require(speed>0, '进给无效')
            feed = True
        elif line=='CUTCOM/OFF' and comp:
            comp = False
        elif line=='CUTCOM/LEFT,%d,XYPLAN'%tool['parameters']['TlAdjRegBuilder'] and not comp:
            comp = True
        else:
            raise ValueError('未绑定的孔铣移动或刀补指令')
    _require(feed and not arc and not comp, '退刀前的轨迹或补偿未结束')
    depth = _number(ev['effective']['target_depth'])
    diameter = _number(ev['effective']['target_diameter'])
    cutter = _number(tool['parameters']['TlDiameterBuilder'])
    bottom = mouth[2]-depth
    stop,radial = _along(points[1],mouth,axis)
    descent,lateral = _along(points[1],points[0],axis)
    _require(0.<cutter<diameter and depth>0. and descent<0. and lateral==0.
             and abs(points[-2][2]-bottom)<_CL and abs(min(q[2] for q in points)-bottom)<_CL
             and abs(min(ev['levels_mm'])-bottom)<.0003
             and all(_along(q,mouth,axis)[1]<=(diameter-cutter)/2+.0003 for q in points),
             '孔铣快速接近、末段退刀起点或目标范围不符')
    mode = ev['depth_control']
    if mode=='HelicalAndSpiral':
        _require(points[1][2]>=top and abs(stop-_number(ev['actual']['top_offset']))<_CL,
                 '开粗快速接近与原上偏置不符')
    else:
        # Floor and wall passes can enter below the stock top only through
        # the preceding verified cut of this occurrence.
        _require(previous and previous['feature']==ev['feature'] and previous['segment']==ev['segment']
                 and previous['retained'] is True and previous['full']['passed'] is True
                 and previous['full']['source_sha256']==previous['clsf_sha256'],
                 '缺少同孔前序刀位')
        prior = previous['effective']
        cleared = _number(prior['target_depth'])
        _require(-stop<=cleared+_CL and radial+cutter/2<=_number(prior['target_diameter'])/2+_CL,
                 '快速接近越过前序孔径或已加工深度')
        if mode=='LevelCount':
            link = ev['entry_from_rough']
            local = tuple(x-cleared*d for x,d in zip(mouth,axis))
            _require(previous['depth_control']=='HelicalAndSpiral'
                     and link['operation']==previous['name'] and link['hash']==previous['clsf_sha256']
                     and _number(link['starting_depth'])==cleared
                     and math.dist(_vec(ev['floor_origin']),local)<1.e-6
                     and abs(cleared+_number(ev['hole']['depth'])-depth)<1.e-6
                     and stop > -cleared, '清底局部原点或开粗衔接不符')
        else:
            _require(mode=='AxialStepover' and previous['depth_control']==(
                     'AxialStepover' if 'derived_from' in ev else 'LevelCount'),
                     '孔侧缺少清底或已留存的原始孔侧')
            if 'derived_from' in ev:
                _require(ev['derived_from']==previous['name'] and ev['tool']==previous['tool']
                         and ev['parent_clsf_sha256']==previous['clsf_sha256'],
                         '派生孔侧接近段未绑定原始孔侧')
    return min(q[2] for q in points)


def _motion(binding, ev, tool, lines, previous):
    bound,anchor,normal,faces,measured = binding
    seg = ev['segment']
    axis = _vec(seg['axis'])
    top = bound['body']['bounds'][5]
    mouth = _mouth(seg,faces,measured,top,'cycle_origin' in ev)
    msys,cmds = _header(lines,ev,tool)
    world = _coordinates(msys,bound,ev)
    _require(cmds[0]=='RAPID' and cmds[1].startswith('GOTO/')
             and cmds[-2]=='RAPID' and cmds[-1].startswith('GOTO/'), '首末刀位必须显式快速移动')
    points = []
    for line in cmds:
        if not line.startswith('GOTO/'):
            continue
        v = _fields(line[5:])
        _require(len(v)==6 and world(v[3:])==axis or len(v)==3 and points,
                 '首点未定轴或刀轴改变')
        points.append(world(v[:3],point=True))
    _require(len(points)>=3 and all(abs(_dot(_diff(q,anchor),normal))<_CL
                                    for q in (points[0],points[-1])), '首末刀位偏离本次安全平面')
    rise,side = _along(points[-1],points[-2],axis)
    # Both endpoints come from the same file. The setup rounding bound is
    # not an allowance for even a small explicit lateral rapid.
    _require(rise>0 and side==0., '末段未沿刀轴正向竖直退刀')
    if 'cycle_origin' in ev:
        _require('inherited' not in ev and len(points)==3, '循环和孔铣身份冲突')
        low,replayed = _cycle(cmds,lines,ev,world,mouth,axis)
    else:
        _require('inherited' in ev and ev['full']['cycle'] is None, '缺少已支持的原孔铣或循环证据')
        low = _mill(cmds,points,ev,tool,previous,world,mouth,axis,top)
        replayed = len(points)
    _require(ev['full']['motions']==replayed, '原始移动与独立回放数量不符')
    return low,len(points)


def check_motion(plan, ev, tool, lines, previous=None):
    """Check one bound CLSF, returning the lowest absolute tip Z and GOTO count.

    previous must be the verified preceding operation. This function does not
    prove retention, provenance, file hashes or order. Use verify for a batch.
    """
    try:
        return _motion(_binding(plan),ev,tool,lines,previous)
    except (KeyError,AttributeError,IndexError,TypeError,ArithmeticError) as exc:
        raise ValueError('孔进退刀证据不完整') from exc


def _read(folder, name, digest):
    path = folder/(name+'.cls')
    _require(path.resolve()==path and path.is_file(), '缺少独立刀位 '+name)
    with path.open('rb') as stream:
        data = stream.read(2097153)
    _require(len(data)<=2097152 and hashlib.sha256(data).hexdigest()==digest,
             '刀位超出小回执范围或摘要不符 '+name)
    return data.decode('gb18030')


def _program(folder, state, stage, entries, singles, checks, support):
    record = state[stage]
    blocks = _read(folder,stage,record['clsf_sha256']).split('TOOL PATH/')
    motion = record['motion']
    _require(not blocks[0].strip() and len(blocks)==len(entries)+1 and motion['unresolved']==[]
             and set(motion['operations'])=={e['name'] for e in entries}, '合并程序与移动检查范围不符')
    previous = None
    for ev,block in zip(entries,blocks[1:]):
        name = ev['name']
        low,count = checks[name]
        check = motion['operations'][name]
        _require(check['clear'] is True and check['refixture'] is False and check['points']==count
                 and _vec(check['axis'])==_Z and abs(_number(check['support_projection_mm'])-support)<1.e-6
                 and low>support and abs(_number(check['plate_clearance_mm'])-(low-support))<1.e-6,
                 '本次装夹、支承平面或刀尖投影不符 '+name)
        text = 'TOOL PATH/'+block
        single = singles[name]
        _require(text.splitlines()[0]==single[0], '合并程序工序或刀具改变 '+name)
        actual = qc.canonical(text)
        expected = qc.canonical('\n'.join(single))
        context = (ev['feature'],ev['tool'],ev['full']['parent_readback'][2],expected[1:4])
        if not any(s.startswith('LOAD/') for s in actual):
            _require(previous==context, '缺少同孔连续用刀证据 '+name)
            del expected[3]
        _require(actual==expected, '合并程序与已复核单刀移动不符 '+name)
        previous = context


def _verify(folder, state, plan):
    binding = _binding(plan)
    group = state['csv_frame']
    originals = group['steps']
    children = state.get('auxiliary',[])
    entries = originals+children
    names = [e['name'] for e in entries]
    planned = [(r['feature_id'],a) for r in frame.ordered(plan) for a in r['stages']]
    _require(originals and not state['rows'] and not group.get('failures')
             and state['production_release'] is group['production_release'] is False
             and group['planned']==len(originals) and [(e['feature'],e['source']) for e in originals]==planned
             and names==state['operations'] and names[:len(originals)]==state['original_operations']
             and len(names)==len(set(names)) and len(set(e['clsf_sha256'] for e in entries))==len(entries)
             and state['final_verification']==('cleanup' if children else 'original'),
             '原行、留存刀位或最终程序范围不符')
    catalog = {e['name']:e for e in originals}
    if children:
        import WorkbenchBoreFinish as finish
        _require(len(children)==1 and finish.closes(state,originals[-1]), '派生孔侧未绑定原始末刀')
    if any('cycle_origin' in e for e in entries):
        bores.verify_hole_chain(plan,state)
    fixture = state['fixture']
    gap = _number(fixture['gap_mm'])
    _require(fixture['model']=='virtual_test_plate' and gap>0, '未核实本次虚拟底板')
    support = plan['analysis']['bounds'][2]-gap
    previous = assembly = None
    singles,checks = {},{}
    for ev in entries:
        name = ev['name']
        _require(re.fullmatch(r'(?:CV_[0-9]{2}_[0-9]{2}|REST_BORE_[0-9]{2})',name)
                 and ev['retained'] is True and not ev.get('error') and not ev.get('rolled_back')
                 and not ev['raw_diagnostics'], '缺少已留存的原工序')
        tool, = [t for t in state['tools'] if t['source_id']==ev['tool']]
        proof = ev['full']
        frame.require_guard(ev)
        _require(audit._verified_entry(name,proof) and proof['passed'] is proof['matched'] is True
                 and proof['production_release'] is False and proof['import_code']==0
                 and proof['part_tags']==[plan['analysis']['body_tag']]
                 and type(proof['guard_tags'][0]) is int and proof['guard_tags'][0]>0,
                 '回放身份、工件或底板不符 '+name)
        parents = proof['parent_readback']
        _require(len(parents)==4 and [p[0] for p in parents]==proof['parents']
                 and all(len(p)==4 and p[:2]==p[2:] and type(p[1]) is int and p[1]>0
                                        for p in parents[2:])
                 and parents[2][0]==tool['name'] and ('tag' not in tool or tool['tag']==parents[2][1]),
                 '刀具或几何父节点变化 '+name)
        setup_key = (proof['guard_tags'],parents[3])
        _require(assembly is None or assembly==setup_key, '工序间装夹关系变化 '+name)
        assembly = setup_key
        lines = singles[name] = _read(folder,name,ev['clsf_sha256']).splitlines()
        if 'inherited' in ev:
            if name in catalog:
                bores.verify_preceding(ev,catalog,names)
                cut = ev
            else:
                cut = dict(ev,source=originals[-1]['source'])
            bores.verify_depth(plan,cut)
            _require(milling.validate_path(lines,cut,tool)==ev['levels_mm'], '原孔铣切削层不符 '+name)
        else:
            bores.cycles.path(lines,tool,ev,plan['analysis']['bounds'])
        checks[name] = _motion(binding,ev,tool,lines,previous)
        previous = ev
    _program(folder,state,'original',originals,singles,checks,support)
    if children:
        _program(folder,state,'cleanup',entries,singles,checks,support)
    return tuple(names)


def verify(folder, state, plan):
    """Validate all retained transfers, or raise ValueError for review.

    Use before accepting either the generated or the re-opened standard
    program. On re-open the caller must still verify the native setup and
    equality of the re-exported program with the retained stage digest.
    """
    try:
        return _verify(Path(folder).resolve(), state, plan)
    except (KeyError,AttributeError,IndexError,TypeError,ArithmeticError,OSError,ValueError) as exc:
        raise ValueError('孔进退刀待核 · '+str(exc)) from exc
