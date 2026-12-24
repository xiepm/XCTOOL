"""Original V6/V9 frame rows in isolated batch copies only. Never write NC or approve a parameter mapping."""
import WorkbenchP4 as p4,WorkbenchP4Recheck as qc,WorkbenchGouge as gx,WorkbenchMaterial as mat
import traceback,math
from pathlib import Path
import json

def snapshot(b,cc):
    rec={}
    for key,obj,field in [
        ('spindle_rpm',b.FeedsBuilder,'SpindleRpmBuilder'),('cut_feed',b.FeedsBuilder,'FeedCutBuilder'),
        ('side_stock',b.CutParameters,'WallStock'),('floor_stock',b.CutParameters,'FloorStock'),
        ('offset',b.CutParameters,'PartStockOffset'),('depth_per_cut',b,'DepthPerCut'),
        ('top_offset',b,'TopOffset'),('bottom_offset',b,'ZDepthOffset'),('stepover',b.BndStepover,'DistanceBuilder')]:
        try:rec[key]=getattr(obj,field).Value
        except AttributeError:rec[key]=None
    if type(b).__name__=='CavityMillingBuilder':
        rec.update(pattern=str(b.CutPattern.CutPattern),part_stock=b.CutParameters.PartStock.Value,
            same_stock=b.CutParameters.FloorSameAsPartStock,part=cc._core._tags(b.PartGeometry),
            area=cc._core._tags(b.CutAreaGeometry),walls=[],level_step=b.CutLevel.GlobalDepthPerCut.DistanceBuilder.Value,
            step_type=str(b.BndStepover.StepoverType),level_type=str(b.CutLevel.GlobalDepthPerCut.StepoverType))
        return rec
    rec.update(pattern=str(b.CutPattern.CutPattern),walls_only=b.CutParameters.CutWallsOnly,
        same_stock=b.CutParameters.FloorSameAsPartStock,auto_wall=b.Geometry.AutoWallSelection,
        part=cc._core._tags(b.PartGeometry),area=cc._core._tags(b.CutAreaGeometry),walls=cc._core._tags(b.WallGeometry))
    return rec

def pin_finish_tolerance(cp):
    """Keep native quarter arcs stable on enclosed side-access jobs."""
    t=cp.Tolerances
    values=[min(.001,float(v)) for v in (t.Value0,t.Value1)]
    if min(values)<=0:raise ValueError('底侧精修公差无效')
    t.InheritanceStatus=False
    t.Value0,t.Value1=values
    return values


def verify_finish_tolerance(builder,ev):
    if 'finish_tolerance_mm' in ev:
        if not builder.UseExactPositioning:
            raise ValueError('底侧精修未使用 NX 精确定位')
        points=builder.NonCuttingBuilder.GetRegionStartPoints()
        if len(points)!=1 or math.dist([points[0].Coordinates.X,points[0].Coordinates.Y,points[0].Coordinates.Z],
                                      ev['start_point'])>1.e-7:
            raise ValueError('底侧精修进刀点回读不一致')
        t=builder.CutParameters.Tolerances
        if t.InheritanceStatus or math.dist([t.Value0,t.Value1],ev['finish_tolerance_mm'])>1.e-9:
            raise ValueError('底侧精修公差回读不一致')


