"""Orthogonal flanged plates. Derive a local stock-removal schedule from NX face ownership.
No coordinate change, stock reduction or externally supplied solids.
"""
import math
import json
from pathlib import Path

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
        return ('精' in t['name'] if finish else '粗' in t['name'],t['dimensions_mm']['D'])
    ranked=sorted(available,key=score,reverse=True)
    require(len(ranked)==1 or score(ranked[0])!=score(ranked[1]),'候选刀具同规格多条，需核实实际装刀')
    return ranked[0]


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def levels(first,last,max_step):
    n=max(1, math.ceil(abs(last-first)/max_step))
    return [first+(last-first)*i/n for i in range(1,n+1)]


def raster(start,end,low,high,step,xyz):
    result=[]
    for i,t in enumerate([low]+levels(low,high,step)):
        result.extend(xyz(s,t) for s in ((end,start) if i%2 else (start,end)))
    return result


def slabs(g,t):
    left,back,bottom,right,front,top=g['bounds']
    x0,y0,z0,x1,y1,z1=g['blank']
    d=t['dimensions_mm']['D'];r=d/2;step=d*.55
    xlo,xhi=x0-r-2,x1+r+2
    if y0<back-.0001:
        yield 'BACK',NY,[raster(xlo,xhi,z0,z1,step,lambda x,z:(x,back,z))]
    if z1>top+.0001:
        yield 'TOP',Z,[raster(xlo,xhi,back,y1,step,lambda x,y:(x,y,top))]
    # Profile the flange from above. Mitre the outside turns so the swept disk
    # is tangent to both edges, including the four 45 degree corner flats.
    c=g['bevel']+r*(2-math.sqrt(2))
    a,b,h,k=left-r,right+r,back-r,front+r
    xy=[(xlo,h),(b-c,h),(b,h+c),(b,k-c),(b-c,k),(a+c,k),(a,k-c),(a,h+c),(a+c,h),(xlo,h)]
    yield 'FLANGE',Z,[[(x,y,z)for x,y in xy]for z in levels(top,g['ledge'],min(3.,d*.3))]
    for name,axis,start,end in [('LEFT',NX,x0,g['wl']),('RIGHT',X,x1,g['wr'])]:
        paths=[]
        for x in levels(start,end,min(3.,d*.3)):
            edge=g['ledge']-r
            path=raster(z0-r-2,edge,y0,y1,step,lambda z,y:(x,y,z))
            if not near(path[-1][2],edge):path.append((x,y1,edge))
            path.append((x,y0,edge))
            paths.append(path)
        yield name,axis,paths
    # Leave measurable finishing stock on the web for the two-resolution IPW pass.
    yield 'WEB',Y,[raster(xlo,xhi,z0,g['ledge']-r,step,lambda x,z:(x,y,z))
                   for y in levels(y1,g['web']+.22,min(3.,d*.3))]


def finish_web(g,t):
    r=t['dimensions_mm']['D']*.5
    x0,_,z0,x1,_,_=g['blank']
    return raster(x0-r-2,x1+r+2,z0,g['ledge']-r,r*.85,lambda x,z:(x,g['web'],z))


def feet(g,t):
    r=t['dimensions_mm']['D']/2
    bottom=g['bounds'][2];rad=g['radius']
    y=g['bounds'][1]-.25
    # Tangent outer polygon avoids cutting into the specified external radius.
    n=math.ceil(math.pi/4/math.acos((r+rad)/(r+rad+.002)))
    dt=math.pi/(2*n)
    paths=[]
    for x,sign in [(g['wl'],-1),(g['wr'],1)]:
        cx=x-sign*rad
        arc=[(cx+sign*(r+rad)*math.cos((i+.5)*dt)/math.cos(dt/2),y,
              bottom+rad-(r+rad)*math.sin((i+.5)*dt)/math.cos(dt/2))for i in range(n)]
        paths.append([(x+sign*r,y,bottom+rad+3)]+arc+[(cx-sign*3,y,bottom-r)])
    return paths


