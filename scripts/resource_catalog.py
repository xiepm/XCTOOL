"""Offline catalog built with the same resource selectors used by the workbench."""
from collections import defaultdict
from html import escape
from pathlib import Path
import json
import sys

ROLES = {'tool_library': '刀库', 'shape': '外形', 'frame': '框槽', 'hole': '孔加工'}
SOURCES = {'installed': '内置', 'reference': '参考', 'dedicated': '专用',
           'pilotpack': '试验', 'supplement': '增补'}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def render(root, bound, index, native, *, github=None, packaged=None):
    import WorkbenchHolders as holders
    import WorkbenchLabels as labels
    import WorkbenchXctool as xc
    import WorkbenchCsvSlot as slot
    import xc_part_process_config as cfg

    def rel(p):
        path = Path(p).resolve()
        require(path.is_file(), str(path))
        return path.relative_to(root).as_posix()

    def link(p, label):
        return f'<a href="../{escape(rel(p))}">{escape(label)}</a>'

    def file_list(items):
        return '<br>'.join(link(r['path'], SOURCES[r['origin']] + ' · ' + Path(r['path']).name)
                            for r in items)

    def table(name, title, headings, records):
        header = ''.join(f'<th>{escape(c)}</th>' for c in headings)
        body = ''.join('<tr>' + ''.join(f'<td>{c}</td>' for c in cells) + '</tr>\n'
                       for cells in records)
        return (f'<section id="{name}"><h2>{title}</h2><div class="scroll"><table>'
                f'<thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div></section>')

    groups = defaultdict(list)
    for role in ROLES:
        for item in xc.choices(cfg, role):
            if item['origin'] != 'measured':  # local calibration of actual tools is user data
                groups[role, item['sha256']].append(item)
    libraries = {h: items[0] for (role, h), items in groups.items() if role == 'tool_library'}
    require(len(libraries) == 17 and sum(x['record_count'] for x in libraries.values()) == 1972,
            'Expected 17 distinct packaged tool libraries')
    require(set(index) == {k for k in groups if k[0] != 'tool_library'} and len(index) == 40,
            'Process table selectors and full-text catalog disagree')
    require(len(native) == 9, 'Missing NX operation templates')
    library_names = {r['name'] for r in libraries.values()}
    rows, processes = [], []
    library_index, process_index = [], []
    for (role, digest), items in sorted(groups.items(),
            key=lambda p: (list(ROLES).index(p[0][0]), p[0][1] != bound[p[0][0]]['sha256'],
                           p[1][0]['name'], p[0][1])):
        r = items[0]
        default = '<b>默认</b> ' if digest == bound[role]['sha256'] else ''
        name = default + escape(labels.resource(r['name'],digest))
        version = 'V' + str(r['version'])
        refs = ' · '.join('[' + SOURCES[a['origin']] +
                          ((' ' + a['name']) if a['name'] != r['name'] else '') +
                          '](../' + rel(a['path']) + ')' for a in items)
        label = ('**默认** ' if default else '') + labels.template(r['name'])
        refs = '`#' + digest[:8].upper() + '` · ' + refs
        if role == 'tool_library':
            library_index.append(f"|{label}|{version}|{r['record_count']}|{refs}|")
            rows.append([name, version, r['record_count'], file_list(items), digest[:12]])
            continue
        m, _ = index[role, digest]
        library = m['library']
        if library == 'MSaaa':
            require(digest == slot.TABLE and libraries[slot.LIB]['name'] == slot.NAME,
                    'V4 slot demonstration binding is incomplete')
            library = 'MSaaa（原表占位名） · 已适配的通腰槽使用 ' + slot.NAME
        elif library:
            require(library in library_names, 'Missing tool library ' + library)
        process_index.append(f"|{ROLES[role]}|{label}|{version}|{m['blocks']}|{m['rows']}|"
                             f"{library or '原表未指定'}|{refs}|")
        processes.append([ROLES[role], name, version, m['blocks'], m['rows'],
                          escape(library or '原表未指定'), file_list(items)])
    totals = sum(m['blocks'] for m, _ in index.values()), sum(m['rows'] for m, _ in index.values())
    require(totals == (1588, 5273), 'Process inventory changed')
    if github is not None:
        github.extend(['# XCTOOL 配套刀库与工艺表', '',
                       '由工作台实际读取的文件生成。按内容去重，同名不同内容的资源分行列出。'
                       '首次使用请[下载和安装完整包](../README.md)，无需逐个下载下表文件。', '',
                       '解压后打开 `docs/RESOURCES.html` 可离线搜索本表、工序模板、刀柄、补充规则及示例。'
                       '各表的工序行数表示可读取的内容，[原生刀路实测范围](../VALIDATION.md)另列。', '',
                       '## 刀库 · 17 份，1,972 条记录', '',
                       '|刀库|格式|记录数|文件来源|', '|---|---|---:|---|', *library_index, '',
                       '## 工艺表 · 40 份，1,588 个配置块，5,273 行工序', '',
                       '|类别|工艺表|格式|配置块|工序行|刀库要求|文件来源|', '|---|---|---|---:|---:|---|---|',
                       *process_index, ''])
    sections = [table('libraries', '刀库 · 17 份', ['名称', '格式', '记录', '来源与文件', '内容指纹前 12 位'], rows),
                table('process', '工艺表 · 外形 16 / 框槽 10 / 孔 14',
                      ['类别', '工艺表', '格式', '配置块', '工序行', '原表刀库与适配说明', '来源与文件'], processes)]
    basedir = root / 'runtime/xc'
    other = []
    for title, folder, glob, count in (
        ('NX 工序模板', basedir, None, 9),
        ('XC 专用模板', basedir/'Application/templates', '*.prt', 3),
        ('刀柄、夹持、分组与延长杆', holders.SOURCE, '*.ms', 4),
        ('加工参数和配置', root/'runtime/installed/Config', '*', 6),
        ('操作对话框', basedir/'Application/dlxs', '*.dlx', 11),
        ('PRT 练习件', root/'examples', '*.prt', 8),
        ('快速入门 STEP', root/'examples/quick', '*.step', 6),
        ('区域加工 STEP', root/'examples/regions', '*.step', 13)):
        files = ([basedir/q['source'] for q in native.values()] if glob is None else
                 [p for p in folder.glob(glob) if p.is_file()])
        if packaged is not None:
            files = [p for p in files if rel(p) in packaged]
        require(len(files) == count, 'Unexpected file count for ' + title)
        for p in sorted(files, key=lambda path: path.name):
            display = labels.template(p.name) + ' · ' + p.name if title in ('NX 工序模板','XC 专用模板') else p.name
            other.append([title, link(p, display), escape(rel(p).rsplit('/', 1)[0])])
    sections.append(table('files', '模板、配置和试件', ['类别', '文件', '相对目录'], other))
    combos = holders.combinations()
    require(len(combos) == 64, 'Missing holder combinations')
    sections.append(table('holders', '参考刀柄组合 · 64 种', ['序号', '组合'],
                          [(i, escape(combo['label'])) for i, combo in enumerate(combos, 1)]))
    source = Path(xc.__file__).parent
    rules = json.loads((source/'WorkbenchMatchTemplates.json').read_bytes())['rules']
    require(len(rules) == 55, 'Missing supplementary rules')
    sections.append(table('rules', '补充匹配规则 · 55 条', ['特征', '方向', '刀具类别', '候选步骤', '适用限制'],
                          [(escape(rule['label']), escape(rule['setup']), escape(rule['tool']),
                            escape(' → '.join(labels.stage_title(s) for s in rule['stages'])), escape(rule['limit']))
                           for rule in rules]))
    return HEADER + '\n'.join(sections) + FOOTER


