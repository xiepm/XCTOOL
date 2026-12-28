"""Nominal tool diameter versus a cylinder measured in NX 2412, in mm."""
import math
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import WorkbenchProcessLimits as limits


WARNING='刃径大于孔径，核对锥口、导向段和实际加工段'


def assess(d,hole,kind='drill',subtype='DRILLING'):
    return limits.assess(dict(d=d,hole_diameter=hole,kind=kind,subtype=subtype,
                              fl=20.,length=50.,flutes=2,rpm=3000.,feed=600.,
                              depth=9.5,tolerance=.03))


# T131UI/J027, XC_ob1qv95o parameters.json. Preserve the unrounded input values.
@pytest.mark.parametrize('d,hole',[(5.,4.99999999999999),       # SRC_DR_003_2, 004_2
                                   (3.3,3.2999999999999834)])  # SRC_DR_005_2 through 008_2
def test_j027_equal_nominal_diameters_keep_other_reviews(d,hole):
    assert d>hole
    result=assess(d,hole)
    assert result==assess(d,d)
    assert WARNING not in result['review'] and not result['errors']
    assert '核对孔口、全径深度、钻尖和背面出孔间隙' in result['review']
    assert result['production_release'] is False


def test_absolute_threshold_not_scaled_by_diameter_or_operation_tolerance():
    boundary=5.-1.e-10
    inside=math.nextafter(boundary,math.inf)
    outside=math.nextafter(boundary,0.)
    assert 0.<5.-inside<=1.e-10<5.-outside
    assert WARNING not in assess(5.,inside)['review']
    assert WARNING in assess(5.,outside)['review']
    assert WARNING in assess(100.,100.-2.e-10)['review']
    assert WARNING in assess(5.,4.999)['review']
    assert WARNING not in assess(5.,5.01)['review']


@pytest.mark.parametrize('kind,subtype', [('spot','SPOT_DRILLING'),('tap','TAPPING'),
                                          ('drill','G84'),('drill','RIGID_TAP')])
def test_spot_and_tapping_exemptions_are_unchanged(kind,subtype):
    assert WARNING not in assess(6.,3.3,kind,subtype)['review']


@pytest.mark.parametrize('kind,subtype', [('reamer','REAMING'),('flat','HOLE_MILLING'),
                                          ('drill','TAPERED_DRILLING')])
def test_other_oversized_cutters_still_require_review(kind,subtype):
    assert WARNING in assess(6.,3.3,kind,subtype)['review']


@pytest.mark.parametrize('hole',[0.,-1.,float('nan'),float('inf'),True])
def test_invalid_measurements_are_not_rescued_by_tolerance(hole):
    assert any('hole_diameter' in error for error in assess(5.,hole)['errors'])
