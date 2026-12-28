"""Orthogonal flanged plates. Derive a local stock-removal schedule from NX face ownership.
No coordinate change, stock reduction or externally supplied solids.
"""
import math
import json

X=(1.,0.,0.)
NX=(-1.,0.,0.)
Y=(0.,1.,0.)
NY=(0.,-1.,0.)
Z=(0.,0.,1.)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def near(a,b):
    return abs(a-b)<.0001


def profile(plan):
    """Prove a top flange, thinner web, four clipped corners and two round feet.
    Match by analytic surfaces and extents. No part file names or saved tags.
    """
    q=plan.get('process_lookup') or {}
    import WorkbenchMachine as machine
    ctx=q.get('context',{})
    if 'machine' in ctx and not all(machine.permitted(ctx,u) for u in (Y,X,NX)):return
    items=[v for v in q.get('items',[]) if v.get('level')!='REF']
    if (not items or any(v.get('level')!='P4' or v.get('thread_data') or
        v.get('kind') not in ('through_bore','cone_bottom_bore','radial_through_bore') for v in items)):
        return
    a=plan['analysis']
    if a.get('units')!='mm' or plan['config'].get('face_policy'):return
    if plan['config'].get('automatic_hole_method')!='mixed' or plan['config'].get('automatic_rough_family')!='mixed':return
    fs={v['tag']:v for v in a['faces']}
    cylinder={k for v in items for k in v['face_tags']}
    side=[v for v in items if v['kind']=='radial_through_bore']
    if not side or any(v['dimensions'].get('access_axis')!=list(Y) for v in side):
        return
    from WorkbenchCatalogCutters import V9
    if q.get('tool_library',{}).get('sha256')!=V9:return
    b=a['bounds']
    left,back,bottom,right,front,top=b
    groups={}
    for k,f in fs.items():
        if k in cylinder:continue
        if f['uf_type']==22:
            axis=tuple(round(z,6) for z in f['normal'])
        elif f['uf_type']==16 and near(abs(f['direction'][1]),1.):
            axis='round'
        else:return
        groups.setdefault(axis,[]).append(f)
    if (any(len(groups.get(u,()))!=n for u,n in [(X,2),(NX,2),(Z,1),((0,0,-1),2),(Y,2),(NY,1),('round',2)])
            or len(fs)-len(cylinder)!=16):
        return
    def planes(axis,i):
        return sorted(f['point'][i] for f in groups[axis])
    xl,wl=planes(NX,0);wr,xr=planes(X,0)
    z0,ledge=planes((0,0,-1),2);web,y1=planes(Y,1)
    if (not all(near(v,w) for v,w in zip([xl,xr,z0,y1,planes(Z,2)[0],planes(NY,1)[0]],[left,right,bottom,front,top,back]))
            or min(wl-left,right-wr,web-back,front-web,top-ledge)<2):return
    radii=sorted(groups['round'],key=lambda f:f['point'][0])
    rad=radii[0]['radius']
    if not near(rad,radii[1]['radius']) or not 0<2*rad<min(wr-wl,ledge-bottom):return
    corners=[f for n,ls in groups.items() if n!='round' and max(abs(v)for v in n)<.99999 for f in ls]
    if len(corners)!=4:return
    bevel=corners[0]['bounds'][3]-corners[0]['bounds'][0]
    if not 0<2*bevel<min(front-back,wl-left,right-wr):return
    def test(axis,box):
        return sum(all(near(v,w) for v,w in zip(f['bounds'],box)) for f in groups.get(axis,()))==1
    boxes=[
       (X,[right,back+bevel,ledge,right,front-bevel,top]),
       (NX,[left,back+bevel,ledge,left,front-bevel,top]),
       (X,[wr,back,bottom+rad,wr,web,ledge]),(NX,[wl,back,bottom+rad,wl,web,ledge]),
       (Z,[left,back,top,right,front,top]),((0,0,-1),[left,back,ledge,right,front,ledge]),
       ((0,0,-1),[wl+rad,back,bottom,wr-rad,web,bottom]),
       (Y,[wl,web,bottom,wr,web,ledge]),(Y,[left+bevel,front,ledge,right-bevel,front,top]),
       (NY,[left+bevel,back,bottom,right-bevel,back,top]),
       ('round',[wl,back,bottom,wl+rad,web,bottom+rad]),('round',[wr-rad,back,bottom,wr,web,bottom+rad])]
    for x,dx in [(left,-1),(right,1)]:
        for y,dy in [(back,-1),(front,1)]:
            boxes.append(((dx*.707107,dy*.707107,0.),[min(x,x-dx*bevel),min(y,y-dy*bevel),ledge,
                max(x,x-dx*bevel),max(y,y-dy*bevel),top]))
    if not all(test(*pair) for pair in boxes):return
    # A trim, truncation or overlapping cut must not pass on face bounds alone.
    volume=((right-left)*(front-back)-2*bevel**2)*(top-ledge)
    volume+=((wr-wl)*(ledge-bottom)-2*(1-math.pi/4)*rad**2)*(web-back)
    circles=[]
    for item in items:
        dims=item['dimensions']
        tags=dims['seed_face_tags']
        if len(tags)!=1 or tags[0] not in fs:return
        f=fs[tags[0]]
        d=dims['diameter_mm'];h=dims['depth_mm']
        if f['uf_type']!=16 or not near(f['radius'],d/2) or min(h,d)<=0:return
        x,y,z,xh,yh,zh=f['bounds']
        if item['kind']=='radial_through_bore':
            if (not near(y,back) or not near(yh,web) or not near(h,web-back)
                or min(x-wl,wr-xh,z-bottom,ledge-zh)<=0):return
            group=Y;uv=((x+xh)/2,(z+zh)/2)
        else:
            if not near(zh,top) or not near(zh-z,h) or min(y-back,front-yh,x-left,right-xh)<=0:return
            group=Z;uv=((x+xh)/2,(y+yh)/2)
            if item['kind']=='cone_bottom_bore':
                cones=dims['cone_face_tags']
                if len(cones)!=1:return
                cone=fs[cones[0]]
                lo=cone['bounds'][2]
                if cone['uf_type']!=17 or not near(cone['bounds'][5],z) or not ledge<lo<z:return
                # UF bounding boxes include padding at the cone singularity.
                if not 0<cone['radius2']<math.pi/2:return
                height=d/2/math.tan(cone['radius2'])
                if abs(z-lo-height)>.005:return
                volume-=math.pi*(d/2)**2*height/3
            elif not near(z,ledge) or not (xh<wl or x>wr):return
        if any(axis==group and math.dist(pos,uv)<=(diam+d)/2 for axis,pos,diam in circles):return
        circles.append((group,uv,d))
        volume-=math.pi*(d/2)**2*h
    if not math.isclose(volume,a['native_volume_mm3'],rel_tol=1e-7,abs_tol=.0001):return
    stock=plan['config']['setup_binding']['blank']
    if stock['kind']!='auto_block':return
    blank=stock['bounds']
    if any(v<-.0001 or v>3 for v in [*(u-v for u,v in zip(b[:3],blank[:3])),*(u-v for u,v in zip(blank[3:],b[3:]))]):
        return
    if not near(blank[2],bottom):return
    shoulder=[f['tag'] for f in groups[(0,0,-1)] if near(f['point'][2],ledge)]
    return dict(bounds=b,blank=blank,ledge=ledge,shoulder=shoulder,web=web,wl=wl,wr=wr,radius=rad,bevel=bevel,
                faces=[k for k in fs if k not in cylinder],web_faces=[f['tag'] for f in groups[Y] if near(f['point'][1],web)],
                feet=[f['tag'] for f in radii])


