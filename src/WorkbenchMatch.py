"""Workbench feature -> five-level process lookup. No CAM mutation or implicit post."""
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

import WorkbenchXctool as xc
from MosmCatalog import read_catalog

TEMPLATES = Path(__file__).with_name('WorkbenchMatchTemplates.json')
LEVELS = ('P1','P2','P3','P4','P5')
SECTION = dict(t_slot='SLOT_T_SHAPED', right_angle_v_slot='SLOT_90_DEGREE',
               v_slot='SLOT_V_SHAPED', dovetail_slot='SLOT_DOVE_TAIL',
               inverted_dovetail_slot='SLOT_UPSIDE_DOWN_DOVE_TAIL')
STACK = ('stepped_blind_bore','stepped_through_bore','reverse_stepped_bore')
AXES = ('radial_blind_bore','radial_through_bore','inclined_blind_bore',
        'inclined_through_bore','back_blind_bore')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def checked(ref):
    raw = Path(ref['path']).read_bytes()
    if sha(raw) != ref['sha256']:
        raise ValueError('检索期间资源发生变化 '+ref['path'])
    return raw


def family(name):
    if '铝' in name:return '铝'
    if '钢' in name:return '钢'
    return ''


def fixtures(name):
    return {x for x in ('吸盘','虎钳','磁台','胶','反面') if x in name}


def source_table(role,q):
    import xc_auto_strategy as strategies
    import xc_hole_strategy as holes
    import xc_shape_source_program as shapes
    if role=='shape':
        return shapes.parse_table(checked(q),source_path=q['path'],expected_sha256=q['sha256'])
    parser={'frame':strategies.load_frame_catalog,'hole':holes.load_hole_table}[role]
    return parser(q['path'],interpretation_units='mm',expected_sha256=q['sha256'])


def catalog(cfg, bound):
    """Index original files once per plan. Do not cache stale lookup results."""
    index, sources, skipped = {}, [], []
    selected={}
    for role in ('frame','hole','shape'):
        requested=Path(bound[role]['path']) if role in bound else None
        starts = [(xc.INSTALLED_ROOT,'installed::'),(cfg.REFERENCE_ROOT,'')]
        if role!='shape':starts.append((xc.SUPPLEMENT_ROOT,'supplement::'))
        for root,prefix in starts:
            for p in sorted((root/cfg.FOLDERS[role]).glob('*.csv')):
                try:
                    q=xc.item(cfg,role,prefix+p.stem)
                    if requested==Path(q['path']):selected[role]=q
                    ident=role,q['sha256']
                    if ident in index:
                        index[ident][0]['aliases'].append(q['path'])
                        continue
                    table=source_table(role,q)
                    meta=dict(role=role,path=q['path'],sha256=q['sha256'],name=q['name'],
                              origin=q['origin'],version=q['version'],aliases=[],
                              library=(table.get('bound_tool_library') or {}).get('raw') or '',
                              blocks=len(table.get('blocks',[])),rows=len(table['rows']))
                    sources.append(meta)
                    index[ident]=(meta,table)
                except (ValueError, KeyError, OSError, IndexError, TypeError, RuntimeError) as ex:
                    skipped.append(dict(path=str(p),error=str(ex)[:240]))
    for role,ref in bound.items():
        checked(ref)
        if role=='tool_library':continue
        key=role,ref['sha256']
        if key not in index:
            raise ValueError('所选模板未成功建索引 '+ref['path'])
        # An equal digest is not evidence that this path was enumerated in
        # this role. Preserve the explicitly selected entry all the way to NX.
        q=selected.get(role)
        if not q or any(ref[k]!=q[k] for k in ('sha256','selection_key','origin','name','version') if k in ref):
            raise ValueError('所选模板与目录条目不符 '+ref['path'])
        meta=index[key][0]
        if q['path']!=meta['path']:
            if (q['path'] not in meta['aliases'] or q['name']!=meta['name'] or q['version']!=meta['version']
                    or checked(q)!=checked(meta)):
                raise ValueError('所选模板别名与原表不符 '+ref['path'])
            meta['aliases'].remove(q['path'])
            meta['aliases'].append(meta['path'])
            meta.update(path=q['path'],origin=q['origin'])
            index[key]=(meta,source_table(role,q))
    return index,dict(sources=sources,skipped=skipped,files=sum(1+len(m['aliases']) for m in sources),
                      unique=len(index),rows=sum(m['rows'] for m in sources))


def compatible(meta, bound, context):
    # These are template constraints. Never infer the actual material from a file name.
    import WorkbenchStrategy as strategy
    selected=' '.join(Path(v['path']).stem for k,v in bound.items() if k!='tool_library')
    known=fixtures(context.get('fixture') or selected)
    expected=fixtures(meta['name'])
    if expected and (not expected<=known or known-expected-{'胶'}):return '装夹条件不一致'
    mat=strategy.expected_material(meta)
    if context.get('material'):
        material=context['material']
        families={strategy.material(material)}
        if '钢' in material and '铝' in material:families={'钢','铝'}
    else:
        families={strategy.expected_material(dict(name=Path(v['path']).stem))
                  for k,v in bound.items() if k!='tool_library'}-{''}
    if mat and families!={mat}:
        return '材料组不同或未知'
    if meta['library'] and meta['library']!=Path(bound['tool_library']['path']).stem:return '刀库不同'
    return ''


def evidence(rule,kind,d):
    for field in rule['required']:
        v=d.get(field)
        if type(v) not in (int,float) or not math.isfinite(v) or (field!='level_z_mm' and v<=0):
            return '尺寸证据不足 '+field
    if kind in SECTION and set(d.get('profile_types',[]))!={SECTION[kind]}:return '截面冲突'
    if kind in STACK:
        seg=d.get('axial_segments',[])
        if len(seg)!=d['segments'] or len(seg)<2:return '孔段数不符'
        for s in seg:
            if not all(type(s.get(k)) in (int,float) and math.isfinite(s[k])
                       for k in ('diameter','depth','top_z','bottom_z')):return '段尺寸缺失'
            if min(s['diameter'],s['depth'])<=0 or abs(s['top_z']-s['bottom_z']-s['depth'])>1e-4:
                return '孔段深度冲突'
        if any(abs(a['bottom_z']-b['top_z'])>1e-4 for a,b in zip(seg,seg[1:])):return '非连续孔段'
        if any(a['diameter']+1e-5<b['diameter'] for a,b in zip(seg,seg[1:]))!=(kind=='reverse_stepped_bore'):
            return '反肩方向不符'
    if kind in AXES:
        axis=d.get('access_axis',[])
        if len(axis)!=3 or not math.isclose(sum(x*x for x in axis),1,abs_tol=1e-5):return '缺少加工轴'
        z=abs(axis[2])
        if ((kind.startswith('radial') and z>1e-5) or (kind.startswith('back') and axis[2]>-.99999)
            or (kind.startswith('inclined') and not 1e-5<z<.99999)):return '方向不符'
    if kind in ('through_slot','through_profile','through_capsule_slot','through_open_slot',
                'side_through_notch','through_notch','corner_through_notch'):
        if not d.get('entry_face_tag') or not d.get('exit_face_tag') or d['entry_face_tag']==d['exit_face_tag']:
            return '缺贯穿证据'
    if kind in ('annular_groove','internal_radial_groove') or rule['label']=='环形台肩面':
        if d['inner_diameter_mm']>=d['outer_diameter_mm']:return '内外径冲突'
    if kind=='single_island_floor' and d.get('island_count')!=1:return '岛数不符'
    if kind=='multi_island_floor' and (type(d.get('island_count')) is not int or d['island_count']<2):return '多岛数量不符'
    if kind=='inclined_wall_slot' and d['wall_angle_deg']>=90:return '斜壁角超界'
    if kind=='freeform_region' and not d.get('sampled_slopes_deg'):return '缺坡度证据'
    if kind=='open_slot_region' and not d.get('open_edge_tags'):return '缺开放边'
    return ''


def find_rule(rules,kind,label):
    options=rules.get(kind,[])
    if len(options)==1:return options[0]
    if kind=='single_island_floor' and not label:label='单岛型腔'
    return next((r for r in options if r['label']==label),None)


def nominal_catalog(ref):
    """Use the same verified family and role gates as the P4 selector."""
    import WorkbenchP4 as p4
    import xc_hole_tools as hole_tools
    tools=[(m['name'],m['dimensions_mm']['D'],m['sourcekind'])for m in p4.mills(ref)]
    lib=hole_tools.catalog(ref['path'])
    if lib['sha256']!=ref['sha256']:raise ValueError('刀库已变化')
    for t in lib['tools']:
        if t['family']!='drill' or t['reasons'] or hole_tools.spot_designation(t['name']):continue
        dia=t['dimensions_mm']['D']
        try:hole_tools.check_drill_label(t['name'],dia)
        except ValueError:continue
        tools.append((t['name'],dia,'drill'))
    return tools


