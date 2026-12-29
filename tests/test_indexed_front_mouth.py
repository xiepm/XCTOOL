"""Front through cylinders with coordinates from the matching graph."""
import pytest
from copy import deepcopy
import WorkbenchIndexed as ix
from WorkbenchAccess import bore_entry


def feature():
    return dict(kind='through_bore',feature_id='F',face_tags=[41],dimensions=dict(
        diameter_mm=6.5,depth_mm=10.,segments=1,seed_face_tags=[41],
        axial_segments=[dict(face_tag=41,diameter=6.5,top_z=14.,bottom_z=4.,depth=10.)],
        entry_center_mm=[8.,-2.,14.],cone_face_tags=[],shoulder_face_tags=[]))


def verify(item):
    # A mill stage needs no additional projection at its own support.
    seg,=ix.p4.cylinders({'info':{41:{'point':[8.,-2.,6.]}}},item)
    return ix._obstructed([dict(axis=ix.Z,support=ix.Z)],
                          [(item,seg,[(seg,'HOLE_MILLING',{},10.)])],[-20.]*3+[20.]*3)


def test_unindexed_mouth_preserves_the_independent_cylinder():
    f=feature()
    before=deepcopy(f)
    assert bore_entry(f['kind'],ix._entry_dimensions(f),ix.Z)==(8.,-2.,14.)
    assert verify(f)==set() and before==f
    f['dimensions']['entry_center_mm'][0]=-8.
    with pytest.raises(ValueError,match='孔口'):
        verify(f)


@pytest.mark.parametrize('change',[
    dict(segments=2),dict(segments=True),dict(depth_mm=12.),dict(diameter_mm=7.),
    dict(entry_center_mm=[8.,-2.,4.]),dict(entry_center_mm=[8.,-2.,float('nan')]),
    dict(seed_face_tags=[42]),dict(native_basis='nx_axis_and_end_planes'),
    dict(cone_face_tags=[44]),dict(crossing_face_tags=[45]),dict(observed_axes=[]),
    dict(access_axis=None),dict(access_axis=[0,0,-1])])
def test_invalid_mouth_cannot_be_promoted(change):
    f=feature()
    f['dimensions'].update(change)
    with pytest.raises((ValueError,TypeError)):
        bore_entry(f['kind'],ix._entry_dimensions(f),ix.Z)


@pytest.mark.parametrize('kind',['radial_through_bore','back_blind_bore','stepped_through_bore','cone_bottom_bore'])
def test_never_assume_top_for_other_holes(kind):
    with pytest.raises(ValueError):
        ix._entry_dimensions(dict(feature(),kind=kind))


def test_legacy_and_explicit_mouth_still_unchanged():
    f=feature()
    d=f['dimensions']
    d.pop('entry_center_mm')
    assert ix._entry_dimensions(f) is d
    assert verify(f)==set()
    f=feature()
    f['dimensions']['access_axis']=list(ix.Z)
    assert ix._entry_dimensions(f) is f['dimensions']


@pytest.mark.parametrize('change',['center','axis','layer','face'])
def test_saved_schedule_must_preserve_layers_and_coordinates(change):
    f=feature()
    row=deepcopy(f)
    row.update(axis=ix.Z,segments=[dict(face_tag=41,axis=ix.Z,center=[8.,-2.,14.])])
    if change=='center':row['segments'][0]['center'][1]=0.
    elif change=='axis':row['dimensions']['access_axis']=list(ix.Z)
    elif change=='layer':row['dimensions']['axial_segments'][0]['top_z']=15.
    else:row['segments'][0]['face_tag']=99
    with pytest.raises(ValueError,match='孔'):
        ix._retained_schedule({},[f],[row])
