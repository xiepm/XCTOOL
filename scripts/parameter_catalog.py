"""Rebuild the searchable source-field review. No NX, network or local tool overrides."""
from pathlib import Path
import hashlib
import json
import math
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
ROLES = {'frame': '框槽', 'shape': '外形', 'hole': '孔加工'}
# The last column is the evidence key displayed alongside each check.
RULES = """name 策略名称 与表指纹、物理行号一起定位。重名不表示同一工序。 S
template 调用模板 核对原模板、适配目标和对应PRT指纹。只允许与NX类型目录一致的映射。 S
subtype 调用操作 必须属于该模板的子类型。重定向时还需重新检查适用区域和生成参数。 S
process_type 工艺代码 仅在相应版本、工艺和几何上解释枚举值。原代码不表示执行顺序。 S
face_color 面颜色 与当前零件真实面颜色及面归属交叉验证。空值不能证明选区正确。 S
face_attribute 面属性 核实名称、值及其所属实体。属性不存在时不可自动放宽选区。 S
tool_name 刀具名称 指定刀需核对唯一记录、刀型、刀径、刃长、刃数与伸出。自动选刀需保留实际命中记录。 I
tool_use 刀具用途 适用代码须在相应刀型、刀库版本与工序下核验。用途代码不能充当刃数。 S
auto_tool_rule 自动选刀规则 核对孔径、最小圆角、刃长、材料及可达性。空规则不证明自动选刀成功。 S
reference_tool 参考刀 必须与前序实际刀具及加工余料一致。清根前核对前序在制品。 S
tool_parameters 刀具参数组 复核同一刀具下的同名子工艺。引用或自动选择须解析至唯一来源。 S
cutting_parameters 切削参数组 从适用工艺和刀具取值，核对单位、实切负载和原生回读。 M
non_cutting_parameters 非切削参数组 检查进退刀、连接、转位及安全平面，覆盖刀杆、刀柄和装夹件。 R
method_type 方法类型 结合工序子类型检查加工方法与几何适用性。 S
area_face_type 区域面类型 核对非空切削区域、局部法向、区域重叠及误选保护面。 S
floor_face_type 底面类型 检查底标高和台阶归属，贯穿槽不可误设封底。 S
protection_face_type 保护面类型 复核保护面及所需偏置，检查所有切削和进退刀运动。 S
boundary_type 边界类型 核对开闭、内外、岛屿、刀具相对边界位置以及刀补。 S
trim_boundary_type 修剪边界 核对修剪侧、截断及残料，防止误删必要刀轨。 S
check_body_type 检查体类型 核对在位夹具、毛坯、检查体和非切削区。默认代码不证明无碰撞。 S
cut_level_top_type 层顶类型 按刀轴和毛坯确定实际层顶，确认上方材料已清。 S
cut_level_bottom_type 层底类型 核对层底与目标面及精加工余量，层底不得误越保护面。 S
cut_level_type 切削层类型 结合版本与层顶层底读取，逐层核实台阶、平面及最后一层。 S
cut_level_top_offset 层顶偏置 有符号量。与层顶方式联合计算，实切第一层不得超过允许轴向切深。 R
cut_level_bottom_offset 层底偏置 有符号量。联查参考高度与留量方向，核对末层扫掠。 S
entry_point_type 进刀点类型 核对实料、预孔、刀盘扫掠和允许坡角。非中心切削刀不可假定可带料直降。 R
top_offset 顶部偏置 按加工轴和原点转换，复核毛坯最高点、接近段和首刀负载。 S
bottom_offset 底部偏置 结合刀尖、通盲、图纸及出口净空判断正负。负值不可直接判为过切。 D
side_stock 侧壁余量 先区分继承和保留码，铣削中负的字面留量须核对公差与保护面。区分径向和直径量。 S
floor_stock 底面余量 结合孔深与工序含义检查，在已知钻铰分支还可能参与盲孔深度偏移。 S
spindle_rpm 主轴转速 显式转速须为正。按有效切径、刀具厂商切速区间换算并与刀具、刀柄和主轴转速上限取交集。 M
cut_feed 切削进给 显式进给须为正。铣削校核每齿进给，钻削校核每转进给，攻丝联动导程，另核进给模式、圆弧及拐角。 M
depth_per_cut 每层切深 有效分层切深须为正，限制于刀具允许切深、有效刃长及装夹刚性。钻削循环另核啄深与排屑。 R
stepover 步距 先读回步距模式。仅在已确认百分比模式下检查0至100%且不取0。等距、残高和百分比须分别核算。 M
hole_segment 加工孔段 复核孔段序号、轴线、孔口、锥段及实际加工顺序。0的含义依版本与调用端确定。 S
start_type 起点类型 检查参考平面、进刀方向、毛坯及预钻状态，不能只看标高。 D
depth_type 深度类型 验证有效圆柱、钻尖及出口的定义，防止重复补钻尖或盲孔钻穿。 D
specified_depth 指定深度 按深度模式确认是否启用。启用后检查有效深度、有效刃长、底面及出口间隙。 D
mill_tap_diameter 铣孔攻丝直径 确认启用与单位后，联查底孔、牙型、螺距、旋向、图纸公差和刀型。 T
mill_major_diameter 铣孔大径 启用时大径须大于小径。按实际牙型、公差和刀具选择多次切入或精加工。 T
mill_minor_diameter 铣孔小径 启用时须为正且小于大径。核对预孔、牙型及旋入和退出空间。 T
cut_type 切削类型 旧版标签须按对应刀库及参数组解析，不可把名称当成已确认材质。 S"""
FIELDS = {key: [label, rule, ref] for key, label, rule, ref in
          (line.split() for line in RULES.splitlines())}
