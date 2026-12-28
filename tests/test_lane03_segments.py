"""P2 round 5. Check compound bores before preview, receipt use and refinement."""
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import sys

import pytest

import Lane03Coupons as coupons
import WorkbenchCoverage as coverage
import WorkbenchFeatureMap as fmap
import xc_feature_coverage as fc
import xc_hole_strategy as strategy
import xc_multiview as mv
import xc_nx_classification as classify
import xc_nx_features as fbm
import xc_template_match as tm
from xc_nx_regions import Body
from test_lane03_oblique import selectors, stack


REF = dict(path='synthetic.csv',sha256='a'*64)
LIMITS = ((2,2),(3,5),(7,12))
BORES={'coaxial':[(0.,12.),(0.,8.),(0.,5.)],
       'eccentric':[(0.,12.),(1.,8.),(0.,5.)],
       'reverse':[(0.,12.),(0.,5.),(0.,8.)]}


def prepare_bores(folder):
    """Controller inputs only. Keep actual NX observations separate from the synthetic fixtures."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2,gp_Dir,gp_Pnt
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Writer,STEPControl_AsIs
    folder.mkdir(exist_ok=False)
    for name,sequence in BORES.items():
        path=folder/(name+'.step')
        solid=BRepPrimAPI_MakeBox(gp_Pnt(-10,-10,0),gp_Pnt(10,10,12)).Shape()
        for (x,diameter),lo,hi in zip(sequence,(10,7,-1),(13,10,7)):
            axis=gp_Ax2(gp_Pnt(x,0,lo),gp_Dir(0,0,1))
            cut=BRepAlgoAPI_Cut(solid,BRepPrimAPI_MakeCylinder(axis,diameter/2,hi-lo).Shape())
            coupons.require(cut.IsDone(),'Bore cut failed')
            solid=cut.Shape()
        writer=STEPControl_Writer()
        coupons.require(writer.Transfer(solid,STEPControl_AsIs)==IFSelect_RetDone,'STEP transfer failed')
        coupons.require(writer.Write(str(path))==IFSelect_RetDone,'STEP write failed')
        read_bore(path)
        print(name,coupons.digest(path))


def read_bore(path):
    """Verify the ordered cylinders by their own analytic surfaces after STEP reimport."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    solid=coupons.step_solid(path)
    snap=coupons.occt_snapshot(solid)
    faces=coupons.shape_map(solid,TopAbs_FACE)
    walls=sorted((f for f in snap['faces'] if f['uf_type']==16),key=lambda f:-f['bounds'][5])
    coupons.require(len(walls)==3 and coupons.close(snap['bounds'],[-10,-10,0,10,10,12]),'Wrong coupon')
    volume=20*20*12
    for f,(x,diameter),lo,hi in zip(walls,BORES[path.stem],(10,7,0),(12,10,7)):
        surface=BRepAdaptor_Surface(TopoDS.Face_s(faces.FindKey(f['tag'])))
        f['point']=list(surface.Cylinder().Location().Coord())
        coupons.require(f['sense']==-1 and coupons.close(list(map(abs,f['direction'])),[0,0,1])
                        and coupons.close([*f['point'][:2],2*f['radius'],*f['bounds'][2::3]],
                                          [x,0,diameter,lo,hi]),'Wrong cylindrical stage')
        volume-=math.pi*(diameter/2)**2*(hi-lo)
    coupons.require(math.isclose(snap['volume'],volume,abs_tol=1.e-5),'Wrong volume')
    return walls


def table(limits=LIMITS):
    source=selectors(limits)
    block,=source['blocks']
    block.update(id='B',name='test')
    for line,rule in enumerate(block['segments'],2):
        rule.update(line=line)
    rows=[dict(id='R'+str(k),block_id='B',source=dict(line=4+k),
               fields=dict(name='preview',template='',subtype='',tool_name='',
                           process_type='1',hole_segment=str(k))) for k in (1,2,3)]
    return dict(source,version=4,rows=rows)


