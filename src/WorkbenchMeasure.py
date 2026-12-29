"""SI comparison of an NX measurement against a nominal value.

Only for scalar readback agreement. This cannot enlarge a drawing tolerance,
stock/clearance limit, approved tool rating or machine capability.
"""
import math

RELATIVE = 0.0001  # 0.01% of the nominal. Include both endpoints.
_SCALE = {
    'm': ('length', 1.), 'mm': ('length', .001), 'um': ('length', 1.e-6),
    'µm': ('length', 1.e-6), 'μm': ('length', 1.e-6),
    'rad': ('angle', 1.), 'deg': ('angle', math.pi/180.), '°': ('angle', math.pi/180.),
    'm/s': ('feed', 1.), 'mm/s': ('feed', .001), 'mm/min': ('feed', .001/60.),
    'mmpm': ('feed', .001/60.), 'm/min': ('feed', 1./60.),
    'rad/s': ('spindle', 1.), 'rpm': ('spindle', math.tau/60.), 'r/min': ('spindle', math.tau/60.),
}
_FIELDS = {}
for _unit, _keys in (
    ('mm', 'd fl length radius depth hole_diameter stepdown stepover peck_mm allowance '
           'wall_stock floor_stock tolerance in_tolerance out_tolerance helix_diameter '
           'stickout reach pitch clearance depth_per_cut finish_allowance'),
    ('deg', 'point_angle ramp_deg closed_helix_setting closed_ramp_setting open_ramp_setting'),
    ('rpm', 'rpm spindle_rpm'),
    ('mm/min', 'feed cut_feed approach_feed retract_feed engage_feed departure_feed step_feed traverse_feed'),
):
    _FIELDS.update(dict.fromkeys(_keys.split(), _unit))


def _valid(value):
    return type(value) in (int, float) and abs(value) < 1.e100 and math.isfinite(value)


def same(nominal, measured, unit, measured_unit=None):
    """Compare in metres, radians, metres/sec or radians/sec without rounding inputs."""
    if measured_unit is None:
        measured_unit = unit
    if (not _valid(nominal) or not _valid(measured)
            or type(unit) is not str or type(measured_unit) is not str):
        return False
    a, b = _SCALE.get(unit), _SCALE.get(measured_unit)
    if not a or not b or a[0] != b[0]:
        return False
    if nominal == 0 or measured == 0:
        return nominal == measured
    x, y = nominal*a[1], measured*b[1]
    if not x or not y:
        return False
    # The conversion and subtraction at the inclusive boundary can lose a
    # few ulps. No fixed floor in mm or degrees near zero.
    return abs(y-x) <= abs(x)*RELATIVE + 4*math.ulp(x)


def field(key, nominal, measured):
    """NX records use the established metric wire units. Counts/limits stay exact."""
    if not _valid(nominal) or not _valid(measured):
        return False
    unit = _FIELDS.get(key)
    return nominal == measured if unit is None else same(nominal, measured, unit)


def at_most(nominal, measured, unit):
    """Only for shop targets subject to export rounding. Never for a tool rating."""
    return (_valid(nominal) and _valid(measured) and type(unit) is str and unit in _SCALE
            and (measured <= nominal or same(nominal, measured, unit)))


def matches(key, nominal, measured):
    """Allow relative error only for explicitly known physical quantities."""
    if key in _FIELDS:
        return field(key, nominal, measured)
    return nominal == measured and isinstance(nominal, bool) == isinstance(measured, bool)
