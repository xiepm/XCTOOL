"""External plane tool changes are local to the proven face and survive auditing."""
import json
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/p) for p in ('src','runtime/xc','runtime/p08','tests')]
import test_channel136 as base
import test_facing_hf as hf
import WorkbenchChannel as ch
import WorkbenchChannelProof as proof


def request(monkeypatch,machine='5'):
    monkeypatch.setattr(base.ix,'hole_jobs',lambda *a:[])
    r,items,faces=base.case(model=machine)
    r['config']['automatic']=True
    # 130 x 40 mm back plane, 130 x 40 mm first facing plane.
    r['analysis']['bounds'][2]=faces[2]['bounds'][2]=-30.
    r['config']['setup_binding']['blank']['bounds'][2]=-31.
    r['analysis']['bounds'][4]=40.
    r['config']['setup_binding']['blank']['bounds'][4]=41.
    for f in faces.values():
        if f['bounds'][4]==20.:f['bounds'][4]=40.
    items[1]['dimensions'].update(depth_mm=40.,nx_envelope_mm=40.)
    corners=[[-65.,0.,10.],[65.,0.,10.],[65.,40.,10.],[-65.,40.,10.]]
    faces[1]['edge_tags']=[10,11,12,13,14]
    rear=[[-65.,0.,10.],[65.,0.,10.],[65.,0.,-30.],[-65.,0.,-30.]]
    faces[2]['edge_tags']=[10,15,16,17]
    r['analysis']['edges']=[dict(tag=10+i,linear=True,face_tags=[1,20+i if i else 2],
                                vertices=[v,corners[(i+1)%4]]) for i,v in enumerate(corners)]
    r['analysis']['edges'].extend(dict(tag=14+i,linear=True,face_tags=[2,24+i],
                                 vertices=[rear[i],rear[(i+1)%4]]) for i in (1,2,3))
    r['analysis']['edges'].append(dict(tag=14,circular=True,face_tags=[1,24],
                    vertices=[[3.,10.,10.]]*2,
                    arc_geometry=dict(center=[0.,10.,10.],axis=[0,0,-1],radius=3.,sweep_radians=ch.math.tau)))
    return r,items,faces


@pytest.mark.parametrize('machine',['3','4A','4B','4C','5'])
def test_preview_and_generator_agree(monkeypatch,machine):
    r,items,faces=request(monkeypatch,machine)
    job=base.ix.channel(r,items,faces)
    pair=job['channel_pair']
    assert pair['top_travel_mm']==42.
    assert pair['top_finish']==pair['rear_finish']=='D10-精'
    assert pair['top_finish_id']==pair['rear_finish_id']
    tools=ch.p4.mills(r['process_lookup']['tool_library'])
    assert len(ch.verified_tools(r,job,tools))==3
    report=base.pf.candidate_check(None,r,job,chain=[],preview={})
    assert report['allowed'] and report['simulation_only'] and not report['production_release']
    rows={item['record']['name']:item['record'] for item in report['items']}
    assert rows['FINISH_SIDE']['stepover']==pytest.approx(2.4)
    for axis,op,tags in [(ch.TOP,'SRC_FRONT',[1]),(job['rear'],'SRC_BACK',[2])]:
        assert rows[op]['stepover']==4. and rows[op]['tool_id']==pair['top_finish_id']
        assert 'D10-精' in next(base.ix.preview(job,axis))[1]
        calls=[]
        base.ix.regions(job,axis,lambda n,t,tags:calls.append((n,t,tags)),lambda:[])
        assert calls==[(op,'D10-精',tags)]
    job['fixtures'][0]['support']=ch.SIDE
    with pytest.raises(ValueError):ch.verified_tools(r,job,tools)


@pytest.mark.parametrize('fault',['split','short','edge','clip','hole','axis','gap','reach',
                                  'tilt','open_rim','no_axis','narrow','radius'])
def test_unproven_top_does_not_override_back(monkeypatch,fault):
    r,items,faces=request(monkeypatch)
    edges=r['analysis']['edges']
    if fault=='split':
        faces[6]=dict(faces[1],tag=6)
        r['analysis']['faces'].append(faces[6])
    if fault=='short':edges.pop()
    if fault=='edge':edges[1]['face_tags']=[3,22]
    if fault=='clip':edges[1]['vertices'][0]=[60.,0.,10.]
    if fault=='hole':edges[-1]['arc_geometry']['radius']=10.
    if fault=='axis':edges[-1]['arc_geometry']['center'][2]=9.
    if fault=='gap':edges[-1]['arc_geometry']['sweep_radians']=3.
    if fault=='tilt':edges[-1]['arc_geometry']['axis']=[0.,1.,0.]
    if fault=='open_rim':edges[-1]['vertices'][1]=[0.,13.,10.]
    if fault=='no_axis':del edges[-1]['arc_geometry']['axis']
    if fault=='radius':edges[-1]['arc_geometry']['radius']=4.
    if fault=='narrow':
        edges[-1]['arc_geometry'].update(center=[0.,20.,10.],radius=6.)
        edges[-1]['vertices']=[[6.,20.,10.]]*2
    if fault=='reach':r['config']['setup_binding']['blank']['bounds'][2]=-50.
    job=base.ix.channel(r,items,faces)
    assert ch.top_tool(job)=='D6-精' and ch.rear_tool(job)=='D10-精'