NUMERIC = set('spindle_rpm cut_feed depth_per_cut stepover side_stock floor_stock top_offset bottom_offset '
              'cut_level_top_offset cut_level_bottom_offset specified_depth mill_tap_diameter '
              'mill_major_diameter mill_minor_diameter'.split())
TAGS = {
    'match': '原表字段', 'blank': '空白', 'number': '原始数值', 'mode': '需核对模式',
    'hold': '保留模板值', 'child': '需子工艺', 'literal': '已解析字面值',
    'warning': '负值待核', 'unknown': '特殊值待核', 'step': '步距模式待核',
}


def require(ok, text):
    if not ok:
        raise ValueError(text)


def field_status(key, raw, resolved=None):
    """Classify only supported source semantics. Unknown codes stay literal."""
    if raw == '':
        return 'blank'
    if key not in NUMERIC:
        return 'match'
    n = float(raw)
    require(math.isfinite(n), '非有限参数 ' + key)
    if resolved:
        if resolved.get('action') == 'write':
            return 'literal'
        if resolved.get('rule') == 'disabled_by_original_caller':
            return 'mode'
        if resolved.get('action') == 'preserve':
            return 'hold'
        if resolved.get('action') == 'blocked' and resolved.get('rule') and 'child' in resolved['rule']:
            return 'child'
    if key == 'stepover':
        return 'step'
    if key in ('side_stock', 'floor_stock') and n < 0:
        return 'warning'
    if key in ('spindle_rpm', 'cut_feed', 'depth_per_cut') and n <= 0:
        return 'unknown'
    if key.startswith('mill_') or key == 'specified_depth':
        return 'mode'
    return 'number'


def source_path(path):
    return Path(path).resolve().relative_to(ROOT).as_posix()


def library_data(xc, cfg):
    import ms_tool_library_reader as reader
    import xc_tool_process as process
    result = {}
    for ref in xc.choices(cfg, 'tool_library'):
        code = ref['sha256']
        if ref['origin'] == 'measured' or code in result:
            continue
        raw = Path(ref['path']).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == code, '刀库哈希不一致')
        records = reader.parse_bytes(raw)['records']
        tools = []
        for rec in records:
            children = []
            for child in rec['children']:
                values = None
                if ref['version'] == 6:
                    try:
                        values = process.decode(child)['resolved_values']
                    except ValueError:
                        pass
                children.append([child['label']['value'], child['numeric_raw_hex'], values])
            g = rec['physical_geometry']
            tools.append(dict(name=rec['name']['value'], index=rec['index'], offset=rec['offset'],
                              kind=g['type_code']['value'], diameter=g['diameter']['value'], children=children))
        require(len(tools) == ref['record_count'], '刀库记录数变化')
        result[code] = dict(name=ref['name'], version=ref['version'], digest=code,
                            path=source_path(ref['path']), tools=tools)
    require(len(result) == 17 and sum(len(r['tools']) for r in result.values()) == 1972,
            '刀库总量变化，需复核')
    return list(result.values())


def check_row(row, raw):
    require(list(row['fields'].values()) == row['cells'] and
            ','.join(row['cells']) == row['raw_line'] and
            row['raw_line'].encode('gb18030') == raw, '列、引号或编码变化，需重新核实来源')
    for i, (key, value) in enumerate(row['fields'].items()):
        require(key in FIELDS, '缺少参数说明 ' + key)
        if 'field_sources' in row:
            require(row['field_sources'][key]['index'] == i, '孔工序列索引不符')


