"""Offline contract tests for a 3+1 coupon. Synthetic meshes are never NX evidence."""
from pathlib import Path
from copy import deepcopy
import json,hashlib,math,sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/k) for k in ('src','runtime/xc','runtime/p08')]
import WorkbenchBoreFinish as finish
import WorkbenchLabels as labels
import WorkbenchCurrent as current


def prism(tmp_path,dr=0.,cut=None):
    faces=[]
    for i in range(96):
        def xy(k):
            theta=k*math.tau/96
            return [5+(29.975+dr)*math.cos(theta),-3+(29.975+dr)*math.sin(theta)]
        a,b=xy(i),xy(i+1)
        faces.extend([[[*a,0.],[*b,0.],[*a,10.]],[[*b,10.],[*a,10.],[*b,0.]]])
    if cut:cut(faces)
    raw=json.dumps(dict(units='mm',source='NX_native_toolpath_IPW',triangles=faces)).encode()
    path=tmp_path/'cleanup'/'final_ipw.json'
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(raw)
    return (tmp_path,dict(cleanup=dict(mesh=dict(file_sha256=hashlib.sha256(raw).hexdigest(),triangles=len(faces)))),
            dict(segment=dict(center=[5.,-3.,10.],depth=10.,diameter=59.95)))


def test_five_sections_include_segment_interiors_and_shifted_axis(tmp_path):
    values=finish.sections(*prism(tmp_path))
    assert [round(t['z'],5) for t in values]==[9.5,7.5,5.,2.5,.5]
    assert all(29.95<t['min_radius']<29.97 and 29.9749<t['max_radius']<29.9751 for t in values)


@pytest.mark.parametrize('dr',[-.05,.05,-.017])
def test_distinguishes_old_allowance_overcut_and_chord_error(tmp_path,dr):
    with pytest.raises(ValueError,match='截面超出'):
        finish.sections(*prism(tmp_path,dr))


@pytest.mark.parametrize('cut',[lambda fs:fs.pop(8),lambda fs:fs.append(deepcopy(fs[10])),
                                lambda fs:fs.clear(),lambda fs:fs[25][0].__setitem__(0,5.)])
def test_incomplete_overlapping_or_damaged_sections(tmp_path,cut):
    with pytest.raises(ValueError):finish.sections(*prism(tmp_path,cut=cut))


def test_wrong_mesh_digest(tmp_path):
    data=prism(tmp_path)
    with (tmp_path/'cleanup'/'final_ipw.json').open('ab') as file:file.write(b' ')
    with pytest.raises(ValueError,match='摘要'):finish.sections(*data)


def child():
    return dict(derived_from='CV_01_03',name='REST_BORE_01',feature='H_001',
                source=dict(subtype='孔侧'),prior=dict(cut_pattern='3'),
                inherited=dict(side_stock=.05,floor_stock=0.))


def test_zero_only_on_child_and_source_is_unchanged():
    fields=dict(side_stock=.05,floor_stock=0.,cut_feed=800.)
    original=deepcopy(fields)
    ev=child()
    assert finish.override(ev,fields)==dict(original,side_stock=0.)
    assert fields==original and finish.override({},fields) is fields
    assert labels._describe(ev['name'],ev)=='BoreFine（孔壁精修）'


@pytest.mark.parametrize('field,wrong',[
    ('name','CV_01_04'),('derived_from','CV_01_02'),('source',dict(subtype='孔底')),
    ('prior',dict(cut_pattern='0')),('inherited',dict(side_stock=0.,floor_stock=0.))])
def test_refuse_unbound_edits(field,wrong):
    ev=child()
    ev[field]=wrong
    with pytest.raises(ValueError):finish.override(ev,dict(side_stock=.05,floor_stock=0.))


def test_blank_record_cannot_suppress_stock_warning():
    parent=dict(name='CV_01_03',feature='H_001',retained=True,source=dict(process_type='13'),
                actual=dict(side_stock=.05,floor_stock=0.))
    state=dict(csv_frame=dict(steps=[parent]),auxiliary=[child()],final_verification='cleanup')
    assert not finish.closes(state,parent)
    assert list(current.finish_allowances(state))[0][0]=='CV_01_03'


def test_examples():
    js=pytest.importorskip('jsonschema')
    for name,version in [('xc_p4_original','borefinish'),('xc_preflight','borefloor'),
                         ('xc_process_audit','borefloor')]:
        def read(suffix):
            return json.loads((ROOT/'schemas'/(name+'.'+suffix+'.json')).read_bytes())
        validator=js.Draft202012Validator(read('schema'))
        instance=read(version+'.example')
        validator.validate(instance)
        if name=='xc_p4_original':
            for field in ('circle','sections','rough_entry','face_tags','parent_clsf_sha256'):
                amended=deepcopy(instance)
                amended['auxiliary'][0].pop(field)
                assert not validator.is_valid(amended)
            instance['auxiliary'][0]['source']={}
            assert not validator.is_valid(instance)