def configure(ctx,nx,item,stage,ev):
    import complex_cam as cc
    setup=ctx['setup'];oc=setup.CAMOperationCollection;cam=nx.CAM;part=ctx['part'];c=ctx['cfg']
    name=ev['name'];t=ctx['tools'][ev['tool']]
    f=stage['parameter_source'];d=item['dimensions']
    rough=f['process_type']=='301'and f['area_face_type']=='0'
    if not rough and (f['process_type']!='503' or f['area_face_type'] not in ('2','3')):raise ValueError('requires qualified floor or walls')
    walls=f['area_face_type']=='2'
    tags=d['side_face_tags'] if walls else d['seed_face_tags']
    if not tags or not set(tags)<=set(item['face_tags']):raise ValueError('missing walls')
    if not walls and (len(tags)!=1 or ctx['info'][tags[0]]['normal'][2]<.99999):raise ValueError('ambiguous floor')
    if rough:
        if float(f['top_offset']) or float(f['bottom_offset']):raise ValueError('unsupported level shift')
        # Exclude external stock walls extending below this specific pocket.
        z=ctx['info'][tags[0]]['bounds'][5]
        tags=tags+[k for k in d['side_face_tags'] if ctx['info'][k]['bounds'][2]>=z-.00001]
        if not set(tags)<=set(item['face_tags']):raise ValueError('ambiguous wall')
    op=oc.Create(ctx['program'],ctx['method'],t,ctx['wp'],f['template'],f['subtype'],cam.OperationCollection.UseDefaultName.FalseValue,name)
    setup.SetTemplateStatus([op],False,False)
    ev.update(geom_tags=tags,builder=stage['nx_builder'])
    for k,v in [('TABLE',stage['csv_sha256']),('LINE',str(stage['line'])),('HASH',stage['row_sha256']),
               ('TEMPLATE',stage['native_sha256']),('FEATURE',item['feature_id']),('TOOL',ev['tool'])]:
        op.SetUserAttribute(('XC_PARENT_' if ev.get('derived_from') else 'XC_CSV_')+k,-1,v,nx.Update.Option.Now)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        if type(b).__name__!=stage['nx_builder']:raise ValueError('wrong builder')
        import WorkbenchCsvMilling as milling
        milling.inherit_registers(b)
        ev['prior']=snapshot(b,cc)
        cc._core._geometry_binding(b,'PartGeometry',[ctx['body']])
        geom='WallGeometry' if walls else 'CutAreaGeometry'
        cc._core._geometry(b,geom,[ctx['faces'][k]for k in tags],0.,c['tolerance'])
        if rough:
            import xc_strategy_fields as xf
            uf=nx.UF.UFSession.GetUFSession()
            mode=dict(operation_type=0x104,stepover_type=int(uf.Param.AskIntValue(op.Tag,270)),
                      source=dict(native_class=type(op).__name__,tag=op.Tag))
            if type(op).__name__!='CavityMilling':raise ValueError('wrong operation')
            params=ev['consumer']=xf.resolve_frame_fields(f,native_mode=mode,
                source=dict(hash=stage['row_sha256'],line=stage['line']))
            if not params['ok'] or set(w['field'] for w in params['writes'])!={'side_stock','floor_stock'}:raise ValueError('source consumer')
            b.ToolAxisFix.ToolAxisType=cam.ToolAxisFixed.Types.Fixed
            b.ToolAxisFix.Vector=part.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
            top=part.Planes.CreatePlane(nx.Point3d(0.,0.,ctx['bounds'][5]+c['stock_top']),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
            b.CutLevel.RangeType=cam.CutLevel.RangeTypes.Automatic
            b.CutLevel.SetTopGeometry(top)
        elif not walls:b.Geometry.AutoWallSelection=True
        else:b.Geometry.AutoWallSelection=False
        cp=b.CutParameters
        writes={}
        if ev.get('derived_from'):
            if rough or f['process_type']!='503':raise ValueError('仅从已验证的底侧工序派生精修')
            if walls and item['kind']=='capsule_slot':
                if len(tags)!=4 or len(d['seed_face_tags'])!=1 or float(f['bottom_offset'])!=0.:
                    raise ValueError('盲腰槽需核对侧壁和底部深度')
                ev['blind_slot']=dict(walls=list(tags),floor=d['seed_face_tags'][0])
                f=dict(f,side_stock='0',floor_stock='0')
            elif walls and item['kind']=='through_capsule_slot' and ev.get('open_slot'):
                if not ev['open_slot']['passed'] or float(f['bottom_offset'])!=0.:
                    raise ValueError('贯通腰槽精加工出口深度无效')
                f=dict(f,side_stock='0',floor_stock='0')
            elif walls:
                if item['kind']!='through_capsule_slot' or not ev.get('blocked_slot'):
                    raise ValueError('无通槽出口受阻证据')
                f=dict(f,side_stock='0',floor_stock='0',bottom_offset='0.20')
            else:
                f=dict(f,side_stock='0',floor_stock='0')
        for k,obj,attr in [('side_stock',cp,'WallStock'),('floor_stock',cp,'FloorStock'),
                          ('top_offset',b,'TopOffset'),('bottom_offset',b,'ZDepthOffset'),('depth_per_cut',b,'DepthPerCut')]:
            value=float(f[k])
            if value==(-2. if k=='depth_per_cut' else -200.):continue
            if rough and k in ('top_offset','bottom_offset'):continue
            if rough and k=='side_stock':
                cc._core._length_value(cp,'PartStock',value,cam)
                writes['part_stock']=value
            if k=='floor_stock':cp.FloorSameAsPartStock=False
            cc._core._length_value(obj,attr,value,cam)
            writes[k]=value
        for k,attr in [('spindle_rpm','SpindleRpmBuilder'),('cut_feed','FeedCutBuilder')]:
            value=float(f[k])
            if value==-1.:continue
            if not value>0:raise ValueError('unverified tool process')
            if k=='spindle_rpm':b.FeedsBuilder.SpindleRpmToggle=1
            else:b.FeedsBuilder.FeedCutBuilder.Unit=cam.FeedRateUnit.PerMinute
            cc._core._value(b.FeedsBuilder,attr,value);writes[k]=value
        if float(f['stepover'])!=-1.:raise ValueError('unverified step')
        ev['writes']=writes
        if (ctx.get('closed_side') and not rough and not walls and item['kind']=='rounded_rectangular_pocket'
                and cp.WallStock.Value<=.1):
            # Exact positioning prevents NX from subdividing the same corner
            # differently after the UI part is saved and loaded in batch.
            b.UseExactPositioning=True
            ev['finish_tolerance_mm']=pin_finish_tolerance(cp)
        plane=part.Planes.CreatePlane(nx.Point3d(0.,0.,ctx['bounds'][5]+c['stock_top']+c['clearance']),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
        nc=b.NonCuttingBuilder;nc.ClearanceBuilder.ClearanceType=cam.NcmClearanceBuilder.ClearanceTypes.Plane
        nc.ClearanceBuilder.PlaneXform=plane
        if (ctx.get('region_schedule') and (not ctx.get('side_openings') or ctx.get('closed_side'))
                and not rough and not walls and
                item['kind']=='rounded_rectangular_pocket' and b.CutParameters.WallStock.Value<=.1):
            # Equal straight walls can exchange their automatic lead after a reload.
            # Pin the entry to the midpoint of the long straight side in part coordinates.
            x,y,z,X,Y,_=ctx['info'][tags[0]]['bounds']
            start=[(x+X)/2,y,z] if X-x>=Y-y else [x,(y+Y)/2,z]
            pt=part.Points.CreatePoint(nx.Point3d(*start))
            pt.Blank()
            nc.SetRegionStartPoints([pt])
            ev['start_point']=start
        nc.InitialType=cam.NcmPlanarBuilder.InitialTypes.Clearance
        nc.FinalType=cam.NcmPlanarBuilder.FinalTypes.Clearance
        if rough:
            nc.TransferBetweenRegionsBuilder.Type=cam.NcmTransfer.TransferTypes.Clearance
            nc.CollisionCheck=True
            nc.TransferWithinLevelsType=cam.NcmPlanarBuilder.TransferWithinLevelsTypes.Clearance
        cc._core._geometry_binding(b,'CheckGeometry',ctx['fixtures'])
        cc._core._commit(b)
    with cc._core._builder(oc.CreateBuilder(op))as b:
        milling.check_registers(b,t,nx)
        verify_finish_tolerance(b,ev)
        readback=ev['actual']=snapshot(b,cc)
        if not (readback['spindle_rpm']>0 and readback['cut_feed']>0):raise ValueError('no feed/speed')
        if rough:
            for k in ('depth_per_cut','spindle_rpm','cut_feed','stepover','level_step','pattern','step_type','level_type'):
                if ev['prior'][k]!=readback[k]:raise ValueError('preserved parameter changed '+k)
        if set(readback['walls'if walls else 'area'])!=set(tags) or set(readback['part'])!={ctx['body'].Tag}:raise ValueError('region readback')
        if any(not abs(readback[k]-v)<1.e-5 for k,v in writes.items()):raise ValueError('written value mismatch')
    if op.GetParent(cam.CAMSetup.View.MachineTool).Tag!=t.Tag:raise ValueError('tool mismatch')
    return op


# Batch simulation scope only. Expand by an explicit source hash after NX qualification.
V9=frozenset(('b19165493e70655fbc41ce6a45a85a7ffd6d9cae22f0e1e9b8aa3d026ba9c33c',
              '632bfdbd2002cfd39c647e3eabb839ed1ba09b0619340532ff3fa98dfcbb0b45',
              '84d1ff0fc91cfc02aa23e634501edfe87ad5b91c6f232a7fe18d45efd3e4ff2a',
              '2c249308bae165221c5e9b6b7e50a5caf3c0941029f9d5f851c218f9520888a7'))

# Original steel and aluminium frame tables refer to FBSJ v6, without the v9 suffix.
# Never cross-bind a library that happens to have the same cutter names.
FBSJ6=p4.FBSJ6
FRAME6=frozenset((
    '0a05dbef724bb5aae73d10ce02cd1e2031a58143a85966206bfca20f735ed5a1',
    '82dd60aca40378fe877dd932272546262619326e07fdd7a5f86ef56ea92b8a01',
    '1e779804da638df572c518587114bd01c74dd2cfebf2778316473ab5ba4b8fa1',
    '711c27ff923447c03e8d05b550ca4a763386dbc60f824f0620a7cbe09794846b'))

def matched_frame(lookup,r):
    digest=r['source']['sha256']
    if r.get('transfer_required') and not all('equivalent' in a for a in r['stages']):return False
    if r.get('level')=='P3' or r.get('transfer_required'):
        return (digest in V9|FRAME6 and bool(r['stages']) and all(
            s.get('unique_tool') is True and s.get('nx_subtype') is True and s.get('csv_sha256')==digest
            and s.get('row_sha256') and s.get('native_sha256')
            and (digest in V9 or 'equivalent' in s or lookup['tool_library']['sha256']==FBSJ6)
            for s in r['stages']))
    if digest in V9:return True
    return (digest in FRAME6 and bool(r.get('stages')) and r.get('level')in ('P1','P2')
            and lookup.get('tool_library',{}).get('sha256')==FBSJ6
            and all(a.get('csv_sha256')==digest and a.get('unique_tool') and a.get('nx_subtype')
                    for a in r['stages']))

def narrow_slot(r):
    if r.get('kind')!='through_slot' or r.get('state')!='csv' or len(r.get('stages',[]))!=1:return False
    a=r['stages'][0]
    d=r['dimensions']
    return (r['source']['sha256']=='2c249308bae165221c5e9b6b7e50a5caf3c0941029f9d5f851c218f9520888a7'
            and a['line']==1208 and a['row_sha256']=='2a1317b76bc5ffd18c4a40a2e48df0e10b12a47a944bbedf830fa60d84a572f5'
            and len(set(r['face_tags']))==4 and set(r['face_tags'])==set(d['side_face_tags'])==set(d['seed_face_tags'])
            and d['width_mm']>10. and d['depth_mm']>0. and d.get('entry_face_tag') and bool(d.get('exit_face_tag')))

def selection(lookup):
    import WorkbenchCsvMilling as milling
    import WorkbenchCsvExterior as exterior
    import WorkbenchCsvChamfer as chamfer
    import WorkbenchCsvPocket as pocket
    import WorkbenchCsvBores as bores
    holes=bores.sequence(lookup)
    if holes:return holes
    if any(r['kind']=='through_slot' for r in lookup['items']):
        mixed=[r for r in lookup['items'] if bores.cycles.drills.ream.mixed_row(r)]
    else:mixed=[]
    closed=[r for r in lookup['items'] if pocket.eligible(lookup,r)]
    if closed and len(closed)+1==len(lookup['items']) and any(t['kind']=='exterior' and t.get('state')=='reference' for t in lookup['items']):return closed
    extra=[r for r in lookup['items'] if exterior.eligible(lookup,r) or chamfer.eligible(lookup,r)]
    extra+=[r for r in lookup['items'] if lookup.get('tool_library',{}).get('sha256')==milling.LIBRARY and milling.eligible(r)]
    return extra+mixed+[r for r in lookup['items'] if r.get('state')=='csv' and r['stages'] and
            matched_frame(lookup,r) and (r['kind'] in ('open_pocket','rounded_rectangular_pocket','capsule_slot','through_capsule_slot') or narrow_slot(r))
            and all((a.get('process_type'),a.get('nx_builder')) in (
                ('301','CavityMillingBuilder'),('503','VolumeBased25DMillingOperationBuilder')) for a in r['stages'])]

def pending(lookup):
    """Count every unqualified CSV sequence once, preserving source rows and reason."""
    ready={id(r) for r in selection(lookup)}
    records=[]
    for r in lookup['items']:
        if r.get('state')!='csv' or id(r) in ready or not r.get('stages'):continue
        reasons=[]
        for a in r['stages']:
            f=a.get('parameter_source',{})
            kind=a.get('process_type')
            prefix='第 %d 行 '%a['line']
            if not a.get('nx_builder'):reasons.append(prefix+'未验证原生类型')
            if kind=='12':
                drill=a.get('drill_candidate',{})
                if drill.get('below_segment_depth'):
                    reasons.append(prefix+'刃长 %g mm 小于孔深 %g mm'%(drill['flute_mm'],drill['segment_depth_mm']))
                if r.get('kind')=='cone_bottom_bore' and float(f.get('floor_stock') or 0.)<0.:
                    reasons.append(prefix+'锥底孔底余量为负，需核对实际钻尖深度')
            if kind in ('17','18') and abs(float(f.get('side_stock') or 0.))>0:
                reasons.append(prefix+'孔口倒角需核对模型、图纸和过切结果')
            if kind=='15':
                reasons.append(prefix+('丝锥规格、有效牙深和退刀空间未验证' if r.get('thread_data') else '缺少螺纹标注'))
        if not reasons:reasons.append('原表工序组合或加工区域尚未通过 NX 验证')
        records.append(dict(feature_id=r['feature_id'],kind=r['kind'],csv_sha256=r['source']['sha256'],
                            lines=[a['line'] for a in r['stages']],reasons=reasons))
    return records

def optimize_pockets(plan,rows):
    """Reorder disjoint wide pockets as whole chains, keeping entry and exit fixed.
    The distance is a centre-to-centre estimate; it never replaces native motion verification.
    """
    import itertools,WorkbenchCsvPocket as pocket
    if not 4<=len(rows)<=8:return rows
    if any(r.get('kind')!='rounded_rectangular_pocket' or
           not pocket.wide_line(r['source']['sha256'],r['source']['line']) for r in rows):return rows
    q=plan['process_lookup']
    if len(q['items'])!=len(rows)+1 or len({r['level'] for r in rows})!=1:return rows
    if not pocket.independent(plan):return rows
    if not all(any(r is a for a in q['items']) for r in rows) or len({r['feature_id'] for r in rows})!=len(rows):return rows
    faces={f['tag']:f for f in plan['analysis']['faces']}
    boxes=[faces[r['dimensions']['seed_face_tags'][0]]['bounds']for r in rows]
    for a,b in itertools.combinations(boxes,2):
        if not any(a[k+3]<b[k]-1.e-6 or b[k+3]<a[k]-1.e-6 for k in (0,1)):return rows
    xy=[((x+X)/2,(y+Y)/2)for x,y,z,X,Y,Z in boxes]
    cutters=[tuple(pocket.uid(a)for a in r['stages'])for r in rows]
    def score(idx):
        edges=list(zip(idx,idx[1:]))
        return (sum(cutters[i][-1]!=cutters[j][0] for i,j in edges),
                round(sum(math.dist(xy[i],xy[j])for i,j in edges),6),idx)
    n=len(rows)
    best=min(((0,)+middle+(n-1,)for middle in itertools.permutations(range(1,n-1))),key=score)
    return [rows[i]for i in best]

def ordered(plan):
    # NX tags vary across processes. Process the geometric regions in a stable
    # sequence, preserving every original row order within each region.
    rows=selection(plan['process_lookup'])
    info={v['tag']:v for v in plan['analysis']['faces']}
    def key(r):
        def face(tag):
            x=info[tag]
            return (x['uf_type'], *(round(v,6) for k in ('bounds','point','direction')for v in x[k]))
        return (r['kind']!='exterior',r['level'],sorted(face(t) for t in r['dimensions'].get('seed_face_tags',r['face_tags'])),
                sorted(face(t) for t in r['face_tags']),r['source']['sha256'],r['source']['line'])
    rows.sort(key=key)
    if any(key(a)==key(b) for a,b in zip(rows,rows[1:])):raise ValueError('重复框槽工艺与区域')
    import WorkbenchStrategy as strategy
    return strategy.optimize_chains(optimize_pockets(plan,rows),info)

def resolve(plan,nx):
    import WorkbenchCsvTools as ct,WorkbenchCsv as cv,WorkbenchMatch as match,xc_part_process_config as cfg
    lookup=plan['process_lookup']
    import WorkbenchCsvMilling as milling
    rows=ordered(plan)
    if not rows:return [],{}
    s=nx.Session.GetSession()
    from WorkbenchCurrent import allowed
    if not allowed(nx):raise ValueError("原表仅支持试算副本或当前工程生成")
    import WorkbenchCsvPocket as pocket
    import WorkbenchCsvBores as bores
    standalone=pocket.independent(plan)
    drilling=bores.independent(plan)
    if bores.sequence(lookup):
        bores.check_plate(plan,rows)
        bores.confirm(plan)
    if any(a['process_type']=='303' for r in rows for a in r['stages']):pocket.validate_volume(plan,rows)
    reg=json.loads((Path(cfg.__file__).parent/'reports/xc534_native_templates.json').read_bytes())
    ref=lookup['tool_library']
    library=ct.Library(ref)
    data,_=match.catalog(cfg,{})
    import WorkbenchStrategy as strategy
    mapping=strategy.CutterMap(cfg,ref)
    source={}
    checked={}
    db=cv.native_map()
    for r in rows:
        h=r['source']['sha256']
        import WorkbenchCsvExterior as exterior
        import WorkbenchCsvChamfer as chamfer
        edge=chamfer.eligible(lookup,r)
        outer=exterior.eligible(lookup,r)
        if edge:
            if len(rows)!=1 or len(lookup['items'])!=1 or chamfer.checked(plan,plan['workbench_binding']['resources'],r)['target']!=r['face_tags']:
                raise ValueError('原表倒角区域不能与未验证工序混合')
        if outer:
            specs=exterior.staged(plan,r)
            if set(r['face_tags'])!=set(specs[0]['shape_template']['rectangle']['outer_plane_tags']):
                raise ValueError('外形面与所选工件不符')
        mixed=not drilling and bores.cycles.drills.ream.mixed_row(r)
        if mixed:
            item,=[m for m in plan['template_matches'] if m['feature_id']==r['feature_id']]
            dk=bores.cycles.drills
            c=dk.candidate(plan,item,plan['workbench_binding']['resources']['hole'])
            if (not dk.ream.mixed(plan,item) or c['source']['line']!=435 or r['dimensions']!=item['descriptor']
                    or item['face_tags']!=r['face_tags'] or ref['sha256']!=dk.ream.LIBRARIES[h]):
                raise ValueError('混合件铰孔区域或刀库不符')
        role='hole' if mixed else 'shape' if edge or outer or h==milling.SURFACE else 'hole' if h in milling.HOLE_TABLES or (drilling and h in bores.PAIRS) else 'frame'
        cycle=mixed or drilling and (h in bores.cycles.PAIRS or bores.cycles.drills.group(r))
        reach=None if cycle else plan['analysis']['size'][2] if edge else plan['analysis']['size'][2]+plan['config']['stock_top'] if outer else r['dimensions']['depth_mm'] if role=='frame' else milling.valid_geometry(r,{q['tag']:q for q in plan['analysis']['faces']})
        if narrow_slot(r):
            info={q['tag']:q for q in plan['analysis']['faces']}
            walls=[info[x]for x in r['face_tags']]
            d=r['dimensions']
            top=info[d['entry_face_tag']];bottom=info[d['exit_face_tag']]
            if (top['normal'][2]<.99999 or bottom['normal'][2]>-.99999 or
                any(a['uf_type']!=22 or abs(a['normal'][2])>.00001 or abs(a['bounds'][5]-top['bounds'][5])>.00001 or
                     abs(a['bounds'][2]-bottom['bounds'][2])>.00001 for a in walls)):
                raise ValueError('贯通槽入口、出口或侧壁不连续')
        meta,table=data[role,h]
        transfer=role=='frame' and h in V9|FRAME6 and meta['library']!=Path(ref['path']).stem
        if (role=='frame' and r['level']=='P3' and
            match.compatible(meta,plan['workbench_binding']['resources'],lookup.get('context',{})) not in ('','刀库不同')):
            raise ValueError('材料或夹具条件不符')
        if transfer:
            for stage in r['stages']:
                if stage.get('equivalent')!=mapping.bind(meta,stage['tool'],r['dimensions']):
                    raise ValueError('跨库刀具身份或尺寸变化')
        elif any('equivalent'in s for s in r['stages']):raise ValueError('意外跨库映射')
        if h not in checked:
            main=(role=='frame' and standalone and (h,meta['library']) in (
                (pocket.MAIN_TABLE,'产品加工刀库'),(pocket.slot.TABLE,'MSaaa'))
                and pocket.confirm_main(plan))
            if drilling and role=='hole' and (h==bores.OVERRIDE or h in bores.pilot.TABLES) and meta['library']=='铝-自动钻孔刀库':
                main=bores.confirm(plan)
            if (not transfer and not main and meta['library'] and meta['library']!=Path(ref['path']).stem) or Path(r['source']['path']).resolve()!=Path(meta['path']).resolve():
                raise ValueError('声明刀库或表路径与选择不符')
            checked[h]=cv.validate_rows(meta,table,match.checked(meta))
        for a in r['stages']:
            key=a['template']
            file=str(Path(cfg.__file__).resolve().parent/reg[key]['source'])
            row=checked[h][a['line']]
            src=row['source']
            if (src['row_sha256']!=a['row_sha256'] or a['csv_sha256']!=h or
                row['fields']!=a['parameter_source'] or row['fields']['tool_name']!=a['tool'] or
                cv.native_key(row)!=(key,a['subtype']) or
                row['fields']['process_type']!=a['process_type'] or (src.get('block_line') or src['line'])!=(a['line'] if outer or edge else r['source']['line']) or
                db[key,a['subtype']]['builder']!=a['nx_builder'] or db[key,a['subtype']]['sha256']!=a['native_sha256'] or
                qc.sha(file)!=a['native_sha256']):raise ValueError('原表、原工序或来源不符 '+str(a['line']))
            cs=s.CAMSession
            if key not in cs.GetTemplateTypes():cs.AddTemplateType(file)
            if a['subtype'] not in cs.GetTemplateSubtypes(key,nx.CAM.CAMSession.ObjectSubtype.Operation):
                raise ValueError('NX 中未注册的源工序')
            t=bores.cycles.source(row,a,r,library,ref) if cycle else library.read(a.get('equivalent',{}).get('target_name',a['tool']))
            if transfer and t['selected_id']!=a['equivalent']['target']:raise ValueError('等效刀来源不符')
            family=t.get('sourcekind')==('ball' if role=='shape' and not outer else 'flat')
            if edge:
                bevel=a['process_type']=='603'
                family=(t.get('chamfer',{}).get('ok') if bevel else t.get('sourcekind')=='flat') and t['selected_id']==chamfer.uid(a)
                if a['process_type']=='605':
                    import WorkbenchCsvSlope as slope
                    import WorkbenchCsvIpw as ipw
                    ball=a['csv_sha256']==ipw.HASH and a['line'] in (33,34)
                    family=(t.get('sourcekind')=='ball' if ball else slope.tool(a,t)) and t['selected_id']==chamfer.uid(a)
                reach=1.5 if bevel else plan['analysis']['size'][2]+max(0.,-float(a['parameter_source']['bottom_offset']))
            if standalone:
                if t['selected_id']!=pocket.uid(a):raise ValueError('型腔用刀与所选刀库不符')
                if h==pocket.slot.TABLE:
                    reach+=float(a['parameter_source']['bottom_offset'])
                elif a['process_type']=='303':
                    refid=pocket.reference(r,a)
                    if not any(item['selected_id']==refid for item in source.values()):raise ValueError('清角参考刀缺失')
            if cycle:
                raw=bores.cycles.segment(plan,r)
                if bores.cycles.drills.bm.row(a) and a['process_type']in ('13','18'):
                    reach=raw['depth'] if a['process_type']=='13' else float(a['parameter_source']['bottom_offset'])+.3
                else:reach=(bores.cycles.target(raw,a) or {'depth':1.3})['depth']
                family=bool(t['selected_id']==bores.uid(a) and t['dimensions_mm']['FL']>=reach)
            if drilling and t['selected_id']!=bores.uid(a):raise ValueError('孔模板刀具指纹不符')
            if t['reasons'] or not family or t['dimensions_mm']['FL']<reach:
                raise ValueError('原刀具未通过检查')
            source[t['selected_id'] if cycle or transfer else a['tool']]=t
    return rows,source

def zone(it,info):
    """Return bounded walls and keep exterior face IDs available in the global IPW comparison."""
    if it['kind']!='open_pocket':return list(it['face_tags']),[]
    d=it['dimensions']
    floor,=d['seed_face_tags']
    plane=info[floor]
    lo=plane['bounds'][5]
    if plane['uf_type']!=22 or plane['normal'][2]<.99999:raise ValueError('not an XY floor')
    ext=[k for k in d['side_face_tags'] if info[k]['bounds'][2]<lo-.00001 and info[k]['bounds'][5]<=lo+.00001]
    for k in d['side_face_tags']:
        if k in ext:continue
        v=info[k]
        if v['uf_type']!=22 or abs(v['normal'][2])>.00001:continue
        b=v['bounds']
        if b[2]>=lo-.00001:continue
        for i in (0,1):
            j=0 if v['normal'][i]>.99999 else 3 if v['normal'][i]<-.99999 else None
            if j is not None and abs(b[i]-plane['bounds'][3-j+i])<.00001 and abs(b[i]-b[3+i])<.00001:
                ext.append(k)
                break
    if not set(ext)<=set(it['face_tags']):raise ValueError('invalid region')
    return [k for k in it['face_tags'] if k not in ext],sorted(ext)

def append(ctx,nx,rows,source,folder,result,ops,flush,*,offset=0,planned=None):
    if not rows:return
    s=nx.Session.GetSession()
    from WorkbenchCurrent import allowed
    if not allowed(nx,ctx["part"],folder):raise ValueError("生成范围发生变化")
    part=ctx['part']
    import WorkbenchCsvMilling as milling
    import WorkbenchCsvExterior as exterior
    if offset:
        report=result['csv_frame']
    else:
        report=result['csv_frame']=dict(steps=[],scope='Selected CSV native verification',production_release=False,
            verified_template_parameters=False,planned=planned or sum(len(r['stages']) for r in rows))
    for idx,r in enumerate(rows,offset):
        mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'CSV frame source chain')
        kept=[]
        entries=[]
        try:
            for j,a in enumerate(r['stages']):
                name='CV_%02d_%02d'%(idx+1,j+1)
                import WorkbenchCsvCycles as cycles,WorkbenchCsvBores as bores
                cycle=a['csv_sha256'] in cycles.PAIRS or cycles.drills.group(r)
                tool=source[bores.uid(a) if cycle else a.get('equivalent',{}).get('target',a['tool'])]
                # The group shares the cycle tool bindings, but its wall passes
                # must run the native CylinderMillingBuilder and milling checks.
                if cycle and cycles.drills.bm.row(a) and a['process_type']=='13':cycle=False
                ev=dict(name=name,tool=tool['selected_id'],source=a,feature=r['feature_id'],retained=False)
                origin=ctx['cfg'].get('mcs_origin')
                if origin and any(origin):ev['mcs_origin']=list(origin)
                entries.append(ev)
                report['steps'].append(ev)
                import WorkbenchCsvChamfer as chamfer
                edge=r['kind']=='exterior' and a['process_type']=='603'
                import WorkbenchCsvWalls as walls
                wall=r['kind']=='exterior' and a['process_type'] in ('106','108','105')
                import WorkbenchCsvSlope as slope
                surface=r['kind']=='exterior' and a['process_type']=='605'
                import WorkbenchCsvIpw as ipw
                cavity=r['kind']=='exterior' and a['csv_sha256']==ipw.HASH and a['process_type'] in ('601','605')
                import WorkbenchCsvPocket as pocket
                corner=a['process_type']=='303'
                op=(cycles.make if cycle else pocket.slot.make if a['csv_sha256']==pocket.slot.TABLE else pocket.make if corner else ipw.make if cavity else slope.make if surface else chamfer.make if edge else walls.make if wall else exterior.make if r['kind']=='exterior' else milling.make if milling.eligible(r) else configure)(ctx,nx,r,a,ev)
                if r['kind']=='exterior' and a['process_type']=='103' and ctx.get('arc_family'):
                    import WorkbenchPlanarCheck as planar
                    ctx['setup'].GenerateToolPath([op])
                    if not mat.valid_path(op):raise ValueError('外形刀路无效')
                    path=folder/(name+'.cls')
                    ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
                    ev.update(nx_type=type(op).__name__,length=op.GetToolpathCuttingLength(),clsf_sha256=qc.sha(path))
                    trial=dict(ev,stage=a)
                    with planar.prepared(ctx,nx,r,trial,op,folder,transient=True):
                        trial['gouge']=ev['gouge']=gx.checked_operation(ctx['setup'],op,nx,holder=True,legacy_user_stock=False)
                    if trial.get('planar_trial'):ev['planar_trial']=trial['planar_trial']
                elif cycle:cycles.generate(ctx,nx,op,ev,folder)
                elif edge:chamfer.generate(ctx,nx,op,ev)
                elif corner or (cavity and not surface) or (wall and a['process_type']=='105') or (surface and a['nx_builder']=='ZLevelMillingBuilder'):
                    ctx['setup'].GenerateToolPath([op])
                    if not mat.valid_path(op):raise ValueError('无有效曲面或清角运动')
                    ev.update(length=op.GetToolpathCuttingLength(),gouge=gx.check(ctx['setup'],op,nx,holder=True,user_stock=False,stock=0.))
                elif r['kind']=='exterior' and a['process_type']=='602':
                    exterior.zlevel(ctx,nx,op,ev)
                else:ev.update(p4.checked_path(ctx,nx,op))
                ev['raw_diagnostics']=ev['gouge']['diagnostics']['codes']
                if not p4.positive(ev) or ev['raw_diagnostics'] or ev['gouge']['diagnostics']['status']!='OBSERVED_NO_DIAGNOSTIC':
                    raise ValueError('native inspection')
                path=folder/(name+'.cls')
                if 'clsf_sha256' not in ev:
                    ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(path),nx.CAM.CAMSetup.OutputUnits.Metric)
                    ev['clsf_sha256']=qc.sha(path)
                elif qc.sha(path)!=ev['clsf_sha256']:raise ValueError('外形刀位文件变更')
                if a['process_type']=='13':
                    lib,=[q for q in ctx['tool_readback'] if q['source_id']==ev['tool']]
                    ev['levels_mm']=milling.validate_path(path.read_text('gb18030').splitlines(),ev,lib)
                ev['full']=qc.check_import(part,nx,op,ctx['body'],ctx['fixtures'],folder/'csv_full',segment=ev.get('segment') if cycle else None)
                if not ev['full']['passed'] or ev['full']['source_sha256']!=ev['clsf_sha256']:raise ValueError('real part check')
                if cycle:
                    meta,=[t for t in ctx['tool_readback']if t['source_id']==ev['tool']]
                    cycles.path(path.read_text('gb18030').splitlines(),meta,dict(ev,retained=True),ctx['bounds'])
                if r['kind']=='exterior':require_guard(ev)
                kept.append(op)
            for ev,op in zip(entries,kept):
                ev['retained']=True
                ops.append(op)
                result['operations'].append(op.Name)
        except Exception:
            s.UndoToMark(mark,None)
            report.setdefault('failures',{})[r['feature_id']]=traceback.format_exc()[-780:]
            for e in entries:e.update(retained=False,rolled_back=True)
        finally:s.DeleteUndoMark(mark,None)
        flush()

