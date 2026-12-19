"""Review existing Workbench matches and propose bounded whole-feature order changes.

The original rows are the only machining instructions. Review data references
the rows and never grants execution, creates operations or writes to the part.
"""
from collections import Counter, defaultdict
from itertools import groupby
import math
import re

CRITERIA=[
    '按装夹、基准和加工方向分组，换面前复核定位、夹具及安全平面',
    '保留原表行序、各孔段与螺纹依赖。主特征和附属过渡面按区域核对，禁止重复去料',
    '先满足尺寸、余量、刀具和质量约束。只比较同装夹且互不相交的完整工艺组',
    '先少换刀，再缩短区域间移动。按实际刀具与刀柄重算并独立重开，复核过切、残料、缺料与碰撞'
]
THREAD={'G84','TAPPING','THREAD_MILLING','THREAD_MILL','G74'}
HOLE_START={'DRILLING','G81','G82','G83','HOLE_MILLING','孔铣'}
EDGE={'PLANAR_CHAMFER','DRILL_CHAMFER','COUNTERSINKING'}
def checks(kind):
    if kind in ('t_slot','dovetail_slot','inverted_dovetail_slot','internal_radial_groove'):
        return ['先形成入口再侧切，核验刀颈、进退空间与刀柄','量测槽宽、倒扣深度及根部残料']
    if kind in ('surface','freeform_region','round_bottom_channel','partial_round_channel','channel_end_wall'):
        return ['按实际余量决定开粗、半精或清根，核对接刀区和保护面','按图样复核曲面轮廓、残留高度和粗糙度']
    if kind.endswith('_bore'):
        return ['按孔轴、孔段与入口分组，核对刃长、钻尖和底面余量','复测孔径、位置和有效深度，贯通处检查出口']
    if kind in ('chamfer','concave_round','convex_round'):
        return ['核对两侧支承面、截断边与端点，先核实主工序是否已覆盖','按实测余量与图样检查过渡尺寸和接痕']
    if 'island' in kind or 'boss' in kind:
        return ['保护凸台与岛，复核最窄通道和侧壁可达性','检查台高、轮廓及根部余量']
    if kind in ('top_region','planar_region','exterior'):
        return ['明确毛坯、装夹基准及实际去料范围','复核基准高度、外形尺寸与夹持余量']
    return ['按原工艺核对开粗、清角、侧壁和底面的余量交接','检查槽宽、轮廓、深度及角部残料']

def _audit(it,stages,warnings):
    kind=it['kind']
    names=[s['subtype'].upper() for s in stages]
    thread=it.get('thread_data',[])
    if any(k in THREAD for k in names):
        if not thread:warnings.append('螺纹工序缺少明确标注，不能仅按孔径或模板名生成')
        for j,k in enumerate(names):
            if k in THREAD and 'boss' not in kind and not any(t in HOLE_START for t in names[:j]):
                warnings.append('螺纹工序前缺少可核实的底孔准备')
    elif thread:warnings.append('有螺纹标注但工序未包含攻丝或螺纹铣削')
    elif kind.endswith('_bore') and re.search('牙孔|螺纹|攻牙|攻丝',it.get('name','')):
        warnings.append('仅底孔准备，未确认螺纹要求，不能计为螺纹完成')
    if thread:
        for t in thread:
            if (t.get('hand') not in ('left','right') or t.get('face_tag') not in it['face_tags']
                or any(not isinstance(t.get(k),(int,float)) or not math.isfinite(t[k]) or t[k]<=0
                       for k in ('pitch_mm','major_mm','thread_depth_mm'))):
                warnings.append('螺距、旋向、牙深或加工面缺少有效依据')
    if kind.endswith('_bore'):
        for j,k in enumerate(names):
            if k in ('G85','REAMING','BORING','COUNTERBORING','COUNTERSINKING') and not any(t in HOLE_START for t in names[:j]):
                warnings.append('精孔或台肩前需确认已有底孔与余量')
    if it.get('state')=='csv':
        src=it.get('source') or {}
        ids=[(x.get('csv_sha256'),x.get('line')) for x in stages]
        if len(set(ids))!=len(ids) or any(a!=src.get('sha256') or not b for a,b in ids):
            warnings.append('原表有重复行或来源不符')
        if it.get('base_lines') and it['level'] in ('P1','P2') and [b for a,b in ids]!=it['base_lines']:
            warnings.append('当前步骤与原表行序不一致')
    if kind in ('surface','freeform_region') and not any('ROUGH' in k for k in names):
        warnings.append('仅有曲面精加工，开粗或前序余量待核')
    if any(not s.get('nx_subtype') or not s.get('native_sha256') for s in stages):
        warnings.append('有步骤尚未核实 NX 原生模板')
    if it['level']=='P4' and not it.get('tool_candidates'):warnings.append('没有通过初筛的刀具')
    for note in it.get('limits',[]):
        if any(w in note for w in ('禁止','刃长不足','未唯一','未验证原生','未提供工件材料','未绑定','未决','仅匹配预览')):
            warnings.append(note)

