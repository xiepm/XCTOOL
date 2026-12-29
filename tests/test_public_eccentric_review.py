"""Signed offsets on a synthetic three-wall stack. All scan records are test doubles."""
from copy import deepcopy
from pathlib import Path

import pytest

from test_lane03_public_rims import ROOT, interfaces, plate, rt


def _stack(rt, dx, dy):
    # Retain the two other holes and the closed exterior of the public test plate.
    a = plate(rt, conical=False)
    faces = {f["tag"]: f for f in a["faces"]}
    x, y, z = a["holes"][0]["center"]
    mouth = interfaces(a, 1)["mouth"]
    a["edges"].remove(mouth)
    for t in mouth["face_tags"]:
        faces[t]["edge_tags"].remove(mouth["tag"])

    def rim(left, right, cx, cy, level, radius):
        key = 1 + max(e["tag"] for e in a["edges"])
        edge = deepcopy(mouth)
        edge.update(tag=key, face_tags=[left, right],
                    vertices=[[cx + radius, cy, level] for _ in range(2)])
        edge["arc_geometry"].update(center=[cx, cy, level], radius=radius)
        a["edges"].append(edge)
        for t in (left, right):
            faces[t]["edge_tags"].append(key)

    # D12 and D9 have annular floors. The D6 terminal wall is 4 mm long.
    for wall, floor, inlet, cx, cy, r, top in (
        (41, 43, 2, x, y, 6., z),
        (42, 44, 43, x + dx, y + dy, 4.5, z - 2.),
    ):
        low = top - 2.
        bounds = [cx-r, cy-r, low, cx+r, cy+r, top]
        faces[wall] = dict(deepcopy(faces[11]), tag=wall, radius=r,
                           bounds=bounds, point=[cx, cy, top-1.], edge_tags=[])
        # A plane reference is deliberately displaced from the circle centre.
        faces[floor] = dict(deepcopy(faces[2]), tag=floor, bounds=bounds[:5]+[low],
                            point=[cx + .125, cy, low], edge_tags=[])
        a["faces"].extend([faces[wall], faces[floor]])
        rim(inlet, wall, cx, cy, top, r)
        rim(wall, floor, cx, cy, low, r)
    faces[11]["bounds"][5] = z - 4.
    faces[11]["point"][2] = z - 6.
    rim(44, 11, x, y, z - 4., 3.)
    a["holes"], a["excluded_cylinders"] = rt.cc._hole_candidates(a["faces"], a["bounds"])
    assert not rt.regions.Body(a).invalid
    assert {e["face_tag"] for e in a["excluded_cylinders"]} == {41, 42}
    h = a["holes"][0]
    assert h["face_tags"] == [11] and h["depth"] == 4.
    a["source_body_face_order"] = dict(api="UF_MODL_ask_body_faces", body_tag=a["body_tag"],
                                       part_tag=a["part_tag"], face_tags=list(faces))
    a["bodies"] = [dict(tag=a["body_tag"], solid=True, blanked=False)]
    feature = dict(id="H_001", hole_index=1, kind="through_bore", hole=deepcopy(h),
                   seed_face_tags=[11], width_mm=6., depth_mm=4.)
    pairs, issues = rt.tm._hole_inputs(a, dict(features=[feature]))
    assert issues == {"H_001": "AXIAL_SEGMENT_CONFLICT"}
    item = pairs[0][1]
    item.update(status="unsupported", errors=[issues["H_001"]], rows=[], execution_ready=False)
    pocket = "STEP1POCKET"
    interrupted = "HOLE_ROUND_INTERRUPTED_STRAIGHT"
    report = dict(status="ok", restored=True, direction=[0., 0., 1.],
                  modes=[dict(mode="Parametric", status="ok",
                              requested=[pocket, interrupted, "STEP3HOLE"])],
                  regions=[], features=[], face_inventory=dict(unexplained=[], other_direction_only=[]))
    for tags, kind, cx, cy, top, depth, diameter in (
        ([41,43], pocket, x, y, z, 2., 12.),
        ([42,44], pocket, x+dx, y+dy, z-2., 2., 9.),
        ([41,11], interrupted, x, y, z, 8., 6.),
    ):
        values = dict(X_POSITION=cx, Y_POSITION=cy, Z_POSITION=top, DEPTH=depth,
                      X_ORIENTATION_D=0., Y_ORIENTATION_D=0., Z_ORIENTATION_D=-1.)
        if kind == pocket:
            values.update(DEPTH_1=depth, DIAMETER_1=diameter)
            state, overlaps = "unassigned", []
        else:
            values.update(DIAMETER=diameter)
            state, overlaps = "conflict", ["H_001"]
        observation = dict(type=kind, mode="Parametric", parameters=dict(values=values, errors=[]))
        report["features"].append(dict(face_tags=tags, observations=[observation], link=state, overlaps=overlaps))
        report["regions"].append(dict(axis="+Z", face_tags=tags, link=state, types=[kind],
                                      native_values=deepcopy(values), feature_ids=[]))
    return a, item, report


