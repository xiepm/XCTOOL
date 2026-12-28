"""Exercise the legacy bracket scheduler against the in-memory NX program tree."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/k) for k in ('src','runtime/xc','runtime/p08','tests')]
import WorkbenchBracket as bracket
import WorkbenchCatalogCutters as catalog
import WorkbenchNativeDrill as native
import WorkbenchOriginal as original
import WorkbenchP4 as p4
import WorkbenchP4Recheck as qc
import WorkbenchPassages as passages
import WorkbenchRegions as regions
import WorkbenchStations as stations
from WorkbenchStationsTests import Node,Tree


def tool(uid):
    return dict(selected_id=uid,dimensions_mm=dict(D=8.,FL=25.))


def hole(name,axis,d=4.):
    segment=dict(diameter=d,depth=7.,center=[0.,0.,0.],axis=list(axis))
    jobs=[]
    for i,kind in enumerate(('SPOT_DRILLING','DRILLING'),1):
        target=dict(feature_drill=True,segment=dict(segment),tool=tool(kind))
        jobs.append(dict(name=name+str(i),index=i,attempts=[],stage=dict(subtype=kind),targets=[target]))
    return dict(kind='through_bore' if axis==bracket.Z else 'radial_through_bore',
                segments=[segment],native=jobs)


def fixture(monkeypatch,tmp_path,misroute=False):
    tree=Tree()
    manual=Node(tree,'USER_PROGRAM',tree.root)
    original_op=Node(tree,'MANUAL',manual)
    ctx=tree.start()
    ctx.update(bounds=[0.,0.,0.,30.,25.,15.],body=NS(Tag=10),wp=NS(Tag=11),tool_readback=[],
               cfg=dict(mcs_origin=[1.,2.,3.]),info={})
    tree.setup.OutputClsf=lambda ops,fmt,path,units:Path(path).write_text(ops[0].Name)
    tree.nx.CAM.CAMSetup.OutputUnits=NS(Metric=1)
    side=NS(Tag=20)
    guards={bracket.Z:NS(Tag=101),bracket.Y:NS(Tag=102)}
    oriented=[]
    generated=[]
    def orient(root,nx,seg,ev):
        assert root is ctx and seg['local_origin']==ctx['cfg']['mcs_origin']
        oriented.append(seg['axis'])
        return ctx if seg['axis']==bracket.Z else dict(ctx,wp=side)
    def bind(local,nx,row,t,name,*other):
        return Node(tree,name,local['program'])
    def drill(local,nx,row,t,ev,seg,*,prepared_axis=None):
        axis=tuple(seg['axis'])
        assert local['oriented_guard'] and prepared_axis==axis
        assert local['fixtures']==[guards[axis]]
        assert local['wp'] is (side if axis==bracket.Y else ctx['wp'])
        assert stations.stored(local['program'])==axis
        ev.update(segment=seg,setup_axis=list(prepared_axis))
        if misroute and axis==bracket.Y:return Node(tree,ev['name'],ctx['program'])
        return bind(local,nx,row,t,ev['name'])
    def check(root,nx,op):
        generated.append(op.Name)
        return dict(length=2.,gouge=dict(completed=True,native_status='Checked',
                    diagnostics=dict(execution_observed=True,codes=[]),check_scope=dict(holder_requested=True)))
    monkeypatch.setattr(bracket,'cutters',lambda plan,g:(tool('rough'),tool('finish')))
    monkeypatch.setattr(catalog,'spec',lambda code:tool(code))
    monkeypatch.setattr('WorkbenchBracketPreflight.project',lambda *a:{})
    monkeypatch.setattr('WorkbenchRegionPlan.seal',lambda *a:None)
    monkeypatch.setattr('WorkbenchRegionPlan.bind_guard',lambda *a:None)
    monkeypatch.setattr(p4,'context',lambda *a:ctx)
    monkeypatch.setattr(p4,'virtual_base',lambda *a:guards[bracket.Z])
    monkeypatch.setattr(qc,'direction_guard',lambda part,nx,body,axis:guards[axis])
    monkeypatch.setattr(original,'orient',orient)
    monkeypatch.setattr(p4,'bind',bind)
    monkeypatch.setattr(p4,'bind_hole',bind)
    monkeypatch.setattr(native,'make',drill)
    monkeypatch.setattr(native,'linear_check',lambda *a:dict(return_verified=True))
    monkeypatch.setattr(p4,'checked_path',check)
    monkeypatch.setattr(p4,'verify',lambda ctx,ops,nx,folder,key,result:
                         result.update({key:dict(motion=dict(unresolved=[]))}))
    monkeypatch.setattr(regions,'scans',lambda *a:[dict(stock=0,missing=0,boundary_or_nonmanifold_edges=0,
                                                       faces={}) for _ in range(2)])
    monkeypatch.setattr(regions,'stamp',lambda *a:None)
    monkeypatch.setattr(passages,'verify',lambda *a:[])
    rows=[hole('SIDE',bracket.Y),hole('TOP',bracket.Z),hole('LARGE',bracket.Y,30.)]
    for index,row in enumerate(rows,1):
        row.update(feature_id='F%d'%index,face_tags=[index])
        row['segments'][0]['face_tag']=index
        for job in row['native']:job['targets'][0]['segment']['face_tag']=index
    def bind_once(part,body,items,nx):
        assert body==10 and len(items)==3
        return {q['segments'][0]['face_tag']:object() for q in items}
    monkeypatch.setattr(regions,'indexed_features',bind_once)
    def run():
        result,ops=bracket.run(tree.part,tree.nx,{},tmp_path,rows,dict(operations=[],rows=rows),{})
        assert ctx['fixtures']==[guards[bracket.Z]] and 'oriented_guard' not in ctx
        assert stations.stored(ctx['program'])==bracket.Z
        info=tree.publish(ops)
        assert manual.GetMembers()==[original_op] and original_op.Name=='MANUAL'
        return result,info
    return NS(run=run,generated=generated,oriented=oriented,rows=rows)


def test_bracket_web_large_bore_and_side_drills_share_second_station(monkeypatch,tmp_path):
    f=fixture(monkeypatch,tmp_path)
    result,info=f.run()
    assert f.oriented==[bracket.Z,bracket.Y]
    front,side=info['stations']
    assert front['label']=='OP10_FRONT（正面装夹）' and front['operations']==['SRC_TOP','TOP1','TOP2']
    assert side['label']=='OP20_YPOS（正Y装夹）'
    assert side['operations']==['SRC_WEB','SRC_BORE_R1','SIDE1','SIDE2']
    assert result['operations']==f.generated==front['operations']+side['operations']
    assert result['planar_recut']['version']==1
    bore,=f.rows[2]['native']
    attempt,=bore['attempts']
    assert bore['status']=='CHECKED'
    assert bore['name']==attempt['name']=='SRC_BORE_R1'
    assert bore['index']==attempt['index']==1
    assert bore['stage']==attempt['stage']==dict(template='hole_making',subtype='HOLE_MILLING',
                                                 title='定轴铣通孔',nx_subtype=True)
    for job in f.rows[0]['native']:
        ev,=job['attempts']
        assert tuple(ev['setup_axis'])==bracket.Y and ev['guard_tag']==102


def test_misrouted_native_drill_is_stopped_before_path_generation(monkeypatch,tmp_path):
    f=fixture(monkeypatch,tmp_path,misroute=True)
    with pytest.raises(ValueError,match='未进入当前装夹'):f.run()
    assert f.generated[-1]=='SRC_BORE_R1' and 'SIDE1' not in f.generated


@pytest.mark.parametrize('where',('large_axis','backing','spot_axis','drill_backing'))
def test_inconsistent_drill_or_support_is_rejected_before_cam(monkeypatch,tmp_path,where):
    f=fixture(monkeypatch,tmp_path)
    if where=='large_axis':f.rows[2]['segments'][0]['axis']=bracket.Z
    if where=='backing':f.rows[0]['segments'][0]['backing']=bracket.Z
    if where=='spot_axis':f.rows[0]['native'][0]['targets'][0]['segment']['axis']=bracket.Z
    if where=='drill_backing':f.rows[0]['native'][1]['targets'][0]['segment']['backing']=bracket.NY
    with pytest.raises(ValueError,match='装夹不符'):f.run()
    assert not f.generated and not f.oriented
