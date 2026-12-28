"""IPW corner cleanup for top-access open pockets. Preserve original CSV rows."""
import math
import WorkbenchCatalogCutters as catalog
import WorkbenchP4 as p4


def positive(*values):
    return all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in values)


def select(plan, frame, sources):
    if frame.get('kind') != 'open_pocket':
        return
    last = frame['stages'][-1]
    fixed = last.get('parameter_source',{})
    if (last['process_type'] != '503' or last.get('nx_builder') != 'VolumeBased25DMillingOperationBuilder'
            or fixed.get('area_face_type') != '3' or not any(float(fixed[k]) != 0 for k in ('floor_stock','side_stock'))):
        return
    parent = sources[last.get('equivalent',{}).get('target',last['tool'])]
    return candidate(plan,frame,parent)


def candidate(plan, frame, parent):
    if frame['kind'] != 'open_pocket' or parent.get('sha256') != catalog.V9:
        return
    ref = plan['process_lookup']['tool_library']
    if ref['sha256'] != catalog.V9 or parent.get('sourcekind') != 'flat':
        return
    dim = frame['dimensions']
    radius = dim.get('inner_radius_mm')
    width = dim.get('width_mm')
    depth = dim.get('depth_mm')
    seeds = dim.get('seed_face_tags', [])
    if not (positive(radius, width, depth) and width > 2*radius and len(seeds) == 1
            and radius < parent['dimensions_mm']['D']/2 < width/2):
        return
    # The exterior wall can extend below the floor. Only bind the seed face.
    a = plan['analysis']
    by_tag = {v['tag']:v for v in a['faces']}
    root = by_tag[seeds[0]]
    walls = set(dim['side_face_tags'])
    if (set(frame['face_tags']) != walls | set(seeds) or len(walls) != 6 or seeds[0] in walls
            or root['uf_type'] != 22 or math.dist(root['normal'], (0,0,1)) > 1.e-6
            or abs(root['bounds'][2]-root['bounds'][5]) > 1.e-6):
        return
    top = a['bounds'][5]
    if not math.isclose(top-root['bounds'][2],depth,abs_tol=1.e-6):
        return
    corners = [by_tag[k] for k in sorted(walls) if by_tag[k]['uf_type'] != 22]
    if len(corners) != 2 or not all(c['uf_type'] == 16 and c['sense'] == -1
            and abs(abs(c['direction'][2])-1.) < 1.e-6
            and abs(c['radius']-radius) < 1.e-6 and abs(c['bounds'][5]-top) < 1.e-6
            and abs(c['bounds'][2]-root['bounds'][2]) < 1.e-6
            and abs(c['uv_bounds'][1]-c['uv_bounds'][0]-math.pi/2) < 1.e-5
            and len(set(c['edge_tags']) & set(root['edge_tags'])) == 1 for c in corners):
        return
    if abs(math.dist(*(c['point'][:2] for c in corners)) - (width-2*radius)) > 1.e-5:
        return
    cfg = plan['config']
    if not positive(cfg['tolerance'],cfg['cut_feed'],cfg['spindle_rpm'],cfg['approach_feed'],
                    cfg['retract_feed'],cfg['depth_per_cut'],cfg['stepover']):
        return
    allowance = cfg['stock_top']
    if not math.isfinite(allowance) or allowance < 0:
        return
    choices = []
    for t in p4.mills(ref):
        d = t['dimensions_mm']
        if (t['sha256'] == ref['sha256'] and t['selected_id'].startswith(ref['sha256']+':')
                and t['sourcekind'] == 'flat' and t['name'].endswith('-精') and d['R'] == 0
                and positive(d['D'],d['FL'],d['L']) and depth+allowance < d['FL'] <= d['L']
                and 1.5 <= d['D'] <= 2. and radius-d['D']/2 > max(.1,5*cfg['tolerance'])
                and width > 1.5*d['D'] and depth+allowance <= 3*d['D']):
            choices.append(t)
    choices.sort(key=lambda t:t['dimensions_mm']['D'],reverse=True)
    if not choices or (len(choices)>1 and choices[0]['dimensions_mm']['D']==choices[1]['dimensions_mm']['D']):
        return
    return dict(tool=choices[0],radius=radius,corners=[c['tag'] for c in corners],floor=seeds[0])


