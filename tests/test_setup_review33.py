"""M2 direction review, without NX. Reuse the physical entry/holder fixtures."""
from copy import deepcopy
from types import SimpleNamespace as NS
from pathlib import Path
import json
import sys

import jsonschema
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/f) for f in ('src','runtime/xc','runtime/p08','tests')]
import WorkbenchAccess as access
import WorkbenchAutoCam as auto
import WorkbenchIndexed as ix
import WorkbenchLedger as ledger
from test_setup_optimization25 import case,X,Y,Z,NX,NY,BACK

SCHEMA=json.loads((ROOT/'schemas/xc_setup_review.schema.json').read_bytes())


def six():
    p,j,axes=case([(X,19.),(Y,21.),(NX,10.),(NY,23.)])
    report=p['nx_feature_recognition']
    by={access.axis_label(scan['direction']):scan for scan in report['other_directions'].values()}
    def scan(axis):
        return dict(direction=axis,status='ok',restored=True,
                    modes=[dict(mode='Parametric',status='ok')],features=[])
    report.update(scan(Z))
    by['-Z']=scan(BACK)
    report['other_directions']=by
    p['analysis']['faces'].append(dict(tag=2,uf_type=22,normal=list(Z),edge_tags=[]))
    return p,ix.plan_stations(p,j,axes)


def test_five_axes_one_support_is_not_release():
    example=json.loads((ROOT/'schemas/xc_setup_review.example.json').read_bytes())
    jsonschema.validate(example,SCHEMA)
    p,j=six()
    source=deepcopy((p,j))
    review=access.setup_review(p,json.loads(json.dumps(j)))
    assert (p,j)==source
    jsonschema.validate(review,SCHEMA)
    assert review['accessibility_proven'] and review['station_count']==1
    assert {tuple(f['axis']) for f in review['directions']}=={X,NX,Y,NY,Z}
    assert not review['whole_part_complete'] and not review['production_release']
    assert not any('需另装' in label for label,_ in access.setup_lines(p,j))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(dict(review,missing_scans=['-Z']),SCHEMA)


@pytest.mark.parametrize('change',['scans','rotary','mcs','fixture','inclined','holder','visit','no_job'])
def test_no_accessibility_by_scans_or_stale_bindings(change):
    p,j=six()
    if change=='scans':p['nx_feature_recognition']['other_directions']['-Z']['direction']=Z
    if change=='rotary':p['process_lookup']['context'].update(machine='4C',allow_flip=False)
    if change=='mcs':p['config']['setup_binding']['mcs_tag']=0
    if change=='fixture':p['process_lookup']['context']['fixture']='实际虎钳'
    if change=='holder':p['config']['tool_assemblies']={'existing':{}}
    if change=='inclined':j['items'][0]['dimensions']['access_axis']=[0,.6,.8]
    if change=='visit':j['fixtures'][1]['station']=4
    if change=='no_job':j=None
    outcome=access.setup_review(p,j)
    assert not outcome['accessibility_proven']
    jsonschema.validate(outcome,SCHEMA)
    if change=='scans':assert outcome['missing_scans']==['-Z']
    if change=='rotary':
        assert outcome['station_count']==0
        assert sum(row['state']=='blocked' for row in outcome['directions'])==4
    if j is None:assert outcome['station_count']==0


@pytest.mark.parametrize('machine,expected',[('5','index'),('4A','index'),('4B','blocked'),('4C','blocked'),
                                             ('3','blocked')])
def test_inclined_is_not_a_cardinal_or_manual_axis(machine,expected):
    ctx=dict(machine=machine,allow_flip=True)
    assert access._suggest(ctx,[0,.6,.8])==expected
    assert access._suggest(ctx,[0,1.e-8,1.])=='unknown'
    assert access._suggest(ctx,[1,1,0])=='unknown'


def test_blind_cannot_reverse_to_observed_front():
    item=dict(kind='back_blind_bore',level='P5',dimensions=dict(access_axis=BACK,observed_axes=[Z,BACK]))
    assert access.reorient(dict(context={'machine':'5'},items=[item]))[0][0]=='当前装夹不可达 · -Z'
    assert access.feature_direction({},dict(kind='unknown')) is None


def test_missing_lookup_and_shoulder_evidence_stay_visible(monkeypatch):
    p,j=six()
    p['template_matches']=[dict(feature_id='missing',descriptor={'access_axis':BACK})]
    review=access.setup_review(p,j)
    assert not review['accessibility_proven']
    assert any('missing' in label for label in review['unresolved'])
    assert review['directions'][-1]['station'] is None
    p.pop('template_matches')
    monkeypatch.setattr(ix,'web_directions',lambda plan:[Z,BACK])
    with pytest.raises(ValueError,match='肩根'):
        ix.verify_plan(p,j,for_generation=True)
    review=access.setup_review(p,j)
    assert not review['accessibility_proven']
    assert any('肩根' in label for label in review['unresolved'])
    p['process_lookup']['context'].clear()
    assert '机床轴数' in access.setup_lines(p)[0][0]