def row_titles(fields, digest, line):
    """Catalog captions share the preview vocabulary, never an NX execution identity."""
    import WorkbenchLabels as labels
    source = dict(title=fields['name'], subtype=fields['subtype'])
    title = labels.stage_title(source)
    short = labels.operation('', {'source': source}, {})
    require(title.partition('（')[0] == short.partition('（')[0] and
            all(re.fullmatch(r'[A-Za-z].*（.*[\u3400-\u9fff].*）', value) for value in (title, short)),
            '原表策略和工序简称需要双语对照')
    return title + ' · #' + digest[:8].upper() + '-L' + str(line), short


def catalog():
    sys.path[:0] = [str(ROOT/f) for f in ('src', 'runtime/xc', 'runtime/p08')]
    import WorkbenchMatch as match
    import WorkbenchXctool as xc
    import WorkbenchCsv as wc
    import WorkbenchLabels as labels
    import xc_part_process_config as cfg
    import xc_hole_strategy as holes
    index, info = match.catalog(cfg, {})
    require(not info['skipped'] and len(index) == 40, '工艺表目录不完整')
    builders = wc.native_map()
    base = ROOT/'runtime/xc'
    native = json.loads((base/'reports/xc534_native_templates.json').read_bytes())
    for item in native.values():
        require(wc.digest((base/item['source']).read_bytes()) == item['sha256'], 'NX 模板文件变化')
    tables, rows, titles, blocks = [], [], {}, []
    mappings = {}
    for tid, ((role,digest), (meta,table)) in enumerate(sorted(index.items(),key=lambda x:(x[0][0],x[1][0]['name'],x[0][1]))):
        raw = Path(meta['path']).read_bytes()
        items = wc.validate_rows(meta, table, raw)
        source_lines = raw.splitlines()
        keys = list(table['rows'][0]['fields'])
        version = meta['version']
        tables.append(dict(name=meta['name'], version=version, role=ROLES[role], library=meta['library'],
                           digest=digest, path=source_path(meta['path']),
                           aliases=[source_path(p) for p in meta['aliases']], keys=keys))
        group = {}
        for b in table.get('blocks',[]):
            group[b['id']] = len(blocks)
            conditions = b['segments'] if role=='hole' else [b['recognition']]
            entries = []
            for rec in conditions:
                params = rec.get('ranges') or {'diameter_range':rec.get('diameter_range'),
                                                'depth_range':rec.get('depth_range')}
                entries.append(dict(line=rec['line'], values=rec['cells'], params=params))
            blocks.append(dict(name=b['name'], family=b['family'], line=b['source']['line'], conditions=entries))
        for line, row in sorted(items.items()):
            check_row(row, source_lines[line-1])
            f = row['fields']
            require(list(f) == keys, '同表存在不同列结构')
            k, sub = wc.native_key(row)
            builder = builders.get((k,sub))
            verified = (sub in native.get(k,{}).get('subtypes',[]) and builder and
                        builder['sha256'] == native[k]['sha256'])
            source = f['template'], f['subtype']
            for pair in (source, (k,sub)):
                native_title=labels.subtype(pair[1])
                if pair==source and pair!=(k,sub) and native_title.startswith('Process（'):
                    # Preserve the historical typo, with a source-only caption.
                    # The row-specific redirect is validated by native_key above.
                    native_title='Source'+labels.subtype(sub).split('（',1)[0]+'（'+pair[1]+'）'
                titles[pair] = labels.template(pair[0]) + ' / ' + native_title
            mapping = (titles[source], titles[k,sub], builder['builder'] if verified else '')
            entry = mappings.setdefault(mapping,len(mappings))
            resolved = {}
            if row.get('schema_status') == 'recovered_v3_19' and f['process_type'] in ('12','13','14'):
                result = holes.resolve_hole_fields(row)
                resolved = result.get('fields',{})
            states = [field_status(key,v,resolved.get(key)) for key,v in f.items()]
            group_id = group[row['block_id']] if group else None
            title, short = row_titles(f, digest, line)
            rows.append(dict(title=title, short=short, t=tid, b=group_id, l=line, n=entry, h=row['source']['row_sha256'],
                             a=row['cells'], s=states, mismatch=row.get('header_mismatch',False)))
            if row.get('header_mismatch'):
                tables[-1]['header']=row['declared_header']
    require(len(rows)==5273 and len(blocks)==1588, '配置块或工序行数变化')
    require(set(k for t in tables for k in t['keys'])==set(FIELDS),'字段范围变化')
    require(len({r['title'].casefold() for r in rows}) == len(rows), '工序名称或来源行号重复')
    libs = library_data(xc,cfg)
    assets = tables + libs
    for item in assets:
        item['display'] = labels.resource(item['name'],item['digest'])
    require(len(set(t['digest'][:8] for t in assets)) == len(assets),'短编号重复，不能据此区分资源')
    return dict(tables=tables, blocks=blocks, rows=rows, maps=list(mappings), fields=FIELDS, tags=TAGS,
                libs=libs)


