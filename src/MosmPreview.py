"""Read-only Mosm strategy inspection with existing XC geometry and rule readers."""
from MosmCatalog import read_catalog, index_tools, describe


def tables(c, root, selected):
    import xc_shape_source_program as shape
    import xc_frame_source_program as frame
    import xc_hole_strategy as holes
    for key, label in [('shape','外形'), ('frame','框'), ('hole','孔')]:
        ref, data = c._named(root,c.FOLDERS[key],selected[key],'.csv')
        if key == 'shape':
            table = shape.parse_v4(data,source_path=ref['path'],expected_sha256=ref['sha256'])
        elif key == 'frame':
            table = frame.strategies.load_frame_catalog(ref['path'],interpretation_units='mm',
                expected_sha256=ref['sha256'],selection_policy=frame.matching.POLICY)
        else:
            table = holes.parse_hole_table(data,source_path=ref['path'],interpretation_units='mm',
                expected_sha256=ref['sha256'])
        yield key, label, ref, table


def tool_note(index, name):
    note = describe(index,name)
    if note == '库中未见':
        import re
        m = re.fullmatch(r'D([0-9]+(?:\.[0-9]+)?)[CF]',name)
        if m:
            # A name hint only. No tool identity, unit, holder or cutting data is inferred.
            stem = 'D' + m[1] + '-'
            hints = [n for n in index if n.startswith(stem)]
            if hints:
                note += ' · 近名待核对 ' + '、'.join(hints[:4])
    return note


def show_row(prefix, item, index):
    f = item['fields']
    name = f['tool_name']
    return '%s · %s · %s · %s · %s 第%d行' % (prefix,f['name'],name or '未指定',
        tool_note(index,name),f['subtype'],item['source']['line'])