def test_unproven_rear_and_clear_band(monkeypatch):
    r,items,faces=request(monkeypatch)
    a=r['analysis']
    faces[2]['edge_tags'].append(18)
    assert ch.rear_tool(base.ix.channel(r,items,faces))=='D6-精'
    a['edges'].append(dict(tag=18,circular=True,face_tags=[2,33],
                          vertices=[[2.,0.,-10.]]*2,
                          arc_geometry=dict(center=[0.,0.,-10.],axis=[0,1,0],radius=2.,sweep_radians=ch.math.tau)))
    assert ch._face_band(a,faces[2],1,False)==18.
    assert ch.rear_tool(base.ix.channel(r,items,faces))=='D8-精'
    a['edges'][-1]['vertices']=[[6.,0.,-10.]]*2
    a['edges'][-1]['arc_geometry']['radius']=6.
    assert ch.rear_tool(base.ix.channel(r,items,faces))=='D6-精'


def test_square_plane_and_tied_sweeps():
    x=hf.sample()
    x['model']['bounds'][3]=x['model']['faces'][0]['bounds'][3]=40.
    x['blank']['bounds'][3]=41.
    assert ch.face_cutter(**x) is None
    x['model']['faces'][0]['edge_tags']=[1,2,3,4]
    corners=[[0.,0.,0.],[40.,0.,0.],[40.,0.,40.],[0.,0.,40.]]
    x['model']['edges']=[dict(tag=i+1,linear=True,face_tags=[9,20+i],
                              vertices=[v,corners[(i+1)%4]]) for i,v in enumerate(corners)]
    assert ch.face_cutter(**x)['name']=='D10-精'
    x['cfg']['stepover']=2.51   # fewer raster lines but no fewer perimeter loops
    x['model']['bounds'][3]=x['model']['faces'][0]['bounds'][3]=22.
    corners[1][0]=corners[2][0]=22.
    assert ch.face_cutter(**x) is None
    x['cfg']['stepover']=4.
    x['travel']=19.
    assert ch.face_cutter(**x) is None


def test_independent_readback(monkeypatch):
    r,items,faces=request(monkeypatch)
    job=base.ix.channel(r,items,faces)
    job['cuts']={t['name']:t for t in ch.verified_tools(r,job,ch.p4.mills(r['process_lookup']['tool_library']))}
    for i,f in enumerate(job['fixtures']):f['guard_tag']=i+100
    operations=['SRC_FRONT','SRC_BACK',*ch.PASSES]
    state=dict(multiside=job,operations=operations,original_operations=operations[:1],
               channel_rough_operations=operations[:3],auxiliary=[])
    audit=dict(operations=[])
    for item,axis,tags in zip(base.pf.candidate_check(None,r,job,chain=[],preview={})['items'],
                            (ch.TOP,job['rear'],ch.SIDE,ch.SIDE),([1],[2],[],[])):
        rec=item['record']
        name=rec['name']
        rec.update(source_name=rec['tool'],builder='CavityMillingBuilder',ipw_check=True,collision_check=True,
                   wall_stock=rec['allowance'],floor_stock=rec['allowance'],engage_feed=rec['approach_feed'],
                   depth=1. if tags else 22.)
        guard=next(f['guard_tag'] for f in job['fixtures'] if tuple(f['axis'])==axis)
        state['auxiliary'].append(dict(name=name,face_tags=tags,tool=rec['tool_id'],axis=axis,retained=True,
                                      guard_tag=guard,rough_allowance_mm=rec['allowance']))
        audit['operations'].append(dict(id=name,record=rec,native=[dict(id=351,value=int(name=='FINISH_SIDE')),dict(id=300,value=4)]))
    proof.check_chain(state,audit)
    proof.check_request(state,r,audit)
    audit['operations'][2]['native'][1]['value']=7
    with pytest.raises(ValueError):proof.check_chain(state,audit)
    audit['operations'][2]['native'][1]['value']=4
    audit['operations'][0]['record']['source_name']='D6-精'
    with pytest.raises(ValueError):proof.check_chain(state,audit)
    r['analysis']['edges'].pop()
    with pytest.raises(ValueError):proof.check_request(state,r,audit)


def test_example_has_complete_optional_top():
    example=json.loads((ROOT/'schemas/xc_channel_pair.example.json').read_bytes())
    schema=json.loads((ROOT/'schemas/xc_channel_pair.schema.json').read_bytes())
    assert example['top_finish'] in schema['properties']['top_finish']['enum']
    assert all(set(req)<=example.keys() for req in schema['dependentRequired'].values())