def parameters(cfg, trial):
    # Internal circular interpolation. No material or manufacturer's chip load inferred.
    # https://www.harveyperformance.com/in-the-loupe/machining-circular-tool-paths/
    dia = trial['tool']['dimensions_mm']['D']
    ratio = 1.-dia/(2*trial['radius'])
    feed = math.floor(cfg['cut_feed']*ratio*100.)/100.
    if not 0 < ratio < 1 or not positive(feed):
        raise ValueError('槽角刀心轨迹半径或进给无效')
    return dict(cfg,cut_feed=feed,approach_feed=min(cfg['approach_feed'],feed/2),
                stepover=min(cfg['stepover'],dia*.12),depth_per_cut=min(cfg['depth_per_cut'],dia*.15),
                rough_tolerance=.001)


def bind(ctx,nx,item,trial,previous,scans,ordinal):
    import complex_cam as cc
    import WorkbenchRecut as rest
    if not any(s['faces'][str(n)]['stock'] for s in scans for n in trial['corners']):
        return
    floor = trial['floor']
    prior = previous['actual']
    if not (previous['retained'] and rest.valid(previous) and previous['feature']==item['feature_id']
            and prior['area']==[floor] and prior['auto_wall'] and not prior['walls_only']
            and all(abs(prior[k])<1.e-7 for k in ('side_stock','floor_stock','bottom_offset'))):
        raise ValueError('槽端清根需要先完成同一底面的零余量精修')
    tool = trial['tool']
    name = 'REST_CORNER_%02d'%ordinal
    axis = (0.,0.,1.)
    zone = dict(feature_id=item['feature_id'],face_tags=[floor],axis=axis,rule='REST_CORNER',
                ipw_rest=True,rest_min=.01)
    local = dict(ctx,cfg=parameters(ctx['cfg'],trial))
    op = p4.bind(local,nx,zone,tool,name,'rough')
    with cc._core._builder(ctx['setup'].CAMOperationCollection.CreateBuilder(op)) as b:
        cp = b.CutParameters
        if not (cc._core._tags(b.PartGeometry)==prior['part'] and cc._core._tags(b.CutAreaGeometry)==[floor]
                and set(cc._core._tags(b.CheckGeometry))=={v.Tag for v in ctx['fixtures']}
                and cp.CheckIpwCollisions and str(cp.IpwType)=='2'
                and all(abs(v)<1.e-7 for v in (cp.PartStock.Value,cp.WallStock.Value,cp.FloorStock.Value,
                                               b.CutLevel.DistanceBelow.Value))):
            raise ValueError('槽端清根区域、余量或检查几何不一致')
    return op,dict(name=name,axis=axis,feature=item['feature_id'],face_tags=[floor],tool=tool['selected_id'],
                   region='夹角清根',after_finish=previous['name'],corner_tags=trial['corners'],
                   radius_mm=trial['radius'],center_feed=local['cfg']['cut_feed'])


def replay(state, audit):
    """Confirm each corner operation is still attached to the same finished pocket."""
    import re
    names = state['operations']
    aux = {e['name']:e for e in state['auxiliary']}
    source = {e['name']:e for e in state['csv_frame']['steps'] if e['retained']}
    records = {q['id']:q['record'] for q in audit['operations']}
    for i,key in enumerate(names):
        if not re.fullmatch('REST_CORNER_[0-9]+',key):
            continue
        ev = aux[key]
        before = aux[ev['after_finish']]
        parent = source[before['derived_from']]
        r = records[key]
        if not (i>0 and names[i-1]==before['name']==key.replace('REST_CORNER_', 'REST_FLOOR_')
                and before['retained'] and ev['retained'] and parent['name'] in state['original_operations']
                and ev['feature']==before['feature']==parent['feature']
                and ev['face_tags']==before['actual']['area']==parent['actual']['area']
                and len(ev['face_tags'])==1 and len(set(ev['corner_tags']))==2
                and set(ev['corner_tags'])<=set(before['face_tags'])-set(ev['face_tags'])
                and before['tool']==parent['tool']!=ev['tool'] and ev['tool'].startswith(catalog.V9+':')
                and r['tool_id']==ev['tool'] and r['kind']=='flat' and r['radius']==0.
                and 1.5<=r['d']<=2. and ev['radius_mm']-r['d']/2>.1
                and r['builder']=='CavityMillingBuilder' and r['ipw_check'] and r['collision_check']
                and math.isclose(r['feed'],ev['center_feed'],abs_tol=1.e-7)
                and r['floor_stock']==r['wall_stock']==r['allowance']==0.
                and state['cleanup']['motion']['operations'][key]['clear']):
            raise ValueError('槽端清根在制品、刀具、父工序或余量不符 '+key)