def tool_options(tool,d,tools):
    """Nominal size candidates only. Never assume usable length/holder from the name."""
    cap=min([d[k] for k in ('width_mm','opening_mm','inset_mm','x_span_mm','y_span_mm')
             if d.get(k,0)>0]+[float('inf')])
    if d.get('bottom_radius_mm'):cap=min(cap,2*d['bottom_radius_mm'])
    if d.get('inner_radius_mm'):cap=min(cap,2*d['inner_radius_mm'])
    choices=[]
    for name,dia,family in tools:
        if dia<=0:continue
        if tool in ('孔刀','分段孔刀'):
            if family!='drill' or abs(dia-d['diameter_mm'])>1e-5:continue
        elif tool=='立铣刀':
            if not (math.isfinite(cap) and family=='flat' and dia<cap-1e-6):continue
        elif tool=='球刀':
            if family!='ball' or not math.isfinite(cap) or dia>cap+1e-6:continue
        else:continue
        choices.append((dia,name))
    return [name for _,name in sorted(set(choices),reverse=True)[:3]]


def selected_tier(item,table,r):
    if item['role']=='shape':return 'P1' if item.get('selector') else 'P2'
    if item['role']=='hole':
        m=r.get('original_hole_matches',{}).get(item['feature_id'],{})
        if any(c.get('status')=='matched' and c.get('tier')=='conditional'
               and c.get('source',{}).get('line')==item.get('block_line') for c in m.get('candidates',[])):
            return 'P1'
        block=next((b for b in table['blocks'] if b['source']['line']==item.get('block_line')),None)
        if block and block['segments'] and all(seg['diameter_range'][1]>0 for seg in block['segments']):return 'P1'
        return 'P2'
    block=next((b for b in table['blocks'] if b['source']['line']==item.get('block_line')),None)
    if block:
        cond=block.get('recognition',{})
        if block.get('subtype') or cond.get('color') or cond.get('attribute_title'):return 'P1'
    return 'P2'


def _recorded_chain(plan,item,block):
    """A complete block from a different feature is still the wrong block."""
    hole=item['role']=='hole'
    field='original_hole_matches' if hole else 'automatic_strategy_matches'
    if field not in plan:return False  # Standalone previews can supply only physical rows.
    key=item['feature_id']
    witness=plan[field].get(key) or {}
    if hole:
        selected=(witness.get('selected_block') or {}).get('id')
        feature=witness.get('feature') or {}
        original=witness.get('rows',[])
        identity=(feature.get('id')==key and feature.get('segments') and witness.get('source_identity_verified') is True
                  and witness.get('ok') is True and witness.get('original_winner_id')==selected
                  and all(s.get('face_tag') in item['face_tags'] for s in feature['segments']))
    else:
        selected=witness.get('selected_block_id')
        original=[r for r in witness.get('candidates',[]) if r.get('selected')]
        identity=witness.get('feature_id')==key
    if (not identity or witness.get('status')!='matched' or selected!=block['id']
            or item.get('block') not in (None,block['name'])
            or witness.get('source',{}).get('sha256')!=block['source']['sha256']
            or ('path' in witness['source'] and Path(witness['source']['path'])!=Path(block['source']['path']))
            or len(original)!=len(item['rows']) or any(
                'derived_from' in row or row.get('block_id')!=selected or row.get('id')!=preview.get('id')
                or row['source'].get('sha256')!=block['source']['sha256']
                or ('path' in row['source'] and Path(row['source']['path'])!=Path(block['source']['path']))
                or row['source']['line']!=preview['line']
                or row['source'].get('row_sha256')!=preview.get('row_sha256')
                for row,preview in zip(original,item['rows']))):
        raise ValueError('原始匹配与工序链不符，第 %d 行'%block['source']['line'])
    return True


def _hole_preview(plan,item,rows,library,*,segment_tag=None):
    """Do not let rebuilding a row from the source silently heal a damaged preview."""
    import xc_template_match as tm
    if len(item['rows'])!=len(rows):raise ValueError('原孔预览工序链不完整')
    for row,prev in zip(rows,item['rows']):
        library.check_preview(prev)
        if ('derived_from' in prev or any(prev.get(k)!=v for k,v in tm._row(row).items())
                or prev.get('csv_sha256',row['source']['sha256'])!=row['source']['sha256']
                or prev.get('parameter_source',row['fields'])!=row['fields']):
            raise ValueError('原孔预览行、工序或参数不符')
        if segment_tag is not None and (prev.get('segment_face_tag')!=segment_tag or prev.get('tool_status')!='named'):
            raise ValueError('两段孔上段面或刀具未绑定')
        if segment_tag is not None or 'template_inventory' in plan:
            if (prev.get('nx_subtype_verified') is not True or 'tool_status' not in prev
                    or prev.get('native_template_sha256')!=plan['template_inventory']['templates'][prev['template']]['sha256']):
                raise ValueError('原孔预览缺少原生模板或刀具证据')


def _hole_origin(plan,item,ref,table,line,library):
    """Replay the original source match before using a dedicated hole adapter."""
    import xc_hole_matching as hm,xc_template_match as tm
    key=item['feature_id']
    bound=plan['workbench_binding']
    cfg=plan['config']
    tags=item['face_tags']
    for v in (cfg,bound):
        if any(not isinstance(t,dict) or t.get('face_tag') in tags or not t.get('face_tag')
               for t in v.get('hole_intents',[])):
            raise ValueError('该孔已有单独工艺意图，禁止用普通孔链替代')
    if (bound['resources']['hole']!=ref or bound['resources']['tool_library']!=library.ref
            or cfg.get('automatic_sources',bound['resources'])!=bound['resources']
            or item.get('threads')!=[] or 'derived_from' in item):
        raise ValueError('孔表、刀库或加工意图与原始匹配不符')
    original=plan['original_hole_matches'][key]
    feature=hm.replay_feature_from_analysis(plan['analysis'],original)
    fresh=hm.match_hole(feature,source_profile=dict(ref,units='mm'),selection_policy='source_order')
    if feature['id']!=key or fresh!=original:
        raise ValueError('原孔段、条件或候选集合已变化，请重新匹配')
    if item['kind'] in ('through_bore','blind_bore'):
        if (item['status']!='matched' or fresh['status']!='matched' or item.get('source')!=ref
                or item.get('block_line')!=line or fresh['selected_block']['source']['line']!=line
                or not _recorded_chain(plan,item,fresh['selected_block'])):
            raise ValueError('原孔表选中块或工序链不符')
        return _hole_preview(plan,item,fresh['rows'],library)
    if fresh['status']!='unknown' or not any(c['source']['line']==line and c['status']=='unknown' for c in fresh['candidates']):
        raise ValueError('待核孔没有对应的原始候选')
    if item['kind']=='stepped_through_bore':
        params,=[o['parameters'] for g in item['nx_features'] if set(g['face_tags'])==set(tags)
                 for o in g['observations'] if o['mode']=='Parametric' and o['type']=='STEP2HOLE']
        if params['errors']:raise ValueError('NX 两段孔原生属性读取不完整')
        values=params['values']
        # Do not infer a depth convention from STEP2HOLE. Both depths and
        # their sums are proved by the source adapter against the annulus.
        sizes=[values[k] for k in ('DIAMETER_1','DIAMETER_2') if k in values]
        if sizes and (len(sizes)!=2 or not all(type(x) in (int,float) and math.isfinite(x) for x in sizes)
                      or math.dist(sorted(sizes),sorted(s['diameter_mm'] for s in feature['segments']))>=1.e-6):
            raise ValueError('NX 两段孔直径与实测孔段不符')
    if item['kind']=='stepped_through_bore' and table['version']==4:
        preview=tm._counterbore_preview(fresh,ref)
        if not preview:raise ValueError('两段孔缺少逐段及累计深度核对')
        block,rows,filters=preview
        if (item['status']!='dimension_candidate' or item.get('execution_ready') is not False
                or item.get('block_line')!=line or block['source']['line']!=line or item.get('block')!=block['name']
                or item.get('segment_filters')!=filters):
            raise ValueError('两段孔预览块、深度或原工序链不符')
        _hole_preview(plan,item,rows,library,segment_tag=feature['segments'][0]['face_tag'])
    elif (item['status']!='unknown' or item.get('block_line') is not None or item.get('block') is not None
          or item['rows'] or 'segment_filters' in item):
        raise ValueError('待核孔的初筛记录不能包含其他工序')


def _frame_overlap(result):
    """Only the selected file owns the recorded source-order tie break."""
    for face in result.get('face_matches',()):
        possible=[c for c in face['evaluations'] if c['status']!='no_match']
        preferred=[c for c in possible if c['conditional']] or possible
        if len(preferred)!=1 or preferred[0]['block_id']!=result['selected_block_id']:return True
    return False


def _shape_selector(item,fields,faces):
    color=fields['face_color']
    surface=fields['process_type']=='605'
    if (not color.isdigit() or fields['face_attribute'] or not item['face_tags']
            or surface!=(item['kind']!='face_selector')):return False
    for tag in item['face_tags']:
        face=faces.get(tag,{})
        if type(face.get('color'))!=int or face['color']!=int(color):return False
        if surface and (type(face.get('uf_type'))!=int or face['uf_type']==22):return False
    return True


