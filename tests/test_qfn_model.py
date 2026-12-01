"""Check QFN envelope, physical contact separation, and STEP repeatability."""

from itertools import combinations

import pytest

from eedesignfootprints.models import solid as cad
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
    compound = body.assembly.compound()
    bounds = cad.bounds(compound)
    assert (bounds.xlen, bounds.ylen, bounds.zlen, bounds.zmin) == pytest.approx(
        (4.0, 5.0, 0.9, 0.0), abs=1e-7
    )
    solids = cad.solids(compound)
    assert len(solids) == 31
    assert all(cad.is_valid(solid) for solid in solids)
    for first, second in combinations(solids, 2):
        assert cad.volume(cad.common(first, second)) == pytest.approx(0, abs=1e-9)
    pin_one = cad.center(body.assembly.part("contact_1").shape)
    assert pin_one[:2] == pytest.approx((-1.8, 1.75))
    mark = body.assembly.part("pin_one_mark")
    mark_bounds = cad.bounds(mark.shape)
    assert mark_bounds.zmax == pytest.approx(0.9)
    assert mark_bounds.xmax < 0 and mark_bounds.ymin > 0
    assert mark_bounds.xlen == pytest.approx(0.32)
    assert mark_bounds.ylen == pytest.approx(0.32)
    case_color = body.assembly.part("molded_body").color
    mark_color = mark.color
    assert max(case_color[:3]) < 0.05
    assert min(mark_color[:3]) > 0.6


def test_qfn_step_repeatable(tmp_path):
    first = build_qfn_body(**dimensions()).to_step(tmp_path / "first.step")
    second = build_qfn_body(**dimensions()).to_step(tmp_path / "second.step")
    assert first.read_bytes() == second.read_bytes()
    bounds = cad.bounds(cad.read_step(first)[0])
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
