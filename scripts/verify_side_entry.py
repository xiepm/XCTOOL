"""Read-only operation-level side-entry diagnostics for a batch or a failed CLSF.

Run from a checkout with Python -B. No NX session, generated output file or
mesh read is required. Only the controller may opt in to --input-ipw.
"""
import argparse
from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
import sys

if __name__=='__main__':
    sys.dont_write_bytecode=True
    root=Path(__file__).resolve().parents[1]
    sys.path[:0]=[str(root/p) for p in ('src','runtime/xc','runtime/p08','runtime/xc/validation')]

import WorkbenchCutWitness as witness
import WorkbenchEntryAudit as entry
import WorkbenchIndexedEntry as indexed
import WorkbenchNcm as ncm
import WorkbenchP4Motion as motion
import WorkbenchP4Recheck as recheck
import WorkbenchWeb as web

MODES={'AlongVector':14,'Arc':7}
ERRORS=(OSError,ValueError,KeyError,TypeError,IndexError,ArithmeticError,AttributeError)
require=entry._require


@dataclass
class Findings:
    name: str
    notes: list=field(default_factory=list)
    differences: list=field(default_factory=list)
    pending: list=field(default_factory=list)

    def show(self):
        print('['+self.name+']')
        for tag,items in (('记录',self.notes),('差异',self.differences),('待核',self.pending)):
            for text in dict.fromkeys(items):
                print('  '+tag+'  '+text)

    @property
    def held(self):
        return bool(self.differences or self.pending)


def _small(path):
    require(path.is_file() and path.resolve()==path and path.stat().st_size<=2_000_000,
            '小回执缺失、链接或超限 '+path.name)
    with path.open('rb') as stream:
        raw=stream.read(2_000_001)
    require(len(raw)<=2_000_000,'小回执超限 '+path.name)
    return raw


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _observed(block):
    """Collect the exported events even when an invalid feed stops the strict R5 check.

    Use the same metric numbers, directed arcs and part transform as the
    motion verifier. This observer has no right to issue a motion clearance.
    """
    head,*lines=block.splitlines()
    frame,=[tuple(motion.numbers(s[5:])) for s in lines if s.startswith('MSYS/')]
    mill,=[motion.numbers(s[12:]) for s in lines if s.startswith('TLDATA/MILL,')]
    require(len(mill)==5 and mill[0]>0 and mill[1]==0 and mill[3:]==[0.,0.],'平刀刀位声明不明')
    indexed._part_tip(frame,(0.,0.,0.))
    require(lines and lines[-1]=='END-OF-PATH' and lines.count('END-OF-PATH')==1,'缺完整工序终点')
    moves=[]
    connectors=set()
    p=feed=feed_line=curve=None
    rapid=metric=step=False
    for number,s in enumerate(lines,2):
        line='L%d'%number
        k,_,v=s.partition('/')
        if k=='PAINT':
            if v.startswith('COLOR,'):
                step=v=='COLOR,36'
            continue
        require((curve is None and not rapid) or k=='GOTO','移动终点中断 '+line)
        if k=='FEDRAT':
            fields=v.split(',')
            metric=metric or fields[:-1]==['MMPM']
            require(metric and fields[:-1] in ([],['MMPM']),'进给单位未证实 '+line)
            feed=float(fields[-1])
            require(math.isfinite(feed) and feed>0,'进给异常 '+line)
            feed_line=line
        elif k=='RAPID':
            require(s=='RAPID','快移声明异常 '+line)
            feed=feed_line=None
            rapid=True
        elif k=='CIRCLE':
            require(p and feed,'弧前无进给 '+line)
            curve=v
        elif k=='GOTO':
            coords=motion.numbers(v)
            require((len(coords)==3 and p is not None or coords[3:]==[0.,0.,1.])
                    and (rapid or feed),'刀轴或进给未证实 '+line)
            q=coords[:3]
            if p is not None:
                arc=entry._arc(curve,p,q,mill[0]) if curve is not None else None
                moves.append((line,p,q,arc,feed,feed_line))
                if step:
                    connectors.add(line)
            else:
                first=line
            p,curve,rapid=q,None,False
        elif k not in ('','MSYS','TLDATA','LOAD','$$ centerline data','END-OF-PATH'):
            raise ValueError('不支持的移动指令 '+line+' '+k)
    require(moves and curve is None and not rapid,'无可复核的连续刀位')
    return head,frame,mill[0],first,moves,connectors