def axial():
    p=stack()
    it,=p['template_matches']
    it.update(rows=[],block=None,execution_ready=False,threads=[],source=dict(REF))
    h,=p['analysis']['holes']
    h.update(center=[0,0,12],entry_z=12,bottom_z=0,depth=12,through=True,
             termination='through',top_down_diameters_nonincreasing=True)
    values=dict(DIAMETER_1=12.,DIAMETER_2=8.,DIAMETER_3=5.,DEPTH=12.,
                DEPTH_1=2.,DEPTH_2=5.,DEPTH_3=12.,X_POSITION=0.,Y_POSITION=0.,Z_POSITION=12.,
                X_ORIENTATION_D=0.,Y_ORIENTATION_D=0.,Z_ORIENTATION_D=-1.)
    group=dict(face_tags=list(it['face_tags']),observations=[
        dict(mode='Parametric',type='STEP3HOLE',parameters=dict(values=values,errors=[]))])
    it['nx_features']=[group]
    native=dict(status='ok',restored=True,direction=[0,0,1],features=[
        dict(deepcopy(group),feature_id='whole',link='exact')],
        regions=[dict(axis='+Z',link='exact',feature_ids=['whole'],types=['STEP3HOLE'],
                      face_tags=list(it['face_tags']))],
        face_inventory=dict(unexplained=[],other_direction_only=[]))
    p['nx_feature_recognition']=native
    return p,it


def preview(monkeypatch,it,source):
    def load(path,*,expected_sha256,interpretation_units):
        assert (path,expected_sha256,interpretation_units)==(REF['path'],REF['sha256'],'mm')
        return source
    monkeypatch.setattr(tm.holes,'load_hole_table',load)
    tm.resolve_native_holes([it],REF)


def layer_for(p,source):
    return fc.build(p['analysis'],p['template_matches'],p['nx_feature_recognition'],{},source,tm)


def refine(p,layer):
    classify.refine(p['analysis'],p['template_matches'],p['nx_feature_recognition'],layer,tm)
    return layer['geometry_review']


def test_three_stage_is_a_dimension_preview_only(monkeypatch):
    p,it=axial()
    source=table()
    preview(monkeypatch,it,source)
    assert it['status']=='dimension_candidate' and it['execution_ready'] is False
    assert [r['segment_face_tag'] for r in it['rows']]==[1,2,3]
    layer=layer_for(p,source)
    assert layer['items'][0]['reason']=='dimension_candidate'
    assert refine(p,layer)['classified_records']==1
    assert not fmap.build(p)['questions']


def test_reimported_cylinders_against_a_fixed_coaxial_claim(tmp_path,monkeypatch):
    folder=tmp_path/'three_stage'
    prepare_bores(folder)
    for name in BORES:
        p,it=axial()
        source=table()
        preview(monkeypatch,it,source)
        # Feed only measured geometry into the synthetic topology. OCCT
        # enumeration must never be compared to or copied over NX tags.
        for dst,wall in zip(p['analysis']['faces'],read_bore(folder/(name+'.step'))):
            dst.update({k:wall[k] for k in ('point','radius','bounds','sense','direction')})
        issues=[] if name=='coaxial' else ['whole']
        assert fmap.build(p)['questions']==issues
        assert refine(p,layer_for(p,source))['unresolved_ids']==issues
        mv.supplement(Body(p['analysis']),p['nx_feature_recognition'],[it],{},None)
        assert bool(it['rows'])==(name=='coaxial')


@pytest.mark.parametrize('second,third,expected',[
    ('3,5','7,12','dimension_candidate'),('3,3','12,12','segment_depth'),
    ('5,5','12,12','conditional')])
