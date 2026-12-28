"""Channel fillets use an independent side rough + finish pair only when provable."""
import json
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/k) for k in ('src','runtime/xc','runtime/p08','tests')]
import WorkbenchChannel as ch
import WorkbenchIndexed as ix
import WorkbenchP4 as p4
import WorkbenchPreflight as pf


def case(radius=5.,reserve=.2,model='5'):
    ref=dict(path=str(next((ROOT/'runtime/installed').rglob('XCWB_V9_Complex.ms'))),sha256=ch.catalog.V9)
    blank=dict(bounds=[-66.,-1.,-10.,66.,21.,11.],kind='auto_block')
    cfg=dict(setup_binding=dict(blank=blank),finish_allowance=reserve,stock_top=1.,stock_side=1.,
             spindle_rpm=3000.,cut_feed=600.,approach_feed=150.,retract_feed=600.,
             depth_per_cut=1.,stepover=4.,tolerance=.01)
    faces=[dict(tag=k,uf_type=16,direction=[0.,sign,0.],sense=-1,radius=radius,
               bounds=[x,0.,0.,x+radius,20.,radius]) for k,sign,x in [(3,1.,-10.),(4,-1.,10.)]]
    faces.extend([dict(tag=1,uf_type=22,normal=ix.Z,bounds=[-65.,0.,10.,65.,20.,10.]),
                  dict(tag=2,uf_type=22,normal=[0.,-1.,0.],bounds=[-65.,0.,-10.,65.,0.,10.]),
                  dict(tag=5,uf_type=22,normal=ix.Z,bounds=[-10.+radius,0.,0.,10.,20.,0.])])
    slot=dict(feature_id='slot',kind='filleted_slot',face_tags=[3,4,5],dimensions=dict(
              native_basis='horizontal_bottom_cylinder',seed_face_tags=[5],side_face_tags=[3,4],
              bottom_radius_mm=radius,depth_mm=10.))
    port=dict(feature_id='port',label='相交通孔',kind='interrupted_through_bore',face_tags=[100],dimensions=dict(
              native_basis='nx_directional_bore',diameter_mm=6.,access_axis=[0,1,0],entry_face_tag=6,exit_face_tag=7,
              depth_mm=20.,nx_envelope_mm=20.))
    step=dict(feature_id='step',label='纵向深孔',kind='indexed_stepped_bore',face_tags=[101],dimensions=dict(
              native_basis='nx_directional_bore',access_axis=[-1,0,0],depth_mm=100.,nx_envelope_mm=100.,
              diameter_mm=8.8,second_diameter_mm=8.,shoulder_depth_mm=21.,second_start_mm=23.,
              crossing_face_tags=[100],bottom_face_tags=[105],cone_face_tags=[106]))
    items=[slot,port,step]
    r=dict(analysis=dict(units='mm',bounds=[-65.,0.,-10.,65.,20.,10.],faces=faces),config=cfg,
           process_lookup=dict(tool_library=ref,context=dict(machine=model,allow_flip=True),items=items))
    return r,items,{f['tag']:f for f in faces}


@pytest.fixture(autouse=True)
def exclude_drilling(monkeypatch):
    # Bore binding has independent tests. Use real V9 tools and station planning.
    monkeypatch.setattr(ix,'hole_jobs',lambda *a:[])


@pytest.mark.parametrize('model',['3','4A','4B','4C','5'])
def test_separate_back_and_side(model):
    r,items,faces=case(model=model)
    job=ix.channel(r,items,faces)
    pair=job['channel_pair']
    assert (pair['travel_mm'],pair['min_radius_mm'],pair['rough'],pair['finish'])==(22.,5.,'D8-粗','D6-精')
    frames=[f for f in job['fixtures'] if f['axis'][1]]
    assert [f['axis'] for f in frames]==[(0,-1,0),(0,1,0)]
    assert all(f['support']==f['axis'] for f in frames)
    assert len(set(f['station'] for f in frames))==2 and not job.get('web')
    r['process_lookup']['context']['allow_flip']=False
    assert ix.channel(r,items,faces) is None