def _segments(moves):
    """Consecutive equal-XY down/up legs. A helical arc is never a drop."""
    groups=[]
    for i,(_,p,q,arc,_,_) in enumerate(moves):
        if arc or p[:2]!=q[:2] or p[2]==q[2]:
            continue
        down=p[2]>q[2]
        if groups and groups[-1][0]==down and groups[-1][2]==i:
            groups[-1]=(down,groups[-1][1],i+1)
        else:
            groups.append((down,i,i+1))
    return groups


def _speed(move):
    return 'RAPID' if move[4] is None else '%g mm/min，来自 %s'%(move[4],move[5])


def _rate(out,rec,move,role):
    if rec is None:
        return
    try:
        ncm._rate(move,rec,role)
    except ValueError:
        out.differences.append('%s %s 要求 %s，实测 %s'%(move[0],role,rec.get(role),_speed(move)))


def _driver(out,data,mode,diameter,rear,length):
    """Read only the declared open-area driver. Ignore dormant length values."""
    if data is None:
        out.pending.append('缺同批绑定 NCM，不能用算前摘要或轨迹推定生效模式')
        return length
    f=data['fields']
    prefix='EngageOpenAreaBuilder.'
    actual=f.get(prefix+'EngRetType')
    out.notes.append('请求 %s (%d)，开区实读 %s，区域及最终退出 %s/%s'%(
        mode,MODES[mode],actual,f.get('RetractAreaBuilder.EngRetType'),f.get('RetractFinalBuilder.EngRetType')))
    if type(actual) is not int or actual!=MODES[mode]:
        out.differences.append('请求模式 %s 与原生模式 %s 不符'%(mode,actual))
        return length
    try:
        field='LengthBuilder' if mode=='AlongVector' else 'ExtendAfterArc'
        item=f[prefix+field]
        if entry._finite(item.get('value')) and item['value']<=0:
            out.differences.append('%s 生效值 %g，未形成正长度试算'%(field,item['value']))
        else:
            observed=ncm._distance(item,diameter)
            require(item['unit']=='mm','请求长度须保留毫米驱动')
            out.notes.append('%s 实读 %.8g mm'%(field,observed))
            if length is not None and abs(observed-length)>1.e-6:
                out.differences.append('请求长度 %.8g mm，生效 %.8g mm'%(length,observed))
            if length is None:
                length=observed
    except ERRORS as exc:
        out.pending.append('引入长度未证实 '+str(exc))
    try:
        clearance=f[prefix+'MinClearanceBuilder']
        span=ncm._distance(clearance,diameter)
        if (type(f[prefix+'MinimumClearance']) is not int or f[prefix+'MinimumClearance']!=2
                or clearance['unit']!='%D' or clearance['value']!=50.):
            out.differences.append('与试算约定的 ExtendOnly 和 50%D 净空不符')
        out.notes.append('开区净空 %.8g mm，放不下时的模式 %s'%(span,f.get(prefix+'IfEngageDoesNotFit')))
    except ERRORS as exc:
        out.pending.append('开区净空未证实 '+str(exc))
    try:
        if mode=='AlongVector':
            vector=f[prefix+'Vector']
            require(len(vector)==3 and all(map(entry._finite,vector)) and rear,'向量或腹板背向缺失')
            if math.dist(vector,rear)>1.e-6:
                out.differences.append('原生矢量 %s 与腹板背向 %s 不符'%(vector,rear))
        elif f[prefix+'StartAtArcCenter'] is not False:
            out.differences.append('弧心起步状态与开区切向延伸不符')
    except ERRORS as exc:
        out.pending.append('有效开区设置未证实 '+str(exc))
    return length


