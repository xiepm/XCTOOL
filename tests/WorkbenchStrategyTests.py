"""Regression coverage for the portable table search and constrained substitutions."""
import copy
import pytest
import WorkbenchQuick as quick
import WorkbenchMatch as match
import WorkbenchStrategy as strategy
import WorkbenchCsv as csv
import WorkbenchCsvFrame as frame
import WorkbenchCsvDrills as drills
import WorkbenchXctool as xc
import xc_part_process_config as cfg

@pytest.fixture(scope='module')
def catalog():
    db,inv=match.catalog(cfg,{})
    assert inv['unique']==40 and not inv['skipped'] and inv['rows']==5273
    return db

def test_complete_inventory(catalog):
    types=csv.native_map()
    blocks=[b for m,t in catalog.values()for b in t.get('blocks',[])]
    assert len(blocks)==1588 and all(b['row_lines'] for b in blocks)
    refs=[]
    for m,t in catalog.values():
        rows=csv.validate_rows(m,t,match.checked(m))
        for line,row in rows.items():
            key=csv.native_key(row)
            assert key in types
            if key!=(row['fields']['template'],row['fields']['subtype']):
                refs.append((m['name'],line))
                other=dict(row,source=dict(row['source'],sha256='0'*64))
                assert key!=csv.native_key(other)
    assert len(refs)==14
    assert refs.count(('模圣零件编程示范配置',171))==1

def test_steel_contour_is_pinned(catalog):
    rim=drills.rim
    _,tab=catalog['hole',rim.STEEL]
    for line in (770,782,794):
        group,=[b for b in tab['blocks']if b['source']['line']==line]
        assert group['row_lines']==[line+8]
        row,=[s for s in tab['rows'] if s['source']['line']==line+8]
        assert row['source']['row_sha256']==rim.CONTOUR
        assert row['fields']['tool_name']=='DJ6' and row['fields']['subtype']=='PLANAR_CHAMFER'

@pytest.mark.parametrize('mat,fixture,hole',[
    ('45钢','反面','钢件反面'),('钢件','磁台','钢件磁台'),
    ('AL6061','吸盘','铝材吸盘'),('铝件','虎钳','铝材')])
def test_automatic_presets(mat,fixture,hole):
    original={'events':[]}
    plan=quick.proposal(cfg,original,dict(material=mat,fixture=fixture))
    assert original=={'events':[]}
    assert plan['xc_selection']['hole']['name']==hole
    assert strategy.rear(plan)==(hole=='钢件反面')

def test_conflicts_never_rebind_explicit_resources():
    saved=quick.proposal(cfg,{'events':[]})
    old=copy.deepcopy(saved)
    for args in (dict(material='钢件'),dict(fixture='虎钳'),dict(material='钢铝')):
        with pytest.raises(ValueError):quick.proposal(cfg,saved,args)
    assert saved==old

def test_cutter_proof_and_limits(catalog):
    source,= [m for m,t in catalog.values()if m['name']=='铝件编程配置-吸盘2-9']
    target=xc.item(cfg,'tool_library','installed::XCWB_V9_Complex')
    mapping=strategy.CutterMap(cfg,target)
    for before,after in (('D10','D10-粗'),('E10','D10-精'),('E6','D6-精')):
        q=mapping.bind(source,before,dict(depth_mm=14,width_mm=20))
        assert q['target_name']==after and strategy.check_pair(q,q['source'],before)
        assert not strategy.check_pair(dict(q,target=q['target']+'1'),q['source'],before)
        assert not strategy.check_pair(dict(q,target_name='bad'),q['source'],before)
    for depth,width in ((51,20),(12,9),(0,12)):
        with pytest.raises(ValueError):mapping.bind(source,'D10',dict(depth_mm=depth,width_mm=width))
    assert mapping.bind(source,'D12',dict(depth_mm=10,width_mm=20))['target_name']=='D12-粗'
    with pytest.raises(ValueError):mapping.bind(source,'D12',dict(depth_mm=10,width_mm=12))

def test_choice_is_qualified_and_transparent():
    def option(name,tools,finish=True,stock='0',ok=True,level='P3'):
        stages=[dict(tool=t,title='精铣' if finish else '粗铣',line=i,
            parameter_source=dict(side_stock=stock,floor_stock=stock)) for i,t in enumerate(tools)]
        r=dict(name=name,source=dict(line=1),level=level,dimensions={},stages=stages)
        return r,dict(name=name,sha256=name),ok,''
    options=[option('A','A',ok=False),option('B','C',False),option('C','A',stock='0.4'),
             option('D','AA'),option('E','AB'),option('F','A',stock='-200')]
    chosen,notes=strategy.choose(options,{})
    assert chosen['name']=='D'
    assert sum(n['selected']for n in notes)==1
    assert next(n for n in notes if n['table']=='F')['score']['final_allowance_mm'] is None
    assert strategy.choose(options+[option('指定','AB',level='P1')],{})[0]['name']=='指定'

def test_no_shuffle_across_shared_areas():
    faces={i:dict(bounds=[x,0,0,x+1,2,3],uf_type=22,normal=[0,0,1]) for i,x in enumerate((0,10,5,15))}
    rows=[dict(kind='capsule_slot',face_tags=[i],dimensions=dict(seed_face_tags=[i]),level='P1',
               source=dict(sha256=next(iter(frame.V9))),stages=[dict(tool=t,unique_tool=True,process_type='301')])
          for i,t in enumerate('ABAB')]
    assert strategy.optimize_chains(rows,faces)==[rows[i]for i in (0,2,1,3)]
    faces[2]['bounds']=faces[1]['bounds']
    assert strategy.optimize_chains(rows,faces)==rows
