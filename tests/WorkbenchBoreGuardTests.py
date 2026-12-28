"""Offline checks for stable hole ownership and the current/saved-plan guards."""
from copy import deepcopy
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/d) for d in ('src','runtime/xc','runtime/p08')]
import WorkbenchBoreCheck as bore_check
import WorkbenchCsvBlind as blind
import WorkbenchCsvBoreMill as bm
import WorkbenchCsvBores as bores
import WorkbenchCsvCycles as cycles
import WorkbenchCurrent as current
import WorkbenchProcess as process
import WorkbenchRegionPlan as schedule
import WorkbenchXctool as xc
import xc_part_process_config as cfg


class Arc:
    def __init__(self,owner):
        self.owner=owner
        self.Tag=81
        self.CenterPoint=NS(X=13.,Y=19.,Z=24.)
        self.IsBlanked=True
        self.Radius=6.
        self.StartAngle=0.
        self.EndAngle=math.tau

    def HasUserAttribute(self,tag,kind,index):
        return (tag,kind,index)==('XC_CSV_NOMINAL_RIM','string',-1) and self.owner is not None

    def GetStringUserAttribute(self,tag,index):
        assert (tag,index)==('XC_CSV_NOMINAL_RIM',-1)
        return self.owner


@pytest.fixture
def rim():
    key='CV_01_05'
    arc=Arc(key)
    part=NS(Curves=[arc,Arc(None),Arc('CV_02_05'),object()])
    bounds=[7.,13.,24.,19.,25.,24.]
    uf=NS(ModlGeneral=NS(AskBoundingBox=lambda _:bounds))
    nx=NS(Arc=Arc,NXObject=NS(AttributeType=NS(String='string')),
          UF=NS(UFSession=NS(GetUFSession=lambda:uf)))
    attrs={}
    op=NS(Name=key,GetStringUserAttribute=lambda tag,index:attrs[tag,index])
    seg=dict(center=[13.,19.,24.],diameter=12.)
    return NS(part=part,arc=arc,key=key,box=bounds,attrs=attrs,op=op,
              read=lambda:cycles.nominal_rim(part,nx,op,seg))


def test_rim_before_and_after_display_rename(rim):
    expected=dict(center=[13.,19.,24.],radius_mm=6.)
    assert rim.read()==expected  # no XC_PROCESS_ID at creation time
    rim.attrs[process.ID,-1]=rim.key
    rim.op.Name='RIMCHAMFER（孔口倒角）'
    misleading=Arc(rim.op.Name)
    misleading.Radius=9.
    rim.part.Curves.insert(0,misleading)
    assert rim.read()==expected


@pytest.mark.parametrize('change',[
    lambda x:x.part.Curves.append(Arc(x.key)),
    lambda x:setattr(x.arc,'owner',x.op.Name),
    lambda x:x.attrs.clear(),
    lambda x:setattr(x.arc,'IsBlanked',False),
    lambda x:setattr(x.arc,'Radius',6.3),
    lambda x:setattr(x.arc.CenterPoint,'Z',23.7),
    lambda x:setattr(x.arc,'EndAngle',math.pi),
    lambda x:x.box.__setitem__(5,24.3),
])
def test_rim_does_not_guess_from_name_or_partial_geometry(rim,change):
    rim.attrs[process.ID,-1]=rim.key
    rim.op.Name='RIMCHAMFER（孔口倒角）'
    change(rim)
    with pytest.raises(ValueError,match='名义孔口'):
        rim.read()


def ptp():
    return [dict(process_type=k,nx_builder='PointToPointBuilder') for k in ('11','12','17')]


@pytest.fixture(scope='module')
def rear_resources():
    table=next(h for h in bores.pilot.REAR if h.startswith('35ddec24'))
    def ref(role,h):
        t=next(x for x in xc.choices(cfg,role) if x['sha256']==h)
        return dict(path=t['path'],sha256=h)
    return ref('hole',table),ref('tool_library',blind.LIBRARIES[table])


@pytest.fixture
def rear(monkeypatch,rear_resources):
    """Retain the actual rear CSV/library binding, selection, scope and chain checks."""
    hole,tool=deepcopy(rear_resources)
    table=hole['sha256']
    matches=[];rows=[]
    for i,line in enumerate(sorted(blind.GROUPS[table])[:2]):
        matches.append(dict(role='hole',kind=blind.KIND,descriptor=dict(cone_face_tags=[10*i+2,10*i+3])))
        rows.append(dict(kind=blind.KIND,state='csv',source=dict(hole,line=line),stages=ptp()))
    rows.append(dict(kind='exterior',state='reference',stages=[]))
    # Only the upstream native feature and raw geometry witnesses are substituted.
    monkeypatch.setattr(bores,'eligible',lambda r:r['state']=='csv')
    monkeypatch.setattr(bores,'independent',lambda p:True)
    return dict(process_lookup=dict(items=rows,tool_library=tool),template_matches=matches,
                analysis=dict(faces=list(range(12)),holes=[{},{}]),
                workbench_binding=dict(resources=dict(hole=hole,tool_library=tool)))


