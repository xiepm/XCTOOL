"""Only a verified D8 sweep through the blank can justify a D6 floor drop."""
import pytest

import WorkbenchEntryAudit as entry
import WorkbenchIndexedEntry as indexed


FRAME = (0., 0., 21., 1., 0., 0., 0., 1., 0.)
BOX = (-51., -26., 0., 51., 26., 21.)
Q = (0., 0., -21.)


def sweep(a, b=None, *, z=-21., radius=4.):
    return z, indexed.distance(a, a if b is None else b), radius


def test_d6_floor_drop_in_prior_d8_track_preserves_ordinary_axial_guard():
    prior = [sweep((-5., 0.), (5., 0.))]
    assert not entry._covered(Q, 3., prior)
    assert entry._through_swept(FRAME, Q, 3., BOX, prior)
    assert indexed.AXIAL_MARGIN == .15
    assert indexed.EDGE_MARGIN == .01


def test_translated_stock_and_origin_keep_the_same_local_floor():
    frame = (8., -12., 15.) + FRAME[3:]
    box = (-51., -26., -6., 51., 26., 15.)
    prior = [sweep((-5., .97), (5., .97))]
    assert entry._through_swept(frame, Q, 3., box, prior)


def test_finish_front_l1559_floor_sweeps():
    # SRC_FRONT L3175, L3178 and L3189, including the guarded square corners.
    prior = [sweep((-21.5435, 2.5725), (-20., 0.)),
             sweep((-20., 0.), (-23.0721, -1.8768)),
             sweep((-17.11704882399799, 2.156059488230468)),
             sweep((-17.761841740074317, 2.8196892742865205)),
             sweep((-18.554491673275912, 3.297044991711719)),
             sweep((-19.442634652365268, 3.556591608444244))]
    assert entry._through_swept(FRAME, (-20.8771, 1.3534, -21.), 3., BOX, prior)


def test_finish_front_l1713_union_needs_the_actual_arc_samples():
    # SRC_FRONT L2599, L2623 and three points on L2617. Never use the arc chord.
    q = (3., .2151, -21.)
    lines = [sweep((.3446, -1.8), (-.3446, -1.8)), sweep((6.1, 2.2), (-6.1, 2.2))]
    arc = [sweep(p) for p in ((4.283739196656222, -3.1973900611510593),
                             (4.943427541231486, -2.6189474643526496),
                             (5.704769293818126, -2.182893241201856))]
    assert not entry._through_swept(FRAME, q, 3., BOX, lines)
    assert not entry._through_swept(FRAME, q, 3., BOX, arc)
    assert entry._through_swept(FRAME, q, 3., BOX, lines + arc)


@pytest.mark.parametrize('prior', [
    [],
    [sweep((0., 0.), z=-20.9999)],  # a thin residual layer still blocks the proof
    [sweep((0., 0.), radius=6.)],
    [sweep((0., 0.), radius=3.9999)],
    [sweep((-5., .99), (5., .99))],  # nominal fit, insufficient radial guard
    [sweep((1.5, 0.)), sweep((-1.5, 0.), z=-20.9)],  # mixed depths cannot be pooled
])
def test_reject_incomplete_or_unsupported_sweeps(prior):
    assert not entry._through_swept(FRAME, Q, 3., BOX, prior)


@pytest.mark.parametrize('radius', [2., 2.9999, 3.0001, 4.])
def test_reject_other_tip_radii(radius):
    assert not entry._through_swept(FRAME, Q, radius, BOX, [sweep((0., 0.))])


@pytest.mark.parametrize('tip_z, bottom', [
    (-20.9999, 0.), (-21.0001, 0.), (-21., -.1), (-21., .1),
])
def test_require_tip_on_actual_blank_floor(tip_z, bottom):
    box = BOX[:2] + (bottom,) + BOX[3:]
    assert not entry._through_swept(FRAME, (0., 0., tip_z), 3., box,
                                    [sweep((0., 0.), z=bottom - FRAME[2])])


@pytest.mark.parametrize('frame', [
    (0., 0., 0., 1., 0., 0., 0., -1., 0.),     # -Z at the opposite stock face
    (-30., 0., 10., 0., 0., 1., 0., 1., 0.),   # +X at X min
    (0., -5., 10., 1., 0., 0., 0., 0., 1.),    # +Y at Y min
])
def test_reject_side_and_opposite_setups_even_at_their_floor(frame):
    assert not entry._through_swept(frame, Q, 3., BOX, [sweep((0., 0.))])
