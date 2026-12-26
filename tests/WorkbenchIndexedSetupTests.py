"""Synthetic setup, source selection and geometric evidence tests."""
import pytest
from copy import deepcopy
import WorkbenchIndexed as ix
import WorkbenchCatalogCutters as catalog
import WorkbenchMachine as machine
import WorkbenchNativeDrill as drill
import xc_nx_features as feature

X,Y=(1,0,0),(0,1,0)
U,V=machine.Z,machine.BACK

@pytest.mark.parametrize('model,stations',[
    ('3',[1,2,3,4]),('4A',[1,1,2,3]),('4B',[1,1,2,3]),
    ('4C',[1,2,3,4]),('5',[1,1,1,2])])
def test_reachable_and_reclamped(model,stations):
    c=dict(machine=model,allow_flip=True)
    frames=ix.placements(c,[U,X,Y,V])
    assert [r['station'] for r in frames]==stations
    for f in frames:
        assert f['axis']==f['support'] or machine.reachable(c,f['axis'],f['support'])
    assert ix.placements(c,[r['axis'] for r in frames])==frames
    assert ix.placements(dict(c,allow_flip=False),[U,X,Y,V]) is None
    assert not ix.placements(c,[U,X,X])
    assert not ix.placements(c,[U,(.3,0,0)])
    assert not ix.placements(c,[U,(float('nan'),0,0)])

def test_tilt_is_not_a_c_axis():
    v=(0,.6,.8)
    assert not ix.placements(dict(machine='4C',allow_flip=True),[U,v])
    assert not ix.placements(dict(machine='4B',allow_flip=True),[U,v])
    for model in ['4A','5']:
        frames=ix.placements(dict(machine=model,allow_flip=True),[U,v])
        assert frames[1]['support']==U
    frames=ix.placements(dict(machine='5',allow_flip=True),[U,Y,X],separate=[X])
    assert [q['station']for q in frames]==[1,1,2]

def test_drill_depth_must_have_flute_and_real_dimensions():
    db=dict(tools=[],sha256='elsewhere')
    assert ix.drill(db,6.,63.)[0]==catalog.spec('8706600')
    for d,h,a in [(6,170,None),(6,60,118),(6.02,64,None)]:
        with pytest.raises(ValueError):ix.drill(db,d,h,a)
    t=catalog.spec('CUSTOM_FLAT_D8')
    assert t['point_angle']==180. and t['inventory']=='CUSTOM_UNVERIFIED'
    assert t['catalog_code'] not in catalog.CODES

def test_pilot_relative_depth_does_not_change_absolute_clsf_requirement():
    row=dict(center=[0.,0.,5.],axis=U,depth=80.,clearance_abs=15.,approach_mm=3.,pilot_cylinder_mm=11.)
    program=('MSYS/0,0,0,1,0,0,0,1,0\nRAPID\nGOTO/0,0,15,0,0,1\nFEDRAT/100\n'
             'GOTO/0,0,8\nGOTO/0,0,-75\nGOTO/0,0,8\nRAPID\nGOTO/0,0,15')
    assert drill.linear_check(program,row)['return_verified']
    with pytest.raises(ValueError):
        drill.linear_check(program.replace('-75','-86'),row)

def test_nx_error68_requires_all_rule_groups(monkeypatch):
    def scan(tags,failed=False):
        run=dict(mode='Parametric',requested=sorted(tags),status='error' if failed else 'ok',found=1)
        if failed:run.update(error_code=68)
        return dict(status=run['status'],modes=[run],restored=True,
                    features=[] if failed else [dict(face_tags=[21,22],observations=[sorted(tags)])])
    tags=list('abcd')
    source=scan(tags,True)
    monkeypatch.setattr(feature,'recognize',lambda *a,only_types:scan(only_types,len(only_types)>1))
    result=feature._retry_parametric(None,None,U,deepcopy(source))
    assert result['status']=='ok' and len(result['modes'][0]['retry_groups'])==4
    assert len(result['features'])==1 and len(result['features'][0]['observations'])==4
    for gap in ('a','b','c','d'):
        monkeypatch.setattr(feature,'recognize',lambda *a,only_types:scan(only_types,gap in only_types))
        assert feature._retry_parametric(None,None,U,deepcopy(source))==source
    monkeypatch.setattr(feature,'recognize',lambda *a,only_types:dict(scan(only_types),restored=False))
    assert feature._retry_parametric(None,None,U,deepcopy(source))==source

