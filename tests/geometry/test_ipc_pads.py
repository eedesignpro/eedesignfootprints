"""The IPC land pattern arithmetic, pinned against values worked by hand.

The 1005-metric case below is computed longhand in the test body so a reader can check the
implementation without trusting it. Every other test asserts a property rather than a
number, because a property survives a table edit and a number does not.
"""

from __future__ import annotations

import math

import pytest

from eedesignfootprints.ipc.pads import (
    LandPattern,
    TolerancedSize,
    round_to_base,
    two_terminal_land_pattern,
)
from eedesignfootprints.ipc.rules import LandProtrusion, load_table

# A 1005-metric chip resistor, toleranced.
CHIP_1005 = {
    "lead_span": TolerancedSize(1.0, 1.1, 1.0),
    "lead_gap": TolerancedSize(0.4, 0.7),
    "lead_width": TolerancedSize(0.48, 0.6, 0.5),
    "body_width": TolerancedSize(0.48, 0.6, 0.5),
}


@pytest.fixture
def table():
    return load_table()


def land_pattern(table, level=LandProtrusion.NOMINAL, class_name="chip_smaller_0603"):
    return two_terminal_land_pattern(
        table=table,
        ipc_class=table.get(class_name),
        level=level,
        **CHIP_1005,
    )


def test_1005_nominal_matches_the_hand_computation(table):
    """Zmax, Gmin and Xmax, worked longhand from IPC-7351B.

    **F and P are read from the table, not written in here.** They are the contract
    manufacturer's figures and they move when the process moves. Hardcoding them made this
    test fail the moment they were updated, which is a false alarm: the arithmetic was
    never wrong. What this test exists to prove is that the code applies the three formulas
    correctly, whatever F and P happen to be.
    """
    f, p = table.fabrication.manufacturing_tolerance, table.fabrication.placement_tolerance
    jt, jh, js = 0.20, 0.00, 0.00
    base = 0.02

    c_l, c_s, c_w = 1.1 - 1.0, 0.7 - 0.4, 0.6 - 0.48
    expected_z = round_to_base(1.0 + 2 * jt + math.sqrt(c_l**2 + f**2 + p**2), base)
    expected_g = round_to_base(0.7 - 2 * jh - math.sqrt(c_s**2 + f**2 + p**2), base)
    expected_x = round_to_base(0.48 + 2 * js + math.sqrt(c_w**2 + f**2 + p**2), base)

    result = land_pattern(table)
    assert result.z_max_mm == pytest.approx(expected_z)
    assert result.g_min_mm == pytest.approx(expected_g)
    assert result.x_max_mm == pytest.approx(expected_x)

    # The pad and the courtyard are derived from Z, G and X, so they are checked as
    # relationships rather than as literals that would also move with F and P.
    assert result.pad_centre_x_mm == pytest.approx((expected_z + expected_g) / 4)
    assert result.pad_width_mm == pytest.approx((expected_z - expected_g) / 2)
    assert result.pad_height_mm == pytest.approx(expected_x)
    assert result.courtyard_half_x_mm == pytest.approx(expected_z / 2 + 0.15)
    assert result.courtyard_half_y_mm == pytest.approx(max(expected_x, 0.6) / 2 + 0.15)


def test_the_longhand_reproduces_the_reference_tolerances(table):
    """The same longhand at F 0.10 and P 0.05, which is what KiCad's library used.

    This pins the worked example that appears throughout the audit reports, so the numbers
    quoted there stay checkable after the house tolerances moved.
    """
    import dataclasses

    reference = dataclasses.replace(
        table,
        fabrication=dataclasses.replace(
            table.fabrication, manufacturing_tolerance=0.10, placement_tolerance=0.05
        ),
    )
    result = land_pattern(reference)

    assert result.z_max_mm == pytest.approx(1.56, abs=5e-4)
    assert result.g_min_mm == pytest.approx(0.38, abs=5e-4)
    assert result.x_max_mm == pytest.approx(0.64, abs=5e-4)


def test_pads_span_zmax_and_leave_gmin_between_them(table):
    """The two pads reconstruct Zmax and Gmin exactly. This is the defining identity."""
    r = land_pattern(table)
    assert 2 * r.pad_outer_x_mm == pytest.approx(r.z_max_mm)
    assert 2 * (r.pad_centre_x_mm - r.pad_width_mm / 2) == pytest.approx(r.g_min_mm)


def test_courtyard_encloses_every_pad(table):
    for level in LandProtrusion:
        r = land_pattern(table, level)
        assert r.courtyard_half_x_mm >= r.pad_outer_x_mm, level
        assert r.courtyard_half_y_mm >= r.pad_height_mm / 2, level


def test_courtyard_encloses_the_body(table):
    """A body wider than the pads must still fit. A chip is pad-limited, so force it."""
    wide = dict(CHIP_1005, body_width=TolerancedSize(2.0, 2.2, 2.1))
    r = two_terminal_land_pattern(
        table=table,
        ipc_class=table.get("chip_smaller_0603"),
        level=LandProtrusion.NOMINAL,
        **wide,
    )
    assert r.courtyard_half_y_mm >= 2.2 / 2


def test_density_orders_pad_size_least_to_most(table):
    """More material means a larger land pattern. The IPC letters run the other way."""
    order = (LandProtrusion.LEAST, LandProtrusion.NOMINAL, LandProtrusion.MOST)
    spans = [land_pattern(table, d).z_max_mm for d in order]
    assert spans == sorted(spans)
    assert spans[0] < spans[-1]


def test_overlapping_lands_are_refused(table):
    """A lead gap wider than the span is a bad package description, not a footprint."""
    broken = dict(CHIP_1005, lead_gap=TolerancedSize(5.0, 6.0))
    with pytest.raises(ValueError, match="overlap"):
        two_terminal_land_pattern(
            table=table,
            ipc_class=table.get("chip_smaller_0603"),
            level=LandProtrusion.NOMINAL,
            **broken,
        )


def test_returns_the_class_and_density_it_used(table):
    r = land_pattern(table, LandProtrusion.MOST)
    assert r.level is LandProtrusion.MOST
    assert r.ipc_class_name == "chip_smaller_0603"
    assert isinstance(r, LandPattern)


class TestTolerancedSize:
    def test_range_is_max_minus_min(self):
        assert TolerancedSize(1.0, 1.1).range_mm == pytest.approx(0.1)

    def test_from_tolerance_is_symmetric(self):
        s = TolerancedSize.from_tolerance(1.0, 0.05)
        assert (s.minimum_mm, s.maximum_mm) == pytest.approx((0.95, 1.05))
        assert s.nominal_mm == 1.0

    def test_effective_nominal_falls_back_to_the_midpoint(self):
        assert TolerancedSize(1.0, 1.2).effective_nominal_mm == pytest.approx(1.1)
        assert TolerancedSize(1.0, 1.2, 1.05).effective_nominal_mm == pytest.approx(1.05)

    def test_inverted_bounds_are_refused(self):
        with pytest.raises(ValueError, match="below minimum"):
            TolerancedSize(1.1, 1.0)

    def test_negative_tolerance_is_refused(self):
        with pytest.raises(ValueError, match="negative"):
            TolerancedSize.from_tolerance(1.0, -0.05)


class TestRoundToBase:
    def test_rounds_to_the_nearest_multiple(self):
        assert round_to_base(0.379844, 0.02) == pytest.approx(0.38)
        assert round_to_base(1.55, 0.02) == pytest.approx(1.56)

    def test_a_zero_base_leaves_the_value_alone(self):
        assert round_to_base(0.123456, 0) == pytest.approx(0.123456)