def toolpath(ctx,nx,folder,name,axis,t,paths,guard):
    """Create a CAM path under the original workpiece, re-export and check its exact local motion."""
    import WorkbenchP4 as p4,WorkbenchOriginal as src,complex_cam as cc,ctypes
    setup=ctx['setup'];oc=setup.CAMOperationCollection
    tool=ctx['tools'][t['selected_id']]
    origin=ctx['cfg']['mcs_origin']
    local=ctx.setdefault('bracket_frames',{})
    if axis not in local:
        local[axis]=src.orient(ctx,nx,dict(axis=axis,local_origin=origin),dict(name='SRC_'+name))
    wp=local[axis]['wp']
    cam=nx.CAM
    op=oc.Create(ctx['program'],ctx['method'],tool,wp,'mill_contour','CAVITY_MILL',
        cam.OperationCollection.UseDefaultName.FalseValue,'SRC_'+name)
    setup.SetTemplateStatus([op],False,False)
    with cc._core._builder(oc.CreateBuilder(op)) as cfg:
        cc._core._geometry_binding(cfg,'PartGeometry',[ctx['body']])
        cc._core._geometry_binding(cfg,'CheckGeometry',[guard])
        for k in ('PartStock','FloorStock','WallStock','CheckStock'):
            cc._core._length_value(cfg.CutParameters,k,0.,cam)
        cc._core._commit(cfg)
    u,v=p4.axes(axis)
    rot=[u[0],v[0],axis[0],u[1],v[1],axis[1]]
    def fmt(arr):
        return ','.join('%.4f'%x for x in arr)
    d=t['dimensions_mm']
    no,=[int(k['parameters']['TlNumberBuilder']) for k in ctx['tool_readback']if k['source_id']==t['selected_id']]
    is_drill=t['sourcekind']=='drill'
    tl=('TLDATA/DRILL,MILL,'+fmt([d['D'],0,d['L'],t['point_angle'],d['FL']]) if is_drill
        else 'TLDATA/MILL,'+fmt([d['D'],0,d['L'],0,0]))
    lines=['TOOL PATH/'+op.Name+',TOOL,'+tool.Name,tl,
           'MSYS/'+fmt(list(origin)+rot),'LOAD/TOOL,%d,ADJUST,%d'%(no,no)]
    safe=sum(axis[i]*ctx['bounds'][i+(3 if axis[i]>0 else 0)] for i in range(3))+ctx['cfg']['clearance']+max(ctx['cfg']['stock_side'],ctx['cfg']['stock_top'])-dot(origin,axis)
    expected=[]
    for path in paths:
        xyz=[[dot(pt,b)-dot(origin,b) for b in (u,v,axis)]for pt in path]
        require(len(xyz)>=2 and all(math.isfinite(n) for pt in xyz for n in pt),'路径坐标无效')
        block=[[*xyz[0][:2],safe]]+xyz+[[*xyz[-1][:2],safe]]
        for i,pt in enumerate(block):
            if expected and math.dist(pt,expected[-1])<.00001:continue
            if i==0 or is_drill and i==len(block)-1:lines.append('RAPID')
            elif i in (1,2,len(block)-1):
                lines.append('FEDRAT/MMPM,%.4f'%ctx['cfg']['cut_feed' if i==2 else 'approach_feed'])
            lines.append('GOTO/'+fmt(pt+([] if expected else list(Z))))
            expected.append(pt)
    lines.append('END-OF-PATH')
    source=folder/(op.Name+'_in.cls')
    source.write_bytes(('\r\n'.join(lines)+'\r\n').encode('gb18030'))
    load=ctypes.CDLL('libufun_cam.dll').UF_CLSF_import
    load.argtypes=(ctypes.c_uint,ctypes.c_char_p)
    load.restype=ctypes.c_int
    before_groups={int(gr.Tag) for gr in setup.CAMGroupCollection}
    code=load(ctx['part'].Tag,str(source).encode('mbcs'))
    require(not code and op.AskPathExists(),op.Name+' 刀位导入异常 '+str(code))
    imported=op.GetParent(cam.CAMSetup.View.ProgramOrder)
    setup.MoveObjects(cam.CAMSetup.View.ProgramOrder,[op],ctx['program'],cam.CAMSetup.Paste.Inside)
    if int(imported.Tag) not in before_groups and imported.Tag!=ctx['program'].Tag:
        require(not list(imported.GetMembers()),'导入临时组中有额外成员，停止清理')
        s=nx.Session.GetSession()
        mark=s.SetUndoMark(nx.Session.MarkVisibility.Invisible,'Remove empty CLSF program')
        s.UpdateManager.AddToDeleteList(imported)
        require(not s.UpdateManager.DoUpdate(mark),'临时程序组未能移除')
        s.DeleteUndoMark(mark,None)
    require(op.GetParent(cam.CAMSetup.View.ProgramOrder).Tag==ctx['program'].Tag and op.AskPathExists(),
            '导入的程序组或刀轨已改变')
    require(op.GetParent(cam.CAMSetup.View.Geometry).Tag==wp.Tag and
            op.GetParent(cam.CAMSetup.View.MachineTool).Tag==tool.Tag,'刀具或坐标系改变')
    export=folder/(op.Name+'_out.cls')
    setup.OutputClsf([op],'CLSF_STANDARD',str(export),cam.CAMSetup.OutputUnits.Metric)
    got=export.read_text('gb18030').splitlines()
    ms,=[list(map(float,line[5:].split(','))) for line in got if line.startswith('MSYS/')]
    pts=[list(map(float,line[5:].split(','))) for line in got if line.startswith('GOTO/')]
    require(math.dist(ms,list(origin)+rot)<.00015 and len(expected)==len(pts) and
            all(math.dist(a,b[:3])<.00015 for a,b in zip(expected,pts)),op.Name+' 局部轨迹回读不符')
    op.SetUserAttribute('XC_SOURCE',-1,'XCTOOL fixed-axis CLSF',nx.Update.Option.Now)
    return op