def _features(out,rec,first,moves,links):
    """Report actual short moves, without replacing arcs by their chords."""
    previous=first
    shortest=None
    for move in moves:
        line,p,q,arc,_,_=move
        if not arc:
            distance=math.dist(p,q)
            label='%s→%s，%.8g mm，%s'%(previous,line,distance,_speed(move))
            if shortest is None or distance<shortest[0]:
                shortest=(distance,label)
            if distance<=math.sqrt(3)*.0001:
                out.differences.append('线段低于刀位分辨率 '+label)
            elif rec and all(entry._finite(rec.get(k)) for k in ('in_tolerance','out_tolerance')):
                if distance<=rec['in_tolerance']+rec['out_tolerance']:
                    out.notes.append('直线长度不大于内外公差之和，仅标记复查 '+label)
        if line in links:
            out.notes.append('连接标记 %s→%s，%s'%(previous,line,_speed(move)))
            _rate(out,rec,move,'step_feed')
        previous=line
    if shortest:
        out.notes.append('最短直线 '+shortest[1])


def _lead(out,mode,length,rec,frame,rear,moves,start,stop,links,selected,controls,corner):
    """Observe the straight portion separately from the open arc and cutting pass."""
    if start==stop:
        out.differences.append(moves[start-1][0]+' 后缺开区切入')
        return
    k=start
    if mode=='Arc':
        if not moves[k][3]:
            _rate(out,rec,moves[k],'engage_feed')
            selected[k]='弧前引线'
            k+=1
        if k==stop or not moves[k][3] or moves[k][1][2]!=moves[k][2][2]:
            out.differences.append(moves[start][0]+' 后没有等高引弧')
            return
        arc=moves[k]
        _rate(out,rec,arc,'engage_feed')
        selected[k]='引弧'
        c,_,angle,times=arc[3]
        out.notes.append('%s 引弧 R%g，%.7g°，%s'%(arc[0],c[6],math.degrees(angle),_speed(arc)))
        if times:
            out.differences.append(arc[0]+' 开区引弧包含重复圈')
        if controls and controls['fields'].get('EngageOpenAreaBuilder.EngRetType')==MODES[mode]:
            f=controls['fields']
            try:
                radius=ncm._distance(f['EngageOpenAreaBuilder.RadiusBuilder'],rec['d'])
                requested=f['EngageOpenAreaBuilder.ArcAngle']
                if (not entry._finite(requested) or not 0<requested<360 or radius<=.00016
                        or abs(c[6]-radius)>.00005001
                        or abs(math.radians(requested)-angle)>2*math.asin(.00016/radius)):
                    out.differences.append(arc[0]+' 实际引弧半径或角度与生效 NCM 不符')
            except ERRORS as exc:
                out.pending.append('引弧驱动待核 '+str(exc))
        k+=1
    elif moves[k][3] or k+1<stop and moves[k+1][3] and moves[k][4]==moves[k+1][4]:
        out.differences.append(moves[k][0]+' 切入含圆弧，不能确认 AlongVector')
    if k==stop or moves[k][3] or moves[k][1][2]!=moves[k][2][2] or moves[k][0] in links:
        out.differences.append(moves[start][0]+' 缺等高直线切入')
        return
    first=k
    rate=moves[first][4]
    _rate(out,rec,moves[first],'engage_feed')
    if mode=='Arc':
        try:
            ncm._tangent(arc,moves[first],True)
        except ValueError as exc:
            out.differences.append(str(exc))
    if rec and (not entry._finite(rate) or not entry._finite(rec.get('engage_feed'))
                or abs(rate-rec['engage_feed'])>.000051):
        out.differences.append(moves[first][0]+' 已变为其他进给，不能计为指定引入长度')
        return
    if rec and rec.get('engage_feed')==rec.get('feed'):
        out.pending.append(moves[first][0]+' 切入与切削同速，缺独立分段依据')
        return
    measured=0.
    while k<stop:
        line,p,q,curve,v,_=moves[k]
        if curve or p[2]!=q[2] or v!=rate or line in links:
            break
        selected[k]='弧后延伸' if mode=='Arc' else '矢量引入'
        measured+=math.dist(p,q)
        k+=1
    a=indexed._part_tip(frame,moves[first][1])[0]
    b=indexed._part_tip(frame,moves[k-1][2])[0]
    out.notes.append('%s→%s %s，实际直线 %.8g mm，零件 %s→%s，%s'%(
        moves[first][0],moves[k-1][0],selected[first],measured,a,b,_speed(moves[first])))
    if abs(measured-math.dist(a,b))>.00016:
        out.differences.append(moves[first][0]+' 引线折返或变向，不能累计充作直线长度')
    if rear:
        projection=sum((y-x)*n for x,y,n in zip(a,b,rear,strict=True))
        out.notes.append('沿腹板背向的有符号位移 %.8g mm'%projection)
        if math.dist(b,[x+projection*n for x,n in zip(a,rear,strict=True)])>.00016:
            out.differences.append(moves[first][0]+' 引线与腹板方向不平行')
    if corner:
        j=corner.j
        def distance(pt):
            return max(corner.box[j]-pt[j],pt[j]-corner.box[j+3],0.)
        if distance(b)>=distance(a):
            out.differences.append(moves[first][0]+' 引入方向未接近公共根边范围')
    if length is not None and abs(measured-length)>.00016:
        out.differences.append('%s 请求 %.8g mm，实测 %.8g mm'%(moves[first][0],length,measured))
    if k==stop:
        out.pending.append(moves[first][0]+' 未区分后续切削与引入')
    else:
        _rate(out,rec,moves[k],'feed')