def select_mill(ref,reach,max_dia,finish):
    import WorkbenchP4 as p4
    available=[]
    for tool in p4.mills(ref):
        d=tool['dimensions_mm']
        if (tool['sourcekind']=='flat' and near(d['R'],0.) and 3<=d['D']<=max_dia and
            all(math.isfinite(d[k]) for k in ('D','R','FL','L')) and reach<=d['FL']<=d['L']):
            available.append(tool)
    require(available,'所选刀库没有可达区域底面的平底刀')
    def score(t):
        if isinstance(ref,dict) and ref.get('sha256')==p4.FBSJ6:
            return (t['name'].startswith('E' if finish else 'D'),t['dimensions_mm']['D'])
        return ('精' in t['name'] if finish else '粗' in t['name'],t['dimensions_mm']['D'])
    ranked=sorted(available,key=score,reverse=True)
    require(len(ranked)==1 or score(ranked[0])!=score(ranked[1]),'候选刀具同规格多条，需核实实际装刀')
    return ranked[0]


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def cutters(r,g):
    ref=r['process_lookup']['tool_library']
    left,back,bottom,right,front,top=g['bounds']
    x0,y0,z0,x1,y1,z1=g['blank']
    depth=max(y1-y0,g['wl']-x0,x1-g['wr'],z1-g['ledge'])+.5
    rough=select_mill(ref,depth,min(16.,front-back,2*(g['ledge']-bottom)/9),False)
    finish=select_mill(ref,depth,rough['dimensions_mm']['D'],True)
    return rough,finish


