"""Native milling template identity belongs to the committed operation, never a CSV guess."""
from pathlib import Path
import hashlib
import json
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / f) for f in ('src', 'tests', 'runtime/xc', 'runtime/p08')]
import WorkbenchAutoCam as auto
import WorkbenchBracket as bracket
import WorkbenchCurrent as current
import WorkbenchLabels as labels
import WorkbenchMultiside as multi
import WorkbenchP4 as p4
import WorkbenchPreflight as pf
import WorkbenchRegionPlan as rp
from WorkbenchStationsTests import sample


def evidence(name, caption, family='mill_contour', kind='CAVITY_MILL', builder='CavityMillingBuilder'):
    return dict(id=name, label=caption, record=dict(name=name,builder=builder,subtype=kind),
                native=[dict(id=105,type=10,inherited=False,value=family),
                        dict(id=106,type=10,inherited=False,value=kind)],
                assessment=dict(errors=[],review=[]))


@pytest.mark.parametrize('mode,kind,builder', [
    ('rough','CAVITY_MILL','CavityMillingBuilder'),
    ('steep_finish','ZLEVEL_PROFILE_STEEP','ZLevelMillingBuilder'),
    ('undercut','ZLEVEL_UNDERCUT','ZlevelUndercutBuilder'),
    ('shallow_finish','AREA_MILL','SurfaceContourBuilder'),
])
def test_nc_mode_resolves_the_same_type_in_candidate_and_uf_inventory(mode,kind,builder):
    family, key = p4.mill_template(mode)
    assert (family,key) == ('mill_contour',kind)
    expected = 'ContourMill（轮廓铣） / '+labels.subtype(kind)+' [mill_contour/'+kind+']'
    assert labels.mill_preview(mode,kind) == 'NX 拟用 · '+expected
    assert '待核' in labels.mill_preview(mode,'SOME_OTHER_SUBTYPE')
    assert labels.template_readback(evidence('ID','CAP',family,key,builder)) == 'NX 已用 · '+expected


@pytest.mark.parametrize('change', [
    lambda row: row['native'].pop(0),
    lambda row: row['native'].pop(),
    lambda row: row['native'].append(row['native'][1]),
    lambda row: row['native'][0].update(value='hole_making'),
    lambda row: row['native'][1].update(value='AREA_MILL'),
    lambda row: row['native'][1].update(inherited=True),
    lambda row: row['native'][1].update(type=6),
    lambda row: row['native'][0].update(pending='unread'),
    lambda row: row['record'].update(builder='SurfaceContourBuilder'),
    lambda row: row['record'].update(subtype='AREA_MILL'),
])
def test_never_substitute_derived_record_or_candidate_for_actual_uf(change):
    row = evidence('FINISH_SIDE','SIDEFINE（侧面精修）')
    change(row)
    assert not labels.template_readback(row)


def test_registered_builder_names_need_both_uf_fields_and_the_actual_builder():
    import WorkbenchCsv
    mapping = WorkbenchCsv.native_map()
    assert len(mapping) == 130
    for (family, kind), spec in mapping.items():
        row = evidence('ID', 'CAP', family, kind, spec['builder'])
        text = labels.template_readback(row)
        assert labels.template(family) in text and labels.subtype(kind) in text
        assert text.endswith('['+family+'/'+kind+']')
        row['record']['builder'] = 'UnexpectedBuilder'
        assert labels.template_readback(row) == ''


@pytest.mark.parametrize('family,kind,builder', [
    ('ms_cam_frame', 'CAVITY_ROUGH', 'CavityMillingBuilder'),
    ('ms_cam_frame', 'PLANAR_FLOOR', 'PlanarMillingBuilder'),
    ('ms_cam_frame', 'FIXED_CONTOUR', 'SurfaceContourBuilder'),
    ('hole_making', 'SPOT_DRILLING', 'HoleDrillingBuilder'),
    ('hole_making', 'DRILLING', 'HoleDrillingBuilder'),
])
def test_mixed_entries_read_back_the_native_type(family, kind, builder):
    row = evidence('ID', 'CAP', family, kind, builder)
    assert labels.template_readback(row).endswith('['+family+'/'+kind+']')
    row['native'][0].update(value='unknown')
    assert not labels.template_readback(row)


