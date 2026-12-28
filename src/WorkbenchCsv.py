"""Bind original CSV lines to the exact referenced NX type and selected tool library.

A form or operation can exist in NX before a feature-specific path is possible.
Keep those states separate, including when the selected drill cannot reach.
"""
import csv,hashlib,json,math,re
from pathlib import Path

MANIFEST_SHA='997527d58b66cf4c2faf96b748df9361dd6b185a1359df4e3885c0cf15bba644'

def digest(buf):
    return hashlib.sha256(buf).hexdigest()

def _columns(table):
    if 'blocks' in table and table.get('domain')!='frame':
        from xc_hole_strategy import FIELDS17,FIELDS19,FIELDS22
        return {1:FIELDS17,3:FIELDS19,4:FIELDS22}[table['version']]
    if table.get('source_version')==6:
        from xc_frame_source_program import V6_FIELDS
        return V6_FIELDS
    from xc_ms_strategy import FIELDS
    return FIELDS

def validate_rows(meta,table,raw):
    name=str(meta.get('name') or meta.get('path',''))
    h=meta['sha256']
    if digest(raw)!=h or table['source']['sha256']!=h:raise ValueError('工艺文件已变化 '+name)
    lines=raw.splitlines()
    fields=_columns(table)
    rows={}
    # Equal operation text is common, even within a single file. The block
    # and physical line remain part of the identity after parsing.
    groups={}
    for block in table.get('blocks',[]):
        src=block['source'];n=src['line']
        if (type(n)!=int or not 1<=n<=len(lines) or src['sha256']!=h
                or block['id']!=h+':'+str(n) or n in groups):
            raise ValueError('配置块与原表不符 '+name+' '+str(n))
        groups[n]=[]
    last=0
    for row in table['rows']:
        q=row['source'];n=q['line']
        parent=q.get('block_line')
        prefix=h if parent is None else h+':'+str(parent)
        if (type(n)!=int or not last<n<=len(lines) or q['sha256']!=h
                or digest(lines[n-1])!=q.get('row_sha256') or row['id']!=prefix+':'+str(n)
                or row.get('raw_line')!=lines[n-1].decode('gb18030')):
            raise ValueError('原工序与文件行不符 '+name+' '+str(n))
        if 'extra_cells' in row:
            # V4 exterior has its own byte-trimming convention.
            from xc_shape_source_program import _trim
            cells=[_trim(v).decode('gb18030') for v in lines[n-1].split(b',')]
        else:
            cells=next(csv.reader([row['raw_line']],strict=True))
        if (cells!=row['cells'] or len(cells)<len(fields) or dict(zip(fields,cells))!=row['fields']
                or cells[len(fields):]!=row.get('extra_cells',[])):
            raise ValueError('原工序参数与文件行不符 '+name+' '+str(n))
        if 'blocks' in table:
            if (type(parent)!=int or parent not in groups or parent>=n or row.get('block_id')!=prefix):
                raise ValueError('原工序与配置块不符 '+name+' '+str(n))
            groups[parent].append(n)
        elif parent is not None or row.get('block_id') is not None:
            raise ValueError('外形工序不应附加配置块 '+name+' '+str(n))
        rows[n]=row
        last=n
    for block in table.get('blocks',[]):
        n=block['source']['line']
        if groups[n]!=block['row_lines']:
            raise ValueError('配置块工序缺失或错序 '+name+' '+str(n))
    return rows

def validate_chain(role,table,line,preview,*,kind=None):
    """Check one indivisible source chain before tool selection or ranking."""
    numbers=[r.get('line') for r in preview]
    if type(line)!=int or not numbers or any(type(n)!=int for n in numbers):
        raise ValueError('原工序行号缺失或无效')
    if role=='shape':
        # A color-selected surface can stand alone. Exterior joins must keep
        # every ordinary row and either all the selectors or none of them.
        outer=[];selectors=[]
        for row in table['rows']:
            f=row['fields']
            target=selectors if f['process_type']=='605' or f['face_color'] or f['face_attribute'] else outer
            target.append(row['source']['line'])
        if kind=='exterior':
            valid=bool(outer) and line==numbers[0] and numbers in (outer,sorted(outer+selectors))
        else:
            valid=numbers==[line] and line in selectors
    else:
        block=next((b for b in table['blocks'] if b['source']['line']==line),None)
        valid=block and numbers==block['row_lines'] and (role!='hole' or block['segments'])
    if not valid:
        raise ValueError('原表第 %d 行工序链缺失、跨块或错序，需重新匹配'%line)
    if role!='shape':return block

def native_map():
    path=Path(__file__).with_name('WorkbenchCsvTypes.json')
    raw=path.read_bytes()
    if digest(raw)!=MANIFEST_SHA:raise ValueError('NX 模板工序目录已变化，需重新回读')
    return {(p['template'],p['subtype']):p for p in json.loads(raw)['entries']}

