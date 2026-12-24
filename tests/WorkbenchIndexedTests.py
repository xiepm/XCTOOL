"""Geometric and review invariants for the indexed region route."""
import itertools
import json
import math
from pathlib import Path

import jsonschema
import numpy as np
import pytest

import WorkbenchFixedReport as report
import WorkbenchP4 as p4
import WorkbenchP4Recheck as qc
import WorkbenchPassages as ports
import WorkbenchRegions as regions
from WorkbenchOriginal import inclined_segment


@pytest.mark.parametrize('vec',[(.3,.18,1.),(-.65,.4,1.),(.91,-.2,.13),(0.,0.,-1.)])
def test_rotated_guard_and_passage(vec):
    axis=np.array(vec)/math.hypot(*vec)
    bounds=[-12.,35.,-9.,90.,97.,42.]
    basis,o,size=qc.oriented_box(bounds,axis)
    corners=np.array(list(itertools.product(*zip(bounds,bounds[3:]))))
    local=(corners-o)@np.array(basis).T
    np.testing.assert_allclose(local.min(axis=0),[10,10,16],atol=1e-7)
    np.testing.assert_allclose(local.max(axis=0)[:2],np.array(size[:2])-10,atol=1e-7)
    np.testing.assert_allclose(np.cross(*basis[:2]),axis,atol=1.e-7)
    u,v=map(np.array,p4.axes(axis))
    center=np.array([97.,-16.,23.])
    def sweep(xy):
        triangles=[center-x*axis+x*u+y*v for x,y in xy]
        return ports.check(triangles,dict(feature_id='F',axis=axis,center=center,diameter=8),.06)
    assert sweep([(4,-3),(4,3),(7,1)])['passed']
    assert not sweep([(-5,-3),(5,-3),(0,6)])['passed']


def test_inclined_span_and_setup_label():
    data=dict(axis=(.6,0,.8),depth=20.,diameter=8.,center=[10.,20.,8.])
    row=dict(kind='inclined_through_bore',dimensions=dict(nx_envelope_mm=26.))
    path=inclined_segment(row,data,'DRILLING')
    assert path['depth']==26.
    assert path['center']==pytest.approx([11.8,20.,10.4])
    assert report.setup_label(data['axis']).startswith('3+2')
    with pytest.raises(ValueError):report.setup_label([3.,4.,0])
    row['dimensions']['nx_envelope_mm']=20.
    with pytest.raises(ValueError):inclined_segment(row,data,'DRILLING')
    root=Path(__file__).resolve().parents[1]
    jsonschema.validate(json.loads((root/'examples/xc_indexed_axis.json').read_bytes()),
                        json.loads((root/'schemas/xc_fixed_axis.schema.json').read_bytes()))


def test_roof_needs_adjacency_and_complete_span(monkeypatch):
    monkeypatch.setattr('WorkbenchBracket.select_mill',lambda ref,d,w,f: (d,w))
    item=dict(kind='open_pocket',feature_id='A',dimensions=dict(seed_face_tags=[1]),face_tags=[1,2])
    bounds=[0,0,0,90,50,40]
    def plane(t,b,n,e):
        return dict(tag=t,uf_type=22,bounds=b,normal=n,edge_tags=e)
    faces={1:plane(1,[0,20,10,90,50,10],[0,0,1],[1,2,3,4]),
           2:plane(2,[0,20,10,90,20,30],[0,1,0],[4,5,6,7]),
           3:plane(3,[0,20,30,90,50,30],[0,0,-1],[7,8,9,10])}
    slot=regions.side_relief(item,faces,bounds,None)
    assert slot['axis']==(0,1,0) and slot['tool']==(31.,17.)
    assert regions.side_relief(item,faces,[0,0,0,95,50,40],None) is None
    faces[3]['edge_tags']=[11,8,9,10]
    assert regions.side_relief(item,faces,bounds,None) is None


def test_inclined_sweep_is_independent_of_face_ids_and_encounter_order():
    def bore(x,y,axis):
        return dict(kind='inclined_through_bore', dimensions=dict(entry_center_mm=[x,y,12.],
                    access_axis=axis,diameter_mm=7.,depth_mm=19.))
    one=(.6,0.,.8)
    two=(0.,.8,.6)
    a,b,c=bore(-11,32,one),bore(15,32+1.e-12,two),bore(44,-8,one)
    flat=dict(kind='planar_region')
    for mix in itertools.permutations([a,b,c]):
        for tag,row in enumerate(mix,70):row['face_tags']=[tag]
        before=[mix[0],flat,mix[1],mix[2]]
        result=regions.ordered_bores(iter(before))
        assert result==[a,flat,b,c]
        assert before==[mix[0],flat,mix[1],mix[2]]
        assert result[1] is flat and result[2]['dimensions']['entry_center_mm'][1]>32
    with pytest.raises(ValueError,match='重复'):
        regions.ordered_bores([a,dict(a,face_tags=[999])])
    with pytest.raises(ValueError,match='无效'):
        regions.ordered_bores([b,bore(math.nan,2,one)])


def test_untemplated_through_holes_use_geometry_without_crossing_a_family():
    def hole(n):
        return dict(feature_id='H_%d'%n,kind='through_bore',face_tags=[n],axis=[0,0,1])
    a,b,c=map(hole,[1,2,3])
    unrelated=dict(kind='blind_bore')
    faces=[dict(uf_type=16,tag=i,point=[x,0,0],direction=[0,0,1],
                bounds=[x-1,-1,0,x+1,1,12])for i,x in [(1,15),(2,-4),(3,-30)]]
    plan=dict(analysis=dict(faces=faces))
    assert list(regions.primary_bores([a,b,unrelated,c],plan))==[b,a,unrelated,c]
    assert list(regions.primary_bores([b,a,unrelated,c],plan))==[b,a,unrelated,c]
