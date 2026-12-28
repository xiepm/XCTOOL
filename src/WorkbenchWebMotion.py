"""Read-only, operation-local accounting for validated indexed web CLSF.

No IPW triangles, inferred rapid speed, cutting-force estimate, or path edits.
Projection overlap between levels is deliberately separate from a retrace.
"""
from collections import Counter,defaultdict
import hashlib
import json
import math

import WorkbenchIndexedEntry as entry


def require(ok,reason):
    if not ok:raise ValueError('腹板刀位分解 · '+reason)


def _union(spans,lo,hi):
    """Return prior coverage of this interval, counting each part at most once."""
    covered=0
    out=[]
    a,b=lo,hi
    for p,q in spans:
        if q<a or p>b:
            out.append((p,q))
        else:
            covered+=max(0,min(q,hi)-max(p,lo))
            a,b=min(a,p),max(b,q)
    spans[:]=out+[(a,b)]
    return covered


class Coverage:
    """One cutter, one frame, one support and operation. No cross-frame credit."""
    def __init__(self):
        self.spans=defaultdict(list)
        self.exact=set()

    def add(self,p,q,circle,length):
        # All positions are literal four-place NX export values. Never snap
        # a neighbouring line or invent the swept chord of a circular move.
        z=p[2]
        require(z==q[2],'非同层走刀')
        ends=(p[:2],q[:2])
        if circle:
            c,turns=circle
            # Only identical arcs (including their reversed traversal).
            # The complementary arc has a different directed start.
            directed=ends if c[5]<0 else ends[::-1]
            key=('arc',c[0],c[1],c[6],turns,directed)
        else:
            key=('line',tuple(sorted(ends)))
        exact=(key,z) in self.exact
        projected=(key,None) in self.exact
        self.exact.update(((key,z),(key,None)))
        if circle or not length:
            return length*exact,length*(projected and not exact),exact
        raw=(*p[:2],*q[:2])
        scaled=[round(v*10000) for v in raw]
        require(all(n/10000==v for n,v in zip(scaled,raw)),'导出坐标超出已验证小数位')
        x,y,u,v=scaled
        dx,dy=u-x,v-y
        g=math.gcd(dx,dy)
        if dx<0 or (dx==0 and dy<0):g=-g
        dx,dy=dx//g,dy//g
        line=(dx,dy,x*dy-y*dx)
        lo,hi=sorted((x*dx+y*dy,u*dx+v*dy))
        same=_union(self.spans[line,z],lo,hi)
        any_level=_union(self.spans[line,None],lo,hi)
        require(0<=same<=any_level<=hi-lo,'同层与投影覆盖区间不符')
        return length*same/(hi-lo),length*(any_level-same)/(hi-lo),exact


def envelope(frame,bounds,radius):
    """Initial axis-aligned block in the validated orthogonal tool frame."""
    entry._part_tip(frame,(0.,0.,0.))
    require(len(bounds)==6 and all(math.isfinite(x) for x in bounds)
            and all(bounds[i]<bounds[i+3] for i in range(3))
            and math.isfinite(radius) and radius>0,'毛坯或刀具尺寸无效')
    u,v=frame[3:6],frame[6:9]
    w=tuple(u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3] for i in range(3))
    box=[]
    for column in zip(u,v,w):
        i,=[j for j,x in enumerate(column) if x]
        box.append(sorted((bounds[i+k]-frame[i])*column[i] for k in (0,3)))
    pad=radius+entry.EDGE_MARGIN
    return box[2][1],[(lo-pad,hi+pad) for lo,hi in box[:2]]


def _outside(p,q,circle,limits):
    # Sufficient separation only. With an arc use the entire supporting
    # circle's box. Endpoints alone cannot prove the arc stayed outside.
    for i,(lo,hi) in enumerate(limits):
        if circle:
            c,_=circle
            a,b=c[i]-c[6],c[i]+c[6]
        else:
            a,b=sorted((p[i],q[i]))
        if b<lo or a>hi:return True
    return False