def _groups(out,mode,length,rec,frame,rear,moves,links,controls,corner):
    selected={}
    groups=_segments(moves)
    if not groups or groups[0][0] is False or groups[-1][0] is True:
        out.differences.append('缺成组下降或末次抬刀')
    for n,(down,start,end) in enumerate(groups):
        stop=groups[n+1][1] if n+1<len(groups) else len(moves)
        if n and groups[n-1][0]==down:
            out.differences.append(moves[start][0]+' 进入或离开组被短连接中断')
        if end-start>2:
            out.pending.append(moves[start][0]+' 轴向腿数超过已知进退形态')
        for k in range(start,end):
            move=moves[k]
            line,p,q,_,_,_=move
            if down:
                role='approach_feed' if k==start else 'engage_feed'
                selected[k]='接近' if k==start else '轴降'
            else:
                role='retract_feed' if k==start else 'departure_feed'
                selected[k]='抬刀' if k==start else '离开'
            out.notes.append('%s %s W%g→%g，%s，%s'%(line,selected[k],p[2],q[2],_speed(move),role))
            _rate(out,rec,move,role)
        if down:
            if controls and controls['fields'].get('EngageOpenAreaBuilder.EngRetType')==MODES[mode]:
                f=controls['fields']
                if end-start==2 and f.get('EngageOpenAreaBuilder.HeightFrom')==1:
                    try:
                        height=ncm._distance(f['EngageOpenAreaBuilder.HeightBuilder'],rec['d'])
                        w=moves[end-1][1][2]-moves[end-1][2][2]
                        if abs(w-height)>.00010001:
                            out.differences.append('%s 轴降高度 %.8g mm，开区生效值 %.8g mm'%(
                                moves[end-1][0],w,height))
                    except ERRORS as exc:
                        out.pending.append('轴降高度待核 '+str(exc))
                else:
                    out.pending.append(moves[start][0]+' 开区高度基准或两段下降形态未证实')
            _lead(out,mode,length,rec,frame,rear,moves,end,stop,links,selected,controls,corner)
        else:
            if end-start!=2:
                out.pending.append(moves[start][0]+' 未证实抬刀和离开两段')
            if start:
                prev=moves[start-1]
                point=indexed._part_tip(frame,moves[start][1])[0]
                out.notes.append('%s 后首次抬刀 %s，零件起点 %s，之后 %s'%(
                    prev[0],moves[start][0],point,moves[end][0] if end<len(moves) else '工序结束'))
                if prev[1][2]!=prev[2][2]:
                    out.differences.append(prev[0]+' 抬刀前非等高退出')
                selected.setdefault(start-1,'引出')
                if not prev[3] and start>=2 and moves[start-2][3]:
                    selected.setdefault(start-2,'退弧')
                _rate(out,rec,prev,'retract_feed')
    selected.update({k:'连接' for k,m in enumerate(moves) if m[0] in links})
    return selected


