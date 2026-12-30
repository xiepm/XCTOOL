"""Non-native regressions for coupled front / back roughing and the failure evidence."""
import hashlib
import json

import pytest

import WorkbenchIndexed as ix
import WorkbenchIntersection as review
import WorkbenchRoughStock as stock


def opposed():
    return dict(strategy='opposed', floors=[1], bevels=[], marking_floors=[],
                shell_groups={}, flat=[], port_routes={'P':{}},
                large=[dict(feature_id='P', face_tags=[3])], rear_faces=[2],
                bulk={'rough':'D8-粗'})


def test_intersection_reserve_never_overrides_a_request_or_increases_cuts():
    c = dict(finish_allowance=.2, automatic=True, depth_per_cut=1., stepover=4.)
    assert stock.opposed(c,opposed()) == (.4,.2)
    assert stock.opposed(c,{}) == (1.,.2)
    assert stock.opposed(c,dict(opposed(),large=[])) == (1.,.2)
    assert stock.opposed(dict(c,automatic=False),opposed()) == (.2,)
    assert stock.opposed(dict(c,finish_allowance=1.5,depth_per_cut=2.),opposed()) == (1.5,)
    assert stock.opposed(dict(c,depth_per_cut=.25),opposed()) == (.2,)
    with pytest.raises(ValueError):
        stock.opposed(dict(c,finish_allowance=1.5),opposed())


def test_drill_between_roughing_and_finishing_in_each_setup():
    job = opposed()
    calls = []
    for axis in (ix.Z,ix.BACK):
        ix.regions(job,axis,lambda n,*args,**kw:calls.append(n),
                   lambda:calls.append('IPW') or {1,2},
                   lambda:calls.append('pilot+shoulder'),cut_bores=lambda:calls.append('drill'))
    assert calls == ['SRC_FRONT','IPW','pilot+shoulder','drill','FINISH_FRONT','REST_LANDS',
                     'SRC_BACK','drill','FINISH_BACK']


def test_rollback_localizes_unchanged_mesh_and_real_cl_line(tmp_path):
    cls = tmp_path/'original.cls'
    cls.write_bytes(b'TOOL PATH/ignored,TOOL,C1\nGOTO/1,2,3\nTOOL PATH/rough,TOOL,C2\nRAPID\nGOTO/0,0,2\nGOTO/0,0,1\nFEDRAT/150\n')
    digest = lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
    mesh = tmp_path/'original'/'final_ipw.json'
    mesh.parent.mkdir()
    mesh.write_text(json.dumps({'triangles':[[[1,0,0],[0,1,0],[0,0,1]]]}))
    scan = dict(boundary_or_nonmanifold_edges=3,mesh_sha256=digest(mesh))
    stage = dict(residual=scan,clsf_sha256=digest(cls),motion={'operations':{
        'rough':dict(error='pending L4',closed_outward={'status':'unknown','reason':'<review>'})}})
    (tmp_path/'stages.json').write_text(json.dumps(dict(original=stage)))
    plan = {'face_review':{'preparation':dict(before=238,after=213,tolerance_mm=.001)}}
    (tmp_path/'plan.json').write_text(json.dumps(plan))
    html = review.rolled_back(tmp_path,ValueError('<unsafe>')).read_text('utf8')
    assert all(s in html for s in ('▶ L4  GOTO/0,0,1','238 → 213','共用三角形 1','&lt;unsafe&gt;','&lt;review&gt;'))
    assert '<unsafe>' not in html and '已证实由内向外' not in html
    assert digest(mesh) == scan['mesh_sha256'] and digest(cls) == stage['clsf_sha256']
    assert '不符' in review.excerpt(cls,'0'*64,'pending L3')
    assert '不符' in review.edge_detail(mesh,dict(scan,mesh_sha256='0'*64))


def test_existed_program_requires_live_geometry_and_blank(monkeypatch):
    from types import SimpleNamespace as NS
    import sys
    import WorkbenchLedger as book
    import WorkbenchAutoCam as auto
    part = NS(Tag=7)
    target = NS(Tag=11,OwningPart=part,IsSolidBody=True)
    part.Bodies = [NS(Tag=9),target]
    binding = dict(mcs_origin=[1,2,3],fixture_offset=1,blank=dict(kind='auto_block',bounds=[0,0,0,9,8,7]))
    stamp = book._stock(dict(config=dict(setup_binding=binding)))
    calls = []
    def lookup(p, **kw):
        calls.append(kw)
        return book.Book('ready' if kw.get('analysis') else 'review',batches=('XC_test',),
                         verified=bool(kw.get('analysis')),stock_sha256=stamp)
    def read(p, setup_binding):
        assert p is part and setup_binding is binding
        return dict(analysis=dict(part_tag=p.Tag,body_tag=11,faces=[1]))
    def join(b,analysis):
        assert b is target and 'edges' not in analysis
        analysis['edges'] = [dict(tag=41,face_tags=[1])]
    backend = NS(analyze=read,enrich=join)
    monkeypatch.setitem(sys.modules, 'xc_part_autocam_ui',
                        NS(_load_api=lambda:NS(_local_module=lambda key:backend)))
    monkeypatch.setattr(auto, 'setup_values', lambda p,nx:dict(setup_binding=binding))
    monkeypatch.setattr(book, 'load', lookup)
    assert book.current_review(part,None).verified
    assert calls[0]['verify_paths'] is False and calls[1]['analysis']['faces'] == [1]
    assert calls[1]['analysis']['edges'] == [dict(tag=41,face_tags=[1])]
    binding['fixture_offset'] = 2
    assert not book.current_review(part,None).verified and len(calls) == 3
    binding['fixture_offset'] = 1
    target.OwningPart = NS(Tag=8)
    assert not book.current_review(part,None).verified and len(calls) == 4
