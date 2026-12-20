"""Lower the phase-3 declared absolute axial clearance to an NX plane.

SafeClearance is not the NCM clearance surface. Keep the frozen plan unchanged
and bind the actual start/end surface explicitly; never infer it from templates.
Modern IR supports signed zero-origin fixed-axis frames; legacy callers retain
the positive cardinal-only gate. This does not certify machine positioning.
"""
import math

from .native_parameters import double

VERSION = "aicnc.phase3-native-clearance/1.0"


def require(value, reason):
    if not value:
        raise ValueError(reason)


def definition(desc, spec):
    setup = next(s for s in desc["process_plan"]["setups"] if s["id"] == spec["setup_id"])
    require(setup["origin"] == [0, 0, 0], "clearance_nonzero_origin_not_supported")
    axis = [double(v) for v in setup["z_axis"]]
    modern = spec['parameters'].get('clearance_reference') == 'setup_z_coordinate'
    require(len(axis) == 3 and abs(sum(v*v for v in axis)-1.) <= 1e-7,
            'clearance_unit_axis_required')
    if not modern:
        require(all(v in (-1., 0., 1.) for v in axis), 'clearance_cardinal_axis_required')
    approach = spec['geometry']['approach_axis']
    require(len(approach) == 3 and all(abs(a-b) <= 1e-7 for a,b in zip(approach,axis)),
            "clearance_operation_axis_mismatch")
    height = double(spec["parameters"]["clearance_mm"])
    if modern:
        require(height >= double(spec['geometry']['minimum_clearance_mm']), 'clearance_below_bound_safe_plane')
        require(double(spec['parameters']['safe_clearance_distance_mm']) > 0., 'safe_clearance_distance_required')
    else:
        require(height > 0., "clearance_positive_height_required")
    return dict(setup_id=setup["id"], clearance_setup_z_mm=height,
                plane_origin_pcs_mm=[v*height for v in axis], plane_normal_pcs=axis)


def binding(ncm):
    """Resolve the native NCM family before creating or changing a plane."""
    import NXOpen.CAM
    planar = getattr(ncm, 'ClearanceBuilder', None)
    hole = getattr(ncm, 'TransferClearance', None)
    require((planar is not None) != (hole is not None),
            'unsupported_or_ambiguous_native_clearance_interface')
    if hole is not None:
        return (hole, NXOpen.CAM.NcmHoleMachiningInitialTypes.Clearance,
                NXOpen.CAM.NcmHoleMachiningFinalTypes.Clearance)
    return (planar, NXOpen.CAM.NcmPlanarBuilder.InitialTypes.Clearance,
            NXOpen.CAM.NcmPlanarBuilder.FinalTypes.Clearance)


def configure(work, builder, desc, spec):
    import NXOpen
    import NXOpen.CAM
    expected = definition(desc, spec)
    ncm = builder.NonCuttingBuilder
    clearance, initial, final = binding(ncm)
    plane = work.Planes.CreatePlane(NXOpen.Point3d(*expected["plane_origin_pcs_mm"]),
        NXOpen.Vector3d(*expected["plane_normal_pcs"]), NXOpen.SmartObject.UpdateOption.AfterModeling)
    plane.SetName("AICNC_CLEARANCE_" + spec["id"])
    clearance.ClearanceType = NXOpen.CAM.NcmClearanceBuilder.ClearanceTypes.Plane
    clearance.PlaneXform = plane
    ncm.InitialType = initial
    ncm.FinalType = final


def verify(builder, desc, spec):
    import NXOpen.CAM
    expected = definition(desc, spec)
    ncm = builder.NonCuttingBuilder
    clearance, initial, final = binding(ncm)
    require(clearance.ClearanceType == NXOpen.CAM.NcmClearanceBuilder.ClearanceTypes.Plane,
            "native_clearance_plane_not_explicit:" + spec["id"])
    require(ncm.InitialType == initial and ncm.FinalType == final,
            "native_start_end_clearance_mode_mismatch:" + spec["id"])
    plane = clearance.PlaneXform
    require(plane is not None, "native_clearance_plane_missing:" + spec["id"])
    point, normal = plane.Origin, plane.Normal
    actual = dict(plane_origin_pcs_mm=[point.X, point.Y, point.Z],
                  plane_normal_pcs=[normal.X, normal.Y, normal.Z])
    for key, values in actual.items():
        require(all(math.isfinite(v) and abs(v-e) <= 1e-7 for v, e in zip(values, expected[key])),
                "native_clearance_plane_mismatch:" + spec["id"] + ":" + key)
    height = sum(v*a for v, a in zip(actual["plane_origin_pcs_mm"], expected["plane_normal_pcs"]))
    require(abs(height-expected["clearance_setup_z_mm"]) <= 1e-7,
            "native_clearance_height_mismatch:" + spec["id"])
    return dict(schema_version=VERSION, status="passed", operation_id=spec["id"],
                setup_id=expected["setup_id"], clearance_setup_z_mm=height, **actual,
                clearance_type="Plane", initial_mode="Clearance", final_mode="Clearance",
                source="NX_NCM_plane_readback", production_released=False)