def _review(rt, a, item, report):
    import xc_nx_classification as classifier
    assert ROOT == Path(__file__).resolve().parents[1]
    assert Path(classifier.__file__).resolve().parent == ROOT / "runtime/xc"
    layer = dict(items=[dict(feature_id="H_001")])
    original = deepcopy((a, item, report))
    classifier.refine(a, [item], report, layer, rt.tm)
    assert (a, item, report) == original
    assert item["errors"] == ["AXIAL_SEGMENT_CONFLICT"]
    assert item["execution_ready"] is False and item["rows"] == []
    review = layer["geometry_review"]
    assert review["gaps_detected"] and review["unresolved_ids"] == ["H_001"]
    assert review["classified_records"] == 0 and review["physical_records"] == 1
    row, = layer["items"]
    assert row["entity"] is None and row["reason"] == "review"
    return row["note"]


@pytest.mark.parametrize("dx,dy,outbound,inbound", [
    (1., 0., "(+1, +0)", "(-1, +0)"),
    (-1., 0., "(-1, +0)", "(+1, +0)"),
    (0., -1., "(+0, -1)", "(+0, +1)"),
    (-.3, .4, "(-0.3, +0.4)", "(+0.3, -0.4)"),
])
def test_signed_offsets_keep_terminal_wall_blocked(rt, dx, dy, outbound, inbound):
    note = _review(rt, *_stack(rt, dx, dy))
    assert note.index(outbound) < note.index(inbound)
    assert all(text in note for text in ("入口 Z=19", "末段起点 Z=15", "末段实测深 4 mm", "末段不可单独"))


@pytest.mark.parametrize("defect", ["drift", "reversed", "missing", "conflict", "touching"])
def test_unconfirmed_interfaces_do_not_supply_offsets(rt, defect):
    a, item, report = _stack(rt, 1.5 if defect == "touching" else 1., 0.)
    if defect == "drift":
        edge, = [e for e in a["edges"] if set(e["face_tags"]) == {43, 42}]
        edge["arc_geometry"]["center"][0] += .25
    elif defect == "reversed":
        next(f for f in a["faces"] if f["tag"] == 43)["normal"][2] = -1.
    elif defect == "missing":
        report["features"].pop()
    elif defect == "conflict":
        report["features"][1]["observations"][0]["parameters"]["values"]["X_POSITION"] += .1
    assert "孔心偏移" not in _review(rt, a, item, report)


@pytest.mark.parametrize("value", [True, None, float("nan"), float("inf")])
def test_invalid_coordinates_cannot_supply_offsets(rt, value):
    with pytest.raises(ValueError):
        rt.fc.eccentric_shifts([(0., 0.), (value, 0.), (0., 0.)])
