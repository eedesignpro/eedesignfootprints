"""The rounded pad corner, and the KLC cap on it.

KLC F6.3, citing IPC-7351C: the corner radius is 25 percent of the shorter pad edge, or
0.25 mm, whichever is smaller. The generator applied the ratio and ignored the cap until
2026-08-31, which over-rounded every pad whose shorter edge exceeds 1.0 mm. That is 0805
and every larger size this package generates.
"""

from __future__ import annotations

import pytest

from eedesignfootprints.generators.chip import (
    ROUNDRECT_MAX_RADIUS_MM,
    ROUNDRECT_RATIO,
    ROUNDRECT_RATIO_DECIMALS,
    roundrect_ratio,
)

CAP_EDGE_MM = ROUNDRECT_MAX_RADIUS_MM / ROUNDRECT_RATIO
"""The shorter edge at which the cap starts to bind. 1.0 mm for a 25 percent ratio."""


def radius_mm(width_mm: float, height_mm: float) -> float:
    """The corner radius the written ratio produces, in millimeters."""
    return roundrect_ratio(width_mm, height_mm) * min(width_mm, height_mm)


class TestBelowTheCap:
    def test_a_small_pad_keeps_the_full_ratio(self) -> None:
        assert roundrect_ratio(0.54, 0.64) == pytest.approx(ROUNDRECT_RATIO)

    def test_the_radius_is_a_quarter_of_the_shorter_edge(self) -> None:
        assert radius_mm(0.54, 0.64) == pytest.approx(0.25 * 0.54)

    def test_the_shorter_edge_governs_whichever_axis_it_is(self) -> None:
        assert roundrect_ratio(0.4, 0.9) == pytest.approx(roundrect_ratio(0.9, 0.4))


class TestTheCap:
    def test_a_pad_exactly_at_the_threshold_still_takes_the_full_ratio(self) -> None:
        assert roundrect_ratio(CAP_EDGE_MM, 2.0) == pytest.approx(ROUNDRECT_RATIO)
        assert radius_mm(CAP_EDGE_MM, 2.0) == pytest.approx(ROUNDRECT_MAX_RADIUS_MM)

    @pytest.mark.parametrize(
        ("width_mm", "height_mm"),
        [(1.025, 1.4), (1.125, 1.75), (1.125, 2.65), (1.225, 3.35)],
    )
    def test_a_larger_pad_is_capped_at_a_quarter_millimeter(
        self, width_mm: float, height_mm: float
    ) -> None:
        """0805, 1206, 1210 and 2512 at IPC nominal. Every one exceeds the cap uncapped."""
        assert radius_mm(width_mm, height_mm) == pytest.approx(ROUNDRECT_MAX_RADIUS_MM, abs=1e-6)
        assert roundrect_ratio(width_mm, height_mm) < ROUNDRECT_RATIO

    def test_the_radius_never_exceeds_the_cap_beyond_the_rounding_step(self) -> None:
        """The ratio is written with six decimals, so the radius it reconstructs can land
        half a step above the cap.

        The step is half a unit in the last place of the ratio, multiplied by the shorter
        edge. On a 10 mm pad that is five nanometres. Rounding down instead would hold the
        cap exactly but would write 0.204081 where KiCad writes 0.204082, so the exact
        agreement with the reference library is worth more than the five nanometres.
        """
        for shorter_tenths in range(1, 101):
            shorter_mm = shorter_tenths / 10
            step_mm = 0.5 * 10**-ROUNDRECT_RATIO_DECIMALS * shorter_mm
            assert radius_mm(shorter_mm, shorter_mm * 3) <= ROUNDRECT_MAX_RADIUS_MM + step_mm


class TestAgainstKicad:
    """KiCad writes the same capped ratio. These are its shipped values."""

    @pytest.mark.parametrize(
        ("width_mm", "height_mm", "expected"),
        [
            (0.54, 0.64, 0.25),  # R_0402_1005Metric
            (0.8, 0.95, 0.25),  # R_0603_1608Metric
            (1.025, 1.4, 0.243902),  # R_0805_2012Metric
            (1.125, 1.75, 0.222222),  # R_1206_3216Metric
            (1.125, 2.65, 0.222222),  # R_1210_3225Metric
            (1.225, 3.35, 0.204082),  # R_2512_6332Metric
        ],
    )
    def test_the_written_ratio_matches_kicad(
        self, width_mm: float, height_mm: float, expected: float
    ) -> None:
        assert roundrect_ratio(width_mm, height_mm) == pytest.approx(expected, abs=1e-6)


class TestRefusal:
    def test_a_zero_edge_is_refused(self) -> None:
        with pytest.raises(ValueError, match="no corner radius"):
            roundrect_ratio(0.0, 1.0)

    def test_a_negative_edge_is_refused(self) -> None:
        with pytest.raises(ValueError, match="no corner radius"):
            roundrect_ratio(-0.5, 1.0)