def test_real_v4_parser_link_and_roundtrip(tmp_path,second,third,expected):
    """Minimal synthetic CSV goes through the actual parser and exact NX group linker."""
    path=tmp_path/'source.csv'
    lines=['version=4','[MSHOLE],test,13','12,12,2,2,0,,','8,8,'+second+',0,,',
           '5,5,'+third+',0,,','#'+','.join(strategy.HEADER22)]
    for i in range(1,4):
        lines.append(','.join(['test','template','operation','1',str(i)]+['']*17))
    raw=('\r\n'.join(lines)+'\r\n').encode('gb18030')
    path.write_bytes(raw)
    ref=dict(path=str(path),sha256=hashlib.sha256(raw).hexdigest())
    source=strategy.load_hole_table(path,expected_sha256=ref['sha256'],interpretation_units='mm')
    p,_=axial()
    a=p['analysis']
    h,=a['holes']
    h['kind']='stepped_through'
    g=dict(extensions=dict(horizontal_regions=[]),features=[
        dict(id='whole',kind='stepped_through_bore',hole_index=1,hole=deepcopy(h),
             width_mm=5,depth_mm=12,seed_face_tags=list(h['face_tags']))])
    items,_,original=tm.evaluate(a,g,dict(hole=ref),{})
    assert original['whole']['status']=='unsupported' and not original['whole']['rows']
    p['template_matches']=items
    report=fbm.link(p['nx_feature_recognition'],items)
    tm.resolve_native_holes(items,ref)
    mv.supplement(Body(a),report,items,{},None)
    restored=json.loads(json.dumps(p))
    current=layer_for(restored,source)
    assert current['items'][0]['reason']==expected
    assert refine(restored,current)['classified_records']==1
    assert not fmap.build(restored)['questions']
    if expected=='dimension_candidate':
        assert [r['line'] for r in items[0]['rows']]==[7,8,9]
        assert [r['row_sha256'] for r in items[0]['rows']]==[
            hashlib.sha256(l.encode('gb18030')).hexdigest() for l in lines[6:]]
    else:
        assert not items[0]['rows']
    assert not items[0].get('execution_ready')
    path.write_bytes(raw+b'\r\n')
    with pytest.raises(strategy.HoleStrategyError,match='source_sha256_mismatch'):
        tm.resolve_native_holes(items,ref)
    assert not items[0].get('rows') and not items[0].get('dimension_options')


@pytest.mark.parametrize('fault',['depth','diameter','selector','row','version','extra_candidate'])
def test_changed_table_cannot_reuse_candidate_without_losing_the_geometry(monkeypatch,fault):
    p,it=axial()
    source=table()
    preview(monkeypatch,it,source)
    assert it['status']=='dimension_candidate'
    rule=source['blocks'][0]['segments'][1]
    if fault=='depth':rule['depth_range']=[3,3]
    if fault=='diameter':rule['diameter_range']=[4,4]
    if fault=='selector':rule['color']=7
    if fault=='row':source['rows'][0]['fields']['hole_segment']='2'
    if fault=='version':source['version']=3
    if fault=='extra_candidate':source['blocks'].append(deepcopy(source['blocks'][0]))
    current=layer_for(p,source)
    assert current['items'][0]['reason']=='review'
    assert refine(p,current)['classified_records']==1


def test_preview_cannot_mix_individual_and_cumulative_depth(monkeypatch):
    p,it=axial()
    source=table(((2,2),(3,3),(12,12)))
    preview(monkeypatch,it,source)
    assert not it.get('dimension_options') and not it.get('rows')
    layer=layer_for(p,source)
    assert layer['items'][0]['reason']=='segment_depth'
    # A CSV miss does not erase a coherent physical feature.
    assert refine(p,layer)['classified_records']==1


@pytest.mark.parametrize('fault',[
    'wrong_summary','reverse_axis','nx_radius','conflicting_axis','stale_seed',
    'duplicate_group','conflicting_modes','empty_parameters','nx_error','partial_observation',
    'segment_radius','nonfinite','native_mixed_depth','wrong_entry','inverted_segment',
    'bool_tag','off_center','tilted_segment','reverse_segment','duplicate_wall','duplicate_shoulder',
    'extra_face','opposite_view','stale_depth','wrong_total','reverse_diameters','misordered_diameters'])
