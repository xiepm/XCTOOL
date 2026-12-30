"""Read-only evidence for an intersecting feature. Never changes a CAM decision."""
import hashlib
import json
import re
from collections import Counter
from html import escape


def preparation(plan):
    proof = (plan.get('face_review') or {}).get('preparation') or (
        plan.get('analysis') or {}).get('preparation') or {}
    if not all(k in proof for k in ('before', 'after', 'tolerance_mm')):
        return '本批未提供完整优化面回执'
    return '优化面 · %s → %s 面 · 容差 %s mm' % (
        proof['before'], proof['after'], proof['tolerance_mm'])


def bore_evidence(plan, state, folder):
    if folder is None or not (state.get('multiside') or {}).get('strategy'):
        return ''
    try:
        import WorkbenchIndexedTrace as trace
        raw = (folder / 'preflight.json').read_bytes()
        if hashlib.sha256(raw).hexdigest() != state['preflight_sha256']:
            raise ValueError('预检文件已改变')
        pre = json.loads(raw)
        if 'indexed_hole_sources' not in pre:
            return '<p class="review">旧批次未保存独立孔工步来源。</p>'
        saved = pre['indexed_hole_sources']
        links = trace.validate(saved, state, pre)
        if not links:
            return ''
        items = {t['feature_id']: t for t in plan['process_lookup']['items']}
        rows = []
        missing = []
        for entry in saved['rows']:
            fid = entry['feature_id']
            if entry['lookup_sha256'] != trace._digest(items[fid]):
                raise ValueError('初检记录已变更')
            initial = ' → '.join(map(str, entry['lookup_subtypes'])) or '初检无工步'
            if not entry['lookup_subtypes']:
                missing.append(len(entry['decisions']))
            for step in entry['decisions']:
                cells = (fid, initial, step['name'], step['stage']['title'],
                         step['tool']['name'], '%g' % step['target']['depth'])
                rows.append('<tr>' + ''.join('<td>' + escape(str(v)) + '</td>' for v in cells) + '</tr>')
        summary = '多面孔排程依据 · %d 个孔，%d 道工步' % (len(saved['rows']), len(links))
        if missing:
            summary += ' · 其中 %d 个孔由多面规划补充 %d 道' % (len(missing), sum(missing))
        return ('<details><summary>' + summary + '</summary>'
                '<p>初检结果保留。以下工步在创建 NX 刀路前按孔段、刀轴及刀具重新匹配。'
                '深度按各工步目标记录，不能直接代替成品孔深。'
                '<a href="preflight.json">查看原始预检</a></p>'
                '<table><thead><tr><th>特征</th><th>初检工步</th><th>工序</th><th>多面工步</th>'
                '<th>选刀</th><th>目标深度 mm</th></tr></thead><tbody>' + ''.join(rows) +
                '</tbody></table></details>')
    except (KeyError, ValueError, TypeError, AttributeError, OSError):
        return '<p class="review">多面孔工步来源与预检或初检不符，需重新核对。</p>'


def evidence(plan, state, folder=None):
    parts = ['<section><b>相交区域与进退刀</b><p>', escape(preparation(plan)), '</p>']
    parts.append(bore_evidence(plan, state, folder))
    parts.append(probe_rows(state, folder))
    rows = []
    for name, stage in state.items():
        if not isinstance(stage, dict) or not isinstance(stage.get('motion'), dict):
            continue
        for key, rec in stage['motion'].get('operations', {}).items():
            finding = rec.get('closed_outward') or {}
            if finding.get('status') not in ('unknown', 'proven'):
                continue
            proven = finding['status'] == 'proven' and rec.get('outward_proven') is True
            rows.append('<li%s>%s · %s · %s　%s</li>' % (
                '' if proven else ' class="review"', escape(str(name)), escape(str(key)),
                '已证实由内向外' if proven else '外展方向待核',
                escape(str(finding.get('reason') or ''))))
    if rows:
        parts.extend(['<details open><summary>封闭区域逐工序核对</summary><ul>', *rows, '</ul></details>'])
    else:
        parts.append('<p>没有可展示的闭区外展证据。螺旋下刀不等于铣削顺序已证实。</p>')
    parts.append('</section>')
    return ''.join(parts)