def other_rows(item,meta,table,frame,hole,analysis,faces):
    import xc_template_match as tm
    import xc_hole_matching as hm
    key,kind=item['feature_id'],item['kind']
    if item['role']=='frame':
        # Do not cast a profile / island / open boundary to a simpler floor.
        f=frame.get(key)
        if not f or f['kind']!=kind or kind not in ('rounded_rectangular_pocket','open_pocket',
                'closed_pocket','capsule_slot','through_capsule_slot','through_slot'):return None
        if not f.get('seed_face_tags') or set(f['seed_face_tags']+f['side_face_tags'])!=set(item['face_tags']):return None
        m=tm._frame_match(analysis,f,table)
        if m['status']!='matched' or _frame_overlap(m):return None
        block=next(b for b in table['blocks'] if b['id']==m['selected_block_id'])
        rows=[tm._row(t) for t in m['candidates'] if t.get('selected')]
    elif item['role']=='hole':
        families={'blind_bore':15,'through_bore':11,'cone_bottom_bore':12}
        if key not in hole or item.get('threads') or kind not in families:return None
        if kind=='through_bore':
            from xc_feature_coverage import recorded_axial_issue, axial_diagnostics
            # A second table cannot turn a rejected shoulder fragment into a bore.
            if recorded_axial_issue(item) or axial_diagnostics([item],analysis):return None
        f=hm.feature_from_analysis(analysis,hole[key])
        if (f['id']!=key or f['family']!=families[kind] or f['source'].get('conical_entry')
                or any(s['face_tag'] not in item['face_tags'] for s in f['segments'])):return None
        m=hm.match_hole(f,source_profile=dict(path=meta['path'],sha256=meta['sha256'],units='mm'),
                        selection_policy='strict')
        if m['status']!='matched':return None
        block=m['selected_block']
        rows=[tm._row(t) for t in m['rows']]
        # Legacy localized subtype labels include tapping and thread milling.
        # Their process codes still require intent and a dedicated primary chain.
        if any(t['process_type'] in ('15','16') for t in rows):return None
    else:
        if kind not in ('freeform_region','surface','face_selector'):return None
        rows=[tm._row(t) for t in table['rows'] if _shape_selector(item,t['fields'],faces)]
        if len(rows)!=1:return None
        block=dict(source=dict(line=rows[0]['line']),name=rows[0]['name'])
    if rows:return block['name'],block['source']['line'],rows


def filters(item,d,table):
    """Screen relevant unselected blocks. Preliminary sizes never count as CSV matches."""
    kind=item['kind']
    if kind=='stepped_through_bore':
        import xc_hole_matching as hm
        seg=d.get('axial_segments',[])
        if (len(seg)<2 or any(type(s.get(k)) not in (int,float) or not math.isfinite(s[k]) or s[k]<=0
                              for s in seg for k in ('diameter','depth'))):return
        for b in table.get('blocks',[]):
            if not b.get('row_lines') or b.get('family')!=13 or len(b.get('segments',[]))!=len(seg):continue
            total=0.
            for s,rule in zip(seg,b['segments']):
                total+=s['depth']
                lo,hi=rule['diameter_range']
                if lo>hi or hi<=.01 or hm._outside(s['diameter'],lo,hi):break
                lo,hi=rule['depth_range']
                if hi>hm.DEPTH_ENABLE_MM and (lo>hi or any(hm._outside(x,lo,hi) for x in (s['depth'],total))):break
                if 0<rule['color']<217 or rule['attribute_title'] or rule['attribute_value']:break
            else:
                yield b
    elif item['role']=='frame' and d.get('family') and table.get('source_version')==6:
        import xc_frame_source_matching as fm
        f=dict(d)
        if kind in ('boss_or_top_plane','circular_boss_top'):
            if not d.get('boss_height_mm'):return
            f['depth_mm']=d['boss_height_mm']
        if kind=='inclined_wall_slot':
            # No raw slope available. Never substitute degrees for the source scalar.
            return
        for b in table['blocks']:
            if not b.get('row_lines') or f['family']!=b['family'] or fm._conditional(b['recognition']):continue
            if fm._state(fm._dimension_checks(f,b))=='match':yield b


def alternatives(item,d,available):
    options=[]
    for source,table in available:
        for block in filters(item,d,table):
            options.append(dict(sha256=source['sha256'],name=block['name'],line=block['source']['line'],
                                row_lines=block['row_lines'],table=source['name']))
    return options


def defaults(kind,role):
    # Only process families are proposed when the driving measurements are missing.
    if kind in SECTION:return ['复核截面及刀具进出口','成形铣削适用性分析']
    if kind in STACK or role=='hole':return ['分段核算入口和有效孔深','按方向分组制孔','孔底与螺纹范围检查']
    if role=='shape':return ['划定加工与保护边界','按坡度拆分等高与曲面策略','检查接刀区']
    return ['确定可达区域和进刀位置','按区域分层去料','分开处理侧壁与底面']


def edge_candidates(transitions,faces,rules,native):
    for t in transitions:
        k='chamfer' if t['entity']=='chamfer' else t['form']+'_round' if t['entity']=='edge_round' else ''
        q=find_rule(rules,k,None)
        if not q or t['face_tag'] not in faces or not set(t['support_face_tags'])<=set(faces) or len(set(t['support_face_tags']))!=2:
            continue
        stages=q['stages']
        ok=not evidence(q,k,t) and all(op['subtype'] in native.get('ms_cam_frame',{}).get('subtypes',[]) for op in stages)
        yield dict(face_tag=t['face_tag'],parent_ids=t['parent_ids'],label=q['label'],rule=q['id'],
                   size_mm=t['size_mm'],trimmed=t['trimmed'],level='P4' if ok else 'P5',
                   stages=stages if ok else [],execution_ready=False)

def _direct_pockets(plan,frame,lib,others):
    """Check measured wide pockets against both the exact table and the NX face set."""
    import WorkbenchCsvPocket as pocket
    try:
        h=frame['sha256']
        checked(frame)
        checked(lib)
        faces={f['tag']:f for f in plan['analysis']['faces']}
        if not 1<=len(others)<=8:return False
        for match in others:
            k=match['block_line'];rows=match['rows'];d=match['descriptor']
            if (match['kind']!='rounded_rectangular_pocket' or match['status']!='matched'
                    or not pocket.wide_line(h,k) or not pocket.wide_steps(h,k,rows,d)
                    or len(set(match['face_tags']))!=len(match['face_tags']) or len(match['face_tags'])!=9
                    or tuple(a['process_type'] for a in rows)!=pocket.block_map(h)[k]
                    or any(a['line']!=k+8+i or not a['tool_id'].startswith(lib['sha256']+':')
                           or a['nx_subtype_verified'] is not True for i,a in enumerate(rows))):
                return False
            floor,=d['seed_face_tags']
            if set(match['face_tags'])!={floor,*d['side_face_tags']}:return False
            pocket.wide_native(plan,dict(dimensions=d,face_tags=match['face_tags']),faces[floor])
        return True
    except (AttributeError,IndexError,KeyError,OSError,TypeError,ValueError,ArithmeticError):
        return False


def _net_frame_top(plan,bound,item,others):
    """Only qualify the measured top of a finished-size slot or closed-pocket blank."""
    import WorkbenchCsvCycles as cycles
    import WorkbenchCsvPocket as pocket
    cfg=plan['config'];setup=cfg['setup_binding'];a=plan['analysis']
    frame=bound.get('frame')
    if not frame:return False
    h=frame.get('sha256')
    if h in (pocket.MAIN_TABLE,pocket.slot.TABLE):
        if not pocket.selected_main(bound['tool_library'],h):return False
    else:
        # A directly bound V6 table uses its own exact library. Never apply the
        # separate demo/main-library override policy to this case.
        import WorkbenchCsvFrame as cf
        lib=bound.get('tool_library',{})
        if (h not in cf.FRAME6 or lib.get('sha256')!=pocket.TABLES[h]
                or plan.get('workbench_binding',{}).get('resources')!=bound
                or cfg.get('automatic_sources')!=bound
                or plan.get('feature_coverage',{}).get('geometry_review',{}).get('unresolved_ids')
                or not _direct_pockets(plan,frame,lib,others)):return False
    if (cfg.get('automatic_sources',bound)!=bound or
        any(v.get('source')!=frame or v.get('role')!='frame' for v in [item,*others]) or
        item.get('descriptor',{}).get('seed_face_tags')!=item['face_tags'] or
        cfg.get('mcs_origin')!=[0.,0.,0.] or setup.get('mcs_origin')!=cfg['mcs_origin'] or
        not a.get('part_tag') or setup.get('part_tag')!=a['part_tag'] or
        not a.get('body_tag') or setup.get('body',{}).get('tag')!=a['body_tag'] or
        not all(type(cfg.get(k)) in (int,float) and cfg[k]==0. for k in ('stock_top','stock_side','stock_bottom')) or
        not all(type(v) in (int,float) for v in setup['blank']['offsets'].values()) or
        not cycles.net_block(plan)):return False
    if frame['sha256']==pocket.slot.TABLE:
        return len(others)==1 and others[0]['kind']=='through_capsule_slot'
    return all(q['kind']=='rounded_rectangular_pocket' for q in others)