def require_guard(ev):
    # PlanarMillingBuilder has a boundary rather than a CheckGeometry body.
    # Demand a full independent replay with the same cutter and backing plate.
    proof=ev['full']
    if not (proof.get('allowances')==dict(PartStock=0.,FloorStock=0.,WallStock=0.,CheckStock=0.) and
            proof['source_sha256']==ev['clsf_sha256'] and proof['matched'] and proof['passed'] and
            len(proof['guard_tags'])==len(proof['part_tags'])==1 and
            proof['guard_tags']!=proof['part_tags'] and proof['gouge']['holder_collisions']==proof['gouge']['gouges']==0):
        raise ValueError('2D 层切必须独立验证零件、夹具和刀柄')

def work_body(nx,op,part,plan):
    import xc_setup_binding as sb
    # NX may also create an invisible six-face Part Box, with the same
    # bounds as the target plate. Resolve only through the actual CAM group.
    import complex_cam as cc
    group=op.GetParent(nx.CAM.CAMSetup.View.Geometry)
    with cc._core._builder(part.CAMSetup.CAMGroupCollection.CreateMillGeomBuilder(group)) as b:
        tag,=cc._core._tags(b.PartGeometry)
    body,=[v for v in part.Bodies if v.IsSolidBody and v.Tag==tag]
    bounds=plan['config']['setup_binding']['body']['bounds']
    uf=nx.UF.UFSession.GetUFSession()
    if (len(body.GetFaces())!=len(plan['analysis']['faces']) or
            not math.dist(sb.exact_bounds(body,uf),bounds)<.00001 or
            any(f.FeatureType=='Tooling Box' for f in body.GetFeatures())):
        raise ValueError('外形工件实体与原计划不符')
    return body

