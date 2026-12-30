"""Analytic test pockets, including re-entrant walls and islands. No NX."""
import json
import math
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import WorkbenchEntryAudit as entry
import WorkbenchNcm as ncm
import WorkbenchOutward as outward
from test_closed_outward import EARLY, HELIX, record, snapshot


FRAME=(0,0,0,1,0,0,0,1,0)
RECT=[(-25,-15),(25,-15),(25,15),(-25,15)]
NOTCH=RECT[:3]+[(11,15),(11,9),(-11,9),(-11,15)]+RECT[3:]
ISLAND=[(-13,-1),(-13,1),(-12,1),(-12,-1)]
CUT=['GOTO/21,0,-.5','GOTO/21,11,-.5','GOTO/-21,11,-.5','GOTO/-21,-11,-.5',
     'GOTO/21,-11,-.5','GOTO/21,0,-.5']
LEAVE=['GOTO/21,0,5','END-OF-PATH']
NOTCHED=['GOTO/11,5,-.5','GOTO/-11,5,-.5','CIRCLE/-11,9,-.5,0,0,1,4','GOTO/-15,9,-.5',
         'GOTO/-15,11,-.5','GOTO/-21,11,-.5','GOTO/-21,-11,-.5','GOTO/21,-11,-.5',
         'GOTO/21,11,-.5','GOTO/15,11,-.5','GOTO/15,9,-.5',
         'CIRCLE/11,9,-.5,0,0,1,4','GOTO/11,5,-.5']


def model(ring=RECT, island=ISLAND, post=None):
    floor=dict(tag=1,uf_type=22,normal=[0,0,1],edge_tags=[])
    lid=dict(tag=2,uf_type=22,normal=[0,0,1],edge_tags=[])
    faces,edges=[floor,lid],[]
    def edge(a,b,points,arc=None):
        index=len(edges)+200
        a['edge_tags'].append(index)
        b['edge_tags'].append(index)
        edges.append(dict(tag=index,body_tag=7,face_tags=[a['tag'],b['tag']],vertices=points,
                          linear=not arc,circular=bool(arc),arc_geometry=arc))
    for polygon in (ring,island):
        walls=[]
        for p,q in zip(polygon,polygon[1:]+polygon[:1]):
            dx,dy=outward._unit(p,q)
            wall=dict(tag=len(faces)+1,uf_type=22,normal=[-dy,dx,0.],edge_tags=[])
            faces.append(wall)
            walls.append(wall)
            for f,z in ((floor,-8),(lid,0)):
                edge(f,wall,[[*p,z],[*q,z]])
        for i,p in enumerate(polygon):
            edge(walls[i-1],walls[i],[[*p,0],[*p,-8]])
    if post:
        boss=dict(tag=100,uf_type=16,sense=1,radius=1.,direction=[0.,0.,1.],edge_tags=[])
        faces.append(boss)
        for f,z in ((floor,-8),(lid,0)):
            edge(f,boss,[],dict(axis=[0.,0.,1.],center=[*post,z],radius=1.,sweep_radians=math.tau))
    return dict(units='mm',faces=faces,edges=edges,body_tag=7)


def verify(analysis, moves=CUT, *, tags=(1,), start=EARLY+HELIX, exit=LEAVE):
    ss=snapshot()
    return entry._outward_report('OP',dict(face_tags=tags),analysis,FRAME,None,record(),
                                 start+moves+exit,dict(helix=1),{'OP':ncm.digest(ss)},{'OP':ss})


def test_polygon_with_island_full_offset_and_schema():
    result=verify(model())
    assert result['outward_proven'],result
    layer=result['closed_outward']['layers'][0]
    assert layer['islands']==1 and layer['metric']=='outer_wall_clearance'
    assert layer['floor_tag']==1 and layer['limit_mm']==4.
    folder=Path(__file__).resolve().parents[1]/'schemas'
    validator=Draft202012Validator(json.loads((folder/'xc_closed_outward.schema.json').read_bytes()))
    validator.validate(result)
    assert result==json.loads((folder/'xc_closed_polygon.example.json').read_bytes())
    assert verify(model(island=[]),CUT[:1]+list(reversed(CUT[1:-1]))+CUT[-1:])['outward_proven']


def test_reflex_corner_has_an_exact_terminal_offset():
    pocket=model(NOTCH,[])
    exit=['GOTO/11,5,5','END-OF-PATH']
    result=verify(pocket,NOTCHED,exit=exit)
    assert result['outward_proven'], result
    # Same endpoints. Replacing a reflex offset by a chord cuts the wall.
    assert not verify(pocket,NOTCHED[:2]+NOTCHED[3:],exit=exit)['outward_proven']
    wrong=NOTCHED.copy()
    wrong[2]=wrong[2].replace(',1,4',',-1,4')
    assert not verify(pocket,wrong,exit=exit)['outward_proven']


def test_analytic_island_envelopes_include_mid_move_and_entry():
    assert verify(model(post=(12.,3.),island=[]))['outward_proven'] is False
    assert verify(model(post=(12.,5.5)))['outward_proven']
    assert not verify(model(post=(5.,0.)))['outward_proven']
    assert not verify(model(island=[(-x,-y) for x,y in ISLAND]))['outward_proven']
    f=model(post=(12.,5.5))
    f['faces'][-1]['sense']=-1
    assert not verify(f)['outward_proven']


@pytest.mark.parametrize('moves',[
    CUT[:-2], CUT[:2]+CUT[3:], CUT[:-1],
    ['GOTO/-10,0,-.5']+CUT, # crossed island
    ['GOTO/19,0,-.5','GOTO/14,0,-.5']+CUT,
    ['GOTO/22,0,-.5']+CUT,
    CUT[:2]+['GOTO/21,2,-.5','GOTO/21,11,-.5']+CUT[2:4],
    CUT+CUT[1:],
    [v.replace('21,','20.9,') for v in CUT],
])
def test_partial_wall_reverse_or_clearance_failure(moves):
    result=verify(model(),moves)
    assert not result['outward_proven'] and result['closed_outward']['status']=='unknown'