def render(data):
    packed=json.dumps(data, ensure_ascii=False, separators=(',',':'), allow_nan=False)
    require(not re.search(r'[A-Za-z]:[/\\]|\\\\\\\\|wxid_', packed,re.I), '包含非公开路径')
    return HTML.replace('/*DATA*/',packed.replace('<','\\u003c'))


def main():
    data=catalog()
    page=render(data)
    (ROOT/'docs/PARAMETER_CATALOG.html').write_bytes(page.encode('utf8'))
    print(len(data['tables']),len(data['blocks']),len(data['rows']),len(page.encode('utf8')))


HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>XCTOOL · 工序参数核查</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#182f46;background:#f2f5f7;font:14px/1.6 "Microsoft YaHei UI",sans-serif}
main{max-width:1580px;margin:auto;padding:20px}header{background:#122e48;padding:20px 26px;color:white;border-top:4px solid #159285}
header a{color:#a7f4e4}h1{font-size:24px;margin:0 0 5px}h2{font-size:18px;line-height:1.45;margin:0 0 8px}h3{font-size:15px;margin:16px 0 5px}
a,summary{color:#076699;text-underline-offset:3px}p{margin:6px 0}small,.note{font-size:13px;color:#516779}header small{color:#bcdbef}
header div,.bar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
input,select,button{font:inherit;max-width:100%;padding:7px 9px;border:1px solid #adbfcc;border-radius:4px;background:white;color:inherit}
button,summary{cursor:pointer}button:hover{border-color:#088476;color:#066456}button:disabled{cursor:default;opacity:.48}
section,article,aside,details.ref{background:white;padding:16px;border:1px solid #d9e3e9;min-width:0;margin-top:12px}
#filters{display:grid;grid-template-columns:1.4fr .75fr 1fr 1.3fr .92fr 1fr auto;gap:9px;align-items:end}
label{font-size:13px}label>*{display:block;width:100%;margin-top:4px}
#split{display:grid;grid-template-columns:33% minmax(0,1fr);gap:12px}aside,article{height:73vh;overflow:auto;scrollbar-gutter:stable}
#list button{display:block;text-align:left;width:100%;border:0;border-bottom:1px solid #dce6ed;border-left:4px solid transparent;padding:10px;border-radius:0}
#list b,#list small{display:block}#list button[aria-current=true]{color:#05655e;background:#e3f5f1;border-left-color:#008476}
#list button:hover{background:#f2f8fa}.pager{position:sticky;top:-16px;background:white;padding:8px 0;z-index:1}
.chip{display:inline-block;font-size:12px;border-radius:3px;padding:2px 6px;background:#e4f1f7;color:#16496a;vertical-align:middle}
.warn{color:#884400;background:#fff0d9}.info{padding:8px 12px;background:#eaf5f6;border-left:3px solid #138579}
table{width:100%;border-collapse:collapse;text-align:left}td,th{padding:6px 9px;border-bottom:1px solid #dfebef;vertical-align:top;overflow-wrap:anywhere}
td:first-child{font-weight:bold}th{background:#ebf1f5;white-space:nowrap}tr.sel{background:#e2f5f1}td:nth-child(2){white-space:pre-wrap;min-width:70px}td:nth-child(3){min-width:106px}
pre,code{font-family:Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}pre{padding:10px;background:#f0f4f7}
details>summary{margin:6px 0;font-weight:bold}details{overflow-wrap:anywhere}summary span{font-weight:400;color:#395469}
#stats{margin:10px 0 0}#values{display:flex;gap:5px;flex-wrap:wrap;max-height:138px;overflow:auto}#values button{padding:3px 9px}
button.on{background:#086660;color:white}article:focus{outline:2px solid #268e8b}.scroll{overflow:auto}
@media(max-width:1110px){#filters{grid-template-columns:repeat(4,minmax(0,1fr))}#split{grid-template-columns:35% minmax(0,1fr)}}
@media(max-width:800px){main{padding:9px}#filters{grid-template-columns:repeat(2,minmax(0,1fr))}#split{display:block}aside{height:36vh}article{height:auto}header{padding:15px}table{min-width:590px}}
</style></head><body><main>
<header><div><small>XCTOOL　 /　NX 2412　 /　离线工艺库</small><a href="RESOURCES.html">配套资源目录</a></div>
<h1>工序参数核查</h1>
<div><span>40 份工艺表　·　1,588 个配置块　·　5,273 行工序　·　17 份刀库</span><span>可离线筛选　／　只读</span></div>
</header>
<p class="info">按双语策略名、工序简称或 #表编号-L行号 检索。编号定位原表行，实际装夹和工序序号由生成工程确定。未绑定具体零件、材料、实刀及设备，所有工序都须复核切削负载与刀路。表中极值不能用于设定机床上限。</p>
<details class="ref" id="guide"><summary>如何判断合理范围　<span>公式、适用边界和行业来源</span></summary>
<p>先按实际刀具型号、涂层、工件材料组、硬度、冷却和切削方式取得制造商推荐窗口，再与设备的主轴转速、进给、功率与扭矩限制及装夹条件求交。缺条件、单位未明或无交集时须停下复核。以下公式采用公制，不能代替具体型号的切削表。下列行业原文链接需联网。</p>
<div class="scroll"><table><thead><tr><th>依据</th><th>核查对象</th><th>条件与限制</th></tr></thead><tbody>
<tr id="M"><td>M</td><td><details><summary>Sandvik Coromant 铣削公制公式</summary><span style="overflow-wrap:anywhere">https://cdn.sandvik.coromant.com/files/sitecollectiondocuments/services/metal-cutting-e-learning/formulas-and-definitions/formulas-and-deinitions-for-milling-metric-enu.pdf#page=1</span></details></td><td>以实际切深下的有效切径 D 求 n = 1000 vc / (π D)，每分钟进给 vf = n × 有效刃数 × 每齿进给 fz。核对切屑厚度、径向吃刀、内圆刀心进给和拐角负载。球刀和圆鼻刀尤其要核准有效切径。过小的每齿进给也需排查擦削。</td></tr>
<tr id="D"><td>D</td><td><details><summary>Sandvik Coromant 钻削定义</summary><span style="overflow-wrap:anywhere">https://www.sandvik.coromant.com/en-gb/knowledge/machining-formulas-definitions/drilling-formulas-definitions</span></details></td><td>钻削 vf = n × 每转进给 fn。按刀具标称适用深径比核查刃长、冷却及排屑，确认通孔实际圆柱打穿和盲孔钻尖净空。</td></tr>
<tr id="R"><td>R</td><td><details><summary>Sandvik Coromant 坡铣</summary><span style="overflow-wrap:anywhere">https://www.sandvik.coromant.com/en-gb/knowledge/milling/milling-holes-cavities-pockets/ramping</span></details></td><td>对等半径螺旋，实际每圈下降量除以刀心轨道周长等于坡角正切。复核最小孔径、许可坡角、每圈切深及刀体背面。预钻孔下刀须验证刀盘全径、间隙、偏心和有效深度，不能只看刀心。</td></tr>
<tr id="T"><td>T</td><td><details><summary>Sandvik Coromant 螺纹铣削</summary><span style="overflow-wrap:anywhere">https://cdn.sandvik.coromant.com/files/sitecollectiondocuments/downloads/global/technical%20guides/en-gb/c-2920-031.pdf#page=38</span></details> · <details><summary>Haas G84 示例</summary><span style="overflow-wrap:anywhere">https://www.haascnc.com/content/dam/haascnc/videos/bonus-content/ep25-tap-programming/Haas_G84_Tapping.pdf#page=2</span></details></td><td>同步攻丝在每分钟进给模式下按转速乘导程校核，单线螺纹导程等于螺距。控制器模式另核。铣牙应核对轨迹每圈轴向位移、每齿进给、刀具牙型和分刀。</td></tr>
<tr id="I"><td>I</td><td><details><summary>ISO 13399-1:2006 数据模型</summary><span style="overflow-wrap:anywhere">https://www.iso.org/standard/36757.html</span></details></td><td>用于理解刀具数据、组件和属性之间的关系。该标准没有为本库每一刀具规定通用切削用量。刀号相同或名称相同均不能证明可替换。</td></tr>
<tr id="S"><td>S</td><td>本包字段解释</td><td>参见 <a href="PARAMETER_SOURCES.md">工艺核查依据</a>、<a href="../runtime/xc/xc_hole_strategy.py">孔字段</a>、<a href="../runtime/xc/xc_ms_strategy.py">框槽字段</a>、<a href="../runtime/xc/xc_tool_process.py">刀具子工艺</a>。枚举、字符串和零件拓扑依赖当前工程，不能设通用数值上下限。</td></tr>
</tbody></table></div>
<p>每条规则属于相应来源的工程应用建议。原表没有统一证明源单位，需按实际 NX 单位、进给模式和回读校准。−1、−2、−100、−200、0 等可能表示继承、保留或控制码。只有孔 V3 恢复格式下工艺代码 12、13、14 的部分字段调用了现有语义解析。其他情况仅作原值分类。未解析的代码须追溯具体版本、子工艺和原生构建器。</p>
<p>加工前还须核对装夹、刀柄、跳动、有效刃长、悬伸、转位、进退刀和快移，复算过切、碰撞、残料与缺料。页面没有驱动 NX，也没有验证每条工序的现场可用性。</p>
</details>
<section>
<div id="filters">
<label>全文检索<input type="search" id="query" placeholder="策略、刀名、工艺表或行号"></label>
<label>工艺类别<select id="role"></select></label><label>来源工艺表<select id="table"></select></label>
<label>工序模板与操作<select id="op"></select></label><label>刀具核对<select id="tool"></select></label>
<label>参数字段<select id="key"></select></label><button id="reset">清空筛选</button>
</div><div id="stats" aria-live="polite"></div><div id="summary"></div>
</section>
<div id="split"><aside><div class="bar pager"><button id="prev">上一页</button><span id="page"></span><button id="next">下一页</button></div><div id="list"></div></aside>
<article id="detail" tabindex="-1"></article></div>
<details class="ref" id="inventory"><summary>独立刀库记录　<span>1,972 条，含子工艺来源和未解码数据</span></summary>
<div class="bar"><select id="lib" aria-label="选择刀库"></select><input type="search" id="findtool" aria-label="筛选刀名" placeholder="筛选刀名"></div><div id="libbody"></div>
</details>
<noscript>请开启浏览器 JavaScript 后离线查看完整数据。</noscript>
<script type="application/json" id="source">/*DATA*/</script>
<script>
'use strict';
const $=id=>document.getElementById(id);
const db=JSON.parse($('source').textContent);
const {tables,blocks,rows,maps,fields,tags,libs}=db;
const esc=x=>String(x).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const tag=(t,w=false)=>'<span class="chip'+(w?' warn':'')+'">'+esc(t)+'</span>';
const option=(v,l)=>'<option value="'+esc(v)+'">'+esc(l)+'</option>';
const link=(p,n)=>'<a href="../'+esc(p)+'">'+esc(n)+'</a>';
const val=(r,k)=>r.a[tables[r.t].keys.indexOf(k)];
const pretty=v=>v===''?'〈空〉':v;
const seq=(a,fn)=>a.map(fn).join('');
const categories=['库内唯一同名','规则选刀','刀库未指定','库名待核','同名多库','库内未见','同名多刀'];
function resolve(t,n){
 const pool=libs.filter(l=>l.name===t.library);
 const hits=pool.flatMap(l=>l.tools.filter(a=>a.name===n).map(a=>[l,a]));
 const code=n.startsWith('{')?1:!t.library?2:!pool.length?3:pool.length>1?4:!hits.length?5:hits.length>1?6:0;
 return {code,hits};
}
const all=rows.map(r=>{
 const t=tables[r.t],b=blocks[r.b],n=val(r,'tool_name');
 const {code}=resolve(t,n);
 return {r,code,terms:[r.title,r.short,t.name,t.display,t.digest,t.library,'#'+t.digest.slice(0,8)+'-L'+r.l,t.role,b?.name,b?.family,r.l,'#'+r.l,r.h,...maps[r.n],...r.a,
  r.mismatch?'表头差异':'',...r.s.map(k=>tags[k])].join(' ').toLowerCase()};
});
function options(id,items){$(id).innerHTML=option('','全部')+items.join('')}
options('role',[...new Set(tables.map(t=>t.role))].map(t=>option(t,t)));
options('table',tables.map((t,i)=>option(i,t.role+' · '+t.display)));
options('op',maps.map(([t],i)=>option(i,t)).sort());
options('tool',categories.map((t,i)=>option(i,t)));
options('key',Object.keys(fields).map(k=>option(k,fields[k][0])));
let results=[],page=0,selected=null,exact=null;
const size=28;
function search(){
 const q=$('query').value.toLowerCase().trim().split(/\s+/),key=$('key').value;
 const match=(id,v)=>$(id).value===''||$(id).value===String(v);
 const find=(word,r,terms)=>{
  const exactId=/^#?([0-9a-f]{8})-l([0-9]+)$/.exec(word);
  if(exactId)return tables[r.t].digest.slice(0,8)===exactId[1]&&r.l===Number(exactId[2]);
  if(/^#[0-9]+$/.test(word)&&word.length!==9)return r.l===Number(word.slice(1));
  return terms.includes(word)
 };
 let hits=all.filter(({r,code,terms})=>match('role',tables[r.t].role)&&match('table',r.t)&&
  match('op',r.n)&&match('tool',code)&&(!key||val(r,key)!==undefined)&&q.every(w=>find(w,r,terms)));
 let html='';
 if(key){
  const counts=new Map(),states=new Map();
  for(const {r} of hits){
   const v=val(r,key),state=r.s[tables[r.t].keys.indexOf(key)];
   counts.set(v,(counts.get(v)||0)+1);states.set(state,(states.get(state)||0)+1);
  }
  const values=Array.from(counts).sort((a,b)=>b[1]-a[1]);
  html='<p><b>'+esc(fields[key][0])+' · '+esc(key)+'</b>　'+esc(fields[key][1])+'</p>'+
   seq([...states],([k,n])=>tag(tags[k]+' '+n)+' ')+
   '<p class="note">下列为筛选结果中的原始取值与出现次数。点击进一步筛选。</p><div id="values">'+
   seq(values,([v,n],i)=>'<button data-index="'+i+'" class="'+(v===exact?'on':'')+'">'+esc(pretty(v))+' × '+n+'</button>')+'</div>';
  $('summary').innerHTML=html;
  $('values').onclick=e=>{const i=e.target.dataset.index;if(i===undefined)return;const v=values[+i][0];exact=exact===v?null:v;search()};
  if(exact!==null)hits=hits.filter(({r})=>val(r,key)===exact);
 }else $('summary').replaceChildren();
 results=hits;page=0;selected=hits[0];
 $('stats').textContent='找到 '+hits.length.toLocaleString('zh-CN')+' 行　·　'+new Set(hits.map(x=>x.r.t)).size+' 份表　·　表头差异 '+
  hits.filter(x=>x.r.mismatch).length+' 行　·　原生类型重定向 '+hits.filter(({r})=>maps[r.n][0]!==maps[r.n][1]).length+' 行';
 show();
}
function show(){
 const start=page*size, last=Math.ceil(results.length/size);
 $('page').textContent=(last?page+1:0)+' / '+last;
 $('prev').disabled=!page;$('next').disabled=page+1>=last;
 $('list').innerHTML=seq(results.slice(start,start+size),({r},i)=>
 '<button data-i="'+(start+i)+'" aria-current="'+(selected?.r===r)+'"><small>'+esc(tables[r.t].display)+'-L'+r.l+'</small><b>'+
 esc(r.short)+' · '+esc(val(r,'tool_name'))+'</b>'+esc(val(r,'name'))+' · '+esc(maps[r.n][0].split(' / ')[0])+'</button>');
 $('detail').innerHTML=selected?detail(selected):'<h2>没有匹配项</h2><p>试试清空筛选，或取消当前参数值。</p>';
 $('detail').scrollTop=0;
}
function tools(l,t){
 return '<details><summary>'+esc(t.name)+'　<span>Ø 原值 '+esc(t.diameter)+' · 类型代码 '+esc(t.kind)+' · 子工艺 '+t.children.length+' 条</span></summary>'+
 '<p>'+link(l.path,l.display)+' · V'+l.version+' · 记录索引 '+t.index+' · 文件字节偏移 '+t.offset+'</p><code>'+esc(l.digest)+'</code>'+
 seq(t.children,([name,hex,v])=>'<p><b>'+esc(name)+'</b>　'+(v?'V6 部分解析，转速 '+esc(v.spindle_rpm)+' · 进给 '+esc(v.cut_feed):'未解码，保留原始字节')+
 '</p><pre>'+esc(hex)+'</pre>')+'</details>';
}
function detail({r,code}){
 const t=tables[r.t],b=blocks[r.b],key=$('key').value,[source,dest,builder]=maps[r.n];
 const names={length_mm:'长度',width_mm:'宽度',depth_mm:'深度',inner_radius_mm:'内圆角',bottom_radius_mm:'底圆角',diameter_range:'直径',depth_range:'深度'};
 let s='<h2>'+esc(r.title)+'</h2><p>工序简称　'+esc(r.short)+'　原策略　'+esc(val(r,'name'))+'</p>'+
 '<p>原生模板与操作　'+esc(source)+'</p><p>'+esc(t.role)+' · '+esc(t.display)+'-L'+r.l+' · V'+t.version+' · 第 '+r.l+' 行</p>'+
 '<p>'+tag(builder||'原生类型待核',!builder)+' '+tag('仅核对类型，参数与刀路待验',true)+'</p>';
 if(source!==dest)s+='<p>适配目标　'+esc(dest)+'</p>';
 if(b)s+='<details open><summary>配置块　'+esc(b.name)+' <span>· 第 '+b.line+' 行 · 类别码 '+esc(b.family)+'</span></summary>'+
 seq(b.conditions,c=>'<p class="note">第 '+c.line+' 行　'+seq(Object.entries(c.params),([k,v])=>esc(names[k]||k)+' '+esc(v?.join(' ~ ')||'待核')+'　')+'</p><code>'+esc(c.values.join(','))+'</code>')+
 '<p class="note">显示识别条件原值。零端点、方向、属性与公差须按当前匹配器复核。</p></details>';
 s+='<h3>刀具　'+esc(val(r,'tool_name'))+'　'+tag(categories[code],!!code)+'</h3><p>原表刀库　'+esc(t.library||'未指定')+'</p>';
 if(t.library==='MSaaa')s+='<p class="warn">原表为占位库名。已适配的通腰槽有专用绑定，其他工序逐项核对。</p>';
 const hits=resolve(t,val(r,'tool_name')).hits;
 s+=seq(hits,([l,a])=>tools(l,a))+'<p class="note">仅按表内刀库名和刀名逐字比对，不跨库替换。子工艺解码限已验证的 V6 转速和进给，单位及实际调用另核。</p>';
 if(r.mismatch)s+='<p class="warn">原声明为 '+t.header.length+' 列，实际为 '+r.a.length+' 列。按 V3 恢复格式显示。</p><code>'+esc(t.header.join(','))+'</code>';
 s+='<h3>全部 '+r.a.length+' 列 · 点击字段查看相同列的值分布</h3><div class="scroll"><table><thead><tr><th>列与参数</th><th>原值</th><th>来源状态</th><th>应核条件</th></tr></thead><tbody>'+
 seq(t.keys,(k,i)=>'<tr class="'+(key===k?'sel':'')+'"><td><button data-field="'+k+'">'+(i+1)+' '+esc(fields[k][0])+'</button><br><small>'+k+'</small></td><td>'+esc(pretty(r.a[i]))+'</td><td>'+
 tag(tags[r.s[i]],['unknown','mode','step','warning','child'].includes(r.s[i]))+'</td><td>'+esc(fields[k][1])+' <a href="#'+fields[k][2]+'" data-ref="1">['+fields[k][2]+']</a></td></tr>')+
 '</tbody></table></div><details><summary>原始 CSV 与核对指纹</summary><pre>'+esc(r.a.join(','))+'</pre><p>'+link(t.path,'原表')+
 seq(t.aliases,p=>' · '+link(p,'同内容副本'))+'</p><p>文件 SHA-256　<code>'+t.digest+'</code></p><p>原行 SHA-256　<code>'+r.h+'</code></p></details>';
 return s;
}
$('detail').onclick=e=>{
 const k=e.target.dataset.field;if(k){$('key').value=k;const old=selected;exact=null;search();selected=old;page=Math.floor(results.indexOf(old)/size);show();$('summary').scrollIntoView()}
 if(e.target.dataset.ref)$('guide').open=true;
};
$('filters').oninput=()=>{exact=null;search();$('list').parentElement.scrollTop=0};
$('reset').onclick=()=>{for(const f of $('filters').querySelectorAll('input,select'))f.value='';exact=null;search()};
$('list').onclick=e=>{const item=e.target.closest('button');if(item){selected=results[+item.dataset.i];show();if(innerWidth<801)$('detail').focus()}};
function move(n){page+=n;selected=results[page*size];show();$('list').parentElement.scrollTop=0}
$('prev').onclick=()=>move(-1);$('next').onclick=()=>move(1);
$('lib').innerHTML=seq(libs,(l,i)=>option(i,l.display+' · V'+l.version));
function showLib(){
 const l=libs[+$('lib').value],q=$('findtool').value.trim().toLowerCase();
 const list=l.tools.filter(t=>t.name.toLowerCase().includes(q));
 $('libbody').innerHTML='<p>'+list.length+' 条。V6 仅展示通过解码校验的两项，余项保留十六进制。刀具记录不等于现场库存。</p>'+seq(list,a=>tools(l,a));
}
$('lib').onchange=showLib;$('findtool').oninput=showLib;showLib();
function fromReport(hash){
 if(!hash.startsWith('#row='))return false;
 const parts=/^#row=([0-9a-f]{64})-L([1-9][0-9]*)-([0-9a-f]{64})$/.exec(hash);
 const hit=parts&&all.find(({r})=>tables[r.t].digest===parts[1]&&String(r.l)===parts[2]&&r.h===parts[3]);
 for(const field of ['key','role','table','op','tool'])$(field).value='';
 exact=null;
 $('query').value=hit?'#'+parts[1].slice(0,8)+'-L'+parts[2]:'#INVALID-ROW';
 if(hit)$('table').value=String(hit.r.t);
 search();
 if(!hit)$('stats').textContent='报告与当前工艺表版本不一致，无法定位原行。';
 return true;
}
if(typeof window==='undefined'||!fromReport(window.location.hash))search();
if(typeof window!=='undefined')window.addEventListener('hashchange',()=>fromReport(window.location.hash));
</script></main></body></html>
"""


if __name__ == '__main__':
    main()