def test_program_display_and_trace_require_the_same_immutable_evidence(tmp_path):
    tree, _, _, _, ops = sample()
    info = tree.publish(ops)
    order = info['operations']
    native = [evidence(n,info['labels'][n]) for n in order]
    audit = dict(production_release=False,summary=dict(count=len(order)),operations=native)
    info.update(production_release=False,parameter_summary=audit['summary'])
    state = dict(auxiliary=[dict(name=n,native_builder='CavityMillingBuilder',retained=True) for n in order])
    path = tmp_path/'parameters.json'
    def seal():
        raw = json.dumps(audit).encode()
        path.write_bytes(raw)
        info['parameters_sha256'] = hashlib.sha256(raw).hexdigest()
    def report():return current.operation_index(tmp_path,info,state)
    assert 'NX 已用' not in report() and '回读待核' in report()
    seal()
    text = report()
    assert text.count('未绑定原表行')==3 and 'href=' not in text
    expected = 'NX 已用 · ContourMill（轮廓铣） / Cavity（型腔铣）'
    assert text.count(expected)==3
    listed = dict(auto._generated_rows(tmp_path,info,{}))
    assert all(expected in listed[info['labels'][n]] for n in order)
    path.write_bytes(path.read_bytes()+b' ')
    assert 'NX 已用' not in report()
    native.reverse()
    seal()
    assert 'NX 已用' not in report()
    native.reverse()
    native[0]['label'] = native[1]['label']
    seal()
    assert 'NX 已用' not in report()
    native[0]['label'] = info['labels'][order[0]]
    seal()
    state['auxiliary'][0]['native_builder']='ZLevelMillingBuilder'
    assert report().count(expected)==2
    info['production_release']=True
    assert 'NX 已用' not in report()


@pytest.mark.parametrize('rotated',[False,True])
@pytest.mark.parametrize('machine',['3','4A','4B','4C','5'])
def test_indexed_web_six_mills_in_every_orientation(rotated,machine):
    from WorkbenchWebTests import fixture
    from WorkbenchRegionPlanTests import tool
    import WorkbenchIndexed as indexed
    import WorkbenchWeb as web
    proposal,job,side=fixture(rotated)
    layout=web.plan(proposal,job,side)
    frames=indexed.placements(dict(machine=machine,allow_flip=True), web.axes(layout), ordered=True)
    assert [v["axis"] for v in frames] == web.axes(layout)
    proposal['config'].update(spindle_rpm=3000,cut_feed=600,approach_feed=120,retract_feed=300,
                              depth_per_cut=1.,stepover=2.)
    job.update(web=layout,holes=[],axes=[f['axis'] for f in frames],fixtures=frames,
               cuts={name:dict(tool(),name=name,dimensions_mm=dict(D=6.,R=0.,FL=50.,L=75.))
                     for name in ('D6-精','D6-粗')})
    groups={}
    pre=pf.candidate_check(None,proposal,job,chain=[],preview=groups)
    rows=[item for seq in pf.candidate_rows(groups,pre).values() for item in seq]
    assert len(rows)==6 and len(set(k for k,_ in rows))==6
    assert all('NX 拟用 · ContourMill（轮廓铣） / Cavity（型腔铣）' in desc
               and 'NX 已用' not in desc and 'MosmHole' not in desc for _,desc in rows)


def test_region_and_legacy_preview_keep_the_csv_and_followup_separate(monkeypatch):
    from WorkbenchRegionPlanTests import plan
    from WorkbenchMultisidePreviewTests import legacy_case
    pre,groups = rp.project(None,*plan())
    seq = next(iter(pf.candidate_rows(groups,pre).values()))
    assert all('mill_contour/CAVITY_MILL' in seq[i][1] for i in (0,2))
    assert 'mill_contour/ZLEVEL_PROFILE_STEEP' in seq[3][1]
    assert 'mill_contour' not in seq[1][1] and 'mill_contour' not in seq[4][1]
    proposal,job = legacy_case(monkeypatch,'4B')
    titles,groups = multi.legacy_preview(proposal,job)
    detail = {name:body for items in groups.values() for name,body in items}
    assert 'mill_contour/CAVITY_MILL' in detail[titles['SRC_BACK']]
    assert 'mill_contour/ZLEVEL_PROFILE_STEEP' in detail[titles['REST_BEVEL']]


def test_bracket_preview_identifies_native_mills_without_changing_hole_mother(monkeypatch,tmp_path):
    from WorkbenchBracketPreviewTests import fixture
    _,plan,names=fixture(monkeypatch,tmp_path)
    titles,rows=bracket.detailed_preview(plan,{},names)
    detail=dict(rows)
    for key in ('SRC_TOP','SRC_WEB','SRC_REST_LEFT','SRC_REST_RIGHT'):
        assert 'NX 拟用 · ContourMill' in detail[titles[key]]
    assert 'HoleMaking' in detail[titles['SRC_BORE_R1']]
    assert 'MosmHole' in detail[titles['SRC_001_01']]


def test_trial_proposals_show_exact_first_attempts_not_the_fallback(monkeypatch):
    from test_p4_trial_preview127 import candidate, part
    proposal,_ = candidate(monkeypatch)
    titles,rows = auto._p4_preview(part(),proposal,trial=True)
    detail = dict(rows)
    assert 'mill_contour/CAVITY_MILL' in detail[titles['P4_STOCK']]
    assert 'mill_contour/AREA_MILL' in detail[titles['P4_001_CONE']]
    assert 'mill_contour/ZLEVEL_UNDERCUT' in detail[titles['P4_006_UNDT']]
    assert not any('NX 已用' in text for _,text in rows)