def _plate_binding(plan,rows):
    """Reconcile the selected target, datum and captured stock on one independent setup."""
    import WorkbenchCsvBores as bores
    if not rows or any(r['kind'] not in ('countersunk_through_bore','stepped_through_bore') for r in rows):
        return
    binding=plan['workbench_binding'];a=plan['analysis'];setup=plan['config']['setup_binding']
    h=binding['resources']['hole']['sha256']
    bodies=a['bodies']
    active,=[v for v in bodies if v['solid'] and not v['blanked']]
    if (len({v['tag'] for v in bodies})!=len(bodies) or setup['part_tag']!=a['part_tag']
            or not active['tag']==a['body_tag']==setup['body']['tag']):
        raise ValueError('孔板与装夹的工件实体不一致')
    rear=h in bores.pilot.REAR
    if rear:
        stock=binding.get('prebore') or {}
        common={'name','bounds'}
        if (setup['blank'] is not None or len(bodies)!=2
                or sum(v['solid'] and v['blanked'] for v in bodies)!=1
                or stock.get('name')!=bores.pilot.MARKER or not bores.pilot.same(stock['bounds'],a['bounds'])
                or set(stock)!=(common|({'holes'} if len(rows)>1 else {'diameter','center_xy'}))):
            raise ValueError('反面加工需要唯一隐藏预钻实体，不能叠加自动块或混用单孔与多孔毛坯')
        openings=bores.pilot.openings(stock)
        if len(openings)!=len(rows) or any(set(q)!={'diameter','center_xy'} for q in openings):
            raise ValueError('预钻毛坯与工件孔数或孔位数据不符')
    elif binding.get('prebore') is not None:
        raise ValueError('正面净板不能替用反面预钻毛坯')
    if any(r['kind']!='countersunk_through_bore' for r in rows):return
    top,=[q for q in plan['process_lookup']['items'] if q['kind']=='exterior']
    datum,=[m for m in plan['template_matches'] if m['feature_id']==top['feature_id']]
    if (top.get('source') or top['stages'] or top.get('level')!='REF' or top.get('state')!='reference'
            or 'derived_from' in datum or len(top['face_tags'])!=1 or datum['face_tags']!=top['face_tags']):
        raise ValueError('孔板基准面不唯一或已变化')
    if rear:unbound=set(range(len(openings)))
    for row in rows:
        feature=plan['original_hole_matches'][row['feature_id']]['feature']
        mouth=feature['source']['conical_entry']
        if [mouth['top_face_tag']]!=top['face_tags']:
            raise ValueError('各孔的入口面必须是本次工件的同一顶面')
        if rear:
            center=mouth['large_center'][:2]
            matches=[i for i,q in enumerate(openings) if bores.pilot.same(q['center_xy'],center)
                     and bores.pilot.close(q['diameter'],row['dimensions']['diameter_mm'])]
            if len(matches)!=1 or matches[0] not in unbound:
                raise ValueError('反面逐孔缺少唯一同轴、同径的预钻通孔')
            unbound.remove(matches[0])


def _plate_lookup(plan,bound,results):
    """Keep the diagnostic per-feature reasons but never offer half a standalone plate."""
    import WorkbenchCsvBores as bores
    if not any(q['kind'] in ('stepped_through_bore','countersunk_through_bore') and q['state']=='csv'
               for q in results):return results
    lookup=dict(items=results,tool_library=bound['tool_library'])
    rows=bores.sequence(lookup)
    if not rows:return results
    proposal=dict(plan,process_lookup=lookup)
    try:
        _plate_binding(proposal,rows)
        bores.check_plate(proposal,rows)
    except (ValueError,KeyError,IndexError,TypeError,AttributeError) as exc:
        issue='整板孔位、预钻毛坯或装夹待核。'+str(exc)[:120]
        return [dict(q,level='P5',state='suggestion',stages=[],source=None,execution_ready=False,
                     name='整板孔工艺待核',suggestions=defaults(q['kind'],'hole'),limits=[issue]+q['limits'])
                if q in rows else q for q in results]
    return results


def _check_net_hole_top(plan,bound,items):
    """Only the finished top of the isolated NX12 cone-entry plate is a datum."""
    import WorkbenchCsvBores as bores
    cycles=bores.cycles
    a=plan['analysis'];cfg=plan['config'];setup=cfg['setup_binding']
    binding=plan['workbench_binding']
    top,=[r for r in items if r['kind']=='exterior']
    hole,=[r for r in items if r['kind']=='countersunk_through_bore']
    raw,=[m for m in plan['template_matches'] if m['feature_id']==top['feature_id']]
    face=plan['original_hole_matches'][hole['feature_id']]['feature']['source']['conical_entry']['top_face_tag']
    d=raw['descriptor']
    if ('shape' in bound or bound['hole']['sha256']!=cycles.TABLE or binding['resources']!=bound
            or cfg['automatic_sources']!=bound or binding.get('hole_intents') or cfg.get('hole_intents')
            or len(items)!=2 or len(plan['template_matches'])!=2 or not setup['blank']
            or setup['part_tag']!=a['part_tag'] or setup['body']['tag']!=a['body_tag']
            or any(type(v) not in (float,int) for v in setup['blank']['offsets'].values())
            or any(type(cfg[k]) not in (float,int) for k in ('stock_top','stock_side','stock_bottom'))
            or raw['role']!='frame' or raw['kind']!='top_region' or raw['source']!=bound['frame']
            or raw['status']!='unsupported' or raw['rows'] or raw.get('block') or 'derived_from' in raw
            or top['level']!='REF' or top['state']!='reference' or top['source'] or top['stages'] or top['thread_data']
            or not [face]==raw['face_tags']==top['face_tags']==d['seed_face_tags']
            or d['side_face_tags'] or not cycles.close(d['level_z_mm'],a['bounds'][5])
            or plan.get('feature_coverage',{}).get('geometry_review',{}).get('unresolved_ids')):
        raise ValueError('通孔净顶面、配置或工件身份未核实')
    q=dict(items=items,tool_library=bound['tool_library'])
    bores.check_plate(dict(plan,process_lookup=q),[hole])


def _net_hole_top(plan,bound,results):
    import WorkbenchCsvCycles as cycles
    if 'shape' in bound or bound.get('hole',{}).get('sha256')!=cycles.TABLE:return results
    try:
        top,=[r for r in results if r['kind']=='top_region']
        if top['level']!='P5' or top['state']!='suggestion':return results
        datum=dict(top,kind='exterior',level='REF',state='reference',name='净尺寸顶面，仅作通孔原表基准')
        datum.pop('suggestions',None)
        proposed=[datum if r is top else r for r in results]
        _check_net_hole_top(plan,bound,proposed)
        return proposed
    except (KeyError,TypeError,ValueError,IndexError,AttributeError):
        return results


def stock_reference(plan,bound,item):
    """Distinguish a proven net top from a top covered by an actual stock pass."""
    if ('shape' in bound or item.get('status')!='unsupported' or item.get('rows')
        or item.get('kind')!='top_region' or len(item.get('face_tags',[]))!=1):return False
    others=[q for q in plan['template_matches'] if q is not item]
    if not others or any(q['kind'] not in ('capsule_slot','rounded_rectangular_pocket','through_capsule_slot')
                         or q['status']!='matched' or not q.get('rows') for q in others):return False
    a=plan['analysis']
    blank=(plan.get('config',{}).get('setup_binding')or {}).get('blank') or {}
    zstock=(blank.get('offsets') or {}).get('PositiveZ')
    if (blank.get('kind')!='auto_block' or type(zstock) not in (int,float) or
            not math.isfinite(zstock) or zstock<0):return False
    if zstock>0 and not plan['config'].get('stock_top',zstock)>0:return False
    if zstock==0 and not _net_frame_top(plan,bound,item,others):return False
    import xc_template_match as tm
    base=tm.base_wall_evidence(a)
    walls=set(base.get('base_wall_tags',[]))
    if len(walls)!=4:return False
    faces={t['tag']:t for t in a['faces']}
    top=faces.get(item['face_tags'][0])
    if not top:return False
    x,y,z,X,Y,Z=a['bounds']
    if not all(math.isfinite(v) for v in a['bounds']) or min(X-x,Y-y,Z-z)<=0:return False
    if not (top['uf_type']==22 and top['normal'][2]>=.999999 and
            math.dist(top['bounds'],[x,y,Z,X,Y,Z])<=1.e-6):return False
    if not all(set(faces[t]['edge_tags'])&set(top['edge_tags']) for t in walls):return False
    if zstock==0:
        rims=[set(faces[t]['edge_tags'])&set(top['edge_tags']) for t in walls]
        if any(len(edge)!=1 for edge in rims) or len(set.union(*rims))!=4:return False
        if not all(len(set(faces[t]['edge_tags']))==4 and abs(faces[t]['bounds'][5]-Z)<=1.e-6
                   for t in walls):return False
    occupied=walls|{top['tag'],base['base_face_tag']}
    for q in others:
        if (not q['face_tags'] or len(set(q['face_tags']))!=len(q['face_tags']) or
                occupied.intersection(q['face_tags'])):return False
        occupied.update(q['face_tags'])
    return occupied==set(faces)