def probe_rows(state, folder):
    """Show original normal probes and their closest CAD faces, with no release effect."""
    summary = (state.get('multiside') or {}).get('edge_review') or {}
    if not folder or not summary.get('detail_sha256') or not summary.get('confirmed'):
        return ''
    try:
        from pathlib import Path
        import WorkbenchProbeReview as check
        stage = state['final_verification']
        if not re.fullmatch('[A-Za-z0-9_]+',stage):
            raise ValueError('invalid stage')
        dest = Path(folder)/stage
        both = [state[stage]['residual'],json.loads((dest/'fine.json').read_bytes())]
        check.validated(folder,stage,summary,both)
        data = (dest/'edge_review.json').read_bytes()
        if hashlib.sha256(data).hexdigest()!=summary['detail_sha256']:
            raise ValueError('review changed')
        rows = []
        labels = {'stock':'残料','missing':'疑似缺料'}
        flagged = [q for q in json.loads(data)['lines'] if q['issue'] in labels]
        try:
            import WorkbenchProbeEnvelope as trace
            marks = trace.locate(folder,state,[q['samples'][-1]['x'] for q in flagged])
        except (ImportError,ValueError,OSError,KeyError,TypeError,AttributeError,IndexError,ArithmeticError,RuntimeError):
            marks = None
        for i,q in enumerate(flagged):
            tip = q['samples'][-1]
            nearest = '待核'
            if marks and marks[i]:
                gap,op,line = marks[i]
                nearest = '%s L%d · %+.6f' % (escape(op),line,gap)
            rows.append('<tr><td>%.2f</td><td>%s</td><td>%d / %d</td>'
                        '<td>%.5f, %.5f, %.5f</td><td>%d</td><td>%.6f</td><td>%.6f</td><td>%s</td></tr>' %
                        (q['offset'],labels[q['issue']],int(q['tag']),int(q['index']),
                         *tip['x'],int(tip['cad'][2]),tip['cad'][1],tip['reverse_cad'][1],nearest))
        return ('<details><summary>相交处原始探线明细 · 两档共 %d 条记录</summary>'
                '<p>单位 mm。最近面与起始面不同时，沿起始面法向的偏置量可能大于实际最近距离。'
                '反查从邻近 IPW 点返回 CAD。局部证据不清零原始计数，严格验收仍拦截。</p>'
                '<p>末列用导出刀位和名义刃长定位最近的刀具包络，行号从每道工序标题起算。'
                '正值在圆柱外，负值在圆柱内。计算包含转移段，钻尖按完整圆柱估计。'
                '此值只用于定位，不能代替实际切削量、尺寸或碰撞检查。</p>'
                '<table><thead><tr><th>档位</th><th>原始结果</th><th>起始面 / 点号</th>'
                '<th>探线终点 XYZ</th><th>最近面</th><th>终点到 CAD</th><th>反查到 CAD</th><th>工序 / 行号 · 径向间隔</th>'
                '</tr></thead><tbody>%s</tbody></table></details>') % (len(rows),''.join(rows))
    except (OSError,KeyError,TypeError,ValueError,IndexError,AttributeError,ArithmeticError,RuntimeError):
        return '<p class="review">无法核实探线与两档原始文件的对应关系，请重新计算。</p>'