def _stock(out,corner,box,moves,selected,project):
    """Check whole directed move boxes. A mesh can never erase a part contact."""
    i,j,sign=corner.i,corner.j,corner.sign
    level=sign*(corner.box[i]-corner.frame[i])
    top=sign*(box[i+3 if sign>0 else i]-corner.frame[i])
    paths=[]
    for k,role in sorted(selected.items()):
        move=moves[k]
        line,p,q=move[:3]
        envelope=entry._extent(corner.frame,move)
        height=min(p[2],q[2])
        rim=entry._disk_gap(envelope,corner.box,j,corner.radius)
        blank=entry._disk_gap(envelope,box,j,corner.radius)
        floor=entry._disk_gap(envelope,corner.ledge,j,corner.radius)
        label=line+' '+role
        if height-level<=indexed.AXIAL_MARGIN+1.e-10 and min(rim,floor)<=indexed.EDGE_MARGIN+1.e-10:
            out.differences.append('%s 进入目标净空带，距壁 W %.7g mm，壁投影刀缘 %.7g mm，底面 %.7g mm'%(
                label,height-level,rim,floor))
        if height-top>indexed.AXIAL_MARGIN+1.e-10 or blank>indexed.EDGE_MARGIN+1.e-10:
            out.notes.append(label+' 全段在初始毛坯外')
        else:
            paths.append((label,envelope))
    if not paths:
        out.notes.append('已识别的引退段无须借前序 IPW 证明毛坯外净空')
        return
    if not project:
        out.pending.append('未投影上一工步 IPW，不能确认全段净空 '+'、'.join(x for x,_ in paths))
        return
    try:
        gaps=project([box for _,box in paths])
        require(len(gaps)==len(paths),'IPW 间隙结果数量不符')
        for (label,_),gap in zip(paths,gaps,strict=True):
            if not entry._finite(gap):
                out.pending.append(label+' 前序 IPW 未给出有限间隙下界')
                continue
            lower=math.floor(gap*1.e6)/1.e6
            text='%s 前序 IPW 全段间隙下界 %.6f mm，须大于 %g mm'%(
                label,lower,indexed.AXIAL_MARGIN)
            if lower>indexed.AXIAL_MARGIN:
                out.notes.append(text)
            else:
                out.pending.append(text+'，前序依据不足')
    except ERRORS as exc:
        out.pending.append('前序 IPW 投影未完成 '+str(exc))