def preview(plan,g):
    rough,finish=cutters(plan,g)
    holes=[i for i in plan['process_lookup']['items'] if i['level']!='REF']
    large=[v for v in holes if v['kind']=='radial_through_bore' and
           v['dimensions']['diameter_mm']>2*rough['dimensions_mm']['D']]
    return [('原生参数化装夹','+Z → +Y · 按双档余量追加 −X / +X 独立方向支承'),
            ('区域开粗 · '+rough['name'],'翼板外形与倒角 → 腹板'),
            ('同刀集中加工','按方向定心、钻孔 · %d 处 · 先定心后钻削'%(len(holes)-len(large))),
            ('大孔 · '+finish['name'],'螺旋下刀与分层铣通 · %d 处'%len(large)),
            ('按余量补加工 · '+finish['name'],'台肩侧向清根 · 再次复核所有面与出口'),
            ('来源','P4 · NX 型腔铣、特征钻孔及铣孔 · 模拟装夹，未放行')]


_PRIMARY=((Z,'TOP'),(Y,'WEB'))
_REST=((NX,'REST_LEFT'),(X,'REST_RIGHT'))


def _targets(rows,rough):
    """Finalize private P4 rows once, before either preview or NX execution."""
    import WorkbenchCatalogCutters as cat,WorkbenchStations as stations
    drills=[]
    large=[]
    for row in rows:
        seg,=row['segments']
        support=Y if row['kind']=='radial_through_bore' else Z
        require(stations.direction(seg['axis'])==support and stations.direction(seg.get('backing',support))==support,
                '支架孔轴或支承方向与预定装夹不符')
        if row['kind']=='radial_through_bore' and seg['diameter']>2*rough['dimensions_mm']['D']:
            large.append(row)
            continue
        require([j['stage']['subtype'] for j in row['native']]==['SPOT_DRILLING','DRILLING'],
                '孔工艺序列与固定轴方案不符')
        for job in row['native']:
            target,=job['targets']
            drill=target['segment']
            require(stations.direction(drill['axis'])==support and stations.direction(drill.get('backing',support))==support,
                    '支架钻孔方向与当前装夹不符')
            if row['kind']=='radial_through_bore':
                if job['stage']['subtype']=='SPOT_DRILLING':
                    target['tool']=cat.spec('9007230040000')
                    target['segment']['depth']=min(1.,seg['diameter']*.35)
                target['feature_drill']=True
            tool=target['tool']
            require(target['feature_drill'] and not tool['selected_id'].startswith('virtual:'),'孔刀缺少实际来源')
            if 'through' in row['kind'] and job['index']==2:
                target['segment']['depth']+=.15
            require(tool['dimensions_mm']['FL']>target['segment']['depth']+.22,'钻头刃长不足')
            drills.append((row,job,tool,target['segment']))
    return drills,large


def _groups(drills,large):
    ordered=sorted(drills,key=lambda e:(e[1]['index'],e[2]['selected_id'],e[3]['center']))
    for axis,area in _PRIMARY:
        bores=[('SRC_BORE_R%d'%i,row) for i,row in enumerate(large,1)] if axis==Y else []
        yield axis,area,bores,[v for v in ordered if tuple(v[3]['axis'])==axis]