def _rank_bound_pockets(plan,bound,results,deferred,context):
    """Reconsider only complete, selected net-stock chains with their real exterior."""
    if not deferred or len(results)!=len(deferred)+1:return results
    import WorkbenchCsvFrame as cf
    import WorkbenchCsvPocket as pocket
    import WorkbenchStrategy as strategy
    ids=[row['feature_id'] for row in results]
    if len(set(ids))!=len(ids) or not set(deferred).issubset(ids):return results
    exterior,=[row for row in results if row['feature_id'] not in deferred]
    if exterior['kind']!='exterior' or exterior['state']!='reference' or exterior['stages']:return results
    proposed=[deferred[k][0] if k in deferred else row for k,row in zip(ids,results)]
    rows=[row for row in proposed if row is not exterior]
    query=dict(items=proposed,tool_library=bound['tool_library'])
    trial=dict(plan,process_lookup=query)
    try:
        # Reuse the execution guards. The original feature faces, template matches,
        # MCS, blank and library policy must all agree before changing any winner.
        if (list(map(id,cf.selection(query)))!=list(map(id,rows)) or
                not pocket.validate_volume(trial,rows) or not pocket.confirm_main(trial)):
            return results
    except (KeyError,ValueError,TypeError,IndexError,StopIteration,OSError):
        return results
    previous=None
    revised=[]
    for key,current in zip(ids,results):
        if key not in deferred:
            revised.append(current)
            continue
        candidate,options=deferred[key]
        ready=[(v,meta,True,'已核对原表、独立区域及净尺寸毛坯，待 NX 验证')
               if v is candidate else (v,meta,ok,reason) for v,meta,ok,reason in options]
        winner,ranked=strategy.choose(ready,context,previous)
        if winner is not candidate:return results
        revised.append(dict(winner,ranked_plans=ranked,alternatives=current['alternatives']))
        final=winner['stages'][-1]
        previous=final.get('equivalent',{}).get('target_name',final['tool'])
    return revised


