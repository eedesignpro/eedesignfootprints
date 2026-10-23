"""Check QFN envelope, physical contact separation, and STEP repeatability."""

from itertools import combinations

import cadquery as cq
import pytest

from eedesignfootprints.models.qfn import build_qfn_body


def dimensions():
    return dict(
        body_x_mm=4.0,
        body_y_mm=5.0,
        height_mm=0.9,
        lead_length_mm=0.4,
        lead_width_mm=0.25,
        pitch_mm=0.5,
        pins_x=6,
        pins_y=8,
        exposed_x_mm=2.5,
        exposed_y_mm=3.5,
    )


def test_qfn_solids_and_envelope():
    body = build_qfn_body(**dimensions())
    compound = body.assembly.toCompound()
    bounds = compound.BoundingBox()
    assert (bounds.xlen, bounds.ylen, bounds.zlen, bounds.zmin) == pytest.approx(
        (4.0, 5.0, 0.9, 0.0), abs=1e-7
    )
    solids = compound.Solids()
    assert len(solids) == 31
    assert all(solid.isValid() for solid in solids)
    for first, second in combinations(solids, 2):
        assert first.intersect(second).Volume() == pytest.approx(0, abs=1e-9)
    pin_one = body.assembly.objects["contact_1"].obj.val().Center()
    assert (pin_one.x, pin_one.y) == pytest.approx((-1.8, 1.75))
    mark = body.assembly.objects["pin_one_mark"]
    mark_bounds = mark.obj.val().BoundingBox()
    assert mark_bounds.zmax == pytest.approx(0.9)
    assert mark_bounds.xmax < 0 and mark_bounds.ymin > 0
    assert mark_bounds.xlen == pytest.approx(0.32)
    assert mark_bounds.ylen == pytest.approx(0.32)
    case_color = body.assembly.objects["molded_body"].color.toTuple()
    mark_color = mark.color.toTuple()
    assert max(case_color[:3]) < 0.05
    assert min(mark_color[:3]) > 0.6


def test_qfn_step_repeatable(tmp_path):
    first = build_qfn_body(**dimensions()).to_step(tmp_path / "first.step")
    second = build_qfn_body(**dimensions()).to_step(tmp_path / "second.step")
    assert first.read_bytes() == second.read_bytes()
    bounds = cq.importers.importStep(str(first)).val().BoundingBox()
    assert (bounds.xlen, bounds.ylen, bounds.zlen) == pytest.approx((4, 5, 0.9), abs=1e-7)


@pytest.mark.parametrize(
    "field,value",
    [
        ("body_x_mm", float("nan")),
        ("pitch_mm", float("inf")),
        ("lead_width_mm", -0.1),
        ("pins_x", True),
        ("pins_y", 1.5),
        ("pins_x", 0),
        ("pins_x", 9),
        ("metal_thickness_mm", 1.0),
        ("standoff_mm", 0.3),
        ("exposed_x_mm", 3.3),
        ("lead_width_mm", 0.5),
        ("lead_length_mm", 2.0),
    ],
)
def test_qfn_rejects_invalid_geometry(field, value):
    args = dimensions()
    args[field] = value
    with pytest.raises(ValueError):
        build_qfn_body(**args)