def _bounds(faces,tags):
    data=[faces[t]['bounds']for t in tags]
    return [min(b[i] for b in data) for i in range(3)]+[max(b[i]for b in data) for i in range(3,6)]

def _travel(rows):
    return sum(math.dist(a['center'],b['center']) for a,b in zip(rows,rows[1:]))

def _changes(rows):
    tools=[t for r in rows for t in r['tools']]
    return sum(a!=b for a,b in zip(tools,tools[1:]))

def propose(plan,blocked):
    """Only interior permutations with fixed boundary rows. No stage splitting."""
    import WorkbenchP4 as p4,WorkbenchOriginal as original
    items=plan['process_lookup']['items']
    rows=p4.build(plan)
    if not rows:return []
    original.prepare(plan,rows)
    source={r['feature_id']:r for r in rows}
    faces={f['tag']:f for f in plan['analysis']['faces']}
    groups=[]
    for it in items:
        key=it['feature_id']
        row=source.get(key)
        if (not row or key in blocked or row.get('thread') or row.get('setup')!='正面'
            or list(row.get('axis',[]))!=[0,0,1] or not row['face_tags'] or not row['native']):
            groups.append(None);continue
        seq=[]
        for step in row['native']:
            choices=step.get('choices',[])
            targets=[t.get('tool') for t in step.get('targets',[])] or choices[:1]
            if (not targets or step.get('planning_error') or any(not t or not t.get('selected_id') or
                    t['selected_id'].startswith('virtual:') or t.get('inventory') for t in targets)):
                seq=[];break
            seq.extend(t['selected_id'] for t in targets)
        if not seq:groups.append(None);continue
        box=_bounds(faces,row['face_tags'])
        groups.append(dict(key=key,family=(row['kind'],row['rule']),tools=seq,box=box,
                           center=[(box[i]+box[i+3])/2 for i in range(2)]))
    result=[]
    for family,run in groupby(groups,key=lambda g:g and g['family']):
        group=list(run)
        if not family or len(group)<4:continue
        def separate(a,b):
            return any(a[i+3]+1.e-5<b[i] or b[i+3]+1.e-5<a[i] for i in range(2))
        if not all(separate(a['box'],b['box']) for i,a in enumerate(group) for b in group[:i]):continue
        def score(v):return _changes(v),round(_travel(v),6)
        # Keep entry and exit invariant. Compare relocations against current
        # order so that deterministic search cannot worsen the two metrics.
        best=list(group)
        for _ in range(min(len(group),12)):
            chosen=best;minimum=score(best)
            for i in range(1,len(best)-2):
                for j in range(i+1,min(len(best)-1,i+20)):
                    tmp=best[:i]+best[i:j+1][::-1]+best[j+1:]
                    pair=score(tmp)
                    if pair<minimum and pair[1]<=score(best)[1]:
                        chosen=tmp;minimum=pair
            if chosen is best:break
            best=chosen
        if score(best)<score(group):
            result.append(dict(before=[x['key']for x in group],after=[x['key']for x in best],
                tool_changes=[_changes(g) for g in (group,best)],xy_centers_mm=[round(_travel(g),6) for g in (group,best)]))
    return result

def _plane_option(it,plan,faces,rules):
    kind=it['kind']
    if kind not in ('top_region','planar_region') or it['level']!='P5':return None
    tags=it['face_tags']
    if not tags or set(tags)-faces.keys():return None
    d=it.get('dimensions',{})
    if d.get('native_basis')!='planar_faces' or set(d.get('seed_face_tags',[]))!=set(tags):return None
    level=d.get('level_z_mm');top=plan['analysis']['bounds'][5]
    if type(level) not in (int,float) or not math.isfinite(level):return None
    if any(faces[k]['uf_type']!=22 or faces[k]['normal'][2]<.99999999 or
            any(abs(faces[k]['bounds'][j]-level)>1.e-6 for j in (2,5)) for k in tags):return None
    if kind=='top_region' and abs(level-top)<1.e-6:
        if not (plan.get('config',{}).get('stock_top') or 0)>0:return None
        rule=rules['XC-boss_or_top_plane-rim']
        return rule,[rule['stages'][0]]
    if kind=='planar_region' and level<top-1.e-6:
        rule=rules['XC-step_region']
        return rule,[s for s in rule['stages'] if s['subtype'] in ('FACEMILL_FLOOR','PLANAR_FLOOR')]
    return None