def _operation(out,block,mode,length,batch=None,input_ipw=False):
    head,frame,diameter,first,moves,links=_observed(block)
    out.notes.append('%d 段，D%g，刀位块 SHA256 %s'%(
        len(moves),diameter,_sha(block.encode('gb18030'))))
    rec=controls=rear=corner=project=None
    if batch:
        folder,state,plan,records,stamps,params,digest=batch
        key=out.name
        rec=records[key]
        step,=[e for e in state['auxiliary'] if e['name']==key and e['retained'] is True]
        require(head==key+',TOOL,'+rec['tool'] and rec['d']==diameter>0 and step['tool']==rec['tool_id'],
                '工序头、刀径或刀具来源不符')
        box,origin=entry._blank(plan,plan['analysis']['bounds'])
        require(math.dist(frame[:3],origin)<.00011,'刀位与装夹原点不符')
        job=state['multiside']
        corner=entry._Shoulder(plan['analysis'],job,step,frame,rec)
        rear=job['web']['rear_axis']
        require(len(rear)==3 and all(map(entry._finite,rear)) and abs(rear[corner.j])==1
                and math.hypot(*rear)==1,'腹板背向与根边坐标不符')
        out.notes.append('算前接近、切入、切削、抬刀、离开进给 mm/min '+str(
            [rec.get(s) for s in ('approach_feed','engage_feed','feed','retract_feed','departure_feed')]))
        if params:
            try:
                row,=[v for v in params['operations'] if v['id']==key]
                require(all(row['record'][k]==v for k,v in rec.items()) and not row['assessment']['errors']
                        and row['record']['depth_basis']['clsf_sha256']==digest,'原生参数与算前或刀位不符')
                controls=ncm.bound_snapshot(key,stamps,{key:row['ncm']})
                ncm.verify_closed_helix(controls,rec,block.splitlines()[1:])
            except ERRORS as exc:
                out.pending.append('原生 NCM 或进给绑定失败 '+str(exc))
        try:
            pos,=[i for i,name in witness.shoulder_prefixes(state) if name==key]
            item,=[s for s in state['stock_steps']['checkpoints'] if s['after']==pos]
            out.notes.append('第 %d 道后输入 IPW，登记 %s 片，SHA256 %s'%(
                pos,item['triangles'],item['mesh_sha256']))
            if input_ipw:
                def project(paths):
                    return witness.approach_gaps(folder,state,step,frame,[],diameter/2,box,digest,paths=paths)
        except ERRORS as exc:
            out.pending.append('上一工步 IPW 身份未绑定 '+str(exc))
    else:
        out.pending.append('仅有刀位观测，未绑定算前进给、装夹和上一工步 IPW')
    expected=_driver(out,controls,mode,diameter,rear,length)
    _features(out,rec,first,moves,links)
    selected=_groups(out,mode,expected,rec,frame,rear,moves,links,controls,corner)
    if corner:
        if controls:
            i=corner.i
            sign=corner.sign
            cfg=plan['config']
            bounds=plan['analysis']['bounds']
            try:
                height=sign*(bounds[i+3 if sign>0 else i]-frame[i])+max(cfg['stock_side'],cfg['stock_top'])
                plane=ncm.shoulder_plane(controls,frame,corner.axis,height,cfg['clearance'])
                out.notes.append('本肩生效安全面 W%.8g'%plane)
                for down,start,end in _segments(moves):
                    index=start if down else end-1
                    point=moves[index][1 if down else 2]
                    if abs(point[2]-plane)>min(.00005,rec['tolerance'])+1.e-10:
                        out.differences.append('%s %s高度 W%.8g，安全面 W%.8g'%(
                            moves[index][0],'接近前' if down else '离开后',point[2],plane))
            except ERRORS as exc:
                out.pending.append('本肩安全面待核 '+str(exc))
        _stock(out,corner,box,moves,selected,project)


def _batch(folder,source,raw,names,out):
    require(source==folder/'cleanup.cls','该 CLS 不是整批原始 cleanup.cls，仅作观察')
    state=json.loads(_small(folder/'stages.json'))
    plan=json.loads(_small(folder/'plan.json'))
    _small(folder/'prepath.json')
    records,stamps=entry.bound_records(source,state,names,_sha(raw))
    params=None
    if (folder/'parameters.json').is_file() and (folder/'current.json').is_file():
        try:
            info=json.loads(_small(folder/'current.json'))
            data=_small(folder/'parameters.json')
            require(info['production_release'] is False and info['operations']==names
                    and info['parameters_sha256']==_sha(data)
                    and info['stages_sha256']==_sha(_small(folder/'stages.json'))
                    and info['prepath_sha256']==state['prepath_sha256'],'保存批次或参数摘要不符')
            candidate=json.loads(data)
            require(candidate['production_release'] is False
                    and [row['id'] for row in candidate['operations']]==names,'保存工序顺序不符')
            params=candidate
        except ERRORS as exc:
            out.pending.append('保存记录未绑定 '+str(exc))
    return folder,state,plan,records,stamps,params,_sha(raw)