def resolved(monkeypatch):
    import xc_nx_bore_groups as groups,xc_nx_regions as regions,xc_hole_tools as tools
    items=[dict(feature_id=str(tag),kind=access.CONE,face_tags=[tag],
                descriptor=dict(access_axis=Y,observed_axes=[Y],seed_face_tags=[tag])) for tag in (1,2,3)]
    plan=dict(template_matches=items,analysis=dict(edges=[{}],
        faces=[dict(tag=t,bounds=[t*100-1.,0.,0.,t*100+1.,3.,1.],color=t) for t in range(1,4)]),
        config=dict(automatic_hole_method='mixed',clearance=10.,setup_binding={'blank':{}},
                    face_policy=dict(selectors={'protect_colors':[1]},check_stock_mm=.1,tolerance_mm=.001),
                    tool_assemblies={'tool2':{}}))
    monkeypatch.setattr(groups,'recognize',lambda *a:[(v['face_tags'],v['kind'],v['descriptor']) for v in items])
    monkeypatch.setattr(regions,'Body',lambda analysis:analysis)
    monkeypatch.setattr(tools,'catalog',lambda path:{})
    def choices(k,d,analysis,blank,catalog,holders):
        tag=d['seed_face_tags'][0]
        key='tool%d'%tag
        holders[key]=[dict(lower_diameter_mm=20,upper_diameter_mm=30)]
        tool=dict(selected_id=key,dimensions_mm={'D':3.})
        return [dict(axis=Y,center=[tag*100,3.,.5],plate=Z,gap=1.,tools={'drill':(tool,2.)})]
    monkeypatch.setattr(access,'alternatives',choices)
    return plan,{'path':'offline','sha256':access.cat.V9},{'machine':'5'}


def test_local_exclusion_keeps_unaffected_candidates(monkeypatch):
    p,ref,ctx=resolved(monkeypatch)
    observed=[]
    def skip(book,plan,opts,*,conditions):
        assert conditions==ctx
        observed.append((book,sorted(opts)))
        return opts,{}
    monkeypatch.setattr(ledger,'candidates',skip)
    with ledger.scope('isolated'):
        picked,errors=access.resolve(p,ref,ctx)
    assert set(picked)=={'3'} and set(errors)=={'1','2'}
    assert observed==[('isolated',['3'])] and ledger.active() is None
    p['analysis']['faces'][0]['bounds']=[298.,0.,0.,299.,3.,1.]
    assert not access.resolve(p,ref,ctx)[0]


@pytest.mark.parametrize('fault',['real_fixture','stale_policy','clearance','axis','sha','edges','ledger'])
def test_local_exclusion_cannot_bypass_other_gates(monkeypatch,fault):
    p,ref,ctx=resolved(monkeypatch)
    if fault=='real_fixture':ctx['fixture']='实际夹具'
    if fault=='stale_policy':p['config']['face_policy']['selectors']={'exclude_face_tags':[9]}
    if fault=='clearance':p['config']['clearance']=5.
    if fault=='axis':ctx['machine']='4C'
    if fault=='sha':ref['sha256']='wrong'
    if fault=='edges':p['analysis']['edges']=[]
    if fault=='ledger':monkeypatch.setattr(ledger,'candidates',lambda *_,conditions:({}, {'3':'processed'}))
    picked,errors=access.resolve(p,ref,ctx)
    assert not picked and set(errors)=={'1','2','3'}


def test_interactive_preview_takes_only_fresh_local_book(monkeypatch):
    api=object.__new__(auto.BoundApi)
    api.review=None
    part=api.part=NS(Tag=54)
    session=NS(IsBatch=False,Parts=NS(Work=part,Display=part))
    api.nx=NS(Session=NS(GetSession=lambda:session))
    api.ledger_root=ROOT
    book=ledger.Book('review')
    receipt=dict(analysis=dict(part_tag=54,faces=[1],edges=[1]))
    def read(live,root,*,analysis,nx):
        assert live is part and root==ROOT and nx is api.nx and analysis is receipt['analysis']
        return book
    monkeypatch.setattr(ledger,'load',read)
    with api._ledger_plan(receipt):assert ledger.active() is book
    assert ledger.active() is None
    session.IsBatch=True
    with api._ledger_plan(receipt):assert api.ledger_book is None
    session.IsBatch=False
    with api._ledger_plan(dict(receipt,queue_edit_base=True)):assert api.ledger_book is None
    api.ledger_root=None
    with api._ledger_plan(receipt):assert api.ledger_book is None