def test_consensus_before_preview_and_refinement(monkeypatch,fault):
    p,it=axial()
    source=table()
    d=it['descriptor']
    values=it['nx_features'][0]['observations'][0]['parameters']['values']
    if fault=='wrong_summary':d['diameter_mm']=12
    if fault=='reverse_axis':values['Z_ORIENTATION_D']=1.
    if fault=='nx_radius':values['DIAMETER_2']=4.
    if fault=='conflicting_axis':d['access_axis']=[1.,0.,0.]
    if fault=='stale_seed':d['seed_face_tags'].reverse()
    g=it['nx_features'][0]
    obs=g['observations'][0]
    mid=d['axial_segments'][1]
    if fault=='duplicate_group':it['nx_features'].append(deepcopy(g))
    if fault=='conflicting_modes':g['observations'].append(dict(obs,type='STEP2POCKET'))
    if fault=='empty_parameters':del obs['parameters']
    if fault=='nx_error':obs['parameters']['errors']=['DEPTH_2']
    if fault=='partial_observation':g['face_tags'].pop()
    if fault=='segment_radius':mid['diameter_mm']=4
    if fault=='nonfinite':values['DIAMETER_1']=float('nan')
    if fault=='native_mixed_depth':values['DEPTH_3']=7
    if fault=='wrong_entry':d['entry_center_mm']=[.2,0,12]
    if fault=='inverted_segment':mid.update(top_z=7,bottom_z=10)
    if fault=='bool_tag':it['face_tags'][0]=True
    if fault=='off_center':mid['center']=[1,0,10]
    if fault=='tilted_segment':mid['direction']=[1,0,0]
    if fault=='reverse_segment':mid['access_axis']=[0,0,-1]
    if fault=='duplicate_wall':mid['face_tag']=1
    if fault=='duplicate_shoulder':d['shoulder_face_tags']=[4,4]
    if fault=='extra_face':it['face_tags'].append(6)
    if fault=='opposite_view':d['observed_axes']=[[0,0,1],[0,0,-1]]
    if fault=='stale_depth':mid['depth']=4
    if fault=='wrong_total':d['depth_mm']=7
    if fault=='reverse_diameters':
        for n,(s,diam) in enumerate(zip(d['axial_segments'],[12,5,8]),1):
            s['diameter']=values['DIAMETER_'+str(n)]=diam
            source['blocks'][0]['segments'][n-1]['diameter_range']=[diam,diam]
    if fault=='misordered_diameters':values.update(DIAMETER_1=5,DIAMETER_3=12)
    preview(monkeypatch,it,source)
    assert not it.get('dimension_options') and not it.get('rows')
    assert fmap.build(p)['questions']==['whole']
    layer=layer_for(p,source)
    assert refine(p,layer)['unresolved_ids']==['whole']
    row,=layer['items']
    assert row['entity'] is None and row['reason']=='review' and not row['nx_types']


@pytest.mark.parametrize('fault',['different_axis','shifted_origin','bad_height','bad_depth','wrong_normal',
                                  'reverse_source','through_mismatch','wrong_NX_axis','missing_raw','missing_center',
                                  'whole_diameter','raw_radius','unrestored','wrong_setup','wrong_link',
                                  'row_id','missing_segment','stale_filter','mixed_limits','falsely_ready'])