def native_key(row):
    """Keep original CSV bytes and fields; resolve only the pinned legacy references."""
    source=row['source']
    f=row['fields']
    raw=f['template'],f['subtype']
    if (source['sha256']=='bbda19d65ef112fb3694b00629e3ba1b4718135b4b3ff1fb4db39f4f8c91ddaa'
        and source['line'] in (28,43,59,75,91,107,123,138,251,296,341,386,431)
        and raw==('ms_cam_hole2','孔铣-精') and f['process_type']=='13'):
        return 'DK-6061','孔铣-精'
    if (source['sha256']=='ca649a667f84c3ef7edf00c19214025832401247267f63902b3edf8e817a8845'
        and source['line']==171 and raw==('ms_cam_frame','登高往复') and f['process_type']=='303'):
        # Sloped open step only. This never qualifies a closed pocket for open cutting.
        return 'ms_cam_frame','等高开放往复'
    return raw

def inspect(index,native,names,selected):
    db=native_map()
    rows={}
    for key,(meta,table) in index.items():
        items=validate_rows(meta,table,Path(meta['path']).read_bytes())
        rows[key]=items
        counts=dict(nx_readback=0,redirected=0,missing_subtype=0,unverified_builder=0,automatic=0,unique=0,unresolved=0)
        for v in items.values():
            f=v['fields'];k,sub=native_key(v)
            if (k,sub)!=(f['template'],f['subtype']):counts['redirected']+=1
            p=db.get((k,sub))
            if sub not in native.get(k,{}).get('subtypes',[]):counts['missing_subtype']+=1
            elif not p or native[k]['sha256']!=p['sha256']:counts['unverified_builder']+=1
            else:counts['nx_readback']+=1
            if f['tool_name'].startswith('{自动'):counts['automatic']+=1
            elif names.get(f['tool_name'],0)==1:counts['unique']+=1
            else:counts['unresolved']+=1
        counts['declared_library_matches']=not meta['library'] or meta['library']==Path(selected['path']).stem
        meta['csv_preflight']=counts
    return db,rows

# The NX12 V1 hole table has no use filter or rule column. Its {自动}
# drill gets an exact, unambiguous candidate only, never a diameter fallback.
V1_NX12='0e548dd66b9f57b90ac4302abf423caf87e48bb0599c8820d0f19c6284cc9dfc'
V1_DRILLS='597dc9242e7da194cc10382c2b99fc0e733ff660c04b9d34d7c45a8eacf99d11'

def check_drill_label(t):
    # A simple diameter label is only a consistency check. It can never supply geometry.
    match=re.fullmatch(r'(?:ZT?|DR|D)([0-9]+(?:\.[0-9]+)?)',t['name'],re.I)
    if match and not abs(float(match[1])-t['dimensions_mm']['D'])<.00001:
        raise ValueError('钻头 %s 的名称与库内直径 %g mm 不一致，请核对原记录'%(t['name'],t['dimensions_mm']['D']))

def legacy_drill(row,selected,diameter,depth):
    import xc_hole_tools as holes
    f=row['fields']
    if (row['source']['sha256']!=V1_NX12 or selected['sha256']!=V1_DRILLS or
            (f.get('template'),f.get('subtype'),f.get('tool_name'),f.get('hole_segment'),f.get('cut_type'))!=
            ('ms_cam_hole2','G83','{自动}','0','{自动}')):
        raise ValueError('此原表或刀库未验证无规则列选刀')
    lib=holes.catalog(selected['path'])
    if lib['sha256']!=selected['sha256']:raise ValueError('选刀期间刀库已变化')
    matches=[t for t in lib['tools'] if t['family']=='drill' and abs(t['dimensions_mm']['D']-diameter)<.000001]
    if len(matches)!=1:raise ValueError('指定库内没有唯一同径钻头，不使用邻近直径')
    t=matches[0]
    check_drill_label(t)
    dim=t['dimensions_mm'];fl=dim['FL']
    if (t['reasons'] or t['codes']!=[0,2,0] or not 0<fl<=dim['L']<math.inf or
            dim['R']!=0. or t['fields']['230']['value']!=118.):
        raise ValueError('旧表钻头刀型、刃长或角度未验证')
    tip=diameter*.5/math.tan(math.radians(t['fields']['230']['value']*.5))
    if abs(tip-t['fields']['240']['value'])>.00051:raise ValueError('钻尖长度与角度不符')
    if depth+tip>fl:raise ValueError('同径钻头刃长不足以覆盖孔段和钻尖')
    return dict(source_id=t['id'],name=t['name'],diameter_mm=diameter,
                flute_mm=fl,segment_depth_mm=depth,below_segment_depth=False,
                mode='xc_v1_unique_exact_diameter',reach_verified=False)