def trace(lines,top,limits=()):
    """One call per operation after entry.block. Positioning before first GOTO is unknown."""
    minutes,mm,counts,entries=Counter(),Counter(),Counter(),Counter()
    visits=[]
    outside_only=[]
    fingerprints=set()
    coverage=Coverage()
    peak={}
    point=arc=rate=None
    rapid=metric=False
    above=above_mm=outside=outside_mm=0.
    same=projected=exact=repeat_time=0.
    exact_count=duplicates=empty=incomplete=0
    visit=None
    require(math.isfinite(top),'无效毛坯高度')

    def close():
        nonlocal duplicates,empty,incomplete
        if visit is None:return
        if not visit['steps'] or visit['minutes']<=0 or not visit['lateral']:empty+=1
        if min(visit['start'][2],visit['end'][2])<=top:incomplete+=1
        if visit['steps'] and visit['outside_only']:outside_only.append(visit['index'])
        signature=visit.pop('path').digest()
        if signature in fingerprints:duplicates+=1
        fingerprints.add(signature)
        visits.append(visit)

    for i,line in enumerate(lines,1):
        key,_,body=line.partition('/')
        require(arc is None or key=='GOTO','圆弧缺少紧邻终点')
        if key=='RAPID':
            require(not rapid,'重复快速定位指令')
            rapid,rate=True,None
        elif key=='FEDRAT':
            require(not rapid,'快速定位中切换进给')
            if body.startswith('MMPM,'):metric=True
            require(metric,'仅支持每分钟毫米')
            rate,=entry.numbers(body.removeprefix('MMPM,'))
            require(rate>0,'无效进给')
        elif key=='CIRCLE':
            require(not rapid and point is not None,'圆弧起点无效')
            arc=body
        elif key=='GOTO':
            pos=entry.numbers(body)
            require((len(pos)==3 or pos[3:]==[0.,0.,1.]) and (rapid or rate is not None),
                    '刀轴或进给未知')
            q=tuple(pos[:3])
            if rapid:
                close()
                visit=dict(index=len(visits)+1,start=q,end=q,deepest=q[2],steps=0,
                           minutes=0.,lateral=False,outside_only=True,path=hashlib.sha256())
                if point is not None:
                    mm['rapid']+=math.dist(point,q)
                    counts['rapid']+=1
                point,rapid=q,False
                continue
            require(point is not None and visit is not None,'缺少首个定位')
            dz=q[2]-point[2]
            circle=None
            if arc:
                c,_,sweep,times=entry.arc_data(arc,point,q)
                turns=int(times or 1)
                circle=(c,turns)
                length=math.hypot(c[6]*(sweep+(turns-1)*math.tau),dz)
                require(dz<=0,'未支持上升螺旋')
                kind='helix' if dz else 'level'
                if dz:entries[q[2]]+=1
            else:
                length=math.dist(point,q)
                if not dz:kind='level'
                elif point[:2]!=q[:2]:kind='ramp'
                else:kind='descent' if dz<0 else 'return'
            t=length/rate
            require(math.isfinite(t),'非有限运动时长')
            minutes[kind]+=t
            mm[kind]+=length
            counts[kind]+=1
            if kind not in peak or peak[kind]['minutes']<t:
                peak[kind]=dict(line=i,start=point,end=q,mm=length,minutes=t,feed=rate)
            visit['steps']+=1
            visit['minutes']+=t
            visit['lateral']|=bool(circle or point[:2]!=q[:2])
            visit['deepest']=min(visit['deepest'],q[2])
            visit['end']=q
            visit['path'].update(repr((point,q,arc,rate)).encode('ascii'))
            lo,hi=sorted((point[2],q[2]))
            frac=0. if hi<=top else 1. if lo>=top else (hi-top)/(hi-lo)
            above+=t*frac
            above_mm+=length*frac
            radial=_outside(point,q,circle,limits)
            if radial:frac=1.
            # A tangent or an uncertain crossing must not flag the entire visit.
            visit['outside_only']&=radial or lo>top+entry.AXIAL_MARGIN
            outside+=t*frac
            outside_mm+=length*frac
            if kind=='level' and length:
                a,b,full=coverage.add(point,q,circle,length)
                same+=a
                projected+=b
                exact+=length*full
                exact_count+=int(full)
                repeat_time+=a/rate
            point,arc=q,None
        elif key not in ('TLDATA','MSYS','PAINT','LOAD','$$ centerline data','END-OF-PATH',''):
            raise ValueError('腹板刀位分解不支持 '+key)
    require(point is not None and not rapid and arc is None,'刀位未结束')
    close()
    return dict(minutes=minutes,mm=mm,counts=counts,entries=entries,peak=peak,
                above=above,above_mm=above_mm,outside=outside,outside_mm=outside_mm,
                same_mm=same,projected_mm=projected,exact_mm=exact,exact_count=exact_count,
                same_minutes=repeat_time,visits=len(visits),repeated_visits=duplicates,
                outside_only_visits=len(outside_only),outside_indices=outside_only,
                axial_only_visits=empty,incomplete_visits=incomplete,longest=max(visits,key=lambda v:v['minutes']))


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()


