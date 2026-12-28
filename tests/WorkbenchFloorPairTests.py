"""Test double-pass indexed stock, including conditional dispatch and replay binding."""
import json
from copy import deepcopy

import pytest

import WorkbenchCatalogCutters as catalog
import WorkbenchDatum as datum
import WorkbenchFloorPair as fp
import WorkbenchIndexed as ix
import WorkbenchMaterial as material
import WorkbenchPreflight as pre


def synthetic():
    def mill(d, role, index):
        return dict(name=f'D{d}-'+role, sourcekind='flat', sha256=catalog.V9,
                    teeth=2, dimensions_mm=dict(D=float(d), R=0., L=75., FL=50.),
                    selected_id=f'{catalog.V9}:{index}:{index*101}')

    mills = [mill(6, '粗', 12), mill(6, '精', 33), mill(2, '精', 41)]
    faces = [dict(tag=t, normal=ix.Z, uf_type=22, bounds=[x, 0., 4., x+15., 27., 4.])
             for t, x in [(76, -9.), (81, 20.)]]
    a = dict(faces=faces, bounds=[-12., -6., -20., 42., 40., 11.])
    cfg = dict(spindle_rpm=3000., cut_feed=600., approach_feed=150., retract_feed=600., depth_per_cut=1., stepover=3., stock_top=.7, finish_allowance=.2,
               setup_binding=dict(blank=dict(kind='auto_block', bounds=[-13., -7., -20., 43., 41., 11.7])))
    items = [dict(kind='open_pocket', dimensions=dict(seed_face_tags=[t], width_mm=15., length_mm=27.,
                                                       inner_radius_mm=4.), face_tags=[t, t+1])
             for t in (76, 81)]
    job = dict(strategy='prismatic', items=items, floors=[76, 81], large=[], shell=[], holes=[],
               fixtures=[dict(station=1, axis=ix.Z, support=ix.Z, guard_tag=550)],
               cuts={t['name']:t for t in mills}, axes=[ix.Z])
    r = dict(config=cfg, analysis=a)
    _, job['bulk'] = fp.plan(r, job, mills)
    return r, job, mills


def test_no_higher_stepdown_or_shared_tool():
    r, job, mills = synthetic()
    assert job['bulk'] == dict(rough='D6-粗', finish='D6-精', allowance=.2, stepdown=1.)
    assert not fp.active(dict(job, strategy='channel'))
    assert not fp.eligible(dict(job, shell=[51]))
    assert not fp.eligible(dict(job, floors=[]))
    for change in (
        lambda r, j, m: m.pop(0), lambda r, j, m: m.append(m[0]),
        lambda r, j, m: m[0].update(selected_id=m[1]['selected_id']),
        lambda r, j, m: m[0].update(sha256='a'*64),
        lambda r, j, m: m[1]['dimensions_mm'].update(FL=19.),
        lambda r, j, m: j['items'][1]['dimensions'].update(inner_radius_mm=3.),
        lambda r, j, m: j['items'][1]['dimensions'].update(width_mm=8.),
        lambda r, j, m: j['floors'].append(82),
        lambda r, j, m: r['config'].update(finish_allowance=.0),
        lambda r, j, m: r['config']['setup_binding']['blank']['bounds'].__setitem__(5,80.),
        lambda r, j, m: r['analysis']['faces'][0].update(normal=ix.BACK),
    ):
        case = deepcopy((r,job,mills))
        change(*case)
        with pytest.raises(ValueError):
            fp.plan(*case)


def test_preview_and_legacy_routing():
    r, job, _ = synthetic()
    preview={}
    check=pre.candidate_check(None,r,job,preview=preview)
    assert check['allowed'] and not check['production_release']
    planned=[item['record'] for item in check['items']]
    assert [(i['name'], i['tool'], i['allowance'], i['conditional']) for i in planned] == [
        ('SRC_FRONT', 'D6-粗', .2, False), ('FINISH_FRONT', 'D6-精', 0., False),
        ('REST_LANDS', 'D2-精', 0., True)]
    assert [i[0] for i in preview[ix.Z]] == [r['name'] for r in planned]
    assert job.get('initial_faces') is None
    assert 'D6-粗' in next(ix.preview(job, ix.Z))[1]
    del job['bulk']
    events=[]
    ix.regions(job, ix.Z, lambda *a, **kw:events.append(a), lambda:set())
    assert events == [('SRC_FRONT','D6-精')]


