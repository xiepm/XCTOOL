"""Offline five-stage projections with synthetic UF geometry and the shipped tables."""
from copy import deepcopy
import math
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/k) for k in ('src','runtime/xc','runtime/p08')]
import WorkbenchCsv as csv
import WorkbenchCsvBoreMill as bm
import WorkbenchCsvBores as bores
import WorkbenchCsvCycles as cycles
import WorkbenchCsvFrame as frame
import WorkbenchCsvTools as ct
import WorkbenchMatch as match
import WorkbenchRegionPlan as schedule
import WorkbenchXctool as xc
import xc_part_process_config as cfg


def reference(role,h):
    item=next(v for v in xc.choices(cfg,role) if v['sha256']==h)
    return dict(path=item['path'],sha256=h)


def stages(ref):
    rows=csv.validate_rows(ref,match.source_table('hole',ref),match.checked(ref))
    registry=csv.native_map()
    result=[]
    for line in range(508,513):
        row=rows[line];f=row['fields'];key=csv.native_key(row)
        result.append(dict(process_type=f['process_type'],template=key[0],subtype=key[1],tool=f['tool_name'],
                           csv_sha256=ref['sha256'],line=line,row_sha256=row['source']['row_sha256'],
                           native_sha256=registry[key]['sha256'],nx_builder=registry[key]['builder'],
                           nx_subtype=True,unique_tool=True,parameter_source=f))
    return result


def plate(h=bm.TABLES[0],depths=(20.,8.)):
    ref=reference('hole',h)
    library=reference('tool_library',bores.PAIRS[h][1])
    chain=stages(ref)
    a=dict(units='mm',bounds=[0.,0.,0.,72.,40.,24.],body_tag=22,part_tag=23,holes=[],faces=[],edges=[])
    nr=dict(status='ok',restored=True,threads=[],direction=[0.,0.,1.],features=[])
    top=6
    for i in range(6):
        axis=i//2
        n=[0.,0.,0.];n[axis]=1. if i%2 else -1.
        box=a['bounds'][:];box[axis if i%2 else axis+3]=box[axis+3 if i%2 else axis]
        a['faces'].append(dict(tag=i+1,uf_type=22,bounds=box,point=box[:3],normal=n,edge_tags=list(range(4))))
    rows=[dict(kind='exterior',state='reference',stages=[])]
    p=dict(analysis=a,nx_feature_recognition=nr,template_matches=[],original_hole_matches={},
           config=dict(stock_top=0.,stock_side=0.,stock_bottom=0.,mcs_origin=[0.]*3,
                       setup_binding=dict(mcs_origin=[0.]*3,blank=None)),
           workbench_binding=dict(resources=dict(hole=ref,tool_library=library)),
           process_lookup=dict(items=rows,tool_library=library))
    for i,depth in enumerate(depths,1):
        u=72.-22.*i;v=18.;z=24.;b=z-.3;j=z-depth
        tag=100*i;rim=tag+1;base=tag+2;upper=tag+3;lower=tag+4;lip=tag+5
        a['faces'][top-1]['edge_tags'].append(lip)
        for f,t,r,lo,hi,links in ((tag,16,6.,j,b,[upper,lower]),(rim,17,6.3,b,z,[lip,upper]),
                                  (base,22,6.,j,j,[lower])):
            a['faces'].append(dict(tag=f,uf_type=t,edge_tags=links,point=[u,v,hi],direction=[0.,0.,1.],
                bounds=[u-r,v-r,lo,u+r,v+r,hi],sense=-1,uv_bounds=[0.,math.tau],color=0,radius=r,
                normal=[0.,0.,1.] if f!=rim else [0.,0.,math.sin(math.pi/4)],radius2=math.pi/4,
                attributes={},attributes_complete=True))
        for e,pair,height,r in ((lip,[top,rim],z,6.3),(upper,[rim,tag],b,6.),(lower,[tag,base],j,6.)):
            arc=dict(center=[u,v,height],radius=r,axis=[0.,0.,1.],sweep_radians=math.tau)
            a['edges'].append(dict(tag=e,circular=True,body_tag=22,face_tags=pair,
                                    vertices=[[u+r,v,height]]*2,arc_geometry=arc))
        seg=dict(face_tag=tag,diameter=12.,depth=b-j,top_z=b,bottom_z=j)
        a['holes'].append(dict(kind='unknown',termination='unknown',through=False,face_tags=[tag],
                               segments=[seg],center=[u,v,b],depth=b-j,entry_z=b,bottom_z=j,
                               entry_face_tags=[],exit_face_tags=[],bottom_face_tags=[base]))
        values=dict(DEPTH=depth,DEPTH_1=depth,DIAMETER_1=12.,X_POSITION=u,Y_POSITION=v,Z_POSITION=z,
                    X_ORIENTATION_D=0.,Y_ORIENTATION_D=0.,Z_ORIENTATION_D=-1.)
        obs=dict(mode='Parametric',type='STEP1POCKET',parameters=dict(values=values,errors=[]))
        nr['features'].append(dict(face_tags=[tag,rim,base],observations=[obs]))
        dims=dict(family=15,segments=1,diameter_mm=12.,depth_mm=b-j,axial_segments=[seg],
                  shoulder_face_tags=[],seed_face_tags=[tag],cone_face_tags=[rim])
        fid='H_%03d'%i
        rows.append(dict(kind='blind_bore',feature_id=fid,dimensions=dims,level='P1',state='csv',
                         base_status='unknown',face_tags=[tag,rim,base],thread_data=[],source=dict(ref,line=500),
                         stages=deepcopy(chain),name='精孔D12盲铣',limits=[bm.NOTICE]))
        p['template_matches'].append(dict(feature_id=fid,source=ref,threads=[],descriptor=dims,
                                          face_tags=[tag,rim,base]))
    for i,r in enumerate(rows[1:],1):
        feat,_,_=bm.prove(p,i)
        p['original_hole_matches'][r['feature_id']]=bm.matches(feat,ref)
    frames=frame.ordered(p)
    lib=ct.Library(library)
    sources={bm.uid(op):lib.read(op['tool']) for op in chain}
    segments={r['feature_id']:cycles.segment(p,r) for r in frames}
    return p,frames,sources,segments


