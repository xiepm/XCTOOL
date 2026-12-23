"""Regression checks with no Siemens session. Actual cut verification uses CouponReport."""
import math
import pytest
import WorkbenchP4Motion as motion
import WorkbenchCsvCycles as cycles
import WorkbenchCsvNotch as notch
import WorkbenchCatalogCutters as cutters
import WorkbenchStrategy as strategy
import WorkbenchXctool as xc
import xc_part_process_config as cfg
import xc_hole_tools as hole

def test_net_blank_requires_six_zero_offsets_and_model_bounds():
    bounds=[0,0,0,20,12,2]
    blk=dict(kind='auto_block',bounds=bounds[:],offsets={s+d:0. for s in ('Negative','Positive')for d in 'XYZ'})
    p=dict(analysis=dict(bounds=bounds),config=dict(setup_binding=dict(blank=blk)))
    assert cycles.net_block(p)
    blk['bounds'][3]+=.0025
    assert not cycles.net_block(p)
    blk['bounds']=bounds[:]
    blk['offsets']['NegativeY']=.0002
    assert not cycles.net_block(p)
    del blk['offsets']['NegativeY']
    assert not cycles.net_block(p)

def test_enlarged_cone_requires_all_trimmed_edges():
    edges=[]
    for z,r in [(7.8,4.),(8.,4.2)]:
        edges.append(dict(tag=len(edges),vertices=[[-r,0,z],[0,-r,z]],circular=True,
            arc_geometry=dict(center=[0,0,z],axis=[0,0,-1],radius=r,sweep_radians=math.pi/2)))
    for i in range(2):
        edges.append(dict(tag=i+2,linear=True,vertices=[edges[j]['vertices'][i] for j in [1,0]]))
    target=[-4.2,-4.2,7.8,0.,0.,8.]
    cone=dict(bounds=[v+(-.0025 if i<3 else .0025) for i,v in enumerate(target)],edge_tags=list(range(4)))
    def confirm():return notch.cone_bounds(dict(edges=edges),cone,target,0.,0.,4.)
    assert confirm()
    edges[0]['arc_geometry']['radius']+=.001
    assert not confirm()
    edges[0]['arc_geometry']['radius']=4.
    edges.pop()
    assert not confirm()

def test_fractional_helix_still_requires_complete_finish_and_radial_clearance():
    lines=['CUTCOM/LEFT,2','GOTO/1,0,0','CIRCLE/0,0,-4.45,0,0,-1,1,TIMES,5','GOTO/0,-1,-4.45','GOTO/2,0,-4.45']
    for x,y in [(0,-2),(-2,0),(0,2),(2,0)]:
        lines.extend(['CIRCLE/0,0,-4.45,0,0,-1,2','GOTO/%s,%s,-4.45'%(x,y)])
    def validate(seq):motion.spiral_finish(seq,0,len(seq),[0,0,0],2,4.45)
    validate(lines)
    with pytest.raises(ValueError):validate(lines[:-2])
    for index,bad in [(2,'CIRCLE/0,0,-4.45,0,0,1,1,TIMES,5'),
                      (1,'GOTO/1,0,-1'),(3,'GOTO/0,-1.002,-4.45'),(5,'CIRCLE/1,0,-4.45,0,0,-1,2')]:
        sample=lines[:];sample[index]=bad
        with pytest.raises(ValueError):validate(sample)

def test_cone_pair_no_diameter_only_substitution():
    ref=xc.item(cfg,'tool_library','installed::XCWB_V9_Complex')
    catalog=hole.catalog(ref['path'])
    row=dict(kind='cone_bottom_bore',stages=[dict(subtype=t)for t in ('SPOT_DRILLING','DRILLING')],
             dimensions=dict(cone_face_tags=[1]))
    seg=dict(axis=[0,0,1],diameter=2.9,depth=4.,center=[0.,0.,4.])
    def fit(degrees):
        f=dict(uf_type=17,radius2=math.radians(degrees/2),point=[0,0,0],radius=1.45,sense=-1)
        return cutters.cone_pair(ref,row,[seg],catalog,{1:f})
    assert fit(118) is None
    pair=fit(120)
    assert pair['DRILLING'][0]['name']=='Z2.9'
    assert pair['DRILLING'][1]==pytest.approx(4+1.45/math.tan(math.pi/3))
    seg['depth']=400.;seg['center'][2]=400.
    assert fit(120) is None

def test_equivalence_never_trusts_name_or_modified_digest():
    a=xc.item(cfg,'tool_library','installed::FBSJ自动钻孔刀库')
    b=xc.item(cfg,'tool_library','installed::FBSJ自动钻孔刀库_1')
    mapper=strategy.CutterMap(cfg,b)
    proof=mapper.transfer(a['name'],'D100',a['sha256'])
    assert strategy.check_pair(proof,proof['source'],'D100')
    assert not strategy.check_pair(dict(proof,spec='0'*64),proof['source'],'D100')
    with pytest.raises(ValueError):mapper.transfer(a['name'],'D100','0'*64)

def test_standalone_hole_library_policy_is_pinned():
    import WorkbenchCsvBores as bores
    policy=cfg.MAIN_LIBRARY_POLICIES['hole']
    assert bores.library_policy(policy)
    assert not bores.library_policy(dict(policy,evidence=dict(sha256='0'*64)))

def test_programmed_stock_overrides_clean_sampling_and_preserves_native_warning():
    import WorkbenchCurrent as wc
    def step(name,kind,side,floor,feature='hole',retained=True):
        return dict(name=name,feature=feature,retained=retained,source=dict(process_type=kind),
                    actual=dict(side_stock=side,floor_stock=floor),gouge={},length=1.)
    steps=[step('rough','503',.3,.2),step('finish','503',0.,0.),
           step('wall','106',0.,.1,'wall'),step('base','13',0.,.01,'pocket')]
    data=dict(rows=[],csv_frame=dict(steps=steps))
    assert list(dict(wc.finish_allowances(data)))==['base']
    steps.append(step('final','503',.05,0.))
    steps.append(step('rejected','503',0.,0.,retained=False))
    msgs=dict(wc.finish_allowances(data))
    assert '0.05' in msgs['final'] and '0.01' in msgs['base']
    warnings=wc.summarize(data)['warnings']['final']
    assert len(warnings)==2 and warnings[-1]==msgs['final']
