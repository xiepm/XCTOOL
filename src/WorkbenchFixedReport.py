"""Inspection panel for orthogonal fixed-axis paths. No production release."""
import json
import math
from html import escape

LABELS={(0,0,-1):'−Z',(1,0,0):'+X',(-1,0,0):'−X',(0,1,0):'+Y',(0,-1,0):'−Y',(0,0,1):'+Z'}
REGIONS={'BACK':'背面找平','LEFT':'左侧壁与台肩','RIGHT':'右侧壁与台肩','TOP':'顶面找平',
         'FLANGE':'翼板外形与倒角','WEB':'腹板开粗','REST_WEB':'腹板精修',
         'REST_LEFT':'左台肩清根','REST_RIGHT':'右台肩清根','REST_RADIUS':'底角圆弧'}


def setup_label(axis,model=None):
    if len(axis)!=3 or not all(map(math.isfinite,axis)) or abs(math.hypot(*axis)-1.)>1.e-5:
        raise ValueError('无效定轴方向')
    for key,label in LABELS.items():
        if math.dist(key,axis)<=1.e-7:return label
    prefix={'4A':'4A','4B':'4B'}.get(model,'3+2')
    return prefix+' (%+.6f,%+.6f,%+.6f)'%tuple(axis)


def describe(name):
    key=name.removeprefix('SRC_')
    if key.startswith('BORE_R'):return '螺旋下刀铣通孔'
    if key.startswith('REST_BORE'):return '大孔侧壁精修'
    return REGIONS.get(key,'定心' if key.endswith('_01') else '钻孔')


def checked_axes(names,entries,operations,parametric,model):
    # Keep the original stop condition and surface the native per-operation reason.
    axes={}
    failures=[]
    for name in names:
        motion=operations[name]
        ev=entries[name]
        target=ev.get('axis') or ev.get('segment',{}).get('axis') or ((0,0,1) if parametric else ())
        actual=motion.get('axis')
        issues=[]
        try:
            axes[name]=setup_label(target,model)
            setup_label(actual)
            if math.dist(target,actual)>=2.e-6:
                issues.append('装夹方向与刀轴不一致')
        except (ValueError,TypeError,OverflowError):
            issues.append('装夹方向或刀轴无效')
        if type(motion.get('points')) is not int or motion['points']<=0:
            issues.append('无有效刀位点')
        if motion.get('clear') is not True:
            issues.append(str(motion.get('error') or '刀位净空尚未证实'))
        if issues:
            failures.append(name+' · '+'、'.join(issues))
    if failures:
        raise ValueError('刀路复核未通过（%d 道）'%len(failures)+'；'.join(failures))
    return axes