def _source(path):
    source=path/'cleanup.cls' if path.is_dir() else path
    require(source.suffix.lower()=='.cls','请输入报告目录或 CLS 文件')
    raw=_small(source)
    if source.name=='named.cls':
        root=source.parent
        current=json.loads(_small(root/'current.json'))
        require(_sha(raw)==current['named_cls_sha256'],'改名刀位摘要不符')
        source=root/'cleanup.cls'
        original=_small(source)
        named=original.split(b'TOOL PATH/')
        for i in range(1,len(named)):
            key,sep,body=named[i].partition(b',TOOL,')
            require(sep,'刀具头不符')
            named[i]=current['labels'][key.decode('gb18030')].encode('gb18030')+sep+body
        require(b'TOOL PATH/'.join(named)==raw,'改名以外出现刀位变化')
        raw=original
    return source,raw


def verify(path,mode,*,length_mm=None,review=None,reopen=None,input_ipw=False):
    require(mode in MODES and (length_mm is None or entry._finite(length_mm) and length_mm>0),
            '模式或请求长度无效')
    path=Path(path).absolute()
    source,raw=_source(path)
    blocks=raw.decode('gb18030').split('TOOL PATH/')[1:]
    names=[block.partition(',TOOL,')[0] for block in blocks]
    keys=[key for key in names if key in web.END.values()]
    require(keys and len(set(names))==len(names),'无受支持台肩或工序重名')
    overall=Findings('批次')
    overall.notes.append('%s，%s，刀位 SHA256 %s'%(source,mode,_sha(raw)))
    if length_mm is None:
        overall.notes.append('未传独立请求长度，按各肩已绑定的生效值对照')
    if len(keys)!=2:
        overall.pending.append('未取得双肩完整工序对')
    batch=result=None
    try:
        batch=_batch(source.parent,source,raw,names,overall)
        # Keep the independent R5 holds. Project the requested move boxes
        # once per shoulder below instead of streaming the same mesh twice.
        result,holds=recheck.shoulder_readback(source.parent,review=review,reopen=reopen,input_ipw=False)
        overall.pending.extend(holds)
        other=[key for key in result['unresolved'] if key not in keys]
        if other:
            overall.pending.append('其他工序待核 '+str(other))
    except ERRORS as exc:
        overall.pending.append('整批或重开依据待核 '+str(exc))
    reports=[]
    for key in keys:
        out=Findings(key)
        reports.append(out)
        if result and key in result['unresolved']:
            out.pending.append('R5 保留 '+result['operations'][key].get('error','前序待核'))
        try:
            _operation(out,blocks[names.index(key)],mode,length_mm,batch,input_ipw is True)
        except ERRORS as exc:
            out.pending.append('本工序观测中断 '+str(exc))
    require(raw==_small(source),'读取期间刀位发生变化')
    return overall,reports


def main(argv=None):
    parser=argparse.ArgumentParser(description='按台肩核对开区试算与实际刀位，只读且不作生产放行')
    parser.add_argument('path',type=Path,help='原批次目录、cleanup.cls、named.cls 或仅供观察的失败 CLS')
    parser.add_argument('--mode',choices=tuple(MODES),required=True)
    parser.add_argument('--length-mm',type=float,help='独立给出的请求长度，缺省取同批有效回读')
    parser.add_argument('--review',type=Path,help='本批生成 review.json')
    parser.add_argument('--reopen',type=Path,help='同项目独立重开 report.json')
    parser.add_argument('--input-ipw',action='store_true',help='主控显式请求逐段流式投影上一工步材料')
    args=parser.parse_args(argv)
    try:
        overall,results=verify(**vars(args))
    except ERRORS as exc:
        print('输入无法复核',exc)
        return 2
    overall.show()
    for row in results:
        row.show()
    held=overall.held or any(row.held for row in results)
    print('仍有差异或待核。' if held else '所列对照未见差异。','本次只读诊断不作生产放行。')
    return int(held)


if __name__=='__main__':
    raise SystemExit(main())