def verify_reopen(op,tool,nx,plan,ev):
    import xc_setup_binding as sb
    import complex_cam as cc
    a=ev['source']
    if 'equivalent' in a and a['equivalent']['target']!=ev['tool']:return False
    import WorkbenchCsvPocket as pocket
    if a['csv_sha256']==pocket.MAIN_TABLE:
        if not (pocket.confirm_main(plan) and pocket.independent(plan) and pocket.uid(a)==ev['tool']):return False
    if not all(op.GetStringUserAttribute('XC_CSV_'+k,-1)==v for k,v in [
        ('TABLE',a['csv_sha256']),('LINE',str(a['line'])),('HASH',a['row_sha256']),
        ('TEMPLATE',a['native_sha256']),('FEATURE',ev['feature']),('TOOL',ev['tool'])]):return False
    if tool.GetStringUserAttribute('XC_TOOL_SOURCE_ID',-1)!=ev['tool']:return False
    uf=nx.UF.UFSession.GetUFSession()
    part=nx.Session.GetSession().Parts.Work
    ref=plan['analysis']['faces']
    bounds=plan['config']['setup_binding']['body']['bounds']
    if ev['feature']=='EXTERIOR':body=work_body(nx,op,part,plan)
    else:body,=[b for b in part.Bodies if b.IsSolidBody and len(b.GetFaces())==len(ref) and math.dist(sb.exact_bounds(b,uf),bounds)<.00001]
    import WorkbenchCsvPilot as pilot,WorkbenchCsvDrills as drills
    if not drills.blind.row(a) and (a['csv_sha256'] in pilot.TABLES or (a['csv_sha256'] in pilot.REAR and drills.row(a))):
        pilot.check(part,nx,op.GetParent(nx.CAM.CAMSetup.View.Geometry),body,plan)
    fixture,=[b for b in part.Bodies if b.IsSolidBody and b.Name=='XC_VIRTUAL_TEST_PLATE']
    import WorkbenchCsvCycles as cycles
    if a['csv_sha256'] in cycles.PAIRS or cycles.drills.row(a):return cycles.verify(op,tool,nx,plan,ev,body,fixture)
    geometry=[]
    for f in body.GetFaces():
        q=list(uf.Modeling.AskFaceData(f.Tag))
        if q[0] in (16,22):q[3]=sb.exact_bounds(f,uf,face=True)
        geometry.append((f.Tag,q))
    def mapped(tag):
        v,=[f for f in ref if f['tag']==tag]
        t,=[k for k,q in geometry if q[0]==v['uf_type'] and math.dist(q[3],v['bounds'])<.000001 and
            math.dist(q[1],v['point'])<.000001 and math.dist(q[2],v['direction'])<.000001]
        return t
    with cc._core._builder(part.CAMSetup.CAMOperationCollection.CreateBuilder(op))as b:
        if type(b).__name__!=a['nx_builder']:return False
        import WorkbenchCsvMilling as milling
        milling.check_registers(b,tool,nx)
        import WorkbenchCsvIpw as ipw
        if a['process_type']=='303':
            import WorkbenchCsvPocket as pocket
            if a['csv_sha256']==pocket.slot.TABLE:return pocket.slot.verify(b,op,nx,plan,ev,body,fixture,mapped)
            return pocket.verify(b,op,nx,plan,ev,body,fixture,mapped)
        if ev['feature']=='EXTERIOR' and a['csv_sha256']==ipw.HASH and a['process_type'] in ('601','605'):
            require_guard(ev)
            return ipw.verify(b,op,nx,plan,ev,fixture,body,mapped)
        if ev['feature']=='EXTERIOR' and a['process_type']=='605':
            import WorkbenchCsvSlope as slope
            require_guard(ev)
            return slope.verify(b,op,nx,plan,ev,fixture,body,mapped)
        if a['process_type'] in ('13','29','605'):
            import WorkbenchCsvBores as bores
            if bores.sequence(plan['process_lookup']):
                require_guard(ev)
                if not (bores.independent(plan) and bores.confirm(plan) and ev['tool']==bores.uid(a)):return False
                if 'inherited' in ev:bores.verify_depth(plan,ev)
            actual,faces=milling.readback(b,nx,ev)
            if a['process_type']=='13':
                return set(faces)=={mapped(t) for t in ev['hole']['tags']}
            return (set(faces)=={mapped(t) for t in ev['geom_tags']} and
                set(cc._core._tags(b.CheckGeometry))=={fixture.Tag} and set(cc._core._tags(b.PartGeometry))=={body.Tag})
        if ev['feature']=='EXTERIOR' and a['process_type']=='603':
            import WorkbenchCsvChamfer as chamfer
            require_guard(ev)
            if len({mapped(t)for t in ev['geom_tags']})!=len(ev['geom_tags']):return False
            return chamfer.verify(b,tool,nx,plan,ev,fixture,body)
        if ev['feature']=='EXTERIOR' and a['process_type'] in ('106','108','105'):
            import WorkbenchCsvWalls as walls
            require_guard(ev)
            return walls.verify(b,op,tool,nx,plan,ev,fixture,body,mapped)
        if ev['feature']=='EXTERIOR' and a['process_type']=='103' and b.CheckGeometry is None:
            require_guard(ev)
        elif set(cc._core._tags(b.CheckGeometry))!={fixture.Tag}:return False
        if ev['feature']=='EXTERIOR':
            import WorkbenchCsvExterior as exterior
            return exterior.verify(plan,ev,op,nx)
        now=snapshot(b,cc)
        if set(now['part'])!={body.Tag}:return False
        for k,v in ev['actual'].items():
            if k=='part':continue
            if k in ('area','walls'):
                if {mapped(t)for t in v}!=set(now[k]):return False
            elif isinstance(v,float):
                if not abs(now[k]-v)<.00001:return False
            elif v!=now[k]:return False
    return True