def edge_detail(path, scan):
    # Bounded, exact-coordinate localisation only. The native VTK test is authoritative.
    if not scan.get('boundary_or_nonmanifold_edges') or not path.is_file():
        return ''
    if path.stat().st_size > 16_000_000:
        return '网格较大，请查看原始 IPW'
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != scan.get('mesh_sha256'):
        return 'IPW 摘要不符，未定位'
    edges = Counter()
    for tri in json.loads(raw)['triangles']:
        a, b, c = map(tuple, tri)
        for p, q in ((a,b), (b,c), (c,a)):
            edges[(p,q) if p < q else (q,p)] += 1
    lines = []
    for (a,b), count in edges.items():
        if count != 2:
            lines.append('(%s) → (%s) mm · 共用三角形 %d' % (
                ', '.join('%.6f'%v for v in a), ', '.join('%.6f'%v for v in b), count))
            if len(lines) >= 12:
                break
    return '\n'.join(lines) or '原始坐标无法直接定位，须复查 VTK 原网格'


def excerpt(path, stamp, error, name=None):
    match = re.search(r'\bL([1-9]\d*)\b', error)
    if not match or not path.is_file() or path.stat().st_size > 32_000_000:
        return ''
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest().lower() != str(stamp).lower():
        return '刀位摘要不符，未展示行号'
    n = int(match.group(1))
    decoded = raw.decode('gb18030', errors='replace')
    if name is not None:
        blocks = [block for block in decoded.split('TOOL PATH/')[1:]
                  if block.startswith(str(name)+',TOOL,')]
        if len(blocks) != 1:
            return '工序块缺失或不唯一，未展示行号'
        decoded = 'TOOL PATH/'+blocks[0]
    lines = decoded.splitlines()
    return '\n'.join(('▶' if i == n else ' ')+' L%d  %s'%(i,lines[i-1][:230])
                      for i in range(max(1,n-5), min(len(lines),n+3)+1))


def rolled_back(folder, exc):
    """Never mask the native error. Only called after NX rollback was verified."""
    def read(name):
        f = folder / name
        return json.loads(f.read_bytes()) if f.is_file() else {}
    state, plan = read('stages.json'), read('plan.json')
    body = ['<!DOCTYPE html><meta charset="utf-8"><title>XCTOOL · 已回退</title>',
            '<style>body{font:16px/1.6 system-ui;max-width:980px;margin:32px auto;padding:0 20px}',
            'h1,.review{color:#9a4607}pre{background:#f0f5fb;padding:12px;white-space:pre-wrap}</style>',
            '<h1>生成已回退 · 禁止用于加工</h1><p>', escape(str(exc)), '</p>',
            evidence(plan,state,folder), '<p>首轮开粗后的余量包含留给后续工序的材料。以下为中间检查，不能用作终检。</p>']
    for key, stage in state.items():
        if not re.fullmatch('[A-Za-z0-9_]+',key) or not isinstance(stage,dict):
            continue
        if not isinstance(stage.get('motion'),dict):
            continue
        body.append('<h2>'+escape(key)+'</h2>')
        scan = stage.get('residual') or {}
        if scan:
            body.append('<p>采样 %s · 残料 %s · 疑似缺料 %s · IPW 异常边 %s</p>' % tuple(
                escape(str(scan.get(k,'未知'))) for k in
                ('sample_count','stock','missing','boundary_or_nonmanifold_edges')))
            text = edge_detail(folder/key/'final_ipw.json',scan)
            if text:
                body.append('<pre>'+escape(text)+'</pre>')
        for name, rec in stage['motion'].get('operations',{}).items():
            if rec.get('error'):
                error = str(rec['error'])
                body.append('<p>'+escape(str(name)+' · '+error)+'</p>')
                text = excerpt(folder/(key+'.cls'),stage.get('clsf_sha256'),error,name)
                if text:
                    body.append('<pre>'+escape(text)+'</pre>')
    body.append('<p>请在 NX 核对区域间转移、切入方式及支承，再从原模型重算。禁止手工改写刀位或修补网格后放行。</p>')
    path = folder/'rollback.html'
    with path.open('x',encoding='utf8') as stream:
        stream.write(''.join(body))
    return path