def summarize(folder,plan,state,info):
    from WorkbenchCurrent import source_entries,require
    model=((plan or {}).get('process_lookup') or {}).get('context',{}).get('machine')
    parametric='regions' in state or 'multiside' in state
    raw=state[state['final_verification']]
    fine=json.loads((folder/state['final_verification']/'fine.json').read_bytes())
    tools={v['source_id']:v for v in state['tools']}
    entries={v['name']:v for v in source_entries(state)}
    names=info['operations']
    require(len(entries)==len(names) and set(entries)==set(names)==set(raw['motion']['operations']),
            '有未覆盖的刀轨，无法汇总')
    used={e['tool'] for e in entries.values()}
    require(used<=set(tools) and len(tools)==len(state['tools']),'刀具来源与回读不一致')
    if parametric:
        tools={k:t for k,t in tools.items() if k in used}
    else:require(set(tools)==used,'刀具来源与回读不一致')
    ids=[int(v['parameters']['TlNumberBuilder']) for v in tools.values()]
    require(min(ids)>0 and len(set(ids))==len(ids),'刀号重复或未绑定')
    virtual=sum(k.startswith('virtual:') or t.get('inventory')=='virtual' for k,t in tools.items())
    custom=sum(t.get('inventory')=='CUSTOM_UNVERIFIED' for t in tools.values())
    axes=checked_axes(names,entries,raw['motion']['operations'],parametric,model)
    changes=0
    steps=[]
    setups=[]
    for name in names:
        ev=entries[name]
        tool=tools[ev['tool']]
        number=int(tool['parameters']['TlNumberBuilder'])
        axis=axes[name]
        if not setups or setups[-1]!=axis:setups.append(axis)
        if steps and steps[-1]['number']!=number:changes+=1
        region=describe(name)
        if parametric:
            sub=ev.get('stage',{}).get('subtype')
            title={'SPOT_DRILLING':'定心','DRILLING':'钻孔','HOLE_MILLING':'铣孔',
                   'COUNTERSINKING':'锪孔','COUNTERBORING':'沉孔','BORING':'镗孔'}.get(sub,sub)
            region=ev.get('region') or ev.get('source',{}).get('title') or title or '整块开粗'
            region+=' · '+ev['native_builder'].removesuffix('Builder')
        steps.append(dict(name=name,region=region,axis=axis,number=number,
                          diameter_mm=tool['parameters']['TlDiameterBuilder'],
                          tool=tool.get('source_name',tool['name']),length_mm=round(ev['length'],3)))
    samples=[raw['residual'],fine]
    scans=[{k:v[k] for k in ('offset_mm','face_count','sample_count','stock','missing','boundary_or_nonmanifold_edges')}
           for v in samples]
    stock=plan['config']['setup_binding']['blank']['bounds'] if parametric else state['profile']['blank']
    blank=math.prod(stock[i+3]-stock[i] for i in range(3))
    nominal=plan['analysis']['native_volume_mm3']
    measured=raw['mesh']['volume_mm3']
    require(0<nominal<blank and 0<measured<blank,'材料体积异常')
    ports=state['passages']
    require((ports or parametric) and len(ports)==len(state.get('regions',{}).get('slots',[]))+len(state.get('multiside',{}).get('ports',[]))+sum('through' in r['kind'] for r in state['rows']),'通孔复核不完整')
    if parametric:
        require(setups==[setup_label(v,model)for v in (state.get('regions') or state['multiside'])['axes']],'实际装夹顺序不符')
    opposed=state.get('multiside',{}).get('strategy')=='opposed'
    edge=state.get('multiside',{}).get('edge_review')
    verified=False
    if edge and edge.get('detail_sha256') and edge.get('oblique_ok') and state['planar_recut']['status']=='clear':
        from WorkbenchProbeReview import validated
        verified=validated(folder,state['final_verification'],edge,samples)
        if opposed:
            evidence=edge['edge_probe']
            edges=plan['analysis']['edges']
            require(evidence['edges']==len(edges) and evidence['straight']==sum(bool(e['linear']) for e in edges)
                    and set(edge['oblique_checked'])==set(state['multiside'].get('oblique_review',[])),
                    '边界或斜向测点范围变化')
    clear=(not info['held'] and not info.get('pending') and not custom and not info['warnings'] and not virtual and info['unresolved']==[]
           and all(h['passed'] for h in ports) and not info['replay']['pending']
           and not info['replay']['transient'] and set(info['replay']['passed'])==set(names)
           and (not edge or not edge.get('error'))
           and (verified if opposed or edge is not None else not any(v['missing'] or v['stock'] or v['boundary_or_nonmanifold_edges'] for v in scans)))
    minutes=state.get('index_measurement',{}).get('minutes') or []
    if len(minutes)==len(steps) and all(t and t>0 and math.isfinite(t) for t in minutes):
        for step,t in zip(steps,minutes):step['nx_minutes']=t
    scope='parametric_region_simulation' if parametric else 'fixed_axis_simulation'
    return dict(scope=scope,production_release=False,simulation_clear=clear,
                setups=setups,steps=steps,tool_changes=changes,tools=len(tools),virtual=virtual,custom=custom,
                galleries=state.get('gallery_check',{}).get(state['final_verification'],[]),
                checks=scans,edge_review=edge,edge_validated=verified,initial_stock=state['planar_recut']['initial'],passages=ports,
                blank_mm3=blank,nominal_mm3=nominal,ipw_mm3=measured)


def display(c,info):
    """Present bilingual titles without replacing receipt keys or manufacturing data."""
    if not c:return c
    labels=info.get('labels') or {}
    fixtures={n:g['label'] for g in info.get('stations',[]) for n in g['operations']}
    rows=[]
    for q in c.get('steps',()):
        name=q['name']
        title=labels[name]+' · '+name if name in labels else name
        axis=fixtures[name]+' · '+q['axis'] if name in fixtures else q['axis']
        rows.append(dict(q,name=title,axis=axis))
    return dict(c,steps=rows)


def stock_notice(c):
    """Keep the raw counts visible even after a local edge check clears a point."""
    checks=c.get('checks') or []
    if not checks or not any(q.get('stock') or q.get('missing') or q.get('boundary_or_nonmanifold_edges') for q in checks):
        return ''
    result=['%.2f mm 档 %d / %d / %d'%(q['offset_mm'],q['stock'],q['missing'],q['boundary_or_nonmanifold_edges'])
            for q in checks]
    return '原始余料 / 疑似缺料 / 异常边 · '+'　'.join(result)


def verdict(c):
    if not c['simulation_clear']:return '待复核'
    if stock_notice(c):
        return '局部边界复核通过，保留原始偏差' if c.get('edge_validated') and not any(
            q['boundary_or_nonmanifold_edges'] for q in c['checks']) else '原始偏差待核'
    return '仿真检查通过'