def isolated(ctx,nx,folder,result,ops):
    # One inconsistent IPW probe is not a sufficient basis for a second cut.
    # The first mesh and all its raw indices remain part of the final review.
    first=result['original']['residual']
    rows=[q for q in result['stock_targets'] if
        ('exterior_tags' in q and p4.counts(q,first)['stock']==1) or
        ('surface'in (ctx.get('exterior_specs') or [{}])[0] and q['feature_id'] in ('S_28','S_32') and p4.counts(q,first)['stock'])]
    if not rows:return
    p4.verify(ctx,ops,nx,folder,'uniform_before',result)
    proof=result['uniform_before']
    secondary=proof.get('residual')
    if not secondary or proof.get('clsf_sha256')!=result['original'].get('clsf_sha256') or proof.get('motion',{}).get('unresolved',['no motion']):
        raise ValueError('无法复核孤立测点或重验刀位不一致')
    if (secondary['missing'] or secondary['face_count']!=first['face_count'] or
        {k:v['count']for k,v in secondary['faces'].items()}!={k:v['count']for k,v in first['faces'].items()}):
        raise ValueError('孤立测点重验有疑似缺料或测点改变')
    for q in rows:
        q['isolated_witness']='reproduced' if p4.counts(q,secondary)['stock'] else 'not_reproduced'