@pytest.mark.parametrize('radius,rough,ae',[(5.,'D8-粗',3.2),(4.2,'D6-粗',2.4),(4.,'D6-粗',2.4)])
def test_preview_schedule_and_mill_parameters(radius,rough,ae):
    r,items,faces=case(radius)
    job=ix.channel(r,items,faces)
    groups={}
    pre=pf.candidate_check(None,r,job,chain=[],preview=groups)
    assert pre['allowed'] and pre['simulation_only'] and not pre['production_release']
    candidate={q['record']['name']:q['record'] for q in pre['items']}
    assert list(candidate)==['SRC_FRONT','SRC_BACK',*ch.PASSES]
    rows=pf.candidate_rows(groups,pre)[ch.SIDE]
    assert [key for key,_ in rows]==['SIDEROUGH（侧面开粗）','SIDEFINE（侧面精修）']
    assert all('mill_contour/CAVITY_MILL' in detail for _,detail in rows)
    assert [q[0] for q in ix.preview(job,ch.SIDE)][:2]==['SideRough（侧面开粗）','SideFine（侧面精修）']
    assert candidate['ROUGH_SIDE']['stepover']==pytest.approx(ae)
    assert candidate['FINISH_SIDE']['stepover']==pytest.approx(2.4)
    assert [candidate[k]['stepdown'] for k in ch.PASSES]==[1.,1.]
    assert [candidate[k]['feed'] for k in ch.PASSES]==[600.,600.]
    assert [candidate[k]['allowance'] for k in ch.PASSES]==[.2,0.]
    assert candidate['ROUGH_SIDE']['tool_id']!=candidate['FINISH_SIDE']['tool_id']
    tools=ch.verified_tools(r,job,p4.mills(r['process_lookup']['tool_library']))
    assert [t['name'] for t in tools]==['D6-精',rough]
    order=[]
    job['initial_faces']=[2,3]
    def mill(name,key):
        order.append(name)
        tool=next(t for t in tools if t['name']==key)
        row=dict(axis=ch.SIDE,face_tags=[])
        ev={}
        ch.apply(job,name,tool,row,ev)
        assert row['index_links']
        if name=='ROUGH_SIDE':
            assert ev['rough_allowance_mm']==row['allowance']==.2 and not row.get('ipw_rest')
        else:
            assert row['ipw_rest'] and 'allowance' not in row
    ix.regions(job,ch.SIDE,mill,lambda:order.append('IPW'))
    assert order==['ROUGH_SIDE','IPW','FINISH_SIDE'] and job['initial_faces']==[2,3]
    for item in (items[0],dict(kind='exterior_inclined_plane')):
        assert ix.links(job,item,order)==list(ch.PASSES)
        assert ix.links(job,item,['ROUGH_SIDE'])==['ROUGH_SIDE']
        assert ix.links(job,item,['SRC_SIDE'])==[]


def test_smaller_user_cuts_and_feed_are_not_increased():
    r,items,faces=case()
    r['config'].update(cut_feed=270.,stepover=1.,depth_per_cut=.4)
    job=ix.channel(r,items,faces)
    report=pf.plan(r,json.loads(json.dumps(job)),chain=[])
    for i in report['items']:
        rec=i['record']
        assert (rec['feed'],rec['stepover'],rec['stepdown'])==(270.,1.,.4)


@pytest.mark.parametrize('radius,reserve',[(3.,.1),(3.2,.2),(3.200001,.2),(5.,.06),(5.,0.),(5.,-.1),(5.,.51),(5.,float('nan'))])
def test_strict_radius_and_probe_thresholds(radius,reserve):
    with pytest.raises(ValueError):
        ix.channel(*case(radius,reserve))


