"""Check bracket operation preview against the in-memory CAM scheduler."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/k) for k in ('src','runtime/xc','runtime/p08','tests')]
import WorkbenchBracket as bracket
import WorkbenchCatalogCutters as catalog
import WorkbenchCurrent as current
import WorkbenchMachine as machine
import WorkbenchOriginal as original
import WorkbenchP4 as p4
import WorkbenchP4Recheck as qc
import WorkbenchProcess as process
import WorkbenchRegions as regions
import WorkbenchStations as stations
from WorkbenchBracketStationTests import fixture as make_schedule,tool


def fixture(monkeypatch,tmp_path):
    schedule=make_schedule(monkeypatch,tmp_path)
    for i,row in enumerate(schedule.rows,1):
        row.update(feature_id='H_%03d'%i,level='P4',axis=row['segments'][0]['axis'])
        for job in row['native']:
            job['name']='SRC_%03d_%02d'%(i,job['index'])
            job['stage'].update(template='ms_cam_hole',native_sha256='a'*64)
            job['targets'][0]['tool']['name']='D4'
    plan=dict(process_lookup=dict(items=schedule.rows+[dict(level='REF')]))
    monkeypatch.setattr(p4,'build',lambda p:[it for it in p['process_lookup']['items'] if it['level']=='P4'])
    monkeypatch.setattr(original,'prepare',lambda p,rows:None)
    monkeypatch.setattr(original,'register',lambda *a:pytest.fail('preview may not register NX resources'))
    monkeypatch.setattr(bracket,'cutters',lambda p,g:(dict(tool('rough'),name='D8-R'),dict(tool('finish'),name='D8-F')))
    monkeypatch.setattr(catalog,'spec',lambda code:dict(tool(code),name='CAT_'+code))
    return schedule,plan,stations.PreviewNames(None)


@pytest.mark.parametrize('sides',[(),(bracket.NX,),(bracket.X,),(bracket.NX,bracket.X)])
def test_preview_and_scheduler_agree_for_all_rest_decisions(monkeypatch,tmp_path,sides):
    schedule,plan,names=fixture(monkeypatch,tmp_path)
    before=deepcopy(plan)
    names.operations=('DRILL_01（钻孔）','FACETOP（顶面找平）')
    titles,display=bracket.detailed_preview(plan,{},names)
    assert plan==before and not schedule.generated
    assert list(titles)==['SRC_TOP','SRC_002_01','SRC_002_02','SRC_WEB','SRC_BORE_R1',
                          'SRC_001_01','SRC_001_02','SRC_REST_LEFT','SRC_REST_RIGHT']
    assert not set(titles.values()).intersection(names.operations)
    assert len(set(t for t,d in display))==len(display)==13
    assert [t for t,d in display if t.startswith('OP')]==[
        names.station(i,a) for i,a in enumerate((bracket.Z,bracket.Y,bracket.NX,bracket.X),1)]
    assert [t for t,d in display if not t.startswith('OP')]==list(titles.values())
    details=dict(display)
    assert 'CAT_9007230040000' in details[titles['SRC_001_01']]
    assert 'NX 原生模板' in details[titles['SRC_001_01']]
    assert '深 7.15 mm' in details[titles['SRC_001_02']]
    assert 'D8-F' in details[titles['SRC_BORE_R1']] and 'H_003' in details[titles['SRC_BORE_R1']]
    assert names.station(3,bracket.X) in details[names.station(4,bracket.X)]
    assert all('最终编号' in details[names.station(i,a)] for i,a in enumerate((bracket.NX,bracket.X),3))

    def scans(folder,result,key,ctx):
        ctx['info']={i:dict(tag=i,uf_type=22,normal=a) for i,a in enumerate(sides,1)}
        faces={str(i):dict(stock=int(key=='original')) for i in ctx['info']}
        return [dict(stock=sum(f['stock'] for f in faces.values()),missing=0,
                     boundary_or_nonmanifold_edges=0,faces=faces) for _ in range(2)]
    guard=qc.direction_guard
    monkeypatch.setattr(qc,'direction_guard',lambda p,n,b,a:NS(Tag=103) if a in sides else guard(p,n,b,a))
    monkeypatch.setattr(regions,'scans',scans)
    result,info=schedule.run()
    assert [q['label'] for q in info['stations']]==[
        names.station(i,a) for i,a in enumerate((bracket.Z,bracket.Y)+sides,1)]
    assert result['retained_repair_count']==len(sides)
    entries={v['name']:v for v in current.source_entries(result)}
    expected=process.titles(result['operations'],entries,result,names.operations)
    assert [(k,t) for k,t in titles.items() if k in expected]==list(expected.items())


@pytest.mark.parametrize('fault,reason',[('missing','特征清单'),('virtual','实际来源'),
                                         ('setup','装夹不符'),('duplicate','工序键重复')])
def test_preview_rejects_inconsistent_routes(monkeypatch,tmp_path,fault,reason):
    schedule,plan,names=fixture(monkeypatch,tmp_path)
    row=schedule.rows[0]
    if fault=='missing':row['level']='P5'
    if fault=='virtual':row['native'][1]['targets'][0]['tool']['selected_id']='virtual:drill'
    if fault=='setup':row['segments'][0]['backing']=bracket.Z
    if fault=='duplicate':row['native'][0]['name']='SRC_TOP'
    with pytest.raises(ValueError,match=reason):bracket.detailed_preview(plan,{},names)
    assert not schedule.generated


def test_preview_checks_machine_supports_and_existing_program_groups(monkeypatch,tmp_path):
    schedule,plan,names=fixture(monkeypatch,tmp_path)
    plan['process_lookup']['context']=dict(machine='3')
    seen=[]
    monkeypatch.setattr(machine,'validate',lambda ctx,axes:seen.append(axes))
    prior=names.station(2,bracket.Y)
    names.groups.add(prior)
    titles,display=bracket.detailed_preview(plan,{},names)
    assert seen==[[row['axis'] for row in schedule.rows],[bracket.Y,bracket.X,bracket.NX]]
    assert prior not in dict(display) and names.station(2,bracket.Y) in dict(display)
    assert names.program() not in dict(display)