def detailed_preview(plan,g,names,*,part=None,preflight=None):
    """Use the same P4 recipes, tools and program order without registering templates in NX."""
    from copy import deepcopy
    import WorkbenchP4 as p4,WorkbenchOriginal as original,WorkbenchMachine as machine
    import WorkbenchLabels as labels
    from WorkbenchFixedReport import REGIONS,setup_label
    trial=deepcopy(plan)
    lookup=trial['process_lookup']
    rows=p4.build(trial)
    expected=[i['feature_id'] for i in lookup['items'] if i['level']!='REF']
    require(expected and [v['feature_id'] for v in rows]==expected and len(set(expected))==len(expected),
            '支架孔工序与特征清单不符')
    context=lookup.get('context',{})
    if 'machine' in context:
        machine.validate(context,[v['axis'] for v in rows])
        machine.validate(context,[Y,X,NX])
    original.prepare(trial,rows)
    rough,finish=cutters(trial,g)
    drills,large=_targets(rows,rough)
    if preflight is not None:
        import WorkbenchBracketPreflight as bp
        preflight.update(bp.project(part,trial,rough,finish,drills,large))
    groups=[]
    entries=[]
    def add(key,tool,detail,**attrs):
        entries.append(dict(name=key,**attrs))
        group.append((key,' · '.join((key,tool['name'],detail))))
    def hole(row,seg):
        return 'P4 · %s · Ø%g · 深 %g mm'%(row['feature_id'],seg['diameter'],seg['depth'])
    for axis,area,bores,jobs in _groups(drills,large):
        group=[]
        groups.append((axis,setup_label(axis)+(' · 首装' if axis==Z else ' · 另装，重新找正'),group))
        add('SRC_'+area,rough,REGIONS[area]+' · '+labels.mill_preview('rough'),region=REGIONS[area])
        for key,row in bores:
            direct=labels.hole_origin(dict(template='hole_making',subtype='HOLE_MILLING'),preview=True)
            add(key,finish,hole(row,row['segments'][0])+' · '+direct,region='螺旋铣孔')
        for row,job,tool,seg in jobs:
            detail=hole(row,seg)
            source=labels.drill_preview(job['stage'])
            add(job['name'],tool,detail+(' · '+source if source else ''),stage=job['stage'])
    for axis,area in _REST:
        group=[]
        note=setup_label(axis)+' · 按双档余量决定是否追加，最终编号按实际装夹顺序'
        if axis==X:note+=' · 未追加左侧时为 '+names.station(3,X)
        groups.append((axis,note,group))
        add('SRC_'+area,finish,'按余量决定 · '+REGIONS[area]+' · '+labels.mill_preview('rough'),region=REGIONS[area])
    titles=names.legacy_operations(entries)
    display=[]
    for i,(axis,note,group) in enumerate(groups,1):
        display.append((names.station(i,axis),note))
        display.extend((titles[key],detail) for key,detail in group)
    return titles,display