def _face_keys(analysis):
    """Use raw dimensions and face/edge adjacency. Session-local tags are only joins."""
    faces=analysis['faces']
    edges=analysis['edges']
    require(analysis['units']=='mm' and faces and edges and analysis['native_volume_mm3']>0,
            '缺少实体几何证据')
    face={v['tag']:_digest([v[k] for k in ('uf_type','bounds','point','direction','normal','radius',
                                         'radius2','sense','uv_bounds')]) for v in faces}
    require(len(face)==len(faces) and len({e['tag'] for e in edges})==len(edges),'重复面或边编号')
    joins=defaultdict(set)
    edge={}
    for e in edges:
        require(e['body_tag']==analysis['body_tag'] and e['face_tags'],'边与实体不匹配')
        for t in e['face_tags']:joins[t].add(e['tag'])
        edge[e['tag']]=_digest([e['kind'],e['linear'],e['circular'],sorted(e['vertices']),
                               sorted(face[t] for t in e['face_tags'])])
    require(all(joins[v['tag']]==set(v['edge_tags']) for v in faces),'面边关联不一致')
    return {str(v['tag']):(face[v['tag']],sorted(edge[t] for t in v['edge_tags'])) for v in faces}


def geometry_key(analysis):
    topology=sorted(_face_keys(analysis).values())
    return _digest([analysis['units'],analysis['bounds'],analysis['native_volume_mm3'],topology])


def sample_key(analysis,samples):
    faces=_face_keys(analysis)
    require(set(faces)==set(samples) and all(samples.values()),'面与测点记录不完整')
    require(all(len(p)==6 and all(type(x) in (int,float) and math.isfinite(x) for x in p)
                and any(p[3:]) for points in samples.values() for p in points),'测点坐标或法向无效')
    return _digest(sorted(_digest([faces[k],sorted(points)]) for k,points in samples.items()))


def _controls(plan,job,audit):
    common=('name','tool_id','builder','subtype','kind','material','d','fl','flutes','length','radius',
            'rpm','feed','approach_feed','engage_feed','retract_feed','traverse_feed_raw','allowance',
            'in_tolerance','out_tolerance','tolerance','depth','collision_check','ipw_check')
    milling=('wall_stock','floor_stock','stepdown','stepover','step_feed','departure_feed',
             'closed_helix_setting','closed_ramp_setting')
    lookup=plan['process_lookup']
    cfg=plan['config']
    setup=cfg['setup_binding']
    frames=[(f['axis'],f['support'],f['station']) for f in job['fixtures']]
    controls=[]
    for row in audit['operations']:
        rec=row['record']
        keys=common+milling if rec['builder']=='CavityMillingBuilder' else common
        require(row['id']==rec['name'] and rec['tool_id'],'缺少工序和刀具对应关系')
        controls.append([rec[k] for k in keys])
    return _digest([plan['analysis']['nx_release'],lookup['context'],lookup['tool_library']['sha256'],
                    setup['blank'],setup['mcs_origin'],setup['fixture_offset'],setup['clearance'],
                    cfg['clearance'],job['origin'],frames,controls])


def evidence_issues(a,b):
    """Report disqualifiers only. Callers still require native proof and both densities."""
    issues=[]
    for k in ('geometry','prefix','input_mesh','controls','samples'):
        value=a.get(k)
        if (not isinstance(value,str) or len(value)!=64 or any(c not in '0123456789abcdef' for c in value)
                or value!=b.get(k)):issues.append(k)
    if not a.get('operations') or list(a['operations'])!=list(b.get('operations',{})):
        issues.append('operations')
    for report in (a,b):
        for name,row in report.get('operations',{}).items():
            for k in ('repeated_visits','axial_only_visits','incomplete_visits','outside_only_visits'):
                if type(row.get(k)) is not int or row[k]!=0:issues.append(name+'.'+k)
    return issues


