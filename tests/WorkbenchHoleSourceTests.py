"""Analytical plates and original CSV sequences. No NX session or project receipts."""
from pathlib import Path
from copy import deepcopy
import math
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / k) for k in ('src', 'runtime/xc', 'runtime/p08')]
import WorkbenchCsvBlind as blind
import WorkbenchCsvDrills as drills
import WorkbenchCsvBores as bores
import WorkbenchCsvCycles as cycles
import WorkbenchMatch as match
import WorkbenchXctool as xc
import xc_part_process_config as cfg
import xc_multiview as multiview
from xc_nx_regions import Body


def ref(role, name):
    asset = xc.item(cfg, role, name)
    return dict(path=asset['path'], sha256=asset['sha256'])


def blank(top=14.):
    bounds = [-20., -17., 0., 20., 17., top]
    faces, edges = [], []
    for axis in range(3):
        for sign in (-1, 1):
            box = list(bounds)
            box[axis if sign > 0 else axis+3] = box[axis+3 if sign > 0 else axis]
            normal = [0., 0., 0.]
            normal[axis] = sign
            faces.append(dict(uf_type=22, tag=len(faces)+1, normal=normal, point=box[:3],
                              edge_tags=[], bounds=box))
    for i,f in enumerate(faces):
        for j in range(i+1,6):
            if i//2 == j//2:
                continue
            u,v = list(bounds[:3]), list(bounds[3:])
            for k in (i,j):
                u[k//2] = v[k//2] = faces[k]['bounds'][k//2]
            tag = 100+len(edges)
            edges.append(dict(body_tag=201,tag=tag,face_tags=[i+1,j+1],linear=True,
                              circular=False,vertices=[u,v]))
            f['edge_tags'].append(tag)
            faces[j]['edge_tags'].append(tag)
    return dict(part_tag=200,body_tag=201,bounds=bounds,units='mm',faces=faces,edges=edges,
                bodies=[dict(tag=201,solid=True,blanked=False)])


def circle(a,z,r,one,two):
    tag = 100+len(a['edges'])
    for k in (one,two):
        a['faces'][k-1]['edge_tags'].append(tag)
    a['edges'].append(dict(tag=tag,body_tag=201,face_tags=[one,two],linear=False,circular=True,
        arc_geometry=dict(axis=[0.,0.,1.],radius=r,sweep_radians=math.tau,center=[0.,0.,z]),
        vertices=[[r,0.,z],[r,0.,z]]))


def setup(a):
    return dict(mcs_origin=[0.,0.,0.],stock_bottom=0.,stock_side=0.,stock_top=0.,
        setup_binding=dict(mcs_origin=[0.,0.,0.],blank=dict(kind='auto_block',bounds=a['bounds'],
            offsets={k+l:0. for k in ('Positive','Negative') for l in 'XYZ'})))


def make_plan(installed=False):
    a=blank()
    u=a['bounds'][5]
    angle=math.radians(60. if installed else 59.)
    b,j=u-.3,u-8.
    apex=j-1.75/math.tan(angle)
    for shape,r,z,end,alpha in [(17,1.75,apex,j,angle),(16,1.75,j,b,0.),(17,2.05,b,u,math.pi/4)]:
        a['faces'].append(dict(tag=len(a['faces'])+1,uf_type=shape,edge_tags=[],sense=-1,
            uv_bounds=[0.,math.tau,0.,1.],radius=r,radius2=alpha,direction=[0.,0.,1.],
            point=[0.,0.,end],normal=[-math.cos(alpha),0.,math.sin(alpha)],bounds=[-r,-r,z,r,r,end],
            color=129,attributes_complete=True,attributes={}))
    circle(a,u,2.05,6,9)
    circle(a,b,1.75,9,8)
    circle(a,j,1.75,8,7)
    segment=dict(top_z=b,bottom_z=j,diameter=3.5,face_tag=8,depth=b-j)
    h=dict(kind='unknown',termination='unknown',face_tags=[8],through=False,center=[0.,0.,b],
           depth=b-j,entry_z=b,bottom_z=j,entry_face_tags=[],bottom_face_tags=[],exit_face_tags=[],
           segments=[segment])
    a['holes']=[h]
    native=dict(DEPTH=u-apex,DEPTH_1=u-j,DIAMETER_1=3.5,X_POSITION=0.,Y_POSITION=0.,
                Z_POSITION=u,X_ORIENTATION_D=0.,Y_ORIENTATION_D=0.,Z_ORIENTATION_D=-1.)
    types=['COUNTER_SUNK_HOLE','STEP1POCKET']
    tags=[7,8,9]
    key='H_001'
    obs=dict(type='STEP1POCKET',mode='Parametric',parameters=dict(errors=[],values=deepcopy(native)))
    report=dict(status='ok',restored=True,direction=[0,0,1],threads=[],
        features=[dict(face_tags=tags,observations=[obs])],
        regions=[dict(axis='+Z',face_tags=tags,types=types,native_values=native,feature_ids=[key],link='exact')])
    kind,ts,d=next(multiview.candidates(Body(a),report))
    assert kind=='mv_sink_blind' and sorted(ts)==tags
    d.update(native_basis=multiview.BASIS)
    resources=dict(hole=ref('hole',('installed::' if installed else '')+'铝材反面'),
        tool_library=ref('tool_library','installed::'+('FBSJ自动钻孔刀库' if installed else '铝-自动钻孔刀库-2')),
        frame=ref('frame','installed::铝件编程配置9-1'),shape=ref('shape','installed::外形加工-示范配置-吸盘'))
    err=['UNSUPPORTED_FAMILY: single through / flat blind only']
    it=dict(kind=kind,feature_id=key,role='hole',face_tags=tags,status='unsupported',
            errors=err,rows=[],source=resources['hole'],threads=[],descriptor=d,execution_ready=False)
    top=dict(kind='exterior',feature_id='EXTERIOR',role='shape',face_tags=[6],status='selected',
             rows=[],source=resources['shape'],descriptor=dict(seed_face_tags=[6]))
    evidence=dict(entity='round_hole',feature_id=key,dimensions=deepcopy(d),face_tags=tags,
                  label='带锥口的锥底盲孔')
    review=dict(unresolved_ids=[],unresolved_groups=0,inclined_failures=0,remaining_faces=[],
        other_setup_faces=[],gaps_detected=False,physical_records=2,classified_records=2,details=[evidence])
    record=dict(feature_id=key,thread_faces=[],entity='round_hole',reason='setup_review',nx_types=types)
    raw=dict(id=key,kind='unknown_bore',hole=deepcopy(h),hole_index=1,width_mm=3.5,
             depth_mm=b-j,seed_face_tags=[8])
    return dict(analysis=a,config=setup(a),template_matches=[it,top],nx_feature_recognition=report,
        feature_coverage=dict(geometry_review=review,items=[record]),
        automatic_features=dict(features=[raw],extensions=dict(horizontal_regions=[])),
        workbench_binding=dict(resources=resources,hole_intents=[]),
        original_hole_matches={key:dict(status='unsupported',ok=False,errors=err,rows=[])})


@pytest.mark.parametrize('installed,block,angle',[(False,777,118.),(True,782,120.)])
def test_recovers_source_cylinder_and_original_rows(installed,block,angle):
    p=make_plan(installed)
    evidence=deepcopy(p)
    blind.capture(p)
    m=p['template_matches'][0]
    assert m['kind']==blind.KIND
    assert m['descriptor']['depth_mm']==pytest.approx(7.7)
    assert m['descriptor']['cone_face_tags']==[9,7]
    assert p['original_hole_matches']['H_001']['feature']['source']['conical_bottom']['included_angle_degrees']==pytest.approx(angle)
    for k in ('analysis','nx_feature_recognition','automatic_features','workbench_binding'):
        assert p[k]==evidence[k]
    assert blind.geometry(p,m)['depth']==pytest.approx(8.)
    resources=p['workbench_binding']['resources']
    table=resources['hole']
    candidate=drills.candidate(p,m,table)
    assert candidate['source']['line']==block
    assert candidate['row_lines']==list(range(block+8,block+11))
    q=p['process_lookup']=match.search(cfg,p,resources)
    drill,=bores.sequence(q)
    assert [(a['csv_sha256'],a['line'],a['row_sha256'])for a in drill['stages']]==[
        (table['sha256'],block+8+j,sig) for j,sig in enumerate(blind.GROUPS[table['sha256']][block][2])]
    assert bores.independent(p)
    drill['stages'][1]['csv_sha256']='0'*64
    assert not bores.independent(p)


@pytest.mark.parametrize('field',['depth','identity','angle','changed_axis','thread','opening','ambiguous','extra','coverage','foreign'])
def test_preserve_review_on_inconsistent_input(field):
    p=make_plan()
    m=p['template_matches'][0]
    if field=='depth':m['descriptor']['depth_mm']=7.7
    elif field=='identity':p['automatic_features']['features'][0]['hole_index']=0
    elif field=='angle':p['analysis']['faces'][6]['radius2']=math.pi/4
    elif field=='changed_axis':p['nx_feature_recognition']['regions'][0]['axis']='-Z'
    elif field=='thread':p['workbench_binding']['hole_intents']=[{'binding':'thread'}]
    elif field=='opening':p['analysis']['edges'][-2]['arc_geometry']['sweep_radians']-=.1
    elif field=='ambiguous':p['nx_feature_recognition']['features']*=2
    elif field=='extra':p['analysis']['faces'].append(dict(tag=80))
    elif field=='coverage':p['feature_coverage']['geometry_review']['remaining_faces']=[7]
    elif field=='foreign':m['source']=dict(m['source'],sha256='0'*64)
    before=deepcopy(p)
    blind.capture(p)
    assert p==before


@pytest.fixture(scope="module")
def net_through_plan():
    import xc_hole_matching as hm
    import xc_template_match as tm
    a=blank(8.)
    a['faces'].append(dict(tag=7,uf_type=16,edge_tags=[],sense=-1,uv_bounds=[0.,math.tau,0.,8.],
        radius=1.75,radius2=0.,direction=[0.,0.,1.],point=[0.,0.,4.],normal=[-1.,0.,0.],
        bounds=[-1.75,-1.75,0.,1.75,1.75,8.],color=129,attributes_complete=True,attributes={}))
    circle(a,8.,1.75,6,7)
    circle(a,0.,1.75,5,7)
    s=dict(face_tag=7,diameter=3.5,top_z=8.,bottom_z=0.,depth=8.)
    a['holes']=[dict(kind='through',termination='through',through=True,face_tags=[7],center=[0.,0.,8.],
        depth=8.,entry_z=8.,bottom_z=0.,entry_face_tags=[6],exit_face_tags=[5],bottom_face_tags=[],
        segments=[s],top_down_diameters_nonincreasing=True)]
    binding=dict(hole=ref('hole','installed::模圣零件-孔加工示范配置'),
        tool_library=ref('tool_library','installed::零件加工示范刀库'),frame=ref('frame','installed::模圣零件编程示范配置'))
    f=hm.feature_from_analysis(a,1)
    raw=hm.match_hole(f,source_profile=dict(binding['hole'],units='mm'),selection_policy='source_order')
    assert raw['status']=='matched' and raw['selected_block']['source']['line']==843
    values=dict(DEPTH=8.,DIAMETER_1=3.5,X_POSITION=0.,Y_POSITION=0.,Z_POSITION=8.,
                X_ORIENTATION_D=0.,Y_ORIENTATION_D=0.,Z_ORIENTATION_D=-1.)
    nx=dict(type='STEP1HOLE',mode='Parametric',parameters=dict(errors=[],values=values))
    h=dict(role='hole',feature_id='H_001',kind='through_bore',face_tags=[7],status='matched',
        source=binding['hole'],block_line=843,block=raw['selected_block']['name'],errors=[],threads=[],
        nx_features=[dict(face_tags=[7],observations=[nx])],rows=[tm._row(t) for t in raw['rows']],
        descriptor=dict(family=11,diameter_mm=3.5,depth_mm=8.,segments=1,axial_segments=[s],
                        shoulder_face_tags=[],seed_face_tags=[7],cone_face_tags=[]))
    top=dict(role='frame',feature_id='NX_6_',kind='top_region',face_tags=[6],status='unsupported',
        source=binding['frame'],rows=[],descriptor=dict(seed_face_tags=[6],side_face_tags=[],
        level_z_mm=8.,native_basis='planar_faces',native_types=['SURFACE_PLANAR_RECTANGULAR']))
    config=setup(a)
    config['setup_binding'].update(part_tag=200,body=dict(tag=201))
    config['automatic_sources']=deepcopy(binding)
    p=dict(analysis=a,config=config,template_matches=[h,top],original_hole_matches={'H_001':raw},
           workbench_binding=dict(resources=binding,hole_intents=[]))
    p['process_lookup']=match.search(cfg,p,binding)
    return p


def test_only_verified_through_plate_gets_net_reference(net_through_plan):
    p=net_through_plan
    hole,top=p['process_lookup']['items']
    assert top['level']=='REF' and top['state']=='reference' and not top['stages']
    assert hole['level']=='P1' and cycles.WARNING in hole['limits']
    assert [(t['csv_sha256'],t['line'],t['row_sha256']) for t in hole['stages']]==[
        (cycles.DEMO,851+j,key) for j,key in enumerate(cycles.PLAIN)]
    assert bores.independent(p)


@pytest.mark.parametrize('field',['stock','raw_blank','shape','library','face','wall','axis','rows','extra','thread','unresolved'])
def test_net_reference_is_strict(net_through_plan,field):
    p=deepcopy(net_through_plan)
    h,top=p['template_matches']
    b=p['workbench_binding']['resources']
    if field=='stock':p['config']['stock_side']=.01
    elif field=='raw_blank':p['config']['setup_binding']['blank']['offsets']['PositiveZ']=.01
    elif field=='shape':b['shape']=ref('shape','installed::外形加工-示范配置-吸盘')
    elif field=='library':p['config']['automatic_sources']['tool_library']['sha256']='0'*64
    elif field=='face':top['face_tags']=[5]
    elif field=='wall':p['analysis']['faces'][0]['bounds'][0]+=.1
    elif field=='axis':h['nx_features'][0]['observations'][0]['parameters']['values']['Z_ORIENTATION_D']=1.
    elif field=='rows':
        h['rows'][1]['row_sha256']='0'*64
        with pytest.raises(ValueError,match='852'):
            match.search(cfg,p,b)
        return
    elif field=='extra':p['analysis']['faces'].append(dict(p['analysis']['faces'][0],tag=8))
    elif field=='thread':p['workbench_binding']['hole_intents']=[{'binding':'thread'}]
    elif field=='unresolved':p['feature_coverage']=dict(geometry_review=dict(unresolved_ids=['H_001']))
    q=p['process_lookup']=match.search(cfg,p,b)
    assert q['counts']['REF']==0
    assert not bores.independent(p)