def test_rear_net_stock_requires_all_eligible_point_chains(rear):
    before=deepcopy(rear)
    assert current.net_blind_chains(rear) is True
    assert rear==before


@pytest.mark.parametrize('change',[
    lambda p:p['workbench_binding'].update(prebore=None),
    lambda p:p['workbench_binding'].update(prebore={'stock':'pre-drilled'}),
    lambda p:p['analysis']['faces'].pop(),
    lambda p:p['analysis']['holes'].pop(),
    lambda p:p['template_matches'][1]['descriptor']['cone_face_tags'].pop(),
    lambda p:p['template_matches'][1].update(kind='through_bore'),
    lambda p:p['process_lookup']['items'][1]['stages'].reverse(),
    lambda p:p['process_lookup']['items'][1]['stages'].pop(),
    lambda p:p['process_lookup']['items'][1]['stages'][2].update(nx_builder='PlanarMillingBuilder'),
    lambda p:p['process_lookup']['items'][1]['source'].update(line=500),
    lambda p:p['process_lookup']['items'].clear(),
    lambda p:p['workbench_binding']['resources']['hole'].update(path='missing-original-table.csv'),
    lambda p:p['workbench_binding']['resources'].update(tool_library=dict(sha256='0'*64)),
],ids=['prebore-key','prebore','face-count','hole-count','cone-count','through',
       'order','missing-pass','builder','wrong-block','empty','missing-table','library-changed'])
def test_rear_net_stock_rejects_ambiguous_plate_and_resource_drift(rear,change):
    change(rear)
    assert current.net_blind_chains(rear) is False


@pytest.mark.parametrize('gate',['independent','confirm'])
@pytest.mark.parametrize('fault',[False,ValueError('geometry'),OSError('unavailable')])
def test_rear_invalid_witness_is_closed(rear,monkeypatch,gate,fault):
    def fail(plan):
        if isinstance(fault,Exception):raise fault
        return fault
    monkeypatch.setattr(bores,gate,fail)
    assert current.net_blind_chains(rear) is False


@pytest.fixture
def evidence(tmp_path):
    mesh='a'*64
    scan=dict(mesh_sha256=mesh,offset_mm=.18,stock=0,missing=0,boundary_or_nonmanifold_edges=0,
              faces={str(t):dict(count=4) for t in range(1,10)})
    stage=dict(mesh=dict(file_sha256=mesh),residual=scan)
    result=dict(rows=[],csv_frame=dict(planned=5,steps=[]),prepath_sha256='b'*64,
                original=stage,final_verification='original')
    fine=tmp_path/'original'/'fine.json'
    fine.parent.mkdir()
    fine.write_text(json.dumps(dict(scan,offset_mm=.06)),'utf8')
    h=bm.TABLES[0]
    stages=[]
    for line,(digest,subtype,builder,tool,kind,uid) in bm.PROFILES[h].items():
        a=dict(csv_sha256=h,line=line,row_sha256=digest,subtype=subtype,nx_builder=builder,
               tool=tool,process_type=kind,nx_subtype=True,unique_tool=True,
               template='DK-6061',native_sha256=bm.NATIVE)
        assert bm.uid(a)==uid
        stages.append(a)
        result['csv_frame']['steps'].append(dict(name='CV_01_%02d'%len(stages),source=deepcopy(a),
                                                  tool=uid,feature='H_001',retained=True))
    row=dict(kind='blind_bore',feature_id='H_001',source=dict(sha256=h,line=500),state='csv',
             limits=[bm.NOTICE],stages=stages)
    plan=dict(process_lookup=dict(items=[row]),analysis=dict(faces=[dict(tag=t) for t in range(1,10)]))
    return NS(result=result,plan=plan,row=row,scan=scan,fine=fine,folder=tmp_path,
              verify=lambda:current.verify_hole_chain(tmp_path,result,plan))


def test_five_stage_dispatch_requires_both_probes_and_motion(evidence,monkeypatch):
    e=evidence
    calls=[]
    monkeypatch.setattr(schedule,'bore_milling',lambda p:p is e.plan)
    def check(folder,result,plan):
        calls.append((folder,result,plan))
        return []
    monkeypatch.setattr(bore_check,'verify',check)
    assert e.verify()==[] and calls==[(e.folder,e.result,e.plan)]
    e.scan['missing']=1
    assert e.verify()
    e.scan['missing']=0
    monkeypatch.setattr(bore_check,'verify',lambda *args:['missing orbit'])
    assert e.verify()==['missing orbit']
    e.fine.unlink()
    reasons=e.verify()
    assert len(reasons)==2 and 'missing orbit' in reasons


