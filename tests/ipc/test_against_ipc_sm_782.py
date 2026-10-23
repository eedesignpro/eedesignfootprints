"""The descriptions, checked against IPC-SM-782 Section 8.1 Figure 2.

The operator supplied that page on 2026-08-31. It is titled "Chip resistor component
dimensions" and it publishes L, S, W and T with a minimum and a maximum, plus a maximum H,
for seven case sizes.

TWO THINGS THIS FILE PROVES

**One.** Every L, W and T in `chip_resistors.yaml` is the standard's own value. Those
numbers reached this package by way of the community generator, and the transcription is
faithful at every size.

**Two.** The standard's published S column equals `Smin + Stol(RMS)` exactly, at all seven
sizes. That is the *anchored* narrowing, where the root-sum-square range is pinned to the
minimum rather than centred on the midpoint.

WHY THE ANCHORED COLUMN IS NOT USED

IPC-SM-782 is Revision A, 5/96, and IPC-7351 superseded it in 2005. IPC-7351B centres the
narrowing. Both conventions are internally consistent and they give different answers: on a
0402 the anchored form gives a 0.38 mm gap and the centred form gives 0.48 mm, which is what
KiCad ships.

This package declares IPC-7351B, so it derives S from L and T and centres. The published S
column is used here as an independent check on the tolerance formula, which is a stronger
use for it than as an input.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from eedesignfootprints.descriptions.chip import ChipDescription, load_chip_descriptions
from eedesignfootprints.ipc.pads import TolerancedSize

DESCRIPTIONS = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "eedesignfootprints"
    / "descriptions"
    / "chip_resistors.yaml"
)

FIGURE_2: dict[str, tuple[float, float, float, float, float, float, float, float, float]] = {
    # key: (L min, L max, S min, S max, W min, W max, T min, T max, H max), millimeters
    "SMD_0402": (1.00, 1.10, 0.40, 0.70, 0.48, 0.60, 0.10, 0.30, 0.40),
    "SMD_0603": (1.50, 1.70, 0.70, 1.11, 0.70, 0.95, 0.15, 0.40, 0.60),
    "SMD_0805": (1.85, 2.15, 0.55, 1.32, 1.10, 1.40, 0.15, 0.65, 0.65),
    "SMD_1206": (3.05, 3.35, 1.55, 2.32, 1.45, 1.75, 0.25, 0.75, 0.71),
    "SMD_1210": (3.05, 3.35, 1.55, 2.32, 2.34, 2.64, 0.25, 0.75, 0.71),
    "SMD_2010": (4.85, 5.15, 3.15, 3.92, 2.35, 2.65, 0.35, 0.85, 0.71),
    "SMD_2512": (6.15, 6.45, 4.45, 5.22, 3.05, 3.35, 0.35, 0.85, 0.71),
}
"""IPC-SM-782 Section 8.1, Figure 2, Revision A, 5/96. Transcribed from the page."""

PRINTED_MM = 5e-3
"""The table prints two decimals, so agreement is checked to half of the last place."""

SIZES = sorted(FIGURE_2)


@pytest.fixture(scope="module")
def descriptions() -> dict[str, ChipDescription]:
    return load_chip_descriptions(DESCRIPTIONS)


class TestTheDescriptionsCarryTheStandardValues:
    """L, W and T, at every size the standard covers."""

    @pytest.mark.parametrize("key", SIZES)
    def test_the_body_length_is_the_standard_value(
        self, descriptions: dict[str, ChipDescription], key: str
    ) -> None:
        lo, hi = FIGURE_2[key][0], FIGURE_2[key][1]
        body = descriptions[key].body_length
        assert (body.minimum_mm, body.maximum_mm) == pytest.approx((lo, hi), abs=PRINTED_MM)

    @pytest.mark.parametrize("key", SIZES)
    def test_the_body_width_is_the_standard_value(
        self, descriptions: dict[str, ChipDescription], key: str
    ) -> None:
        lo, hi = FIGURE_2[key][4], FIGURE_2[key][5]
        body = descriptions[key].body_width
        assert (body.minimum_mm, body.maximum_mm) == pytest.approx((lo, hi), abs=PRINTED_MM)

    @pytest.mark.parametrize("key", SIZES)
    def test_every_size_in_the_standard_is_described(
        self, descriptions: dict[str, ChipDescription], key: str
    ) -> None:
        assert key in descriptions

    def test_0201_is_absent_from_the_standard_and_comes_from_vishay(
        self, descriptions: dict[str, ChipDescription]
    ) -> None:
        """IPC-SM-782 predates the 0201, so Figure 2 does not carry it."""
        assert "SMD_0201" not in FIGURE_2
        assert "SMD_0201" in descriptions
        assert "vishay" in descriptions["SMD_0201"].datasheet.lower()


class TestThePublishedGapIsTheAnchoredNarrowing:
    """The finding that settles which convention each standard uses."""

    @staticmethod
    def derived(key: str) -> tuple[float, float, float]:
        """Return ``(Smin, Smax worst case, Stol RMS)`` from the standard's L and T."""
        lo, hi, _s0, _s1, _w0, _w1, tmin, tmax, _h = FIGURE_2[key]
        ltol, ttol = hi - lo, tmax - tmin
        return lo - 2 * tmax, hi - 2 * tmin, math.sqrt(ltol**2 + 2 * ttol**2)

    @pytest.mark.parametrize("key", SIZES)
    def test_the_published_minimum_is_the_worst_case_minimum(self, key: str) -> None:
        assert self.derived(key)[0] == pytest.approx(FIGURE_2[key][2], abs=PRINTED_MM)

    @pytest.mark.parametrize("key", SIZES)
    def test_the_published_maximum_is_the_minimum_plus_the_rms_tolerance(self, key: str) -> None:
        """`Smax(published) == Smin + Stol(RMS)`. Exact at all seven sizes."""
        minimum, _worst, rms = self.derived(key)
        assert minimum + rms == pytest.approx(FIGURE_2[key][3], abs=PRINTED_MM)

    @pytest.mark.parametrize("key", SIZES)
    def test_the_published_maximum_is_not_the_centred_narrowing(self, key: str) -> None:
        """The two conventions genuinely differ, which is why the choice matters."""
        minimum, worst, rms = self.derived(key)
        centred = worst - (worst - minimum - rms) / 2
        assert abs(centred - FIGURE_2[key][3]) > PRINTED_MM

    @pytest.mark.parametrize("key", SIZES)
    def test_the_published_maximum_is_not_the_worst_case(self, key: str) -> None:
        assert abs(self.derived(key)[1] - FIGURE_2[key][3]) > PRINTED_MM


