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


def evidence(plan, state):
    parts = ['<section><b>相交区域与进退刀</b><p>', escape(preparation(plan)), '</p>']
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
            evidence(plan,state), '<p>首轮开粗后的余量包含留给后续工序的材料。以下为中间检查，不能用作终检。</p>']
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