def _refine(plan,it,path,faces,rules):
    if it['level']=='P5':
        choice=_plane_option(it,plan,faces,rules)
        if choice:
            rule,stages=choice
            path['steps']=[dict(title=s['title'],template='ms_cam_frame',subtype=s['subtype'],line=None,tool='') for s in stages]
            path['issues'].append('参考 '+rule['id']+' 的平面步骤，仅供核对余量、边界和进刀，不生成')
        return
    if it['level']!='P4':return
    rule=rules.get((it.get('source') or {}).get('rule'))
    expected=[s['subtype'] for s in rule['stages']] if rule else []
    if it.get('thread_data'):expected.append('THREAD_MILLING')
    if (not rule or it['kind']not in rule['kinds'] or it['source'].get('sha256')!=plan['process_lookup']['rules_sha256'] or
        [s['subtype']for s in it['stages']]!=expected):
        path['issues'].append('XC 工艺与已绑定规则不一致')
        return False
    path['checks'].append(rule['limit'])


def review(plan):
    lookup=plan['process_lookup']
    rows=lookup['items']
    ids=[it['feature_id'] for it in rows]
    if len(ids)!=len(set(ids)):raise ValueError('加工特征编号重复，不能合并工艺')
    owners=defaultdict(set)
    faces={t['tag']:t for t in plan['analysis']['faces']}
    for it in rows:
        if it['level']!='REF':
            for tag in it['face_tags']:owners[tag].add(it['feature_id'])
    paths={};fixed=set()
    for it in rows:
        key=it['feature_id'];kind=it['kind']
        stages=it.get('stages')or []
        tags=set(it['face_tags'])
        notes=[]
        shared=sorted(set().union(*(owners[t] for t in tags))-{key}) if it['level']!='REF' else []
        if shared:
            notes.append('共用面，核对切削边界与保护面');fixed.update(shared);fixed.add(key)
        if not tags or tags-set(faces):notes.append('未完整绑定实体面');fixed.add(key)
        if it['level']=='REF':
            notes.append('仅参考，不另切削')
            notes.extend(v for v in it.get('limits',[]) if '岛顶由' in v)
        elif not stages:
            notes.append('缺少可绑定的模板序列');fixed.add(key)
            notes.extend(it.get('limits',[]))
        else:_audit(it,stages,notes)
        if any('禁止' in w or '未决' in w or '不符' in w for w in notes):fixed.add(key)
        checks_for_part=checks(kind)
        checks_for_part.extend(v for v in it.get('limits',[]) if v.startswith(('通道最窄','同高顶面')))
        if it.get('thread_data'):checks_for_part.append('按标注复核牙深、螺距、旋向与退刀余量')
        if kind.startswith('reverse_'):checks_for_part.append('分端保留孔段次序，核对翻面基准传递')
        if kind.startswith(('inclined_','radial_','back_')):checks_for_part.append('核对刀轴与定位方式，侧向及反向加工不可直接按正面执行')
        steps=[dict(title=s['title'],template=s['template'],subtype=s['subtype'],line=s.get('line'),
                    tool=s.get('tool') or '') for s in stages]
        paths[key]=dict(feature_id=key,kind=kind,level=it['level'],label=it['label'],setup=it.get('setup')or '按原表核对',
            parent_ids=[],shared_with=shared,children=[],steps=steps,alternatives=len(it.get('alternatives',[])),
            checks=checks_for_part,issues=list(dict.fromkeys(notes)))
    import WorkbenchCsvFrame as frame
    pending=frame.pending(lookup)
    byid={it['feature_id']:it for it in rows}
    cache={}
    for row in pending:
        key=row['feature_id']
        if key not in paths:raise ValueError('待核工艺失去原特征关联')
        fixed.add(key)
        path=paths[key]
        extra=[]
        if row['kind'].endswith('_bore'):
            import WorkbenchHoleReview
            extra=WorkbenchHoleReview.review(plan,byid[key],cache)
        path['issues']=list(dict.fromkeys(extra+path['issues']+row['reasons']))
    evidence={t['face_tag']:t for t in plan.get('feature_coverage',{}).get('transitions',[])}
    members=lookup.get('transitions',[])
    import WorkbenchMatch as match
    import json
    raw=match.TEMPLATES.read_bytes()
    if lookup['rules_sha256']!=match.sha(raw):raise ValueError('规则摘要变化，须重新匹配')
    rules={r['id']:r for r in json.loads(raw)['rules']}
    for it in rows:
        key=it['feature_id']
        if _refine(plan,it,paths[key],faces,rules) is False:fixed.add(key)
    for t in members:
        tag=t['face_tag']
        key='edge/'+str(tag)
        if key in paths:raise ValueError('同一过渡面存在多条工艺')
        info=evidence.get(tag,{})
        rule=rules.get(t['rule'])
        notes=[]
        valid=bool(t['level']=='P4' and rule and t['stages']==rule['stages'] and t['stages']
                   and tag in faces and len(set(info.get('support_face_tags',[])))==2
                   and set(info['support_face_tags'])<=faces.keys()
                   and t['size_mm']==info.get('size_mm') and t['size_mm']>0
                   and t['parent_ids']==info.get('parent_ids') and t['trimmed']==info.get('trimmed'))
        if not valid:notes.append('缺少过渡面尺寸、支承面或原模板依据')
        parents=[p for p in t['parent_ids'] if p in paths and paths[p]['level'] not in ('REF','P5')]
        fixed.update(parents)
        if len(parents)!=1 or parents!=t['parent_ids']:notes.append('无法唯一绑定父特征，独立待核')
        elif valid:
            p=paths[parents[0]]
            p['children'].append(key)
            if tag in owners or any(s['subtype'] in EDGE for s in p['steps']):
                notes.append('父工序或其他工序可能已覆盖，禁止自动叠加')
            else:notes.append('核对父工序后实际余量，再决定是否补加工')
        if t['trimmed']:notes.append('截断过渡面需核对起止边界')
        kind=rule['kinds'][0] if rule else 'unknown'
        paths[key]=dict(feature_id=key,kind=kind,label=t['label'],level=t['level'] if valid else 'P5',
            setup=paths[parents[0]]['setup'] if len(parents)==1 else '待核对',parent_ids=parents,
            shared_with=sorted(owners[tag]),children=[],alternatives=0,
            steps=[dict(title=s['title'],template='ms_cam_frame',subtype=s['subtype'],line=None,tool='')
                   for s in t['stages']] if valid else [],checks=checks(kind),issues=notes)
    missing=sorted(set(evidence)-{t['face_tag'] for t in members})
    for tag in missing:
        key='edge/'+str(tag)
        paths[key]=dict(feature_id=key,kind='unresolved_transition',label='未匹配过渡面',level='P5',
            setup='待核对',parent_ids=[],shared_with=[],children=[],alternatives=0,
            steps=[],checks=['核对支承面、加工方向与过渡尺寸'],issues=['没有有效的过渡面模板'])
    paths=list(paths.values())
    original=[p for p in paths if p['level']!='REF']
    # A selected feature is not an independent rough/finish pair.
    # Alternative source blocks stay separate; account for every linked edge.
    try:
        swaps=propose(plan,fixed)
        note=''
    except (KeyError,TypeError,ValueError,RuntimeError,OSError,IndexError,ImportError) as exc:
        swaps=[];note='未能复核工序排序，保留原序 '+str(exc)[:160]
    return dict(paths=paths,criteria=CRITERIA[:],proposals=swaps,ordering_note=note,
        references=len(paths)-len(original),without_steps=sum(not p['steps'] for p in original),
        linked=sum(len(p['children']) for p in original),order_applied=False,production_release=False)