def test_invalid_motion_or_incomplete_geometry_does_not_pass(evidence,monkeypatch):
    e=evidence
    assert e.verify()  # the reduced test fixture cannot prove a real plate
    monkeypatch.setattr(schedule,'bore_milling',lambda p:True)
    assert e.verify()  # actual bore verifier must reject absent CLS and geometry


@pytest.mark.parametrize('change',[
    lambda e:e.result.pop('prepath_sha256'),
    lambda e:e.result.update(prepath_sha256=''),
    lambda e:e.row['limits'].clear(),
    lambda e:e.row.update(kind='through_bore'),
    lambda e:e.row.update(source={}),
    lambda e:e.plan['process_lookup']['items'].clear(),
    lambda e:e.result.pop('csv_frame'),
    lambda e:e.result.update(rows=[{'name':'unrelated'}]),
    lambda e:e.result['csv_frame']['steps'].pop(),
    lambda e:e.result['csv_frame'].update(planned=4,steps=e.result['csv_frame']['steps'][:4]),
    lambda e:e.result['csv_frame'].update(planned=4),
],ids=['no-prepath','empty-prepath','missing-note','kind','source','no-rows','no-frame','mixed-rows',
       'four-of-five','four-of-four','wrong-planned-count'])
def test_d12_identity_cannot_disappear_into_unchecked_branch(evidence,monkeypatch,change):
    # The dispatch itself must reject an incomplete witness, even if the next
    # layer could otherwise accept it as a valid plate.
    monkeypatch.setattr(schedule,'bore_milling',lambda p:True)
    monkeypatch.setattr(bore_check,'verify',lambda *a:pytest.fail('incomplete chain reached motion audit'))
    change(evidence)
    assert evidence.verify()


def test_three_point_chain_still_requires_two_consistent_scans(evidence,monkeypatch):
    e=evidence
    e.row.update(kind=blind.KIND,source={},stages=ptp())
    e.result['csv_frame']=dict(planned=3,steps=[dict(source=deepcopy(a)) for a in e.row['stages']])
    monkeypatch.setattr(bore_check,'verify',lambda *a:pytest.fail('D12-only check on PTP'))
    assert e.verify()==[]
    for patch in ({'stock':1},{'missing':1},{'boundary_or_nonmanifold_edges':1},{'offset_mm':.18},{'mesh_sha256':'c'*64}):
        e.fine.write_text(json.dumps(dict(e.scan,offset_mm=.06)|patch),'utf8')
        assert e.verify()
    e.fine.unlink()
    assert e.verify()


@pytest.mark.parametrize('table,line',[('other',508),(bm.TABLES[0],526)])
def test_unrelated_mixed_p4_work_is_outside_isolated_bore_check(monkeypatch,table,line):
    result=dict(rows=[dict(status='PATH')],csv_frame=dict(steps=[dict(source=dict(csv_sha256=table,line=line))]))
    item=dict(state='csv',kind='through_bore',source=dict(sha256=table,line=line-8),stages=ptp())
    plan=dict(process_lookup=dict(items=[item]))
    monkeypatch.setattr(current,'verify_drilling_probes',lambda *a:pytest.fail('mixed P4 route'))
    monkeypatch.setattr(bore_check,'verify',lambda *a:pytest.fail('mixed P4 route'))
    assert current.verify_hole_chain(None,result,plan)==[]
    assert current.verify_hole_chain(None,{},plan)==[]


def test_copy_only_hides_new_verified_tooling_boxes(monkeypatch):
    import xc_setup_binding as sb
    bounds=[0.,0.,0.,80.,48.,24.]
    offsets={d+a:0. for d in ('Negative','Positive') for a in 'XYZ'}
    blank=dict(kind='auto_block',bounds=bounds,offsets=offsets)
    plan=dict(config=dict(setup_binding=dict(blank=blank)),analysis=dict(bounds=bounds))
    def body(tag,kind='Tooling Box'):
        item=NS(Tag=tag,IsSolidBody=True,IsBlanked=False,bounds=list(bounds))
        item.GetFeatures=lambda:[NS(FeatureType=kind)]
        item.Blank=lambda:setattr(item,'IsBlanked',True)
        return item
    nx=NS(UF=NS(UFSession=NS(GetUFSession=lambda:object())))
    monkeypatch.setattr(sb,'body_record',lambda item,uf,strict:dict(bounds=item.bounds))
    existing,aux,unknown,bad=body(1),body(2),body(3,'BLOCK'),body(4)
    bad.bounds[-1]+=0.01
    part=NS(Bodies=[existing,aux,unknown])
    cycles.hide_new_net_boxes(plan,part,nx,{1})
    assert aux.IsBlanked and not existing.IsBlanked and not unknown.IsBlanked
    part.Bodies.append(bad)
    with pytest.raises(ValueError,match='包容体'):
        cycles.hide_new_net_boxes(plan,part,nx,{1})
    assert not bad.IsBlanked