def run(part,nx,r,folder,rows,result,g):
    import WorkbenchP4 as p4,WorkbenchStations as stations
    import WorkbenchP4Recheck as qc,WorkbenchRecut as rest
    rough,finish=cutters(r,g)
    result['profile']=g
    result['fixture']=dict(model='virtual_test_plate',gap_mm=6.)
    drills,large=_targets(rows,rough)
    import WorkbenchBracketPreflight as bp, WorkbenchRegionPlan as schedule
    pre=bp.project(part,r,rough,finish,drills,large)
    schedule.seal(pre,folder,result)
    drill_tools=[dict(kind='tool',tools=[u[2]]) for u in drills]
    ctx=p4.context(part,nx,r,[dict(kind='tool',tools=[rough,finish])]+drill_tools,'SRC')
    require(not ctx.get('unavailable'),'来源刀具创建失败 · '+str(ctx.get('unavailable','')))
    ctx.update(fixtures=[p4.virtual_base(part,nx,ctx['bounds'])],planar_probe=True)
    result['tools']=ctx['tool_readback']
    result['auxiliary']=[]
    ops=[]
    def flush():
        (folder/'stages.json').write_text(json.dumps(result,ensure_ascii=False),'utf8')
    import WorkbenchNativeDrill as native, WorkbenchOriginal as original
    import WorkbenchRegions as regions, WorkbenchPassages
    # Bind through cylinders before loading operation templates. Reusing
    # NX CAM features avoids a second scan following deleted preview tags.
    import WorkbenchMultiside as multi
    cylinder_rows=multi.through_segments(drills+[(row,None,None,row['segments'][0]) for row in large])
    bound=regions.indexed_features(part,ctx['body'].Tag,cylinder_rows,nx)
    require(set(bound)=={row['segments'][0]['face_tag'] for row in cylinder_rows},
            '支架通孔缺少唯一加工特征')
    ctx.update(region_schedule=True,bound_bores=bound)
    axes=[axis for axis,_ in _PRIMARY]
    result['regions']=dict(axes=axes,slots=[])
    schedule.bind_guard(ctx,nx,r,result,folder,pre)
    guards={Z:ctx['fixtures'][0]}
    for axis,area,bores,jobs in _groups(drills,large):
        if axis not in guards:
            guards[axis]=qc.direction_guard(part,nx,ctx['body'],axis)
        guard=guards[axis]
        local=original.orient(ctx,nx,dict(axis=axis,local_origin=ctx['cfg']['mcs_origin']),dict(name='SIDE_'+str(len(ops))))
        local=dict(local,fixtures=[guard],program=stations.select(ctx,nx,axis),oriented_guard=True)
        def keep(op,tool,ev):
            ev.update(tool=tool['selected_id'],guard_tag=int(guard.Tag),axis=axis)
            flush()
            ev.update(p4.checked_path(ctx,nx,op),retained=True)
            ops.append(op)
            result['operations'].append(op.Name)
            flush()
        def mill(name,tool,mode,tags):
            from WorkbenchFixedReport import REGIONS
            ev=dict(name='SRC_'+name,region=REGIONS[name],face_tags=tags)
            result['auxiliary'].append(ev)
            flush()
            row=dict(axis=axis,feature_id=name,rule='FLANGE',face_tags=tags)
            keep(p4.bind(local,nx,row,tool,ev['name'],mode),tool,ev)
        mill(area,rough,'rough',[])
        for key,row in bores:
            seg,=row['segments']
            stage=dict(template='hole_making',subtype='HOLE_MILLING',title='定轴铣通孔',nx_subtype=True)
            ev=dict(name=key,index=1,stage=stage,segment=seg,region='螺旋铣孔')
            job=dict(name=key,index=1,stage=stage,attempts=[ev],status='PLANNED')
            row.update(tools=[finish],stages=[],native=[job])
            keep(p4.bind_hole(dict(local,radial_trial=True),nx,row,finish,key,seg),finish,ev)
            job['status']='CHECKED'
            row['status']='PATH'
        for row,job,t,seg in jobs:
            ev=dict(name=job['name'],stage=job['stage'],index=job['index'])
            job['attempts'].append(ev)
            flush()
            # Reuse the selected support, guard and MCS. Reorienting the
            # initial context would put a +Y drill back in the +Z program.
            op=native.make(local,nx,row,t,ev,seg,prepared_axis=axis)
            require(op.GetParent(nx.CAM.CAMSetup.View.ProgramOrder).Tag==local['program'].Tag,
                    '支架钻孔工序未进入当前装夹')
            keep(op,t,ev)
            cls=folder/(op.Name+'_0.cls')
            ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
            ev['clsf_sha256']=qc.sha(cls)
            ev['motion_readback']=native.linear_check(cls.read_text('gb18030'),ev['segment'])
            job['status']='CHECKED'
            if job['index']==2:row['status']='PATH'
            flush()
    result['original_operations']=list(result['operations'])
    p4.verify(ctx,ops,nx,folder,'original',result)
    result['final_verification']='original'
    flush()
    before=regions.scans(folder,result,'original',ctx)
    from WorkbenchCurrent import source_entries
    require(all(rest.valid(e) for e in source_entries(result)) and
            result['original']['motion']['unresolved']==[] and
            not any(v['missing'] or v['boundary_or_nonmanifold_edges'] for v in before),
            '原生检查或双档材料对照未通过，停止补加工')
    seen={int(k)for s in before for k,f in s['faces'].items() if f['stock']}
    for axis,name in _REST:
        tags=[f['tag'] for f in ctx['info'].values() if f['tag'] in seen and f['uf_type']==22
              and dot(f['normal'],axis)>.999999]
        if not tags:continue
        axes.append(axis)
        guard=qc.direction_guard(part,nx,ctx['body'],axis)
        local=original.orient(ctx,nx,dict(axis=axis,local_origin=ctx['cfg']['mcs_origin']),dict(name=name))
        local=dict(local,fixtures=[guard],program=stations.select(ctx,nx,axis))
        mill(name,finish,'rough',tags)
    result['retained_repair_count']=len(ops)-len(result['original_operations'])
    if result['retained_repair_count']:
        p4.verify(ctx,ops,nx,folder,'cleanup',result)
        result['final_verification']='cleanup'
        flush()
    last=result['final_verification']
    after=regions.scans(folder,result,last,ctx)
    result['passages']=WorkbenchPassages.verify(folder,last,result)
    clear=not any(v['stock'] or v['missing'] or v['boundary_or_nonmanifold_edges'] for v in after)
    result['planar_recut']=dict(version=1,status='clear' if clear else 'review',reason='台肩材料复核完成' if clear else '台肩或材料待复核',
                                initial=[v['stock'] for v in before],final=[v['stock'] for v in after])
    regions.stamp(ctx,nx,result,ops)
    # Collect only diagnostic checkpoints. A read failure leaves the surface
    # links open for review and must not start a second toolpath calculation.
    import WorkbenchCutWitness as witness
    witness.collect(folder,result,ops)
    result['status']='REVIEW'
    flush()
    return result,ops