def display(result):
    yield '特征与工艺顺序','模板按箭头顺序，候选互斥。关联过渡面须判余量，不直接追加。'
    for k,v in enumerate(result['criteria'],1):yield '优化准则 %d'%k,v
    if any('未提供工件材料'in p['issues']for p in result['paths']):yield '材料待核对','不能仅凭表名确定切削参数'
    for p in result['paths']:
        if p['level']=='REF':
            for issue in p['issues']:
                if issue.startswith('岛顶由'):yield p['feature_id']+' · '+p['label'],issue
            continue
        name=p['feature_id']+' · '+p['label']
        parts=[s['title'] for s in p['steps']]
        if p['children']:parts.append('核对 %d 处过渡面'%len(p['children']))
        if p['alternatives']:name+='（另有 %d 个备选）'%p['alternatives']
        issues=[w for w in p['issues'] if w!='未提供工件材料']
        if any(w.startswith('原表暂缓 · ')for w in issues):
            yield name+'（暂缓）',' → '.join(parts) or '待补工艺'
            for w in issues:
                if w.startswith(('原表暂缓 · ','同表工艺 · ','孔段核对 · ')):
                    label,body=w.split(' · ',1)
                    yield label+' '+p['feature_id'],body
                else:yield '核对 '+p['feature_id'],w
        else:
            yield name,' → '.join(parts) or '待补工艺'
            if issues:yield '核对 '+p['feature_id'],' / '.join(issues)
        yield '验收 '+p['feature_id'],' / '.join(p['checks'])
    if result['ordering_note']:yield '保留原序',result['ordering_note']
    for g in result['proposals']:
        yield '候选顺序，尚未改序',' → '.join(g['after'])+'，预计换刀 %d → %d 次，区域中心距 %.2f → %.2f mm'%tuple(g['tool_changes']+g['xy_centers_mm'])