@pytest.mark.parametrize('fault',['support','radius','selected','feed','sense','axis','travel','id','depth'])
def test_reject_drift_before_nx_creation(fault):
    r,items,faces=case()
    job=ix.channel(r,items,faces)
    if fault=='support':job['fixtures'][-1]['support']=ix.Z
    if fault=='radius':faces[3]['radius']=4.
    if fault=='selected':job['channel_pair']['rough']='D6-粗'
    if fault=='feed':r['config']['cut_feed']=0.
    if fault=='depth':r['config']['depth_per_cut']=-1.
    if fault=='sense':faces[4]['sense']=1
    if fault=='axis':faces[3]['direction']=[1,0,0]
    if fault=='travel':r['config']['setup_binding']['blank']['bounds'][4]=60.
    if fault=='id':job['channel_pair']['rough_id']=job['channel_pair']['finish_id']
    with pytest.raises(ValueError):pf.candidate_check(None,r,job,chain=[])


def test_unproven_old_job_is_not_relabelled():
    r,items,faces=case()
    del items[0]['dimensions']['side_face_tags']
    job=ix.channel(r,items,faces)
    assert 'channel_pair' not in job
    order=[]
    ix.regions(job,ch.SIDE,lambda k,t:order.append((k,t)),lambda:pytest.fail('unexpected checkpoint'))
    assert order==[('SRC_SIDE','D6-精')]
    assert ix.links(job,items[0],['SRC_SIDE'])==['SRC_SIDE']


def end_case(model='5',sign=1):
    r,items,faces=case(model=model)
    items[-1]['dimensions']['access_axis']=[-sign,0,0]
    x=65.*sign
    plane=dict(tag=8,uf_type=22,normal=[sign,0,0],bounds=[x,0.,-10.,x,20.,10.])
    faces[8]=plane
    r['analysis']['faces'].append(plane)
    for tag,y in ((110,4.),(111,16.)):
        items.append(dict(feature_id='end%d'%tag,kind='indexed_cone_bore',face_tags=[tag],
                          dimensions=dict(native_basis='nx_directional_bore',access_axis=[sign,0,0],
                                          entry_face_tag=8,entry_center_mm=[x,y,0.],diameter_mm=5.,
                                          depth_mm=16.5,nx_envelope_mm=16.5,crossing_face_tags=[])))
    return r,items,faces


@pytest.mark.parametrize('model',['3','4A','4B','4C','5'])
@pytest.mark.parametrize('sign',[1,-1])
def test_finish_entry_plane_before_independent_end_drills(model,sign):
    r,items,faces=end_case(model,sign)
    job=ix.channel(r,items,faces)
    end=(sign,0,0)
    main=(-sign,0,0)
    assert ch.end_drilling(job,faces,r['analysis']['bounds'])==end
    assert job['axes']==[ix.Z,main,job['rear'],ch.SIDE,end]
    assert end in job['separate']
    side_frame,end_frame=job['fixtures'][-2:]
    assert side_frame['axis']==ch.SIDE and side_frame['station']<end_frame['station']
    assert end_frame['axis']==end_frame['support']==end
    assert ix.placements(r['process_lookup']['context'],job['axes'],job['separate'])==job['fixtures']
    r['process_lookup']['context']['allow_flip']=False
    assert ix.channel(r,items,faces) is None


@pytest.mark.parametrize('fault',['crossing','absent','intersecting','inset','normal','nonplanar','missing','legacy'])
def test_unproven_end_group_stays_before_transverse_drills(fault):
    r,items,faces=end_case()
    # A single unproven member must prevent delaying the whole station.
    d=items[-1]['dimensions']
    if fault=='crossing':d['crossing_face_tags']=[100]
    if fault=='absent':del d['crossing_face_tags']
    if fault=='intersecting':items[-1]['kind']='intersecting_cone_bore'
    if fault=='inset':faces[8]['bounds'][0]=faces[8]['bounds'][3]=64.
    if fault=='normal':faces[8]['normal']=[-1,0,0]
    if fault=='nonplanar':faces[8]['uf_type']=16
    if fault=='missing':d['entry_face_tag']=999
    if fault=='legacy':del items[0]['dimensions']['side_face_tags']
    job=ix.channel(r,items,faces)
    assert ch.end_drilling(job,faces,r['analysis']['bounds']) is None
    assert job['axes']==[ix.Z,(-1,0,0),(1,0,0),job['rear'],ch.SIDE]
    assert (1,0,0) not in job['separate']
