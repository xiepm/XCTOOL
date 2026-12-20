"""Type-safe floating-point values for NXOpen double-only property setters."""
import math
import copy
from numbers import Real


def double(value):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError("NX_double_requires_finite_real_number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("NX_double_requires_finite_real_number")
    return result


def tool_geometry_description(description):
    """Normalize only NX tool geometry payloads; preserve the business object."""
    result = copy.deepcopy(description)
    context = result["manufacturing_context"]
    for key in ("lower_diameter", "upper_diameter", "length"):
        context["holder"][key] = double(context["holder"][key])
    for tool in context["tools"].values():
        for key in ("diameter_mm", "flute_length_mm", "length_mm", "tip_angle_deg", "stickout_mm", "shank_diameter_mm"):
            if key in tool:
                tool[key] = double(tool[key])
    return result
