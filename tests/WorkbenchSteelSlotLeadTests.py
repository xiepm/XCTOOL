"""FBSJ-45 two-wall finish. Recorded NX 2412 centreline, no CAM session required."""
import hashlib
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/p) for p in ('src','runtime/xc','runtime/p08')]
import WorkbenchCsvFrame as frame
import WorkbenchCsvMilling as milling
import WorkbenchP4Motion as motion

PATH="""TOOL PATH/CV_01_03,TOOL,SRC_AT007
TLDATA/MILL,3.0000,0.0000,75.0000,0.0000,0.0000
MSYS/0.0000,0.0000,9.3970,1.0000000,0.0000000,0.0000000,0.0000000,1.0000000,0.0000000
$$ centerline data
PAINT/PATH
PAINT/SPEED,10
LOAD/TOOL,5,ADJUST,5
PAINT/COLOR,186
RAPID
GOTO/0.6046,16.8454,10.0000,0.0000000,0.0000000,1.0000000
PAINT/COLOR,211
RAPID
GOTO/0.6046,16.8454,-2.8870
PAINT/COLOR,42
FEDRAT/MMPM,720.0000
GOTO/0.6046,16.8454,-3.3870
CUTCOM/LEFT,5,XYPLAN
GOTO/0.5525,16.5500,-3.3870
GOTO/0.5525,16.3500,-3.3870
CIRCLE/0.5525,15.3500,-3.3870,0.0000000,0.0000000,-1.0000000,1.0000,0.0200,0.5000,3.0000,0.0000
GOTO/-0.4475,15.3500,-3.3870
PAINT/COLOR,31
FEDRAT/800.0000
GOTO/-0.4475,-15.3500,-3.3870
PAINT/COLOR,37
CIRCLE/0.5525,-15.3500,-3.3870,0.0000000,0.0000000,-1.0000000,1.0000,0.0200,0.5000,3.0000,0.0000
GOTO/0.5525,-16.3500,-3.3870
CUTCOM/OFF
GOTO/0.8479,-16.2979,-3.3870
PAINT/COLOR,36
GOTO/-0.8479,-16.2979,-3.3870
CUTCOM/LEFT,5,XYPLAN
PAINT/COLOR,42
FEDRAT/720.0000
GOTO/-0.5525,-16.3500,-3.3870
CIRCLE/-0.5525,-15.3500,-3.3870,0.0000000,0.0000000,-1.0000000,1.0000,0.0200,0.5000,3.0000,0.0000
GOTO/0.4475,-15.3500,-3.3870
PAINT/COLOR,31
FEDRAT/800.0000
GOTO/0.4475,15.3500,-3.3870
PAINT/COLOR,37
CIRCLE/-0.5525,15.3500,-3.3870,0.0000000,0.0000000,-1.0000000,1.0000,0.0200,0.5000,3.0000,0.0000
GOTO/-0.5525,16.3500,-3.3870
GOTO/-0.5525,16.5500,-3.3870
CUTCOM/OFF
GOTO/-0.6046,16.8454,-3.3870
GOTO/-0.6046,16.8454,-2.8870
PAINT/COLOR,211
RAPID
GOTO/-0.6046,16.8454,10.0000
PAINT/SPEED,10
PAINT/TOOL,NOMORE
END-OF-PATH
"""


def bind(ev,path):
    digest=hashlib.sha256(path.replace('\n','\r\n').encode('gb18030')).hexdigest()
    ev['clsf_sha256']=ev['full']['source_sha256']=digest
    return path.splitlines()[1:]


@pytest.fixture(params=['0a05dbef724b','82dd60aca403'])
def steel(request):
    digest,=[h for h in frame.FRAME6 if h.startswith(request.param)]
    _,row,values=frame._bound_rows(digest)[908]
    src=dict(title=values['name'],subtype=values['subtype'],template=values['template'],tool=values['tool_name'],
             line=908,row_sha256=row,csv_sha256=digest,nx_subtype=True,unique_tool=True,parameter_source=values,
             native_sha256='934c84d156d76cd4feeb268ab1eb33bf60fc08d7f862df9e9cd877e6c144b221',
             process_type='503',nx_builder='VolumeBased25DMillingOperationBuilder')
    proof=dict(allowances=dict(PartStock=0.,FloorStock=0.,WallStock=0.,CheckStock=0.),matched=True,passed=True,
               guard_tags=[42],part_tags=[21],motions=18,gouge=dict(holder_collisions=0,gouges=0))
    writes=dict(top_offset=0.,bottom_offset=0.,depth_per_cut=4.,cut_feed=800.)
    actual=dict(writes,area=[11],part=[21],walls=[],walls_only=False,auto_wall=True,side_stock=.05,floor_stock=.01,
                offset=0.,spindle_rpm=3200.)
    uid=frame.FBSJ6+':42:19317'
    ev=dict(name='CV_01_03',mcs_origin=[0.,0.,9.397],source=src,tool=uid,geom_tags=[11],builder=src['nx_builder'],
            actual=actual,writes=writes,full=proof,retained=True)
    tool=dict(name='SRC_AT007',parameters=dict(TlNumberBuilder=5,TlAdjRegBuilder=5,TlDiameterBuilder=3.,
              TlCor1RadBuilder=0.,TlHeightBuilder=75.),assembly=dict(native_verified=True,builder_readback_matches=True),
              source_id=uid,source_metadata=dict(source_id=uid),source_name='E3')
    lines=bind(ev,PATH)
    assert ev['clsf_sha256']=='317ccf0eb5f6d8eeef02f2a67ade0b10d768afd75c94f8caf697ef2b2a7b94d1'
    return ev,tool,lines