def preview(c, root, selected, raw, part=None, *, compare=False):
    required = set()
    macros = set()
    unresolved = 0
    def render(prefix,item):
        name = item['fields']['tool_name']
        (macros if not name or name.startswith('{') else required).add(name)
        return show_row(prefix,item,index)
    import xc_frame_source_program as frame
    import xc_frame_source_native as native
    import xc_hole_matching as hole
    index = index_tools(read_catalog(raw))
    lines = ['主刀库 ' + selected['tool_library'] + ' · 仅核对名称，不替刀']
    if part is not None:
        import complex_cam as core
        import xc_feature_recognition as xr
        result = core.analyze(part)
        if not result['ok']:
            raise ValueError(str(result['errors']))
        analysis = result['analysis']
        if analysis.get('units') != 'mm':
            raise ValueError('模圣策略匹配仅支持毫米部件')
        body = next(b for b in part.Bodies if int(b.Tag)==analysis['body_tag'])
        analysis['edges'] = xr.native_edges(body)
        features = native._features(xr.recognize_extended(analysis))
        lines.insert(0,'模圣匹配预览 · 框类特征 %d · 孔 %d · +Z' % (len(features),len(analysis['holes'])))
    else:
        lines.insert(0,'模圣策略检查 · 模板全表，未按工件筛选')
    for key, label, ref, table in tables(c,root,selected):
        rows = table['rows']
        heading = '%s · %s · %d 行' % (label,selected[key],len(rows))
        lines.append(heading)
        declared = (table.get('bound_tool_library') or {}).get('raw')
        if declared and declared != selected['tool_library']:
            lines.append('模板另声明 %s · 本次仅对照主刀库' % declared)
        if key == 'shape':
            lines += [render('外形模板',r) for r in rows]
            continue
        if part is None:
            names = sorted({r['fields']['tool_name'] for r in rows})
            exact = [n for n in names if n and not n.startswith('{')]
            unresolved = [n for n in exact if len(index.get(n,[]))!=1]
            lines.append('指定刀名 %d 种 · 未唯一对应 %d 种 · 规则或空项 %d 种' %
                         (len(exact),len(unresolved),len(names)-len(exact)))
            lines += [n + ' · ' + tool_note(index,n) for n in unresolved]
        elif key == 'frame':
            for feature in features:
                prefix = '框 ' + feature['id']
                try:
                    match = frame.strategies.match_feature(frame.metrics.attach(feature,analysis),table,
                        selection_policy=frame.matching.POLICY)
                    if match['status'] != 'matched':
                        unresolved += 1
                        lines.append(prefix + ' · 需复核 · ' + match['status'])
                        continue
                    lines += [render(prefix,r) for r in match['candidates'] if r['selected']]
                except ValueError as exc:
                    unresolved += 1
                    lines.append(prefix + ' · 需复核 · ' + str(exc))
        else:
            for i in range(1,len(analysis['holes'])+1):
                prefix = '孔 %d' % i
                try:
                    f = hole.feature_from_analysis(analysis,i)
                    match = hole.match_hole(f,source_profile=dict(ref,units='mm'),selection_policy='source_order')
                    if not match['ok']:
                        unresolved += 1
                        lines.append(prefix + ' · 需复核 · ' + match['status'])
                        continue
                    dim = match['consumed_dimensions']
                    prefix += ' Ø%g 深%g' % (dim['diameter_mm'],dim['depth_mm'])
                    lines += [render(prefix,r) for r in match['rows']]
                except ValueError as exc:
                    unresolved += 1
                    lines.append(prefix + ' · 需复核 · ' + str(exc))
    if part is not None:
        def score(tools):
            return sum(len(tools.get(n,[]))==1 for n in required)
        note = '外形和已匹配行 · 规则或空项 %d 种 · 待复核特征 %d' % (len(macros),unresolved)
        lines[2:2] = ['指定刀名唯一对应 %d / %d 种' % (score(index),len(required)), note]
        if compare:
            result = []
            for path in sorted((root / c.TOOL_FOLDER).glob('*.ms')):
                try:
                    data = c._named(root,c.TOOL_FOLDER,path.stem,'.ms')[1]
                    tools = index_tools(read_catalog(data))
                except (ValueError,OSError,c.ConfigError):
                    continue
                n = score(tools)
                missing = sorted(k for k in required if len(tools.get(k,[]))!=1)
                result.append((n,path.stem,'%d/%d · %s · V%d%s' % (n,len(required),path.stem,
                    int.from_bytes(data[:4],'little'),' · 未唯一对应 '+ '、'.join(missing) if missing else '')))
            return note, sorted(result,key=lambda x:(-x[0],x[1]))
    return lines + ['外形为模板清单，框孔按可识别范围匹配。未生成刀路。' if part is not None else '只读检查完成，未改动模圣资源。']


def audit(entries, cam, uf, raw, library, metric):
    index = index_tools(read_catalog(raw))
    lines = []
    prior = None
    changes = 0
    for group, _, _, op in entries:
        tool = op.GetParent(cam.CAMSetup.View.MachineTool)
        prefix = group.Name + ' / ' + op.Name
        if not isinstance(tool,cam.Tool):
            lines.append(prefix + ' · 未指定刀具')
            prior = None
            continue
        current = (int(group.Tag),int(tool.Tag))
        start = not prior or prior[0]!=current[0]
        switch = not start and prior[1]!=current[1]
        changes += int(bool(switch))
        prior = current
        name = str(tool.Name)
        note = describe(index,name)
        try:
            d = float(uf.Param.AskDoubleValue(tool.Tag,1000))
            note += ' · NX Ø%g' % d
            if metric and len(index.get(name,[]))==1 and abs(index[name][0][1]-d)>1e-6:
                note += ' · 数值不一致'
        except Exception:
            note += ' · NX 直径未读到'
        lines.append(('%s · ' % ('换刀' if switch else '同组起点' if start else '工序')) +
                     prefix + ' · ' + name + ' · ' + note)
    return ['模圣对刀 · %d 道工序 · 组内相邻换刀 %d 次' % (len(entries),changes),
            library + ' · 刀库单位未确认，仅显示原始数值，不自动改刀'] + lines