def write_catalog():
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root/'src'), str(root/'runtime/xc'), str(root/'runtime/p08')]
    import WorkbenchQuick as quick
    import WorkbenchAutoCam as auto
    import WorkbenchMatch as wm
    import xc_part_process_config as cfg
    bound = auto.resources(cfg, quick.proposal(cfg, {'events': []}))
    index, inv = wm.catalog(cfg, bound)
    require(not inv['skipped'], str(inv['skipped']))
    native = json.loads((root/'runtime/xc/reports/xc534_native_templates.json').read_bytes())
    github = []
    html = render(root, bound, index, native, github=github)
    (root/'docs/RESOURCES.html').write_bytes(html.encode('utf8'))
    (root/'docs/CATALOG.md').write_bytes('\n'.join(github).encode('utf8'))


HEADER = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>XCTOOL 0.9.8 · 离线资源目录</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;max-width:1240px;padding:24px;background:#f4f7fa;color:#17364a;font:15px/1.65 "Microsoft YaHei",sans-serif}
header{padding:24px 30px;background:#10334e;color:#fff;border-radius:8px}
h1,h2,p{margin:.45em 0}h1{font-size:27px}h2{font-size:19px}a{color:#075d91;text-decoration:underline;text-underline-offset:3px}
header a{color:#9ce8ef}nav{position:sticky;top:0;padding:14px 0;background:#f4f7fa;display:flex;align-items:center;gap:15px;flex-wrap:wrap}
input{padding:10px;min-width:260px;border:1px solid #879cad;border-radius:4px;font-size:15px}
section{scroll-margin-top:135px;margin-bottom:24px}.scroll{overflow:auto;border:1px solid #d5dfe6}
table{border-collapse:collapse;background:#fff;width:100%;text-align:left;font-size:14px}
td,th{padding:8px 12px;border-bottom:1px solid #dae5ec;overflow-wrap:anywhere;min-width:66px}
th{background:#dceaf2}tr:hover{background:#ecf7fc}b{background:#dcf3ea;color:#05634a;border-radius:3px;padding:2px 6px}
@media(max-width:760px){nav{position:static}body{padding:10px}td{min-width:105px}}
</style>
<header><small>XCTOOL　 /　NX 2412　 /　0.9.8</small><h1>离线资源目录</h1>
<p>1,972 条刀具记录　·　40 份工艺表　·　1,588 个配置块　·　5,273 行工序</p>
<p><a href="XCTOOL_GUIDE.html">图文安装与试跑</a>　<a href="../payload.sha256">文件校验清单</a></p></header>
<p>首次试跑可直接使用标为“默认”的刀库和三张工艺表。要更换时，在工作台的“特征与工艺”中打开刀具库或工序模板。请保留分发文件原样，练习件复制后使用。</p>
<p>按内容合并了 31 个刀库入口和 49 个工艺表入口。不同刀库可有同款刀具。同名库若内容不同会分行显示。历史来源名称仅标识数据，电脑无需安装相应插件。</p>
<p>此页展示可读取的资源。候选工序需通过尺寸、刀具和工况核对。示范装夹和刀柄需按现场复核，工序行数不代表已通过实物加工验证。</p>
<nav><input type="search" id="search" placeholder="查刀库、吸盘、试件或倒角" aria-label="筛选资源">
<a href="#libraries">刀库</a><a href="#process">工艺表</a><a href="#files">模板与试件</a><a href="#holders">刀柄</a><a href="#rules">补充规则</a><span id="status" aria-live="polite"></span></nav>
"""
FOOTER = """<script>
const box=document.getElementById('search');
box.addEventListener('input',()=>{
 const q=box.value.trim().toLowerCase();let total=0;
 for(const group of document.querySelectorAll('section')){
  let n=0;
  for(const row of group.querySelectorAll('tbody tr')){
   row.hidden=!row.textContent.toLowerCase().includes(q);
   if(!row.hidden)n++;
  }
  group.hidden=n===0;total+=n;
 }
 document.getElementById('status').textContent=q?'匹配 '+total+' 行':'';
});
</script></html>
"""

if __name__ == '__main__':
    write_catalog()