def capture(stock):
    r, job, _ = synthetic()
    entries=[]
    def mill(name, cutter, tags=()):
        t=job['cuts'][cutter]
        ev=dict(name=name,tool=t['selected_id'], retained=True, guard_tag=550, axis=ix.Z,
                face_tags=list(tags))
        row={}
        fp.apply(job,name,t,row,ev)
        if name=='FINISH_FRONT':
            assert row['ipw_rest']
        entries.append(ev)
    ix.regions(job, ix.Z, mill, lambda:{76,81}, after_finish=lambda: stock)
    names = [e['name'] for e in entries]
    initial=dict(status='MESH_GENERATED',operations=[dict(name='SRC_FRONT',status='GENERATED')],
                 profile=material.multiside_initial_profile(),mesh=dict(file_sha256='b'*64),production_release=False,
                 residual=dict(faces={'76':{},'77':{},'81':{},'82':{}}))
    after=dict(status='MESH_GENERATED',operations=[dict(name=n,status='GENERATED')for n in names[:2]],
               mesh=dict(file_sha256='c'*64),production_release=False,motion=dict(unresolved=[]))
    files={'original/material.json':initial,'floor_finish/material.json':after}
    for name,off in [('comparison.json',.18), ('fine.json',.06)]:
        files['floor_finish/'+name] = dict(mesh_sha256='c'*64, offset_mm=off,missing=0,
                boundary_or_nonmanifold_edges=0,faces={str(i):dict(count=2,stock=[1] if i in stock and off==.06 else [])
                                                      for i in (76,77,81,82)})
    after['residual']=files['floor_finish/comparison.json']
    state = dict(multiside=job,operations=names+['DRILL'],auxiliary=entries,original=initial,
                 final_verification='cleanup', original_operations=['SRC_FRONT'], floor_finish=after)
    rows=[]
    for e in entries:
        a=e.get('rough_allowance_mm',0.)
        rows.append(dict(id=e['name'], record=dict(builder='CavityMillingBuilder',kind='flat',
                     tool_id=e['tool'],ipw_check=True,allowance=a,wall_stock=a,floor_stock=a),
                     ncm=dict(fields={'Root.CollisionCheck':True,'Root.InitialType':0,'Root.FinalType':0,
                                      'Root.TransferWithinLevelsType':3,'TransferBetweenRegionsBuilder.Type':0}),
                     native=[dict(id=351,value=int(e['name']=='FINISH_FRONT')),dict(id=304,value=1)]))
    def read(name,digest):
        if name.endswith('/final_ipw.json'):
            assert digest==('b' if name.startswith('original') else 'c')*64
        else:
            return json.dumps(files[name])
    return state,read,dict(operations=rows)


@pytest.mark.parametrize('stock,tags',[(set(),[]),({77},[76]),({81},[81]),({76,82},[76,81])])
def test_stock_drives_d2_and_checkpoint(stock,tags):
    s,read,a=capture(stock)
    assert [v['name'] for v in s['auxiliary']] == ['SRC_FRONT','FINISH_FRONT']+(['REST_LANDS'] if tags else [])
    assert s['auxiliary'][-1]['face_tags']==tags
    assert datum._stock_checkpoint(s,read,a)==(1,material.multiside_initial_profile())


def test_tampered_pair_cannot_recalculate():
    state,read,audit=capture({81})
    for mutate in (
        lambda s,a:s['operations'].insert(1, 'DRILL'),
        lambda s,a:s['multiside']['fixtures'][0].update(guard_tag=0),
        lambda s,a:s['auxiliary'][1].update(tool=s['auxiliary'][0]['tool']),
        lambda s,a:s['auxiliary'][1].update(retained=False),
        lambda s,a:s['auxiliary'][2].update(face_tags=[76]),
        lambda s,a:s['multiside'].update(large=[76]),
        lambda s,a:s['original_operations'].append('FINISH_FRONT'),
        lambda s,a:a['operations'][0]['record'].update(wall_stock=.15),
        lambda s,a:a['operations'][1]['native'][0].update(value=0),
        lambda s,a:a['operations'][1]['native'][0].update(value=True),
        lambda s,a:a['operations'][1]['record'].update(ipw_check=False),
        lambda s,a:a['operations'][0]['ncm']['fields'].update({'Root.TransferWithinLevelsType':8}),
        lambda s,a:a['operations'][1]['native'][1].update(value=4),
    ):
        s,a=deepcopy((state,audit))
        mutate(s,a)
        with pytest.raises(ValueError):
            datum._stock_checkpoint(s,read,a)