def paired_deltas(control,trial):
    """Trial minus control after the caller has verified both native rechecks."""
    issues=evidence_issues(control,trial)
    require(not issues,'对照证据不一致 '+', '.join(issues))
    require(all(p.get('diagnostic_only') is True and p.get('production_release') is False
                and {'ROUGH_SIDE','FINISH_SIDE'}<=set(p['operations']) for p in (control,trial)),
            '缺少完整粗精试算')
    result={}
    for name,a in control['operations'].items():
        b=trial['operations'][name]
        diff={}
        for key in ('nx','feed','visits','outside','outside_mm','above_mm','rapid_mm','same_mm',
                    'same_minutes','exact_mm','projected_mm'):
            # Counter returns zero for a measured operation with no second rapid.
            x,y=[r['mm']['rapid'] if key=='rapid_mm' else r[key] for r in (a,b)]
            require(all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in (x,y))
                    and (key not in ('nx','feed','visits') or min(x,y)>0),'对照缺失 '+name+' '+key)
            diff[key]=y-x
        result[name]=diff
    return result


def benchmark(state,read,audit,plan,samples):
    """Optional transient report after the web replay. No change to stored receipts."""
    names=state['operations']
    job=state['multiside']
    minutes=state['index_measurement']['minutes']
    require(state['final_verification']=='cleanup' and state['production_release'] is False
            and state['original']['motion']['unresolved']==state['cleanup']['motion']['unresolved']==[]
            and len(names)==len(minutes) and len(names)==len(set(names))
            and all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in minutes),
            '工序顺序、时间或试算状态异常')
    raw=read('before_labels.cls',state['cleanup']['clsf_sha256'])
    original=read('original.cls',state['original']['clsf_sha256'])
    blocks=raw.split(b'TOOL PATH/')
    require(not blocks[0] and [x.partition(b',TOOL,')[0].decode('ascii') for x in blocks[1:]]==names
            and raw.startswith(original+b'TOOL PATH/') and original.count(b'TOOL PATH/')==len(state['original_operations']),
            '刀位与粗后前缀不一致')
    blank=plan['config']['setup_binding']['blank']
    require(blank['kind']=='auto_block','需有初始毛坯')
    prior={}
    result={}
    for ev in state['auxiliary']:
        name=ev['name']
        i=names.index(name)
        rec=audit['operations'][i]['record']
        header,*lines=blocks[i+1].decode('gb18030').splitlines()
        require(state['cleanup']['motion']['operations'][name]['clear'] is True
                and header==name+',TOOL,'+rec['tool'] and rec['tool_id']==ev['tool']
                and rec['kind']=='flat' and rec['radius']==0.,'刀位刀具不一致 '+name)
        proof=entry.block(lines,prior,blank['bounds'],ev,job['origin'],rec)
        frame,=[entry.numbers(l[5:]) for l in lines if l.startswith('MSYS/')]
        top,limits=envelope(frame,blank['bounds'],rec['d']/2)
        row=trace(lines,top,limits)
        require(abs(row['minutes']['helix']-proof['helix_minutes'])<=.000001
                and sum(row['entries'].values())==proof['above_blank']+proof['earlier_sweep'],
                '实测螺旋与进刀回读不一致 '+name)
        row.update(nx=minutes[i],feed=math.fsum(row['minutes'].values()),cut=ev['length'],proof=proof)
        result[name]=row
    index=names.index('ROUGH_SIDE')
    inputs=[s for s in state['stock_steps']['checkpoints'] if s['after']==index]
    require(len(inputs)==1 and inputs[0]['triangles']>0 and inputs[0]['volume_mm3']>0,
            '缺开粗前单一输入毛坯')
    prefix=b'TOOL PATH/'.join(blocks[:index+1])
    return dict(operations=result,diagnostic_only=True,production_release=False,
                geometry=geometry_key(plan['analysis']),prefix=hashlib.sha256(prefix).hexdigest(),
                controls=_controls(plan,job,audit),samples=sample_key(plan['analysis'],samples),
                input_mesh=inputs[0]['mesh_sha256'])