def test_landing_must_be_bound_to_each_layer_not_its_bounding_box():
    f=model()
    assert not verify(f,tags=())['outward_proven']
    assert not verify(f,tags=(3,))['outward_proven']
    result=verify(f,CUT+LEAVE[:1]+EARLY[3:]+HELIX+CUT[:-1])
    assert [x['proven']for x in result['closed_outward']['layers']]==[True,False]
    bad=model()
    bad['edges'][0]['body_tag']=113
    assert not verify(bad)['outward_proven']
    bad=model()
    bad['edges'][1]['vertices'][1][2]=2
    assert not verify(bad)['outward_proven']
    bad=model()
    bad['faces'][2]['normal']=[.25,.25,1.]
    assert not verify(bad)['outward_proven']
    bad=model()
    bad['faces'][0]['edge_tags'].pop()
    assert not verify(bad)['outward_proven']
    # Missing the entire island in the floor list would leave a closed
    # outer wire. Reverse adjacency must still detect the missing wire.
    bad=model()
    del bad['faces'][0]['edge_tags'][4:]
    assert not verify(bad)['outward_proven']
    orphan=verify(f, CUT+LEAVE[:1]+['GOTO/21,0,-1','GOTO/-21,0,-1'])
    assert not orphan['outward_proven']


def test_station_msys_rotation_is_inverted_before_binding():
    f=model()
    for item in f['faces']:
        x,y,z=item['normal']
        item['normal']=[x,z,-y]
    for e in f['edges']:
        e['vertices']=[[10+x,20+z,30-y] for x,y,z in e['vertices']]
    assert outward.bind(f,[1],(10.,20.,30.,1.,0.,0.,0.,0.,1.))==outward.bind(model(),[1],FRAME)
    assert not outward.bind(f,[1],FRAME)


def rounded(radius=6.,island=ISLAND):
    r=radius
    x,y=25-r,15-r
    corners=[(x,-y),(x,y),(-x,y),(-x,-y)]
    shape=[(-x,-15),(x,-15),(25,-y),(25,y),(x,15),(-x,15),(-25,y),(-25,-y)]
    f=model(shape,island)
    for i,c in enumerate(corners):
        f['faces'][3+2*i].update(uf_type=16,sense=-1,direction=[0,0,1],radius=r)
        for j,z in enumerate((-8,0)):
            edge=f['edges'][2+4*i+j]
            edge.update(circular=True,linear=False,arc_geometry=dict(
                center=[*c,z],axis=[0,0,-1],sweep_radians=math.pi/2,radius=r))
    return f


ROUND=['GOTO/21,0,-.5','GOTO/21,9,-.5',
       'CIRCLE/19,9,-.5,0,0,-1,2','GOTO/19,11,-.5','GOTO/-19,11,-.5',
       'CIRCLE/-19,9,-.5,0,0,-1,2','GOTO/-21,9,-.5','GOTO/-21,-9,-.5',
       'CIRCLE/-19,-9,-.5,0,0,-1,2','GOTO/-19,-11,-.5','GOTO/19,-11,-.5',
       'CIRCLE/19,-9,-.5,0,0,-1,2','GOTO/21,-9,-.5','GOTO/21,0,-.5']


def test_tangent_corner_envelope_is_a_real_target_not_an_enclosing_box():
    result=verify(rounded(),ROUND)
    assert result['outward_proven'], result
    layer=result['closed_outward']['layers'][0]
    assert len(layer['outer_wall_tags'])==8 and layer['islands']==1
    # The offset of a corner R6 is R2 for D6 plus 1 mm of side stock.
    assert not verify(rounded(),CUT)['outward_proven']
    assert not verify(model(),ROUND)['outward_proven']
    assert not verify(rounded(),ROUND[:2]+ROUND[3:])['outward_proven']
    assert not verify(rounded(5.5),ROUND)['outward_proven']
    assert verify(rounded(4.),CUT)['outward_proven']
    bad=rounded()
    bad['edges'][2]['arc_geometry']['sweep_radians']=3*math.pi/2
    assert not verify(bad,ROUND)['outward_proven']
    bad=rounded()
    bad['faces'][3]['sense']=1
    assert not verify(bad,ROUND)['outward_proven']
    bad=rounded()
    bad['edges'][3]['arc_geometry']['axis']=[0,1,0]
    assert not verify(bad,ROUND)['outward_proven']


def test_rounded_wall_arc_sweep_and_analytic_mid_move_contact():
    wrong=ROUND.copy()
    wrong[2]=wrong[2].replace(',-1,2',',1,2')
    assert not verify(rounded(),wrong)['outward_proven']
    loop=ROUND.copy()
    loop[2]+=',TIMES,2'
    assert not verify(rounded(),loop)['outward_proven']
    fillet=((19.,9.),6.,(1.,0.),(0.,1.),3)
    # A quadrant whose nearest approach to the fillet occurs
    # strictly inside the move. Its endpoints are both in the virtual box.
    p,q=(20.9,9.4),(19.4,10.9)
    arc=([19.4,9.4,-.5,0.,0.,-1.,1.5],0.,math.pi/2,'')
    lo,hi,rise=outward._sector_range(p,q,arc,fillet)
    assert lo==pytest.approx(6.-1.5-math.hypot(.4,.4)) and lo<4.
    assert hi==pytest.approx(6.-math.hypot(1.9,.4)) and hi>4.
    assert rise==pytest.approx(hi-lo)