def follow_up(result):
    final=result[result['final_verification']]
    proof=result['uniform_after']
    before=result['uniform_before']['residual']
    after=proof.get('residual')
    if not (after and proof.get('clsf_sha256')==final.get('clsf_sha256') and not proof.get('motion',{}).get('unresolved',['missing'])):
        raise ValueError('补加工重验未完成或刀位有变化')
    for row in result['stock_targets']:
        if 'isolated_witness' in row:
            row['isolated_recheck']=dict(primary=p4.counts(row,final['residual']),uniform=p4.counts(row,after))
    if after['faces'].keys()!=before['faces'].keys() or any(v['count']!=before['faces'][k]['count'] for k,v in after['faces'].items()):
        raise ValueError('补加工前后测点不一致')
    if after['missing'] or after['stock']>before['stock']:
        raise ValueError('补加工加密重验有疑似缺料或残料增加')

def order_features(rows,plan):
    # Keep the planner's sequence of setups and feature families and each
    # ordered list of template operations. Only break ties between independent
    # instances within the same contiguous family using the geometry.
    from itertools import groupby
    info={q['tag']:q for q in plan['analysis']['faces']}
    def group(q):return (q['feature_id'].split('_')[0],q.get('setup'),tuple(q.get('axis',[])))
    def face(k):
        x=info[k]
        return (x['uf_type'],*(round(d,6)for k in ('bounds','point','direction')for d in x[k]))
    def key(r):
        return (r['kind'],sorted(face(k) for k in r['face_tags']),r.get('rule',''))
    ordered=[]
    for _,family in groupby(rows,key=group):
        ordered.extend(sorted(family,key=key))
    return ordered