def test_verified_pair_and_combined_modal_load(steel):
    ev,tool,lines=steel
    assert milling.finish_register(lines,ev,tool)==5
    modal=[s for s in lines if s.startswith('LOAD/')]
    merged=[s for s in lines if s not in modal]
    result=motion.frame_centerline(merged,tool,ev,modal_load=modal)
    assert result['sequences']==2 and result['nominal_centerline']
    assert not result['controller_compensation_verified']
    for bad in (None,[],['LOAD/TOOL,5,ADJUST,3']):
        with pytest.raises(ValueError):
            milling.finish_register(merged,ev,tool,bad)


@pytest.mark.parametrize('old,new',[
    ('720.0000','719.0000'),('800.0000','720.0000'),
    ('LEFT,5','LEFT,4'),('CUTCOM/OFF','CUTCOM/RIGHT'),
    ('16.5500','16.5900'),('16.3500','16.3490'),
    ('GOTO/0.5525,16.5500,-3.3870\n',''),
    ('GOTO/0.5525,16.5500','RAPID\nGOTO/0.5525,16.5500'),
    ('GOTO/0.5525,16.5500','GOTO/0.5525,16.5800,-3.3870\nGOTO/0.5525,16.5500'),
    ('CIRCLE/0.5525,15.3500','CIRCLE/0.5525,15.3600'),
    ('-1.0000000,1.0000','1.0000000,1.0000'),
    ('-1.0000000,1.0000','-1.0000000,0.9990'),
    ('-1.0000000,1.0000','-1.0000000,nan'),
    ('GOTO/-0.4475,-15.3500','GOTO/-0.4000,-15.3500'),
    ('GOTO/0.4475,15.3500','GOTO/0.4575,15.3500'),
    ('GOTO/-0.5525,16.5500','GOTO/-0.5525,16.5400'),
    ('GOTO/0.5525,16.3500,-3.3870','GOTO/0.5525,16.3500,-3.3880'),
    ('-2.8870','-2.4880'),('0.6046,16.8454','0.5954,16.8454'),
    ('GOTO/0.8479,-16.2979','GOTO/0.8479,-16.1979'),
    ('GOTO/0.5525,16.5500','GOTO/inf,16.5500'),
    ('GOTO/0.5525,16.5500','GOTO/NaN,16.5500'),
    ('MSYS/0.0000','MSYS/1.0000'),
])
def test_unsafe_geometry_rejected_even_with_matching_hash(steel,old,new,monkeypatch):
    ev,tool,_=steel
    # The combined/single-op test binds both real libraries. Only the path
    # changes here, so avoid reparsing the full catalogue on each mutation.
    monkeypatch.setattr(milling,'bound_25d',lambda entry:(ev['tool'],3.))
    assert old in PATH
    lines=bind(ev,PATH.replace(old,new,1))
    with pytest.raises(ValueError):
        milling.finish_register(lines,ev,tool)


def test_depth_envelope_and_verified_replay(steel):
    ev,tool,lines=steel
    # A uniformly shifted path preserves all XY, Z deltas and feeds.
    def shift(z,entry):return PATH.replace('-3.3870',z).replace('-2.8870',entry)
    with pytest.raises(ValueError,match='复验'):
        milling.finish_register(shift('-3.4000','-2.9000').splitlines()[1:],ev,tool)
    with pytest.raises(ValueError,match='下刀量'):
        milling.finish_register(bind(ev,shift('-4.4000','-3.9000')),ev,tool)
    bind(ev,PATH)
    ev['full']['guard_tags']=[]
    with pytest.raises(ValueError):
        milling.finish_register(lines,ev,tool)