def cutters(r,g):
    ref=r['process_lookup']['tool_library']
    left,back,bottom,right,front,top=g['bounds']
    x0,y0,z0,x1,y1,z1=g['blank']
    depth=max(y1-y0,g['wl']-x0,x1-g['wr'],z1-g['ledge'])+.5
    rough=select_mill(ref,depth,min(16.,front-back,2*(g['ledge']-bottom)/9),False)
    finish=select_mill(ref,depth,rough['dimensions_mm']['D'],True)
    return rough,finish


def preview(plan,g):
    from WorkbenchFixedReport import LABELS
    rough,finish=cutters(plan,g)
    holes=[i for i in plan['process_lookup']['items'] if i['level']!='REF']
    large=[v for v in holes if v['kind']=='radial_through_bore' and
           v['dimensions']['diameter_mm']>2*rough['dimensions_mm']['D']]
    axes={axis for _,axis,_ in slabs(g,rough)}
    order=' → '.join(LABELS[v] for v in (NY,NX,X,Z,Y) if v in axes)
    return [('固定轴装夹',order+' · 各方向独立模拟底板'),
            ('区域开粗 · '+rough['name'],'侧壁与台肩 → 翼板外形与倒角 → 腹板'),
            ('同刀集中加工','按方向定心、钻孔 · %d 处 · 先定心后钻削'%(len(holes)-len(large))),
            ('大孔 · '+rough['name'],'螺旋下刀与分层铣通 · %d 处'%len(large)),
            ('按余量补加工 · '+finish['name'],'复查腹板、台肩、圆角和大孔侧壁'),
            ('检查','逐道过切与刀柄 · 双档余量 · 通孔出口'),
            ('来源','P4 补充工艺与定轴刀位 · 模拟装夹，未放行')]