@pytest.mark.parametrize('h',bm.TABLES)
def test_six_tables_use_active_parameters_and_geometry_order(h):
    p,frames,sources,segments=plate(h)
    assert schedule.bore_milling(p) and not schedule.three_step_drilling(frames)
    pre=schedule.standalone_bore_milling(None,p,frames,sources,segments)
    assert pre['allowed'] and pre['simulation_only'] and not pre['production_release']
    records=[it['record'] for it in pre['items']]
    assert [r['name'] for r in records]==['CV_%02d_%02d'%(i,j) for i in (1,2) for j in range(1,6)]
    assert [r['feature_id'] for r in frames]==['H_002','H_001']
    for i,depth in enumerate((8.,20.)):
        group=records[5*i:5*i+5]
        assert [r['kind'] for r in group]==['spot','drill','flat','flat','chamfer']
        assert [r['tool_id'] for r in group]==[bm.uid(s) for s in frames[i]['stages']]
        assert [r['depth'] for r in group]==[1.5,depth,depth,depth,2.]
        assert all(r['hole_diameter']==12. for r in group)
        assert [r.get('stepdown') for r in group]==[None,None,.5,8.,None]
        assert [r.get('wall_stock') for r in group]==[None,None,.1,0.,-.3]
        assert [r.get('floor_stock') for r in group]==[None,None,0.,0.,0.]
        assert [r.get('peck_mm') for r in group]==[None,1.5 if h in bm.STEEL else 3.,None,None,None]
        assert group[1]['point_angle']==pytest.approx(120.)
        assert group[2]['axial_mode']=='AxialDistance' and group[3]['axial_mode']=='AxialStepover'
        assert group[2]['helix_diameter']==pytest.approx(5.8)
        assert group[2]['ramp_deg']==pytest.approx(math.degrees(math.atan(.5/(math.pi*5.8))))
        assert 'ramp_deg' not in group[3] and 'helix_diameter' not in group[3]
        assert group[0].get('point_angle')==(90. if h in bm.STEEL else None)
        assert all('point_angle' not in r for r in group[2:])