def search(cfg,r,bound,context=None,*,recipes=()):
    import xc_template_match as tm
    import WorkbenchMachine as machine
    context=dict(context or {})
    machine.settings(context)
    a=r['analysis']
    if a['units']!='mm':raise ValueError('只接受毫米分析')
    index,inv=catalog(cfg,bound)
    if r.get('template_inventory',{}).get('library_sha256',bound['tool_library']['sha256'])!=bound['tool_library']['sha256']:
        raise ValueError('模板预览与所选刀库摘要不符')
    profile=checked(bound['tool_library'])
    tools=read_catalog(profile)
    names=Counter(t[0] for t in tools)
    nominal=None
    raw=TEMPLATES.read_bytes()
    data=json.loads(raw)
    if data['units']!='mm' or data['version']!=1:raise ValueError('模板版本或单位不符')
    rules=defaultdict(list)
    for q in data['rules']:
        for kind in q['kinds']:rules[kind].append(q)
    cat=(Path(tm.__file__).parent/'reports/xc534_native_templates.json').read_bytes()
    if sha(cat)!=tm.INVENTORY_SHA:raise ValueError('NX 操作目录校验失败')
    native={}
    for name,q in json.loads(cat).items():
        p=Path(tm.__file__).resolve().parent/q['source']
        q['source']=str(p)
        if p.is_file() and sha(p.read_bytes())==q['sha256']:native[name]=q
    import WorkbenchCsv as csv_binding
    db,csv_rows=csv_binding.inspect(index,native,names,bound['tool_library'])
    g=r.get('automatic_features',{})
    frame={f['id']:f for f in tm.frame_features(a,g)} if g.get('features') else {}
    hole={f['id']:f['hole_index'] for f in g.get('features',[]) if 'hole_index' in f}
    coverage=r.get('feature_coverage',{})
    review=coverage.get('geometry_review',{})
    details={x['feature_id']:x for x in review.get('details',[])}
    original={x['feature_id']:x for x in coverage.get('items',[])}
    threads={q['face_tag']:q for q in r.get('nx_feature_recognition',{}).get('threads',[])}
    faces={f['tag']:f for f in a['faces']}
    available=defaultdict(list)
    import WorkbenchStrategy as strategy
    from WorkbenchCsvFrame import V9,FRAME6
    mapping=strategy.CutterMap(cfg,bound['tool_library'])
    last=[None]
    deferred={}
    for (role,digest),(meta,table) in index.items():
        current=bound.get(role,{}).get('sha256')==digest
        why=compatible(meta,bound,context)
        if current:
            why=strategy.conflict(meta,context)
            if why:raise ValueError(meta['name']+' · '+why+'，请重新选择工艺表')
            why='当前表'
        elif why=='刀库不同':
            why='逐刀核对' if role=='frame' and digest in V9|FRAME6 else '异库待核'
        meta['screen']=why or '可检索'
        if why in ('','逐刀核对','异库待核'):available[role].append((meta,table))
    import WorkbenchToolFit as fit
    tool_index=fit.Index(bound['tool_library'])
    def native_ok(role,meta,rows):
        def resolved(t):
            k,sub=csv_binding.native_key(csv_rows[role,meta['sha256']][t['line']])
            return sub in native.get(k,{}).get('subtypes',[]) and db.get((k,sub),{}).get('sha256')==native[k]['sha256']
        return rows and all(resolved(t)
                            and names[t['tool']]==1 and tool_index.check(
                                role,csv_rows[role,meta['sha256']][t['line']]['fields'])[0]=='named' for t in rows)
    import WorkbenchAccess as access
    entries,rejections=access.resolve(r,bound['tool_library'],context)
    def route(item):
        nonlocal nominal
        key,kind,role=item['feature_id'],item['kind'],item['role']
        info=details.get(key,{})
        prev=original.get(key,{})
        rule=find_rule(rules,kind,info.get('label'))
        label=info.get('label') or (rule or {}).get('label') or kind
        d=dict(item.get('descriptor',{}))
        d.update(info.get('dimensions',{}))
        # The base CSV does not attach the supplement-specific boss height.
        # Reuse only a measured boss review with the same feature identity.
        if (kind=='boss_or_top_plane' and info.get('entity')=='boss' and label=='矩形凸台'
                and 'height_mm' in info.get('dimensions',{}) and set(info['face_tags'])==set(item['face_tags'])):
            h=info['dimensions']['height_mm']
            if 'boss_height_mm' not in d:d['boss_height_mm']=h
        tags=item['face_tags']
        annotations=[threads[t] for t in prev.get('thread_faces',[]) if t in threads]
        flags=[]
        rec=dict(feature_id=key,kind=kind,label=label,face_tags=tags,base_status=item['status'],
                 base_block=item.get('block'),base_lines=[t['line'] for t in item['rows']],
                 dimensions=d,thread_data=annotations,limits=flags,tool_candidates=[],
                 stages=[],source=None,execution_ready=False,alternatives=[])
        def fallback(reason):
            hint={'frame':'分离底面、侧壁和保护区，按可达边界选择铣削策略',
                  'hole':'按轴向与孔段重建孔组，保留孔底、锥口和螺纹要求',
                  'shape':'按边界与坡度拆分区域，单独处理保护面'}.get(role,'保留原面组及方向')
            return dict(rec,level='P5',state='suggestion',name=hint,suggestions=defaults(kind,role),limits=[reason]+flags)
        import xc_nx_bore_groups as directional
        if d.get('native_basis') in ('uf_clipped_rim','nx_multiview'):
            import xc_trimmed_profile as trim,xc_multiview as mv
            guidance=(mv if d['native_basis']==mv.BASIS else trim).KINDS[kind][2]
            axes=d.get('observed_axes') or [d.get('access_axis')]
            if 'machine' in context and axes[0] and not any(machine.permitted(context,n) for n in axes):
                guidance=machine.reason(context,d['access_axis'])+' · '+guidance
            return dict(rec,level='P5',state='suggestion',name=label+' · 已识别，工艺待核',
                        suggestions=[guidance],limits=['仅几何识别，不直接生成刀路'])
        if d.get('native_basis') in (directional.BASIS,directional.SLOPE):
            if key in entries and not annotations and not prev.get('thread_faces') and not item.get('threads'):
                return access.trial_row(rec,entries[key],rules,native,dict(path=str(TEMPLATES),sha256=sha(raw)))
            note=rejections.get(key) or directional.guidance(kind,d)
            return dict(rec,level='P5',state='suggestion',name=label+' · 工艺待核',
                        suggestions=[note],limits=['已识别，未生成刀路，需另核装夹和刀具'])
        if 'machine' in context and kind=='reverse_stepped_bore' and not machine.permitted(context,machine.BACK):
            return fallback(machine.reason(context,machine.BACK))
        if 'machine' in context and 'access_axis' in d and not machine.permitted(context,d['access_axis']):
            return fallback(machine.reason(context,d['access_axis']))
        if role=='hole' and any(set(tags).intersection(v['face_tags'])
                                for v in r.get('face_review',{}).get('open_profiles',[])):
            return dict(rec,level='P5',state='suggestion',name='开口圆弧通槽',
                        suggestions=['按开口轮廓复核'],limits=['圆柱面不闭合，已排除钻孔'])
        if kind=='multi_island_floor':
            import WorkbenchIslands
            try:
                gap,_=WorkbenchIslands.prove(r,dict(item,dimensions=d))
                if 'opening_mm' in d and abs(d['opening_mm']-gap)>1.e-6:return fallback('岛间通道与实测不符')
                d['opening_mm']=gap
            except (KeyError,ValueError,IndexError,TypeError):return fallback('多岛边界、顶面或最小通道待核')
        if key in review.get('unresolved_ids',[]) or not set(tags).issubset(faces):
            return fallback('面归属未确定')
        if kind=='through_bore' and d.get('rim_face_tags'):
            flags.append('板厚 %g，直孔段 %g，入口 C%g，出口 C%g。倒角另行复核，未推断螺纹'%(
                d['depth_mm'],d['cylinder_length_mm'],d['entry_chamfer_mm'],d['exit_chamfer_mm']))
        if rule and kind!='exterior':
            failure=evidence(rule,kind,d)
            if failure:return fallback(failure)
        if item.get('thread_coverage')=='no_symbolic_thread':flags.append('缺少螺纹意图，排除攻丝行')
        if not context.get('material'):flags.append('未提供工件材料')
        if prev.get('thread_faces'):
            flags.append('螺纹需验证牙深、螺距、旋向及退刀空间')
        def from_csv(level,ref,title,line,rows):
            table=index[role,ref['sha256']][1]
            block=csv_binding.validate_chain(role,table,line,rows,kind=kind)
            if block:
                title=block['name']
            elif kind!='exterior':
                fields=csv_rows[role,ref['sha256']][line]['fields']
                if not _shape_selector(item,fields,faces):
                    raise ValueError('原表第 %d 行选面条件与当前面不符'%line)
                title=fields['name']
            stages=[dict(title=t['name'],template=t['template'],subtype=t['subtype'],tool=t['tool'],
                         line=t['line'],nx_subtype=t['subtype'] in native.get(t['template'],{}).get('subtypes',[]),
                         unique_tool=names[t['tool']]==1) for t in rows]
            if role=='hole' and ref==bound.get('hole'):
                import WorkbenchCsvBores as bores
                if (ref['sha256']==bores.OVERRIDE or ref['sha256'] in bores.pilot.TABLES) and bores.selected(bound['tool_library'],ref['sha256']):
                    flags.append(bores.notice())
            if role=='frame' and ref==bound.get('frame'):
                import WorkbenchCsvPocket as pocket
                if pocket.selected_main(bound['tool_library'],ref['sha256']):flags.append(pocket.library_notice(ref['sha256']))
            selected_rows=csv_rows[role,ref['sha256']]
            for stage,t in zip(stages,rows):
                tool_index.lib.check_preview(t)
                if role=='hole' and ref==bound.get('hole'):
                    import WorkbenchCsvDrills as drill_kit
                    if (drill_kit.al.selected(bound['tool_library'],ref['sha256']) and
                            line in drill_kit.GROUPS[ref['sha256']] and kind in ('countersunk_through_bore',drill_kit.blind.KIND)):
                        stage['cycle_library_sha256']=bound['tool_library']['sha256']
                csv_binding.bind(stage,t,selected_rows[t['line']],native,db,role,d,bound['tool_library'],profile,flags)
                status,note=tool_index.check(role,selected_rows[t['line']]['fields'])
                if status not in ('named','auto'):
                    flags.append('第 %d 行 %s · %s'%(t['line'],t['tool'],note))
                    if status in ('invalid','role','family','unknown'):stage['unique_tool']=False
                if role=='hole' and stage['tool']=='{自动}' and role in bound and ref==bound[role]:
                    import WorkbenchCsvCycles as cycles
                    if cycles.drills.row(stage) and cycles.drills.exact(stage):
                        stage['unique_tool']=True
                        if cycles.drills.prep.alloy(stage):flags.append(cycles.drills.prep.ALLOY_NOTE)
                    if ref['sha256'] in cycles.PAIRS and cycles.exact(stage):
                        stage['unique_tool']=True
                        if ref['sha256']==cycles.DEMO:flags.append(cycles.WARNING)
            if block and level!='P3' and item['status']=='matched':
                if not _recorded_chain(r,item,block):
                    flags.append('缺少独立匹配快照，仅核对原表行，特征归属待核')
                elif role=='frame' and _frame_overlap(r['automatic_strategy_matches'][key]):
                    flags.append('所选框槽表有重叠或条件未决的候选，保留原表顺序，需复核加工范围')
            if not all(t['nx_subtype'] for t in stages):flags.append('NX 子类型未全部验证')
            if not all(t['unique_tool'] for t in stages):flags.append('原表刀具规则尚未唯一绑定')
            return dict(rec,level=level,state='csv',name=title,stages=stages,
                        source=dict(path=ref['path'],sha256=ref['sha256'],line=line))
        ref=bound.get(role)
        if 'derived_from' in item:return fallback('派生工序仅追溯父工序，不作为原表工序')
        if item['status']=='matched' and (not item['rows'] or not ref or
                (item.get('source') or {}).get('sha256')!=ref['sha256'] or
                Path(item['source'].get('path',ref['path']))!=Path(ref['path']) or
                (role in ('frame','hole') and type(item.get('block_line'))!=int)):
            return fallback('原表来源、配置块或工序链缺失，需重新匹配')
        if role=='hole':
            import WorkbenchCsvDrills as dk
            import WorkbenchTapFit as tf
            original_hole=r.get('original_hole_matches',{}).get(key,{})
            if original_hole.get('status')=='matched' and len(original_hole.get('preferred_block_ids',()))>1:
                flags.append('所选孔表同优先级有多个候选，保留原表顺序，需复核孔用途')
            if any(t.get('process_type')=='16' for t in item['rows']) and (
                    len(annotations)!=1 or annotations!=item.get('threads')):
                return fallback('原表铣螺纹需核对同一孔面的唯一螺纹标注，不能仅按颜色或尺寸选用')
            try:flags.extend(tf.inspect(r,item,annotations,ref,tool_index,faces,csv_rows))
            except (KeyError,TypeError,IndexError,ValueError,OverflowError) as e:
                return fallback('攻丝核对 · '+str(e)[:150])
            if dk.ream.requested(r,item) and (not ref or kind!='countersunk_through_bore'
                or ref['sha256']not in (dk.ream.GROUPS.keys() | dk.back.GROUPS.keys()) or not (dk.plate_scope(r) or dk.ream.mixed(r,item))):
                return fallback('孔精加工要求尚无已验证的几何、工序或刀库，禁止按普通孔自动生成')
        if ref and role=='hole' and kind=='blind_bore' and d.get('cone_face_tags') and item['status']=='unknown':
            import WorkbenchCsvBoreMill as bm,WorkbenchCsvBores as bores,WorkbenchCsvTools as ct
            if ref['sha256'] in bm.TABLES and d['family']==15:
                try:
                    if not bores.selected(bound['tool_library'],ref['sha256']):return fallback('平底精孔原刀库不一致')
                    rows=bm.choose(r,item,ref,index[role,ref['sha256']][1])
                    flags.append(bm.NOTICE)
                    result=from_csv('P1',ref,'精孔D12盲铣',500,rows)
                    bm.rim_geometry(r,result)
                    lib=ct.Library(bound['tool_library'])
                    for step in result['stages']:bm.tool(step,lib.read(step['tool']))
                    return result
                except (KeyError,TypeError,ValueError,IndexError,OSError) as ex:
                    return fallback('平底精孔核对未通过。'+str(ex)[:100])
        if ref and role=='hole' and (kind=='countersunk_through_bore' or (kind==dk.blind.KIND and dk.blind.scope(r))):
            import WorkbenchCsvDrills as drills,WorkbenchCsvBores as bores
            h=ref['sha256']
            if (h in drills.TABLES and (drills.plate_scope(r) or drills.ream.mixed(r,item)) and (drills.ream.requested(r,item) or any(c.get('status')!='rejected' and c.get('source',{}).get('line') in drills.GROUPS[h]
                    for c in r.get('original_hole_matches',{}).get(key,{}).get('candidates',[])))):
                if drills.al.selected(bound['tool_library'],h):flags.append(drills.al.notice(bound['tool_library']))
                elif not bores.selected(bound['tool_library'],h):return fallback('当前刀库与所选孔表不一致')
                try:
                    title,line,rows=drills.choose(r,item,ref,index[role,h][1])
                    if kind=='countersunk_through_bore':
                        _hole_origin(r,item,ref,index[role,h][1],line,tool_index.lib)
                    flags.append(drills.prep.NOTICE if drills.prep.sequence(h,line) else
                        drills.blind.NOTICE if kind==drills.blind.KIND else drills.RIM_NOTICE if h in drills.rim.REAR else drills.NOTICE)
                    if drills.back.sequence(h,line):flags.append(drills.back.NOTICE)
                    if drills.ream.sequence(h,line):flags.append(drills.ream.NOTICE)
                    chosen=from_csv('P1',ref,title,line,rows)
                    if bores.eligible(chosen):
                        if kind==drills.blind.KIND:drills.blind.check_tip(r,chosen)
                        for step in chosen['stages']:
                            drills.source(step,tool_index.lib.read_source(drills.uid(step)))
                        return chosen
                    return fallback('原表刀具型号、直径、切削长度或孔口几何尚未核实')
                except (KeyError,TypeError,ValueError,IndexError) as ex:
                    return fallback(('原表盲孔复核未通过。'if kind==drills.blind.KIND else '原表通孔复核未通过。')+str(ex))
        if (ref and role=='hole' and ref['sha256']==csv_binding.V1_NX12
                and (kind=='countersunk_through_bore' or item.get('block_line')==518)):
            import WorkbenchCsvBores as bores
            if not bores.selected(bound['tool_library'],ref['sha256']):
                return fallback('NX12 通孔配置要求原表指定的铝-自动钻孔刀库')
            try:
                title,line,rows=bores.cycles.choose(r,item,ref,index[role,ref['sha256']][1])
                _hole_origin(r,item,ref,index[role,ref['sha256']][1],line,tool_index.lib)
                flags.append(bores.cycles.NOTICE)
                chosen=from_csv('P1',ref,title,line,rows)
                if bores.eligible(chosen):return chosen
                return fallback('自动钻头、打点或倒角刀与孔加工原表不符')
            except (KeyError,TypeError,IndexError,ValueError) as ex:
                return fallback('仅验证含 C0.3 入口的 D3.5 单通孔，保留原始判定。'+str(ex))
        if ref and role=='hole' and kind=='stepped_through_bore':
            import WorkbenchCsvBores as bores
            h=ref['sha256']
            if h in bores.pilot.TABLES:
                try:
                    if not bores.selected(bound['tool_library'],h):
                        return fallback('反面孔表需要已确认的 FBSJ自动钻孔刀库，禁止跨库取刀')
                    title,line,rows=bores.pilot.choose(r,item,ref,index[role,h][1])
                    _hole_origin(r,item,ref,index[role,h][1],line,tool_index.lib)
                    bores.pilot.geometry(r,rec)
                    flags.append('原表初筛未决，已复核 NX STEP2HOLE、逐段深度、累计深度及底孔毛坯。只加工上段。')
                    chosen=from_csv('P1',ref,title,line,rows)
                    if bores.eligible(chosen):return chosen
                    return fallback('上段孔加工原行或刀具未能核实')
                except (KeyError,IndexError,TypeError,ValueError) as ex:
                    return fallback('反面两段孔未通过复核，需单孔板件和隐藏底孔毛坯 XC_PREBORE_BLANK。'+str(ex))
        if kind=='top_region':
            if stock_reference(r,bound,item):
                net=r['config']['setup_binding']['blank']['offsets']['PositiveZ']==0.
                if net:d.update(tm.base_wall_evidence(a))
                return dict(rec,kind='exterior',level='REF',state='reference',
                            name='净尺寸矩形顶面，仅作框槽基准' if net else '矩形顶面由整件毛坯工序覆盖')
            import WorkbenchCsvDrills as drill_table
            if drill_table.rear_top(r,item) and drill_table.plate_scope(r):
                return dict(rec,kind='exterior',level='REF',state='reference',name='已加工顶面，仅作反面倒角基准')
        if kind=='exterior':
            import WorkbenchCsvExterior as exterior
            import WorkbenchCsvChamfer as chamfer
            if (role=='shape' and ref and (ref['sha256'] in exterior.ROUTES or ref['sha256'] in chamfer.PROFILES) and
                item['status']=='selected' and item.get('source')==ref and item['rows']):
                try:
                    result=from_csv('P1',ref,item['block'],item['rows'][0]['line'],item['rows'])
                    if ref['sha256'] in chamfer.PROFILES:
                        model=chamfer.checked(r,bound,result)
                        d.update(region='四条上棱的 0.2 mm × 45° 倒角',wall_scope='全周倒角，单独验证加工前直角体与成品')
                        result['face_tags']=model['target']
                        if len(result['stages'])>1:d.update(region='四周竖壁及四条 0.2 mm × 45° 上棱',wall_scope='四壁分层及倒角，仅供副本试算')
                        if 'surface' in model:d.update(region='四周竖壁、上棱倒角及选色凹球面',wall_scope='按原表顺序，仅限副本试算')
                        if 'surfaces' in model:d.update(region='圆角型腔、四周竖壁、上棱倒角及三处选色凹球面',wall_scope='铝件-IPW 按原表顺序试算')
                        if 'center' in model:d.update(region='带内圆角的七段外轮廓',wall_scope='D10 开粗、D4 清角及倒角，限副本试算')
                        return result
                    specs=exterior.checked(r,bound,result)
                    rect=specs[0]['shape_template']['rectangle']
                    d.update(region=rect['qualification'],wall_scope='外形边界已核对，仅供副本验证')
                    result['face_tags']=list(rect['outer_plane_tags'])
                    return result
                except (ValueError,RuntimeError,KeyError,TypeError,IndexError,OSError) as e:
                    flags.append('外形未采用 '+str(e)[:160])
            return dict(rec,level='REF',state='reference',name='外形基准，未绑定侧壁')
        # Evaluate complete sequences, keeping source row order and selector restrictions.
        offers=[]
        def consider(level,resource,name,line,rows):
            import WorkbenchCsvFrame as cf
            meta=index[role,resource['sha256']][0]
            before=len(flags)
            v=from_csv(level,resource,name,line,rows)
            v['limits']=list(flags)
            del flags[before:]
            valid=native_ok(role,meta,rows)
            why='' if valid else '原操作或刀具未唯一绑定'
            if (role=='frame' and meta['sha256'] in V9|FRAME6 and meta['library']!=Path(bound['tool_library']['path']).stem):
                v['transfer_required']=True
                try:
                    for stage in v['stages']:
                        proof=mapping.bind(meta,stage['tool'],d)
                        effective=dict(stage['parameter_source'],tool_name=proof['target_name'])
                        if (not stage['nx_subtype'] or not stage['nx_builder'] or
                            tool_index.check(role,effective)[0]!='named'):raise ValueError('目标刀用途或原生工序不符')
                        stage['equivalent']=proof
                    for stage in v['stages']:stage['unique_tool']=True
                    valid=True
                    why='等效刀通过尺寸复核，待 NX 验证'
                    v['limits']=list(flags)+[why]
                except (ValueError,TypeError,KeyError,IndexError,OSError) as exc:
                    valid=False
                    for stage in v['stages']:stage.pop('equivalent',None)
                    why='等效刀未通过 · '+str(exc)[:65]
            if meta['screen']=='异库待核':
                valid=False
                # Provide exact alternatives without granting unqualified native builders.
                try:
                    proofs=[mapping.transfer(meta['library'],s['tool']) for s in v['stages']]
                    if not proofs:raise ValueError('原工序为空')
                    for stage,proof in zip(v['stages'],proofs):stage['equivalent']=proof
                    why='刀具参数一致，专用序列及装配待原生验证'
                except (KeyError,OSError,TypeError,ValueError,IndexError) as exc:
                    why='异库刀具待核 · '+str(exc)[:65]
            if role=='frame' and valid:
                import WorkbenchCsvPocket as pocket
                query=dict(items=[v],tool_library=bound['tool_library'])
                valid=bool(cf.selection(query))
                if (not valid and level in ('P1','P2') and resource==bound.get('frame')
                        and pocket.selected_main(query['tool_library'],resource['sha256'])
                        and pocket.eligible(query,v)):
                    # The single-row probe cannot see the surrounding plate yet.
                    deferred[key]=(v,offers)
                if not valid:why='需专用加工区域或原生构造器'
            if level=='P3' and role!='frame' and valid:
                valid=False
                why='专用序列须绑定对应主表'
            offers.append((v,meta,valid,why or '已核对尺寸及刀具，待 NX 验证'))
        if (key not in recipes and ref and item['status']=='matched' and item['rows']
                and item.get('thread_coverage') not in ('pilot_only','no_symbolic_thread') and prev.get('reason')!='pilot_only'
                and item['source']['sha256']==ref['sha256']):
            if item.get('execution_ready') is False:flags.append('所选原表仅匹配预览')
            table=index[role,ref['sha256']][1]
            level=selected_tier(item,table,r)
            consider(level,ref,item.get('block') or Path(ref['path']).stem,
                     item['rows'][0]['line'] if role=='shape' else item['block_line'],item['rows'])
        if rule and not prev.get('thread_faces'):
            rec['alternatives']=alternatives(item,d,available[role])
        if (key not in recipes and not d.get('rim_face_tags') and not prev.get('thread_faces') and prev.get('reason')!='pilot_only'
                and item.get('thread_coverage')!='pilot_only' and item['status'] not in ('unknown','ambiguous','partitioned')):
            for meta,table in available[role]:
                try:
                    offer=other_rows(item,meta,table,frame,hole,a,faces)
                    if not offer:continue
                    name,line,rows=offer
                    if any(t['subtype'] in ('G84','TAPPING','THREAD_MILLING') for t in rows):continue
                    consider('P3',meta,name,line,rows)
                except (ValueError,KeyError,TypeError,IndexError,OSError,RuntimeError) as e:
                    flags.append(meta['name']+' '+str(e)[:120])
        if offers:
            winner,ranked=strategy.choose(offers,context,last[0])
            rec['ranked_plans']=ranked
            if winner:
                winner.update(ranked_plans=ranked,alternatives=rec['alternatives'])
                final=winner['stages'][-1]
                last[0]=final.get('equivalent',{}).get('target_name',final['tool'])
                return winner
            flags.append('跨库候选待核对，未替换原工序')
        if not rule:return fallback('当前库未覆盖此类几何')
        if item['status'] in ('unknown','ambiguous','partitioned'):flags.append('原表附加条件未决')
        if item['status']=='dimension_candidate':flags.append('保留原表尺寸候选，独立匹配 XC 工艺')
        if rule['setup']!='正面':flags.append('装夹要求 '+rule['setup'])
        flags.append(rule['limit'])
        if kind in ('open_slot_region','through_slot','through_capsule_slot','inclined_wall_slot') and d.get('width_mm'):
            rec['width_limit_mm']=min(d['width_mm'],d.get('opening_mm',d['width_mm']))
        if rule['tool']=='球刀' and d.get('sampled_slopes_deg'):
            threshold=r.get('config',{}).get('steep_angle')
            if threshold and 0<threshold<90:
                rec['slope_split_deg']=threshold
                flags.append('陡缓分界 %g°，采样不代表全域'%threshold)
        steps=list(rule['stages'])
        if prev.get('thread_faces'):
            steps.append(dict(subtype='THREAD_MILLING',title='外螺纹铣削' if prev['reason']=='external_thread' else '按标注段铣内螺纹'))
        if kind in STACK:
            min_idx=min(range(len(d['axial_segments'])),key=lambda j:d['axial_segments'][j]['diameter'])
            rec['segments']=[dict(segment=j+1,diameter_mm=s['diameter'],depth_mm=s['depth'],
                                  face_tag=s['face_tag'],side='背面' if kind=='reverse_stepped_bore' and j>min_idx else '正面',
                                  threaded=s['face_tag'] in prev.get('thread_faces',[]))
                             for j,s in enumerate(d['axial_segments'])]
        if d.get('rim_face_tags'):
            import WorkbenchP4 as p4
            if (kind!='through_bore' or annotations or prev.get('thread_faces')
                    or not p4.choices(dict(rec,tool_class='平刀'),faces,p4.mills(bound['tool_library']))):
                return fallback('双端倒角通孔需核实螺纹或更换足够刃长的铣刀')
            steps=[dict(subtype='HOLE_MILLING',title='螺旋铣通孔直段')]
            rule=dict(rule,tool='平刀')
            flags.append('按全板厚校验刃长。入口及出口倒角另加工')
        if kind=='cone_bottom_bore' and [s['subtype'] for s in steps]==['SPOT_DRILLING','DRILLING']:
            import WorkbenchCatalogCutters as cat,WorkbenchP4 as p4,xc_hole_tools as ht
            lib=bound['tool_library']
            trial=dict(kind=kind,stages=steps,dimensions=d,thread_data=annotations or item.get('threads'))
            if lib['sha256']==cat.V9:
                pair=cat.cone_pair(lib,trial,p4.cylinders(dict(info=faces),trial),ht.catalog(lib['path']),faces)
                if not pair:return fallback('未找到唯一匹配的同径、同钻尖角且刃长足够的钻头，锥底孔未生成')
                drill=pair['DRILLING'][0]
                if drill['sha256']!=lib['sha256']:
                    flags.append('跨库选刀 · 孔加工示范刀库 · %s · %.2f°，请核实现场刀具'%(drill['name'],drill['point_angle']))
        if (kind in ('through_bore','blind_bore') and not annotations and not prev.get('thread_faces')
                and len(d.get('axial_segments',[]))==1 and not d.get('cone_face_tags')
                and [s['subtype']for s in steps]==['SPOT_DRILLING','DRILLING']):
            # Choose an explicit P4 interpolation stage before preview. Never pass off
            # an arbitrary-diameter envelope cutter as a drill from the selected library.
            import WorkbenchCatalogCutters as cat,WorkbenchP4 as p4,xc_hole_tools as ht
            lib=bound['tool_library']
            if lib['sha256']==cat.V9:
                seg=dict(diameter=d['diameter_mm'],depth=d['depth_mm'],axis=[0,0,1])
                trial=dict(kind=kind,stages=steps)
                cutters=p4.mills(lib)
                if (not cat.route(lib,trial,[seg]) and not cat.axial_pair(lib,trial,[seg],ht.catalog(lib['path']),cutters)
                        and p4.choices(dict(rec,tool_class='平刀'),faces,cutters)):
                    steps=[dict(subtype='HOLE_MILLING',title='平刀螺旋铣孔')]
                    rule=dict(rule,tool='平刀')
                    flags.append('无适配的等径刀，改用 P4 螺旋铣孔，需验证孔底和孔壁')
        native_name='ms_cam_hole' if role=='hole' else 'ms_cam_frame'
        stages=[]
        for op in steps:
            name=native_name
            if op['subtype'] not in native.get(name,{}).get('subtypes',[]):name='ms_cam_frame'
            if op['subtype'] not in native.get(name,{}).get('subtypes',[]):return fallback('未验证 NX 模板 '+op['subtype'])
            stages.append(dict(op,template=name,nx_subtype=True,native_sha256=native[name]['sha256']))
        if nominal is None:nominal=nominal_catalog(bound['tool_library'])
        options=tool_options(rule['tool'],d,nominal)
        if not options:flags.append('未绑定'+rule['tool'])
        return dict(rec,level='P4',state='recipe',name=rule['label']+' · '+rule['setup'],stages=stages,
                    source=dict(path=str(TEMPLATES),sha256=sha(raw),rule=rule['id']),
                    setup=rule['setup'],tool_class=rule['tool'],tool_candidates=options)

    import WorkbenchCsvExterior as exterior
    matches,top=exterior.plate_matches(r.get('template_matches',[]),details,a,bound)
    results=[route(t) for t in matches if t.get('face_tags')]
    if not review.get('unresolved_ids'):
        results=_rank_bound_pockets(r,bound,results,deferred,context)
        import WorkbenchCsvDrills as drill_table
        results=drill_table.net_demo_top(r,bound,results)
        results=_net_hole_top(r,bound,results)
    import WorkbenchCsvChamfer as chamfer
    import WorkbenchCsvSlope as slope
    if not review.get('unresolved_ids'):
        import WorkbenchCsvNotch as notch
        results=notch.combine(r,bound,results)
    if bound.get('shape',{}).get('sha256') in slope.COLORS and len(results)==2 and not review.get('unresolved_ids'):
        try:
            combined=route(slope.join(r,bound))
            if chamfer.eligible(bound,combined):results=[combined]
        except (ValueError,KeyError,TypeError,IndexError):pass
    import WorkbenchCsvIpw as ipw
    if (bound.get('shape',{}).get('sha256')==ipw.HASH and len(results)==5 and not review.get('unresolved_ids')
        and all(t['level']=='P1' for t in results if t['kind']=='surface')):
        try:
            pocket,=[i for i in results if i['kind']=='rounded_rectangular_pocket']
            if pocket['level']=='P2' and pocket['state']=='csv' and pocket['source']['sha256']==bound['frame']['sha256']:
                combined=route(ipw.join(r,bound))
                if chamfer.eligible(bound,combined):
                    combined['limits'].append('优先采用已选铝件-IPW 的四道型腔工序。框槽候选 '+pocket['name']+' 第 '+str(pocket['source']['line'])+' 行保留在匹配记录，不重复加工')
                    results=[combined]
        except (ValueError,KeyError,TypeError,IndexError):pass
    if top and bound.get('shape',{}).get('sha256') in chamfer.PROFILES:
        for q in results:
            if q['feature_id']==top:
                q.update(level='REF',state='reference',name='六面平板，未建模上棱倒角',stages=[],source=None,
                         execution_ready=False)
                q['limits'].append('未识别到原表需要的四条 0.2 mm × 45° 上棱倒角，禁止用平板顶面替代')
    if top and any(exterior.eligible(bound,q) for q in results):
        for q in results:
            if q['feature_id']==top:
                q.update(level='REF',state='reference',name='顶面由外形飞顶面工序负责',stages=[],source=None,
                         execution_ready=False)
                q['limits'].append('六面平板无独立凸台，保留原表候选记录，不重复加工')
    import WorkbenchIslands
    WorkbenchIslands.combine(r,results)
    results=_plate_lookup(r,bound,results)
    counts=Counter(t['level'] for t in results)
    return dict(version=1,inventory=inv,counts={k:counts[k] for k in (*LEVELS,'REF')},
                items=results,transitions=list(edge_candidates(coverage.get('transitions',[]),faces,rules,native)),units='mm',tool_library=bound['tool_library'],rules_sha256=sha(raw),
                scope='process_lookup_only',native_generated=False,context=context,
                checks=['刀具候选仅核名义尺寸','刃长与刀柄、夹具、进退刀及干涉未验证'])


def summary(result):
    c=result['counts']
    return ' · '.join('%s %d'%(n,c[n]) for n in LEVELS)+' · 参考 %d'%c['REF']