def run(part,nx,r,folder,rows,result,g):
    import WorkbenchP4 as p4,WorkbenchGouge as gouge
    import WorkbenchP4Recheck as qc,WorkbenchRecut as rest
    left,back,bottom,right,front,top=g['bounds']
    x0,y0,z0,x1,y1,z1=g['blank']
    rough,finish=cutters(r,g)
    result['profile']=g
    result['fixture']=dict(model='virtual_test_plate',gap_mm=6.)
    import WorkbenchCatalogCutters as cat
    drills=[]
    large=[]
    for row in rows:
        seg,=row['segments']
        if row['kind']=='radial_through_bore' and seg['diameter']>2*rough['dimensions_mm']['D']:
            large.append(row)
            continue
        require([j['stage']['subtype'] for j in row['native']]==['SPOT_DRILLING','DRILLING'],
                '孔工艺序列与固定轴方案不符')
        for job in row['native']:
            target,=job['targets']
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
    drill_tools=[dict(kind='tool',tools=[u[2]]) for u in drills]
    ctx=p4.context(part,nx,r,[dict(kind='tool',tools=[rough,finish])]+drill_tools,'SRC')
    require(not ctx.get('unavailable'),'来源刀具创建失败 · '+str(ctx.get('unavailable','')))
    ctx.update(fixtures=[p4.virtual_base(part,nx,ctx['bounds'])],planar_probe=True)
    result['tools']=ctx['tool_readback']
    result['auxiliary']=[]
    ops=[]
    def flush():
        (folder/'stages.json').write_text(json.dumps(result,ensure_ascii=False),'utf8')
    guards={Z:ctx['fixtures'][0]}
    def mill(name,axis,paths,tool):
        if axis not in guards:
            guards[axis]=qc.direction_guard(part,nx,ctx['body'],axis)
        guard=guards[axis]
        op=toolpath(ctx,nx,folder,name,axis,tool,paths,guard)
        ev=dict(name=op.Name,length=op.GetToolpathCuttingLength(),tool=tool['selected_id'],retained=True,
                guard_tag=int(guard.Tag),axis=axis)
        ev['gouge']=gouge.checked_operation(ctx['setup'],op,nx,holder=True,legacy_user_stock=False)
        result['auxiliary'].append(ev)
        ops.append(op)
        result['operations'].append(op.Name)
        flush()
        require(rest.valid(ev),'区域原生检查未通过 '+op.Name)
    import WorkbenchNativeDrill as native
    def drill(row,job,tool,seg):
        ev=dict(name=job['name'],stage=job['stage'],index=job['index'],tool=tool['selected_id'])
        job['attempts'].append(ev)
        flush()
        axis=tuple(seg['axis'])
        def point(z):
            return [v+z*k for k,v in zip(axis,seg['center'])]
        safe=dot(axis,[right,front,top])+ctx['cfg']['clearance']+max(ctx['cfg']['stock_side'],ctx['cfg']['stock_top'])
        seg.update(explicit_nx_drill=True,clearance_abs=safe,approach_mm=3.)
        ev.update(segment=seg,guard_tag=int(guards[axis].Tag))
        op=toolpath(ctx,nx,folder,job['name'][4:],axis,tool,
                    [[point(3.),point(-seg['depth']),point(3.)]],guards[axis])
        ev.update(length=op.GetToolpathCuttingLength(),gouge=gouge.checked_operation(
            ctx['setup'],op,nx,holder=True,legacy_user_stock=False))
        cls=folder/(op.Name+'_0.cls')
        ctx['setup'].OutputClsf([op],'CLSF_STANDARD',str(cls),nx.CAM.CAMSetup.OutputUnits.Metric)
        ev['clsf_sha256']=qc.sha(cls)
        flush()
        ev['motion_readback']=native.linear_check(cls.read_text('gb18030'),ev['segment'])
        require(rest.valid(ev),'原生孔检查失败 '+op.Name)
        ev['retained']=True
        job['status']='CHECKED'
        if job['index']==2:row['status']='PATH'
        result['operations'].append(op.Name)
        ops.append(op)
        flush()
    schedule=list(slabs(g,rough))
    for axis in (NY,NX,X,Z,Y):
        for name,orient,paths in schedule:
            if orient==axis:mill(name,axis,paths,rough)
        if axis==Y:
            for n,row in enumerate(large):
                name='BORE_R%d'%(n+1)
                mill(name,Y,circular_paths(g,row['segments'][0],rough),rough)
                row.update(status='INCOMPLETE',tools=[rough,finish],stages=[],native=[],region_operations=['SRC_'+name])
        # Spot the group before drilling. Group by physical tool within the setup.
        for task in sorted(drills,key=lambda e:(e[1]['index'],e[2]['selected_id'],e[3]['center'])):
            if tuple(task[3]['axis'])==axis:drill(*task)
    p4.verify(ctx,ops,nx,folder,'original',result)
    result['final_verification']='original'
    result['original_operations']=list(result['operations'])
    flush()
    def scans(phase):
        raw=result[phase]
        require(raw.get('motion',{}).get('unresolved')==[],'区域刀位或支承间隙待复核')
        both=[raw['residual'],json.loads((folder/phase/'fine.json').read_bytes())]
        for v in both:
            require(v['face_count']==len(r['analysis']['faces']) and
                    set(v['faces'])=={str(f['tag']) for f in r['analysis']['faces']} and
                    v['mesh_sha256']==raw['mesh']['file_sha256'] and not v['missing']
                    and not v['boundary_or_nonmanifold_edges'] and all(q['count'] for q in v['faces'].values()),
                    '材料对照检出缺料、异常边或未采样面，停止补加工')
        return both
    before=scans('original')
    dirty={int(k) for v in before for k,q in v['faces'].items() if q['stock']}
    def needed(tags):return not dirty.isdisjoint(tags)
    prior=len(ops)
    if needed(g['shoulder']):
        rad=finish['dimensions_mm']['D']/2
        for name,axis,x in [('LEFT',NX,g['wl']),('RIGHT',X,g['wr'])]:
            mill('REST_'+name,axis,[[(x,y,g['ledge']-rad) for y in (y0-rad-2,y1+rad+2)]],finish)
    if needed(g['web_faces']):
        mill('REST_WEB',Y,[finish_web(g,finish)],finish)
    if needed(g['feet']):
        mill('REST_RADIUS',Y,feet(g,finish),finish)
    for n,row in enumerate(large):
        if needed(row['face_tags']):
            mill('REST_BORE%d'%(n+1),Y,circular_paths(g,row['segments'][0],finish,True),finish)
            row['region_operations'].append('SRC_REST_BORE%d'%(n+1))
            row['status']='PATH'
    result['retained_repair_count']=len(ops)-prior
    if len(ops)>prior:
        p4.verify(ctx,ops,nx,folder,'cleanup',result)
        result['final_verification']='cleanup'
        flush()
    after=scans(result['final_verification'])
    import WorkbenchPassages
    result['passages']=WorkbenchPassages.verify(folder,result['final_verification'],result)
    ok=not any(v['stock'] for v in after) and all(p['passed'] for p in result['passages'])
    result['planar_recut']=dict(status='clear' if ok else 'review',reason='双档复查无残料点' if ok else '仍有区域余量',
        initial=[v['stock']for v in before],final=[v['stock']for v in after])
    result['status']='REVIEW'
    flush()
    return result,ops