def lines(c):
    holes=c['passages']
    b=c['initial_stock']
    f=c['checks']
    note=['IPW 与目标净体积差 %+.3f mm³ · 局部余料和缺料可能相互抵消。'%(c['ipw_mm3']-c['nominal_mm3'])]
    review=c.get('edge_review') or {}
    steps=c.get('steps',[])
    if steps and all('nx_minutes' in v for v in steps):
        worst=max(steps,key=lambda v:v['nx_minutes'])
        note.append('NX 预计 %.2f 分钟 · 最长工序 %s %.2f 分钟 · 不含人工翻面'%(
            sum(v['nx_minutes'] for v in steps),worst['name'],worst['nx_minutes']))
    edge=review.get('edge_probe')
    if edge:
        note.append('直边 %d 条及边界端点 · %.2f mm 档 %s'%(edge['straight'],edge['limit'],'通过' if edge['passed'] else '待复核'))
    if c.get('edge_validated'):
        note.insert(0,'近邻边界已用原件与在制品双向测距复核 · 两档未决点均为 0 · 保留原始偏移计数')
    elif review.get('unresolved'):
        note.insert(0,'边界复核后仍待处理　'+'　'.join('%.2f mm 余料 %d / 疑似缺料 %d'%(q['offset_mm'],q['stock'],q['missing']) for q in review['unresolved']))
    elif review.get('error'):note.insert(0,'局部边界复核不完整，保留原始结果')
    if c.get('custom'):note.append('另含 %d 把定制包络 · 仅验证几何，未核实实物。'%c['custom'])
    for v in c.get('galleries',[]):
        note.append('平底深孔 Ø%g · 复核至 %.2f mm · 网格最小通径 %.4f mm'%(v['diameter_mm'],v['checked_mm'],v['clear_diameter_mm']))
    return ['装夹方向 '+' → '.join(c['setups'])+' · %d 把刀，虚拟 %d，换刀 %d 次'%(c['tools'],c['virtual'],c['tool_changes']),
            '原始偏移探测余料点 '+ '　'.join('%g mm 档 %d → %d'%(q['offset_mm'],n,q['stock']) for n,q in zip(b,f)),
            ('贯通孔槽 %d/%d 畅通'% (sum(v['passed']for v in holes),len(holes)) if holes else '无待查圆形通孔或通腰槽')+
            ' · 复查 %d 个面 · 两档疑似缺料 %d / %d'%(f[1]['face_count'],f[0]['missing'],f[1]['missing']),
            ('NX 原生参数化工序。本次仅检查当前刀路，保存重开和重算需另验。'
             if c['scope']=='parametric_region_simulation' else
             '固定轴导入刀轨，改动后请用干净副本重跑星标，勿用 NX 生成全部重算。')]+note


def html(c):
    if not c:return ''
    def table(head,rows):
        return '<table><tr>'+''.join('<th>'+h+'</th>' for h in head)+'</tr>'+''.join(
            '<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in row)+'</tr>' for row in rows)+'</table>'
    b=c['initial_stock']
    checks=table(['采样偏移','采样面','探测点','补前残料','补后残料','疑似缺料','网格异常边'],
        [('%g mm'%q['offset_mm'],q['face_count'],q['sample_count'],n,q['stock'],q['missing'],
          q['boundary_or_nonmanifold_edges']) for n,q in zip(b,c['checks'])])
    tools=table(['装夹和方向','工序及原编号','加工区域','刀号','刀具','实际建模直径 mm','切削长度 mm','NX 预计 min'],
        [(v['axis'],v['name'],v['region'],'T%d'%v['number'],v['tool'],'%g'%v['diameter_mm'],'%.2f'%v['length_mm'],'%.2f'%v['nx_minutes'] if v.get('nx_minutes') else '未查') for v in c['steps']])
    bore=table(['孔位','模型直径 mm','网格净通径 mm','径向判据 mm','贯通'],
        [(h['feature_id'],'%g'%h['diameter_mm'],'%.4f'%h['clear_diameter_mm'],h['radial_margin_mm'],
          '通过' if h['passed'] else '待检查')for h in c['passages']])
    if (c.get('edge_review') or {}).get('detail_sha256'):
        checks+='<p>以上为原始偏移探测。临近窄壁时，另核对测线两侧实体、在制品网格与工件最近面的距离。范围限于本批测点。 <a href="cleanup/edge_review.json">逐点复核记录</a></p>'
    status=verdict(c)
    preview=''.join('<p>'+escape(s)+'</p>' for s in lines(c))
    mode='NX 原生参数化加工' if c['scope']=='parametric_region_simulation' else '固定轴支架'
    return f"""<section><b>{status}　·　{mode}</b>{preview}
    <p>毛坯 {c['blank_mm3']:.2f} mm³　目标 {c['nominal_mm3']:.2f} mm³　剩余实体 {c['ipw_mm3']:.2f} mm³　
    网格体积差 {c['ipw_mm3']-c['nominal_mm3']:+.3f} mm³</p>{checks}
    <p>两档均针对同一份 NX 原生 IPW。采样零异常仍受网格分辨率限制。刀具来源和定制包络见明细，均未核对实物。</p></section>
    <section><b>贯通孔槽</b><p>按孔轴投影 IPW 三角面检查遮挡。多面工件的横孔核对入口、实体孔段及出口外 0.15 mm，保留与该范围相交的三角面。通腰槽核对整条中心线的最小净宽。径向判据仅用于仿真，不代表图纸公差。</p>{bore}</section>
    <section><b>装夹顺序与选刀</b><p>按各刀轴的装夹方案复核模拟底板。未模拟换装、机床运动以及工序间转位。实际定位、夹紧和刀柄伸出需现场复核。刀名与建模尺寸分列，名称中的数字不可代替刀库尺寸。</p>{tools}</section>"""