def test_current_body_and_original_scan_take_priority_over_cached_preview(monkeypatch,fault):
    p,it=axial()
    source=table()
    preview(monkeypatch,it,source)
    layer=layer_for(p,source)
    assert refine(p,layer)['classified_records']==1
    p['face_review']['coverage']=fmap.build(p)
    info=dict(part_tag=9,body_tag=10)
    assert 'whole' in coverage._geometry(p,info)[1]
    a=p['analysis']
    nr=p['nx_feature_recognition']
    raw=nr['features'][0]['observations'][0]['parameters']['values']
    if fault=='different_axis':a['faces'][1]['point'][0]=.1
    if fault=='shifted_origin':a['holes'][0]['center'][1]=.1
    if fault=='bad_height':a['holes'][0]['entry_z']=13
    if fault=='bad_depth':a['holes'][0]['depth']=7
    if fault=='wrong_normal':a['faces'][4]['normal']=[0,0,-1]
    if fault=='reverse_source':a['holes'][0]['top_down_diameters_nonincreasing']=False
    if fault=='through_mismatch':a['holes'][0]['through']=False
    if fault=='wrong_NX_axis':raw['X_POSITION']=.5
    if fault=='missing_raw':del nr['features']
    if fault=='missing_center':del a['holes'][0]['center']
    if fault=='whole_diameter':it['descriptor']['diameter_mm']=12
    if fault=='raw_radius':raw['DIAMETER_2']=4
    if fault=='unrestored':nr['restored']=False
    if fault=='wrong_setup':nr['direction']=[0,0,-1]
    if fault=='wrong_link':nr['features'][0]['feature_id']='other'
    if fault=='row_id':it['rows'][2]['segment_face_tag']=2
    if fault=='missing_segment':del it['rows'][1]['segment_face_tag']
    if fault=='stale_filter':it['segment_filters'][0]['diameter_mm']=6
    if fault=='mixed_limits':
        it['segment_filters'][1]['range_mm']=[3,3]
        it['segment_filters'][2]['range_mm']=[12,12]
    if fault=='falsely_ready':it['execution_ready']=True
    before=deepcopy(p)
    assert fmap.build(p)['questions']==['whole']
    assert not coverage.audit(p,{},info)['available']
    assert refine(p,layer)['unresolved_ids']==['whole']
    assert layer['items'][0]['segment_checks'] is None
    assert p==before
    # At the end of live recognition the UF snapshot is available to
    # supplement. Only the derived rows can be withdrawn in this pass.
    monkeypatch.setattr(mv,'candidates',lambda *args: [])
    mv.supplement(Body(a),nr,[it],{},None)
    assert not it.get('rows') and not it.get('dimension_options') and it['execution_ready'] is False
    assert it['nx_features']==before['template_matches'][0]['nx_features']
    assert nr==before['nx_feature_recognition']


@pytest.mark.parametrize('limits,reason',[
    (((2,2),(3,3),(7,7)),'conditional'),
    (((2,2),(5,5),(12,12)),'conditional'),
    (((2,2),(5,5),(7,7)),'segment_depth'),
    (((2,2),(3,3),(12,12)),'segment_depth'),
    (LIMITS,'dimension_candidate')])
def test_depth_mode_is_global_and_csv_independent_of_face_identity(monkeypatch,limits,reason):
    p,it=axial()
    source=table(limits)
    preview(monkeypatch,it,source)
    layer=layer_for(p,source)
    assert layer['items'][0]['reason']==reason and not it['execution_ready']
    assert bool(it.get('dimension_options'))==(reason!='segment_depth')
    assert bool(it.get('rows'))==(reason=='dimension_candidate')
    assert refine(p,layer)['classified_records']==1


@pytest.mark.parametrize('fault',['bad_range','bool_range','missing_range','other_diameter','color','attribute',
                                  'threads','missing_orientation','missing_depth','reverse','no_matching_rows'])
def test_repeated_preview_withdraws_old_intent(monkeypatch,fault):
    _,it=axial()
    source=table()
    preview(monkeypatch,it,source)
    assert len(it['rows'])==3 and it['block_line']==1
    rule=source['blocks'][0]['segments'][2]
    values=it['nx_features'][0]['observations'][0]['parameters']['values']
    if fault=='bad_range':rule['depth_range']=[12,7]
    if fault=='bool_range':rule['depth_range']=[False,12]
    if fault=='missing_range':del rule['depth_range']
    if fault=='other_diameter':rule['diameter_range']=[2.5,2.5]
    if fault=='color':rule['color']=15
    if fault=='attribute':rule['attribute_title']='UNBOUND'
    if fault=='threads':it['threads']=[dict(face_tag=3)]
    if fault=='missing_orientation':del values['Y_ORIENTATION_D']
    if fault=='missing_depth':del values['DEPTH_2']
    if fault=='reverse':it['kind']='reverse_stepped_bore'
    if fault=='no_matching_rows':source['rows']=[]
    preview(monkeypatch,it,source)
    assert not it['execution_ready'] and not it['rows'] and not it.get('segment_filters')
    assert it['block'] is None and it['status']!='dimension_candidate'
    assert bool(it.get('dimension_options'))==(fault in ('color','attribute','no_matching_rows'))