@pytest.fixture(scope='module')
def sample():
    return plate()


@pytest.mark.parametrize('case',['stock','blank','units','offset','intent','thread','through',
                                'mismatch','extra','missing','mixed','equivalent','builder','csv','native'])
def test_incomplete_or_unverified_plate_rejected(sample,case):
    p,frames,sources,segments=deepcopy(sample)
    r=frames[0]
    if case=='stock':p['config']['stock_top']=.1
    elif case=='blank':p['config']['setup_binding']['blank']=dict(kind='body')
    elif case=='units':p['analysis']['units']='inch'
    elif case=='offset':p['config']['mcs_origin'][0]=1.
    elif case=='intent':p['workbench_binding']['hole_intents']=['M12']
    elif case=='thread':r['thread_data'].append('M12')
    elif case=='through':p['analysis']['holes'][0]['through']=True
    elif case=='mismatch':p['nx_feature_recognition']['features'][0]['observations'][0]['parameters']['values']['DEPTH']=18.
    elif case=='extra':p['process_lookup']['items'].append(deepcopy(r))
    elif case=='missing':r['stages'].pop()
    elif case=='mixed':r['stages'][2:4]=reversed(r['stages'][2:4])
    elif case=='equivalent':r['stages'][0]['equivalent']={'target':'D6'}
    elif case=='builder':r['stages'][2]['nx_builder']='PointToPointBuilder'
    elif case=='csv':r['stages'][1]['row_sha256']='0'*64
    elif case=='native':r['stages'][3]['native_sha256']='0'*64
    assert not schedule.bore_milling(p)
    with pytest.raises(ValueError,match='五道'):
        schedule.standalone_bore_milling(None,p,frames,sources,segments)


@pytest.mark.parametrize('case',['sequence','segment','stock','peck','rim','short','uid','missing','point'])
def test_cannot_reuse_stale_bindings(sample,case):
    p,frames,sources,segments=deepcopy(sample)
    r=frames[0];steps=r['stages'];pilot=bm.uid(steps[1])
    if case=='sequence':frames.reverse()
    elif case=='segment':segments[r['feature_id']]['depth']-=.3
    elif case=='stock':steps[2]['parameter_source']['side_stock']='0'
    elif case=='peck':steps[1]['parameter_source']['depth_per_cut']='6'
    elif case=='rim':steps[4]['parameter_source']['bottom_offset']='3'
    elif case=='short':sources[bm.uid(steps[2])]['dimensions_mm']['FL']=5.
    elif case=='uid':sources[pilot]['selected_id']='other'
    elif case=='missing':del sources[pilot]
    elif case=='point':sources[pilot]['fields']['230']['value']=118.
    with pytest.raises(ValueError):
        schedule.standalone_bore_milling(None,p,frames,sources,segments)


def test_existing_machine_limits_still_block(sample,tmp_path):
    p,frames,sources,segments=deepcopy(sample)
    p['config']['rpm_max']=1000.
    pre=schedule.standalone_bore_milling(None,p,frames,sources,segments)
    assert not pre['allowed'] and pre['errors'] and not pre['production_release']
    with pytest.raises(ValueError,match='拒绝生成'):schedule.seal(pre,tmp_path,{})


def test_three_step_eligibility_remains_separate():
    rows=[dict(stages=[dict(process_type=k,nx_builder='PointToPointBuilder') for k in ('11','12','17')])]
    assert schedule.three_step_drilling(rows)
    assert not schedule.bore_milling(dict(process_lookup=dict(items=rows)))
    rows[0]['stages'][-1]['process_type']='18'
    assert not schedule.three_step_drilling(rows)