def circular_paths(g,seg,t,finish=False):
    """Concentric clearing from a helical entry. Keep the chord inside the nominal wall."""
    x,y,z=seg['center']
    d=t['dimensions_mm']['D']
    limit=(seg['diameter']-d)/2
    require(near(y,g['web']) and near(y-seg['depth'],g['bounds'][1]) and limit>.4*d,
            '通孔与腹板边界不符或铣刀过大')
    bottom=g['bounds'][1]-.25
    def arc(rad,a,b,n):
        return [(x+rad*math.cos(2*math.pi*i/n),a+(b-a)*i/n,z-rad*math.sin(2*math.pi*i/n)) for i in range(1,n+1)]
    if finish:
        path=[(x,y+1.,z),(x,bottom,z),(x+limit,bottom,z)]
        path.extend(arc(limit,bottom,bottom,math.ceil(math.pi/math.acos(1-.002/limit))))
        path.append((x,bottom,z))
    else:
        radius=.32*d
        prev=y+.65
        path=[(x+radius,prev,z)]
        for elev in levels(prev,bottom,.21*d):
            for turn in levels(prev,elev,.08*d):
                path.extend(arc(radius,prev,turn,60))
                prev=turn
            path.extend(arc(radius,elev,elev,60))
            for rad in levels(radius,limit-.22,.35*d):
                path.append((x+rad,elev,z))
                path.extend(arc(rad,elev,elev,96))
            path.append((x+radius,elev,z))
    return [path]