def test_reverse_step_keeps_single_unresolved_setup_without_forward_options(monkeypatch):
    p,it=axial()
    h=p['analysis']['holes'][0]
    it['kind']='reverse_stepped_bore'
    it.pop('nx_features')
    p['nx_feature_recognition'].update(features=[],regions=[])
    h['top_down_diameters_nonincreasing']=False
    source=table()
    for i,d in enumerate((12,5,8)):
        it['descriptor']['axial_segments'][i]['diameter']=h['segments'][i]['diameter']=d
        p['analysis']['faces'][i]['radius']=d/2
        source['blocks'][0]['segments'][i]['diameter_range']=[d,d]
    p['analysis']['faces'][4]['normal']=[0,0,-1]
    preview(monkeypatch,it,source)
    layer=layer_for(p,source)
    assert layer['items'][0]['reason']=='reverse_setup' and not it['rows']
    assert refine(p,layer)['classified_records']==1
    assert len(fmap.build(p)['records'])==1


def test_axis_sign_and_unordered_face_set_do_not_define_entrance(monkeypatch):
    p,it=axial()
    p['analysis']['faces'][1]['direction']=[0,0,-1]
    it['face_tags'].reverse()
    it['nx_features'][0]['face_tags'].reverse()
    source=table()
    preview(monkeypatch,it,source)
    assert len(it['rows'])==3
    assert refine(p,layer_for(p,source))['classified_records']==1


@pytest.mark.parametrize('fault',['missing_wall','wrong_diameter','wrong_second','wrong_axis','wall_dup',
                                  'reverse_scan','miskeyed_scan','bool_axis','cross_contract','missing_cone'])
@pytest.mark.skipif(not os.environ.get('XC_LANE03_J008'),reason='Optional local J008 reference')
def test_real_indexed_bore_missing_patch_cannot_regain_classification(fault):
    path=Path(os.environ['XC_LANE03_J008'])
    assert path.name=='plan.json' and path.stat().st_size<2*1024*1024
    raw=path.read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='5c189891d414d10c77372b3853a41cc4f0c3a2cbf9d01fd915322e630d4d4645'
    p=json.loads(raw)
    ports=[it for it in p['template_matches'] if it['kind']=='indexed_stepped_bore']
    assert len(ports)==2
    p['template_matches']=ports
    layer=layer_for(p,table())
    assert refine(p,layer)['classified_records']==2
    broken=ports[0]
    d=broken['descriptor']
    if fault=='missing_wall':d['seed_face_tags'].pop()
    if fault=='wrong_diameter':d['diameter_mm']=d['second_diameter_mm']
    if fault=='wrong_second':d['second_diameter_mm']=d['diameter_mm']
    if fault=='wrong_axis':d['access_axis']=[1,0,0]
    if fault=='wall_dup':broken['face_tags'].append(broken['face_tags'][0])
    if fault=='reverse_scan':p['nx_feature_recognition']['other_directions']['-X']['direction']=[1,0,0]
    if fault=='miskeyed_scan':
        scans=p['nx_feature_recognition']['other_directions']
        scans['-Y'],scans['-X']=scans['-X'],scans['-Y']
    if fault=='bool_axis':d['observed_axes'][0][2]=False
    if fault=='cross_contract':d['axial_segments']=stack()['template_matches'][0]['descriptor']['axial_segments']
    if fault=='missing_cone':d['cone_face_tags'].clear()
    info=refine(p,layer)
    if fault in ('reverse_scan','miskeyed_scan'):
        # Both ports rely on this very same -X query.
        assert all(it['descriptor']['access_axis']==[-1,0,0] for it in ports)
        assert info['unresolved_ids']==[it['feature_id'] for it in ports]
        assert not info['details'] and info['classified_records']==0
        assert all(row['entity'] is None and row['reason']=='review' for row in layer['items'])
        return
    assert info['unresolved_ids']==[broken['feature_id']] and info['classified_records']==1
    assert layer['items'][0]['entity'] is None and layer['items'][0]['reason']=='review'
    assert [v['feature_id'] for v in info['details']]==[ports[1]['feature_id']]


if __name__=='__main__':
    coupons.require(len(sys.argv)==3 and sys.argv[1]=='prepare','Use prepare and a new output directory')
    prepare_bores(Path(sys.argv[2]).resolve())