def sized_drill(row,dim,selected,profile):
    import ms_tool_library_reader as lib,xc_hole_tools as holes,xc_hole_auto_tool as rules
    if digest(profile)!=selected['sha256']:raise ValueError('刀库哈希不一致')
    f=row['fields']
    if f['process_type']!='12' or f.get('hole_segment') not in ('0','1'):
        raise ValueError('此版本自动选刀规则需单独验证')
    seg,=dim['axial_segments']
    length=float(seg['depth']);dia=float(seg['diameter'])
    if not (0<length<math.inf and 0<dia<math.inf and
            abs(dia-dim['diameter_mm'])<.00001 and abs(length-dim['depth_mm'])<.00001):
        raise ValueError('圆柱孔段尺寸不一致')
    if 'auto_tool_rule' not in f:return legacy_drill(row,selected,dia,length)
    rec,trace=rules.select(row,dict(segments=[seg]),lib.parse_bytes(profile)['records'],dict(auto_create=dict(effective=False)))
    source_id='%s:%d:%d'%(selected['sha256'],rec['index'],rec['offset'])
    table=holes.catalog(selected['path'])
    if table['sha256']!=selected['sha256']:raise ValueError('匹配时刀库版本变化')
    t,=[x for x in table['tools'] if x['id']==source_id]
    d=t['dimensions_mm'];fl=d['FL']
    if (t['family']!='drill' or t['reasons'] or not 0<fl<=d['L']<math.inf or not abs(d['D']-dia)<.00001
            or t['name']!=rec['name']['value'] or not trace['original_automatic_priority_verified']):
        raise ValueError('未找到与孔径一致的可用钻头')
    check_drill_label(t)
    # A lower bound, not an assertion that the cutting length includes all offsets and the tip.
    return dict(source_id=source_id,name=t['name'],diameter_mm=dia,flute_mm=fl,segment_depth_mm=length,
                below_segment_depth=fl<length,mode=trace['mode'],reach_verified=False)

def bind(stage,source,row,native,db,role,dimensions,selected,profile,flags):
    f=row['fields'];meta=row['source']
    if (type(source.get('line'))!=int or meta['line']!=source['line'] or source.get('id')!=row['id']
        or source.get('row_sha256')!=meta['row_sha256'] or source.get('process_type')!=f['process_type']
        or source.get('hole_segment')!=f.get('hole_segment')
        or any('derived_from' in v or v.get('csv_sha256',meta['sha256'])!=meta['sha256']
               or v.get('parameter_source',f)!=f for v in (source,stage,row))
        or stage.get('row_sha256',meta['row_sha256'])!=meta['row_sha256']
        or type(stage.get('line'))!=int or stage['line']!=meta['line']
        or any(f[k]!=source.get(key) or f[k]!=stage.get('title' if key=='name' else key)
               for k,key in [('name','name'),('template','template'),('subtype','subtype'),('tool_name','tool')])):
        raise ValueError('工序预览与原表不符，第 %s 行'%meta['line'])
    k,sub=native_key(row)
    if (k,sub)!=(f['template'],f['subtype']):
        stage.update(original_native=[f['template'],f['subtype']],template=k,subtype=sub,
                     nx_subtype=sub in native.get(k,{}).get('subtypes',[]))
        flags.append('第 %d 行旧版工序转接到 %s / %s，需核对加工区及切削参数'%(meta['line'],k,sub))
    p=db.get((k,sub))
    verified=bool(stage['nx_subtype'] and p and p['sha256']==native[k]['sha256'])
    stage.update(csv_sha256=meta['sha256'],row_sha256=meta['row_sha256'],process_type=f['process_type'],
                 native_sha256=native.get(k,{}).get('sha256'),nx_builder=p['builder'] if verified else None,
                 parameter_source=dict(f),parameters_applied=False)
    if not verified:flags.append('第 %d 行未验证原生工序 %s / %s'%(meta['line'],k,f['subtype']))
    if role=='hole' and f['tool_name'] in ('{自动}','{自动平钻}') and f['process_type']=='12':
        try:
            tool=stage['drill_candidate']=sized_drill(row,dimensions,selected,profile)
            if tool['below_segment_depth']:
                flags.append('第 %d 行 %s 刃长 %g mm 小于孔段 %g mm，禁止按该候选生成'%(
                    meta['line'],tool['name'],tool['flute_mm'],tool['segment_depth_mm']))
            else:flags.append('第 %d 行自动选刀候选 %s，待核对刀尖与装夹'%(meta['line'],tool['name']))
        except (ValueError,KeyError,TypeError,IndexError,OSError) as e:
            flags.append('第 %d 行未能解析钻头候选 %s'%(meta['line'],str(e)[:130]))

def summary(inv):
    q=[v['csv_preflight']for v in inv['sources']if 'csv_preflight' in v]
    if not q:return ''
    return 'NX 类型映射 %d / %d 行，含旧表转接 %d 行，%d 份表有未验证行。'%(
        sum(a['nx_readback']for a in q),inv['rows'],sum(a.get('redirected',0)for a in q),sum(bool(a['missing_subtype'] or a['unverified_builder'])for a in q))