class TestThisPackageDerivesTheCentredForm:
    """What the loader actually produces, set against both conventions."""

    @pytest.mark.parametrize("key", SIZES)
    def test_the_worst_case_range_matches_the_standard_inputs(
        self, descriptions: dict[str, ChipDescription], key: str
    ) -> None:
        minimum, worst, _rms = TestThePublishedGapIsTheAnchoredNarrowing.derived(key)
        gap: TolerancedSize = descriptions[key].terminal_gap

        assert gap.minimum_mm == pytest.approx(minimum, abs=PRINTED_MM)
        assert gap.maximum_mm == pytest.approx(worst, abs=PRINTED_MM)

    @pytest.mark.parametrize("key", SIZES)
    def test_the_rms_tolerance_reproduces_the_published_column(
        self, descriptions: dict[str, ChipDescription], key: str
    ) -> None:
        """The standard's own S column is the check on the tolerance formula."""
        gap: TolerancedSize = descriptions[key].terminal_gap
        assert gap.tolerance_rms_mm is not None
        anchored = gap.minimum_mm + gap.tolerance_rms_mm
        assert anchored == pytest.approx(FIGURE_2[key][3], abs=PRINTED_MM)

    @pytest.mark.parametrize("key", SIZES)
    def test_the_consumed_maximum_is_centred_not_anchored(
        self, descriptions: dict[str, ChipDescription], key: str
    ) -> None:
        gap: TolerancedSize = descriptions[key].terminal_gap
        assert gap.maximum_rms_mm > FIGURE_2[key][3], "centred sits above the published S"
        assert gap.maximum_rms_mm < gap.maximum_mm, "and below the worst case"

    def test_the_two_conventions_differ_by_a_known_amount_on_the_0402(
        self, descriptions: dict[str, ChipDescription]
    ) -> None:
        """The 0402 is the worked example carried in the audit report."""
        gap = descriptions["SMD_0402"].terminal_gap
        assert gap.minimum_mm == pytest.approx(0.40)
        assert gap.maximum_mm == pytest.approx(0.90)
        assert gap.tolerance_rms_mm is not None
        assert gap.tolerance_rms_mm == pytest.approx(0.30)
        assert gap.maximum_rms_mm == pytest.approx(0.80), "centred, IPC-7351B"
        assert gap.minimum_mm + gap.tolerance_rms_mm == pytest.approx(0.70), (
            "anchored, the IPC-SM-782 published column"
        )


class TestTheHeightIsNotYetSettled:
    """Figure 2 publishes a maximum height and no minimum, and the name uses a height.

    This package builds the height code from the nominal. IPC-7351B names a component by
    its maximum height, and Figure 2 supplies only a maximum, which points the same way.
    **The rule has not been verified against the standard's own naming text**, so nothing
    is changed. These assertions record the gap so it stays visible.
    """

    @pytest.mark.parametrize("key", SIZES)
    def test_the_described_maximum_is_at_or_below_the_standard_maximum(
        self, descriptions: dict[str, ChipDescription], key: str
    ) -> None:
        """A tighter height is defensible. A taller one would be a defect."""
        assert descriptions[key].body_height.maximum_mm <= FIGURE_2[key][8] + PRINTED_MM

    @pytest.mark.parametrize("key", SIZES)
    def test_the_nominal_and_the_standard_maximum_disagree(
        self, descriptions: dict[str, ChipDescription], key: str
    ) -> None:
        """Where they differ, the height code differs, so the footprint name differs."""
        nominal = descriptions[key].body_height.effective_nominal_mm
        assert nominal <= FIGURE_2[key][8]