def test_indexed_examples():
    import json
    from pathlib import Path
    import jsonschema
    root=Path(__file__).resolve().parents[1]
    data=lambda path:json.loads((root/path).read_bytes())
    current=data('examples/xc_indexed_setup.json')
    schema=data('schemas/xc_current.schema.json')
    jsonschema.validate(current,schema)
    assert current['fixed_axis']['simulation_clear'] and current['station_review'][-1]['station']==2
    channels=data('examples/xc_gallery_check.json')
    current['fixed_axis']['galleries']=channels
    check=jsonschema.Draft202012Validator(schema)
    assert not list(check.iter_errors(current)) and len(channels)==2
    channels[0]['passed']=False
    assert list(check.iter_errors(current))
    del current['station_review']
    assert list(check.iter_errors(current))


def test_report_uses_actual_support_and_disallows_mixed_frame(monkeypatch):
    import WorkbenchCurrent
    a=dict(name='A',axis=U,guard_tag=11)
    b=dict(name='B',axis=U,guard_tag=11)
    monkeypatch.setattr(WorkbenchCurrent,'source_entries',lambda state:[a,b])
    state=dict(operations=['A','B'],multiside=dict(fixtures=[dict(station=1,axis=U,support=U,guard_tag=11)]),
               final_verification='cleanup',index_measurement=dict(tool_tags=[1,2],minutes=[2,4],geometry_tags=[5,5]),
               cleanup=dict(motion=dict(operations={k:dict(axis=U,clear=True) for k in ('A','B')})))
    proof={k:dict(verified=True,guard_tags=[11]) for k in ('A','B')}
    groups,html=ix.station_report(state,proof)
    assert groups[0]['changes']==1 and groups[0]['replayed']==2 and '2 / 2' in html
    proof['B']['guard_tags']=[10]
    with pytest.raises(ValueError):ix.station_report(state,proof)
    proof['B']['guard_tags']=[11]
    state['index_measurement']['geometry_tags'][0]=6
    with pytest.raises(ValueError):ix.station_report(state,proof)


def test_positive_tilt_uses_the_same_plate_for_arc_and_holder():
    import WorkbenchFixedReport as report
    from WorkbenchP4Motion import tilted_clearance
    axis=(0.,-.6,.8)
    assert report.setup_label(axis,'4A').startswith('4A ')
    assert report.setup_label((.6,0,.8),'4B').startswith('4B ')
    assert report.setup_label(axis,'5').startswith('3+2 ')
    section=dict(lower_diameter_mm=28.,upper_diameter_mm=28.,length_mm=5.)
    t=dict(parameters=dict(TlFluteLnBuilder=25.,TlDiameterBuilder=3.,TlShankDiaBuilder=4.),
           assembly=dict(holder=dict(sections=[section])))
    def gap(height=-2.):
        return tilted_clearance(height,.6,axis,t,[-1.,-1.,0.,1.,1.,6.],6.)
    assert gap()['plate_clearance_mm']==pytest.approx(4.-.72-.001-1.2)
    assert gap()['clear'] and gap()['backing']==list(U) and not gap()['refixture']
    assert not gap(-4.2)['clear']
    t['parameters']['TlFluteLnBuilder']=5.
    assert not gap()['clear'] and gap()['holder_clearance_lower_bound_mm']<0
    section['length_mm']=float('nan')
    with pytest.raises(ValueError):gap()
